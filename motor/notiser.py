"""Notiser till telefonerna (Web Push till appen på hemskärmen).

Registrering: appen krypterar sin push-prenumeration med familjekoden och lämnar den i en brevlåda på ntfy.sh
(ämnet står i config/app.json). Motorn hämtar brevlådan, dekrypterar och sparar prenumerationen i det krypterade
tillståndet. Utan rätt familjekod går det inte att registrera sig.

Händelser som ger notis (varje händelse skickas en gång):
  beslut   I beslutsfönstret: dagens köp och sälj för din risknivå.
  stop     Stop loss nådd under dagen (nivåer med stop på intradagskurs).
  lage     Marknaden byter läge (orolig ↔ lugn) inför dagen.
  bokfort  Efter stängning: vad modellportföljen köpte och sålde.
"""
import hashlib
import json
import os
import time

import requests

from . import krypto, risk

NTFY = "https://ntfy.sh/{}/json"


def _id(endpoint):
    return hashlib.sha256(endpoint.encode()).hexdigest()[:16]


def registreringar(M):
    """Hämtar nya registreringar från brevlådan och sparar dem."""
    topic = M_cfg(M).get("ntfy_registrering")
    if not topic or M.key is None:
        return 0
    try:
        r = requests.get(NTFY.format(topic), params={"poll": "1", "since": "12h"}, timeout=20)
    except requests.RequestException:
        return 0
    if r.status_code != 200:
        return 0
    n = 0
    pren = {p["id"]: p for p in M.st.get("prenumeranter", [])}
    for rad in r.text.splitlines():
        try:
            msg = json.loads(rad)
            if msg.get("event") != "message":
                continue
            reg = krypto.dekryptera(json.loads(msg["message"]), M.key)
        except Exception:  # noqa: BLE001  (skräp eller fel kod: ignoreras)
            continue
        sub = reg.get("sub") or {}
        if not sub.get("endpoint") or not (sub.get("keys") or {}).get("p256dh"):
            continue
        i = _id(sub["endpoint"])
        if reg.get("avregistrera"):
            pren.pop(i, None)
            continue
        gammal = pren.get(i, {})
        if gammal.get("tid", 0) >= reg.get("tid", 0) and gammal.get("niva") == reg.get("niva"):
            continue
        pren[i] = dict(id=i, sub=sub, niva=int(reg.get("niva", 3)), namn=str(reg.get("namn", ""))[:40],
                       tid=int(reg.get("tid", time.time())), lagen=reg.get("lagen", True))
        n += 1
    M.st["prenumeranter"] = list(pren.values())
    return n


def M_cfg(M):
    from .kor import APPCFG
    return APPCFG


def _kr(x):
    return f"{x:,.2f}".replace(",", " ").replace(".", ",")


def handelser(M, data):
    """Lista med (nyckel, niva eller None, rubrik, text) för händelser i den här skanningen."""
    d = data["tider"]["datum"]
    f = data["fas"]
    ut = []
    m = data["marknad"]
    if f in ("oppen", "beslut") and data["vy"] == "idag":
        forra = M.st["notiser"].get("oro")
        if forra is not None and forra != m["oro"]:
            if m["oro"]:
                ut.append((f"{d}|lage", None, "Oroligt läge i dag",
                           f"VIX stängde på {m['vix_forra']:.1f} i går. Strategin kan köpa vid stängningen; besked {data['tider']['beslut_se']}."))
            else:
                ut.append((f"{d}|lage", None, "Lugnt läge i dag",
                           f"VIX stängde på {m['vix_forra']:.1f} i går. Inga nya aktieköp i dag."))
        M.st["notiser"]["oro"] = m["oro"]
    for n, nd in data["nivaer"].items():
        if f == "beslut" and nd["last"]:
            kop = [k for k in nd["kop"] if f"{d}|{n}|kop|{k['t']}" not in M.st["notiser"]["skickade"]]
            salj = [s for s in nd["salj"] if f"{d}|{n}|salj|{s['t']}" not in M.st["notiser"]["skickade"]]
            if kop or salj:
                delar = []
                if kop:
                    delar.append("KÖP " + ", ".join(f"{k['namn']} ({k['t']}" + (f", säkerhet {k['sak']:.0f}" if k.get("sak") is not None else "")
                                                + ")" for k in kop))
                if salj:
                    delar.append("SÄLJ " + ", ".join(f"{s['namn']} ({s['t']})" for s in salj))
                nycklar = [f"{d}|{n}|kop|{k['t']}" for k in kop] + [f"{d}|{n}|salj|{s['t']}" for s in salj]
                ut.append((nycklar, n, f"Dags att handla före {data['tider']['moc_se']}", " · ".join(delar) +
                           ". Öppna appen för antal, take profit och stop loss."))
        if f in ("oppen", "beslut", "stangning") and risk.stopbasis(int(n)) == "intradag":
            for p in nd["positioner"]:
                if p.get("stop") and p["pris"] <= p["stop"] and p.get("orsak") == "stop loss":
                    ut.append((f"{d}|{n}|stop|{p['t']}", n, f"Stop loss: {p['namn']}",
                               f"{p['t']} har fallit under {_kr(p['stop'])} USD. Sälj enligt planen."))
    for dag, lv in (getattr(M, "gjort", None) or {}).items():
        for n, g in lv.items():
            if not (g["kop"] or g["salj"]):
                continue
            delar = []
            if g["kop"]:
                delar.append("köpte " + ", ".join(t["ticker"] for t in g["kop"]))
            if g["salj"]:
                delar.append("sålde " + ", ".join(f"{t['ticker']} ({t['avk']:+.1%})".replace(".", ",") for t in g["salj"]))
            ut.append((f"{dag}|{n}|bokfort", int(n), "Dagens affärer bokförda", "Modellportföljen " + " och ".join(delar) + "."))
    return ut


def hantera(M, data):
    hand = handelser(M, data)
    gjort = M.st.get("_bokfort_senast")
    skickade = set(M.st["notiser"]["skickade"])
    pren = M.st.get("prenumeranter", [])
    for nyckel, niva, rubrik, text in hand:
        nycklar = nyckel if isinstance(nyckel, list) else [nyckel]
        mottagare = [p for p in pren if niva is None or int(p.get("niva", 3)) == int(niva)]
        if niva is None:
            mottagare = [p for p in mottagare if p.get("lagen", True)]
        for p in mottagare:
            skicka(M, p, rubrik, text)
        skickade.update(nycklar)
    M.st["notiser"]["skickade"] = sorted(skickade)[-800:]


_VAPID = {}


def vapid_nyckel():
    """MNC_VAPID_PRIVATE om den finns, annars härledd ur familjekoden (krypto.vapid_fran_kod)."""
    if "k" not in _VAPID:
        from .kor import APPCFG
        priv = os.environ.get("MNC_VAPID_PRIVATE") or None
        kod = os.environ.get("MNC_FAMILJEKOD")
        if not priv and kod:
            priv, pub = krypto.vapid_fran_kod(kod, APPCFG["salt"])
            if pub != APPCFG.get("vapid_public"):
                print("  VARNING: notisnyckeln från familjekoden matchar inte vapid_public i config/app.json")
        _VAPID["k"] = priv
    return _VAPID["k"]


def skicka(M, p, rubrik, text, url="./"):
    priv = vapid_nyckel()
    if not priv:
        print("  (notis ej skickad, ingen VAPID-nyckel)", rubrik, "|", text)
        return False
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:
        print("  pywebpush saknas")
        return False
    from .kor import APPCFG
    payload = json.dumps(dict(title=rubrik, body=text, url=url, tag=rubrik[:30]), ensure_ascii=False)
    try:
        webpush(subscription_info=p["sub"], data=payload, vapid_private_key=priv,
                vapid_claims={"sub": APPCFG.get("vapid_sub", "https://github.com")}, ttl=3600)
        print("  notis skickad till", p.get("namn") or p["id"], "|", rubrik)
        return True
    except WebPushException as e:
        kod = getattr(getattr(e, "response", None), "status_code", None)
        print("  notis misslyckades", kod, str(e)[:120])
        if kod in (404, 410):
            M.st["prenumeranter"] = [x for x in M.st["prenumeranter"] if x["id"] != p["id"]]
        return False

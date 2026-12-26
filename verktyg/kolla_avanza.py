"""Fyller kolumnerna avanza, avanza_id och avanza_slug i config/rek_universum.csv: går aktien att köpa hos Avanza?

  python verktyg/kolla_avanza.py                 kontrollerar alla (omkring 7 minuter, två anrop åt gången)
  python verktyg/kolla_avanza.py --bara nej      bara de som saknades förra gången
  python verktyg/kolla_avanza.py --syms G.MI ISS.CO --torr

Söker på kortnamn och på orden i namnet. Träffen måste ha samma kortnamn, samma valuta och en kurs inom 5 % av Yahoos.
Kör om någon gång per kvartal. Svarar Avanza inte lämnas aktien som den var."""
import argparse
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

ROT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROT)
from motor import rekommendationer as R  # noqa: E402

FIL = os.path.join(ROT, "config", "rek_universum.csv")
SOK = "https://www.avanza.se/_api/search/filtered-search"
# samma aktie, annat kortnamn hos Avanza (kontrollerade för hand 2026-12-26)
ANNAT_KORTNAMN = {"ACT.DE": "ACT0", "PFSE.DE": "PFS0", "CRI.PA": "BGO"}
lokal = threading.local()


def norm(s):
    return re.sub(r"[^A-Z0-9]", "", s.upper())


def tal(s):
    s = re.sub(r"[^\d,.\-]", "", s or "").replace(",", ".")
    return float(s) if re.search(r"\d", s) else None


def kortnamn(titel):
    """Det inom parentes, annars hela titeln (ABB, MTG B). Utländska via Cboe har en liten bokstav sist (SFLm)."""
    m = re.search(r"\(([^()]*)\)\s*$", titel)
    t = (m.group(1) if m else titel).strip()
    return {norm(t), norm(re.sub(r"(?<=[A-Z0-9])[a-z]$", "", t))}


def sok(q):
    if not hasattr(lokal, "s"):
        lokal.s = requests.Session()
        lokal.s.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) research-client"
    for k in range(4):
        try:
            r = lokal.s.post(SOK, json={"query": q, "searchFilter": {"types": ["STOCK"]}, "pagination": {"from": 0, "size": 20}}, timeout=20)
        except requests.RequestException:
            time.sleep(3 + 3 * k)
            continue
        if r.status_code == 200:
            time.sleep(0.25)
            return r.json().get("hits") or []
        time.sleep((20 if r.status_code in (403, 429) else 3) * (k + 1))
    return None


def en(s, namn, valuta, pris):
    """(1, id, slug) om den går att köpa, (0, None, None) om den saknas, None om det inte gick att få svar."""
    kort, svar = s.rsplit(".", 1)[0], False
    ratt = norm(ANNAT_KORTNAMN.get(s, kort))
    fragor = [ANNAT_KORTNAMN.get(s, kort).replace("-", " "), namn, " ".join(namn.split()[:2])] + [o for o in re.split(r"[\s&/]+", namn) if len(o) >= 3][:4]
    for q in dict.fromkeys(fragor):
        traffar = sok(q)
        if traffar is None:
            continue
        svar = True
        for x in traffar:
            p = x.get("price") or {}
            v = tal(p.get("last"))
            if ratt in kortnamn(x["title"]) and p.get("currency") == valuta and v and abs(v / pris - 1) < 0.05:
                return int(bool(x["buyable"] and x["tradeable"])), x["orderBookId"], x["urlSlugName"]
    return (0, None, None) if svar else None


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--bara", choices=["nej"])
    ap.add_argument("--syms", nargs="*")
    ap.add_argument("--torr", action="store_true", help="visa bara, skriv inget")
    a = ap.parse_args()
    u = pd.read_csv(FIL, dtype=dict(avanza_id=str))
    for k in ("avanza", "avanza_id", "avanza_slug"):
        if k not in u:
            u[k] = None
    u = u.astype(dict(avanza="Int64", avanza_id=object, avanza_slug=object)).set_index("sym")
    syms = a.syms or [s for s in u.index if a.bara != "nej" or u.avanza[s] != 1]
    kurser = R.Kalla().kurser(syms)
    syms = [s for s in syms if s in kurser and len(kurser[s])]
    with ThreadPoolExecutor(2) as ex:
        svar = dict(zip(syms, ex.map(lambda s: en(s, u.namn[s], u.valuta[s], float(kurser[s].C.iloc[-1])), syms)))
    for s, x in svar.items():
        if x is not None:
            u.loc[s, ["avanza", "avanza_id", "avanza_slug"]] = list(x)
    if a.syms:
        print(u.loc[syms, ["namn", "avanza", "avanza_id", "avanza_slug"]].to_string())
    print("kontrollerade", len(syms), "| utan svar", sum(x is None for x in svar.values()), "| går att köpa", int((u.avanza == 1).sum()), "av", len(u))
    if not a.torr:
        u.reset_index().to_csv(FIL, index=False)

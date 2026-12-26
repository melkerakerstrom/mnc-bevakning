"""Risknivåer 1–5 och regelversioner: storlek, säkerhetspoäng, stop loss, take profit och hävstång per affär.

Två regelversioner finns och väljs på datum (config/regelversion.json). Bokföring före ett regelbyte görs aldrig om
med nya regler.
  1.0  motor/regler_app.py (risktråden, 2026-12-17): slumpad turordning, rörlighetskrav (20d-vol > 60 %) på nivå
       1, 2, 4, 5, ingen hävstång per affär, bara nivå 5 får låna.
  2.0  motor/regler_v2.py (strategitråden, förregistrerad 2026-12-26): säkerhetspoäng 0–100 per signal, högst poäng
       köps först, storlek × storleksfaktor (bra affärer större), lägsta poäng per nivå, kärnmultipel 1, bara nivå 3
       får låna (upp till 150 % investerat).
Båda: stop loss när stängningen är på eller under köpkurs − 4 × ATR(14) (låses vid köpet), sälj när stängningen är
över föregående dags högsta, annars efter 10 handelsdagar.

Regelmodulerna kopieras oförändrade; den här modulen anpassar dem till motorns dataformat. config/risknivaer.json
(byggs av verktyg/bygg_risk.py) har namn, texter, nyckeltal och kurvor som appen visar.
"""
import json
import math
import os

import pandas as pd

from . import regler_app as RA
from . import regler_v2 as RV

BAS = os.path.join(os.path.dirname(__file__), "..", "config")

with open(os.path.join(BAS, "risknivaer.json"), encoding="utf-8") as _fh:
    CFG = json.load(_fh)
with open(os.path.join(BAS, "regelversion.json"), encoding="utf-8") as _fh:
    _rv = json.load(_fh)
VERSIONER = sorted(_rv["versioner"] if "versioner" in _rv else [_rv], key=lambda v: v["fran"])

VIX_GRANS = RV.VIX_GRANS
MAX_DAGAR = RV.MAX_DAGAR


def version(dag=None):
    """Regelversionen (dict) som gäller för handelsdagen 'dag' (None = i dag)."""
    d = str(pd.Timestamp(dag if dag is not None else pd.Timestamp.now(tz="America/New_York").date()).date())
    giltiga = [v for v in VERSIONER if v["fran"] <= d]
    return giltiga[-1] if giltiga else VERSIONER[0]


def ver(dag=None):
    return version(dag)["version"]


def param(niva, v):
    """Nivåns parametrar i motorns format för regelversion v."""
    if v == "1.0":
        p = RA.parametrar(niva)
        return dict(platser=p["platser"], max_nya_per_dag=p["max_nya_dag"], brutto_tak=p["bruttotak"],
                    karna_mult=p["karnmultipel"], platsvikt=p["platsvikt"], vol_mal=p["vol_mal"], stop_k=p["stop_k"],
                    kvalitet_min=p["kvalitetskrav"], havstang_max=p["havstangstak"], min_poang=0, lam=0.0)
    p = RV.parametrar(niva)
    return dict(platser=p["platser"], max_nya_per_dag=p["max_nya_dag"], brutto_tak=p["bruttotak"],
                karna_mult=p["karnmultipel"], platsvikt=p["platsvikt"], vol_mal=p["vol_mal"], stop_k=p["stop_k"],
                kvalitet_min=0, havstang_max=1.0 + p["lam"], min_poang=p["min_poang"], lam=p["lam"],
                min_vikt=p["min_vikt"], prio=p["prio"])


# Det appen visar om nivåerna (gällande regler, 2.0) med motorns parameternamn.
NIVAER = {n["niva"]: dict(n, **param(n["niva"], "2.0")) for n in CFG["nivaer"]}


def _tal(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


# ----------------------------------------------------------------------------- 1.0 (bokföring t.o.m. regelbytet)
def signalrad(sig, vix_forra, n_signaler):
    """Motorns signalrad (från signaler.analys) i regler_app-format."""
    return dict(signal=bool(sig.get("signal")), vix_forra=_tal(vix_forra), poang=_tal(sig.get("poang")),
                n_signaler=_tal(n_signaler), svol=_tal(sig.get("vol20")))


def kvalitet(sig, vix_forra, n_signaler):
    """1.0: {'poang': 0–4, 'klass': 'normal'|'bra'|'stark', 'skal': [...]}"""
    return RA.kvalitet(signalrad(sig, vix_forra, n_signaler))


def godkand(kval, niva):
    """1.0: klarar signalen nivåns kvalitetskrav?"""
    q = kval["poang"] if isinstance(kval, dict) else int(kval or 0)
    return q >= param(niva, "1.0")["kvalitet_min"]


def havstang(kval, niva):
    """1.0: hävstång per affär (alltid 1)."""
    return float(RA.havstang(kval if isinstance(kval, dict) else {"poang": int(kval or 0)}, niva))


def platsvikt(niva, spx_vol20, v="2.0"):
    return float(RA.platsvikt(niva, spx_vol20) if v == "1.0" else RV.platsvikt(niva, spx_vol20))


def min_vikt(niva, spx_vol20):
    """1.0: minsta affär som görs när bruttotaket krymper den (samma som regler_app.kopinstruktion)."""
    return 0.25 * platsvikt(niva, spx_vol20, "1.0")


# ----------------------------------------------------------------------------- 2.0
def sakerhet(sig):
    """Säkerhetspoäng för en signalrad från signaler.analys (svol = 20d-vol, ibs, atr, pris på senaste kurs)."""
    s = RV.sakerhet(dict(svol=_tal(sig.get("vol20")), ibs=_tal(sig.get("ibs")), atr=_tal(sig.get("atr")),
                         pris=_tal(sig.get("pris"))))
    return dict(poang=round(float(s["poang"]), 2), klass=s["klass"], forvantat=round(float(s["forvantat"]), 6),
                text=s["text"])


def vikt(poang, niva, spx_vol20, aterg_exp):
    """Andel av kapitalet för en ny affär (0 = köps inte: under nivåns poängkrav eller för liten plats kvar)."""
    return float(RV.vikt(poang, niva, spx_vol20, aterg_exp))


def storleksfaktor(poang, niva):
    return float(RV.storleksfaktor(poang, niva))


def havstang_v2(poang, niva, spx_vol20, aterg_exp, karn_exp):
    h = RV.havstang(poang, niva, spx_vol20, aterg_exp, karn_exp)
    return dict(storleksfaktor=float(h["storleksfaktor"]), lan=float(h["lan"]), text=h["text"])


def prioritet(signaler, niva, dag):
    """Turordning: högst säkerhetspoäng först (lika poäng: slump med datum som frö). Signalerna sorteras på ticker
    först så att ordningen inte beror på hur listan byggdes."""
    return RV.prioritet(sorted(signaler, key=lambda s: s["ticker"]), niva, str(pd.Timestamp(dag).date()))


# ----------------------------------------------------------------------------- gemensamt
def karnvikt(niva, karna_ra, aterg_exp, v="2.0"):
    f = RA.karnvikt if v == "1.0" else RV.karnvikt
    return float(f(niva, karna_ra, aterg_exp))


def stopniva(in_kurs, atr, niva, v="2.0"):
    """Stop loss-kurs (köpkurs − k × ATR(14) vid köpet), eller None om ATR saknas."""
    k = param(niva, v)["stop_k"]
    if not k or atr is None or not atr > 0:
        return None
    return float(in_kurs) - k * float(atr)


def stopbasis(niva):
    return "stangning"


def riktkurs(in_kurs, atr):
    """Vad en typisk (median) och en bra (75:e percentil) affär historiskt sålts för."""
    if atr is None or not atr > 0:
        return None, None
    tp = RV.TAKE_PROFIT
    return float(in_kurs) + tp["median_vinst_atr"] * atr, float(in_kurs) + tp["p75_vinst_atr"] * atr


def klass_stats(niva, klass):
    """Hur affärer i samma säkerhetsklass gick på nivån 2015–2026 (backtest): n, snitt, traff."""
    return (NIVAER.get(niva, {}).get("klasser") or {}).get(klass)


def lanerantetillagg():
    return float(CFG.get("lanerantetillagg", 0.015))


def offentlig():
    """Det appen visar om nivåerna och reglerna."""
    nycklar = ("niva", "namn", "beskrivning", "rekommenderad", "karna_mult", "platsvikt", "platser", "vol_mal",
               "max_nya_per_dag", "brutto_tak", "lam", "min_poang", "max_faktor", "stop", "stats", "stats_dag_efter",
               "fore_efter", "tio_ar", "klasser")
    return dict(version=CFG.get("version"), kalibrerad=True, metod=CFG.get("metod"), rekommenderad=CFG.get("rekommenderad"),
                nivaer=[{k: n[k] for k in nycklar if k in n} for n in NIVAER.values()],
                spy=CFG.get("spy"), v1=CFG.get("v1"), kurvor=CFG.get("kurvor"), ar=CFG.get("ar"),
                take_profit=CFG.get("take_profit"), stop_loss=CFG.get("stop_loss"), havstang=CFG.get("havstang"),
                sakerhet=CFG.get("sakerhet"), versioner=VERSIONER)

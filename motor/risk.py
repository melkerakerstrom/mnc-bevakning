"""Risknivåer 1–5: storlek, signalkvalitet, stop loss, take profit och hävstång per affär.

Reglerna kommer från regler_app.py (genererad ur risktrådens backtest på överlevnadsfria S&P 500 2000–2026, ändras
inte för hand). Den här modulen anpassar dem till motorns dataformat. config/risknivaer.json (byggs av
verktyg/bygg_risk.py) har namn, texter och nyckeltal som appen visar.

Nivå 3 (Standard) är Motvikt exakt som den förregistrerades. Nivå 1, 2, 4 och 5 köper bara signaler i aktier vars
20-dagars volatilitet är över 60 % (den enda kvalitetshinken som höll både 2000–2014 och 2015–2026).
Stop loss på alla nivåer: stängning på eller under köpkurs − 4 × ATR(14), nivån låses vid köpet.
Hävstång per affär: ingen (inget kvalitetsmått klarade kravet).
"""
import json
import math
import os

from . import regler_app as RA

BAS = os.path.join(os.path.dirname(__file__), "..", "config")

with open(os.path.join(BAS, "risknivaer.json"), encoding="utf-8") as _fh:
    CFG = json.load(_fh)

NIVAER = {}
for _n in CFG["nivaer"]:
    _p = RA.parametrar(_n["niva"])
    NIVAER[_n["niva"]] = dict(_n, karna_mult=_p["karnmultipel"], platsvikt=_p["platsvikt"], platser=_p["platser"],
                              vol_mal=_p["vol_mal"], max_nya_per_dag=_p["max_nya_dag"], brutto_tak=_p["bruttotak"],
                              havstang_max=_p["havstangstak"], kvalitet_min=_p["kvalitetskrav"])
VIX_GRANS = RA.VIX_GRANS
MAX_DAGAR = RA.MAX_DAGAR


def _tal(x):
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(x) else x


def signalrad(sig, vix_forra, n_signaler):
    """Motorns signalrad (från signaler.analys) i regler_app-format."""
    return dict(signal=bool(sig.get("signal")), vix_forra=_tal(vix_forra), poang=_tal(sig.get("poang")),
                n_signaler=_tal(n_signaler), svol=_tal(sig.get("vol20")))


def kvalitet(sig, vix_forra, n_signaler):
    """{'poang': 0–4, 'klass': 'normal'|'bra'|'stark', 'skal': [...]}"""
    return RA.kvalitet(signalrad(sig, vix_forra, n_signaler))


def godkand(kval, niva):
    """Klarar signalen nivåns kvalitetskrav?"""
    q = kval["poang"] if isinstance(kval, dict) else int(kval or 0)
    return q >= NIVAER[niva]["kvalitet_min"]


def havstang(kval, niva):
    return float(RA.havstang(kval if isinstance(kval, dict) else {"poang": int(kval or 0)}, niva))


def platsvikt(niva, spx_vol20):
    return float(RA.platsvikt(niva, spx_vol20))


def min_vikt(niva, spx_vol20):
    """Minsta affär som görs när bruttotaket krymper den (samma som regler_app.kopinstruktion)."""
    return 0.25 * platsvikt(niva, spx_vol20)


def karnvikt(niva, karna_ra, aterg_exp):
    return float(RA.karnvikt(niva, karna_ra, aterg_exp))


def stopniva(in_kurs, atr, niva):
    """Stop loss-kurs (köpkurs − k × ATR(14) vid köpet), eller None om ATR saknas."""
    k = RA.parametrar(niva)["stop_k"]
    if not k or atr is None or not atr > 0:
        return None
    return float(in_kurs) - k * float(atr)


def stopbasis(niva):
    return "stangning" if RA.parametrar(niva)["stop_typ"].startswith("st") else "intradag"


def riktkurs(in_kurs, atr):
    """Vad en typisk (median) och en bra (75:e percentil) affär historiskt sålts för."""
    if atr is None or not atr > 0:
        return None, None
    tp = RA.TAKE_PROFIT
    return float(in_kurs) + tp["median_vinst_atr"] * atr, float(in_kurs) + tp["p75_vinst_atr"] * atr


def lanerantetillagg():
    return float(CFG.get("lanerantetillagg", 0.015))


def offentlig():
    """Det appen visar om nivåerna."""
    nycklar = ("niva", "namn", "beskrivning", "app_text", "karna_mult", "platsvikt", "platser", "vol_mal",
               "max_nya_per_dag", "brutto_tak", "havstang_max", "stop", "kvalitet_min", "stats", "stats_dag_efter")
    return dict(version=CFG.get("version"), kalibrerad=True, metod=CFG.get("metod"),
                nivaer=[{k: n[k] for k in nycklar if k in n} for n in NIVAER.values()],
                spy=CFG.get("spy"), kurvor=CFG.get("kurvor"), ar=CFG.get("ar"),
                take_profit=CFG.get("take_profit"), stop_loss=CFG.get("stop_loss"), havstang=CFG.get("havstang"),
                kvalitet=CFG.get("kvalitet"))

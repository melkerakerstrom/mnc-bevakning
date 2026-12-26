"""Courtage och valutaväxling per mäklare (docs/avgifter.json). Samma räkning som i appen (avgift() i docs/app.js).

Allt räknas i kronor. valutor = kronor per enhet, t.ex. {"USD": 10.5, "EUR": 11.5}.
"""
import json
import os

ROT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_CFG = {}
NORDEN_SUFFIX = {"ST": "se", "CO": "dk", "OL": "no", "HE": "fi"}


def cfg():
    if "c" not in _CFG:
        with open(os.path.join(ROT, "docs", "avgifter.json"), encoding="utf-8") as f:
            _CFG["c"] = json.load(f)
    return _CFG["c"]


def marknad(symbol):
    """se | dk | no | fi | eu | us ur Yahoo-symbolen."""
    s = str(symbol or "")
    if "." not in s or s.startswith("^"):
        return "us"
    return NORDEN_SUFFIX.get(s.rsplit(".", 1)[1].upper(), "eu")


def valuta_for(m):
    return {"se": "SEK", "dk": "DKK", "no": "NOK", "fi": "EUR", "eu": "EUR", "us": "USD"}[m]


def klass_for(maklare, klass=None):
    """En namngiven klass, eller None/"auto" = den billigaste klassen för varje affär (Avanza och Nordnet låter dig byta
    klass samma dag)."""
    M = cfg()["maklare"][maklare]
    return klass if klass in M["klasser"] else None


def avgift(maklare, symbol, belopp_sek, valutor, klass=None, pris=None, salj=False):
    """Avgift i kronor för en affär (köp eller sälj) på belopp_sek kronor. pris = kurs i aktiens valuta (behövs för
    IBKR i USA, som tar betalt per aktie). Returnerar dict(courtage, vaxling, totalt, andel, klass)."""
    M = cfg()["maklare"][maklare]
    if klass_for(maklare, klass) is None:
        alla = [dict(avgift(maklare, symbol, belopp_sek, valutor, k, pris, salj)) for k in M["klasser"]]
        return min(alla, key=lambda x: x["totalt"])
    klass = klass_for(maklare, klass)
    m = marknad(symbol)
    k = M["klasser"][klass][m]
    fx = lambda v: 1.0 if v == "SEK" else float((valutor or {}).get(v) or 0) or None  # noqa: E731
    if isinstance(k, dict):                                   # per aktie (IBKR i USA)
        kurs_sek = (pris or 0) * (fx(k["valuta"]) or 0)
        antal = belopp_sek / kurs_sek if kurs_sek else 0
        c = max(k["min"] * (fx(k["valuta"]) or 0), antal * k["per_aktie"] * (fx(k["valuta"]) or 0)) if antal else k["min"] * (fx(k["valuta"]) or 0)
        c = min(c, belopp_sek * k["max_andel"]) if belopp_sek else c
    else:
        andel, minst, v = k
        c = max(belopp_sek * andel, minst * (fx(v) or 0))
    vx = belopp_sek * M["vaxling"] if valuta_for(m) != "SEK" else 0.0
    if salj and m == "us":
        c += belopp_sek * 0.00002                              # SEC-avgiften vid sälj i USA
    tot = c + vx
    return dict(courtage=c, vaxling=vx, totalt=tot, andel=tot / belopp_sek if belopp_sek else None, klass=klass)


def tur_och_retur(maklare, symbol, belopp_sek, valutor, klass=None, pris=None):
    """Köp och sälj av samma belopp, som andel av beloppet."""
    a = avgift(maklare, symbol, belopp_sek, valutor, klass, pris)
    b = avgift(maklare, symbol, belopp_sek, valutor, klass, pris, salj=True)
    return (a["totalt"] + b["totalt"]) / belopp_sek if belopp_sek else None


def maklare():
    return list(cfg()["maklare"])

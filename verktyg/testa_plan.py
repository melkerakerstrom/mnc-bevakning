"""Prövar köp- och säljplanen på påhittade kurser där facit räknas för hand.  python verktyg/testa_plan.py"""
import datetime as dt
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from motor import rekommendationer as R  # noqa: E402

N, START = 700, "2024-01-02"
DAGAR = [t for t in pd.bdate_range(START, periods=1100) if t not in {x for y in range(2024, 2029) for x in R.helger("Stockholm", y)}][:N]
IX = pd.DatetimeIndex(DAGAR)
SIG = 300                                                     # signaldag


def kor(l, bana, lagsta=None, hogsta=None, steg=1, slut=N, rang=.9):
    """Aktien X följer bana (från signaldagen), nio andra aktier står stilla."""
    rng = np.random.default_rng(1)
    c = 100 * np.exp(np.cumsum(rng.normal(0, .01, N)))
    c = c / c[SIG] * 100
    c[:SIG] = np.minimum(c[:SIG], 100 * (1 + .0003) ** (np.arange(SIG) - SIG))      # svagt uppåt före signalen
    c[SIG:] = 100 * np.maximum([bana(k) for k in range(N - SIG)], .1)
    A = pd.DataFrame({"X": c, **{f"S{i}": np.full(N, 50.0) for i in range(9)}}, IX)
    lag = pd.DataFrame(1.0, IX, A.columns)
    hog = lag.copy()
    for k, v in (lagsta or {}).items():
        lag.iloc[SIG + k, 0] = v / A.iloc[SIG + k, 0]
    for k, v in (hogsta or {}).items():
        hog.iloc[SIG + k, 0] = v / A.iloc[SIG + k, 0]
    p = dict(lista=l, s="X", signal=str(IX[SIG].date()), listad=str(IX[SIG].date()), status="ny", kop_dag=None, v=1.0, b=1.0, rang=rang)
    st = dict(poster=[p], version=R.VERSION, start="2024-01-01")
    u = pd.DataFrame(dict(namn=A.columns, bors="Stockholm", avanza=1.0), A.columns)
    for n in list(range(SIG, slut, steg)) + [slut - 1]:
        g = R.Granskning.__new__(R.Granskning)
        g.u, g.st, g.B = u, st, R._json("rek_bevis.json")
        a = A.iloc[:n + 1]
        m = R.signaler(a, a, a * 0 + 1e6, False)
        g.mat = {"Stockholm": dict(m, lag=lag.iloc[:n + 1], hog=hog.iloc[:n + 1])}
        g.folj_upp()
    s60 = float(np.log(A.X).diff().rolling(60, min_periods=45).std().iloc[SIG])
    return p, s60, A.X


def lika(a, b, tol=1e-6):
    assert abs(a - b) <= tol * max(1, abs(b)), (a, b)


for steg in (1, 3):                                            # samma svar oavsett om en körning hoppas över
    # 1. raket: köps på stängningen dagen efter, säljs dag 63 när den inte är stark
    p, _, x = kor("kort", lambda k: 1 + .001 * k if k < 30 else 1.03 - .003 * (k - 30), steg=steg)
    assert p["kop_dag"] == str(IX[SIG + 1].date()) and p["ut_dag"] == str(IX[SIG + 64].date()) and p["status"] == "avslutad", p
    lika(p["v"], x.iloc[SIG + 64] / x.iloc[SIG + 1])
    # 2. raket som fortsätter stiga: förlängs tre gånger och säljs efter 252 dagar
    p, _, x = kor("kort", lambda k: 1.002 ** k, steg=steg)
    assert p["forlangd"] == 3 and p["ut_dag"] == str(IX[SIG + 1 + 252].date()) and "Längsta" in p["ut_skal"], p
    lika(p["v"], x.iloc[SIG + 253] / x.iloc[SIG + 1])
    # 3. mellannivå: ordern går in dag 5 på dagens lägsta, till orderpriset
    p, s60, x = kor("medel", lambda k: 1.0005 ** k, lagsta={5: 80}, steg=steg)
    order = R.jamnt(100 * (1 - min(1.5 * s60, .06)))
    assert p["kop_dag"] == str(IX[SIG + 5].date()), p
    lika(p["kop_kurs"], order)
    # 4. mellannivå: ordern går aldrig in, köps sista dagen (21) på stängningen
    p, _, x = kor("medel", lambda k: 1.002 ** k, steg=steg)
    assert p["kop_dag"] == str(IX[SIG + 21].date()), p
    lika(p["kop_kurs"], x.iloc[SIG + 21])
    # 5. rusar över taket före sista dagen: köps aldrig
    p, _, _ = kor("medel", lambda k: 1 if k == 0 else 1.3, steg=steg)
    assert p["status"] == "avslutad" and not p["kop_dag"], p
    # 6. nödbroms: faller 25 % dag 40, säljs på stängningen dag 41
    p, _, x = kor("lang", lambda k: 1.0 if k == 0 else .97 if k < 40 else .74, steg=steg)
    assert p["ut_dag"] == str(IX[SIG + 41].date()) and "Nödbroms" in p["ut_skal"], p
    lika(p["v"], x.iloc[SIG + 41] / p["kop_kurs"])
    lika(p["prov_v"], p["v"] - 1)                              # bromsade affärer räknas med när förväntan rättas
    # 7. långsiktig och stark: förlängs ett halvår efter dag 252
    p, _, _ = kor("lang", lambda k: 1.002 ** k, steg=steg)
    assert p.get("forlangd", 0) >= 1 and p["status"] == "aktiv", p
    # 8. säljtrigger: når nivån på dagens högsta dag 20, hälften säljs där och resten på säljdagen
    p, s60, x = kor("kort", lambda k: 1 + .001 * k if k < 30 else 1.03 - .003 * (k - 30), hogsta={20: 200}, steg=steg)
    assert p["halv"]["dag"] == str(IX[SIG + 20].date()) and p["ut_dag"] == str(IX[SIG + 64].date()), p
    niva = round(3 * (s60 * float(np.log(x).diff().rolling(252, min_periods=200).std().iloc[SIG + 1]) * 63) ** .5, 2)
    assert abs(p["trigger"] - niva) <= .011, (p["trigger"], niva)
    lika(p["halv"]["kurs"], p["kop_kurs"] * (1 + p["trigger"]))
    lika(R.utfall(p), .5 * p["trigger"] + .5 * (x.iloc[SIG + 64] / x.iloc[SIG + 1] - 1))
    # 9. samma bana utan toppen: triggern nås aldrig. Långsiktiga har ingen trigger
    p, _, x = kor("kort", lambda k: 1 + .001 * k if k < 30 else 1.03 - .003 * (k - 30), steg=steg)
    assert "halv" not in p and abs(R.utfall(p) - p["v"] + 1) < 1e-12, p
    p, _, _ = kor("lang", lambda k: 1.002 ** k, steg=steg)
    assert p["trigger"] is None and "halv" not in p, p
for x, y in ((29.88, 29.8), (314.67, 314), (1.956, 1.95), (0.8149, .814), (1234, 1230)):
    lika(R.jamnt(x), y)
lika(R.sakerhet(.02, .02)["poang"], round(100 / (1 + np.exp(.658 + 1.555 * np.log(.02 * 252 ** .5)))))
# förväntad avkastning: delarna summerar, lugn aktie ger smalare spann och mindre chans till förlust, starkare och bättre bolag ger högre snitt
M = R._json("rek_bevis.json")["vantad"]["modell"]
for l in R.LISTOR:
    L = M["listor"][l]
    n, lugn, vild = (R.vantad(M, l, v, v, L["m_styrka"], L["m_bolag"]) for v in (.02, .01, .04))
    lika(n["snitt"], (1 + M["marknad"]) ** (L["dagar"] / 252) - 1 + L["forsprang"])
    lika(n["snitt"], sum(n["delar"].values()))
    assert vild["lag_utan_broms"] < n["lag_utan_broms"] < lugn["lag_utan_broms"] < lugn["median"] < lugn["hog"] < n["hog"] < vild["hog"]
    assert lugn["forlust"] < n["forlust"] < vild["forlust"] and (l == "kort" or vild["lag"] == -R.BROMS_GOLV)
    assert R.vantad(M, l, .02, .02, 1, 1)["snitt"] > n["snitt"] > R.vantad(M, l, .02, .02, .5, 0)["snitt"]
    lika(R.vantad(M, l, .02, np.nan, None, None)["snitt"], n["snitt"])
    z, h = np.array(M["horisont"][str(L["dagar"])]["z"]), M["horisont"][str(L["dagar"])]["sigma"]      # formeln en gång till, från grunden
    s_ = np.exp(h[0] + (h[1] + h[2]) * np.log(.02 * 252 ** .5)) * (L["dagar"] / 252) ** .5
    lika(n["median"], (1 + n["snitt"]) * np.exp(-s_ ** 2 / 2 + s_ * z[50]) - 1)
    lika(n["hog"], (1 + n["snitt"]) * np.exp(-s_ ** 2 / 2 + s_ * z[90]) - 1)
p, _, x = kor("medel", lambda k: 1.002 ** k)
assert p["vantad"] and .02 < p["vantad"]["snitt"] < .12 and abs(p["prov_v"] - (x.iloc[SIG + 21 + 126] / x.iloc[SIG + 21] - 1)) < 1e-9, p


# --------------------------------------------------------------------------- egna innehav och köporder
def granskning(bana, hog=None, lag=None, slut=200, splitar=(), l="medel", poster=()):
    """En granskning där aktien X följer bana(k) från dag SIG och börsen i övrigt står stilla. splitar: [(steg, kvot)], kurserna är som hos Yahoo omräknade bakåt."""
    n = SIG + slut + 1
    c = np.r_[[100 * .9997 ** (SIG - i) * (1 + .01 * (-1) ** i) for i in range(SIG)], [100 * bana(k) for k in range(slut + 1)]]
    A = pd.DataFrame({"X": c, **{f"S{i}": np.full(n, 50.0) for i in range(9)}}, IX[:n])
    H, L = pd.DataFrame(1.0, A.index, A.columns), pd.DataFrame(1.0, A.index, A.columns)
    for k, v in (hog or {}).items():
        H.iloc[SIG + k, 0] = v / c[SIG + k]
    for k, v in (lag or {}).items():
        L.iloc[SIG + k, 0] = v / c[SIG + k]
    g = R.Granskning.__new__(R.Granskning)
    g.u, g.nu, g.akt = pd.DataFrame(dict(namn=A.columns, bors="Stockholm", valuta="SEK"), A.columns), dt.datetime(2030, 1, 1), {}
    g.mat = {"Stockholm": dict(R.signaler(A, A, A * 0 + 1e6, False), hog=H, lag=L)}
    ra = pd.DataFrame(dict(C=c, A=c), A.index)
    ra.attrs["splitar"] = [(str(IX[SIG + k].date()), q) for k, q in splitar]
    g.k = R.Kalla()
    g.k.d["kurs"] = {"X": ra, "BORTA.ST": ra, "TOM.ST": None}
    return g


D = lambda k: str(IX[SIG + k].date())  # noqa: E731
inn = lambda **x: dict(dict(s="X", lista="medel", valuta="SEK", antal=11, kop_dag=D(0), kop_kurs=100.0, tp_procent=.5, halv_sald=None), **x)  # noqa: E731
rad = lambda g, **x: R.innehav_besked([inn(**x)], g)[0]  # noqa: E731
lugn = lambda k: 1 + .0002 * k  # noqa: E731
b = rad(granskning(lugn, slut=50))
assert b["lage"] == "behall" and b["trigger_kurs"] == 150 and b["trigger_antal"] == 5 and b["prova_dag"] == R.handelsdag(D(0), 126, "Stockholm") and b["handelse"] is None, b
lika(b["utveckling"], .01), lika(b["varde"], 11 * 101), lika(b["broms_kurs"], 80, .01)
# triggern räknas från den egna köpkursen, inte från listans
b = rad(granskning(lugn, hog={30: 151}, slut=32))
assert b["lage"] == "salj_halften" and b["handelse"] == f"trigger:{D(30)}" and "Sälj 5 av dina 11 aktier" in b["text"], b
assert rad(granskning(lugn, hog={30: 151}, slut=32), kop_kurs=120.0)["lage"] == "behall"
assert rad(granskning(lugn, hog={30: 151}, slut=60))["lage"] == "behall"                       # toppen var kort och kursen föll tillbaka: ordern ligger kvar
b = rad(granskning(lugn, hog={30: 151}, slut=32), halv_sald=dict(dag=D(30), kurs=150, antal=5))
assert b["lage"] == "behall" and b["antal"] == 6 and "Hälften är såld" in b["text"], b
b = rad(granskning(lugn, hog={30: 151}, slut=32), antal=1)
assert b["lage"] == "behall" and "ensam aktie" in b["text"], b
assert rad(granskning(lugn, hog={30: 900}, slut=32), lista="lang")["trigger_kurs"] is None
# nödbroms från den egna köpkursen, aldrig för raketer, och släpper om kursen hämtar sig
fall = lambda k: 1 if k < 20 else .79  # noqa: E731
b = rad(granskning(fall, slut=22))
assert b["lage"] == "salj" and b["typ"] == "broms" and b["handelse"] == f"broms:{D(20)}" and b["salj_dag"] == R.handelsdag(D(22), 1, "Stockholm"), b
assert rad(granskning(fall, slut=22), kop_kurs=90.0)["lage"] == "behall" and rad(granskning(fall, slut=22), lista="kort")["typ"] != "broms"
assert rad(granskning(lambda k: 1 if k < 20 else .79 if k < 30 else .95, slut=40))["lage"] == "behall"
# säljdag: svag säljs, stark förlängs
b = rad(granskning(lambda k: 1 - .0005 * k, slut=126))
assert b["lage"] == "salj" and b["handelse"].startswith("tid:") and b["klarar"] < 3, b
b = rad(granskning(lambda k: 1 - .0005 * k, slut=120))
assert b["lage"] == "snart" and b["dagar_kvar"] <= 10, b
b = rad(granskning(lambda k: 1.001 ** k, slut=130))
assert b["lage"] == "behall" and b["typ"] == "forlangd" and b["forlangd"] == 1 and b["prova_dag"] == R.handelsdag(R.handelsdag(D(0), 126, "Stockholm"), 126, "Stockholm"), b
# split 2:1 efter köpet: 11 aktier för 200 kr är 22 för 100. Har användaren redan räknat om ändras inget
g = granskning(lugn, hog={30: 151}, slut=32, splitar=[(10, 2.0)])
b, b2 = rad(g, kop_kurs=200.0), rad(g, kop_kurs=100.0, antal=22)
assert b["split"] == 2 and b["trigger_kurs"] == 150 and b["antal"] == 22 and b["trigger_antal"] == 11 and b2["split"] is None and b2["trigger_kurs"] == 150 and b2["antal"] == 22, (b, b2)
# aktier utanför listorna och trasiga rader fäller inte resten
r = R.innehav_besked([inn(s="BORTA.ST"), inn(s="TOM.ST"), dict(s="X", lista="medel"), inn()], granskning(lugn, slut=50))
assert [x["lage"] for x in r] == ["behall", "saknas", "saknas", "behall"] and len(r[0]["krav"]) == 2, r
# köporder
best = lambda g, **x: R.order_besked([dict(dict(s="X", lista="medel", valuta="SEK", antal=10, order_kurs=97.0, lagd_dag=D(0)), **x)], g)[0]  # noqa: E731
assert best(granskning(lugn, slut=5))["lage"] == "giltig" and best(granskning(lugn, slut=21))["lage"] == "for_sent"
b = best(granskning(lugn, lag={3: 96.5}, slut=5))
assert b["lage"] == "gick_in" and b["handelse"] == f"gick_in:{D(3)}", b
assert best(granskning(lugn, lag={0: 96.5}, slut=5))["lage"] == "giltig"                          # samma dag som ordern lades räknas inte
# --------------------------------------------------------------------------- utan granskning ska felet vara tydligt
R.SENASTE = None
try:
    R.innehav_besked([inn()])
    raise AssertionError("borde ha klagat")
except RuntimeError:
    pass
print("alla planprov godkända")

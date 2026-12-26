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


def kor(l, bana, lagsta=None, steg=1, slut=N, rang=.9):
    """Aktien X följer bana (från signaldagen), nio andra aktier står stilla."""
    rng = np.random.default_rng(1)
    c = 100 * np.exp(np.cumsum(rng.normal(0, .01, N)))
    c = c / c[SIG] * 100
    c[:SIG] = np.minimum(c[:SIG], 100 * (1 + .0003) ** (np.arange(SIG) - SIG))      # svagt uppåt före signalen
    c[SIG:] = 100 * np.maximum([bana(k) for k in range(N - SIG)], .1)
    A = pd.DataFrame({"X": c, **{f"S{i}": np.full(N, 50.0) for i in range(9)}}, IX)
    lag = pd.DataFrame(1.0, IX, A.columns)
    for k, v in (lagsta or {}).items():
        lag.iloc[SIG + k, 0] = v / A.iloc[SIG + k, 0]
    p = dict(lista=l, s="X", signal=str(IX[SIG].date()), listad=str(IX[SIG].date()), status="ny", kop_dag=None, v=1.0, b=1.0, rang=rang)
    st = dict(poster=[p], version=R.VERSION, start="2024-01-01")
    u = pd.DataFrame(dict(namn=A.columns, bors="Stockholm", avanza=1.0), A.columns)
    for n in list(range(SIG, slut, steg)) + [slut - 1]:
        g = R.Granskning.__new__(R.Granskning)
        g.u, g.st, g.B = u, st, R._json("rek_bevis.json")
        a = A.iloc[:n + 1]
        m = R.signaler(a, a, a * 0 + 1e6, False)
        g.mat = {"Stockholm": dict(m, lag=lag.iloc[:n + 1])}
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
print("alla planprov godkända")

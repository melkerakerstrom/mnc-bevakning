"""Bygger config/statistik.json från strategiforskningens slutfiler (våra egna backtester)."""
import json, numpy as np, pandas as pd
S = "/mnt/project-files/strategi/karna/data/slut/"
A = pd.read_csv(S + "affarer.csv", parse_dates=["signal_datum", "in_datum", "ut_datum"])
def st(a):
    r = a.ret_netto.to_numpy()
    w, l = r[r > 0], r[r <= 0]
    yrs = (a.ut_datum.max() - a.in_datum.min()).days / 365.25
    return dict(n=int(len(r)), traff=float((r > 0).mean()), snitt=float(r.mean()), median=float(np.median(r)),
                pf=float(w.sum() / -l.sum()), median_vinst=float(np.median(w)), median_forlust=float(np.median(l)),
                p10=float(np.percentile(r, 10)), p90=float(np.percentile(r, 90)), sämst=float(r.min()),
                median_dagar=float(a.dagar.median()), per_ar=float(len(r) / yrs),
                orsak=a.orsak.value_counts(normalize=True).round(4).to_dict())
oos = A[A.signal_datum >= "2015-01-01"]
ut = dict(kalla="M.N.C. egen backtest, överlevnadsfritt S&P 500-universum (strategi/karna/data/slut)",
          oos=st(oos), hela=st(A), oos_period="2015–2026", hela_period="2000–2026")
vb = pd.read_csv(S + "affarer_stat.csv")
ut["vix_hinkar"] = vb[vb.grupp.str.startswith("VIX")][["grupp", "n", "trff", "ev", "pf"]].rename(columns={"trff": "traff", "ev": "snitt"}).to_dict("records")
ar = pd.read_csv(S + "ar.csv")
ut["ar"] = ar[["ar", "Motvikt", "S&P 500 (SPY)"]].rename(columns={"Motvikt": "motvikt", "S&P 500 (SPY)": "spy"}).to_dict("records")
nk = pd.read_csv(S + "nyckeltal.csv")
def nyck(serie, per):
    r = nk[(nk.serie == serie) & (nk.period == per)].iloc[0]
    return dict(cagr=float(r.cagr), vol=float(r.vol), sharpe=float(r.sharpe), mdd=float(r.mdd))
ut["nyckeltal"] = {p: dict(motvikt=nyck("Motvikt", p), spy=nyck("S&P 500 (SPY)", p)) for p in ["IS", "OOS", "Hela"]}
json.dump(ut, open("config/statistik.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps(ut["oos"], indent=1, ensure_ascii=False)); print(ut["nyckeltal"]["OOS"])

"""Bygger config/risknivaer.json (det appen och motorn behöver) ur risktrådens leverans.

Källa: /mnt/project-files/strategi/app/risk/ (risknivaer.json, data/nivaer_kurvor.csv, data/nivaer_ar.csv).
Parametrarna för reglerna ligger i motor/regler_app.py (genererad av risktrådens r08_export.py, kopieras oförändrad).
Kör: python verktyg/bygg_risk.py [källmapp]
"""
import json
import os
import sys

import pandas as pd

KALLA = sys.argv[1] if len(sys.argv) > 1 else "/mnt/project-files/strategi/app/risk"
UT = os.path.join(os.path.dirname(__file__), "..", "config", "risknivaer.json")
NYCKLAR = ["cagr", "vol", "sharpe", "mdd", "samsta_ar", "samsta_manad", "ar_pos", "affarer_ar", "traff", "snitt_affar",
           "exp_aterg", "exp_karna", "lan_snitt", "lan_max"]


def r(x, n=4):
    return None if x is None or pd.isna(x) else round(float(x), n)


def main():
    d = json.load(open(os.path.join(KALLA, "risknivaer.json"), encoding="utf-8"))
    nivaer = []
    for n in d["nivaer"]:
        p = n["parametrar"]
        st = {per: {k: r(v) for k, v in n["stats"]["fordrojning_0"][per].items() if k in NYCKLAR}
              for per in ("IS", "OOS", "Hela")}
        st1 = {per: {k: r(v) for k, v in n["stats"]["fordrojning_1"][per].items() if k in ("cagr", "sharpe", "mdd")}
               for per in ("OOS", "Hela")}
        nivaer.append(dict(
            niva=n["niva"], namn=n["namn"], beskrivning=n["beskrivning"], app_text=n["app_text"],
            karna_mult=p["karnmultipel"], platsvikt=p["platsvikt"], platser=p["platser"], vol_mal=p["vol_mal"],
            max_nya_per_dag=p["max_nya_dag"], brutto_tak=p["bruttotak"], havstang_max=p["havstangstak"],
            stop=dict(typ="atr", k=p["stop_k"], basis="stangning" if p["stop_typ"].startswith("st") else "intradag"),
            kvalitet_min=p["kvalitetskrav"], stats=st, stats_dag_efter=st1))
    spy = {per: {k: r(v) for k, v in d["jamforelse_spy"][per].items() if k in NYCKLAR} for per in ("IS", "OOS", "Hela")}
    info3 = {s["period"]: {k: r(s[k]) for k in ("cagr", "sharpe", "mdd")}
             for s in d["info_niva3_med_kvalitetskrav"]["stats"] if s.get("fordrojning") == 0}
    # månadskurvor (sista veckovärdet i varje månad), A1–A5 och SPY
    k = pd.read_csv(os.path.join(KALLA, "data", "nivaer_kurvor.csv"), parse_dates=["datum"]).set_index("datum")
    km = k[["A1", "A2", "A3", "A4", "A5", "SPY"]].resample("ME").last().dropna()
    kurvor = dict(datum=[x.strftime("%Y-%m") for x in km.index],
                  **{c: [round(float(v), 3) for v in km[c]] for c in km.columns})
    ar = pd.read_csv(os.path.join(KALLA, "data", "nivaer_ar.csv"))
    ar_ut = dict(ar=[int(x) for x in ar["ar"]], **{c: [r(v) for v in ar[c]] for c in ["A1", "A2", "A3", "A4", "A5", "SPY"]})
    ut = dict(
        version=d["version"], skapad=d["skapad"], kalibrerad=True,
        metod=dict(universum=d["metod"]["universum"], perioder=d["metod"]["perioder"], kostnad=d["metod"]["kostnad"],
                   lan=d["metod"]["lan"], isk=d["metod"]["isk"]),
        lanerantetillagg=0.015,
        nivaer=nivaer, spy=spy, niva3_med_kvalitetskrav=info3, kurvor=kurvor, ar=ar_ut,
        stop_loss=dict(regel="Sälj på stängningen om aktien stänger på eller under köpkursen − 4 × ATR(14). "
                             "Nivån sätts vid köpet och ligger fast.", slutsats=d["stop_loss"]["slutsats"]),
        take_profit=dict(regel="Sälj första dag aktien stänger över föregående dags högsta (högst 10 handelsdagar).",
                         slutsats=d["take_profit"]["slutsats"], **{kk: r(v) for kk, v in TP(d).items()}),
        havstang=dict(regel="Ingen hävstång per affär: inget kvalitetsmått höll för extra storlek.",
                      slutsats=d["havstang"]["slutsats"]),
        kvalitet=dict(regel="Nivå 1, 2, 4 och 5 köper bara aktier som rört sig mycket de senaste 20 dagarna "
                            "(20-dagars volatilitet över 60 % i årstakt). Där var studsen störst både 2000–2014 och 2015–2026.",
                      svol_grans=0.6),
    )
    with open(UT, "w", encoding="utf-8") as fh:
        json.dump(ut, fh, ensure_ascii=False, separators=(",", ":"))
    print("skrev", UT, os.path.getsize(UT), "byte")


def TP(d):
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
    from motor import regler_app as RA
    return {k: v for k, v in RA.TAKE_PROFIT.items()}


if __name__ == "__main__":
    main()

"""Bygger config/risknivaer.json (det appen och motorn visar om risknivåerna) ur strategitrådens leverans av
Motvikt 2.0.

Källa: /mnt/project-files/strategi/v2/data/ (nivaer_v2_app.json, nyckeltal.csv, affarer_klass.csv, kurvor.csv, ar.csv,
poang_kvintiler.csv). Reglerna själva ligger i motor/regler_v2.py (genererad av strategitrådens v06_export.py,
kopieras oförändrad). Motvikt 1.0 (motor/regler_app.py) finns kvar för bokföringen före regelbytet.
Kör: python verktyg/bygg_risk.py [källmapp]
"""
import json
import os
import sys

import pandas as pd

KALLA = sys.argv[1] if len(sys.argv) > 1 else "/mnt/project-files/strategi/v2"
UT = os.path.join(os.path.dirname(__file__), "..", "config", "risknivaer.json")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from motor import regler_v2 as RV  # noqa: E402

VARIANT = {"v1.0 (dagens)": "V1", "1 Försiktig": "A1", "2 Lugn": "A2", "3 Standard": "A3", "4 Offensiv": "A4",
           "5 Månen": "A5", "S&P 500 (SPY)": "SPY"}
PERIOD = {"Hela 2000–2026": "Hela", "IS 2000–2014": "IS", "OOS 2015–2026": "OOS"}
AR = {"IS": 15.0, "OOS": (pd.Timestamp("2026-12-15") - pd.Timestamp("2015-01-01")).days / 365.25}
AR["Hela"] = AR["IS"] + AR["OOS"]
NYCKLAR = ["cagr", "vol", "sharpe", "mdd", "samsta_ar", "basta_ar", "samsta_manad", "ar_pos", "exp_aterg", "exp_karna",
           "brutto_max", "lan_snitt", "lan_max"]
KLASSER = ["Svag", "Normal", "Stark", "Mycket stark"]


def r(x, n=4):
    return None if x is None or pd.isna(x) else round(float(x), n)


def main():
    D = os.path.join(KALLA, "data")
    app = json.load(open(os.path.join(D, "nivaer_v2_app.json"), encoding="utf-8"))
    nt = pd.read_csv(os.path.join(D, "nyckeltal.csv"))
    nt["v"] = nt.variant.map(VARIANT)
    nt["per"] = nt.period.map(PERIOD)
    ak = pd.read_csv(os.path.join(D, "affarer_klass.csv"))
    ak["v"] = ak.variant.map(VARIANT)

    def stats(v, lage="bas", nycklar=NYCKLAR):
        ut = {}
        for per in ("IS", "OOS", "Hela"):
            rad = nt[(nt.v == v) & (nt.lage == lage) & (nt.per == per)]
            if not len(rad):
                continue
            s = {k: r(rad.iloc[0][k]) for k in nycklar if k in rad.columns}
            a = ak[(ak.v == v) & ((ak.period == per) if per != "Hela" else True)]
            if len(a) and lage == "bas":
                n = a.n.sum()
                s.update(affarer_ar=r(n / AR[per], 1), traff=r((a.traff * a.n).sum() / n),
                         snitt_affar=r((a.snitt * a.n).sum() / n, 5), affarer=int(n))
            ut[per] = s
        return ut

    def klasser(v):
        ut = {}
        for k in KLASSER:
            a = ak[(ak.v == v) & (ak.period == "OOS") & (ak.klass == k)]
            if len(a):
                x = a.iloc[0]
                ut[k] = dict(n=int(x.n), snitt=r(x.snitt, 5), traff=r(x.traff), vikt=r(x.snittvikt))
        return ut

    nivaer = []
    for key, n in sorted(app["nivaer"].items(), key=lambda z: int(z[0])):
        niva = int(key)
        p = RV.parametrar(niva)
        assert all(abs(float(p[k]) - float(n["parametrar"][k])) < 1e-12 for k in ("platsvikt", "lam", "min_poang", "platser",
                                                                                  "max_nya_dag", "vol_mal", "bruttotak",
                                                                                  "karnmultipel", "stop_k")), niva
        nk = n["nyckeltal"]
        nivaer.append(dict(
            niva=niva, namn=n["namn"], beskrivning=n["text"], rekommenderad=niva == app["rekommenderad_niva"],
            karna_mult=p["karnmultipel"], platsvikt=p["platsvikt"], platser=p["platser"],
            vol_mal=p["vol_mal"] if p["vol_mal"] < 5 else None, max_nya_per_dag=p["max_nya_dag"],
            brutto_tak=p["bruttotak"], lam=p["lam"], min_poang=p["min_poang"], max_faktor=1 + p["lam"],
            min_vikt=r(p["min_vikt"], 5), stop=dict(typ="atr", k=p["stop_k"], basis="stangning"),
            stats=stats(f"A{niva}"), stats_dag_efter=stats(f"A{niva}", "1 dag sen", ["cagr", "sharpe", "mdd"]),
            fore_efter=dict(cagr_fore_2015=r(nk["cagr_fore_2015"]), cagr_efter_2015=r(nk["cagr_efter_2015"]),
                            cagr_efter_2015_1_dag_sen=r(nk["cagr_efter_2015_1_dag_sen"]),
                            mdd_efter_2015=r(nk["storsta_nedgang_efter_2015"])),
            tio_ar=dict(median=r(nk["tio_ar_median_cagr"]), p05=r(nk["tio_ar_p05_cagr"]),
                        risk_nedgang_30=r(nk["tio_ar_risk_nedgang_30"]), risk_nedgang_50=r(nk["tio_ar_risk_nedgang_50"])),
            klasser=klasser(f"A{niva}")))
    # veckokurvor -> månadskurvor (sista värdet i månaden)
    k = pd.read_csv(os.path.join(D, "kurvor.csv"), parse_dates=["Date"]).set_index("Date").rename(columns=VARIANT)
    km = k[["V1", "A1", "A2", "A3", "A4", "A5", "SPY"]].resample("ME").last().dropna()
    kurvor = dict(datum=[x.strftime("%Y-%m") for x in km.index],
                  **{c: [round(float(v), 3) for v in km[c]] for c in km.columns})
    ar = pd.read_csv(os.path.join(D, "ar.csv"))
    ar["v"] = ar.variant.map(VARIANT)
    aw = ar.pivot(index="ar", columns="v", values="avk").sort_index()
    ar_ut = dict(ar=[int(x) for x in aw.index], **{c: [r(v) for v in aw[c]] for c in ["V1", "A1", "A2", "A3", "A4", "A5", "SPY"]})
    kv = pd.read_csv(os.path.join(D, "poang_kvintiler.csv"))
    kv = kv[kv.period == "OOS"]
    ut = dict(
        version=app["version"], skapad=app["skapad"], kalibrerad=True, kalla=app["kalla"],
        rekommenderad=app["rekommenderad_niva"],
        metod=dict(universum="Historiska S&P 500-medlemmar (överlevnadsfritt), 2000–2026",
                   perioder="Inställt på 2000–2014, kontrollerat på 2015–2026",
                   kostnad="5 punkter per affär och sida, indexfond 3 punkter", lan="Kassaränta + 1,5 %",
                   isk="ISK-skatt på ökat lån räknad"),
        lanerantetillagg=RV.LANE_PASLAG,
        nivaer=nivaer, spy=stats("SPY"), v1=stats("V1"), kurvor=kurvor, ar=ar_ut,
        sakerhet=dict(
            regel="Säkerhetspoäng 0–100 per köpsignal ur tre saker på signaldagen: hur mycket aktien rört sig de senaste "
                  "20 dagarna, dagsrörelsen (ATR) i procent av kursen och hur nära dagens botten den stängde. Högre poäng = "
                  "större studs i snitt, men också större svängningar.",
            klasser=[dict(namn="Svag", fran=0, till=40), dict(namn="Normal", fran=40, till=70),
                     dict(namn="Stark", fran=70, till=90), dict(namn="Mycket stark", fran=90, till=100)],
            kvintiler=[dict(kvintil=int(x.kvintil), n=int(x.n), snitt=r(x.snitt, 5), traff=r(x.traff), pf=r(x.pf, 3))
                       for x in kv.itertuples()]),
        stop_loss=dict(regel="Sälj på stängningen om aktien stänger på eller under köpkursen − 4 × ATR(14). "
                             "Nivån sätts vid köpet och ligger fast."),
        take_profit=dict(regel="Sälj första dag aktien stänger över föregående dags högsta (högst 10 handelsdagar).",
                         **{kk: r(v) for kk, v in RV.TAKE_PROFIT.items()}),
        havstang=dict(regel="Bra affärer köps större (storleksfaktor upp till 1 + λ). Bara nivå 3 får låna: upp till 150 % "
                            "investerat när aktieaffärerna och indexfonden är aktiva samtidigt."),
    )
    with open(UT, "w", encoding="utf-8") as fh:
        json.dump(ut, fh, ensure_ascii=False, separators=(",", ":"))
    print("skrev", UT, os.path.getsize(UT), "byte")


if __name__ == "__main__":
    main()

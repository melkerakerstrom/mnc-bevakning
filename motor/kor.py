"""M.N.C. Bevakning – motorn som skannar marknaden och bygger appens data.

  python -m motor.kor skanna            en skanning: kurser, köplägen, beslut, publicering
  python -m motor.kor loop --minuter 80 skannar varannan minut under börsdagen och bokför efter stängning
  python -m motor.kor efter             bokför dagar som inte är bokförda (på officiell stängningskurs)

Miljövariabler: MNC_FAMILJEKOD (krypterar appens data), MNC_VAPID_PRIVATE (skickar notiser),
MNC_TILLSTAND (sökväg till tillståndsfilen), MNC_UT (mapp för publicerade filer).
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import time
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import krypto, portfolj as P, regler as R, risk, signaler as SG, yahoo as Y

ROT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
NY = ZoneInfo("America/New_York")
SE = ZoneInfo("Europe/Stockholm")
STRAT = json.load(open(os.path.join(ROT, "config", "strategi.json"), encoding="utf-8"))
KAL = json.load(open(os.path.join(ROT, "config", "kalender.json"), encoding="utf-8"))
STAT = json.load(open(os.path.join(ROT, "config", "statistik.json"), encoding="utf-8"))
APPCFG = json.load(open(os.path.join(ROT, "config", "app.json"), encoding="utf-8"))
STANGT = {pd.Timestamp(d).date() for d in KAL["stangt"]}
HALV = {pd.Timestamp(d).date() for d in KAL["halvdag_1300"]}
EXTRA = {"^GSPC": "2y", "^VIX": "3mo", "^IRX": "1mo", "SPY": "1y", "SEK=X": "1mo"}
VIX_GRANS = STRAT["atergang_aktier"]["vix_grans"]


def logg(*a):
    print(dt.datetime.now(SE).strftime("%H:%M:%S"), *a, flush=True)


# ----------------------------------------------------------------------------- kalender
def handelsdag(d):
    return d.weekday() < 5 and d not in STANGT


def nasta_handelsdag(d):
    d = d + dt.timedelta(days=1)
    while not handelsdag(d):
        d += dt.timedelta(days=1)
    return d


def sessionstider(d):
    """(öppning, beslutsfönster, MOC-gräns, stängning) som tidsstämplar i New York-tid för dag d."""
    o = dt.datetime.combine(d, dt.time(9, 30), NY)
    s = dt.datetime.combine(d, dt.time(13, 0) if d in HALV else dt.time(16, 0), NY)
    return o, s - dt.timedelta(minutes=30), s - dt.timedelta(minutes=KAL["moc_marginal_min"]), s


def fas(now):
    d = now.date()
    if not handelsdag(d):
        return "stangd", nasta_handelsdag(d)
    o, b, m, s = sessionstider(d)
    if now < o:
        return "fore", d
    if now < b:
        return "oppen", d
    if now < m:
        return "beslut", d
    if now < s:
        return "stangning", d
    return "efter", d


def se(t):
    return t.astimezone(SE).strftime("%H:%M")


# ----------------------------------------------------------------------------- tillstånd
def las_tillstand(fil, key):
    if not os.path.exists(fil):
        return {}
    with open(fil, encoding="utf-8") as fh:
        js = json.load(fh)
    if "ct" in js and key is not None:
        return krypto.dekryptera(js, key)
    return js


def skriv_json(fil, obj):
    os.makedirs(os.path.dirname(fil) or ".", exist_ok=True)
    tmp = fil + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"), default=_js)
    os.replace(tmp, fil)


def _js(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, (pd.Timestamp, dt.date, dt.datetime)):
        return str(o)[:10] if isinstance(o, (pd.Timestamp,)) else o.isoformat()
    return str(o)


def rena(o):
    """Byter NaN/inf mot None rekursivt så att JSON blir giltig för webbläsaren."""
    if isinstance(o, dict):
        return {k: rena(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [rena(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    if isinstance(o, np.bool_):
        return bool(o)
    if isinstance(o, pd.Timestamp):
        return str(o.date())
    return o


# ----------------------------------------------------------------------------- motorn
class Motor:
    def __init__(self, tillstand_fil, ut_dir, kod=None):
        self.fil = tillstand_fil
        self.ut = ut_dir
        self.key = krypto.nyckel(kod, APPCFG["salt"]) if kod else None
        self.st = las_tillstand(tillstand_fil, self.key)
        self.st.setdefault("nivaer", {})
        self.st.setdefault("notiser", {"skickade": []})
        self.st.setdefault("prenumeranter", [])
        self.hist = {}
        self.mem = None
        self.hamtad = None

    # --- data
    def hamta(self):
        t0 = time.time()
        self.mem = Y.medlemmar().set_index("ticker")
        agda = {p["ticker"] for n in self.st["nivaer"].values() for p in n.get("positioner", [])}
        syms = list(self.mem.index) + sorted(agda - set(self.mem.index))
        h, _ = Y.historik_alla(syms, "1y")
        for s, r in EXTRA.items():
            df, _ = Y.historik(s, r)
            if df is not None:
                h[s] = df
        lang = pd.read_csv(os.path.join(ROT, "config", "GSPC_lang.csv"), index_col=0, parse_dates=True)["Close"]
        g = h["^GSPC"]
        self.spx_lang = pd.concat([lang[lang.index < g.index[0]], g.Close]).sort_index()
        self.hist = h
        self.hamtad = dt.datetime.now(NY)
        logg(f"historik: {len(h)} symboler på {time.time() - t0:.0f} s")

    def uppdatera(self):
        t0 = time.time()
        q = Y.spark(list(self.hist.keys()))
        n = 0
        for s, rad in q.items():
            if s in self.hist:
                self.hist[s] = Y.uppdatera_idag(self.hist[s], rad)
                n += 1
        if "^GSPC" in q:
            g = self.hist["^GSPC"]
            self.spx_lang = pd.concat([self.spx_lang[self.spx_lang.index < g.index[0]], g.Close]).sort_index()
        logg(f"senaste kurser: {n} symboler på {time.time() - t0:.1f} s")
        return n

    # --- analys
    def analysera(self, dag=None, provisorisk=False, oro=None):
        """Köpläge för alla medlemmar på data t.o.m. 'dag' (provisorisk: lägg till en tom stapel för nästa session)."""
        rows = {}
        for tk in self.mem.index:
            df = self.hist.get(tk)
            if df is None:
                continue
            if dag is not None:
                df = df[df.index <= pd.Timestamp(dag)]
            if provisorisk and len(df):
                c = float(df.Close.iloc[-1])
                nd = df.index[-1] + pd.Timedelta(days=1)
                df = pd.concat([df, pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 0.0}, index=[nd])])
            a = SG.analys(df, oro)
            if a is not None:
                rows[tk] = a
        S = pd.DataFrame.from_dict(rows, orient="index")
        return S

    def marknad(self, dag, framat=False):
        """Marknadsläget för sessionen 'dag'. framat=True: läget inför nästa session (VIX = senaste stängning)."""
        vix = self.hist["^VIX"].Close
        spx = self.spx_lang[self.spx_lang.index <= pd.Timestamp(dag)]
        if framat:
            vix_forra = float(vix[vix.index <= pd.Timestamp(dag)].iloc[-1])
        else:
            vix_forra = float(vix[vix.index < pd.Timestamp(dag)].iloc[-1])
        vix_nu = float(vix[vix.index <= pd.Timestamp(dag)].iloc[-1])
        kw, k = R.karna_vikt(spx, STRAT["karna"]["sma"], STRAT["karna"]["vol_fonster"], STRAT["karna"]["max_vikt"])
        irx = float(self.hist["^IRX"].Close.iloc[-1]) if "^IRX" in self.hist else 4.0
        usdsek = float(self.hist["SEK=X"].Close.iloc[-1]) if "SEK=X" in self.hist else 10.0
        spx_chg = float(spx.iloc[-1] / spx.iloc[-2] - 1)
        return dict(vix=vix_nu, vix_forra=vix_forra, oro=vix_forra > VIX_GRANS, karna_vikt=kw, irx=irx, usdsek=usdsek,
                    spx_chg=spx_chg, trend_upp=k["spx"] > k["sma200"], **k)

    # --- nivåer
    def niva_st(self, n, start):
        key = str(n)
        if key not in self.st["nivaer"]:
            self.st["nivaer"][key] = P.ny(n, start)
        return self.st["nivaer"][key]

    def init_fran_papper(self, pap_dir):
        """Startar modellportföljerna från papperhandeln (nivå 3 = Motvikt). Övriga nivåer tar samma köp om de klarar
        nivåns kvalitetskrav, med nivåns storlek räknad på köpdagens S&P 500-vol."""
        pos = pd.read_csv(os.path.join(pap_dir, "positioner.csv"))
        nav = pd.read_csv(os.path.join(pap_dir, "nav.csv"))
        start = STRAT["paper"]["startkapital_usd"]
        dag = str(nav.datum.iloc[-1])
        for n in risk.NIVAER:
            st = P.ny(n, dag, start)
            for r in pos.itertuples():
                if r.delstrategi != "aktie" or r.ticker not in self.hist:
                    continue
                dk = pd.Timestamp(r.signal_datum)
                m = self.marknad(dk)
                h = self.hist[r.ticker][self.hist[r.ticker].index <= dk]
                a = SG.analys(h, True)
                kv = risk.kvalitet(a, m["vix_forra"], 1)
                if not risk.godkand(kv, n):
                    logg(f"nivå {n}: {r.ticker} klarar inte kvalitetskravet (vol {a['vol20']:.0%}), köps inte")
                    continue
                belopp = risk.platsvikt(n, m["vol20"]) * start
                andelar = belopp / float(r.in_kurs)
                st["kassa"] -= belopp * (1 + 5e-4)
                st["positioner"].append(dict(ticker=r.ticker, del_="aktie", signal_datum=r.signal_datum, in_datum=r.in_datum,
                                             in_kurs=float(r.in_kurs), andelar=andelar,
                                             stop=risk.stopniva(float(r.in_kurs), a["atr"], n), kval=kv, havstang=1.0,
                                             vikt=belopp / start, atr=a["atr"], svol=a["vol20"]))
                st["positioner"][-1]["del"] = st["positioner"][-1].pop("del_")
                st["transaktioner"].append(dict(datum=r.in_datum, ticker=r.ticker, del_="aktie", handling="köp", andelar=andelar,
                                                kurs=float(r.in_kurs), belopp=belopp, kostnad=belopp * 5e-4,
                                                orsak="återgång i oro (från papperhandeln)", avk=None))
                st["transaktioner"][-1]["del"] = st["transaktioner"][-1].pop("del_")
            st["nav"].append(dict(datum=dag, nav=P.nav(st, self.hist, dag), kassa=st["kassa"], karna=0.0,
                                  mr=P.mr_exp(st, self.hist, dag), n=len(st["positioner"])))
            st["senast_bokford"] = dag
            self.st["nivaer"][str(n)] = st
        logg("modellportföljer startade från papperhandeln", dag)

    # --- bokföring
    def bokfor_till(self, sista):
        """Bokför alla avslutade handelsdagar t.o.m. 'sista' som inte är bokförda (tar igen missade dagar)."""
        spy = self.hist["SPY"]
        gjort = {}
        for key, st in self.st["nivaer"].items():
            n = int(key)
            sb = pd.Timestamp(st["senast_bokford"]) if st.get("senast_bokford") else spy.index[-2]
            dagar = [d for d in spy.index if sb < d <= pd.Timestamp(sista)]
            for d in dagar:
                m = self.marknad(d)
                S = self.analysera(d, oro=m["oro"])
                g = P.bokfor(st, n, d, S, {k: v[v.index <= d] for k, v in self.hist.items()}, m["karna_vikt"], m["vol20"],
                             m["vix_forra"], m["irx"])
                if g:
                    gjort.setdefault(str(d.date()), {})[key] = g
                    logg(f"nivå {n} bokförd {d.date()}: köp {[t['ticker'] for t in g['kop']]} sälj {[t['ticker'] for t in g['salj']]}")
        return gjort

    # --- en skanning
    def skanna(self, now=None):
        now = now or dt.datetime.now(NY)
        f, d = fas(now)
        sista_stapel = self.hist["SPY"].index[-1].date()
        if f in ("fore", "stangd") or (f != "efter" and sista_stapel < d):
            # inför nästa session: senaste stängning + provisorisk stapel
            bas = pd.Timestamp(sista_stapel)
            m = self.marknad(bas, framat=True)
            S = self.analysera(bas, provisorisk=True, oro=m["oro"])
            vy = "nasta"
        else:
            bas = pd.Timestamp(d)
            m = self.marknad(bas)
            S = self.analysera(bas, oro=m["oro"])
            vy = "idag"
        self.gjort = {}
        if f == "efter" or (f in ("fore", "stangd") and sista_stapel >= self.senast_avslutad(now)):
            self.gjort = self.bokfor_till(pd.Timestamp(self.senast_avslutad(now)))
        beslut = {}
        for n in risk.NIVAER:
            st = self.niva_st(n, d)
            if f in ("oppen", "beslut", "stangning") and vy == "idag":
                lasa = f == "beslut"
                if f == "stangning" and (st.get("beslut") or {}).get("datum") == str(d):
                    b = st["beslut"]
                else:
                    b = P.besluta(st, n, d, S, self.hist, m["vol20"], m["vix_forra"], lasa=lasa)
            else:
                b = dict(datum=str(d), salj=[], kop=[], last=False)
            beslut[n] = b
        data = self.app_data(now, f, d, vy, m, S, beslut)
        return data

    def senast_avslutad(self, now):
        d = now.date()
        if handelsdag(d) and now >= sessionstider(d)[3] + dt.timedelta(minutes=15):
            return d
        d -= dt.timedelta(days=1)
        while not handelsdag(d):
            d -= dt.timedelta(days=1)
        return d

    # --- appens data
    def app_data(self, now, f, d, vy, m, S, beslut):
        o, b, mo, s = sessionstider(d)
        namn = self.mem["namn"].to_dict()
        sektor = self.mem["sektor"].to_dict()
        S = S.sort_values("score", ascending=False)
        kol = ["t", "namn", "sektor", "pris", "chg", "lage", "score", "trigger", "avst_pct", "avst_atr", "ibs", "rsi2",
               "poang", "atr", "forra_hog", "hog", "lag", "l9", "signal", "svol"]
        akt = [[tk, namn.get(tk, tk), sektor.get(tk, ""), r.pris, r.chg, r.lage, int(r.score), r.trigger, r.avst_pct,
                r.avst_atr, r.ibs, r.rsi2, int(r.poang), r.atr, r.forra_hog, r.hog, r.lag, r.l9, bool(r.signal), r.vol20]
               for tk, r in S.iterrows()]
        tider = dict(datum=str(d), oppnar_se=se(o), beslut_se=se(b), moc_se=se(mo), stanger_se=se(s), halvdag=d in HALV,
                     nasta=str(nasta_handelsdag(d)), oppnar_unix=int(o.timestamp()), beslut_unix=int(b.timestamp()),
                     moc_unix=int(mo.timestamp()), stanger_unix=int(s.timestamp()))
        no = nasta_handelsdag(d)
        tider["nasta_oppnar_unix"] = int(sessionstider(no)[0].timestamp())
        tider["nasta_oppnar_se"] = se(sessionstider(no)[0])
        m = dict(m, oro_imorgon=(m["vix"] > VIX_GRANS) if (vy == "idag" and f == "efter") else None)
        rubrik, text = fas_text(f, tider, m)
        valda = set(S.index[S.lage.isin(["kop", "nara"])])
        for nst in self.st["nivaer"].values():
            valda |= {p["ticker"] for p in nst["positioner"] if p["del"] == "aktie"}
        serier = {tk: [round(float(x), 2) for x in self.hist[tk].Close.tail(30)] for tk in valda if tk in self.hist}
        niv = {}
        for n in risk.NIVAER:
            niv[str(n)] = self.niva_data(n, d, vy, f, m, S, beslut[n], namn)
        return rena(dict(
            v=1, skapad=now.isoformat(), skapad_unix=int(now.timestamp()), skapad_se=now.astimezone(SE).strftime("%Y-%m-%d %H:%M"),
            fas=f, vy=vy, rubrik=rubrik, text=text, tider=tider, marknad=m, kolumner=kol, aktier=akt,
            antal=dict(kop=int((S.lage == "kop").sum()), nara=int((S.lage == "nara").sum()),
                       bevaka=int((S.lage == "bevaka").sum()), avvakta=int((S.lage == "avvakta").sum()),
                       signal=int(S.signal.sum()), totalt=len(S)),
            nivaer=niv, risk=risk.offentlig(), statistik=STAT, serier=serier,
            prenumeranter=[p["id"] for p in self.st.get("prenumeranter", [])],
            kalla="Kurser: Yahoo Finance (siffror, ca 0–2 min fördröjning). Signaler och råd: M.N.C:s egna regler och backtester."))

    def niva_data(self, n, d, vy, f, m, S, b, namn):
        st = self.st["nivaer"][str(n)]
        nst = risk.NIVAER[n]["stats"]["OOS"]
        hogd_kolumn = "hog" if (vy == "nasta" or f == "efter") else "forra_hog"
        kop = []
        for k in b["kop"]:
            r = S.loc[k["ticker"]] if k["ticker"] in S.index else None
            kurs = float(r.pris) if r is not None else k["kurs"]
            atr = float(r.atr) if r is not None else k.get("atr")
            stop = risk.stopniva(kurs, atr, n)
            rk, rk_bra = risk.riktkurs(kurs, atr)
            kop.append(dict(t=k["ticker"], namn=namn.get(k["ticker"], k["ticker"]), kurs=kurs, vikt=k["vikt"],
                            havstang=k.get("havstang", 1.0), kval=k.get("kval"), stop=stop,
                            stop_pct=(stop / kurs - 1) if stop else None,
                            tp=float(r.hog) if r is not None else None, riktkurs=rk, riktkurs_bra=rk_bra,
                            mal_pct=risk.CFG["take_profit"]["median_vinst_pct"],
                            mal_dagar=risk.CFG["take_profit"]["median_dagar"],
                            salj_senast=str(SG.lagg_till_handelsdagar(d, 10, STANGT).date()),
                            vinstchans=nst.get("traff"), snitt=nst.get("snitt_affar"), atr=atr,
                            svol=float(r.vol20) if r is not None else k.get("svol"),
                            trigger=float(r.trigger) if r is not None else None))
        salj = [dict(t=s["ticker"], namn=namn.get(s["ticker"], s["ticker"]), orsak=s["orsak"], kurs=s.get("kurs"))
                for s in b["salj"]]
        saljes = {s["t"] for s in salj}
        pos = []
        for p in st["positioner"]:
            if p["del"] != "aktie":
                continue
            tk = p["ticker"]
            df = self.hist.get(tk)
            pris = float(df.Close.iloc[-1]) if df is not None else p["in_kurs"]
            r = S.loc[tk] if tk in S.index else None
            tp = float(r[hogd_kolumn]) if r is not None else None
            dag_nr = SG.handelsdagar_efter(df, p["signal_datum"], df.index[-1]) if df is not None else 0
            status, orsak = ("salj", next(s["orsak"] for s in salj if s["t"] == tk)) if tk in saljes else ("behall", "")
            pos.append(dict(t=tk, namn=namn.get(tk, tk), in_datum=p["in_datum"], in_kurs=p["in_kurs"], pris=pris,
                            avk=pris / p["in_kurs"] - 1, vikt=p.get("vikt"), andelar=p["andelar"], dag=dag_nr, tp=tp,
                            stop=p.get("stop"), havstang=p.get("havstang", 1.0), status=status, orsak=orsak,
                            salj_senast=str(SG.lagg_till_handelsdagar(pd.Timestamp(p["signal_datum"]), 10, STANGT).date())))
        nv = risk.NIVAER[n]
        mal = risk.karnvikt(n, m["karna_vikt"], P.mr_exp(st, self.hist))
        kp = [p for p in st["positioner"] if p["del"] == "karna"]
        spy = self.hist["SPY"].Close.iloc[-1]
        karna_nu = sum(p["andelar"] for p in kp) * spy / P.nav(st, self.hist) if kp else 0.0
        aff = [dict(t=t["ticker"], namn=namn.get(t["ticker"], t["ticker"]), in_datum=t.get("in_datum"), ut_datum=t["datum"],
                    avk=t.get("avk"), orsak=t.get("orsak"), dagar=t.get("dagar"))
               for t in P.stangda_affarer(st)][-40:]
        spy_ser = self.hist["SPY"].Close
        navser = [[x["datum"], x["nav"]] for x in st["nav"]]
        spy0 = float(spy_ser[spy_ser.index <= pd.Timestamp(st["start"])].iloc[-1]) if len(navser) else None
        jmf = [[x["datum"], float(spy_ser[spy_ser.index <= pd.Timestamp(x["datum"])].iloc[-1]) / spy0 * st["startkapital"]]
               for x in st["nav"]] if spy0 else []
        return dict(niva=n, kop=kop, salj=salj, last=b.get("last", False), positioner=pos,
                    karna=dict(mal=mal, nu=karna_nu), nav=navser, spy=jmf, sammanfattning=P.sammanfatta(st),
                    nav_nu=P.nav(st, self.hist), affarer=aff, lediga=nv["platser"] - len(pos))

    # --- publicering
    def publicera(self, data):
        os.makedirs(self.ut, exist_ok=True)
        if self.key is not None:
            skriv_json(os.path.join(self.ut, "senaste.json"), krypto.kryptera(data, self.key))
            skriv_json(self.fil, krypto.kryptera(self.st, self.key))
        else:
            skriv_json(os.path.join(self.ut, "senaste.json"), data)
            skriv_json(self.fil, self.st)
        skriv_json(os.path.join(self.ut, "status.json"), dict(skapad=data["skapad"], skapad_unix=data["skapad_unix"],
                                                             fas=data["fas"], krypterad=self.key is not None))


def fas_text(f, t, m):
    oro = m["oro"]
    v = f"{m['vix_forra']:.1f}".replace(".", ",")
    lage = (f"Marknaden är orolig (VIX {v} i går), så strategin letar köp." if oro else
            f"Marknaden är lugn (VIX {v} i går), så strategin köper inga aktier i dag.")
    if f == "stangd":
        return "Börsen i New York är stängd", f"Nästa handelsdag är {t['nasta']}. {lage}"
    if f == "fore":
        return "Börsen öppnar " + t["oppnar_se"], f"Köpbesluten tas {t['beslut_se']}–{t['moc_se']}. {lage}"
    if f == "oppen":
        return "Börsen är öppen", f"Preliminärt läge. Besluten låses {t['beslut_se']}; lägg ordrar före {t['moc_se']}. {lage}"
    if f == "beslut":
        return "Dags att handla", f"Lägg dagens ordrar som stängningsorder (MOC) före {t['moc_se']}. {lage}"
    if f == "stangning":
        return "Börsen stänger " + t["stanger_se"], f"Ordertiden för stängningsorder har gått ut. {lage}"
    return "Börsen har stängt", f"Dagens affärer bokförs på stängningskursen. {lage}"


# ----------------------------------------------------------------------------- körning
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("lage", choices=["skanna", "loop", "efter", "init", "registrera"])
    ap.add_argument("--minuter", type=float, default=80)
    ap.add_argument("--intervall", type=float, default=120)
    ap.add_argument("--papper", default=None)
    ap.add_argument("--tid", default=None, help="låtsas att klockan är (New York), för test: 2026-12-17T15:35")
    a = ap.parse_args()
    fil = os.environ.get("MNC_TILLSTAND", os.path.join(ROT, "lokal", "tillstand.json"))
    ut = os.environ.get("MNC_UT", os.path.join(ROT, "lokal", "ut"))
    kod = os.environ.get("MNC_FAMILJEKOD") or None
    M = Motor(fil, ut, kod)
    from . import notiser as N
    if a.lage == "registrera":
        n = N.registreringar(M)
        logg("nya registreringar:", n)
        sen = os.path.join(ut, "senaste.json")
        if n and os.path.exists(sen):
            data = las_tillstand(sen, M.key)
            data["prenumeranter"] = [p["id"] for p in M.st.get("prenumeranter", [])]
            M.publicera(data)
        elif n:
            skriv_json(fil, krypto.kryptera(M.st, M.key) if M.key else M.st)
        return
    M.hamta()
    if a.lage == "init":
        M.init_fran_papper(a.papper)
        data = M.skanna()
        M.publicera(data)
        return
    if a.lage in ("skanna", "efter"):
        now = dt.datetime.fromisoformat(a.tid).replace(tzinfo=NY) if a.tid else None
        if a.lage == "skanna" and not a.tid:
            M.uppdatera()
        data = M.skanna(now)
        N.hantera(M, data)
        M.publicera(data)
        logg("klar:", data["fas"], data["antal"])
        return
    slut = time.time() + a.minuter * 60
    while True:
        t0 = time.time()
        now = dt.datetime.now(NY)
        f, d = fas(now)
        try:
            N.registreringar(M)
            if f in ("oppen", "beslut", "stangning") or (f == "efter" and now < sessionstider(d)[3] + dt.timedelta(minutes=40)):
                M.uppdatera()
            data = M.skanna(now)
            N.hantera(M, data)
            M.publicera(data)
            if os.environ.get("MNC_PUSH_KOMMANDO"):
                os.system(os.environ["MNC_PUSH_KOMMANDO"])
            logg("skanning klar:", f, data["antal"])
        except Exception as e:  # noqa: BLE001
            logg("FEL i skanningen:", repr(e))
            import traceback
            traceback.print_exc()
        klar = f == "efter" and now >= sessionstider(d)[3] + dt.timedelta(minutes=25)
        if time.time() > slut or klar or f in ("stangd",) or (f == "fore" and now < sessionstider(d)[0] - dt.timedelta(minutes=60)):
            break
        vanta = a.intervall if f in ("beslut", "stangning") else max(a.intervall, 120)
        time.sleep(max(5, vanta - (time.time() - t0)))


if __name__ == "__main__":
    main()

"""Modellportfölj per risknivå: beslut före stängning och bokföring på officiell stängningskurs.

Regelversionen väljs på datum (risk.ver): 1.0 till och med 2026-12-27, 2.0 därefter. Tidigare bokföring rörs inte.
  Exit (båda): första stängning över föregående dags högsta (take profit), annars stop loss på stängning
        (köpkurs − 4 ATR), annars efter 10 handelsdagar från signalen.
  Köp 2.0: aktier i läge "kop" (signal + orolig marknad) med säkerhetspoäng ≥ nivåns krav. Högst poäng först,
        vikt = platsvikt × min(1, vol_mal / S&P 500-vol) × storleksfaktor(poäng), högst N nya per dag, lediga
        platser, återgångens exponering ≤ bruttotak (150 % på nivå 3, annars 100 %).
  Köp 1.0: som 2.0 men stabil slumpad turordning, rörlighetskrav på nivå 1, 2, 4, 5 och ingen storleksfaktor.
  Kärna: S&P 500-fond med vikt = kärnvikt × nivåns multipel, högst bruttotak − återgångens exponering.
        Ombalanseras med 5 %-band. Kassa under noll = lån (kassaränta + 1,5 %).
Beslut som visats i beslutsfönstret (30–10 min före stängning) låses och bokförs på stängningskursen, så att
modellportföljen är exakt det appen sa åt dig att göra.
"""
import numpy as np
import pandas as pd

from . import risk
from .signaler import handelsdagar_efter, prioritet

KARNA = "SPY"


def ny(niva, start, kapital=100000.0):
    return dict(niva=niva, start=str(start), startkapital=kapital, kassa=kapital, positioner=[], transaktioner=[],
                nav=[], senast_bokford=None, beslut=None)


def _pris(hist, tk, dag=None):
    d = hist.get(tk)
    if d is None or not len(d):
        return None
    if dag is not None:
        d = d[d.index <= pd.Timestamp(dag)]
    return float(d.Close.iloc[-1]) if len(d) else None


def varde(st, hist, dag=None):
    v = 0.0
    for p in st["positioner"]:
        px = _pris(hist, p["ticker"], dag)
        v += p["andelar"] * (px if px is not None else p["in_kurs"])
    return v


def nav(st, hist, dag=None):
    return st["kassa"] + varde(st, hist, dag)


def mr_exp(st, hist, dag=None):
    n = nav(st, hist, dag)
    v = sum(p["andelar"] * (_pris(hist, p["ticker"], dag) or p["in_kurs"]) for p in st["positioner"] if p["del"] == "aktie")
    return v / n if n > 0 else 0.0


def exit_status(p, df, dag, niva, max_dagar=risk.MAX_DAGAR):
    """('salj', orsak, kurs) eller ('behall', '', None) för en återgångsposition, utvärderat på dagens senaste kurs.
    Ordning som i backtesten (regler_app.ska_salja): take profit -> stop loss på stängning -> tidsgräns."""
    d = df[df.index <= pd.Timestamp(dag)]
    if len(d) < 2 or d.index[-1] <= pd.Timestamp(p["in_datum"]):
        return "behall", "", None
    c, ph, lo = float(d.Close.iloc[-1]), float(d.High.iloc[-2]), float(d.Low.iloc[-1])
    stop = p.get("stop")
    if c > ph:
        return "salj", "målet nått", c
    if stop is not None:
        if risk.stopbasis(niva) == "intradag" and lo <= stop:
            op = float(d.Open.iloc[-1]) if pd.notna(d.Open.iloc[-1]) else stop
            return "salj", "stop loss", min(op, stop)
        if risk.stopbasis(niva) == "stangning" and c <= stop:
            return "salj", "stop loss", c
    if handelsdagar_efter(d, p["signal_datum"], dag) >= max_dagar:
        return "salj", "tidsgräns 10 dagar", c
    return "behall", "", None


def valj_kop(st, niva, dag, sig, hist, spx_vol20, vix_forra, salj_tickers=(), redan=None, kw=None):
    """Vilka aktier modellen köper (lista med dict) givet signaltabellen 'sig' (index = ticker), enligt
    regelversionen som gäller 'dag'."""
    if risk.ver(dag) == "1.0":
        return _valj_kop_v1(st, niva, dag, sig, hist, spx_vol20, vix_forra, salj_tickers, redan)
    return _valj_kop_v2(st, niva, dag, sig, hist, spx_vol20, salj_tickers, redan, kw)


def _exp_efter_salj(st, hist, salj_tickers, redan):
    navn = nav(st, hist)
    salj_v = sum(p["andelar"] * (_pris(hist, p["ticker"]) or p["in_kurs"]) for p in st["positioner"]
                 if p["del"] == "aktie" and p["ticker"] in salj_tickers) / navn if navn > 0 else 0.0
    return navn, mr_exp(st, hist) - salj_v + sum(r.get("vikt", 0) for r in redan.values())


def _valj_kop_v2(st, niva, dag, sig, hist, spx_vol20, salj_tickers=(), redan=None, kw=None):
    """2.0 (regler_v2, samma ordning som backtesten v2port/rlib._run): signaler i läge 'kop' får säkerhetspoäng,
    högst poäng först; vikt 0 (under poängkravet eller mindre än nivåns minsta vikt när bruttotaket krymper den)
    hoppas över; högst N nya per dag och lediga platser."""
    redan = redan or {}
    n = risk.param(niva, "2.0")
    agda = {p["ticker"] for p in st["positioner"]}
    mr_pos = [p for p in st["positioner"] if p["del"] == "aktie" and p["ticker"] not in salj_tickers]
    lediga = n["platser"] - len(mr_pos) - len(redan)
    max_nya = n["max_nya_per_dag"] - len(redan)
    kand = sig[(sig["lage"] == "kop") & ~sig.index.isin(list(agda) + list(redan))]
    if not len(kand) or lediga <= 0 or max_nya <= 0:
        return []
    rader = {tk: r for tk, r in zip(kand.index, kand.to_dict("records"))}
    sak = {tk: risk.sakerhet(r) for tk, r in rader.items()}
    ordning = risk.prioritet([dict(ticker=tk, sakerhet=sak[tk]["poang"]) for tk in rader], niva, dag)
    navn, exp = _exp_efter_salj(st, hist, salj_tickers, redan)
    ut = []
    for s in ordning:
        if len(ut) >= min(lediga, max_nya):
            break
        tk = s["ticker"]; r = rader[tk]; sk = sak[tk]
        w = risk.vikt(sk["poang"], niva, spx_vol20, exp)
        if w <= 0:
            continue
        karn_efter = risk.karnvikt(niva, kw, exp + w) if kw is not None else 0.0
        hv = risk.havstang_v2(sk["poang"], niva, spx_vol20, exp, karn_efter)
        exp += w
        ut.append(dict(ticker=tk, vikt=w, havstang=1.0, faktor=hv["storleksfaktor"], lan=hv["lan"], hav_text=hv["text"],
                       sakerhet=sk, kval=None, kurs=float(r["pris"]), atr=float(r["atr"]), svol=float(r["vol20"]),
                       ibs=float(r["ibs"]), stop=risk.stopniva(float(r["pris"]), float(r["atr"]), niva, "2.0"),
                       belopp=w * navn, aterg_efter=exp, karna_efter=karn_efter))
    return ut


def _valj_kop_v1(st, niva, dag, sig, hist, spx_vol20, vix_forra, salj_tickers=(), redan=None):
    """Vilka aktier modellen köper (lista med dict) givet signaltabellen 'sig' (index = ticker).
    Köp = läge 'kop' (signal i orolig marknad) och nivåns kvalitetskrav; turordning stabil slump; lediga platser,
    högst N nya per dag och bruttotaket gäller (regler_app.kopinstruktion)."""
    redan = redan or {}
    n = risk.param(niva, "1.0")
    agda = {p["ticker"] for p in st["positioner"]}
    mr_pos = [p for p in st["positioner"] if p["del"] == "aktie" and p["ticker"] not in salj_tickers]
    lediga = n["platser"] - len(mr_pos) - len(redan)
    max_nya = n["max_nya_per_dag"] - len(redan)
    kand = sig[(sig["lage"] == "kop") & ~sig.index.isin(list(agda) + list(redan))].copy()
    if not len(kand) or lediga <= 0 or max_nya <= 0:
        return []
    n_sig = int(sig["signal"].sum())
    kand["kval"] = [risk.kvalitet(r, vix_forra, n_sig) for r in kand.to_dict("records")]
    kand = kand[[risk.godkand(k, niva) for k in kand.kval]]
    if not len(kand):
        return []
    kand["prio"] = [prioritet(dag, t) for t in kand.index]
    kand = kand.sort_values("prio", ascending=False).head(min(lediga, max_nya))
    navn = nav(st, hist)
    salj_v = sum(p["andelar"] * (_pris(hist, p["ticker"]) or p["in_kurs"]) for p in st["positioner"]
                 if p["del"] == "aktie" and p["ticker"] in salj_tickers) / navn if navn > 0 else 0.0
    exp = mr_exp(st, hist) - salj_v + sum(r.get("vikt", 0) for r in redan.values())
    ut = []
    for tk, r in kand.iterrows():
        hav = risk.havstang(r.kval, niva)
        w = risk.platsvikt(niva, spx_vol20, "1.0") * hav
        w = min(w, max(0.0, n["brutto_tak"] - exp))
        if w < risk.min_vikt(niva, spx_vol20):
            break
        exp += w
        ut.append(dict(ticker=tk, vikt=w, havstang=hav, kval=r.kval, kurs=float(r.pris), atr=float(r.atr),
                       svol=float(r.vol20), stop=risk.stopniva(float(r.pris), float(r.atr), niva, "1.0"), belopp=w * navn))
    return ut


def besluta(st, niva, dag, sig, hist, spx_vol20, vix_forra, lasa, kw=None):
    """Dagens beslut (säljer och köper) på senaste kurs. lasa=True i beslutsfönstret: beslut låses och byggs på."""
    dag = str(pd.Timestamp(dag).date())
    tidigare = st.get("beslut") if (st.get("beslut") or {}).get("datum") == dag else None
    salj = {s["ticker"]: s for s in (tidigare or {}).get("salj", [])}
    kop = {k["ticker"]: k for k in (tidigare or {}).get("kop", [])}
    for p in st["positioner"]:
        if p["del"] != "aktie" or p["ticker"] in salj or p["ticker"] not in hist:
            continue
        s, orsak, kurs = exit_status(p, hist[p["ticker"]], dag, niva)
        if s == "salj":
            salj[p["ticker"]] = dict(ticker=p["ticker"], orsak=orsak, kurs=kurs, andelar=p["andelar"])
    nya = valj_kop(st, niva, dag, sig, hist, spx_vol20, vix_forra, salj_tickers=set(salj), redan=kop, kw=kw)
    for k in nya:
        kop[k["ticker"]] = k
    b = dict(datum=dag, salj=list(salj.values()), kop=list(kop.values()), last=bool(lasa or (tidigare or {}).get("last")))
    if lasa:
        st["beslut"] = b
    return b


def bokfor(st, niva, dag, sig, hist, kw, spx_vol20, vix_forra, irx, kostnad_bp=(5, 3)):
    """Bokför en handelsdag på stängningskurs. Använder låsta beslut om de finns, annars stängningens signaler."""
    dag_s = str(pd.Timestamp(dag).date())
    if st.get("senast_bokford") and st["senast_bokford"] >= dag_s:
        return None
    ver = risk.ver(dag_s)
    # ränta på kassan sedan förra bokföringen (låneränta om kassan är negativ, dvs. hävstång)
    if st["nav"]:
        sp = hist.get(KARNA)
        dagar = int(((sp.index > pd.Timestamp(st["senast_bokford"])) & (sp.index <= pd.Timestamp(dag))).sum()) if sp is not None else 1
        r = irx / 100 + (risk.lanerantetillagg() if st["kassa"] < 0 else 0)
        st["kassa"] *= (1 + r / 252) ** max(dagar, 0)
    b = st.get("beslut") if (st.get("beslut") or {}).get("datum") == dag_s else None
    if b is None:
        b = besluta(st, niva, dag_s, sig, hist, spx_vol20, vix_forra, lasa=False, kw=kw)
    gjort = dict(datum=dag_s, kop=[], salj=[], karna=None)
    behall = []
    saljes = {s["ticker"]: s for s in b["salj"]}
    for p in st["positioner"]:
        if p["del"] == "aktie" and p["ticker"] in saljes:
            s = saljes[p["ticker"]]
            px = s["kurs"] if s["orsak"] == "stop loss" and risk.stopbasis(niva) == "intradag" else _pris(hist, p["ticker"], dag)
            belopp = p["andelar"] * px
            k = belopp * kostnad_bp[0] / 1e4
            st["kassa"] += belopp - k
            avk = (belopp - k) / (p["andelar"] * p["in_kurs"] * (1 + kostnad_bp[0] / 1e4)) - 1
            t = dict(datum=dag_s, ticker=p["ticker"], del_="aktie", handling="sälj", andelar=p["andelar"], kurs=px,
                     belopp=belopp, kostnad=k, orsak=s["orsak"], avk=avk, in_datum=p["in_datum"], in_kurs=p["in_kurs"],
                     dagar=handelsdagar_efter(hist[p["ticker"]], p["in_datum"], dag))
            st["transaktioner"].append(t)
            gjort["salj"].append(t)
        else:
            behall.append(p)
    st["positioner"] = behall
    navn = nav(st, hist, dag)
    for kb in b["kop"]:
        tk = kb["ticker"]
        px = _pris(hist, tk, dag)
        if px is None or any(p["ticker"] == tk for p in st["positioner"]):
            continue
        belopp = kb["vikt"] * navn
        andelar = belopp / px
        k = belopp * kostnad_bp[0] / 1e4
        st["kassa"] -= belopp + k
        a = float(sig.loc[tk, "atr"]) if tk in sig.index else kb.get("atr")
        pos = dict(ticker=tk, del_="aktie", signal_datum=dag_s, in_datum=dag_s, in_kurs=px, andelar=andelar,
                   stop=risk.stopniva(px, a, niva, ver), kval=kb.get("kval"), havstang=kb.get("havstang", 1.0),
                   vikt=kb["vikt"], atr=a)
        if kb.get("sakerhet"):
            pos.update(sakerhet={k: kb["sakerhet"][k] for k in ("poang", "klass")}, faktor=kb.get("faktor"),
                       lan=kb.get("lan"), hav_text=kb.get("hav_text"))
        pos["del"] = pos.pop("del_")
        st["positioner"].append(pos)
        t = dict(datum=dag_s, ticker=tk, del_="aktie", handling="köp", andelar=andelar, kurs=px, belopp=belopp,
                 kostnad=k, orsak="återgång i oro", avk=None,
                 pos={kk: pos[kk] for kk in ("signal_datum", "stop", "kval", "havstang", "vikt", "atr", "sakerhet", "faktor",
                                             "lan", "hav_text") if kk in pos})
        st["transaktioner"].append(t)
        gjort["kop"].append(t)
    # kärnan
    navn = nav(st, hist, dag)
    mr = mr_exp(st, hist, dag)
    mal = risk.karnvikt(niva, kw, mr, ver)
    kp = [p for p in st["positioner"] if p["del"] == "karna"]
    har = sum(p["andelar"] for p in kp)
    px = _pris(hist, KARNA, dag)
    if px:
        nu_w = har * px / navn
        if abs(mal - nu_w) > 0.05 or (mal == 0 and har > 0) or (nu_w == 0 and mal > 0.05):
            diff = mal * navn / px - har
            k = abs(diff * px) * kostnad_bp[1] / 1e4
            st["kassa"] -= diff * px + k
            st["positioner"] = [p for p in st["positioner"] if p["del"] != "karna"]
            if mal > 0:
                st["positioner"].append(dict(ticker=KARNA, del_="karna", signal_datum=dag_s, in_datum=dag_s, in_kurs=px,
                                             andelar=har + diff, stop=None, kval=None, havstang=1.0, vikt=mal, atr=None))
                st["positioner"][-1]["del"] = st["positioner"][-1].pop("del_")
            t = dict(datum=dag_s, ticker=KARNA, del_="karna", handling="köp" if diff > 0 else "sälj", andelar=abs(diff),
                     kurs=px, belopp=diff * px, kostnad=k, orsak=f"kärnan till {mal:.0%} (från {nu_w:.0%})", avk=None)
            st["transaktioner"].append(t)
            gjort["karna"] = t
    for t in st["transaktioner"]:
        if "del_" in t:
            t["del"] = t.pop("del_")
        t.setdefault("v", ver)
    navn = nav(st, hist, dag)
    st["nav"].append(dict(datum=dag_s, nav=navn, kassa=st["kassa"], karna=mal, mr=mr_exp(st, hist, dag),
                          lan=max(0.0, -st["kassa"] / navn) if navn > 0 else 0.0,
                          n=len([p for p in st["positioner"] if p["del"] == "aktie"]), v=ver))
    st["senast_bokford"] = dag_s
    st["beslut"] = None
    return gjort


def stangda_affarer(st):
    return [t for t in st["transaktioner"] if t.get("handling") == "sälj" and t.get("del") == "aktie"]


def sammanfatta(st):
    a = stangda_affarer(st)
    r = np.array([t["avk"] for t in a], dtype=float) if a else np.array([])
    navs = [x["nav"] for x in st["nav"]]
    eq = np.array([st["startkapital"]] + navs, dtype=float)
    dd = float((eq / np.maximum.accumulate(eq) - 1).min()) if len(eq) else 0.0
    return dict(avkastning=float(eq[-1] / st["startkapital"] - 1), nav=float(eq[-1]), storsta_nedgang=dd,
                affarer=int(len(r)), traff=float((r > 0).mean()) if len(r) else None,
                snitt=float(r.mean()) if len(r) else None, dagar=len(navs))

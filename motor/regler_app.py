"""M.N.C. Motvikt – regler för appen: risknivå, stop loss, säljnivå (take profit), signalkvalitet, hävstång och
platsvikt. Rena funktioner utan I/O, så att livemotorn och appen kan importera dem direkt.

Parametrarna i blocket GENERERAT skrivs av kod/r08_export.py ur risknivaer.json (backtest på överlevnadsfria
S&P 500 2000–2026, se README.md). Ändra dem inte för hand.

Indata:
  df          DataFrame med kolumnerna High, Low, Close (dagsbarer, äldst först) t.o.m. dagen det gäller.
              Före stängning: dagens bar med senaste kurs som Close (samma som mnc_signal.py 'fore').
  signalrad   dict eller Series med minst: signal (bool, R2a + VIX>20), vix_forra, poang (0-7), n_signaler
              (antal aktiesignaler i universumet idag) och svol (aktiens 20-dagars vol i årstakt, 0,45 = 45 %).
              Saknas svol räknas den ur df med aktievol20(df).
  niva        risknivå 1-5 (3 = dagens Motvikt).
"""
import math

import numpy as np
import pandas as pd

# --- GENERERAT START (r08_export.py) ---
NIVAER = {
    1: {'namn': 'Försiktig', 'karnmultipel': 0.5, 'platsvikt': 0.05, 'platser': 10, 'vol_mal': 0.15, 'max_nya_dag': 2, 'bruttotak': 1.0, 'havstangstak': 1.0, 'stop_k': 4.0, 'kvalitetskrav': 1, 'stop_typ': 'stängning'},
    2: {'namn': 'Lugn', 'karnmultipel': 0.5, 'platsvikt': 0.05, 'platser': 15, 'vol_mal': 0.2, 'max_nya_dag': 3, 'bruttotak': 1.0, 'havstangstak': 1.0, 'stop_k': 4.0, 'kvalitetskrav': 1, 'stop_typ': 'stängning'},
    3: {'namn': 'Standard', 'karnmultipel': 1.0, 'platsvikt': 0.1, 'platser': 10, 'vol_mal': 0.2, 'max_nya_dag': 2, 'bruttotak': 1.0, 'havstangstak': 1.0, 'stop_k': 4.0, 'kvalitetskrav': 0, 'stop_typ': 'stängning'},
    4: {'namn': 'Offensiv', 'karnmultipel': 1.5, 'platsvikt': 0.1, 'platser': 15, 'vol_mal': 0.3, 'max_nya_dag': 2, 'bruttotak': 1.0, 'havstangstak': 1.0, 'stop_k': 4.0, 'kvalitetskrav': 1, 'stop_typ': 'stängning'},
    5: {'namn': 'Aggressiv', 'karnmultipel': 1.0, 'platsvikt': 0.1, 'platser': 15, 'vol_mal': 0.3, 'max_nya_dag': 3, 'bruttotak': 1.5, 'havstangstak': 1.0, 'stop_k': 4.0, 'kvalitetskrav': 1, 'stop_typ': 'stängning'},
}
KVALITET = {
    'vix': {'kol': 'vix_forra', 'kanter': [20, 25, 30, 40, None], 'etiketter': ['20–25', '25–30', '30–40', '>40'], 'hoger_sluten': False, 'haller': []},
    'poang': {'kol': 'poang', 'kanter': [1.5, 3.5, 4.5, 5.5, 7.5], 'etiketter': ['2–3', '4', '5', '6–7'], 'hoger_sluten': True, 'haller': []},
    'nsig': {'kol': 'n_signaler', 'kanter': [0.5, 2.5, 5.5, 15.5, 40.5, None], 'etiketter': ['1–2', '3–5', '6–15', '16–40', '>40'], 'hoger_sluten': True, 'haller': []},
    'svol': {'kol': 'svol', 'kanter': [0, 0.25, 0.4, 0.6, None], 'etiketter': ['<25 %', '25–40 %', '40–60 %', '>60 %'], 'hoger_sluten': True, 'haller': ['>60 %']},
}
TAKE_PROFIT = {'median_vinst_atr': 0.5694, 'p75_vinst_atr': 1.1079, 'median_vinst_pct': 0.0162, 'p75_vinst_pct': 0.0356, 'median_dagar': 3.0, 'median_till_saljniva_atr': 1.0121}
VIX_GRANS = 20.0
MAX_DAGAR = 10
# --- GENERERAT SLUT ---

KLASS = {0: "normal", 1: "bra"}          # 2 eller fler = "stark"


def _sv(x, n=2, tecken=False):
    """Tal med svenskt decimalkomma (och riktigt minustecken) för texter i appen."""
    s = f"{x:+.{n}f}" if tecken else f"{x:.{n}f}"
    return s.replace(".", ",").replace("-", "\u2212")


# ----------------------------------------------------------------------------- grunder
def parametrar(niva):
    """Parametrarna för en risknivå (1-5)."""
    n = int(niva)
    if n not in NIVAER:
        raise ValueError(f"risknivå måste vara 1-5, fick {niva}")
    return dict(NIVAER[n])


def atr14(df):
    """ATR(14) enligt Wilder på sista raden i df (samma som i backtesten)."""
    h, l, c = df["High"].astype(float), df["Low"].astype(float), df["Close"].astype(float)
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    a = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().iloc[-1]
    return float(a) if pd.notna(a) else float("nan")


def aktievol20(df):
    """Aktiens 20-dagars volatilitet i årstakt (log-avkastning), sista raden."""
    v = np.log(df["Close"].astype(float)).diff().rolling(20).std().iloc[-1] * math.sqrt(252)
    return float(v) if pd.notna(v) else float("nan")


def _hink(x, kanter, hoger_sluten):
    k = [math.inf if v is None else float(v) for v in kanter]
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    for i in range(len(k) - 1):
        if (k[i] < x <= k[i + 1]) if hoger_sluten else (k[i] <= x < k[i + 1]):
            return i
    return None


def _hamta(rad, nyckel, standard=None):
    try:
        v = rad[nyckel]
    except (KeyError, IndexError, TypeError):
        return standard
    return standard if v is None else v


# ----------------------------------------------------------------------------- signalkvalitet och hävstång
def kvalitet(signalrad, df=None):
    """Signalkvalitet = antal dimensioner (VIX, POÄNG, antal signaler, aktievol) där signalen ligger i en hink som
    höll både 2000-2014 och 2015-2026. Returnerar {'poang': 0-4, 'klass': 'normal'|'bra'|'stark', 'skal': [...]}."""
    q, skal = 0, []
    for dim, r in KVALITET.items():
        x = _hamta(signalrad, r["kol"])
        if x is None and dim == "svol" and df is not None:
            x = aktievol20(df)
        if x is None:
            continue
        i = _hink(float(x), r["kanter"], r["hoger_sluten"])
        if i is not None and r["etiketter"][i] in r["haller"]:
            q += 1
            skal.append(f"{dim}: {r['etiketter'][i]}")
    return {"poang": q, "klass": KLASS.get(q, "stark"), "skal": skal}


def havstang(kval, niva):
    """Hävstång (positionsstorlek × detta tal) för en affär. 1,0 = ingen hävstång.
    kval: kvalitetspoäng 0-4 eller dict från kvalitet(). Formel: 1 + (tak - 1) × min(kvalitet, 2) / 2."""
    q = kval["poang"] if isinstance(kval, dict) else int(kval)
    tak = parametrar(niva)["havstangstak"]
    return 1.0 + (tak - 1.0) * min(q, 2) / 2.0


# ----------------------------------------------------------------------------- storlek
def platsvikt(niva, spx_vol20):
    """Andel av kapitalet per ny återgångsaffär före hävstång: platsvikt × min(1, vol_mal / S&P 500:s 20d-vol).
    spx_vol20 i årstakt (0,30 = 30 %)."""
    p = parametrar(niva)
    if spx_vol20 is None or not spx_vol20 > 0:
        return p["platsvikt"]
    return p["platsvikt"] * min(1.0, p["vol_mal"] / float(spx_vol20))


def karnvikt(niva, karna_ra, aterg_exp=0.0):
    """Kärnans vikt i S&P 500: kärnmultipel × rå kärnvikt (mnc_signal.karna_vikt), men högst bruttotak − återgångens exponering."""
    p = parametrar(niva)
    return max(0.0, min(p["karnmultipel"] * float(karna_ra), p["bruttotak"] - float(aterg_exp)))


# ----------------------------------------------------------------------------- stop loss och säljnivå
def stopniva(df, in_kurs, niva):
    """Stop loss för en ny återgångsaffär. df = barer t.o.m. inköpsdagen. Nivån sätts vid köpet och ligger fast.
    Typ 'stängning': sälj på stängningen (MOC, kolla 15:40 New York) den dag kursen stänger på eller under nivån."""
    p = parametrar(niva)
    if not p["stop_k"]:
        return {"kurs": None, "k": None, "typ": None, "atr": None, "avstand_pct": None, "text": "Ingen stop loss på den här nivån."}
    a = atr14(df)
    kurs = float(in_kurs) - p["stop_k"] * a
    return {"kurs": kurs, "k": p["stop_k"], "typ": p["stop_typ"], "atr": a, "avstand_pct": kurs / float(in_kurs) - 1,
            "text": f"Sälj om aktien stänger på eller under {_sv(kurs)} ({_sv((kurs / float(in_kurs) - 1) * 100, 1)} %)."}


def saljniva(df):
    """Säljnivån för nästa handelsdag: sälj på stängningen om den är över dagens högsta (df t.o.m. idag)."""
    return float(df["High"].iloc[-1])


def take_profit(df, in_kurs, niva=3):
    """Take profit. Regeln är dynamisk: sälj första stängning över föregående dags högsta (inget fast mål klarade
    testet). Riktkurser visar vad en typisk och en bra affär historiskt sålts för."""
    a = atr14(df)
    s = saljniva(df)
    return {"saljniva": s, "regel": "Sälj när stängningen är över föregående dags högsta",
            "riktkurs": float(in_kurs) + TAKE_PROFIT["median_vinst_atr"] * a,
            "riktkurs_bra": float(in_kurs) + TAKE_PROFIT["p75_vinst_atr"] * a,
            "typisk_vinst_pct": TAKE_PROFIT["median_vinst_pct"], "typiska_dagar": TAKE_PROFIT["median_dagar"],
            "text": f"Sälj när aktien stänger över {_sv(s)}. Typisk affär: {_sv(TAKE_PROFIT['median_vinst_pct'] * 100, 1, True)} % på "
                    f"{TAKE_PROFIT['median_dagar']:.0f} dagar."}


def dagar_sedan(df, signal_datum):
    """Handelsdagar sedan signaldagen (enligt df:s index)."""
    return int((pd.DatetimeIndex(df.index) > pd.Timestamp(signal_datum)).sum())


def ska_salja(df, signal_datum, stop_kurs=None):
    """Säljbeslut för en öppen återgångsaffär på dagens (senaste) bar. Ordning som i backtesten:
    stängning över gårdagens högsta -> stop loss på stängning -> tidsstopp 10 handelsdagar efter signal.
    Returnerar (bool, orsak)."""
    if len(df) < 2:
        return False, ""
    c = float(df["Close"].iloc[-1])
    if c > float(df["High"].iloc[-2]):
        return True, "stängning över gårdagens högsta (take profit)"
    if stop_kurs is not None and c <= float(stop_kurs):
        return True, "stop loss"
    if dagar_sedan(df, signal_datum) >= MAX_DAGAR:
        return True, f"tidsstopp {MAX_DAGAR} dagar"
    return False, ""


# ----------------------------------------------------------------------------- köpbeslut
def ska_kopa(signalrad, niva, df=None):
    """True om signalen ska köpas på den här risknivån: R2a-signal i oro (VIX igår > 20) och kvalitet >= nivåns krav."""
    if not bool(_hamta(signalrad, "signal", False)):
        return False
    vix = _hamta(signalrad, "vix_forra")
    if vix is not None and float(vix) <= VIX_GRANS:
        return False
    return kvalitet(signalrad, df)["poang"] >= parametrar(niva)["kvalitetskrav"]


def kopinstruktion(df, signalrad, niva, nav, spx_vol20, aterg_exp=0.0, in_kurs=None):
    """Allt appen behöver för en köpinstruktion. nav = kapitalet, aterg_exp = andel av kapitalet som redan ligger i
    återgångsaffärer. Bruttotaket gäller: affären krymps om den annars skulle ta portföljen över taket."""
    p = parametrar(niva)
    kurs = float(df["Close"].iloc[-1]) if in_kurs is None else float(in_kurs)
    kv = kvalitet(signalrad, df)
    lev = havstang(kv, niva)
    w = platsvikt(niva, spx_vol20) * lev
    w = min(w, max(0.0, p["bruttotak"] - float(aterg_exp)))
    kop = ska_kopa(signalrad, niva, df) and w >= 0.25 * platsvikt(niva, spx_vol20)
    belopp = w * float(nav)
    st = stopniva(df, kurs, niva); tp = take_profit(df, kurs, niva)
    lan = max(0.0, float(aterg_exp) + w - 1.0) * float(nav)
    return {"kop": bool(kop), "niva": int(niva), "kurs": kurs, "vikt": w, "belopp": belopp,
            "antal": math.floor(belopp / kurs) if kurs > 0 else 0, "kvalitet": kv, "havstang": lev,
            "havstang_text": ("Nej, ingen hävstång." if lev <= 1.0 else f"Ja, {_sv(lev)}× vanlig storlek."),
            "lan_belopp": lan, "stop": st, "take_profit": tp, "tidsstopp_dagar": MAX_DAGAR,
            "ordertyp": "Köp på stängningskurs (MOC) senast 15:50 New York-tid"}

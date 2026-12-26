"""Kursdata från Yahoo Finance (bara siffror; all analys görs i motorn).

historik(sym)        Dagsdata som yfinance auto_adjust=True: OHLC justerad för split och utdelning.
                     Under handelsdagen ingår dagens ofärdiga stapel (senaste kurs, dagens högsta/lägsta).
historik_alla(syms)  Samma för många symboler parallellt.
spark(syms)          Senaste kurs, dagens högsta/lägsta och tid för upp till 20 symboler per anrop.
                     Används för de snabba skanningarna varannan minut.
timdagar(sym)        Dagsstaplar byggda av timstaplar (ojusterade). Fyller hål när Yahoos dagsdata saknar en dag.
"""
import os
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

import numpy as np
import pandas as pd
import requests

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) mnc-bevakning/1.0"}
CHART = "https://query2.finance.yahoo.com/v8/finance/chart/{}"
SPARK = "https://query1.finance.yahoo.com/v7/finance/spark"
NY = "America/New_York"
_S = requests.Session()
_S.headers.update(UA)


def _get(url, params, tries=5):
    for k in range(tries):
        try:
            r = _S.get(url, params=params, timeout=20)
        except requests.RequestException:
            time.sleep(2 + 3 * k)
            continue
        if r.status_code == 200:
            try:
                return r.json()
            except ValueError:
                pass
        elif r.status_code == 404:
            return None
        time.sleep(2 + 5 * k)
    return None


def historik(sym, range_="1y"):
    js = _get(CHART.format(quote(sym, safe="")), dict(range=range_, interval="1d", includeAdjustedClose="true",
                                                       events="div,split"))
    try:
        res = js["chart"]["result"][0]
    except (TypeError, KeyError, IndexError):
        return None, {}
    meta = res.get("meta", {})
    ts = res.get("timestamp")
    if not ts:
        return None, meta
    tz = meta.get("exchangeTimezoneName", NY)
    idx = pd.to_datetime(ts, unit="s", utc=True).tz_convert(tz).tz_localize(None).normalize()
    q = res["indicators"]["quote"][0]
    adj = (res["indicators"].get("adjclose") or [{}])[0].get("adjclose")
    df = pd.DataFrame({"Open": q.get("open"), "High": q.get("high"), "Low": q.get("low"), "Close": q.get("close"),
                       "Volume": q.get("volume")}, index=idx).astype(float)
    if adj is not None:
        f = pd.Series(adj, index=idx, dtype=float) / df["Close"]
        f = f.where(np.isfinite(f) & (f > 0), 1.0)
        for c in ("Open", "High", "Low", "Close"):
            df[c] = df[c] * f
    df = df[~df.index.duplicated(keep="last")].dropna(subset=["Close"])
    # Yahoo lämnar ibland High/Low tomma på dagens stapel: fyll med stängningen
    df["High"] = df[["High", "Close"]].max(axis=1)
    df["Low"] = df[["Low", "Close"]].min(axis=1)
    df.attrs["ticker"] = sym
    return df, meta


def timdagar(sym, range_="1mo"):
    """Dagsstaplar (Open, High, Low, Close) ihopsatta av 60-minutersstaplar, ojusterade, index = datum (New York)."""
    js = _get(CHART.format(quote(sym, safe="")), dict(range=range_, interval="60m", includePrePost="false"))
    try:
        res = js["chart"]["result"][0]
        ts = res["timestamp"]
        q = res["indicators"]["quote"][0]
    except (TypeError, KeyError, IndexError):
        return None
    idx = pd.to_datetime(ts, unit="s", utc=True).tz_convert(NY).tz_localize(None)
    df = pd.DataFrame({"Open": q.get("open"), "High": q.get("high"), "Low": q.get("low"), "Close": q.get("close")},
                      index=idx).astype(float).dropna(subset=["Close"])
    if not len(df):
        return None
    g = df.groupby(df.index.normalize())
    return pd.DataFrame({"Open": g.Open.first(), "High": g.High.max(), "Low": g.Low.min(), "Close": g.Close.last()})


def historik_alla(syms, range_="1y", tradar=8):
    syms = list(dict.fromkeys(syms))
    out, metas = {}, {}

    def f(s):
        time.sleep(0.05)
        return s, historik(s, range_)

    with ThreadPoolExecutor(tradar) as ex:
        for s, (df, meta) in ex.map(f, syms):
            if df is not None and len(df):
                out[s] = df
                metas[s] = meta
    return out, metas


def spark(syms, tradar=6):
    """{sym: dict(pris, hog, lag, volym, tid (unix), forra, namn)} för senaste handelsdagen."""
    syms = list(dict.fromkeys(syms))
    bitar = [syms[i:i + 20] for i in range(0, len(syms), 20)]

    def f(b):
        js = _get(SPARK, dict(symbols=",".join(b), range="1d", interval="1d"))
        rad = {}
        for r in ((js or {}).get("spark", {}) or {}).get("result") or []:
            try:
                m = r["response"][0]["meta"]
            except (KeyError, IndexError, TypeError):
                continue
            if m.get("regularMarketPrice") is None:
                continue
            rad[r["symbol"]] = dict(pris=float(m["regularMarketPrice"]), hog=m.get("regularMarketDayHigh"),
                                    lag=m.get("regularMarketDayLow"), volym=m.get("regularMarketVolume"),
                                    tid=int(m.get("regularMarketTime") or 0), forra=m.get("chartPreviousClose"),
                                    period=m.get("currentTradingPeriod"))
        return rad

    out = {}
    with ThreadPoolExecutor(tradar) as ex:
        for rad in ex.map(f, bitar):
            out.update(rad)
    return out


def uppdatera_idag(df, q):
    """Lägger in/uppdaterar dagens stapel i en historik med en spark-rad. Returnerar ny DataFrame."""
    if q is None or not q.get("tid"):
        return df
    dag = pd.Timestamp(q["tid"], unit="s", tz="UTC").tz_convert(NY).tz_localize(None).normalize()
    p = q["pris"]
    hog = max(float(q["hog"] or p), p)
    lag = min(float(q["lag"] or p), p)
    if len(df) and df.index[-1] > dag:
        return df
    df = df.copy()
    if len(df) and df.index[-1] == dag:
        df.loc[dag, "Close"] = p
        df.loc[dag, "High"] = max(hog, p)
        df.loc[dag, "Low"] = min(lag, p)
        if q.get("volym"):
            df.loc[dag, "Volume"] = float(q["volym"])
    else:
        df.loc[dag] = [p, hog, lag, p, float(q.get("volym") or 0)]
    df.attrs["ticker"] = getattr(df, "attrs", {}).get("ticker", "")
    return df


def medlemmar(cache=None):
    """Aktuella S&P 500-medlemmar med namn och sektor (Yahoo-symboler, punkt -> bindestreck).
    cache: csv-fil som skrivs vid lyckad hämtning och läses om källan inte svarar."""
    import io
    url = "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv"
    for k in range(4):
        try:
            r = _S.get(url, timeout=30)
            if r.status_code == 200:
                df = pd.read_csv(io.StringIO(r.text))
                df["ticker"] = df["Symbol"].str.replace(".", "-", regex=False)
                ut = df[["ticker", "Security", "GICS Sector"]].rename(
                    columns={"Security": "namn", "GICS Sector": "sektor"}).drop_duplicates("ticker")
                if len(ut) >= 450:
                    if cache:
                        os.makedirs(os.path.dirname(cache) or ".", exist_ok=True)
                        ut.to_csv(cache, index=False)
                    return ut
        except (requests.RequestException, KeyError, ValueError):
            pass
        time.sleep(3 + 5 * k)
    if cache:
        if os.path.exists(cache):
            print("medlemslistan: källan svarar inte, använder sparad lista", cache, flush=True)
            return pd.read_csv(cache)
    raise RuntimeError("kunde inte hämta medlemslistan")

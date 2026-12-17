"""Signalregler, identiska med forskningen (setups/aterGang/kod/regler.py, strategi/karna).

features(df)  egenskaper per dag: IBS, RSI(2), %b, 10-dagars lägsta m.m.
os_score(F)   översåldhetspoäng 0–7 (hur många av sju klassiska översåldhetssignaler som är tända).
atr(df, n)    Average True Range (Wilder).
Signalen i Motvikt: LAG10 (stängning = lägsta stängningen på 10 dagar) och IBS < 0,2.
"""
import numpy as np
import pandas as pd


def sma(x, n):
    return x.rolling(n, min_periods=n).mean()


def _wilder(x, n):
    return x.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def rsi(c, n):
    d = c.diff()
    g = _wilder(d.clip(lower=0), n)
    l = _wilder((-d).clip(lower=0), n)
    out = 100 - 100 / (1 + g / l.replace(0, np.nan))
    return out.where(~((l == 0) & g.notna()), 100.0)


def atr(df, n=14):
    c, h, l = df["Close"], df["High"], df["Low"]
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    return _wilder(tr, n)


def features(df):
    c, h, l = df["Close"], df["High"], df["Low"]
    F = pd.DataFrame(index=df.index)
    F["c"] = c
    F["rsi2"] = rsi(c, 2)
    F["crsi2"] = F["rsi2"] + F["rsi2"].shift(1)
    m20 = sma(c, 20)
    sd20 = c.rolling(20, min_periods=20).std()
    F["pctb"] = (c - (m20 - 2 * sd20)) / (4 * sd20)
    F["ibs"] = (c - l) / (h - l).replace(0, np.nan)
    dn = (c < c.shift(1)).astype(int)
    F["dn"] = dn.groupby((dn != dn.shift()).cumsum()).cumsum()
    mn = c.rolling(10, min_periods=10).min()
    F["low10"] = (c <= mn) & mn.notna()
    lr = np.log(c).diff()
    sdp = lr.rolling(20, min_periods=20).std().shift(1)
    F["z3"] = np.log(c / c.shift(3)) / (sdp * np.sqrt(3))
    F["h"] = h
    F["l"] = l
    return F


def os_score(F):
    parts = [F.rsi2 < 10, F.pctb < 0, F.ibs < 0.2, F.dn >= 3, F.low10, F.z3 < -2, F.crsi2 < 35]
    return sum(pd.Series(p, index=F.index).fillna(False).astype(int) for p in parts)


def karna_vikt(spx_close, sma_n=200, vol_n=20, max_vikt=1.0):
    """Kärnans vikt i S&P 500 = 1{stängning > SMA200} × min(1, expanderande median av 20d-vol / dagens 20d-vol)."""
    c = spx_close.dropna()
    v20 = np.log(c).diff().rolling(vol_n).std()
    med = v20.expanding(252).median()
    w = np.minimum(max_vikt, med / v20)
    up = c > c.rolling(sma_n).mean()
    return float((up * w).iloc[-1]), dict(spx=float(c.iloc[-1]), sma200=float(c.rolling(sma_n).mean().iloc[-1]),
                                          vol20=float(v20.iloc[-1] * np.sqrt(252)),
                                          vol_median=float(med.iloc[-1] * np.sqrt(252)))

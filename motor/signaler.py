"""Köpläge per aktie: signal, triggerpris, avstånd och färgkod.

Signalen (backtestad): aktien stänger på sitt lägsta på 10 dagar OCH i nedersta 20 % av dagens spann (IBS < 0,2),
en dag då VIX stängde över 20 dagen innan. Köp på stängningskursen.

Triggerpris = den högsta kurs där signalen är tänd just nu:
    min( lägsta stängning de 9 föregående dagarna , dagens lägsta + 0,2 × (dagens högsta − dagens lägsta) )
Stänger aktien på eller under triggerpriset blir det en köpsignal. Faller den till ny dagslägsta flyttas spannet
med, så triggern gäller även då.

Lägen (färger i appen):
  kop      Köp nu        signalen är tänd på senaste kurs och marknaden är orolig
  nara     Nära köp      högst 0,5 ATR (dagsrörelse) från triggern
  bevaka   Bevaka        högst 1,5 ATR från triggern eller minst 3 av 7 översåldhetstecken
  avvakta  Avvakta       inget av ovan
I lugn marknad (VIX ≤ 20 i går) köper strategin inte: tänd signal visas som Bevaka och allt annat som Avvakta.
"""
import hashlib

import numpy as np
import pandas as pd

from . import regler as R

LAGEN = ["kop", "nara", "bevaka", "avvakta"]


def analys(df, oro):
    """Returnerar dict med senaste värden för en aktie, eller None om historiken är för kort."""
    if df is None or len(df) < 30:
        return None
    F = R.features(df)
    a14 = R.atr(df, 14)
    c, h, l = float(df.Close.iloc[-1]), float(df.High.iloc[-1]), float(df.Low.iloc[-1])
    pc = float(df.Close.iloc[-2])
    l9 = float(df.Close.iloc[-10:-1].min())
    ibs = float(F.ibs.iloc[-1]) if pd.notna(F.ibs.iloc[-1]) else 0.5
    signal = bool(F.low10.iloc[-1]) and ibs < 0.2
    trig = min(l9, l + 0.2 * (h - l)) if h > l else l9
    atr = float(a14.iloc[-1]) if pd.notna(a14.iloc[-1]) else float((df.High - df.Low).tail(14).mean())
    avst_atr = max(0.0, (c - trig) / atr) if atr > 0 else 9.9
    avst_pct = max(0.0, c / trig - 1) if trig > 0 else 9.9
    poang = int(R.os_score(F).iloc[-1])
    if signal:
        lage = "kop"
    elif avst_atr <= 0.5:
        lage = "nara"
    elif avst_atr <= 1.5 or poang >= 3:
        lage = "bevaka"
    else:
        lage = "avvakta"
    if not oro:
        lage = "bevaka" if lage == "kop" else "avvakta"
    narhet = float(np.clip(1 - avst_atr / 3, 0, 1))
    score = 100 if signal else int(round(95 * (0.75 * narhet + 0.25 * poang / 7)))
    vol20 = float(np.log(df.Close).diff().tail(20).std() * np.sqrt(252))
    return dict(pris=c, forra=pc, chg=c / pc - 1, hog=h, lag=l, l9=l9, ibs=ibs, rsi2=float(F.rsi2.iloc[-1]),
                poang=poang, signal=signal, trigger=trig, avst_pct=avst_pct, avst_atr=avst_atr, atr=atr,
                atr_pct=atr / c, forra_hog=float(df.High.iloc[-2]), lage=lage, score=score, vol20=vol20,
                dag=df.index[-1])


def prioritet(dag, ticker):
    """Slumpad men stabil turordning (samma under hela dagen): hash av datum och ticker -> [0, 1)."""
    hx = hashlib.sha256(f"{pd.Timestamp(dag).date()}|{ticker}".encode()).hexdigest()
    return int(hx[:12], 16) / 16 ** 12


def handelsdagar_efter(df, fran, till):
    """Antal handelsdagar i df efter 'fran' till och med 'till'."""
    ix = df.index
    return int(((ix > pd.Timestamp(fran)) & (ix <= pd.Timestamp(till))).sum())


def lagg_till_handelsdagar(dag, n, helgdagar=()):
    """Datum n handelsdagar efter 'dag' (måndag–fredag, utan angivna helgdagar)."""
    d = pd.Timestamp(dag)
    hd = {pd.Timestamp(x) for x in helgdagar}
    k = 0
    while k < n:
        d += pd.Timedelta(days=1)
        if d.weekday() < 5 and d not in hd:
            k += 1
    return d

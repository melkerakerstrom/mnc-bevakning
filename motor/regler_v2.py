"""M.N.C. Motvikt v2.0 – regler för livemotorn och appen: säkerhetspoäng per affär, storlek, hävstång,
bruttotak, kärnvikt, stop loss, köp- och säljbeslut för risknivå 1–5. Rena funktioner utan I/O.

Parametrarna i blocket GENERERAT skrivs av kod/v06_export.py ur data/nivaer_v2.json och data/poang_modell.json
(förregistrerat test, se FORREGISTRERING_V2.md och AVVIKELSER.md). Ändra dem inte för hand.

Säkerhetspoängen (0–100) bygger på tre saker som mäts på signaldagens stängning och som klarade testet före 2015
och sedan höll efter 2015: aktiens 20-dagars volatilitet, ATR(14) i procent av kursen och IBS (var stängningen
ligger i dagens spann; lägre = bättre). Hög poäng = större förväntad studs, men också större svängningar.

Indata:
  df          DataFrame med High, Low, Close (dagsbarer, äldst först) t.o.m. dagen det gäller.
  signalrad   dict/Series med minst: signal (bool, LAG10 & IBS<0,2), vix_forra, ibs, och antingen svol + atr + pris
              eller df (då räknas de ur df). svol i årstakt (0,45 = 45 %), atr = ATR(14) i kronor/dollar.
  niva        risknivå 1–5.
"""
import math

import numpy as np
import pandas as pd

# --- GENERERAT START (v06_export.py) ---
VERSION = "2.0"
NIVAER = {1: {'namn': 'Försiktig',
     'prio': 'poang',
     'platsvikt': 0.05,
     'lam': 0.0,
     'min_poang': 50,
     'platser': 20,
     'max_nya_dag': 2,
     'vol_mal': 0.3,
     'bruttotak': 1.0,
     'karnmultipel': 1.0,
     'min_vikt': 0.0125,
     'stop_k': 4.0},
 2: {'namn': 'Lugn',
     'prio': 'poang',
     'platsvikt': 0.05,
     'lam': 1.0,
     'min_poang': 0,
     'platser': 10,
     'max_nya_dag': 2,
     'vol_mal': 0.3,
     'bruttotak': 1.0,
     'karnmultipel': 1.0,
     'min_vikt': 0.010175859063194147,
     'stop_k': 4.0},
 3: {'namn': 'Standard',
     'prio': 'poang',
     'platsvikt': 0.1,
     'lam': 0.5,
     'min_poang': 30,
     'platser': 10,
     'max_nya_dag': 2,
     'vol_mal': 0.3,
     'bruttotak': 1.5,
     'karnmultipel': 1.0,
     'min_vikt': 0.02595370853087321,
     'stop_k': 4.0},
 4: {'namn': 'Offensiv',
     'prio': 'poang',
     'platsvikt': 0.15,
     'lam': 0.5,
     'min_poang': 30,
     'platser': 10,
     'max_nya_dag': 2,
     'vol_mal': 9.9,
     'bruttotak': 1.0,
     'karnmultipel': 1.0,
     'min_vikt': 0.04153261032614464,
     'stop_k': 4.0},
 5: {'namn': 'Aggressiv',
     'prio': 'poang',
     'platsvikt': 0.15,
     'lam': 1.0,
     'min_poang': 30,
     'platser': 20,
     'max_nya_dag': 2,
     'vol_mal': 9.9,
     'bruttotak': 1.0,
     'karnmultipel': 1.0,
     'min_vikt': 0.04556522065228929,
     'stop_k': 4.0}}
MODELL = {'egenskaper': ['svol', 'ibs', 'atr_pct'],
 'intercept': 0.0013313744220927561,
 'koef': {'svol': 0.006548264313068318, 'ibs': -0.008274059634032375, 'atr_pct': 0.012949604262490127},
 'kvantiler': {'svol': [0.0633257313, 0.1230616723, 0.1378657215, 0.1500591693, 0.1591236158, 0.1663653919, 0.1734245447, 0.1795424806, 0.1852609564, 0.1903153413, 0.1950169519, 0.1998658806,
                        0.2041486269, 0.2089726447, 0.2132074543, 0.217354919, 0.2213692408, 0.2250377883, 0.2289128842, 0.2324268229, 0.2364543837, 0.2403708689, 0.2443266664, 0.2478073601,
                        0.2516633886, 0.2555587391, 0.2593322179, 0.2629521805, 0.2667141604, 0.2703113508, 0.2740191829, 0.2774349246, 0.2812411183, 0.284765595, 0.288468543, 0.2919129763,
                        0.2954960294, 0.2992346244, 0.302889642, 0.3069195548, 0.310691562, 0.3149955236, 0.3191643794, 0.3229216734, 0.3267613871, 0.3306548403, 0.3344909104, 0.3384922478,
                        0.342393866, 0.3466676768, 0.3511299546, 0.3556896087, 0.3598120118, 0.3642730934, 0.3690368297, 0.3733672296, 0.3781365869, 0.3830134787, 0.3872596843, 0.3922458336,
                        0.3974378679, 0.4025864573, 0.4082253155, 0.4140654358, 0.419474725, 0.4252916429, 0.431425095, 0.4370838528, 0.4433186802, 0.4496684265, 0.4566672479, 0.4633901125,
                        0.4708184718, 0.4776188731, 0.4856564604, 0.4942933307, 0.5023342369, 0.5114083769, 0.5210244833, 0.5302589537, 0.540699478, 0.5525117428, 0.5654930321, 0.5783252255,
                        0.5940624693, 0.6084353954, 0.624034977, 0.6435289639, 0.664042516, 0.6907472475, 0.715580762, 0.7425748492, 0.7788673167, 0.8173923988, 0.8613109448, 0.9240757781,
                        1.0049480812, 1.110113658, 1.2481993788, 1.5029764457, 8.2520404853],
               'ibs': [0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0025123906, 0.0062896802, 0.008621835, 0.0108702192, 0.0129046599, 0.0151518128, 0.0169495965, 0.0191081173,
                       0.0212740088, 0.023252051, 0.0250005086, 0.0267872733, 0.0285725002, 0.0305012159, 0.032258307, 0.0340898748, 0.0359697977, 0.0377380998, 0.0396017365, 0.0416639959,
                       0.0434776142, 0.0453611154, 0.0468777393, 0.0487812812, 0.0507595871, 0.0526315178, 0.0547920308, 0.0566038807, 0.058777191, 0.0600717342, 0.0619749324, 0.0638319603,
                       0.0659334201, 0.0677952508, 0.0697650202, 0.0714296005, 0.0738255952, 0.0757777889, 0.0774863667, 0.0796459365, 0.0816330242, 0.083333842, 0.0857138947, 0.0876284591,
                       0.0893259116, 0.0909098331, 0.0932210808, 0.0952388225, 0.0975623127, 0.1, 0.1022725907, 0.1044806244, 0.10666712, 0.1089113926, 0.1111108218, 0.1129023649, 0.1153841345,
                       0.1176472088, 0.119999891, 0.1224468885, 0.1249995954, 0.126981359, 0.1292137328, 0.1315787532, 0.1333355717, 0.1363628705, 0.1383968761, 0.141420745, 0.142858747, 0.1458313584,
                       0.1481495864, 0.1509423735, 0.1538448549, 0.1558432983, 0.1585366615, 0.1608205452, 0.1636352221, 0.1666661668, 0.1681688705, 0.1714273264, 0.1743112866, 0.1767992112,
                       0.179489466, 0.1818238499, 0.1854851554, 0.188677061, 0.1910598084, 0.1941178713, 0.1971820468, 0.1999999187],
               'atr_pct': [0.0087103901, 0.0137096382, 0.0151354523, 0.016042406, 0.0168930237, 0.0176195311, 0.0182019824, 0.0187104497, 0.0192250307, 0.0196874971, 0.0200930346, 0.0204996408,
                           0.0209281565, 0.0213373347, 0.0217704672, 0.0221474118, 0.0225668517, 0.0229079305, 0.0232742175, 0.0236243777, 0.0239693004, 0.0243280617, 0.0246806454, 0.0250355206,
                           0.0254140886, 0.0257653783, 0.0261245344, 0.0264614225, 0.0267813553, 0.0271114599, 0.0274351013, 0.0277508386, 0.0280740648, 0.0284248186, 0.0287568031, 0.0290771271,
                           0.0294039938, 0.0297406018, 0.0300600352, 0.0304485318, 0.0307943653, 0.0311249873, 0.0314777191, 0.0318875672, 0.032268365, 0.0326151972, 0.0329661043, 0.0333670039,
                           0.0337498155, 0.034127694, 0.0345198619, 0.0348554668, 0.0352499295, 0.035648458, 0.0360496767, 0.0365010016, 0.0369502729, 0.0373897924, 0.0378397164, 0.0382700317,
                           0.0388030808, 0.039225539, 0.0397531956, 0.0402997337, 0.0408241186, 0.0413984363, 0.0419114975, 0.042479857, 0.0430388331, 0.0435846761, 0.0442521558, 0.0448660499,
                           0.045537019, 0.0462493173, 0.0469974508, 0.047696466, 0.0485097871, 0.0493716876, 0.0502536366, 0.051256522, 0.0522139651, 0.0532023195, 0.0544066877, 0.0557709949,
                           0.057152073, 0.0587563044, 0.060746043, 0.0627753436, 0.0648866596, 0.0674887483, 0.0701919503, 0.0734368051, 0.0772541263, 0.0815674588, 0.0867833168, 0.093067902,
                           0.1017281028, 0.1129397168, 0.1291651993, 0.1609317196, 2.4225134026]},
 'yhat_kvantiler': [-0.006831710525, -0.004980312215, -0.004238109587, -0.003671647708, -0.003209167758, -0.00278628969, -0.002355103346, -0.0019853492, -0.001663077081, -0.001368163956,
                    -0.00105986579, -0.000755561158, -0.000484434611, -0.000231945474, 4.563839e-06, 0.000231953312, 0.000454770935, 0.000646309498, 0.000826499892, 0.001005517895, 0.001187546562,
                    0.001373493221, 0.001561804921, 0.001750403361, 0.001950525307, 0.002149010675, 0.00234307061, 0.002542354185, 0.002719878053, 0.002932787923, 0.003121299437, 0.00330776372,
                    0.003502951629, 0.003662874213, 0.003845278823, 0.004035369775, 0.004212516188, 0.004404029525, 0.004596386647, 0.004795900904, 0.005003946841, 0.005191044258, 0.005368432963,
                    0.005549719604, 0.005736629255, 0.005920751596, 0.006100726803, 0.006285868942, 0.006464247511, 0.00668131547, 0.006870818975, 0.007068750458, 0.007252853434, 0.007408423824,
                    0.007593435806, 0.007789366722, 0.008008907289, 0.008184017006, 0.008360662211, 0.008542174703, 0.008746554584, 0.008938022348, 0.009133337978, 0.00932449099, 0.009516674522,
                    0.009706700288, 0.009889465, 0.01008637504, 0.010293860436, 0.010489534788, 0.010692815636, 0.010877734974, 0.01107542997, 0.011267159732, 0.011457524788, 0.011647215757,
                    0.011823685596, 0.012029815243, 0.012213837234, 0.012419202555, 0.012622313083, 0.0128171495, 0.013045123721, 0.013255932286, 0.013447217137, 0.013677464028, 0.013907767141,
                    0.014150125258, 0.014403187314, 0.014683789866, 0.014983573595, 0.015227423387, 0.015551402318, 0.015896529509, 0.016218881061, 0.016612634646, 0.017059939308, 0.017540660085,
                    0.018052657107, 0.018824910447, 0.019882028537]}
TAKE_PROFIT = {'median_vinst_atr': 0.5694, 'p75_vinst_atr': 1.1079, 'median_vinst_pct': 0.0162, 'p75_vinst_pct': 0.0356, 'median_dagar': 3.0, 'median_till_saljniva_atr': 1.0121}
VIX_GRANS = 20.0
MAX_DAGAR = 10
LANE_PASLAG = 0.015
# --- GENERERAT SLUT ---


def _sv(x, n=2, tecken=False):
    s = f"{x:+.{n}f}" if tecken else f"{x:.{n}f}"
    return s.replace(".", ",").replace("-", "\u2212")


def _hamta(rad, nyckel, standard=None):
    try:
        v = rad[nyckel]
    except (KeyError, IndexError, TypeError):
        return standard
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return standard
    return v


# ----------------------------------------------------------------------------- grunder
def parametrar(niva):
    n = int(niva)
    if n not in NIVAER:
        raise ValueError(f"risknivå måste vara 1-5, fick {niva}")
    return dict(NIVAER[n])


def atr14(df):
    h, l, c = df["High"].astype(float), df["Low"].astype(float), df["Close"].astype(float)
    pc = c.shift(1)
    tr = pd.concat([h - l, (h - pc).abs(), (l - pc).abs()], axis=1).max(axis=1)
    a = tr.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean().iloc[-1]
    return float(a) if pd.notna(a) else float("nan")


def aktievol20(df):
    v = np.log(df["Close"].astype(float)).diff().rolling(20).std().iloc[-1] * math.sqrt(252)
    return float(v) if pd.notna(v) else float("nan")


def ibs(df):
    h, l, c = (float(df[k].iloc[-1]) for k in ("High", "Low", "Close"))
    return (c - l) / (h - l) if h > l else float("nan")


# ----------------------------------------------------------------------------- säkerhetspoäng
def _percentil(x, kv):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return 0.5
    return float(np.interp(float(x), kv, np.linspace(0, 1, len(kv))))


def egenskaper(signalrad, df=None):
    """svol, ibs och atr_pct för signalen (ur signalraden, annars ur df)."""
    sv = _hamta(signalrad, "svol")
    ib = _hamta(signalrad, "ibs")
    atr = _hamta(signalrad, "atr")
    pris = _hamta(signalrad, "pris")
    if df is not None:
        if sv is None:
            sv = aktievol20(df)
        if ib is None:
            ib = ibs(df)
        if atr is None:
            atr = atr14(df)
        if pris is None:
            pris = float(df["Close"].iloc[-1])
    ap = float(atr) / float(pris) if (atr is not None and pris) else float("nan")
    return {"svol": float(sv) if sv is not None else float("nan"), "ibs": float(ib) if ib is not None else float("nan"),
            "atr_pct": ap}


def sakerhet(signalrad, df=None):
    """Säkerhetspoäng 0–100 och klass. 'forvantat' = modellens förväntade nettoavkastning per affär (historiskt)."""
    e = egenskaper(signalrad, df)
    y = MODELL["intercept"]
    delar = {}
    for f, b in MODELL["koef"].items():
        p = _percentil(e[f], MODELL["kvantiler"][f])
        y += b * p
        delar[f] = p
    s = 100.0 * _percentil(y, MODELL["yhat_kvantiler"])
    k = klass(s)
    return {"poang": s, "klass": k, "forvantat": y, "egenskaper": e, "percentiler": delar,
            "text": f"Säkerhetspoäng {s:.0f} av 100 ({k.lower()})."}


def klass(s):
    return "Svag" if s < 40 else "Normal" if s < 70 else "Stark" if s < 90 else "Mycket stark"


# ----------------------------------------------------------------------------- storlek och hävstång
def storleksfaktor(poang, niva):
    """Storlek × detta tal: 1 + λ·(poäng − 50)/50, begränsat till [0,25; 1 + λ]. Över 1 = tyngre än vanligt."""
    lam = parametrar(niva)["lam"]
    return float(min(max(1.0 + lam * (float(poang) - 50.0) / 50.0, 0.25), 1.0 + lam))


def platsvikt(niva, spx_vol20):
    """Grundvikt per affär: platsvikt × min(1, vol_mal / S&P 500:s 20d-vol). vol_mal ≥ 5 = av."""
    p = parametrar(niva)
    if p["vol_mal"] >= 5 or spx_vol20 is None or not spx_vol20 > 0:
        return p["platsvikt"]
    return p["platsvikt"] * min(1.0, p["vol_mal"] / float(spx_vol20))


def bruttotak(niva):
    return parametrar(niva)["bruttotak"]


def vikt(poang, niva, spx_vol20, aterg_exp=0.0):
    """Andel av kapitalet för en ny affär, efter storleksfaktor och bruttotak (återgångens exponering ≤ bruttotak).
    0 om poängen är under nivåns krav eller om det som ryms är mindre än nivåns minsta vikt."""
    p = parametrar(niva)
    if float(poang) < p["min_poang"]:
        return 0.0
    w = platsvikt(niva, spx_vol20) * storleksfaktor(poang, niva)
    w = min(w, max(0.0, p["bruttotak"] - float(aterg_exp)))
    return w if w >= p["min_vikt"] else 0.0


def havstang(poang, niva, spx_vol20, aterg_exp=0.0, karn_exp=0.0):
    """Hur mycket hävstång affären innebär: storleksfaktor (> 1 = större än vanligt) och lån (andel av kapitalet
    över 100 % när affären och kärnan räknas ihop, bara möjligt om bruttotak > 1)."""
    w = vikt(poang, niva, spx_vol20, aterg_exp)
    f = storleksfaktor(poang, niva)
    lan = max(0.0, float(aterg_exp) + w + float(karn_exp) - 1.0)
    if w <= 0:
        txt = "Köps inte på den här nivån."
    elif f > 1.0 and lan > 0:
        txt = f"Ja: {_sv(f)}× vanlig storlek och lån på {_sv(lan * 100, 0)} % av kapitalet."
    elif f > 1.0:
        txt = f"Tyngre: {_sv(f)}× vanlig storlek, utan lån."
    elif lan > 0:
        txt = f"Lån på {_sv(lan * 100, 0)} % av kapitalet."
    else:
        txt = "Nej, ingen hävstång."
    return {"storleksfaktor": f, "lan": lan, "text": txt}


def karnvikt(niva, karna_ra, aterg_exp=0.0):
    """Kärnans vikt: kärnmultipel × rå kärnvikt, högst bruttotak − återgångens exponering."""
    p = parametrar(niva)
    return max(0.0, min(p["karnmultipel"] * float(karna_ra), p["bruttotak"] - float(aterg_exp)))


def prioritet(signaler, niva, datum):
    """Ordning när signalerna är fler än platserna. signaler: lista av dict med 'ticker' och 'sakerhet' (0–100).
    prio 'poang' = högst säkerhetspoäng först (lika poäng: slump med datum som frö); 'slump' = slump."""
    rng = np.random.default_rng(int(pd.Timestamp(datum).strftime("%Y%m%d")))
    u = rng.random(len(signaler))
    if parametrar(niva)["prio"] == "poang":
        nyckel = [float(s["sakerhet"]) / 100 * 0.999 + 0.001 * x for s, x in zip(signaler, u)]
    else:
        nyckel = list(u)
    return [s for _, s in sorted(zip(nyckel, signaler), key=lambda z: -z[0])]


# ----------------------------------------------------------------------------- stop loss och sälj
def stopniva(df, in_kurs, niva):
    p = parametrar(niva)
    a = atr14(df)
    kurs = float(in_kurs) - p["stop_k"] * a
    return {"kurs": kurs, "k": p["stop_k"], "typ": "stängning", "atr": a, "avstand_pct": kurs / float(in_kurs) - 1,
            "text": f"Sälj om aktien stänger på eller under {_sv(kurs)} ({_sv((kurs / float(in_kurs) - 1) * 100, 1)} %)."}


def saljniva(df):
    return float(df["High"].iloc[-1])


def take_profit(df, in_kurs):
    a = atr14(df)
    s = saljniva(df)
    return {"saljniva": s, "regel": "Sälj när stängningen är över föregående dags högsta",
            "riktkurs": float(in_kurs) + TAKE_PROFIT["median_vinst_atr"] * a,
            "typisk_vinst_pct": TAKE_PROFIT["median_vinst_pct"], "typiska_dagar": TAKE_PROFIT["median_dagar"],
            "text": f"Sälj när aktien stänger över {_sv(s)}."}


def dagar_sedan(df, signal_datum):
    return int((pd.DatetimeIndex(df.index) > pd.Timestamp(signal_datum)).sum())


def ska_salja(df, signal_datum, stop_kurs=None):
    """Ordning som i backtesten: stängning över gårdagens högsta -> stop på stängning -> tidsstopp 10 dagar."""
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


# ----------------------------------------------------------------------------- köp
def ska_kopa(signalrad, niva, df=None):
    """Signal (LAG10 & IBS<0,2) i oro (VIX igår > 20) och säkerhetspoäng ≥ nivåns krav."""
    if not bool(_hamta(signalrad, "signal", False)):
        return False
    vix = _hamta(signalrad, "vix_forra")
    if vix is not None and float(vix) <= VIX_GRANS:
        return False
    s = _hamta(signalrad, "sakerhet")
    s = sakerhet(signalrad, df)["poang"] if s is None else float(s)
    return s >= parametrar(niva)["min_poang"]


def kopinstruktion(df, signalrad, niva, nav, spx_vol20, aterg_exp=0.0, karn_exp=0.0, in_kurs=None):
    """Allt appen behöver för en köpinstruktion (samma ordning som backtesten: vikt efter poäng, bruttotak)."""
    kurs = float(df["Close"].iloc[-1]) if in_kurs is None else float(in_kurs)
    sk = sakerhet(signalrad, df)
    w = vikt(sk["poang"], niva, spx_vol20, aterg_exp)
    kop = ska_kopa(dict(signalrad, sakerhet=sk["poang"]), niva, df) and w > 0
    hv = havstang(sk["poang"], niva, spx_vol20, aterg_exp, karn_exp)
    belopp = w * float(nav)
    return {"kop": bool(kop), "version": VERSION, "niva": int(niva), "kurs": kurs, "vikt": w, "belopp": belopp,
            "antal": math.floor(belopp / kurs) if kurs > 0 else 0, "sakerhet": sk, "havstang": hv,
            "stop": stopniva(df, kurs, niva), "take_profit": take_profit(df, kurs), "tidsstopp_dagar": MAX_DAGAR,
            "ordertyp": "Köp på stängningskurs (MOC) senast 15:50 New York-tid"}

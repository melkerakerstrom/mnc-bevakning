"""M.N.C. Granskaren: algoritmen bakom appens rekommendationer. Bara siffror från Yahoo, egna regler.

  python -m motor.rekommendationer --ut rek.json --tillstand rek_tillstand.json     granskar allt och skriver listorna
  python -m motor.rekommendationer ... --fran-cache mapp                            sparar/läser rådata (för test)

Varje körning går igenom samma sju steg:
  1 HÄMTA     två års dagskurser för alla aktier i config/rek_universum.csv (nio börser), rapporter vid behov
  2 KURSKOLL  saknas en handelsdag på en börs väntar den börsen, felkurser tas bort, kandidater stäms av mot timkurser
  3 MÖNSTER   reglerna nedan, som klarade prov på år och börser de inte var byggda på
  4 BOLAG     vinst, kassaflöde, återköp och nya aktier, tillgångarnas tillväxt, lönsamhet: rankat mot bolagen i samma område
  5 LÄGE NU   håller signalen fortfarande, går aktien att handla, hur mycket brukar den svänga
  6 BESLUT    köp / vänta / behåll / klar, med skäl för varje aktie och skäl för dem som valdes bort
  7 FACIT     varje rekommendation följs mot börsens snitt. Går en lista klart sämre än provet pausar den sig själv.

RAKET  (3 månader)   Stänger över högsta kursen på 252 dagar, stiger minst 4 % den dagen, omsätts minst 3 gånger medianen (63 d),
                     bland de 30 % starkaste på 12 månader på sin börs, mindre än 50 % över 200-dagarssnittet. Bolaget ska gå med
                     vinst och höra till den bättre halvan i steg 4. Går att köpa i 10 handelsdagar så länge kursen inte ligger mer
                     än 3 % under signaldagens. Säljs efter 63 handelsdagar.
MEDEL  (6 månader)   Vid månadsskifte, Norden: minst två volymutbrott på 63 dagar, bland de 30 % starkaste på 12 månader, mindre än
                     50 % över 200-dagarssnittet, högst 10 % under årshögsta, bolaget går med vinst. Tio bästa, högst två per bransch.
                     Hålls 126 handelsdagar.
LÅNG   (år)          Mars, juni, september, december: bland de 30 % bästa i steg 4, vinst, högst 20 % under årshögsta och i den
                     starkare halvan på 12 månader. Fem i Norden och fem i övriga Europa, en per bransch.

Reglerna är låsta (rekommendationer/ i projektfilerna: FORREGISTRERING.md, TILLAGG1–3.md). Ändra dem inte utan ett nytt prov och
ett nytt versionsnummer. Listorna är råd och påverkar aldrig modellportföljerna i Motvikt.
"""
import argparse
import datetime as dt
import json
import os
import pickle
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

try:
    from . import yahoo as Y
except ImportError:  # körs fristående vid test
    import yahoo as Y

ROT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
SE = ZoneInfo("Europe/Stockholm")
VERSION = "1.1"
CHART = "https://query{}.finance.yahoo.com/v8/finance/chart/{}"
FUND = "https://query{}.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{}"
NORDEN = {"Stockholm", "Helsingfors", "Köpenhamn", "Oslo"}
EURO = {"Helsingfors", "Frankfurt", "Paris", "Amsterdam", "Bryssel", "Milano"}
LISTOR = ("lang", "medel", "kort")
DAGAR = dict(kort=63, medel=126, lang=756)       # så länge följs en rekommendation
PROV = dict(kort=63, medel=126, lang=252)        # efter så många dagar jämförs den med provet
FARSK = 10                                       # handelsdagar en raketsignal går att köpa
SLACKT = -0.03                                   # så långt under signaldagens kurs är signalen släckt
ANTAL = dict(medel=10, lang=5)                   # lang: per område
LANG_MANADER = {3, 6, 9, 12}                     # ny långsiktig lista vid första körningen i dessa månader
FINANS = {"Bank", "Försäkring", "Investeringar och betalningar", "Fastigheter"}
EJ_LANG = {"Investeringar och betalningar"}      # investmentbolag: vinsten är omvärderingar, inte pengar från kunder
POSTER = ["TotalRevenue", "NetIncome", "GrossProfit", "FreeCashFlow", "RepurchaseOfCapitalStock", "StockholdersEquity",
          "TotalAssets", "OrdinarySharesNumber"]
STOCK = {"StockholdersEquity", "TotalAssets", "OrdinarySharesNumber"}
MATT = ("fcfp", "ep", "buyb", "emission", "atillv", "gpa", "roe")
DELAR = ("kassa", "agar", "disciplin", "lonsam")


def omrade(bors):
    return "Norden" if bors in NORDEN else "Europa"


def _json(namn):
    with open(os.path.join(ROT, "config", namn), encoding="utf-8") as fh:
        return json.load(fh)


# ----------------------------------------------------------------------------- 1 hämta
def _svar(sym, **p):
    js = Y._get(CHART.format(1 + len(sym) % 2, quote(sym, safe="")), p)
    try:
        r = js["chart"]["result"][0]
        ix = pd.to_datetime(r["timestamp"], unit="s", utc=True).tz_convert(r["meta"].get("exchangeTimezoneName", "Europe/Stockholm"))
        return r, r["indicators"]["quote"][0], ix.tz_localize(None).normalize()
    except (TypeError, KeyError, IndexError):
        return None, None, None


def _kurs(sym, range_="2y"):
    r, q, ix = _svar(sym, range=range_, interval="1d", events="div,split", includeAdjustedClose="true")
    if r is None:
        return None
    adj = (r["indicators"].get("adjclose") or [{}])[0].get("adjclose") or q["close"]
    d = pd.DataFrame({"C": q["close"], "A": adj, "V": q["volume"]}, index=ix).astype(float)
    d = d[~d.index.duplicated(keep="last")].dropna(subset=["C"])
    return d[(d.C > 0) & (d.A > 0)]


def _tim(sym):
    """Sista timkursen per dag den senaste månaden. En egen serie hos Yahoo, används för att avslöja fel i dagskurserna."""
    r, q, ix = _svar(sym, range="1mo", interval="60m", includePrePost="false")
    if r is None:
        return None
    s = pd.Series(q["close"], ix, dtype=float).dropna()
    return s.groupby(level=0).last()


def _rapport(sym):
    typ = ",".join(f"{p}{k}" for k in POSTER for p in (("annual", "quarterly") if k in STOCK else ("annual", "quarterly", "trailing")))
    js = Y._get(FUND.format(1 + len(sym) % 2, quote(sym, safe="")),
                dict(symbol=sym, type=typ, period1=1609459200, period2=int(time.time())))
    ut = {}
    for x in ((js or {}).get("timeseries") or {}).get("result") or []:
        t = x["meta"]["type"][0]
        ut[t] = sorted((v["asOfDate"], float(v["reportedValue"]["raw"]), v.get("currencyCode")) for v in x.get(t) or [] if v)
    return ut


class Kalla:
    """Hämtar och minns. Med en cachemapp sparas rådatan, så att samma körning kan upprepas exakt."""

    def __init__(self, cache=None):
        self.fil = os.path.join(cache, "rek_radata.pkl") if cache else None
        self.d = dict(kurs={}, tim={}, rapport={}, fx={})
        if self.fil and os.path.exists(self.fil):
            with open(self.fil, "rb") as fh:
                self.d = pickle.load(fh)

    def _alla(self, slag, f, syms, tradar=8):
        syms = list(dict.fromkeys(syms))
        m = self.d[slag]
        kvar = [s for s in syms if s not in m]
        with ThreadPoolExecutor(tradar) as ex:
            m.update(zip(kvar, ex.map(f, kvar)))
        return {s: m[s] for s in syms if m[s] is not None and len(m[s])}

    def kurser(self, syms):
        return self._alla("kurs", _kurs, syms)

    def tim(self, syms):
        return self._alla("tim", _tim, syms)

    def rapporter(self, syms):
        return self._alla("rapport", _rapport, syms)

    def valutor(self):
        k = self._alla("fx", lambda v: _kurs(v, "1mo"), ["SEK=X", "EURSEK=X", "NOKSEK=X", "DKKSEK=X", "CADSEK=X", "CHFSEK=X", "GBPSEK=X"])
        return dict({("USD" if s == "SEK=X" else s[:3]): float(x.C.iloc[-1]) for s, x in k.items()}, SEK=1.0)

    def spara(self):
        if self.fil:
            with open(self.fil, "wb") as fh:
                pickle.dump(self.d, fh)


def universum():
    u = pd.read_csv(os.path.join(ROT, "config", "rek_universum.csv")).drop_duplicates("sym").set_index("sym")
    if "avanza" in u:
        u = u[u.avanza != 0]
    return u


# ----------------------------------------------------------------------------- 2–3 kurskoll och mönster
def panel(kurser, syms):
    d = {s: kurser[s] for s in syms if s in kurser and len(kurser[s]) > 60}
    P = {x: pd.DataFrame({s: v[x] for s, v in d.items()}).sort_index() for x in "CAV"}
    n = P["C"].notna().sum(axis=1)
    kal = P["C"].index[(n > 0.5 * n.rolling(20, min_periods=1).median()) & (P["C"].index.dayofweek < 5)]
    A = P["A"].ffill(limit=5).reindex(kal)
    # felkurs som vänder nästa dag påverkar inte
    r = np.log(A).diff()
    fel = (r.abs() > 0.4) & ((r + r.shift(-1)).abs() < 0.15 * r.abs())
    return P["C"].ffill(limit=5).reindex(kal), A.where(~fel).ffill(limit=5), P["V"].reindex(kal)


def signaler(C, A, V, euro):
    """Alla mått som listorna KORT och MEDEL behöver, som matriser (dag × aktie)."""
    golv, oms0 = (0.3, 1e5) if euro else (2.0, 1e6)
    R = A.pct_change(fill_method=None)
    oms = C * V
    VR = V / V.rolling(63, min_periods=40).median().shift(1)
    H = A.shift(1).rolling(252, min_periods=200).max()
    m12 = A.shift(21) / A.shift(252) - 1
    U = (oms.rolling(63, min_periods=40).median().shift(1) > oms0) & (C > golv) & A.shift(252).notna()
    rm = m12.where(U).rank(axis=1, pct=True)
    sma = A / A.rolling(200, min_periods=180).mean() - 1
    hi = A / A.rolling(252, min_periods=200).max()
    raket = U & (A > H) & (R >= 0.04) & (VR >= 3) & (rm >= 0.7) & (sma < 0.5)
    brk = ((A > H) & (R >= 0.02) & (VR >= 1.5)).rolling(63, min_periods=1).sum()
    U2 = (oms.rolling(60, min_periods=40).median() > oms0) & (C > 0)
    rm2 = m12.where(U2).rank(axis=1, pct=True)
    medel = U2 & (brk >= 2) & (rm2 >= 0.7) & (sma < 0.5) & (hi > 0.9)
    po = (rm2 + hi.where(U2).rank(axis=1, pct=True) + brk.where(U2).rank(axis=1, pct=True)) / 3
    vol = R.rolling(252, min_periods=120).std() * np.sqrt(252)
    snitt = (1 + R.where(U2.shift(1, fill_value=False)).clip(-0.5, 1).mean(axis=1).fillna(0)).cumprod()
    return dict(R=R, VR=VR, m12=m12, rm=rm, rm2=rm2, sma=sma, hi=hi, raket=raket, brk=brk, medel=medel, po=po, vol=vol,
                snitt=snitt, A=A, C=C, oms=oms.rolling(63, min_periods=40).median())


def hal(b, C, V, dagar, kalla):
    """Handelsdagar som saknas i börsens dagskurser men finns i timkurserna (Yahoo tappar ibland en hel dag)."""
    saknas = [t for t in dagar if t not in C.index]
    if not saknas:
        return []
    stora = list((C * V).tail(20).median().nlargest(3).index)
    tim = kalla.tim(stora)
    return [t for t in saknas if sum(t in x.index for x in tim.values()) >= 2]


# ----------------------------------------------------------------------------- 4 bolaget
def rapportkoll(r):
    """Stryker kvartalssiffror som inte kan stämma. Yahoo läser ibland av fel: Hornbachs tillgångar föll från 5,3 miljarder till 100 miljoner euro.
    En balanspost som är mer än 2,5 gånger större eller mindre än i senaste bokslutet kastas, tillsammans med resten av den dagens balansräkning."""
    dalig = set()
    for k, tak in (("TotalAssets", 2.5), ("OrdinarySharesNumber", 2.5), ("StockholdersEquity", 5)):
        a = r.get("annual" + k)
        if a and a[-1][1]:
            dalig |= {x[0] for x in r.get("quarterly" + k, []) if x[0] > a[-1][0] and not 1 / tak < x[1] / a[-1][1] < tak}
    return {t: [x for x in l if not (x[0] in dalig and t[:9] == "quarterly" and t[9:] in STOCK)] for t, l in r.items()} if dalig else r


def _senast(r, k):
    """(senaste värdet, värdet ett år före, valuta) för en post; flöden som rullande 12 månader."""
    if k in STOCK:
        v = sorted({x[0]: x for x in r.get("annual" + k, []) + r.get("quarterly" + k, [])}.values())
        if not v:
            return None, None, None
        t = pd.Timestamp(v[-1][0])
        f = [x for x in v if abs((t - pd.Timestamp(x[0])).days - 365) < 50]
        a = r.get("annual" + k, [])
        if f:
            fore = f[-1][1]
        elif len(a) >= 2 and a[-2][1] and 300 < (pd.Timestamp(a[-1][0]) - pd.Timestamp(a[-2][0])).days < 430 and a[-1][1]:
            fore = v[-1][1] * a[-2][1] / a[-1][1]        # kvartalet för ett år sedan saknas: förändringen mellan de två senaste boksluten
        else:
            fore = None
        return v[-1][1], fore, v[-1][2]
    tr, q, a = r.get("trailing" + k, []), r.get("quarterly" + k, []), r.get("annual" + k, [])
    kand = [(tr[-1][0], tr[-1][1], tr[-1][2])] if tr else []
    if len(q) >= 4 and 250 < (pd.Timestamp(q[-1][0]) - pd.Timestamp(q[-4][0])).days < 290:
        kand.append((q[-1][0], sum(x[1] for x in q[-4:]), q[-1][2]))
    if a:
        kand.append(a[-1])
    if not kand:
        return None, None, None
    s = max(kand, key=lambda x: x[0])
    return s[1], None, s[2]


def faktorer(u, rapporter, mat, fx, idag):
    """Rapportmåtten per bolag. Börsvärdet räknas om till rapportens valuta. Rapporter äldre än 480 dagar räknas inte."""
    rad = []
    for s, r in rapporter.items():
        m = mat.get(u.bors[s])
        if m is None or s not in m["C"] or not r or not any(r.values()):
            continue
        r = rapportkoll(r)
        v = {k: _senast(r, k) for k in POSTER}
        ak, ak1, _ = v["OrdinarySharesNumber"]
        rv = next((x[2] for x in (v["NetIncome"], v["TotalRevenue"], v["TotalAssets"]) if x[2]), None)
        kurs, sen = m["C"][s].iloc[-1], max(x[-1][0] for x in r.values() if x)
        if not ak or rv not in fx or not np.isfinite(kurs) or (idag - pd.Timestamp(sen)).days > 480:
            continue
        g = lambda k: v[k][0] if v[k][0] is not None else np.nan  # noqa: E731
        mc, at1, fin = kurs * ak * fx[u.valuta[s]] / fx[rv], v["TotalAssets"][1], u.bransch[s] in FINANS
        rad.append(dict(s=s, omr=omrade(u.bors[s]), fin=fin, mcap=mc * fx[rv], vinst=g("NetIncome"), ep=g("NetIncome") / mc,
                        fcfp=np.nan if fin else g("FreeCashFlow") / mc, buyb=-(v["RepurchaseOfCapitalStock"][0] or 0.0) / mc,
                        emission=-(ak / ak1 - 1) if ak1 and 0.2 < ak / ak1 < 5 else np.nan,
                        atillv=-(g("TotalAssets") / at1 - 1) if at1 else np.nan, gpa=np.nan if fin else g("GrossProfit") / g("TotalAssets"),
                        roe=g("NetIncome") / g("StockholdersEquity") if g("StockholdersEquity") > 0 else np.nan, rapport=sen))
    return pd.DataFrame(rad, columns=["s", "omr", "fin", "mcap", "vinst", *MATT, "rapport"]).set_index("s")


def matris(t):
    """Måttens fördelning i varje område (101 punkter). Sparas i tillståndet, så att ett enskilt bolag kan rankas utan att alla hämtas."""
    ut = {}
    for o, g in t.groupby("omr"):
        M = {}
        for k in MATT:
            x = (g[k].where(g.fin) if k == "ep" else g[k]).replace([np.inf, -np.inf], np.nan).dropna()
            M[k] = [float(f"{v:.6g}") for v in np.quantile(x, np.linspace(0, 1, 101))]
        ut[o] = M
    ut2 = betyg(t, ut)
    for o, g in ut2.groupby("omr"):
        ut[o]["poang"] = [round(float(v), 5) for v in np.quantile(g.poang.dropna(), np.linspace(0, 1, 101))]
        ut[o]["antal"] = int(g.poang.notna().sum())
    return ut


def _plats(x, q):
    q = np.asarray(q)
    p = (np.searchsorted(q, x, side="left") + np.searchsorted(q, x, side="right")) / 2 / len(q)
    return pd.Series(p, x.index).where(np.isfinite(x))


def betyg(t, M):
    """Fyra delbetyg 0–1, totalpoäng och plats bland områdets bolag (rang 1 = bäst)."""
    ut = []
    for o, g in t.groupby("omr"):
        g, Q = g.copy(), M[o]
        p = {k: _plats(g[k].astype(float).replace([np.inf, -np.inf], np.nan), Q[k]) for k in MATT}
        snitt = lambda *l: pd.concat(l, axis=1).mean(axis=1)  # noqa: E731
        g["kassa"] = p["fcfp"].fillna(p["ep"].where(g.fin))
        g["agar"], g["disciplin"], g["lonsam"] = snitt(p["buyb"], p["emission"]), p["atillv"], snitt(p["gpa"], p["roe"])
        d = g[list(DELAR)]
        g["poang"] = d.mean(axis=1).where(d.notna().sum(axis=1) >= 3)
        g["rang"] = _plats(g.poang, Q["poang"]) if "poang" in Q else np.nan
        ut.append(g)
    return pd.concat(ut) if ut else t.assign(**{k: np.nan for k in (*DELAR, "poang", "rang")})


def bolagskoll(r, n):
    """(godkänd, text) för ett bolag i mellan- och raketlistan. Provet: med vinst och i bättre halvan var stora fall hälften så vanliga."""
    if r is None or not np.isfinite(r.rang):
        return False, "Rapporterna saknas eller är för gamla, så bolaget går inte att granska."
    if r.vinst <= 0:
        return False, "Bolaget går med förlust."
    if r.rang <= .5:
        return False, f"Går med vinst, men {tal(100 - 100 * r.rang)} % av {n} jämförda bolag har bättre siffror."
    return True, f"Går med vinst och har bättre siffror än {tal(100 * r.rang)} % av {n} jämförda bolag."


def valj(p, grupp, n, mx=2):
    ut, k = [], {}
    for s in p.dropna().sort_values(ascending=False).index:
        b = grupp.get(s) or s
        if k.get(b, 0) < mx:
            ut.append(s)
            k[b] = k.get(b, 0) + 1
        if len(ut) == n:
            break
    return ut


# ----------------------------------------------------------------------------- text
def tal(x, d=0):
    return f"{x:,.{d}f}".replace(",", "\u00a0").replace(".", ",").replace("-", "−")


def proc(x, d=0):
    return tal(100 * x, d) + "\u00a0%"


def risktext(vol):
    if not np.isfinite(vol):
        return dict(niva=4, text="Kort historik, svår att bedöma")
    n = 1 if vol < .2 else 2 if vol < .28 else 3 if vol < .38 else 4 if vol < .55 else 5
    return dict(niva=n, vol=round(float(vol), 3), text=["Lugn aktie", "Ganska lugn aktie", "Rör sig som en vanlig aktie", "Livlig aktie", "Mycket livlig aktie"][n - 1])


def varfor_lang(r):
    b = []
    if r.kassa >= .5:
        b.append((r.kassa, f"Tjänar mycket pengar i förhållande till priset: vinsten är {proc(r.ep, 1)} av börsvärdet." if r.fin else
                  f"Mycket pengar i förhållande till priset: kassaflödet är {proc(r.fcfp, 1)} av börsvärdet."))
    if r.agar >= .5:
        if r.buyb > .005:
            b.append((r.agar, f"Köpte tillbaka egna aktier för {proc(r.buyb, 1)} av börsvärdet på ett år, så varje aktie äger mer av bolaget."))
        elif np.isfinite(r.emission) and r.emission > -.002:
            b.append((r.agar, "Trycker inga nya aktier, så din ägarandel späs inte ut."))
    if r.disciplin >= .5 and np.isfinite(r.atillv):
        t = -r.atillv
        b.append((r.disciplin, f"Växer försiktigt: tillgångarna {'ökade ' + proc(t, 0) if t >= .005 else 'minskade ' + proc(-t, 0) if t <= -.005 else 'var oförändrade'} på ett år."))
    if r.lonsam >= .5 and np.isfinite(r.roe):
        b.append((r.lonsam, f"Lönsamt: tjänar {tal(100 * min(r.roe, 9.99))} kr per år på varje 100 kr av ägarnas pengar." if r.roe < 1 else
                  "Lönsamt: årsvinsten är större än ägarnas pengar i bolaget, som å andra sidan är små."))
    return [x for _, x in sorted(b, reverse=True)][:4]


def helger(bors, ar):
    """Börsens stängda vardagar ett år (halvdagar räknas som öppna)."""
    a, b, c = ar % 19, ar // 100, ar % 100      # påskdagen enligt den gregorianska regeln
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    l = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * l) // 451
    pask = pd.Timestamp(ar, (h + l - 7 * m + 114) // 31, (h + l - 7 * m + 114) % 31 + 1)
    d = ["01-01", "12-25", "12-26"] + {"Stockholm": ["01-06", "05-01", "06-06", "12-24", "12-31"], "Helsingfors": ["01-06", "05-01", "12-06", "12-24", "12-31"],
                                       "Köpenhamn": ["06-05", "12-24", "12-31"], "Oslo": ["05-01", "05-17", "12-24", "12-31"],
                                       "Frankfurt": ["05-01", "12-24", "12-31"], "Milano": ["05-01", "08-15", "12-24", "12-31"]}.get(bors, ["05-01"])
    p = [-2, 1] + {"Stockholm": [39], "Helsingfors": [39], "Köpenhamn": [-3, 39, 40, 50], "Oslo": [-3, 39, 50]}.get(bors, [])
    ut = [pd.Timestamp(f"{ar}-{x}") for x in d] + [pask + pd.Timedelta(days=x) for x in p]
    if bors in ("Stockholm", "Helsingfors"):      # midsommarafton: fredagen 19–25 juni
        ut.append(next(t for t in pd.date_range(f"{ar}-06-19", f"{ar}-06-25") if t.dayofweek == 4))
    return ut


def handelsdag(dag, n, bors):
    """Handelsdagen n steg efter dag. Är dag stängd räknas från den senaste öppna dagen före."""
    ar = pd.Timestamp(dag).year
    H = np.array([x.date() for y in range(ar, ar + 5) for x in helger(bors, y)], dtype="datetime64[D]")
    return str(np.busday_offset(pd.Timestamp(dag).date(), n, roll="backward", holidays=H))


def _dag(s):
    d = pd.Timestamp(s)
    return f"{d.day} {['jan', 'feb', 'mars', 'april', 'maj', 'juni', 'juli', 'aug', 'sep', 'okt', 'nov', 'dec'][d.month - 1]}"


# ----------------------------------------------------------------------------- 5 läge nu
def kurskoll(s, m, tim, sig=None):
    """Stämmer dagskurserna med timkurserna? None = timkurser saknas. sig: signaldagen, vars uppgång också ska bekräftas."""
    h = tim.get(s)
    if h is None:
        return None
    c = m["C"][s].dropna()
    gem = c.index.intersection(h.index)[-3:]
    if not len(gem):
        return None
    if (abs(h[gem] / c[gem] - 1) > .03).any():
        return False
    if sig is not None and sig in h.index:
        fore = h.index[h.index < sig]
        if len(fore) and h[sig] / h[fore[-1]] - 1 < .5 * m["R"].at[sig, s]:
            return False
    return True


def storlek(oms):
    """Så mycket går att köpa utan att själv flytta kursen: 1 % av en vanlig dags handel, avrundat nedåt till en siffra."""
    x = .01 * oms
    e = 10 ** np.floor(np.log10(max(x, 1)))
    return float(np.floor(x / e) * e)


def styrka_kort(p, B):
    """Raketstyrka 0–1: dagens uppgång, volym och 12-månadersstyrka mot alla nordiska raketsignaler 2003–2026."""
    q = B["kvantiler"]
    return float(np.mean([_plats(pd.Series([p[a]]), q[b]).iloc[0] for a, b in (("dagsupp", "R"), ("volym", "VR"), ("rang", "rm"))]))


# ----------------------------------------------------------------------------- 6 beslut
class Granskning:
    def __init__(self, u, kalla, st, nu):
        self.u, self.k, self.st, self.nu = u, kalla, st, nu
        self.B, self.mat, self.fel, self.bort, self.tratt = _json("rek_bevis.json"), {}, [], {x: [] for x in LISTOR}, {}
        st.setdefault("poster", [])
        st.setdefault("start", str(nu.date()))
        self.akt = {(p["lista"], p["s"]): p for p in st["poster"] if p["status"] != "avslutad"}

    # -- steg 1–3
    def marknad(self):
        kurser = self.k.kurser(self.u.index)
        ra = {}
        for b, g in self.u.groupby("bors"):
            C, A, V = panel(kurser, list(g.index))
            if len(C) < 260 or C.shape[1] < 15:
                self.fel.append(f"{b}: för få kurser")
                continue
            if C.index[-1].date() == self.nu.date() and self.nu.hour < 18:      # dagens ofärdiga stapel räknas inte
                C, A, V = C.iloc[:-1], A.iloc[:-1], V.iloc[:-1]
            ra[b] = (C, A, V)
        self.idag = max(C.index[-1] for C, _, _ in ra.values())
        self.vantar = {}
        for b, (C, A, V) in ra.items():
            h = hal(b, C, V, pd.bdate_range(self.idag - pd.Timedelta(days=16), self.idag), self.k)
            if h:
                self.vantar[b] = str(h[0].date())
                self.fel.append(f"{b}: dagskurser saknas för {', '.join(str(t.date()) for t in h)}, inga nya köp därifrån")
            self.mat[b] = signaler(C, A, V, b in EURO)
        self.antal = dict(universum=len(self.u), kurser=sum(m["C"].shape[1] for m in self.mat.values()),
                          handlas=int(sum((m["oms"].iloc[-1] > (1e5 if b in EURO else 1e6)).sum() for b, m in self.mat.items())))

    def pausad(self, lista):
        return self.facit(lista)["status"] == "under_plan"

    def ny(self, lista, s, signal, **x):
        p = self.akt.get((lista, s))
        if p:
            p.update(fornyad=str(signal)[:10], **x)
            if p.get("kop_dag"):
                p["salj_senast"] = max(p["salj_senast"], handelsdag(signal, DAGAR[lista], self.u.bors[s]))
            return
        p = dict(lista=lista, s=s, signal=str(signal)[:10], listad=str(self.nu.date()), status="ny", kop_dag=None, v=1.0, b=1.0, **x)
        self.akt[(lista, s)] = p
        self.st["poster"].append(p)

    def valj_bort(self, lista, s, skal, **x):
        m = self.mat[self.u.bors[s]]
        self.bort[lista].append(dict(s=s, namn=self.u.namn[s], bors=self.u.bors[s], bransch=self.u.bransch[s], kurs=float(m["C"][s].dropna().iloc[-1]),
                                     valuta=self.u.valuta[s], skal=skal, **x))

    # -- steg 4
    def siffror(self, syms):
        t = faktorer(self.u, self.k.rapporter(syms), self.mat, self.k.valutor(), self.idag)
        return betyg(t[t.omr.isin(self.st["matris"])], self.st["matris"])

    def stora_kollen(self):
        """En gång i månaden: alla bolags rapporter, så att varje bolag kan jämföras med hela sitt område."""
        man = str(self.nu.date())[:7]
        if self.st.get("matris_man") == man:
            return None
        fx = self.k.valutor()
        syms = [s for b, m in self.mat.items() for s in m["C"].columns if self.u.huvud[s] == 1
                and m["oms"][s].iloc[-1] * fx[self.u.valuta[s]] > 3e6]
        t = faktorer(self.u, self.k.rapporter(syms), self.mat, fx, self.idag)
        if t.omr.value_counts().reindex(["Norden", "Europa"]).fillna(0).min() < 150:
            self.fel.append("för få rapporter, förra månadens jämförelse används")
            return None
        self.st.update(matris=matris(t), matris_man=man)
        return betyg(t, self.st["matris"])

    def kort(self):
        kand, n = [], 0
        for b, m in self.mat.items():
            ix = m["raket"].index[-FARSK:]
            for t, s in m["raket"].loc[ix].stack().pipe(lambda x: x[x]).index:
                if self.u.huvud[s] != 1:
                    continue
                fore = m["raket"].loc[t - pd.Timedelta(days=10):t - pd.Timedelta(days=1), s]
                if fore.any() and fore.index[fore][0] not in ix:      # upprepning av en äldre signal, som i provet
                    continue
                kand.append((s, t))
        kand = {s: min(t for x, t in kand if x == s) for s, _ in kand}
        bol, tim = self.siffror(kand), self.k.tim(kand)
        for s, t in kand.items():
            b = self.u.bors[s]
            m = self.mat[b]
            if ("kort", s) in self.akt or any(p["s"] == s and p["lista"] == "kort" and p["signal"] == str(t.date()) for p in self.st["poster"]):
                n += 1
                continue
            x = dict(signal=str(t.date()), dagsupp=float(m["R"].at[t, s]))
            r = bol.loc[s] if s in bol.index else None
            ok, txt = bolagskoll(r, self.st["matris"][omrade(b)]["antal"])
            c = m["C"][s].dropna()
            if b in self.vantar:
                self.valj_bort("kort", s, "Väntar på fullständiga kurser från börsen.", **x)
            elif kurskoll(s, m, tim, t) is False:
                self.valj_bort("kort", s, "Kursen gick inte att bekräfta i en andra kursserie.", **x)
            elif not ok:
                self.valj_bort("kort", s, txt, **x)
            elif c.iloc[-1] / c[t] - 1 < SLACKT:
                self.valj_bort("kort", s, f"Har fallit {proc(1 - c.iloc[-1] / c[t])} sedan signalen, så den räknas som släckt.", **x)
            elif not self.pausad("kort"):
                n += 1
                self.ny("kort", s, t.date(), volym=float(m["VR"].at[t, s]), m12=float(m["m12"].at[t, s]), rang=float(m["rm"].at[t, s]),
                        over200=float(m["sma"].at[t, s]), sig_kurs=float(c[t]), bolag=txt, bolag_ok=True, dagsupp=x["dagsupp"])
        self.tratt["kort"] = [["Aktier med kurser", self.antal["kurser"]], ["Handlas tillräckligt", self.antal["handlas"]],
                              ["Raketsignal på tio dagar", len(kand)], ["Klarade granskningen", n]]

    def medel(self):
        """En gång per månad, på månadsslutets kurser (allra första gången: senaste stängning)."""
        man = str(self.nu.date())[:7]
        nord = sorted(NORDEN & set(self.mat))
        if self.st.get("medel_man") == man or set(nord) & set(self.vantar) or self.pausad("medel"):
            return
        P, handlas = {}, 0
        for b in nord:
            m = self.mat[b]
            ix = m["medel"].index
            t = ix[-1] if "medel_man" not in self.st else ix[ix < pd.Timestamp(man + "-01")][-1]
            handlas += int((m["oms"].loc[t] > (1e5 if b in EURO else 1e6)).sum())
            P.update({s: (m["po"].at[t, s], t) for s in m["medel"].columns[m["medel"].loc[t]] if self.u.huvud[s] == 1})
        tim = self.k.tim(P)
        for s in [s for s in P if kurskoll(s, self.mat[self.u.bors[s]], tim) is False]:
            self.valj_bort("medel", s, "Kursen gick inte att bekräfta i en andra kursserie.")
            P.pop(s)
        monster, bol = len(P), self.siffror(P)
        po = pd.Series({s: x[0] for s, x in P.items() if s in bol.index and bol.vinst[s] > 0}, dtype=float)
        val = valj(po, self.u.bg.to_dict(), ANTAL["medel"])
        for s in val:
            m, t = self.mat[self.u.bors[s]], P[s][1]
            ok, txt = bolagskoll(bol.loc[s] if s in bol.index else None, self.st["matris"]["Norden"]["antal"])
            self.ny("medel", s, t.date(), poang=float(P[s][0]), m12=float(m["m12"].at[t, s]), rang=float(m["rm2"].at[t, s]), brk=int(m["brk"].at[t, s]),
                    hi=float(m["hi"].at[t, s]), over200=float(m["sma"].at[t, s]), bolag=txt, bolag_ok=ok)
        fler = [s for s in po.sort_values(ascending=False).index if s not in val][:8]
        self.st.update(medel_man=man, medel_dag=str(self.nu.date()), medel_val=val,
                       medel_reserv=[[s, "Uppfyller mönstret, men tio andra låg högre eller så var branschen full."] for s in fler] +
                                    [[s, "Uppfyller mönstret, men " + ("bolaget går med förlust." if s in bol.index else "rapporterna saknas.")] for s in P if s not in po][:8],
                       medel_tratt=[["Nordiska aktier med kurser", sum(self.mat[b]["C"].shape[1] for b in nord)], ["Handlas tillräckligt", handlas],
                                    ["Uppfyller mönstret", monster], ["Går med vinst", len(po)], ["Rekommenderas", len(val)]])

    def lang(self, t):
        """En gång per kvartal, när rapporterna är inne."""
        man = str(self.nu.date())[:7]
        if t is None or self.vantar or self.pausad("lang") or not (self.nu.month in LANG_MANADER or "lang_man" not in self.st) or self.st.get("lang_man") == man:
            return
        x = pd.DataFrame({s: dict(hi=m["hi"][s].iloc[-1], m12=m["m12"][s].iloc[-1], rm=m["rm2"][s].iloc[-1]) for m in self.mat.values()
                          for s in m["C"].columns.intersection(t.index)}).T
        t = t.join(x)
        t = t[t.poang.notna() & (t.mcap > 2e9) & ~self.u.bransch.reindex(t.index).isin(EJ_LANG)]
        bra = t[(t.vinst > 0) & (t.rang > .7)]
        med = bra[(bra.hi > .8) & (bra.rm >= .5)]
        tim, val, vantar = self.k.tim(med.sort_values("poang", ascending=False).index[:60]), [], []
        nej = {s for s in tim if kurskoll(s, self.mat[self.u.bors[s]], tim) is False}
        for o in ("Norden", "Europa"):
            val += valj(med.poang[(med.omr == o) & ~med.index.isin(nej)], self.u.bg.to_dict(), ANTAL["lang"], 1)
        for s in bra.drop(med.index).sort_values("poang", ascending=False).index[:8]:
            r = bra.loc[s]
            vantar.append([s, f"Bra siffror, men kursen är {proc(1 - r.hi)} under sin högsta på ett år. Vänta tills den vänt upp." if r.hi <= .8 else
                           "Bra siffror, men aktien har gått svagare än de flesta på sin börs det senaste året."])
        for s in val:
            r = t.loc[s]
            self.ny("lang", s, self.idag.date(), poang=float(r.poang), rang=float(r.rang), skal=varfor_lang(r), pe=float(1 / r.ep), mcap=float(r.mcap),
                    delar={k: round(float(r[k]), 3) if np.isfinite(r[k]) else None for k in DELAR}, rapport=r.rapport, hi=float(r.hi), m12=float(r.m12), starkare=float(r.rm))
        self.st.update(lang_man=man, lang_dag=str(self.nu.date()), lang_val=val, lang_reserv=vantar,
                       lang_tratt=[["Bolag med färska rapporter", len(t)], ["Vinst och bland de 30 % bästa", len(bra)], ["Kursen har medvind", len(med)],
                                   ["Rekommenderas", len(val)]])

    # -- steg 7
    def folj_upp(self):
        """Köps på stängningen första handelsdagen efter att aktien kom på listan. Totalavkastning mot börsens snitt (likaviktat)."""
        for p in self.st["poster"]:
            s = p["s"]
            if p["status"] == "avslutad" or s not in self.u.index or self.u.bors[s] not in self.mat or s not in self.mat[self.u.bors[s]]["A"]:
                continue
            m = self.mat[self.u.bors[s]]
            a, sn = m["A"][s].dropna(), m["snitt"]
            if not p["kop_dag"]:
                e = a.index[a.index > pd.Timestamp(p["listad"])]
                if not len(e):
                    continue
                p.update(kop_dag=str(e[0].date()), kop_kurs=float(m["C"].at[e[0], s]), uppd=str(e[0].date()), status="aktiv",
                         salj_senast=handelsdag(e[0], DAGAR[p["lista"]], self.u.bors[s]))
            slut = pd.Timestamp(p["salj_senast"])
            t0, t1 = pd.Timestamp(p["uppd"]), a.index[a.index <= min(a.index[-1], slut)][-1]
            if t1 > t0 and t0 in a.index:
                p["v"] *= float(a[t1] / a[t0])
                p["b"] *= float(sn[t1] / sn[t0])
                p["uppd"] = str(t1.date())
            if "prov" not in p and str(t1.date()) >= handelsdag(p["kop_dag"], PROV[p["lista"]], self.u.bors[s]):
                p["prov"] = p["v"] - p["b"]
            if a.index[-1] >= slut:
                p.update(status="avslutad", ut_dag=p["uppd"], ut_skal="Tiden är ute.")
            elif (m["C"].index > a.index[-1]).sum() > 10:
                p.update(status="avslutad", ut_dag=p["uppd"], ut_skal="Aktien handlas inte längre.")

    def facit(self, lista):
        """Går rekommendationerna som i provet? Minst 20 färdiga krävs. Affärerna överlappar, så bara hälften räknas som oberoende."""
        x = [p["prov"] for p in self.st["poster"] if p["lista"] == lista and "prov" in p]
        f = self.B["listor"][lista]["forvantat"]
        ut = dict(matta=len(x), kravs=20, forvantat=f["snitt"], utfall=float(np.mean(x)) if x else None, status="for_tidigt")
        if len(x) >= 20:
            z = (np.mean(x) - f["snitt"]) / (f["spridning"] / np.sqrt(len(x) / 2))
            ut.update(z=round(float(z), 2), status="under_plan" if z < -1.64 else "enligt_plan")
        return ut

    # -- utdata
    def aktie(self, p):
        s, l = p["s"], p["lista"]
        u, m = self.u.loc[s], self.mat[self.u.bors[s]]
        c, a = m["C"][s].dropna(), m["A"][s].dropna()
        ar = a.tail(252)
        vol, oms = float(m["vol"][s].iloc[-1]), float(m["oms"][s].iloc[-1]) * self.fx[u.valuta]
        fall, ar1 = float((ar / ar.cummax() - 1).min()), float(a.iloc[-1] / a.iloc[-min(253, len(a))] - 1)
        x = dict(s=s, namn=u.namn, bors=u.bors, land=u.land, valuta=u.valuta, bransch=u.bransch, kurs=float(c.iloc[-1]), kurs_dag=str(c.index[-1].date()),
                 dag=float(a.iloc[-1] / a.iloc[-2] - 1), man1=float(a.iloc[-1] / a.iloc[-22] - 1), ar1=ar1, under_topp=float(1 - m["hi"][s].iloc[-1]),
                 risk=dict(risktext(vol), fall=round(fall, 3)), kurva=[round(float(v / ar.iloc[0] * 100), 1) for v in ar.iloc[::-5].iloc[::-1]],
                 signal=p["signal"], listad=p["listad"], status=p["status"], kop_dag=p["kop_dag"], kop_kurs=p.get("kop_kurs"),
                 salj_senast=p.get("salj_senast") or handelsdag(p["listad"], DAGAR[l] + 1, u.bors), avk=p["v"] - 1 if p["kop_dag"] else None,
                 snitt=p["b"] - 1 if p["kop_dag"] else None)
        plats = tal(max(1, np.ceil(100 - 100 * p["rang"]))) if l != "lang" else None
        if l == "kort":
            st = styrka_kort(p, self.B["listor"]["kort"])
            niva = int(np.searchsorted(self.B["listor"]["kort"]["granser"], st))
            x.update(styrka=round(100 * st), styrka_text=("Svagare signal", "Vanlig signal", "Stark signal")[niva],
                     chans=self.B["listor"]["kort"]["chans"][("svag", "vanlig", "stark")[niva]], kop_senast=handelsdag(p["signal"], FARSK, u.bors),
                     varfor=[f"Steg {proc(p['dagsupp'])} på en dag ({_dag(p['signal'])}), med {tal(p['volym'])} gånger så mycket handel som vanligt.",
                             "Stängde samma dag över sin högsta kurs på ett år.", f"Upp {proc(ar1)} på ett år och hör till de {plats} % starkaste på börsen."])
            sedan = float(c.iloc[-1] / p["sig_kurs"] - 1)
            lage = dict(steg="Signalen", utfall="ok" if sedan >= SLACKT else "varning",
                        text=f"Kursen är {proc(abs(sedan), 1)} {'över' if sedan >= 0 else 'under'} signaldagens.")
        elif l == "medel":
            x.update(styrka=round(100 * p["poang"]), chans=self.B["listor"]["medel"]["chans"],
                     varfor=[f"Upp {proc(ar1)} på ett år och hör till de {plats} % starkaste på börsen.",
                             f"Nya årshögsta med ovanligt hög handel {p['brk']} dagar de senaste tre månaderna.",
                             f"{'På' if p['hi'] > .995 else proc(1 - p['hi']) + ' under'} sin högsta kurs på ett år, men inte överhettad: {proc(p['over200'])} över snittet för 200 dagar."])
            hi = 1 - x["under_topp"]
            lage = dict(steg="Mönstret", utfall="ok" if hi > .8 else "varning", text=f"Kursen är {proc(1 - hi)} under sin högsta på ett år." if hi < .995 else "Kursen är på sin högsta nivå på ett år.")
        else:
            x.update(styrka=round(100 * p["rang"]), chans=self.B["listor"]["lang"]["chans"][omrade(u.bors)], varfor=p["skal"], delar=p["delar"], pe=p["pe"],
                     mcap=p["mcap"], rapport=p["rapport"], granskas=handelsdag(p["kop_dag"] or p["listad"], PROV["lang"], u.bors))
            hi = 1 - x["under_topp"]
            lage = dict(steg="Medvind", utfall="ok" if hi > .8 else "varning", text=f"{'Upp' if ar1 >= 0 else 'Ner'} {proc(abs(ar1))} på ett år, {'på toppen' if hi > .995 else proc(1 - hi) + ' under toppen'}. Starkare än {tal(100 * p['starkare'])} % av aktierna på sin börs när den valdes.")
        k = kurskoll(s, m, self.tim)
        x["kontroller"] = [dict(steg="Kurserna", utfall="ok" if k else "varning", text="Dagskurserna stämmer med timkurserna." if k else
                                "Timkurser saknas, så kursen är inte dubbelkollad." if k is None else "Dagskurs och timkurs skiljer sig. Kolla kursen innan du köper."), lage]
        if l == "lang":
            x["kontroller"].append(dict(steg="Bolaget", utfall="ok", text=f"Bättre siffror än {tal(100 * p['rang'])} % av {self.st['matris'][omrade(u.bors)]['antal']} jämförda bolag. Senaste rapport: {_dag(p['rapport'])} {p['rapport'][:4]}."))
        else:
            x["kontroller"].append(dict(steg="Bolaget", utfall="ok" if p["bolag_ok"] else "varning", text=p["bolag"]))
        x["kontroller"] += [dict(steg="Handeln", utfall="ok" if oms > 5e6 else "varning", text=f"Handlas för {_mkr(oms)} en vanlig dag. Köp för högst {_mkr(storlek(oms))} åt gången."),
                            dict(steg="Svängningar", utfall="ok" if vol < .55 and fall > -.4 else "varning", text=f"{risktext(vol)['text']}. Största fallet det senaste året var {proc(-fall)}.")]
        x["max_order"] = storlek(oms)
        return x

    def data(self, sek):
        self.fx = self.k.valutor()
        levande = [p for p in self.st["poster"] if p["status"] != "avslutad" and p["s"] in self.u.index and p["s"] in self.mat.get(self.u.bors[p["s"]], {"C": {}})["C"]]
        self.tim = self.k.tim([p["s"] for p in levande])
        T, listor = _json("rek_texter.json"), []
        for l in LISTOR:
            kop, hall, f = [], [], self.facit(l)
            for p in (p for p in levande if p["lista"] == l):
                x = self.aktie(p)
                if l == "kort":
                    fardig = handelsdag(self.idag, 1, x["bors"]) <= x["kop_senast"] and x["kontroller"][1]["utfall"] == "ok"
                else:
                    fardig = p["s"] in self.st.get(l + "_val", [])
                fardig = fardig and x["kontroller"][0]["text"][:10] != "Dagskurs o" and f["status"] != "under_plan"
                x["rad"] = ("Köp senast " + _dag(x["kop_senast"]) if l == "kort" else "Går att köpa") if fardig else (
                    f"Behåll till {_dag(x['salj_senast'])}" if l != "lang" else f"Behåll. Ny granskning {_dag(x['granskas'])}") if p["kop_dag"] else "Vänta"
                x["beslut"] = "kop" if fardig else "behall" if p["kop_dag"] else "vanta"
                (kop if fardig else hall).append(x)
            kop.sort(key=lambda x: x["styrka"], reverse=True)
            hall.sort(key=lambda x: x["listad"], reverse=True)
            for s, skal in self.st.get(l + "_reserv", []):
                if s in self.u.index and s in self.mat[self.u.bors[s]]["C"] and (l, s) not in self.akt:
                    self.valj_bort(l, s, skal)
            alla = [p for p in self.st["poster"] if p["lista"] == l and p["kop_dag"]]
            klara = [dict(s=p["s"], namn=self.u.namn.get(p["s"], p["s"]), kop_dag=p["kop_dag"], ut_dag=p["ut_dag"], avk=p["v"] - 1, snitt=p["b"] - 1, skal=p.get("ut_skal"))
                     for p in alla if p["status"] == "avslutad"]
            uf = dict(antal=len(alla), klara=len(klara), avk=float(np.mean([p["v"] - 1 for p in alla])) if alla else None,
                      snitt=float(np.mean([p["b"] - 1 for p in alla])) if alla else None, battre=int(sum(p["v"] > p["b"] for p in alla)), facit=f)
            tr = self.tratt.get(l) or self.st.get(l + "_tratt") or []
            listor.append(dict(T[l], id=l, bevis=self.B["listor"][l]["bevis"], tratt=(tr + [["Rekommenderas nu", len(kop)]]) if l == "kort" else tr, kop=kop, hall=hall,
                               bortvalda=self.bort[l], klara=klara[-40:], uppfoljning=uf, uppdaterad=self.st.get(l + "_dag", str(self.nu.date()))))
        return dict(version=VERSION, skapad=self.nu.strftime("%Y-%m-%d %H:%M"), kurser_till=str(self.idag.date()), start=self.st["start"],
                    korning=dict(self.antal, sekunder=round(sek, 1), jamforda_bolag=sum(x["antal"] for x in self.st["matris"].values()), anmarkningar=self.fel),
                    laget=self.laget(), allmant=T["allmant"], nycklar=self.B["nycklar"], teman=self.teman(T), listor=listor)

    def laget(self):
        """Hur breda uppgångarna är just nu. Bakgrund, styr inga köp (att avstå i svag marknad gav inget i provet)."""
        ut = []
        for o in ("Norden", "Europa"):
            M = [m for b, m in self.mat.items() if omrade(b) == o]
            sma = np.concatenate([m["sma"].iloc[-1].where(m["oms"].iloc[-1] > 1e5).dropna().to_numpy() for m in M])
            r = pd.DataFrame({i: m["snitt"].pct_change() for i, m in enumerate(M)}).sort_index().mean(axis=1).fillna(0)
            v = (1 + r).cumprod()
            ut.append(dict(omrade=o, over200=float((sma > 0).mean()), man1=float(v.iloc[-1] / v.iloc[-22] - 1), ar1=float(v.iloc[-1] / v.iloc[-253] - 1)))
        return ut

    def teman(self, T):
        """Samhällsteman mätta med börshandlade temafonder. Bakgrund: sambandet med framtiden var svagt, så teman styr inga köp."""
        F = _json("rek_teman.json")
        K, rad = self.k.kurser(sorted({x for l in F.values() for x in l})), []
        for t, l in F.items():
            r = pd.DataFrame({x: K[x].A.pct_change() for x in l if x in K}).sort_index().mean(axis=1).dropna()
            if len(r) > 260:
                v = (1 + r).cumprod()
                rad.append(dict(tema=t, man1=float(v.iloc[-1] / v.iloc[-22] - 1), man6=float(v.iloc[-1] / v.iloc[-127] - 1), ar1=float(v.iloc[-1] / v.iloc[-253] - 1)))
        return dict(T["teman"], rad=sorted(rad, key=lambda x: -x["man6"]))


def _mkr(x):
    return f"{tal(x / 1e6, 0 if x >= 1e7 or x % 1e6 == 0 else 1)} Mkr" if x >= 1e6 else f"{tal(x / 1e3)} 000 kr" if x >= 1e3 else f"{tal(x)} kr"


def rena(o):
    if isinstance(o, dict):
        return {k: rena(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [rena(v) for v in o]
    if isinstance(o, (float, np.floating)):
        return round(float(o), 5) if np.isfinite(o) else None
    if isinstance(o, np.integer):
        return int(o)
    return o


def uppdatera(st, cache=None, nu=None):
    """Kör hela granskningen. st = eget tillstånd (dict, ändras på plats). Returnerar appens data. Samma dag kan köras flera gånger."""
    t0, nu, k = time.time(), nu or dt.datetime.now(SE), Kalla(cache)
    g = Granskning(universum(), k, st, nu)
    g.marknad()
    g.folj_upp()
    stora = g.stora_kollen()
    if "matris" not in st:
        raise RuntimeError("rapporterna gick inte att hämta, och det finns ingen tidigare jämförelse att använda")
    g.kort()
    g.medel()
    g.lang(stora)
    try:
        return rena(dict(g.data(time.time() - t0)))
    finally:
        k.spara()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ut", default="rek.json")
    ap.add_argument("--tillstand", default="rek_tillstand.json")
    ap.add_argument("--fran-cache", default=None)
    ap.add_argument("--nu", default=None)
    a = ap.parse_args()
    S = json.load(open(a.tillstand, encoding="utf-8")) if os.path.exists(a.tillstand) else {}
    ut = uppdatera(S, cache=a.fran_cache, nu=dt.datetime.fromisoformat(a.nu).replace(tzinfo=SE) if a.nu else None)
    json.dump(ut, open(a.ut, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(rena(S), open(a.tillstand, "w", encoding="utf-8"), ensure_ascii=False)
    print("klart på", ut["korning"]["sekunder"], "s;", {x["id"]: (len(x["kop"]), len(x["hall"]), len(x["bortvalda"])) for x in ut["listor"]}, ut["korning"]["anmarkningar"])

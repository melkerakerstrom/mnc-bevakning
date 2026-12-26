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

RAKET  (från 3 mån)   Stänger över högsta kursen på 252 dagar, stiger minst 4 % den dagen, omsätts minst 3 gånger medianen (63 d),
                     bland de 30 % starkaste på 12 månader på sin börs, mindre än 50 % över 200-dagarssnittet. Bolaget ska gå med
                     vinst och höra till den bättre halvan i steg 4. Går att köpa i 10 handelsdagar så länge kursen inte ligger mer
                     än 3 % under signaldagens.
MEDEL  (6 månader)   Vid månadsskifte, Norden: minst två volymutbrott på 63 dagar, bland de 30 % starkaste på 12 månader, mindre än
                     50 % över 200-dagarssnittet, högst 10 % under årshögsta, bolaget går med vinst. Tio bästa, högst två per bransch.
                     Hålls 126 handelsdagar.
LÅNG   (år)          Mars, juni, september, december: bland de 30 % bästa i steg 4, vinst, högst 20 % under årshögsta och i den
                     starkare halvan på 12 månader. Fem i Norden och fem i övriga Europa, en per bransch.

KÖP     Raket: direkt, i 10 handelsdagar. Medel och lång: köporder 1,5 dagssvängningar under signalkursen, köp ändå på fönstrets sista dag
        (21 och 42 handelsdagar). Aldrig mer än 15 % över signalkursen, aldrig långt under den (3, 10 och 5 %).
ÄGA     63, 126 och 252 handelsdagar. Är aktien stark på säljdagen (bland de 30 % bästa på 12 månader på sin börs, högst 20 % under
        årshögsta, över 200-dagarssnittet) behålls den 63, 126 och 126 dagar till, tills den varit med ett, två och tre år.
SÄLJ    På säljdagen om den inte längre är stark. Medel och lång även om kursen stänger 20 % under köpkursen (nödbroms).
MÅL     Medel och raket: den kurs som omkring hälften når före säljdagen, räknad ur aktiens svängningar. När målet nås ges en signal, ingen order:
        användaren väljer att skydda vinsten (behåll, men sälj om kursen stänger under ett golv på en fjärdedel av målets vinst), behålla utan golv
        eller ta vinsten. Den som behåller får ett nytt mål från dagens kurs, och nås det höjs golvet. Listan själv följer planen till säljdagen:
        golvet gav fler affärer med vinst men lägre avkastning på en av fyra listor i provet, och att alltid sälja vid målet kostade mest.
EGNA    innehav_besked och order_besked räknar samma regler från användarens egen köpkurs och köpdag.
TOPPVAL Raketsignal där aktien är starkare än 95 % av sin börs på ett år. Det enda som ger en köpnotis.
VÄNTAD  Börsen (8 % per år) plus listans försprång plus aktiens styrka och bolagets siffror, till första säljdagen. Spannet och chansen till
        förlust räknas ur aktiens svängningar. Klarade alla fem kraven på åtta nya börser, men skillnaderna mellan aktierna är små.
SÄKERHET 0–100: 100 minus risken i procent att någon gång inom sex månader ligga minst 20 % under köpkursen, skattad ur svängningarna.

BÖRSEN  Bakgrund, ingen spärr: ligger ett likaviktat index över områdets aktier under sitt snitt för 200 dagar visas halv insats som ett lugnare val för
        medel och raket. I provet gav det i snitt lika mycket per år och en knapp femtedel mindre största fall, men europeiska raketer tappade.
Reglerna är låsta (rekommendationer/ i projektfilerna: FORREGISTRERING.md, TILLAGG1–10.md). Ändra dem inte utan ett nytt prov och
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
VERSION = "1.6"
CHART = "https://query{}.finance.yahoo.com/v8/finance/chart/{}"
FUND = "https://query{}.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/{}"
NORDEN = {"Stockholm", "Helsingfors", "Köpenhamn", "Oslo"}
EURO = {"Helsingfors", "Frankfurt", "Paris", "Amsterdam", "Bryssel", "Milano"}
LISTOR = ("lang", "medel", "kort")
DAGAR = dict(kort=63, medel=126, lang=252)       # första säljdagen, i handelsdagar efter köpet
FORLANG = dict(kort=63, medel=126, lang=126)     # så länge till behålls en aktie som är stark på säljdagen
MAX_FORLANG = dict(kort=3, medel=3, lang=4)
INGANG = dict(kort=dict(rabatt=0, golv=.03, fonster=10), medel=dict(rabatt=1.5, golv=.10, fonster=21), lang=dict(rabatt=1.5, golv=.05, fonster=42))
TAK = .15                                        # betala högst så mycket över signalkursen
BROMS = .20                                      # nödbroms för medel och lång
BROMS_GOLV = .25                                 # så långt ner brukar en bromsad affär som mest hinna (9 av 10), alltså spannets golv
MAL_LISTOR = ("kort", "medel")                   # listor med säljmål (tillägg 8)
MAL_STARK = .90                                  # starkare än så stor del av börsen när målet nås: blir oftare en riktigt stor uppgång
MAL_GOLV = .25                                   # så stor del av målets vinst skyddar golvet (tillägg 9)
AVGIFT = .0035                                   # avgift per köp och sälj, golvet ligger över båda
MAL_VISAS = 5                                    # så många handelsdagar står signalen kvar
TOPPVAL = .95                                    # raket starkare än så stor del av sin börs på ett år: "något riktigt bra"
SAK = (0.658, 1.120, 0.435)                      # logit(risk) = a + b·ln(svängning 60 dagar) + c·ln(svängning 252 dagar)
INSATS = dict(Hög=("Hel insats", 1), Medel=("Två tredjedels insats", 2 / 3), Låg=("Halv insats", 1 / 2))
ANDEL = dict(kort=.02, medel=.05, lang=.05)      # hel insats: högst så stor del av sparpengarna i en aktie
PROV = dict(kort=63, medel=126, lang=252)        # efter så många dagar jämförs den med provet
EJ_AVANZA = "Klarar mönstret, men går inte att köpa på Avanza."
FARSK = INGANG["kort"]["fonster"]                # handelsdagar en raketsignal går att köpa
SLACKT = -INGANG["kort"]["golv"]                 # så långt under signaldagens kurs är signalen släckt
ANTAL = dict(medel=10, lang=5)                   # lang: per område
LANG_MANADER = {3, 6, 9, 12}                     # ny långsiktig lista vid första körningen i dessa månader
FINANS = {"Bank", "Försäkring", "Investeringar och betalningar", "Fastigheter"}
EJ_LANG = {"Investeringar och betalningar"}      # investmentbolag: vinsten är omvärderingar, inte pengar från kunder
POSTER = ["TotalRevenue", "NetIncome", "GrossProfit", "FreeCashFlow", "RepurchaseOfCapitalStock", "StockholdersEquity",
          "TotalAssets", "OrdinarySharesNumber"]
STOCK = {"StockholdersEquity", "TotalAssets", "OrdinarySharesNumber"}
MATT = ("fcfp", "ep", "buyb", "emission", "atillv", "gpa", "roe")
DELAR = ("kassa", "agar", "disciplin", "lonsam")
SENASTE = None                                   # den senaste granskningen, så att råden för egna innehav kan använda samma kurser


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
    d = pd.DataFrame({"C": q["close"], "A": adj, "V": q["volume"], "L": q["low"], "H": q["high"]}, index=ix).astype(float)
    d = d[~d.index.duplicated(keep="last")].dropna(subset=["C"])
    d = d[(d.C > 0) & (d.A > 0)]
    zon = r["meta"].get("exchangeTimezoneName", "Europe/Stockholm")
    d.attrs["splitar"] = sorted((str(pd.Timestamp(int(x["date"]), unit="s", tz="UTC").tz_convert(zon).date()), float(x["numerator"]) / float(x["denominator"]))
                                for x in ((r.get("events") or {}).get("splits") or {}).values() if x.get("numerator") and x.get("denominator"))
    return d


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
    """Kolumnen avanza: 1 = går att köpa där, 0 = går inte (jämförs med men väljs aldrig), tom = inte kontrollerad."""
    u = pd.read_csv(os.path.join(ROT, "config", "rek_universum.csv"), dtype=dict(avanza_id=str)).drop_duplicates("sym").set_index("sym")
    return u.assign(**{k: np.nan for k in ("avanza", "avanza_id", "avanza_slug") if k not in u})


# ----------------------------------------------------------------------------- 2–3 kurskoll och mönster
def panel(kurser, syms):
    d = {s: kurser[s] for s in syms if s in kurser and len(kurser[s]) > 60}
    P = {x: pd.DataFrame({s: v[x] for s, v in d.items()}).sort_index() for x in "CAV"}
    mot = lambda x: pd.DataFrame({s: (v[x] if x in v else v.C) / v.C for s, v in d.items()}).sort_index()  # noqa: E731
    lag, hog = mot("L").clip(.6, 1), mot("H").clip(1, 1.6)      # dagens lägsta och högsta mot stängningen
    n = P["C"].notna().sum(axis=1)
    kal = P["C"].index[(n > 0.5 * n.rolling(20, min_periods=1).median()) & (P["C"].index.dayofweek < 5)]
    A = P["A"].ffill(limit=5).reindex(kal)
    # felkurs som vänder nästa dag påverkar inte
    r = np.log(A).diff()
    fel = (r.abs() > 0.4) & ((r + r.shift(-1)).abs() < 0.15 * r.abs())
    return P["C"].ffill(limit=5).reindex(kal), A.where(~fel).ffill(limit=5), P["V"].reindex(kal), lag.reindex(kal).fillna(1), hog.reindex(kal).fillna(1)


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
    lr = np.log(A).diff()
    lr = lr.where(lr.abs() < 1.5)
    s60, s252 = lr.rolling(60, min_periods=45).std(), lr.rolling(252, min_periods=200).std()
    r12 = (A / A.shift(252)).rank(axis=1, pct=True)
    snitt = (1 + R.where(U2.shift(1, fill_value=False)).clip(-0.5, 1).mean(axis=1).fillna(0)).cumprod()
    return dict(R=R, VR=VR, m12=m12, rm=rm, rm2=rm2, sma=sma, hi=hi, raket=raket, brk=brk, medel=medel, po=po, vol=vol, s60=s60, s252=s252, r12=r12,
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


def dagar_till(fran, till, bors):
    """Handelsdagar från en dag till en annan."""
    ar = pd.Timestamp(fran).year
    H = np.array([x.date() for y in range(ar, ar + 5) for x in helger(bors, y)], dtype="datetime64[D]")
    return int(np.busday_count(pd.Timestamp(fran).date(), pd.Timestamp(till).date(), holidays=H))


def borsindex(A):
    """Likaviktat index över alla aktier i ett område, en matris per börs, och dess skick varje dag: 2 stark (över snittet för 200 dagar), 1 på väg upp (under det men över 50), 0 svag."""
    q = [a.pct_change(fill_method=None).clip(-.5, 1) for a in A]
    n = pd.concat([x.notna().sum(axis=1) for x in q], axis=1).sum(axis=1)
    v = (1 + (pd.concat([x.sum(axis=1) for x in q], axis=1).sum(axis=1) / n.clip(lower=1))[n > min(50, n.median() / 2)].fillna(0)).cumprod()
    s200, s50 = v.rolling(200).mean(), v.rolling(50).mean()
    return v, s200, pd.Series(np.where(v > s200, 2, np.where(v > s50, 1, 0)), v.index)[s200.notna()]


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


def pengar(x, valuta):
    """Pris i text, med så många decimaler som handeln brukar ha."""
    return tal(x, 0 if x >= 100 and abs(x - round(x)) < 1e-6 or x >= 1000 else 1 if x >= 200 else 2 if x >= 1 else 3) + "\u00a0" + dict(SEK="kr", NOK="norska kr", DKK="danska kr", EUR="euro").get(valuta, valuta)


def jamnt(x, at=np.floor):
    """Tre gällande siffror (29,88 blir 29,80), så att priset går att lägga i en köporder på börsen."""
    e = 10.0 ** (np.floor(np.log10(x)) - 2)
    return float(round(at(x / e + (-1e-9 if at is np.ceil else 1e-9)) * e, 6))


def sakerhet(s60, s252):
    """0–100: så många av hundra liknande aktier slapp falla 20 % under köpkursen inom sex månader."""
    if not np.isfinite(s60):
        return None
    v = [np.log(np.clip(x * np.sqrt(252), .08, 1.5)) for x in (s60, s252 if np.isfinite(s252) else s60)]
    poang = round(100 / (1 + np.exp(SAK[0] + SAK[1] * v[0] + SAK[2] * v[1])))
    return dict(poang=poang, klass="Hög" if poang >= 80 else "Medel" if poang >= 70 else "Låg")


def vantad(M, l, s60, s252, styrka, bolag):
    """Förväntad avkastning till första säljdagen, utdelning inräknad och avgifter inte. M = den låsta modellen (TILLAGG6.md).
    snitt = förväntan, lag och hog = åtta av tio utfall ligger mellan dem, median = hälften blev bättre, forlust = chansen att ligga under köpkursen."""
    if not np.isfinite(s60):
        return None
    L, kv = M["listor"][l], np.r_[.005, np.arange(1, 100) / 100, .995]
    H = L["dagar"]
    h = M["horisont"][str(H)]
    v = [np.log(np.clip(x * np.sqrt(252), .08, 1.5)) for x in (s60, s252 if np.isfinite(s252) else s60)]
    sv = np.exp(h["sigma"][0] + h["sigma"][1] * v[0] + h["sigma"][2] * v[1]) * np.sqrt(H / 252)
    egen = lambda x, k: L["b_" + k] * (x - L["m_" + k]) if x is not None and np.isfinite(x) else 0.0  # noqa: E731
    d = dict(borsen=(1 + M["marknad"]) ** (H / 252) - 1, listan=L["forsprang"], styrka=egen(styrka, "styrka"), bolag=egen(bolag, "bolag"))
    mu = sum(d.values())
    mitt, z = np.log1p(mu) - sv ** 2 / 2, np.array(h["z"])
    q = lambda k: float(np.exp(mitt + sv * np.interp(k, kv, z)) - 1)  # noqa: E731
    return dict(snitt=float(mu), lag=q(.1) if l == "kort" else max(q(.1), -BROMS_GOLV), lag_utan_broms=q(.1), median=q(.5), hog=q(.9), forlust=float(np.interp(-mitt / sv, z, kv)), delar={k: float(x) for k, x in d.items()})


def malniva(M, l, s60, s252):
    """Säljmålet som andel över köpkursen, i hela procent: den topp som hälften når före första säljdagen. M = rek_bevis.listor[l].mal."""
    if l not in MAL_LISTOR or not np.isfinite(s60):
        return None
    v = [np.log(np.clip(x * np.sqrt(252), .08, 1.5)) for x in (s60, s252 if np.isfinite(s252) else s60)]
    return round(float(np.exp(M["koef"][0] + M["koef"][1] * v[0] + M["koef"][2] * v[1])), 2)


def nytt_mal(kurs, niva, kvar, l, gammalt):
    """Målet flyttas när det nåtts och aktien behålls: en ny topp från dagens kurs, mindre ju kortare tid som är kvar till säljdagen."""
    return max(gammalt, kurs * (1 + niva * np.sqrt(max(kvar, 5) / DAGAR[l])))


def splitkvot(splitar, dag):
    """Så många aktier en aktie köpt dagen dag har blivit genom splittar sedan dess."""
    return float(np.prod([k for d, k in splitar if d > str(dag)[:10]]))


def golvniva(x):
    """Golvet när ett mål har nåtts, båda som gånger köpkursen: avgifterna och en fjärdedel av målets vinst."""
    return 1 + 2 * AVGIFT + MAL_GOLV * (x - 1)


def mal_text(B, l, r12, nytt, golv, kop, val):
    """Beslutsunderlaget när målet är nått: tre val, och hur det gått för liknande aktier med vart och ett av dem."""
    stark_ = bool(np.isfinite(r12) and r12 > MAL_STARK)
    G, kr = B["listor"][l]["mal"]["val"]["stark" if stark_ else "ovrig" if np.isfinite(r12) else "alla"], lambda v: pengar(v, val)
    if stark_:
        lage = f"Aktien är starkare än {proc(min(np.floor(100 * r12) / 100, .99))} av sin börs på ett år. Så starka aktier har oftare än andra fortsatt långt."
    elif not np.isfinite(r12):
        lage = "Hur stark aktien är mot sin börs går inte att räkna, så siffrorna gäller alla aktier som nått målet."
    else:
        lage = "Aktien är inte bland de allra starkaste på sin börs just nu. Sådana har mer sällan fortsatt långt."
    tur = lambda k: f"{'Nästan alla' if G[k]['vinst'] > .985 else tal(100 * G[k]['vinst']) + ' av 100'} slutade med vinst, {'+' + proc(G[k]['snitt'])} i snitt."  # noqa: E731
    valen = [("golv", "Skydda vinsten", f"Behåll aktien, men sälj om den stänger under {kr(golv)}. Då slutar affären ungefär {proc(golv / kop - 1)} upp."),
             ("plan", "Behåll hela vägen", f"Behåll till säljdagen, även om kursen faller tillbaka. Nästa mål är {kr(nytt)}."),
             ("ta", "Ta vinsten", "Sälj allt och köp nästa aktie på listan.")]
    return dict(stark=stark_, starkare_an=float(r12) if np.isfinite(r12) else None, text=lage, forslag="golv", antal=G["n"],
                val=[dict(id=k, rubrik=a, text=b, historik=tur(k), vinst=G[k]["vinst"], snitt=G[k]["snitt"], upp50=G[k]["upp50"]) for k, a, b in valen])


def stark(m, s, t):
    """Kontrollen på säljdagen: tre krav, alla ska vara uppfyllda."""
    r, h, o = (float(m[k].at[t, s]) for k in ("r12", "hi", "sma"))
    return [dict(ok=bool(r >= .7), text=f"Starkare än {tal(100 * r)} % av börsen på ett år (kravet är 70 %)" if np.isfinite(r) else "För kort historik för att jämföra ett år bakåt"),
            dict(ok=bool(h > .8), text=f"{proc(1 - h)} under årets högsta kurs (högst 20 % tillåts)" if h < .995 else "På årets högsta kurs"),
            dict(ok=bool(o > 0), text=f"{proc(abs(o))} {'över' if o > 0 else 'under'} snittkursen för 200 dagar" + ("" if o > 0 else " (ska vara över)"))]


# ----------------------------------------------------------------------------- 6 beslut
class Granskning:
    def __init__(self, u, kalla, st, nu):
        self.u, self.k, self.st, self.nu = u, kalla, st, nu
        self.ej_avanza = set(u.index[u.avanza == 0])
        self.B, self.mat, self.fel, self.bort, self.tratt = _json("rek_bevis.json"), {}, [], {x: [] for x in LISTOR}, {}
        if st.get("version") != VERSION and not any(p.get("kop_dag") for p in st.get("poster", [])):
            st.clear()                                           # nya regler innan något har köpts: börja om från början
        st["version"] = VERSION
        st.setdefault("poster", [])
        st.setdefault("start", str(nu.date()))
        self.akt = {(p["lista"], p["s"]): p for p in st["poster"] if p["status"] != "avslutad"}

    # -- steg 1–3
    def marknad(self):
        kurser = self.k.kurser(self.u.index)
        ra = {}
        for b, g in self.u.groupby("bors"):
            C, A, V, L, X = panel(kurser, list(g.index))
            if len(C) < 260 or C.shape[1] < 15:
                self.fel.append(f"{b}: för få kurser")
                continue
            if C.index[-1].date() == self.nu.date() and self.nu.hour < 18:      # dagens ofärdiga stapel räknas inte
                C, A, V, L, X = (x.iloc[:-1] for x in (C, A, V, L, X))
            ra[b] = (C, A, V, L, X)
        self.idag = max(x[0].index[-1] for x in ra.values())
        self.vantar = {}
        for b, (C, A, V, L, X) in ra.items():
            h = hal(b, C, V, pd.bdate_range(self.idag - pd.Timedelta(days=16), self.idag), self.k)
            if h:
                self.vantar[b] = str(h[0].date())
                self.fel.append(f"{b}: dagskurser saknas för {', '.join(str(t.date()) for t in h)}, inga nya köp därifrån")
            self.mat[b] = dict(signaler(C, A, V, b in EURO), lag=L, hog=X)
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
                p.pop("salj_nu", None) if p.get("salj_nu", {}).get("typ") == "tid" else None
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
            elif s in self.ej_avanza:
                self.valj_bort("kort", s, EJ_AVANZA, **x)
            elif not ok:
                self.valj_bort("kort", s, txt, **x)
            elif c.iloc[-1] / c[t] - 1 < SLACKT:
                self.valj_bort("kort", s, f"Har fallit {proc(1 - c.iloc[-1] / c[t])} sedan signalen, så den räknas som släckt.", **x)
            elif not self.pausad("kort"):
                n += 1
                self.ny("kort", s, t.date(), volym=float(m["VR"].at[t, s]), m12=float(m["m12"].at[t, s]), rang=float(m["rm"].at[t, s]),
                        over200=float(m["sma"].at[t, s]), sig_kurs=float(c[t]), bolag=txt, bolag_ok=True, bolag_rang=float(r.rang), dagsupp=x["dagsupp"])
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
        for s in self.ej_avanza & set(P):
            self.valj_bort("medel", s, EJ_AVANZA)
            P.pop(s)
        po = pd.Series({s: x[0] for s, x in P.items() if s in bol.index and bol.vinst[s] > 0}, dtype=float)
        val = valj(po, self.u.bg.to_dict(), ANTAL["medel"])
        for s in val:
            m, t = self.mat[self.u.bors[s]], P[s][1]
            r = bol.loc[s] if s in bol.index else None
            ok, txt = bolagskoll(r, self.st["matris"]["Norden"]["antal"])
            self.ny("medel", s, t.date(), poang=float(P[s][0]), m12=float(m["m12"].at[t, s]), rang=float(m["rm2"].at[t, s]), brk=int(m["brk"].at[t, s]),
                    hi=float(m["hi"].at[t, s]), over200=float(m["sma"].at[t, s]), bolag=txt, bolag_ok=ok, bolag_rang=float(r.rang) if r is not None else None)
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
        nej = {s for s in tim if kurskoll(s, self.mat[self.u.bors[s]], tim) is False} | self.ej_avanza
        for s in [s for s in med.sort_values("poang", ascending=False).index[:20] if s in self.ej_avanza]:
            self.valj_bort("lang", s, EJ_AVANZA)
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

    def ingang(self, p):
        """Priserna för den senaste signalen, omräknade för utdelningar och splittar sedan dess."""
        s, l = p["s"], p["lista"]
        b, g = self.u.bors[s], INGANG[l]
        m = self.mat[b]
        c, a = m["C"][s].dropna(), m["A"][s].dropna()
        t = a.index[a.index <= pd.Timestamp(p.get("fornyad", p["signal"]))][-1]
        sig, s60 = float(c.iloc[-1] * a[t] / a.iloc[-1]), float(m["s60"].at[t, s])
        rabatt = min(g["rabatt"] * s60, .6 * g["golv"]) if np.isfinite(s60) else 0
        return dict(signal_kurs=sig, signal_dag=str(t.date()), bra_pris=jamnt(sig * (1 - rabatt)), hogst=jamnt(sig * (1 + TAK)), lagst=jamnt(sig * (1 - g["golv"]), np.ceil),
                    kop_senast=handelsdag(t, g["fonster"], b))

    # -- steg 7
    def folj_upp(self):
        """Följer varje råd precis som planen säger, dag för dag. Totalavkastning mot börsens snitt (likaviktat).
        Raketer köps på stängningen dagen efter att de kom på listan. Övriga när kursen når ordern, annars på stängningen köpfönstrets sista dag."""
        for p in self.st["poster"]:
            s, l = p["s"], p["lista"]
            if p["status"] == "avslutad" or s not in self.u.index or self.u.bors[s] not in self.mat or s not in self.mat[self.u.bors[s]]["A"]:
                continue
            bors = self.u.bors[s]
            m = self.mat[bors]
            a, sn = m["A"][s].dropna(), m["snitt"]
            for t in a.index[a.index > pd.Timestamp(p.get("uppd") or p.get("sett") or p["listad"])]:
                i = a.index.get_loc(t)
                if not p["kop_dag"]:
                    q, k = self.ingang(p), float(m["C"][s].dropna().iloc[-1] / a.iloc[-1])      # k: från justerad kurs till dagens priser
                    slut, lag = k * a.iloc[i], k * a.iloc[i] * m["lag"].at[t, s]
                    pris = slut if l == "kort" else q["bra_pris"] if lag <= q["bra_pris"] else slut if str(t.date()) >= q["kop_senast"] else None
                    p["sett"] = str(t.date())
                    if pris is None:
                        continue
                    if pris == slut and l != "kort" and not q["lagst"] <= slut <= q["hogst"]:
                        p.update(status="avslutad", ut_dag=str(t.date()), ut_skal="Köptes aldrig, kursen låg utanför gränserna.")
                        break
                    d = float(m["C"].at[t, s] / slut)                # tillbaka till den dagens priser
                    p.update(kop_dag=str(t.date()), kop_kurs=pris * d, uppd=str(t.date()), status="aktiv", v=float(slut / pris), salj_senast=handelsdag(t, DAGAR[l], bors),
                             sakerhet_kop=(sakerhet(float(m["s60"].at[t, s]), float(m["s252"].at[t, s])) or {}).get("poang"),
                             vantad=self.vantad(p, m, t), kop_c=float(m["C"].at[t, s]))
                    q = self.malprocent(p, m, t)
                    p.update(mal=q and dict(procent=q, kurs=jamnt(p["kop_kurs"] * (1 + q), np.ceil), golv=None))      # kronor i köpdagens aktier
                    continue
                p["v"] *= float(a.iloc[i] / a.iloc[i - 1])
                p["b"] *= float(sn[t] / sn[a.index[i - 1]])
                p["uppd"] = str(t.date())
                if "prov" not in p and p["uppd"] >= handelsdag(p["kop_dag"], PROV[l], bors):
                    p.update(prov=p["v"] - p["b"], prov_v=p["v"] - 1)
                if p.get("salj_nu") and p["uppd"] >= p["salj_nu"]["dag"]:
                    p.setdefault("prov", p["v"] - p["b"])
                    p.setdefault("prov_v", p["v"] - 1)
                    p.update(status="avslutad", ut_dag=p["uppd"], ut_skal=p["salj_nu"]["skal"])
                    break
                if p.get("mal"):
                    M, z, slut = p["mal"], self.delat(p), float(m["C"].at[t, s])
                    niva, k0 = M["kurs"] * z, p["kop_kurs"] * z
                    if slut * float(m["hog"].at[t, s]) >= niva * (1 - 1e-9):     # målet nåddes: listan behåller, målet flyttas från dagens kurs och golvet höjs
                        M["golv"] = max(M["golv"] or 0, jamnt(k0 * golvniva(niva / k0)) / z)
                        M["kurs"] = jamnt(nytt_mal(slut, M["procent"], dagar_till(p["uppd"], p["salj_senast"], bors), l, niva), np.ceil) / z
                        r = float(m["r12"].at[t, s])
                        p.setdefault("malnadd", []).append(dict(dag=p["uppd"], kurs=niva / z, nytt=M["kurs"], golv=M["golv"], r12=r if np.isfinite(r) else None, v=p["v"], b=p["b"]))
                    if M["golv"] and "golv_ut" not in p and slut < M["golv"] * z:
                        p["golv_ut"] = dict(dag=p["uppd"], v=p["v"], b=p["b"])   # listan behåller, men visar hur det gått för den som skyddade vinsten
                imorgon = handelsdag(t, 1, bors)
                if l != "kort" and p["v"] <= 1 - BROMS and p.get("salj_nu", {}).get("typ") != "broms":
                    p["salj_nu"] = dict(typ="broms", dag=imorgon, skal=f"Nödbromsen: kursen föll {proc(1 - p['v'])} under köpkursen.")
                elif not p.get("salj_nu") and imorgon >= p["salj_senast"]:
                    n, krav = p.get("forlangd", 0), stark(m, s, t)
                    if n < MAX_FORLANG[l] and all(x["ok"] for x in krav):
                        p.update(forlangd=n + 1, salj_senast=handelsdag(p["salj_senast"], FORLANG[l], bors))
                    else:
                        p["salj_nu"] = dict(typ="tid", dag=imorgon, skal="Säljdagen kom och aktien var inte längre stark." if n < MAX_FORLANG[l] else "Längsta tiden är ute.")
            if p["status"] != "avslutad" and (m["C"].index > a.index[-1]).sum() > 10:
                p.update(status="avslutad", ut_dag=p.get("uppd"), ut_skal="Aktien handlas inte längre.")

    def malprocent(self, p, m, t):
        return malniva(self.B["listor"][p["lista"]]["mal"], p["lista"], float(m["s60"].at[t, p["s"]]), float(m["s252"].at[t, p["s"]])) if p["lista"] in MAL_LISTOR else None

    def delat(self, p):
        """1 tills aktien delas, sedan så mycket kursen räknats om sedan köpet."""
        q = p.get("kop_c") and self.mat[self.u.bors[p["s"]]]["C"][p["s"]].get(pd.Timestamp(p["kop_dag"]))
        q = q / p["kop_c"] if q and np.isfinite(q) else 1.0
        return q if abs(q - 1) > .1 else 1.0

    def vantad(self, p, m, t):
        g = lambda k: float(m[k].at[t, p["s"]])  # noqa: E731
        return vantad(self.B["vantad"]["modell"], p["lista"], g("s60"), g("s252"), g("r12"), p["rang"] if p["lista"] == "lang" else p.get("bolag_rang"))

    def vantad_ut(self, p, m, t, till, lage):
        """Förväntan som siffror och färdiga meningar. Köpta aktier behåller den siffra som gällde vid köpet, så att den går att rätta mot utfallet."""
        agd = bool(p["kop_dag"])
        v = p.get("vantad") if agd else self.vantad(p, m, t) if lage in ("kop", "nara") else None
        if not v:
            return None
        tid = dict(kort="3 månader", medel="6 månader", lang="ett år")[p["lista"]]
        pm = lambda x: ("+" if round(100 * x) > 0 else "") + proc(x)  # noqa: E731
        tio = int(np.clip(round(10 * v["forlust"]), 1, 9))
        ord_ = ["", "en", "två", "tre", "fyra", "fem", "sex", "sju", "åtta", "nio"][tio]
        ut = dict(v, visa=pm(v["snitt"]), tid=tid, spann=f"{pm(v['lag'])} till {pm(v['hog'])}", forlust_av_tio=tio,
                  av_10000={k: int(round(100 * (1 + v[k])) * 100) for k in ("lag", "median", "snitt", "hog")}, lage="fore")
        broms = " Nödbromsen är inräknad." if v["lag"] > v["lag_utan_broms"] else ""
        ut["text"] = (f"I snitt räknar vi med omkring {pm(v['snitt'])} på {tid} för en sådan aktie. Åtta av tio hamnar mellan {pm(v['lag'])} och {pm(v['hog'])}. "
                      f"Ungefär {ord_} av tio slutar med förlust.{broms}")
        d = [(v["delar"]["bolag"], "Bolagets siffror"), (v["delar"]["styrka"], "Kursens styrka")]
        egna = [f"{n} {'höjer' if x > 0 else 'sänker'} med {tal(abs(100 * x), 1)}" for x, n in d if abs(x) >= .0005]
        ut["darfor"] = (f"Börsen i stort brukar ge {tal(100 * v['delar']['borsen'], 1)} % på {tid} och listans mönster {tal(100 * v['delar']['listan'], 1)} till. "
                        + (" och ".join([egna[0]] + [e[0].lower() + e[1:] for e in egna[1:]]) + "." if egna else "Aktiens egna siffror ändrar inget.")).replace(" %", "\u00a0%")
        if agd:
            nu, sen = p["v"] - 1, bool(p.get("forlangd"))
            ut.update(lage="forlangd" if sen else "agd", hittills=nu, hittills_visa=pm(nu),
                      text=f"Vid köpet räknade vi med omkring {pm(v['snitt'])} på {tid}. Hittills är det {pm(nu)}." + (" Den tiden har gått, och aktien behålls för att den fortfarande är stark." if sen else f" Räkningen gäller till {_dag(till)}."))
        return ut

    def facit(self, lista):
        """Går rekommendationerna som i provet? Minst 20 färdiga krävs. Affärerna överlappar, så bara hälften räknas som oberoende."""
        x = [p["prov"] for p in self.st["poster"] if p["lista"] == lista and "prov" in p]
        f = self.B["listor"][lista]["forvantat"]
        ut = dict(matta=len(x), kravs=20, forvantat=f["snitt"], utfall=float(np.mean(x)) if x else None, status="for_tidigt")
        if len(x) >= 20:
            z = (np.mean(x) - f["snitt"]) / (f["spridning"] / np.sqrt(len(x) / 2))
            ut.update(z=round(float(z), 2), status="under_plan" if z < -1.64 else "enligt_plan")
        return ut

    def plan(self, p, x):
        """Köpsignal, ingångspris, ägartid, säljplan och säkerhet för en aktie, som siffror och som färdiga meningar."""
        s, l, bors, val = p["s"], p["lista"], x["bors"], x["valuta"]
        m, nu, i = self.mat[bors], x["kurs"], self.ingang(p)
        t, imorgon, kr = m["A"][s].dropna().index[-1], handelsdag(self.idag, 1, bors), lambda v: pengar(v, val)
        sista = i["kop_senast"]
        # köpsignal
        if imorgon > sista:
            tr = dict(lage="stangd", rubrik="Köpläget är över", text=f"Sista köpdagen var {_dag(sista)}. Vänta på nästa signal.")
        elif nu > i["hogst"]:
            tr = dict(lage="vanta", rubrik="Vänta, för dyr", text=f"Kursen har stigit mer än {proc(TAK)} sedan signalen. Köp bara om den kommer ner under {kr(i['hogst'])} senast {_dag(sista)}.")
        elif nu < i["lagst"]:
            tr = dict(lage="vanta", rubrik="Vänta, har fallit för mycket", text=f"Kursen är {proc(1 - nu / i['signal_kurs'])} under signalkursen. Då har läget oftast försvagats. Köp bara om den åter är över {kr(i['lagst'])} senast {_dag(sista)}.")
        elif l == "kort":
            tr = dict(lage="kop", rubrik="Köp nu", text=f"Köp {_dag(imorgon)} när börsen öppnat. " + (f"Dagens kurs är redan ett bra pris, {kr(i['bra_pris'])} eller lägre." if nu <= i["bra_pris"] else
                                                        f"Bra pris är {kr(i['bra_pris'])} eller lägre, men vänta inte på det: raketer som aldrig blev billigare steg mest."))
        elif nu <= i["bra_pris"]:
            tr = dict(lage="kop", rubrik="Köp nu", text=f"Kursen har kommit ner till ett bra pris. Köp {_dag(imorgon)}, för högst {kr(i['bra_pris'])}.")
        elif imorgon == sista:
            tr = dict(lage="kop", rubrik="Köp nu", text=f"Sista köpdagen är {_dag(sista)}. Köp till dagens kurs, för högst {kr(i['hogst'])}.")
        else:
            tr = dict(lage="nara", rubrik=f"Lägg köporder på {kr(i['bra_pris'])}", text=f"Lägg en köporder på {kr(i['bra_pris'])}, {proc(1 - i['bra_pris'] / nu, 1)} under dagens kurs. Har den inte gått in senast {_dag(sista)}, köp då till dagens kurs om den är högst {kr(i['hogst'])}.")
        tr["avstand_pct"] = i["bra_pris"] / nu - 1
        i.update(valuta=val, text=f"Bra pris: {kr(i['bra_pris'])}. Betala aldrig mer än {kr(i['hogst'])}. Under {kr(i['lagst'])} avstår du.")
        # ägartid
        agd = bool(p["kop_dag"])
        till, n = p["salj_senast"] if agd else handelsdag(imorgon, DAGAR[l], bors), p.get("forlangd", 0)
        lang, mer, tak = dict(kort=("omkring 3 månader", "3 månader", "ett år"), medel=("omkring 6 månader", "6 månader", "två år"), lang=("minst ett år", "ett halvår", "tre år"))[l]
        innehav = dict(dagar=DAGAR[l], forlang_dagar=FORLANG[l], till_datum=till, forlangd=n,
                       text=f"Äg i {lang}, till {_dag(till)} {till[:4]}. Är aktien fortfarande stark då behåller du den {mer} till, som längst i {tak}.")
        if n:
            innehav["text"] = f"Var stark på säljdagen och behålls därför till {_dag(till)} {till[:4]}. Som längst i {tak}."
        # sälj
        krav = stark(m, s, t)
        ok, sn = sum(k["ok"] for k in krav), p.get("salj_nu")
        broms = None if l == "kort" else (1 - BROMS) * (nu / p["v"] if agd else i["bra_pris"] if tr["lage"] == "nara" else nu)
        broms = broms and jamnt(broms)
        kvar = int(np.busday_count(imorgon, till)) if agd else None
        if sn:
            sa = dict(lage="salj", rubrik="Sälj", text=f"Sälj {_dag(imorgon)}. {sn['skal']}")
        elif agd and kvar <= 10 and ok < 3:
            sa = dict(lage="snart", rubrik="Säljdagen närmar sig", text=f"Säljdag {_dag(till)}. Som det ser ut nu ska aktien säljas då, för den klarar bara {ok} av 3 krav.")
        elif agd:
            sa = dict(lage="behall", rubrik="Behåll", text=f"Nästa beslut {_dag(till)} {till[:4]}. " + ("Klarar alla tre kraven för att behållas längre." if ok == 3 else f"Klarar just nu {ok} av 3 krav för att behållas längre."))
        else:
            sa = dict(lage="ej_kopt", rubrik=f"Säljdag {_dag(till)} {till[:4]}", text="Behåll den på säljdagen om den då är bland börsens 30 % starkaste, högst 20 % under årets högsta och över snittkursen för 200 dagar. Annars säljer du.".replace(" %", "\u00a0%"))
        sa.update(datum=till, broms=broms, krav=krav, klarar=ok, dagar_kvar=kvar, broms_text=None if broms is None else f"Nödbroms: stänger kursen under {kr(broms)} ({proc(BROMS)} under köpkursen) säljer du dagen efter.")
        tg = self.mal_ut(p, m, t, tr["lage"], i, nu, val)
        # säkerhet
        sk = sakerhet(float(m["s60"].at[t, s]), float(m["s252"].at[t, s]))
        if sk:
            f, h = INSATS[sk["klass"]], self.B["listor"][l]["sakerhet"][sk["klass"]]
            sk.update(vid_kop=p.get("sakerhet_kop"), risk_pct=100 - sk["poang"], insats=f[0], insats_andel=round(f[1], 2), max_andel=round(ANDEL[l] * f[1] * 200) / 200, historik=h,
                      text=f"Av 100 aktier som svänger lika mycket föll {100 - sk['poang']} någon gång minst {proc(.2)} under köpkursen inom sex månader.")
        bl = self.borsen(omrade(self.u.bors[s])) if l in MAL_LISTOR and not agd else None      # börsens skick i bakgrunden, bara före köpet
        svag = bl and bl["insats"] < 1
        if sk and bl:
            sk.update(borsen=bl["lage"], insats_lugn=round(sk["max_andel"] / 2, 4) if svag else None)
        plan = [dict(steg="Köp", text=tr["text"]),
                dict(steg="Hur mycket", text=f"{sk['insats']}: högst {proc(sk['max_andel'], 0 if round(100 * sk['max_andel'], 1) % 1 == 0 else 1)} av sparpengarna, eftersom säkerheten är {sk['klass'].lower()}." if sk else "Halv insats, historiken är för kort för ett säkerhetsbetyg.") if not svag else
                dict(steg="Hur mycket", text=(f"{sk['insats']}: högst {proc(sk['max_andel'], 0 if round(100 * sk['max_andel'], 1) % 1 == 0 else 1)} av sparpengarna, eftersom säkerheten är {sk['klass'].lower()}." if sk else "Halv insats, historiken är för kort för ett säkerhetsbetyg.")
                     + f" Börsen är {'svag' if bl['lage'] == 'svag' else 'på väg upp men under sitt snitt'} just nu, så hälften av det är ett lugnare val."),
                dict(steg="Äg", text=innehav["text"]), *([dict(steg="Mål", text=tg["text"])] if tg else []), dict(steg="Sälj", text=sa["text"] + (" " + sa["broms_text"] if broms else " Ingen nödbroms: på raketer hjälpte den knappt."))]
        return dict(ingang=i, trigger=tr, innehav=innehav, salj_trigger=tg, salj=sa, sakerhet=sk, vantad=self.vantad_ut(p, m, t, till, tr["lage"]), plan=plan, kop_senast=sista, salj_senast=till)

    def mal_ut(self, p, m, t, lage, i, nu, val):
        """Säljmålet som siffror och färdiga meningar. Före köpet räknas det på det pris man väntas betala."""
        agd = bool(p["kop_dag"])
        q = (p.get("mal") or {}).get("procent") if agd else self.malprocent(p, m, t)
        if not q:
            return None
        kr, b = lambda v: pengar(jamnt(v, np.ceil), val), self.B["listor"][p["lista"]]["mal"]
        z = self.delat(p) if agd else 1.0
        kurs = p["mal"]["kurs"] * z if agd else (i["bra_pris"] if lage == "nara" else nu) * (1 + q)
        h = p.get("malnadd") or []
        ny = bool(h) and h[-1]["dag"] >= str(m["C"].index[-min(MAL_VISAS, len(m["C"]))].date())
        ut = dict(procent=q, kurs=jamnt(kurs, np.ceil), valuta=val, andel=1, lage="nadd" if ny else "vantar", nadd=None, ganger=len(h), chans_andel=b["nadd"], chans=f"Ungefär {b['av_tio']} av tio liknande köp når dit före säljdagen.",
                  rubrik=f"Mål {kr(kurs)}", text=f"Målet är {kr(kurs)}, {proc(q)} över {'köpkursen' if agd else 'det pris du köper för'}. Ungefär hälften når dit före säljdagen. Då får du en signal och tre val: skydda vinsten, behåll hela vägen eller ta vinsten.")
        if agd:
            ut["kvar_pct"] = ut["kurs"] / nu - 1
        if h:
            f, over = h[-1]["kurs"] * z, p["mal"]["kurs"] / p["kop_kurs"] - 1
            golv, gu = jamnt(p["mal"]["golv"] * z), p.get("golv_ut")
            ut["nadd"] = dict(dag=h[-1]["dag"], kurs=jamnt(f, np.ceil), golv=golv, golv_ut=gu and gu["dag"], **mal_text(self.B, p["lista"], np.nan if h[-1]["r12"] is None else h[-1]["r12"], ut["kurs"], golv, p["kop_kurs"] * z, val))
            ut["text"] = f"Kursen nådde målet {kr(f)} den {_dag(h[-1]['dag'])}. " + (ut["nadd"]["text"] + " " if ny else "") + (
                f"Den stängde under golvet {pengar(golv, val)} den {_dag(gu['dag'])}, så den som valde att skydda vinsten har sålt. " if gu else f"Vill du skydda vinsten säljer du om den stänger under {pengar(golv, val)}. ") + f"Nästa mål är {kr(kurs)}, {proc(over)} över köpkursen."
            ut["rubrik"] = f"Målet {kr(f)} är nått" if ny else ut["rubrik"]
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
                 avk=p["v"] - 1 if p["kop_dag"] else None, snitt=p["b"] - 1 if p["kop_dag"] else None)
        x.update(self.plan(p, x))
        x.update(avanza=None if pd.isna(u.avanza) else bool(u.avanza), avanza_lank=f"https://www.avanza.se/aktier/om-aktien.html/{u.avanza_id}/{u.avanza_slug}"
                 if u.avanza == 1 and isinstance(u.avanza_id, str) else None)
        plats = tal(max(1, np.ceil(100 - 100 * p["rang"]))) if l != "lang" else None
        if l == "kort":
            st = styrka_kort(p, self.B["listor"]["kort"])
            niva = int(np.searchsorted(self.B["listor"]["kort"]["granser"], st))
            x.update(styrka=round(100 * st), styrka_text=("Svagare signal", "Vanlig signal", "Stark signal")[niva],
                     chans=self.B["listor"]["kort"]["chans"][("svag", "vanlig", "stark")[niva]],
                     varfor=[f"Steg {proc(p['dagsupp'])} på en dag ({_dag(p['signal'])}), med {tal(p['volym'])} gånger så mycket handel som vanligt.",
                             "Stängde samma dag över sin högsta kurs på ett år.", f"Upp {proc(ar1)} på ett år och hör till de {plats} % starkaste på börsen."])
            x["toppval"] = dict(id=f"topp:{s}:{p['signal']}", skal=f"{u.namn} gav en raketsignal {_dag(p['signal'])} och är samtidigt starkare än {tal(100 * p['rang'])} % av aktierna på sin börs på ett år. "
                                f"Sådana signaler har gått {self.B['toppval']['visa']} bättre än börsen på tre månader, andra raketer {self.B['toppval']['visa_ovriga']}.") if p["rang"] > TOPPVAL else None
            sedan = float(c.iloc[-1] / x["ingang"]["signal_kurs"] - 1)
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
                     mcap=p["mcap"], rapport=p["rapport"], granskas=x["salj_senast"])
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
                fardig = x["trigger"]["lage"] in ("kop", "nara") and (l == "kort" or p["s"] in self.st.get(l + "_val", [])) and not p.get("salj_nu")
                fardig = fardig and x["kontroller"][0]["text"][:10] != "Dagskurs o" and f["status"] != "under_plan"
                x["beslut"] = "kop" if fardig else "salj" if p.get("salj_nu") else "behall" if p["kop_dag"] else "vanta"
                x["rad"] = dict(kop=x["trigger"]["rubrik"], salj=x["salj"]["rubrik"], behall=f"Behåll till {_dag(x['salj_senast'])}", vanta=x["trigger"]["rubrik"])[x["beslut"]]
                if x["beslut"] == "behall" and x["salj_trigger"] and x["salj_trigger"]["lage"] == "nadd":
                    x["rad"] = "Målet nått"
                (kop if fardig else hall).append(x)
            kop.sort(key=lambda x: x["styrka"], reverse=True)
            hall.sort(key=lambda x: x["listad"], reverse=True)
            for s, skal in self.st.get(l + "_reserv", []):
                if s in self.u.index and s in self.mat[self.u.bors[s]]["C"] and (l, s) not in self.akt:
                    self.valj_bort(l, s, skal)
            alla = [p for p in self.st["poster"] if p["lista"] == l and p["kop_dag"]]
            klara = [dict(s=p["s"], namn=self.u.namn.get(p["s"], p["s"]), kop_dag=p["kop_dag"], ut_dag=p["ut_dag"], avk=p["v"] - 1, snitt=p["b"] - 1, skal=p.get("ut_skal"))
                     for p in alla if p["status"] == "avslutad"]
            mn = [p for p in alla if p.get("malnadd")]
            uf = dict(antal=len(alla), klara=len(klara), avk=float(np.mean([p["v"] - 1 for p in alla])) if alla else None,
                      snitt=float(np.mean([p["b"] - 1 for p in alla])) if alla else None, battre=int(sum(p["v"] > p["b"] for p in alla)), malnadda=len(mn), facit=f,
                      golv=dict(antal=len(mn), salda=sum("golv_ut" in p for p in mn), med=float(np.mean([p.get("golv_ut", p)["v"] - 1 for p in mn])), utan=float(np.mean([p["v"] - 1 for p in mn]))) if mn else None)
            matt = [p for p in alla if "prov_v" in p and p.get("vantad")]                # höll den förväntade avkastningen?
            uf["vantad"] = dict(matta=len(matt), vantat=float(np.mean([p["vantad"]["snitt"] for p in matt])), utfall=float(np.mean([p["prov_v"] for p in matt])),
                                i_spannet=float(np.mean([p["vantad"]["lag"] <= p["prov_v"] <= p["vantad"]["hog"] for p in matt]))) if matt else dict(matta=0)
            vv = [x["vantad"]["snitt"] for x in kop if x["vantad"]]
            for x in (x for x in kop if x["vantad"]):
                x["vantad"].update(rang=1 + sum(v > x["vantad"]["snitt"] + 1e-9 for v in vv), av=len(vv))
            tr = self.tratt.get(l) or self.st.get(l + "_tratt") or []
            listor.append(dict(T[l], id=l, bevis=self.B["listor"][l]["bevis"], tratt=(tr + [["Rekommenderas nu", len(kop)]]) if l == "kort" else tr, kop=kop, hall=hall,
                               bortvalda=self.bort[l], klara=klara[-40:], uppfoljning=uf, vantad=dict(snitt=float(np.mean(vv)), lagst=min(vv), hogst=max(vv)) if vv else None, uppdaterad=self.st.get(l + "_dag", str(self.nu.date()))))
        alla = {x["s"]: x["sakerhet"]["poang"] for y in listor for x in y["kop"] if x["sakerhet"]}
        for x in (x for y in listor for x in y["kop"] if x["sakerhet"]):
            fler = [T[y["id"]]["namn"] for y in listor for z in y["kop"] if z["s"] == x["s"] and z is not x]
            x["aven_pa"] = fler
            if fler:
                x["plan"].append(dict(steg="Obs", text=f"{x['namn']} står även på listan {' och '.join(fler)}, som har en egen plan. Köp den bara en gång och följ planen för listan du köpte från."))
            x["sakerhet"].update(rang=1 + sum(v > alla[x["s"]] for v in alla.values()), av=len(alla))
        return dict(version=VERSION, skapad=self.nu.strftime("%Y-%m-%d %H:%M"), kurser_till=str(self.idag.date()), start=self.st["start"],
                    korning=dict(self.antal, sekunder=round(sek, 1), jamforda_bolag=sum(x["antal"] for x in self.st["matris"].values()), anmarkningar=self.fel),
                    laget=self.laget(), borslage=dict(T["borslage"], bevis=self.B["borslage"]), allmant=T["allmant"], handla=dict(T["handla"], bevis=self.B["handla"]),
                    vantad=dict(T["vantad"], bevis=self.B["vantad"]["bevis"]), nycklar=self.B["nycklar"], teman=self.teman(T), toppval=self.B["toppval"], valutor=self.fx, listor=listor)

    def borsen(self, o):
        """Börsens skick i ett område, med färdiga texter. Bakgrund till insatsen, stoppar inga köp (tillägg 10)."""
        if o not in self.__dict__.setdefault("_borsen", {}):
            v, s200, lage = borsindex([m["A"] for b, m in self.mat.items() if omrade(b) == o])
            l, over = int(lage.iloc[-1]), float(v.iloc[-1] / s200.iloc[-1] - 1)
            bytt = lage.index[(lage != l).to_numpy()]
            sedan = str(lage.index[lage.index > bytt[-1]][0].date()) if len(bytt) else None
            namn = dict(Norden="De nordiska börserna", Europa="Börserna i övriga Europa")[o]
            text = f"{namn} ligger {proc(abs(over), 1)} {'över' if over > 0 else 'under'} sitt snitt för 200 dagar. "
            if sedan:
                text += f"Så har det varit sedan {_dag(sedan)}. " if l != 1 else ""
            text += ("Full insats gäller.", "De ligger ändå över snittet för 50 dagar, och uppgångar börjar ofta så. Halv insats är det lugnare valet.", "Då är de stora fallen vanligare. Halv insats är det lugnare valet, men sluta inte köpa.")[2 - l]
            w = np.unique(np.linspace(len(v) - min(252, len(lage)), len(v) - 1, 53).astype(int))
            self._borsen[o] = dict(omrade=o, lage=("svag", "pa_vag_upp", "stark")[l], rubrik=("Svag", "På väg upp", "Stark")[l], text=text, over_pct=over, sedan=sedan, insats=1.0 if l == 2 else .5,
                                   kurva=[round(float(x / v.iloc[w[0]] * 100), 1) for x in v.iloc[w]], snitt200=[round(float(x / v.iloc[w[0]] * 100), 1) for x in s200.iloc[w]], dagar=[str(x.date()) for x in v.index[w]])
        return self._borsen[o]

    def laget(self):
        """Hur börserna mår just nu: skicket, och hur breda uppgångarna är."""
        ut = []
        for o in ("Norden", "Europa"):
            M = [m for b, m in self.mat.items() if omrade(b) == o]
            if not M:
                continue
            sma = np.concatenate([m["sma"].iloc[-1].where(m["oms"].iloc[-1] > 1e5).dropna().to_numpy() for m in M])
            v = borsindex([m["A"] for m in M])[0]
            ut.append(dict(self.borsen(o), over200=float((sma > 0).mean()), man1=float(v.iloc[-1] / v.iloc[-22] - 1), ar1=float(v.iloc[-1] / v.iloc[-min(253, len(v))] - 1)))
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
    global SENASTE
    SENASTE = g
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


# ----------------------------------------------------------------------------- 8 egna innehav
ANDELSER = {"ST": "Stockholm", "HE": "Helsingfors", "CO": "Köpenhamn", "OL": "Oslo", "DE": "Frankfurt", "PA": "Paris", "AS": "Amsterdam", "BR": "Bryssel", "MI": "Milano"}


def _aktiedata(g, s):
    """Kurser för en aktie: ur den senaste granskningen, annars hämtade för sig. None om inget finns."""
    bors = g.u.bors[s] if s in g.u.index else ANDELSER.get(s.rsplit(".", 1)[-1], "Stockholm")
    m = g.mat.get(bors)
    ra = g.k.kurser([s]).get(s)
    if m is not None and s in m["C"]:
        C = m["C"][s].dropna()
        d = pd.DataFrame(dict(C=C, A=m["A"][s], H=C * m["hog"][s], L=C * m["lag"][s])).dropna(subset=["C", "A"])
    elif ra is not None:
        m, d = None, pd.DataFrame(dict(C=ra.C, A=ra.A, H=ra["H"] if "H" in ra else ra.C, L=ra["L"] if "L" in ra else ra.C))
        d = d[:-1] if d.index[-1].date() == g.nu.date() and g.nu.hour < 18 else d
        d = d.assign(H=d.H.fillna(d.C), L=d.L.fillna(d.C))
    else:
        return None
    return (d, m, bors, ra.attrs.get("splitar", []) if ra is not None else []) if len(d) else None


def _splitt(splitar, d, dag, pris):
    """Splittar sedan köpet. Har användaren redan räknat om sin köpkurs (den stämmer med dagens kurshistorik) görs inget."""
    q = splitkvot(splitar, dag)
    c = d.C[d.index <= pd.Timestamp(dag)]
    if q == 1 or not len(c):
        return q
    return q if abs(np.log(pris / q / c.iloc[-1])) < abs(np.log(pris / c.iloc[-1])) else 1.0


def _antal(n):
    return "1 aktie" if n == 1 else f"{tal(n, 0 if float(n).is_integer() else 2)} aktier"


def _innehav(g, h):
    s, l, kd = h["s"], h["lista"], str(h["kop_dag"])[:10]
    x = _aktiedata(g, s)
    if x is None:
        return dict(lage="saknas", typ=None, handelse=None, rubrik="Kurs saknas", text="Kursen gick inte att hämta. Kolla hos Avanza.")
    d, m, bors, splitar = x
    q = _splitt(splitar, d, kd, float(h["kop_kurs"]))
    kop, val, nu, idag = float(h["kop_kurs"]) / q, h.get("valuta") or (g.u.valuta[s] if s in g.u.index else ""), float(d.C.iloc[-1]), d.index[-1]
    halv = h.get("halv_sald")
    sald = float(halv["antal"]) * splitkvot(splitar, halv["dag"]) if halv and q != 1 else float(halv["antal"]) if halv else 0
    antal, imorgon, kr = float(h["antal"]) * q - sald, handelsdag(idag, 1, bors), lambda v: pengar(v, val)
    k0 = max(int(d.index.searchsorted(pd.Timestamp(kd), side="right")) - 1, 0)
    r = d.A / d.A.iloc[k0] * d.C.iloc[k0] / kop - 1                              # utdelning inräknad, från den egna köpkursen
    efter = d.index[d.index > pd.Timestamp(kd)]
    rnu = float(r.iloc[-1]) if len(efter) else nu / kop - 1
    # nödbroms
    broms = None if l == "kort" else jamnt(nu * (1 - BROMS) / (1 + rnu))
    bromsad = None
    if l != "kort" and rnu < -BROMS / 2:                                         # har kursen hämtat sig till halva fallet gäller planen igen
        for t in efter:
            bromsad = None if r[t] >= -BROMS / 2 else bromsad or (t if r[t] <= 1e-9 - BROMS else None)
    # säljdag och förlängning
    prova, n, tid, forl = handelsdag(kd, DAGAR[l], bors), 0, None, None
    p = g.akt.get((l, s))
    if p and p.get("fornyad", "") > kd:                                          # ny signal för en aktie man redan äger: klockan börjar om, som på listan
        prova = max(prova, handelsdag(p["fornyad"], DAGAR[l], bors))
    slutdagar = [prova]
    while imorgon >= prova:
        t = d.index[d.index < pd.Timestamp(prova)]
        krav = _krav(g, m, d, s, t[-1]) if len(t) else None
        if n < MAX_FORLANG[l] and (krav is None or all(k["ok"] for k in krav)):
            forl, n, prova = prova, n + 1, handelsdag(prova, FORLANG[l], bors)
            slutdagar.append(prova)
        else:
            tid = prova
            break
    # säljmål: räknas från den egna köpkursen och flyttas varje gång det nås, så länge aktien behålls
    niva = tk = nadd = golv = golvad = None
    vald = h.get("vid_mal") or {}
    vald = vald if isinstance(vald, dict) else dict(val=vald, dag=None)
    if l in MAL_LISTOR:
        lr = np.log(d.A).diff().iloc[max(0, k0 - 251):k0 + 1]
        niva = malniva(g.B["listor"][l]["mal"], l, float(lr.tail(60).std()), float(lr.std())) if len(lr) >= 45 else None
        last = h.get("tp_procent")                                               # procenten som visades när köpet lades in gäller, om den hör till dagens regel
        niva = float(last) if last and (niva is None or abs(last - niva) <= .05) else niva
    if niva:
        tk = jamnt(kop * (1 + niva), np.ceil)
        for t in efter:
            if golvad is not None and d.C[t] >= nadd["kurs"]:                    # behölls aktien ändå och är tillbaka över målet gäller planen igen
                golvad = None
            if d.H[t] >= tk and golvad is None and not (golv and d.C[t] < golv and vald.get("val") != "plan"):
                dag_ = str(t.date())
                golv = max(golv or 0, jamnt(kop * golvniva(tk / kop)))
                nytt = jamnt(nytt_mal(float(d.C[t]), niva, dagar_till(dag_, next((x for x in slutdagar if x > dag_), prova), bors), l, tk), np.ceil)
                nadd, tk = dict(t=t, kurs=tk, nytt=nytt, golv=golv), nytt
            if golv and golvad is None and d.C[t] < golv and vald.get("val") != "plan":
                golvad = t
    if vald.get("val") == "plan":
        golv = None
    ny = nadd is not None and nadd["t"] >= d.index[-min(MAL_VISAS, len(d))] and not (vald.get("val") and (vald.get("dag") or "9999") >= str(nadd["t"].date()))      # valet är redan gjort för det här målet
    if nadd:
        t = nadd["t"]
        nadd["val"] = mal_text(g.B, l, float(m["r12"].at[t, s]) if m is not None and t in m["r12"].index else np.nan, nadd["nytt"], nadd["golv"], kop, val)
    krav = _krav(g, m, d, s, idag)
    ok, kvar = sum(k["ok"] for k in krav or []), int(np.busday_count(imorgon, prova))
    alla = f"Sälj {'dina' if antal != 1 else 'din'} {_antal(antal)}"
    lage, typ, handelse = "behall", None, None
    if bromsad is not None:
        lage, typ, handelse, rubrik = "salj", "broms", f"broms:{bromsad.date()}", "Sälj allt"
        text = f"{alla} {_dag(imorgon)}. Kursen har fallit {proc(-rnu)} under din köpkurs, och nödbromsen går vid {proc(BROMS)}."
    elif tid:
        lage, typ, handelse, rubrik = "salj", "tid", f"tid:{tid}", "Sälj allt"
        text = f"{alla} {_dag(imorgon)}. " + ("Längsta tiden är ute." if n >= MAX_FORLANG[l] else f"Säljdagen {'är' if tid >= imorgon else 'var'} {_dag(tid)} och aktien var inte längre stark.")
    elif golvad is not None:
        lage, typ, handelse, rubrik = "salj", "golv", f"golv:{golvad.date()}", "Sälj allt"
        text = f"{alla} {_dag(imorgon)}. Kursen nådde målet {kr(nadd['kurs'])} men stängde sedan under golvet {kr(golv)} den {_dag(golvad)}." + (f" Säljer du nu slutar affären ungefär {proc(nu / kop - 1)} upp." if nu / kop - 1 > .01 else "")
    elif ny:
        lage, typ, handelse, rubrik = "mal", "mal", f"mal:{nadd['t'].date()}", "Målet är nått"
        text = f"Kursen nådde ditt mål {kr(nadd['kurs'])} den {_dag(nadd['t'])}. {nadd['val']['text']} Välj om du vill skydda vinsten, behålla hela vägen eller ta vinsten."
    elif kvar <= 10 and krav and ok < len(krav):
        lage, typ, handelse, rubrik = "snart", "tid", f"snart:{prova}", "Säljdagen närmar sig"
        text = f"Säljdag {_dag(prova)}. Som det ser ut nu ska aktien säljas då, för den klarar bara {ok} av {len(krav)} krav."
    else:
        rubrik = "Behåll"
        text = f"Nästa beslut {_dag(prova)} {prova[:4]}."
        if forl:
            typ, handelse, text = "forlangd", f"forlangd:{forl}", f"Aktien var fortfarande stark på säljdagen {_dag(forl)}, så du behåller den till {_dag(prova)} {prova[:4]}."
        if nadd:
            text += f" Målet {kr(nadd['kurs'])} nåddes {_dag(nadd['t'])}. " + (f"Stänger kursen under golvet {kr(golv)} säger vi till att du ska sälja. " if golv else "") + f"Nästa mål är {kr(tk)}."
        elif tk:
            text += f" Målet är {kr(tk)}. Når kursen dit får du en signal."
        if broms and not golv:
            text += f" Stänger den under {kr(broms)} säljer du allt."
    fx = getattr(g, "fx", {}).get(val)
    return dict(lage=lage, typ=typ, handelse=handelse, rubrik=rubrik, text=text, kurs=nu, kurs_dag=str(idag.date()), dag=float(d.A.iloc[-1] / d.A.iloc[-2] - 1) if len(d) > 1 else None,
                kop_kurs=kop, antal=antal, utveckling=nu / kop - 1, avk=rnu, varde=nu * antal, varde_sek=nu * antal * fx if fx else None, trigger_kurs=tk, trigger_procent=tk / kop - 1 if tk else None, trigger_kvar_pct=tk / nu - 1 if tk else None,
                mal=dict(kurs=tk, procent=niva, nadd=dict(dag=str(nadd["t"].date()), kurs=nadd["kurs"], nytt_mal=nadd["nytt"], golv=nadd["golv"], valt=vald.get("val"), **nadd["val"]) if nadd else None) if tk else None, golv_kurs=golv, broms_kurs=broms, prova_dag=prova, dagar_kvar=max(kvar, 0), salj_dag=imorgon if lage[:4] == "salj" else None,
                forlangd=n, krav=krav, klarar=ok if krav else None, split=q if q != 1 else None, pa_listan=(l, s) in g.akt)


def _krav(g, m, d, s, t):
    """De tre kraven för att behålla en aktie en dag. Utanför börslistorna går jämförelsen med andra aktier inte att göra, då gäller de två övriga."""
    if m is not None and t in m["r12"].index and np.isfinite(m["r12"].at[t, s]) and np.isfinite(m["sma"].at[t, s]):
        return stark(m, s, t)
    a = d.A[:t]
    if len(a) < 200:
        return None
    return stark(dict(r12=pd.DataFrame({s: [1.0]}, [t]), hi=pd.DataFrame({s: [a.iloc[-1] / a.tail(252).max()]}, [t]), sma=pd.DataFrame({s: [a.iloc[-1] / a.tail(200).mean() - 1]}, [t])), s, t)[1:]


def _order(g, o):
    s, l, ld = o["s"], o["lista"], str(o["lagd_dag"])[:10]
    x = _aktiedata(g, s)
    if x is None:
        return dict(lage="saknas", handelse=None, rubrik="Kurs saknas", text="Kursen gick inte att hämta. Kolla hos Avanza.")
    d, m, bors, splitar = x
    q = _splitt(splitar, d, ld, float(o["order_kurs"]))
    pris, nu, idag = float(o["order_kurs"]) / q, float(d.C.iloc[-1]), d.index[-1]
    val = o.get("valuta") or (g.u.valuta[s] if s in g.u.index else "")
    kr, imorgon, p = lambda v: pengar(v, val), handelsdag(idag, 1, bors), g.akt.get((l, s))
    i = g.ingang(p) if p and m is not None else None
    sista, hogst = (i["kop_senast"], i["hogst"]) if i else (handelsdag(ld, INGANG[l]["fonster"], bors), None)
    inne = [t for t in d.index[d.index > pd.Timestamp(ld)] if d.L[t] <= pris * 1.0001]
    if inne:
        lage, rubrik, dag = "gick_in", "Ordern har troligen gått in", str(inne[0].date())
        text = f"Kursen var nere på {kr(float(d.L[inne[0]]))} den {_dag(dag)}, och din order låg på {kr(pris)}. Kolla hos Avanza och flytta köpet till dina aktier."
    elif imorgon > sista:
        lage, rubrik, dag, text = "for_sent", "Ta bort ordern", sista, f"Sista köpdagen var {_dag(sista)}. Ta bort ordern och vänta på nästa signal."
    elif imorgon == sista and l != "kort" and hogst:
        lage, rubrik, dag = "sista_dagen", "Sista köpdagen", sista
        text = f"{_dag(sista).capitalize()} är sista köpdagen. Köp då till dagens kurs om den är högst {kr(hogst)}. Annars tar du bort ordern."
    else:
        lage, rubrik, dag = "giltig", "Ordern ligger kvar", None
        text = f"Ordern på {kr(pris)} gäller till {_dag(sista)}. Kursen är {kr(nu)}, {proc(nu / pris - 1, 1)} över ordern."
    return dict(lage=lage, handelse=f"{lage}:{dag}" if dag else None, rubrik=rubrik, text=text, order_kurs=pris, antal=float(o["antal"]) * q, kurs=nu, kurs_dag=str(idag.date()), avstand_pct=pris / nu - 1,
                kop_senast=sista, hogst=hogst, split=q if q != 1 else None, pa_listan=bool(p))


def _alla_besked(f, rader, g):
    g = g or SENASTE
    if g is None:
        raise RuntimeError("kör uppdatera(st) först, beskeden bygger på de kurserna")
    ut = []
    for x in rader:
        try:
            ut.append(rena(dict(s=x["s"], lista=x["lista"], **f(g, x))))
        except (KeyError, ValueError, TypeError, IndexError, ZeroDivisionError) as e:
            ut.append(dict(s=x.get("s"), lista=x.get("lista"), lage="saknas", typ=None, handelse=None, rubrik="Gick inte att räkna", text="Kolla att köpdag, köpkurs och antal är rätt ifyllda.", fel=type(e).__name__))
    return ut


def innehav_besked(innehav, g=None):
    """Råd för egna innehav, räknade från den egna köpkursen och köpdagen. Ändrar inget i tillståndet. Anropas efter uppdatera(st).
    innehav: [{s, lista, valuta, antal, kop_dag, kop_kurs, tp_procent, vid_mal: None | {val: golv | plan, dag}, halv_sald: None | {dag, kurs, antal}}],
    antal = det ursprungliga antalet, vid_mal = vad användaren valde när målet nåddes och vilken dag. Utan val bevakas golvet.
    lage: salj | mal | snart | behall | saknas. mal = målet är nått, användaren väljer själv. handelse: nyckel som är oförändrad så länge samma råd gäller, skicka en notis första gången den syns."""
    return _alla_besked(_innehav, innehav, g)


def order_besked(order, g=None):
    """Läget för egna köporder: giltig | gick_in | sista_dagen | for_sent | saknas. order: [{s, lista, valuta, antal, order_kurs, lagd_dag}]"""
    return _alla_besked(_order, order, g)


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

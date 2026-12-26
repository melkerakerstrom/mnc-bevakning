"""Ett ärligt facit: Motvikt, rekommendationerna och indexfonder från samma startdag, i kronor och efter avgifter.

Skrivs till facit.json (krypterad) efter dagens körning. Allt räknas här; appen ritar bara.
- Motvikt: varje nivås bokförda värde (dollar) gånger dollarkursen. Motorns egen kostnad (5 punkter per sida) läggs
  tillbaka och mäklarens avgifter dras i stället (docs/avgifter.json). S&P 500-delen räknas som en fond utan courtage.
- Rekommendationerna: alla råd som listorna har köpt, lika mycket i varje (10 000 kr per råd), i kronor. Avgift vid
  köp och sälj. Avkastningen kedjas dag för dag (tidsviktad), så att nya och gamla råd väger lika.
- Hälften var: 50 % Motvikt nivå 3, 25 % Raketer och 25 % Mellannivå (config/ihop.json från provet av blandningen),
  viktas om första handelsdagen i januari. Pengar som väntar på nästa råd ligger som kontanter utan ränta.
- Indexfonder: en global indexfond (MSCI World via iShares URTH, med utdelningar) och en S&P 500-fond (SPY med
  utdelningar), båda i kronor. Fondernas avgifter ingår redan i kurserna.
Startdagen står i config/app.json (facit_start). Värdet är 100 vid stängningen dagen före.
"""
import datetime as dt
import json
import os

import pandas as pd

from . import avgifter as A, krypto, yahoo as Y

ROT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
APPCFG = json.load(open(os.path.join(ROT, "config", "app.json"), encoding="utf-8"))
START = APPCFG.get("facit_start", "2026-12-28")
FIL = "facit.json"
BILDER = "facit_bilder.json"          # dagens läge för varje köpt råd, sparas mellan körningarna
POST_KR = 10000.0
try:
    IHOP = json.load(open(os.path.join(ROT, "config", "ihop.json"), encoding="utf-8"))
except Exception:  # noqa: BLE001
    IHOP = None
IHOP_LISTOR = {"raketer": "kort", "mellanniva": "medel"}       # provets namn -> listornas id i rek.json
INDEX = {"global": dict(namn="Global indexfond", sym="URTH", fx="SEK=X", text="MSCI World med utdelningar i kronor"),
         "sp500": dict(namn="S&P 500-fond", sym="SPY", fx="SEK=X", text="S&P 500 med utdelningar i kronor")}


def logg(*a):
    print(dt.datetime.now().strftime("%H:%M:%S"), "[facit]", *a, flush=True)


def _las(fil, key):
    if not os.path.exists(fil):
        return None
    with open(fil, encoding="utf-8") as f:
        d = json.load(f)
    return krypto.dekryptera(d, key) if key is not None and isinstance(d, dict) and "ct" in d else d


def _skriv(fil, obj, key):
    tmp = fil + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(krypto.kryptera(obj, key) if key is not None else obj, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, fil)


def _kurs(sym, rng="2y"):
    df, _ = Y.historik(sym, rng)
    if df is None or df.empty:
        return None
    s = df["Close"].astype(float)
    s.index = pd.to_datetime(s.index).normalize()
    return s[~s.index.duplicated(keep="last")]


def _bas(s, start=START):
    """Sista värdet före startdagen (stängningen dagen före)."""
    f = s[s.index < pd.Timestamp(start)]
    return (f.index[-1], float(f.iloc[-1])) if len(f) else (None, None)


# ----------------------------------------------------------------------------- Motvikt
def motvikt(st, usdsek, start=START):
    """{niva: {maklare | 'utan': pd.Series index 100 vid basdagen}} i kronor."""
    ut = {}
    for key, n in (st.get("nivaer") or {}).items():
        nav = pd.Series({pd.Timestamp(r["datum"]): float(r["nav"]) for r in n.get("nav", [])}).sort_index()
        if nav.empty or nav.index[-1] < pd.Timestamp(start) - pd.Timedelta(days=10):
            continue
        fx = usdsek.reindex(nav.index.union(usdsek.index)).ffill().reindex(nav.index)
        tx = n.get("transaktioner", [])
        serier = {}
        for mk in ["utan"] + A.maklare():
            just = pd.Series(0.0, index=nav.index)
            for t in tx:
                d = pd.Timestamp(t["datum"])
                if d > nav.index[-1]:
                    continue
                delta = float(t.get("kostnad") or 0)                  # motorns egen kostnad läggs tillbaka
                if mk != "utan" and t.get("del") == "aktie":
                    f = float(fx.asof(d)) if len(fx.dropna()) else 10.5
                    a = A.avgift(mk, t["ticker"], float(t["belopp"]) * f, {"USD": f}, pris=float(t.get("kurs") or 0),
                                 salj=t.get("handling") == "sälj")
                    delta -= a["totalt"] / f
                just[just.index >= d] += delta
            v = (nav + just) * fx
            bd, bv = _bas(v.dropna(), start)
            if bv:
                serier[mk] = (v[v.index >= bd] / bv * 100).dropna()
        if serier:
            ut[key] = serier
    return ut


# ----------------------------------------------------------------------------- rekommendationerna
def rek_bild(rst, rek):
    """Dagens läge för varje köpt råd: {nyckel: [v, valuta, status, kop_dag, ut_dag, s]} och dagens växelkurser."""
    bild = {}
    for p in (rst or {}).get("poster", []):
        if not p.get("kop_dag") or p.get("v") is None:
            continue
        k = f"{p['lista']}|{p['s']}|{p.get('listad')}"
        bild[k] = [float(p["v"]), A.valuta_for(A.marknad(p["s"])), p.get("status"), p["kop_dag"], p.get("ut_dag"), p["s"]]
    dag = (rek or {}).get("kurser_till") or max([p.get("uppd") or "" for p in (rst or {}).get("poster", [])] or [""]) or None
    return dag, dict(poster=bild, fx=dict((rek or {}).get("valutor") or {}, SEK=1.0))


def rek_serie(bilder, mk, bas, start=START, lista=None):
    """Tidsviktad avkastning för lika mycket i varje köpt råd, i kronor, efter mäklarens avgifter (mk='utan': inga).
    100 vid basdagen (stängningen före startdagen)."""
    ut, varde, forra = {bas: 100.0}, 100.0, dict(poster={}, fx={})
    for d in sorted(x for x in bilder if x and x > bas):
        B, r = bilder[d], []
        for k, (v, val, status, kop, ut_dag, s) in B["poster"].items():
            if kop < start or (lista and not k.startswith(lista + "|")):
                continue
            gam = forra["poster"].get(k)
            if gam is not None and gam[2] == "avslutad":             # redan såld
                continue
            fee = (lambda salj: A.avgift(mk, s, POST_KR, B["fx"], salj=salj)["andel"]) if mk != "utan" else (lambda salj: 0.0)
            fx1 = B["fx"].get(val) or 1.0
            if gam is None:                                          # köpt sedan förra dagen
                x = v * (1 - fee(False))
            else:
                x = v / gam[0] * fx1 / (forra["fx"].get(val) or fx1)
            if status == "avslutad":
                x *= 1 - fee(True)
            r.append(x - 1)
        if r:
            varde *= 1 + sum(r) / len(r)
        ut[d] = varde
        forra = B
    return pd.Series({pd.Timestamp(d): v for d, v in ut.items()}).sort_index()


def ihop(mv3, listor, ix, vikter):
    """Hälften var: andelar som växer med sin del och viktas om första handelsdagen i varje januari.
    En del utan värde (inga köpta råd än) står still, som kontanter."""
    def steg(s):
        if s is None or not len(s):
            return pd.Series(0.0, index=ix)
        x = s.reindex(ix.union(s.index)).ffill().reindex(ix)
        return (x / x.shift(1) - 1).fillna(0.0)
    r = {"motvikt": steg(mv3), **{k: steg(listor.get(k)) for k in vikter if k != "motvikt"}}
    andel = {k: float(w) * 100 for k, w in vikter.items()}
    ut, forra = [], None
    for i, d in enumerate(ix):
        if i:
            for k in andel:
                andel[k] *= 1 + float(r[k].iloc[i])
            if d.year != forra.year:                                 # första handelsdagen i januari
                tot = sum(andel.values())
                andel = {k: float(w) * tot for k, w in vikter.items()}
        ut.append(sum(andel.values()))
        forra = d
    return pd.Series(ut, index=ix)


def kraft(rek):
    """Hur länge innan ett försprång går att skilja från tur? Ur provens årsavkastning mot jämförelsen:
    snitt och spridning per år, och år som behövs för t = 2: (2 · spridning / snitt)²."""
    import statistics as stat

    def mat(e, mot):
        if len(e) < 8:
            return None
        m, sd = stat.mean(e), stat.stdev(e)
        return dict(snitt=round(m, 4), sd=round(sd, 4), ar=len(e), ar_t2=round((2 * sd / m) ** 2, 1) if m > 0 else None, mot=mot)
    ut = dict(motvikt={}, rek={})
    try:
        R = json.load(open(os.path.join(ROT, "config", "risknivaer.json"), encoding="utf-8"))["ar"]
        for i in range(1, 6):
            if f"A{i}" in R:
                ut["motvikt"][str(i)] = mat([a - b for a, b in zip(R[f"A{i}"], R["SPY"])], "S&P 500, 2000–2026")
    except Exception:  # noqa: BLE001
        pass
    for L in (rek or {}).get("listor", []):
        e = [(x["lista"] - x["snitt"]) / 100 for x in (L.get("bevis") or {}).get("ar", []) if x.get("lista") is not None and x.get("snitt") is not None]
        if mat(e, "börsens snitt"):
            ut["rek"][L["id"]] = dict(mat(e, "börsens snitt"), namn=L.get("namn"))
    return ut


def alder_timmar(ut_dir, key):
    """Timmar sedan facit räknades senast (stort tal om det aldrig räknats)."""
    try:
        d = _las(os.path.join(ut_dir, FIL), key) or {}
        return (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(d["uppdaterad"])).total_seconds() / 3600
    except Exception:  # noqa: BLE001
        return 1e9


# ----------------------------------------------------------------------------- allt ihop
def uppdatera(ut_dir, key, st=None, rst=None, rek=None, idag=None):
    """Läser gårdagens facit, lägger till dagens läge och skriver facit.json. Får aldrig fälla körningen."""
    try:
        return _uppdatera(ut_dir, key, st, rst, rek)
    except Exception as e:  # noqa: BLE001
        logg("FEL:", repr(e)[:300])
        return None


def _uppdatera(ut_dir, key, st, rst, rek):
    start = START
    fil = os.path.join(ut_dir, FIL)
    gam = _las(fil, key) or {}
    if st is None:
        st = _las(os.environ.get("MNC_TILLSTAND", os.path.join(ut_dir, "tillstand.json")), key) or {}
    if rst is None:
        rst = _las(os.path.join(ut_dir, "rek_tillstand.json"), key)
    if rek is None:
        rek = _las(os.path.join(ut_dir, "rek.json"), key)
    bilder = dict((_las(os.path.join(ut_dir, BILDER), key) or {}).get("bilder") or gam.get("rek_bilder") or {})
    dag, bild = rek_bild(rst, rek)
    if dag and bild["poster"]:
        bild["_dag"] = dag
        bilder[dag] = bild
    kurser = {k: _kurs(v["sym"]) for k, v in INDEX.items()}
    fx = {s: _kurs(s) for s in ("SEK=X",)}
    if fx["SEK=X"] is None:
        raise RuntimeError("dollarkursen saknas")
    serier = {}
    for k, v in INDEX.items():
        p, f = kurser[k], fx[v["fx"]]
        if p is None or f is None:
            continue
        s = (p * f.reindex(p.index.union(f.index)).ffill().reindex(p.index)).dropna()
        bd, bv = _bas(s, start)
        if bv:
            serier[k] = s[s.index >= bd] / bv * 100
    mv = motvikt(st, fx["SEK=X"], start)
    bas = str(min([x.index[0] for x in serier.values()] or [pd.Timestamp(start) - pd.Timedelta(days=1)]).date())
    rk = {mk: rek_serie(bilder, mk, bas, start) for mk in ["utan"] + A.maklare()} if bilder else {}
    rk = {mk: s for mk, s in rk.items() if len(s)}
    rkl = {lid: {mk: rek_serie(bilder, mk, bas, start, lista=lid) for mk in ["utan"] + A.maklare()} for lid in IHOP_LISTOR.values()} if bilder else {}
    alla = sorted(set().union(*[s.index for s in serier.values()], *[s.index for n in mv.values() for s in n.values()],
                              *[s.index for s in rk.values()]))
    alla = [d for d in alla if d >= min([s.index[0] for s in serier.values()] or [pd.Timestamp(start)])]
    ix = pd.DatetimeIndex(alla)

    def lista(s):
        if s is None or not len(s):
            return None
        x = s.reindex(ix.union(s.index)).ffill().reindex(ix)
        x[ix < s.index[0]] = float("nan")
        return [None if pd.isna(v) else round(float(v), 3) for v in x]

    hv = {}
    if IHOP and "3" in mv:
        for mk, s3 in mv["3"].items():
            listor = {namn: (rkl.get(lid) or {}).get(mk) for namn, lid in IHOP_LISTOR.items()}
            hv[mk] = ihop(s3, listor, ix[ix >= s3.index[0]], IHOP["vikter"])
    data = dict(v=1, start=start, uppdaterad=dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                dagar=[str(d.date()) for d in ix], post_kr=POST_KR,
                index={k: dict(namn=v["namn"], text=v["text"], serie=lista(serier.get(k))) for k, v in INDEX.items()},
                motvikt={n: {mk: lista(s) for mk, s in d.items()} for n, d in mv.items()},
                rek={mk: lista(s) for mk, s in rk.items()},
                ihop={mk: lista(s) for mk, s in hv.items()},
                ihop_info={k: IHOP.get(k) for k in ("vikter", "viktas_om", "dom", "slar_index_av_100", "kon_halva_fordelen")} if IHOP else None,
                rek_antal={d: sum(1 for x in b["poster"].values() if x[3] >= start) for d, b in sorted(bilder.items())},
                motvikt_start={n: (st["nivaer"][n].get("start")) for n in mv},
                kraft=kraft(rek))
    _skriv(fil, data, key)
    _skriv(os.path.join(ut_dir, BILDER), dict(v=1, bilder=bilder), key)
    logg(f"facit: {len(ix)} dagar, Motvikt {len(mv)} nivåer, rekommendationer {len(bilder)} dagar")
    return data

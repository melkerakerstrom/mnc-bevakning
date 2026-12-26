"""Bygger docs/mal/ferrari.json: Ferrarimålets bilpris i kronor och dollarkursen månad för månad.

Annonserna står i config/ferrari.json (avlästa för hand, med länk och datum). Det här skriptet
hämtar växelkurser från Yahoo (bara siffror), räknar om annonserna till kronor, tar medianen och
lägger till USD/SEK vid varje månadsslut sedan juli 2001, så att appen kan räkna strategierna i kronor.

    python verktyg/bygg_ferrari.py
"""
import datetime as dt
import json
import math
import os
import statistics
import urllib.request

ROT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = {"User-Agent": "Mozilla/5.0 (compatible; mnc-bevakning)"}


def yahoo(ticker, start="2001-01-01"):
    p1 = int(dt.datetime.fromisoformat(start).replace(tzinfo=dt.UTC).timestamp())
    p2 = int(dt.datetime.now(dt.UTC).timestamp())
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{ticker}?period1={p1}&period2={p2}&interval=1d"
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        res = json.load(r)["chart"]["result"][0]
    ut = []
    for t, c in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]):
        if c is not None and c > 0:
            ut.append((dt.datetime.fromtimestamp(t, dt.UTC).date(), float(c)))
    return ut


def manadsslut(dagar):
    """Sista kursen i varje månad; månader utan kurs fylls med rak linje (i log) mellan grannarna."""
    m = {}
    for d, c in dagar:
        m[d.strftime("%Y-%m")] = c
    forsta, sista = min(m), max(m)
    alla, y, mo = [], int(forsta[:4]), int(forsta[5:])
    while f"{y:04d}-{mo:02d}" <= sista:
        alla.append(f"{y:04d}-{mo:02d}")
        mo += 1
        if mo == 13:
            y, mo = y + 1, 1
    kurs, fyllda = [], []
    for i, k in enumerate(alla):
        if k in m:
            kurs.append(m[k])
            continue
        a = max(j for j in range(i) if alla[j] in m)
        b = min(j for j in range(i + 1, len(alla)) if alla[j] in m)
        w = (i - a) / (b - a)
        kurs.append(math.exp((1 - w) * math.log(m[alla[a]]) + w * math.log(m[alla[b]])))
        fyllda.append(k)
    return alla, kurs, fyllda


def main():
    cfg = json.load(open(os.path.join(ROT, "config", "ferrari.json"), encoding="utf-8"))
    usd = yahoo("USDSEK=X")
    alla, kurs, fyllda = manadsslut(usd)
    senast = {}
    for v in sorted({a["valuta"] for a in cfg["annonser"]} - {"SEK"}):
        d, c = yahoo(f"{v}SEK=X", "2026-11-01")[-1]
        senast[v] = dict(kurs=round(c, 4), datum=d.isoformat())
    annonser = []
    for a in cfg["annonser"]:
        sek = a["pris"] if a["valuta"] == "SEK" else a["pris"] * senast[a["valuta"]]["kurs"]
        annonser.append(dict(a, pris_sek=round(sek)))
    median = statistics.median(a["pris_sek"] for a in annonser)
    ut = dict(
        modell=cfg["modell"], hamtad=cfg["hamtad"], om=cfg["om"],
        pris_median=round(median), pris_forval=int(round(median, -4)),
        pris_min=min(a["pris_sek"] for a in annonser), pris_max=max(a["pris_sek"] for a in annonser),
        valuta=senast, annonser=annonser, kontroll=cfg["kontroll"], isk=cfg["isk"],
        usdsek=dict(datum=alla, kurs=[round(x, 4) for x in kurs], fyllda=fyllda,
                    kalla="Yahoo Finance USDSEK=X, sista kursen varje månad"),
        byggd=dt.datetime.now(dt.UTC).strftime("%Y-%m-%d %H:%M UTC"),
    )
    os.makedirs(os.path.join(ROT, "docs", "mal"), exist_ok=True)
    with open(os.path.join(ROT, "docs", "mal", "ferrari.json"), "w", encoding="utf-8") as f:
        json.dump(ut, f, ensure_ascii=False, separators=(",", ":"))
    print(f"median {median:,.0f} kr, förval {ut['pris_forval']:,} kr, {len(annonser)} annonser, "
          f"USD/SEK {alla[0]}–{alla[-1]} ({len(fyllda)} fyllda månader: {', '.join(fyllda)}), valuta {senast}")


if __name__ == "__main__":
    main()

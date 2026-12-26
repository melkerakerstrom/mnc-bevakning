"""Bygger arkivet "Testade strategier" i appen (docs/testat/).

Varje testad strategi är en fristående rapportsida (byggd i sin egen tråd) som kopieras in oförändrad, med en tunn
märkning överst (testad, höll inte, ger inga köpsignaler, kursdatum). Sidans datafiler krypteras med familjekoden
(samma format som appens senaste.json; sidans las.js låser upp med nyckeln appen sparat), eftersom repot är publikt.
docs/testat/testat.json listar rapporterna med nyckeltal som läses ur rapportens egna data.

Kör: MNC_FAMILJEKOD=... python verktyg/bygg_testat.py
"""
import json
import os
import re
import shutil
import sys

ROT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
UT = os.path.join(ROT, "docs", "testat")
MANADER = ["januari", "februari", "mars", "april", "maj", "juni", "juli", "augusti", "september", "oktober", "november",
           "december"]


def sv(x, d=2, tecken=True):
    s = f"{x:+.{d}f}" if tecken else f"{x:.{d}f}"
    return s.replace(".", ",").replace("-", "\u2212") + " %"


def datum(s):
    a, m, d = (int(x) for x in s.split("-"))
    return f"{d} {MANADER[m - 1]} {a}"


def tvillingar():
    kalla = "/mnt/project-files/parhandel/tvillingar/app"  # byggd av parhandel/tvillingar/kod/p15_app.py
    d = json.load(open(os.path.join(kalla, "data.json"), encoding="utf-8"))
    ut, test, meta = d["ut"], d["test"], d["meta"]
    return dict(
        id="tvillingar", kalla=kalla, namn="Tvillingaktier i Stockholm", typ="Parhandel",
        testad="2026-12-26", utfall="Höll inte", kurser_till=meta["data_till"],
        sammanfattning="Köp den av två liknande aktier som halkat efter och blanka den som dragit ifrån. "
                       "Regeln tjänade pengar 2001–2014 men inte i det låsta testet 2015–2026; alla sju "
                       "förregistrerade krav föll. Används inte.",
        nyckeltal=[
            dict(etikett="2001–2014", varde=sv(ut["netto"]), under=f"per affär efter kostnad, {ut['n']} affärer"),
            dict(etikett="2015–2026 (låst test)", varde=sv(test["netto"]), under=f"per affär efter kostnad, {test['n']} affärer"),
        ],
        url="testat/tvillingar/")


RAPPORTER = [tvillingar]


def marka(html, r):
    """Tunn märkning överst i rapporten (sidan har själv en länk tillbaka till appen)."""
    rad = (f"Testad strategi som inte höll · ger inga köpsignaler · kurser till och med {datum(r['kurser_till'])}")
    stil = ("position:sticky;top:0;z-index:50;background:#0F1B2D;color:#FFFFFF;font:600 13px/1.4 Inter,system-ui,"
            "-apple-system,sans-serif;padding:8px 14px;text-align:center;letter-spacing:.01em")
    bar = f'<div id="mnc-arkiv" role="note" style="{stil}">{rad}</div>\n'
    html, n = re.subn(r"(<body[^>]*>)", lambda m: m.group(1) + "\n" + bar, html, count=1)
    assert n == 1, "hittade ingen <body>"
    # sidans länk tillbaka ska landa på Testade strategier i appen
    html = html.replace("index.html#mer", "index.html#testat")
    return html


def kryptera_data(mapp, key):
    sys.path.insert(0, ROT)
    from motor import krypto
    for f in sorted(os.listdir(mapp)):
        if f.endswith(".json") and not f.endswith(".enc.json"):
            med = json.load(open(os.path.join(mapp, f), encoding="utf-8"))
            json.dump(krypto.kryptera(med, key), open(os.path.join(mapp, f[:-5] + ".enc.json"), "w"))
            os.remove(os.path.join(mapp, f))


def main():
    os.makedirs(UT, exist_ok=True)
    sys.path.insert(0, ROT)
    from motor import krypto
    salt = json.load(open(os.path.join(ROT, "config", "app.json"), encoding="utf-8"))["salt"]
    key = krypto.nyckel(os.environ["MNC_FAMILJEKOD"], salt)
    lista = []
    for f in RAPPORTER:
        r = f()
        mal = os.path.join(UT, r["id"])
        if os.path.isdir(mal):
            shutil.rmtree(mal)
        shutil.copytree(r["kalla"], mal)
        sida = os.path.join(mal, "index.html")
        html = marka(open(sida, encoding="utf-8").read(), r)
        open(sida, "w", encoding="utf-8").write(html)
        kryptera_data(mal, key)
        lista.append({k: v for k, v in r.items() if k != "kalla"})
        storlek = sum(os.path.getsize(os.path.join(mal, x)) for x in os.listdir(mal))
        print(f"{r['id']}: {len(os.listdir(mal))} filer, {storlek / 1e6:.1f} MB")
    json.dump(dict(rapporter=lista), open(os.path.join(UT, "testat.json"), "w", encoding="utf-8"), ensure_ascii=False,
              indent=1)
    print("skrev", os.path.join(UT, "testat.json"))


if __name__ == "__main__":
    main()

"""Spelar upp Granskaren dag för dag på sparad rådata och kontrollerar bokföringen mot en fristående uträkning. Ingen backtest: rapporterna är dagens.

  python verktyg/testa_rek.py <mapp med rek_radata.pkl> [från-datum] [steg i handelsdagar] [till-datum]
"""
import datetime as dt
import json
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from motor import rekommendationer as R  # noqa: E402

mapp, fran, steg = sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else "2026-06-01", int(sys.argv[3]) if len(sys.argv) > 3 else 1
HEL = R.Kalla(mapp)
NU = [None]


class Klippt(R.Kalla):
    def __init__(self, cache=None):
        t = pd.Timestamp(NU[0].date())
        self.fil, self.d = None, dict(HEL.d, kurs={s: None if d is None else d[d.index <= t] for s, d in HEL.d["kurs"].items()}, fx=HEL.d["fx"], tim={})

    def tim(self, syms):
        return {}                                                # timkurser finns bara för den senaste månaden


R.Kalla = Klippt
st, ut = {}, None
dagar = [d for d in pd.bdate_range(fran, sys.argv[4] if len(sys.argv) > 4 else "2026-12-23") if str(d.date()) not in ("2026-12-24", "2026-12-25")][::steg]
for d in dagar:
    NU[0] = dt.datetime(d.year, d.month, d.day, 20, 0, tzinfo=R.SE)
    st = json.loads(json.dumps(R.rena(st)))                      # tillståndet ska tåla att sparas och läsas varje dag
    ut = R.uppdatera(st, nu=NU[0])
    a = json.dumps(R.rena(st), sort_keys=True)
    if d == dagar[len(dagar) // 2]:                              # samma dag två gånger får inte ändra något
        R.uppdatera(st, nu=NU[0])
        assert json.dumps(R.rena(st), sort_keys=True) == a, "andra körningen samma dag ändrade tillståndet"
P = pd.DataFrame(st["poster"])
print(P.assign(skal=P.get("ut_skal")).fillna({"skal": ""}).groupby(["lista", "status", "skal"]).size().to_string())
fel = 0
for p in st["poster"]:
    if not p["kop_dag"]:
        continue
    k = HEL.d["kurs"][p["s"]]
    a, dag = k.A[k.index <= pd.Timestamp(p["uppd"])], pd.Timestamp(p["kop_dag"])
    assert pd.Timestamp(p["kop_dag"]) > pd.Timestamp(p["listad"]) and p["signal"] <= p["listad"], p
    v = a.iloc[-1] / a[dag] * k.C[dag] / p["kop_kurs"]            # från köpordern till stängningen, sedan totalavkastningen
    if p["lista"] != "kort":                                     # ordern gick in på en dag då kursen verkligen var där, eller på fönstrets sista dag
        assert k.L[dag] <= p["kop_kurs"] * 1.001 or abs(p["kop_kurs"] / k.C[dag] - 1) < .002, p
    if p["status"] == "avslutad" and "Nödbroms" in p["ut_skal"]:
        fore = k.A[(k.index >= dag) & (k.index < pd.Timestamp(p["ut_dag"]))]
        assert fore.iloc[-1] / a[dag] * k.C[dag] / p["kop_kurs"] <= .801, p
    fel += abs(v - p["v"]) > .002 * steg and print("avviker", p["s"], p["lista"], round(v, 4), round(p["v"], 4)) is None
for p in (p for p in st["poster"] if p.get("trigger")):            # säljtriggern: nåddes den verkligen den dagen, och inte tidigare?
    k = HEL.d["kurs"][p["s"]]
    if "H" in k:
        x = k.H[(k.index > pd.Timestamp(p["kop_dag"])) & (k.index <= pd.Timestamp(p["uppd"]))] / (p["kop_kurs"] * (1 + p["trigger"]))
        forst = str(x.index[x >= 1.0005][0].date()) if (x >= 1.0005).any() else None
        fel += forst != p.get("halv", {}).get("dag") and not (x.between(.9995, 1.0005)).any() and print("trigger avviker", p["s"], forst, p.get("halv")) is None
egna = [p for p in st["poster"] if p["status"] == "aktiv" and not p.get("salj_nu") and not p.get("fornyad")]      # råden för egna innehav ska säga samma sak som listan
raden = R.innehav_besked([dict(s=p["s"], lista=p["lista"], valuta="", antal=10, kop_dag=p["kop_dag"], kop_kurs=p["kop_kurs"], tp_procent=p.get("trigger"),
                               halv_sald=dict(dag=p["halv"]["dag"], kurs=p["halv"]["kurs"], antal=5) if p.get("halv") else None) for p in egna])
for p, b in zip(egna, raden):
    ok = abs(b["avk"] - p["v"] + 1) < .003 and b["prova_dag"] == p["salj_senast"] and b["forlangd"] == p.get("forlangd", 0) and b["lage"] in ("behall", "snart")
    fel += not ok and print("innehav avviker", p["s"], p["lista"], p["v"] - 1, p["salj_senast"], b) is None
print("råd för egna innehav jämförda med listan:", len(egna), pd.Series([b["lage"] for b in raden]).value_counts().to_dict())
dub = P[P.status != "avslutad"].duplicated(["lista", "s"]).sum()
hall = P[(P.status == "avslutad") & P.kop_dag.notna()].apply(lambda r: np.busday_count(r.kop_dag, r.ut_dag), axis=1)
snitt = {}
for b in {R.universum().bors[p["s"]] for p in st["poster"] if p["kop_dag"]}:      # börsens snitt, räknat fristående ur rådatan
    u = R.universum()
    r = pd.DataFrame({x: k.A for x in u.index[u.bors == b] if (k := HEL.d["kurs"].get(x)) is not None}).sort_index()
    snitt[b] = r.ffill(limit=5).pct_change(fill_method=None).clip(-.5, 1).mean(axis=1)
diff = [p["b"] - (1 + snitt[R.universum().bors[p["s"]]].loc[pd.Timestamp(p["kop_dag"]):p["uppd"]].iloc[1:]).prod() for p in st["poster"] if p["kop_dag"]]
print("börssnitt, bokfört minus fristående (alla aktier, även de minsta): medel", round(float(np.mean(diff)), 4), "max", round(float(np.max(np.abs(diff))), 4))
print("avvikelser:", fel, "| dubbletter:", dub, "| veckodagar i avslutade:", hall.min() if len(hall) else None, hall.max() if len(hall) else None)
for x in ut["listor"]:
    print(x["id"], x["tratt"], len(x["kop"]), len(x["hall"]), len(x["klara"]), x["uppfoljning"])

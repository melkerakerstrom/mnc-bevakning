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
print(P.groupby(["lista", "status"]).size().to_string())
fel = 0
for p in st["poster"]:
    if not p["kop_dag"]:
        continue
    a = HEL.d["kurs"][p["s"]].A
    a = a[a.index <= pd.Timestamp(p["uppd"])]
    assert pd.Timestamp(p["kop_dag"]) > pd.Timestamp(p["listad"]) and p["signal"] <= p["listad"], p
    v = a.iloc[-1] / a[pd.Timestamp(p["kop_dag"])]
    fel += abs(v - p["v"]) > .002 * steg and print("avviker", p["s"], p["lista"], round(v, 4), round(p["v"], 4)) is None
dub = P[P.status != "avslutad"].duplicated(["lista", "s"]).sum()
hall = P[(P.status == "avslutad")].apply(lambda r: np.busday_count(r.kop_dag, r.ut_dag), axis=1)
print("avvikelser:", fel, "| dubbletter:", dub, "| veckodagar i avslutade:", hall.min() if len(hall) else None, hall.max() if len(hall) else None)
for x in ut["listor"]:
    print(x["id"], x["tratt"], len(x["kop"]), len(x["hall"]), len(x["klara"]), x["uppfoljning"])

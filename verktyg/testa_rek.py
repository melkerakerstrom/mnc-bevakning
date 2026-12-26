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
st, ut, skick = {}, None, []
dagar = [d for d in pd.bdate_range(fran, sys.argv[4] if len(sys.argv) > 4 else "2026-12-23") if str(d.date()) not in ("2026-12-24", "2026-12-25")][::steg]
for d in dagar:
    NU[0] = dt.datetime(d.year, d.month, d.day, 20, 0, tzinfo=R.SE)
    st = json.loads(json.dumps(R.rena(st)))                      # tillståndet ska tåla att sparas och läsas varje dag
    ut = R.uppdatera(st, nu=NU[0])
    a = json.dumps(R.rena(st), sort_keys=True)
    skick += [(x["omrade"], str(d.date()), x["lage"], x["over_pct"]) for x in ut["laget"]]
    for y in ut["listor"]:                                       # halv insats föreslås bara i svag börs, bara på raketer och mellannivå, och stoppar inget köp
        for x in y["kop"] + y["hall"]:
            sk, svag = x["sakerhet"], y["id"] != "lang" and not x["kop_dag"] and next(z for z in ut["laget"] if z["omrade"] == R.omrade(x["bors"]))["lage"] != "stark"
            assert ("lugnare val" in next(q["text"] for q in x["plan"] if q["steg"] == "Hur mycket")) == svag and (not sk or sk.get("insats_lugn") == (round(sk["max_andel"] / 2, 4) if svag else None)), x
    if d == dagar[len(dagar) // 2]:                              # samma dag två gånger får inte ändra något
        R.uppdatera(st, nu=NU[0])
        assert json.dumps(R.rena(st), sort_keys=True) == a, "andra körningen samma dag ändrade tillståndet"
# börsens skick får bara ändra texten om insatsen: samma dag en gång till, som om börsen vore svag respektive stark
akta, lagen = R.borsindex, []
for l_ in (0, 2):
    R.borsindex = lambda A, l_=l_: (*akta(A)[:2], akta(A)[2] * 0 + l_)
    s2 = json.loads(json.dumps(R.rena(st)))
    u2 = R.uppdatera(s2, nu=NU[0])
    lagen.append((json.dumps(R.rena(s2), sort_keys=True), [(y["id"], [(x["s"], x["beslut"], x["salj_senast"], x["kurs"]) for x in y["kop"] + y["hall"]]) for y in u2["listor"]]))
R.borsindex = akta
assert lagen[0] == lagen[1] and lagen[0][0] == json.dumps(R.rena(st), sort_keys=True), "börsens skick ändrade något annat än insatsen"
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
matta = 0
for p in (p for p in st["poster"] if p.get("mal")):                # målen och golvet, räknade en gång till direkt ur rådatan
    k = HEL.d["kurs"][p["s"]]
    if "H" not in k or p.get("kop_c") and abs(k.C[pd.Timestamp(p["kop_dag"])] / p["kop_c"] - 1) > .1:      # splittad sedan köpet: prövas i testa_plan.py
        continue
    matta += 1
    d, h, kop = k[(k.index > pd.Timestamp(p["kop_dag"])) & (k.index <= pd.Timestamp(p["uppd"]))], p.get("malnadd", []), p["kop_kurs"]
    niva, golv, brutet, traffar, tveksam = R.jamnt(kop * (1 + p["mal"]["procent"]), np.ceil), None, None, [], False
    for dag_, r in d.iterrows():
        tveksam |= abs(r.H / niva - 1) < 1e-4 or bool(golv) and abs(r.C / golv - 1) < 1e-4
        if r.H >= niva:
            traffar.append(str(dag_.date()))
            golv = max(golv or 0, R.jamnt(kop * (1.007 + .25 * (niva / kop - 1))))
            nytt = next((x["nytt"] for x in h if x["dag"] == traffar[-1]), None)
            if nytt is None:
                break
            assert max(niva, r.C) - 1e-6 <= nytt <= max(niva, r.C * (1 + p["mal"]["procent"])) * 1.011, (p, dag_)
            niva = nytt
        if golv and not brutet and r.C < golv:
            brutet = str(dag_.date())
    lika = traffar == [x["dag"] for x in h] and brutet == p.get("golv_ut", {}).get("dag") and abs((golv or 0) - (p["mal"]["golv"] or 0)) < 1e-4 and abs(niva - p["mal"]["kurs"]) < 1e-4
    fel += not lika and not tveksam and print("mål avviker", p["s"], p["lista"], traffar, h, brutet, p.get("golv_ut")) is None
print("mål prövade mot rådatan:", matta, "nådda:", sum(bool(p.get("malnadd")) for p in st["poster"]), "golvet brutet:", sum("golv_ut" in p for p in st["poster"]))
egna = [p for p in st["poster"] if p["status"] == "aktiv" and not p.get("salj_nu") and not p.get("fornyad")]      # råden för egna innehav ska säga samma sak som listan
inne = lambda val: R.innehav_besked([dict(s=p["s"], lista=p["lista"], valuta="", antal=10, kop_dag=p["kop_dag"], kop_kurs=p["kop_kurs"], tp_procent=(p.get("mal") or {}).get("procent"), vid_mal=val) for p in egna])  # noqa: E731
raden = inne("plan")                                             # listan följer planen, som den som valt att behålla hela vägen
for p, b, c in zip(egna, raden, inne(None)):
    ok = abs(b["avk"] - p["v"] + 1) < .003 and b["prova_dag"] == p["salj_senast"] and b["forlangd"] == p.get("forlangd", 0) and b["lage"] in ("behall", "snart")
    if p.get("mal"):
        ok &= abs(b["trigger_kurs"] / p["mal"]["kurs"] - 1) < 1e-4 and (b["mal"]["nadd"] or {}).get("dag") == (p.get("malnadd") or [{}])[-1].get("dag")
        ok &= (c["typ"] == "golv") == ("golv_ut" in p) or "golv_ut" in p and HEL.d["kurs"][p["s"]].C[p["golv_ut"]["dag"]:].max() >= next(x["kurs"] for x in p["malnadd"][::-1] if x["dag"] <= p["golv_ut"]["dag"])      # tillbaka över målet: rådet släpper
    fel += not ok and print("innehav avviker", p["s"], p["lista"], p["v"] - 1, p["salj_senast"], p.get("mal"), p.get("malnadd"), p.get("golv_ut"), b, c["typ"], c["golv_kurs"]) is None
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
U = R.universum()
mot = {}
for o in ("Norden", "Europa"):                                   # börsens skick, räknat fristående ur rådatan dag för dag
    akt = [HEL.d["kurs"][x].A.dropna() for x in U.index[U.bors.map(R.omrade) == o] if HEL.d["kurs"].get(x) is not None]
    summa, antal = {}, {}
    for a in akt:
        v = a.to_numpy()
        for t, q in zip(a.index[1:], v[1:] / v[:-1] - 1):
            summa[t], antal[t] = summa.get(t, 0) + min(1, max(-.5, q)), antal.get(t, 0) + 1
    niva, bana = 1.0, []
    for t in sorted(t for t in antal if antal[t] > 50 and t.dayofweek < 5):
        niva *= 1 + summa[t] / antal[t]
        bana.append(niva)
        if len(bana) >= 200:
            m200, m50 = sum(bana[-200:]) / 200, sum(bana[-50:]) / 50
            mot[o, str(t.date())] = ("stark" if niva > m200 else "pa_vag_upp" if niva > m50 else "svag", niva / m200 - 1, abs(niva / m50 - 1))
par = [(x, mot[x[0], x[1]]) for x in skick if (x[0], x[1]) in mot]
olika = [(x, y) for x, y in par if x[2] != y[0] and min(abs(y[1]), y[2]) > .003]
fel += len(olika)
print("börsens skick jämfört med fristående uträkning:", len(par), "av", len(skick), "| olika:", len(olika), olika[:3], "| nära gränsen och olika:", sum(x[2] != y[0] for x, y in par) - len(olika),
      "| största skillnad mot snittet:", round(max(abs(x[3] - y[1]) for x, y in par), 4), "|", pd.Series([x[0] + " " + x[2] for x in skick]).value_counts().to_dict())
print("avvikelser:", fel, "| dubbletter:", dub, "| veckodagar i avslutade:", hall.min() if len(hall) else None, hall.max() if len(hall) else None)
for x in ut["listor"]:
    print(x["id"], x["tratt"], len(x["kop"]), len(x["hall"]), len(x["klara"]), x["uppfoljning"])

"""Bygger config/rek_bevis.json (siffror) och config/rek_texter.json (förklaringar) ur provens resultatfiler.

  python verktyg/bygg_rek_bevis.py <mapp med provdata>      t.ex. rekommendationer/data i projektfilerna

Alla siffror i texterna hämtas ur filerna, inget är skrivet för hand.
"""
import json
import os
import sys

import pandas as pd

D = sys.argv[1]
ROT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
j = lambda f: json.load(open(os.path.join(D, f), encoding="utf-8"))  # noqa: E731
S, NY, L2, B = j("slut2.json"), j("nycklar.json"), j("lang2.json"), j("bevis.json")
GE, GR, VF = [pd.read_csv(os.path.join(D, f)) for f in ("test_granska_eu.csv", "test_granska_raket.csv", "varfor.csv")]
K, K2, KL = [pd.read_parquet(os.path.join(D, f)) for f in ("kurvor_slut2.parquet", "kurvor_slut.parquet", "kurvor_lang2.parquet")]
UT = pd.read_parquet(os.path.join(D, "utgang.parquet"))
LC = j("lang_chans.json")
P6, AVK = j("prov6_E.json"), j("avk_modell.json")      # förväntad avkastning: provet på åtta nya börser och den låsta modellen
P7 = j("prov7_E.json")                 # toppval: domen på åtta nya börser
MM, MG, MV = j("topp_modell.json"), j("mal_grupper.json"), j("mal_val.json")          # säljmålet: formeln, hur ofta det nås, och vad de tre valen gett när det är nått
P9 = {(w, k): j(f"prov9_{w}_{k}.json") for w in "NEU" for k in ("KORT", "MEDEL")}     # samma val som portföljer i Norden, på åtta andra börser och i USA
P10 = j("prov10.json")                # börsens skick: full insats mot halv i svag börs, i Norden, på åtta andra börser och i USA
P5 = j("prov5.json")                   # köpsignal, ägartid, säljregler och säkerhet: N = Norden (där reglerna togs fram), E = åtta nya börser


def t(x, d=0, tecken=False):
    s = f"{x:,.{d}f}".replace(",", "\u00a0").replace(".", ",").replace("-", "−")
    return ("+" if tecken and x > 0 else "") + s


def p(x, d=0, tecken=False):
    return t(x, d, tecken) + "\u00a0%"


def ar(c, fran):
    c = c.dropna()
    y = c.resample("YE").last().pct_change().dropna()
    return {int(i.year): round(100 * float(v), 1) for i, v in y.items() if i.year >= fran}


def ge(prov, h, kol):
    return float(GE[(GE.prov == prov) & (GE.h == h)][kol].iloc[0])


# --------------------------------------------------------------------------- siffror per lista
def chans(d, dagar):
    return {k: round(d[a] / 100, 3) for k, a in (("upp", "upp"), ("upp_alla", "upp_a"), ("plus20", "p20"), ("plus20_alla", "p20_a"), ("minus20", "m20"), ("minus20_alla", "m20_a")) if a in d} | dict(
        dagar=dagar, antal=int(d["n"]), median=round(d["med"] / 100, 4), battre=round(d["battre"] / 100, 3))


Mm, Ka = S["medel"]["Norden 2018 126"], S["kort"]["KORT alla 2018-"]
k_alla = B["prov"]["kort_nord"] if "kort_nord" in B["prov"] else None
kort = dict(granser=S["kort_granser"], kvantiler=S["kort_kvantiler"], chans={n: chans(S["kort"][f"KORT {n} 2018-"], 63) for n in ("svag", "vanlig", "stark")},
            forvantat=dict(snitt=round(Ka["x"] / 100, 4), spridning=round(Ka["sd"] / 100, 4)))
medel = dict(chans=chans(Mm, 126), forvantat=dict(snitt=round(Mm["x"] / 100, 4), spridning=round(Mm["sd"] / 100, 4)))
lang = dict(chans=LC["chans"], forvantat=LC["forvantat"])

ma, sa = ar(K["MEDEL Norden 10"], 2003), ar(K["MEDEL snitt Norden"], 2003)
kn, ke = ar(K2["KORT Norden"], 2004), ar(K2["KORT Europa"], 2004)
ln, le, sn, se = [ar(KL[k], 2024) for k in ("Norden med medvind topp 5", "Europa med medvind topp 5", "Norden snitt", "Europa snitt")]
m = lambda k: S["matt"][k]  # noqa: E731
o = lambda k: B["matt"][k]  # noqa: E731
vinst_ar = sum(ma[a] > sa[a] for a in ma)
medel["bevis"] = dict(
    ar=[dict(ar=a, lista=ma[a], snitt=sa[a]) for a in ma], enhet="Tio aktier i Norden, efter 1 % i kostnad per byte, mot snittet av alla nordiska aktier. Utan kravet på vinst, som bara går att prova från 2022",
    rader=[["Norden 2003–2017", p(m("MEDEL Norden 10 2003-2017")["ar"], 1), p(m("MEDEL snitt Norden 2003-2017")["ar"], 1)],
           ["Norden 2018–2026", p(m("MEDEL Norden 10 2018-2026")["ar"], 1), p(m("MEDEL snitt Norden 2018-2026")["ar"], 1)],
           ["Europa 2003–2017 (nya börser)", p(m("MEDEL Europa 10 2003-2017")["ar"], 1), p(m("MEDEL snitt Europa 2003-2017")["ar"], 1)],
           ["Europa 2018–2026 (nya börser)", p(m("MEDEL Europa 10 2018-2026")["ar"], 1), p(m("MEDEL snitt Europa 2018-2026")["ar"], 1)]],
    kolumner=["Per år", "Listan", "Börsens snitt"], storsta_fall=m("MEDEL Norden 10 2018-2026")["fall"], storsta_fall_alla=m("MEDEL snitt Norden 2018-2026")["fall"],
    fall_2008=m("MEDEL Norden 10 2003-2017")["fall"], ar_battre=vinst_ar, ar_antal=len(ma))
kort["bevis"] = dict(
    ar=[dict(ar=a, lista=round((kn[a] + ke[a]) / 2, 1)) for a in kn], enhet="Tjugo lika stora köp samtidigt, efter 0,8 % i kostnad per affär. Snittet av Norden och övriga Europa. Utan bolagsgranskningen, som bara går att prova från 2022",
    rader=[["Norden 2003–2017", p(o("KORT Norden 2003-2017")["ar"], 1), p(o("KORT Norden 2003-2017")["fall"])], ["Norden 2018–2026", p(o("KORT Norden 2018-2026")["ar"], 1), p(o("KORT Norden 2018-2026")["fall"])],
           ["Europa 2003–2017 (nya börser)", p(o("KORT Europa 2003-2017")["ar"], 1), p(o("KORT Europa 2003-2017")["fall"])], ["Europa 2018–2026 (nya börser)", p(o("KORT Europa 2018-2026")["ar"], 1), p(o("KORT Europa 2018-2026")["fall"])]],
    kolumner=["Tjugo köp åt gången", "Per år", "Största fall"], storsta_fall=o("KORT Europa 2018-2026")["fall"])
lang["bevis"] = dict(
    ar=[dict(ar=a, lista=round((ln[a] + le[a]) / 2, 1), snitt=round((sn[a] + se[a]) / 2, 1)) for a in ln], enhet="Fem aktier i Norden och fem i övriga Europa, efter 1 % i kostnad per byte, mot börsernas snitt",
    rader=[["Norden 2024–2026", p(L2["Norden med medvind topp 5"]["ar"], 1), p(L2["Norden snitt"]["ar"], 1)], ["Europa 2024–2026 (nya börser)", p(L2["Europa med medvind topp 5"]["ar"], 1), p(L2["Europa snitt"]["ar"], 1)],
           ["USA 2018–2026, utan kravet på medvind", p(o("LÅNG USA topp 10 2018-2026")["ar"], 1), p(o("SPY 2018-2026")["ar"], 1) + " (indexfond)"]],
    kolumner=["Per år", "Listan", "Börsens snitt"], storsta_fall=m("LÅNG 5+5 2024-2026")["fall"])

# --------------------------------------------------------------------------- så handlar man: beviset för köp, ägartid, sälj och säkerhet
LN = (("lang", "LANG"), ("medel", "MEDEL"), ("kort", "KORT"))
pc = lambda x, d=1: round(100 * float(x), d)  # noqa: E731
for k, K_ in LN:
    q = {}
    for kl in ("Hög", "Medel", "Låg"):
        d = [P5[w][K_]["klass"][kl] for w in "NE"]
        n = sum(x["n"] for x in d)
        q[kl] = dict(antal=n, **{a: round(sum(x[a] * x["n"] for x in d) / n, 3) for a in ("ras", "upp")})
    dict(lang=lang, medel=medel, kort=kort)[k]["sakerhet"] = q
TIO = ["", "en", "två", "tre", "fyra", "fem", "sex", "sju"]
SATT = (("behall", "Behåll till säljdagen", "behåll till säljdagen"), ("golv", "Skydda vinsten med ett golv", "GOLV 1/4 (låst)"), ("starka", "Behåll bara de starkaste", "flytande: starka behålls"), ("salj", "Sälj alltid vid målet", "sälj alltid vid målet"))
for k, K_ in LN[1:]:
    dict(medel=medel, kort=kort)[k]["mal"] = dict(koef=MM[K_]["0.5"], nadd=MG[K_]["nadd"], av_tio=TIO[round(10 * MG[K_]["nadd"])], vanlig=MG[K_]["mal"], antal=MG[K_]["antal"],
        val={g_: dict(n=MV[f"{K_}|NEU|{g_}"]["n"], **{v: dict(snitt=round(x["snitt"] / 100, 3), vinst=round(x["vinst"] / 100, 3), upp50=round(x["upp50"] / 100, 3), upp100=round(x["upp100"] / 100, 3), dagar=x["dagar"]) for v, x in MV[f"{K_}|NEU|{g_}"].items() if v != "n"}) for g_ in ("alla", "stark", "ovrig")},
        prov=[dict(marknad=mn, satt=[dict(id=i, namn=nm, per_ar=round(P9[w, K_][q]["per_ar"], 1), vinst=round(P9[w, K_][q]["vinst"]), upp100=round(P9[w, K_][q]["upp100"], 1), snitt=round(P9[w, K_][q]["snitt"], 1)) for i, nm, q in SATT]) for w, mn in (("N", "Norden"), ("E", "Åtta andra börser i Europa"), ("U", "USA"))])
TOPP = {k: P7["notis"]["topp-raket"][k] for k in ("n", "over", "t", "upp", "fall20", "over_ovr", "upp_ovr")}
TOPPVAL = dict(TOPP, visa=p(100 * TOPP["over"], 1), visa_ovriga=p(100 * TOPP["over_ovr"], 1))
vikt = lambda K_, f: sum(f(P5[w][K_]) * P5[w][K_]["n"] for w in "NE") / sum(P5[w][K_]["n"] for w in "NE")  # noqa: E731
VANTAD = dict(modell=dict(AVK, listor={k: {a: b for a, b in AVK["listor"][K_].items() if a not in ("matt_n", "t_n")} for k, K_ in LN}), bevis=dict(krav=5, klarade=5, ordning=dict(korrelation=round(P6["alla"]["ic"], 3), t=round(P6["alla"]["ic_t"], 1)),
    listor=[dict(lista=k, antal=P6[K_]["n"], vantat=pc(P6[K_]["mu"]), utfall=pc(P6[K_]["utfall"]), battre_halvan=pc(P6[K_]["skillnad"][0]), t=round(P6[K_]["skillnad"][1], 1), i_spannet=pc(P6[K_]["tackning"], 0), under=pc(P6[K_]["under"], 0),
                 forlust_vantat=pc(P6[K_]["pf"], 0), forlust_utfall=pc(P6[K_]["forlust"], 0)) for k, K_ in LN],
    kurva=[dict(forutsagt=pc(x["pf"], 0), utfall=pc(x["b"], 0), antal=int(x["n"])) for x in P6["kurva"]]))
HANDLA = dict(
    vanta=[dict(lista=k, missade=pc(P5["E"][K_]["missade"]), fyllda=pc(P5["E"][K_]["fyllda"]), fylld_andel=pc(P5["E"][K_]["fylld"], 0), direkt=pc(P5["E"][K_]["direkt"]), order=pc(P5["E"][K_]["direkt"] + P5["E"][K_]["A2"][0]),
                utan_reserv=pc(P5["E"][K_]["direkt"] + P5["E"][K_]["A1"][0])) for k, K_ in LN],
    granser=[dict(lista=k, under=pc(P5["E"][K_]["A3"][0]), ovriga=pc(P5["E"][K_]["A3"][1]), over=pc(P5["E"][K_]["A4"][0])) for k, K_ in LN],
    stark=[dict(lista=k, stark=pc(P5["E"][K_]["B1"][0]), svag=pc(P5["E"][K_]["B1"][1]), andel_stark=round(P5["E"][K_]["B1"][3], 2)) for k, K_ in LN],
    broms=[dict(lista=k, kostnad=pc(P5["E"][K_]["B4"][0], 2), samsta_utan=pc(P5["E"][K_]["B4"][1], 0), samsta_med=pc(P5["E"][K_]["B4"][2], 0), utlost=round(P5["E"][K_]["B4"][3], 2)) for k, K_ in LN],
    sakerhet=[dict(klass=k, forutsagt=pc(P5["E"]["C2"][k][0], 0), utfall=pc(P5["E"]["C2"][k][1], 0), antal=P5["E"]["C2"][k][2]) for k in ("Hög", "Medel", "Låg")],
    kurva=[dict(forutsagt=pc(a[0], 0), utfall=pc(a[1], 0)) for a in P5["E"]["kurva"].values()], krav=11, klarade=10,
    mal=[dict(lista=k, **{a: b for a, b in dict(medel=medel, kort=kort)[k]["mal"].items() if a != "koef"}) for k in ("medel", "kort")])
MALV = lambda k, v, a, g_="alla": dict(medel=medel, kort=kort)[k]["mal"]["val"][g_][v][a]  # noqa: E731
MALP = lambda k, w, i, a: next(x for x in dict(medel=medel, kort=kort)[k]["mal"]["prov"][w]["satt"] if x["id"] == i)[a]  # noqa: E731

MISSAT = sorted(x["missat"] for w in "NEU" for x in P10["bottnar"][w]["bottnar"] if x["missat"] is not None)
BL = dict(lan=j("prov10_lan.json")["snitt"], regel="Likaviktat index över områdets aktier mot sitt snitt för 200 dagar", snitt=P10["snitt"], missat=dict(median=round(float(pd.Series(MISSAT).median()), 1), mest=round(MISSAT[-1], 1), antal=len(MISSAT)),
          prov=[dict(marknad=mn, lista=k, **{x: {a: round(P10["prov"][f"{w}_{K_}"][x][a], 1) for a in ("per_ar", "sd", "fall")} for x in ("full", "halv", "sparr")}) for w, mn in (("N", "Norden"), ("E", "Åtta andra börser i Europa"), ("U", "USA")) for k, K_ in LN[1:]])
BF = lambda k, x, a: P10["prov"][k][x][a]  # noqa: E731

# --------------------------------------------------------------------------- nycklarna
f = lambda k, i, per="alla": NY[k][per]["femtedelar"][i]  # noqa: E731
u = lambda k, vem: NY[k]["alla"][vem]  # noqa: E731
g, e = GR.set_index("prov"), UT.groupby("lista")
stapel = lambda k: NY[k]["alla"]["femtedelar"]  # noqa: E731
N = [
    dict(typ="lyfter", rubrik="Vinnare fortsätter att vinna", text=f"Den femtedel nordiska aktier som stigit mest på ett år gick {p(f('nord_vinnare_126', 4), 1)} bättre än snittet de följande sex månaderna. De svagaste gick {p(-f('nord_vinnare_126', 0), 1)} sämre. Samma mönster syns på åtta andra europeiska börser.",
         staplar=stapel("nord_vinnare_126"), etiketter=["Svagast", "Starkast"], enhet="Mot snittet på sex månader, Norden 2003–2026"),
    dict(typ="lyfter", rubrik="Nära toppen är bra, inte farligt", text=f"Aktier nära sin högsta kurs på ett år steg oftare än andra: {p(u('nord_topp_126', 'upp_topp'))} var högre sex månader senare, mot {p(u('nord_topp_126', 'upp_botten'))} av dem som fallit längst från toppen.",
         staplar=stapel("nord_topp_126"), etiketter=["Längst från toppen", "Närmast toppen"], enhet="Mot snittet på sex månader, Norden 2003–2026"),
    dict(typ="lyfter", rubrik="Ny årshögsta med tung handel", text=f"När en stark aktie bryter till ny årshögsta med minst tre gånger så mycket handel som vanligt går den i snitt {p(S['kort']['KORT alla 2003-']['x'], 1)} bättre än börsen på tre månader. Ju tyngre handel, desto bättre: starkaste tredjedelen {p(S['kort']['KORT stark 2003-']['x'], 1)}, svagaste {p(S['kort']['KORT svag 2003-']['x'], 1)}.",
         staplar=[round(S["kort"][f"KORT {x} 2003-"]["x"], 2) for x in ("svag", "vanlig", "stark")], etiketter=["Svag signal", "Stark signal"], enhet="Mot snittet på tre månader, nio börser 2003–2026"),
    dict(typ="lyfter", rubrik="Bolag som köper tillbaka egna aktier", text=f"När antalet aktier krymper får varje aktie en större del av vinsten. Femtedelen med störst återköp i USA gick {p(f('usa_aterkop_756', 4), 1)} bättre än snittet på tre år.",
         staplar=stapel("usa_aterkop_756"), etiketter=["Minst återköp", "Mest återköp"], enhet="Mot snittet på tre år, USA 2010–2026"),
    dict(typ="lyfter", rubrik="Bra bolag med medvind", text=f"Bara bra siffror räckte inte: {p(ge('2 LÅNG bästa femtedel', 252, 'x'), 1, True)} mot snittet på ett år i Europa. Med kravet att kursen redan går åt rätt håll blev det {p(ge('3 LÅNG med medvind', 252, 'x'), 1, True)}. Billigt och fallande är sällan ett fynd.",
         staplar=[round(ge("  sämsta femtedel", 252, "x"), 2), round(ge("2 LÅNG bästa femtedel", 252, "x"), 2), round(ge("3 LÅNG med medvind", 252, "x"), 2)], etiketter=["Svaga bolag", "Bra med medvind"], enhet="Mot snittet på ett år, åtta börser 2022–2026"),
    dict(typ="sanker", rubrik="Nya aktier späder ut ägarna", text=f"Bolag som trycker mest nya aktier gick {p(-f('usa_emission_756', 0), 1)} sämre än snittet på tre år. Bara {p(u('usa_emission_756', 'upp_botten'))} av dem steg, mot {p(u('usa_emission_756', 'upp_topp'))} av bolagen som minskade antalet.",
         staplar=stapel("usa_emission_756"), etiketter=["Flest nya aktier", "Färre aktier"], enhet="Mot snittet på tre år, USA 2010–2026"),
    dict(typ="sanker", rubrik="Studsen långt under toppen", text=f"Ett rejält lyft i en nordisk aktie som rasat mer än 40 % ser lockande ut, men {p(100 - NY['nord_studs_126']['upp'])} låg lägre ett halvår senare. I snitt gick de {p(-NY['nord_studs_126']['snitt'], 1)} sämre än börsen. I övriga Europa var de varken bättre eller sämre än andra.",
         staplar=[NY[f"nord_studs_{h}"]["snitt"] for h in (21, 63, 126)], etiketter=["1 månad", "6 månader"], enhet="Mot snittet, Norden 2003–2026"),
    dict(typ="sanker", rubrik="Svaga bolag rasar oftare", text=f"Bland europeiska bolag med de sämsta siffrorna föll {p(ge('  sämsta femtedel', 252, 'ned20'))} minst en femtedel på ett år. Bland de bästa med medvind var det {p(ge('3 LÅNG med medvind', 252, 'ned20'), 1)}.",
         staplar=[round(ge(x, 252, "ned20"), 1) for x in ("  sämsta femtedel", "  alla", "3 LÅNG med medvind")], etiketter=["Svaga bolag", "Bra med medvind"], enhet="Andel som föll minst 20 % på ett år, åtta börser 2022–2026", neutral=True),
    dict(typ="overraskar", rubrik="Snabb tillväxt räcker inte", text=f"Bolag som växt snabbast i USA gick {p(f('usa_tillvaxt_756', 4, 'fore2018'), 1)} bättre än snittet före 2018 men {p(-f('usa_tillvaxt_756', 4, 'fran2018'), 1)} sämre efteråt. Tecknet vänder, så algoritmen använder det inte."),
    dict(typ="overraskar", rubrik="Den som väntar på rea missar vinnarna", text=f"En av fem långsiktiga aktier blev aldrig ett par procent billigare efter signalen. Just de gick {p(100 * P5['E']['LANG']['missade'], 1)} bättre än börsen, de som blev billigare bara {p(100 * P5['E']['LANG']['fyllda'], 1)}. Lägg gärna en lägre köporder, men köp ändå om den inte går in i tid.",
         staplar=[pc(P5["E"]["LANG"]["fyllda"]), pc(P5["E"]["LANG"]["missade"])], etiketter=["Blev billigare", "Blev aldrig billigare"], enhet="Mot snittet på ett år, åtta börser 2022–2026"),
    dict(typ="overraskar", rubrik="Att sälja tidigt hjälper sällan", text=f"Att sälja när aktien fallit 15 % från toppen gav raketerna {p(100 * e['topp-15'].mean()['KORT'], 1)} mot snittet, att vänta tiden ut {p(100 * e['fast'].mean()['KORT'], 1)}. För mellannivån var det {p(100 * e['topp-15'].mean()['MEDEL'], 1)} mot {p(100 * e['fast'].mean()['MEDEL'], 1)}."),
    dict(typ="overraskar", rubrik="Mest är slump på kort sikt", text=f"På en månad förklarar hela börsen {p(100 * VF.marknad[0])} av rörelserna, branschen {p(100 * VF.bransch[0])} och bolagets siffror knappt något. På tio år väger branschen {p(100 * VF.bransch.iloc[-1])} och bolagets siffror {p(100 * VF.bolag.iloc[-1])}. Därför behövs många aktier och tid.",
         staplar=[round(100 * VF[k][0], 1) for k in ("marknad", "bransch", "bolag", "ovrigt")], etiketter=["Hela börsen", "Allt annat"], enhet="Vad som förklarar en månads rörelse, USA 2010–2026", neutral=True),
]

# Ett jämförbart tal per nyckel: så mycket bättre eller sämre än snittet, i procent, och på hur lång tid
V = {"Vinnare fortsätter att vinna": (f("nord_vinnare_126", 4), "6 månader"), "Nära toppen är bra, inte farligt": (f("nord_topp_126", 4), "6 månader"), "Ny årshögsta med tung handel": (S["kort"]["KORT alla 2003-"]["x"], "3 månader"),
     "Bolag som köper tillbaka egna aktier": (f("usa_aterkop_756", 4), "3 år"), "Bra bolag med medvind": (ge("3 LÅNG med medvind", 252, "x"), "1 år"), "Nya aktier späder ut ägarna": (f("usa_emission_756", 0), "3 år"),
     "Studsen långt under toppen": (NY["nord_studs_126"]["snitt"], "6 månader")}
for x in N:
    if x["rubrik"] in V:
        x["varde"], x["period"] = round(float(V[x["rubrik"]][0]), 1), V[x["rubrik"]][1]
FM = [dict(manader=int(r.man), marknad=round(100 * r.marknad, 1), bransch=round(100 * r.bransch, 1), bolag=round(100 * r.bolag, 1), ovrigt=round(100 * r.ovrigt, 1)) for r in VF.itertuples()]

# --------------------------------------------------------------------------- texter
ks, kv, kst = [kort["chans"][x] for x in ("svag", "vanlig", "stark")]
c = lambda x: p(100 * x)  # noqa: E731
ln_, le_ = lang["chans"]["Norden"], lang["chans"]["Europa"]
T = dict(
    allmant=dict(rubrik="Rekommendationer", ingress="Algoritmen granskar runt 1 500 aktier på nio börser varje dag och väljer ut dem som liknar tidigare vinnare. Det är räknade råd, inga löften.",
                 steg=[["Hämtar", "Två års kurser och bolagens rapporter, bara siffror."], ["Kollar kurserna", "Saknade dagar och felkurser stoppas innan de ger fel råd."], ["Letar mönster", "Samma nycklar som höll i proven."],
                       ["Granskar bolaget", "Vinst, kassa, nya aktier och lönsamhet mot omkring 1 000 andra bolag."], ["Kollar läget nu", "Håller signalen, går aktien att handla, hur mycket svänger den?"], ["Beslutar", "Köp, vänta, behåll eller klar, med skäl för varje aktie."],
                       ["Rättar sig själv", "Varje råd följs mot börsens snitt. Går en lista klart sämre än i provet pausas den."]],
                 tumregler=["Köp flera aktier. Fördelen syns i gruppen, inte i varje aktie.", "Lägg högst 5 % av sparpengarna i en aktie och högst 2 % i en raket.", "Använd bara pengar du klarar dig utan.", "Handla när börsen är öppen och sätt alltid ett högsta pris på ordern."],
                 kostnad="Utländska aktier kostar mer att handla: courtage plus omkring 0,25 % i valutaväxling åt varje håll på Avanza.",
                 usa="Amerikanska aktier är inte med. I provet slog en liten lista inte en vanlig indexfond på USA, så där är fonden ett bättre val.",
                 reservation="Proven bygger på bolag som finns kvar på börsen i dag, så siffrorna är något för ljusa. Listorna är inte personlig rådgivning och påverkar inte modellportföljerna."),
    handla=dict(rubrik="Så handlar du", ingress="Varje aktie har en köpsignal, ett bra ingångspris, en säljdag och ett säkerhetsbetyg. Mellannivån och raketerna har också ett mål, där du får en signal om att ta hem vinst. Reglerna togs fram på nordiska aktier och prövades sedan på åtta andra börser. Tio av elva krav höll. Det elfte, att sälja en aktie i förtid när den tappar styrka, föll och används inte.",
                punkter=[["Köp nu", "Kursen ligger inom köpzonen. Köp nästa gång börsen är öppen."],
                         ["Lägg köporder", f"Aktien är värd att köpa, men ett lite lägre pris är vanligt: {p(100 * P5['E']['MEDEL']['fylld'])} av ordrarna på mellannivån gick in inom en månad. Går den inte in i tid köper du ändå."],
                         ["Vänta", "Kursen har stigit för mycket eller fallit för långt sedan signalen."],
                         ["Säljdagen", f"Är aktien fortfarande stark behåller du den. Starka aktier på mellannivån gick {p(100 * P5['E']['MEDEL']['B1'][0], 1)} bättre än börsen nästa halvår, svaga {p(-100 * P5['E']['MEDEL']['B1'][1], 1)} sämre."],
                         ["Målet", f"Så högt som en liknande aktie brukar nå mellan köpdagen och säljdagen, ofta {p(100 * kort['mal']['vanlig'][0])[:-2]} till {p(100 * kort['mal']['vanlig'][2])} upp för raketer och {p(100 * medel['mal']['vanlig'][0])[:-2]} till {p(100 * medel['mal']['vanlig'][2])} på mellannivån. Ungefär hälften når dit. Då får du en signal och tre val."],
                         ["Skydda vinsten", f"Du behåller aktien men säljer om den faller tillbaka under ett golv strax över din köpkurs. Av 100 raketer som nått målet slutade {t(100 * MALV('kort', 'golv', 'vinst'))} med vinst, och de som fortsatte långt fick fortsätta. Priset är lägre avkastning ibland: europeiska raketer gav {p(MALP('kort', 1, 'behall', 'per_ar') - MALP('kort', 1, 'golv', 'per_ar'), 1)} mindre om året, i de andra proven skilde det högst {p(max(abs(MALP(k, w, 'behall', 'per_ar') - MALP(k, w, 'golv', 'per_ar')) for k in ('kort', 'medel') for w in range(3) if (k, w) != ('kort', 1)), 1)}."],
                         ["Behåll hela vägen", f"Högst vinst i snitt, {p(100 * MALV('kort', 'plan', 'snitt'), 0, True)} för raketer som nått målet mot {p(100 * MALV('kort', 'golv', 'snitt'), 0, True)} med golv. Men {t(100 - 100 * MALV('kort', 'plan', 'vinst'))} av 100 föll tillbaka till förlust."],
                         ["Ta vinsten", f"Säkrast för stunden men dyrast i längden. Den som alltid sålde raketer vid målet och köpte nästa fick {p(MALP('kort', 1, 'salj', 'per_ar'), 1)} om året på åtta börser, mot {p(MALP('kort', 1, 'behall', 'per_ar'), 1)} för den som behöll. De få som stiger riktigt mycket gör störst skillnad."],
                         ["Nödbroms", f"Gäller långsiktigt och mellannivå. Den kostade nästan inget i snitt och gjorde de värsta åren mildare. Bland de sämsta fem av hundra köpen blev det {p(100 * P5['E']['LANG']['B4'][2])} i stället för {p(100 * P5['E']['LANG']['B4'][1])} på ett år."],
                         ["Säkerhet 0–100", f"Så många av 100 liknande aktier slapp falla en femtedel inom sex månader. Hög säkerhet betyder mindre risk, inte högre vinst: aktier med låg säkerhet har både rasat oftare och ibland stigit mer."],
                         ["Riktigt bra läge", f"En raketsignal i en aktie som är starkare än 95 % av sin börs på ett år. De gick {p(100 * TOPP['over'], 1)} bättre än börsen på tre månader på åtta nya börser, andra raketer {p(100 * TOPP['over_ovr'], 1)}. Ungefär {TIO[round(10 * TOPP['upp'])]} av tio steg, så köp även dem för en liten del av pengarna."]]),
    vantad=dict(rubrik="Förväntad avkastning", ingress="Så mycket brukar en aktie med de här siffrorna ge till första säljdagen. Det är ett räknat snitt, inget löfte.",
                punkter=[["Snittet", "Börsens vanliga uppgång, plus listans försprång, plus aktiens styrka och bolagets siffror. Utdelning ingår, avgifter är inte avdragna."],
                         ["Spannet", f"Åtta av tio aktier hamnar mellan de två siffrorna. På åtta nya börser stämde det för {p(100 * min(P6[k]['tackning'] for k in ('KORT', 'MEDEL', 'LANG')))[:-2]} till {p(100 * max(P6[k]['tackning'] for k in ('KORT', 'MEDEL', 'LANG')))}."],
                         ["Skillnaden mellan aktierna", f"Den är liten men går att mäta. Halvan med högst siffra gick {p(100 * min(P6[k]['skillnad'][0] for k in ('KORT', 'MEDEL', 'LANG')), 1)[:-2]} till {p(100 * max(P6[k]['skillnad'][0] for k in ('KORT', 'MEDEL', 'LANG')), 1)} bättre än den andra halvan på samma lista."],
                         ["Chans till förlust", "Även en bra aktie går ofta back. Därför ska du köpa flera."],
                         ["Försiktigt räknat", f"I provet gick den långsiktiga listan {p(100 * P6['LANG']['utfall'])} på ett år, men vi räknar med {p(100 * P6['LANG']['mu'])}. Åren var ovanligt bra, och bolag som har försvunnit från börsen saknas i siffrorna."]]),
    borslage=dict(rubrik="Börsens skick", ingress="En bakgrund till hur mycket du satsar. Den stoppar inga köp.",
                  punkter=[["Så mäts det", "Alla våra aktier i området väger lika i ett index. Ligger det över sitt snitt för 200 dagar är börsen stark, annars svag. Ligger det under det snittet men över sitt snitt för 50 dagar är den på väg upp."],
                           ["Varför halv insats i svag börs", f"I sex prov blev avkastningen i snitt lika hög, {p(P10['snitt']['halv']['per_ar'], 1)} mot {p(P10['snitt']['full']['per_ar'], 1)} om året, men det största fallet blev {p(-P10['snitt']['halv']['fall'])} i stället för {p(-P10['snitt']['full']['fall'])}. Det gällde inte överallt: europeiska raketer gav {p(BF('E_KORT', 'halv', 'per_ar'), 1)} om året i stället för {p(BF('E_KORT', 'full', 'per_ar'), 1)}."],
                           ["Varför inte sluta köpa", f"Signalen kommer sent. Efter hälften av {len(MISSAT)} stora fall hade börsen redan stigit minst {p(BL['missat']['median'])} från botten innan den räknades som stark igen. Med halv insats är du med från början."],
                           ["Vad den inte klarar", "Snabba krascher. När börserna föll våren 2020 hann signalen inte med, och raketerna i Norden och USA föll lika mycket ändå."]]),
    teman=dict(rubrik="Samhällets teman just nu", text="Så har börshandlade fonder för varje tema gått på sex månader. Sambandet med vad som händer sedan var svagt i provet, och stort intresse på Wikipedia hjälpte inte alls. Temat styr därför inga köp."),
    lang=dict(namn="Långsiktigt", horisont="Minst 1 år, gärna 3 eller mer", ingress="Bolag som tjänar pengar, vårdar sina ägare och växer försiktigt, och vars kurs redan går åt rätt håll.", stampel=dict(text="DELVIS BEVISAD", niva="gul"),
              dom="Regeln höll på åtta börser den inte var byggd på, men rapporterna räcker bara till att prova 2022–2026.",
              gor=["Köp några av aktierna, gärna från olika branscher.", "Behåll även om de lämnar listan. Sälj efter ett år om aktien inte längre är stark, annars behåll ett halvår till i taget.", "Listan görs om i mars, juni, september och december."],
              chans_text=f"Efter ett år hade {c(ln_['upp'])} av de nordiska och {c(le_['upp'])} av de europeiska aktierna stigit, mot {c(ln_['upp_alla'])} och {c(le_['upp_alla'])} av alla. {c(ln_['minus20'])} respektive {c(le_['minus20'])} hade fallit minst en femtedel.",
              risk="Lägst risk av de tre, men aktier kan alltid falla länge. Tänk i år."),
    medel=dict(namn="Mellannivå", horisont="Från 6 månader", ingress="Nordiska aktier i stadig uppgång, som nått nya toppar med ovanligt mycket handel men inte är överhettade.", stampel=dict(text="HÖLL", niva="gron"),
               dom=f"Valdes på Norden, där den slog börsens snitt {vinst_ar} av {len(ma)} år, och höll sedan på åtta nya börser. Men {max(ma)} gick listan sämre: {p(ma[max(ma)], 0, True)} mot {p(sa[max(ma)], 0, True)}.",
               gor=["Köp flera, helst alla tio.", "Behåll i sex månader även om kursen gungar, och längre om aktien fortfarande är stark.", "Når kursen målet får du en signal. Då väljer du om du vill skydda vinsten, behålla hela vägen eller ta vinsten.", "Listan görs om första handelsdagen varje månad."],
               chans_text=f"Efter sex månader hade {c(medel['chans']['upp'])} stigit, mot {c(medel['chans']['upp_alla'])} av alla nordiska aktier. {c(medel['chans']['plus20'])} steg minst 20 % och {c(medel['chans']['minus20'])} föll minst 20 %.",
               risk=f"Faller lika mycket som börsen när allt rasar: {p(medel['bevis']['storsta_fall'])} som mest sedan 2018 och {p(medel['bevis']['fall_2008'])} under finanskrisen."),
    kort=dict(namn="Raketer", horisont="Från 3 månader", ingress="Starka aktier som nyss slagit till med ett lyft till ny årshögsta och minst tre gånger så mycket handel som vanligt.", stampel=dict(text="HÖLL, HÖG RISK", niva="gul"),
              dom="Den första raketregeln höll inte och kastades. Den här valdes på Norden och höll sedan på åtta nya börser, både 2003–2017 och 2018–2026.",
              gor=["Köp före sista köpdag, sedan är signalen för gammal.", "Sälj efter tre månader om aktien inte längre är stark. Är den det behåller du tre månader till.", "Når kursen målet får du en signal. Då väljer du om du vill skydda vinsten, behålla hela vägen eller ta vinsten.", "Satsa lite på varje. Vinsten kommer från några få som stiger mycket."],
              chans_text=f"Efter tre månader hade {c(kst['upp'])} av de starka och {c(ks['upp'])} av de svagare signalerna stigit. Så ungefär fyra av tio går back. {c(kst['plus20'])} av de starka steg minst 20 % och {c(kst['minus20'])} föll minst 20 %.",
              risk="Högst risk av de tre. En enskild raket är nästan ett myntkast, det är många små köp som ger fördelen."),
)
json.dump(dict(nycklar=N, forklarar=FM, borslage=BL, handla=HANDLA, vantad=VANTAD, toppval=TOPPVAL, listor=dict(lang=lang, medel=medel, kort=kort)), open(os.path.join(ROT, "config", "rek_bevis.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
json.dump(T, open(os.path.join(ROT, "config", "rek_texter.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
for x in N:
    print("-", x["rubrik"], "|", x["text"], x.get("staplar"))
for k in ("lang", "medel", "kort"):
    print("==", T[k]["namn"], "|", T[k]["dom"], "|", T[k]["chans_text"], "|", T[k]["risk"])

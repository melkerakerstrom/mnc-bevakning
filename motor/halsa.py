"""Larm när något går fel: saknade kurser, bokföring som ligger efter, listor som inte räknats, körningar som uteblev.

bedom() ger en lista med varningar som läggs i senaste.json (appen visar dem överst på Idag) och i status.json (bara
id:n). notifiera() skickar en notis första gången en varning dyker upp en viss dag. Appen räknar dessutom själv ut om
datan är för gammal, eftersom en körning som aldrig startar inte kan larma om sig själv.
"""
import datetime as dt
from zoneinfo import ZoneInfo

NY = ZoneInfo("America/New_York")
SE = ZoneInfo("Europe/Stockholm")
VIKTIGA = ("SPY", "^GSPC", "^VIX")
MANGA = 25                     # så många aktier med hål innan övriga aktier larmar
NOTIS = {"hal", "bokforing", "reserv", "rek_saknas"}
FRAN_SKANNING = ("hal", "hal_ovriga", "kurser")      # kräver kurserna; behålls från senaste skanningen i registrera
MAN = ["jan", "feb", "mars", "april", "maj", "juni", "juli", "aug", "sep", "okt", "nov", "dec"]


def _dag(s):
    d = dt.date.fromisoformat(str(s)[:10])
    return f"{d.day} {MAN[d.month - 1]}"


def _dagar(lista):
    u = [_dag(x) for x in sorted({str(x)[:10] for x in lista})]
    return u[0] if len(u) == 1 else ", ".join(u[:-1]) + " och " + u[-1]


def bedom(M, now=None, rek_st=None, reserv=None):
    """Varningar för den här körningen. M = motorn (kor.Motor) efter skanna(). reserv = tid då en utebliven körning
    bokfördes i efterhand (registrera)."""
    now = now or dt.datetime.now(NY)
    ut = []
    agda = {p["ticker"] for n in M.st["nivaer"].values() for p in n.get("positioner", []) if p.get("del") == "aktie"}
    hal = getattr(M, "hal", None) or {}
    vik = {s: d for s, d in hal.items() if s in VIKTIGA or s in agda}
    if vik:
        namn = ", ".join(sorted(s.replace("^GSPC", "S&P 500").replace("^VIX", "VIX") for s in vik)[:4])
        ut.append(dict(id="hal", niva="fel", rubrik="Kursdata saknas",
                       text=f"Yahoo saknar {_dagar([d for v in vik.values() for d in v])} för {namn}. Bokföringen väntar tills dagen finns, så att inget säljs på fel kurs."))
    ovr = [s for s in hal if s not in vik]
    if len(ovr) >= MANGA:
        ut.append(dict(id="hal_ovriga", niva="varning", rubrik=f"Kursdata saknas för {len(ovr)} aktier",
                       text="Signalerna för de aktierna kan vara fel tills Yahoo har fyllt i dagen. Aktier du äger påverkas inte."))
    sista = M.senast_avslutad(now)
    vantar = getattr(M, "vantar", None) or {}
    from .kor import sessionstider
    efter = {k: n.get("senast_bokford") for k, n in M.st["nivaer"].items() if (n.get("senast_bokford") or "") < str(sista)}
    if efter and (sista < now.date() or now >= sessionstider(sista)[3] + dt.timedelta(minutes=60)):
        sb = min(v or "" for v in efter.values())
        orsak = next((v[1] for v in vantar.values()), None)
        ut.append(dict(id="bokforing", niva="fel", rubrik="Bokföringen ligger efter",
                       text=f"Senast bokförda dag är {_dag(sb) if sb else 'okänd'}, men {_dag(sista)} är slut. "
                            + (f"Kurser saknas ({orsak}). " if orsak else "")
                            + "Den tas igen automatiskt när kurserna finns."))
    up = getattr(M, "senaste_uppdatering", None)
    if up and up.get("total") and up["n"] < 0.8 * up["total"]:
        ut.append(dict(id="kurser", niva="varning", rubrik="Kurserna kommer inte fram",
                       text=f"Bara {up['n']} av {up['total']} aktier fick nya kurser i senaste skanningen. Beskeden kan bygga på äldre kurser."))
    if rek_st is not None:
        nu_se = now.astimezone(SE)
        if rek_st.get("fel"):
            ut.append(dict(id="rek_fel", niva="varning", rubrik="Rekommendationerna kunde inte räknas",
                           text=f"Listorna från {_dag(rek_st['senast']) if rek_st.get('senast') else 'förra gången'} står kvar. Ett nytt försök görs inom en timme."))
        elif nu_se.weekday() < 5 and (nu_se.hour, nu_se.minute) >= (21, 30) and rek_st.get("senast") != nu_se.date().isoformat():
            ut.append(dict(id="rek_saknas", niva="varning", rubrik="Dagens rekommendationer saknas",
                           text=f"Listorna från {_dag(rek_st['senast']) if rek_st.get('senast') else 'förra gången'} står kvar."))
    if reserv:
        ut.append(dict(id="reserv", niva="info", rubrik="Dagens körning kom inte igång",
                       text=f"GitHub startade inte bevakningen som planerat, så dagen bokfördes i efterhand kl. {reserv}. Inga order kunde visas i tid i dag."))
    return dict(ok=not any(v["niva"] == "fel" for v in ut), varningar=ut, kontrollerad=now.isoformat(timespec="seconds"),
                kurser_till=str(M.hist["SPY"].index[-1].date()) if getattr(M, "hist", None) and "SPY" in M.hist else None,
                bokford=min((n.get("senast_bokford") or "" for n in M.st["nivaer"].values()), default=None))


def notifiera(M, halsa, skicka):
    """Notis till alla som prenumererar, en gång per varning och dag."""
    idag = dt.datetime.now(SE).date().isoformat()
    sk = set(M.st.setdefault("notiser", {}).setdefault("skickade", []))
    n = 0
    for v in halsa.get("varningar", []):
        nyck = f"{idag}|halsa|{v['id']}"
        if v["id"] not in NOTIS or nyck in sk:
            continue
        for p in M.st.get("prenumeranter", []):
            n += bool(skicka(M, p, v["rubrik"], v["text"]))
        sk.add(nyck)
    M.st["notiser"]["skickade"] = sorted(sk)[-800:]
    return n

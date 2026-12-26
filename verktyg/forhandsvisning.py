"""Bygger en fristående förhandsvisning (en HTML-fil) med riktiga data: läget nu + ett simulerat beslutsläge."""
import base64, datetime as dt, json, os, re, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from motor import kor, risk
from motor.kor import Motor, NY
ROT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
M = Motor(os.path.join(ROT, "lokal", "tillstand.json"), os.path.join(ROT, "lokal", "ut"))
M.hamta(); M.uppdatera()
nu = M.skanna(); M.publicera(nu)
tid = sys.argv[1] if len(sys.argv) > 1 else None
sim = None
if tid:
    T = Motor(os.path.join(tempfile.mkdtemp(), "t.json"), tempfile.mkdtemp())
    T.mem, T.hist, T.spx_lang = M.mem, M.hist, M.spx_lang
    # valfritt: låtsas att en senare regelversion redan gäller (bara i förhandsvisningens simulering)
    gammal = risk.VERSIONER[-1]["fran"]
    if len(sys.argv) > 2:
        risk.VERSIONER[-1]["fran"] = sys.argv[2]
    sim = T.skanna(dt.datetime.fromisoformat(tid).replace(tzinfo=NY))
    risk.VERSIONER[-1]["fran"] = gammal
    sim["simulerad"] = True
    sim.pop("halsa", None)                       # en spelad dag har inga riktiga driftlarm
D = os.path.join(ROT, "docs")
html = open(os.path.join(D, "index.html"), encoding="utf-8").read()
css = open(os.path.join(D, "app.css"), encoding="utf-8").read()
js = open(os.path.join(D, "app.js"), encoding="utf-8").read()
def uri(p):
    b = open(os.path.join(D, p), "rb").read()
    typ = "image/svg+xml" if p.endswith(".svg") else "image/png"
    return f"data:{typ};base64," + base64.b64encode(b).decode()
for p in set(re.findall(r'(ikoner/[\w\-.]+\.(?:png|svg))', html + js)):
    html = html.replace(p, uri(p)); js = js.replace(p, uri(p))
html = html.replace('<link rel="stylesheet" href="app.css">', f"<style>{css}</style>")
html = re.sub(r'<link rel="(manifest|icon|apple-touch-icon)"[^>]*>\n', "", html)
data = json.dumps(nu, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
simj = json.dumps(sim, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") if sim else "null"
vaxel = """<div id="forhand" style="background:#0F1B2D;color:#fff;padding:10px 16px;font:14px/1.4 Inter,sans-serif;text-align:center">
Förhandsvisning med riktiga kurser.{SIMTXT} <button id="vx" style="margin-left:8px;border:0;border-radius:999px;padding:6px 12px;font-weight:700;background:#3BA9F5;color:#06233D">Visa beslutsläget 21:35</button></div>"""
tf = os.path.join(D, "testat", "testat.json")
testat = open(tf, encoding="utf-8").read().replace("</", "<\\/") if os.path.exists(tf) else "null"
ff = os.path.join(D, "mal", "ferrari.json")
ferrari = open(ff, encoding="utf-8").read().replace("</", "<\\/") if os.path.exists(ff) else "null"
rf = os.environ.get("MNC_REK_FIL") or os.path.join(ROT, "lokal", "rek.json")
rek = open(rf, encoding="utf-8").read().replace("</", "<\\/") if os.path.exists(rf) else "null"
af = os.path.join(D, "avgifter.json")
avg = open(af, encoding="utf-8").read().replace("</", "<\\/") if os.path.exists(af) else "null"
fcf = os.environ.get("MNC_FACIT_FIL") or os.path.join(ROT, "lokal", "facit.json")
facit = open(fcf, encoding="utf-8").read().replace("</", "<\\/") if os.path.exists(fcf) else "null"
boot = f"""<script>window.MNC_CONFIG={{}};window.MNC_NU={data};window.MNC_SIM={simj};window.MNC_DATA=window.MNC_NU;window.MNC_TESTAT={testat};window.MNC_FERRARI={ferrari};window.MNC_REK={rek};window.MNC_AVGIFTER={avg};window.MNC_FACIT={facit};</script>"""
html = html.replace('<script src="config.js"></script>', boot)
html = html.replace('<script src="app.js"></script>', f"<script>{js}</script>" + ("""<script>{const b=document.getElementById('vx');let s=false;
b.addEventListener('click',()=>{s=!s;window.MNC_DATA=s?window.MNC_SIM:window.MNC_NU;b.textContent=s?'Visa läget just nu':'Visa beslutsläget 21:35';
window.dispatchEvent(new Event('mnc-data'));});}</script>""" if sim else ""))
simtxt = f" Beslutsläget är {tid[:10]} spelat med regler {sim['regler']['version']}." if sim else ""
if sim: html = html.replace('<div id="app" class="dold">', vaxel.replace("{SIMTXT}", simtxt) + '\n<div id="app" class="dold">')
os.makedirs(os.path.join(ROT, "lokal", "forhand"), exist_ok=True)
open(os.path.join(ROT, "lokal", "forhand", "index.html"), "w", encoding="utf-8").write(html)
print("klar", len(html), "tecken; fas nu:", nu["fas"], "sim:", sim and sim["fas"], sim and {k: [x["t"] for x in v["kop"]] for k, v in sim["nivaer"].items()})

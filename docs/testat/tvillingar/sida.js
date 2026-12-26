{
const $ = (s, r = document) => r.querySelector(s), $$ = (s, r = document) => [...r.querySelectorAll(s)];
const tal = (x, n = 2, tecken = false) => x == null || !isFinite(x) ? "–" : ((x < 0 && +Math.abs(x).toFixed(n) > 0) ? "−" : tecken && +x.toFixed(n) > 0 ? "+" : "") + Math.abs(x).toFixed(n).replace(".", ",");
const pct = (x, n = 2) => tal(x, n, true) + "\u00a0%";
const dag = s => { const [a, m, d] = s.split("-"); return `${+d} ${["jan", "feb", "mars", "apr", "maj", "juni", "juli", "aug", "sep", "okt", "nov", "dec"][m - 1]} ${a}`; };
const NS = "http://www.w3.org/2000/svg";
const el = (n, a = {}, t) => { const e = document.createElementNS(NS, n); for (const k in a) e.setAttribute(k, a[k]); if (t != null) e.textContent = t; return e; };
const klass = x => x > 0.005 ? "upp" : x < -0.005 ? "ner" : "";

// ett diagram ritas om när bredden ändras
function dia(id, h, rita) {
  const box = $("#" + id), tips = document.createElement("div"); tips.className = "tips";
  const kor = () => { const w = box.clientWidth; if (!w) return; const H = typeof h === "function" ? h(w) : h; box.replaceChildren(tips); tips.style.opacity = 0; const s = el("svg", { viewBox: `0 0 ${w} ${H}`, height: H, role: "img" }); box.append(s); rita(s, w, H, visa); };
  const visa = (x, y, text) => { if (!text) { tips.style.opacity = 0; return; } tips.textContent = text; tips.style.opacity = 1; const b = box.clientWidth, t = tips.offsetWidth; tips.style.transform = `translate(${Math.max(0, Math.min(b - t, x - t / 2))}px,${Math.max(-4, y - tips.offsetHeight - 12)}px)`; };
  const ro = new ResizeObserver(kor); ro.observe(box); return kor;
}
const steg = (a, b, n) => { const r = (b - a) / n, p = 10 ** Math.floor(Math.log10(r)), s = [1, 2, 2.5, 5, 10].find(k => k * p >= r) * p, u = []; for (let v = Math.ceil(a / s - 1e-9) * s; v <= b + 1e-9; v += s) u.push(+v.toFixed(6)); return u; };
function yaxel(s, w, y, varden, m, f) { for (const v of varden) { s.append(el("line", { x1: m.l, x2: w - m.r, y1: y(v), y2: y(v), stroke: v === 0 ? "var(--axis)" : "var(--grid)" })); s.append(el("text", { x: m.l - 8, y: y(v) + 4, "text-anchor": "end" }, f(v))); } }
const vag = pts => { let d = "", ny = true; for (const p of pts) { if (!p) { ny = true; continue; } d += (ny ? "M" : "L") + p[0].toFixed(1) + " " + p[1].toFixed(1); ny = false; } return d; };
function peka(s, m, w, H, f) { const r = el("rect", { x: m.l, y: 0, width: Math.max(0, w - m.l - m.r), height: H, fill: "transparent" }); s.append(r); const g = e => { const b = s.getBoundingClientRect(); f(e.clientX - b.left, e.clientY - b.top); }; r.addEventListener("pointermove", g); r.addEventListener("pointerdown", g); r.addEventListener("pointerleave", () => f(null)); }

Promise.all(["data.json", "frihand.json"].map(f => LAS(f))).then(([D, FR]) => {
  D.arv = FR.arv;
  D.f22 = (() => { const r = D.ar2022.find(x => x[0] === "Fastigheter"); return { n: r[1], b: r[2] }; })();
  D.orron = Math.abs(Math.min(...D.affarer.filter(a => a[2] === "IPCO" && a[3] === "ORRON").map(a => a[6])));
  const K = D.kanslighet; D.ib = K["H1 | IBKR"]; D.iba = K["H1 | IBKR auktion"]; D.ibk = K["H1 utan Orrön | IBKR"].snitt / 100;
  D.t2 = D.borser.T2.ALLA[4].netto; D.ml26 = D.ml[2][3];
  const F = { pct: x => pct(x), p0: x => tal(x) + "\u00a0%", p1: x => tal(x, 1, true) + "\u00a0%", bp: x => pct(x / 100), bp0: x => tal(x / 100) + "\u00a0%", h0: x => tal(x, 0) + "\u00a0%", dag };
  for (const e of $$("[data-v]")) { const v = e.dataset.v.split(".").reduce((o, k) => o[k], D); e.textContent = e.dataset.f ? F[e.dataset.f](v) : v; }

  // I hjälten: summerad kurva med valbar kostnad
  const A = D.affarer.map(a => ({ in: a[0], ut: a[1], kop: a[2], bl: a[3], b: a[6], t: +new Date(a[1] + "T12:00") })), brytt = +new Date("2015-01-01T12:00"), t0 = +new Date("2001-01-02T12:00"), t1 = +new Date(D.meta.data_till + "T12:00");
  let kost = 0.65;
  const kap = dia("d-kapital", w => w < 560 ? 270 : 360, (s, w, H, visa) => {
    const m = { l: 50, r: 10, t: 26, b: 26 }; let c = 0; const p = [[t0, 0]]; for (const a of A) { c += .1 * (a.b - kost); p.push([a.t, c, a]); } p.push([t1, c]);
    const min = Math.min(-10, ...p.map(x => x[1])), max = Math.max(20, ...p.map(x => x[1])), x = t => m.l + (t - t0) / (t1 - t0) * (w - m.l - m.r), y = v => m.t + (max - v) / (max - min) * (H - m.t - m.b);
    s.append(el("rect", { x: x(brytt), y: m.t - 20, width: w - m.r - x(brytt), height: H - m.t - m.b + 20, fill: "var(--surface-2)" }));
    yaxel(s, w, y, steg(min, max, 5), m, v => tal(v, 0, true) + "\u00a0%");
    s.append(el("text", { x: m.l + 4, y: m.t - 6, class: "st" }, w < 520 ? "Utveckling" : "Utvecklingsår 2001–2014")); s.append(el("text", { x: x(brytt) + 8, y: m.t - 6, class: "st" }, w < 520 ? "Test" : "Orörda testår 2015–2026"));
    for (const ar of w < 520 ? [2005, 2010, 2015, 2020, 2025] : [2003, 2006, 2009, 2012, 2015, 2018, 2021, 2024]) s.append(el("text", { x: x(+new Date(ar + "-01-01T12:00")), y: H - 6, "text-anchor": "middle" }, ar));
    const f = p.filter(q => q[0] < brytt), e = [f[f.length - 1], ...p.filter(q => q[0] >= brytt)];
    for (const [g, k] of [[f, "--fore"], [e, "--efter"]]) s.append(el("path", { d: vag(g.map(q => [x(q[0]), y(q[1])])), fill: "none", stroke: `var(${k})`, "stroke-width": 2.4, "stroke-linejoin": "round" }));
    const pr = el("circle", { r: 5, fill: "var(--ink)", stroke: "var(--surface)", "stroke-width": 2, opacity: 0 }); s.append(pr);
    peka(s, m, w, H, px => { if (px == null) { pr.setAttribute("opacity", 0); return visa(); } let b = p[0]; for (const q of p) if (Math.abs(x(q[0]) - px) < Math.abs(x(b[0]) - px)) b = q; pr.setAttribute("cx", x(b[0])); pr.setAttribute("cy", y(b[1])); pr.setAttribute("opacity", 1); visa(x(b[0]), y(b[1]), `${dag(new Date(b[0]).toISOString().slice(0, 10))}\nSumma ${tal(b[1], 1, true)}\u00a0%` + (b[2] ? `\nKöpt ${b[2].kop}, blankad ${b[2].bl}\nAffären ${pct(b[2].b - kost)}` : "")); });
  });
  const snitt = (a, k) => a.reduce((s, x) => s + x.b - k, 0) / a.length, f = A.filter(a => a.in < "2015"), g = A.filter(a => a.in >= "2015");
  function hero() { $("#kost-ut").textContent = tal(kost) + "\u00a0%"; const u = [[snitt(f, kost), `per affär 2001–2014, ${f.length} affärer`], [snitt(g, kost), `per affär 2015–2026, ${g.length} affärer`], [snitt(g, 0), "är den högsta kostnad som ger noll 2015–2026"]]; $("#hero-siff").innerHTML = u.map(([v, t], i) => `<div><strong class="${i < 2 ? klass(v) : ""}">${i < 2 ? pct(v) : tal(v) + "\u00a0%"}</strong><span>${t}</span></div>`).join(""); kap(); }
  $("#kost").addEventListener("input", e => { kost = +e.target.value; hero(); }); hero();

  // II. krav
  $("#kravlista").innerHTML = [
    ["Vinst per affär efter kostnad, med statistisk säkerhet (t över 2)", `${pct(D.test.netto)}, t ${tal(D.test.t, 1)}`],
    ["Bättre när börsen är orolig än när den är lugn", `${pct(D.test.netto)} mot ${pct(D.test_lag.netto)}`],
    ["Bättre än 95 % av slumpvalda par från olika branscher", `${D.slump.battre} av ${D.slump.varden.length} slumpurval var bättre`],
    ["Vinst även om man handlar en dag för sent", pct(D.test_p1.netto)],
    ["Vinst även med dubbel spread och tredubbel blankningsränta", pct(D.test_stress.netto)],
    ["Fungerar på Helsingfors, Köpenhamn och Oslo (t över 2)", `${pct(D.norden.netto)}, t ${tal(D.norden.t, 1)}`],
    ["Portföljen har Sharpe över 0,5", `Sharpe ${tal(D.sharpe_test, 2)}`]].map(([a, b]) => `<li><span>${a}</span><span><b>${b}</b></span><em>Föll</em></li>`).join("");

  // I. två aktier på frihand
  const AK = FR.aktier, IX = Object.fromEntries(AK.map((a, i) => [a[0], i])), DG = FR.dagar, TID = DG.map(d => +new Date(d + "T12:00")), SISTA = DG.length - 1, filer = {}, minne = {};
  const kr = (x, tecken = false) => { const v = Math.round(x); return (v < 0 ? "−" : tecken && v > 0 ? "+" : "") + Math.abs(v).toLocaleString("sv-SE") + "\u00a0kr"; };
  const kurs = async i => minne[i] ??= Rakna.avkoda((await (filer[AK[i][3]] ??= LAS(`kurs${AK[i][3]}.json`)))[AK[i][0]]);
  const val = { kop: IX["SWED A"], bla: IX["SHB A"], kr: 50000, d: 20 }; let ar = 3, X = null, begard = 0;
  try { const s = JSON.parse(localStorage.getItem("tvilling-val")); if (s && IX[s.kop] != null && IX[s.bla] != null && s.kop !== s.bla) Object.assign(val, { kop: IX[s.kop], bla: IX[s.bla], kr: +s.kr || 50000, d: +s.d || 20 }); } catch (e) { }
  const spara = () => { try { localStorage.setItem("tvilling-val", JSON.stringify({ kop: AK[val.kop][0], bla: AK[val.bla][0], kr: val.kr, d: val.d })); } catch (e) { } };
  const etikett = i => AK[i][1] === AK[i][0] ? AK[i][0] : `${AK[i][1]} (${AK[i][0]})`, namn = i => AK[val.kop][1] === AK[val.bla][1] ? AK[i][0] : AK[i][1];
  $("#antal-aktier").textContent = AK.length; $("#vix-nu").textContent = `${tal(FR.vix_nu, 1)} den ${dag(FR.vix_dag)}`;
  const ordning = AK.map((_, i) => i).sort((a, b) => AK[a][1].localeCompare(AK[b][1], "sv"));

  function valjare(inp, lst, roll) {
    let traffar = [], mark = 0;
    const stang = () => { lst.hidden = true; inp.setAttribute("aria-expanded", false); inp.removeAttribute("aria-activedescendant"); inp.value = etikett(val[roll]); };
    const markera = n => { mark = n; [...lst.children].forEach((l, i) => l.setAttribute("aria-selected", i === n)); const l = lst.children[n]; if (l && traffar.length) { inp.setAttribute("aria-activedescendant", l.id); if (l.offsetTop < lst.scrollTop || l.offsetTop + l.offsetHeight > lst.scrollTop + lst.clientHeight) lst.scrollTop = l.offsetTop - 60; } };
    const tag = i => { const annan = roll === "kop" ? "bla" : "kop"; if (val[annan] === i) val[annan] = val[roll]; val[roll] = i; inp.blur(); stang(); nyttPar(); };
    const visa = q => {
      q = q.trim().toLowerCase(); traffar = ordning.filter(i => !q || (AK[i][0] + " " + AK[i][1]).toLowerCase().includes(q));
      if (q) traffar.sort((a, b) => (AK[b][1].toLowerCase().startsWith(q) || AK[b][0].toLowerCase().startsWith(q)) - (AK[a][1].toLowerCase().startsWith(q) || AK[a][0].toLowerCase().startsWith(q)));
      lst.replaceChildren(...(traffar.length ? traffar : [-1]).map((i, n) => { const l = document.createElement("li"); if (i < 0) { l.textContent = "Ingen aktie matchar."; return l; } const s = document.createElement("span"), m = document.createElement("small"); s.textContent = AK[i][1]; m.textContent = AK[i][0]; l.append(s, m); l.id = `${lst.id}-${n}`; l.setAttribute("role", "option"); l.onpointerdown = e => e.preventDefault(); l.onclick = () => tag(i); return l; }));
      lst.hidden = false; lst.scrollTop = 0; inp.setAttribute("aria-expanded", true); markera(0);
    };
    inp.onfocus = () => { inp.select(); visa(""); }; inp.oninput = () => visa(inp.value); inp.onblur = stang;
    inp.onkeydown = e => { if (lst.hidden) return; if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); markera(Math.max(0, Math.min(traffar.length - 1, mark + (e.key === "ArrowDown" ? 1 : -1)))); } else if (e.key === "Enter" && traffar.length) { e.preventDefault(); tag(traffar[mark]); } else if (e.key === "Escape") inp.blur(); };
    return stang;
  }
  const fyll = [valjare($("#f-kop"), $("#l-kop"), "kop"), valjare($("#f-bla"), $("#l-bla"), "bla")];
  $("#byt").onclick = () => { [val.kop, val.bla] = [val.bla, val.kop]; nyttPar(); };
  $("#f-kr").onchange = e => { val.kr = Math.max(1000, Math.min(1e7, +e.target.value.replace(/\D/g, "") || 50000)); belopp(); spara(); };
  $("#f-dgr").onchange = e => { val.d = Math.max(1, Math.min(365, Math.round(+e.target.value) || 20)); belopp(); spara(); };
  for (const id of ["r-kop", "r-bla"]) $("#" + id).oninput = () => utfall();

  async function nyttPar() {
    const nr = ++begard; fyll.forEach(f => f()); spara(); $("#lage").textContent = "Läser in kurserna…";
    let a, b; try { [a, b] = await Promise.all([kurs(val.kop), kurs(val.bla)]); } catch (e) { for (const k in filer) delete filer[k]; if (nr === begard) $("#lage").textContent = "Kurserna kunde inte läsas in. Välj aktien igen."; return; }
    if (nr !== begard) return;
    const g = Rakna.gap(b, a, SISTA); X = { a, b, z: g && isFinite(g.z) ? g.z : null, c: Rakna.samvariation(a, b), T: Rakna.simulera(a, b, DG) };
    laget(); belopp(); d1(); d2(); d3(); lista();
  }
  function laget() {
    const K = namn(val.kop), B = namn(val.bla), z = X.z, ko = AK[val.kop], bl = AK[val.bla], lugn = FR.vix_nu <= 20;
    $("#lage").textContent = z == null ? "Aktierna har för få kurser för att räkna ut gapet."
      : z >= 2 ? `${B} är ovanligt dyr jämfört med ${K} just nu. ${lugn ? `Gapet räcker för regeln, men börsen är för lugn (VIX ${tal(FR.vix_nu, 1)}, regeln krävde över 20).` : "Det är ett sådant läge som regeln handlade på."}`
      : z >= 1 ? `${B} är lite dyr jämfört med ${K}, men inte ovanligt mycket.`
      : z > -1 ? `Avståndet mellan ${K} och ${B} är normalt just nu.`
      : `${K} har dragit ifrån ${B}. Vill du köpa den som halkat efter ska du byta plats på dem.`;
    const slump = X.c == null ? null : FR.korr.filter(v => v < X.c).length, n = X.T.length, s = n ? X.T.reduce((q, t) => q + t.netto, 0) / n * 100 : null;
    const rutor = [[tal(X.c), X.c == null ? "för få kurser för att mäta hur de följs åt" : `följs åt, mer än ${Math.min(99, slump)} av 100 slumpvis valda par`, ""], [tal(z, 1, true), "gap nu, 0 är normalt och regeln agerade vid 2", ""], n >= 10 ? [pct(s), `per affär med regeln på just det här paret 2015–2026, ${n} affärer`, klass(s)] : ["–", `bara ${n} affärer 2015–2026, för få för att räkna ett snitt`, ""]];
    $("#f-siff").replaceChildren(...rutor.map(([v, tx, kl]) => { const d = document.createElement("div"), b = document.createElement("strong"), sp = document.createElement("span"); b.textContent = v; b.className = kl; sp.textContent = tx; d.append(b, sp); return d; }));
    const obs = []; if (ko[1] === bl[1]) obs.push("Det är två aktieslag i samma bolag, inte två olika bolag.");
    if (X.c != null && slump < 95) obs.push("De följer varandra för svagt för att kallas tvillingar. Gapet kan lika gärna fortsätta växa.");
    if (bl[6] == null) obs.push(`${B} saknas i Interactive Brokers lånefil. Det är osäkert om den går att blanka, och kostnaden räknar med 3 % per år.`); else if (bl[6] >= 3) obs.push(`${B} är dyr att låna: ${tal(bl[6], 1)} % per år.`);
    for (const [q, i] of [[ko, val.kop], [bl, val.bla]]) if (q[4] < 10) obs.push(`${namn(i)} handlas för ungefär ${tal(q[4], q[4] < 3 ? 1 : 0)} miljoner kronor per dag. Testet krävde minst 10, så räkna med högre kostnad.`);
    $("#f-obs").replaceChildren(...obs.map(o => { const l = document.createElement("li"); l.textContent = o; return l; }));
    $("#par-leg").replaceChildren(...[[val.kop, "--fore", "köpt"], [val.bla, "--efter", "blankad"]].map(([i, c, r]) => { const s = document.createElement("span"), m = document.createElement("i"); m.style.setProperty("--c", `var(${c})`); s.append(m, `${namn(i)}, ${r}`); return s; }));
    $("#hist-namn").textContent = `Regeln på ${K} och ${B}, 2015–2026`; $("#n-kop").textContent = `${K} (köpt)`; $("#n-bla").textContent = `${B} (blankad)`;
  }
  const kost2 = v => Rakna.kostnad(v, AK[val.kop], AK[val.bla], val.kr, val.d, FR.kost);
  const rad = (celler, kl = "") => { const r = document.createElement("tr"); r.className = kl; r.append(...celler.map(([t, k = "", h]) => { const c = document.createElement(h ? "th" : "td"); c.textContent = t; if (k) c.className = k; return c; })); return r; };
  function belopp() {
    $("#f-kr").value = val.kr.toLocaleString("sv-SE"); $("#f-dgr").value = val.d;
    const M = [["Interactive Brokers", kost2("ibkr")], ["Avanza", kost2("avanza")], ["Nordnet", kost2("nordnet")]];
    $("#t-kost").replaceChildren(rad([["", "", 1], ...M.map(m => [m[0], "", 1])]), ...[["Courtage", "courtage"], ["Spread", "spread"], ["Aktielån", "lan"]].map(([n, k]) => rad([[n], ...M.map(m => [kr(m[1][k])])])), rad([["Summa"], ...M.map(m => [kr(m[1].summa)])], "sum"));
    const saknas = [val.kop, val.bla].filter(i => AK[i][5] == null).map(namn);
    $("#kost-text").textContent = `Köpt och såld i båda aktierna, ${kr(val.kr)} i varje. Priser och låneavgifter från december 2026, och Avanzas villkor kommer från andra sajter än deras egen. Hos Interactive Brokers och Nordnet går det inte att blanka på ISK.${saknas.length ? ` Spreaden för ${saknas.join(" och ")} är uppskattad från omsättningen.` : ""}`;
    utfall(); historik();
  }
  function utfall() {
    const x = +$("#r-kop").value, y = +$("#r-bla").value, c = kost2("ibkr").summa, a = val.kr * x / 100, b = -val.kr * y / 100, s = a + b - c; $("#u-kop").textContent = tal(x, 1, true) + "\u00a0%"; $("#u-bla").textContent = tal(y, 1, true) + "\u00a0%";
    $("#utfall").replaceChildren(rad([["Den köpta"], [kr(a, true)]]), rad([["Den blankade"], [kr(b, true)]]), rad([["Kostnad, Interactive Brokers"], [kr(-c)]]), rad([["Resultat"], [kr(s, true), klass(s)]], "sum"));
    $("#utfall-text").textContent = `${namn(val.kop)} måste gå minst ${tal(c / val.kr * 100)} procentenheter bättre än ${namn(val.bla)} innan du tjänar något. Prova att låta båda falla: det är skillnaden mellan dem som räknas.`;
  }
  function historik() {
    if (!X) return; const O = X.T.filter(t => FR.vix[t.ti] === "1"), sn = T => T.length >= 5 ? T.reduce((q, t) => q + t.netto, 0) / T.length * 100 : null, vi = T => T.length ? tal(T.filter(t => t.netto > 0).length / T.length * 100, 0) + "\u00a0%" : "–";
    const r = (n, antal, plus, s, kl) => rad([[n], [antal.toLocaleString("sv-SE")], [plus, "dolj"], [s == null ? "–" : pct(s), s == null ? "" : klass(s)], [s == null ? "–" : kr(s / 100 * val.kr, true), s == null ? "" : klass(s)]], kl);
    $("#t-hist").replaceChildren(rad([["", "", 1], ["Affärer", "", 1], ["Med vinst", "dolj", 1], ["Per affär", "", 1], ["I kronor", "", 1]]), r("Paret, alla lägen", X.T.length, vi(X.T), sn(X.T)), r("Paret, orolig börs", O.length, vi(O), sn(O)), r("Alla par i det låsta testet", D.test.n, tal(D.test.traff, 0) + "\u00a0%", D.test.netto, "sum"));
  }

  const fonster = () => { const s = TID[SISTA] - ar * 365.25 * 864e5; let i = Math.max(DG.findIndex(d => d >= "2015"), TID.findIndex(v => v >= s)); while (i < SISTA && (isNaN(X.a.L[i]) || isNaN(X.b.L[i]))) i++; return i; };
  const tidsaxel = (s, i, x, H, w) => { const A0 = +DG[i].slice(0, 4), n = 2026 - A0; if (n <= 1) { for (let k = 0; k < 4; k++) { const j = Math.round(i + (SISTA - i) * (k + .3) / 4); s.append(el("text", { x: x(TID[j]), y: H - 5, "text-anchor": "middle" }, dag(DG[j]).replace(/^\d+ /, ""))); } return; } const st = Math.max(1, Math.ceil(n / (w < 480 ? 4 : 7))); for (let a = A0 + 1; a <= 2026; a += st) s.append(el("text", { x: x(+new Date(a + "-01-01T12:00")), y: H - 5, "text-anchor": "middle" }, a)); };
  const narmast = (px, i, m, w) => { const t = TID[i] + (px - m.l) / (w - m.l - m.r) * (TID[SISTA] - TID[i]); let q = Math.round(i + (px - m.l) / (w - m.l - m.r) * (SISTA - i)); q = Math.max(i, Math.min(SISTA, q)); while (q < SISTA && TID[q] < t) q++; while (q > i && TID[q] > t) q--; return q; };
  const d1 = dia("d-par", w => w < 480 ? 230 : 290, (s, w, H, visa) => {
    if (!X) return; const i = fonster(), m = { l: 48, r: 10, t: 10, b: 24 }, S = [X.a, X.b].map(k => Array.from(k.L.subarray(i), v => isNaN(v) ? null : 100 * Math.exp(v - k.L[i]))), al = S.flat().filter(v => v != null), lo = Math.min(...al), hi = Math.max(...al), x = t => m.l + (t - TID[i]) / (TID[SISTA] - TID[i]) * (w - m.l - m.r), y = v => m.t + (hi - v) / (hi - lo) * (H - m.t - m.b);
    yaxel(s, w, y, steg(lo, hi, 4), m, v => tal(v, 0)); tidsaxel(s, i, x, H, w);
    S.forEach((k, j) => s.append(el("path", { d: vag(k.map((v, q) => v == null ? null : [x(TID[i + q]), y(v)])), fill: "none", stroke: j ? "var(--efter)" : "var(--fore)", "stroke-width": 1.8, "stroke-linejoin": "round" })));
    const l = el("line", { y1: m.t, y2: H - m.b, stroke: "var(--axis)", opacity: 0 }); s.append(l);
    peka(s, m, w, H, px => { if (px == null) { l.setAttribute("opacity", 0); return visa(); } const q = narmast(px, i, m, w), P = x(TID[q]); l.setAttribute("x1", P); l.setAttribute("x2", P); l.setAttribute("opacity", 1); visa(P, 74, `${dag(DG[q])}\n${namn(val.kop)}: ${tal(S[0][q - i], 0)}\n${namn(val.bla)}: ${tal(S[1][q - i], 0)}`); });
  });
  const d2 = dia("d-gap", w => w < 480 ? 230 : 290, (s, w, H, visa) => {
    if (!X) return; const i = fonster(), m = { l: 48, r: 10, t: 10, b: 24 }, nn = X.b.L[i] - X.a.L[i], G = [];
    for (let t = i; t <= SISTA; t++) { const v = X.b.L[t] - X.a.L[t], g = Rakna.gap(X.b, X.a, t), p = q => 100 * (Math.exp(q - nn) - 1); G.push(isNaN(v) ? null : { v: p(v), lo: g && p(g.m - 2 * g.sd), hi: g && p(g.m + 2 * g.sd), z: g && g.z }); }
    const al = G.flatMap(g => g ? [g.v, g.lo, g.hi] : []).filter(v => v != null), lo = Math.min(...al), hi = Math.max(...al), x = t => m.l + (t - TID[i]) / (TID[SISTA] - TID[i]) * (w - m.l - m.r), y = v => m.t + (hi - v) / (hi - lo) * (H - m.t - m.b), B = G.map((g, q) => [g, x(TID[i + q])]).filter(([g]) => g && g.lo != null);
    if (B.length > 1) s.append(el("path", { d: vag([...B.map(([g, X0]) => [X0, y(g.hi)]), ...B.slice().reverse().map(([g, X0]) => [X0, y(g.lo)])]) + "Z", fill: "var(--brass)", opacity: .22 }));
    yaxel(s, w, y, steg(lo, hi, 4), m, v => tal(v, 0, true)); tidsaxel(s, i, x, H, w);
    s.append(el("path", { d: vag(G.map((g, q) => g && [x(TID[i + q]), y(g.v)])), fill: "none", stroke: "var(--ink)", "stroke-width": 1.7, "stroke-linejoin": "round" }));
    const l = el("line", { y1: m.t, y2: H - m.b, stroke: "var(--axis)", opacity: 0 }); s.append(l);
    peka(s, m, w, H, px => { if (px == null) { l.setAttribute("opacity", 0); return visa(); } const q = narmast(px, i, m, w), g = G[q - i], P = x(TID[q]); if (!g) return visa(); l.setAttribute("x1", P); l.setAttribute("x2", P); l.setAttribute("opacity", 1); visa(P, 60, `${dag(DG[q])}\nBlankad mot köpt ${tal(g.v, 1, true)}\u00a0%${g.z == null ? "" : `\nGap ${tal(g.z, 1, true)}`}`); });
  });
  const d3 = dia("d-hist", w => w < 560 ? 220 : 250, (s, w, H, visa) => {
    if (!X) return; const T = X.T, m = { l: 50, r: 8, t: 10, b: 26 }; if (!T.length) { s.append(el("text", { x: w / 2, y: H / 2, "text-anchor": "middle" }, "Gapet har aldrig nått 2 sedan 2015.")); return; }
    const v = T.map(t => t.netto * 100), lo = Math.min(-2, ...v), hi = Math.max(2, ...v), bw = Math.min(26, (w - m.l - m.r) / T.length), x = i => m.l + i * bw, y = q => m.t + (hi - q) / (hi - lo) * (H - m.t - m.b); yaxel(s, w, y, steg(lo, hi, 4), m, q => tal(q, 0, true) + "\u00a0%");
    let senast = -99; T.forEach((t, i) => { const h = Math.max(1.5, Math.abs(y(v[i]) - y(0))), a = DG[t.ti].slice(0, 4); s.append(el("rect", { x: x(i) + 1, width: Math.max(1.5, bw - 2), y: v[i] >= 0 ? y(0) - h : y(0), height: h, rx: Math.min(2, bw / 4), fill: v[i] >= 0 ? "var(--pos)" : "var(--neg)", "fill-opacity": FR.vix[t.ti] === "1" ? 1 : .42 })); if ((i === 0 || a !== DG[T[i - 1].ti].slice(0, 4)) && x(i) - senast > 40) { s.append(el("text", { x: x(i), y: H - 6 }, a)); senast = x(i); } });
    peka(s, m, w, H, px => { const i = px == null ? -1 : Math.floor((px - m.l) / bw), t = T[i]; if (!t) return visa(); const L = t.rikt > 0 ? [val.kop, val.bla] : [val.bla, val.kop]; visa(x(i) + bw / 2, Math.max(80, y(v[i])), `${dag(DG[t.ti])} till ${dag(DG[t.tu])}\nKöpt ${namn(L[0])}\nBlankad ${namn(L[1])}\n${pct(v[i])}, ${kr(t.netto * val.kr, true)}`); });
  });
  $("#spann").onclick = e => { const b = e.target.closest("button"); if (!b) return; ar = +b.dataset.ar; $$("#spann button").forEach(x => x.setAttribute("aria-pressed", x === b)); d1(); d2(); };

  // förslag: par som följs åt
  const P = D.par; $("#antal-par").textContent = P.length; let sort = ["c", -1];
  const br = [...new Set(P.map(p => p.g))].sort((a, b) => a.localeCompare(b, "sv")); $("#bransch").innerHTML = `<option value="">Alla branscher</option>` + br.map(b => `<option>${b}</option>`).join("");
  function lista() {
    const q = $("#sok").value.trim().toLowerCase(), b = $("#bransch").value, [k, r] = sort, valt = [val.kop, val.bla].map(i => AK[i][0]);
    const L = P.filter(p => (!b || p.g === b) && (!q || [p.a, p.b, p.an, p.bn].join(" ").toLowerCase().includes(q))).sort((x, y) => k === "a" ? r * x.a.localeCompare(y.a, "sv") : k === "z" ? r * (Math.abs(x.z) - Math.abs(y.z)) : r * ((x[k] ?? -99) - (y[k] ?? -99)));
    $("#parlista").replaceChildren(...L.map(p => {
      const tr = rad([[""], [tal(p.c)], [tal(Math.abs(p.z), 1)], [p.n >= 10 ? pct(p.netto) : "–", "dolj " + (p.n >= 10 ? klass(p.netto) : "")]]), bt = document.createElement("button"), sm = document.createElement("small");
      tr.setAttribute("aria-selected", valt.includes(p.a) && valt.includes(p.b)); bt.textContent = `${p.a} / ${p.b}`; sm.textContent = p.g; tr.cells[0].append(bt, sm);
      tr.onclick = () => { [val.kop, val.bla] = p.z > 0 ? [IX[p.b], IX[p.a]] : [IX[p.a], IX[p.b]]; nyttPar(); $("#frihand .valj").scrollIntoView({ block: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); }; return tr;
    }));
    if (!L.length) { const tr = rad([["Inget par matchar."]]); tr.cells[0].colSpan = 4; $("#parlista").append(tr); }
  }
  $("#sok").oninput = lista; $("#bransch").onchange = lista;
  $$("th button").forEach(b => b.onclick = () => { sort = [b.dataset.s, sort[0] === b.dataset.s ? -sort[1] : b.dataset.s === "a" ? 1 : -1]; lista(); });
  lista(); nyttPar();

  // III. kurvor och år
  dia("d-kurva", 300, (s, w, H, visa) => {
    const m = { l: 50, r: 62, t: 12, b: 38 }, E = Object.entries(D.kurva), N = 21, al = E.flatMap(e => e[1].slice(0, N)), lo = Math.min(-.6, ...al), hi = Math.max(...al), x = d => m.l + d / (N - 1) * (w - m.l - m.r), y = v => m.t + (hi - v) / (hi - lo) * (H - m.t - m.b);
    yaxel(s, w, y, steg(lo, hi, 5), m, v => tal(v, 1, true) + "\u00a0%"); for (const d of [0, 5, 10, 15, 20]) s.append(el("text", { x: x(d), y: H - 20, "text-anchor": "middle" }, d)); s.append(el("text", { x: (m.l + w - m.r) / 2, y: H - 3, "text-anchor": "middle" }, "Handelsdagar efter signalen"));
    const sl = E.map(([n, k]) => ({ n, v: y(k[N - 1]) })).sort((a, b) => a.v - b.v); for (let i = 1; i < sl.length; i++) if (sl[i].v - sl[i - 1].v < 16) sl[i].v = sl[i - 1].v + 16;
    E.forEach(([n, k], i) => { const c = i < 2 ? "--fore" : "--efter"; s.append(el("path", { d: vag(k.slice(0, N).map((v, d) => [x(d), y(v)])), fill: "none", stroke: `var(${c})`, "stroke-width": 2.4, "stroke-dasharray": i % 2 ? "" : "6 4", "stroke-linejoin": "round" })); s.append(el("text", { x: w - m.r + 7, y: sl.find(q => q.n === n).v + 4, class: "st" }, n)); });
    peka(s, m, w, H, px => { if (px == null) return visa(); const d = Math.max(0, Math.min(N - 1, Math.round((px - m.l) / (w - m.l - m.r) * (N - 1)))); visa(x(d), 90, `Dag ${d}\n` + E.map(([n, k]) => `${n}: ${pct(k[d])}`).join("\n")); });
  });
  dia("d-ar", 300, (s, w, H, visa) => {
    const m = { l: 50, r: 6, t: 12, b: 38 }, Y = D.ar.filter(a => a[1] >= 5), lo = Math.min(...Y.map(a => a[2])) * 1.05, hi = Math.max(...Y.map(a => a[2])) * 1.05, bw = (w - m.l - m.r) / 26, x = a => m.l + (a - 2001) * bw, y = v => m.t + (hi - v) / (hi - lo) * (H - m.t - m.b);
    yaxel(s, w, y, steg(lo, hi, 5), m, v => tal(v, 0, true) + "\u00a0%"); for (const a of [2002, 2006, 2010, 2014, 2018, 2022, 2026]) s.append(el("text", { x: x(a) + bw / 2, y: H - 20, "text-anchor": "middle" }, a));
    for (const [a, n, b] of Y) { const h = Math.abs(y(b) - y(0)); s.append(el("rect", { x: x(a) + 1, y: Math.min(y(0), y(b)), width: Math.max(2, bw - 2), height: Math.max(1, h), rx: Math.min(3, bw / 4), fill: a < 2015 ? "var(--fore)" : "var(--efter)" })); }
    s.append(el("line", { x1: m.l, x2: w - m.r, y1: y(D.test.kostnad), y2: y(D.test.kostnad), stroke: "var(--ink)", "stroke-dasharray": "5 4", "stroke-width": 1.4 }));
    peka(s, m, w, H, px => { if (px == null) return visa(); const a = 2001 + Math.floor((px - m.l) / bw), r = D.ar.find(q => q[0] === a); visa(x(a) + bw / 2, 60, r ? `${a}: ${r[1]} affärer\nFöre kostnad ${pct(r[2])}\nEfter kostnad ${pct(r[3])}` : `${a}: inga affärer`); });
  });

  // IV. varianter
  dia("d-var", w => w < 560 ? 330 : 350, (s, w, H, visa) => {
    const m = { l: 50, r: 8, t: 14, b: 62 }, R = D.rutnat, lo = -1.6, hi = 2.6, kw = (w - m.l - m.r) / 4, rr = w < 560 ? 2 : 3.1, ds = 2 * rr + .8, y = v => m.t + (hi - Math.max(lo, Math.min(hi, v))) / (hi - lo) * (H - m.t - m.b), pr = [];
    yaxel(s, w, y, [-1, 0, 1, 2], m, v => tal(v, 0, true) + "\u00a0%");
    D.meta.eror.forEach((n, e) => {
      const mitt = m.l + kw * (e + .5), v = R.map((r, i) => ({ i, v: r.e[e][2], n: r.e[e][0], r })).filter(q => q.v != null).sort((a, b) => a.v - b.v), plats = [];
      for (const q of v) { const Y = y(q.v), max = kw / 2 - 4; let X = mitt; for (let k = 0; k < 80; k++) { const dx = (k % 2 ? 1 : -1) * Math.ceil(k / 2) * ds / 2; if (Math.abs(dx) > max) break; X = mitt + dx; if (!plats.some(p => (p[0] - X) ** 2 + (p[1] - Y) ** 2 < ds * ds)) break; } plats.push([X, Y]); const last = q.r.met === "korr" && q.r.Lf === 250 && q.r.Lz === 60 && q.r.zin === 2 && q.r.vix; pr.push({ X, Y, q, n, last }); }
      s.append(el("text", { x: mitt, y: H - 40, "text-anchor": "middle", class: "st" }, n)); const plus = v.filter(q => q.v > 0).length / v.length * 100; s.append(el("text", { x: mitt, y: H - 22, "text-anchor": "middle" }, w < 560 ? `${tal(plus, 0)} % plus` : `${tal(plus, 0)} % går med vinst`));
    });
    for (const p of pr) s.append(el("circle", { cx: p.X, cy: p.Y, r: p.last ? rr + 2 : rr, fill: p.n < "2015" ? "var(--fore)" : "var(--efter)", "fill-opacity": p.last || p.q.r.e.every(z => z[2] > 0) ? 1 : .42, stroke: p.last ? "var(--ink)" : "none", "stroke-width": 2 }));
    const NM = { korr: "Samvariation", ssd: "Minst avstånd", adf: "Stationärt gap", alla: "Alla par" };
    peka(s, m, w, H, (px, py) => { if (px == null) return visa(); let b = null, bd = 260; for (const p of pr) { const d = (p.X - px) ** 2 + (p.Y - py) ** 2; if (d < bd) { bd = d; b = p; } } b ? visa(b.X, b.Y, `${NM[b.q.r.met]}, ${b.q.r.Lf} dagar\nFönster ${b.q.r.Lz}, gräns ${tal(b.q.r.zin, 1)}${b.q.r.vix ? ", VIX över 20" : ""}\n${pct(b.q.v)} per affär, ${b.q.n} st`) : visa(); });
  });
  const c5 = r => r.map(q => q.n >= 5 ? `<td class="${klass(q.netto)}">${pct(q.netto)}</td>` : "<td>–</td>").join("");
  const V3 = D.v3, grupper = [["Låsta regeln", [["Stockholm", D.stockholm], ["Tio europeiska", D.borser.V1.ALLA.slice(0, 4)], ["USA, S&amp;P 500", D.usa.eror], ["Coca-Cola och Pepsi", D.kopep]]], ["Version två, par med stationärt gap", [["Tio europeiska", D.borser.T2.ALLA.slice(0, 4)]]], ["Version tre, minst avstånd mellan kurserna", [["Stockholm", V3.sthlm], ["Tio europeiska", V3.eu], ["USA, S&amp;P 500", V3.us]]]];
  $("#t-borser").innerHTML = `<thead><tr><th>Börs</th>${D.meta.eror.map(e => `<th>${e}</th>`).join("")}<th>Affärer</th></tr></thead>` + grupper.map(([g, R]) => `<tbody><tr class="grp"><th colspan="6" scope="rowgroup">${g}</th></tr>` + R.map(([n, r]) => `<tr><td>${n}</td>${c5(r)}<td>${r.reduce((s, q) => s + q.n, 0).toLocaleString("sv-SE")}</td></tr>`).join("") + "</tbody>").join("");
}).catch(e => { const p = document.createElement("p"); p.textContent = "Siffrorna kunde inte läsas in. Ladda om sidan."; $("#svar").append(p); console.error(e); });
}

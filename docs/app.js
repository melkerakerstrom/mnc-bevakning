/* M.N.C. Bevakning – appen. Läser motorns krypterade data, visar köpläge och instruktioner per risknivå. */
{
const CFG = window.MNC_CONFIG || {};
const PREVIEW = !!window.MNC_DATA;
const LS = {
  get(k, d) { try { const v = localStorage.getItem('mnc.' + k); return v == null ? d : JSON.parse(v); } catch { return d; } },
  set(k, v) { try { localStorage.setItem('mnc.' + k, JSON.stringify(v)); } catch {} },
  del(k) { try { localStorage.removeItem('mnc.' + k); } catch {} },
};
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const ok = x => x != null && isFinite(x);
const nf = (x, d = 0) => ok(x) ? new Intl.NumberFormat('sv-SE', { minimumFractionDigits: d, maximumFractionDigits: d }).format(x) : '–';
const noll = (x, d) => Math.abs(x * 100) < 0.5 * 10 ** -d;
const pct = (x, d = 1, tecken = true) => !ok(x) ? '–' : noll(x, d) ? nf(0, d) + '\u00a0%' : (tecken && x > 0 ? '+' : '') + nf(x * 100, d) + '\u00a0%';
const usd = x => ok(x) ? nf(x, 2) + ' USD' : '–';
const kr = x => ok(x) ? nf(Math.round(x), 0) + ' kr' : '–';
const pil = x => !ok(x) || Math.abs(x) < 0.0005 ? '' : x > 0 ? '▲ ' : '▼ ';
const klass = x => !ok(x) || Math.abs(x) < 0.0005 ? '' : x > 0 ? 'upp' : 'ned';
const datumText = (s, opt = { weekday: 'long', day: 'numeric', month: 'long' }) => {
  if (!s) return '–';
  const [y, m, d] = s.split('-').map(Number);
  return new Intl.DateTimeFormat('sv-SE', opt).format(new Date(y, m - 1, d, 12));
};
const kortDatum = s => datumText(s, { day: 'numeric', month: 'short' });
const ROMAN = ['I', 'II', 'III', 'IV', 'V', 'VI', 'VII', 'VIII', 'IX', 'X'];

const LAGE = {
  kop: { namn: 'Köp nu', kort: 'Köp nu', ord: 'Köpsignal' },
  nara: { namn: 'Nära köp', kort: 'Nära köp', ord: 'Nära köp' },
  bevaka: { namn: 'Bevaka', kort: 'Bevaka', ord: 'Bevaka' },
  avvakta: { namn: 'Avvakta', kort: 'Avvakta', ord: 'Avvakta' },
};
const NIVAFARG = ['#1F9E89', '#6E8B2F', '#2A7FD4', '#B57A22', '#C2553A'];

const S = {
  data: null, niva: LS.get('niva', 3), kapital: LS.get('kapital', 100000), flik: 'idag', filter: LS.get('filter', 'alla'),
  sok: '', visa: 40, key: null, etag: null, senast: 0, laddar: false, live: {}, vniva: null, uv: {},
};
if (LS.get('stor', false)) document.documentElement.classList.add('stor');

/* ---------------------------------------------------------------- kryptering (samma som motorn) */
const b64 = { av: s => Uint8Array.from(atob(s), c => c.charCodeAt(0)), till: u => btoa(String.fromCharCode(...new Uint8Array(u))) };
const normKod = k => k.normalize('NFC').toLowerCase().replace(/[^\p{L}\p{N}]/gu, '');
async function hamtaNyckel(kod) {
  const bas = await crypto.subtle.importKey('raw', new TextEncoder().encode(normKod(kod)), 'PBKDF2', false, ['deriveKey']);
  return crypto.subtle.deriveKey({ name: 'PBKDF2', salt: b64.av(CFG.salt), iterations: 210000, hash: 'SHA-256' },
    bas, { name: 'AES-GCM', length: 256 }, true, ['encrypt', 'decrypt']);
}
async function sparadNyckel() {
  const r = LS.get('nyckel', null);
  if (!r) return null;
  return crypto.subtle.importKey('raw', b64.av(r), 'AES-GCM', true, ['encrypt', 'decrypt']);
}
async function strom(bytes, typ, comp) {
  const s = new Blob([bytes]).stream().pipeThrough(comp ? new CompressionStream(typ) : new DecompressionStream(typ));
  return new Uint8Array(await new Response(s).arrayBuffer());
}
async function dekryptera(blob, key) {
  const gz = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: b64.av(blob.iv) }, key, b64.av(blob.ct));
  return JSON.parse(new TextDecoder().decode(await strom(gz, 'gzip', false)));
}
async function kryptera(obj, key) {
  const gz = await strom(new TextEncoder().encode(JSON.stringify(obj)), 'gzip', true);
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, gz);
  return { v: 1, alg: 'A256GCM+gzip', iv: b64.till(iv), ct: b64.till(ct) };
}
async function sha16(s) {
  const h = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s));
  return [...new Uint8Array(h)].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 16);
}

/* ---------------------------------------------------------------- data */
const dataUrl = () => `https://api.github.com/repos/${CFG.owner}/${CFG.repo}/contents/${CFG.fil || 'senaste.json'}?ref=${CFG.branch || 'data'}`;
const rawUrl = () => `https://raw.githubusercontent.com/${CFG.owner}/${CFG.repo}/${CFG.branch || 'data'}/${CFG.fil || 'senaste.json'}`;

async function hamta(tyst) {
  if (PREVIEW) { visa(window.MNC_DATA); return true; }
  if (S.laddar) return false;
  S.laddar = true;
  try {
    let txt = null;
    try {
      const h = { Accept: 'application/vnd.github.raw' };
      if (S.etag) h['If-None-Match'] = S.etag;
      const r = await fetch(dataUrl(), { headers: h, cache: 'no-store' });
      if (r.status === 304) { S.senast = Date.now(); liveStatus(); return true; }
      if (!r.ok) throw new Error('api ' + r.status);
      S.etag = r.headers.get('ETag');
      txt = await r.text();
    } catch (e) {
      const r = await fetch(rawUrl() + '?t=' + Date.now(), { cache: 'no-store' });
      if (!r.ok) throw new Error('raw ' + r.status);
      txt = await r.text();
    }
    const blob = JSON.parse(txt);
    const data = blob.ct ? await dekryptera(blob, S.key) : blob;
    LS.set('cache', blob);
    S.senast = Date.now();
    visa(data);
    return true;
  } catch (e) {
    console.warn('kunde inte hämta', e);
    if (!tyst) liveStatus('fel');
    return false;
  } finally { S.laddar = false; }
}

/* ---------------------------------------------------------------- hjälp för nivå och storlek */
const nivaInfo = n => (S.data?.risk?.nivaer || []).find(x => x.niva === n) || { niva: n, namn: 'Nivå ' + n };
const TOM = { kop: [], salj: [], positioner: [], nav: [], affarer: [], spy: [], regelhistorik: [], rattelser: [], karna_hist: [] };
const nd = () => S.data?.nivaer?.[String(S.niva)] || TOM;
const vn = () => S.vniva || S.niva;                       // nivån som visas under Portföljer
const ndv = () => S.data?.nivaer?.[String(vn())] || TOM;
const bas = n => { const s = n.sammanfattning || {}; return s.nav ? s.nav / (1 + s.avkastning) : 100000; };
const avkSerie = n => { const b = bas(n); return (n.nav || []).map(([d, v]) => [d, v / b - 1]); };
const spySerie = n => { const b = bas(n); return (n.spy || []).map(([d, v]) => [d, v / b - 1]); };
function investerat(n) {
  const k = (n.karna_hist || []).slice(-1)[0];
  const mr = k ? k[2] : 0, ka = k ? k[1] : 0;
  return { aktier: mr, index: ka, kassa: 1 - mr - ka };
}
const usdsek = () => S.data?.marknad?.usdsek || 10;
function storlek(vikt, kurs, hav = 1) {
  const belopp = vikt * S.kapital;
  const antal = Math.floor(belopp / (kurs * usdsek()));
  return { belopp, antal, lan: hav > 1 ? belopp * (hav - 1) / hav : 0 };
}
const aktie = t => {
  const d = S.data; if (!d) return null;
  if (!d._idx) { d._idx = {}; d.aktier.forEach((r, i) => d._idx[r[0]] = i); d._k = {}; d.kolumner.forEach((k, i) => d._k[k] = i); }
  const r = d.aktier[d._idx[t]]; if (!r) return null;
  const o = {}; for (const k in d._k) o[k] = r[d._k[k]];
  const l = S.live[t]; if (l) Object.assign(o, l);
  // Varje nivå har en lägsta säkerhetspoäng (Motvikt 2.0). Signaler under den visas som Bevaka.
  o.lage_bas = o.lage; o.utanfor = false;
  if (poangKrav() > 0 && ok(o.sak) && o.sak < poangKrav() && (o.lage === 'kop' || o.lage === 'nara')) { o.lage = 'bevaka'; o.utanfor = true; }
  return o;
};
const poangKrav = (niva = S.niva) => nivaInfo(niva).min_poang || 0;
const sakKlass = p => p < 40 ? 'Svag' : p < 70 ? 'Normal' : p < 90 ? 'Stark' : 'Mycket stark';
const SAKFARG = { 'Svag': 'avvakta', 'Normal': 'bevaka', 'Stark': 'nara', 'Mycket stark': 'kop' };
/* Säkerhetspoäng 0–100 som siffra, stapel och klass (färgen följer klassen, texten står alltid med). */
function sakMatare(p, kl) {
  if (!ok(p)) return '–';
  const k = kl || sakKlass(p), f = kl ? REKSAK[kl] || 'behall' : SAKFARG[k];
  return `<span class="sak" role="img" aria-label="Säkerhetspoäng ${Math.round(p)} av 100, ${k.toLowerCase()}"><b class="num">${nf(p, 0)}</b><span class="sak-stapel" aria-hidden="true"><i style="width:${Math.max(4, Math.min(100, p)).toFixed(0)}%;background:var(--${f})"></i></span><span class="sak-k">${esc(k)}</span></span>`;
}
function antalLagen() {
  const d = S.data; if (!d) return {};
  const key = S.niva + '|' + d.skapad_unix + '|' + Object.keys(S.live).length;
  if (d._ant && d._ant.key === key) return d._ant;
  const a = { kop: 0, nara: 0, bevaka: 0, avvakta: 0, totalt: d.aktier.length, key };
  d.aktier.forEach(r => { a[aktie(r[0]).lage]++; });
  return (d._ant = a);
}
const matare = lage => `<span class="matare m-${lage}" aria-hidden="true"><i></i><i></i><i></i><i></i></span>`;
const chip = lage => `<span class="chip c-${lage}">${matare(lage).replace('matare', 'matare')} ${esc(LAGE[lage]?.namn || lage)}</span>`;

function spark(t, w = 96, h = 32) {
  const s = S.data?.serier?.[t]; if (!s || s.length < 3) return '';
  const mn = Math.min(...s), mx = Math.max(...s), sp = mx - mn || 1;
  const pts = s.map((v, i) => `${(i / (s.length - 1) * (w - 4) + 2).toFixed(1)},${(h - 3 - (v - mn) / sp * (h - 6)).toFixed(1)}`).join(' ');
  const farg = s[s.length - 1] >= s[0] ? 'var(--pos)' : 'var(--neg)';
  return `<svg class="spark" viewBox="0 0 ${w} ${h}" aria-hidden="true"><polyline points="${pts}" fill="none" stroke="${farg}" stroke-width="1.8" stroke-linejoin="round"/></svg>`;
}

/* ---------------------------------------------------------------- tid */
function nedrakning(d) {
  const t = d.tider, nu = d.simulerad ? d.skapad_unix : Date.now() / 1000, f = d.fas;
  const om = s => { const m = Math.max(0, Math.round((s - nu) / 60)); return m >= 90 ? `${Math.floor(m / 60)} h ${m % 60} min` : `${m} min`; };
  if (f === 'beslut') return `Lägg ordrar inom ${om(t.moc_unix)} (senast ${t.moc_se})`;
  if (f === 'oppen') return `Besked om ${om(t.beslut_unix)} (kl. ${t.beslut_se})`;
  if (f === 'fore') return `Börsen öppnar om ${om(t.oppnar_unix)} (kl. ${t.oppnar_se})`;
  if (f === 'stangning') return `Börsen stänger kl. ${t.stanger_se}`;
  if (f === 'efter') return `Nästa besked ${datumText(t.nasta, { weekday: 'long' })} kl. ${t.beslut_se}`;
  return `Nästa handelsdag: ${datumText(t.nasta)}`;
}
function liveStatus(fel) {
  const el = $('#live'); if (!el || !S.data) return;
  const d = S.data, alder = Date.now() / 1000 - d.skapad_unix, oppen = ['oppen', 'beslut', 'stangning'].includes(d.fas);
  const tid = new Date(d.skapad_unix * 1000).toLocaleTimeString('sv-SE', { hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Stockholm' });
  const sen = !PREVIEW && driftLage().some(v => v.id === 'gammal');
  el.className = 'live' + (fel || sen ? ' gammal' : oppen ? (alder < 600 ? ' pa' : ' gammal') : '');
  el.querySelector('span').textContent = PREVIEW ? `${d.simulerad ? 'Simulerat' : 'Förhandsvisning'} ${tid}` : fel ? `Offline · ${tid}` : sen ? `Försenad · ${tid}` : oppen ? `Live · ${tid}` : `Uppdaterad ${tid}`;
}

/* ---------------------------------------------------------------- vyer */
/* Utfällbar rad: rubriken (och ev. ett värde till höger) syns alltid, brödtexten fälls ut. Samma i hela appen. */
function las(sum, inner, o = {}) {
  return `<details class="utf${o.cls ? ' ' + o.cls : ''}"${o.open ? ' open' : ''}${o.id ? ` id="${o.id}"` : ''}><summary><span class="st">${sum}</span>${o.sv ? `<span class="sv">${o.sv}</span>` : ''}</summary><div class="utf-i">${inner}</div></details>`;
}
function sekHuvud(i, titel, hoger = '') {
  return `<div class="sek-h"><span class="rn">${ROMAN[i]}.</span><h2>${esc(titel)}</h2>${hoger ? `<span class="hoger">${hoger}</span>` : ''}</div>`;
}

function renderIdag() {
  const d = S.data, m = d.marknad, n = nd(), f = d.fas, niv = nivaInfo(S.niva);
  const handla = f === 'beslut' && (n.kop.length || n.salj.length);
  const prel = f === 'oppen';
  const karnaMal = n.karna?.mal ?? 0;
  let h = `<div class="hero ${handla ? 'handla' : ''}">
    <img class="guil" src="ikoner/mnc-ikon.svg" alt="" style="opacity:.06;border-radius:40px">
    <div class="datum">${esc(datumText(f === 'stangd' && d.tider.idag ? d.tider.idag : d.tider.datum))}${d.tider.halvdag && f !== 'stangd' ? ' · halvdag' : ''}</div>
    <h1>${esc(handla ? 'Dags att handla' : d.rubrik)}</h1>
    <p>${esc(d.text)}</p>
    <span class="nedrakning num" id="nedrakning">⏱ ${esc(nedrakning(d))}</span>
    <div class="lagen">
      <div class="lage-ruta"><div class="rubr">Marknadsläge</div>
        <div class="varde">${m.oro ? 'Orolig' : 'Lugn'}</div>
        <div class="under">VIX ${nf(m.vix_forra, 1)} i går${m.oro_imorgon != null ? ` · i morgon ${m.oro_imorgon ? 'orolig' : 'lugn'}` : ''}</div></div>
      <div class="lage-ruta"><div class="rubr">S&amp;P 500-fond</div>
        <div class="varde">${karnaMal > 0.005 ? pct(karnaMal, 0, false) : 'Ingen'}</div>
        <div class="under">${m.trend_upp ? 'Index över 200-dagarssnittet' : 'Index under 200-dagarssnittet'}</div></div>
    </div></div>`;
  h += driftRuta();
  h += minaIdag();

  // regelbyte: en ruta veckan före och veckan efter
  const vers = d.regler?.versioner || [], nyv = vers[vers.length - 1];
  if (vers.length > 1 && nyv) {
    // dagar kvar räknat från nu (svensk tid), inte från handelsdagen som visas
    const nu = new Date(d.simulerad ? d.skapad_unix * 1000 : Date.now());
    const idag = new Date(nu.toLocaleDateString('sv-SE', { timeZone: 'Europe/Stockholm' }) + 'T12:00:00');
    const dgr = Math.round((new Date(nyv.fran + 'T12:00:00') - idag) / 864e5);
    if (dgr >= -7 && dgr <= 7) h += `<div class="grupp regelruta">${las(`${dgr > 0 ? 'Nya regler från ' : 'Nya regler sedan '}${esc(datumText(nyv.fran, { weekday: 'long', day: 'numeric', month: 'long' }))}`,
      `<p><b>${esc(nyv.namn)}.</b> Varje köp får en säkerhetspoäng 0–100, högst poäng köps först och bra affärer köps större. Nivå 3 kan låna upp till 150 % investerat. Det som redan är bokfört står kvar som det blev.</p>`)}</div>`;
  }

  // att göra
  const kort = [];
  n.salj.forEach(s => kort.push(saljKort(s, f)));
  n.kop.forEach(k => kort.push(kopKort(k, f)));
  let tom = '';
  if (!kort.length) {
    let rubr = 'Inget att göra just nu', txt = '';
    if (f === 'oppen') txt = m.oro ? `Inga köpsignaler än. Appen säger till kl. ${d.tider.beslut_se} om något dyker upp.` : 'Marknaden är lugn, så strategin köper inga aktier i dag.';
    else if (f === 'beslut') txt = m.oro ? 'Inga aktier har köpsignal vid den här tiden. Inget behöver göras i dag.' : 'Lugn marknad: inga köp i dag.';
    else if (f === 'efter') txt = 'Dagens affärer är bokförda. Se Portfölj för vad modellen äger.';
    else txt = `Nästa besked kommer kl. ${d.tider.beslut_se} på handelsdagen.`;
    tom = `<div class="kort tomt"><b>${esc(rubr)}</b>${esc(txt)}</div>`;
  }
  const hoger = prel && kort.length ? '<span class="prov">PRELIMINÄRT</span>' : (n.last ? 'Låst ' + esc(d.tider.beslut_se) : '');
  h += `<div class="sek">${sekHuvud(0, 'Att göra i dag', hoger)}${prel && kort.length ? `<div class="info">Så här ser det ut om stängningen blir som nu. Besluten låses kl. ${esc(d.tider.beslut_se)}; vänta med att lägga order tills dess.</div>` : ''}${kort.join('') || tom}</div>`;

  // kärnan
  if (karnaMal > 0.005 || (n.karna?.nu ?? 0) > 0.005) {
    const st = storlek(karnaMal, 1, 1);
    h += `<div class="kort" style="padding:16px"><b>S&amp;P 500-fond (UCITS-ETF)</b><br>
      Håll ${pct(karnaMal, 0, false)} av kapitalet i en S&amp;P 500-fond, ungefär ${kr(st.belopp)}. Justera dagen efter en ändring; det behöver inte göras vid stängningen.</div>`;
  }

  // nära köp
  const nara = d.aktier.map(r => aktie(r[0])).filter(a => a.lage === 'nara' || (a.lage === 'kop' && !n.kop.some(k => k.t === a.t))).slice(0, 6);
  if (nara.length && m.oro) {
    h += `<div class="sek">${sekHuvud(1, 'Nära köp', `${antalLagen().nara} aktier`)}<ul class="lista">${nara.map(radAktie).join('')}</ul>
      <button class="fler" data-ga="aktier" data-filter="nara">Visa alla nära köp</button></div>`;
  }

  // portfölj kort
  const sam = n.sammanfattning || {};
  const varde = S.kapital * (n.nav_nu / (sam.nav ? sam.nav / (1 + sam.avkastning) : 100000));
  h += `<div class="sek">${sekHuvud(nara.length && m.oro ? 2 : 1, 'Din portfölj', `Nivå ${S.niva} · ${esc(niv.namn)}`)}
    <div class="kort nav-kort"><div class="liten">Modellportföljen räknad på ditt kapital</div>
    <div class="stor num">${kr(varde)}</div>
    <div class="${klass(sam.avkastning)}">${pil(sam.avkastning)}${pct(sam.avkastning, 2)} sedan start ${esc(kortDatum(S.data.nivaer[String(S.niva)]?.nav?.[0]?.[0]))}</div>
    <div class="liten" style="margin-top:6px">${n.positioner.length} aktier i portföljen · ${n.lediga} lediga platser</div>
    <button class="fler" data-ga="portfolj">Öppna portföljen</button></div></div>`;
  $('#v-idag').innerHTML = h;
  const antal = n.kop.length + n.salj.length;
  $('#prick-idag').textContent = antal; $('#prick-idag').classList.toggle('dold', !(antal && ['oppen', 'beslut'].includes(f)));
}

function kopKort(k, f) {
  const a = aktie(k.t) || {}, kurs = a.pris ?? k.kurs, st = storlek(k.vikt, kurs, k.havstang);
  const prel = f === 'oppen', v2 = ok(k.sak), ks = k.klass_stats;
  const stopTxt = k.stop ? `${usd(k.stop)}<small>${pct(k.stop / kurs - 1, 1)} · ${stopForklaring()}</small>` : 'Ingen<small>Strategin säljer på regel i stället</small>';
  const lanKr = v2 && ok(k.lan) && k.lan > 0.005 ? k.lan * S.kapital : 0;
  const hav = v2
    ? (lanKr ? `Ja, lån ca ${kr(lanKr)}<small>Efter köpet är ${pct(1 + k.lan, 0, false)} av kapitalet investerat (aktier och indexfond). Lånet tas hos mäklaren och kostar ränta.</small>`
      : k.faktor > 1.005 ? `Tyngre köp, inget lån<small>Större köp än vanligt i stället för lån.${(nivaInfo(S.niva).brutto_tak || 1) > 1 ? ' Lån behövs först när mer än kapitalet är investerat.' : ' Bara nivå 3 lånar.'}</small>` : 'Nej<small>Köp för egna pengar</small>')
    : (k.havstang > 1.001 ? `Ja, ${nf(k.havstang, 2)}×<small>Låna ca ${kr(st.lan)} av beloppet</small>` : 'Nej<small>Köp för egna pengar</small>');
  const tak = v2 && ok(k.bas_vikt) && k.vikt < k.bas_vikt * k.faktor - 1e-4;
  const storl = !v2 ? '' : `<div><dt>Storlek</dt><dd class="num">${pct(k.vikt, 1, false)} av kapitalet<small>${
    Math.abs(k.faktor - 1) < 0.005 ? 'Vanlig storlek på din nivå' : `${nf(k.faktor, 2)}× vanlig storlek (${pct(k.bas_vikt, 1, false)}) för att säkerheten är ${k.faktor > 1 ? 'hög' : 'låg'}`}${tak ? '. Mindre än så eftersom taket för hur mycket som får vara investerat är nått.' : ''}</small></dd></div>`;
  const sak = !v2 ? '' : `<div><dt>Säkerhet</dt><dd>${sakMatare(k.sak)}<small>${ks ? `Affärer med ${esc(k.sak_klass.toLowerCase())} säkerhet på din nivå vann ${pct(ks.traff, 0, false)} av gångerna 2015–2026, snitt ${pct(ks.snitt, 1)} per affär.` : ''}</small></dd></div>`;
  return `<article class="kort affar"><div class="huvud">
      <span class="etikett ${prel ? 'prel' : ''}">KÖP</span>
      <div><h3>${esc(k.namn)} <span class="tk">${esc(k.t)}</span></h3>
      <div class="liten">${prel ? 'Preliminärt, om stängningen blir som nu' : `Stängningsorder före ${esc(S.data.tider.moc_se)}`}</div></div></div>
    <div class="storsiffror">
      <div><b class="num">${st.antal > 0 ? nf(st.antal) : '–'}</b><span>${st.antal > 0 ? 'aktier att köpa' : 'kapitalet räcker inte till en aktie'}</span></div>
      <div><b class="num">${kr(st.belopp)}</b><span>${pct(k.vikt, 1, false)} av kapitalet</span></div>
    </div>
    <dl class="rader">
      ${sak}
      <div><dt>Kurs nu</dt><dd class="num">${usd(kurs)}</dd></div>
      ${storl}
      <div><dt>Take profit</dt><dd class="num">Stängning över ${usd(k.tp)}<small>${ok(k.riktkurs) ? `Typisk affär säljs runt ${usd(k.riktkurs)} (${pct(k.mal_pct, 1)}) efter ${nf(k.mal_dagar, 0)} dagar` : `Vanlig vinst ${pct(k.mal_pct, 1)} (median, backtest)`}</small></dd></div>
      <div><dt>Stop loss</dt><dd class="num">${stopTxt}</dd></div>
      <div><dt>Hävstång</dt><dd>${hav}</dd></div>
      ${avgTextMotvikt(k.t, st.belopp, kurs)}
      <div><dt>Sälj senast</dt><dd>${esc(datumText(k.salj_senast, { weekday: 'short', day: 'numeric', month: 'short' }))}<small>Efter 10 handelsdagar</small></dd></div>
      ${v2 ? '' : `<div><dt>Vinstchans</dt><dd class="num">${pct(k.vinstchans, 0, false)}<small>Snitt ${pct(k.snitt, 2)} per affär på din nivå, 2015–2026</small></dd></div>`}
    </dl>
    <details class="mer"><summary>Så lägger du ordern</summary><ol class="steg">
      <li>Öppna Interactive Brokers och sök på <b>${esc(k.t)}</b>.</li>
      <li>Tryck <b>Köp</b> och skriv antal <b>${st.antal > 0 ? nf(st.antal) : '–'}</b>.</li>
      <li>Välj ordertyp <b>MOC</b> (Market on Close, köp till stängningskursen).</li>
      <li>Skicka ordern före <b>${esc(S.data.tider.moc_se)}</b>.</li>
      ${k.stop ? `<li>${stopSteg(k.stop)}</li>` : ''}
      ${lanKr ? `<li>Kontot behöver kunna låna (marginalkonto). Appen räknar med lån för ca <b>${kr(lanKr)}</b>.</li>` : ''}
      <li>Appen säger till när det är dags att sälja.</li></ol></details></article>`;
}
const stopBasis = () => (nivaInfo(S.niva).stop || {}).basis || 'stangning';
const stopForklaring = () => stopBasis() === 'intradag' ? 'stop-order hos mäklaren' : 'om stängningen är på eller under';
const stopSteg = s => stopBasis() === 'intradag'
  ? `Lägg direkt efter köpet en <b>stop-order</b> (sälj) på <b>${usd(s)}</b>.`
  : `Ingen stop-order behövs. Om aktien någon dag <b>stänger på eller under ${usd(s)}</b> säger appen till, och du säljer på stängningen (MOC).`;

function saljKort(s, f) {
  const p = nd().positioner.find(x => x.t === s.t) || {};
  const a = aktie(s.t) || {};
  const antal = p.vikt && p.in_kurs ? Math.floor(p.vikt * S.kapital / (p.in_kurs * usdsek())) : null;
  const avk = (a.pris ?? p.pris) / p.in_kurs - 1;
  const prel = f === 'oppen';
  return `<article class="kort affar salj"><div class="huvud">
      <span class="etikett salj ${prel ? 'prel' : ''}">SÄLJ</span>
      <div><h3>${esc(s.namn)} <span class="tk">${esc(s.t)}</span></h3>
      <div class="liten">${prel ? 'Preliminärt, om stängningen blir som nu' : `Stängningsorder före ${esc(S.data.tider.moc_se)}`}</div></div></div>
    <div class="storsiffror">
      <div><b class="num">${antal ? nf(antal) : 'Alla'}</b><span>aktier, sälj hela innehavet</span></div>
      <div><b class="num ${klass(avk)}">${pil(avk)}${pct(avk, 1)}</b><span>sedan köpet ${esc(kortDatum(p.in_datum))}</span></div>
    </div>
    <dl class="rader"><div><dt>Orsak</dt><dd>${esc(orsakText(s.orsak))}</dd></div>
      <div><dt>Kurs nu</dt><dd class="num">${usd(a.pris ?? p.pris)}</dd></div>
      ${(() => { const b = antal ? antal * (a.pris ?? p.pris) * usdsek() : (p.vikt || 0) * S.kapital * (1 + (avk || 0)), f = avgift(s.t, b, { salj: true, pris: a.pris ?? p.pris }); return f ? `<div><dt>Avgift</dt><dd class="num">ca ${kr(f.totalt)}<small>Hos ${esc(mkNamn())}, ${pct(f.andel, 2, false)} av försäljningen</small></dd></div>` : ''; })()}</dl>
    <details class="mer"><summary>Så lägger du ordern</summary><ol class="steg">
      <li>Öppna Interactive Brokers och sök på <b>${esc(s.t)}</b>.</li>
      <li>Tryck <b>Sälj</b> och välj hela innehavet${antal ? ` (${nf(antal)} aktier)` : ''}.</li>
      <li>Ordertyp <b>MOC</b>, skicka före <b>${esc(S.data.tider.moc_se)}</b>.</li></ol></details></article>`;
}
const orsakText = o => ({ 'målet nått': 'Take profit: kursen är över gårdagens högsta', 'stop loss': 'Stop loss: kursen har fallit under stoppnivån', 'tidsgräns 10 dagar': 'Tidsgräns: 10 handelsdagar har gått' }[o] || o);

function radAktie(a) {
  if (!a) return '';
  const lage = a.lage;
  let under = '';
  const vald = nd().kop.some(k => k.t === a.t), ager = nd().positioner.some(p => p.t === a.t);
  const sk = ok(a.sak) ? ` · säkerhet ${nf(a.sak, 0)}` : '';
  if (lage === 'kop') under = 'Signal' + sk + (ager ? ' · modellen äger redan' : vald ? ' · i dagens köp' : ` · reserv, högst ${nivaInfo(S.niva).max_nya_per_dag || 2} köp per dag`);
  else if (a.utanfor) under = (a.lage_bas === 'kop' ? 'Signal' : 'Nära köp') + `${sk}, din nivå kräver ${poangKrav()}`;
  else if (a.trigger) under = `Köp om den stänger under ${usd(a.trigger)} (${pct(-a.avst_pct, 1)})`;
  return `<li><button data-aktie="${esc(a.t)}">${matare(lage)}
    <span><span class="n1">${esc(a.namn)}</span><span class="n2">${esc(a.t)} · ${esc(under)}</span></span>
    <span class="h num"><span class="p">${nf(a.pris, 2)}</span><br><span class="${klass(a.chg)}" style="font-size:14px">${pil(a.chg)}${pct(a.chg, 1)}</span></span></button></li>`;
}

function renderKoplage() {
  const d = S.data, m = d.marknad;
  const ant = antalLagen();
  const knapp = (k, rub) => `<button data-filter="${k}" aria-pressed="${S.filter === k}"><span class="b" style="background:var(--${k})"></span>
    <span class="t">${rub}</span><span class="n num">${nf(ant[k])}</span></button>`;
  let lista = d.aktier.map(r => r[0]);
  if (S.filter !== 'alla') lista = lista.filter(t => aktie(t).lage === S.filter);
  if (S.sok) { const q = S.sok.toLowerCase(); lista = lista.filter(t => t.toLowerCase().includes(q) || (aktie(t).namn || '').toLowerCase().includes(q)); }
  const visas = lista.slice(0, S.visa);
  return `${sekHuvud(0, 'Köpläge just nu', `${nf(ant.totalt)} aktier i S&amp;P 500`)}
    ${!m.oro ? `<div class="info varning"><b>Lugn marknad.</b> Strategin köper bara när marknaden är orolig (VIX över 20 dagen innan). I dag visas därför ingen aktie som Köp nu.</div>` : ''}
    <div class="skala" role="group" aria-label="Filtrera på köpläge">${knapp('kop', 'Köp nu')}${knapp('nara', 'Nära köp')}${knapp('bevaka', 'Bevaka')}${knapp('avvakta', 'Avvakta')}</div>
    <input class="sok" id="sok" type="search" placeholder="Sök bolag eller ticker" value="${esc(S.sok)}" aria-label="Sök bolag">
    ${S.filter !== 'alla' ? `<p class="liten">Visar ${esc(LAGE[S.filter].namn.toLowerCase())}. <a href="#" data-filter="alla">Visa alla</a></p>` : ''}
    <ul class="lista">${visas.map(t => radAktie(aktie(t))).join('') || '<li class="tomt">Inga aktier här just nu.</li>'}</ul>
    ${lista.length > S.visa ? `<button class="fler" id="visa-fler">Visa fler (${nf(lista.length - S.visa)} till)</button>` : ''}
    <details class="kort mer" style="margin-top:16px"><summary>Vad betyder färgerna?</summary><div style="padding:0 16px 14px">
      <p>${chip('kop')} Signalen är tänd: aktien stänger på sitt lägsta på 10 dagar och nära dagens botten, i en orolig marknad. Modellen köper upp till ${nivaInfo(S.niva).max_nya_per_dag || 2} sådana per dag.</p>
      <p>Varje signal får en <b>säkerhetspoäng</b> från 0 till 100. Högst poäng köps först och bra affärer köps större.${poangKrav() ? ` På din nivå (${esc(nivaInfo(S.niva).namn)}) köps bara signaler med minst ${poangKrav()} poäng; övriga visas som Bevaka.` : ''}</p>
      <p>${chip('nara')} Under en halv normal dagsrörelse från köpnivån. Stänger aktien under triggerpriset blir det köp.</p>
      <p>${chip('bevaka')} Har fallit och närmar sig, men är längre bort.</p>
      <p>${chip('avvakta')} Ingen köpsignal i sikte. Röd betyder inte sälj, bara att vänta.</p></div></details>`;
}
/* Köpläge: Motvikts signaler, och Rekommendationer som undervy (Granskaren, motor/rekommendationer.py, data rek.json). */
function renderAktier() {
  hamtaRek();
  const har = !!S.rek?.listor?.length;
  $('#v-aktier').innerHTML = har ? vaxel('aktier') + (uv('aktier') === 'rekommendationer' ? renderRek() : renderKoplage()) : renderKoplage();
}
const rawFil = fil => `https://raw.githubusercontent.com/${CFG.owner}/${CFG.repo}/${CFG.branch || 'data'}/${fil}`;
const apiFil = fil => `https://api.github.com/repos/${CFG.owner}/${CFG.repo}/contents/${fil}?ref=${CFG.branch || 'data'}`;
async function hamtaRek() {
  if (PREVIEW) { if (S.rek === undefined) S.rek = window.MNC_REK ?? null; return; }
  if (S.rekLaddar || (S.rek !== undefined && Date.now() - (S.rekTid || 0) < 15 * 60e3) || !S.key) return;
  S.rekLaddar = true; const fore = JSON.stringify(S.rek?.skapad);
  try {
    let txt;
    try { const r = await fetch(rawFil('rek.json') + '?t=' + Date.now(), { cache: 'no-store' }); if (!r.ok) throw 0; txt = await r.text(); }
    catch { const r = await fetch(apiFil('rek.json'), { headers: { Accept: 'application/vnd.github.raw' }, cache: 'no-store' }); if (!r.ok) throw 0; txt = await r.text(); }
    const blob = JSON.parse(txt); S.rek = blob.ct ? await dekryptera(blob, S.key) : blob; LS.set('rekcache', blob);
  } catch {
    if (S.rek === undefined) { const c = LS.get('rekcache', null); try { S.rek = c ? (c.ct ? await dekryptera(c, S.key) : c) : null; } catch { S.rek = null; } }
  } finally { S.rekTid = Date.now(); S.rekLaddar = false; }
  if (S.data && JSON.stringify(S.rek?.skapad) !== fore && !document.activeElement?.matches?.('#v-aktier input')) renderAktier();
}
const REKBESLUT = { kop: ['kop', 'Köp'], vanta: ['bevaka', 'Vänta'], behall: ['behall', 'Behåll'], salj: ['salj', 'Sälj'], klar: ['behall', 'Klar'] };
// Granskaren 1.2: köpsignal (trigger) före köpet, säljläge efter köpet, säkerhet Hög/Medel/Låg.
const REKTRIG = { kop: ['kop', 'Köp nu'], nara: ['nara', 'Köporder'], vanta: ['bevaka', 'Vänta'], stangd: ['avvakta', 'För sent'] };
const REKSALJ = { behall: ['behall', 'Behåll'], snart: ['bevaka', 'Sälj snart'], salj: ['salj', 'Sälj'] };
const REKSAK = { 'Hög': 'kop', 'Medel': 'bevaka', 'Låg': 'avvakta' };
const VALNAMN = { SEK: 'kr', DKK: 'danska kr', NOK: 'norska kr', EUR: 'euro' };
const rekPris = (x, v) => ok(x) ? nf(x, x < 100 ? 2 : 0) + '\u00a0' + (VALNAMN[v] || v || '') : '–';
const rekAgd = a => !!(a.salj && REKSALJ[a.salj.lage]);
const rekChip = a => a.beslut === 'klar' ? REKBESLUT.klar : rekAgd(a) ? REKSALJ[a.salj.lage]
  : a.trigger && REKTRIG[a.trigger.lage] ? REKTRIG[a.trigger.lage] : REKBESLUT[a.beslut] || ['behall', a.beslut || ''];
const rekStampel = st => !st ? '' : `<span class="stampel ${{ gron: 'ok', gul: 'gul', rod: '' }[st.niva] ?? ''}">${esc(st.text)}</span>`;
const rekDag = (x, o = { day: 'numeric', month: 'short' }) => x ? esc(datumText(String(x).slice(0, 10), o)) : '–';
const rekLista = id => (S.rek?.listor || []).find(x => x.id === id);
const pctTal = (v, d = 1) => ok(v) ? (v > 0 ? '+' : '') + nf(v, d) + '\u00a0%' : '–';   // tal som redan är i procent

const VTID = { 'ett år': 'ett år', '6 månader': '6 mån', '3 månader': '3 mån' };
const stor = t => t.charAt(0).toUpperCase() + t.slice(1);
/* Avrundar delarna till tiondels procent så att de summerar exakt till det avrundade totalet (största rest). */
function delarTiondel(x) {
  const u = x.map(v => v * 1000), f = u.map(Math.floor), mal = Math.round(u.reduce((a, b) => a + b, 0));
  const ordn = u.map((v, i) => [v - f[i], i]).sort((a, b) => b[0] - a[0]);
  const rest = mal - f.reduce((a, b) => a + b, 0);
  for (let k = 0; k < rest; k++) f[ordn[k % f.length][1]]++;
  return { delar: f.map(v => v / 1000), summa: mal / 1000 };
}
const TIOORD = ['noll', 'en', 'två', 'tre', 'fyra', 'fem', 'sex', 'sju', 'åtta', 'nio', 'tio'];
function rekRad(L, a) {
  const [c, t] = rekChip(a), sk = a.sakerhet, tr = a.trigger, g = a.ingang || {};
  const n2 = rekAgd(a) ? a.salj.rubrik : a.beslut === 'klar' || !tr ? [a.kop_senast || a.beslut !== 'kop' ? a.rad : '', a.bors, a.bransch].filter(Boolean).join(' · ')
    : tr.lage === 'kop' && g.kop_senast ? `Köp senast ${datumText(g.kop_senast, { day: 'numeric', month: 'short' })} · högst ${rekPris(g.hogst, a.valuta)}` : tr.rubrik;
  const v = a.vantad, h = ok(a.avk) ? `<span class="${klass(a.avk)}">${pil(a.avk)}${pct(a.avk, 1)}</span><br><small>sedan köp</small>`
    : v?.visa ? `<span class="p">${esc(v.visa)}</span><br><small>på ${esc(VTID[v.tid] || v.tid || '')}</small>`
    : sk && ok(sk.poang) ? `<span class="p">${nf(sk.poang, 0)}</span><i class="msak" aria-hidden="true"><b style="width:${Math.max(4, Math.min(100, sk.poang)).toFixed(0)}%;background:var(--${REKSAK[sk.klass] || 'behall'})"></b></i><small>säkerhet</small>`
    : `<span class="p">${nf(a.styrka, 0)}</span><br><small>styrka</small>`;
  return `<li><button data-rek="${esc(L.id)}:${esc(a.s)}"><span class="chip c-${c}">${esc(t)}</span>
    <span><span class="n1">${esc(a.namn)}</span><span class="n2">${esc(n2 || '')}</span></span>
    <span class="h num">${h}</span></button></li>`;
}
function bevisGraf(b) {
  const A = b?.ar || []; if (!A.length) return '';
  const tva = A.some(x => ok(x.snitt)), W = 340, H = 150, PL = 30, PR = 4, PT = 8, PB = 18;
  const v = A.flatMap(x => [x.lista, x.snitt].filter(ok)), mn = Math.min(0, ...v), mx = Math.max(0, ...v);
  const Y = y => PT + (mx - y) / (mx - mn || 1) * (H - PT - PB), bw = (W - PL - PR) / A.length;
  const steg = [5, 10, 20, 25, 50].find(s => (mx - mn) / s <= 5) || 100;
  let ax = '';
  for (let t = Math.ceil(mn / steg) * steg; t <= mx; t += steg) ax += `<line x1="${PL}" x2="${W - PR}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--rule)" stroke-width="${t === 0 ? 1.5 : 1}"/><text x="${PL - 4}" y="${Y(t) + 4}" class="axel" text-anchor="end">${t}</text>`;
  const st = Math.ceil(A.length / 6);
  const g = A.map((x, i) => {
    const x0 = PL + i * bw, w = tva ? Math.max(2, bw / 2 - 1.5) : Math.max(3, bw - 3);
    const bar = (val, dx, f) => ok(val) ? `<rect x="${(x0 + dx).toFixed(1)}" y="${Math.min(Y(val), Y(0)).toFixed(1)}" width="${w.toFixed(1)}" height="${Math.max(1, Math.abs(Y(val) - Y(0))).toFixed(1)}" rx="1.5" fill="${f}"/>` : '';
    return `<g><title>${x.ar}: listan ${pctTal(x.lista)}${tva ? `, börsens snitt ${pctTal(x.snitt)}` : ''}</title><rect x="${x0}" y="${PT}" width="${bw}" height="${H - PT - PB}" fill="transparent"/>
      ${bar(x.lista, 1, 'var(--ink)')}${tva ? bar(x.snitt, w + 2, 'var(--behall)') : ''}
      ${i % st === 0 ? `<text x="${x0 + bw / 2}" y="${H - 4}" class="axel" text-anchor="middle">${x.ar}</text>` : ''}</g>`;
  }).join('');
  return `<figure class="kurva" style="margin:8px 0 0"><svg class="graf" viewBox="0 0 ${W} ${H}" style="aspect-ratio:${W}/${H};height:auto" role="img" aria-label="Listans resultat per år i provet">${ax}${g}</svg>
    <div class="expo-leg"><span><i style="background:var(--ink)"></i>Listan, % per år</span>${tva ? '<span><i style="background:var(--behall)"></i>Börsens snitt</span>' : ''}</div></figure>`;
}
function staplar(n) {
  const s = n.staplar || []; if (!s.length) return '';
  const W = 220, H = 50, m = Math.max(...s.map(Math.abs)) || 1, bw = W / s.length, Y0 = H / 2, et = n.etiketter || [];
  return `<div class="mini-staplar"><svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(n.enhet || '')}">
    <line x1="0" x2="${W}" y1="${Y0}" y2="${Y0}" stroke="var(--rule)"/>
    ${s.map((v, i) => `<rect x="${i * bw + 3}" y="${v >= 0 ? Y0 - v / m * (Y0 - 2) : Y0}" width="${bw - 6}" height="${Math.max(1, Math.abs(v) / m * (Y0 - 2))}" rx="2" fill="${n.neutral ? 'var(--behall)' : v >= 0 ? 'var(--pos)' : 'var(--neg)'}"><title>${pctTal(v)}</title></rect>`).join('')}
    </svg>${et.length === 2 ? `<div class="mini-et"><span>${esc(et[0])}</span><span>${esc(et[1])}</span></div>` : ''}</div>`;
}
function kalibrering(b, o = {}) {
  const K = (b?.kurva || []).filter(x => ok(x.forutsagt) && ok(x.utfall)); if (K.length < 3) return '';
  const W = 320, H = 200, PL = 34, PR = 10, PT = 10, PB = 30, mx = Math.ceil(Math.max(...K.flatMap(x => [x.forutsagt, x.utfall])) / 10) * 10;
  const X = v => PL + v / mx * (W - PL - PR), Y = v => PT + (1 - v / mx) * (H - PT - PB);
  let ax = '';
  for (let t = 0; t <= mx; t += 10) ax += `<line x1="${PL}" x2="${W - PR}" y1="${Y(t)}" y2="${Y(t)}" stroke="var(--rule)"/><text x="${PL - 5}" y="${Y(t) + 4}" class="axel" text-anchor="end">${t}</text>${t ? `<text x="${X(t)}" y="${H - PB + 14}" class="axel" text-anchor="middle">${t}</text>` : ''}`;
  const pts = K.map(x => `${X(x.forutsagt).toFixed(1)},${Y(x.utfall).toFixed(1)}`).join(' ');
  return `<figure class="kurva" style="margin:10px 0 0"><svg class="graf" viewBox="0 0 ${W} ${H}" style="aspect-ratio:${W}/${H};height:auto" role="img" aria-label="${o.aria || 'Förutsagd mot verklig andel som föll minst 20 procent'}">${ax}
    <line x1="${X(0)}" y1="${Y(0)}" x2="${X(mx)}" y2="${Y(mx)}" stroke="var(--muted)" stroke-width="1.5" stroke-dasharray="4 4"/>
    <text x="${X(mx * .45)}" y="${Y(mx * .45) + 15}" class="axel" text-anchor="middle" transform="rotate(${(-Math.atan((H - PT - PB) / (W - PL - PR)) * 180 / Math.PI).toFixed(1)} ${X(mx * .45)} ${Y(mx * .45) + 15})">helt rätt</text>
    <polyline points="${pts}" fill="none" stroke="var(--ink)" stroke-width="2" stroke-linejoin="round"/>
    ${K.map(x => `<g><title>Förutsagt ${nf(x.forutsagt, 0)} %, verkligt ${nf(x.utfall, 0)} %</title><circle cx="${X(x.forutsagt)}" cy="${Y(x.utfall)}" r="10" fill="transparent"/><circle cx="${X(x.forutsagt)}" cy="${Y(x.utfall)}" r="4" fill="var(--ink)" stroke="var(--surface)" stroke-width="2"/></g>`).join('')}
    <text x="${(PL + W - PR) / 2}" y="${H - 3}" class="axel" text-anchor="middle">${o.x || 'Förutsagt, % som föll minst 20 %'}</text></svg>
    <figcaption class="liten">${o.text || 'Lodrätt: hur många som verkligen föll minst 20 % inom sex månader. Prickarna ligger nära den streckade linjen, så betyget stämde.'}</figcaption></figure>`;
}
function rekVantadAvsnitt(V, L, i) {
  if (!V) return '';
  const b = V.bevis || {}, LL = b.listor || [], namn = id => L.find(x => x.id === id)?.namn || id, K = (b.kurva || []).filter(x => ok(x.forutsagt) && ok(x.utfall));
  const under = K.length && K.every(x => x.utfall < x.forutsagt), o = b.ordning || {};
  const prov = ok(b.krav) || LL.length ? las('Så höll det i provet', `${ok(b.krav) ? `<p>Räkningen låstes först och prövades sedan på åtta börser som inte användes när den togs fram. <b>${nf(b.klarade, 0)} av ${nf(b.krav, 0)} krav höll.</b></p>` : ''}
      ${LL.length ? `<table class="f-tab num"><thead><tr><th>Lista</th><th>Räknat</th><th>Blev</th><th>Inom spannet</th></tr></thead><tbody>${LL.map(x => `<tr><td>${esc(namn(x.lista))}</td><td>${pctTal(x.vantat, 0)}</td><td>${pctTal(x.utfall, 0)}</td><td>${nf(x.i_spannet, 0)}&nbsp;%</td></tr>`).join('')}</tbody></table>
        <p class="liten">Snitt per köp fram till säljdagen. Målet var att åtta av tio skulle hamna inom spannet.${ok(o.t) ? ` Att aktier med högre siffra gick bättre håller statistiskt (t-värde ${nf(o.t, 1)}), men skillnaden är liten.` : ''}</p>` : ''}
      ${K.length >= 3 ? `<p style="margin-bottom:0"><b>Stämmer chansen till förlust?</b></p>${kalibrering(b, { aria: 'Räknad mot verklig andel som slutade med förlust', x: 'Räknat, % som slutar med förlust',
        text: `Lodrätt: hur många som verkligen slutade med förlust. ${under ? 'Prickarna ligger under den streckade linjen, så det blev färre förluster än vi räknade med.' : 'Prickarna ligger nära den streckade linjen.'}` })}` : ''}`,
    { sv: ok(b.krav) ? `${nf(b.klarade, 0)} av ${nf(b.krav, 0)} krav` : '' }) : '';
  return `<div class="sek" id="rek-vantad">${sekHuvud(i, V.rubrik || 'Förväntad avkastning')}
    ${V.ingress ? `<p class="rek-intro">${esc(V.ingress)}</p>` : ''}
    <div class="grupp">${(V.punkter || []).map(([r, t]) => las(esc(r), `<p>${esc(t)}</p>`)).join('')}${prov}</div></div>`;
}
/* Bladets kort för räknad avkastning: siffran stort, spannet som stapel med noll markerad och chansen till förlust bredvid. Aldrig siffran ensam. */
function rekVantad(a) {
  const v = a.vantad; if (!v || ![v.snitt, v.lag, v.hog].every(ok)) return '';
  const agd = v.lage === 'agd' || v.lage === 'forlangd', nu = agd && ok(v.hittills) ? v.hittills : null;
  const lo = Math.min(v.lag, 0, nu ?? 0), hi = Math.max(v.hog, 0, nu ?? 0), pad = (hi - lo) * .03;
  const X = x => (x - lo + pad) / (hi - lo + 2 * pad) * 100, x0 = X(0);
  const fl = Math.max(0, Math.min(10, v.forlust_av_tio || 0)), d = v.delar || {}, t = v.av_10000 || {};
  const D = [['Börsen i stort', d.borsen], ['Listans mönster', d.listan], ['Bolagets siffror', d.bolag], ['Kursens styrka', d.styrka]].filter(([, x]) => ok(x)), R = delarTiondel(D.map(([, x]) => x));
  const pos = X(v.snitt), etik = pos < 14 ? ' v' : pos > 86 ? ' h' : '';
  return `<div class="kort rek-vantad">
    <div class="rv-top"><small>${agd ? 'Räknat vid köpet' : 'Räknat snitt'}, på ${esc(v.tid || '')}</small><b class="num">${esc(v.visa)}</b>
      ${nu !== null ? `<span>Hittills <b class="num ${klass(nu)}">${esc(v.hittills_visa || pct(nu, 0))}</b></span>` : ok(v.rang) && ok(v.av) && v.av > 1 ? `<span>Plats ${nf(v.rang, 0)} av ${nf(v.av, 0)} på listan</span>` : ''}</div>
    <div class="rv-stapel" role="img" aria-label="Åtta av tio hamnar mellan ${esc(pct(v.lag, 0))} och ${esc(pct(v.hog, 0))}. Räknat snitt ${esc(v.visa)}.${nu !== null ? ` Hittills ${esc(pct(nu, 0))}.` : ''}">
      <i class="rv-neg" style="left:${X(v.lag).toFixed(1)}%;width:${(x0 - X(v.lag)).toFixed(1)}%"></i><i class="rv-pos" style="left:${x0.toFixed(1)}%;width:${(X(v.hog) - x0).toFixed(1)}%"></i>
      <span class="rv-noll" style="left:${x0.toFixed(1)}%"><em>0</em></span>
      <span class="rv-snitt${etik}" style="left:${pos.toFixed(1)}%"><em>snitt</em></span>
      ${nu !== null ? `<span class="rv-nu" style="left:${X(nu).toFixed(1)}%"></span>` : ''}</div>
    <div class="rv-tal"><span><small>Går det dåligt</small><b class="num">${pct(v.lag, 0)}</b></span><span><small>8 av 10 hamnar här</small></span><span><small>Går det bra</small><b class="num">${pct(v.hog, 0)}</b></span></div>
    <p class="rv-forlust"><span class="rv-prickar" aria-hidden="true">${Array.from({ length: 10 }, (_, i) => `<i class="${i < fl ? 'f' : ''}"></i>`).join('')}</span><span>Ungefär <b>${TIOORD[fl]} av tio</b> slutar med förlust. Köp därför flera.</span></p>
    ${las('Så räknade vi', `<p>${esc(v.text || '')}</p>
      <dl class="rader" style="margin:0;padding:0">
        ${D.map(([n], i) => `<div><dt>${n}</dt><dd class="num">${pct(R.delar[i], 1)}</dd></div>`).join('')}
        <div class="rv-summa"><dt>Räknat snitt</dt><dd class="num">${pct(R.summa, 1)}</dd></div></dl>
      <p class="liten">Utdelning ingår. Avgifter är inte avdragna. Ett räknat snitt, inget mål och inget löfte.</p>`)}
    ${ok(t.median) ? las('Om du köper för 10 000 kr', `<dl class="rader" style="margin:0;padding:0">
        <div><dt>Går det dåligt</dt><dd class="num">${kr(t.lag)}</dd></div><div><dt>Mitten</dt><dd class="num">${kr(t.median)}</dd></div>
        <div><dt>Räknat snitt</dt><dd class="num">${kr(t.snitt)}</dd></div><div><dt>Går det bra</dt><dd class="num">${kr(t.hog)}</dd></div></dl>
      <p class="liten">Värdet på säljdagen, ${esc(v.tid || '')} efter köpet. Åtta av tio hamnar mellan det dåliga och det bra utfallet. Mitten är lägre än snittet eftersom några få stora vinster drar upp snittet.</p>`) : ''}
  </div>`;
}
const HANDLACHIP = { 'Köp nu': REKTRIG.kop, 'Lägg köporder': REKTRIG.nara, 'Vänta': REKTRIG.vanta };   // samma chip som i listorna
function rekHandla(H, i) {
  if (!H) return '';
  const b = H.bevis || {}, sk = b.sakerhet || [];
  const prov = ok(b.krav) || sk.length ? las('Så höll reglerna i provet', `<p>${esc(H.ingress || '')}</p>
      ${ok(b.krav) ? `<p>Köpzonen, köpordern, säljdagen, nödbromsen och säkerheten prövades på åtta börser som inte användes när reglerna togs fram. <b>${nf(b.klarade, 0)} av ${nf(b.krav, 0)} krav höll.</b></p>` : ''}
      ${sk.length ? `<p style="margin-bottom:0"><b>Stämmer säkerhetsbetyget?</b></p>${kalibrering(b)}
        <table class="f-tab num"><thead><tr><th>Säkerhet</th><th>Väntat ras</th><th>Verkligt</th><th>Köp</th></tr></thead><tbody>${sk.map(x => `<tr><td>${esc(x.klass)}</td><td>${nf(x.forutsagt, 0)} %</td><td>${nf(x.utfall, 0)} %</td><td>${nf(x.antal, 0)}</td></tr>`).join('')}</tbody></table>` : ''}`,
    { sv: ok(b.krav) ? `${nf(b.klarade, 0)} av ${nf(b.krav, 0)} krav` : '' }) : '';
  return `<div class="sek" id="rek-handla">${sekHuvud(i, H.rubrik || 'Så handlar du')}
    <div class="grupp rek-punkter">${(H.punkter || []).map(([r, t]) => las(HANDLACHIP[r] ? `<span class="chip c-${HANDLACHIP[r][0]}">${esc(HANDLACHIP[r][1])}</span>` : esc(r), `<p>${esc(t)}</p>`, { rad: true })).join('')}${prov}</div></div>`;
}
function rekVfacit(u) {
  if (!u) return '';
  return `<p><b>Räknad avkastning.</b> ${u.matta ? `${nf(u.matta)} köp har nått säljdagen. Vi räknade i snitt med ${pct(u.vantat, 0)} och det blev ${pct(u.utfall, 0)}. ${nf(Math.round(u.i_spannet * 10))} av tio hamnade inom spannet, målet är åtta.`
    : 'Rättas mot utfallet när de första köpen når sin säljdag.'}</p>`;
}
function rekAvsnitt(L, i) {
  const f = L.uppfoljning || {}, fc = f.facit || {}, paus = fc.status === 'under_plan';
  const facit = { for_tidigt: `För tidigt att säga. ${nf(fc.matta || 0)} av ${nf(fc.kravs || 0)} rekommendationer behöver vara klara innan listan kan jämföras med provet.`,
    enligt_plan: `Går som i provet: ${pct(fc.utfall, 1)} mot väntat ${pct(fc.forvantat, 1)}.`,
    under_plan: `Går klart sämre än i provet (${pct(fc.utfall, 1)} mot väntat ${pct(fc.forvantat, 1)}). Listan har pausat sig själv och rekommenderar inga nya köp.` }[fc.status] || '';
  const tr = L.tratt || [], bv = L.bortvalda || [];
  let h = `<div class="sek" id="rek-${esc(L.id)}">${sekHuvud(i, L.namn, esc(L.horisont || ''))}
    <div class="kort rek-regel"><div class="rek-regel-t">${rekStampel(L.stampel)}
      <p class="rek-ingress">${esc(L.ingress || '')}</p>
      ${L.risk ? `<p class="rek-risk"><b>Risk.</b> ${esc(L.risk)}</p>` : ''}</div>
      ${las('Om listan', `<p><b>Domen.</b> ${esc(L.dom || '')}</p><p><b>Chansen.</b> ${esc(L.chans_text || '')}</p>
        ${(L.gor || []).length ? `<p style="margin-bottom:4px"><b>Så gör du</b></p><ul class="rek-gor">${L.gor.map(g => `<li>${esc(g)}</li>`).join('')}</ul>` : ''}`)}</div>
    ${paus ? `<div class="info varning"><b>Listan har pausat sig själv.</b> ${esc(facit)}</div>` : ''}`;
  const V = (L.kop || []).map(a => a.vantad).filter(v => v?.visa && ok(v.forlust_av_tio)), fl = V.map(v => v.forlust_av_tio);
  const vlegend = V.length ? `<p class="liten rek-vlegend">Siffran till höger är ett räknat snitt på ${esc(V[0].tid)}, inget löfte. ${Math.min(...fl) === Math.max(...fl) ? `Ungefär ${TIOORD[fl[0]]}` : `${stor(TIOORD[Math.min(...fl)])} till ${TIOORD[Math.max(...fl)]}`} av tio slutar ändå med förlust, så köp flera.</p>` : '';
  h += (L.kop || []).length ? `<h3 class="rek-h">Att köpa <span>${nf(L.kop.length)} st · ${rekDag(L.uppdaterad)}</span></h3>${vlegend}<ul class="lista rek-lista">${L.kop.map(a => rekRad(L, a)).join('')}</ul>`
    : `<div class="kort tomt"><b>Inga köp just nu</b>${paus ? 'Listan är pausad.' : 'Regeln pekar inte ut någon ny aktie i dag.'}</div>`;
  if ((L.hall || []).length) h += `<h3 class="rek-h">Behåll <span>köpta tidigare, ${nf(L.hall.length)} st</span></h3><ul class="lista rek-lista">${L.hall.map(a => rekRad(L, a)).join('')}</ul>`;
  if ((L.klara || []).length) h += `<h3 class="rek-h">Klara <span>${nf(L.klara.length)} st</span></h3><ul class="lista rek-lista">${L.klara.map(a => rekRad(L, a)).join('')}</ul>`;
  h += `<div class="grupp">
    ${tr.length ? las('Så sållades det i dag', `<ol class="tratt">${tr.map(([s, n]) => `<li><span>${esc(s)}</span><i><b style="width:${Math.max(1.5, n / (tr[0][1] || 1) * 100).toFixed(1)}%"></b></i><b class="num">${nf(n)}</b></li>`).join('')}</ol>`, { sv: `${nf(tr[0][1])} till ${nf(tr.at(-1)[1])}` }) : ''}
    ${bv.length ? las('Bortvalda i sista steget', `<ul class="f-ann">${bv.map(b => `<li><span><b>${esc(b.namn)}</b><small>${esc(b.bors)} · ${esc(b.bransch || '')}</small><small>${esc(b.skal)}</small></span><span class="num">${ok(b.kurs) ? esc(nf(b.kurs, b.kurs < 100 ? 2 : 0)) + ' ' + esc(b.valuta || '') : ''}</span></li>`).join('')}</ul>`, { sv: nf(bv.length) }) : ''}
    ${L.bevis ? las('Så gick det i provet', `${bevisGraf(L.bevis)}
      ${(L.bevis.rader || []).length ? `<table class="f-tab num"><thead><tr>${(L.bevis.kolumner || []).map(k => `<th>${esc(k)}</th>`).join('')}</tr></thead><tbody>${L.bevis.rader.map(r => `<tr>${r.map(c => `<td>${esc(c)}</td>`).join('')}</tr>`).join('')}</tbody></table>` : ''}
      <p class="liten">${esc(L.bevis.enhet || '')}${ok(L.bevis.storsta_fall) ? ` Största fall: ${pctTal(L.bevis.storsta_fall)}.` : ''}</p>`) : ''}
    ${las('Uppföljning sedan start', `<p>${nf(f.antal || 0)} rekommendationer, ${nf(f.klara || 0)} klara${ok(f.avk) ? `, i snitt ${pct(f.avk, 1)} mot börsens ${pct(f.snitt, 1)}, ${nf(f.battre || 0)} bättre än snittet` : ''}. ${esc(facit)}</p>${rekVfacit(f.vantad)}`, { sv: f.antal ? `${nf(f.antal)} st` : 'ny' })}
  </div></div>`;
  return h;
}
/* Granskaren 1.6: börsens skick är en bakgrund. En diskret rad högst upp, ingen spärr, ingen varning och ingen notis när det byter. */
const BORSFARG = { stark: 'kop', pa_vag_upp: 'nara', svag: 'bevaka' };      // lugna färger: en bakgrund, ingen varning
const BORSG = { W: 340, H: 150, PL: 30, PR: 8, PT: 8, PB: 20 };
const borsNamn = o => o === 'Europa' ? 'Övriga Europa' : o || '';
function borsGraf(x, i) {
  const K = x.kurva || [], M = x.snitt200 || [], D = x.dagar || [], { W, H, PL, PR, PT, PB } = BORSG; if (K.length < 2) return '';
  const v = [...K, ...M].filter(ok); let mn = Math.min(...v), mx = Math.max(...v); const pad = (mx - mn) * 0.08 || 1; mn -= pad; mx += pad;
  const X = j => PL + j / (K.length - 1) * (W - PL - PR), Y = y => PT + (mx - y) / (mx - mn) * (H - PT - PB);
  const steg = [2, 5, 10, 20, 25, 50].find(t => (mx - mn) / t <= 4) || 100;
  let ax = '';
  for (let t = Math.ceil(mn / steg) * steg; t <= mx; t += steg) ax += `<line x1="${PL}" x2="${W - PR}" y1="${Y(t).toFixed(1)}" y2="${Y(t).toFixed(1)}" stroke="var(--rule)"/><text x="${PL - 4}" y="${(Y(t) + 4).toFixed(1)}" class="axel" text-anchor="end">${t}</text>`;
  const lin = (S_, attr) => `<polyline points="${S_.map((y, j) => ok(y) ? `${X(j).toFixed(1)},${Y(y).toFixed(1)}` : '').filter(Boolean).join(' ')}" fill="none" ${attr} stroke-linejoin="round" stroke-linecap="round"/>`;
  const xet = D.length > 1 ? [0, D.length - 1].map((j, k) => `<text x="${X(j)}" y="${H - 5}" class="axel" text-anchor="${k ? 'end' : 'start'}">${esc(kortDatum(D[j]))}</text>`).join('') : '';
  return `<figure class="kurva bors-graf" data-bors="${i}"><div style="position:relative"><svg class="graf" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(borsNamn(x.omrade))}: våra aktier mot sitt snitt för 200 dagar det senaste året">${ax}${xet}
    ${lin(M, 'stroke="var(--behall)" stroke-width="2" stroke-dasharray="5 4"')}${lin(K, 'stroke="var(--ink)" stroke-width="2"')}
    <line class="kors" x1="0" x2="0" y1="${PT}" y2="${H - PB}" stroke="var(--muted)" stroke-width="1" style="display:none"/></svg><div class="tips num" style="display:none"></div></div>
    <div class="expo-leg"><span><i style="background:var(--ink)"></i>Våra aktier, lika vikt</span><span><i style="background:var(--behall)"></i>Snittet för 200 dagar</span></div></figure>`;
}
function borsHover(e) {
  const fig = e.target.closest?.('[data-bors]'), x = fig && (S.rek?.laget || [])[+fig.dataset.bors]; if (!x) return;
  const K = x.kurva || [], M = x.snitt200 || [], D = x.dagar || [], { W, PL, PR } = BORSG; if (K.length < 2) return;
  const svg = fig.querySelector('svg'), r = svg.getBoundingClientRect(), pt = e.touches ? e.touches[0] : e;
  const j = Math.max(0, Math.min(K.length - 1, Math.round(((pt.clientX - r.left) / r.width * W - PL) / (W - PL - PR) * (K.length - 1))));
  const xs = PL + j / (K.length - 1) * (W - PL - PR), kors = svg.querySelector('.kors'), tips = fig.querySelector('.tips');
  kors.setAttribute('x1', xs); kors.setAttribute('x2', xs); kors.style.display = '';
  const over = ok(K[j]) && ok(M[j]) && M[j] ? K[j] / M[j] - 1 : null;
  tips.innerHTML = `<b>${esc(datumText(D[j], { day: 'numeric', month: 'short', year: 'numeric' }))}</b><div>Aktierna ${nf(K[j], 1)}</div><div>Snittet ${nf(M[j], 1)}</div>${ok(over) ? `<div class="${klass(over)}">${pct(over, 1)} mot snittet</div>` : ''}`;
  tips.style.display = ''; tips.style.left = Math.min(Math.max(0, xs / W * r.width - 75), r.width - 150) + 'px';
}
function borsSlut(e) { const fig = e.target.closest?.('[data-bors]'); if (!fig) return; fig.querySelector('.kors').style.display = 'none'; fig.querySelector('.tips').style.display = 'none'; }
function borsRad(R) {
  const Lg = (R.laget || []).filter(x => x.lage); if (!Lg.length) return '';
  const B = R.borslage || {}, P = B.bevis?.prov || [];
  const prick = x => `<i class="bors-prick" style="background:var(--${BORSFARG[x.lage] || 'behall'})" aria-hidden="true"></i>`;
  const sum = `<span class="bors-sum"><span>Börsen just nu</span><small>${Lg.map(x => `<span>${prick(x)}${esc(borsNamn(x.omrade))} ${esc((x.rubrik || '').toLowerCase())}</span>`).join('')}</small></span>`;
  const omr = Lg.map(x => `<div class="bors-omr"><div class="bors-rub"><b>${esc(borsNamn(x.omrade))}</b><span class="chip c-${BORSFARG[x.lage] || 'behall'}">${esc(x.rubrik || '')}</span></div>
    <p>${esc(x.text || '')}</p>${borsGraf(x, R.laget.indexOf(x))}
    <p class="liten">${[ok(x.over200) && `${pct(x.over200, 0, false)} av aktierna ligger över sitt eget snitt för 200 dagar`, ok(x.man1) && `${pct(x.man1, 0)} på en månad`, ok(x.ar1) && `${pct(x.ar1, 0)} på ett år`].filter(Boolean).join(' · ')}.</p></div>`).join('');
  const eu = P.find(p => /Europa/.test(p.marknad || '') && p.lista === 'kort'), kost = eu && ok(eu.full?.per_ar) && ok(eu.halv?.per_ar) ? eu.full.per_ar - eu.halv.per_ar : null;
  const cell = v => v ? `${pctTal(v.per_ar)}<small>fall ${nf(Math.abs(v.fall), 0)}&nbsp;%</small>` : '–';
  const tab = P.length ? `<h4 class="bors-h">Proven, om året</h4><table class="f-tab num bors-tab"><thead><tr><th>Börs och lista</th><th>Full insats</th><th>Halv i svag börs</th></tr></thead>
    <tbody>${P.map(p => `<tr><td>${esc(p.marknad || '')}<small>${esc(rekLista(p.lista)?.namn || p.lista || '')}</small></td><td>${cell(p.full)}</td><td>${cell(p.halv)}</td></tr>`).join('')}</tbody></table>
    <p class="liten">Avkastning om året och största fall från topp till botten i provet.</p>` : '';
  return `<div class="grupp bors">${las(sum, `${B.ingress ? `<p class="liten">${esc(B.ingress)}</p>` : ''}${omr}
    ${(B.punkter || []).map(([r, t]) => `<h4 class="bors-h">${esc(r)}</h4><p>${esc(t)}</p>`).join('')}
    ${ok(kost) && kost > 0 ? `<p class="liten">Halv insats är ett råd, inget krav. På europeiska raketer kostade det ${nf(kost, 1)} procentenheter om året.</p>` : ''}${tab}`, { cls: 'bors-las' })}</div>`;
}
function renderRek() {
  const R = S.rek, A = R.allmant || {}, L = R.listor || [];
  const nyck = R.nycklar || [], typer = [['lyfter', 'Brukar lyfta'], ['sanker', 'Brukar sänka'], ['overraskar', 'Överraskar']];
  let h = `${sekHuvud(0, A.rubrik || 'Rekommendationer', 'uppdaterad ' + rekDag(R.skapad))}
    ${borsRad(R)}
    <p class="rek-intro">${esc(A.ingress || '')}</p>
    <div class="rek-over">${L.map(x => `<button class="kort" data-till="rek-${esc(x.id)}">${rekStampel(x.stampel)}<b>${esc(x.namn)}</b><small>${esc(x.horisont || '')}</small><span class="num">${nf((x.kop || []).length)} att köpa${(x.hall || []).length ? ` · ${nf(x.hall.length)} behåll` : ''}</span></button>`).join('')}</div>
    <div class="grupp">
      ${R.handla ? `<button class="rad-lank" data-till="rek-handla"><span>${esc(R.handla.rubrik || 'Så handlar du')}</span><i aria-hidden="true"></i></button>` : ''}
      ${R.vantad ? `<button class="rad-lank" data-till="rek-vantad"><span>${esc(R.vantad.rubrik || 'Förväntad avkastning')}</span><i aria-hidden="true"></i></button>` : ''}
      ${(R.laget || []).length && !R.laget.some(x => x.lage) ? las('Marknaden i dag', `<div class="arkiv-tal rek-laget">${R.laget.map(x => `<span><small>${esc(x.omrade)}</small><b class="num">${pct(x.over200, 0, false)}</b><small>över sitt 200-dagarssnitt · ${pct(x.man1, 0)} på en månad · ${pct(x.ar1, 0)} på ett år</small></span>`).join('')}</div>`,
        {}) : ''}
    </div>
    <p class="liten rek-not">Våra egna beräkningar, inte råd från någon bank eller mäklare. Kurser till och med ${rekDag(R.kurser_till, { day: 'numeric', month: 'long' })}.</p>`;
  L.forEach((x, i) => { h += rekAvsnitt(x, i + 1); });
  let n = L.length + 1;
  if (R.handla) h += rekHandla(R.handla, n++);
  if (R.vantad) h += rekVantadAvsnitt(R.vantad, L, n++);
  h += `<div class="sek">${sekHuvud(n++, 'Så granskar vi')}<div class="grupp">
    ${las('Stegen', `<ol class="f-steg">${(A.steg || []).map(([r, t]) => `<li><b>${esc(r)}.</b> ${esc(t)}</li>`).join('')}</ol>`, { sv: `${nf((A.steg || []).length)} steg` })}
    ${(A.tumregler || []).length ? las('Tumregler', `<ul class="rek-gor">${A.tumregler.map(t => `<li>${esc(t)}</li>`).join('')}</ul>`) : ''}
    ${las('Kostnader och förbehåll', `<p>${[A.kostnad, A.usa].filter(Boolean).map(esc).join(' ')}</p><p>${esc(A.reservation || '')} Listorna påverkar aldrig Motvikt eller modellportföljerna.</p>`)}
  </div></div>`;
  if (nyck.length) h += `<div class="sek">${sekHuvud(n++, 'Vad som brukar fungera', 'i proven')}${typer.map(([t, rub]) => {
      const N = nyck.filter(x => x.typ === t); if (!N.length) return '';
      return `<h3 class="rek-h">${rub}</h3><div class="grupp">${N.map(x => las(esc(x.rubrik), `<p>${esc(x.text)}</p>${staplar(x)}${x.enhet ? `<p class="liten">${esc(x.enhet)}</p>` : ''}`)).join('')}</div>`;
    }).join('')}</div>`;
  const T = R.teman;
  if (T?.rad?.length) h += `<div class="sek">${sekHuvud(n++, T.rubrik || 'Teman', '')}
    <div class="kort rek-teman"><table class="f-tab num"><thead><tr><th>Tema</th><th>1 mån</th><th>6 mån</th><th>1 år</th></tr></thead>
    <tbody>${T.rad.map((r, i) => `<tr${i >= 10 ? ' class="dold-rad"' : ''}><td>${esc(r.tema)}</td><td class="${klass(r.man1)}">${pct(r.man1, 0)}</td><td class="${klass(r.man6)}">${pct(r.man6, 0)}</td><td class="${klass(r.ar1)}">${pct(r.ar1, 0)}</td></tr>`).join('')}</tbody></table>
    ${T.rad.length > 10 ? `<details class="f-det alla-rader"><summary>Visa alla ${nf(T.rad.length)}</summary></details>` : ''}
    ${T.text ? las('Om teman', `<p>${esc(T.text)}</p>`) : ''}</div></div>`;
  return h;
}
function sparkKurva(k, w = 140, h = 44) {
  const v = (k || []).filter(ok); if (v.length < 2) return '';
  const mn = Math.min(...v), mx = Math.max(...v), X = i => i / (v.length - 1) * (w - 4) + 2, Y = x => 2 + (mx - x) / (mx - mn || 1) * (h - 4);
  const upp = v.at(-1) >= v[0];
  return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" role="img" aria-label="Kursen senaste året"><polyline points="${v.map((x, i) => `${X(i).toFixed(1)},${Y(x).toFixed(1)}`).join(' ')}" fill="none" stroke="${upp ? 'var(--pos)' : 'var(--neg)'}" stroke-width="2" stroke-linejoin="round"/></svg>`;
}
function rekBeslut(a, c) {
  const agd = rekAgd(a), tr = a.trigger || {}, rub = agd ? a.salj.rubrik : tr.rubrik, txt = agd ? a.salj.text : tr.text;
  const lank = /^https:\/\/www\.avanza\.se\//.test(a.avanza_lank || '') ? a.avanza_lank : '';
  return `<div class="rek-beslut b-${c}"><b>${esc(rub || a.rad || '')}</b>${txt ? `<p>${esc(txt)}</p>` : ''}
    ${lank ? `<a class="knapp sek2 rek-avanza" href="${esc(lank)}" target="_blank" rel="noopener noreferrer">Öppna hos Avanza ↗</a>` : a.avanza === false ? '<p class="liten">Går inte att köpa hos Avanza.</p>' : ''}</div>`;
}
function rekZon(a) {
  const g = a.ingang, v = a.valuta, k = a.kurs; if (!g || ![g.bra_pris, g.hogst, g.lagst].every(ok)) return '';
  const lo = Math.min(g.lagst, ok(k) ? k : g.lagst), hi = Math.max(g.hogst, ok(k) ? k : g.hogst), pad = (hi - lo) * .08 || 1;
  const X = x => (x - lo + pad) / (hi - lo + 2 * pad) * 100, nu = ok(k) ? X(k) : null, kod = x => nf(x, x < 100 ? 2 : 0) + '\u00a0' + (v || '');
  const zon = ok(k) ? (k < g.lagst ? 'under gränsen, avstå' : k <= g.bra_pris ? 'på bra pris' : k <= g.hogst ? `${pct(k / g.bra_pris - 1, 1, false)} över bra pris` : 'över högsta pris, vänta') : '';
  return `<div class="kort rek-zon-kort"><b>Ingångspris</b>
    <div class="rek-zon" role="img" aria-label="Avstå under ${rekPris(g.lagst, v)}, bra pris ${rekPris(g.bra_pris, v)}, betala högst ${rekPris(g.hogst, v)}${ok(k) ? `, i dag ${rekPris(k, v)}` : ''}">
      <i class="z1" style="left:${X(g.lagst).toFixed(1)}%;width:${(X(g.bra_pris) - X(g.lagst)).toFixed(1)}%"></i><i class="z2" style="left:${X(g.bra_pris).toFixed(1)}%;width:${(X(g.hogst) - X(g.bra_pris)).toFixed(1)}%"></i>
      ${nu !== null ? `<span class="z-nu${nu < 20 ? ' v' : nu > 80 ? ' h' : ''}" style="left:${nu.toFixed(1)}%"><em>I dag ${kod(k)}</em></span>` : ''}</div>
    <div class="rek-zon-tal"><span><small>Avstå under</small><b class="num">${kod(g.lagst)}</b></span><span><small>Bra pris</small><b class="num">${kod(g.bra_pris)}</b></span><span><small>Betala högst</small><b class="num">${kod(g.hogst)}</b></span></div>
    <p class="liten" style="margin:8px 0 0">${zon ? `I dag ${zon}. ` : ''}${g.signal_dag && ok(g.signal_kurs) ? `Signalen kom ${rekDag(g.signal_dag)} på ${rekPris(g.signal_kurs, v)}.` : ''}${g.kop_senast ? ` Köp senast ${rekDag(g.kop_senast)}` : ''}</p></div>`;
}
/* Bladet: beslutet och nyckeltalen står framme, allt som förklarar ligger i utfällbara rader. */
function rekRutor(a) {
  const sk = a.sakerhet, r = a.risk || {}, inn = a.innehav;
  const rutor = [];
  if (sk && ok(sk.poang)) rutor.push(`<div><small>Säkerhet</small><b class="num">${nf(sk.poang, 0)}</b><i class="msak"><b style="width:${Math.max(4, Math.min(100, sk.poang)).toFixed(0)}%;background:var(--${REKSAK[sk.klass] || 'behall'})"></b></i><span>${esc(sk.klass || '')}</span></div>`);
  if (ok(r.niva)) rutor.push(`<div><small>Risk</small><b class="num">${nf(r.niva, 0)}<em> av 5</em></b><span class="risk-prickar" aria-hidden="true">${[1, 2, 3, 4, 5].map(i => `<i class="${i <= r.niva ? 'p' : ''}"></i>`).join('')}</span></div>`);
  if (inn?.till_datum) rutor.push(`<div><small>${rekAgd(a) ? 'Nästa beslut' : 'Äg till'}</small><b>${rekDag(inn.till_datum)}</b><span>${esc(inn.till_datum.slice(0, 4))}</span></div>`);
  return rutor.length ? `<div class="rek-rutor">${rutor.join('')}</div>` : '';
}
function rekAvgift(a) {
  const sk = a.sakerhet, b = (ok(sk?.max_andel) ? sk.max_andel : 0.02) * S.kapital, tr = turRetur(a.s, b); if (!tr) return '';
  return `<p class="liten">Köper du för ${kr(b)} hos ${esc(mkNamn())} kostar köp och sälj tillsammans ca ${kr(tr.kr)}, ${pct(tr.andel, 2, false)} av affären${tr.kop.vaxling ? ', valutaväxlingen inräknad' : ''}.</p>`;
}
function rekPlan(a) {
  const P = (a.plan || []).filter(x => x.text !== (rekAgd(a) ? a.salj.text : a.trigger?.text)); if (!P.length) return '';   // steget som redan står överst visas inte två gånger
  const sk = a.sakerhet, s = a.salj, inn = a.innehav;
  const krav = s && (s.krav || []).length ? `<p style="margin:10px 0 4px"><b>${rekAgd(a) ? 'Klarar' : 'Om säljdagen var i dag: klarar'} ${nf(s.klarar ?? s.krav.filter(k => k.ok).length, 0)} av 3 krav</b> för att behållas längre.</p>
    <ul class="kontroller">${s.krav.map(k => `<li class="${k.ok ? 'ok' : 'varn'}"><span aria-hidden="true">${k.ok ? '✓' : '!'}</span><span>${esc(k.text)}</span></li>`).join('')}</ul>
    ${s.broms_text && !P.some(x => (x.text || '').includes(s.broms_text)) ? `<p class="liten">${esc(s.broms_text)}</p>` : ''}` : '';
  const sv = x => ({ 'Hur mycket': sk && ok(sk.max_andel) ? `högst ${pct(sk.max_andel, sk.max_andel * 100 % 1 ? 1 : 0, false)}` : '',
    'Äg': inn?.till_datum ? `till ${rekDag(inn.till_datum, { day: 'numeric', month: 'short', year: 'numeric' })}` : '',
    'Sälj': s && (s.krav || []).length ? `${nf(s.klarar ?? 0, 0)} av 3 krav` : '',
    'Mål': ok(a.salj_trigger?.kurs) ? rekPris(a.salj_trigger.kurs, a.valuta) : '' }[x.steg] || '');
  const lugn = (ok(sk?.insats_lugn) ? `<p class="liten">Hälften är ${String(+(sk.insats_lugn * 100).toFixed(2)).replace('.', ',')}\u00a0% av sparpengarna. Ett råd, inget krav.</p>` : '') + rekAvgift(a);
  const mal = n => n ? `<p style="margin-top:10px"><b>Målet nåddes ${rekDag(n.dag)}.</b> ${esc(n.text || '')}</p>${malVal(n)}` : '';
  return `<h3 class="rek-h">Planen</h3><div class="grupp rek-plan">${P.map(x => las(esc(x.steg), `<p>${esc(x.text)}</p>${x.steg === 'Sälj' ? krav : ''}${x.steg === 'Mål' ? mal(a.salj_trigger?.nadd) : ''}${x.steg === 'Hur mycket' ? lugn : ''}`, { sv: sv(x), cls: x.steg === 'Obs' ? 'obs' : '' })).join('')}</div>`;
}
function rekSak(a) {
  const sk = a.sakerhet, H = sk?.historik; if (!sk) return '';
  return las('Säkerhet', `<p>${esc(sk.text || '')}</p>
    ${H && ok(H.antal) ? `<dl class="rader" style="margin:0;padding:0">
      <div><dt>Föll minst 20 %</dt><dd class="num">${pct(H.ras, 0, false)}<small>i provet</small></dd></div>
      <div><dt>Steg</dt><dd class="num">${pct(H.upp, 0, false)}<small>i provet</small></dd></div></dl>
      <p class="liten">${nf(H.antal, 0)} köp på den här listan med ${esc((sk.klass || '').toLowerCase())} säkerhet.</p>` : ''}
    <p class="liten">${ok(sk.rang) && ok(sk.av) ? `Plats ${nf(sk.rang, 0)} av ${nf(sk.av, 0)} bland dagens köp. ` : ''}${ok(sk.vid_kop) ? `Poäng när den köptes: ${nf(sk.vid_kop, 0)}. ` : ''}Hög säkerhet betyder mindre risk för ras, inte högre vinst.</p>`,
    { sv: sakMatare(sk.poang, sk.klass) });
}
function oppnaRek(lid, s) {
  const L = rekLista(lid); if (!L) return;
  const a = [...(L.kop || []), ...(L.hall || []), ...(L.klara || [])].find(x => x.s === s); if (!a) return;
  const [c, t] = rekChip(a), ch = a.chans || {}, r = a.risk || {}, d = a.delar;
  const tio = x => ok(x) ? nf(Math.round(x * 10)) : '–';
  const kurs = x => ok(x) ? nf(x, x < 100 ? 2 : 0) + ' ' + (a.valuta || '') : '–';
  const kk = a.kontroller || [], kok = kk.filter(k => k.utfall === 'ok').length;
  $('#ark-innehall').innerHTML = `<button class="stang" aria-label="Stäng">✕</button>
    <div class="liten">${esc(L.namn)} · ${esc(a.bors)} · ${esc(a.bransch || '')}</div>
    <h2 id="ark-rubrik" class="ark-namn">${esc(a.namn)} <span class="tk">${esc(a.s)}</span></h2>
    <div class="ark-kurs"><span class="chip c-${c}">${esc(t)}</span><span class="num stor-kurs">${esc(kurs(a.kurs))}</span><span class="num ${klass(a.dag)}">${pil(a.dag)}${pct(a.dag, 1)}</span></div>
    ${sparkKurva(a.kurva, 340, 56).replace('<svg ', '<svg class="ark-spark" ')}
    ${a.trigger || a.salj ? rekBeslut(a, c) : `<p class="liten">${esc(a.rad || '')}${a.styrka_text ? ` · ${esc(a.styrka_text)}` : ''}</p>`}
    ${minaKnappar(lid, a)}
    ${rekVantad(a)}
    ${rekRutor(a)}
    ${rekAgd(a) ? '' : rekZon(a)}
    ${rekPlan(a)}
    <h3 class="rek-h">Bakgrund</h3>
    <div class="grupp">
      ${(a.varfor || []).length ? las('Varför den valdes', `<ul class="rek-gor">${a.varfor.map(x => `<li>${esc(x)}</li>`).join('')}</ul>`, { sv: a.styrka_text ? esc(a.styrka_text) : '' }) : ''}
      ${rekSak(a)}
      ${ok(ch.upp) ? las('Chansen', `<p>Efter ${nf(ch.dagar, 0)} handelsdagar hade <b>${tio(ch.upp)} av 10</b> liknande aktier stigit${ok(ch.upp_alla) ? `, mot ${tio(ch.upp_alla)} av 10 av alla` : ''}. Mitten gav ${pct(ch.median, 1)}.</p>
        <dl class="rader" style="margin:0;padding:0">
          <div><dt>Steg minst 20 %</dt><dd class="num">${pct(ch.plus20, 0, false)}${ok(ch.plus20_alla) ? `<small>alla: ${pct(ch.plus20_alla, 0, false)}</small>` : ''}</dd></div>
          <div><dt>Föll minst 20 %</dt><dd class="num">${pct(ch.minus20, 0, false)}${ok(ch.minus20_alla) ? `<small>alla: ${pct(ch.minus20_alla, 0, false)}</small>` : ''}</dd></div>
          ${ok(ch.battre) ? `<div><dt>Bättre än börsens snitt</dt><dd class="num">${pct(ch.battre, 0, false)}<small>av gångerna</small></dd></div>` : ''}
        </dl><p class="liten">Bygger på ${nf(ch.antal, 0)} tidigare signaler av samma slag.</p>`, { sv: `${tio(ch.upp)} av 10 steg` }) : ''}
      ${ok(r.niva) ? las('Risk', `<p>${esc(r.text || '')}. Svänger ${pct(r.vol, 0, false)} per år, största fallet det senaste året ${pct(r.fall, 0)}.</p>`, { sv: `${nf(r.niva, 0)} av 5` }) : ''}
      ${kk.length ? las('Kontroller', `<ul class="kontroller">${kk.map(k => `<li class="${k.utfall === 'ok' ? 'ok' : 'varn'}"><span aria-hidden="true">${k.utfall === 'ok' ? '✓' : '!'}</span><span><b>${esc(k.steg)}.</b> ${esc(k.text)}</span></li>`).join('')}</ul>`, { sv: `${nf(kok)} av ${nf(kk.length)} godkända` }) : ''}
      ${d ? las('Bolaget mot andra bolag', `${[['Kassaflöde', d.kassa], ['Vårdar ägarna', d.agar], ['Växer försiktigt', d.disciplin], ['Lönsamhet', d.lonsam]].map(([n, v]) => `<div class="delstapel"><span>${n}</span><i><b style="width:${Math.round((v || 0) * 100)}%"></b></i><span class="num">${pct(v, 0, false)}</span></div>`).join('')}
        <p class="liten">Andel jämförda bolag som har sämre siffror.</p>`) : ''}
      ${las('Fakta', `<dl class="rader" style="margin:0;padding:0">
        <div><dt>På en månad / ett år</dt><dd class="num">${pct(a.man1, 0)} / ${pct(a.ar1, 0)}</dd></div>
        <div><dt>Under årshögsta</dt><dd class="num">${pct(-(a.under_topp || 0), 0)}</dd></div>
        ${ok(a.pe) ? `<div><dt>P/E</dt><dd class="num">${nf(a.pe, 1)}</dd></div>` : ''}
        ${ok(a.mcap) ? `<div><dt>Börsvärde</dt><dd class="num">${nf(a.mcap / 1e9, 1)} Md kr</dd></div>` : ''}
        ${ok(a.max_order) ? `<div><dt>Köp högst</dt><dd class="num">${kr(a.max_order)}<small>åt gången, så att kursen inte rör sig</small></dd></div>` : ''}
        <div><dt>Signal / listad</dt><dd>${rekDag(a.signal)} / ${rekDag(a.listad)}</dd></div>
        ${a.kop_senast && !a.ingang ? `<div><dt>Köp senast</dt><dd>${rekDag(a.kop_senast)}</dd></div>` : ''}
        ${a.salj_senast && !a.innehav ? `<div><dt>${lid === 'lang' ? 'Behåll till minst' : 'Sälj senast'}</dt><dd>${rekDag(a.salj_senast, { day: 'numeric', month: 'short', year: 'numeric' })}</dd></div>` : ''}
        ${a.granskas ? `<div><dt>Granskas igen</dt><dd>${rekDag(a.granskas, { day: 'numeric', month: 'short', year: 'numeric' })}</dd></div>` : ''}
        ${ok(a.kop_kurs) ? `<div><dt>Sedan köp</dt><dd class="num ${klass(a.avk)}">${pct(a.avk, 1)}<small>köpt ${rekDag(a.kop_dag)} för ${esc(kurs(a.kop_kurs))}${ok(a.snitt) ? `, börsens snitt ${pct(a.snitt, 1)}` : ''}</small></dd></div>` : ''}
      </dl>`)}
    </div>
    <p class="liten">${esc(S.rek?.allmant?.reservation || 'Inte personlig rådgivning.')}</p>`;
  $('#ark').classList.add('oppen'); $('#ark-bak').classList.add('oppen');
}

function renderPortfoljer() {
  const d = S.data, alla = [1, 2, 3, 4, 5].filter(i => d.nivaer?.[String(i)]);
  const v = vn(), n = ndv(), sam = n.sammanfattning || {}, niv = nivaInfo(v);
  const start = n.nav?.[0]?.[0] || n.start;
  let h = `${sekHuvud(0, 'Alla nivåer sedan start', start ? 'sedan ' + esc(kortDatum(start)) : '')}
    <div class="kort jmf">${jmfGraf(alla, v)}</div>
    <div class="nivalista" role="radiogroup" aria-label="Visa risknivå">${alla.map(i => {
      const x = d.nivaer[String(i)], s2 = x.sammanfattning || {}, inv = investerat(x), ni = nivaInfo(i);
      const vinster = (x.affarer || []).filter(a => a.avk > 0).length;
      return `<button data-vniva="${i}" role="radio" aria-checked="${i === v}" aria-pressed="${i === v}">
        <span class="siffra" style="background:${NIVAFARG[i - 1]}">${i}</span>
        <span><span class="t1">${esc(ni.namn)}${i === S.niva ? '<span class="din">Din nivå</span>' : ''}</span>
          <span class="t2">${s2.affarer ? `${nf(s2.affarer)} affärer · ${nf(vinster)} vinster` : 'Inga affärer än'}</span><span class="t2">${pct(Math.max(0, inv.aktier + inv.index), 0, false)} investerat nu</span></span>
        <span class="h num ${klass(s2.avkastning)}">${pct(s2.avkastning, 2)}<small>sämst ${pct(s2.storsta_nedgang, 1)}</small></span></button>`;
    }).join('')}</div>`;

  // den valda nivån i detalj
  const skala = S.kapital / bas(n), inv = investerat(n);
  h += `<div class="sek">${sekHuvud(1, `Nivå ${v} · ${esc(niv.namn)}`, v === S.niva ? '<span class="din">Din nivå</span>' : '')}
    ${v !== S.niva ? `<div class="info">Du tittar på nivå ${v}. Dina köp- och säljråd och notiser följer nivå ${S.niva} (${esc(nivaInfo(S.niva).namn)}).
      <div class="knapp-rad"><button class="knapp" data-niva="${v}">Byt till nivå ${v}</button><button class="knapp sek2" data-vniva="${S.niva}">Visa min nivå</button></div></div>` : ''}
    <div class="kort nav-kort"><div class="liten">Värde räknat på ditt kapital (${kr(S.kapital)})</div>
      <div class="stor num">${kr(n.nav_nu * skala)}</div>
      <div class="${klass(sam.avkastning)}">${pil(sam.avkastning)}${pct(sam.avkastning, 2)} sedan start · största nedgång ${pct(sam.storsta_nedgang, 1)}</div>
      ${grafNav(n)}
      <div class="liten">Tjock linje: nivå ${v}. Tunn linje: S&amp;P 500 (SPY) med samma startbelopp.${(n.regelhistorik || []).length > 1 ? ' Streckad lodrät linje: nya regler från den dagen; allt före den visas som det faktiskt blev.' : ''}</div>
      <div class="expo" role="img" aria-label="Investerat nu: aktier ${pct(inv.aktier, 0, false)}, indexfond ${pct(inv.index, 0, false)}, kassa ${pct(inv.kassa, 0, false)}">
        ${inv.aktier > 0.002 ? `<span style="flex:${inv.aktier};background:var(--ink)"></span>` : ''}${inv.index > 0.002 ? `<span style="flex:${inv.index};background:var(--brass)"></span>` : ''}${inv.kassa > 0.002 ? `<span style="flex:${inv.kassa};background:var(--rule)"></span>` : ''}</div>
      <div class="expo-leg"><span><i style="background:var(--ink)"></i>Aktier ${pct(inv.aktier, 0, false)}</span><span><i style="background:var(--brass)"></i>Indexfond ${pct(inv.index, 0, false)}</span><span><i style="background:var(--rule)"></i>${inv.kassa >= 0 ? 'Kassa' : 'Lånat'} ${pct(Math.abs(inv.kassa), 0, false)}</span></div></div>
    ${(n.rattelser || []).filter(r => r.andrat !== false).map(r => `<div class="info"><b>Rättad ${esc(datumText(r.datum, { day: 'numeric', month: 'long' }))}:</b> ${esc(r.orsak)}</div>`).join('')}</div>`;

  h += `<div class="sek">${sekHuvud(2, 'Aktier i portföljen', `${n.positioner.length} av ${niv.platser || 10} platser`)}`;
  if (!n.positioner.length) h += `<div class="kort tomt"><b>Inga aktier just nu</b>Nivå ${v} köper när en köpsignal kommer i en orolig marknad${poangKrav(v) ? ` och säkerhetspoängen är minst ${poangKrav(v)}` : ''}.</div>`;
  n.positioner.forEach(p => {
    const a = aktie(p.t) || {}, pris = a.pris ?? p.pris, avk = pris / p.in_kurs - 1;
    const antal = Math.floor((p.vikt || 0) * S.kapital / (p.in_kurs * usdsek()));
    h += `<article class="kort affar ${p.status === 'salj' ? 'salj' : ''}" style="border-left-color:${p.status === 'salj' ? 'var(--salj)' : 'var(--behall)'}">
      <div class="huvud"><span class="chip c-${p.status === 'salj' ? 'salj' : 'behall'}">${p.status === 'salj' ? 'SÄLJ' : 'BEHÅLL'}</span>
      <div style="flex:1"><h3>${esc(p.namn)} <span class="tk">${esc(p.t)}</span></h3>
      <div class="liten">Köpt ${esc(kortDatum(p.in_datum))} för ${usd(p.in_kurs)}${antal > 0 ? ` · ca ${nf(antal)} aktier` : ''}</div></div>
      <div class="num ${klass(avk)}" style="font-weight:700;font-size:20px">${pil(avk)}${pct(avk, 1)}</div></div>
      <dl class="rader">
        <div><dt>Take profit</dt><dd class="num">Stängning över ${usd(p.tp)}<small>${ok(p.tp) ? pct(p.tp / pris - 1, 1) + ' från nu' : ''}</small></dd></div>
        <div><dt>Stop loss</dt><dd class="num">${p.stop ? usd(p.stop) + `<small>${pct(p.stop / pris - 1, 1)} från nu</small>` : 'Ingen<small>Säljs på regel eller tid</small>'}</dd></div>
        <div><dt>Dag ${Math.min(p.dag, 10)} av 10</dt><dd>Senast ${esc(kortDatum(p.salj_senast))}</dd></div>
        ${ok(p.sak) ? `<div><dt>Säkerhet vid köpet</dt><dd>${sakMatare(p.sak)}</dd></div>` : ''}
      </dl><div style="padding:0 16px 14px"><div class="dagar" aria-hidden="true">${Array.from({ length: 10 }, (_, i) => `<i class="${i < p.dag ? 'f' : ''}"></i>`).join('')}</div></div></article>`;
  });
  h += `</div>`;
  const aff = (n.affarer || []).slice().reverse();
  const flerVer = (n.regelhistorik || []).length > 1;
  h += `<div class="sek">${sekHuvud(3, 'Avslutade affärer', sam.affarer ? `${sam.affarer} st · träff ${pct(sam.traff, 0, false)} · snitt ${pct(sam.snitt, 2)}` : '')}`;
  h += aff.length ? `<ul class="lista">${aff.map(a => `<li><button data-aktie="${esc(a.t)}"><span class="chip c-${a.avk > 0 ? 'kop' : 'avvakta'}">${a.avk > 0 ? 'Vinst' : 'Förlust'}</span>
      <span><span class="n1">${esc(a.namn)}${flerVer && a.v ? `<span class="vtag">regler ${esc(a.v)}</span>` : ''}</span><span class="n2">${esc(kortDatum(a.in_datum))} → ${esc(kortDatum(a.ut_datum))} · ${esc(orsakKort(a.orsak))}</span></span>
      <span class="h num ${klass(a.avk)}" style="font-weight:700">${pil(a.avk)}${pct(a.avk, 1)}</span></button></li>`).join('')}</ul>`
    : `<div class="kort tomt"><b>Inga avslutade affärer än</b>Nivå ${v} följs sedan ${esc(datumText(start, { day: 'numeric', month: 'long' }))}. Historiskt vinner ungefär två av tre affärer.</div>`;
  if (aff.length && AVG.cfg) {
    const b = (nivaInfo(v).platsvikt || 0.1) * S.kapital, ef = aff.map(a => ok(a.avk) ? a.avk - (turRetur(a.t, b, { pris: 100 })?.andel || 0) : null).filter(ok);
    if (ef.length) { const sn = ef.reduce((x, y) => x + y, 0) / ef.length; h += `<p class="liten">Efter avgifterna hos ${esc(mkNamn())} blir snittet ungefär <b class="${klass(sn)}">${pct(sn, 2)}</b> per affär, räknat på en vanlig affär om ${kr(b)}. Byt mäklare under Inställningar.</p>`; }
  }
  h += `</div>`;
  h += `<div class="sek">${sekHuvud(4, 'Nivån historiskt', 'backtest per år')}${arsStaplar(v)}</div>`;
  return h;
}
/* ---------------------------------------------------------------- mönster: flik → huvudvy + undervyer
   Varje flik i menyn öppnar alltid sin huvudvy. En flik kan ha undervyer som väljs med samma växel högst upp,
   och varje vy börjar med rubrik I. Undervyer har egna adresser (#ferrari, #testat) så att länkar landar rätt. */
const UNDERVY = {
  portfolj: [['port', 'Motvikt'], ['facit', 'Facit'], ['mina', 'Mina aktier'], ['ferrari', 'Ferrari']],
  mer: [['inst', 'Inställningar'], ['testat', 'Testade strategier']],
  aktier: [['motvikt', 'Motvikt'], ['rekommendationer', 'Rekommendationer']],
};
const uv = flik => { const L = UNDERVY[flik]; if (!L) return null; return L.some(x => x[0] === S.uv[flik]) ? S.uv[flik] : L[0][0]; };
const vaxel = flik => `<div class="vaxel" role="tablist" aria-label="Visa">${UNDERVY[flik].map(([id, txt]) =>
  `<button role="tab" data-uv="${flik}:${id}" aria-selected="${uv(flik) === id}">${esc(txt)}</button>`).join('')}</div>`;
const hashFor = flik => { const L = UNDERVY[flik], v = uv(flik); return L && v !== L[0][0] ? v : flik; };
const franHash = h => { for (const [f, L] of Object.entries(UNDERVY)) if (L.slice(1).some(x => x[0] === h)) { S.uv[f] = h; return f; } return h; };
const renderFlik = flik => ({ aktier: renderAktier, portfolj: renderPortfolj, mer: renderMer }[flik] || (() => {}))();

/* ---------------------------------------------------------------- avgifter per mäklare
   docs/avgifter.json, samma räkning som motor/avgifter.py. Klassen "auto" = den billigaste klassen för varje affär
   (Avanza och Nordnet låter dig byta klass samma dag). */
const AVG = { cfg: window.MNC_AVGIFTER || null, laddar: false };
async function hamtaAvgifter() {
  if (AVG.cfg || AVG.laddar) return; AVG.laddar = true;
  try { const r = await fetch('avgifter.json', { cache: 'no-cache' }); if (r.ok) AVG.cfg = await r.json(); } catch { /* utan avgifter visas inga avgiftsrader */ }
  AVG.laddar = false;
  if (AVG.cfg && S.data) { renderIdag(); renderFlik(S.flik); }
}
const MAKLARE = () => AVG.cfg?.maklare || {};
const mkVal = () => { const m = LS.get('maklare', 'avanza'); return MAKLARE()[m] ? m : 'avanza'; };
const klassVal = (mk = mkVal()) => { const k = LS.get('klass_' + mk, 'auto'); return MAKLARE()[mk]?.klasser?.[k] ? k : 'auto'; };
const mkNamn = (mk = mkVal()) => MAKLARE()[mk]?.namn || mk;
const avgMarknad = s => { s = String(s || ''); if (!s.includes('.') || s.startsWith('^')) return 'us'; return { ST: 'se', CO: 'dk', OL: 'no', HE: 'fi' }[s.split('.').pop().toUpperCase()] || 'eu'; };
const MARKVAL = { se: 'SEK', dk: 'DKK', no: 'NOK', fi: 'EUR', eu: 'EUR', us: 'USD' };
const avgFx = () => ({ ...minaValutor(), USD: usdsek() });
function avgift(s, belopp, o = {}) {
  const C = AVG.cfg; if (!C || !(belopp > 0)) return null;
  const mk = o.mk || mkVal(), M = C.maklare[mk]; if (!M) return null;
  const kl = o.klass !== undefined ? o.klass : klassVal(mk) === 'auto' ? null : klassVal(mk);
  if (!kl || !M.klasser[kl]) return Object.keys(M.klasser).map(k => avgift(s, belopp, { ...o, mk, klass: k })).filter(Boolean).sort((a, b) => a.totalt - b.totalt)[0] || null;
  const fx = o.fx || avgFx(), m = avgMarknad(s), k = M.klasser[kl][m], f = v => v === 'SEK' ? 1 : +fx[v] || 0;
  let c;
  if (Array.isArray(k)) c = Math.max(belopp * k[0], k[1] * f(k[2]));
  else { const ks = (o.pris || 0) * f(k.valuta), antal = ks ? belopp / ks : 0; c = Math.min(Math.max(k.min * f(k.valuta), antal * k.per_aktie * f(k.valuta)), belopp * k.max_andel); }
  if (o.salj && m === 'us') c += belopp * 0.00002;                     // SEC-avgiften vid sälj i USA
  const vx = MARKVAL[m] !== 'SEK' ? belopp * M.vaxling : 0;
  return { courtage: c, vaxling: vx, totalt: c + vx, andel: (c + vx) / belopp, klass: kl, mk };
}
function turRetur(s, belopp, o = {}) {
  const a = avgift(s, belopp, o), b = avgift(s, belopp, { ...o, salj: true });
  return a && b ? { kr: a.totalt + b.totalt, andel: (a.totalt + b.totalt) / belopp, kop: a, salj: b } : null;
}
// Motvikts typiska affär före mäklarens avgifter (2015–2026, din nivå)
const motviktSnitt = () => nivaInfo(S.niva).stats?.OOS?.snitt_affar ?? S.data?.statistik?.oos?.snitt ?? null;
function avgTextMotvikt(t, belopp, pris) {
  const tr = turRetur(t, belopp, { pris }), sn = motviktSnitt(); if (!tr) return '';
  const netto = ok(sn) ? sn - tr.andel : null;
  return `<div><dt>Avgift</dt><dd class="num">ca ${kr(tr.kr)}<small>Hos ${esc(mkNamn())}, köp och sälj tillsammans, ${pct(tr.andel, 2, false)} av affären${ok(sn) ? `. En typisk affär gav ${pct(sn, 1)} före avgifter, alltså ungefär ${pct(netto, 1)} efter.` : '.'}${ok(netto) && netto < sn / 2 ? ' Avgifterna äter mer än hälften av vinsten.' : ''}</small></dd></div>`;
}
function maklarVal(liten = false) {
  const M = MAKLARE(); if (!Object.keys(M).length) return '';
  return `<div class="vaxel${liten ? ' vaxel-liten' : ''}" role="radiogroup" aria-label="Mäklare">${Object.entries(M).map(([id, m]) =>
    `<button role="radio" data-maklare="${id}" aria-checked="${mkVal() === id}" aria-selected="${mkVal() === id}">${esc(id === 'ibkr' ? 'IBKR' : m.namn)}</button>`).join('')}</div>`;
}
function renderMaklare() {
  const C = AVG.cfg; if (!C) return `<p class="liten">Avgifterna laddas.</p>`;
  const mk = mkVal(), M = C.maklare[mk], niv = nivaInfo(S.niva), sn = motviktSnitt();
  const motBelopp = (niv.platsvikt || 0.1) * S.kapital, rekBelopp = 0.03 * S.kapital;
  const rader = [
    ['Motvikt, en aktie i USA', 'NKE', motBelopp, 100, `${pct(niv.platsvikt || 0.1, 0, false)} av ditt kapital`],
    ['Rekommendation, svensk aktie', 'INSTAL.ST', rekBelopp, null, '3 % av ditt kapital'],
    ['Rekommendation, dansk aktie', 'DEMANT.CO', rekBelopp, null, '3 % av ditt kapital'],
  ].map(([namn, s, b, pris, om]) => { const tr = turRetur(s, b, { pris }); return tr ? `<div><dt>${esc(namn)}<small>${kr(b)}, ${esc(om)}</small></dt><dd class="num">${kr(tr.kr)}<small>${pct(tr.andel, 2, false)} köp och sälj${tr.kop.klass ? ` · ${esc(tr.kop.klass)}` : ''}</small></dd></div>` : ''; }).join('');
  const trM = turRetur('NKE', motBelopp, { pris: 100 }), netto = ok(sn) && trM ? sn - trM.andel : null;
  const jmf = Object.keys(C.maklare).map(id => { const t = turRetur('NKE', motBelopp, { pris: 100, mk: id }); return t ? [id, t.andel] : null; }).filter(Boolean);
  const bast = jmf.sort((a, b) => a[1] - b[1])[0];
  return `${maklarVal()}
    <div class="grupp" style="margin-top:12px"><label class="falt-rad"><span>Courtageklass<small>${klassVal() === 'auto' ? 'Den billigaste klassen för varje affär' : 'Samma klass för alla affärer'}</small></span>
      <select id="mk-klass"><option value="auto"${klassVal() === 'auto' ? ' selected' : ''}>Billigaste</option>${Object.keys(M.klasser).map(k => `<option${klassVal() === k ? ' selected' : ''}>${esc(k)}</option>`).join('')}</select></label></div>
    <div class="kort"><dl class="rader" style="margin:0">${rader}</dl></div>
    ${ok(netto) ? `<div class="info${netto < sn / 2 ? ' varning' : ''}" style="margin-top:12px"><b>Motvikt hos ${esc(mkNamn())}:</b> en typisk affär gav ${pct(sn, 1)} före avgifter och ungefär ${pct(netto, 1)} efter.${bast && bast[0] !== mk ? ` Hos ${esc(mkNamn(bast[0]))} blir det ${pct(sn - bast[1], 1)}.` : ''}${netto < sn / 2 ? ' Strategin gör många små affärer och behöver en mäklare med låga avgifter.' : ''}</div>` : ''}
    ${las('Så räknas avgifterna', `<p>${esc(M.vaxling_text || '')} ${esc(M.not || '')}</p><p class="liten">${esc(C.skatt_kop?.text || '')} Prislistor lästa ${esc(datumText(C.avlast, { day: 'numeric', month: 'long', year: 'numeric' }))}. Fondernas egna avgifter ingår redan i deras kurser.</p>`)}`;
}

/* ---------------------------------------------------------------- facit: samma startdag, kronor, efter avgifter (motor/facit.py) */
async function hamtaFacit() {
  if (PREVIEW) { if (S.facit === undefined) S.facit = window.MNC_FACIT ?? null; return; }
  if (S.facitLaddar || (S.facit !== undefined && Date.now() - (S.facitTid || 0) < 15 * 60e3) || !S.key) return;
  S.facitLaddar = true; const fore = S.facit?.uppdaterad;
  try {
    let txt;
    try { const r = await fetch(rawFil('facit.json') + '?t=' + Date.now(), { cache: 'no-store' }); if (!r.ok) throw 0; txt = await r.text(); }
    catch { const r = await fetch(apiFil('facit.json'), { headers: { Accept: 'application/vnd.github.raw' }, cache: 'no-store' }); if (!r.ok) throw 0; txt = await r.text(); }
    const blob = JSON.parse(txt); S.facit = blob.ct ? await dekryptera(blob, S.key) : blob; LS.set('facitcache', blob);
  } catch {
    if (S.facit === undefined) { const c = LS.get('facitcache', null); try { S.facit = c ? (c.ct ? await dekryptera(c, S.key) : c) : null; } catch { S.facit = null; } }
  } finally { S.facitTid = Date.now(); S.facitLaddar = false; }
  if (S.facit?.uppdaterad !== fore && S.flik === 'portfolj' && uv('portfolj') === 'facit') renderPortfolj();
}
const FACITLINJER = [['motvikt', 'Motvikt', 'var(--ink)', 2.6, ''], ['ihop', 'Hälften var', 'var(--f-ihop)', 2.2, ''], ['rek', 'Rekommendationerna', 'var(--f-rek)', 2.2, ''],
  ['global', 'Global indexfond', 'var(--f-idx)', 2, ''], ['sp500', 'S&P 500-fond', 'var(--muted)', 1.5, '4 3']];
const FG = { W: 340, H: 200, PL: 40, PR: 64, PT: 10, PB: 22 };
function facitSerier(F) {
  const mk = mkVal();
  return { motvikt: F.motvikt?.[String(S.niva)]?.[mk] || null, ihop: F.ihop?.[mk] || null, rek: F.rek?.[mk] || null, global: F.index?.global?.serie || null, sp500: F.index?.sp500?.serie || null };
}
const facitNamn = id => id === 'motvikt' ? `Motvikt nivå ${S.niva}` : FACITLINJER.find(x => x[0] === id)[1];
const sistaVarde = s => { for (let i = (s || []).length - 1; i >= 0; i--) if (ok(s[i])) return [i, s[i]]; return [null, null]; };
function facitGraf(F, Ser) {
  const { W, H, PL, PR, PT, PB } = FG, D = F.dagar || [], n = D.length; if (n < 2) return '';
  const L = FACITLINJER.filter(([id]) => (Ser[id] || []).some(ok));
  const v = L.flatMap(([id]) => Ser[id].filter(ok).map(x => x / 100 - 1)).concat([0]);
  let mn = Math.min(...v), mx = Math.max(...v); const pad = Math.max((mx - mn) * 0.12, 0.004); mn -= pad; mx += pad;
  const X = i => PL + i / (n - 1) * (W - PL - PR), Y = y => PT + (mx - y) / (mx - mn) * (H - PT - PB);
  const steg = [0.005, 0.01, 0.02, 0.05, 0.1, 0.2, 0.5].find(t => (mx - mn) / t <= 4) || 1;
  let ax = '';
  for (let t = Math.ceil(mn / steg) * steg; t <= mx + 1e-9; t += steg) ax += `<line x1="${PL}" x2="${W - PR}" y1="${Y(t).toFixed(1)}" y2="${Y(t).toFixed(1)}" stroke="var(--rule)" stroke-width="${Math.abs(t) < 1e-9 ? 1.4 : 1}"/><text x="${PL - 6}" y="${(Y(t) + 4).toFixed(1)}" text-anchor="end" class="axel">${pct(t, steg < 0.01 ? 1 : 0)}</text>`;
  const lin = (s, f, w, da) => `<polyline points="${s.map((y, i) => ok(y) ? `${X(i).toFixed(1)},${Y(y / 100 - 1).toFixed(1)}` : '').filter(Boolean).join(' ')}" fill="none" stroke="${f}" stroke-width="${w}"${da ? ` stroke-dasharray="${da}"` : ''} stroke-linejoin="round" stroke-linecap="round"/>`;
  // namn vid linjernas slut, isär så att de inte krockar
  const et = L.map(([id, namn, f]) => { const [, y] = sistaVarde(Ser[id]); return { id, f, y: Y(y / 100 - 1), v: y / 100 - 1 }; }).sort((a, b) => a.y - b.y);
  et.forEach((e, i) => { if (i && e.y - et[i - 1].y < 13) e.y = et[i - 1].y + 13; });
  const xet = [0, n - 1].map((i, k) => `<text x="${X(i)}" y="${H - 6}" text-anchor="${k ? 'end' : 'start'}" class="axel">${esc(kortDatum(D[i]))}</text>`).join('');
  return `<figure data-facit style="margin:0"><div style="position:relative"><svg class="graf" viewBox="0 0 ${W} ${H}" role="img" aria-label="Facit från ${esc(kortDatum(D[0]))}: ${L.map(([id]) => `${facitNamn(id)} ${pct(sistaVarde(Ser[id])[1] / 100 - 1, 1)}`).join(', ')}">
    ${ax}${xet}${L.slice().reverse().map(([id, , f, w, da]) => lin(Ser[id], f, w, da)).join('')}
    ${et.map(e => `<circle cx="${W - PR + 7}" cy="${e.y.toFixed(1)}" r="3.5" fill="${e.f}"/><text x="${W - PR + 14}" y="${(e.y + 4).toFixed(1)}" class="etikett-linje" fill="var(--ink)">${pct(e.v, 1)}</text>`).join('')}
    <line class="kors" x1="0" x2="0" y1="${PT}" y2="${H - PB}" stroke="var(--muted)" stroke-width="1" style="display:none"/></svg><div class="tips num" style="display:none"></div></div>
    <div class="expo-leg">${L.map(([id, , f, , da]) => `<span><i class="${da ? 'streck' : ''}" style="background:${f}"></i>${esc(facitNamn(id))}</span>`).join('')}</div></figure>`;
}
function facitHover(e) {
  const fig = e.target.closest?.('[data-facit]'), F = S.facit; if (!fig || !F) return;
  const D = F.dagar || [], n = D.length, Ser = facitSerier(F), { W, PL, PR } = FG; if (n < 2) return;
  const svg = fig.querySelector('svg'), r = svg.getBoundingClientRect(), pt = e.touches ? e.touches[0] : e;
  const i = Math.max(0, Math.min(n - 1, Math.round(((pt.clientX - r.left) / r.width * W - PL) / (W - PL - PR) * (n - 1))));
  const xs = PL + i / (n - 1) * (W - PL - PR), kors = svg.querySelector('.kors'), tips = fig.querySelector('.tips');
  kors.setAttribute('x1', xs); kors.setAttribute('x2', xs); kors.style.display = '';
  tips.innerHTML = `<b>${esc(datumText(D[i], { weekday: 'short', day: 'numeric', month: 'short' }))}</b>` + FACITLINJER.filter(([id]) => ok(Ser[id]?.[i]))
    .map(([id, , f]) => `<div class="r"><i style="background:${f}"></i><span>${esc(facitNamn(id))}</span><span class="${klass(Ser[id][i] / 100 - 1)}">${pct(Ser[id][i] / 100 - 1, 1)}</span></div>`).join('');
  tips.style.display = ''; tips.style.left = Math.min(Math.max(0, xs / W * r.width - 95), r.width - 190) + 'px';
}
function facitSlut(e) { const fig = e.target.closest?.('[data-facit]'); if (!fig) return; fig.querySelector('.kors').style.display = 'none'; fig.querySelector('.tips').style.display = 'none'; }
/* Inom det normala? Provets årliga försprång (snitt m, spridning sd) ger efter T år ett spann m·T ± 1,28·sd·√T för 8 av 10 utfall. */
function facitNormalt(k, T, utfall) {
  if (!k || !(T > 0) || !ok(utfall)) return '';
  const mitt = k.snitt * T, b = 1.28 * k.sd * Math.sqrt(T), lag = mitt - b, hog = mitt + b;
  const dom = utfall < lag ? 'sämre än 8 av 10 utfall i provet' : utfall > hog ? 'bättre än 8 av 10 utfall i provet' : 'inom det normala';
  return `<p class="liten">Efter så här kort tid hamnar 8 av 10 utfall i provet mellan ${pct(lag, 1)} och ${pct(hog, 1)} mot jämförelsen. Nu: ${pct(utfall, 1)}, ${dom}.</p>`;
}
/* Hälften var: 50 % Motvikt nivå 3, 25 % Raketer, 25 % Mellannivå. Spann och vinstchans mot indexfonden kommer
   från provet av blandningen (config/ihop.json, räknat med halva den historiska fördelen). */
function facitIhop(F, T, v) {
  const I = F.ihop_info; if (!I) return '';
  const man = T * 12, nyck = Object.keys(I.kon_halva_fordelen || {}).map(Number).sort((a, b) => a - b);
  const h = nyck.find(m => m >= man) ?? nyck.at(-1), K = I.kon_halva_fordelen?.[String(h)], sl = I.slar_index_av_100 || {};
  const hTxt = h === 1 ? 'första månaden' : h < 12 ? `efter ${h} månader` : h === 12 ? 'efter ett år' : `efter ${h / 12} år`;
  const w = I.vikter || {};
  let t = `<p class="liten">${pct(w.motvikt, 0, false)} i Motvikt nivå 3, ${pct(w.raketer, 0, false)} i Raketer och ${pct(w.mellanniva, 0, false)} i Mellannivå, ${esc(I.viktas_om || '')}. Pengar som väntar på nästa råd ligger kvar som kontanter.</p>`;
  if (K) t += `<p class="liten">I provet hamnade 9 av 10 utfall ${hTxt} mellan ${pct(K.p5 / 100, 1)} och ${pct(K.p95 / 100, 1)}. Nu: ${pct(v, 1)}, ${v < K.p5 / 100 ? 'sämre än provet brukar' : v > K.p95 / 100 ? 'bättre än provet brukar' : 'inom det normala'}.</p>`;
  if (sl.ingen?.['12'] != null) t += `<p class="liten">Efter ett år slår blandningen indexfonden ungefär ${nf(sl.halva?.['12'], 0)} gånger av 100 om den har halva sin historiska fördel, och ${nf(sl.ingen['12'], 0)} gånger av 100 helt utan fördel. Ett år säger alltså nästan ingenting. Efter fem år är det ${nf(sl.halva?.['60'], 0)} mot ${nf(sl.ingen?.['60'], 0)}.</p>`;
  return t;
}
function renderFacit() {
  hamtaFacit(); hamtaAvgifter();
  const F = S.facit, start = F?.start || '2026-12-28', D = F?.dagar || [];
  let h = `${sekHuvud(0, 'Facit', 'i kronor efter avgifter')}
    <p>Samma startdag för allt: Motvikt på din nivå, hälften var i Motvikt och rekommendationerna, alla rekommendationer och två indexfonder. Allt räknat i kronor och efter avgifterna hos din mäklare. Så syns med tiden om strategierna är värda riktiga pengar.</p>
    ${maklarVal(true)}`;
  if (F === undefined) return h + `<div class="kort tomt"><b>Facit laddas</b></div>`;
  if (!F || D.length < 2) return h + `<div class="kort tomt"><b>Facit börjar ${esc(datumText(start, { weekday: 'long', day: 'numeric', month: 'long' }))}</b>Den första punkten kommer efter den dagens stängning. Alla börjar på samma värde dagen före.</div>${facitOm(F)}`;
  const Ser = facitSerier(F), sist = id => sistaVarde(Ser[id])[1], g = sist('global');
  const T = (new Date(D.at(-1)) - new Date(D[0])) / (365.25 * 864e5);
  const antalRek = Object.values(F.rek_antal || {}).at(-1) || 0;
  if (F.prov) h += `<div class="info">Förhandsvisning: räknat från ${esc(datumText(F.start, { day: 'numeric', month: 'long' }))} med riktiga kurser och Motvikts riktiga bokföring, för att visa hur facit ser ut. Det riktiga facit börjar ${esc(datumText(F.prov, { day: 'numeric', month: 'long' }))}.</div>`;
  h += `<div class="kort jmf facit">${facitGraf(F, Ser)}</div>
    <div class="grupp">${FACITLINJER.filter(([id]) => ok(sist(id))).map(([id, , f]) => {
      const v = sist(id) / 100 - 1, mot = ok(g) && id !== 'global' ? sist(id) / g - 1 : null;
      const sv = `<span class="num ${klass(v)}">${pct(v, 1)}</span>`;
      const k = id === 'motvikt' ? F.kraft?.motvikt?.[String(S.niva)] : id === 'rek' ? F.kraft?.rek?.medel : null;
      return las(`<span class="facit-namn"><i style="background:${f}"></i>${esc(facitNamn(id))}</span>`, `
        <dl class="rader" style="margin:0;padding:0">
          <div><dt>Sedan ${esc(kortDatum(D[0]))}</dt><dd class="num ${klass(v)}">${pct(v, 2)}<small>${kr(S.kapital * (1 + v))} av ${kr(S.kapital)}</small></dd></div>
          ${ok(mot) ? `<div><dt>Mot global indexfond</dt><dd class="num ${klass(mot)}">${pct(mot, 2)}<small>${mot >= 0 ? 'före' : 'efter'} indexfonden</small></dd></div>` : ''}
          ${id === 'rek' ? `<div><dt>Råd med i facit</dt><dd class="num">${nf(antalRek)}<small>${kr(F.post_kr || 10000)} i varje</small></dd></div>` : ''}
        </dl>${id === 'ihop' ? facitIhop(F, T, v) : k ? facitNormalt(k, T, id === 'motvikt' ? sist('motvikt') / sist('sp500') - 1 : mot) : ''}`, { sv });
    }).join('')}</div>`;
  return h + facitOm(F);
}
function facitOm(F) {
  const k3 = F?.kraft?.motvikt?.[String(S.niva)], kr_ = F?.kraft?.rek?.medel;
  return `<div class="sek">${sekHuvud(1, 'Hur länge innan facit säger något?')}<div class="grupp">
    ${k3 ? las(`Motvikt nivå ${S.niva}`, `<p>I provet slog nivå ${S.niva} S&amp;P 500 med ${pct(k3.snitt, 0)} om året i snitt, men skillnaden svängde ${pct(k3.sd, 0, false)} upp eller ner från år till år. Med de siffrorna tar det ungefär <b>${nf(k3.ar_t2, 0)} år</b> innan försprånget inte längre kan vara tur.</p><p class="liten">Provet innehåller åren reglerna ställdes in på, så försprånget är troligen för ljust och tiden för kort. Tills dess visar facit framför allt om strategin beter sig som i provet.</p>`, { sv: k3.ar_t2 ? `ca ${nf(k3.ar_t2, 0)} år` : '' }) : ''}
    ${kr_ ? las('Rekommendationerna', `<p>Mellannivån slog börsens snitt med ${pct(kr_.snitt, 0)} om året i provet, och skillnaden svängde ${pct(kr_.sd, 0, false)} från år till år. Det ger ungefär <b>${nf(kr_.ar_t2, 0)} år</b> innan resultatet säger något säkert. Raketerna har ingen jämförelse per år i provet.</p>`, { sv: kr_.ar_t2 ? `ca ${nf(kr_.ar_t2, 0)} år` : '' }) : ''}
    ${las('Så räknas facit', `<p><b>Motvikt:</b> modellportföljens bokförda värde i dollar gånger dollarkursen. Courtage och valutaväxling hos din mäklare dras på varje aktieaffär. S&amp;P 500-delen räknas som en fond utan courtage.</p>
      <p><b>Rekommendationerna:</b> lika mycket i varje råd som listorna köper, ${kr(F?.post_kr || 10000)} per råd, i kronor med avgift vid köp och sälj. Avkastningen kedjas dag för dag, så nya och gamla råd väger lika.</p>
      <p><b>Indexfonderna:</b> ${esc(F?.index?.global?.text || 'MSCI World i kronor')} och ${esc(F?.index?.sp500?.text || 'S&P 500 i kronor')}. Fondernas avgifter ingår redan i kurserna.</p>
      <p class="liten">Allt börjar på 100 vid stängningen dagen före startdagen. Skatt ingår inte.</p>`)}
  </div></div>`;
}

/* ---------------------------------------------------------------- drift: larm när något går fel
   Motorn skriver sina varningar i senaste.json (motor/halsa.py). En körning som aldrig startar kan inte larma om sig
   själv, så appen räknar också ut när bevakningen senast borde ha hörts av (bevaka.yml: vardagar 13:07–21:07 UTC). */
function forvantadKorning(nu) {
  const grans = nu - 45 * 60e3;
  for (let t = Math.floor(grans / 3600e3) * 3600e3, i = 0; i < 24 * 9; i++, t -= 3600e3) {
    const d = new Date(t), dag = d.getUTCDay(), h = d.getUTCHours(), k = t + 7 * 60e3;
    if (dag >= 1 && dag <= 5 && h >= 13 && h <= 21 && k <= grans) return k / 1000;
  }
  return null;
}
const tidText = u => new Date(u * 1000).toLocaleString('sv-SE', { weekday: 'long', hour: '2-digit', minute: '2-digit', timeZone: 'Europe/Stockholm' });
function driftLage() {
  const d = S.data; if (!d) return [];
  const V = (d.halsa?.varningar || []).slice();
  if (!PREVIEW && !d.simulerad) {
    const T = forvantadKorning(Date.now());
    if (T && d.skapad_unix < T - 600) V.unshift({ id: 'gammal', niva: 'fel', rubrik: 'Bevakningen har inte hörts av', hjalp: Date.now() / 1000 - d.skapad_unix > 6 * 3600,
      text: `Senaste uppdateringen kom ${tidText(d.skapad_unix)}. Den borde ha kört igen ${tidText(T)}. Det brukar vara GitHub som är sen, och det rättar sig oftast inom en timme. Siffrorna här kan vara gamla.` });
  }
  return V;
}
function driftRuta() {
  const V = driftLage(); if (!V.length) return '';
  const [f, ...rest] = V, gh = `https://github.com/${CFG.owner || 'melkerakerstrom'}/${CFG.repo || 'mnc-bevakning'}/actions`;
  return `<div class="drift d-${f.niva}" role="${f.niva === 'fel' ? 'alert' : 'status'}"><b><span aria-hidden="true">${f.niva === 'info' ? 'ⓘ' : '⚠'}</span> ${esc(f.rubrik)}</b><p>${esc(f.text)}</p>
    ${f.hjalp ? `<p class="liten">Har det gått flera timmar: öppna <a href="${gh}" target="_blank" rel="noopener">körningarna på GitHub</a> och se att "Bevaka marknaden" är påslagen. GitHub stänger av schemat om inget händer i repot på 60 dagar.</p>` : ''}
    ${rest.length ? `<ul class="drift-fler">${rest.map(v => `<li><b>${esc(v.rubrik)}.</b> ${esc(v.text)}</li>`).join('')}</ul>` : ''}</div>`;
}
function driftRader() {
  const d = S.data, H = d.halsa || {}, V = driftLage(), rs = S.rek?.skapad;
  return `<div class="kort"><dl class="rader" style="margin:0">
    <div><dt>Senast uppdaterad</dt><dd>${esc(tidText(d.skapad_unix))}</dd></div>
    ${H.kurser_till ? `<div><dt>Kurser till och med</dt><dd>${rekDag(H.kurser_till, { weekday: 'short', day: 'numeric', month: 'short' })}</dd></div>` : ''}
    ${H.bokford ? `<div><dt>Bokfört till och med</dt><dd>${rekDag(H.bokford, { weekday: 'short', day: 'numeric', month: 'short' })}</dd></div>` : ''}
    ${rs ? `<div><dt>Rekommendationer</dt><dd>${rekDag(String(rs).slice(0, 10), { weekday: 'short', day: 'numeric', month: 'short' })} ${esc(String(rs).slice(11, 16))}</dd></div>` : ''}
    <div><dt>Varningar</dt><dd class="${V.some(v => v.niva === 'fel') ? 'neg' : ''}">${V.length ? esc(V.map(v => v.rubrik).join(', ')) : 'Inga'}</dd></div>
  </dl></div><p class="liten">Bevakningen kör varje timme under den amerikanska börsdagen. Missas en dag bokförs den i efterhand samma kväll, och du får en notis.</p>`;
}

function renderPortfolj() {
  const v = uv('portfolj');
  $('#v-portfolj').innerHTML = vaxel('portfolj') + (v === 'ferrari' ? renderFerrari() : v === 'mina' ? renderMina() : v === 'facit' ? renderFacit() : renderPortfoljer());
}

/* Avkastning sedan start för alla nivåer (procent), vald nivå framhävd, S&P 500 streckad. */
const JMF = { W: 340, H: 200, PL: 40, PR: 70, PT: 10, PB: 22 };
function jmfData(alla) {
  const d = S.data, ser = {};
  alla.forEach(i => ser[i] = avkSerie(d.nivaer[String(i)]));
  const ref = d.nivaer[String(vn())] || d.nivaer[String(alla[0])];
  ser.spy = spySerie(ref);
  const datum = [...new Set(Object.values(ser).flatMap(s => s.map(x => x[0])))].sort();
  return { ser, datum };
}
function jmfGraf(alla, v) {
  const { ser, datum } = jmfData(alla), { W, H, PL, PR, PT, PB } = JMF;
  if (datum.length < 2) return `<p class="liten">Grafen fylls på för varje handelsdag.</p>`;
  const vals = Object.values(ser).flatMap(s => s.map(x => x[1])).concat([0]);
  let mn = Math.min(...vals), mx = Math.max(...vals); const pad = Math.max((mx - mn) * 0.12, 0.002); mn -= pad; mx += pad;
  const ix = Object.fromEntries(datum.map((d, i) => [d, i]));
  const X = d => PL + ix[d] / (datum.length - 1) * (W - PL - PR), Y = y => PT + (mx - y) / (mx - mn) * (H - PT - PB);
  const linje = (s, attr) => s.length > 1 ? `<polyline points="${s.map(([d, y]) => `${X(d).toFixed(1)},${Y(y).toFixed(1)}`).join(' ')}" fill="none" ${attr} vector-effect="non-scaling-stroke"/>` : '';
  // y-axel: 3 jämna steg
  const steg = [mn + pad, (mn + mx) / 2, mx - pad];
  const grid = steg.map(y => `<line x1="${PL}" x2="${W - PR}" y1="${Y(y)}" y2="${Y(y)}" stroke="var(--rule)" stroke-width="1"/><text x="${PL - 6}" y="${Y(y) + 4}" text-anchor="end" class="axel">${pct(y, Math.abs(mx - mn) < 0.03 ? 1 : 0)}</text>`).join('');
  const noll = `<line x1="${PL}" x2="${W - PR}" y1="${Y(0)}" y2="${Y(0)}" stroke="var(--muted)" stroke-width="1" stroke-dasharray="2 3"/>`;
  const xet = [datum[0], datum[datum.length - 1]].map((d, k) => `<text x="${X(d)}" y="${H - 6}" text-anchor="${k ? 'end' : 'start'}" class="axel">${esc(kortDatum(d))}</text>`).join('');
  const regel = (ndv().regelhistorik || []).slice(1).filter(r => ix[r.fran] != null).map(r =>
    `<line x1="${X(r.fran)}" x2="${X(r.fran)}" y1="${PT}" y2="${H - PB}" stroke="var(--brass)" stroke-width="1.5" stroke-dasharray="4 3"/><text x="${X(r.fran) + 4}" y="${PT + 10}" class="axel" fill="var(--brass-text)">Regler ${esc(r.version)}</text>`).join('');
  const sist = s => s[s.length - 1];
  const yv = Y(sist(ser[v])?.[1] ?? 0), ys = Y(sist(ser.spy)?.[1] ?? 0);
  const [ly, lsy] = Math.abs(yv - ys) < 14 ? (yv <= ys ? [yv - 7, yv + 7] : [yv + 7, yv - 7]) : [yv, ys];
  return `<figure data-jmf style="margin:0">
    <figcaption class="liten">Avkastning sedan start per nivå, efter kostnader. Tryck på en nivå nedan för att se den.</figcaption>
    <div style="position:relative"><svg class="graf" viewBox="0 0 ${W} ${H}" role="img" aria-label="Avkastning sedan start för alla nivåer och S&P 500">
      ${grid}${noll}${xet}${regel}
      ${alla.filter(i => i !== v).map(i => linje(ser[i], `stroke="${NIVAFARG[i - 1]}" stroke-opacity=".45" stroke-width="1.5"`)).join('')}
      ${linje(ser.spy, 'stroke="var(--behall)" stroke-width="1.8" stroke-dasharray="5 4"')}
      ${linje(ser[v], 'stroke="var(--ink)" stroke-width="2.8"')}
      <circle cx="${W - PR + 13}" cy="${ly}" r="7" fill="${NIVAFARG[v - 1]}"/><text x="${W - PR + 13}" y="${ly + 3.5}" text-anchor="middle" style="font:700 10px var(--sans)" fill="#fff">${v}</text>
      <text x="${W - PR + 24}" y="${ly + 4}" class="etikett-linje" fill="var(--ink)">${pct(sist(ser[v])?.[1], 1)}</text>
      <text x="${W - PR + 6}" y="${lsy + 4}" class="etikett-linje" fill="var(--muted)">S&amp;P ${pct(sist(ser.spy)?.[1], 1)}</text>
      <line class="kors" x1="0" x2="0" y1="${PT}" y2="${H - PB}" stroke="var(--muted)" stroke-width="1" style="display:none"/>
    </svg><div class="tips num" style="display:none"></div></div>
    <p class="liten" style="margin:6px 0 0">Tjock linje: nivå ${v}. Tunna färgade: övriga nivåer. Streckad: S&amp;P 500.</p></figure>`;
}
function jmfHover(e) {
  const fig = e.target.closest?.('[data-jmf]'); if (!fig || !S.data) return;
  const alla = [1, 2, 3, 4, 5].filter(i => S.data.nivaer?.[String(i)]), { ser, datum } = jmfData(alla), { W, PL, PR } = JMF;
  const svg = fig.querySelector('svg'), r = svg.getBoundingClientRect(), pt = e.touches ? e.touches[0] : e;
  const x = (pt.clientX - r.left) / r.width * W;
  const i = Math.max(0, Math.min(datum.length - 1, Math.round((x - PL) / (W - PL - PR) * (datum.length - 1))));
  const dag = datum[i], xs = PL + i / (datum.length - 1) * (W - PL - PR);
  const kors = svg.querySelector('.kors'), tips = fig.querySelector('.tips');
  kors.setAttribute('x1', xs); kors.setAttribute('x2', xs); kors.style.display = '';
  const varde = s => (s.find(x => x[0] === dag) || [])[1];
  tips.innerHTML = `<b>${esc(datumText(dag, { weekday: 'short', day: 'numeric', month: 'short' }))}</b>` +
    alla.map(n => `<div class="r ${n === vn() ? 'v' : ''}"><span class="prick-n" style="background:${NIVAFARG[n - 1]}">${n}</span><span>${esc(nivaInfo(n).namn)}</span><span class="${klass(varde(ser[n]))}">${pct(varde(ser[n]), 2)}</span></div>`).join('') +
    `<div class="r"><span></span><span>S&amp;P 500</span><span>${pct(varde(ser.spy), 2)}</span></div>`;
  tips.style.display = ''; const vx = xs / W * r.width;
  tips.style.left = Math.min(Math.max(0, vx - 90), r.width - 178) + 'px';
}
function jmfSlut(e) {
  const fig = e.target.closest?.('[data-jmf]'); if (!fig) return;
  fig.querySelector('.kors').style.display = 'none'; fig.querySelector('.tips').style.display = 'none';
}
const orsakKort = o => ({ 'målet nått': 'take profit', 'stop loss': 'stop loss', 'tidsgräns 10 dagar': 'tidsgräns' }[o] || o || '');

function grafNav(n) {
  const a = n.nav || [], b = n.spy || [];
  if (a.length < 2) return `<p class="liten" style="margin-top:10px">Grafen fylls på för varje handelsdag.</p>`;
  const W = 600, H = 190, alla = a.map(x => x[1]).concat(b.map(x => x[1]));
  const mn = Math.min(...alla), mx = Math.max(...alla), sp = mx - mn || 1;
  const X = i => i / (a.length - 1) * (W - 8) + 4;
  const xy = (s) => s.map((p, i) => `${X(i).toFixed(1)},${(H - 10 - (p[1] - mn) / sp * (H - 20)).toFixed(1)}`).join(' ');
  const dix = Object.fromEntries(a.map((p, i) => [p[0], i]));
  const regel = (n.regelhistorik || []).slice(1).filter(r => dix[r.fran] != null)
    .map(r => `<line x1="${X(dix[r.fran])}" x2="${X(dix[r.fran])}" y1="4" y2="${H - 4}" stroke="var(--brass)" stroke-width="2" stroke-dasharray="6 5" vector-effect="non-scaling-stroke"/>`).join('');
  return `<svg class="graf" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" role="img" aria-label="Modellportföljen jämfört med S&P 500">
    ${regel}<polyline points="${xy(b)}" fill="none" stroke="var(--chart-spy,#9AA8BA)" stroke-width="2.5" vector-effect="non-scaling-stroke"/>
    <polyline points="${xy(a)}" fill="none" stroke="var(--ink)" stroke-width="3" vector-effect="non-scaling-stroke"/></svg>`;
}

function arsStaplar(niva = S.niva) {
  const R = S.data.risk || {}, A = R.ar, c = 'A' + niva, niv = nivaInfo(niva);
  if (!A?.ar?.length) return '';
  const ar = A.ar.map((a, i) => ({ ar: a, niva: A[c][i], spy: A.SPY[i] })).filter(r => ok(r.niva) && ok(r.spy));
  const nk = niv.stats?.OOS, sk = R.spy?.OOS;
  const mx = Math.max(...ar.flatMap(r => [Math.abs(r.niva), Math.abs(r.spy)]));
  const pos = v => `${(50 + v / mx * 50).toFixed(1)}%`;
  const rad = r => {
    const s = (v, k, f) => `<span class="${k}" style="left:${v >= 0 ? '50%' : pos(v)};width:${(Math.abs(v) / mx * 50).toFixed(1)}%;background:${f}"></span>`;
    return `<div class="ar-rad" title="${r.ar}: ${esc(niv.namn)} ${pct(r.niva, 1)}, S&P 500 ${pct(r.spy, 1)}"><span class="num">${r.ar}</span><div class="ar-stapel"><span class="nollinje" style="left:50%"></span>${s(r.niva, '', 'var(--ink)')}${s(r.spy, 's', 'var(--behall)')}</div>
      <span class="num ${klass(r.niva)}" style="text-align:right;font-weight:600">${pct(r.niva, 0)}</span></div>`;
  };
  return `<div class="kort" style="padding:14px 16px">
    ${nk && sk ? `<p style="margin:0 0 10px">2015–2026: <b>${pct(nk.cagr, 1)}</b> per år med största nedgång <b>${pct(nk.mdd, 0)}</b>, mot S&amp;P 500 ${pct(sk.cagr, 1)} och ${pct(sk.mdd, 0)}.</p>` : ''}
    ${ar.map(rad).join('')}<p class="liten" style="margin:10px 0 0">Mörk stapel: ${esc(niv.namn)} (nivå ${niva}). Grå: S&amp;P 500. Backtest på historiska S&amp;P 500-medlemmar, efter kostnader. Siffran till höger är din nivå.</p></div>`;
}

/* Kort beskrivning av en nivå, byggd ur parametrarna. */
const kortNiva = n => `${pct(n.platsvikt, 0, false)} per affär${(n.max_faktor || 1) > 1.001 ? `, bra upp till ${pct(n.platsvikt * n.max_faktor, 1, false).replace(',0 %', ' %')}` : ''}${n.min_poang ? ` · minst ${n.min_poang} poäng` : ''}${(n.brutto_tak || 1) > 1 ? ` · lån upp till ${pct(n.brutto_tak, 0, false)}` : ''}`;
function renderInst() {
  const d = S.data, nv = d.risk?.nivaer || [], niv = nivaInfo(S.niva);
  const ref = nivaInfo(d.risk?.rekommenderad || 3), fe = niv.fore_efter || {}, rfe = ref.fore_efter || {};
  // Ärlig jämförelse: har mer risk gett mer avkastning efter 2015 än den rekommenderade nivån?
  const samre = niv.niva > ref.niva && ok(fe.cagr_efter_2015) && fe.cagr_efter_2015 < rfe.cagr_efter_2015;
  const t10 = niv.tio_ar || {};
  let h = `${sekHuvud(0, 'Risknivå', 'testad 2000–2026')}
    <p>Välj hur mycket risk du vill ta. Högre nivå köper större och kan ge mer avkastning, men också större nedgångar på vägen.</p>
    <div class="niva-val" role="radiogroup">${nv.map(n => {
      const st = n.stats?.Hela;
      return `<button data-niva="${n.niva}" role="radio" aria-pressed="${n.niva === S.niva}" aria-checked="${n.niva === S.niva}">
        <span class="siffra" style="background:${NIVAFARG[n.niva - 1]}">${n.niva}</span>
        <span><b>${esc(n.namn)}</b>${n.rekommenderad ? ' <span class="rek">Rekommenderad</span>' : ''}<br><span class="liten">${esc(kortNiva(n))}</span></span>
        <span class="ut">${st ? `<b>${pct(st.cagr, 0)}/år</b>sämst ${pct(st.mdd, 0)}` : ''}${d.nivaer?.[String(n.niva)] ? `<br><span class="${klass(d.nivaer[String(n.niva)].sammanfattning?.avkastning)}">${pct(d.nivaer[String(n.niva)].sammanfattning?.avkastning, 1)} sedan start</span>` : ''}</span></button>`;
    }).join('')}</div>
    ${samre ? `<div class="info varning" style="margin-top:12px"><b>Mer risk har inte lönat sig på senare år.</b> ${esc(niv.namn)} gav mest före 2015 (${pct(fe.cagr_fore_2015, 0)} per år), men efter 2015 ${pct(fe.cagr_efter_2015, 0)} per år mot ${esc(ref.namn)}s ${pct(rfe.cagr_efter_2015, 0)}, och föll som mest ${pct(fe.mdd_efter_2015, 0)} mot ${pct(rfe.mdd_efter_2015, 0)}.</div>` : ''}
    <div class="kort niva-sum"><div class="niva-sum-t"><b>${esc(niv.namn)}</b> i siffror
      <div class="nyckeltal"><span><small>Per år</small><b class="num">${pct(niv.stats?.Hela?.cagr, 0)}</b></span><span><small>Största fall</small><b class="num">${pct(niv.stats?.Hela?.mdd, 0)}</b></span><span><small>Vinner</small><b class="num">${pct(niv.stats?.OOS?.traff, 0, false)}</b></span></div></div>
      ${las('Alla siffror och grafen', `<p class="liten" style="margin:0 0 6px">${esc((niv.beskrivning || '').replace(/^Rekommenderad\.\s*/, ''))}</p>
      <dl class="rader" style="margin:6px 0 0;padding:0">
        <div><dt>Avkastning</dt><dd class="num">${pct(niv.stats?.Hela?.cagr, 0)} per år<small>2000–2026 · före 2015 ${pct(fe.cagr_fore_2015, 0)}, efter 2015 ${pct(fe.cagr_efter_2015, 0)} per år</small></dd></div>
        <div><dt>Största nedgång</dt><dd class="num">${pct(niv.stats?.Hela?.mdd, 0)}<small>Sämsta månad ${pct(niv.stats?.Hela?.samsta_manad, 0)}</small></dd></div>
        ${ok(t10.median) ? `<div><dt>Tio år framåt</dt><dd class="num">${pct(t10.median, 0)} per år i mitten<small>1 fall på 20 under ${pct(t10.p05, 0)} per år · risk att någon gång tappa hälften ${pct(t10.risk_nedgang_50, 0, false)} (simulering ur historiken)</small></dd></div>` : ''}
        <div><dt>Affärer</dt><dd class="num">ca ${nf(niv.stats?.OOS?.affarer_ar, 0)} per år<small>Vinner ${pct(niv.stats?.OOS?.traff, 0, false)} av gångerna, snitt ${pct(niv.stats?.OOS?.snitt_affar, 1)} (2015–2026)</small></dd></div>
        <div><dt>Storlek per affär</dt><dd class="num">${pct(niv.platsvikt, 0, false)} av kapitalet<small>${(niv.max_faktor || 1) > 1.001 ? `Bra affärer upp till ${pct(niv.platsvikt * niv.max_faktor, 0, false)}, svaga mindre. ` : ''}Högst ${nf(niv.platser)} samtidigt, ${nf(niv.max_nya_per_dag)} nya per dag${niv.vol_mal ? '. Mindre när hela börsen svänger mycket' : ''}</small></dd></div>
        <div><dt>Vilka affärer</dt><dd>${niv.min_poang ? `Säkerhetspoäng minst ${niv.min_poang}` : 'Alla signaler'}<small>Högst poäng köps först</small></dd></div>
        <div><dt>Indexfond</dt><dd class="num">${nf(niv.karna_mult, 1)}× Motvikts andel<small>Högst ${pct(niv.brutto_tak, 0, false)} av kapitalet investerat totalt</small></dd></div>
        <div><dt>Stop loss</dt><dd>${nf(niv.stop?.k ?? 4, 0)} × ATR<small>Fyra normala dagsrörelser under köpkursen, på stängning</small></dd></div>
        <div><dt>Hävstång</dt><dd>${(niv.brutto_tak || 1) > 1 ? `Ja, upp till ${pct(niv.brutto_tak, 0, false)} investerat<small>Lån via mäklaren när aktieaffärerna och indexfonden tillsammans är mer än kapitalet. I snitt ${pct(niv.stats?.Hela?.lan_snitt, 0, false)} lånat, som mest ${pct(niv.stats?.Hela?.lan_max, 0, false)}.</small>` : (niv.max_faktor || 1) > 1.001 ? 'Inget lån<small>Bra affärer köps större i stället</small>' : 'Nej'}</dd></div>
      </dl>
      ${kurvGraf()}`)}
    </div>
    <div class="falt"><label for="kapital">Ditt kapital för strategin (kr)</label>
      <input id="kapital" type="text" inputmode="numeric" value="${esc(nf(S.kapital))}"></div>
    <p class="liten">Används för att räkna ut antal aktier och belopp. Det lämnar aldrig telefonen.</p>`;
  h += `<div class="sek">${sekHuvud(1, 'Notiser')}<div id="notis-ruta">${notisRuta()}</div></div>`;
  h += `<div class="sek" id="maklare">${sekHuvud(2, 'Mäklare och avgifter')}<p>Välj var du handlar, så visar appen vad som blir kvar av varje affär.</p>${renderMaklare()}</div>`;
  const tp = d.risk?.take_profit || {}, kv = d.risk?.sakerhet?.kvintiler || [];
  const q1 = kv.find(x => x.kvintil === 1), q5 = kv.find(x => x.kvintil === 5);
  const reg = d.regler?.versioner || [];
  h += `<div class="sek" id="strategin">${sekHuvud(3, 'Så fungerar strategin')}<div class="grupp">
    ${las('Motvikt i korthet', `<p><b>Motvikt</b> köper S&amp;P 500-bolag som har fallit kraftigt på kort tid, men bara när marknaden är orolig (VIX över 20). Sådana fall brukar studsa tillbaka inom några dagar.</p>`)}
    ${las('Köp och sälj', `<p><b>Köp</b> sker på stängningskursen samma dag som signalen. <b>Sälj</b> sker första dag aktien stänger över föregående dags högsta (take profit). Ett fast kursmål testades men gav inte bättre resultat. En typisk affär säljs med ${pct(tp.median_vinst_pct, 1)} efter ${nf(tp.median_dagar, 0)} dagar.</p>`, { sv: ok(tp.median_dagar) ? `${nf(tp.median_dagar, 0)} dagar` : '' })}
    ${las('Stop loss', `<p>Faller aktien och stänger mer än fyra normala dagsrörelser under köpkursen säljs den. Det händer sällan och skyddar mot enstaka ras. Efter 10 handelsdagar säljs aktien oavsett.</p>`)}
    ${las('S&amp;P 500-fonden', `<p>En del av kapitalet kan ligga i en <b>S&amp;P 500-fond</b> när indexet är i upptrend. Den delen kliver ur i nedtrender.</p>`)}
    ${las('Säkerhetspoäng', `<p>Varje köpsignal får 0–100 poäng ur hur mycket aktien rört sig de senaste 20 dagarna, dagsrörelsen i procent av kursen och hur nära dagens botten den stängde. Poängen ställdes in på 2000–2014 och höll sedan 2015–2026${q1 && q5 ? `: femtedelen med högst poäng gav i snitt ${pct(q5.snitt, 1)} per affär, femtedelen med lägst ${pct(q1.snitt, 1)}` : ''}. Högst poäng köps först, bra affärer köps större och varje nivå har en lägsta poäng.</p>`)}
    ${las('Hävstång', `<p>Bara nivå 3 (Standard) lånar, och bara när aktieaffärerna och indexfonden tillsammans är mer än kapitalet, upp till 150 % investerat. Mer lån eller större indexfond klarade inte testerna. Lån i ISK räknas som insättning och höjer skatten.</p>`)}
    ${reg.length > 1 ? las('Regelversioner', `<p>${reg.map(x => `${esc(x.namn)} från ${esc(datumText(x.fran, { day: 'numeric', month: 'long', year: 'numeric' }))}`).join(', ')}. Allt som bokfördes före ett regelbyte står kvar som det blev och räknas aldrig om.</p>`, { sv: esc(reg.at(-1).version || '') }) : ''}
    ${las('Mäklare och kostnader', `<p>Handla via Interactive Brokers med USD på kontot. Med 0,25 % courtage per affär (vanligt hos svenska nätmäklare) försvinner ungefär halva avkastningen. Siffrorna är backtest på historiska S&amp;P 500-medlemmar efter kostnader, inte en garanti.</p>`)}
  </div></div>`;
  h += `<div class="sek">${sekHuvud(4, 'Visning')}
    <button class="knapp sek2 full" id="stor-text">${document.documentElement.classList.contains('stor') ? 'Normal text' : 'Större text'}</button>
    <div class="falt"><label for="finnhub">Realtidskurser (valfritt): Finnhub-nyckel</label>
      <input id="finnhub" type="password" autocomplete="off" value="${esc(LS.get('finnhub', ''))}" placeholder="Lämna tomt för kurser varannan minut"></div>
    ${PREVIEW ? '' : '<button class="knapp sek2 full" id="las-om">Lås appen (byt familjekod)</button>'}</div>`;
  if (!PREVIEW || S.data.halsa) h += `<div class="sek" id="drift">${sekHuvud(5, 'Drift')}${driftRader()}</div>`;
  return h;
}
/* Inställningar har två lägen: inställningarna och Testade strategier. */
function renderMer() {
  const t = uv('mer') === 'testat';
  $('#v-mer').innerHTML = vaxel('mer') + (t ? renderTestat() : renderInst());
  if (t) hamtaTestat();
}
function renderTestat() {
  const d = S.data, rek = d.risk?.rekommenderad || 3, ref = nivaInfo(rek), fe = ref.fore_efter || {}, spy = d.risk?.spy || {};
  const ver = d.regler?.versioner || [], forst = ver[0], sist = ver.at(-1), oos = ref.stats?.OOS || {};
  const dag = x => esc(datumText(x, { day: 'numeric', month: 'short', year: 'numeric' }));
  return `${sekHuvud(0, 'Testade strategier', 'arkiv')}
    <p>Strategierna vi har prövat. Bara det som håller kommer in i appen, resten sparas här.</p>
    <div class="sek">${sekHuvud(1, 'Används i appen')}
    <ul class="lista arkiv"><li><div class="arkiv-rad anvands"><span class="arkiv-text"><span class="stampel ok">Höll</span>
      <span class="n1">Motvikt${sist ? ' ' + esc(sist.version || '') : ''}</span>
      <span class="n2">Återgång i S&amp;P 500 · i appen sedan ${forst ? dag(forst.fran) : '17 dec 2026'}${ver.length > 1 ? ` · regler ${esc(sist.version)} från ${dag(sist.fran)}` : ''}</span>
      <span class="arkiv-tal">
        <span><small>2000–2014</small><b class="num">${pct(fe.cagr_fore_2015, 1)}</b><small>per år, nivå ${rek} · index ${pct(spy.IS?.cagr, 1)}</small></span>
        <span><small>2015–2026 (låst test)</small><b class="num">${pct(fe.cagr_efter_2015, 1)}</b><small>per år, nivå ${rek} · index ${pct(spy.OOS?.cagr, 1)}</small></span></span>
      </span></div>
      ${las('Varför den höll', `<p>Reglerna låstes innan testet. Grundregeln klarade alla fyra förregistrerade krav på aktier den aldrig hade sett. Efter 2015 vann nivå ${rek} ${pct(oos.traff, 0, false)} av affärerna, och slog index även när köpet görs en dag senare (${pct(fe.cagr_efter_2015_1_dag_sen, 1)} per år). Backtest efter kostnader, ingen garanti.</p>`)}
      <button class="rad-lank" data-uv="mer:inst" data-till="strategin"><span>Så fungerar strategin</span><i aria-hidden="true"></i></button></li></ul></div>
    <div class="sek arkiv-sek">${sekHuvud(2, 'Höll inte', 'ger inga köpsignaler')}
      <div id="testat-lista">${testatHtml()}</div></div>
    <div class="sek">${sekHuvud(3, 'Så testar vi')}<div class="grupp">
      ${las('1. Skriv ner reglerna först', '<p>Köp, sälj och vad som räknas som godkänt bestäms innan vi tittar på resultatet.</p>')}
      ${las('2. Ställ in på äldre år', '<p>Regeln får justeras på 2000–2014.</p>')}
      ${las('3. Testa en gång på nya år', '<p>2015–2026 används bara en gång, som ett låst prov.</p>')}
      ${las('4. Jämför med index och slumpen', '<p>Efter courtage ska regeln slå indexfonden och slumpvis valda affärer, även om man handlar en dag senare.</p>')}
    </div></div>`;
}

/* ---------------------------------------------------------------- testade strategier (arkiv, docs/testat/) */
async function hamtaTestat() {
  if (S.testat !== undefined) return;
  S.testat = null;
  try {
    if (window.MNC_TESTAT) S.testat = window.MNC_TESTAT;
    else { const r = await fetch('testat/testat.json', { cache: 'no-cache' }); if (r.ok) S.testat = await r.json(); }
  } catch { S.testat = undefined; }
  const el = $('#testat-lista'); if (el) el.innerHTML = testatHtml();
}
function testatHtml() {
  const L = S.testat?.rapporter;
  if (!L) return S.testat === null ? '<p class="liten">Hämtar arkivet…</p>' : '';
  const dag = (x, o) => esc(datumText(x, o));
  return `<ul class="lista arkiv">${L.map(r => `<li><a class="arkiv-rad" href="${PREVIEW ? '#testat' : esc(r.url)}" ${PREVIEW ? 'data-forhand="1"' : ''}>
      <span class="arkiv-text"><span class="stampel">${esc(r.utfall)}</span>
        <span class="n1">${esc(r.namn)}</span>
        <span class="n2">${esc(r.typ)} · testad ${dag(r.testad, { day: 'numeric', month: 'short', year: 'numeric' })} · kurser t.o.m. ${dag(r.kurser_till, { day: 'numeric', month: 'short' })}</span>
        <span class="arkiv-tal">${(r.nyckeltal || []).map(k => `<span><small>${esc(k.etikett)}</small><b class="num">${esc(k.varde)}</b><small>${esc(k.under || '')}</small></span>`).join('')}</span>
        <span class="las-mer">${PREVIEW ? 'Rapporten öppnas i den riktiga appen' : 'Läs rapporten ›'}</span></span></a></li>`).join('')}</ul>`;
}

/* Tillväxt för vald nivå mot S&P 500, 2000–2026 (logaritmisk skala), övriga nivåer som tunna grå linjer. */
function kurvGraf() {
  const k = S.data?.risk?.kurvor; if (!k?.datum?.length) return '';
  const W = 340, H = 190, PL = 2, PR = 62, PT = 8, PB = 20, n = k.datum.length;
  const alla = ['A1', 'A2', 'A3', 'A4', 'A5', 'SPY'].flatMap(c => k[c]);
  const lmn = Math.log(Math.min(...alla)), lmx = Math.log(Math.max(...alla));
  const X = i => PL + i / (n - 1) * (W - PL - PR), Y = v => PT + (lmx - Math.log(v)) / (lmx - lmn) * (H - PT - PB);
  const linje = (c, attr) => `<polyline points="${k[c].map((v, i) => `${X(i).toFixed(1)},${Y(v).toFixed(1)}`).join(' ')}" fill="none" ${attr} vector-effect="non-scaling-stroke"/>`;
  const vald = 'A' + S.niva, sista = n - 1;
  const ar = [2000, 2010, 2020].map(a => { const i = k.datum.findIndex(d => d.startsWith(String(a))); return i < 0 ? '' :
    `<line x1="${X(i)}" x2="${X(i)}" y1="${PT}" y2="${H - PB}" stroke="var(--rule)" stroke-width="1"/><text x="${X(i) + 3}" y="${H - 6}" class="axel">${a}</text>`; }).join('');
  const etik = (c, txt, farg) => `<text x="${X(sista) + 6}" y="${Y(k[c][sista]) + 4}" class="etikett-linje" fill="${farg}">${esc(txt)}</text>`;
  const ya = Y(k[vald][sista]), ys = Y(k.SPY[sista]);
  const tv = Math.abs(ya - ys) < 16 ? (ya < ys ? [ya, ys + 16 - (ys - ya)] : [ya, ys - 16 + (ya - ys)]) : [ya, ys];
  return `<figure class="kurva" data-kurva style="margin:14px 0 0">
    <figcaption class="liten" style="margin-bottom:6px">Så hade 1 krona vuxit 2000–2026 (backtest, logaritmisk skala)</figcaption>
    <div style="position:relative"><svg class="graf" viewBox="0 0 ${W} ${H}" role="img" aria-label="Nivå ${S.niva} mot S&P 500 2000–2026">
      ${ar}
      ${['A1', 'A2', 'A3', 'A4', 'A5'].filter(c => c !== vald).map(c => linje(c, 'stroke="var(--rule)" stroke-width="1.5"')).join('')}
      ${linje('SPY', 'stroke="var(--behall)" stroke-width="2" stroke-dasharray="5 4"')}
      ${linje(vald, 'stroke="var(--ink)" stroke-width="2.5"')}
      <text x="${X(sista) + 6}" y="${tv[0] + 4}" class="etikett-linje" fill="var(--ink)">${nf(k[vald][sista], 1)} kr</text>
      <text x="${X(sista) + 6}" y="${tv[1] + 4}" class="etikett-linje" fill="var(--muted)">S&amp;P ${nf(k.SPY[sista], 1)} kr</text>
      <line class="kors" x1="0" x2="0" y1="${PT}" y2="${H - PB}" stroke="var(--muted)" stroke-width="1" style="display:none"/>
    </svg><div class="tips num" style="display:none"></div></div>
    <p class="liten" style="margin:6px 0 0">Tjock linje: ${esc(nivaInfo(S.niva).namn)}. Streckad: S&amp;P 500. Grått: övriga nivåer. Dra fingret över grafen för värden.</p></figure>`;
}
function kurvHover(e) {
  const fig = e.target.closest?.('[data-kurva]'); if (!fig) return;
  const k = S.data.risk.kurvor, svg = fig.querySelector('svg'), r = svg.getBoundingClientRect();
  const W = 340, PL = 2, PR = 62, n = k.datum.length;
  const pt = e.touches ? e.touches[0] : e;
  const x = (pt.clientX - r.left) / r.width * W;
  const i = Math.max(0, Math.min(n - 1, Math.round((x - PL) / (W - PL - PR) * (n - 1))));
  const kors = svg.querySelector('.kors'), tips = fig.querySelector('.tips');
  const xs = PL + i / (n - 1) * (W - PL - PR);
  kors.setAttribute('x1', xs); kors.setAttribute('x2', xs); kors.style.display = '';
  const [ar, man] = k.datum[i].split('-');
  tips.innerHTML = `<b>${esc(datumText(`${ar}-${man}-15`, { month: 'short', year: 'numeric' }))}</b><br>${esc(nivaInfo(S.niva).namn)}: ${nf(k['A' + S.niva][i], 2)} kr<br>S&amp;P 500: ${nf(k.SPY[i], 2)} kr`;
  tips.style.display = ''; const vx = xs / W * r.width;
  tips.style.left = Math.min(Math.max(0, vx - 70), r.width - 150) + 'px';
}
function kurvSlut(e) {
  const fig = e.target.closest?.('[data-kurva]'); if (!fig) return;
  fig.querySelector('.kors').style.display = 'none'; fig.querySelector('.tips').style.display = 'none';
}

/* ---------------------------------------------------------------- Ferrarimålet
   Hur lång tid tills kapitalet räcker till en begagnad Ferrari 812 Superfast. Strategiernas testade
   månadsavkastning räknas om till kronor med dollarkursen månad för månad. 2 000 framtider dras ur de
   verkliga månaderna i block om i snitt ett år (så att dåliga perioder hänger ihop), samma dragning för
   alla strategier. Svaret är ett spann: med tur (var tionde), troligast (mitten) och med otur (var tionde). */
const FN = 2000, FM = 600, FK = FM / 3 + 1;
const FERR = { info: undefined, bas: null, idx: null, res: null };
const FV = Object.assign({ start: 500000, spar: 5000, pris: null, prisar: 0, scen: 'halva', skatt: true, strat: null }, LS.get('ferrari', {}));
const fSpara = () => LS.set('ferrari', FV);
const FSCEN = {
  som: { namn: 'Som testet', k: 1, text: 'Strategin ger lika mycket mer än index som i testet 2001–2026.' },
  halva: { namn: 'Halva försprånget', k: 0.5, text: 'Strategin ger bara hälften så mycket mer än index som i testet. Förvalt, eftersom verkligheten nästan alltid blir sämre än ett test.' },
  inget: { namn: 'Inget försprång', k: 0, text: 'Strategin ger i snitt bara lika mycket som index, men svänger som i testet. Så ser det ut om fördelen försvinner.' },
};
const fStrat = () => {
  const L = [{ id: 'SPY', namn: 'Indexfond', under: 'S&P 500', farg: 'var(--behall)' }];
  [1, 2, 3, 4, 5].forEach(i => L.push({ id: 'A' + i, niva: i, namn: nivaInfo(i).namn || 'Nivå ' + i, under: 'Nivå ' + i, farg: NIVAFARG[i - 1] }));
  return L;
};
const fVald = () => { const v = FV.strat || 'A' + S.niva; return FERR.bas?.L[v] ? v : 'A3'; };
const mkr = x => !ok(x) ? '–' : x >= 1e6 ? nf(x / 1e6, x >= 1e7 ? 0 : 1) + ' Mkr' : nf(Math.round(x / 1000)) + ' tkr';
const arTal = m => { const v = m < 120 ? Math.round(m / 6) / 2 : Math.round(m / 12); return nf(v, v % 1 ? 1 : 0); };
const arText = m => !isFinite(m) ? 'mer än 50 år' : m === 0 ? 'i dag' : m < 12 ? `${m} mån` : `${arTal(m)} år`;
const axM = v => v === 0 ? '0' : v >= 1e6 ? nf(v / 1e6, (v / 1e6) % 1 ? 1 : 0) + ' M' : nf(v / 1000) + ' t';
function fManad(m) {
  const d0 = S.data?.tider?.idag || new Date().toISOString().slice(0, 10);
  const [y, mo] = d0.split('-').map(Number), t = y * 12 + mo - 1 + m;
  return { ar: Math.floor(t / 12), man: t % 12 + 1 };
}
const fNar = (m, opt = { month: 'long', year: 'numeric' }) => {
  if (!isFinite(m)) return 'inte inom 50 år';
  const { ar, man } = fManad(m); return datumText(`${ar}-${String(man).padStart(2, '0')}-15`, opt);
};

async function hamtaFerrari() {
  if (FERR.info !== undefined) return;
  FERR.info = null;
  try {
    if (window.MNC_FERRARI) FERR.info = window.MNC_FERRARI;
    else { const r = await fetch('mal/ferrari.json', { cache: 'no-cache' }); if (r.ok) FERR.info = await r.json(); }
  } catch {}
  if (!FERR.info) FERR.info = false;
  if (uv('portfolj') === 'ferrari') renderPortfolj();
}

function ferrBas() {
  const k = S.data?.risk?.kurvor, fx = FERR.info?.usdsek; if (!k?.datum?.length || !fx) return null;
  const nyckel = `${k.datum.length}:${k.datum.at(-1)}:${fx.datum.at(-1)}:${k.A3?.at(-1)}`;
  if (FERR.bas?.nyckel === nyckel) return FERR.bas;
  const f = {}; fx.datum.forEach((d, i) => { f[d] = fx.kurs[i]; });
  const rader = []; for (let i = 1; i < k.datum.length; i++) if (f[k.datum[i]] && f[k.datum[i - 1]]) rader.push(i);
  const L = {}, medel = {};
  ['SPY', 'A1', 'A2', 'A3', 'A4', 'A5'].forEach(s => {
    if (!k[s]) return;
    L[s] = Float64Array.from(rader, i => Math.log(k[s][i] / k[s][i - 1] * f[k.datum[i]] / f[k.datum[i - 1]]));
    medel[s] = L[s].reduce((a, b) => a + b, 0) / L[s].length;
  });
  FERR.bas = { nyckel, L, medel, fran: k.datum[rader[0]], till: k.datum[rader.at(-1)], n: rader.length }; FERR.res = null;
  return FERR.bas;
}
function ferrIdx(T) {
  if (FERR.idx?.T === T) return FERR.idx.a;
  let s = 812;
  const rnd = () => { s = (s + 0x6D2B79F5) >>> 0; let t = s; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  const a = new Uint16Array(FN * FM);
  for (let p = 0; p < FN; p++) {
    let c = Math.floor(rnd() * T);
    for (let m = 0; m < FM; m++) { a[p * FM + m] = c; c = rnd() < 1 / 12 ? Math.floor(rnd() * T) : (c + 1) % T; }
  }
  FERR.idx = { T, a }; return a;
}
const fKv = (sorted, q) => sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(q * (sorted.length - 1))))];

function ferrRakna() {
  const bas = ferrBas(); if (!bas || !FERR.info) return null;
  const pris0 = FV.pris || FERR.info.pris_forval, gp = FV.prisar / 100, k = (FSCEN[FV.scen] || FSCEN.halva).k;
  const isk = FERR.info.isk || {}, sk = FV.skatt ? (isk.skatt || 0) / 12 : 0, fri = isk.fribelopp || 0, vald = fVald();
  const nyckel = JSON.stringify([bas.nyckel, FV.start, FV.spar, pris0, gp, k, sk, fri, vald]);
  if (FERR.res?.nyckel === nyckel) return FERR.res;
  const idx = ferrIdx(bas.n), pris = Float64Array.from({ length: FM + 1 }, (_, m) => pris0 * (1 + gp) ** (m / 12));
  const res = { nyckel, pris0, pris, vald, k, strat: {} };
  for (const s of Object.keys(bas.L)) {
    const adj = s === 'SPY' ? 0 : (1 - k) * (bas.medel[s] - bas.medel.SPY);
    const g = Float64Array.from(bas.L[s], l => Math.exp(l - adj));
    const tid = new Float64Array(FN), ras = new Float64Array(FN), hel = s === vald, kv = hel ? new Float64Array(FN * FK) : null;
    for (let p = 0; p < FN; p++) {
      let K = FV.start, W = 1, topp = 1, dd = 0, T = FV.start >= pris0 ? 0 : Infinity;
      const o = p * FM; if (hel) kv[p * FK] = K;
      for (let m = 0; m < FM; m++) {
        const r = g[idx[o + m]]; K *= r; W *= r;
        if (sk && K > fri) K -= sk * (K - fri);
        K += FV.spar;
        if (T === Infinity) { if (W > topp) topp = W; else if (W / topp - 1 < dd) dd = W / topp - 1; if (K >= pris[m + 1]) T = m + 1; }
        if (hel) { if ((m + 1) % 3 === 0) kv[p * FK + (m + 1) / 3] = K; } else if (T !== Infinity) break;
      }
      tid[p] = T; ras[p] = dd;
    }
    const ts = Float64Array.from(tid).sort(), rs = Float64Array.from(ras).sort();
    const inom = mån => tid.reduce((a, t) => a + (t <= mån ? 1 : 0), 0) / FN;
    const r = { t10: fKv(ts, .1), t25: fKv(ts, .25), t50: fKv(ts, .5), t75: fKv(ts, .75), t90: fKv(ts, .9),
      inom5: inom(60), inom10: inom(120), inom20: inom(240), ras50: fKv(rs, .5), ras90: fKv(rs, .1),
      cagr: Math.exp((bas.medel[s] - adj) * 12) - 1 };
    if (hel) {
      r.band = [];
      const kol = new Float64Array(FN);
      for (let q = 0; q < FK; q++) {
        for (let p = 0; p < FN; p++) kol[p] = kv[p * FK + q];
        kol.sort(); r.band.push([fKv(kol, .1), fKv(kol, .25), fKv(kol, .5), fKv(kol, .75), fKv(kol, .9)]);
      }
    }
    res.strat[s] = r;
  }
  FERR.res = res; return res;
}

/* Spannet för vald strategi: kapitalet över tid (band 10–90 och 25–75, linje i mitten) mot bilens pris. */
function ferrFan(res) {
  const s = res.strat[res.vald], st = fStrat().find(x => x.id === res.vald);
  const W = 340, H = 214, PL = 44, PR = 10, PT = 14, PB = 22;
  const slut = Math.min(FM, Math.max(120, Math.ceil((isFinite(s.t90) ? s.t90 : FM) * 1.15 / 12) * 12));
  const nq = slut / 3, ymax0 = Math.max(res.pris[slut] * 1.55, FV.start * 1.2, 1);
  const steg = [1e5, 2e5, 5e5, 1e6, 2e6, 5e6, 1e7, 2e7, 5e7].find(x => ymax0 / x <= 5) || 1e8, ymax = Math.ceil(ymax0 / steg) * steg;
  const X = m => PL + m / slut * (W - PL - PR), Y = v => PT + (1 - Math.min(v, ymax * 3) / ymax) * (H - PT - PB);
  const b = s.band.slice(0, nq + 1);
  const yta = (lo, hi) => `${b.map((v, q) => `${X(q * 3).toFixed(1)},${Y(v[hi]).toFixed(1)}`).join(' ')} ${b.map((v, q) => `${X(q * 3).toFixed(1)},${Y(v[lo]).toFixed(1)}`).reverse().join(' ')}`;
  let ax = '';
  for (let v = 0; v <= ymax + 1; v += steg) ax += `<line x1="${PL}" x2="${W - PR}" y1="${Y(v)}" y2="${Y(v)}" stroke="var(--rule)" stroke-width="1"/><text x="${PL - 6}" y="${Y(v) + 4}" class="axel" text-anchor="end">${axM(v)}</text>`;
  const arSteg = slut <= 144 ? 2 : slut <= 300 ? 5 : 10, a0 = fManad(0).ar;
  for (let a = Math.ceil((a0 + 1) / arSteg) * arSteg; ; a += arSteg) {
    const m = (a - a0) * 12 - (fManad(0).man - 1); if (m > slut) break; if (m < 6) continue;
    ax += `<line x1="${X(m)}" x2="${X(m)}" y1="${H - PB}" y2="${H - PB + 4}" stroke="var(--muted)" stroke-width="1"/><text x="${X(m)}" y="${H - 6}" class="axel" text-anchor="middle">${a}</text>`;
  }
  const prisLinje = `<polyline points="${Array.from({ length: nq + 1 }, (_, q) => `${X(q * 3).toFixed(1)},${Y(res.pris[q * 3]).toFixed(1)}`).join(' ')}" fill="none" stroke="var(--brass)" stroke-width="2" stroke-dasharray="6 4"/>`;
  const iT = t => isFinite(t) && t <= slut;
  const spann = iT(s.t10) ? `<line x1="${X(s.t10)}" x2="${X(Math.min(isFinite(s.t90) ? s.t90 : slut, slut))}" y1="${Y(res.pris[Math.min(slut, Math.round(s.t50) || 0)])}" y2="${Y(res.pris[Math.min(slut, Math.round(s.t50) || 0)])}" stroke="var(--brass)" stroke-width="6" stroke-linecap="round" opacity=".45"/>` : '';
  const prick = iT(s.t50) && s.t50 > 0 ? (() => { const x = X(s.t50), y = Y(res.pris[s.t50]); const txt = `Troligast ${fNar(s.t50, { month: 'short', year: 'numeric' })}`;
    const tx = Math.min(Math.max(x, PL + 60), W - PR - 60);
    return `<circle cx="${x}" cy="${y}" r="6" fill="var(--brass)" stroke="var(--surface)" stroke-width="2.5"/><text x="${tx}" y="${y - 12}" class="etikett-linje halo" text-anchor="middle" fill="var(--brass-text)">${esc(txt)}</text>`; })() : '';
  const pt = Y(res.pris[0]);
  return `<figure class="kurva fan" data-fan style="margin:0">
    <div style="position:relative"><svg class="graf" viewBox="0 0 ${W} ${H}" role="img" aria-label="Kapitalet över tid med ${esc(st.namn)} mot Ferrarins pris. Troligast framme ${esc(fNar(s.t50))}, med tur ${esc(fNar(s.t10))}, med otur ${esc(fNar(s.t90))}.">
      <defs><clipPath id="fan-klipp"><rect x="${PL}" y="${PT}" width="${W - PL - PR}" height="${H - PT - PB}"/></clipPath></defs>
      ${ax}
      <g clip-path="url(#fan-klipp)">
        <polygon points="${yta(0, 4)}" fill="${st.farg}" opacity=".14"/>
        <polygon points="${yta(1, 3)}" fill="${st.farg}" opacity=".24"/>
        <polyline points="${b.map((v, q) => `${X(q * 3).toFixed(1)},${Y(v[2]).toFixed(1)}`).join(' ')}" fill="none" stroke="${st.farg}" stroke-width="2.5" stroke-linejoin="round"/>
        ${prisLinje}${spann}
      </g>
      ${prick}
      ${(() => { const vanster = !(iT(s.t50) && X(s.t50) < PL + 130); return `<text x="${vanster ? PL + 4 : W - PR}" y="${pt + (pt < PT + 30 ? 16 : -7)}" class="etikett-linje halo" text-anchor="${vanster ? 'start' : 'end'}" fill="var(--brass-text)">Ferrarin ${esc(mkr(res.pris[0]))}</text>`; })()}
      <line class="kors" x1="0" x2="0" y1="${PT}" y2="${H - PB}" stroke="var(--muted)" stroke-width="1" style="display:none"/>
    </svg><div class="tips num" style="display:none"></div></div>
    <div class="expo-leg" style="margin-top:8px"><span><i style="background:${st.farg}"></i>Troligast</span><span><i style="background:${st.farg};opacity:.4"></i>Hälften av framtiderna</span><span><i style="background:${st.farg};opacity:.2"></i>8 av 10</span><span><i style="background:var(--brass)"></i>Ferrarins pris</span></div>
  </figure>`;
}
function fanHover(e) {
  const fig = e.target.closest?.('[data-fan]'); if (!fig || !FERR.res) return;
  const res = FERR.res, s = res.strat[res.vald], svg = fig.querySelector('svg'), r = svg.getBoundingClientRect();
  const W = 340, PL = 44, PR = 10, slut = Math.min(FM, Math.max(120, Math.ceil((isFinite(s.t90) ? s.t90 : FM) * 1.15 / 12) * 12));
  const pt = e.touches ? e.touches[0] : e, x = (pt.clientX - r.left) / r.width * W;
  const q = Math.max(0, Math.min(slut / 3, Math.round((x - PL) / (W - PL - PR) * slut / 3))), m = q * 3, xs = PL + m / slut * (W - PL - PR);
  const kors = svg.querySelector('.kors'), tips = fig.querySelector('.tips'), v = s.band[q];
  kors.setAttribute('x1', xs); kors.setAttribute('x2', xs); kors.style.display = '';
  tips.innerHTML = `<b>${esc(fNar(m, { month: 'short', year: 'numeric' }))}</b> · om ${esc(arText(m))}<br>Troligast <b>${mkr(v[2])}</b><br>8 av 10: ${axM(v[0]).replace(' M', '')}–${mkr(v[4])}<br>Ferrarin ${mkr(res.pris[m])}`;
  tips.style.display = ''; const vx = xs / W * r.width; tips.style.left = Math.min(Math.max(0, vx - 80), r.width - 170) + 'px';
}
function fanSlut(e) {
  const fig = e.target.closest?.('[data-fan]'); if (!fig) return;
  fig.querySelector('.kors').style.display = 'none'; fig.querySelector('.tips').style.display = 'none';
}

/* Alla strategier på samma skala: år till Ferrarin. Tunt streck = 8 av 10 framtider, tjockt = hälften, prick = troligast. */
function ferrJmf(res) {
  const L = fStrat().filter(x => res.strat[x.id]);
  const max = Math.min(50, Math.max(10, Math.ceil(Math.max(...L.map(x => { const t = res.strat[x.id].t90; return isFinite(t) ? t / 12 : 50; })) / 5) * 5));
  const P = ar => Math.min(100, ar / max * 100), tick = max <= 15 ? 5 : max <= 30 ? 10 : 10;
  const linjer = Array.from({ length: Math.floor(max / tick) + 1 }, (_, i) => `<i class="fl" style="left:${P(i * tick)}%"></i>`).join('');
  const rad = x => {
    const r = res.strat[x.id], a = t => isFinite(t) ? t / 12 : 99, pil = !isFinite(r.t90) || a(r.t90) > max;
    return `<button class="f-rad" data-fstrat="${x.id}" role="radio" aria-checked="${x.id === res.vald}" aria-pressed="${x.id === res.vald}"
      aria-label="${esc(x.namn)}: troligast ${esc(arText(r.t50))}, med tur ${esc(arText(r.t10))}, med otur ${esc(arText(r.t90))}">
      <span class="f-namn"><b>${esc(x.namn)}</b><small>${esc(x.under)}${x.niva === S.niva ? ' · din nivå' : ''}</small></span>
      <span class="f-spar">${linjer}
        <i class="f-w" style="left:${P(a(r.t10))}%;width:${P(a(r.t90)) - P(a(r.t10))}%;background:${x.farg}"></i>
        <i class="f-b" style="left:${P(a(r.t25))}%;width:${Math.max(1.5, P(a(r.t75)) - P(a(r.t25)))}%;background:${x.farg}"></i>
        <i class="f-p" style="left:${P(a(r.t50))}%;background:${x.farg}"></i>${pil ? '<i class="f-pil">›</i>' : ''}</span>
      <span class="f-v num">${isFinite(r.t50) ? (r.t50 === 0 ? 'nu' : arTal(r.t50) + ' år') : '50+ år'}</span></button>`;
  };
  return `<div class="f-jmf" role="radiogroup" aria-label="Välj strategi">${L.map(rad).join('')}
    <div class="f-axel"><span></span><span class="f-spar">${Array.from({ length: Math.floor(max / tick) + 1 }, (_, i) => `<small style="left:${P(i * tick)}%">${i * tick}${i === Math.floor(max / tick) ? ' år' : ''}</small>`).join('')}</span><span></span></div></div>`;
}

function ferrHero(res) {
  const s = res.strat[res.vald], st = fStrat().find(x => x.id === res.vald), info = FERR.info;
  if (!FV.start && !FV.spar) return `<div class="kort f-hero"><div class="f-mal">${esc(info.modell)}</div><h3>Lägg in ett startkapital eller ett månadssparande</h3><p class="liten">Utan pengar i botten eller sparande kommer man aldrig fram.</p></div>`;
  if (s.t50 === 0) return `<div class="kort f-hero"><div class="f-mal">${esc(info.modell)} · ${esc(mkr(res.pris0))}</div><div class="f-stor">I dag</div><p>Du har redan råd. Startkapitalet räcker till bilen.</p></div>`;
  const om = isFinite(s.t50) ? `om ungefär <b class="num">${arTal(s.t50)}</b> år` : 'inte inom 50 år';
  return `<div class="kort f-hero">
    <div class="f-mal">${esc(info.modell)} · ${esc(mkr(res.pris0))}</div>
    <div class="f-stor">${om}</div>
    <p class="f-nar">Troligast runt <b>${esc(fNar(s.t50))}</b> med ${st.niva ? `nivå ${st.niva}, ${esc(st.namn)}` : 'en indexfond'}.</p>
    <div class="f-tre num">
      <span><small>Med tur</small><b>${esc(isFinite(s.t10) ? fNar(s.t10, { year: 'numeric' }) : '50+ år')}</b><small>${esc(arText(s.t10))}</small></span>
      <span class="mitt"><small>Troligast</small><b>${esc(isFinite(s.t50) ? fNar(s.t50, { year: 'numeric' }) : '50+ år')}</b><small>${esc(arText(s.t50))}</small></span>
      <span><small>Med otur</small><b>${esc(isFinite(s.t90) ? fNar(s.t90, { year: 'numeric' }) : '50+ år')}</b><small>${isFinite(s.t90) ? esc(arText(s.t90)) : 'inte inom 50 år'}</small></span></div>
    <p class="liten" style="margin:12px 0 0">Chans att vara framme inom 5 år: <b>${pct(s.inom5, 0, false)}</b> · inom 10 år: <b>${pct(s.inom10, 0, false)}</b> · inom 20 år: <b>${pct(s.inom20, 0, false)}</b>.
      På vägen faller pengarna typiskt som mest <b>${pct(-s.ras50, 0, false)}</b> någon gång, och i var tionde framtid <b>${pct(-s.ras90, 0, false)}</b>.</p>
  </div>`;
}

function ferrResultat() {
  const res = ferrRakna();
  if (!res) return `<div class="kort tomt"><b>${FERR.info === false ? 'Kunde inte hämta bilpriset' : 'Räknar …'}</b>${FERR.info === false ? 'Kontrollera nätet och öppna sidan igen.' : ''}</div>`;
  return res;
}
function ferrUppdatera() {
  const res = ferrResultat(); if (typeof res === 'string') return;
  const h = $('#f-hero'), f = $('#f-fan'), j = $('#f-jmf'), t = $('#f-tabell');
  if (h) h.innerHTML = ferrHero(res); if (f) f.innerHTML = ferrFan(res); if (j) j.innerHTML = ferrJmf(res); if (t) t.innerHTML = ferrTabell(res);
}
function ferrTabell(res) {
  return `<table class="f-tab num"><thead><tr><th>Strategi</th><th>Med tur</th><th>Troligast</th><th>Med otur</th><th>Inom 10 år</th><th>Typiskt ras</th><th>Avkastning per år*</th></tr></thead><tbody>
    ${fStrat().filter(x => res.strat[x.id]).map(x => { const r = res.strat[x.id]; return `<tr${x.id === res.vald ? ' class="v"' : ''}><td>${esc(x.namn)}</td><td>${esc(arText(r.t10))}</td><td>${esc(arText(r.t50))}</td><td>${esc(arText(r.t90))}</td><td>${pct(r.inom10, 0, false)}</td><td>${pct(r.ras50, 0)}</td><td>${pct(r.cagr, 1)}</td></tr>`; }).join('')}
  </tbody></table><p class="liten">*Snitt per år i kronor i det valda läget (${esc((FSCEN[FV.scen] || FSCEN.halva).namn.toLowerCase())}), före ISK-skatt.</p>`;
}

function renderFerrari() {
  hamtaFerrari();
  const info = FERR.info;
  if (!info) return `<div class="kort tomt"><b>${info === false ? 'Kunde inte hämta bilpriset' : 'Hämtar bilpriset …'}</b>${info === false ? 'Kontrollera nätet och öppna sidan igen.' : ''}</div>`;
  const res = ferrResultat(), sc = FSCEN[FV.scen] || FSCEN.halva, pris = FV.pris || info.pris_forval, isk = info.isk || {};
  const chip = (falt, v, txt) => `<button class="f-chip" data-fval="${falt}:${v}" aria-pressed="${FV[falt] === v}">${txt}</button>`;
  const fx = info.valuta?.EUR;
  let h = `${sekHuvud(0, 'Ferrarimålet', 'hur länge till bilen?')}
    <div id="f-hero">${typeof res === 'string' ? res : ferrHero(res)}</div>
    <div class="sek">${sekHuvud(1, 'Dina val')}
    <div class="kort f-val">
      <div class="falt"><label for="f-start">Startkapital</label><input id="f-start" inputmode="numeric" value="${esc(nf(FV.start))}" autocomplete="off">
        <div class="f-chips">${chip('start', 100000, '100 000')}${chip('start', 500000, '500 000')}${chip('start', 1000000, '1 milj')}${chip('start', 2000000, '2 milj')}</div></div>
      <div class="falt"><label for="f-spar">Sparar varje månad</label><input id="f-spar" inputmode="numeric" value="${esc(nf(FV.spar))}" autocomplete="off">
        <div class="f-chips">${chip('spar', 0, 'Inget')}${chip('spar', 2000, '2 000')}${chip('spar', 5000, '5 000')}${chip('spar', 10000, '10 000')}</div></div>
      <div class="falt"><label>Hur bra blir framtiden?</label>
        <div class="f-chips seg">${Object.entries(FSCEN).map(([id, x]) => chip('scen', id, x.namn)).join('')}</div>
        <p class="liten" style="margin:2px 0 0">${esc(sc.text)}</p></div>
      <div class="falt"><label for="f-pris">Bilens pris i dag</label><input id="f-pris" inputmode="numeric" value="${esc(nf(pris))}" autocomplete="off">
        <p class="liten" style="margin:0">Mitten av ${info.annonser.length} annonser ${esc(datumText(info.hamtad, { day: 'numeric', month: 'long', year: 'numeric' }))}: ${esc(mkr(info.pris_min))} till ${esc(mkr(info.pris_max))}.${FV.pris && FV.pris !== info.pris_forval ? ` <button class="lank" data-fval="pris:0">Tillbaka till ${esc(nf(info.pris_forval))} kr</button>` : ''}</p></div>
      <div class="falt"><label>Bilens pris ändras per år</label>
        <div class="f-chips">${chip('prisar', -3, '−3 %')}${chip('prisar', 0, 'Står still')}${chip('prisar', 3, '+3 %')}</div></div>
      <label class="f-check"><input type="checkbox" id="f-skatt" ${FV.skatt ? 'checked' : ''}> <span>Dra ISK-skatt <small>${pct(isk.skatt, 3, false)} per år på det som är över ${esc(nf(isk.fribelopp))} kr (${esc(isk.ar)})</small></span></label>
    </div></div>
    <div class="sek">${sekHuvud(2, 'Så kan pengarna växa', typeof res === 'string' ? '' : esc(fStrat().find(x => x.id === res.vald)?.namn || ''))}
      <div class="kort" style="padding:14px 14px 12px"><div id="f-fan">${typeof res === 'string' ? '' : ferrFan(res)}</div>
      <p class="liten" style="margin:8px 0 0">Dra fingret över grafen för värden. Den streckade linjen är bilens pris.</p></div></div>
    <div class="sek">${sekHuvud(3, 'Alla strategier', 'tryck för att välja')}
      <div class="kort" style="padding:14px 14px 10px"><div id="f-jmf">${typeof res === 'string' ? '' : ferrJmf(res)}</div>
      <p class="liten" style="margin:10px 0 0">År till Ferrarin. Prick: troligast. Tjockt streck: hälften av framtiderna. Tunt streck: 8 av 10. Allt med samma startkapital, sparande och läge.</p>
      <details class="f-det"><summary>Visa som tabell</summary><div id="f-tabell">${typeof res === 'string' ? '' : ferrTabell(res)}</div></details></div></div>
    <div class="sek">${sekHuvud(4, 'Så räknar vi')}
      <div class="grupp f-om">${las('Framtiderna', `<p>Vi tar strategiernas verkliga månader från ${esc(FERR.bas ? fNarDatum(FERR.bas.fran) : 'augusti 2001')} till ${esc(FERR.bas ? fNarDatum(FERR.bas.till) : 'december 2026')} (backtest, efter courtage), räknade i kronor med dollarkursen varje månad. Ur dem drar vi ${nf(FN)} möjliga framtider, i block om ungefär ett år så att dåliga perioder hänger ihop. Varje framtid går månad för månad: avkastning, ${FV.skatt ? 'ISK-skatt, ' : ''}ditt sparande, och så kollar vi om pengarna räcker till bilen.</p>`, { sv: `${nf(FN)} st` })}
      ${las('Med tur och med otur', `<p><b>Med tur</b> betyder att var tionde framtid går fortare. <b>Med otur</b> att var tionde går långsammare. Det kan bli ännu sämre än så. Ingen strategi lovar något, och ett test säger bara hur det hade gått.</p>`)}
      ${las('Bilpriset', `<p>Bilpriset är mitten av ${info.annonser.length} annonser för begagnade 812 Superfast (årsmodell 2018–2020) som vi läste av ${esc(datumText(info.hamtad, { day: 'numeric', month: 'long', year: 'numeric' }))}. ${fx ? `Euro är omräknat till ${esc(nf(fx.kurs, 2))} kr (kurs ${esc(datumText(fx.datum, { day: 'numeric', month: 'short' }))}).` : ''} Specialbyggen, GTS och Competizione är inte med. Norska annonser är inte heller med, eftersom norska bilpriser innehåller norsk bilskatt.</p>`, { sv: esc(mkr(pris)) })}
      ${las('Annonserna', `<ul class="f-ann">${info.annonser.map(a => `<li><span><b>${esc(a.land)}</b> · ${esc(a.forsta_reg.slice(0, 4))} · ${esc(nf(a.km))} km<small>${esc(a.saljare)} på <a href="${esc(a.url)}" target="_blank" rel="noopener">${esc(a.sajt)}</a>${a.anm ? ` · ${esc(a.anm)}` : ''}</small></span><span class="num">${esc(nf(a.pris_sek))} kr${a.valuta !== 'SEK' ? `<small>${esc(nf(a.pris))} ${esc(a.valuta)}</small>` : ''}</span></li>`).join('')}</ul>
        <p class="liten">Kontroll: AutoScout24:s snittpris för årsmodell 2019 och 2020 var ${esc(nf(info.kontroll.snitt_eur['2019']))} och ${esc(nf(info.kontroll.snitt_eur['2020']))} euro (${esc(info.kontroll.kalla)}). Köper man i Tyskland tillkommer frakt och svensk registrering.</p>`, { sv: nf(info.annonser.length) })}
      </div></div>`;
  return h;
}
const fNarDatum = ym => datumText(ym + '-15', { month: 'long', year: 'numeric' });

/* ---------------------------------------------------------------- Mina aktier: eget konto, köp och köporder
   Kontot finns i telefonen. Varje person har en egen kod; ur den räknas konto-id och en egen nyckel. Kontot skickas
   till bevakningen krypterat med bevakningens publika nyckel (bara bevakningen kan läsa det), och bevakningen svarar
   med en fil som bara personens egen nyckel öppnar. Besked och nivåer kommer från motorn, aldrig från appen. */
const KOD_ALFA = '0123456789ABCDEFGHJKMNPQRSTVWXYZ';
const KONTO = { fil: LS.get('kontofil', undefined), laddar: false, tid: 0, bort: null, efter: null };
const MF = {};
// Granskaren 1.5: innehav salj | mal | snart | behall | saknas, köporder giltig | gick_in | sista_dagen | for_sent | saknas
const MINALAGE = { behall: ['behall', 'Behåll'], okand: ['behall', 'Behåll'], ej_kopt: ['behall', 'Behåll'], saknas: ['behall', 'Behåll'], snart: ['bevaka', 'Sälj snart'],
  salj: ['salj', 'Sälj'], mal: ['kop', 'Målet nått'], klar: ['salj', 'Sälj'],
  giltig: ['nara', 'Köporder'], gick_in: ['kop', 'Gick in?'], sista_dagen: ['bevaka', 'Sista dagen'], for_sent: ['avvakta', 'För sent'] };
const MINATYST = new Set(['behall', 'okand', 'ej_kopt', 'giltig', 'vanta', 'saknas']);
const minaChip = (b, typ) => typ === 'order' && b?.lage === 'saknas' ? ['avvakta', 'Köporder'] : MINALAGE[b?.lage] || (b?.lage ? ['salj', 'Agera'] : ['behall', 'Behåll']);
const minaKvar = (h, b) => ok(b?.antal) ? b.antal : h.antal - (h.halv_sald?.antal || 0);      // antal i posten är det ursprungliga köpet
const konto = () => S.konto === undefined ? (S.konto = LS.get('konto', null)) : S.konto;
const nyId = () => [...crypto.getRandomValues(new Uint8Array(5))].map(x => x.toString(16).padStart(2, '0')).join('');
const nyKod = () => [...crypto.getRandomValues(new Uint8Array(16))].map(x => KOD_ALFA[x & 31]).join('');
const kodText = k => (k || '').match(/.{1,4}/g)?.join('-') || '';
const normKontoKod = k => String(k || '').toUpperCase().replace(/O/g, '0').replace(/[IL]/g, '1').replace(/[^0-9A-HJKMNP-TV-Z]/g, '');
const idagISO = () => new Date().toLocaleDateString('sv-SE');
const talIn = v => { const x = parseFloat(String(v ?? '').replace(/[\s\u00a0]/g, '').replace(',', '.')); return isFinite(x) ? x : NaN; };
const talUt = x => ok(x) ? String(Math.round(x * 100) / 100).replace('.', ',') : '';
async function sha256(s) { return new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(s))); }
async function kontoNycklar(kod) {
  const id = [...await sha256('mnc-konto-id|' + kod)].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, 20);
  const raw = await sha256('mnc-konto-nyckel|' + kod);
  return { id, raw, key: await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['decrypt']) };
}
/* Samma som motor/konton.py: ECDH P-256 mot bevakningens publika nyckel, HKDF-SHA256, AES-GCM, gzip. */
async function forsegla(obj) {
  const pub = await crypto.subtle.importKey('raw', b64urlTillUint8(CFG.konto), { name: 'ECDH', namedCurve: 'P-256' }, false, []);
  const eph = await crypto.subtle.generateKey({ name: 'ECDH', namedCurve: 'P-256' }, true, ['deriveBits']);
  const epk = new Uint8Array(await crypto.subtle.exportKey('raw', eph.publicKey));
  const delad = await crypto.subtle.deriveBits({ name: 'ECDH', public: pub }, eph.privateKey, 256);
  const hk = await crypto.subtle.importKey('raw', delad, 'HKDF', false, ['deriveKey']);
  const k = await crypto.subtle.deriveKey({ name: 'HKDF', hash: 'SHA-256', salt: epk, info: new TextEncoder().encode('mnc-konto-v1') }, hk, { name: 'AES-GCM', length: 256 }, false, ['encrypt']);
  const gz = await strom(new TextEncoder().encode(JSON.stringify(obj)), 'gzip', true), iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv }, k, gz));
  const b = u => { let s = ''; for (let i = 0; i < u.length; i += 8192) s += String.fromCharCode(...u.subarray(i, i + 8192)); return btoa(s); };
  return { v: 1, alg: 'ECDH-P256+A256GCM+gzip', epk: b(epk), iv: b(iv), ct: b(ct) };
}
async function pushSub() {
  try {
    if (!('serviceWorker' in navigator)) return null;
    const reg = await Promise.race([navigator.serviceWorker.ready, new Promise(r => setTimeout(() => r(null), 1500))]);
    const sub = await reg?.pushManager?.getSubscription(); return sub ? sub.toJSON() : null;
  } catch { return null; }
}
let kontoTimer = null;
function kontoSpara(skicka = true) {
  const k = konto(); if (!k) return;
  if (skicka) { k.tid = Date.now(); clearTimeout(kontoTimer); kontoTimer = setTimeout(() => kontoSkicka(), 600); }
  LS.set('konto', k);
}
async function kontoSkicka(radera) {
  const k = radera || konto(); if (!k || PREVIEW || !CFG.konto || !CFG.ntfy || !S.key) return false;
  try {
    const { id, raw } = await kontoNycklar(k.kod);
    const p = radera ? { id, nyckel: b64.till(raw), tid: Date.now(), radera: true }
      : { id, nyckel: b64.till(raw), tid: k.tid, namn: k.namn, epost: k.epost, mejl: k.mejl, push: k.push ? await pushSub() : null,
        innehav: k.innehav, order: k.order, salda: (k.salda || []).slice(-200) };
    p.fbevis = await kryptera({ id }, S.key);                     // bevis på familjekoden, så att bara familjen kan skapa konton
    const body = JSON.stringify(await forsegla(p)), url = `https://ntfy.sh/${CFG.ntfy}`;
    try { await fetch(url, { method: 'POST', body }); } catch { await fetch(url, { method: 'POST', body, mode: 'no-cors' }); }
    if (!radera) { k.skickad = Date.now(); LS.set('konto', k); }
    return true;
  } catch (e) { console.warn(e); return false; }
}
async function kontoFilHamta(tvinga) {
  const k = konto(); if (!k || PREVIEW || KONTO.laddar || !S.key || (!tvinga && Date.now() - KONTO.tid < 5 * 60e3)) return;
  KONTO.laddar = true; const fore = JSON.stringify(KONTO.fil);
  try {
    const { id, key } = await kontoNycklar(k.kod);
    const r = await fetch(rawFil(`konto/${id}.json`) + '?t=' + Date.now(), { cache: 'no-store' });
    if (r.ok) { KONTO.fil = await dekryptera(await r.json(), key); LS.set('kontofil', KONTO.fil); }
  } catch {} finally { KONTO.laddar = false; KONTO.tid = Date.now(); }
  if (!(KONTO.fil && KONTO.fil.tid >= k.tid) && Date.now() - (k.skickad || 0) > 6 * 3600e3) kontoSkicka();   // brevlådan sparar bara 12 timmar
  if (JSON.stringify(KONTO.fil) === fore || document.activeElement?.matches?.('input')) return;
  if (S.data) renderIdag();
  if (S.flik === 'portfolj' && uv('portfolj') === 'mina') renderPortfolj();
}
async function kontoAterstall(kodIn) {
  const kod = normKontoKod(kodIn); if (kod.length !== 16) return 'Koden ska ha 16 tecken.';
  try {
    const { id, key } = await kontoNycklar(kod);
    const r = await fetch(rawFil(`konto/${id}.json`) + '?t=' + Date.now(), { cache: 'no-store' });
    if (!r.ok) return 'Hittade inget konto med den koden. Kontrollera koden. Ett nytt konto syns här inom en timme.';
    const d = await dekryptera(await r.json(), key);
    S.konto = { kod, namn: d.namn, epost: d.epost, mejl: d.mejl, push: d.push, innehav: d.innehav || [], order: d.order || [], salda: d.salda || [], tid: d.tid, skickad: d.tid, skapad: Date.now() };
    LS.set('konto', S.konto); KONTO.fil = d; LS.set('kontofil', d); return '';
  } catch { return 'Det gick inte att hämta kontot. Kontrollera koden och försök igen.'; }
}

/* Besked per innehav: bevakningens egen fil först. Tills den finns visas listans eget besked för samma aktie
   (samma reserv som motorn använder). Nivåer som räknas på din egen köpkurs kommer bara från bevakningen. */
function rekPost(lista, s) {
  const L = rekLista(lista); if (!L) return [null, null];
  for (const del of ['hall', 'kop', 'klara']) { const a = (L[del] || []).find(x => x.s === s); if (a) return [a, del]; }
  return [null, null];
}
const rekAktieAlla = s => { for (const L of S.rek?.listor || []) for (const del of ['hall', 'kop', 'klara']) { const a = (L[del] || []).find(x => x.s === s); if (a) return a; } return null; };
function minaBesked(p, typ) {
  const b = KONTO.fil?.besked?.[typ]?.[p.id]; if (b) return typ === 'innehav' ? minaEfterVal(p, b) : b;
  const [a, del] = rekPost(p.lista, p.s), namn = a?.namn || p.namn;
  if (typ === 'order') {
    if (!a || del !== 'kop') return { lage: 'okand', rubrik: 'Köporder', text: 'Aktien finns inte längre bland köpen. Fundera på att ta bort köpordern.' };
    const tr = a.trigger || {}, g = a.ingang || {};
    if (tr.lage === 'stangd') return { lage: 'for_sent', rubrik: 'Ta bort köpordern', text: `Köpläget för ${namn} är över. Ta bort köpordern hos Avanza.`, kurs: a.kurs };
    if (ok(a.kurs) && a.kurs <= p.order_kurs) return { lage: 'gick_in', rubrik: 'Gick köpet igenom?', text: `${namn} har stängt på ${rekPris(a.kurs, a.valuta)}, på eller under din köpkurs. Kolla hos Avanza och markera köpet här.`, kurs: a.kurs };
    return { lage: 'giltig', rubrik: 'Köpordern ligger', text: g.text || tr.text || '', kurs: a.kurs, hogst: g.hogst, kop_senast: g.kop_senast };
  }
  if (!a) return { lage: 'okand', rubrik: 'Behåll tills vidare', text: 'Aktien finns inte längre på listan. Bevakningen räknar på ditt eget köp när den nya säljplanen är klar.' };
  if (del === 'klara') return { lage: 'klar', rubrik: 'Sälj', text: `Listan har sålt ${namn}. Sälj om du fortfarande äger den.`, kurs: a.kurs };
  const sa = a.salj || {};
  if (REKSALJ[sa.lage]) return { lage: sa.lage, rubrik: sa.rubrik, text: sa.text, datum: sa.datum, kurs: a.kurs };
  return { lage: 'behall', rubrik: 'Behåll', text: a.innehav?.text || sa.text || '', datum: sa.datum, kurs: a.kurs };
}
// Granskaren 1.5: har personen redan valt vid målet visas valet direkt, innan motorn räknar om i kväll
function minaEfterVal(p, b) {
  const n = b.mal?.nadd, v = p.vid_mal;
  if (b.lage !== 'mal' || !n || !v || v.dag < n.dag) return b;
  const val = (n.val || []).find(x => x.id === v.val);
  return { ...b, lage: 'behall', typ: null, handelse: null, rubrik: 'Behåll', text: val ? `Ditt val: ${val.rubrik.toLowerCase()}. ${val.text}` : b.text,
    golv_kurs: v.val === 'plan' ? null : b.golv_kurs, mal: { ...b.mal, nadd: { ...n, valt: v.val } } };
}
// De tre valen när målet är nått, alltid med sin historik. Med id blir de knappar i Mina aktier.
function malVal(n, id) {
  return `<div class="mal-val">${(n.val || []).map(v => {
    const tag = v.id === n.valt ? 'Ditt val' : !n.valt && v.id === n.forslag ? 'Förslag' : '';
    const inner = `<span class="mal-rub"><b>${esc(v.rubrik)}</b>${tag ? `<em>${tag}</em>` : ''}</span><span>${esc(v.text)}</span>${v.historik ? `<small>${esc(v.historik)}</small>` : ''}`;
    return id ? `<button class="mal-knapp${v.id === n.valt ? ' vald' : ''}" data-mina="mal:${esc(v.id)}:${esc(id)}">${inner}</button>` : `<div class="mal-knapp">${inner}</div>`;
  }).join('')}</div>${ok(n.antal) && n.antal > 0 ? `<p class="liten">Historiken kommer från ${nf(n.antal, 0)} liknande köp som nådde sitt mål.</p>` : ''}`;
}
const minaKurs = (p, b) => ok(b?.kurs) ? b.kurs : rekAktieAlla(p.s)?.kurs;
const minaValutor = () => ({ SEK: 1, ...(S.rek?.valutor || {}), ...(KONTO.fil?.valutor || {}) });
function minaStatus(k) {
  if (PREVIEW) return ['Förhandsvisning', 'Sparas bara i förhandsvisningen.'];
  if (KONTO.fil && KONTO.fil.tid >= k.tid) return ['Sparat', `Sparat hos bevakningen${KONTO.fil.besked?.beraknad ? `. Besked räknade ${rekDag(KONTO.fil.besked.beraknad.slice(0, 10))}` : ''}.`];
  if (k.skickad) return ['Skickat', 'Skickat till bevakningen. Det sparas inom en timme.'];
  return ['Inte skickat', 'Skickas när telefonen har kontakt.'];
}
function minaPushRad(k) {
  if (PREVIEW) return '<p class="liten">Besked på telefonen fungerar i appen på hemskärmen.</p>';
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent);
  if (ios && !standalone()) return '<p class="liten">Vill du ha besked på telefonen? Lägg först appen på hemskärmen: Dela-knappen i Safari, sedan Lägg till på hemskärmen.</p>';
  if (!('PushManager' in window)) return '<p class="liten">Den här webbläsaren kan inte visa besked. Du får dem via e-post.</p>';
  const perm = typeof Notification !== 'undefined' ? Notification.permission : 'default';
  if (perm === 'granted' && k.push) return '<p class="liten"><b>Besked på telefonen: på.</b></p>';
  if (perm === 'denied') return '<p class="liten">Besked är avstängda i telefonens inställningar för appen.</p>';
  return '<button class="knapp sek2 full" data-mina="push">Slå på besked på telefonen</button>';
}
function minaStart() {
  return `${sekHuvud(0, 'Mina aktier')}
    <p class="rek-intro">Håll koll på aktierna du har köpt från Rekommendationer. Du får besked när det är dags att sälja.</p>
    <div class="grupp mina-form">
      <label class="falt-rad"><span>Ditt namn</span><input id="mk-namn" autocomplete="given-name" placeholder="Förnamn"></label>
      <label class="falt-rad"><span>E-post</span><input id="mk-epost" type="email" inputmode="email" autocomplete="email" autocapitalize="off" placeholder="namn@exempel.se"></label>
      <label class="falt-rad vippa"><span>Besked via e-post</span><input type="checkbox" id="mk-mejl" checked></label>
    </div>
    <p class="mina-fel" id="mk-fel" role="alert"></p>
    <button class="knapp full" data-mina="skapa">Skapa mitt konto</button>
    <div class="grupp" style="margin-top:16px">
      ${las('Har du redan ett konto?', `<p>Skriv in koden från din andra telefon.</p><div class="falt"><input id="mk-kod" autocapitalize="characters" autocomplete="off" spellcheck="false" placeholder="XXXX-XXXX-XXXX-XXXX"></div>
        <button class="knapp sek2 full" data-mina="hamta">Hämta mitt konto</button><p class="mina-fel" id="mk-kodfel" role="alert"></p>`)}
      ${las('Vem kan se mina aktier?', '<p>Bara du och bevakningen. Kontot får en egen kod som låser dina aktier och din e-post. Andra i familjen kan inte se dem, och utan koderna går ingenting att läsa.</p>')}
    </div>`;
}
function renderMina() {
  kontoFilHamta(); hamtaRek();
  const k = konto(); if (!k) return minaStart();
  const fx = minaValutor(), I = k.innehav || [], O = k.order || [], SA = k.salda || [];
  let varde = 0, kost = 0, saknas = 0, utanFx = 0;
  const RI = I.map(h => { const b = minaBesked(h, 'innehav'), kurs = minaKurs(h, b), f = fx[h.valuta], kvar = minaKvar(h, b), kk = ok(b.kop_kurs) ? b.kop_kurs : h.kop_kurs;
    const v = ok(b.varde_sek) ? b.varde_sek : ok(kurs) && ok(f) ? kvar * kurs * f : null;
    if (ok(v) && ok(f)) { varde += v; kost += kvar * kk * f; } else if (ok(kurs)) utanFx++; else saknas++;
    return { p: h, b, kurs, kvar, avk: ok(b.utveckling) ? b.utveckling : ok(kurs) ? kurs / kk - 1 : null }; });
  const RO = O.map(o => { const b = minaBesked(o, 'order'); return { p: o, b, kurs: minaKurs(o, b) }; });
  const agera = [...RI, ...RO].filter(x => !MINATYST.has(x.b.lage)), forst = (x, y) => MINATYST.has(x.b.lage) - MINATYST.has(y.b.lage);
  RI.sort(forst); RO.sort(forst);
  const [st, stText] = minaStatus(k), vinst = varde - kost;
  const rad = (x, typ) => { const [c, t] = minaChip(x.b, typ), p = x.p;
    const h = typ === 'innehav' ? (ok(x.avk) ? `<span class="${klass(x.avk)}">${pil(x.avk)}${pct(x.avk, 1)}</span><br><small>sedan köp</small>` : '<span class="p">–</span>')
      : `<span class="p">${rekPris(x.kurs, p.valuta)}</span><br><small>i dag</small>`;
    const n2 = typ === 'innehav' ? `${nf(x.kvar)} st · köpt för ${rekPris(p.kop_kurs, p.valuta)}` : `${nf(p.antal)} st · köp på ${rekPris(p.order_kurs, p.valuta)}`;
    return `<li><button data-mina="post:${typ}:${esc(p.id)}"><span class="chip c-${c}">${esc(t)}</span>
      <span><span class="n1">${esc(p.namn || p.s)}</span><span class="n2">${esc(n2)}</span></span><span class="h num">${h}</span></button></li>`; };
  let h = `${sekHuvud(0, 'Mina aktier', esc(k.namn || ''))}
    ${agera.length ? `<div class="info mina-agera"><b>Dags att agera.</b> ${agera.map(x => `${esc(x.p.namn || x.p.s)}: ${esc(x.b.rubrik || minaChip(x.b, x.p.order_kurs ? 'order' : 'innehav')[1])}`).join('. ')}${/[?.!]$/.test(agera.at(-1).b.rubrik || '') ? '' : '.'}</div>` : ''}
    <div class="kort mina-sum">${I.length ? `<small>Värde i dag</small><b class="num">${kr(varde)}</b>
      <span class="num ${klass(vinst)}">${pil(vinst)}${vinst > 0 ? '+' : ''}${kr(vinst)} · ${pct(kost ? vinst / kost : 0, 1)} <small>sedan köpen</small></span>
      ${saknas + utanFx ? `<small>${nf(saknas + utanFx)} aktie${saknas + utanFx > 1 ? 'r' : ''} saknar ${saknas ? 'kurs' : 'växelkurs'} i dag och räknas inte med.</small>` : ''}`
      : '<b class="mina-tom">Inga aktier än</b><small>Tryck på Lägg till köp när du har köpt en aktie från Rekommendationer, eller tryck på Jag har köpt i aktiens blad.</small>'}</div>
    <button class="knapp full mina-ny" data-mina="ny">Lägg till köp</button>`;
  if (RI.length) h += `<h3 class="rek-h">Äger <span>${nf(RI.length)} st</span></h3><ul class="lista rek-lista">${RI.map(x => rad(x, 'innehav')).join('')}</ul>`;
  if (RO.length) h += `<h3 class="rek-h">Köporder <span>${nf(RO.length)} st</span></h3><ul class="lista rek-lista">${RO.map(x => rad(x, 'order')).join('')}</ul>`;
  const N = KONTO.fil?.notiser || [];
  h += `<div class="grupp" style="margin-top:16px">
    ${SA.length ? las('Sålda', `<table class="f-tab num"><thead><tr><th>Aktie</th><th>Såld</th><th>Resultat</th></tr></thead><tbody>${SA.slice().reverse().map(x => { const r = x.salj_kurs / x.kop_kurs - 1;
      return `<tr><td>${esc(x.namn || x.s)}<br><small>${nf(x.antal)} st</small></td><td>${rekDag(x.salj_dag)}</td><td class="${klass(r)}">${pct(r, 1)}</td></tr>`; }).join('')}</tbody></table>`, { sv: `${nf(SA.length)} st` }) : ''}
    ${N.length ? las('Senaste besked', `<ul class="mina-notiser">${N.slice().reverse().map(x => `<li><small>${rekDag(x.dag)}</small><b>${esc(x.rubrik)}</b>${(x.rader || []).length > 1 ? `<span>${x.rader.map(esc).join('<br>')}</span>` : ''}</li>`).join('')}</ul>`, { sv: nf(N.length) }) : ''}
    ${las('Konto och besked', `<dl class="rader" style="margin:0;padding:0"><div><dt>Namn</dt><dd>${esc(k.namn || '–')}</dd></div><div><dt>E-post</dt><dd>${esc(k.epost || '–')}</dd></div></dl>
      <label class="falt-rad vippa" style="padding-left:0;padding-right:0"><span>Besked via e-post</span><input type="checkbox" id="mina-mejl" ${k.mejl ? 'checked' : ''} ${k.epost ? '' : 'disabled'}></label>
      ${minaPushRad(k)}
      <p style="margin-top:14px"><b>Din kod</b><br><span class="mina-kod num">${esc(kodText(k.kod))}</span><br><small class="liten">Skriv upp den. Med koden öppnar du kontot på en ny telefon. Koden låser dina aktier så att ingen annan kan se dem.</small></p>
      <p class="liten">${esc(stText)}</p>
      <button class="knapp sek2 full" data-mina="andrakonto">Ändra namn eller e-post</button>
      <button class="lank-fara" data-mina="radera">${KONTO.bort === 'konto' ? 'Tryck igen för att ta bort kontot' : 'Ta bort kontot'}</button>`, { sv: st })}
  </div>
  <p class="liten rek-not">Besked och nivåer kommer från bevakningens beräkningar, inte från någon bank. Kurserna är senaste stängning.</p>`;
  return h;
}
function minaIdag() {
  const k = konto(); if (!k) return '';
  const ag = [...(k.innehav || []).map(p => [p, minaBesked(p, 'innehav'), 'innehav']), ...(k.order || []).map(p => [p, minaBesked(p, 'order'), 'order'])].filter(([, b]) => !MINATYST.has(b.lage));
  if (!ag.length) return '';
  return `<div class="grupp mina-idag"><button class="rad-lank" data-uv="portfolj:mina"><span><b>Mina aktier.</b> ${ag.slice(0, 3).map(([p, b, typ]) => `${esc(p.namn || p.s)}: ${esc(b.rubrik || minaChip(b, typ)[1])}`).join('. ')}${ag.length > 3 ? ' …' : ''}</span><i aria-hidden="true"></i></button></div>`;
}
function minaKnappar(lid, a) {
  if (a.beslut === 'klar') return '';
  const k = konto(), har = k ? [...(k.innehav || []).map(x => ['innehav', x]), ...(k.order || []).map(x => ['order', x])].filter(([, x]) => x.s === a.s && x.lista === lid) : [];
  if (har.length) return `<div class="grupp"><button class="rad-lank" data-mina="post:${har[0][0]}:${esc(har[0][1].id)}"><span>${har[0][0] === 'order' ? 'Din köporder' : 'Du äger den'}: ${nf(har[0][1].antal)} st, visa i Mina aktier</span><i aria-hidden="true"></i></button></div>`;
  return `<div class="mina-knappar"><button class="knapp sek2" data-mina="ny:${esc(lid)}:${esc(a.s)}:kop">Jag har köpt</button><button class="knapp sek2" data-mina="ny:${esc(lid)}:${esc(a.s)}:order">Jag har lagt köporder</button></div>`;
}

/* ---- blad: välj aktie, formulär, innehav, sälj */
function arkVisa(html) {
  $('#ark-innehall').innerHTML = `<button class="stang" aria-label="Stäng">✕</button>${html}`;
  $('#ark').classList.add('oppen'); $('#ark-bak').classList.add('oppen'); $('#ark').scrollTo?.(0, 0);
}
function minaVal(sok = '') {
  const q = sok.trim().toLowerCase(), rad = [];
  for (const L of S.rek?.listor || []) for (const a of [...(L.kop || []), ...(L.hall || [])])
    if (!q || (a.namn || '').toLowerCase().includes(q) || a.s.toLowerCase().includes(q)) rad.push([L, a]);
  return rad.length ? `<ul class="lista rek-lista">${rad.map(([L, a]) => { const [c, t] = rekChip(a);
    return `<li><button data-mina="val:${esc(L.id)}:${esc(a.s)}"><span class="chip c-${c}">${esc(t)}</span><span><span class="n1">${esc(a.namn)}</span><span class="n2">${esc(L.namn)} · ${esc(a.bors)}</span></span><span class="h num"><span class="p">${rekPris(a.kurs, a.valuta)}</span><br><small>i dag</small></span></button></li>`; }).join('')}</ul>`
    : '<p class="liten">Ingen aktie på listorna heter så.</p>';
}
function oppnaMinaNy() {
  if (!konto()) { KONTO.efter = { ny: true }; return oppnaKontoArk(); }
  arkVisa(`<div class="liten">Mina aktier</div><h2 id="ark-rubrik" class="ark-namn">Vilken aktie har du köpt?</h2>
    <div class="falt"><input id="mina-sok" type="search" placeholder="Sök på namn" autocomplete="off" aria-label="Sök aktie"></div>
    <div id="mina-val">${S.rek?.listor?.length ? minaVal() : '<p class="liten">Rekommendationerna laddas. Försök igen om en stund.</p>'}</div>`);
}
function oppnaKontoArk(andra) {
  const k = konto() || {};
  arkVisa(`<div class="liten">Mina aktier</div><h2 id="ark-rubrik" class="ark-namn">${andra ? 'Ändra kontot' : 'Skapa ditt konto först'}</h2>
    ${andra ? '' : '<p>Då sparas dina aktier och du får besked när det är dags att sälja.</p>'}
    <div class="grupp mina-form">
      <label class="falt-rad"><span>Ditt namn</span><input id="mk-namn" autocomplete="given-name" placeholder="Förnamn" value="${esc(k.namn || '')}"></label>
      <label class="falt-rad"><span>E-post</span><input id="mk-epost" type="email" inputmode="email" autocomplete="email" autocapitalize="off" placeholder="namn@exempel.se" value="${esc(k.epost || '')}"></label>
      ${andra ? '' : '<label class="falt-rad vippa"><span>Besked via e-post</span><input type="checkbox" id="mk-mejl" checked></label>'}
    </div><p class="mina-fel" id="mk-fel" role="alert"></p>
    <button class="knapp full" data-mina="${andra ? 'sparakonto' : 'skapa'}">${andra ? 'Spara' : 'Skapa mitt konto'}</button>`);
}
function oppnaMinaForm(o) {
  const k = konto(); if (!k) { KONTO.efter = o; return oppnaKontoArk(); }
  const [a] = rekPost(o.lista, o.s), L = rekLista(o.lista);
  const gam = o.id ? (o.typ === 'order' ? k.order : k.innehav).find(x => x.id === o.id) : null, fran = o.fran ? k.order.find(x => x.id === o.fran) : null;
  Object.assign(MF, { lista: o.lista, s: o.s, typ: o.typ, id: o.id || null, fran: o.fran || null, a,
    namn: a?.namn || gam?.namn || fran?.namn || o.s, valuta: a?.valuta || gam?.valuta || fran?.valuta || 'SEK' });
  const g = a?.ingang || {};
  const kurs = o.kurs ?? (gam ? (gam.kop_kurs ?? gam.order_kurs) : fran ? fran.order_kurs : o.typ === 'order' ? (g.bra_pris ?? a?.kurs) : a?.kurs);
  const antal = o.antal ?? gam?.antal ?? fran?.antal;
  arkVisa(`<div class="liten">${o.id ? 'Ändra' : fran ? 'Köpordern gick igenom' : 'Lägg till'} · ${esc(L?.namn || '')}</div>
    <h2 id="ark-rubrik" class="ark-namn">${esc(MF.namn)} <span class="tk">${esc(o.s)}</span></h2>
    ${o.id || o.fran ? '' : `<div class="vaxel" role="tablist" aria-label="Vad har du gjort?">${[['kop', 'Jag har köpt'], ['order', 'Lagt köporder']].map(([v, t]) => `<button role="tab" data-mina="typ:${v}" aria-selected="${o.typ === v}">${t}</button>`).join('')}</div>`}
    <div class="grupp mina-form">
      <label class="falt-rad"><span>Antal aktier</span><input id="mf-antal" inputmode="numeric" autocomplete="off" placeholder="0" value="${ok(antal) ? nf(antal) : ''}"></label>
      <label class="falt-rad"><span>${o.typ === 'order' ? 'Köpkurs i ordern' : 'Köpkurs'}<small>${esc(VALNAMN[MF.valuta] || MF.valuta)} per aktie</small></span><input id="mf-kurs" inputmode="decimal" autocomplete="off" value="${esc(talUt(kurs))}"></label>
      ${o.typ === 'order' ? '' : `<label class="falt-rad"><span>Köpdag</span><input id="mf-dag" type="date" value="${esc(gam?.kop_dag || idagISO())}" max="${idagISO()}"></label>`}
    </div>
    <p class="mina-summa num" id="mf-summa" aria-live="polite"></p>
    ${o.typ === 'order' && ok(g.hogst) ? `<p class="liten">Rekommendationen: bra pris ${rekPris(g.bra_pris, MF.valuta)}, betala högst ${rekPris(g.hogst, MF.valuta)}${g.kop_senast ? `, köp senast ${rekDag(g.kop_senast)}` : ''}.</p>` : ''}
    <p class="mina-fel" id="mf-fel" role="alert"></p>
    <button class="knapp full" data-mina="spara">Spara</button>`);
  minaSumma();
}
function minaSumma() {
  const el = $('#mf-summa'); if (!el) return;
  const a = talIn($('#mf-antal')?.value), k = talIn($('#mf-kurs')?.value), f = minaValutor()[MF.valuta];
  el.textContent = a > 0 && k > 0 ? `Summa ${rekPris(a * k, MF.valuta)}${MF.valuta !== 'SEK' && ok(f) ? `, ungefär ${kr(a * k * f)}` : ''}` : '';
}
function minaFel(id, t) { const el = $('#' + id); if (el) el.textContent = t; }
function minaSpara() {
  const k = konto(), antal = talIn($('#mf-antal').value), kurs = talIn($('#mf-kurs').value), dag = $('#mf-dag')?.value || idagISO();
  if (!(antal > 0)) return minaFel('mf-fel', 'Skriv hur många aktier.');
  if (!(kurs > 0)) return minaFel('mf-fel', 'Skriv kursen per aktie.');
  if (dag > idagISO()) return minaFel('mf-fel', 'Köpdagen kan inte vara i framtiden.');
  const bas = { s: MF.s, namn: MF.namn, lista: MF.lista, valuta: MF.valuta, antal };
  if (MF.typ === 'order') {
    const gam = MF.id && k.order.find(x => x.id === MF.id);
    k.order = [...k.order.filter(x => x.id !== MF.id), { ...bas, id: MF.id || nyId(), order_kurs: kurs, lagd_dag: gam?.lagd_dag || idagISO() }];
  } else {
    const gam = MF.id && k.innehav.find(x => x.id === MF.id);
    const tp = gam ? gam.tp_procent ?? null : MF.a?.salj_trigger?.procent ?? null;     // säljtriggerns procent låses när köpet läggs in
    k.innehav = [...k.innehav.filter(x => x.id !== MF.id), { ...bas, id: MF.id || nyId(), kop_kurs: kurs, kop_dag: dag, tp_procent: tp, halv_sald: gam?.halv_sald || null, vid_mal: gam?.vid_mal || null }];
    if (MF.fran) k.order = k.order.filter(x => x.id !== MF.fran);
  }
  kontoSpara(); stangArk(); visaMina();
}
function visaMina() { S.uv.portfolj = 'mina'; renderPortfolj(); if (S.data) renderIdag(); if (S.flik !== 'portfolj') byt('portfolj'); else { history.replaceState(null, '', '#mina'); window.scrollTo({ top: 0 }); } }
function oppnaMinaPost(typ, id) {
  const k = konto(), p = (typ === 'order' ? k?.order : k?.innehav)?.find(x => x.id === id); if (!p) return;
  const b = minaBesked(p, typ), [c, t] = minaChip(b, typ), kurs = minaKurs(p, b), L = rekLista(p.lista), [a] = rekPost(p.lista, p.s);
  const fx = minaValutor()[p.valuta], kvar = typ === 'innehav' ? minaKvar(p, b) : p.antal, kk = ok(b.kop_kurs) ? b.kop_kurs : p.kop_kurs;
  const avk = typ !== 'innehav' ? null : ok(b.utveckling) ? b.utveckling : ok(kurs) ? kurs / kk - 1 : null;
  const varde = typ !== 'innehav' ? null : ok(b.varde_sek) ? b.varde_sek : ok(kurs) && ok(fx) ? kvar * kurs * fx : null, bort = KONTO.bort === typ + ':' + id;
  const lang = { day: 'numeric', month: 'short', year: 'numeric' }, nadd = typ === 'innehav' ? b.mal?.nadd : null, valj = nadd && b.lage === 'mal';
  const plan = typ !== 'innehav' ? [ok(b.hogst) && ['Betala högst', rekPris(b.hogst, p.valuta)], b.kop_senast && ['Gäller till', rekDag(b.kop_senast, lang)]].filter(Boolean)
    : [ok(b.trigger_kurs) && [b.mal?.nadd ? 'Nästa mål' : 'Mål', `${rekPris(b.trigger_kurs, p.valuta)}${ok(b.trigger_kvar_pct) && b.trigger_kvar_pct > 0 ? `<small>${pct(b.trigger_kvar_pct, 0, false)} kvar</small>` : ''}`],
      ok(b.golv_kurs) && ['Golv, stänger under', rekPris(b.golv_kurs, p.valuta)],
      ok(b.broms_kurs) && ['Nödbroms, stänger under', rekPris(b.broms_kurs, p.valuta)],
      b.salj_dag && ['Sälj', rekDag(b.salj_dag, lang)],
      (b.prova_dag || b.datum) && ['Nästa beslut', `${rekDag(b.prova_dag || b.datum, lang)}${ok(b.dagar_kvar) ? `<small>om ${nf(b.dagar_kvar)} handelsdagar</small>` : ''}`]].filter(Boolean);
  const krav = (b.krav || []).length ? `<p style="margin:10px 0 4px"><b>Klarar ${nf(b.klarar ?? b.krav.filter(k => k.ok).length)} av ${nf(b.krav.length)} krav</b> för att behållas längre.</p>
    <ul class="kontroller">${b.krav.map(k => `<li class="${k.ok ? 'ok' : 'varn'}"><span aria-hidden="true">${k.ok ? '✓' : '!'}</span><span>${esc(k.text)}</span></li>`).join('')}</ul>` : '';
  arkVisa(`<div class="liten">Mina aktier · ${esc(L?.namn || '')}</div>
    <h2 id="ark-rubrik" class="ark-namn">${esc(p.namn || p.s)} <span class="tk">${esc(p.s)}</span></h2>
    <div class="ark-kurs"><span class="chip c-${c}">${esc(t)}</span><span class="num stor-kurs">${esc(rekPris(kurs, p.valuta))}</span>${ok(avk) ? `<span class="num ${klass(avk)}">${pil(avk)}${pct(avk, 1)} sedan köp</span>` : ''}</div>
    <div class="rek-beslut b-${c}"><b>${esc(b.rubrik || t)}</b>${b.text ? `<p>${esc(b.text)}</p>` : ''}
      ${valj ? malVal(nadd, id) : typ === 'order' ? `<button class="knapp full" data-mina="gick:${esc(id)}">Köpordern gick igenom</button>` : `<button class="knapp full" data-mina="salt:${esc(id)}">Jag har sålt</button>`}</div>
    <div class="rek-rutor">
      <div><small>${typ === 'innehav' && p.halv_sald ? 'Kvar' : 'Antal'}</small><b class="num">${nf(kvar)}</b><span>aktier</span></div>
      <div><small>${typ === 'order' ? 'Köpkurs i ordern' : 'Köpt för'}</small><b class="num">${esc(talUt(typ === 'order' ? p.order_kurs : p.kop_kurs))}</b><span>${esc(VALNAMN[p.valuta] || p.valuta)}</span></div>
      ${typ === 'innehav' ? `<div><small>Värde nu</small><b class="num">${ok(varde) ? esc(kr(varde).replace(' kr', '')) : '–'}</b><span>kronor</span></div>` : `<div><small>Lagd</small><b>${rekDag(p.lagd_dag)}</b><span>${esc((p.lagd_dag || '').slice(0, 4))}</span></div>`}
    </div>
    <div class="grupp">
      ${plan.length || krav ? las(typ === 'order' ? 'Köpordern' : 'Säljplan', `<dl class="rader" style="margin:0;padding:0">${plan.map(([n, v]) => `<div><dt>${n}</dt><dd class="num">${v}</dd></div>`).join('')}</dl>${ok(b.golv_kurs) ? '<p class="liten">Golvet är din köpkurs plus avgifterna och en fjärdedel av uppgången till målet. Stänger kursen under golvet säger vi till.</p>' : ''}${krav}`, { open: true }) : ''}
      ${nadd && !valj ? las('Vid målet', `<p>Målet ${esc(rekPris(nadd.kurs, p.valuta))} nåddes ${rekDag(nadd.dag)}. ${esc(nadd.text || '')}</p>${malVal(nadd, id)}`, { sv: esc(((nadd.val || []).find(v => v.id === nadd.valt) || {}).rubrik || 'Inget val') }) : ''}
      ${typ === 'innehav' ? las('Köpet', `<dl class="rader" style="margin:0;padding:0"><div><dt>Köpdag</dt><dd>${rekDag(p.kop_dag, { day: 'numeric', month: 'short', year: 'numeric' })}</dd></div>
        <div><dt>Köpt</dt><dd class="num">${nf(p.antal)} × ${esc(rekPris(p.kop_kurs, p.valuta))}</dd></div>
        ${(() => { const f = ok(varde) ? avgift(p.s, varde, { salj: true, pris: kurs }) : null; return f ? `<div><dt>Säljer du i dag</dt><dd class="num">${kr(varde - f.totalt)}<small>efter ca ${kr(f.totalt)} i avgift hos ${esc(mkNamn())}</small></dd></div>` : ''; })()}
        ${ok(b.mal?.procent ?? p.tp_procent) ? `<div><dt>Mål vid köpet</dt><dd class="num">${pct(b.mal?.procent ?? p.tp_procent, 0)}</dd></div>` : ''}
        ${p.halv_sald ? `<div><dt>Sålt en del</dt><dd class="num">${nf(p.halv_sald.antal)} st ${rekDag(p.halv_sald.dag)}</dd></div>` : ''}</dl>`) : ''}
      ${a ? `<button class="rad-lank" data-rek="${esc(p.lista)}:${esc(p.s)}"><span>Visa rekommendationen</span><i aria-hidden="true"></i></button>` : ''}
      <button class="rad-lank" data-mina="andra:${typ}:${esc(id)}"><span>Ändra</span><i aria-hidden="true"></i></button>
    </div>
    <button class="lank-fara" data-mina="bort:${typ}:${esc(id)}">${bort ? 'Tryck igen för att ta bort' : typ === 'order' ? 'Ta bort köpordern' : 'Ta bort, köpt av misstag'}</button>`);
}
function oppnaMinaSalj(id, ta) {
  const k = konto(), h = k.innehav.find(x => x.id === id); if (!h) return;
  const b = minaBesked(h, 'innehav'), kurs = minaKurs(h, b), kvar = minaKvar(h, b);
  const forslag = kvar;
  Object.assign(MF, { salj: id, valuta: h.valuta, kvar });
  arkVisa(`<div class="liten">Mina aktier</div><h2 id="ark-rubrik" class="ark-namn">${ta ? 'Ta vinsten i' : 'Sålt'} ${esc(h.namn || h.s)}</h2>
    <div class="grupp mina-form">
      <label class="falt-rad"><span>Antal sålda<small>du äger ${nf(kvar)}</small></span><input id="ms-antal" inputmode="numeric" value="${nf(forslag)}"></label>
      <label class="falt-rad"><span>Säljkurs<small>${esc(VALNAMN[h.valuta] || h.valuta)} per aktie</small></span><input id="ms-kurs" inputmode="decimal" value="${esc(talUt(kurs))}"></label>
      <label class="falt-rad"><span>Säljdag</span><input id="ms-dag" type="date" value="${idagISO()}" max="${idagISO()}"></label>
    </div><p class="mina-fel" id="ms-fel" role="alert"></p>
    <button class="knapp full" data-mina="saljspara">Spara</button>`);
}
function minaSaljSpara() {
  const k = konto(), h = k.innehav.find(x => x.id === MF.salj); if (!h) return;
  const n = talIn($('#ms-antal').value), kurs = talIn($('#ms-kurs').value), dag = $('#ms-dag').value || idagISO();
  if (!(n > 0) || n > MF.kvar + 1e-9) return minaFel('ms-fel', `Skriv ett antal mellan 1 och ${nf(MF.kvar)}.`);
  if (!(kurs > 0)) return minaFel('ms-fel', 'Skriv säljkursen.');
  k.salda = [...(k.salda || []), { id: nyId(), s: h.s, namn: h.namn, lista: h.lista, valuta: h.valuta, antal: n, kop_kurs: h.kop_kurs, kop_dag: h.kop_dag, salj_kurs: kurs, salj_dag: dag }];
  // antal behålls som det ursprungliga köpet; det som sålts samlas i halv_sald (motorn drar av det själv)
  if (n < MF.kvar - 1e-9) { const g = h.halv_sald; h.halv_sald = g ? { dag: g.dag, kurs: (g.kurs * g.antal + kurs * n) / (g.antal + n), antal: g.antal + n } : { dag, kurs, antal: n }; }
  else k.innehav = k.innehav.filter(x => x.id !== h.id);
  kontoSpara(); stangArk(); visaMina();
}
async function minaPush() {
  try {
    if (!('serviceWorker' in navigator) || !('PushManager' in window)) return;
    if (await Notification.requestPermission() !== 'granted') { renderPortfolj(); return; }
    const reg = await navigator.serviceWorker.ready;
    if (!await reg.pushManager.getSubscription()) await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64urlTillUint8(CFG.vapid) });
    konto().push = true; kontoSpara();
  } catch (e) { console.warn(e); }
  renderPortfolj();
}
function kontoSkapa() {
  const namn = ($('#mk-namn')?.value || '').trim(), epost = ($('#mk-epost')?.value || '').trim();
  if (!namn) return minaFel('mk-fel', 'Skriv ditt namn.');
  if (!/^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$/.test(epost)) return minaFel('mk-fel', 'Skriv din e-postadress, till exempel namn@icloud.com.');
  if (konto()) { Object.assign(S.konto, { namn, epost, mejl: S.konto.mejl && !!epost }); kontoSpara(); stangArk(); return renderPortfolj(); }
  S.konto = { kod: nyKod(), namn, epost, mejl: $('#mk-mejl') ? $('#mk-mejl').checked : true, push: typeof Notification !== 'undefined' && Notification.permission === 'granted',
    innehav: [], order: [], salda: [], skapad: Date.now() };
  kontoSpara();
  const efter = KONTO.efter; KONTO.efter = null;
  if (efter?.ny) return oppnaMinaNy();
  if (efter?.s) return oppnaMinaForm(efter);
  stangArk(); visaMina();
}
function minaKlick(v) {
  const [cmd, ...r] = v.split(':');
  if (cmd !== 'bort' && cmd !== 'radera') KONTO.bort = null;
  if (cmd === 'ny') return r.length ? oppnaMinaForm({ lista: r[0], s: r.slice(1, -1).join(':'), typ: r.at(-1) }) : oppnaMinaNy();
  if (cmd === 'val') return oppnaMinaForm({ lista: r[0], s: r.slice(1).join(':'), typ: 'kop' });
  if (cmd === 'typ') return oppnaMinaForm({ ...MF, typ: r[0], antal: talIn($('#mf-antal')?.value) || undefined, kurs: undefined });
  if (cmd === 'spara') return minaSpara();
  if (cmd === 'post') return oppnaMinaPost(r[0], r[1]);
  if (cmd === 'salt') return oppnaMinaSalj(r[0]);
  if (cmd === 'saljspara') return minaSaljSpara();
  if (cmd === 'mal') {                       // valet när målet är nått: golv eller plan sparas, ta = sälj allt
    const h = konto().innehav.find(x => x.id === r[1]); if (!h) return;
    if (r[0] === 'ta') return oppnaMinaSalj(h.id, true);
    h.vid_mal = { val: r[0] === 'plan' ? 'plan' : 'golv', dag: idagISO() }; kontoSpara();
    renderPortfolj(); if (S.data) renderIdag(); return oppnaMinaPost('innehav', h.id);
  }
  if (cmd === 'gick') { const o = konto().order.find(x => x.id === r[0]); return o && oppnaMinaForm({ lista: o.lista, s: o.s, typ: 'kop', fran: o.id }); }
  if (cmd === 'andra') { const p = (r[0] === 'order' ? konto().order : konto().innehav).find(x => x.id === r[1]); return p && oppnaMinaForm({ lista: p.lista, s: p.s, typ: r[0] === 'order' ? 'order' : 'kop', id: p.id }); }
  if (cmd === 'bort') {
    const nyck = r[0] + ':' + r[1];
    if (KONTO.bort !== nyck) { KONTO.bort = nyck; return oppnaMinaPost(r[0], r[1]); }
    const k = konto(); if (r[0] === 'order') k.order = k.order.filter(x => x.id !== r[1]); else k.innehav = k.innehav.filter(x => x.id !== r[1]);
    KONTO.bort = null; kontoSpara(); stangArk(); return renderPortfolj();
  }
  if (cmd === 'skapa' || cmd === 'sparakonto') return kontoSkapa();
  if (cmd === 'andrakonto') return oppnaKontoArk(true);
  if (cmd === 'push') return minaPush();
  if (cmd === 'hamta') { minaFel('mk-kodfel', 'Hämtar …'); return kontoAterstall($('#mk-kod')?.value).then(f => { if (f) minaFel('mk-kodfel', f); else renderPortfolj(); }); }
  if (cmd === 'radera') {
    if (KONTO.bort !== 'konto') { KONTO.bort = 'konto'; return renderPortfolj(); }
    kontoSkicka({ ...konto() });                                     // bevakningen tar bort kontot och personens fil
    S.konto = null; LS.del('konto'); LS.del('kontofil'); KONTO.fil = null; KONTO.bort = null; return renderPortfolj();
  }
}

/* ---------------------------------------------------------------- notiser */
const standalone = () => window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
function notisRuta() {
  if (PREVIEW) return `<div class="info">Notiser fungerar i den riktiga appen på hemskärmen, inte i förhandsvisningen.</div>`;
  const ios = /iPhone|iPad|iPod/.test(navigator.userAgent);
  if (ios && !standalone()) return `<div class="info varning"><b>Lägg först till appen på hemskärmen.</b><br>Tryck på Dela-knappen i Safari och välj <b>Lägg till på hemskärmen</b>. Öppna sedan appen därifrån och slå på notiser här.</div>`;
  if (!('serviceWorker' in navigator) || !('PushManager' in window)) return `<div class="info varning">Den här webbläsaren kan inte ta emot notiser.</div>`;
  const reg = LS.get('reg', null);
  const bekraftad = reg && (S.data?.prenumeranter || []).includes(reg.id);
  const perm = typeof Notification !== 'undefined' ? Notification.permission : 'default';
  let status = 'Av';
  if (perm === 'granted' && reg) status = bekraftad ? `På för nivå ${reg.niva}` : 'Registreras (klart inom några minuter)';
  if (perm === 'denied') status = 'Blockerade i telefonens inställningar';
  return `<div class="kort" style="padding:16px"><p style="margin-top:0">Du får en notis när det är dags att köpa eller sälja (kl. ${esc(S.data?.tider?.beslut_se || '21:30')}), om en stop loss nås och när marknaden byter läge.</p>
    <p><b>Status:</b> ${esc(status)}</p>
    <div class="falt"><label for="enhet">Namn på telefonen</label><input id="enhet" value="${esc(LS.get('namn', ''))}" placeholder="t.ex. Pappas iPhone"></div>
    <button class="knapp full" id="notis-pa">${reg ? 'Uppdatera notiser' : 'Slå på notiser'}</button>
    ${reg ? '<button class="knapp sek2 full" id="notis-av" style="margin-top:10px">Stäng av notiser</button>' : ''}</div>`;
}
function b64urlTillUint8(s) { const p = '='.repeat((4 - s.length % 4) % 4); return b64.av((s + p).replace(/-/g, '+').replace(/_/g, '/')); }
async function slaPaNotiser(av = false) {
  try {
    const reg = await navigator.serviceWorker.ready;
    if (!av) {
      const perm = await Notification.requestPermission();
      if (perm !== 'granted') { renderMer(); return; }
    }
    let sub = await reg.pushManager.getSubscription();
    if (!sub && !av) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: b64urlTillUint8(CFG.vapid) });
    if (!sub) return;
    const blob = await kryptera({ sub: sub.toJSON(), niva: S.niva, namn: LS.get('namn', ''), tid: Math.floor(Date.now() / 1000), lagen: true, avregistrera: av }, S.key);
    const url = `https://ntfy.sh/${CFG.ntfy}`;
    try { await fetch(url, { method: 'POST', body: JSON.stringify(blob) }); }
    catch { await fetch(url, { method: 'POST', body: JSON.stringify(blob), mode: 'no-cors' }); }
    if (av) { await sub.unsubscribe(); LS.del('reg'); }
    else LS.set('reg', { id: await sha16(sub.endpoint), niva: S.niva, tid: Date.now() });
  } catch (e) { console.warn(e); alertRuta('Det gick inte att slå på notiser: ' + e.message); }
  renderMer();
}
function alertRuta(t) { const r = $('#notis-ruta'); if (r) r.insertAdjacentHTML('afterbegin', `<div class="info varning">${esc(t)}</div>`); }

/* ---------------------------------------------------------------- detaljark */
function oppnaAktie(t) {
  const a = aktie(t); if (!a) return;
  const m = S.data.marknad, pos = nd().positioner.find(p => p.t === t);
  const forkl = {
    kop: `Signalen är tänd: ${esc(a.namn)} ligger på sitt lägsta på 10 dagar och nära dagens botten${m.oro ? '. Marknaden är orolig, så strategin köper på stängningskursen.' : ', men marknaden är lugn så strategin köper inte i dag.'}`,
    nara: `Om aktien stänger på eller under <b>${usd(a.trigger)}</b> i dag blir det köpsignal. Det är ${pct(a.avst_pct, 1, false)} under kursen nu, ungefär ${nf(a.avst_atr, 1)} normala dagsrörelser.`,
    bevaka: `Aktien har fallit men är ${pct(a.avst_pct, 1, false)} från köpnivån ${usd(a.trigger)}. ${a.poang >= 3 ? `${a.poang} av 7 översåldhetstecken är tända.` : ''}`,
    avvakta: m.oro ? `Ingen köpsignal i sikte. Köpnivån ${usd(a.trigger)} ligger ${pct(a.avst_pct, 1, false)} under kursen.` : 'Marknaden är lugn, så strategin köper inte i dag.',
  }[a.lage];
  const forklaring = a.utanfor ? `${a.lage_bas === 'kop' ? 'Signalen är tänd' : `Aktien är nära köpnivån ${usd(a.trigger)}`}, men säkerhetspoängen (${nf(a.sak, 0)}) är under ${poangKrav()}, som din risknivå (${esc(nivaInfo(S.niva).namn)}) kräver. Nivå 2 (Lugn) tar alla signaler, svaga i mindre storlek.` : forkl;
  $('#ark-innehall').innerHTML = `<button class="stang" aria-label="Stäng">✕</button>
    <div class="liten">${esc(a.sektor)}</div><h2 id="ark-rubrik" style="font-size:28px;margin:4px 0 8px">${esc(a.namn)} <span class="tk" style="font-family:var(--sans);font-size:18px;color:var(--muted)">${esc(a.t)}</span></h2>
    <div style="display:flex;gap:14px;align-items:center;flex-wrap:wrap">${chip(a.lage)}
      <span class="num" style="font-size:24px;font-weight:700">${usd(a.pris)}</span><span class="num ${klass(a.chg)}">${pil(a.chg)}${pct(a.chg, 2)} i dag</span>${spark(t, 120, 40)}</div>
    <p style="margin:14px 0">${forklaring}</p>
    ${ok(a.sak) ? `<div class="kort" style="padding:12px 16px;margin:0 0 12px"><div class="liten" style="margin-bottom:6px">Säkerhetspoäng${a.lage_bas === 'kop' ? '' : ' om signalen tänds nu'}</div>${sakMatare(a.sak)}
      <p class="liten" style="margin:8px 0 0">Bygger på hur mycket aktien rört sig de senaste 20 dagarna, dagsrörelsen i procent av kursen och hur nära dagens botten den ligger. Hög poäng gav större studs i snitt 2000–2026, men också större svängningar. Slutlig poäng sätts på stängningen.${poangKrav() ? ` Din nivå kräver minst ${poangKrav()}.` : ''}</p></div>` : ''}
    ${pos ? `<div class="info"><b>Modellen äger ${esc(a.t)}</b> sedan ${esc(kortDatum(pos.in_datum))} (${pct(pos.pris / pos.in_kurs - 1, 1)}). Take profit: stängning över ${usd(pos.tp)}.</div>` : ''}
    <dl class="rader kort" style="padding:4px 16px 8px">
      <div><dt>Triggerpris (köp under)</dt><dd class="num">${usd(a.trigger)}</dd></div>
      <div><dt>Avstånd</dt><dd class="num">${pct(-a.avst_pct, 1)}<small>${nf(a.avst_atr, 2)} dagsrörelser</small></dd></div>
      <div><dt>Översåldhet</dt><dd class="num">${a.poang} av 7</dd></div>
      <div><dt>Dagens spann</dt><dd class="num">${nf(a.lag, 2)}–${nf(a.hog, 2)}<small>stänger i nedersta ${pct(a.ibs, 0, false)}</small></dd></div>
      <div><dt>RSI(2)</dt><dd class="num">${nf(a.rsi2, 0)}</dd></div>
      <div><dt>Normal dagsrörelse (ATR)</dt><dd class="num">${usd(a.atr)}<small>${pct(a.atr / a.pris, 1, false)}</small></dd></div>
      <div><dt>Lägsta stängning 9 dagar</dt><dd class="num">${usd(a.l9)}</dd></div>
      <div><dt>Rörlighet (20 dagar)</dt><dd class="num">${pct(a.svol, 0, false)}<small>i årstakt</small></dd></div>
    </dl>
`;
  $('#ark').classList.add('oppen'); $('#ark-bak').classList.add('oppen');
}
function stangArk() { $('#ark').classList.remove('oppen'); $('#ark-bak').classList.remove('oppen'); KONTO.bort = null; }

/* ---------------------------------------------------------------- realtid (valfritt, Finnhub) */
let ws = null, wsSym = new Set(), ritaSnart = null;
function realtid() {
  const key = LS.get('finnhub', ''), d = S.data;
  if (!key || !d || PREVIEW) { if (ws) { ws.close(); ws = null; } return; }
  const nu = Date.now() / 1000;
  if (!(nu >= d.tider.oppnar_unix && nu <= d.tider.stanger_unix) || d.vy !== 'idag') return;
  const vill = new Set([...nd().positioner.map(p => p.t), ...d.aktier.filter(r => ['kop', 'nara'].includes(r[5])).slice(0, 45).map(r => r[0])]);
  if (!ws || ws.readyState > 1) {
    ws = new WebSocket('wss://ws.finnhub.io?token=' + encodeURIComponent(key)); wsSym = new Set();
    ws.onopen = () => realtid();
    ws.onmessage = e => { try { const m = JSON.parse(e.data); if (m.type === 'trade') m.data.forEach(tr => livePris(tr.s, tr.p)); } catch {} };
    return;
  }
  if (ws.readyState !== 1) return;
  vill.forEach(s => { if (!wsSym.has(s)) { ws.send(JSON.stringify({ type: 'subscribe', symbol: s.replace('-', '.') })); wsSym.add(s); } });
}
function livePris(sym, p) {
  const t = sym.replace('.', '-'), d = S.data, b = aktie(t); if (!b || !ok(p)) return;
  const hog = Math.max(b.hog, p), lag = Math.min(b.lag, p);
  const ibs = hog > lag ? (p - lag) / (hog - lag) : 0.5;
  const signal = p <= b.l9 && ibs < 0.2;
  const trigger = hog > lag ? Math.min(b.l9, lag + 0.2 * (hog - lag)) : b.l9;
  const avst_atr = Math.max(0, (p - trigger) / b.atr), avst_pct = Math.max(0, p / trigger - 1);
  let lage = signal ? 'kop' : avst_atr <= 0.5 ? 'nara' : (avst_atr <= 1.5 || b.poang >= 3) ? 'bevaka' : 'avvakta';
  if (!d.marknad.oro) lage = lage === 'kop' ? 'bevaka' : 'avvakta';
  S.live[t] = { pris: p, hog, lag, ibs, signal, trigger, avst_atr, avst_pct, lage, chg: p / (b.pris / (1 + b.chg)) - 1 };
  clearTimeout(ritaSnart); ritaSnart = setTimeout(rita, 800);
}

/* ---------------------------------------------------------------- ritning och händelser */
function rita() {
  if (!S.data) return;
  renderIdag(); renderAktier();
  if (!document.activeElement?.matches?.('#v-portfolj input')) renderPortfolj();
  if (S.flik !== 'mer' || !document.activeElement || !document.activeElement.matches('#v-mer input')) renderMer();
  liveStatus();
  $('#kalla').textContent = S.data.kalla || '';
}
function visa(data) {
  S.data = data; S.live = {};
  if (!(data.risk?.nivaer || []).some(n => n.niva === S.niva)) S.niva = 3;
  rita(); realtid();
  hamtaAvgifter();
}
function byt(flik) {
  S.flik = flik;
  document.querySelectorAll('.vy').forEach(v => v.classList.toggle('aktiv', v.id === 'v-' + flik));
  document.querySelectorAll('.meny button').forEach(b => b.toggleAttribute('aria-current', b.dataset.flik === flik));
  const hash = hashFor(flik);
  if (location.hash.slice(1) !== hash) history.replaceState(null, '', '#' + hash);
  window.scrollTo({ top: 0 });
}
document.addEventListener('click', e => {
  const el = e.target.closest('[data-maklare],[data-flik],[data-ga],[data-filter],[data-aktie],[data-niva],[data-vniva],[data-uv],[data-rek],[data-till],[data-fstrat],[data-fval],[data-mina],#visa-fler,#ark-bak,.stang,#notis-pa,#notis-av,#stor-text,#las-om');
  if (!el) return;
  if (el.dataset.mina) { e.preventDefault(); return minaKlick(el.dataset.mina); }
  if (el.dataset.maklare) { LS.set('maklare', el.dataset.maklare); renderFlik(S.flik); if (S.flik !== 'idag') renderIdag(); return; }
  if (el.dataset.flik) { const f = el.dataset.flik; if (S.uv[f] && S.uv[f] !== UNDERVY[f]?.[0][0]) { delete S.uv[f]; if (S.data) renderFlik(f); } return byt(f); }
  if (el.dataset.filter) { e.preventDefault(); S.filter = S.filter === el.dataset.filter ? 'alla' : el.dataset.filter; S.visa = 40; LS.set('filter', S.filter); if (el.dataset.ga) byt(el.dataset.ga); renderAktier(); return; }
  if (el.dataset.ga) return byt(el.dataset.ga);
  if (el.dataset.aktie) return oppnaAktie(el.dataset.aktie);
  if (el.dataset.vniva) { S.vniva = +el.dataset.vniva; renderPortfolj(); return; }
  if (el.dataset.rek) { const i = el.dataset.rek.indexOf(':'); return oppnaRek(el.dataset.rek.slice(0, i), el.dataset.rek.slice(i + 1)); }
  if (el.dataset.till && !el.dataset.uv) { $('#' + el.dataset.till)?.scrollIntoView({ block: 'start' }); return; }
  if (el.dataset.uv) {
    const [f, v] = el.dataset.uv.split(':'); S.uv[f] = v; renderFlik(f);
    if (S.flik !== f) byt(f); else history.replaceState(null, '', '#' + hashFor(f));
    const mal = el.dataset.till && $('#' + el.dataset.till); if (mal) mal.scrollIntoView({ block: 'start' }); else window.scrollTo({ top: 0 }); return;
  }
  if (el.dataset.fstrat) { FV.strat = el.dataset.fstrat; fSpara(); renderPortfolj(); return; }
  if (el.dataset.fval) { const [f, v] = el.dataset.fval.split(':'); FV[f] = f === 'scen' ? v : +v || (f === 'pris' ? null : 0); fSpara(); renderPortfolj(); return; }
  if (el.dataset.niva) { S.niva = +el.dataset.niva; S.vniva = S.niva; LS.set('niva', S.niva); rita(); if (LS.get('reg', null)) slaPaNotiser(); return; }
  if (el.id === 'visa-fler') { S.visa += 60; renderAktier(); return; }
  if (el.id === 'ark-bak' || el.classList.contains('stang')) return stangArk();
  if (el.id === 'notis-pa') { LS.set('namn', ($('#enhet')?.value || '').trim()); return slaPaNotiser(false); }
  if (el.id === 'notis-av') return slaPaNotiser(true);
  if (el.id === 'stor-text') { const s = document.documentElement.classList.toggle('stor'); LS.set('stor', s); renderMer(); return; }
  if (el.id === 'las-om') { LS.del('nyckel'); LS.del('cache'); location.reload(); }
});
document.addEventListener('input', e => {
  if (['f-start', 'f-spar', 'f-pris'].includes(e.target.id)) {
    const v = +e.target.value.replace(/[^\d]/g, ''), f = e.target.id.slice(2);
    FV[f] = f === 'pris' ? (v >= 10000 ? v : FV.pris) : v; fSpara();
    clearTimeout(FERR.vanta); FERR.vanta = setTimeout(ferrUppdatera, 250); return;
  }
  if (e.target.id === 'mina-sok') { $('#mina-val').innerHTML = minaVal(e.target.value); return; }
  if (['mf-antal', 'mf-kurs'].includes(e.target.id)) return minaSumma();
  if (e.target.id === 'sok') { S.sok = e.target.value; S.visa = 40; const pos = e.target.selectionStart; renderAktier(); const s = $('#sok'); s.focus(); s.setSelectionRange(pos, pos); }
});
document.addEventListener('change', e => {
  if (e.target.id === 'kapital') { const v = +e.target.value.replace(/[^\d]/g, ''); if (v > 0) { S.kapital = v; LS.set('kapital', v); rita(); } }
  if (['f-start', 'f-spar', 'f-pris'].includes(e.target.id)) { clearTimeout(FERR.vanta); e.target.blur(); renderPortfolj(); return; }
  if (e.target.id === 'f-skatt') { FV.skatt = e.target.checked; fSpara(); ferrUppdatera(); return; }
  if (e.target.id === 'finnhub') { LS.set('finnhub', e.target.value.trim()); realtid(); }
  if (e.target.id === 'enhet') LS.set('namn', e.target.value.trim());
  if (e.target.id === 'mk-klass') { LS.set('klass_' + mkVal(), e.target.value); renderMer(); return; }
  if (e.target.id === 'mina-mejl' && konto()) { S.konto.mejl = e.target.checked; kontoSpara(); renderPortfolj(); }
});
document.addEventListener('keydown', e => { if (e.key === 'Escape') stangArk(); });
['pointermove', 'touchmove'].forEach(t => document.addEventListener(t, e => { kurvHover(e); jmfHover(e); fanHover(e); borsHover(e); facitHover(e); }, { passive: true }));
['pointerleave', 'touchend', 'pointerout'].forEach(t => document.addEventListener(t, e => { if (e.type !== 'pointerout' || !e.relatedTarget?.closest?.('[data-kurva],[data-jmf],[data-fan],[data-bors],[data-facit]')) { kurvSlut(e); jmfSlut(e); fanSlut(e); borsSlut(e); facitSlut(e); } }, { passive: true }));
addEventListener('mnc-data', () => visa(window.MNC_DATA));
addEventListener('hashchange', () => {
  const h = location.hash.slice(1), f = franHash(h);
  if (!['idag', 'aktier', 'portfolj', 'mer'].includes(f)) return;
  if (h === f && UNDERVY[f]) delete S.uv[f];
  byt(f); if (S.data) renderFlik(f);
});
document.addEventListener('visibilitychange', () => { if (!document.hidden) { hamta(true); kontoFilHamta(); } });
navigator.serviceWorker?.addEventListener?.('message', e => { if (e.data?.mnc === 'oppna') { const h = new URL(e.data.url || './', location.href).hash; if (h && h !== location.hash) location.hash = h; } });
setInterval(() => { if (!document.hidden) { const el = $('#nedrakning'); if (el && S.data) el.textContent = '⏱ ' + nedrakning(S.data); liveStatus(); } }, 15000);
setInterval(() => { if (!document.hidden && !PREVIEW) hamta(true); }, 60000);

/* ---------------------------------------------------------------- start */
async function start() {
  const f = franHash(location.hash.slice(1));
  if (PREVIEW) { $('#app').classList.remove('dold'); if (['idag', 'aktier', 'portfolj', 'mer'].includes(f)) byt(f); visa(window.MNC_DATA); return; }
  if ('serviceWorker' in navigator) navigator.serviceWorker.register('sw.js').catch(() => {});
  S.key = await sparadNyckel().catch(() => null);
  if (!S.key) { $('#las').classList.remove('dold'); $('#kod').focus(); return; }
  $('#app').classList.remove('dold');
  if (['idag', 'aktier', 'portfolj', 'mer'].includes(f)) byt(f);
  const c = LS.get('cache', null);
  if (c) { try { visa(c.ct ? await dekryptera(c, S.key) : c); liveStatus('fel'); } catch {} }
  hamta();
}
$('#las-form').addEventListener('submit', async e => {
  e.preventDefault();
  const kod = $('#kod').value; if (!kod.trim()) return;
  $('#las-fel').textContent = 'Kontrollerar …';
  try {
    const key = await hamtaNyckel(kod);
    let txt;
    try { const r = await fetch(dataUrl(), { headers: { Accept: 'application/vnd.github.raw' }, cache: 'no-store' }); if (!r.ok) throw 0; txt = await r.text(); }
    catch { txt = await (await fetch(rawUrl() + '?t=' + Date.now(), { cache: 'no-store' })).text(); }
    const blob = JSON.parse(txt);
    await dekryptera(blob, key);
    LS.set('nyckel', b64.till(await crypto.subtle.exportKey('raw', key)));
    location.reload();
  } catch (err) { $('#las-fel').textContent = 'Fel kod, eller ingen kontakt. Försök igen.'; }
});
start();
}

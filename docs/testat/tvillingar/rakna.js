// Räkning för frihandsvalet. Samma regel och kostnadsmodell som kod/p04_motor.py, i webbläsaren.
const Rakna = (() => {
  // kurser: base64 med 16-bitars heltal, förändring i tiotusendelar (log), -32768 = ingen kurs den dagen
  function avkoda(o) {
    const s = atob(o.d), n = s.length / 2, L = new Float64Array(n); let v = 0;
    for (let i = 0; i < n; i++) { let d = s.charCodeAt(2 * i) | s.charCodeAt(2 * i + 1) << 8; if (d > 32767) d -= 65536; if (d === -32768) L[i] = NaN; else { v += d; L[i] = v / 1e4; } }
    const hand = new Uint8Array(n).fill(1); for (let i = 0; i < n; i++) if (isNaN(L[i])) hand[i] = 0; for (const i of o.ej) hand[i] = 0;
    const oms = o.o.slice(); for (let i = oms.length - 2; i >= 0; i--) if (oms[i] == null) oms[i] = oms[i + 1];
    return { L, hand, oms };
  }
  const halvspread = m => Math.min(40, Math.max(1.5, 40 * Math.max(m, 1) ** -0.35));
  // z-tal för gapet a minus b på dag t, 60 dagar
  function gap(a, b, t, n = 60) {
    let m = 0, v = 0, k = 0; for (let i = Math.max(0, t - n + 1); i <= t; i++) { const x = a.L[i] - b.L[i]; if (!isNaN(x)) { m += x; v += x * x; k++; } }
    if (k < .9 * n) return null; m /= k; const sd = Math.sqrt(Math.max(v / k - m * m, 1e-12)); return { m, sd, z: (a.L[t] - b.L[t] - m) / sd };
  }
  // alla affärer enligt regeln: in vid |z| >= 2, ut vid |z| <= 1 eller efter 20 handelsdagar. rikt 1 = köp a, blanka b
  function simulera(a, b, dagar) {
    const n = a.L.length, ut = [], man0 = +dagar[0].slice(0, 4) * 12 + +dagar[0].slice(5, 7), man = t => +dagar[t].slice(0, 4) * 12 + +dagar[t].slice(5, 7) - man0;
    let lage = 0, ti = 0, z0 = 0, vanta = 0;
    for (let t = 60; t < n; t++) {
      const s = a.L[t] - b.L[t];
      if (!lage) {
        if (isNaN(s)) continue; const g = gap(a, b, t); if (!g) continue;
        if (vanta && g.z * vanta < 1) vanta = 0;
        if (Math.abs(g.z) >= 2 && !vanta && a.hand[t] && b.hand[t]) { lage = g.z > 0 ? -1 : 1; ti = t; z0 = g.z; }
        continue;
      }
      let orsak = 0, tu = t;
      if (isNaN(s)) { orsak = 4; tu = t - 1; } else {
        let m = 0, v = 0, k = 0; for (let i = t - 59; i <= t; i++) { const x = a.L[i] - b.L[i]; if (!isNaN(x)) { m += x; v += x * x; k++; } }
        m /= k; const z = (s - m) / Math.sqrt(Math.max(v / k - m * m, 1e-12));
        if (z * lage >= -1) orsak = 1; else if (t - ti >= 20) orsak = 3; else if (t === n - 1) orsak = 5;
      }
      if (!orsak) continue;
      const brutto = lage * (Math.exp(a.L[tu] - a.L[ti]) - Math.exp(b.L[tu] - b.L[ti])), k = man(ti), dgr = (Date.parse(dagar[tu]) - Date.parse(dagar[ti])) / 864e5;
      const kostnad = 2 * (10 + halvspread(a.oms[k]) + halvspread(b.oms[k])) / 1e4 + .03 * dgr / 365;
      if (dagar[ti] >= "2015-01-01") ut.push({ ti, tu, rikt: lage, z: z0, brutto, kostnad, netto: brutto - kostnad, orsak });
      if (orsak === 3) vanta = -lage; lage = 0;
    }
    return ut;
  }
  function samvariation(a, b, n = 250) {
    const N = a.L.length; let k = 0, sa = 0, sb = 0, saa = 0, sbb = 0, sab = 0;
    for (let i = N - n; i < N; i++) { const x = a.L[i] - a.L[i - 1], y = b.L[i] - b.L[i - 1]; if (isNaN(x) || isNaN(y)) continue; k++; sa += x; sb += y; saa += x * x; sbb += y * y; sab += x * y; }
    return k < 100 ? null : (sab / k - sa * sb / k / k) / Math.sqrt((saa / k - (sa / k) ** 2) * (sbb / k - (sb / k) ** 2));
  }
  // kostnad i kronor för att öppna och stänga: kop och bla är rader ur frihand.json, n = kronor per aktie, dagar = kalenderdagar
  function kostnad(vag, kop, bla, n, dagar, K) {
    const cI = Math.min(Math.max(49, .0005 * n), Math.max(10, .0005 * n) + 7.59 + .0000357 * n), cN = Math.min(Math.max(1, .0025 * n), Math.max(39, .0015 * n), Math.max(69, .00069 * n), 99);
    const hel = x => x[5] ?? 2 * halvspread(x[4]), avg = bla[6] ?? 3, ar = dagar / 365, spread = n * (hel(kop) + hel(bla)) / 1e4;
    if (vag === "ibkr") { const c = 4 * cI, l = n * avg / 100 * ar; return { courtage: c, spread, lan: l, summa: c + spread + l }; }
    const fast = vag === "nordnet" ? K.nn_fast : K.av_fast, minst = vag === "nordnet" ? K.nn_ranta : bla[7] ? K.av30 : K.av, l = dagar > 0 ? fast + n * Math.max(minst, avg) / 100 * ar : 0;
    return { courtage: 4 * cN, spread, lan: l, summa: 4 * cN + spread + l };
  }
  return { avkoda, gap, simulera, samvariation, kostnad, halvspread };
})();
if (typeof module !== "undefined") module.exports = Rakna;

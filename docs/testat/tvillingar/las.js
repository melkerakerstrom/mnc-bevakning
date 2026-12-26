// Läser sidans data. Finns filen krypterad (namn.enc.json, samma format som appens senaste.json) låses den upp med nyckeln
// som appen redan har sparat efter familjekoden. Annars läses den öppna filen.
const LAS = (() => {
  const b = s => Uint8Array.from(atob(s), c => c.charCodeAt(0)); let nyckel;
  const hamtaNyckel = () => nyckel ??= (async () => { let r = null; try { r = JSON.parse(localStorage.getItem(NYCKELNAMN)); } catch (e) { } if (!r) { location.replace("../../index.html"); throw new Error("Appen är låst"); } return crypto.subtle.importKey("raw", b(r), "AES-GCM", false, ["decrypt"]); })();
  const NYCKELNAMN = "mnc.nyckel";
  return async f => {
    const e = await fetch(f.replace(/\.json$/, ".enc.json"));
    if (!e.ok) { const r = await fetch(f); if (!r.ok) throw new Error(f + " " + r.status); return r.json(); }
    const x = await e.json(), gz = await crypto.subtle.decrypt({ name: "AES-GCM", iv: b(x.iv) }, await hamtaNyckel(), b(x.ct));
    return new Response(new Blob([gz]).stream().pipeThrough(new DecompressionStream("gzip"))).json();
  };
})();

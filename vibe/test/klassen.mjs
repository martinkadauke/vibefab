// Two stylesheets that target the same class without knowing about each other: this turned a button into a 38 px narrow tile (.vl was both the top bar and the load button).
//   node vibe/test/klassen.mjs      reads only the files in v10/page. Reports every class styled by more than one file, alone (.x{…}) or as an ancestor (.x button{…}). To extend a foreign class,
//   write your own (.wk-karte.op-bett). Exempt are the two whose job this is: vibe-schale.css (the skin over everything) and vibe-bausteine.css
// And every class that already exists on the base page (review8.html and its scripts): a sheet named its class .tg, which is the header row of the parts list there; it fell apart
import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath } from 'node:url';
const ort = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../v10/page');
const je = new Map();
for (const f of fs.readdirSync(ort).filter(f => /^vibe-.*\.css$/.test(f) && !/^vibe-(schale|bausteine)\.css$/.test(f))) {
  let t = fs.readFileSync(path.join(ort, f), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/@media[^{]*\{/g, '').replace(/@keyframes[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/g, '');
  for (const m of t.matchAll(/([^{}]+)\{([^{}]*)\}/g)) for (const w of m[1].split(/,(?![^(]*\))/)) {
    const s = w.trim(), k = s.match(/^\.([\w-]+)((?:\.[\w-]+|\[[^\]]*\]|:[\w-]+(?:\([^)]*\))?)*)(\s*[>+~]?\s*(.*))?$/); if (!k || /\.[a-z]|:has\(/i.test(k[2])) continue;
    const allein = !k[4], dach = k[4] && !/\.[a-z]/i.test(k[4]);          // (.x{…} · .x button{…}: beides trifft jedes fremde .x)
    if (!allein && !dach) continue; if (!je.has(k[1])) je.set(k[1], new Map()); const d = je.get(k[1]); if (!d.has(f)) d.set(f, []); d.get(f).push(s + '{' + m[2].slice(0, 70) + '}');
  }
}
const aktiv = /^(an|aus|da|weg|auf|gross|rec|laeuft|leise|gut|stark|fertig|warnung|breit|leer|ohne|neu|jetzt|vi|dreht|on|klein)$/;          // (states that only mean something together with a class of their own)
let n = 0; for (const [k, d] of [...je].sort()) if (d.size > 1 && !aktiv.test(k)) { n++; console.log('ZWEIMAL .' + k); for (const [f, r] of d) console.log('    ' + f + ': ' + r[0]); }
// ---- against the base page
const NICHT = /^(page8|projects|workshop|new-project)\./, WERKSTATT = /^vibe-(schale|musik)\.css$/, GEWOLLT = /^(bar)$/;          // (own pages · not loaded there, or the skin over everything · the top bar, deliberately extended)
const grund = new Map(), merk = (k, f) => { if (/^[a-z][\w-]*$/i.test(k) && !grund.has(k)) grund.set(k, f); };
for (const f of fs.readdirSync(ort).filter(f => /\.(css|js|html)$/.test(f) && !/^vibe-/.test(f) && !NICHT.test(f))) {
  const t = fs.readFileSync(path.join(ort, f), 'utf8');
  for (const m of t.matchAll(/class(?:Name)?\s*=\s*\\?["'`]([^"'`]*)/g)) m[1].replace(/\$\{[^}]*\}/g, ' ').split(/\s+/).forEach(k => merk(k, f));
  for (const m of t.matchAll(/classList\.(?:add|toggle)\(([^)]*)\)/g)) for (const q of m[1].matchAll(/['"]([\w-]+)['"]/g)) merk(q[1], f);
  if (!/\.js$/.test(f)) for (const m of t.matchAll(/(?:^|[}\s,{;])\.([a-z][\w-]*)(?=[\s{.:,>\[])/gim)) merk(m[1], f);
}
for (const f of fs.readdirSync(ort).filter(f => /^vibe-.*\.css$/.test(f) && !WERKSTATT.test(f))) {
  const t = fs.readFileSync(path.join(ort, f), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '').replace(/@media[^{]*\{/g, '').replace(/@keyframes[^{]*\{(?:[^{}]*\{[^{}]*\})*[^{}]*\}/g, ''), da = new Set();
  for (const m of t.matchAll(/([^{}]+)\{[^{}]*\}/g)) for (const w of m[1].split(/,(?![^(]*\))/)) {
    const k = w.trim().match(/^\.([\w-]+)((?:\[[^\]]*\]|:[\w-]+(?:\([^)]*\))?)*)(\s*[>+~]?\s*(.*))?$/);
    if (k && !(k[4] && /\.[a-z]/i.test(k[4])) && grund.has(k[1]) && !GEWOLLT.test(k[1]) && !da.has(k[1])) { da.add(k[1]); n++; console.log('GRUNDSEITE .' + k[1] + ' (' + grund.get(k[1]) + ') wird umgestaltet von ' + f + ': ' + w.trim()); }
  }
}
if (!grund.has('tg') || !grund.has('tr')) { n++; console.log('Die Kopfzeile der Teileliste (.tg) wird nicht mehr gefunden: Diese Prüfung sieht nichts.'); }
console.log(n ? n + ' Klassen gehören zwei Dateien' : 'ALLES GUT'); process.exit(n ? 1 : 0);

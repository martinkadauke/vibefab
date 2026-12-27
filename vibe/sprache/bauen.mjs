// The English dictionary v10/page/vibe-en.js, one line per text, kept in step with the program:
//   node --expose-internals --no-warnings vibe/sprache/bauen.mjs                 what is missing? (exit 1 when something is: the deployment asks this)
//   node … bauen.mjs --offen <file>          the missing ones as JSON, for uebersetzen.py          node … bauen.mjs --hinein <file>          takes translations in, throws out what the program does not say any more
// vibe/sprache/nachziehen.sh does all three. A better word for something: change it in vibe-en.js by hand, it stays.
import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath } from 'node:url'; import { liste } from './sammeln.mjs';
const ZIEL = path.join(path.dirname(fileURLToPath(import.meta.url)), '../../v10/page/vibe-en.js'), KOPF = '// vibeFab in English: {German text: English text}. Made by vibe/sprache/bauen.mjs, read by en.js and v10/work/werkstatt_englisch.py. A word may be bettered here by hand.\nwindow.VIBE_EN={\n';
const lies = () => { try { const t = fs.readFileSync(ZIEL, 'utf8'); return JSON.parse(t.slice(t.indexOf('{\n', t.indexOf('VIBE_EN')), t.lastIndexOf('}') + 1)); } catch { return {}; } };
const d = lies(), [was, datei] = process.argv.slice(2), luecken = t => (t.match(/\{\}/g) || []).length, passt = (de, en) => { const z = [...String(en).matchAll(/\{(\d+)\}/g)].map(m => +m[1]).sort((a, b) => a - b); return z.length === luecken(de) && z.every((n, i) => n === i + 1); };
if (was === '--hinein') { const neu = JSON.parse(fs.readFileSync(datei, 'utf8')); for (const [de, en] of Object.entries(neu)) if (!(de in d) && passt(de, en)) d[de] = en; const da = new Set(liste.map(x => x.t)); for (const de of Object.keys(d)) if (!da.has(de)) delete d[de];
  fs.writeFileSync(ZIEL, KOPF + Object.keys(d).sort((a, b) => (a < b ? -1 : 1)).map(k => JSON.stringify(k) + ':' + JSON.stringify(d[k])).join(',\n') + '\n}\n'); }
const fehlt = liste.filter(x => !(x.t in d)), krumm = Object.entries(d).filter(([de, en]) => !passt(de, en));
if (was === '--offen') fs.writeFileSync(datei, JSON.stringify(fehlt));
console.log(`${liste.length} Texte, ${fehlt.length} ohne Englisch${krumm.length ? ', ' + krumm.length + ' mit falschen Lücken' : ''}`); if (was !== '--offen') fehlt.slice(0, 20).forEach(x => console.log('  ' + x.wo[0] + '  ' + x.t.slice(0, 120))); krumm.slice(0, 9).forEach(([de]) => console.log('  Lücken: ' + de.slice(0, 120)));
process.exit(was === '--offen' ? 0 : fehlt.length || krumm.length ? 1 : 0);

// Every German text a person can get to see, out of the program itself -> texte.json: [{t: 'Lädt {} %', wo: ['vibe-laden.js:38']}]. {} stands for what is put in while it runs.
//   node --expose-internals --no-warnings vibe/sprache/sammeln.mjs <output file>          (the parser is the one inside Node: nothing to install)
// JavaScript: strings, templates and chains of "+"; a choice inside (a ? 'x' : 'y') is a hole, and both answers are texts of their own. Python: strings, "%" and "+" (python_texte.py).
// Not taken: comments, class names, addresses, keys, what goes to the log, and what is said to Claude (long instructions).
import fs from 'node:fs'; import path from 'node:path'; import { createRequire } from 'node:module'; import { spawnSync } from 'node:child_process'; import { fileURLToPath } from 'node:url';
const acorn = createRequire(import.meta.url)('internal/deps/acorn/acorn/dist/acorn'), HIER = path.dirname(fileURLToPath(import.meta.url)), REPO = path.join(HIER, '../..'), PAGE = path.join(REPO, 'v10/page');

// a text for people: German by its letters or its words, and no code
const DEUTSCH = /[äöüÄÖÜß„“]|\b(?:was|wo|wie|[Ww]elche[rsnm]?|[Ww]omit|[Ww]ofür|[Ww]oran|[Ww]ohin|[Ww]arum|[Ww]ann|[Ww]er|[Gg]edruckt|[Gg]efräst|kommt|steht|liegt|der|die|das|den|dem|des|und|oder|ist|sind|nicht|ein|eine|einen|einer|einem|für|mit|auf|wird|wurde|noch|kein|keine|keinen|von|vom|zum|zur|beim|hier|jetzt|erst|dein|deine|du|dir|dich|bis|aus|nach|wenn|schon|mehr|alle|alles|ohne|fertig|laden|neu|neue|neuer|im|am|ans|ins|in|an|ab|zu|es|er|sie|sich|geht|gibt|kann|war|hat|haben|weg|heute|gestern|seit|vor|etwa|höchstens|mindestens|Fehler|Datei|Dateien|Teil|Teile|Name|Farbe|Platte|Bett|Holz|Brett|Projekt|Projekte|Drucker|Druck|Bild|Bilder|Film|Job|Auftrag|Stunden|Minuten|Tagen|Stand|Mitte|Links|Rechts|links|rechts|vorn|hinten|oben|unten|Oben|Unten|Vorn|Hinten|Dicke|Tiefe|Breite|Bohrung|Tasche|Laser|Wand|Boden|Wartet|Bereit|Weiter|Abbrechen|Pause|Stopp|Start|Senden|Speichern|Schriftart|Schrift|Gravur|Kante|Kontur|Radius|Winkel|Anzahl|Material|Abstand|Lage|Halt|Rand|Muster|Raster|Rest|Beleg|Ort|Notiz|Preis|Menge|Tempo|Leistung|Zeit|Dauer|Datum|Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag|Januar|Februar|Mai|Juni|Juli|Oktober|Dezember)\b/;
const CODE = /^[\w-]*$|^[#.][\w-]|[{};]\s*$|^\s*[<(]|=>|\bfunction\b|^https?:|^\/|^data:|^[MLHVCSQTAZmlhvcsqtaz][\d\s.,-]+|\b(?:px|rgba?|var\(|calc\(|solid|flex|grid)\b.*[;:)]|^[a-z]+(?:[-_][a-z0-9]+)+$|uniform |precision |gl_/;
export function istText(t) {
  const s = t.replace(/\{\}/g, ' ').trim(); if (s.length < 2 || t.length > 420 || !/[A-Za-zÄÖÜäöüß]{2}/.test(s)) return false;
  if (t.includes('{}') && (/^[a-zäöüß]{3,}(?:en|ern|eln)$/.test(s) || /^[A-ZÄÖÜ][a-zäöüß]+:$/.test(s) && !ENGLISCH.has(s.slice(0, -1)))) return true;          // ("{} ausschalten", "Weg: {}")
  if (/^[a-zäöüß]+$/.test(s)) return /[äöüß]/.test(s) || KLEIN.has(s); if (CODE.test(s) && !/^(?:3D-)?[A-ZÄÖÜ][a-zäöüß]{2,}$/.test(s)) return false; if (/^[A-ZÄÖÜ][a-zäöüß]+$/.test(s)) return !ENGLISCH.has(s);
  return DEUTSCH.test(s) || /^[A-ZÄÖÜ][\wÄÖÜäöüß-]+[,:]?(?: [\wÄÖÜäöüß.,:%–?!…()„“-]+)+$/.test(s);
}
const KLEIN = new Set('fertig läuft wartet offen gedruckt gefräst geslict rechnet druckt pausiert aus an auf ab da weg frei belegt verbunden getrennt gebrochen verbraucht stumpf bestellt vorrätig leer voll halb links rechts vorn hinten oben unten außen innen mitte schwarz weiß rot blau gelb orange braun rosa lila silber gold klar transparent grau heute gestern jetzt eben noch etwa und oder mit ohne nur kein keine keiner von bis'.split(' '));
const ENGLISCH = new Set('Error Escape Enter Tab Delete Backspace Space Control Meta Shift Alt Content Accept Origin Bearer Authorization Cookie Location Referer Image Number String Object Array Boolean Function Promise Blob File Map Set Date Math Json Object Float32 Uint8 Regular Medium Bold Default Slicer Filament Blender Kelvin Carvera Makera Bambu Jellyfin Home Assistant Klipper Cura Docker Chrome Safari Firefox Edge Android Windows Linux Mac Port Host Token Text Video Audio Foto'.split(' '));

// (code, patterns and word lists that look like sentences)
const KRAM = /\\[.\w(]|@[A-Z]+@|[;=]\s*\w+[.(]\w*|\w\(\w+,|\+=|\|\w+\||^(?:[a-zäöüß]+ ){7,}[a-zäöüß]+$|\bG\d+G\d+/;
const aus = new Map(), nimm = (t, wo) => { t = t.replace(/\s+/g, ' ').trim(); if (KRAM.test(t) || !istText(t) || /^[{}\s·,.:;%()×°-]*$/.test(t)) return; const l = aus.get(t) || []; if (l.length < 4) l.push(wo); aus.set(t, l); };
const NIE = new Set(['querySelector', 'querySelectorAll', 'closest', 'matches', 'getElementById', 'addEventListener', 'removeEventListener', 'setAttribute', 'getAttribute', 'removeAttribute', 'startsWith', 'getItem', 'setItem', 'createElement', 'createElementNS', 'getUniformLocation', 'log', 'warn', 'error', 'debug', 'RegExp', 'require', 'import', 'fetch', 'postMessage', 'split', 'replace', 'test', 'match', 'getContext', 'dispatchEvent', 'CustomEvent', 'Event', 'canPlayType', 'execCommand']);
function teile(n) {          // the pieces of a chain -> [text or null (a hole)], or null when it is no text at all
  if (n.type === 'Literal') return typeof n.value === 'string' ? [n.value] : [null];
  if (n.type === 'TemplateLiteral') return n.quasis.flatMap((q, i) => [q.value.cooked, ...(i < n.expressions.length ? [null] : [])]);
  if (n.type === 'BinaryExpression' && n.operator === '+') { const a = teile(n.left), b = teile(n.right); return [...a, ...b]; }
  return [null];
}
// (a choice in the middle of a chain: name + (an ? ' ausschalten' : ' einschalten') is "{} ausschalten" and "{} einschalten")
const wahlen = m => (m.type === 'ConditionalExpression' ? [...wahlen(m.consequent), ...wahlen(m.alternate)] : m.type === 'Literal' && typeof m.value === 'string' ? [m.value] : []);
const zusammen = l => l.map(x => (x === null ? '{}' : x)).join('').replace(/(?:\{\}\s*){2,}/g, m => (/\s$/.test(m) ? '{} ' : '{}'));
function js(text, name, ab = 0) {
  let baum; try { baum = acorn.parse(text, { ecmaVersion: 'latest', sourceType: 'module', locations: true, allowReturnOutsideFunction: true, allowAwaitOutsideFunction: true }); } catch { baum = acorn.parse(text, { ecmaVersion: 'latest', sourceType: 'script', locations: true }); }
  (function geh(n, eltern) {
    if (!n || typeof n.type !== 'string') return; const wo = name + ':' + (n.loc.start.line + ab);
    const wahl = m => wahlen(m).forEach(v => { if (/^ [A-Za-zÄÖÜäöüß]{3}/.test(v)) nimm('{}' + v, wo); else if (/[A-Za-zÄÖÜäöüß]{3} $/.test(v)) nimm(v + '{}', wo); });
    if (n.type === 'ImportDeclaration' || n.type === 'ExportNamedDeclaration' && n.source) return;
    if (n.type === 'CallExpression') { const f = n.callee.property ? n.callee.property.name : n.callee.name, zweite = f === 'setAttribute' && n.arguments[0] && /^(title|aria-label|placeholder|alt|aria-valuetext)$/.test(n.arguments[0].value || ''); geh(n.callee, n); n.arguments.forEach((a, i) => { if (NIE.has(f) && !(zweite && i === 1) && a.type !== 'ArrowFunctionExpression' && a.type !== 'FunctionExpression' && !(f === 'replace' && i === 1)) { if (!/Literal/.test(a.type)) geh(a, n); return; } geh(a, n); }); return; }
    if (n.type === 'Property') { if (n.computed) geh(n.key, n); geh(n.value, n); return; }
    if (n.type === 'MemberExpression') { geh(n.object, n); if (n.computed && n.property.type !== 'Literal') geh(n.property, n); return; }
    if (n.type === 'BinaryExpression' && ['===', '!==', '==', '!=', 'in', 'instanceof'].includes(n.operator)) { [n.left, n.right].forEach(x => { if (x.type !== 'Literal') geh(x, n); }); return; }
    if (n.type === 'SwitchCase') { n.consequent.forEach(x => geh(x, n)); return; }
    if (n.type === 'Literal' && typeof n.value === 'string') { nimm(n.value, wo); return; }
    if (n.type === 'TemplateLiteral' || n.type === 'BinaryExpression' && n.operator === '+') {
      const t = teile(n); if (t.some(x => typeof x === 'string')) { nimm(zusammen(t), wo); if (t.length > 1) t.forEach(x => { if (typeof x === 'string' && /[A-Za-zÄÖÜäöüß]{3}/.test(x)) stueck(x, wo); }); }
      (function drin(m) { if (m.type === 'BinaryExpression' && m.operator === '+') { drin(m.left); drin(m.right); } else if (m.type === 'TemplateLiteral') m.expressions.forEach(drin); else if (m.type !== 'Literal') { wahl(m); geh(m, n); } })(n); return;
    }
    for (const k of Object.keys(n)) { if (k === 'loc' || k === 'type') continue; const v = n[k]; if (Array.isArray(v)) v.forEach(x => geh(x, n)); else if (v && typeof v.type === 'string') geh(v, n); }
  })(baum, null);
}
// (a piece of a chain that is a whole sentence or a label of its own is worth knowing by itself)
const stueck = (x, wo) => x.split(/(?<=[.!?])\s+|\s·\s|\n/).forEach(s => { s = s.trim().replace(/^[,.:;·–-]+\s*|\s*[,:;·–(-]+$/g, ''); if (s.split(' ').length > 1 && s.length > 7) nimm(s, wo); });

const JS = fs.readdirSync(PAGE).filter(f => /\.js$/.test(f) && !/^(de|en|vibe-en|qr8|vibe-icons|sw|vibe-wer)\.js$/.test(f));
for (const f of JS) {
  const t = fs.readFileSync(path.join(PAGE, f), 'utf8'); if (!/^vibe-/.test(f) && !/[äöüß]/.test(t)) continue; const vor = new Set(aus.keys()); js(t, f);
  if (!/^vibe-/.test(f)) for (const k of [...aus.keys()]) if (!vor.has(k) && !/[äöüÄÖÜß„]|\b(der|die|das|und|nicht|ist|kein|ein|eine|für|mit|auf|noch|wird|Teil|Teile)\b/.test(k)) aus.delete(k);          // (the pages from Own Everything are English already)
}
for (const f of fs.readdirSync(PAGE).filter(f => /\.html$/.test(f))) {
  const t = fs.readFileSync(path.join(PAGE, f), 'utf8').replace(/<(script|style)[\s\S]*?<\/\1>/g, ''); for (const m of t.matchAll(/>([^<>{}]+)<|(?:title|aria-label|placeholder|alt)="([^"{}]+)"/g)) { const x = (m[1] || m[2]).trim(); if (/[äöüÄÖÜß„]|\b(der|die|das|und|nicht|ist|Maschinen)\b/.test(x)) nimm(x, f); }
}
const PY = process.env.PYTHON || ['C:/Users/' + (process.env.USERNAME || '') + '/vibemill/.venv/Scripts/python.exe'].find(f => fs.existsSync(f)) || 'python3', r = spawnSync(PY, ['-X', 'utf8', '-B', path.join(HIER, 'python_texte.py')], { cwd: REPO, encoding: 'utf8', maxBuffer: 1 << 27 });
if (r.status !== 0) { console.error(r.stderr); process.exit(1); }
for (const [t, wo] of JSON.parse(r.stdout)) nimm(t, wo);
const liste = [...aus].map(([t, wo]) => ({ t, wo })).sort((a, b) => (a.t < b.t ? -1 : 1));
if (process.argv[2] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) { fs.writeFileSync(process.argv[2], JSON.stringify(liste, null, 0).replaceAll('},{', '},\n{') + '\n'); console.log(liste.length + ' Texte, ' + liste.reduce((s, x) => s + x.t.length, 0) + ' Zeichen, davon ' + liste.filter(x => x.t.includes('{}')).length + ' mit Lücken'); }
export { liste };

// The English version: opens the pages in English and lists every visible text that is still German.   node englisch.mjs <picture folder> <base url> [project id …]          Looks only, presses nothing that writes (but the language itself, on a trial copy)
import { seite, sleep } from './pruefer.mjs';
const [B, basis, ...pids] = process.argv.slice(2), s = await seite(process.env.GERAET || 's24app', { basis, auch: ['/werkstatt/tat'] });
const tat = d => s.js(`fetch('/werkstatt/tat', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': document.body.dataset.token }, body: JSON.stringify(${JSON.stringify(d)}) }).then(r => r.text()).then(t => t.slice(0, 120))`);
await s.auf('/werkstatt'); await sleep(1500); console.log('Sprache:', await tat({ bereich: 'einstellungen', was: 'sprache', wert: 'en' }));
const alles = new Map(), DE = String.raw`/[äöüßÄÖÜ]|\b(der|die|das|und|oder|nicht|ist|sind|wird|werden|noch|kein|keine|auf|mit|für|von|vom|zum|zur|beim|ein|eine|einen|dein|deine|ich|du|wie|was|wo|bei|aus|nach|schon|jetzt|heute|gestern|gleich|fertig|Teil|Teile|Fräse|Drucker|Platte|Brett|Stück|Tage|Stunden|seit|Uhr|Mappe|Rohling)\b/`;
async function schau(name) {
  const l = await s.js(`(() => { const o = new Set(), sicht = e => { const r = e.getBoundingClientRect(), c = getComputedStyle(e); return r.width > 0 && r.height > 0 && c.visibility !== 'hidden' && c.display !== 'none'; };
    const g = document.createTreeWalker(document.body, 5, { acceptNode: n => n.nodeType === 1 && n.matches('[translate="no"],script,style,code,textarea,[contenteditable]') ? 2 : 1 }); let n;
    while ((n = g.nextNode())) { if (n.nodeType === 3) { const t = n.nodeValue.trim(); if (t.length > 1 && ${DE}.test(t) && sicht(n.parentElement)) o.add(t.slice(0, 160) + '   <' + n.parentElement.tagName.toLowerCase() + '.' + String(n.parentElement.className).split(' ')[0] + '>'); } else for (const a of ['aria-label', 'placeholder', 'title']) { const t = n.getAttribute(a); if (t && ${DE}.test(t)) o.add('@' + a + ' ' + t.slice(0, 120)); } }
    return [...o]; })()`);
  for (const t of l) alles.set(t, [...(alles.get(t) || []), name]); console.log(name, l.length); await s.bild(`${B}/en-${name}.png`, 1);
}
const reiter = await s.js(`[...document.querySelectorAll('a[href*="werkstatt#"],[data-tab],[data-seite]')].map(a => (a.getAttribute('href') || '').split('#')[1] || a.dataset.tab || a.dataset.seite).filter(Boolean)`);
for (const r of [...new Set(['', ...reiter, 'druck', 'fraese', 'bestand', 'einkauf', 'filme', 'archiv', 'rechnen', 'dateien', 'laser', 'einstellungen'])]) { await s.auf('about:blank', 100); await s.auf('/werkstatt' + (r ? '#' + r : ''), 3500); await schau('w-' + (r || 'start')); }
await s.auf('/projects', 3000); await schau('projekte');
for (const p of pids) for (const ws of ['design', 'plan', 'manufacturing', 'assembly', 'analysis']) { await s.auf('about:blank', 100); await s.auf(`/p/${p}/#ws=${ws}`, 5500); await schau('p-' + p.slice(0, 4) + '-' + ws); }
console.log('\n' + alles.size + ' noch deutsch'); for (const [t, w] of alles) console.log((w.length > 2 ? w.length + ' Seiten' : w.join(',')).padEnd(24), t); console.log(s.fehler); process.exit(0);

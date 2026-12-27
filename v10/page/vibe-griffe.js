// vibe-griffe.js — whole parts in the hand: move, turn, size, colour, copy, away. Parts can be seen in a list and picked, modified by voice and with basic tools, in both the workbench and the slicer. In the workbench it sits under the picked parts, in the slicer under the picked piece; whoever uses it says what a step does.
//   VibeGriffe.zeile(o)       the row of tools. o: { was: which of them (all without it), tun(steps, live) -> promise, stand() -> { lo, hi, farbe, spulen } or a promise of it, titel }
//   VibeGriffe.farbe(o)       only the choice of a colour: the user's spools first, then any other
// A step is what werkstatt_handgriff knows: { was: 'schieben', x, y, z } … What is tapped in a sheet is gathered for a moment and becomes one version of the model, not ten
(() => {
  'use strict';
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; }, css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-griffe.css'; document.head.append(css);
  const S = () => window.VibeSchale || (window.VibeArchiv && window.VibeArchiv.schale), bild = n => { const s = window.VibeIcons.bild(n); s.classList.add('vs-sym'); return s; }, komma = (v, n = 1) => String(+(+v).toFixed(n)).replace('.', ','), zahl = t => parseFloat(String(t).replace(/\s/g, '').replace(',', '.'));
  const taste = (c, i, t, fn, name) => { const b = el('button', c); b.type = 'button'; if (i) b.append(bild(i)); if (t) b.append(el('span', '', t)); if (name || !t) { b.title = name || t; b.setAttribute('aria-label', name || t); } b.onclick = fn; return b; };
  const ACHSEN = [['x', 'Rechts / links'], ['y', 'Hinten / vorn'], ['z', 'Hoch / runter']];

  // steps of one sheet gathered: what is tapped within a moment is one change. fertig() when the sheet closes
  function sammel(tun, fasse) {
    let uhr = 0, da = false; const los = () => { clearTimeout(uhr); if (!da) return; da = false; const s = fasse(); if (s) tun([s].flat()); };
    return { neu() { da = true; clearTimeout(uhr); uhr = setTimeout(los, 900); }, fertig: los };
  }
  const seg = (l, an, fn) => { const s = el('div', 'gr-seg'); l.forEach(([k, t]) => { const b = taste('', '', t, () => { [...s.children].forEach(x => x.setAttribute('aria-pressed', String(x === b))); fn(k); }); b.setAttribute('aria-pressed', String(k === an)); s.append(b); }); return s; };

  function schieben(o) {
    const weg = { x: 0, y: 0, z: 0 }, s = sammel(o.tun, () => { const v = { was: 'schieben', ...weg }; Object.keys(weg).forEach(k => { weg[k] = 0; }); felder.forEach(f => f()); return v.x || v.y || v.z ? v : null; }), b = S().blatt('Verschieben', () => s.fertig()); let schritt = 1; const felder = [];
    b.leib.append(seg([[.1, '0,1 mm'], [1, '1 mm'], [10, '10 mm']], 1, k => { schritt = k; }));
    ACHSEN.filter(([k]) => !o.flach || k !== 'z').forEach(([k, t]) => { const z = el('div', 'gr-z'), i = el('input'), setz = v => { weg[k] = +v.toFixed(3); i.value = komma(weg[k], 2); s.neu(); }; i.type = 'text'; i.inputMode = 'decimal'; i.value = '0'; i.setAttribute('aria-label', t + ' in Millimeter'); i.onfocus = () => i.select(); i.onchange = () => { const v = zahl(i.value); if (Number.isFinite(v)) setz(v); }; felder.push(() => { i.value = '0'; }); z.append(el('span', 'gr-t', t), taste('gr-k', 'minus', '', () => setz(weg[k] - schritt), t.split(' / ')[1]), i, taste('gr-k', 'plus', '', () => setz(weg[k] + schritt), t.split(' / ')[0])); b.leib.append(z); });
  }
  function drehen(o) {
    let achse = 'z', grad = 0; const s = sammel(o.tun, () => { const v = grad ? { was: 'drehen', achse, grad } : null; grad = 0; i.value = '0'; return v; }), b = S().blatt('Drehen', () => s.fertig()), i = el('input'), setz = v => { grad = ((v % 360) + 540) % 360 - 180; i.value = komma(grad, 1); s.neu(); };
    b.leib.append(seg([['z', 'Flach'], ['x', 'Kippen'], ['y', 'Rollen']], 'z', k => { s.fertig(); achse = k; })); const z = el('div', 'gr-z mitte'); i.type = 'text'; i.inputMode = 'decimal'; i.value = '0'; i.setAttribute('aria-label', 'Grad'); i.onfocus = () => i.select(); i.onchange = () => { const v = zahl(i.value); if (Number.isFinite(v)) setz(v); };
    z.append(taste('gr-k breit', '', '−90°', () => setz(grad - 90)), taste('gr-k', '', '−15°', () => setz(grad - 15)), i, taste('gr-k', '', '+15°', () => setz(grad + 15)), taste('gr-k breit', '', '+90°', () => setz(grad + 90))); b.leib.append(z);
    if (!o.ohne || !o.ohne.includes('spiegeln')) { b.leib.append(el('h3', 'gr-h', 'Spiegeln')); const r = el('div', 'gr-seg'); [['x', 'Links / rechts'], ['y', 'Vorn / hinten'], ['z', 'Oben / unten']].forEach(([k, t]) => r.append(taste('', '', t, () => { s.fertig(); o.tun([{ was: 'spiegeln', achse: k }]); }))); b.leib.append(r); }
  }
  async function groesse(o) {
    const d = await o.stand(); if (!d || !d.lo) return; const ist = d.hi.map((v, i) => v - d.lo[i]), soll = [...ist]; let fest = true, letzte = null; const s = sammel(o.tun, () => { const f = soll.map((v, i) => v / ist[i]); if (f.every(q => Math.abs(q - 1) < 1e-4)) return null; const gleich = f.every(q => Math.abs(q - f[0]) < 1e-4), v = gleich ? { was: 'groesse', faktor: f[0] } : { was: 'groesse', x: soll[0], y: soll[1], z: soll[2], einzeln: true }; soll.forEach((q, i) => { ist[i] = q; }); mal(); return v; }), b = S().blatt('Größe', () => s.fertig());
    const p = el('input'), m = ['Breite', 'Tiefe', 'Höhe'].map(() => el('input')), mal = () => { m.forEach((i, k) => { if (i !== letzte) i.value = komma(soll[k], 2); }); p.value = komma(100 * soll[0] / ist[0], 1); letzte = null; }, alle = f => { soll.forEach((_, i) => { soll[i] = Math.max(.05, ist[i] * f); }); mal(); s.neu(); };
    const z = el('div', 'gr-z mitte'), l = el('div', 'gr-masse'); [p, ...m].forEach(i => { i.type = 'text'; i.inputMode = 'decimal'; i.onfocus = () => i.select(); }); p.setAttribute('aria-label', 'Prozent'); p.onchange = () => { const v = zahl(p.value); if (v > 0) alle(v / 100); }; const je = f => alle(soll[0] / ist[0] * f);
    z.append(taste('gr-k breit', '', '−10 %', () => je(.9)), taste('gr-k', '', '−1 %', () => je(.99)), p, taste('gr-k', '', '+1 %', () => je(1.01)), taste('gr-k breit', '', '+10 %', () => je(1.1)));
    m.forEach((i, k) => { const f = el('label'); f.append(el('span', '', ['Breite', 'Tiefe', 'Höhe'][k]), i, el('i', '', 'mm')); i.onchange = () => { const v = zahl(i.value); if (!(v > 0)) { mal(); return; } if (fest) alle(v / ist[k]); else { soll[k] = v; mal(); s.neu(); } }; l.append(f); });
    b.leib.append(seg([['1', 'Alles zusammen'], ['', 'Einzeln']], '1', k => { fest = !!k; }), z, l); mal();
  }
  async function farbe(o) {
    const d = await o.stand(), b = S().blatt('Farbe'), g = el('div', 'gr-farben'); (d.spulen || []).forEach(q => { const k = el('button'), p = el('i'); k.type = 'button'; p.style.background = q.farbe; k.append(p, el('span', '', q.name)); k.setAttribute('aria-pressed', String((d.farbe || '').toLowerCase() === q.farbe.toLowerCase())); k.onclick = () => { b.zu(); o.tun([{ was: 'farbe', farbe: q.farbe, stoff: q.stoff, spule: q }]); }; g.append(k); });
    if (g.firstChild) b.leib.append(g); if (o.nurSpulen || !window.VibeSpektrum) return; let c = d.farbe || ''; const n = taste('sl-los gr-nimm', 'check', 'Nehmen', () => { if (c) { b.zu(); o.tun([{ was: 'farbe', farbe: c }]); } }); b.leib.append(el('h3', 'gr-h', 'Andere Farbe'), window.VibeSpektrum(c, v => { c = v; }).el, n);
  }

  const ALLE = { schieben: ['move', 'Schieben', schieben], drehen: ['rotate-cw', 'Drehen', drehen], groesse: ['scaling', 'Größe', groesse], farbe: ['palette', 'Farbe', farbe], kopieren: ['copy', 'Kopie', o => o.tun([{ was: 'kopieren' }])], weg: ['trash-2', 'Weg', o => o.tun([{ was: 'weg' }])] };
  function zeile(o) { const r = el('div', 'gr-reihe'); Object.entries(ALLE).filter(([k]) => !o.was || o.was.includes(k)).forEach(([k, [i, t, fn]]) => r.append(taste('gr-b', i, t, async e => { const b = e.currentTarget; b.disabled = true; try { await fn(o); } catch (x) { (window.VibeTools || {}).toast?.(x.message, 5000); } b.disabled = false; }))); return r; }
  window.VibeGriffe = { zeile, farbe, groesse, schieben, drehen };
})();

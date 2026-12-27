// vibe-lagebild.js: how the board lies for one job, seen from above (werkstatt_lagebild.py). Everything shown is really there: the sacrificial board with its holes, the wood and what is missing in it, the pins by name, the tool setter. Blue: what this job cuts; the cross: where the probe comes down.
// VibeLagebild.karte(d) -> the drawing; a tap shows it big
(() => {
  'use strict';
  const NS = 'http://www.w3.org/2000/svg', svg = (t, a, x) => { const n = document.createElementNS(NS, t); for (const [k, v] of Object.entries(a)) if (v != null) n.setAttribute(k, v); if (x != null) n.textContent = x; return n; };
  const weg = l => l.map(P => 'M' + P.map(p => p[0] + ' ' + p[1]).join('L') + 'Z').join(''), mm = v => String(Math.round(v * 10) / 10).replace('.', ',');
  function bild(d) {
    const [x, y, l, b] = d.brett, u = d.unter, X = [x, x + l, ...(u ? [u.ecke[0], u.ecke[0] + u.l] : []), d.taster[0] + 12], Y = [y, y + b, ...(u ? [u.ecke[1], u.ecke[1] + u.b] : []), d.taster[1] + 12], x0 = Math.min(...X) - 8, x1 = Math.max(...X) + 8, y0 = Math.min(...Y) - 8, y1 = Math.max(...Y) + 8;
    const s = svg('svg', { class: 'lb-svg', viewBox: [x0, -y1, x1 - x0, y1 - y0].map(v => v.toFixed(1)).join(' '), role: 'img', 'aria-label': 'So liegt das Brett, von oben gesehen' }), g = svg('g', { transform: 'scale(1,-1)' }); s.append(g);
    if (u && u.l) { const P = u.umriss.length > 2 ? u.umriss : [[0, 0], [u.l, 0], [u.l, u.b], [0, u.b]]; g.append(svg('polygon', { points: P.map(p => (u.ecke[0] + p[0]) + ',' + (u.ecke[1] + p[1])).join(' '), class: 'lb-unter', style: u.farbe ? 'fill:' + u.farbe : null })); u.loecher.forEach(q => g.append(svg('circle', { cx: q[0], cy: q[1], r: Math.max(q[2] / 2, 1.8), class: 'lb-stiftloch' }))); }
    const t = d.taster; g.append(svg('circle', { cx: t[0], cy: t[1], r: t[2] + 3.5, class: 'lb-taster' }), svg('circle', { cx: t[0], cy: t[1], r: t[2], class: 'lb-ring' }));
    const w = svg('g', { transform: 'translate(' + x + ',' + y + ')' }); if (!d.platte) { w.append(svg('path', { d: weg([[[0, 0], [l, 0], [l, b], [0, b]], ...d.loecher]), class: 'lb-brett', 'fill-rule': 'evenodd' })); if (d.vor.length) w.append(svg('path', { d: weg(d.vor), class: 'lb-vor' })); }
    if (d.weg.length) w.append(svg('path', { d: weg(d.weg), class: 'lb-weg' })); g.append(w);
    if (d.winkel) g.append(svg('path', { d: 'M' + (x - 3) + ' ' + (y + 70) + 'V' + (y - 3) + 'H' + (x + 70), class: 'lb-winkel' }));
    if (d.antasten) { const [a, c] = d.antasten; ['lb-tast hof', 'lb-tast'].forEach(q => g.append(svg('path', { d: 'M' + (a - 8) + ' ' + c + 'h16M' + a + ' ' + (c - 8) + 'v16', class: q }), svg('circle', { cx: a, cy: c, r: 4.5, class: q }))); }
    d.stifte.forEach(q => { g.append(svg('circle', { cx: q.x, cy: q.y, r: 4.4, class: 'lb-stift' })); const r = q.wo === 'rechts', k = q.wo === 'links'; s.append(svg('text', { x: q.x + (r ? 8 : k ? -8 : 0), y: -q.y + (r || k ? 4 : q.wo === 'vorn' ? 16 : -8), 'text-anchor': r ? 'start' : k ? 'end' : 'middle', class: 'lb-name' }, q.name)); });
    return s;
  }
  function karte(d) {
    const W = window.VibeWerkstatt, k = W.el('div', 'lb'), b = W.taste('lb-knopf', '', '', () => gross(d), 'Aufbau groß ansehen'); b.append(bild(d)); k.append(b);
    const f = W.el('div', 'lb-fuss'), z = (c, t) => { const e = W.el('span'), i = W.el('i', c); e.append(i, W.el('span', '', t)); f.append(e); };
    if (!d.platte) f.append(W.el('b', '', d.brett.slice(2).map(mm).join(' × ') + ' mm')); if (d.weg.length) z('lb-f1', d.laser ? 'Wird gelasert' : 'Wird gefräst'); if (d.vor.length && !d.platte) z('lb-f2', 'Schon gefräst'); if (d.antasten) z('lb-f3', 'Antasten'); k.append(f); return k;
  }
  function gross(d) {
    const W = window.VibeWerkstatt, l = W.el('section', 'wk-rahmen mu op-gross'), k = W.el('header', 'wk-kopf'), r = W.el('div', 'op-roll'), b = W.el('div', 'op-blatt'), zu = W.schicht(() => l.remove()); k.append(W.taste('wk-zu', 'chevron-left', '', () => zu(), 'Zurück'), W.el('b', '', 'So liegt das Brett')); b.append(bild(d)); r.append(b); l.append(k, r); document.body.append(l);
    b.onclick = e => { const q = b.getBoundingClientRect(), u = (e.clientX - q.left) / q.width, v = (e.clientY - q.top) / q.height, w = r.getBoundingClientRect(); b.classList.toggle('nah'); r.scrollLeft = u * b.offsetWidth - (e.clientX - w.left); r.scrollTop = v * b.offsetHeight - (e.clientY - w.top); };
  }
  window.VibeLagebild = { karte, bild };
})();

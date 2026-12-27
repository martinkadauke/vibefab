// vibe-spannen.js — a milled part as a whole job, from the empty bed on (making the vise, mounting it correctly on a spoilboard piece, putting the workpiece in, changing the spoilboard piece). Server: werkstatt_spannen.py; nothing is reckoned here.
//   VibeSpannen.karte(o)       the lines above the milling steps of a plan: make the device, the board under it, the holes it needs there, put it on, put the part in. o: {teil, holen, wahl, loecher, drucken}
//   VibeSpannen.bild(p, b)     from above: the board with its holes, the device, its screws and the part. p: {form, farbe}, b: {huelle, stueck, schrauben} from the board's front left corner
//   VibeSpannen.zeile(s)       the same as one line for the order's page at the mill, a tap opens the picture and what to do
(() => {
  'use strict';
  const NS = 'http://www.w3.org/2000/svg', svg = (t, a, x) => { const n = document.createElementNS(NS, t); for (const k in a) n.setAttribute(k, a[k]); if (x != null) n.textContent = x; return n; };
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-spannen.css'; document.head.append(css);
  // (it stands on two pages with different parts to build with: the project's and the workshop's)
  const S = () => window.VibeSchale, W = () => window.VibeWerkstatt, el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; };
  const sym = n => { const p = el('span', 'sph-i'); p.append(S() ? S().sym(n) : W().bild(n)); return p; }, blatt = t => { const b = S() ? S().blatt(t) : W().blatt(t); return { inn: b.leib || b.inn, zu: b.zu }; };
  const Z = { gut: 'circle-check', geht: 'circle-alert', schlecht: 'x', '': 'minus' }, STUFE = { offen: ['Slicen', ''], bereit: ['Geslict', ''], geladen: ['Auf dem Drucker', ''], laeuft: ['Druckt', ''], gemacht: ['Gedruckt', 'gut'] };

  function bild(p, b, mini) {
    const f = p.form || {}, rund = ['rund', 'rohr', 'stab'].includes(f.form), L = rund ? f.d : f.l, H = rund ? f.d : f.b, g = Math.max(L, H) || 100, r = g * .03, s = svg('svg', { class: 'sph-bild' + (mini ? ' mini' : ''), viewBox: [-r, -r, L + 2 * r, H + 2 * r + (mini ? 0 : g * .06)].map(v => +v.toFixed(1)).join(' '), role: 'img' }), Y = y => H - y, q = rund ? L / 2 : 0, st = g * .005, zug = l => l.map(([x, y]) => x + ',' + Y(y)).join(' ');
    const a = { fill: p.farbe || '#d9b98c', stroke: '#0006', 'stroke-width': st };
    s.append(rund ? svg('circle', Object.assign({ cx: L / 2, cy: H / 2, r: L / 2 }, a)) : (f.umriss || []).length > 2 ? svg('polygon', Object.assign({ points: zug(f.umriss) }, a)) : svg('rect', Object.assign({ x: 0, y: 0, width: L, height: H, rx: g * .008 }, a)));
    (f.merkmale || []).filter(m => m.art === 'loch' && m.seite !== 'unten').forEach(m => s.append(svg('circle', { cx: q + m.x, cy: Y(q + m.y), r: Math.max(m.d / 2, g * .006), class: 'sph-loch' })));
    if (b.huelle.length > 2) s.append(svg('polygon', { points: zug(b.huelle), class: 'sph-halter', 'stroke-width': st * 1.6 }));
    const [x, y, l, h] = b.stueck; if ((b.umriss || []).length > 2) s.append(svg('polygon', { points: zug(b.umriss), class: 'sph-stueck', 'stroke-width': st * 1.6 })); else if (l && h) s.append(svg('rect', { x, y: Y(y + h), width: l, height: h, rx: Math.min(l, h) * .12, class: 'sph-stueck', 'stroke-width': st * 1.6 }));
    (b.schrauben || []).forEach(([u, v]) => { const n = (b.fehlen || []).some(([a1, b1]) => Math.hypot(a1 - u, b1 - v) < .5); s.append(svg('circle', { cx: u, cy: Y(v), r: g * .02, class: 'sph-schraube' + (n ? ' fehlt' : ''), 'stroke-width': st * 1.8 }), svg('path', { d: `M${u - g * .01} ${Y(v)}h${g * .02}M${u} ${Y(v) - g * .01}v${g * .02}`, class: 'sph-schraube' + (n ? ' fehlt' : ''), 'stroke-width': st * 1.8 })); });
    if (!mini) s.append(svg('text', { x: L / 2, y: H + r + g * .04, 'text-anchor': 'middle', 'font-size': g * .042, class: 'sph-vorn' }, 'vorn')); return s;
  }
  const mitFehlen = e => Object.assign({}, e.bild, { fehlen: e.loecher.filter(l => !l.da).map(l => [l.x, l.y]) }), nenn = e => (e.nr ? e.nr + '  ' : '') + e.name;
  const grund = ([z, t]) => { const p = el('span', 'sph-g ' + (z || 'leer')); p.append(sym(Z[z] || Z['']), el('span', '', t)); return p; };

  function zeile(icon, name, klein, rechts, fn) {
    const z = el(fn ? 'button' : 'div', 'sph-z'), m = el('span', 'sph-t'); if (fn) { z.type = 'button'; z.onclick = fn; } m.append(el('b', '', name)); if (klein) m.append(el('small', '', klein)); z.append(typeof icon === 'string' ? sym(icon) : icon, m); if (rechts) { const r = el('span', 'sph-r ' + (rechts[1] || '')); if (rechts[0]) r.append(el('span', '', rechts[0])); if (rechts[1] && Z[rechts[1]]) r.append(sym(Z[rechts[1]])); z.append(r); } if (fn) z.append(sym('chevron-right')); return z;
  }

  // the picture, big, and the hand movements for it
  function aufsetzen(titel, platte, b, punkte) {
    const t = blatt(titel); t.inn.append(bild(platte, b)); if (b.schrauben && b.schrauben.length) { const l = el('p', 'sph-orte'); l.append(sym('ruler'), el('span', '', 'Von vorn links: ' + b.schrauben.map(q => q.map(v => String(Math.round(v)).replace('.', ',')).join(' / ')).join('  ·  ') + ' mm')); t.inn.append(l); }
    const u = el('ol', 'sph-tun'); punkte.filter(Boolean).forEach(x => u.append(el('li', '', x))); if (u.firstChild) t.inn.append(u);
  }

  function boards(o, d) {
    const t = blatt('Opferstück'), g = el('div', 'sph-liste');
    d.platten.forEach(e => {
      const z = el('button', 'sph-wahl'), m = el('span', 'sph-t'); z.type = 'button'; m.append(el('b', '', nenn(e)), ...e.gruende.map(grund)); z.append(bild(e, mitFehlen(e), true), m); z.setAttribute('aria-pressed', String(e.gewaehlt)); z.disabled = e.z === 'schlecht' && !e.gewaehlt;
      z.onclick = async () => { t.zu(); if (!e.gewaehlt) await o.wahl(e.platte); }; g.append(z);
    }); t.inn.append(g);
  }

  function male(k, o, d) {
    k.replaceChildren(); if (!d || !d.platte) { k.hidden = true; return; } k.hidden = false; const e = d.platte, teile = d.teile.filter(t => t.weg === 'druck');
    if (teile.length) {
      const offen = teile.filter(t => t.stufe !== 'gemacht'), s = offen.length ? offen.map(t => t.stufe).sort((a, b) => ['offen', 'bereit', 'geladen', 'laeuft'].indexOf(a) - ['offen', 'bereit', 'geladen', 'laeuft'].indexOf(b))[0] : 'gemacht', w = STUFE[s] || STUFE.offen;
      k.append(zeile('printer', 'Spannhilfe', teile.map(t => t.name).join(', '), [s === 'laeuft' && offen[0].prozent ? offen[0].prozent + ' %' : w[0], w[1]], () => o.drucken((offen.length ? offen : teile).map(t => t.id))));
    }
    const g = e.gruende.filter(q => q[0] === 'schlecht').concat(e.gruende.filter(q => q[0] === 'geht' && !/fehl/.test(q[1])), e.gruende.filter(q => q[0] === 'gut' && q[1] !== 'Groß genug')).map(q => q[1]).slice(0, 2);
    k.append(zeile('opferstueck', nenn(e), g.join(' · '), ['', e.z === 'geht' && !e.gruende.some(q => q[0] === 'geht' && !/fehl/.test(q[1])) ? '' : e.z], () => boards(o, d)));
    if (e.fehlt) k.append(zeile('circle-dot', e.fehlt === 1 ? 'Ein Loch bohren' : e.fehlt + ' Löcher bohren', 'in ' + (e.nr || e.name), d.vorhaben ? [d.vorhaben.mappe ? 'Als Auftrag da' : 'Geplant', ''] : null, () => o.loecher()));
    if (d.halter) k.append(zeile('eye', 'Aufsetzen und einlegen', [d.halter, e.schraube && e.schraube.text].filter(Boolean).join(' · '), null, () => aufsetzen('Aufsetzen und einlegen', e, mitFehlen(e), schritte(e.nr || 'das schwarze Bett', e.schraube && e.schraube.text, d.notizen))));
  }
  // (the design says a lot of a part; here only what the hands do while it goes into the device)
  const schritte = (wo, schraube, n) => ['Setz die Spannhilfe auf ' + wo + '.', schraube ? 'Schraub sie fest: ' + schraube + '.' : '', ...((n || {}).teil || []).filter(t => /einleg|einspann|\bspann|festzieh|anzieh|kleb|abgezogen|abzieh/i.test(t) && !/^geschätzt/i.test(t)), 'Leg das Werkstück ein und spann es fest.'];

  function karte(o) {
    const k = el('section', 'sph'); k.hidden = true; let laeuft = false, noch = false;
    k.neu = async () => { if (laeuft) { noch = true; return; } laeuft = true; try { const d = await o.holen(); if (d) { male(k, o, d); if (o.da) o.da(d); } } catch (e) { if (!k.firstChild) k.hidden = true; } laeuft = false; if (noch) { noch = false; k.neu(); } }; k.neu(); return k;
  }

  const zeileAuftrag = s => zeile(bild(s.platte, s.bild, true), s.halter, [s.platte.nr || s.platte.name, s.schraube].filter(Boolean).join(' · '), null, () => aufsetzen(s.halter, s.platte, s.bild, schritte(s.platte.nr || 'das schwarze Bett', s.schraube, s.notizen)));
  window.VibeSpannen = { karte, bild, zeile: zeileAuftrag };
})();

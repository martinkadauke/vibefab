// vibe-verlegen.js — an order goes to another place in its board, for example when a base was cut partly beside the wood. The board as it lies for the first job, what is missing in it, and the piece to be pushed around with a finger.   Server: werkstatt_verlegen.py
//   VibeVerlegen.auf(order)          a page over the workshop (vibe-fraesjob.js)
(() => {
  'use strict';
  const F = window.VibeFraesjob.BAU, NS = 'http://www.w3.org/2000/svg'; let W = null;
  const el = (...a) => W.el(...a), bild = (...a) => W.bild(...a), svg = (t, a) => { const n = document.createElementNS(NS, t); for (const [k, v] of Object.entries(a)) n.setAttribute(k, v); return n; };
  const weg = l => l.map(P => 'M' + P.map(p => p[0] + ' ' + p[1]).join('L') + 'Z').join('');

  // ---- where it can go: one bit for every whole millimetre
  function karten(v) {
    const k = v.karten, h = 2 * k.m + 1, lies = t => { const b = atob(t), u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return u; }, a = lies(k.holz), c = lies(k.kommt), l = lies(k.stift), bit = (u, i) => (u[i >> 3] >> (7 - (i & 7))) & 1;
    const da = (x, y) => Math.abs(x) <= k.n && Math.abs(y) <= k.m, i = (x, y) => (x + k.n) * h + y + k.m; return { holz: (x, y) => da(x, y) && !!bit(a, i(x, y)), kommt: (x, y) => da(x, y) && !!bit(c, i(x, y)), stift: (x, y) => da(x, y) && !!bit(l, i(x, y)), geht(x, y) { return this.holz(x, y) && this.kommt(x, y) && this.stift(x, y); } };
  }
  function naechste(k, x, y, weit) {          // the nearest place that is right, or null
    if (k.geht(x, y)) return [x, y]; let b = null, w = weit * weit + 1; for (let u = -weit; u <= weit; u++) for (let v = -weit; v <= weit; v++) { const q = u * u + v * v; if (q < w && k.geht(x + u, y + v)) { w = q; b = [x + u, y + v]; } } return b;
  }
  const wort = (s, v) => { const h = v.seite === 'B' ? -s.y : s.y, t = [s.x ? Math.abs(s.x) + ' mm ' + (s.x > 0 ? 'rechts' : 'links') : '', h ? Math.abs(h) + ' mm ' + (h > 0 ? 'hinten' : 'vorn') : ''].filter(Boolean); return t.length ? t.join(' · ') : 'Wie geplant'; };

  function flaeche(s, v) {
    const auf = v.seite === 'B' ? 1 : -1, L = v.l, B = v.b, R = Math.max(L, B) * .035, h = el('div', 'vlg-bild'), g = svg('svg', { class: 'vlg-svg', viewBox: [-R, -R, L + 2 * R, B + 2 * R].map(q => q.toFixed(1)).join(' '), role: 'img', 'aria-label': 'Das Brett von oben' }), t = svg('g', { transform: auf < 0 ? 'translate(0,' + B + ') scale(1,-1)' : '' });
    t.append(svg('rect', { x: 0, y: 0, width: L, height: B, rx: 1.5, class: 'vlg-brett' })); if (v.loecher.length) t.append(svg('path', { d: weg(v.loecher), class: 'vlg-loch' })); if (v.schon.length) t.append(svg('path', { d: weg(v.schon), class: 'vlg-schon' }));
    t.append(svg('path', { d: weg(v.umriss), class: 'vlg-alt' })); const teil = svg('g', { class: 'vlg-teil' }); teil.append(svg('path', { d: weg(v.umriss) })); t.append(teil); g.append(t); h.append(g); s.teil = teil;
    let p = null; const mm = e => { const q = g.getBoundingClientRect(), f = (L + 2 * R) / q.width; return [e.clientX * f, e.clientY * f]; };
    h.onpointerdown = e => { if (s.los || p || !s.karten) return; p = { id: e.pointerId, von: mm(e), x: s.x, y: s.y }; h.setPointerCapture(e.pointerId); h.classList.add('zieht'); };
    h.onpointermove = e => { if (!p || e.pointerId !== p.id) return; const q = mm(e), fest = v.fest; setz(s, v, fest.includes('x') ? p.x : p.x + Math.round(q[0] - p.von[0]), fest.includes('y') ? p.y : p.y + auf * Math.round(q[1] - p.von[1])); };
    h.onpointerup = h.onpointercancel = e => { if (!p || e.pointerId !== p.id) return; p = null; h.classList.remove('zieht'); const n = naechste(s.karten, s.x, s.y, 14); if (n) setz(s, v, n[0], n[1]); genau(s); }; return h;
  }
  function setz(s, v, x, y) { const g = (q, m) => Math.max(-m, Math.min(m, q)); s.x = g(x, v.karten.n); s.y = g(y, v.karten.m); s.sagt = null; stell(s, v); }
  function stell(s, v) {          // only what moves: the picture under the finger is never rebuilt
    const steht = v.begonnen && !s.x && !s.y, gut = steht || s.karten.geht(s.x, s.y); s.teil.setAttribute('transform', 'translate(' + s.x + ',' + s.y + ')'); s.teil.classList.toggle('nein', !gut || !!s.sagt); if (!s.wo) return;
    const [i, c, t] = steht ? ['lock', '', 'Hier ist schon gefräst'] : !gut ? ['x', 'op-nein', !s.karten.holz(s.x, s.y) ? 'Hier fehlt Holz' : !s.karten.stift(s.x, s.y) ? 'Die neuen Stiftlöcher träfen die alten' : 'Da kommt die Fräse nicht hin'] : s.sagt ? ['x', 'op-nein', s.sagt] : s.sagt === '' ? ['circle-check', 'op-gut', v.begonnen ? 'Passt, beginnt wieder bei 01' : 'Passt'] : [null, '', 'Wird geprüft']; s.wo.replaceChildren(i ? bild(i, c) : F.dreht(), el('b', '', t), el('small', '', wort(s, v)));
    if (s.knopf) s.knopf.disabled = !gut || s.sagt !== '' || !s.x && !s.y;
  }
  async function genau(s) {          // the real tools against what really stands there: the server checks closely when the finger is lifted
    clearTimeout(s.guhr); const x = s.x, y = s.y; if (!s.karten.geht(x, y)) return; s.guhr = setTimeout(async () => { const d = await W.hol('verlegen', F.weg({ mappe: s.mid, x, y })); if (s.x !== x || s.y !== y || !s.l.isConnected) return; if (d.fehler) { W.toast(d.fehler, 4000); return; } s.sagt = d.verlegen.sagt || ''; stell(s, s.v); }, 250);
  }

  function mal(s, d) {
    const v = d.verlegen; s.name.textContent = 'Stelle im Brett'; W = window.VibeWerkstatt; const j = v.lauf;
    if (v.grund || v.fehler) { F.zeig(s.leib, F.teil(s, 'grund', v.grund || v.fehler, t => W.leer('lock', t))); F.fuss(s, null); return 0; }
    if (j && j.z === 'laeuft') {
      F.zeig(s.leib, F.teil(s, 'lauf', j.schritt, t => { const k = el('div', 'wk-leer'); k.append(F.dreht(), el('b', '', t)); return k; })); F.fuss(s, null); s.los = true; return 1500;
    }
    if (s.los && j && j.z === 'fertig') { s.los = false; W.toast('Fassung ' + j.fassung + ' liegt auf der Fräse', 4000); s.zu(); return 0; }
    if (s.los && j && j.z === 'fehler') { s.los = false; s.klage = j.fehler; }
    if (!v.vorschlag && v.begonnen) {          // (it is being made here, and there is no other place in this board)
      F.zeig(s.leib, F.teil(s, 'steht', [v.umriss, v.schon, v.loecher, v.seite], () => { const k = el('div', 'vlg'); s.karten = karten(v); s.x = s.y = 0; s.wo = null; k.append(flaeche(s, v)); return k; }), F.teil(s, 'fest', 1, () => F.hinweis('lock', 'Hier ist schon gefräst, die Stelle steht fest.'))); s.karten = null; s.x = null;
      F.fuss(s, null); return v.laeuft ? 8000 : 0;
    }
    if (!v.vorschlag && !v.jetzt) {          // (what is left of the board is too small for it)
      F.zeig(s.leib, F.teil(s, 'voll', [v.umriss, v.schon, v.loecher, v.seite], () => { const k = el('div', 'vlg'); s.karten = karten(v); s.x = s.y = 0; s.wo = null; k.append(flaeche(s, v)); s.teil.classList.add('nein'); return k; }), F.teil(s, 'satz', 1, () => F.hinweis('x', 'In diesem Brett ist kein Platz mehr dafür.', true))); s.karten = null; s.x = null;
      F.fuss(s, null, v.laeuft ? null : ['neu'], () => [F.gross('rotate-ccw', 'Neues Brett', async () => { if (await W.tu('fraesjob', 'nochmal', { mappe: s.mid, an: true })) { W.toast('Alles offen, für ein neues Brett', 2500); s.zu(); } })]); return v.laeuft ? 8000 : 0;
    }
    if (!s.karten || s.v.umriss.length !== v.umriss.length) { s.karten = karten(v); const p = v.vorschlag; if (s.x == null) { const hin = p && !v.jetzt && !v.begonnen; [s.x, s.y] = hin ? p : [0, 0]; s.sagt = hin ? '' : null; } } s.v = v;
    const pfeil = (i, dx, dy, name) => W.taste('vlg-pf', i, '', () => { const a = v.seite === 'B' ? -1 : 1; setz(s, v, v.fest.includes('x') ? s.x : s.x + dx, v.fest.includes('y') ? s.y : s.y + a * dy); genau(s); }, name);
    F.zeig(s.leib, s.klage ? F.teil(s, 'klage', s.klage, t => F.hinweis('triangle-alert', t, true)) : null, v.laeuft ? F.teil(s, 'laeuft', 1, () => F.hinweis('fraese', 'An diesem Auftrag wird gerade gefräst.', true)) : null,
      F.teil(s, 'bild', [v.umriss, v.schon, v.loecher, v.seite], () => { const k = el('div', 'vlg'); k.append(flaeche(s, v)); return k; }),
      F.teil(s, 'wo', 1, () => { const p = el('p', 'vlg-wo'); p.setAttribute('role', 'status'); s.wo = p; return p; }),
      F.teil(s, 'tasten', [v.vorschlag, v.jetzt, v.fest], () => { const r = el('div', 'vlg-tasten'), k = el('div', 'vlg-kreuz'); k.append(pfeil('arrow-left', -1, 0, 'Nach links'), pfeil('arrow-up', 0, 1, 'Nach hinten'), pfeil('arrow-down', 0, -1, 'Nach vorn'), pfeil('arrow-right', 1, 0, 'Nach rechts')); r.append(k); const t = el('div', 'wk-reihe');
        if (v.vorschlag) t.append(F.leise('wand-sparkles', 'Vorschlag', () => { setz(s, v, ...v.vorschlag); genau(s); })); t.append(F.leise('undo-2', v.begonnen || v.verlegt ? 'Wie jetzt' : 'Wie geplant', () => { setz(s, v, 0, 0); genau(s); })); r.append(t); return r; }));
    F.fuss(s, null, v.laeuft ? null : ['los'], () => { s.knopf = F.gross('check', 'Hier fräsen', async () => { s.knopf.disabled = true; s.klage = ''; const r = await W.tu('verlegen', 'verlegen', { mappe: s.mid, x: s.x, y: s.y }); if (r) s.los = true; await F.lade(s); }); return [s.knopf]; });
    stell(s, v); if (s.sagt === null && !(v.begonnen && !s.x && !s.y)) genau(s); return v.laeuft ? 8000 : 0;
  }
  F.ART.verlegen = { stand: 'verlegen', name: 'Stelle im Brett', frag: s => F.weg({ mappe: s.mid }), mal: (s, d) => { W = window.VibeWerkstatt; return mal(s, d); } };
  window.VibeVerlegen = { auf: mid => F.auf('verlegen', { mid, x: null, y: null, karten: null, sagt: null, los: false, klage: '', wo: null, knopf: null }) };
})();

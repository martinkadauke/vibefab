// vibe-tisch.js — what the user's own hands do: pouring, gluing, soldering, putting together. The same pieces for a step between two jobs of the mill (vibe-fraesjob.js, malTisch) and for any other step of a project:
//   VibeTisch.auf(ident)        the step's page ("f|order|file" opens the job at the mill, "p|project|key" is drawn here; werkstatt_hand.py)
//   VibeTisch.uhr(u, klein)     how long it still hardens, a ring that runs by itself. u: { von, bis, wort } in seconds
//   VibeTisch.becher(mix)       what goes into the cup: weighed, in its order, with what the scale shows after each
//   VibeTisch.film(t, neu)      filming it with this device or with the camera that stands there already
//   VibeTisch.ART, .icon(art)   the sign of every kind of step
(() => {
  'use strict';
  const W = () => window.VibeWerkstatt, el = (...a) => W().el(...a), bild = (...a) => window.VibeIcons.bild(...a), enc = encodeURIComponent, NS = 'http://www.w3.org/2000/svg';
  const ART = { giessen: 'flask-conical', versiegeln: 'shield', kleben: 'kleber', loeten: 'flame', verdrahten: 'cable', einpressen: 'arrow-down-to-line', montieren: 'puzzle', schleifen: 'hand', oelen: 'droplets', lackieren: 'palette', aufspielen: 'upload', messen: 'crosshair', pruefen: 'clipboard-list', platine: 'circuit-board', druck: '3d-druck', fraesen: 'fraese', laser: 'laser', sonst: 'hand' };
  const WORT = { 'härtet': ['Härtet', 'Ist hart', 'Ist schon hart'], 'zieht an': ['Zieht an', 'Klebt nur noch', 'Klebt schon'], trocknet: ['Trocknet', 'Ist trocken', 'Ist schon trocken'], 'kühlt ab': ['Kühlt ab', 'Ist kalt', 'Ist schon kalt'], steht: ['Steht', 'Ist so weit', 'Ist schon so weit'] };
  const TUT = { 'härtet': 'härten', 'zieht an': 'anziehen', trocknet: 'trocknen', 'kühlt ab': 'abkühlen', steht: 'stehen' };
  const wort = w => WORT[w] || WORT['härtet'], tut = w => TUT[w] || 'härten', svg = (t, a) => { const n = document.createElementNS(NS, t); Object.entries(a || {}).forEach(([k, v]) => n.setAttribute(k, v)); return n; };
  const dauer = min => { min = Math.max(0, Math.round(min)); const h = Math.floor(min / 60), m = min % 60; return h >= 72 ? Math.floor(h / 24) + ' Tage ' + (h % 24 ? h % 24 + ' h' : '') : h ? h + ' h' + (m && h < 10 ? ' ' + m + ' min' : '') : m + ' min'; };
  const wann = t => { const d = new Date(t * 1000), n = new Date(), u = d.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }), tag = Math.round((new Date(d.toDateString()) - new Date(n.toDateString())) / 864e5); return (tag === 0 ? 'heute ' : tag === 1 ? 'morgen ' : d.toLocaleDateString('de-DE', { weekday: 'short', day: 'numeric', month: 'numeric' }).replace(',', '') + ' ') + u; };

  const stunden = h => { const x = +String(h).replace(',', '.'); return x < 1 ? Math.round(60 * x) + ' min' : h + ' h'; };

  // ---------------- the clock
  function uhr(u, klein) {
    const k = el('div', 'ts-uhr' + (klein ? ' klein' : '')), s = svg('svg', { viewBox: '0 0 120 120', 'aria-hidden': 'true' }), r = 52, um = 2 * Math.PI * r, grund = svg('circle', { cx: 60, cy: 60, r, class: 'g' }), lauf = svg('circle', { cx: 60, cy: 60, r, class: 'l', 'stroke-dasharray': um, transform: 'rotate(-90 60 60)' }), mitte = el('div', 'ts-mitte'), gross = el('b'), unter = el('small'), t = el('span', 'ts-uwort'), titel = el('b'), bis = el('small');
    s.append(grund, lauf); mitte.append(gross, unter); const ring = el('div', 'ts-ring'); ring.append(s, mitte); t.append(titel, bis); k.append(ring, t);
    const mal = () => {
      const jetzt = Date.now() / 1000, rest = (u.bis - jetzt) / 60, an = Math.max(0, Math.min(1, (jetzt - u.von) / Math.max(1, u.bis - u.von))), aus = rest <= 0; k.classList.toggle('aus', aus); lauf.setAttribute('stroke-dashoffset', um * (1 - an));
      if (aus) { gross.replaceChildren(bild('check')); unter.textContent = ''; } else { const h = Math.floor(rest / 60), m = Math.floor(rest % 60); gross.textContent = h ? h + ':' + String(m).padStart(2, '0') : Math.ceil(rest); unter.textContent = h ? 'h' : 'min'; }
      titel.textContent = wort(u.wort)[aus ? 1 : 0]; bis.textContent = aus ? 'seit ' + wann(u.bis) : 'bis ' + wann(u.bis);
    };
    mal(); const takt = setInterval(() => { if (!k.isConnected && k.dataset.da) clearInterval(takt); else { if (k.isConnected) k.dataset.da = 1; if (!document.hidden) mal(); } }, 10000); return k;
  }

  // ---------------- the cup: what goes in, in its order. A tap ticks it off
  const zahl = x => String(Math.round(x * 10) / 10).replace('.', ','), TON = { Harz: '#dfe7ea', 'Härter': '#f0d9a6' };
  function becher(mix, farben) {
    const k = el('div', 'ts-becher'), ges = mix.teile.reduce((a, t) => a + t.menge, 0), s = svg('svg', { viewBox: '0 0 100 130', 'aria-hidden': 'true' }), l = el('ol', 'ts-misch'); let y = 118, summe = 0;
    s.append(svg('path', { d: 'M14 12 L22 118 Q22 122 27 122 L73 122 Q78 122 78 118 L86 12', class: 'wand' })); const innen = svg('g', { 'clip-path': 'url(#ts-b)' }), cp = svg('clipPath', { id: 'ts-b' }); cp.append(svg('path', { d: 'M16 12 L24 117 Q24 120 28 120 L72 120 Q76 120 76 117 L84 12 Z' })); s.prepend(cp); s.append(innen);
    const gemischt = farben && farben[0] && mix.teile.some(t => t.was === 'Farbe') ? farben[0] : '';
    mix.teile.forEach((t, i) => {
      const h = Math.max(4, 84 * t.menge / ges); y -= h; innen.append(svg('rect', { x: 10, y, width: 80, height: h + .5, fill: t.was === 'Farbe' ? gemischt || '#777' : TON[t.was] || '#ddd' })); summe += t.menge;
      const z = el('li'), b = el('button', 'ts-m'), n = el('i', 'ts-nr', String(i + 1)), w = el('span', 'ts-mw'), m = el('span', 'ts-mg'); b.type = 'button'; w.append(el('b', '', t.was === 'Farbe' ? t.name.replace(/^Farbpaste /, '') || 'Farbe' : t.was), el('small', '', t.was === 'Farbe' ? 'gut einrühren' : t.was === 'Harz' ? 'zuerst' : 'ganz genau, zuletzt')); m.append(el('b', '', zahl(t.menge) + ' ' + t.einheit)); if (i && t.einheit === mix.teile[0].einheit) m.append(el('small', '', 'Waage ' + zahl(summe))); b.append(n, w, m);
      b.setAttribute('aria-pressed', 'false'); b.onclick = () => { const an = b.getAttribute('aria-pressed') !== 'true'; b.setAttribute('aria-pressed', String(an)); n.replaceChildren(an ? bild('check') : String(i + 1)); }; z.append(b); l.append(z);
    });
    k.append(s, l); return k;
  }

  // ---------------- filming
  const GERAET = (() => { try { return (localStorage.vibeGeraet = localStorage.vibeGeraet || Math.random().toString(36).slice(2, 12)); } catch { return Math.random().toString(36).slice(2, 12); } })();
  function film(t, neu) {
    const f = t.film; if (!f || !t.ident) return null; const k = W().karte('ts-film', W().kopf('video', 'Zeitraffer', f.n ? el('small', '', f.n + (f.n === 1 ? ' Bild' : ' Bilder')) : null)), r = el('div', 'wk-reihe');
    const an = async geraet => { const a = await W().tu('hand', 'film_an', { ident: t.ident, geraet }); if (!a) return; if (geraet) window.VibeZeitraffer.auf({ ident: t.ident, titel: t.titel || '', weg: async () => { await W().tu('hand', 'film_aus', { ident: t.ident }); neu(); } }); else W().toast('Die Kamera nimmt auf', 3000); neu(); };
    if (f.an) {
      const b = el('div', 'ts-schau'); if (f.n) { const i = el('img'); i.alt = 'Neuestes Bild'; i.src = '/werkstatt/bild?was=handbild&ident=' + enc(t.ident) + '&v=' + f.n; i.onerror = () => i.remove(); b.append(i); } b.append(el('span', 'ts-rec', f.vor != null && f.vor < 20 ? 'Nimmt auf' : 'Wartet auf die Kamera')); k.append(b);
      r.append(W().taste('wk-gross leise', 'square', 'Aufnahme beenden', async () => { if (await W().tu('hand', 'film_aus', { ident: t.ident })) neu(); })); if (f.vor == null || f.vor > 20) r.append(W().taste('wk-gross leise', 'camera', 'Mit diesem Gerät', () => an(GERAET)));
    } else if (f.kamera) r.append(W().taste('wk-gross', 'tablet', 'iPad nimmt auf', () => an('')), W().taste('wk-gross leise', 'camera', 'Dieses Gerät', () => an(GERAET)));
    else r.append(W().taste('wk-gross leise', 'camera', f.n ? 'Weiter aufnehmen' : 'Aufnehmen', () => an(GERAET)));
    k.append(r); return k;
  }

  // ---------------- a board, part by part in the order one solders (werkstatt_loeten.py). -> { el, setze(0..1) }
  const FORM = { liegend: '#d9c39a', smd: '#33383d', ic: '#26292d', scheibe: '#d99a3d', taster: '#4b5157', led: '#e5483b', to: '#26292d', leiste: '#1d1f22', elko: '#2b4a86', klemme: '#2f8f5b', modul: '#1f5fa8', klotz: '#6a6e74' };
  function platine(b) {
    const g = b.grenzen, x = g[0], y = g[1], w = g[2] - x, h = g[3] - y, r = Math.max(w, h) * .05, um = b.teile.reduce((a, t) => [Math.min(a[0], t.box[0]), Math.min(a[1], t.box[1]), Math.max(a[2], t.box[2]), Math.max(a[3], t.box[3])], g), k = el('div', 'ts-platine'), s = svg('svg', { viewBox: [um[0] - r, um[1] - r, um[2] - um[0] + 2 * r, um[3] - um[1] + 2 * r].map(v => v.toFixed(2)).join(' ') }), wort = el('p', 'ts-pw'), strich = Math.max(w, h) / 320;
    s.append(svg('rect', { x, y, width: w, height: h, rx: Math.min(w, h) * .02, fill: '#1f6b46' })); b.bohrungen.forEach(q => s.append(svg('circle', { cx: q[0], cy: q[1], r: q[2] / 2, class: 'loch' })));
    const n = b.teile.length, l = b.teile.map(t => {
      const o = svg('g', { class: 'ts-pt' }), [a, c, e, f] = t.box, bw = e - a, bh = f - c, in_ = Math.min(bw, bh) * .08, rund = t.form === 'elko' || t.form === 'led' || t.form === 'scheibe' && bw / bh > .8 && bw / bh < 1.25;
      t.pads.forEach(q => { s.append(svg('circle', { cx: q[0], cy: q[1], r: q[2] / 2, fill: '#c9a24a' })); }); const koerper = svg('g', { class: 'koerper' });
      koerper.append(rund ? svg('ellipse', { cx: (a + e) / 2, cy: (c + f) / 2, rx: bw / 2 - in_, ry: bh / 2 - in_, fill: FORM[t.form] }) : svg('rect', { x: a + in_, y: c + in_, width: Math.max(.3, bw - 2 * in_), height: Math.max(.3, bh - 2 * in_), rx: Math.min(bw, bh) * (t.form === 'liegend' ? .3 : .08), fill: FORM[t.form] || '#6a6e74' }));
      if (t.form === 'liegend') t.pads.forEach(q => koerper.prepend(svg('line', { x1: q[0], y1: q[1], x2: (a + e) / 2, y2: (c + f) / 2, stroke: '#cfd3d6', 'stroke-width': strich * 2 }))); if (t.form === 'ic' || t.form === 'modul') koerper.append(svg('circle', { cx: a + Math.min(bw, bh) * .2, cy: c + Math.min(bw, bh) * .2, r: Math.min(bw, bh) * .06, fill: 'rgba(255,255,255,.55)' }));
      const zinn = svg('g', { class: 'zinn' }); t.pads.forEach(q => zinn.append(svg('circle', { cx: q[0], cy: q[1], r: q[2] * .42, fill: '#e3e7ea' }))); const rahmen = svg('rect', { x: a - strich * 3, y: c - strich * 3, width: bw + 6 * strich, height: bh + 6 * strich, rx: strich * 4, class: 'rahmen', 'stroke-width': strich * 3 }); o.append(koerper, zinn, rahmen); return o; });
    l.forEach(o => s.append(o)); k.append(s, wort); let letzt = -1;
    const setze = p => { const q = p * n, i = Math.min(n - 1, Math.floor(q)), an = p > 0 && p < 1; l.forEach((o, j) => { const da = p >= 1 || j < i ? 1 : j === i && an ? Math.min(1, (q - i) * 2.2) : 0; o.style.opacity = da ? 1 : 0; o.firstChild.style.transform = da < 1 ? 'translateY(' + (-(1 - da) * h * .16).toFixed(2) + 'px)' : ''; o.children[1].style.opacity = p >= 1 || j < i || j === i && q - i > .6 ? 1 : 0; o.children[2].style.opacity = an && j === i ? 1 : 0; }); if (i !== letzt || !an) { letzt = an ? i : -1; wort.textContent = p <= 0 ? n + ' Bauteile' : p >= 1 ? 'Alles bestückt' : (i + 1) + ' von ' + n + ' · ' + b.teile[i].name + (b.teile[i].ref ? ' (' + b.teile[i].ref + ')' : ''); } }; setze(0); return { el: k, setze, n };
  }
  // the picture of a step, moved by a number from 0 to 1: the board while it is soldered, the parts coming together, else its sign and what to do
  function schau(h) {
    if (h.platine) return platine(h.platine); if (h.montage && window.VibeDrei) { const k = el('div', 'ts-schaub'), m = window.VibeDrei.montage(h.montage), w = el('p', 'ts-pw'); k.append(m.el, w); return { el: k, n: m.n, setze: p => { m.setze(p); const i = Math.min(m.n - 1, Math.floor(p * (m.n + .35))); w.textContent = m.n && p > 0 && p < 1 ? (h.montage.neu[i] || [])[0] || h.titel : h.titel; } }; }
    const k = el('div', 'ts-schaub leer'), z = (h.schritte || []).map(x => x.t).filter(Boolean), w = el('p', 'ts-pw'); k.append(bild(ART[h.art] || 'hand'), el('b', '', h.titel), w); return { el: k, n: z.length, setze: p => { const i = Math.min(z.length - 1, Math.floor(p * z.length)); w.textContent = z[i] || ''; } };
  }
  function selbst(h) {          // by itself, over and over, while it is in sight
    const t = schau(h); if (!t.n || !h.platine && !(h.montage && h.montage.neu.length)) { t.setze(1); return t.el; } const lang = Math.max(2.5, t.n * .9) * 1000; let a = 0, da = false; t.setze(0);
    const zug = z => { if (!t.el.isConnected && da) return; if (t.el.isConnected) da = true; a = a || z; const p = (z - a) / lang; t.setze(Math.min(1, p)); if (p > 1 + 1800 / lang) a = z; requestAnimationFrame(zug); }; requestAnimationFrame(zug); return t.el;
  }

  // ---------------- a step's pieces in their order, for both pages
  const BECHER = { harz: 1, haerter: 1, pigment: 1 };
  const uebrig = t => (t.mix ? t.material.filter(m => !BECHER[m.r]) : t.material);
  const mischkarte = t => (t.mix ? W().karte('ts-mix', W().kopf('flask-conical', 'Mischen', el('small', '', t.mischung ? t.mischung + ' nach ' + t.nach : '')), becher(t.mix, t.farben), ...t.material.filter(m => BECHER[m.r] && m.k && m.r !== 'haerter').map(m => el('p', 'wk-hin', m.k))) : null);

  // ---------------- the page of a step that belongs to no order at the mill
  let S = null;
  function auf(ident) {
    const a = String(ident).split('|'); if (a[0] === 'f') { window.VibeFraesjob.job(a[1], a.slice(2).join('|')); return; }
    if (S) S.zu(); const l = el('section', 'wk-rahmen mu ts'), k = el('header', 'wk-kopf'), name = el('b', '', ''), leib = window.VibeSpalten(el('div', 'mu-leib')), fuss = el('div', 'fj-fuss'), w = W().leer('loader-circle', ''); w.firstChild.classList.add('vi-dreht'); leib.append(w); fuss.hidden = true;
    const zu = W().schicht(() => { clearTimeout(ich.uhr); if (S === ich) S = null; l.remove(); dispatchEvent(new Event('vibe:hand')); }), ich = S = { ident, l, leib, fuss, name, zu, uhr: 0, sig: '' }; k.append(W().taste('wk-zu', 'chevron-left', '', () => zu(), 'Zurück'), name); l.append(k, leib, fuss); document.body.append(l); lade();
  }
  async function lade() {
    const s = S; if (!s) return; clearTimeout(s.uhr); const d = await W().hol('hand', '&ident=' + enc(s.ident)); if (S !== s) return;
    if (!d.hand) { s.leib.replaceChildren(W().leer('wifi-off', d.fehler || 'Nicht erreichbar', '', W().taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => lade()))); return; }
    mal(d.hand); s.uhr = setTimeout(() => { if (S === s) lade(); }, d.hand.film && d.hand.film.an ? 4000 : 15000);
  }
  function mal(t) {
    const s = S, sig = JSON.stringify(t); if (!s || sig === s.sig) return; s.sig = sig; s.name.textContent = t.titel; const e = t.erledigt, laeuft = t.uhr && !e.fest, y = s.leib.scrollTop, setz = was => async () => { const a = await W().tu('hand', was, { ident: s.ident, ja: true }); if (a && a.hand) mal(a.hand); };
    const kopf = el('div', 'ts-kopf'); kopf.append(bild(ART[t.art] || 'hand'), el('span', '', t.projekt)); if (t.dauer_min) kopf.append(el('small', '', dauer(t.dauer_min) + (t.haerten_h ? ', dann ' + stunden(t.haerten_h) : '')));
    const rest = uebrig(t), schritte = el('ol', 'ts-schritte'); t.schritte.forEach(x => schritte.append(el('li', '', x.t)));
    const liste = el('ul', 'ts-stoffe'); rest.forEach(m => { const z = el('li'); z.append(el('b', '', m.t)); if (m.menge) z.append(el('span', '', m.menge)); if (m.k) z.append(el('small', '', m.k)); liste.append(z); });
    s.leib.replaceChildren(...[kopf, laeuft || t.uhr ? W().karte('ts-uk', uhr(t.uhr)) : e ? W().karte('wk-hinweis', bild('circle-check'), el('span', '', 'Erledigt ' + e.wann)) : null, (t.platine || t.montage) && s.schau !== null ? (s.schau = s.schau || selbst({ art: t.art, titel: t.titel, platine: t.platine, montage: t.montage })) : null, !e ? mischkarte(t) : null, rest.length ? W().karte('', W().kopf('package', 'Bereitlegen'), liste) : null, t.schritte.length ? W().karte('', W().kopf('list-ordered', 'Schritte'), schritte) : null, film(Object.assign({}, t, { ident: s.ident }), lade)].filter(Boolean)); s.leib.scrollTop = y;
    s.fuss.hidden = false; s.fuss.replaceChildren(...(!e ? [W().taste('wk-gross', 'check', 'Erledigt', setz('erledigt'))] : [laeuft ? W().taste('wk-gross', 'check', wort(t.uhr.wort)[2], setz('fest')) : null, W().taste('wk-gross leise', 'undo-2', 'Doch nicht', setz('zurueck'))].filter(Boolean)));
    s.fuss.inert = true; setTimeout(() => { s.fuss.inert = false; }, 700);          // (a second tap on "Erledigt" must not land on what stands there now)
  }
  window.VibeTisch = { schau, selbst, auf, uhr, becher, film, mischkarte, uebrig, wort, tut, dauer, wann, ART, icon: a => ART[a] || 'hand' };
})();

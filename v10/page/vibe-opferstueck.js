// vibe-opferstueck.js: a sacrificial piece: the board, jig or vise that lies between the mill's bed and a workpiece. It needs an ID and a catalogue, so it can be set active, probed, flattened, then lasered or engraved, like pin holes. Server: werkstatt_opferstueck.py
//   VibeOpfer.stueck(id)      its page: how it looks and what is planned for it, whether it lies on the mill, the four steps, what the user wants to note about it, its jobs
//   VibeOpfer.anpassen(mid)   the same page of the piece on the bed, made ready for this one order
//   VibeOpfer.bett(u)         the line "Auf dem Bett" for the pages of the mill; a tap opens the piece, or the choice when nothing of the catalogue lies there
//   VibeOpfer.suchen(s, f, h) where it lies, measured with the laser dot on the page with the arrows: from above with its pin holes, the way to the next one. hier(s, f): the one the dot is on; nimm: the user says so
// It is one of the pages over the workshop: vibe-fraesjob.js lends its parts (BAU), so the stop button is on it like everywhere.
(() => {
  'use strict';
  const F = window.VibeFraesjob.BAU, NS = 'http://www.w3.org/2000/svg'; let W = null;
  const el = (...a) => W.el(...a), bild = (...a) => W.bild(...a), komma = (x, n = 1) => String(+(+x).toFixed(n)).replace('.', ','), tu = (was, mehr) => W.tu('opfer', was, mehr);
  const svg = (t, a, x) => { const n = document.createElementNS(NS, t); for (const k in a) n.setAttribute(k, a[k]); if (x != null) n.textContent = x; return n; };
  const SYMBOL = { abtasten: 'scan-line', begradigen: 'fraese', loecher: 'circle-dot', markieren: 'ruler', namen: 'map-pin' }, SATZ = [['kanten', 'Nur Kanten'], ['normal', 'Mit Lineal'], ['voll', 'Mit Raster']];
  const nenn = x => (x.nr ? x.nr + '  ' : '') + x.name;

  // one order at a time; the answer is the piece as it is now
  async function mache(s, was, mehr) {
    if (s.zu_tun) return null; s.zu_tun = true; F.mal(s); const d = await tu(was, Object.assign({ id: s.id }, mehr)); s.zu_tun = false;
    if (d && d.stueck) s.d = Object.assign({}, s.d, { stueck: d.stueck }); if (s === F.oben()) { F.mal(s); await F.lade(s); } return d;
  }

  // ---------------- from above: the piece, what is in it and what comes into it; or the bulge that was measured
  // the names of its pin holes stand in every picture of it; big (nah): just as the laser writes them
  const schrift = (n, x, y, wo) => svg('text', { x, y: -y, 'text-anchor': wo || 'middle', 'dominant-baseline': 'central', class: 'op-name' }, n);
  function plan(x, b, nah) {
    const w = x.anlage && x.anlage.wie[0].brett, x0 = Math.min(b.box[0], w ? w[0] : 1e9), y0 = Math.min(b.box[1], w ? w[1] : 1e9), x1 = Math.max(b.box[2], w ? w[0] + w[2] : -1e9), y1 = Math.max(b.box[3], w ? w[1] + w[3] : -1e9), r = 6, s = svg('svg', { class: 'op-svg', viewBox: [x0 - r, -y1 - r, x1 - x0 + 2 * r, y1 - y0 + 2 * r].map(v => v.toFixed(1)).join(' '), role: 'img', 'aria-label': 'Von oben, mit dem Geplanten' }), g = svg('g', { transform: 'scale(1,-1)' }), farbe = x.farbe || '#cdb48c', laser = x.wie === 'laser';
    g.append(svg('path', { d: b.platte, fill: farbe, stroke: '#0005', 'stroke-width': .6 }));
    if (b.flaeche) g.append(svg('path', { d: b.flaeche, fill: '#ffffff', 'fill-opacity': .42, 'fill-rule': 'evenodd' }));
    if (b.bleibt) g.append(svg('path', { d: b.bleibt, fill: '#000000', 'fill-opacity': .14, 'fill-rule': 'evenodd' }));
    if (b.fein) g.append(svg('path', { d: b.fein, fill: 'none', stroke: laser ? '#6b4526' : '#3c4248', 'stroke-width': .45, 'stroke-opacity': .75 })); if (b.stark) g.append(svg('path', { d: b.stark, fill: 'none', stroke: laser ? '#2c1808' : '#15181b', 'stroke-width': nah ? .22 : .8 }));          // (big: as wide as the beam burns it; small it has to be seen at all)
    if (b.loch) g.append(svg('path', { d: b.loch, fill: 'var(--bg,#fff)', stroke: '#0008', 'stroke-width': .5, 'fill-rule': 'evenodd' }));
    if (x.anlage) { const [bx, by, bl, bb] = x.anlage.wie[0].brett; g.append(svg('rect', { x: bx, y: by, width: bl, height: bb, rx: 1, fill: '#7a4a2c', 'fill-opacity': .22, stroke: '#7a4a2c', 'stroke-width': 1.4, 'stroke-dasharray': '6 3' })); }          // (where the wood lies, not the sacrificial board but the piece of wood)
    (b.neu || []).forEach(l => g.append(svg('circle', { cx: l.x, cy: l.y, r: Math.max(l.d / 2, 1.8), fill: 'var(--vs-blau,#2f6de0)', stroke: '#fff', 'stroke-width': .7 }))); s.append(g);
    if (nah && b.schild) g.append(svg('path', { d: b.schild, fill: 'none', stroke: laser ? '#2c1808' : '#15181b', 'stroke-width': .22 }));
    else { const wo = Object.fromEntries((b.namen || []).map(q => [q[0], q])), alle = [...(x.stifte || []), ...(b.neu || []).map(l => ({ name: l.text, x: l.x, y: l.y }))].filter(q => /^[A-Z]{1,2}\d{1,2}$/.test(q.name || '')); alle.forEach(q => { const n = wo[q.name], weit = n && Math.hypot(n[1] - q.x, n[2] - q.y) > 16; s.append(n && !weit ? schrift(q.name, n[1], n[2]) : schrift(q.name, q.x + (q.x > x1 - 26 ? -10 : 10), q.y)); }); }
    return s;
  }
  function woelbung(x, k) {
    const s = window.VibeBestand.skizze(Object.assign({}, x, { form: Object.assign({}, x.form, { merkmale: (x.form.merkmale || []).filter(m => m.art !== 'loch') }) })), f = x.form, H = f.b || f.d, z = k.punkte.map(p => p[2]), lo = Math.min(...z), hi = Math.max(...z); s.classList.add('op-svg');
    k.punkte.forEach(p => { const q = hi - lo < .001 ? .5 : (p[2] - lo) / (hi - lo), u = Math.abs(q - .5) * 2; s.append(svg('circle', { cx: p[0] - x.ecke[0], cy: H - (p[1] - x.ecke[1]), r: 5.5, fill: 'color-mix(in srgb,' + (q < .5 ? '#2a78d6' : '#d64545') + ' ' + Math.round(20 + 80 * u) + '%,#b9b6ae)' })); });
    const l = el('div', 'fa-legende'); [['tief', lo, '#2a78d6'], ['hoch', hi, '#d64545']].forEach(([n, v, c]) => { const e = el('span'), i = el('i'); i.style.background = c; e.append(i, el('span', '', n + ' ' + F.mm2(v) + ' mm')); l.append(e); }); return [s, l];
  }
  // where the boards of an order go: the piece with its pins, the ones that hold it in blue with their names
  function auflegen(x, o) {
    const f = x.form, [ex, ey] = x.ecke, L = f.l || f.d, H = f.b || f.d, [bx, by, bl, bb] = o.brett, x0 = Math.min(ex, bx) - 14, x1 = Math.max(ex + L, bx + bl) + 14, y0 = Math.min(ey, by) - 10, y1 = Math.max(ey + H, by + bb, x.taster[1] + x.taster[2]) + 12, an = new Set(o.stifte.map(q => q.x + '|' + q.y));
    const s = svg('svg', { class: 'op-svg', viewBox: [x0, -y1, x1 - x0, y1 - y0].map(v => v.toFixed(1)).join(' '), role: 'img', 'aria-label': 'So liegt das Brett' }), g = svg('g', { transform: 'scale(1,-1)' }); s.append(g);
    g.append(f.d && !f.l ? svg('circle', { cx: ex + L / 2, cy: ey + L / 2, r: L / 2, fill: x.farbe || '#cdb48c', stroke: '#0005', 'stroke-width': .6 }) : svg('polygon', { points: ((f.umriss || []).length > 2 ? f.umriss : [[0, 0], [L, 0], [L, H], [0, H]]).map(p => (ex + p[0]) + ',' + (ey + p[1])).join(' '), fill: x.farbe || '#cdb48c', stroke: '#0005', 'stroke-width': .6 }));
    const [tx, ty, tr] = x.taster, nah = o.taster && o.taster.z; g.append(svg('circle', { cx: tx, cy: ty, r: tr + 3.5, fill: '#3b4046' }), svg('circle', { cx: tx, cy: ty, r: tr, fill: '#d7dbe0', stroke: nah === 'schlecht' ? '#d03a30' : '#8b9299', 'stroke-width': nah === 'schlecht' ? 3 : 1.2 }));          // (the tool setter: nothing may lie on it)
    x.stifte.forEach(q => { if (!an.has(q.x + '|' + q.y)) g.append(svg('circle', { cx: q.x, cy: q.y, r: 2.2, fill: '#0006' })); });
    g.append(svg('rect', { x: bx, y: by, width: bl, height: bb, rx: 1, fill: '#7a4a2c', 'fill-opacity': .5, stroke: '#4a2a14', 'stroke-width': 1.2 }));
    o.stifte.forEach(q => { g.append(svg('circle', { cx: q.x, cy: q.y, r: 4.6, fill: 'var(--vs-blau,#2f6de0)', stroke: '#fff', 'stroke-width': 1.2 })); const r = q.wo === 'rechts', l = q.wo === 'links'; s.append(svg('text', { x: q.x + (r ? -8 : l ? 8 : 0), y: -q.y + (r || l ? 4 : q.wo === 'vorn' ? -8 : 15), 'text-anchor': r ? 'end' : l ? 'start' : 'middle', class: 'op-name' }, q.name)); }); return s;
  }
  function anlage(x) {
    const k = W.karte('op-anlage', W.kopf('layers', x.anlage.titel)), w = x.anlage.wie; w.forEach(o => { const f = W.taste('op-auf', '', '', () => gross(x, auflegen(x, o)), 'Groß ansehen'); f.append(auflegen(x, o)); const t = W.zeile(bild(o.gut ? 'circle-check' : o.fehlt.length || o.stifte.length ? 'triangle-alert' : 'layers', o.gut ? 'op-gut' : o.fehlt.length || o.stifte.length ? 'op-offen' : ''), o.wo || (o.fehlt.length ? 'Es fehlt noch etwas' : 'Ohne Stifte, wie in der Anleitung'), [w.length > 1 ? 'Job ' + o.namen : '', o.fehlt.length ? 'Stiftloch ' + o.fehlt.join(', ') + ' fehlt' : o.stifte.length ? 'Löcher sind schon da' : '', o.taster && o.taster.z === 'gut' ? o.taster.text : ''].filter(Boolean).join(' · ')); k.append(f, t); if (o.taster && o.taster.z === 'schlecht') k.append(F.hinweis('triangle-alert', o.taster.text, true)); if (o.vorher.length) k.append(F.hinweis('hand', 'Vor dem Start: ' + o.vorher.join(', '))); }); return k;
  }
  function gross(x, inhalt) {          // the same drawing over the page: a tap makes it bigger there, then it can be pushed about
    const l = el('section', 'wk-rahmen mu op-gross'), k = el('header', 'wk-kopf'), r = el('div', 'op-roll'), b = el('div', 'op-blatt'), zu = W.schicht(() => l.remove()); k.append(W.taste('wk-zu', 'chevron-left', '', () => zu(), 'Zurück'), el('b', '', nenn(x))); b.append(inhalt); r.append(b); l.append(k, r); document.body.append(l);
    b.onclick = e => { const q = b.getBoundingClientRect(), u = (e.clientX - q.left) / q.width, v = (e.clientY - q.top) / q.height, w = r.getBoundingClientRect(); b.classList.toggle('nah'); r.scrollLeft = u * b.offsetWidth - (e.clientX - w.left); r.scrollTop = v * b.offsetHeight - (e.clientY - w.top); };
  }
  function schau(s, x, b, r) {
    const c = el('div', 'op-bild'), k = x.karte, sichten = [b ? ['plan', 'Geplant'] : null, b && window.VibeZeit ? ['3d', 'In 3D'] : null, k ? ['karte', 'Wölbung'] : null].filter(Boolean), zeigt = sichten.some(q => q[0] === s.sicht) ? s.sicht : sichten.length ? sichten[0][0] : '', wahl = () => {
      if (sichten.length < 2) return; const g = el('div', 'wk-stufen fa-stufen'); sichten.forEach(([w, n]) => { const q = W.taste(zeigt === w ? 'an' : '', '', n, () => { s.sicht = w; F.mal(s); }); q.setAttribute('aria-pressed', String(zeigt === w)); g.append(q); }); c.append(g); };
    if (s.zeit) { s.zeit.ende(); s.zeit = null; }
    if (zeigt === '3d') {          // (planing, holes and lines as they will be made, step by step)
      const l = b.schritte, q = l.find(y => y.datei === s.schritt) || l[0], NAME = { begradigen: 'Begradigen', loecher: 'Stiftlöcher', markieren: 'Markieren' }; s.zeit = window.VibeZeit.karte({ mappe: 'opfer/' + x.id + '@' + b.v, datei: q.datei, name: NAME[q.art], foto: null, schicht: W.schicht, bild: '' }); c.append(s.zeit);
      if (l.length > 1) { const g = el('div', 'vb-wahl op-satz op-3d'); l.forEach(y => { const t = W.taste(y === q ? 'an' : '', '', NAME[y.art], () => { s.schritt = y.datei; F.mal(s); }); t.setAttribute('aria-pressed', String(y === q)); g.append(t); }); c.append(g); } wahl(); return c;
    }
    const t = zeigt === 'plan' ? [plan(x, b)] : zeigt === 'karte' ? woelbung(x, k) : [window.VibeBestand.skizze(x)];
    const lupe = () => gross(x, (zeigt === 'plan' ? plan(x, b, true) : zeigt === 'karte' ? woelbung(x, k)[0] : window.VibeBestand.skizze(x))), ablauf = zeigt === 'plan' && window.VibeZeit && !r, f = W.taste('op-auf', '', '', () => { if (ablauf) { s.sicht = '3d'; F.mal(s); } else lupe(); }, ablauf ? 'Ablauf in 3D ansehen' : 'Groß ansehen'); f.append(t[0]); if (r) { const w = el('span', 'op-rechnet'); w.append(F.dreht(), el('b', '', { denkt: 'Denkt nach', rechnet: 'Rechnet', 'legt an': 'Wird zum Auftrag' }[r.was] || 'Rechnet')); f.append(w); } const h = el('div', 'op-huelle'); h.append(f); if (ablauf) { const p = el('span', 'op-spiel'); p.append(bild('play'), el('span', '', 'Ablauf')); f.append(p); f.classList.add('op-mitkopf'); h.append(W.taste('vz-rund op-lupe', 'maximize', '', lupe, 'Groß ansehen')); } c.append(h, ...t.slice(1)); wahl();
    return c;
  }

  // ---------------- does it lie on the mill
  function liegt(s, x) {
    const k = el('div', 'op-liegt'), b = el('button', 'wk-licht'); b.type = 'button'; b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(!!x.aktiv)); b.disabled = !!s.zu_tun || x.entwurf; b.append(bild('opferstueck'), el('span', '', x.aktiv ? 'Liegt auf der Fräse' : 'Liegt nicht auf der Fräse'), el('i', 'wk-lsch')); b.onclick = () => { s.fragt = !s.fragt; F.mal(s); }; k.append(b);
    if (s.fragt) {
      const r = el('div', 'wk-reihe'), an = !x.aktiv; r.append(F.gross('check', an ? 'Ja, liegt drauf' : 'Ja, ist leer', async () => { s.fragt = false; const d = await tu('auflegen', { id: an ? x.id : '', ja: true }); if (s === F.oben()) await F.lade(s); if (d) W.toast(an ? 'Jetzt abtasten' : 'Das Bett ist leer', 3000); }), F.leise('', 'Nein', () => { s.fragt = false; F.mal(s); }));
      k.append(W.karte('', el('p', '', an ? 'Ist ' + nenn(x) + ' jetzt auf dem Bett festgeschraubt?' : 'Ist das schwarze Bett jetzt leer?'), el('p', 'wk-hin', 'Danach wird das nächste Brett neu angetastet.'), r));
    } return k;
  }

  // ---------------- the steps, in their order
  function schritt(w, an, ...mehr) { const z = el('div', 'op-s' + (an ? ' an' : '')), t = el('span', 'wk-zt'); t.append(el('b', '', w.text), el('small', '', w.klein)); z.append(bild(w.z === 'gut' ? 'circle-check' : SYMBOL[w.id], w.z === 'gut' ? 'op-gut' : w.z === 'offen' ? 'op-offen' : ''), t, ...mehr.filter(Boolean)); return z; }
  function schalter(s, name, an, geht, fn) { const b = W.taste('op-sch', '', '', fn, name); b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(!!an)); b.disabled = !geht || !!s.zu_tun; b.append(el('i', 'wk-lsch')); return b; }
  // every pin hole by its name: where it is, what it is for, and which are missing
  async function loecher(s, x) {
    const b = W.blatt('Stiftlöcher von ' + (x.nr || x.name)), w = el('div', 'wk-leer'); w.append(F.dreht()); b.inn.append(w); const d = (await W.hol('opferloecher', '&id=' + x.id)).loecher; if (!b.inn.isConnected) return; w.remove(); if (!d) { b.inn.append(W.leer('wifi-off', 'Keine Antwort')); return; }
    const viele = l => l.slice(0, 2).join(', ') + (l.length > 2 ? ' und ' + (l.length - 2) + ' mehr' : ''), wofuer = q => (q.titel ? 'Für ' + q.titel : [q.anschlag.length ? 'Anschlag für ' + viele(q.anschlag) : '', q.stift.length ? 'Stift für ' + viele(q.stift) : ''].filter(Boolean).join(' · ') || 'Braucht gerade kein Auftrag'), zeile = (q, i, c) => W.zeile(bild(i, c), q.name, wofuer(q), el('small', 'op-ort', komma(q.x) + ' / ' + komma(q.y)));
    b.inn.append(el('p', 'wk-hin', 'Rechts: Millimeter nach rechts / nach hinten, vom Kreuz der beiden Kanten.' + (d.ungemessen ? ' Die Platte war abgeschraubt: Prüf erst die Lage, dann stimmen sie.' : ''))); if (d.fehlt.length) { const g = el('div', 'wk-liste'); g.append(...d.fehlt.map(q => zeile(q, 'circle', 'op-offen'))); b.inn.append(el('h3', 'vb-zw', 'Fehlen noch'), g); if (x.aktiv) b.inn.append(F.gross('plus', 'Mitbohren', async () => { await F.einSchritt(() => b.zu()); mache(s, 'plan', { loecher: 'fehlende' }); })); }
    const g = el('div', 'wk-liste'); g.append(...d.da.map(q => zeile(q, 'circle-dot', 'op-gut'))); b.inn.append(el('h3', 'vb-zw', 'Schon drin'), g);
  }
  function wege(s, x, f, p, b) {
    const k = W.karte('op-wege', W.kopf('list-ordered', 'Vorbereiten')), je = Object.fromEntries(x.wege.map(w => [w.id, w])), sch = (p && p.schritte) || {}, dauer = a => { const q = b && b.schritte.find(y => y.art === a); return q ? ' · ' + W.dauer(Math.max(1, q.min)) : ''; }, tippe = (was, mehr) => mache(s, was, mehr);
    // measuring is started by the user: held, like everything that moves the mill
    const m = f && f.karte, a = je.abtasten, c = el('div', 'op-mess'); k.append(schritt(a, false, x.aktiv && a.z === 'gut' ? W.taste('op-k', 'rotate-cw', '', () => { s.neu = !s.neu; F.mal(s); }, 'Noch einmal abtasten') : null));
    if (x.aktiv && (a.z !== 'gut' || s.neu)) {
      const h = F.halten('scan-line', 'Abtasten', async () => { s.neu = false; if (await W.tu('fahren', 'karte', { ja: true })) W.toast('Die Fräse tastet ab', 3000); await F.lade(s); }); h.disabled = !(f && f.bereit); c.append(h, el('p', 'wk-hin', 'Nichts darf darauf liegen. ' + (m && m.n ? m.n + ' Punkte, etwa ' + (m.min || 1) + ' min' : '')));
      if (f && !f.bereit) { c.append(el('p', 'wk-hin warn', f.warum)); if (f.hilfe) c.append(F.helfer(s, f.hilfe)); } if (m && m.lauf && m.lauf.fehler) c.append(F.hinweis('triangle-alert', m.lauf.fehler, true)); k.append(c);
    }
    k.append(schritt(Object.assign({}, je.begradigen, { klein: sch.begradigen && b && b.ab ? 'Nimmt im Schnitt ' + komma(b.mittel) + '\u00a0mm ab, höchstens ' + komma(b.ab) + '\u00a0mm' + dauer('begradigen') : je.begradigen.klein + (sch.begradigen ? dauer('begradigen') : '') }), sch.begradigen, schalter(s, 'Begradigen', sch.begradigen, je.begradigen.geht || sch.begradigen, () => tippe('plan', { begradigen: !sch.begradigen }))));
    const n = (sch.loecher || []).length, offen = (x.fehlt || []).map(q => q.name).filter(q => !(sch.loecher || []).some(l => l.text === q)).sort((u, v) => u.localeCompare(v, 'de', { numeric: true })); k.append(schritt(Object.assign({}, je.loecher, { klein: (n ? [n === 1 ? 'Neu: ' + ((b && b.neu && b.neu[0] || {}).text || '1') : 'Neu: ' + ((b && b.neu && b.neu.every(q => q.text) ? b.neu.map(q => q.text).sort((u, v) => u.localeCompare(v, 'de', { numeric: true })).join(', ') : n)), dauer('loecher').slice(3), offen.length ? offen.join(', ') + (offen.length === 1 ? ' fehlt noch' : ' fehlen noch') : ''].filter(Boolean).join(' · ') : je.loecher.klein) }), n, W.taste('op-k', 'list', '', () => loecher(s, x), 'Alle Stiftlöcher ansehen'), schalter(s, 'Stiftlöcher', n, je.loecher.geht || n, () => (n ? tippe('plan', { loecher: '' }) : (x.fehlt || []).length ? tippe('plan', { loecher: 'fehlende' }) : tippe('denken', { text: 'Mach Stiftlöcher dazu, an denen ich ein Brett immer gleich anlegen kann.' })))));
    const marken = (sch.marken || []).length; k.append(schritt(Object.assign({}, je.markieren, { klein: (marken ? (p.fuer ? 'Für ' + p.fuer.titel : p.satz ? (SATZ.find(q => q[0] === p.satz) || ['', ''])[1] : 'Eigene Linien') + dauer('markieren') : je.markieren.klein) }), marken, schalter(s, 'Markieren', marken, je.markieren.geht || marken, () => tippe('plan', { marken: marken ? '' : 'normal' }))));
    if (marken) { const g = el('div', 'vb-wahl op-satz'); SATZ.forEach(([w, t]) => { const q = W.taste(p.satz === w && !p.fuer ? 'an' : '', '', t, () => tippe('plan', { marken: w })); q.disabled = !!s.zu_tun; q.setAttribute('aria-pressed', String(p.satz === w && !p.fuer)); g.append(q); }); k.append(g); }
    if (marken && (x.stifte || []).some(q => q.name)) { const an = sch.marken.some(m => m.art === 'stifte'); k.append(schritt({ id: 'namen', text: 'Namen der Stiftlöcher', klein: 'Ring und Name an jedes Loch', z: '' }, an, schalter(s, 'Namen der Stiftlöcher', an, true, () => tippe('plan', { namen: !an })))); }
    ((b && b.funde) || []).forEach(t => k.append(F.hinweis('info', t))); return k;
  }

  // ---------------- what the user wants to note about it, and for which order it is
  function fuer(s, x, p) {
    const z = W.zeile(bild('layers'), p && p.fuer ? p.fuer.titel : 'Für alles', 'Wofür?', bild('chevron-right'), async () => {
      const b = W.blatt('Wofür vorbereiten?'), w = el('div', 'wk-leer'); w.append(F.dreht()); b.inn.append(w); const d = await W.hol('stuecke'); if (!b.inn.isConnected) return; w.remove();
      const g = el('div', 'wk-liste'), nimm = async mid => { await F.einSchritt(() => b.zu()); await mache(s, mid ? 'denken' : 'plan', mid ? { fuer: mid } : { marken: 'normal' }); };
      g.append(W.zeile(bild(p && p.fuer ? 'circle' : 'circle-check'), 'Für alles', 'Kanten, Lineal und Raster', null, () => nimm(''))); (d.stuecke || []).filter(m => !m.alt && m.rest).forEach(m => g.append(W.zeile(bild(p && p.fuer && p.fuer.mappe === m.id ? 'circle-check' : 'circle'), m.titel, m.material || '', null, () => nimm(m.id)))); b.inn.append(g);
    }); return z;
  }
  function rede(s, x, p) {
    // (the latest answer from Claude is what counts; what it replaces is behind "Verlauf". Previously several answers stood below each other, the last contradicting the first)
    const g = el('div', 'vb-rede'), l = x.reden || [], satz = v => { const q = el('div', 'vb-v ' + v.wer); q.append(el('span', '', v.text)); return q; }, neu = l.length ? [...(l[l.length - 1].wer === 'ich' && (l[l.length - 2] || {}).wer === 'er' ? [l[l.length - 2]] : []), l[l.length - 1]] : [], alt = l.slice(0, l.length - neu.length);
    if (alt.length) g.append(W.falt('op-verlauf-' + x.id, 'Verlauf', '', () => { const h = el('div', 'vb-rede'); h.append(...alt.map(satz)); return h; })); g.append(...neu.map(satz));
    if (p && (p.antworten || []).length && l.length && l[l.length - 1].wer === 'ich') { const r = el('div', 'vb-wahl'); p.antworten.forEach(t => r.append(W.taste('', '', t, () => mache(s, 'denken', { text: t })))); g.append(r); } return g;
  }

  // ---------------- its jobs: they are here and nowhere else
  function jobs(x) {
    const k = W.karte('', W.kopf('fraese', 'Jobs')), zeile = j => j.dateien.map(q => W.zeile(bild(q.z === 'fertig' ? 'circle-check' : 'circle', 'wk-jz ' + (q.z === 'fertig' ? 'gut' : '')), q.text, [j.titel, q.min ? W.dauer(q.min) : '', j.wann].filter(Boolean).join(' · '), bild('chevron-right'), () => window.VibeFraesjob.job(j.mappe, q.datei)));
    const da = x.jobs.filter(j => !j.alt), alt = x.jobs.filter(j => j.alt), g = el('div', 'wk-liste'); g.append(...da.flatMap(zeile)); if (da.length) k.append(g); if (alt.length) k.append(W.falt('op-alt', 'Frühere', String(alt.length), () => { const h = el('div', 'wk-liste'); h.append(...alt.flatMap(zeile)); return h; })); return k;
  }
  // ---------------- where it lies: with the laser dot on two of its pin holes, or typed
  const lage = (s, x) => (x.aktiv ? window.VibeFraesjob.fahren({ messen: true, neu: !x.lage_alt, zurueck: true }) : vonHand(x, w => mache(s, 'lage', w)));
  const amLoch = (m, o) => { const l = o && o.x != null && o.y != null ? m.loecher.map(q => [q[0], Math.hypot(q[1] - o.x, q[2] - o.y)]).sort((a, b) => a[1] - b[1]) : []; return l.length && l[0][1] <= m.nah && (l.length < 2 || l[1][1] > l[0][1] + 6) ? l[0][0] : ''; };
  const hier = (s, f) => s.loch || amLoch(f.messen, f.lage);
  function suchen(s, f, h) {
    W = window.VibeWerkstatt; const m = f.messen, ziel = s.loch || amLoch(m, f.lage) || m.dran, q = m.loecher.find(l => l[0] === ziel), dort = !!q && f.lage && f.lage.x != null && Math.hypot(q[1] - f.lage.x, q[2] - f.lage.y) <= m.nah;
    if (!s.messen) return F.teil(s, 'suchen', ['zu', m.nr, m.erst], () => { const k = W.karte(''); k.append(W.zeile(bild('crosshair'), 'Wo liegt ' + m.nr + '?', m.erst ? 'Ein zweites Stiftloch fehlt noch' : 'Mit dem Laserpunkt messen', bild('chevron-right'), () => { s.messen = true; F.mal(s); F.lade(s); })); return k; });
    const t = F.teil(s, 'suchen', [m.nr, m.erst, m.satz, m.dran, m.loecher, ziel, dort, f.bereit, !!s.zu_tun, !!s.karte2], () => {
      const k = W.karte('op-suche', W.kopf('crosshair', 'Wo liegt ' + m.nr + '?')); if (m.zwei) k.firstChild.append(el('small', '', (m.erst ? 2 : 1) + ' von 2')); if (m.satz) k.append(F.hinweis('triangle-alert', m.satz, true));
      const zu = dort && !s.karte2; if (!zu) k.append(suchbild(m, ziel, f.lage, n => { s.loch = n === s.loch ? '' : n; F.mal(s); }));
      if (!q) { k.append(el('p', '', 'Dafür fehlt ein Stiftloch.')); } else if (dort) { const z = el('p'); z.append(el('b', '', ziel), ' · Stell den Laserpunkt genau auf die Lochmitte.'); k.append(z); } else k.append(el('p', '', m.erst ? 'Jetzt ' + ziel + ', das liegt am anderen Ende. Ein anderes Loch? Tipp es an.' : 'Fang mit ' + ziel + ' an. Ein anderes Loch? Tipp es an.'));
      const r = el('div', 'wk-reihe'); if (q && !dort) { const b = F.halten('move', 'Zu ' + ziel, async () => { if (await h.an()) await h.fahre('zum_loch', { loch: ziel, ja: true }); }); b.disabled = !f.bereit || !!s.zu_tun; r.append(b); } if (zu) r.append(F.leise('image', 'Bild', () => { s.karte2 = true; F.mal(s); }));
      if (!m.erst) r.append(F.leise('pencil', 'Von Hand', async () => { const d = await W.hol('opferstueck', '&id=' + m.id); if (d.stueck) vonHand(d.stueck, async w => { const a = await tu('lage', Object.assign({ id: m.id }, w)); if (a) await F.lade(s); return a; }); })); k.append(r); return k;
    });
    const p = t.querySelector('.op-punkt'); if (p && f.lage && f.lage.x != null) { p.setAttribute('cx', f.lage.x); p.setAttribute('cy', -f.lage.y); } return t;
  }
  function suchbild(m, ziel, o, tipp) {          // the piece with its pin holes, the one that is next in a ring, and the dot where it stands
    const b = m.bild, e = b.kreis ? [[b.kreis[0] - b.kreis[2], b.kreis[1] - b.kreis[2]], [b.kreis[0] + b.kreis[2], b.kreis[1] + b.kreis[2]]] : b.umriss, X = e.map(q => q[0]), Y = e.map(q => q[1]), r = 9, x0 = Math.min(...X) - r, x1 = Math.max(...X) + r, y0 = Math.min(...Y) - r, y1 = Math.max(...Y) + r;
    const s = svg('svg', { class: 'op-svg op-such', viewBox: [x0, -y1, x1 - x0, y1 - y0].map(v => v.toFixed(1)).join(' '), role: 'img', 'aria-label': 'Stiftlöcher von ' + m.nr + ' von oben, ' + ziel + ' ist dran' }), k = (x, y, d, a) => svg('circle', Object.assign({ cx: x, cy: -y, r: d }, a)), farbe = b.farbe || '#cdb48c', voll = [];
    s.append(b.kreis ? k(...b.kreis, { fill: farbe, stroke: '#0005', 'stroke-width': .6 }) : svg('polygon', { points: b.umriss.map(q => q[0] + ',' + -q[1]).join(' '), fill: farbe, stroke: '#0005', 'stroke-width': .6 }), ...b.rest.map(q => k(q[0], q[1], Math.max(1.6, q[2]), { fill: 'var(--bg,#fff)', 'fill-opacity': .55, stroke: '#0004', 'stroke-width': .5 })));
    m.loecher.forEach(([n, x, y]) => { voll.push([x - 5, y - 5, x + 5, y + 5]); if (n === ziel) s.append(k(x, y, 8.5, { fill: '#fff', 'fill-opacity': .55, stroke: 'var(--vs-blau,#2f6de0)', 'stroke-width': 3 })); s.append(k(x, y, 2.6, { fill: '#15181b' })); });
    m.loecher.forEach(([n, x, y]) => {          // (its name where nothing else is)
      const w = 6.8 * n.length, a = n === ziel ? 11 : 6, orte = [[x + a + w / 2, y], [x - a - w / 2, y], [x, y + a + 5], [x, y - a - 5]].map(([u, v], i) => { const f = [u - w / 2, v - 5.5, u + w / 2, v + 5.5]; return { u, v, f, n: i * .1 + voll.filter(q => q[0] < f[2] && q[2] > f[0] && q[1] < f[3] && q[3] > f[1]).length + (f[0] < x0 || f[2] > x1 || f[1] < y0 || f[3] > y1 ? 9 : 0) }; }).sort((p, q) => p.n - q.n)[0];
      voll.push(orte.f); s.append(schrift(n, orte.u, orte.v)); });
    if (o && o.x != null) s.append(k(o.x, o.y, 3.4, { class: 'op-punkt', fill: '#e02020', stroke: '#fff', 'stroke-width': 1.4 }));
    s.onclick = ev => { const p = new DOMPoint(ev.clientX, ev.clientY).matrixTransform(s.getScreenCTM().inverse()), q = m.loecher.map(l => [l[0], Math.hypot(l[1] - p.x, l[2] + p.y)]).sort((a, c) => a[1] - c[1])[0]; if (q && q[1] < 28) tipp(q[0]); }; return s;
  }
  async function nimm(s, f, loch) {          // it stands on it: the first says where the piece lies, the second how
    const m = f.messen; if (s.zu_tun) return; s.zu_tun = true; F.mal(s); const d = await tu(m.erst ? 'gegenprobe' : 'lage', m.erst ? { id: m.id, loch } : { id: m.id, hier: true, loch }); s.zu_tun = false;
    if (d) { s.loch = ''; s.karte2 = false; W.toast(d.gerade ? m.nr + ' liegt gerade' : d.schief ? m.nr + ' liegt schief' : loch + ' gemerkt', 2500); } await F.lade(s);
  }
  function vonHand(x, setze) {          // where its front left corner lies, against anchor 1
    const merk = W.sofort(async w => { await setze(w); return true; }, () => x.ecke), b = W.blatt('Lage auf dem Bett', () => merk.zu()), f = el('form', 'vb-form'), feld = (n, v) => { const z = el('label', 'vb-f'), h = el('span', 'vb-einh'), i = el('input'); i.type = 'text'; i.inputMode = 'decimal'; i.value = komma(v, 2); h.append(i, el('em', '', 'mm')); z.append(el('span', '', n), h); f.append(z); return i; }, zahl = i => parseFloat(i.value.replace(',', '.'));
    const fertig = async mehr => { await F.einSchritt(() => b.zu()); if (await setze(mehr)) W.toast('Lage gemerkt', 2500); };
    b.inn.append(el('p', 'wk-hin', 'Wo liegt die Ecke vorn links, von Anker 1 aus?')); const ix = feld('Rechts', x.ecke[0]), iy = feld('Hinten', x.ecke[1]), r = el('div', 'wk-reihe'); f.onsubmit = e => { e.preventDefault(); b.zu(); };          // (kept when a field is left, and when the sheet closes)
    ix.onchange = iy.onchange = () => { const e = [zahl(ix), zahl(iy)]; if (e.every(isFinite)) merk.setz('ecke', e, 0); };
    r.append(F.leise('undo-2', 'Bündig', () => fertig({ ecke: [-14.85, -14.9] }))); f.append(r); b.inn.append(f);
  }

  // ---------------- the page
  function mal(s, d) {
    const x = d.stueck, l = d.lauf, f = d.fahren, p = x.vorhaben, r = x.rechnet && x.rechnet.z === 'laeuft' ? x.rechnet : null, b = x.bild && p && x.bild.v === p.v && !x.bild.fehler ? x.bild : null, m = x.aktiv && f && f.karte && f.karte.lauf && f.karte.lauf.laeuft ? f.karte.lauf : null, zu = !!s.zu_tun; s.name.textContent = nenn(x);
    if (s.fuer) { const mid = s.fuer; s.fuer = ''; s.auf = mid; setTimeout(() => mache(s, 'denken', { fuer: mid }), 0); }
    if (s.lage) { s.lage = false; setTimeout(() => lage(s, x), 0); }          // (coming from "Lage prüfen" on an order's page: straight to it, not to a page where it has to be looked for)
    if (s.leser) { s.leser.warte(!!r || zu); }
    const jobt = x.jobs.length ? F.teil(s, 'jobs', x.jobs, () => jobs(x)) : null, offen = x.jobs.some(j => !j.alt && j.dateien.some(q => q.z !== 'fertig'));          // (what is still to be done stands first, what is done last)
    F.zeig(s.leib, offen ? jobt : null,
      x.anlage ? F.teil(s, 'anlage', [x.anlage, x.stifte, x.form, x.farbe, x.ecke], () => anlage(x)) : null,
      F.teil(s, 'bild', [x.form, x.farbe, x.ecke, x.karte && x.karte.punkte, b && b.v, s.sicht || '', s.schritt || '', r && r.was, x.anlage && x.anlage.wie[0].brett], () => schau(s, x, b, r)),
      F.teil(s, 'liegt', [x.aktiv, !!s.fragt, zu, x.entwurf], () => liegt(s, x)),
      x.schief ? F.teil(s, 'schief', [x.schief], () => { const h = F.hinweis('triangle-alert', x.schief, true), k = el('div', 'op-lagealt'); k.append(h, F.gross('crosshair', 'Neu messen', () => lage(s, x))); return k; }) : null,
      x.aktiv && x.lage_alt ? F.teil(s, 'lagealt', [x.stifte], () => { const h = F.hinweis('crosshair', 'Sie war abgeschraubt. Prüf, wo sie jetzt liegt.', true), k = el('div', 'op-lagealt'); k.append(h, F.gross('crosshair', 'Lage prüfen', () => lage(s, x))); return k; }) : null,
      m ? F.teil(s, 'misst', m, () => W.karte('', F.messung(s, m, 'Setz die Probe ein', 'Probe ist drin', 'karte_stopp', {}))) : null, m ? F.kameras(s, f, f.jetzt || d.jetzt) : null,
      !m && !x.entwurf ? F.teil(s, 'wege', [x.wege, p && p.schritte, p && p.fuer, p && p.satz, b && b.v, zu || !!r, !!s.neu, x.aktiv && f && [f.bereit, f.warum, f.hilfe, f.karte && [f.karte.n, f.karte.min, f.karte.lauf]]], () => wege(s, x, x.aktiv ? f : null, p, b)) : null,
      x.rechnet && x.rechnet.fehler && x.rechnet.was !== 'legt an' ? F.teil(s, 'fehler', x.rechnet.fehler, t => F.hinweis('triangle-alert', t, true)) : null, x.bild && x.bild.fehler && p && x.bild.v === p.v ? F.teil(s, 'geht', x.bild.fehler, t => F.hinweis('triangle-alert', t, true)) : null,
      !x.entwurf ? F.teil(s, 'sagen', null, () => { s.leser = window.VibeSagen({ platz: 'Was soll drauf? z. B. Kreise für runde Bretter', merk: 'opfer:' + x.id, senden: async ({ text, bilder }) => { if (!await mache(s, 'denken', { text, bilder })) throw Error('Nochmal versuchen.'); } }); s.fuerbox = el('div'); s.redebox = el('div'); return W.karte('op-sagen', W.kopf('bot', 'Anpassen'), s.fuerbox, s.redebox, s.leser.el); }) : null,
      offen ? null : jobt,
      F.teil(s, 'mehr', [x.id, p && p.alt, !!p, x.ecke], () => F.dazu(p && p.alt ? F.link('undo-2', 'Plan zurück', () => mache(s, 'zurueck')) : null, p ? F.link('trash-2', 'Plan weg', () => mache(s, 'verwerfen')) : null, F.link('pencil', 'Erfassen', () => window.VibeBestand.stueck(x.id, 'opferstueck')), F.link('crosshair', 'Lage', () => lage(s, x)))));
    if (s.fuerbox) { F.zeig(s.fuerbox, F.teil(s, 'fuer', [p && p.fuer, zu || !!r], () => fuer(s, x, p))); F.zeig(s.redebox, F.teil(s, 'rede', [x.reden, p && p.antworten], () => rede(s, x, p))); }
    // (the button at the bottom always is the next thing that works. It used to say "Job anlegen" while the place of the board was not known, and the reason nothing came of it stood far up on the page, so it was unclear whether the press worked)
    const o = x.offen, min = b ? Math.max(1, Math.round(b.min)) : 0, erst = !o && x.aktiv && x.lage_alt && !!p && (p.schritte.marken || []).some(q => q.art === 'stifte') && (x.stifte || []).some(q => q.name), ging = x.rechnet && x.rechnet.fehler && x.rechnet.was === 'legt an' && !erst ? x.rechnet.fehler : '';
    if (s.legt && !r && !zu) { const g = s.legt; s.legt = false; if (o && g) { W.toast('Der Job ist angelegt', 4000); window.VibeFraesjob.job(o.mappe, o.datei); } }
    F.fuss(s, l, m || x.entwurf ? null : o ? ['job', o] : r && r.was === 'legt an' ? ['legt'] : b && !r ? ['anlegen', b.v, zu, erst, ging] : null, () => (o ? [F.gross('arrow-right', o.text, () => window.VibeFraesjob.job(o.mappe, o.datei))] : r ? [(() => { const q = F.gross('loader-circle', 'Der Job wird angelegt', () => {}); q.disabled = true; return q; })()] : erst ? [F.gross('crosshair', 'Lage prüfen', () => lage(s, x))] : [(() => { const q = F.gross('fraese', 'Job anlegen', async () => { s.legt = true; if (!await mache(s, 'anlegen')) s.legt = false; }); q.disabled = zu; return q; })()]), o ? 'Als Nächstes' : r ? 'Einen Moment' : erst ? 'Erst prüfen, wo sie liegt. Dann lässt sich der Job anlegen.' : ging || 'Zusammen ' + W.dauer(min));
    return m ? 1000 : r ? 1200 : 4000;
  }
  F.ART.opfer = { stand: 'opferstueck', name: 'Opferstück', frag: s => F.weg(s.auf ? { id: s.id, fuer: s.auf } : { id: s.id }), mal };
  const stueck = (id, mehr) => { W = window.VibeWerkstatt; return F.auf('opfer', Object.assign({ id, zu_tun: false, fragt: false, neu: false, sicht: '', schritt: '', zeit: null, fuer: '', auf: '', lage: false, legt: false, leser: null, fuerbox: null, redebox: null }, mehr)); };

  // ---------------- which one: the whole catalogue, for the bed
  async function waehle(danach) {
    W = window.VibeWerkstatt; const b = W.blatt('Auf dem Bett'), w = el('div', 'wk-leer'); w.append(F.dreht()); b.inn.append(w); const d = await W.hol('opfer'); if (!b.inn.isConnected) return; w.remove(); if (d.fehler) { b.inn.append(W.leer('wifi-off', d.fehler)); return; }
    const o = d.opfer, g = el('div', 'wk-liste'), leg = async (id, name) => { await F.einSchritt(() => b.zu()); if (await W.frage(id ? 'Ist ' + name + ' jetzt festgeschraubt?' : 'Ist das schwarze Bett jetzt leer?', [['ja', id ? 'Ja, liegt drauf' : 'Ja, ist leer']]) !== 'ja') return; const r = await tu('auflegen', { id, ja: true }); if (!r) return; if (danach) danach(); else if (F.oben()) F.lade(F.oben()); else W.lade(); if (id) stueck(id); };
    o.liste.forEach(x => { const s = el('span', 'vb-zei'); s.append(window.VibeBestand.skizze(x, true)); g.append(W.zeile(s, nenn(x), [x.masse, x.gemessen ? (x.gemessen.gilt ? 'abgetastet ' : 'war abgetastet ') + x.gemessen.wann : ''].filter(Boolean).join(' · '), x.aktiv ? bild('circle-check', 'op-gut') : null, async () => { if (x.aktiv || x.entwurf) { await F.einSchritt(() => b.zu()); if (x.entwurf) window.VibeBestand.stueck(x.id, 'opferstueck'); else stueck(x.id); } else leg(x.id, nenn(x)); })); });
    g.append(W.zeile(bild('square'), 'Nichts, das Bett ist leer', '', o.leer ? bild('circle-check', 'op-gut') : null, o.leer ? () => b.zu() : () => leg('', '')), W.zeile(bild('plus'), 'Neues Opferstück', '', null, async () => { await F.einSchritt(() => b.zu()); window.VibeBestand.stueck('', 'opferstueck'); })); b.inn.append(g);
  }
  function bett(u) {
    W = window.VibeWerkstatt; const k = W.karte('op-bett'), z = W.zeile(bild('opferstueck'), u.platte ? (u.nr ? u.nr + '  ' : '') + u.name : 'Nichts auf dem Bett', u.platte ? 'Auf dem Bett' + (u.klein ? ' · ' + u.klein : '') : 'Schwarzes Bett', bild('chevron-right'), () => (u.id ? stueck(u.id) : waehle())), t = W.taste('op-k', 'arrow-left-right', '', () => waehle(), 'Anderes auflegen'); k.append(z, t); return k;
  }
  async function anpassen(mid) {
    W = window.VibeWerkstatt; const d = await W.hol('opfer'); if (d.fehler) { W.toast(d.fehler); return; } const o = d.opfer, x = o.liste.find(q => q.aktiv) || (o.liste.filter(q => !q.entwurf).length === 1 ? o.liste.find(q => !q.entwurf) : null);
    if (x) stueck(x.id, { fuer: mid }); else if (o.liste.length) waehle(); else window.VibeBestand.stueck('', 'opferstueck');
  }
  // (from the milling plan of a project: /werkstatt#opfer=<the piece>)
  const m = location.hash.match(/^#opfer=([0-9a-z]{4,40})$/); if (m) { const los = () => (window.VibeWerkstatt && document.querySelector('.wk-tabs *') ? stueck(m[1]) : setTimeout(los, 100)); los(); }
  window.VibeOpfer = { stueck, anpassen, bett, waehle, suchen, hier, nimm };
})();

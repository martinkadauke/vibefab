// vibe-stift.js — circle it and say what is to change. "Einkreisen" under the 3D view: one finger draws on the model as on a photo, the words go into the field below as always.
//   What lies in a circle, or under a line, is looked up in the model itself: which parts (one that lies in it whole goes before one that only passes through) and which spots of them. That, and a picture of the view with the
//   strokes on it, goes to the agent with the words (werkstatt_edit.py, frage: stift). Whole parts circled and a simple wish ("blau", "10 mm höher") are done at once, without the agent.
//   The strokes belong to the view they were drawn in: turned away from, they are gone from the screen but not forgotten, and the next ones make a second picture. While the change is being made they stay on the model, moving,
//   until the new version is there.
//   VibeStift: an(on) · da() are there strokes · senden(words, files) · zustand()
(() => {
  'use strict';
  const m = location.pathname.match(/^\/p\/([0-9a-f]{20})\//); if (!m || window.VibeStift) return;
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; }, css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-stift.css'; document.head.append(css);
  const V = () => window.BoardViewer, NS = 'http://www.w3.org/2000/svg', MAX = 3;
  let an = false, blatt = null, svg = null, leiste = null, strich = null, blicke = [], wartet = 0, taste = [], komp = null; const SCHMAL = matchMedia('(max-width:699px)');          // (blicke: [{ sig, bild, striche: [{ p, kreis, teile, d }] }], one for each way the model was viewed)

  // ---------------- the view: is it still the one that was drawn on?
  const sig = () => { const c = V().cam; return [c.yaw, c.pitch, ...c.target].map(v => (+v).toFixed(3)).join('|'); };
  // the picture grows and shrinks with the view (the keyboard, a longer sentence in the field, two fingers), the strokes with it: where the same places of the space are on the screen now, against where they were when drawn.
  // anker(r): four of them, r apart. mass(view) -> [scale, dx, dy]
  const anker = r => { const t = V().cam.target; return [[0, 0, 0], [r, 0, 0], [0, r, 0], [0, 0, r]].map(d => V().toScreen(t.map((v, i) => v + d[i]))); };
  const mass = b => { const n = anker(b.r), l = q => Math.max(...[1, 2, 3].map(i => (q[i] && q[0] ? Math.hypot(q[i][0] - q[0][0], q[i][1] - q[0][1]) : 0))), k = n[0] && b.anker[0] ? l(n) / Math.max(1e-6, l(b.anker)) : 1; return n[0] && b.anker[0] ? [k, n[0][0] - b.anker[0][0] * k, n[0][1] - b.anker[0][1] * k] : [1, 0, 0]; };
  const blick = () => blicke.find(b => b.sig === sig());
  const alle = () => blicke.flatMap(b => b.striche);

  // ---------------- a stroke becomes what it means
  const weg = p => p.reduce((s, a, i) => s + (i ? Math.hypot(a[0] - p[i - 1][0], a[1] - p[i - 1][1]) : 0), 0);
  const kasten = p => p.reduce((k, a) => [Math.min(k[0], a[0]), Math.min(k[1], a[1]), Math.max(k[2], a[0]), Math.max(k[3], a[1])], [1e9, 1e9, -1e9, -1e9]);
  const innen = (q, p) => { let w = false; for (let i = 0, j = p.length - 1; i < p.length; j = i++) if ((p[i][1] > q[1]) !== (p[j][1] > q[1]) && q[0] < (p[j][0] - p[i][0]) * (q[1] - p[i][1]) / (p[j][1] - p[i][1]) + p[i][0]) w = !w; return w; };
  const pfad = p => 'M' + p.map(a => a[0].toFixed(1) + ' ' + a[1].toFixed(1)).join('L');
  function deute(p) {
    const l = weg(p), k = kasten(p), gross = Math.hypot(k[2] - k[0], k[3] - k[1]), kreis = l > 60 && Math.hypot(p[0][0] - p[p.length - 1][0], p[0][1] - p[p.length - 1][1]) < Math.max(34, l * .24) && (k[2] - k[0]) > 14 && (k[3] - k[1]) > 14;
    // a circle asks for all that lies in it, a line for what lies under it, a dot for the spot
    let q = []; if (kreis) { const n = 17; for (let i = 0; i < n; i++) for (let j = 0; j < n; j++) { const a = [k[0] + (k[2] - k[0]) * (i + .5) / n, k[1] + (k[3] - k[1]) * (j + .5) / n]; if (innen(a, p)) q.push(a); } } else { const n = Math.max(1, Math.min(40, Math.round(l / 6))); for (let i = 0; i <= n; i++) q.push(p[Math.round(i / n * (p.length - 1))]); }
    const wer = V().pickMany(q), z = new Map(); wer.forEach((id, i) => { if (!id) return; if (!z.has(id)) z.set(id, []); z.get(id).push(q[i]); });
    const teile = [...z].map(([id, pkt]) => {
      const b = V().box([id]), ecken = b ? [0, 1, 2, 3, 4, 5, 6, 7].map(i => V().toScreen([0, 1, 2].map(a => (i >> a & 1 ? b.hi : b.lo)[a]))).filter(Boolean) : [], r = ecken.length ? kasten(ecken) : null;
      const mitte = r && [(r[0] + r[2]) / 2, (r[1] + r[3]) / 2], drin = kreis && r ? Math.max(0, Math.min(r[2], k[2]) - Math.max(r[0], k[0])) * Math.max(0, Math.min(r[3], k[3]) - Math.max(r[1], k[1])) / Math.max(1, (r[2] - r[0]) * (r[3] - r[1])) : 0;
      return { id, n: pkt.length, anteil: pkt.length / Math.max(1, wer.filter(Boolean).length), ganz: kreis && drin > .8 && !!mitte && innen(mitte, p), pkt };
    }).sort((a, b) => (b.ganz - a.ganz) || b.n - a.n);
    // the main ones: what lies in it whole; else what fills most of it
    const ganz = teile.filter(t => t.ganz), haupt = (ganz.length ? ganz : teile.filter((t, i) => !i || t.anteil > .3)).slice(0, 12);
    haupt.slice(0, 4).forEach(t => { const s = Math.max(1, Math.floor(t.pkt.length / 30)); t.orte = t.pkt.filter((_, i) => i % s === 0).map(a => { const h = V().raycast(a[0], a[1]); return h && h.id === t.id ? h.point.map(v => Math.round(v * 100) / 100) : null; }).filter(Boolean); });
    haupt.slice(0, 3).forEach(t => { if (!t.ganz) fetch('/p/' + m[1] + '/vibe/edit/topo?part=' + encodeURIComponent(t.id) + '&rev=' + (((window.BOARD || {}).project || {}).revision || '')).catch(() => {}); });          // (its faces are worked out while the user speaks)
    return { p, d: pfad(p) + (kreis ? 'Z' : ''), kreis, punkt: !kreis && gross < 9, teile: haupt.map(({ pkt, n, ...t }) => ({ ...t, anteil: Math.round(t.anteil * 100) / 100, name: V().label(t.id) })), neben: teile.filter(t => !haupt.includes(t) && t.anteil > .06).slice(0, 6).map(t => ({ id: t.id, name: V().label(t.id) })) };
  }

  // ---------------- on the screen
  function mal() {
    if (!svg) return; const b = V() && V().ready && V().ws() === 'design' ? blick() : null, q = d => '<path class="u" d="' + d + '"/><path class="o" d="' + d + '"/>', l = b ? b.striche : [], m = b ? mass(b) : null;
    const h = (l.length ? '<g transform="translate(' + m[1].toFixed(2) + ' ' + m[2].toFixed(2) + ') scale(' + m[0].toFixed(4) + ')">' + l.map(s => q(s.d)).join('') + '</g>' : '') + (strich && strich.length > 1 ? q(pfad(strich)) : ''); if (svg.dataset.h !== h) { svg.dataset.h = h; svg.innerHTML = h; } svg.classList.toggle('wartet', wartet > 0);
  }
  function zeig() {
    if (!leiste) return; const l = alle(), namen = [...new Map(l.flatMap(s => s.teile).map(t => [t.id, t.name])).values()]; leiste.hidden = !an && !l.length || wartet > 0;
    // a wide page: its field stands far away in the chat, so this one has its own, in the place of the sliders
    const breit = !SCHMAL.matches, dock = breit && document.getElementById('vibe-dock'), wohin = dock || document.getElementById('view'); if (leiste.parentNode !== wohin) wohin.append(leiste); leiste.classList.toggle('breit', !!dock);
    if (dock && !komp && window.VibeSchale) komp = window.VibeSchale.composer({ platz: 'Was soll hier anders werden?', merk: 'stift', senden: async (t, ids) => { const r = await senden(t, ids); if (r) window.VibeSchale.neueFassung(r); } });
    const kopf = el('div', 'sf-kopf'); if (leiste.firstChild !== kopf) { [...leiste.children].forEach(c => { if (!komp || c !== komp.box || !dock) c.remove(); }); leiste.prepend(kopf); if (dock && komp && komp.box.parentNode !== leiste) leiste.append(komp.box); }
    const t = el('span', 'sf-wer', l.length ? (namen.length ? namen.slice(0, 2).join(', ') + (namen.length > 2 ? ' und ' + (namen.length - 2) + ' mehr' : '') : 'Freie Stelle') : matchMedia('(pointer:fine)').matches ? 'Kreis etwas auf dem Modell ein' : 'Mal mit dem Finger auf das Modell'); kopf.append(t);
    const k = (i, name, fn) => { const b = el('button', 'sf-t'); b.type = 'button'; b.title = name; b.setAttribute('aria-label', name); b.append(window.VibeIcons.bild(i)); b.onclick = fn; kopf.append(b); }; if (l.length) k('undo-2', 'Letzten Strich weg', zurueck); k('x', 'Einkreisen beenden', () => { leer(); schalte(false); });
    taste.forEach(b => b.setAttribute('aria-pressed', String(an))); document.body.classList.toggle('sf-da', !!l.length); mal();
  }
  function zurueck() { const b = blicke[blicke.length - 1]; if (!b) return; b.striche.pop(); if (!b.striche.length) blicke.pop(); else foto(b); zeig(); }
  function leer() { blicke = []; strich = null; wartet = 0; zeig(); }
  // the picture the user has in front of them, with the strokes: taken at once, since the view may be turned the next moment
  function foto(b) {
    const k = V().canvas, w = k.clientWidth, h = k.clientHeight, s = Math.min(1400 / w, 2), c = el('canvas'); c.width = Math.round(w * s); c.height = Math.round(h * s); const g = c.getContext('2d'); const q = mass(b); g.scale(s, s); g.translate(q[1], q[2]); g.scale(q[0], q[0]); g.lineJoin = g.lineCap = 'round';
    for (const [farbe, breit] of [['#ffffff', 7], ['#e8362a', 3.6]]) { g.strokeStyle = farbe; g.lineWidth = breit; b.striche.forEach(x => g.stroke(new Path2D(x.d))); } b.bild = V().snapshot(c, 1400);
  }

  // ---------------- the finger
  function baue() {
    if (blatt) return; const view = document.getElementById('view'); blatt = el('div', 'sf-blatt'); svg = document.createElementNS(NS, 'svg'); svg.setAttribute('class', 'sf-svg'); leiste = el('div', 'sf-leiste'); leiste.setAttribute('role', 'status'); view.append(svg, blatt, leiste); blatt.hidden = true;
    const ort = e => { const r = V().canvas.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; }; let wer = null;
    blatt.addEventListener('pointerdown', e => { if (e.button > 0) return; e.preventDefault(); e.stopPropagation(); if (wer != null) { strich = null; wer = null; mal(); return; } wer = e.pointerId; try { blatt.setPointerCapture(wer); } catch { /* it is gone already */ } strich = [ort(e)]; if (document.activeElement && document.activeElement !== document.body) document.activeElement.blur(); });
    blatt.addEventListener('pointermove', e => { if (e.pointerId !== wer || !strich) return; const l = e.getCoalescedEvents ? e.getCoalescedEvents() : []; for (const x of l.length ? l : [e]) { const a = ort(x), b = strich[strich.length - 1]; if (Math.hypot(a[0] - b[0], a[1] - b[1]) > 2.5) strich.push(a); } mal(); });
    const los = e => {
      if (e.pointerId !== wer) return; wer = null; const p = strich; strich = null; if (!p || e.type === 'pointercancel') { mal(); return; } if (p.length < 2) p.push([p[0][0] + .5, p[0][1] + .5]);
      const s = deute(p); if (!s.teile.length && !s.kreis) { mal(); return; }          // (a slip beside the model)
      let b = blick(); if (!b) { if (blicke.length >= MAX) blicke.shift(); blicke.push(b = { sig: sig(), r: V().cam.dist * .15, striche: [] }); b.anker = anker(b.r); } const q = mass(b); if (Math.abs(q[0] - 1) > 1e-4 || Math.abs(q[1]) + Math.abs(q[2]) > .05) s.d = pfad(p.map(a => [(a[0] - q[1]) / q[0], (a[1] - q[2]) / q[0]])) + (s.kreis ? 'Z' : ''); b.striche.push(s); foto(b); zeig(); if (navigator.vibrate) navigator.vibrate(8);
    };
    blatt.addEventListener('pointerup', los); blatt.addEventListener('pointercancel', los); V().onFrame(mal);
  }
  function schalte(ja) {
    if (!V() || !V().ready) return; if (ja && V().ws() !== 'design' && V().setWs) V().setWs('design'); baue(); an = ja === undefined ? !an : !!ja; if (an && window.VibeEdit && VibeEdit.state().on) VibeEdit.stop(); if (an && window.VibeBewegung && VibeBewegung.state().on) VibeBewegung.stop();
    if (an) wartet = 0; blatt.hidden = !an; document.body.classList.toggle('sf-an', an); zeig();
  }

  // ---------------- off it goes
  async function senden(text, ids) {
    const T = window.VibeTools, l = alle(), P = (window.BOARD || {}).project || {}; if (!text) throw Error('Sag dazu, was anders werden soll.');
    const ganz = l.every(s => s.teile.length && s.teile.every(t => t.ganz)) ? [...new Set(l.flatMap(s => s.teile.map(t => t.id)))] : null;
    if (ganz && !(ids || []).length) {          // (whole parts and a plain wish: at once)
      const w = T.toast('Moment …', 60000); let r = null; try { r = await T.call('handgriff/sagen', { text, teile: ganz }); } catch { /* then the agent */ } w.remove(); if (r && r.revision) { leer(); schalte(false); return r; }
    }
    const bilder = []; for (const [i, b] of blicke.entries()) { const d = await (await fetch(b.bild)).blob(); bilder.push(await window.VibeSchale.hochladen(new File([d], 'Eingekreist-' + new Date().toTimeString().slice(0, 8).replace(/:/g, '') + '-' + (i + 1) + '.png', { type: 'image/png' }))); }
    await T.call('edit/frage', { text, rev: P.revision || null, dateien: [...bilder, ...(ids || [])], stift: blicke.map((b, i) => ({ bild: bilder[i], striche: b.striche.map(({ kreis, punkt, teile, neben }) => ({ kreis, punkt, teile, neben })) })) });
    T.toast('Der Agent baut es ein'); schalte(false); wartet = Date.now(); if (V().pulse) V().pulse([...new Set(l.flatMap(s => s.teile.map(t => t.id)))]); zeig(); return null;
  }
  let lief = false; document.addEventListener('vibe-lauf', e => { const jetzt = !!(e.detail.pending || e.detail.queued); if (wartet && lief && !jetzt) { leer(); if (V().pulse) V().pulse([]); } lief = jetzt; });          // (over: with a new version the page is drawn anew anyway)
  document.addEventListener('keydown', e => { if (!an || e.target && /INPUT|TEXTAREA/.test(e.target.tagName)) return; if (e.key === 'Escape') { leer(); schalte(false); } else if ((e.ctrlKey || e.metaKey) && e.key === 'z' && alle().length) { e.preventDefault(); zurueck(); } });

  // a wide page has its tools in a column beside the view
  function knopf() {
    const vt = document.getElementById('vt'); if (!vt || !vt.children.length || !window.VibeIcons) return false; if (vt.querySelector('[data-tool="stift"]')) return true;
    const b = el('button', 'ib sf-knopf'); b.type = 'button'; b.dataset.tool = 'stift'; b.title = 'Einkreisen'; b.setAttribute('aria-label', 'Einkreisen'); b.append(window.VibeIcons.bild('lasso')); b.addEventListener('click', e => { e.stopPropagation(); schalte(); }); taste.push(b); b.setAttribute('aria-pressed', 'false');
    const nach = vt.querySelector('[data-tool="edit"]') || vt.querySelector('[data-tool="measure"]'); if (nach) nach.after(b); else vt.append(b); return true;
  }
  let n = 0; const iv = setInterval(() => { if (knopf() || ++n > 60) clearInterval(iv); }, 300);

  window.VibeStift = { an: schalte, taste: b => { taste.push(b); b.setAttribute('aria-pressed', String(an)); }, da: () => !wartet && alle().length > 0, senden, zustand: () => ({ an, wartet: wartet > 0, blicke: blicke.map(b => ({ bild: (b.bild || '').length, striche: b.striche })) }) };
})();

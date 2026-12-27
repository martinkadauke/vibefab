// vibe-platine.js — the circuit board of a project, live
//   sehen      Umriss, Bauteile, Pads, Bahnen, Masseflächen, Bohrungen; während der Agent daran arbeitet, live (alle 2 s)
//   antippen   ein Bauteil (ziehen = verschieben, drehen, andere Seite, festhalten) oder eine Bahn (Breite des Netzes)
//   sonst      neu verlegen, Größe, rückgängig, 3D-Bild, Schaltplan, fräsen oder bestellen
//   Text, Sprache, Bild    gehen mit der Auswahl an den Agenten: das Feld ist das vom Modell (VibeSchale.composer)
// Data: /p/<projekt>/vibe/platine... (werkstatt_platine.py). The board program itself runs only in the sealed box.
(() => {
  'use strict';
  const m = location.pathname.match(/^\/p\/([0-9a-f]{20})\//);
  if (!m) return;
  const pid = m[1], base = '/p/' + pid + '/vibe/';
  const NS = 'http://www.w3.org/2000/svg';
  const token = () => (document.querySelector('meta[name="project-token"]') || {}).content || '';
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const sv = (tag, attrs, parent) => { const n = document.createElementNS(NS, tag); for (const k in attrs || {}) n.setAttribute(k, attrs[k]); if (parent) parent.append(n); return n; };
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-platine.css'; document.head.append(css);
  const fmt = v => (Math.round(v * 10) / 10).toString().replace('.', ',');
  async function call(path, body) {
    const r = await fetch(base + path, body === undefined ? { cache: 'no-store' } :
      { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': token() }, body: JSON.stringify(body) });
    const d = await VibeJson(r);
    if (!r.ok) throw Error(d.error || ('Fehler ' + r.status));
    return d;
  }
  const toast = (t, ms) => window.VibeToast(t, ms), bild = n => window.VibeIcons.bild(n), VS = () => window.VibeSchale;
  const taste = (cls, icon, text, fn, name) => { const b = el('button', cls); b.type = 'button'; if (icon) b.append(bild(icon)); if (text) b.append(el('span', '', text)); if (name) { b.title = name; b.setAttribute('aria-label', name); } b.onclick = fn; return b; };
  const satz = (cls, icon, text) => { const z = el('div', 'pl-satz ' + cls), i = bild(icon); if (icon === 'loader-circle') i.classList.add('vi-dreht'); z.append(i, el('span', '', text)); return z; };

  const S = { open: false, brett: null, daten: null, stand: 0, sel: null, seite: 'beide', view: null, busy: false, poll: 0, last: null, gross: false };
  let root, svg, gWorld, top, badge, live, chips, ops, status, field;

  // ---------------------------------------------------------------- aufbauen
  function build() {
    root = el('div'); root.id = 'vp'; top = el('header', 'vp-top');
    S.pick = el('select', 'vp-pick'); S.pick.setAttribute('aria-label', 'Welche Platine'); S.pick.onchange = () => load(S.pick.value);
    badge = taste('vp-badge', '', '', weicheMenu, 'Fräsen oder bestellen'); live = el('div'); live.setAttribute('role', 'status');
    top.append(taste('vp-x', 'chevron-left', '', close, 'Zurück'), el('b', 'vp-title', 'Platine'), S.pick, badge);
    const stage = el('div', 'vp-stage');
    svg = sv('svg', { class: 'vp-svg' }); stage.append(svg);
    S.liveBox = el('figure', 'vp-livebox'); S.liveBox.hidden = true;          // what the agent is currently viewing, until it saves
    S.liveImg = el('img'); S.liveImg.alt = 'So sieht es der Agent gerade'; S.liveCap = el('figcaption');
    S.liveBox.append(S.liveImg, S.liveCap); S.liveBox.onclick = () => { S.liveAus = S.liveShown; S.liveBox.hidden = true; };
    S.seiten = el('div', 'vp-seiten'); [['beide', 'Beide'], ['oben', 'Oben'], ['unten', 'Unten']].forEach(([w, t]) => { const b = taste('', '', t, () => { S.seite = w; draw(); }); b.dataset.s = w; S.seiten.append(b); });
    const side = el('div', 'vp-side'); side.append(taste('', 'maximize', '', () => fit(), 'Ganz zeigen'), taste('', 'cuboid', '', () => picture('studio', '3D-Bild'), '3D-Bild'), taste('', 'file-text', '', schaltplan, 'Schaltplan'));
    stage.append(S.liveBox, S.seiten, side);
    const dock = el('div', 'vp-dock');
    chips = el('div', 'vp-chips'); ops = el('div', 'vp-ops'); status = el('div', 'vp-status'); S.weg = el('div', 'vp-weg'); S.weg.setAttribute('role', 'status');
    const k = VS().composer({ platz: 'Was soll anders werden?', merk: 'platine', senden: send }); field = k.feld;
    dock.append(chips, ops, status, S.weg, k.box);
    root.append(top, live, stage, dock);
    document.body.append(root);
    pointer(stage); new ResizeObserver(() => { if (S.open && S.daten && !S.frei) fit(); }).observe(stage);          // (whole again when what stands below needs more room, unless the user has moved it manually)
  }

  // ---------------------------------------------------------------- laden und live halten
  async function open() {
    if (S.open) return; if (!root) build();
    root.hidden = false; S.open = true; document.body.classList.add('vp-auf'); S.zu = VS().schicht(weg0);          // (the phone's way back closes this page, not the project)
    await tick(true);
    clearInterval(S.poll); S.poll = setInterval(() => tick(false), 2000);
  }
  function weg0() { S.open = false; S.zu = null; root.hidden = true; document.body.classList.remove('vp-auf'); clearInterval(S.poll); }
  function close() { if (S.zu) S.zu(); else weg0(); }
  function sagt(icon, text, cls) { const n = icon + text; if (S.sagt === n) return; S.sagt = n; live.className = 'vp-live ' + (cls || ''); live.replaceChildren(...(text ? [satz('', icon, text)] : [])); }
  async function tick(first) {
    if (!S.open) return;
    S.n = (S.n || 0) + 1;
    if (!first && !S.agent && S.n % 3) return;          // idle: every 6 s; while the agent is working: every 2 s
    let st; try { st = await call('platine'); } catch (e) { sagt('triangle-alert', e.message, 'warn'); return; }
    S.agent = st.agent;
    const names = st.bretter.map(b => b.name);
    if (names.join() !== S.names) {
      S.names = names.join(); S.pick.replaceChildren(...names.map(n => { const o = el('option', '', n); o.value = n; return o; }));
      S.pick.hidden = names.length < 2;
    }
    const v = (st.verlauf || []).filter(e => e.warum).slice(-1)[0];
    liveBild(st);
    if (!st.kelvin) sagt('triangle-alert', 'Das Platinen-Programm ist aus', 'warn'); else if (st.agent) sagt('loader-circle', (v && v.warum) || 'Der Agent ist dran', 'an'); else if (v) sagt(v.art === 'hand' ? 'hand' : 'check', v.warum); else sagt('', '');
    if (!names.length) { empty(); return; }
    const want = S.brett && names.includes(S.brett) ? S.brett : names[0];
    const b = st.bretter.find(x => x.name === want);
    if (first || want !== S.brett || b.stand !== S.stand) await load(want, !first && want === S.brett);
    if (first) kelvinHinweis();
  }
  function liveBild(st) {
    const L = st.live, b = (st.bretter || []).find(x => x.name === S.brett) || (st.bretter || [])[0];
    const zeigen = L && st.agent && L.datei !== S.liveAus && (!b || L.t > b.stand);          // (only while the agent is at it, and only as long as the board itself is older: the picture used to stay on top permanently and swallowed the next tap)
    S.liveBox.hidden = !zeigen;
    if (!zeigen) return;
    if (S.liveShown !== L.datei) { S.liveImg.src = base + 'platine/live/' + L.datei; S.liveShown = L.datei; }
    S.liveCap.textContent = L.warum || 'So sieht es der Agent gerade';
  }
  function empty() {
    S.daten = null; svg.replaceChildren(); badge.hidden = S.seiten.hidden = true; root.classList.add('leer'); field.placeholder = 'z. B. zwei IR-LEDs';
    chips.replaceChildren(); ops.replaceChildren(); status.replaceChildren(); S.weg.replaceChildren();
  }
  function angaben(l) {          // what the agent sets on the shop's page, in its own words, to be typed off
    const k = el('div', 'vp-best'), g = el('dl'); g.lang = 'en'; g.dataset.enOk = ''; l.forEach(([n, w]) => { const z = el('div'); z.append(el('dt', '', n), el('dd', '', w)); g.append(z); }); k.append(el('b', '', 'Bei PCBWay einstellen'), g, el('span', 'vp-hint', 'Alles andere lass, wie es dort steht.')); return k;
  }
  // ---- the one button under a finished board: to the mill, or the package for the shop (previously only the agent could do this)
  function weg() {
    const d = S.daten, w = d && d.weiche, f = d && d.fertigung; S.weg.replaceChildren(); clearTimeout(S.wuhr); if (!w || !f || S.sel) return;
    const fraesen = w.art === 'fraesen', gross = (icon, text, fn) => { const b = el('button', 'vp-gross'); b.type = 'button'; b.append(window.VibeIcons.bild(icon), el('span', '', text)); b.onclick = fn; return b; };
    if (f.z === 'laeuft') { S.weg.append(satz('vp-lauf', 'loader-circle', f.schritt)); S.wuhr = setTimeout(async () => { const b = S.brett; let n; try { n = await call('platine/fertigung?brett=' + encodeURIComponent(b)); } catch (e) { n = f; } if (S.brett === b && S.daten) { S.daten.fertigung = n; weg(); } }, 1500); return; }
    if (f.z === 'fehler') S.weg.append(satz('warn', 'triangle-alert', f.text));
    if (f.z === 'fertig' && !f.alt && f.art === w.art) {
      if (fraesen) S.weg.append(gross('arrow-right', 'Zum Auftrag', () => { location.href = '/werkstatt#mill=' + encodeURIComponent('#/job?mappe=' + encodeURIComponent(f.mappe)); }));
      else { if ((f.angaben || []).length) S.weg.append(angaben(f.angaben)); S.weg.append(gross('download', 'ZIP laden', () => { const a = el('a'); a.href = base + 'platine/paket?brett=' + encodeURIComponent(S.brett); a.download = ''; document.body.append(a); a.click(); a.remove(); }), gross('external-link', 'PCBWay', () => window.open('https://www.pcbway.com/orderonline.aspx', '_blank', 'noopener'))); } return;
    }
    if ((d.verstoesse || []).length || S.agent) return;          // (what is wrong with it stands above; while the agent is at it, it is not finished)
    S.weg.append(gross(fraesen ? 'fraese' : 'package', fraesen ? 'An die Fräse' : 'Bestellpaket', async () => { try { d.fertigung = await call('platine/fertigung', { brett: S.brett }); } catch (e) { d.fertigung = { z: 'fehler', text: e.message }; } weg(); }));
  }
  async function load(name, keep) {
    let d; try { d = await call('platine/brett?brett=' + encodeURIComponent(name)); } catch (e) { status.replaceChildren(satz('warn', 'triangle-alert', e.message)); return; }
    const neu = name !== S.brett; field.placeholder = 'Was soll anders werden?';
    S.brett = name; S.daten = d; S.stand = d.stand; S.pick.value = name; root.classList.remove('leer'); badge.hidden = false;
    if (S.sel && S.sel.ref && !d.teile.some(t => t.ref === S.sel.ref)) S.sel = null;
    if (S.sel && S.sel.netz) { const b = d.bahnen.filter(x => x.n === S.sel.netz); if (b.length) S.sel.breite = Math.max(...b.map(x => x.w)); else S.sel = null; }
    const w = d.weiche;
    badge.replaceChildren(bild(!w ? 'circle-help' : w.art === 'fraesen' ? 'fraese' : 'package'), el('span', '', !w ? 'Fräsen oder bestellen?' : w.art === 'fraesen' ? 'Selbst fräsen' : 'Bestellen'));
    badge.className = 'vp-badge ' + (w ? w.art : '');
    S.seiten.hidden = new Set([...d.bahnen, ...d.flaechen.filter(f => !f.sperre)].map(x => x.l)).size < 2 && !d.teile.some(t => t.seite === 'B'); if (S.seiten.hidden) S.seite = 'beide';          // (copper on one side only: nothing to choose)
    const key = d.grenzen.join(',');          // new size or first real board: fit the view again, otherwise the previous crop stays
    draw(); if (neu || !keep || !S.view || key !== S.fitKey) { S.fitKey = key; fit(); } panel();
  }

  // ---------------------------------------------------------------- zeichnen (mm, y nach unten wie in KiCad)
  const FARBE = { 'F.Cu': '#d8453b', 'B.Cu': '#3a78d8' };
  function sichtbar(l) { return S.seite === 'beide' || (S.seite === 'oben' ? l === 'F.Cu' : l === 'B.Cu'); }
  function poly(pts) { return pts.map((p, i) => (i ? 'L' : 'M') + p[0] + ' ' + p[1]).join(' '); }
  function draw() {
    const d = S.daten; svg.replaceChildren(); if (!d) return; [...S.seiten.children].forEach(b => b.setAttribute('aria-pressed', String(b.dataset.s === S.seite)));
    gWorld = sv('g', {}, svg);
    const rand = d.rand.slice().sort((a, b) => area(b) - area(a));
    if (rand[0]) sv('path', { d: poly(rand[0]) + ' Z', class: 'vp-fr4' }, gWorld);
    const order = S.seite === 'unten' ? ['F.Cu', 'B.Cu'] : ['B.Cu', 'F.Cu'];
    const selNet = S.sel && S.sel.netz;
    for (const L of order) {
      const g = sv('g', { class: 'vp-layer' + (sichtbar(L) ? '' : ' leise') }, gWorld);
      d.flaechen.filter(f => !f.sperre && f.l === L).forEach(f => sv('path', { d: poly(f.p) + ' Z', fill: FARBE[L], class: 'vp-zone' + (selNet === f.n ? ' sel' : '') }, g));
      d.bahnen.filter(b => b.l === L).forEach(b => sv('path', { d: poly(b.p), stroke: FARBE[L], 'stroke-width': b.w, class: 'vp-track' + (selNet && b.n === selNet ? ' sel' : ''), 'data-net': b.n }, g));
    }
    // a closed area is worth showing where this board has copper at all. On one for the mill the whole upper side is closed: its frame ran as a red line through the board, and nobody could say what it meant
    d.flaechen.filter(f => f.sperre && f.p.length > 2 && d.kupfer.some(l => f.l.split(' ').includes(l) || f.l.includes('*.Cu')) && !deckt(f.p, d.grenzen)).forEach(f => {
      sv('path', { d: poly(f.p) + ' Z', class: 'vp-sperre' }, gWorld); const x = f.p.map(p => p[0]), y = f.p.map(p => p[1]), b = Math.max(...x) - Math.min(...x), t = sv('text', { x: (Math.max(...x) + Math.min(...x)) / 2, y: (Math.max(...y) + Math.min(...y)) / 2, 'font-size': Math.max(.8, Math.min(2.4, b / 8)), class: 'vp-sperrt' }, gWorld); t.textContent = 'Hier kein Kupfer';
    });
    const gs = sv('g', { class: 'vp-silk' }, gWorld);
    d.druck.forEach(s => { if (sichtbar(s.l.startsWith('B') ? 'B.Cu' : 'F.Cu')) sv('path', { d: poly(s.p), class: 'vp-druck' }, gs); });
    for (const t of d.teile) {
      const g = sv('g', { class: 'vp-part' + (S.sel && S.sel.ref === t.ref ? ' sel' : '') + (t.seite === 'B' ? ' unten' : '') + (sichtbar(t.seite === 'B' ? 'B.Cu' : 'F.Cu') ? '' : ' leise'), 'data-ref': t.ref }, gWorld);
      t.g = g;
      const [x1, y1, x2, y2] = t.box;
      sv('rect', { x: x1, y: y1, width: x2 - x1, height: y2 - y1, class: 'vp-box' }, g);
      for (const p of t.pads) {
        const c = p.l.some(l => l === '*.Cu' || l === 'F.Cu' || l === 'B.Cu') ? (p.n_ && selNet === p.n_ ? 'vp-pad sel' : 'vp-pad') : 'vp-pad npth';
        let s;
        if (p.s === 'circle' || (p.s === 'oval' && p.w === p.h)) s = sv('circle', { cx: p.x, cy: p.y, r: p.w / 2, class: c }, g);
        else {
          const rx = p.s === 'oval' ? Math.min(p.w, p.h) / 2 : p.s === 'roundrect' ? Math.min(p.w, p.h) * (p.rr || 0.25) : 0;
          s = sv('rect', { x: p.x - p.w / 2, y: p.y - p.h / 2, width: p.w, height: p.h, rx, class: c, transform: 'rotate(' + (-p.r) + ' ' + p.x + ' ' + p.y + ')' }, g);
        }
        if (p.t === 'np_thru_hole') s.setAttribute('class', 'vp-pad npth');
        if (p.b > 0) sv('circle', { cx: p.x, cy: p.y, r: p.b / 2, class: 'vp-drill' }, g);
      }
      const fs = Math.max(0.7, Math.min(2.2, Math.min(x2 - x1, y2 - y1) * 0.32));
      const tx = sv('text', { x: (x1 + x2) / 2, y: (y1 + y2) / 2 + fs * 0.35, 'font-size': fs, class: 'vp-ref' }, g); tx.textContent = t.ref;
    }
    d.vias.forEach(v => { sv('circle', { cx: v.x, cy: v.y, r: v.d / 2, class: 'vp-via' }, gWorld); sv('circle', { cx: v.x, cy: v.y, r: v.b / 2, class: 'vp-drill' }, gWorld); });
    rand.forEach(r => sv('path', { d: poly(r), class: 'vp-edge' }, gWorld));
    apply();
  }
  const deckt = (p, [x1, y1, x2, y2]) => { const x = p.map(q => q[0]), y = p.map(q => q[1]); return Math.min(...x) <= x1 + .1 && Math.max(...x) >= x2 - .1 && Math.min(...y) <= y1 + .1 && Math.max(...y) >= y2 - .1; };          // (all of the board lies in it)
  function area(p) { let a = 0; for (let i = 0; i < p.length - 1; i++) a += p[i][0] * p[i + 1][1] - p[i + 1][0] * p[i][1]; return Math.abs(a / 2); }
  function fit() {
    if (!S.daten) return;
    const [x1, y1, x2, y2] = S.daten.grenzen, r = svg.getBoundingClientRect();
    S.frei = false; const k = Math.min((r.width - 40) / Math.max(1, x2 - x1), (r.height - 40) / Math.max(1, y2 - y1));
    S.view = { k, x: r.width / 2 - k * (x1 + x2) / 2, y: r.height / 2 - k * (y1 + y2) / 2 }; apply();
  }
  function apply() { if (gWorld && S.view) gWorld.setAttribute('transform', 'translate(' + S.view.x + ' ' + S.view.y + ') scale(' + S.view.k + ')'); }
  function toMm(cx, cy) { const r = svg.getBoundingClientRect(); return [(cx - r.left - S.view.x) / S.view.k, (cy - r.top - S.view.y) / S.view.k]; }

  // ---------------------------------------------------------------- antippen, ziehen, zoomen
  function hit(mm) {
    const d = S.daten; if (!d) return null;
    const teile = d.teile.filter(t => mm[0] >= t.box[0] && mm[0] <= t.box[2] && mm[1] >= t.box[1] && mm[1] <= t.box[3] && sichtbar(t.seite === 'B' ? 'B.Cu' : 'F.Cu'));
    if (teile.length) return { teil: teile.sort((a, b) => (a.box[2] - a.box[0]) * (a.box[3] - a.box[1]) - (b.box[2] - b.box[0]) * (b.box[3] - b.box[1]))[0] };
    let best = null, bd = 1e9; const tol = 8 / S.view.k;
    for (const b of d.bahnen) {
      if (!sichtbar(b.l)) continue;
      for (let i = 0; i < b.p.length - 1; i++) { const dd = segDist(mm, b.p[i], b.p[i + 1]) - b.w / 2; if (dd < bd) { bd = dd; best = b; } }
    }
    return best && bd < tol ? { bahn: best } : null;
  }
  function segDist(p, a, b) { const dx = b[0] - a[0], dy = b[1] - a[1], l = dx * dx + dy * dy || 1e-9; let t = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l; t = Math.max(0, Math.min(1, t)); return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy); }
  function pointer(stage) {
    const pts = new Map(); let drag = null, pan = null, pinch = null;
    stage.addEventListener('wheel', e => { if (!S.view) return; e.preventDefault(); zoomAt(e.clientX, e.clientY, Math.exp(-e.deltaY * 0.0015)); }, { passive: false });
    svg.addEventListener('pointerdown', e => {
      if (!S.daten || !S.view) return;
      svg.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]);
      if (pts.size === 2) { const [a, b] = [...pts.values()]; pinch = { d: Math.hypot(a[0] - b[0], a[1] - b[1]), k: S.view.k }; drag = pan = null; return; }
      const mm = toMm(e.clientX, e.clientY), h = hit(mm);
      if (h && h.teil && S.sel && S.sel.ref === h.teil.ref && !S.busy) drag = { t: h.teil, from: mm, dx: 0, dy: 0, sx: e.clientX, sy: e.clientY };
      else pan = { x: e.clientX, y: e.clientY, vx: S.view.x, vy: S.view.y, moved: false, h };
    });
    svg.addEventListener('pointermove', e => {
      if (!pts.has(e.pointerId)) return; pts.set(e.pointerId, [e.clientX, e.clientY]);
      if (pinch && pts.size === 2) { const [a, b] = [...pts.values()]; const d = Math.hypot(a[0] - b[0], a[1] - b[1]); zoomAt((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, pinch.k * d / pinch.d / S.view.k); return; }
      if (drag) {
        const mm = toMm(e.clientX, e.clientY); drag.dx = snap(mm[0] - drag.from[0]); drag.dy = snap(mm[1] - drag.from[1]);
        drag.t.g.setAttribute('transform', 'translate(' + drag.dx + ' ' + drag.dy + ')'); drag.t.g.classList.add('zieht');
        status.replaceChildren(satz('', 'move', drag.t.ref + ' · ' + fmt(drag.t.x + drag.dx) + ' × ' + fmt(drag.t.y + drag.dy) + ' mm'));
      } else if (pan) {
        const dx = e.clientX - pan.x, dy = e.clientY - pan.y;
        if (Math.hypot(dx, dy) > 4) pan.moved = true;
        if (pan.moved) { S.frei = true; S.view.x = pan.vx + dx; S.view.y = pan.vy + dy; apply(); }
      }
    });
    const up = e => {
      if (!pts.has(e.pointerId)) return; pts.delete(e.pointerId);
      if (pinch) { if (pts.size < 2) pinch = null; return; }
      if (drag) {
        const t = drag.t, dx = drag.dx, dy = drag.dy; drag = null;
        if (Math.hypot(dx, dy) >= 0.25) hand({ was: 'verschieben', ref: t.ref, x: Math.round((t.x + dx) * 1000) / 1000, y: Math.round((t.y + dy) * 1000) / 1000 }, t.ref + ' verschieben');
        else { t.g.removeAttribute('transform'); t.g.classList.remove('zieht'); }
        return;
      }
      if (pan && !pan.moved) select(pan.h, e.shiftKey);
      pan = null;
    };
    svg.addEventListener('pointerup', up); svg.addEventListener('pointercancel', up);
  }
  const snap = v => Math.round(v / 0.25) * 0.25;
  function zoomAt(cx, cy, f) {
    S.frei = true; const r = svg.getBoundingClientRect(), k = Math.max(0.5, Math.min(400, S.view.k * f)), g = k / S.view.k;
    S.view.x = cx - r.left - (cx - r.left - S.view.x) * g; S.view.y = cy - r.top - (cy - r.top - S.view.y) * g; S.view.k = k; apply();
  }
  function select(h, add) {
    S.gross = false; if (!h) S.sel = null;
    else if (h.teil) S.sel = { ref: h.teil.ref };
    else if (h.bahn) S.sel = { netz: h.bahn.n, breite: h.bahn.w };
    draw(); panel();
  }

  // ---------------------------------------------------------------- what can be done with the selection
  const btn = (icon, text, fn, name) => { const b = taste('vp-op', icon, text, fn, name); b.disabled = S.busy; return b; };
  function regler(name, min, max, step, wert, fertig) {          // (whatever is moved is applied as soon as it is released, and "Rückgängig" takes it back)
    const z = el('label', 'vp-slider'), r = el('input'), v = el('b', '', fmt(wert) + ' mm'); r.type = 'range'; r.min = min; r.max = max; r.step = step; r.value = wert; r.disabled = S.busy;
    r.oninput = () => { v.textContent = fmt(+r.value) + ' mm'; }; r.onchange = () => fertig(+r.value); z.append(el('span', '', name), r, v); return z;
  }
  function panel() {
    const d = S.daten; chips.replaceChildren(); ops.replaceChildren(); if (!d) return;
    const w = d.weiche, reihe = el('div', 'vp-reihe');
    if (S.sel && S.sel.ref) {
      const t = d.teile.find(x => x.ref === S.sel.ref);
      if (!t) { S.sel = null; return panel(); }
      chips.append(el('b', '', [t.ref, t.sagt || t.wert].filter(Boolean).join(' · ')), el('span', '', 'Zieh es an seinen Platz'));
      reihe.append(btn('rotate-cw', 'Drehen', () => hand({ was: 'drehen', ref: t.ref, grad: 90 }, t.ref + ' drehen')));
      if (!w || w.art === 'bestellen') reihe.append(btn('arrow-left-right', 'Wenden', () => hand({ was: 'seite', ref: t.ref }, t.ref + ' umdrehen')));
      reihe.append(btn(t.fest ? 'lock-open' : 'lock', t.fest ? 'Lösen' : 'Festhalten', () => hand({ was: 'festhalten', ref: t.ref, an: !t.fest }, t.ref + (t.fest ? ' lösen' : ' festhalten'))));
    } else if (S.sel && S.sel.netz) {
      const min = w ? w.art === 'fraesen' ? 0.6 : 0.25 : 0.2;
      chips.append(el('b', '', 'Leitung ' + S.sel.netz.replace(/^\//, ''))); ops.append(regler('Breite', min, 3, 0.1, Math.max(min, S.sel.breite), mm => hand({ was: 'breite', netz: S.sel.netz, mm }, 'Leitung breiter')));
    } else {
      const n = d.teile.filter(t => t.pads.some(p => p.n_)).length; chips.append(el('b', '', fmt(d.groesse[0]) + ' × ' + fmt(d.groesse[1]) + ' mm'), el('span', '', n + (n === 1 ? ' Teil' : ' Teile')));          // (a hole for a screw is no part)
      const [b, h] = d.groesse, mass = (n, v, i) => regler(n, Math.max(5, Math.round(v * 0.5)), Math.round(v * 1.6) + 5, 0.5, v, q => hand({ was: 'groesse', b: i ? b : q, h: i ? q : h }, 'Neue Größe')); if (S.gross) ops.append(mass('Breite', b, 0), mass('Höhe', h, 1));
      reihe.append(btn('shuffle', 'Neu verlegen', () => hand({ was: 'neu_verlegen' }, 'Neu verlegen'))); const g = btn('ruler', 'Größe', () => { S.gross = !S.gross; panel(); }); g.setAttribute('aria-pressed', String(S.gross)); reihe.append(g);
    }
    if (d.schritte) reihe.append(btn('undo-2', '', () => hand({ was: 'zurueck' }, 'Rückgängig'), 'Rückgängig')); if (d.schritte) reihe.lastChild.classList.add('kurz'); if (reihe.firstChild) ops.append(reihe);
    status.replaceChildren(...[w && w.warnung, ...(d.verstoesse || [])].filter(Boolean).map(t => satz('warn', 'triangle-alert', t)));
    if (S.last) status.append(satz(S.last.ok ? 'gut' : 'warn', S.last.ok ? 'check' : 'triangle-alert', S.last.text)); weg();
  }
  async function hand(req, label) {
    if (S.busy) return; S.busy = true; panel(); status.replaceChildren(satz('', 'loader-circle', label));
    try { S.last = await call('platine/handgriff', Object.assign({ brett: S.brett }, req)); }
    catch (e) { S.last = { ok: false, text: e.message }; }
    S.busy = false; await load(S.brett, true); panel();
  }

  // ---------------------------------------------------------------- an den Agenten, Weiche, Bilder
  async function send(text, dateien) {
    const d = S.daten, aus = [];
    if (d && S.sel && S.sel.ref) { const t = d.teile.find(x => x.ref === S.sel.ref); if (t) aus.push({ ref: t.ref, wert: t.wert, fp: t.fp, x: t.x, y: t.y, seite: t.seite }); }
    if (S.sel && S.sel.netz) aus.push({ netz: S.sel.netz });
    await call('platine/frage', { brett: S.brett || 'platine', text: text || 'Nimm auf, was der Anhang zeigt.', auswahl: aus, dateien }); toast('Der Agent ist dran');
  }
  function weicheMenu() {
    if (!S.daten) return;
    const w = S.daten.weiche || {}, b = VS().blatt('Fräsen oder bestellen?'), l = el('div', 'pl-wahl');
    [['fraesen', 'fraese', 'Selbst fräsen'], ['bestellen', 'package', 'Bestellen'], ['', 'bot', 'Automatisch']].forEach(([v, i, t]) => {
      const an = (w.vorgabe || '') === v, k = taste(an ? 'an' : '', i, t, async () => { b.zu(); if (an) return; try { const r = await call('platine/weiche', { brett: S.brett, vorgabe: v }); toast(r.agent ? 'Der Agent passt sie an' : r.art === 'fraesen' ? 'Passt so zum Fräsen' : 'Passt so zum Bestellen'); if (r.agent) { S.agent = true; tick(true); } else load(S.brett, true); } catch (e) { toast(e.message, 5000); } });
      k.setAttribute('aria-pressed', String(an)); l.append(k);
    });
    b.leib.append(l); if (w.gruende && w.gruende.length) b.leib.append(el('p', 'vp-hint', (w.art === 'fraesen' ? 'Fürs Fräsen spricht: ' : 'Fürs Bestellen spricht: ') + w.gruende.join('; ')));
  }
  // ---- the schematic, taken apart into what stands together (werkstatt_schaltplan.py): one after the other, large enough to read. It had been the picture of a whole empty sheet of paper
  async function schaltplan() {
    if (!S.brett) return;
    const b = VS().blatt('Schaltplan'), wart = satz('', 'loader-circle', 'Wird gezeichnet'); b.leib.append(wart);
    try {
      const l = (await call('platine/plan?brett=' + encodeURIComponent(S.brett))).inseln, g = el('div', 'pl-plan'), platz = b.leib.clientWidth - 8;
      l.forEach(([x, y, w, h, was]) => { const q = el('div', 'pl-insel'), s = sv('svg', { viewBox: [x, y, w, h].join(' '), width: w * Math.min(8, Math.max(5, platz / w)) }); s.innerHTML = was; q.append(s); g.append(q); });          // (was: made on our server out of numbers and escaped words)
      wart.replaceWith(l.length ? g : satz('', 'file-text', 'Noch nichts gezeichnet'));
    } catch (e) { wart.replaceWith(satz('warn', 'triangle-alert', e.message)); }
  }
  async function picture(art, titel) {
    if (!S.brett) return;
    const b = VS().blatt(titel), wart = satz('', 'loader-circle', 'Wird gezeichnet'); b.leib.append(wart);
    try {
      const r = await call('platine/bild', { brett: S.brett, art }), a = el('a'), i = el('img', 'vp-bild'); a.href = i.src = base + 'platine/bild/' + r.bild + '?brett=' + encodeURIComponent(S.brett) + '&t=' + r.stand;
      a.target = '_blank'; a.rel = 'noopener'; a.title = 'Groß ansehen'; i.alt = titel; a.append(i); wart.replaceWith(a);
    } catch (e) { wart.replaceWith(satz('warn', 'triangle-alert', e.message)); }
  }
  async function kelvinHinweis() {
    let k; try { k = await call('kelvin'); } catch (e) { return; }
    const halt = (k.offen || []).filter(o => o.status === 'angehalten');
    if (!halt.length || top.querySelector('.vp-warnbtn')) return;
    const o = halt[0], knopf = taste('vp-warnbtn', 'shield', 'Update prüfen', () => {
      const b = VS().blatt('Platinen-Programm ' + (o.tag || o.version)), r = el('div', 'vp-reihe'), los = (aktion, wort) => async () => { try { await call('kelvin', { aktion, version: o.version }); toast(wort); b.zu(); knopf.remove(); } catch (e) { toast(e.message, 5000); } };
      if (o.grund) b.leib.append(el('p', '', o.grund)); (o.verdacht || []).forEach(v => b.leib.append(satz('warn', 'triangle-alert', v.art + ': …' + v.stelle + '…')));
      if (o.neuer_text) b.leib.append(el('p', 'vp-hint', 'Das bekommt der Agent neu zu lesen:'), el('pre', 'vp-pre', o.neuer_text));
      r.append(taste('vp-op', 'check', 'Freigeben', los('freigeben', 'Freigegeben')), taste('vp-op', 'trash-2', 'Verwerfen', los('verwerfen', 'Verworfen'))); b.leib.append(r);
    });
    top.append(knopf);
  }

  window.VibePlatine = { open, close, state: () => S };
  if (sessionStorage.getItem('vibe-platine-' + pid) === '1') setTimeout(open, 800);
  window.addEventListener('pagehide', () => { try { sessionStorage.setItem('vibe-platine-' + pid, S.open ? '1' : '0'); } catch (e) { /* egal */ } });
})();

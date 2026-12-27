// vibe-edit.js — the 3D editor.
// ✏️ in the tool column (or "Form bearbeiten" in a part's menu, or E): tap the part, then its faces, edges and corners. They light
// up; the bar under the view takes words first (typed or spoken, e.g. "put battlements on this edge"), which go to the agent with the
// exact picked places (werkstatt_edit.frage). Only the quick changes that fit the pick show as buttons: a fillet or chamfer on edges,
// a face pulled out, pushed in, a hole, a shell. Right-click or a long press opens the same as a menu at the pointer.
// review8.js hands its clicks, hovers and menu presses over while its tool is 'edit' (events vibe-edit-*).
(() => {
  'use strict';
  const m = location.pathname.match(/^\/p\/([0-9a-f]{20})\//);
  if (!m) return;
  const pid = m[1], base = '/p/' + pid + '/vibe/', KEY = 'vibe-edit-' + pid;
  const token = () => (document.querySelector('meta[name="project-token"]') || {}).content || '';
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-edit.css'; document.head.append(css);
  const V = () => window.BoardViewer;
  const project = () => (window.BOARD || {}).project || {};
  const toast = (t, ms) => window.VibeToast(t, ms), bild = n => window.VibeIcons.bild(n);
  const fmt = v => (Math.round(v * 10) / 10).toLocaleString('de-DE');

  const S = { on: false, part: null, body: null, topo: null, sel: [], hover: null, loading: false, op: null, pop: false };

  // ---------------- the server
  async function call(path, body) {
    const r = await fetch(base + path, body === undefined ? { cache: 'no-store' } :
      { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': token() }, body: JSON.stringify(body) });
    const d = await VibeJson(r);
    if (!r.ok) throw Error(d.error || ('Fehler ' + r.status));
    return d;
  }

  // ---------------- geometry: the picked point's face, the edges and corners near the pointer on screen
  function closestOnTri(p, a, b, c) {          // (Ericson, Real-Time Collision Detection 5.1.5)
    const sub = (u, v) => [u[0] - v[0], u[1] - v[1], u[2] - v[2]], dot = (u, v) => u[0] * v[0] + u[1] * v[1] + u[2] * v[2];
    const add = (u, v, s) => [u[0] + v[0] * s, u[1] + v[1] * s, u[2] + v[2] * s];
    const ab = sub(b, a), ac = sub(c, a), ap = sub(p, a), d1 = dot(ab, ap), d2 = dot(ac, ap);
    if (d1 <= 0 && d2 <= 0) return a;
    const bp = sub(p, b), d3 = dot(ab, bp), d4 = dot(ac, bp);
    if (d3 >= 0 && d4 <= d3) return b;
    const vc = d1 * d4 - d3 * d2;
    if (vc <= 0 && d1 >= 0 && d3 <= 0) return add(a, ab, d1 / (d1 - d3));
    const cp = sub(p, c), d5 = dot(ab, cp), d6 = dot(ac, cp);
    if (d6 >= 0 && d5 <= d6) return c;
    const vb = d5 * d2 - d1 * d6;
    if (vb <= 0 && d2 >= 0 && d6 <= 0) return add(a, ac, d2 / (d2 - d6));
    const va = d3 * d6 - d5 * d4;
    if (va <= 0 && (d4 - d3) >= 0 && (d5 - d6) >= 0) return add(b, sub(c, b), (d4 - d3) / ((d4 - d3) + (d5 - d6)));
    const den = 1 / (va + vb + vc), v = vb * den, w = vc * den;
    return add(add(a, ab, v), ac, w);
  }
  function faceAt(P) {
    let best = -1, bd = Infinity;
    S.topo.faces.forEach((f, fi) => {
      const T = f.tw, I = f.ti;
      for (let k = 0; k < I.length; k += 3) {
        const a = [T[I[k] * 3], T[I[k] * 3 + 1], T[I[k] * 3 + 2]], b = [T[I[k + 1] * 3], T[I[k + 1] * 3 + 1], T[I[k + 1] * 3 + 2]], c = [T[I[k + 2] * 3], T[I[k + 2] * 3 + 1], T[I[k + 2] * 3 + 2]];
        const q = closestOnTri(P, a, b, c), d = Math.hypot(q[0] - P[0], q[1] - P[1], q[2] - P[2]);
        if (d < bd) { bd = d; best = fi; }
      }
    });
    return best;
  }
  const scr = w => V().bodyToScreen(S.body, w);
  function segDist(p, a, b) {
    const dx = b[0] - a[0], dy = b[1] - a[1], l = dx * dx + dy * dy, t = l ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l)) : 0;
    return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
  }
  function edgeDist(e, p) {
    let best = Infinity, prev = null;
    for (let k = 0; k < e.w.length; k += 3) {
      const s = scr([e.w[k], e.w[k + 1], e.w[k + 2]]);
      if (s && prev) best = Math.min(best, segDist(p, prev, s));
      prev = s;
    }
    return best;
  }
  function entityAt(x, y, touch) {
    const hit = V().raycast(x, y), tol = touch ? 26 : 11, p = [x, y];
    const onPart = hit && hit.id === S.part;
    const fi = onPart ? faceAt(hit.point) : -1;
    const edgeIds = fi >= 0 ? S.topo.faces[fi].edges : S.topo.edges.map((_, i) => i);
    let ve = null, vd = tol * 1.15;
    const seen = new Set();
    edgeIds.forEach(i => S.topo.edges[i].verts.forEach(v => { if (seen.has(v)) return; seen.add(v); const s = scr(S.topo.verts[v].w); const d = s ? Math.hypot(s[0] - x, s[1] - y) : Infinity; if (d < vd) { vd = d; ve = v; } }));
    if (ve !== null) return { k: 'v', i: ve };
    let ee = null, ed = tol;
    edgeIds.forEach(i => { const d = edgeDist(S.topo.edges[i], p); if (d < ed) { ed = d; ee = i; } });
    if (ee !== null) return { k: 'e', i: ee };
    if (fi >= 0) return { k: 'f', i: fi, at: hit.point.map(v => Math.round(v * 1000) / 1000) };
    return hit && hit.id !== S.part ? { other: hit.id } : null;
  }
  const same = (a, b) => a && b && a.k === b.k && a.i === b.i;

  // ---------------- drawing the picks over the view
  let svg = null;
  function overlay() {
    const view = document.getElementById('view');
    if (!svg && view) { svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'); svg.id = 'vx-svg'; view.append(svg); }
    return svg;
  }
  function shape(ent, cls) {
    const t = S.topo;
    if (ent.k === 'f') {
      const f = t.faces[ent.i], T = f.tw, I = f.ti; let d = '';
      for (let k = 0; k < I.length; k += 3) {
        const a = scr([T[I[k] * 3], T[I[k] * 3 + 1], T[I[k] * 3 + 2]]), b = scr([T[I[k + 1] * 3], T[I[k + 1] * 3 + 1], T[I[k + 1] * 3 + 2]]), c = scr([T[I[k + 2] * 3], T[I[k + 2] * 3 + 1], T[I[k + 2] * 3 + 2]]);
        if (a && b && c) d += 'M' + a[0].toFixed(1) + ' ' + a[1].toFixed(1) + 'L' + b[0].toFixed(1) + ' ' + b[1].toFixed(1) + 'L' + c[0].toFixed(1) + ' ' + c[1].toFixed(1) + 'Z';
      }
      return '<path class="' + cls + ' vx-f" d="' + d + '"/>';
    }
    if (ent.k === 'e') {
      const w = t.edges[ent.i].w, pts = [];
      for (let k = 0; k < w.length; k += 3) { const s = scr([w[k], w[k + 1], w[k + 2]]); if (s) pts.push(s[0].toFixed(1) + ',' + s[1].toFixed(1)); }
      return '<polyline class="' + cls + ' vx-e" points="' + pts.join(' ') + '"/>';
    }
    const s = scr(t.verts[ent.i].w);
    return s ? '<circle class="' + cls + ' vx-v" cx="' + s[0].toFixed(1) + '" cy="' + s[1].toFixed(1) + '" r="7"/>' : '';
  }
  function draw() {
    const g = overlay(); if (!g) return;
    if (!S.on || !S.topo || !V() || V().ws() !== 'design') { if (g.innerHTML) g.innerHTML = ''; return; }
    let h = S.sel.map(e => shape(e, 'vx-sel')).join('');
    if (S.hover && !S.sel.some(e => same(e, S.hover))) h += shape(S.hover, 'vx-hov');
    g.innerHTML = h;
  }

  // ---------------- the bar under the view (and, after a right click or a long press, the same as a menu at the pointer)
  let bar = null, komp = null;          // (komp: the field of the model page itself, so words, voice and pictures go the same way everywhere)
  function dock() {
    let d = document.getElementById('vibe-dock');
    const view = document.getElementById('view');
    if (!d && view) { d = el('div'); d.id = 'vibe-dock'; view.append(d); }
    return d;
  }
  const OPS = {
    rundung: ['Rundung', 'Radius', 2, 'Kanten runden', 'e-rundung'], fase: ['Fase', 'Breite', 1, 'Kanten fasen', 'e-fase'],
    extrudieren: ['Herausziehen', 'Höhe', 5, 'Fläche herausziehen', 'arrow-up-from-line'], vertiefen: ['Eindrücken', 'Tiefe', 2, 'Fläche eindrücken', 'arrow-down-to-line'],
    bohrung: ['Bohrung', 'Ø', 3, 'Bohrung an der angetippten Stelle', 'circle-dot'], aushoehlen: ['Aushöhlen', 'Wand', 2, 'Hohl machen, diese Fläche offen', 'e-huelle']
  };
  function ops() {
    if (!S.topo || !S.topo.editable || (project().head && project().revision !== project().head)) return [];
    const faces = S.sel.filter(e => e.k === 'f').map(e => S.topo.faces[e.i]), edges = S.sel.filter(e => e.k === 'e');
    const planar = faces.length === 1 && faces[0].kind === 'PLANE' && faces[0].ln;
    const out = [];
    if (edges.length || (faces.length && !edges.length)) out.push('rundung', 'fase');
    if (planar && !edges.length) out.push('extrudieren', 'vertiefen', 'bohrung');
    if (faces.length && !edges.length) out.push('aushoehlen');
    return S.sel.some(e => e.k === 'v') ? [] : out;
  }
  function chipText(e) {          // -> [sign, words]
    const t = S.topo;
    if (e.k === 'e') { const x = t.edges[e.i]; return [x.kind === 'LINE' ? 'slash' : 'spline', 'Kante ' + (x.kind !== 'LINE' && x.r ? 'R ' + fmt(x.r) + ' · ' : '') + fmt(x.len) + ' mm']; }
    if (e.k === 'f') { const f = t.faces[e.i]; return f.kind === 'PLANE' ? ['rectangle-horizontal', 'Fläche' + (f.size ? ' ' + fmt(f.size[0]) + ' × ' + fmt(f.size[1]) + ' mm' : '')] : ['cylinder', f.r ? 'Rundung R ' + fmt(f.r) : 'Fläche']; }
    return ['circle-dot', 'Ecke'];
  }
  function edgesFor() {          // a fillet or chamfer on picked faces takes their edges
    const set = new Set(S.sel.filter(e => e.k === 'e').map(e => e.i));
    S.sel.filter(e => e.k === 'f').forEach(e => S.topo.faces[e.i].edges.forEach(i => set.add(i)));
    return [...set].map(i => ({ k: 'e', i }));
  }
  async function runOp(kind, value, depth) {
    const sel = (kind === 'rundung' || kind === 'fase') ? edgesFor() : S.sel;
    const wait = toast(OPS[kind][0] + ' …', 60000);
    try {
      const d = await call('edit/op', { part: S.part, rev: project().revision, op: kind, value, depth, sel });
      wait.remove(); toast(d.message, 3000);
      S.sel = []; remember(); setTimeout(() => window.VibeReload ? VibeReload() : location.reload(), 500);
    } catch (e) { wait.remove(); toast(e.message, 6000); }
  }
  async function ask(text, dateien) {
    await call('edit/frage', { part: S.part || '', rev: S.topo ? S.topo.rev : null, sel: S.sel, text: text || 'Nimm auf, was der Anhang zeigt.', dateien });
    toast('Der Agent baut es ein', 3000); S.sel = []; closePop(); renderBar(); draw();
  }
  function renderBar() {
    if (!S.on) { if (bar) { bar.remove(); bar = null; } return; }
    const host = dock(); if (!host) return;
    if (!bar) { bar = el('div', 'vx-bar'); bar.addEventListener('pointerdown', e => e.stopPropagation()); bar.addEventListener('keydown', e => { if (e.key === 'Escape' && S.pop) { e.stopPropagation(); closePop(); } }); }
    if (!komp) komp = window.VibeSchale.composer({ platz: 'Was soll anders werden?', merk: 'bearbeiten', senden: ask });
    if (S.pop) { if (bar.parentNode !== document.body) document.body.append(bar); }
    else if (bar.parentNode !== host) { host.append(bar); bar.style.left = bar.style.top = ''; }
    bar.classList.toggle('vx-pop', S.pop);
    const tippt = document.activeElement === komp.feld; bar.replaceChildren();
    const head = el('div', 'vx-head'), x = el('button', 'vx-x');
    x.type = 'button'; x.title = 'Fertig'; x.setAttribute('aria-label', 'Fertig'); x.append(bild('x')); x.onclick = () => (S.pop ? closePop() : stop());
    head.append(bild('pencil'), el('b', '', S.loading ? 'Liest die Form' : S.topo ? S.topo.name : 'Tipp das Bauteil an'), x);
    bar.append(head); komp.feld.placeholder = S.sel.length ? 'z. B. Burgzinnen' : 'Was soll anders werden?';
    if (S.sel.length) {
      const chips = el('div', 'vx-chips');
      S.sel.forEach((e, n) => { const c = el('button', 'vx-chip'), [i, t] = chipText(e); c.type = 'button'; c.setAttribute('aria-label', t + ' abwählen'); c.append(bild(i), el('span', '', t), bild('x')); c.onclick = () => { S.sel.splice(n, 1); renderBar(); draw(); }; chips.append(c); });
      bar.append(chips);
    } else if (S.topo) bar.append(el('div', 'vx-hint', 'Tipp eine Fläche, Kante oder Ecke an'));
    const alt = project().head && project().revision !== project().head; if (alt) bar.append(el('div', 'vx-hint', 'Das ist eine ältere Version. Ändern geht in der neuesten.'));
    const list = ops();
    if (list.length) {
      const o = el('div', 'vx-ops');
      list.forEach(k => { const b = el('button', 'vx-op' + (S.op === k ? ' on' : '')); b.type = 'button'; b.title = OPS[k][3]; b.append(bild(OPS[k][4]), el('span', '', OPS[k][0])); b.onclick = () => { S.op = S.op === k ? null : k; renderBar(); }; o.append(b); });
      bar.append(o);
      if (S.op && list.includes(S.op)) {
        const [, lab, def] = OPS[S.op], p = el('div', 'vx-param'), n = el('input', 'vx-num'), ok = el('button', 'vx-go'); ok.append(bild('check'));
        n.type = 'number'; n.step = '0.1'; n.min = '0.1'; n.value = def; n.inputMode = 'decimal'; ok.type = 'button'; ok.setAttribute('aria-label', 'Machen');
        p.append(el('span', '', lab), n, el('span', '', 'mm'));
        let dep = null;
        if (S.op === 'bohrung') { dep = el('input', 'vx-num'); dep.type = 'number'; dep.placeholder = 'durch'; dep.step = '0.5'; dep.title = 'Tiefe (leer = durch)'; p.append(el('span', '', 'Tiefe'), dep); }
        p.append(ok);
        const doIt = () => { const v = parseFloat(String(n.value).replace(',', '.')); if (!(v > 0)) { n.focus(); return; } const k = S.op; S.op = null; closePop(); runOp(k, v, dep && dep.value ? parseFloat(dep.value) : undefined); };
        ok.onclick = doIt; n.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); doIt(); } };
        bar.append(p); setTimeout(() => n.select(), 0);
      }
    }
    bar.append(komp.box); if (tippt) komp.feld.focus({ preventScroll: true });
  }
  function openPop(cx, cy) {
    S.pop = true; renderBar();
    const w = bar.offsetWidth, h = bar.offsetHeight;
    bar.style.left = Math.max(6, Math.min(cx + 6, innerWidth - w - 6)) + 'px';
    bar.style.top = Math.max(6, Math.min(cy + 6, innerHeight - h - 6)) + 'px';
    setTimeout(() => bar && komp.feld.focus(), 0);
  }
  function closePop() { if (!S.pop) return; S.pop = false; renderBar(); }
  document.addEventListener('pointerdown', e => { if (S.pop && bar && !bar.contains(e.target)) closePop(); }, true);

  // ---------------- turning it on and off, the part, the picks
  async function load(id, quiet) {
    const p = (V().parts || []).find(q => q.id === id);
    if (!p) return;
    if (p.role === 'reference') { toast('Bezugsobjekte lassen sich nicht bearbeiten.'); return; }
    S.part = id; S.body = p.body; S.topo = null; S.sel = []; S.hover = null; S.op = null; S.loading = true; renderBar();
    if (V().xrayParts) {          // the part solid, the rest ghosts; framed above the bar, or after a reload where the view was
      const c = quiet && V().cam ? { yaw: V().cam.yaw, pitch: V().cam.pitch, dist: V().cam.dist, target: V().cam.target.slice() } : null;
      if (V().xrayOnly) V().xrayOnly([id]); else V().xrayParts([id]);
      if (c) { Object.assign(V().cam, c); V().redraw(); }
      else { V().frame([id]); landed(lift); }
    }
    try { S.topo = await call('edit/topo?part=' + encodeURIComponent(id) + '&rev=' + (project().revision || '')); }
    catch (e) { toast(e.message, 6000); S.part = null; }
    S.loading = false; renderBar(); V().redraw();
  }
  function landed(fn) {          // after the camera's flight (review8.js flies 300 ms, frame by frame)
    let n = 0; const iv = setInterval(() => { if ((V().flying && !V().flying()) || ++n > 40) { clearInterval(iv); setTimeout(fn, 60); } }, 80);
  }
  function lift() {          // the part's middle moves up by half the bar's height, so the bar under the view does not hide it
    const v = V(), c = v.cam, d = document.querySelector('#view #vibe-dock'), h = d ? d.offsetHeight / 2 : 0;          // (a phone: the bar lies under the view, vibe-schale.js)
    if (h < 20) return;
    const t = c.target, s0 = v.toScreen(t); if (!s0) return;
    const J = [0, 1, 2].map(i => { const q = t.slice(); q[i] += 1; const s = v.toScreen(q); return s ? [s[0] - s0[0], s[1] - s0[1]] : [0, 0]; });
    const a = J.reduce((m, j) => [m[0] + j[0] * j[0], m[1] + j[0] * j[1], m[2] + j[1] * j[1]], [0, 0, 0]), det = a[0] * a[2] - a[1] * a[1];
    if (Math.abs(det) < 1e-12) return;
    const y = [-a[1] * h / det, a[0] * h / det];
    for (let i = 0; i < 3; i++) t[i] += J[i][0] * y[0] + J[i][1] * y[1];
    v.redraw();
  }
  function start(id, quiet) {
    if (!V() || !V().ready) return;
    if (V().ws && V().ws() !== 'design' && V().setWs) V().setWs('design');
    if (V().tool() !== 'edit') V().setTool('edit');
    S.on = true; renderBar();
    const pick = id || (V().selection && V().selection().length === 1 ? V().selection()[0] : null);
    if (pick && pick !== S.part) load(pick, quiet); else renderBar();
  }
  function stop() {
    S.on = false; S.part = S.topo = S.hover = null; S.sel = []; S.op = null; S.pop = false;
    if (V() && V().tool() === 'edit') V().setTool('select');
    if (V() && V().xrayOnly) V().xrayOnly(null); else if (V() && V().xrayParts) V().xrayParts(null);
    renderBar(); draw();
  }
  function remember() { try { sessionStorage.setItem(KEY, JSON.stringify({ t: Date.now(), part: S.part })); } catch (e) { /* this view only */ } }
  document.addEventListener('vibe-edit-tool', e => { if (e.detail.on && !S.on) start(); else if (!e.detail.on && S.on) stop(); });
  document.addEventListener('vibe-edit-click', e => {
    const d = e.detail; if (!S.on) return;
    if (!S.part || !S.topo) { const hit = V().raycast(d.x, d.y); if (hit && !S.loading) load(hit.id); return; }
    const ent = entityAt(d.x, d.y, d.touch);
    if (ent && ent.other) { load(ent.other); return; }
    const add = d.add || d.touch;
    if (!ent) { if (!add) S.sel = []; }
    else if (add) { const k = S.sel.findIndex(x => same(x, ent)); if (k >= 0) S.sel.splice(k, 1); else S.sel.push(ent); }
    else S.sel = S.sel.length === 1 && same(S.sel[0], ent) ? [] : [ent];
    S.op = null; closePop(); renderBar(); draw();
  });
  document.addEventListener('vibe-edit-hover', e => {
    if (!S.on || !S.topo) return;
    const ent = entityAt(e.detail.x, e.detail.y, false), h = ent && !ent.other ? ent : null;
    if (!same(h, S.hover) && (h || S.hover)) { S.hover = h; draw(); }
  });
  document.addEventListener('vibe-edit-menu', e => {
    if (!S.on) return;
    const d = e.detail;
    if (S.topo) { const ent = entityAt(d.x, d.y, !!d.hold); if (ent && !ent.other && !S.sel.some(x => same(x, ent))) { S.sel.push(ent); draw(); } }
    else { const hit = V().raycast(d.x, d.y); if (hit) load(hit.id); }
    openPop(d.clientX, d.clientY);
  });
  document.addEventListener('keydown', e => {
    const t = e.target && e.target.tagName;
    if (t === 'INPUT' || t === 'TEXTAREA' || t === 'SELECT' || (e.target && e.target.isContentEditable) || e.metaKey || e.ctrlKey || e.altKey) return;
    if ((e.key === 'e' || e.key === 'E') && V() && V().ready && V().ws() === 'design') { e.preventDefault(); S.on ? stop() : start(); }
    else if (e.key === 'Escape' && S.on) { if (S.pop) closePop(); else if (S.sel.length) { S.sel = []; renderBar(); draw(); } else stop(); }
  });

  window.VibeEdit = {
    can: p => !!p && p.role !== 'reference',
    start: id => start(id), stop, remember,
    state: () => ({ on: S.on, part: S.part, sel: S.sel.slice(), faces: S.topo ? S.topo.faces.length : 0, edges: S.topo ? S.topo.edges.length : 0 }),
    pick: (k, i) => { if (S.topo) { S.sel.push({ k, i }); renderBar(); draw(); } }
  };

  function mountButton() {
    const vt = document.getElementById('vt');
    if (!vt || !vt.children.length) return false;
    if (vt.querySelector('[data-tool="edit"]')) return true;
    const b = el('button', 'ib vx-tool'); b.type = 'button'; b.dataset.tool = 'edit'; b.title = 'Form bearbeiten · E'; b.setAttribute('aria-label', 'Form bearbeiten'); b.setAttribute('aria-pressed', 'false');
    b.append(bild('pencil'));
    b.addEventListener('click', e => { if (S.on) { e.stopPropagation(); stop(); } });
    const after = vt.querySelector('[data-tool="measure"]');
    if (after) after.after(b); else vt.append(b);
    return true;
  }
  function ready() {
    mountButton();
    V().onFrame(draw);
    let r = null; try { r = JSON.parse(sessionStorage.getItem(KEY) || 'null'); sessionStorage.removeItem(KEY); } catch (e) { r = null; }
    if (r && Date.now() - r.t < 120000) setTimeout(() => start(r.part, true), 700);
  }
  if (window.BoardViewer && BoardViewer.ready) ready(); else document.addEventListener('board-viewer-ready', ready, { once: true });
  let n = 0; const iv = setInterval(() => { if (mountButton() || ++n > 40) clearInterval(iv); }, 250);
})();

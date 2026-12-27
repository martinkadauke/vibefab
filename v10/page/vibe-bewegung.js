// vibe-bewegung.js — 🖐 Bewegen: moving parts with gears, the right motion, dragged with the mouse.
// 🖐 in the tool column: grab a moving part with the mouse or a finger and drag it. It turns or slides about its joint;
// everything coupled to it follows with the right ratio (gears, racks, belts, lead screws); it stops at the joint's end stops and where a
// part would run into another one. The joints and couplings come from the CAD agent (werkstatt_bewegung.py, tool `bewegung`).
// The parts' frames reach the viewer through BoardViewer.bewegung (review8.js partM). Off again (✕, Esc), the CAD shows as built.
(() => {
  'use strict';
  const m = location.pathname.match(/^\/p\/([0-9a-f]{20})\//);
  if (!m) return;
  const pid = m[1], base = '/p/' + pid + '/vibe/';
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-bewegung.css'; document.head.append(css);
  const V = () => window.BoardViewer;
  const project = () => (window.BOARD || {}).project || {};
  const D = Math.PI / 180;

  // ---------------- 4x4 matrices, column-major like review8.js
  const ident = () => { const M = new Float32Array(16); M[0] = M[5] = M[10] = M[15] = 1; return M; };
  function mul(a, b) { const o = new Float32Array(16); for (let i = 0; i < 4; i++) for (let j = 0; j < 4; j++) { let s = 0; for (let k = 0; k < 4; k++) s += a[k * 4 + j] * b[i * 4 + k]; o[i * 4 + j] = s; } return o; }
  function rotAxis(p, u, ang) {
    const l = Math.hypot(u[0], u[1], u[2]) || 1, x = u[0] / l, y = u[1] / l, z = u[2] / l, a = ang * D, c = Math.cos(a), s = Math.sin(a), t = 1 - c;
    const R = [c + x * x * t, x * y * t - z * s, x * z * t + y * s, y * x * t + z * s, c + y * y * t, y * z * t - x * s, z * x * t - y * s, z * y * t + x * s, c + z * z * t];
    const M = new Float32Array(16);
    M[0] = R[0]; M[1] = R[3]; M[2] = R[6]; M[4] = R[1]; M[5] = R[4]; M[6] = R[7]; M[8] = R[2]; M[9] = R[5]; M[10] = R[8]; M[15] = 1;
    M[12] = p[0] - (R[0] * p[0] + R[1] * p[1] + R[2] * p[2]); M[13] = p[1] - (R[3] * p[0] + R[4] * p[1] + R[5] * p[2]); M[14] = p[2] - (R[6] * p[0] + R[7] * p[1] + R[8] * p[2]);
    return M;
  }
  const trans = (x, y, z) => { const M = ident(); M[12] = x; M[13] = y; M[14] = z; return M; };
  const xfP = (M, p) => [M[0] * p[0] + M[4] * p[1] + M[8] * p[2] + M[12], M[1] * p[0] + M[5] * p[1] + M[9] * p[2] + M[13], M[2] * p[0] + M[6] * p[1] + M[10] * p[2] + M[14]];
  const xfV = (M, v) => [M[0] * v[0] + M[4] * v[1] + M[8] * v[2], M[1] * v[0] + M[5] * v[1] + M[9] * v[2], M[2] * v[0] + M[6] * v[1] + M[10] * v[2]];
  function inv(M) {          // a rigid frame: R^T, -R^T t
    const o = new Float32Array(16);
    for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) o[j * 4 + i] = M[i * 4 + j];
    for (let i = 0; i < 3; i++) o[12 + i] = -(o[i] * M[12] + o[4 + i] * M[13] + o[8 + i] * M[14]);
    o[15] = 1; return o;
  }
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], add = (a, b, s) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s];
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

  const S = { data: null, rev: null, on: false, by: {}, grp: {}, t: {}, part: {}, drag: null, ptrs: new Set(), msg: '', bvh: {}, paare: {}, built: {}, hoverAt: 0 };

  // ---------------- the joints: groups (a coupled train is one movement), the parts each one moves, their frames
  function vorbereiten(data) {
    S.data = data; S.by = {}; S.grp = {}; S.t = {}; S.part = {}; S.paare = {}; S.built = {};
    (data.gelenke || []).forEach(g => { S.by[g.id] = g; });
    const von = {}; (data.kopplungen || []).forEach(c => { von[c.nach] = c; });
    const tiefe = id => { let n = 0, k = S.by[id].auf; while (k && S.by[k] && n < 20) { n++; k = S.by[k].auf; } return n; };
    for (const g of data.gelenke || []) {          // its train's first joint and how far it moves for one unit of that one
      let k = g.id, f = 1, n = 0;
      while (von[k] && n++ < 20) { f *= von[k].faktor; k = von[k].von; }
      g.wurzel = k; g.f = f; g.tiefe = tiefe(g.id);
      (S.grp[k] = S.grp[k] || []).push(g);
      if (!(k in S.t)) S.t[k] = 0;
      for (const id of g.alle || []) (S.part[id] = S.part[id] || []).push(g);
    }
    for (const id in S.part) S.part[id].sort((a, b) => a.tiefe - b.tiefe);
    for (const k in S.grp) {          // the train's travel: every member within its end stops
      let lo = -Infinity, hi = Infinity;
      for (const g of S.grp[k]) {
        if (g.min == null && g.max == null) continue;
        const a = g.min == null ? (g.f > 0 ? -Infinity : Infinity) : (g.min - g.start) / g.f, b = g.max == null ? (g.f > 0 ? Infinity : -Infinity) : (g.max - g.start) / g.f;
        lo = Math.max(lo, Math.min(a, b)); hi = Math.min(hi, Math.max(a, b));
      }
      S.grp[k].lo = lo; S.grp[k].hi = hi;
    }
  }
  const wert = (g, t) => g.start + g.f * (t || S.t)[g.wurzel];
  function lokal(g, t) {
    const v = wert(g, t) - g.start;
    return g.art === 'dreh' ? rotAxis(g.punkt, g.achse, v) : trans(g.achse[0] * v, g.achse[1] * v, g.achse[2] * v);
  }
  function rahmen(t) {          // id -> its movement in the assembly frame (the joints it rides on applied after its own)
    const out = {}, L = {};
    for (const id in S.part) {
      let M = null;
      for (const g of S.part[id]) { const l = L[g.id] || (L[g.id] = lokal(g, t)); M = M ? mul(M, l) : l; }
      out[id] = M;
    }
    return out;
  }
  function kette(g, t) {          // the frame g's own axis rides in: the joints under it
    const list = []; let k = g.auf;
    while (k && S.by[k] && list.length < 20) { list.unshift(S.by[k]); k = S.by[k].auf; }
    let M = ident(); list.forEach(h => { M = mul(M, lokal(h, t)); }); return M;
  }
  function welt(id, R) {          // the part's frame in the view
    const p = byId(id); if (!p) return null;
    const B = (V().poseB() || {})[p.body] || ident(), A = R && R[id];
    return mul(B, p.inst ? (A ? mul(A, p.inst) : p.inst) : (A || ident()));
  }
  let IDX = null;
  function byId(id) { if (!IDX) { IDX = {}; (V().parts || []).forEach(p => { IDX[p.id] = p; }); } return IDX[id]; }

  // ---------------- running into each other: each part's triangles in a box tree, two trees against each other
  function baum(id) {
    if (id in S.bvh) return S.bvh[id];
    const me = V().partMesh && V().partMesh(id, true);
    if (!me || !me.nt) return (S.bvh[id] = null);
    const nt = me.nt, P = me.pos, I = me.idx, T = new Float32Array(nt * 9), C = new Float32Array(nt * 3), ord = new Int32Array(nt);
    for (let t = 0; t < nt; t++) {
      for (let k = 0; k < 3; k++) { const v = I[3 * t + k] * 3; T[9 * t + 3 * k] = P[v]; T[9 * t + 3 * k + 1] = P[v + 1]; T[9 * t + 3 * k + 2] = P[v + 2]; }
      for (let a = 0; a < 3; a++) C[3 * t + a] = (T[9 * t + a] + T[9 * t + 3 + a] + T[9 * t + 6 + a]) / 3;
      ord[t] = t;
    }
    function knoten(a, n) {
      const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity], cl = [Infinity, Infinity, Infinity], ch = [-Infinity, -Infinity, -Infinity];
      for (let i = a; i < a + n; i++) {
        const t = ord[i];
        for (let k = 0; k < 9; k++) { const x = T[9 * t + k], j = k % 3; if (x < lo[j]) lo[j] = x; if (x > hi[j]) hi[j] = x; }
        for (let j = 0; j < 3; j++) { const c = C[3 * t + j]; if (c < cl[j]) cl[j] = c; if (c > ch[j]) ch[j] = c; }
      }
      const nd = { c: [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2], e: [(hi[0] - lo[0]) / 2, (hi[1] - lo[1]) / 2, (hi[2] - lo[2]) / 2], a, n };
      if (n > 6) {
        const ax = [0, 1, 2].reduce((b, j) => (ch[j] - cl[j] > ch[b] - cl[b] ? j : b), 0);
        const part = Array.from(ord.subarray(a, a + n)).sort((p, q) => C[3 * p + ax] - C[3 * q + ax]);
        ord.set(part, a);
        const h = n >> 1; nd.l = knoten(a, h); nd.r = knoten(a + h, n - h);
      }
      return nd;
    }
    return (S.bvh[id] = { T, ord, root: knoten(0, nt) });
  }
  const EPS = 1e-4;
  function strecke(T, i, j, U, o) {          // the edge T[i]-T[j] through the inside of triangle U[o..o+9] (Möller-Trumbore); touching at an end does not count
    const px = T[i], py = T[i + 1], pz = T[i + 2], dx = T[j] - px, dy = T[j + 1] - py, dz = T[j + 2] - pz, ax = U[o], ay = U[o + 1], az = U[o + 2];
    const e1x = U[o + 3] - ax, e1y = U[o + 4] - ay, e1z = U[o + 5] - az, e2x = U[o + 6] - ax, e2y = U[o + 7] - ay, e2z = U[o + 8] - az;
    const hx = dy * e2z - dz * e2y, hy = dz * e2x - dx * e2z, hz = dx * e2y - dy * e2x, det = e1x * hx + e1y * hy + e1z * hz;
    if (det > -1e-12 && det < 1e-12) return false;
    const f = 1 / det, sx = px - ax, sy = py - ay, sz = pz - az, u = f * (sx * hx + sy * hy + sz * hz);
    if (u < EPS || u > 1 - EPS) return false;
    const qx = sy * e1z - sz * e1y, qy = sz * e1x - sx * e1z, qz = sx * e1y - sy * e1x, v = f * (dx * qx + dy * qy + dz * qz);
    if (v < EPS || u + v > 1 - EPS) return false;
    const t = f * (e2x * qx + e2y * qy + e2z * qz);
    return t > EPS && t < 1 - EPS;
  }
  function seite(A, a, B, b) {          // all of B's corners strictly on one side of A's plane
    const ax = A[a], ay = A[a + 1], az = A[a + 2], e1x = A[a + 3] - ax, e1y = A[a + 4] - ay, e1z = A[a + 5] - az, e2x = A[a + 6] - ax, e2y = A[a + 7] - ay, e2z = A[a + 8] - az;
    const nx = e1y * e2z - e1z * e2y, ny = e1z * e2x - e1x * e2z, nz = e1x * e2y - e1y * e2x, k = 1e-9 * (Math.abs(nx) + Math.abs(ny) + Math.abs(nz));
    const d0 = nx * (B[b] - ax) + ny * (B[b + 1] - ay) + nz * (B[b + 2] - az), d1 = nx * (B[b + 3] - ax) + ny * (B[b + 4] - ay) + nz * (B[b + 5] - az), d2 = nx * (B[b + 6] - ax) + ny * (B[b + 7] - ay) + nz * (B[b + 8] - az);
    return (d0 > k && d1 > k && d2 > k) || (d0 < -k && d1 < -k && d2 < -k);
  }
  function dreieck(A, a, B, b) {          // triangles A[a..a+9] and B[b..b+9] cut each other
    if (seite(A, a, B, b) || seite(B, b, A, a)) return false;
    return strecke(A, a, a + 3, B, b) || strecke(A, a + 3, a + 6, B, b) || strecke(A, a + 6, a, B, b) ||
      strecke(B, b, b + 3, A, a) || strecke(B, b + 3, b + 6, A, a) || strecke(B, b + 6, b, A, a);
  }
  function schneiden(ta, tb, M) {          // M: b's frame into a's
    const R0 = Math.abs(M[0]), R1 = Math.abs(M[1]), R2 = Math.abs(M[2]), R3 = Math.abs(M[4]), R4 = Math.abs(M[5]), R5 = Math.abs(M[6]), R6 = Math.abs(M[8]), R7 = Math.abs(M[9]), R8 = Math.abs(M[10]);
    const stapel = [ta.root, tb.root], fertig = new Map();
    let arbeit = 0;
    while (stapel.length) {
      const nb = stapel.pop(), na = stapel.pop(), c = nb.c, e = nb.e;
      const cx = M[0] * c[0] + M[4] * c[1] + M[8] * c[2] + M[12], cy = M[1] * c[0] + M[5] * c[1] + M[9] * c[2] + M[13], cz = M[2] * c[0] + M[6] * c[1] + M[10] * c[2] + M[14];
      if (Math.abs(cx - na.c[0]) > R0 * e[0] + R3 * e[1] + R6 * e[2] + na.e[0] || Math.abs(cy - na.c[1]) > R1 * e[0] + R4 * e[1] + R7 * e[2] + na.e[1] ||
          Math.abs(cz - na.c[2]) > R2 * e[0] + R5 * e[1] + R8 * e[2] + na.e[2]) continue;
      if (!na.l && !nb.l) {
        let B = fertig.get(nb);
        if (!B) {          // b's leaf in a's frame, once per check
          B = new Float64Array(nb.n * 9);
          for (let i = 0; i < nb.n; i++) {
            const s0 = tb.ord[nb.a + i] * 9;
            for (let k = 0; k < 9; k += 3) { const x = tb.T[s0 + k], y = tb.T[s0 + k + 1], z = tb.T[s0 + k + 2];
              B[9 * i + k] = M[0] * x + M[4] * y + M[8] * z + M[12]; B[9 * i + k + 1] = M[1] * x + M[5] * y + M[9] * z + M[13]; B[9 * i + k + 2] = M[2] * x + M[6] * y + M[10] * z + M[14]; }
          }
          fertig.set(nb, B);
        }
        for (let j = na.a; j < na.a + na.n; j++) { const s0 = ta.ord[j] * 9; for (let i = 0; i < nb.n; i++) if (dreieck(ta.T, s0, B, 9 * i)) return true; }
        if ((arbeit += na.n * nb.n) > 4e6) return false;          // (a runaway pair: let it pass rather than freeze the page)
        continue;
      }
      if (!nb.l || (na.l && na.n >= nb.n)) stapel.push(na.l, nb, na.r, nb); else stapel.push(na, nb.l, na, nb.r);
    }
    return false;
  }
  const DREHER = {};
  function dreher(g, id) {          // turns about its own middle and is round about it (a gear, the turntable, a hub): it always fills the same room
    const key = g.id + '|' + id;
    if (key in DREHER) return DREHER[key];
    let ja = false;
    const me = g.art === 'dreh' && V().partMesh && V().partMesh(id, true);
    if (me && me.pos.length) {
      const W = welt(id, {}), a = g.achse, u = nrm(Math.abs(a[0]) < 0.9 ? cross(a, [1, 0, 0]) : cross(a, [0, 1, 0])), w = cross(a, u), F = new Float64Array(36);
      let rmax = 0;
      for (let k = 0; k < me.pos.length; k += 3) {
        const d = sub(xfP(W, [me.pos[k], me.pos[k + 1], me.pos[k + 2]]), g.punkt), x = dot(d, u), y = dot(d, w), r = Math.hypot(x, y);
        const f = Math.min(35, Math.floor((Math.atan2(y, x) + Math.PI) / (2 * Math.PI) * 36));
        if (r > F[f]) F[f] = r; if (r > rmax) rmax = r;
      }
      ja = rmax > 0 && Array.prototype.every.call(F, r => r >= rmax - Math.max(3, 0.1 * rmax));
    }
    return (DREHER[key] = ja);
  }
  const nrm = v => { const l = Math.hypot(v[0], v[1], v[2]) || 1; return [v[0] / l, v[1] / l, v[2] / l]; };
  function gekoppelt(a, b) {          // gears in mesh, a rack and its pinion …: by design they touch
    const ga = S.part[a], gb = S.part[b]; if (!ga || !gb) return false;
    const ja = ga[ga.length - 1].id, jb = gb[gb.length - 1].id;
    return (S.data.kopplungen || []).some(c => (c.von === ja && c.nach === jb) || (c.von === jb && c.nach === ja));
  }
  const biegsam = id => { const p = byId(id); return !!p && (p.bom === 'wiring' || /kabel|cable|wire|draht|litze|leitung|schlauch/i.test(id + ' ' + (p.name || ''))); };          // a cable bends along
  function kugel(id) {          // the part's box as built (assembly frame): centre and radius
    const b = baum(id); if (!b) return null;
    return { c: xfP(welt(id, {}), b.root.c), r: Math.hypot(b.root.e[0], b.root.e[1], b.root.e[2]) };
  }
  function erreichbar(a, b) {          // can a (turning about its only joint) reach b at all? Its swept ring against b's ball
    const ga = S.part[a]; if (!ga || ga.length !== 1 || ga[0].art !== 'dreh' || S.part[b]) return true;
    const g = ga[0], ta = baum(a), kb = kugel(b); if (!ta || !kb) return true;
    const W = welt(a, {}), c = ta.root.c, e = ta.root.e;
    let rmax = 0, h0 = Infinity, h1 = -Infinity;
    for (let i = 0; i < 8; i++) {
      const d = sub(xfP(W, [c[0] + (i & 1 ? e[0] : -e[0]), c[1] + (i & 2 ? e[1] : -e[1]), c[2] + (i & 4 ? e[2] : -e[2])]), g.punkt), h = dot(d, g.achse);
      rmax = Math.max(rmax, Math.sqrt(Math.max(0, dot(d, d) - h * h))); h0 = Math.min(h0, h); h1 = Math.max(h1, h);
    }
    const d = sub(kb.c, g.punkt), h = dot(d, g.achse), rc = Math.sqrt(Math.max(0, dot(d, d) - h * h));
    return !(h + kb.r < h0 - 1 || h - kb.r > h1 + 1 || rc - kb.r > rmax + 1);
  }
  function paare(wurzel) {          // the pairs this train's movement can run into each other
    if (S.paare[wurzel]) return S.paare[wurzel];
    const bewegt = new Set(); S.grp[wurzel].forEach(g => (g.alle || []).forEach(id => bewegt.add(id)));
    const versteckt = new Set(V().hidden ? V().hidden() : []);
    const alle = (V().parts || []).filter(p => p.g && !versteckt.has(p.id)).map(p => p.id);
    const sig = id => (S.part[id] || []).map(g => g.id).join(',');
    const out = [];
    for (const a of bewegt) {
      if (versteckt.has(a) || !byId(a)) continue;
      for (const b of alle) {
        if (b === a || (bewegt.has(b) && b < a) || sig(a) === sig(b) || gekoppelt(a, b) || biegsam(a) || biegsam(b) || !erreichbar(a, b) || !erreichbar(b, a)) continue;
        if (!bewegt.has(b) && S.part[a].length === 1 && dreher(S.part[a][0], a)) continue;          // a round part turning in place cannot newly run into what stands still
        out.push([a, b]);
      }
    }
    return (S.paare[wurzel] = out);
  }
  function stoss(wurzel, t) {          // the first pair that cuts at the train's value t: [a, b] or null
    const R = rahmen(t), R0 = {};
    for (const [a, b] of paare(wurzel)) {
      const key = a + '|' + b;
      if (S.built[key] === undefined) {          // touching in the CAD as built: on purpose (a shaft in its bore), never counted
        const ta = baum(a), tb = baum(b);
        S.built[key] = !ta || !tb || schneiden(ta, tb, mul(inv(welt(a, R0)), welt(b, R0)));
      }
      if (S.built[key]) continue;
      if (schneiden(S.bvh[a], S.bvh[b], mul(inv(welt(a, R)), welt(b, R)))) return [a, b];
    }
    return null;
  }

  // ---------------- dragging
  function zeigen() { const R = rahmen(); V().bewegung(R); if (window.VibeKabel) VibeKabel.folgen(R); }          // (the cables bend along: vibe-kabel.js)
  function schritt(wurzel) {          // the train's largest step that moves no point of its parts more than ~0.8 mm: a part cannot jump through another (round parts turning in place do not count)
    const G = S.grp[wurzel];
    if (G.schritt) return G.schritt;
    let best = Infinity;
    for (const g of G) {
      let r = 0;
      for (const id of g.alle || []) {
        const b = baum(id); if (!b || dreher(g, id)) continue;
        const W = welt(id, {}), c = b.root.c, e = b.root.e;
        for (let i = 0; i < 8; i++) {
          const w = xfP(W, [c[0] + (i & 1 ? e[0] : -e[0]), c[1] + (i & 2 ? e[1] : -e[1]), c[2] + (i & 4 ? e[2] : -e[2])]);
          if (g.art === 'dreh') { const d = sub(w, g.punkt), a = dot(d, g.achse); r = Math.max(r, Math.sqrt(Math.max(0, dot(d, d) - a * a))); }
        }
      }
      if (g.art === 'dreh' && !r) continue;
      best = Math.min(best, (g.art === 'dreh' ? 0.8 / r / D : 0.8) / Math.abs(g.f));
    }
    return (G.schritt = best > 0 ? best : Infinity);
  }
  function setzen(wurzel, ziel, budget) {          // move the train towards ziel along the way: as far as its end stops and the other parts let it
    const G = S.grp[wurzel], von = S.t[wurzel];
    let t = Math.max(G.lo, Math.min(G.hi, ziel)), grund = t !== ziel ? 'anschlag' : '';
    if (t !== von) {
      const probe = Object.assign({}, S.t), n = Math.max(1, Math.min(720, Math.ceil(Math.abs(t - von) / schritt(wurzel))));
      let gut = von, hit = null, eile = false;
      const t0 = performance.now();
      for (let i = 1; i <= n && !hit; i++) {
        if (budget && performance.now() - t0 > budget) { eile = true; break; }          // (a heavy model: the rest of the way with the next pointer move)
        const w = von + (t - von) * i / n; probe[wurzel] = w;
        hit = stoss(wurzel, probe);
        if (!hit) { gut = w; continue; }
        let schlecht = w;          // the contact: halve the step until it is clear
        for (let k = 0; k < 8; k++) { const mitte = (gut + schlecht) / 2; probe[wurzel] = mitte; const h = stoss(wurzel, probe); if (h) { schlecht = mitte; hit = h; } else gut = mitte; }
      }
      if (eile) { t = gut; grund = ''; }
      if (hit) {
        t = gut; grund = 'stoss'; S.stoss = hit;
        V().pulse(hit, { [hit[0]]: [0.95, 0.3, 0.2], [hit[1]]: [0.95, 0.3, 0.2] });
        clearTimeout(S.pulseT); S.pulseT = setTimeout(() => V().pulse([]), 700);
      }
      S.t[wurzel] = t; zeigen();
    }
    if (grund) { S.grund = grund; S.grundT = Date.now(); }
    return grund;
  }
  function zug(e) {
    const d = S.drag, g = d.g, p = byId(d.id), cv = V().canvas, r = cv.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top, dx = x - d.x, dy = y - d.y;
    d.x = x; d.y = y;
    if (!dx && !dy) return;
    const R = rahmen(), W = welt(d.id, R), gp = xfP(W, d.lp), B = (V().poseB() || {})[p.body] || ident(), K = mul(B, kette(g));
    const achse = xfV(K, g.achse);
    let dv = 0;
    const s0 = V().toScreen(gp);
    if (g.art === 'dreh') {
      const P = xfP(K, g.punkt), tan = cross(achse, sub(gp, P)), s1 = V().toScreen(add(gp, tan, D)), sP = V().toScreen(P);
      const st = s0 && s1 ? [s1[0] - s0[0], s1[1] - s0[1]] : [0, 0], n2 = st[0] * st[0] + st[1] * st[1];
      if (n2 > 0.25) dv = (dx * st[0] + dy * st[1]) / n2;
      else if (sP && s0) {          // grabbed near the axis: the angle round it on the screen
        const u = Math.abs(achse[0]) < 0.9 ? cross(achse, [1, 0, 0]) : cross(achse, [0, 1, 0]), q = add(P, u, 20), sq = V().toScreen(q), sq1 = V().toScreen(add(q, cross(achse, sub(q, P)), D));
        if (sq && sq1) {
          const sinn = Math.sign((sq[0] - sP[0]) * (sq1[1] - sq[1]) - (sq[1] - sP[1]) * (sq1[0] - sq[0]));
          const a0 = Math.atan2(y - dy - sP[1], x - dx - sP[0]), a1 = Math.atan2(y - sP[1], x - sP[0]);
          let da = a1 - a0; if (da > Math.PI) da -= 2 * Math.PI; if (da < -Math.PI) da += 2 * Math.PI;
          dv = sinn * da / D;
        }
      }
      dv = Math.max(-30, Math.min(30, dv));
    } else {
      const s1 = V().toScreen(add(gp, achse, 1)), st = s0 && s1 ? [s1[0] - s0[0], s1[1] - s0[1]] : [0, 0], n2 = st[0] * st[0] + st[1] * st[1];
      if (n2 > 0.04) dv = (dx * st[0] + dy * st[1]) / n2;
    }
    if (!dv) return;
    setzen(g.wurzel, S.t[g.wurzel] + dv / g.f, 45);
    leiste();
  }

  // ---------------- the bar: what moves, its values, ↺ and ✕
  let bar = null;
  const fmt = (g, v) => g.art === 'dreh' ? (Math.abs(v) >= 720 ? (Math.round(v / 36) / 10).toLocaleString('de-DE') + ' Umdr.' : Math.round(v) + '°') : (Math.round(v * 10) / 10).toLocaleString('de-DE') + ' mm';
  function leiste() {
    const view = document.getElementById('view');
    if (!S.on) { if (bar) bar.remove(); bar = null; return; }
    if (!bar) { bar = el('div', 'vb-bar'); (view || document.body).append(bar); }
    bar.textContent = '';
    const kopf = el('div', 'vb-kopf'), x = el('button', 'vb-x', '✕'); x.type = 'button'; x.title = 'Bewegen beenden'; x.onclick = stop;
    const zur = el('button', 'vb-x', '↺'); zur.type = 'button'; zur.title = 'Alles wie gebaut'; zur.onclick = () => { for (const k in S.t) S.t[k] = 0; zeigen(); S.grund = ''; leiste(); };
    const g = S.drag ? S.drag.g : S.zuletzt;
    let text = '🖐 Teil anfassen und ziehen';
    if (g) { const l = S.grp[g.wurzel], n = matchMedia('(max-width:699px)').matches ? 2 : 4, z = [g, ...l.filter(h => h !== g).reverse()].slice(0, n); text = '🖐 ' + z.map(h => h.name + ' ' + fmt(h, wert(h))).join(' · '); }          // (what is held comes first, then the end of the train: a long train does not fit a phone)
    kopf.append(el('b', '', text), zur, x); bar.append(kopf);
    bar.append(el('div', 'vb-hint kabel')); kabelHinweis();
    if (S.grund && Date.now() - S.grundT < 1500) {
      bar.append(el('div', 'vb-hint ' + S.grund, S.grund === 'stoss' && S.stoss ? '💥 stößt an ' + [V().label(S.stoss[0]), V().label(S.stoss[1])].join(' / ') : '⛔ Anschlag'));
      clearTimeout(S.leisteT); S.leisteT = setTimeout(leiste, 1600);
    }
  }

  function kabelHinweis() {          // (the cable's own line: updated while it settles, without redrawing the bar's buttons)
    const h = bar && bar.querySelector('.vb-hint.kabel'); if (!h) return;
    const t = window.VibeKabel ? VibeKabel.meldung() : '';
    if (h.textContent !== t) h.textContent = t;
    h.hidden = !t;
  }
  // ---------------- on and off; the pointer goes to the joint while a moving part is held, else the view orbits as always
  async function laden() {
    const rev = project().revision;
    if (S.data && S.rev === rev) return S.data;
    const r = await fetch(base + 'bewegung' + (rev ? '?rev=' + rev : ''), { cache: 'no-store' });
    const d = await VibeJson(r);
    if (!r.ok) throw Error(d.error || ('Fehler ' + r.status));
    S.rev = rev; IDX = null; S.bvh = {}; vorbereiten(d); return d;
  }
  async function start() {
    if (!V() || !V().ready) return;
    try { await laden(); } catch (e) { return; }
    if (!(S.data.gelenke || []).length) return;
    if (window.VibeEdit && VibeEdit.state().on) VibeEdit.stop();
    if (V().tool && V().tool() !== 'select') V().setTool('select');
    S.on = true; S.grund = ''; S.zuletzt = null;
    if (window.VibeKabel) VibeKabel.start(S.data.kabel || [], kabelHinweis);
    knopf(); leiste(); zeigen();
  }
  function stop() {
    S.on = false; S.drag = null; if (window.VibeKabel) VibeKabel.zurueck(); if (V()) { V().bewegung(null); V().hover([]); } document.body.classList.remove('vb-greifen', 'vb-zieht'); knopf(); leiste();
  }
  function knopf() {
    document.querySelectorAll('.vb-tool,.vb-fab').forEach(b => { b.setAttribute('aria-pressed', String(S.on)); b.classList.toggle('on', S.on); });
  }
  function greifbar(e) {
    const cv = V() && V().canvas; if (!S.on || !cv || e.target !== cv) return null;
    const r = cv.getBoundingClientRect(), hit = V().raycast(e.clientX - r.left, e.clientY - r.top);
    if (!hit || !S.part[hit.id]) return null;
    const list = S.part[hit.id];
    return { id: hit.id, lp: hit.point, g: list[list.length - 1], x: e.clientX - r.left, y: e.clientY - r.top };
  }
  addEventListener('pointerdown', e => {
    if (e.pointerType === 'mouse') S.ptrs.clear();
    S.ptrs.add(e.pointerId);
    if (!S.on || S.ptrs.size > 1 || e.button !== 0) { if (S.drag) { S.drag = null; document.body.classList.remove('vb-zieht'); } return; }
    const d = greifbar(e); if (!d) return;
    e.preventDefault(); e.stopImmediatePropagation();
    S.drag = d; S.drag.ptr = e.pointerId; S.zuletzt = d.g; document.body.classList.add('vb-zieht');
    V().hover(S.grp[d.g.wurzel].reduce((a, g) => a.concat(g.alle), []));
    leiste();
  }, true);
  addEventListener('pointermove', e => {
    if (S.drag && e.pointerId === S.drag.ptr) { e.preventDefault(); e.stopImmediatePropagation(); zug(e); return; }
    if (!S.on || S.drag || e.pointerType !== 'mouse' || Date.now() - S.hoverAt < 80) return;
    S.hoverAt = Date.now();
    const d = greifbar(e); document.body.classList.toggle('vb-greifen', !!d);
    V().hover(d ? S.grp[d.g.wurzel].reduce((a, g) => a.concat(g.alle), []) : []);
  }, true);
  const los = e => {
    S.ptrs.delete(e.pointerId);
    if (S.drag && e.pointerId === S.drag.ptr) { e.preventDefault(); e.stopImmediatePropagation(); S.drag = null; document.body.classList.remove('vb-zieht'); V().hover([]); leiste(); }
  };
  addEventListener('pointerup', los, true);
  addEventListener('pointercancel', los, true);
  addEventListener('keydown', e => { if (e.key === 'Escape' && S.on) stop(); });

  window.VibeBewegung = {
    start, stop, state: () => ({ on: S.on, gelenke: S.data ? (S.data.gelenke || []).map(g => ({ id: g.id, wert: wert(g) })) : [], stoss: S.stoss || null, grund: S.grund || '' }),
    setze: (id, v) => { const g = S.by[id]; if (!g) return null; S.zuletzt = g; const grund = setzen(g.wurzel, (v - g.start) / g.f); leiste(); return { grund, wert: wert(g) }; }          // (checks: move one joint as a drag would)
  };

  function mountButton() {
    const vt = document.getElementById('vt');
    if (!vt || !vt.children.length) return false;
    if (vt.querySelector('.vb-tool')) return true;
    const b = el('button', 'ib vb-tool'); b.type = 'button'; b.title = 'Zieh ein Teil mit dem Finger'; b.setAttribute('aria-label', 'Bewegen'); b.setAttribute('aria-pressed', 'false');
    b.append(el('span', 'vb-ico', '🖐'));
    b.addEventListener('click', e => { e.stopPropagation(); S.on ? stop() : start(); });
    const after = vt.querySelector('[data-tool="edit"]') || vt.querySelector('[data-tool="measure"]');
    if (after) after.after(b); else vt.append(b);
    return true;
  }
  function mountFab() {          // a round 🖐 in the view, phone only (CSS): the phone hides the tool column, so the hand tool would be hard to find
    const view = document.getElementById('view');
    if (!view || view.querySelector('.vb-fab')) return;
    const b = el('button', 'vb-fab', '🖐'); b.type = 'button'; b.title = 'Zieh ein Teil mit dem Finger'; b.setAttribute('aria-label', 'Bewegen'); b.setAttribute('aria-pressed', String(S.on));
    b.addEventListener('click', e => { e.stopPropagation(); S.on ? stop() : start(); });
    view.append(b);
  }
  async function montieren() {          // once the view is up and the project has moving parts: 🖐 in the tool column and the MECHANICS header
    if (!V() || !V().ready) return false;
    try { await laden(); } catch (e) { return true; }
    if (!(S.data.gelenke || []).length) return true;
    mountFab();
    return mountButton();
  }
  let n = 0, busy = false;
  const iv = setInterval(() => { if (busy) return; busy = true; montieren().then(ok => { busy = false; if (ok || ++n > 60) clearInterval(iv); }); }, 400);
  document.addEventListener('vibe-edit-tool', e => { if (e.detail && e.detail.on && S.on) stop(); });
})();

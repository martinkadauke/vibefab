// vibe-kabel.js — a cable bends along while the owner drags the moving parts (🖐, vibe-bewegung.js), so it follows when parts turn.
// The cable's centre line from the CAD (werkstatt_bewegung.kabel: its sweep path, diameter, smallest bend radius) becomes a chain of particles
// 3 mm apart, simulated with position based dynamics (XPBD with small steps: Müller et al. 2007, Macklin et al. 2019; the method is published
// openly): it keeps its length, resists bending tighter than its bend radius, hangs under gravity where it is free, both plugs stay in their
// parts, inside a part (its channel) it moves with that part, and where it runs free between parts it hangs and swings. The cable's own mesh follows its new centre line
// (each vertex keeps its place in the cable's cross-section), through BoardViewer.geometrie / setGeometrie (review8.js).
// What it cannot do is reported: bent tighter than its bend radius, or too short (it would have to stretch: no slack to move).
(() => {
  'use strict';
  const V = () => window.BoardViewer;
  const H = 3, SUB = 8, ITER = 12, G = -9810;          // particle spacing (mm), substeps and iterations per frame, gravity (mm/s², -Z)
  const K = { kabel: [], cb: null, raf: 0, R: {}, ruhig: 0 };

  // ---------------- small vector helpers on Float64Array triples
  const get = (A, i) => [A[3 * i], A[3 * i + 1], A[3 * i + 2]];
  const set3 = (A, i, v) => { A[3 * i] = v[0]; A[3 * i + 1] = v[1]; A[3 * i + 2] = v[2]; };
  const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]], add = (a, b, s) => [a[0] + b[0] * s, a[1] + b[1] * s, a[2] + b[2] * s];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2], len = a => Math.hypot(a[0], a[1], a[2]);
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const nrm = a => { const l = len(a) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
  const xfP = (M, p) => [M[0] * p[0] + M[4] * p[1] + M[8] * p[2] + M[12], M[1] * p[0] + M[5] * p[1] + M[9] * p[2] + M[13], M[2] * p[0] + M[6] * p[1] + M[10] * p[2] + M[14]];
  const xfV = (M, v) => [M[0] * v[0] + M[4] * v[1] + M[8] * v[2], M[1] * v[0] + M[5] * v[1] + M[9] * v[2], M[2] * v[0] + M[6] * v[1] + M[10] * v[2]];
  function inv(M) { const o = new Float64Array(16); for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) o[j * 4 + i] = M[i * 4 + j]; for (let i = 0; i < 3; i++) o[12 + i] = -(o[i] * M[12] + o[4 + i] * M[13] + o[8 + i] * M[14]); o[15] = 1; return o; }
  const IDENT = new Float64Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
  function rotate(v, axis, ang) { const k = nrm(axis), c = Math.cos(ang), s = Math.sin(ang), kv = cross(k, v), kd = dot(k, v); return [v[0] * c + kv[0] * s + k[0] * kd * (1 - c), v[1] * c + kv[1] * s + k[1] * kd * (1 - c), v[2] * c + kv[2] * s + k[2] * kd * (1 - c)]; }

  // ---------------- the centre line: the CAD path with its corners rounded to the bend radius, then a particle every H mm
  function mittellinie(pfad, r) {
    const pts = [pfad[0]];
    for (let i = 1; i < pfad.length - 1; i++) {
      const p = pfad[i], a = nrm(sub(p, pfad[i - 1])), b = nrm(sub(pfad[i + 1], p)), phi = Math.acos(Math.max(-1, Math.min(1, dot(a, b))));
      const t = Math.min(r * Math.tan(phi / 2), len(sub(p, pfad[i - 1])) / 2, len(sub(pfad[i + 1], p)) / 2);
      if (phi < 1e-3 || t < 1e-3) { pts.push(p); continue; }
      const A = add(p, a, -t), rr = t / Math.tan(phi / 2), inn = nrm(sub(b, [a[0] * dot(a, b), a[1] * dot(a, b), a[2] * dot(a, b)])), C = add(A, inn, rr), ax = cross(a, b), m = Math.max(2, Math.ceil(phi / (6 * Math.PI / 180)));
      for (let k = 0; k <= m; k++) pts.push(add(C, rotate(sub(A, C), ax, phi * k / m), 1));          // (a true arc of the bend radius, as the CAD sweeps it)
    }
    pts.push(pfad[pfad.length - 1]);
    const out = [pts[0]]; let rest = H;
    for (let i = 1; i < pts.length; i++) {
      let a = pts[i - 1]; const b = pts[i]; let L = len(sub(b, a));
      while (L >= rest) { const p = add(a, sub(b, a), rest / L); out.push(p); a = p; L = len(sub(b, a)); rest = H; }
      rest -= L;
    }
    if (len(sub(out[out.length - 1], pts[pts.length - 1])) > 0.3 * H) out.push(pts[pts.length - 1]);
    return out;
  }
  function rahmen(X, n, N0) {          // the frames along a chain (segment tangents, normals by parallel transport from N0)
    const T = [], N = [];
    for (let j = 0; j < n - 1; j++) T.push(nrm(sub(get(X, j + 1), get(X, j))));
    let nn = N0 || nrm(cross(T[0], Math.abs(T[0][2]) < 0.9 ? [0, 0, 1] : [1, 0, 0]));
    nn = nrm(sub(nn, [T[0][0] * dot(nn, T[0]), T[0][1] * dot(nn, T[0]), T[0][2] * dot(nn, T[0])]));
    N.push(nn);
    for (let j = 1; j < n - 1; j++) {
      const b = cross(T[j - 1], T[j]), s = len(b);
      if (s < 1e-9) N.push(N[j - 1]); else N.push(nrm(rotate(N[j - 1], b, Math.atan2(s, dot(T[j - 1], T[j])))));
    }
    return { T, N };
  }

  function naechster(p, a, b, c) {          // the closest point of a triangle to p (Ericson, Real-Time Collision Detection 5.1.5)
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
    if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0) return add(b, sub(c, b), (d4 - d3) / ((d4 - d3) + (d5 - d6)));
    const den = 1 / (va + vb + vc);
    return add(add(a, ab, vb * den), ac, vc * den);
  }
  function abstand(b, x, unter) {          // the distance from x to the part's surface (stops looking once below 0.3 mm)
    let best = unter;
    for (let t = 0; t < b.nt && best > 0.3; t++) {
      const i0 = 3 * b.idx[3 * t], i1 = 3 * b.idx[3 * t + 1], i2 = 3 * b.idx[3 * t + 2], P = b.pos;
      const A = [P[i0], P[i0 + 1], P[i0 + 2]], B = [P[i1], P[i1 + 1], P[i1 + 2]], C = [P[i2], P[i2 + 1], P[i2 + 2]];
      if (Math.min(A[0], B[0], C[0]) > x[0] + best || Math.max(A[0], B[0], C[0]) < x[0] - best || Math.min(A[1], B[1], C[1]) > x[1] + best ||
          Math.max(A[1], B[1], C[1]) < x[1] - best || Math.min(A[2], B[2], C[2]) > x[2] + best || Math.max(A[2], B[2], C[2]) < x[2] - best) continue;
      const d = len(sub(x, naechster(x, A, B, C))); if (d < best) best = d;
    }
    return best;
  }
  // ---------------- one cable: its particles, which part carries each, its mesh tied to the centre line
  function vorbereiten(k) {
    const geo = V().geometrie && V().geometrie(k.teil), p = (V().parts || []).find(q => q.id === k.teil);
    if (!geo || !p || p.inst) return null;          // (a cable placed with a frame of its own: not yet)
    const line = mittellinie(k.pfad, Math.max(k.biegeradius || 0, k.d));
    const n = line.length, X0 = new Float64Array(3 * n);
    line.forEach((q, i) => set3(X0, i, q));
    // the parts round it, as built: each particle belongs to the smallest box it lies in (none: it hangs free)
    const boxes = [];
    for (const q of V().parts || []) {
      if (q.id === k.teil || !q.g) continue;
      const m = V().partMesh(q.id); if (!m) continue;
      const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
      for (let i = 0; i < m.pos.length; i += 3) for (let j = 0; j < 3; j++) { const v = m.pos[i + j]; if (v < lo[j]) lo[j] = v; if (v > hi[j]) hi[j] = v; }
      boxes.push({ id: q.id, lo, hi, pos: m.pos, idx: m.idx, nt: m.nt });
    }
    // held by a part only where the cable touches it or runs
    // in its channel: its surface within the cable's radius and a little more; else it hangs free. (The bounding box alone mistook a cable loop beside the support for being in the support.) The plugs always belong to their part
    const traeger = new Array(n).fill(null), nah = k.d / 2 + 1.2, rand = k.d + 2;
    for (let i = 0; i < n; i++) {
      const x = get(X0, i); let best = null, bd = Infinity;
      for (const b of boxes) {
        if (![0, 1, 2].every(j => x[j] >= b.lo[j] - rand && x[j] <= b.hi[j] + rand)) continue;
        const d = abstand(b, x, bd); if (d < bd) { bd = d; best = b; }
      }
      traeger[i] = best && (bd <= nah || i === 0 || i === n - 1) ? best.id : null;
    }
    // the mesh: each vertex (and edge point) as a place on a segment of the centre line and its offset in that segment's frame
    const F0 = rahmen(X0, n), q = geo.q;
    function binden(P, nP) {
      const cnt = P.length / 3, seg = new Int32Array(cnt), w = new Float32Array(cnt * 4), wn = nP ? new Float32Array(cnt * 3) : null;
      let hint = 0;
      for (let v = 0; v < cnt; v++) {
        const x = [P[3 * v] * q, P[3 * v + 1] * q, P[3 * v + 2] * q];
        let bj = 0, bu = 0, bd = Infinity;
        const scan = (j) => { const a = get(X0, j), d = sub(get(X0, j + 1), a), L2 = dot(d, d) || 1e-12, u = Math.max(0, Math.min(1, dot(sub(x, a), d) / L2)), c = add(a, d, u), dd = dot(sub(x, c), sub(x, c)); if (dd < bd) { bd = dd; bj = j; bu = u; } };
        for (let j = Math.max(0, hint - 12); j < Math.min(n - 1, hint + 12); j++) scan(j);
        if (bd > (k.d * 3) * (k.d * 3)) for (let j = 0; j < n - 1; j++) scan(j);          // (far from the last one: look along all of it)
        hint = bj;
        const T = F0.T[bj], N = F0.N[bj], B = cross(T, N), c = add(get(X0, bj), sub(get(X0, bj + 1), get(X0, bj)), bu), o = sub(x, c);
        seg[v] = bj; w[4 * v] = bu; w[4 * v + 1] = dot(o, T); w[4 * v + 2] = dot(o, N); w[4 * v + 3] = dot(o, B);
        if (wn) { const m0 = [nP[3 * v] / 127, nP[3 * v + 1] / 127, nP[3 * v + 2] / 127]; wn[3 * v] = dot(m0, T); wn[3 * v + 1] = dot(m0, N); wn[3 * v + 2] = dot(m0, B); }
      }
      return { seg, w, wn };
    }
    const orig = { pos: geo.pos.slice(), nrm: geo.nrm ? geo.nrm.slice() : null, lp: geo.lp ? geo.lp.slice() : null };
    const L = new Float64Array(n - 1); for (let i = 0; i < n - 1; i++) L[i] = len(sub(get(X0, i + 1), get(X0, i)));
    const rmin = Math.max(k.biegeradius || 0, k.d * 0.5), rbau = new Float64Array(n).fill(Infinity);
    for (let i = 1; i < n - 1; i++) rbau[i] = biegung(X0, i);          // (as built: a bend the CAD itself has is no alarm)
    const hmax = new Float64Array(n);          // how far each particle may stand off its neighbours' line: its bend radius, or the bend it was built with
    for (let i = 1; i < n - 1; i++) hmax[i] = (2 / 3) * H * Math.sin(Math.max(H / rmin, H / rbau[i]) / 2);
    return {
      k, n, X0, X: X0.slice(), Xa: X0.slice(), Vel: new Float64Array(3 * n), traeger, frei: traeger.map((t, i) => !t && i > 0 && i < n - 1), L, q, orig, F0,
      haut: binden(orig.pos, orig.nrm), kanten: orig.lp ? binden(orig.lp, null) : null,
      rmin, rbau, hmax, verformt: false
    };
  }

  // ---------------- the simulation
  const M = id => K.R[id] || IDENT;
  function halten(c) {          // every particle in a part goes with it (the plugs too); a free one stays where it is
    const X = c.X, X0 = c.X0, Ms = {};
    for (let i = 0; i < c.n; i++) {
      if (c.frei[i]) continue;
      const id = c.traeger[i], E = id ? (Ms[id] || (Ms[id] = M(id))) : IDENT, x = X0[3 * i], y = X0[3 * i + 1], z = X0[3 * i + 2];
      X[3 * i] = E[0] * x + E[4] * y + E[8] * z + E[12]; X[3 * i + 1] = E[1] * x + E[5] * y + E[9] * z + E[13]; X[3 * i + 2] = E[2] * x + E[6] * y + E[10] * z + E[14];
    }
  }
  function paar(c, i, j, ziel, nurDruck, k) {          // particles i and j to distance ziel (a free one moves, a held one does not)
    const X = c.X, wa = c.frei[i] ? 1 : 0, wb = c.frei[j] ? 1 : 0; if (!wa && !wb) return;
    const dx = X[3 * j] - X[3 * i], dy = X[3 * j + 1] - X[3 * i + 1], dz = X[3 * j + 2] - X[3 * i + 2], l = Math.hypot(dx, dy, dz) || 1e-9;
    if (nurDruck && l >= ziel) return;
    const f = k * (l - ziel) / (l * (wa + wb));
    X[3 * i] += wa * f * dx; X[3 * i + 1] += wa * f * dy; X[3 * i + 2] += wa * f * dz;
    X[3 * j] -= wb * f * dx; X[3 * j + 1] -= wb * f * dy; X[3 * j + 2] -= wb * f * dz;
  }
  function biegen(c, i) {          // (Kelager et al. 2010, triangle bending) the middle particle no farther from the three's centre than its bend allows
    const X = c.X, a = 3 * (i - 1), m = 3 * i, b = 3 * (i + 1), w0 = c.frei[i - 1] ? 1 : 0, w1 = c.frei[i] ? 1 : 0, w2 = c.frei[i + 1] ? 1 : 0, S = w0 + 4 * w1 + w2;
    if (!S) return;
    const vx = X[m] - (X[a] + X[m] + X[b]) / 3, vy = X[m + 1] - (X[a + 1] + X[m + 1] + X[b + 1]) / 3, vz = X[m + 2] - (X[a + 2] + X[m + 2] + X[b + 2]) / 3, L = Math.hypot(vx, vy, vz);
    const C = L - c.hmax[i]; if (C <= 0) return;
    const f = C / (L * S);
    X[a] += 3 * w0 * f * vx; X[a + 1] += 3 * w0 * f * vy; X[a + 2] += 3 * w0 * f * vz;
    X[m] -= 6 * w1 * f * vx; X[m + 1] -= 6 * w1 * f * vy; X[m + 2] -= 6 * w1 * f * vz;
    X[b] += 3 * w2 * f * vx; X[b + 1] += 3 * w2 * f * vy; X[b + 2] += 3 * w2 * f * vz;
  }
  function schritt(c, dt) {
    const n = c.n, X = c.X, Xa = c.Xa, Vel = c.Vel;
    if (!c.nfrei) return 0;
    Xa.set(X);
    for (let i = 0; i < n; i++) if (c.frei[i]) { Vel[3 * i + 2] += G * dt; for (let j = 0; j < 3; j++) X[3 * i + j] += Vel[3 * i + j] * dt; }
    for (let it = 0; it < ITER; it++) {
      for (const i of c.kette) {
        if (i < n - 1) paar(c, i, i + 1, c.L[i], false, 1);          // it keeps its length
        if (i > 0 && i < n - 1) biegen(c, i);          // it does not bend tighter than its bend radius (a stiff cable)
      }
    }
    let vmax = 0;
    for (let i = 0; i < n; i++) if (c.frei[i]) for (let j = 0; j < 3; j++) { const v = (X[3 * i + j] - Xa[3 * i + j]) / dt * 0.985; Vel[3 * i + j] = v; vmax = Math.max(vmax, Math.abs(v)); }
    return vmax;
  }

  // ---------------- the mesh along the new centre line
  function verformen(c) {
    const n = c.n, X = c.X, N0 = xfV(M(c.traeger[0]), c.F0.N[0]), F = rahmen(X, n, N0), q = c.q, FB = c.FB || (c.FB = new Float64Array(9 * n));
    for (let j = 0; j < n - 1; j++) { const T = F.T[j], N = F.N[j]; FB[9 * j] = T[0]; FB[9 * j + 1] = T[1]; FB[9 * j + 2] = T[2]; FB[9 * j + 3] = N[0]; FB[9 * j + 4] = N[1]; FB[9 * j + 5] = N[2];
      FB[9 * j + 6] = T[1] * N[2] - T[2] * N[1]; FB[9 * j + 7] = T[2] * N[0] - T[0] * N[2]; FB[9 * j + 8] = T[0] * N[1] - T[1] * N[0]; }
    function setzen(bind, out, outN) {
      const cnt = bind.seg.length, w = bind.w, wn = bind.wn;
      for (let v = 0; v < cnt; v++) {
        const j = bind.seg[v], u = w[4 * v], ot = w[4 * v + 1], on = w[4 * v + 2], ob = w[4 * v + 3], f = 9 * j;
        for (let d = 0; d < 3; d++) {
          const x = X[3 * j + d] + (X[3 * j + 3 + d] - X[3 * j + d]) * u + FB[f + d] * ot + FB[f + 3 + d] * on + FB[f + 6 + d] * ob, r = Math.round(x / q);
          out[3 * v + d] = r > 32767 ? 32767 : r < -32767 ? -32767 : r;
          if (outN) { const m = Math.round(127 * (FB[f + d] * wn[3 * v] + FB[f + 3 + d] * wn[3 * v + 1] + FB[f + 6 + d] * wn[3 * v + 2])); outN[3 * v + d] = m > 127 ? 127 : m < -127 ? -127 : m; }
        }
      }
    }
    const pos = c.bufP || (c.bufP = new Int16Array(c.orig.pos.length)), nr = c.orig.nrm ? (c.bufN || (c.bufN = new Int8Array(c.orig.nrm.length))) : null;
    setzen(c.haut, pos, nr && c.haut.wn ? nr : null);
    let lp = null;
    if (c.kanten) { lp = c.bufL || (c.bufL = new Int16Array(c.orig.lp.length)); setzen(c.kanten, lp, null); }
    V().setGeometrie(c.k.teil, pos, nr, lp);
    c.verformt = true;
  }
  function biegung(X, i) {          // the bend radius at particle i
    const a = nrm(sub(get(X, i), get(X, i - 1))), b = nrm(sub(get(X, i + 1), get(X, i))), th = Math.acos(Math.max(-1, Math.min(1, dot(a, b))));
    return th > 1e-6 ? H / th : Infinity;
  }
  function zustand(c) {          // what the cable cannot do: too short to reach across between the parts that hold it, or bent tighter than its radius (and than built)
    let fehlt = 0, r = Infinity;
    for (let i = 0; i < c.n - 1;) {
      if (!c.frei[i + 1]) {          // two held neighbours (in different parts: they move apart)
        fehlt = Math.max(fehlt, len(sub(get(c.X, i + 1), get(c.X, i))) - c.L[i]); i++; continue;
      }
      let j = i + 1, lf = c.L[i]; while (j < c.n - 1 && c.frei[j]) { lf += c.L[j]; j++; }          // a free stretch from held i to held j: its length against the gap
      fehlt = Math.max(fehlt, len(sub(get(c.X, j), get(c.X, i))) - lf);
      for (let k = Math.max(1, i); k <= Math.min(c.n - 2, j); k++) { const rk = biegung(c.X, k); if (rk < 0.8 * Math.min(c.rbau[k], c.k.biegeradius || Infinity)) r = Math.min(r, rk); }
      i = j;
    }
    return { fehlt, radius: r };
  }

  function lauf() {
    K.raf = 0;
    let vmax = 0; const t0 = performance.now();
    for (const c of K.kabel) { halten(c); for (let s = 0; s < SUB; s++) vmax = Math.max(vmax, schritt(c, 1 / 60 / SUB)); }
    for (const c of K.kabel) verformen(c);
    K.ms = performance.now() - t0;
    K.ruhig = vmax < 2 ? K.ruhig + 1 : 0;
    if (K.cb) K.cb();
    if (K.ruhig < 20) K.raf = requestAnimationFrame(lauf);
  }

  window.VibeKabel = {
    start(liste, cb) {          // the cables of this revision (werkstatt_bewegung.kabel), prepared on their first move
      this.zurueck(); K.liste = liste || []; K.cb = cb || null; K.kabel = null;
    },
    folgen(R) {          // the moving parts' frames (id -> 4x4, assembly mm): the cable follows
      if (!K.liste || !K.liste.length || !V() || !V().geometrie) return;
      if (!K.kabel) {
        K.kabel = K.liste.map(vorbereiten).filter(Boolean);
        for (const c of K.kabel) {          // the particles the constraints touch: the free ones and their neighbours
          const k = new Set(); c.frei.forEach((f, i) => { if (f) for (let d = -1; d <= 1; d++) if (i + d >= 0 && i + d < c.n) k.add(i + d); });
          c.kette = [...k].sort((a, b) => a - b); c.nfrei = c.frei.filter(Boolean).length;
          if (!c.nfrei) c.kette = Array.from({ length: c.n - 1 }, (_, i) => i);
        }
      }
      const F = {}; for (const id in R || {}) if (R[id]) F[id] = Float64Array.from(R[id]);
      K.R = F; K.ruhig = 0;
      if (!K.raf) K.raf = requestAnimationFrame(lauf);
    },
    zurueck() {          // the cable as built again
      if (K.raf) cancelAnimationFrame(K.raf); K.raf = 0; K.R = {};
      for (const c of K.kabel || []) if (c.verformt) { V().setGeometrie(c.k.teil, c.orig.pos, c.orig.nrm, c.orig.lp); c.verformt = false; }
      K.kabel = null;
    },
    meldung() {          // one short line for the bar, or ''
      for (const c of K.kabel || []) {
        const z = zustand(c), name = V().label ? V().label(c.k.teil) : c.k.teil;
        if (z.fehlt > 2) return '⚠️ ' + name + ': ' + Math.round(z.fehlt) + ' mm zu kurz (Schlaufe nötig)';
        if (isFinite(z.radius)) return '⚠️ ' + name + ': knickt (R ' + z.radius.toFixed(1).replace('.', ',') + ' mm < ' + String(c.k.biegeradius).replace('.', ',') + ' mm)';
      }
      return '';
    },
    debug: () => (K.kabel || []).map(c => { const o = []; for (let i = 1; i < c.n - 1; i++) if (c.frei[i] || c.frei[i - 1] || c.frei[i + 1]) o.push([i, c.frei[i] ? 'f' : (c.traeger[i] || '-').slice(0, 10), +c.rbau[i].toFixed(1), +biegung(c.X, i).toFixed(1), get(c.X0, i).map(v => +v.toFixed(1)).join(',')]); return o; }),
    state: () => (K.kabel || []).map(c => ({ teil: c.k.teil, n: c.n, frei: c.nfrei, ms: K.ms, ...zustand(c) }))
  };
})();

// vibe-skizze.js — something to see at once: the rough shape of a new project out of simple bodies, growing on the page while the plan is thought through and the agent draws (werkstatt_skizze.py says what a body is)
//   VibeSkizze.feld(pid, zustand)   an element that shows it and can be turned with a finger; it asks the server as long as something is being drawn. zustand(d): what is known now, null where there is no sketch
//   VibeSkizze.netz(bodies)         bodies -> the shape as vibe-drei.js draws it: { box, teile: [{ n, p, v, farbe }] }
(() => {
  'use strict';
  if (window.VibeSkizze) return;
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; };
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-skizze.css'; document.head.append(css);

  // ---------------- triangles. Each kind fills P (points) and N (normals), three numbers a corner
  function quader(b, P, N) {
    const [hx, hy, hz] = b.g.map(v => v / 2), r = b.r || 0, dreieck = (a, c, d, n) => [a, c, d].forEach(q => { P.push(...q); N.push(...n); }), viereck = (a, c, d, e, n) => { dreieck(a, c, d, n); dreieck(a, d, e, n); };
    if (r < .05) {
      for (let i = 0; i < 3; i++) for (const s of [1, -1]) { const u = (i + 1) % 3, v = (i + 2) % 3, h = [hx, hy, hz], e = (a, c) => { const q = [0, 0, 0]; q[i] = s * h[i]; q[u] = a * h[u] * s; q[v] = c * h[v]; return q; }, n = [0, 0, 0]; n[i] = s; viereck(e(-1, -1), e(1, -1), e(1, 1), e(-1, 1), n); }
      return;
    }
    const st = 4, k = [hx - r, hy - r, hz - r], lon = [], lat = [];          // (a ball pulled apart at its three great circles)
    for (let q = 0; q < 4; q++) for (let i = 0; i <= st; i++) { const a = (q + i / st) * Math.PI / 2; lon.push([Math.cos(a), Math.sin(a), q === 0 || q === 3 ? 1 : -1, q < 2 ? 1 : -1]); }
    for (const s of [1, -1]) for (let i = 0; i <= st; i++) { const a = s > 0 ? Math.PI / 2 * (1 - i / st) : -Math.PI / 2 * i / st; lat.push([Math.cos(a), Math.sin(a), s]); }
    const e = (o, a) => { const n = [a[0] * o[0], a[0] * o[1], a[1]]; return [[o[2] * k[0] + r * n[0], o[3] * k[1] + r * n[1], a[2] * k[2] + r * n[2]], n]; }, dr = (...l) => l.forEach(([p, n]) => { P.push(...p); N.push(...n); });
    for (let i = 0; i < lat.length - 1; i++) for (let j = 0; j < lon.length; j++) { const o = lon[j], q = lon[(j + 1) % lon.length], A = e(o, lat[i]), B = e(o, lat[i + 1]), C = e(q, lat[i + 1]), D = e(q, lat[i]); dr(A, B, C); dr(A, C, D); }
    for (const s of [1, -1]) { const z = s * hz, c = [[k[0], k[1], z], [-k[0], k[1], z], [-k[0], -k[1], z], [k[0], -k[1], z]]; if (s < 0) c.reverse(); viereck(...c, [0, 0, s]); }
  }
  function dreh(prof, P, N, seg = 40, zu = true) {          // (round about z; each piece of the outline has its own slope, smooth all round)
    const c = Array.from({ length: seg + 1 }, (_, i) => [Math.cos(i / seg * 2 * Math.PI), Math.sin(i / seg * 2 * Math.PI)]);
    for (let i = 0; i < prof.length - 1; i++) {
      const [r0, z0] = prof[i], [r1, z1] = prof[i + 1], l = Math.hypot(r1 - r0, z1 - z0); if (l < 1e-6) continue; const nr = (z1 - z0) / l, nz = -(r1 - r0) / l;
      for (let j = 0; j < seg; j++) { const [a, s] = c[j], [a2, s2] = c[j + 1], A = [r0 * a, r0 * s, z0], B = [r0 * a2, r0 * s2, z0], C = [r1 * a2, r1 * s2, z1], E = [r1 * a, r1 * s, z1], n = [nr * a, nr * s, nz], m = [nr * a2, nr * s2, nz]; P.push(...A, ...B, ...C, ...A, ...C, ...E); N.push(...n, ...m, ...m, ...n, ...m, ...n); }
    }
    if (zu) for (const [q, s] of [[prof[0], -1], [prof[prof.length - 1], 1]]) if (q[0] > 1e-6) for (let j = 0; j < seg; j++) { P.push(0, 0, q[1], q[0] * c[j][0], q[0] * c[j][1], q[1], q[0] * c[j + 1][0], q[0] * c[j + 1][1], q[1]); N.push(0, 0, s, 0, 0, s, 0, 0, s); }
  }
  function kugel(g, P, N, at = [0, 0, 0]) {
    const h = g.map(v => v / 2), A = 24, B = 14, e = (i, j) => { const t = Math.PI * i / B, f = 2 * Math.PI * j / A, u = [Math.sin(t) * Math.cos(f), Math.sin(t) * Math.sin(f), Math.cos(t)], n = u.map((v, k) => v / h[k]), l = Math.hypot(...n); return [u.map((v, k) => v * h[k] + at[k]), n.map(v => v / l)]; };
    for (let i = 0; i < B; i++) for (let j = 0; j < A; j++) for (const [p, n] of [e(i, j), e(i + 1, j), e(i + 1, j + 1), e(i, j), e(i + 1, j + 1), e(i, j + 1)]) { P.push(...p); N.push(...n); }
  }
  function rohr(p, d, P, N) {
    const r = d / 2, S = 14;
    for (let i = 0; i < p.length - 1; i++) {
      const a = p[i], b = p[i + 1], u = b.map((v, k) => v - a[k]), l = Math.hypot(...u); if (l < 1e-6) continue; u.forEach((v, k) => { u[k] = v / l; });
      const h = Math.abs(u[2]) < .9 ? [0, 0, 1] : [1, 0, 0], x = [u[1] * h[2] - u[2] * h[1], u[2] * h[0] - u[0] * h[2], u[0] * h[1] - u[1] * h[0]], lx = Math.hypot(...x), e1 = x.map(v => v / lx), e2 = [u[1] * e1[2] - u[2] * e1[1], u[2] * e1[0] - u[0] * e1[2], u[0] * e1[1] - u[1] * e1[0]];
      const n = j => { const f = j / S * 2 * Math.PI; return e1.map((v, k) => v * Math.cos(f) + e2[k] * Math.sin(f)); };
      for (let j = 0; j < S; j++) { const m = n(j), o = n(j + 1), q = (c, w) => c.map((v, k) => v + w[k] * r); for (const [pt, nn] of [[q(a, m), m], [q(a, o), o], [q(b, o), o], [q(a, m), m], [q(b, o), o], [q(b, m), m]]) { P.push(...pt); N.push(...nn); } }
    }
    p.forEach(q => kugel([d, d, d], P, N, q));
  }
  function platte(p, h, P, N) {
    let l = p.map(q => q.slice()); const F = l.reduce((s, a, i) => { const b = l[(i + 1) % l.length]; return s + a[0] * b[1] - b[0] * a[1]; }, 0); if (F < 0) l.reverse();
    l.forEach((a, i) => { const b = l[(i + 1) % l.length], dx = b[0] - a[0], dy = b[1] - a[1], q = Math.hypot(dx, dy); if (q < 1e-6) return; const n = [dy / q, -dx / q, 0]; for (const c of [[...a, 0], [...b, 0], [...b, h], [...a, 0], [...b, h], [...a, h]]) { P.push(...c); N.push(...n); } });
    const kreuz = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]), innen = (q, a, b, c) => kreuz(a, b, q) >= 0 && kreuz(b, c, q) >= 0 && kreuz(c, a, q) >= 0; let wache = 0;
    while (l.length > 2 && wache++ < 400) {          // (ears off an outline, one after the other)
      let i = l.findIndex((b, j) => { const a = l[(j + l.length - 1) % l.length], c = l[(j + 1) % l.length]; return kreuz(a, b, c) > 0 && !l.some(q => q !== a && q !== b && q !== c && innen(q, a, b, c)); }); if (i < 0) i = 0;
      const a = l[(i + l.length - 1) % l.length], b = l[i], c = l[(i + 1) % l.length]; for (const [z, s, o] of [[h, 1, [a, b, c]], [0, -1, [c, b, a]]]) for (const q of o) { P.push(q[0], q[1], z); N.push(0, 0, s); } l.splice(i, 1);
    }
  }
  function netz(koerper) {
    const lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9], roh = koerper.map(b => {
      const P = [], N = []; try {
        if (b.k === 'quader') quader(b, P, N); else if (b.k === 'zylinder') dreh([[b.d / 2, -b.h / 2], [b.d2 / 2, b.h / 2]], P, N); else if (b.k === 'kugel') kugel(b.g, P, N); else if (b.k === 'rohr') rohr(b.p, b.d, P, N); else if (b.k === 'dreh') dreh(b.p, P, N, 48); else if (b.k === 'platte') platte(b.p, b.h, P, N);
      } catch { return null; }
      if (!P.length || P.some(v => !Number.isFinite(v))) return null;
      const w = (b.w || [0, 0, 0]).map(v => v * Math.PI / 180), [cx, cy, cz] = w.map(Math.cos), [sx, sy, sz] = w.map(Math.sin), R = [[cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx], [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx], [-sy, cy * sx, cy * cx]], m = b.m || [0, 0, 0];
      for (let i = 0; i < P.length; i += 3) { const p = [P[i], P[i + 1], P[i + 2]], n = [N[i], N[i + 1], N[i + 2]]; for (let j = 0; j < 3; j++) { P[i + j] = R[j][0] * p[0] + R[j][1] * p[1] + R[j][2] * p[2] + m[j]; N[i + j] = R[j][0] * n[0] + R[j][1] * n[1] + R[j][2] * n[2]; lo[j] = Math.min(lo[j], P[i + j]); hi[j] = Math.max(hi[j], P[i + j]); } }
      return { P, N, farbe: b.f };
    }).filter(Boolean);
    if (!roh.length) return null; const weit = hi.map((v, i) => Math.max(1e-6, v - lo[i]));
    return { box: [lo, hi], teile: roh.map(t => { const n = t.P.length / 3, p = new Uint16Array(n * 3), v = new Int8Array(n * 4); for (let i = 0; i < n; i++) for (let j = 0; j < 3; j++) { p[i * 3 + j] = Math.round((t.P[i * 3 + j] - lo[j]) / weit[j] * 65535); v[i * 4 + j] = Math.round(t.N[i * 3 + j] * 127); } return { n, p, v, farbe: t.farbe }; }) };
  }

  // ---------------- on a page
  function feld(pid, zustand) {
    const b = el('div', 'skz-feld'), wort = el('div', 'skz-wort', 'Skizze'), l = []; let v = null, takt = 0, nr = 0, uhr = 0, tot = false, da = false, sieht = true, gefasst = false, zuletzt = 0; b.append(wort);
    // it swings slowly to and fro until a finger takes it: from one side nobody sees what a thing is, and from behind it is not the thing
    const ruhig = matchMedia('(prefers-reduced-motion:reduce)').matches; b.addEventListener('pointerdown', () => { gefasst = true; }, { capture: true });
    const dreh = t => { if (tot || gefasst || ruhig) return; if (v && sieht && !document.hidden && t - zuletzt > 30) { takt += Math.min(60, t - zuletzt); zuletzt = t; v.w.dreh = -.62 + .7 * Math.sin(takt / 2600); v.mal(); } else if (!v || !sieht || document.hidden) zuletzt = t; requestAnimationFrame(dreh); }; requestAnimationFrame(dreh);
    const mal = () => { const k = netz(l); if (!k) return; if (v) v.neu(k); else { v = window.VibeDrei && window.VibeDrei.form(k); if (!v) return; v.w.rund = ruhig ? 0 : .7; v.cv.setAttribute('role', 'img'); b.prepend(v.cv); } b.hidden = false; b.classList.add('da'); };
    async function frag() {
      if (tot) return; let d = null; try { const r = await fetch('/p/' + pid + '/vibe/skizze?nr=' + nr + '&ab=' + l.length, { cache: 'no-store' }); d = r.ok ? (await r.json()).skizze : null; } catch { uhr = setTimeout(frag, 2500); return; }
      if (tot) return; if (d) { if (d.nr !== nr) { nr = d.nr; l.length = 0; if (d.ab) { frag(); return; } } if (d.koerper.length) { l.push(...d.koerper); mal(); } wort.textContent = 'Skizze'; b.dataset.name = d.name || ''; if (v) v.cv.setAttribute('aria-label', d.name ? 'Grobe Skizze: ' + d.name : 'Grobe Skizze'); }
      if (!d !== !da || d) { da = !!d; if (zustand) zustand(d); }
      if (d && d.z === 'zeichnet') uhr = setTimeout(frag, 450); else if (!v) b.hidden = true;          // (none has come, and none will)
    }
    new IntersectionObserver(q => { sieht = q[q.length - 1].isIntersecting; if (!sieht && !b.isConnected) weg(); }).observe(b); frag();
    function weg() { tot = true; clearTimeout(uhr); if (v) { v.zu(); v = null; } }
    return Object.assign(b, { weg, lebt: () => !tot, nochmal: () => { if (!tot) { clearTimeout(uhr); frag(); } } });
  }
  // one still picture of it, for a card in a list: drawn once and kept for as long as the sketch stays as it is (t: when it was made)
  async function bild(pid, t) {
    const key = 'vibeSkizze:' + pid; try { const da = JSON.parse(localStorage[key] || 'null'); if (da && da.t === t) return da.b; } catch { /* drawn anew */ }
    const r = await fetch('/p/' + pid + '/vibe/skizze?nr=0&ab=0', { cache: 'no-store' }), d = r.ok ? (await r.json()).skizze : null, k = d && d.koerper && d.koerper.length ? netz(d.koerper) : null; if (!k || !window.VibeDrei) return '';
    const v = window.VibeDrei.form(k); if (!v) return ''; try { v.cv.style.cssText = 'position:fixed;left:-999px;width:360px;height:270px'; document.body.append(v.cv); v.w.dreh = -.62; v.w.rund = .7; const c = await v.foto(720, 540, true), b = c ? await new Promise(ok => { const f = new FileReader(); f.onload = () => ok(f.result); f.onerror = () => ok(''); f.readAsDataURL(c); }) : ''; if (!b) return ''; if (d.z !== 'zeichnet') try { localStorage[key] = JSON.stringify({ t, b }); } catch { /* full: drawn again next time */ } return b; } finally { v.cv.remove(); v.zu(); }
  }
  window.VibeSkizze = { feld, netz, bild };
})();

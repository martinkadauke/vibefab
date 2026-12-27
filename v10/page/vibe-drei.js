// vibe-drei.js — whatever has a 3D shape can be turned with a finger, in place of its picture.
//   VibeDrei.feld(frage, bild)   a box with the still picture (an element, may be null) until the shape is ready; then the shape itself. frage: '&archiv=<id>' | '&mappe=…&datei=…' | '&ganz=<project>'
//                                a finger sideways turns it, up and down scrolls the page as everywhere; two fingers zoom and shift; a tap makes it fill the screen, where one finger turns it every way
//   VibeDrei.gross(frage, name)  straight to the whole screen
//   VibeDrei.buehne(o)           pictures and their shape in one place, the same on a page and over the whole screen. Swipe switches between pictures. Pinch zooms without changing the surrounding UI.
//                                A tap primes the transition between render and 3D; after that, touching drives the 3D view. A button returns to the static render view.
//                                o: { bilder: [{ src, frage, name, n: which of the shape's photos (-1: none of them), voll: it fills its place }], wo, dunkel, gross(n, lage: how it was held), neben(), zustand(z), gewechselt(n) }. The shape stands exactly as in the
//                                photo when it is touched (kamera.py says where that is; the shape's file carries it). -> the element, with setze(bilder, wo), geh(±1), drei() at once into the hand, still() the photo again
// The shape comes from werkstatt_drei.py. One picture is drawn per touch, none while nobody touches it; what is out of sight gives its graphics memory back
(() => {
  'use strict';
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; }, bild = n => window.VibeIcons.bild(n), klemm = (v, a, b) => Math.max(a, Math.min(b, v)), warte = ms => new Promise(ok => setTimeout(ok, ms));
  const taste = (c, i, name, fn) => { const b = el('button', c); b.type = 'button'; b.append(bild(i)); b.title = name; b.setAttribute('aria-label', name); b.onclick = fn; return b; };
  { const c = el('link'); c.rel = 'stylesheet'; c.href = '/project-assets/vibe-drei.css'; document.head.append(c); }
  const lager = new Map();
  async function hol(frage, da) {
    for (let k = 0; k < 400; k++) {
      if (!da()) return null; let d; try { d = (await (await fetch('/werkstatt/stand?was=drei' + frage, { cache: 'no-store' })).json()).drei; } catch { d = null; }
      if (d && d.z === 'ohne') return null; if (d && d.z === 'da') { if (!lager.has(d.k)) { const r = await fetch('/werkstatt/bild?was=drei&k=' + d.k); if (!r.ok) return null; lager.set(d.k, lies(await auspacken(await r.arrayBuffer()))); while (lager.size > 3) lager.delete(lager.keys().next().value); } return lager.get(d.k); }
      await warte(k < 5 ? 700 : 2000);
    }
    return null;
  }
  async function auspacken(b) { const m = new Uint8Array(b, 0, 2); return m[0] === 31 && m[1] === 139 ? new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer() : b; }
  function lies(b) {
    const v = new DataView(b), l = v.getUint32(4, true), k = JSON.parse(new TextDecoder().decode(new Uint8Array(b, 8, l))); let o = 8 + l;
    k.teile.forEach(t => { t.p = new Uint16Array(b, o, t.n * 3); o += t.n * 6; o += (4 - o % 4) % 4; t.v = new Int8Array(b, o, t.n * 4); o += t.n * 4; }); return k;
  }
  const VS = `#version 300 es
precision highp float;in vec3 p;in vec3 n;uniform mat4 M;uniform mat3 R;uniform vec3 lo,weit;out vec3 N;void main(){N=R*n;gl_Position=M*vec4(lo+p*weit,1.);}`;
  const FS = `#version 300 es
precision highp float;in vec3 N;uniform vec3 farbe;out vec4 c;void main(){vec3 n=normalize(N);if(!gl_FrontFacing)n=-n;float h=max(0.,dot(n,normalize(vec3(-.45,.62,.64))));float s=max(0.,dot(n,normalize(vec3(.8,.1,.55))));float o=.5+.5*n.y;
float g=pow(max(0.,dot(n,normalize(vec3(-.25,.35,.9)))),28.)*.07;vec3 l=farbe*(.36+.18*o+.5*h+.14*s)+g;l=min(l,.82+(l-.82)*.4);c=vec4(pow(l,vec3(1./2.2)),1.);}`;
  const F = 1 / Math.tan(.24);
  const lin = h => { const m = /^#?([0-9a-f]{6})/i.exec(h || ''), z = m ? m[1] : 'b9bcc0'; return [0, 2, 4].map(i => Math.max(.012, (parseInt(z.slice(i, i + 2), 16) / 255) ** 2.2)); };

  // ---------------- one view: a canvas, the shape on the graphics card, how it is turned
  function ansicht(k, frei, kam) {
    const cv = el('canvas', 'dr-cv'), gl = cv.getContext('webgl2', { antialias: true, alpha: true, premultipliedAlpha: false }); if (!gl) return null;
    let lo, hi, weit, mitte, r, ort; const miss = () => { lo = k.box[0]; hi = k.box[1]; weit = hi.map((v, i) => Math.max(1e-6, v - lo[i])); mitte = (kam && kam.mitte) || lo.map((v, i) => v + weit[i] / 2); r = Math.hypot(...weit) / 2 * (kam && kam.lage ? 2.2 : 1); ort = k.teile.map((t, i) => kam && kam.lage && kam.lage[i] ? lo.map((v, j) => v + kam.lage[i][j]) : lo); }; miss();
    const w0 = { dreh: -.62, neig: .52, zoom: 1, x: 0, y: 0 }, w = { ...w0 }; let P = null, U = {}, teile = [], bald = 0, passt = 0, form = 0, flug = null;          // (flug(part): where it is on its way to its place, false: it is not there yet)
    function auf() {
      const s = (a, q) => { const o = gl.createShader(a); gl.shaderSource(o, q); gl.compileShader(o); return o; }; P = gl.createProgram(); gl.attachShader(P, s(gl.VERTEX_SHADER, VS)); gl.attachShader(P, s(gl.FRAGMENT_SHADER, FS)); gl.bindAttribLocation(P, 0, 'p'); gl.bindAttribLocation(P, 1, 'n'); gl.linkProgram(P); ['M', 'R', 'lo', 'weit', 'farbe'].forEach(n => { U[n] = gl.getUniformLocation(P, n); });
      teile = k.teile.map(t => { const a = gl.createVertexArray(), puffer = (d, i, typ, z, breit) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, d, gl.STATIC_DRAW); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, 3, typ, true, breit, 0); }; gl.bindVertexArray(a); puffer(t.p, 0, gl.UNSIGNED_SHORT, 2, 6); puffer(t.v, 1, gl.BYTE, 1, 4); return { a, n: t.n, f: lin(t.farbe) }; });
      gl.enable(gl.DEPTH_TEST);
    }
    let fest = null; auf(); cv.addEventListener('webglcontextlost', e => e.preventDefault()); cv.addEventListener('webglcontextrestored', () => { auf(); mal(); });
    function zeichne() {
      bald = 0; const q = Math.min(2.5, devicePixelRatio || 1), W = fest ? fest[0] : Math.round(cv.clientWidth * q), H = fest ? fest[1] : Math.round(cv.clientHeight * q); if (!W || !H) return; if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
      if (passt && !kam && !fest && Math.abs(W / H - form) > .01 * form && Math.abs(w.zoom / passt - 1) < .03) { passt = 0; Object.assign(w, { zoom: 1, x: 0, y: 0 }); }          // (its place on the page has another shape now: as big as fits there. Head and foot of a figure were cut off)
      const cd = Math.cos(w.dreh), sd = Math.sin(w.dreh), cn = Math.cos(w.neig), sn = Math.sin(w.neig);          // (z is up in the shape; the eye looks along -z)
      const R = [cd, sd * sn, -sd * cn, -sd, cd * sn, -cd * cn, 0, cn, sn], f = F, d = w.weit || r / Math.sin(.24) * 1.02 / Math.min(1, W / H), nah = Math.max(d - r * 3, d * .02), fern = d + r * 3, z = w.zoom, t = [0, 1, 2].map(i => -(R[i] * mitte[0] + R[3 + i] * mitte[1] + R[6 + i] * mitte[2])), fx = f * H / W * z, fy = f * z;
      if (!passt) {          // (as big as the picture allows, the way it stands now: a long flat thing in a ball of its own size was tiny)
        form = W / H; const g = [9, 9, -9, -9], rund = w.rund ? [-3, -2, -1, 0, 1, 2, 3].map(i => { const a = w0.dreh + i / 3 * w.rund, c = Math.cos(a), s = Math.sin(a); return [c, s * sn, -s * cn, -s, c * sn, -c * cn, 0, cn, sn]; }) : [R];          // (rund: it swings by itself so far to either side, and has to fit all the way)
        rund.forEach(R => { const t = [0, 1, 2].map(i => -(R[i] * mitte[0] + R[3 + i] * mitte[1] + R[6 + i] * mitte[2])); k.teile.forEach(q2 => { const s = Math.max(1, Math.floor(q2.n / (w.rund ? 500 : 2500))) * 3; for (let e = 0; e < q2.p.length; e += s) { const v = [0, 1, 2].map(i => lo[i] + q2.p[e + i] / 65535 * weit[i]), a = [0, 1, 2].map(i => R[i] * v[0] + R[3 + i] * v[1] + R[6 + i] * v[2] + t[i] - (i === 2 ? d : 0)), X = f * H / W * a[0] / -a[2], Y = f * a[1] / -a[2]; g[0] = Math.min(g[0], X); g[1] = Math.min(g[1], Y); g[2] = Math.max(g[2], X); g[3] = Math.max(g[3], Y); } }); });
        passt = 1.78 / Math.max(.05, g[2] - g[0], g[3] - g[1]); Object.assign(w0, { zoom: passt, x: -(g[0] + g[2]) / 2 * passt, y: -(g[1] + g[3]) / 2 * passt }); Object.assign(w, { zoom: w.zoom * passt, x: w0.x, y: w0.y }); zeichne(); return;
      }
      const M = new Float32Array(16); for (let s = 0; s < 4; s++) { const a = s < 3 ? [R[s * 3], R[s * 3 + 1], R[s * 3 + 2]] : [t[0], t[1], t[2] - d], g = -a[2]; M[s * 4] = fx * a[0] + w.x * g; M[s * 4 + 1] = fy * a[1] + w.y * g; M[s * 4 + 2] = -(fern + nah) / (fern - nah) * a[2] - (s === 3 ? 2 * fern * nah / (fern - nah) : 0); M[s * 4 + 3] = g; }
      gl.viewport(0, 0, W, H); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.useProgram(P); gl.uniformMatrix4fv(U.M, false, M); gl.uniformMatrix3fv(U.R, false, new Float32Array(R)); gl.uniform3fv(U.weit, weit); teile.forEach((q2, i) => { const v = flug ? flug(k.teile[i], i) : null; if (v === false) return; gl.uniform3fv(U.lo, v ? ort[i].map((x, j) => x + v[j]) : ort[i]); gl.uniform3fv(U.farbe, q2.f); gl.bindVertexArray(q2.a); gl.drawArrays(gl.TRIANGLES, 0, q2.n); });
    }
    const mal = () => { if (!bald) bald = requestAnimationFrame(zeichne); }, finger = new Map(); let weg = 0, ab = 0, tipp = null, vor = 0;
    cv.style.touchAction = frei ? 'none' : 'pan-y'; new ResizeObserver(mal).observe(cv);
    cv.onpointerdown = e => { finger.set(e.pointerId, [e.clientX, e.clientY]); if (finger.size === 1) { weg = 0; ab = Date.now(); } else weg = 99; try { cv.setPointerCapture(e.pointerId); } catch { /* it is gone already */ } };
    cv.onpointermove = e => {
      const a = finger.get(e.pointerId); if (!a) return; const n = [e.clientX, e.clientY], dx = n[0] - a[0], dy = n[1] - a[1];
      if (finger.size === 1) { weg += Math.hypot(dx, dy); if (e.shiftKey || e.buttons === 2) { w.x += 2 * dx / cv.clientWidth; w.y -= 2 * dy / cv.clientHeight; } else { w.dreh += dx * .0095; w.neig = klemm(w.neig + dy * .0095, -1.57, 1.57); } }
      else { const o = [...finger].find(([i]) => i !== e.pointerId)[1], l0 = Math.hypot(a[0] - o[0], a[1] - o[1]), l1 = Math.hypot(n[0] - o[0], n[1] - o[1]), z = klemm(w.zoom * (l0 > 8 ? l1 / l0 : 1), .5 * (passt || 1), 16 * (passt || 1)), s = z / w.zoom, k2 = cv.getBoundingClientRect(), mx = ((a[0] + o[0]) / 2 - k2.left) / k2.width * 2 - 1, my = 1 - ((a[1] + o[1]) / 2 - k2.top) / k2.height * 2; w.x = klemm((w.x - mx) * s + mx + dx / k2.width, -6, 6); w.y = klemm((w.y - my) * s + my - dy / k2.height, -6, 6); w.zoom = z; }          // (it grows where the fingers are)
      finger.set(e.pointerId, n); mal();
    };
    const auf2 = e => { const da = finger.delete(e.pointerId); if (!da || e.type === 'pointercancel' || finger.size || weg > 9 || Date.now() - ab > 450) return; if (Date.now() - vor < 320) { clearTimeout(tipp); vor = 0; Object.assign(w, w0); mal(); return; } vor = Date.now(); tipp = setTimeout(() => { if (o.tipp) o.tipp(); }, frei ? 0 : 230); };
    cv.onpointerup = cv.onpointercancel = auf2; cv.oncontextmenu = e => e.preventDefault(); cv.addEventListener('wheel', e => { if (!frei && !e.ctrlKey) return; e.preventDefault(); w.zoom = klemm(w.zoom * Math.exp(-e.deltaY * .0016), .5 * (passt || 1), 16 * (passt || 1)); mal(); }, { passive: false });
    // as in the photo that lies there (r: where on the screen it is, in CSS pixels)
    const wie = r => { const c = cv.getBoundingClientRect(); passt = r.b / (c.height * kam.tx * F); Object.assign(w0, { dreh: kam.dreh, neig: kam.neig, weit: kam.weit, zoom: passt, x: 2 * (r.x - c.left - c.width / 2) / c.width, y: -2 * (r.y - c.top - c.height / 2) / c.height }); Object.assign(w, w0); };
    // fingers that are down already go on here
    const greif = l => { l.forEach(([id, p]) => { finger.set(id, p); try { cv.setPointerCapture(id); } catch { finger.delete(id); } }); weg = 99; };
    // the view as a picture, on plain light grey; and as numbers, for Blender (kamera.py, ansicht): how it is turned, how near, how far pushed aside
    const foto = (B, H, frei) => { const b = cv.width, h = cv.height; if (bald) { cancelAnimationFrame(bald); bald = 0; } const c = el('canvas'); c.width = B; c.height = H; fest = [B, H]; zeichne(); const x = c.getContext('2d'); x.fillStyle = '#eef0f1'; if (!frei) x.fillRect(0, 0, B, H); x.drawImage(cv, 0, 0); fest = null; cv.width = b; cv.height = h; mal(); return new Promise(ok => c.toBlob(ok, frei ? 'image/webp' : 'image/jpeg', .93)); };
    const kamera = () => ({ dreh: w.dreh, neig: w.neig, zoom: w.zoom, x: w.x, y: w.y });
    // the shape has grown (vibe-skizze.js): the same view, turned as it is, as big as fits
    const neu = k2 => { k = k2; teile.forEach(q => gl.deleteVertexArray(q.a)); miss(); auf(); if (passt) { const nah = w.zoom / passt; passt = 0; Object.assign(w, { zoom: nah > .97 && nah < 1.03 ? 1 : nah, x: 0, y: 0 }); } mal(); };
    const o = { cv, mal, tipp: null, w, wie, greif, foto, kamera, neu, fliegen: f => { flug = f; mal(); }, zu: () => { const x = gl.getExtension('WEBGL_lose_context'); if (x) x.loseContext(); } }; return o;
  }

  function feld(frage, still, name) {
    const b = el('div', 'dr-feld'); if (still) b.append(still); let an = null, k = null, sieht = false;
    const zeigen = () => { if (!k || !sieht || an) return; an = ansicht(k, false); if (!an) return; an.tipp = () => gross(frage, name, k, an && an.w); an.cv.setAttribute('role', 'img'); an.cv.setAttribute('aria-label', (name || 'Modell') + ', zum Drehen'); b.append(an.cv); an.mal(); requestAnimationFrame(() => b.classList.add('da')); if (!b.querySelector('.dr-zeichen')) b.append(bild('rotate-3d')); b.lastChild.classList.add('dr-zeichen'); }, weg = () => { if (!an) return; an.zu(); an.cv.remove(); an = null; b.classList.remove('da'); };
    new IntersectionObserver(l => { sieht = l[l.length - 1].isIntersecting; if (sieht) zeigen(); else weg(); }, { rootMargin: '200px' }).observe(b);
    setTimeout(async () => { k = await hol(frage, () => b.isConnected); if (b.isConnected) zeigen(); }, 60); return b;
  }
  function gross(frage, name, k, lage, foto) {
    const l = el('div', 'dr-gross' + (foto ? ' weich' : '')), S = window.VibeWerkstatt && window.VibeWerkstatt.schicht, x = taste('dr-zu', 'x', 'Schließen', () => weg()); let v = null, da = true; l.setAttribute('role', 'dialog'); l.setAttribute('aria-label', name || 'Modell'); l.append(x); if (name) l.append(el('b', 'dr-name', name)); document.body.append(l);
    const zu = () => { if (!da) return; da = false; ab2 = Date.now(); removeEventListener('popstate', zu); removeEventListener('keydown', esc, true); if (v) v.zu(); l.remove(); }, esc = e => { if (e.key === 'Escape') { e.stopImmediatePropagation(); weg(); } }; let weg = () => history.back(); addEventListener('keydown', esc, true);
    if (S) weg = S(zu); else { history.pushState({ drei: 1 }, ''); addEventListener('popstate', zu); }          // (in the workshop every sheet is a layer of its own: back takes away the uppermost only)
    const los = q => { if (!da) return; if (!q) { l.append(el('p', 'dr-leer', 'Von diesem Teil gibt es keine Form.')); return; } const kam = foto && (q.kameras || [])[foto.n], r = kam && foto.platz(); v = ansicht(q, true, r ? kam : null); if (!v) return; if (lage) Object.assign(v.w, lage, { zoom: 1, x: 0, y: 0 }); l.prepend(v.cv); if (r) v.wie(r); if (foto && foto.finger) v.greif(foto.finger()); v.mal(); }; if (k) los(k); else { const w = bild('loader-circle'); w.classList.add('vi-dreht', 'dr-warte'); l.append(w); hol(frage, () => da).then(q => { w.remove(); los(q); }); }
  }
  // is there a shape? Looked up as soon as the photo is open, so that it is ready when the finger comes. What takes minutes (a mill job nobody has photographed yet) is worked out only once the user pulls
  const da2 = new Map();
  async function vorab(frage, da) {
    if (da2.get(frage)) return; let d; try { d = (await (await fetch('/werkstatt/stand?was=drei&leise=1' + frage, { cache: 'no-store' })).json()).drei; } catch { return; }
    if (d && d.z === 'ohne') da2.set(frage, null); else if (d && d.z === 'da') { const k = await hol(frage, da); if (k) da2.set(frage, k); while (da2.size > 6) da2.delete(da2.keys().next().value); } else if (d && d.z === 'rechnet') { da2.delete(frage); await warte(1800); if (da()) vorab(frage, da); }
  }
  const platz = i => { const r = i.getBoundingClientRect(), s = (getComputedStyle(i).objectFit === 'cover' ? Math.max : Math.min)(r.width / i.naturalWidth, r.height / i.naturalHeight); return i.naturalWidth && r.width ? { b: i.naturalWidth * s, x: r.left + r.width / 2, y: r.top + r.height / 2 } : null; };

  // ---------------- pictures and their shape in one place, on a page or over the whole screen
  const schauBilder = (s, zahl) => { const q = 'mappe=' + encodeURIComponent(s.mappe) + '&datei=' + encodeURIComponent(s.datei); return zahl || s.foto ? Array.from({ length: zahl || 1 }, (_, n) => ({ src: '/werkstatt/bild?was=schau&' + q + '&n=' + n + '&v=' + (s.v || 0), frage: '&' + q, name: s.name || '', n, voll: true })) : [{ src: '/werkstatt/bild?was=stueck&gross=1&' + q + '&name=' + encodeURIComponent(s.klein || '') + '&v=' + (s.v || 0), frage: '&' + q, name: s.name || '', n: -1 }]; };
  function buehne(o) {
    const b = el('div', 'dr-bu' + (o.dunkel ? ' dunkel' : '')), bahn = el('div', 'dr-bahn'), punkte = el('div', 'dr-punkte'), zeichen = el('span', 'dr-bereit'), ecke = el('div', 'dr-ecke'), zurueck = taste('dr-rund', 'image', 'Zurück zum Bild', () => still()), f = new Map(); let l = [], n = 0, z = 'bild', v = null, lauf = 0, zoom = 1, px = 0, py = 0, ab = null, art = '', sieht = false;
    if (o.gross) ecke.append(taste('dr-rund', 'maximize', 'Ganzer Bildschirm', () => { const w = z === 'drei' && v ? { dreh: v.w.dreh, neig: v.w.neig } : null; still(); o.gross(n, w); })); ecke.append(zurueck); b.append(bahn, zeichen, punkte, ecke); b.tabIndex = 0; b.setAttribute('role', 'group'); b.setAttribute('aria-label', 'Bild. Wischen wechselt, Tippen macht es drehbar'); ['pointerdown', 'pointerup', 'touchstart'].forEach(e => [ecke, punkte].forEach(q => q.addEventListener(e, x => x.stopPropagation(), { passive: true })));
    const jetzt = () => l[n] || {}, foto = () => (bahn.children[n] || {}).firstChild, da = () => { const q = jetzt().frage; return !!q && da2.get(q) !== null; };
    const setz = x => { z = x; b.dataset.z = x; b.classList.toggle('frei', x === 'bereit' || x === 'drei' || zoom > 1.01); zurueck.hidden = x === 'bild' && zoom <= 1.01; zeichen.hidden = !da() || x === 'drei'; zeichen.replaceChildren(bild(x === 'laedt' ? 'loader-circle' : 'rotate-3d')); zeichen.firstChild.classList.toggle('vi-dreht', x === 'laedt'); if (o.zustand) o.zustand(x); };
    const lege = (dx, weich) => { bahn.classList.toggle('weich', !!weich); bahn.style.transform = 'translate3d(calc(' + -n * 100 + '% + ' + (dx || 0) + 'px),0,0)'; }, nah = weich => { const i = foto(); if (!i) return; const r = b.getBoundingClientRect(), g = [r.width, r.height].map(q => Math.max(0, (zoom - 1) * q / 2)); if (zoom >= 1) { px = klemm(px, -g[0], g[0]); py = klemm(py, -g[1], g[1]); } i.classList.toggle('weich', !!weich); i.style.transform = zoom === 1 ? '' : 'translate(' + px + 'px,' + py + 'px) scale(' + zoom + ')'; };
    const holBilder = () => [n, n + 1, n - 1].forEach(i => { const q = bahn.children[i] && bahn.children[i].firstChild; if (q && !q.getAttribute('src') && l[i]) q.src = l[i].src; }), vor = () => { const q = jetzt().frage; if (q && sieht) vorab(q, () => b.isConnected && jetzt().frage === q).then(() => { if (jetzt().frage === q && z === 'bild') setz('bild'); }); };
    const zeig = weich => { holBilder(); lege(0, weich); [...punkte.children].forEach((p, i) => p.classList.toggle('an', i === n)); setz('bild'); vor(); if (o.gewechselt) o.gewechselt(n); };
    function setze(neu, wo) {          // (the list grows as soon as all of its photos are known: what is there already stays as it lies)
      if (JSON.stringify(neu) === JSON.stringify(l)) return; while (bahn.children.length > neu.length) bahn.lastChild.remove();
      neu.forEach((x, i) => { if (bahn.children[i] && l[i] && l[i].src === x.src) return; const s = el('div', 'dr-seite'), g = el('img'); g.alt = x.name || ''; g.decoding = 'async'; g.draggable = false; if (x.voll) g.className = 'voll'; s.append(g); if (bahn.children[i]) bahn.children[i].replaceWith(s); else bahn.append(s); }); l = neu; if (wo != null) n = wo; n = klemm(n, 0, Math.max(0, l.length - 1));
      punkte.replaceChildren(...(l.length > 1 ? l.map((_, i) => { const p = el('i'); p.onclick = () => { still(); n = i; zeig(true); }; return p; }) : [])); if (z === 'bild') zeig(); else holBilder();
    }
    function still() { lauf++; if (v) { const w = v; v = null; w.cv.classList.remove('da'); setTimeout(() => { w.zu(); w.cv.remove(); }, 220); } zoom = 1; px = py = 0; nah(true); setz('bild'); }
    const geh = d => { still(); const m = klemm(n + d, 0, l.length - 1); if (m !== n) { n = m; zeig(true); } else lege(0, true); };
    // a tap: the shape is laid under the photo, standing exactly as in it. From then on a touch has it in its hand
    async function scharf(gleich, lage) {
      const q = jetzt(); if (!q.frage || z === 'drei') return; if (z === 'bereit') { if (gleich) dreh([], lage); return; } if (da2.get(q.frage) === null) return; const nr = ++lauf; setz('laedt'); let k = da2.get(q.frage);
      if (!k) { k = await hol(q.frage, () => b.isConnected && lauf === nr); if (lauf !== nr) return; da2.set(q.frage, k || null); } if (!b.isConnected) return; const i = foto(); if (i && !i.complete) await i.decode().catch(() => {}); if (lauf !== nr) return;
      const kam = k && q.n >= 0 ? (k.kameras || [])[q.n] : null; v = k ? ansicht(k, true, kam && i && platz(i) ? kam : null) : null; if (!v) { setz('bild'); if (window.VibeToast) window.VibeToast('Davon gibt es kein 3D', 2500); return; }
      v.kam = !!kam; b.insertBefore(v.cv, zeichen); if (v.kam) v.wie(platz(i)); v.mal(); setz('bereit'); if (gleich) dreh([], lage);
    }
    function dreh(finger, lage) { if (!v) return; if (v.kam && foto() && platz(foto())) v.wie(platz(foto())); if (lage) Object.assign(v.w, lage); v.mal(); v.cv.classList.add('da'); setz('drei'); if (finger.length) v.greif(finger); f.clear(); ab = null; }
    // ---- the finger: sideways the next photo, two of them zoom in it, a tap makes it ready to be turned
    b.addEventListener('touchstart', e => { if (e.cancelable && (z === 'bereit' || z === 'drei' || zoom > 1.01 || e.touches.length > 1)) e.preventDefault(); }, { passive: false }); b.addEventListener('touchmove', e => { if (e.cancelable && art) e.preventDefault(); }, { passive: false });
    b.addEventListener('pointerdown', e => {
      if (z === 'drei' || e.button > 0) return; f.set(e.pointerId, [e.clientX, e.clientY]); if (z === 'bereit') { dreh([...f]); return; }
      if (f.size === 1) { ab = { x: e.clientX, y: e.clientY, t: Date.now(), weit: 0 }; art = ''; } else { if (art === 'wisch') lege(0, true); art = 'nah'; if (ab) ab.weit = 99; } try { b.setPointerCapture(e.pointerId); } catch { /* it is gone already */ }
    });
    b.addEventListener('pointermove', e => {
      const a = f.get(e.pointerId); if (!a || !ab) return; const m = [e.clientX, e.clientY], dx = m[0] - a[0], dy = m[1] - a[1]; f.set(e.pointerId, m); ab.weit = Math.max(ab.weit, Math.hypot(m[0] - ab.x, m[1] - ab.y));
      if (f.size > 1) { const q = [...f].find(([i]) => i !== e.pointerId)[1], l0 = Math.hypot(a[0] - q[0], a[1] - q[1]), l1 = Math.hypot(m[0] - q[0], m[1] - q[1]), r = b.getBoundingClientRect(), neu = klemm(zoom * (l0 > 8 ? l1 / l0 : 1), .8, 8), s = neu / zoom, mx = (a[0] + q[0]) / 2 - r.left - r.width / 2, my = (a[1] + q[1]) / 2 - r.top - r.height / 2; px = mx - (mx - px) * s + dx / 2; py = my - (my - py) * s + dy / 2; zoom = neu; nah(); return; }
      if (art === 'nah') return; if (zoom > 1.01) { art = 'schieb'; px += dx; py += dy; nah(); return; }
      if (!art && ab.weit > 7 && Math.abs(m[0] - ab.x) > Math.abs(m[1] - ab.y)) art = 'wisch'; if (art === 'wisch') { const d = m[0] - ab.x; lege((d < 0 ? n < l.length - 1 : n > 0) ? d : d * .22); }
    });
    const los = e => {
      if (!f.delete(e.pointerId) || !ab) return; if (f.size) return; const d = e.clientX - ab.x, war = art, kurz = Date.now() - ab.t, tipp = !war && ab.weit < 9 && kurz < 500 && e.type === 'pointerup', wo = e; ab = null; art = '';
      if (war === 'wisch') { if (e.type === 'pointerup' && (Math.abs(d) > b.clientWidth * .2 || Math.abs(d) > 24 && kurz < 260)) geh(d < 0 ? 1 : -1); else lege(0, true); return; } if (war === 'nah' && zoom < 1.05) { zoom = 1; px = py = 0; nah(true); } if (war) { setz(z); return; }
      if (tipp) { const i = foto(), p = i && platz(i); if (o.neben && p && zoom <= 1.01 && (Math.abs(wo.clientX - p.x) > p.b / 2 || Math.abs(wo.clientY - p.y) > p.b / 2 * i.naturalHeight / i.naturalWidth)) o.neben(); else scharf(); }
    };
    b.addEventListener('pointerup', los); b.addEventListener('pointercancel', los); b.addEventListener('wheel', e => { if (z !== 'bild' && z !== 'laedt' || !(e.ctrlKey || o.dunkel)) return; e.preventDefault(); const r = b.getBoundingClientRect(), neu = klemm(zoom * Math.exp(-e.deltaY * .0016), 1, 8), s = neu / zoom, mx = e.clientX - r.left - r.width / 2, my = e.clientY - r.top - r.height / 2; px = mx - (mx - px) * s; py = my - (my - py) * s; zoom = neu; nah(); setz(z); }, { passive: false });
    b.addEventListener('keydown', e => { if (e.target !== b) return; if (e.key === 'ArrowRight') geh(1); else if (e.key === 'ArrowLeft') geh(-1); else if (e.key === 'Enter' || e.key === ' ') scharf(z === 'bereit'); else if (e.key === 'Escape' && (z !== 'bild' || zoom > 1.01)) still(); else return; e.preventDefault(); e.stopPropagation(); });
    new IntersectionObserver(q => { const war = sieht; sieht = q[q.length - 1].isIntersecting; if (sieht && !war) vor(); if (!sieht && v) still(); }, { rootMargin: '160px' }).observe(b);          // (out of sight it gives its graphics memory back)
    setz('bild'); setze(o.bilder || [], o.wo || 0); return Object.assign(b, { setze, geh, still, drei: lage => scharf(true, lage), zustand: () => z, wo: () => n });
  }

  // the shape in the place of a picture, to be turned every way with one finger: what is seen in the box is the picture (vibe-blatt.js). n: as in which of its photos it begins -> null when there is none
  async function tafel(frage, n, da) { const k = await hol(frage, da); if (!k || !da()) return null; const v = ansicht(k, true), kam = (k.kameras || [])[n >= 0 ? n : 0]; if (!v) return null; if (kam) { v.w.dreh = kam.dreh; v.w.neig = kam.neig; } v.cv.classList.add('dr-tafel'); return v; }
  // putting it together: what is there already stands still, the new parts come in one after the other, each from its side. m: werkstatt_hand._montage. -> { el, setze(0..1) }
  function montage(m) {
    const b = el('div', 'dr-feld dr-montage'), da = new Set(m.da), n = m.neu.length, nr = x => m.neu.findIndex(g => g.includes(x)); let v = null, p = 1; b.append(bild('loader-circle', 'vi-dreht')); b.firstChild.classList.add('dr-warte');
    const setze = x => { p = x; if (v) v.mal(); };
    (async () => {
      while (!b.isConnected) await warte(60); const k = await hol(m.frage, () => b.isConnected); if (!b.isConnected) return; b.replaceChildren(); if (!k || !k.teile.some(t => da.has(t.name) || nr(t.name) >= 0)) { b.hidden = true; return; } 
      // as near as what is shown here allows, not the whole project
      const l = k.teile.filter(t => da.has(t.name) || nr(t.name) >= 0), g = k.box[1].map((x, i) => x - k.box[0][i]), a = [1, 1, 1], z = [0, 0, 0]; l.forEach(t => { const s = Math.max(1, Math.floor(t.n / 4000)) * 3; for (let e = 0; e < t.p.length; e += s) for (let i = 0; i < 3; i++) { const x = t.p[e + i] / 65535; if (x < a[i]) a[i] = x; if (x > z[i]) z[i] = x; } });
      v = ansicht(Object.assign({}, k, { teile: l }), false, { mitte: a.map((x, i) => k.box[0][i] + (x + z[i]) / 2 * g[i]) }); if (!v) { b.hidden = true; return; } const weit = .75 * Math.max(...a.map((x, i) => (z[i] - x) * g[i]));
      v.fliegen(t => { if (da.has(t.name)) return null; const i = nr(t.name); if (i < 0) return false; const q = klemm(p * (n + .35) - i, 0, 1); if (q <= 0) return false; const e = 1 - Math.pow(1 - q, 3), r = m.weg[m.neu[i][0]] || [0, 0, 1]; return r.map(x => x * weit * (1 - e)); });
      b.append(v.cv); v.mal(); requestAnimationFrame(() => b.classList.add('da')); const u = setInterval(() => { if (!b.isConnected) { clearInterval(u); v.zu(); } }, 2000);
    })(); return { el: b, setze, n };
  }
  // a small picture of every part by itself -> Map(name -> address), null while there is no shape. One drawing surface for all of them, one after the other, so that the page keeps responding under the finger
  async function teilbilder(frage, B, H, da) {
    const k = await hol(frage, da); if (!k || !da()) return null; const aus = new Map(), l = []; k.teile.forEach(t => { if (t.name && !l.some(x => x.name === t.name)) l.push(t); }); if (!l.length) return aus;
    const eng = t => { const a = [65535, 65535, 65535], z = [0, 0, 0]; for (let i = 0; i < t.p.length; i++) { const j = i % 3, w = t.p[i]; if (w < a[j]) a[j] = w; if (w > z[j]) z[j] = w; } const p = new Uint16Array(t.p.length), wo = (w, j) => k.box[0][j] + w / 65535 * (k.box[1][j] - k.box[0][j]); for (let i = 0; i < p.length; i++) { const j = i % 3; p[i] = z[j] > a[j] ? (t.p[i] - a[j]) / (z[j] - a[j]) * 65535 : 0; } return { box: [a.map(wo), z.map(wo)], teile: [Object.assign({}, t, { p })] }; };
    const v = ansicht(eng(l[0]), true); if (!v) return null; for (let i = 0; i < l.length; i++) { if (i) v.neu(eng(l[i])); const b = await v.foto(B, H, true); if (b) aus.set(l[i].name, URL.createObjectURL(b)); if (!da()) break; } v.zu(); return aus;
  }
  let ab2 = 0; window.VibeDrei = { montage, form: k => ansicht(k, true), teilbilder, feld, gross, buehne, schauBilder, tafel, eben: () => !!document.querySelector('.dr-gross') || Date.now() - ab2 < 500 };          // (eben: the way back that has just been gone was this one's, not that of the picture under it)
})();

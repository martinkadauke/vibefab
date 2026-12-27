// vibe-cam.js — the milling plan of one part, to look at and to adjust by hand. A page over the project, opened from Fertigen: VibeCam.auf(part)
//   see     the board as it lies on the mill, the part in it, every path in the colour of its step; a slider runs the bit and the wood disappears
//   hold    tap a step: only its paths, its bit, depth, spacing, feed · tabs and the part itself are moved with the finger on the board
//   say     one field for everything else: "Nimm den dünneren Fräser für die Ecken"
//   write   words on the part, burnt or milled: typed, seen at once in their letters, moved with the finger (the same letters the runner cuts from: vibe-schriften.json)
// Every change is computed anew by itself (a few seconds, coarse); "Prüfen" runs vibemill's checker over the real files (werkstatt_cam.py, cam_lauf.py).
// Own small WebGL2 renderer like the slicer's: wood as a height field in a texture, one ribbon per move, the bit. Nothing is sent to the mill.
(() => {
  'use strict';
  const S = window.VibeSchale; if (!S) return;
  const { el, knopf } = S, T = () => S.tools || window.VibeTools, pid = S.pid, enc = encodeURIComponent;
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-cam.css'; document.head.append(css);
  const FARBE = { schruppen: '#e07b2e', ecken: '#8f5fc0', schlichten: '#2f7de0', waende: '#149a82', rundungen: '#1f9bd1', kerben: '#6d62c9', freischneiden: '#d2453e', laser: '#6b3f22', beschriften: '#a8437e', fase: '#6f8f2a' };
  const METALL = [[/messing|brass|cuzn/i, '#d9a93f'], [/kupfer|copper|bronze/i, '#c98a63'], [/alu|en.?aw|60\d\d|metall/i, '#c9ced4'], [/acryl|plexi|pmma/i, '#cfe0e6'], [/pom|kunststoff|\bpe\b|hdpe|pvc|\bpp\b/i, '#e6e6e2']];
  const HOLZ = [...METALL, [/nuss/i, '#80583b'], [/massaranduba|teak|mahagoni|kirsch/i, '#a0623f'], [/ahorn|birke|linde|pappel|esche/i, '#dcc49d'], [/mdf|multiplex|sperrholz/i, '#c6a57b'], [/./, '#cba670']];
  const TEMPO = [['vorsichtig', 'Vorsichtig', .6], ['normal', 'Normal', .8], ['flott', 'Flott', 1]], RANG = { schruppen: 0, ecken: 1, schlichten: 1, waende: 1, rundungen: 1, kerben: 1, beschriften: 2, fase: 3, freischneiden: 4 }, rang = o => (o.zuerst && o.art === 'beschriften' && o.wie === 'laser' ? -1 : RANG[o.art]), ZIER = ['beschriften', 'fase'];
  const komma = (x, n = 1) => String(+(+x).toFixed(n)).replace('.', ','), dauer = m => { m = Math.round(m); return m >= 60 ? Math.floor(m / 60) + ' h' + (m % 60 ? ' ' + m % 60 + ' min' : '') : m + ' min'; };
  const uhr = s => { s = Math.max(0, Math.round(s)); return s >= 3600 ? Math.floor(s / 3600) + ':' + String(Math.floor(s % 3600 / 60)).padStart(2, '0') + ' h' : Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
  const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255), klemm = (v, a, b) => Math.max(a, Math.min(b, v));

  // ---------------- the result as the runner packs it (cam_lauf.packe)
  function lies(b) {
    const dv = new DataView(b), kl = dv.getUint32(4, true), k = JSON.parse(new TextDecoder().decode(new Uint8Array(b, 8, kl))), n = k.n, m = k.nx * k.ny; let o = 8 + kl;
    const i16 = c => { const a = new Int16Array(b, o, c); o += 2 * c; return a; }, u8 = c => { const a = new Uint8Array(b, o, c); o += c; return a; };
    const x = i16(n), y = i16(n), z = i16(n), dt = new Uint16Array(b, o, n); o += 2 * n; const h0 = i16(m), soll = i16(m), art = u8(n), last = u8(n), maske = u8(m);
    const t = new Float64Array(n), wo = new Uint32Array(n + 1), op = new Uint8Array(n); let s = 0, j = 0;
    k.ops.forEach((q, i) => op.fill(i, q.von, q.bis));
    for (let i = 0; i < n; i++) { s += dt[i] / 20; t[i] = s; wo[i] = j; if (art[i] !== 255) j++; } wo[n] = j;          // (wo: how many moves lie before point i)
    const seg = new ArrayBuffer(j * 16), a = new Int16Array(seg), c = new Uint8Array(seg); j = 0;          // one move: from, to (1/100 mm), kind, load
    for (let i = 1; i < n; i++) { if (art[i] === 255) continue; const q = j * 8; a[q] = x[i - 1]; a[q + 1] = y[i - 1]; a[q + 2] = z[i - 1]; a[q + 3] = x[i]; a[q + 4] = y[i]; a[q + 5] = z[i]; c[q * 2 + 12] = art[i]; c[q * 2 + 13] = last[i]; j++; }
    const grund = { nx: k.nx, ny: k.ny, res: k.res, x0: 0, y0: 0, l: k.L, b: k.B, h0, soll, maske }, f = k.fein; let fein = null;          // (fein: the piece of the board with letters on it, in cells small enough to see them)
    if (f) { if (o & 1) o++; const q = f.nx * f.ny, a0 = i16(q), a1 = i16(q); fein = Object.assign({}, f, { l: f.nx * f.res, b: f.ny * f.res, h0: a0, soll: a1, maske: u8(q) }); }
    return { k, n, x, y, z, t, art, h0, soll, maske, wo, op, seg, ganz: s, grund, fein };
  }

  // ---------------- letters: from the same file, laid out in the same way as in cam_schrift.setze
  let geladen = null; const holeSchriften = () => geladen || (geladen = fetch('/project-assets/vibe-schriften.json').then(r => { if (!r.ok) throw Error('Die Schriften fehlen gerade.'); return r.json(); }).catch(e => { geladen = null; throw e; }));
  function strecken(pfad, s, tol) {          // 'M..L..Q..Z' -> lines of points in millimetres
    const out = []; let j = null;
    for (const [, art, z0] of pfad.matchAll(/([MLQZHV])([^MLQZHV]*)/g)) {
      const z = (z0.match(/-?\d+(?:\.\d+)?/g) || []).map(v => v * s); if (art === 'M') { j = [[z[0], z[1]]]; out.push(j); z.splice(0, 2); }
      if (art === 'M' || art === 'L') for (let i = 0; i + 1 < z.length; i += 2) j.push([z[i], z[i + 1]]); else if (art === 'H') z.forEach(v => j.push([v, j[j.length - 1][1]])); else if (art === 'V') z.forEach(v => j.push([j[j.length - 1][0], v])); else if (art === 'Z') j.push(j[0]);
      else for (let i = 0; i + 3 < z.length; i += 4) { const [ax, ay] = j[j.length - 1], [bx, by, cx, cy] = z.slice(i, i + 4), n = Math.max(1, Math.ceil(Math.sqrt(Math.hypot(ax - 2 * bx + cx, ay - 2 * by + cy) / (4 * tol)))); for (let k = 1; k <= n; k++) { const q = k / n, p = 1 - q; j.push([p * p * ax + 2 * p * q * bx + q * q * cx, p * p * ay + 2 * p * q * by + q * q * cy]); } }
    }
    return out.filter(l => l.length > 1);
  }
  const zeilenVon = text => String(text || '').split(/[\r\n]+/).map(z => z.trim().replace(/\s+/g, ' ')).filter(Boolean).slice(0, 4);
  function setze(F, name, text, hoehe) {          // -> { linien, box }: the middle of the words at 0/0
    const f = F[name], s = hoehe / f.cap, zl = zeilenVon(text), ab = f.zeile * hoehe, y0 = (hoehe - (zl.length - 1) * ab) / 2, linien = []; let box = null;
    zl.forEach((z, k) => {
      let x = 0, vor = ''; const lin = []; for (const c of z) { const g = f.zeichen[c]; if (!g) continue; x += ((vor && f.kern[vor + c]) || 0) * s; for (const l of strecken(g[1], s, .05)) lin.push(l.map(([a, b]) => [a + x, b])); x += g[0] * s; vor = c; } if (!lin.length) return;
      let a = 1e9, b = -1e9; for (const l of lin) for (const p of l) { if (p[0] < a) a = p[0]; if (p[0] > b) b = p[0]; } const dx = -(a + b) / 2, dy = y0 - hoehe - k * ab + (zl.length - 1) * ab; for (const l of lin) linien.push(l.map(([p, q]) => [p + dx, q + dy]));
    });
    for (const l of linien) for (const [p, q] of l) box = box ? [Math.min(box[0], p), Math.min(box[1], q), Math.max(box[2], p), Math.max(box[3], q)] : [p, q, p, q]; return { linien, box: box || [0, 0, 0, 0] };
  }
  function probeSchrift(F, name) {          // 'Abc' in its letters, for the button
    const f = F[name], NS = 'http://www.w3.org/2000/svg', svg = document.createElementNS(NS, 'svg'), g = document.createElementNS(NS, 'g'); let x = 0; for (const c of 'Abc') { const p = document.createElementNS(NS, 'path'); p.setAttribute('d', f.zeichen[c][1]); p.setAttribute('transform', 'translate(' + x + ' 0)'); g.append(p); x += f.zeichen[c][0]; }
    g.setAttribute('transform', 'scale(1 -1)'); if (f.strich) { g.setAttribute('fill', 'none'); g.setAttribute('stroke', 'currentColor'); g.setAttribute('stroke-width', f.cap * .1); g.setAttribute('stroke-linecap', 'round'); } else g.setAttribute('fill', 'currentColor');
    svg.setAttribute('viewBox', [-f.cap * .1, -f.cap * 1.2, x + f.cap * .2, f.cap * 1.7].join(' ')); svg.setAttribute('aria-hidden', 'true'); svg.append(g); return svg;
  }

  // a bit that is not flat below: how high its edge lies above its tip, at every 1/50 mm from its middle (as vibemill draws it: bilder._form); flat: null
  function form(f, res) {
    if (!f || !f.typ || f.typ === 'flach') return null; const r = f.d / 2, k = f.typ === 'kugel' ? r : Math.max(.1, f.spitze || .25), s = (f.spitze || 0) / 2, t = Math.tan((f.winkel || 90) * Math.PI / 360);
    const hoch = /^kugel/.test(f.typ) ? q => (q <= k ? k - Math.sqrt(Math.max(k * k - q * q, 0)) : k + (q - k) * 2) : q => Math.max(q - s, 0) / t;
    return Float32Array.from({ length: Math.ceil((r + res) * 50) + 2 }, (_, i) => 100 * hoch(Math.max(0, i / 50 - res / 2)));          // (half a cell to the good: a fine groove would fall between the cells)
  }
  // packed or not: a server that says so lets the browser unpack it, one that only hands files on does not
  async function auspacken(b) { const k = new Uint8Array(b, 0, 2); return k[0] === 31 && k[1] === 139 ? new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer() : b; }

  // ---------------- the wood while the bit runs: the bit stamped along its path into a height field; marks on the way make the slider quick both ways
  function holzlauf(d, F, radius, formen = []) {
    const { nx, ny, res, x0: ox, y0: oy } = F, n = d.n, lupe = F !== d.grund;          // (lupe: the fine piece. There the laser leaves its colour too, and moves that do not come near it are passed over)
    function brenne(k, ax, bx, y) {          // one row of the laser
      const z = Math.max(.056, res * .52), a = (Math.min(ax, bx) - ox) / res - .5, b = (Math.max(ax, bx) - ox) / res - .5, m = (y - oy) / res - .5; for (let j = Math.max(0, Math.ceil(m - z / res)); j <= Math.min(ny - 1, Math.floor(m + z / res)); j++) for (let i = Math.max(0, Math.ceil(a)); i <= Math.min(nx - 1, Math.floor(b)); i++) k[j * nx + i] |= 16;
    }
    function spitz(h, r, g, px, py, pz) {          // (a ball or a cone)
      const cx = (px - ox) / res - .5, cy = (py - oy) / res - .5, R = r / res + .5, j1 = Math.min(ny - 1, Math.floor(cy + R)), i1 = Math.min(nx - 1, Math.floor(cx + R));
      for (let j = Math.max(0, Math.ceil(cy - R)); j <= j1; j++) for (let i = Math.max(0, Math.ceil(cx - R)); i <= i1; i++) { const a = Math.hypot(i - cx, j - cy); if (a > R) continue; const z = pz + g[Math.round(a * res * 50)], q = j * nx + i; if (h[q] > z) h[q] = z; }
    }
    function stempel(h, r, px, py, pz) {
      const cx = (px - ox) / res - .5, cy = (py - oy) / res - .5, R = r / res, j1 = Math.min(ny - 1, Math.floor(cy + R));
      for (let j = Math.max(0, Math.ceil(cy - R)); j <= j1; j++) { const w = Math.sqrt(Math.max(0, R * R - (j - cy) * (j - cy))), e = j * nx + Math.min(nx - 1, Math.floor(cx + w)); for (let q = j * nx + Math.max(0, Math.ceil(cx - w)); q <= e; q++) if (h[q] > pz) h[q] = pz; }
    }
    const teile = (i, l) => Math.max(1, Math.ceil(l / Math.max(res * .7, formen[d.op[i]] ? 0 : radius[d.op[i]] * .3))), lang = i => Math.hypot(d.x[i] - d.x[i - 1], d.y[i] - d.y[i - 1]) / 100;
    const fern = (i, r) => { const a = d.x[i - 1] / 100 - ox, b = d.x[i] / 100 - ox, c = d.y[i - 1] / 100 - oy, e = d.y[i] / 100 - oy; return Math.max(a, b) < -r || Math.min(a, b) > nx * res + r || Math.max(c, e) < -r || Math.min(c, e) > ny * res + r; };
    function fahre(h, i, von, bis, k) {          // the move that arrives at point i, from share to share
      if (d.art[i] === 2 && lupe) { if (fern(i, .1)) return 0; const a = d.x[i - 1], s = d.x[i] - a; brenne(k, (a + s * von) / 100, (a + s * bis) / 100, d.y[i] / 100); return 1; }
      if (d.art[i] !== 1 || (lupe && fern(i, radius[d.op[i]]))) return 0; const r = radius[d.op[i]], x0 = d.x[i - 1], y0 = d.y[i - 1], z0 = d.z[i - 1], dx = d.x[i] - x0, dy = d.y[i] - y0, dz = d.z[i] - z0, m = teile(i, lang(i) * (bis - von));
      for (let q = 1; q <= m; q++) { const f = von + (bis - von) * q / m, g = formen[d.op[i]]; if (g) spitz(h, r, g, (x0 + dx * f) / 100, (y0 + dy * f) / 100, z0 + dz * f); else stempel(h, r, (x0 + dx * f) / 100, (y0 + dy * f) / 100, Math.round(z0 + dz * f)); } return m;
    }
    let ganz = 0; for (let i = 1; i < n; i++) if (d.art[i] === 1 && !(lupe && fern(i, radius[d.op[i]]))) ganz += teile(i, lang(i)); else if (d.art[i] === 2 && lupe) ganz++;
    const marken = [{ i: 1, h: Int16Array.from(F.h0), k: Uint8Array.from(F.maske) }], lauf = Int16Array.from(F.h0), laufK = Uint8Array.from(F.maske), je = ganz / (lupe ? 10 : 26) + 1, jetzt = Int16Array.from(F.h0), jetztK = Uint8Array.from(F.maske); let bis = 1, arbeit = 0, ji = 1, jf = 0;
    return {
      weiter(ms) { const ende = performance.now() + ms; while (bis < n) { arbeit += fahre(lauf, bis, 0, 1, laufK); bis++; if (arbeit > je) { marken.push({ i: bis, h: lauf.slice(), k: laufK.slice() }); arbeit = 0; } if (!(bis & 31) && performance.now() > ende) return false; } return true; },
      bei(p, f) {          // all moves before point p done, the one that arrives there up to share f
        let m = marken[0]; for (const q of marken) if (q.i <= p && q.i > m.i) m = q;
        if (ji > p || ji < m.i || (ji === p && jf > f)) { jetzt.set(m.h); jetztK.set(m.k); ji = m.i; jf = 0; }
        while (ji < p) { fahre(jetzt, ji, jf, 1, jetztK); ji++; jf = 0; } if (p < n && f > jf) { fahre(jetzt, p, jf, f, jetztK); jf = f; } return { h: jetzt, k: jetztK };
      }
    };
  }

  // ---------------- drawing
  const VS_HOLZ = `#version 300 es
precision highp float; precision highp int; precision highp isampler2D; precision highp usampler2D;
in float i; uniform mat4 M; uniform isampler2D H; uniform isampler2D S; uniform usampler2D K; uniform ivec2 G; uniform vec4 P; uniform vec3 F; uniform float R; uniform vec3 O; out vec3 w; out vec3 c; out float b; out float r; out float g; out vec2 u;
float hoch(ivec2 q){ if(O.z>.5) q=clamp(q,ivec2(0),G-1); else if(q.x<0||q.y<0||q.x>=G.x||q.y>=G.y) return -P.w; int h=texelFetch(H,q,0).r; return h<-30000?-P.w:float(h)*.01; }
void main(){ int v=int(i+.5); ivec2 q=ivec2(v/2,gl_InstanceID+(v&1))-1; vec2 p=O.xy+clamp((vec2(q)+.5)*P.x,vec2(0.),P.yz); float z=hoch(q); u=p;
 bool rand=O.z<.5&&(q.x<0||q.y<0||q.x>=G.x||q.y>=G.y); ivec2 e=clamp(q,ivec2(0),G-1); uint k=texelFetch(K,e,0).r; int s=texelFetch(S,e,0).r;
 w=normalize(vec3(hoch(q-ivec2(1,0))-hoch(q+ivec2(1,0)),hoch(q-ivec2(0,1))-hoch(q+ivec2(0,1)),2.*P.x));
 c=F; if((k&1u)==0u) c=mix(F,vec3(.86,.85,.83)*dot(F,vec3(.45)),.42); if((k&4u)!=0u) c=mix(F,vec3(1.),.25); if((k&8u)!=0u) c=F*.55;
 g=z>-.01?1.:0.; if((k&16u)!=0u) c=mix(F,vec3(.13,.07,.04),.86);
 b=!rand&&z<=-P.w+.02?1.:0.; r=!rand&&R>.5&&(k&1u)!=0u&&s>-30000?clamp((z-float(s)*.01-.25)*2.,0.,1.):0.; gl_Position=M*vec4(p,z,1.); }`;
  const FS_HOLZ = `#version 300 es
precision highp float; in vec3 w; in vec3 c; in float b; in float r; in float g; in vec2 u; uniform vec3 U; uniform vec4 N; uniform float Q; uniform float A; out vec4 o;
void main(){ if(u.x>N.x&&u.y>N.y&&u.x<N.z&&u.y<N.w||A>.5&&b>.5) discard; vec3 n=normalize(w); float m=Q>.5?1.+.012*sin(u.y*23.+u.x*.4)*g:mix(1.,.94+.05*sin(u.y*2.3+1.7*sin(u.x*.035+u.y*.4))+.03*sin(u.y*7.1+u.x*.05),g); float l=.47+.36*max(0.,dot(n,normalize(vec3(-.35,-.6,.75))))+.24*max(0.,n.z); vec3 f=mix(c*m,vec3(.84,.16,.5),r*.8)*l; if(Q>.5) f+=vec3(.3)*pow(max(0.,dot(n,normalize(vec3(-.25,-.42,.95)))),26.); o=vec4(mix(f,U,smoothstep(.35,.65,b)),1.); }`;
  const VS_BAND = `#version 300 es
precision highp float; in vec2 e; in vec3 a; in vec3 b; in vec2 k; uniform mat4 M; uniform vec2 W; uniform float D; uniform vec4 C; uniform float L; uniform float Z; out vec4 c; out vec3 p; flat out float s;
void main(){ s=k.x; p=mix(a,b,e.x)*.01; vec4 A=M*vec4(a*.01+vec3(0.,0.,Z),1.),B=M*vec4(b*.01+vec3(0.,0.,Z),1.); vec2 d=(B.xy/B.w-A.xy/A.w)*W; float l=length(d); d=l>1e-4?d/l:vec2(1.,0.); bool eil=k.x<.5; float w=eil?max(1.,D*.45):D;
 vec4 P=mix(A,B,e.x); P.xy+=(vec2(-d.y,d.x)*e.y+d*(e.x*2.-1.)*.4)*w/W*P.w; P.z-=.0004*P.w; float v=k.y/50.;
 vec3 f=v<1.?mix(vec3(.16,.62,.42),vec3(.93,.76,.12),v):mix(vec3(.93,.76,.12),vec3(.86,.14,.12),clamp((v-1.)/1.5,0.,1.)); c=eil?vec4(.42,.47,.53,.5*C.a):vec4(L>.5?f:C.rgb,C.a); gl_Position=P; }`;
  const FS_BAND = `#version 300 es
precision highp float; precision highp int; precision highp isampler2D; in vec4 c; in vec3 p; flat in float s; uniform isampler2D H; uniform vec4 X; out vec4 o;
float weg(vec2 q){ ivec2 g=textureSize(H,0); int h=texelFetch(H,clamp(ivec2(floor(q/X.x)),ivec2(0),g-1),0).r; return h<-30000?0.:abs(p.z-float(h)*.01); }
void main(){ float a=c.a; if(X.y>0.&&s>.5){ float r=X.y*.85,d=min(weg(p.xy),min(min(weg(p.xy+vec2(r,0.)),weg(p.xy-vec2(r,0.))),min(weg(p.xy+vec2(0.,r)),weg(p.xy-vec2(0.,r))))); a*=d<.2?X.z:X.w; } o=vec4(c.rgb,a); }`;
  const VS_KLOTZ = `#version 300 es
precision highp float; in vec3 p; in vec3 n; uniform mat4 M; uniform vec3 G; uniform vec3 O; out vec3 w; void main(){ w=n; gl_Position=M*vec4(p*G+O,1.); }`;
  const FS_KLOTZ = `#version 300 es
precision highp float; in vec3 w; uniform vec4 F; out vec4 o; void main(){ vec3 n=normalize(w); o=vec4(F.rgb*(.55+.35*max(0.,dot(n,normalize(vec3(-.35,-.6,.75))))+.2*max(0.,n.z)),F.a); }`;

  function maler(cv) {
    cv.style.visibility = 'hidden';          // (until the first picture: an empty one is black)
    const gl = cv.getContext('webgl2', { antialias: true, alpha: false }); if (!gl) return null;
    const prog = (v, f, a) => { const p = gl.createProgram(); [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]].forEach(([t, s]) => { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(x)); gl.attachShader(p, x); }); a.forEach((n, i) => gl.bindAttribLocation(p, i, n)); gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(p)); const u = {}; for (let i = 0, k = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i < k; i++) { const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n); } return { p, u }; };
    const H = prog(VS_HOLZ, FS_HOLZ, ['i']), B = prog(VS_BAND, FS_BAND, ['e', 'a', 'b', 'k']), K = prog(VS_KLOTZ, FS_KLOTZ, ['p', 'n']);
    const puffer = (d, art) => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, d, art || gl.STATIC_DRAW); return b; };
    const attr = (i, b, n, t, st, of, div) => { gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, t, false, st, of); gl.vertexAttribDivisor(i, div || 0); };
    const aus = () => { for (let i = 0; i < 4; i++) { gl.disableVertexAttribArray(i); gl.vertexAttribDivisor(i, 0); } };
    const bE = puffer(new Float32Array([0, -1, 1, -1, 0, 1, 1, 1])), bStrich = gl.createBuffer(); gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1);
    // a box (for the bed and the L-angle) and a round rod (the bit), both from 0 to 1 upwards
    const koerper = (p, n) => ({ p: puffer(new Float32Array(p)), n: puffer(new Float32Array(n)), z: p.length / 3 });
    const kasten = (() => { const v = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], p = [], n = []; [[4, 5, 6, 7, 0, 0, 1], [0, 1, 5, 4, 0, -1, 0], [1, 2, 6, 5, 1, 0, 0], [2, 3, 7, 6, 0, 1, 0], [3, 0, 4, 7, -1, 0, 0]].forEach(q => [0, 1, 2, 0, 2, 3].forEach(i => { p.push(...v[q[i]]); n.push(q[4], q[5], q[6]); })); return koerper(p, n); })();
    const stab = (() => { const p = [], n = [], z = 22; for (let i = 0; i < z; i++) { const a = i / z * 2 * Math.PI, b = (i + 1) / z * 2 * Math.PI, A = [Math.cos(a), Math.sin(a)], C = [Math.cos(b), Math.sin(b)]; [[A, 0], [C, 0], [C, 1], [A, 0], [C, 1], [A, 1]].forEach(([q, h]) => { p.push(q[0], q[1], h); n.push(q[0], q[1], .15); }); [[0, 0], A, C].forEach(q => { p.push(q[0], q[1], 1); n.push(0, 0, 1); }); } return koerper(p, n); })();
    const kegel = (() => { const p = [], n = [], z = 22, u = .07; for (let i = 0; i < z; i++) { const a = i / z * 2 * Math.PI, b = (i + 1) / z * 2 * Math.PI, A = [Math.cos(a), Math.sin(a)], C = [Math.cos(b), Math.sin(b)]; [[A, u, 0], [C, u, 0], [C, 1, 1], [A, u, 0], [C, 1, 1], [A, 1, 1]].forEach(([q, r, h]) => { p.push(q[0] * r, q[1] * r, h); n.push(q[0], q[1], -.7); }); } return koerper(p, n); })();          // (the tip of a pointed bit)
    const k = { gier: -.35, nick: .82, weit: 300, ziel: [100, 60, 0] }; let M = null, auge = null, W = 1, HO = 1, w = null;
    const inv = () => { const cg = Math.cos(k.gier), sg = Math.sin(k.gier), cn = Math.cos(k.nick), sn = Math.sin(k.nick); return { r: [cg, sg, 0], v: [-sg * cn, cg * cn, -sn], o: [-sg * sn, cg * sn, cn] }; };          // right, into the scene, up
    const linse = () => { const f = 1 / Math.tan(.32), as = (cv.clientWidth || 1) / (cv.clientHeight || 1); return as < 1 ? [f, f * as] : [f / as, f]; };
    function matrix() {
      const { r, v, o } = inv(), [fx, fy] = linse(), na = Math.max(1, k.weit * .02), fe = k.weit * 4 + 800;
      auge = [0, 1, 2].map(i => k.ziel[i] - v[i] * k.weit); const d = a => -(a[0] * auge[0] + a[1] * auge[1] + a[2] * auge[2]);
      const zr = [...r, d(r)], zo = [...o, d(o)], zv = [...v, d(v)], a = (fe + na) / (fe - na), b = -2 * fe * na / (fe - na);
      M = new Float32Array(16); for (let i = 0; i < 4; i++) { M[i * 4] = fx * zr[i]; M[i * 4 + 1] = fy * zo[i]; M[i * 4 + 2] = a * zv[i] + (i === 3 ? b : 0); M[i * 4 + 3] = zv[i]; }
    }
    function passend(x0, y0, x1, y1, z0, rand) {          // so near that this box just fits
      k.ziel = [(x0 + x1) / 2, (y0 + y1) / 2, z0 / 2]; const { r, v, o } = inv(), [fx, fy] = linse(); let weit = 40;
      for (const x of [x0, x1]) for (const y of [y0, y1]) for (const z of [z0, 0]) { const p = [x - k.ziel[0], y - k.ziel[1], z - k.ziel[2]], dot = q => q[0] * p[0] + q[1] * p[1] + q[2] * p[2], tief = dot(v); weit = Math.max(weit, Math.abs(dot(r)) * fx / rand - tief, Math.abs(dot(o)) * fy / rand - tief); }
      k.weit = weit;
    }
    function aufBrett(px, py) { matrix(); const { r, v, o } = inv(), [fx, fy] = linse(), b = cv.getBoundingClientRect(), x = ((px - b.left) / b.width * 2 - 1) / fx, y = (1 - (py - b.top) / b.height * 2) / fy, d = [0, 1, 2].map(i => v[i] + r[i] * x + o[i] * y), q = -auge[2] / d[2]; return q > 0 ? [auge[0] + d[0] * q, auge[1] + d[1] * q] : null; }
    function punkt(x, y, z) { if (!M) matrix(); const q = i => M[i] * x + M[4 + i] * y + M[8 + i] * z + M[12 + i], h = q(3); return [(q(0) / h + 1) / 2 * cv.clientWidth, (1 - q(1) / h) / 2 * cv.clientHeight, h > 0]; }
    const tafel = (nr, form, daten, nx, ny) => { const t = gl.createTexture(); gl.activeTexture(gl.TEXTURE0 + nr); gl.bindTexture(gl.TEXTURE_2D, t); for (const [a, v] of [[gl.TEXTURE_MIN_FILTER, gl.NEAREST], [gl.TEXTURE_MAG_FILTER, gl.NEAREST], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, a, v); gl.texImage2D(gl.TEXTURE_2D, 0, form === 's' ? gl.R16I : gl.R8UI, nx, ny, 0, gl.RED_INTEGER, form === 's' ? gl.SHORT : gl.UNSIGNED_BYTE, daten); return t; };
    function lade(d) {          // a new result: its wood, its paths
      if (w) { for (const f of w.felder) { f.tex.forEach(t => gl.deleteTexture(t)); gl.deleteBuffer(f.i); } gl.deleteBuffer(w.seg); }
      w = { nx: d.k.nx, ny: d.k.ny, res: d.k.res, L: d.k.L, B: d.k.B, T: d.k.T }; w.seg = puffer(d.seg);
      w.felder = [d.grund, d.fein].filter(Boolean).map(f => ({ nx: f.nx, ny: f.ny, res: f.res, x0: f.x0, y0: f.y0, l: f.l, b: f.b, tex: [tafel(0, 's', f.h0, f.nx, f.ny), tafel(1, 's', f.soll, f.nx, f.ny), tafel(2, 'u', f.maske, f.nx, f.ny)], i: puffer(Float32Array.from({ length: 2 * (f.nx + 2) }, (_, i) => i)) }));
    }
    // the wood as it is now, in every piece; the laser's colour only in the fine one
    function hoehen(...staende) { staende.forEach((s, i) => { const f = w.felder[i], lade2 = (t, art, daten) => { gl.bindTexture(gl.TEXTURE_2D, t); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, 0, f.nx, f.ny, gl.RED_INTEGER, art, daten); }; if (!f || !s) return; gl.activeTexture(gl.TEXTURE0); lade2(f.tex[0], gl.SHORT, s.h); if (i) lade2(f.tex[2], gl.UNSIGNED_BYTE, s.k); }); }
    const klotz = (q, g, o, f) => { attr(0, q.p, 3, gl.FLOAT, 0, 0); attr(1, q.n, 3, gl.FLOAT, 0, 0); gl.uniform3f(K.u.G, ...g); gl.uniform3f(K.u.O, ...o); gl.uniform4f(K.u.F, ...f); gl.drawArrays(gl.TRIANGLES, 0, q.z); };
    // (r: the bit's radius, 0 = the ribbon is always strong)
    function band(b, von, zahl, farbe, breite, last, hoch, r = 0, dicht = 1) { if (zahl <= 0) return; gl.uniform4f(B.u.X, w.res, r, dicht, last ? .3 : .07); attr(0, bE, 2, gl.FLOAT, 0, 0); attr(1, b, 3, gl.SHORT, 16, von * 16, 1); attr(2, b, 3, gl.SHORT, 16, von * 16 + 6, 1); attr(3, b, 2, gl.UNSIGNED_BYTE, 16, von * 16 + 12, 1); gl.uniform4f(B.u.C, ...farbe); gl.uniform1f(B.u.D, breite); gl.uniform1f(B.u.L, last ? 1 : 0); gl.uniform1f(B.u.Z, hoch); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 4, zahl); }
    // sz: { farbe, wege: [{von, zahl, farbe, alpha, r, ab}], last, rest, fraeser: {x, y, z, r, l, spitz, laser}, striche: [{p: [[x, y]…], farbe, breite, z}] }
    // the device the part is clamped in, and the board under it, as the design has them (werkstatt_spannen.form): corners in 1/50 mm from the part's front left corner, up from its top
    let halter = null;
    function spanne(x) {
      if (halter) halter.teile.forEach(q => { gl.deleteBuffer(q.k.p); gl.deleteBuffer(q.k.n); }); halter = x && { brett: x.brett, ton: [...rgb(x.farbe), 1], teile: x.teile.map(t => { const r = atob(t.p), b = Uint8Array.from(r, c => c.charCodeAt(0)), v = Float32Array.from(new Int16Array(b.buffer), z => z / 50), n = new Float32Array(v.length); for (let i = 0; i < v.length; i += 9) { const a = [0, 1, 2].map(j => v[i + 3 + j] - v[i + j]), c = [0, 1, 2].map(j => v[i + 6 + j] - v[i + j]), q = [a[1] * c[2] - a[2] * c[1], a[2] * c[0] - a[0] * c[2], a[0] * c[1] - a[1] * c[0]], l = Math.hypot(...q) || 1; for (let j = 0; j < 9; j++) n[i + j] = q[j % 3] / l; } return { k: koerper(v, n), ton: [...rgb(t.farbe), 1] }; }) };
    }
    function male(sz) {
      const q = Math.min(devicePixelRatio || 1, 2); W = Math.round(cv.clientWidth * q); HO = Math.round(cv.clientHeight * q); if (!W || !HO) return; if (cv.width !== W || cv.height !== HO) { cv.width = W; cv.height = HO; }
      matrix(); gl.viewport(0, 0, W, HO); const g = getComputedStyle(cv).getPropertyValue('--fpl-grund').trim() || '#f1f3f5', dunkel = parseInt(g.slice(1, 3), 16) < 90, grund = rgb(g), bett = dunkel ? [.2, .21, .23] : [.72, .74, .76];
      cv.style.visibility = ''; gl.clearColor(...grund, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST); if (!w) return;
      gl.useProgram(K.p); gl.uniformMatrix4fv(K.u.M, false, M); const T0 = -w.T;
      if (halter) { const [bx, by, bl, bb, bz, bh] = halter.brett; klotz(kasten, [bl, bb, Math.max(2, bh)], [bx, by, bz - Math.max(2, bh)], halter.ton); halter.teile.forEach(x => klotz(x.k, [1, 1, 1], [0, 0, 0], x.ton)); aus(); } else klotz(kasten, [w.L + 30, w.B + 30, 2], [-15, -15, T0 - 2.2], [...bett, 1]); if (!halter && !sz.frei) klotz(kasten, [5, w.B * .6, 4.5], [-5.2, -5.2, T0], [.19, .43, .86, 1]); if (!halter && !sz.frei) klotz(kasten, [w.L * .4, 5, 4.5], [-5.2, -5.2, T0], [.19, .43, .86, 1]); aus();          // (the L-angle: where the board's corner goes. A part in a device has none: there stands the device, on its own board)
      gl.useProgram(H.p); gl.uniformMatrix4fv(H.u.M, false, M); gl.uniform1i(H.u.H, 0); gl.uniform1i(H.u.S, 1); gl.uniform1i(H.u.K, 2); gl.uniform3f(H.u.F, ...rgb(sz.farbe)); gl.uniform3f(H.u.U, ...bett.map(v => v * .72)); gl.uniform1f(H.u.R, sz.rest ? 1 : 0); gl.uniform1f(H.u.Q, sz.metall ? 1 : 0); gl.uniform1f(H.u.A, halter ? 1 : 0);          // (metal has no grain, and it shines)
      const lupe = w.felder[1];
      for (const f of [...w.felder].reverse()) {          // (the coarse one last: its texture is the one the ribbons look at afterwards)
        gl.uniform2i(H.u.G, f.nx, f.ny); gl.uniform4f(H.u.P, f.res, f.l, f.b, w.T); gl.uniform3f(H.u.O, f.x0, f.y0, f === lupe ? 1 : 0); gl.uniform4f(H.u.N, ...(lupe && f !== lupe ? [lupe.x0 + .5, lupe.y0 + .5, lupe.x0 + lupe.l - .5, lupe.y0 + lupe.b - .5] : [0, 0, 0, 0]));
        f.tex.forEach((t, i) => { gl.activeTexture(gl.TEXTURE0 + i); gl.bindTexture(gl.TEXTURE_2D, t); }); attr(0, f.i, 1, gl.FLOAT, 0, 0); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 2 * (f.nx + 2), f.ny + 1); aus();
      }
      if (sz.fraeser && !sz.fraeser.laser) { const f = sz.fraeser, s = f.spitz || 0, ton = f.ton || [.5, .54, .58, 1]; gl.useProgram(K.p); if (s) klotz(kegel, [f.r, f.r, s], [f.x, f.y, f.z], [.74, .78, .82, 1]); klotz(stab, [f.r, f.r, f.l - s], [f.x, f.y, f.z + s], [.74, .78, .82, 1]); klotz(stab, [Math.max(f.r, 3), Math.max(f.r, 3), 16], [f.x, f.y, f.z + f.l], ton); aus(); }
      gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.useProgram(B.p); gl.uniformMatrix4fv(B.u.M, false, M); gl.uniform2f(B.u.W, W, HO); gl.uniform1i(B.u.H, 0); gl.depthMask(false);
      if (sz.fraeser && sz.fraeser.laser) { const f = sz.fraeser; gl.useProgram(K.p); klotz(stab, [.35, .35, 5], [f.x, f.y, f.z], [.95, .16, .12, 1]); klotz(stab, [11, 11, 26], [f.x, f.y, f.z + 5], [...(f.ton || [.2, .22, .25]).slice(0, 3), .4]); aus(); gl.useProgram(B.p); }          // (the laser's housing stays 5 mm over the wood; one looks through it at the letters)
      const jemm = linse()[1] * HO / 2 / k.weit;          // (pixels per mm: rows closer than their ribbon let the wood shine through)
      sz.wege.forEach(v => band(w.seg, v.von, v.zahl, [...rgb(v.farbe), v.alpha], 1.5 * q, sz.last, .1, v.r, klemm(jemm * v.ab / (1.5 * q) * .8, .16, 1)));
      for (const s of sz.striche) { const n = s.p.length - 1, a = new Int16Array(n * 8), c = new Uint8Array(a.buffer); for (let i = 0; i < n; i++) { a.set([...s.p[i], s.z || 0, ...s.p[i + 1], s.z || 0].map(v => Math.round(v * 100)), i * 8); c[i * 16 + 12] = 1; } gl.bindBuffer(gl.ARRAY_BUFFER, bStrich); gl.bufferData(gl.ARRAY_BUFFER, a, gl.DYNAMIC_DRAW); band(bStrich, 0, n, s.farbe, s.breite * q, false, .3); }
      gl.depthMask(true); gl.disable(gl.BLEND); aus();
    }
    return { k, male, spanne, lade, hoehen, passend, aufBrett, punkt, achsen: inv, leer() { w = null; male({}); }, weg() { const x = gl.getExtension('WEBGL_lose_context'); if (x) x.loseContext(); } };
  }

  // ---------------- the page
  let offen = false;
  async function aufmachen(was) {
    const haupt = typeof was === 'string' ? was : was && (was.teil || was.id); if (offen || !haupt) return; offen = true;
    let teil = haupt; const UNTEN = '~unten', unterseite = () => !!teil && teil.endsWith(UNTEN), lagen = () => (d && d.plan && d.plan.lagen_n) || 0;          // (teil: the side in front. The one below is a separate plan to this page, with the part's key and this behind it)
    const box = el('section', 'sl fpl'), kopf = el('header', 'sl-kopf'), buehne = el('div', 'sl-buehne'), cv = el('canvas', 'sl-cv'), info = el('div', 'sl-info'), marken = el('div', 'fpl-marken'), zeit = el('div', 'fpl-zeit'), tafel = el('div', 'sl-tafel'), titel = el('b', '', (was && was.name) || 'Fräsplan');
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', 'Fräsplan'); marken.setAttribute('aria-live', 'off');
    let M = null, tot = false, rahmen = 0, warteuhr = 0, planuhr = 0, spieluhr = 0;
    const zu = S.schicht(() => { tot = true; offen = false; clearTimeout(seitenuhr); clearTimeout(warteuhr); clearTimeout(planuhr); cancelAnimationFrame(spieluhr); if (M) M.weg(); box.remove(); removeEventListener('resize', neu); removeEventListener('pointerup', frei); removeEventListener('pointercancel', frei); if (window.VibeFertigen) VibeFertigen.holen(); });
    const vor = knopf('sl-zu', '↶', '', () => schritt(-1), 'Rückgängig'), nach = knopf('sl-zu', '↷', '', () => schritt(1), 'Wiederholen'); vor.disabled = nach.disabled = true;
    kopf.append(knopf('sl-zu', 'zurueck', '', zu, 'Schließen'), titel, vor, nach); const seiten = el('div', 'fpl-seiten'); seiten.hidden = true; kopf.append(seiten); buehne.append(cv, marken, info); box.append(kopf, buehne, zeit, tafel); document.body.append(box);
    // the panel: four places that are refilled one by one, so the field being typed in never moves
    const werk = el('div', 'sl-werk'), funde = el('div', 'fpl-funde'), schritte = el('div', 'fpl-schritte'), sagt = el('div', 'fpl-sagt'), fuss = el('div', 'fpl-fuss'); tafel.append(el('p', 'sl-warte', 'Lädt …'));
    // (what comes before the first path: the device, the board under it, the holes, putting it on. Reckoned by the server for the plan as it stands: vibe-spannen.js)
    let spannN = ''; const spannen = window.VibeSpannen ? VibeSpannen.karte({ holen: () => T().call('cam/spannen?teil=' + enc(teil)), da: halterung, wahl: async platte => { await aendere([{ was: 'auf', platte }]); }, drucken: ids => window.VibeSlicer && VibeSlicer.auf({ teile: ids }),
      loecher: async () => { try { const r = await T().call('cam/spannen', { teil }); location.href = '/werkstatt#opfer=' + enc(r.id); } catch (e) { T().toast(e.message, 6000); } } }) : null;
    try { M = maler(cv); } catch (e) { console.error(e); }
    if (!M) { tafel.replaceChildren(el('p', 'sl-warte', 'Dieser Browser kann kein 3D zeigen.')); zeit.hidden = true; return; }

    let d = null, w = null, laeufe = [], geladen = '', solo = '', t = 0, spielt = false, oben = false, wege = true, last = false, modus = '', geist = null, stege = null, minutenVorher = null, zieht = false, spaeter = false, eigen = false, wartenr = 0, runde = 0;
    let F = null, entwurf = null, textort = null, wortmerk = {}, tippuhr = 0, seitenuhr = 0;          // (the letters, once a step writes · what is being typed: { id, text, hoehe } · where the finger holds the words: { id, x, y } on the part)
    const erg = () => (d && d.ergebnis) || null, plan = () => d.plan, ops = () => (d && d.plan ? d.plan.operationen : []), op = id => ops().find(o => o.id === id), bit = o => d.fraeser.find(f => f.id === (o.werkzeug || (((erg() || {}).operationen || {})[o.id] || {}).werkzeug)), flach = f => !f.typ || f.typ === 'flach', lasert = o => o.art === 'beschriften' && o.wie === 'laser', cut = () => ops().find(o => o.art === 'freischneiden' && o.an);
    const wort = s => (d && d.stoff && d.stoff !== 'holz' ? s.replace(/anderes Holz/g, 'anderes Material').replace(/\bBrett\b/g, 'Werkstück').replace(/\bHolz\b/g, 'Material') : s);          // (on metal and plastic it is no board and no wood: cam_metall.worte)
    const rechnet = () => { const r = d && d.job && d.job.rechnet; return r && r.z === 'laeuft' ? r : null; };
    const farbe = o => (lasert(o) ? FARBE.laser : FARBE[o.art] || '#7a828a'), holzfarbe = () => (plan().brett && /^#[0-9a-f]{6}$/i.test(plan().brett.farbe || '') ? plan().brett.farbe : HOLZ.find(h => h[0].test((plan().material.name || '') + ' '))[1]);

    // ---- where the bit is at time t: the move it is on and how far
    function stelle(s) { let a = 1, b = w.n - 1; while (a < b) { const m = (a + b) >> 1; if (w.t[m] < s) a = m + 1; else b = m; } const l = w.t[a] - w.t[a - 1]; return { p: a, f: l > 0 ? klemm((s - w.t[a - 1]) / l, 0, 1) : 1 }; }
    const spanne = id => { const q = w && w.k.ops.find(o => o.id === id); return q ? [w.t[q.von], w.t[q.bis - 1]] : null; };
    const radius = id => { const r = (erg().operationen || {})[id], f = r && d.fraeser.find(x => x.id === r.werkzeug); return r && r.d ? r.d / 2 : f ? f.d / 2 : 1.6; };          // (the bit this result was computed with, not the one just tapped)
    // the part's own frame (this side up, not turned) <-> the board
    function rahmenwerk(g) {
      const a = (g.drehung || 0) * Math.PI / 180, c = Math.cos(a), s = Math.sin(a), alle = erg().umriss.flatMap(u => u.p); let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
      for (const [x, y] of alle) { const u = x * c - y * s, v = x * s + y * c; if (u < x0) x0 = u; if (u > x1) x1 = u; if (v < y0) y0 = v; if (v > y1) y1 = v; }
      return { l: x1 - x0, b: y1 - y0, hin: ([x, y]) => [x * c - y * s - x0 + g.x, x * s + y * c - y0 + g.y], her: ([x, y]) => [(x - g.x + x0) * c + (y - g.y + y0) * s, -(x - g.x + x0) * s + (y - g.y + y0) * c] };
    }
    const platz = g => { const e = erg(), r = rahmenwerk(g), b = plan().brett; return { x: [e.rand, Math.max(e.rand, Math.min(b.L - r.l - e.kanal - 3, e.weit[0] - r.l - e.kanal))], y: [e.rand, Math.max(e.rand, Math.min(b.B - r.b - (e.hinten || e.kanal + 3), e.weit[1] - r.b - e.kanal))], r }; };

    // (the bits are numbered as the runner does it: in the order they come)
    const nummer = id => { const l = [...new Set(w.k.ops.map(q => op(q.id)).filter(o => o && !lasert(o) && o.art !== 'laser').map(o => (bit(o) || {}).id).filter(Boolean))], i = l.indexOf((bit(op(id)) || {}).id); return i < 0 ? null : i + 1; };
    const wzSchild = window.VibeFraeser.schild(() => neu()); marken.after(wzSchild); const schildern = z => { const f = z.fraeser; if (!f || !f.wer) { wzSchild.zeig(null); return; } const [x, y, vorn] = M.punkt(f.x, f.y, f.z + (f.laser ? 31 : f.l + 16)); wzSchild.zeig(vorn ? f.wer : null, x / marken.clientWidth, y / marken.clientHeight); };
    function szene() {
      const e = erg(), p = w && stelle(t), alt = !d.frisch || !!geist, z = { farbe: holzfarbe(), frei: !!lagen(), metall: !!d.stoff && d.stoff !== 'holz', wege: [], last, rest: !!w && t >= w.ganz - .01 && !solo, striche: [], fraeser: null }; if (!w) return z;
      if (wege && !modus) w.k.ops.forEach(q => { const o = op(q.id) || { art: (e.ops || {})[q.id] }; if ((solo && solo !== q.id) || (o.art === 'beschriften' && w.fein && (!solo || lasert(o)))) return; z.wege.push({ von: w.wo[q.von], zahl: Math.min(w.wo[q.bis], w.wo[p.p] + (p.f >= 1 ? 1 : 0)) - w.wo[q.von], farbe: farbe(o), alpha: alt ? .3 : .95, r: ((e.operationen[q.id] || {}).form || {}).winkel ? 0 : radius(q.id), ab: o.art === 'waende' || o.art === 'freischneiden' ? 9 : (o.ae || 1) * (solo ? 1.7 : 1) }); });
      if (t > 0 && t < w.ganz - .01 && !(!spielt && soloText() && Math.abs(t - (spanne(solo) || [0, 0])[1]) < .02)) { const i = p.p, mix = a => (a[i - 1] + (a[i] - a[i - 1]) * p.f) / 100, id = w.k.ops[w.op[i]].id, f = op(id) && bit(op(id)); z.fraeser = { x: mix(w.x), y: mix(w.y), z: mix(w.z), r: radius(id), spitz: f && f.winkel ? Math.min(9, (f.d - f.spitze) / 2 / Math.tan(f.winkel * Math.PI / 360)) : 0, l: f ? (f.winkel ? 14 : f.l) : (e.operationen[id] || {}).l || 20, laser: !!op(id) && (lasert(op(id)) || op(id).art === 'laser') }; const g = z.fraeser.laser ? { art: 'laser', name: 'Lasermodul', farbe: '#c8372d' } : f && { ...f, art: 'fraeser', T: nummer(id) }; z.fraeser.wer = g; z.fraeser.ton = g && window.VibeFraeser.farbe(g) ? [...rgb(window.VibeFraeser.farbe(g)), 1] : null; }
      for (const o of schreibt()) {          // (the words' outlines: while they are being edited, and where nothing is burnt or cut yet)
        const x = worte(o), hier = solo === o.id || !!(textort && textort.id === o.id); if (!x || (!hier && modus !== 'lage' && d.frisch && (e.operationen || {})[o.id])) continue; x.linien.forEach(l => z.striche.push({ p: l, z: x.z, farbe: hier ? [.18, .43, .88, 1] : [.35, .2, .1, .9], breite: hier ? 1.8 : 1.4 })); if (hier) x.hilfe.forEach(l => z.striche.push({ p: l, z: x.z, farbe: [.9, .2, .45, .9], breite: 1.2 }));
      }
      if (geist || modus === 'lage') { const r = rahmenwerk(geist || e.lage); e.umriss.forEach(u => { const l = u.p.map(r.hin); l.push(l[0]); z.striche.push({ p: l, farbe: [.18, .43, .88, 1], breite: u.aussen ? 3 : 1.6 }); }); }
      return z;
    }
    // ---- the words, drawn here from the same letters the runner cuts: while typing, and while a finger moves them
    const schreibt = () => ops().filter(o => o.art === 'beschriften' && o.an), liegt = o => ((erg() || {}).schrift || {})[o.id] || {};
    const mitteTeil = () => { const e = erg(), r = rahmenwerk(e.lage); return r.her([e.lage.x + r.l / 2, e.lage.y + r.b / 2]); };
    function ortVon(o) { const s = liegt(o); return textort && textort.id === o.id ? [textort.x, textort.y] : o.x != null ? [o.x, o.y] : s.x != null ? [s.x, s.y] : mitteTeil(); }
    function worte(o) {          // -> { linien on the board, z, box, … } or null
      const e = erg(); if (!e || !F) { if (!F) ladeSchrift(); return null; }
      const s = liegt(o), hand = entwurf && entwurf.id === o.id ? entwurf : {}, text = hand.text != null ? hand.text : o.text, h = hand.hoehe || o.hoehe || s.hoehe || klemm((e.teil || [60])[0] / Math.max(3, text.length * 1.3), 4, 20), dreh = o.drehung != null ? o.drehung : s.drehung || 0, [x, y] = ortVon(o), g = geist || e.lage, fang = (textort && textort.id === o.id && textort.fang) || [];
      const k = JSON.stringify([text, o.schrift, h, dreh, x, y, g, o.rahmen, (s.linie || []).length, fang]); if (wortmerk[o.id] && wortmerk[o.id].k === k) return wortmerk[o.id];
      const r = rahmenwerk(g), satz = setze(F, F[o.schrift] ? o.schrift : 'schlicht', text, h), [c, i] = [[1, 0], [0, 1], [-1, 0], [0, -1]][Math.round(dreh / 90) % 4], leg = ([a, b]) => r.hin([a * c - b * i + x, a * i + b * c + y]), linien = satz.linien.map(l => l.map(leg)), m = [g.x + r.l / 2, g.y + r.b / 2];
      if (o.rahmen) (s.linie || []).forEach(l => linien.push(l.map(r.hin)));
      return wortmerk[o.id] = { k, linien, z: s.z || 0, box: satz.box, leg, hoehe: h, hilfe: [...(fang[0] ? [[[m[0], g.y], [m[0], g.y + r.b]]] : []), ...(fang[1] ? [[[g.x, m[1]], [g.x + r.l, m[1]]]] : [])] };
    }
    function ladeSchrift() { if (!schreibt().length) return; holeSchriften().then(x => { if (tot || F) return; F = x; if (haelt()) spaeter = true; else malSchritte(); neu(); }).catch(e => T().toast(e.message, 5000)); }
    const soloText = () => { const o = solo && !modus && op(solo); return o && o.art === 'beschriften' && o.an && !o.gravur ? o : null; };          // (what the design has drawn lies where the design has it)
    function imText(b) {          // is the finger on the words being edited?
      const o = soloText(), x = o && worte(o); if (!x || !x.linien.length) return null; const q = x.box, e = [[q[0], q[1]], [q[2], q[1]], [q[2], q[3]], [q[0], q[3]]].map(x.leg), u = e.map(p => p[0]), v = e.map(p => p[1]), l = 5; return b[0] > Math.min(...u) - l && b[0] < Math.max(...u) + l && b[1] > Math.min(...v) - l && b[1] < Math.max(...v) + l ? o : null;
    }
    function schiebText(o, bx, by) {          // the finger moves them; close to the middle of the part they snap there
      const g = erg().lage, r = rahmenwerk(g), m = [g.x + r.l / 2, g.y + r.b / 2], fang = [Math.abs(bx - m[0]) < 1.6, Math.abs(by - m[1]) < 1.6], [x, y] = r.her([klemm(fang[0] ? m[0] : bx, g.x, g.x + r.l), klemm(fang[1] ? m[1] : by, g.y, g.y + r.b)]); textort = { id: o.id, x: +x.toFixed(2), y: +y.toFixed(2), fang }; neu();
    }
    const neu = () => { if (!rahmen && !tot) rahmen = requestAnimationFrame(() => { rahmen = 0; if (tot || !d || !d.plan) return; const z = szene(); M.male(z); marken2(); schildern(z); }); };
    addEventListener('resize', neu); if (window.ResizeObserver) new ResizeObserver(() => { if (eigen || zieht) neu(); else blick(); }).observe(buehne);
    function blick() { if (!w) return; eigen = false; if (oben) { M.k.gier = 0; M.k.nick = Math.PI / 2 - .0005; } else { M.k.gier = -.35; M.k.nick = .82; } M.passend(-7, -7, w.k.L + 3, w.k.B + 3, -w.k.T, oben ? .94 : .97); neu(); }
    function vonOben(an) { if (oben === an) return; oben = an; malWerk(); blick(); }
    function setzeZeit(s) { t = klemm(s, 0, w.ganz); const p = stelle(t); M.hoehen(...laeufe.map((l, i) => { const f = [w.grund, w.fein][i]; return t <= 0 ? { h: f.h0, k: f.maske } : l.bei(p.p, p.f); })); malZeit(); neu(); }

    // ---- fetching: the state, the paths, and what is being computed
    async function hol() {
      const wo = teil; try { const x = await T().call('cam?teil=' + enc(wo)); if (wo === teil) nimm(x); } catch (e) { if (wo !== teil) return; if (wo === haupt || !d) throw e; zeigSeite(haupt); }          // (the side below is gone: an undo, or the words)
    }
    // the other side of the board: the same page shows that one then
    async function zeigSeite(neueSeite, art) {
      if (neueSeite === teil && !art) return; if (neueSeite !== teil) { teil = neueSeite; halt(); clearTimeout(warteuhr); clearTimeout(planuhr); clearTimeout(tippuhr); wartenr++; solo = modus = geladen = ''; geist = stege = textort = entwurf = gezeigt = minutenVorher = null; wortmerk = {}; laeufe = []; w = null; sagt.replaceChildren(); schritte.replaceChildren(); malSeiten(); }
      try { await hol(); if (!tot && (art || (!d.frisch && !rechnet() && !(d.job.rechnet && d.job.rechnet.z === 'fehler')))) await rechne(art || 'schau'); } catch (e) { T().toast(e.message, 6000); }
    }
    async function wende(an) { try { const r = await T().call('cam/aendern', { teil: haupt, edits: [{ was: 'wenden', zahl: an ? 1 : 0 }] }); if (teil === haupt) nimm(r); await zeigSeite(an ? haupt + UNTEN : haupt); if (!an && !d.frisch && !rechnet()) await rechne('schau'); } catch (e) { T().toast(e.message, 6000); } }
    function malSeiten() {          // in the order they are milled, each with its tick; between them how the board is turned
      const l = (d && d.seiten) || []; seiten.hidden = !l.length; seiten.classList.toggle('lagen', l.some(q => q.ganz)); seiten.classList.toggle('gaenge', !!d.eine_mappe); seiten.replaceChildren(); clearTimeout(seitenuhr); if (!l.length) return;
      l.forEach((s, i) => { const b = el('button', ''); b.type = 'button'; b.setAttribute('aria-pressed', String(s.teil === teil)); b.append(el('span', '', l.some(q => q.ganz) ? s.name : (i + 1) + ' ' + s.name)); if (s.rechnet) b.append(el('i', 'fpl-dreht')); else if (s.geprueft) b.append(S.sym(s.ok ? 'circle-check' : 'ban')); b.onclick = () => zeigSeite(s.teil); seiten.append(b); if (!i && l.some(q => q.unten)) seiten.append(knopf('fpl-wbtn', 'rotate-3d', '', wendeblatt, wort('So wird das Brett gewendet'))); });
      if (l.some(s => s.rechnet && s.teil !== teil)) seitenuhr = setTimeout(() => { if (!tot && !haelt()) hol().catch(() => {}); }, 3000);
    }
    function wendeblatt() {          // the board turns in front of the viewer: what is behind comes to the front, left stays left
      const b = S.blatt(wort('Brett wenden')), p = plan(), r = p.brett, e = erg(), v = el('div', 'fpl-wende'), karte = el('div', 'fpl-karte'); b.box.classList.add('sl', 'fpl-blatt'); v.setAttribute('aria-hidden', 'true'); v.style.setProperty('--v', r.B / r.L); v.style.setProperty('--holz', holzfarbe());
      [['vorn', 'Unterseite'], ['hinten', 'Oberseite']].forEach(([k, n]) => { const s = el('div', 'fpl-kseite ' + k); s.append(el('b', '', n), el('i')); karte.append(s); }); v.append(el('span', 'fpl-winkel'), karte);
      const l = el('ol', 'fpl-schrittfolge'); ['Zuerst kommt die Unterseite dran.', 'Fass das Brett hinten an und leg es nach vorn um. Links bleibt links.', 'Die rote Kante liegt jetzt vorn am Winkel. Kleb das Brett neu fest.', 'Dann kommt die Oberseite, dabei wird das Teil ausgeschnitten.'].forEach(t => l.append(el('li', '', wort(t))));
      const m = el('p', 'fpl-klein', 'Die Breite muss auf 0,2 mm stimmen: ' + komma(r.B, 1) + ' mm.'), auf = e && e.aufliegen; b.leib.append(v, l, m); if (auf != null && auf < .6) b.leib.append(el('p', 'fpl-klein', 'Das Teil liegt dann nur auf ' + Math.round(auf * 100) + ' % seiner Fläche. Leg passende Reststücke in die Taschen.'));
      const k = el('div', 'sl-kn'); k.append(knopf('sl-neben', 'layers', 'Breite ändern', () => { b.zu(); setTimeout(async () => { if (unterseite()) await zeigSeite(haupt); brettblatt(); }, 180); }), knopf('sl-neben', 'trash-2', 'Nur von oben', () => { b.zu(); wende(false); })); b.leib.append(k);
    }
    // what is being held (a slider, a tab, a step, a number being typed) is not rebuilt under the finger: it waits until release
    const haelt = () => { const a = document.activeElement; return zieht || !!(a && /^text/.test(a.type || '') && schritte.contains(a)); };
    const frei = () => { zieht = false; if (spaeter) setTimeout(() => { if (!tot && spaeter && !haelt()) { spaeter = false; male(); } }, 80); };
    schritte.addEventListener('pointerdown', e => { if (e.target && e.target.type === 'range') zieht = true; }); schritte.addEventListener('focusout', () => { if (!zieht) frei(); }); addEventListener('pointerup', frei); addEventListener('pointercancel', frei);
    let halterForm = null; async function halterung(s) {          // (the device in the picture, on the chosen board)
      if (!s || s.brett || !s.halter) { M.spanne(null); neu(); return; } try { if (!halterForm) halterForm = await T().call('cam/spannen/form?teil=' + enc(haupt)); } catch { return; } if (tot || !halterForm.teile) return; const e = s.platte, [px, py] = e.bild.stueck, f = e.form || {}; M.spanne({ brett: [-px, -py, f.l || f.d || 300, f.b || f.d || 210, halterForm.oben, f.h || 0], farbe: /^#[0-9a-f]{6}$/i.test(e.farbe) ? e.farbe : '#cdb48c', teile: halterForm.teile }); neu();
    }
    function nimm(x) { if (tot) return; d = x; if (spannen && d.plan && d.plan.operationen && spannN !== teil + '|' + d.n) { spannN = teil + '|' + d.n; spannen.neu(); } titel.textContent = d.teil.name; if (!zieht) stege = null; if (!zug) textort = null; if (!modus) geist = null; if (entwurf && !haelt()) entwurf = null; male(); const e = erg(); if (e && e.h && e.h !== geladen) wegeLaden(e.h).catch(f => T().toast(f.message, 6000)); if (rechnet() || (d.job.redet && d.job.redet.z === 'laeuft')) warte(); if (gibt()) warteGabe(); }
    async function wegeLaden(h) {
      geladen = h; const r = await fetch('/p/' + pid + '/vibe/cam/bahn?teil=' + enc(teil) + '&h=' + h); if (!r.ok) { geladen = ''; throw Error((await VibeJson(r)).error || 'Die Wege ließen sich nicht laden.'); }
      const x = lies(await auspacken(await r.arrayBuffer())); if (tot || geladen !== h) return; const erstes = !w, gross = w && (w.k.L !== x.k.L || w.k.B !== x.k.B), anteil = w && t < w.ganz - .01 ? t / w.ganz : 1; w = x; halt();
      laeufe = [w.grund, w.fein].filter(Boolean).map(f => holzlauf(w, f, w.k.ops.map(q => radius(q.id)), w.k.ops.map(q => form((erg().operationen[q.id] || {}).form, f.res)))); M.lade(w); if (erstes || gross) blick(); malBand(); malMarken();
      const ende = () => { const s = solo && spanne(solo); setzeZeit(s ? s[1] : anteil * w.ganz); }, eile = laeufe, rechne = () => { if (tot || eile !== laeufe) return; if (eile.every(l => l.weiter(10))) ende(); else requestAnimationFrame(rechne); }; rechne(); neu();
    }
    async function warte() {
      clearTimeout(warteuhr); if (tot) return; const ich = ++wartenr; let j; try { j = await T().call('cam/job?teil=' + enc(teil)); } catch { if (ich === wartenr) warteuhr = setTimeout(warte, 3000); return; } if (tot || !d || ich !== wartenr) return;
      const vorher = d.job.rechnet, r = j.rechnet; d.job = j; if (r && r.z === 'laeuft') { if (d.plan) { malInfo(); malFuss(); } else male(); warteuhr = setTimeout(warte, r.seit < 40 ? 900 : 2500); return; }
      if (r && r.z === 'fehler') { male(); return; } const weg = !r && vorher && vorher.z === 'laeuft';          // (weg: the server was started anew in the middle)
      if (weg || (r && r.z === 'fertig' && (!vorher || vorher.z !== 'fertig' || !d.frisch))) { const e = erg(); if (r) minutenVorher = e && e.minuten; await hol(); if (d.frisch) runde = 0; else if (!rechnet() && runde++ < 3) rechne(weg ? vorher.art : 'schau'); }
    }
    async function rechne(art) { clearTimeout(planuhr); const wo = teil; try { const j = await T().call('cam/rechnen', { teil, art: art || 'schau' }); if (wo !== teil || tot) return; d.job = Object.assign({}, d.job, j); if (!rechnet()) { await hol(); return; } malInfo(); malFuss(); warte(); } catch (e) { T().toast(e.message, 7000); } }
    async function aendere(edits) {          // the change: sent to the server, then computed automatically a moment later
      runde = 0; const wo = teil; try { const e = erg(); if (e && d.frisch) minutenVorher = e.minuten; const r = await T().call('cam/aendern', { teil, edits }); if (wo !== teil || tot) return; if (r.sagt && r.sagt.length) T().toast(r.sagt.join(' '), 6000); geist = null; nimm(r); if (!r.frisch) { clearTimeout(planuhr); planuhr = setTimeout(() => rechne('schau'), 450); } }
      catch (e) { T().toast(e.message, 6000); geist = null; stege = null; male(); neu(); }
    }
    async function schritt(r) { const l = d.versionen.map(v => v.n), i = l.indexOf(d.n) + r; if (i < 0 || i >= l.length) return; try { const x = await T().call('cam/zurueck', { teil, n: l[i] }); if (x.teil.id !== teil) { await zeigSeite(x.teil.id); return; } nimm(x); if (!d.frisch) rechne('schau'); } catch (e) { T().toast(e.message, 5000); } }

    // ---- the slider: the bit runs, the wood goes
    const regler = el('input', 'fpl-regler'), uhrzeit = el('output'), spiel = knopf('fpl-spiel', 'play', '', () => (spielt ? halt() : los()), 'Abspielen'), bandz = el('div', 'fpl-band'); regler.type = 'range'; regler.min = 0; regler.max = 2000; regler.value = 2000; regler.setAttribute('aria-label', 'Zeit');
    { const m = el('div', 'fpl-mitte'); m.append(regler, bandz); zeit.append(spiel, m, uhrzeit); }
    regler.oninput = () => { if (!w) return; halt(); setzeZeit(regler.value / 2000 * w.ganz); };
    function malZeit() { if (!w) return; if (document.activeElement !== regler || spielt) regler.value = Math.round(t / w.ganz * 2000); uhrzeit.textContent = uhr(t); }
    function malBand() { bandz.replaceChildren(...w.k.ops.map(q => { const i = el('i'), s = w.t[q.bis - 1] - w.t[q.von], o = op(q.id) || { art: (erg().ops || {})[q.id] }; i.style.flexGrow = Math.max(s, w.ganz * .004); i.style.background = farbe(o); return i; })); }
    function los() { if (!w) return; const [von, bis] = (solo && spanne(solo)) || [0, w.ganz], tempo = (bis - von) / (solo ? 14 : 40); if (t >= bis - .01) setzeZeit(von); spielt = true; malSpiel(); let zuletzt = performance.now(); const lauf2 = jetzt => { if (!spielt || tot) return; setzeZeit(Math.min(bis, t + (jetzt - zuletzt) / 1000 * tempo)); zuletzt = jetzt; if (t >= bis - .01) halt(); else spieluhr = requestAnimationFrame(lauf2); }; spieluhr = requestAnimationFrame(lauf2); }
    function halt() { if (!spielt) return; spielt = false; cancelAnimationFrame(spieluhr); malSpiel(); }
    function malSpiel() { spiel.replaceChildren(S.sym(spielt ? 'pause' : 'play')); spiel.setAttribute('aria-label', spielt ? 'Anhalten' : 'Abspielen'); }

    // ---- what lies over the picture: numbers, warnings to tap, tabs to drag, where the height is probed
    const ERNST = { stopp: 'ban', warnung: 'triangle-alert', hinweis: 'info', tipp: 'lightbulb' };
    function malInfo() {
      info.replaceChildren(); if (!d) return; const e = erg(), r = rechnet(), zeig = (c, s, i) => { const x = el('span', c); if (i) x.append(S.sym(i)); x.append(el('span', '', s)); info.append(x); return x; };
      if (e && e.minuten) { const x = zeig(d.frisch ? '' : 'alt', dauer(e.minuten), 'clock'), m = minutenVorher != null && d.frisch ? Math.round(e.minuten - minutenVorher) : 0; if (m) x.append(el('em', m < 0 ? 'gut' : '', (m < 0 ? '−' : '+') + Math.abs(m))); }
      if (r) zeig('hin', (r.art === 'voll' ? 'Prüft ' : 'Rechnet ') + uhr(r.seit)); else if (e && d.frisch && e.geprueft) zeig(e.ok ? 'gut' : 'warn', e.ok ? 'Geprüft' : 'Geht so nicht', e.ok ? 'check' : 'ban');
      if (last) zeig('fpl-legende', 'wenig bis zu viel'); if (modus === 'lage' && e) { const g = geist || e.lage; zeig('hin', komma(g.x) + ' von links · ' + komma(g.y) + ' von vorn'); }
    }
    let knoten = [];
    // where they are on the screen. Two closer than a fingertip would lie on each other and neither could be hit: the one that matters more stays (rang), the other comes back on zooming in
    const NAH = 34;
    function marken2() { const da = []; for (const k of knoten) { const [x, y, vorn] = M.punkt(...k.ort); if (k.still) { k.n.hidden = !vorn; k.n.style.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px)'; continue; } k.n.hidden = !vorn || (!k.fest && da.some(p => Math.hypot(p[0] - x, p[1] - y) < NAH)); if (!k.n.hidden) da.push([x, y]); k.n.style.transform = 'translate(' + x.toFixed(1) + 'px,' + y.toFixed(1) + 'px)'; } }
    function malMarken() {
      if (zieht) { spaeter = true; return; } knoten = []; marken.replaceChildren(); const e = erg(); if (!e || !w) return; const c = cut(); box.classList.toggle('stegauf', !!c && c.halten === 'stege' && solo === c.id); const dazu = (n, ort, rang) => { n.type = 'button'; marken.append(n); knoten.push({ n, ort, rang }); return n; };
      if (e.antasten && !modus) dazu(knopf('fpl-tast', '', '', () => T().toast(wort('Hier tastet die Fräse die Höhe vom Brett an.'), 4000), 'Antaststelle'), [...e.antasten, 0], 6);
      if (d.frisch && !modus) e.funde.forEach(f => { if (f.stufe !== 'stopp' && f.stufe !== 'warnung' && f !== gezeigt) return; f.orte.forEach(o => dazu(knopf('fpl-mark ' + f.stufe, ERNST[f.stufe], '', () => fund(f), f.text), o, f === gezeigt ? 1 : f.stufe === 'stopp' ? 2 : 3)); });
      if (c && c.halten === 'stege' && modus !== 'lage' && (solo === c.id || !solo)) { if (!stege) stege = e.stege.map(s => ({ x: s.x, y: s.y, breite: s.breite, hoehe: s.hoehe, innen: s.innen })); const wo = s => [s.x, s.y, -w.k.T + s.hoehe];
        // moved only while their step is open. Elsewhere a finger that wants to turn the board could end up holding one of them (two handles once wandered off unnoticed)
        if (solo === c.id) stege.forEach((s, i) => greif(dazu(knopf('fpl-steg', '', 'Steg ' + (i + 1), () => {}, 'Haltesteg ' + (i + 1) + ': Ziehen verschiebt, Tippen öffnet ihn'), wo(s), 0), i));
        else if (stege.length) { stege.forEach(s => { dazu(el('i', 'fpl-stegp'), wo(s), 9); knoten[knoten.length - 1].still = true; }); const v = stege.reduce((a, s) => (s.y < a.y ? s : a)); dazu(knopf('fpl-stege', '', stege.length + (stege.length === 1 ? ' Haltesteg' : ' Haltestege'), () => waehle(c.id), 'Haltestege halten das Teil bis zum Schluss. Tippen zeigt sie'), wo(v), 5); } }
      knoten.sort((p, q) => p.rang - q.rang); marken2();
    }
    // the nearest point of the channel's middle line: there a tab sits
    function ring(b, innen) {          // (innen: a tab that holds the disc in a wide hole stays in that hole)
      const e = erg(), r = rahmenwerk(e.lage), aus = innen ? -1 : 1; let best = null;
      e.umriss.filter(u => !u.aussen === !!innen).forEach(u => { const l = u.p.map(r.hin), n = l.length, dreh = Math.sign(l.reduce((s, p, i) => { const q = l[(i + 1) % n]; return s + p[0] * q[1] - q[0] * p[1]; }, 0)) || 1; let weg = 0;
        for (let i = 0; i < n; i++) { const p = l[i], q = l[(i + 1) % n], dx = q[0] - p[0], dy = q[1] - p[1], L = Math.hypot(dx, dy) || 1e-9, f = klemm(((b[0] - p[0]) * dx + (b[1] - p[1]) * dy) / (L * L), 0, 1), x = p[0] + dx * f, y = p[1] + dy * f, a = Math.hypot(b[0] - x, b[1] - y); if (!best || a < best.a) best = { a, x: x + aus * dreh * dy / L * e.kanal / 2, y: y - aus * dreh * dx / L * e.kanal / 2, s: weg + L * f, l }; weg += L; } best.ganz = best.l === l ? weg : best.ganz; });
      return best;
    }
    function greif(n, i) {
      let ab = null, weit = 0;
      n.onpointerdown = e => { e.preventDefault(); e.stopPropagation(); n.setPointerCapture(e.pointerId); const k = knoten.find(q => q.n === n); if (k) { k.fest = true; knoten.splice(knoten.indexOf(k), 1); knoten.unshift(k); }          // (the one being held is never hidden)
        ab = [e.clientX, e.clientY]; weit = 0; zieht = true; };
      n.onpointermove = e => { if (!ab) return; weit = Math.max(weit, Math.hypot(e.clientX - ab[0], e.clientY - ab[1])); if (weit < 6) return; const b = M.aufBrett(e.clientX, e.clientY), r = b && ring(b, stege[i].innen); if (!r) return; Object.assign(stege[i], { x: r.x, y: r.y }); knoten.find(k => k.n === n).ort = [r.x, r.y, -w.k.T + stege[i].hoehe]; marken2(); };
      n.onpointerup = n.onpointercancel = e => { if (!ab) return; ab = null; frei(); if (e.type === 'pointercancel') { stege = null; malMarken(); return; } if (weit < 6) { stegblatt(i); return; } const [x, y] = rahmenwerk(erg().lage).her([stege[i].x, stege[i].y]); aendere([{ was: 'steg', nr: i, x: +x.toFixed(2), y: +y.toFixed(2) }]); };
      n.onclick = e => { if (e.detail === 0) stegblatt(i); };          // (a keyboard's enter; a finger ends in pointerup)
    }
    function stegblatt(i) {
      const s = Object.assign({}, stege[i]), b = S.blatt('Haltesteg'), an = (k, n, a, z, st) => { const o = el('output', '', komma(s[k]) + ' mm'), r = el('input'); r.type = 'range'; r.min = a; r.max = z; r.step = st; r.value = s[k]; r.setAttribute('aria-label', n); r.oninput = () => { s[k] = +r.value; o.textContent = komma(s[k]) + ' mm'; }; r.onchange = () => { aendere([{ was: 'steg', nr: i, [k]: s[k] }]); }; b.leib.append(zeile(n, r, o)); };
      b.box.classList.add('sl', 'fpl-blatt'); an('breite', 'Breite', 3, 25, .5); an('hoehe', 'Höhe', .5, Math.min(6, w.k.T - .5), .5); b.leib.append(knopf('sl-neben', 'trash-2', 'Steg weg', () => { b.zu(); aendere([{ was: 'steg_weg', nr: i }]); }));
    }
    function stegDazu() {          // into the widest gap; from there it is dragged
      const r = stege && stege.length ? stege.filter(s => !s.innen).map(s => ring([s.x, s.y])) : [], e = erg(), a = e.umriss.find(u => u.aussen).p.map(rahmenwerk(e.lage).hin), erste = ring(a[0]); let s0 = erste.ganz / 2;
      if (r.length) { const l = r.map(q => q.s).sort((p, q) => p - q); let b = -1; l.forEach((s, i) => { const f = (i + 1 < l.length ? l[i + 1] : l[0] + erste.ganz) - s; if (f > b) { b = f; s0 = (s + f / 2) % erste.ganz; } }); }
      let weg = 0, ort = a[0]; for (let i = 0; i < a.length; i++) { const q = a[(i + 1) % a.length], L = Math.hypot(q[0] - a[i][0], q[1] - a[i][1]); if (weg + L >= s0) { const f = (s0 - weg) / L; ort = [a[i][0] + (q[0] - a[i][0]) * f, a[i][1] + (q[1] - a[i][1]) * f]; break; } weg += L; }
      const z = ring(ort), [x, y] = rahmenwerk(e.lage).her([z.x, z.y]); aendere([{ was: 'steg', nr: -1, x: +x.toFixed(2), y: +y.toFixed(2) }]);
    }

    // ---- what was noticed, each with the repair at hand
    let gezeigt = null;
    const reparatur = (f, danach) => (f.tun ? knopf('fpl-tun', '', f.tun.text, () => { if (danach) danach(); aendere(f.tun.edits); }) : null);
    function fund(f) { const b = S.blatt(f.stufe === 'stopp' ? 'Geht so nicht' : f.stufe === 'tipp' ? 'Tipp' : 'Schau hier'); b.leib.append(el('p', 'fpl-fundtext', f.text)); if (f.extra === 'lasertest') b.leib.append(knopf('fpl-tun', '', 'Lasertest', () => { b.zu(); setTimeout(laserblatt, 180); })); const k = reparatur(f, b.zu); if (k) b.leib.append(k); }
    function malFunde() {
      const e = erg(), alle = d.frisch && e ? e.funde : [], l = alle.filter((f, i) => i === alle.findIndex(q => q.text === f.text && q.stufe === f.stufe && !q.orte.length === !f.orte.length && !f.orte.length || q === f)), j = d.job && d.job.rechnet; funde.replaceChildren();          // (the same sentence about three lettered lines is said once)
      if (j && j.z === 'fehler') { const z = el('div', 'fpl-fund stopp'); z.append(S.sym('ban'), el('span', '', j.fehler)); if (/Brett|Werkstück|groß/.test(j.fehler)) z.append(knopf('fpl-tun', '', wort('Brett wählen'), () => brettblatt())); else z.append(knopf('fpl-tun', '', 'Nochmal', () => rechne(j.art))); funde.append(z); }
      const zeig = f => { const z = el('div', 'fpl-fund ' + f.stufe), b = el('button', 'fpl-ft'); b.type = 'button'; b.append(S.sym(ERNST[f.stufe]), el('span', '', f.text)); b.disabled = !f.orte.length; b.setAttribute('aria-pressed', String(gezeigt === f)); b.onclick = () => { gezeigt = gezeigt === f ? null : f; malFunde(); malMarken(); }; z.append(b); const k = reparatur(f); if (f.extra === 'lasertest') { const p = el('span', 'fpl-zwei'); z.classList.add('hoch'); p.append(knopf('fpl-tun', '', 'Lasertest', laserblatt), ...(k ? [k] : [])); z.append(p); } else if (k) z.append(k); return z; };
      const kurz = l.slice(0, 3); kurz.forEach(f => funde.append(zeig(f))); if (l.length > 3) { const m = el('details', 'fpl-mehr'), s = el('summary', '', (l.length - 3) + ' weitere'); m.append(s, ...l.slice(3).map(zeig)); m.open = l.slice(3).includes(gezeigt); funde.append(m); }
    }

    // ---- the steps
    const zeile = (n, ...x) => { const z = el('div', 'sl-z'); z.append(el('span', '', n), ...x); return z; };
    const seg = (liste, jetzt, fn, name) => { const s = el('div', 'sl-seg'); s.setAttribute('role', 'group'); s.setAttribute('aria-label', name); liste.forEach(([v, n, klein]) => { const b = el('button'); b.type = 'button'; b.append(el('span', '', n)); if (klein) b.append(el('small', '', klein)); b.setAttribute('aria-pressed', String(v === jetzt)); b.onclick = () => { if (v !== jetzt) fn(v); }; s.append(b); }); return s; };
    function schieber(o, feld, n, a, b, st) { const v = el('output', '', komma(o[feld], 2) + ' mm'), r = el('input'); r.type = 'range'; r.min = a; r.max = b; r.step = st; r.value = o[feld]; r.disabled = b - a < st / 2; r.setAttribute('aria-label', n); r.oninput = () => { v.textContent = komma(r.value, 2) + ' mm'; }; r.onchange = () => aendere([{ was: 'feld', op: o.id, feld, zahl: +r.value }]); return zeile(n, r, v); }
    const dose = f => { const i = window.VibeFraeser.punkt(f); i.classList.add('fpl-dose'); return i; };
    const setzeFeld = (o, feld, m) => aendere([Object.assign({ was: 'feld', op: o.id, feld }, m)]);
    function vorschub(k, o, f) {
      const te = f && TEMPO.find(x => (o.tempo ? x[0] === o.tempo : Math.abs(o.f / f.f - x[2]) < .04)); k.append(zeile('Vorschub', seg(TEMPO.map(x => [x[0], x[1], f ? komma(f.f * x[2], 0) : '']), te && te[0], v => setzeFeld(o, 'tempo', { text: v }), 'Vorschub in Millimeter pro Minute')), f ? el('small', 'sl-hin', te ? 'mm pro Minute' : komma(o.f, 0) + ' mm pro Minute') : '');
    }
    // a slider whose value may still be computed automatically; the height of the letters is seen while pulling
    function regler2(o, feld, n, a, b, st, jetzt) {
      const v = el('output', '', komma(jetzt, 1) + ' mm'), r = el('input'); r.type = 'range'; r.min = a; r.max = b; r.step = st; r.value = jetzt; r.setAttribute('aria-label', n);
      r.oninput = () => { v.textContent = komma(r.value, 2) + ' mm'; if (feld === 'hoehe') { entwurf = Object.assign({ id: o.id }, entwurf && entwurf.id === o.id ? entwurf : {}, { hoehe: +r.value }); neu(); } }; r.onchange = () => setzeFeld(o, feld, { zahl: +r.value }); return zeile(n, r, v);
    }
    function spitzen(o) {          // the pointed bits; the first choice is: whichever suits
      const alle = d.fraeser.filter(f => !flach(f) && f.typ !== 'kugel' && (o.art !== 'fase' || Math.abs(f.winkel - 90) < .1)), p = !o.werkzeug && bit(o), g = el('div', 'fpl-bits'); if (alle.length < 2) return null;
      const wahl = (id, name, klein, punkt) => { const b = el('button'), z = el('span'); b.type = 'button'; z.append(el('b', '', name), el('small', '', klein)); b.append(punkt, z); b.setAttribute('aria-pressed', String((o.werkzeug || '') === id)); b.onclick = () => { if ((o.werkzeug || '') !== id) setzeFeld(o, 'werkzeug', { text: id }); }; g.append(b); };
      wahl('', 'Passend', p ? p.name : 'von selbst', dose({})); alle.forEach(f => wahl(f.id, f.name, f.wort || 'bis ' + komma(f.tief) + ' mm', dose(f))); return g;
    }
    function griffeSchrift(o) {
      const k = el('div', 'fpl-griffe'), s = liegt(o), text = el('textarea', 'fpl-text'), hoch = () => { text.style.height = 'auto'; text.style.height = Math.min(130, text.scrollHeight + 3) + 'px'; };
      const senden = () => { clearTimeout(tippuhr); const jetzt = op(o.id); if (jetzt && zeilenVon(text.value).join('\n') !== jetzt.text) setzeFeld(o, 'text', { text: text.value }); };
      text.rows = 1; text.maxLength = 120; text.placeholder = 'Was soll drauf?'; text.value = entwurf && entwurf.id === o.id && entwurf.text != null ? entwurf.text : o.text; text.setAttribute('aria-label', 'Text');
      text.oninput = () => { entwurf = Object.assign({}, entwurf && entwurf.id === o.id ? entwurf : {}, { id: o.id, text: text.value }); hoch(); neu(); clearTimeout(tippuhr); tippuhr = setTimeout(senden, 1300); }; text.onblur = senden; requestAnimationFrame(hoch);
      const arten = el('div', 'fpl-schriften'); Object.entries(d.schriften || {}).forEach(([id, n]) => { const b = el('button'); b.type = 'button'; b.setAttribute('aria-pressed', String(o.schrift === id)); if (F && F[id]) b.append(probeSchrift(F, id)); b.append(el('small', '', n)); b.onclick = () => { if (o.schrift !== id) setzeFeld(o, 'schrift', { text: id }); }; arten.append(b); });
      const h = o.hoehe || s.hoehe || 10, r = el('div', 'sl-werk'), rand = knopf('', 'square', 'Linie', () => setzeFeld(o, 'rahmen', { zahl: o.rahmen ? 0 : 5 }), 'Linie am Rand entlang'); rand.setAttribute('aria-pressed', String(!!o.rahmen));
      r.append(knopf('', 'rotate-cw', '90°', () => setzeFeld(o, 'drehung', { zahl: ((o.drehung != null ? o.drehung : s.drehung || 0) + 270) % 360 }), 'Schrift um 90 Grad drehen'), knopf('', 'wand-sparkles', 'Auto', () => aendere([{ was: 'feld', op: o.id, feld: 'hoehe', zahl: 0 }, { was: 'feld', op: o.id, feld: 'tiefe', zahl: 0 }, { was: 'feld', op: o.id, feld: 'wo', text: 'mitte' }]), 'Größe und Platz von selbst'), rand);
      k.append(text, arten, regler2(o, 'hoehe', 'Höhe', 2, Math.max(30, Math.ceil(h * .16) * 10), .5, h), r); if (o.rahmen) k.append(regler2(o, 'rahmen', 'Vom Rand', 3, 30, .5, o.rahmen));
      if (d.laser) k.append(seg([['laser', 'Laser'], ['fraesen', 'Gefräst']], o.wie, v => setzeFeld(o, 'wie', { text: v }), 'Womit geschrieben wird'));          // (the laser burns nothing into metal)
      if (lasert(o)) laserwert(k);
      else { const b = spitzen(o), f = bit(o); if (b) k.append(b); if (f && f.tief) k.append(regler2(o, 'tiefe', 'Tiefe', .2, f.tief, .1, Math.min(f.tief, o.tiefe || s.tiefe || 1))); vorschub(k, o, f); }
      return k;
    }
    function laserwert(k) { const l = d.laser || {}, b = knopf('fpl-wert', 'zap', l.wert ? l.holz + ' · ' + komma(l.wert.s * 100, 0) + ' % · ' + komma(l.wert.f, 0) + ' mm/min' : 'Lasertest für ' + (l.holz || 'dieses Holz'), laserblatt, 'Wie stark der Laser brennt'); b.append(S.sym('chevron-right')); k.append(b); }
    function griffeGravur() { const k = el('div', 'fpl-griffe'); k.append(el('p', 'fpl-klein', 'Aus dem Entwurf: Form und Platz ändert der Assistent')); laserwert(k); return k; }          // (a laser part of the design)
    function griffeFase(o) {
      const k = el('div', 'fpl-griffe'), b = spitzen(o); k.append(regler2(o, 'breite', 'Breite', .3, 2, .1, o.breite)); if (!unterseite()) k.append(seg([['aussen', 'Nur der Rand'], ['ueberall', 'Überall']], o.kanten, v => setzeFeld(o, 'kanten', { text: v }), 'Welche Kanten')); if (b) k.append(b); vorschub(k, o, bit(o)); return k;
    }
    // how strongly the laser burns on this wood: measured on a finished job, or tapped on a custom strip (werkstatt_laser). Never set by hand
    function laserblatt() {
      const l = d.laser; if (!l) return; const b = S.blatt('Lasertest · ' + l.holz); let reihe = l.wert && l.wert.f === l.reihen[1] ? 1 : 0; b.box.classList.add('sl', 'fpl-blatt');
      const kraft = (i, r) => klemm(Math.log(l.leiter[i] * l.reihen[0] / l.reihen[r] / .1) / Math.log(6), 0, 1), ton = (i, r) => 'color-mix(in srgb,#2a1509 ' + Math.round(kraft(i, r) * 100) + '%,' + holzfarbe() + ')';          // (as it looks about: nothing below a tenth of the power, then darker and darker)
      const streif = el('div', 'fpl-streifen'); streif.setAttribute('aria-hidden', 'true'); streif.style.background = holzfarbe(); l.reihen.forEach((_, r) => { const z = el('div'), p = el('i'); p.append(...Array.from({ length: r + 1 }, () => el('b'))); z.append(p); l.leiter.forEach((_, i) => { const f = el('span'); f.style.background = ton(i, r); z.append(f); }); streif.append(z); }); { const z = el('div', 'fpl-marke'); z.append(el('i')); l.leiter.forEach((_, i) => { const f = el('span'); if (i % 4 === 3) f.append(el('b')); z.append(f); }); streif.append(z); }          // (the counting marks under every fourth field, as on the wood)
      const stand = el('div', 'fpl-test'), los2 = async () => { try { d.laser = await T().call('cam/lasertest', { teil }); malStand(); warteTest(malStand); } catch (e) { T().toast(e.message, 7000); } };
      const malStand = () => {
        const x = (d.laser || l).test || {}; stand.replaceChildren(); if (x.z === 'laeuft') { stand.append(fortschritt({ schritt: x.schritt || 'Macht den Auftrag', seit: x.seit, etwa: 60, anteil: Math.min(.95, x.seit / 60) })); return; } if (x.fehler) stand.append(el('p', 'fpl-fundtext', x.fehler));
        stand.append(el('p', 'fpl-klein', 'Auf ein Reststück ' + l.holz + ', mindestens 100 × 60 mm')); if (x.mappe) stand.append(knopf('sl-los', 'fraese', 'Auftrag öffnen', () => zumAuftrag(x.mappe)), knopf('sl-neben', 'refresh-cw', 'Noch ein Streifen', los2)); else stand.append(knopf(l.wert ? 'sl-neben' : 'sl-los', 'fraese', 'Streifen an die Fräse', los2));
      };
      const wahl = el('div', 'fpl-felder'), malWahl = () => {
        const g = el('div', 'fpl-feldwahl'); l.leiter.forEach((s, i) => { const k = el('button', '', String(i + 1)); k.type = 'button'; k.style.background = ton(i, reihe); k.style.color = kraft(i, reihe) > .42 ? '#fff' : '#1d1208'; k.setAttribute('aria-label', 'Feld ' + (i + 1) + ', ' + komma(s * 100, 0) + ' Prozent'); k.setAttribute('aria-pressed', String(!!l.wert && !!l.wert.eigen && l.feld === i + 1 && l.wert.f === l.reihen[reihe])); k.onclick = () => nimmFeld(i); g.append(k); });
        wahl.replaceChildren(seg([['0', 'Hintere Reihe', 'ein Punkt'], ['1', 'Vordere Reihe', 'zwei Punkte']], String(reihe), v => { reihe = +v; malWahl(); }, 'Welche Reihe'), g);
      };
      async function nimmFeld(i) { try { const r = await T().call('cam/laserwert', { teil, f: l.reihen[reihe], feld: i + 1 }); b.zu(); T().toast(l.holz + ': Feld ' + (i + 1) + ', ' + komma(l.leiter[i] * 100, 0) + ' %', 4000); nimm(r); if (!r.frisch) rechne('schau'); } catch (e) { T().toast(e.message, 6000); } }
      malStand(); malWahl(); if ((l.test || {}).z === 'laeuft') warteTest(malStand); const teile = [el('h3', 'sl-fh', l.wert ? l.wert.quelle : 'Noch nicht gemessen'), stand], felder = [el('h3', 'sl-fh', 'Welches Feld ist gut?'), wahl]; b.leib.append(streif, ...((l.test || {}).mappe || l.wert ? [...felder, ...teile] : [...teile, ...felder]));          // (first the strip, then the choice; once it lies at the mill the other way round)
    }
    async function warteTest(mal) { while (!tot && d.laser && d.laser.test && d.laser.test.z === 'laeuft') { await new Promise(f => setTimeout(f, 1200)); try { d.laser = await T().call('cam/laser?teil=' + enc(teil)); } catch { continue; } mal(); } }
    function griffe(o) {
      if (ZIER.includes(o.art)) { const k = o.art === 'fase' ? griffeFase(o) : o.gravur ? griffeGravur() : griffeSchrift(o); k.append(knopf('fpl-weg', 'trash-2', 'Schritt weg', () => { solo = ''; entwurf = null; aendere([{ was: 'weg', op: o.id }]); })); return k; }
      const k = el('div', 'fpl-griffe'), f = bit(o), e = erg(), tief = e ? e.tiefe : 0, bits = el('div', 'fpl-bits');
      const rund = o.art === 'rundungen', nut = o.art === 'kerben'; d.fraeser.filter(rund ? x => x.typ === 'kugel' : nut ? x => x.typ === 'fase' : flach).forEach(x => { const b = el('button'), kurz = !rund && !nut && x.l - 1 < tief - .01, z = el('span'); b.type = 'button'; z.append(el('b', '', x.name + ' mm'), el('small', '', kurz ? 'zu kurz' : x.wort || '')); b.append(dose(x), z); b.disabled = kurz; b.setAttribute('aria-pressed', String(x.id === o.werkzeug)); b.onclick = () => { if (x.id !== o.werkzeug) aendere([{ was: 'feld', op: o.id, feld: 'werkzeug', text: x.id }]); }; bits.append(b); });
      (d.kommt || []).forEach(x => { const b = el('button'), z = el('span'); b.type = 'button'; b.disabled = true; z.append(el('b', '', komma(x.d) + ' × ' + komma(x.l, 0) + ' mm'), el('small', '', 'bestellt')); b.append(dose({}), z); bits.append(b); }); k.append(bits); if (!f) return k;
      if (rund) k.append(schieber(o, 'ae', 'Bahnabstand', .1, 1, .1));
      else if (nut) k.append(schieber(o, 'ap', 'Je Bahn', .02, f.ap, .01));
      else if (o.art !== 'schlichten') k.append(schieber(o, 'ap', 'Je Bahn', f.ap > .5 ? .1 : .05, o.art === 'waende' ? Math.min(1, f.ap) : f.ap, f.ap > .5 ? .1 : .05));
      if (o.art === 'schlichten') k.append(schieber(o, 'ae', 'Bahnabstand', .1, Math.floor(f.d * 5) / 10, .1)); else if (o.art === 'schruppen' || o.art === 'ecken') k.append(schieber(o, 'ae', 'Bahnabstand', Math.ceil(f.d) / 10, Math.floor(f.d * 5) / 10, .1));
      if (o.art === 'schruppen') k.append(schieber(o, 'aufmass', 'Aufmaß', 0, 1, .1));
      vorschub(k, o, f);
      if (o.art === 'schlichten') k.append(zeile('Zeilen', seg([['x', 'Nach rechts'], ['y', 'Nach hinten']], o.richtung || 'x', v => aendere([{ was: 'feld', op: o.id, feld: 'richtung', text: v }]), 'Richtung der Zeilen')));
      if (o.art === 'freischneiden') { k.append(zeile('Gehalten von', seg([['haut', 'Haut'], ['stege', 'Stegen']], o.halten, v => aendere([{ was: 'halten', text: v }]), 'Womit das Teil hält'))); if (o.halten === 'haut') k.append(schieber(o, 'haut', 'Haut', .3, .8, .1)); else { const s = el('div', 'fpl-st'); s.append(el('span', '', ((e && e.stege) || []).length + ' Stege'), knopf('sl-klein', 'plus', 'Steg dazu', () => stegDazu())); k.append(s); if (e && e.mdf) k.append(zeile('Opferplatte', el('output', '', 'bis ' + komma(e.mdf.bis) + ' mm tief'))); } }
      if (o.art !== 'freischneiden' && ops().filter(x => x.art === o.art).length + (o.art === 'ecken' ? 1 : 0) > 1) k.append(knopf('fpl-weg', 'trash-2', 'Schritt weg', () => { solo = ''; aendere([{ was: 'weg', op: o.id }]); }));
      return k;
    }
    function malSchritte() {          // (their order is the program's: rough, fine, laser. Steps of one kind used to be draggable, which was not useful in daily work)
      if (spannen) spannen.classList.toggle('weg', modus === 'lage' || !!unterseite() || !!lagen()); if (modus === 'lage') return malLage(); schritte.replaceChildren(); const e = erg(), alle = ops();
      alle.forEach(o => {
        const z = el('section', 'fpl-s' + (solo === o.id ? ' auf' : '') + (o.an ? '' : ' aus')), h = el('div', 'fpl-sk'), n = el('button', 'fpl-sn'), f = bit(o), r = e && e.operationen[o.id], an = el('button', 'fpl-an'), m = el('small'), g = el('span', 'fpl-farbe'); z.dataset.id = o.id; g.style.setProperty('--f', farbe(o));
        n.type = an.type = 'button'; if (lasert(o)) m.append('Laser'); else if (f) m.append(window.VibeFraeser(f, { wort: true })); m.append(o.an ? (r && r.minuten && d.frisch ? ' · ' + (r.minuten < 1 ? 'unter 1 min' : dauer(r.minuten)) : '') : ' · aus'); n.append(el('b', '', o.name), ...(o.text ? [el('span', 'fpl-worte', '„' + o.text.replace(/\n/g, ' ') + '“')] : []), m); n.setAttribute('aria-expanded', String(solo === o.id)); n.onclick = () => waehle(solo === o.id ? '' : o.id);
        an.setAttribute('role', 'switch'); an.setAttribute('aria-checked', String(!!o.an)); an.setAttribute('aria-label', o.name); an.append(el('i')); an.onclick = () => { if (solo === o.id && o.an) solo = ''; aendere([{ was: 'an', op: o.id, zahl: o.an ? 0 : 1 }]); };
        h.append(g, n, an); z.append(h); if (solo === o.id) z.append(griffe(o)); schritte.append(z);
      });
      const b = plan().brett, unten = el('div', 'fpl-unten'); unten.append(knopf('sl-klein', 'plus', 'Schritt dazu', dazu)); if (!b.selbst && !unterseite() && !lagen()) unten.append(knopf('sl-klein fpl-brett', 'layers', (b.name ? b.name.replace(/\s*\d+\s*×.*$/, '') + ' ' : '') + [b.L, b.B, b.T_min].map(v => komma(v)).join(' × '), brettblatt, wort('Brett wählen'))); schritte.append(unten);
    }
    function waehle(id) { solo = id; halt(); malSchritte(); if (w) { const s = id && spanne(id); setzeZeit(s ? s[1] : w.ganz); } malMarken(); if (id) { const o = op(id); if (o && ((o.art === 'freischneiden' && o.halten === 'stege') || o.art === 'beschriften')) vonOben(true); const z = schritte.querySelector('.fpl-s.auf'); if (z) z.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } }
    function dazu() {
      const b = S.blatt('Schritt dazu'), da = new Set(ops().map(o => o.art)), g = el('div', 'fpl-liste'), mach = (art, n, klein) => { const z = el('button'), x = el('span'), p = el('i', 'fpl-punkt'); z.type = 'button'; p.style.background = FARBE[art]; x.append(el('b', '', n), el('small', '', klein)); z.append(p, x); z.onclick = () => { b.zu(); neuerSchritt(art); }; g.append(z); };
      mach('beschriften', 'Beschriften', d.stoff && d.stoff !== 'holz' ? 'mit dem Fräser' : 'mit Laser oder Fräser'); mach('fase', 'Kanten brechen', 'unter 45 Grad');
      mach('ecken', 'Ecken', 'mit dünnem Fräser'); mach('schruppen', 'Schruppen', 'grob, anderer Fräser'); mach('schlichten', 'Schlichten', 'glatt, zum Beispiel quer'); if (!da.has('rundungen') && d.fraeser.some(f => f.typ === 'kugel')) mach('rundungen', 'Rundungen', 'glatt, mit dem Kugelfräser'); if (!da.has('kerben') && d.fraeser.some(f => f.typ === 'fase')) mach('kerben', 'Schräge Nuten', 'mit dem Fasenfräser'); if (!da.has('waende')) mach('waende', 'Wände', 'glatt abfahren'); if (!da.has('freischneiden') && !unterseite()) mach('freischneiden', 'Freischneiden', wort('aus dem Brett'));
      if (!d.seiten && !lagen()) { const z = el('button'), x = el('span'), p = el('span', 'fpl-punkt leer'); z.type = 'button'; p.append(S.sym('rotate-3d')); x.append(el('b', '', 'Unterseite'), el('small', '', wort('Brett wenden'))); z.append(p, x); z.onclick = () => { b.zu(); wende(true); }; g.append(z); }
      if (!d.vorhanden && window.VibeRund) { const z = el('button'), x = el('span'), p = el('span', 'fpl-punkt leer'); z.type = 'button'; p.append(S.sym('refresh-cw')); x.append(el('b', '', 'Rundum'), el('small', '', 'auf der 4. Achse')); z.append(p, x); z.onclick = () => { b.zu(); VibeRund.auf({ teil: haupt, name: d.teil.name }); }; g.append(z); }          // (a plan of its own beside this one)
      b.leib.append(g);
    }

    async function neuerSchritt(art) {          // words and edges open at once: there is something to say about them
      const vorher = new Set(ops().map(o => o.id)); await aendere([{ was: 'neu', art, werkzeug: '', vor: '' }]); const o = ops().find(x => !vorher.has(x.id)); if (!o || !ZIER.includes(o.art)) return; waehle(o.id); if (o.art === 'beschriften') setTimeout(() => { const f = schritte.querySelector('.fpl-text'); if (f) f.focus({ preventScroll: true }); }, 260);
    }

    // ---- the board and the place on it
    function brettblatt() {
      let getippt = false; const b = S.blatt(wort('Brett'), () => { if (getippt) nachMass(); }), g = el('div', 'fpl-liste'), jetzt = plan() && plan().brett; b.box.classList.add('sl', 'fpl-blatt');          // (a custom size counts as soon as the sheet closes, with or without a tap on anything)
      (d.bretter || []).forEach(x => { const z = el('button'), n = el('span'), p = el('i', 'fpl-punkt'); z.type = 'button'; p.style.background = x.farbe || HOLZ.find(h => h[0].test(x.name))[1]; n.append(el('b', '', x.name), el('small', '', [[x.L, x.B, x.T_min].map(v => komma(v)).join(' × ') + ' mm', x.fehlt.length ? 'mit ' + x.fehlt.length + (x.fehlt.length === 1 ? ' Stelle' : ' Stellen') : '', x.quer ? 'quer einlegen' : '', x.passt ? '' : wort('anderes Holz')].filter(Boolean).join(' · '))); z.append(p, n); z.setAttribute('aria-pressed', String(!!jetzt && jetzt.id === x.id)); z.onclick = () => { getippt = false; b.zu(); aendere([{ was: 'brett', id: x.id }]); }; g.append(z); });
      const f = el('form', 'fpl-mass'), i = {}, zahl = s => parseFloat(String(s).replace(',', '.')); [['L', 'Länge'], ['B', 'Breite'], ['T', 'Dicke']].forEach(([k, n]) => { const l = el('label'), e = el('input'); e.type = 'text'; e.inputMode = 'decimal'; e.value = jetzt ? komma({ L: jetzt.L, B: jetzt.B, T: jetzt.T_min }[k], 2) : ''; e.oninput = () => { getippt = true; }; i[k] = e; l.append(el('span', '', n), e); f.append(l); });
      const nachMass = () => { const m = Object.fromEntries(Object.entries(i).map(([k, x]) => [k, zahl(x.value)])); if (Object.values(m).some(v => !(v > 0))) { T().toast('Es fehlt noch Länge, Breite oder Dicke', 4000); return; } aendere([{ was: 'brett', ...m }]); }; f.onsubmit = e => { e.preventDefault(); b.zu(); };
      if (g.firstChild) b.leib.append(g); b.leib.append(el('h3', 'sl-fh', 'Anderes Maß, in mm'), f);
    }
    const lagewert = () => Object.assign({ x: 0, y: 0, drehung: 0 }, geist || erg().lage);
    function legeAn(g, fest) {          // a finger or a number: kept on the board, shown at once, sent on release
      const p = platz(g); geist = { x: +klemm(g.x, ...p.x).toFixed(1), y: +klemm(g.y, ...p.y).toFixed(1), drehung: ((g.drehung % 360) + 360) % 360 }; malInfo(); neu(); if (fest) { const e = erg().lage, q = geist; if (Math.abs(q.x - e.x) + Math.abs(q.y - e.y) + Math.abs(q.drehung - e.drehung) > .04) aendere([Object.assign({ was: 'lage', dreht: q.drehung !== e.drehung ? 1 : 0 }, q)]); else { geist = null; malSchritte(); neu(); } }
    }
    function drehe(neuer, fest) { const g = lagewert(), a = rahmenwerk(g), z = { x: 0, y: 0, drehung: neuer }, b = rahmenwerk(z); legeAn({ x: g.x + (a.l - b.l) / 2, y: g.y + (a.b - b.b) / 2, drehung: neuer }, fest); }          // (around its middle)
    function malLage() {
      schritte.replaceChildren(); if (!erg() || !w) { schritte.append(el('p', 'sl-hin', 'Erst rechnen lassen.')); return; } const g = lagewert(), r = el('div', 'sl-werk'), feld = (k, n) => { const i = el('input', 'fpl-zahl'); i.type = 'text'; i.inputMode = 'decimal'; i.value = komma(g[k]); i.setAttribute('aria-label', n); i.onchange = () => { const v = parseFloat(i.value.replace(',', '.')); if (Number.isFinite(v)) legeAn(Object.assign(lagewert(), { [k]: v }), true); }; return zeile(n, i, el('output', '', 'mm')); };
      r.append(knopf('', 'rotate-cw', '90°', () => drehe(lagewert().drehung + 270, true), 'Um 90 Grad drehen'), knopf('', 'rotate-3d', 'Umdrehen', () => { const s = plan().seite || '+Z'; aendere([{ was: 'seite', text: (s[0] === '+' ? '-' : '+') + s[1] }]); }, 'Andere Seite nach oben'), knopf('', 'wand-sparkles', 'Auto', () => aendere([{ was: 'lage', auto: 1 }]), 'Platz selbst suchen'), knopf('', 'check', 'Fertig', () => legen(false)));
      const o = el('output', '', komma(g.drehung, 0) + '°'), i = el('input'); i.type = 'range'; i.min = 0; i.max = 355; i.step = 5; i.value = g.drehung; i.setAttribute('aria-label', 'Drehung'); i.oninput = () => { o.textContent = i.value + '°'; drehe(+i.value, false); }; i.onchange = () => drehe(+i.value, true);
      schritte.append(r, feld('x', 'Von links'), feld('y', 'Von vorn'), zeile('Drehung', i, o), knopf('sl-klein fpl-brett', 'layers', wort('Anderes Brett'), brettblatt));
    }
    function legen(an) { if (an && (!erg() || !w)) { T().toast('Erst wenn gerechnet ist', 3000); return; } modus = an ? 'lage' : ''; geist = null; solo = ''; halt(); if (w) setzeZeit(an ? 0 : w.ganz); if (an) vonOben(true); male(); }

    // to the mill: the server makes the job in vibemill out of the checked files, then the user is taken to vibeFab's own page for it. Nothing starts by that
    const zumAuftrag = mappe => { location.href = '/werkstatt#mill=' + enc('#/job?mappe=' + enc(mappe)); };
    const gibt = () => { const g = d && d.job && d.job.gibt; return g && g.z === 'laeuft' ? g : null; }; let wartetGabe = false;
    async function gib() { try { d.job = Object.assign({}, d.job, await T().call('cam/abgeben', { teil })); malFuss(); warteGabe(); } catch (e) { T().toast(e.message, 7000); malFuss(); } }
    async function warteGabe() {          // vibemill looks over the files once more, that takes a minute or two; also for a page that was opened anew meanwhile
      if (wartetGabe) return; wartetGabe = true;
      try {
        while (gibt()) { await new Promise(f => setTimeout(f, 1000)); if (tot) return; let j; try { j = await T().call('cam/job?teil=' + enc(teil)); } catch { continue; } d.job = Object.assign({}, d.job, { gibt: j.gibt }); malFuss(); }
        const g = d.job.gibt; if (!g) { await hol(); return; } if (g.z === 'fertig') { d.abgegeben = g.mappe; malFuss(); zumAuftrag(g.mappe); } else T().toast(g.fehler, 9000);
      } catch (e) { T().toast(e.message, 7000); } finally { wartetGabe = false; }
    }
    // what the compute server is doing: which step, on which computer, how long
    function fortschritt(r) { const k = el('div', 'fpl-prueft'), b = el('span', 'fpl-balken'), v = el('i'); v.style.width = Math.round(klemm(r.anteil || 0, .03, 1) * 100) + '%'; b.append(v); k.setAttribute('role', 'status'); k.append(el('b', '', r.schritt || (r.art === 'voll' ? 'Prüft' : 'Rechnet')), el('small', '', [r.wo, uhr(r.seit) + (r.etwa > r.seit ? ' von etwa ' + uhr(r.etwa) : '')].filter(Boolean).join(' · ')), b); return k; }
    // ---- the row of views, the field, the one button
    function malWerk() {
      const b = (i, n, an, fn, tip) => { const k = knopf('', i, n, fn, tip); k.setAttribute('aria-pressed', String(an)); return k; };
      werk.replaceChildren(b('eye', 'Von oben', oben, () => vonOben(!oben)), b('spline', 'Wege', wege, () => { wege = !wege; malWerk(); neu(); }, 'Wege zeigen'), b('gauge', 'Last', last, () => { last = !last; wege = wege || last; malWerk(); malInfo(); neu(); }, 'Farbe zeigt, wie viel der Fräser auf einmal nimmt'), ...(unterseite() || lagen() ? [] : [b('move', 'Lage', modus === 'lage', () => legen(modus !== 'lage'), 'Teil auf dem Brett verschieben')]));
    }
    function malFuss() {
      const e = erg(), r = rechnet(); fuss.replaceChildren(); if (r) { fuss.append(fortschritt(r)); return; }
      if (gibt()) { const g = gibt(); fuss.append(fortschritt({ schritt: 'Wird zum Auftrag', seit: g.seit, etwa: 25, anteil: Math.min(.95, g.seit / 25) })); return; }
      const alle = (d.seiten || []).filter(s => !s.ganz), ganz = (d.seiten || []).some(s => s.ganz && s.teil === teil), andere = alle.find(s => s.teil !== teil && !(s.geprueft && s.ok)), hier = e && d.frisch && (ganz || e.geprueft && e.ok); if (hier && andere) {          // (all sides and positions go to the mill, or none)
        const n = andere.name; if (andere.rechnet) { fuss.append(fortschritt({ schritt: n + ' wird geprüft', seit: 0, anteil: .5 })); return; } fuss.append(knopf('sl-los', '', n + (andere.geprueft ? ' ansehen' : ' prüfen'), () => zeigSeite(andere.teil, andere.geprueft ? '' : 'voll'))); return;
      }
      if (hier) {
        const k = el('div', 'fpl-ok'), b = knopf('sl-los', 'fraese', d.abgegeben ? 'Auftrag öffnen' : 'An die Fräse', () => { if (d.abgegeben) zumAuftrag(d.abgegeben); else { b.disabled = true; gib(); } });
        k.append(S.sym('circle-check'), el('b', '', 'Geprüft'), el('small', '', d.eine_mappe ? alle.length + ' Arbeitsgänge, dazwischen gießen · ' + dauer(alle.reduce((a, s) => a + (s.minuten || 0), 0)) : alle.length > 1 ? ({ 2: 'Zwei', 3: 'Drei', 4: 'Vier' })[alle.length] + ' Aufträge · ' + dauer(alle.reduce((a, s) => a + (s.minuten || 0), 0)) : (e.dateien.length === 1 ? 'Eine Datei' : e.dateien.length + ' Dateien') + ' · ' + dauer(e.minuten))); fuss.append(k, b); return;
      }
      const los2 = knopf('sl-los', '', 'Prüfen', () => { los2.disabled = true; rechne('voll'); }); los2.disabled = !d.frisch || (e && e.geprueft); fuss.append(los2);
    }
    let sager = null;
    function feldBauen() {
      if (!window.VibeSagen) return; sager = VibeSagen({ platz: 'z. B. dünner Fräser für die Ecken', bilder: false, zeilen: 1, diktat: '/p/' + pid + '/vibe/diktat', merk: 'cam:' + pid + ':' + teil, senden: async ({ text }) => {
        const { id } = await T().call('cam/sagen', { teil, text }); sagt.replaceChildren(el('p', 'fpl-denkt', 'Denkt nach …')); let r;
        for (;;) { await new Promise(f => setTimeout(f, 900)); if (tot) return; const j = await T().call('cam/job?teil=' + enc(teil)); r = j.redet; if (!r || r.id !== id || r.z !== 'laeuft') break; }
        sagt.replaceChildren(); if (!r || r.id !== id) return; if (r.z === 'fehler') throw Error(r.fehler);
        if (r.antwort) sagt.append(el('p', '', r.antwort)); if (r.frage) sagt.append(el('p', 'fpl-frage', r.frage)); if ((r.antworten || []).length) { const a = el('div', 'fpl-antworten'); r.antworten.forEach(x => a.append(knopf('', '', x, () => { sager.setze(x); sager.el.requestSubmit(); }))); sagt.append(a); }
        if (r.geaendert) { const e = erg(); if (e && d.frisch) minutenVorher = e.minuten; await hol(); if (!d.frisch) warte(); }
      } });
    }
    function male() {
      if (tot || !d) return; const l = d.versionen.map(v => v.n), i = l.indexOf(d.n); vor.disabled = i <= 0; nach.disabled = i < 0 || i >= l.length - 1; vor.title = i > 0 ? 'Rückgängig: ' + d.versionen[i].was : 'Rückgängig';
      if (d.grund) { tafel.replaceChildren(el('p', 'sl-warte', d.grund)); zeit.hidden = true; return; }
      if (d.frage) { const a = el('div', 'fpl-antworten'); d.frage.antworten.forEach(([k, t]) => a.append(knopf('', '', t, async () => { try { nimm(await T().call('cam/werkstoff', { teil, art: k })); if (!d.grund && !d.frage) await rechne('schau'); } catch (e) { T().toast(e.message, 6000); } }))); tafel.replaceChildren(el('p', 'fpl-frage', d.frage.text), a); zeit.hidden = true; return; }
      malSeiten(); const r = d.job && d.job.rechnet; zeit.hidden = !d.ergebnis; if (!d.plan || !d.plan.operationen.length) { M.leer(); info.replaceChildren(); marken.replaceChildren(); tafel.replaceChildren(); if (r && r.z === 'fehler') tafel.append(el('p', 'sl-warte', r.fehler), unterseite() ? knopf('sl-los', '', 'Nur von oben fräsen', () => wende(false)) : r.fest ? '' : knopf('sl-los', '', 'Nochmal', () => rechne('schau'))); else { const k = el('div', 'sl-lauf'); k.append(el('span', 'sl-dreh'), el('b', '', 'Macht einen Vorschlag …')); tafel.append(k); if (r) tafel.append(fortschritt(r)); } return; }
      if (!werk.isConnected) { if (!sager) feldBauen(); tafel.replaceChildren(werk, funde, ...(spannen ? [spannen] : []), schritte, sagt, ...(sager ? [sager.el] : []), fuss); }
      const y = tafel.scrollTop; if (gezeigt && !(erg() && erg().funde.includes(gezeigt))) gezeigt = null; if (!F && schreibt().length) ladeSchrift(); if (solo && !op(solo)) solo = ''; malWerk(); malInfo(); malFunde(); if (haelt()) spaeter = true; else malSchritte(); malFuss(); malMarken(); tafel.scrollTop = y; neu();
    }

    // ---- fingers and mouse: turn, pinch, shift; in "Lage" the part goes with the finger
    const zeiger = new Map(); let zug = null, weit = 0;
    const imTeil = b => { const r = rahmenwerk(lagewert()), g = lagewert(); return b[0] >= g.x - 4 && b[0] <= g.x + r.l + 4 && b[1] >= g.y - 4 && b[1] <= g.y + r.b + 4; };
    cv.addEventListener('pointerdown', e => { cv.setPointerCapture(e.pointerId); zeiger.set(e.pointerId, [e.clientX, e.clientY]); weit = 0; zug = null; if (zeiger.size === 1 && modus === 'lage' && e.button === 0 && w && erg()) { const b = M.aufBrett(e.clientX, e.clientY); if (b && imTeil(b)) { const g = lagewert(); zug = { dx: g.x - b[0], dy: g.y - b[1], drehung: g.drehung }; } } else if (zeiger.size === 1 && e.button === 0 && w && erg() && soloText()) { const b = M.aufBrett(e.clientX, e.clientY), o = b && imText(b); if (o) { const p = rahmenwerk(erg().lage).hin(ortVon(o)); zug = { text: o, dx: p[0] - b[0], dy: p[1] - b[1] }; } } });
    cv.addEventListener('pointermove', e => {
      const v = zeiger.get(e.pointerId); if (!v) return; const dx = e.clientX - v[0], dy = e.clientY - v[1]; weit += Math.hypot(dx, dy); if (weit < 5) return;
      const schieb = (x, y) => { const { r, o } = M.achsen(), f = M.k.weit / (Math.min(cv.clientWidth, cv.clientHeight) / 2) * Math.tan(.32); for (let i = 0; i < 3; i++) M.k.ziel[i] += (-r[i] * x + o[i] * y) * f; };
      if (zeiger.size === 1) { if (zug && zug.text) { const b = M.aufBrett(e.clientX, e.clientY); if (b) schiebText(zug.text, b[0] + zug.dx, b[1] + zug.dy); } else if (zug) { const b = M.aufBrett(e.clientX, e.clientY); if (b) legeAn({ x: b[0] + zug.dx, y: b[1] + zug.dy, drehung: zug.drehung }, false); } else if (eigen = true, oben || e.buttons === 2 || e.buttons === 4 || e.shiftKey) schieb(dx, dy); else { M.k.gier -= dx * .008; M.k.nick = klemm(M.k.nick + dy * .008, .12, 1.56); } }
      else if (zeiger.size === 2) { const o = [...zeiger.entries()].find(([k]) => k !== e.pointerId)[1], a = Math.hypot(v[0] - o[0], v[1] - o[1]), b = Math.hypot(e.clientX - o[0], e.clientY - o[1]); if (a > 5 && b > 5) M.k.weit = klemm(M.k.weit * a / b, 20, 1500); eigen = true; schieb(dx / 2, dy / 2); }
      zeiger.set(e.pointerId, [e.clientX, e.clientY]); neu();
    });
    const loslassen = e => { if (!zeiger.delete(e.pointerId)) return; if (zug && zug.text) { if (textort && e.type === 'pointerup' && weit >= 5) aendere([{ was: 'ort', op: zug.text.id, x: textort.x, y: textort.y, hoehe: liegt(zug.text).hoehe || 0 }]); else textort = null; } else if (zug && geist && e.type === 'pointerup') legeAn(geist, true); zug = null; neu(); };
    cv.addEventListener('pointerup', loslassen); cv.addEventListener('pointercancel', loslassen); cv.addEventListener('contextmenu', e => e.preventDefault()); cv.addEventListener('dblclick', () => blick());
    cv.addEventListener('wheel', e => { e.preventDefault(); eigen = true; M.k.weit = klemm(M.k.weit * Math.exp(e.deltaY * .001), 20, 1500); neu(); }, { passive: false });

    // ---- go: the plan there is, or the first proposal
    malSpiel(); try { await hol(); if (tot || d.grund || d.frage) return; const j = d.job.rechnet; if (!(j && j.z === 'laeuft') && !(j && j.z === 'fehler') && !d.frisch) await rechne('schau'); } catch (e) { if (!tot) { tafel.replaceChildren(el('p', 'sl-warte', e.message)); zeit.hidden = true; } }
    finally { if (!tot) box._pruef = { hol, d: () => d, w: () => w, M: () => M, zeit: setzeZeit, waehle, legen, neu, szene, stege: () => stege, geist: () => geist, worte: () => schreibt().map(worte), ort: () => textort, blatt: laserblatt, seite: zeigSeite, teil: () => teil }; }          // (the phone tour looks in here)
  }
  const auf = o => { aufmachen(o).catch(e => { offen = false; T().toast(e.message, 6000); }); };
  async function wahl(teile) {          // the button of the whole group: a single part opens at once, several are there to choose from, each with what is known of its plan
    const oeffne = t => (t.rundum && window.VibeRund ? VibeRund.auf(t) : auf(t)); if (teile.length === 1) { oeffne(teile[0]); return; } let l = {}; try { l = await T().call('cam/liste'); } catch { /* the names alone do */ }
    const b = S.blatt('Fräsplanung'), g = el('div', 'fpl-liste');
    teile.forEach(t => { const k = el('button'), x = el('span'), s = t.rundum ? t.plan : l[t.teil]; k.type = 'button'; x.append(el('b', '', t.name), el('small', '', !s ? 'Noch kein Plan' : s.rechnet ? 'Rechnet' : [s.geprueft ? (s.ok ? 'Geprüft' : 'Geht so nicht') : 'Geplant', s.minuten ? dauer(s.minuten) : ''].filter(Boolean).join(' · '))); k.append(S.sym(s && s.geprueft && s.ok ? 'circle-check' : 'spline'), x);
      k.onclick = () => { b.zu(); setTimeout(() => oeffne(t), 180); }; g.append(k); });          // (the sheet's step in the history is gone first, then the page takes its own)
    b.leib.append(g);
  }
  window.VibeCam = { auf, wahl };
})();

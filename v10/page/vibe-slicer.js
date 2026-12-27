// vibe-slicer.js — 🖨 the slicer: the bed, how each part lies, a few settings in plain words, and every layer of the real
// G-code afterwards (werkstatt_slicer.py cuts it with Bambu Studio on the compute server, werkstatt_gcode.py reads the layers).
//   lay: 🪄 the best side down · 👆 tap the face that goes on the bed · ↻ turn · drag a part to move it · red = hangs in the air
//   see: a slider through the layers, colours by kind of line, tap a colour to hide it
// Own small WebGL2 renderer: bed, parts, and one ribbon per printed line. Nothing is sent to the printer.
(() => {
  'use strict';
  const S = window.VibeSchale || (window.VibeArchiv && window.VibeArchiv.schale); if (!S) return;          // (the second: the workshop page, a print of the archive on the bed)
  const { el, knopf } = S, T = () => S.tools || window.VibeTools, pid = S.pid, basis = () => (S.basis ? S.basis() : '/p/' + pid + '/vibe/');
  let BX = 256, BY = 256, BZ = 250, VORN = 12, RECHTS = [20.5, 256], RHOCH = 256, ZWEI = false; const LUFT = 6, TURM = 42;          // (the bed of the printer: masse(), as soon as the server has said which one)
  const masse = p => { if (p) { [BX, BY, BZ] = p.bett; VORN = p.vorn; ZWEI = p.zwei; RECHTS = p.zweite.x; RHOCH = p.zweite.hoehe; } }, linksAb = l => (l.some(t => t.duese === 2) ? Math.ceil(RECHTS[0]) : 0);
  const FARBE = { 'PETG': '#4aa96c', 'PETG Matte': '#5b8f6b', 'PLA': '#d9d9d9', 'PLA Matte': '#cfcfcf', 'TPU': '#4d7fe0', 'PETG-CF': '#6b7177', 'PA6-CF': '#50555a', 'PA-CF': '#50555a', 'PLA-CF': '#5d6268' };
  // colour in the picture, its name, and what it is good for in one plain line (the many switches were not clear to users)
  const ART = { 'Outer wall': ['#f07b32', 'Außenwand', 'Das siehst Du am fertigen Teil'], 'Inner wall': ['#f6c445', 'Innenwand', 'Macht die Wand stabil'], 'Overhang wall': ['#3b67d6', 'Überhang', 'Hängt über, wird etwas rauer'], 'Sparse infill': ['#a8433f', 'Füllung', 'Das Muster im Inneren'], 'Internal solid infill': ['#8f5fc0', 'Volle Schicht', 'Dichte Lage unter Boden und Decke'],
    'Top surface': ['#e0524a', 'Deckschicht', 'Die Oberseite'], 'Bottom surface': ['#4f8fd0', 'Boden', 'Liegt auf der Platte'], 'Bridge': ['#4ab3d8', 'Brücke', 'Spannt frei von Kante zu Kante'], 'Support': ['#4fae57', 'Stütze', 'Brichst Du nach dem Druck ab'], 'Support interface': ['#8fd38a', 'Stützkontakt', 'Zwischen Stütze und Teil'], 'Brim': ['#7f8c95', 'Rand', 'Hält das Teil auf der Platte fest'], 'Gap infill': ['#d9d9d9', 'Lücke', 'Füllt schmale Stellen'], 'Prime tower': ['#9aa5ad', 'Spülturm', 'Spült die Düse beim Farbwechsel'], 'Other': ['#9aa5ad', 'Sonstiges', ''] };
  const KRAFT = { leicht: ['Leicht', 10, 2], normal: ['Normal', 15, 3], stabil: ['Stabil', 35, 5] };
  const dauer = m => (m >= 60 ? Math.floor(m / 60) + ' h ' : '') + (m % 60) + ' min', komma = (x, n = 1) => x.toFixed(n).replace('.', ',').replace(/,0$/, '');

  // ---------------- small maths: 3 x 3 rotations, row-major
  const mal = (a, b) => { const r = []; for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) r.push(a[i * 3] * b[j] + a[i * 3 + 1] * b[3 + j] + a[i * 3 + 2] * b[6 + j]); return r; };
  const auf = (m, x, y, z) => [m[0] * x + m[1] * y + m[2] * z, m[3] * x + m[4] * y + m[5] * z, m[6] * x + m[7] * y + m[8] * z];
  function nachUnten(n) {          // the shortest turn that points n down
    const l = Math.hypot(...n), x = n[0] / l, y = n[1] / l, z = n[2] / l, c = -z;
    if (c > .999999) return [1, 0, 0, 0, 1, 0, 0, 0, 1];
    if (c < -.999999) return [1, 0, 0, 0, -1, 0, 0, 0, -1];
    const ax = -y, ay = x, s = Math.hypot(ax, ay), ux = ax / s, uy = ay / s, t = 1 - c;          // axis = n x (0,0,-1)
    return [c + ux * ux * t, ux * uy * t, uy * s, ux * uy * t, c + uy * uy * t, -ux * s, -uy * s, ux * s, c];
  }
  const drehZ = g => { const a = g * Math.PI / 180, c = Math.cos(a), s = Math.sin(a); return [c, -s, 0, s, c, 0, 0, 0, 1]; };

  // ---------------- a part's triangles and what a position means for the print
  const NETZE = new Map();
  async function netz(id) {
    if (!NETZE.has(id)) NETZE.set(id, (async () => {
      const r = await fetch(basis() + 'slicer/netz?teil=' + encodeURIComponent(id)); if (!r.ok) throw Error((await VibeJson(r)).error || 'Bauteil nicht lesbar');
      const pos = new Float32Array(await r.arrayBuffer()), n = pos.length / 9, nrm = new Float32Array(n * 3), fl = new Float32Array(n);
      let gesamt = 0;
      for (let i = 0; i < n; i++) {
        const k = i * 9, ux = pos[k + 3] - pos[k], uy = pos[k + 4] - pos[k + 1], uz = pos[k + 5] - pos[k + 2], vx = pos[k + 6] - pos[k], vy = pos[k + 7] - pos[k + 1], vz = pos[k + 8] - pos[k + 2];
        const x = uy * vz - uz * vy, y = uz * vx - ux * vz, z = ux * vy - uy * vx, l = Math.hypot(x, y, z) || 1;
        nrm[i * 3] = x / l; nrm[i * 3 + 1] = y / l; nrm[i * 3 + 2] = z / l; fl[i] = l / 2; gesamt += l / 2;
      }
      return { pos, n, nrm, fl, gesamt, gl: null };
    })().catch(e => { NETZE.delete(id); throw e; }));
    return NETZE.get(id);
  }
  function lage(g, m) {          // box, area on the bed, area that hangs in the air (flatter than 40°)
    const lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9], p = g.pos;
    for (let i = 0; i < p.length; i += 3) {
      const x = m[0] * p[i] + m[1] * p[i + 1] + m[2] * p[i + 2], y = m[3] * p[i] + m[4] * p[i + 1] + m[5] * p[i + 2], z = m[6] * p[i] + m[7] * p[i + 1] + m[8] * p[i + 2];
      if (x < lo[0]) lo[0] = x; if (x > hi[0]) hi[0] = x; if (y < lo[1]) lo[1] = y; if (y > hi[1]) hi[1] = y; if (z < lo[2]) lo[2] = z; if (z > hi[2]) hi[2] = z;
    }
    // (a shape read back from the paths of an old file is a stack of slabs: a face that lies on another one at the same height hangs over nothing. "2453 cm² in der Luft" stood on a part of 250)
    let boden = 0, luft = 0; const eben = new Map(), mass = Math.cbrt(Math.abs(m[0] * (m[4] * m[8] - m[5] * m[7]) - m[1] * (m[3] * m[8] - m[5] * m[6]) + m[2] * (m[3] * m[7] - m[4] * m[6]))), fl = mass * mass;
    for (let i = 0; i < g.n; i++) {
      const nz = (m[6] * g.nrm[i * 3] + m[7] * g.nrm[i * 3 + 1] + m[8] * g.nrm[i * 3 + 2]) / mass; if (nz > -.766 && nz < .999) continue;
      const k = i * 9, z = (a => m[6] * p[k + a] + m[7] * p[k + a + 1] + m[8] * p[k + a + 2] - lo[2]), zm = Math.max(z(0), z(3), z(6)); if (nz > 0) { const h = Math.round(zm * 25); eben.set(h, (eben.get(h) || 0) + g.fl[i] * fl); continue; }
      if (zm < .06) boden += g.fl[i] * fl; else if (zm > .3) { if (nz < -.999) { const h = Math.round(zm * 25); eben.set('u' + h, (eben.get('u' + h) || 0) + g.fl[i] * fl); } else luft += g.fl[i] * fl; }
    }
    eben.forEach((f, h) => { if (typeof h === 'string') luft += Math.max(0, f - (eben.get(+h.slice(1)) || 0)); });
    return { lo, hi, gr: [hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]], boden, luft };
  }
  const kosten = (g, l) => 3 * l.luft / g.gesamt + .35 * l.gr[2] / Math.max(...l.gr) - .8 * Math.min(1, l.boden / Math.max(1, l.gr[0] * l.gr[1])) + (l.boden < 25 ? 1 : 0);
  function besteLage(g) {
    const topf = new Map();
    for (let i = 0; i < g.n; i++) { const k = [0, 1, 2].map(a => Math.round(g.nrm[i * 3 + a] * 40)).join(); const t = topf.get(k); if (t) t.f += g.fl[i]; else topf.set(k, { f: g.fl[i], n: [g.nrm[i * 3], g.nrm[i * 3 + 1], g.nrm[i * 3 + 2]] }); }
    const kand = [...topf.values()].sort((a, b) => b.f - a.f).slice(0, 18).map(t => t.n).concat([[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]]);
    let best = null;
    for (const n of kand) {
      const m = nachUnten(n), l = lage(g, m); if (l.gr[2] > BZ || l.gr[0] > BX || l.gr[1] > BY) continue;
      const k = kosten(g, l); if (!best || k < best.k - 1e-6) best = { k, m };
    }
    return best ? best.m : [1, 0, 0, 0, 1, 0, 0, 0, 1];
  }

  // ---------------- drawing
  const VS_NETZ = `#version 300 es
in vec3 p; in vec3 n; uniform mat3 R; uniform vec3 T; uniform mat4 M; out vec3 w; out vec3 k; void main(){ k=R*p+T; w=R*n; gl_Position=M*vec4(k,1.); }`;
  // (a very dark colour times any light stays black: there the light is added, or a black part is a blob without a shape. The same in review8.js and, for the pictures, in werkstatt_x2d.VORSCHAU)
  const FS_NETZ = `#version 300 es
precision highp float; in vec3 w; in vec3 k; uniform vec3 F; uniform float G; uniform float A; out vec4 o; void main(){ vec3 n=normalize(w); float l=.5+.32*max(0.,dot(n,normalize(vec3(-.35,-.6,.75))))+.22*max(0.,n.z); vec3 c=F;
 if(k.z>.3){ if(n.z<-.766) c=vec3(.88,.2,.16); else if(n.z<-.64) c=mix(F,vec3(.95,.6,.15),.75); }
 float d=1.-smoothstep(.04,.34,max(c.r,max(c.g,c.b))); c=c*l+d*.42*max(0.,l-.5); c=mix(c,vec3(.18,.43,.88),G*.28); o=vec4(c,A); }`;
  const VS_LIN = `#version 300 es
in vec3 p; uniform mat4 M; void main(){ gl_Position=M*vec4(p,1.); }`;
  const FS_LIN = `#version 300 es
precision mediump float; uniform vec4 F; out vec4 o; void main(){ o=F; }`;
  // the plate as it lies in the printer: 258 x 258 mm with a tab in front and one behind (the shape of the plates for a bed of 256 mm; any other bed is a plain rounded one), rough or smooth
  const VS_PLATTE = `#version 300 es
in vec3 p; uniform mat4 M; out vec2 q; void main(){ q=p.xy; gl_Position=M*vec4(p,1.); }`;
  const FS_PLATTE = `#version 300 es
precision highp float; in vec2 q; uniform vec3 F; uniform vec3 S; uniform float G; out vec4 o;
float h(vec2 a){ return fract(sin(dot(a,vec2(12.9898,78.233)))*43758.5453); }
void main(){ float k=mix(1.,.86+.28*h(floor(q*1.6)),G)*(1.+.05*sin((q.x+q.y)*.012)*(1.-G)); vec3 c=F*k; vec2 r=abs(fract(q/32.+.5)-.5)*32.; float w=fwidth(q.x)*.9; float l=1.-smoothstep(0.,w,min(r.x,r.y)); if(q.x>-.5&&q.x<S.x+.5&&q.y>-.5&&q.y<S.y+.5) c=mix(c,c*.8,l*.55); if(abs(q.y-S.z)<.35&&q.x>0.&&q.x<S.x) c=mix(c,vec3(.95,.55,.2),.7); o=vec4(c,1.); }`;
  const bogen = (x, y, r2, a, b) => Array.from({ length: 7 }, (_, i) => { const w = (a + (b - a) * i / 6) * Math.PI / 180; return [x + r2 * Math.cos(w), y + r2 * Math.sin(w)]; });
  const PLATTE = [[...bogen(249.5, 249.5, 7.5, 0, 90), ...bogen(6.5, 249.5, 7.5, 90, 180), ...bogen(6.5, 6.5, 7.5, 180, 270), [257, -1], [257, 8]], [[69, 8], [69, -1], [72.5, -2.5], [79.5, -9.5], [83, -11], ...bogen(249.5, -3.5, 7.5, 270, 360), [257, 8]], [[165, 249], [165, 257], [161.5, 258.5], [156.5, 263.5], [153, 265], [103, 265], [99.5, 263.5], [94.5, 258.5], [91, 257], [91, 249]]];
  const schlicht = () => [[...bogen(BX - 6.5, BY - 6.5, 7.5, 0, 90), ...bogen(6.5, BY - 6.5, 7.5, 90, 180), ...bogen(6.5, 6.5, 7.5, 180, 270), ...bogen(BX - 6.5, 6.5, 7.5, 270, 360)]];
  const SCHLITZE = [[[106, 257], [150, 257], [150, 259], [106, 259]], [[235, -1], [248.5, -1], [248.5, -8], [241.7, -8]], [[223.5, -1], [230.5, -1], [237, -8], [223.5, -8]]];
  const faecher = (l, z) => new Float32Array(l.flatMap(p => p.slice(1, -1).flatMap((_, i) => [p[0], p[i + 1], p[i + 2]].flatMap(q => [q[0], q[1], z]))));

  const VS_BAND = `#version 300 es
in vec2 e; in vec4 s; in float z; in float b; in float t; uniform mat4 M; uniform float O; uniform float H; uniform vec3 C[16]; uniform float V[16]; uniform vec3 S[16]; uniform float Q; out vec3 c; out float li;
void main(){ int v=int(t+.5),i=v&15,fi=v>>4; vec2 a=s.xy*.01,q=s.zw*.01,d=q-a; float l=length(d); d=l>0.?d/l:vec2(1.,0.); vec2 n=vec2(-d.y,d.x); float w=b*.01,zz=z*.01;
 vec2 P=mix(a,q,e.x)+d*(e.x*2.-1.)*w*.3+n*e.y*w*.5; vec3 N=normalize(vec3(n*e.y*1.2,1.-abs(e.y)*.65));
 li=.52+.34*max(0.,dot(N,normalize(vec3(-.35,-.6,.75))))+.22*N.z; if(zz<O-.001) li*=.86; c=Q>.5?S[fi]:C[i]; gl_Position=V[i]<.5?vec4(2.,2.,2.,1.):M*vec4(P,zz-abs(e.y)*H*.7,1.); }`;
  const FS_BAND = `#version 300 es
precision mediump float; in vec3 c; in float li; out vec4 o; void main(){ o=vec4(c*li,1.); }`;

  function maler(cv) {
    const gl = cv.getContext('webgl2', { antialias: true, alpha: false, preserveDrawingBuffer: false }); if (!gl) return null;
    const prog = (v, f, a) => { const p = gl.createProgram(); [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]].forEach(([t, s]) => { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS)) throw Error(gl.getShaderInfoLog(x)); gl.attachShader(p, x); }); a.forEach((n, i) => gl.bindAttribLocation(p, i, n)); gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw Error(gl.getProgramInfoLog(p)); const u = {}; for (let i = 0, k = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i < k; i++) { const n = gl.getActiveUniform(p, i).name.replace('[0]', ''); u[n] = gl.getUniformLocation(p, n); } return { p, u }; };
    const N = prog(VS_NETZ, FS_NETZ, ['p', 'n']), L = prog(VS_LIN, FS_LIN, ['p']), B = prog(VS_BAND, FS_BAND, ['e', 's', 'z', 'b', 't']), Z = prog(VS_PLATTE, FS_PLATTE, ['p']);
    const puffer = d => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, d, gl.STATIC_DRAW); return b; };
    let dPl = faecher(PLATTE, -.05), bPl = puffer(dPl), dSc = faecher(SCHLITZE, .02), bSc = puffer(dSc); const bE = puffer(new Float32Array([0, -1, 1, -1, 0, 0, 1, 0, 0, 1, 1, 1]));
    const kasten = (() => { const v = [[-1, -1, 0], [1, -1, 0], [1, 1, 0], [-1, 1, 0], [-1, -1, 1], [1, -1, 1], [1, 1, 1], [-1, 1, 1]], fl = [[4, 5, 6, 7, 0, 0, 1], [0, 1, 5, 4, 0, -1, 0], [1, 2, 6, 5, 1, 0, 0], [2, 3, 7, 6, 0, 1, 0], [3, 0, 4, 7, -1, 0, 0]], p = [], n = []; fl.forEach(q => [0, 1, 2, 0, 2, 3].forEach(i => { p.push(...v[q[i]]); n.push(q[4], q[5], q[6]); })); return { p: puffer(new Float32Array(p)), n: puffer(new Float32Array(n)), z: p.length / 3 }; })();
    const k = { gier: -.55, nick: .62, weit: 420, ziel: [128, 128, 20] }; let M = null, auge = null, band = null;
    const inv = () => { const cg = Math.cos(k.gier), sg = Math.sin(k.gier), cn = Math.cos(k.nick), sn = Math.sin(k.nick); return { r: [cg, sg, 0], v: [-sg * cn, cg * cn, -sn], o: [-sg * sn, cg * sn, cn] }; };          // right, into the scene, up
    function matrix() {
      const { r, v, o } = inv(), W = cv.width, H = cv.height, f = 1 / Math.tan(.32), as = W / H, fx = as < 1 ? f : f / as, fy = as < 1 ? f * as : f, na = Math.max(1, k.weit * .02), fe = k.weit * 4 + 800;
      auge = [0, 1, 2].map(i => k.ziel[i] - v[i] * k.weit); const d = a => -(a[0] * auge[0] + a[1] * auge[1] + a[2] * auge[2]);
      const zr = [r[0], r[1], r[2], d(r)], zo = [o[0], o[1], o[2], d(o)], zv = [v[0], v[1], v[2], d(v)], a = (fe + na) / (fe - na), b = -2 * fe * na / (fe - na);
      M = new Float32Array(16); for (let i = 0; i < 4; i++) { M[i * 4] = fx * zr[i]; M[i * 4 + 1] = fy * zo[i]; M[i * 4 + 2] = a * zv[i] + (i === 3 ? b : 0); M[i * 4 + 3] = zv[i]; }
      k.fx = fx; k.fy = fy;
    }
    function strahl(px, py) { const { r, v, o } = inv(), b = cv.getBoundingClientRect(), x = ((px - b.left) / b.width * 2 - 1) / k.fx, y = (1 - (py - b.top) / b.height * 2) / k.fy; return { a: auge, d: [0, 1, 2].map(i => v[i] + r[i] * x + o[i] * y) }; }
    const attr = (i, b, n, t, norm, st, of, div) => { gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, t, norm, st, of); gl.vertexAttribDivisor(i, div || 0); };
    const aus = () => { for (let i = 0; i < 5; i++) { gl.disableVertexAttribArray(i); gl.vertexAttribDivisor(i, 0); } };
    const hex = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255);
    function male(sz) {
      const q = Math.min(devicePixelRatio || 1, 2), W = Math.round(cv.clientWidth * q), H = Math.round(cv.clientHeight * q); if (!W || !H) return; if (cv.width !== W || cv.height !== H) { cv.width = W; cv.height = H; }
      matrix(); gl.viewport(0, 0, W, H); const dunkel = document.documentElement.dataset.theme === 'dark';
      gl.clearColor(...(dunkel ? [.1, .11, .12, 1] : [.945, .953, .96, 1])); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT); gl.enable(gl.DEPTH_TEST);
      const pl = sz.platte || { farbe: '#b8935a', platte: 'textur' }, unten = auge[2] < 0; if (!unten) { gl.useProgram(Z.p); gl.uniformMatrix4fv(Z.u.M, false, M); attr(0, bPl, 3, gl.FLOAT, false, 0, 0); gl.uniform3f(Z.u.F, ...hex(pl.farbe)); gl.uniform3f(Z.u.S, BX, BY, VORN); gl.uniform1f(Z.u.G, pl.platte === 'textur' ? 1 : pl.platte === 'super' ? .5 : 0); gl.drawArrays(gl.TRIANGLES, 0, dPl.length / 3); }
      if (!unten) { gl.useProgram(L.p); gl.uniformMatrix4fv(L.u.M, false, M); attr(0, bSc, 3, gl.FLOAT, false, 0, 0); gl.uniform4f(L.u.F, ...(dunkel ? [.1, .11, .12, 1] : [.945, .953, .96, 1])); gl.drawArrays(gl.TRIANGLES, 0, dSc.length / 3); } aus();
      if (sz.teile) {
        gl.useProgram(N.p); gl.uniformMatrix4fv(N.u.M, false, M);
        for (const t of sz.teile) {
          const g = t.g; if (!g.gl) { const nn = new Float32Array(g.pos.length); for (let i = 0; i < g.n; i++) for (let j = 0; j < 3; j++) for (let a = 0; a < 3; a++) nn[i * 9 + j * 3 + a] = g.nrm[i * 3 + a]; g.gl = { von: gl, p: puffer(g.pos), n: puffer(nn) }; }
          attr(0, g.gl.p, 3, gl.FLOAT, false, 0, 0); attr(1, g.gl.n, 3, gl.FLOAT, false, 0, 0); const m = t.m, l = t.l;
          gl.uniformMatrix3fv(N.u.R, false, [m[0], m[3], m[6], m[1], m[4], m[7], m[2], m[5], m[8]]); gl.uniform3f(N.u.T, t.x - (l.lo[0] + l.hi[0]) / 2, t.y - (l.lo[1] + l.hi[1]) / 2, -l.lo[2]);
          gl.uniform1f(N.u.G, t === sz.wahl && !sz.stueck && sz.teile.length > 1 ? 1 : 0); gl.uniform1f(N.u.A, 1); let ab = 0; const st = (t.farben || [{ farbe: t.farbe, n: g.n }]).map(q => { const r = { q, ab }; ab += q.n; return r; }).filter(r => !r.q.weg), mein = sz.stueck && st.some(r => r.q === sz.stueck), zug = r => { gl.uniform3f(N.u.F, ...hex(r.q.farbe || '#4aa96c')); gl.drawArrays(gl.TRIANGLES, r.ab * 3, r.q.n * 3); };
          if (!mein) st.forEach(zug); else { st.filter(r => r.q === sz.stueck).forEach(zug); gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false); gl.uniform1f(N.u.A, .16); st.filter(r => r.q !== sz.stueck).forEach(zug); gl.depthMask(true); gl.disable(gl.BLEND); gl.uniform1f(N.u.A, 1); }          // (the piece that is picked is seen through the others: writing under the first layer)
                   // (a thing of several colours: its pieces lie one after the other)
        }
        if (sz.turm) {          // (the block a nozzle change is wiped on: a stand-in, its height is the tallest part's)
          attr(0, kasten.p, 3, gl.FLOAT, false, 0, 0); attr(1, kasten.n, 3, gl.FLOAT, false, 0, 0); const w = TURM / 2 - 4, h = Math.max(6, sz.turm.hoch || 20); gl.uniformMatrix3fv(N.u.R, false, [w, 0, 0, 0, w, 0, 0, 0, h]); gl.uniform3f(N.u.T, sz.turm.x, sz.turm.y, 0); gl.uniform3f(N.u.F, .62, .66, .69); gl.uniform1f(N.u.G, 0); gl.drawArrays(gl.TRIANGLES, 0, kasten.z);
        }
        aus();
      }
      if (unten) { gl.enable(gl.BLEND); gl.blendFunc(gl.SRC_ALPHA, gl.ONE_MINUS_SRC_ALPHA); gl.depthMask(false); gl.useProgram(L.p); gl.uniformMatrix4fv(L.u.M, false, M); attr(0, bPl, 3, gl.FLOAT, false, 0, 0); gl.uniform4f(L.u.F, ...hex(pl.farbe), .13); gl.drawArrays(gl.TRIANGLES, 0, dPl.length / 3); aus(); gl.depthMask(true); gl.disable(gl.BLEND); }          // (from below the plate is glass: what is written on the underside can be read)
      if (sz.bahn && band) {
        gl.useProgram(B.p); gl.uniformMatrix4fv(B.u.M, false, M); gl.uniform1f(B.u.H, .2); gl.uniform1f(B.u.O, sz.bahn.z[sz.bis]); gl.uniform3fv(B.u.C, sz.bahn.farben); gl.uniform1fv(B.u.V, sz.sicht); gl.uniform3fv(B.u.S, sz.stoffe); gl.uniform1f(B.u.Q, sz.nachStoff ? 1 : 0);
        attr(0, bE, 2, gl.FLOAT, false, 0, 0); attr(1, band, 4, gl.SHORT, false, 12, 0, 1); attr(2, band, 1, gl.UNSIGNED_SHORT, false, 12, 8, 1); attr(3, band, 1, gl.UNSIGNED_BYTE, false, 12, 10, 1); attr(4, band, 1, gl.UNSIGNED_BYTE, false, 12, 11, 1);
        gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 6, sz.bahn.ende[sz.bis]); aus();
      }
    }
    const bett = () => { if (BX === 256 && BY === 256) return; gl.deleteBuffer(bPl); dPl = faecher(schlicht(), -.05); bPl = puffer(dPl); dSc = new Float32Array(0); k.ziel = [BX / 2, BY / 2, 20]; };
    return { k, male, strahl, bett, achsen: inv, band(d) { if (band) gl.deleteBuffer(band); band = d ? puffer(d) : null; }, weg() { NETZE.forEach(p => p.then(g => { g.gl = null; }, () => {})); const x = gl.getExtension('WEBGL_lose_context'); if (x) x.loseContext(); } };
  }

  // ---------------- the layers of a file
  async function bahnen(datei) {
    const r = await fetch(basis() + 'slicer/schichten?datei=' + encodeURIComponent(datei)); if (!r.ok) throw Error((await VibeJson(r)).error || 'Schichten nicht lesbar');
    const b = await r.arrayBuffer(), dv = new DataView(b), kl = dv.getUint32(4, true), kopf = JSON.parse(new TextDecoder().decode(new Uint8Array(b, 8, kl))), n = kopf.n; let o = 8 + kl;
    const xs = new Int16Array(b, o, n); o += 2 * n; const ys = new Int16Array(b, o, n); o += 2 * n; const ts = new Uint8Array(b, o, n); o += n; const ws = new Uint8Array(b, o, n);
    let k = 0; for (let i = 0; i < n; i++) if (ts[i] !== 255) k++;
    const aus = new ArrayBuffer(k * 12), a = new DataView(aus), ende = []; let j = 0, box = [1e9, 1e9, -1e9, -1e9];
    for (let s = 0; s < kopf.z.length; s++) {
      const e = s + 1 < kopf.i.length ? kopf.i[s + 1] : n, z = Math.round(kopf.z[s] * 100);
      for (let i = kopf.i[s]; i < e; i++) {
        if (ts[i] === 255) continue; const q = j * 12; a.setInt16(q, xs[i - 1], true); a.setInt16(q + 2, ys[i - 1], true); a.setInt16(q + 4, xs[i], true); a.setInt16(q + 6, ys[i], true); a.setUint16(q + 8, z, true); a.setUint8(q + 10, ws[i]); a.setUint8(q + 11, ts[i]); j++;
        if (xs[i] < box[0]) box[0] = xs[i]; if (xs[i] > box[2]) box[2] = xs[i]; if (ys[i] < box[1]) box[1] = ys[i]; if (ys[i] > box[3]) box[3] = ys[i];
      }
      ende.push(j);
    }
    const farben = new Float32Array(48); kopf.typen.forEach((t, i) => { const h = (ART[t] || ART.Other)[0]; for (let q = 0; q < 3; q++) farben[i * 3 + q] = parseInt(h.slice(1 + q * 2, 3 + q * 2), 16) / 255; });
    return { daten: aus, ende, z: kopf.z, typen: kopf.typen, benutzt: kopf.benutzt, farben, box: box.map(v => v / 100) };
  }

  // ---------------- the page
  // the infill patterns as seen in a cut part: small drawings, each a path over 40 x 40
  const BILD = { grid: 'M-4 12L28 44M12-4L44 28M-4 28L16 48M28-4L48 16M-4 28L28-4M12 44L44 12M-4 12L12-4M28 44L48 24', gyroid: 'M-4 8Q3-2 10 8T24 8T38 8T52 8M-4 20Q3 10 10 20T24 20T38 20T52 20M-4 32Q3 22 10 32T24 32T38 32T52 32',
    honeycomb: 'M8 0L14 4V12L8 16L2 12V4ZM20 0L26 4V12L20 16L14 12V4ZM32 0L38 4V12L32 16L26 12V4ZM14 12V4M2 12L8 16V24L2 28L-4 24V16ZM14 12L20 16V24L14 28L8 24V16ZM26 12L32 16V24L26 28L20 24V16ZM38 12L44 16V24L38 28L32 24V16ZM8 24L14 28V36L8 40L2 36V28ZM20 24L26 28V36L20 40L14 36V28ZM32 24L38 28V36L32 40L26 36V28Z',
    cubic: 'M0 10H40M0 30H40M5-2L30 42M-5 18L10 42M25-2L45 34M35-2L10 42M15-2L-5 34M45 18L30 42', adaptivecubic: 'M0 10H40M0 34H40M8-2L34 42M32-2L6 42M20 10L27 22L13 22Z', crosshatch: 'M0 5H20M0 11H20M0 17H20M25 0V20M31 0V20M37 0V20M5 20V40M11 20V40M17 20V40M20 25H40M20 31H40M20 37H40',
    triangles: 'M0 6H40M0 22H40M0 38H40M-2 38L18-2M14 42L36-2M32 42L44 18M-2 6L18 46M10-2L32 42M28-2L44 30', '3dhoneycomb': 'M12 2H28L38 12V28L28 38H12L2 28V12ZM2 12L-4 6M38 12L44 6M2 28L-4 34M38 28L44 34M14 14H26V26H14Z', concentric: 'M3 3H37V37H3ZM10 10H30V30H10ZM17 17H23V23H17Z', lightning: 'M4 40L12 26L8 16L16 4M12 26L20 32L26 22L22 12M26 22L36 28L40 18M20 32L22 42', 'zig-zag': 'M0 6H40M0 13H40M0 20H40M0 27H40M0 34H40' };
  const muster = id => { const NS = 'http://www.w3.org/2000/svg', v = document.createElementNS(NS, 'svg'), p = document.createElementNS(NS, 'path'); v.setAttribute('viewBox', '0 0 40 40'); v.setAttribute('class', 'sl-muster'); p.setAttribute('d', BILD[id] || BILD.grid); v.append(p); return v; };
  const familie = s => ['PETG', 'PLA', 'PA', 'TPU'].find(f => s.startsWith(f)) || s, matt = s => s.replace('Matte', 'matt'), DUESE = { 1: 'links', 2: 'rechts' };
  let offen = false;
  async function aufmachen({ teile, datei, aendern } = {}) {
    if (offen) return; offen = true; if (S.archiv) NETZE.clear();
    const box = el('section', 'sl'), kopf = el('header', 'sl-kopf'), buehne = el('div', 'sl-buehne'), cv = el('canvas', 'sl-cv'), tafel = el('div', 'sl-tafel'), reiter = el('div', 'sl-reiter'), info = el('div', 'sl-info');
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', 'Slicer');
    let M = null, tot = false, d = null, uhr = 0, rahmen = 0;
    const zu = S.schicht(() => { merke(true); tot = true; offen = false; removeEventListener('pagehide', gleich); clearTimeout(uhr); if (M) M.weg(); box.remove(); removeEventListener('resize', neu); if (window.VibeFertigen) VibeFertigen.holen(); });
    kopf.append(knopf('sl-zu', 'zurueck', '', zu, 'Schließen'), el('b', '', 'Slicer'), knopf('sl-akte', '📁', 'Dateien', () => akten(), 'Fertige Druckdateien'));
    const bUnten = knopf('sl-unten', 'flip-vertical-2', '', () => { if (!M) return; const von = M.k.nick, bis = von < 0 ? .62 : -.8, t0 = performance.now(), zug = t => { if (tot) return; const p = Math.min(1, (t - t0) / 450); M.k.nick = von + (bis - von) * p * (2 - p); neu(); if (p < 1) requestAnimationFrame(zug); }; requestAnimationFrame(zug); }, 'Unterseite ansehen'); buehne.append(cv, info, bUnten); box.append(kopf, reiter, buehne, tafel); document.body.append(box);
    tafel.append(el('p', 'sl-warte', 'Lädt …'));
    try { M = maler(cv); } catch (e) { console.error(e); }
    if (!M) { tafel.replaceChildren(el('p', 'sl-warte', '⚠️ Dieser Browser kann kein 3D zeigen.')); return; }

    // what the user changes is kept automatically, a moment after the change and when leaving: which way each part lies, where, its filament, every setting. It comes back
    // the next time these same parts are opened, on any device (werkstatt_slicer.entwurf)
    let ids0 = '', zuletzt = null, merkuhr = 0; const gleich = () => merke(true);
    const stand0 = () => JSON.stringify({ misch, platten: platten.map(p => Object.assign(Object.fromEntries(EINST.map(e => [e, p[e]])), { key: p.key, nr: p.nr, pausen: p.pausen || [], turm: p.turm ? { x: p.turm.x, y: p.turm.y } : null, teile: p.teile.map(t => ({ id: t.id, form: t.form, m: t.m, x: t.x, y: t.y, fest: !!t.fest, stoff: t.stoff, farbe: t.farbe, duese: t.duese, spule: t.spule })) })) });
    function merke(jetzt) {
      clearTimeout(merkuhr); if (tot || S.archiv || !ids0 || zuletzt === null || !platten.length) return; const s = stand0(); if (s === zuletzt) return;
      const ab = () => { zuletzt = s; fetch('/p/' + S.pid + '/vibe/slicer/entwurf', { method: 'POST', keepalive: s.length < 60000, headers: { 'Content-Type': 'application/json', 'X-Project-Token': (document.querySelector('meta[name="project-token"]') || {}).content || '' }, body: '{"schluessel":' + JSON.stringify(ids0) + ',"d":' + s + '}' }).catch(() => { zuletzt = ''; }); };
      if (jetzt) ab(); else merkuhr = setTimeout(ab, 600);
    }
    addEventListener('pagehide', gleich);

    // a bed: { nr, key, teile, wahl, turm, + its settings }. misch: parts of different filaments share a bed when their kind allows it
    const platten = []; let P = null, werkzeug = '', sicht = null, misch = false, auf = '', platteWahl = null;
    const farbig = () => { const f = new Float32Array(48).fill(.6); (sicht && sicht.e.filamente || []).forEach((x, i) => { for (let q = 0; q < 3; q++) f[i * 3 + q] = parseInt(String(x.farbe || '#999999').slice(1 + q * 2, 3 + q * 2), 16) / 255; }); return f; };
    const szene = () => ({ platte: platteWahl, ...(sicht ? { bahn: sicht.b, bis: sicht.bis, sicht: sicht.an, stoffe: farbig(), nachStoff: sicht.nachStoff } : { teile: P ? P.teile : [], wahl: P && P.wahl, stueck: P && P.stueck, turm: P && P.turm && Object.assign(P.turm, { hoch: Math.max(...P.teile.map(t => t.l.gr[2])) }) }) });
    const neu = () => { if (!rahmen && !tot) rahmen = requestAnimationFrame(() => { rahmen = 0; if (!tot) M.male(szene()); }); };
    addEventListener('resize', neu); if (window.ResizeObserver) new ResizeObserver(neu).observe(buehne);
    function blick(b) { const gr = Math.max(60, b[2] - b[0], b[3] - b[1], (b[4] || 0) * 1.1); M.k.ziel = [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2, (b[4] || 0) * .42]; M.k.weit = gr * 2.15; neu(); }
    function blickP() { if (!P || !P.teile.length) return blick([0, 0, BX, BY, 0]); const b = [1e9, 1e9, -1e9, -1e9, 0]; P.teile.forEach(t => { b[0] = Math.min(b[0], t.x - t.l.gr[0] / 2); b[1] = Math.min(b[1], t.y - t.l.gr[1] / 2); b[2] = Math.max(b[2], t.x + t.l.gr[0] / 2); b[3] = Math.max(b[3], t.y + t.l.gr[1] / 2); b[4] = Math.max(b[4], t.l.gr[2]); }); blick(b); }

    // ---- filaments: a part carries kind, colour and nozzle; the spools come from the user's stock. What sits in the printer right now has no say
    const einz = t => (t.farben ? t.farben.filter(q => !q.weg) : [t]), fk1 = t => [t.stoff, t.farbe, t.duese].join('|'), fkey = t => einz(t).map(fk1).join('/'), stoffe = l => [...new Map(l.flatMap(einz).map(t => [fk1(t), t])).values()];          // (farben: the pieces of a thing of several colours, each with its own filament)
    const ausSpule = s => ({ stoff: s.stoff, farbe: s.farbe, duese: 1, spule: s.id }), offenFil = stoff => ({ stoff, farbe: d.farben[stoff] || '#9aa0a6', duese: 1, spule: '' });
    // the nozzle: which side and which size belong together, for it is one thing in the printer. drin: what it says is in there; the choice stays free of it
    const spule = x => d.spulen.find(s => s.id === x.spule), nurLinks = x => { const s = spule(x); return s ? !!s.links : familie(x.stoff) === 'TPU'; }, mm = p => p.mm || '0.4', drinMm = n => (d.drin || {})[n] || '', geht = (x, k) => { const s = spule(x), l = (s && s.groessen) || (d.groessen || {})[x.stoff]; return !l || l.includes(k); };
    const UEBLICH = { '0.2': '0.10', '0.4': '0.20', '0.6': '0.30', '0.8': '0.40' }, setzMm = (p, k) => { if (k === mm(p) || !d.duesen[k]) return; const war = UEBLICH[mm(p)]; p.lage = p.lage === war ? UEBLICH[k] : d.duesen[k].reduce((a, b) => (Math.abs(b - p.lage) < Math.abs(a - p.lage) ? b : a)); p.mm = k; };
    const falsch = (k, seiten) => [...new Set(seiten)].sort().filter(n => drinMm(n) && drinMm(n) !== k).map(n => (n === 2 ? 'Rechts' : 'Links') + ' steckt gerade ' + komma(+drinMm(n), 1) + ' mm.').join(' ');
    // the design's material and colour out of what the user has: the same kind first, else its family (PETG matt for PETG), the nearest colour
    const fern = (a, b) => { const z = f => [1, 3, 5].map(i => parseInt(String(f || '#999999').slice(i, i + 2), 16) || 0), p = z(a), q = z(b); return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]); };
    const vorgabe = (stoff, farbe) => { const w = s => (s.stoff === stoff ? 0 : 1000) + (farbe ? fern(s.farbe, farbe) : 0), l = d.spulen.filter(s => s.stoff === stoff || familie(s.stoff) === familie(stoff)).sort((a, b) => w(a) - w(b)); return l.length ? ausSpule(l[0]) : offenFil(stoff); };
    const filname = t => { const s = d.spulen.find(q => q.id === t.spule); return s ? s.name : matt(t.stoff) + ' fehlt'; };          // (what the design wants and the user does not have: it is shown, and the user picks one that is there)

    // ---- laying out: rows from the front strip that stays free to the back; what does not fit goes to the next bed
    function lege(liste, turmda) {          // one bed: [what lies on it, what is left, the wipe block]
      const links = linksAb(liste), s = [], uebrig = [], br = BX - links - 4, ho = BY - VORN - 4, turm = turmda ? { x: TURM / 2, y: TURM / 2 } : null; let x = turm ? TURM + LUFT : 0, y = 0, tief = turm ? TURM : 0;
      for (const t of liste) {
        const [w, h] = t.l.gr; let nx = x, ny = y, nt = tief; if (nx && nx + w > br) { nx = 0; ny += nt + LUFT; nt = 0; }
        if ((ny + h > ho || w > br) && (s.length || turm)) { uebrig.push(t); continue; }
        t.x = nx + w / 2; t.y = ny + h / 2; x = nx + w + LUFT; y = ny; tief = Math.max(nt, h); s.push(t);
      }
      if (s.length) { const rand = (k, a) => Math.max(...s.map(t => t[k] + t.l.gr[a] / 2), turm ? turm[k] + TURM / 2 : 0), mx = rand('x', 0), my = rand('y', 1), vx = Math.max(links, links + (BX - links - mx) / 2), vy = my > ho ? (BY - my) / 2 : VORN + (BY - VORN - my) / 2; [...s, ...(turm ? [turm] : [])].forEach(t => { t.x += vx; t.y += vy; }); }
      return [s, uebrig, turm];
    }
    // ways to lay the same parts, all of them sensible (not random or overlapping, and not too close to the edge): close together in the middle first, then with more air, wide, deep, spread
    const ANORD = [[1.1, 8, 'Kompakt in der Mitte'], [1.1, 18, 'Mit mehr Luft'], [2.6, 8, 'Breit'], [.42, 8, 'Tief'], [1.1, 34, 'Gut verteilt'], [1.8, 14, 'Breit mit Luft'], [.6, 14, 'Tief mit Luft']], wahlen = new Map();
    function ordne(liste, [form, luft], turmda) {          // -> [[part, x, y], …] on one bed with room to its edge, or null
      const l = [...liste.map(t => ({ t, w: t.l.gr[0], h: t.l.gr[1] })), ...(turmda ? [{ t: null, w: TURM, h: TURM }] : [])].sort((a, b) => b.h - a.h || b.w - a.w), links = linksAb(liste);
      const frei = [BX - links - 20, BY - VORN - 14], breit = Math.min(frei[0], Math.max(Math.max(...l.map(q => q.w)), Math.sqrt(l.reduce((a, q) => a + (q.w + luft) * (q.h + luft), 0) * form))), reihen = [];
      for (const q of l) { let z = reihen[reihen.length - 1]; if (!z || z.w + luft + q.w > breit + .01) reihen.push(z = { w: -luft, h: 0, l: [] }); z.w += luft + q.w; z.h = Math.max(z.h, q.h); z.l.push(q); }
      const hoch = reihen.reduce((a, z) => a + z.h + luft, -luft); if (hoch > frei[1] || Math.max(...reihen.map(z => z.w)) > frei[0]) return null;
      const aus = []; let y = VORN + 4 + (frei[1] - hoch) / 2; reihen.forEach(z => { let x = links + 10 + (frei[0] - z.w) / 2; z.l.forEach(q => { aus.push([q.t, x + q.w / 2, y + z.h / 2]); x += q.w + luft; }); y += z.h + luft; }); return aus;
    }
    function moeglich(liste) {          // the arrangements that fit and really differ from each other
      const turmda = stoffe(liste).length > 1, da = new Set(); return ANORD.map(a => [a[2], ordne(liste, a, turmda)]).filter(([, o]) => { if (!o) return false; const k = o.map(q => q.slice(1).map(v => Math.round(v / 3)).join()).sort().join(';'); return !da.has(k) && da.add(k); });
    }
    function packe(liste, key) {
      if (liste.every(t => t.fest) && stoffe(liste).length < 2) return [{ teile: liste, turm: null }];          // (a print of the archive lies as it lay then, until the user turns or adds something)
      const m = moeglich(liste); if (m.length) { const [, o] = m[(wahlen.get(key) || 0) % m.length]; let turm = null; o.forEach(([t, x, y]) => { if (t) { t.x = x; t.y = y; } else turm = { x, y }; }); return [{ teile: liste, turm }]; }
      const seiten = []; let rest = [...liste].sort((a, b) => b.l.gr[1] - a.l.gr[1] || b.l.gr[0] - a.l.gr[0]);
      while (rest.length) {
        let [s, uebrig, turm] = lege(rest, stoffe(rest).length > 1);
        if (stoffe(s).length < 2 && turm) { const k = fkey((s[0] || rest[0])), eine = rest.filter(t => fkey(t) === k); [s, uebrig] = lege(eine, false); uebrig = rest.filter(t => !s.includes(t)); turm = null; }          // (a part too big to share the bed with the wipe block lies alone)
        seiten.push({ teile: s, turm }); rest = uebrig;
      }
      return seiten;
    }
    const EINST = ['mm', 'lage', 'muster', 'fuellung', 'waende', 'kraft', 'stuetzen', 'nurbett', 'winkel', 'rand', 'randbreite', 'selbst'];
    function verteile() {
      const alt = new Map(platten.map(p => [p.key + '#' + p.nr, p])), vor = P, wahl = P && P.wahl, alle = platten.flatMap(p => p.teile), gruppen = new Map();
      alle.forEach(t => { const f = familie(t.stoff), k = misch && f !== 'TPU' ? f : fkey(t); if (!gruppen.has(k)) gruppen.set(k, []); gruppen.get(k).push(t); });
      platten.length = 0;
      gruppen.forEach((l, k) => packe(l, k).forEach((s, i) => { const a = alt.get(k + '#' + i) || Object.assign({}, vor ? Object.fromEntries(EINST.map(e => [e, vor[e]])) : { lage: '0.20', muster: 'grid', fuellung: 15, waende: 3, kraft: 'normal', nurbett: false, winkel: 30, randbreite: 5 }); platten.push(Object.assign(a, { key: k, nr: i, teile: s.teile, turm: s.turm, wahl: null })); }));
      platten.forEach(p => { if (!p.selbst) vorschlag(p); }); P = platten.find(p => wahl && p.teile.includes(wahl)) || platten.find(p => vor && p.key === vor.key) || platten[0] || null; if (P && wahl && P.teile.includes(wahl)) P.wahl = wahl;
    }
    function vorschlag(p) {          // supports and a brim when the shape asks for them; stronger for fibre
      const luft = p.teile.reduce((a, t) => a + t.l.luft, 0), wackel = p.teile.some(t => t.l.boden < 60 || t.l.gr[2] > 5 * Math.sqrt(Math.max(1, t.l.boden)));
      p.stuetzen = luft > 80 ? 'baum' : 'aus'; p.rand = wackel || p.teile.some(t => /^PA/.test(t.stoff)) ? 'aussen' : 'aus'; if (p.teile.some(t => /CF/.test(t.stoff)) && p.kraft === 'normal') Object.assign(p, { kraft: 'stabil', fuellung: KRAFT.stabil[1], waende: KRAFT.stabil[2] });
    }
    async function stueck(id) {
      const q = d.teile.find(t => t.id === id), g = await netz(q.von && d.teile.some(t => t.id === q.von) ? q.von : id); let m = q.gelegt ? q.m : besteLage(g), l = lage(g, m);
      if (q.gelegt && !d.start) { const b = besteLage(g), k = lage(g, b); if (kosten(g, k) < kosten(g, l) - .3) { m = b; l = k; } }          // (the design's way hangs far more in the air: the better side; "Entwurf" goes back)
      if (l.gr[2] > BZ || l.gr[0] > BX || l.gr[1] > BY) { const r = mal(drehZ(45), m), k = lage(g, r); if (k.gr[0] <= BX && k.gr[1] <= BY && k.gr[2] <= BZ) { m = r; l = k; } }
      return Object.assign({ id, name: q.name, form: q.form || '', stamm: q.von || q.id, entwurf: q.gelegt ? q.m : null, grund: q.grund, g, m, l, x: 128, y: 134 }, d.start ? { ...d.start.filamente[q.f], x: q.x, y: q.y, fest: q.fest, ...(new Set((q.stuecke || []).map(s => s.f)).size > 1 ? { farben: q.stuecke.map(s => ({ ...d.start.filamente[s.f], n: s.dreiecke, name: s.name, wo: s.wo || '' })) } : {}) } : vorgabe(q.filament, /^#[0-9a-f]{6}$/i.test(q.farbe || '') ? q.farbe : ''));
    }
    // its way on the bed (m) is a turn and, once it has been made bigger or smaller, that as well: the turns of the tools go on working on both
    const inv3 = m => { const d = m[0] * (m[4] * m[8] - m[5] * m[7]) - m[1] * (m[3] * m[8] - m[5] * m[6]) + m[2] * (m[3] * m[7] - m[4] * m[6]); return [m[4] * m[8] - m[5] * m[7], m[2] * m[7] - m[1] * m[8], m[1] * m[5] - m[2] * m[4], m[5] * m[6] - m[3] * m[8], m[0] * m[8] - m[2] * m[6], m[2] * m[3] - m[0] * m[5], m[3] * m[7] - m[4] * m[6], m[1] * m[6] - m[0] * m[7], m[0] * m[4] - m[1] * m[3]].map(v => v / d); };
    function drehe(t, m, rein) { t.m = rein && t.G ? mal(m, t.G) : m; t.l = lage(t.g, t.m); t.fest = false; }
    function groesser(t, f) { const alt = t.m, R = mal(alt, inv3(t.G || [1, 0, 0, 0, 1, 0, 0, 0, 1])), neu = alt.map((v, i) => v * f[Math.floor(i / 3)]); t.G = mal([R[0], R[3], R[6], R[1], R[4], R[7], R[2], R[5], R[8]], neu); drehe(t, neu); }
    const beste = t => { const b = besteLage(t.g); return t.G ? mal(b, t.G) : b; };

    // ---- the panel while laying
    const seg = (liste, jetzt, fn, name) => { const s = el('div', 'sl-seg'); s.setAttribute('role', 'group'); s.setAttribute('aria-label', name); liste.forEach(([w, t]) => { const b = el('button', '', t); b.type = 'button'; b.setAttribute('aria-pressed', String(w === jetzt)); b.onclick = () => fn(w); s.append(b); }); return s; };
    const zeile = (t, ...x) => { const z = el('div', 'sl-z'); z.append(el('span', '', t), ...x); return z; }, punkt = f => { const i = el('i', 'sl-punkt'); i.style.background = f; return i; };
    function malReiter() {
      reiter.replaceChildren(); reiter.hidden = platten.length < 2 || !!sicht; if (reiter.hidden) return;
      platten.forEach((p, i) => { const b = el('button'); b.type = 'button'; b.append(el('b', '', 'Bett ' + (i + 1)), ...stoffe(p.teile).map(t => punkt(t.farbe))); b.setAttribute('aria-pressed', String(p === P)); b.onclick = () => { P = p; werkzeug = ''; malTafel(); blickP(); }; reiter.append(b); });
    }
    const drin = t => t.x - t.l.gr[0] / 2 >= (t.duese === 2 ? RECHTS[0] : 0) - .01 && t.x + t.l.gr[0] / 2 <= BX + .01 && t.y - t.l.gr[1] / 2 >= -.01 && t.y + t.l.gr[1] / 2 <= BY + .01;
    function malInfo() {
      info.replaceChildren(); if (sicht || !P) return;
      const t = P.wahl, l = t ? [t] : P.teile, luft = l.reduce((a, x) => a + x.l.luft, 0), boden = Math.min(...l.map(x => x.l.boden)), hoch = Math.max(...l.map(x => x.l.gr[2])), zeig = (c, s) => info.append(el('span', c, s));
      if (werkzeug === 'legen') zeig('hin', 'Tippe die Fläche an, die unten liegen soll');
      else {
        if (t) zeig('', t.l.gr.map(v => komma(v)).join(' × ') + ' mm');
        zeig(boden < 60 ? 'warn' : 'ok', boden < 60 ? 'Liegt kaum auf' : 'Liegt gut auf');
        if (luft > 80 && !l.every(x => x.fest)) zeig(P.stuetzen !== 'aus' ? '' : 'warn', komma(luft / 100) + ' cm² in der Luft' + (P.stuetzen !== 'aus' ? ', wird gestützt' : ''));
        if (hoch > (l.some(x => x.duese === 2) ? RHOCH : BZ)) zeig('warn', 'Zu hoch');
      }
      if (P.teile.some(x => !drin(x))) zeig('warn', P.teile.some(x => x.duese === 2 && x.x - x.l.gr[0] / 2 < RECHTS[0] && x.x - x.l.gr[0] / 2 >= 0) ? 'Zu weit links für die rechte Düse' : 'Ragt übers Bett'); else if (P.teile.some(x => x.y - x.l.gr[1] / 2 < VORN - .05)) zeig('warn', 'Vorn läuft die Reinigungslinie');
      if (P.turm && P.teile.some(x => Math.abs(x.x - P.turm.x) < (x.l.gr[0] + TURM) / 2 - 1 && Math.abs(x.y - P.turm.y) < (x.l.gr[1] + TURM) / 2 - 1)) zeig('warn', 'Der Spülturm steht im Weg');
    }
    // one row per setting, its value on the right; a tap opens what belongs to it
    function einst(id, name, wert, bau) {
      const k = el('section', 'sl-e' + (auf === id ? ' auf' : '')), b = el('button', 'sl-ek'), w = el('span', 'sl-ew'); b.type = 'button'; b.setAttribute('aria-expanded', String(auf === id)); w.append(...[wert].flat().filter(Boolean)); b.append(el('span', '', name), w, S.sym('chevron-down')); k.append(b);
      b.onclick = () => { auf = auf === id ? '' : id; malTafel(); if (auf) { const z = tafel.querySelector('.sl-e.auf'); if (z) z.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); } }; if (auf === id) { const l = el('div', 'sl-el'); l.append(...[bau()].flat().filter(Boolean)); k.append(l); } return k;
    }
    const regler = (n, k, a, b, st, e, danach) => { const i = el('input'), o = el('output', '', komma(P[k]) + e); i.type = 'range'; i.min = a; i.max = b; i.step = st; i.value = P[k]; i.setAttribute('aria-label', n); i.oninput = () => { P[k] = +i.value; o.textContent = komma(P[k]) + e; if (danach) danach(); }; i.onchange = () => malTafel(); return zeile(n, i, o); };
    const hin = t => el('small', 'sl-hin', t);
    const seite = (x, n) => { if (n === 2 && nurLinks(x)) { T().toast((spule(x) || { name: matt(x.stoff) }).name + ' geht nur über die linke Düse', 4000); return; } const k = fk1(x); P.teile.flatMap(einz).filter(q => fk1(q) === k).forEach(q => { q.duese = n; }); haupt(); const st = stoffe(P.teile); if (st.every(q => q.duese === n && geht(q, drinMm(n)))) setzMm(P, drinMm(n)); verteile(); malTafel(); blickP(); };
    // side and size in one place, both always in sight (the size had been behind one row, the side six rows further down)
    function duesenwahl(st) {
      const k = el('section', 'sl-e sl-direkt sl-duese'), wahl = x => seg([[1, 'Links'], [2, 'Rechts']], x.duese, n => seite(x, n), 'Düse'), seiten = st.map(x => x.duese), nicht = falsch(mm(P), seiten);
      if (!ZWEI) { /* one nozzle: only its size */ } else if (st.length === 1) k.append(el('span', '', 'Düse'), wahl(st[0])); else { k.append(el('span', 'sl-ganz', 'Düse')); st.forEach(x => { const n = el('span', 'sl-dn'); n.append(punkt(x.farbe), el('span', '', filname(x))); k.append(n, wahl(x)); }); }
      const l = Object.keys(d.duesen || {}).sort(); if (l.length > 1) { const g = seg(l.map(q => [q, komma(+q, 1)]), mm(P), q => { const x = st.find(y => !geht(y, q)); if (x) { T().toast((spule(x) || { name: matt(x.stoff) }).name + ' geht nicht durch ' + komma(+q, 1) + ' mm', 4000); return; } setzMm(P, q); malTafel(); }, 'Düsengröße'); l.forEach((q, i) => { if (st.some(x => !geht(x, q))) g.children[i].classList.add('aus'); }); k.append(el('span', '', ZWEI ? 'Größe' : 'Düse'), g); }
      const da = [1, 2].filter(drinMm).map(n => (ZWEI ? DUESE[n] + ' ' : '') + komma(+drinMm(n), 1)).join(' · '), h = hin([nicht || (da ? 'Im Drucker: ' + da + ' mm.' : ''), nicht && new Set(seiten).size > 1 ? 'Für beide zusammen müssen sie gleich groß sein.' : '', seiten.includes(2) ? 'Rechts druckt von der Rolle, die außen hängt.' : ''].filter(Boolean).join(' ')); if (nicht) h.classList.add('warn'); if (h.textContent) k.append(h); return k;
    }
    function malTafel() {
      const y = tafel.scrollTop; malReiter(); tafel.replaceChildren(); merke(); if (sicht) return malSicht(); if (!P) { tafel.append(el('p', 'sl-warte', 'Nichts zu drucken.')); malInfo(); neu(); return; }
      const t = P.wahl, wk = el('div', 'sl-werk'), w = (i, n, fn, an) => { const b = knopf('', i, n, fn); if (an !== undefined) b.setAttribute('aria-pressed', String(an)); wk.append(b); return b; }, ziel = () => (t ? [t] : P.teile), dreh = m => () => { ziel().forEach(x => drehe(x, mal(m, x.m))); verteile(); malTafel(); blickP(); };
      w('🪄', 'Auto', () => {          // the first tap: every part on its best side; each further one: the next way to lay them out
        const l = platten.filter(p => p.key === P.key).flatMap(p => p.teile), schief = ziel().filter(x => kosten(x.g, x.l) > kosten(x.g, lage(x.g, beste(x))) + .02); if (schief.length) schief.forEach(x => drehe(x, beste(x)));
        l.forEach(x => { x.fest = false; }); const m = moeglich(l); if (!schief.length && m.length > 1) wahlen.set(P.key, ((wahlen.get(P.key) || 0) + 1) % m.length); verteile(); malTafel(); blick([0, 0, BX, BY, 0]); if (m.length > 1) { const i = (wahlen.get(P.key) || 0) % m.length; info.prepend(el('span', 'hin', m[i][0] + ' · ' + (i + 1) + ' von ' + m.length)); }
      }); w('👆', 'Fläche', () => { werkzeug = werkzeug === 'legen' ? '' : 'legen'; malTafel(); }, werkzeug === 'legen');
      w('rotate-3d', 'Kippen', dreh([1, 0, 0, 0, 0, -1, 0, 1, 0])); w('rotate-ccw', 'Rollen', dreh([0, 0, 1, 0, 1, 0, -1, 0, 0])); w('scaling', 'Größe', () => { const l = ziel(); if (!window.VibeGriffe || !l.length) return; const box = i => Math.max(...l.map(x => x.l.gr[i])); VibeGriffe.groesse({ stand: async () => ({ lo: [0, 0, 0], hi: l.length === 1 ? l[0].l.gr.slice() : [box(0), box(1), box(2)] }), tun: s => { const q = s[0], jetzt = l.length === 1 ? l[0].l.gr.slice() : [box(0), box(1), box(2)], f = q.faktor ? [q.faktor, q.faktor, q.faktor] : [q.x / jetzt[0], q.y / jetzt[1], q.z / jetzt[2]]; l.forEach(x => groesser(x, f)); verteile(); malTafel(); blickP(); } }); });
      w('↻', 'Drehen', () => { ziel().forEach(x => drehe(x, mal(drehZ(45), x.m))); if (!t || P.teile.length === 1) verteile(); malTafel(); neu(); });
      if (ziel().some(x => x.entwurf && (x.G ? mal(x.entwurf, x.G) : x.entwurf).some((v, i) => Math.abs(v - x.m[i]) > .001))) w('↩', 'Entwurf', () => { ziel().forEach(x => { if (x.entwurf) drehe(x, x.entwurf, true); }); verteile(); malTafel(); blickP(); });
      tafel.append(wk);
      // the parts: colour = filament of this part, name = pick it, how many
      const teil = el('div', 'sl-teile'), nach = new Map(); P.teile.forEach(x => { const k = x.stamm + fkey(x); if (!nach.has(k)) nach.set(k, []); nach.get(k).push(x); });
      nach.forEach(l => {
        const z = el('div', 'sl-teil' + (l.includes(t) ? ' an' : '')), n = el('button', 'sl-tn'), f = el('button', 'sl-tf'); f.type = n.type = 'button'; f.append(punkt(l[0].farbe)); f.setAttribute('aria-label', 'Filament für ' + l[0].name); f.onclick = () => filament(l); const bunt = l[0].farben ? stoffe([l[0]]).map((q, i) => { const k = el('button', 'sl-tf'); k.type = 'button'; k.append(punkt(q.farbe)); k.setAttribute('aria-label', 'Farbe ' + (i + 1) + ' von ' + l[0].name); k.onclick = () => filament(l.flatMap(x => x.farben.filter(y => fk1(y) === fk1(q))), l[0].name); return k; }) : [f]; n.append(el('b', '', l[0].name), el('small', '', l[0].farben && bunt.length > 1 ? bunt.length + ' Farben' : filname(l[0]) + (l[0].duese === 2 ? ' · rechts' : ''))); n.onclick = () => { P.wahl = l.includes(P.wahl) && !P.stueck ? null : l[0]; P.stueck = null; malTafel(); neu(); };
        const weniger = el('button', 'pm', '−'), mehr = el('button', 'pm', '+'); weniger.type = mehr.type = 'button'; weniger.setAttribute('aria-label', l[0].name + ' eins weniger'); mehr.setAttribute('aria-label', l[0].name + ' eins mehr');
        weniger.onclick = () => { P.teile.splice(P.teile.indexOf(l[l.length - 1]), 1); if (l.includes(P.wahl)) P.wahl = null; verteile(); malTafel(); blickP(); }; mehr.onclick = () => { P.teile.push(Object.assign({}, l[0], { fest: false }, l[0].farben ? { farben: l[0].farben.map(q => ({ ...q })) } : {})); verteile(); malTafel(); blickP(); };
        const punkte = el('div', 'sl-tfs'); punkte.append(...bunt); z.append(l[0].farben ? punkte : f, n, weniger, el('i', '', String(l.length)), mehr); teil.append(z);
        // the pieces of a thing of several colours, each to be picked, coloured or left out
        (l[0].farben || []).forEach((q, i) => {
          const s = el('div', 'sl-stueck' + (P.stueck === q ? ' an' : '') + (q.weg ? ' weg' : '')), c = el('button', 'sl-tf'), a = el('button', 'sl-tn'), o = knopf('sl-auge', q.weg ? 'eye-off' : 'eye', '', () => { const an = !q.weg; if (an && l[0].farben.filter(x => !x.weg).length < 2) { T().toast('Ein Stück muss bleiben', 2500); return; } l.forEach(x => { x.farben[i].weg = an; x.fest = false; }); if (P.stueck === q) P.stueck = null; haupt(); verteile(); malTafel(); neu(); }, q.weg ? 'Mitdrucken' : 'Weglassen');
          c.type = a.type = 'button'; c.append(punkt(q.farbe)); c.setAttribute('aria-label', 'Filament für ' + (q.name || 'Stück')); c.onclick = () => filament(l.map(x => x.farben[i]), q.name); a.append(el('b', '', q.name || 'Stück ' + (i + 1)), el('small', '', [q.wo, q.weg ? 'wird weggelassen' : filname(q)].filter(Boolean).join(' · '))); a.setAttribute('aria-pressed', String(P.stueck === q));
          a.onclick = () => { P.stueck = P.stueck === q ? null : q; P.wahl = l[0]; if (P.stueck && q.wo === 'unten') M.k.nick = -.75; else if (M.k.nick < 0) M.k.nick = .62; malTafel(); neu(); }; s.append(c, a, o); teil.append(s);
        });
      });
      tafel.append(teil);
      const st = stoffe(P.teile), fam = new Set(platten.flatMap(p => p.teile).filter(x => familie(x.stoff) !== 'TPU').map(x => familie(x.stoff))), verb = el('div', 'sl-verb');
      if (st.length > 1) { verb.append(el('span', '', st.length + ' Filamente, ein Bett'), P.teile.some(x => x.farben) ? '' : knopf('sl-klein', '', 'Trennen', () => { misch = false; verteile(); malTafel(); blickP(); }, 'Je Filament ein Bett')); if (st.every(x => x.duese === 1) && drinMm(1) === drinMm(2) && !st.some(x => fk1(x) !== fk1(einz(P.teile[0])[0]) && nurLinks(x))) { const z = st.find(x => fk1(x) !== fk1(einz(P.teile[0])[0])); verb.append(knopf('sl-klein', '', filname(z) + ' rechts', () => { P.teile.flatMap(einz).filter(x => fk1(x) === fk1(z)).forEach(x => { x.duese = 2; }); haupt(); verteile(); malTafel(); blickP(); }, 'Über die rechte Düse: etwa halbe Zeit'), hin('Über zwei Düsen geht es etwa doppelt so schnell.')); } }
      else if (!misch && [...fam].some(f => new Set(platten.filter(p => familie(p.teile[0].stoff) === f).map(p => p.key)).size > 1)) verb.append(el('span', '', platten.length + ' Betten'), knopf('sl-klein', '', 'Auf ein Bett', () => { misch = true; verteile(); malTafel(); blickP(); }));
      if (verb.firstChild) tafel.append(verb);
      const mu = d.muster.find(m => m[0] === P.muster) || d.muster[0], e = el('div', 'sl-es'); tafel.append(e);
      e.append(
        einst('platte', 'Platte', [punkt(platteWahl.farbe), platteWahl.name], () => { const g = el('div', 'sl-wahl'); (d.platten.some(p => p.name === platteWahl.name) ? d.platten : [platteWahl, ...d.platten]).forEach(p => {          // (only the ones the user has; without any in the stock the one in use)
           const b = el('button'); b.type = 'button'; b.append(punkt(p.farbe), el('span', '', p.name)); b.setAttribute('aria-pressed', String(p.name === platteWahl.name)); b.onclick = () => { platteWahl = p; try { localStorage.vibePlatte = JSON.stringify(p); } catch { /* for this time */ } malTafel(); neu(); }; g.append(b); }); return [g, knopf('sl-neben', 'plus', 'Platte eintragen', () => { location.href = '/werkstatt#bestand=druck3d'; })]; }),
        duesenwahl(st),
        einst('lage', 'Schichthöhe', komma(+P.lage, 2) + ' mm', () => [seg(((d.duesen || {})[P.mm || '0.4'] || d.lagen).map(l => [l, komma(+l, 2)]), P.lage, k => { P.lage = k; malTafel(); }, 'Schichthöhe'), hin('Klein ist fein und langsam, groß ist schnell.')]),
        einst('fuell', 'Füllung', mu[1] + ' · ' + P.fuellung + ' %', () => { const g = el('div', 'sl-mwahl'); d.muster.forEach(m => { const b = el('button'); b.type = 'button'; b.append(muster(m[0]), el('span', '', m[1])); b.setAttribute('aria-pressed', String(m[0] === P.muster)); b.onclick = () => { P.muster = m[0]; const x = g.scrollLeft; malTafel(); const n = tafel.querySelector('.sl-mwahl'); if (n) n.scrollLeft = x; }; g.append(b); }); return [seg(Object.entries(KRAFT).map(([k, v]) => [k, v[0]]), P.kraft, k => { P.kraft = k; P.fuellung = KRAFT[k][1]; P.waende = KRAFT[k][2]; malTafel(); }, 'Festigkeit'), g, hin(mu[1] + ': ' + mu[2]), regler('Dichte', 'fuellung', 0, 100, 5, ' %', () => { P.kraft = ''; }), regler('Wände', 'waende', 1, 10, 1, '', () => { P.kraft = ''; })]; }),
        einst('stuetz', 'Stützen', { aus: 'Keine', baum: 'Baum', gitter: 'Gitter' }[P.stuetzen], () => [seg([['aus', 'Keine'], ['baum', 'Baum'], ['gitter', 'Gitter']], P.stuetzen, k => { P.stuetzen = k; P.selbst = true; malTafel(); neu(); }, 'Stützen'), ...(P.stuetzen === 'aus' ? [] : [hin(P.stuetzen === 'baum' ? 'Baum: wenig Material, geht leicht ab.' : 'Gitter: trägt große flache Stellen besser.'), schalt('Nur vom Bett aus', 'nurbett'), regler('Ab Winkel', 'winkel', 10, 60, 5, '°')])]),
        einst('rand', 'Rand', P.rand === 'aussen' ? komma(P.randbreite) + ' mm' : { aus: 'Keiner', auto: 'Automatisch' }[P.rand], () => [seg([['aus', 'Keiner'], ['auto', 'Automatisch'], ['aussen', 'Eigener']], P.rand, k => { P.rand = k; P.selbst = true; malTafel(); }, 'Rand'), P.rand === 'aussen' ? regler('Breite', 'randbreite', 1, 20, 1, ' mm') : null, hin('Der Rand hält schmale und hohe Teile auf dem Bett fest.')]),
        einst('pause', 'Pausen', (P.pausen || []).length ? P.pausen.map(z => komma(z, 2) + ' mm').join(', ') : 'Keine', () => [pausenliste(() => malTafel()), hin((P.pausen || []).length ? 'Der Drucker wartet dort, bis Du am Display weitermachst.' : 'Zum Einlegen von Kugellager, Mutter oder Magnet: erst slicen, dann beim Schichtregler „Hier Pause“ tippen.')]));
      if (window.VibeSagen) { const sag = VibeSagen({ platz: P.teile.some(x => x.farben) ? 'z. B. Schrift weiß, 10 % größer' : 'z. B. stabiler, 10 % größer', bilder: false, zeilen: 1, diktat: S.archiv ? '/projects/diktat' : '/p/' + pid + '/vibe/diktat', senden: async ({ text }) => { const a = await T().call('slicer/sagen', { text, jetzt: { ...Object.fromEntries(EINST.map(k => [k, P[k]])), mm: mm(P), seite: new Set(stoffe(P.teile).map(x => x.duese)).size === 1 ? DUESE[stoffe(P.teile)[0].duese] : '' }, teile: P.teile.map((x, nr) => ({ nr, name: x.name, gr: x.l.gr.map(v => Math.round(v * 10) / 10), spule: x.spule || '', filament: filname(x), gewaehlt: x === P.wahl, stuecke: (x.farben || []).map((q, i) => ({ stueck: i, name: q.name || '', wo: q.wo || '', filament: filname(q), weg: !!q.weg, gewaehlt: q === P.stueck })) })) }); teileTun(a.teile || []); if (a.seite) { P.teile.flatMap(einz).forEach(x => { x.duese = a.seite === 'rechts' && !nurLinks(x) ? 2 : 1; }); haupt(); verteile(); blickP(); } if (a.mm && stoffe(P.teile).every(x => geht(x, a.mm))) P.mm = a.mm; Object.assign(P, { ...(((d.duesen || {})[P.mm || '0.4'] || d.lagen).includes(a.lage) ? { lage: a.lage } : {}), muster: a.muster, fuellung: a.fuellung, waende: a.waende, stuetzen: a.stuetzen, nurbett: a.nurbett, winkel: a.winkel, rand: a.rand, randbreite: a.randbreite, kraft: '', selbst: true }); T().toast(a.satz, 6000); setTimeout(malTafel, 0); } }); tafel.append(sag.el); }
      const fuss = el('div', 'sl-fuss'); fuss.append(knopf('sl-los', '', 'Slicen', () => schneiden())); tafel.append(fuss); malInfo(); neu(); tafel.scrollTop = y;
    }
    // where the printer waits: heights in millimetres, so they stay right when the layer height changes
    // what the user has said about the things on the bed themselves: another colour, another size, how many, one piece left out
    function teileTun(l) {
      const alt = P.teile.slice(); l.forEach(a => {
        const t = alt[a.nr]; if (!t) return; const s = a.spule && d.spulen.find(q => q.id === a.spule), q = t.farben && t.farben[a.stueck];
        if (q) { if (s) Object.assign(q, ausSpule(s)); if (a.weg === 'ja' && t.farben.filter(x => !x.weg).length > 1) q.weg = true; if (a.weg === 'nein') q.weg = false; if (s || a.weg) t.fest = false; return; }
        if (s) { (t.farben || [t]).forEach(x => Object.assign(x, ausSpule(s))); t.fest = false; } if (a.faktor > 0 && a.faktor !== 1) groesser(t, [a.faktor, a.faktor, a.faktor]); if (a.grad) drehe(t, mal(drehZ(a.grad), t.m));
        if (a.weg === 'ja' && P.teile.length > 1) P.teile.splice(P.teile.indexOf(t), 1); for (let i = 1; i < Math.min(40, a.anzahl || 0); i++) P.teile.push(Object.assign({}, t, { fest: false }, t.farben ? { farben: t.farben.map(x => ({ ...x })) } : {}));
      }); if (!l.length) return; if (!P.teile.includes(P.wahl)) P.wahl = null; P.stueck = null; if (stoffe(P.teile).length > 1 && P.teile.every(x => familie(x.stoff) === familie(P.teile[0].stoff))) misch = true; haupt(); verteile(); blickP();
    }
    function pausenliste(danach) { const g = el('div', 'sl-wahl'); (P.pausen || []).forEach(z => { const b = el('button'); b.type = 'button'; b.append(S.sym('pause'), el('span', '', komma(z, 2) + ' mm'), S.sym('zu')); b.setAttribute('aria-label', 'Pause bei ' + komma(z, 2) + ' mm wegnehmen'); b.onclick = () => { P.pausen = P.pausen.filter(q => q !== z); danach(); }; g.append(b); }); return g.firstChild ? g : null; }
    const schalt = (n, k) => { const b = el('button', 'sl-schalt', n); b.type = 'button'; b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(!!P[k])); b.onclick = () => { P[k] = !P[k]; P.selbst = true; malTafel(); neu(); }; return b; };
    // which filament a part gets, by kind as in the user's stock. Nothing else can be picked
    const haupt = () => P.teile.forEach(x => { if (x.farben) { const { stoff, farbe, duese, spule } = x.farben[0]; Object.assign(x, { stoff, farbe, duese, spule }); } });
    function filament(l, wer) {
      const b = S.blatt(wer || l[0].name), nimm = f => { const vor = stoffe(P.teile).length; l.forEach(x => { const r = x.duese === 2; Object.assign(x, f); if (r && !nurLinks(x)) x.duese = 2; }); haupt(); if (!l.every(x => geht(x, mm(P)))) { T().toast((spule(l[0]) || { name: matt(l[0].stoff) }).name + ' geht nicht durch ' + komma(+mm(P), 1) + ' mm', 4000); setzMm(P, '0.4'); } if (P.teile.length > l.length && !l.every(x => familie(x.stoff) === 'TPU') && P.teile.every(x => familie(x.stoff) === familie(l[0].stoff))) misch = true; b.zu(); verteile(); malTafel(); blickP(); if (P.teile.length && vor === 1 && platten.length > 1 && !misch) T().toast(matt(l[0].stoff) + ' braucht ein eigenes Bett', 4000); };
      const block = (titel, liste) => { if (!liste.length) return; const g = el('div', 'sl-fil'); b.leib.append(el('h3', 'sl-fh', titel), g); liste.forEach(s => { const z = el('button'), t = el('span'); z.type = 'button'; t.append(el('b', '', s.name), el('small', '', [matt(s.stoff), s.rest != null ? Math.round(s.rest) + ' g' : ''].filter(Boolean).join(' · '))); z.append(punkt(s.farbe), t); z.setAttribute('aria-pressed', String(s.id === l[0].spule)); z.onclick = () => nimm(ausSpule(s)); g.append(z); }); };
      const sorte = s => (String(s.stoff).toUpperCase().match(/^(PETG|PLA|TPU)(?!.*[CG]F)/) || [])[1] || 'Weitere'; ['PETG', 'PLA', 'TPU', 'Weitere'].forEach(n => block(n, d.spulen.filter(s => sorte(s) === n))); if (!d.spulen.length) b.leib.append(el('p', 'vs-stand', 'Noch keine Spule da.'));
      b.leib.append(knopf('sl-neben', 'plus', 'Spule eintragen', () => { location.href = '/werkstatt#bestand=filament'; }));
    }
    async function schneiden() {
      const p = P, los = tafel.querySelector('.sl-los'), st = stoffe(p.teile); los.disabled = true; los.textContent = 'Startet …';
      try { await T().call('slicer/schneiden', { teile: p.teile.map(t => ({ id: t.id, f: st.findIndex(x => fk1(x) === fk1(einz(t)[0])), ...(t.farben ? { stuecke: t.farben.map(q => (q.weg ? -1 : st.findIndex(x => fk1(x) === fk1(q)))) } : {}), m: t.m.map(v => +v.toFixed(7)), x: +t.x.toFixed(3), y: +t.y.toFixed(3) })), filamente: st.map(x => ({ stoff: x.stoff, farbe: x.farbe, duese: x.duese, spule: x.spule })), duese: p.mm || '0.4', lage: p.lage, muster: p.muster, fuellung: p.fuellung, waende: p.waende, stuetzen: p.stuetzen, nurbett: p.nurbett, winkel: p.winkel, rand: p.rand, randbreite: p.randbreite, platte: platteWahl.platte, turm: p.turm ? { x: +p.turm.x.toFixed(2), y: +p.turm.y.toFixed(2) } : null, pausen: p.pausen || [] }); warte(); } catch (e) { T().toast('⚠️ ' + e.message, 6000); malTafel(); }
    }
    async function warte() {
      clearTimeout(uhr); if (tot) return; let j; try { j = await T().call('slicer/job'); } catch (e) { uhr = setTimeout(warte, 3000); return; }
      if (tot || !j.zustand) return;
      if (j.zustand === 'laeuft') {
        if (!sicht) { let w = tafel.querySelector('.sl-lauf'); if (!w) { tafel.replaceChildren(w = el('div', 'sl-lauf')); w.append(el('span', 'sl-dreh'), el('b', '', ''), el('small', '', 'Bambu Studio rechnet auf dem Server')); } w.querySelector('b').textContent = (j.schritt || 'Wird geslict') + ' … ' + Math.floor(j.seit / 60) + ':' + String(j.seit % 60).padStart(2, '0'); }
        uhr = setTimeout(warte, 1500); return;
      }
      if (j.zustand === 'fehler') { T().toast('⚠️ ' + j.fehler, 8000); gesehen(j); malTafel(); return; }
      d = await T().call('slicer'); zeigDatei(j.ergebnis.datei, j.ergebnis);
    }
    // it is cut on the server whether the user watches or not: what became ready meanwhile is shown on return
    const gesehen = j => { if (j && !j.gesehen) { j.gesehen = true; T().call('slicer/gesehen', { id: j.id }).catch(() => { j.gesehen = false; }); } }, menge = l => (l || []).slice().sort().join();
    async function weiter(j) {
      if (!j || !j.zustand || (j.gesehen && j.zustand !== 'laeuft')) return; if (j.zustand === 'laeuft') { warte(); return; }
      if (j.zustand === 'fehler') { T().toast('⚠️ Slicen ging nicht. ' + j.fehler, 8000); gesehen(j); return; }
      const p = platten.find(q => menge(q.teile.map(t => t.id)) === menge(j.teile)); if (!p) { T().toast('Fertig geslict: ' + j.ergebnis.datei.replace('.gcode.3mf', ''), 5000); return; }
      P = p; await zeigDatei(j.ergebnis.datei, j.ergebnis);
    }

    // ---- the panel with the layers
    async function zeigDatei(datei, e) {
      tafel.replaceChildren(el('p', 'sl-warte', 'Schichten laden …'));
      let b; try { b = await bahnen(datei); } catch (err) { T().toast('⚠️ ' + err.message, 6000); sicht = null; malTafel(); return; }
      if (tot) return; const x = (d.dateien || []).find(f => f.datei === datei) || {};
      M.band(b.daten); b.daten = null; sicht = { b, bis: b.z.length - 1, an: new Float32Array(16).fill(1), nachStoff: false, datei, e: Object.assign({ minuten: x.minuten, gramm: x.gramm, filamente: x.filamente, wechsel: x.wechsel, pausen: x.pausen || [], duese: x.duese, stoff: (x.filament || '').split('@')[0].trim() }, e || {}) };
      const pl = (e && e.platte) || x.platte; if (pl && pl !== platteWahl.platte && d.plattenarten[pl]) platteWahl = d.platten.find(p => p.platte === pl) || { platte: pl, name: d.plattenarten[pl][0], farbe: d.plattenarten[pl][1] };
      blick([...b.box, b.z[b.z.length - 1]]); malTafel(); if (d.job && d.job.ergebnis && d.job.ergebnis.datei === datei) gesehen(d.job);
    }
    function malSicht() {
      const n = sicht.b.z.length, kopfz = el('div', 'sl-erg'), fl = sicht.e.filamente || [];
      if ((sicht.e.duese || '0.4') !== '0.4') kopfz.append(el('b', '', 'Düse ' + komma(+sicht.e.duese, 1)));
      if (sicht.e.minuten) kopfz.append(el('b', '', dauer(sicht.e.minuten))); if (sicht.e.gramm) kopfz.append(el('b', '', komma(sicht.e.gramm) + ' g')); if (fl.length) fl.forEach(x => { const b = el('b', 'sl-ff'); b.append(punkt(x.farbe), el('span', '', matt(x.stoff) + (fl.length > 1 && x.gramm ? ' ' + komma(x.gramm) + ' g' : '') + (x.duese === 2 ? ' · rechts' : ''))); kopfz.append(b); }); else if (sicht.e.stoff) kopfz.append(el('b', '', sicht.e.stoff)); if (sicht.e.wechsel) kopfz.append(el('b', '', sicht.e.wechsel + ' Wechsel')); (sicht.e.pausen || []).forEach(z => kopfz.append(el('b', '', 'Pause ' + komma(z, 2) + ' mm')));
      const i = el('input', 'sl-lagen'), o = el('output'); i.type = 'range'; i.min = 0; i.max = n - 1; i.value = sicht.bis; i.setAttribute('aria-label', 'Schicht'); let steht = false; const sag = () => { o.textContent = 'Schicht ' + (sicht.bis + 1) + ' / ' + n + ' · ' + komma(sicht.b.z[sicht.bis], 2) + ' mm'; if (steht && pk) pk.mal(); };
      // what is shown is what lies there while the printer waits: the pause comes before the next layer
      const pk = platten.length && P ? el('div', 'sl-pause') : null, bald = () => sicht.b.z[sicht.bis + 1], gleich = z => (P.pausen || []).some(q => Math.abs(q - z) < .011);
      if (pk) pk.mal = () => { const z = bald(), da = z != null && gleich(z), anders = JSON.stringify(P.pausen || []) !== JSON.stringify(sicht.e.pausen || []); pk.replaceChildren(); const b = knopf('sl-neben' + (da ? ' an' : ''), 'pause', da ? 'Pause wegnehmen' : 'Hier Pause', () => { P.pausen = da ? P.pausen.filter(q => Math.abs(q - z) >= .011) : [...(P.pausen || []), +z.toFixed(3)].sort((a, c) => a - c); pk.mal(); }); b.disabled = z == null; pk.append(b); if (anders) pk.append(knopf('sl-neben haupt', '', 'Neu slicen', () => { sicht = null; M.band(null); malTafel(); schneiden(); })); const l = pausenliste(() => pk.mal()); if (l) pk.append(l); marken(); };
      const marken = () => { lz.querySelectorAll('.sl-marke').forEach(q => q.remove()); (P ? P.pausen || [] : sicht.e.pausen || []).forEach(z => { const k = sicht.b.z.findIndex(q => q >= z - .011); if (k < 1) return; const q = el('i', 'sl-marke'); q.style.left = 'calc(52px + (100% - 104px) * ' + ((k - 1) / (n - 1)).toFixed(4) + ')'; lz.append(q); }); };
      i.oninput = () => { sicht.bis = +i.value; sag(); neu(); }; sag();
      const schritt = (t, k, nm) => { const b = el('button', 'pm', t); b.type = 'button'; b.setAttribute('aria-label', nm); b.onclick = () => { sicht.bis = Math.max(0, Math.min(n - 1, sicht.bis + k)); i.value = sicht.bis; sag(); neu(); }; return b; };
      const lz = el('div', 'sl-lz'); lz.append(schritt('−', -1, 'Eine Schicht tiefer'), i, schritt('+', 1, 'Eine Schicht höher'));
      // what the colours mean, folded away: a tap on one hides it in the picture, to look behind it. Nothing of it changes the print
      const fleck = t => { const p = el('i', 'sl-fleck'); p.style.background = (ART[sicht.b.typen[t]] || ART.Other)[0]; return p; }, leg = einst('farben', 'Farben im Bild', sicht.b.benutzt.slice(0, 7).map(fleck), () => sicht.b.benutzt.map(t => {
        const [, nm, was] = ART[sicht.b.typen[t]] || ART.Other, b = el('button', 'sl-far'), x = el('span'), mal = () => { b.setAttribute('aria-pressed', String(!!sicht.an[t])); if (b.lastChild !== x) b.lastChild.remove(); b.append(window.VibeIcons.bild(sicht.an[t] ? 'eye' : 'eye-off')); };
        b.type = 'button'; x.append(el('b', '', nm), el('small', '', was)); b.append(fleck(t), x); mal(); b.onclick = () => { sicht.an[t] = sicht.an[t] ? 0 : 1; mal(); neu(); }; return b;
      }));
      const rein = falsch(sicht.e.duese || '0.4', fl.map(x => x.duese || 1)), wo = el('p', 'sl-wo'); wo.append(el('b', '', sicht.datei.replace('.gcode.3mf', '')), el('small', '', 'liegt auf dem NAS in „' + (d.wo || 'druck') + '“'));
      const kn = el('div', 'sl-kn'), a = el('a', 'sl-neben', '⬇ Datei'); a.href = basis() + 'slicer/datei?datei=' + encodeURIComponent(sicht.datei); a.download = sicht.datei;
      const x = (d.dateien || []).find(f => f.datei === sicht.datei) || {}, da = (x.teile || []).filter(i => d.teile.some(t => t.id === i));          // (a file of an earlier day: the same parts on the bed again, with its settings)
      if (platten.length || da.length) kn.append(knopf('sl-neben haupt', 'sliders-horizontal', 'Ändern', () => { sicht = null; M.band(null); if (platten.length) { malTafel(); blickP(); } else bett(da, x); })); kn.append(a);
      tafel.append(kopfz); if (fl.length > 1) tafel.append(seg([[false, 'Nach Linie'], [true, 'Nach Filament']], sicht.nachStoff, v => { sicht.nachStoff = v; malTafel(); }, 'Farben')); tafel.append(o, lz); steht = true; if (pk) { tafel.append(pk); pk.mal(); } else marken(); if (!sicht.nachStoff) tafel.append(leg); tafel.append(wo); if (rein) tafel.append(el('p', 'sl-hin warn', rein + ' Dieser Druck braucht ' + komma(+(sicht.e.duese || '0.4'), 1) + ' mm.')); if (window.VibeLaden) tafel.append(window.VibeLaden.knopf(sicht.datei, { laden: () => T().call('slicer/laden', { datei: sicht.datei }) })); tafel.append(kn); malInfo(); neu();
    }
    function akten() {
      const b = S.blatt('Druckdateien'); if (!d || !d.dateien.length) { b.leib.append(el('p', 'vs-stand', 'Noch keine.')); return; }
      d.dateien.forEach(f => { const z = el('button', 'sl-datei'); z.type = 'button'; z.append(el('b', '', f.datei.replace('.gcode.3mf', '')), el('small', '', [f.minuten ? dauer(f.minuten) : '', f.gramm ? komma(f.gramm) + ' g' : '', (f.filament || '').split('@')[0].trim()].filter(Boolean).join(' · '))); z.onclick = () => { b.zu(); zeigDatei(f.datei); }; b.leib.append(z); });
    }

    // ---- fingers and mouse: turn, pinch and shift the view; tap a part, drag the picked one over the bed
    const zeiger = new Map(); let zug = null, weit = 0, still = true;
    function trifft(px, py) {
      if (sicht || !P) return null; const s = M.strahl(px, py); let best = null;
      for (const t of P.teile) {
        const T0 = [t.x - (t.l.lo[0] + t.l.hi[0]) / 2, t.y - (t.l.lo[1] + t.l.hi[1]) / 2, -t.l.lo[2]], a = [0, 1, 2].map(i => s.a[i] - T0[i]), m = t.m, tr = inv3(m), o = auf2(tr, ...a), r = auf2(tr, ...s.d), p = t.g.pos;
        const raus = []; if (t.farben) { let ab = 0; t.farben.forEach(q => { if (q.weg) raus.push([ab, ab + q.n]); ab += q.n; }); }
        for (let i = 0; i < t.g.n; i++) {
          if (raus.length && raus.some(r => i >= r[0] && i < r[1])) continue; const nx = t.g.nrm[i * 3], ny = t.g.nrm[i * 3 + 1], nz = t.g.nrm[i * 3 + 2], de = nx * r[0] + ny * r[1] + nz * r[2]; if (de > -1e-9) continue; const k = i * 9, q = (nx * (p[k] - o[0]) + ny * (p[k + 1] - o[1]) + nz * (p[k + 2] - o[2])) / de; if (q <= 0 || (best && q >= best.q)) continue;
          const x = o[0] + r[0] * q, y = o[1] + r[1] * q, z = o[2] + r[2] * q; let drin2 = true;
          for (let e = 0; e < 3 && drin2; e++) { const A = k + e * 3, B = k + (e + 1) % 3 * 3, ex = p[B] - p[A], ey = p[B + 1] - p[A + 1], ez = p[B + 2] - p[A + 2], fx = x - p[A], fy = y - p[A + 1], fz = z - p[A + 2]; if ((ey * fz - ez * fy) * nx + (ez * fx - ex * fz) * ny + (ex * fy - ey * fx) * nz < -1e-6) drin2 = false; }
          if (drin2) best = { q, t, i, n: auf2(m, nx, ny, nz) };
        }
      }
      return best;
    }
    const auf2 = (m, x, y, z) => [m[0] * x + m[1] * y + m[2] * z, m[3] * x + m[4] * y + m[5] * z, m[6] * x + m[7] * y + m[8] * z];
    const aufBett = (px, py) => { const s = M.strahl(px, py), q = -s.a[2] / s.d[2]; return q > 0 ? [s.a[0] + s.d[0] * q, s.a[1] + s.d[1] * q] : null; };
    cv.addEventListener('pointerdown', e => {
      cv.setPointerCapture(e.pointerId); zeiger.set(e.pointerId, [e.clientX, e.clientY]); still = zeiger.size === 1; weit = 0; zug = null;
      if (zeiger.size === 1 && P && !sicht && werkzeug !== 'legen' && e.button === 0) { const h = trifft(e.clientX, e.clientY), b = aufBett(e.clientX, e.clientY), tu = P.turm; if (h && h.t === P.wahl && b) zug = { t: h.t, dx: h.t.x - b[0], dy: h.t.y - b[1] }; else if (!h && tu && b && Math.abs(b[0] - tu.x) < TURM / 2 && Math.abs(b[1] - tu.y) < TURM / 2) zug = { t: tu, dx: tu.x - b[0], dy: tu.y - b[1] }; }
    });
    cv.addEventListener('pointermove', e => {
      const v = zeiger.get(e.pointerId); if (!v) return; const dx = e.clientX - v[0], dy = e.clientY - v[1]; weit += Math.hypot(dx, dy); if (weit > 7) still = false; if (still) return;
      const schieb = (x, y) => { const { r, o } = M.achsen(), f = M.k.weit / (Math.min(cv.clientWidth, cv.clientHeight) / 2) * Math.tan(.32); for (let i = 0; i < 3; i++) M.k.ziel[i] += (-r[i] * x + o[i] * y) * f; };
      if (zeiger.size === 1) {
        if (zug) { const b = aufBett(e.clientX, e.clientY); if (b) { zug.t.x = b[0] + zug.dx; zug.t.y = b[1] + zug.dy; malInfo(); } }
        else if (e.buttons === 2 || e.buttons === 4 || e.shiftKey) schieb(dx, dy);
        else { M.k.gier -= dx * .008; M.k.nick = Math.max(-1.56, Math.min(1.56, M.k.nick + dy * .008)); }
      } else if (zeiger.size === 2) {
        const o = [...zeiger.entries()].find(([k]) => k !== e.pointerId)[1], a = Math.hypot(v[0] - o[0], v[1] - o[1]), b = Math.hypot(e.clientX - o[0], e.clientY - o[1]); if (a > 5 && b > 5) M.k.weit = Math.max(20, Math.min(1500, M.k.weit * a / b)); schieb(dx / 2, dy / 2);
      }
      zeiger.set(e.pointerId, [e.clientX, e.clientY]); neu();
    });
    const los = e => {
      if (!zeiger.delete(e.pointerId)) return;
      if (e.type === 'pointerup' && still && !sicht && P && e.button === 0) {
        const h = trifft(e.clientX, e.clientY);
        if (werkzeug === 'legen' && h) { drehe(h.t, mal(nachUnten(h.n), h.t.m)); P.wahl = h.t; werkzeug = ''; verteile(); malTafel(); blickP(); }
        else {          // (a thing of several colours: the first tap takes all of it, the next one the piece under the finger)
          const st = h && h.t === P.wahl && h.t.farben ? (() => { let ab = 0; for (const q of h.t.farben) { if (h.i < (ab += q.n)) return q; } return null; })() : null;
          if (st) P.stueck = P.stueck === st ? null : st; else { P.wahl = h ? (h.t === P.wahl ? null : h.t) : null; P.stueck = null; } malTafel(); }
      }
      zug = null; neu(); merke();
    };
    cv.addEventListener('pointerup', los); cv.addEventListener('pointercancel', los); cv.addEventListener('contextmenu', e => e.preventDefault());
    cv.addEventListener('wheel', e => { e.preventDefault(); M.k.weit = Math.max(20, Math.min(1500, M.k.weit * Math.exp(e.deltaY * .001))); neu(); }, { passive: false });

    // ---- the parts on the bed, with the usual settings or those of an earlier file
    async function bett(ids, x) {
      tafel.replaceChildren(el('p', 'sl-warte', 'Lädt …')); const l = [], e = (x && x.einst) || {}, w = {}; let i = 0;
      for (const id of ids) { l.push(await stueck(id)); if (tot) return; tafel.firstChild.textContent = 'Lädt … ' + (++i) + ' / ' + ids.length; }
      ['muster', 'fuellung', 'waende', 'stuetzen', 'nurbett', 'winkel', 'rand', 'randbreite'].forEach(k => { if (e[k] != null) w[k] = e[k]; }); if (x && ((d.duesen || {})[x.duese || '0.4'] || d.lagen).includes(x.lage)) Object.assign(w, { lage: x.lage, mm: x.duese || '0.4' });
      platten.push(Object.assign({ key: '', nr: -1, teile: l, wahl: null, lage: '0.20', muster: 'grid', fuellung: 15, waende: 3, kraft: 'normal', stuetzen: 'aus', nurbett: false, winkel: 30, rand: 'aus', randbreite: 5 }, w, x ? { kraft: '', selbst: true } : {})); P = platten[0]; if (!(x && x.datei && ausDatei(l, x))) verteile(); if (l.length === 1 && P) P.wahl = P.teile[0]; if (x && x.datei && platten.length === 1 && (x.pausen || []).length) P.pausen = x.pausen.filter(z => z < Math.max(...P.teile.map(t => t.l.gr[2])));
      ids0 = x ? '' : ids.slice().sort().join(); if (!x) holeEntwurf(l); zuletzt = stand0(); malTafel(); blickP();
    }
    // a finished file opens as it was sliced: its filaments, every part's way and place, the wipe block, the pauses (white and cyan once came back as black). What sits elsewhere in the
    // printer today is found again by kind and colour. An older file knows its filaments but not whose they are: then the biggest part had the most of it
    const wiederda = f => { const s = d.spulen.filter(q => q.stoff === f.stoff && fern(q.farbe, f.farbe) < 60).sort((a, b) => (b.id === f.spule) - (a.id === f.spule) || fern(a.farbe, f.farbe) - fern(b.farbe, f.farbe))[0]; const r = f.duese === 2 ? 2 : 1; return s ? { ...ausSpule(s), duese: s.links ? 1 : r } : { stoff: f.stoff, farbe: f.farbe, duese: r, spule: '' }; };
    function ausDatei(l, x) {          // -> true when it lies there as it did then
      const plan = x.plan || {}, alt = (plan.filamente || x.filamente || []).filter(f => f && f.stoff), fil = alt.map(wiederda); if (!fil.length) return false;
      const liegt = [...(plan.teile || [])], raum = t => t.l.gr[0] * t.l.gr[1] * t.l.gr[2], nach = (a, w) => a.map((q, i) => [w(q), i]).sort((p, q) => q[0] - p[0]).map(q => q[1]); let gleich = liegt.length === l.length;
      misch = alt.length > 1;          // (they lay in one file: they stay on one bed)
      if (!liegt.length) {          // (as many parts as filaments: the file names both in the same order. Else the biggest part had the most of it)
        if (alt.length === l.length) (x.teile || []).forEach((id, n) => { const t = l.find(q => q.id === id); if (t) Object.assign(t, fil[n]); }); else { const r = nach(alt, f => f.gramm || 0); nach(l, raum).forEach((i, n) => Object.assign(l[i], fil[r[Math.min(n, r.length - 1)]])); } return false;
      }
      l.forEach(t => {
        const i = liegt.findIndex(q => q.id === t.id), q = i < 0 ? null : liegt.splice(i, 1)[0]; Object.assign(t, fil[q ? q.f || 0 : 0] || fil[0]); if (!q) { gleich = false; return; }
        drehe(t, q.m); t.x = q.x; t.y = q.y; const gr = (plan.gr || {})[t.id]; if (!gr || gr.some((v, k) => Math.abs(v - t.l.gr[k]) > .3) || !drin(t)) gleich = false;
      });
      misch = stoffe(l).length > 1; if (!gleich) return false; const p = platten[0], turm = misch && plan.turm; if (misch && !turm) return false;
      Object.assign(p, { key: misch ? familie(l[0].stoff) : fkey(l[0]), nr: 0, turm: turm ? { x: turm.x, y: turm.y } : null }); l.forEach(t => { t.fest = true; }); return true;
    }
    function holeEntwurf(l) {
      const e = (d.entwuerfe || {})[ids0], alle = e ? e.platten.flatMap(p => p.teile) : [], gibt = new Set(d.spulen.map(s => s.id)); if (!e) return;
      if (alle.length !== l.length || !l.every(t => alle.some(q => q.id === t.id && q.form === t.form))) { if (P && e.platten[0]) { EINST.forEach(k => { platten.forEach(p => { if (e.platten[0][k] !== undefined) p[k] = e.platten[0][k]; }); }); } return; }          // (the design has changed since: the settings stay, the places are worked out anew)
      misch = !!e.misch; platten.length = 0; e.platten.forEach(p => platten.push(Object.assign(Object.fromEntries(EINST.map(k => [k, p[k]])), { key: p.key, nr: p.nr, pausen: p.pausen || [], turm: p.turm, wahl: null, teile: p.teile.map(q => { const t = l.find(v => v.id === q.id); return Object.assign(t, { stoff: q.stoff, farbe: q.farbe, duese: q.duese, spule: gibt.has(q.spule) ? q.spule : '', m: q.m, l: lage(t.g, q.m), x: q.x, y: q.y, fest: q.fest }); }) })));
      P = platten[0]; if (l.length === 1) P.wahl = P.teile[0];
    }

    // ---- go
    try {
      d = await T().call('slicer'); if (tot) return; masse(d.drucker); M.bett(); let gemerkt = null; try { gemerkt = JSON.parse(localStorage.vibePlatte || 'null'); } catch { /* none kept */ }
      platteWahl = (gemerkt && (d.platten.find(p => p.id && p.id === gemerkt.id) || (d.plattenarten[gemerkt.platte] && !gemerkt.id ? gemerkt : null))) || d.platten[0] || { id: '', platte: 'textur', name: d.plattenarten.textur[0], farbe: d.plattenarten.textur[1] };
      const x = datei && (d.dateien || []).find(f => f.datei === datei), da = ids => (ids || []).filter(i => d.teile.some(t => t.id === i));
      if (datei && !(aendern && da(x && x.teile).length)) { await zeigDatei(datei); return; }
      await bett(da(datei ? x.teile : teile || d.teile.map(t => t.id)), x || d.start); if (d.hinweise && d.hinweise.length) T().toast(d.hinweise.join(' '), 8000); await weiter(d.job);
    } catch (e) { tafel.replaceChildren(el('p', 'sl-warte', '⚠️ ' + e.message)); console.error(e); }
    if (!tot) box._pruef = { platten, M: () => M, P: () => P, sicht: () => sicht, misch: v => { misch = v; verteile(); malTafel(); blickP(); }, filament, neu: () => { verteile(); malTafel(); blickP(); } };          // (the phone tour looks in here)
  }
  window.VibeSlicer = { auf: o => { aufmachen(o).catch(e => T().toast('⚠️ ' + e.message, 6000)); } };
})();

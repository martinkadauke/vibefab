// vibe-zeit.js — a job of the mill as something to move through in time, in place of its picture, so that not only the end result but the whole timeline can be seen. The server has worked it out beforehand (werkstatt_zeit.py, cam_zeit.py)
//   VibeZeit.karte({ mappe, datei, bild, foto })   the card: the still picture until the data is there, then the piece itself with a slider and a play button. A finger turns it, a tap makes it fill the
//                                                  screen, two fingers make it bigger. Its jetzt(seconds) says where the running job is: then it goes along with the mill until the slider is taken
// Two kinds: a board is a net of heights that the page lowers and raises again; a piece in the 4th axis is small cubes, each with the step it goes in, and the graphics card walks through them for every pixel.
(() => {
  'use strict';
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; }, bild = n => window.VibeIcons.bild(n), enc = encodeURIComponent;
  const taste = (c, icon, name, fn) => { const b = el('button', c); b.type = 'button'; b.append(bild(icon)); b.title = name; b.setAttribute('aria-label', name); b.onclick = fn; return b; };
  const klemm = (v, a, b) => Math.max(a, Math.min(b, v)), rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16) / 255), warte = ms => new Promise(ok => setTimeout(ok, ms));
  const uhr = s => { s = Math.max(0, Math.round(s)); const h = Math.floor(s / 3600), m = Math.floor(s % 3600 / 60); return h ? h + ':' + String(m).padStart(2, '0') + ' h' : m + ':' + String(s % 60).padStart(2, '0') + ' min'; };
  // what it is made of: its colour as it lies there, its colour where it is freshly cut, how much it shines
  const STOFF = [[/messing|brass/i, '#b99348', '#e3bf6d', 1], [/kupfer/i, '#a86f4e', '#dc9468', 1], [/alu|stahl|metall/i, '#93979d', '#dcdfe3', 1], [/nuss/i, '#6f4b32', '#8d6446', 0], [/massaranduba|teak|mahagoni|kirsch/i, '#8d5334', '#b37149', 0], [/ahorn|birke|linde|pappel|esche/i, '#cdb387', '#e6d1ab', 0], [/mdf|multiplex|sperrholz/i, '#b4926a', '#d1b28a', 0], [/epoxid|harz/i, '#3d6f7a', '#5b98a5', 0], [/./, '#b98f57', '#d8b47d', 0]];
  const stoff = m => STOFF.find(s => s[0].test(m || 'Holz'));

  // ---------------------------------------------------------------- the data (cam_zeit.packe)
  const lager = new Map();          // (the last two looked at: turning back to one is quick)
  async function laden(o, v, sag) {
    const k = o.mappe + '|' + o.datei + '|' + v; if (lager.has(k)) return lager.get(k);
    const r = await fetch('/werkstatt/bild?was=zeitachse&mappe=' + enc(o.mappe) + '&datei=' + enc(o.datei) + '&v=' + enc(v)); if (!r.ok) throw Error('Das 3D ist gerade nicht zu holen.');
    let b = await r.arrayBuffer(); const m = new Uint8Array(b, 0, 2); if (m[0] === 31 && m[1] === 139) b = await new Response(new Blob([b]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
    const d = await lies(b); lager.set(k, d); while (lager.size > 2) lager.delete(lager.keys().next().value); return d;
  }
  async function lies(b) {
    const dv = new DataView(b), l = dv.getUint32(4, true), k = JSON.parse(new TextDecoder().decode(new Uint8Array(b, 8, l))), u = new Uint8Array(b), n = k.n * k.fein + 1; let o = 8 + l; const wo = k.teile.map(x => { const a = o; o += x; return a; }), d = { k, n: k.n };
    const fluss = i => { const c = k.teile[i] / 2, a = new Int16Array(c), p = wo[i]; let s = 0; for (let j = 0; j < c; j++) { s = (s + (u[p + j] | u[p + c + j] << 8)) & 65535; a[j] = s; } return a; };
    const zahl32 = i => { const c = k.teile[i] / 4, a = new Int32Array(c), p = wo[i]; for (let j = 0; j < c; j++) a[j] = u[p + j] | u[p + c + j] << 8 | u[p + 2 * c + j] << 16 | u[p + 3 * c + j] << 24; return a; };
    const u32 = i => new Uint32Array(b.slice(wo[i], wo[i] + k.teile[i])), i16 = i => new Int16Array(b.slice(wo[i], wo[i] + 2 * n));
    if (k.art === 'rund') {
      // the cubes as one picture, every block of 8 x 8 x 8 a field of 32 x 16 points in it (cam_zeit.bloecke): 12 bits for the step a cube goes in, 4 for how full it was, 4 for how full it is.
      // Beside it the map of the blocks, each with the highest number in it, and the same for 4 x 4 x 4 blocks: with them what is empty is passed over in one step, whatever the time
      const { nx, ny, nz, breit } = k, hoch = fluss(0), l = wo[1], B = breit * 32, zahl = k.teile[2], H = zahl / B, w = new Uint32Array(zahl), p = wo[2], q = wo[3], r = wo[4], karte = new Uint32Array(hoch.length), gx = Math.ceil(nx / 4), gy = Math.ceil(ny / 4), gz = Math.ceil(nz / 4), grob = new Uint16Array(gx * gy * gz); let n8 = 0, i = 0;
      for (let y = 0; y < H; y++) { let s = 0; for (let x = 0; x < B; x++, i++) { s = (s + (u[p + i] | u[q + i] << 8)) & 65535; w[i] = s | u[r + i] << 12; } if (y % 512 === 511) await warte(0); }          // (the page stays awake)
      for (let z = 0, j = 0; z < nz; z++) for (let y = 0; y < ny; y++) for (let x = 0; x < nx; x++, j++) { const v = hoch[j], g = ((z >> 2) * gy + (y >> 2)) * gx + (x >> 2); karte[j] = v | (u[l + (j >> 3)] >> (j & 7) & 1 ? ++n8 << 12 : 0); if (v > grob[g]) grob[g] = v; }
      Object.assign(d, { w, B, H, karte, grob, gx, gy, gz, x: i16(5), y: i16(6), z: i16(7), a: i16(8), wz: i16(9), art: i16(10) }); return d;
    }
    const h = fluss(0), je = u32(1), c = zahl32(2), neu = fluss(3), bj = u32(4), bc = zahl32(5), alt = new Int16Array(c.length), zuletzt = new Uint16Array(c.length), H = Int16Array.from(h), Q = new Uint16Array(h.length), ab = new Uint32Array(k.n + 1), B = new Uint16Array(k.strahl ? k.strahl.nx * k.strahl.ny : h.length), nh = k.teile.length - (k.harz ? 4 : 0), ton = k.ton ? wo[nh - 1] : 0; let e = 0, f = 0;          // (B: the step a spot is burnt in, and in the upper four bits how dark)
    for (let s = 0; s < k.n; s++) {          // every change with what was there before it: so the page can go back as easily as on
      ab[s] = e; let z = 0; for (let j = 0; j < je[s]; j++, e++) { z = j ? z + c[e] : c[e]; c[e] = z; alt[e] = H[z]; zuletzt[e] = Q[z]; H[z] = neu[e]; Q[z] = s + 1; }
      z = 0; for (let j = 0; j < bj[s]; j++, f++) { z = j ? z + bc[f] : bc[f]; B[z] = s + 1 | (ton ? u[ton + f] : 15) << 12; } if (s % 100 === 99) await warte(0);
    } ab[k.n] = e;
    if (k.harz) { const m = h.length, a = new Uint8Array(b, wo[nh], m), a2 = new Uint8Array(b, wo[nh + 2], m), t = fluss(nh + 1), t2 = fluss(nh + 3); d.hi = new Uint8Array(2 * m); d.hb = new Int16Array(2 * m); for (let i = 0; i < m; i++) { d.hi[2 * i] = a[i]; d.hi[2 * i + 1] = a2[i]; d.hb[2 * i] = t[i]; d.hb[2 * i + 1] = t2[i]; } }          // (which cells are resin and from which height on, two layers: a colour may be let into another one)
    Object.assign(d, { rand: k.rand ? fluss(12) : null, unten: k.unten ? fluss(k.rand ? 13 : 12) : null, h: H, q: Q, c, neu, alt, zuletzt, ab, b: B, bei: k.n, x: i16(6), y: i16(7), z: i16(8), a: i16(9), wz: i16(10), art: i16(11) }); return d;          // (h stands at the end now: that is what is seen first)
  }
  function geh(d, s) {          // the board's heights at step s -> the rows that changed
    const nx = d.k.nx; let a = Infinity, b = -1; const merk = c => { if (c < a) a = c; if (c > b) b = c; };
    if (s > d.bei) for (let i = d.ab[d.bei], e = d.ab[s], st = d.bei; i < e; i++) { while (d.ab[st + 1] <= i) st++; const c = d.c[i]; d.h[c] = d.neu[i]; d.q[c] = st + 1; merk(c); }
    else for (let i = d.ab[d.bei] - 1, e = d.ab[s]; i >= e; i--) { const c = d.c[i]; d.h[c] = d.alt[i]; d.q[c] = d.zuletzt[i]; merk(c); }
    d.bei = s; return b < 0 ? null : [Math.floor(a / nx), Math.floor(b / nx) + 1];
  }

  // ---------------------------------------------------------------- drawing
  const LICHT = `
vec3 licht(vec3 n,vec3 v,vec3 f,float me,float sch){          // n, v in the room. Wood is lit, metal mirrors a bright studio with a dark floor
 vec3 a=normalize(vec3(-.42,-.58,.70)); float d=max(0.,dot(n,a))*sch, e=max(0.,-dot(n,v)); vec3 r=reflect(v,n); float s=pow(max(0.,dot(r,a)),26.)*sch;
 float u=.30+.62*smoothstep(-.35,.55,r.z)+.22*smoothstep(.25,.0,abs(r.z-.62+.12*r.x)); vec3 k=f*(.40+.50*d+.16*e+.13*max(0.,n.z)); return mix(k,f*(.27+.30*d+.15*e)+mix(f,vec3(1.),.25)*u*.46,me)+vec3(1.)*s*mix(.05,.34,me); }
vec3 farbe(vec3 c,vec3 f,float tau,float s){          // tau: the step in which this spot was last cut, 0: not in this job
 vec3 k=tau>.5?f:c; float g=tau>.5?exp(-max(0.,s-tau)/7.):0.; return mix(k,vec3(1.,.47,.10),.78*g); }`;
  const VS_VOLL = `#version 300 es
out vec2 q; void main(){ q=vec2(gl_VertexID==1?3.:-1.,gl_VertexID==2?3.:-1.); gl_Position=vec4(q,0.,1.); }`;
  const FS_RUND = `#version 300 es
precision highp float; precision highp int; precision highp usampler2D; precision highp usampler3D;
in vec2 q; out vec4 o; uniform usampler2D W; uniform usampler3D K; uniform usampler3D K2; uniform ivec3 G; uniform vec4 P; uniform vec3 E; uniform mat3 R; uniform mat3 D; uniform mat4 M; uniform uint S; uniform uint N; uniform vec3 C; uniform vec3 F; uniform float L; uniform float ME;
uint feld(uint k,ivec3 c){ uint n=(k>>12)-1u; ivec3 e=c&7; return texelFetch(W,ivec2(int(n&127u)*32+e.x+8*(e.z&3),int(n>>7)*16+e.y+8*(e.z>>2)),0).r; }
bool fest(ivec3 c){ if(any(lessThan(c,ivec3(0)))||any(greaterThanEqual(c,G))) return false; uint k=texelFetch(K,c>>3,0).r; return (k&4095u)>S&&(k<4096u||(feld(k,c)&4095u)>S); }
bool lauf(vec3 a,vec3 r,inout float t,float t1,int zahl,out ivec3 c){          // from region to region, from block to block, inside one that is not empty from cube to cube
 vec3 i=1./r,h=step(0.,r),e; for(int k=0;k<zahl;k++){ if(t>=t1) return false; c=clamp(ivec3(floor(a+r*t)),ivec3(0),G-1);
  if(texelFetch(K2,c>>5,0).r<=S) e=vec3((c>>5)<<5)+h*32.; else { uint b=texelFetch(K,c>>3,0).r; if((b&4095u)<=S) e=vec3((c>>3)<<3)+h*8.; else if(b<4096u||(feld(b,c)&4095u)>S) return true; else e=vec3(c)+h; }
  e=(e-a)*i; t=max(t,min(e.x,min(e.y,e.z)))+2e-3; } return false; }
uint zelle(ivec3 c){ if(any(lessThan(c,ivec3(0)))||any(greaterThanEqual(c,G))) return 0u; uint k=texelFetch(K,c>>3,0).r; return k>=4096u?feld(k,c):k==0u?0u:k>N?k|1044480u:k|61440u; }
float fuell(uint u){ uint w=u&4095u; bool neu=S>0u&&(w<=N?w<=S:w>N+1u&&w-N-1u<=S); return float((neu?u>>16:u>>12)&15u)/15.; }          // (how much of a cube is there at this moment)
uint tau=0u;
vec4 dicht(vec3 p,bool merk){          // how full it is at p, smoothed over three cubes each way, and in which direction it gets emptier
 vec3 g=floor(p),f=p-g; ivec3 b=ivec3(g)-1; vec3 w[3],s[3]; w[0]=.5*(1.-f)*(1.-f); w[2]=.5*f*f; w[1]=1.-w[0]-w[2]; s[0]=f-1.; s[1]=1.-2.*f; s[2]=f; vec4 o=vec4(0.);
 for(int z=0;z<3;z++) for(int y=0;y<3;y++){ float a=w[y].y*w[z].z,c=s[y].y*w[z].z,d=w[y].y*s[z].z; for(int x=0;x<3;x++){ uint e=zelle(b+ivec3(x,y,z)); float v=fuell(e); o+=v*vec4(-s[x].x*a,-w[x].x*c,-w[x].x*d,w[x].x*a); if(merk){ uint h=e&4095u; h=h<=N?h:h-N-1u; if(h<=S) tau=max(tau,h); } } } return o; }
${LICHT}
void main(){ vec3 r=normalize(R*vec3(q,1.)); r=mix(r,vec3(1e-5),lessThan(abs(r),vec3(1e-5))); vec3 a=(E-P.xyz)/P.w,i=1./r,u=-a*i,v=(vec3(G)-a)*i,k=min(u,v),j=max(u,v); float t=max(0.,max(k.x,max(k.y,k.z)))+2e-3,t1=min(j.x,min(j.y,j.z))-2e-3; ivec3 c;
 if(t>=t1||!lauf(a,r,t,t1,600,c)) discard;
 // the smooth surface runs through the cubes where they are half full: from the first full one a step or two along the ray to there
 vec4 k3=dicht(a+r*t,false); float st=min(dot(k3.xyz,r),-.12); t+=clamp((.5-k3.w)/-st,-1.2,.9); k3=dicht(a+r*t,true); st=min(dot(k3.xyz,r),-.12); t+=clamp((.5-k3.w)/-st,-.5,.5);
 vec3 p=a+r*t,n=dot(k3.xyz,k3.xyz)>1e-6?normalize(k3.xyz):-r; if(dot(n,r)>0.) n=normalize(n-r*dot(n,r)*1.02); float ao=0.; vec3 l=p+n*1.8;
 for(int x=0;x<7;x++){ float y=float(x)*2.39996,z=1.-(float(x)+.5)/3.5; vec3 d=vec3(sqrt(max(0.,1.-z*z))*vec2(cos(y),sin(y)),z); d=normalize(d+n*1.15); ao+=(fest(ivec3(floor(l+d*5.)))?1.:0.)+(fest(ivec3(floor(l+d*13.)))?.8:0.)+(fest(ivec3(floor(l+d*30.)))?.5:0.); }
 float hell=1.-.6*ao/16.1,sch=1.; if(L>.5){ vec3 x=normalize(transpose(D)*vec3(-.42,-.58,.70)); x=mix(x,vec3(1e-5),lessThan(abs(x),vec3(1e-5))); if(dot(x,n)>0.){ vec3 e=p+n*2.4,y=1./x,z=max(-e*y,(vec3(G)-e)*y); float w2=0.; ivec3 q2; if(lauf(e,x,w2,min(z.x,min(z.y,z.z))-2e-3,220,q2)) sch=mix(.25,1.,smoothstep(60.,380.,w2)); } }
 o=vec4(licht(D*n,D*r,farbe(C,F,float(tau),float(S)),ME,sch)*hell,1.); vec4 z=M*vec4(P.xyz+p*P.w,1.); gl_FragDepth=clamp(z.z/z.w*.5+.5,0.,1.); }`;
  const VS_BRETT = `#version 300 es
precision highp float; precision highp int; precision highp isampler2D;
in float i; uniform mat4 M; uniform isampler2D H; uniform ivec2 G; uniform vec4 P; uniform int Z; out vec3 p;
void main(){ int v=int(i+.5); ivec2 q=min(ivec2(v/2,gl_InstanceID+(v&1))*Z-1,G); float z=-P.w; if(q.x>=0&&q.y>=0&&q.x<G.x&&q.y<G.y){ int h=texelFetch(H,q,0).r; if(h>-32700) z=float(h)*.01; } p=vec3(clamp((vec2(q)+.5)*P.x,vec2(0.),P.yz),z); gl_Position=M*vec4(p,1.); }`;          // (Z: every how many cells, while something moves)
  const FS_BRETT = `#version 300 es
precision highp float; precision highp int; precision highp isampler2D; precision highp usampler2D;
in vec3 p; out vec4 o; uniform isampler2D H; uniform usampler2D Q; uniform usampler2D B; uniform ivec2 G; uniform vec4 P; uniform vec3 E; uniform float S; uniform vec3 C; uniform vec3 F; uniform vec3 U; uniform float ME; uniform isampler2D HR; uniform vec3 PR; uniform vec4 X; uniform vec3 SB; uniform usampler2D HI; uniform isampler2D HB; uniform vec3 HF[7]; uniform float HA;          // (HA: is there resin; HI, HB: which colour, and from which height on; HF: the colours) (SB: where the field of the burnt spots begins and how fine it is)
float wert(int h){ return h<-32700?-P.w:float(h)*.01; }
float zelle(ivec2 q){ if(q.x<0||q.y<0||q.x>=G.x||q.y>=G.y){ if(PR.x>0.){ ivec2 c=ivec2(floor(((vec2(q)+.5)*P.x+PR.yz)/PR.x)),g=textureSize(HR,0); if(c.x>=0&&c.y>=0&&c.x<g.x&&c.y<g.y) return wert(texelFetch(HR,c,0).r); } return -P.w; } return wert(texelFetch(H,q,0).r); }
float hoch(vec2 a){ return zelle(ivec2(floor(a/P.x))); }
float glatt(vec2 a){ vec2 b=a/P.x-.5,f=fract(b); ivec2 q=ivec2(floor(b)); return mix(mix(zelle(q),zelle(q+ivec2(1,0)),f.x),mix(zelle(q+ivec2(0,1)),zelle(q+1),f.x),f.y); }
${LICHT}
void main(){ vec2 fx=dFdx(p.xy),fy=dFdy(p.xy); if(all(greaterThan(p.xy,X.xy))&&all(lessThan(p.xy,X.zw))) discard; float r=P.x; vec3 n=normalize(vec3(glatt(p.xy-vec2(r,0.))-glatt(p.xy+vec2(r,0.)),glatt(p.xy-vec2(0.,r))-glatt(p.xy+vec2(0.,r)),2.*r)); if(p.z<=-P.w+.03&&n.z>.6){ o=vec4(U,1.); return; }
 ivec2 c=clamp(ivec2(floor(p.xy/r)),ivec2(0),G-1); float tau=float(texelFetch(Q,c,0).r),an=0.,wie=0.,glut=0.;
 { float fp=max(length(fx),length(fy))/SB.z; int m=fp<1.2?1:fp<2.4?2:fp<4.5?3:4; ivec2 gb=textureSize(B,0); float zahl=float(m*m),da=0.;          // (seen from afar many strokes fall into one point: their mean, or they make rings that are not there)
 for(int i=0;i<m;i++) for(int j=0;j<m;j++){ ivec2 cb=ivec2(floor((p.xy+fx*((float(i)+.5)/float(m)-.5)+fy*((float(j)+.5)/float(m)-.5)-SB.xy)/SB.z)); if(any(lessThan(cb,ivec2(0)))||any(greaterThanEqual(cb,gb))) continue;
 uint bw=texelFetch(B,cb,0).r; float br=float(bw&4095u),w=float(bw>>12)/15.; if(br>.5&&br<=S){ an+=.10+.78*w; wie+=w; da+=1.; glut+=.8*exp(-(S-br)/7.); } } if(da>0.) wie/=da; an/=zahl; glut/=zahl; } if(n.z<.6) for(int k=0;k<4;k++){ ivec2 q=clamp(c+ivec2(k==0?1:k==1?-1:0,k==2?1:k==3?-1:0),ivec2(0),G-1); tau=max(tau,float(texelFetch(Q,q,0).r)); }          // (a wall has no cell of its own: what was cut beside it)
 float ao=0.; for(int k=0;k<8;k++){ float a=float(k)*.7854+.39; vec2 d=vec2(cos(a),sin(a)); ao+=clamp((hoch(p.xy+d*.6)-p.z)/.9,0.,1.)*.25+clamp((hoch(p.xy+d*1.6)-p.z)/2.3,0.,1.)*.3+clamp((hoch(p.xy+d*4.)-p.z)/5.5,0.,1.)*.25+clamp((hoch(p.xy+d*9.)-p.z)/12.,0.,1.)*.2; }
 float sch=1.; vec2 l=vec2(-.42,-.58); float st=.7/length(l); l=normalize(l); for(int k=1;k<=22;k++){ float x=float(k)*.2+float(k*k)*.024; if(hoch(p.xy+l*x)>p.z+.08+st*x){ sch=.36; break; } }
 vec3 f=farbe(C,F,tau,S); bool harz=false; if(HA>.5){ uvec4 hi=texelFetch(HI,c,0); ivec4 hb=texelFetch(HB,c,0); uint q=hi.r>0u&&p.z>float(hb.r)*.01+.012?hi.r:hi.g>0u&&p.z>float(hb.g)*.01+.012?hi.g:0u; if(q>0u){ f=HF[int(q)-1]; harz=true; float g=tau>.5?exp(-max(0.,S-tau)/16.):0.; f=mix(f,vec3(1.),.12*g); } } if(ME<.5&&n.z>.7&&!harz) f*=.975+.022*sin(p.y*1.7+1.9*sin(p.x*.031+p.y*.33))+.014*sin(p.y*5.3+p.x*.05+1.3*sin(p.y*.21)); if(an>0.){ f=mix(f,mix(vec3(.36,.20,.10),vec3(.13,.07,.04),wie),an); f=mix(f,vec3(1.,.47,.10),glut); }
 vec3 li=licht(n,normalize(p-E),f,ME,sch); if(harz){ vec3 r2=reflect(normalize(p-E),n); li+=vec3(.55)*pow(max(0.,dot(r2,normalize(vec3(-.42,-.58,.70)))),46.)*sch+vec3(.05)*smoothstep(.2,.9,r2.z); } o=vec4(li*(1.-.5*ao/8.),1.); }`;
  const VS_KOERPER = `#version 300 es
precision highp float; in vec3 p; in vec3 n; in vec3 f; uniform mat4 M; uniform mat4 D; uniform vec3 E; out vec3 w; out vec3 c; out vec3 v; void main(){ vec4 a=D*vec4(p,1.); w=mat3(D)*n; c=f; v=a.xyz-E; gl_Position=M*a; }`;
  const FS_KOERPER = `#version 300 es
precision highp float; in vec3 w; in vec3 c; in vec3 v; uniform float A; uniform mat3 Z; out vec4 o; ${LICHT}
void main(){ o=vec4(licht(normalize(Z*w),normalize(Z*v),c,.75,1.),A); }`;

  function maler(cv, glatt) {
    const gl = cv.getContext('webgl2', { antialias: glatt, alpha: false, powerPreference: 'high-performance' }); if (!gl) return null;
    const prog = (v, f, a = []) => { const p = gl.createProgram(); [[gl.VERTEX_SHADER, v], [gl.FRAGMENT_SHADER, f]].forEach(([t, s]) => { const x = gl.createShader(t); gl.shaderSource(x, s); gl.compileShader(x); if (!gl.getShaderParameter(x, gl.COMPILE_STATUS) && !gl.isContextLost()) throw Error(gl.getShaderInfoLog(x)); gl.attachShader(p, x); }); a.forEach((n, i) => gl.bindAttribLocation(p, i, n)); gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw Error(gl.getProgramInfoLog(p)); const u = {}; for (let i = 0, k = gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i < k; i++) { const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n); } return { p, u }; };
    const tafel = (nr, art, form, typ, daten, nx, ny, nz) => { const t = gl.createTexture(), z = nz ? gl.TEXTURE_3D : gl.TEXTURE_2D; gl.activeTexture(gl.TEXTURE0 + nr); gl.bindTexture(z, t); gl.texParameteri(z, gl.TEXTURE_MIN_FILTER, gl.NEAREST); gl.texParameteri(z, gl.TEXTURE_MAG_FILTER, gl.NEAREST); for (const k of [gl.TEXTURE_WRAP_S, gl.TEXTURE_WRAP_T, ...(nz ? [gl.TEXTURE_WRAP_R] : [])]) gl.texParameteri(z, k, gl.CLAMP_TO_EDGE); if (nz) { gl.texStorage3D(z, 1, art, nx, ny, nz); if (daten) gl.texSubImage3D(z, 0, 0, 0, 0, nx, ny, nz, form, typ, daten); } else { gl.texStorage2D(z, 1, art, nx, ny); if (daten) gl.texSubImage2D(z, 0, 0, 0, nx, ny, form, typ, daten); } return t; };
    gl.pixelStorei(gl.UNPACK_ALIGNMENT, 1); gl.enable(gl.DEPTH_TEST);
    const k = { gier: -.45, nick: 1.02, roll: 0, weit: 300, ziel: [0, 0, 0] }; let d = null, HAUPT = null, KOERPER = null, st = null, bBit = null, bBett = null, iB = null, iR = null, iU = null, letzte = null, stab = -1, stabOben = null, box = null, nah = null, ganz = null;
    const puffer = a => { const b = gl.createBuffer(); gl.bindBuffer(gl.ARRAY_BUFFER, b); gl.bufferData(gl.ARRAY_BUFFER, a, gl.STATIC_DRAW); return b; };
    // a turned body from its outline [[radius, height, colour], …] along z, or lying along x; each corner: place, direction, colour
    function gedreht(prof, liegend) {
      const out = [], z = 36, setz = (r, h, nr, nh, w, f) => { const c = Math.cos(w), s = Math.sin(w); liegend ? out.push(h, r * c, r * s, nh, nr * c, nr * s, ...f) : out.push(r * c, r * s, h, nr * c, nr * s, nh, ...f); };
      for (let i = 1; i < prof.length; i++) { const [r0, h0, f] = [prof[i - 1][0], prof[i - 1][1], prof[i][2]], [r1, h1] = prof[i], l = Math.hypot(r1 - r0, h1 - h0) || 1, nr = (h1 - h0) / l, nh = -(r1 - r0) / l; for (let j = 0; j < z; j++) { const a = j / z * 2 * Math.PI, b = (j + 1) / z * 2 * Math.PI; [[r0, h0, a], [r1, h1, a], [r1, h1, b], [r0, h0, a], [r1, h1, b], [r0, h0, b]].forEach(([r, h, w]) => setz(r, h, nr, nh, w, f)); } }
      return out;
    }
    const kasten = (g, o, f) => { const v = [[0, 0, 0], [1, 0, 0], [1, 1, 0], [0, 1, 0], [0, 0, 1], [1, 0, 1], [1, 1, 1], [0, 1, 1]], a = []; [[4, 5, 6, 7, 0, 0, 1], [0, 1, 5, 4, 0, -1, 0], [1, 2, 6, 5, 1, 0, 0], [2, 3, 7, 6, 0, 1, 0], [3, 0, 4, 7, -1, 0, 0]].forEach(q => [0, 1, 2, 0, 2, 3].forEach(i => a.push(...v[q[i]].map((x, j) => x * g[j] + o[j]), q[4], q[5], q[6], ...f))); return a; };
    function werkzeug(w) {          // the bit as it hangs in its holder: only what cuts is steel, everything above has the color of its can; the tool always shows its own color and name (T1 ...)
      const ton = window.VibeFraeser.farbe(w), f3 = ton ? rgb(ton) : null, misch = (a, n) => (f3 ? a.map((v, i) => v + (f3[i] - v) * n) : a), r = w.d / 2, s = Math.max(r, 1.5875), l = Math.max(w.l || 12, 3), hell = [.86, .88, .90], schaft = misch([.70, .73, .77], .45), mutter = misch([.34, .36, .39], .86), p = [];
      if (w.guss) { const f = rgb(w.dose || '#8a5a2c'), glas = [.86, .90, .93]; return { v: puffer(new Float32Array(gedreht([[.4, 0, f], [.55, 5, f], [1.4, 9, glas], [5.2, 11, glas], [5.2, 12, f], [5.2, 34, f], [5.2, 46, glas], [2.2, 46.1, glas], [2.2, 62, [.6, .63, .67]], [6, 62.1, [.6, .63, .67]], [6, 64, [.6, .63, .67]], [0, 64, [.6, .63, .67]]]))), n: 0, hoch: 64 }; }          // (a syringe with what is poured in it)
      if (w.laser) return { v: puffer(new Float32Array([...gedreht([[.35, 0, [1, .1, .08]], [.35, 9, [1, .1, .08]]]), ...gedreht([[0, 9, mutter], [9, 9, mutter], [9, 34, mutter], [0, 34, mutter]])])), n: 0, hoch: 34 };
      if (/^kugel/.test(w.typ)) { const k2 = w.typ === 'kugel' ? r : Math.max(.1, w.spitze || .25), a = w.typ === 'kugel' ? 0 : (w.winkel || 53) * Math.PI / 360; for (let i = 0; i <= 8; i++) { const b = i / 8 * (Math.PI / 2 - a); p.push([k2 * Math.sin(b), k2 * (1 - Math.cos(b)), hell]); } if (a) p.push([r, k2 * (1 - Math.sin(a)) + (r - k2 * Math.cos(a)) / Math.tan(a), hell]); }
      else if (w.typ === 'v' || w.typ === 'fase') { const s2 = (w.spitze || 0) / 2; p.push([0, 0, hell], [s2, 0, hell], [r, (r - s2) / Math.tan((w.winkel || 90) * Math.PI / 360), hell]); }
      else p.push([0, 0, hell], [r, 0, hell]);
      const f = ton, o = Math.max(l, p[p.length - 1][1] + 1), t = o + 9; p.push([r, o, hell], [s, o + .01, schaft], [s, t - 3, schaft]); if (f) p.push([3.4, t - 3, rgb(f)], [3.4, t, rgb(f)]); p.push([s, t, schaft], [s, t + 5, schaft], [6, t + 5, mutter], [9, t + 8, mutter], [9, t + 20, mutter], [0, t + 20, mutter]);
      const a = gedreht(p); return { v: puffer(new Float32Array(a)), n: a.length / 9, hoch: t + 20 };
    }
    function lade(neu) {
      d = neu; const q = d.k; st = stoff(q.material); KOERPER = prog(VS_KOERPER, FS_KOERPER, ['p', 'n', 'f']);
      if (q.art === 'rund') {
        if (d.H > gl.getParameter(gl.MAX_TEXTURE_SIZE)) throw Error('Dafür reicht die Grafik dieses Geräts nicht.');
        HAUPT = prog(VS_VOLL, FS_RUND); const t = tafel(0, gl.R32UI, gl.RED_INTEGER, gl.UNSIGNED_INT, null, d.B, Math.max(1, d.H)); gl.activeTexture(gl.TEXTURE0); gl.bindTexture(gl.TEXTURE_2D, t); for (let y = 0; y < d.H; y += 512) { const n = Math.min(512, d.H - y); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, y, d.B, n, gl.RED_INTEGER, gl.UNSIGNED_INT, d.w.subarray(y * d.B, (y + n) * d.B)); }
        tafel(1, gl.R32UI, gl.RED_INTEGER, gl.UNSIGNED_INT, d.karte, q.nx, q.ny, q.nz); tafel(2, gl.R16UI, gl.RED_INTEGER, gl.UNSIGNED_SHORT, d.grob, d.gx, d.gy, d.gz); if (gl.getError() === gl.OUT_OF_MEMORY) throw Error('Dafür reicht die Grafik dieses Geräts nicht.');
        const x1 = q.futter, r = Math.hypot(q.dick[0], q.dick[1]) / 2, g = [.44, .46, .49], h = [.58, .60, .63], a = gedreht([[0, x1 - 1, h], [r * .74, x1 - 1, h], [r * .8, x1 - 3, h], [r * .8, x1 - 11, h], [r * .92, x1 - 11, g], [r * .95, x1 - 13, g], [r * .95, x1 - 26, g], [0, x1 - 26, g]].map(([a, b, c]) => [a, -b, c]), true).map((v, i) => (i % 9 === 0 || i % 9 === 3 ? -v : v)); bBett = { v: puffer(new Float32Array(a)), n: a.length / 9 };
        let x0 = 0; for (let i = 0; i < d.x.length; i++) if (d.art[i] && d.x[i] / 100 < x0) x0 = d.x[i] / 100; box = [Math.max(q.futter, Math.min(x0 - 2, -30)), -q.dick[0] / 2, -q.dick[1] / 2, 0, q.dick[0] / 2, q.dick[1] / 2]; k.gier = -.5; k.nick = .5;          // (what is worked on; the chuck may stand over the edge)
      } else {
        HAUPT = prog(VS_BRETT, FS_BRETT, ['i']); tafel(0, gl.R16I, gl.RED_INTEGER, gl.SHORT, d.h, q.nx, q.ny); tafel(1, gl.R16UI, gl.RED_INTEGER, gl.UNSIGNED_SHORT, d.q, q.nx, q.ny); tafel(2, gl.R16UI, gl.RED_INTEGER, gl.UNSIGNED_SHORT, d.b, q.strahl ? q.strahl.nx : q.nx, q.strahl ? q.strahl.ny : q.ny);
        if (d.hi) { tafel(7, gl.RG8UI, gl.RG_INTEGER, gl.UNSIGNED_BYTE, d.hi, q.nx, q.ny); tafel(8, gl.RG16I, gl.RG_INTEGER, gl.SHORT, d.hb, q.nx, q.ny); } else { tafel(7, gl.RG8UI, gl.RG_INTEGER, gl.UNSIGNED_BYTE, new Uint8Array(2), 1, 1); tafel(8, gl.RG16I, gl.RG_INTEGER, gl.SHORT, new Int16Array(2), 1, 1); }
        iB = puffer(Float32Array.from({ length: 2 * (q.nx + 2) }, (_, i) => i)); const g2 = q.rand; if (g2) { tafel(3, gl.R16I, gl.RED_INTEGER, gl.SHORT, d.rand, g2.nx, g2.ny); const null2 = new Uint16Array(g2.nx * g2.ny); tafel(4, gl.R16UI, gl.RED_INTEGER, gl.UNSIGNED_SHORT, null2, g2.nx, g2.ny); iR = puffer(Float32Array.from({ length: 2 * (g2.nx + 2) }, (_, i) => i)); } else tafel(3, gl.R16I, gl.RED_INTEGER, gl.SHORT, new Int16Array(1), 1, 1); const b = q.bereich || [0, 0, q.L, q.B], m = [0, 1].map(i => { const g = i ? q.B : q.L, w = Math.min(g, Math.max((b[i + 2] - b[i]) * 1.35, g * .45)), a = klemm((b[i] + b[i + 2] - w) / 2, 0, g - w); return [a, a + w]; }); box = [m[0][0], m[1][0], -q.T, m[0][1], m[1][1], 0]; if (g2) { nah = box; box = ganz = [-q.ausschnitt[0], -q.ausschnitt[1], -q.T, g2.L - q.ausschnitt[0], g2.B - q.ausschnitt[1], 0]; } const LL = g2 ? g2.L : q.L, BB = g2 ? g2.B : q.B, [ox, oy] = g2 ? q.ausschnitt : [0, 0], u = Math.max(12, LL * .06), a = kasten([LL + 2 * u, BB + 2 * u, 3], [-u - ox, -u - oy, -q.T - 3.15], [.60, .62, .65]); bBett = { v: puffer(new Float32Array(a)), n: a.length / 9 };
        if (q.unten) { const u2 = q.unten; tafel(5, gl.R16I, gl.RED_INTEGER, gl.SHORT, d.unten, u2.nx, u2.ny); tafel(6, gl.R16UI, gl.RED_INTEGER, gl.UNSIGNED_SHORT, new Uint16Array(u2.nx * u2.ny), u2.nx, u2.ny); iU = puffer(Float32Array.from({ length: 2 * (u2.nx + 2) }, (_, i) => i)); }
      }
      stab = -1;
    }
    const achsen = () => { const cg = Math.cos(k.gier), sg = Math.sin(k.gier), cn = Math.cos(k.nick), sn = Math.sin(k.nick); const r = [cg, sg, 0], o = [-sg * sn, cg * sn, cn], c = Math.cos(k.roll), s = Math.sin(k.roll); return { r: r.map((x, i) => x * c + o[i] * s), v: [-sg * cn, cg * cn, -sn], o: o.map((x, i) => x * c - r[i] * s) }; };          // right, into the scene, up
    const linse = () => { const f = 1 / Math.tan(.30), as = (cv.clientWidth || 1) / (cv.clientHeight || 1); return as < 1 ? [f, f * as] : [f / as, f]; };
    function passend(rand = .93) {          // so near that the piece just fits, whichever way it is turned
      k.ziel = [(box[0] + box[3]) / 2, (box[1] + box[4]) / 2, (box[2] + box[5]) / 2]; const { r, v, o } = achsen(), [fx, fy] = linse(); let weit = 20;
      for (const x of [box[0], box[3]]) for (const y of [box[1], box[4]]) for (const z of [box[2], box[5]]) { const p = [x - k.ziel[0], y - k.ziel[1], z - k.ziel[2]], dot = q => q[0] * p[0] + q[1] * p[1] + q[2] * p[2], t = dot(v); weit = Math.max(weit, Math.abs(dot(r)) * fx / rand - t, Math.abs(dot(o)) * fy / rand - t); } k.weit = weit; k.ganz = weit;
    }
    const schieb = (dx, dy) => { const { r, o } = achsen(), [fx, fy] = linse(), a = 2 * k.weit / fx / (cv.clientWidth || 1), b = 2 * k.weit / fy / (cv.clientHeight || 1); for (let i = 0; i < 3; i++) k.ziel[i] += o[i] * dy * b - r[i] * dx * a; };
    // sz: { s: the step (with a fraction), bit: draw it, dreht: the piece turns as on the mill, guete: share of the full sharpness }
    function male(sz) {
      if (!d || gl.isContextLost()) return; const q = d.k, dpr = Math.min(devicePixelRatio || 1, 3) * sz.guete, W = Math.max(1, Math.round(cv.clientWidth * dpr)), HO = Math.max(1, Math.round(cv.clientHeight * dpr)); if (cv.width !== W || cv.height !== HO) { cv.width = W; cv.height = HO; }
      const grund = getComputedStyle(cv).getPropertyValue('--vz-grund').trim(), g = /^#[0-9a-f]{6}$/i.test(grund) ? rgb(grund) : [.945, .95, .957], stufe = Math.floor(sz.s + 1e-6), i = klemm(sz.s * q.fein, 0, q.n * q.fein), j = Math.min(Math.floor(i), q.n * q.fein - 1), f = i - j;
      const a = -(d.a[Math.min(j + 1, d.a.length - 1)] || 0) / 10 * Math.PI / 180, c = Math.cos(a), s = Math.sin(a);          // (the piece lies still: the bit goes round it by the angle the axis has turned)
      const { r, v, o } = achsen(), [fx, fy] = linse(), na = Math.max(.5, k.weit * .02), fe = k.weit * 4 + 900, auge = [0, 1, 2].map(n => k.ziel[n] - v[n] * k.weit), tief = n => -(n[0] * auge[0] + n[1] * auge[1] + n[2] * auge[2]), zr = [...r, tief(r)], zo = [...o, tief(o)], zv = [...v, tief(v)], A = (fe + na) / (fe - na), B = -2 * fe * na / (fe - na), M = new Float32Array(16);
      for (let n = 0; n < 4; n++) { M[n * 4] = fx * zr[n]; M[n * 4 + 1] = fy * zo[n]; M[n * 4 + 2] = A * zv[n] + (n === 3 ? B : 0); M[n * 4 + 3] = zv[n]; }
      gl.viewport(0, 0, W, HO); gl.clearColor(...g, 1); gl.clear(gl.COLOR_BUFFER_BIT | gl.DEPTH_BUFFER_BIT);
      // turned like on the mill: the room stands still, the piece turns. For the piece's own eyes the camera goes the other way
      const rund = q.art === 'rund', dr = rund && sz.dreht ? -a : 0, dc = Math.cos(dr), ds = Math.sin(dr), D = new Float32Array([1, 0, 0, 0, 0, dc, ds, 0, 0, -ds, dc, 0, 0, 0, 0, 1]), zur = p => [p[0], p[1] * dc + p[2] * ds, -p[1] * ds + p[2] * dc], mal = (X, Y) => { const Z = new Float32Array(16); for (let n = 0; n < 4; n++) for (let m = 0; m < 4; m++) { let x = 0; for (let l = 0; l < 4; l++) x += X[l * 4 + m] * Y[n * 4 + l]; Z[n * 4 + m] = x; } return Z; };
      gl.useProgram(HAUPT.p); const U = HAUPT.u, alt = rgb(st[1]), neu = rgb(st[2]);
      if (rund) {
        gl.uniform1i(U.W, 0); gl.uniform1i(U.K, 1); gl.uniform1i(U.K2, 2); gl.uniform1f(U.ME, st[3]); gl.uniform3i(U.G, q.nx * 8, q.ny * 8, q.nz * 8); gl.uniform4f(U.P, q.x0, q.y0, q.z0, q.v); gl.uniform3f(U.E, ...zur(auge)); const zR = zur(r), zO = zur(o), zV = zur(v); gl.uniformMatrix3fv(U.R, false, [...zR.map(x => x / fx), ...zO.map(x => x / fy), ...zV]);
        gl.uniformMatrix3fv(U.D, false, [1, 0, 0, 0, dc, ds, 0, -ds, dc]); gl.uniformMatrix4fv(U.M, false, mal(M, D)); gl.uniform1ui(U.S, stufe); gl.uniform1ui(U.N, q.n); gl.uniform3f(U.C, ...alt); gl.uniform3f(U.F, ...neu); gl.uniform1f(U.L, sz.guete > .45 ? 1 : 0); gl.drawArrays(gl.TRIANGLES, 0, 3);
      } else {
        const z = geh(d, stufe); if (z) { const [y0, y1] = z, teil = [y0 * q.nx, y1 * q.nx]; gl.activeTexture(gl.TEXTURE0); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, y0, q.nx, y1 - y0, gl.RED_INTEGER, gl.SHORT, d.h.subarray(...teil)); gl.activeTexture(gl.TEXTURE1); gl.texSubImage2D(gl.TEXTURE_2D, 0, 0, y0, q.nx, y1 - y0, gl.RED_INTEGER, gl.UNSIGNED_SHORT, d.q.subarray(...teil)); }
        gl.uniform1i(U.H, 0); gl.uniform1i(U.Q, 1); gl.uniform1i(U.B, 2); gl.uniform2i(U.G, q.nx, q.ny); gl.uniform4f(U.P, q.res, q.L, q.B, q.T); gl.uniformMatrix4fv(U.M, false, M); gl.uniform3f(U.E, ...auge); gl.uniform1f(U.S, stufe); gl.uniform3f(U.C, ...alt); gl.uniform3f(U.F, ...neu); gl.uniform3f(U.U, .43, .44, .46); gl.uniform1f(U.ME, st[3]); gl.uniform1i(U.HI, 7); gl.uniform1i(U.HB, 8); gl.uniform1f(U.HA, d.hi ? 1 : 0); if (d.hi) { const hf = new Float32Array(21); q.harz.slice(0, 7).forEach((x, i) => hf.set(rgb(x), i * 3)); gl.uniform3fv(U['HF[0]'], hf); }
        gl.bindBuffer(gl.ARRAY_BUFFER, iB); gl.enableVertexAttribArray(0); gl.vertexAttribPointer(0, 1, gl.FLOAT, false, 0, 0); const z2 = sz.guete < 1 ? Math.max(2, Math.ceil(Math.sqrt(q.nx * q.ny / 3e5))) : 1; gl.uniform1i(U.Z, z2); gl.uniform1i(U.HR, 3); gl.uniform3f(U.PR, ...(q.rand ? [q.rand.res, ...q.ausschnitt] : [0, 0, 0])); gl.uniform3f(U.SB, ...(q.strahl ? [q.strahl.x, q.strahl.y, q.strahl.res] : [0, 0, q.res])); gl.uniform4f(U.X, 1, 1, -1, -1); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 2 * (Math.ceil((q.nx + 1) / z2) + 1), Math.ceil((q.ny + 1) / z2));
        gl.uniform1f(U.HA, 0); if (q.rand) {          // the board round it: the same drawing with its own heights, moved to where it lies; the fine part is left out of it
          const g2 = q.rand, [ox, oy] = q.ausschnitt, V = new Float32Array(M); for (let n = 0; n < 4; n++) V[12 + n] = M[12 + n] - M[n] * ox - M[4 + n] * oy;
          gl.uniform1i(U.H, 3); gl.uniform1i(U.Q, 4); gl.uniform1i(U.B, 4); gl.uniform2i(U.G, g2.nx, g2.ny); gl.uniform4f(U.P, g2.res, g2.L, g2.B, q.T); gl.uniformMatrix4fv(U.M, false, V); gl.uniform3f(U.E, auge[0] + ox, auge[1] + oy, auge[2]); gl.uniform3f(U.PR, 0, 0, 0); gl.uniform3f(U.SB, 0, 0, g2.res); gl.uniform4f(U.X, ox + .5, oy + .5, ox + q.L - .5, oy + q.B - .5);          // (half a millimetre of both, or a line of light shows between them)
           gl.uniform1i(U.Z, 1);
          gl.bindBuffer(gl.ARRAY_BUFFER, iR); gl.vertexAttribPointer(0, 1, gl.FLOAT, false, 0, 0); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 2 * (g2.nx + 2), g2.ny + 1);
        }
        if (q.unten && auge[2] < -q.T * .5) {          // seen from below: the side that lies on the table, drawn as a board of its own that is turned over the long edge
          const u2 = q.unten, V = new Float32Array(16); for (let n = 0; n < 4; n++) { V[n] = M[n]; V[4 + n] = -M[4 + n]; V[8 + n] = -M[8 + n]; V[12 + n] = M[12 + n] + M[n] * u2.dx + M[4 + n] * u2.dy - M[8 + n] * q.T; }
          gl.uniform1i(U.H, 5); gl.uniform1i(U.Q, 6); gl.uniform1i(U.B, 6); gl.uniform2i(U.G, u2.nx, u2.ny); gl.uniform4f(U.P, u2.res, u2.L, u2.B, q.T - .02); gl.uniformMatrix4fv(U.M, false, V); gl.uniform3f(U.E, auge[0] - u2.dx, u2.dy - auge[1], -q.T - auge[2]); gl.uniform1f(U.S, 0); gl.uniform3f(U.PR, 0, 0, 0); gl.uniform3f(U.SB, 0, 0, u2.res); gl.uniform4f(U.X, 1, 1, -1, -1); gl.uniform1i(U.Z, 1);
          gl.bindBuffer(gl.ARRAY_BUFFER, iU); gl.vertexAttribPointer(0, 1, gl.FLOAT, false, 0, 0); gl.drawArraysInstanced(gl.TRIANGLE_STRIP, 0, 2 * (u2.nx + 2), u2.ny + 1);
        } gl.disableVertexAttribArray(0);
      }
      letzte = M; stabOben = null;
      const koerper = (b, X, A2) => { gl.uniformMatrix4fv(KOERPER.u.D, false, X); gl.uniform1f(KOERPER.u.A, A2); gl.bindBuffer(gl.ARRAY_BUFFER, b.v); for (let n = 0; n < 3; n++) { gl.enableVertexAttribArray(n); gl.vertexAttribPointer(n, 3, gl.FLOAT, false, 36, n * 12); } gl.drawArrays(gl.TRIANGLES, 0, b.n); for (let n = 0; n < 3; n++) gl.disableVertexAttribArray(n); }, EINS = new Float32Array([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]);
      gl.useProgram(KOERPER.p); gl.uniformMatrix4fv(KOERPER.u.M, false, M); gl.uniform3f(KOERPER.u.E, ...auge); gl.uniformMatrix3fv(KOERPER.u.Z, false, [1, 0, 0, 0, 1, 0, 0, 0, 1]); if (rund || auge[2] > -q.T * .5) koerper(bBett, EINS, 1);          // (from below nothing stands before the board)
      if (sz.bit && (rund || auge[2] > -q.T * .5)) {
        const w = q.schritte.find(x => sz.s < x.bis) || q.schritte[q.schritte.length - 1], nr = q.schritte.indexOf(w); if (nr !== stab && w) { if (bBit) gl.deleteBuffer(bBit.v); bBit = werkzeug(w); if (!bBit.n) { gl.bindBuffer(gl.ARRAY_BUFFER, bBit.v); bBit.n = gl.getBufferParameter(gl.ARRAY_BUFFER, gl.BUFFER_SIZE) / 36; } stab = nr; }
        if (bBit) { const p = ['x', 'y', 'z'].map(n => (d[n][j] + (d[n][j + 1] - d[n][j]) * f) / 100), dreh = rund && !sz.dreht, cc = dreh ? c : 1, ss = dreh ? s : 0, oz = p[2] + (bBit.hoch || 30); stabOben = { w, p: [p[0], p[1] * cc - oz * ss, p[1] * ss + oz * cc] }; koerper(bBit, new Float32Array([1, 0, 0, 0, 0, cc, ss, 0, 0, -ss, cc, 0, p[0], p[1] * cc - p[2] * ss, p[1] * ss + p[2] * cc, 1]), 1); }
      }
    }
    const wer = () => { const x = gl.getExtension('WEBGL_debug_renderer_info'); return x ? String(gl.getParameter(x.UNMASKED_RENDERER_WEBGL)).slice(0, 60) : ''; };
    const heran = an => { box = an && nah ? nah : ganz || box; passend(); };          // (close to where it works, or the whole board)
    // where a place on the board stands in the picture, 0..1
    const punkt = (x, y, z) => { if (!letzte) return null; const c = [0, 1, 3].map(n => letzte[n] * x + letzte[4 + n] * y + letzte[8 + n] * z + letzte[12 + n]); return c[2] > 0 ? [.5 + c[0] / c[2] / 2, .5 - c[1] / c[2] / 2] : null; };
    return { k, lade, male, passend, schieb, wer, heran, punkt, stab: () => stabOben, hat: () => !!(d && d.k.unten), zwei: () => !!nah, weg() { const x = gl.getExtension('WEBGL_lose_context'); if (x) x.loseContext(); } };
  }

  // how fast this phone draws it, or why it cannot, once per page into the server's own log (as vibe-tools.js does with the page's size): the phone cannot be inspected from here
  const gesagt = new Set(), protokoll = (was, x) => { if (gesagt.has(was)) return; gesagt.add(was); fetch('/werkstatt/stand?was=mass&d=' + enc(JSON.stringify({ '3d': was, ...x, ua: navigator.userAgent.slice(0, 120) }))).catch(() => {}); };
  // ---------------------------------------------------------------- the card
  let eine = null;          // (a phone gives a page only a few drawing places: one card at a time is alive, the others show their picture)
  // reihe: [{mappe, datei, name, min, farbe, z}] the jobs of a piece as one long time: the slider goes through all of them, a strip below says which is which, a tap on it goes there (ganz)
  function karte(o) {
    const reihe = o.reihe || null, las = reihe && reihe.reduce((l, x) => [...l, l[l.length - 1] + x.min], [0]), ges = reihe ? las[las.length - 1] : 0, job = () => (reihe ? reihe[ix] : o); let ix = reihe ? Math.max(0, reihe.findIndex(x => x.datei === o.datei && x.mappe === o.mappe)) : 0, ziel = null, laedt = false, will = 0;
    const huelle = el('div', 'vz-huelle'), box = el('div', 'vz'), feld = el('div', 'vz-feld'), foto = o.bild || el('img'), stand = el('div', 'vz-stand'), oben = el('div', 'vz-oben'), leiste = el('div', 'vz-leiste'), regler = el('div', 'vz-regler'), bahn = el('div', 'vz-bahn'), voll = el('i', 'vz-voll'), punkt = el('i', 'vz-jetzt'), r = el('input'), zeit = el('div', 'vz-zeit'), wer = el('span', 'vz-wer'), wann = el('b'), bJetzt = el('button', 'vz-hier', 'Jetzt');
    let cv = null, d = null, M = null, s = 0, N = 1, spielt = false, gross = null, dreht = false, lebt = true, rahmen = 0, ruhe = 0, guete = 1, vorher = 0, folgt = false, er = false, live = null, uhr1 = 0, version = '', weg = 0, holt = false, bits = [], takte = [];
    const spiel = taste('vz-spiel', 'play', 'Abspielen', () => spielen(!spielt)), bGross = taste('vz-rund', 'maximize', 'Groß', () => aufziehen()), bFoto = taste('vz-rund', 'image', 'Foto ansehen', () => window.VibeSchau(o.foto)), bNah = taste('vz-rund', 'search', 'Nah heran', () => { bNah.setAttribute('aria-pressed', String(M && nahe(bNah.getAttribute('aria-pressed') !== 'true'))); }), bDreh = taste('vz-rund', 'rotate-3d', 'Dreht sich wie auf der Fräse', () => { dreht = !dreht; bDreh.setAttribute('aria-pressed', String(dreht)); neu(); });
    r.type = 'range'; r.min = 0; r.step = 'any'; r.setAttribute('aria-label', 'Zeitpunkt im Job'); bJetzt.type = 'button'; bJetzt.onclick = () => { folgt = true; er = false; if (spielt) spielen(false); mit(); }; bDreh.setAttribute('aria-pressed', 'false');
    // over it and back: from below it shows the side that lies on the table; the words at the edges say how it lies in the machine
    const bUnten = taste('vz-rund', 'flip-vertical-2', 'Unterseite ansehen', () => { if (!M) return; const von = M.k.nick, bis = von > 0 ? -.95 : 1.02, t0 = performance.now(); bUnten.setAttribute('aria-pressed', String(bis < 0)); M.k.roll = 0; const zug = t => { if (!M) return; const p = Math.min(1, (t - t0) / 650), q = p * p * (3 - 2 * p); M.k.nick = von + (bis - von) * q; mal(p < 1 ? guete : 1); if (p < 1) requestAnimationFrame(zug); }; requestAnimationFrame(zug); });
    const orte = ['hinten', 'vorn', 'links', 'rechts'].map(n => { const e = el('span', 'vz-ort', n); e.hidden = true; return e; });
    const bWz = window.VibeFraeser.schild(() => neu()), schild = () => { const b = M && d ? M.stab() : null, p = b && M.punkt(...b.p); bWz.zeig(p && !b.w.guss ? { ...b.w.w, farbe: window.VibeFraeser.farbe(b.w) } : null, ...(p || [])); };          // (the bit's name at its nut)
    foto.classList.add('vz-foto'); foto.alt = 'Ergebnis dieses Jobs'; foto.onerror = () => { foto.hidden = true; }; if (!o.bild) foto.hidden = true; bFoto.hidden = !o.foto;
    bahn.append(voll, punkt); regler.append(bahn, r); zeit.append(wer, wann, bJetzt); const streifen = el('div', 'vz-reihe'); if (reihe) reihe.forEach((x, i) => { const b = el('button', 'z-' + x.z); b.type = 'button'; b.style.flexGrow = x.min; b.style.setProperty('--f', x.farbe); b.title = x.name; b.setAttribute('aria-label', x.name); b.onclick = () => { folgt = false; er = true; if (spielt) spielen(false); springe(i, x.z === 'offen' ? 0 : 1, true); bJetzt.hidden = live == null; }; streifen.append(b); }); leiste.append(spiel, regler, zeit, ...(reihe ? [streifen] : [])); oben.append(bNah, bUnten, bFoto, bDreh, bGross); feld.append(foto, stand, ...orte, bWz, oben); box.append(feld, leiste); huelle.append(box);
    bJetzt.hidden = punkt.hidden = bDreh.hidden = bUnten.hidden = bNah.hidden = bGross.hidden = leiste.hidden = stand.hidden = true; const nahe = an => { M.k.roll = 0; M.heran(an); neu(); return an; };

    // ---- until it is there
    const sag = (icon, text, anteil) => { stand.hidden = !text; if (!text) return; const n = [el('span', '', text)]; if (icon) { const i = bild(icon); if (icon === 'loader-circle') i.classList.add('vi-dreht'); n.unshift(i); } if (anteil != null) { const b = el('i', 'vz-anteil'), v = el('i'); v.style.width = Math.round(100 * anteil) + '%'; b.append(v); n.push(b); } stand.replaceChildren(...n); };
    // work by hand that takes nothing off the board: its own picture stands where the board was, and goes along with the slider
    let tafel_ = null;
    const handbild = an => { const j = job(), w = an && j.hand ? j.mappe + '|' + j.datei : ''; if (tafel_ && tafel_.w === w) return; if (tafel_) { tafel_.el.remove(); tafel_ = null; } box.classList.toggle('hand', !!w); if (!w) return; schluss(); d = null; const t = window.VibeTisch.schau(j.hand); tafel_ = { w, el: el('div', 'vz-hand'), setze: t.setze }; tafel_.el.append(t.el); feld.insertBefore(tafel_.el, stand); };
    const handauf = () => { handbild(true); laedt = false; d = { hand: true, k: { n: 1200, dauer: job().min * 60, schritte: [], art: 'hand' } }; N = 1200; if (ziel != null) { s = klemm(ziel, 0, 1) * N; ziel = null; } tafel_.setze(s / N); orte.forEach(e => { e.hidden = true; }); bWz.hidden = true; sag(); leiste.hidden = false; [bUnten, bNah, bDreh].forEach(b => { b.hidden = true; }); box.classList.add('da'); r.max = ges; if (reihe && ix < reihe.length - 1 && !reihe[ix + 1].hand) naechster(reihe[ix + 1]); zeigt(); if (spielt) neu(); };
    async function frag() {
      clearTimeout(uhr1); if (!lebt) return; if (job().hand) { handauf(); return; } handbild(false); let a = null; try { const x = await fetch('/werkstatt/stand?was=zeitachse&mappe=' + enc(job().mappe) + '&datei=' + enc(job().datei), { cache: 'no-store' }); a = (await x.json()).zeit; } catch { /* the next look */ } if (!lebt) return; const wo = ix;
      if (a && a.z === 'fertig') { if (a.v !== version || !d || laedt) { version = a.v; bits = a.bits || []; await zeigen(); if (wo !== ix) return; } if (a.neuer) uhr1 = setTimeout(frag, 30000); return; }          // (neuer: this one was reckoned by an older program, a better one is on its way)
      if (a && a.z === 'fehler') { sag('circle-alert', a.fehler || 'Dieser Job hat kein 3D.'); if (!a.fest) uhr1 = setTimeout(frag, 60000); return; }
      if (!d || laedt) sag('loader-circle', a && a.z === 'laeuft' ? '3D wird gerechnet' : '3D kommt gleich', a && a.z === 'laeuft' ? a.anteil : null); uhr1 = setTimeout(frag, a && a.z === 'laeuft' ? 2500 : 4000);
    }
    async function zeigen() {
      if (holt) return; holt = true; const wo = ix; if (!d || laedt) sag('loader-circle', 'Lädt 3D'); try {
        const erst = !d, x = await laden(job(), version); if (!lebt || wo !== ix) return; const vor = reihe && M && { gier: M.k.gier, nick: M.k.nick, roll: M.k.roll, v: M.k.weit / (M.k.ganz || M.k.weit) }; if (bits.length === x.k.schritte.length) x.k.schritte.forEach((q, i) => { q.w = { ...bits[i], T: bits[i].T != null ? bits[i].T : q.T }; q.dose = bits[i].farbe || q.dose; }); if (eine && eine !== ich) eine.schlaf(); eine = ich; schluss(); const c = el('canvas', 'vz-cv'); feld.insertBefore(c, stand); cv = c;
        c.addEventListener('webglcontextlost', e => { e.preventDefault(); if (cv === c && M) schlafen(); });          // (the phone took the drawing place away while the app was asleep)
        M = maler(c, x.k.art !== 'rund'); if (!M) throw Error('Dieser Browser kann kein 3D zeigen.'); M.lade(x); if (x.w) { x.w = x.karte = x.grob = null; lager.clear(); }          // (the cubes lie on the graphics card now: a phone need not hold them twice. Asked for again they come from its own store)
        bUnten.hidden = !M.hat(); bNah.hidden = !M.zwei(); if (M.zwei() && bNah.getAttribute('aria-pressed') === 'true') M.heran(true);          // (a small job on a big board is finer where it works: one tap goes there)
        d = x; N = x.k.n; r.max = reihe ? ges : N; M.passend(); if (vor) { M.k.gier = vor.gier; M.k.nick = vor.nick; M.k.roll = vor.roll; M.k.weit = M.k.ganz * vor.v; } laedt = false; if (ziel != null) { s = klemm(ziel, 0, 1) * N; ziel = null; } else if (erst && !s) { folgt = live != null && dran(); s = folgt ? hier() : N; }
        bahn.querySelectorAll('.vz-fuge').forEach(f => f.remove()); (reihe ? las.slice(1, -1).map(v => v / ges) : x.k.schritte.slice(1).map(q => q.von / N)).forEach(v => { const f = el('i', 'vz-fuge'); f.style.left = 100 * v + '%'; bahn.append(f); }); if (reihe && ix < reihe.length - 1) naechster(reihe[ix + 1]); bDreh.hidden = x.k.art !== 'rund'; bGross.hidden = !!gross; leiste.hidden = false; sag(); mal(1); box.classList.add('da'); mit();
      } catch (e) { schluss(); console.error(e); const netz = e instanceof TypeError && /fetch|network|load failed/i.test(e.message), kurz = /^[A-ZÄÖÜ][^\n]{5,80}\.$/.test(e.message); if (!netz) protokoll('fehler', { fehler: String(e.message).slice(0, 300) }); sag('circle-alert', netz ? 'Keine Verbindung' : kurz ? e.message : 'Dieses Gerät kann das 3D nicht zeigen.'); if (netz) uhr1 = setTimeout(frag, 5000); } finally { holt = false; if (lebt && wo !== ix) frag(); }
    }
    // ---- the jobs of a piece one after the other: the next one is fetched while this one is on, so that it goes on without a stop
    const naechster = async x => { try { const a = (await (await fetch('/werkstatt/stand?was=zeitachse&mappe=' + enc(x.mappe) + '&datei=' + enc(x.datei), { cache: 'no-store' })).json()).zeit; if (lebt && a && a.z === 'fertig') await laden(x, a.v); } catch { /* then it comes when it is its turn */ } };
    const dran = () => !reihe || !!live && reihe[ix].datei === live.datei && reihe[ix].mappe === live.mappe, wo = () => (reihe ? las[ix] + reihe[ix].min * (ziel != null ? ziel : s / N) : s);
    function springe(i, anteil, sofort) { if (i !== ix) { ix = i; laedt = true; version = ''; } ziel = anteil; clearTimeout(will); clearTimeout(uhr1); will = setTimeout(frag, sofort ? 0 : 160); zeigt(); }
    function hin(v) { let i = 0; while (i < reihe.length - 1 && v >= las[i + 1]) i++; const a = klemm((v - las[i]) / reihe[i].min, 0, 1); if (i === ix && !laedt && d) { s = a * N; neu(); } else springe(i, a); }
    // ---- drawing: coarser while something moves, as sharp as this device keeps up with; quite sharp as soon as it rests
    function mal(g) {
      if (d && d.hand) { if (tafel_) tafel_.setze(s / N); orte.forEach(e => { e.hidden = true; }); bWz.hidden = true; zeigt(); return; } if (M && d) M.male({ s, bit: s > 0 && s < N, dreht, guete: g }); schild(); zeigt(); const q = d && d.k, zeig = !!(M && q && q.art !== 'rund' && (gross || M.k.nick < 0)); if (!zeig) { orte.forEach(e => { e.hidden = true; }); return; }
      const g2 = q.rand, x0 = g2 ? -q.ausschnitt[0] : 0, y0 = g2 ? -q.ausschnitt[1] : 0, L = g2 ? g2.L : q.L, B = g2 ? g2.B : q.B, u = Math.max(9, L * .045), z = -q.T; [[x0 + L / 2, y0 + B + u], [x0 + L / 2, y0 - u], [x0 - u, y0 + B / 2], [x0 + L + u, y0 + B / 2]].forEach(([x, y], i) => { const p = M.punkt(x, y, z), e = orte[i]; e.hidden = !p || p[0] < .02 || p[0] > .98 || p[1] < .02 || p[1] > .98; if (!e.hidden) { e.style.left = 100 * p[0] + '%'; e.style.top = 100 * p[1] + '%'; } });
    }
    function neu() { if (!rahmen && lebt) rahmen = requestAnimationFrame(einmal); }
    function einmal(t) {
      rahmen = 0; if (!lebt || !d || !M && !d.hand) return; const dt = t - vorher; vorher = t;
      if (dt < 120 && !d.hand) { takte.push(dt); if (takte.length === 60) protokoll('tempo-' + d.k.art, { ms: Math.round(takte.sort((a, b) => a - b)[30] * 10) / 10, schaerfe: Math.round(guete * 100) / 100, feld: [cv.width, cv.height], grafik: M.wer() }); if (dt > 34) guete = Math.max(.3, guete * .86); else if (dt < 19) guete = Math.min(1, guete * 1.04); }
      if (spielt) { if (laedt) { neu(); return; } s += N * Math.min(dt, 100) / 1000 / (reihe ? klemm(3 + d.k.dauer / 2500, 3, 12) : klemm(14 + d.k.dauer / 1500, 16, 40)); if (s >= N) { s = N; if (reihe && ix < reihe.length - 1) springe(ix + 1, 0, true); else spielen(false); } }          // (the whole job in 16 to 40 seconds)
      mal(guete); clearTimeout(ruhe); if (spielt) neu(); else ruhe = setTimeout(() => { if (lebt && !spielt) mal(1); }, 140);
    }
    function spielen(an) { spielt = an; if (an) { folgt = false; er = true; if (s >= N - .5) { if (reihe && ix === reihe.length - 1 && !laedt) springe(0, 0, true); else if (!reihe) s = 0; } vorher = performance.now(); } spiel.replaceChildren(bild(an ? 'pause' : 'play')); spiel.title = an ? 'Anhalten' : 'Abspielen'; spiel.setAttribute('aria-label', spiel.title); bJetzt.hidden = live == null || folgt; neu(); }
    function zeigt() {
      if (!d) return; if (reihe) { const v = wo(), x = reihe[ix], t = uhr(60 * v) + ' von ' + uhr(60 * ges); voll.style.width = 100 * v / ges + '%'; if (Math.abs(+r.value - v) > ges / 5000) r.value = v; if (wann.textContent !== t) { wann.textContent = t; r.setAttribute('aria-valuetext', x.name + ', ' + t); } if (wer.textContent !== x.name) { wer.textContent = x.name; streifen.querySelectorAll('button').forEach((b, i) => b.setAttribute('aria-pressed', String(i === ix))); } return; }
      voll.style.width = 100 * s / N + '%'; if (+r.value !== s) r.value = s; const st = d.k.schritte, w = st.find(x => s < x.bis) || st[st.length - 1], ende = s >= N - .01, text = ende ? uhr(d.k.dauer) : uhr(d.k.dauer * s / N) + ' von ' + uhr(d.k.dauer); if (wann.textContent !== text) { wann.textContent = text; r.setAttribute('aria-valuetext', text); }
      const t = s <= 0 ? 'Vorher' : ende ? (d.k.haengt ? 'Danach, hängt noch fest' : 'Ergebnis') : folgt ? 'So weit ist die Fräse' : '', b = !t && st.length > 1 && w ? st.indexOf(w) : -1, was = t + '|' + b; if (wer.dataset.was !== was) { wer.dataset.was = was; if (b < 0) wer.textContent = t; else wer.replaceChildren(w.w ? window.VibeFraeser(w.w, { wort: true }) : w.name); }
    }
    r.oninput = () => { folgt = false; er = true; const v = +r.value; if (spielt) spielen(false); if (reihe) hin(v); else { s = v; neu(); } bJetzt.hidden = live == null; };
    // ---- where the running job is. vibemill's clock stands still for every change of the bit, this one does not
    // (a bit put in before the first move is not in the list: then the 3D view ran a minute and a half ahead. The length of both clocks shows how many there are)
    const hier = () => { let t = live.t + (live.geht ? (Date.now() - live.da) / 1000 : 0); const roh = t, p = d.k.pausen || [], davor = d.k.pause && live.dauer ? Math.max(0, Math.round((live.dauer - d.k.dauer) / d.k.pause) - p.length) : 0; [...Array(davor).fill(0), ...p].forEach(x => { if (roh > x) t -= Math.min(d.k.pause || 0, roh - x); }); return klemm(N * t / d.k.dauer, 0, N - .02); };
    function mit() {
      if (reihe) { if (!lebt) return; const i = live ? reihe.findIndex(x => x.datei === live.datei && x.mappe === live.mappe) : -1; bJetzt.hidden = i < 0 || folgt; punkt.hidden = i < 0; if (i < 0) { folgt = false; return; } const a = i === ix && d && !laedt ? hier() / N : klemm(live.t / (live.dauer || 60 * reihe[i].min), 0, 1); punkt.style.left = 100 * (las[i] + reihe[i].min * a) / ges + '%'; if (folgt && !spielt && d) { if (i !== ix) springe(i, a, true); else if (!laedt && Math.abs(a * N - s) > .001) { s = a * N; neu(); } } return; }
      if (!d || !lebt) return; bJetzt.hidden = live == null || folgt; punkt.hidden = live == null; if (live == null) { if (folgt) { folgt = false; s = N; neu(); } return; } const h = hier(); punkt.style.left = 100 * h / N + '%'; if (folgt && !spielt && Math.abs(h - s) > .001) { s = h; neu(); } }
    const takt = setInterval(() => { if (!box.isConnected) { if (++weg > 2) ende(); return; } weg = 0; if (document.hidden) return; if (!M && !(d && d.hand) && version && !eine && !holt) zeigen(); else if (live) mit(); }, 1500);
    // ---- fingers: one turns it, two make it bigger, move it and roll it. On the page an upward stroke still scrolls the page; a tap opens it over the whole screen
    const finger = new Map(); let strich = 0, los = 0, zuletzt = 0;
    feld.onpointerdown = e => { if (e.target.closest('button') || !d) return; finger.set(e.pointerId, [e.clientX, e.clientY]); if (finger.size === 1) { strich = 0; los = performance.now(); } else strich = 99; try { feld.setPointerCapture(e.pointerId); } catch { /* gone already */ } };
    feld.onpointermove = e => {
      const a = finger.get(e.pointerId); if (!a || !M) return; const dx = e.clientX - a[0], dy = e.clientY - a[1], K = M.k; strich += Math.abs(dx) + Math.abs(dy);
      if (finger.size === 1) { const c = Math.cos(K.roll), q = Math.sin(K.roll), x = dx * c + dy * q, y = dy * c - dx * q; K.gier -= x * .0085; if (gross || e.pointerType === 'mouse') K.nick = klemm(K.nick + y * .0085, -1.55, 1.55); }
      else { const b = [...finger].find(([i]) => i !== e.pointerId)[1], u = [a[0] - b[0], a[1] - b[1]], v = [e.clientX - b[0], e.clientY - b[1]], l0 = Math.hypot(...u), l1 = Math.hypot(...v); if (l0 > 8 && l1 > 8) { K.weit = klemm(K.weit * l0 / l1, K.ganz * .08, K.ganz * 2.2); let w = Math.atan2(v[1], v[0]) - Math.atan2(u[1], u[0]); if (w > Math.PI) w -= 2 * Math.PI; if (w < -Math.PI) w += 2 * Math.PI; K.roll += w; } M.schieb(dx / 2, dy / 2); }
      finger.set(e.pointerId, [e.clientX, e.clientY]); neu();
    };
    const frei = (e, ab) => { if (!finger.delete(e.pointerId) || ab || finger.size) return; const t = performance.now(); if (strich < 9 && t - los < 450) { if (!gross) aufziehen(); else if (t - zuletzt < 350) { M.k.roll = 0; M.passend(); neu(); } zuletzt = t; } };
    feld.onpointerup = e => frei(e); feld.onpointercancel = e => frei(e, true); feld.addEventListener('wheel', e => { if (!gross || !M) return; e.preventDefault(); M.k.weit = klemm(M.k.weit * Math.exp(e.deltaY * .0012), M.k.ganz * .08, M.k.ganz * 2.2); neu(); }, { passive: false });
    // ---- the whole screen: the same card, lifted out of the page and put back
    function aufziehen() {
      if (gross || !d && !reihe) return; const l = el('section', 'vz-gross'), k = el('header', 'vz-kopf'); l.setAttribute('role', 'dialog'); l.setAttribute('aria-label', o.name || 'Fräsjob'); huelle.style.minHeight = huelle.offsetHeight + 'px'; k.append(taste('wk-zu', 'chevron-left', 'Zurück', () => gross && gross()), el('b', '', o.name || '')); l.append(k, box); document.body.append(l); bGross.hidden = true;
      gross = o.schicht(() => { gross = null; bGross.hidden = !d; huelle.append(box); huelle.style.minHeight = ''; l.remove(); if (reihe) ende(); });
    }
    const mass = new ResizeObserver(() => { if (!M) return; const K = M.k, v = K.weit / (K.ganz || K.weit), z = [...K.ziel]; M.passend(); if (Math.abs(v - 1) > .01) { K.weit = K.ganz * v; K.ziel = z; } neu(); }); mass.observe(feld);
    function schluss() { const m = M, c = cv; M = cv = null; if (m) m.weg(); if (c) c.remove(); }
    function schlafen() { schluss(); d = null; spielt = false; spiel.replaceChildren(bild('play')); leiste.hidden = bGross.hidden = bDreh.hidden = bUnten.hidden = bNah.hidden = true; orte.forEach(e => { e.hidden = true; }); bWz.hidden = true; box.classList.remove('da'); if (eine === ich) eine = null; }          // (woken by takt, as soon as no other one is alive)
    function ende() { if (!lebt) return; lebt = false; clearInterval(takt); clearTimeout(uhr1); clearTimeout(ruhe); cancelAnimationFrame(rahmen); mass.disconnect(); schluss(); d = null; if (eine === ich) eine = null; }
    const ich = { schlaf: schlafen };
    // (the page is there before the mill cuts: it shows how the piece will look, and as soon as the job runs it follows along, unless the user has moved the slider manually. It used to stay at the end, so the job looked done even though it had just started)
    huelle.jetzt = (t, geht, dauer, wessen) => { if (t == null) er = false; else if (!live && !er) folgt = true; live = t == null ? null : { t, geht: geht !== false, dauer: dauer || 0, da: Date.now(), ...(wessen || {}) }; mit(); }; huelle.ende = ende; huelle.auf = aufziehen; frag(); return huelle;
  }
  // all jobs of a piece as one, over the whole screen: where the mill is, what is done, what is still to come
  async function ganz(o) {
    const hol = async () => (await (await fetch('/werkstatt/stand?was=ganzstueck&mappe=' + enc(o.mappe) + (o.projekt ? '&projekt=' + enc(o.projekt) : ''), { cache: 'no-store' })).json()).ganz; let g; try { g = await hol(); } catch { g = null; }
    if (!g || !g.jobs.length) return false; const li = g.live && g.jobs.find(x => x.datei === g.live.datei && x.mappe === g.live.mappe), fertig = g.jobs.filter(x => x.z === 'fertig'), start = li || fertig[fertig.length - 1] || g.jobs[0];
    const k = karte({ mappe: start.mappe, datei: start.datei, name: (o.projekt && o.name) || g.titel || o.name || 'Ganzes Werkstück', foto: null, schicht: o.schicht, bild: '', reihe: g.jobs }), sag = l => k.jetzt(l ? l.t : null, l && l.geht, l && l.dauer, l && { mappe: l.mappe, datei: l.datei }); k.hidden = true; document.body.append(k); k.auf(); sag(g.live);
    const uhr2 = setInterval(async () => { if (!document.querySelector('.vz-gross')) { clearInterval(uhr2); k.remove(); return; } if (document.hidden) return; try { const n = await hol(); if (n) sag(n.live); } catch { /* the next look */ } }, 5000); return true;
  }
  window.VibeZeit = { karte, ganz };
})();

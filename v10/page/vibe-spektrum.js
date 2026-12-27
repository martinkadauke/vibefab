// vibe-spektrum.js — choosing a colour by looking at it: a field from white over the pure colour down to black, and every hue below it. The phone's own picker hides that two taps deep, and looks different on every device.
//   VibeSpektrum(hex, fn)      -> { el, setz(hex) }   fn(hex) while the finger moves; without a hex nothing is chosen yet and no knob stands in the field
//   VibeSpektrum.wort(hex)     -> what one would call it: Dunkelgrün
// Beside the hues a camera and a picture: the colour out of a photo. It is read here on the phone, no photo leaves it: first the
// colour that fills most of the middle, and with a tap on the photo the one touched.
//   VibeSpektrum.foto(nimm, weg) -> { el, zeig(file) }   that photo alone, for a page that asks for it first (vibe-spule.js): nimm(hex, tapped), weg() when the user takes it away · VibeSpektrum(hex, fn, true): without the two
(() => {
  'use strict';
  const el = (t, c) => { const n = document.createElement(t); if (c) n.className = c; return n; }, eng = x => Math.max(0, Math.min(1, x));
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-spektrum.css'; document.head.append(css);
  const rgb = h => [1, 3, 5].map(i => parseInt(h.slice(i, i + 2), 16)), hex = l => '#' + l.map(x => Math.round(Math.max(0, Math.min(255, x))).toString(16).padStart(2, '0')).join('');
  function hsv(c) { const [r, g, b] = rgb(c).map(x => x / 255), M = Math.max(r, g, b), d = M - Math.min(r, g, b), t = !d ? 0 : M === r ? ((g - b) / d + 6) % 6 : M === g ? (b - r) / d + 2 : (r - g) / d + 4; return [t * 60, M ? d / M : 0, M]; }
  function von(h, s, v) { const f = n => { const k = (n + h / 60) % 6; return 255 * (v - v * s * Math.max(0, Math.min(k, 4 - k, 1))); }; return hex([f(5), f(3), f(1)]); }

  // how a colour looks: lightness, strength, hue (CIELAB). By that it gets its name, never by the plain numbers: a pale olive had been "Grau" by those. What has a hue one can see is never called a grey
  const lin = x => ((x /= 255) <= .04045 ? x / 12.92 : ((x + .055) / 1.055) ** 2.4), ent = x => 255 * (x <= .0031308 ? 12.92 * x : 1.055 * x ** (1 / 2.4) - .055);
  function lch(l) { const [r, g, b] = l.map(lin), q = t => (t > .008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116), x = q((.4124 * r + .3576 * g + .1805 * b) / .95047), y = q(.2126 * r + .7152 * g + .0722 * b), z = q((.0193 * r + .1192 * g + .9505 * b) / 1.08883), u = 500 * (x - y), v = 200 * (y - z); return { l: 116 * y - 16, c: Math.hypot(u, v), h: Math.atan2(v, u) }; }
  const GRAU = { Schwarz: '#111111', Anthrazit: '#33373b', Dunkelgrau: '#4f5458', Grau: '#8a8f94', Hellgrau: '#c6cacd', Weiß: '#ffffff' };
  const BUNT = { Rot: '#d32222', Dunkelrot: '#7a1717', Rosa: '#f3a6c0', Pink: '#e6338a', Orange: '#ee7a1c', Gelb: '#f6cd1f', Hellgelb: '#f7ea8e', Olivgrün: '#87935a', Armeegrün: '#565f35', Salbeigrün: '#a5b594', Hellgrün: '#8fd34f', Grün: '#36a04a', Dunkelgrün: '#1c5631', Mint: '#a5e2c7', Türkis: '#1fb8b0', Petrol: '#17606b', Hellblau: '#8ec8f2', Graublau: '#6f8aa3',
    Blau: '#2a62dc', Dunkelblau: '#182a63', Lila: '#6f3fa8', Flieder: '#bb9fe0', Dunkellila: '#3b1d5e', Braun: '#8a5a2c', Dunkelbraun: '#472d1a', Khaki: '#b3a57a', Beige: '#e4caa2', Creme: '#f6eed9', Gold: '#c9a227', Kupfer: '#b5693a' };
  const TAFEL = [GRAU, BUNT].map(o => Object.entries(o).map(([n, h]) => [n, lch(rgb(h))]));
  const fern = (a, b) => { const m = (a.c + b.c) / 2, h = 2 * Math.sqrt(a.c * b.c) * Math.sin((a.h - b.h) / 2); return ((a.l - b.l) / 1.7) ** 2 + ((a.c - b.c) / (1 + .045 * m)) ** 2 + (h / (1 + .015 * m)) ** 2; };          // (how different two colours look)
  const wort = c => { if (!/^#[0-9a-f]{6}$/i.test(c || '')) return ''; const x = lch(rgb(c)), grau = x.l < 9 || x.c < (x.l > 96 ? 7 : x.l > 88 ? 5 : 9); return (grau ? TAFEL[0] : TAFEL[1]).map(([n, y]) => [fern(x, y), n]).reduce((a, q) => (q[0] < a[0] ? q : a))[1]; };

  // the light in a photo: a lamp makes white paper yellow, a phone that has guessed wrong makes it pink, and every colour with it. What is all but grey there tells how much -> a factor for red, green, blue
  function licht(p) {
    const g = p.filter(q => q.f.c < 14 && q.f.l > 45 && q.f.l < 97); if (g.length < .04 * p.length) return [1, 1, 1];
    const m = [0, 1, 2].map(n => g.map(q => lin(q.r[n])).sort((a, b) => a - b)[g.length >> 1]), y = .2126 * m[0] + .7152 * m[1] + .0722 * m[2]; return m.map(v => Math.max(.8, Math.min(1.25, 1 + .8 * (y / v - 1))));
  }
  const weiss = (r, w) => r.map((x, n) => Math.min(255, ent(lin(x) * w[n])));
  // the colour that fills most of the middle of a photo, as it is in plain light -> { hex, ort: [x, y] where it is seen best, w: the light }. Light and shade of one colour count together; a table or a wall behind it
  // counts less than something with a colour. Of that one the middle, neither the shine nor the shadow
  function haupt(d, b, h) {
    const s = Math.max(1, Math.round(Math.max(b, h) / 160)), p = [], je = new Map(), mitte = (l, f) => l.map(f).sort((x, y) => x - y)[l.length >> 1];
    for (let j = s >> 1; j < h; j += s) for (let i = s >> 1; i < b; i += s) { const o = 4 * (j * b + i), r = [d[o], d[o + 1], d[o + 2]], u = 2 * i / b - 1, v = 2 * j / h - 1; p.push({ i, j, r, f: lch(r), e: u * u + v * v }); }
    const w = licht(p); p.forEach(q => { q.r = weiss(q.r, w); q.f = lch(q.r); const bunt = q.f.c > 12 && q.f.l > 12, k = bunt ? 'f' + (Math.round(q.f.h * 9 / Math.PI) + 18) % 18 : 'g' + Math.floor(q.f.l / 20.1), e = je.get(k) || { g: 0, l: [] }; e.g += Math.exp(-3.5 * q.e) * (bunt ? 1 + q.f.c / 60 : 1); e.l.push(q); je.set(k, e); });
    const nb = k => (k[0] === 'f' ? 0 : [-1, 1].reduce((n, x) => n + ((je.get('g' + (+k.slice(1) + x)) || {}).g || 0), 0)), sieger = [...je].map(([k, e]) => [e.g + .7 * nb(k), k]).reduce((a, q) => (q[0] > a[0] ? q : a))[1], grau = sieger[0] === 'g', heller = grau && je.get('g' + (+sieger.slice(1) + 1)), l = je.get(sieger).l.concat(heller && heller.g > .25 * je.get(sieger).g ? heller.l : []),          // (white in its own shade is one thing, not four greys)
      hell = l.map(q => q.f.l).sort((x, y) => x - y), unten = hell[Math.floor(hell.length * (grau ? .5 : .2))], oben = hell[Math.floor(hell.length * (grau ? .95 : .65))], in1 = l.filter(q => q.f.l >= unten && q.f.l <= oben), satt = mitte(in1, q => q.f.c), gut = in1.filter(q => q.f.c >= satt), f = [0, 1, 2].map(n => mitte(gut, q => q.r[n])), z = lch(f);
    const ort = gut.reduce((a, q) => { const v = fern(q.f, z) + 60 * q.e; return v < a[0] ? [v, q] : a; }, [1 / 0, null])[1]; return { hex: hex(f), ort: [ort.i, ort.j], w };
  }
  // the photo with a ring on the place the colour comes from
  function foto(nimm, fort) {
    const k = el('div', 'sk-foto'), ring = el('i'), c = el('canvas'), x = c.getContext('2d', { willReadFrequently: true }), weg = el('button', 'sk-weg'), t = el('span'); let d = null, w = [1, 1, 1]; t.textContent = 'Tipp auf die Farbe'; weg.type = 'button'; weg.setAttribute('aria-label', 'Foto weg'); weg.append(window.VibeIcons.bild('x')); weg.onclick = () => { k.hidden = true; if (fort) fort(); }; k.hidden = true; k.append(c, ring, t, weg);
    const zeig = (f, px, py, er) => { ring.style.left = 100 * (px + .5) / c.width + '%'; ring.style.top = 100 * (py + .5) / c.height + '%'; ring.style.background = f; nimm(f, er); };
    const lies = (px, py, er) => {          // (the middle value of a small spot: threads shine and throw shadows)
      const r = Math.max(2, Math.round(c.width * .016)), l = [[], [], []]; for (let j = Math.max(0, py - r); j <= Math.min(c.height - 1, py + r); j++) for (let i = Math.max(0, px - r); i <= Math.min(c.width - 1, px + r); i++) { const o = 4 * (j * c.width + i); l.forEach((q, n) => q.push(d[o + n])); }
      zeig(hex(weiss(l.map(q => q.sort((a, b) => a - b)[q.length >> 1]), w)), px, py, er);
    };
    const zu = e => { const r = c.getBoundingClientRect(); lies(Math.round(eng((e.clientX - r.left) / r.width) * (c.width - 1)), Math.round(eng((e.clientY - r.top) / r.height) * (c.height - 1)), true); };
    c.addEventListener('pointerdown', e => { if (e.button) return; e.preventDefault(); try { c.setPointerCapture(e.pointerId); } catch { /* a click made by a test */ } t.hidden = true; c.onpointermove = zu; zu(e); }); ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(n => c.addEventListener(n, () => { c.onpointermove = null; }));
    return { el: k, async zeig(f) {
      let b; try { b = await createImageBitmap(f, { imageOrientation: 'from-image' }); } catch { window.VibeToast('Dieses Bild lässt sich hier nicht öffnen', 5000); return; }
      const g = Math.min(1, 720 / Math.max(b.width, b.height)); c.width = Math.max(1, Math.round(b.width * g)); c.height = Math.max(1, Math.round(b.height * g)); x.drawImage(b, 0, 0, c.width, c.height); b.close(); d = x.getImageData(0, 0, c.width, c.height).data; k.hidden = false; t.hidden = false; const m = haupt(d, c.width, c.height); w = m.w; zeig(m.hex, ...m.ort, false); k.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
    } };
  }

  function VibeSpektrum(start, fn, ohne) {
    const k = el('div', 'sk'), feld = el('div', 'sk-feld'), ton = el('div', 'sk-ton'), p = el('i'), q = el('i'); let h = 210, s = .8, v = .85, da = false;
    const f = foto(c => { setz(c); if (fn) fn(c); }), zeile = el('div', 'sk-zeile'), taste1 = (icon, name, kamera) => {
      const b = el('button', 'sk-aus'), i = el('input'); b.type = 'button'; b.setAttribute('aria-label', name); b.title = name; b.append(window.VibeIcons.bild(icon)); i.type = 'file'; i.accept = 'image/*'; i.hidden = true; if (kamera) i.setAttribute('capture', 'environment');
      i.onchange = () => { const x = i.files[0]; i.value = ''; if (x) f.zeig(x); }; b.onclick = () => i.click(); b.append(i); i.onclick = e => e.stopPropagation(); return b;
    };
    feld.append(p); ton.append(q); if (ohne) k.append(feld, ton); else { zeile.append(ton, taste1('camera', 'Farbe aus einem Foto', true), taste1('image', 'Farbe aus einem Bild')); k.append(f.el, feld, zeile); }
    [[feld, 'Helligkeit und Kraft der Farbe'], [ton, 'Farbton']].forEach(([n, t]) => { n.tabIndex = 0; n.setAttribute('role', 'slider'); n.setAttribute('aria-label', t); });
    const mal = () => {
      const c = von(h, s, v); k.style.setProperty('--sk-h', h.toFixed(1)); k.classList.toggle('ohne', !da); p.style.left = 100 * s + '%'; p.style.top = 100 * (1 - v) + '%'; p.style.background = c; q.style.left = 100 * h / 360 + '%'; q.style.background = von(h, 1, 1);
      feld.setAttribute('aria-valuenow', Math.round(100 * v)); ton.setAttribute('aria-valuemin', 0); ton.setAttribute('aria-valuemax', 360); ton.setAttribute('aria-valuenow', Math.round(h)); [feld, ton].forEach(n => n.setAttribute('aria-valuetext', da ? wort(c) : 'Noch keine Farbe'));
    };
    const neu = () => { da = true; mal(); if (fn) fn(von(h, s, v)); };
    const zieh = (n, geh) => {
      const lauf = e => { const r = n.getBoundingClientRect(); geh(eng((e.clientX - r.left) / r.width), eng((e.clientY - r.top) / r.height)); neu(); };
      n.addEventListener('pointerdown', e => { if (e.button) return; e.preventDefault(); n.focus({ preventScroll: true }); try { n.setPointerCapture(e.pointerId); } catch { /* a click made by a test */ } n.onpointermove = lauf; lauf(e); });
      ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(t => n.addEventListener(t, () => { n.onpointermove = null; }));
    };
    zieh(feld, (x, y) => { s = x; v = 1 - y; });
    zieh(ton, x => { h = Math.min(359.9, 360 * x); if (!da || s < .08 || v < .12) { s = .8; v = .85; } });          // (from black or grey a hue alone would change nothing visible)
    const taste = (n, x, y) => n.addEventListener('keydown', e => { const r = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key]; if (!r) return; e.preventDefault(); x(r); neu(); });
    taste(feld, r => { s = eng(s + r[0] * .02); v = eng(v + r[1] * .02); }); taste(ton, r => { h = (h + (r[0] + r[1]) * 4 + 360) % 360; });
    const setz = c => { da = /^#[0-9a-f]{6}$/i.test(c || ''); if (da) { const n = hsv(c); if (n[1] && n[2]) h = n[0]; s = n[1]; v = n[2]; } mal(); };
    setz(start); return { el: k, setz };
  }
  window.VibeSpektrum = Object.assign(VibeSpektrum, { wort, foto });
})();

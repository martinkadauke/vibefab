// vibe-handlaser.js — a photo or words, lasered onto a thing that lies on the mill, in vibeFab itself.
// One step after the other, one main button: the thing (Stück), what comes on it (Bild), compute and hand in (Lasern). The thing itself stays in sight above it all the time.
// Every change is saved at once and can be taken back; back goes to the step before.
//   VibeHandlaser.auf()            every order, a new one, the laser tests
//   VibeHandlaser.auftrag(id)      one order
//   VibeHandlaser.RASTER           the maths of the raster: vibemill's own (its app.js), so that the same order gives the same bytes; vibe/test/handy/handlaser.mjs compares both
// vibemill computes, checks and hands in (werkstatt_handlaser.py passes on). What is computed is a piece under "CNC-Aufträge" and goes on there (VibeFraesjob).
// The pictures are private: they are only in this page and in vibemill. Nothing is kept in the browser, nothing written to the console.
(() => {
  'use strict';
  let W = null, L = null, A = null, T = null, WAHL = null;          // the list · the open order · the laser test · what there is to choose from
  const el = (...a) => W.el(...a), bild = (...a) => W.bild(...a), tu = (was, mehr) => W.tu('handlaser', was, mehr), enc = encodeURIComponent, RAD = Math.PI / 180;
  const komma = x => (x == null || Number.isNaN(x) ? '' : String(Math.round(x * 100) / 100).replace('.', ',')), eng = (x, a, b) => Math.min(b, Math.max(a, x)), dreht = () => bild('loader-circle', 'vi-dreht');
  const wartend = fn => async e => { const b = e.currentTarget; if (b.disabled) return; b.disabled = true; try { await fn(); } finally { b.disabled = false; } };
  const gross = (icon, text, fn, c) => W.taste('wk-gross ' + (c || ''), icon, text, wartend(fn)), pause = ms => new Promise(r => setTimeout(r, ms));
  const hinweis = (icon, text, stark, fn) => { const k = W.karte('wk-hinweis' + (stark ? ' stark' : ''), bild(icon), el('span', '', text)); if (!fn) return k; const b = el('button', k.className); b.type = 'button'; b.append(...k.children, bild('chevron-right')); b.onclick = fn; return b; };

  // ================================================================ the raster. At the right the names these functions have in vibemill's app.js: same order of the same steps
  const RASTER = (() => {
    const GENERISCH = ['serif', 'sans-serif', 'monospace', 'cursive'], familie = n => (GENERISCH.includes(n) ? n : `"${n}", serif`), schrift = (t, px) => `${t.fett ? 'bold ' : ''}${px}px ${familie(t.font)}`;          // fontCss, textFont
    function mass(g, t, mmPx) {          // textMass: so big that an "H" is t.mm high
      g.font = schrift(t, 100); const h = g.measureText('H').actualBoundingBoxAscent || 70, px = (t.mm * mmPx) * 100 / h; g.font = schrift(t, px);
      return { px, breite: g.measureText(t.text || ' ').width, hoehe: t.mm * mmPx };
    }
    function kasten(g, t, r, lage, w, h) {          // textBox: its middle, width and height in a picture of w × h pixels
      const mmPx = w / r.breite_mm, [x0, y0] = lage || [0, 0]; return { ...mass(g, t, mmPx), u: (x0 + t.x - r.x0) * mmPx, v: h - (y0 + t.y - r.y0) * mmPx };
    }
    function grau(foto, e, r, lage, w, h, lege) {          // ansichtRechnen: 0 (burns) … 255, row 0 at the back. foto: { q: what is drawn, w, h: its real size }; lege: draws it itself
      const c = document.createElement('canvas'), texte = e.texte || []; c.width = w; c.height = h; const g = c.getContext('2d', { willReadFrequently: true }); g.fillStyle = '#fff'; g.fillRect(0, 0, w, h);
      if (!foto && !texte.length) return null;
      if (foto && lege) lege(g); else if (foto) {
        const a = e.ausschnitt, iw = foto.w, ih = foto.h, s = (a.ganz ? Math.min(w / iw, h / ih) : Math.max(w / iw, h / ih)) * a.zoom, vw = w / s, vh = h / s;
        const cx = vw >= iw ? iw / 2 : iw / 2 + a.x * (iw - vw) / 2, cy = vh >= ih ? ih / 2 : ih / 2 + a.y * (ih - vh) / 2;
        g.imageSmoothingEnabled = true; g.imageSmoothingQuality = 'high'; g.drawImage(foto.q, w / 2 - cx * s, h / 2 - cy * s, iw * s, ih * s);
      }
      for (const t of texte) {          // black burns, light is left out
        if (!t.text) continue; const k = kasten(g, t, r, lage, w, h); g.fillStyle = t.hell ? '#fff' : '#000'; g.textAlign = 'center'; g.textBaseline = 'alphabetic'; g.font = schrift(t, k.px); g.fillText(t.text, k.u, k.v + k.hoehe / 2);
      }
      const px = g.getImageData(0, 0, w, h).data, aus = new Uint8Array(w * h);
      for (let i = 0, j = 0; j < aus.length; i += 4, j++) { const al = px[i + 3] / 255; aus[j] = Math.round((0.299 * px[i] + 0.587 * px[i + 1] + 0.114 * px[i + 2]) * al + 255 * (1 - al)); }
      return aus;
    }
    function stufen(g, hell) {          // lutVon (= handlaser.stufen_lut): grey -> 0 (no light) … 16
      const hist = new Array(256).fill(0); g.forEach(v => hist[v]++); const perz = q => { let s = 0; for (let v = 0; v < 256; v++) { s += hist[v]; if (s >= q * g.length) return v; } return 255; };
      let lo = perz(0.01), hi = perz(0.99); if (hi - lo < 8) { lo = 0; hi = 255; } const gamma = Math.pow(0.85, hell), lut = new Uint8Array(256);
      for (let v = 0; v < 256; v++) { const x = Math.pow(Math.min(1, Math.max(0, (v - lo) / (hi - lo))), gamma); lut[v] = Math.min(16, Math.floor((1 - x) * 17)); } return lut;
    }
    function innen(e, lage, y, a) {          // handlaser._innen_x_rr: from where to where the part reaches at this height, a mm wider all round
      const X = lage[0] - a, Y = lage[1] - a, B = e.fertig[0] + 2 * a, H = e.fertig[1] + 2 * a, R = (e.eck_r || 0) + a; if (y < Y || y > Y + H) return null;
      const dy = Math.max(Y + R - y, y - (Y + H - R), 0); if (dy > R) return null; const dx = R - Math.sqrt(Math.max(0, R * R - dy * dy)); return [X + dx, X + B - dx];
    }
    function brand(g, e, r, lage, w, h) {          // what the light really does: the steps, and nothing where the part ends (handlaser.nur_im_teil)
      const lut = stufen(g, e.helligkeit), aus = g.map(v => lut[v]); if (!e.ausfraesen) return aus; const p = w === r.nx ? r.p : r.breite_mm / w, q = h === r.ny ? r.p : r.hoehe_mm / h;
      for (let j = 0; j < h; j++) { const i = innen(e, lage, r.y0 + (h - 1 - j + .5) * q, 1), z = j * w; if (!i) { aus.fill(0, z, z + w); continue; } const a = eng(Math.ceil((i[0] - r.x0) / p - .5), 0, w), b = eng(Math.floor((i[1] - r.x0) / p - .5) + 1, 0, w); aus.fill(0, z, z + a); aus.fill(0, z + b, z + w); } return aus;
    }
    function minuten(st, w, h, r, f, fein) {          // Gcode.zeit_min, out of a coarser picture: every row with its run-up at both ends, 150 mm/s², 3000 mm/min where nothing burns
      const a = 150, v = f / 60, V = 50, p = r.breite_mm / w, ue = Math.max(1, Math.ceil((v * v / (2 * a) + .5) * 2) / 2), weg = (g, v0, v1) => { const vp = Math.min(V, Math.sqrt((2 * a * g + v0 * v0 + v1 * v1) / 2)); return (vp - v0) / a + (vp - v1) / a + Math.max(0, g - (2 * vp * vp - v0 * v0 - v1 * v1) / (2 * a)) / vp; };
      let s = 0; const ende = 2 * weg(ue, 0, v) + .05;
      for (let j = 0; j < h; j++) { let von = -1, leer = 0; for (let i = 0, z = j * w; i < w; i++) { if (st[z + i]) { if (von < 0) von = i; else if (leer) s += weg(leer * p, v, v); leer = 0; s += p / v; } else if (von >= 0) leer++; } if (von >= 0) s += ende; }
      return s * (r.hoehe_mm / fein) / h / 60;
    }
    return { schrift, mass, kasten, grau, stufen, innen, brand, minuten };
  })();

  // ================================================================ pages, parts
  function seite(name, c, weg) {          // a page over the one before; back (the arrow, or Android's) takes away what lies on top
    const l = el('section', 'wk-rahmen mu hl-seite ' + c), k = el('header', 'wk-kopf'), t = el('b', '', name), leib = el('div', 'mu-leib'), zu = W.schicht(() => { l.remove(); weg(); });
    k.append(W.taste('wk-zu', 'chevron-left', '', () => history.back(), 'Zurück'), t); l.append(k, leib); document.body.append(l); return { l, k, name: t, leib, zu, alt: new Map() };
  }
  function teil(s, key, daten, bau) { const j = JSON.stringify(daten === undefined ? null : daten), a = s.alt.get(key); if (a && a[0] === j) return a[1]; const n = bau(daten); s.alt.set(key, [j, n]); return n; }          // (what did not change keeps its node, and its keyboard)
  function zeig(wo, liste) { const l = liste.flat().filter(Boolean); [...wo.children].forEach(n => { if (!l.includes(n)) n.remove(); }); l.forEach((n, i) => { if (wo.children[i] !== n) wo.insertBefore(n, wo.children[i] || null); }); }
  const einSchritt = tun => new Promise(ok => { const f = () => { clearTimeout(u); removeEventListener('popstate', f); ok(); }, u = setTimeout(f, 800); addEventListener('popstate', f); tun(); });          // (a browser makes one of two steps back at once)
  function wahl(l, an, fn, c) { const g = el('div', 'hl-wahl ' + (c || '')); l.forEach(([w, icon, t, k]) => { const b = W.taste(w === an ? 'an' : '', /^hl-/.test(icon) ? '' : icon, t, () => { if (w !== an) fn(w); }); if (/^hl-/.test(icon)) b.prepend(el('i', icon)); if (k) b.append(el('small', '', k)); b.setAttribute('aria-pressed', String(w === an)); g.append(b); }); return g; }
  function kartenzeile(links, name, klein, fn, icon) { const z = W.zeile(links, name, klein, fn ? bild(icon || 'chevron-right') : null, fn); z.classList.add('wk-karte'); return z; }
  function liste(titel, l, fn, eigen) {          // a sheet to choose from: [{ name, klein, links, an, wert, familie }]; eigen: what is not in it can be typed
    const b = W.blatt(titel), g = el('div', 'hl-liste-g'), nimm = w => { b.zu(); fn(w); };
    const mal = such => { const s = such.trim().toLowerCase(), da = l.filter(x => !s || x.name.toLowerCase().includes(s)); g.replaceChildren(...da.map(x => { const q = el('button', 'hl-opt' + (x.an ? ' an' : '')), n = el('span', '', x.name); q.type = 'button'; if (x.familie) n.style.fontFamily = x.familie; if (x.links) q.append(x.links()); q.append(n); if (x.klein) q.append(el('small', '', x.klein)); if (x.an) q.append(bild('check')); q.onclick = () => nimm(x.wert); return q; }), ...(eigen && s && !l.some(x => x.name.toLowerCase() === s) ? [(() => { const q = el('button', 'hl-opt'); q.type = 'button'; q.append(bild('plus'), el('span', '', '„' + such.trim() + '“ nehmen')); q.onclick = () => nimm(such.trim()); return q; })()] : [])); };
    if (eigen) { const i = el('input', 'hl-such'); i.placeholder = eigen; i.setAttribute('aria-label', eigen); i.maxLength = 40; i.oninput = () => mal(i.value); i.onkeydown = e => { if (e.key === 'Enter' && i.value.trim()) nimm((l.find(x => x.name.toLowerCase() === i.value.trim().toLowerCase()) || { wert: i.value.trim() }).wert); }; b.inn.append(i); } b.inn.append(g); mal('');
  }
  const HOLZ = { alu: [192, 194, 198], leder: [150, 105, 70], kork: [196, 160, 112], mdf: [188, 150, 106], sperrholz: [226, 200, 160], birke: [228, 204, 166], fichte: [236, 212, 168], kiefer: [234, 206, 160], buche: [222, 186, 146], leimholz: [236, 212, 168] }, BRAND = [46, 28, 16];          // (handlaser.FARBEN, BRAND)
  const holz = m => HOLZ[Object.keys(HOLZ).find(k => String(m || '').toLowerCase().includes(k))] || [226, 196, 152], fleck = m => { const i = el('i', 'hl-fleck'); i.style.background = `rgb(${holz(m)})`; return i; };

  // ================================================================ all orders
  function auf() {
    W = window.VibeWerkstatt; if (L) return; L = seite('Laser', 'hl-alle', () => { clearTimeout(L.uhr); L = null; if (W.frisch) W.frisch(); W.lade(); }); const w = W.leer('loader-circle', ''); w.firstChild.classList.add('vi-dreht'); L.leib.append(w); ladeListe();
  }
  async function ladeListe() {
    const l = L; if (!l) return; clearTimeout(l.uhr); const d = await W.hol('handlaser'); if (L !== l) return;
    if (!d.laser) { if (!l.d) l.leib.replaceChildren(W.leer('wifi-off', d.fehler || 'Nicht erreichbar', '', W.taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => ladeListe()))); else l.uhr = setTimeout(ladeListe, 4000); return; }
    l.d = d.laser; WAHL = d.wahl; malListe(); if (!A && l.d.auftraege.some(a => a.z === 'rechnet')) l.uhr = setTimeout(ladeListe, 3000);
  }
  const STAND = { bereit: ['circle-check', 'gut', 'Bereit'], rechnet: ['loader-circle', 'vi-dreht an', 'Rechnet'], neu: ['refresh-cw', '', 'Geändert, neu rechnen'], fehler: ['triangle-alert', 'warn', 'Rechnen ging nicht'], motiv: ['image', '', 'Noch kein Bild'], offen: ['circle', '', 'Noch nicht gerechnet'] };
  const adr = (sub, id, mehr) => '/werkstatt/handlaser/' + sub + '?id=' + id + (mehr || '');
  function malListe() {
    const d = L.d, neu = v => async () => { const x = await tu('neu', { vorlage: v.id }); if (x) { WAHL = x.wahl; auftrag(x.auftrag.id, x.auftrag); } };
    const einer = a => {
      const k = el('button', 'wk-stueck'), b = el('span', 'wk-sb'), t = el('span', 'wk-zt'), z = el('small'), [icon, c, wort] = STAND[a.z] || STAND.offen; k.type = 'button'; k.onclick = () => auftrag(a.id);
      const ohne = () => b.replaceChildren(bild(a.z === 'motiv' ? 'image' : 'flame')); if (a.bild) { const i = el('img'); i.alt = ''; i.loading = 'lazy'; i.src = adr(a.bild, a.id, '&klein=1&v=' + (a.v || a.t)); i.onerror = ohne; b.append(i); } else ohne();
      z.append(bild(icon, 'wk-jz ' + c), el('span', '', wort)); t.append(el('b', '', a.name || 'Neu'), z, el('small', '', [a.material, W.vor(a.t, Date.now() / 1000)].filter(Boolean).join(' · '))); k.append(b, t); return k;
    };
    zeig(L.leib, [
      teil(L, 'neu', d.vorlagen, l => { const g = el('div', 'hl-neu'); l.forEach((v, i) => g.append(gross(i ? 'gift' : 'plus', v.name, neu(v), i ? 'leise' : ''))); return g; }),
      d.auftraege.length ? teil(L, 'l', d.auftraege, l => { const g = el('div', 'wk-sgitter'); g.append(...l.map(einer)); return g; }) : null,
      d.tests.length ? teil(L, 't', d.tests, l => { const g = el('div', 'wk-liste'); l.forEach(t => g.append(W.zeile(fleck(t.material), t.material, t.wann, bild('chevron-right'), () => lasertest(t.material, 3)))); return W.karte('', W.kopf('flask-conical', 'Lasertests'), g); }) : null]);
  }

  // ================================================================ one order
  async function auftrag(id, d) {
    W = window.VibeWerkstatt; if (A) return; const neu = !!d, a = A = Object.assign(seite('', 'hl-a', () => { schluss(a); }), { id, d: null, e: null, fest: '', stufe: 0, weg: [], zus: [], foto: null, da: null, text: null, undo: [], art: '', t: 0, felder: {}, kette: Promise.resolve(), uhr: 0, rechnet: '', frei: null, vorschau: null, neu });
    const t = W.taste('hl-name', '', '', umbenennen, 'Name ändern'); a.name.replaceWith(t); a.name = t; a.rueck = W.taste('wk-zu', 'undo-2', '', zurueck, 'Rückgängig'); a.rueck.hidden = true; a.k.append(a.rueck, W.taste('wk-zu', 'trash-2', '', loeschen, 'Löschen'));
    a.weiser = el('nav', 'hl-weg'); a.weiser.setAttribute('aria-label', 'Schritte'); ['Stück', 'Bild', 'Lasern'].forEach((t, i) => { const b = el('button'); b.type = 'button'; b.append(el('i'), el('span', '', (i + 1) + ' ' + t)); b.onclick = () => geh(i + 1); a.weiser.append(b); });
    a.buehne = el('div', 'hl-buehne'); a.cv = el('canvas'); a.cv.setAttribute('role', 'img'); a.cv.setAttribute('aria-label', 'So wird es'); a.lade = el('span', 'hl-lade'); a.lade.append(dreht()); a.lade.hidden = true; a.buehne.append(a.cv, a.lade); a.fuss = el('div', 'hl-fuss'); a.leib.before(a.weiser, a.buehne); a.l.append(a.fuss); greifen(a.cv); a.schau = new ResizeObserver(zeichne); a.schau.observe(a.l);
    if (!d) { a.leib.append(W.leer('loader-circle', '')); a.leib.firstChild.firstChild.classList.add('vi-dreht'); const x = await W.hol('handlaser', '&wahl=1&id=' + id); if (A !== a) return; if (!x.auftrag) { a.leib.replaceChildren(W.leer('wifi-off', x.fehler || 'Nicht erreichbar')); return; } d = x.auftrag; WAHL = x.wahl; }
    a.d = d; a.e = structuredClone(d.e); a.fest = JSON.stringify(a.e); a.anfang = a.fest + d.name; a.leib.replaceChildren(); const r = d.ergebnis;
    zeigStufe(neu || !d.e.material || (d.probleme.length && !d.lauf) ? 1 : d.lauf || r || d.bild && d.e.texte.length ? 3 : 2); if (d.lauf) verfolge(a); if (d.bild) a.holt = holFoto(a);
  }
  function schluss(a) {          // the page is closed: what was changed last still goes there
    clearTimeout(a.uhr); clearTimeout(a.fuhr); clearTimeout(a.blick2); a.schau.disconnect(); A = null; if (!a.e) { if (L) ladeListe(); return; }
    dazu(a, async () => { a.e = ohneLeere(a.e); if (!a.fort && a.neu && !a.foto && !a.d.bild && JSON.stringify(a.e) + a.d.name === a.anfang) await tu('weg', { id: a.id }); else if (!a.fort) { await schick(a); await fotoHoch(a); } if (L) ladeListe(); });          // (one that was only looked at does not stay in the list)
  }
  async function loeschen() {
    const a = A; if (a.rechnet || a.d && a.d.lauf) { W.toast('Rechnet gerade noch', 2500); return; } if (!await W.frage('Löschen? Auch das Bild und der CNC-Auftrag dazu.', [['ja', 'Löschen', 'gefahr']])) return; a.fort = true; clearTimeout(a.uhr); clearTimeout(a.fuhr); await dazu(a, () => {});
    if (!await tu('weg', { id: a.id })) { a.fort = false; return; } while (a.zus.length) await einSchritt(a.zus.at(-1)); if (A === a) a.zu(); W.toast('Gelöscht', 2000);
  }
  function umbenennen() {
    const a = A; if (!a.d) return; const b = W.blatt('Name', () => { const n = i.value.trim(); if (n && n !== a.d.name) tu('name', { id: a.id, name: n }).then(x => { if (x) { nimmAn(a, x.auftrag); if (W.frisch) W.frisch(); } }); }), i = el('input', 'hl-such'), f = el('form');
    i.value = a.d.unbenannt && a.d.name === 'Neu' ? '' : a.d.name; i.maxLength = 60; i.placeholder = 'Name'; i.setAttribute('aria-label', 'Name'); const ok = W.taste('wk-gross', 'check', 'Fertig', null); ok.type = 'submit'; f.className = 'hl-namef'; f.append(i, ok); f.onsubmit = e => { e.preventDefault(); b.zu(); }; b.inn.append(f); setTimeout(() => i.focus(), 60);
  }

  // ---------------- the three steps: each lies over the one it came from, back comes there again
  async function geh(k) {
    const a = A; if (!a || !a.d || a.stufe === k || a.geht) return; a.geht = true; const i = a.weg.indexOf(k);
    if (i >= 0) while (a.weg.length - 1 > i) await einSchritt(a.zus.at(-1)); else { const zu = W.schicht(() => { a.zus.splice(a.zus.indexOf(zu), 1); a.weg.pop(); if (A === a) zeigStufe(a.weg.pop()); }); a.zus.push(zu); zeigStufe(k); } a.geht = false;
  }
  function zeigStufe(k) {
    const a = A; if (a.stufe === 2) { a.text = null; aufraeumen(a); fotoSpaeter(0); } a.stufe = k; a.weg.push(k); a.art = ''; a.leib.scrollTop = 0; a.l.dataset.stufe = k; mal(); zeichne();
  }
  const ohneLeere = e => (e.texte.some(t => !String(t.text || '').trim()) ? { ...e, texte: e.texte.filter(t => String(t.text || '').trim()) } : e), aufraeumen = a => { const e = ohneLeere(a.e); if (e !== a.e) { a.e = e; sichern(); } };          // (a text left empty is none)

  // ---------------- saving: one order after the other. What is changed while one is on its way goes with the next
  const dazu = (a, fn) => (a.kette = a.kette.then(fn, fn));
  function sichern(ms) { const a = A; clearTimeout(a.uhr); a.uhr = setTimeout(() => dazu(a, () => schick(a)), ms == null ? 450 : ms); }
  async function schick(a) {
    clearTimeout(a.uhr); const s = JSON.stringify(a.e); if (s === a.fest) return true; const x = await tu('speichern', { id: a.id, e: a.e }); if (!x) return false; a.fest = s; nimmAn(a, x.auftrag); return true;
  }
  function nimmAn(a, d) { a.d = d; if (JSON.stringify(a.e) === a.fest) { a.e = structuredClone(d.e); a.fest = JSON.stringify(a.e); } if (A === a) { mal(); zeichne(); } }
  const ruhe = a => dazu(a, async () => await schick(a) && await fotoHoch(a)), fotoSpaeter = ms => { const a = A; clearTimeout(a.fuhr); a.fuhr = setTimeout(() => dazu(a, () => fotoHoch(a)), ms); };
  function merke(art) {          // before a change: how it was. What goes on without a pause (a word being typed, a slider) is one step back
    const a = A, t = Date.now(), s = JSON.stringify(a.e), weiter = art === a.art && t - a.t < 1500; a.art = art; a.t = t; if (weiter) return; const l = a.undo.at(-1), grad = a.foto ? a.foto.grad : 0;
    if (!l || l.s !== s || l.foto !== a.foto || l.grad !== grad) a.undo.push({ s, foto: a.foto, grad }); if (a.undo.length > 40) a.undo.shift();
  }
  function aendere(art, neu, ms) { merke(art); A.e = { ...A.e, ...neu }; mal(); zeichne(); sichern(ms); }
  function zurueck() { const a = A, z = a.undo.pop(); if (!z) return; a.e = JSON.parse(z.s); a.foto = z.foto; if (a.foto) a.foto.grad = z.grad; a.text = null; a.art = ''; mal(); zeichne(); sichern(0); fotoSpaeter(2500); }
  document.addEventListener('visibilitychange', () => { if (document.hidden && A && A.e) sichern(0); });

  // ================================================================ the photo
  const GEHT = /^image\/(jpeg|png|webp|gif)$/, LESBAR = 'Dieses Bild lässt sich hier nicht öffnen. Nimm ein JPG oder PNG.';
  const lade = b => new Promise((ok, nein) => { const i = new Image(), u = URL.createObjectURL(b); i.onload = () => { URL.revokeObjectURL(u); ok(i); }; i.onerror = () => { URL.revokeObjectURL(u); nein(Error(LESBAR)); }; i.src = u; });
  const leinwand = (w, h) => { const c = document.createElement('canvas'); c.width = Math.max(1, Math.round(w)); c.height = Math.max(1, Math.round(h)); return c; }, alsBlob = c => new Promise(r => c.toBlob(r, 'image/jpeg', .95));
  function fotoAus(img, blob) {          // klein: for looking at while the fingers move it, the photos of a phone are too big for that
    const w = img.naturalWidth, h = img.naturalHeight, k = Math.min(1, 1600 / Math.max(w, h)), c = leinwand(w * k, h * k), g = c.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(img, 0, 0, c.width, c.height); return { img, blob, w, h, grad: 0, klein: c, fertig: null };
  }
  async function hin(sub, a, mehr, koerper) {          // bytes to the server -> its answer
    let r; try { r = await fetch(adr(sub, a.id, mehr), { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Project-Token': document.body.dataset.token }, body: koerper }); } catch { throw Error('Keine Verbindung'); }
    const d = await VibeJson(r); if (!r.ok) throw Error(d.error || 'Das ging nicht.'); return d;
  }
  async function holFoto(a) {          // the one vibemill has
    a.lade.hidden = false; try { const r = await fetch(adr('bild', a.id), { cache: 'no-store' }); if (!r.ok) throw Error('Das Bild ist gerade nicht da.'); const b = await r.blob(), f = fotoAus(await lade(b), b); if (!a.foto) { a.foto = f; a.da = [f, 0]; } } catch (e) { if (A === a) W.toast(e.message, 5000); } a.lade.hidden = true; if (A === a) { mal(); zeichne(); }
  }
  async function nimm(f) {          // from the camera or the gallery
    const a = A; a.lade.hidden = false; await pause(20);
    try {
      let b = f, img = await lade(f); if (!GEHT.test(f.type) || f.size > 38e6) { const k = Math.min(1, Math.sqrt(16e6 / (img.naturalWidth * img.naturalHeight))), c = leinwand(img.naturalWidth * k, img.naturalHeight * k); c.getContext('2d').drawImage(img, 0, 0, c.width, c.height); b = await alsBlob(c); img = await lade(b); }          // (a kind vibemill does not keep, or bigger than it takes)
      const neu = fotoAus(img, b); if (A !== a) return; if (a.foto) { merke('foto'); a.undo = a.undo.filter(z => z.foto === a.foto); } else a.undo = []; a.foto = neu; a.e = { ...a.e, ausschnitt: { zoom: 1, x: 0, y: 0, ganz: false } }; mal(); zeichne(); await dazu(a, async () => await fotoHoch(a) && await schick(a));
    } catch (e) { W.toast(e.message, 6000); } finally { a.lade.hidden = true; }
  }
  async function gedreht(f) {          // vibemill knows only upright photos: one that is turned becomes a picture of its own
    if (!(f.grad % 360)) return f; if (f.fertig && f.fertig.von === f.grad) return f.fertig; const grad = f.grad, [w, h] = rahmen(f, grad), k = Math.min(1, Math.sqrt(16e6 / (w * h))), c = leinwand(w * k, h * k), g = c.getContext('2d');
    g.fillStyle = '#fff'; g.fillRect(0, 0, c.width, c.height); g.imageSmoothingQuality = 'high'; g.translate(c.width / 2, c.height / 2); g.scale(k, k); g.rotate(grad * RAD); g.drawImage(f.img, -f.w / 2, -f.h / 2); const b = await alsBlob(c); c.width = 0; return (f.fertig = Object.assign(fotoAus(await lade(b), b), { von: grad }));
  }
  async function fotoHoch(a) {          // the photo vibemill keeps is the one the raster is made of
    const f = a.foto; if (!f || a.da && a.da[0] === f && a.da[1] === f.grad) return true; const grad = f.grad;
    try { const q = await gedreht(f), x = await hin('bild', a, '', q.blob); a.da = [f, grad]; if (A === a) nimmAn(a, x.auftrag); return true; } catch (e) { W.toast(e.message, 6000); return false; }
  }

  // ---------------- fingers on the photo. A grip: s = mm on the wood for a pixel of the photo, x/y = its middle, in mm from the middle of the picture (y to the front).
  // vibemill's crop (zoom, x, y from -1 to 1, ganz) belongs to the upright box around the turned photo
  const rahmen = (f, grad) => { const c = Math.abs(Math.cos(grad * RAD)), s = Math.abs(Math.sin(grad * RAD)); return [Math.round(f.w * c + f.h * s), Math.round(f.w * s + f.h * c)]; }, feld = () => [A.d.raster.breite_mm, A.d.raster.hoehe_mm];
  function grenzen(f) {          // ganz: all of it is seen; deck: its box covers the picture; voll: no white corner is left
    const [w, h] = feld(), [tw, th] = rahmen(f, f.grad), c = Math.abs(Math.cos(f.grad * RAD)), s = Math.abs(Math.sin(f.grad * RAD)); return { ganz: Math.min(w / tw, h / th), deck: Math.max(w / tw, h / th), voll: Math.max(w / tw, h / th, (w * c + h * s) / f.w, (w * s + h * c) / f.h) };
  }
  function griff(f) { const a = A.e.ausschnitt, [w, h] = feld(), [tw, th] = rahmen(f, f.grad), g = grenzen(f), s = (a.ganz ? g.ganz : g.deck) * a.zoom; return { s, x: -a.x * Math.max(0, tw * s - w) / 2, y: -a.y * Math.max(0, th * s - h) / 2 }; }
  function fasse(f, { s, x, y }, weiss) {          // grip -> crop, kept so that nothing white shows (weiss: the user made it smaller on purpose, white is meant)
    const [w, h] = feld(), [tw, th] = rahmen(f, f.grad), g = grenzen(f); s = eng(s, weiss ? g.ganz : g.voll, g.deck * 8);
    if (s >= g.voll) { const c = Math.cos(f.grad * RAD), n = Math.sin(f.grad * RAD), C = Math.abs(c), N = Math.abs(n), mu = Math.max(0, (f.w * s - w * C - h * N) / 2), mv = Math.max(0, (f.h * s - w * N - h * C) / 2), u = eng(x * c + y * n, -mu, mu), v = eng(-x * n + y * c, -mv, mv); x = u * c - v * n; y = u * n + v * c; }
    const lu = (tw * s - w) / 2, lv = (th * s - h) / 2, ganz = s < g.deck * (1 - 1e-9); return { zoom: eng(s / (ganz ? g.ganz : g.deck), 1, 8), x: lu > 1e-9 ? eng(-x / lu, -1, 1) : 0, y: lv > 1e-9 ? eng(-y / lv, -1, 1) : 0, ganz };
  }
  function drehe(um) {          // a quarter turn: what is seen in the middle stays there
    const a = A, f = a.foto; if (!a.d.raster) return; const g = griff(f), v = grenzen(f), z = g.s / v.voll, c = Math.cos(um * RAD), n = Math.sin(um * RAD); merke('dreh' + a.undo.length); f.grad = (f.grad + um + 360) % 360; a.e = { ...a.e, ausschnitt: fasse(f, { s: z * grenzen(f).voll, x: g.x * c - g.y * n, y: g.x * n + g.y * c }, z < .999) }; mal(); zeichne(); sichern(); fotoSpaeter(2500);
  }

  // ================================================================ the stage: the thing as it lies on the mill, seen from above, and what will be on it
  const teilmass = e => (e.ausfraesen ? e.fertig : e.rohling), gut = l => l.every(x => x > 0);
  function zeichne() { const a = A; if (!a || !a.e || a.raf) return; a.raf = requestAnimationFrame(() => { a.raf = 0; if (A === a) male(a); }); }
  const inhalt = a => !!a.foto || a.e.texte.some(t => t.text), fotoQ = a => { const f = a.foto; return f && { q: f.klein, w: f.w, h: f.h }; };
  function grauBild(a, w, h) {          // as the raster will be, only smaller. While it is turned, the photo is drawn as it is held
    const f = a.foto, r = a.d.raster; if (!inhalt(a)) return null; if (!f || !(f.grad % 360) && !a.frei) return RASTER.grau(fotoQ(a), a.e, r, a.d.lage, w, h);
    if (f.fertig && f.fertig.von === f.grad && !a.frei) return RASTER.grau({ q: f.fertig.klein, w: f.fertig.w, h: f.fertig.h }, a.e, r, a.d.lage, w, h);
    const k = a.frei || griff(f), q = w / r.breite_mm; return RASTER.grau(f, a.e, r, a.d.lage, w, h, g => { g.save(); g.imageSmoothingQuality = 'high'; g.translate(w / 2 + k.x * q, h / 2 + k.y * q); g.rotate(f.grad * RAD); g.scale(k.s * q, k.s * q); g.drawImage(f.klein, -f.w / 2, -f.h / 2, f.w, f.h); g.restore(); });
  }
  const rund = (g, x, y, w, h, r) => { if (g.roundRect) g.roundRect(x, y, w, h, Math.max(0, Math.min(r, w / 2, h / 2))); else g.rect(x, y, w, h); };
  function male(a) {
    const e = a.e, d = a.d, cv = a.cv, g = cv.getContext('2d'), plan = a.stufe === 1, aus = !!e.ausfraesen, brett = gut(e.rohling) ? e.rohling : a.brett || [100, 100], fertig = gut(teilmass(e)) ? teilmass(e) : brett, r = d.raster, breit = innerWidth >= 860; a.brett = brett; if (breit) a.buehne.style.height = '';
    const lage = !aus ? [0, 0] : d.lage || [Math.max(12, (brett[0] - fertig[0]) / 2), Math.max(12, (brett[1] - fertig[1]) / 2)], S = plan || !aus ? { x: 0, y: 0, w: brett[0], h: brett[1] } : { x: lage[0] - 2, y: lage[1] - 2, w: fertig[0] + 4, h: fertig[1] + 4 };
    a.l.classList.toggle('eng', a.l.clientHeight < 600); const hoch = breit ? a.buehne.clientHeight - 24 : Math.max(96, Math.round(a.l.clientHeight * (plan ? .25 : a.stufe === 2 ? .45 : .36))), rand = plan ? 24 : 0, m = Math.max(.05, Math.min((a.buehne.clientWidth - 24 - 2 * rand) / S.w, (hoch - 2 * rand) / S.h)), cw = Math.round(S.w * m + 2 * rand), ch = Math.round(S.h * m + 2 * rand), q = Math.min(3, devicePixelRatio || 1);
    if (cv.width !== Math.round(cw * q) || cv.height !== Math.round(ch * q)) { cv.width = Math.round(cw * q); cv.height = Math.round(ch * q); cv.style.width = cw + 'px'; cv.style.height = ch + 'px'; } if (!breit) a.buehne.style.height = ch + 20 + 'px';
    const X = x => rand + (x - S.x) * m, Y = y => rand + (S.y + S.h - y) * m, farbe = n => getComputedStyle(a.l).getPropertyValue(n).trim() || '#888', w = holz(e.material); a.blick = { m, X, Y };
    g.setTransform(q, 0, 0, q, 0, 0); g.clearRect(0, 0, cw, ch); g.fillStyle = `rgb(${w})`; g.beginPath(); const stk = liegt(a), kreis = stk && stk.rund; if (kreis) g.arc(X(stk.l / 2), Y(stk.l / 2), stk.l / 2 * m, 0, 7); else rund(g, Math.max(0, X(0)), Math.max(0, Y(brett[1])), Math.min(cw, brett[0] * m), Math.min(ch, brett[1] * m), 2); g.fill();
    if (r) {          // what the laser will leave: 16 steps from wood to brown. Once it is computed, vibemill's own picture of it
      const x = X(r.x0), y = Y(r.y0 + r.hoehe_mm), bw = r.breite_mm * m, bh = r.hoehe_mm * m, fertigbild = a.stufe === 3 && a.vorschau && a.vorschau.t === (d.ergebnis || {}).t && frisch(a) ? a.vorschau.img : null;
      const k = Math.min(1, 900 / Math.max(r.nx, r.ny)), pw = Math.max(1, Math.round(r.nx * k)), ph = Math.max(1, Math.round(r.ny * k)), gr = grauBild(a, pw, ph);
      if (gr) {
        const st = RASTER.brand(gr, e, r, lage, pw, ph), c = leinwand(pw, ph), o = c.getContext('2d'), b = o.createImageData(pw, ph); a.brand = { st, w: pw, h: ph };
        for (let j = 0, i = 0; j < st.length; j++, i += 4) { const t = st[j] / 16; b.data[i] = w[0] + (BRAND[0] - w[0]) * t; b.data[i + 1] = w[1] + (BRAND[1] - w[1]) * t; b.data[i + 2] = w[2] + (BRAND[2] - w[2]) * t; b.data[i + 3] = 255; } o.putImageData(b, 0, 0); g.imageSmoothingQuality = 'high'; g.drawImage(fertigbild || c, x, y, bw, bh);
      } else { a.brand = null; if (!plan) { g.save(); g.setLineDash([5, 5]); g.strokeStyle = 'rgba(40,24,12,.45)'; g.lineWidth = 1.5; g.strokeRect(x + 1, y + 1, bw - 2, bh - 2); g.restore(); } }
    } else a.brand = null;
    if (aus) { g.save(); g.beginPath(); g.rect(0, 0, cw, ch); rund(g, X(lage[0]), Y(lage[1] + fertig[1]), fertig[0] * m, fertig[1] * m, (e.eck_r || 0) * m); g.clip('evenodd'); g.fillStyle = 'rgba(20,14,10,.5)'; g.fillRect(Math.max(0, X(0)), Math.max(0, Y(brett[1])), Math.min(cw, brett[0] * m), Math.min(ch, brett[1] * m)); g.restore(); }          // (the rest of the board falls off)
    if (stk) loecher(g, stk, X, Y, m);
    if (plan) {          // its measures, as on a drawing
      g.fillStyle = farbe('--muted'); g.font = '500 13px "JetBrains Mono",system-ui,sans-serif'; g.textAlign = 'center'; g.textBaseline = 'middle'; g.fillText(komma(brett[0]) + ' mm', cw / 2, ch - 10); g.save(); g.translate(10, ch / 2); g.rotate(-Math.PI / 2); g.fillText(komma(brett[1]) + ' mm', 0, 0); g.restore();
      if (aus) { const t = komma(fertig[0]) + ' × ' + komma(fertig[1]), bx = X(lage[0] + fertig[0] / 2), by = Y(lage[1] + fertig[1] / 2), tw = g.measureText(t).width + 16; g.fillStyle = 'rgba(255,255,255,.82)'; g.beginPath(); rund(g, bx - tw / 2, by - 12, tw, 24, 8); g.fill(); g.fillStyle = '#2b1d10'; g.fillText(t, bx, by); }
    }
    const t = a.stufe === 2 && a.text != null && r && e.texte[a.text];
    if (t) {          // the text being worked on, and the middle when it snaps in
      const b = textort(a, g, t), blau = farbe('--vs-blau'); g.save(); g.strokeStyle = blau; g.lineWidth = 1.5; if (a.mitte) { g.beginPath(); if (a.mitte.x) { g.moveTo(X(lage[0] + fertig[0] / 2), 0); g.lineTo(X(lage[0] + fertig[0] / 2), ch); } if (a.mitte.y) { g.moveTo(0, Y(lage[1] + fertig[1] / 2)); g.lineTo(cw, Y(lage[1] + fertig[1] / 2)); } g.stroke(); }
      g.setLineDash([5, 4]); g.lineWidth = 2; g.strokeRect(b.u - b.breite / 2 - 5, b.v - b.hoehe / 2 - 6, b.breite + 10, b.hoehe * 1.35 + 11); g.restore();
    }
    if (a.stufe === 3) zeiten(a);
  }
  function platz(a) { const r = a.d.raster, [x0, y0] = a.d.lage, [B, H] = teilmass(a.e); return [Math.max(r.x0, x0) - x0, Math.max(r.y0, y0) - y0, Math.min(r.x0 + r.breite_mm, x0 + B) - x0, Math.min(r.y0 + r.hoehe_mm, y0 + H) - y0]; }          // (where words burn whole: inside the picture and on the part, in mm from its corner)
  const breite = (a, t) => RASTER.mass(a.cv.getContext('2d'), t, 4).breite / 4;
  function ragt(a, l) { if (!a.d.raster || !a.d.lage) return false; const [li, un, re, ob] = platz(a); return l.some(t => { if (!String(t.text || '').trim()) return false; const w = breite(a, t) / 2; return t.x - w < li - .3 || t.x + w > re + .3 || t.y - t.mm / 2 < un - .3 || t.y + t.mm / 2 > ob + .3; }); }
  function passend(a, t) {          // as big as fits, and moved in as far as it has to be
    const [li, un, re, ob] = platz(a), w = breite(a, t), mm = Math.max(2, Math.floor(2 * t.mm * Math.min(1, (re - li) * .97 / w, (ob - un) / t.mm)) / 2), b = w * mm / t.mm / 2; return { mm, x: +(re - li > 2 * b ? eng(t.x, li + b, re - b) : (li + re) / 2).toFixed(2), y: +(ob - un > mm ? eng(t.y, un + mm / 2, ob - mm / 2) : (un + ob) / 2).toFixed(2) };
  }
  function textort(a, g, t) { const r = a.d.raster, m = a.blick.m, b = RASTER.kasten(g, t, r, a.d.lage, r.breite_mm * m, r.hoehe_mm * m); return { ...b, u: b.u + a.blick.X(r.x0), v: b.v + a.blick.Y(r.y0 + r.hoehe_mm) }; }

  function greifen(cv) {          // one finger moves, two make bigger and turn. On a text: the text; else the photo
    const P = new Map(), ort = v => { const b = cv.getBoundingClientRect(); return [v.clientX - b.left, v.clientY - b.top]; }, geht = () => A && A.cv === cv && A.stufe === 2 && A.d && A.d.raster && A.blick && !A.rechnet; let G = null, nr = 0;
    const zwei = () => { const [p, q] = [...P.values()]; return q ? { x: (p[0] + q[0]) / 2, y: (p[1] + q[1]) / 2, d: Math.hypot(q[0] - p[0], q[1] - p[1]) || 1, w: Math.atan2(q[1] - p[1], q[0] - p[0]) / RAD } : { x: p[0], y: p[1], d: 0, w: 0 }; };
    const treffer = (x, y) => { const a = A, g = cv.getContext('2d'); for (let i = a.e.texte.length - 1; i >= 0; i--) { const t = a.e.texte[i]; if (!t.text) continue; const b = textort(a, g, t); if (Math.abs(x - b.u) <= b.breite / 2 + 14 && Math.abs(y - b.v) <= b.hoehe * .7 + 14) return i; } return -1; };
    function fass() {          // a finger more or less on it: from here on
      const a = A, z = zwei(), t = G ? (P.size > 1 && a.text != null ? a.text : G.text) : treffer(z.x, z.y); G = { ...z, text: t, erst: G ? G.erst : [z.x, z.y], weit: !!(G && G.weit), los: 0, k: G ? G.k : 1, voll: G ? G.voll : false };
      if (t >= 0) G.t0 = { ...a.e.texte[t] }; else if (a.foto) { G.g0 = a.frei || griff(a.foto); G.grad = a.foto.grad; if (!G.weit) G.voll = G.g0.s >= grenzen(a.foto).voll * .995; }
    }
    function zieh() {
      const a = A, z = zwei(), m = a.blick.m, dx = (z.x - G.x) / m, dy = (z.y - G.y) / m, k = G.d && z.d ? z.d / G.d : 1; if (!G.weit) { if (P.size < 2 && Math.hypot(z.x - G.erst[0], z.y - G.erst[1]) < 6) return; if (G.text < 0 && !a.foto) return; G.weit = true; merke('finger' + ++nr); }
      if (G.text >= 0) {
        const [B, H] = teilmass(a.e), nah = 5 / m; let x = G.t0.x + dx, y = G.t0.y - dy; a.text = G.text; a.mitte = { x: Math.abs(x - B / 2) < nah, y: Math.abs(y - H / 2) < nah }; if (a.mitte.x) x = B / 2; if (a.mitte.y) y = H / 2;
        a.e = { ...a.e, texte: a.e.texte.map((t, i) => (i === G.text ? { ...t, x: +x.toFixed(2), y: +y.toFixed(2), mm: +eng(G.t0.mm * k, 2, 120).toFixed(1) } : t)) }; mal(); zeichne(); return;
      }
      const r = a.d.raster, f = a.foto; let w = P.size > 1 ? ((z.w - G.w + 540) % 360) - 180 : 0; if (!G.los && Math.abs(w) > 7) G.los = Math.sign(w) * 7; w = G.los ? w - G.los : 0;          // (two fingers never move quite straight: it turns only when meant)
      const mx = a.blick.X(r.x0 + r.breite_mm / 2), my = a.blick.Y(r.y0 + r.hoehe_mm / 2), cx = (G.x - mx) / m, cy = (G.y - my) / m, c = Math.cos(w * RAD), n = Math.sin(w * RAD), ux = G.g0.x - cx, uy = G.g0.y - cy, neu = { s: G.g0.s * k, x: cx + dx + k * (ux * c - uy * n), y: cy + dy + k * (ux * n + uy * c) };          // (what lies under the fingers stays there)
      G.k = k; if (P.size > 1 || a.frei) { f.grad = G.grad + w; a.frei = neu; } else a.e = { ...a.e, ausschnitt: fasse(f, neu, !G.voll) }; zeichne();
    }
    function los() {
      const a = A, f = a.foto; if (!G.weit) { const t = G.text >= 0 ? G.text : null; if (t !== a.text) { a.text = t; aufraeumen(a); mal(); } }
      else if (a.frei) { const gr = ((f.grad % 360) + 360) % 360, n = Math.round(gr / 90) * 90; f.grad = Math.abs(gr - n) < 4 ? n % 360 : Math.round(gr * 10) / 10; const v = grenzen(f).voll; a.e = { ...a.e, ausschnitt: fasse(f, Math.abs(a.frei.s / v - 1) < .04 ? { ...a.frei, s: v } : a.frei, (!G.voll || G.k < .93) && a.frei.s < v * .96) }; a.frei = null; fotoSpaeter(2500); }
      G = null; a.mitte = null; mal(); zeichne(); sichern(200);
    }
    cv.onpointerdown = v => { if (!geht()) return; try { cv.setPointerCapture(v.pointerId); } catch { /* a finger that is gone already */ } P.set(v.pointerId, ort(v)); if (P.size < 3) fass(); };
    cv.onpointermove = v => { if (!P.has(v.pointerId) || !G || !geht()) return; P.set(v.pointerId, ort(v)); if (P.size < 3) zieh(); };
    cv.onpointerup = cv.onpointercancel = cv.onlostpointercapture = v => { if (!P.delete(v.pointerId) || !G) return; if (!geht()) { P.clear(); G = null; return; } if (P.size) fass(); else los(); };
    cv.addEventListener('wheel', v => { if (!geht() || !A.foto) return; v.preventDefault(); const f = A.foto, g = griff(f), s = g.s * Math.exp(-v.deltaY / 600); aendere('rad', { ausschnitt: fasse(f, { s, x: g.x * s / g.s, y: g.y * s / g.s }, s < grenzen(f).voll) }); }, { passive: false });
  }

  // ================================================================ what stands below the stage
  function mal() {
    const a = A; if (!a || !a.d) return; const e = a.e, fertig = [e.material && !a.d.probleme.length, inhalt(a) || !!a.d.bild, frisch(a)];
    a.name.replaceChildren(el('b', '', a.d.name), bild('pencil')); a.rueck.hidden = !a.undo.length || a.stufe === 3 && !!a.d.lauf; [...a.weiser.children].forEach((b, i) => { b.className = (a.stufe === i + 1 ? 'an' : '') + (fertig[i] ? ' da' : ''); if (a.stufe === i + 1) b.setAttribute('aria-current', 'step'); else b.removeAttribute('aria-current'); b.disabled = i > 0 && !fertig[0] && a.stufe !== i + 1; });
    a.leib.inert = a.weiser.inert = !!a.rechnet; a.rueck.disabled = !!a.rechnet; a.cv.classList.toggle('greif', a.stufe === 2 && !!a.d.raster); ({ 1: malStueck, 2: malMotiv, 3: malLasern })[a.stufe](a);
  }
  const fuss = (a, sig, bau, text) => { a.fuss.hidden = !sig; if (sig) zeig(a.fuss, [teil(a, 'fuss', [a.stufe, sig, text], () => { const b = el('div', 'hl-los'); if (text) { const p = el('p'); p.append(bild('triangle-alert'), el('span', '', text)); b.append(p); } b.append(...bau()); return b; })]); };          // (the one main button; sig: what it depends on, '' none; text: what is in the way)

  // ---------------- 1: the thing that lies there
  const FELD = { rohling0: ['rohling', 0], rohling1: ['rohling', 1], fertig0: ['fertig', 0], fertig1: ['fertig', 1] }, wert = (e, k) => (FELD[k] ? e[FELD[k][0]][FELD[k][1]] : e[k]);
  function zahlfeld(a, k, name) {
    const z = el('label', 'hl-f'), h = el('span', 'hl-e'), i = el('input'); i.type = 'text'; i.inputMode = 'decimal'; i.autocomplete = 'off'; i.enterKeyHint = 'done'; h.append(i, el('em', '', 'mm')); z.append(el('span', '', name), h); a.felder[k] = [z, i]; let vorher = null;
    i.onfocus = () => { vorher = teilmass(a.e).slice(); i.select(); }; i.onkeydown = v => { if (v.key === 'Enter') i.blur(); };
    i.oninput = () => { const s = i.value.trim().replace(',', '.'), v = s === '' || Number.isNaN(+s) ? null : +s, [n, j] = FELD[k] || [k]; if (A === a) aendere('f' + k, { [n]: j == null ? v : a.e[n].map((x, q) => (q === j ? v : x)) }); };
    i.onblur = () => { const n = teilmass(a.e); if (A === a && vorher && gut(vorher) && gut(n) && a.e.texte.length && (n[0] !== vorher[0] || n[1] !== vorher[1])) { a.e = { ...a.e, texte: a.e.texte.map(t => ({ ...t, x: +(t.x * n[0] / vorher[0]).toFixed(2), y: +(t.y * n[1] / vorher[1]).toFixed(2) })) }; sichern(); } if (A === a) mal(); };          // (words keep their place on the thing when it gets another size)
    return z;
  }
  function art(aus) {          // only lasered, or cut out as well: both kinds keep their own measures while the page is open
    const a = A, e = a.e; a.kind = a.kind || {}; a.kind[e.ausfraesen] = { fertig: e.fertig, form: e.form, eck_r: e.eck_r, halten: e.halten, rand: e.rand }; const m = a.kind[aus], neu = { ausfraesen: aus, ...(m && aus ? m : {}) };
    if (aus && (!neu.fertig || !gut(neu.fertig) || neu.fertig[0] >= e.rohling[0])) neu.fertig = [Math.max(20, e.rohling[0] - 30), Math.max(20, e.rohling[1] - 30)]; if (!aus) neu.rand = m ? m.rand : (e.rand || 0) < 7 ? 8 : e.rand; aendere('art' + a.undo.length, neu, 0);
  }
  function form(f) {
    const e = A.e, k = Math.min(e.fertig[0] || 0, e.fertig[1] || 0) / 2, r = f === 'eckig' ? 0 : f === 'oval' ? k : !e.eck_r || e.eck_r >= k ? 4 : e.eck_r, band = e.halten === 'stege' && Math.max(...e.fertig) - 2 * r < 30;          // (bars need a straight edge)
    aendere('form', { form: f, eck_r: r, ...(band ? { halten: 'band' } : {}) }, 0); if (band) W.toast('Hält jetzt mit Klebeband, Stege brauchen eine gerade Kante', 4000);
  }
  const material = () => { const a = A; liste('Material', WAHL.material.map(m => ({ name: m, wert: m, an: m.toLowerCase() === String(a.e.material).toLowerCase(), links: () => fleck(m) })), m => { if (m !== a.e.material) aendere('material', { material: m }, 0); }, 'Suchen oder eintippen'); };
  const fraeser = () => { const a = A, w = a.e.fraeser_wahl || 'auto'; liste('Fräser', [{ name: 'Automatisch', wert: 'auto', an: w === 'auto', links: () => bild('wand-sparkles') }, ...WAHL.fraeser.map(f => ({ name: f.name, wert: f.id, an: w === f.id, links: () => W.dose(f.dose) }))], f => { if (f !== w) aendere('fraeser', { fraeser_wahl: f }, 0); }); };
  // ---------------- an existing board: what it is made of, its size and its holes come from the stock
  const WERK = /^Werkstück: ([A-ZÄÖÜ][A-ZÄÖÜ0-9]*?\d+)\b.*$/m, brettVon = a => { const m = String(a.e.notiz || '').match(WERK); return m ? (a.d.stueck && a.d.stueck.nr === m[1] ? a.d.stueck : ((WAHL && WAHL.bretter) || []).find(b => b.nr === m[1]) || { nr: m[1], weg: true }) : null; };
  const liegt = a => { const b = brettVon(a); return b && !b.weg && a.e.rohling[0] === b.l && a.e.rohling[1] === b.b ? b : null; }, brettmass = b => window.VibeBestand.masse({ ...b.form });          // (typed another size: then its holes are not where they were)
  const brettbild = b => { const s = el('span', 'hl-mini'); s.append(window.VibeBestand.skizze({ form: b.form, farbe: b.farbe || `rgb(${holz(b.material)})` }, true)); return s; };
  async function brettwahl() {
    const a = A, jetzt = brettVon(a), b = W.blatt('Aus dem Bestand'), g = el('div', 'hl-liste-g'); g.append(W.leer('loader-circle', '')); g.firstChild.firstChild.classList.add('vi-dreht'); b.inn.append(g); const x = await W.hol('handlaser', '&bretter=1'); if (A !== a || !g.isConnected) return; const l = x.bretter; if (!l) { b.zu(); return; } WAHL.bretter = l;
    g.replaceChildren(...l.map(t => { const an = jetzt && jetzt.nr === t.nr, q = el('button', 'hl-opt hl-brett' + (an ? ' an' : '')), n = el('span', 'hl-bt'); q.type = 'button'; q.disabled = !!t.zu; n.append(el('b', '', t.nr + '  ' + t.name), el('small', '', [t.zu, t.material, brettmass(t)].filter(Boolean).join(' · '))); q.append(brettbild(t), n); if (an) q.append(bild('check')); q.onclick = () => { b.zu(); if (!an) nimmBrett(t); }; return q; }));
    if (!l.length) g.append(el('p', 'hl-keins', 'Noch kein Werkstück erfasst')); const r = el('div', 'hl-neu'); if (jetzt) r.append(W.taste('wk-gross leise', 'x', 'Keins davon', () => { b.zu(); nimmBrett(null); })); r.append(W.taste('wk-gross leise', 'plus', 'Werkstück erfassen', () => { b.zu(); setTimeout(() => window.VibeBestand.stueck(''), 60); })); b.inn.append(r);
  }
  function nimmBrett(t) {
    const a = A, e = a.e, rest = String(e.notiz || '').replace(WERK, '').trim(); if (!t) { aendere('brett' + a.undo.length, { notiz: rest }, 0); return; }
    const alt = teilmass(e), neu = { notiz: [rest, 'Werkstück: ' + t.nr + ' ' + t.name.replace(/\s+/g, ' ')].filter(Boolean).join('\n').slice(0, 390), material: t.material || e.material, dicke: t.h, rohling: [t.l, t.b] };
    if (e.ausfraesen) neu.fertig = e.fertig.map((x, i) => (x > 0 && x <= neu.rohling[i] - 24 ? x : Math.max(20, neu.rohling[i] - 30))); else if (t.rund) neu.rand = Math.min(40, Math.max(e.rand || 0, Math.ceil(t.l * .147)));          // (a picture has corners: on a disc it stays inside the circle)
    const jetzt = e.ausfraesen ? neu.fertig : neu.rohling; if (gut(alt) && e.texte.length) neu.texte = e.texte.map(x => ({ ...x, x: +(x.x * jetzt[0] / alt[0]).toFixed(2), y: +(x.y * jetzt[1] / alt[1]).toFixed(2) })); aendere('brett' + a.undo.length, neu, 0);
  }
  // an exact cut-out (lines and arcs, kontur.py) as points: b is the tangent of a quarter of the arc's angle
  const zugPunkte = z => z.flatMap((p, i) => { const q = z[(i + 1) % z.length], b = p[2] || 0; if (!b) return [[p[0], p[1]]]; const dx = q[0] - p[0], dy = q[1] - p[1], h = (1 - b * b) / (4 * b), cx = (p[0] + q[0]) / 2 - dy * h, cy = (p[1] + q[1]) / 2 + dx * h, r = Math.hypot(p[0] - cx, p[1] - cy), a = Math.atan2(p[1] - cy, p[0] - cx), w = 4 * Math.atan(b), n = Math.max(2, Math.ceil(Math.abs(w) / .12)); return Array.from({ length: n }, (_, k) => [cx + r * Math.cos(a + w * k / n), cy + r * Math.sin(a + w * k / n)]); });
  function loecher(g, b, X, Y, m) {          // what is missing from it already, seen from above
    const q = b.rund ? b.l / 2 : 0, grund = getComputedStyle(A.buehne).backgroundColor; g.save(); g.lineWidth = 1; g.strokeStyle = 'rgba(40,24,12,.55)';
    (b.form.merkmale || []).forEach(k => {
      const durch = !k.tiefe || k.tiefe >= b.h, x = X(q + k.x), y = Y(q + k.y); if (k.seite && k.seite !== 'oben' && !(k.seite === 'unten' && durch)) return; g.beginPath();
      if (k.art === 'loch') g.arc(x, y, Math.max(1, k.d / 2 * m), 0, 7); else if (k.art === 'langloch') { g.save(); g.translate(x, y); g.rotate(-(k.winkel || 0) * RAD); rund(g, -k.l / 2 * m, -k.d / 2 * m, k.l * m, k.d * m, k.d / 2 * m); g.restore(); } else if (k.art === 'ausschnitt' || k.art === 'nut') g.rect(x, Y(q + k.y + k.b), k.l * m, k.b * m); else if (k.art === 'kontur') { zugPunkte(k.zug).forEach((p, i) => g[i ? 'lineTo' : 'moveTo'](X(q + p[0]), Y(q + p[1]))); g.closePath(); } else return;
      g.fillStyle = durch ? grund : 'rgba(40,24,12,.38)'; g.fill(); g.stroke();
    }); g.restore();
  }
  function malStueck(a) {
    const e = a.e, aus = !!e.ausfraesen, stk = brettVon(a), p = a.d.probleme.filter(x => x.feld !== 'material' || e.material), falsch = new Set(p.map(x => x.feld));
    zeig(a.leib, [
      teil(a, 'art', aus, () => wahl([[false, 'flame', 'Nur lasern'], [true, 'scissors', 'Ausschneiden']], aus, art)),
      a.d.notiz ? teil(a, 'notiz', a.d.notiz, t => hinweis('info', t)) : null,
      teil(a, 'brett', stk && [stk, !!liegt(a)], () => { if (!stk) return kartenzeile(bild('boxes'), 'Aus dem Bestand', '', brettwahl); const z = kartenzeile(stk.weg ? bild('triangle-alert') : brettbild(stk), stk.nr + (stk.name ? '  ' + stk.name : ''), stk.weg ? 'Nicht mehr im Bestand' : liegt(a) ? brettmass(stk) : 'Maße hier geändert', brettwahl); z.classList.add('hl-hat'); return z; }),
      teil(a, 'mat', e.material, m => { const z = kartenzeile(m ? fleck(m) : bild('tree-pine'), m || 'Material wählen', '', material); if (!m) z.classList.add('hl-fehlt'); return z; }),
      teil(a, 'masse', aus, () => {
        const g = el('div', 'hl-felder' + (aus ? ' drei' : '')), u = t => g.append(el('h3', 'hl-u', t)); if (aus) u('Brett'); g.append(zahlfeld(a, 'rohling0', 'Breite'), zahlfeld(a, 'rohling1', 'Höhe'), zahlfeld(a, 'dicke', 'Dicke')); if (aus) { u('Fertiges Teil'); g.append(zahlfeld(a, 'fertig0', 'Breite'), zahlfeld(a, 'fertig1', 'Höhe')); } g.append(zahlfeld(a, 'rand', 'Rand ums Bild')); return g;
      }),
      aus ? teil(a, 'form', e.form, () => wahl([['eckig', 'hl-eckig', 'Eckig'], ['rund', 'hl-rund', 'Runde Ecken'], ['oval', 'hl-oval', 'Oval']], e.form, form)) : null,
      aus && e.form === 'rund' ? teil(a, 'eck', 1, () => { const g = el('div', 'hl-felder'); g.append(zahlfeld(a, 'eck_r', 'Eckradius')); return g; }) : null,
      aus ? teil(a, 'halten', e.halten, () => { const k = W.karte('', W.kopf('layers', 'Wie hält es?'), wahl([['band', '', 'Klebeband'], ['stege', '', 'Stege']], e.halten, w => aendere('halten', { halten: w }, 0))); return k; }) : null,
      aus ? teil(a, 'fraeser', [e.fraeser_wahl, a.d.fraeser], () => { const f = a.d.fraeser, w = WAHL.fraeser.find(x => x.id === e.fraeser_wahl), x = f || w, auto = !e.fraeser_wahl || e.fraeser_wahl === 'auto'; return kartenzeile(x ? W.dose(x.dose) : bild('fraese'), x ? x.name : 'Fräser', auto ? 'automatisch gewählt' : '', fraeser); }) : null]);
    Object.entries(a.felder).forEach(([k, [z, i]]) => { if (!z.isConnected) return; if (document.activeElement !== i) i.value = komma(wert(e, k)); z.classList.toggle('falsch', falsch.has(k)); });
    fuss(a, !e.material ? 'material' : p.length ? 'zu' : 'weiter', () => [gross('arrow-right', 'Weiter', async () => { if (!a.e.material) { material(); return; } await ruhe(a); if (A !== a) return; if (a.d.probleme.length) { const f = a.felder[a.d.probleme[0].feld]; if (f && f[0].isConnected) f[1].focus(); return; } await geh(2); })], e.material && p.length ? p[0].text : '');
  }

  // ---------------- 2: what comes on it
  const eingabe = kamera => { const i = el('input'); i.type = 'file'; i.accept = 'image/*'; i.hidden = true; if (kamera) i.setAttribute('capture', 'environment'); i.onchange = () => { const f = i.files[0]; i.value = ''; if (f) nimm(f); }; return i; };
  function regler(icon, name, min, max, step, fn, text) {
    const z = el('label', 'hl-regler'), i = el('input'), b = el('b'); i.type = 'range'; Object.assign(i, { min, max, step }); i.setAttribute('aria-label', name); z.append(icon ? bild(icon) : el('span', '', name), i, b); i.oninput = () => { fn(+i.value); if (text) b.textContent = text(+i.value); }; z.title = name; z.setze = v => { if (document.activeElement !== i || Math.abs(+i.value - v) > +step) i.value = v; b.textContent = text ? text(v) : ''; }; return z;
  }
  function neuerText() {
    const a = A, [B, H] = teilmass(a.e), g = schriften()[0]; if (a.e.texte.length > 19) { W.toast('Mehr als 20 Texte gehen nicht'); return; } merke('text' + a.undo.length); aufraeumen(a); a.e = { ...a.e, texte: [...a.e.texte, { text: '', font: g.wert, mm: Math.max(2, Math.min(12, Math.round(H / 5))), x: +(B / 2).toFixed(2), y: +(H / 2).toFixed(2), fett: false, hell: false }] }; a.text = a.e.texte.length - 1; mal(); zeichne(); const i = a.leib.querySelector('.hl-wort'); if (i) i.focus();
  }
  function malMotiv(a) {
    const e = a.e, t = a.text != null && e.texte[a.text], leer = !a.foto && !a.d.bild && !e.texte.length; if (!a.ik) { a.ik = eingabe(true); a.iw = eingabe(false); a.l.append(a.ik, a.iw); }
    if (t) { const n = teil(a, 'text', [a.text, e.texte.length], () => textblatt(a)); zeig(a.leib, [n]); n.setze(); a.fuss.hidden = true; return; }
    const quellen = [['camera', 'Kamera', () => a.ik.click()], ['image', 'Galerie', () => a.iw.click()], ['pen-line', 'Text', neuerText]];
    if (leer) { zeig(a.leib, [teil(a, 'quellen', null, () => { const g = el('div', 'vs-kacheln hl-quellen'); quellen.forEach(([i, n, fn]) => { const b = W.taste('vs-kachel', i, n, fn); b.firstChild.classList.add('vs-sym'); g.append(b); }); return g; })]); fuss(a, ''); return; }
    const f = a.foto, z = f && a.d.raster && grenzen(f), lo = z && z.ganz, hi = z && z.voll * 4, zoom = z ? teil(a, 'zoom', null, () => regler('search', 'Größe', 0, 1000, 1, v => { const f = A.foto, g = griff(f), n = grenzen(f), u = Math.log(n.voll / n.ganz) / Math.log(4 * n.voll / n.ganz) * 1000, s = Math.abs(v - u) < 22 ? n.voll : n.ganz * Math.pow(4 * n.voll / n.ganz, v / 1000); aendere('zoom', { ausschnitt: fasse(f, { s, x: g.x * s / g.s, y: g.y * s / g.s }, s < n.voll) }); })) : null;
    zeig(a.leib, [
      teil(a, 'werk', !!f, da => { const g = el('div', 'hl-werk'); [...quellen, da ? ['rotate-cw', 'Drehen', () => drehe(90)] : null].filter(Boolean).forEach(([i, n, fn]) => g.append(W.taste('', i, n, fn))); return g; }), zoom,
      f || inhalt(a) ? teil(a, 'hell', null, () => regler('sun', 'Helligkeit', -4, 4, 1, v => aendere('hell', { helligkeit: v }), v => (v > 0 ? '+' + v : String(v).replace('-', '−')))) : null,
      e.texte.length ? teil(a, 'worte', e.texte.map(x => [x.text, x.font, x.fett]), l => { const g = el('div', 'hl-worte'); l.forEach(([w, s, fett], i) => { const b = W.taste('', 'pen-line', w.slice(0, 24) || '…', () => { a.text = i; mal(); zeichne(); }); b.lastChild.style.font = RASTER.schrift({ font: s, fett }, 16); g.append(b); }); return g; }) : null]);
    if (zoom) zoom.setze(Math.round(1000 * Math.log(eng(griff(f).s, lo, hi) / lo) / Math.log(hi / lo))); const h = a.alt.get('hell'); if (h && h[1].isConnected) h[1].setze(e.helligkeit || 0);
    fuss(a, inhalt(a) ? 'weiter' : a.d.bild ? 'laedt' : '', () => [gross('arrow-right', 'Weiter', () => geh(3))]);
  }

  // words: fonts are what this device really has, each look once. The raster is made here, so what is seen is what burns
  const NAMEN = { serif: 'Klassisch', 'sans-serif': 'Schlicht', monospace: 'Schreibmaschine', cursive: 'Handschrift', casual: 'Locker', 'sans-serif-condensed': 'Schmal', 'sans-serif-smallcaps': 'Kapitälchen', 'serif-monospace': 'Alte Schreibmaschine' };
  const SCHRIFT = ['Georgia', ...Object.keys(NAMEN), 'Times New Roman', 'Baskerville', 'Didot', 'Palatino', 'Garamond', 'Arial', 'Helvetica Neue', 'Avenir Next', 'Futura', 'Gill Sans', 'Verdana', 'Trebuchet MS', 'Optima', 'Copperplate', 'American Typewriter', 'Courier New', 'Marker Felt', 'Chalkboard SE', 'Noteworthy',
    'Bradley Hand', 'Snell Roundhand', 'Zapfino', 'Papyrus', 'Segoe UI', 'Segoe Script', 'Segoe Print', 'Comic Sans MS', 'Impact', 'Roboto', 'Noto Serif', 'Dancing Script']; let DA = null;          // (vibemill's LASER_FONTS, and the names Android gives its own)
  function schriften() {
    if (DA) return DA; const g = leinwand(330, 46).getContext('2d', { willReadFrequently: true }), breite = f => { g.font = `72px ${f}`; return g.measureText('mmmmmmmmmmlliWWQ@#1').width; }, basis = ['monospace', 'serif', 'sans-serif'].map(b => [b, breite(b)]), gesehen = new Map();
    const bildvon = n => { g.fillStyle = '#fff'; g.fillRect(0, 0, 330, 46); g.fillStyle = '#000'; g.textBaseline = 'alphabetic'; g.textAlign = 'left'; g.font = RASTER.schrift({ font: n }, 30); g.fillText('Handgloves 123 äß', 2, 34); const d = g.getImageData(0, 0, 330, 46).data; let h = 7; for (let i = 0; i < d.length; i += 4) h = (h * 31 + d[i]) | 0; return h; };
    for (const n of SCHRIFT) { if (!/^(serif|sans-serif|monospace|cursive)$/.test(n) && !basis.some(([b, w]) => breite(`"${n}", ${b}`) !== w)) continue; const h = bildvon(n); if (!gesehen.has(h) || NAMEN[n] && !NAMEN[gesehen.get(h)]) gesehen.set(h, n); }
    return (DA = [...new Set(gesehen.values())].map(n => ({ wert: n, name: NAMEN[n] || n })));
  }
  function textblatt(a) {          // one text: the words, the font, how high its capitals are
    const k = el('div', 'hl-text'), jetzt = () => a.e.texte[a.text] || {}, setz = (neu, art) => aendere('t' + (art || Object.keys(neu)[0]), { texte: a.e.texte.map((t, i) => (i === a.text ? { ...t, ...neu } : t)) }), o = el('div', 'hl-wz'), i = el('input', 'hl-such hl-wort');
    i.placeholder = 'Text'; i.setAttribute('aria-label', 'Text'); i.maxLength = 120; i.enterKeyHint = 'done'; i.autocomplete = 'off'; i.oninput = () => setz({ text: i.value }); i.onkeydown = v => { if (v.key === 'Enter') i.blur(); }; const fertig = () => { aufraeumen(a); a.text = null; a.mitte = null; mal(); zeichne(); sichern(); };
    o.append(i, W.taste('hl-ok', 'check', '', fertig, 'Fertig')); const font = W.taste('hl-font', '', '', () => { const t = jetzt(), l = schriften(), da = l.some(x => x.wert === t.font) ? l : [{ wert: t.font, name: t.font }, ...l]; liste('Schrift', da.map(x => ({ wert: x.wert, name: t.text.trim() || x.name, klein: t.text.trim() ? x.name : '', an: x.wert === t.font, familie: RASTER.schrift({ font: x.wert }, 1).slice(4) })), w => setz({ font: w })); }), fn = el('span'); font.append(el('small', '', 'Schrift'), fn, bild('chevron-right'));
    const max = Math.max(20, Math.min(120, Math.round((teilmass(a.e)[1] || 60) * .9))), g = regler('', 'Größe', 2, max, .5, v => setz({ mm: v }), v => komma(v) + ' mm'), r = el('div', 'hl-werk'), fett = W.taste('', '', 'Fett', () => setz({ fett: !jetzt().fett })), hell = W.taste('', 'contrast', 'Hell', () => setz({ hell: !jetzt().hell })), mitte = W.taste('', 'move-horizontal', 'Mitte', () => setz({ x: +(teilmass(a.e)[0] / 2).toFixed(2) })), weg = W.taste('', 'trash-2', 'Weg', () => { merke('tweg' + a.undo.length); a.e = { ...a.e, texte: a.e.texte.filter((_, q) => q !== a.text) }; a.text = null; mal(); zeichne(); sichern(); });
    fett.prepend(el('b', 'hl-fett', 'F')); const zuweit = hinweis('triangle-alert', 'Ragt über den Rand: passend machen', true, () => setz(passend(a, jetzt()), 'passt' + a.undo.length)); r.append(fett, hell, mitte, weg); k.append(o, zuweit, font, g, r);          // (under the words: in sight while the keyboard is up)
    k.setze = () => { const t = jetzt(); if (document.activeElement !== i || i.value !== t.text) i.value = t.text; i.style.fontFamily = RASTER.schrift(t, 1).slice(t.fett ? 9 : 4); fn.textContent = NAMEN[t.font] || t.font; fn.style.fontFamily = i.style.fontFamily; g.setze(t.mm); zuweit.hidden = !ragt(a, [t]); [[fett, t.fett], [hell, t.hell]].forEach(([b, an]) => { b.classList.toggle('an', !!an); b.setAttribute('aria-pressed', String(!!an)); }); }; return k;
  }

  // ---------------- 3: how fine, compute, hand in
  const geaendert = a => JSON.stringify(a.e) !== a.fest || !!(a.foto && a.da && (a.da[0] !== a.foto || a.da[1] !== a.foto.grad)), frisch = a => !!(a.d.ergebnis && a.d.ergebnis.ok && !a.d.ergebnis.alt && !geaendert(a));
  const FEIN = ['Fein', 'Mittel', 'Grob'];
  function zeiten(a) {          // about how long each fineness burns
    const s = a.leib.querySelectorAll('.hl-fein small'), b = a.brand, f = a.d.dunkel && a.d.dunkel.f, t = b && f ? WAHL.feinheit.map(p => Math.max(1, RASTER.minuten(b.st, b.w, b.h, a.d.raster, f, p))) : []; s.forEach((n, i) => { n.textContent = t[i] ? 'etwa ' + W.dauer(t[i] > 90 ? Math.round(t[i] / 10) * 10 : t[i]) : ''; });
  }
  function malLasern(a) {
    const e = a.e, d = a.d, r = d.ergebnis, aus = !!e.ausfraesen, laeuft = a.rechnet ? { text: a.rechnet, prozent: a.rechnet === 'Lädt hoch' ? 2 : 1 } : d.lauf, da = frisch(a), v = d.dunkel, rf = d.fraesen, p = d.probleme; if (da && !laeuft) holVorschau(a);
    zeig(a.leib, [
      laeuft ? teil(a, 'laeuft', laeuft, x => { const c = W.karte('hl-lauf'), z = el('div', 'wk-rest'); z.append(el('b', '', x.text), el('span', '', x.rest_s ? 'noch ' + (x.rest_s < 90 ? Math.max(5, Math.round(x.rest_s / 5) * 5) + ' s' : W.dauer(x.rest_s / 60)) : '')); c.append(z, W.balken(x.prozent), el('small', '', a.rechnet ? 'Dieses Gerät' : 'Server')); c.setAttribute('role', 'status'); return c; })
        : da ? teil(a, 'da', [r.min, r.wann], () => { const c = W.karte('hl-da', W.kopf('circle-check', 'Bereit', el('small', '', r.wann))), g = el('div', 'wk-werte'); [r.min != null ? ['Laser', W.dauer(Math.max(1, r.min))] : null, aus && d.fraeser ? ['Danach', 'ausschneiden'] : null].filter(Boolean).forEach(([n, x]) => { const s = el('span'); s.append(el('small', '', n), el('b', '', x)); g.append(s); }); c.append(g); return c; })
          : r && !r.ok && !r.alt && !geaendert(a) && r.fehler.length ? r.fehler.map((x, i) => teil(a, 'f' + i, x, y => hinweis('triangle-alert', y, true, /Namen/.test(y) ? umbenennen : null))) : null,
      d.stueck && d.stueck.gelasert && !laeuft ? teil(a, 'stkweg', d.stueck.nr, n => { const c = W.karte('', W.kopf('layers', n + ' ist gelasert')); c.append(gross('check', 'Aus dem Bestand nehmen', async () => { const x = await tu('stueck_weg', { id: a.id }); if (x) { W.toast(n + ' ist aus dem Bestand', 2500); nimmAn(a, x.auftrag); } }, 'leise')); return c; }) : null,
      p.map((x, i) => teil(a, 'q' + i, x, () => hinweis('triangle-alert', x.text, true, () => geh(1)))),
      laeuft ? null : teil(a, 'fein', [e.feinheit, WAHL.feinheit], () => { const k = W.karte('', W.kopf('gauge', 'Wie fein?'), wahl(WAHL.feinheit.map((x, i) => [x, '', FEIN[i] || komma(x) + ' mm', ' ']), WAHL.feinheit.find(x => Math.abs(x - e.feinheit) < 1e-9), x => aendere('fein', { feinheit: x }, 0), 'hl-fein')); return k; }),
      laeuft || !v ? null : teil(a, 'dunkel', v, x => kartenzeile(bild('flask-conical'), 'Laserstärke', x.name + (x.wann ? ', ' + x.wann : ''), () => lasertest(e.material, e.dicke))),
      !laeuft && !da && !p.length && ragt(a, e.texte) ? teil(a, 'ragt', null, () => hinweis('triangle-alert', 'Ein Text ragt über den Rand', true, () => geh(2))) : null,
      v && v.warnung && !laeuft ? teil(a, 'warn', e.material, m => hinweis('triangle-alert', m + ' brennt anders als Holz. Erst an einem Rest probieren.', true)) : null,
      aus && da && !laeuft ? teil(a, 'nur', [rf && rf.ok, rf && rf.wann, rf && rf.fehler], () => { const c = W.karte('', W.kopf('scissors', 'Nur ausschneiden')), z = el('div', 'wk-reihe'); c.append(el('p', 'wk-hin', 'Wenn schon gelasert ist')); if (rf && !rf.ok) rf.fehler.forEach(x => c.append(hinweis('triangle-alert', x, true))); if (rf && rf.ok) z.append(gross('layers', 'Zum Auftrag', () => zumAuftrag('fraesen'), 'leise')); z.append(gross('scissors', rf && rf.ok ? 'Nochmal rechnen' : 'Rechnen', nurFraesen, 'leise')); c.append(z); return c; }) : null]);
    if (laeuft) { fuss(a, ''); return; } zeiten(a);
    if (da) fuss(a, 'da', () => [gross('layers', 'Zum Auftrag', () => zumAuftrag())]); else fuss(a, [p.length > 0, inhalt(a) || d.bild, !!r, !!(r && r.ok)], () => { const b = gross('flame', r && r.ok ? 'Neu rechnen' : r ? 'Nochmal rechnen' : 'Rechnen', rechne); b.disabled = p.length > 0 || !(inhalt(a) || d.bild); return [b]; });
  }
  async function holVorschau(a) {          // vibemill's own picture of what will be burnt
    const t = a.d.ergebnis.t; if (a.vorschau && a.vorschau.t === t) return; a.vorschau = { t, img: null }; try { const x = await fetch(adr('vorschau', a.id, '&t=' + t), { cache: 'no-store' }); if (x.ok) a.vorschau.img = await lade(await x.blob()); } catch { /* the page's own picture stays */ } if (A === a) zeichne();
  }
  async function rechne() {
    const a = A; if (a.rechnet) return; a.rechnet = 'Bild wird umgerechnet'; mal();
    try {
      if (a.d.bild && !a.foto) await a.holt; if (a.d.bild && !a.foto) throw Error('Das Bild lässt sich gerade nicht laden. Versuch es noch einmal.');          // (never without the photo that belongs on it)
      let gut = await ruhe(a); for (let n = 0; gut && geaendert(a) && n < 3; n++) gut = await ruhe(a); if (gut && geaendert(a)) throw Error('Da hat sich gerade noch etwas geändert. Versuch es noch einmal.');
      if (gut && A === a && !a.d.probleme.length) {
        const r = a.d.raster, f = a.foto && await gedreht(a.foto); await pause(40); const g = RASTER.grau(f && { q: f.img, w: f.w, h: f.h }, a.e, r, a.d.lage, r.nx, r.ny); if (!g) throw Error('Noch ist nichts drauf.');
        a.rechnet = 'Lädt hoch'; if (A === a) mal(); await hin('raster', a, '&nx=' + r.nx + '&ny=' + r.ny, g); const x = await tu('rechnen', { id: a.id }); a.welche = ''; a.vorschau = null; if (x) { a.d = x.auftrag; if (A === a) verfolge(a); }
      }
    } catch (e) { W.toast(e.message, 7000); if (A === a) { const d = await W.hol('handlaser', '&id=' + a.id); if (d.auftrag && A === a) a.d = d.auftrag; } } a.rechnet = ''; if (A === a) { mal(); zeichne(); }
  }
  async function nurFraesen() { const a = A, x = await tu('nur_fraesen', { id: a.id }); if (!x) return; a.welche = 'fraesen'; a.d = x.auftrag; mal(); verfolge(a); }
  function verfolge(a) {          // how far it is. When it is done the piece is made known, so that it stands among the CNC-Aufträge at once
    clearTimeout(a.blick2); a.blick2 = setTimeout(async () => {
      if (A !== a) return; if (document.hidden) { verfolge(a); return; } const x = await W.hol('handlaser', '&id=' + a.id); if (A !== a) return; if (!x.auftrag) { verfolge(a); return; } a.d = x.auftrag; mal(); zeichne(); if (a.d.lauf) { verfolge(a); return; }
      const r = a.welche ? a.d.fraesen : a.d.ergebnis; if (r && r.ok) { const y = await W.tu('handlaser', 'zeigen', { id: a.id, welche: a.welche || '', neu: true }); if (W.frisch) W.frisch(); if (y && A === a && !geaendert(a)) { a.d = y.auftrag; mal(); zeichne(); } } else if (a.welche && r && !r.ok) W.toast(r.fehler[0] || 'Das ging nicht.', 7000);
    }, 1200);
  }
  async function zumAuftrag(welche) { const a = A, x = await tu('zeigen', { id: a.id, welche: welche || '' }); if (x) await window.VibeFraesjob.mappe(x.mappe); }

  // ================================================================ the laser test: a strip with two rows of 16 fields; which one is seen first and which is dark enough says how strong the laser burns there
  async function lasertest(stoff, dicke) {
    if (T) return; const t = T = Object.assign(seite('Lasertest', 'hl-t', () => { T = null; }), { stoff, reihe: null, a: null, b: null, dicke: dicke || 3, streifen: null, d: null }); t.fuss = el('div', 'hl-fuss'); t.l.append(t.fuss); t.leib.append(W.leer('loader-circle', '')); t.leib.firstChild.firstChild.classList.add('vi-dreht');
    const d = await W.hol('handlaser', '&material=' + enc(stoff)); if (T !== t) return; if (!d.test) { t.leib.replaceChildren(W.leer('wifi-off', d.fehler || 'Nicht erreichbar')); t.fuss.hidden = true; return; } t.d = d.test; t.streifen = d.test.streifen; const k = d.test.dunkel; if (k) { t.reihe = k.f; t.a = k.a; t.b = k.b; } else t.reihe = d.test.wahl.streifen.reihen[0].f; t.leib.replaceChildren(); malTest();
  }
  const svg = (n, a) => { const e = document.createElementNS('http://www.w3.org/2000/svg', n); Object.entries(a).forEach(([k, v]) => e.setAttribute(k, v)); return e; };
  function streifenbild(s, t) {          // the strip as it lies there, so that the row and the field can be found on the real one
    const [B, H] = s.rohling, b = svg('svg', { viewBox: `0 0 ${B} ${H}`, class: 'hl-streifen', role: 'img', 'aria-label': 'So sieht der Streifen aus' }); b.append(svg('rect', { x: 0, y: 0, width: B, height: H, rx: 1.5, fill: `rgb(${holz(t.stoff)})` }));
    s.reihen.forEach((r, n) => { const y = H - r.y0 - s.feld[1], an = r.f === t.reihe; for (let q = 0; q <= n; q++) b.append(svg('rect', { x: 2.6 + 1.6 * q, y: y + s.feld[1] / 2 - .4, width: .8, height: .8, fill: '#2e1c10' })); s.leiter.forEach((_, i) => { const w = an && (t.a === i + 1 || t.b === i + 1); b.append(svg('rect', { x: s.x0 + i * s.teilung, y, width: s.feld[0], height: s.feld[1], class: w ? 'an' : an ? 'da' : '' })); if (n && i % 4 === 3) b.append(svg('rect', { x: s.x0 + i * s.teilung + s.feld[0] / 2 - .5, y: y + s.feld[1] + 2.5, width: 1, height: 1, fill: '#2e1c10' })); }); }); return b;
  }
  function malTest() {
    const t = T, s = t.d.wahl.streifen, da = t.streifen, frage = t.a == null ? 'Welches Feld siehst Du als Erstes?' : t.b == null ? 'Welches ist dunkel genug?' : 'Von Feld ' + t.a + ' bis Feld ' + t.b;
    const feldtaste = i => { const b = W.taste('hl-feld' + (t.a === i || t.b === i ? ' an' : t.a != null && t.b != null && i > t.a && i < t.b ? ' mit' : ''), '', String(i), () => { if (t.a == null || t.b != null || i <= t.a) { t.a = i; t.b = null; } else t.b = i; malTest(); }); if (i % 4 === 0) b.append(el('i')); return b; };
    zeig(t.leib, [
      teil(t, 'los', [da, t.b != null], () => {
        const c = W.karte('', W.kopf('flame', 'Streifen lasern', da && da.wann ? el('small', '', da.wann) : null), kartenzeile(fleck(t.stoff), t.stoff, komma(s.rohling[0]) + ' × ' + komma(s.rohling[1]) + ' mm, vom selben Brett')); c.append(da ? gross('layers', 'Zum Auftrag', () => window.VibeFraesjob.mappe(da.mappe), da.wann || t.b != null ? 'leise' : '') : gross('plus', 'Teststreifen anlegen', async () => { const x = await tu('test', { material: t.stoff, dicke: t.dicke }); if (x && T === t) { t.streifen = { mappe: x.mappe, wann: '' }; if (W.frisch) W.frisch(); malTest(); } }, t.b != null ? 'leise' : '')); return c;
      }),
      teil(t, 'felder', [t.reihe, t.a, t.b], () => { const c = W.karte('', W.kopf('pointer', 'Danach antippen'), streifenbild(s, t), wahl(s.reihen.map((r, i) => [r.f, '', i ? 'Untere Reihe' : 'Obere Reihe', i ? 'zwei Punkte' : 'ein Punkt']), t.reihe, f => { t.reihe = f; t.a = t.b = null; malTest(); }), el('p', 'hl-frage', frage)), g = el('div', 'hl-feldg'); s.leiter.forEach((_, i) => g.append(feldtaste(i + 1))); c.append(g); return c; })]);
    const b = teil(t, 'merken', [t.a, t.b, t.reihe], () => { const b = gross('check', 'Merken', async () => { if (!await tu('test_merken', { material: t.stoff, f: t.reihe, a: t.a, b: t.b })) return; W.toast('Gemerkt für ' + t.stoff, 2500); if (T === t) t.zu(); const a = A; if (a) { const x = await W.hol('handlaser', '&id=' + a.id); if (x.auftrag && A === a) { a.d = x.auftrag; mal(); zeichne(); } } else ladeListe(); }); b.disabled = t.b == null; return b; }); zeig(t.fuss, [b]);
  }

  window.VibeHandlaser = { auf, auftrag: id => auftrag(id), RASTER };
})();

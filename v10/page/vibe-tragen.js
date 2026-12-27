// vibe-tragen.js — does it hold? What the load test says about every part that carries something (werkstatt_tragen.py computes it by itself; nobody has to ask for it)
//   VibeTragen.auf()        the sheet: each part, what hangs on it, what it holds, where it would give way; the load and what a break would do can be changed, and the answer follows the finger
//   VibeTragen.zeile(weg)   one line for the page "Fertigen": the worst of them, or null. weg(): it has changed
(() => {
  'use strict';
  const S = window.VibeSchale, T = () => window.VibeTools; if (!S || window.VibeTragen) return; const { el, knopf } = S, css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-tragen.css'; document.head.append(css);
  const zahl = v => (v < 10 && Math.abs(v - Math.round(v)) > .05 ? v.toFixed(1) : String(Math.round(v))).replace('.', ','), mass = (x, n) => (x.gewicht ? zahl(n / 9.81) + ' kg' : zahl(n) + ' N'), WORT = { ja: ['circle-check', 'Hält'], knapp: ['triangle-alert', 'Zu wenig Reserve'], nein: ['circle-alert', 'Hält nicht'], offen: ['loader-circle', 'Wird gerechnet'] };
  const FOLGE = [['egal', 'Ist nur ärgerlich', 2], ['schaden', 'Geht etwas kaputt', 3], ['person', 'Kann sich jemand verletzen', 5]]; let d = null, uhr = 0, blatt = null, bilder = new Map();
  // when the load moves, the calculation stays: everything here is in proportion to it (werkstatt_tragen.py, urteil). faktor at the load n that was asked for
  const nun = (x, n) => { const faktor = x.faktor * x.n / n, zuviel = x.biegen && x.biegt * n / x.n > x.biegen * 1.05; return { faktor, z: faktor < 1 ? 'nein' : faktor < x.soll || zuviel ? 'knapp' : 'ja', biegt: x.biegt * n / x.n }; };

  // ---------------- the shape in the colours of its stress: calm grey-green where nothing happens, red where it would give way first
  const FARBEN = ['#8fa7a0', '#8dba9a', '#9cc77c', '#c3cf5c', '#ecc94b', '#f0a43a', '#ec7a30', '#e2492c', '#c11f1f'];
  function form(m, x) {
    const n = m.s.length, lo = [1e9, 1e9, 1e9], hi = [-1e9, -1e9, -1e9]; for (let i = 0; i < n; i++) for (let j = 0; j < 3; j++) { lo[j] = Math.min(lo[j], m.p[i * 3 + j]); hi[j] = Math.max(hi[j], m.p[i * 3 + j]); } const weit = hi.map((v, i) => Math.max(1e-6, v - lo[i]));
    const oben = [...m.s].sort((a, b) => a - b)[Math.floor(n * .995)] || 1, fach = FARBEN.map(() => []); for (let t = 0; t < m.t.length; t += 3) { const s = (m.s[m.t[t]] + m.s[m.t[t + 1]] + m.s[m.t[t + 2]]) / 3; fach[Math.min(FARBEN.length - 1, Math.floor(Math.pow(Math.min(1, s / oben), .8) * FARBEN.length))].push(t); }
    return { box: [lo, hi], teile: fach.map((l, f) => { const p = new Uint16Array(l.length * 9), v = new Int8Array(l.length * 12); l.forEach((t, k) => { const q = [0, 1, 2].map(c => m.t[t + c]), P = q.map(i => [0, 1, 2].map(j => m.p[i * 3 + j])), a = P[1].map((w, j) => w - P[0][j]), b = P[2].map((w, j) => w - P[0][j]), N = [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]], len = Math.hypot(...N) || 1;
      P.forEach((c, i) => { for (let j = 0; j < 3; j++) { p[k * 9 + i * 3 + j] = Math.round((c[j] - lo[j]) / weit[j] * 65535); v[k * 12 + i * 4 + j] = Math.round(N[j] / len * 127); } }); }); return { n: l.length * 3, p, v, farbe: FARBEN[f] }; }).filter(t => t.n) };
  }
  async function bild(x, wo) {
    const marke = x.teil + x.gerechnet; let b = bilder.get(marke); if (!b) { b = el('div', 'tg-bild'); bilder.set(marke, b); wo.append(b); try { const m = await T().call('tragen?netz=' + encodeURIComponent(x.teil)); const v = window.VibeDrei.form(form(m, x)); if (v) { v.cv.setAttribute('role', 'img'); v.cv.setAttribute('aria-label', x.name + ', rot ist die schwächste Stelle'); b.append(v.cv, el('span', 'tg-leg', 'Rot gibt zuerst nach')); b.zu = () => { v.zu(); }; } } catch { b.remove(); bilder.delete(marke); } } else wo.append(b);
  }

  // ---------------- one part
  const fest = new Map();          // (what is being moved right now is not overwritten by an answer that is still on its way)
  function karte(x) {
    const k = el('section', 'vp-karte tg-k'), kopf = el('div', 'tg-kopf'), zeichen = el('span', 'tg-z'), name = el('span', 'tg-n'); name.append(el('b', '', x.name), el('small', '', x.was)); kopf.append(zeichen, name, knopf('tg-weg', 'x', '', async () => { try { d = await T().call('tragen', { teil: x.teil, weg: true }); mal(); } catch (e) { T().toast(e.message, 5000); } }, x.name + ' trägt nichts')); k.append(kopf); const setzZ = z => { zeichen.className = 'tg-z ' + z; zeichen.replaceChildren(S.sym(WORT[z][0])); }; setzZ(x.z);
    if (x.z === 'offen') { k.append(el('p', 'tg-satz', x.fehler ? 'Lässt sich nicht rechnen: ' + x.fehler : d.laeuft || 'Wird gleich gerechnet')); if (x.fehler) k.append(knopf('vf-gross leise', 'refresh-cw', 'Nochmal', () => tu({ teil: x.teil, neu: true }))); return k; }
    const satz = el('p', 'tg-satz'), balken = el('div', 'tg-balken'), voll = el('i'), soll = el('span', 'tg-soll'), last = el('label', 'tg-last'), r = el('input'), wert = el('output'); balken.append(voll, soll); r.type = 'range'; r.min = 0; r.max = 100; r.step = .5; r.setAttribute('aria-label', 'Last');
    const hoch = Math.max(x.haelt, x.n) * 2.2, tief = Math.min(x.n, x.haelt) / 12, zu = n => Math.log(n / tief) / Math.log(hoch / tief) * 100, von = v => tief * Math.pow(hoch / tief, v / 100), rund = n => { const q = x.gewicht ? 9.81 : 1, v = n / q, s = v < 3 ? .1 : v < 10 ? .5 : v < 50 ? 1 : 5; return Math.max(s, Math.round(v / s) * s) * q; };
    const zeig = n => { const u = nun(x, n); setzZ(u.z); satz.replaceChildren(el('b', '', WORT[u.z][1] + (u.z === 'nein' && x.dauer ? ' auf Dauer' : '') + '.'), document.createTextNode(' Gerechnet bis ' + mass(x, x.haelt) + ', mit Reserve bis ' + mass(x, x.haelt / x.soll) + '.' + (u.biegt >= .3 ? ' Biegt sich ' + zahl(u.biegt) + ' mm.' : ''))); wert.textContent = mass(x, n); voll.style.width = Math.min(100, 100 / Math.max(u.faktor, .01)) + '%'; voll.className = u.z; soll.style.left = 100 / x.soll + '%'; };
    r.value = zu(fest.get(x.teil) || x.n); zeig(fest.get(x.teil) || x.n); r.oninput = () => { const n = rund(von(+r.value)); fest.set(x.teil, n); zeig(n); }; r.onchange = async () => { const n = fest.get(x.teil); try { d = await T().call('tragen', { teil: x.teil, n }); } catch (e) { T().toast(e.message, 5000); } fest.delete(x.teil); mal(); };
    last.append(el('span', '', 'Last'), r, wert); k.append(satz, balken, last); bild(x, k);
    const w = el('div', 'tg-folge'); w.append(el('span', '', 'Wenn es bricht')); FOLGE.forEach(([f, t]) => { const b = knopf('', '', t, () => tu({ teil: x.teil, folge: f })); b.setAttribute('aria-pressed', String(x.folge === f)); w.append(b); }); k.append(w);
    if (x.z !== 'ja') k.append(knopf('vf-gross', 'hammer', 'Stabiler machen', async e => { const b = e.currentTarget; b.disabled = true; try { await T().call('edit/frage', { teile: [x.teil], text: 'Mach dieses Teil stabiler. Es trägt: ' + x.was + ', das sind ' + zahl(x.n) + ' N mit Schwung. Gerechnet hält es ' + zahl(x.haelt) + ' N, mit Reserve sollten es ' + zahl(x.n * x.soll) + ' N sein. Die schwächste Stelle liegt bei ' + x.ort.map(zahl).join(' / ') + ' (lokale mm). Aussehen und meine Maße bleiben.' }); T().toast('Der Agent baut es ein'); if (blatt) blatt.zu(); } catch (err) { T().toast(err.message, 5000); b.disabled = false; } }));
    return k;
  }
  async function tu(was) { try { d = await T().call('tragen', was); } catch (e) { T().toast(e.message, 5000); } mal(); takt(); }

  // ---------------- the sheet
  function mal() {
    if (!blatt) return; const l = blatt.leib, y = l.scrollTop, box = el('div', 'tg-ganz'); d.teile.forEach(x => box.append(karte(x)));
    if (!d.teile.length) box.append(el('p', 'tg-leer', d.laeuft != null ? d.laeuft || 'Sieht sich die Teile an' : 'Hier trägt nichts eine nennenswerte Last'));
    const s = d.sonst.filter(x => !d.laeuft || !x.gefragt); if (d.laeuft == null && d.sonst.some(x => !x.gefragt)) box.append(knopf('vf-gross leise', 'search', 'Teile durchsehen', () => tu({ alles: true })));
    if (s.length && d.laeuft == null) { const m = el('details', 'tg-mehr'), q = el('div', 'tg-liste'); m.append(el('summary', '', 'Ein anderes Teil trägt etwas'), q); s.forEach(x => q.append(knopf('', '', x.name, () => tu({ teil: x.teil, neu: true })))); box.append(m); }
    l.replaceChildren(box); l.scrollTop = y;
  }
  async function hol() { try { d = await T().call('tragen'); } catch { /* the next look */ } return d; }
  function takt() { clearTimeout(uhr); if (blatt && d && d.laeuft != null) uhr = setTimeout(async () => { const vor = JSON.stringify(d); await hol(); if (JSON.stringify(d) !== vor && !fest.size) mal(); takt(); }, 1500); }
  async function auf() {
    if (blatt) return; blatt = S.blatt('Hält es?', () => { clearTimeout(uhr); blatt = null; bilder.forEach(b => b.zu && b.zu()); bilder = new Map(); }); blatt.box.classList.add('tg-blatt'); blatt.leib.append(el('p', 'tg-leer', '…')); if (await hol()) mal(); takt();
  }
  async function zeile() {
    if (!await hol() || !d.teile.length) return null; const x = d.teile[0], z = d.teile.length > 1 && x.z === 'ja' ? 'Hält alles' : x.z === 'ja' ? 'Hält' : x.name + ': ' + WORT[x.z][1].toLowerCase(); const b = knopf('tg-zeile ' + x.z, WORT[x.z][0], '', auf, 'Hält es?'), t = el('span'); t.append(el('b', '', x.z === 'offen' && x.fehler ? 'Belastungstest ging nicht' : z), el('small', '', x.z === 'offen' ? x.name : x.was + ' · bis ' + mass(x, x.haelt))); b.append(t, S.sym('chevron-right')); return b;
  }
  window.VibeTragen = { auf, zeile, stand: () => d };
})();

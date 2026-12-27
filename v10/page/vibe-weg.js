// vibe-weg.js — the way of a project through the workshop: what is made where, what goes on side by side, what holds up the end (werkstatt_weg.py). Time runs down the page, every lane is one that can only do one thing at a
// time: the mill, the printer, the user's hands. What stands at the same height can happen at the same time; the thick line is the longest chain.
//   VibeWeg.karte(name, da)     for the project's page: the lanes small, and what can be begun now
//   VibeWeg.auf(name)           the whole way
// A project that is only made at the mill has its whole piece in 3D with every step in it (vibe-zeit.js); the way is there beside it.
(() => {
  'use strict';
  const W = () => window.VibeWerkstatt, T = () => window.VibeTisch, el = (...a) => W().el(...a), bild = (...a) => window.VibeIcons.bild(...a), enc = encodeURIComponent, NS = 'http://www.w3.org/2000/svg', svg = (t, a) => { const n = document.createElementNS(NS, t); Object.entries(a || {}).forEach(([k, v]) => n.setAttribute(k, v)); return n; };
  const SPUR = { fraese: ['fraese', 'Fräse'], x2d: ['3d-druck', VIBE.drucker], tisch: ['hand', 'Von Hand'] }, offen = d => d.schritte.filter(s => s.z !== 'fertig');
  const zeit = s => (s.etwa ? 'Zeit offen' : s.min ? T().dauer(s.min) : ''), warte = s => (s.warten_h ? (s.warten_h >= 1 ? String(s.warten_h).replace('.', ',') + ' h' : Math.round(s.warten_h * 60) + ' min') + ' ' + T().tut(s.wort) : '');
  const stand = s => (s.z === 'laeuft' ? (s.plan ? 'Fräsplan wird gerechnet' : 'Läuft') : s.z === 'haertet' ? T().wort(s.uhr.wort)[0] + ' noch ' + T().dauer((s.uhr.bis - Date.now() / 1000) / 60) : s.z === 'frei' ? 'Jetzt möglich' : s.z === 'offen' ? 'Wird eingeplant' : s.fehlt ? 'Fehlt noch: ' + s.fehlt.join(', ') : 'Nach: ' + (s.auf || ''));
  const los = s => { const g = s.geh; if (!g) return null; return { job: () => window.VibeFraesjob.job(g.mappe, g.datei || undefined), hand: () => T().auf(g.ident), archiv: () => window.VibeArchiv.auf(g.id), schau: () => window.VibeSchau(g.schau), url: () => { location.href = g.url; } }[g.was] || null; };

  // ---------------- many plates one after the other that all lead to the same are one card
  function buendel(l) {
    const out = []; l.forEach(s => {
      const v = out[out.length - 1]; const ziel = x => l.filter(q => q.nach.includes(x.id)).map(q => q.id).join(); if (s.spur === 'x2d' && s.z === 'frei' && l.length > 14) { const g = out.find(q => q.gruppe && ziel(q.gruppe[0]) === ziel(s)); if (g) { g.gruppe.push(s); return; } out.push(Object.assign({}, s, { gruppe: [s] })); return; } out.push(s); if (v) return; });
    return out.map(s => { if (!s.gruppe) return s; if (s.gruppe.length === 1) return s.gruppe[0]; const g = s.gruppe; return Object.assign({}, s, { name: g.length + ' Platten', min: g.reduce((a, x) => a + x.min, 0), t0: Math.min(...g.map(x => x.t0)), t1: Math.max(...g.map(x => x.t1)), t2: Math.max(...g.map(x => x.t2)), weg: g.some(x => x.weg), auch: g.map(x => x.id) }); });
  }

  // ---------------- time, squeezed: an hour and a day both have to fit on the page. The same for every lane, so that the same height is the same time
  const laenge = min => 5 + 10 * Math.log2(1 + min / 12);
  function skala(l, hoch) {          // hoch(step) -> how high its card is; -> y(minute)
    const p = [...new Set(l.flatMap(s => [s.t0, s.t1, s.t2]))].sort((a, b) => a - b), d = p.slice(1).map((t, i) => laenge(t - p[i])), nr = t => p.indexOf(t);
    const streck = (a, b, soll) => { const i = nr(a), j = nr(b); if (j <= i) return; const ist = d.slice(i, j).reduce((x, y) => x + y, 0); if (ist < soll) for (let k = i; k < j; k++) d[k] *= soll / ist; };
    for (let n = 0; n < 4; n++) l.forEach(s => { const e = s.t1 > s.t0 ? s.t1 : s.t2; streck(s.t0, e, hoch(s) + 24); });
    const y = [0]; d.forEach(x => y.push(y[y.length - 1] + x)); return t => y[nr(t)];
  }

  // ---------------- the way
  let S = null;
  function auf(name) {
    if (S) S.zu(); const l = el('section', 'wk-rahmen mu wg'), k = el('header', 'wk-kopf'), t = el('b', '', 'Fertigungsweg'), leib = el('div', 'mu-leib wg-leib'), w = W().leer('loader-circle', ''); w.firstChild.classList.add('vi-dreht'); leib.append(w);
    const zu = W().schicht(() => { clearTimeout(ich.uhr); mass.disconnect(); removeEventListener('vibe:hand', lade); if (S === ich) S = null; l.remove(); }), ich = S = { name, l, leib, t, zu, uhr: 0, sig: '', breit: 0, d: null }, mass = new ResizeObserver(() => { if (S === ich && ich.d && Math.abs(leib.clientWidth - ich.breit) > 8) mal(); });
    k.append(W().taste('wk-zu', 'chevron-left', '', () => zu(), 'Zurück'), t); l.append(k, leib); document.body.append(l); mass.observe(leib); addEventListener('vibe:hand', lade); lade();
  }
  async function lade() {
    const s = S; if (!s) return; clearTimeout(s.uhr); const d = await W().hol('weg', '&name=' + enc(s.name)); if (S !== s) return;
    if (!d.weg) { if (!s.d) s.leib.replaceChildren(W().leer('wifi-off', d.fehler || 'Nicht erreichbar', '', W().taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => lade()))); }
    else { const sig = JSON.stringify([d.weg.schritte.map(x => [x.id, x.z, x.name, x.min, Math.round(x.t0 / 5), x.fehlt]), d.weg.liest]); s.d = d.weg; if (sig !== s.sig) { s.sig = sig; mal(); } }
    s.uhr = setTimeout(() => { if (S === s) lade(); }, d.weg && d.weg.vorlaeufig ? 2500 : 20000);
  }
  const ende = d => T().wann(Date.now() / 1000 + 60 * d.dauer);
  function kopfzeile(d) {
    const k = el('div', 'wg-werte'), w = (n, x) => { const s = el('span'); s.append(el('small', '', n), el('b', '', x)); k.append(s); }; if (!offen(d).length) { w('Schritte', d.gesamt + ' fertig'); return k; }
    w('Mindestens', T().dauer(d.dauer)); if (d.warten) w('davon warten', T().dauer(d.warten)); if (!d.vorlaeufig) w('Zugleich', d.zugleich > 1 ? d.zugleich + ' Stränge' : 'ein Strang'); w('Fertig', d.fertig + ' von ' + d.gesamt); return k;
  }
  // straight to the shopping list, over the current page; when it closes, what is missing is asked for anew
  const kaufen = (d, neu) => () => { if (window.VibeEinkauf && d.fehlt.pid) window.VibeEinkauf.auf(neu, d.fehlt.pid); else location.href = d.fehlt.url; };
  const fehlzeile = d => (d.fehlt ? W().karte('wg-fehlt', W().zeile(bild('shopping-cart'), d.fehlt.namen.length === 1 ? 'Fehlt noch' : d.fehlt.namen.length + ' Sachen fehlen noch', d.fehlt.namen.join(', '), bild('chevron-right'), kaufen(d, lade))) : null);
  const stueckknopf = d => (d.stuecke.length === 1 ? W().taste('wk-gross leise', 'layers', 'Ganzes Projekt', async e => { const b = e.currentTarget; b.disabled = true; if (!await window.VibeZeit.ganz({ mappe: d.stuecke[0], projekt: d.name, name: d.titel, schicht: W().schicht })) W().toast('Davon gibt es noch kein 3D', 4000); b.disabled = false; }) : null);
  function karte1(s, eng) {
    const c = el('button', 'wg-s z-' + s.z + (s.weg ? ' weg' : '') + (eng ? ' eng' : '')), k = el('span', 'wg-sk'), sym = bild(T().icon(s.art)); c.type = 'button'; if (s.farben && s.farben.length) { const f = el('i', 'wg-f'); f.style.background = s.farben[0]; k.append(sym, f); } else k.append(sym);
    if (s.wz && window.VibeFraeser) k.append(window.VibeFraeser.punkt(s.wz)); const z = zeit(s); if (z) k.append(el('small', '', z)); c.append(k, el('b', '', s.name)); if (!eng && s.unter) c.append(el('small', 'wg-u', s.unter)); if (s.z === 'haertet') c.append(el('small', 'wg-w', stand(s))); else if (s.warten_h) c.append(el('small', 'wg-w', 'danach ' + warte(s))); if (s.fehlt) c.append(el('small', 'wg-x', 'fehlt: ' + s.fehlt.join(', ')));
    c.onclick = () => zeigen(s); return c;
  }
  function plan(d) {
    const l = buendel(offen(d)), feld = el('div', 'wg-plan'); if (!l.length) return null; const B = S.leib.clientWidth - 24, n = d.spuren.length, luft = B < 500 ? 8 : 16, breit = (B - luft * (n - 1)) / n, eng = breit < 180, x = s => d.spuren.indexOf(s.spur) * (breit + luft);
    const koepfe = el('div', 'wg-spuren'); koepfe.style.gridTemplateColumns = 'repeat(' + n + ',1fr)'; koepfe.style.columnGap = luft + 'px'; d.spuren.forEach(s => { const h = el('span'); h.append(bild(SPUR[s][0]), el('b', '', SPUR[s][1])); koepfe.append(h); });
    // the cards first, to know how high they are
    const probe = el('div', 'wg-plan wg-probe'); document.body.append(probe); const karten = new Map(); l.forEach(s => { const k = karte1(s, eng); k.style.width = breit + 'px'; probe.append(k); karten.set(s, k); }); const h = new Map(l.map(s => [s, karten.get(s).offsetHeight])); probe.remove();
    const eins = new Set(l.map(s => s.teil).filter(Boolean)).size === 1; if (eins) karten.forEach((k, s) => { if (s.unter === s.teil) { const u = k.querySelector('.wg-u'); if (u) u.hidden = true; } }); l.forEach(s => { if (eins && !eng && s.unter === s.teil) h.set(s, h.get(s) - 21); });
    const y = skala(l, s => h.get(s)), linien = svg('svg', { class: 'wg-l' }), hoehe = Math.max(...l.map(s => Math.max(y(s.t2), y(s.t0) + h.get(s)))) + 24, wo = new Map(); feld.style.height = hoehe + 'px'; linien.setAttribute('width', B); linien.setAttribute('height', hoehe); feld.append(linien);
    l.forEach(s => (s.auch || [s.id]).forEach(i => wo.set(i, s)));
    // what hardens goes on under its card while the hands are free for something else: a hatched bar, wide where nothing stands beside it
    l.forEach(s => {
      const k = karten.get(s), oben = y(s.t0), unten = s.t1 > s.t0 ? Math.max(y(s.t1) - 24, oben + h.get(s)) : oben + h.get(s); k.style.left = x(s) + 'px'; k.style.top = oben + 'px'; k.style.minHeight = Math.max(h.get(s), unten - oben) + 'px'; k.dataset.id = s.id; feld.append(k);
      if (s.t2 > s.t1 + .5 || s.z === 'haertet') { const zu = y(s.t2) - 18, daneben = l.some(q => q !== s && q.spur === s.spur && q.t0 < s.t2 - .5 && q.t1 > s.t1 + .5); if (zu > unten + 6) { const b = el('i', 'wg-warte' + (daneben ? ' schmal' : '')); b.style.left = (daneben ? x(s) - luft / 2 - 2 : x(s) + 8) + 'px'; b.style.top = unten + 'px'; b.style.height = zu - unten + 'px'; b.style.width = daneben ? '4px' : breit - 16 + 'px'; feld.append(b); } }
    });
    l.forEach(s => { const o = y(s.t0), mitte = x(s) + breit / 2; [...new Set(s.linie.concat(...(s.gruppe || []).map(q => q.linie)).map(i => wo.get(i)).filter(Boolean))].sort((a, c) => a.weg - c.weg).forEach(v => { const u = Math.max(y(v.t2) - (v.t2 > v.t1 ? 18 : 24), y(v.t0) + h.get(v)), m = x(v) + breit / 2, um = Math.max(u + 6, o - 12), r = Math.min(8, (o - u) / 2 - .5, Math.abs(m - mitte) / 2), w = m < mitte ? 1 : -1, dick = s.weg && v.weg && Math.abs(v.t2 - s.t0) < 1; linien.append(svg('path', { d: m === mitte || r <= 1 ? `M${m} ${u} L${mitte} ${o}` : `M${m} ${u} V${um - r} Q${m} ${um} ${m + w * r} ${um} H${mitte - w * r} Q${mitte} ${um} ${mitte} ${um + r} V${o}`, class: (dick ? 'dick' : '') + (s.grund && s.grund.von.some(i => (v.auch || [v.id]).includes(i)) ? ' grund' : '') })); }); });
    const huelle = el('div', 'wg-huelle'); huelle.append(koepfe, el('p', 'wg-jetzt', 'Jetzt'), feld, el('p', 'wg-ende', 'Frühestens fertig ' + ende(d))); return huelle;
  }
  function mal() {
    const s = S, d = s.d, y = s.leib.scrollTop; s.breit = s.leib.clientWidth; s.t.textContent = d.titel; const fertig = d.schritte.filter(x => x.z === 'fertig');
    s.leib.replaceChildren(...[kopfzeile(d), d.liest ? W().karte('wk-hinweis', bild('loader-circle', 'vi-dreht'), el('span', '', 'Handarbeit wird eingeplant')) : null, fehlzeile(d), stueckknopf(d), fertig.length ? W().falt('wg-fertig-' + d.name, 'Erledigt · ' + fertig.length, '', () => fertig.map(x => W().zeile(bild(T().icon(x.art)), x.name, x.unter, bild('circle-check', 'wg-ok'), los(x)))) : null, offen(d).length ? plan(d) : W().karte('wk-hinweis', bild('circle-check'), el('span', '', 'Alles fertig'))].filter(Boolean)); s.leib.scrollTop = y;
  }

  // ---------------- one step: what it is, what it waits for, and the way to it
  function zeigen(s) {
    const b = W().blatt(s.name), inn = b.inn; inn.classList.add('wg-inn'); const hin = los(s);
    if (s.gruppe) { inn.append(...s.gruppe.map(x => W().zeile(x.schau ? klein(x.schau) : bild('3d-druck'), x.name, [zeit(x), x.unter].filter(Boolean).join(' · '), bild('chevron-right'), () => { b.zu(); setTimeout(los(x) || (() => {}), 120); }))); return; }
    if (s.schau && s.art !== 'giessen') { const k = el('div', 'wg-bild'); k.append(window.VibeKlein(s.schau, { gross: true, fort: () => k.remove() })); inn.append(k); }
    if (s.z === 'haertet') inn.append(T().uhr(s.uhr)); const w = el('div', 'wk-werte'), p = (n, x) => { if (!x) return; const q = el('span'); q.append(el('small', '', n), el('b', '', x)); w.append(q); };
    p('Dauer', zeit(s)); p('Danach', warte(s)); p(s.z === 'wartet' ? 'Wartet auf' : 'Stand', s.z === 'wartet' ? s.fehlt ? s.fehlt.join(', ') : s.auf : stand(s)); if (s.z === 'wartet' && s.t0) p('Frühestens', T().wann(Date.now() / 1000 + 60 * s.t0)); inn.append(w);
    if (s.grund) inn.append(W().karte('wk-hinweis', bild('link'), el('span', '', s.grund.warum))); if (s.mix) inn.append(T().becher(s.mix, s.farben)); if (s.unter && !s.mix) inn.append(el('p', 'wk-hin', s.unter));
    if (hin) { const r = el('div', 'wk-reihe'); r.append(W().taste('wk-gross', 'arrow-right', 'Öffnen', () => { b.zu(); setTimeout(hin, 120); })); inn.append(r); }
  }
  const klein = s => { const k = el('span', 'pj-klein'); k.append(window.VibeKlein(s, { fort: () => k.replaceChildren(bild('box')) })); return k; };

  // ---------------- for the project's page: the lanes small, lying; and what can be begun now
  function karte(d, neu) {
    const l = offen(d); if (d.gesamt < 2 || !l.length) return null; const makera = d.art === 'makera' && d.spuren.length < 3, k = W().karte('wg-k', W().kopf('list-ordered', 'Ablauf', el('small', '', T().dauer(d.dauer))));
    const p = [...new Set(l.flatMap(s => [s.t0, s.t1, s.t2]))].sort((a, b) => a - b), y = [0]; p.slice(1).forEach((t, i) => y.push(y[i] + laenge(t - p[i]))); const x = t => 100 * y[p.indexOf(t)] / (y[y.length - 1] || 1), b = el('button', 'wg-klein'); b.type = 'button'; b.setAttribute('aria-label', 'Fertigungsweg ansehen'); b.onclick = () => auf(d.name);
    d.spuren.forEach(sp => { const z = el('span', 'wg-kz'), r = el('span', 'wg-kr'); z.append(bild(SPUR[sp][0]), r); l.filter(s => s.spur === sp).forEach(s => { if (s.t2 > s.t1) { const w = el('i', 'w'); w.style.left = x(s.t1) + '%'; w.style.width = Math.max(.5, x(s.t2) - x(s.t1)) + '%'; r.append(w); } const q = el('i', (s.weg ? 'weg ' : '') + 'z-' + s.z); q.style.left = x(s.t0) + '%'; q.style.width = Math.max(1.6, x(s.t1) - x(s.t0) - .5) + '%'; if (s.farben && s.farben[0]) q.style.setProperty('--t', s.farben[0]); r.append(q); }); b.append(z); }); k.append(b);
    if (d.fehlt) k.append(W().zeile(bild('shopping-cart'), d.fehlt.namen.length === 1 ? 'Fehlt noch' : d.fehlt.namen.length + ' Sachen fehlen noch', d.fehlt.namen.join(', '), bild('chevron-right'), kaufen(d, neu)));
    const jetzt = l.filter(s => ['laeuft', 'haertet', 'frei'].includes(s.z)); jetzt.sort((a, c) => (c.z === 'laeuft') - (a.z === 'laeuft') || c.weg - a.weg); jetzt.slice(0, 3).forEach(s => k.append(W().zeile(bild(T().icon(s.art)), s.name, [stand(s), s.z === 'haertet' ? '' : zeit(s)].filter(Boolean).join(' · '), bild('chevron-right'), () => zeigen(s))));
    const r = el('div', 'wk-reihe'); const gz = stueckknopf(d); if (makera && gz) { gz.classList.remove('leise'); r.append(gz); } r.append(W().taste('wk-gross leise', 'list-ordered', 'Fertigungsweg', () => auf(d.name))); k.append(r); return k;
  }
  window.VibeWeg = { auf, karte };
})();

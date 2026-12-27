// vibe-fertigen.js — 🏭 how the project gets made: every part under the machine that makes it, with the reason
// (werkstatt_wege.py works it out from the design), what exists already, and one button for the next step: the slicer, vibemill, the
// board, the shopping list. Ticks remember what is bought and made. "Alles vorbereiten" is the owner's production order to the agent.
(() => {
  'use strict';
  const S = window.VibeSchale; if (!S) return;
  const { el, knopf } = S, T = () => window.VibeTools;
  const WEG = {
    druck: ['🖨', '3D-Druck', VIBE.drucker], fraesen: ['🪚', 'Fräsen', 'Carvera'], laser: ['✨', 'Lasern', 'Carvera-Laser'],
    platine: ['🟩', 'Platine', 'Kelvin'], kaufen: ['🛒', 'Kaufen', ''], hand: ['🧰', 'Von Hand', '']
  };
  const REIHE = ['druck', 'fraesen', 'laser', 'platine', 'kaufen', 'hand'];
  let host = null, d = null, mappen = [], uhr = 0, traegt = null;
  const MASCHINE = ['druck', 'fraesen', 'laser'], gewaehlt = new Set();          // (a tick there chooses parts for the next step; what is made the machines say)
  // how far a part is, in visible steps: the bars fill from left to right
  const STUFE = {
    druck: { offen: [0, 'Noch nicht geslict'], bereit: [1, 'Geslict'], geladen: [2, 'Auf dem ' + VIBE.drucker], laeuft: [2, 'Druckt'], gemacht: [3, 'gedruckt'] },
    fraesen: { offen: [0, 'Noch nicht vorbereitet'], rechnet: [0, 'Rechnet'], geplant: [1, 'Angesehen'], bereit: [2, 'Berechnet und geprüft'], geladen: [3, 'Auf der Fräse'], laeuft: [3, 'Fräst'], gemacht: [4, 'gefräst'] }
  };
  STUFE.laser = Object.assign({}, STUFE.fraesen, { laeuft: [3, 'Lasert'], gemacht: [4, 'gelasert'] });
  const minuten = s => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  function stufe(g) {
    const s = g.stand, l = s.lauf, [n, wort] = STUFE[g.weg][s.stufe] || STUFE[g.weg].offen, z = el('div', 'vf-stufe ' + s.stufe), b = el('span', 'vf-strich'), alle = g.weg === 'druck' ? 3 : 4;
    if (l && !l.fehler) {          // it is being worked on right now: which step, how long, where
      const v = el('i'); v.style.width = Math.round(l.anteil * 100) + '%'; b.className = 'vf-lauf'; b.append(v); z.append(b, el('small', '', [l.schritt, l.wo, l.anteil ? minuten(l.seit) + ' von etwa ' + minuten(l.etwa) : ''].filter(Boolean).join(' · '))); return z;
    }
    for (let i = 0; i < alle; i++) b.append(el('i', i < n ? 'an' : ''));
    const text = s.stufe === 'gemacht' ? s.zahl + '× ' + wort + (s.wie ? ' · ' + s.wie : '') : s.nein ? 'Geht so nicht' : [s.stufe === 'offen' && g.selbst ? 'Wird gleich gerechnet' : s.alt ? (g.weg === 'druck' ? 'Neue Fassung kommt gleich' : 'Form geändert') : s.laedt ? 'Wird übertragen' : wort + (s.prozent != null ? ' ' + Math.round(s.prozent) + ' %' : ''), s.jobs && s.stufe !== 'offen' ? s.jobs + ' Jobs, dazwischen gießen' : '', s.stufe === 'bereit' && g.druck ? dauer(g.druck.minuten) : '', s.zahl ? s.zahl + '× ' + STUFE[g.weg].gemacht[1] : ''].filter(Boolean).join(' · ');
    z.append(b, el('small', '', text)); if (s.nein || (l && l.fehler)) z.append(el('small', 'vf-fehl', s.nein || l.fehler)); return z;
  }
  const amGeraet = hash => '/werkstatt#mill=' + encodeURIComponent(hash);          // (vibemill's own screen, inside the workshop page)
  const offen = new Set(), zu = new Set();
  const dauer = m => (m >= 60 ? Math.floor(m / 60) + ' h ' : '') + (m % 60) + ' min';
  const komma = x => String(x).replace('.', ',');

  async function holen() {
    try { d = await T().call('fertigen'); } catch (e) { if (host) host.replaceChildren(el('p', 'vp-leer', '⚠️ ' + e.message)); return; }
    malen(); takt();
    try { const m = (await T().call('fertigen/mappen')).mappen; if (JSON.stringify(m) !== JSON.stringify(mappen)) { mappen = m; malen(); } } catch (e) { /* vibemill sleeps: the page works without */ }
  }
  const arbeitet = () => d && (d.teile.some(g => g.stand && ((g.stand.lauf && !g.stand.lauf.fehler) || g.stand.stufe === 'laeuft' || g.stand.stufe === 'rechnet' || g.stand.laedt)) || (d.druck && (d.druck.laeuft || d.druck.platten.some(p => p.stufe === 'laedt' || p.stufe === 'laeuft'))));
  function takt() { clearTimeout(uhr); if (host && d) uhr = setTimeout(nachsehen, arbeitet() ? 2000 : 12000); }          // (what is worked out by itself appears without a touch)
  async function nachsehen() { if (!host) return; if (document.hidden) { uhr = setTimeout(nachsehen, 4000); return; } const alt = JSON.stringify(d); try { d = await T().call('fertigen'); } catch { uhr = setTimeout(nachsehen, 5000); return; } if (JSON.stringify(d) !== alt) malen(); takt(); }
  const istRund = g => !!(window.VibeRund && (g.rundum || (g.cam && g.cam.rundum)));          // (on the 4th axis: the user is asked first how thick the bar stock is, each part on its own sheet)
  async function anDieFraese(teile) {          // the checked plans become jobs at the mill; each row shows how far it is
    for (const g of teile) { try { await T().call('cam/abgeben', { teil: g.ids[0] }); gewaehlt.delete(g.key); } catch (e) { T().toast(e.message, 7000); } }
    try { d = await T().call('fertigen'); } catch { /* the next look */ } malen(); takt();
  }
  function anDerFraese() {          // this project's workpieces in vibemill: what is next, how far it is, one tap to it
    const k = el('section', 'vp-karte vf-weg'), kopf = el('div', 'vf-wkopf'), t = el('span'), offen = mappen.reduce((n, m) => n + m.rest, 0);
    t.append(el('b', '', 'An der Fräse'), el('small', '', offen ? offen + (offen === 1 ? ' Job offen' : ' Jobs offen') : 'Alles gefräst')); kopf.append(el('span', 'vp-bsym', '🪚'), t); k.append(kopf);
    mappen.forEach(m => {
      const a = el('a', 'vf-mappe'), b = el('span', 'vf-mbild'), x = el('span'), n = m.naechster; a.href = amGeraet('#/job?mappe=' + encodeURIComponent((n && n.mappe) || m.id) + (n && n.datei ? '&datei=' + encodeURIComponent(n.datei) : ''));
      if (m.bild) b.append(window.VibeKlein({ mappe: m.id, klein: m.bild, v: m.bv })); else b.append(S.sym('box'));
      x.append(el('b', '', m.teil || m.titel), el('small', '', m.frage ? 'Neues oder gleiches Brett?' : !m.rest ? 'Fertig' : [m.fertig + ' von ' + m.gesamt, n && n.voll, n && n.min ? dauer(n.min) : ''].filter(Boolean).join(' · '))); if (n && n.wz) { const w = el('small', 'vf-wz'); w.append(window.VibeFraeser(n.wz)); x.append(w); }
      a.append(b, x, S.sym('chevron-right')); k.append(a);
    }); return k;
  }
  // ---- the boards of the project: the model may have none of their parts, and still there is something to make (board and order are shown instead of "Noch nichts zu fertigen")
  const zurPlatine = b => { const P = window.VibePlatine; if (!P) { document.getElementById('vt-platine').click(); return; } if (b) P.state().brett = b.name; P.open(); };          // (it lies over the page: the way back leads here again)
  function platinen(l) {
    const k = el('section', 'vp-karte vf-weg'), kopf = el('div', 'vf-wkopf'), t = el('span'), offen = l.filter(b => !fertig(b));
    t.append(el('b', '', l.length > 1 ? 'Platinen' : 'Platine'), el('small', '', [...new Set(l.map(b => b.titel).filter(Boolean))].join(', '))); kopf.append(el('span', 'vp-bsym', '🟩'), t); k.append(kopf);
    l.forEach(b => {
      const f = b.fertigung || {}, z = knopf('vf-mappe', '', '', () => zurPlatine(b), b.sagt + ' ansehen'), i = el('span', 'vf-mbild'), x = el('span'), stand = f.z === 'laeuft' ? f.schritt : f.z === 'fehler' ? f.text : f.z !== 'fertig' ? 'Noch nicht vorbereitet' : f.alt || f.art !== b.art ? 'Seitdem geändert' : f.art === 'fraesen' ? 'Auftrag für die Fräse ist da' : 'Bestellpaket ist da';
      i.append(b.bild ? window.VibeKlein.aus('/p/' + S.pid + '/vibe/platine/bild/studio.png?brett=' + encodeURIComponent(b.name) + '&t=' + b.bild) : S.sym('🟩')); const mass = b.groesse.map(komma).join(' × ') + ' mm', n = b.teile + (b.teile === 1 ? ' Teil' : ' Teile'), allein = l.length === 1 && b.sagt === 'Platine'; x.append(el('b', '', allein ? mass : b.sagt), el('small', '', allein ? n : mass + ' · ' + n), el('small', '', stand)); z.append(i, x, S.sym('chevron-right')); k.append(z);
    });
    if (offen.length) k.append(knopf('vf-gross', '🟩', offen.length === 1 && l.length > 1 ? offen[0].sagt + ' öffnen' : 'Platine öffnen', () => zurPlatine(offen[0]))); return k;
  }
  const fertig = b => { const f = b.fertigung || {}; return f.z === 'laeuft' || f.z === 'fertig' && !f.alt && f.art === b.art; };
  async function haken(g, an) {
    g.fertig = an; malen();
    try { await T().call('fertigen', { haken: g.key, an }); } catch (e) { g.fertig = !an; malen(); T().toast('⚠️ ' + e.message); }
  }
  function zeigen(ids) { S.geh('modell'); setTimeout(() => window.BoardViewer && BoardViewer.select(ids.length === 1 ? ids[0] : ids[0]), 60); }
  function andererWeg(g) {          // (a change of the design: corners, walls, material. The agent makes it)
    const b = S.blatt('Anderer Weg'), r = el('div', 'vs-kacheln');
    b.leib.append(el('p', 'vs-stand', g.name)); b.leib.append(r);
    REIHE.filter(w => w !== g.weg).forEach(w => r.append(knopf('vs-kachel', WEG[w][0], WEG[w][1], async () => {
      b.zu();
      try { await T().call('edit/frage', { text: 'Dieses Teil bitte lieber ' + { druck: 'drucken', fraesen: 'fräsen', laser: 'lasern', platine: 'als Platine machen', kaufen: 'kaufen', hand: 'von Hand machen' }[w] + '. Pass Form und Material dafür an.', teile: g.ids.slice(0, 1) }); T().toast('✨ Der Agent stellt es um'); } catch (e) { T().toast('⚠️ ' + e.message, 5000); }
    })));
  }
  function teil(g) {
    const maschine = MASCHINE.includes(g.weg), an = maschine ? gewaehlt.has(g.key) : !!g.fertig, z = el('div', 'vf-teil' + (g.fertig && !maschine ? ' fertig' : '')), kopf = el('div', 'vf-kopf' + (maschine ? ' maschine' : '')), box = el('button', 'vf-haken' + (maschine ? ' wahl' : ''), an ? '✓' : '');
    box.type = 'button'; box.setAttribute('role', 'checkbox'); box.setAttribute('aria-checked', String(an)); box.setAttribute('aria-label', g.name + (maschine ? ' auswählen' : g.weg === 'kaufen' ? ' habe ich' : ' ist gemacht')); box.onclick = maschine ? () => { if (an) gewaehlt.delete(g.key); else gewaehlt.add(g.key); malen(); } : () => haken(g, !g.fertig);
    const mitte = el('button', 'vf-mitte'); mitte.type = 'button';
    mitte.append(el('b', '', (g.ids.length > 1 && !g.eins ? g.ids.length + '× ' : '') + g.name), el('small', '', [g.typ && !g.name.includes(g.typ.split(' ').pop()) ? g.typ : '', g.material, g.mass && g.weg !== 'kaufen' ? g.mass.map(komma).join(' × ') + ' mm' : ''].filter(Boolean).join(' · ')));
    if (g.stand) mitte.append(stufe(g));
    kopf.append(box, mitte); z.append(kopf);
    g.warnungen.filter(w => !w.oben).forEach(w => z.append(el('p', 'vf-warn ' + w.stufe, (w.stufe === 'stopp' ? '⛔ ' : '⚠️ ') + w.text)));
    const mehr = el('div', 'vf-mehr'); mehr.hidden = !offen.has(g.key);
    mehr.append(el('p', '', g.warum));
    const knoepfe = el('div', 'vf-kn');
    if (g.weg === 'druck') knoepfe.append(knopf('vs-ibtn', '🖨', 'Slicer', () => VibeSlicer.auf({ teile: g.ids })));
    if (g.weg === 'fraesen') {
      knoepfe.append(knopf('vs-ibtn', 'spline', 'Fräsplanung', () => (istRund(g) ? VibeRund : VibeCam).auf({ teil: g.ids[0], name: g.name })));
      if (g.vibemill && g.vibemill.link) { const a = el('a', 'vs-ibtn', '🪚 CNC-Auftrag'); a.href = amGeraet(g.vibemill.link.slice(g.vibemill.link.indexOf('#'))); knoepfe.append(a); }
      if (g.stand.knopf) knoepfe.append(knopf('vs-ibtn', '🪚', 'An die Fräse', () => istRund(g) ? VibeRund.auf({ teil: g.ids[0], name: g.name }) : anDieFraese([g])));
    }
    if (g.weg === 'platine') knoepfe.append(knopf('vs-ibtn', '🟩', 'Platine', () => zurPlatine()));
    if (g.url) { const a = el('a', 'vs-ibtn', '🔗 ' + g.urlname); a.href = g.url; a.target = '_blank'; a.rel = 'noopener noreferrer'; knoepfe.append(a); }
    knoepfe.append(knopf('vs-ibtn', '📐', 'Zeigen', () => zeigen(g.ids)));
    knoepfe.append(knopf('vs-ibtn', '🔀', 'Anderer Weg', () => andererWeg(g)));
    mehr.append(knoepfe); z.append(mehr);
    mitte.setAttribute('aria-expanded', String(!mehr.hidden));
    mitte.onclick = () => { mehr.hidden = !mehr.hidden; if (mehr.hidden) offen.delete(g.key); else offen.add(g.key); mitte.setAttribute('aria-expanded', String(!mehr.hidden)); };
    return z;
  }
  function liste(teile) {          // the shopping list as text: into any notes app or shop search
    const t = teile.filter(g => !g.fertig).map(g => (g.ids.length > 1 && !g.eins ? g.ids.length + '× ' : '') + g.name + (g.typ && !g.name.includes(g.typ) ? ' (' + g.typ + ')' : '')).join('\n');
    const fertig = () => T().toast('🛒 Liste kopiert');
    if (navigator.share && matchMedia('(pointer:coarse)').matches) navigator.share({ title: 'Einkaufsliste', text: t }).catch(() => {});
    else if (navigator.clipboard) navigator.clipboard.writeText(t).then(fertig, () => T().toast('⚠️ Kopieren nicht erlaubt'));
  }
  // ---- the print plates: sliced before they are requested, so one button is left
  const PSTUFE = { bereit: ['circle-check', 'Geslict'], wartet: ['clock', 'Lädt, sobald der ' + VIBE.drucker + ' an ist'], laedt: ['upload', 'Lädt'], geladen: ['3d-druck', 'Liegt auf dem ' + VIBE.drucker], laeuft: ['play', 'Druckt'], gemacht: ['circle-check', 'Gedruckt'] };
  function plattenzeile(p) {
    const z = knopf('vf-platte ' + p.stufe, '', '', () => VibeSlicer.auf({ datei: p.datei }), p.name + ' ansehen'), b = el('span', 'vf-pbild'), wie = { fort: () => i.replaceWith(S.sym('layers')) }, i = p.schau ? window.VibeKlein(p.schau, wie) : window.VibeKlein.aus('/p/' + S.pid + '/vibe/slicer/bild?frei=1&datei=' + encodeURIComponent(p.datei) + '&v=' + p.v, true, wie), t = el('span', 'vf-pt'), [icon, wort] = PSTUFE[p.stufe], f = el('small', 'vf-pf'), s = el('small', 'vf-ps');
    b.append(i);
    p.filamente.forEach(x => { const q = el('span', ''), k = el('i', 'vf-dose'); k.style.background = x.farbe || '#9aa0a6'; q.append(k, x.name); f.append(q); });
    s.append(S.sym(icon), wort + (p.stufe === 'laedt' && p.prozent != null ? ' ' + p.prozent + ' %' : p.stufe === 'laeuft' && p.prozent != null ? ' ' + Math.round(p.prozent) + ' %' : p.stufe === 'gemacht' && p.zahl > 1 ? ' ' + p.zahl + '×' : ''));
    t.append(el('b', '', [p.nr != null ? String(p.nr).padStart(2, '0') : '', p.name, p.fassung > 1 ? 'v' + p.fassung : ''].filter(Boolean).join(' ')), f, el('small', '', [p.stueck > 1 ? p.stueck + ' Teile' : '', p.minuten ? dauer(p.minuten) : '', p.gramm ? komma(Math.round(p.gramm)) + ' g' : ''].filter(Boolean).join(' · ')));
    if (p.warum) t.append(el('small', 'vf-pw', p.warum)); t.append(s);
    p.filamente.filter(x => x.fehlt || x.knapp != null).forEach(x => t.append(el('small', 'vf-pfehlt', x.fehlt ? x.name + ' fehlt' : 'Nur noch ' + x.knapp + ' g ' + x.name)));
    z.append(b, t, S.sym('chevron-right')); return z;
  }
  function platten(leib) {          // what is ready, what is being worked out, and the one button
    const q = d.druck; if (!q) return false; const bereit = q.platten.filter(p => p.stufe === 'bereit'), fehler = (d.selbst || {}).fehler || [];
    q.platten.forEach(p => leib.append(plattenzeile(p)));
    if (q.laeuft) { const z = el('div', 'vf-slict'); z.append(S.sym('loader-circle'), el('span', '', (q.laeuft.slict ? 'Slict ' + q.laeuft.was + (q.laeuft.von > 1 ? ' (' + q.laeuft.n + ' von ' + q.laeuft.von + ')' : '') : q.laeuft.was) + ' · ' + minuten(q.laeuft.seit))); z.firstChild.classList.add('vi-dreht'); leib.append(z); }
    else if (q.offen.length && !fehler.length && d.ruht) leib.append(knopf('vf-gross leise', 'layers', 'Alle slicen', async () => { try { d = await T().call('fertigen/nochmal', {}); malen(); takt(); } catch (e) { T().toast(e.message, 5000); } }));          // (taken over as it was, finished: worked out when requested)
    else if (q.offen.length && !fehler.length) { const z = el('div', 'vf-slict'); z.append(S.sym('clock'), el('span', '', q.offen.length === 1 ? q.offen[0] + (q.neu ? ': neue Fassung wird gleich geslict' : ' wird gleich geslict') : q.offen.length + ' Teile werden gleich geslict')); leib.append(z); }
    if (!q.laeuft && fehler.length) { fehler.forEach(t => leib.append(el('p', 'vf-warn alle', t))); leib.append(knopf('vf-gross leise', 'refresh-cw', 'Nochmal', async () => { try { d = await T().call('fertigen/nochmal', {}); malen(); takt(); } catch (e) { T().toast(e.message, 5000); } })); }
    if (bereit.length) leib.append(knopf('vf-gross', '3d-druck', bereit.length > 1 ? 'Alle ' + bereit.length + ' auf den ' + VIBE.drucker : 'Auf den ' + VIBE.drucker, () => aufDenDrucker(bereit)));
    return q.platten.length > 0;
  }
  async function aufDenDrucker(l) {
    const n = d.druck.drucker || {}; if (n.fehlt === 'code' && window.VibeLaden) { VibeLaden.verbinden(() => aufDenDrucker(l)); return; }
    try { d = await T().call('fertigen/laden', { dateien: l.map(p => p.datei) }); T().toast(n.an ? 'Geht auf den ' + VIBE.drucker + ', Start am Drucker' : 'Lädt von selbst, sobald der ' + VIBE.drucker + ' an ist', 4000); malen(); takt(); } catch (e) { T().toast(e.message, 7000); }
  }
  function abschnitt(w, teile) {
    const k = el('section', 'vp-karte vf-weg'), fertig = teile.filter(g => g.fertig).length, kopf = el('button', 'vf-wkopf'), leib = el('div', 'vf-wleib');
    kopf.type = 'button';
    const t = el('span'); t.append(el('b', '', WEG[w][1]), el('small', '', [WEG[w][2], teile.length + (teile.length === 1 ? ' Teil' : ' Teile'), fertig ? fertig + (w === 'druck' ? ' gedruckt' : w === 'fraesen' ? ' gefräst' : w === 'kaufen' ? ' da' : ' fertig') : ''].filter(Boolean).join(' · ')));
    kopf.append(el('span', 'vp-bsym', WEG[w][0]), t, el('span', 'vf-pfeil', '⌄'));
    const alleFertig = fertig === teile.length; leib.hidden = zu.has(w) || (alleFertig && !zu.has('auf:' + w));
    kopf.setAttribute('aria-expanded', String(!leib.hidden));
    kopf.onclick = () => { leib.hidden = !leib.hidden; if (leib.hidden) { zu.add(w); zu.delete('auf:' + w); } else { zu.delete(w); zu.add('auf:' + w); } kopf.setAttribute('aria-expanded', String(!leib.hidden)); };
    k.append(kopf);
    const gleich = new Map(); teile.forEach(g => g.warnungen.forEach(x => { if (x.stufe !== 'stopp') gleich.set(x.text, (gleich.get(x.text) || 0) + 1); }));          // (the same hint on three parts: once, on top)
    teile.forEach(g => g.warnungen.forEach(x => { x.oben = gleich.get(x.text) > 2; }));
    gleich.forEach((n, t) => { if (n > 2) leib.append(el('p', 'vf-warn alle', '⚠️ ' + n + ' Teile: ' + t)); });
    if (w === 'druck') {
      const da = platten(leib), ziel = da ? el('details', 'vf-alle') : leib; if (da) { ziel.open = offen.has('druck:teile'); ziel.ontoggle = () => { if (ziel.open) offen.add('druck:teile'); else offen.delete('druck:teile'); }; ziel.append(el('summary', '', teile.length + (teile.length === 1 ? ' Teil' : ' Teile'))); }
      const stoffe = new Map(); teile.forEach(g => { const s = g.material || 'Filament offen'; if (!stoffe.has(s)) stoffe.set(s, []); stoffe.get(s).push(g); });
      stoffe.forEach((gs, s) => {
        if (stoffe.size > 1) ziel.append(el('h4', 'vf-stoff', s));
        gs.forEach(g => ziel.append(teil(g)));
      });
      const geht = teile.filter(g => !g.warnungen.some(x => x.stufe === 'stopp')), wahl = geht.filter(g => gewaehlt.has(g.key)), offenT = wahl.length ? wahl : geht.filter(g => !g.fertig);
      if (offenT.length) ziel.append(knopf('vf-gross leise', '🖨', wahl.length ? wahl.length + ' in den Slicer' : 'Selbst slicen', () => VibeSlicer.auf({ teile: offenT.flatMap(g => g.ids) })));
      if (da) leib.append(ziel);
    } else {
      teile.forEach(g => leib.append(teil(g)));
      if (w === 'kaufen' && teile.some(g => !g.fertig)) leib.append(knopf('vf-gross', '🛒', 'Einkaufsliste', () => (window.VibeEinkauf ? VibeEinkauf.auf() : liste(teile))));
      if (w === 'fraesen') leib.append(knopf('vf-gross leise', 'spline', 'Fräsplanung', () => VibeCam.wahl(teile.map(g => ({ teil: g.ids[0], name: g.name, rundum: istRund(g), plan: g.cam })))));
      if (w === 'fraesen' && d.vibemill) {          // (computed and checked by itself: one button is left, as with the prints)
        const geht = teile.filter(g => g.stand.knopf && !istRund(g) && !(g.stand.lauf && !g.stand.lauf.fehler)), wahl = geht.filter(g => gewaehlt.has(g.key)), nun = wahl.length ? wahl : geht;
        if (nun.length) leib.append(knopf('vf-gross', '🪚', nun.length === 1 ? 'An die Fräse' : 'Alle ' + nun.length + ' an die Fräse', () => anDieFraese(nun)));
      }
      if (w === 'platine') leib.append(knopf('vf-gross', '🟩', 'Platine öffnen', () => zurPlatine()));
    }
    k.append(leib); return k;
  }
  function malen() {
    if (!host || !d) return;
    const seite = el('div', 'vp vfa'), y = host.scrollTop, n = d.teile.length, bretter = d.bretter || [];
    if (!n && !bretter.length && !mappen.length) {
      const l = el('section', 'vp-start'); l.append(el('span', 'vs-leer-sym', '🏭'), el('b', '', 'Noch nichts zu fertigen'), knopf('vs-gross', '', 'Zum Plan', () => S.geh('plan')));
      seite.append(l); host.replaceChildren(seite); return;
    }
    const gemacht = d.teile.filter(g => g.fertig).length, kopf = el('section', 'vf-oben'), balken = el('div', 'vf-balken'), voll = el('i');
    voll.style.width = Math.round(100 * gemacht / (n || 1)) + '%'; balken.append(voll);
    const stopp = d.teile.filter(g => g.warnungen.some(w => w.stufe === 'stopp'));
    kopf.append(el('b', '', gemacht + ' von ' + n + ' erledigt'), balken);
    if (stopp.length) kopf.append(el('p', 'vf-warn stopp', '⛔ ' + (stopp.length === 1 ? stopp[0].name + ' geht so nicht' : stopp.length + ' Teile gehen so nicht')));
    if (n) seite.append(kopf);
    if (n && window.VibeTragen) { if (!traegt) traegt = el('div', 'vf-traegt'); seite.append(traegt); VibeTragen.zeile().then(z => { if (traegt) traegt.replaceChildren(...(z ? [z] : [])); }); }          // (does what carries something hold: vibe-tragen.js)
    const gibt = new Map(REIHE.map(w => [w, d.teile.filter(g => g.weg === w)]));
    if (!gibt.get('platine').length && bretter.length) seite.append(platinen(bretter));
    if (mappen.some(m => m.fertig < m.gesamt)) seite.append(anDerFraese());
    REIHE.forEach(w => { if (gibt.get(w).length) seite.append(abschnitt(w, gibt.get(w))); });
    if (mappen.length && !mappen.some(m => m.fertig < m.gesamt)) seite.append(anDerFraese());
    if (d.film) { const k = el('section', 'vp-karte vf-weg'); k.append(knopf('vf-gross leise', 'video', d.film.filme ? 'Projektvideo' : 'Projektvideo aus ' + d.film.n + ' Aufnahmen', () => { location.href = '/werkstatt#projektvideo=' + encodeURIComponent(d.film.projekt); })); n && gemacht === n ? kopf.after(k) : seite.append(k); }          // (one film of everything its jobs filmed; at the top once all is made)
    const fuss = el('div', 'vp-fuss'); if (n) fuss.append(knopf('vp-bauen leise', 'file-text', 'Zeichnungen und Anleitung', () => T().produktion()));          // (slicing and computing come by themselves: this is what the agent still makes)
    host.replaceChildren(seite, ...(n ? [fuss] : [])); host.scrollTop = y;
  }
  window.VibeFertigen = { holen };
  const platte = (location.hash.match(/platte=([^&]+)/) || [])[1];
  if (platte) addEventListener('load', () => { const aendern = /&neu=1/.test(location.hash); history.replaceState(history.state, '', location.hash.replace(/&(platte|neu)=[^&]+/g, '')); VibeSlicer.auf({ datei: decodeURIComponent(platte), aendern }); }, { once: true });
  S.station('fertigen', { zeigen(h) { host = h; h.replaceChildren(el('p', 'vp-leer', '…')); if (d) malen(); holen(); }, weg() { host = null; clearTimeout(uhr); } });
})();

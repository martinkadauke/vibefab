// vibe-dateien.js — what lies on the machines: the mill's card and the printer's stick, one page for both (werkstatt_dateien.py), laid out alike so it is consistent.
// On top how much lies there and what of it can go, then what is on its way, then the files by piece or project. A long press or "Auswählen" picks several.
// One question before anything is deleted, none else; while the machine works or is off, the decision waits, and the page says so.
//   VibeDateien.auf('fraese' | 'drucker')     the page over the workshop            VibeDateien.karte(kurz, machine)     the card in the tab
(() => {
  'use strict';
  const M = {
    fraese: { titel: 'Auf der Fräse', icon: 'fraese', leer: 'Nichts auf der Fräse', her: 'Auf die Fräse laden', offen: 'noch nicht gefräst', sie: 'sie', name: 'die Fräse' },
    drucker: { titel: 'Auf dem Drucker', icon: '3d-druck', leer: 'Nichts auf dem Drucker', her: 'Auf den Drucker laden', offen: 'noch nicht gedruckt', sie: 'er', name: 'der Drucker' }
  };
  const Z = { laeuft: ['play', 'an'], fertig: ['circle-check', 'gut'], bereit: ['circle', ''], offen: ['circle', ''], schlecht: ['circle-alert', 'warn'], ueber: ['circle-dot', ''], rest: ['history', ''], unbekannt: ['circle-help', ''] };
  const VIELE = 15;          // (from so many files on there is a search field)
  let W = null, E = null, uhr = 0, suchuhr = 0;
  const mb = b => (b >= 1e9 ? (b / 1e9).toFixed(1).replace('.', ',') + ' GB' : b >= 9.95e6 ? Math.round(b / 1e6) + ' MB' : b >= 1e5 ? (b / 1e6).toFixed(1).replace('.', ',') + ' MB' : Math.max(1, Math.round(b / 1e3)) + ' KB');
  const viele = n => n + (n === 1 ? ' Datei' : ' Dateien'), nn = f => (f.nr != null ? String(f.nr).padStart(2, '0') + ' ' : '') + f.name, tag = t => new Date(t * 1000).toLocaleDateString('de-DE', { day: 'numeric', month: 'short' }).replace(/\.$/, '');
  const wann = (m, warum) => 'sobald ' + (/ aus$|antwortet nicht/.test(warum || '') ? M[m].name + ' an ist' : /arbeitet|lädt|beschäftigt/.test(warum || '') ? 'die Fräse steht' : 'es geht'), norm = s => String(s || '').toLowerCase().replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue').replace(/ß/g, 'ss').replace(/[\s_.–-]+/g, ''), summe = l => l.reduce((a, f) => a + f.bytes, 0), nurhier = f => !f.server && !f.alt;
  const el = (...a) => W.el(...a), K = s => 'vd-' + E.m + '-' + s, alle = () => (E.b && E.b.gruppen ? E.b.gruppen.flatMap(g => g.dateien.map(f => [f, g])) : []);

  const gehn = (a, m) => viele(a.n - a.fertig) + (a.n - a.fertig === 1 ? ' geht weg, ' : ' gehen weg, ') + wann(m, a.wartet);

  // ---------------- pictures and small parts
  const adr = (was, q) => '/werkstatt/bild?was=' + was + '&' + new URLSearchParams(q);
  const gbild = g => (!g.bild ? '' : E.m === 'fraese' ? adr('stueck', { mappe: g.id, name: g.bild, v: g.v, frei: 1 }) : adr('druckdatei', { d: g.bild, v: g.v, frei: 1 }));
  const fbild = (f, g, gross) => { const mehr = { frei: gross ? 'gross' : 1 }; return E.m === 'drucker' ? (f.bild ? adr('druckdatei', { d: f.bild, v: f.v, ...mehr }) : '') : f.datei && g.bild ? adr('stueck', { mappe: g.id, name: 'ergebnis_' + f.datei.slice(0, -3) + '_schraeg.png', v: g.v, ...mehr }) : ''; };
  function thumb(c, url) { const s = el('span', c), icon = M[E.m].icon, leer = () => s.append(W.bild(icon)); if (!url) { leer(); return s; } const i = window.VibeKlein.aus(url, true, { fort: () => { i.remove(); leer(); } }); s.append(i); return s; }
  const lage = (z, text) => { const [i, c] = Z[z] || Z.offen, s = el('span', 'vd-lage ' + c); s.append(W.bild(i), el('span', '', text)); return s; }, haken = () => { const i = el('i', 'vd-ha'); i.append(W.bild('check')); return i; };
  const setz = (box, l) => { l = l.filter(Boolean); if (l.length !== box.children.length || l.some((n, i) => n !== box.children[i])) { const y = E.leib.scrollTop; box.replaceChildren(...l); E.leib.scrollTop = y; } };

  // ---------------- asking and ordering
  const nimmauf = d => { if (E && d && !d.gleich) { E.b = d; male(); } };          // (gleich: nothing new since the last look)
  async function tu(was, mehr) { const m = E.m, d = await W.tu('dateien', was, Object.assign({ maschine: m }, mehr)); if (d && E && E.m === m) { nimmauf(d.dateien); bald(); } return d && d.dateien; }
  async function lade(auf) {
    clearTimeout(uhr); if (!E) return; const m = E.m, d = await W.hol('dateien', '&maschine=' + m + (auf ? '&auf=1' : '') + (E.b && E.b.sig ? '&sig=' + E.b.sig : '')); if (!E || E.m !== m) return;
    if (d.dateien) nimmauf(d.dateien); else if (!E.b) setz(E.leib, [W.leer('wifi-off', d.fehler || 'Nicht erreichbar', '', W.taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => lade(true)))]); bald();
  }
  function bald() { clearTimeout(uhr); if (!E || document.hidden) return; const b = E.b || {}, u = b.unterwegs; uhr = setTimeout(() => lade(), b.liest || (b.arbeit && !b.arbeit.wartet) || (u && u.prozent != null) ? 2000 : 10000); }

  // ---------------- the page from top to bottom
  function male() {
    const b = E.b, l = [], alt = b.gelesen ? Math.floor((Date.now() / 1000 - b.gelesen) / 300) : 0; neues(b); E.plus.hidden = !b.da; E.waehl.hidden = !b.da || !b.gruppen.length;
    if (b.da) l.push(hinweis(b), b.gruppen.length ? W.teil(K('platz'), [b.platz, b.aufraeumen, b.liest, alt], () => platz(E.b)) : null); else l.push(W.teil(K('fort'), [b.grund, b.liest, b.netz, b.strom], () => fort(E.b)));
    if (b.arbeit) l.push(W.teil(K('arbeit'), b.arbeit, arbeit)); if (E.blieb) l.push(W.teil(K('blieb'), E.blieb, blieb)); if (b.unterwegs || b.laden) l.push(W.teil(K('weg'), [b.unterwegs, b.laden], ([u, x]) => unterwegs(u, x)));
    if (b.da) l.push(...(b.gruppen.length ? [b.platz.n >= VIELE || E.such ? E.leiste : null, E.liste] : [W.teil(K('leer'), null, () => W.leer(M[E.m].icon, M[E.m].leer, '', W.taste('wk-gross', 'plus', 'Laden', dazu)))]));
    setz(E.leib, l); if (b.da) liste(); zeigWahl();
  }
  function neues(b) {          // (an order came to its end while the page is open)
    const e = b.ergebnis; if (E.gesehen === undefined) { E.gesehen = e ? e.id : null; return; } if (!e || e.id === E.gesehen) return; E.gesehen = e.id; W.toast(e.text, 3500); E.blieb = e.bleibt.length ? e.bleibt : null;
  }
  const einschalten = b => (b.strom ? W.taste('wk-gross', 'power', 'Einschalten', async e => { e.currentTarget.disabled = true; if (await W.tu('geraete', 'an', { id: b.strom })) W.toast('Geht an'); setTimeout(() => lade(true), 2500); }) : null);
  const code = n => (n && window.VibeLaden ? window.VibeLaden.karte(n, () => lade(true)) : null);          // (the printer's access code is missing or no longer right: vibe-laden.js asks for it)
  function hinweis(b) {
    const c = W.teil(K('code'), b.netz, code); if (c) return c;
    if (!b.aus && !(b.warum && E.m === 'drucker')) return null;          // (that the mill works is no news here)
    return W.teil(K('hin'), [b.warum, b.strom, b.aus], () => { const k = W.karte('vd-aus', W.bild(b.aus ? 'power' : 'wifi-off'), el('b', '', b.warum)), t = b.aus && einschalten(b); if (t) k.append(t); return k; });
  }
  function fort(b) {
    const c = code(b.netz); if (c) return c; if (b.grund === 'einrichten') return W.leer(M[E.m].icon, 'Noch nicht eingerichtet');
    if (!b.grund) { const n = W.leer('loader-circle', 'Schaut nach'); n.firstChild.classList.add('vi-dreht'); return n; }
    return W.leer(b.aus ? 'power' : 'wifi-off', b.grund, '', (b.aus && einschalten(b)) || W.taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => lade(true)));
  }
  function platz(b) {          // how much lies there: what is still needed, what can go, what is unknown
    const p = b.platz, ganz = p.gesamt || p.bytes || 1, k = W.karte('vd-platz'), oben = el('div', 'vd-oben'), t = el('div'), bar = el('div', 'vd-bar'), leg = el('div', 'vd-leg'), rest = p.bytes - p.offen - p.kann;
    t.append(el('b', '', mb(p.bytes)), el('small', '', [viele(p.n), p.frei != null ? mb(p.frei) + ' frei' : ''].filter(Boolean).join(' · '))); const neu = W.taste('wk-klein' + (b.liest ? ' dreht' : ''), 'refresh-cw', '', () => tu('neu'), 'Neu lesen'); neu.disabled = b.liest;
    oben.append(t, el('small', 'vd-gel', b.gelesen ? 'gelesen ' + W.vor(b.gelesen, Date.now() / 1000) : ''), neu);
    [['offen', 'gebraucht', p.offen], ['kann', 'kann weg', p.kann], ['rest', 'unklar', rest]].forEach(([c, n, x]) => { if (x < 1) return; const i = el('i', 'vd-' + c), s = el('span'); i.style.width = Math.max(1, 100 * x / ganz) + '%'; bar.append(i); s.append(el('i', 'vd-' + c), el('span', '', n + ' ' + mb(x))); leg.append(s); });
    k.append(oben, bar, leg); if (b.aufraeumen) { const r = el('div', 'wk-reihe'); r.append(W.taste('wk-gross', 'trash-2', 'Fertige aufräumen · ' + (b.aufraeumen.bytes < 2e7 ? viele(b.aufraeumen.n) : mb(b.aufraeumen.bytes)), aufraeumen)); k.append(r); } return k;
  }
  function arbeit(a) {          // deleting, now or as soon as the machine can
    const k = W.karte('vd-arbeit'), h = el('div', 'vd-zeile'), t = el('span', 'wk-zt'), i = W.bild(a.wartet ? 'clock' : 'loader-circle'); if (!a.wartet) i.classList.add('vi-dreht');
    t.append(el('b', '', a.wartet ? gehn(a, E.m) : 'Löscht ' + Math.min(a.n, a.fertig + 1) + ' von ' + a.n)); if (a.wartet && !/ aus$/.test(a.wartet)) t.append(el('small', '', a.wartet)); h.append(i, t);
    if (a.wartet) h.append(W.taste('wk-klein', 'x', '', () => tu('stopp', { ids: a.ids }), 'Doch nicht löschen')); k.append(h); if (!a.wartet) k.append(W.balken(100 * a.fertig / (a.n || 1))); return k;
  }
  function blieb(l) {          // what could not go, and why
    const k = W.karte('', W.kopf('triangle-alert', l.length === 1 ? 'Eine ist noch da' : l.length + ' sind noch da', W.taste('wk-klein', 'x', '', () => { E.blieb = null; male(); }, 'Schließen'))), box = el('div', 'wk-liste'); l.slice(0, 12).forEach(([n, warum]) => box.append(W.zeile([], n, warum))); if (l.length > 12) box.append(el('p', 'wk-hin', 'und ' + (l.length - 12) + ' weitere')); k.append(box); return k;
  }

  // ---------------- what is on its way there, file by file (the upload status of single files)
  const uhrzeit = t => new Date(t * 1000).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }), komma = x => x.toFixed(1).replace('.', ','), dauerS = s => (s < 90 ? Math.max(5, Math.round(s / 5) * 5) + ' s' : W.dauer(Math.round(s / 60)));
  const worauf = x => { const w = x.dateien.filter(f => f.z === 'wartet'), t = new Set(w.map(f => f.text || '')); return !w.length || x.dateien.some(f => f.z === 'laedt') ? '' : x.text || (t.size === 1 ? [...t][0] : ''); };          // (what they all wait for, said once: "Geht um 3:23 weiter" had stood there five times below each other)
  function einzeln(x, m, fn) {          // arrived, loading with its bar, next; a tap leads to the file's job
    const satz = worauf(x), l = el('div', 'wk-liste vd-einzeln'), mehrere = new Set(x.dateien.map(f => f.titel)).size > 1; let erste = true;
    x.dateien.forEach(f => {
      const laedt = f.z === 'laedt', klemmt = f.z === 'fehler' || f.z === 'angehalten', text = f.z === 'da' ? 'Angekommen um ' + uhrzeit(f.t) : laedt ? [f.rest ? 'noch ' + dauerS(f.rest) : 'Lädt', f.bytes ? (f.bytes < 1e8 && f.bytes > 1e5 ? komma(f.bytes * f.prozent / 1e8) + ' von ' + komma(f.bytes / 1e6) + ' MB' : mb(f.bytes)) : ''].filter(Boolean).join(' · ') : klemmt ? f.text : [satz ? (f.text === satz ? '' : f.text) : f.text || x.text || (erste ? 'Kommt als Nächstes' : 'Wartet'), f.bytes ? mb(f.bytes) : ''].filter(Boolean).join(' · ');
      if (f.z === 'wartet') erste = false;
      const z = W.zeile(W.bild(f.z === 'da' ? 'circle-check' : laedt ? 'upload' : klemmt ? 'triangle-alert' : 'clock', 'wk-jz ' + (f.z === 'da' ? 'gut' : laedt ? 'an' : klemmt ? 'warn' : '')), nn(f), [mehrere && f.titel, text].filter(Boolean).join(' · '), laedt ? el('b', 'vd-pz', f.prozent + ' %') : klemmt ? W.taste('wk-klein', 'refresh-cw', '', async e => { e.currentTarget.disabled = true; await W.tu('dateien', 'nochmal', { maschine: m, ids: [f.id] }); if (E) lade(); else W.lade(); }, nn(f) + ' nochmal laden') : null, klemmt ? null : fn && (() => fn(f)));
      if (laedt) z.querySelector('.wk-zt').append(W.balken(f.prozent)); l.append(z);
    }); return l;
  }
  function hoch(x, m) {          // the card on the machine's own page: what loads now, what got stuck, what comes next. The whole list is one tap away
    W = window.VibeWerkstatt; const n = x.dateien.length, da = x.dateien.filter(f => f.z === 'da'), titel = new Set(x.dateien.map(f => f.titel)), dran = x.dateien.filter(f => f.z !== 'da' && f.z !== 'wartet'), warten = x.dateien.filter(f => f.z === 'wartet'), zeig = [...dran.slice(0, 5), ...warten.slice(0, dran.length ? 1 : 2)], rest = n - da.length - zeig.length;
    if (da.length === n) return W.karte('vd-hochk', W.zeile(W.bild('circle-check', 'wk-jz gut'), 'Hochgeladen', [titel.size === 1 ? x.dateien[0].titel : '', viele(n)].filter(Boolean).join(' · ')));          // (done: one line, and in a moment nothing)
    const k = W.karte('vd-hochk', W.kopf('upload', x.dateien.some(f => f.z === 'laedt') ? 'Lädt hoch' : x.dateien.some(f => f.z === 'fehler' || f.z === 'angehalten') ? 'Hochladen klemmt' : 'Hochladen wartet', el('small', '', da.length + ' von ' + n))); if (worauf(x)) k.append(el('p', 'vd-worauf', worauf(x))); if (titel.size === 1 && x.dateien[0].titel) k.append(el('p', 'wk-hin', x.dateien[0].titel));
    k.append(einzeln({ ...x, dateien: zeig }, m, m === 'fraese' ? f => window.VibeFraesjob.job(f.gruppe, f.datei) : null)); if (rest > 0) k.append(W.taste('wk-gross leise', '', rest === 1 ? 'Noch eine Datei' : 'Noch ' + rest + ' Dateien', () => auf(m))); return k;
  }
  function unterwegs(u, x) {
    if (x) {          // (what goes now stands there by name; what waits for the night stays folded)
      const hier = new Set(x.dateien.map(f => f.id)), k = W.karte('', W.kopf('upload', 'Unterwegs')), r = el('div', 'wk-reihe'), satz = worauf(x), spaeter = ((u && u.gruppen) || []).map(g => ({ ...g, dateien: g.dateien.filter(f => !hier.has(f.id)) })).filter(g => g.dateien.length), s = x.spaeter;
      if (satz) k.append(el('p', 'vd-worauf', satz)); if (new Set(x.dateien.map(f => f.titel)).size === 1 && x.dateien[0].titel) k.append(el('p', 'wk-hin', x.dateien[0].titel));
      k.append(einzeln(x, E.m, f => (f.z === 'da' ? null : paket(f.gruppe || 'ohne')))); knoepfe(u, r); if (r.firstChild) k.append(r);
      if (spaeter.length) k.append(W.falt(K('wege'), s ? 'Ab ' + s.ab + ' Uhr' : 'Danach', viele(spaeter.reduce((a, g) => a + g.dateien.length, 0)), () => { const l = el('div', 'wk-liste'); spaeter.forEach(g => l.append(W.zeile(W.bild('clock'), g.titel, [viele(g.dateien.length), summe(g.dateien) ? mb(summe(g.dateien)) : ''].filter(Boolean).join(' · '), W.bild('chevron-right'), () => paket(g.id)))); return l; }));
      return k;
    }
    const k = W.karte('', W.kopf('upload', 'Unterwegs')), r = el('div', 'wk-reihe'), zeilen = () => { const l = el('div', 'wk-liste'); u.gruppen.forEach(g => { const f = g.dateien.find(x => x.z === 'fehler'), laedt = g.dateien.find(x => x.z === 'laedt'); l.append(W.zeile(laedt ? dreht() : W.bild(f ? 'triangle-alert' : 'clock', f ? 'warn' : ''), g.titel, f ? f.text : laedt ? nn(laedt) : [viele(g.dateien.length), summe(g.dateien) ? mb(summe(g.dateien)) : '', g.dateien.some(x => x.erst) ? 'zuerst' : ''].filter(Boolean).join(' · '), W.bild('chevron-right'), () => paket(g.id))); }); return l; };
    k.append(el('p', 'wk-hin', [viele(u.n), u.bytes ? mb(u.bytes) : '', u.prozent == null && u.min ? W.dauer(u.min) : '', u.text].filter(Boolean).join(' · '))); if (u.prozent != null) { const z = el('div', 'wk-rest'); z.append(el('b', '', u.rest != null ? 'noch ' + W.dauer(Math.max(1, u.rest)) : u.prozent + ' %'), el('span', '', u.rest != null ? u.prozent + ' %' : '')); k.append(W.balken(u.prozent), z); }
    knoepfe(u, r); if (r.firstChild) k.append(r);
    k.append(...(u.gruppen.length > 3 ? [W.falt(K('wege'), u.gruppen.length + (E.m === 'fraese' ? ' Stücke' : ' Projekte'), '', zeilen)] : [zeilen()])); return k;
  }
  function knoepfe(u, r) { const k = u && u.knopf; if (k === 'halt') r.append(W.taste('wk-gross leise', 'circle-stop', 'Anhalten', () => tu('halt'))); else if (k === 'jetzt') r.append(W.taste('wk-gross leise', 'upload', 'Jetzt laden', () => tu('frei', { an: true }))); else if (k === 'nachts') r.append(W.taste('wk-gross leise', 'moon', 'Erst nachts', () => tu('frei', { an: false }))); }
  const dreht = () => { const i = W.bild('loader-circle'); i.classList.add('vi-dreht'); return i; };
  function paket(id) {          // one piece of the queue: its files, first in line, or not at all
    const finde = () => ((E && E.b.unterwegs && E.b.unterwegs.gruppen) || []).find(g => g.id === id), g0 = finde(); if (!g0) return; const s = W.blatt(g0.titel), box = el('div', 'vd-paket'); s.inn.append(box);
    const mal = () => {
      const g = finde(); if (!g) { s.zu(); return; } const ids = g.dateien.filter(f => f.z !== 'laedt').map(f => f.id), kaputt = g.dateien.filter(f => f.z === 'fehler' || f.z === 'angehalten').map(f => f.id), r = el('div', 'wk-reihe'), l = el('div', 'wk-liste'), los = (was, i) => async e => { e.currentTarget.disabled = true; await tu(was, { ids: i }); if (E) mal(); };
      if (kaputt.length) r.append(W.taste('wk-gross', 'refresh-cw', 'Nochmal', los('nochmal', kaputt))); else if (E.m === 'fraese' && ids.length && !g.dateien.every(f => f.erst || f.z === 'laedt')) r.append(W.taste('wk-gross', 'arrow-up', 'Zuerst laden', los('zuerst', ids))); if (ids.length) r.append(W.taste('wk-gross leise', 'x', 'Nicht laden', los('raus', ids)));
      g.dateien.forEach(f => l.append(W.zeile(f.z === 'laedt' ? dreht() : W.bild(f.z === 'fehler' ? 'triangle-alert' : 'clock', f.z === 'fehler' ? 'warn' : ''), nn(f), [f.bytes ? mb(f.bytes) : '', f.text, f.erst && f.z === 'wartet' ? 'zuerst' : ''].filter(Boolean).join(' · '), f.z === 'laedt' ? null : W.taste('wk-klein', 'x', '', los('raus', [f.id]), nn(f) + ' nicht laden')))); box.replaceChildren(r, l);
    }; mal();
  }

  // ---------------- the files by piece or project
  function liste() {
    const p = x => x.projekt || x.id, neu = {}; E.b.gruppen.forEach(x => { neu[p(x)] = Math.max(neu[p(x)] || 0, x.t); });          // (the pieces of one project stand together: Brett 1, 2, 3)
    const q = norm(E.such), g = E.b.gruppen.slice().sort((a, c) => (c.z === 'laeuft') - (a.z === 'laeuft') || (a.id === 'ohne') - (c.id === 'ohne') || (E.gross ? c.bytes - a.bytes : neu[p(c)] - neu[p(a)] || p(a).localeCompare(p(c)) || a.titel.localeCompare(c.titel, 'de', { numeric: true }))); let da = 0;
    const l = g.map(x => {
      const n = W.teil(K('g-' + x.id), x, gruppe), im = !q || norm(x.titel).includes(q), f = im ? null : x.dateien.filter(y => norm(nn(y) + y.roh).includes(q)); n.hidden = !!f && !f.length; if (!n.hidden) da++;
      if (f && f.length) { n.fuell(); n.open = true; } else n.open = E.auf.has(x.id); n.querySelectorAll('.vd-l>*').forEach(r => { r.hidden = !!f && !f.some(y => y.id === r.dataset.id); }); return n;
    }); if (!da) l.push(W.teil(K('nix'), null, () => W.leer('search', 'Nichts gefunden'))); setz(E.liste, l);
  }
  function gruppe(g) {
    const d = el('details', 'wk-karte vd-g'), s = el('summary'), t = el('span', 'wk-zt'), l = el('div', 'vd-l'), p = el('span', 'vd-pfeil'), k = el('small'); d.dataset.g = g.id; p.append(W.bild('chevron-down')); if (g.text) k.append(lage(g.n === 1 && g.dateien[0].z === 'schlecht' ? 'schlecht' : g.z, g.text));
    t.append(el('b', '', g.titel)); if (g.text) t.append(k); t.append(el('small', '', [viele(g.n), mb(g.bytes), g.z !== 'fertig' && g.t ? tag(g.t) : ''].filter(Boolean).join(' · '))); s.append(haken(), thumb('vd-gb', gbild(g)), t, p); d.append(s, l);
    d.fuell = () => { if (!l.firstChild) { l.append(...g.dateien.map(f => reihe(f, g))); zeigWahl(); } }; d.open = E.auf.has(g.id); if (d.open) d.fuell();
    d.ontoggle = () => { if (!E) return; if (d.open) d.fuell(); if (!E.such) E.auf[d.open ? 'add' : 'delete'](g.id); }; return d;
  }
  function reihe(f, g) {
    const b = el('button', 'vd-f' + (f.fest ? ' fest' : '')), t = el('span', 'wk-zt'), k = el('small'), h = [[f.alt, 'Auf dem Server neuer', 'warn'], [f.wartet, 'Neue Fassung kommt', ''], [f.modell, 'Modell ist neuer', 'warn'], [nurhier(f) && f.z !== 'unbekannt', 'Nur hier', ''], [f.fest && f.z !== 'laeuft', f.fest, 'an']].filter(x => x[0]);
    b.type = 'button'; b.dataset.id = f.id; if (f.text) k.append(lage(f.z, f.text)); k.append(el('span', '', f.bytes ? mb(f.bytes) : '')); h.forEach(([, x, c]) => k.append(el('span', c, x))); t.append(el('b', '', nn(f)), k, el('small', 'vd-roh', f.roh)); b.append(haken(), thumb('vd-fb', fbild(f, g)), t); if (E.m !== 'drucker' || f.fest) return b;
    const z = el('div', 'vd-fz'); z.dataset.id = f.id; z.append(b, W.taste('vd-vor', 'arrow-up-to-line', '', e => { e.currentTarget.disabled = true; vor(f); }, nn(f) + ' an Stelle 1')); return z;          // (the printer's display has the newest on top)
  }
  const vor = async f => { if (await tu('vor', { ids: [f.id] })) W.toast('Kommt am Drucker an Stelle 1', 3500); else if (E) male(); };
  function zeige(f, g) {          // one file: what it is, and what can be done with it
    const b = W.blatt(nn(f)), u = fbild(f, g, true), t = el('dl', 'vd-fakten'), r = el('div', 'vd-tun'), zu = fn => () => { b.zu(); setTimeout(fn, 80); }, m = E.m;
    if (u) { const i = el('img', 'wk-sgross'); i.alt = nn(f); i.onerror = () => i.remove(); i.src = u; b.inn.append(i); }
    [['Stand', f.fest || f.text], ['Größe', f.bytes ? mb(f.bytes) : ''], ['Drauf seit', f.t ? tag(f.t) : ''], ['Dauer', f.min ? W.dauer(f.min) : ''], ['Filament', [f.stoff, f.g ? f.g + ' g' : ''].filter(Boolean).join(' · ')], ['Auf dem Server', f.alt ? 'neuere Fassung' : f.server ? 'ja' : 'nein'], ['Datei', f.roh]].forEach(([n, x]) => { if (x) t.append(el('dt', '', n), el('dd', '', x)); }); b.inn.append(t);
    if (f.alt && !f.wartet) r.append(W.taste('wk-gross', 'upload', 'Neue Fassung laden', zu(() => tu('laden', m === 'fraese' ? { gruppe: g.id, ids: [f.datei] } : { ids: [f.neu] }).then(ok))));
    if (f.datei) r.append(W.taste('wk-gross' + (r.firstChild ? ' leise' : ''), 'play', 'Zum Job', zu(() => job(g.id, f.datei)))); if (f.platte && g.pid) { const a = el('a', 'wk-gross' + (r.firstChild ? ' leise' : '')); a.href = '/p/' + g.pid + '/#ws=design&vibe=fertigen&platte=' + encodeURIComponent(f.platte); a.append(W.bild('layers'), el('span', '', 'Im Slicer öffnen')); r.append(a); }
    if (m === 'drucker' && !f.fest) r.append(W.taste('wk-gross leise', 'arrow-up-to-line', 'An Stelle 1', zu(() => vor(f))));
    if (!f.fest) r.append(W.taste('wk-gross leise', 'trash-2', 'Löschen', zu(() => frage([f])))); b.inn.append(r);
  }
  const job = (mappe, datei) => (window.VibeFraesjob ? window.VibeFraesjob.job(mappe, datei) : W.oeffne('#/job?mappe=' + encodeURIComponent(mappe) + '&datei=' + encodeURIComponent(datei)));          // (the job's own page; until it is built in, vibemill's)
  const ok = d => { if (d && d.unterwegs) W.toast(d.unterwegs.prozent != null ? 'Lädt' : 'Lädt: ' + (d.unterwegs.text || 'gleich'), 3000); };

  // ---------------- picking several: a long press, or "Auswählen"
  function waehle(an) {
    if (an && !E.wahl) { E.wahl = new Set(); E.wzu = W.schicht(() => { if (!E) return; E.wahl = E.wzu = null; zeigWahl(); }); } else if (!an && E.wzu) E.wzu(); zeigWahl();
  }
  function nimm(z, an) {
    const w = E.wahl; if (!w) return; const box = z.closest('.vd-g'), g = E.b.gruppen.find(x => x.id === box.dataset.g); if (!g) return;
    const l = z.matches('summary') ? g.dateien : g.dateien.filter(f => f.id === z.dataset.id), frei = l.filter(f => !f.fest); if (!frei.length) { W.toast(l.length ? nn(l[0]) + ': ' + l[0].fest : 'Nichts darin'); return; }
    const alleda = frei.every(f => w.has(f.id)); frei.forEach(f => { if (alleda && !an) w.delete(f.id); else w.add(f.id); }); zeigWahl();
  }
  function zeigWahl() {
    if (!E) return; const w = E.wahl, da = new Map(alle().map(([f]) => [f.id, f])); if (w) [...w].forEach(i => { if (!da.has(i) || da.get(i).fest) w.delete(i); }); const l = w ? [...w].map(i => da.get(i)) : [], neu = l.filter(f => f.alt && !f.wartet);
    E.l.classList.toggle('waehlt', !!w); E.name.textContent = !w ? M[E.m].titel : l.length ? l.length + ' gewählt' : 'Auswählen'; E.plus.hidden = !!w || !(E.b && E.b.da); E.waehl.hidden = !(E.b && E.b.da && E.b.gruppen.length); E.waehl.lastChild.textContent = w ? 'Abbrechen' : 'Auswählen';
    E.liste.querySelectorAll('.vd-g').forEach(n => { const g = E.b.gruppen.find(x => x.id === n.dataset.g), frei = g ? g.dateien.filter(f => !f.fest) : [], k = w ? frei.filter(f => w.has(f.id)).length : 0; n.classList.toggle('ganz', k > 0 && k === frei.length); n.classList.toggle('teil', k > 0 && k < frei.length); }); E.liste.querySelectorAll('.vd-f').forEach(n => n.classList.toggle('ganz', !!w && w.has(n.dataset.id)));
    E.fuss.hidden = !w; if (!w) return; const kann = [...da.values()].filter(f => f.kann && !f.fest && !w.has(f.id)), t = W.taste('wk-gross gefahr', 'trash-2', l.length ? 'Löschen · ' + viele(l.length) + ', ' + mb(summe(l)) : 'Löschen', () => frage(l)); t.disabled = !l.length;
    E.fuss.replaceChildren(...[!l.length && kann.length ? W.taste('wk-gross leise', 'circle-check', 'Alle fertigen', () => { kann.forEach(f => w.add(f.id)); zeigWahl(); }) : null, neu.length ? W.taste('wk-gross leise', 'upload', 'Neu laden · ' + neu.length, () => neuladen(neu)) : null, t].filter(Boolean));
  }
  async function neuladen(l) {
    const je = new Map(); alle().forEach(([f, g]) => { if (l.includes(f)) je.set(g.id, (je.get(g.id) || []).concat(E.m === 'fraese' ? f.datei : f.neu)); }); let d = null; for (const [gruppe, ids] of je) d = await tu('laden', E.m === 'fraese' ? { gruppe, ids } : { ids }); if (d) { ok(d); waehle(false); }
  }
  const aufraeumen = () => frage(alle().map(x => x[0]).filter(f => f.kann === 2 && !f.fest), alle().map(x => x[0]).filter(f => f.kann === 1 && !f.fest));

  // the one question: what goes, what speaks against it, and when. dazu: what exists only here, which can be added
  function frage(l, dazu) {
    if (!l.length) return; let mit = false; const b = W.blatt('Löschen?'), box = el('div', 'vd-frage'), titel = b.box.querySelector('.vs-bkopf b'), los = W.taste('wk-gross gefahr', 'trash-2', 'Löschen', null), je = alle(); b.box.classList.add('wk-frage');
    const mal = () => {
      const x = mit ? l.concat(dazu) : l, hier = l.filter(nurhier).length, offen = x.filter(f => f.z === 'offen' || f.z === 'schlecht').length, m = new Map(), n = x.length, note = (i, t, c) => { const p = el('p', 'vd-note ' + (c || '')); p.append(W.bild(i), el('span', '', t)); return p; }; je.forEach(([f, g]) => { if (x.includes(f)) m.set(g, (m.get(g) || []).concat(f)); });
      titel.textContent = n === 1 ? '„' + nn(x[0]) + '“ löschen?' : viele(n) + ' löschen?'; const g = [...m].sort((a, c) => summe(c[1]) - summe(a[1])), liste = el('div', 'vd-was'); g.slice(0, 5).forEach(([q, f]) => { const z = el('div'); z.append(el('span', '', q.titel), el('small', '', (n > 1 ? f.length + ' · ' : '') + mb(summe(f)))); liste.append(z); }); if (g.length > 5) { const z = el('div'); z.append(el('span', '', 'und ' + (g.length - 5) + ' weitere'), el('small', '', mb(g.slice(5).reduce((a, q) => a + summe(q[1]), 0)))); liste.append(z); }
      const notes = [offen ? note('circle-alert', (n === 1 ? 'Ist ' : offen + ' davon ' + (offen === 1 ? 'ist ' : 'sind ')) + M[E.m].offen, 'warn') : null, hier ? note('triangle-alert', n === 1 ? 'Gibt es nur hier' : hier + ' davon gibt es nur hier', 'warn') : mit ? null : note('server', n === 1 ? 'Auf dem Server bleibt sie' : 'Auf dem Server bleiben sie'), E.b.warum ? note('clock', E.b.warum + (/arbeitet|lädt/.test(E.b.warum) ? ', danach wird gelöscht' : '. Gelöscht wird, sobald ' + (E.b.aus ? M[E.m].sie + ' an ist' : 'es geht'))) : null];
      const sch = dazu && dazu.length ? W.taste('wk-schalter' + (mit ? ' an' : ''), '', dazu.length === 1 ? 'Auch die eine, die es nur hier gibt' : 'Auch ' + dazu.length + ', die es nur hier gibt', () => { mit = !mit; mal(); }) : null; if (sch) { sch.setAttribute('role', 'switch'); sch.setAttribute('aria-checked', String(mit)); sch.append(el('i')); }
      los.lastChild.textContent = 'Löschen · ' + mb(summe(x)); box.replaceChildren(...[liste, ...notes, sch].filter(Boolean));
      los.onclick = async () => { los.disabled = true; const d = await tu('weg', { ids: x.map(f => f.id), ja: true }); los.disabled = false; if (!d) return; b.zu(); setTimeout(() => { if (E) waehle(false); }, 80); };
    }; const r = el('div', 'wk-wahl'); r.append(los, W.taste('wk-gross leise', '', 'Abbrechen', () => b.zu())); b.inn.append(box, r); mal();
  }

  // ---------------- bringing something there: what lies on the server and not on the machine
  async function dazu() {
    const b = W.blatt(M[E.m].her), m = E.m, box = el('div', 'vd-dazu'), warte = W.leer('loader-circle', ''); warte.firstChild.classList.add('vi-dreht'); box.append(warte); b.inn.append(box); const d = await W.hol('dateien', '&maschine=' + m + '&dazu=1'); if (!E || !box.isConnected) return;
    const l = d.dazu || []; if (!l.length) { box.replaceChildren(W.leer(d.fehler ? 'wifi-off' : 'check', d.fehler || 'Alles ist schon drauf')); return; } const n = l.reduce((a, g) => a + g.dateien.length, 0), such = n >= VIELE ? feld('Suchen', q => mal(q)) : null, liste = el('div', 'vd-gruppen'); box.replaceChildren(...[such, liste].filter(Boolean));
    const knopf = (name, tun, voll) => { const k = W.taste(voll ? 'wk-gross leise' : 'wk-klein vd-hoch', 'upload', voll || '', async () => { k.disabled = true; const x = await tun(); if (x) { ok(x); k.classList.add('da'); k.replaceChildren(W.bild('check')); } else k.disabled = false; }, name); return k; }, senden = (g, ids) => () => tu('laden', m === 'fraese' ? { gruppe: g.id, ids } : { ids });
    const mal = q => liste.replaceChildren(...l.map((g, i) => {
      const im = !q || norm(g.titel).includes(q), f = im ? g.dateien : g.dateien.filter(x => norm(nn(x) + x.roh).includes(q)); if (!f.length) return null; const k = el('details', 'wk-karte vd-g'), s = el('summary'), t = el('span', 'wk-zt'), p = el('span', 'vd-pfeil'), c = el('div', 'vd-l'); p.append(W.bild('chevron-down')); t.append(el('b', '', g.titel), el('small', '', viele(f.length))); s.append(thumb('vd-gb', gbild(g)), t, p);
      const fuell = () => { if (c.firstChild) return; f.forEach(x => { const z = W.zeile(m === 'drucker' ? thumb('vd-fb', x.bild ? adr('druckdatei', { d: x.bild, v: x.v, frei: 1 }) : '') : [], nn(x), [x.text, x.min ? W.dauer(x.min) : '', x.stoff || '', x.bytes ? mb(x.bytes) : ''].filter(Boolean).join(' · ') || x.roh, knopf(nn(x) + ' laden', senden(g, [x.id]))); z.title = x.roh; c.append(z); }); if (m === 'fraese' && f.length > 1) c.append(knopf('Alle laden', senden(g, f.map(x => x.id)), 'Alle laden')); };
      k.append(s, c); k.open = l.length === 1 || !!q || (m === 'fraese' && l.length < 4 && !i); if (k.open) fuell(); k.ontoggle = () => { if (k.open) fuell(); }; return k;
    }).filter(Boolean)); mal('');
  }
  function feld(text, fn) { const s = el('div', 'vd-suche'), i = el('input'); i.type = 'search'; i.placeholder = text; i.autocomplete = 'off'; i.setAttribute('aria-label', 'Dateien suchen'); i.oninput = () => { clearTimeout(suchuhr); suchuhr = setTimeout(() => fn(norm(i.value), i.value), 200); }; s.append(W.bild('search'), i); return s; }

  // ---------------- the frame, fingers
  function finger(box) {
    let t = 0, x = 0, y = 0, lang = false; const aus = () => clearTimeout(t), ziel = e => e.target.closest('.vd-f,summary');
    box.addEventListener('pointerdown', e => { const z = ziel(e); lang = false; aus(); if (!z || e.button) return; x = e.clientX; y = e.clientY; t = setTimeout(() => { if (!E) return; lang = true; if (navigator.vibrate) navigator.vibrate(12); waehle(true); nimm(z, true); }, 450); });
    box.addEventListener('pointermove', e => { if (Math.hypot(e.clientX - x, e.clientY - y) > 10) aus(); }); ['pointerup', 'pointercancel', 'pointerleave'].forEach(n => box.addEventListener(n, aus)); box.addEventListener('contextmenu', e => { if (ziel(e)) e.preventDefault(); });          // (the phone's own menu for a long press)
    box.addEventListener('click', e => {
      const z = ziel(e); if (!z) return; if (lang) { lang = false; e.preventDefault(); e.stopPropagation(); return; } if (z.matches('summary')) { if (E.wahl && !e.target.closest('.vd-pfeil')) { e.preventDefault(); nimm(z); } return; }
      if (E.wahl) { nimm(z); return; } const p = alle().find(([f]) => f.id === z.dataset.id); if (p) zeige(...p);
    }, true);
  }
  function auf(m) {
    W = window.VibeWerkstatt; if (E || !M[m]) return; const l = el('section', 'wk-rahmen mu vd'), k = el('header', 'wk-kopf'), name = el('b', '', M[m].titel), leib = el('div', 'mu-leib'), fuss = el('footer', 'vd-fuss'), leiste = el('div', 'vd-leiste'), box = el('div', 'vd-gruppen');
    const zu = W.schicht(() => { l.remove(); E = null; clearTimeout(uhr); clearTimeout(suchuhr); W.lade(); }), plus = W.taste('wk-zu', 'plus', '', () => dazu(), M[m].her), waehl = W.taste('vd-wort', '', 'Auswählen', () => waehle(!E.wahl)), sort = W.taste('vd-sort', 'arrow-down', 'Neueste', () => { E.gross = !E.gross; sort.lastChild.textContent = E.gross ? 'Größte' : 'Neueste'; male(); }, 'Reihenfolge');
    k.append(W.taste('wk-zu', 'chevron-left', '', () => (E.wahl ? waehle(false) : zu()), 'Zurück'), name, plus, waehl); leiste.append(feld('Suchen', q => { E.such = q; liste(); zeigWahl(); }), sort); fuss.hidden = plus.hidden = waehl.hidden = true; l.append(k, leib, fuss); document.body.append(l);
    E = { m, l, name, leib, fuss, leiste, liste: box, plus, waehl, b: null, auf: new Set(), such: '', gross: false, wahl: null, wzu: null, blieb: null, gesehen: undefined }; finger(box); const w = W.leer('loader-circle', ''); w.firstChild.classList.add('vi-dreht'); leib.append(w); lade(true);
  }
  function karte(x, m) {          // the card in the tab: how much, what can go, what is on its way
    W = window.VibeWerkstatt; const k = el('button', 'wk-karte vd-karte'), h = el('span', 'wk-titel'), u = x.unterwegs, a = x.arbeit, t = el('small', 'vd-kz'); k.type = 'button'; k.onclick = () => auf(m); h.append(W.bild(m === 'fraese' ? 'save' : 'hard-drive'), el('b', '', M[m].titel), W.bild('chevron-right')); k.append(h);
    if (x.n) t.append(el('span', '', viele(x.n) + ' · ' + mb(x.bytes))); if (x.kann && !a) t.append(el('span', 'gut', mb(x.kann) + (m === 'fraese' ? ' fertig, kann weg' : ' gedruckt, kann weg'))); if (a) t.append(el('span', '', a.wartet ? gehn(a, m) : 'Löscht ' + a.fertig + ' von ' + a.n)); if (t.firstChild) k.append(t);
    if (u) { const z = el('small', 'vd-kz'); z.append(W.bild('upload'), el('span', '', u.n + ' unterwegs · ' + (u.prozent != null ? (u.rest != null ? 'noch ' + W.dauer(Math.max(1, u.rest)) : u.prozent + ' %') : u.text))); k.append(z); } return k;
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden && E) lade(); });
  window.VibeDateien = { auf, karte, hoch };
})();

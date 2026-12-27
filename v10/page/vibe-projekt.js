// vibe-projekt.js — the page of a project. There is one, for every project, whatever it came from (werkstatt_projekt.py): always the same parts in the same order, and a part with nothing in it is left out:
//   picture and model · what comes next · to the workbench · its parts, however they are made · pictures · films · files
// VibeProjekt.auf(name), or the address #projekt=<name> (vibe-werkstatt.js). A new thing on the page is a function here that takes the answer and gives a card, and one line in TEILE. No part asks what kind of project it is.
(() => {
  'use strict';
  const W = () => window.VibeWerkstatt, el = (...a) => W().el(...a), bild = (...a) => W().bild(...a), enc = encodeURIComponent, tag = t => new Date(t * 1000).toLocaleDateString('de-DE', { day: 'numeric', month: 'short' }).replace(/\.$/, ''); let E = null;

  function auf(name, direkt) {          // (direct: the page was opened by its address, so "back" leads to where the user came from, not to the mill's page under this one)
    const davor = E; if (davor) { if (davor.name === name) return; if (davor.davor && davor.davor.name === name) { davor.zu(); return; } clearTimeout(davor.uhr); }          // (from one project into another, for example a project and its devices: the previous one lies underneath, and back returns there. Previously the tap did nothing)
    const l = el('section', 'wk-rahmen mu pj'), k = el('header', 'wk-kopf'), t = el('b', '', /^\w+:|^[0-9a-f]{12,}$/.test(name) ? '' : name.replace(/_/g, ' ')), leib = el('div', 'mu-leib pj-leib'), w = W().leer('loader-circle', ''); w.firstChild.classList.add('vi-dreht');
    const weg = () => { l.remove(); clearTimeout(ich.uhr); if (E === ich) { E = davor; if (E) lade(); } }, zu = direkt ? () => { if (document.referrer.startsWith(location.origin) && history.length > 1) history.back(); else location.href = '/projects'; } : W().schicht(weg);
    const ab = W().taste('wk-zu', 'archive', '', async () => { const d = await W().tu('projekt', 'archiv', { name, an: !E.d.archiviert }); if (!d) return; W().toast(d.archiviert ? 'Liegt im Archiv' : 'Wieder in der Liste', 2500); if (E) { E.d.archiviert = d.archiviert; ab.title = d.archiviert ? 'Zurückholen' : 'Ins Archiv'; ab.setAttribute('aria-label', ab.title); ab.classList.toggle('an', d.archiviert); } }, 'Ins Archiv'); ab.hidden = true; const teil = window.VibeBlatt ? window.VibeBlatt.knopf({ art: 'projekt', id: name }, 'Verschicken', 'wk-zu') : el('span');
    k.append(W().taste('wk-zu', 'chevron-left', '', () => zu(), 'Zurück'), t, teil, ab); leib.append(w); l.append(k, leib); document.body.append(l); const ich = E = { name, l, t, ab, leib, d: null, uhr: 0, sig: '', davor, zu: () => zu() }; lade();
  }
  async function lade() {
    const e = E; clearTimeout(e.uhr); const d = await W().hol('projekt', '&name=' + enc(e.name)); if (E !== e) return;
    if (!d.projekt) { if (!e.d) e.leib.replaceChildren(W().leer('wifi-off', d.fehler || 'Nicht erreichbar', '', W().taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => lade()))); e.uhr = setTimeout(lade, 8000); return; }
    const sig = JSON.stringify(d.projekt); e.d = d.projekt; if (sig !== e.sig) { e.sig = sig; mal(); } e.uhr = setTimeout(() => { if (!document.hidden && E === e) lade(); else if (E === e) e.uhr = setTimeout(lade, 15000); }, d.projekt.liest || d.projekt.nimmt ? 1500 : 15000);
  }

  // ---------------- its pictures: swiped here, whole on a tap
  // which shape a picture shows, for the finger (vibe-drei.js): the finished whole, a job, a print
  const form = u => { const q = new URL(u, location.origin).searchParams, was = q.get('was'); return was === 'ganz' ? '&ganz=' + encodeURIComponent(q.get('p')) : was === 'schau' || was === 'stueck' ? '&mappe=' + encodeURIComponent(q.get('mappe')) + '&datei=' + encodeURIComponent(q.get('datei')) : ''; };
  const nr = u => +(new URL(u, location.origin).searchParams.get('n') || 0), foto = u => !/was=stueck/.test(u);          // (which of the shape's photos it is; vibemill's own small picture is none of them)
  const bilder = l => l.map(u => ({ src: u, frage: form(u), name: '', n: foto(u) ? nr(u) : -1, voll: /was=(schau|ganz)/.test(u) }));
  const galerie = l => { const b = window.VibeDrei.buehne({ bilder: bilder(l), gross: (n, lage) => gross(l, n, lage) }); b.classList.add('pj-buehne'); return b; };
  function gross(l, n, lage) {
    const s = el('div', 'vt-schau'), zu = W().schicht(() => { s.remove(); removeEventListener('keydown', taste); }), taste = e => { if (e.key === 'ArrowRight') b.geh(1); if (e.key === 'ArrowLeft') b.geh(-1); if (e.key === 'Escape') zu(); }, b = window.VibeDrei.buehne({ dunkel: true, bilder: bilder(l), wo: n, neben: () => zu() }); addEventListener('keydown', taste); s.append(b, W().taste('vt-szu', 'x', '', () => zu(), 'Schließen')); document.body.append(s); if (lage) b.drei(lage);
  }

  // nobody has drawn it as a whole: its parts are put together out of what was printed and milled, once; then it opens like every other
  async function zurWerkbank(b, name) {
    b.disabled = true; b.replaceChildren(bild('loader-circle'), el('span', '', 'Teile werden geholt')); b.firstChild.classList.add('vi-dreht');
    for (let i = 0; i < 300; i++) { const r = await W().tu('projekt', 'werkbank', { name }), w = r && r.werkbank; if (!b.isConnected) return; if (w && w.z === 'fertig') { location.href = w.url; return; } if (w && w.text) b.lastChild.textContent = w.text; if (!w || w.z === 'fehler') { if (w) W().toast(w.fehler, 5000); break; } await new Promise(ok => setTimeout(ok, 1200)); }
    b.disabled = false; b.replaceChildren(bild('hammer'), el('span', '', 'Zur Werkbank'));
  }

  // ---------------- its parts, one function each: (the answer) -> a card, or null
  // a part of the model by itself, drawn here out of the shape that is on the page anyway (vibe-drei.js). One after the other, each only once
  const einzeln = new Map();
  function teilbild(d, name) {
    const k = el('span', 'pj-klein'); k.append(bild('box')); if (!d.form || !window.VibeDrei.teilbilder) return k; const wo = d.name + '|' + d.formstand; if (!einzeln.has(wo)) { einzeln.clear(); einzeln.set(wo, window.VibeDrei.teilbilder('&ganz=' + enc(d.name), 240, 180, () => !!E && E.name === d.name)); }
    einzeln.get(wo).then(l => { const src = l && l.get(name); if (src) { const i = el('img', 'pj-teil'); i.alt = ''; i.src = src; k.replaceChildren(i); } else if (!l) einzeln.delete(wo); }); return k;
  }
  const klein = (s, adr) => { const k = el('span', 'pj-klein'), leer = () => k.replaceChildren(bild('box')); if (adr) { const i = el('img'); i.alt = ''; i.loading = 'lazy'; i.src = adr; i.onerror = leer; k.append(i); } else if (s) k.append(window.VibeKlein(s, { fort: leer })); else leer(); return k; };
  function zeile(b, name, worte, ton, fn, maschine, dazu) { const z = el('button', 'pj-z'), t = el('span', 'pj-t'), w = el('small', ton || ''); z.type = 'button'; if (maschine) w.append(bild(maschine, 'pj-m')); if (ton === 'gut') w.append(bild('circle-check')); w.append(el('span', '', worte)); t.append(el('b', '', name), w); if (dazu) t.append(el('small', 'pj-dazu', dazu)); z.append(b, t, bild('chevron-right')); if (fn) z.onclick = fn; else { z.disabled = true; z.lastChild.remove(); } return z; }
  const karte = (icon, titel, klein_, ...kinder) => { const k = W().karte('pj-k', W().kopf(icon, titel, klein_ ? el('small', '', String(klein_)) : null)); k.append(...kinder.filter(Boolean)); return k; };
  const mehr = (k, d, was, l, z, n = 8) => { l.slice(0, n).forEach(x => k.append(z(x))); if (l.length > n) k.append(W().falt('pj-' + was + '-' + d.name, 'Alle ' + l.length, '', () => l.slice(n).map(z))); return k; };
  // where a tap leads: said by the server, for whatever it is
  const geh = (d, g) => !g ? null : { job: () => window.VibeFraesjob.job(g.mappe, g.datei || undefined), archiv: () => window.VibeArchiv.auf(g.id), schau: () => window.VibeSchau(g.schau), programm: () => window.VibeFraesjob.programm(g.ordner, g.datei), form: () => formzeigen(g.d), url: () => { location.href = g.url; } }[g.was] || null;
  const neu = (d, r) => { if (r && r.projekt && E && E.name === d.name) { E.d = r.projekt; E.sig = JSON.stringify(r.projekt); mal(); return true; } return false; };

  const bildUndModell = d => {
    if (d.bilder.length) { const k = JSON.stringify(d.bilder); if (E.galk !== k) { E.galk = k; E.gal = galerie(d.bilder); } return E.gal; }
    if (d.form && window.VibeDrei) { const g = el('div', 'pj-galerie pj-form'); g.append(E.form || (E.form = window.VibeDrei.feld('&ganz=' + enc(d.name), W().leer('loader-circle', ''), d.titel))); return g; }          // (no photo of it yet: the model itself, to turn)
    if (d.skizze && window.VibeSkizze) { const g = el('div', 'pj-galerie pj-form pj-skizze'); g.append(E.skizze || (E.skizze = window.VibeSkizze.feld(d.skizze))); return g; }          // (only planned so far: the rough shape of it)
    const g = el('div', 'pj-galerie pj-nichts'); if (d.foto === 'kommt') { g.append(bild('loader-circle', 'vi-dreht'), el('span', 'pj-kommt', 'Foto entsteht')); clearTimeout(E.uhr); E.uhr = setTimeout(lade, 6000); } else g.append(bild('box')); return g;
  };

  // one tap does it, or leads to where it is done (werkstatt_naechstes.py)
  function naechstes(d) {
    if (!d.naechstes.length) return null; let erst = true;
    const tun = x => W().taste('wk-gross' + (erst ? '' : ' leise'), { laden: '3d-druck', video: 'video' }[x.was] || 'layers', x.knopf, async e => { if (x.was === 'video') { window.VibeProjektfilm.auf(d.name); return; } e.currentTarget.disabled = true; if (neu(d, await W().tu('projekt', x.was, { name: d.name }))) W().toast(x.was === 'laden' ? 'Geht auf den ' + VIBE.drucker + '. Start am Drucker' : 'Wird geslict', 4000); else if (E) { E.sig = ''; lade(); } });
    const k = karte(d.naechstes[0].was === 'video' ? 'circle-check' : 'arrow-right', d.naechstes[0].was === 'video' ? 'Alles fertig' : 'Als Nächstes'); k.classList.add('pj-nx');
    d.naechstes.forEach(x => { if (x.was !== 'video') k.append(zeile(x.was === 'werkbank' ? bild('clawd', 'wk-jz an') : x.was === 'rechnet' ? bild('loader-circle', 'wk-jz an vi-dreht') : klein(x.schau), x.name, x.text, '', geh(d, x.geh))); if (x.knopf) { k.append(tun(x)); erst = false; } }); return k;
  }

  function werkbank(d) {          // (always there. What has shapes but no model is assembled while the user looks at the page)
    if (d.werkbank.bauen && !E.vorab) { E.vorab = true; fetch('/werkstatt/stand?was=werkbankvorab&name=' + enc(d.name), { cache: 'no-store' }).catch(() => {}); }
    const haupt = !d.naechstes.some(x => x.knopf || x.was === 'fraesen') && !d.druck.length; return W().taste('wk-gross pj-wb' + (haupt ? '' : ' leise'), 'hammer', 'Zur Werkbank', e => { if (d.werkbank.url) location.href = d.werkbank.url; else zurWerkbank(e.currentTarget, d.name); });
  }

  // a system, and what belongs to it
  const verwandt = g => zeile(klein(null, g.foto), g.titel, g.drucke ? g.drucke + (g.drucke === 1 ? ' Druckdatei' : ' Druckdateien') : '', '', () => auf(g.name));
  const geraete = d => d.geraete.length ? karte('boxes', 'Geräte', d.geraete.length, ...d.geraete.map(verwandt)) : null;
  const system = d => d.system ? karte('boxes', 'Gehört zu', '', verwandt(d.system)) : null;

  // its way through the workshop (vibe-weg.js). Asked for by itself, so that the page never waits for it
  function ablauf(d) {
    const e = E; if (!window.VibeWeg || d.geraete.length || d.liest) return null; if (!e.wegt || Date.now() - e.wegt > (e.wegd && e.wegd.liest ? 3000 : 20000)) { e.wegt = Date.now(); W().hol('weg', '&name=' + enc(d.name)).then(a => { if (E !== e || !a.weg) return; const s = JSON.stringify(a.weg.schritte.map(x => [x.id, x.z, x.min, x.fehlt])); e.wegd = a.weg; if (s !== e.wegs) { e.wegs = s; mal(); } if (a.weg.liest) setTimeout(() => { if (E === e) { e.wegt = 0; mal(); } }, 4000); }); }
    return e.wegd ? window.VibeWeg.karte(e.wegd, () => { if (E === e) { e.wegt = 0; mal(); } }) : null;
  }

  // everything that is made of it in one list, whichever machine does it
  function teile(d) {
    const ton = { fertig: 'gut', laeuft: 'an', frage: 'an', schlecht: 'warn' }, z = t => zeile(t.modell ? teilbild(d, t.modell) : klein(t.schau, t.bild), t.name, t.text, ton[t.z] || '', geh(d, t.geh), t.maschine, t.mehr);
    const m = t => W().zeile(teilbild(d, t.name), t.name, t.material, t.zahl > 1 ? el('small', '', t.zahl + '×') : null), zahl = d.modellteile.reduce((a, t) => a + t.zahl, 0);
    if (!d.teile.length) return d.modellteile.length ? mehr(karte('layers', 'Teile', zahl), d, 'modell', d.modellteile, m) : null;
    const k = karte('layers', 'Teile', d.liest || !d.gesamt ? '' : d.fertig + ' von ' + d.gesamt + ' fertig'); if (d.gesamt > 1 && d.fertig && d.fertig < d.gesamt) k.append(W().balken(100 * d.fertig / d.gesamt));
    mehr(k, d, 'teile', d.teile, z); if (zahl) k.append(W().falt('pj-modell-' + d.name, 'Im Modell: ' + zahl + (zahl === 1 ? ' Teil' : ' Teile'), '', () => d.modellteile.map(m))); return k;
  }

  // prints that were made for another printer: one filament and one button for all of them
  function druck(d) {
    const l = d.druck; if (!l.length) return null; const nimm = (was, daten) => async e => { const b = e && e.currentTarget; if (b) b.disabled = true; const r = await W().tu('projekt', 'drucken', { name: d.name, tun: was, ...daten }); if (neu(d, r)) { (r.fehler_teil || []).forEach(t => W().toast(t, 7000)); clearTimeout(E.uhr); E.uhr = setTimeout(lade, 1200); } else if (b) b.disabled = false; return r; };
    const farben = new Map(); l.forEach(p => (p.fil || []).forEach(f => { const q = farben.get(f.damals) || { ...f, g: 0 }; q.g += f.g || 0; farben.set(f.damals, q); }));
    const spule = f => { const i = el('i', 'wk-spule' + (f.farbe ? '' : ' ohne')); if (f.farbe) i.style.background = f.farbe; return i; }, g = l.reduce((a, p) => a + (p.g || 0), 0), min = l.reduce((a, p) => a + (p.min || 0), 0);
    const k = karte('3d-druck', 'Drucken', [min ? W().dauer(Math.round(min)) : '', g ? Math.round(g) + ' g' : ''].filter(Boolean).join(' · '), ...[...farben.values()].map(f => W().zeile(spule(f), f.name, f.name === f.damals ? '' : 'statt ' + f.damals, [el('span', 'va-g', Math.round(f.g) + ' g'), bild('chevron-down')], async () => { const w = await window.VibeSpule.wahl(W(), { titel: 'Filament', stoff: (f.name.match(/^(PETG|PLA|TPU|ABS|ASA)/) || [])[1] || '', braucht: f.g, weg: f.name === f.damals ? '' : 'Wie damals: ' + f.damals }); if (w !== undefined) await nimm('filament', { damals: f.damals, spule: w ? w.id : '' })(); })));
    const laeuft = l.filter(p => p.anders && p.anders.z === 'laeuft'), fertig = l.filter(p => p.x2d), tun = el('div', 'va-tun');
    if (laeuft.length) { const p = l.reduce((a, x) => a + (x.anders && x.anders.z === 'laeuft' ? x.anders.prozent : 100), 0) / l.length; tun.append(el('b', '', 'Wird neu geslict'), W().balken(p), el('small', '', Math.round(p) + ' %' + (l.length > 1 ? ' · noch ' + laeuft.length + ' von ' + l.length : ''))); clearTimeout(E.uhr); E.uhr = setTimeout(lade, 1200); }
    else if (fertig.length === l.length) tun.append(W().taste('wk-gross', '3d-druck', l.length > 1 ? 'Alle auf den ' + VIBE.drucker : 'Auf den ' + VIBE.drucker, async e => { if (await nimm('laden')(e)) W().toast('Geht auf den ' + VIBE.drucker + '. Start am Drucker', 4000); }));
    else tun.append(W().taste('wk-gross', '3d-druck', 'Für den ' + VIBE.drucker + ' slicen', nimm('slicen')));
    l.filter(p => p.anders && p.anders.z === 'fehler').forEach(p => { const h = el('div', 'wk-hinweis stark'); h.append(bild('triangle-alert'), el('span', '', p.name + ': ' + p.anders.fehler)); tun.append(h); }); k.append(tun); return k;
  }

  // every version of its model; a tap makes one of them the project (the others stay in its history)
  function fassungen(d) {
    if (d.modelle.length < 2) return null; const z = m => {
      const r = zeile(klein(null, m.bild ? '/werkstatt/bild?was=modellbild&p=' + enc(d.name) + '&datei=' + enc(m.datei) + '&v=' + m.t : ''), m.name, d.nimmt === m.datei ? 'Wird geholt …' : [m.teile ? m.teile + (m.teile === 1 ? ' Teil' : ' Teile') : '', tag(m.t)].filter(Boolean).join(' · '), m.an ? 'gut' : '', async () => { if (m.an || d.nimmt) return; const x = await W().tu('projekt', 'modell', { name: d.name, datei: m.datei }); if (E && x) E.form = null; if (neu(d, x)) { clearTimeout(E.uhr); E.uhr = setTimeout(lade, 1200); } });
      if (d.nimmt === m.datei) r.lastChild.replaceWith(bild('loader-circle', 'vi-dreht')); else if (m.an) r.lastChild.remove(); return r; };
    return mehr(karte('history', 'Fassungen', d.modelle.length), d, 'fassungen', d.modelle, z, 4);
  }

  // what was generated is removed; the recordings it was made of stay. Five seconds to change your mind
  const loesch = f => {
    const e = E; let ja = true; (e.weg = e.weg || new Set()).add(f.src); const los = async () => { removeEventListener('pagehide', los); if (!ja) return; ja = false; const { was, ...q } = f.weg; if (!await W().tu(f.bereich || 'film', was, q)) { e.weg.delete(f.src); if (E === e) { e.sig = ''; lade(); } } };
    const t = W().toast((f.wort || 'Video') + ' gelöscht. Tippen holt es zurück', 5000); if (t) t.onclick = () => { if (!ja) return; ja = false; e.weg.delete(f.src); t.remove(); if (E === e) { e.sig = ''; lade(); } }; setTimeout(los, 5000); addEventListener('pagehide', los); if (E === e) mal();
  };
  const da = l => l.filter(f => !(E.weg && E.weg.has(f.src)));
  const gitter = l => { const g = el('div', 'fi-gitter'); g.append(...l); return g; };
  function bilderKarte(d) {
    const l = da(d.gerechnet), z = f => { const b = el('button', 'fi-k'), v = el('span', 'fi-b'), i = el('img'), k = el('div', 'pj-film'); b.type = 'button'; i.alt = ''; i.loading = 'lazy'; i.src = f.src + '&klein=1'; v.append(i); const wort = f.worte ? (f.worte.length > 44 ? f.worte.slice(0, 42).replace(/\s+\S*$/, '') + ' …' : f.worte) : f.titel; b.append(v, el('b', '', wort), el('small', '', (f.worte ? f.titel + ' · ' : '') + tag(f.t)));
      const weg = () => loesch(Object.assign({}, f, { bereich: 'blatt', wort: 'Bild', weg: { was: 'weg', bild: f.id } })); b.onclick = () => window.VibeFilm.zeigBilder({ name: f.titel === 'Titelbild' ? d.titel : f.titel, bilder: [f.src], text: f.worte, weg: () => { weg(); return true; } }); k.append(b, W().taste('pj-fweg', 'trash-2', '', weg, 'Bild löschen')); return k; };
    if (!l.length) return null; const k = karte('image', 'Bilder', '', gitter(l.slice(0, 6).map(z))); if (l.length > 6) k.append(W().falt('pj-bilder-' + d.name, 'Alle ' + l.length, '', () => [gitter(l.slice(6).map(z))])); return k;
  }
  function filme(d) {
    const l = da(d.filme); if (!l.length && !d.aufnahmen) return null; const z = f => { const b = el('button', 'fi-k'), v = el('span', 'fi-b' + (f.hoch ? ' hoch' : '')), i = el('img'), k = el('div', 'pj-film'); b.type = 'button'; i.alt = ''; i.loading = 'lazy'; i.src = f.bild; i.onerror = () => i.remove(); v.append(i, bild('play')); b.append(v, el('b', '', f.titel), el('small', '', tag(f.t)));
      b.onclick = () => window.VibeFilm.zeig({ src: f.src, bild: f.bild, name: d.titel, datei: f.name + '.mp4', klein: [f.titel, window.VibeFilm.mb(f.mb)].filter(Boolean).join(' · '), weg: f.weg ? async () => { loesch(f); return true; } : null }); k.append(b); if (f.weg) k.append(W().taste('pj-fweg', 'trash-2', '', () => loesch(f), 'Video löschen')); return k; };
    return karte('video', 'Filme', '', l.length ? gitter(l.slice(0, 8).map(z)) : null, d.aufnahmen ? W().taste('wk-gross leise', 'video', l.some(f => f.ganz) ? 'Projektvideo' : 'Projektvideo aus ' + (d.aufnahmen === 1 ? 'einer Aufnahme' : d.aufnahmen + ' Aufnahmen'), () => window.VibeProjektfilm.auf(d.name)) : null);
  }

  // whatever lies in its folder: kind by kind, and behind each its files
  const ZEICHEN = { modell: 'box', druck: '3d-druck', fraesen: 'fraese', bild: 'image', film: 'video', text: 'file-text', rest: 'package' };
  const dateienKarte = d => karte('folder', 'Dateien', d.dateien.gesamt || '', ...d.dateien.arten.map(a => W().zeile(bild(ZEICHEN[a.art]), a.titel, '', [el('small', '', String(a.zahl)), bild('chevron-right')], () => dateien(d, a.art, ''))), d.herkunft ? el('p', 'va-roh', d.herkunft) : null);
  async function dateien(d, art, ordner) {
    const b = W().blatt(ordner ? ordner.split('/').pop() : (d.dateien.arten.find(a => a.art === art) || {}).titel || 'Dateien'), w = W().leer('loader-circle', ''); w.firstChild.classList.add('vi-dreht'); b.inn.append(w);
    const r = await W().hol('projektdateien', '&name=' + enc(d.name) + '&art=' + enc(art) + '&ordner=' + enc(ordner)), l = (r.dateien || {}).l; if (!l) { b.inn.replaceChildren(W().leer('wifi-off', r.fehler || 'Nicht erreichbar')); return; }
    const bilder_ = l.filter(f => f.art === 'bild'), andere = l.filter(f => f.art !== 'bild'), kachel = (f, n) => { const k = el('button', 'pj-dbild'), i = el('img'); k.type = 'button'; i.alt = f.name; i.loading = 'lazy'; i.src = f.url + '&klein=1'; k.append(i); k.onclick = () => gross(bilder_.map(x => x.url), n); return k; };
    // a tap looks at it, where it is looked at; the arrow beside it hands it out
    const datei = f => { const z = el('div', 'pj-dzeile'), auf_ = geh(d, f.geh) || (f.geh && f.geh.was === 'text' ? () => text(f) : null), a = el(auf_ ? 'button' : 'a', 'wk-z pj-datei'), t = el('span', 'wk-zt'), laden = el('a', 'pj-dladen'); if (auf_) { a.type = 'button'; a.onclick = () => { b.zu(); setTimeout(auf_, 120); }; } else { a.href = f.url; a.download = f.name; } laden.href = f.url; laden.download = f.name; laden.title = 'Herunterladen'; laden.setAttribute('aria-label', f.name + ' herunterladen'); laden.append(bild('download')); t.append(el('b', '', f.name), el('small', '', [tag(f.t), f.mb >= .1 ? String(f.mb).replace('.', ',') + ' MB' : '', f.ordner].filter(Boolean).join(' · '))); a.append(bild(ZEICHEN[f.art]), t); z.append(a, laden); return z; };
    const g = el('div', 'pj-dbilder'); g.append(...bilder_.map(kachel)); b.inn.replaceChildren(...(bilder_.length ? [g] : []), ...andere.map(datei), ...(l.length ? [] : [W().leer('folder', 'Leer')]));
  }

  const text = async f => { const b = W().blatt(f.name), p = el('div', 'pj-text', 'Lädt …'); b.inn.append(p); try { const r = await fetch(f.url); p.textContent = await r.text(); } catch { p.textContent = 'Nicht erreichbar'; } };
  // a shape or a plate by itself, to be turned
  function formzeigen(pfad) { const s = el('div', 'vt-schau pj-formschau'), zu = W().schicht(() => s.remove()); s.append(window.VibeDrei.feld('&pfad=' + enc(pfad), W().leer('loader-circle', ''), pfad.split('/').pop()), W().taste('vt-szu', 'x', '', () => zu(), 'Schließen')); document.body.append(s); }

  const TEILE = [bildUndModell, naechstes, werkbank, geraete, ablauf, druck, teile, fassungen, system, bilderKarte, filme, dateienKarte];
  function mal() {
    const d = E.d, y = E.leib.scrollTop; E.t.textContent = d.titel; E.ab.hidden = false; E.ab.classList.toggle('an', !!d.archiviert);
    E.leib.replaceChildren(...TEILE.map(f => { try { return f(d); } catch (e) { console.error('projekt ' + f.name, e); return null; } }).filter(Boolean)); E.leib.scrollTop = y;
  }
  window.VibeProjekt = { auf, werkbank: zurWerkbank, offen: () => (E ? E.name : '') };
})();

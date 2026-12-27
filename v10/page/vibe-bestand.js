// vibe-bestand.js — the stock: what is in the workshop, in groups that fold, with adding by text, photo or speech, and editing of color, material and weight. A tab of the workshop page (vibe-werkstatt.js hands over its building blocks); server: werkstatt_bestand.py.
// A workpiece is worked out in a conversation with photos until every hole is known: a drawing grows with it, then CAD file and picture.
(() => {
  'use strict';
  let W = null, D = null, offen = null; const komma = (x, n = 1) => (x == null ? '' : String(+(+x).toFixed(n)).replace('.', ',')), KEY = 'vibeBestandAuf';
  try { offen = new Set(JSON.parse(localStorage[KEY] || '["filament"]')); } catch { offen = new Set(['filament']); }
  const merke = () => { try { localStorage[KEY] = JSON.stringify([...offen]); } catch { /* only for this visit */ } };
  const tu = (was, mehr) => W.tu('bestand', was, mehr), schlaf = ms => new Promise(r => setTimeout(r, ms));
  // a job of its own on the server (Claude looks at the photos, a file is drawn): asked for until it is done
  async function lauf(start, sag) {
    const s = await start; if (!s) return null; const t0 = Date.now();
    for (;;) { await schlaf(Date.now() - t0 < 20000 ? 900 : 2500); const d = await W.hol('lauf', '&id=' + s.lauf), l = d.lauf || {}; if (sag) sag(Math.round((Date.now() - t0) / 1000)); if (l.z === 'fertig') return Object.assign({ id: s.id }, l.ergebnis); if (l.z === 'fehler') { W.toast(l.fehler, 7000); return null; } if (Date.now() - t0 > 900000) return null; }
  }
  const bildAdr = (id, klein) => '/werkstatt/bild?was=ding&id=' + id + (klein ? '&klein=1' : ''), fotoAdr = (x, n) => '/werkstatt/bild?was=werkstueck&id=' + x.id + '&n=' + (n || 0) + '&v=' + x.render.t;

  // ---------------- one thing in a row
  function zeichen(x) {
    const k = W.el('span', 'vb-zei');          // (drawn, never the user's photo: that one shows when the thing is opened. A workpiece has the picture vibeFab drew of it)
    if (x.render) { const i = W.el('img'); i.alt = ''; i.loading = 'lazy'; i.src = fotoAdr(x); i.onerror = () => i.remove(); k.append(i); return k; }
    if (x.art === 'filament') { const s = W.el('i', 'wk-spule' + (x.farbe ? '' : ' ohne')); if (x.farbe) s.style.background = x.farbe; k.append(s); return k; }
    if (STUECK.has(x.art) && da(x.form)) { k.append(skizze(x, true)); return k; }
    if (x.farbe) { const f = W.el('i', 'vb-farbe' + (x.unter === 'platte' ? ' platte' : '')); f.style.background = x.farbe; k.append(f); return k; }
    if (x.dose != null && W.dose) { k.append(W.dose(x.dose)); return k; }
    k.append(W.bild(x.symbol || (D.gruppen.find(g => g.id === x.art) || {}).symbol || 'box')); return k;
  }
  const STUECK = new Set(['werkstueck', 'opferstueck']);          // (what is worked out in a conversation with photos)
  const klein = x => {
    const f = D.faecher.find(q => q[0] === x.fach);
    if (x.art === 'filament') return [x.hersteller, (x.sorte || x.stoff || '').replace('Matte', 'matt'), x.fach && f ? f[1] : '', x.nr];          // (F7: by that somebody chooses from the colour card)
    if (x.art === 'werkstueck') return [x.nr && x.taufe ? x.nr : '', x.entwurf ? 'noch nicht fertig erfasst' : '', masse(x.form)];          // (MA1: what stands on it in felt pen)
    if (x.art === 'opferstueck') return [x.entwurf ? 'noch nicht fertig erfasst' : '', masse(Object.assign({}, x.form, { merkmale: [] })), x.gemessen ? (x.gemessen.gilt ? 'abgetastet ' : 'war abgetastet ') + x.gemessen.wann : ''];
    if (x.fest) return [x.bestellt ? x.bestellt + ' unterwegs' : '', x.menge === 0 && !x.bestellt ? 'keiner mehr da' : x.menge ? x.z : ''];
    return [x.platte ? (D.platten[x.platte] || [''])[0] : '', x.material, x.d ? 'Ø ' + komma(x.d, 2) + ' mm' : '', x.masse];
  };
  const nenn = x => (x.nr && !x.taufe && x.art !== 'filament' ? x.nr + '  ' : '') + x.name;          // (a workpiece's name has its number in it)
  function reihe(x) {
    const r = [];
    if (x.art === 'filament') { const m = W.el('span', 'vb-rest'), b = W.el('i'); b.style.width = Math.min(100, 100 * (x.rest_g || 0) / (x.voll_g || 1000)) + '%'; b.style.background = (x.rest_g || 0) < 120 ? 'var(--wk-warn)' : ''; const g = W.el('span', 'vb-strich'); g.append(b); m.append(W.el('b', '', Math.round(x.rest_g || 0) + ' g'), g); r.push(m); }
    else if (x.art === 'opferstueck') { if (x.aktiv) r.push(W.el('em', 'vb-liegt', 'liegt auf')); }
    else r.push(W.el('span', 'wk-anz' + (x.menge ? '' : ' null'), komma(x.menge)));
    const z = W.zeile(zeichen(x), nenn(x), [...klein(x), x.ort, x.notiz].filter(Boolean).join(' · '), r, () => (STUECK.has(x.art) && (x.entwurf || !da(x.form)) ? stueck(x.id, x.art) : x.art === 'opferstueck' && window.VibeOpfer ? window.VibeOpfer.stueck(x.id) : zeige(x)));
    if (x.kommt) z.classList.add('vb-fort'); return z;
  }
  const nachher = d => { D = d.bestand; W.lade(); }, melde = () => document.dispatchEvent(new CustomEvent('vibe-bestand'));          // (the setup shows what has come in: vibe-einstellungen.js)
  // filaments in the stock are collapsible and sorted by PETG, PLA, TPU and then others; special ones such as ABS, PETG-CF and ASA belong to the others
  const SORTEN = ['PETG', 'PLA', 'TPU', 'Weitere'], sorte = x => { const m = String(x.stoff || x.sorte || '').toUpperCase().match(/^(PETG|PLA|TPU)(?!\S*-?(?:CF|GF))/); return m && !/\b[CG]F\b|-[CG]F/i.test(x.stoff + ' ' + (x.sorte || '')) ? m[1] : 'Weitere'; };
  function sorten(l) {
    return SORTEN.map(n => [n, l.filter(x => sorte(x) === n)]).filter(q => q[1].length).map(([n, q]) => {
      const k = 'filament:' + n, d = W.el('details', 'vb-sorte'), s = W.el('summary'), t = W.el('span', 'vb-name'), leib = W.el('div', 'wk-liste'), zahl = q.filter(x => x.menge !== 0 && !x.kommt).length; d.open = offen.has(k); d.dataset.g = k;
      t.append(W.el('b', '', n), W.el('small', '', String(zahl))); const p = W.el('span', 'vb-farben'); q.slice(0, 7).forEach(x => { const i = W.el('i'); if (x.farbe) i.style.background = x.farbe; p.append(i); }); s.append(t, p, W.bild('chevron-down', 'vb-pfeil')); d.append(s, leib);
      const fuell = () => { if (!leib.firstChild) leib.append(...q.map(reihe)); }; if (d.open) fuell(); d.ontoggle = e => { e.stopPropagation(); if (d.open) { offen.add(k); fuell(); } else offen.delete(k); merke(); }; return d;
    });
  }
  function gruppe(g, v) {          // (v: what was printed, only for the filament: vibe-archiv.js)
    const d = W.el('details', 'wk-karte vb-gruppe'), s = W.el('summary'), t = W.el('span', 'vb-name'), leib = W.el('div', 'wk-liste'); d.open = offen.has(g.id); d.dataset.g = g.id;
    t.append(W.el('b', '', g.name)); const zahl = g.dinge.filter(x => x.menge !== 0 && !x.kommt).length; if (zahl) t.append(W.el('small', '', String(zahl))); if (v && v.offen.length) t.append(W.el('small', 'warn', v.offen.length + (v.offen.length === 1 ? ' Frage' : ' Fragen')));
    const plus = W.taste('vb-plus', 'plus', '', e => { e.preventDefault(); e.stopPropagation(); neu(g.id); }, g.name + ' hinzufügen'), karte = g.id === 'filament' && zahl && window.VibeBlatt ? W.taste('vb-plus', 'share-2', '', e => { e.preventDefault(); e.stopPropagation(); window.VibeBlatt.zeig({ blatt: 'filament' }, 'Farbkarte'); }, 'Farbkarte zum Verschicken') : null; s.append(W.bild(g.symbol), t, ...(karte ? [karte] : []), plus, W.bild('chevron-down', 'vb-pfeil')); d.append(s, leib);
    const fuell = () => {
      if (leib.firstChild) return; if (v && window.VibeArchiv) leib.append(...window.VibeArchiv.stueck(v, nachher)); let vor = null;
      const kopfvon = x => (g.id === 'werkstueck' ? x.material || 'Ohne Material' : (g.unter.find(u => u[0] === x.unter) || [])[1] || '');
      if (g.id === 'filament') leib.append(...sorten(g.dinge)); else g.dinge.forEach(x => { const k = kopfvon(x); if (k && k !== vor) leib.append(W.el('h3', 'vb-zw', k)); vor = k; leib.append(reihe(x)); });
      if (!g.dinge.length) { const b = W.taste('wk-gross leise', 'plus', 'Hinzufügen', () => neu(g.id)); leib.append(b); }
    };
    if (d.open) fuell(); d.ontoggle = () => { if (d.open) { offen.add(g.id); fuell(); } else offen.delete(g.id); merke(); }; return d;
  }
  function male(d, w) {
    W = w; if (!d.bestand) return []; D = d.bestand;
    if (!D.gruppen.some(g => g.dinge.some(x => !x.fest)) && window.VIBE) { const s = W.teil('b-anleitung', [D.fraeserkatalog, window.VIBE.da], () => { const k = W.el('section', 'wk-karte vb-leer'); k.append(...anleitung(W, { drucker: window.VIBE.da.drucker, claude: true })); return k; }); return [s, ...D.gruppen.map(g => W.teil('b-' + g.id, [g, D.platten], () => gruppe(g)))]; }
    const t = [W.teil('b-plus', null, () => { const r = W.el('div', 'wk-reihe'); r.append(W.taste('wk-gross', 'plus', 'Hinzufügen', () => neu(''))); return r; })];
    const f = (d.faecher || []).length ? W.teil('b-ams', d.faecher, l => W.ams(l, 'Im Drucker')) : null; if (f) t.push(f);
    D.gruppen.forEach(g => { const v = g.id === 'filament' ? d.verbrauch : null; t.push(W.teil('b-' + g.id, [g, D.platten, v], () => gruppe(g, v))); }); return t;
  }

  // ---------------- something new: words, a photo, a voice
  function neu(art, foto) {          // foto: straight to the camera
    if (STUECK.has(art)) return stueck('', art); if (art === 'fraeser' && (D.fraeserkatalog || []).length) return fraeserwahl();
    const g = D.gruppen.find(x => x.id === art), b = W.blatt(g ? g.name : 'Neu im Bestand'), aus = W.el('div', 'vb-aus'), sp = art === 'filament' ? window.VibeSpule(W, g.dinge, () => s.lage()) : null; let letzt = '';          // (sp: the same with a few taps, vibe-spule.js)
    const BEI = { filament: 'z. B. eSUN PETG schwarz, halbe Rolle', fraeser: 'z. B. Kugelfräser 2 mm, drei Stück', werkzeug: 'z. B. vier kleine Schraubzwingen', elektronik: 'z. B. zwei ESP32-C3', druck3d: 'z. B. glatte Platte, gold', kleinteil: 'z. B. 50 Schrauben M3 × 10' };
    const s = window.VibeSagen({ platz: BEI[art] || 'Was hast Du? Foto, Worte oder Sprache', los: sp ? 'Speichern' : 'Eintragen', merk: 'bestand:' + (art || ''), zeilen: sp ? 1 : 2, bilder: !sp, auch: () => !!sp && sp.offen(), senden: async ({ text, bilder }) => {
      if (sp) bilder = await sp.bilder();
      if (sp && !text && !(bilder.length && sp.fehlt() === 'typ')) {          // (only tapped: it goes in as it is, nobody has to think about it. A photo without a kind: then Claude reads its label)
        const f = sp.fehlt(); if (f) { sp.zeig(f); return; } const d = await tu('filament', { werte: sp.werte(), bilder }); if (!d) return; D = d; sp.merke(); b.zu(); W.lade(); melde();
        const x = D.gruppen.flatMap(q => q.dinge).find(q => q.id === d.ding); if (x) W.rueckgaengig(x.name + ' ist drin', async () => { if (await tu('weg', { id: x.id })) W.lade(); }); return;
      }
      aus.replaceChildren(wart('Schaut sich das an')); if (sp) aus.scrollIntoView({ block: 'nearest' }); const r = await lauf(tu('sagen', { text, bilder, gruppe: art, id: letzt, werte: sp ? sp.fest() : {} }), n => { const x = aus.querySelector('small'); if (x) x.textContent = n + ' s'; });
      if (!r) { aus.replaceChildren(); throw Error('Nochmal versuchen.'); } if (r.dinge.length === 1) letzt = r.dinge[0]; const d = await W.hol('bestand'); if (d.bestand) D = d.bestand; zeigErgebnis(r); W.lade(); melde(); if (sp && r.dinge.length) { sp.merke(); sp.leer(); aus.scrollIntoView({ block: 'nearest' }); }
    } });
    function zeigErgebnis(r) {
      aus.replaceChildren(); if (r.antwort) aus.append(W.el('p', 'vb-sagt', r.antwort)); const alle = D.gruppen.flatMap(x => x.dinge), l = W.el('div', 'wk-liste');
      r.dinge.forEach(i => { const x = alle.find(q => q.id === i); if (x) l.append(reihe(x)); if (x && x.eigenschaften) l.append(eigen(x.eigenschaften)); }); if (l.firstChild) aus.append(l);
      if (r.frage) { aus.append(W.el('p', 'vb-fragt', r.frage)); aus.append(wahl(r.antworten, t => { s.setze(t); s.el.requestSubmit(); })); }
    }
    const knips = () => { const k = foto && b.box.querySelector('button[aria-label^="Foto "]'); if (k) k.click(); };          // (still in the tap that opened it: only then a phone opens its camera)
    if (sp) { const f = W.el('div', 'vb-fuss'); f.append(s.el); b.inn.append(aus, sp.el); b.box.append(f); b.box.classList.add('vb-hoch'); knips(); return; }          // (what the user can say, photograph and press stays in sight, whatever is scrolled to)
    b.inn.append(s.el, aus); knips(); if (!foto && matchMedia('(pointer:fine)').matches) s.fokus();
  }
  // the items to choose from, each with how many the user has: a tap on plus puts it in the stock
  function fraeserwahl() {
    const b = W.blatt('Fräser', () => W.lade()), l = W.el('div', 'wk-liste'), zahl = v => String(v).replace('.', ','); let kat = D.fraeserkatalog;
    const male = () => { let vor = null; l.replaceChildren(...[...kat].sort((x, y) => x.art.localeCompare(y.art) || y.d - x.d).flatMap(t => {
      const z = W.el('div', 'wk-z'), m = W.el('span', 'wk-zt'), r = W.el('div', 'vb-wz'), stelle = async n => { r.classList.add('wartet'); const r2 = await tu('bit_zahl', { id: 'bit:' + t.id, da: n, bestellt: 0 }), d = r2 && (r2.bestand || r2); if (d) { D = d; kat = d.fraeserkatalog || kat; male(); melde(); } else r.classList.remove('wartet'); };
      m.append(W.el('b', '', t.name), W.el('small', '', ['Ø ' + zahl(t.d) + ' mm', 'schneidet ' + zahl(t.l) + ' mm', t.dose ? 'Dose ' + t.dose : ''].filter(Boolean).join(' · '))); const minus = W.taste('', 'minus', '', () => stelle(t.anzahl - 1), 'Einer weniger'); minus.disabled = !t.anzahl;
      r.append(minus, W.el('b', '', String(t.anzahl)), W.taste('', 'plus', '', () => stelle(t.anzahl + 1), 'Einer mehr')); z.append(m, r); const k = t.art === vor ? [] : [W.el('h3', 'vb-zw', t.art)]; vor = t.art; return [...k, z];
    })); }; male(); b.inn.append(l);
  }
  // ---------------- how it works, with an example: a photo becomes an entry. For the setup and for a stock that is still empty. With a printer it is about spools, without one about screws
  function beispiel(art) {
    const spule = art === 'filament', k = W.el('div', 'vb-bsp'), foto = W.el('div', 'vb-bfoto'), z = W.el('div', 'vb-bz'), zei = W.el('span', 'vb-zei'), t = W.el('span', 'wk-zt');
    foto.innerHTML = spule ? '<svg viewBox="0 0 200 130" aria-hidden="true"><circle cx="78" cy="65" r="56" fill="#2b2f33"/><circle cx="78" cy="65" r="47" fill="#2f9e58"/><g fill="none" stroke="#23804a" stroke-width="1.5"><circle cx="78" cy="65" r="43"/><circle cx="78" cy="65" r="38"/><circle cx="78" cy="65" r="33"/></g><circle cx="78" cy="65" r="27" fill="#2b2f33"/><circle cx="78" cy="65" r="11" fill="#e9ecef"/><rect x="104" y="36" width="82" height="58" rx="5" fill="#fff" stroke="#c9ced3"/><g font-family="system-ui,sans-serif" fill="#1d2125"><text x="112" y="55" font-size="15" font-weight="800">PETG</text><text x="112" y="70" font-size="10.5">1.75 mm</text><text x="112" y="84" font-size="10.5">1 kg</text></g></svg>'
      : '<svg viewBox="0 0 200 130" aria-hidden="true"><rect x="26" y="30" width="148" height="78" rx="9" fill="#dfe3e7" stroke="#b9c0c6" stroke-width="2"/><g fill="#8b939b"><g id="s"><rect x="42" y="42" width="11" height="8" rx="2"/><rect x="45" y="50" width="5" height="24" rx="1"/></g><rect x="64" y="46" width="11" height="8" rx="2"/><rect x="67" y="54" width="5" height="24" rx="1"/><rect x="86" y="42" width="11" height="8" rx="2"/><rect x="89" y="50" width="5" height="24" rx="1"/><rect x="108" y="46" width="11" height="8" rx="2"/><rect x="111" y="54" width="5" height="24" rx="1"/><rect x="130" y="42" width="11" height="8" rx="2"/><rect x="133" y="50" width="5" height="24" rx="1"/><rect x="151" y="46" width="11" height="8" rx="2"/><rect x="154" y="54" width="5" height="24" rx="1"/></g><rect x="52" y="78" width="96" height="24" rx="4" fill="#fff" stroke="#c9ced3"/><text x="100" y="94" font-size="12" font-weight="800" text-anchor="middle" textLength="82" lengthAdjust="spacingAndGlyphs" font-family="system-ui,sans-serif" fill="#1d2125">M3 × 10 · 50×</text></svg>';
    foto.append(W.el('i', 'vb-bstrahl')); if (spule) { const s = W.el('i', 'wk-spule'); s.style.background = '#2f9e58'; zei.append(s); } else zei.append(W.bild('bolt'));
    t.append(W.el('b', '', spule ? 'PETG grün' : 'Zylinderkopfschraube M3 × 10'), W.el('small', '', spule ? 'Hersteller vom Etikett' : 'Schrauben')); z.append(zei, t, W.el('b', 'vb-bn', spule ? '1000 g' : '50'));
    k.append(W.el('em', '', 'Beispiel'), foto, W.bild('chevron-down', 'vb-bpfeil'), z); return k;
  }
  // claude: signed in? Without him nobody reads a photo · an(): where to sign in
  function anleitung(w, { drucker, claude, an }) {
    W = w; const art = drucker ? 'filament' : 'kleinteil', alle = D ? D.gruppen.flatMap(g => g.dinge.filter(x => !x.fest && x.menge !== 0 && !x.kommt)) : [], out = [W.el('p', 've-klein', drucker ? 'Fotografier Deine Spulen, am besten mit dem Etikett. Material, Farbe und Hersteller trägt vibeFab dann selbst ein. Beim Drucken wählst Du nur aus dem, was da ist.' : 'Fotografier eine Schachtel oder eine Handvoll Schrauben. Was es ist und wie viele, trägt vibeFab dann selbst ein. Deine Projekte nehmen zuerst, was da ist.'), beispiel(art)];
    if (alle.length) { const l = W.el('div', 'wk-liste vb-blist'); alle.slice(-6).reverse().forEach(x => { const z = W.el('div', 'wk-z'), t = W.el('span', 'wk-zt'); t.append(W.el('b', '', nenn(x)), W.el('small', '', klein(x).filter(Boolean).join(' · '))); z.append(zeichen(x), t, W.bild('check', 've-da')); l.append(z); }); out.push(l); }
    if (claude) out.push(W.taste('wk-gross', 'camera', drucker ? 'Spule fotografieren' : 'Foto machen', () => neu(art, true)), W.taste('wk-gross leise', 'pencil', 'Ohne Foto eintragen', () => neu(art)));
    else { out.push(W.el('p', 've-klein', 'Die Fotos liest Claude. Dafür muss er angemeldet sein.')); if (an) out.push(W.taste('wk-gross leise', 'key', 'Claude anmelden', an)); if (drucker) out.push(W.taste('wk-gross leise', 'pencil', 'Ohne Foto eintragen', () => neu(art))); }
    if (D && (D.fraeserkatalog || []).length) { const n = D.fraeserkatalog.reduce((s, x) => s + (x.anzahl || 0), 0), z = W.taste('wk-z ve-z', '', '', fraeserwahl, 'Fräser'), t = W.el('span', 'wk-zt'); t.append(W.el('b', '', 'Fräser'), W.el('small', '', n ? n + ' da' : 'Antippen, was Du hast')); z.append(W.bild('fraese'), t, W.bild('chevron-right')); out.push(z); }
    return out;
  }
  const wart = t => { const k = W.el('div', 'vb-wart'); k.append(W.bild('loader-circle', 'vi-dreht'), W.el('span', '', t + ' …'), W.el('small', '', '')); return k; };
  const wahl = (l, fn) => { const r = W.el('div', 'vb-wahl'); (l || []).forEach(t => r.append(W.taste('', '', t, () => fn(t)))); return r; };

  // ---------------- a thing: look at it, change it by hand
  function zeige(x) {
    // (every field is kept as it is filled in: W.sofort)
    const werte = {}, alt = k => (k === 'name' && x.art === 'werkstueck' && !x.eigen_name ? '' : x[k] == null ? '' : x[k]), merk = W.sofort(async w => { const d = await tu('speichern', { id: x.id, werte: w, bilder: [] }); if (d) { D = d; W.lade(); if (kasten && ('rest_g' in w || 'voll_g' in w)) stand(D.gruppen.flatMap(g => g.dinge).find(q => q.id === x.id)); } return !!d; }, alt);
    const setze = (k, v, ms) => { werte[k] = v; merk.setz(k, v, ms); }, b = W.blatt(nenn(x), () => merk.zu()), f = W.el('form', 'vb-form'); let liste = D.felder[x.art + '.' + (x.unter || '')] || D.felder[x.art] || []; if (x.fest) liste = liste.filter(q => ['name', 'farbe', 'ort', 'notiz'].includes(q[0]));
    const bilder = W.el('div', 'vb-bilder'); if (x.render) Array.from({ length: x.render.n }, (_, i) => bilder.append(gross(fotoAdr(x, i)))); (x.bilder || []).forEach(i => bilder.append(gross(bildAdr(i, false), bildAdr(i, true)))); if (bilder.firstChild) b.inn.append(bilder);
    let kasten = null; const stand = q => { if (!q) return; const n = window.VibeArchiv.rolle(q, d => { D = d.bestand; b.zu(); W.lade(); }); if (kasten) kasten.replaceWith(n); else b.inn.append(n); kasten = n; };          // (how much is on it: follows what is changed below)
    if (x.art === 'filament' && window.VibeArchiv) stand(x);
    if (x.art === 'werkstueck') { b.inn.append(skizze(x), W.el('p', 'vb-mass', [x.nr && x.taufe ? x.nr : '', masse(x.form)].filter(Boolean).join(' · ')), knoepfe(x, () => { b.zu(); W.lade(); }, true)); }
    const ro = x.art === 'filament' ? rolle(x, werte, f, setze) : null;
    liste.forEach(([k, name, art, mehr]) => {
      if (art === 'auswahl' && ro) { f.append(ro.feld(k, name)); return; }
      const z = W.el(art === 'farbe' ? 'div' : 'label', 'vb-f vb-' + art); z.append(W.el('span', '', name)); let i;          // (a label hands every tap on it to its first button: with colours that was the first colour)
      if (art === 'wahl') { const ist = String(x[k] || ''); i = W.el('select'); if (!mehr.some(m => m[0] === ist)) { const o = W.el('option', '', ist + (ist && k === 'voll_g' ? ' g' : '')); o.value = ist; i.append(o); } mehr.forEach(([w, t]) => { const o = W.el('option', '', t); o.value = w; o.selected = w === ist; i.append(o); }); i.onchange = () => { setze(k, i.value, 0); if (k === 'unter') { x = Object.assign({}, x, werte); merk.jetzt().then(ok => { if (ok) { b.zu(); const n = D.gruppen.flatMap(g => g.dinge).find(q => q.id === x.id); if (n) setTimeout(() => zeige(n), 60); } }); } }; }
      else if (art === 'farbe') { i = W.el('span', 'vb-fw'); const l = W.el('span', 'vb-pal'), jetzt = (x[k] || (x.art === 'fraeser' && window.VibeFraeser.farbe(x)) || '').toLowerCase(), sk = window.VibeSpektrum(jetzt, v => setz(v)), c = W.taste('vb-bunt', '', '', () => { sk.el.hidden = !sk.el.hidden; c.setAttribute('aria-expanded', !sk.el.hidden); }, 'Andere Farbe'); sk.el.hidden = true; const nah = (a, b) => [1, 3, 5].every(n => Math.abs(parseInt(a.slice(n, n + 2), 16) - parseInt(b.slice(n, n + 2), 16)) <= 16), zeig = v => { const p = [...l.children].filter(q => q !== c), da = p.find(q => nah(q.title, v)); p.forEach(q => q.classList.toggle('an', q === da)); c.classList.toggle('an', !da); }, setz = v => { setze(k, v); zeig(v); }; (x.art === 'fraeser' ? ['#33383d', '#ffffff', '#8a8f94', '#d64545', '#ee7d1a', '#e9b90c', '#2f9e55', '#2f6de0', '#6b3fa0', '#8b5a2b', '#c9a227', '#e6c9a0'] : ['#111111', '#ffffff', '#8a8f94', '#c62828', '#e87722', '#f2c12e', '#3f9b4b', '#2f6de0', '#6b3fa0', '#8b5a2b', '#c9a227', '#e6c9a0']).forEach(v => { const q = W.el('button'); q.type = 'button'; q.title = v; q.style.background = v; q.setAttribute('aria-label', 'Farbe ' + v); q.onclick = () => { sk.setz(v); setz(v); }; l.append(q); }); l.append(c); if (jetzt) zeig(jetzt); i.append(l, sk.el); }
      else {          // (feld, never i: with a unit behind it i is the box around both. Earlier, no number with g or mm was kept here)
        const lang = art !== 'zahl' && (k === 'name' || k === 'notiz'), feld = W.el(lang ? 'textarea' : 'input'); if (lang) { feld.rows = 1; feld.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); f.requestSubmit(); } }; } else feld.type = 'text'; if (art === 'zahl') feld.inputMode = 'decimal'; feld.value = art === 'zahl' ? komma(x[k], 3) : x[k] || '';
        feld.oninput = () => { const v = feld.value.trim(), ok = art === 'zahl' ? v === '' || /^\d+([.,]\d*)?$/.test(v) : k !== 'name' || !!v; feld.classList.toggle('falsch', !ok); if (ok) setze(k, v); };
        if (art === 'zahl' && mehr) { i = W.el('span', 'vb-einh'); i.append(feld, W.el('em', '', mehr)); } else i = feld;
      }
      z.append(i); f.append(z); z.dataset.k = k; if (k === 'stoff' && ro) f.append(ro.info);
    });
    const speich = async bilderNeu => { const d = await tu('speichern', { id: x.id, werte: {}, bilder: bilderNeu }); if (d) { D = d; W.lade(); } return !!d; };
    const r = W.el('div', 'wk-reihe'), datei = W.el('input'); datei.type = 'file'; datei.accept = 'image/*'; datei.hidden = true;
    datei.onchange = async () => { const q = datei.files[0]; datei.value = ''; if (!q) return; try { const id = await window.VibeSagen.hoch(q); if (await speich([id])) { bilder.append(gross(bildAdr(id, false), bildAdr(id, true))); if (!bilder.isConnected) b.inn.prepend(bilder); } } catch (e) { W.toast(e.message); } };
    r.append(W.taste('wk-gross leise', 'camera', 'Foto', () => datei.click())); f.append(datei, r); f.onsubmit = e => { e.preventDefault(); b.zu(); }; b.inn.append(f);
    if (x.fest) b.inn.prepend(zaehler(x)); else b.inn.append(W.taste('wk-gross leise vb-weg', 'trash-2', 'Aus dem Bestand nehmen', async () => { const d = await tu('weg', { id: x.id }); if (!d) return; D = d; b.zu(); W.lade(); rueck(x); }));
  }
  // how many there are and how many are on their way, both to count up and down; "Angekommen" puts the ordered ones on the shelf
  function zaehler(x) {
    const k = W.el('div', 'vb-zahl'), n = { da: x.menge || 0, bestellt: x.bestellt || 0 }; let uhr = 0, grund = '';
    const speichere = () => { clearTimeout(uhr); uhr = setTimeout(async () => { const d = await tu('bit_zahl', { id: x.id, ...n, grund }); if (d) { D = d; W.lade(); } }, 700); };
    const mal = () => {
      k.replaceChildren(...[['da', 'Da'], ['bestellt', 'Bestellt']].map(([w, t]) => {
        const z = W.el('div', 'vb-zz'), minus = W.taste('', 'minus', '', async () => { if (w === 'da') { const g = await W.frage(x.name, [['gebrochen', 'Einer ist gebrochen', 'gefahr'], ['verbraucht', 'Einer ist stumpf'], ['gezaehlt', 'Nur verzählt']]); if (!g) return; grund = g; } n[w]--; mal(); speichere(); }, t + ': einer weniger'), plus = W.taste('', 'plus', '', () => { n[w]++; mal(); speichere(); }, t + ': einer mehr');
        minus.disabled = !n[w]; z.append(W.el('span', '', t), minus, W.el('b', '', String(n[w])), plus); return z;
      }));
      if (n.bestellt) k.append(W.taste('wk-gross', 'package', n.bestellt === 1 ? 'Angekommen' : 'Alle ' + n.bestellt + ' angekommen', () => { n.da += n.bestellt; n.bestellt = 0; grund = 'geliefert'; mal(); speichere(); }));
    };
    mal(); return k;
  }
  const rueck = x => W.rueckgaengig(x.name + ' ist raus', async () => { if (await tu('zurueck', { id: x.id })) W.lade(); });
  function gross(url, kl) { const b = W.el('button'), i = W.el('img'); b.type = 'button'; b.setAttribute('aria-label', 'Bild groß'); i.alt = ''; i.src = kl || url; b.append(i); b.onclick = () => { const l = W.el('div', 'vb-voll'), g = W.el('img'); g.alt = ''; g.src = url; l.append(g); document.body.append(l); const zu = W.schicht(() => l.remove()); l.onclick = zu; }; return b; }

  // ---------------- a spool: maker, product line and colour depend on each other, whatever is not in the list can be typed; what the chosen one needs stands
  // quietly below (werkstatt_filamentdb: Open Filament Database and Bambu Studio's own profiles)
  function eigen(e, p) { p = p || W.el('p', 'vb-eig'); const w = (e && e.worte) || []; p.replaceChildren(); if (w.length) p.append(w.map(t => t.replace(/ /g, '\u00a0')).join(' · '), W.el('small', '', (/^Richt/.test(e.quelle) ? '' : 'Werte: ') + e.quelle)); return p; }
  function rolle(x, werte, f, setze) {
    const knopf = {}, info = eigen(x.eigenschaften), jetzt = k => ((k in werte ? werte[k] : x[k]) || ''), LEER = { hersteller: 'Hersteller', sorte: 'Sorte', farbe: 'Farbe' }; let d = null, nr = 0;
    const mal = () => Object.entries(knopf).forEach(([k, b]) => {
      const t = k === 'farbe' ? jetzt('farbname') || (jetzt('farbe') ? ((d && d.eigenschaften.farbname) || 'Eigene Farbe') : '') : jetzt(k), s = b.querySelector('span'); s.textContent = t || 'Wählen'; b.classList.toggle('leer', !t);
      if (k === 'farbe') { const p = W.el('i', 'vb-farbe'); b.querySelectorAll('i').forEach(q => q.remove()); b.prepend(window.VibeSpule.farbig(p, jetzt('farbe'))); }
    });
    async function frag() { const n = ++nr, r = await W.hol('filament', '&' + new URLSearchParams(Object.fromEntries(['hersteller', 'sorte', 'stoff', 'farbe', 'name'].map(k => [k, jetzt(k)])))); if (n !== nr || r.fehler) return; d = r; eigen(d.eigenschaften, info); mal(); }
    const setz = w => { Object.entries(w).forEach(([k, v]) => setze(k, v, 0)); const s = f.querySelector('[data-k=stoff] select'); if ('stoff' in w && s) s.value = w.stoff; mal(); return frag(); };
    const nimm = {
      hersteller: o => setz(o.name === jetzt('hersteller') ? {} : { hersteller: o.name, sorte: '', farbname: '' }),
      sorte: o => setz(Object.assign({ sorte: o.name }, 'stoff' in o ? { stoff: o.stoff } : {})),
      farbe: o => setz({ farbe: ([o.hex].flat().find(c => /^#/.test(c || '')) || '').toLowerCase(), farbname: o.name })
    };
    const auswahl = {          // (the makers already in the stock stand first)
      hersteller: () => { const da = [...new Set(D.gruppen.find(g => g.id === 'filament').dinge.map(q => q.hersteller).filter(Boolean))]; return [...da, ...d.hersteller.filter(h => !da.includes(h))].map(name => ({ name })); },
      sorte: () => d.sorten.map(s => Object.assign({ klein: s.name.toUpperCase().includes(s.material) ? '' : s.material }, s)), farbe: () => (d.farben.length ? d.farben : window.VibeSpule.GRUNDFARBEN)
    };
    async function waehle(k) {
      if (k === 'sorte' && !jetzt('hersteller')) k = 'hersteller';          // (the product lines are the maker's)
      if (!d) await frag(); if (!d) { W.toast('Keine Verbindung'); return; } const f = k === 'farbe';
      const eigene = fertig => {          // (a custom color: the spectrum, on top)
        let c = ''; const z = W.el('div', 'vb-eigen'), t = W.taste('wk-gross', 'check', 'Diese Farbe', () => fertig({ name: window.VibeSpektrum.wort(c), hex: c })); t.disabled = true;
        z.append(window.VibeSpektrum(jetzt('farbe'), v => { c = v; t.disabled = false; t.querySelector('span').textContent = window.VibeSpektrum.wort(v); }).el, t); return z;
      };
      window.VibeSpule.liste(W, { titel: LEER[k], alle: auswahl[k](), an: o => o.name === jetzt(f ? 'farbname' : k), nimm: nimm[k], farbe: f, frei: f ? q => ({ name: q, hex: jetzt('farbe') }) : null, oben: f ? eigene : null });
    }
    f.addEventListener('change', e => { if (!e.target.closest('[data-k=stoff]')) return; const s = d && d.sorten.find(q => q.name === jetzt('sorte')); if (s && s.stoff !== werte.stoff) setze('sorte', '', 0); mal(); frag(); });          // (another material: another product line)
    frag();
    return { info, feld(k, name) { const z = W.el('div', 'vb-f'), b = knopf[k] = W.taste('vb-ausw', '', ' ', () => waehle(k)); b.append(W.bild('chevron-down')); b.setAttribute('aria-label', name); z.append(W.el('span', '', name), b); mal(); return z; } };
  }

  // ---------------- a workpiece: its drawing from above, with measures
  const RUND = ['rund', 'rohr', 'stab'], da = f => !!(f && f.h && (RUND.includes(f.form) ? f.d : f.l && f.b));
  const masse = f => { if (!da(f)) return ''; const n = (f.merkmale || []).filter(m => m.art === 'loch' || m.art === 'langloch').length, a = (f.merkmale || []).filter(m => m.art === 'ausschnitt' || m.art === 'nut' || m.art === 'kontur' && !m.tiefe).length; return (RUND.includes(f.form) ? 'Ø ' + komma(f.d) + ' × ' + komma(f.h) : [f.l, f.b, f.h].map(v => komma(v)).join(' × ')) + ' mm' + (n ? ' · ' + n + (n === 1 ? ' Loch' : ' Löcher') : '') + (a ? ' · ' + a + (a === 1 ? ' Ausschnitt' : ' Ausschnitte') : ''); };
  const NS = 'http://www.w3.org/2000/svg', sv = (t, a, s) => { const n = document.createElementNS(NS, t); for (const k in a) n.setAttribute(k, a[k]); if (s != null) n.textContent = s; return n; };
  // an outline of lines and arcs (kontur.py): b of a corner is the tangent of a quarter of the arc's angle that runs on from it
  const bogen = (z, H) => { let d = 'M' + z[0][0] + ' ' + (H - z[0][1]); z.forEach((p, i) => { const q = z[(i + 1) % z.length], b = p[2] || 0; if (Math.abs(b) < 1e-7) { d += 'L' + q[0] + ' ' + (H - q[1]); return; } const r = (Math.hypot(q[0] - p[0], q[1] - p[1]) / 2 * (1 + b * b) / (2 * Math.abs(b))).toFixed(3); d += 'A' + r + ' ' + r + ' 0 ' + (Math.abs(b) > 1 ? 1 : 0) + ' ' + (b > 0 ? 0 : 1) + ' ' + q[0] + ' ' + (H - q[1]); }); return d + 'Z'; };
  function skizze(x, mini) {
    const f = x.form || {}, rund = RUND.includes(f.form), L = rund ? f.d : f.l, H = rund ? f.d : f.b, g = Math.max(L, H) || 100, rand = mini ? g * .04 : g * .16, s = sv('svg', { class: 'vb-skizze' + (mini ? ' mini' : ''), viewBox: [-rand, -rand * (mini ? 1 : .55), L + 2 * rand, H + rand * (mini ? 2 : 1.6)].map(v => v.toFixed(2)).join(' '), role: 'img' });
    if (!da(f)) return s; const st = g * (mini ? .012 : .005), Y = y => H - y, farbe = x.farbe || '#d9b98c', q = rund ? L / 2 : 0;          // (seen from above: front at the bottom)
    const ecken = Object.fromEntries((f.merkmale || []).filter(m => m.art === 'ecke_rund' || m.art === 'ecke_schraeg').map(m => [m.ecke, m])), e = (k, x0, y0, dx, dy) => { const m = ecken[k], r = m ? Math.min(m.d || m.l || 0, L / 2, H / 2) : 0; return [[x0 + dx[0] * r, y0 + dx[1] * r], [x0 + dy[0] * r, y0 + dy[1] * r], m && r ? m.art : '', r]; };
    if (rund) s.append(sv('circle', { cx: L / 2, cy: H / 2, r: L / 2, fill: farbe, stroke: '#0006', 'stroke-width': st })); else if ((f.umriss || []).length > 2) s.append(sv('polygon', { points: f.umriss.map(p => p[0] + ',' + Y(p[1])).join(' '), fill: farbe, stroke: '#0006', 'stroke-width': st }));
    else { const p = [e('hl', 0, 0, [0, 1], [1, 0]), e('hr', L, 0, [-1, 0], [0, 1]), e('vr', L, H, [0, -1], [-1, 0]), e('vl', 0, H, [1, 0], [0, -1])]; s.append(sv('path', { d: p.map(([a, b, art, r], i) => (i ? 'L' : 'M') + a.join(' ') + (art === 'ecke_rund' ? 'A' + r + ' ' + r + ' 0 0 1 ' + b.join(' ') : 'L' + b.join(' '))).join('') + 'Z', fill: farbe, stroke: '#0006', 'stroke-width': st })); }
    if (rund && f.form === 'rohr' && f.wand) s.append(sv('circle', { cx: L / 2, cy: H / 2, r: Math.max(0, L / 2 - f.wand), fill: 'var(--bg,#fff)', stroke: '#0006', 'stroke-width': st }));
    const text = (tx, ty, t, a) => s.append(sv('text', Object.assign({ x: tx, y: ty, 'font-size': g * .045, 'text-anchor': 'middle', class: 'vb-mz' }, a), t));
    (f.merkmale || []).forEach(m => {
      if (m.seite && m.seite !== 'oben' && m.seite !== 'unten') { if (!mini && ['loch', 'langloch', 'ausschnitt'].includes(m.art)) { const v = m.seite, px = v === 'links' ? 0 : v === 'rechts' ? L : m.x, py = v === 'vorn' ? H : v === 'hinten' ? 0 : Y(m.x); s.append(sv('path', { d: v === 'links' || v === 'rechts' ? `M${px} ${py - m.d / 2}h${v === 'links' ? 8 * st : -8 * st}v${m.d}h${v === 'links' ? -8 * st : 8 * st}` : `M${px - m.d / 2} ${py}v${v === 'hinten' ? 8 * st : -8 * st}h${m.d}v${v === 'hinten' ? -8 * st : 8 * st}`, fill: '#0005' })); } return; }
      const durch = !m.tiefe || m.tiefe >= f.h, fu = durch ? 'var(--bg,#fff)' : '#0004', a = { fill: fu, stroke: m.sicher === false ? 'var(--wk-warn,#c77700)' : '#0009', 'stroke-width': st, 'stroke-dasharray': m.seite === 'unten' ? st * 3 : 'none' };
      if (m.art === 'loch') { s.append(sv('circle', Object.assign({ cx: q + m.x, cy: Y(q + m.y), r: Math.max(m.d / 2, st) }, a))); if (!mini) text(q + m.x, Y(q + m.y) - m.d / 2 - g * .015, 'Ø ' + komma(m.d)); }
      else if (m.art === 'langloch') { const n = sv('rect', Object.assign({ x: q + m.x - m.l / 2, y: Y(q + m.y) - m.d / 2, width: m.l, height: m.d, rx: m.d / 2, transform: `rotate(${-(m.winkel || 0)} ${q + m.x} ${Y(q + m.y)})` }, a)); s.append(n); }
      else if (m.art === 'ausschnitt' || m.art === 'nut') s.append(sv('rect', Object.assign({ x: q + m.x, y: Y(q + m.y + m.b), width: m.l, height: m.b }, a)));
      else if (m.art === 'kontur') s.append(sv('path', Object.assign({ d: bogen(m.zug, H) }, a)));
      else if (['riss', 'ast', 'fleck'].includes(m.art)) s.append(sv('ellipse', { cx: q + m.x, cy: Y(q + m.y), rx: Math.max((m.l || m.d) / 2, 2 * st), ry: Math.max((m.b || m.d || 2) / 2, st), fill: '#5a2c0a55', stroke: '#5a2c0a', 'stroke-width': st, 'stroke-dasharray': st * 2 }));
    });
    if (!mini) { text(L / 2, H + g * .075, (rund ? 'Ø ' : '') + komma(L)); if (!rund) { const v = -g * .05; text(v, H / 2, komma(H), { transform: `rotate(-90 ${v} ${H / 2})` }); } text(L / 2, H + g * .135, 'vorn', { class: 'vb-mz leise' }); }
    return s;
  }
  // "Werkstück fertig erfasst", "CAD erstellen", "Render erstellen"
  function knoepfe(x, danach, liste) {
    const k = W.el('div', 'vb-kn'), arbeit = (b, was, t) => async () => { k.querySelectorAll('button').forEach(q => { q.disabled = true; }); b.classList.add('dreht'); const s = b.querySelector('span'), alt = s.textContent; const r = await lauf(tu(was, { id: x.id }), n => { s.textContent = t + ' … ' + n + ' s'; }); s.textContent = alt; b.classList.remove('dreht'); k.querySelectorAll('button').forEach(q => { q.disabled = false; }); if (r) { if ((r.offen || []).length) W.toast('Nicht gebaut: ' + r.offen.join(', '), 8000); danach(r); } };
    if (x.entwurf) { const b = W.taste('wk-gross', 'check', 'Fertig erfasst', async () => { const d = await tu('ws_fertig', { id: x.id }); if (d) { nummer(d.ding || x); danach(d); } }); b.disabled = !da(x.form); k.append(b); return k; }
    if (liste) k.append(W.taste('wk-gross leise', 'pencil', 'Weiter erfassen', () => { danach(); setTimeout(() => stueck(x.id), 60); }));
    const c = W.taste('wk-gross' + (x.cad ? ' leise' : ''), 'box', x.cad ? 'CAD neu erstellen' : 'CAD erstellen', null), r = W.taste('wk-gross' + (x.cad && !x.render ? '' : ' leise'), 'image', x.render ? 'Render neu erstellen' : 'Render erstellen', null); c.onclick = arbeit(c, 'ws_cad', 'Zeichnet'); r.onclick = arbeit(r, 'ws_render', 'Rechnet'); k.append(c, r);
    if (x.cad) { const a = W.el('a', 'wk-gross leise'); a.href = '/werkstatt/bild?was=werkstueck&id=' + x.id + '&n=step'; a.download = x.name.replace(/[^\wäöüÄÖÜß×. -]/g, '') + '.step'; a.append(W.bild('download'), W.el('span', '', 'STEP-Datei')); k.append(a); }
    return k;
  }
  // its number, big: to be written on the piece with a felt pen
  function nummer(x) { if (!x.nr) return; const b = W.blatt('Fertig erfasst'), k = W.el('div', 'vb-nr'); k.append(W.el('b', '', x.nr), W.el('span', '', 'Schreib sie mit Filzstift drauf')); b.inn.append(k, W.taste('wk-gross', 'check', 'Steht drauf', () => b.zu())); }
  // the page on which a piece is worked out
  async function stueck(id, art) {
    const opfer = art === 'opferstueck', WORT = opfer ? 'Opferstück' : 'Werkstück';
    const l = W.el('section', 'wk-rahmen vb-st'), k = W.el('header', 'wk-kopf'), leib = W.el('div', 'vb-stl'), oben = W.el('div', 'vb-sto'), rede = W.el('div', 'vb-rede'), unten = W.el('div', 'vb-stu'), name = W.el('b', '', WORT + ' erfassen'); let x = null, sp = null;
    const zu = W.schicht(() => { l.remove(); W.lade(); }); k.append(W.taste('wk-zu', 'chevron-left', '', zu, 'Zurück'), name); leib.append(oben, rede); l.append(k, leib, unten); document.body.append(l);
    const lies = async () => { const d = await W.hol('ding', '&id=' + id); if (d.ding) { x = d.ding; mal(); } };
    function mal(frage) {
      oben.replaceChildren(); rede.replaceChildren(); if (!x) { rede.append(W.el('p', 'vb-sagt', opfer ? 'Mach ein Foto von oben und sag, was es ist und wie groß. Zum Beispiel: MDF-Platte, 30 mal 21 Zentimeter, 18 dick, vier Schrauben.' : 'Mach ein Foto von oben und sag Material und Maße, zum Beispiel: Eiche, 30 mal 20 Zentimeter, 2 dick, ein Loch in der Mitte.')); return; }
      if (da(x.form)) oben.append(skizze(x), W.el('p', 'vb-mass', [x.material, masse(x.form)].filter(Boolean).join(' · '))); name.textContent = (x.nr && !x.taufe ? x.nr + '  ' : '') + (/^Neues (Werkstück|Opferstück)$/.test(x.name) ? 'erfassen' : x.name);
      if (x.render) oben.prepend(gross(fotoAdr(x)));
      (x.verlauf || []).forEach(v => { const p = W.el('div', 'vb-v ' + v.wer); (v.bilder || []).forEach(b => p.append(gross(bildAdr(b, false), bildAdr(b, true)))); if (v.text) p.append(W.el('span', '', v.text)); rede.append(p); });
      if (frage && (frage.antworten || []).length) rede.append(wahl(frage.antworten, t => { sp.setze(t); sp.el.requestSubmit(); }));
      if (da(x.form)) rede.append(knoepfe(x, () => lies())); requestAnimationFrame(() => { leib.scrollTop = leib.scrollHeight; });
    }
    sp = window.VibeSagen({ platz: 'Foto, Maße, Antwort …', senden: async ({ text, bilder }) => {
      if (x) { rede.querySelectorAll('.vb-wahl,.vb-kn').forEach(n => n.remove()); const p = W.el('div', 'vb-v er'); bilder.forEach(b => p.append(gross(bildAdr(b, false), bildAdr(b, true)))); if (text) p.append(W.el('span', '', text)); rede.append(p); } else rede.replaceChildren();
      const w = wart('Schaut es sich an'); rede.append(w); leib.scrollTop = leib.scrollHeight; const st = tu('ws_sagen', { id, text, bilder, art }).then(s => { if (s && s.id) id = s.id; return s; }), r = await lauf(st, n => { w.lastChild.textContent = n + ' s'; }); w.remove(); if (id) { const d = await W.hol('ding', '&id=' + id); if (d.ding) x = d.ding; } mal(r); if (!r) throw Error('Nochmal versuchen.');
    } });
    unten.append(sp.el); mal(); if (id) lies();
  }
  // one thing of the stock, opened from anywhere (a bit whose colour is missing leads here)
  async function oeffne(id) {
    W = W || window.VibeWerkstatt; if (window.VibeFraesjob) await window.VibeFraesjob.zu(); const d = await W.hol('bestand'); if (!d.bestand) { W.toast(d.fehler || 'Der Bestand antwortet gerade nicht.'); return; } D = d.bestand; if (D.gruppen.some(g => g.id === id)) { offen.add(id); merke(); W.geh('bestand'); setTimeout(() => { const g = document.querySelector('.vb-gruppe[data-g="' + id + '"]'); if (g) { g.open = true; g.scrollIntoView({ block: 'start' }); } }, 700); return; } W.geh('bestand');
    const x = D.gruppen.flatMap(g => g.dinge).find(q => q.id === id); if (!x) { W.toast('Das steht nicht im Bestand'); return; } setTimeout(() => zeige(x), 80);
  }
  window.VibeBestand = { oeffne, male, anleitung, async hol(w) { W = w; const d = await W.hol('bestand'); if (d.bestand) D = d.bestand; return !!D; }, stueck: (id, art) => { W = W || window.VibeWerkstatt; return stueck(id, art); }, neu, skizze, masse, daten: () => D };
})();

// vibe-archiv.js — the archive of everything the owner printed, with the option to re-slice a print and send it to the slicer by a button. A page over the workshop, opened from the tab Drucker: tiles by month, a search, a tap opens one print with its picture, film, filaments and runs. Server: werkstatt_archiv.py.
// Beside it the small pieces for the filament group of the stock (vibe-bestand.js puts them in place; server: werkstatt_verbrauch.py):
//   VibeArchiv.auf(id?)            the archive, or one print of it
//   VibeArchiv.stueck(v, nach)     "Womit gedruckt?", one tap each, and what was printed last
//   VibeArchiv.rolle(x, nach)      a spool's sheet: weighing, and which prints took how much
//   VibeArchiv.schale              what vibe-slicer.js needs around it to show a print of the archive (in a project vibe-schale.js gives it that)
(() => {
  'use strict';
  const W = () => window.VibeWerkstatt, SEITE = 40; let E = null;
  const komma = (x, n = 0) => (+(+x).toFixed(n)).toLocaleString('de-DE', { useGrouping: false }), gramm = g => (g == null ? '' : g > 0 && g < 10 ? komma(g, 1) + ' g' : komma(g) + ' g');
  const dauer = m => { m = Math.round(m); return m >= 60 ? Math.floor(m / 60) + ' h' + (m % 60 ? ' ' + m % 60 + ' min' : '') : m + ' min'; };
  const tag = (t, voll) => { const d = new Date(t * 1000), h = new Date(), n = Math.round((new Date(h.getFullYear(), h.getMonth(), h.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 864e5); return !voll && n === 0 ? 'heute' : !voll && n === 1 ? 'gestern' : d.toLocaleDateString('de-DE', Object.assign({ day: 'numeric', month: 'short' }, d.getFullYear() === h.getFullYear() ? {} : { year: 'numeric' })); };
  const uhr = t => new Date(t * 1000).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }), monat = t => new Date(t * 1000).toLocaleDateString('de-DE', { month: 'long', year: 'numeric' }), matt = s => String(s || '').replace('Matte', 'matt');
  const bildAdr = (x, art) => '/werkstatt/bild?was=archiv&id=' + x.id + '&art=' + (!art && x.anders && x.anders.z === 'fertig' && !x.anders.vorrat ? 'n&v=' + encodeURIComponent(x.anders.v || '') : (art || '') + '&v=' + x.bild), weg = (was, id, n) => '/werkstatt/archiv/' + was + '?id=' + id + '&n=' + (n || 0);
  const punkt = farbe => { const i = W().el('i', 'va-punkt' + (farbe ? '' : ' ohne')); if (farbe) i.style.background = farbe; return i; };
  function foto(x, art, c) { const b = W().el('span', 'va-b ' + (c || '')); const r = art === 'k' && x.render && !(x.anders && x.anders.z === 'fertig'); if (x.bild || r) { const i = W().el('img'); i.alt = ''; i.loading = 'lazy'; i.decoding = 'async'; i.src = r ? x.render : bildAdr(x, art); if (r) b.classList.add('render'); i.onerror = () => { i.remove(); b.prepend(W().bild('3d-druck')); }; b.append(i); } else b.append(W().bild(x.film && !(x.fil || []).length ? 'video' : '3d-druck')); return b; }

  // ---------------- the tiles
  function kachel(x) {
    const k = W().el('button', 'va-k'), b = foto(x, 'k'), t = W().el('small'), z = W().el('small'); k.type = 'button'; k.dataset.id = x.id; k.dataset.enOk = ''; if (x.n > 1) b.append(W().el('em', '', x.n + '×')); if (x.film) b.append(W().bild('video', 'va-film'));
    t.textContent = [tag(x.t), x.min ? dauer(x.min) : ''].filter(Boolean).join(' · '); z.append(...x.fil.filter(f => f.farbe).slice(0, 5).map(f => punkt(f.farbe)), W().el('span', '', gramm(x.g))); k.append(b, W().el('b', '', x.name + (x.platte ? ' · Platte ' + x.platte : '')), t); if (x.g != null) k.append(z); if (E.wahl && E.wahl.has(x.id)) k.classList.add('gew'); k.onclick = () => { if (!E.wahl) { zeige(x.id, x.name); return; } const an = !E.wahl.has(x.id); if (an) E.wahl.add(x.id); else E.wahl.delete(x.id); k.classList.toggle('gew', an); k.setAttribute('aria-pressed', String(an)); leiste(); }; return k;
  }
  async function mehr(neu) {          // (the next page is fetched when the end comes near; a newer search wins over a slow answer)
    if (!E || (E.laedt && !neu) || (!neu && E.da >= E.gesamt)) return; const nr = E.nr = (E.nr || 0) + 1; E.laedt = true; if (neu) { E.da = 0; E.gesamt = 1; E.monat = ''; E.ids = new Set(); }
    const d = await W().hol('archiv', '&n=' + SEITE + '&ab=' + E.da + (E.art ? '&art=' + E.art : '') + '&suche=' + encodeURIComponent(E.feld.value.trim())); if (!E || nr !== E.nr) return; E.laedt = false; const a = d.archiv; if (a && a.neben) { E.neben = a.neben; stufen(); } if (a && E.art === 'korb') { malKorb(a.korb || []); return; }
    if (!a) { if (!E.da) E.liste.replaceChildren(W().leer('wifi-off', d.fehler || 'Nicht erreichbar', '', W().taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => mehr(true)))); return; }
    if (neu) { E.liste.replaceChildren(); E.liste.scrollTop = 0; } E.gesamt = a.eintraege.length ? a.gesamt : E.da; E.da += a.eintraege.length;
    if (!E.da) { E.liste.replaceChildren(a.baut ? wart(a.baut) : a.fehler ? W().leer('triangle-alert', a.fehler) : W().leer(E.feld.value ? 'search' : 'archive', E.feld.value ? 'Nichts gefunden' : 'Noch nichts gedruckt')); if (!E.feld.value && !E.art && window.VibeHistorie && E.liste.firstChild) E.liste.firstChild.append(W().taste('wk-gross', 'history', 'Frühere Drucke holen', () => window.VibeHistorie.auf(W()))); if (a.baut) { clearTimeout(E.uhr); E.uhr = setTimeout(() => mehr(true), 1500); } return; }
    if (neu && a.klemmt && !E.feld.value) { const h = W().el('div', 'wk-hinweis stark'); h.append(W().bild('triangle-alert'), W().el('span', '', 'Seit ' + tag(a.klemmt.seit) + ' kommen keine neuen Dateien und Filme ins Archiv.')); E.liste.append(h); }
    if (E.vorwahl && E.wahl) { a.eintraege.forEach(x => { if (!x.film) E.wahl.add(x.id); }); if (E.da >= E.gesamt) E.vorwahl = false; leiste(); }          // nothing is lost with these: ticked. Where a recording hangs on it, that is the owner's decision
    a.eintraege.filter(x => !E.ids.has(x.id)).forEach(x => { E.ids.add(x.id); const m = monat(x.t); if (m !== E.monat) { E.monat = m; E.gitter = W().el('div', 'va-gitter'); E.liste.append(W().el('h2', '', m), E.gitter); } E.gitter.append(kachel(x)); });
    E.sicht.unobserve(E.ende); E.ende.remove(); if (E.da < E.gesamt) { E.liste.append(E.ende); E.sicht.observe(E.ende); } if (a.baut) { clearTimeout(E.uhr); E.uhr = setTimeout(() => { if (E && E.liste.scrollTop < 50 && !E.feld.value) mehr(true); }, 4000); }
  }
  const wart = b => { const l = W().leer('loader-circle', 'Archiv wird eingelesen', b[1] ? b[0] + ' von ' + b[1] : ''); l.firstChild.classList.add('vi-dreht'); return l; };

  // ---------------- put aside and deleted (werkstatt_archivkorb.py). One by one on its page, or several ticked here
  const zahlwort = (n, wort) => n === 1 ? wort : n + ' Drucke';
  async function tue(was, ids, sagt) { const d = await W().tu('archiv', was, ids); if (!d || !E) return false; E.neben = d.neben; W().toast(sagt, 3000); return d; }
  function stufen() {
    const n = E.neben || {}, l = [['', 'Alle'], ['ohne', 'Ohne Datei ' + (n.ohne || '')], ['archiv', 'Archiviert ' + (n.archiv || '')], ['korb', 'Papierkorb ' + (n.korb || '')]]; E.arten.hidden = !(n.archiv || n.korb || n.ohne || E.art);
    E.arten.replaceChildren(...l.filter(([k]) => !k || n[k] || E.art === k).map(([k, t]) => { const b = W().taste('', '', t.trim(), () => { if (E.art === k) return; E.art = k; waehlen(k === 'ohne'); E.vorwahl = k === 'ohne'; mehr(true); }); b.classList.toggle('an', E.art === k); b.setAttribute('aria-pressed', String(E.art === k)); return b; }));
    E.waehl.hidden = E.art === 'korb' && !n.korb;
  }
  function waehlen(an) { if (!E) return; E.wahl = an ? new Set() : null; E.l.classList.toggle('waehlt', !!an); E.waehl.textContent = an ? 'Fertig' : 'Auswählen'; if (!an) E.liste.querySelectorAll('.gew').forEach(k => k.classList.remove('gew')); leiste(); }
  function leiste() {
    const n = E.wahl ? E.wahl.size : 0, ids = () => [...E.wahl], fertig = async (was, d, sagt) => { if (await tue(was, d, sagt)) { waehlen(false); mehr(true); } }; E.fuss.hidden = !n; if (!n) return;
    const weg = W().taste('wk-gross', 'trash-2', E.art === 'korb' ? 'Endgültig' : 'Löschen', () => { if (E.art === 'korb') sicher(ids()); else fertig('weg', { ids: ids() }, zahlwort(n, 'Liegt') + (n === 1 ? '' : ' liegen') + ' im Papierkorb'); }, 'Löschen');
    const hin = E.art === 'korb' ? W().taste('wk-gross leise', 'rotate-ccw', 'Zurückholen', () => fertig('zurueck', { keys: ids() }, 'Wieder im Archiv')) : E.art === 'archiv' ? W().taste('wk-gross leise', 'rotate-ccw', 'Zurückholen', () => fertig('auspacken', { ids: ids() }, 'Wieder in der Liste')) : W().taste('wk-gross leise', 'archive', 'Archivieren', () => fertig('archivieren', { ids: ids() }, n === 1 ? 'Archiviert' : n + ' archiviert'));
    E.fuss.replaceChildren(W().el('b', '', String(n)), hin, weg);
  }
  function sicher(keys) {          // (the one thing here that cannot be taken back)
    const b = W().blatt('Endgültig löschen?'); b.inn.append(W().el('p', 'wk-hin', (keys.length === 1 ? 'Die Druckdatei und ihre Aufnahme sind' : 'Die Druckdateien und Aufnahmen von ' + keys.length + ' Drucken sind') + ' danach weg.'), W().taste('wk-gross', 'trash-2', 'Endgültig löschen', async () => { b.zu(); if (await tue('endgueltig', { keys }, 'Gelöscht')) { waehlen(false); mehr(true); } }));
  }
  function malKorb(l) {
    E.gesamt = 0; if (!l.length) { E.liste.replaceChildren(W().leer('trash-2', 'Der Papierkorb ist leer')); return; }
    const g = W().el('div', 'va-gitter'); g.append(...l.map(e => { const k = W().el('button', 'va-k'), b = W().el('span', 'va-b'); k.type = 'button'; if (e.foto) { const i = W().el('img'); i.alt = ''; i.src = e.foto; i.onerror = () => { i.remove(); b.append(W().bild('3d-druck')); }; b.append(i); b.classList.add('render'); } else b.append(W().bild('3d-druck'));
      k.append(b, W().el('b', '', e.name + (e.platte ? ' · Platte ' + e.platte : '')), W().el('small', '', 'gelöscht ' + tag(e.t))); k.onclick = () => { if (!E.wahl) waehlen(true); const an = !E.wahl.has(e.key); if (an) E.wahl.add(e.key); else E.wahl.delete(e.key); k.classList.toggle('gew', an); if (!E.wahl.size) waehlen(false); else leiste(); }; return k; })); E.liste.replaceChildren(g);
  }
  function kopfTun(d) {          // on the page of one print: aside, or away
    const raus = id => { const k = E.liste.querySelector('[data-id="' + id + '"]'); if (k) k.remove(); E.gesamt = Math.max(0, E.gesamt - 1); }, zu = () => { raus(d.id); stufen(); if (E.tiefer) E.tiefer(); };
    E.oben.replaceChildren(W().taste('wk-zu', d.beiseite ? 'rotate-ccw' : 'archive', '', async () => { if (await tue(d.beiseite ? 'auspacken' : 'archivieren', { ids: [d.id] }, d.beiseite ? 'Wieder in der Liste' : 'Archiviert')) zu(); }, d.beiseite ? 'Zurückholen' : 'Archivieren'), W().taste('wk-zu', 'trash-2', '', async () => { if (await tue('weg', { ids: [d.id] }, 'Liegt im Papierkorb')) zu(); }, 'Löschen'));
  }

  // ---------------- one print
  const ZU = { fertig: ['circle-check', 'gut', 'fertig'], abbruch: ['circle-stop', 'warn', 'abgebrochen'], laeuft: ['loader-circle', 'vi-dreht an', 'läuft'], geschickt: ['circle', '', 'an den Drucker geschickt'] };
  async function zeige(id, name) {
    if (!E) return; const s = W().el('div', 'mu-leib va-druck'), alt = E.name.textContent; s.append(W().leer('loader-circle', '')); s.firstChild.firstChild.classList.add('vi-dreht'); E.liste.hidden = E.suche.hidden = E.arten.hidden = true; E.oben.replaceChildren(); E.name.textContent = name || 'Druck'; E.l.append(s);
    E.tiefer = W().schicht(() => { s.querySelectorAll('video').forEach(v => { v.pause(); v.removeAttribute('src'); v.load(); }); s.remove(); if (E) { E.tiefer = null; E.name.textContent = alt; if (E.nur) { setTimeout(() => { if (E) E.zu(); }, 80); return; } E.liste.hidden = E.suche.hidden = false; E.oben.replaceChildren(E.waehl); stufen(); } });
    const d = await W().hol('archivdruck', '&id=' + encodeURIComponent(id)); if (!s.isConnected) return; if (!d.druck) { s.replaceChildren(W().leer('triangle-alert', d.fehler || 'Nicht im Archiv')); return; } male(s, d.druck); E.name.textContent = (d.druck.platte ? 'Platte ' + d.druck.platte + ' · ' : '') + (d.druck.titel || d.druck.name); if (!d.druck.eigen) kopfTun(d.druck);
  }
  // which project a print belongs to: a word finds it, and what is not there yet becomes a new one
  async function umzug(s, d) {
    const b = W().blatt('Projekt'), f = W().el('input', 'vb-such'), l = W().el('div', 'wk-liste'); f.type = 'search'; f.placeholder = 'Suchen oder neuer Name'; f.autocomplete = 'off'; f.setAttribute('aria-label', 'Projekt suchen oder neuer Name'); b.inn.append(f, l); l.append(W().leer('loader-circle', ''));
    const a = (await W().hol('heimatwahl')).wahl || [], glatt = t => String(t).toLowerCase().normalize('NFKD').replace(/[^a-z0-9]+/g, ''); if (!l.isConnected) return;
    const setz = async (ziel, name) => { b.zu(); const r = await W().tu('archiv', 'heimat', { id: d.id, ziel }); if (!r || !r.druck) return; if (s.isConnected) male(s, r.druck); W().rueckgaengig('Gehört jetzt zu ' + name, async () => { const z = await W().tu('archiv', 'heimat', { id: d.id, ziel: r.vorher }); if (z && z.druck && s.isConnected) male(s, z.druck); }); };
    const mal = () => { const w = f.value.trim(), g = glatt(w), t = g ? a.filter(q => glatt(q.name).includes(g)) : a, neu = w && !a.some(q => glatt(q.name) === g) ? [W().zeile(W().bild('plus'), w, 'Neues Projekt', '', () => setz('+' + w, w))] : []; l.replaceChildren(...t.slice(0, 60).map(q => W().zeile(W().bild('folder'), q.name, '', d.wo && d.wo.titel === q.name ? W().bild('check') : '', () => setz(q.k, q.name))), ...neu); };
    f.oninput = mal; mal();
  }
  function male(s, d) {
    const buehne = W().el('div', 'va-buehne'), wahl = W().el('div', 'wk-stufen va-wahl'), film = d.laeufe.find(r => r.film), da = d.schau && d.schau.foto ? ['render', 'Bild'] : null, farbig = d.anders && d.anders.z === 'fertig' && !d.anders.vorrat, arten = [farbig ? null : da, d.bild ? ['bild', 'Modell'] : null, farbig ? da : null, d.foto ? ['foto', 'Foto'] : null, film ? ['film', 'Film'] : null].filter(Boolean);
    // the film: the time lapse of the run with both ways out of here; the hours behind it stay one tap away (werkstatt_film.py makes them by themselves, or now)
    const beiwerk = W().el('div', 'va-film-z'), zr = r => '/werkstatt/filme/datei?druck=' + d.id + '&n=' + r.n, abspielen = (src, poster, schleife) => { const v = W().el('video'); v.autoplay = v.playsInline = true; v.loop = !!schleife; v.muted = !!schleife; v.preload = 'metadata'; if (poster) v.poster = poster; v.src = src; v.onerror = () => { if (v.getAttribute('src')) W().toast('Der Film lässt sich nicht abspielen'); }; buehne.replaceChildren(v); buehne.classList.add('film'); return window.VibeFilm.regler(v); };
    // the photos Blender has made of it, and the model in the same place: swiped, zoomed, and after a tap in the user's hand (vibe-drei.js). "Modell" is the same thing without the tap
    let schau = null; const render = () => { if (schau) return schau; const D = window.VibeDrei; schau = D.buehne({ bilder: D.schauBilder(d.schau).map(x => Object.assign(x, { name: d.name })), gross: (n, lage) => window.VibeSchau(d.schau, n, lage), zustand: z => { if (schau && buehne.contains(schau)) tab(z === 'drei' && arten.some(([k]) => k === 'bild') ? 'bild' : 'render'); } });
      fetch('/werkstatt/stand?was=schau&mappe=' + encodeURIComponent(d.schau.mappe) + '&datei=' + encodeURIComponent(d.schau.datei), { cache: 'no-store' }).then(r => r.json()).then(r => { if (r.schau && r.schau.z === 'da' && r.schau.bilder > 1) schau.setze(D.schauBilder(d.schau, r.schau.bilder).map(x => Object.assign(x, { name: d.name }))); }).catch(() => {}); return schau; };
    const tab = k => [...wahl.children].forEach(b => { b.classList.toggle('an', b.dataset.k === k); b.setAttribute('aria-pressed', String(b.dataset.k === k)); });
    let filmuhr = 0; const spiel = r => {
      clearTimeout(filmuhr); const z = r.film.zr || {}, j = z.rechnet, los = j && (j.z === 'wartet' || j.z === 'laeuft'), roh = r.film.art === 'mp4' ? W().taste('wk-gross leise', 'video', 'Ganze Aufnahme' + (r.film.min ? ', ' + dauer(r.film.min) : ''), () => beiwerk.replaceChildren(abspielen(weg('film', d.id, r.n), d.bild && bildAdr(d)))) : Object.assign(W().el('a', 'wk-gross leise'), { href: weg('film', d.id, r.n) + '&laden=1', download: '' }); if (r.film.art !== 'mp4') roh.append(W().bild('download'), W().el('span', '', 'Ganze Aufnahme, ' + komma(r.film.mb) + ' MB'));
      if (z.da) { beiwerk.replaceChildren(abspielen(zr(r), zr(r) + '&bild=1', true), window.VibeFilm.knoepfe(zr(r), d.name.replace(/[\\/:*?"<>|]+/g, '-') + ' Zeitraffer.mp4', 'video/mp4'), roh, W().taste('wk-gross leise', 'trash-2', 'Zeitraffer löschen', async () => { const n = await W().tu('film', 'druck_weg', { id: d.id, n: r.n }); if (!n) return; r.film.zr = n.film; W().toast('Zeitraffer gelöscht', 2500); spiel(r); })); return; }
      buehne.replaceChildren(foto({ film: r.film })); buehne.classList.remove('film');
      if (los) { const k = W().el('div', 'fi-stand'), p = Math.round(100 * j.anteil); k.append(W().el('b', '', j.z === 'wartet' ? 'Wartet auf den Film davor' : 'Zeitraffer entsteht'), W().balken(p), W().el('small', '', (j.z === 'wartet' ? '' : p + ' % · ') + (j.rechner || 'Server'))); beiwerk.replaceChildren(k, roh); filmuhr = setTimeout(async () => { const n = await W().hol('archivdruck', '&id=' + d.id); if (!buehne.isConnected) return; const q = n.druck && n.druck.laeufe.find(x => x.n === r.n); if (q && q.film) r.film = q.film; spiel(r); }, 1500); return; }
      beiwerk.replaceChildren(W().taste('wk-gross', 'video', 'Zeitraffer rechnen', async () => { const n = await W().tu('film', 'druck', { id: d.id, n: r.n, sek: 30 }); if (n) { r.film.zr = n.film; spiel(r); } }), roh);
    };
    const eins = da && !farbig && d.form && window.VibeDrei;          // (photo and model stand in one place)
    const art = k => { tab(k); clearTimeout(filmuhr); if (k === 'film') { spiel(film); return; } if (eins && (k === 'render' || k === 'bild')) { beiwerk.replaceChildren(); buehne.classList.remove('film', 'dreht'); buehne.classList.add('foto'); const war = schau, b = render(); if (!buehne.contains(b)) buehne.replaceChildren(b); if (k === 'bild') b.drei(); else if (war) b.still(); return; } beiwerk.replaceChildren(); buehne.classList.remove('film'); buehne.classList.toggle('foto', k === 'foto' || k === 'render'); const f = k === 'render' ? render() : k ? foto(d, k === 'foto' ? 'f' : '') : foto({ film: d.film }); buehne.classList.toggle('dreht', k === 'bild' && !!d.form && !!window.VibeDrei); buehne.replaceChildren(k === 'bild' && d.form && window.VibeDrei ? window.VibeDrei.feld('&archiv=' + d.id, f, d.name) : f); };          // (the model itself, to turn with a finger; the picture stands there until it has come)
    arten.forEach(([k, t]) => { const b = W().taste('', '', t, () => art(k)); b.dataset.k = k; wahl.append(b); }); art(arten.length && arten[0][0] !== 'film' ? arten[0][0] : '');
    // the filament first: a tap on it, another of the user's spools, and it is cut anew by itself, with a progress bar; then the one button (werkstatt_umfaerben.py)
    const an = d.anders, neu = (an && an.spulen) || {}, fertig = an && an.z === 'fertig', reihen = l => { const q = W().el('div', 'wk-liste'); q.append(...l); return q; }, dl = d.eigen ? { n: 0 } : d.laeufe.find(q => q.datei), teile = [buehne]; if (arten.length > 1) teile.push(wahl);
    // its picture is being made: it comes by itself
    if (d.schau && !d.schau.foto && (d.bild_z === 'wartet' || d.bild_z === 'laeuft')) { const h = W().el('p', 'wk-hin', 'Bild wird gerechnet …'); teile.push(h); const warte = () => setTimeout(async () => { if (!h.isConnected) return; const n = await W().hol('archivdruck', '&id=' + encodeURIComponent(d.id)); if (!h.isConnected) return; if (n.druck && n.druck.schau && n.druck.schau.foto) { const y = s.scrollTop; male(s, n.druck); s.scrollTop = y; } else warte(); }, 5000); warte(); }
    teile.push(beiwerk);
    // the way to the project it belongs to, right under it
    const zum = d.wo && window.VibeGanz && window.VibeGanz(d.wo, 'va-wo'); if (zum) { zum.replaceChildren(W().bild('folder'), W().el('span', '', d.wo.titel), W().bild('chevron-right')); zum.setAttribute('aria-label', 'Zum Projekt ' + d.wo.titel); }
    // and the user can say which one it is (every print has a project; where nothing proves it, the AI has put it there)
    { const r = W().el('div', 'va-heim'); r.append(zum || W().el('span', 'va-wo', 'Kein Projekt'), W().taste('va-stift', 'pencil', '', () => umzug(s, d), 'Projekt ändern')); teile.push(r); }
    const setze = async (n, spule) => { const r = await W().tu('archiv', 'filament', { id: d.id, n, spule }); if (r && r.druck && s.isConnected) male(s, r.druck); };
    if (d.filamente.length) teile.push(W().karte('', W().kopf('disc-3', 'Filament'), reihen(d.filamente.map(f => {
      const x = neu[f.n], farbe = x ? x.farbe : f.farbe, g = x && an.je && an.je[f.n] != null ? an.je[f.n] : f.g, i = W().el('i', 'wk-spule' + (farbe ? '' : ' ohne')), damals = [matt(f.profil), f.farbname].filter(Boolean).join(' '); if (farbe) i.style.background = farbe;
      const klein = [x ? 'statt ' + damals : f.farbname, f.duese && d.filamente.length > 1 && !x ? 'Düse ' + f.duese : ''].filter(Boolean).join(' · '), wenig = x && x.rest_g != null && g != null && x.rest_g < g ? W().el('span', 'warn', 'Nur noch ' + gramm(x.rest_g) + ' drauf') : null;
      return W().zeile(i, x ? x.name : matt(f.profil), wenig ? [W().el('span', '', klein), wenig] : klein, [W().el('span', 'va-g', gramm(g)), ...(d.kann ? [W().bild('chevron-down')] : [])], d.kann && window.VibeSpule ? async () => {
        const w = await window.VibeSpule.wahl(W(), { titel: 'Filament', an: x && x.id, stoff: f.stoff, braucht: f.g, weg: x ? 'Wie damals: ' + damals : '' }); if (w !== undefined && s.isConnected) await setze(f.n, w ? w.id : '');
      } : null);
    }))));
    const tun = W().el('div', 'va-tun'); teile.push(tun);
    if (an && an.z === 'laeuft') {
      const nr = s.nr = (s.nr || 0) + 1, k = W().karte('fi-stand'), b = W().el('b'), z = W().el('small'); let balken = W().balken(0); k.append(b, balken, z); tun.append(k);
      const mal = a => { b.textContent = 'Wird neu geslict'; z.textContent = a.prozent + ' % · ' + a.text; const n = W().balken(a.prozent); balken.replaceWith(n); balken = n; }; mal(an);
      const schau = async () => { if (!s.isConnected || s.nr !== nr) return; const n = await W().hol('archivdruck', '&id=' + d.id); if (!s.isConnected || s.nr !== nr) return; if (n.druck && !(n.druck.anders && n.druck.anders.z === 'laeuft')) { male(s, n.druck); return; } if (n.druck) mal(n.druck.anders); setTimeout(schau, 900); }; setTimeout(schau, 900);
    } else {
      s.nr = (s.nr || 0) + 1; if (an && an.z === 'fehler') { const h = W().el('div', 'wk-hinweis stark'); h.append(W().bild('triangle-alert'), W().el('span', '', an.fehler)); tun.append(h); }
      if (d.x2d && window.VibeLaden && !(an && an.z === 'fehler')) tun.append(window.VibeLaden.knopf(d.x2d, { laden: () => W().tu('archiv', 'laden', { id: d.id }) }));          // (cut for this printer: the file goes onto it as it is)
      else if (d.kann && !an) tun.append(W().taste('wk-gross', '3d-druck', 'Für den ' + VIBE.drucker + ' slicen', async e => { e.currentTarget.disabled = true; const r = await W().tu('archiv', 'x2d', { id: d.id }); if (r && r.druck && s.isConnected) male(s, r.druck); else e.target.closest('button').disabled = false; }));
      if (d.x2d_nicht && !an) tun.append(W().el('p', 'wk-hin', 'Für den ' + VIBE.drucker + ' ging es nicht von selbst: ' + d.x2d_nicht));
      (fertig && an.hinweise || []).forEach(h => tun.append(W().el('p', 'wk-hin', h)));
    }
    const w = d.werte, min = fertig ? an.minuten : d.min, g = fertig ? an.gramm : d.g, l = [min ? ['Dauer', dauer(min)] : null, g != null ? ['Gewicht', gramm(g)] : null, ...(w ? [['Schicht', komma(w.lage, 2) + ' mm'], ['Füllung', w.fuellung + ' %'], ['Wände', String(w.waende)], ['Stützen', { aus: 'keine', baum: 'Baum', gitter: 'Gitter' }[w.stuetzen] || w.stuetzen], w.duese && w.duese !== .4 ? ['Düse', komma(w.duese, 1) + ' mm'] : null] : [])].filter(Boolean);
    if (l.length) { const q = W().el('div', 'wk-werte'); l.forEach(([n, x]) => { const p = W().el('span'); p.append(W().el('small', '', n), W().el('b', '', x)); q.append(p); }); teile.push(q); }
    const r = W().el('div', 'wk-reihe'), datei = W().el('a', 'wk-gross leise'); datei.append(W().bild('download'), W().el('span', '', 'Datei')); if (dl) datei.href = weg('datei', d.id, dl.n); datei.download = '';
    if (d.form) r.append(W().taste('wk-gross leise', 'layers', 'In den Slicer', () => { basis = '/werkstatt/archiv/' + d.id + '/'; if (window.VibeSlicer) window.VibeSlicer.auf(); else W().toast('Der Slicer ist nicht geladen'); })); if (dl) r.append(datei); if (window.VibeBlatt && (d.bild || d.foto)) r.append(window.VibeBlatt.knopf({ art: 'druck', id: d.id }, d.name)); if (r.firstChild) teile.push(r);
    if (!dl) teile.push(W().el('p', 'wk-hin', 'Zu diesem Druck gibt es keine Datei.'));
    if (d.laeufe.length) teile.push(W().karte('', W().kopf('history', d.n > 1 ? d.n + '× gedruckt' : 'Gedruckt'), reihen(d.laeufe.slice(0, 30).map(q => {
      const [ic, c, wort] = ZU[q.z] || ['circle', '', ''], kl = [q.min ? wort + (q.z === 'abbruch' ? ' nach ' : ' · ') + dauer(q.min) : wort, q.g != null && q.g !== d.g && q.z !== 'abbruch' ? gramm(q.g) : '', ...q.spulen.map(x => 'von ' + x.name + (q.z === 'abbruch' || q.spulen.length > 1 ? ', ' + gramm(x.g) : ''))].filter(Boolean).join(' · '); let f = null;
      if (q.film) f = W().taste('wk-klein', 'video', '', () => { [...wahl.children].forEach(b => b.classList.toggle('an', b.dataset.k === 'film')); spiel(q); s.scrollTo({ top: 0, behavior: 'smooth' }); }, 'Film ansehen');
      return W().zeile(W().bild(ic, 'wk-jz ' + c), tag(q.t) + ', ' + uhr(q.t), [kl, q.holt || ''].filter(Boolean).join(' · '), f);
    }))));
    const mw = !d.form || d.form === 'bahnen' ? d.makerworld : ''; if (mw) { const a = W().el('a', 'fj-link va-mw'); a.href = mw; a.target = '_blank'; a.rel = 'noopener'; a.append(W().bild('search'), W().el('span', '', 'Bei MakerWorld suchen')); teile.push(a); }
    const fuss = [d.von ? 'von ' + d.von : '', w && w.drucker && w.drucker !== VIBE.drucker ? 'für den ' + w.drucker + ' geslict' : '', d.roh !== d.name ? d.roh : ''].filter(Boolean); if (fuss.length) teile.push(W().el('p', 'va-roh', fuss.join(' · '))); s.replaceChildren(...teile);
  }

  // ---------------- the page
  function auf(id) {
    if (E) { if (id) zeige(id); return; } const l = W().el('section', 'wk-rahmen mu va'), k = W().el('header', 'wk-kopf'), name = W().el('b', '', 'Druckarchiv'), suche = W().el('div', 'mu-suche'), feld = W().el('input'), liste = W().el('div', 'mu-leib va-liste'), ende = W().el('div', 'va-ende'), oben = W().el('span', 'va-oben'), waehl = W().taste('va-waehl', '', 'Auswählen', () => waehlen(!E.wahl)), arten = W().el('div', 'wk-stufen va-arten'), fuss = W().el('div', 'va-fuss'); let warte = 0; arten.hidden = fuss.hidden = true; if (!id) { if (window.VibeHistorie) oben.append(W().taste('wk-zu', 'history', '', () => window.VibeHistorie.auf(W()), 'Frühere Drucke holen')); oben.append(waehl); }
    const zu = W().schicht(() => { const e = E; E = null; clearTimeout(e.uhr); clearTimeout(warte); e.sicht.disconnect(); l.remove(); W().lade(); }); k.append(W().taste('wk-zu', 'chevron-left', '', () => (E && E.tiefer ? E.tiefer() : zu()), 'Zurück'), name, oben);
    feld.type = 'search'; feld.placeholder = 'Name, Farbe, Monat'; feld.setAttribute('aria-label', 'Im Druckarchiv suchen'); feld.autocomplete = 'off'; feld.enterKeyHint = 'search'; feld.oninput = () => { clearTimeout(warte); warte = setTimeout(() => mehr(true), 300); }; feld.onkeydown = e => { if (e.key === 'Enter') feld.blur(); }; suche.append(W().bild('search'), feld); ende.append(W().bild('loader-circle', 'vi-dreht'));
    l.append(k, suche, arten, liste, fuss); document.body.append(l); E = { l, name, oben, waehl, arten, fuss, art: '', wahl: null, neben: {}, suche, feld, liste, ende, zu, nur: !!id, da: 0, gesamt: 1, monat: '', sicht: new IntersectionObserver(x => { if (x.some(q => q.isIntersecting)) mehr(false); }, { root: liste, rootMargin: '900px' }) };
    if (id) { zeige(id); return; } liste.append(W().leer('loader-circle', '')); liste.firstChild.firstChild.classList.add('vi-dreht'); mehr(true);
  }

  // ---------------- for the stock: which spool was it?
  let alleFragen = false;
  function stueck(v, nach) {
    if (!v) return []; const out = [], schick = async (k, daten) => { k.classList.add('wartet'); const d = await W().tu('verbrauch', 'womit', daten); k.classList.remove('wartet'); if (d) nach(d); return d; };
    if (v.offen.length) {
      const b = W().el('div', 'va-fragen'), VIELE = 2; b.append(W().el('h3', 'vb-zw', 'Womit gedruckt?'));
      const karte = o => {
        const k = W().el('div', 'va-frage'), z = W().el('button', 'va-fz'), t = W().el('span', 'wk-zt'), c = W().el('div', 'va-chips'), l = W().el('div', 'va-chips leise'), leise = (t, spule) => W().taste('', '', t, () => schick(k, { ids: o.ids, spule })); z.type = 'button'; z.onclick = () => auf(o.eintrag); z.setAttribute('aria-label', o.name + ' ansehen');
        t.append(W().el('b', '', o.name), W().el('small', '', [(o.geschaetzt ? 'etwa ' : '') + gramm(o.g) + (o.stoff ? ' ' + o.stoff : '') + (o.farbname ? ' ' + o.farbname : ''), o.n > 1 ? o.n + '×' : '', tag(o.t)].filter(Boolean).join(' · '))); z.append(foto({ id: o.eintrag, bild: o.bild, fil: [1] }, 'k', 'klein'), t);
        o.wahl.forEach(r => { const q = W().taste('va-chip', '', r.name, () => schick(k, { ids: o.ids, spule: r.id }).then(d => { if (d) W().toast(gramm(o.g) + ' von ' + r.name + ' abgezogen', 3500); })); q.prepend(punkt(r.farbe)); q.title = [r.fach, gramm(r.rest) + ' übrig'].filter(Boolean).join(' · '); c.append(q); });
        l.append(leise('Keine davon', 'keine'), leise('Schon abgezogen', 'schon')); k.append(z, c, l); return k;
      };
      b.append(...(alleFragen ? v.offen : v.offen.slice(0, VIELE)).map(karte));
      if (v.offen.length > VIELE) { const r = W().el('div', 'wk-reihe'); if (!alleFragen) r.append(W().taste('wk-gross leise', '', 'Noch ' + (v.offen.length - VIELE), () => { alleFragen = true; b.append(...v.offen.slice(VIELE).map(karte), r); r.firstChild.remove(); })); r.append(W().taste('wk-gross leise', '', 'Alle überspringen', async () => { if (await W().frage(v.offen.length + ' Drucke nicht abziehen?', [['ja', 'Überspringen']])) schick(b, { ids: v.offen.flatMap(o => o.ids), spule: 'keine' }); })); b.append(r); }
      out.push(b);
    }
    if (v.zuletzt.length) { const b = W().el('div', 'va-zuletzt'); b.append(W().el('h3', 'vb-zw', 'Zuletzt gedruckt')); v.zuletzt.forEach(z => { const q = W().el('button', 'va-letzt'); q.type = 'button'; q.append(punkt(z.farbe), W().el('span', '', z.name), W().el('small', '', [z.n > 1 ? z.n + '×' : '', gramm(z.g), tag(z.t)].filter(Boolean).join(' · '))); q.title = z.rollenname; q.onclick = () => auf(z.eintrag); b.append(q); }); out.push(b); }
    if (out.length) out.push(W().el('h3', 'vb-zw', 'Rollen')); return out;
  }

  // ---------------- a spool's sheet: how much is on it, the scale, and what took from it
  function rolle(x, nach) {
    const box = W().el('div', 'va-rolle'), oben = W().el('div', 'va-stand'), zahl = W().el('span', 'wk-zt'), klein = W().el('small', '', 'von ' + gramm(x.voll_g || 1000)); zahl.append(W().el('b', '', gramm(Math.round(x.rest_g || 0))), klein); oben.append(zahl); box.append(oben);
    W().hol('rolle', '&id=' + x.id).then(d => {
      const r = d.rolle; if (!r) return; klein.textContent = ['von ' + gramm(r.voll), r.chip ? 'misst der Drucker' : r.gewogen ? 'gewogen ' + tag(r.gewogen) : ''].filter(Boolean).join(' · '); if (!r.chip) oben.append(W().taste('wk-gross leise', 'weight', 'Wiegen', () => wiege(x, r, nach)));
      if (r.zahl) box.append(W().falt('rolle-' + x.id, 'Gedruckt damit', r.zahl + (r.zahl === 1 ? ' Druck · ' : ' Drucke · ') + gramm(r.summe), () => {
        const l = W().el('div', 'wk-liste'); r.drucke.forEach(q => { const z = W().el('div', 'va-dz'), n = W().zeile([], q.name, [tag(q.t), q.z === 'abbruch' ? 'abgebrochen' : '', q.geschaetzt ? 'geschätzt' : '', !r.chip && !q.ab ? 'nicht abgezogen' : ''].filter(Boolean).join(' · '), W().el('span', 'va-g', gramm(q.g)), () => auf(q.eintrag)); z.append(n, W().taste('wk-klein', 'undo-2', '', async () => { if (await W().frage('War das eine andere Rolle?', [['ja', 'Andere Rolle wählen']])) { const a = await W().tu('verbrauch', 'zurueck', { id: q.id }); if (a) { nach(a); W().toast('Die Frage steht jetzt beim Filament', 4000); } } }, 'Andere Rolle')); l.append(z); }); return l;
      }));
    }); return box;
  }
  function wiege(x, r, nach) {
    // (kept when the sheet closes, like every sheet with fields: what stands under the two is what counts)
    let gut = false; const b = W().blatt(x.name + ' wiegen', async () => { if (!gut) return; const alt = x.rest_g, d = await W().tu('verbrauch', 'wiegen', { id: x.id, waage: zahl(g), leer: zahl(le) }); if (!d) return; W().rueckgaengig('Gewogen: ' + erg.textContent, async () => { const q = await W().tu('bestand', 'speichern', { id: x.id, werte: { rest_g: alt == null ? '' : alt }, bilder: [] }); if (q) W().lade(); }); setTimeout(() => nach(d), 80); }), f = W().el('form', 'va-waage'), g = W().el('input'), le = W().el('input'), erg = W().el('b', 'va-erg'), feld = (i, t, c) => { const z = W().el('label', 'va-wz ' + (c || '')), h = W().el('span', 'vb-einh'); i.type = 'text'; i.inputMode = 'decimal'; i.autocomplete = 'off'; h.append(i, W().el('em', '', 'g')); z.append(W().el('span', '', t), h); return z; };
    const zahl = i => { const q = parseFloat(i.value.replace(',', '.')); return isFinite(q) && q > 0 ? q : null; }, rechne = () => { const a = zahl(g), l = zahl(le), n = a != null && l != null ? a - l : null; erg.textContent = n == null ? '' : n < 0 ? 'Weniger als die leere Spule' : gramm(Math.round(n)) + ' Filament'; gut = n != null && n >= 0; };
    le.value = r.leer == null ? '' : komma(r.leer); g.oninput = le.oninput = rechne; f.append(feld(g, 'Waage zeigt'), feld(le, 'Leere Spule', r.leer == null ? '' : 'leise'), erg); rechne();
    f.onsubmit = e => { e.preventDefault(); b.zu(); };
    b.inn.append(f); setTimeout(() => g.focus(), 60);
  }
  // ---------------- the slicer's page (vibe-slicer.js) with a print of the archive on its bed: the same calls as in a project, under the print's own address
  let basis = '';
  const SYM = { zurueck: 'chevron-left', zu: 'x' }, sym = k => { const s = window.VibeIcons.bild(SYM[k] || k); s.classList.add('vs-sym'); return s; }, el = (...a) => W().el(...a);
  const schale = {
    archiv: true, pid: '', el, sym, basis: () => basis, schicht: zu => W().schicht(zu), blatt: t => { const b = W().blatt(t); return { zu: b.zu, leib: b.inn, box: b.box }; },
    knopf(c, icon, text, fn, tip) { const b = el('button', c); b.type = 'button'; if (icon) b.append(sym(icon)); if (text) b.append(el('span', '', text)); b.setAttribute('aria-label', tip || text || ''); if (tip) b.title = tip; b.onclick = fn; return b; },
    tools: { toast: (t, ms) => W().toast(t, ms), async call(was, daten) {
      const r = await fetch(basis + was, daten === undefined ? { cache: 'no-store' } : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': document.body.dataset.token }, body: JSON.stringify(daten) }), d = await VibeJson(r); if (!r.ok) throw Error(d.error || 'Das ging nicht.'); return d;
    } }
  };

  window.VibeArchiv = { auf, stueck, rolle, schale };
})();

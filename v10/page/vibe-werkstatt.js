// vibe-werkstatt.js — the workshop: Dashboard · Fräse · Drucker · Bestand · Rechnen (werkstatt_page.py reads and orders).
// What only shows or switches is drawn here. What moves the mill opens vibemill's own screen in a frame over the page, at the right place.
// A part of the page is only rebuilt when its data changed (teil), so nothing jumps under the finger while it refreshes.
(() => {
  'use strict';
  const B = document.body, mill = B.dataset.mill, leib = document.getElementById('wk-leib'), nav = document.querySelector('.wk-tabs');
  try { if (localStorage.getItem('folding-board-theme') === 'dark') document.documentElement.dataset.theme = 'dark'; } catch { /* light */ }
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; };
  const bild = (n, c) => { const s = window.VibeIcons.bild(n); if (c && c.trim()) s.classList.add(...c.trim().split(/\s+/)); return s; };
  const taste = (c, icon, text, fn, name) => {
    const b = el('button', c); b.type = 'button'; if (icon) b.append(bild(icon)); if (text) b.append(el('span', '', text));
    if (name) { b.title = name; b.setAttribute('aria-label', name); } b.onclick = fn; return b;
  };
  const toast = (t, ms) => window.VibeToast(t, ms || 5000);
  const dauer = m => { m = Math.round(m); return m >= 60 ? Math.floor(m / 60) + ' h' + (m % 60 ? ' ' + m % 60 + ' min' : '') : m + ' min'; }, sek = s => (s < 90 ? Math.round(s) + ' s' : dauer(s / 60));
  const vor = (t, j) => { const s = j - t; return s < 90 ? 'gerade eben' : s < 3600 ? 'vor ' + Math.round(s / 60) + ' min' : s < 86400 ? 'vor ' + Math.round(s / 3600) + ' h' : s < 172800 ? 'gestern' : 'vor ' + Math.floor(s / 86400) + ' Tagen'; };
  const zahl = x => String(x).replace('.', ',');
  const dose = d => { const p = window.VibeFraeser.punkt({ dose: d }); p.classList.add('wk-dose'); return p; };          // (only the colour of a box, for a list that names the bit itself: vibe-bausteine.js)

  // (the page is as high as what the owner really sees, never more: --vvh, vibe-tastatur.js)

  // ---------------- fetching and ordering
  async function hol(was, mehr) {
    try { const r = await fetch('/werkstatt/stand?was=' + was + (mehr || '') + (!document.hidden && (was === 'filme' || was === 'blatt') ? '&da=1' : ''), { cache: 'no-store', signal: AbortSignal.timeout(40000) }), d = await r.json(); if (!r.ok) throw Error(d.error || 'Nicht erreichbar'); return d; }
    catch (e) { return { fehler: e instanceof TypeError ? 'Keine Verbindung' : e.name === 'TimeoutError' ? 'Der Server ist gerade sehr beschäftigt' : e.message }; }          // (nothing turns for ever: after 40 s the page says so and offers to try again)
  }
  async function tu(bereich, was, mehr) {          // -> the new state, or null after a said mistake
    try {
      const r = await fetch('/werkstatt/tat', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': B.dataset.token }, body: JSON.stringify(Object.assign({ bereich, was }, mehr)) }), d = await VibeJson(r);
      if (!r.ok) throw Error(d.error || 'Das ging nicht.');
      return d;
    } catch (e) { toast((e instanceof TypeError ? 'Keine Verbindung' : e.message), 7000); return null; }
  }

  // ---------------- layers: back on the phone closes what lies on top
  const STAPEL = []; let selbst = 0;
  function schicht(zu) { const s = { zu }; STAPEL.push(s); history.pushState({ wk: STAPEL.length }, ''); return () => { const i = STAPEL.indexOf(s); if (i < 0) return; STAPEL.splice(i, 1); selbst++; history.back(); zu(); }; }
  addEventListener('popstate', () => { if (selbst) { selbst--; return; } if (document.querySelector('.vt-schau')) return; const s = STAPEL.pop(); if (s) s.zu(); });
  function blatt(titel, weg) {
    const back = el('div', 'vs-back'), box = el('div', 'vs-blatt'), kopf = el('div', 'vs-bkopf'), inn = el('div', 'vs-bleib');
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true'); box.setAttribute('aria-label', titel);
    const esc = e => { if (e.key === 'Escape') zu(); };
    const zu = schicht(() => { back.remove(); removeEventListener('keydown', esc); if (weg) weg(); });
    addEventListener('keydown', esc); back.onclick = e => { if (e.target === back) zu(); };
    kopf.append(el('b', '', titel), taste('vs-zu', 'x', '', zu, 'Schließen')); box.append(kopf, inn); back.append(box); B.append(back); return { zu, inn, box };
  }
  // a sheet with fields has no "Speichern": what is typed is kept a moment later, and at the latest when the sheet closes, however it closes (otherwise everything was lost when the user tapped beside
  // it). Once closed, a small note takes all of it back with one tap.
  //   sofort(sende, vorher)     sende({field: value}) -> true when it is kept; vorher(field) -> what stood there before; -> { setz(field, value), jetzt(), zu(): for the sheet's closing }
  function sofort(sende, vorher) {
    const neu = {}, alt = {}, war = {}; let uhr = 0, reihe = Promise.resolve(true);
    const jetzt = () => { clearTimeout(uhr); const w = { ...neu }, k = Object.keys(w); k.forEach(q => delete neu[q]); if (k.length) reihe = reihe.then(() => sende(w)).then(ok => { if (ok) Object.assign(war, w); return ok; }); return reihe; };
    return { setz(k, v, ms = 700) { if (!(k in alt)) alt[k] = vorher(k); neu[k] = v; clearTimeout(uhr); uhr = setTimeout(jetzt, ms); }, jetzt, zu() { jetzt().then(() => { const w = Object.fromEntries(Object.keys(war).filter(k => String(war[k] == null ? '' : war[k]) !== String(alt[k] == null ? '' : alt[k])).map(k => [k, alt[k]])); if (Object.keys(w).length) rueckgaengig('Geändert', () => sende(w)); }); } };
  }
  function rueckgaengig(text, fn) { const t = toast(text, 6000), u = taste('wk-undo', '', 'Rückgängig', async () => { t.remove(); await fn(); }); t.append(u); return t; }
  const frage = (text, knoepfe, nein) => new Promise(ok => {          // one question, big buttons: [[value, label, class]] -> value or null
    let aus = null; const b = blatt(text, () => ok(aus)), r = el('div', 'wk-wahl'); b.box.classList.add('wk-frage');
    knoepfe.forEach(([w, t, c]) => r.append(taste('wk-gross ' + (c || ''), '', t, () => { aus = w; b.zu(); }))); r.append(taste('wk-gross leise', '', nein || 'Abbrechen', () => b.zu())); b.inn.append(r);
  });

  // ---------------- vibemill's own screens
  let rahmen = null;
  function oeffne(hash) {
    if (!mill) { toast('Die Fräse ist hier nicht eingerichtet'); return; }
    if (!rahmen) {
      const l = el('section', 'wk-rahmen'), k = el('header', 'wk-kopf'), f = el('iframe'), a = el('a', 'wk-zu'); f.title = 'Fräsdienst'; f.allow = 'camera; microphone; fullscreen; autoplay';
      a.target = '_blank'; a.rel = 'noopener'; a.title = 'Allein öffnen'; a.setAttribute('aria-label', 'Allein öffnen'); a.append(bild('arrow-up-right'));
      k.append(taste('wk-zu', 'chevron-left', '', () => rahmen.zu(), 'Zurück zur Werkstatt'), el('b', '', 'Fräsdienst'), a); l.append(k, f); l.hidden = true; B.append(l); rahmen = { l, f, a };
    }
    rahmen.a.href = mill + '/' + hash; rahmen.f.src = mill + '/' + hash; rahmen.l.hidden = false;
    rahmen.zu = schicht(() => { rahmen.l.hidden = true; lade(); });
  }

  // ---------------- the parts of a page
  const ALT = new Map(), offen = new Set(), seite = el('section', 'wk-seite'); leib.append(window.VibeSpalten(seite));
  function teil(key, daten, bau) { const j = JSON.stringify(daten === undefined ? null : daten), a = ALT.get(key); if (a && a[0] === j) return a[1]; const n = bau(daten); ALT.set(key, [j, n]); return n; }
  function zeig(...liste) { const l = liste.flat().filter(Boolean), d = seite.children; if (l.length === d.length && l.every((n, i) => n === d[i])) return; const y = leib.scrollTop; seite.replaceChildren(...l); leib.scrollTop = y; }
  const karte = (c, ...t) => { const k = el('section', 'wk-karte ' + (c || '')); k.append(...t.filter(Boolean)); return k; };
  const kopf = (icon, text, rechts) => { const h = el('div', 'wk-titel'); h.append(bild(icon), el('h2', '', text)); if (rechts) h.append(rechts); return h; };
  function falt(key, titel, klein, bau) {          // a list that opens on a tap and stays open
    const d = el('details', 'wk-falt'), s = el('summary'), t = el('span'); t.append(el('b', '', titel)); if (klein) t.append(el('small', '', klein)); s.append(t, bild('chevron-down')); d.append(s); let da = false;
    const auf = () => { if (!da) { da = true; d.append(...[bau()].flat()); } }; d.open = offen.has(key); if (d.open) auf(); d.ontoggle = () => { if (d.open) { offen.add(key); auf(); } else offen.delete(key); }; return d;
  }
  const zeile = (links, name, klein, rechts, fn) => { const z = el(fn ? 'button' : 'div', 'wk-z'), m = el('span', 'wk-zt'); if (fn) { z.type = 'button'; z.onclick = fn; } m.append(el('b', '', name)); if (klein) { const k = el('small'); if (typeof klein === 'string') k.textContent = klein; else k.append(...[klein].flat()); m.append(k); } z.append(...[links].flat().filter(Boolean), m, ...[rechts].flat().filter(Boolean)); return z; };
  const leer = (icon, t, klein, knopf) => { const b = el('div', 'wk-leer'); b.append(bild(icon), el('b', '', t)); if (klein) b.append(el('small', '', klein)); if (knopf) b.append(knopf); return b; };
  const balken = p => { const b = el('div', 'wk-balken'), i = el('i'); i.style.width = Math.max(0, Math.min(100, p || 0)) + '%'; b.append(i); return b; };

  // ---------------- a camera: the next picture replaces the last one when it is there. It always says which camera it is, and when its picture stands still, since when: here and nowhere else, so no page shows one without its name
  const KAMNAME = { fraese: 'Carvera Cam', zweite: 'iPad', drucker: VIBE.drucker };
  function kamera(was) {
    const name = KAMNAME[was], k = el('button', 'wk-kam'), i = el('img'), t = el('span', 'wk-kamt', 'Bild kommt …'); k.type = 'button'; k.setAttribute('aria-label', name + ' groß'); i.alt = name; i.hidden = true; k.append(i, t); k.dataset.t = name;
    let url = '', gross = false, zu = null, uhr = 0, da = true, neues = 0, laenge = 0;
    const schild = () => { const s = neues ? (Date.now() - neues) / 1000 : 0; k.dataset.t = name + (s < (was === 'zweite' ? 16 : 10) ? '' : ' · seit ' + (s < 60 ? Math.floor(s / 10) * 10 + ' s' : s < 3600 ? Math.floor(s / 60) + ' min' : Math.floor(s / 3600) + ' h')); };
    k.alt = s => { const w = Date.now() - 1000 * s; if (!neues || Math.abs(w - neues) > 4000) neues = w; schild(); };          // (the server knows how old the iPad's last picture is)
    async function neu() {
      clearTimeout(uhr); if (!da) return;
      if (!document.hidden && k.isConnected && k.offsetParent) {
        try { const r = await fetch('/werkstatt/bild?was=' + was + (k.zusatz || '') + (gross ? '&gross=1' : ''), { cache: 'no-store' }); if (!r.ok) throw Error(); const x = await r.blob(), u = URL.createObjectURL(x); if (was !== 'zweite' && x.size !== laenge) { laenge = x.size; neues = Date.now(); } i.onload = () => { if (url) URL.revokeObjectURL(url); url = u; const v = i.naturalWidth / (i.naturalHeight || 1); k.style.aspectRatio = v < 1.2 ? String(Math.max(.8, v)) : ''; }; i.src = u; i.hidden = false; t.hidden = true; }
        catch { if (!url) { t.hidden = false; t.textContent = 'Gerade kein Bild'; } }
      }
      schild();
      uhr = setTimeout(neu, was === 'zweite' ? 5000 : gross ? 900 : 3000);          // (the iPad sends one every five seconds)
    }
    k.onclick = () => { if (gross) { zu(); return; } gross = true; k.classList.add('gross'); neu(); zu = schicht(() => { gross = false; k.classList.remove('gross'); }); };
    setTimeout(neu, 0); k.aus = () => { da = false; clearTimeout(uhr); }; return k;
  }
  const KAM = {}; const kam = (was, zusatz, alt) => { const k = KAM[was] || (KAM[was] = kamera(was)); k.zusatz = zusatz || ''; if (alt != null) k.alt(alt); return k; };
  const kameras = l => { const g = teil('kameras-' + l.length, null, () => el('div', 'wk-kameras')); if (l.length !== g.children.length || l.some((n, i) => n !== g.children[i])) g.replaceChildren(...l); return l.length ? g : null; };

  // ================================================================ Geräte
  async function schalte(g, was, mehr, knoten) {
    if (was === 'aus' && g.art === 'strom' && !await frage(g.frage, [['ja', 'Ausschalten', g.arbeitet ? 'gefahr' : '']])) return;
    knoten.classList.add('wartet'); if (was === 'an' || was === 'aus') knoten.classList.toggle('an', was === 'an');
    const d = await tu('geraete', was, Object.assign({ id: g.id, ja: true }, mehr)); knoten.classList.remove('wartet');
    ALT.delete('g-' + g.id); if (d) geraete(d); else lade();
  }
  function geraet(g) {
    const breit = !!(g.stufen || (g.neben || []).length || g.art === 'musik' || g.art === 'regler'), k = el('section', 'wk-geraet' + (g.an ? ' an' : '') + (breit ? ' breit' : '') + (g.weg ? ' fort' : ''));
    const mu = g.art === 'musik', t = taste('wk-gk', '', '', () => (mu ? window.VibeMusik.auf() : schalte(g, g.an ? 'aus' : 'an', null, k)), g.name + (mu ? '' : g.an ? ' ausschalten' : ' einschalten')), kreis = el('i', 'wk-kreis'), m = el('span', 'wk-zt');
    if (mu && g.bild) { const i = el('img'); i.alt = ''; i.src = '/werkstatt/bild?was=musik&id=' + g.bild; i.onerror = () => { i.remove(); kreis.append(bild(g.symbol)); }; kreis.classList.add('cover'); kreis.append(i); } else kreis.append(bild(g.symbol)); m.append(el('b', '', g.name), el('small', '', [g.titel || g.text, ...(g.werte || [])].filter(Boolean).join(' · '))); if (g.klein) m.append(el('small', 'leise', g.klein)); if (g.warnung) m.append(el('small', 'warn', g.warnung));
    if (!mu) t.setAttribute('aria-pressed', String(g.an)); t.disabled = g.weg; t.append(kreis, m); if (mu) t.append(bild('chevron-right', 'wk-mehrp')); k.append(t);
    if (g.stufen) { const s = el('div', 'wk-stufen'); g.stufen.forEach(x => { const b = taste(x.an ? 'an' : '', '', x.name, () => schalte(g, 'stufe', { wert: x.id }, k)); b.setAttribute('aria-pressed', String(x.an)); s.append(b); }); k.append(s); }
    if (g.art === 'regler') { const r = el('div', 'wk-musik'), l = el('input'), w = el('b', 'wk-staerke', (g.staerke || 0) + ' %'); l.type = 'range'; l.min = 0; l.max = 100; l.step = 5; l.value = g.staerke || 0; l.setAttribute('aria-label', g.name + ' Stärke'); l.oninput = () => { w.textContent = l.value + ' %'; }; l.onchange = () => schalte(g, 'staerke', { wert: +l.value }, k); r.append(l, w); k.append(r); }
    (g.neben || []).forEach(n => { const b = taste('wk-schalter' + (n.an ? ' an' : ''), '', n.name, () => schalte(g, n.an ? 'neben_aus' : 'neben_an', { wert: n.id }, k)); b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(n.an)); b.append(el('i')); k.append(b); });
    if (g.art === 'musik') {
      const r = el('div', 'wk-musik'), l = el('input'), an = async (was, mehr) => { k.classList.add('wartet'); await tu('musik', was, mehr); k.classList.remove('wartet'); lade(); }; l.type = 'range'; l.min = 0; l.max = 100; l.value = Math.round((g.laut || 0) * 100); l.setAttribute('aria-label', 'Lautstärke'); l.onchange = () => an('laut', { wert: l.value / 100 });
      r.append(taste('', 'skip-back', '', () => an('zurueck'), 'Zurück'), taste('', g.an ? 'pause' : 'play', '', () => an('spiel'), g.an ? 'Pause' : 'Abspielen'), taste('', 'skip-forward', '', () => an('weiter'), 'Nächster Titel'), bild('volume-2'), l); k.append(r);
    }
    if (g.weg) k.querySelectorAll('button,input').forEach(x => { x.disabled = true; });          // (not there: the tile stays, greyed)
    return k;
  }
  function geraete(d) {
    const g = d.geraete || {}, liste = g.geraete || [], gruppen = [...new Set(liste.map(x => x.gruppe || ''))].map(k => {          // one block per machine: what belongs to the mill, to the printer, to the room
      const b = teil('gr-' + k, (g.gruppen || {})[k] || '', t => { const s = el('section', 'wk-gruppe'); if (t) s.append(el('h2', '', t)); s.append(el('div', 'wk-geraete'), el('div', 'wk-dkam')); return s; }), gitter = b.querySelector('.wk-geraete'), hier = liste.filter(x => (x.gruppe || '') === k), soll = hier.map(x => teil('g-' + x.id, x, geraet)), feeds = b.lastChild;
      // the pictures of this machine that there are right now, small; a tap makes one big
      const c = d.kameras || {}, sicht = [hier.some(x => x.id === 'fraese') ? [c.fraese ? kam('fraese') : null, c.zweite ? zweite(c.zweite, d.jetzt) : null] : [], hier.some(x => x.id === 'drucker') && c.drucker ? [live({ an: true }, { live: true }, true)] : []].flat().filter(Boolean);
      if (sicht.length !== feeds.children.length || sicht.some((n, i) => n !== feeds.children[i])) feeds.replaceChildren(...sicht); feeds.hidden = !sicht.length;
      if (soll.length !== gitter.children.length || soll.some((n, i) => n !== gitter.children[i])) gitter.replaceChildren(...soll); return b;
    });
    zeig(g.da ? null : teil('g-hin', g, x => (x.grund === 'einrichten' || x.grund === 'schluessel' && !(x.geraete || []).length ? leer('factory', 'Hier stehen Deine Geräte', 'Licht, Steckdosen und Lüfter aus Home Assistant', taste('wk-gross leise', 'settings', 'Einstellungen', () => geh('einstellungen'))) : karte('wk-hinweis', bild('key'), el('span', '', x.grund === 'schluessel' ? 'Home Assistant ist noch nicht verbunden.' : x.text || 'Home Assistant antwortet nicht.')))), gruppen, gruppen.length ? null : null);
  }

  // ================================================================ Fräse
  const jobhash = (m, d) => '#/job?mappe=' + encodeURIComponent(m) + (d ? '&datei=' + encodeURIComponent(d) : '');
  const grad = x => x.toLocaleString('de-DE', { minimumFractionDigits: 1, maximumFractionDigits: 1 }) + ' °C';
  function puls(k, { warm, watt }) {          // how warm its spindle is and the power it draws, live
    const da = [warm && warm.grad != null ? el('span', { warm: 'warn', heiss: 'heiss' }[warm.stufe] || '', 'Spindel ' + grad(warm.grad)) : null, watt != null ? el('span', '', Math.round(watt) + ' W') : null];
    k.querySelector('.wk-puls').replaceChildren(...da.filter(Boolean)); return k;
  }
  function schaubild(s) {          // what this job makes: the photo when it is made, else vibemill's own picture; a tap shows it big
    const b = taste('wk-schau', '', '', () => window.VibeSchau(s), 'Ergebnis dieses Jobs ansehen'), i = window.VibeKlein(s, { fort: () => b.remove() }); b.append(i); return b;
  }
  const JZ = { fertig: ['circle-check', 'gut'], laeuft: ['play', 'an'], offen: ['circle', ''], kommt: ['hourglass', ''], schlecht: ['circle-alert', 'warn'] };
  function stueckbild(s) { const b = el('span', 'wk-sb'), leer = () => b.replaceChildren(bild('box')), was = s.schau && s.schau.foto ? s.schau : s.bild ? { mappe: s.id, klein: s.bild, v: s.bv } : null; if (was) b.append(window.VibeKlein(was, { fort: leer })); else leer(); return b; }
  function stuecke(l) {
    const f = document.createDocumentFragment(), box = el('section', 'wk-stuecke'), da = l.filter(s => !s.alt), alt = l.filter(s => s.alt);
    const mach = s => { const k = el('button', 'wk-stueck'), m = el('span', 'wk-zt'), n = s.naechster; k.type = 'button'; k.onclick = () => window.VibeFraesjob.mappe(s.id); m.append(el('b', '', s.titel)); const kl = el('small'); if (s.frage) kl.append(bild('circle-help', 'warn'), el('span', '', 'Neues oder gleiches Brett?')); else if (n && s.rest) kl.append(n.wz ? window.VibeFraeser.punkt(n.wz) : '', el('span', '', n.voll)); else kl.append(bild('check', 'gut'), el('span', '', s.aus ? 'Fertig, ' + s.aus + ' ausgelassen' : 'Fertig')); const p = el('span', 'wk-sp'); p.append(balken(100 * s.fertig / (s.gesamt || 1)), el('small', '', s.fertig + '/' + s.gesamt)); m.append(kl, p); k.append(stueckbild(s), m); return k; };
    const g = el('div', 'wk-sgitter'), VIELE = 6, voll = offen.has('alle-stuecke'); g.append(...(voll ? da : da.slice(0, VIELE)).map(mach)); box.append(kopf('fraese', 'CNC-Aufträge'), g);
    if (da.length > VIELE && !voll) box.append(taste('wk-gross leise', '', 'Alle ' + da.length, e => { offen.add('alle-stuecke'); g.append(...da.slice(VIELE).map(mach)); e.currentTarget.remove(); }));
    if (alt.length) box.append(falt('alt-stuecke', 'Archiv', String(alt.length), () => { const h = el('div', 'wk-sgitter'); h.append(...alt.map(mach)); return h; })); f.append(box); return box;
  }
  const zweite = (z, jetzt) => kam('zweite', '&mappe=' + encodeURIComponent(z.mappe), jetzt - z.t);          // (the owner's iPad films along: its newest picture)
  let STUECKE = null, stuecke_t = 0, letzter = ''; const HIER = new Set(['wechsel', 'pause', 'stoerung', 'heim', 'start', 'brett', 'fertig', 'geschafft']);          // (what the page of the mill says itself, big and with its button: no notice over it says it again)
  function fraese(d) {
    const f = d.fraese; if (!f.da) { zeig(teil('f-leer', f, x => leer('fraese', x.grund === 'einrichten' ? 'Keine Fräse eingerichtet' : 'Der Fräsdienst antwortet nicht'))); return; }
    const sig = [f.jetzt.datei, f.jetzt.z].join('|'); if (!STUECKE || sig !== letzter || Date.now() - stuecke_t > 60000) { letzter = sig; stuecke_t = Date.now(); hol('stuecke').then(x => { if (x.stuecke) { STUECKE = x.stuecke; if (cur === 'fraese') fraese(d); } }); }
    const l = window.VibeFraesjob.hier(f.jetzt), an = f.jetzt.z === 'laeuft' || f.jetzt.z === 'pause'; if (l.fuss.parentNode !== B) nav.before(l.fuss);          // (what the mill does now is here, not on a page of its own)
    l.neues = (d.meldungen || []).filter(x => x.maschine === 'fraese' && HIER.has(x.art)).map(x => x.id); zeig(rufe(d, 'fraese', (d.meldungen || []).filter(x => !(x.maschine === 'fraese' && HIER.has(x.art)))), l.leib,
      STUECKE ? teil('f-stuecke', STUECKE, stuecke) : null,
      d.dateien ? teil('f-dateien', d.dateien, x => window.VibeDateien.karte(x, 'fraese')) : null,
      f.bett && window.VibeOpfer ? teil('f-bett', f.bett, u => window.VibeOpfer.bett(u)) : null,
      teil('f-mehr', an, () => { const g = el('div', 'vs-kacheln wk-vier'); [an ? null : ['move', 'Joggen', () => window.VibeFraesjob.fahren()], an ? null : ['flame', 'Laser', () => window.VibeHandlaser.auf()], ['video', 'Zeitraffer', () => window.VibeFilm.alle()], ['book-open', 'Regeln', () => window.VibeFraesjob.regeln()], an ? null : ['unplug', 'Makera-App', async () => { if (await frage('Fräse für die Makera-App freigeben?', [['ja', 'Freigeben', '']]) && await tu('fraesjob', 'freigeben')) { toast('Frei. Danach hier wieder verbinden.', 3500); lade(); } }]].filter(Boolean).forEach(([i, t, fn]) => { const b = taste('vs-kachel', i, t, fn); b.firstChild.classList.add('vs-sym'); g.append(b); }); return g; }));
  }

  // ================================================================ Drucker
  // the printer's camera as it is right now, and under it the lamp in its chamber. The picture only runs while it is being watched
  let LIVE = null;
  function live(p, netz, klein) {          // (klein: only the picture, for the dashboard. It is one and the same picture, taken along from page to page)
    if (!LIVE) {
      const b = el('section', 'wk-live'), k = el('button', 'wk-kam'), i = el('img'), t = el('span', 'wk-kamt'), z = el('div', 'wk-kamz'); let an = false, uhr = 0, zu = null, seit = 0; k.type = 'button'; k.dataset.t = KAMNAME.drucker; k.setAttribute('aria-label', VIBE.drucker + ' groß'); i.alt = VIBE.drucker; i.hidden = true; k.append(i, t); b.append(k, z);
      const aus = () => { an = false; i.src = ''; i.removeAttribute('src'); i.hidden = true; };
      const los = () => { an = true; seit = Date.now(); t.hidden = false; t.textContent = 'Bild kommt …'; i.src = '/werkstatt/live?t=' + Date.now(); };
      i.onerror = () => { if (!an) return; aus(); t.hidden = false; t.textContent = 'Gerade kein Bild'; seit = Date.now(); };
      const blick = () => { clearTimeout(uhr); uhr = setTimeout(blick, 1000); const soll = LIVE.geht && k.isConnected && !document.hidden && (k.offsetParent || k.classList.contains('gross')); if (soll && !an && Date.now() - seit > 4000) los(); else if (!soll && an) aus(); if (an && i.naturalWidth) { i.hidden = false; t.hidden = true; } };
      k.onclick = () => { if (LIVE.code) { window.VibeLaden.verbinden(lade); return; } if (zu) { zu(); return; } k.classList.add('gross'); zu = schicht(() => { zu = null; k.classList.remove('gross'); }); };
      LIVE = { b, k, t, z, geht: false, code: false, aus }; blick();
    }
    if (klein) { LIVE.geht = true; LIVE.code = false; return LIVE.k; } if (LIVE.k.parentNode !== LIVE.b) LIVE.b.prepend(LIVE.k);
    LIVE.geht = !!(netz.live && p.an); LIVE.code = !netz.live; if (LIVE.code) { LIVE.t.hidden = false; LIVE.t.textContent = 'Gib für das Bild einmal den Code vom Drucker ein'; }
    const l = p.licht; LIVE.z.replaceChildren(); if (l != null && p.licht_id) { const s = el('button', 'wk-licht'); s.type = 'button'; s.setAttribute('role', 'switch'); s.setAttribute('aria-checked', String(l)); s.append(bild('kastenlicht'), el('span', '', 'Licht'), el('i', 'wk-lsch')); s.onclick = async () => { s.setAttribute('aria-checked', String(!l)); await tu('geraete', l ? 'aus' : 'an', { id: p.licht_id }); setTimeout(lade, 700); }; LIVE.z.append(s); }
    return LIVE.b;
  }
  function duesen(l) {          // which nozzles are in, left and right as seen when standing in front of the printer
    const k = karte('', kopf('duese', 'Düsen')), z = el('div', 'wk-tr'); z.append(...l.map(q => { const s = el('span'); s.append(el('small', '', q.seite ? q.seite[0].toUpperCase() + q.seite.slice(1) : 'Düse'), el('b', '', String(q.mm).replace('.', ',') + ' mm')); if (q.art) s.append(el('small', '', q.art)); return s; })); k.append(z); return k;
  }
  // drying: what lies in the printer, how damp it is, and what this filament needs. It can only be started at the printer itself
  function trocknen(t) {
    const k = karte(''), a = t.ams, z = el('div', 'wk-tr'); k.append(kopf('droplets', 'Trocknen'));
    if (a && a.trocknet) { const h = el('div', 'wk-rest'); h.append(el('b', '', 'AMS trocknet'), el('span', '', a.rest_min ? 'noch ' + dauer(a.rest_min) : '')); k.append(h); }
    if (a) z.append(...[a.feuchte != null ? ['Feuchte', a.feuchte + ' %'] : null, a.grad != null ? ['Im AMS', a.grad + ' °C'] : null].filter(Boolean).map(([n, x]) => { const s = el('span'); s.append(el('small', '', n), el('b', '', x)); return s; })); if (z.firstChild) k.append(z);
    const r = el('div', 'wk-reihe'); r.append(taste('wk-gross leise', 'package', 'Im AMS', () => trockne(t, 'ams')), taste('wk-gross leise', '3d-druck', 'Im Drucker', () => trockne(t, 'bett'))); k.append(r); if (window.VibeHarz && VIBE.drucker === 'X2D') k.append(zeile(bild('flask-conical'), 'Harz aushärten', '', bild('chevron-right'), () => window.VibeHarz.auf(''))); return k;
  }
  function trockne(t, wo) {
    const b = blatt(wo === 'ams' ? 'Im AMS trocknen' : 'Im Drucker trocknen'), leib = b.leib || b.inn, w = el('div', 'vs-kacheln wk-trw'), was = el('div', 'wk-tran'), l = wo === 'ams' ? t.box : t.bett; let nun = (l.find(x => x.da) || l[0]).stoff;
    const mal = () => {
      [...w.children].forEach(q => q.setAttribute('aria-pressed', String(q.dataset.s === nun))); const x = l.find(q => q.stoff === nun); was.replaceChildren();
      if (x.geht === false) { was.append(karte('wk-hinweis stark', bild('triangle-alert'), el('span', '', x.warum))); return; }
      const e = el('div', 'wk-tr'); [['Temperatur', x.grad + ' °C'], ['Dauer', x.stunden + ' h']].forEach(([n, v]) => { const s = el('span'); s.append(el('small', '', n), el('b', '', v)); e.append(s); }); was.append(e);
      if (x.raus.length) was.append(karte('wk-hinweis stark', bild('triangle-alert'), el('span', '', 'Vorher raus, das wird weich: ' + x.raus.join(', '))));
      const sch = el('ol', 'wk-schr'); t.schritte[wo].forEach(s => sch.append(el('li', '', s.replace('{stoff}', x.stoff).replace('{grad}', x.grad).replace('{stunden}', x.stunden)))); was.append(sch);
    };
    l.forEach(x => { const q = el('button', 'wk-trs', x.stoff); q.type = 'button'; q.dataset.s = x.stoff; q.onclick = () => { nun = x.stoff; mal(); }; w.append(q); }); leib.append(w, was); mal();
  }
  // a print file as a person reads it: its parts, not its file name
  const dname = f => { const n = f.datei.replace('.gcode.3mf', ''); if (!(f.namen || []).length) return n.replace(/_/g, ' '); const z = new Map(); f.namen.forEach(x => { const k = x.replace(/\s*\(.*?\)\s*$/, ''); z.set(k, (z.get(k) || 0) + 1); }); const l = [...z].map(([k, m]) => (m > 1 ? m + '× ' : '') + k); return l.slice(0, 2).join(', ') + (l.length > 2 ? ' und ' + (l.length - 2) + ' weitere' : ''); };
  function drucker(p) {
    const k = karte('wk-jetzt z-' + (p.z === 'druckt' ? 'laeuft' : p.z === 'abbruch' ? 'stoerung' : p.z)), h = el('div', 'wk-lagez'); h.append(el('i', 'wk-punkt'), el('b', '', [p.geraet || 'Drucker', p.text].join(' · '))); if (p.strom && p.strom.an) h.append(el('small', '', p.strom.text)); k.append(h);
    if (p.name) { const w = el('div', 'wk-druckt'), t = el('span', 'wk-zt'); t.append(el('h2', '', p.sagt || p.name), ...(p.titel ? [el('small', '', p.titel)] : [])); w.append(...(p.schau && window.VibeSchau ? [schaubild(p.schau)] : []), t); k.append(w); } if (p.warnung) k.append(karte('wk-hinweis stark', bild('triangle-alert'), el('span', '', p.warnung)));
    if (p.prozent != null) { const r = el('div', 'wk-rest'); r.append(el('b', '', p.rest_min != null ? 'noch ' + dauer(p.rest_min) : p.prozent + ' %'), el('span', '', p.schicht && p.schicht[1] ? 'Schicht ' + p.schicht.join(' von ') : '')); k.append(balken(p.prozent), r); }
    if (p.holt) { const r = el('div', 'wk-holt'); r.append(bild('video'), el('span', '', p.holt)); k.append(r); }
    if (p.an && p.werte.length) { const w = el('div', 'wk-werte vier'); p.werte.forEach(([n, x]) => { const s = el('span'); s.append(el('small', '', n), el('b', '', x)); w.append(s); }); k.append(w); }
    if (p.strom && !p.strom.an && !p.strom.weg) { const r = el('div', 'wk-reihe'); r.append(taste('wk-gross', 'power', 'Einschalten', async e => { e.currentTarget.disabled = true; if (await tu('geraete', 'an', { id: p.strom.id })) toast('Drucker geht an'); setTimeout(lade, 1500); })); k.append(r); }
    return k;
  }
  const spule = f => { const i = el('i', 'wk-spule' + (f.leer || !f.farbe ? ' ohne' : '')); if (f.farbe && !f.leer) i.style.background = f.farbe; return i; };
  // a slot whose chip the printer cannot read, and the holders outside, which have no reader at all: the user says which spool is there. The others identify themselves; a tap on them opens the spool
  const wo = f => (f.ort ? 'Außen ' + f.ort.replace(/ außen$/, '') : 'Fach ' + f.nr);
  async function fach(f) {
    if (f.ding && !f.hand && !f.ort) { window.VibeBestand.oeffne(f.ding); return; }
    const x = await window.VibeSpule.wahl(window.VibeWerkstatt, { titel: wo(f), an: f.ding, stoff: f.art, nur: q => !/^x2d:/.test(q.id) && !(q.chip && q.fach && q.id !== f.ding), weg: f.hand ? (f.ort ? 'Hängt nicht dort' : 'Nicht im Fach') : '', neu: true }); if (x === undefined) return;
    if (await tu('bestand', 'fach', { id: x ? x.id : '', fach: f.fach || 'ams' + f.nr })) { toast(x ? wo(f) + ': ' + x.name : wo(f) + ' ist wieder offen', 2500); lade(); }
  }
  // which filament is this? Asked for a slot without a readable chip, while it prints and after. A tap chooses the spool, the x says: leave it, nothing is taken off
  function welches(l) {
    const k = el('div', 'wk-welches'); l.forEach(f => {
      const g = f.g ? (f.geschaetzt ? 'etwa ' : '') + zahl(f.g) + ' g' : '', wo_ = f.wo ? f.wo[0].toUpperCase() + f.wo.slice(1) : '', steht = [f.stoff, f.farbname].filter(Boolean).join(' ');
      const z = zeile(spule(f), 'Welches Filament?', f.jetzt ? [wo_, steht ? 'eingestellt ist ' + steht : ''].filter(Boolean).join(' · ') : [f.name, f.n > 1 ? f.n + '×' : '', g, wo_].filter(Boolean).join(' · '), bild('chevron-right'), async () => {
        const x = await window.VibeSpule.wahl(window.VibeWerkstatt, { titel: f.jetzt ? wo_ : f.name + (g ? ' · ' + g : ''), stoff: f.stoff, vorn: f.wahl.map(q => q.id), braucht: f.g || 0, nur: q => !/^x2d:/.test(q.id), neu: true }); if (!x) return;
        const d = await (f.jetzt ? tu('verbrauch', 'jetzt', { fach: f.fach, spule: x.id }) : tu('verbrauch', 'womit', { ids: f.ids, spule: x.id })); if (d) { toast(f.jetzt ? wo_ + ': ' + x.name : g + ' von ' + x.name + ' abgezogen', 3500); lade(); }
      }), weg = taste('wk-klein', 'x', '', async () => {
        const d = await (f.jetzt ? tu('verbrauch', 'jetzt', { fach: f.fach, spule: 'keine' }) : tu('verbrauch', 'womit', { ids: f.ids, spule: 'keine' })); if (!d) return; lade();
        rueckgaengig('Wird nicht abgezogen', async () => { if (f.jetzt) await tu('verbrauch', 'doch', { fach: f.fach }); else for (const id of f.ids) await tu('verbrauch', 'zurueck', { id }); lade(); });
      }, 'Nicht fragen, nichts abziehen'), r = el('div', 'wk-welch'); r.append(z, weg); k.append(r);
    }); return karte('', k);
  }
  const ams = (l, titel) => { const g = el('div', 'wk-ams'), sag = l.filter(f => f.sag); l.forEach(f => { if (f.ort) f = { ...f, nr: 0 }; const kann = (f.ort ? !!f.fach : !f.leer) && window.VibeSpule && window.VibeBestand, s = el(kann ? 'button' : 'span', f.aktiv ? 'an' : ''); if (kann) { s.type = 'button'; s.onclick = () => fach(f); } s.append(spule(f), el('b', '', f.leer ? 'Leer' : f.art || f.name), el('small', '', [!f.leer && f.rest != null ? f.rest + ' %' : f.ort ? '' : 'Fach ' + f.nr, f.ort ? f.ort.replace(/ außen$/, '') : ''].filter(Boolean).join(' · '))); s.title = f.name; g.append(s); }); return karte('', kopf('disc-3', typeof titel === 'string' ? titel : 'Filament'), g, ...sag.map(f => karte('wk-hinweis', bild('3d-druck'), el('span', '', 'Stell am Drucker ' + (f.ort ? f.ort : 'Fach ' + f.nr) + ' auf ' + f.sag + '.')))); };
  function platten(l) {
    const nach = new Map(), t = []; l.druck.forEach(f => { if (!nach.has(f.pid)) nach.set(f.pid, []); nach.get(f.pid).push(f); });
    nach.forEach((dl, pid) => {
      const h = el('a', 'wk-pro'); h.href = '/p/' + pid + '/#ws=design&vibe=fertigen'; h.append(el('span', '', dl[0].projekt), bild('chevron-right')); const k = karte('', h);
      dl.slice(0, 8).forEach(f => { const z = el('a', 'wk-z'), m = el('span', 'wk-zt'); z.href = '/p/' + pid + '/#ws=design&vibe=fertigen&platte=' + encodeURIComponent(f.datei) + (f.neuer ? '&neu=1' : ''); m.append(el('b', '', dname(f)), el('small', '', [f.minuten ? dauer(f.minuten) : '', f.gramm ? Math.round(f.gramm) + ' g' : '', String(f.filament || '').split('@')[0].trim(), vor(f.t, l.jetzt)].filter(Boolean).join(' · '))); z.append(bild('3d-druck'), m); if (f.neuer) z.append(el('em', '', 'Neu slicen')); k.append(z); });
      if (dl.length > 8) k.append(el('small', 'wk-mehr', '+ ' + (dl.length - 8) + ' ältere')); t.push(k);
    }); const b = el('section', 'wk-block'); b.append(kopf('layers', 'Druckdateien'), ...(t.length ? t : [leer('3d-druck', 'Noch nichts geslict')])); return b;
  }
  const rufe = (d, m, alle = d.meldungen || []) => { const l = alle.filter(x => x.maschine === m); return l.length && window.VibePush ? teil('ruf-' + m, { l, t: Math.floor(d.jetzt / 60) }, () => window.VibePush.block(alle, m, lade, d.meldungen)) : null; };          // (what this machine has to say, each with an x)
  function druck(d) { const p = d.drucker; zeig(rufe(d, 'drucker'), d.netz && window.VibeLaden ? teil('d-netz', [d.netz.fehlt, d.netz.falsch, d.netz.grund === 'fremd'], () => window.VibeLaden.karte(d.netz, lade)) : null, p ? teil('d-jetzt', (d.meldungen || []).some(m => m.maschine === 'drucker' && p.warnung && p.warnung.startsWith(m.titel)) ? { ...p, warnung: '' } : p, drucker) : null, (d.welches || []).length && window.VibeSpule ? teil('d-welches', d.welches, welches) : null, p && p.an ? live(p, d) : null, p && (p.alle || p.faecher).length ? teil('d-ams', p.alle || p.faecher, ams) : null, p && (p.duesen || []).length ? teil('d-duesen', p.duesen, duesen) : null, d.laden ? teil('d-laden', d.laden, x => window.VibeDateien.hoch(x, 'drucker')) : null, d.trocknen ? teil('d-tr', d.trocknen, trocknen) : null, d.dateien ? teil('d-dateien', d.dateien, x => window.VibeDateien.karte(x, 'drucker')) : null, teil('d-archiv', null, () => { const z = zeile(bild('archive'), 'Druckarchiv', 'Alles, was schon gedruckt wurde', bild('chevron-right'), () => window.VibeArchiv.auf()); z.classList.add('wk-karte'); return z; }), teil('d-platten', { druck: d.druck, jetzt: Math.floor(d.jetzt / 600) * 600 + 600 }, platten)); }

  // ================================================================ Bestand
  function bestand(d) { zeig(window.VibeBestand.male(d, window.VibeWerkstatt)); }          // (vibe-bestand.js)

  // ================================================================ Rechnen
  const last = k => {
    const c = karte('wk-jetzt z-' + (k.ok ? (k.laufen ? 'laeuft' : 'frei') : 'stoerung')), h = el('div', 'wk-lagez'); h.append(el('i', 'wk-punkt'), el('b', '', k.laufen ? 'Rechnet an ' + k.laufen + (k.laufen === 1 ? ' Aufgabe' : ' Aufgaben') : 'Frei')); if (k.warten) h.append(el('small', '', k.warten + (k.warten === 1 ? ' wartet' : ' warten'))); c.append(h);
    k.probleme.forEach(p => c.append(karte('wk-hinweis stark', bild('triangle-alert'), el('span', '', p))));
    k.last.forEach(l => { const z = el('div', 'wk-mess'), r = el('div', 'wk-rest'); r.append(el('span', '', l.name), el('b', '', l.einheit ? zahl(l.ist) + ' von ' + zahl(l.max) + ' ' + l.einheit : l.ist ? 'rechnet' : 'frei')); z.append(r, balken(100 * l.ist / (l.max || 1))); c.append(z); });
    if (k.pc != null) { const b = taste('wk-schalter' + (k.pc ? ' an' : ''), '', 'Windows-PC rechnet mit', async e => { e.currentTarget.classList.toggle('an'); const d = await tu('rechnen', 'pc', { an: !k.pc }); if (d) rechnen(d); else lade(); }); b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(k.pc)); b.append(el('i')); c.append(b); }
    return c;
  };
  // one card per computer: what it computes, on which chip, and how full it is
  const chip = g => { const c = el('span', 'wk-chip' + (g ? ' gpu' : '')); c.append(bild(g ? 'gpu' : 'cpu'), el('span', '', g ? 'Grafikkarte' : 'Prozessor')); return c; }, WO = { server: 'Server', pc: 'Laptop', mac: 'Mac', claude: 'Claude' };
  function rechner(x) {
    const an = x.r.jobs.length, k = karte('wk-rechner' + (x.r.da ? '' : ' fort')), h = kopf(x.r.id === 'pc' ? 'laptop' : x.r.id === 'mac' ? 'monitor' : x.r.id === 'claude' ? 'bot' : 'server', x.r.name), st = el('span', 'wk-rst z-' + (!x.r.da ? 'aus' : an ? 'laeuft' : 'frei')); st.append(el('i', 'wk-punkt'), el('span', '', !x.r.da ? 'nicht da' : an ? (an === 1 ? (x.r.id === 'claude' ? 'denkt nach' : 'rechnet') : an + ' Aufgaben') : x.r.bereit ? 'frei' : 'macht gerade anderes')); h.append(st); k.append(h);
    x.r.jobs.forEach(j => { const t = el('span'); t.append(el('span', '', [j.zweck, j.was, j.start ? sek(Math.max(1, x.jetzt - j.start)) : ''].filter(Boolean).join(' · '))); const z = zeile(bild('loader-circle', 'wk-jz an vi-dreht'), j.titel, t, [x.r.id === 'claude' ? null : chip(j.gpu), j.eigen ? taste('wk-klein', 'x', '', async () => { const d = await tu('rechnen', 'ab', { id: j.id }); if (d) rechnen(d); }, 'Abbrechen') : null].filter(Boolean)); k.append(z); });
    const mess = (n, t, p, grad) => { const z = el('div', 'wk-mess'), r = el('div', 'wk-rest'), s = el('span', '', n); if (grad != null) s.append(el('small', 'wk-grad', grad + ' °C')); r.append(s, el('b', '', t)); z.append(r, balken(p)); return z; };
    if (x.r.da && x.r.kerne) { const g = el('div', 'wk-rmess'); g.append(mess('Prozessor', zahl(x.r.kerne[0]) + ' von ' + x.r.kerne[1] + ' Kernen', 100 * x.r.kerne[0] / (x.r.kerne[1] || 1), (x.r.temp || {}).cpu), mess('Speicher', zahl(x.r.ram[0]) + ' von ' + x.r.ram[1] + ' GB', 100 * x.r.ram[0] / (x.r.ram[1] || 1))); if (x.r.karte) g.append(mess(x.r.karte.name, !x.r.karte.nutzbar ? 'nicht nutzbar' : x.r.karte.belegt ? 'rechnet' : 'frei', x.r.karte.belegt ? 100 : 0, (x.r.temp || {}).gpu)); k.append(g); }
    if (x.r.grund && !x.r.bereit && !an) k.append(el('small', 'wk-mehr', x.r.grund));
    const schalter = (wert, name, was) => { const b = taste('wk-schalter' + (wert ? ' an' : ''), '', name, async e => { e.currentTarget.classList.toggle('an'); const d = await tu('rechnen', was, { an: !wert, wer: x.r.id }); if (d) rechnen(d); else lade(); }); b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(wert)); b.append(el('i')); return b; };
    if (x.r.schalter != null) k.append(schalter(x.r.schalter, 'Darf mitrechnen', 'pc')); if (x.r.turbo != null && x.r.schalter !== false) k.append(schalter(x.r.turbo, 'Turbo', 'turbo'));          // (Turbo: the laptop is used for nothing else)
    return k;
  }
  const RZ = { fertig: ['circle-check', 'gut'], laeuft: ['loader-circle', 'vi-dreht an'], wartet: ['clock', ''], abgebrochen: ['circle-stop', ''] };
  // what did not work out: why, in a sentence, and a way to try once more (an info button and a restart button)
  async function wieder(j) { const d = await tu('rechnen', 'nochmal', { ids: j.ids }); if (d) { toast('Wird noch einmal gerechnet', 2500); rechnen(d); } }
  function kaputt(j, jetzt) {
    const z = zeile(bild('triangle-alert', 'wk-jz warn'), j.n > 1 ? j.zweck + ' · ' + j.n + '×' : j.titel, [j.n > 1 ? '' : j.zweck, j.n > 1 ? '' : j.was, j.grund, j.t ? vor(j.t, jetzt) : ''].filter(Boolean).join(' · '),
      [taste('wk-klein', 'info', '', () => ursache(j), 'Ursache'), j.wieder ? taste('wk-klein', 'rotate-cw', '', () => wieder(j), 'Noch einmal') : null].filter(Boolean)); z.classList.add('wk-kaputt'); return z;
  }
  async function ursache(j) {
    const b = blatt(j.zweck), d = j.ids[0] ? await hol('grund', '&id=' + encodeURIComponent(j.ids[0])).catch(() => null) : null, g = (d && d.grund) || { satz: j.grund };
    b.inn.append(karte('wk-hinweis stark', bild('triangle-alert'), el('span', '', g.satz || 'Nicht fertig geworden.'))); if (g.rat) b.inn.append(el('p', 'wk-leise', g.rat));
    j.liste.slice(0, 40).forEach(([t, w]) => b.inn.append(zeile([], t, w)));
    if (g.zeile) b.inn.append(falt('kaputt-' + j.ids[0], 'Meldung des Programms', '', () => [el('pre', 'wk-roh', g.zeile), taste('wk-gross leise', 'copy', 'Kopieren', async () => { try { await navigator.clipboard.writeText(j.zweck + ': ' + g.zeile); toast('Kopiert', 1500); } catch { toast('Kopieren geht hier nicht', 2500); } })]));
    if (j.wieder) b.inn.append(taste('wk-gross', 'rotate-cw', j.n > 1 ? 'Alle noch einmal' : 'Noch einmal', () => { b.zu(); wieder(j); }));
  }
  function jobs(d) {
    const k = karte('', kopf('list', 'Aufgaben')); if (d.bilder && d.bilder.offen) { const z = el('div', 'wk-mess'), r = el('div', 'wk-rest'); r.append(el('span', '', 'Blender-Bilder von allem'), el('b', '', d.bilder.da + ' von ' + (d.bilder.da + d.bilder.offen))); z.append(r, balken(100 * d.bilder.da / (d.bilder.da + d.bilder.offen))); k.append(z); } if (d.x2d && d.x2d.offen) { const z = el('div', 'wk-mess'), r = el('div', 'wk-rest'), g = d.x2d.da + d.x2d.nicht + d.x2d.offen; r.append(el('span', '', 'Alte Drucke für den ' + VIBE.drucker), el('b', '', (d.x2d.da + d.x2d.nicht) + ' von ' + g)); z.append(r, balken(100 * (d.x2d.da + d.x2d.nicht) / g)); if (d.x2d.nicht) z.append(el('small', 'wk-leise', d.x2d.nicht + ' gehen nicht, der Grund steht beim Druck')); k.append(z); } d.jobs.slice(0, offen.has('alle-jobs') ? 40 : 10).forEach(j => { const [i, c] = RZ[j.z] || ['triangle-alert', 'warn']; if (j.ids) { k.append(kaputt(j, d.jetzt)); return; } k.append(zeile(bild(i, 'wk-jz ' + c), j.titel, [j.zweck + (j.n > 1 ? ' ' + j.n + '×' : ''), j.was, j.wo ? (WO[j.wo] || j.wo) + (j.wo === 'claude' ? '' : j.gpu ? ', Grafikkarte' : ', Prozessor') : '', j.dauer ? sek(j.dauer) : '', j.t ? vor(j.t, d.jetzt) : ''].filter(Boolean).join(' · ') + (j.z !== 'fertig' && j.grund ? ' · ' + j.grund : ''), j.eigen && (j.z === 'laeuft' || j.z === 'wartet') ? taste('wk-klein', 'x', '', async () => { if (await frage('Diese Rechnung abbrechen?', [['ja', 'Abbrechen', 'gefahr']])) { const x = await tu('rechnen', 'ab', { id: j.id }); if (x) rechnen(x); } }, 'Abbrechen') : null)); });
    if (d.jobs.length > 10 && !offen.has('alle-jobs')) k.append(taste('wk-gross leise', '', 'Mehr', () => { offen.add('alle-jobs'); ALT.delete('r-jobs'); lade(); })); return k;
  }
  // what comes next, in its order; a line with several jobs opens to all of them
  function schlange(d) {
    const k = karte('', kopf('list-ordered', 'Warteschlange', el('span', 'wk-rst', d.n + (d.min ? ' · noch etwa ' + dauer(d.min) : '')))), alle = offen.has('alle-warten');
    d.gruppen.slice(0, alle ? 80 : 8).forEach((g, i) => { const wort = [i ? '' : 'Als Nächstes', g.zweck, g.was].filter(Boolean).join(' · '), n1 = g.teile.length < 2; if (n1) { k.append(zeile([], g.titel, wort)); return; } k.append(falt('wartet-' + g.art + g.titel, g.titel, wort, () => { const l = el('div', 'wk-wteile'); l.append(...g.teile.map(t => el('span', '', t))); if (g.n > g.teile.length) l.append(el('span', '', 'und ' + (g.n - g.teile.length) + ' weitere')); return l; })); });
    if (d.gruppen.length > 8 && !alle) k.append(taste('wk-gross leise', '', 'Alle ansehen', () => { offen.add('alle-warten'); ALT.delete('r-kommt'); lade(); })); return k;
  }
  function band(d) {          // who computed when, the last 24 hours: one row per project, pale = waited, solid = computed
    const k = karte('', kopf('activity', 'Letzte 24 Stunden')), ab = d.jetzt - 86400, x = t => Math.max(0, Math.min(100, 100 * (t - ab) / 86400)), nach = new Map(); d.band.forEach(j => { if (!nach.has(j.p)) nach.set(j.p, []); nach.get(j.p).push(j); });
    const uhr = t => new Date(t * 1000).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }), r = [...nach].sort((a, b) => Math.max(...b[1].map(j => j.a)) - Math.max(...a[1].map(j => j.a))).slice(0, 8), g = el('div', 'wk-band');
    r.forEach(([p, l]) => { const s = el('div', 'wk-spur'), n = l.reduce((a, j) => a + ((j.e || d.jetzt) - j.a), 0); l.forEach(j => { const e = j.e || d.jetzt, b = el('i', (j.e ? '' : 'an ') + (j.wo === 'pc' ? 'pc' : '')); b.style.left = x(j.a) + '%'; b.style.width = Math.max(.7, x(e) - x(j.a)) + '%'; b.title = j.z + ' · ' + uhr(j.a) + ' · ' + sek(e - j.a); if (j.w && j.a - j.w > 60) { const w = el('i', 'w'); w.style.left = x(j.w) + '%'; w.style.width = Math.max(.4, x(j.a) - x(j.w)) + '%'; w.title = 'gewartet ' + sek(j.a - j.w); s.append(w); } b.onclick = () => toast(b.title); s.append(b); }); const t = el('span', 'wk-bn'); t.append(el('b', '', p), el('small', '', sek(n))); g.append(t, s); });
    const a = el('div', 'wk-achse'); a.append(el('span', '', uhr(ab)), el('span', '', uhr(ab + 43200)), el('span', '', 'jetzt')); g.append(el('span'), a); k.append(g); if (d.band.some(j => j.wo === 'pc')) { const l = el('div', 'wk-leg'); l.append(el('i'), el('span', '', 'Server'), el('i', 'pc'), el('span', '', 'Laptop')); k.append(l); } return k;
  }
  function rechnen(d) { const k = d.knecht; if (!k.da) { zeig(teil('r-leer', null, () => leer('cpu', 'Der Rechenserver antwortet nicht'))); return; } const m = Math.floor(d.jetzt / 60) * 60; zeig(...((k.rechner || []).length ? [k.probleme.length ? teil('r-problem', k.probleme, p => karte('', ...p.map(t => karte('wk-hinweis stark', bild('triangle-alert'), el('span', '', t))))) : null, ...k.rechner.map(r => teil('r-' + r.id, { r, jetzt: r.jobs.length ? Math.floor(d.jetzt / 4) * 4 : 0 }, rechner)), k.kommt && k.kommt.n ? teil('r-kommt', k.kommt, schlange) : k.warten ? teil('r-wartet', k.warten, n => karte('wk-hinweis', bild('clock'), el('span', '', n === 1 ? 'Eine Aufgabe wartet' : n + ' Aufgaben warten'))) : null] : [teil('r-last', { ok: k.ok, laufen: k.laufen, warten: k.warten, probleme: k.probleme, last: k.last, pc: k.pc }, last)]), k.band.length ? teil('r-band', { band: k.band, jetzt: m + 60 }, band) : null, k.jobs.length ? teil('r-jobs', { jobs: k.jobs, bilder: k.bilder, x2d: k.x2d, jetzt: m + 60 }, jobs) : null); }

  window.VibeWerkstatt = { fraeser: (w, o) => window.VibeFraeser(w, o), el, bild, taste, toast, hol, tu, schicht, leer, zeile, blatt, sofort, rueckgaengig, frage, falt, karte, kopf, teil, zeig, puls, balken, kam, ams, dose, dauer, vor, zahl, oeffne, frisch: () => { stuecke_t = 0; }, lade: () => lade(), geh: k => geh(k) };          // (for the pages in files of their own)

  // ================================================================ the tabs
  const T = { geraete: ['factory', 'Dashboard', geraete, 4000], fraese: ['fraese', 'Fräse', fraese, 4000], druck: ['3d-druck', 'Drucker', druck, 8000], bestand: ['boxes', 'Bestand', bestand, 30000], rechnen: ['cpu', 'Rechnen', rechnen, 4000],
    // (the gear at the top: vibeFab / Dashboard / Einstellungen, no tab of its own)
    einstellungen: ['settings', 'Einstellungen', d => wennda(() => zeig(...window.VibeEinstellungen.seite(d))), 8000] }, OBEN = { einstellungen: 'geraete' }, OHNE = { fraese: () => !VIBE.da.fraese, druck: () => !VIBE.da.drucker };          // (a machine that is not there has no tab)
  let cur = '', uhr = 0;
  async function lade() {
    clearTimeout(uhr); const c = cur, d = await hol(c); if (cur !== c) return; clearTimeout(uhr);
    if (!STAPEL.length || ((!rahmen || rahmen.l.hidden) && !document.querySelector('.mu'))) { if (d.fehler) zeig(teil('fehler', d.fehler, t => leer('wifi-off', t, '', taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => lade())))); else T[c][2](d); }
    if (!document.hidden) uhr = setTimeout(lade, T[c][3]);
  }
  function geh(k) {
    if (k === cur) { leib.scrollTo({ top: 0, behavior: 'smooth' }); return; }
    cur = k; B.dataset.tab = k; if (window.VibeLeiste) window.VibeLeiste.mal(); zahn.forEach(z => { if (k === 'einstellungen') z.setAttribute('aria-current', 'page'); else z.removeAttribute('aria-current'); }); kopfwort.textContent = OBEN[k] ? T[k][1] : 'Werkstatt'; [...nav.children].forEach(b => { const an = b.dataset.k === (OBEN[k] || k); b.classList.toggle('an', an); if (an) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current'); });
    try { history.replaceState(history.state, '', '#' + k); } catch { /* the address stays */ }
    leib.scrollTop = 0; zeig(teil('lade', null, () => { const s = el('div', 'wk-leer'); s.append(bild('loader-circle', 'vi-dreht')); return s; })); lade();
  }
  document.querySelector('.wk-kopf .wk-zu').append(bild('chevron-left')); Object.assign(document.querySelector('.wk-kopf>b'), { onclick: () => location.reload(), title: 'Neu laden' });
  const zahn = [0, 1].map(() => taste('wk-zahn', 'settings', '', () => geh('einstellungen'), 'Einstellungen')), kopfwort = document.querySelector('.wk-kopf>b');
  Object.entries(T).filter(([k]) => !OBEN[k] && !(OHNE[k] && OHNE[k]())).forEach(([k, [i, n]], z) => { const b = taste('', i, n, () => geh(k)); b.dataset.k = k; nav.append(b); if (!z) { const p = taste('', 'folder', 'Projekte', () => { location.href = '/projects'; }); p.dataset.k = 'projekte'; nav.append(p); } });          // (the projects are the first page, and one of the bar's places on every page)
  // (the settings are a script that comes after this one: what needs them waits until the page is complete)
  function wennda(f) { if (window.VibeEinstellungen) f(); else document.addEventListener('DOMContentLoaded', f, { once: true }); }
  zahn[0].classList.add('schmal'); zahn[1].classList.add('breit'); document.querySelector('.wk-kopf').append(zahn[0]); nav.append(zahn[1]); if (location.hash === '#einrichten' || window.VIBE && window.VIBE.erste) wennda(() => window.VibeEinstellungen.einrichten());
  document.addEventListener('visibilitychange', () => { if (!document.hidden) lade(); }); if (window.VibePush) window.VibePush.neu(() => lade());
  addEventListener('vibe:ruck', e => { if (cur === 'geraete' || cur === { fraese: 'fraese', drucker: 'druck' }[e.detail.fraese ? 'fraese' : 'drucker'] || cur === 'druck' && e.detail.drucker) lade(); });          // (a machine does something else than a moment ago: vibe-leiste.js)
  // the address: #fraese opens the tab, #mill=<vibemill's own hash> opens its screen over it
  // (straight to one thing: its page opens over the tab as soon as its file is there. Also while this page is open already, when a notice is tapped on it)
  const SPRUNG = { bestand: ['bestand', id => window.VibeBestand && window.VibeBestand.oeffne(id)], musik: ['geraete', () => window.VibeMusik && window.VibeMusik.auf()], zeitraffer: ['fraese', () => window.VibeZeitraffer && window.VibeZeitraffer.auf()], hand: ['fraese', i => window.VibeTisch.auf(i)], weg: ['fraese', n => window.VibeWeg.auf(n)],
    projektvideo: ['fraese', (p, o) => window.VibeProjektfilm && window.VibeProjektfilm.auf(p, o)],
    // (a notice that a film or a picture is there leads right to it, ready to be handed on)
    jobvideo: ['fraese', (m, o) => window.VibeFilm.stueck(m, o.film)], druckvideo: ['druck', (i, o) => window.VibeFilm.zeig({ src: '/werkstatt/filme/datei?druck=' + encodeURIComponent(i) + '&n=' + (+o.n || 0), name: o.name || 'Zeitraffer', datei: (o.name || 'Zeitraffer') + '.mp4' })],
    verschick: [o => (o.art === 'druck' ? 'druck' : 'fraese'), (i, o) => window.VibeBlatt.zeig({ blatt: 'bild', art: o.art || '', id: i, datei: o.datei || '' }, o.name || 'Verschicken')] }, DA = { hand: () => window.VibeTisch && window.VibeFraesjob, weg: () => window.VibeWeg, jobvideo: () => window.VibeFilm, druckvideo: () => window.VibeFilm, verschick: () => window.VibeBlatt, bestand: () => window.VibeBestand, musik: () => window.VibeMusik, zeitraffer: () => window.VibeZeitraffer, projektvideo: () => window.VibeProjektfilm };
  function sprung() {
    const m = location.hash.match(/^#(bestand|projektvideo|jobvideo|druckvideo|verschick|hand|weg)=([^&]+)((?:&\w+=[^&]*)*)$/) || location.hash.match(/^#(musik|zeitraffer)$/); if (!m) return false; const [ziel, fn] = SPRUNG[m[1]], was = m[2] && decodeURIComponent(m[2]), o = Object.fromEntries(new URLSearchParams(m[3] || '')), wohin = typeof ziel === 'function' ? ziel(o) : ziel; let n = 0;
    history.replaceState(history.state, '', '#' + wohin); const los = () => { if (DA[m[1]]()) fn(was, o); else if (n++ < 100) setTimeout(los, 100); }; setTimeout(los, 0); return wohin;
  }
  // (a whole project keeps its address: loaded anew it is there again, and "back" leads to where the user came from)
  const projekt = direkt => { const m = location.hash.match(/^#projekt=(.+)$/); if (!m || !window.VibeProjekt) return false; window.VibeProjekt.auf(decodeURIComponent(m[1]), direkt); return true; };
  const pj = projekt(true); if (!pj) sprung(); addEventListener('hashchange', () => { if (projekt(false)) return; const w = sprung(); if (w && w !== cur) geh(w); });
  const h = location.hash.slice(1), dorthin = h.startsWith('mill=') ? decodeURIComponent(h.slice(5)) : '';
  geh((dorthin || h === 'bedienen') && !OHNE.fraese() ? 'fraese' : T[h] && !(OHNE[h] && OHNE[h]()) ? h : h === 'einrichten' ? 'einstellungen' : 'geraete'); if (pj) history.replaceState(history.state, '', '#' + h); const jz = dorthin.match(/^#\/job\?mappe=([^&]+)(?:&datei=([^&]+))?$/);
  if (jz) window.VibeFraesjob.job(decodeURIComponent(jz[1]), jz[2] && decodeURIComponent(jz[2])); else if (dorthin !== '#/live' && /^#\/[\w/?=&%.~+-]*$/.test(dorthin)) oeffne(dorthin);
})();

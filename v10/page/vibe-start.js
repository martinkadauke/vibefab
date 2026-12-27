// vibe-start.js — the first page: one big field for everything a new project starts from (words, 🎤, pictures, any file, links),
// and the projects as cards. Two ways on: 'Ein Teil' draws it at once (werkstatt_teil.py: a model in about half a minute, for a very simple 3D-print project),
// 'Projekt' makes the project, sends it all in and opens its plan, which is then thought through at once.
// projects.js keeps the devices, the settings and the reading of the list; it hands the list to VibeStart.malen.
(() => {
  'use strict';
  // a short example in the empty field: another one each time the page opens, and slowly the next
  const IDEEN = ['Vogelhaus aus Eiche', 'Halter fürs iPad', 'Lampe mit Drehknopf', 'Schild für die Werkstatt', 'Box für Schrauben', 'Haken aus Messing', 'Burg mit Zinnen', 'Kabelhalter am Tisch', 'Gehäuse für einen ESP32', 'Schachbrett aus Nuss', 'Kerzenständer aus Alu',
    'Anhänger mit Logo', 'Tastatur aus Holz', 'Uhr mit Zahnrädern', 'Ständer für Kopfhörer', 'Murmelbahn für die Wand', 'Kleiner Roboterarm', 'Flaschenöffner aus Alu', 'Vase mit Rillen', 'Untersetzer mit Labyrinth', 'Ersatzteil für den Mixer', 'Halter für die Bohrmaschine', 'Schlüsselbrett mit Licht', 'Etui für die Brille'];
  function beispiele(feld) {
    let i = 0; try { i = (+localStorage.vibeIdee || 0) % IDEEN.length; localStorage.vibeIdee = i + 7; } catch { i = Math.floor(Math.random() * IDEEN.length); }
    feld.placeholder = IDEEN[i];
    setInterval(() => { if (!feld.isConnected || feld.value || document.hidden) return; feld.classList.add('vq-weg'); setTimeout(() => { i = (i + 1) % IDEEN.length; feld.placeholder = IDEEN[i]; feld.classList.remove('vq-weg'); }, 380); }, 5000);
  }
  const lib = document.getElementById('library'), main = lib && lib.querySelector('.lib-main');
  if (!main || (document.querySelector('meta[name="scope"]') || {}).content !== 'library') return;
  const TM = document.querySelector('meta[name="project-token"]'), FEIN = matchMedia('(pointer:fine)').matches;
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; };
  const taste = (c, x, name, fn) => { const b = el('button', c, x); b.type = 'button'; if (name) { b.title = name; b.setAttribute('aria-label', name); } b.onclick = fn; return b; };
  const toast = (t, ms) => window.VibeToast(t, ms);

  // ---------------- the field
  const kiste = el('section', 'st-neu'), form = el('form', 'st-feld'), text = el('textarea'), chips = el('div', 'st-chips'), leiste = el('div', 'st-leiste'), stand = el('p', 'st-stand'), zwei = el('div', 'st-weg2'), weg = (v, i, t) => { const b = el('button', 'st-los'); b.type = 'submit'; b.value = v; b.append(window.VibeIcons.bild(i), el('span', '', t)); return b; }, teil = weg('teil', '3d-druck', 'Ein Teil'), projekt = weg('projekt', 'layers', 'Projekt');
  text.id = 'st-text'; text.rows = 1;          // (one line until the user writes more)
  text.maxLength = 60000; beispiele(text); text.setAttribute('aria-label', 'Was willst Du bauen?'); stand.setAttribute('role', 'status'); zwei.append(teil, projekt);
  const waehler = (attr) => { const i = el('input'); i.type = 'file'; i.hidden = true; Object.assign(i, attr); i.onchange = () => { dazu([...i.files]); i.value = ''; }; form.append(i); return i; };
  const pick = waehler({ multiple: true }), foto = waehler({ accept: 'image/*' }); foto.setAttribute('capture', 'environment');
  const mic = el('button', 'st-w', '🎤');
  leiste.append(taste('st-w', '📎', 'Dateien und Bilder', () => pick.click())); if (!FEIN) leiste.append(taste('st-w', '📷', 'Foto machen', () => foto.click()));
  leiste.append(mic); form.append(text, chips, leiste, zwei); kiste.append(el('h1', '', 'Was willst Du bauen?'), form, stand);
  const mikro = window.VibeMikro(mic, text, '/projects/diktat', () => TM.content, () => gross()), vergiss = window.VibeEntwurf(text, 'start');
  mic.className = 'st-w';

  const dateien = []; let made = null, laeuft = false;
  const LINK = /https?:\/\/[^\s<>"'`]+/gi, links = () => [...new Set((text.value.match(LINK) || []).map(u => u.replace(/[.,;:!?)\]}»“”']+$/, '')))].slice(0, 5);
  const gross = () => { text.style.height = 'auto'; text.style.height = Math.min(text.scrollHeight + 2, innerHeight * .42) + 'px'; mal(); };
  function mal() {
    chips.replaceChildren(...dateien.map(f => {
      const c = el('span', 'st-chip'); if (/^image\//.test(f.type)) { const i = el('img'); i.alt = ''; i.src = f.vorschau || (f.vorschau = URL.createObjectURL(f)); c.append(i); } else c.append(el('i', '', '📎'));
      c.append(el('span', '', f.name), taste('', '✕', f.name + ' weg', () => { dateien.splice(dateien.indexOf(f), 1); mal(); })); return c;
    }), ...links().map(u => { const c = el('span', 'st-chip'); c.append(el('i', '', '🔗'), el('span', '', u.replace(/^https?:\/\/(www\.)?/, '').slice(0, 40))); return c; }));
  }
  function dazu(liste) {
    for (const f of liste) { if (/^audio\//.test(f.type)) mikro.schreib(f); else if (f.size > 1024 ** 3) toast('⚠️ ' + f.name + ' ist zu groß'); else dateien.push(f); }
    mal();
  }
  text.addEventListener('input', gross);
  text.addEventListener('paste', e => { const f = [...((e.clipboardData && e.clipboardData.files) || [])]; if (f.length) { e.preventDefault(); dazu(f); } });
  text.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { e.preventDefault(); form.requestSubmit(); } });
  addEventListener('dragover', e => { if ([...((e.dataTransfer || {}).types || [])].includes('Files')) { e.preventDefault(); form.classList.add('drueber'); } });
  addEventListener('dragleave', e => { if (!e.relatedTarget) form.classList.remove('drueber'); });
  addEventListener('drop', e => { form.classList.remove('drueber'); if (e.dataTransfer && e.dataTransfer.files.length) { e.preventDefault(); dazu([...e.dataTransfer.files]); } });

  async function post(pfad, daten, key) {
    const r = await fetch(pfad, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': key }, body: JSON.stringify(daten) }), j = await VibeJson(r);
    if (!r.ok) throw Error(j.error || 'Das ging nicht. Nochmal versuchen.'); return j;
  }
  const hoch = (pfad, f, wo) => new Promise((ok, nein) => {
    const q = new XMLHttpRequest(); q.open('POST', pfad + 'upload?name=' + encodeURIComponent(f.name)); q.setRequestHeader('X-Project-Token', made.token);
    q.upload.onprogress = e => { if (e.lengthComputable) stand.textContent = '📤 ' + wo + ' · ' + Math.round(e.loaded * 100 / e.total) + ' %'; };
    q.onerror = q.onabort = () => nein(Error('Verbindung weg. Nochmal versuchen.'));
    q.onload = () => { if (q.status === 201) return ok(); let m = ''; try { m = JSON.parse(q.responseText).error; } catch { /* the usual words */ } nein(Error(m || 'Hochladen ging nicht. Nochmal versuchen.')); };
    q.send(f);
  });
  form.addEventListener('submit', async e => {
    e.preventDefault(); if (laeuft) return; const einfach = !(e.submitter && e.submitter.value === 'projekt');
    if (mikro.an()) { toast('🎤 Erst die Aufnahme beenden'); return; }
    const worte = text.value.trim(); if (!worte && !dateien.length) { text.focus(); return; }
    laeuft = true; teil.disabled = projekt.disabled = true; form.classList.add('laeuft'); stand.textContent = 'Projekt wird angelegt …';
    try {          // (every step once: a second try goes on where the first stopped)
      if (!made) made = Object.assign(await post('/projects', {}, TM.content), { fertig: new Set() });
      const pfad = '/p/' + made.id + '/';
      for (const f of dateien) if (!made.fertig.has(f)) { await hoch(pfad, f, (made.fertig.size + 1) + ' von ' + dateien.length); made.fertig.add(f); }
      if (worte && !made.notiz) { for (let i = 0; i < worte.length; i += 20000) await post(pfad + 'notes', { text: worte.slice(i, i + 20000) }, made.token); made.notiz = true; }
      if (!made.kontext) { if (links().length) stand.textContent = '🔗 Links werden gelesen …'; await post(pfad + 'vibe/kontext', { links: links() }, made.token).catch(() => {}); made.kontext = true; }
      if (einfach) { await post(pfad + 'vibe/teil', {}, made.token); vergiss(); location.href = pfad + '#ws=design'; return; }
      await post(pfad + 'vibe/plan', { wunsch: '', dateien: [] }, made.token);
      const b = await (await fetch(pfad + 'brief/record', { cache: 'no-store' })).json().catch(() => ({}));
      if (b.version) await post(pfad + 'brief/prepare', { version: b.version }, made.token).catch(() => {});
      vergiss(); location.href = pfad + '#ws=design&vibe=plan';
    } catch (err) { stand.textContent = '⚠️ ' + err.message; laeuft = false; teil.disabled = projekt.disabled = false; form.classList.remove('laeuft'); }
  });
  addEventListener('pageshow', e => { if (e.persisted) location.reload(); });          // (back from the new project: a fresh page, never the sent words again)

  // ---------------- the projects
  const bereich = el('section', 'st-liste'); let zuletzt = '', geoeffnet = false, frueher = true; try { frueher = localStorage.vibeFrueher !== 'zu'; } catch { /* open */ } let bambuAuf = false, reihen = [];
  // one field that finds every project there is, also those in the archive, the earlier ones and what was printed out of Bambu Studio. It stands outside
  // the list: that is drawn anew whenever something moves, and would take the word out of the user's hand
  const such = el('input', 'st-such'); such.type = 'search'; such.placeholder = 'Projekt suchen'; such.setAttribute('aria-label', 'Projekt suchen'); such.autocomplete = 'off'; such.hidden = true; such.oninput = () => { zuletzt = ''; malen(reihen); };
  const glatt = s => String(s || '').toLowerCase().replace(/ä|ae/g, 'a').replace(/ö|oe/g, 'o').replace(/ü|ue/g, 'u').replace(/ß/g, 'ss').normalize('NFD').replace(/[\u0300-\u036f]/g, '');
  const vor = t => { const s = Date.now() / 1000 - t; return !(t > 1e8) ? '' : s < 90 ? 'gerade eben' : s < 3600 ? 'vor ' + Math.round(s / 60) + ' min' : s < 86400 ? 'vor ' + Math.round(s / 3600) + ' h' : s < 172800 ? 'gestern' : s < 2592000 ? 'vor ' + Math.floor(s / 86400) + ' Tagen' : new Date(t * 1000).toLocaleDateString('de-DE', { day: 'numeric', month: 'short', year: '2-digit' }); };
  async function tu(pfad, daten) { try { await post(pfad, daten, TM.content); zuletzt = ''; malen(await (await fetch('/projects/list', { cache: 'no-store' })).json()); } catch (e) { toast('⚠️ ' + e.message); } }
  const tut = p => [p.arbeitet ? ['clawd', 'baut'] : p.denkt ? ['clawd', 'plant'] : null, p.laeuft ? ['fraese', 'fräst'] : null, p.druckt ? ['3d-druck', 'druckt'] : null].filter(Boolean);
  // (only planned so far: its sketch stands on the card as well as on its page. The two scripts that draw it come when a card needs them)
  let zeichner = null; const skript = n => new Promise((ok, nein) => { const s = el('script'); s.src = '/project-assets/' + n; s.onload = ok; s.onerror = nein; document.head.append(s); });
  async function skizze(p, bild) { try { if (!window.VibeSkizze || !window.VibeDrei) await (zeichner = zeichner || skript('vibe-drei.js').then(() => skript('vibe-skizze.js'))); const b = await window.VibeSkizze.bild(p.id, p.skizze); if (b) { const i = el('img'); i.alt = ''; i.src = b; const u = el('i', 'st-unfertig'); u.title = 'Noch nicht gebaut'; u.setAttribute('aria-label', u.title); u.append(window.VibeIcons.bild('drafting-compass')); bild.replaceChildren(i, u); bild.classList.add('skizze'); } } catch { zeichner = null; } }
  function karte(p) {
    const k = el('article', 'st-karte'), a = el('a'), bild = el('span', 'st-bild'), quelle = p.foto || p.modelPreview || (p.preview ? '/p/' + p.id + '/media/' + p.preview + '?preview=1' : '');
    k.dataset.project = p.id; a.href = p.url || '/p/' + p.id + '/' + (p.revision ? '' : '#ws=design&vibe=plan');          // (url: one that was not made here, to look at: werkstatt_projekte)
    if (quelle) { const i = window.VibeKlein.aus(quelle, !p.foto || p.zeichnung, { fort: () => { i.remove(); bild.textContent = '🧩'; } }); bild.append(i); } else { bild.textContent = '🧭'; if (p.skizze) skizze(p, bild); }
    // what is at work on it right now: its sign on the picture, the word below, and the whole card breathes. The pulsing also applies to projects where something is currently being printed and/or milled
    const z = el('span', 'st-z'), dran = tut(p);
    if (dran.length) { k.classList.add('st-tut'); k.style.setProperty('--takt', -(Date.now() % 3000) + 'ms'); const s = el('span', 'st-dran'); s.append(...dran.map(([i, w]) => { const t = el('i'); t.title = w; t.append(window.VibeIcons.bild(i)); return t; })); bild.append(s); z.append(...dran.map(([, w]) => el('em', 'an', w))); }          // (--takt: all in one breath, and a card that is drawn anew goes on where it was)
    else if (p.offen) z.append(el('em', 'of', p.offen + ' offen'));
    if (p.fragen) z.append(el('em', 'fr', p.fragen + (p.fragen === 1 ? ' Frage' : ' Fragen')));
    z.append(el('small', '', vor(p.zuletzt || p.created)));
    const nm = el('b', '', p.untitled === 1 ? 'Neues Projekt' : p.name); if (p.untitled !== 1) nm.translate = false; a.append(bild, nm, z); k.append(a);
    k.append(taste('st-mehr', p.archived ? '↩' : '🗄', p.archived ? p.name + ' zurückholen' : p.name + ' ins Archiv', () => tu('/projects/archive', { id: p.id, archived: !p.archived })));
    if (p.archived && p.id !== 'folding-board') k.append(taste('st-mehr weg', '🗑', p.name + ' löschen', () => loesche(p)));          // (every kind; the whole project goes into the bin, one tap brings it back)
    return k;
  }
  // ---------------- the bin (deleted projects must really be gone from the list)
  let korb = [], korbAuf = false; const korbHolen = async () => { try { const r = await fetch('/projects/papierkorb', { cache: 'no-store' }); if (r.ok) { korb = await r.json(); malKorb(); } } catch { /* with the next look */ } };
  async function loesche(p) {
    const vorher = reihen; malen(reihen.filter(q => q.id !== p.id));
    try { const e = await post('/projects/delete', { id: p.id, foto: p.foto || '' }, TM.content), t = toast(p.name + ' gelöscht. Tippen holt es zurück', 6000); if (t) t.onclick = () => { t.remove(); zurueck(e); }; korbHolen(); }
    catch (e) { malen(vorher); toast('⚠️ ' + e.message, 7000); }
  }
  const zurueck = async e => { await tu('/projects/zurueck', { key: e.key }); korbHolen(); };
  function malKorb() {
    const alt = bereich.querySelector('.st-korb'); if (alt) alt.remove(); if (!korb.length || such.value.trim()) return; const d = el('details', 'st-archiv st-korb'), g = el('div', 'st-gitter'); d.open = korbAuf; d.ontoggle = () => { korbAuf = d.open; };
    g.append(...korb.map(e => { const k = el('article', 'st-karte'), b = el('span', 'st-bild'); if (e.foto) { const i = el('img'); i.alt = ''; i.loading = 'lazy'; i.src = e.foto; b.append(i); } else b.textContent = '🧩'; const z = el('span', 'st-z'); z.append(el('small', '', vor(e.t))); const a = el('div', 'st-inn'); a.append(b, el('b', '', e.name), z); k.append(a, taste('st-mehr', '↩', e.name + ' zurückholen', () => zurueck(e)),
      taste('st-mehr weg', '🗑', e.name + ' endgültig löschen', async v => { if (await BoardDialogs.confirm(e.name + ' endgültig löschen?', { detail: 'Druckdateien, Modell, Fräsaufträge, Bilder und Videos sind dann weg.', ok: 'Endgültig löschen', origin: v.currentTarget })) { await tu('/projects/endgueltig', { key: e.key }); korbHolen(); } })); return k; }));
    d.append(el('summary', '', '🗑 Papierkorb (' + korb.length + ')'), g); bereich.append(d);
  }
  function malen(rows) {
    if (Array.isArray(rows) && !rows.alt) try { localStorage.vibeProjekte = JSON.stringify(rows); } catch { /* full or off: the list comes from the server as before */ }
    const alle = [...rows].sort((a, b) => (b.zuletzt || b.created) - (a.zuletzt || a.created));
    reihen = rows; const sig = JSON.stringify(alle.map(p => [{ ...p, zuletzt: 0 }, vor(p.zuletzt || p.created)]));          // (the second it was last touched does not count: while a machine ran the whole list was drawn anew every few seconds)
    if (sig === zuletzt) return; zuletzt = sig; if (bereich.parentNode && such.nextSibling !== bereich) bereich.before(such); such.hidden = rows.length < 2;
    const worte = glatt(such.value).split(/\s+/).filter(Boolean);
    if (worte.length) { const g = el('div', 'st-gitter'), l = rows.filter(p => { const s = glatt([p.name, p.such, p.id].join(' ')); return worte.every(w => s.includes(w)); }).sort((a, b) => !!a.archived - !!b.archived || (b.zuletzt || b.created) - (a.zuletzt || a.created)); g.append(...l.slice(0, 80).map(karte)); bereich.replaceChildren(l.length ? g : el('p', 'st-nichts', 'Nichts gefunden')); return; }
    const da = alle.filter(p => !p.archived && (tut(p).length || !p.frueher && !p.bambu)), bambu = alle.filter(p => !p.archived && p.bambu && !da.includes(p)), alt = alle.filter(p => !p.archived && p.frueher && !da.includes(p)), weg = alle.filter(p => p.archived), t = [];
    if (da.length) { const g = el('div', 'st-gitter'); g.append(...da.map(karte)); t.push(el('h2', '', 'Projekte'), g); }
    if (alt.length) { const d = el('details', 'st-archiv st-alt'), g = el('div', 'st-gitter'); d.open = frueher; d.ontoggle = () => { frueher = d.open; try { localStorage.vibeFrueher = frueher ? 'auf' : 'zu'; } catch { /* for this visit */ } }; g.append(...alt.map(karte)); d.append(el('summary', '', 'Frühere Projekte (' + alt.length + ')'), g); t.push(d); }          // (nothing open in them for two weeks. Open ones come before what was printed out of Bambu Studio, so projects folded away at the very end are not missed)
    if (bambu.length) { const d = el('details', 'st-archiv st-alt'), g = el('div', 'st-gitter'); d.open = bambuAuf; const mal = () => { if (!g.firstChild) g.append(...bambu.map(karte)); }; d.ontoggle = () => { bambuAuf = d.open; if (d.open) mal(); }; if (d.open) mal(); d.append(el('summary', '', 'Aus Bambu Studio (' + bambu.length + ')'), g); t.push(d); }          // (printed without vibeFab: werkstatt_bambu.py)
    if (weg.length) { const d = el('details', 'st-archiv'), g = el('div', 'st-gitter'); d.open = geoeffnet; d.ontoggle = () => { geoeffnet = d.open; }; g.append(...weg.map(karte)); d.append(el('summary', '', '🗄 Archiv (' + weg.length + ')'), g); t.push(d); }
    bereich.replaceChildren(...t); malKorb(); if (window.vibeStartFertig) window.vibeStartFertig();          // (the start picture may go)
  }

  korbHolen(); main.querySelector('.heading').hidden = true; const alt = document.getElementById('cards'); alt.hidden = true; alt.before(kiste, bereich);
  // what the user's machines do right now: a line only while there is something to say, one tap to it
  const rufe = el('div', 'st-rufe'), strip = el('nav', 'st-strip'); strip.setAttribute('aria-label', 'Maschinen'); kiste.append(rufe, strip);
  const dauer = x => (x >= 60 ? Math.floor(x / 60) + ' h ' : '') + (x % 60) + ' min', SAG = { laeuft: 1, druckt: 1, pause: 1, stoerung: 1, abbruch: 1, fertig: 1 };
  let mu = 0;
  async function maschinen() {
    clearTimeout(mu); let d = null; try { const r = await fetch('/werkstatt/stand?was=kurz', { cache: 'no-store' }); if (r.ok) d = await r.json(); } catch { /* the page works without */ }
    // first what needs the user, each with an x (vibe-push.js). A machine that stands and has said so there needs no second line; a finished one is over with its x
    const neues = (d && d.meldungen) || [], still = (k, z) => z !== 'laeuft' && z !== 'druckt' && (z === 'fertig' || neues.some(m => m.maschine === (k === 'druck' ? 'drucker' : k)));
    if (d && window.VibePush) window.VibePush.male(rufe, neues.filter(m => !m.oben), maschinen, neues);          // (what asks something of the user stands in the line at the top already: vibe-leiste.js)
    if (d) strip.replaceChildren(...[['fraese', '🪚', 'Fräse', d.fraese], ['druck', '🖨', 'Drucker', d.drucker]].filter(x => x[3] && (SAG[x[3].z] || x[3].warnung) && !still(x[0], x[3].z)).map(([k, i, n, x]) => {
      const kiste = el('div', 'z-' + (x.warnung ? 'stoerung' : x.z)), a = el('a'), t = el('span'), an = x.z === 'laeuft' || x.z === 'druckt'; a.href = '/werkstatt#' + k;
      // what exactly: which job of how many, of which piece, since when or until when, and what comes next
      const job = x.nr && x.gesamt ? 'Job ' + x.nr + ' von ' + x.gesamt : '', ganz = x.nr && x.nr === x.gesamt, wann = x.wann ? new Date(x.wann.replace(' ', 'T')) : null, uhr = wann && !isNaN(wann) ? (wann.toDateString() === new Date().toDateString() ? '' : wann.toLocaleDateString('de-DE', { weekday: 'short' }) + ' ') + wann.toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }) : '';
      const oben = x.wechsel ? n + ' wartet auf Dich' : x.tut ? n + ' ' + x.text.charAt(0).toLowerCase() + x.text.slice(1) : x.z === 'laeuft' ? n + ' ' + ({ Lasert: 'lasert', 'Misst das Brett': 'misst das Brett' }[x.text] || 'fräst') + (job ? ' · ' + job : '') : x.z === 'fertig' ? (k === 'druck' ? 'Druck ist fertig' : ganz || !job ? (x.titel || 'Fräse') + ' ist fertig' : job + ' ist fertig') + (uhr ? ' · ' + uhr : '') : n + ' ' + { druckt: 'druckt', pause: 'pausiert', stoerung: 'steht', abbruch: 'hat abgebrochen' }[x.z];
      t.append(el('b', '', oben)); [x.warnung || x.wechsel || x.grund, [x.tut ? x.klein : x.sagt || x.voll || x.name, ganz && x.z === 'fertig' ? '' : x.titel].filter(Boolean).join(' · '), an && x.rest_min != null ? 'noch ' + dauer(x.rest_min) + (x.um ? ' · fertig ' + x.um : '') : x.danach && x.z !== 'laeuft' ? 'Danach: ' + (x.danach.tun || x.danach.voll + (x.danach.min ? ' · ' + dauer(x.danach.min) : '')) : ''].filter(Boolean).forEach((z, i) => { const s = el('small'); s.append(!i && x.fraeser && z === x.wechsel ? window.VibeFraeser(x.fraeser, { wort: true }) : window.VibeTeile(z)); t.append(s); });          // (the bit the user has to put in, with the colour of its box)
      // the picture of what this job makes; a tap on it shows the photo, a tap on the words leads to the machine
      if (x.schau) { const s = x.schau, b = taste('st-tn', '', 'Ergebnis dieses Jobs ansehen', () => window.VibeSchau(s)); b.append(window.VibeKlein(s, { fort: () => { b.remove(); a.prepend(window.VibeIcons.bild(i)); } })); kiste.append(b); } else a.append(window.VibeIcons.bild(i));
      a.append(t); kiste.append(a); if (x.prozent != null && an) { const b = el('i', 'st-lauf'); b.style.width = x.prozent + '%'; kiste.append(b); } return kiste;
    }));
    // what hardens or dries, with the time it still takes: a tap leads to the step
    if (d) strip.append(...(d.tisch || []).map(x => { const kiste = el('div', 'z-pause st-hart'), a = el('a'), t = el('span'), rest = Math.max(0, Math.round((x.bis - Date.now() / 1000) / 60)), b = el('i', 'st-lauf'); a.href = x.url; t.append(el('b', '', x.titel), el('small', '', [x.projekt, ({ 'zieht an': 'zieht an', trocknet: 'trocknet', 'kühlt ab': 'kühlt ab', steht: 'steht' }[x.wort] || 'härtet') + ' noch ' + (rest >= 600 ? Math.round(rest / 60) + ' h' : dauer(rest))].filter(Boolean).join(' · '))); a.append(window.VibeIcons.bild('hourglass'), t); b.style.width = 100 * Math.min(1, (Date.now() / 1000 - x.von) / Math.max(1, x.bis - x.von)) + '%'; kiste.append(a, b); return kiste; }));
    clearTimeout(mu); if (!document.hidden) mu = setTimeout(maschinen, 15000);
  }
  // the bar at the bottom, the same as in the workshop (vibe-werkstatt.js)
  const unten = el('nav', 'wk-tabs st-tabs'); unten.setAttribute('aria-label', 'Bereiche'); [['geraete', 'factory', 'Dashboard'], ['', 'folder', 'Projekte'], ['fraese', 'fraese', 'Fräse'], ['druck', '3d-druck', 'Drucker'], ['bestand', 'boxes', 'Bestand'], ['rechnen', 'cpu', 'Rechnen']].filter(([k]) => !(k === 'fraese' && !VIBE.da.fraese || k === 'druck' && !VIBE.da.drucker)).forEach(([k, i, n]) => { const a = el('a'); a.append(window.VibeIcons.bild(i), el('span', '', n)); if (k) a.href = '/werkstatt#' + k; else { a.className = 'an'; a.setAttribute('aria-current', 'page'); a.href = '#'; a.onclick = e => { e.preventDefault(); scrollTo({ top: 0, behavior: 'smooth' }); }; } unten.append(a); });
  document.body.append(unten); document.body.classList.add('mit-leiste');
  document.addEventListener('visibilitychange', () => { if (!document.hidden) maschinen(); }); addEventListener('vibe:ruck', maschinen); maschinen(); if (window.VibePush) window.VibePush.neu(maschinen);
  window.VibeStart = { malen }; try { const alt = JSON.parse(localStorage.vibeProjekte || '[]'); if (alt.length) { alt.alt = true; malen(alt); } } catch { /* nothing kept yet */ }
  if (FEIN) text.focus({ preventScroll: true });
})();

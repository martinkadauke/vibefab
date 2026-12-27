// vibe-einstellungen.js — vibeFab / Dashboard / Einstellungen (/werkstatt#einstellungen), and the setup of a fresh installation. Server: werkstatt_einstellungen.py
//   the page: machines, services, Claude, language and look, notices. One row per thing, its state on the row; a tap opens a sheet with what belongs to it. Every input is kept at once, there is no "Speichern"
//   the setup (nobody has entered anything yet): three steps, each can be left out: language and name, Claude, machines (the search starts by itself)
(() => {
  'use strict';
  const W = window.VibeWerkstatt; if (!W) return; const { el, bild, taste, toast, blatt, karte } = W;
  const NAMEN = { drucker: ['3d-druck', '3D-Drucker'], fraese: ['fraese', 'Fräse'], klipper: ['3d-druck', 'Klipper-Drucker'], octoprint: ['3d-druck', 'OctoPrint'], steckdose: ['plug', 'Steckdose'], zuhause: ['house', 'Home Assistant'], filme: ['music', 'Jellyfin'], rechner: ['cpu', 'Rechenserver'] };
  let d = null, sucht = 0; const hoerer = new Set();
  const nimm = r => { if (r && r.einstellungen) { d = r.einstellungen; hoerer.forEach(f => f()); } return r; };
  const tu = async (was, mehr) => nimm(await W.tu('einstellungen', was, mehr));
  const kopiere = async t => { try { await navigator.clipboard.writeText(t); } catch { const a = el('textarea'); a.value = t; document.body.append(a); a.select(); document.execCommand('copy'); a.remove(); } toast('Kopiert', 2500); };
  const punkt = z => el('i', 've-punkt ' + z), klein = t => el('p', 've-klein', t);

  // ---------------- small parts
  function zeile(icon, name, text, z, fn, rechts) {
    const b = el(fn ? 'button' : 'div', 'wk-z ve-z'), m = el('span', 'wk-zt'), s = el('small'); if (fn) { b.type = 'button'; b.onclick = fn; }
    m.append(el('b', '', name)); if (text) { s.append(...(z ? [punkt(z)] : []), el('span', '', text)); m.append(s); } b.append(bild(icon), m); if (rechts) b.append(rechts); if (fn) b.append(bild('chevron-right')); return b;
  }
  function schalter(name, an, fn, icon) { const b = taste('wk-schalter' + (an ? ' an' : ''), icon || '', name, () => fn(!an)); b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(an)); b.append(el('i')); return b; }
  function wahl(l, an, fn, name) { const g = el('div', 've-wahl'); g.setAttribute('role', 'group'); g.setAttribute('aria-label', name); l.forEach(([k, t]) => { const b = taste(k === an ? 'an' : '', '', t, () => fn(k)); b.setAttribute('aria-pressed', String(k === an)); g.append(b); }); return g; }
  // a field that keeps what is typed as soon as one leaves it or stops typing
  function feld(name, wert, sende, o = {}) {
    const l = el('label', 've-feld'), i = el('input'); let uhr = 0, zuletzt = wert || ''; i.type = o.art || 'text'; i.value = wert || ''; i.placeholder = o.platz || ''; i.autocomplete = o.art === 'password' ? 'new-password' : 'off'; i.spellcheck = false; i.autocapitalize = 'off'; if (o.inputmode) i.inputMode = o.inputmode;
    const los = async () => { clearTimeout(uhr); const v = i.value.trim(); if (v === zuletzt) return; zuletzt = v; l.classList.add('wartet'); const r = await sende(v); l.classList.remove('wartet'); l.classList.toggle('falsch', !r); if (r) { l.classList.add('gut'); setTimeout(() => l.classList.remove('gut'), 1500); } else zuletzt = null; };
    i.oninput = () => { clearTimeout(uhr); uhr = setTimeout(los, o.ms || 1400); }; i.onchange = los; i.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); los(); } }; l.append(el('span', '', name), i); l.i = i; return l;
  }
  const code = t => { const p = el('pre', 've-code', t); p.onclick = () => kopiere(t); return p; };
  // a sheet that draws itself again whenever something changed, but never under the user's fingers: a field being edited stays as it is
  function offen(titel, male) {
    let still = false; const f = () => { if (still) return; const a = document.activeElement; if (a && b.inn.contains(a) && /INPUT|TEXTAREA|SELECT/.test(a.tagName)) return; const y = b.box.scrollTop; b.inn.replaceChildren(...male(b).flat(3).filter(Boolean)); b.box.scrollTop = y; };
    const b = blatt(titel, () => { hoerer.delete(f); still = true; }); b.neu = f; hoerer.add(f); f(); return b;
  }

  // ---------------- the search
  async function suche(netz) { await tu('suche', { netz: netz || '' }); warte(); }
  function warte() { clearTimeout(sucht); sucht = setTimeout(async () => { const r = nimm(await W.hol('einstellungen')); if (r && r.einstellungen && (d.suche.laeuft || d.drucker.profile.holt || d.kelvin.laeuft || d.diktat.holt.laeuft || ['startet', 'wartet', 'prueft'].includes(d.claude.z))) warte(); }, 900); }
  const workshop = () => { location.href = '/projects#settings=workshop'; };
  const NIMM = {
    drucker: f => (f.modell ? tu('drucker', { modell: f.modell, adresse: f.adresse }).then(r => { if (r) zugang(); }) : drucker(f.adresse)),
    fraese: f => tu('fraese', { modell: f.modell === 'carvera' ? 'carvera-air' : f.modell }), filme: f => tu('filme', { adresse: f.adresse }),
    zuhause: f => tu('zuhause', { adresse: f.adresse }).then(r => { if (r) zuhause(); }), rechner: f => tu('rechnen', { adresse: f.adresse }).then(r => { if (r) rechnen(); }), klipper: workshop, octoprint: workshop, steckdose: f => dose(f),
  };
  const SCHON = { steckdose: f => d.dosen.some(x => x.adresse === f.adresse), drucker: f => d.drucker.adresse === f.adresse, fraese: () => !!d.fraese.modell, zuhause: f => d.zuhause.adresse === f.adresse, filme: f => d.filme.adresse === f.adresse, rechner: f => d.rechnen.adresse === f.adresse || d.rechnen.art === 'eigen' };
  function funde(nur) {
    const s = d.suche, out = [], l = s.funde.filter(f => !nur || nur.includes(f.art));
    if (s.laeuft) { const b = W.balken(s.anteil * 100); b.classList.add('ve-lauf'); out.push(klein('Sucht in Deinem Heimnetz …'), b); }
    l.forEach(f => { const [icon, art] = NAMEN[f.art]; out.push(zeile(icon, f.art === 'drucker' && f.modell ? f.modell : ['fraese', 'steckdose'].includes(f.art) ? f.name || art : art, [f.art === 'steckdose' ? f.marke : ['klipper', 'filme'].includes(f.art) && f.name !== art ? f.name : '', f.adresse.replace(/^https?:\/\//, '')].filter(Boolean).join(', '), '', null, SCHON[f.art] && SCHON[f.art](f) ? bild('circle-check', 've-da') : taste('wk-gross ve-nimm', '', 'Hinzufügen', () => NIMM[f.art](f)))); });
    if (!s.laeuft && s.t && !l.length) out.push(klein('Nichts gefunden' + (s.netze.length ? ' in ' + s.netze.join(', ') : '') + '. Ist das Gerät an und im selben WLAN?'));
    if (!s.laeuft && s.t && !s.netze.length) out.push(feld('Dein Heimnetz', '', async v => { if (v) suche(v); return true; }, { platz: '192.168.178.0', inputmode: 'decimal' }));          // (opened as localhost, in a container: nobody can know it)
    if (!s.laeuft && s.t && !s.ruf) out.push(klein('Im Container kommen die Rufe der Geräte nicht an. Mit „network_mode: host“ findet die Suche mehr.'));
    return out;
  }
  const suchknopf = (leise, text) => { const b = taste('wk-gross' + (leise ? ' leise' : ''), 'search', text || 'Im Netz suchen', () => suche()); b.disabled = d.suche.laeuft; return b; };

  // ---------------- 3D-Drucker
  function drucker(adresse) {
    let andere = !d.drucker.modell;
    return offen('3D-Drucker', b => {
      const x = d.drucker, p = x.profile, out = [];
      if (andere) return [klein('Welcher Drucker?'), wahl([...x.modelle.map(m => [m.name, m.kurz]), ['', 'Keiner']], x.modell, async m => { andere = false; await tu('drucker', Object.assign({ modell: m }, adresse ? { adresse } : {})); b.neu(); warte(); }, 'Modell'), klein('Drucker mit Klipper oder OctoPrint: Projekte, Einstellungen, Fertigung.')];
      out.push(zeile('3d-druck', x.modell || 'Kein Drucker', p.holt ? 'Druckprofile werden geholt …' : p.fehler ? p.fehler : p.bett ? p.bett.map(v => Math.round(v)).join(' × ') + ' mm' + (p.duesen === 2 ? ', zwei Düsen' : '') : '', p.fehler ? 'rot' : p.bereit ? 'gut' : 'gelb', null, taste('wk-gross leise ve-nimm', '', 'Anderer', () => { andere = true; b.neu(); })));
      if (!x.modell) return out;
      out.push(feld('Adresse im Netz', x.adresse, v => tu('drucker', { adresse: v }), { platz: '192.168.178.40', inputmode: 'decimal' }));
      if (x.adresse) out.push(zeile('key', 'Zugangscode', x.falsch ? 'Der Drucker nimmt ihn nicht an' : x.fehlt === 'code' ? 'Fehlt noch' : x.geprueft ? 'Stimmt' : 'Wird geprüft, sobald der Drucker an ist', x.falsch ? 'rot' : x.fehlt === 'code' ? 'gelb' : 'gut', zugang));
      out.push(...funde(['drucker', 'klipper', 'octoprint']), suchknopf(!!x.adresse)); return out;
    });
  }
  function zugang() {
    const b = blatt('Zugangscode'), f = el('form', 've-form'), i = el('input'), los = taste('wk-gross', '', 'Verbinden', null); los.type = 'submit'; i.type = 'text'; i.maxLength = 8; i.placeholder = '8 Zeichen'; i.autocomplete = 'off'; i.autocapitalize = 'off'; i.spellcheck = false; i.setAttribute('aria-label', 'Zugangscode');
    f.onsubmit = async e => { e.preventDefault(); los.disabled = true; const r = await tu('drucker_code', { code: i.value }); los.disabled = false; if (r) { b.zu(); toast(d.drucker.geprueft ? 'Verbunden' : 'Gemerkt. Geprüft wird er, sobald der Drucker an ist', 4000); } };
    f.append(klein('Er steht am Display des Druckers unter Einstellungen, WLAN oder LAN-Modus.'), i, los); b.inn.append(f); setTimeout(() => i.focus(), 60);
  }

  // ---------------- a socket: what hangs on it
  function dose(f) {
    const x = d.dosen.find(q => q.adresse === f.adresse && (q.kanal || 0) === (f.kanal || 0)); let rolle = x ? x.rolle : '', kanal = f.kanal || 0, name = x ? x.name : f.name || '';
    const setz = an => tu('dose', { treiber: f.treiber || (d.suche.funde.find(q => q.adresse === f.adresse) || {}).treiber || 'shelly', adresse: f.adresse, kanal, rolle, name, an });
    const b = offen(name || 'Steckdose', b => [zeile('plug', name || f.marke, [f.marke, f.adresse].filter(Boolean).join(', '), ''), klein('Was hängt daran?'), wahl(Object.entries(d.rollen), rolle, r => { rolle = r; if (x) setz(true); b.neu(); }, 'Was hängt daran?'),
      f.kanaele > 1 ? wahl(Array.from({ length: f.kanaele }, (_, i) => [i, 'Ausgang ' + (i + 1)]), kanal, k => { kanal = k; b.neu(); }, 'Ausgang') : null, rolle ? null : feld('Name', name, async v => { name = v; return x ? setz(true) : true; }),
      x ? taste('wk-gross leise', 'trash-2', 'Entfernen', async () => { if (await setz(false)) b.zu(); }) : taste('wk-gross', '', 'Hinzufügen', async () => { if (await setz(true)) { b.zu(); toast('Steht jetzt im Dashboard', 3000); } })]);
  }
  // anything vibeFab does not know: a page for the owner's AI agent, with the words ready to copy
  function anderes() {
    let was = '', wo = ''; const text = () => 'Füge vibeFab ein neues Gerät hinzu: ' + (was || '[Marke und Modell]') + (wo ? ', im Heimnetz unter ' + wo : '') + '. Lies zuerst docs/ADD_A_DEVICE.md im vibeFab-Ordner und halte Dich genau daran. Lies nur, schalte nichts, bevor Du mich gefragt hast. Zeig mir am Ende, dass die Suche in den Einstellungen es findet.';
    offen('Anderes Gerät', b => { const p = code(text()), neu = () => { p.textContent = text(); }, l1 = feld('Was für ein Gerät?', was, async v => { was = v; neu(); return true; }, { platz: 'z. B. Tasmota-Steckdose, Prusa MK4', ms: 300 }), l2 = feld('Adresse, falls bekannt', wo, async v => { wo = v; neu(); return true; }, { platz: '192.168.178.50', ms: 300 });
      return [klein('Was vibeFab noch nicht kennt, baut Dein KI-Agent ein, zum Beispiel Claude Code auf Deinem Computer. Dafür ist alles vorbereitet: ein Gerät ist eine kleine Datei. Gib ihm diesen Auftrag im vibeFab-Ordner.'), l1, l2, p, taste('wk-gross', 'copy', 'Auftrag kopieren', () => kopiere(text())), klein('Steht das Gerät schon in Home Assistant, brauchst Du das nicht: Wähl es dort aus.')]; });
  }
  const hinzu = () => offen('Gerät hinzufügen', b => [zeile('3d-druck', '3D-Drucker', 'Bambu Lab, Klipper, OctoPrint', '', () => { b.zu(); setTimeout(() => drucker(), 80); }), zeile('fraese', 'Fräse', 'Makera Carvera Air', '', () => { b.zu(); setTimeout(fraese, 80); }), zeile('house', 'Aus Home Assistant', 'Licht, Steckdosen, Lüfter', '', () => { b.zu(); setTimeout(zuhause, 80); }), ...funde(['steckdose']), suchknopf(true, 'Steckdosen suchen (Shelly)'), zeile('bot', 'Etwas anderes', 'Mit Deinem KI-Agenten', '', () => { b.zu(); setTimeout(anderes, 80); })]);

  // ---------------- Fräse
  function fraese() {
    return offen('Fräse', () => {
      const x = d.fraese; return [klein('Welche Fräse?'), wahl([...x.modelle.map(m => [m.id, m.name]), ['', 'Keine']], x.modell, m => tu('fraese', { modell: m }), 'Modell'),
        x.modell ? zeile('fraese', x.name, x.an ? 'Im Netz gefunden' + (x.adresse ? ', ' + x.adresse : '') : x.text || 'Sie meldet sich von selbst, sobald sie an ist', x.an ? 'gut' : 'gelb') : null,
        x.modell && !d.suche.ruf && !x.an ? klein('Sie wird nur gefunden, wenn der Container mit „network_mode: host“ läuft.') : null];
    });
  }

  // ---------------- Rechnen
  const RT = { cam: 'Fräsbahnen', bambu: 'Slicen', blender: 'Fotos' }, kann = l => l.map(k => RT[k]).filter(Boolean).join(', ');
  function rechnen() {
    return offen('Rechnen', () => {
      const x = d.rechnen, out = [zeile('cpu', 'Dieser Rechner', x.hier.kerne + ' Kerne, ' + x.hier.ram + ' GB' + (!x.art && kann(x.kann) ? ', ' + kann(x.kann) : ''), x.art ? '' : 'gut')];
      if (x.art === 'eigen') return [...out, zeile('server', 'Rechenserver', x.da ? 'Verbunden' : 'Antwortet nicht', x.da ? 'gut' : 'rot')];
      if (x.adresse) out.push(zeile('server', 'Rechenserver', !x.schluessel ? 'Der Schlüssel fehlt noch' : x.da ? 'Verbunden' + (x.dort && x.dort.kerne ? ', ' + x.dort.kerne + ' Kerne, ' + x.dort.ram + ' GB' : '') : 'Antwortet nicht', !x.schluessel ? 'gelb' : x.da ? 'gut' : 'rot'));
      out.push(feld('Adresse', x.adresse, v => tu('rechnen', { adresse: v }), { platz: 'http://192.168.178.30:8095' }), feld('Schlüssel', '', v => tu('rechnen', { schluessel: v }), { art: 'password', platz: x.schluessel ? 'Gespeichert' : '' }));
      out.push(...funde(['rechner']), suchknopf(true), klein('Ein zweiter Rechner rechnet mit, wenn dort dieser Befehl läuft. Beim ersten Start zeigt er im Protokoll seinen Schlüssel.'), code('git clone https://github.com/martinkadauke/vibefab.git && cd vibefab\ndocker compose --profile rechner up -d --build rechner\ndocker compose logs rechner'));
      return out;
    });
  }

  // ---------------- Home Assistant
  function zuhause() {
    let liste = null, such = '', holt = false;
    const hole = async () => { if (holt) return; holt = true; const r = await W.tu('einstellungen', 'ha_angebot'); holt = false; liste = r ? r.angebot : []; b.neu(); };
    const stelle = async (g, an, rolle) => { const r = await W.tu('einstellungen', 'ha_geraet', { entitaet: g.entitaet, an, rolle }); if (r) { liste = r.angebot; b.male(); } };
    const b = offen('Home Assistant', b => {
      const x = d.zuhause, out = [feld('Adresse', x.adresse, v => tu('zuhause', { adresse: v }), { platz: 'http://192.168.178.20:8123' })];
      if (x.fest) out.push(zeile('key', 'Schlüssel', 'Liegt neben dem Container', 'gut')); else out.push(feld('Schlüssel', '', v => tu('zuhause', { schluessel: v }), { art: 'password', platz: x.schluessel ? 'Gespeichert' : '', ms: 900 }), x.schluessel ? null : klein('In Home Assistant: Profil, Sicherheit, „Token erstellen“ (langlebiger Zugriffstoken).'));
      if (!x.da) return [...out, x.fehler ? zeile('house', 'Home Assistant', x.fehler, 'rot') : null, ...(x.adresse ? [] : [...funde(['zuhause']), suchknopf(true)])];
      out.push(zeile('house', 'Home Assistant', 'Verbunden', 'gut'), klein('Was soll im Dashboard stehen?')); if (!liste) { hole(); return [...out, bild('loader-circle', 'vi-dreht')]; }
      const i = el('input', 've-such'), l = el('div', 've-liste'); i.type = 'search'; i.placeholder = 'Suchen'; i.value = such; i.setAttribute('aria-label', 'Suchen');
      b.male = () => l.replaceChildren(...liste.filter(g => (g.name + ' ' + g.entitaet).toLowerCase().includes(such.toLowerCase())).slice(0, 60).map(g => {
        const s = schalter(g.name, g.an, an => stelle(g, an, an ? g.rolle : '')); if (!g.an || g.art !== 'switch') return s;
        const k = el('div', 've-rolle'); k.append(s, wahl([['', 'Steckdose'], ['drucker', 'Strom vom Drucker'], ['fraese', 'Strom der Fräse']], g.rolle, rolle => stelle(g, true, rolle), 'Wofür')); return k;
      }));
      i.oninput = () => { such = i.value; b.male(); }; b.male(); return [...out, i, l];
    });
    return b;
  }

  const sprechen = () => offen('Spracherkennung', () => { const x = d.diktat, h = x.holt; return [klein('Sprechen statt tippen. Die Aufnahmen bleiben in Deinem Haus.'),
    h.da || x.hier ? zeile('circle-check', 'Auf diesem Rechner', 'Eingeschaltet', 'gut') : h.laeuft ? klein('Wird geladen, ' + h.prozent + ' %') : h.kann ? taste('wk-gross', 'mic', 'Einschalten (lädt 1,1 GB)', () => { tu('sprache_holen'); warte(); }) : null, h.fehler ? zeile('circle-alert', 'Hat nicht geklappt', h.fehler, 'rot') : null,
    feld('Oder die Adresse eines whisper-Servers', x.adresse, v => tu('diktat', { adresse: v }), { platz: 'http://192.168.178.30:8080' })]; });
  const platinen = () => offen('Platinen', () => { const x = d.kelvin; return [klein('Kelvin entwirft Platinen, frei und quelloffen (trykelvin.app). Einschalten holt es von GitHub, etwa 100 MB. Es läuft abgeschottet, ohne Netz.'), schalter('Kelvin', x.an, an => { tu('kelvin', { an }); warte(); }), x.laeuft ? klein('Wird geholt und geprüft …') : x.fehler ? zeile('circle-alert', 'Kelvin', x.fehler, 'rot') : x.aktiv ? zeile('circle-check', 'Kelvin', x.aktiv, 'gut') : null, x.kiste ? null : klein('Der abgeschottete Bereich läuft nicht. Er startet mit dem Container.')]; });

  // ---------------- one address, no more
  const eine = (titel, was, platz, satz) => offen(titel, () => { const x = d[was]; return [klein(satz), feld('Adresse', x.adresse, v => tu(was, { adresse: v }), { platz }), ...(was === 'filme' ? [...funde(['filme']), x.adresse ? null : suchknopf(true)] : [])]; });

  // ---------------- Claude
  function claudeteile(gross) {
    const c = d.claude, out = [], start = () => { tu('claude', { tun: 'start' }); warte(); }, halt = () => taste('wk-gross leise', '', 'Abbrechen', () => tu('claude', { tun: 'abbrechen' }));
    if (c.z === 'startet' || c.z === 'prueft') return [klein(c.z === 'startet' ? 'Claude wird gefragt …' : 'Der Code wird geprüft …'), bild('loader-circle', 'vi-dreht'), halt()];
    if (c.z === 'wartet') {
      const a = el('a', 'wk-gross'), f = el('form', 've-form'), i = el('input'), los = taste('wk-gross', '', 'Fertig', null); a.href = c.url; a.target = '_blank'; a.rel = 'noopener noreferrer'; a.append(bild('arrow-up-right'), el('span', '', 'Bei Claude anmelden')); los.type = 'submit'; i.placeholder = 'Code von Claude'; i.autocomplete = 'off'; i.spellcheck = false; i.setAttribute('aria-label', 'Code von Claude');
      f.onsubmit = async e => { e.preventDefault(); i.blur(); await tu('claude', { tun: 'code', code: i.value }); warte(); }; f.append(i, los); return [klein('1. Öffne die Seite und melde Dich an.'), a, klein('2. Kopiere den Code von dort hierher.'), f, halt()];
    }
    if (c.text) out.push(zeile('circle-alert', 'Anmeldung', c.text, 'rot'));
    if (c.da) {
      out.push(zeile('circle-check', c.art === 'abo' ? 'Mit Deinem Claude-Abo angemeldet' : 'Mit einem API-Schlüssel angemeldet', c.probe ? (c.probe.ok ? 'Claude antwortet' : 'Claude antwortet nicht') : '', c.probe && !c.probe.ok ? 'rot' : 'gut'));
      if (!gross) {
        const p = taste('wk-gross leise', '', 'Prüfen', async () => { p.disabled = true; await tu('claude', { tun: 'pruefen' }); }); out.push(p);
        if (!c.fest) out.push(taste('wk-gross leise', '', 'Neu anmelden', start), taste('wk-gross leise', '', 'Abmelden', async () => { if (await W.frage('Claude abmelden?', [['ja', 'Abmelden', 'gefahr']])) tu('claude', { tun: 'ab' }); }));
      }
      return out;
    }
    if (!c.programm) return [klein('Claude fehlt auf diesem Rechner. Im Docker-Abbild ist es dabei.')];
    out.push(klein('Der Agent, der für Dich konstruiert, ist Claude. Du brauchst ein Claude-Abo oder einen API-Schlüssel.'), taste('wk-gross', '', 'Mit Claude-Abo anmelden', start), feld('Oder API-Schlüssel', '', v => tu('claude', { tun: 'schluessel', schluessel: v }), { art: 'password', platz: 'sk-ant-…' })); return out;
  }
  const claude = () => offen('Claude', () => claudeteile(false));
  function verbinden() {
    let m = null; return offen('Claude Code und Desktop', b => {
      if (!m) { W.tu('einstellungen', 'mcp').then(r => { m = r && r.mcp; if (m) b.neu(); }); return [bild('loader-circle', 'vi-dreht')]; }
      return [klein('Damit legt Claude an Deinem Computer Projekte in vibeFab an und ändert sie. Der Schlüssel darin gehört nur Dir.'), el('h3', 've-h', 'Claude Code'), klein('Einmal im Terminal ausführen.'), taste('wk-gross leise', 'copy', 'Befehl kopieren', () => kopiere(m.code)),
        el('h3', 've-h', 'Claude Desktop'), klein('Einstellungen, Entwickler, Konfiguration bearbeiten. Braucht Node.js.'), taste('wk-gross leise', 'copy', 'Eintrag kopieren', () => kopiere(m.desktop))];
    });
  }

  // ---------------- language, look, person
  const LAENDER = 'DE AT CH LI LU BE NL FR IT ES PT GB IE DK SE NO FI IS PL CZ SK HU SI HR RO BG GR EE LV LT MT CY US CA AU NZ JP KR SG IN BR MX ZA IL AE TR UA'.split(' ');
  function land() {
    const l = el('label', 've-feld'), s = el('select'), eins = (v, t) => { const o = el('option', '', t); o.value = v; return o; }; let n = null; try { n = new Intl.DisplayNames([d.ansicht.sprache], { type: 'region' }); } catch { /* the letters then */ }
    s.append(eins('', 'Land wählen'), ...LAENDER.map(k => [k, n ? n.of(k) : k]).sort((a, b) => a[1].localeCompare(b[1])).map(([k, t]) => eins(k, t))); s.value = d.person.land; s.onchange = () => tu('person', { land: s.value }); l.append(el('span', '', 'Land'), s); return l;
  }
  const sprache = () => wahl(Object.entries(d.ansicht.sprachen), d.ansicht.sprache, async k => { if (k !== d.ansicht.sprache && await tu('sprache', { wert: k })) location.reload(); }, 'Sprache');
  const dunkel = () => document.documentElement.dataset.theme === 'dark';
  const nacht = () => schalter('Dunkle Ansicht', dunkel(), an => { if (an) document.documentElement.dataset.theme = 'dark'; else delete document.documentElement.dataset.theme; try { localStorage.setItem('folding-board-theme', an ? 'dark' : 'light'); } catch { /* only for now */ } hoerer.forEach(f => f()); W.frisch(); }, dunkel() ? 'moon' : 'sun');
  const name = () => feld('Dein Name', d.person.name, v => tu('person', { name: v }), { platz: 'So nennt Dich der Agent' });

  // ---------------- the page
  const block = (titel, ...t) => { const s = el('section', 'wk-gruppe ve-block'); s.append(el('h2', '', titel), karte('', ...t.flat(3).filter(Boolean))); return s; };
  const ueber = v => { const p = el('p', 've-klein'), a = el('a', '', 'Own Everything'); a.href = 'https://github.com/makermate/own_everything'; a.target = '_blank'; a.rel = 'noopener noreferrer'; p.append(el('span', '', 'vibeFab ' + v), ' · ', el('span', '', 'Gebaut auf'), ' ', a, ' (makermate)'); return p; };
  function seite(a) {
    if (a.einstellungen) d = a.einstellungen; const x = d, r = x.rechnen, z = x.zuhause, ka = a.kanaele || x.kanaele;
    return [
      W.teil('ve-geraete', [x.drucker, x.fraese, x.suche, z.adresse, r.adresse, x.filme, x.dosen], () => block('Geräte',
        zeile('3d-druck', '3D-Drucker', !x.drucker.modell ? 'Noch keiner' : x.drucker.modell + (x.drucker.an ? ', verbunden' : x.drucker.fehlt === 'code' ? ', der Zugangscode fehlt' : x.drucker.fehlt === 'adresse' ? ', die Adresse fehlt' : ', aus'), !x.drucker.modell ? '' : x.drucker.an ? 'gut' : x.drucker.fehlt || x.drucker.falsch ? 'gelb' : 'grau', () => drucker()),
        zeile('fraese', 'Fräse', !x.fraese.modell ? 'Noch keine' : x.fraese.name + (x.fraese.an ? ', verbunden' : ', aus'), !x.fraese.modell ? '' : x.fraese.an ? 'gut' : 'grau', fraese), x.drucker.modell && window.VibeHistorie ? window.VibeHistorie.zeile(W) : null, x.dosen.map(q => zeile('plug', q.name, [q.rolle && x.rollen[q.rolle] !== q.name ? x.rollen[q.rolle] : '', q.marke, q.adresse].filter(Boolean).join(', '), '', () => dose(q))), funde(), suchknopf(true), taste('wk-gross leise', 'plus', 'Gerät hinzufügen', hinzu))),
      W.teil('ve-dienste', [r, z, x.filme, x.diktat, x.kelvin], () => block('Dienste',
        zeile('cpu', 'Rechnen', r.art ? (r.da ? 'Rechenserver verbunden' : 'Der Rechenserver antwortet nicht') : 'Auf diesem Rechner', r.da ? 'gut' : 'rot', rechnen),
        zeile('house', 'Home Assistant', !z.adresse ? 'Licht, Steckdosen, Lüfter' : z.da ? 'Verbunden' : z.fehler || 'Der Schlüssel fehlt', !z.adresse ? '' : z.da ? 'gut' : z.fehler ? 'rot' : 'gelb', zuhause),
        zeile('music', 'Musik', x.filme.adresse ? x.filme.adresse.replace(/^https?:\/\//, '') : 'Jellyfin', x.filme.adresse ? 'gut' : '', () => eine('Musik', 'filme', 'http://192.168.178.20:8096', 'Dein Jellyfin-Server. Angemeldet wirst Du danach unter Musik.')),
        zeile('mic', 'Spracherkennung', x.diktat.holt.laeuft ? 'Wird geladen, ' + x.diktat.holt.prozent + ' %' : x.diktat.adresse ? (x.diktat.da ? 'Eigener Server verbunden' : 'Der Server antwortet nicht') : x.diktat.hier ? 'Auf diesem Rechner' : 'Noch aus, Du kannst nur tippen', x.diktat.adresse ? (x.diktat.da ? 'gut' : 'rot') : x.diktat.hier ? 'gut' : '', sprechen),
        zeile('circuit-board', 'Platinen', !x.kelvin.an ? 'Kelvin, noch aus' : x.kelvin.laeuft ? 'Kelvin wird geholt und geprüft …' : x.kelvin.aktiv ? 'Kelvin ' + x.kelvin.aktiv : x.kelvin.frei_ab ? 'Neue Fassung, wird erst nach drei Tagen benutzt' : x.kelvin.fehler || 'Kelvin fehlt noch', !x.kelvin.an ? '' : x.kelvin.aktiv ? 'gut' : x.kelvin.fehler ? 'rot' : 'gelb', platinen))),
      W.teil('ve-claude', x.claude, () => block('Claude', zeile('key', 'Anmeldung', !x.claude.da ? 'Noch nicht angemeldet' : x.claude.art === 'abo' ? 'Claude-Abo' : 'API-Schlüssel', x.claude.da ? 'gut' : 'gelb', claude), zeile('laptop', 'Claude Code und Desktop', 'Von Deinem Computer aus', '', verbinden))),
      W.teil('ve-ansicht', [x.ansicht, x.person, dunkel()], () => block('Allgemein', sprache(), nacht(), name(), land())),
      window.VibePush && ka ? W.teil('ve-kanaele', ka, l => window.VibePush.kanaele(l)) : null, window.VibePush && !(ka || []).some(q => q.id === 'push' && !q.an) ? W.teil('ve-push', null, () => window.VibePush.karte()) : null, W.teil('ve-ueber', x.fassung, ueber),
    ].filter(Boolean);
  }

  // ---------------- the first start
  function erste() {
    const o = el('section', 've-erste'), inn = el('div', 've-mitte'), pt = el('div', 've-punkte'), fuss = el('div', 've-fuss'); let n = +sessionStorage.veSchritt || 0, gesucht = false, bestand = null;
    const SCHRITTE = [['Willkommen bei vibeFab', () => [sprache(), name(), land(), nacht()]], ['Claude', () => claudeteile(true)],
      ['Deine Geräte', () => {
        if (!gesucht) { gesucht = true; if (!d.suche.t) suche(); } const x = d.drucker;
        return [zeile('3d-druck', '3D-Drucker', !x.modell ? 'Noch keiner' : x.modell + (x.fehlt === 'code' ? ', der Zugangscode fehlt' : ''), !x.modell ? '' : x.fehlt ? 'gelb' : 'gut', () => (x.modell && x.adresse && x.fehlt === 'code' ? zugang() : drucker())),
          x.modell && window.VibeHistorie ? window.VibeHistorie.zeile(W) : null, zeile('fraese', 'Fräse', d.fraese.modell ? d.fraese.name : 'Noch keine', d.fraese.modell ? 'gut' : '', fraese), ...d.dosen.map(q => zeile('plug', q.name, q.marke, 'gut', () => dose(q))), ...funde(), d.suche.laeuft ? null : suchknopf(true)];
      }],
      ['Dein Bestand', () => {          // (with an example, and at once for real: spools where a printer is, else screws)
        const B = window.VibeBestand; if (!B) return []; if (bestand !== d.drucker.modell + d.fraese.modell) { bestand = d.drucker.modell + d.fraese.modell; B.hol(W).then(male); return [klein('Lädt …')]; }
        return B.anleitung(W, { drucker: !!d.drucker.modell, claude: d.claude.da, an: () => { n = 1; male(); } });
      }]];
    const male = () => {
      const a = document.activeElement; if (a && inn.contains(a) && /INPUT|SELECT/.test(a.tagName)) return; const [t, f] = SCHRITTE[n], letzter = n === SCHRITTE.length - 1, ohne = n === 1 && !d.claude.da;
      try { sessionStorage.veSchritt = n; } catch { /* then from the start */ }
      inn.replaceChildren(el('h1', '', t), ...f().flat(3).filter(Boolean)); pt.replaceChildren(...SCHRITTE.map((_, i) => el('i', i === n ? 'an' : i < n ? 'war' : '')));
      const los = async () => { if (document.activeElement) document.activeElement.blur(); if (letzter) { if (await tu('fertig')) { try { delete sessionStorage.veSchritt; } catch { /* nothing kept */ } location.href = '/'; } return; } n++; inn.scrollTop = 0; male(); };
      fuss.replaceChildren(...[n ? taste('wk-gross leise', '', 'Zurück', () => { n--; male(); }) : null, taste('wk-gross' + (ohne ? ' leise' : ''), '', letzter ? 'Los geht’s' : ohne ? 'Später' : 'Weiter', los)].filter(Boolean));
    };
    hoerer.add(male); document.addEventListener('vibe-bestand', () => { if (n === 3) male(); }); o.append(pt, inn, fuss); document.body.append(o); male();
  }
  window.VibeEinstellungen = { seite, async einrichten() { const r = await W.hol('einstellungen'); if (r.einstellungen) { d = r.einstellungen; erste(); } } };
})();

// vibe-fraesjob.js — a piece, a job and the controls of the mill in vibeFab itself (vibemill is adopted into vibeFab).
// werkstatt_fraesjob.py asks vibemill and passes the user's orders on; this file only draws and never decides what a start needs.
//   VibeFraesjob.mappe(mid)         the piece: its jobs in order and the one next step
//   VibeFraesjob.job(mid, datei)    one job: what it makes, what the hands do before, the upload, the start; also work by hand and jobs still to be computed
//   VibeFraesjob.hier(stand)        the mill now, for its own tab: how far, in 3D, the cameras, what it waits for, pause and stop. There is no separate page for that any more
//   VibeFraesjob.bedienen()         closes what lies over it and goes there
//   VibeFraesjob.fahren(w)          „Joggen“: moving by hand, home, the fourth axis, what lies on the bed (werkstatt_fahren.py). w: { messen, neu, zurueck } where the board lies is measured there (VibeOpfer.suchen)
// The start is a page of its own: one question at a time, then what will happen and a button to hold. Every page is open at most once, going to one that
// lies below closes what is above it. As long as anything can move, the bar at the bottom of every page stops it, above the big camera too.
(() => {
  'use strict';
  let W = null;
  const SEITEN = [], HAKEN = new Map(), oben = () => SEITEN[SEITEN.length - 1];
  const el = (...a) => W.el(...a), bild = (...a) => W.bild(...a), weg = o => Object.entries(o).map(([k, v]) => '&' + k + '=' + encodeURIComponent(v)).join('');
  const wartend = fn => async e => { const b = e.currentTarget; if (b.disabled) return; b.disabled = true; try { await fn(); } finally { b.disabled = false; } };
  const gross = (icon, text, fn, c) => W.taste('wk-gross ' + (c || ''), icon, text, wartend(fn)), leise = (icon, text, fn) => gross(icon, text, fn, 'leise');
  const sofort = (icon, text, fn, c) => W.taste('wk-gross ' + c, icon, text, () => { fn(); });          // (stopping: never locked while an earlier press still waits for its answer)
  const tat = (was, mehr) => W.tu('fraesjob', was, mehr);
  const hinweis = (icon, text, stark, ...mehr) => W.karte('wk-hinweis' + (stark ? ' stark' : ''), typeof icon === 'string' ? bild(icon) : icon, el('span', '', text), ...mehr);
  const dreht = () => bild('loader-circle', 'vi-dreht');
  const wz = (w, o) => window.VibeFraeser(w, o);          // (a bit is drawn the same way everywhere: vibe-bausteine.js)

  // ================================================================ the pages over the workshop
  // (what did not change keeps its node: a field being typed in keeps its keyboard, a button under a finger stays the same button)
  function teil(s, key, daten, bau) { const j = JSON.stringify(daten === undefined ? null : daten), a = s.alt.get(key); if (a && a[0] === j) return a[1]; const n = bau(daten); s.alt.set(key, [j, n]); return n; }
  function zeig(wo, ...liste) {
    const l = liste.flat().filter(Boolean); [...wo.children].forEach(n => { if (!l.includes(n)) n.remove(); });
    l.forEach((n, i) => { if (wo.children[i] !== n) wo.insertBefore(n, wo.children[i] || null); });
  }
  const falt = (s, key, titel, ...inhalt) => { const f = teil(s, 'falt-' + key, titel, () => { const b = el('div', 'fj-innen'), d = W.falt('fj-' + key, titel, '', () => b); d.innen = b; return d; }); zeig(f.innen, ...inhalt); return f; };
  const einSchritt = tun => new Promise(ok => { const f = () => { clearTimeout(u); removeEventListener('popstate', f); ok(); }, u = setTimeout(f, 800); addEventListener('popstate', f); tun(); });
  async function bis(ziel) { while (SEITEN.length && oben() !== ziel) await einSchritt(oben().zu); }          // (one step back at a time: a browser makes one of two)
  let dran = Promise.resolve(); const nacheinander = fn => (dran = dran.then(fn, fn));          // (two quick taps never open two pages)
  function seite(art, was) {
    return nacheinander(async () => {
      let s = SEITEN.find(x => x.art === art);
      if (s) { await bis(s); Object.assign(s, { d: null, fehler: '', alt: new Map() }, was); s.leib.scrollTop = 0; mal(s); lade(s); return; }
      if (SEITEN.length && oben().art === 'start' && !(was && was.bleibt)) await einSchritt(oben().zu);          // (its question is answered: back goes to the job. bleibt: only something is measured for it, back goes to the start)
      const l = el('section', 'wk-rahmen mu fj fj-' + art), k = el('header', 'wk-kopf');
      s = Object.assign({ art, l, name: el('b'), netz: el('p', 'fj-netz'), leib: window.VibeSpalten(el('div', 'mu-leib')), fuss: el('div', 'fj-fuss'), alt: new Map(), n: 0, uhr: 0, d: null, fehler: '' }, was);
      s.zu = W.schicht(() => { clearTimeout(s.uhr); clearTimeout(s.suhr); s.n = NaN; SEITEN.splice(SEITEN.indexOf(s), 1); l.remove(); if (SEITEN.length) lade(oben()); else W.lade(); });
      k.append(W.taste('wk-zu', 'chevron-left', '', () => s.zu(), 'Zurück'), s.name); s.fuss.hidden = s.netz.hidden = true; l.append(k, s.netz, s.leib, s.fuss); document.body.append(l); SEITEN.push(s); mal(s); lade(s);
    });
  }
  async function lade(s) {
    clearTimeout(s.uhr); if ((s.tab ? SEITEN.length || !s.leib.isConnected : s !== oben()) || document.hidden) return; s.t = Date.now();
    const a = ART[s.art], n = ++s.n, d = await W.hol(a.stand, a.frag(s)); if (n !== s.n) return;
    s.fehler = d.fehler || ''; if (!d.fehler) s.d = d; s.netz.hidden = !(s.fehler && s.d && s.art !== 'lauf'); s.netz.textContent = s.fehler; const ms = mal(s); if (s.fehler || ms) s.uhr = setTimeout(() => lade(s), s.fehler ? 3000 : ms);
  }
  function mal(s) {          // -> how long until the next look (ms), 0: none
    if (s.d) return ART[s.art].mal(s, s.d);
    s.name.textContent = ART[s.art].name || ''; fuss(s, null);
    zeig(s.leib, s.fehler ? teil(s, 'fehler', s.fehler, t => W.leer('wifi-off', t, '', gross('refresh-cw', 'Nochmal', () => lade(s), 'leise'))) : teil(s, 'lade', null, () => { const b = el('div', 'wk-leer'); b.append(dreht()); return b; })); return 0;
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden && SEITEN.length) lade(oben()); });
  addEventListener('vibe:ruck', e => { if (!e.detail.fraese) return; if (!SEITEN.length) { if (TAB) lade(TAB); } else if (['job', 'mappe', 'fahren'].includes(oben().art)) lade(oben()); });          // (the mill does something else than a moment ago: vibe-leiste.js. The start sheet stays as it is being read)
  // a screen of vibemill over the page (what stays there: EINBAU.md); when it is closed the page looks again
  function drueben(hash) { W.oeffne(hash); const t = setInterval(() => { const f = document.querySelector('.wk-rahmen>iframe'); if (f && !f.parentNode.hidden) return; clearInterval(t); if (SEITEN.length) lade(oben()); }, 500); }
  const jobhash = (m, d) => '#/job?mappe=' + encodeURIComponent(m) + (d ? '&datei=' + encodeURIComponent(d) : '');

  // ================================================================ buttons: hold for what moves the mill, tap for what stops it
  // the finger may still lie on the glass when the page has already changed: what has come up under it is not meant (e.g. the tab „Drucker“ after a quick start)
  // (only that one lift of the finger is ignored: a finger put down anew means what it taps, and "Anhalten" has to work at once. It could otherwise have been swallowed for up to five seconds)
  function abheben() { const nein = e => { e.preventDefault(); e.stopPropagation(); }, frei = () => removeEventListener('click', nein, true); addEventListener('click', nein, true); ['pointerup', 'pointercancel'].forEach(t => addEventListener(t, () => setTimeout(frei, 400), { capture: true, once: true })); addEventListener('pointerdown', frei, { capture: true, once: true }); setTimeout(frei, 5000); }
  // held for a second, like in vibemill. Let go earlier, slide off, leave the page, or the question has changed: nothing is sent
  function halten(icon, text, fn) {
    const b = W.taste('wk-gross fj-halten', icon, text, null), klein = el('small', '', 'gedrückt halten'); let uhr = 0; b.append(klein);
    const ab = () => { clearTimeout(uhr); uhr = 0; b.classList.remove('an'); };
    const an = () => { if (uhr || b.disabled) return; b.classList.add('an'); uhr = setTimeout(async () => { ab(); if (!b.isConnected || document.hidden) return; abheben(); b.disabled = true; klein.textContent = 'gesendet'; try { await fn(); } finally { b.disabled = false; klein.textContent = 'gedrückt halten'; } }, 1000); };
    b.onpointerdown = e => { if (e.button > 0) return; an(); }; b.onpointerup = b.onpointercancel = b.onpointerleave = b.onblur = ab;
    b.onpointermove = e => { if (!uhr) return; const r = b.getBoundingClientRect(); if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) ab(); };
    b.onkeydown = e => { if (e.key !== 'Enter' && e.key !== ' ') return; e.preventDefault(); if (!e.repeat) an(); }; b.onkeyup = ab; b.oncontextmenu = e => e.preventDefault(); b.onclick = e => e.preventDefault(); return b;
  }
  async function halt(was) {          // pause · abbrechen · nothalt. No answer is said soon: then the red button at the mill is the way
    const spaet = setTimeout(() => W.toast('Noch keine Antwort. Im Zweifel drück den roten Knopf an der Fräse.', 9000), 2500), d = await tat(was, { ja: true }); clearTimeout(spaet);
    if (d) W.toast({ pause: 'Pause', abbrechen: 'Abgebrochen', nothalt: 'Not-Halt' }[was], 2500); else if (was !== 'pause') setTimeout(() => W.toast('Das kam nicht an. Drück den roten Knopf an der Fräse.', 15000), 1500);
    if (SEITEN.length) lade(oben());
  }
  function stopp(s, l, eigen) {          // eigen: the page is about the running job itself and has its own way to the controls
    if (!l || !l.stopp) { s.sicher = false; return null; }
    return teil(s, 'stopp', { pause: !!l.pause, sicher: !!s.sicher, fremd: eigen ? '' : [l.text, l.name].filter(Boolean).join(' · ') }, d => {
      const b = el('div', 'fj-stopp'), r = el('div', 'wk-reihe'), frag = an => { s.sicher = an; clearTimeout(s.suhr); if (an) s.suhr = setTimeout(() => frag(false), 8000); mal(s); };
      if (d.fremd) { const z = W.taste('fj-fremd', 'fraese', d.fremd, () => bedienen()); z.append(bild('chevron-right')); b.append(z); }
      if (d.sicher) { b.append(el('p', '', 'Job abbrechen? Die Fräse stoppt sofort, der Fräser bleibt, wo er ist.')); r.append(sofort('', 'Ja, abbrechen', () => { frag(false); halt('abbrechen'); }, 'gefahr'), sofort('', 'Nein', () => frag(false), 'leise')); }
      else { if (d.pause) r.append(sofort('pause', 'Pause', () => halt('pause'), 'leise')); r.append(sofort('x', 'Abbrechen', () => frag(true), 'leise')); }
      r.append(sofort('circle-stop', 'Not-Halt', () => halt('nothalt'), 'gefahr')); b.append(r); return b;
    });
  }
  function fuss(s, l, sig, bau, klein) {          // the bar at the bottom: the one next step, and the stop as long as anything can move
    const t = sig ? teil(s, 'los', [sig, klein], () => { const b = el('div', 'fj-los'), r = el('div', 'wk-reihe'), k = bau().filter(Boolean); if (!k.length) return null; if (klein) b.append(el('p', '', klein)); r.append(...k); b.append(r); return b; }) : null;
    zeig(s.fuss, t, stopp(s, l, s.art === 'lauf' || (sig || [])[0] === 'bedienen')); s.fuss.hidden = !s.fuss.children.length;
  }

  // ================================================================ which job it is: one way to say it, and one button that goes on (a job was once started twice because the big button said only "Weiter" and the pages of two jobs look alike). What comes next is the server's word alone (werkstatt_reihe)
  function schild(j, ...klein) { const b = el('div', 'fj-schild'), t = el('span', 'wk-zt'); if (j.nr != null) b.append(el('i', '', String(j.nr).padStart(2, '0'))); const k = el('small'); k.append(window.VibeTeile(klein.filter(Boolean).join(' · '))); t.append(el('h2', '', j.name), k); b.append(t); return b; }
  const weiterknopf = (n, vorher, c) => n.platte ? gross('scan-line', n.tun, async () => { if (vorher) await vorher(); window.VibeOpfer.stueck(n.platte); }, c) : gross('arrow-right', (n.davor ? 'Erst ' : 'Weiter: ') + n.name, async () => { if (vorher) await vorher(); await job(n.mappe, n.datei); }, c);
  const wahlknopf = (s, x, wert) => { const b = x.halten ? halten(x.icon || (x.tat === 'neustart' ? 'rotate-cw' : 'play'), x.text, () => nimm(s, x, null)) : gross('', x.text, () => nimm(s, x, wert ? wert() : null), x.art); if (x.halten && x.art) b.classList.add(x.art); if (x.klein) { b.classList.add('fj-zwei'); b.append(el('small', '', x.klein)); } return b; };
  function brettkarte(s, f, oben) {          // a new version came in after some of it was milled: for the same board or for a new one? He says it once, and every page asks it the same way. oben: what stands above the question
    const k = W.karte('fj-frage pause'), h = el('div', 'fj-ft'), r = el('div', 'fj-paar'); h.append(bild('circle-help'), el('h2', '', f.titel)); if (oben) k.append(oben); k.append(h, ...f.zeilen.map(z => el('p', '', z))); r.append(...f.wahl.map(x => wahlknopf(s, x))); k.append(r); return k;
  }

  // ================================================================ parts
  function schaubild(sch, c, viel) {          // what the job makes: the photo when it is made, else vibemill's own picture; a tap shows it big
    const b = W.taste(c, '', '', () => window.VibeSchau(sch), 'Ergebnis groß ansehen'), i = window.VibeKlein(sch, { gross: viel, fort: () => b.remove() }); b.append(i); return b;
  }
  function zeitkarte(s, j) {          // the job itself in 3D, with a slider through its time (vibe-zeit.js); its picture until that is there. Goes along with the mill while it runs
    const k = teil(s, 'zeit', [j.mappe, j.datei, !!(j.schau && j.schau.foto)], () => { if (s.zeit) s.zeit.ende(); const c = j.schau; return s.zeit = window.VibeZeit.karte({ mappe: j.mappe, datei: j.datei, name: j.voll, foto: c, schicht: W.schicht, bild: c ? window.VibeKlein(c, { gross: true }) : null }); });
    if (j.gesamt > 1 && !k.querySelector('.fj-stueck')) k.append(stueckknopf(j.mappe));          // (the piece as a whole, from any of its jobs, also while it runs)
    k.jetzt(j.jetzt ? j.jetzt.t : null, j.jetzt && j.jetzt.geht, j.jetzt && j.jetzt.dauer); return k;
  }
  const stueckknopf = mid => W.taste('wk-gross leise fj-stueck', 'layers', 'Ganzes Werkstück', async e => { const b = e.currentTarget; b.disabled = true; if (!await window.VibeZeit.ganz({ mappe: mid, schicht: W.schicht })) W.toast('Davon gibt es noch kein 3D', 3000); b.disabled = false; });
  function datei(j) {          // the job's own file, to hand on or to keep
    const b = W.blatt(j.voll), u = '/werkstatt/filme/nc?mappe=' + encodeURIComponent(j.mappe) + '&datei=' + encodeURIComponent(j.datei); b.inn.append(el('p', 'wk-hin', j.datei), window.VibeFilm.knoepfe(u, j.datei, 'text/plain'));
  }
  function weit(src, name) {          // a drawing over the page; a tap or back closes it
    const b = W.taste('fj-weit', '', '', () => zu(), name + ' schließen'), i = el('img'); i.alt = name; i.src = src; b.append(i); const zu = W.schicht(() => b.remove()); oben().l.append(b);
  }
  function punkte(l, schluessel) {          // things to do or to fetch. A tap ticks one off: only for the user's own overview, nothing waits for it
    const h = HAKEN.get(schluessel) || HAKEN.set(schluessel, new Set()).get(schluessel), g = el('div', 'fj-punkte');
    l.forEach(p => {
      const b = W.taste('fj-punkt', '', '', () => { if (!h.delete(p.t)) h.add(p.t); an(); }), m = el('span', 'wk-zt'), z = el('i', 'fj-z'), an = () => b.setAttribute('aria-pressed', String(h.has(p.t)));
      z.append(p.w ? window.VibeFraeser.punkt(p.w) : bild(p.i || 'circle'), bild('check', 'fj-ok')); if (p.w) { const t = wz(p.w, { lang: true, wort: true }); t.firstChild.remove(); m.append(t); } else m.append(el('b', '', p.t)); if (p.k) m.append(el('small', '', p.k)); b.append(z, m); an(); g.append(b);
    }); return g;
  }
  function bloecke(l, mid) {          // vibemill's instructions as short text
    const g = el('div', 'fj-text'); l.forEach(x => {
      if (x.a === 'bild') { const i = el('img'); i.alt = x.t; i.loading = 'lazy'; i.src = '/werkstatt/bild?was=stueck&gross=1' + weg({ mappe: mid, name: x.n }); i.onerror = () => i.remove(); g.append(i); return; }
      const p = el(x.a === 'h' ? 'b' : 'p', 'fj-' + x.a); if (x.a === 'li') p.append(el('i', '', x.n ? x.n + '.' : '•')); p.append(el('span', '', x.t)); g.append(p);
    }); return g;
  }
  const dazu = (...k) => { const g = el('div', 'fj-links'), l = k.filter(Boolean), n = l.length; g.style.setProperty('--n', n < 6 ? n : n === 6 ? 3 : 4); g.append(...l); return g; }, link = (icon, text, fn) => W.taste('fj-link', icon, text, fn);
  const pdf = mid => link('file-text', 'Anleitung', () => heft(mid));
  const ganz = p => { const b = window.VibeGanz && window.VibeGanz(p, 'fj-link'); if (b) b.querySelector('span').textContent = 'Projekt'; return b; };          // (the whole project this piece belongs to: vibe-projekt.js)
  async function heft(mid) {          // its instructions, page by page; a tap makes the page bigger where it is tapped, two fingers work too
    const l = el('section', 'wk-rahmen mu fj-heft'), k = el('header', 'wk-kopf'), s = el('div', 'mu-leib'), zu = W.schicht(() => l.remove()), u = '/werkstatt/bild?was=anleitung' + weg({ mappe: mid }), w = W.leer('loader-circle', ''); w.firstChild.classList.add('vi-dreht');
    k.append(W.taste('wk-zu', 'chevron-left', '', () => zu(), 'Zurück'), el('b', '', 'Anleitung')); s.append(w); l.append(k, s); document.body.append(l);
    const d = await W.hol('anleitung', weg({ mappe: mid })), a = d.anleitung; if (!l.isConnected) return; if (!a) { s.replaceChildren(W.leer('wifi-off', d.fehler || 'Nicht erreichbar')); return; }
    const h = el('div', 'fj-seiten'); for (let n = 1; n <= a.seiten; n++) { const i = el('img'); i.width = 595; i.height = 842; i.alt = 'Seite ' + n; i.loading = n > 2 ? 'lazy' : 'eager'; i.src = u + '&n=' + n + '&v=' + a.v; h.append(i); }
    h.onclick = e => { const r = h.getBoundingClientRect(), x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height, b = s.getBoundingClientRect(); h.classList.toggle('gross'); s.scrollLeft = h.offsetLeft + x * h.offsetWidth - (e.clientX - b.left); s.scrollTop = h.offsetTop + y * h.offsetHeight - (e.clientY - b.top); };
    s.replaceChildren(h, window.VibeFilm.knoepfe(u, 'Anleitung.pdf', 'application/pdf'));
  }

  // how far a job is, the same steps as on the project's page: computed, checked, on the mill, milled and how often
  const STUFE = { abgenommen: 'Geprüft', auf_der_maschine: 'Auf der Fräse', gelaufen: 'Gefräst' }, WEIT = { berechnet: 1, abgenommen: 2, wartet: 2, auf_der_maschine: 3, laeuft: 3, gelaufen: 4 };
  function stufen(j) {
    const n = WEIT[j.stufe] || 0, an = /^(rechnet|wartet|laeuft)$/.test(j.stufe), g = el('ol', 'fj-stufen');
    ['Gerechnet', 'Geprüft', 'Auf der Fräse', (j.laser ? 'Gelasert' : 'Gefräst') + (j.zahl > 1 ? ' ' + j.zahl + '×' : '')].forEach((t, i) => { const s = el('li', i < n ? 'da' : i === n && an ? 'an' : ''); s.append(el('i'), el('span', '', t)); if (i < n && j.um && j.um[i]) s.append(el('small', '', j.um[i])); g.append(s); }); return g;
  }

  // ================================================================ its versions, like those of a plan: when, what was changed, a tap opens one (werkstatt_fassungen.py)
  const fassungsknopf = (mid, f, kurz) => { if (kurz) return link('history', 'Fassung ' + f.nr, () => fassungen(mid)); if (f.nr < 2) return el('p', 'wk-hin', 'Fassung ' + f.nr + ' · ' + f.wann); const b = link('history', 'Fassung ' + f.nr + ' · ' + f.wann, () => fassungen(mid)); b.append(bild('chevron-right')); b.classList.add('fj-fassung'); return b; };
  async function fassungen(mid) {
    const b = W.blatt('Fassungen'), w = el('div', 'wk-leer'); w.append(dreht()); b.inn.append(w); const d = await W.hol('fraesfassungen', weg({ mappe: mid })); if (!b.inn.isConnected) return; w.remove(); if (d.fehler) { b.inn.append(W.leer('wifi-off', d.fehler)); return; }
    const g = el('div', 'wk-liste fj-fa'), paar = l => l.slice(0, 3).join(', ') + (l.length > 3 ? ' und ' + (l.length - 3) + ' mehr' : '');
    d.fassungen.forEach(f => {
      const auf = f.offen && !f.jetzt, was = [f.anders.length ? 'Geändert: ' + paar(f.anders) : '', f.neu.length ? 'Neu: ' + paar(f.neu) : '', f.weg.length ? 'Weg: ' + paar(f.weg) : ''].filter(Boolean);
      g.append(W.zeile(bild(f.jetzt ? 'circle-check' : 'history', 'wk-jz ' + (f.jetzt ? 'gut' : '')), 'Fassung ' + f.nr + (f.jetzt ? ', gilt jetzt' : ''), [f.wann, ...(was.length ? was : f.nr > 1 ? ['Nur die Anleitung geändert'] : []), f.warum].filter(Boolean).map(t => el('span', '', t)), auf ? bild('chevron-right') : null,
        auf ? async () => { await einSchritt(() => b.zu()); seite('fassung', { mid, nr: f.nr, datei: '' }); } : f.jetzt ? () => b.zu() : null));
    }); b.inn.append(g);
  }
  function malFassung(s, d) {
    const f = d.fassung; s.name.textContent = 'Fassung ' + f.nr; if (!f.jobs.some(x => x.datei === s.datei)) s.datei = (f.jobs.find(x => x.stand !== 'gleich') || f.jobs[f.jobs.length - 1]).datei; const j = f.jobs.find(x => x.datei === s.datei), l = d.lauf;
    zeig(s.leib,
      teil(s, 'was', [f.titel, f.wann, f.warum, f.neueste], () => { const k = W.karte('', W.kopf('history', f.titel), el('p', 'wk-hin', 'Von ' + f.wann + '. Jetzt gilt Fassung ' + f.neueste + '.')); if (f.warum) k.append(el('p', '', f.warum)); return k; }),
      teil(s, 'zeit', [f.kennung, j.datei], () => { if (s.zeit) s.zeit.ende(); return s.zeit = window.VibeZeit.karte({ mappe: f.kennung, datei: j.datei, name: j.voll, foto: null, schicht: W.schicht, bild: '' }); }),
      teil(s, 'jobs', [f.jobs, s.datei], () => { const g = el('div', 'wk-liste fj-jobs'); f.jobs.forEach(x => { const an = x.datei === s.datei, z = el('div', 'wk-jobz' + (an ? ' dran' : '')); z.append(W.zeile(bild(an ? 'eye' : 'circle', 'wk-jz' + (an ? ' an' : '')), x.voll, [x.min ? el('span', '', W.dauer(x.min)) : null, el('span', '', { gleich: 'Wie jetzt', anders: 'Jetzt anders', weg: 'Jetzt nicht mehr dabei' }[x.stand])].filter(Boolean), null, () => { s.datei = x.datei; mal(s); })); g.append(z); }); return g; }),
      f.schritte.length ? falt(s, 'schritte', 'Anleitung', teil(s, 'schritte', f.schritte, x => bloecke(x, f.kennung))) : null,
      teil(s, 'mehr', [f.kennung, j.datei], () => dazu(link('share-2', 'Datei', () => datei({ mappe: f.kennung, datei: j.datei, voll: j.voll })))));
    fuss(s, l, f.kann ? ['nehmen'] : null, () => [gross('undo-2', 'Diese Fassung nehmen', async () => { W.toast('Prüft die Dateien …', 6000); const x = await tat('fassung', { mappe: f.mappe, nr: f.nr }); if (x) { W.toast('Fassung ' + f.nr + ' gilt wieder'); await mappe(x.mappe || f.mappe); } })]);
    return l && l.stopp ? 4000 : 0;
  }

  // ================================================================ a program in a project's folder: looked at like an order, and one button makes one of it (werkstatt_programm.py)
  function malProgramm(s, d) {
    const p = d.programm; s.name.textContent = p.titel; if (!p.jobs.some(x => x.datei === s.datei)) s.datei = p.jobs[0].datei; const j = p.jobs.find(x => x.datei === s.datei), l = d.lauf; s.wahl = s.wahl || {}; const id = b => s.wahl[b.t] || b.id, von = i => p.katalog.find(q => q.id === i);
    const nein = p.sperre || p.veraltet, punkt = f => f && window.VibeFraeser ? window.VibeFraeser.punkt(f) : bild('fraese', 'wk-jz');
    const waehle = b => { const x = W.blatt('Welcher Fräser ist T' + b.t + '?'); if (b.name) x.inn.append(el('p', 'wk-hin', 'Im Programm steht: ' + b.name)); x.inn.append(...p.katalog.map(q => W.zeile(punkt(q.fraeser), q.name, [q.dose ? 'Dose ' + q.dose : '', q.da ? q.da + ' da' : 'nicht da'].filter(Boolean).join(' · '), id(b) === q.id ? bild('check', 'wk-jz gut') : null, () => { s.wahl[b.t] = q.id; x.zu(); mal(s); }))); };
    zeig(s.leib,
      nein ? teil(s, 'nein', nein, () => { const k = W.karte('fj-vor', W.kopf('triangle-alert', p.sperre ? 'So nicht noch einmal' : 'Ersetzt')); k.append(el('p', '', nein.replace(/^#+\s*/gm, ''))); return k; }) : null,
      teil(s, 'zeit', [p.kennung, j.datei], () => { if (s.zeit) s.zeit.ende(); return s.zeit = window.VibeZeit.karte({ mappe: p.kennung, datei: j.datei, name: j.voll, foto: null, schicht: W.schicht, bild: '' }); }),
      p.jobs.length > 1 ? teil(s, 'jobs', [p.jobs, s.datei], () => { const g = el('div', 'wk-liste fj-jobs'); p.jobs.forEach(x => { const an = x.datei === s.datei, z = el('div', 'wk-jobz' + (an ? ' dran' : '')); z.append(W.zeile(bild(an ? 'eye' : 'circle', 'wk-jz' + (an ? ' an' : '')), x.voll, x.min ? W.dauer(x.min) : '', null, () => { s.datei = x.datei; mal(s); })); g.append(z); }); return g; }) : null,
      teil(s, 'womit', [p.bits, p.material, s.wahl], () => { const k = W.karte('', W.kopf('fraese', 'Womit und woraus')); p.bits.forEach(b => { const q = von(id(b)); k.append(W.zeile(punkt(q && q.fraeser), 'T' + b.t + ' ' + (q ? q.name : 'unbekannt'), q ? (q.da ? (q.dose ? 'Dose ' + q.dose : '') : 'nicht da') : b.name, nein || p.mappe ? null : bild('chevron-down'), nein || p.mappe ? null : () => waehle(b))); }); if (p.material) k.append(W.zeile(bild('layers', 'wk-jz'), p.material, '', null)); return k; }),
      p.schritte.length ? falt(s, 'schritte', 'Anleitung', teil(s, 'schritte', p.schritte, x => bloecke(x, p.kennung))) : null,
      teil(s, 'mehr', [p.kennung, j.datei], () => dazu(link('share-2', 'Datei', () => datei({ mappe: p.kennung, datei: j.datei, voll: j.voll })))));
    const los = async () => {
      const offen = p.bits.filter(b => !b.sicher && !s.wahl[b.t]); if (p.bits.some(b => !id(b))) { waehle(p.bits.find(b => !id(b))); return; }
      if (offen.length && !s.stimmt) { const x = W.blatt('Stimmen die Fräser?'); x.inn.append(...p.bits.map(b => { const q = von(id(b)); return W.zeile(punkt(q.fraeser), 'T' + b.t + ' ' + q.name, b.name ? 'Im Programm: ' + b.name : '', bild('chevron-right'), () => { x.zu(); waehle(b); }); }), gross('check', 'Ja, stimmt', async () => { s.stimmt = true; x.zu(); await los(); })); return; }
      W.toast('Prüft das Programm …', 8000); const r = await tat('auftrag', { ordner: p.weg, material: p.material, bits: Object.fromEntries(p.bits.map(b => [b.t, id(b)])) }); if (r && r.mappe) { W.toast('Auftrag ist angelegt'); await einSchritt(() => s.zu()); await mappe(r.mappe); }
    };
    fuss(s, l, p.mappe ? ['da', p.mappe] : nein ? ['werkbank'] : ['auftrag'], () => [nein && !p.mappe ? leise('hammer', 'Zur Werkbank', e => window.VibeProjekt.werkbank(e.currentTarget, p.weg.split('/')[1])) : p.mappe ? gross('arrow-right', 'Zum Auftrag', () => mappe(p.mappe)) : gross('fraese', 'An die Fräse', los)]);
    return l && l.stopp ? 4000 : 0;
  }

  const knopfreihe = (...k) => { const r = el('div', 'wk-reihe'); r.append(...k); r.classList.toggle('lang', k.some(b => b.textContent.length > 12)); return r; };          // (Ja and Nein share a line, longer answers stand below each other where they do not fit)
  // ---- what has to be put right before starting, in the order it is done, each with the one thing that mends it (werkstatt_stifte.py): a pin that stands out too far, as long as no board lies there; then what has
  // moved with the sacrificial board. One card: two yellow boxes below each other said the same thing twice as loud
  function vorher(s, [y, x], id) {
    const c = W.karte('fj-vor', W.kopf('triangle-alert', 'Vor dem Start')); let erste = true; const punkt = (titel, text, ...k) => { const z = el('div', 'fj-vp'), l = k.filter(Boolean); z.append(el('b', '', titel)); if (text) z.append(el('p', '', text)); if (l.length) z.append(knopfreihe(...l)); c.append(z); };
    const knopf = (icon, text, fn) => { const b = erste ? gross(icon, text, fn) : leise(icon, text, fn); erste = false; return b; };
    if (y && !(x && x.was === 'messen')) punkt(y.titel, y.text, y.job && knopf('arrow-right', y.job.name, () => (y.job.erst ? mappe(y.job.mappe) : job(y.job.mappe, y.job.datei))));
    if (x && x.lauf && x.lauf.z === 'laeuft') { const z = el('div', 'fj-vp'), l = el('div', 'fj-vl'); l.append(dreht(), el('span', '', x.lauf.schritt)); z.append(l); c.append(z); }
    else if (x && x.was === 'frage') { const lag = (wort, text) => gross('', text, async () => { if (await W.tu('stifte', 'lag', { mappe: id, datei: x.frage.datei, wort })) await lade(s); }); punkt(x.titel, x.text, ...x.frage.antworten.map(a => lag(...a))); }
    else if (x) punkt(x.titel, x.lauf && x.lauf.fehler ? x.lauf.fehler : x.rechnet ? 'Sucht den kürzesten Weg …' : x.text, !x.rechnet && x.was === 'anpassen' && knopf('check', 'Auftrag anpassen', async () => { if (await W.tu('stifte', 'anpassen', { mappe: id })) await lade(s); }), x.platte && window.VibeOpfer && (x.was === 'messen' ? gross : leise)(x.was === 'messen' ? 'crosshair' : 'ruler', x.was === 'messen' ? 'Lage messen' : 'Lage prüfen', () => window.VibeOpfer.stueck(x.platte, { auf: id, lage: true })));
    return c;
  }

  // ================================================================ a piece
  const JZ = { fertig: ['circle-check', 'gut'], laeuft: ['play', 'an'], offen: ['circle', ''], kommt: ['hourglass', ''], schlecht: ['circle-alert', 'warn'], aus: ['skip-forward', ''], unklar: ['circle-help', 'warn'] };
  function malMappe(s, d) {
    const m = d.mappe, l = d.lauf, n = m.naechster, id = m.id, lief = s.passt; s.mid = id; s.name.textContent = m.titel;
    s.passt = !!(m.stifte && m.stifte.lauf && m.stifte.lauf.z === 'laeuft'); if (lief && !s.passt && !(m.stifte && m.stifte.lauf)) W.toast('Der Auftrag ist angepasst', 4000);          // (the card is simply gone then: say that it worked)
    const ids = m.ids || [id], dran = j => n && n.datei === j.datei && (n.mappe || id) === (j.mappe || id), sch = j => ({ mappe: j.mappe || id, datei: j.datei, klein: 'ergebnis_' + j.datei.slice(0, -3) + '_schraeg.png', v: j.bv || m.bv });          // (ids: what went on with this piece is part of it: re-lasered, turned over)
    zeig(s.leib,
      m.schau ? teil(s, 'bild', m.schau, x => schaubild(x, 'fj-bild', true)) : null,
      teil(s, 'stand', [m.fertig, m.gesamt, m.rest, m.aus, m.min, m.material, m.fassung], () => { const k = el('div', 'fj-stand'), r = el('div', 'wk-rest'); r.append(el('b', '', m.rest ? 'noch ' + W.dauer(m.min) : 'Alles fertig'), el('span', '', m.fertig + ' von ' + m.gesamt + (m.aus ? ', ' + m.aus + ' ausgelassen' : ''))); k.append(W.balken(100 * m.fertig / (m.gesamt - (m.aus || 0) || 1)), r); if (m.material) k.append(el('p', 'wk-hin', m.material)); if (m.fassung && m.fassung.wann) k.append(fassungsknopf(id, m.fassung)); return k; }),
      !m.privat && window.VibeZeit && m.jobs.filter(j => /\.nc$/i.test(j.datei) && !j.aus).length > 1 ? teil(s, 'stueck', id, () => { const r = el('div', 'wk-reihe'); r.append(stueckknopf(id)); return r; }) : null,
      m.brettfrage ? teil(s, 'brett', m.brettfrage, f => brettkarte(s, f)) : null,
      m.stifte || m.stiftlang ? teil(s, 'vorher', [m.stiftlang, m.stifte], x => vorher(s, x, id)) : null,
      m.woanders && !m.verlegt ? teil(s, 'woanders', 1, () => hinweis('move', 'Das Teil liegt jetzt an einer anderen Stelle im Brett. Es geht bei 01 wieder los.')) : null,
      m.eingang ? teil(s, 'eingang', m.eingang, e => (e.z === 'prueft' ? hinweis(dreht(), 'Wird gerade durchgesehen') : hinweis('triangle-alert', 'Noch nicht startklar. ' + e.text + (e.n > 1 ? ' Und ' + (e.n - 1) + ' weiteres.' : ''), true))) : null,
      m.brettrest && window.VibeRest ? teil(s, 'brettrest', m.brettrest, r => window.VibeRest.karte(r, id, () => lade(s))) : null,
      m.aufbau && window.VibeAufbau ? teil(s, 'aufbau', m.aufbau, a => window.VibeAufbau.karte(a, id)) : null,
      teil(s, 'jobs', [m.jobs, n && [n.mappe, n.datei], m.privat, m.bv], () => {
        const k = el('div', 'wk-liste fj-jobs'); let w = ''; m.jobs.forEach(j => {
          if ((j.weiter || '') !== w) { w = j.weiter || ''; if (w && !m.jobs.every(q => q.weiter !== w || q.voll.toLowerCase().includes(w.toLowerCase()))) k.append(el('p', 'fj-weiter', w)); }
          const [i, c] = JZ[j.unklar ? 'unklar' : j.aus ? 'aus' : j.wartet ? 'kommt' : j.z] || JZ.offen, kl = [], z = el('div', 'wk-jobz' + (dran(j) ? ' dran' : ''));
          if (j.wz) kl.push(wz(j.wz)); else if (j.laser) kl.push(el('span', '', 'Laser')); else if (j.hand) kl.push(el('span', '', 'Von Hand')); if (j.min) kl.push(el('span', '', W.dauer(j.min)));
          if (!j.hand && !j.grund && !j.wartet && !j.hoch && STUFE[j.stufe]) kl.push(el('span', '', (j.laser && j.stufe === 'gelaufen' ? 'Gelasert' : STUFE[j.stufe]) + (j.stufe === 'gelaufen' && j.zahl > 1 ? ' ' + j.zahl + '×' : '') + (j.um ? ' · ' + j.um : '')));
          if (j.aus && !j.grund) kl.push(el('span', '', 'Ausgelassen')); else if (j.grund) kl.push(el('span', j.warnt || j.unklar ? 'warn' : '', j.grund)); if (j.hoch) kl.push(el('span', j.hoch.z === 'fehler' ? 'warn' : '', j.hoch.text + (j.hoch.prozent != null ? ' ' + j.hoch.prozent + ' %' : '') + (j.hoch.rest_min ? ', noch ' + W.dauer(j.hoch.rest_min) : ''))); if (j.hoch && j.hoch.z === 'laedt') kl.push(W.balken(j.hoch.prozent || 0));
          z.append(W.zeile(bild(i, 'wk-jz ' + c), j.voll, kl, null, () => job(j.mappe || id, j.datei))); if (!m.privat && /\.nc$/i.test(j.datei) && j.z !== 'kommt') z.append(schaubild(sch(j), 'wk-schau')); k.append(z);
        }); return k;
      }),
      teil(s, 'mehr', [m.offen.length, m.pdf, m.alt, n ? n.z === 'laeuft' : 0, m.gefilmt, m.nochmal, m.gleich, m.zurueck, !m.rest, !m.fertig, d.projekt], () => dazu(
        ganz(d.projekt),
        m.zurueck && !m.alt ? link('undo-2', 'Alte Stelle', wartend(async () => { W.toast('Prüft die Dateien …', 6000); const x = await tat('fassung', { mappe: id, nr: m.zurueck }); if (x) { W.toast('Es liegt wieder an der alten Stelle', 3500); await mappe(x.mappe || id); } })) : null,
        m.gleich && !m.alt ? link('undo-2', 'Gleiches Brett', wartend(async () => { if (await tat('nochmal', { mappe: id, an: false })) { W.toast('Es geht auf demselben Brett weiter', 2500); await lade(s); } })) : null,
        !m.privat && !m.alt && (m.nochmal || m.fertig) ? link(m.nochmal ? 'undo-2' : 'rotate-ccw', m.nochmal ? 'Doch nicht' : m.rest ? 'Neues Brett' : 'Nochmal', wartend(async () => { if (await tat('nochmal', { mappe: id, an: !m.nochmal })) { W.toast(m.nochmal ? 'Wieder wie vorher' : 'Alles offen, für ein neues Brett', 2500); await lade(s); } })) : null,
        m.gefilmt ? link('video', 'Zeitraffer', () => window.VibeFilm.stueck(id)) : null,
        m.offen.length ? link('upload', 'Nachts laden', wartend(async () => { let x = null; for (const i of m.laden || [id]) { const y = await tat('hoch_alle', { mappe: i }); if (y) x = { neu: ((x && x.neu) || 0) + y.neu }; } if (x) { W.toast(x.neu ? (x.neu === 1 ? 'Eine Datei lädt' : x.neu + ' Dateien laden') + ' ab 23 Uhr' : 'Alles liegt schon auf der Fräse'); lade(s); } })) : null,
        m.pdf ? pdf(id) : null, window.VibeOpfer && !m.privat && !m.alt && m.rest ? link('opferstueck', 'Opferstück', () => window.VibeOpfer.anpassen(id)) : null, m.alt || !n || n.z !== 'laeuft' ? link('archive', m.alt ? 'Zurückholen' : 'Ins Archiv', wartend(async () => { let ja = true; for (const i of ids) ja = await tat('archiv', { mappe: i, an: !m.alt }) && ja; if (ja) { W.toast(m.alt ? 'Wieder da' : 'Im Archiv', 2500); s.zu(); } })) : null)));
    fuss(s, l, n && !m.brettfrage && ![m.stifte, m.stiftlang].some(x => x && (x.sperrt || []).includes(n.datei)) ? [m.schritt.was, n.mappe, n.datei, m.schritt] : null, () => [m.schritt.was === 'bedienen' ? gross('fraese', m.schritt.text, () => bedienen()) : gross(m.schritt.was === 'start' ? 'play' : 'arrow-right', m.schritt.text, () => job(n.mappe || id, n.datei))]);
    return m.stifte && (m.stifte.rechnet || m.stifte.lauf && m.stifte.lauf.z === 'laeuft') ? 1500 : l && l.stopp || m.jobs.some(j => j.hoch && j.hoch.z === 'laedt') ? 3000 : 8000;
  }

  // ================================================================ a job
  function malJob(s, d) {
    const j = d.job, l = d.lauf, id = { mappe: j.mappe, datei: j.datei }, k = j.karte; s.mid = j.mappe;
    const kopf = teil(s, 'kopf', [j.titel, j.nr, j.name, j.gesamt, j.min, j.stufe, j.zahl, j.um, j.fassung], () => { const p = el('div', 'fj-kopf'); p.append(schild(j, 'Job ' + j.nr + ' von ' + j.gesamt, j.min ? W.dauer(j.min) : '', j.fassung ? 'Fassung ' + j.fassung.nr : '')); if (!j.tisch) p.append(stufen(j)); return p; });
    // every step of the order, one beside the other: a tap shows it here, in the same place (nothing is stacked up, back leads to where the user came from)
    const reihe = (j.reihe || []).length > 1 ? teil(s, 'reihe', [j.datei, j.reihe], () => { const b = el('div', 'fj-reihe'); j.reihe.forEach(x => { const k = W.taste(x.datei === j.datei ? 'an' : '', { fertig: 'circle-check', laeuft: 'play' }[x.z] || '', x.voll, () => { if (x.datei === s.datei) return; s.datei = x.datei; [...b.children].forEach(q => q.classList.toggle('an', q === k)); lade(s); }); if (x.datei === j.datei) k.setAttribute('aria-current', 'step'); b.append(k); });
      requestAnimationFrame(() => { const a = b.querySelector('.an'); if (a) b.scrollLeft = a.offsetLeft - (b.clientWidth - a.offsetWidth) / 2; }); return b; }) : null;
    s.name.textContent = j.titel;          // (the piece in the bar, the job itself big below it: the bar has one line and would cut its name)
    if (j.tisch) return malTisch(s, j, l, id, kopf, reihe); if (j.kommt) return malKommt(s, j, l, id, kopf, reihe);
    const neu = !!(l && l.stopp), hoch = async () => { await tat('hoch', id); await lade(s); }, nicht = async () => { await tat('hoch_weg', id); await lade(s); };
    zeig(s.leib, kopf, reihe, j.brettfrage ? teil(s, 'brett', j.brettfrage, f => brettkarte(s, f)) : null,
      j.zeit && window.VibeZeit ? zeitkarte(s, j) : j.schau ? teil(s, 'bild', j.schau, x => schaubild(x, 'fj-bild', true)) : null,
      j.sperre ? teil(s, 'sperre', j.sperre, x => { const z = W.zeile(bild('lock'), x.text, x.klein || '', bild('chevron-right'), () => (x.platte ? window.VibeOpfer.stueck(x.platte) : job(j.mappe, x.datei))); z.classList.add('wk-karte', 'fj-stark'); return z; }) : null,
      k.z === 'laedt' || k.z === 'wartet' || k.z === 'fehler' || k.z === 'angehalten' ? teil(s, 'laden', k, x => ladestand(x, nicht)) : null,
      teil(s, 'vorher', [j.vorher, j.aufbau, j.stand, j.lagebild], () => { const c = W.karte('', W.kopf('hand', 'Vorher')); if (j.lagebild && window.VibeLagebild) c.append(window.VibeLagebild.karte(j.lagebild)); else if (j.aufbau) { const src = '/werkstatt/bild?was=aufbau' + weg({ mappe: j.mappe, name: j.aufbau, v: j.stand }), b = W.taste('fj-aufbau', '', '', () => weit(src, 'Aufbau'), 'Aufbau groß ansehen'), i = el('img'); i.alt = 'So liegt das Werkstück'; i.src = src; i.onerror = () => b.remove(); b.append(i); c.append(b); } c.append(punkte(j.vorher, 'v|' + j.mappe + '|' + j.datei)); return c; }),
      teil(s, 'leg', j.leg, () => W.karte('', W.kopf('wrench', 'Bereitlegen'), punkte(j.leg, 'b|' + j.mappe + '|' + j.datei))),
      j.danach ? teil(s, 'danach', j.danach, t => W.karte('', W.kopf('arrow-right', 'Danach'), el('p', '', t))) : null,
      j.schritte.length ? falt(s, 'schritte', 'Schritte', teil(s, 'schritte', j.schritte, x => bloecke(x, j.mappe))) : null,
      notiz(s, id),
      teil(s, 'mehr', [j.pdf, j.gefilmt, j.fassung, d.projekt, j.aus, j.z], () => dazu(ganz(d.projekt), j.fassung && j.fassung.nr > 1 ? fassungsknopf(j.mappe, j.fassung, true) : null, window.VibeStimme && (j.schritte.length || (j.leg || []).length) ? VibeStimme.knopf(() => [j.voll || j.name, (j.leg || []).length ? 'Bereitlegen: ' + j.leg.map(p => p.t).join(', ') : '', ...j.schritte.filter(x => x.a !== 'bild').map(x => (x.n ? x.n + '. ' : '') + x.t)].filter(Boolean).join('\n'), 'fj-link', true) : null, j.pdf ? pdf(j.mappe) : null, j.gefilmt ? link('video', 'Zeitraffer', () => window.VibeFilm.stueck(j.mappe)) : null, j.aus || !/^(laeuft|fertig)$/.test(j.z) ? link(j.aus ? 'undo-2' : 'skip-forward', j.aus ? 'Doch fräsen' : 'Auslassen', wartend(async () => { if (await tat('auslassen', { ...id, an: !j.aus })) { W.toast(j.aus ? 'Steht wieder an' : 'Wird ausgelassen', 2500); await lade(s); } })) : null, link('share-2', 'Datei', () => datei(j)))));
    // the big button: this job when it is the one that comes, else the way to that one. What else can be done with this one is quiet, and says which one it is
    const zwei = String(j.nr).padStart(2, '0'), kommt = (k.z === 'laedt' || k.z === 'wartet' && !k.nachts) && !(j.weiter && !j.dran);
    fuss(s, l, (j.brettfrage || kommt) && j.z !== 'laeuft' ? null : [j.z === 'laeuft' ? 'bedienen' : 'job', j.z, k.z, k.nachts, j.sperre ? [j.sperre.platte, j.sperre.tun] : 0, neu, j.weiter, j.dran], () => {
      if (j.z === 'laeuft') return [gross('fraese', j.voll + ' live', () => bedienen())];
      const r = j.weiter && !j.dran ? [weiterknopf(j.weiter)] : [], c = j.dran ? '' : 'leise';
      if (j.sperre && j.sperre.platte) return j.sperre.tun && !r.length ? [gross('scan-line', j.sperre.tun, () => window.VibeOpfer.stueck(j.sperre.platte))] : r;          // (its file is about to be reckoned anew: nothing to load, nothing to start)
      if (k.z === 'laedt' || k.z === 'wartet') { if (k.nachts) r.push(gross('upload', 'Jetzt laden', hoch, c)); }
      else if (k.z === 'fehlt') r.push(gross('upload', 'Hochladen', hoch, c)); else if (k.z === 'fehler' || k.z === 'angehalten') r.push(gross('refresh-cw', 'Nochmal laden', hoch, c));
      else if (!neu && !j.sperre) r.push(gross(j.z === 'fertig' ? 'rotate-cw' : 'play', j.dran ? j.voll + ' starten' : zwei + (j.z === 'fertig' ? ' nochmal' : ' starten'), () => seite('start', { mid: j.mappe, datei: j.datei, w: {}, frage: null }), c));
      return r;
    });
    return k.z === 'laedt' ? 2500 : neu ? 3000 : 8000;
  }
  function ladestand(k, nicht) {          // how far the file is on its way to the mill's card. It comes by itself: the way to stop it is the small x, not the only button of the page
    if (k.z === 'fehler' || k.z === 'angehalten') return hinweis('triangle-alert', k.text, true);
    const c = W.karte(''), r = el('div', 'wk-rest'); r.append(el('b', '', k.text + (k.prozent != null ? ' ' + k.prozent + ' %' : '')), el('span', '', k.rest_min ? 'noch ' + W.dauer(k.rest_min) : k.min ? W.dauer(k.min) : '')); if (k.z === 'laedt') c.append(W.balken(k.prozent)); r.classList.add('fj-lade'); r.append(W.taste('fj-lx', 'x', '', nicht, k.z === 'laedt' ? 'Anhalten' : 'Nicht laden')); c.append(r); return c;
  }
  const notiz = (s, id) => (window.VibeSagen ? falt(s, 'notiz', 'Notiz', teil(s, 'notiz', id, () => window.VibeSagen({ platz: 'Was soll Claude wissen?', bilder: false, senden: async ({ text }) => { const d = await tat('notiz', { ...id, text }); if (!d) throw Error('Nicht angekommen. Sende es nochmal.'); W.toast('Notiz ' + d.notiz + ' ist angekommen'); } }).el)) : null);

  function malTisch(s, j, l, id, kopf, reihe) {          // work by hand between the jobs: turning over, glue, epoxy
    const t = j.tisch, e = t.erledigt, setz = (a, m) => async () => { await tat('tisch', { ...id, aktion: a, ...m }); await lade(s); }, fest = e && !e.fest;
    zeig(s.leib, kopf, reihe,
      t.messen ? teil(s, 'messen', t.messen, m => hinweis(m.ok ? 'circle-check' : 'crosshair', m.text || 'Der 3D-Taster misst die Türme nach', !m.ok)) : null,
      t.uhr ? teil(s, 'uhr', t.uhr, x => W.karte('ts-uk', window.VibeTisch.uhr(x))) : fest ? teil(s, 'fest', e, x => hinweis('hourglass', 'Härtet bis ' + x.ab, true)) : e && !t.messen ? teil(s, 'fertig', e, x => hinweis('circle-check', 'Erledigt ' + x.wann)) : null,
      teil(s, 'wo', [t.ort, t.abnehmen, t.parallel, t.topf_min, t.haerten_h, t.mischung], () => { const g = el('div', 'wk-werte'); [['Wo', t.ort], ['Brett', t.abnehmen ? 'abnehmen' : 'bleibt liegen'], t.mischung && !t.mix ? ['Mischung', t.mischung + ' nach ' + t.nach] : null, t.topf_min ? ['Verarbeiten', t.topf_min + ' min'] : null, t.haerten_h ? ['Härtet', t.haerten_h + ' h'] : null].filter(Boolean).forEach(([n, x]) => { const p = el('span'); p.append(el('small', '', n), el('b', '', x)); g.append(p); }); return g; }),
      t.mix && !e ? teil(s, 'mix', [t.mix, t.farben, t.material], () => window.VibeTisch.mischkarte(t)) : null,
      window.VibeTisch.uebrig(t).length ? teil(s, 'material', window.VibeTisch.uebrig(t), x => W.karte('', W.kopf('flask-conical', 'Bereitlegen'), punkte(x.map(p => ({ i: 'package', t: [p.menge, p.t].filter(Boolean).join(' '), k: p.k })), 'b|' + j.mappe + '|' + j.datei))) : null,
      t.schritte.length ? teil(s, 'schritte', t.schritte, x => W.karte('', W.kopf('list-ordered', 'Schritte'), bloecke(x, j.mappe))) : null,
      t.film ? teil(s, 'film', [t.film, t.ident], () => window.VibeTisch.film({ ident: t.ident, film: t.film, titel: j.name }, () => lade(s))) : null,
      t.haerten_h && t.art === 'giessen' && !(e && e.fest) && window.VibeHarz && VIBE.drucker === 'X2D' ? teil(s, 'harz', 1, () => dazu(link('3d-druck', 'Im Drucker aushärten', () => window.VibeHarz.auf(j.mappe)))) : null, notiz(s, id));
    fuss(s, l, ['tisch', e, t.messen, j.weiter], () => (t.messen ? [t.messen.ok && j.weiter ? weiterknopf(j.weiter) : null, gross('crosshair', t.messen.ok ? 'Nochmal messen' : 'Messen', () => tuerme(j.mappe, j.datei), t.messen.ok ? 'leise' : '')]
      : !e ? [gross('check', 'Erledigt', setz('erledigt'))] : [fest ? halten('check', window.VibeTisch.wort(t.wort)[2], setz('fest', { ja: true })) : j.weiter ? weiterknopf(j.weiter) : null, leise('undo-2', 'Doch nicht', setz('zurueck'))]));
    return l && l.stopp ? 3000 : t.film && t.film.an ? 4000 : 10000;
  }

  // ---------------- a job that cannot be computed yet, because an earlier one measures something for it
  function malKommt(s, j, l, id, kopf, reihe) {
    const k = j.kommt, v = k.vorab, rechne = async () => { if (await tat('rechnen', id)) W.toast('Der Rechenserver fängt an', 2500); await lade(s); };
    zeig(s.leib, kopf, reihe,
      teil(s, 'kommt', [k.z, k.text, k.warum, k.nach, k.claude], () => {
        const c = W.karte('', hinweis(k.z === 'rechnet' || k.z === 'laedt' ? dreht() : { fehler: 'triangle-alert', wartet: 'hourglass' }[k.z] || 'calculator', k.text, k.z === 'fehler')); if (k.warum) c.append(el('p', 'wk-hin', k.warum)); if (k.claude) c.append(el('p', 'wk-hin', 'Claude weiß schon Bescheid.'));
        if (k.nach && k.z === 'wartet') c.append(W.zeile(bild('ruler'), k.nach.name, 'Der misst', bild('chevron-right'), () => job(j.mappe, k.nach.datei))); return c;
      }),
      v ? (v.kann ? teil(s, 'vorab', v, x => vorab(s, id, x)) : teil(s, 'vorab', null, () => { const c = W.karte('', W.kopf('calculator', 'Vorab rechnen')); c.append(el('p', 'wk-hin', 'Maße jetzt schon eingeben und rechnen lassen geht nach dem nächsten Update des Fräsdienstes.')); return c; })) : null,
      k.haelt.length ? teil(s, 'haelt', k.haelt, x => W.karte('', W.kopf('list-ordered', 'Wartet darauf'), el('p', 'wk-hin', x.join(', ')))) : null, notiz(s, id));
    fuss(s, l, k.rechnen ? ['kommt', k.nochmal] : null, () => [gross('calculator', k.nochmal ? 'Nochmal rechnen' : 'Jetzt rechnen', rechne)]); return k.z === 'rechnet' || k.z === 'laedt' || (v && v.z === 'laeuft') ? 3000 : 10000;
  }
  // the user types what the earlier job will measure, the server computes ahead. What was typed never mills: vibemill holds the result back until the real
  // measurement agrees, else it computes again (VIBEMILL_AUFTRAG.md); this card only says where that stands
  function vorab(s, id, v) {
    const c = W.karte('fj-vorab', W.kopf('calculator', 'Vorab rechnen')), mm = (x, e) => String(x).replace('.', ',') + ' ' + e, werte = v.masse.filter(m => m.wert != null).map(m => mm(m.wert, m.einheit)).join(', '), tol = v.masse.map(m => (m.toleranz ? '± ' + m.toleranz + ' ' + m.einheit : '')).filter(Boolean).join(', ');
    const form = () => {
      const f = el('form', 'fj-form'), felder = {}; v.masse.forEach(m => {
        const w = el('label', 'fj-mass'), i = el('input'), z = el('span', 'fj-zahl'); i.inputMode = 'decimal'; i.autocomplete = 'off'; i.required = true; i.placeholder = m.min != null && m.max != null ? mm(m.min, '').trim() + ' bis ' + mm(m.max, '').trim() : ''; if (m.wert != null) i.value = String(m.wert).replace('.', ','); felder[m.id] = i;
        z.append(i, el('span', '', m.einheit)); w.append(el('b', '', m.name), z); f.append(w); if (m.wie.length) f.append(bloecke(m.wie.map((t, n) => ({ a: 'li', n: n + 1, t })), id.mappe));
      });
      const b = el('button', 'wk-gross'); b.append(bild('calculator'), el('span', '', 'Rechnen lassen')); f.append(b);
      f.onsubmit = async e => { e.preventDefault(); b.disabled = true; const d = await tat('vorab', { ...id, werte: Object.fromEntries(Object.entries(felder).map(([k, i]) => [k, i.value])) }); b.disabled = false; if (d) { W.toast('Der Rechenserver fängt an', 2500); lade(s); } }; return f;
    }, weg_ = leise('x', 'Verwerfen', async () => { await tat('vorab_weg', id); await lade(s); });
    const reihe = (...b) => { const r = el('div', 'wk-reihe'); r.append(...b); return r; }, aendern = () => { const b = leise('pencil', 'Ändern', () => { b.parentNode.replaceWith(form()); }); return b; };
    if (v.z === 'laeuft') c.append(hinweis(dreht(), 'Wird mit ' + werte + ' gerechnet'), reihe(weg_));
    else if (v.z === 'gerechnet') c.append(hinweis('circle-check', 'Fertig gerechnet mit ' + werte), el('p', 'wk-hin', 'Gilt erst, wenn die Messung passt' + (tol ? ' (' + tol + ')' : '') + '. Sonst wird neu gerechnet.'), reihe(...(v.geht ? [aendern()] : []), weg_));
    else if (v.abgleich) { v.abgleich.werte.forEach(x => c.append(hinweis(v.abgleich.passt ? 'circle-check' : 'refresh-cw', x.name + ': gemessen ' + mm(x.gemessen, x.einheit) + ', eingegeben ' + mm(x.wert, x.einheit)))); c.append(el('p', 'wk-hin', v.abgleich.passt ? 'Passt, der gerechnete Job gilt.' : 'Passt nicht, wird mit der Messung neu gerechnet.')); }
    else { if (v.z === 'fehler') c.append(hinweis('triangle-alert', v.text || 'Rechnen ging nicht.', true)); c.append(v.geht ? form() : el('p', 'wk-hin', v.warum || 'Geht gerade nicht.')); }
    return c;
  }

  // ================================================================ the start: one question at a time
  const HILFE = { rechnen: async (s, h) => { if (await tat('rechnen', { mappe: s.mid, datei: h.datei, neu: 1 })) W.toast('Der Rechenserver fängt an', 3000); }, bedienen: () => bedienen(), verbinden: () => tat('verbinden'), job: (s, h) => (h.erst ? mappe(h.mappe) : job(h.mappe || s.mid, h.datei)), vibemill: (s, h) => drueben(h.hash), fahren: () => fahren(), antwort: (s, h) => { h.weg.forEach(k => delete s.w[k]); },
    // (the pins stand beside this order's holes: mended right here, werkstatt_stifte.py. It takes a minute, the page says how far it is, and then the job is ready. Before, the user was led away to the order and had to find the way back)
    platte: (s, h) => window.VibeOpfer.stueck(h.id), anpassen: s => W.tu('stifte', 'anpassen', { mappe: s.mid, job: s.datei }), lage: (s, h) => window.VibeOpfer.stueck(h.platte, { auf: s.mid, lage: true, bleibt: true }), lag: (s, h) => W.tu('stifte', 'lag', { mappe: s.mid, job: s.datei, datei: h.frage, wort: h.wort }), heim: (s, h) => W.tu('fahren', 'heim', h && h.suchen ? { ja: true, suchen: true } : { ja: true }), einschalten: async () => { if (await W.tu('geraete', 'an', { id: 'fraese' })) W.toast('Fräse geht an', 2500); } };
  const helfer = (s, h, c) => (h.was === 'heim' ? halten('house', h.text, async () => { await HILFE.heim(s, h); if (oben() === s) await lade(s); }) : gross({ rechnen: 'calculator', einschalten: 'power', verbinden: 'plug', bedienen: 'sliders-horizontal', job: 'arrow-right', vibemill: 'arrow-up-right', fahren: 'move', antwort: 'undo-2', anpassen: 'check', lage: 'ruler', platte: 'scan-line', lag: '' }[h.was], h.text, async () => { await HILFE[h.was](s, h); if (oben() === s) await lade(s); }, c));
  async function nimm(s, x, wert) {          // one answer: where it leads, what it orders at vibemill, what it changes, then the next question
    if (x.geh) { s.frage = null; await job(x.geh.mappe, x.geh.datei); return; } if (x.frage) { s.frage = x.frage; mal(s); return; }
    if (x.tat && !await tat(x.tat, { mappe: s.mid, datei: s.datei, ja: true, ...x.mehr, ...(wert != null ? { wert } : {}) })) { if (x.tat === 'anfang') await lade(s); return; }
    if (s.w) Object.assign(s.w, x.setzt); s.frage = null; await lade(s);
  }
  function frage(s, f) {
    const k = W.karte('fj-frage', el('h2', '', f.titel), ...f.zeilen.map(z => el('p', '', z))), r = el('div', 'wk-wahl'); let i = null;
    if (f.zahl) { const z = el('span', 'fj-zahl'); i = el('input'); i.inputMode = 'decimal'; i.autocomplete = 'off'; i.setAttribute('aria-label', f.titel); i.value = f.zahl.wert != null ? String(f.zahl.wert).replace('.', ',') : ''; z.append(i, el('span', '', f.zahl.einheit)); k.append(z); }
    f.wahl.forEach(x => r.append(wahlknopf(s, x, i ? () => i.value : null))); if (s.frage && f.wahl.every(x => x.tat || x.setzt)) r.append(leise('', 'Zurück', () => { s.frage = null; mal(s); })); k.append(r); return k;
  }
  function malStart(s, d) {
    const p = d.plan, f = s.frage || (p.z === 'frage' ? p.frage : null), w = p.wer; s.name.textContent = 'Starten';
    if (p.z === 'laeuft') { bedienen(); return 0; }
    const wer = teil(s, 'wer', w, () => W.karte('fj-wen', schild(w, w.titel, w.nr + ' von ' + w.gesamt, w.min ? W.dauer(w.min) : '', w.fassung > 1 ? 'Fassung ' + w.fassung : '')));          // (which job this start is for, whatever else stands on the page)
    if (f) { zeig(s.leib, wer, f.id === 'brettneu' ? teil(s, 'brett', f, x => brettkarte(s, x)) : teil(s, 'frage', [f, !!s.frage], () => frage(s, f))); fuss(s, null); return 0; }
    if (p.platz && !s.platz) { s.platz = true; tat('platz', { mappe: s.mid, datei: s.datei }); }          // (something is being loaded: the user's start goes first)
    if (p.z === 'warten') { zeig(s.leib, wer, teil(s, 'warten', [p.text, p.klein], ([t, k]) => { const b = el('div', 'wk-leer'); b.append(dreht(), el('b', '', t)); if (k) b.append(el('p', 'wk-hin', k)); return b; })); fuss(s, null); return 2500; }
    if (p.z === 'sperre') {
      const schnell = p.gruende.some(g => g.hilfe.some(h => /^(einschalten|verbinden|bedienen)$/.test(h.was)));
      zeig(s.leib, wer, teil(s, 'sperre', p.gruende, g => { const c = el('div', 'fj-gruende'); g.forEach(x => { const k = W.karte('fj-frage', ...(x.titel ? [el('h2', '', x.titel)] : []), el('p', '', x.text)); if (x.hilfe.length) k.append(knopfreihe(...x.hilfe.map((h, n) => helfer(s, h, h.was !== 'lag' && (n || h.was === 'vibemill' && /^In /.test(h.text)) ? 'leise' : '')))); c.append(k); }); return c; }));          // (two answers to one question look the same)
      fuss(s, null, schnell ? null : ['nochmal'], () => [leise('refresh-cw', 'Nochmal prüfen', () => lade(s))]); return schnell ? 3000 : 0;
    }
    zeig(s.leib, wer,
      teil(s, 'bereit', p.fakten, () => { const k = W.karte('', W.kopf('circle-check', 'Bereit')), g = el('div', 'fj-punkte'); p.fakten.forEach(x => { const z = W.zeile(bild(x.i), x.t, x.k || '', x.frage ? bild('pencil') : null, x.frage ? () => { s.frage = x.frage; mal(s); } : null); g.append(z); }); k.append(g); return k; }),
      p.hinweise.map((h, n) => teil(s, 'hin-' + n, h, t => hinweis('triangle-alert', t, true))),
      p.vorher.length ? teil(s, 'vorher', p.vorher, x => W.karte('', W.kopf('hand', 'Noch prüfen'), punkte(x.map(t => ({ i: 'circle', t })), 's|' + s.mid + '|' + s.datei))) : null,
      p.macht.length ? falt(s, 'macht', 'Was die App einstellt', teil(s, 'macht', p.macht, x => bloecke(x.map(t => ({ a: 'li', t })), s.mid))) : null);
    fuss(s, null, ['start', p.plan], () => [halten('play', w.voll + ' starten', async () => { if (await tat('start', { plan: p.plan, datei: w.datei, ja: true })) await bedienen(); else await lade(s); })]); return 240000;          // (a plan is good for ten minutes. The server starts only the job whose name stands here)
  }

  // ================================================================ the mill now
  const FARBE = { wechsel: 'pause', unterbrochen: 'pause', startet: 'laeuft', misst: 'laeuft', tastet: 'laeuft', arbeitet: 'laeuft', sucht: 'aus', stockt: 'aus', getrennt: 'aus', belegt: 'aus' };
  function braucht(s, b) {          // the mill waits for the user: what to do, and a button to hold when it is done
    const k = W.karte('fj-frage ' + b.art), h = el('div', 'fj-ft'); h.append(b.w ? window.VibeFraeser.punkt(b.w) : bild({ stoerung: 'triangle-alert', pause: 'pause', unterbrochen: 'pause' }[b.art] || 'hand'), el('h2', '', b.titel)); k.append(h); if (b.w) { const t = wz(b.w, { lang: true, wort: true, dose: true }); t.firstChild.remove(); t.classList.add('fj-bit'); k.append(t); } if (b.bei) k.append(el('p', 'wk-hin', 'Bei ' + b.bei)); b.zeilen.forEach(z => k.append(el('p', '', z)));
    if ((b.verlauf || []).length) k.append(W.falt('fj-davor', 'Was davor war', '', () => { const g = el('div', 'fj-davor'); b.verlauf.forEach(([u, t]) => g.append(el('span', '', u), el('span', '', t))); return g; }));
    b.wahl.forEach(x => k.append(halten({ drin: 'check', weiter: 'play', entsperren: 'lock-open', neustart: 'rotate-cw', heim: 'house' }[x.was], x.text, async () => { const d = await tat(x.was, { ...x.mehr, ja: true }); if (d) s.gesagt = [b.id, Date.now()]; await lade(s); }))); return k;
  }
  function neustart(s, n) {          // off, on, coming up: the server does it, here it is only looked at
    const weg_ = async () => { await tat('neustart_weg'); await lade(s); };
    if (n.z === 'fehler') return meldung(s, 'triangle-alert', 'Neustart ging nicht', n.text, halten('rotate-cw', 'Nochmal', async () => { await tat('neustart', { nochmal: true, ja: true }); await lade(s); }), leise('', 'Verstanden', weg_));
    const k = W.karte('fj-frage'), h = el('div', 'fj-ft'), r = el('div', 'wk-reihe'); k.append(h);
    if (n.z === 'laeuft') { const z = el('div', 'wk-rest'); h.append(dreht(), el('h2', '', 'Fräse startet neu')); z.append(el('b', '', 'noch etwa ' + n.rest + ' s')); k.append(el('p', '', n.text), W.balken(n.prozent), z); return k; }
    h.append(bild('circle-check'), el('h2', '', 'Wieder bereit')); r.append(...[n.weiter ? weiterknopf(n.weiter, () => tat('neustart_weg')) : null, leise('', 'Verstanden', weg_)].filter(Boolean)); k.append(el('p', '', 'Sie steht zu Hause.'), r); return k;
  }
  function lage(s, l) {
    const j = l.job, k = W.karte('wk-jetzt z-' + (FARBE[l.z] || l.z)), h = el('div', 'wk-lagez'), st = s.stueck || {}; h.append(el('i', 'wk-punkt'), el('b', '', l.z === 'fertig' && j && !st.rest ? 'Alles fertig' : l.z === 'fertig' && j && j.nr ? 'Job ' + j.nr + ' ist fertig' : l.text), el('small', 'wk-puls')); k.append(h);
    if (l.z === 'fertig' && st.z === 'fertig') h.append(W.taste('wk-x', 'x', '', async e => { e.currentTarget.disabled = true; await W.tu('fraese', 'gesehen'); for (const id of s.neues || []) await W.tu('meldungen', 'weg', { id }); W.lade(); }, 'Erledigt'));
    if (j) { const w = el('button', 'fj-wer'), t = schild({ nr: j.nr, name: j.wort || j.name }, j.titel, j.nr ? j.nr + ' von ' + j.gesamt : ''); w.type = 'button'; w.onclick = () => job(j.mappe, j.datei); if (j.schau && !(j.zeit && window.VibeZeit)) w.append(window.VibeKlein(j.schau)); w.append(t, bild('chevron-right')); k.append(w); const g = l.z === 'fertig' && window.VibeGanz && window.VibeGanz((s.d || {}).projekt, 'wk-gross leise fj-ganz'); if (g) k.append(g); }
    else if (l.tut) { const w = el('div', 'fj-tut'), t = el('span'); t.append(el('h2', '', l.tut.name), ...(l.tut.klein ? [el('small', '', l.tut.klein)] : [])); w.append(bild(l.tut.symbol), t); k.append(w); }          // (what belongs to no job has a name of its own: werkstatt_tut.py)
    else if (l.start && l.start.z === 'startet') k.append(el('h2', '', l.start.name));
    if (l.prozent != null) {          // (one stretch per tool, as long as it takes)
      const b = el('div', 'fj-teile'), ges = l.teile.reduce((a, t) => a + t.min, 0) || 1; let vor = 0; (l.teile.length ? l.teile : [{ min: 1 }]).forEach(t => { const x = el('span'), i = el('i'); x.style.flexGrow = t.min; i.style.width = Math.max(0, Math.min(100, l.teile.length ? 100 * (l.prozent / 100 * ges - vor) / t.min : l.prozent)) + '%'; vor += t.min; x.append(i); b.append(x); }); k.append(b);
      const r = el('div', 'wk-rest'); if (l.z === 'stoerung' || l.z === 'unterbrochen') r.append(el('b', '', 'Steht bei ' + l.prozent + ' %')); else r.append(el('b', '', l.rest_s != null ? 'noch ' + l.rest_s + ' s' : l.rest_min != null ? 'noch ' + W.dauer(l.rest_min) : l.prozent + ' %'), el('span', '', l.um ? (l.genau ? 'fertig ' : 'etwa ') + l.um : l.prozent + ' %')); k.append(r);
    }
    if (l.messung && l.messung.an && l.messung.prozent != null) k.append(W.balken(l.messung.prozent));
    if (l.dann) { const p = el('p', 'fj-dann' + (l.dann.bald ? ' bald' : '')); p.append(el('span', '', l.dann.min < 1 ? 'Gleich' : 'In ' + W.dauer(l.dann.min)), wz(l.dann.w, { wort: true })); if (l.dann.zange) p.append(el('b', '', 'Spannzange ' + l.dann.zange)); k.append(p); }
    return k;
  }
  function meldung(s, icon, titel, text, ...tasten) { const k = W.karte('fj-frage stoerung'), h = el('div', 'fj-ft'), r = el('div', 'wk-reihe'); h.append(bild(icon), el('h2', '', titel)); r.append(...tasten.filter(Boolean)); k.append(h, ...[text].flat().filter(Boolean).map((t, i, l) => el('p', l.length > 1 && !i ? 'fj-bit' : '', t)), r); return k; }          // (two texts: the first is the job's name)
  function kameras(s, l, jetzt) {          // the mill's own camera and the iPad, one below the other; null: none of them shows anything
    const kam = s.kam || (s.kam = el('div', 'wk-kameras')), g = []; if (l.kamera) g.push(W.kam('fraese'));
    if (l.zweite) g.push(W.kam('zweite', weg({ mappe: l.zweite.mappe }), jetzt - l.zweite.t)); zeig(kam, ...g); return g.length ? kam : null;
  }
  function malLauf(s, d) {
    const l = d.lauf; s.name.textContent = 'Fräse'; if (!l.da) { zeig(s.leib, teil(s, 'leer', null, () => W.leer('fraese', 'Keine Fräse eingerichtet'))); fuss(s, null); return 0; }
    const j = l.job, x = l.start, m = l.messung, n = l.naechster, kam = kameras(s, l, d.jetzt), fertig = l.z === 'fertig', fern = l.prozent != null && !/^(an|stockt)$/.test(l.verb);
    const gesagt = l.braucht && s.gesagt && s.gesagt[0] === l.braucht.id && Date.now() - s.gesagt[1] < 7000, gelesen = b => async () => { await tat('gelesen', b ? { beginn: b } : {}); await lade(s); };
    // a start that came to nothing: once more, if it was the job that comes; else the button leads to that one
    const wieder = (o, vorher) => (o.nochmal ? gross('rotate-cw', 'Nochmal: ' + o.name, async () => { await vorher(); await seite('start', { mid: o.mappe, datei: o.datei, w: {}, frage: null }); }) : o.weiter ? weiterknopf(o.weiter, vorher) : null);
    zeig(s.leib,
      s.fehler ? teil(s, 'weg', s.fehler, t => hinweis('wifi-off', t.replace(/\.$/, '') + '. Stoppen geht jetzt nur am roten Knopf an der Fräse.', true)) : fern ? teil(s, 'fern', l.verb, v => hinweis('unplug', v === 'belegt' ? 'Ein anderes Programm steuert die Fräse. Pause und Stopp dort oder am roten Knopf.' : 'Gerade keine Verbindung zur Fräse. Stoppen geht nur am roten Knopf.', true)) : null,
      gesagt ? teil(s, 'gesagt', null, () => hinweis(dreht(), 'Die Fräse macht gleich weiter')) : l.braucht ? teil(s, 'braucht', l.braucht, b => braucht(s, b)) : null,
      x && x.z !== 'startet' ? teil(s, 'start', x, () => meldung(s, 'triangle-alert', x.z === 'nein' ? 'Nicht gestartet' : 'Unklar', [x.name, x.text], x.fehlt ? gross('upload', 'Hochladen', async () => { await tat('hoch', { mappe: x.mappe, datei: x.datei, fehlt: true }); await tat('gelesen'); await job(x.mappe, x.datei); }) : x.z !== 'nein' ? null : wieder(x, () => tat('gelesen')), leise('', 'Verstanden', gelesen()))) : null,
      m && !m.an ? teil(s, 'messung', m, () => meldung(s, 'scan-line', 'Messung nicht fertig', [m.name, m.text], wieder(m, () => tat('gelesen', { beginn: m.beginn })), leise('', 'Verstanden', gelesen(m.beginn)))) : null,
      l.neustart ? teil(s, 'neustart', l.neustart, n => neustart(s, n)) : null,
      l.z === 'neustart' ? null : W.puls(teil(s, 'lage', [l.z, l.text, l.verb, s.stueck && [s.stueck.z, s.stueck.rest], j && { ...j, jetzt: 0 }, x && x.z === 'startet' && x.name, l.prozent, l.rest_min, l.rest_s, l.um, l.teile, l.dann, l.tut, m && m.an && m.prozent], () => lage(s, l)), l.verb === 'aus' ? {} : l),
      l.brettfrage ? teil(s, 'brett', l.brettfrage, f => brettkarte(s, f)) : null,
      j && j.zeit && window.VibeZeit && l.verb !== 'aus' ? zeitkarte(s, j) : null,          // (the whole course of this job, and where the mill is in it)
      teil(s, 'weiter', [l.verb === 'aus', l.verb === 'getrennt', fertig && n && !n.warnung ? n : 0, fertig && j ? j.mappe : 0, s.stueck && s.stueck.weiter], () => {
        const b = l.verb === 'aus' ? helfer(s, { was: 'einschalten', text: 'Einschalten' }) : l.verb === 'getrennt' ? helfer(s, { was: 'verbinden', text: 'Wieder verbinden' }) : fertig && n && !n.warnung ? weiterknopf(n) : s.stueck && s.stueck.weiter && fertig ? gross('arrow-right', 'Weiter mit ' + s.stueck.weiter.titel, () => mappe(s.stueck.weiter.mappe)) : fertig && j ? leise('layers', 'Zum Auftrag', () => mappe(j.mappe)) : null; if (!b) return null; const r = el('div', 'wk-reihe'); r.append(b); return r; }),
      l.heim ? teil(s, 'heim', l.heim, h => { const n = h.was === 'neustart', k = W.karte('fj-frage pause'), o = el('div', 'fj-ft'); o.append(bild('house'), el('h2', '', n ? 'Erst neu starten' : 'Erst zum Nullpunkt')); k.append(o, el('p', '', h.text), el('p', '', 'Hände raus: ' + (n ? 'Danach fährt sie von selbst nach Hause.' : 'Sie fährt hoch und nach Hause.')), halten(n ? 'rotate-cw' : 'house', n ? 'Neu starten' : 'Zum Nullpunkt', async () => { await (n ? tat('neustart', { abbruch: true, ja: true }) : HILFE.heim()); await lade(s); })); return k; }) : null,
      l.steckt && !l.stopp && !l.heim ? teil(s, 'steckt', null, () => { const k = hinweis('arrow-up-from-line', 'Das Werkzeug steht noch unten im Werkstück.', true); k.append(leise('', 'Hochfahren', () => fahren())); return k; }) : null,
      fertig && l.danach ? teil(s, 'danach', l.danach, t => W.karte('', W.kopf('hand', 'Jetzt'), el('p', '', t))) : null,
      l.vorschlag ? teil(s, 'vorschlag', l.vorschlag, v => bereit(s, v)) : null,
      d.laden ? teil(s, 'laden', d.laden, x => window.VibeDateien.hoch(x, 'fraese')) : null,
      kam,          // (what is to be done comes before what there is to see)
      n && !(fertig && !n.warnung) ? teil(s, 'naechster', n, () => { const k = W.karte('', W.zeile(bild('list-ordered'), n.name, ['Als Nächstes', n.min ? W.dauer(n.min) : ''].filter(Boolean).join(' · '), bild('chevron-right'), () => job(n.mappe, n.datei))); if (n.warnung) k.append(hinweis('triangle-alert', n.warnung, true)); return k; }) : null,
      l.kette ? teil(s, 'kette', l.kette, k => kette(s, k)) : null,
      l.luecke ? teil(s, 'luecke', l.luecke, t => hinweis('video', t)) : null,
      l.werte.length || l.meldungen.length ? falt(s, 'mehr', 'Einzelheiten',
        l.teile && l.teile.length > 1 ? teil(s, 'teile', l.teile, t => { const g = el('div', 'wk-liste'); t.forEach(p => { const z = W.zeile(bild({ fertig: 'circle-check', an: 'play' }[p.z] || 'circle', 'wk-jz ' + ({ fertig: 'gut', an: 'an' }[p.z] || '')), '', W.dauer(p.min)); z.querySelector('b').replaceWith(wz(p.w, { wort: true })); g.append(z); }); return g; }) : null,
        l.werte.length ? teil(s, 'werte', l.werte, w => { const g = el('div', 'fj-werte'); w.forEach(([a, b]) => g.append(el('span', '', a), el('b', '', b))); return g; }) : null,
        l.meldungen.length ? teil(s, 'meldungen', l.meldungen, t => { const g = el('div', 'fj-text'); t.forEach(y => { const p = el('p', 'fj-li'); p.append(el('i', '', y.t ? new Date(y.t * 1000).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' }) : ''), el('span', '', y.text)); g.append(p); }); return g; }) : null) : null);
    fuss(s, l, null);
    return l.braucht || l.stopp || l.z === 'neustart' ? 1500 : 4000;
  }
  function bereit(s, v) {          // the mill is free: what lies ready on it, or nothing. His x takes it away until there is a new version of it
    const k = W.karte('fj-bereit', W.kopf('list-ordered', 'Liegt bereit', W.taste('wk-klein', 'x', '', async e => { e.currentTarget.disabled = true; await W.tu('fraese', 'spaeter', { mappe: v.mappe }); await lade(s); }, 'Nicht jetzt'))), w = el('button', 'fj-wer'), t = el('span', 'wk-zt'); w.type = 'button'; w.onclick = () => mappe(v.mappe);
    if (v.schau) w.append(window.VibeKlein(v.schau));
    t.append(el('h2', '', v.titel), el('small', '', [v.fertig ? 'noch ' + v.rest + ' von ' + v.gesamt + ' Jobs' : v.gesamt === 1 ? '1 Job' : v.gesamt + ' Jobs', W.dauer(v.min)].join(' · '))); w.append(t, bild('chevron-right')); if (v.brettfrage) return brettkarte(s, v.brettfrage, w); k.append(w, gross('play', v.name + ' starten', () => job(v.mappe, v.datei))); return k;
  }
  function kette(s, k) {          // vibemill starts the next job by itself; ending that never touches the job that runs
    const c = W.karte('', W.kopf('link', 'Startet von selbst')), r = el('div', 'wk-reihe'); c.append(el('p', 'wk-hin', k.glieder.map(g => g.name).join(', '))); if (k.selbst) c.append(el('p', 'wk-hin', 'Den eingesetzten Fräser bestätigt die App dabei selbst.'));
    const b = leise('', 'Kette beenden', () => { b.replaceWith(gross('', 'Ja, beenden', async () => { if (await tat('kette_ende', { ja: true })) W.toast('Danach startet nichts mehr von selbst'); await lade(s); }, 'gefahr'), leise('', 'Nein', () => { s.alt.delete('kette'); mal(s); })); }); r.append(b); c.append(r); return c;
  }

  // ================================================================ moving by hand: a tap is one step. What is safe vibemill decides; what moves far has to be held
  const fahr = (was, mehr) => W.tu('fahren', was, mehr), mm2 = (x, n = 2) => (x == null ? '–' : x.toLocaleString('de-DE', { minimumFractionDigits: n, maximumFractionDigits: n }));
  const merkZahl = (k, sonst) => { try { return +localStorage[k] || sonst; } catch { return sonst; } }, STUFEN = [0.1, 1, 10, 50], GRAD = [0.1, 1, 10, 90];
  function stufen2(l, an, einheit, fn) { const g = el('div', 'wk-stufen fa-stufen'); l.forEach(x => { const b = W.taste(x === an ? 'an' : '', '', String(x).replace('.', ',') + einheit, () => fn(x)); b.setAttribute('aria-pressed', String(x === an)); g.append(b); }); return g; }
  async function fahre(s, was, mehr) {          // one order at a time: the buttons wait for the answer
    if (s.zu_tun) return null; s.zu_tun = true; mal(s); const d = await fahr(was, mehr); s.zu_tun = false; if (d) { s.d = { ...s.d, fahren: d.fahren }; if (d.kurz != null) W.toast('Nur ' + mm2(Math.abs(d.kurz)) + ' mm, weiter geht es nicht', 2500); } if (s === oben()) { mal(s); lade(s); } return d;
  }
  // the dot of the probe. If the mill still takes another bit for the one in it, the user is asked (only then, and only here: not whenever it is moved) -> is it on
  async function punktAn(s, la) {
    if (la.an) return true; if (la.fragt && await W.frage('Ist die Probe drin?', [['ja', 'Ja, sie ist drin']], 'Nein') !== 'ja') return false;
    return !!(await fahre(s, 'laser', la.fragt ? { an: true, drin: true } : { an: true }));
  }
  function kreuz(s, f) {
    const g = el('div', 'fa-feld'), geht = f.bereit && !s.zu_tun, weg = s.mm;
    const t = (platz, icon, text, achse, r) => { const w = achse === 'Z' && r < 0 ? Math.min(weg, 10) : weg, b = W.taste('fa-t fa-' + platz, icon, text, () => fahre(s, 'tippen', { achse, weg: r * w }), text + ', ' + String(w).replace('.', ',') + ' mm'); b.disabled = !geht || (achse !== 'Z' && f.drin); return b; };
    g.append(t('o', 'arrow-up', 'Y+', 'Y', 1), t('l', 'arrow-left', 'X−', 'X', -1), t('r', 'arrow-right', 'X+', 'X', 1), t('u', 'arrow-down', 'Y−', 'Y', -1), t('h', 'arrow-up-from-line', 'Hoch', 'Z', 1), t('t', 'arrow-down-to-line', 'Runter', 'Z', -1)); return g;
  }
  function malFahren(s, d) {
    const f = d.fahren, l = d.lauf; s.name.textContent = 'Joggen'; if (!f.da) { zeig(s.leib, teil(s, 'leer', null, () => W.leer('fraese', 'Keine Fräse eingerichtet'))); fuss(s, null); return 0; }
    const such = f.messen; if (such && such.seit) s.seit = such.seit; if (such) s.such = true; else if (s.messen) { s.messen = false; if (s.such && s.zurueck) { s.zurueck = false; setTimeout(() => s.zu(), 0); } }          // (measured: back to where the user came from)
    const an = /^(an|stockt)$/.test(f.verb), k = f.karte, m = k && k.lauf, sucht = such && s.messen && window.VibeOpfer; s.mm = s.mm || merkZahl('vibeFahrMm', 1); s.grad = s.grad || merkZahl('vibeFahrGrad', 1);
    zeig(s.leib,
      s.fehler ? teil(s, 'weg', null, () => hinweis('wifi-off', 'Keine Verbindung. Stoppen geht jetzt nur am roten Knopf an der Fräse.', true)) : null,
      f.braucht ? teil(s, 'braucht', f.braucht, b => braucht(s, b)) : null,
      W.puls(teil(s, 'lage', [f.bereit, f.warum, f.lage, f.a && f.a.grad, f.drin, f.hilfe], () => {
        const c = W.karte('wk-jetzt z-' + (f.bereit ? 'frei' : f.braucht ? 'stoerung' : an ? 'laeuft' : 'aus')), h = el('div', 'wk-lagez'); h.append(el('i', 'wk-punkt'), el('b', '', f.bereit ? 'Bereit' : f.warum), el('small', 'wk-puls')); c.append(h);
        if (an) { const g = el('div', 'fa-lage'); [['X', f.lage.x], ['Y', f.lage.y], ['Z', f.lage.z], f.a && ['A', f.a.grad]].filter(Boolean).forEach(([n, x]) => { const z = el('span', n === 'Z' && f.drin ? 'warn' : ''); z.append(el('small', '', n), el('b', '', mm2(x, n === 'A' ? 1 : 2) + (n === 'A' && x != null ? '°' : ''))); g.append(z); }); c.append(g); }
        if (f.hilfe) c.append(helfer(s, f.hilfe)); return c;
      }), an ? f : {}),
      m && m.laeuft ? kameras(s, f, f.jetzt) : null,
      f.bereit && f.drin ? teil(s, 'drin', null, () => hinweis('arrow-up-from-line', 'Der Fräser steckt im Werkstück. Erst hoch.', true)) : null,
      f.heim.weiss && !f.braucht ? teil(s, 'weissnicht', f.heim.weiss, t => hinweis('triangle-alert', t, true)) : null,
      f.heim.fehler && !f.braucht ? teil(s, 'heimweg', f.heim.fehler, t => hinweis('triangle-alert', t, true)) : null,
      such && window.VibeOpfer ? window.VibeOpfer.suchen(s, f, { fahre: (was, mehr) => fahre(s, was, mehr), an: () => punktAn(s, f.laser || {}) }) : null,
      an && !f.braucht ? teil(s, 'kreuz', [f.bereit, f.drin, f.probe, !!s.zu_tun, s.mm], () => { const c = W.karte('fa-kreuz', stufen2(STUFEN, s.mm, ' mm', x => { s.mm = x; try { localStorage.vibeFahrMm = x; } catch { /* only for this time */ } mal(s); }), kreuz(s, f)); if (f.probe) c.append(el('p', 'wk-hin', 'Mit der Probe höchstens 2 mm auf einmal nach unten')); return c; }) : null,
      f.heim.sanft ? teil(s, 'anhalten', null, () => gross('circle-stop', 'Anhalten', () => fahr('heim_halt'))) : null,
      an && !f.braucht ? teil(s, 'heim', [f.bereit, f.heim.geht, f.laser, !!s.zu_tun], () => {
        const r = el('div', 'fa-paar'), h = halten('house', 'Zum Nullpunkt', async () => { await fahre(s, 'heim', { ja: true }); }), la = f.laser; h.disabled = !f.heim.geht || !!s.zu_tun; r.append(h);
        const b = leise('crosshair', la.an ? 'Laserpunkt aus' : 'Laserpunkt', async () => { if (la.an) await fahre(s, 'laser', { an: false }); else await punktAn(s, la); }); b.disabled = !la.an && !la.geht && !la.fragt || !!s.zu_tun; if (la.probe && !la.an) b.append(el('small', '', la.fragt ? 'mit der Probe' : 'nur mit Probe')); else if (la.an) b.append(el('small', '', 'geht in ' + la.min + ' min aus')); r.append(b);
        const n = halten('refresh-cw', 'Referenzfahrt', async () => { await fahre(s, 'heim', { ja: true, suchen: true }); }), k = el('div', 'fa-heim'); n.classList.add('leise'); n.disabled = h.disabled; k.append(r, n, el('p', 'wk-hin', 'Referenzfahrt nur, wenn die Lage nicht mehr stimmt')); return k;
      }) : null,
      f.a && !sucht ? teil(s, 'achse', [f.bereit, f.a.gesetzt, !!s.zu_tun, s.grad], () => {
        const g = s.grad, c = W.karte('', W.kopf('rotate-cw', '4. Achse')), r = el('div', 'fa-achse'), zu = !f.bereit || !!s.zu_tun, t = (icon, text, was, mehr) => { const b = W.taste('fa-t', icon, text, () => fahre(s, was, mehr)); b.disabled = zu; return b; };
        r.append(t('rotate-ccw', 'A−', 'tippen', { achse: 'A', weg: -g }), t('rotate-cw', 'A+', 'tippen', { achse: 'A', weg: g }), t('', 'Auf 0°', 'a_auf', { ziel: 0 }), t('', 'Auf 90°', 'a_auf', { ziel: 90 }));
        const n = halten('check', 'Hier ist 0°', async () => { await fahre(s, 'a_null', { ja: true }); }); n.disabled = zu; c.append(stufen2(GRAD, g, '°', x => { s.grad = x; try { localStorage.vibeFahrGrad = x; } catch { /* only for this time */ } mal(s); }), r, n, el('p', 'wk-hin', (f.a.gesetzt ? 'Gesetzt ' + f.a.gesetzt : 'Noch nicht gesetzt') + '. Der Fräser fährt vor dem Drehen ganz hoch.')); return c;
      }) : null,
      !sucht && f.unterlage && (f.unterlage.name || f.unterlage.platte) ? teil(s, 'unter', [f.unterlage, !!s.frage2, an && !f.bereit], () => {
        const u = f.unterlage; if (window.VibeOpfer) return window.VibeOpfer.bett(u); const c = W.karte('', W.kopf('layers', 'Auf dem Bett')), g = el('div', 'wk-stufen fa-stufen'), w = (p, t) => { const b = W.taste(u.platte === p ? 'an' : '', '', t, () => { if (u.platte !== p) { s.frage2 = p ? 'platte' : 'bett'; mal(s); } }); b.setAttribute('aria-pressed', String(u.platte === p)); return b; };
        g.append(w(false, 'Nichts'), w(true, 'Opferplatte')); c.append(g);
        if (s.frage2) { const p = s.frage2 === 'platte', r = el('div', 'wk-reihe'); r.append(gross('check', p ? 'Ja, sie liegt drauf' : 'Ja, es ist leer', async () => { s.frage2 = ''; await fahre(s, 'unterlage', { platte: p, ja: true }); }), leise('', 'Nein', () => { s.frage2 = ''; mal(s); })); c.append(el('p', '', p ? 'Liegt „' + u.name + '“ auf dem Bett?' : 'Ist das schwarze Bett leer?'), el('p', 'wk-hin', 'Danach wird das Brett neu angetastet.'), r); } return c;
      }) : null,
      !sucht && k && f.unterlage && f.unterlage.platte ? teil(s, 'karte', [k, f.bereit], () => woelbung(s, k, f.bereit)) : null);
    const hier = sucht ? window.VibeOpfer.hier(s, f) : null;          // (the hole the dot is on: said right here, above the stop)
    fuss(s, l, an ? ['nothalt', hier, !!s.zu_tun, f.bereit] : null, () => { const n = l && l.stopp ? null : sofort('circle-stop', 'Not-Halt', () => halt('nothalt'), 'gefahr'), b = hier ? gross('check', 'Das ist ' + hier, () => window.VibeOpfer.nimm(s, f, hier)) : null; if (b) b.disabled = !f.bereit || !!s.zu_tun; if (!b || !n) return [b, n]; const r = el('div', 'fj-stapel'); r.append(b, n); return [r]; });
    return m && m.laeuft || !f.bereit && an ? 1000 : an ? 1500 : 4000;
  }
  function messung(s, m, einsetzen, ist, stopp2, ort) {          // a measurement that runs: what the user puts in, how far it is, the way out
    const c = el('div', 'fa-mess'); if (m.wartet) c.append(el('b', '', einsetzen), halten('check', ist, async () => { await fahr('drin', { ...ort, ja: true }); await lade(s); }));
    else { const r = el('div', 'wk-rest'); r.append(el('b', '', m.text || (m.i ? m.i + ' von ' + m.n : 'Misst')), el('span', '', m.i && m.n ? Math.round(100 * m.i / m.n) + ' %' : '')); c.append(W.balken(m.i && m.n ? 100 * m.i / m.n : 0), r); }
    c.append(leise('x', 'Messen abbrechen', async () => { await fahr(stopp2); await lade(s); })); return c;
  }
  const svg = (n, a) => { const e = document.createElementNS('http://www.w3.org/2000/svg', n); Object.entries(a).forEach(([k, v]) => e.setAttribute(k, v)); return e; };
  function woelbung(s, k, bereit) {          // the board's bulge as it was measured: blue lies low, red high
    const c = W.karte('', W.kopf('scan-line', 'Wölbung der Platte')), m = k.lauf;
    if (k.punkte.length) {
      const z = k.punkte.map(p => p[2]), lo = Math.min(...z), hi = Math.max(...z), b = svg('svg', { viewBox: '-22 -22 334 249', class: 'fa-karte', role: 'img', 'aria-label': 'Gemessene Höhen' }), g = svg('g', { transform: 'translate(0,205) scale(1,-1)' }), t = x => (hi - lo < .001 ? .5 : (x - lo) / (hi - lo));
      g.append(svg('rect', { x: -15, y: -15, width: 306, height: 220, rx: 4, class: 'fa-platte' })); k.punkte.forEach(p => { const q = t(p[2]), u = Math.abs(q - .5) * 2; g.append(svg('circle', { cx: p[0], cy: p[1], r: 5.5, fill: 'color-mix(in srgb,' + (q < .5 ? '#2a78d6' : '#d64545') + ' ' + Math.round(20 + 80 * u) + '%,#b9b6ae)' })); }); b.append(g); c.append(b);
      const r = el('div', 'fa-legende'); [['tief', lo, '#2a78d6'], ['hoch', hi, '#d64545']].forEach(([n, x, f]) => { const e = el('span'), i = el('i'); i.style.background = f; e.append(i, el('span', '', n + ' ' + mm2(x) + ' mm')); r.append(e); }); c.append(r, el('p', 'wk-hin' + (k.gueltig ? '' : ' warn'), k.gueltig ? 'Gemessen ' + k.wann : 'Gilt nicht mehr, gemessen ' + k.wann));
    } else if (!m || !m.laeuft) c.append(el('p', 'wk-hin', 'Noch nicht gemessen'));
    if (m && m.fehler) c.append(hinweis('triangle-alert', m.fehler, true));
    if (m && m.laeuft) c.append(messung(s, m, 'Setz die Probe ein', 'Probe ist drin', 'karte_stopp', {}));
    else { const b = halten('scan-line', k.punkte.length ? 'Neu messen' : 'Messen', async () => { await fahre(s, 'karte', { ja: true }); }); b.disabled = !bereit; c.append(b, el('p', 'wk-hin', 'Nimm das Brett vorher herunter. ' + (k.n ? k.n + ' Punkte, etwa ' + (k.min || 1) + ' min' : ''))); } return c;
  }

  // ---------------- a board that was turned over: the 3D probe finds it again by its towers
  function malTuerme(s, d) {
    const t = d.turm, f = d.fahren, m = t.lauf, e = t.ergebnis; s.name.textContent = t.name; const zeichen = x => (x == null ? '–' : (x >= 0 ? '+' : '−') + mm2(Math.abs(x)));
    zeig(s.leib,
      e ? teil(s, 'erg', e, () => {
        const c = W.karte('', hinweis(e.ok ? 'circle-check' : 'triangle-alert', e.ok ? (e.referenz ? 'Referenz gemerkt' : 'Versatz X ' + zeichen(e.dx) + ' · Y ' + zeichen(e.dy) + ' mm') : e.grund || 'Nicht übernommen', !e.ok));
        if (e.tuerme.length) { const g = el('div', 'fj-werte'); e.tuerme.forEach(([x, y], i) => g.append(el('span', '', 'Turm ' + (i + 1)), el('b', '', 'X ' + zeichen(x) + ' · Y ' + zeichen(y)))); g.append(el('span', '', 'Gedreht'), el('b', '', mm2(e.grad, 2) + '°'), el('span', '', 'Rest'), el('b', '', mm2(e.rest, 3) + ' mm')); c.append(g); }
        if (e.hinweis) c.append(el('p', 'wk-hin warn', e.hinweis)); c.append(el('p', 'wk-hin', 'Gemessen ' + e.wann)); return c;
      }) : !m ? teil(s, 'nie', null, () => hinweis('crosshair', 'Der 3D-Taster tastet jeden Turm an. Danach passen die nächsten Jobs genau.')) : null,
      t.geladen.map((x, i) => teil(s, 'lad' + i, x, y => hinweis('triangle-alert', y, true))),
      m && m.fehler ? teil(s, 'schlecht', m.fehler, x => hinweis('triangle-alert', x, true)) : null, m && m.laeuft ? teil(s, 'misst', m, () => W.karte('', messung(s, m, 'Setz den 3D-Taster ein, die Kugel muss frei zu sehen sein', 'Taster ist drin', 'tuerme_stopp', { mappe: t.mappe, datei: t.datei }))) : null,
      !(m && m.laeuft) && !f.bereit ? teil(s, 'grund', [f.warum, f.hilfe], () => { const c = W.karte('', el('p', '', f.warum)); if (f.hilfe) c.append(helfer(s, f.hilfe)); return c; }) : null, !(m && m.laeuft) ? t.probleme.map((x, i) => teil(s, 'p' + i, x, y => hinweis('triangle-alert', y, true))) : null);
    const ort = { mappe: t.mappe, datei: t.datei, ja: true }, los = (text, c) => { const b = halten('crosshair', text, async () => { await fahre(s, 'tuerme', ort); }); b.disabled = !f.bereit || !!t.probleme.length; if (c) b.classList.add(c); return b; };
    fuss(s, d.lauf, m && m.laeuft ? ['misst'] : ['tuerme', !!(e && e.ok), t.erledigt, f.bereit, t.probleme.length, t.weiter, !!s.ohne], () => (m && m.laeuft ? [sofort('circle-stop', 'Not-Halt', () => halt('nothalt'), 'gefahr')]
      : e && e.ok && t.weiter ? [weiterknopf(t.weiter), los('Nochmal', 'leise')]
        : s.ohne ? [gross('', 'Ja, ohne Korrektur', async () => { s.ohne = false; if (await fahr('ohne', ort) && t.weiter) await job(t.weiter.mappe, t.weiter.datei); else await lade(s); }, 'gefahr'), leise('', 'Nein', () => { s.ohne = false; mal(s); })] : [los('Türme antasten'), e && !e.ok ? leise('', 'Ohne Korrektur', () => { s.ohne = true; mal(s); }) : null]), s.ohne ? 'Die nächsten Jobs starten dann an der alten Ecke' : '');
    return m && m.laeuft ? 1000 : 3000;
  }

  // ================================================================ what has been learned: vibemill's rules, by what they are about; a new one said or typed goes to whoever keeps them
  function malRegeln(s, d) {
    const l = d.regeln; s.name.textContent = 'Regeln'; const box = teil(s, 'box', null, () => el('div', 'fa-regeln')), zeile = r => { const t = el('details', 'fa-regel'), k = el('summary'); k.append(el('b', '', r.t)); t.append(k, el('p', '', r.x)); if (r.q) t.append(el('p', 'wk-hin', r.q)); return t; };
    const male = q => { const w = q.toLowerCase().split(/\s+/).filter(Boolean), da = l.map(g => ({ ...g, l: g.l.filter(r => w.every(x => (r.t + ' ' + r.x).toLowerCase().includes(x))) })).filter(g => g.l.length); box.replaceChildren(...(w.length ? da.flatMap(g => g.l).slice(0, 60).map(zeile) : da.map(g => W.falt('regel-' + g.id, g.t, String(g.l.length), () => { const b = el('div', 'fa-regeln'); b.append(...g.l.map(zeile)); return b; })))); if (!da.length) box.append(W.leer('search', 'Nichts gefunden')); };
    zeig(s.leib,
      window.VibeSagen ? teil(s, 'neu', null, () => W.karte('', W.kopf('bot', 'Etwas gelernt?'), window.VibeSagen({ platz: 'Was ist Dir aufgefallen, wobei?', bilder: false, senden: async ({ text }) => { const x = await fahr('gelernt', { text }); if (!x) throw Error('Nicht angekommen. Sende es nochmal.'); W.toast('Notiert', 2500); } }).el)) : null,
      teil(s, 'such', null, () => { const f = el('label', 'fa-such'), i = el('input'); i.type = 'search'; i.placeholder = 'Suchen'; i.setAttribute('aria-label', 'Regeln durchsuchen'); i.oninput = () => male(i.value); f.append(bild('search'), i); return f; }), box);
    if (!box.firstChild) male(''); fuss(s, null); return 0;
  }

  // ================================================================
  const ART = {
    mappe: { stand: 'fraesmappe', frag: s => weg({ mappe: s.mid }), mal: malMappe },
    fassung: { stand: 'fraesfassung', name: 'Fassung', frag: s => weg({ mappe: s.mid, nr: s.nr }), mal: malFassung },
    programm: { stand: 'fraesprogramm', name: 'Programm', frag: s => weg({ ordner: s.ordner }), mal: malProgramm },
    job: { stand: 'fraesjob', frag: s => weg({ mappe: s.mid, datei: s.datei }), mal: malJob },
    start: { stand: 'fraesplan', name: 'Starten', frag: s => weg({ mappe: s.mid, datei: s.datei, wahl: JSON.stringify(s.w) }), mal: malStart },
    lauf: { stand: 'fraeslauf', name: 'Fräse', frag: () => '', mal: malLauf },
    fahren: { stand: 'fraesfahren', name: 'Joggen', frag: s => (s.messen ? weg({ messen: s.seit || (s.neu ? 'neu' : '') }) : ''), mal: malFahren },
    regeln: { stand: 'fraesregeln', name: 'Regeln', frag: () => '', mal: malRegeln },
    tuerme: { stand: 'fraestuerme', name: 'Türme antasten', frag: s => weg({ mappe: s.mid, datei: s.datei }), mal: malTuerme },
  };
  const auf = (art, was) => { W = window.VibeWerkstatt; return seite(art, was); };
  const BAU = { ART, auf, teil, zeig, falt, fuss, gross, leise, link, dazu, halten, hinweis, dreht, bloecke, messung, helfer, kameras, einSchritt, svg, weg, mal, lade, oben, mm2 };          // (for a page in a file of its own: vibe-opferstueck.js)
  const mappe = mid => auf('mappe', { mid }), job = (mid, datei) => (datei ? auf('job', { mid, datei }) : mappe(mid)), zu = () => nacheinander(() => bis(null)), bedienen = async () => { W = window.VibeWerkstatt; await zu(); W.geh('fraese'); }, fahren = w => auf('fahren', { zu_tun: false, frage2: '', messen: false, neu: false, seit: '', such: false, zurueck: false, loch: '', karte2: false, ...w }), tuerme = (mid, datei) => auf('tuerme', { mid, datei, zu_tun: false, ohne: false });
  // the mill's own tab shows the running job itself, so a separate operate button would be redundant: the same as a page
  // here, only that it lies in the tab, and its stop under it
  let TAB = null;
  function hier(stueck) {
    W = window.VibeWerkstatt; if (!TAB) { TAB = { art: 'lauf', tab: true, l: document.body, name: el('b'), netz: el('p', 'fj-netz'), leib: window.VibeSpalten(el('div', 'fj-hier')), fuss: el('div', 'fj-fuss fj-unten'), alt: new Map(), n: 0, uhr: 0, t: 0, d: null, fehler: '', gesagt: null }; TAB.fuss.hidden = true; mal(TAB); }
    TAB.stueck = stueck; if (Date.now() - TAB.t > 4200) setTimeout(() => lade(TAB), 0); return TAB;
  }
  window.VibeFraesjob = { mappe, job, programm: (ordner, datei) => auf('programm', { ordner, datei: datei || '', wahl: {}, stimmt: false }), hier, zu, bedienen, fahren, tuerme, regeln: () => auf('regeln', {}), BAU };
})();

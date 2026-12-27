// vibe-projektfilm.js — one film of a whole project: every time lapse of its jobs and prints, to be ticked, then the length and the order. Offered at the end of a project, to make one shared video from the list of time lapses created during the jobs.   VibeProjektfilm.auf(project), or the address #projektvideo=<project> (vibe-werkstatt.js)          Server: werkstatt_projektfilm.py
(() => {
  'use strict';
  const W = () => window.VibeWerkstatt, B = () => window.VibeFilm.bau, el = (...a) => W().el(...a), bild = (...a) => W().bild(...a), enc = encodeURIComponent; let E = null;
  const zahl = n => (n === 1 ? 'Eine Aufnahme' : n + ' Aufnahmen'), adr = k => '/werkstatt/filme/datei?projekt=' + enc(E.projekt) + '&k=' + k, ART = { ipad: 'fraese', fraese: 'fraese', druck: '3d-druck' };          // (what was made, not what filmed it)

  // quick looks at the recordings, made by the server beforehand (werkstatt_vorschau.py): they run where they are seen, a tap shows one big
  const schnell = i => '/werkstatt/filme/datei?vorschau=' + i, sicht = new IntersectionObserver(l => l.forEach(x => { const v = x.target; if (x.isIntersecting) { if (!v.src) v.src = v.dataset.src; v.play().catch(() => {}); } else v.pause(); }), { rootMargin: '120px' });
  function look(i, name, c) {
    const b = el('span', 'fi-b ' + (c || '')), v = el('video'); v.muted = v.loop = v.playsInline = true; v.preload = 'none'; v.poster = schnell(i) + '&bild=1'; v.dataset.src = schnell(i); v.setAttribute('aria-hidden', 'true'); b.append(v); sicht.observe(v); b.dataset.v = i; b.title = name + ' ansehen';
    b.onclick = e => { e.preventDefault(); e.stopPropagation(); const k = el('div', 'fi-lupe'), g = el('video'), t = el('b', '', name); g.src = schnell(i); g.autoplay = g.loop = g.muted = g.playsInline = true; k.append(g, t); const zu = W().schicht(() => k.remove()); k.onclick = zu; document.body.append(k); }; return b;
  }
  // o: right to one thing of it: { film: its number } or { titel: 'the numbers of its new title pictures, with dots between' }
  function auf(projekt, o) {
    if (E) { if (E.projekt !== projekt) { E.zu(); setTimeout(() => auf(projekt, o), 300); } else lade().then(() => hin(o)); return; } const s = B().seite('Projektvideo', '', () => { clearTimeout(E.uhr); E = null; }); E = Object.assign(s, { projekt, d: null, uhr: 0, an: null, sek: 60, fuss: el('div', 'fi-fuss') }); E.fuss.hidden = true; E.l.append(E.fuss); const w = W().leer('loader-circle', ''); w.firstChild.classList.add('vi-dreht'); E.s.append(w); lade().then(() => hin(o));
  }
  function hin(o) {
    if (!E || !E.d || !o) return; const f = o.film && E.d.filme.find(x => x.k === o.film), t = (o.titel || '').split('.').filter(k => /^[0-9a-f]+$/.test(k)); if (f) film(f); else if (t.length) schau(t.map(k => '/werkstatt/bild?was=titelbild&p=' + enc(E.projekt) + '&k=' + k));
  }
  const schau = l => window.VibeFilm.zeigBilder({ name: E.d.titel, bilder: l, datei: E.d.titel });
  async function lade() {
    const e = E, d = await W().hol('filme', '&projekt=' + enc(e.projekt)); if (E !== e) return;
    if (!d.projektfilm) { e.s.replaceChildren(W().leer('wifi-off', d.fehler || 'Nicht erreichbar', '', W().taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => lade()))); return; }
    e.d = d.projektfilm; e.projekt = e.d.projekt; e.name.textContent = e.d.titel; if (!e.an) { e.an = new Set(e.d.quellen.filter(q => q.an).map(q => q.k)); e.sek = e.d.sek; } mal(); if (B().laeuft(e.d.rechnet)) warte(); else blicke();
  }
  // the looks that are still being made come in by themselves
  let bu = 0; function blicke() { const e = E; clearTimeout(bu); if (!e.d.vorschau || !e.d.vorschau.offen) return; bu = setTimeout(async () => { if (E !== e || document.hidden) return; const d = await W().hol('filme', '&projekt=' + enc(e.projekt)); if (E !== e || !d.projektfilm) return; const a = JSON.stringify(e.d.vorschau); e.d.vorschau = d.projektfilm.vorschau; e.d.quellen = d.projektfilm.quellen; if (JSON.stringify(e.d.vorschau) !== a) mal(); blicke(); }, 5000); }
  function warte() {
    const e = E; clearTimeout(e.uhr); e.uhr = setTimeout(async () => {
      const d = await W().hol('filme', '&nur=1&projekt=' + enc(e.projekt)); if (E !== e) return; if (d.fehler || !d.projektfilm) { warte(); return; } const r = d.projektfilm.rechnet; e.d.rechnet = r;
      if (B().laeuft(r)) { malStand(); warte(); return; } await lade(); if (E !== e) return; const f = r && r.z === 'fertig' && e.d.filme.find(x => x.k === r.k); if (f) film(f); else if (r && r.z === 'fehler') W().toast(r.fehler, 7000);
    }, 1500);
  }
  function film(f) {
    const e = E; window.VibeFilm.zeig({ src: adr(f.k), bild: adr(f.bild), name: e.d.titel, datei: f.name + '.mp4', klein: [B().laenge(f.sek), window.VibeFilm.mb(f.mb), zahl((f.namen || []).length)].join(' · '),
      weg: async () => { const d = await W().tu('film', 'projekt_weg', { projekt: e.projekt, k: f.k }); if (!d) return false; if (E === e) { e.d = d.projektfilm; mal(); } W().toast('Film gelöscht', 2500); return true; } });
  }
  function malStand() {
    const r = E.d.rechnet, da = E.s.querySelector('.fi-stand'); if (!da) return; da.hidden = !B().laeuft(r); if (da.hidden) return; const p = Math.round(100 * r.anteil);
    da.replaceChildren(el('b', '', r.z === 'wartet' ? 'Wartet auf das Video davor' : 'Video entsteht'), W().balken(p), el('small', '', r.z === 'wartet' ? 'Server' : p + ' % · ' + (r.rechner || 'Packt ein')), W().taste('fi-halt', 'x', '', async () => { const d = await W().tu('film', 'projekt_halt', { projekt: E.projekt }); if (d && E) { E.d = d.projektfilm; mal(); } }, 'Abbrechen'));
  }
  function mal() {
    const d = E.d, teile = [el('div', 'fi-stand')]; teile[0].setAttribute('role', 'status');
    if (d.filme.length) { const g = el('div', 'fi-gitter'); d.filme.forEach(f => { const k = el('button', 'fi-k'), b = el('span', 'fi-b ' + (f.hoch ? 'hoch' : '')), i = el('img'); k.type = 'button'; i.alt = ''; i.loading = 'lazy'; i.src = adr(f.bild); i.onerror = () => i.remove(); b.append(i, bild('play')); k.onclick = () => film(f); k.append(b, el('b', '', zahl((f.namen || []).length)), el('small', '', B().laenge(f.sek) + ' · ' + B().tag(f.t))); g.append(k); }); teile.push(g); }
    const vs = d.vorschau || {}, blick = [['vorschlag', 'Vorschlag', d.quellen.filter(q => q.an).length], ['alles', 'Alle', d.quellen.length]].filter(([k]) => vs[k]);
    if (blick.length) { const g = el('div', 'fi-gitter fi-blick'); blick.forEach(([k, t, n]) => { const x = el('div', 'fi-k'); x.append(look(vs[k], t), el('b', '', t), el('small', '', zahl(n))); g.append(x); }); teile.push(W().karte('', W().kopf('play', 'Vorschau'), g)); }
    teile.push(titel()); teile.push(wahl()); const y = E.s.scrollTop; E.s.replaceChildren(...teile); E.s.scrollTop = y; malStand(); fuss();
  }
  // the title: the card as it will be, the words in two fields, the picture by a tap out of all there are of the project. Kept at once
  function titel() {
    const e = E, t = e.d.karte, kopf = W().kopf('type', 'Titel'), k = W().karte('', kopf), b = W().taste('fi-titel', '', '', bilder, 'Titelbild wählen'), i = el('img'), sende = async neu => { const d = await W().tu('film', 'projekt_titel', { projekt: e.projekt, ...neu }); if (!d || E !== e) return !!d; e.d = d.projektfilm; Object.assign(t, e.d.karte); zeigKarte(); return true; }, karte = n => '/werkstatt/bild?was=titelkarte&projekt=' + enc(e.projekt) + (n ? '&nr=' + n : '') + '&v=' + e.d.karte.v;
    // with several pictures the card shows them one after the other, as the film will
    const punkte = el('span', 'fi-tpunkte'); let takt = 0; const zeigKarte = () => { clearInterval(takt); const n = Math.max(1, (e.d.karte.bilder || []).length); i.src = karte(0); punkte.replaceChildren(...(n > 1 ? Array.from({ length: n }, (_, q) => el('i', q ? '' : 'an')) : [])); if (n < 2) return; let nr = 0; const l = Array.from({ length: n }, (_, q) => { const x = new Image(); x.src = karte(q); return x; });
      takt = setInterval(() => { if (!i.isConnected) { clearInterval(takt); return; } if (document.hidden) return; const q = (nr + 1) % n; if (!l[q].complete || !l[q].naturalWidth) return; nr = q; i.src = l[q].src; [...punkte.children].forEach((p, z) => p.classList.toggle('an', z === q)); }, (e.d.karte.je || 1.7) * 1000); };
    i.alt = 'So sieht der Titel aus'; b.append(i, punkte, bild('image')); requestAnimationFrame(zeigKarte); if ((t.bilder || []).length) kopf.append(W().taste('vb-plus', 'share-2', '', () => schau(e.d.karte.bilder), 'Titelbild verschicken'));
    const feld = (n, wert, platz) => { const f = el('input', 'fi-titelt'); let u = 0; f.type = 'text'; f.value = wert; f.placeholder = platz; f.setAttribute('aria-label', platz); f.maxLength = 90; f.oninput = () => { clearTimeout(u); u = setTimeout(() => sende({ [n]: f.value }), 700); }; f.onblur = () => { clearTimeout(u); if (f.value !== wert) { wert = f.value; sende({ [n]: f.value }); } }; return f; };
    k.append(b);
    // the picture generated from the user's words: one field with its voice input; what it is doing stands under the picture, and the first try is there before it is looked over
    // twice: below the title, where it takes the picture's place, and among all pictures, where it is one more. With a photo supplied by the user, the
    // object appears in it
    const wunsch = (dazu, neu) => { const lauf = el('div', 'fi-tlauf'); let sager = null, uhr = 0; const mal = z => {
      clearTimeout(uhr); const l = z && z.z === 'laeuft'; if (sager) sager.el.hidden = !!l; lauf.replaceChildren(); if (!z) return;
      if (z.z === 'fehler') { const f = el('p', 'fi-tfehler', z.text); lauf.append(f); return; }
      if (!l) return; const zeile = el('div', 'fi-tz'); zeile.append(el('b', '', z.worte), W().balken(z.prozent), el('small', '', z.prozent + ' % · ' + z.text)); lauf.append(zeile);
      uhr = setTimeout(async () => { if (E !== e || !lauf.isConnected) return; const d = await W().hol('filme', '&projekt=' + enc(e.projekt)); if (E !== e || !lauf.isConnected) return; if (!d.projektfilm) { mal(z); return; } if (d.projektfilm.karte.v !== e.d.karte.v) { e.d = d.projektfilm; Object.assign(t, e.d.karte); zeigKarte(); if (neu) neu(); } else e.d = d.projektfilm; mal(e.d.titelbild); if (!neu && z.z === 'laeuft' && e.d.titelbild && e.d.titelbild.z === 'fertig') W().toast((e.d.karte.bilder || []).length > 1 ? 'Die Titelbilder sind fertig' : 'Das Titelbild ist fertig', 2500); }, 1000);
    };
    if (window.VibeSagen) sager = window.VibeSagen({ platz: 'Bild wünschen: auf Holz. Oder mit Foto: Stell es hier hin', zeilen: 2, merk: 'titelbild:' + (dazu ? '+' : '') + e.projekt, senden: async ({ text, bilder }) => { const d = await W().tu('film', 'projekt_titelbild', { projekt: e.projekt, worte: text, bilder, dazu }); if (!d) throw Error('Nochmal versuchen'); if (E === e) { e.d = d.projektfilm; mal(e.d.titelbild); if (dazu) unten.mal(e.d.titelbild); } } });
    return { mal, teile: [lauf, ...(sager ? [sager.el] : [])] }; };
    const unten = wunsch(false); k.append(...unten.teile); requestAnimationFrame(() => unten.mal(e.d.titelbild)); k.append(feld('text', t.text, 'Titel'), feld('unter', t.unter, 'Zeile darunter'));
    // what the steps are for and what they took, in the picture or not
    const s = W().taste('wk-schalter fi-erklaer' + (t.erklaeren ? ' an' : ''), 'info', 'Erklärungen', async () => { const an = !s.classList.contains('an'); s.classList.toggle('an', an); s.setAttribute('aria-checked', String(an)); await sende({ ohne_text: an ? '' : '1' }); }); s.setAttribute('role', 'switch'); s.setAttribute('aria-checked', String(!!t.erklaeren)); s.append(el('i')); k.append(s); return k;
    async function bilder() {
      // what has been ticked is kept here and nowhere else as long as the sheet is open. (A picture that got ready meanwhile, or a server slow to answer, used to cause the ticks to be read back from the server, and the ones
      // tapped since were lost. It is sent until the server has it, and the film waits for that)
      let gw = null, bekannt = []; const ohne = u => u.split(/[?&]v=/)[0], sicher = () => {
        const nr = e.tick = (e.tick || 0) + 1;          // (one after the other, and only the newest state)
        return e.ticks = (e.ticks || Promise.resolve()).then(async () => { for (let n = 0; n < 8 && nr === e.tick; n++) { if (await sende({ bilder: gw.slice() })) return; await new Promise(r => setTimeout(r, 1500)); } });
      };
      const bl = W().blatt('Titelbilder'), g = el('div', 'fi-bilder'), w = W().leer('loader-circle', ''), platz = el('div', 'fi-bplatz'), oben = wunsch(true, () => fuellen()); w.firstChild.classList.add('vi-dreht'); platz.append(w); bl.inn.append(...oben.teile, platz); oben.mal(e.d.titelbild); fuellen();
      async function fuellen() { const d = await W().hol('filme', '&titelbilder=1&projekt=' + enc(e.projekt)); if (!bl.inn.isConnected) return; const l = d.titelbilder || []; g.replaceChildren(); if (!l.length) { platz.replaceChildren(W().leer('image', d.fehler || 'Noch kein Bild')); return; }
      // several, one after the other: the number says in which order. Kept with every tap
      const da = (t.bilder || []).map(b => l.find(u => ohne(u) === ohne(b))).filter(Boolean); gw = gw ? [...gw.map(b => l.find(u => ohne(u) === ohne(b))).filter(Boolean), ...da.filter(u => !bekannt.includes(ohne(u)) && !gw.some(b => ohne(b) === ohne(u)))].slice(0, 6) : da; bekannt = da.map(ohne); const stell = () => g.querySelectorAll('button').forEach(q => { const n = gw.indexOf(q.dataset.u); q.classList.toggle('an', n >= 0); q.setAttribute('aria-pressed', String(n >= 0)); q.querySelector('b').textContent = n >= 0 ? n + 1 : ''; });
      l.forEach(u => { const q = W().taste('', '', '', () => { const n = gw.indexOf(u); if (n >= 0) gw.splice(n, 1); else if (gw.length < 6) gw.push(u); else { W().toast('Höchstens sechs', 2500); return; } stell(); sicher(); }, 'Titelbild'), n = el('img'); q.dataset.u = u; n.alt = ''; n.loading = 'lazy'; n.src = u.startsWith('/p/') ? u : u + '&klein=1'; n.onerror = () => q.remove(); q.append(n, el('b')); g.append(q); }); stell(); platz.replaceChildren(el('p', 'wk-hin', 'Mehrere laufen nacheinander.'), g); }
    }
  }
  function wahl() {          // by piece: "Brett 1" with its jobs, the prints for themselves
    const e = E, q = e.d.quellen, l = el('div', 'fi-wahl' + (q.length > 1 ? ' mitgriff' : '')), stell = () => { l.querySelectorAll('[data-k]').forEach(z => z.setAttribute('aria-checked', String(e.an.has(z.dataset.k)))); alles.setAttribute('aria-checked', e.an.size === q.length ? 'true' : e.an.size ? 'mixed' : 'false'); fuss(); };
    // in the order they will be shown; a heading where the piece changes. The grip on the left moves one (drag and drop reorders them, and the grips sit on the left so the thumbnails form a single column on the right)
    const alles = B().haken('Alle', '', null, () => { if (e.an.size === q.length) e.an.clear(); else q.forEach(x => e.an.add(x.k)); stell(); }); alles.classList.add('fi-alle'); l.append(alles);
    const mehrere = new Set(q.map(x => x.stueck)).size > 1, schon = new Set(); let letzt = null;
    q.forEach(x => {
      if (mehrere && x.stueck !== letzt) { letzt = x.stueck; const h = el('div', 'fi-stueck'), i = schon.has(letzt) ? null : ((e.d.vorschau || {}).stuecke || {})[letzt]; schon.add(letzt); h.append(el('h3', 'vb-zw', letzt)); if (i) h.append(look(i, letzt)); l.append(h); }
      const vi = ((e.d.vorschau || {}).jobs || {})[x.k]; if (vi) { zeile(x, look(vi, x.name)); return; } const b = el('span', 'fi-b'), i = el('img'); i.alt = ''; i.loading = 'lazy'; if (x.bild) { i.src = x.bild; i.onerror = () => i.remove(); b.append(i); } b.append(bild(ART[x.art], 'fi-art')); zeile(x, b);
    });
    function zeile(x, b) { const z = B().haken(x.name, [von(x), x.min ? W().dauer(x.min) : '', B().tag(x.t)].filter(Boolean).join(' · '), b, () => { if (e.an.has(x.k)) e.an.delete(x.k); else e.an.add(x.k); stell(); }); z.dataset.k = x.k; const r = el('div', 'fi-mitx'); if (q.length > 1) r.append(griff(r, x)); r.append(z); if (x.dazu) { const w = W().taste('fi-weg', 'x', '', async ev => { ev.stopPropagation(); const d = await W().tu('film', 'projekt_dazu', { projekt: e.projekt, k: x.k, an: false }); if (d && E === e) { e.an.delete(x.k); e.d = d.projektfilm; mal(); } }, x.name + ' wieder herausnehmen'); r.append(w); } l.append(r); }
    async function gelegt() { const ks = [...l.querySelectorAll('[data-k]')].map(z => z.dataset.k); if (ks.join() === q.map(x => x.k).join()) return; e.d.quellen = ks.map(k => q.find(x => x.k === k)); mal(); const d = await W().tu('film', 'projekt_reihe', { projekt: e.projekt, reihe: ks }); if (d && E === e) e.d = d.projektfilm; }
    function griff(r, x) {
      const g = W().taste('fi-griff', 'grip', '', () => {}, x.name + ' verschieben'), nachbar = d => { let n = r; do n = d < 0 ? n.previousElementSibling : n.nextElementSibling; while (n && !n.classList.contains('fi-mitx')); return n; };
      g.onkeydown = ev => { const d = { ArrowUp: -1, ArrowDown: 1 }[ev.key], n = d && nachbar(d); if (!n) return; ev.preventDefault(); if (d < 0) n.before(r); else n.after(r); gelegt(); };
      g.onpointerdown = ev => {
        ev.preventDefault(); g.setPointerCapture(ev.pointerId); r.classList.add('zieht'); l.classList.add('ordnet'); let y = ev.clientY, lauf = 0; const s = e.s;
        const lege = () => { const n = [...l.querySelectorAll('.fi-mitx:not(.zieht)')], ziel = n.find(z => { const k = z.getBoundingClientRect(); return y < k.top + k.height / 2; }); if (ziel) { if (ziel.previousElementSibling !== r) ziel.before(r); } else if (n.length && n[n.length - 1].nextElementSibling !== r) n[n.length - 1].after(r); };
        const rolle = () => { const k = s.getBoundingClientRect(), d = y < k.top + 70 ? -9 : y > k.bottom - 70 ? 9 : 0; if (d) { s.scrollTop += d; lege(); } lauf = requestAnimationFrame(rolle); }; lauf = requestAnimationFrame(rolle);
        g.onpointermove = m => { y = m.clientY; lege(); }; g.onpointerup = g.onpointercancel = () => { cancelAnimationFrame(lauf); g.onpointermove = g.onpointerup = g.onpointercancel = null; r.classList.remove('zieht'); l.classList.remove('ordnet'); gelegt(); };
      }; return g;
    }
    const leer = e.d.ohne || []; if (leer.length) { const f = el('details', 'fi-ohne'), s = el('summary'); s.append(bild('video-off'), el('span', '', leer.length === 1 ? 'Ein Druck ohne Aufnahme' : leer.length + ' Drucke ohne Aufnahme'), bild('chevron-down')); f.append(s, ...leer.map(x => { const z = el('div'); z.append(el('span', '', x.name), el('small', '', B().tag(x.t))); return z; })); l.append(f); }
    const k = W().kopf('video', 'Aufnahmen'); k.append(W().taste('vb-plus', 'plus', '', suche, 'Weitere Aufnahme hinzufügen')); stell(); return W().karte('', k, l);
  }
  const von = x => ({ ipad: 'iPad', fraese: 'Carvera Cam', hand: 'Von Hand' }[x.art] || ''), wann = t => B().tag(t) + ', ' + new Date(t * 1000).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });          // (two cameras film the same job: the rows looked alike)
  // any other recording there is: a plus button adds more recordings (a popup offering a search field)
  function suche() {
    const e = E, b = W().blatt('Aufnahme hinzufügen'), f = el('input'), l = el('div', 'wk-liste'); let uhr2 = 0, nr = 0; f.type = 'search'; f.className = 'vb-such'; f.placeholder = 'Name oder Projekt'; f.setAttribute('aria-label', 'Aufnahme suchen'); f.autocomplete = 'off';
    const such = async () => {
      const n = ++nr, d = await W().hol('filme', '&projekt=' + enc(e.projekt) + '&suche=' + enc(f.value.trim() || ' ')); if (n !== nr || !l.isConnected) return; const t = d.treffer || [];
      const reihe = x => { const i = x.v ? look(x.v, x.name) : el('span', 'fi-b'), g = el('img'); if (!x.v) { g.alt = ''; g.loading = 'lazy'; if (x.bild) { g.src = x.bild; g.onerror = () => g.remove(); i.append(g); } i.append(bild(ART[x.art], 'fi-art')); }
        return W().zeile(i, x.name, [x.woher, von(x), wann(x.t), x.min ? W().dauer(x.min) : ''].filter(Boolean).join(' · '), bild('plus'), async () => { const r = await W().tu('film', 'projekt_dazu', { projekt: e.projekt, k: x.k }); if (!r || E !== e) return; e.an.add(x.k); e.d = r.projektfilm; b.zu(); mal(); blicke(); W().toast(x.name + ' ist dabei', 2500); }); };
      // all there are, thirty at a time as the user nears the end
      const ende = el('i', 'fi-mehr'), mehr = () => { if (n !== nr || !l.isConnected) return; ende.before(...t.splice(0, 30).map(reihe)); if (!t.length) { sicht.disconnect(); ende.remove(); } }, sicht = new IntersectionObserver(z => { if (z.some(q => q.isIntersecting)) mehr(); }, { rootMargin: '600px' }); l.replaceChildren(...(t.length ? [ende] : [W().leer('search', d.fehler || 'Nichts gefunden')])); if (t.length) { mehr(); if (t.length) sicht.observe(ende); }
    };
    f.oninput = () => { clearTimeout(uhr2); uhr2 = setTimeout(such, 300); }; b.inn.append(f, l); such(); if (matchMedia('(pointer:fine)').matches) f.focus();
  }
  function fuss() {
    const e = E, n = e.d.quellen.filter(x => e.an.has(x.k)), dran = B().laeuft(e.d.rechnet); e.fuss.hidden = !n.length; if (!n.length) return; const seg = el('div', 'wk-stufen fi-lang');
    e.d.laengen.forEach(s => { const x = W().taste(s === e.sek ? 'an' : '', '', B().laenge(s), () => { e.sek = s; fuss(); }); x.setAttribute('aria-pressed', String(s === e.sek)); seg.append(x); });
    const los = W().taste('wk-gross', 'video', dran ? 'Erst das Video davor' : 'Video aus ' + (n.length === 1 ? 'einer Aufnahme' : n.length + ' Aufnahmen'), async () => { los.disabled = true; await e.ticks; const r = await W().tu('film', 'projekt_rechnen', { projekt: e.projekt, clips: n.map(x => x.k), sek: e.sek }); if (E !== e) return; if (!r) { fuss(); return; } e.d = r.projektfilm; mal(); warte(); e.s.scrollTo({ top: 0, behavior: 'smooth' }); });
    los.disabled = dran; e.fuss.replaceChildren(seg, los);
  }
  window.VibeProjektfilm = { auf };
})();

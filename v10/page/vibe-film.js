// vibe-film.js — time lapses: look, hand on, make one. CNC job time lapses and X2D time lapses can be watched and shared directly from vibeFab; for the iPad's pictures: choose the jobs with check boxes, compute, see it, share it.
// The jobs that have time-lapse photos stand on the piece's page itself, to be ticked; no film is made that was not ordered.
//   VibeFilm.alle()                     the pieces there are pictures or films of; from there this device can film too (vibe-zeitraffer.js)
//   VibeFilm.stueck(mappe)              the page of a mill piece: its videos, the iPad's pictures by job, what the mill's own camera filmed
//   VibeFilm.zeig({ src, name, … })     one film over the page: it plays, "Teilen" and "Laden" under it
//   VibeFilm.teilen(url, name, typ)     the button that hands a file to the phone's share sheet; a browser without one saves it
// Server: werkstatt_film.py. No film is over 45 MB (a share sheet takes 50 at most); only the raw recordings are.
(() => {
  'use strict';
  const W = () => window.VibeWerkstatt, el = (...a) => W().el(...a), bild = (...a) => W().bild(...a), enc = encodeURIComponent; let E = null;
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-film.css'; document.head.append(css);
  const mb = x => (x == null ? '' : x >= 1000 ? (x / 1000).toFixed(1).replace('.', ',') + ' GB' : x >= 10 ? Math.round(x) + ' MB' : String(x).replace('.', ',') + ' MB'), laenge = s => (s >= 60 ? Math.floor(s / 60) + ' min' + (Math.round(s % 60) ? ' ' + Math.round(s % 60) + ' s' : '') : Math.round(s) + ' s');
  const tag = t => { const d = new Date(t * 1000), h = new Date(), n = Math.round((new Date(h.getFullYear(), h.getMonth(), h.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 864e5); return n === 0 ? 'heute' : n === 1 ? 'gestern' : d.toLocaleDateString('de-DE', { day: 'numeric', month: 'short' }); };
  const adr = (mappe, k) => '/werkstatt/filme/datei?mappe=' + enc(mappe) + '&k=' + k, dreht = () => { const i = bild('loader-circle'); i.classList.add('vi-dreht'); return i; };
  const kannTeilen = () => !!(navigator.share && navigator.canShare);
  function speichern(url, name) { const a = el('a'); a.href = url + '&laden=1'; a.download = name || ''; document.body.append(a); a.click(); a.remove(); }

  // ---------------- handing on: the share sheet wants the whole file and a fresh tap. So: fetch with a progress in the button, then at once; took it too long, one more tap
  function teilen(url, name, typ, text) {
    const b = el('button', 'wk-gross fi-teil'), f = el('i', 'fi-fort'); let datei = null, laeuft = false; b.type = 'button';
    const mal = (icon, t) => b.replaceChildren(f, icon, el('span', '', t)), ruhe = () => { f.style.width = '0'; mal(bild('share-2'), text || 'Teilen'); }; ruhe();
    const weiter = async () => { try { await navigator.share({ files: [datei] }); } catch (e) { if (e.name !== 'AbortError') { W().toast('Der Teilen-Dialog will diese Datei nicht. Sie wird geladen.', 4000); speichern(url, name); } } };
    b.onclick = async () => {
      if (laeuft) return; if (datei) { weiter(); return; }
      laeuft = true; mal(dreht(), 'Lädt …');
      try {
        const r = await fetch(url); if (!r.ok) throw Error((await VibeJson(r)).error || 'Das ging nicht.'); const ganz = +r.headers.get('Content-Length') || 0, l = r.body.getReader(), teile = []; let da = 0;
        for (;;) { const { done, value } = await l.read(); if (done) break; teile.push(value); da += value.length; if (ganz) { f.style.width = 100 * da / ganz + '%'; } }
        datei = new File(teile, name, { type: typ }); if (!navigator.canShare({ files: [datei] })) datei = new File(teile, name + '.txt', { type: 'text/plain' });          // (a phone hands on films, pictures and texts; the mill's files go as a text)
        laeuft = false; if (!navigator.userActivation || navigator.userActivation.isActive) { ruhe(); weiter(); } else { f.style.width = '0'; mal(bild('share-2'), 'Jetzt teilen'); }
      } catch (e) { laeuft = false; ruhe(); W().toast(e instanceof TypeError ? 'Keine Verbindung' : e.message, 5000); }
    };
    return b;
  }
  function knoepfe(url, name, typ) {          // both ways out of here, or the one there is
    const r = el('div', 'wk-reihe'), l = W().taste('wk-gross' + (kannTeilen() ? ' leise' : ''), 'download', 'Laden', () => speichern(url, name)); if (kannTeilen()) r.append(teilen(url, name, typ)); r.append(l); return r;
  }

  // ---------------- one film
  function seite(name, c, weg) {
    const l = el('section', 'wk-rahmen mu fi ' + (c || '')), k = el('header', 'wk-kopf'), t = el('b', '', name), s = el('div', 'mu-leib'), zu = W().schicht(() => { l.querySelectorAll('video').forEach(v => { v.pause(); v.removeAttribute('src'); v.load(); }); l.remove(); if (weg) weg(); });
    k.append(W().taste('wk-zu', 'chevron-left', '', () => zu(), 'Zurück'), t); l.append(k, s); document.body.append(l); return { l, s, k, name: t, zu };
  }
  // (the phone's own controls show a pause sign and no line to pull, so scrubbing is impossible. So the player has its own: a button, the line, the time)
  const uhrzeit = s => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  function regler(v) {
    const r = el('div', 'fi-regler'), k = W().taste('fi-spiel', 'pause', '', () => (v.paused ? v.play().catch(() => {}) : v.pause()), 'Pause'), s = el('input'), t = el('span', 'fi-zeit', '0:00'); let zieht = false, lief = false, soll = null;
    s.type = 'range'; s.min = 0; s.max = 1000; s.value = 0; s.step = 1; s.setAttribute('aria-label', 'Stelle im Video'); r.append(k, s, t);
    const mal = () => { const d = v.duration || 0; if (!zieht) { s.value = d ? 1000 * v.currentTime / d : 0; } s.style.setProperty('--p', s.value / 10 + '%'); t.textContent = uhrzeit(zieht && d ? s.value / 1000 * d : v.currentTime) + (d && isFinite(d) ? ' / ' + uhrzeit(d) : ''); };
    const spring = () => { if (soll == null || v.seeking) return; const z = soll; soll = null; v.currentTime = z; };          // (one jump after the other: a phone that gets thirty of them a second shows none)
    s.oninput = () => { if (!zieht) { zieht = true; lief = !v.paused; v.pause(); } soll = s.value / 1000 * (v.duration || 0); spring(); mal(); }; s.onchange = () => { zieht = false; if (lief) v.play().catch(() => {}); };
    v.addEventListener('seeked', () => { spring(); mal(); }); ['timeupdate', 'loadedmetadata', 'durationchange'].forEach(n => v.addEventListener(n, mal));
    const zeichen = () => { if (zieht) return; k.replaceChildren(bild(v.paused ? 'play' : 'pause')); k.title = v.paused ? 'Abspielen' : 'Pause'; k.setAttribute('aria-label', k.title); }; v.addEventListener('play', zeichen); v.addEventListener('pause', zeichen); v.onclick = () => k.click();
    let bildtakt = 0; const glatt = () => { if (!v.isConnected) return; if (!v.paused) mal(); bildtakt = requestAnimationFrame(glatt); }; v.addEventListener('play', () => { cancelAnimationFrame(bildtakt); glatt(); }); return r;
  }
  function spieler(x) {
    const v = el('video', 'fi-v'); v.playsInline = v.autoplay = v.loop = true; v.muted = true; v.preload = 'metadata'; if (x.bild) v.poster = x.bild; v.src = x.src; v.onerror = () => { if (v.getAttribute('src')) W().toast('Der Film lässt sich nicht abspielen', 5000); }; return v;
  }
  // the film over the whole screen, the actions at its side, its name and its line below, in the style of a short-video app. Nothing lies over the lower third: there the film itself writes. The earlier frame was lower than an upright film and cut off exactly that: its title and its explanations
  function zeig(x) {          // {src, name, datei, klein, bild, roh: [[address, text]], weg}
    const l = el('section', 'wk-rahmen fi-voll'), feld = el('div', 'fi-vfeld'), v = spieler(x), oben = el('header', 'fi-voben'), rand = el('div', 'fi-vrand'), unten = el('footer', 'fi-vunten'), steht = el('span', 'fi-vsteht'), name = x.datei || x.name + '.mp4';
    const zu = W().schicht(() => { v.pause(); v.removeAttribute('src'); v.load(); l.remove(); }), knopf = (icon, text, tu, was) => rand.append(W().taste('fi-vk', icon, text, tu, was || text));
    oben.append(W().taste('fi-vzu', 'chevron-left', '', () => zu(), 'Zurück'), el('b', '', x.name));
    if (kannTeilen()) { const t = teilen(x.src, name, 'video/mp4'); t.className = 'fi-vk fi-teil'; rand.append(t); } knopf('download', 'Laden', () => speichern(x.src, name)); (x.roh || []).forEach(([url, t]) => knopf('video', 'Original', () => speichern(url), t));
    if (x.weg) knopf('trash-2', 'Löschen', async () => { if (await x.weg()) zu(); }, 'Film löschen');
    steht.append(bild('play')); steht.hidden = true; const zeichen = () => { steht.hidden = !v.paused || v.seeking; }; ['play', 'pause', 'seeking', 'seeked'].forEach(n => v.addEventListener(n, zeichen));
    if (x.klein) unten.append(el('small', '', x.klein)); unten.append(regler(v)); feld.append(v, steht, rand); l.append(feld, oben, unten); document.body.append(l); return { l, zu };
  }

  // one picture or several, large, with the way out of here right below. They are fetched at once: so the first tap opens the phone's own sheet
  function zeigBilder(x) {          // {name, bilder: [address], datei, text: the spoken text, weg}
    const p = seite(x.name, 'fi-film'), dateien = Promise.all(x.bilder.map(async (u, n) => { const r = await fetch(u); if (!r.ok) throw Error('Dieses Bild gibt es nicht mehr.'); return new File([await r.blob()], (x.datei || x.name).replace(/[\\/:*?"<>|]+/g, '-') + (x.bilder.length > 1 ? ' ' + (n + 1) : '') + '.jpg', { type: 'image/jpeg' }); })); dateien.catch(() => {});
    x.bilder.forEach(u => { const i = el('img', 'fi-gross'); i.alt = x.name; i.src = u; p.s.append(i); }); const r = el('div', 'wk-reihe'), laden = l => l.forEach(f => { const a = el('a'), u = URL.createObjectURL(f); a.href = u; a.download = f.name; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 60000); });
    const tu = async teil => { try { const l = await dateien; if (teil && navigator.canShare({ files: l })) await navigator.share({ files: l }); else laden(l); } catch (e) { if (e.name === 'NotAllowedError') W().toast('Fertig geladen, tipp noch einmal', 3500); else if (e.name !== 'AbortError') W().toast(e instanceof TypeError ? 'Keine Verbindung' : e.message, 5000); } };
    if (kannTeilen()) r.append(W().taste('wk-gross', 'share-2', 'Verschicken', () => tu(true))); r.append(W().taste('wk-gross' + (kannTeilen() ? ' leise' : ''), 'download', 'Laden', () => tu(false))); p.s.append(r); if (x.text) p.s.append(el('p', 'wk-hin', x.text)); if (x.weg) p.k.append(W().taste('wk-zu', 'trash-2', '', async () => { if (await x.weg()) p.zu(); }, 'Bild löschen')); return p;
  }

  // ---------------- all pieces
  async function alle() {
    const p = seite('Zeitraffer', 'fi-alles'), w = W().leer('loader-circle', ''), f = W().taste('fi-kf', 'camera', 'Hier filmen', () => window.VibeZeitraffer.auf(), 'Mit diesem Gerät filmen'); w.firstChild.classList.add('vi-dreht'); p.s.append(w); p.k.append(f);
    const d = await W().hol('filme'); if (!p.l.isConnected) return; if (!d.stuecke) { p.s.replaceChildren(W().leer('wifi-off', d.fehler || 'Nicht erreichbar')); return; }
    const reihe = x => { const b = el('span', 'fi-b' + (x.jobs ? ' hoch' : '')), q = x.bild.job ? ipad(x.mappe, x.bild) : x.bild.k && adr(x.mappe, x.bild.k); if (q) { const i = el('img'); i.alt = ''; i.loading = 'lazy'; i.src = q; i.onerror = () => i.remove(); b.append(i); }
      return W().zeile(b, x.titel, [x.jobs ? (x.jobs === 1 ? '1 Job' : x.jobs + ' Jobs') + ' mit iPad-Fotos' : '', x.filme ? (x.filme === 1 ? '1 Video' : x.filme + ' Videos') : '', x.jobs ? '' : x.laeufe === 1 ? '1 Aufnahme' : x.laeufe + ' Aufnahmen', tag(x.t)].filter(Boolean).join(' · '), bild('chevron-right'), () => stueck(x.mappe)); };
    const ganze = (d.projekte || []).map(x => { const b = el('span', 'fi-b'); if (x.bild) { const i = el('img'); i.alt = ''; i.loading = 'lazy'; i.src = x.bild; i.onerror = () => i.remove(); b.append(i); } return W().zeile(b, x.titel, [x.n + ' Aufnahmen', x.filme ? (x.filme === 1 ? '1 Projektvideo' : x.filme + ' Projektvideos') : '', tag(x.t)].filter(Boolean).join(' · '), bild('chevron-right'), () => window.VibeProjektfilm.auf(x.projekt)); });
    const gruppe = (icon, t, l) => { if (!l.length) return null; const g = el('div', 'wk-liste'); g.append(...l.map(reihe)); return W().karte('', W().kopf(icon, t), g); }, l = [gruppe('tablet', 'Fotos vom iPad', d.stuecke.filter(x => x.jobs)), gruppe('camera', 'Kamera an der Fräse', d.stuecke.filter(x => !x.jobs))].filter(Boolean);
    if (ganze.length) { const g = el('div', 'wk-liste'); g.append(...ganze); l.unshift(W().karte('', W().kopf('folder', 'Projekte'), g)); }
    p.s.replaceChildren(...(l.length ? l : [W().leer('video', 'Noch nichts gefilmt')]));
  }

  // ---------------- the piece
  const ipad = (mappe, s) => '/werkstatt/bild?was=ipadbild&mappe=' + enc(mappe) + '&job=' + enc(s.job) + '&n=' + (s.n != null ? s.n : Math.floor(s.bilder / 500));
  async function stueck(mappe, k) {          // (k: this film at once)
    if (E) { if (E.mappe !== mappe) { E.zu(); setTimeout(() => stueck(mappe, k), 300); } else if (k) lade().then(() => hin(k)); return; }
    E = seite('Zeitraffer', '', () => { clearTimeout(E.uhr); E = null; }); Object.assign(E, { mappe, d: null, uhr: 0, an: new Set(), sek: 30, fuss: el('div', 'fi-fuss') }); E.fuss.hidden = true; E.l.append(E.fuss); E.s.append(W().leer('loader-circle', '')); E.s.firstChild.firstChild.classList.add('vi-dreht'); lade().then(() => k && hin(k));
  }
  const hin = k => { const f = E && E.d && E.d.filme.find(x => x.k === k); if (f) film(f); };
  async function lade() {
    const e = E, d = await W().hol('filme', '&mappe=' + enc(e.mappe)); if (E !== e) return;
    if (!d.filme) { e.s.replaceChildren(W().leer('wifi-off', d.fehler || 'Nicht erreichbar', '', W().taste('wk-gross leise', 'refresh-cw', 'Nochmal', () => lade()))); return; }
    e.d = d.filme; e.name.textContent = d.filme.titel || 'Zeitraffer'; mal(); if (laeuft(e.d.rechnet)) warte();
  }
  const laeuft = r => !!r && (r.z === 'wartet' || r.z === 'laeuft');
  async function warte() {          // (only how far it is; when it is done, everything once more and the film at once)
    const e = E; clearTimeout(e.uhr); e.uhr = setTimeout(async () => {
      const d = await W().hol('filme', '&nur=1&mappe=' + enc(e.mappe)); if (E !== e) return; if (d.fehler) { warte(); return; } const r = d.filme.rechnet; e.d.rechnet = r;
      if (laeuft(r)) { malStand(); warte(); return; } await lade(); if (E !== e) return; const f = r && r.z === 'fertig' && e.d.filme.find(x => x.k === r.k); if (f) film(f); else if (r && r.z === 'fehler') W().toast(r.fehler, 7000);
    }, 1200);
  }
  function film(f) {
    const e = E, namen = f.namen || []; zeig({ src: adr(e.mappe, f.k), bild: adr(e.mappe, f.bild), name: e.d.titel || 'Zeitraffer', datei: f.name + '.mp4', klein: [laenge(f.sek), mb(f.mb), namen.length > 3 ? namen.length + ' Jobs' : namen.join(' · ')].filter(Boolean).join(' · '),
      weg: async () => { const d = await W().tu('film', 'weg', { mappe: e.mappe, k: f.k }); if (!d) return false; if (E === e) { e.d = d.filme; mal(); } W().toast('Film gelöscht', 2500); return true; } });
  }
  const klein = (f, c) => { const b = el('span', 'fi-b ' + (c || '')); if (f.bild) { const i = el('img'); i.alt = ''; i.loading = 'lazy'; i.src = adr(E.mappe, f.bild); i.onerror = () => i.remove(); b.append(i); } b.append(bild('play')); return b; };
  function malStand() {
    const r = E.d.rechnet, da = E.s.querySelector('.fi-stand'); if (!da) return; da.hidden = !laeuft(r); if (da.hidden) return; const p = Math.round(100 * r.anteil);
    da.replaceChildren(el('b', '', r.z === 'wartet' ? 'Wartet auf das Video davor' : 'Video entsteht'), W().balken(p), el('small', '', r.z === 'wartet' ? 'Server' : p + ' % · ' + (r.rechner || 'Packt ein')), W().taste('fi-halt', 'x', '', async () => { const d = await W().tu('film', 'halt', { mappe: E.mappe }); if (d && E) { E.d = d.filme; mal(); } }, 'Abbrechen'));
  }
  function mal() {
    const d = E.d, teile = [el('div', 'fi-stand')]; teile[0].setAttribute('role', 'status');
    if (d.filme.length) { const g = el('div', 'fi-gitter'); d.filme.forEach(f => { const k = el('button', 'fi-k'); k.type = 'button'; k.onclick = () => film(f); const n = f.namen || []; k.append(klein(f, f.hoch ? 'hoch' : ''), el('b', '', n.length === 1 ? n[0] : n.length === d.serien.length ? 'Alle Jobs' : n.length + ' Jobs'), el('small', '', laenge(f.sek) + ' · ' + tag(f.t))); g.append(k); }); teile.push(g); }
    if (d.projekt) teile.push(W().karte('fi-ganz', W().zeile(bild('folder'), 'Projektvideo', d.projekt.titel + ' · ' + d.projekt.n + ' Aufnahmen', bild('chevron-right'), () => window.VibeProjektfilm.auf(d.projekt.projekt))));
    if (d.serien.length) teile.push(wahl());
    if (d.laeufe.length) { const l = el('div', 'wk-liste'); d.laeufe.forEach(f => l.append(W().zeile(klein(f), f.name, [tag(f.t), f.min ? W().dauer(f.min) + ' gefräst' : ''].filter(Boolean).join(' · '), bild('chevron-right'), () => zeig({ src: adr(d.mappe, f.k), bild: f.bild && adr(d.mappe, f.bild), name: f.name, datei: (d.titel + ' ' + f.name).replace(/[\\/:*?"<>|]+/g, '-') + '.mp4', klein: [tag(f.t), f.min ? W().dauer(f.min) + ' gefräst' : '', mb(f.mb)].filter(Boolean).join(' · '), roh: f.roh.map(r => [adr(d.mappe, r.k), 'Ganze Aufnahme, ' + mb(r.mb)]) })))); teile.push(W().karte('', W().kopf('camera', 'Kamera an der Fräse'), l)); }
    if (teile.length === 1) teile.push(W().leer('video', 'Noch nichts gefilmt')); const y = E.s.scrollTop; E.s.replaceChildren(...teile); E.s.scrollTop = y; malStand(); fuss();
  }

  // ---------------- a new one: tick the jobs the iPad has pictures of; then, at the foot, how long and the order
  function haken(t, k, links, fn) { const z = el('button', 'fi-z'), h = el('span', 'fi-h'), x = el('span', 'wk-zt'); z.type = 'button'; z.setAttribute('role', 'checkbox'); h.append(bild('check')); x.append(el('b', '', t)); if (k) x.append(el('small', '', k)); z.append(h, x, ...[links].filter(Boolean)); z.onclick = fn; return z; }
  function wahl() {
    const e = E, s = e.d.serien, l = el('div', 'fi-wahl'), stell = () => { l.querySelectorAll('[data-job]').forEach(z => z.setAttribute('aria-checked', String(e.an.has(z.dataset.job)))); if (alles) alles.setAttribute('aria-checked', e.an.size === s.length ? 'true' : e.an.size ? 'mixed' : 'false'); fuss(); };
    const alles = s.length > 1 && haken('Alle Jobs', '', null, () => { if (e.an.size === s.length) e.an.clear(); else s.forEach(x => e.an.add(x.job)); stell(); }); if (alles) { alles.classList.add('fi-alle'); l.append(alles); }
    s.forEach(x => { const b = el('span', 'fi-b hoch'), i = el('img'); i.alt = ''; i.loading = 'lazy'; i.src = ipad(e.mappe, x); i.onerror = () => i.remove(); b.append(i); const z = haken(x.name, x.bilder.toLocaleString('de-DE') + ' Fotos · ' + tag(x.von), b, () => { if (e.an.has(x.job)) e.an.delete(x.job); else e.an.add(x.job); stell(); }); z.dataset.job = x.job; l.append(z); });
    stell(); return W().karte('', W().kopf('tablet', 'Fotos vom iPad'), el('p', 'wk-hin', 'Jobs für das Video anhaken'), l);
  }
  function fuss() {
    const e = E, n = e.d.serien.filter(s => e.an.has(s.job)), bilder = n.reduce((s, x) => s + x.bilder, 0); e.fuss.hidden = !n.length; if (!n.length) return; const echt = Math.min(e.sek, bilder / 12), seg = el('div', 'wk-stufen fi-lang'), dran = laeuft(e.d.rechnet);
    e.d.laengen.forEach(s => { const x = W().taste(s === e.sek ? 'an' : '', '', laenge(s), () => { e.sek = s; fuss(); }); x.setAttribute('aria-pressed', String(s === e.sek)); seg.append(x); });
    const los = W().taste('wk-gross', 'video', dran ? 'Erst das Video davor' : 'Video aus ' + (n.length === 1 ? 'einem Job' : n.length + ' Jobs') + (echt < e.sek * .95 ? ', ' + laenge(echt) : ''), async () => {
      los.disabled = true; const r = await W().tu('film', 'rechnen', { mappe: e.mappe, jobs: n.map(s => s.job), sek: e.sek }); if (E !== e) return; if (!r) { fuss(); return; } e.an.clear(); e.d = r.filme; mal(); warte(); e.s.scrollTo({ top: 0, behavior: 'smooth' }); });
    los.disabled = bilder < 10 || dran; e.fuss.replaceChildren(seg, los);
  }

  window.VibeFilm = { regler, alle, stueck, zeig, zeigBilder, teilen, knoepfe, kannTeilen, speichern, mb, bau: { seite, haken, laenge, tag, dreht, laeuft } };          // (bau: for the film of a whole project, vibe-projektfilm.js)
  { const s = document.createElement('script'); s.src = '/project-assets/vibe-projektfilm.js'; document.head.append(s); }
})();

// vibe-musik.js: music in the workshop: the owner's Jellyfin on the workshop's speaker (werkstatt_musik.py).
// One tap on Musik shows artists and genres, one more plays or shuffles. A page over the workshop: search, Interpreten · Genres · Neu, one opened (Mischen / Abspielen, its albums or tracks), the player at the bottom. Not connected yet: one button, and the owner confirms the code in Jellyfin.
(() => {
  'use strict';
  let W = null, ebene = null, zustand = null, uhr = 0, listen = {}, wo = [], suchuhr = 0, zuletzt = '';
  const zeit = s => Math.floor(s / 60) + ':' + String(Math.floor(s % 60)).padStart(2, '0');
  const LISTEN = [['interpreten', 'Interpreten'], ['genres', 'Genres'], ['alben', 'Neu']];

  async function lies(q) {
    const r = await fetch('/werkstatt/stand?was=bibliothek&' + new URLSearchParams(q), { cache: 'no-store' }), d = await VibeJson(r);
    if (!r.ok) throw Error(d.error || 'Jellyfin antwortet nicht'); return d;
  }
  async function tu(was, mehr) { const d = await W.tu('musik', was, mehr); if (d && d.musik) { zustand = d.musik; malen(); } return d; }
  const spiele = (x, mischen, ab) => { if (ebene) ebene.bar.classList.add('wartet'); return tu('spiele', { art: x.art, id: x.id, mischen: !!mischen, ab: ab || '' }).finally(() => { if (ebene) ebene.bar.classList.remove('wartet'); }); };

  function cover(x, c) {
    const b = W.el('span', 'mu-bild ' + (c || '')), i = x.bild && W.el('img');
    if (i) { i.loading = 'lazy'; i.alt = ''; i.src = '/werkstatt/bild?was=musik&id=' + x.bild; i.onerror = () => { i.remove(); b.append(W.bild(x.art === 'interpret' ? 'mic' : 'music')); }; b.append(i); } else b.append(W.bild(x.art === 'interpret' ? 'mic' : 'music')); return b;
  }
  // ---------------- lists
  const kachel = x => { const k = W.el('button', 'mu-kachel ' + x.art); k.type = 'button'; k.append(cover(x), W.el('b', '', x.name)); if (x.klein) k.append(W.el('small', '', x.klein)); k.onclick = () => oeffne(x); return k; };
  const gitter = (l, c) => { const g = W.el('div', 'mu-gitter ' + (c || '')); g.append(...l.map(kachel)); return g; };
  const genre = l => { const g = W.el('div', 'mu-genres'); g.append(...l.map(x => { const z = W.el('div', 'mu-genre'), a = W.taste('', '', x.name, () => oeffne(x)), m = W.taste('mu-rund', 'shuffle', '', () => spiele(x, true), x.name + ' mischen'); a.prepend(cover(x, 'klein')); z.append(a, m); return z; })); return g; };
  function titel(l, quelle) {
    const box = W.el('div', 'wk-liste'), album = quelle && quelle.art === 'album', bunt = album && l.some(t => t.von !== l[0].von); l.forEach(t => { const m = W.zeile(album ? W.el('span', 'mu-nr', t.nr != null ? String(t.nr) : '') : cover(t, 'klein'), t.name, album ? (bunt ? t.von : '') : t.klein, W.el('small', '', t.s ? zeit(t.s) : ''), () => (quelle ? spiele(quelle, false, t.id) : spiele(t, false))); m.dataset.id = t.id; box.append(m); }); return box;
  }
  const abschnitt = (t, inhalt) => { const s = W.el('section', 'mu-ab'); s.append(W.el('h2', '', t), inhalt); return s; };

  // ---------------- the page
  async function zeige(was, bau) {          // (a newer tap wins over a slow answer)
    const nr = ++zeige.nr, l = ebene.leib; l.replaceChildren(W.leer('loader-circle', '')); l.firstChild.firstChild.classList.add('vi-dreht'); l.scrollTop = 0;
    try { const d = await was(); if (nr === zeige.nr && ebene) l.replaceChildren(...bau(d)); } catch (e) { if (nr === zeige.nr && ebene) l.replaceChildren(W.leer('triangle-alert', e.message)); }
  }
  zeige.nr = 0;
  function kopf() {
    const oben = wo[wo.length - 1]; ebene.name.textContent = oben ? oben.name : 'Musik'; ebene.suche.hidden = ebene.reiter.hidden = !!oben || !(zustand && zustand.verbunden);
    [...ebene.reiter.children].forEach(b => b.classList.toggle('an', b.dataset.k === ebene.liste)); ebene.reiter.classList.toggle('suche', !!ebene.feld.value.trim());
  }
  function start() {
    wo = []; kopf(); const k = ebene.liste, s = ebene.feld.value.trim();
    if (s) return zeige(() => lies({ suche: s }), d => { const t = []; if (d.interpreten.length) t.push(abschnitt('Interpreten', gitter(d.interpreten))); if (d.alben.length) t.push(abschnitt('Alben', gitter(d.alben))); if (d.titel.length) t.push(abschnitt('Titel', titel(d.titel))); return t.length ? t : [W.leer('search', 'Nichts gefunden')]; });
    return zeige(async () => listen[k] || (listen[k] = await lies({ liste: k })), d => { const l = d[k], alles = W.taste('wk-gross', 'shuffle', 'Alles mischen', () => spiele({ art: 'alles', id: '' }, true)); return l.length ? [alles, k === 'genres' ? genre(l) : gitter(l)] : [W.leer('music', 'Noch keine Musik in Jellyfin')]; });
  }
  function oeffne(x) {
    wo.push(x); x.zu = W.schicht(() => { wo.pop(); if (ebene) { const o = wo.pop(); if (o) { kopf(); male(o); wo.push(o); kopf(); } else start(); } }); kopf(); male(x);
  }
  function zuIhm(x) {          // a tap on the running artist at the bottom leads to that artist
    const o = wo[wo.length - 1]; if (o && o.art === 'interpret' && o.id === x.id) { ebene.leib.scrollTo({ top: 0, behavior: 'smooth' }); return; } ebene.feld.blur(); oeffne({ art: 'interpret', id: x.id, name: x.name, bild: x.id });
  }
  function male(x) {
    zeige(() => lies({ liste: x.art, id: x.id }), d => {
      const k = W.el('div', 'mu-kopf'), r = W.el('div', 'wk-reihe'); if (x.bild) k.append(cover(x, x.art === 'interpret' ? 'rund gross' : 'gross')); const t = W.el('div'); t.append(W.el('h2', '', x.name)); if (x.klein) t.append(W.el('small', '', x.klein));
      r.append(W.taste('wk-gross', 'shuffle', 'Mischen', () => spiele(x, true)), W.taste('wk-gross leise', 'play', 'Abspielen', () => spiele(x, false))); t.append(r); k.append(t);
      return [k, d.titel ? titel(d.titel, x) : (d.alben || []).length ? abschnitt('Alben', gitter(d.alben)) : W.el('span')];
    });
  }
  function verbinden() {
    const s = zustand || {}, b = W.leer('music', s.code ? 'Code ' + s.code.replace(/(\d{3})(\d{3})/, '$1 $2') : 'Deine Musik aus Jellyfin', s.code ? 'Öffne Jellyfin und bestätige einmal' : ''); b.classList.add('mu-verb');
    if (s.code) { const a = W.el('a', 'wk-gross'); a.href = s.link; a.target = '_blank'; a.rel = 'noopener'; a.append(W.bild('arrow-up-right'), W.el('span', '', 'In Jellyfin bestätigen')); b.append(a); }
    else b.append(W.taste('wk-gross', 'link', 'Jellyfin verbinden', async e => { e.currentTarget.disabled = true; await tu('verbinden'); zuletzt = ''; malen(); }));
    ebene.leib.replaceChildren(b);
  }
  function malen() {
    if (!ebene || !zustand) return; const s = zustand, sig = [s.verbunden, s.code].join('|');
    if (sig !== zuletzt) { zuletzt = sig; kopf(); if (s.verbunden) { if (!wo.length) start(); } else verbinden(); }
    const an = s.spielt || s.pause; ebene.bar.hidden = !s.box; if (!s.box) return;
    const j = JSON.stringify([s.titel, s.interpret, s.bild, an, s.spielt, s.wer]); if (j !== ebene.sig) {
      ebene.sig = j; const wer = an && s.wer, m = W.el('span', 'wk-zt'), links = W.el(wer ? 'button' : 'span', 'mu-wer'); if (wer) { links.type = 'button'; links.onclick = () => zuIhm(wer); links.setAttribute('aria-label', 'Zu ' + wer.name); } m.append(W.el('b', '', an ? s.titel || 'Musik' : 'Nichts läuft'), W.el('small', '', an ? s.interpret || '' : 'Technikraum'));
      const p = W.taste('mu-play', s.spielt ? 'pause' : 'play', '', () => tu('spiel'), s.spielt ? 'Pause' : 'Weiter'); links.append(cover({ bild: an ? s.bild : null }, 'klein'), m); ebene.oben.replaceChildren(links, W.taste('mu-rund', 'skip-back', '', () => tu('zurueck'), 'Zurück'), p, W.taste('mu-rund', 'skip-forward', '', () => tu('weiter'), 'Nächster Titel'));
    }
    ebene.fort.style.width = an && s.dauer ? 100 * s.pos / s.dauer + '%' : '0'; if (document.activeElement !== ebene.laut && !ebene.zieht) ebene.laut.value = s.laut;
    ebene.leib.querySelectorAll('[data-id]').forEach(z => z.classList.toggle('laeuft', an && z.dataset.id === s.id));
  }
  async function lade() {
    clearTimeout(uhr); if (!ebene) return; const d = await W.hol('musik'); if (!ebene) return;
    if (d.musik) { zustand = d.musik; malen(); } else if (d.fehler && !zustand) ebene.leib.replaceChildren(W.leer('triangle-alert', d.fehler));
    if (!document.hidden) uhr = setTimeout(lade, zustand && zustand.code ? 2000 : 4000);
  }
  function auf() {
    W = window.VibeWerkstatt; if (ebene) return; const l = W.el('section', 'wk-rahmen mu'), k = W.el('header', 'wk-kopf'), name = W.el('b', '', 'Musik'), leib = W.el('div', 'mu-leib'), suche = W.el('div', 'mu-suche'), feld = W.el('input'), reiter = W.el('div', 'wk-stufen mu-reiter'), bar = W.el('footer', 'mu-bar'), oben = W.el('div', 'mu-oben'), unten = W.el('div', 'mu-unten'), laut = W.el('input'), strich = W.el('div', 'mu-strich'), fort = W.el('i');
    const zu = W.schicht(() => { l.remove(); ebene = null; clearTimeout(uhr); wo = []; W.lade(); });
    k.append(W.taste('wk-zu', 'chevron-left', '', () => (wo.length ? history.back() : zu()), 'Zurück'), name);
    feld.type = 'search'; feld.placeholder = 'Suchen'; feld.setAttribute('aria-label', 'Musik suchen'); feld.autocomplete = 'off'; feld.oninput = () => { clearTimeout(suchuhr); suchuhr = setTimeout(start, 350); }; suche.append(W.bild('search'), feld);
    LISTEN.forEach(([x, t]) => { const b = W.taste('', '', t, () => { ebene.liste = x; feld.value = ''; start(); }); b.dataset.k = x; reiter.append(b); });
    laut.type = 'range'; laut.min = 0; laut.max = 100; laut.setAttribute('aria-label', 'Lautstärke'); laut.oninput = () => { ebene.zieht = true; }; laut.onchange = () => { ebene.zieht = false; tu('laut', { wert: laut.value / 100 }); laut.blur(); };
    strich.append(fort); unten.append(W.bild('volume-2'), laut); bar.append(strich, oben, unten); bar.hidden = true; suche.hidden = reiter.hidden = true; leib.dataset.foto = leib.dataset.enOk = oben.dataset.foto = oben.dataset.enOk = ''; l.append(k, suche, reiter, leib, bar); document.body.append(l);          // (names and covers as they come: vibe/test/handy/blick.mjs)
    ebene = { l, name, leib, suche, feld, reiter, bar, oben, laut, fort, liste: 'interpreten' }; zuletzt = ''; zustand = null; leib.replaceChildren(W.leer('loader-circle', '')); leib.firstChild.firstChild.classList.add('vi-dreht'); lade();
  }
  document.addEventListener('visibilitychange', () => { if (!document.hidden && ebene) lade(); });
  window.VibeMusik = { auf };
})();

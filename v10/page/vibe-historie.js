// vibe-historie.js — everything that was printed before vibeFab, brought into the archive with one button (werkstatt_historie.py): out of the Bambu account, from the printer's own storage, from Klipper, or print files that are chosen.
//   VibeHistorie.auf(W)          the sheet          VibeHistorie.zeile(W)      a line that leads to it (settings, setup)
(() => {
  'use strict';
  let W = null, d = null, b = null, uhr = 0, wo = ''; const el = (...a) => W.el(...a), klein = t => el('p', 've-klein', t);
  async function tu(tun, mehr) { const r = await W.tu('historie', '', Object.assign({ tun }, mehr)); if (r && r.historie) { d = r.historie; male(); } return !!r; }
  function warte() { clearTimeout(uhr); uhr = setTimeout(async () => { if (!b || !b.box.isConnected) return; const r = await W.hol('historie'); if (r.historie) d = r.historie; male(); }, 900); }
  function eingabe(platz, art, knopf, los, wert) {          // one field, one button: Enter does the same
    const f = el('form', 've-form'), i = el('input'), t = W.taste('wk-gross', '', knopf, () => f.requestSubmit()); Object.assign(i, { type: art === 'zahl' ? 'text' : art, placeholder: platz, value: wert || '', autocomplete: art === 'zahl' ? 'one-time-code' : art === 'email' ? 'email' : 'off' }); if (art === 'zahl') i.inputMode = 'numeric'; i.setAttribute('aria-label', platz); t.type = 'submit'; t.onclick = null;
    f.onsubmit = async e => { e.preventDefault(); if (!i.value.trim() || t.disabled) return; t.disabled = true; await los(i.value.trim()); t.disabled = false; }; f.append(i, t); return f;
  }
  const weg = (icon, titel, text, ...rein) => { const s = el('section', 'vh-weg'), k = el('div', 'vh-kopf'), t = el('span', 'wk-zt'); t.append(el('b', '', titel), el('small', '', text)); k.append(W.bild(icon), t); s.append(k, ...rein.filter(Boolean)); return s; };
  async function dateien(l) {
    const alle = [...l].filter(f => /\.3mf$/i.test(f.name)); if (!alle.length) { W.toast('Das sind keine Druckdateien (.3mf)', 4000); return; } let neu = 0, n = 0; wo = 'datei';
    for (const f of alle) { d = Object.assign({}, d, { z: 'holt', n, von: alle.length, text: '' }); male(); try { const r = await fetch('/werkstatt/historie?name=' + encodeURIComponent(f.name) + '&t=' + Math.round(f.lastModified / 1000), { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Project-Token': document.body.dataset.token }, body: f }), a = await r.json(); if (r.ok && a.neu) neu++; } catch { /* the next one */ } n++; }
    wo = ''; d = Object.assign({}, d, { z: 'fertig', neu, n, von: alle.length }); male();
  }
  function male() {
    if (!b || !b.box.isConnected) return; const a = document.activeElement; if (a && b.inn.contains(a) && a.tagName === 'INPUT' && a.value && d.z !== 'holt' && a.dataset.z === d.z) return; const out = [];
    if (d.z === 'holt') { out.push(el('p', 've-klein', d.text === 'bilder' ? 'Holt die Bilder' : 'Holt Deine Drucke'), W.balken(d.von ? 100 * d.n / d.von : 3), el('p', 'vh-zahl', d.von ? d.n + ' von ' + d.von : '')); if (wo !== 'datei') warte(); }
    else if (d.z === 'code' || d.z === 'tfa') out.push(klein(d.z === 'code' ? 'Bambu hat Dir einen Code geschickt.' : 'Jetzt noch der Code aus Deiner Authenticator-App.'), eingabe('Code', 'zahl', 'Drucke holen', c => tu('code', { code: c })), W.taste('wk-gross leise', '', 'Zurück', () => tu('zurueck')));
    else {
      if (d.z === 'fertig') out.push(W.zeile(W.bild('circle-check', 've-da'), d.neu ? (d.neu === 1 ? 'Ein Druck ist dazugekommen' : d.neu + ' Drucke sind dazugekommen') : 'Nichts Neues dabei', '', '', () => { b.zu(); if (window.VibeArchiv && window.VibeArchiv.auf) window.VibeArchiv.auf(W); }));
      if (d.z === 'fehler') out.push(W.zeile(W.bild('circle-alert', 'warn'), 'Hat nicht geklappt', d.text, ''));
      out.push(weg('cloud', 'Aus Deinem Bambu-Konto', 'Jeder Druck mit Bild und Filament, auch von Druckern, die Du nicht mehr hast.', d.angemeldet ? W.taste('wk-gross', 'download', 'Alles holen', () => tu('holen', { quelle: 'konto' })) : eingabe('Deine E-Mail bei Bambu', 'email', 'Code schicken', m => tu('mail', { mail: m })), d.angemeldet ? null : klein('Kein Passwort nötig. Adresse und Zugang werden nicht gespeichert.')));
      if (d.kurz) out.push(weg('3d-druck', 'Vom Speicher des ' + d.kurz, d.drucker ? 'Die Druckdateien, die dort noch liegen.' : 'Schalt ihn dafür ein.', d.drucker ? W.taste('wk-gross leise', 'download', 'Dateien holen', () => tu('holen', { quelle: 'drucker' })) : null));
      const k = d.klipper || []; if (k.length || !d.kurz) out.push(weg('server', 'Von einem Drucker mit Klipper', 'Sein ganzer Verlauf, ohne Konto.', ...k.map(x => W.taste('wk-gross leise', 'download', x.name === 'Klipper' ? x.adresse.replace(/^https?:\/\//, '') : x.name, () => tu('holen', { quelle: 'klipper', adresse: x.adresse }))), k.length ? null : eingabe('192.168.178.40', 'text', 'Verlauf holen', a2 => tu('holen', { quelle: 'klipper', adresse: a2 }))));
      const i = el('input'); i.type = 'file'; i.multiple = true; i.hidden = true; i.accept = '.3mf,model/3mf,application/octet-stream'; i.onchange = () => { const l = [...i.files]; i.value = ''; dateien(l); }; out.push(weg('folder', 'Aus Deinen Dateien', 'Fertige Druckdateien (.3mf) von diesem Gerät.', W.taste('wk-gross leise', 'folder', 'Dateien wählen', () => i.click()), i));
      if (d.geholt) out.push(W.taste('wk-gross leise', 'trash-2', 'Geholte Drucke wieder entfernen', async () => { if (await tu('vergessen')) W.toast('Sind wieder weg', 3000); }));
    }
    b.inn.replaceChildren(...out.filter(Boolean)); b.inn.querySelectorAll('input').forEach(q => { q.dataset.z = d.z; });
  }
  async function auf(w) { W = w; b = W.blatt('Frühere Drucke', () => { clearTimeout(uhr); if (wo !== 'datei') W.lade(); }); b.inn.append(W.leer('loader-circle', '')); const r = await W.hol('historie'); if (!b.box.isConnected) return; if (!r.historie) { b.inn.replaceChildren(W.leer('triangle-alert', r.fehler || 'Nicht erreichbar')); return; } d = r.historie; male(); }
  window.VibeHistorie = { auf, zeile: w => { const z = w.taste('wk-z ve-z', '', '', () => auf(w), 'Frühere Drucke'), t = w.el('span', 'wk-zt'); t.append(w.el('b', '', 'Frühere Drucke'), w.el('small', '', 'Alles holen, was Du schon gedruckt hast')); z.append(w.bild('history'), t, w.bild('chevron-right')); return z; } };
})();

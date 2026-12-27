// vibe-laden.js — "Auf den X2D": puts a finished print file on the printer (werkstatt_x2d_netz.py). The user starts it there. The slicer hangs the button under a sliced plate; the workshop uses the form for the printer's code.
//   VibeLaden.knopf(file, { laden })   the button: loads, waits for the printer, shows how far it is; laden() orders another way (the archive)
//   VibeLaden.verbinden(then)          the form for the access code from the printer's display, needed once
//   VibeLaden.karte(netz, then)        the workshop's card while the code is missing (or another printer answers there), else null
// Its looks are in vibe-push.css.
(() => {
  'use strict';
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; }, bild = (n, dreht) => { const s = window.VibeIcons.bild(n); if (dreht) s.classList.add('vi-dreht'); return s; };
  const projekt = (location.pathname.match(/^\/p\/([0-9a-f]{20})\//) || [])[1], basis = projekt ? '/p/' + projekt + '/vibe/slicer/' : '', toast = (t, ms) => window.VibeToast(t, ms || 5000);
  const token = () => document.body.dataset.token || (document.querySelector('meta[name="project-token"]') || {}).content || '';
  async function ruf(weg, daten) {
    const r = await fetch(weg, daten === undefined ? { cache: 'no-store' } : { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': token() }, body: JSON.stringify(daten) }), d = await VibeJson(r);
    if (!r.ok) throw Error(d.error || 'Das ging nicht.'); return d.netz || d;
  }
  const lies = datei => ruf(basis ? basis + 'drucker?datei=' + encodeURIComponent(datei) : '/werkstatt/stand?was=x2d&datei=' + encodeURIComponent(datei));
  const sende = (was, mehr) => (basis ? ruf(basis + 'drucker', Object.assign({ was }, mehr)) : ruf('/werkstatt/tat', Object.assign({ bereich: 'drucker', was }, mehr)));

  function verbinden(danach) {
    const b = (window.VibeSchale || window.VibeWerkstatt).blatt(VIBE.drucker + ' verbinden'), form = el('form', 'vl-code'), i = el('input'), los = el('button', 'vl-los', 'Verbinden'), hin = el('p', '', 'Der Zugangscode steht am Drucker unter Einstellungen, LAN Only.');
    i.type = 'text'; i.maxLength = 12; i.autocomplete = 'off'; i.spellcheck = false; i.setAttribute('autocapitalize', 'off'); i.setAttribute('autocorrect', 'off'); i.placeholder = '8 Zeichen'; i.setAttribute('aria-label', 'Zugangscode'); los.type = 'submit';
    form.append(hin, i, los); (b.leib || b.inn).append(form); setTimeout(() => i.focus(), 60);
    form.onsubmit = async e => {
      e.preventDefault(); if (!i.value.trim()) { i.focus(); return; } los.disabled = true; los.textContent = 'Fragt den Drucker …';
      try { const d = await sende('code', { code: i.value }); b.zu(); toast(d.geprueft ? VIBE.drucker + ' ist verbunden' : 'Gemerkt. Geprüft wird er, sobald der ' + VIBE.drucker + ' an ist', 5000); if (danach) danach(d); }
      catch (x) { hin.textContent = x.message; hin.className = 'falsch'; los.disabled = false; los.textContent = 'Verbinden'; i.select(); }
    };
  }

  const lebt = new Set();          // (every button that is on the page: one listener looks after them)
  document.addEventListener('visibilitychange', () => { if (!document.hidden) lebt.forEach(k => { if (k.box.isConnected) k.blick(); else lebt.delete(k); }); });

  function knopf(datei, { laden } = {}) {
    const box = el('div', 'vl'), b = el('button', 'vl-los'), f = el('i', 'vl-fort'), zeile = el('div', 'vl-zeile'); let s = null, uhr = 0, da = false, sig = ''; b.type = 'button'; box.append(b, zeile);
    const e = () => (s && s.eintrag) || {}, z = () => (s && s.fehlt === 'code' && e().z !== 'da' ? 'code' : e().z || '');
    function mal() {
      const x = e(), was = z(), j = [was, x.prozent, x.text, s && s.falsch].join(); f.style.width = was === 'laedt' ? (x.prozent || 0) + '%' : '0'; if (j === sig) return; sig = j;
      const [icon, text] = { wartet: ['clock', 'Wartet auf den ' + VIBE.drucker], laedt: ['upload', 'Lädt ' + (x.prozent || 0) + ' %'], da: x && x.druckt != null ? ['3d-druck', 'Druckt gerade, ' + x.druckt + ' %'] : ['circle-check', 'Liegt auf dem ' + VIBE.drucker], fehler: ['refresh-cw', 'Nochmal laden'], code: ['3d-druck', 'Auf den ' + VIBE.drucker] }[was] || ['3d-druck', 'Auf den ' + VIBE.drucker];
      box.className = 'vl ' + was + (was === 'wartet' || was === 'da' ? ' ruhig' : ''); b.disabled = was === 'laedt'; b.replaceChildren(f, bild(icon), el('span', '', text)); zeile.replaceChildren();
      if (was === 'da' || was === 'fehler' || was === 'wartet') zeile.append(el('span', '', x.text || ''));
      if (was === 'code' && s.falsch) zeile.append(el('span', '', 'Der Code am Drucker ist ein anderer'));
      if (was === 'wartet') { const w = el('button', '', 'Nicht laden'); w.type = 'button'; w.onclick = async () => { try { s = await sende('weg', { id: x.id }); s.eintrag = null; } catch (err) { toast(err.message); } mal(); }; zeile.append(w); }
    }
    async function blick() {
      clearTimeout(uhr); if (da && !box.isConnected) return; da = da || box.isConnected;
      if (!document.hidden) try { s = await lies(datei); mal(); } catch { /* the next look */ }
      const was = z(); if (was === 'laedt' || was === 'wartet') uhr = setTimeout(blick, was === 'laedt' ? 700 : 2500);
    }
    async function los() {
      if (z() === 'wartet') return; b.disabled = true;
      try { s = await (laden ? laden() : ruf(basis + 'laden', { datei })); if (!s || !('eintrag' in s)) s = await lies(datei); sig = ''; mal(); if (s.fehlt === 'code') code(); else blick(); } catch (x) { toast(x.message, 7000); b.disabled = false; }
    }
    const code = () => verbinden(() => (e().z ? blick() : los()));          // (an order that waits for the code goes by itself then)
    b.onclick = () => {
      if (s && s.fehlt === 'adresse') toast('Die Adresse des Druckers fehlt noch in den Einstellungen.', 6000);
      else if (s && s.fehlt === 'code') code(); else los();
    };
    lebt.add({ box, blick }); mal(); setTimeout(blick, 0); return box;
  }

  function karte(netz, danach) {
    if (!netz || (netz.fehlt !== 'code' && netz.grund !== 'fremd')) return null;
    const k = el('section', 'wk-karte'), h = el('div', 'wk-titel'), los = el('button', 'vl-los'); h.append(bild('3d-druck'), el('h2', '', netz.grund === 'fremd' ? 'Hier antwortet ein anderer Drucker' : netz.falsch ? 'Der Code am ' + VIBE.drucker + ' ist neu' : VIBE.drucker + ' verbinden')); los.type = 'button'; los.append(bild('key'), el('span', '', 'Code eingeben')); los.onclick = () => verbinden(danach); k.append(h, los); return k;
  }
  window.VibeLaden = { knopf, verbinden, karte };
})();

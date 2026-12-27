// vibe-zeitraffer.js — a second camera at the mill: a tablet films a time lapse.
// The device with the camera opens this page over the workshop and stays there. While the mill really cuts, a picture every five seconds goes
// to vibemill, which keeps them with the workpiece and makes the film. While nothing is cut (between jobs, while it measures, while the user sets up) it shows what
// it sees: a small picture every three seconds that nobody keeps. The screen stays awake; a camera
// that iOS took away is fetched again. Everyone else sees the newest picture in the tab Fräse (vibe-werkstatt.js).
// auf({ ident, titel }): this device films a manual step of the user, a picture every two seconds, until it is done (vibe-tisch.js).
(() => {
  'use strict';
  const ALLE = 5000, LIVE = 3000, HAND = 2000; let W = null, E = null;
  async function kamera() {
    try { E.strom = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: { ideal: 'environment' }, width: { ideal: 1920 }, height: { ideal: 1080 } } }); }
    catch (e) { E.strom = null; W.toast(e.name === 'NotAllowedError' ? 'Die Kamera ist nicht erlaubt' : 'Keine Kamera gefunden', 6000); mal(); return; }
    E.video.srcObject = E.strom; await E.video.play().catch(() => {}); E.war = true; wach(); mal();
  }
  async function wach() {          // (iOS lets go of the lock by itself: fetched again at once, and looked after every half minute)
    if (!E || !E.strom || document.visibilityState !== 'visible' || (E.sperre && !E.sperre.released)) return;
    try { const s = await navigator.wakeLock.request('screen'); if (!E) { s.release(); return; } E.sperre = s; E.wach = true; s.addEventListener('release', () => { if (E && E.sperre === s) { E.sperre = null; setTimeout(wach, 1000); } }); } catch { E.wach = false; } mal();
  }
  async function pruefen() {
    if (!E || !E.strom) return; const s = E.strom.getVideoTracks()[0];
    if (!s || s.readyState === 'ended') { E.strom.getTracks().forEach(x => x.stop()); E.strom = null; await kamera(); } else if (E.video.paused) E.video.play().catch(() => {}); wach();
  }
  async function bild(j) {
    const v = E.video, live = j.mappe === 'live', hand = j.mappe === 'tisch'; if (!v.videoWidth || E.sendet) return; E.sendet = true; const w = Math.min(live ? 1280 : hand ? 1600 : 1920, v.videoWidth), h = Math.round(v.videoHeight * w / v.videoWidth), c = E.leinwand; c.width = w; c.height = h; c.getContext('2d').drawImage(v, 0, 0, w, h);
    const b = await new Promise(r => c.toBlob(r, 'image/jpeg', live ? .72 : hand ? .8 : .85));
    try { const r = await fetch('/werkstatt/zeitraffer?mappe=' + encodeURIComponent(j.mappe) + '&datei=' + encodeURIComponent(j.datei || ''), { method: 'POST', headers: { 'Content-Type': 'image/jpeg', 'X-Project-Token': document.body.dataset.token }, body: b }), d = await r.json(); if (E && r.ok) { E.weg = false; if (d.bilder != null) E.n = d.bilder; if (d.aus && E.fest) { E.zu(); return; } } else if (E) E.weg = true; } catch { if (E) E.weg = true; }          // (Wi-Fi gone for a moment: the next picture comes in five seconds)
    if (E) E.sendet = false;
  }
  function mal() {
    if (!E) return; const j = E.jetzt || {}, an = !!E.strom, f = j.z === 'laeuft' && !j.wechsel; E.knopf.hidden = an; E.huelle.classList.toggle('an', an);
    E.stand.replaceChildren(W.el('i', 'wk-punkt'), W.el('b', '', !an ? (E.war ? 'Kamera weg' : 'Kamera aus') : E.weg ? 'Verbindung weg, probiert weiter' : f ? 'Nimmt auf' : 'Zeigt live'), W.el('small', '', E.n != null ? E.n + ' Bilder' : '')); E.stand.className = 'wk-lagez z-' + (!an ? 'aus' : f && !E.weg ? 'stoerung' : 'pause');
    E.wer.textContent = E.fest ? E.fest.titel : f ? [j.titel, j.name].filter(Boolean).join(' · ') : 'Nimmt auf, sobald ein Job läuft'; E.hin.hidden = !an || E.wach !== false; film();
  }
  function film() {
    const z = E.film || {}, sig = z.bilder >= 10 && z.mappe !== 'tisch' ? z.mappe : ''; if (sig === E.sig) return; E.sig = sig;          // (the camera keeps running under that page)
    E.reihe.replaceChildren(...(sig ? [W.taste('wk-gross leise', 'video', 'Videos', () => window.VibeFilm.stueck(sig))] : []));
  }
  async function lade() {
    if (!E) return; if (E.fest) { E.jetzt = { z: 'laeuft', titel: '', name: E.fest.titel, mappe: 'tisch', datei: E.fest.ident }; mal(); return; } const d = await W.hol('zeitraffer', '&neu=1'); if (!E) return; E.live = !!d.live; if (d.jetzt_fraese) { E.jetzt = d.jetzt_fraese; E.film = d.zeitraffer || {}; if (E.film.bilder != null) E.n = E.film.bilder; } mal();
  }
  function auf(fest) {          // (fest: { ident, titel, weg() })
    W = window.VibeWerkstatt; if (E) return; const l = W.el('section', 'wk-rahmen mu zr'), k = W.el('header', 'wk-kopf'), leib = W.el('div', 'mu-leib'), huelle = W.el('div', 'zr-bild'), video = W.el('video'), stand = W.el('div', 'wk-lagez'), wer = W.el('p', 'wk-hin'), reihe = W.el('div', 'wk-reihe'), hin = W.el('p', 'wk-hin warn', 'Bildschirm bleibt nicht wach: Automatische Sperre auf „Nie“, Stromsparmodus aus'), sicher = window.isSecureContext && navigator.mediaDevices;
    const knopf = sicher ? W.taste('wk-gross', 'camera', 'Kamera an', kamera) : W.el('a', 'wk-gross'); if (!sicher) { knopf.href = 'https://' + (document.body.dataset.name || location.host) + '/werkstatt#zeitraffer'; knopf.append(W.bild('lock'), W.el('span', '', 'Öffne es sicher, dann geht die Kamera')); }
    const zu = W.schicht(() => { const e = E; E = null; if (e.fest && e.fest.weg) e.fest.weg(); clearInterval(e.takt); clearInterval(e.wache); document.removeEventListener('visibilitychange', sicht); if (e.strom) e.strom.getTracks().forEach(x => x.stop()); if (e.sperre) e.sperre.release().catch(() => {}); l.remove(); W.lade(); }), sicht = () => { if (document.visibilityState === 'visible') pruefen(); };
    k.append(W.taste('wk-zu', 'chevron-left', '', zu, 'Zurück'), W.el('b', '', 'Zeitraffer')); video.muted = video.playsInline = video.autoplay = true; huelle.append(video, knopf); hin.hidden = true; leib.append(huelle, stand, wer, hin, reihe); l.append(k, leib); document.body.append(l);
    E = { zu, fest: fest && fest.ident ? fest : null, l, video, huelle, knopf, stand, wer, hin, reihe, leinwand: document.createElement('canvas'), n: null, letzt: 0, war: false }; if (E.fest) { reihe.append(W.taste('wk-gross', 'square', 'Aufnahme beenden', () => zu())); E.sig = ''; if (sicher) kamera(); } mal(); lade(); document.addEventListener('visibilitychange', sicht); let n = 0;
    E.takt = setInterval(() => { if (!E) return; if (++n % 3 === 0) lade(); const j = E.jetzt || {}; if (E.strom && j.z === 'laeuft' && !j.wechsel && j.mappe && Date.now() - E.letzt >= (j.mappe === 'tisch' ? HAND : ALLE) - 300) { E.letzt = Date.now(); bild(j); } else if (E.strom && E.live && Date.now() - E.letzt >= LIVE - 300) { E.letzt = Date.now(); bild({ mappe: 'live' }); } }, 1000); E.wache = setInterval(pruefen, 30000);
  }
  window.VibeZeitraffer = { auf };
})();

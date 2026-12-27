// vibe-rest.js — the board that is left over after an order. Leftover boards can be marked as workpieces so they are not thrown away, and then keep the same ID. Server: werkstatt_rest.py; its cut-outs come exactly out of the paths that were milled.
//   VibeRest.karte(r, mid, neu)     what happens with the board: asked once, or said (it came out of the stock: it stays there, changed). neu(): the page looks again
(() => {
  'use strict';
  const el = (...a) => window.VibeWerkstatt.el(...a), bild = (...a) => window.VibeWerkstatt.bild(...a);
  function karte(r, mid, neu) {
    const W = window.VibeWerkstatt, B = window.VibeBestand, k = W.karte('vr'), tu = (was, sagt) => async e => { e.currentTarget.disabled = true; const d = await W.tu('rest', was, { mappe: mid }); if (d && sagt) W.toast(sagt, 3000); neu(); };
    if (r.z === 'rechnet') { const z = el('div', 'wk-hinweis'), b = bild('loader-circle'); b.classList.add('vi-dreht'); z.append(b, el('span', '', 'Misst aus, was vom Brett bleibt')); return z; }
    if (r.z === 'weg') { const z = el('div', 'vr-weg'); z.append(el('span', '', 'Rest weggeworfen'), W.taste('wk-link', 'undo-2', 'Doch behalten', tu('zurueck'))); return z; }
    const h = el('div', 'vr-bild'); h.append(B.skizze(r)); k.append(W.kopf('layers', r.z === 'da' ? r.name : 'Rest vom Brett'), h, el('p', 'wk-hin', r.text));
    if (r.z === 'frage') { const z = el('div', 'wk-reihe'); z.append(W.taste('wk-gross', 'check', 'Behalten', tu('behalten', 'Steht jetzt im Bestand')), W.taste('wk-gross leise', 'x', 'Weg damit', tu('weg'))); k.append(z); return k; }
    const nr = el('p', 'vr-nr'); nr.append(el('b', '', r.nr), el('span', '', 'mit Filzstift draufschreiben')); if (r.nr) k.append(nr);
    const z = el('div', 'wk-reihe'); z.append(W.taste('wk-gross leise', 'boxes', 'Bestand', () => W.oeffne('#bestand')), W.taste('wk-gross leise', 'x', 'Doch weg', tu('weg', 'Nicht mehr im Bestand'))); k.append(z); return k;
  }
  window.VibeRest = { karte };
})();

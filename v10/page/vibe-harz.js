// vibe-harz.js — epoxy in the printer: it shakes the bubbles out and keeps the mould warm, which suits curing.
// How long is chosen with a tap, the file goes on the X2D, and the user starts it there.   VibeHarz.auf(order at the mill, or '')          Server: werkstatt_harz.py
(() => {
  'use strict';
  const NAME = { entgasen: ['Entgasen', q => q + ' min'], gelieren: ['Gelieren', q => q + ' h'], nach: ['Nachhärten', q => (q ? q + ' h' : 'Aus')] };
  function auf(mappe) {
    const W = window.VibeWerkstatt, el = W.el, b = W.blatt('Harz aushärten'), leib = b.leib || b.inn, w = { entgasen: 20, gelieren: 6, nach: 0, ruetteln: true }, oben = el('div', 'hz'), unten = el('div', 'hz-los'); leib.append(oben, unten); let n = 0;
    const frag = () => '&' + new URLSearchParams({ mappe, entgasen: w.entgasen, gelieren: w.gelieren, nach: w.nach, ruetteln: w.ruetteln ? 1 : 0 });
    async function mal() {
      const i = ++n, d = await W.hol('harz', frag()); if (i !== n || !oben.isConnected) return; if (d.fehler) { oben.replaceChildren(W.leer('wifi-off', d.fehler)); return; } const h = d.harz, t = [];
      for (const [k, [name, wort]] of Object.entries(NAME)) { const z = el('div', 'hz-z'), g = el('div', 'wk-stufen'); h.wahl[k].forEach(q => { const x = W.taste(q === h[k] ? 'an' : '', '', wort(q), () => { w[k] = q; mal(); }); x.setAttribute('aria-pressed', String(q === h[k])); g.append(x); }); z.append(el('span', '', name), g); t.push(z); }
      const s = el('button', 'wk-licht'); s.type = 'button'; s.setAttribute('role', 'switch'); s.setAttribute('aria-checked', String(h.ruetteln)); s.append(W.bild('vibrate'), el('span', '', 'Rütteln'), el('i', 'wk-lsch')); s.onclick = () => { w.ruetteln = !w.ruetteln; mal(); }; t.push(s);
      const r = el('div', 'wk-rest'); r.append(el('b', '', W.dauer(h.minuten)), el('span', '', 'im Drucker')); t.push(r); if (h.probe) { const p = W.karte('wk-hinweis stark', W.bild('triangle-alert'), el('span', '', 'Lass es das erste Mal ohne Harz laufen und bleib dabei.')); t.push(p); }
      const o = el('ol', 'wk-schr'); h.schritte.forEach(q => o.append(el('li', '', q))); t.push(o); oben.replaceChildren(...t);
      if (unten.dataset.name !== h.name && window.VibeLaden) { unten.dataset.name = h.name; unten.replaceChildren(window.VibeLaden.knopf(h.name, { laden: async () => { const x = await W.tu('harz', 'laden', Object.assign({ mappe }, w, { ruetteln: w.ruetteln ? 1 : 0 })); if (!x) throw Error('Das ging nicht.'); return x.netz; } })); }
    }
    mal();
  }
  window.VibeHarz = { auf };
})();

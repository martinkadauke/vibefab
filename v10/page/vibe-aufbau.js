// vibe-aufbau.js — what an order is made of and what it lies on: when a project is started, the best workpiece and the best sacrificial board for it are found automatically. Server: werkstatt_aufbau.py, reckoned out of the owner's stock and the real tool path; the page only says it.
//   VibeAufbau.karte(a, mid)     two lines on the order's page: the piece of wood, the piece under it. A tap shows all of them with what speaks for and against each
(() => {
  'use strict';
  const F = window.VibeFraesjob.BAU, NS = 'http://www.w3.org/2000/svg', Z = { gut: ['circle-check', 'op-gut'], geht: ['circle-alert', 'op-offen'], schlecht: ['x', 'op-nein'], '': ['minus', ''] }; let W = null;
  const el = (...a) => W.el(...a), bild = (...a) => W.bild(...a), nenn = x => (x.nr && !x.taufe ? x.nr + '  ' : '') + x.name, RUND = ['rund', 'rohr', 'stab'];

  // the piece, small, with the place where the order's board comes out of it
  function klein(x, stock) {
    const h = el('span', 'vb-zei'), s = window.VibeBestand.skizze(x, true), f = x.form, H = RUND.includes(f.form) ? f.d : f.b, l = x.lage; if (l && l.geht && stock && stock.length) { const quer = l.dreh % 180, w = stock[quer ? 1 : 0], b = stock[quer ? 0 : 1], r = document.createElementNS(NS, 'rect'), g = Math.max(f.l || f.d, H);
      if (w < (f.l || f.d) - 2 || b < H - 2) { for (const [k, v] of Object.entries({ x: l.x, y: H - l.y - b, width: w, height: b, class: 'au-stelle', 'stroke-width': g * .02, 'stroke-dasharray': g * .05 + ' ' + g * .03 })) r.setAttribute(k, v); s.append(r); } }
    h.append(s); return h;
  }
  const grund = ([z, t]) => { const p = el('span', 'au-g'); p.append(bild(...(Z[z] || Z['']))); p.append(el('span', '', t)); return p; };

  function karte(a, mid) {
    W = window.VibeWerkstatt; const k = W.karte('au-karte'), dreh = a.rechnet ? F.dreht() : null, zeichen = x => (x ? bild(Z[x.z][0], Z[x.z][1]) : null), rechts = x => { const r = el('span', 'au-r'); r.append(...[zeichen(x), bild('chevron-right')].filter(Boolean)); return r; };
    k.append(W.zeile(a.werk ? klein(a.werk) : bild('layers'), a.werk ? nenn(a.werk) : 'Werkstück', a.werk ? [a.werk.nr && a.werk.taufe ? a.werk.nr : '', a.werk.text].filter(Boolean).join(' · ') : a.braucht, rechts(a.werk), () => alle(mid, 'werk')));
    if (a.unterlage) k.append(W.zeile(a.unter ? klein(a.unter) : bild('opferstueck'), a.unter ? nenn(a.unter) : 'Opferstück', a.unter ? a.unter.text : 'Keins passt', a.unter && dreh ? dreh : rechts(a.unter), () => alle(mid, 'unter')));
    if (a.spannen && window.VibeSpannen) k.append(window.VibeSpannen.zeile(a.spannen));
    if (a.stelle && window.VibeVerlegen) k.append(W.zeile(bild('move'), 'Stelle im Brett', a.stelle.text, rechts(null), () => window.VibeVerlegen.auf(mid))); return k;
  }

  async function alle(mid, art) {
    const b = W.blatt(art === 'werk' ? 'Werkstück' : 'Opferstück'), wart = el('div', 'wk-leer'), da = () => b.inn.isConnected; wart.append(F.dreht()); b.inn.append(wart); let uhr = 0;
    const neu = () => W.zeile(bild('plus'), art === 'werk' ? 'Werkstück erfassen' : 'Opferstück erfassen', '', null, async () => { clearTimeout(uhr); await F.einSchritt(() => b.zu()); window.VibeBestand.stueck('', art === 'werk' ? 'werkstueck' : 'opferstueck'); });
    function mal(s) {
      const g = el('div', 'wk-liste au-liste'), l = (art === 'werk' ? s.werk : s.unter) || [], gut = l.filter(x => x.z !== 'schlecht'), rest = l.filter(x => x.z === 'schlecht'), zeile = x => {
        const nimm = x.gewaehlt || x.liegt ? bild('circle-check', 'op-gut') : null, z = W.zeile(klein(x, s.stock), nenn(x), x.gruende.map(grund), nimm, async () => {
          if (art === 'unter') { clearTimeout(uhr); await F.einSchritt(() => b.zu()); window.VibeOpfer.stueck(x.id, { auf: mid }); return; }
          const d = await W.tu('aufbau', 'waehle', { mappe: mid, art, id: x.id }); if (d && d.aufbau && da()) { mal(d.aufbau); W.toast(x.gewaehlt ? 'Nicht mehr vorgemerkt' : nenn(x) + ' ist vorgemerkt', 2500); if (F.oben()) F.lade(F.oben()); }
        }); z.classList.add('au-z'); if (x.gewaehlt) z.classList.add('dran'); return z; };
      g.append(...gut.map(zeile)); const t = [el('p', 'wk-hin', 'Gebraucht wird ' + s.braucht)]; if (l.length && !gut.length) t.push(el('p', 'wk-hin', 'Im Bestand passt gerade nichts.')); t.push(g); g.append(neu());
      if (rest.length) t.push(W.falt('au-rest', 'Passt nicht', String(rest.length), () => { const h = el('div', 'wk-liste au-liste'); h.append(...rest.map(zeile)); return h; })); if (s.rechnet) { const p = el('div', 'au-rechnet'); p.append(F.dreht(), el('span', '', 'Prüft den Fräsweg')); t.push(p); } b.inn.replaceChildren(...t);
      clearTimeout(uhr); if (s.rechnet) uhr = setTimeout(hol, 2500);
    }
    async function hol() { const d = await W.hol('aufbau', F.weg({ mappe: mid })); if (!da()) return; if (d.fehler) b.inn.replaceChildren(W.leer('wifi-off', d.fehler)); else mal(d.aufbau); }
    hol();
  }
  window.VibeAufbau = { karte, alle };
})();

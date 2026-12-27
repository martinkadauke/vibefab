// vibe-bausteine.js — what every page draws the same way, once for all of them. serve.py puts it into every page.
//   VibeFraeser(w, how)        a bit of the mill: the colour of its box, its number, what it is (w: werkstatt_fraeser.fraeser). how: { lang } its whole name · { wort } the box in words too, and where the colour is
//                              missing the way to write it down · { dose } beside a title that names the number already: the box first, then what it is
//   VibeFraeser.punkt(w)       only its colour · VibeFraeser.worte(text) a sentence with a bit in it, written out
//   VibeKlein(s, how)          the picture of a piece for a card (s: {mappe, datei, klein, v, foto} as the server says it). how: { gross } sharp enough for the whole width · { fort } what happens when there is none
//   VibeTeile('a · b · c')     a line of several parts that breaks between them, never inside one while it fits on a line of its own
//   VibeSpalten(grid)          a page of cards in columns (iPad, PC): every card stands directly under the one above it, however high its neighbour is
// A bit inside a sentence of the server's comes as a short code (werkstatt_fraeser.marke): it is drawn as the same piece before the page is painted, wherever the sentence ends up, in a note as well.
(() => {
  'use strict';
  if (window.VibeFraeser) return;
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-bausteine.css'; document.head.append(css);
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; };

  // ---------------- a bit
  const DOSE = { 'grün': '#2f9e55', gelb: '#e9b90c', orange: '#ee7d1a', blau: '#2f6de0', rot: '#d64545', schwarz: '#33383d' }, ZEICHEN = { probe: 'crosshair', taster: 'crosshair', laser: 'flame' };
  const farbe = w => w.farbe || DOSE[w.dose] || (/^#[0-9a-f]{6}$/i.test(w.dose || '') ? w.dose : '');
  function punkt(w) {
    if (ZEICHEN[w.art]) { const s = window.VibeIcons.bild(ZEICHEN[w.art]); s.classList.add('fr-z'); return s; }
    const f = farbe(w), p = el('i', 'fr-p' + (f ? '' : ' ohne')); if (f) p.style.background = f; p.title = f ? w.wort || 'Deine Farbe' : 'Farbe unbekannt'; return p;
  }
  // the colour nobody has written down yet: straight to where the user does it
  function eintragen(id) { const W = window.VibeWerkstatt, wo = id ? 'bit:' + id : 'fraeser'; if (W && W.geh && window.VibeBestand) { window.VibeBestand.oeffne(wo); return; } location.href = '/werkstatt#bestand=' + encodeURIComponent(wo); }
  function fraeser(w, o) {
    o = o || {}; if (!w) return el('span'); const s = el('span', 'fr' + (o.satz ? ' fr-in' : '')), t = el('span', 'fr-t'), nr = w.art !== 'laser' && w.art !== 'probe' && w.art !== 'taster' && w.T != null && w.T !== '' ? 'T' + w.T : '';
    const n = o.lang ? w.lang || w.name : w.name, dose = o.wort && w.wort ? el('small', 'fr-d', w.wort) : null;
    if (o.dose) { if (dose) t.append(dose, n ? ' · ' : ''); if (n) t.append(n); }          // (beside a title that has the number: the colour first)
    else { if (nr) t.append(el('b', '', nr)); if (n) t.append((nr ? ' ' : '') + n); if (dose) t.append(' · ', dose); }
    if (o.wort && !farbe(w) && !ZEICHEN[w.art]) { const a = el('span', 'fr-ein', 'Farbe eintragen'); a.setAttribute('role', 'link'); a.tabIndex = 0; a.onclick = e => { e.preventDefault(); e.stopPropagation(); eintragen(w.id); }; t.append(a); }
    s.append(punkt(w), t); return s;
  }

  // the bit's name in a 3D view, at its nut and in its colour: T1; a tap shows the tool's full name.
  // -> the button, with zeig(w, x, y) (x, y: 0 to 1 of the view; w null: there is none just now). fn: drawn anew after a tap
  function schild(fn) {
    const b = el('button', 'fr-schild'); let auf = false, war = ''; b.type = 'button'; b.hidden = true; b.onclick = e => { e.stopPropagation(); auf = !auf; fn(); }; b.onpointerdown = e => e.stopPropagation();
    b.zeig = (w, x, y) => {
      b.hidden = !w || !(x > .01 && x < .99 && y > .03 && y < .99); if (b.hidden) return; const r = auf ? .3 : .06; b.style.left = 100 * Math.max(r, Math.min(1 - r, x)) + '%'; b.style.top = 100 * y + '%'; const k = [w.art, w.T, w.name, auf].join('|'); if (k === war) return; war = k;
      const f = farbe(w) || '#33383d', [g1, g2, g3] = [1, 3, 5].map(i => parseInt(f.slice(i, i + 2), 16) / 255), nr = !ZEICHEN[w.art] && w.T != null && w.T !== '' ? 'T' + w.T : w.name, lang = w.lang || w.name || ''; b.style.setProperty('--f', f); b.classList.toggle('hell', g1 * .3 + g2 * .59 + g3 * .11 > .5); b.classList.toggle('auf', auf); b.setAttribute('aria-expanded', String(auf)); b.setAttribute('aria-label', nr + ', ' + lang); b.replaceChildren(el('b', '', nr), ...(auf && lang !== nr ? [el('span', '', lang)] : []));
    }; return b;
  }

  // ---------------- a bit inside a sentence
  const AUF = '\ue000', SUCHE = /\ue000([^\ue001]*)\ue001/g, aus = c => { const [T, name, f, wort, id, art] = c.split('\ue002'); return { T: T === '' ? null : +T, name, farbe: f, wort, id, art: art || 'fraeser' }; };
  const worte = t => String(t == null ? '' : t).replace(SUCHE, (_, c) => { const w = aus(c); return [(w.T != null && w.art === 'fraeser' ? 'T' + w.T + ' ' : '') + w.name, w.wort].filter(Boolean).join(', '); });
  function text(n) {
    const p = n.parentElement; if (!p || !n.data.includes(AUF)) return; if (/^(SCRIPT|STYLE|TEXTAREA|TITLE|OPTION)$/.test(p.tagName) || p.namespaceURI !== 'http://www.w3.org/1999/xhtml') { n.data = worte(n.data); return; }
    const f = document.createDocumentFragment(); let ab = 0; for (const m of n.data.matchAll(SUCHE)) { f.append(n.data.slice(ab, m.index), fraeser(aus(m[1]), { wort: true, satz: true })); ab = m.index + m[0].length; } f.append(n.data.slice(ab));
    if (/flex|grid/.test(getComputedStyle(p).display)) { const s = el('span', 'fr-satz'); s.append(f); n.replaceWith(s); } else n.replaceWith(f);
  }
  const ATTR = ['title', 'aria-label', 'placeholder', 'alt'], attr = e => ATTR.forEach(a => { const v = e.getAttribute(a); if (v && v.includes(AUF)) e.setAttribute(a, worte(v)); });
  function lauf(n) {
    if (n.nodeType === 3) { text(n); return; } if (n.nodeType !== 1 || !n.isConnected) return; attr(n); if (n.childElementCount) n.querySelectorAll('[title],[aria-label],[placeholder],[alt]').forEach(attr); if (!n.textContent.includes(AUF)) return;
    const w = document.createTreeWalker(n, NodeFilter.SHOW_TEXT), l = []; for (let x = w.nextNode(); x; x = w.nextNode()) if (x.data.includes(AUF)) l.push(x); l.forEach(text);
  }
  const los = () => { lauf(document.body); new MutationObserver(l => l.forEach(m => { if (m.type === 'childList') m.addedNodes.forEach(lauf); else if (m.type === 'characterData') text(m.target); else attr(m.target); })).observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTR }); };
  if (document.body) los(); else document.addEventListener('DOMContentLoaded', los);

  // ---------------- a line of several parts
  window.VibeTeile = t => { const z = el('span', 'bz-teile'); String(t == null ? '' : t).split(' · ').forEach(x => z.append(el('span', '', x))); return z; };          // (the dot stands between two parts, never at the end of a line)

  // ---------------- the picture of a piece, the same on every card
  // A photo (4:3) fills its frame. What is only drawn comes cut to the piece and without a background, and stands whole on whatever colour the card has, by day and by night. A page that has only an address uses VibeKlein.aus(address, drawn)
  function von(adresse, frei, o) { o = o || {}; const i = el('img', 'bk' + (frei ? ' frei' : '')); i.alt = ''; if (!o.gross) i.loading = 'lazy'; i.decoding = 'async'; i.onerror = o.fort || (() => i.remove()); i.src = adresse; return i; }
  const klein = (s, o) => { const w = 'mappe=' + encodeURIComponent(s.mappe), g = o && o.gross; return von('/werkstatt/bild?' + (s.foto ? 'was=schau&n=0&' + (g ? '' : 'klein=1&') + w + '&datei=' + encodeURIComponent(s.datei) + '&v=' + (s.v || 0) : 'was=stueck&frei=' + (g ? 'gross' : '1') + '&' + w + '&name=' + encodeURIComponent(s.klein) + '&v=' + (s.v || 0)), !s.foto, o); };
  window.VibeKlein = Object.assign(klein, { aus: von });

  // ---------------- cards in columns without holes
  // A grid makes a row as high as its highest card, so half a page stood empty beside a long one. Here every card takes as many thin rows as it is high, and the next one goes where there is room first
  window.VibeSpalten = k => {
    const mal = () => {
      const c = getComputedStyle(k), an = c.gridTemplateColumns.split(' ').length > 1, luft = parseFloat(c.columnGap) || 0; k.classList.toggle('spalten', an);
      for (const e of k.children) { sieht.observe(e); const h = an ? e.getBoundingClientRect().height : 0, s = h ? 'span ' + Math.round((h + luft) / 2) : ''; if (e.style.gridRowEnd !== s) e.style.gridRowEnd = s; }
    }, sieht = new ResizeObserver(mal); new MutationObserver(mal).observe(k, { childList: true }); sieht.observe(k); mal(); return k;
  };

  window.VibeFraeser = Object.assign(fraeser, { punkt, worte, farbe, eintragen, schild });
})();

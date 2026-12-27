// vibe-icons.js (vibeFab) — line icons, never emojis (rule: no emojis in UIs).
// BUILT by vibe/icons/bauen.mjs from vibe-icons.vorlage.js; change those two, not this file. Icons: Lucide /*VERSION*/ (ISC licence, see NOTICE) plus a few of our own.
//   VibeIcons.bild('hammer')       the icon as an SVG element; also takes a character that stands for one ('🖨')
//   VibeIcons.gibt(name)           is there such an icon?
// Texts keep short signs as shorthand ("⚠️ Printer is off"): whatever reaches the page, written here, by the agent, by a user or in an older project,
// is drawn as a line icon before it is painted. Titles, labels and lists that can hold only text lose the sign.
(() => {
  'use strict';
  const ZEICHEN = /*ZEICHEN*/{};
  const BILDER = /*BILDER*/{};
  const NS = 'http://www.w3.org/2000/svg', FARBE = { 'triangle-alert': 'warn', 'circle-alert': 'warn', 'circle-check': 'gut', ban: 'stopp', 'loader-circle': 'dreht' };
  const flucht = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const EINS = '(?:' + Object.keys(ZEICHEN).map(flucht).join('|') + '|(?![\\u00a9\\u00ae\\u2122])\\p{Extended_Pictographic}|\\p{Regional_Indicator})';
  const MUSTER = EINS + '[\\ufe0e\\ufe0f\\u{1f3fb}-\\u{1f3ff}]*(?:\\u200d' + EINS + '[\\ufe0e\\ufe0f\\u{1f3fb}-\\u{1f3ff}]*)*';
  const SUCHE = new RegExp(MUSTER, 'gu'), DRIN = new RegExp(MUSTER, 'u'), WEG = new RegExp(MUSTER + '\\s*', 'gu');
  const name = k => BILDER[k] ? k : ZEICHEN[String(k || '').replace(/[\ufe0e\ufe0f]|[\u{1f3fb}-\u{1f3ff}]/gu, '')] || ZEICHEN[[...String(k || '')][0]] || null;
  function bild(k, ersatz) {
    const n = name(k) || ersatz || 'box', s = document.createElementNS(NS, 'svg');
    s.setAttribute('viewBox', '0 0 24 24'); s.setAttribute('aria-hidden', 'true'); s.setAttribute('class', 'vi' + (FARBE[n] ? ' vi-' + FARBE[n] : '')); s.innerHTML = BILDER[n]; return s;
  }
  const rein = t => String(t).replace(WEG, '').trim();

  // ---------------- texts on the page
  const NIE = new Set(['SCRIPT', 'STYLE', 'TEXTAREA', 'NOSCRIPT']), NURTEXT = new Set(['TITLE', 'OPTION']);
  function text(n) {
    const t = n.data, p = n.parentElement;
    if (!t || !p || !DRIN.test(t) || NIE.has(p.tagName) || p.isContentEditable) return;
    if (NURTEXT.has(p.tagName) || p.namespaceURI === NS) { n.data = rein(t); return; }
    const teil = document.createDocumentFragment(); let ab = 0, bilder = 0, worte = '';
    const wort = s => { if (s) { teil.append(s); worte += s; } };
    for (const m of t.matchAll(SUCHE)) {
      const vor = t.slice(ab, m.index); wort(vor); ab = m.index + m[0].length;
      const k = name(m[0]), allein = !t.replace(m[0], '').trim();
      if (!k && !allein) { while (t[ab] === ' ') ab++; continue; }                                        // a sign without an icon in the middle of words: leave it out
      const b = bild(k || 'box'); bilder++; if (t.slice(ab).trim()) { b.classList.add('vi-vor'); while (t[ab] === ' ' || t[ab] === '\u00a0') ab++; }
      teil.append(b);
    }
    wort(t.slice(ab));
    if (bilder && (worte.trim() || bilder > 1) && /flex|grid/.test(getComputedStyle(p).display)) { const s = document.createElement('span'); s.className = 'vi-t'; s.append(teil); n.replaceWith(s); } else n.replaceWith(teil);
  }
  const ATTR = ['title', 'aria-label', 'placeholder', 'alt', 'label'];
  function attr(e) { for (const a of ATTR) { const v = e.getAttribute(a); if (v && DRIN.test(v)) e.setAttribute(a, rein(v)); } }
  function lauf(n) {
    if (n.nodeType === 3) { text(n); return; }
    if (n.nodeType !== 1 || NIE.has(n.tagName)) return;
    attr(n);
    const w = document.createTreeWalker(n, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT), texte = [];
    for (let x = w.nextNode(); x; x = w.nextNode()) if (x.nodeType === 3) texte.push(x); else attr(x);
    texte.forEach(text);
  }
  window.VibeIcons = { bild, name, gibt: k => !!BILDER[k], rein, NAMEN: Object.keys(BILDER) };
  const los = () => {
    lauf(document.documentElement);
    new MutationObserver(l => l.forEach(m => {
      if (m.type === 'childList') m.addedNodes.forEach(n => { if (n.isConnected) lauf(n); });
      else if (m.type === 'characterData') { if (m.target.isConnected) text(m.target); }
      else attr(m.target);
    })).observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTR });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', los); else los();
})();

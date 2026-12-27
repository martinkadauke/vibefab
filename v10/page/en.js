// en.js — vibeFab in English (settings, language). The program's own texts are German; this lays their translation over the page while it is drawn, so no other file has to know of it.
// The dictionary is vibe-en.js: {German text: English text}. {} in the German one is what was put in while it ran, {1} {2} … say where that goes in the English one; what was put in is translated as well when it is a text of the program.
//   VibeEn.t(text)      the text in English, or the text itself when it is none of the program's
// Left alone: what the owner or the agent has written (chat, notes, names of projects and files): everything inside [translate="no"], what is said in the chat (.cm2), files that are shown (.pj-text), editable fields, and any text the dictionary does not know.
// The same rules for what leaves the server by itself, push messages above all: v10/work/werkstatt_englisch.py
(() => {
  'use strict';
  if (window.VibeEn) return;
  const genau = new Map(), muster = new Map(), merk = new Map(); let bereit = false;
  const flucht = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), WORT = /[A-Za-zÄÖÜäöüß]{3,}/g;
  const klar = s => s.replace(/\s+/g, ' ');
  // a text with holes: found by its rarest word, so that only a handful of patterns are ever tried on one text
  function lade(d) {
    const zahl = new Map(), l = []; for (const de of Object.keys(d)) { if (!de.includes('{}')) { genau.set(de, d[de]); continue; } const w = [...new Set(de.replace(/\{\}/g, ' ').match(WORT) || [])]; w.forEach(x => zahl.set(x, (zahl.get(x) || 0) + 1)); l.push([de, w]); }
    for (const [de, w] of l) {
      const teile = de.split('{}'), q = { re: new RegExp('^' + teile.map(flucht).join('([\\s\\S]*?)') + '$'), en: d[de], n: de.replace(/\{\}/g, '').length, schwach: schwach(de) }, key = w.sort((a, b) => zahl.get(a) - zahl.get(b) || b.length - a.length)[0] || '';
      if (!muster.has(key)) muster.set(key, []); muster.get(key).push(q);
    }
    muster.forEach(x => x.sort((a, b) => b.n - a.n)); bereit = true;
  }
  const zahlen = s => s.replace(/(^|[^\d.,])(\d{1,3}(?:\.\d{3})+)(?![\d.,])/g, (m, v, z) => v + z.replaceAll('.', ',')).replace(/(^|[^\d,.])(\d+),(\d+)(?![\d,])/g, '$1$2.$3');
  // a pattern that says next to nothing by itself ("{} rechts", "{} von {}") would only half translate a name: it counts when what is put in is a number or known
  const SCHWACH = new Set('rechts links oben unten vorn hinten mitte von vom in im an am auf aus zu zum zur mit und oder bis um bei für der die das den dem des ein eine'.split(' ')), schwach = de => (de.match(/[A-Za-zÄÖÜäöüß]+/g) || []).every(w => SCHWACH.has(w.toLowerCase()));
  // days and months, as the browser writes them in German ("Sa., 27. Dez.", "27.12.")
  const TAG = { Mo: 'Mon', Di: 'Tue', Mi: 'Wed', Do: 'Thu', Fr: 'Fri', Sa: 'Sat', So: 'Sun', Montag: 'Monday', Dienstag: 'Tuesday', Mittwoch: 'Wednesday', Donnerstag: 'Thursday', Freitag: 'Friday', Samstag: 'Saturday', Sonntag: 'Sunday' };
  const MONAT = { Jan: 'Jan', Feb: 'Feb', Mär: 'Mar', März: 'March', Apr: 'Apr', Mai: 'May', Jun: 'Jun', Jul: 'Jul', Aug: 'Aug', Sep: 'Sep', Sept: 'Sep', Okt: 'Oct', Nov: 'Nov', Dez: 'Dec', Januar: 'January', Februar: 'February', April: 'April', Juni: 'June', Juli: 'July', August: 'August', September: 'September', Oktober: 'October', November: 'November', Dezember: 'December' };
  const datum = s => s.replace(/(\d{1,2})\. (Januar|Februar|März|April|Juni|Juli|August|September|Oktober|November|Dezember|Jan|Feb|Mär|Apr|Mai|Jun|Jul|Aug|Sept|Sep|Okt|Nov|Dez)(?![a-zä])\.?/g, (m, z, w) => z + ' ' + MONAT[w]).replace(/^(Montag|Dienstag|Mittwoch|Donnerstag|Freitag|Samstag|Sonntag|Mo|Di|Mi|Do|Fr|Sa|So)(?:\.,?|,|(?=\s\d))(?=\s|$)/, (m, w) => TAG[w] + (m.includes(',') ? ',' : ''));
  const TRENN = /(\s·\s|\n+|(?<=[.!?])\s+(?=[A-ZÄÖÜ„\d])|\s[–|]\s|:\s|,\s|;\s|\s\+\s|\s→\s)/;
  function eins(s, tief) {          // one piece, without the spaces around it -> its English or null
    const g = genau.get(s); if (g != null) return g;
    const klein = s[0] && s[0].toLowerCase() + s.slice(1), gross = s[0] && s[0].toUpperCase() + s.slice(1); if (klein !== s && genau.has(klein)) { const e = genau.get(klein); return e[0].toUpperCase() + e.slice(1); } if (gross !== s && genau.has(gross) && !/\s/.test(s) === false) { const e = genau.get(gross); return e[0].toLowerCase() + e.slice(1); }
    const w = [...new Set(s.match(WORT) || []), '']; let bester = null;
    for (const x of w) for (const q of muster.get(x) || []) { if (bester && bester.n >= q.n) break; if (q.n < 3) continue; const m = s.match(q.re); if (m && !(q.schwach && m.slice(1).some(x => /[A-Za-zÄÖÜäöüß]{3}/.test(x) && t(x, tief + 1) === x))) bester = { n: q.n, q, m }; }
    if (bester) return bester.q.en.replace(/\{(\d+)\}/g, (_, i) => t(bester.m[+i] || '', tief + 1));
    return null;
  }
  function t(text, tief = 0) {
    if (!bereit || tief > 5 || !text || !/[A-Za-zÄÖÜäöüß]{2}/.test(text)) return text && /\d,\d/.test(text) ? zahlen(text) : text;
    const da = merk.get(text); if (da !== undefined) return da; if (/\d\. [A-ZJ]|^(?:Mo|Di|Mi|Do|Fr|Sa|So)\b/.test(text)) { const d = datum(text); if (d !== text) text = d; }
    const [, vor, kern, nach] = text.match(/^(\s*)([\s\S]*?)(\s*)$/); let s = klar(kern), e = eins(s, tief);
    if (e == null) { const m = s.match(/^([„“"(…]+)([\s\S]+?)([”“")…:,.!?]*)$/) || s.match(/^()([\s\S]+?)([:,.…!?)]+)$/); if (m) { const x = eins(m[2], tief); if (x != null) e = m[1].replace('„', '“') + x + (m[1].includes('„') ? m[3].replace('“', '”') : m[3]); } }
    if (e == null && s.length < 1200) {          // (put together out of several: each for itself)
      const l = s.split(TRENN); if (l.length > 1) { let n = 0; const o = l.slice(); for (let i = 0; i < l.length; i += 2) { const y = t(l[i], tief + 1), z = i && y === l[i] && genau.get((l[i - 1] + l[i]).trim()); if (z) { o[i - 1] = l[i - 1].match(/^\s*/)[0]; o[i] = z; n++; } else if (y !== l[i]) { o[i] = y; n++; } } if (n) e = o.join(''); }
    }
    const aus = e == null ? zahlen(text) : vor + zahlen(e) + nach; if (merk.size > 6000) merk.clear(); if (!tief || e != null) merk.set(text, aus); return aus;
  }

  // ---------------- over the page
  const ATTR = ['title', 'aria-label', 'placeholder', 'alt', 'aria-valuetext', 'data-t'], ZU = '[translate="no"],.cm2>div,.pj-text,[contenteditable="true"],[contenteditable=""],textarea,script,style,noscript,code', fertig = new WeakMap();
  const zu = n => { const e = n.nodeType === 1 ? n : n.parentElement; return !e || !!e.closest(ZU); };
  function text(n) { const v = n.nodeValue; if (!v || v.length < 2 || fertig.get(n) === v) return; const x = t(v); fertig.set(n, x); if (x !== v) n.nodeValue = x; }
  function attribute(e) { for (const a of ATTR) { const v = e.getAttribute && e.getAttribute(a); if (v && v.length > 1) { const x = t(v); if (x !== v) e.setAttribute(a, x); } } if (e.tagName === 'INPUT' && /^(button|submit)$/.test(e.type) && e.value) { const x = t(e.value); if (x !== e.value) e.value = x; } }
  function baum(w) {
    if (w.nodeType === 3) { if (!zu(w)) text(w); return; } if (w.nodeType !== 1 && w.nodeType !== 9 && w.nodeType !== 11) return; if (w.nodeType === 1) { if (w.closest('script,style')) return; attribute(w); if (zu(w)) { w.querySelectorAll('[title],[aria-label],[placeholder]').forEach(attribute); return; } }
    const g = document.createTreeWalker(w, 5, { acceptNode: n => (n.nodeType === 1 && n.matches(ZU) ? (attribute(n), 2) : 1) }); let n; const l = []; while ((n = g.nextNode())) l.push(n); l.forEach(x => (x.nodeType === 3 ? text(x) : attribute(x)));
  }
  const titel = () => { const v = document.title, x = v.split(' · ').map(s => t(s)).join(' · '); if (x !== v) document.title = x; };
  function los() {
    baum(document.documentElement); titel();
    new MutationObserver(l => { for (const m of l) { if (m.type === 'childList') m.addedNodes.forEach(n => { if (n.isConnected) baum(n); }); else if (m.type === 'characterData') { if (!zu(m.target)) text(m.target); } else if (m.target.isConnected) attribute(m.target); } titel(); }).observe(document.documentElement, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTR });
  }
  // what is drawn on a canvas, and the browser's own questions
  const C = CanvasRenderingContext2D.prototype; for (const f of ['fillText', 'strokeText', 'measureText']) { const alt = C[f]; C[f] = function (s, ...r) { return alt.call(this, t(String(s)), ...r); }; }
  for (const f of ['alert', 'confirm', 'prompt']) { const alt = window[f]; window[f] = (s, ...r) => alt.call(window, t(String(s == null ? '' : s)), ...r); }
  window.VibeEn = { t, lade };
  // (both scripts stand at the very top of the page and are not deferred: what the parser brings is English before anybody sees it)
  if (window.VIBE_EN) { lade(window.VIBE_EN); delete window.VIBE_EN; los(); }
})();

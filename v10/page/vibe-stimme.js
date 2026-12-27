// vibe-stimme.js — reading aloud, for hands that are at the machine. With the voice the device itself has: at once, without a server, and no word leaves it (speech stays local, never a cloud). A server-side voice that is a copy of a person's own voice is made for the door only and is not used here.
//   VibeStimme.knopf(text | () => text)      a small button: reads, a second tap stops          VibeStimme.lies(text, ende), VibeStimme.halt()
// Without a German voice on the device there is no button (html.stimme).
(() => {
  'use strict';
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-stimme.css'; document.head.append(css);
  const S = window.speechSynthesis; let stimme = null, dran = null, uhr = 0;
  function waehle() {          // (a voice that is not localService sends the text away to be spoken)
    const l = S.getVoices().filter(v => /^de([-_]|$)/i.test(v.lang) && v.localService); stimme = l.find(v => v.default) || l.find(v => /DE$/i.test(v.lang)) || l[0] || null; document.documentElement.classList.toggle('stimme', !!stimme);
  }
  if (S) { waehle(); S.onvoiceschanged = waehle; addEventListener('pagehide', () => halt()); }

  // what is written for the eye, said for the ear
  const EINHEIT = { mm: 'Millimeter', cm: 'Zentimeter', m: 'Meter', kg: 'Kilogramm', g: 'Gramm', h: 'Stunden', min: 'Minuten', s: 'Sekunden', W: 'Watt', V: 'Volt', A: 'Ampere', mA: 'Milliampere', '%': 'Prozent', '€': 'Euro', MB: 'Megabyte' };
  const WORTE = [[/\bz\.\s?B\./g, 'zum Beispiel'], [/\bca\./g, 'etwa'], [/\bbzw\./g, 'beziehungsweise'], [/\busw\./g, 'und so weiter'], [/\bd\.\s?h\./g, 'das heißt'], [/\bggf\./g, 'gegebenenfalls'], [/\binkl\./g, 'inklusive'], [/\bRev\.\s?(?=\d)/g, 'Version '], [/\bmax\./g, 'höchstens'],
    [/(\d)\s?×\s?(?=\d)/g, '$1 mal '], [/Ø\s?/g, 'Durchmesser '], [/°\s?C?/g, ' Grad'], [/≥\s?/g, 'mindestens '], [/≤\s?/g, 'höchstens '], [/~\s?(?=\d)/g, 'etwa '], [/(\d)\s?[–-]\s?(?=\d)/g, '$1 bis '], [/\s[–·→|]\s/g, ', '], [/[„“”"»«`*_#]/g, '']];
  const EMOJI = /[\p{Extended_Pictographic}\u{FE0F}\u{200D}]/gu;
  function rein(text) {
    let t = (window.VibeFraeser ? window.VibeFraeser.worte(text || '') : String(text || '')).replace(/```[\s\S]*?```/g, ' ').replace(/https?:\/\/\S+/g, ' ').replace(EMOJI, ''); WORTE.forEach(([a, b]) => { t = t.replace(a, b); });
    t = t.replace(/(\d)\s?(mm|cm|kg|min|mA|MB|m|g|h|s|W|V|A|%|€)(?![\wäöüß])/g, (_, z, e) => z + ' ' + EINHEIT[e]).replace(/\b1 (Millimeter|Gramm|Prozent|Watt|Volt)/g, 'ein $1').replace(/\b1 (Stunde|Minute|Sekunde)n/g, 'eine $1');
    return t.split(/\n+/).map(z => z.replace(/\s+/g, ' ').trim()).filter(z => /[\p{L}\d]/u.test(z)).map(z => (/[.!?:;,]$/.test(z) ? z : z + '.')).join(' ');
  }
  function saetze(t) {          // (in pieces: a long text makes some browsers fall silent after a quarter of a minute)
    const out = []; t.split(/(?<=[.!?:;])\s+(?=[\p{Lu}\d])/u).forEach(z => { if (out.length && (out[out.length - 1] + ' ' + z).length < 160) out[out.length - 1] += ' ' + z; else out.push(z); }); return out;
  }
  function lies(text, ende) {
    halt(); const l = saetze(rein(text)); if (!S || !stimme || !l.length) { if (ende) ende(); return false; }
    uhr = setTimeout(() => l.forEach((z, i) => { const u = new SpeechSynthesisUtterance(z); u.voice = stimme; u.lang = stimme.lang; u.rate = 1.03; if (i === l.length - 1) u.onend = u.onerror = () => { if (ende) ende(); }; S.speak(u); }), 60); return true;          // (right after cancel() Chrome drops what is said)
  }
  function halt() { clearTimeout(uhr); if (S && (S.speaking || S.pending)) S.cancel(); if (dran) { const b = dran; dran = null; ruhe(b); } }
  const zeichen = (b, icon, t) => { b.replaceChildren(window.VibeIcons.bild(icon)); if (b.dataset.t) b.append(Object.assign(document.createElement('span'), { textContent: t })); b.setAttribute('aria-label', t); };
  const ruhe = b => { b.classList.remove('an'); zeichen(b, 'volume-2', 'Vorlesen'); };
  function knopf(text, klasse, mitWort) {
    const b = document.createElement('button'); b.type = 'button'; b.className = 'st-k ' + (klasse || ''); if (mitWort) b.dataset.t = '1'; ruhe(b);
    b.onclick = e => { e.preventDefault(); e.stopPropagation(); if (dran === b) { halt(); return; } halt(); if (!lies(typeof text === 'function' ? text() : text, () => { if (dran === b) { dran = null; ruhe(b); } })) return; dran = b; b.classList.add('an'); zeichen(b, 'square', 'Stopp'); };
    return b;
  }
  window.VibeStimme = { knopf, lies, halt, rein, saetze };

  // the answers in a project's chat
  const chat = document.getElementById('chl');
  if (chat && S) {
    const dazu = () => chat.querySelectorAll('.cm2.co>header').forEach(h => { if (h.querySelector('.st-k')) return; h.append(knopf(() => { const d = h.parentNode.querySelector(':scope>div'); return d ? d.innerText : ''; })); });
    new MutationObserver(dazu).observe(chat, { childList: true, subtree: true }); dazu();
  }
})();

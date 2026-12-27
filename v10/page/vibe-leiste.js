// vibe-leiste.js: the bar at the top, the same on every page. serve.py puts it into every page.
//   on the left the logo, always at the same place; where there is a page before this one it has a small arrow and leads back to it
//   on the right the music while it plays, then a ring for each machine that works: how far it is, orange when it waits for the user. A tap opens its live view
//   under it, only while a machine wants something from the user or has a fault, one slim line: what, and for a bit the colour of its box. A tap leads there, x puts it away until there is something new, and it leaves by itself when the machine no longer asks
// All of it comes from one question that is held open: the server answers in the moment something is different (werkstatt_ruf.py). Every page hears of it as well: the window's event "vibe:ruck" (detail: which machine), so that what stands below changes in the same second
(() => {
  'use strict';
  if (window.VibeLeiste || window.top !== window) return;
  const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-leiste.css'; document.head.append(css);
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; }, icon = n => window.VibeIcons.bild(n), alle = new Set(), MERK = 'vibeLeiste'; let d = {}, spielte = 0;
  const taste = (c, i, name, fn) => { const b = el('button', c); b.type = 'button'; b.append(icon(i)); b.title = name; b.setAttribute('aria-label', name); b.onclick = fn; return b; };
  const token = () => document.body.dataset.token || (document.querySelector('meta[name="project-token"]') || {}).content || '';

  // ---------------- what runs
  // (the page before this one knew it a moment ago: the rings are there at once, not after the first answer)
  try { const a = JSON.parse(localStorage[MERK]), alt = Date.now() - a.da; if (alt < 12e4) d = Object.assign(a.d, alt < 15000 ? {} : { rufe: [] }); } catch { /* nothing kept */ }
  let runde = 0, halt = null, erst = true; const schlaf = ms => new Promise(r => setTimeout(r, ms));
  async function lies() {
    const ich = ++runde; if (halt) halt.abort(); let nr = '', warte = 0;
    while (ich === runde && !document.hidden) {
      const h = halt = new AbortController(), zu = setTimeout(() => h.abort(), 40000);
      try { const r = await (window.VibeLeise || fetch)('/werkstatt/stand?was=leiste&seit=' + encodeURIComponent(nr), { cache: 'no-store', signal: h.signal }); if (!r.ok) throw Error(r.status); const n = await r.json(); if (ich !== runde) return; warte = 0; nr = n.nr || ''; nimm(n); if (!nr) await schlaf(10000); }
      catch { if (ich !== runde) return; nr = ''; warte = Math.min(15000, warte ? warte * 2 : 800); await schlaf(warte); }          // (vibeFab starts anew, or the Wi-Fi is gone: the bar stays as it was)
      finally { clearTimeout(zu); }
    }
  }
  function nimm(n) {
    const alt = d.ruck || {}, neu = n.ruck || {}, wer = { fraese: alt.fraese !== neu.fraese, drucker: alt.drucker !== neu.drucker }; d = n; if (d.musik && d.musik.an) spielte = Date.now(); try { localStorage[MERK] = JSON.stringify({ da: Date.now(), d }); } catch { /* full or off */ }
    mal(); if (!erst && (wer.fraese || wer.drucker)) dispatchEvent(new CustomEvent('vibe:ruck', { detail: wer })); erst = false;
  }
  async function musik(was) {
    if (was === 'spiel' && d.musik) { d.musik.an = !d.musik.an; if (!d.musik.an) spielte = Date.now(); mal(); }
    try { const r = await fetch('/werkstatt/tat', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': token() }, body: JSON.stringify({ bereich: 'musik', was }) }), a = r.ok && (await r.json()).musik; if (was === 'weiter' && a && a.titel) alle.forEach(s => s.lied(a)); } catch { /* the next look says how it is */ }
    setTimeout(lies, 900);
  }
  addEventListener('pagehide', () => { runde++; if (halt) halt.abort(); });
  // straight to the live view: here when this is the workshop, else over there
  async function hin(wo) {
    const w = window.VibeWerkstatt; if (!w || !w.geh) { location.href = '/werkstatt#' + wo; return; }
    if (window.VibeFraesjob) await window.VibeFraesjob.zu(); if (document.querySelector('.wk-rahmen:not([hidden]),.vs-back')) { location.hash = wo; location.reload(); } else w.geh(wo);
  }

  // held a little longer, one of the two music buttons opens the music page itself
  function lang(b, fn) {
    let u = 0, war = false; const kurz = b.onclick, ab = () => clearTimeout(u); b.onpointerdown = e => { if (e.button > 0) return; war = false; ab(); u = setTimeout(() => { war = true; if (navigator.vibrate) navigator.vibrate(15); fn(); }, 480); };
    b.onpointerup = b.onpointerleave = b.onpointercancel = ab; b.oncontextmenu = e => e.preventDefault(); b.onclick = e => { if (war) { war = false; return; } kurz(e); };
  }
  const menue = () => { if (window.VibeMusik) window.VibeMusik.auf(); else location.href = '/werkstatt#musik'; };

  // ---------------- the right end of the bar
  function streifen() {
    const s = el('div', 'lst'), m = el('div', 'lst-musik'), p = taste('', 'pause', 'Pause', () => musik('spiel')), n = taste('', 'skip-forward', 'Nächstes Lied', () => musik('weiter')), f = taste('lst-job', 'fraese', 'Fräse', () => hin('fraese')), x = taste('lst-job', '3d-druck', 'Drucker', () => hin('druck'));
    // the name of the artist and the song flash up for 1.5 seconds and then go away, so the buttons come back. Its buttons still take a tap underneath
    const lied = el('div', 'lst-lied'); let weg = 0; lied.setAttribute('role', 'status'); s.lied = a => { lied.replaceChildren(...[el('b', '', a.interpret || a.titel), a.interpret ? el('span', '', a.titel) : null].filter(Boolean)); lied.classList.add('da'); clearTimeout(weg); weg = setTimeout(() => lied.classList.remove('da'), 1650); };
    [p, n].forEach(b => lang(b, menue)); m.append(p, n, lied); s.append(m, f, x); s.zeig = () => {
      const a = d.musik, da = a && (a.an || Date.now() - spielte < 9e5); m.hidden = !da; if (da) { const i = a.an ? 'pause' : 'play'; if (p.dataset.i !== i) { p.dataset.i = i; p.replaceChildren(icon(i)); } p.title = a.an ? 'Pause' : 'Weiterspielen'; p.setAttribute('aria-label', p.title); n.title = 'Nächstes Lied' + (a.titel ? ', jetzt ' + a.titel : ''); }
      [[f, d.fraese, 'Fräse'], [x, d.drucker, 'Drucker']].forEach(([b, j, t]) => { b.hidden = !j; if (!j) return; b.style.setProperty('--p', j.prozent == null ? 100 : j.prozent); b.classList.toggle('wartet', !!j.wartet); b.classList.toggle('steht', !!j.steht); if (b === f) { const i = j.laser ? 'laser' : 'fraese'; if ((b.dataset.i || 'fraese') !== i) { b.dataset.i = i; b.replaceChildren(icon(i)); } }          /* while a laser job runs, a laser icon appears there instead */
        b.title = t + ': ' + j.text; b.setAttribute('aria-label', b.title + ', Liveansicht'); });
      s.hidden = [...s.children].every(q => q.hidden);
    }; alle.add(s); s.zeig(); return s;
  }
  function mal() { alle.forEach(s => { if (s.isConnected || !s.war) { s.war = s.war || s.isConnected; s.zeig(); } else alle.delete(s); }); }

  // ---------------- under the bar: what a machine wants from the user
  // Where a page shows the same thing big, it says so (data-hat on the page's own box, for the tabs of the workshop the tab itself): there that machine's line does not come up a second time
  const weg = new Set(), hat = k => { const p = k.parentNode; return p === document.body ? { fraese: 'fraese', druck: 'drucker' }[p.dataset.tab] || '' : (p && p.dataset.hat) || ''; };
  let finger = 0; addEventListener('pointerdown', () => { finger = Infinity; }, true); ['pointerup', 'pointercancel'].forEach(t => addEventListener(t, () => { finger = Date.now(); }, true));
  const ruhig = () => finger !== Infinity && Date.now() - finger > 450;
  function ruf(k) {
    const s = el('div', 'lst-ruf'), i = el('div', 'lst-rufi'); s.setAttribute('role', 'status'); s.append(i); let auf = false, sig = null, spaet = 0, hoch = 0;
    async function fort(x, r) { weg.add(x.id); r.classList.add('weg'); setTimeout(() => s.zeig(), 160); try { await fetch('/werkstatt/tat', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': token() }, body: JSON.stringify({ bereich: 'meldungen', was: 'weg', id: x.id }) }); } catch { /* here it is away in any case */ } }
    function zeile(x, mehr) {
      const r = el('div', 'lst-rz ' + x.stufe), a = el('a', 'lst-ra'), t = el('span', 'lst-rt'), w = taste('lst-rx', 'x', 'Weg: ' + x.titel, () => fort(x, r)); a.href = x.ziel || '/werkstatt'; const u = new URL(a.href);
      a.onclick = e => { const wo = u.pathname === '/werkstatt' ? { '#bedienen': 'fraese', '#fraese': 'fraese', '#druck': 'druck' }[u.hash] : ''; if (!wo) return; e.preventDefault(); hin(wo); };
      const f = x.fraeser && window.VibeFraeser ? window.VibeFraeser.punkt(x.fraeser) : null; if (f) f.classList.add('lst-bit'); a.append(f || icon(x.maschine === 'drucker' ? '3d-druck' : 'fraese')); t.append(el('b', '', x.titel)); if (x.klein) t.append(el('small', '', x.klein)); a.append(t); r.append(a);
      if (mehr) { const m = el('button', 'lst-rm', '+' + mehr); m.type = 'button'; m.setAttribute('aria-label', mehr + ' weitere zeigen'); m.onclick = () => { auf = true; s.zeig(); }; r.append(m); } r.append(w); return r;
    }
    // the page moves down as the line slides in, so what the user is reading stays where it is
    function platz(h, sofort) {
      if (h === hoch) return; hoch = h; const p = [...k.parentNode.children].find(e => e !== k && /auto|scroll/.test(getComputedStyle(e).overflowY)); let oben = p ? p.getBoundingClientRect().top : 0; const t0 = performance.now(); s.classList.toggle('gleich', !!sofort); k.classList.toggle('lst-gleich', !!sofort);
      s.style.height = k.style.marginBottom = h ? h + 'px' : ''; s.classList.toggle('da', !!h);
      const mit = () => { if (p) { const o = p.getBoundingClientRect().top, um = o - oben; oben = o; if (um && p.scrollTop > 0) p.scrollTop += um; } if (performance.now() - t0 < 320) requestAnimationFrame(mit); else dispatchEvent(new Event('resize')); }; if (sofort) dispatchEvent(new Event('resize')); else mit();          // (a 3D view next to it measures itself anew)
    }
    s.zeig = () => {
      const l = (d.rufe || []).filter(x => !weg.has(x.id) && x.maschine !== hat(k)); if (l.length < 2) auf = false; const n = JSON.stringify([l, auf]); if (n === sig) return;
      const sofort = sig === null || !s.war; if (!sofort && !ruhig()) { clearTimeout(spaet); spaet = setTimeout(s.zeig, 200); return; } sig = n;          // (nothing moves while a finger is on the glass)
      if (!l.length) { platz(0, sofort); setTimeout(() => { if (!hoch) i.replaceChildren(); }, sofort ? 0 : 220); return; }
      i.replaceChildren(...(auf ? l : l.slice(0, 1)).map((x, q) => zeile(x, !auf && !q ? l.length - 1 : 0)));
      i.querySelectorAll('.lst-rt').forEach(t => { const b = t.firstChild, c = b.nextSibling; const w = document.createRange(); if (c) w.selectNodeContents(c); if (c && (w.getBoundingClientRect().width > c.clientWidth || b.scrollHeight > 1.6 * parseFloat(getComputedStyle(b).lineHeight))) c.remove(); }); platz(i.offsetHeight, sofort);          // (two lines at most, and never a cut-off one)
    };
    s.neu = () => { sig = null; s.zeig(); }; alle.add(s); return s;
  }
  let breite = innerWidth; addEventListener('resize', () => { if (innerWidth !== breite) { breite = innerWidth; alle.forEach(s => { if (s.neu) s.neu(); }); } });          // (turned round, or next to another app: what fits is measured anew)

  // ---------------- the left end: the logo in the place of the arrow
  function logo(z, haupt) { z.classList.add('lst-zur'); const i = el('img'); i.alt = ''; i.src = '/favicon.svg'; if (haupt) z.classList.add('lst-haupt'); z.replaceChildren(...(haupt ? [i] : [icon('chevron-left'), i])); }          // (haupt: a page of the bar at the bottom. It leads everywhere, so no arrow)
  function kopf(k) {
    if (k.dataset.leiste) return; k.dataset.leiste = '1'; k.classList.add('lst-k'); const tabs = k.parentNode.querySelector(':scope>.wk-tabs'), z = k.querySelector('.wk-zu'); if (z) logo(z, !!tabs); const breit = tabs && matchMedia('(min-width:700px)').matches; (breit ? tabs : k).append(streifen()); const r = ruf(k); k.append(r); r.zeig();
  }
  function schau() {
    document.querySelectorAll('.wk-kopf').forEach(kopf);
    const b = document.querySelector('header.bar'); if (!b || b.dataset.leiste) return; b.dataset.leiste = '1';          // (the first page, and a project's)
    const zur = b.querySelector('.projects-menu'), rechts = b.querySelector('.bar-r'), hell = b.querySelector('#theme'); if (zur) { const i = el('img'); i.alt = ''; i.src = '/favicon.svg'; i.className = 'lst-bild'; zur.append(i); b.classList.add('lst-projekt'); } if (rechts) rechts.prepend(streifen()); else if (hell) hell.before(streifen()); const r = ruf(b); b.append(r); r.zeig();
  }
  function los() { if (!window.VibeIcons || !document.querySelector('.wk-kopf,header.bar')) return; schau(); new MutationObserver(schau).observe(document.body, { childList: true }); lies(); document.addEventListener('visibilitychange', () => { if (!document.hidden) lies(); }); }
  window.VibeLeiste = { neu: lies, streifen, mal }; if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => setTimeout(los, 0)); else setTimeout(los, 0);
})();

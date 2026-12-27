// vibe-tastatur.js — the keyboard of a phone or an iPad, handled once for every page and every field, so text fields are not pushed out of view when the keyboard comes. serve.py puts it into every page, and tells the browser there to make the page itself smaller
// when the keyboard comes (interactive-widget=resizes-content), so that nothing can lie behind it. Before, three pages each had their own way and the sheets had none.
//   --vvh        on <html>: the height the user really sees, in px. What must fit above the keyboard measures itself by it, never by vh or dvh alone
//   body.kb      the keyboard is up: bars at the bottom step aside
//   the field being typed into, with its buttons, is brought into view: when it is tapped, when the keyboard comes, when the field grows. Never while the user scrolls
//   Safari does not make the page smaller: there the layer the field lies in (a sheet, a dialog, a page over the page: whatever is fixed) is laid into what is left
// A field that still cannot be seen reports itself (werkstatt_pannen.py): nobody has to notice it and send a picture.
(() => {
  'use strict';
  const vv = window.visualViewport, root = document.documentElement; if (!vv || window.VibeTastatur) return;
  const RAND = 10, finger = matchMedia('(pointer:coarse)');
  const text = e => !!e && !e.readOnly && !e.disabled && (e.isContentEditable || e.tagName === 'TEXTAREA' || (e.tagName === 'INPUT' && !/^(checkbox|radio|range|button|submit|reset|file|color|image|hidden)$/.test(e.type)));
  const aktiv = () => { const e = document.activeElement; return text(e) ? e : null; }, css = e => getComputedStyle(e);
  const gross = () => Math.abs((vv.scale || 1) - 1) > .02;          // (pinched in: the layout stays as it is)
  let hoch = 0, breit = 0, auf = false, lage = null, gemeldet = 0, erzaehlt = false;

  // ---------------- how much is left
  function passe() {
    if (gross()) return;
    if (Math.round(vv.width) !== breit) { breit = Math.round(vv.width); hoch = 0; }          // (turned round: measured anew)
    hoch = Math.max(hoch, vv.height, aktiv() ? 0 : innerHeight);
    const f = aktiv(), war = auf; auf = !!f && finger.matches && vv.height < hoch - 120;
    root.style.setProperty('--vvh', Math.round(vv.height) + 'px'); if (document.body) document.body.classList.toggle('kb', auf);
    decke(auf && innerHeight - vv.height > 120 ? f : null);
    if (auf) requestAnimationFrame(zeig); if (auf && !war) setTimeout(pruefe, 900);
  }
  // Safari: the layer goes where the user can see it, and back when the keyboard has gone. A page that fills the screen (the workshop, a project) is such a layer itself: its height is --vvh, it only moves along
  function decke(f) {
    let e = null; for (let n = f; n && n !== document.body; n = n.parentElement) if (css(n).position === 'fixed' || (n.tagName === 'DIALOG' && n.open)) e = n;
    if (f && !e) { if (scrollY && css(document.body).overflowY === 'hidden') scrollTo(0, 0); if (css(document.body).overflowY === 'hidden') e = document.body; }
    if (lage && lage.e !== e) { Object.assign(lage.e.style, lage.war); lage = null; }
    if (!e) return; const s = e.style, y = Math.round(vv.offsetTop) + 'px', h = Math.round(vv.height) + 'px';
    if (!lage) lage = { e, war: { position: s.position, top: s.top, bottom: s.bottom, height: s.height, maxHeight: s.maxHeight, marginTop: s.marginTop } };
    if (e === document.body) { s.position = 'relative'; s.top = y; return; }
    s.top = y; s.bottom = 'auto'; s.maxHeight = h; if (e.tagName === 'DIALOG') s.marginTop = '0'; else s.height = h;
  }

  // ---------------- the field into view
  const rollt = e => /auto|scroll/.test(css(e).overflowY) && e.scrollHeight > e.clientHeight + 1;
  // the field with what belongs to it (its name above, its buttons below), as long as that is small enough to be seen as a whole
  function rahmen(f) {
    let b = f; const max = Math.min(300, vv.height * .62);
    for (let n = f.parentElement; n && n !== document.body; n = n.parentElement) { const c = css(n); if (c.position === 'fixed' || /auto|scroll|hidden/.test(c.overflowY) || n.getBoundingClientRect().height > max) break; b = n; }
    return b;
  }
  const oben = () => vv.offsetTop, unten = () => vv.offsetTop + vv.height;
  // what lies over that point and does not belong to the field: a bar that sticks to the edge
  function darauf(f, b, x, y) {
    const h = document.elementFromPoint(x, y); if (!h || b.contains(h) || h.contains(b)) return null;
    for (let n = h; n && n !== document.body; n = n.parentElement) if (/sticky|fixed/.test(css(n).position) && !n.contains(f)) return n.getBoundingClientRect(); return null;
  }
  function zeig() {
    const f = aktiv(); if (!f || gross()) return; let b = rahmen(f);
    for (let n = f.parentElement; n; n = n.parentElement) {
      const seite = n === root || n === document.body; if (seite ? n !== root : !rollt(n)) continue;
      const c = seite ? { top: oben(), bottom: unten() } : n.getBoundingClientRect(), roll = seite ? document.scrollingElement : n;
      for (let mal = 0; mal < 2; mal++) {
        let von = Math.max(c.top, oben()) + RAND, bis = Math.min(c.bottom, unten()) - RAND, r = b.getBoundingClientRect(); if (r.height > bis - von) { b = f; r = f.getBoundingClientRect(); }
        const x = r.left + r.width / 2, u = mal && darauf(f, b, x, Math.min(r.bottom, bis) - 2), o = mal && darauf(f, b, x, Math.max(r.top, von) + 2); if (u && u.top > von + 40) bis = u.top - RAND; if (o && o.bottom < bis - 40) von = o.bottom + RAND;
        const d = r.height > bis - von || r.top < von ? r.top - von : r.bottom > bis ? r.bottom - bis : 0; if (Math.abs(d) > 1) roll.scrollTop += d;
      }
    }
  }
  function sichtbar(f) {
    const r = f.getBoundingClientRect(), y = Math.max(r.top, oben()) + Math.min(14, r.height / 2), x = r.left + Math.min(r.width / 2, 60); if (r.bottom < oben() + 12 || r.top > unten() - 12) return false;
    const h = document.elementFromPoint(x, y); return !!h && (h === f || f.contains(h) || h.contains(f) || !!(h.closest('label') && h.closest('label').contains(f)));
  }
  function pruefe() {
    const f = aktiv(); if (!f || !auf || gross()) return; const ok = sichtbar(f), r = f.getBoundingClientRect(), wo = location.pathname.replace(/[0-9a-f]{20}/, 'x') + location.hash.replace(/=.*/, '');
    const s = (was, d) => (window.VibeLeise || fetch)('/werkstatt/stand?was=' + was + '&d=' + encodeURIComponent(JSON.stringify(d)), { cache: 'no-store' }).catch(() => { /* not there: nothing to tell */ });
    if (!erzaehlt) { erzaehlt = true; s('mass', { tastatur: ok ? 'gut' : 'verdeckt', seite: wo, innen: [innerWidth, innerHeight], sicht: [Math.round(vv.width), Math.round(vv.height), Math.round(vv.offsetTop)], vorher: Math.round(hoch), feld: [Math.round(r.top), Math.round(r.bottom)] }); }
    if (!ok && gemeldet++ < 5) s('panne', { t: 'Textfeld hinter der Tastatur', wo: (f.className || f.id || f.name || f.tagName) + ' ' + Math.round(r.top) + ' bis ' + Math.round(r.bottom) + ', zu sehen ' + Math.round(oben()) + ' bis ' + Math.round(unten()), seite: wo });
  }

  // ---------------- when
  const waechst = window.ResizeObserver && new ResizeObserver(() => { if (auf) zeig(); });
  vv.addEventListener('resize', passe); vv.addEventListener('scroll', () => { if (lage) passe(); }); addEventListener('pageshow', passe); addEventListener('resize', passe);
  document.addEventListener('focusin', e => { if (!text(e.target)) return; if (waechst) { waechst.disconnect(); waechst.observe(e.target); } passe(); if (finger.matches) for (const ms of [60, 350]) setTimeout(() => { if (auf && aktiv() === e.target) zeig(); }, ms); });
  document.addEventListener('focusout', () => { if (waechst) waechst.disconnect(); setTimeout(passe, 80); });
  document.addEventListener('DOMContentLoaded', passe); passe();
  window.VibeTastatur = { passe, zeig, sichtbar, get auf() { return auf; } };
})();

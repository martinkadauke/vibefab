// vibe-netz.js: vibeFab restarts for a few seconds after every change, and Wi-Fi drops now and then. Whatever a page only reads is then asked for again by itself, instead of showing the proxy's raw answer ("Unexpected token '<'"). Loaded first, before anything else asks.
// What changes something is never sent twice: it says in plain words that vibeFab is not there at the moment.
(() => {
  'use strict';
  const echt = window.fetch.bind(window), schlaf = ms => new Promise(r => setTimeout(r, ms)), SATZ = 'vibeFab startet gerade neu. Gleich noch einmal versuchen.'; let zeile = null, uhr = 0, offen = 0;
  function zeig(an) {
    if (!an) { clearTimeout(uhr); uhr = 0; if (zeile) { zeile.remove(); zeile = null; } return; }
    if (uhr || zeile) return;
    uhr = setTimeout(() => { uhr = 0; if (!document.body) return; zeile = document.createElement('div'); zeile.id = 'vs-weg'; zeile.setAttribute('role', 'status'); zeile.textContent = 'Einen Moment, vibeFab startet neu …'; document.body.append(zeile); }, 2500);
  }
  // a page opened just while vibeFab restarts may miss one of its files: then a button does nothing. As soon as the server is back the page loads anew, whole; twice at most, so that a file that is really gone cannot loop
  let fehlt = false;
  addEventListener('error', e => {
    const t = e.target, q = t && (t.src || t.href); if (!q || !/^(SCRIPT|LINK)$/.test(t.tagName) || !/\/project-assets\//.test(q) || fehlt) return; fehlt = true;
    let n = 0; try { n = +sessionStorage.vibeNach || 0; sessionStorage.vibeNach = n + 1; } catch { n = 2; } if (n >= 2) return; zeig(true);
    (async () => { for (let k = 0; k < 40; k++) { await schlaf(700); try { if ((await echt(q, { cache: 'reload' })).ok) { location.reload(); return; } } catch { /* not yet */ } } })();
  }, true);
  addEventListener('load', () => { if (!fehlt) try { sessionStorage.removeItem('vibeNach'); } catch { /* nothing kept */ } });
  // a mistake in a page's own program used to be seen by nobody: a field showed the entered number and kept nothing. Now the server writes it down (werkstatt_pannen.py), and when it comes from something the user has just done, the page says that it did not work
  let er = 0; const gemeldet = new Set(); ['pointerdown', 'keydown', 'input', 'change'].forEach(n => addEventListener(n, () => { er = Date.now(); }, true));
  const panne = (e, wo) => {
    const t = String((e && e.message) || e || ''); if (!t || /ResizeObserver loop|^Script error/.test(t) || (e && /^(AbortError|NotAllowedError|NotSupportedError|VibeWeg)$/.test(e.name))) return;
    if (Date.now() - er < 1500 && window.VibeToast) window.VibeToast('Das hat nicht geklappt. Lade die Seite einmal neu.', 6000);
    if (gemeldet.has(t) || gemeldet.size > 7) return; gemeldet.add(t); const zeilen = String((e && e.stack) || wo || '').split('\n').filter(z => /project-assets/.test(z)).slice(0, 3).map(z => z.trim().replace(/https?:\/\/[^/]+\/project-assets\//g, '').replace(/\?v=\w+/g, ''));
    echt('/werkstatt/stand?was=panne&d=' + encodeURIComponent(JSON.stringify({ t: t.slice(0, 200), wo: zeilen.join(' < ').slice(0, 300), seite: location.pathname + location.hash.replace(/=.*/, '') })), { cache: 'no-store' }).catch(() => { /* not there: nothing to tell */ });
  };
  addEventListener('error', e => { if (e.error) panne(e.error, e.filename + ':' + e.lineno); }); addEventListener('unhandledrejection', e => panne(e.reason));
  // Android asks for a PDF in a tab of its own twice, the second time without the login, and shows "not paired". There a drawing is saved instead of opened: one request, and the phone's own PDF app shows it
  if (/Android/.test(navigator.userAgent)) addEventListener('click', e => {
    const a = e.target.closest && e.target.closest('a[target=_blank][href*=".pdf"]'); if (!a || a.origin !== location.origin) return;
    const u = new URL(a.href); u.searchParams.delete('view'); a.href = u.href; a.removeAttribute('target'); if (!a.hasAttribute('download')) a.setAttribute('download', '');
  }, true);
  // an answer that broke off half way (the phone changed its Wi-Fi, vibeFab started anew) is no answer: it used to count as an empty one, and the page went on with nothing ("d.items is undefined")
  window.VibeJson = async r => { try { return await r.json(); } catch { if (!r.ok) return {}; const e = new TypeError('Keine Verbindung. Gleich noch einmal versuchen.'); e.name = 'VibeWeg'; throw e; } };
  // what the user typed and did not send yet is still there when they come back, even after leaving the page quickly
  window.VibeEntwurf = (feld, key) => {
    const k = 'vibeEntwurf:' + key, weg = () => { try { localStorage.removeItem(k); } catch { /* nothing kept */ } };
    try { const alt = localStorage[k]; if (alt && !feld.value) { feld.value = alt; setTimeout(() => feld.dispatchEvent(new Event('input', { bubbles: true })), 0); } } catch { /* an empty field */ }
    feld.addEventListener('input', () => { try { if (feld.value.trim()) localStorage[k] = feld.value; else weg(); } catch { /* full or off */ } }); return weg;
  };
  window.VibeLeise = echt;          // (a question nobody waits for, held open or asked again and again: it fails quietly, without the line above)
  window.fetch = async (u, o) => {
    const art = String((o && o.method) || (u && u.method) || 'GET').toUpperCase(), lesen = art === 'GET' || art === 'HEAD'; let hier = true;
    try { hier = new URL(typeof u === 'string' ? u : (u && u.url) || String(u), location.href).origin === location.origin; } catch { /* fetch says it itself */ }
    if (!hier) return echt(u, o);
    let wartet = false;
    try {
      for (let n = 0; ; n++) {
        let r = null, fehler = null;
        try { r = await echt(u, o); } catch (e) { if (e.name === 'AbortError') throw e; fehler = e; }
        if (r && !([502, 503, 504].includes(r.status) && !/json/.test(r.headers.get('content-type') || ''))) return r;          // (its own answers are JSON; the proxy's are a page)
        if (!lesen || n >= 24) { if (fehler && lesen) throw Error('vibeFab antwortet gerade nicht.'); return new Response(JSON.stringify({ error: SATZ }), { status: 503, headers: { 'Content-Type': 'application/json' } }); }
        if (!wartet) { wartet = true; offen++; } zeig(true); await schlaf(n < 4 ? 600 : 1500);
      }
    } finally { if (wartet && !--offen) zeig(false); }
  };
})();

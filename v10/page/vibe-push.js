// vibe-push.js — what printer and mill have to report (werkstatt_meldungen.py), on the page and on the lock screen (werkstatt_push.py).
//   VibePush.block(all, machine, then)   the open notices as rows, each with an x (start page: all; workshop: those of the tab); null when there is none
//   VibePush.male(box, all, then)        the same into a box that is filled again and again: touched only when something changed
//   VibePush.kanaele(list)               the three ways a notice reaches the user, each with its own switch and its own choice (Fräse, Drucker, nur Wichtiges): the TV says it, the yellow light, push (werkstatt_kanaele.py)
//   VibePush.karte()                     push on this one device: signed on or not, a test
//   VibePush.neu(fn)                     fn is called when a notification came in while the page is open
// The browser is asked for its permission only on the user's tap. A tap on a notification lands here (sw.js), so words being typed are not thrown away.
(() => {
  'use strict';
  const el = (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; }, bild = n => window.VibeIcons.bild(n), toast = (t, ms) => window.VibeToast(t, ms || 5000);
  const token = () => document.body.dataset.token || (document.querySelector('meta[name="project-token"]') || {}).content || '', SW = 'serviceWorker' in navigator ? navigator.serviceWorker : null;
  async function tat(bereich, was, mehr) {
    const r = await fetch('/werkstatt/tat', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': token() }, body: JSON.stringify(Object.assign({ bereich, was }, mehr)) }), d = await VibeJson(r);
    if (!r.ok) throw Error(d.error || 'Das ging nicht.'); return d;
  }

  // ---------------- the rows
  const BILD = { fertig: 'circle-check', geschafft: 'circle-check', geladen: '3d-druck', wechsel: 'wrench', pause: 'hand', upload: 'upload', weg: 'wifi-off', strom: 'power', geslict: 'layers', druckfertig: 'layers', projektfilm: 'video', zeitraffer: 'video' };
  const vor = t => { const s = Date.now() / 1000 - t; return s < 90 ? '' : s < 3600 ? 'vor ' + Math.round(s / 60) + ' min' : s < 86400 ? 'vor ' + Math.round(s / 3600) + ' h' : s < 172800 ? 'gestern' : 'vor ' + Math.floor(s / 86400) + ' Tagen'; };
  // one build for every notice (words used to stand in a narrow column beside an empty space): above, what it is about, with its picture and the x in the corner; under it, over the whole
  // width, what comes next and the one button there may be
  function zeile(x, danach, hier) {
    hier = hier && new URL(x.ziel, location.origin).pathname === location.pathname;          // (at the machine itself only what leads somewhere else is a link)
    const z = el('div', 'vm-z vm-' + x.stufe), a = el(hier ? 'div' : 'a', 'vm-a'), kopf = el('span', 'vm-k'), t = el('span', 'vm-t'), weg = el('button', 'vm-x'), s = x.schau, teile = String(x.text || '').split(' · '), danach_ = teile.find(q => /^Als Nächstes: /.test(q)), klein = teile.filter(q => q && q !== danach_);
    if (!hier) a.href = x.ziel; t.append(el('b', '', x.titel)); if (klein.length || vor(x.t)) { const m = el('small'); m.append(window.VibeTeile([...klein, vor(x.t)].filter(Boolean).join(' · '))); t.append(m); }
    if (s && window.VibeSchau && !x.laden) {          // (the picture of what this job made; a tap shows it big)
      const b = el('button', 'vm-b'), i = window.VibeKlein(s, { fort: () => b.replaceWith(ohne()) }); b.type = 'button'; b.setAttribute('aria-label', 'Ergebnis ansehen'); b.onclick = e => { e.preventDefault(); e.stopPropagation(); window.VibeSchau(s); }; b.append(i); kopf.append(b);
    } else if (x.foto) { const b = el('span', 'vm-b'), i = window.VibeKlein.aus(x.foto, false, { fort: () => b.replaceWith(ohne()) }); b.append(i); kopf.append(b); } else kopf.append(ohne());          // (its plates are ready: the project's own photo)
    function ohne() { if (x.fraeser) { const p = window.VibeFraeser.punkt(x.fraeser); p.classList.add('vm-bit'); return p; } return bild(BILD[x.art] || 'triangle-alert'); }          // (the part the user has to find, by the color of its box: where else the sign of the machine stands)
    kopf.append(t); a.append(kopf);
    if (danach_) { const [, was, womit] = danach_.match(/^Als Nächstes: (.*?)(?: mit (.*))?$/), n = el('span', 'vm-n'), w = el('span'); w.append(el('b', '', was)); if (womit) { const m = el('small'); m.append(window.VibeTeile(womit)); w.append(m); } n.append(bild('arrow-right'), w); a.append(n); }
    weg.type = 'button'; weg.title = 'Erledigt'; weg.setAttribute('aria-label', x.titel + ', erledigt'); weg.append(bild('x'));
    weg.onclick = async () => { z.classList.add('vm-weg'); weg.disabled = true; try { const d = await tat('meldungen', 'weg', { id: x.id }); z.remove(); raeum(d.meldungen || []); if (danach) danach(); } catch (e) { z.classList.remove('vm-weg'); weg.disabled = false; toast(e.message); } };
    z.append(a, weg);
    if (x.laden) {          // (its plates are ready: this one tap puts them on the printer)
      const los = el('button', 'vm-los'); los.type = 'button'; los.append(bild('3d-druck'), el('span', '', 'Auf den ' + VIBE.drucker));
      los.onclick = async () => { los.disabled = true; try { const d = await tat('meldungen', 'laden', { id: x.id }); z.remove(); raeum(d.meldungen || []); toast('Geht auf den ' + VIBE.drucker + ', sobald er an ist'); if (danach) danach(); } catch (e) { los.disabled = false; toast(e.message, 7000); } }; z.append(los);
    }
    if (x.film) {          // (what is done makes a film: its page has the recordings, the title, the length)
      const f = el('button', 'vm-los' + (x.film.da ? '' : ' vm-leise')); f.type = 'button'; f.disabled = !x.film.da; f.append(bild('video'), el('span', '', x.film.da ? 'Video machen' : x.film.holt || 'Video wird geholt'));
      f.onclick = () => { if (window.VibeProjektfilm) window.VibeProjektfilm.auf(x.film.projekt); else location.href = '/werkstatt#projektvideo=' + encodeURIComponent(x.film.projekt); }; z.append(f);
    }
    return z;
  }
  function block(alle, maschine, danach, wirklich) {
    raeum(wirklich || alle); const l = (alle || []).filter(x => !maschine || x.maschine === maschine); if (!l.length) return null;
    const b = el('div', 'vm'); b.append(...l.map(x => zeile(x, danach, !!maschine))); return b;
  }
  function male(box, alle, danach, wirklich) {          // (a page that polls every few seconds must not swap the x away under the user's finger. wirklich: all that are open, where the page shows only some of them)
    const sig = JSON.stringify([alle, wirklich, Math.floor(Date.now() / 6e4)]); if (box.dataset.sig === sig) return; box.dataset.sig = sig; const b = block(alle, '', danach, wirklich); box.replaceChildren(...(b ? [b] : []));
  }
  // what is settled here also leaves the lock screen (so it has to know of all that are open, not only of those a page shows)
  let zuletzt = '';
  async function raeum(alle) {
    const da = new Set((alle || []).map(x => x.tag)), sig = [...da].sort().join(); if (!SW || !window.isSecureContext || sig === zuletzt) return; zuletzt = sig;
    try { const r = await SW.getRegistration('/'); if (r && r.getNotifications) (await r.getNotifications()).forEach(n => { if (n.tag !== 'test' && !da.has(n.tag)) n.close(); }); } catch { /* they stay until the user wipes them */ }
  }

  // ---------------- what the service worker says: something came in; a notification was tapped
  const hoerer = new Set(), tippt = () => document.querySelector('.rec,.vs-back,.vt-back,.sl,.zr,dialog[open]') || [...document.querySelectorAll('textarea,input[type=text],input:not([type])')].some(f => f.offsetParent && f.value.trim() && !f.readOnly && f.value !== f.defaultValue);
  function geh(ziel) { const u = new URL(ziel, location.origin); if (u.origin !== location.origin) return; if (u.pathname !== location.pathname) { location.href = u.href; return; } if (u.hash) history.replaceState(null, '', u.pathname + u.hash); location.reload(); }
  if (SW) SW.addEventListener('message', e => {
    const d = e.data || {}; if (d.vibe === 'meldung') hoerer.forEach(f => f());
    if (d.vibe === 'oeffne') { if (e.ports && e.ports[0]) e.ports[0].postMessage(1); if (!tippt()) { geh(d.ziel); return; } const t = toast((d.titel || 'Meldung') + ': tippen zum Öffnen', 20000); t.onclick = () => geh(d.ziel); }
  });

  // ---------------- real notifications on this device
  const kann = () => !!(window.isSecureContext && SW && 'PushManager' in window && 'Notification' in window), ua = navigator.userAgent, ios = /iPad|iPhone/.test(ua) || (/Macintosh/.test(ua) && navigator.maxTouchPoints > 1);
  const name = () => (/iPhone/.test(ua) ? 'iPhone' : ios ? 'iPad' : /Android/.test(ua) ? 'Handy' : 'PC'), b64 = b => btoa(String.fromCharCode(...new Uint8Array(b))).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, ''), roh = s => Uint8Array.from(atob(s.replace(/-/g, '+').replace(/_/g, '/')), c => c.charCodeAt(0));
  const abo = async () => { const r = await SW.getRegistration('/'); return r ? r.pushManager.getSubscription() : null; };
  async function ein() {
    if (await Notification.requestPermission() !== 'granted') throw Error('Nachrichten sind im Browser nicht erlaubt.');
    await SW.register('/sw.js', { scope: '/' }); const r = await SW.ready, d = await (await fetch('/werkstatt/stand?was=push', { cache: 'no-store' })).json(), key = d.push && d.push.schluessel; if (!key) throw Error(d.error || 'vibeFab antwortet gerade nicht.');
    let s = await r.pushManager.getSubscription(); if (s && s.options && s.options.applicationServerKey && b64(s.options.applicationServerKey) !== key) { await s.unsubscribe(); s = null; }          // (signed on with an older key of the server)
    if (!s) s = await r.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: roh(key) });
    return (await tat('push', 'an', { abo: s.toJSON(), geraet: name() })).push;
  }
  async function aus() { const s = await abo(); if (!s) return { an: false }; const d = await tat('push', 'aus', { endpunkt: s.endpoint }); await s.unsubscribe().catch(() => {}); return d.push; }
  async function stand() {          // (signed on here, but the server lost it: signed on again)
    const s = Notification.permission === 'granted' ? await abo() : null; if (!s) return { an: false };
    const d = (await tat('push', 'da', { endpunkt: s.endpoint })).push; return d.an ? d : ein();
  }
  function kanaele(l) {
    const k = el('section', 'wk-gruppe vpu'), box = el('div', 'vpu-box'); k.append(el('h2', '', 'Benachrichtigungen'), box);
    const mal = () => {
      box.replaceChildren(...l.flatMap(q => {
        const b = el('button', 'wk-schalter vpu-k' + (q.an ? ' an' : '')), t = el('span', 'vpu-t'); b.type = 'button'; b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(!!q.an)); b.setAttribute('aria-label', q.name); t.append(el('b', '', q.name), el('small', '', q.klein)); b.append(bild(q.symbol), t, el('i')); b.disabled = !q.geht && !q.an;
        b.onclick = async () => { b.disabled = true; b.classList.toggle('an', !q.an); try { l = (await tat('kanaele', 'schalte', { kanal: q.id, an: !q.an })).kanaele; } catch (e) { toast(e.message, 7000); } mal(); };
        if (!q.an || !q.wahl) return [b];
        const r = el('div', 'vpu-wahl'); r.setAttribute('role', 'group'); r.setAttribute('aria-label', q.name + ': was kommt'); [['fraese', 'Fräse'], ['drucker', 'Drucker'], ['wichtig', 'Nur Wichtiges']].forEach(([w, t]) => { const c = el('button', q.wahl[w] ? 'an' : ''); c.type = 'button'; c.setAttribute('aria-pressed', String(!!q.wahl[w])); c.append(el('span', '', t)); c.disabled = !q.geht; c.onclick = async () => { c.disabled = true; try { l = (await tat('kanaele', 'wahl', { kanal: q.id, art: w, an: !q.wahl[w] })).kanaele; } catch (e) { toast(e.message, 7000); } mal(); }; r.append(c); }); return [b, r];
      }), el('p', 'vpu-was', 'Wichtig ist, wenn etwas auf Dich wartet oder schiefgeht: Fräser wechseln, Pause, Störung. „Fertig“ gehört nicht dazu.'));
      if (l.some(q => q.id === 'durchsage' && q.an && q.geht)) { const t = el('button', 'wk-gross leise'); t.type = 'button'; t.append(bild('tv'), el('span', '', 'Durchsage testen')); t.onclick = async () => { t.disabled = true; t.lastChild.textContent = 'Der Fernseher geht an …'; try { const r = await tat('kanaele', 'probe', { kanal: 'durchsage' }); l = r.kanaele; toast((r.gehoert ? 'Gesagt: ' : 'Kommt noch: ') + (r.gesagt || ''), 7000); } catch (e) { toast(e.message, 9000); } t.lastChild.textContent = 'Durchsage testen'; t.disabled = false; }; box.append(t); }
    };
    mal(); return k;
  }
  function karte() {
    const k = el('section', 'wk-gruppe vpu'), box = el('div', 'vpu-box'); let s = null; k.append(el('h2', '', 'Push auf diesem Gerät'), box);
    const hin = (a, b) => { const h = el('div', 'vpu-hin'); h.append(el('span', '', a)); if (b) h.append(el('small', '', b)); box.append(h); };
    const schalter = (t, an, fn) => {
      const b = el('button', 'wk-schalter' + (an ? ' an' : '')); b.type = 'button'; b.setAttribute('role', 'switch'); b.setAttribute('aria-checked', String(!!an)); b.append(el('span', '', t), el('i'));
      b.onclick = async () => { b.disabled = true; b.classList.toggle('an', !an); try { s = await fn(!an); } catch (e) { toast(e.message, 7000); } mal(); }; box.append(b);
    };
    function mal() {
      box.replaceChildren();
      if (!window.isSecureContext && document.body.dataset.name) { const a = el('a', 'wk-gross'); a.href = 'https://' + document.body.dataset.name + '/werkstatt#geraete'; a.append(bild('lock'), el('span', '', 'Sicher öffnen')); hin('Geht nur in der sicheren App'); box.append(a); return; }
      if (!kann()) { if (ios) hin('Leg es erst auf den Home-Bildschirm', 'Teilen, dann „Zum Home-Bildschirm“, dann von dort öffnen'); else hin('Dieser Browser kann das nicht'); return; }
      if (Notification.permission === 'denied') { hin('Hier nicht erlaubt', matchMedia('(display-mode: standalone)').matches ? 'Einstellungen des ' + (ios ? 'iPads, Mitteilungen, vibeFab' : 'Geräts, Apps, vibeFab, Benachrichtigungen') : 'Schloss neben der Adresse, Benachrichtigungen, Zulassen'); return; }
      schalter('Angemeldet', s && s.an, an => (an ? ein() : aus())); if (!s || !s.an) return;
      const t = el('button', 'wk-gross leise'); t.type = 'button'; t.append(bild('bell'), el('span', '', 'Test')); t.onclick = async () => { t.disabled = true; try { await tat('push', 'test', { endpunkt: (await abo()).endpoint }); toast('Kommt gleich an'); } catch (e) { toast(e.message, 7000); } t.disabled = false; }; box.append(t);
    }
    mal(); if (kann()) stand().then(d => { s = d; mal(); }, () => {}); return k;
  }
  // once a day a signed-on device says that it is still there (its address may have been renewed by the browser)
  if (kann() && /^\/(projects|werkstatt)$/.test(location.pathname) && Notification.permission === 'granted') try { if (Date.now() - (+localStorage.vibePushDa || 0) > 864e5) { localStorage.vibePushDa = Date.now(); setTimeout(() => stand().catch(() => {}), 6000); } } catch { /* without a memory: when the user opens the switch */ }
  window.VibePush = { block, male, karte, kanaele, neu: f => { hoerer.add(f); } };
})();

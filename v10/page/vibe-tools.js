// vibe-tools.js — the owner's stages on a project page:
//   💡 Konzept    a wish goes straight to the model; or, when the user wants a picture first, becomes a new image prompt for Gemini in seconds (werkstatt_konzept.py)
//   📐 CAD        chat messages go to the agent as a fast CAD turn (no production, no done-gate rounds: werkstatt_stufe.py)
//   🎨 Render     Blender renders of the current model (werkstatt_render.py)
//   🏭 Fertigung  the production order: vibemill and the X2D slicer, the full checks (opened from the station Fertigen: vibe-fertigen.js)
//   🎚 Regler     a slider for each number of what just changed, or of the part the owner picked (werkstatt_regler.py)
//   🟩 Platine    a live PCB, with hand moves (vibe-platine.js, werkstatt_platine.py)
// serve.py adds this script to every page; it acts only on a project's page (/p/<project>/).
(() => {
  'use strict';
  // supplier logins live in a Mac's keychain: on a server that tab has nothing to show
  if (window.BoardSettings) window.BoardSettings.tab('logins', { label: 'Logins', order: 90, when: () => false });
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-tools.css'; document.head.append(css);
  function toast(text, ms) {
    const t = el('div', 'vt-toast', text); document.body.append(t);
    setTimeout(() => t.classList.add('weg'), ms || 2200); setTimeout(() => t.remove(), (ms || 2200) + 600);
    return t;
  }
  // ---- speaking instead of typing (one way for every microphone: werkstatt_diktat.py): the sound goes to the owner's own server while the user speaks, and the words appear in the field a moment later. The whole is
  // recorded alongside: if the server does not answer or has no model, that recording is written down at the end, so nothing that was said is lost
  //   mikro(button, field, address, token, after) -> { an: whether it listens or writes, fertig(): stop, and wait for the last words }
  let dran = null;          // (only one listens at a time)
  addEventListener('submit', e => {          // (send is pressed while the user is still speaking: first the last words, then it goes)
    const d = dran, f = e.target; if (!d || !f.contains || !f.contains(d.field)) return; e.preventDefault(); e.stopImmediatePropagation(); const wer = e.submitter; d.ende().then(() => { if (f.isConnected) f.requestSubmit(wer && wer.isConnected && !wer.disabled ? wer : undefined); });
  }, true);
  const kennung = () => Array.from(crypto.getRandomValues(new Uint8Array(10)), v => (v % 36).toString(36)).join('');
  function mikro(button, field, url, token, danach) {
    let jetzt = null, schreibt = null;
    button.type = 'button'; button.title = 'Sprechen'; button.setAttribute('aria-label', 'Sprechen');
    const post = async (weg, body) => { const r = await fetch(url + weg, { method: 'POST', headers: { 'X-Project-Token': token(), 'Content-Type': 'application/octet-stream' }, body }), d = await VibeJson(r); if (!r.ok) throw Error(d.error || 'Nicht verstanden.'); return d; };
    const setz = (s, t) => { if (s.gesehen !== field.value) { s.vor = field.value; s.ab = s.text; }          // (the user has typed in between: what is there stays, the new words follow it)
      s.text = t; const neu = s.ab && t.startsWith(s.ab) ? t.slice(s.ab.length).trim() : t; field.value = (s.vor.trim() ? s.vor.replace(/\s*$/, ' ') : '') + neu; s.gesehen = field.value; field.dispatchEvent(new Event('input', { bubbles: true })); field.scrollTop = field.scrollHeight; };
    async function ganze(blob) {          // (a recording as a whole: the way without the live words)
      button.classList.add('schreibt'); try { const d = await post('', blob); if (d.text) { field.value = (field.value.trim() ? field.value.replace(/\s*$/, ' ') : '') + d.text; field.dispatchEvent(new Event('input', { bubbles: true })); } else toast('Nichts verstanden', 3000); if (d.warnung) toast(d.warnung, 3500); } catch (e) { toast(e.message, 5000); } finally { button.classList.remove('schreibt'); }
    }
    const band = el('input'); band.type = 'file'; band.accept = 'audio/*'; band.setAttribute('capture', ''); band.hidden = true; band.onchange = () => { if (band.files[0]) schreibt = ganze(band.files[0]).finally(() => { schreibt = null; }); band.value = ''; }; button.after(band);
    async function hoer() {
      post('/live?id=' + kennung(), '').catch(() => {});          // (the model wakes up while the user draws breath)
      let strom; try { strom = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true } }); } catch (e) { toast('Das Mikrofon ist nicht erlaubt', 4000); return; }
      const s = { id: kennung(), rest: [], n: 0, vor: field.value, gesehen: field.value, text: '', ab: '', tot: 0, live: true, teile: [] }; if (dran) dran.ende(); jetzt = s; const ich = dran = { field, ende };
      button.classList.add('rec'); button.setAttribute('aria-label', 'Aufnahme beenden'); button.setAttribute('aria-pressed', 'true');
      try { s.rec = new MediaRecorder(strom); s.rec.ondataavailable = e => { if (e.data.size) s.teile.push(e.data); }; s.rec.start(1000); } catch { s.rec = null; }
      s.zu = () => { strom.getTracks().forEach(t => t.stop()); if (s.ctx) s.ctx.close().catch(() => {}); removeEventListener('pagehide', s.fort); button.classList.remove('rec'); button.style.removeProperty('--laut'); button.setAttribute('aria-label', 'Sprechen'); button.setAttribute('aria-pressed', 'false'); s.frei = () => { if (dran === ich) dran = null; }; };
      s.fort = () => { ende(); }; addEventListener('pagehide', s.fort); strom.getTracks()[0].onended = s.fort;
      try {
        const C = window.AudioContext || window.webkitAudioContext; try { s.ctx = new C({ sampleRate: 16000 }); } catch { s.ctx = new C(); }
        await s.ctx.audioWorklet.addModule('/project-assets/vibe-diktat-ton.js'); const ton = new AudioWorkletNode(s.ctx, 'diktat-ton', { numberOfInputs: 1, numberOfOutputs: 0 });
        ton.port.onmessage = e => { if (s.tot > 1) return; s.rest.push(e.data.pcm); s.n += e.data.pcm.byteLength; button.style.setProperty('--laut', Math.min(1, e.data.laut * 7).toFixed(2)); schick(s); };
        s.ctx.createMediaStreamSource(strom).connect(ton); if (s.ctx.state === 'suspended') s.ctx.resume();
      } catch (e) { s.live = false; }
    }
    // one bit after the other: the next goes out when the words of the last are here, so nothing overtakes
    function schick(s, ende) {
      if (!s.live) return Promise.resolve(false); if (s.unterwegs && !ende) return s.unterwegs;
      const los = async () => { const b = new Blob(s.rest); s.rest = []; s.n = 0; try { const d = await post('/live?id=' + s.id + (ende ? '&ende=1' : ''), b); if (d.aus) { s.live = false; return false; } if (d.text != null && d.text !== s.text) setz(s, d.text); return true; } catch { s.live = false; return false; } };
      s.unterwegs = (s.unterwegs || Promise.resolve()).then(los).finally(() => { if (!ende) s.unterwegs = null; }); return s.unterwegs;
    }
    function ende() {
      const s = jetzt; if (!s) return schreibt || Promise.resolve(); jetzt = null; s.tot = 1;
      schreibt = (async () => {
        button.classList.add('schreibt'); await new Promise(r => setTimeout(r, 120)); s.tot = 2;          // (the last syllable is still on its way)
        const band2 = new Promise(r => { if (!s.rec || s.rec.state === 'inactive') { r(); return; } s.rec.onstop = () => r(); s.rec.stop(); }); s.zu(); const gut = await schick(s, true); await band2; button.classList.remove('schreibt');
        if (!gut && s.teile.length) { if (s.text && field.value === s.gesehen) { field.value = s.vor; } await ganze(new Blob(s.teile, { type: s.rec.mimeType })); } else if (gut && !s.text) toast('Nichts verstanden', 2500);
        if (danach) danach();
      })().finally(() => { schreibt = null; button.classList.remove('schreibt'); if (s.frei) s.frei(); }); return schreibt;
    }
    button.onclick = () => {
      if (jetzt) { ende(); return; } if (schreibt) return;
      if (window.isSecureContext && navigator.mediaDevices && window.MediaRecorder && window.AudioWorkletNode) { hoer(); return; }
      if (!matchMedia('(pointer:fine)').matches) { band.click(); return; }          // (http on a phone: its own recorder; the recording becomes words)
      field.focus(); toast('Das Mikrofon geht nur über https. Hier: Win + H', 3500);
    };
    return { button, schreib: f => ganze(f), an: () => !!jetzt || !!schreibt, fertig: () => ende() };
  }
  window.VibeToast = toast; window.VibeMikro = mikro;
  // from a job or a print to its whole project (p: {titel, url} as the server returns it, werkstatt_projekte.wo). null when that project is already being shown
  window.VibeGanz = (p, c, davor) => {
    if (!p || !p.url) return null; const m = p.url.match(/^\/werkstatt#projekt=(.+)$/), name = m && decodeURIComponent(m[1]); if (m ? window.VibeProjekt && window.VibeProjekt.offen() === name : location.pathname === p.url) return null;
    const b = el('button', c || 'vt-ganz'); b.type = 'button'; b.append(window.VibeIcons.bild('layers'), el('span', '', 'Ganzes Projekt')); b.title = p.titel;
    b.onclick = () => { if (davor) davor(); setTimeout(() => { if (m && window.VibeProjekt) window.VibeProjekt.auf(name); else location.href = p.url; }, davor ? 90 : 0); }; return b;
  };
  // the photo of a mill job (werkstatt_schaubild.py): how the piece looks when this job is done. While it is being made, vibemill's own picture
  window.VibeSchau = (s, wo, lage) => {
    const q = 'mappe=' + encodeURIComponent(s.mappe) + '&datei=' + encodeURIComponent(s.datei), l = el('div', 'vt-schau'), D = window.VibeDrei, t = el('div', 'vt-stext'), x = el('button', 'vt-szu', '✕'), b = D ? D.buehne({ dunkel: true, bilder: D.schauBilder(s), wo: 0, neben: () => weg() }) : el('div', 'vt-sbild'); let zahl = 0, uhr = 0, da = true;
    x.type = 'button'; x.setAttribute('aria-label', 'Schließen'); l.append(b, t, x); if (!D) { const i = el('img'); i.alt = ''; i.src = '/werkstatt/bild?was=schau&' + q + '&n=0'; b.append(i); } if (window.VibeBlatt && window.VibeWerkstatt) l.append(window.VibeBlatt.knopf(s.mappe === 'druck' ? { art: 'stueck', id: 'druck', datei: s.datei } : { art: 'stueck', id: s.mappe, datei: s.datei }, s.name || 'Verschicken', 'vt-steil')); l.setAttribute('role', 'dialog'); document.body.append(l);
    const zu = e => { if (!da || e && e.type === 'popstate' && window.VibeDrei && window.VibeDrei.eben()) return; da = false; clearTimeout(uhr); removeEventListener('popstate', zu); removeEventListener('keydown', taste); l.remove(); }, weg = () => { if (da) history.back(); }, taste = e => { if (e.key === 'Escape') weg(); if (D && e.key === 'ArrowRight') b.geh(1); if (D && e.key === 'ArrowLeft') b.geh(-1); };
    history.pushState({ schau: 1 }, ''); addEventListener('popstate', zu); addEventListener('keydown', taste); x.onclick = weg;
    async function lade() {
      let d = null; try { const r = await fetch('/werkstatt/stand?was=schau&' + q, { cache: 'no-store' }); d = (await r.json()).schau; } catch { /* the next look */ } if (!da) return;
      if (d) { s.klein = d.klein; t.replaceChildren(el('b', '', d.name), el('small', '', d.titel + (d.z === 'da' || d.z === 'ohne' ? '' : d.z === 'fehler' ? ' · das Foto ging nicht' : ' · Foto kommt' + (d.schritt ? ': ' + d.schritt : '') + ' …')), ...[window.VibeGanz(d.projekt, '', weg)].filter(Boolean));
        if (d.z === 'da' && !zahl) { zahl = d.bilder; if (D) { b.setze(D.schauBilder(s, zahl), wo); if (lage) b.drei(lage); } } }
      if (!zahl && (!d || (d.z !== 'fehler' && d.z !== 'ohne'))) uhr = setTimeout(lade, 4000);
    }
    lade();
  };
  // an installed app has no reload button: a tap on the logo loads the page anew
  document.querySelectorAll('.logo').forEach(l => { l.setAttribute('role', 'button'); l.tabIndex = 0; l.title = 'Neu laden'; l.setAttribute('aria-label', 'vibeFab, neu laden'); const neu = () => { l.classList.add('laedt'); location.reload(); }; l.onclick = neu; l.onkeydown = e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); neu(); } }; });
  // and it notices a newer version by itself: coming back to it loads it, unless words are typed or something records; then a note to tap
  let fassung = '';
  const frisch = async zurueck => {
    let d; try { d = await (await fetch('/werkstatt/stand?was=fassung', { cache: 'no-store' })).json(); } catch { return; }
    if (!d.fassung) return; if (!fassung) { fassung = d.fassung; return; } if (d.fassung === fassung) return;
    const voll = document.querySelector('.rec,.vs-back,.vt-back,.sl,dialog[open]') || [...document.querySelectorAll('textarea,input[type=text],input:not([type])')].some(f => f.offsetParent && f.value.trim() && !f.readOnly && f.value !== f.defaultValue);
    if (zurueck && !voll) { neuLaden(); return; }
    if (!voll && Date.now() - zuletzt > 12000 && ![...document.querySelectorAll('video')].some(v => !v.paused && v.controls)) { neuLaden(); return; }          // (the page on screen was the old one. Now it loads the new one as soon as the user stops touching it)
    clearTimeout(wart); wart = setTimeout(() => { if (!document.hidden) frisch(false); }, 4000);
    if (voll && !document.querySelector('.vt-neu')) { const t = toast('🔄 Neue Fassung: tippen zum Laden', 86400000); t.classList.add('vt-neu'); t.onclick = neuLaden; }
  };
  // the same page again, at the same place
  let zuletzt = Date.now(), wart = 0; ['pointerdown', 'pointermove', 'keydown', 'wheel', 'scroll', 'touchmove'].forEach(e => addEventListener(e, () => { zuletzt = Date.now(); }, { capture: true, passive: true }));
  const rollt = () => document.getElementById('wk-leib') || document.scrollingElement;
  function neuLaden() { try { sessionStorage.vibeOrt = JSON.stringify({ u: location.pathname + location.hash, y: rollt().scrollTop, t: Date.now() }); } catch { /* then from the top */ } location.reload(); }
  try {
    const o = JSON.parse(sessionStorage.vibeOrt || 'null'); delete sessionStorage.vibeOrt;
    if (o && o.y > 0 && o.u === location.pathname + location.hash && Date.now() - o.t < 20000) { const bis = Date.now() + 6000, hin = () => { const r = rollt(); if (Date.now() - zuletzt < 300 && Date.now() > bis - 5000) return; if (r && r.scrollHeight - r.clientHeight >= o.y - 2) { r.scrollTop = o.y; return; } if (Date.now() < bis) setTimeout(hin, 200); }; setTimeout(hin, 300); }
  } catch { /* from the top */ }
  if (location.protocol !== 'file:') { setTimeout(() => frisch(false), 2500); setInterval(() => { if (!document.hidden) frisch(false); }, 90000); document.addEventListener('visibilitychange', () => { if (!document.hidden) frisch(true); }); }
  // how big this phone's page really is, once per page into the server's own log: a bar that lies under the edge cannot be seen from here
  if (matchMedia('(pointer:coarse)').matches) setTimeout(() => {
    const m = h => { const d = el('div'); d.style.cssText = 'position:fixed;visibility:hidden;width:1px;height:' + h; document.body.append(d); const x = d.offsetHeight; d.remove(); return x; }, v = window.visualViewport || {}, b = document.body.getBoundingClientRect();
    const d = { seite: location.pathname.replace(/[0-9a-f]{20}/, 'x'), innen: [innerWidth, innerHeight], sicht: [Math.round(v.width), Math.round(v.height), Math.round(v.offsetTop), v.scale], schirm: [screen.width, screen.height, devicePixelRatio], body: Math.round(b.height), html: document.documentElement.clientHeight, dvh: m('100dvh'), svh: m('100svh'), lvh: m('100lvh'), rand: [m('env(safe-area-inset-top,0px)'), m('env(safe-area-inset-bottom,0px)')], app: matchMedia('(display-mode: standalone)').matches, ua: navigator.userAgent.slice(0, 160) };
    fetch('/werkstatt/stand?was=mass&d=' + encodeURIComponent(JSON.stringify(d))).catch(() => {});
  }, 1500);
  // the server makes a new page key at every start: a page left open on the phone gets the new one by itself and sends the order again
  // (the pages outside a project; a project's page does it in work8.js)
  if (!/^\/p\//.test(location.pathname)) {
    const echt = window.fetch.bind(window);
    window.fetch = async (url, o) => {
      const r = await echt(url, o), k = o && o.headers && o.headers['X-Project-Token']; if (r.status !== 403 || !k) return r;
      const d = await r.clone().json().catch(() => ({})); if (d.code !== 'stale_project_token') return r;
      const t = await (await echt(location.pathname, { cache: 'no-store' })).text(), neu = (t.match(/data-token="([^"]+)"/) || t.match(/name="project-token" content="([^"]+)"/) || [])[1]; if (!neu || neu === k) return r;
      const meta = document.querySelector('meta[name="project-token"]'); if (meta) meta.content = neu; if (document.body.dataset.token) document.body.dataset.token = neu;
      return echt(url, { ...o, headers: { ...o.headers, 'X-Project-Token': neu } });
    };
  }

  window.VIBE_KONZEPT_ZUERST = true;          // new-project.js: a new project opens with 💡, the agent builds only after "✅ Passt → CAD"
  const m = location.pathname.match(/^\/p\/([0-9a-f]{20})\//);
  if (!m) return;
  const pid = m[1], base = '/p/' + pid + '/vibe/';
  const token = () => (document.querySelector('meta[name="project-token"]') || {}).content || '';
  const data = () => window.BOARD || {};
  const project = () => data().project || {};

  function dialog(title) {
    const back = el('div', 'vt-back'), box = el('div', 'vt-box'), head = el('div', 'vt-head'), x = el('button', 'vt-x', '✕'), name = el('b', '', title);
    x.type = 'button'; x.setAttribute('aria-label', 'Schließen'); x.onclick = () => back.remove();
    back.onclick = e => { if (e.target === back) back.remove(); };
    head.append(name, x); box.append(head); back.append(box); document.body.append(back);
    return { back, box, name };
  }
  async function copy(text) {
    try { if (navigator.clipboard && window.isSecureContext) { await navigator.clipboard.writeText(text); return true; } } catch (e) { /* the old way */ }
    const a = el('textarea'); a.value = text; a.setAttribute('readonly', ''); a.style.position = 'fixed'; a.style.opacity = '0';
    document.body.append(a); a.select(); a.setSelectionRange(0, text.length);
    let ok = false; try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
    a.remove(); return ok;
  }
  async function call(path, body, feld) {          // (feld: what the answer must have; one that came while the server was changing over is none, and the page asks again)
    const r = await fetch(base + path, body === undefined ? { cache: 'no-store' } :
      { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': token() }, body: JSON.stringify(body) });
    const d = await VibeJson(r);
    if (!r.ok) throw Error(d.error || ('Fehler ' + r.status));
    if (feld && (!d || d[feld] === undefined)) throw Error('Keine Verbindung. Gleich noch einmal versuchen.');
    return d;
  }

  const mic = (button, field) => mikro(button, field, base + 'diktat', token).button;

  // ---- the concept. A wish goes straight to the model; a new image prompt for Gemini only when the user wants to see a picture first, not every single time. Before there is a model, the prompt comes first and stands open
  let openConcept = null;
  function conceptDialog() {
    if (openConcept && document.body.contains(openConcept.back)) return openConcept;
    const modell = !!(project().head || project().revision), { back, box, name } = dialog('Konzept');
    const wish = el('textarea', 'vt-text vt-wunsch'), knoepfe = el('div', 'vt-row vt-dazu'), clip = el('button', 'vt-mic', '📎'), pick = el('input'), chips = el('div', 'vt-chips'), files = [];
    wish.rows = 3; wish.placeholder = modell ? 'Was soll anders werden?' : 'Was soll anders sein?'; wish.setAttribute('aria-label', wish.placeholder);
    // a picture or any file with the wish (a screenshot of the ordered motors, a 3MF of a similar thing): pick, paste or drop
    clip.type = 'button'; clip.title = 'Bild oder Datei dazu'; clip.setAttribute('aria-label', 'Bild oder Datei dazu');
    pick.type = 'file'; pick.multiple = true; pick.hidden = true; chips.hidden = true;
    function drawChips() {
      chips.replaceChildren(...files.map((f, i) => {
        const c = el('span', 'vt-chip'), x = el('button', '', '✕');
        x.type = 'button'; x.setAttribute('aria-label', 'Weg'); x.onclick = () => { files.splice(i, 1); drawChips(); };
        c.append(el('span', '', (/^image\//.test(f.type) ? '🖼 ' : '📎 ') + f.name), x); return c;
      }));
      chips.hidden = !files.length; lage();
    }
    function addFiles(list) {
      for (let f of list) {
        if (files.length >= 6) { toast('📎 Höchstens 6 Dateien'); break; }
        if (/^image\.\w+$/.test(f.name)) f = new File([f], 'Bild-' + new Date().toTimeString().slice(0, 8).replace(/:/g, '') + f.name.slice(5), { type: f.type });
        files.push(f);
      }
      drawChips();
    }
    clip.onclick = () => pick.click();
    pick.onchange = () => { addFiles([...pick.files]); pick.value = ''; };
    box.addEventListener('paste', e => { const fs = [...((e.clipboardData && e.clipboardData.files) || [])]; if (fs.length) { e.preventDefault(); addFiles(fs); } });
    box.addEventListener('dragover', e => { e.preventDefault(); box.classList.add('vt-drop'); });
    box.addEventListener('dragleave', e => { if (e.target === box) box.classList.remove('vt-drop'); });
    box.addEventListener('drop', e => { e.preventDefault(); box.classList.remove('vt-drop'); addFiles([...((e.dataTransfer && e.dataTransfer.files) || [])]); });
    async function upload(f) {
      if (f.vibeId) return f.vibeId;
      const r = await fetch('/p/' + pid + '/upload?name=' + encodeURIComponent(f.name), { method: 'POST', headers: { 'X-Project-Token': token() }, body: f });
      const d = await VibeJson(r);
      if (!r.ok) throw Error(d.error || ('Hochladen: Fehler ' + r.status));
      f.vibeId = d.id; return d.id;
    }
    async function dateien() { const ids = []; for (let i = 0; i < files.length; i++) { name.textContent = 'Datei ' + (i + 1) + ' von ' + files.length + ' …'; ids.push(await upload(files[i])); } return ids; }
    const lab = el('label', 'vt-hint'), chk = el('input'); chk.type = 'checkbox'; lab.append(chk, ' mit Render');
    knoepfe.append(mic(el('button', 'vt-mic', '🎤'), wish), clip, pick, lab);
    const row3 = el('div', 'vt-row vt-zwei'), cad = el('button', 'vt-go vt-prim', modell ? 'Ins CAD' : 'Modell bauen'), again = el('button', 'vt-go', 'Neuer Bild-Prompt');
    cad.type = again.type = 'button'; row3.append(cad, again);
    const tun = el('div', 'vt-tun'), open = el('div', 'vt-hint'); tun.append(wish, chips, knoepfe, row3, open);
    // the image prompt and its versions
    const teil = el('section', 'vt-prompt'), kopf = el('h3', '', 'Bild-Prompt'),          // (always open: as a line without an arrow, nobody saw that text and "Kopieren" were in it)
      text = el('textarea', 'vt-text'), row1 = el('div', 'vt-row'), cp = el('button', 'vt-go', '📋 Kopieren'), gem = el('a', 'vt-link', 'Gemini ↗');
    text.rows = 9; text.setAttribute('aria-label', 'Bild-Prompt'); cp.type = 'button'; gem.href = 'https://gemini.google.com/app'; gem.target = '_blank'; gem.rel = 'noopener'; row1.append(cp, gem); teil.append(kopf, text, row1);
    const hist = el('details', 'vt-hist'), list = el('div', 'vt-list'); hist.append(el('summary', '', 'Verlauf'), list);
    box.append(...(modell ? [tun, teil] : [teil, tun]), hist);
    let st = null, laeuft = false;
    function lage() {          // (each button only when it has something to do)
      const wort = !!(wish.value.trim() || files.length), hand = !!st && text.value.trim() !== st.current.prompt.trim();
      cad.disabled = laeuft || !st || !(wort || hand || !modell || st.neu); again.disabled = laeuft || !st || !(wort || st.direkt.length); cp.disabled = clip.disabled = laeuft;
    }
    wish.oninput = text.oninput = lage;
    function busy(on, was) { laeuft = on; box.classList.toggle('vt-laeuft', on); text.classList.toggle('vt-wait', on); wish.classList.toggle('vt-wait', on); name.textContent = on && was ? was : 'Konzept'; lage(); }
    function show(neu) {
      st = neu; const cur = st.current; text.value = cur.prompt; busy(false); hist.hidden = st.versions.length < 2;
      kopf.textContent = 'Bild-Prompt v' + cur.n; open.textContent = st.offen.length ? 'Noch nicht im CAD: ' + st.offen.join(' · ') : '';
      list.replaceChildren(...st.versions.map(v => {
        const r = el('div', 'vt-vrow'), b = el('button', 'vt-link', '↩');
        b.type = 'button'; b.title = 'Diese Version wieder nehmen'; b.onclick = () => run({ version: v.n });
        const when = new Date(v.t * 1000).toTimeString().slice(0, 5);
        const was = (v.wunsch || ((v.dateien || []).length ? '' : { projekt: 'aus dem Projekt', hand: 'von Hand', 'zurück': 'zurückgeholt' }[v.quelle] || 'an das Modell angepasst')) +
          ((v.dateien || []).length ? ' 📎 ' + v.dateien.join(', ') : '');
        r.append(el('b', '', 'v' + v.n), el('span', '', ' ' + was.trim() + ' · ' + when + ' '), b);
        return r;
      }));
    }
    async function run(body) {
      busy(true, body ? '' : 'Konzept …');
      try { show(body ? await call('konzept', body) : await call('konzept')); } catch (e) { busy(false); toast('⚠️ ' + e.message); }
    }
    cp.onclick = async () => toast((await copy(text.value)) ? 'Kopiert' : 'Markier den Text und kopier ihn');
    again.onclick = async () => {
      busy(true, 'Neuer Bild-Prompt …');
      try {
        const ids = await dateien(); name.textContent = 'Neuer Bild-Prompt …';
        const neu = await call('konzept', { wunsch: wish.value.trim(), text: text.value, dateien: ids, nachziehen: true });
        wish.value = ''; files.length = 0; drawChips(); show(neu); teil.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
      } catch (e) { busy(false); toast('⚠️ ' + e.message, 4000); }
    };
    cad.onclick = async () => {
      busy(true, 'Geht an den Agenten …');
      try { const ids = await dateien(); await call('konzept/cad', { wunsch: wish.value.trim(), dateien: ids, render: chk.checked, text: text.value }); toast('Der Agent baut es ein', 3000); back.remove(); }
      catch (e) { busy(false); toast('⚠️ ' + e.message, 4000); }
    };
    openConcept = { back, run }; run(); if (modell && matchMedia('(pointer:fine)').matches) wish.focus();
    return openConcept;
  }

  // ---- 🏭 the production order
  function productionDialog() {
    const head = project().head || project().revision;
    const { back, box } = dialog('Zeichnungen und Anleitung' + (head ? ' · Rev. ' + head : ''));
    box.append(el('div', 'vt-hint', 'Der Agent macht Zeichnungen, Stückliste und Bauanleitung und prüft alles noch einmal.'));
    const note = el('textarea', 'vt-text'); note.rows = 2; note.placeholder = 'Hinweis (optional), z. B. Brett 20 mm Eiche';
    const row = el('div', 'vt-row'), go = el('button', 'vt-go vt-prim', '▶ Auftrag senden'); go.type = 'button'; row.append(go);
    box.append(note, row);
    go.onclick = async () => {
      go.disabled = true;
      try { await call('fertigung', { hinweis: note.value }); toast('🏭 Fertigungsauftrag an den Agenten', 3000); back.remove(); }
      catch (e) { go.disabled = false; toast('⚠️ ' + e.message); }
    };
  }

  // ---- 🎨 renders
  function renderDialog() {
    const { back, box } = dialog('🎨 Render');
    const t = el('textarea', 'vt-text'); t.rows = 3;
    t.placeholder = 'optional: z. B. schräg von oben, Explosion, dunkler Holztisch, warmes Licht, fein';
    const teil = el('button', 'vt-go', 'Verschicken'); teil.type = 'button'; teil.onclick = () => { location.href = '/werkstatt#verschicken=' + encodeURIComponent(pid + '|' + (document.title.split(' · ')[0] || 'Projekt')); };
    const row = el('div', 'vt-row'), go = el('button', 'vt-go vt-prim', '▶ Rendern'), hint = el('span', 'vt-hint', 'Blender · ein paar Minuten');
    go.type = 'button'; row.append(go, teil, hint);
    const list = el('div', 'vt-list'); box.append(t, row, list);
    let timer = 0;
    async function load() {
      if (!document.body.contains(back)) return;
      const d = await call('render');
      list.replaceChildren(...(d.jobs || []).map(j => {
        const card = el('div', 'vt-job'), top = el('div', 'vt-jtop');
        const icon = j.state === 'fertig' ? '✅' : j.state === 'fehler' ? '⚠️' : '⏳';
        top.append(el('b', '', j.id === 'deckbild' ? 'Neuestes Modell' : icon + ' ' + j.id.slice(9, 11) + ':' + j.id.slice(11, 13)), el('span', 'vt-hint', j.id === 'deckbild' ? 'von selbst, immer aktuell' : (j.text || 'Standard') + ' · ' + (j.style || []).join(' · ')));
        card.append(top);
        if (j.error) card.append(el('div', 'vt-err', j.error.slice(0, 300)));
        const grid = el('div', 'vt-grid');
        for (const f of j.images || []) {
          const a = el('a'); a.href = base + 'render/' + j.id + '/' + f + (j.v ? '?v=' + j.v : ''); a.target = '_blank';
          const img = el('img'); img.src = a.href; img.alt = f; img.loading = 'lazy'; a.append(img); grid.append(a);
        }
        if (j.nas) card.append(el('div', 'vt-hint', 'Ablage: ' + j.nas));
        card.append(grid); return card;
      }));
      go.disabled = !!d.running; go.textContent = d.running ? '⏳ Rendert …' : '▶ Rendern';
      clearTimeout(timer); if (d.running) timer = setTimeout(load, 4000);
    }
    go.onclick = async () => {
      go.disabled = true;
      try { await call('render', { text: t.value }); toast('🎨 Render gestartet'); setTimeout(load, 800); }
      catch (e) { toast('⚠️ ' + e.message); go.disabled = false; }
    };
    load().catch(e => toast('⚠️ ' + e.message));
  }

  // ---- where the chat's words go: to the agent, who changes the model; while there is no model yet, into the plan. No switch between plan and model. The plan has its own field on its own page
  const ziel = () => (project().head || project().revision ? 'cad' : 'plan');
  function attachments() { const c = document.getElementById('chsn'); return !!(c && !c.hidden && c.children.length); }
  window.VibeStufe = {
    stufe: () => 'cad',
    abfangen(text, ids) {
      if (ids !== undefined) {          // work8.js, after the chat's pictures are uploaded: in 💡 they go to the concept too
        if (ziel() !== 'plan' || !ids.length || !window.VibePlan) return false;
        VibePlan.wunsch(String(text || '').trim(), ids).then(() => VibeSchale.geh('plan'), e => toast('⚠️ ' + e.message, 5000)); return true;
      }
      const t = document.getElementById('cht');
      if (ziel() !== 'plan' || !t || !t.value.trim() || attachments() || !window.VibePlan) return false;
      const w = t.value.trim(); t.value = ''; VibePlan.wunsch(w).then(() => VibeSchale.geh('plan'), e => { t.value = w; toast('⚠️ ' + e.message, 5000); }); return true;
    },
    mode: ziel
  };
  function platzhalter() { const t = document.getElementById('cht'); if (t) t.placeholder = ziel() === 'plan' ? 'Was soll es werden?' : 'Was soll anders werden?'; return !!t; }

  // ---- 🎚 sliders for what just changed
  const VP = 'vibe-cam-' + pid;
  function reloadKeepingView() {
    try { const c = window.BoardViewer && BoardViewer.cam; if (c) sessionStorage.setItem(VP, JSON.stringify({ t: Date.now(), yaw: c.yaw, pitch: c.pitch, dist: c.dist, target: c.target })); } catch (e) { /* no view to keep */ }
    if (window.VibeEdit && VibeEdit.remember && VibeEdit.state().on) VibeEdit.remember();          // (only then: after a part had been moved the page came back asking for a part to edit)
    if (location.search) location.replace(location.pathname + '#ws=design'); else { location.hash = 'ws=design'; location.reload(); }
  }
  window.VibeReload = reloadKeepingView;
  window.VibeTools = { mic, call, toast, dialog, produktion: productionDialog, konzept: conceptDialog };          // vibe-platine.js uses the same helpers
  function restoreView() {
    let s = null; try { s = JSON.parse(sessionStorage.getItem(VP) || 'null'); sessionStorage.removeItem(VP); } catch (e) { s = null; }
    if (!s || Date.now() - s.t > 120000) return;
    const apply = () => { const V = window.BoardViewer; if (!V || !V.ready) return false; Object.assign(V.cam, { yaw: s.yaw, pitch: s.pitch, dist: s.dist, target: s.target }); V.redraw(); return true; };
    let n = 0; const iv = setInterval(() => { if ((apply() && ++n > 3) || n > 40) clearInterval(iv); else if (!window.BoardViewer || !BoardViewer.ready) n++; }, 250);
  }
  function dock() {
    let d = document.getElementById('vibe-dock');
    const view = document.getElementById('view');
    if (!d && view) { d = el('div'); d.id = 'vibe-dock'; view.append(d); }
    return d;
  }
  let sliderHead = 0, sliderTeil = null;
  const melde = (da, neu) => dispatchEvent(new CustomEvent('vibe-regler', { detail: { da, neu, teil: sliderTeil } }));
  async function sliders() {          // what just changed
    if (!document.getElementById('view') || location.hash.indexOf('ws=') >= 0 && location.hash.indexOf('ws=design') < 0) return;
    if (sliderTeil) return;
    let d; try { d = await call('regler', undefined, 'items'); } catch (e) { return; }
    if (d.head === sliderHead) return; sliderHead = d.head; if (letzte && !d.items.some(i => i.part === letzte.teil)) letzte = null;
    kasten(d); melde(!!d.items.length, !!d.items.length);
  }
  window.VibeRegler = {          // the picked part's own sizes (🎚 Maße); without a part, what just changed
    async zeigen(teil) {
      sliderTeil = teil || null; sliderHead = 0;
      if (!teil) return sliders();
      let d; try { d = await call('regler?teil=' + encodeURIComponent(teil)); } catch (e) { toast('⚠️ ' + e.message); return; }
      if (sliderTeil !== teil) return;
      kasten(d); melde(!!d.items.length, false);
    },
    weg() { sliderTeil = null; dock()?.querySelector('.vr-box')?.remove(); },
    neu() { letzte = null; const t = sliderTeil; sliderHead = 0; return document.querySelector('.vr-box') || t ? VibeRegler.zeigen(t) : sliders(); }          // (the model stepped to another version: its measures again)
  };
  // a measure pulled by hand changes this one part. What touches it does not follow by itself: one tap has the agent do it
  let letzte = null;
  function danach() {
    const l = letzte, z = el('div', 'vr-danach'), mach = (icon, text, fn) => { const b = el('button', ''); b.type = 'button'; b.append(window.VibeIcons.bild(icon), el('span', '', text)); b.onclick = fn; return b; };
    z.append(el('small', '', l.label + ': ' + l.alt + ' → ' + l.neu), mach('undo-2', 'Rückgängig', () => window.VibeStaende && VibeStaende.geh('undo')));
    const teile = (window.BoardViewer && BoardViewer.parts) || []; if (teile.length > 1) z.append(mach('wand-sparkles', 'Rest anpassen', async e => {
      const b = e.currentTarget; b.disabled = true;
      try { await call('edit/frage', { text: 'Ich habe bei „' + l.name + '“ das Maß „' + l.label + '“ von ' + l.alt + ' auf ' + l.neu + ' gestellt. Pass alles an, was daran hängt: Lage und Maße der angrenzenden Teile, Bohrungen, Gelenke, Kabel. Alles andere lässt Du, wie es ist.', teile: [l.teil] }); letzte = null; z.remove(); toast('Der Agent passt den Rest an'); }
      catch (err) { b.disabled = false; toast('⚠️ ' + err.message, 5000); }
    })); return z;
  }
  function kasten(d) {
    const host = dock(); if (!host) return;
    host.querySelector('.vr-box')?.remove();
    if (!d.items.length && !sliderTeil) return;
    const boxEl = el('div', 'vr-box'), head = el('div', 'vr-head'), x = el('button', 'vt-x', '✕');
    x.type = 'button'; x.setAttribute('aria-label', 'Schließen'); x.onclick = () => { boxEl.remove(); if (window.VibeSchale) VibeSchale.masse(false); };
    const names = [...new Set(d.items.map(i => i.name))];
    head.append(el('b', '', d.items.length ? '🎚 ' + names.join(', ') : '🎚 Keine einstellbaren Maße'), x); boxEl.append(head);
    const rows = [], viele = d.items.length > 1;
    for (const it of d.items) for (const a of it.args) {
      const r = el(a.wahl ? 'div' : 'label', 'vr-row' + (a.wahl ? ' vr-wahl' : '')), inp = el('input'), val = el('span', 'vr-val');
      inp.type = 'range'; inp.min = a.min; inp.max = a.max; inp.step = a.step; inp.value = a.value;
      const fmt = v => (a.wahl ? (a.wahl.find(w => w[0] === +v) || [0, v])[1] : (+v).toLocaleString('de-DE', { maximumFractionDigits: 2 }) + (a.unit ? ' ' + a.unit : ''));
      val.textContent = fmt(a.value);
      const seg = el('span', 'vr-seg'); (a.wahl || []).forEach(w => { const b = el('button', '', w[1]); b.type = 'button'; b.setAttribute('aria-pressed', String(w[0] === a.value)); b.onclick = () => { if (w[0] === a.value) return; [...seg.children].forEach(x => x.setAttribute('aria-pressed', String(x === b))); inp.value = w[0]; inp.onchange(); }; seg.append(b); });          // (yes/no and choices of a generator: a tap each)
      inp.oninput = () => { val.textContent = fmt(inp.value); };
      inp.onchange = async () => {
        boxEl.classList.add('vt-wait'); const wait = toast('⏳ ' + (a.wahl || it.title === 'Form' ? '' : it.title + ' ') + a.label + ': ' + fmt(inp.value) + ' …', 60000);
        try {
          const r = await call('regler', { base: d.head, part: it.part, feature: it.feature, field: a.field, value: +inp.value }), st = window.BoardViewer && BoardViewer.stand;
          letzte = { teil: it.part, name: it.name, label: a.label, alt: letzte && letzte.teil === it.part && letzte.label === a.label ? letzte.alt : fmt(a.value), neu: fmt(inp.value) };
          if (!st) { reloadKeepingView(); return; } await st.zeig(r.revision, true); wait.remove(); toast('Gespeichert' + (window.VibeStaende ? ' als ' + VibeStaende.nr() : '')); const t = sliderTeil; sliderHead = 0; if (t) VibeRegler.zeigen(t); else sliders();
        }
        catch (e) { wait.remove(); boxEl.classList.remove('vt-wait'); inp.value = a.value; val.textContent = fmt(a.value); [...seg.children].forEach((x, i) => x.setAttribute('aria-pressed', String(a.wahl[i][0] === a.value))); toast('⚠️ ' + e.message, 5000); }
      };
      const lab = el('span', 'vr-lab', a.label); if (viele && (it.title !== 'Form' || names.length > 1)) lab.append(el('small', '', it.title === 'Form' ? it.name : it.title)); if (a.wahl) r.append(lab, seg); else r.append(lab, inp, val);
      rows.push(r); boxEl.append(r);
    }
    if (rows.length > 3) {          // (not overloaded: three sliders, the rest behind one button)
      rows.slice(3).forEach(r => { r.hidden = true; });
      const more = el('button', 'vr-more', '+ ' + (rows.length - 3) + (rows.length === 4 ? ' weiteres Maß' : ' weitere Maße')); more.type = 'button';
      more.onclick = () => { rows.forEach(r => { r.hidden = false; }); more.remove(); };
      boxEl.append(more);
    }
    if (letzte && d.items.some(i => i.part === letzte.teil)) boxEl.append(danach());
    host.prepend(boxEl);
  }

  function mount() {
    const brief = document.getElementById('brief-open');
    if (!brief || document.getElementById('vt-render')) return !!brief;
    const mk = (id, icon, title, fn) => { const b = el('button', 'vt-btn', icon); b.id = id; b.type = 'button'; b.title = title; b.setAttribute('aria-label', title); b.onclick = fn; return b; };
    brief.after(mk('vt-konzept', '💡', 'Bild-Prompt für Gemini', () => conceptDialog()),
      mk('vt-render', '🎨', 'Render (Blender)', renderDialog),
      mk('vt-platine', '🟩', 'Platine (Kelvin): live ansehen, Bauteile schieben, fräsen oder bestellen', () => window.VibePlatine && VibePlatine.open()));
    return true;
  }
  let tries = 0, konzeptZuerst = /(^|[#&])vibe=konzept\b/.test(location.hash);
  const wait = setInterval(() => {
    const a = mount(), b = platzhalter();
    if (a && konzeptZuerst) { konzeptZuerst = false; history.replaceState(null, '', location.pathname + location.search + location.hash.replace(/&?vibe=konzept/, '')); conceptDialog(); }
    if ((a && b) || ++tries > 60) clearInterval(wait);
  }, 250);
  restoreView();
  document.addEventListener('board-viewer-ready', () => setTimeout(sliders, 600));
  setTimeout(sliders, 2500);
  setInterval(sliders, 20000);
})();

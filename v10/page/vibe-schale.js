// vibe-schale.js — the shell of a project page, built so the UI works well on phones (no text overflow, no overlapping elements).
//   four stations: 🧭 Plan (vibe-plan.js) · 📐 Modell (the 3D view) · 🏭 Fertigen (vibe-fertigen.js) · 💬 Chat
//     phone: the tab bar at the bottom; wider: tabs in the header, the chat stays at the right
//   phone, 3D view: nothing floats over the model. Under it one row of tools (Teile, Formen, Bewegen, Maße, Ansicht) and one field
//     "Was soll anders werden?" with 📎 and 🎤. What is picked shows as a chip; the words go to the agent with it
//   ⋯ Mehr: everything else as tiles (Anforderungen, Bild-Prompt, Render, Platine, Zeitleiste, …)
// It moves and hides review8.html's own controls, it does not copy them: each tile and tool presses the original button.
(() => {
  'use strict';
  const m = location.pathname.match(/^\/p\/([0-9a-f]{20})\//), view = document.getElementById('view'), tabs = document.getElementById('ptabs');
  if (!m || !view || !tabs) return;
  // an iPad held upright is too narrow for the desk with its three columns (the bar overlapped itself) and gets the phone's page, a little larger. Turned round, the desk is back
  const sicht = document.querySelector('meta[name=viewport]'), wie = sicht.content, hoch = matchMedia('(orientation:portrait) and (pointer:coarse)'), dreh = () => { const w = Math.min(screen.width, screen.height); sicht.content = hoch.matches && w >= 700 && w < 1100 ? wie.replace(/width=device-width, initial-scale=1/, 'width=640') : wie; };
  dreh(); hoch.addEventListener('change', dreh);
  const pid = m[1], PH = matchMedia('(max-width:699px)'), body = document.body, stage = document.querySelector('.stage');
  const $ = id => document.getElementById(id);
  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text != null) n.textContent = text; return n; };
  const V = () => window.BoardViewer, T = () => window.VibeTools, project = () => (window.BOARD || {}).project || {};
  const SYM = {          // our words → Lucide's
    plan: 'compass', modell: 'box', fertigen: 'factory', teile: 'list', form: 'pencil', bewegen: 'hand', masse: 'ruler', ansicht: 'eye', mehr: 'ellipsis',
    clip: 'paperclip', los: 'send', zu: 'x', info: 'info', zurueck: 'chevron-left'
  };
  const sym = k => { const s = window.VibeIcons.bild(SYM[k] || k); s.classList.add('vs-sym'); return s; };          // (vibe-icons.js: a name of ours, a Lucide name or a sign that stands for one)
  const knopf = (cls, icon, text, fn, tip) => {
    const b = el('button', cls); b.type = 'button'; if (icon) b.append(sym(icon)); if (text) b.append(el('span', '', text));
    b.setAttribute('aria-label', tip || text || ''); if (tip) b.title = tip; b.onclick = fn; return b;
  };

  // ---------------- back on a phone closes what lies on top (a sheet, the slicer) before it leaves the page
  const STAPEL = []; let selbst = 0;
  function schicht(zu) {          // -> close(): takes the layer away and its step in the history with it
    const s = { zu }; STAPEL.push(s); history.pushState({ vs: STAPEL.length }, '');
    return () => { const i = STAPEL.indexOf(s); if (i < 0) return; STAPEL.splice(i, 1); selbst++; history.back(); zu(); };
  }
  addEventListener('popstate', () => { if (selbst) { selbst--; return; } const s = STAPEL.pop(); if (s) s.zu(); });
  function blatt(titel, fort) {          // a sheet from the bottom (phone) or a dialog (wider). fort(): when it closes, however it closes
    const back = el('div', 'vs-back'), box = el('div', 'vs-blatt'), kopf = el('div', 'vs-bkopf'), leib = el('div', 'vs-bleib');
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', titel);
    const zu = schicht(() => { document.removeEventListener('keydown', esc, true); if (back.contains(document.activeElement)) document.activeElement.blur(); back.remove(); if (fort) fort(); });
    const esc = e => { if (e.key === 'Escape') { e.stopPropagation(); zu(); } };
    document.addEventListener('keydown', esc, true);
    kopf.append(el('b', '', titel), knopf('vs-zu', 'zu', '', zu, 'Schließen'));
    back.onclick = e => { if (e.target === back) zu(); };
    box.append(kopf, leib); back.append(box); body.append(back);
    return { zu, leib, box };
  }

  // ---------------- the stations
  const ST = {}; let cur = null;
  const seite = el('section', 'vs-seite'); seite.id = 'vs-seite'; seite.hidden = true; stage.append(seite);
  function breite() { const s = $('side'); seite.style.right = PH.matches || !s || !s.offsetWidth ? '' : (stage.getBoundingClientRect().right - s.getBoundingClientRect().left) + 'px'; }
  function merken() {          // (the address keeps the station: a reload or a shared link opens it again)
    const h = location.hash.replace(/[&#]?vibe=\w+/g, '').replace(/^#?&?/, '');
    try { history.replaceState(history.state, '', location.pathname + location.search + (h || cur ? '#' + [h, cur ? 'vibe=' + cur : ''].filter(Boolean).join('&') : '')); } catch (e) { /* file: */ }
  }
  function geh(name) {
    if (name && !ST[name]) { location.reload(); return; }          // (its file did not arrive: vibe-netz.js)
    if (name !== cur) {
      if (cur && ST[cur].weg) ST[cur].weg();
      cur = name || null;
      seite.replaceChildren(); seite.hidden = !cur; seite.scrollTop = 0;
      body.dataset.vs = cur || 'modell';
      if (cur) { if (window.VibeEdit && VibeEdit.state().on) VibeEdit.stop(); if (window.VibeBewegung && VibeBewegung.state().on) VibeBewegung.stop(); breite(); ST[cur].zeigen(seite); }
      merken();
      if (V()) { V().pause(!!cur || (PH.matches && body.dataset.pm !== '3d')); if (!cur) V().redraw(); } leer();
    }
    marken();
  }
  function modell() { const b = tabs.querySelector('[data-pm="3d"]'); geh(null); if (PH.matches && body.dataset.pm !== '3d') b.click(); if (V() && V().ready && V().ws() !== 'design') V().setWs('design'); }
  function chat() { geh(null); if (PH.matches) tabs.querySelector('[data-pm="chat"]').click(); else if (V() && V().side) V().side.open(true, true); }
  const NAV = [['plan', 'plan', 'Plan'], ['modell', 'modell', 'Modell'], ['fertigen', 'fertigen', 'Fertigen']];
  function marken() {
    document.querySelectorAll('[data-vst]').forEach(b => {
      const s = b.dataset.vst, an = cur ? s === cur : s === 'modell' && (!PH.matches || body.dataset.pm === '3d');
      b.setAttribute('aria-pressed', String(an));
      if (s === 'plan' && b.hidden !== !!project().einfach) b.hidden = !!project().einfach;          // (one printed part has none)
    });
  }
  // the phone's bar: upstream's three buttons stay (their badges and handlers), two stations join them
  (function () {
    const dreid = tabs.querySelector('[data-pm="3d"]'), ch = tabs.querySelector('[data-pm="chat"]');
    const mk = ([s, i, t]) => { const b = knopf('', i, t, () => geh(s)); b.dataset.vst = s; b.append(el('i')); return b; };
    dreid.querySelector('span').textContent = 'Modell'; dreid.dataset.vst = 'modell'; dreid.setAttribute('aria-label', 'Modell');
    ch.querySelector('span').textContent = 'Chat';
    tabs.prepend(mk(NAV[0]), dreid, mk(NAV[2]));
    tabs.append(ch);
    tabs.addEventListener('click', e => { const b = e.target.closest('[data-pm]'); if (!b || !tabs.contains(b)) return; geh(null); if (b === dreid && V() && V().ready && V().ws() !== 'design') V().setWs('design'); marken(); });
    // wider: the same three in the header (the chat is at the right already)
    const kopf = el('nav', 'vs-tabs'); kopf.setAttribute('aria-label', 'Stationen');
    NAV.forEach(([s, i, t]) => { const b = knopf('', i, t, () => (s === 'modell' ? modell() : geh(s))); b.dataset.vst = s; kopf.append(b); });
    const brief = $('brief-open'); brief.before(kopf);
  })();
  new MutationObserver(marken).observe(body, { attributes: true, attributeFilter: ['data-pm'] });

  // the chat's field like every other one: the words, and under them one row with microphone, attach file and photo. The camera takes a photo; the picture of the model, which hid behind it, has its own sign
  (function () {
    const f = $('chf'), pick = $('chat-files'), snap = $('chsnap'), clip = $('chattach'), mic = $('chmic'), send = f && f.querySelector('button[type=submit]'); if (!f || !pick || !snap || !clip || !send) return;
    const r = el('div', 'vs-creihe'), k = el('input'), kam = knopf('ib', 'camera', '', () => k.click(), 'Foto machen'), zeichen = (b, i, t) => { const s = b.querySelector('svg'); if (s) s.replaceWith(sym(i)); b.title = t; b.setAttribute('aria-label', t); };
    k.type = 'file'; k.accept = 'image/*'; k.setAttribute('capture', 'environment'); k.hidden = true; k.onchange = () => { const d = new DataTransfer(); [...k.files].forEach(x => d.items.add(x)); k.value = ''; pick.files = d.files; pick.dispatchEvent(new Event('change')); };
    zeichen(clip, 'clip', 'Bilder oder Videos anhängen'); zeichen(snap, 'modell', 'Bild vom Modell mitschicken'); r.append(kam, k, clip, snap); if (mic) r.append(mic); const st = $('compose-status'); if (st) r.append(st); r.append(send); f.append(r); f.classList.add('vs-cneu');
  })();

  // ---------------- ⋯ everything else
  const druecke = id => () => { const b = $(id); if (b) b.click(); };
  const flaeche = ws => () => { modell(); if (V()) V().setWs(ws); };
  function mehr() {
    const { leib, zu } = blatt('Mehr'), gitter = el('div', 'vs-kacheln');
    const k = (i, t, fn) => gitter.append(knopf('vs-kachel', i, t, () => { zu(); setTimeout(fn, 30); }));
    if (project().einfach) k('layers', 'Als Projekt', async () => { try { await T().call('teil', { projekt: true }); project().einfach = false; marken(); geh('plan'); } catch (e) { T().toast(e.message, 5000); } });          // (one printed part has grown: with its plan from now on)
    k('📄', 'Anforderungen', druecke('brief-open'));
    k('🎨', 'Render', druecke('vt-render'));
    k('💡', 'Bild-Prompt', druecke('vt-konzept'));
    k('🟩', 'Platine', druecke('vt-platine'));
    k('🔧', 'Montage', flaeche('assembly'));
    k('💪', 'Hält es?', () => (window.VibeTragen ? VibeTragen.auf() : flaeche('analysis')()));
    k('🧾', 'Stückliste', flaeche('manufacturing'));
    k('history', 'Versionen', () => { modell(); if (window.VibeStaende) VibeStaende.liste(); });
    k('⚡', 'Aktivität', () => { geh(null); if (PH.matches) tabs.querySelector('[data-pm="activity"]').click(); else if (V()) { V().side.open(true, true); V().side.tab('activity'); } });
    if (!$('kin').hidden && $('kmb').children.length) k('🎛', 'Mechanik', () => { modell(); body.classList.toggle('vs-kin'); });
    k('drill', 'Werkstatt', () => { location.href = '/werkstatt'; });
    k('⚙️', 'Einstellungen', druecke('psetb'));
    k('🔄', 'Neu laden', () => location.reload());          // (an installed app has no reload button)
    leib.append(gitter);
  }
  document.querySelector('.bar-r').append(Object.assign(knopf('vs-mehr', 'mehr', '', mehr, 'Mehr'), { id: 'vs-mehr' }));

  // ---------------- under the 3D view: tools, the picked part, the field
  const unten = el('section', 'vs-unten'); unten.id = 'vs-unten'; unten.setAttribute('aria-label', 'Formen');
  const wahl = el('div', 'vs-wahl'), zeile = el('div', 'vs-werk');
  wahl.hidden = true;
  let vdock = $('vibe-dock'); if (!vdock) { vdock = el('div'); vdock.id = 'vibe-dock'; view.append(vdock); }
  const werk = {};
  const an = (k, fn, icon, text) => { werk[k] = knopf('', icon, text, fn); zeile.append(werk[k]); };
  an('teile', () => $('mobile-tree').click(), 'teile', 'Teileliste');
  an('form', () => { if (!window.VibeEdit) return; if (PH.matches && !VibeEdit.state().on) masse(false); if (window.VibeBewegung && VibeBewegung.state().on) VibeBewegung.stop(); VibeEdit.state().on ? VibeEdit.stop() : VibeEdit.start(); }, 'form', 'Bearbeiten');
  an('stift', () => { if (window.VibeStift) { if (PH.matches) masse(false); VibeStift.an(); } }, 'lasso', 'Einkreisen'); { const s = setInterval(() => { if (!window.VibeStift) return; clearInterval(s); VibeStift.taste(werk.stift); }, 200); }
  an('bewegen', () => { const b = view.querySelector('.vb-fab'); if (b) b.click(); }, 'bewegen', 'Bewegen');
  an('masse', () => { if (PH.matches && window.VibeEdit && VibeEdit.state().on) VibeEdit.stop(); masse(); }, 'masse', 'Maße');          // (a phone has room for one of the two)
  an('ansicht', ansicht, 'ansicht', 'Ansicht');
  // how the model is drawn, in a sheet of its own: the small row that came up instead lay under "Rückgängig", and a tap on the first of its signs undid the model
  function ansicht() {
    const { leib, zu } = blatt('Ansicht'), gitter = el('div', 'vs-kacheln'), ARTEN = { shaded: ['contrast', 'Schattiert'], lines: ['cuboid', 'Linien'], xray: ['scan', 'Röntgen'], see: ['eye', 'Durchsichtig'], stress: ['weight', 'Belastung'] };
    [...document.querySelectorAll('#disp button'), $('mkb')].forEach(b => { if (!b || b.hidden || b.disabled) return; const [i, t] = ARTEN[b.dataset.v] || ['map-pin', 'Markierungen'], k = knopf('vs-kachel', i, t, () => { zu(); setTimeout(() => b.click(), 30); }); k.setAttribute('aria-pressed', b.getAttribute('aria-pressed') || 'false'); gitter.append(k); }); leib.append(gitter);
  }
  function masse(auf) {
    const jetzt = auf === undefined ? !body.classList.contains('vs-masse') : auf;
    body.classList.toggle('vs-masse', jetzt); werk.masse.setAttribute('aria-pressed', String(jetzt));
    if (jetzt && window.VibeRegler) VibeRegler.zeigen(gewaehlt().length === 1 ? gewaehlt()[0] : null);
  }
  addEventListener('vibe-regler', e => { werk.masse.classList.toggle('neu', !!e.detail.neu && !body.classList.contains('vs-masse')); if (!e.detail.da && body.classList.contains('vs-masse') && !e.detail.teil) masse(false); });

  const gewaehlt = () => (V() && V().ready && V().selection ? V().selection() : []);
  async function hochladen(f) {
    if (f.vibeId) return f.vibeId;
    const name = /^image\.\w+$/.test(f.name) ? 'Bild-' + new Date().toTimeString().slice(0, 8).replace(/:/g, '') + f.name.slice(5) : f.name;
    const r = await fetch('/p/' + pid + '/upload?name=' + encodeURIComponent(name), { method: 'POST', headers: { 'X-Project-Token': (document.querySelector('meta[name="project-token"]') || {}).content || '' }, body: f });
    const d = await VibeJson(r); if (!r.ok) throw Error(d.error || ('Hochladen: Fehler ' + r.status));
    f.vibeId = d.id; return d.id;
  }
  // one field for every place (under the view, for a part, in the plan): words, 📎, 🎤. senden(text, ids) may throw: the words stay
  function composer({ platz, senden, leerOk, merk }) {
    const box = el('div', 'vs-komp'), form = el('form', 'vs-feld'), chips = el('div', 'vs-chips'), feld = el('textarea', 'vs-text'), dateien = [], pick = el('input');
    feld.rows = 1; feld.maxLength = 20000; feld.placeholder = platz; feld.setAttribute('aria-label', platz);
    pick.type = 'file'; pick.multiple = true; pick.hidden = true;
    const mic = el('button', 'vs-mic', '🎤'), los = knopf('vs-los', 'los', '', () => {}, 'Senden'); los.type = 'submit';
    form.append(knopf('vs-clip', 'clip', '', () => pick.click(), 'Bild oder Datei dazu'), feld, mic, los, pick);
    box.append(chips, form);
    const hoch = () => { feld.style.height = 'auto'; feld.style.height = Math.min(feld.scrollHeight + 2, 132) + 'px'; };
    const mal = () => chips.replaceChildren(...dateien.map((f, i) => { const c = el('span', 'vs-chip'), x = knopf('', 'zu', '', () => { dateien.splice(i, 1); mal(); }, 'Weg'); c.append(el('span', '', (/^image\//.test(f.type) ? '🖼 ' : '📎 ') + f.name), x); return c; }));
    const dazu = liste => { for (const f of liste) { if (dateien.length >= 6) { T().toast('📎 Höchstens 6 Dateien'); break; } dateien.push(f); } mal(); };
    feld.addEventListener('input', hoch); const vergiss = merk ? window.VibeEntwurf(feld, pid + ':' + merk) : () => {};
    pick.onchange = () => { dazu([...pick.files]); pick.value = ''; };
    feld.addEventListener('paste', e => { const f = [...((e.clipboardData && e.clipboardData.files) || [])]; if (f.length) { e.preventDefault(); dazu(f); } });
    box.addEventListener('dragover', e => { if ([...e.dataTransfer.types].includes('Files')) e.preventDefault(); });
    box.addEventListener('drop', e => { const f = [...e.dataTransfer.files]; if (f.length) { e.preventDefault(); e.stopPropagation(); dazu(f); } });
    feld.addEventListener('keydown', e => { if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && matchMedia('(pointer:fine)').matches) { e.preventDefault(); form.requestSubmit(); } });
    form.addEventListener('submit', async e => {
      e.preventDefault(); if (los.disabled) return;
      const text = feld.value.trim(); if (!text && !dateien.length && !(leerOk && leerOk())) { feld.focus(); return; }
      los.disabled = true;
      try {
        const ids = []; for (const f of dateien) ids.push(await hochladen(f));
        await senden(text, ids);
        feld.value = ''; vergiss(); dateien.length = 0; mal(); hoch(); feld.blur();
      } catch (err) { T().toast('⚠️ ' + err.message, 5000); }
      los.disabled = false;
    });
    if (T()) T().mic(mic, feld); else mic.remove();
    mic.className = 'vs-mic'; mic.type = 'button';
    return { box, feld, los, form };
  }
  async function anAgent(text, ids) {
    if (window.VibeStift && VibeStift.da()) { const r = await VibeStift.senden(text, ids); if (r) neueFassung(r); return; }          // (what the user has circled goes with it)
    if (!project().head && !project().revision && window.VibePlan) { await VibePlan.wunsch(text, ids); geh('plan'); return; }          // (no model yet: the wish shapes the plan)
    if (text && !ids.length && window.VibeGriffe) {          // ("mach die Schrift blau", "10 mm nach rechts": done at once. What needs drawing goes to the agent)
      const w = T().toast('Moment …', 60000); let r = null; try { r = await T().call('handgriff/sagen', { text, teile: gewaehlt() }); } catch { /* then the agent */ } w.remove(); if (r && r.revision) { neueFassung(r); return; }
    }
    await T().call('edit/frage', { text: text || 'Nimm auf, was der Anhang zeigt.', teile: gewaehlt(), dateien: ids }); T().toast('Der Agent baut es ein');
  }
  const haupt = composer({ platz: 'Was soll anders werden?', senden: anAgent, merk: 'modell' }), feld = haupt.feld;
  unten.append(wahl, haupt.box, zeile);

  // ✨ in the parts list: words, pictures and files for just this part. Phone: the field under the view; wider: the same field in a dialog
  function wunsch() {
    const ids = gewaehlt(); if (!ids.length) return;
    if (PH.matches) { if (body.classList.contains('components-open')) $('mobile-tree').click(); auswahl(); feld.focus(); return; }
    const b = blatt((ids.length === 1 ? V().label(ids[0]) : ids.length + ' Teile')), alle = (window.BOARD || {}).parts || {}, p = ids.length === 1 && (Array.isArray(alle) ? alle.find(x => x.id === ids[0]) : alle[ids[0]]), f = (p && p.manufacturing) || {};
    const stand = p ? [f.material || p.material, f.process].filter(Boolean).join(' · ') : ids.map(i => V().label(i)).join(', ');
    if (stand) b.leib.append(el('p', 'vs-stand', stand));
    const k = composer({ platz: 'z. B. breiter und aus Messing', senden: async (t, d) => { await anAgent(t, d); b.zu(); } });
    b.leib.append(k.box); k.feld.focus();
  }

  // what the agent asks: open ones first, then what it assumed meanwhile and the user can still put right
  const frage = el('section', 'vs-frage'), weg = new Set(); frage.hidden = true; unten.prepend(frage); let offen = [];
  async function fragen() { try { const d = await (await fetch('/p/' + pid + '/questions', { cache: 'no-store' })).json(); offen = (d.questions || []).filter(q => q.answer == null && q.value == null && !weg.has(q.id)).sort((a, b) => !!a.assumed - !!b.assumed); fragMal(); } catch { /* the next look */ } }
  async function antworte(q, was) {
    const zahl = q.kind === 'number' || !q.kind, r = await fetch('/p/' + pid + '/answer', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': (document.querySelector('meta[name="project-token"]') || {}).content || '' }, body: JSON.stringify(zahl ? { id: q.id, revision: q.revision, ...was } : { id: q.id, revision: q.revision, answer: was }) }), d = await VibeJson(r);
    if (!r.ok) { VibeTools.toast('⚠️ ' + (d.error || 'Das ging nicht.'), 6000); return false; } VibeTools.toast('Danke, weitergegeben'); offen = offen.filter(x => x.id !== q.id); fragMal(); if (window.BoardApprovals) BoardApprovals.reload(); return true;
  }
  function fragMal() {
    const q = offen[0]; frage.hidden = !q; frage.replaceChildren(); if (!q) return; const k = el('div', 'vs-fk'), t = el('span'), a = el('div', 'vs-fa'), an = q.assumed && q.assumed.display;
    t.append(el('b', '', q.title), el('small', '', [q.instructions, an ? 'Angenommen: ' + an : ''].filter(Boolean).join(' · '))); k.append(sym('circle-help'), t); if (offen.length > 1) k.append(el('small', 'vs-fz', '1 von ' + offen.length)); k.append(knopf('vs-ibtn', 'zu', '', () => { weg.add(q.id); offen = offen.filter(x => x !== q); fragMal(); }, 'Später'));
    const w = (name, was, haupt) => { const b = knopf('vs-fw' + (haupt ? ' haupt' : ''), '', name, async () => { a.querySelectorAll('button').forEach(x => { x.disabled = true; }); if (!await antworte(q, was)) fragMal(); }); a.append(b); };
    if (q.kind === 'choice') (q.options || []).forEach(o => w(o === an ? o + ', passt' : o, { choice: o }, o === an)); else if (q.kind === 'yesno') { w('Ja', { yes: true }, an === 'Ja'); w('Nein', { yes: false }, an === 'Nein'); }
    else a.append(knopf('vs-fw haupt', '', 'Antworten', () => { const b = blatt(q.title); if (q.instructions) b.leib.append(el('p', 'vs-stand', q.instructions)); if (window.BoardQuestions && BoardQuestions.form) b.leib.append(BoardQuestions.form(q, '/p/' + pid + '/', body2 => fetch('/p/' + pid + '/answer', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': (document.querySelector('meta[name="project-token"]') || {}).content || '' }, body: JSON.stringify(body2) }).then(async r => { const d = await VibeJson(r); if (!r.ok) throw Error(d.error || 'Das ging nicht.'); b.zu(); fragen(); }))); }));
    frage.append(k, a);
  }
  fragen(); document.addEventListener('visibilitychange', () => { if (!document.hidden) fragen(); }); document.addEventListener('measurement-saved', () => setTimeout(fragen, 400)); setInterval(() => { if (!document.hidden) fragen(); }, 60000);

  // whole parts in the hand (vibe-griffe.js, werkstatt_handgriff.py): one version of the model each time, and what was picked stays picked
  let griffe = null; const GEWAEHLT = 'vibe-gewaehlt-' + pid;
  function neueFassung(d) { T().toast(d.satz || d.message, 3500); try { sessionStorage.setItem(GEWAEHLT, JSON.stringify({ t: Date.now(), ids: d.teile || [] })); } catch { /* then the user picks it again */ } setTimeout(() => (window.VibeReload ? window.VibeReload() : location.reload()), 150); }
  async function handgriff(ids, tun) { try { neueFassung(await T().call('handgriff', { rev: project().revision || project().head, teile: ids, tun: tun.map(({ spule, ...s }) => s) })); } catch (e) { T().toast(e.message, 6000); } }
  { let w = null; try { w = JSON.parse(sessionStorage.getItem(GEWAEHLT) || 'null'); sessionStorage.removeItem(GEWAEHLT); } catch { /* none kept */ } if (w && Date.now() - w.t < 60000 && w.ids.length) { let n = 0; const los = () => { if (V() && V().ready && w.ids.every(i => V().has(i))) V().choose(w.ids); else if (++n < 60) setTimeout(los, 250); }; los(); } }
  let gezeigt = null;
  function auswahl() {
    const ids = gewaehlt(), key = ids.join('|'); if (key === gezeigt) return; gezeigt = key;
    if (PH.matches && ids.length && body.classList.contains('components-open')) $('mobile-tree').click();
    feld.placeholder = ids.length ? 'Was soll hier passieren?' : 'Was soll anders werden?';
    wahl.hidden = !ids.length;
    if (!ids.length) { body.classList.remove('vs-info'); wahl.replaceChildren(); }
    else {
      const info = knopf('vs-ibtn', 'info', 'Info', () => { body.classList.toggle('vs-info'); info.setAttribute('aria-pressed', String(body.classList.contains('vs-info'))); if (V()) V().redraw(); });
      info.setAttribute('aria-pressed', String(body.classList.contains('vs-info')));
      wahl.replaceChildren(el('span', 'vs-ziel', '🎯 ' + (ids.length === 1 ? V().label(ids[0]) : ids.length + ' Teile')), info, knopf('vs-ibtn', 'zu', '', () => V().select(null), 'Auswahl aufheben'));
    }
    if (griffe) { griffe.remove(); griffe = null; } if (ids.length && window.VibeGriffe) { griffe = window.VibeGriffe.zeile({ tun: s => handgriff(ids, s), stand: () => T().call('handgriff?' + ids.map(i => 'teil=' + encodeURIComponent(i)).join('&')) }); griffe.classList.add('vs-griffe'); wahl.after(griffe); }
    if (body.classList.contains('vs-masse') && window.VibeRegler) VibeRegler.zeigen(ids.length === 1 ? ids[0] : null);
  }
  function zustand() {
    if ((window.VibeEdit && VibeEdit.state().on || window.VibeBewegung && VibeBewegung.state().on) && window.VibeStift && VibeStift.zustand().an) VibeStift.an(false);
    const f = !!(window.VibeEdit && VibeEdit.state().on), b = !!(window.VibeBewegung && VibeBewegung.state().on);
    if (body.classList.contains('vs-form') !== f) body.classList.toggle('vs-form', f);
    werk.form.setAttribute('aria-pressed', String(f)); werk.bewegen.setAttribute('aria-pressed', String(b));
    werk.bewegen.hidden = !view.querySelector('.vb-fab');
    werk.teile.setAttribute('aria-pressed', String(body.classList.contains('components-open')));
    auswahl(); leer();
  }
  function platz() {          // phone: tools and field between the view and the tab bar, in the page's flow; wider: #vibe-dock floats in the view as before
    const ph = PH.matches, pagent = $('pagent');
    if (ph) { if (unten.parentNode !== body) pagent.before(unten); if (vdock.parentNode !== unten) unten.insertBefore(vdock, haupt.box); }
    else { unten.remove(); if (vdock.parentNode !== view) view.append(vdock); }
    if (!ph) body.classList.remove('vs-info');
    breite(); marken();
  }
  PH.addEventListener('change', platz);
  addEventListener('resize', breite);
  if (window.ResizeObserver && $('side')) new ResizeObserver(breite).observe($('side'));

  // ---------------- no model yet: what to do now, instead of an empty view
  //      While the first one is being made: only that, in one place (boxes floating there looked out of place)
  let leerBox = null, lauf = null, skizze = null;
  document.addEventListener('vibe-lauf', e => { lauf = e.detail.pending || (e.detail.queued ? {} : null); leer(); }); setInterval(() => { if (lauf && leerBox && !document.hidden) leer(); }, 1000);
  function leer() {
    const nichts = !!(V() && V().ready && !project().head && !project().revision && !(V().parts || []).length); body.classList.toggle('vs-nichts', nichts);
    if (!nichts) { if (leerBox) { leerBox.remove(); leerBox = null; } if (skizze) { skizze.weg(); skizze = null; } return; }
    if (cur && skizze) { skizze.weg(); skizze.remove(); skizze = null; } if (!cur && window.VibeSkizze && (!skizze || !skizze.lebt())) skizze = window.VibeSkizze.feld(pid, d => body.classList.toggle('vs-skizziert', !!(d && d.zahl)));
    const art = lauf ? 'baut' : 'leer', p = (lauf && lauf.progress) || {};
    if (!leerBox || leerBox.dataset.art !== art) {
      if (leerBox) leerBox.remove(); leerBox = el('div', 'vs-leer ' + art); leerBox.dataset.art = art;
      if (lauf) leerBox.append(sym('loader-circle'), el('b', '', 'Modell entsteht'), el('small', 'vs-lz'), el('p', 'vs-lt'), project().einfach ? '' : knopf('vs-gross leise', 'message-circle', 'Zuschauen', chat));
      else leerBox.append(sym('box'), el('b', '', 'Noch kein Modell'), knopf('vs-gross', '', 'Zum Plan', () => geh('plan')));
      view.append(leerBox); if (skizze) skizze.nochmal();
    }
    if (skizze && skizze.parentNode !== leerBox) leerBox.prepend(skizze);          // (only while the user looks here: the plan's page has one of its own)
    if (lauf) { const s = (k, t) => { const n = leerBox.querySelector(k); if (n.textContent !== t) n.textContent = t; }; const sek = p.started ? Math.max(0, Math.floor(Date.now() / 1000 - p.started)) : 0, m = sek < 120 ? 0 : Math.floor(sek / 60); s('.vs-lz', project().einfach ? (sek ? sek + ' s' : 'Fängt an') : (p.phase && window.TurnProgress ? TurnProgress.label(lauf) : 'Fängt an') + (m > 0 ? ' · ' + (m < 60 ? m + ' min' : Math.floor(m / 60) + ' h ' + m % 60 + ' min') : '')); s('.vs-lt', String(p.status || '').split(/(?<=[.!?])\s/)[0]); }
  }

  // ---------------- a long order in the chat (building a plan writes one of a whole page): its beginning, and a tap for the rest
  { const l = $('chl'), auf = new Set(); if (l) {
    const falte = () => l.querySelectorAll('.cm2.me').forEach(m => { const d = m.querySelector(':scope>div'); if (!d || m.querySelector('.vs-mehr')) return; const k = d.textContent.slice(0, 90); if (auf.has(k) || d.scrollHeight < 330) return; m.classList.add('vs-lang'); m.append(knopf('vs-mehr', '', 'Ganz zeigen', () => { auf.add(k); m.classList.remove('vs-lang'); m.querySelector('.vs-mehr').remove(); })); });
    new MutationObserver(falte).observe(l, { childList: true, subtree: true }); if (window.ResizeObserver) new ResizeObserver(falte).observe(l); falte();
  } }

  // ---------------- the project's name is never cut off: one line, or two smaller ones
  const messer = document.createElement('canvas').getContext('2d');
  function name() {
    const n = document.querySelector('.bar h1 .ptitle-name'), h = n && n.closest('h1'); if (!n || !PH.matches) return;
    messer.font = "800 16px 'Gabarito', system-ui, sans-serif"; n.classList.remove('eng'); n.classList.toggle('lang', messer.measureText(n.textContent).width > h.clientWidth - 2);
    if (n.classList.contains('lang') && n.scrollHeight > n.clientHeight + 2) n.classList.add('eng');
  }
  { const h = document.querySelector('.bar h1'); if (h) { new MutationObserver(name).observe(h, { childList: true, characterData: true, subtree: true }); if (window.ResizeObserver) new ResizeObserver(name).observe(h); if (document.fonts) document.fonts.ready.then(name); name(); } }

  // ---------------- a workspace other than the model on the phone: one way back
  const zurueck = knopf('vs-zurueck', 'zurueck', 'Modell', modell); view.append(zurueck);

  window.VibeSchale = {
    station(name, s) { ST[name] = s; if (!cur && warte === name) { warte = ''; geh(name); } },
    geh: n => (n === 'modell' ? modell() : n === 'chat' ? chat() : geh(n)), jetzt: () => cur || 'modell', blatt, schicht, el, knopf, sym, hochladen, composer, masse, wunsch, anAgent, neueFassung, pid,
    zahl(s, n) { document.querySelectorAll('[data-vst="' + s + '"] i').forEach(i => { i.textContent = n || ''; i.className = n ? 'on' : ''; }); }
  };
  let warte = (location.hash.match(/vibe=(\w+)/) || [])[1] || '';
  body.dataset.vs = 'modell';
  platz(); zustand();
  function bereit() { V().onFrame(auswahl); zustand(); if (warte === 'chat') { warte = ''; chat(); } if (cur) V().pause(true); }          // (chat: the way from the word on the phone to the answer)
  if (V() && V().ready) bereit(); else document.addEventListener('board-viewer-ready', bereit, { once: true });
  setInterval(zustand, 400);
})();

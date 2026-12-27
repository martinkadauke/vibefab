// vibe-staende.js — the model's versions, where the model is. Every change creates a new version, and there is an undo button.
//   at the model: undo, redo, and the version it shows; a tap on that opens every version with its picture, its date and what was changed
//   a tap on a version shows it in place; one button takes it back, as a new version: nothing is ever lost
// The versions themselves are the CAD history of cad_history.py; review8.js swaps the model without loading the page anew (BoardViewer.stand).
(() => {
  'use strict';
  const S = window.VibeSchale, view = document.getElementById('view'); if (!S || !view) return;
  const { el, knopf } = S, V = () => window.BoardViewer, T = () => window.VibeTools, nun = () => (V() && V().stand ? V().stand.nun() : {});
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-staende.css'; document.head.append(css);
  const wann = t => new Date(t * 1000).toLocaleString('de-DE', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  const wer = a => (/claude|codex|agent|console|cad exporter/i.test(a || '') ? 'Claude' : 'Du');
  const satz = m => { const t = String(m || '').replace(/\s*\((?:\S+\s)?Regler\)\s*$/, '').replace(/^Undo · /, 'Rückgängig: ').replace(/^Redo · /, 'Wiederholt: ').trim(); return t || 'Änderung'; };
  const reihe = () => (nun().history || []).slice().sort((a, b) => a.id - b.id), nr = id => 'v' + (reihe().findIndex(r => r.id === id) + 1);

  const box = el('div', 'vn'), zur = knopf('', 'undo-2', '', () => geh('undo'), 'Rückgängig'), vor = knopf('', 'redo-2', '', () => geh('redo'), 'Wiederholen'), ver = knopf('vn-v', 'history', 'v1', () => liste(), 'Versionen'), alt = el('div', 'vn-alt');
  box.setAttribute('role', 'group'); box.setAttribute('aria-label', 'Versionen'); box.append(zur, vor, ver); box.hidden = alt.hidden = true; view.append(box, alt); let laeuft = false;
  function mal() {
    const p = nun(), da = !!p.head, frueher = da && p.revision !== p.head, n = p.navigation || {}; box.hidden = !da || frueher; alt.hidden = !frueher; if (!da) return;
    zur.disabled = laeuft || !n.undo || reihe().length < 2; vor.disabled = laeuft || !n.redo; vor.hidden = !n.redo; zur.title = n.undo ? 'Rückgängig: ' + satz(n.undo.label) : 'Rückgängig'; ver.querySelector('span').textContent = nr(p.head);
    if (frueher) { const r = reihe().find(x => x.id === p.revision) || {}, t = el('span'); t.append(el('b', '', nr(p.revision)), el('small', '', r.created ? wann(r.created) : '')); alt.replaceChildren(t, knopf('vn-k', '', 'Zurückholen', () => zurueck(p.revision)), knopf('vn-k', 'x', '', () => zeig(p.head, true), 'Zur neuesten Version')); }
  }
  async function zeig(id, live) { try { await V().stand.zeig(id, live); } catch (e) { T().toast('⚠️ ' + e.message, 5000); } mal(); }
  async function geh(richtung) {
    if (laeuft) return; laeuft = true; mal(); const n = nun().navigation || {}, was = n[richtung];
    try { await V().stand.geh(richtung); if (was) T().toast((richtung === 'undo' ? 'Zurückgenommen: ' : 'Wieder da: ') + satz(was.label), 3500); } catch (e) { T().toast('⚠️ ' + e.message, 5000); }
    laeuft = false; mal(); if (window.VibeRegler) VibeRegler.neu();
  }
  async function zurueck(id) {
    const p = nun();
    try {
      const r = await fetch('/p/' + S.pid + '/history/change', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': (document.querySelector('meta[name="project-token"]') || {}).content || '' }, body: JSON.stringify({ base: p.head, restore: id, message: 'Zurück zu ' + nr(id) }) }), d = await VibeJson(r);
      if (!r.ok) throw Error(d.error || 'Das ging nicht.'); const war = nr(id); await zeig(d.revision, true); T().toast(war + ' ist wieder da, als ' + nr(d.revision));
    } catch (e) { T().toast('⚠️ ' + e.message, 5000); }
  }
  function liste() {
    const b = S.blatt('Versionen'), p = nun(), alle = reihe().reverse(), warten = []; let offen = true;
    alle.forEach(r => {
      const z = el('button', 'vn-z' + (r.id === p.revision ? ' an' : '')), i = el('img', 'bk frei'), t = el('span'); z.type = 'button'; i.alt = ''; i.dataset.src = '/p/' + S.pid + '/preview?rev=' + r.id; warten.push(i);
      t.append(el('b', '', satz(r.message)), el('small', '', [nr(r.id), wann(r.created), wer(r.actor), r.id === p.head ? 'aktuell' : ''].filter(Boolean).join(' · '))); const f = el('i', 'vn-bild'); f.append(i); z.append(f, t, window.VibeIcons.bild('chevron-right')); z.onclick = () => { offen = false; b.zu(); zeig(r.id, r.id === p.head); }; b.leib.append(z);
    });
    if (!alle.length) b.leib.append(el('p', 'vs-stand', 'Noch keine Version.'));
    (async () => { for (const i of warten) { if (!offen || !b.leib.isConnected) return; await new Promise(ok => { i.onload = () => { i.classList.add('da'); ok(); }; i.onerror = ok; i.src = i.dataset.src; }); } })();          // (one after the other: a picture that was never made costs the server a few seconds)
  }
  window.VibeStaende = { liste, geh, mal, nr: () => nr(nun().head) };
  document.addEventListener('vibe-stand', mal); if (V() && V().ready) mal(); else document.addEventListener('board-viewer-ready', () => setTimeout(mal, 0), { once: true });
})();

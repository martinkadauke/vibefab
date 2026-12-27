// vibe-rund.js — a part milled all round, on the 4th axis (milling in 3 and 4 axes). One sheet: how the bar sits in the chuck, which bar it takes, how long, and the order for the mill.
// VibeRund.auf({ teil, name }). The computation is the server's (werkstatt_rund.py, cam_rund.py); nothing moves by it.
(() => {
  'use strict';
  const S = window.VibeSchale; if (!S) return;
  const { el, knopf } = S, T = () => S.tools || window.VibeTools, pid = S.pid, enc = encodeURIComponent;
  const komma = (x, n = 1) => String(+(+x).toFixed(n)).replace('.', ','), dauer = m => { m = Math.round(m); return m >= 60 ? Math.floor(m / 60) + ' h' + (m % 60 ? ' ' + m % 60 + ' min' : '') : m + ' min'; }, uhr = s => Math.floor(s / 60) + ':' + String(Math.max(0, Math.round(s)) % 60).padStart(2, '0');
  const ERNST = { stopp: 'ban', warnung: 'triangle-alert', hinweis: 'info' };
  function auf({ teil, name }) {
    let d = null, tot = false, wecker = 0, stumm = false;
    const b = S.blatt('Rundum fräsen', () => { tot = true; clearTimeout(wecker); }), bild = el('div', 'rdm-bild'), leib = el('div', 'rdm-leib'), fuss = el('div', 'rdm-fuss');
    b.box.classList.add('sl', 'fpl-blatt', 'rdm'); b.leib.append(bild, leib, fuss);
    const laeuft = () => { const r = d && d.job && d.job.rechnet; return r && r.z === 'laeuft' ? r : null; }, erg = () => d && d.ergebnis;
    const warte = () => { clearTimeout(wecker); if (!tot) wecker = setTimeout(hol, 1500); };
    async function hol() {
      try { const x = await T().call('rund?teil=' + enc(teil)); if (tot) return; d = x; male(); const g = d.job.gibt, r = d.job.rechnet; if (laeuft() || (g && g.z === 'laeuft')) warte(); else if (!d.grund && !d.frage && !erg() && !(r && r.z === 'fehler')) await rechne('schau'); }
      catch (e) { if (!tot) { leib.replaceChildren(el('p', 'sl-warte', e.message)); if (laeuft()) warte(); } }
    }
    async function rechne(art) { try { d.job = await T().call('rund/rechnen', { teil, art }); male(); warte(); } catch (e) { T().toast(e.message, 7000); male(); } }
    async function aendere(edits, art) { if (stumm) return false; stumm = true; try { d = await T().call('rund/aendern', { teil, edits }); male(); if (!erg() || art === 'voll' && !erg().geprueft) await rechne(art || 'schau'); return true; } catch (e) { T().toast(e.message, 7000); male(); return false; } finally { stumm = false; } }
    async function gib(z) { if (z) z.disabled = true; try { d.job = await T().call('rund/abgeben', { teil }); male(); warte(); } catch (x_) { T().toast(x_.message, 7000); if (z) z.disabled = false; } }
    function miss() {          // nothing touches off a bar on the 4th axis: only the user knows how thick it is, and thicker than planned breaks the bit
      const e = erg(), f = S.blatt('Miss Deine Stange'), q = el('input'), l = el('label'), m = el('div', 'fpl-mass'), los = async () => { const v = q.value.trim(); if (!v) { q.focus(); return; } q.blur(); f.zu(); if (await aendere([{ was: 'b', zahl: v }], 'voll') && erg() && erg().passt && erg().ok && erg().geprueft) gib(); };
      f.box.classList.add('sl', 'fpl-blatt', 'rdm'); f.leib.classList.add('rdm-miss'); q.type = 'text'; q.inputMode = 'decimal'; q.placeholder = komma(e.kantel.b, 1); q.onkeydown = x => { if (x.key === 'Enter') los(); }; l.append(el('span', '', (e.kantel.rund ? 'Durchmesser' : 'Dicke') + ' in mm'), q); m.append(l);
      f.leib.append(el('p', '', 'An der dicksten Stelle. Geplant sind ' + (e.kantel.rund ? 'Ø ' + komma(e.kantel.b, 1) : komma(e.kantel.b, 1) + ' × ' + komma(e.kantel.b, 1)) + ' mm.'), m, knopf('sl-los', '', 'Weiter', los)); setTimeout(() => q.focus(), 60);
    }
    async function geh(n) { try { d = await T().call('rund/zurueck', { teil, n }); male(); if (!erg()) await rechne('schau'); } catch (e) { T().toast(e.message, 7000); } }
    const seg = (l, jetzt, fn, n) => { const s = el('div', 'sl-seg'); s.setAttribute('role', 'group'); s.setAttribute('aria-label', n); l.forEach(([v, t]) => { const k = el('button'); k.type = 'button'; k.append(el('span', '', t)); k.setAttribute('aria-pressed', String(v === jetzt)); k.onclick = () => { if (v !== jetzt) fn(v); }; s.append(k); }); return s; };
    const zeile = (n, x) => { const z = el('div', 'sl-z'); z.append(el('span', '', n), x); return z; };
    function fortschritt(r) { const k = el('div', 'fpl-prueft'), g = el('span', 'fpl-balken'), v = el('i'); v.style.width = Math.round(Math.max(.03, Math.min(1, r.anteil || 0)) * 100) + '%'; g.append(v); k.setAttribute('role', 'status'); k.append(el('b', '', r.schritt || 'Rechnet'), el('small', '', uhr(r.seit || 0) + (r.etwa > r.seit ? ' von etwa ' + uhr(r.etwa) : '')), g); return k; }
    function male() {
      if (tot || !d) return; const e = erg(), r = laeuft(), g = d.job && d.job.gibt, k = (d.plan.kantel || {}), aktiv = document.activeElement; if (aktiv && b.box.contains(aktiv) && aktiv.tagName === 'INPUT' && !r) return;          // (the user is typing: nothing is torn from under the finger)
      leib.replaceChildren(); fuss.replaceChildren(); if (d.grund) { leib.append(el('p', 'sl-warte', d.grund)); return; } if (d.frage) { leib.append(el('p', 'sl-warte', d.frage.text)); return; }
      if (e && bild.dataset.h !== e.h) { bild.dataset.h = e.h; const i = el('img'); i.alt = 'So sitzt die Stange im Futter'; i.src = '/p/' + pid + '/vibe/rund/bild?teil=' + enc(teil) + '&h=' + e.h; bild.replaceChildren(i); } bild.classList.toggle('alt', !e); if (!e && !bild.firstChild) bild.append(S.sym('rotate-3d'));
      const i = d.versionen.findIndex(v => v.n === d.n), kopf = el('div', 'rdm-kopf'), vor = knopf('', 'undo-2', '', () => geh(d.versionen[i - 1].n), 'Rückgängig'), nach = knopf('', 'redo-2', '', () => geh(d.versionen[i + 1].n), 'Wiederholen'); vor.disabled = i <= 0; nach.disabled = i >= d.versionen.length - 1;
      const x = el('div'); x.append(el('b', '', name || d.teil.name), el('small', '', e ? (d.stange ? 'Aus Deinem Bestand: ' + d.stange.name + ', ' : '') + (e.kantel.rund ? 'Rundstange Ø ' + komma(e.kantel.b, 1) : 'Vierkant ' + komma(e.kantel.b, 1) + ' × ' + komma(e.kantel.b, 1)) + ' mm, mindestens ' + komma(e.kantel.l, 0) + ' mm lang' : d.stange ? 'Aus Deinem Bestand: ' + d.stange.name : d.teil.material)); kopf.append(x, vor, nach); leib.append(kopf);
      const j = d.job && d.job.rechnet; if (j && j.z === 'fehler') { const f = el('div', 'fpl-fund stopp'); f.append(S.sym('ban'), el('span', '', j.fehler)); leib.append(f); }
      (e ? e.funde : []).forEach(f => { const z = el('div', 'fpl-fund ' + f.stufe); z.append(S.sym(ERNST[f.stufe] || 'info'), el('span', '', f.text)); const w = (f.wege || [])[0]; if (w) z.append(knopf('fpl-tun', '', w.text, () => aendere(w.edits))); else if (f.kenn === 'kommt_nicht_hin' && S.anAgent) z.append(knopf('fpl-tun', '', 'Form anpassen', async x => { const k = x.currentTarget; k.disabled = true; try { await S.anAgent('Ändere „' + (name || d.teil.name) + '“ so, dass meine vorhandenen Fräser überall hinkommen. Der Charakter soll bleiben.', []); b.zu(); S.geh('chat'); } catch (q) { T().toast(q.message, 7000); k.disabled = false; } })); leib.append(z); });
      if (e) { const l = el('div', 'rdm-schritte'); e.dateien.forEach((q, n) => { const z = el('div'), m = el('span'); m.append(el('b', '', q.titel.replace(/^Rundum /, '').replace(/^./, c => c.toUpperCase())), el('small', '', dauer(q.minuten))); z.append(el('i', '', String(n + 1)), m); l.append(z); }); leib.append(l); }
      const rund = k.form ? k.form === 'rund' : d.stange ? d.stange.form === 'rund' : !!(e && e.kantel.rund), mass = el('div', 'fpl-mass'), feld = (was, n) => { const f = el('label'), q = el('input'); q.type = 'text'; q.inputMode = 'decimal'; const da = was === 'b' ? d.gemessen && d.gemessen.b : k[was]; q.value = da ? komma(da, 1) : ''; q.placeholder = d.stange ? komma(d.stange[was], 1) : e ? komma(was === 'l' ? e.kantel.l : e.kantel.b, 1) : ''; q.onchange = () => { q.blur(); if (q.value.trim()) aendere([{ was, zahl: q.value.trim() }]); }; f.append(el('span', '', n), q); return f; };
      leib.append(zeile('Stange', seg([['eckig', 'Vierkant'], ['rund', 'Rund']], rund ? 'rund' : 'eckig', v => aendere([{ was: 'form', text: v }]), 'Form der Stange')));
      mass.append(feld('b', rund ? 'Durchmesser' : 'Dicke'), feld('l', 'Länge')); leib.append(mass);
      const gl = e && e.glatt; if (gl) leib.append(zeile('Oberfläche', seg([...(gl.length > 2 ? [[gl[0], 'Grob']] : []), [gl[gl.length - 2], 'Normal'], [gl[gl.length - 1], 'Fein']], d.plan.glatt || gl[gl.length - 2], v => aendere([{ was: 'glatt', zahl: v }]), 'Abstand der Zeilen')));
      if (e) leib.append(knopf('sl-neben', 'arrow-left-right', 'Anderes Ende ins Futter', () => aendere([{ was: 'andersrum', zahl: e.lage.andersrum ? 0 : 1 }])));
      if (r) { fuss.append(fortschritt(r)); return; } if (g && g.z === 'laeuft') { fuss.append(fortschritt({ schritt: 'Wird zum Auftrag', seit: 0, anteil: .5 })); return; }
      if (g && g.z === 'fehler' && !d.gesagt) { d.gesagt = true; T().toast(g.fehler, 9000); }
      if (e && e.mappe) { fuss.append(knopf('sl-los', 'fraese', 'Auftrag öffnen', () => { location.href = '/werkstatt#mill=' + enc('#/job?mappe=' + enc(e.mappe)); })); return; }
      if (e && e.ok && e.geprueft) { const ok = el('div', 'fpl-ok'); ok.append(S.sym('circle-check'), el('b', '', 'Geprüft'), el('small', '', dauer(e.minuten))); const z = knopf('sl-los', 'fraese', 'An die Fräse', () => e.passt ? gib(z) : miss()); fuss.append(ok, z); return; }
      if (j && j.z === 'fehler') { fuss.append(knopf('sl-los', '', 'Nochmal', () => rechne(j.art))); return; }
      const p = knopf('sl-los', '', e && e.geprueft ? 'Geprüft, geht so nicht' : 'Prüfen', () => rechne('voll')); p.disabled = !e || e.geprueft; fuss.append(p);
    }
    leib.append(el('p', 'sl-warte', 'Einen Moment …')); hol(); return b;
  }
  window.VibeRund = { auf };
})();

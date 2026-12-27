// vibe-plan.js: 🧭 the plan on the project page (werkstatt_plan.py makes it).
// One page to read, tap and change: what it is, how it works, what it consists of and how each part is made, the decisions with their alternatives, open questions, risks, steps, cost. Tapping an alternative, an answer or another way for a part collects the change at the bottom; one press thinks the plan through again with all of them. 📐 hands it to the agent, which draws the model.
(() => {
  'use strict';
  const S = window.VibeSchale; if (!S) return;
  const { el, knopf } = S, T = () => window.VibeTools;
  const WEG = { druck: ['🖨', 'Drucken'], fraesen: ['🪚', 'Fräsen'], laser: ['✨', 'Lasern'], platine: ['🟩', 'Platine'], kaufen: ['🛒', 'Kaufen'], hand: ['🧰', 'Von Hand'], cad: ['📐', 'Modell'], probe: ['🧪', 'Probe'] };
  const URTEIL = { gut: ['✅', 'Geht.'], haken: ['⚠️', 'Geht, mit Haken.'], nein: ['⛔', 'So nicht.'] };
  const wege = ['druck', 'fraesen', 'laser', 'platine', 'kaufen', 'hand'];
  let host = null, d = null, uhr = 0, gemalt = '', komp = null, schau = null, lief = null, skizze = null;
  const aend = new Map(), offen = new Set();
  // every tap is saved at once, even if the user leaves the page quickly: to the server, and until that has answered also locally
  const KEY = 'vibePlan:' + S.pid; let zu = {}, sende = 0; try { zu = JSON.parse(localStorage[KEY] || '{}'); } catch { /* nothing waiting */ }
  const sichere = () => { try { if (Object.keys(zu).length) localStorage[KEY] = JSON.stringify(zu); else localStorage.removeItem(KEY); } catch { /* the server has it in a moment */ } };
  async function schick() {
    clearTimeout(sende); const was = { ...zu }; if (!Object.keys(was).length) return;
    try {
      const r = await fetch('/p/' + S.pid + '/vibe/plan/auswahl', { method: 'POST', keepalive: true, headers: { 'Content-Type': 'application/json', 'X-Project-Token': (document.querySelector('meta[name="project-token"]') || {}).content || '' }, body: JSON.stringify({ setze: was }) });
      if (!r.ok) throw Error(r.status); for (const k in was) if (zu[k] === was[k]) delete zu[k]; sichere();
    } catch { sende = setTimeout(schick, 4000); }
  }
  addEventListener('pagehide', schick); document.addEventListener('visibilitychange', () => { if (document.hidden) schick(); });
  function abgleich() {          // what the server has, and on top what has not reached it yet
    const neu = new Map(Object.entries(d.auswahl || {})), a = document.activeElement; for (const [k, v] of Object.entries(zu)) if (v) neu.set(k, v); else neu.delete(k);
    if ((neu.size === aend.size && [...neu].every(([k, v]) => aend.get(k) === v)) || (host && host.contains(a) && /INPUT|TEXTAREA/.test(a.tagName))) return;
    aend.clear(); neu.forEach((v, k) => aend.set(k, v)); gemalt = '';
  }
  const ungesagt = () => { S.zahl('plan', d.plan && !d.denkt ? (d.plan.fragen || []).filter(f => !aend.has('frage:' + f.frage)).length : 0); };
  const zeit = s => Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0');

  async function holen() {
    try { d = await T().call('plan', undefined, 'vermerke'); } catch (e) { clearTimeout(uhr); uhr = setTimeout(holen, 5000); if (host && !d) host.replaceChildren(el('p', 'vp-leer', '⚠️ ' + e.message)); return; }
    abgleich(); if (Object.keys(zu).length) schick(); ungesagt(); malen(); takt();
  }
  function takt() { clearTimeout(uhr); if (d && (d.denkt || d.arbeitet)) uhr = setTimeout(holen, d.denkt ? (!host ? 8000 : d.denkt.phase === 'schreibt' ? 900 : 1500) : 15000); }
  document.addEventListener('vibe-lauf', e => { const an = !!(e.detail.pending || e.detail.queued); if (lief !== null && lief !== an) holen(); lief = an; });
  async function wunsch(text, ids, neu) {
    await schick(); d = await T().call('plan', { wunsch: text || '', dateien: ids || [], neu: !!neu });
    abgleich(); ungesagt(); gemalt = ''; malen(); if (host) host.scrollTop = 0; takt();
  }
  const aenderung = (key, text) => { if (!text) aend.delete(key); else aend.set(key, text); zu[key] = text || ''; sichere(); clearTimeout(sende); sende = setTimeout(schick, 300); sammel(); ungesagt(); };

  // ---------------- parts of the page
  const karte = (titel, ...kinder) => { const k = el('section', 'vp-karte'); if (titel) k.append(el('h3', '', titel)); k.append(...kinder); return k; };
  function wahl(key, liste, mache) {          // radio-like options; the first is what the plan has
    const box = el('div', 'vp-wahl');
    const mal = () => [...box.children].forEach((x, j) => x.setAttribute('aria-pressed', String(aend.has(key) ? aend.get(key) === mache(liste[j]) : j === 0)));
    liste.forEach((o, i) => {
      const b = el('button', 'vp-opt'); b.type = 'button'; b.append(el('b', '', o.name)); if (o.folge) b.append(el('small', '', o.folge));
      b.onclick = () => { aenderung(key, i === 0 ? '' : mache(o)); mal(); };
      box.append(b);
    });
    mal(); return box;
  }
  function teil(t, bg) {
    const z = el('div', 'vp-teil'), key = 'teil:' + bg.name + ':' + t.name, kopf = el('button', 'vp-tkopf'), w = WEG[t.weg] || ['•', ''];
    kopf.type = 'button';
    const mitte = el('span', 'vp-tmitte'); mitte.append(el('b', '', (t.anzahl > 1 ? t.anzahl + '× ' : '') + t.name), el('small', '', [t.material, t.masse].filter(Boolean).join(' · '))); const da = (d.lager || {})[t.bestand]; if (da) { const c = el('small', 'vp-da'); c.append(window.VibeIcons.bild('circle-check'), el('span', '', da.name ? 'Hast Du: ' + da.name : 'Hast Du schon')); mitte.append(c); }
    kopf.append(el('span', 'vp-tsym', w[0]), mitte, el('span', 'vp-tweg', w[1]));
    const mehr = el('div', 'vp-tmehr'); mehr.hidden = !offen.has(key);
    const fuell = () => {
      if (mehr.childNodes.length) return;
      mehr.append(el('p', '', t.warum));
      const reihe = el('div', 'vp-wege'), satz = k => 'Teil „' + t.name + '“: lieber ' + WEG[k][1].toLowerCase() + '.';
      const mal = () => [...reihe.children].forEach((x, i) => x.setAttribute('aria-pressed', String(aend.has(key) ? aend.get(key) === satz(wege[i]) : wege[i] === t.weg)));
      wege.forEach(k => reihe.append(knopf('', WEG[k][0], WEG[k][1], () => { aenderung(key, k === t.weg ? '' : satz(k)); mal(); })));
      const frei = el('input', 'vp-frei'), anf = 'Teil „' + t.name + '“: '; frei.placeholder = 'z. B. breiter und aus Messing'; frei.setAttribute('aria-label', 'Änderung an ' + t.name);
      frei.value = (aend.get(key + ':frei') || '').slice(anf.length);
      frei.oninput = () => aenderung(key + ':frei', frei.value.trim() ? anf + frei.value.trim() : '');
      mal(); mehr.append(reihe, frei);
    };
    if (!mehr.hidden) fuell();
    kopf.setAttribute('aria-expanded', String(!mehr.hidden));
    kopf.onclick = () => { fuell(); mehr.hidden = !mehr.hidden; if (mehr.hidden) offen.delete(key); else offen.add(key); kopf.setAttribute('aria-expanded', String(!mehr.hidden)); };
    z.append(kopf, mehr); return z;
  }
  function frage(f, i) {
    const q = el('div', 'vp-frage'), key = 'frage:' + f.frage, sag = a => 'Frage „' + f.frage + '“: ' + a, eigen = aend.get(key) && !f.antworten.some(a => aend.get(key) === sag(a)) ? aend.get(key).slice(sag('').length) : '';
    q.append(el('b', '', f.frage), el('small', '', 'Bis dahin plane ich mit: ' + f.annahme));
    const r = el('div', 'vp-antw'), frei = el('input', 'vp-frei'); frei.placeholder = 'Andere Antwort'; frei.value = eigen; frei.setAttribute('aria-label', f.frage);
    const mal = () => [...r.children].forEach((x, j) => { if (j < f.antworten.length) x.setAttribute('aria-pressed', String(aend.get(key) === sag(f.antworten[j]))); });
    f.antworten.forEach(a => { const b = el('button', '', a); b.type = 'button'; b.onclick = () => { frei.value = ''; aenderung(key, aend.get(key) === sag(a) ? '' : sag(a)); mal(); }; r.append(b); });
    frei.oninput = () => { aenderung(key, frei.value.trim() ? sag(frei.value.trim()) : ''); mal(); };
    if (f.antworten.length && !eigen) { const m = el('button', 'vp-andere', '✏️ Anders'); m.type = 'button'; m.onclick = () => { m.remove(); frei.hidden = false; frei.focus(); }; frei.hidden = true; r.append(m); }
    mal(); q.append(r, frei); return q;
  }
  // every version with its date and what was changed; a tap shows it, and from there it can be taken back
  const wann = t => new Date(t * 1000).toLocaleString('de-DE', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
  const kurz = w => (w || 'Erster Plan').split('\n').map(z => z.replace(/^Frage „.*?“: /, '').replace(/^Entscheidung „.*?“: lieber /, '').replace(/^Teil „(.*?)“: /, '$1: ')).join(' · ');
  function versionen() {
    const b = S.blatt('Versionen');
    d.versionen.forEach(v => {
      const z = el('button', 'vp-ver'), t = el('span'), jetzt = v.n === d.n; z.type = 'button'; z.append(el('b', '', 'v' + v.n), t); t.append(el('span', 'vp-vwas', kurz(v.wunsch)), el('small', '', wann(v.t) + (jetzt ? ' · aktuell' : '') + (v.n === d.gebaut ? ' · danach gebaut' : '')));
      if (!jetzt) z.append(window.VibeIcons.bild('chevron-right')); z.onclick = async () => { b.zu(); if (jetzt) { schau = null; gemalt = ''; malen(); return; } try { schau = await T().call('plan?version=' + v.n); gemalt = ''; malen(); if (host) host.scrollTop = 0; } catch (e) { T().toast('⚠️ ' + e.message); } };
      b.leib.append(z);
    });
    if (d.n && !d.denkt) b.leib.append(knopf('vp-neu', '🔄', 'Ganz neu durchdenken', async () => { b.zu(); try { await wunsch('', [], true); } catch (e) { T().toast('⚠️ ' + e.message); } }));
  }
  // while it is being thought through: what happens right now, and everything of the plan that is settled already, as it is written (werkstatt_plan._mitlesen)
  const TUT = { titel: 'Schreibt den Plan', satz: 'Schreibt den Plan', urteil: 'Schreibt den Plan', funktion: 'So funktioniert es', baugruppen: 'Teile', verbindungen: 'Was wie verbunden ist', entscheidungen: 'Entscheidungen', fragen: 'Offene Fragen', risiken: 'Was schiefgehen kann', schritte: 'Reihenfolge', kosten: 'Kosten' };
  const phase = q => (q.passt_an ? 'Passt es an Deine Maschinen an' : q.phase === 'schreibt' ? TUT[q.abschnitt] || 'Schreibt den Plan' : 'Überlegt');
  // thinking takes about half of it and says nothing of itself: the bar goes by the clock then, ever slower, and never further than there; from then on by what is written
  // What does not fit the user's machines is thought over once more: the last fifth is kept for that
  const denkend = (s, etwa) => 1 - Math.exp(-1.6 * s / Math.max(20, etwa * .5)), weit = q => (q.passt_an ? 80 + 18 * (q.passt_an.anteil ? .5 + .5 * q.passt_an.anteil : .5 * denkend(q.passt_an.seit || 0, q.etwa)) : q.phase === 'schreibt' ? 46 + 34 * (q.anteil || 0) : 44 * denkend(q.seit, q.etwa));
  let wk = null;
  function denkt() {
    if (!wk) { const k = el('section', 'vp-denkt'), z = el('div', 'vp-dz'), balken = el('i', 'vp-db'); k.id = 'vp-denkt'; wk = { k, was: el('b'), zeit: el('small'), voll: el('i'), titel: el('h2'), satz: el('p', 'vp-satz'), worte: el('div', 'vp-worte'), teile: el('div', 'vp-dteile'), n: 0 }; z.append(window.VibeIcons.bild('loader-circle'), wk.was, wk.zeit); z.firstChild.classList.add('vi-dreht'); balken.append(wk.voll); k.append(z, balken, wk.titel, wk.satz, wk.worte, wk.teile); }
    denktMal(); return wk.k;
  }
  function denktMal() {
    const q = d.denkt, setz = (n, t) => { if (n.textContent !== t) n.textContent = t; n.hidden = !t; }, rest = q.etwa - q.seit; setz(wk.was, phase(q)); setz(wk.zeit, zeit(q.seit) + (q.passt_an ? '' : rest > 90 ? ' · noch etwa ' + Math.round(rest / 60) + ' min' : rest > 25 ? ' · noch etwa 1 min' : rest > 0 ? ' · gleich fertig' : '') + (q.danach ? ' · danach wird gebaut' : ''));
    wk.voll.style.width = weit(q).toFixed(1) + '%'; const neu = !d.plan; setz(wk.titel, neu ? q.titel || '' : ''); setz(wk.satz, neu ? q.satz || '' : ''); kopfname(q.titel || skizze && skizze.dataset.name);
    // the user's own words while there is nothing else to read; what is added stands with them
    const sagte = [...(neu && !(q.satz || (q.teile || []).length) ? [q.wunsch ? kurz(q.wunsch) : q.worte] : [q.wunsch && !neu ? kurz(q.wunsch) : '']), ...(q.nach || [])].filter(Boolean), sig = JSON.stringify([sagte, neu && q.bilder]);
    if (wk.worte.dataset.s !== sig) { wk.worte.dataset.s = sig; wk.worte.replaceChildren(...sagte.map(t => el('p', '', t.length > 260 ? t.slice(0, 250).replace(/\s+\S*$/, '') + ' …' : t)), ...(neu && q.bilder ? [el('small', '', q.bilder === 1 ? 'Dein Bild ist dabei' : 'Deine ' + q.bilder + ' Bilder sind dabei')] : [])); wk.worte.hidden = !wk.worte.childNodes.length; }
    const l = neu ? q.teile || [] : []; if (l.length < wk.n) { wk.n = 0; wk.teile.replaceChildren(); } for (; wk.n < l.length; wk.n++) { const t = l[wk.n], z = el('div', 'vp-dt'), s = el('span', 'vp-tsym'); z.append(s, el('b', '', t.name), el('small')); wk.teile.append(z); }          // (its name comes first, the way and the material a moment later)
    l.forEach((t, i) => { const z = wk.teile.children[i], w = (WEG[t.weg] || [''])[0], sig = [w, t.anzahl, t.material].join('|'); if (z.dataset.s === sig) return; z.dataset.s = sig; z.children[0].textContent = w; setz(z.children[1], (t.anzahl > 1 ? t.anzahl + '× ' : '') + t.name); z.children[2].textContent = t.material; }); wk.teile.hidden = !l.length;
  }
  // the project has no name of its own yet: it is called what it is as soon as that is known
  function kopfname(t) { const n = document.querySelector('.bar h1 .ptitle-name'); if (n && t && /^(Neues Projekt|Untitled project|New project)$/.test(n.textContent.trim()) && !n.dataset.vorerst) n.dataset.vorerst = '1'; if (n && t && n.dataset.vorerst && n.textContent !== t) n.textContent = t; }
  async function bauen(b) {
    b.disabled = true;
    try {
      await schick(); const r = await T().call('plan/bauen', {}); gemalt = ''; if (r.state === 'denkt') { T().toast('Erst kommt Deine Änderung in den Plan, dann wird gebaut', 5000); await holen(); if (host) host.scrollTop = 0; return; }
      T().toast(r.state === 'queued' ? 'Kommt gleich dran' : 'Das Modell entsteht'); d.gebaut = r.version; d.arbeitet = true; S.geh('modell');
    } catch (e) { T().toast('⚠️ ' + e.message, 5000); }
    b.disabled = false;
  }

  function plan(p, seite) {
    const u = URTEIL[p.urteil.stufe] || URTEIL.gut, kopf = el('section', 'vp-kopf'), z = el('div', 'vp-zeile');
    const euro = d.preis && !d.preis.offen && d.preis.summe && !schau ? Math.round(d.preis.summe) + ' €' : p.kosten.bis ? Math.round(p.kosten.von) + '–' + Math.round(p.kosten.bis) + ' €' : '';
    z.append(knopf('vp-pille', '🕘', 'v' + (schau ? schau.n : d.n), versionen, 'Versionen'), euro && window.VibeEinkauf && !schau ? knopf('vp-pille', '🛒', euro, () => VibeEinkauf.auf(holen), 'Einkaufsliste') : el('span', 'vp-pille', euro || 'nichts zu kaufen'));
    if (window.VibeStimme) z.append(VibeStimme.knopf(() => [p.titel, p.satz, u[1] + ' ' + p.urteil.text, p.fragen.length ? 'Das weißt nur Du: ' + p.fragen.map(f => f.frage || f.text || '').join(' ') : '', 'So funktioniert es: ' + p.funktion.join(' '), p.risiken.length ? 'Was schiefgehen kann: ' + p.risiken.map(r => r.was).join(' ') : ''].filter(Boolean).join('\n'), 'vp-pille'));
    const ur = el('p', 'vp-urteil ' + p.urteil.stufe); ur.append(el('b', '', u[0] + ' ' + u[1]), document.createTextNode(' ' + p.urteil.text));
    kopf.append(el('h2', '', p.titel), el('p', 'vp-satz', p.satz), z, ur); seite.append(kopf); if (window.VibeEinkauf && !schau && !d.denkt) seite.append(VibeEinkauf.karte());
    if (p.fragen.length) seite.append(karte('❓ Nur Du weißt das', ...p.fragen.map(frage)));
    const ol = el('ol', 'vp-fkt'); p.funktion.forEach(f => ol.append(el('li', '', f))); seite.append(karte('⚙️ So funktioniert es', ol));
    seite.append(karte('🧩 Woraus es besteht', ...p.baugruppen.map(b => {
      const g = el('div', 'vp-bg'), h = el('button', 'vp-bgk'), t = el('span'), key = 'bg:' + b.name, leib = el('div', 'vp-bleib'), ways = [...new Set(b.teile.map(x => (WEG[x.weg] || ['•'])[0]))].join(' ');
      h.type = 'button'; t.append(el('b', '', b.name), el('small', '', b.zweck), el('small', 'vp-bzahl', ways + ' ' + b.teile.length + (b.teile.length === 1 ? ' Teil' : ' Teile') + (n => (n ? ' · ' + n + ' schon da' : ''))(b.teile.filter(x => (d.lager || {})[x.bestand]).length))); const bild = el('span', 'vp-bsym'); bild.append(window.VibeIcons.bild(b.symbol)); h.append(bild, t, el('span', 'vp-bpf', '⌄'));
      const zeig = () => { leib.hidden = !offen.has(key); h.setAttribute('aria-expanded', String(!leib.hidden)); if (!leib.hidden && !leib.childNodes.length) leib.append(...b.teile.map(x => teil(x, b))); };
      h.onclick = () => { if (offen.has(key)) offen.delete(key); else offen.add(key); zeig(); }; zeig();
      g.append(h, leib); return g;
    })));
    if (p.verbindungen.length) { const l = el('div', 'vp-verb'); p.verbindungen.forEach(v => { const r = el('div'); r.append(el('b', '', v.von), el('span', '', v.was), el('b', '', v.nach)); l.append(r); }); seite.append(karte('🔗 Was wie verbunden ist', l)); }
    if (p.entscheidungen.length) seite.append(karte('🔀 Entscheidungen', ...p.entscheidungen.map((e, i) => {
      const q = el('div', 'vp-ent'); q.append(el('b', '', e.frage), wahl('ent:' + e.frage, [{ name: e.wahl, folge: e.warum }, ...e.alternativen], o => 'Entscheidung „' + e.frage + '“: lieber ' + o.name + '.')); return q;
    })));
    if (p.risiken.length) seite.append(karte('⚠️ Was schiefgehen kann', ...p.risiken.map(r => { const q = el('div', 'vp-ris ' + r.stufe); q.append(el('b', '', r.was), el('small', '', '🧪 ' + r.probe)); return q; })));
    if (p.schritte.length) { const l = el('div', 'vp-schritte'); p.schritte.forEach((s, i) => { const r = el('div'), w = WEG[s.weg] || ['•', '']; r.append(el('i', '', String(i + 1)), el('span', '', s.was), el('em', '', w[0])); r.title = w[1]; l.append(r); }); seite.append(karte('🪜 Reihenfolge', l)); }
    if (p.kosten.text) seite.append(karte('💶 Kosten', el('p', '', p.kosten.text)));
    if (d.vermerke.length) seite.append(karte('📝 Beim Bauen gelernt', ...d.vermerke.slice(-8).map(v => el('p', '', v.text))));
  }
  function malen() {
    if (!host) return;
    const baut = d.arbeitet && d.gebaut === d.n, sig = JSON.stringify([d.n, !!d.denkt, d.fehler, d.gebaut, d.head, d.vermerke.length, d.arbeitet, schau && schau.n, d.preis]);
    if (sig === gemalt) { if (d.denkt) denktMal(); return; }
    gemalt = sig; if (d.denkt) schau = null; else wk = null;
    const p = schau ? schau.plan : d.plan, seite = el('div', 'vp' + (d.denkt && !p ? ' wartet' : '')), y = host.scrollTop;
    if (!d.head && window.VibeSkizze && !schau) {          // (the rough shape: it stays while the page around it is drawn anew)
      if (!skizze || !skizze.lebt()) skizze = window.VibeSkizze.feld(S.pid); else skizze.nochmal(); seite.append(skizze);
    }
    if (d.denkt) seite.append(denkt());
    if (d.fehler) { const f = el('section', 'vp-karte vp-fehler'); f.append(el('b', '', '⚠️ ' + d.fehler), knopf('vs-ibtn', '', 'Nochmal', async () => { try { await wunsch(d.offen || (d.n ? 'Bitte nochmal durchdenken.' : ''), []); } catch (e) { T().toast('⚠️ ' + e.message); } })); seite.append(f); }
    if (!p && !d.denkt) {
      const l = el('section', 'vp-start'); l.append(el('span', 'vs-leer-sym', '🧭'), el('b', '', d.head ? 'Noch kein Plan zu diesem Modell' : 'Erst durchdenken, dann bauen'),
        knopf('vs-gross', '', 'Projekt durchdenken', async e => { const b = e.currentTarget; b.disabled = true; try { await wunsch('', []); } catch (err) { T().toast('⚠️ ' + err.message, 5000); b.disabled = false; } }));
      seite.append(l);
    }
    if (schau) {          // an earlier version, only to look at: nothing in it can be tapped, one button takes it back
      const l = el('div', 'vp-alt'), t = el('span'); t.append(el('b', '', 'v' + schau.n), el('small', '', wann(schau.t)));
      l.append(t, knopf('vs-ibtn', '', 'Zurückholen', async () => { try { d = await T().call('plan', { version: schau.n }); schau = null; gemalt = ''; abgleich(); malen(); T().toast('Wieder da, als v' + d.n); } catch (e) { T().toast('⚠️ ' + e.message); } }), knopf('vs-ibtn', 'zu', '', () => { schau = null; gemalt = ''; malen(); }, 'Zur aktuellen Version'));
      plan(p, seite); seite.classList.add('alt'); host.replaceChildren(l, seite); host.scrollTop = 0; return;
    }
    if (p) plan(p, seite);
    // the bar at the bottom: collected taps, own words, and on to the model
    const fuss = el('div', 'vp-fuss'), samm = el('div', 'vp-samm'); samm.id = 'vp-samm';
    if (komp && komp.los.disabled) komp.feld.placeholder = 'Noch etwas dazu?';          // (it is sending just now: it empties itself when that is done)
    else komp = S.composer({ merk: 'plan', platz: p && !d.denkt ? 'Was soll anders sein?' : 'Noch etwas dazu?', leerOk: () => aend.size > 0,
      senden: (t, ids) => wunsch(t, ids) });
    fuss.append(samm, komp.box);          // (while it is being thought through too: what the user adds is taken in)
    if (!d.denkt) {
      if (p && baut) fuss.append(knopf('vp-bauen an', 'loader-circle', 'Modell entsteht …', () => S.geh('modell')));          // (never a second order for the same plan)
      else if (p) { const steht = d.head && d.gebaut === d.n, b = knopf('vp-bauen' + (steht ? ' leise' : ''), '📐', steht ? 'Modell nochmal danach bauen' : d.head ? 'Modell danach anpassen' : 'Modell bauen', () => bauen(b)); fuss.append(b); }
    }
    host.replaceChildren(seite, fuss); host.scrollTop = y; sammel();
  }
  function sammel() {
    const s = host && host.querySelector('#vp-samm'); if (!s) return;
    s.replaceChildren();
    if (aend.size) s.append(el('span', 'vp-gem', aend.size + ' gemerkt'), knopf('vs-ibtn', '', 'Verwerfen', () => { [...aend.keys()].forEach(k => aenderung(k, '')); gemalt = ''; malen(); }), knopf('vp-denk', '🧭', 'Neu durchdenken', () => komp.form.requestSubmit()));
  }

  window.VibePlan = { wunsch, stand: () => d };
  S.station('plan', { zeigen(h) { host = h; gemalt = ''; h.replaceChildren(el('p', 'vp-leer', '…')); if (d) malen(); holen(); }, weg() { host = null; if (skizze) { skizze.weg(); skizze = null; } } });
  holen();
})();

// vibe-spule.js — a new spool with a few taps: maker, kind, colour, weight. What is tapped goes in as it is, without Claude (deterministic, not via AI); only when the user adds text or a photo, Claude reads that, and what was tapped stands fast (werkstatt_bestand). First a photo of the filament:
// its colour is read here on the phone, and the photo stays with the spool. Claude looks at it only when the kind is missing.
//   VibeSpule(W, dinge, sag)   -> { el, werte(), fest(), offen(), fehlt(), zeig(block), leer(), merke(), bilder() }   dinge: the user's spools · sag(): called after every change · bilder(): awaited, the photo's id
//   VibeSpule.liste(…)         a list to search in, where what is missing can be typed (also for the form of an existing spool: vibe-bestand.js)
(() => {
  'use strict';
  const TYPEN = [['PLA', 'PLA', ''], ['PLA Basic', 'PLA', 'PLA Basic'], ['PLA matt', 'PLA Matte', ''], ['PLA Silk', 'PLA Silk', ''], ['PETG', 'PETG', ''], ['PETG matt', 'PETG Matte', ''], ['PETG HF', 'PETG', 'PETG HF'], ['TPU', 'TPU', ''], ['ABS', 'ABS', ''], ['ASA', 'ASA', '']].map(([name, stoff, sorte]) => ({ name, stoff, sorte }));
  const SELTEN = ['PLA-CF', 'PETG-CF', 'PA6-CF', 'PA-CF', 'PET-CF', 'PA', 'PC', 'PCTG'].map(n => ({ name: n, stoff: n, sorte: '' })), BEKANNT = ['Bambu Lab', 'eSUN', 'SUNLU', 'Polymaker', 'Extrudr', 'das Filament'], ROLLEN = [[250, '250 g'], [500, '500 g'], [750, '750 g'], [1000, '1 kg'], [2000, '2 kg'], [3000, '3 kg'], [5000, '5 kg']], UEBLICH = 2000, MEHR = 5000;          // (the two big ones are only offered when what is on it needs them)
  const GRUNDFARBEN = [['Schwarz', '#111111'], ['Weiß', '#ffffff'], ['Grau', '#8a8f94'], ['Rot', '#c62828'], ['Orange', '#e87722'], ['Gelb', '#f2c12e'], ['Grün', '#3f9b4b'], ['Blau', '#2f6de0'], ['Lila', '#6b3fa0'], ['Rosa', '#e58fb1'], ['Braun', '#8b5a2b'], ['Gold', '#c9a227'], ['Beige', '#e6c9a0']].map(([name, hex]) => ({ name, hex }));
  const eins = h => ([h].flat().find(c => /^#[0-9a-f]{6}$/i.test(c || '')) || '').toLowerCase();
  const farbig = (n, hex) => { const l = [hex].flat().filter(c => /^#/.test(c || '')); if (l.length > 1) n.style.background = 'linear-gradient(135deg,' + l.map((c, i) => c + ' ' + 100 * i / l.length + '% ' + 100 * (i + 1) / l.length + '%').join() + ')'; else if (l[0]) n.style.background = l[0]; else n.classList.add('ohne'); return n; };

  // alle: [{ name, klein, hex, en }] · an(o): it is the one chosen now · nimm(o) · farbe: colours, with their dots · oben(fertig): what stands above as long as the user does not search
  function liste(W, { titel, alle, an, nimm, farbe, oben, frei }) {
    const b = W.blatt(titel), feld = W.el('input', 'vb-such'), l = W.el('div', 'vb-opts' + (farbe ? ' zwei' : '')), glatt = t => t.toLowerCase().normalize('NFKD').replace(/[^a-z0-9+]/g, ''), fertig = o => { b.zu(); nimm(o); }, vor = oben ? oben(fertig) : null;
    feld.type = 'text'; feld.placeholder = 'Suchen oder selbst schreiben'; feld.setAttribute('aria-label', titel); feld.autocomplete = 'off';
    const zeig = () => {
      const q = feld.value.trim(), g = glatt(q), p = alle.filter(o => glatt(o.name + ' ' + (o.en || '')).includes(g));
      l.replaceChildren(...p.map(o => { const t = W.taste('vb-opt' + (an(o) ? ' an' : ''), '', o.name, () => fertig(o)); if (farbe) t.prepend(farbig(W.el('i', 'vb-farbe'), o.hex)); if (o.klein) t.append(W.el('small', '', o.klein)); if (an(o)) t.append(W.bild('check')); return t; }));
      if (q && !p.some(o => glatt(o.name) === g)) l.append(W.taste('vb-opt frei', 'plus', q, () => fertig(frei ? frei(q) : { name: q })));
      if (vor) vor.hidden = !!q;
    };
    feld.oninput = zeig; feld.onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); const t = l.querySelector('button'); if (t) t.click(); } }; b.box.addEventListener('keydown', e => { if (e.key === 'Escape') { e.stopPropagation(); b.zu(); } });          // (only this sheet, not the form under it)
    b.inn.append(feld, ...(vor ? [vor] : []), l); zeig(); if (matchMedia('(pointer:fine)').matches) feld.focus(); return b;
  }

  function VibeSpule(W, dinge, sag) {
    let alt = {}, d = null, nr = 0; try { alt = JSON.parse(localStorage.vibeSpule || '{}'); } catch { /* a first visit */ } if (!(Date.now() - alt.t < 1200000)) alt = {};          // (several spools of one maker in a row: the user taps that once)
    const w = { hersteller: '', typ: null, farbe: '', farbname: '', rolle: 1000, rest: null }, selbst = new Set(), k = W.el('div', 'sp'), teile = {}; let bild = null;
    const nullen = () => { Object.assign(w, { hersteller: alt.hersteller || '', typ: alt.typ || null, farbe: '', farbname: '', rolle: 1000, rest: null }); selbst.clear(); }; nullen();
    // (reckoned from the two each time and never kept: while the user typed, 7500 briefly stood there and stayed as the weight of this spool and of the next)
    const voll = () => (w.rest > w.rolle ? ROLLEN.map(r => r[0]).find(g => g >= w.rest) : w.rolle);
    const block = (id, titel, ...rein) => { const s = W.el('section', 'sp-b'), h = W.el('h3', '', titel), z = W.el('span', 'sp-wert'); h.append(z); s.append(h, ...rein); teile[id] = { el: s, wert: z }; k.append(s); };
    const setz = (was, neu) => { Object.assign(w, neu); selbst.add(was); teile[was].el.classList.remove('fehlt'); mal(); if (sag) sag(); };
    async function frag() {          // (the maker's own kinds and colours: filament database on the server)
      const n = ++nr, t = w.typ || {}, r = await W.hol('filament', '&' + new URLSearchParams({ hersteller: w.hersteller, sorte: t.sorte || '', stoff: t.stoff || '', farbe: '', name: t.name || '' })); if (n !== nr || r.fehler) return; d = r; punkte();
    }

    // ---- the photo: what colour it has, and how it looks
    const knips = W.el('div', 'sp-knips'), ph = window.VibeSpektrum.foto((c, er) => {
      if (!er && selbst.has('farbe')) return; sk.setz(c); if (er) { setz('farbe', { farbe: c, farbname: '' }); return; } Object.assign(w, { farbe: c, farbname: '' }); teile.farbe.el.classList.remove('fehlt'); mal(); if (sag) sag();          // (only what the user has touched counts as said)
    }, () => { bild = null; knips.hidden = false; if (sag) sag(); });
    [['camera', 'Foto vom Filament', true], ['image', 'Bild wählen', false]].forEach(([icon, name, kamera]) => {
      const i = W.el('input'), b = W.taste(kamera ? 'wk-gross' : 'wk-gross leise', icon, kamera ? name : '', () => i.click(), name); i.type = 'file'; i.accept = 'image/*'; i.hidden = true; if (kamera) i.setAttribute('capture', 'environment');
      i.onchange = async () => { const f = i.files[0]; i.value = ''; if (!f) return; await ph.zeig(f); if (ph.el.hidden) return; knips.hidden = true; const x = { id: '' }; bild = x; x.kommt = window.VibeSagen.hoch(f).then(id => { x.id = id; }, e => { if (bild === x) { bild = null; W.toast(e.message, 6000); } }); if (sag) sag(); }; knips.append(b, i);
    });
    k.append(knips, ph.el);

    // ---- maker and kind: a tap, a second one takes it back (not when it only stands there from the last spool: then the tap says yes to it)
    const reihe = () => W.el('div', 'sp-wahl'), her = reihe(), typ = reihe();
    const chips = (r, was, l, an, nimm, mehr) => { const t = l.map(o => { const b = W.taste('', '', o.name, () => nimm(an(o) && selbst.has(was) ? null : o)); b.setAttribute('aria-pressed', an(o)); return b; }); r.replaceChildren(...t, W.taste('sp-mehr', 'chevron-down', 'Mehr', mehr)); };
    const eigene = [...new Set(dinge.map(q => q.hersteller).filter(Boolean))], marken = [...new Set([...eigene, ...BEKANNT])].slice(0, Math.max(5, eigene.length));
    const nimmMarke = o => { setz('hersteller', { hersteller: o ? o.name : '' }); frag(); }, nimmTyp = o => { setz('typ', { typ: o && { name: o.name, stoff: o.stoff || '', sorte: o.sorte || '' } }); frag(); };
    const malMarke = () => chips(her, 'hersteller', (w.hersteller && !marken.includes(w.hersteller) ? [w.hersteller] : []).concat(marken).map(name => ({ name })), o => o.name === w.hersteller, nimmMarke, async () => {
      if (!d) await frag(); const l = (d && d.hersteller) || BEKANNT; liste(W, { titel: 'Hersteller', alle: [...eigene, ...l.filter(h => !eigene.includes(h))].map(name => ({ name })), an: o => o.name === w.hersteller, nimm: nimmMarke });
    });
    const malTyp = () => chips(typ, 'typ', (w.typ && !TYPEN.some(o => o.name === w.typ.name) ? [w.typ] : []).concat(TYPEN), o => !!w.typ && o.name === w.typ.name, nimmTyp, async () => {
      if (!d) await frag(); const s = ((d && w.hersteller && d.sorten) || []).filter(q => q.stoff).map(q => ({ name: q.name, stoff: q.stoff, sorte: q.name, klein: q.name.toUpperCase().includes(q.material) ? '' : q.material })), da = new Set(s.map(q => q.name));
      liste(W, { titel: 'Typ', alle: [...s, ...TYPEN.concat(SELTEN).filter(q => !da.has(q.name))], an: o => !!w.typ && o.name === w.typ.name, nimm: nimmTyp, frei: q => ({ name: q, stoff: '', sorte: q }) });
    });

    // ---- colour: the maker's own ones as dots, and the whole spectrum
    const dots = W.el('div', 'sp-punkte'), sk = window.VibeSpektrum('', c => setz('farbe', { farbe: c, farbname: '' }), true);
    function punkte() {
      const l = ((d && w.hersteller && w.typ && d.farben) || []).filter(o => eins(o.hex)), alle = l.length > 2 ? l : GRUNDFARBEN;
      dots.replaceChildren(...alle.map(o => { const h = eins(o.hex), b = W.taste('', '', '', () => { sk.setz(h); setz('farbe', { farbe: h, farbname: o.name }); }, o.name); b.append(farbig(W.el('i'), o.hex)); b.dataset.h = h; b.dataset.n = o.name; return b; })); marke();
    }
    const marke = () => [...dots.children].forEach(b => b.setAttribute('aria-pressed', !!w.farbe && b.dataset.h === w.farbe && (!w.farbname || b.dataset.n === w.farbname)));

    // ---- weight: the spool's size, and what is left on it
    const gew = reihe(), rest = W.el('label', 'sp-rest'), regler = W.el('input'), zahl = W.el('input'), einh = W.el('span', 'vb-einh'); regler.type = 'range'; regler.min = 0; regler.step = 10; regler.setAttribute('aria-label', 'Noch drauf'); zahl.type = 'text'; zahl.inputMode = 'numeric'; zahl.setAttribute('aria-label', 'Noch drauf in Gramm');
    einh.append(zahl, W.el('em', '', 'g')); rest.append(W.el('span', '', 'Noch drauf'), regler, einh); regler.oninput = () => setz('gewicht', { rest: +regler.value });
    zahl.oninput = () => { const n = /^\s*\d+\s*$/.test(zahl.value) ? +zahl.value : -1, gut = n >= 0 && n <= MEHR; zahl.classList.toggle('falsch', !gut && !!zahl.value.trim()); if (gut) setz('gewicht', { rest: n }); }; zahl.onblur = () => { zahl.classList.remove('falsch'); mal(); };
    const malGewicht = () => {
      const v = voll(); gew.replaceChildren(...ROLLEN.filter(([g]) => g <= UEBLICH || g === v).map(([g, t]) => { const b = W.taste('', '', t, () => setz('gewicht', { rolle: g, rest: w.rest <= g ? w.rest : null })); b.setAttribute('aria-pressed', v === g); return b; }));
      const g = w.rest == null ? v : w.rest; regler.max = v; regler.value = g; regler.style.setProperty('--sp-p', 100 * g / v + '%'); if (document.activeElement !== zahl) zahl.value = g;
    };

    block('hersteller', 'Hersteller', her); block('typ', 'Typ', typ); block('farbe', 'Farbe', dots, sk.el); block('gewicht', 'Gewicht', gew, rest);
    const wort = () => w.farbname || window.VibeSpektrum.wort(w.farbe);
    function mal() { malMarke(); malTyp(); malGewicht(); marke(); teile.farbe.wert.replaceChildren(); if (w.farbe) { const p = W.el('i', 'vb-farbe'); p.style.background = w.farbe; teile.farbe.wert.append(p, wort()); } }
    const alles = () => ({ hersteller: w.hersteller, typ: w.typ ? w.typ.name : '', stoff: w.typ ? w.typ.stoff : '', sorte: w.typ ? w.typ.sorte : '', farbe: w.farbe, farbname: w.farbname, wort: wort(), voll_g: voll(), rest_g: w.rest == null ? voll() : w.rest });
    mal(); punkte(); frag();
    return {
      el: k, werte: alles, offen: () => selbst.size > 0 || !!bild, async bilder() { if (bild) await bild.kommt; return bild && bild.id ? [bild.id] : []; }, fehlt: () => (!w.typ ? 'typ' : !w.farbe ? 'farbe' : ''),
      // (only what the user has touched: what still stands there from the last spool must not conflict with what the user says)
      fest() { const a = alles(), g = { hersteller: ['hersteller'], typ: ['typ', 'stoff', 'sorte'], farbe: ['farbe', 'farbname', 'wort'], gewicht: ['voll_g', 'rest_g'] }; return Object.fromEntries([...selbst].flatMap(q => g[q]).filter(q => a[q] !== '').map(q => [q, a[q]])); },
      zeig(q) { const t = teile[q].el; Object.values(teile).forEach(x => x.el.classList.remove('fehlt')); t.classList.add('fehlt'); t.scrollIntoView({ block: 'center', behavior: 'smooth' }); },
      leer() { nullen(); bild = null; ph.el.hidden = true; knips.hidden = false; sk.setz(''); mal(); punkte(); if (sag) sag(); }, merke() { alt = { hersteller: w.hersteller, typ: w.typ, t: Date.now() };          /* (the weight is always 1 kg to begin with: "1000g bitte als default") */ try { localStorage.vibeSpule = JSON.stringify(alt); } catch { /* only for this visit */ } }
    };
  }
  // One of the user's spools, picked by a tap, so another filament can be chosen from the dropdown. First what lies in the printer, then the shelf by
  // kind, the kind in question in front.   -> Promise: the spool, null for "weg", undefined when the user closed it
  //   wahl(W, { titel, an: its id now, stoff: kind that comes first, nur(spool): may it be chosen, weg: words of the button that takes it away, neu: also "Neue Rolle", braucht: grams, a spool with less says so })
  const ART = ['PETG', 'PLA', 'TPU', 'Weitere'], art = x => (String(x.stoff || '').toUpperCase().match(/^(PETG|PLA|TPU)(?!.*[CG]F)/) || [])[1] || 'Weitere';
  async function wahl(W, o) {
    const d = await W.hol('spulen'); if (!d.spulen) { W.toast(d.fehler || 'Nicht erreichbar', 5000); return undefined; }
    return new Promise(ok => {
      let gut; const b = W.blatt(o.titel, () => ok(gut)), nimm = x => { gut = x; b.zu(); }, l = d.spulen.filter(x => !o.nur || o.nur(x)), vorn = art({ stoff: o.stoff }), folge = [...new Set(o.stoff ? [vorn, ...ART] : ART)];
      const reihe = x => { const i = W.el('i', 'wk-spule' + (x.farbe ? '' : ' ohne')); if (x.farbe) i.style.background = x.farbe; const z = W.zeile(i, x.name, [o.braucht && x.rest_g != null && x.rest_g < o.braucht ? W.el('span', 'warn', Math.round(x.rest_g) + ' g, zu wenig') : W.el('span', '', x.rest_g != null ? Math.round(x.rest_g) + ' g' : ''), W.el('span', '', [x.fach, x.hersteller].filter(Boolean).join(' · '))], x.id === o.an ? W.bild('check', 'wk-jz an') : [], () => nimm(x)); z.dataset.id = x.id; return z; };
      const block = (name, q) => { if (!q.length) return; const g = W.el('div', 'wk-liste'); g.append(...q.map(reihe)); b.inn.append(W.el('h3', 'vb-zw', name), g); };
      if (o.vorn) block('Vielleicht', o.vorn.map(i => l.find(x => x.id === i)).filter(Boolean));          // (the likely ones first; they stand in their kind once more)
      block('Im Drucker', l.filter(x => x.fach)); folge.forEach(n => block(n, l.filter(x => !x.fach && art(x) === n)));
      if (!l.length) b.inn.append(W.leer('disc-3', 'Keine passende Rolle im Bestand'));
      const r = W.el('div', 'wk-reihe'); if (o.weg) r.append(W.taste('wk-gross leise', 'x', o.weg, () => nimm(null))); if (o.neu && window.VibeBestand) r.append(W.taste('wk-gross leise', 'plus', 'Neue Rolle', () => { b.zu(); window.VibeBestand.neu('filament'); })); if (r.firstChild) b.inn.append(r);
    });
  }
  window.VibeSpule = Object.assign(VibeSpule, { liste, farbig, wahl, GRUNDFARBEN });
})();

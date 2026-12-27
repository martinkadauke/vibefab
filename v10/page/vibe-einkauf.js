// vibe-einkauf.js — what has to be bought, each part with the best offer and, on a tap, only Amazon or only eBay; "I already have this": said, photographed or picked from the user's stock; and before anything is built: is the whole thing for sale? (werkstatt_einkauf.py). Opened by the plan's price, by "Kaufen" in Fertigen, by the address #vibe=kaufen, and over the
// project's own page with auf(danach, pid), which leads straight to the project's BOM. There the workshop's sheets and orders carry it.
(() => {
  'use strict';
  let wer = '';          // (the project, where the address does not say it)
  const WK = () => window.VibeWerkstatt, dort = {
    el: (t, c, x) => { const n = document.createElement(t); if (c) n.className = c; if (x != null) n.textContent = x; return n; }, schicht: zu => WK().schicht(zu),
    knopf: (cls, icon, text, fn, tip) => { const b = dort.el('button', cls); b.type = 'button'; if (icon) b.append(window.VibeIcons.bild(icon === 'zurueck' ? 'chevron-left' : icon)); if (text) b.append(dort.el('span', '', text)); b.setAttribute('aria-label', tip || text || ''); if (tip) b.title = tip; b.onclick = fn; return b; },
    blatt: t => { const b = WK().blatt(t); b.box.parentNode.classList.add('ek-blatt'); return { zu: b.zu, leib: b.inn, box: b.box }; } };
  async function ruf(pfad, body) {
    const [sub, frage] = pfad.split('?'), r = body === undefined ? await fetch('/werkstatt/stand?was=einkauf&pid=' + wer + '&sub=' + encodeURIComponent(sub) + (frage ? '&' + frage : ''), { cache: 'no-store' }) : await fetch('/werkstatt/tat', { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Project-Token': document.body.dataset.token }, body: JSON.stringify({ bereich: 'einkauf', was: sub, pid: wer, d: body }) });
    const d = await VibeJson(r); if (!r.ok || !d.einkauf) throw Error(d.error || d.fehler || 'Das ging nicht.'); return d.einkauf;
  }
  const S = window.VibeSchale || dort, { el, knopf } = S, T = () => window.VibeTools || { call: ruf, toast: (t, ms) => WK().toast(t.replace(/^⚠️ /, ''), ms) }, bild = n => window.VibeIcons.bild(n), euro = (x, ca) => (x ? (ca ? 'ca. ' + Math.max(1, Math.round(x)) : x.toFixed(2).replace('.', ',')) + ' €' : ''), WO = [['amazon', 'Nur Amazon'], ['ebay', 'Nur eBay']];
  let wo = 'bestes', offen = false;
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-einkauf.css'; document.head.append(css);
  const laden = l => { const h = new URL(l).hostname.replace(/^www\./, ''); return h; };
  function link(c, url, icon, text) { const a = el('a', c); a.href = url; a.target = '_blank'; a.rel = 'noopener noreferrer'; if (icon) a.append(bild(icon)); a.append(el('span', '', text)); return a; }

  async function auf(danach, pid) {
    if (offen) return; offen = true; wer = pid || (location.pathname.match(/^\/p\/([0-9a-f]+)/) || [])[1] || ''; wo = 'bestes'; const box = el('section', 'ek'), kopf = el('header', 'ek-kopf'), leib = el('div', 'ek-leib'), fuss = el('div', 'ek-fuss'); let d = null, uhr = 0, da = true;
    const zu = S.schicht(() => { da = false; offen = false; clearTimeout(uhr); box.remove(); if (danach) danach(); }); kopf.append(knopf('ek-zu', 'zurueck', '', zu, 'Zurück'), el('b', '', 'Einkauf'), knopf('ek-neu', 'refresh-cw', '', () => hol(T().call('einkauf', { alles: true })), 'Preise neu suchen')); box.setAttribute('role', 'dialog'); box.setAttribute('aria-label', 'Einkauf'); box.append(kopf, leib, fuss); document.body.append(box); leib.append(el('p', 'ek-leer', 'Lädt …'));
    async function hol(p) { clearTimeout(uhr); try { d = await (p || T().call('einkauf')); } catch (e) { if (da) T().toast('⚠️ ' + e.message, 5000); } if (!da) return; if (d) mal(); if (d && (d.laeuft || d.fertig_laeuft || d.prueft || (d.sagt && d.sagt.z === 'laeuft'))) uhr = setTimeout(hol, 2500); }
    function mal() {
      const y = leib.scrollTop, kauf = d.teile.filter(t => !t.bestand), hat = d.teile.filter(t => t.bestand); leib.replaceChildren(); fuss.replaceChildren();
      if (!kauf.length) { leib.append(el('p', 'ek-leer', hat.length ? 'Du hast schon alles.' : 'Nichts zu kaufen.')); }
      else {
        const seg = el('div', 'ek-seg'); WO.forEach(([k, n]) => { const b = el('button', '', n); b.type = 'button'; b.setAttribute('aria-pressed', String(k === wo)); b.onclick = () => { wo = wo === k ? 'bestes' : k; mal(); }; seg.append(b); }); seg.append(knopf('ek-sag', 'mic', 'Hab ich schon', () => habe(null))); leib.append(seg);
        const l = el('div', 'ek-liste'); kauf.forEach(t => l.append(zeile(t))); leib.append(l);
        const wahl = kauf.map(t => [t, treffer(t)]).filter(([, q]) => q), mit = wahl.filter(([, q]) => q.preis), porto = new Map(); let summe = mit.reduce((a, [t, q]) => { const h = laden(q.link); porto.set(h, Math.max(porto.get(h) || 0, q.versand)); return a + q.preis * Math.ceil(t.anzahl / q.stueck); }, 0); porto.forEach(v => { summe += v; });          // (each shop sends once)
        const ohne = kauf.length - mit.length, haendler = new Set(wahl.map(([, q]) => laden(q.link))).size, s = el('span', 'ek-summe'); s.append(el('b', '', summe ? 'zusammen ' + euro(summe, mit.some(([, q]) => q.ca)) : d.laeuft ? 'Sucht Preise …' : 'Noch keine Preise'), el('small', '', d.laeuft ? 'noch ' + d.laeuft + (d.laeuft === 1 ? ' Teil' : ' Teile') : [haendler ? haendler + (haendler === 1 ? ' Händler' : ' Händler') : '', ohne ? ohne + ' ohne Preis' : ''].filter(Boolean).join(' · '))); fuss.append(s, knopf('ek-teil', 'share-2', 'Teilen', teilen));
      }
      if (hat.length) { const g = el('div', 'ek-hat'); g.append(el('h3', '', 'Hast Du schon'), ...hat.map(schonda)); leib.append(g); }
      leib.scrollTop = y;
    }
    const wieviel = t => (t.anzahl > 1 ? t.anzahl + '× ' : '') + t.name;
    function schonda(t) {          // one the user has: what covers it, and what is different about it. A tap changes it
      const z = el('div', 'ek-hz'), b = el('button', ''), m = el('span'), s = d.sagt || {}; b.type = 'button'; b.onclick = () => habe(t);
      m.append(el('b', '', wieviel(t)), el('small', '', t.hat || (s.z === 'laeuft' && s.key === t.key ? 'wird in den Bestand eingetragen …' : ''))); if (t.hinweis) { const w = el('small', 'ek-warn'); w.append(bild('triangle-alert'), el('span', '', t.hinweis)); m.append(w); }
      b.append(bild('circle-check'), m, bild('chevron-right')); z.append(b);
      if (t.hinweis && d.modell && !t.angepasst) z.append(knopf('ek-link ek-passt', 'refresh-cw', 'Modell anpassen', async () => { try { d = await T().call('einkauf/anpassen', { key: t.key }); mal(); T().toast('Der Agent passt das Modell an', 3500); } catch (e) { T().toast('⚠️ ' + e.message, 5000); } })); return z;
    }
    const schlaf = ms => new Promise(f => setTimeout(f, ms));
    function habe(t) {          // t: the part that was tapped; without one the talk is about the whole list
      const b = S.blatt(!t ? 'Was hast Du schon?' : t.bestand ? 'Hast Du schon' : 'Hab ich schon'), aus = el('div', 'ek-aus'), key = t ? t.key : '';
      const nimm = async p => { try { clearTimeout(uhr); d = await T().call('einkauf/hab', { key, ...p }); b.zu(); if (da) hol(Promise.resolve(d)); } catch (e) { T().toast('⚠️ ' + e.message, 5000); } };
      if (t) { const k = el('div', 'ek-ht'); k.append(el('b', '', wieviel(t)), el('small', '', [t.material, t.masse].filter(Boolean).join(' · '))); b.leib.append(k); }
      if (t && t.bestand) { const r = el('div', 'ek-hr'); r.append(el('span', '', t.hat || 'Genau das'), knopf('ek-weg', 'shopping-cart', 'Doch kaufen', () => nimm({}))); b.leib.append(r); }
      const sag = window.VibeSagen({ platz: t ? 'z. B. noch 20 Stück, 10 mm lang' : 'z. B. Schrauben und Gummifüße hab ich', zeilen: 1, ...(window.VibeSchale ? { diktat: '/p/' + wer + '/vibe/diktat' } : {}), senden: async ({ text, bilder }) => {
        const w = el('p', 'ek-such'); w.append(bild('loader-circle'), el('span', '', 'Schaut nach …')); aus.replaceChildren(w);
        try { clearTimeout(uhr); d = await T().call('einkauf/sagen', { key, text, bilder }); while (da && d.sagt && d.sagt.z === 'laeuft') { await schlaf(1200); await hol(); clearTimeout(uhr); } } finally { aus.replaceChildren(); }
        const s = d.sagt || {}; if (s.z === 'fehler') throw Error(s.fehler); if (da) mal();
        if (s.frage) { aus.append(el('p', 'ek-frage', s.frage)); const r = el('div', 'ek-wahl'); (s.antworten || []).forEach(a => r.append(knopf('', '', a, () => { sag.setze(a); sag.el.requestSubmit(); }))); aus.append(r); return; }
        b.zu(); if (s.antwort) T().toast(s.antwort, 5000);
      } }); b.leib.append(sag.el, aus);
      if (!t) return; if (!t.bestand) b.leib.append(knopf('ek-genau', 'check', 'Genau das hab ich', () => nimm({ genau: true })));
      const l = el('div', 'ek-lager'); b.leib.append(l); T().call('einkauf/vorrat?key=' + key).then(v => {
        const ding = x => { const z = el('button', 'ek-ding'), i = el('span', 'ek-di'), m = el('span'); z.type = 'button'; if (x.farbe) { const q = el('i'); q.style.background = x.farbe; i.append(q); } else i.append(bild(x.symbol)); m.append(el('b', '', x.name)); if (x.klein) m.append(el('small', '', x.klein)); z.append(i, m); if (x.id === t.bestand) z.append(bild('check')); z.onclick = () => nimm({ id: x.id }); return z; };
        l.append(el('h3', '', 'Aus Deinem Bestand'), ...v.vorschlag.map(ding));
        v.gruppen.forEach(g => { const q = el('details'), s = el('summary'); s.append(bild(g.symbol), el('span', '', g.name), el('small', '', String(g.dinge.length)), bild('chevron-down')); q.append(s); q.ontoggle = () => { if (q.open && q.children.length === 1) q.append(...g.dinge.map(ding)); }; l.append(q); });
        if (!v.gruppen.length) l.append(el('p', 'ek-leer', 'Noch nichts eingetragen'));
      }).catch(e => l.append(el('p', 'ek-leer', e.message)));
    }
    const treffer = t => (wo === 'bestes' ? t.bestes : t[wo]);
    function zeile(t) {
      const z = el('div', 'ek-z' + (t.haken ? ' hab' : '')), h = el('button', 'ek-haken'), m = el('div', 'ek-m'), q = treffer(t); h.type = 'button'; h.setAttribute('aria-pressed', String(t.haken)); h.setAttribute('aria-label', t.name + ' bestellt'); if (t.haken) h.append(bild('check')); h.onclick = () => hol(T().call('einkauf/haken', { key: t.key, an: !t.haken }));
      const o = el('div', 'ek-o'); o.append(el('b', '', wieviel(t)), knopf('ek-hab', '', 'Hab ich schon', () => habe(t))); m.append(o, el('small', '', [t.material, t.masse].filter(Boolean).join(' · '))); if (t.schon) m.append(el('small', 'ek-schon', t.schon + ' hast Du schon')); const r = el('div', 'ek-an');
      if (q) { const a = link('ek-link', q.link, 'external-link', laden(q.link)); if (q.preis) a.append(el('b', '', euro(q.preis, q.ca) + (q.stueck > 1 ? ' für ' + q.stueck : ''))); r.append(a); const kl = [q.titel, q.versand ? '+ ' + euro(q.versand) + ' Versand' : '', q.hinweis].filter(Boolean).join(' · '); r.append(el('small', '', kl)); }
      else if (t.laeuft) r.append(el('small', 'ek-such', 'sucht …'));
      else if (wo !== 'bestes') r.append(link('ek-link leise', t.suche[wo], 'search', 'Bei ' + (wo === 'ebay' ? 'eBay' : 'Amazon') + ' suchen'));
      else if (t.gesucht || t.fehler) { r.append(link('ek-link leise', t.suche.amazon, 'search', 'Amazon'), link('ek-link leise', t.suche.ebay, 'search', 'eBay')); }
      m.append(r); z.append(h, m); return z;
    }
    async function teilen() { const text = d.teile.filter(t => !t.bestand && !t.haken).map(t => { const q = treffer(t); return '- ' + (t.anzahl > 1 ? t.anzahl + '× ' : '') + t.name + (t.material ? ' (' + t.material + ')' : '') + (q ? '\n  ' + (q.preis ? euro(q.preis, q.ca) + ' ' : '') + q.link : ''); }).join('\n'); try { if (navigator.share) await navigator.share({ title: 'Einkauf', text }); else { await navigator.clipboard.writeText(text); T().toast('Kopiert'); } } catch { /* the user closed it */ } }
    await hol(); if (da && d && d.teile.some(t => !t.bestand && !t.gesucht && !t.laeuft)) hol(T().call('einkauf', {}));          // (the first look starts the search by itself)
  }

  // "Oder fertig kaufen?": a card on the plan, filled as soon as the shops were asked; made once, the plan only puts it back in its place
  let fertigkarte = null;
  function karte() {
    if (fertigkarte) return fertigkarte; const k = fertigkarte = el('section', 'vp-karte ek-fertig'); k.hidden = true; let uhr = 0, gefragt = false;
    async function hol() {
      clearTimeout(uhr); let d; try { d = await T().call('einkauf'); if (!d.fertig && !d.fertig_laeuft && !gefragt) { gefragt = true; d = await T().call('einkauf/fertig', {}); } } catch { return; } const f = d.fertig; k.replaceChildren(); k.hidden = !f && !d.fertig_laeuft; if (k.hidden) return;
      const h = el('h3'); h.append(bild('shopping-cart'), el('span', '', 'Oder fertig kaufen?')); k.append(h);
      if (!f) { const p = el('p', 'ek-such'); p.append(bild('loader-circle'), el('span', '', 'Schaut, ob es das schon gibt …')); k.append(p); uhr = setTimeout(hol, 3000); return; }
      k.append(el('p', 'ek-rat ' + f.rat, ({ kaufen: 'Kaufen lohnt sich eher. ', bauen: 'Selbst bauen lohnt sich. ', offen: '' })[f.rat] + f.text));
      f.produkte.forEach(q => { const z = el('div', 'ek-pr'); z.append(el('b', '', q.titel), el('small', '', [q.kann, q.fehlt ? 'Fehlt: ' + q.fehlt : ''].filter(Boolean).join(' · '))); const a = link('ek-link', q.link, 'external-link', q.shop || laden(q.link)); if (q.preis) a.append(el('b', '', euro(q.preis))); z.append(a); k.append(z); });
    }
    hol(); return k;
  }
  window.VibeEinkauf = { auf, karte };
  if (window.VibeSchale && /vibe=kaufen/.test(location.hash)) auf();
})();

// vibe-sagen.js — one field for whatever the user wants to say: words, voice, a photo. The same everywhere the user talks to vibeFab (the stock, a
// workpiece, the milling plan, the slicer): VibeSagen({ platz, los, senden, bilder }) -> { el, feld, leer, fokus, setze, warte, lage }
//   senden({ text, bilder: [ids] }) is awaited; the field empties itself when it comes back without a mistake
//   auch()                          true: it can be sent without a word (something beside it is chosen already); after a change there, call lage()
// A photo is made small here (1600 px, upright): the phone's originals are 5 MB and carry the place they were taken at.
(() => {
  'use strict';
  const el = (t, c, s) => { const n = document.createElement(t); if (c) n.className = c; if (s != null) n.textContent = s; return n; };
  const css = el('link'); css.rel = 'stylesheet'; css.href = '/project-assets/vibe-sagen.css'; document.head.append(css);
  const token = () => document.body.dataset.token || (document.querySelector('meta[name="project-token"]') || {}).content || '';
  const toast = (t, ms) => window.VibeToast(t, ms || 5000);
  async function klein(f) {
    if (!/^image\//.test(f.type) && !/\.(hei[cf]|jpe?g|png|webp)$/i.test(f.name || '')) throw Error('Hier gehen nur Fotos.');
    try {
      const b = await createImageBitmap(f, { imageOrientation: 'from-image' }), k = Math.min(1, 1600 / Math.max(b.width, b.height)), c = document.createElement('canvas'); c.width = Math.round(b.width * k); c.height = Math.round(b.height * k);
      const x = c.getContext('2d'); x.imageSmoothingQuality = 'high'; x.drawImage(b, 0, 0, c.width, c.height); b.close(); return await new Promise(r => c.toBlob(r, 'image/jpeg', .86));
    } catch { return f; }          // (a kind this browser cannot open: the server tries)
  }
  async function hoch(f) {
    const r = await fetch('/werkstatt/bestand/bild', { method: 'POST', headers: { 'Content-Type': 'application/octet-stream', 'X-Project-Token': VibeSagen.token || token() }, body: await klein(f) }), d = await VibeJson(r);
    if (!r.ok) throw Error(d.error || 'Das Foto kam nicht an.'); return d.id;
  }
  function VibeSagen({ platz = '', los = '', senden, bilder = true, zeilen = 2, diktat = '/projects/diktat', geladen, merk, auch = () => false }) {
    const box = el('form', 'vg'), feld = el('textarea', 'vg-feld'), chips = el('div', 'vg-chips'), leiste = el('div', 'vg-leiste'), fotos = []; let laeuft = false;
    const taste = (icon, name, c) => { const b = el('button', c || 'vg-rund'); b.type = 'button'; if (icon) b.append(window.VibeIcons.bild(icon)); if (!icon) b.append(el('span', '', name)); else { b.title = name; b.setAttribute('aria-label', name); } return b; };
    const eingabe = (kamera) => { const i = el('input'); i.type = 'file'; i.accept = 'image/*'; i.hidden = true; if (kamera) i.setAttribute('capture', 'environment'); else i.multiple = true; i.onchange = () => { dazu([...i.files]); i.value = ''; }; return i; };
    feld.rows = zeilen; feld.placeholder = platz; feld.setAttribute('aria-label', platz || 'Text'); chips.hidden = true;
    const kam = taste('camera', 'Foto machen'), wahl = taste('image', 'Foto wählen'), mic = taste('mic', 'Sprechen'), geh = taste(los ? '' : 'send', los || 'Senden', los ? 'vg-los' : 'vg-rund vg-ab'), ik = eingabe(true), iw = eingabe(false); geh.type = 'submit';
    kam.onclick = () => ik.click(); wahl.onclick = () => iw.click(); if (bilder) leiste.append(kam, wahl, ik, iw); leiste.append(mic); const m = window.VibeMikro(mic, feld, diktat, () => VibeSagen.token || token(), () => lage()); leiste.append(geh); box.append(chips, feld, leiste);
    const lage = () => { feld.style.height = ''; if (feld.value) feld.style.height = Math.min(220, Math.max(feld.offsetHeight, feld.scrollHeight + 2)) + 'px'; geh.disabled = laeuft || !(feld.value.trim() || fotos.length || auch()); };
    function zeig() { chips.replaceChildren(...fotos.map(f => { const c = el('span', 'vg-foto' + (f.id ? '' : ' laedt')), i = el('img'), x = el('button', '', ''); i.alt = ''; i.src = f.url; x.type = 'button'; x.setAttribute('aria-label', 'Foto weg'); x.append(window.VibeIcons.bild('x')); x.onclick = () => { fotos.splice(fotos.indexOf(f), 1); URL.revokeObjectURL(f.url); zeig(); }; c.append(i, x); return c; })); chips.hidden = !fotos.length; lage(); }
    function dazu(l) { for (const f of l) { if (fotos.length >= 6) { toast('Höchstens 6 Fotos auf einmal'); break; } const x = { url: URL.createObjectURL(f), id: '' }; fotos.push(x); x.kommt = hoch(f).then(id => { x.id = id; zeig(); }, e => { fotos.splice(fotos.indexOf(x), 1); zeig(); toast(e.message); }); } zeig(); if (geladen) geladen(); }
    box.addEventListener('paste', e => { const l = [...((e.clipboardData && e.clipboardData.files) || [])]; if (l.length && bilder) { e.preventDefault(); dazu(l); } }); box.addEventListener('dragover', e => e.preventDefault()); box.addEventListener('drop', e => { e.preventDefault(); if (bilder) dazu([...((e.dataTransfer && e.dataTransfer.files) || [])]); });
    feld.oninput = lage; feld.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey && matchMedia('(pointer:fine)').matches) { e.preventDefault(); box.requestSubmit(); } };
    const warte = an => { laeuft = an; box.classList.toggle('wartet', an); feld.readOnly = an; lage(); };
    box.onsubmit = async e => {
      e.preventDefault(); if (laeuft) return; if (m.an()) { toast('Erst die Aufnahme beenden'); return; } if (!feld.value.trim() && !fotos.length && !auch()) return; warte(true);
      try { await Promise.all(fotos.map(f => f.kommt)); await senden({ text: feld.value.trim(), bilder: fotos.map(f => f.id).filter(Boolean) }); leer(); } catch (err) { toast(err.message, 7000); } finally { warte(false); }
    };
    const vergiss = merk && window.VibeEntwurf ? window.VibeEntwurf(feld, merk) : () => {};
    function leer() { feld.value = ''; vergiss(); fotos.splice(0).forEach(f => URL.revokeObjectURL(f.url)); zeig(); }
    zeig(); return { el: box, feld, leer, warte, lage, fokus: () => feld.focus(), setze: t => { feld.value = t; lage(); } };
  }
  VibeSagen.hoch = hoch; window.VibeSagen = VibeSagen;
})();

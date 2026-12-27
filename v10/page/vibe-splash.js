// vibe-splash.js — the app's start picture: sign and "vibeFab" in the right font, together with the logo. Only as an
// installed app and once per start; it goes as soon as the projects stand (vibe-start.js calls vibeStartFertig), at the latest after 3.5 seconds.
(() => {
  const e = document.getElementById('vs-start'); if (!e) return;
  try { if (!matchMedia('(display-mode: standalone)').matches || sessionStorage.vibeStart) return; sessionStorage.vibeStart = '1'; } catch { return; }
  e.hidden = false; let fertig = false;
  window.vibeStartFertig = () => { if (fertig) return; fertig = true; setTimeout(() => { e.classList.add('weg'); setTimeout(() => e.remove(), 420); }, Math.max(0, 750 - performance.now())); };
  setTimeout(window.vibeStartFertig, 3500);
})();

// vibe-wer.js — what belongs to whoever uses vibeFab, for every page: VIBE.drucker 'A1', VIBE.zwei (two nozzles), VIBE.da.drucker, VIBE.da.fraese, VIBE.name, VIBE.sprache, VIBE.erste (nothing is set up yet).
// The server writes it into the page's head (werkstatt_einrichtung.seite); first of all scripts, so nobody has to wait for it.
(() => {
  'use strict';
  let d = {}; try { d = JSON.parse(document.querySelector('meta[name="vibe"]').content); } catch { /* a page without it: nothing is known */ }
  window.VIBE = Object.assign({ drucker: 'Drucker', zwei: false, name: '', sprache: 'de', da: {} }, d);
  document.documentElement.lang = VIBE.sprache;
  if (VIBE.erste && window.top === window && location.pathname !== '/werkstatt') location.replace('/werkstatt#einrichten');          // (nobody has set anything up yet: the setup first)
})();

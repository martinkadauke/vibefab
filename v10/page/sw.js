// The service worker, only over https. It keeps no page and no data: every request goes to the server as before (the pages change with every update, and a kept copy would run new code on an old server or show private data offline). One thing it answers itself: when the app is opened just while the server restarts, the start picture waits and tries again, instead of the proxy's "502 Bad Gateway".
const WARTEN = `<!doctype html><html lang="de"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="theme-color" content="#2f6de0"><title>vibeFab</title>
<style>body{margin:0;height:100vh;display:grid;place-content:center;justify-items:center;gap:18px;background:#2f6de0;color:#fff;font:800 44px/1 Gabarito,system-ui,sans-serif}svg{width:132px}small{font:400 16px system-ui,sans-serif;opacity:.85}</style>
<svg viewBox="200 180 624 670"><g fill="#fff"><path d="M260 369H373Q399 369 407 391L504.500 659Q507 668 512 668Q517 668 519.500 661L526.500 642Q530 633 540 633H661Q677 633 671.500 648L607 794Q596 819 572 819H452Q428 819 417 795L243 397Q235 369 260 369Z"/><path d="M653 369H764Q790 372 782 395L768.500 426Q764 435 756 435H617Q604 434 607.500 421L618.500 391Q627 369 653 369Z"/><path d="M602 457H739Q754 459 749 472L729 515Q725 523 717 523H585Q572 522 575.500 509L592 465Q595 457 602 457Z"/><path d="M570 545H701Q716 547 711 560L690.500 603Q686 611 679 611H553Q540 610 543.500 597L560 553Q563 545 570 545Z"/></g><circle cx="724" cy="264.500" r="60" fill="#FF9A3D"/></svg>
<span>vibeFab</span><small>Einen Moment …</small><script>setInterval(()=>fetch(location.href,{cache:'no-store'}).then(r=>{if(r.status<500)location.reload()}).catch(()=>{}),1500)</script></html>`;
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
const warten = () => new Response(WARTEN, { status: 200, headers: { 'Content-Type': 'text/html; charset=utf-8', 'Cache-Control': 'no-store' } });
self.addEventListener('fetch', event => {
  if (event.request.mode !== 'navigate' || event.request.method !== 'GET') return;
  event.respondWith(fetch(event.request).then(r => (r.status === 502 || r.status === 504 ? warten() : r), warten));
});
// ---- notifications (werkstatt_push.py): shown as they come, also while the app is closed. A tap opens the right page, in the open app if there is one
self.addEventListener('push', event => {
  let d = {}; try { d = event.data.json(); } catch { /* an empty one still has to show something */ }
  const zeig = self.registration.showNotification(d.titel || 'vibeFab', { body: d.text || '', tag: d.tag || 'vibefab', renotify: true, icon: '/icon-192.png', badge: '/badge-96.png', lang: 'de', ...(d.bild ? { image: d.bild } : {}), timestamp: d.t ? d.t * 1000 : Date.now(), requireInteraction: d.stufe === 'stopp', data: { ziel: d.ziel, titel: d.titel } });
  event.waitUntil(Promise.all([zeig, self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(l => l.forEach(c => c.postMessage({ vibe: 'meldung' })))]));
});
self.addEventListener('notificationclick', event => {
  const d = event.notification.data || {}, u = new URL(d.ziel || '/projects', self.location.origin); event.notification.close(); if (u.origin !== self.location.origin) return;
  event.waitUntil(self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(async l => {
    const c = l.find(x => new URL(x.url).pathname === u.pathname) || l.find(x => x.visibilityState === 'visible') || l[0]; if (!c) return self.clients.openWindow(u.href);
    const fenster = (await c.focus().catch(() => c)) || c, k = new MessageChannel(), da = new Promise(ok => { k.port1.onmessage = () => ok(true); setTimeout(() => ok(false), 2000); });
    fenster.postMessage({ vibe: 'oeffne', ziel: u.pathname + u.hash, titel: d.titel }, [k.port2]);          // the page goes there itself: words the user is typing are not thrown away
    if (!await da) return fenster.navigate ? fenster.navigate(u.href).catch(() => self.clients.openWindow(u.href)) : self.clients.openWindow(u.href);
  }));
});

// Builds all sizes of the vibeFab logo (app, splash, favicon, server icon) from vibe/logo/logo.svg.
// Usage: node vibe/logo/bauen.mjs   (needs the test browser, see vibe/test/handy/pruefer.mjs)
import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath } from 'node:url';
import { seite } from '../test/handy/pruefer.mjs';
const hier = path.dirname(fileURLToPath(import.meta.url)), svg = fs.readFileSync(path.join(hier, 'logo.svg'), 'utf8').trim(), page = path.join(hier, '../../v10/page');
const innen = svg.replace(/^<svg[^>]*>/, '').replace(/<\/svg>$/, ''), zeichen = innen.replace(/<rect[^>]*>/, '');
const rahmen = (box, inhalt) => `<svg xmlns="http://www.w3.org/2000/svg" viewBox="${box}">${inhalt}</svg>`;
const kachel = rahmen('0 0 1024 1024', `<rect width="1024" height="1024" rx="226" fill="#2F6DE0"/>${zeichen}`);          // with rounded corners: app list, header
const maske = rahmen('0 0 1024 1024', `<rect width="1024" height="1024" fill="#2F6DE0"/><g transform="translate(512 512) scale(.92) translate(-512 -512)">${zeichen}</g>`);          // Android schneidet selbst zu
const klein = rahmen('112 112 800 800', `<rect x="112" y="112" width="800" height="800" rx="176" fill="#2F6DE0"/>${zeichen}`);          // Favicon: larger in the image
fs.writeFileSync(path.join(page, 'favicon.svg'), klein);
const s = await seite('pc');
const png = async (bild, px, ziel) => {
  const d = await s.js(`(async()=>{const i=new Image();i.src='data:image/svg+xml,'+encodeURIComponent(${JSON.stringify(bild.replace('<svg ', '<svg width="1024" height="1024" '))});await i.decode();const c=document.createElement('canvas');c.width=c.height=${px};const x=c.getContext('2d');x.imageSmoothingQuality='high';x.drawImage(i,0,0,${px},${px});return c.toDataURL('image/png')})()`);
  if (!String(d).startsWith('data:image/png')) throw Error(String(d)); fs.writeFileSync(ziel, Buffer.from(d.split(',')[1], 'base64')); console.log(path.basename(ziel), px, fs.statSync(ziel).size);
};
await png(kachel, 192, path.join(page, 'icon-192.png')); await png(kachel, 512, path.join(page, 'icon-512.png'));
await png(maske, 512, path.join(page, 'icon-maskable-512.png')); await png(svg, 180, path.join(page, 'apple-touch-icon.png'));
await png(klein, 48, path.join(page, 'favicon.png')); await png(kachel, 512, path.join(hier, '../deploy/icon.png')); await png(svg, 1024, path.join(hier, 'logo-1024.png'));
await s.zu?.(); process.exit(0);

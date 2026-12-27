// Splash image of the app: the mark and the "vibeFab" lettering (Gabarito) on the blue. Android uses the large, croppable image (1024) for the splash
// and the small one (432) for the home screen. Usage: node vibe/logo/splash.mjs   (needs the test browser)
import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath } from 'node:url';
import { seite, sleep } from '../test/handy/pruefer.mjs';
const hier = path.dirname(fileURLToPath(import.meta.url)), page = path.join(hier, '../../v10/page'), svg = fs.readFileSync(path.join(hier, 'logo.svg'), 'utf8').trim();
const zeichen = svg.replace(/^<svg[^>]*>/, '').replace(/<\/svg>$/, '').replace(/<rect[^>]*>/, '');
const s = await seite('pc'); await s.auf('/projects', 2500);
const mach = (px, schrift) => s.js(`(async()=>{await document.fonts.load('800 100px Gabarito');const i=new Image();i.src='data:image/svg+xml,'+encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" width="1024" height="1024" viewBox="0 0 1024 1024">'+${JSON.stringify(zeichen)}+'</svg>');await i.decode();
  const c=document.createElement('canvas');c.width=c.height=${px};const x=c.getContext('2d');x.scale(${px}/1024,${px}/1024);x.imageSmoothingQuality='high';x.fillStyle='#2F6DE0';x.fillRect(0,0,1024,1024);
  ${schrift ? `const k=.60;x.drawImage(i,512-512*k,430-512*k,1024*k,1024*k);x.fillStyle='#fff';x.textAlign='center';x.textBaseline='alphabetic';x.font='800 150px Gabarito';x.fillText('vibeFab',512,762);` : `const k=.92;x.drawImage(i,512-512*k,512-512*k,1024*k,1024*k);`}
  return [c.toDataURL('image/png'),document.fonts.check('800 100px Gabarito'),x.measureText('vibeFab').width]})()`);
for (const [px, schrift, name] of [[1024, true, 'icon-splash-1024.png'], [432, false, 'icon-maskable-432.png']]) { const [d, da, w] = await mach(px, schrift); if (!da) throw Error('Gabarito fehlt'); fs.writeFileSync(path.join(page, name), Buffer.from(d.split(',')[1], 'base64')); console.log(name, px, Math.round(w)); }
await s.zu?.(); process.exit(0);

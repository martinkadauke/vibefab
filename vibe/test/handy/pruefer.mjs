// Phone checker: runs vibeFab in headless Chromium at the size of a Galaxy S24 Ultra
// (412 × 760 CSS pixels with browser bar) and reports what goes wrong there: text that is cut off or sticks out of the view,
// buttons that are covered or too small to tap, overlapping texts, leftover English.
// Connection: ssh -N -L 9333:127.0.0.1:9333 root@<host> (Chromium in the container, see README "Phone checker").
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';

export const GERAETE = {
  s24: { width: 412, height: 760, deviceScaleFactor: 2, mobile: true },
  s24app: { width: 412, height: 860, deviceScaleFactor: 2, mobile: true },
  ipad: { width: 1194, height: 790, deviceScaleFactor: 1, mobile: true },
  pc: { width: 1440, height: 860, deviceScaleFactor: 1, mobile: false },
};
export const sleep = ms => new Promise(r => setTimeout(r, ms));

// An aborted check run left its page open: twelve of them rendered 3D in software and took six cores from the server for twenty minutes. Each page is kept in a list with its process;
// whoever opens the next one first closes all whose process no longer exists
const LISTE = path.join(os.tmpdir(), 'vibefab-pruefseiten.json');
const lebt = pid => { try { process.kill(pid, 0); return true; } catch (e) { return e.code === 'EPERM'; } }, liste = () => { try { return JSON.parse(fs.readFileSync(LISTE, 'utf8')); } catch { return {}; } };
async function aufraeumen(port, neu) { const l = liste(); for (const [id, pid] of Object.entries(l)) if (!lebt(pid)) { await fetch(`http://127.0.0.1:${port}/json/close/${id}`).catch(() => {}); delete l[id]; } if (neu) l[neu] = process.pid; fs.writeFileSync(LISTE, JSON.stringify(l)); }

// A test must change nothing: every writing request is intercepted, except to the projects in `darf` (own test projects only)
// or to paths in `auch`. Reason: a mistyped button once triggered a job in a real project.
export async function seite(geraet = 's24', { port = 9333, basis = 'http://127.0.0.1:8765', darf = [], auch = [] } = {}) {
  const t = await (await fetch(`http://127.0.0.1:${port}/json/new?about:blank`, { method: 'PUT' })).json(); await aufraeumen(port, t.id);
  const ws = new WebSocket(t.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r);
  let id = 0, offen = true; const wait = new Map(); const fehler = [];
  ws.onclose = () => { if (offen) { console.error('Die Verbindung zum Test-Browser ist weg. Startet vibeFab gerade neu?'); process.exit(13); } };          // (otherwise a test waits forever for an answer)
  ws.onmessage = e => {
    const m = JSON.parse(e.data);
    if (m.id && wait.has(m.id)) { wait.get(m.id)(m); wait.delete(m.id); }
    if (m.method === 'Runtime.exceptionThrown') { const x = m.params.exceptionDetails; fehler.push((x.exception?.description || x.text).slice(0, 300)); }
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') fehler.push('console: ' + m.params.args.map(a => a.value || a.description || '').join(' ').slice(0, 300));
    if (m.method === 'Fetch.requestPaused') {
      const p = m.params, u = new URL(p.request.url), pid = (u.pathname.match(/^\/p\/([0-9a-f]{20})\//) || [])[1];
      if (u.searchParams.get('was') === 'panne') { fehler.push('Panne: ' + String(u.searchParams.get('d')).slice(0, 300)); cdp('Fetch.fulfillRequest', { requestId: p.requestId, responseCode: 200, body: '' }); }          // (an error from a test does not belong in the server's error list)
      else if (s.halt) s.halt(p);
      else if (p.request.method === 'GET' || p.request.method === 'HEAD' || (pid && darf.includes(pid)) || auch.some(x => u.pathname.endsWith(x))) cdp('Fetch.continueRequest', { requestId: p.requestId });
      else { s.gesperrt.push(p.request.method + ' ' + u.pathname); cdp('Fetch.fulfillRequest', { requestId: p.requestId, responseCode: 403, responseHeaders: [{ name: 'Content-Type', value: 'application/json' }], body: Buffer.from('{"error":"Test: schreibt nichts"}').toString('base64') }); }
    }
    if (m.method === 'Page.javascriptDialogOpening') cdp('Page.handleJavaScriptDialog', { accept: true });
  };
  const cdp = (method, params = {}) => new Promise(r => { const i = ++id; wait.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const js = async code => {
    const r = await cdp('Runtime.evaluate', { expression: code, awaitPromise: true, returnByValue: true });
    if (r.result?.exceptionDetails) return 'JS-FEHLER ' + (r.result.exceptionDetails.exception?.description || r.result.exceptionDetails.text).slice(0, 300);
    return r.result?.result?.value;
  };
  const g = GERAETE[geraet];
  await cdp('Runtime.enable'); await cdp('Page.enable'); await cdp('Fetch.enable', { patterns: [{ urlPattern: basis + '/*' }] });
  await cdp('Emulation.setDeviceMetricsOverride', g);
  if (g.mobile) { await cdp("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 }); await cdp("Emulation.setScrollbarsHidden", { hidden: true }); }
  await cdp('Emulation.setLocaleOverride', { locale: 'de-DE' }); await cdp('Emulation.setFocusEmulationEnabled', { enabled: true });          // (it counts as frontmost, even if another test in the same browser is opening a page)
  await cdp('Page.addScriptToEvaluateOnNewDocument', { source: PRUEF });
  const s = {
    cdp, js, fehler, geraet, gesperrt: [],
    auf: async (pfad, warten = 1500) => { await cdp('Page.navigate', { url: /^(http|about:)/.test(pfad) ? pfad : basis + pfad }); await sleep(warten); },
    bis: async (ausdruck, max = 40000) => { const t0 = Date.now(); while (Date.now() - t0 < max) { const v = await js(ausdruck); if (v && !String(v).startsWith('JS-FEHLER')) return v; await sleep(300); } return false; },
    bild: async (datei, scale = 0.5) => { fs.mkdirSync(path.dirname(datei), { recursive: true }); const r = await cdp('Page.captureScreenshot', { format: 'png', clip: { x: 0, y: 0, width: g.width, height: g.height, scale: g.mobile ? scale * 2 : 1 } }); fs.writeFileSync(datei, Buffer.from(r.result.data, 'base64')); return datei; },
    // Tap like a finger, on the center of the first visible match (CSS selector or text)
    tipp: async (ziel, warten = 700) => {
      const p = await js(`__vp.punkt(${JSON.stringify(ziel)})`);
      if (!p) return false;
      if (g.mobile) { await cdp('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: p[0], y: p[1] }] }); await cdp('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] }); }
      else for (const type of ['mousePressed', 'mouseReleased']) await cdp('Input.dispatchMouseEvent', { type, x: p[0], y: p[1], button: 'left', clickCount: 1 });
      await sleep(warten); return true;
    },
    pruef: async () => JSON.parse(await js(`JSON.stringify(__vp.pruef())`) || '[]'),
    halt: null,          // (lokal.mjs: neue Seitendateien gegen den laufenden Server prüfen)
    zu: async () => { offen = false; await Promise.race([cdp('Page.close'), sleep(2000)]); ws.close(); },
  };
  return s;
}

// runs in the page
const PRUEF = `(()=>{
const EN=/\\b(the|and|with|your|this|that|show|hide|open|close|add|remove|delete|cancel|save|settings|project|part|parts|component|components|drawing|specifications|assembly|clearance|material|materials|status|search|find|loading|waiting|ready|needs|you|running|done|history|send|message|attach|download|upload|supplier|suppliers|order|print|printer|weight|size|view|front|back|top|left|right|bottom|all|none|not|yet|no|yes|new|edit|features|parametric|overview|cost|delivery|quantity|price|total|group|by|test|run|load|force|stress|safety|result|results|step|steps|tools|tool|review|approve|approved|checked|design|model|from|for|is|are|on|of|to|always|never|or|allow|orders|payments|today|days|country|state|shown|hidden|cores|idle|default|read|now|again|please|select|choose)\\b/i;
const DE=/[äöüß]|Not-Halt|\\b(der|die|das|und|mit|für|von|zu|im|am|ist|sind|nicht|kein|keine|alle|neu|auf|aus|ein|eine|noch|wird|hier|den|dem|bei|nach|oder|Teil|Teile)\\b/i;
const vis=e=>{if(!e.isConnected||!e.checkVisibility())return false;const c=getComputedStyle(e);if(c.visibility!=='visible'||c.display==='none'||+c.opacity<0.05)return false;const r=e.getBoundingClientRect();return r.width>1.5&&r.height>1.5};
const name=e=>{let s=e.tagName.toLowerCase();if(e.id)s+='#'+e.id;const k=typeof e.className==='string'?e.className:(e.className&&e.className.baseVal)||'';if(k)s+='.'+k.trim().split(/\\s+/).slice(0,3).join('.');const t=(e.getAttribute('aria-label')||e.title||e.innerText||e.placeholder||'').trim().replace(/\\s+/g,' ').slice(0,32);return s+(t?' «'+t+'»':'')};
const clipBox=e=>{let b=[0,0,innerWidth,innerHeight],n=e.parentElement,scrollX=false,scrollY=false;while(n&&n!==document.documentElement){const c=getComputedStyle(n);const hx=c.overflowX!=='visible',hy=c.overflowY!=='visible';if(hx||hy){const r=n.getBoundingClientRect();if(hx){b[0]=Math.max(b[0],r.left);b[2]=Math.min(b[2],r.right);if((c.overflowX==='auto'||c.overflowX==='scroll')&&n.scrollWidth>n.clientWidth+1)scrollX=true}if(hy){b[1]=Math.max(b[1],r.top);b[3]=Math.min(b[3],r.bottom);if((c.overflowY==='auto'||c.overflowY==='scroll')&&n.scrollHeight>n.clientHeight+1)scrollY=true}}if(c.position==='fixed')break;n=n.parentElement}return{b,scrollX,scrollY}};
const textRect=e=>{const rs=[];for(const n of e.childNodes)if(n.nodeType===3&&n.textContent.trim()){const r=document.createRange();r.selectNodeContents(n);for(const q of r.getClientRects())if(q.width>1&&q.height>1)rs.push(q)}return rs};
const oben=(x,y)=>document.elementFromPoint(x,y);
const mehrDa=e=>{for(let n=e,i=0;n&&i<4;i++,n=n.parentElement)if([...n.querySelectorAll('button')].some(b=>/^(Ganz|Alle) zeigen/.test((b.innerText||'').trim())))return true;return false};          // (mit Absicht gekürzt, der Rest ist einen Tipp entfernt)
const gehoert=(e,h)=>!!h&&(e===h||e.contains(h)||h.contains(e)&&!(getComputedStyle(h).pointerEvents!=='none'&&h!==e&&!h.contains(e)));
window.__vp={
 punkt(z){let l=[];try{l=[...document.querySelectorAll(z)]}catch(e){}
  if(!l.length)l=[...document.querySelectorAll('button,a,summary,label,[role=button],[role=tab],[role=menuitem],option,div,span,b')].filter(e=>(e.innerText||'').trim()===z||(e.getAttribute('aria-label')||e.title||'')===z);
  l=l.filter(vis);if(!l.length)return null;const e=l[0];e.scrollIntoView({block:'nearest',inline:'nearest'});const r=e.getBoundingClientRect();return[r.left+r.width/2,r.top+r.height/2]},
 pruef(){const out=[],W=innerWidth,H=innerHeight;const add=(art,e,was)=>out.push({art,wo:name(e),was});
  if(document.documentElement.scrollWidth>W+1)add('SEITE-ZU-BREIT',document.body,document.documentElement.scrollWidth+' > '+W);
  const modal=[...document.querySelectorAll('dialog:modal')].pop()||[...document.querySelectorAll('.vt-back,#vp,.vs-back,.sl,.ek,.wk-rahmen')].filter(vis).pop()||[...document.querySelectorAll('#tree')].filter(e=>vis(e)&&getComputedStyle(e).position==='absolute')[0]||document.body;const st=document.querySelector('.vs-seite:not([hidden])');const alle=[...modal.querySelectorAll('*')].filter(e=>{const r=e.getBoundingClientRect();return r.bottom>0&&r.top<H&&r.right>-W&&r.left<2*W&&vis(e)}).filter(e=>!st||modal!==document.body||st.contains(e)||!!e.closest('header.bar,nav.ptabs,.vs-unten')).filter(e=>!e.closest('#vc'));const texte=[];
  for(const e of alle){if(e.closest('svg')&&e.tagName!=='svg'&&e.tagName!=='text')continue;
   const c=getComputedStyle(e),cb=clipBox(e),b=cb.b;const rs=textRect(e);
   for(const r of rs){const sicht=r.right>b[0]&&r.left<b[2]&&r.bottom>b[1]&&r.top<b[3];if(!sicht)continue;
    const mx=(Math.max(r.left,b[0])+Math.min(r.right,b[2]))/2,my=(Math.max(r.top,b[1])+Math.min(r.bottom,b[3]))/2;const h=oben(mx,my);const da=h&&(h===e||e.contains(h)||h.contains(e));if(!da&&(c.pointerEvents!=='none'||h&&h.closest('.vr-box,.vx-bar,.vs-unten,.vs-blatt,.wk-karte')))continue;
    const er=e.getBoundingClientRect();const selbst=c.overflowX!=='visible';const L=selbst?Math.max(b[0],er.left):b[0],R=selbst?Math.min(b[2],er.right):b[2];
    if((r.right>R+1.5||r.left<L-1.5)&&!cb.scrollX&&!mehrDa(e)){const ell=c.textOverflow==='ellipsis'||[...(function*(){let n=e;for(let i=0;i<4&&n;i++,n=n.parentElement)yield n})()].some(n=>getComputedStyle(n).textOverflow==='ellipsis');add(ell?'gekürzt':'ABGESCHNITTEN',e,'„'+(e.innerText||e.textContent||"").trim().replace(/\\s+/g,' ').slice(0,60)+'“ '+Math.round(Math.max(r.right-R,L-r.left))+' px')}
    else if((r.bottom>b[3]+2||r.top<b[1]-2)&&!cb.scrollY&&b[3]<H-1)add('UNTEN-ABGESCHNITTEN',e,'„'+(e.innerText||e.textContent||"").trim().slice(0,50)+'“');
    const zu=c.overflowY!=='visible';texte.push({e,r:{left:Math.max(r.left,L),right:Math.min(r.right,R),top:Math.max(r.top,b[1],zu?er.top:-1e9),bottom:Math.min(r.bottom,b[3],zu?er.bottom:1e9)}});if(parseFloat(c.fontSize)<11)add('winzig',e,c.fontSize+' „'+(e.innerText||e.textContent||"").trim().slice(0,30)+'“')}
   if(e.tagName==='BUTTON'&&(c.borderTopStyle==='outset'||/^rgb\\((239, 239, 239|107, 107, 107)\\)$/.test(c.backgroundColor)))add('ROHER KNOPF',e,'sieht aus wie vom Browser, nicht wie von vibeFab');
   if(rs.length){const t=e.innerText?(e.innerText||e.textContent||"").trim():'';if(t.length>2&&t!=='STEP'&&EN.test(t)&&!DE.test(t)&&!e.closest('[data-en-ok],pre,code,.msg'))add('englisch',e,'„'+t.replace(/\\s+/g,' ').slice(0,70)+'“')}
   if(e.matches('button,a[href],input,select,textarea,summary,[role=button],[role=tab],[role=menuitem]')&&!e.disabled&&c.pointerEvents!=='none'){const r=e.getBoundingClientRect();const l=Math.max(r.left,b[0]),ri=Math.min(r.right,b[2]),t=Math.max(r.top,b[1]),bo=Math.min(r.bottom,b[3]);if(ri-l<2||bo-t<2)continue;
    if(!cb.scrollX&&(r.right>b[2]+2||r.left<b[0]-2))add('KNOPF-RAGT-RAUS',e,Math.round(r.left)+'…'+Math.round(r.right)+' in '+Math.round(b[0])+'…'+Math.round(b[2]));
    let frei=0,von=null;const P=[[.5,.5],[.15,.5],[.85,.5],[.5,.2],[.5,.8]];for(const[p,q]of P){const h=oben(l+(ri-l)*p,t+(bo-t)*q);if(h&&(h===e||e.contains(h)||(h.contains(e)&&h!==document.body&&h!==document.documentElement)||(h.tagName==='LABEL'&&h.control===e)||(e.labels&&[...e.labels].some(x=>x.contains(h)))))frei++;else von=h}
    const klebt=von&&cb.scrollY&&(()=>{for(let n=von;n&&n!==document.body;n=n.parentElement){const p=getComputedStyle(n).position;if(p==='sticky'||p==='fixed')return true}return false})();if(frei<=3&&!klebt&&!(von&&von.closest('.vp-fuss')&&!e.closest('.vp-fuss')))add(frei===0?'VERDECKT':'teils verdeckt',e,'von '+(von?name(von):'nichts'));
    if((r.width<34||r.height<30)&&!(e.tagName==='A'&&c.display==='inline')&&e.type!=='checkbox'&&e.type!=='radio'&&e.type!=='range')add('zu klein',e,Math.round(r.width)+'×'+Math.round(r.height))}}
  for(let i=0;i<texte.length;i++)for(let j=i+1;j<texte.length;j++){const A=texte[i],B=texte[j];if(A.e===B.e||A.e.contains(B.e)||B.e.contains(A.e))continue;const x=Math.min(A.r.right,B.r.right)-Math.max(A.r.left,B.r.left),y=Math.min(A.r.bottom,B.r.bottom)-Math.max(A.r.top,B.r.top);if(x>3&&y>4)add('TEXT-AUF-TEXT',A.e,'mit '+name(B.e))}
  const seen=new Set();return out.filter(o=>{const k=o.art+o.wo+o.was;if(seen.has(k))return false;seen.add(k);return true})}
};})()`;

export function melden(name, liste, { still = ['gekürzt'] } = {}) {
  const z = {}; for (const f of liste) (z[f.art] ||= []).push(f);
  console.log(`\n== ${name}: ${liste.length ? Object.entries(z).map(([k, v]) => `${k} ${v.length}`).join(' · ') : 'sauber'}`);
  for (const [k, v] of Object.entries(z)) if (!still.includes(k)) for (const f of v.slice(0, 14)) console.log(`   ${k}: ${f.wo} — ${f.was}`);
}

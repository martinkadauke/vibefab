// Builds v10/page/vibe-icons.js: the line icons from Lucide (ISC) plus a few of our own for design work.
// Usage:  node vibe/icons/bauen.mjs <path to node_modules/lucide-react>
// New icon: add the name (https://lucide.dev/icons) under NAMEN below, rebuild. New character → icon: ZEICHEN.
import fs from 'node:fs'; import path from 'node:path'; import { fileURLToPath, pathToFileURL } from 'node:url';
const hier = path.dirname(fileURLToPath(import.meta.url)), lucide = path.join(process.argv[2] || '', 'dist/esm/icons');

// Characters that appear in texts (own, from the agent, from older projects) → icon
const ZEICHEN = {
  '⚠': 'triangle-alert', '🎤': 'mic', '✕': 'x', '✖': 'x', '✗': 'x', '❌': 'x', '🪚': 'fraese', '📐': 'drafting-compass', '📎': 'paperclip', '✓': 'check', '✔': 'check', '⏳': 'loader-circle', '⌛': 'loader-circle',
  '✅': 'circle-check', '🟩': 'circuit-board', '💡': 'lightbulb', '✨': 'zap', '🧭': 'compass', '🖨': '3d-druck', '🔗': 'link', '⛔': 'ban', '🚫': 'ban', '🎨': 'palette', '🖐': 'hand', '✋': 'hand', '👋': 'hand', '🏭': 'factory',
  '↻': 'refresh-cw', '🔄': 'refresh-cw', '🔁': 'refresh-cw', '📋': 'clipboard-list', '▶': 'play', '↗': 'arrow-up-right', '✏': 'pencil', '🎚': 'sliders-horizontal', '➤': 'send', '👆': 'pointer', '👉': 'arrow-right', '👇': 'arrow-down', '🛒': 'shopping-cart',
  '🔀': 'shuffle', '📄': 'file-text', '📃': 'file-text', '📑': 'file-text', '🗑': 'trash-2', '↩': 'undo-2', '↶': 'undo-2', '↷': 'redo-2', '↔': 'move-horizontal', '↕': 'move-vertical', '⬇': 'arrow-down', '⬆': 'arrow-up', '➡': 'arrow-right', '⬅': 'arrow-left',
  '🧰': 'hammer', '🔨': 'hammer', '🛠': 'wrench', '🔧': 'wrench', '🔩': 'bolt', '⌄': 'chevron-down', '🧪': 'flask-conical', '🕘': 'history', '💶': 'euro', '💰': 'euro', '⚙': 'settings', '🧩': 'puzzle', '📝': 'notebook-pen', '✍': 'pen-line', '◐': 'contrast',
  '🧊': 'box', '📌': 'pin', '📍': 'map-pin', '🖼': 'image', '⏱': 'timer', '⚖': 'weight', '🗄': 'archive', '🧮': 'cpu', '↺': 'rotate-ccw', '💥': 'circle-alert', '❗': 'circle-alert', '❓': 'circle-help', '❔': 'circle-help', '🪜': 'list-ordered', '✥': 'move',
  '⇄': 'arrow-left-right', '📦': 'package', '🤖': 'bot', '🛡': 'shield', 'ⓘ': 'info', 'ℹ': 'info', '💪': 'biceps-flexed', '🧾': 'receipt', '⚡': 'zap', '🎛': 'sliders-vertical', '🗜': 'cog', '🎯': 'crosshair', '📁': 'folder', '📂': 'folder', '🟥': 'square',
  '🪄': 'wand-sparkles', '🧵': 'disc-3', '📷': 'camera', '📸': 'camera', '📤': 'upload', '📥': 'download', '💾': 'save', '⏹': 'circle-stop', '⏸': 'pause', '🕒': 'clock', '🕐': 'clock', '⏰': 'clock', '😴': 'moon', '🌙': 'moon', '☀': 'sun', '🔎': 'search', '🔍': 'search', '📱': 'smartphone',
  '🔌': 'plug', '🔋': 'battery-medium', '🔥': 'flame', '❄': 'snowflake', '💧': 'droplets', '🌡': 'thermometer', '📏': 'ruler', '🔒': 'lock', '🔓': 'lock-open', '🔑': 'key', '🏠': 'house', '🚀': 'rocket', '⭐': 'star', '🎉': 'party-popper', '👍': 'thumbs-up', '👎': 'thumbs-down', '❤': 'heart',
  '🙂': 'smile', '😊': 'smile', '😀': 'smile', '😄': 'smile', '😉': 'smile', '🟢': 'circle-check', '🔴': 'circle-alert', '🟡': 'circle-alert', '🟠': 'circle-alert', '📊': 'chart-column', '📈': 'trending-up', '🔔': 'bell', '👀': 'eye', '👁': 'eye', '💬': 'message-circle', '🔊': 'volume-2', '🎵': 'music',
  '🐛': 'bug', '✂': 'scissors', '🏷': 'tag', '📚': 'boxes', '🌲': 'tree-pine', '🌳': 'tree-pine', '🪵': 'tree-pine', '🐦': 'bird', '🐱': 'cat', '🐈': 'cat', '🐶': 'dog', '🐟': 'fish', '🚗': 'car', '⌨': 'keyboard', '🖥': 'monitor', '💻': 'monitor', '🖱': 'mouse-pointer-click', '🎮': 'gamepad-2', '🧲': 'magnet', '⚓': 'anchor', '🏰': 'castle', '👑': 'crown', '🌸': 'flower',
  '🎁': 'gift', '🔦': 'lamp', '🚪': 'door-open', '📡': 'radio', '🧱': 'blocks', '🎬': 'video', '🎥': 'video', '🔬': 'search',
  '◜': 'e-rundung', '◺': 'e-fase', '◎': 'circle-dot', '▢': 'e-huelle', '╱': 'slash', '◠': 'spline', '〰': 'spline', '▭': 'rectangle-horizontal', '◯': 'circle', '◒': 'cylinder'
};
// Names that the code and the agent's plan use directly
const NAMEN = `cloud arrow-left arrow-right arrow-up arrow-down arrow-up-from-line arrow-down-to-line chevron-left chevron-right chevron-up chevron-down ellipsis list eye eye-off plus minus copy x menu box boxes layers printer drill zap circuit-board
 shopping-cart hammer wrench cog cable cpu battery-medium plug unplug power lightbulb lamp lamp-desk hand camera webcam circle-dot package shield ruler move rotate-cw rotate-ccw rotate-3d thermometer droplets fan wind air-vent music volume-1 volume-2 volume-x
 monitor smartphone tablet key lock lock-open house tree-pine leaf bird car ship plane rocket sword crown castle flower utensils bed door-open magnet link pin anchor grip gauge scan scan-line armchair bike tv gamepad-2 keyboard speaker clock timer heart star gift
 book-open calculator external-link maximize memory-stick nut orbit paw-print cat dog fish blocks component cylinder pyramid cone torus cuboid circle square triangle ruler pencil pencil-ruler pen-tool send play pause skip-forward skip-back circle-stop settings sliders-horizontal info compass factory paperclip image file-text folder save trash-2
 snowflake sun moon flame wifi wifi-off bluetooth nfc radio hourglass flask-conical disc-3 weight history search tag scissors slice combine diameter video usb hard-drive server activity bell bug wallet receipt mic palette party-popper loader-circle weight laptop bell-off bell-ring share-2`.split(/\s+/);

const eigene = {
  // a loop around something: circle it in 3D
  'lasso': '<path d="M3.704 14.467A10 8 0 0 1 2 10a10 8 0 0 1 20 0 10 8 0 0 1-10 8 10 8 0 0 1-5.181-1.158"/><path d="M7 22a5 5 0 0 1-2-3.994"/><circle cx="5" cy="16" r="2"/>',
  'e-rundung': '<path d="M4 20v-8a8 8 0 0 1 8-8h8"/><path d="M4 4h.01"/>',
  'e-fase': '<path d="M4 20v-8l8-8h8"/><path d="M4 4h.01"/>',
  'e-huelle': '<rect width="18" height="18" x="3" y="3" rx="2"/><rect width="8" height="8" x="8" y="8" rx="1"/>',
  // Layers stacked under a nozzle: 3D printing (Lucide only has the paper printer)
  // a blower fan and a shop vacuum (at the mill)
  'geblaese': '<path d="M2 6h10l3 1.5v3L12 12H8v8H4v-8H2z"/><path d="M18.5 6.5 22 5"/><path d="M18.5 9H22"/><path d="m18.5 11.5 3.5 1.5"/>',
  'sauger': '<path d="M2 18v-3.5a5 5 0 0 1 10 0V18z"/><circle cx="4.5" cy="19.5" r="1.5"/><circle cx="9.5" cy="19.5" r="1.5"/><path d="M10 11c3.5-1 2.500-8 6-8s3 4 3 8v8"/><path d="M16 21h6"/>',
  // a graphics card with two fans (this Lucide version has none yet)
  'gpu': '<path d="M2 4v17"/><rect x="5" y="6" width="17" height="11" rx="2"/><circle cx="10" cy="11.5" r="2.4"/><circle cx="17" cy="11.5" r="2.4"/><path d="M7 17v3h7v-3"/>',
  // Light in a box: the lamp in the printer's build chamber
  'kastenlicht': '<rect x="2.5" y="2.5" width="19" height="19" rx="2.5"/><path d="M12 2.5V6"/><path d="M7.5 11a4.5 4.5 0 0 1 9 0z"/><path d="M12 14.5v2.5"/><path d="m8 14.5-1.2 2"/><path d="m16 14.5 1.2 2"/>',
  // a spindle with a cutter in a pocket (Lucide only has the cordless drill): sibling of the 3D printing icon
  'fraese': '<path d="M7 2h10v5l-2 2H9L7 7z"/><path d="M9.75 9v7L12 18.25 14.25 16V9"/><path d="m9.75 14 4.5-2.75"/><path d="M2 17h4v4.5h12V17h4"/>',
  // a spoilboard: thick plate with countersunk screws, the workpiece goes on top
  'opferstueck': '<path d="M2.5 14h19v6h-19z"/><path d="M4.5 14 6 16l1.5-2"/><path d="M16.5 14 18 16l1.5-2"/><path d="M7.5 10.5h9V14h-9z"/><path d="M12 3v4.5"/><path d="m10 5.5 2 2 2-2"/>',
  '3d-druck': '<path d="M9 2h6v4l-3 3-3-3z"/><path d="M7 13h10"/><path d="M5 17h14"/><path d="M3 21h18"/>'
};
const lade = async n => {
  const f = path.join(lucide, n + '.js'); if (!fs.existsSync(f)) throw Error('Lucide kennt „' + n + '“ nicht');
  const q = fs.readFileSync(f, 'utf8'), m = q.match(/createLucideIcon\("[^"]+", (\[[\s\S]*\])\);/); if (!m) { const v = q.match(/default \} from '\.\/([^']+)\.js'/); if (v) return lade(v[1]); throw Error('nicht lesbar: ' + n); }
  return Function('return ' + m[1])().map(([t, a]) => '<' + t + Object.entries(a).filter(([k]) => k !== 'key').map(([k, v]) => ' ' + k + '="' + v + '"').join('') + '/>').join('');
};
const alle = [...new Set([...Object.values(ZEICHEN), ...NAMEN])].filter(n => !eigene[n]).sort(), bilder = {};
for (const n of alle) bilder[n] = await lade(n);
Object.assign(bilder, eigene);
const version = JSON.parse(fs.readFileSync(path.join(process.argv[2], 'package.json'), 'utf8')).version;
const kopf = fs.readFileSync(path.join(hier, 'vibe-icons.vorlage.js'), 'utf8');
const aus = kopf.replace('/*VERSION*/', version).replace('/*ZEICHEN*/{}', JSON.stringify(ZEICHEN)).replace('/*BILDER*/{}', '{\n' + Object.entries(bilder).map(([k, v]) => "    '" + k + "': '" + v + "'").join(',\n') + '\n  }');
fs.writeFileSync(path.join(hier, '../../v10/page/vibe-icons.js'), aus);
console.log(Object.keys(bilder).length + ' Icons, ' + Object.keys(ZEICHEN).length + ' Zeichen, ' + Math.round(aus.length / 1024) + ' kB');

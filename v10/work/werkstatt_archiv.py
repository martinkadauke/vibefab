"""vibeFab: the archive of everything the owner's printers printed, with the option to change the filaments, re-slice, and send them to the slicer, as a button.

Read only, from these places:
  NAS 3DPrint/history/<year>/<month>/   print files (.3mf) and films; werkstatt_aufnahme files them at the end of each print (formerly a Home Assistant automation)
      .bambu-history/archiv.json        which file belongs to which print, and when it began
      .bambu-history/beobachtung.jsonl  every change of the X2D's state: each print with its pauses and its end, also those without a file
  NAS Projects/                         where the print file (or the shape) of a print lies that the archive has not got, found by its name
  DATA/werkstatt/gedruckt.json          what vibeFab saw itself over its own line to the printer (beobachten, druck_fertig): also when Home Assistant is away
An entry is one thing with all its runs. What was read of a file stays in DATA/werkstatt/archiv.json; only new and changed files are opened
again, in the background (auffrischen), never while a page waits.

  stand(suche, ab, n)       the tiles              druck(id)      one entry in full             bild(id, art)   its picture
  slicer(id), netz(id, t)   its parts, the way the slicer takes a project's                     gelegt(...)     the same parts as STL on the bed
  laeufe()                  the X2D's prints for the consumption (werkstatt_verbrauch)          http(h, sub, q) film, file, the slicer on a print
  gedruckt(pid, teile)      how often each part of a project was printed                        druck_fertig(…) a print is over, told by the printer's part
File names, titles and descriptions in the print files are other people's text: shown, never followed."""
import datetime
import hashlib
import html
import json
import math
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from urllib.parse import quote

import werkstatt_ablage as ABLAGE
import werkstatt_drucker as DR
import werkstatt_vibemill as V
import werkstatt_worte as WORTE

HIER = Path(__file__).resolve().parent
DATA = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt'
INDEX, EIGEN, SEHEN, BILDER, NETZE = DATA / 'archiv.json', DATA / 'gedruckt.json', DATA / 'druck_laeuft.json', ABLAGE.zwischen('archiv-bilder'), ABLAGE.zwischen('archiv-netze')
HISTORY = '3DPrint/history'
FASSUNG = 1          # (what lies_datei reads changed: count up, every file is read once more)
ID = re.compile(r'[0-9a-f]{12}')
SYSTEM = re.compile(r'filament_drying|auto_cali|calibrate_|calibration', re.I)          # (the printer's own jobs are no prints)
_lock, _bau = threading.RLock(), threading.Lock()
_lage = {'t': 0, 'e': [], 'nach': {}, 'laeufe': [], 'baut': None, 'laeuft': False}
_merk, _platte, _name, _seh = {}, {}, {}, {}
_malen = threading.Semaphore(2)

# ---------------------------------------------------------------- filaments: Bambu's numbers, families, colours
PROFILE = dict(p.split('=') for p in (
    'GFA00=Bambu PLA Basic|GFA01=Bambu PLA Matte|GFA02=Bambu PLA Metal|GFA05=Bambu PLA Silk|GFA06=Bambu PLA Silk+|GFA07=Bambu PLA Marble|GFA08=Bambu PLA Sparkle|GFA09=Bambu PLA Tough|'
    'GFA10=Bambu PLA Tough+|GFA11=Bambu PLA Aero|GFA12=Bambu PLA Glow|GFA13=Bambu PLA Dynamic|GFA15=Bambu PLA Galaxy|GFA16=Bambu PLA Wood|GFA17=Bambu PLA Translucent|GFA18=Bambu PLA Lite|'
    'GFA19=Bambu PLA Pure|GFA50=Bambu PLA-CF|GFB00=Bambu ABS|GFB01=Bambu ASA|GFB02=Bambu ASA-Aero|GFB50=Bambu ABS-GF|GFB51=Bambu ASA-CF|GFB60=PolyLite ABS|GFB61=PolyLite ASA|GFB98=ASA|GFB99=ABS|'
    'GFC00=Bambu PC|GFC01=Bambu PC FR|GFC99=PC|GFG00=Bambu PETG Basic|GFG01=Bambu PETG Translucent|GFG02=Bambu PETG HF|GFG03=Bambu PETG Matte|GFG50=Bambu PETG-CF|GFG60=PolyLite PETG|'
    'GFG96=PETG HF|GFG97=PCTG|GFG98=PETG-CF|GFG99=PETG|GFL00=PolyLite PLA|GFL01=PolyTerra PLA|GFL03=eSUN PLA+|GFL04=Overture PLA|GFL05=Overture Matte PLA|GFL06=Fiberon PETG-ESD|GFL50=Fiberon PA6-CF|'
    'GFL51=Fiberon PA6-GF|GFL52=Fiberon PA12-CF|GFL53=Fiberon PA612-CF|GFL54=Fiberon PET-CF|GFL55=Fiberon PETG-rCF|GFL95=PLA High Speed|GFL96=PLA Silk|GFL98=PLA-CF|GFL99=PLA|GFN03=Bambu PA-CF|'
    'GFN04=Bambu PAHT-CF|GFN05=Bambu PA6-CF|GFN06=Bambu PPA-CF|GFN08=Bambu PA6-GF|GFN98=PA-CF|GFN99=PA|GFS00=Bambu Support W|GFS01=Bambu Support G|GFS02=Bambu Support PLA|GFS03=Bambu Support PA/PET|'
    'GFS04=Bambu PVA|GFS05=Bambu Support PLA/PETG|GFS06=Bambu Support ABS|GFS99=PVA|GFSNL02=SUNLU PLA Matte|GFSNL03=SUNLU PLA+|GFSNL04=SUNLU PLA+ 2.0|GFSNL05=SUNLU Silk PLA+|GFSNL06=SUNLU PLA Marble|'
    'GFSNL07=SUNLU Wood PLA|GFSNL08=SUNLU PETG|GFT01=Bambu PET-CF|GFT02=Bambu PPS-CF|GFU00=Bambu TPU 95A HF|GFU01=Bambu TPU 95A|GFU02=Bambu TPU for AMS|GFU03=Bambu TPU 90A|GFU04=Bambu TPU 85A|'
    'GFU98=TPU for AMS|GFU99=TPU').split('|'))          # (read from Bambu Studio's own profiles; the generic ones without the word Generic)
MATT, SEIDE = {'GFG03', 'GFA01', 'GFL01', 'GFL05', 'GFSNL02'}, {'GFA05', 'GFA06', 'GFL96', 'GFSNL05'}
VORGABE = '#00AE42'          # (Bambu Studio's green for a filament nobody gave a colour)
FARBEN = (('schwarz', '#101010 #1c1f22'), ('weiß', '#FFFFFF #F2F2EE'), ('grau', '#898989 #6a6e72'), ('silber', '#BCC0C4'), ('rot', '#C62828 #F72323 #8E1B1B'), ('orange', '#F27A1A #FF8040 #F75403'),
          ('gelb', '#FFD00B #FFF144 #F4C400'), ('gold', '#C9A227'), ('grün', '#2E8B3D #00AE42 #057748 #5B8C2A'), ('hellgrün', '#7ED957 #00FF40'), ('türkis', '#1AA6A6 #40E0D0'), ('blau', '#2850E0 #0085D5 #1F2F7A'),
          ('hellblau', '#B9D9EB #7FC4F0'), ('lila', '#A03CF7 #6B3FA0'), ('rosa', '#FF80C0 #F65973 #EEAECD'), ('braun', '#7C4B00 #8B5A2B #4E3220'), ('beige', '#D5B6A4 #E3CFA8 #C8B28C #F2EBDD'))


def stoff(idx, typ, roh=''):
    """the kind as the stock and the slicer name it (werkstatt_x2d.FILAMENTS): 'PETG Matte', 'PLA', 'ASA' …"""
    t = str(typ or '').upper().strip()
    if re.match(r'(PAHT|PA|PPA)', t):
        return ('PA6-CF' if t.startswith('PA6') and not t.startswith('PA612') else 'PA-CF') if re.search('CF|GF', t) else 'PA'
    if t in ('PETG', 'PLA') and (idx in MATT or (str(idx).endswith('99') and 'matt' in roh.lower())):
        return t + ' Matte'
    if idx in SEIDE:
        return 'PLA Silk'
    if t in ('PETG-CF', 'PLA-CF', 'PET-CF'):
        return t
    return next((k for k in ('TPU', 'PLA', 'PETG', 'PCTG', 'ABS', 'ASA', 'PC') if t.startswith(k)), t or 'PETG')


def familie(s):
    """what may stand for each other when a print is matched to a spool: matt, silk or glossy, but never with fibre for without"""
    return re.sub(' (Matte|Silk)$', '', str(s or ''))


def lab(farbe):
    """#rrggbb -> CIE Lab (D65)"""
    def linear(c):
        c /= 255
        return c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4
    r, g, b = (linear(int(farbe[i:i + 2], 16)) for i in (1, 3, 5))
    xyz = ((.4124564 * r + .3575761 * g + .1804375 * b) / .95047, .2126729 * r + .7151522 * g + .0721750 * b, (.0193339 * r + .1191920 * g + .9503041 * b) / 1.08883)
    x, y, z = (t ** (1 / 3) if t > 216 / 24389 else (24389 / 27 * t + 16) / 116 for t in xyz)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def ciede2000(p, q):
    """how different two Lab colours look: 1 is just visible, black to white 100"""
    (l1, a1, b1), (l2, a2, b2) = p, q
    cm = (math.hypot(a1, b1) + math.hypot(a2, b2)) / 2
    g = .5 * (1 - math.sqrt(cm ** 7 / (cm ** 7 + 25 ** 7)))
    a1, a2 = a1 * (1 + g), a2 * (1 + g)
    c1, c2 = math.hypot(a1, b1), math.hypot(a2, b2)
    h1, h2 = (math.degrees(math.atan2(b, a)) % 360 if a or b else 0 for a, b in ((a1, b1), (a2, b2)))
    dh = 0 if not c1 * c2 else (h2 - h1 + 180) % 360 - 180 if abs(h2 - h1) != 180 else h2 - h1
    dl, dc, dH = l2 - l1, c2 - c1, 2 * math.sqrt(c1 * c2) * math.sin(math.radians(dh) / 2)
    lm, cm = (l1 + l2) / 2, (c1 + c2) / 2
    hm = h1 + h2 if not c1 * c2 else (h1 + h2) / 2 if abs(h1 - h2) <= 180 else (h1 + h2 + 360) / 2 if h1 + h2 < 360 else (h1 + h2 - 360) / 2
    t = 1 - .17 * math.cos(math.radians(hm - 30)) + .24 * math.cos(math.radians(2 * hm)) + .32 * math.cos(math.radians(3 * hm + 6)) - .2 * math.cos(math.radians(4 * hm - 63))
    sl, sc, sh = 1 + .015 * (lm - 50) ** 2 / math.sqrt(20 + (lm - 50) ** 2), 1 + .045 * cm, 1 + .015 * cm * t
    rt = -2 * math.sqrt(cm ** 7 / (cm ** 7 + 25 ** 7)) * math.sin(math.radians(60 * math.exp(-((hm - 275) / 25) ** 2)))
    return math.sqrt((dl / sl) ** 2 + (dc / sc) ** 2 + (dH / sh) ** 2 + rt * dc / sc * dH / sh)


def abstand(a, b):
    return ciede2000(lab(a), lab(b)) if a and b else None


_palette = [(n, lab(h)) for n, l in FARBEN for h in l.split()]


def farbname(farbe):
    """the colour in one word, for display and for the search"""
    if not farbe:
        return ''
    w = lab(farbe)
    return min(_palette, key=lambda p: ciede2000(p[1], w))[0]


# ---------------------------------------------------------------- names
NACH = {'links', 'rechts', 'matt', 'glatt', 'textur', 'texturiert', 'langsam', 'schwarz', 'weiss', 'weiß', 'grau', 'rot', 'gelb', 'blau', 'gold', 'lila', 'rosa', 'braun', 'beige', 'silber', 'gruen', 'grün', 'oliv'}          # (after the material they belong to it)
_MAT = r'(?:PLA|PETG|PCTG|TPU|ABS|ASA|PAHT|PA|PC|PVA)\d*(?:-?(?:CF|GF))?'
TECHNIK = re.compile(r'(?:x2d-)?%s(?:[-+][\wäöüß]+)*|X2D(?:-(?:links|rechts|2-Duesen)(?:-0\.\d)?)?|A1|P1S|D0[2468]|DUESE[\d.]+|fach\d|[\d.]+nozzle|0\.[24568]|\d[\d.]*mm|\d+h\d*(?:min)?|\d+min|\d+m|\d*h\d\d|print|platziert|'
                     r'MIT-Spuelturm|OHNE-Turm|turm|\d+duesen' % _MAT, re.I)
PROFILNAME = re.compile(r'\W*\d[\d.,]*\s*mm\s*(?:layer|层高)', re.I)
KURZNAME = re.compile(r'(\d\d)-([A-Za-z0-9]{2,})-([A-Z0-9]{2,8})(?:-([A-Za-z0-9]{1,8}))?_([\w-]+)')          # (the owner's rule for print files: NN-Teil-MAT[-Zusatz]_Projekt)


def ohne_endung(n):
    return re.sub(r'(?:\.gcode)?(?:\.3mf)?$', '', re.sub(r'\.3mf$', '', str(n or '').strip(), flags=re.I), flags=re.I).strip()


def schlicht(n):
    """a name as a key: only its letters and digits"""
    return re.sub(r'[\W_]+', '', unicodedata.normalize('NFKC', ohne_endung(n)).casefold())


def _um(s):
    """'Rand Fuesse' -> 'Rand Füße'. Only for names in the owner's own way of writing (German); one from MakerWorld keeps its 'Blue'"""
    return WORTE.umlaute(s)


def lesbar(roh):
    """(name, project) out of a job's raw name: without material, nozzle, layer height, time and ending"""
    n = ohne_endung(roh)
    k = KURZNAME.fullmatch(n)
    if k:
        teil = re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', k[2])
        return _um(' '.join(x for x in (teil, k[4] or '') if x)), k[5].replace('_', ' ')
    teile = [re.sub(r'\.(?:stl|step|stp|obj)$', '', t.strip(), flags=re.I) for t in n.split(' + ')]
    if len(teile) > 1:
        erst, rest = lesbar(teile[0])[0], len(set(teile)) - 1
        return erst + (' und %d weitere' % rest if rest else ' ×%d' % len(teile)), ''
    n = re.sub(r'_plate_\d+$', '', teile[0])
    if PROFILNAME.match(n):          # (MakerWorld sends the name of the print profile)
        return 'Ohne Namen', ''
    if ' ' in n or '_' not in n:
        return n[:1].upper() + n[1:], ''
    out, fort = [], False
    for t in n.split('_'):
        fort = bool(TECHNIK.fullmatch(t)) or (fort and (t.lower() in NACH or t.replace('.', '').isdigit()))
        if not fort and t:
            out.append(re.sub(r'(?<=\w)-(?=\w)', ' ', t))
    s = _um(' '.join(out) or n)
    return s[:1].upper() + s[1:], ''


# ---------------------------------------------------------------- one print file
MUSTER = {'alignedrectilinear': 'zig-zag', 'rectilinear': 'zig-zag', 'line': 'zig-zag', 'monotonic': 'zig-zag'}
PLATTEN = {'Textured PEI Plate': 'textur', 'High Temp Plate': 'glatt', 'Supertack Plate': 'super', 'Engineering Plate': 'technik', 'Cool Plate': 'kalt'}


def _zahl(x, sonst=0.0):
    m = re.match(r'\s*(-?\d+(?:\.\d+)?)', str(x if x is not None else ''))
    return float(m[1]) if m else sonst


def lies_datei(pfad):
    """what the index keeps of a print file (about 10 ms): time, grams per filament, settings in the slicer's words, names, what is in it"""
    with zipfile.ZipFile(pfad) as z:
        da = {i.filename: i.file_size for i in z.infolist()}
        p = ET.fromstring(z.read('Metadata/slice_info.config')).find('plate')
        kopf = {x.get('key'): x.get('value') or '' for x in p.findall('metadata')}
        try:
            j = json.loads(z.read('Metadata/project_settings.config'))
        except (KeyError, ValueError):
            j = {}
        with z.open('3D/3dmodel.model') as f:
            modell = f.read(400_000).decode('utf-8', 'replace')
        nr = int(_zahl(kopf.get('index'), 1))
        try:
            hoch = max((o.get('z') or 0) for o in json.loads(z.read('Metadata/plate_%d.json' % nr)).get('bbox_objects') or [{}])
        except (KeyError, ValueError, TypeError):
            hoch = 0
    w = lambda k, sonst='': str((j.get(k) or [sonst])[0] if isinstance(j.get(k), list) else j.get(k, sonst))
    meta = {k: html.unescape(html.unescape(v)).strip() for k, v in re.findall(r'<metadata name="(Title|Designer|ProfileTitle)">([^<]*)', modell)}
    zwei, karte = ',' in kopf.get('nozzle_diameters', ''), kopf.get('filament_maps', '').split()
    fil = []
    for f in p.findall('filament'):
        n, farbe = int(_zahl(f.get('id'), 1)), str(f.get('color') or '')[:7].upper()
        duese = (int(_zahl(karte[n - 1], 1)) if len(karte) >= n else int(_zahl(f.get('group_id'))) + 1) if zwei else 0
        fil.append(dict(n=n, idx=f.get('tray_info_idx') or '', typ=f.get('type') or '', farbe=farbe if re.fullmatch(r'#[0-9A-F]{6}', farbe) else '', g=round(_zahl(f.get('used_g')), 2), m=round(_zahl(f.get('used_m')), 2), duese=duese))
    stuetz, rand, muster = w('support_type'), w('brim_type'), w('sparse_infill_pattern', 'grid')
    drucker = re.search(r'\b(X2D|A1 mini|A1|A2L|P1P|P1S|P2S|X1 Carbon|X1C|X1E|X1|H2D Pro|H2D|H2S|H2C)\b', w('printer_settings_id') or w('printer_model'))
    return dict(platte=nr, min=round(_zahl(kopf.get('prediction')) / 60, 1), gramm=round(_zahl(kopf.get('weight')), 2), fil=fil, teile=list(dict.fromkeys(o.get('name') or '' for o in p.findall('object')))[:40],
                anzahl=len(p.findall('object')), titel=meta.get('Title', '')[:160], von=meta.get('Designer', '')[:80], profil=meta.get('ProfileTitle', '')[:160], drucker=drucker[1].replace('X1 Carbon', 'X1C') if drucker else '',
                duese=_zahl(kopf.get('nozzle_diameters'), .4), form=any(k.startswith('3D/Objects/') and v > 300 for k, v in da.items()) or '<mesh' in modell, bild='Metadata/plate_%d.png' % nr in da,
                foto='Auxiliaries/.thumbnails/thumbnail_middle.png' in da, gcode='Metadata/plate_%d.gcode' % nr in da, hoch=hoch,
                lage=round(_zahl(w('layer_height'), .2), 2), fuellung=round(_zahl(w('sparse_infill_density'), 15)), muster=MUSTER.get(muster, muster), waende=int(_zahl(w('wall_loops'), 2)),
                stuetzen='aus' if w('enable_support') != '1' else 'gitter' if stuetz.startswith('normal') else 'baum', nurbett=w('support_on_build_plate_only') == '1', winkel=round(_zahl(w('support_threshold_angle'), 30)),
                rand={'no_brim': 'aus', 'auto_brim': 'auto', '': 'auto'}.get(rand, 'aussen'), randbreite=round(_zahl(w('brim_width'), 5), 1), platte_art=PLATTEN.get(w('curr_bed_type'), 'textur'), vase=w('spiral_mode') == '1')


# ---------------------------------------------------------------- the printer's log -> its prints
def aus_protokoll(zeilen, alle=False):
    """state changes -> [{n, t, e, netto, z}] (alle: the printer's own jobs too): z fertig, abbruch or laeuft; netto: seconds it really printed (pauses and hours without power taken out)"""
    out, j = [], None

    def halt(t):          # (offline for less than an hour while printing: only the connection was away, it went on)
        if j['ab'] is not None:
            j['netto'] += max(0, (j['fort'] if j['fort'] and t - j['fort'] > 3600 else t) - j['ab'])
        j.update(ab=None, fort=None)

    def zu(t, z, schein=False):
        nonlocal j
        halt(t)
        if not (schein and j['netto'] < 15):          # (a name that stood for a moment while the next job came)
            out.append(dict(n=j['n'], t=j['t'], e=t, netto=round(j['netto']), z=z))
        j = None

    for x in sorted(zeilen, key=lambda x: x['t']):
        s, n, t = x.get('s'), str(x.get('n') or '').strip(), x['t']
        if s == 'RUNNING' and n:
            if j and schlicht(j['n']) != schlicht(n):
                zu(j['letzt'], 'abbruch', True)
            if not j:
                j = dict(n=n, t=t, ab=t, fort=None, netto=0, letzt=t)
            elif j['ab'] is None:
                j['ab'] = t
            elif j['fort']:
                if t - j['fort'] > 3600:
                    halt(t)
                    j['ab'] = t
                j['fort'] = None
        elif j and s == 'PAUSE':
            halt(t)
        elif j and s == 'OFFLINE' and j['ab'] is not None and not j['fort']:
            j['fort'] = t
        elif j and s in ('FINISH', 'FAILED'):
            zu(t, 'fertig' if s == 'FINISH' else 'abbruch')
            continue
        elif j and s == 'IDLE' and not n:          # (switched on again and it knows of no job: that one is over)
            zu(j['letzt'], 'abbruch')
            continue
        if j:
            j['letzt'] = t
    if j:
        out.append(dict(n=j['n'], t=j['t'], e=None, netto=round(j['netto'] + (time.time() - j['ab'] if j['ab'] is not None else 0)), z='laeuft'))
    return out if alle else [r for r in out if not SYSTEM.search(r['n'])]


def _gelesen(name, bauen):
    """a state file of the archive (werkstatt_aufnahme), worked out once per change"""
    f = V.NAS / HISTORY / '.bambu-history' / name
    try:
        m = f.stat().st_mtime_ns
        if (_merk.get(name) or (0,))[0] != m:
            _merk[name] = (m, bauen(f.read_text(encoding='utf-8', errors='replace')))
        return _merk[name][1]
    except (OSError, ValueError, KeyError, TypeError) as e:
        if not isinstance(e, FileNotFoundError):
            print('archiv %s: %s %s' % (name, type(e).__name__, str(e)[:160]), flush=True)
        return (_merk.get(name) or (0, bauen('')))[1]


def _protokoll(text):
    zeilen = []
    for z in text.splitlines():
        try:
            d = json.loads(z)
            if isinstance(d, dict) and isinstance(d.get('t'), (int, float)):
                zeilen.append(d)
        except ValueError:          # (the line being written right now)
            pass
    return aus_protokoll(zeilen)


# ---------------------------------------------------------------- the index
def _index():
    try:
        d = json.loads(INDEX.read_text(encoding='utf-8'))
        if d.get('fassung') == FASSUNG:
            return d
    except (OSError, ValueError):
        pass
    return dict(fassung=FASSUNG, dateien={}, projekte={}, formen={}, gesucht=0)


def _sichern(d):
    INDEX.parent.mkdir(parents=True, exist_ok=True)
    tmp = INDEX.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
    os.replace(tmp, INDEX)


def _durchsehen():
    """{path below the NAS: [size, time]} of every file in the year and month folders (0.05 s)"""
    out = {}
    for jahr in os.scandir(V.NAS / HISTORY):
        if re.fullmatch(r'\d{4}', jahr.name) and jahr.is_dir():
            for monat in os.scandir(jahr.path):
                if monat.is_dir():
                    for f in os.scandir(monat.path):
                        if re.match(r'\d{8}', f.name) and f.is_file():
                            s = f.stat()
                            out['/'.join((HISTORY, jahr.name, monat.name, f.name))] = [s.st_size, int(s.st_mtime)]
    return out


SUCHE = 2          # (how files are looked for by name. Count up: everything is looked for once more)


def _suchen(namen, formen, roh=None):
    """print files and shapes with these names anywhere in the project folders: {key: [[path, size, time]]} each (about 2 s; never the folders hand/). roh: {key: the name as it was sent} of prints without a file. For those, the file that is surely meant counts too, under a name that differs by a colour or the hours (werkstatt_gleich): otherwise such a print showed up in the archive without a picture."""
    import werkstatt_gleich as GL
    a, b, fast = {}, {}, {}
    for wurzel in ('Projects', '3DPrint'):
        for d, ordner, dateien in os.walk(V.NAS / wurzel):
            ordner[:] = [o for o in ordner if o not in ('hand', 'history', 'a1_Backup', 'node_modules', '__pycache__', '_papierkorb') and not o.startswith('.')]
            for f in dateien:
                k = f.lower()
                ziel, s = (a, schlicht(f)) if k.endswith('.gcode.3mf') else (b, k) if k.endswith('.stl') else (None, '')
                if ziel is a and s not in namen:
                    for r, n in (roh or {}).items():
                        p = GL.verwandt(f, n)
                        if p >= .6:
                            fast.setdefault(r, []).append((p, os.path.join(d, f)))
                if ziel is not None and s in (namen if ziel is a else formen):
                    p = os.path.join(d, f)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    ziel.setdefault(s, []).append([os.path.relpath(p, V.NAS).replace(os.sep, '/'), st.st_size, int(st.st_mtime)])
    for r, l in fast.items():
        if not a.get(r):
            for _, p in [q for q in l if q[0] == max(q[0] for q in l)][:6]:
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                a.setdefault(r, []).append([os.path.relpath(p, V.NAS).replace(os.sep, '/'), st.st_size, int(st.st_mtime)])
    return a, b


def _lies(ix, weg, stand):
    r = dict(s=stand)
    try:
        r.update(lies_datei(V.NAS / weg))
    except Exception as e:          # (one broken file does not cost the archive; it is read again when it changes)
        r['kaputt'] = '%s: %s' % (type(e).__name__, str(e)[:120])
        print('archiv: %s: %s' % (weg, r['kaputt']), flush=True)
    ix['dateien'][weg] = r


def auffrischen():
    """looks for what is new and works the entries out again; one at a time, never while a page waits"""
    with _bau:
        t0, ix = time.time(), _index()
        if not (V.NAS / HISTORY).is_dir() and ABLAGE.nas_da() and not any(w.startswith(HISTORY + '/') for w in ix['dateien']):          # (a workshop that has never printed; one that has, and whose folder is gone, is an error below)
            (V.NAS / HISTORY).mkdir(parents=True, exist_ok=True)
        da = _durchsehen()
        neu = [w for w, s in da.items() if w.lower().endswith('.3mf') and (ix['dateien'].get(w) or {}).get('s') != s]
        weg = [w for w in ix['dateien'] if w.startswith(HISTORY + '/') and w not in da]
        for w in weg:
            ix['dateien'].pop(w)
        _lage['baut'] = [0, len(neu)] if neu else None
        for i, w in enumerate(sorted(neu, reverse=True)):
            _lies(ix, w, da[w])
            _lage['baut'] = [i + 1, len(neu)]
            if i % 60 == 59:
                _zusammen(ix, da)          # (the newest are there at once, the rest comes)
        for x in _eigene():          # (vibeFab loaded it itself: the very file is known)
            w = x.get('pfad')
            if w and w not in ix['dateien'] and (V.NAS / w).is_file():
                st = (V.NAS / w).stat()
                _lies(ix, w, [st.st_size, int(st.st_mtime)])
                neu.append(w)
        laeufe = _zusammen(ix, da)
        # prints without a file in the archive, and shapes that are not in their file: looked for by name, at most once an hour
        namen = {schlicht(r['roh']) for r in laeufe if not r['datei'] and (schlicht(r['roh']) not in ix['projekte'] or r['t'] > ix['gesucht'] - 7200)}
        formen = {os.path.basename(t).lower() for d in ix['dateien'].values() if not d.get('form') for t in d.get('teile') or [] if t.lower().endswith('.stl')} - set(ix['formen'])
        seit, frisch = time.time() - ix['gesucht'], any(r['e'] and r['e'] > ix['gesucht'] for r in laeufe if not r['datei'])          # (a print that has just ended is looked for at once)
        gesucht = (namen or formen) and seit > (600 if frisch else 3600) or ix.get('suche') != SUCHE
        if gesucht:
            alle = {schlicht(r['roh']) for r in laeufe if not r['datei']} | {k for k, l in ix['projekte'].items() if l}          # (what was found stays: else every second search lost it again)
            a, b = _suchen(alle, formen | {k for k, v in ix['formen'].items() if v}, {schlicht(r['roh']): r['roh'] for r in laeufe if not r['datei'] and r['id']})
            ix['suche'] = SUCHE
            ix['projekte'] = {k: a.get(k) or [] for k in alle}
            ix['formen'].update({k: b.get(k) or [] for k in formen | set(b)})
            for l in ix['projekte'].values():
                for w, g, t in l:
                    if (ix['dateien'].get(w) or {}).get('s') != [g, t]:
                        _lies(ix, w, [g, t])
            ix['gesucht'] = round(time.time())
            _zusammen(ix, da)
        if neu or weg or gesucht:
            _sichern(ix)
            print('archiv: %d neu, %d weg, %d Einträge, %.1f s' % (len(neu), len(weg), len(_lage['e']), time.time() - t0), flush=True)
        _lage['baut'] = None
        _bilder([(w, d) for w, d in ix['dateien'].items() if d.get('bild') and not (BILDER / (_bildname(w, d) + '.webp')).is_file()])


def _anstossen(alter=120):
    with _lock:
        if _lage['laeuft'] or time.time() - _lage['t'] < alter:
            return
        _lage['laeuft'] = True

    def faden():
        try:
            auffrischen()
        except Exception as e:
            print('archiv: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
            _lage['fehler'] = 'Das Archiv auf dem Server ist gerade nicht zu lesen.'
        else:
            _lage.pop('fehler', None)
        finally:
            _lage.update(laeuft=False, baut=None, t=time.time())
    threading.Thread(target=faden, name='archiv', daemon=True).start()


def _projekt(weg):
    m = re.match(r'(?:Projects|3DPrint/vibefab|3DPrint)/(?!history/|vibefab/)([^/]+)/', weg or '')
    return m[1].replace('_', ' ') if m else ''


def _passt(r, d, weg, zeit):
    """can this file be the one that was printed? It must be older than the print, and a finished print must have taken about as long as it says"""
    if not weg.startswith(HISTORY) and zeit > r['t'] + 3600:
        return False
    return r['z'] != 'fertig' or not d.get('min') or abs(r['netto'] / 60 - d['min']) <= 15 or .5 <= r['netto'] / 60 / d['min'] <= 1.6


def _lauf_dazu(runs, tag, name, was):
    """the print a file in the history folder belongs to that no list names: the same day, the same name, and it has none of its own yet; the longest of them -> run or None"""
    k = schlicht(re.sub(r'\.(mp4|avi)$', '', name, flags=re.I))
    l = [r for r in runs if not r[was] and schlicht(r['roh']) == k and tag in {time.strftime('%Y%m%d', time.localtime(t)) for t in (r['t'], r['e'] or r['t'])}]
    return max(l, key=lambda r: r['netto'] or 0, default=None)


def _zusammen(ix, da):
    """files + the archive's list + the printers' logs -> runs and entries (0.05 s)"""
    dat, runs, gesehen, nach_name = ix['dateien'], [], set(), {}
    auf = _gelesen('archiv.json', lambda t: (json.loads(t or '{}').get('auftraege') or {}))
    hier = DR.kurz()
    log = {hier: list(_gelesen('beobachtung.jsonl', _protokoll)), 'A1': list(_gelesen('a1_ha.jsonl', _protokoll))}
    paar = {}
    for spiel in (3, 90):          # (the list took its start from the same log: to the second; then what lies near)
        for k, a in auf.items():
            q = 'A1' if str(a.get('quelle')).startswith('A1') else hier
            l = min((l for l in log[q] if abs(l['t'] - a['start']) <= spiel), key=lambda l: (schlicht(l['n']) != schlicht(a.get('auftrag')), abs(l['t'] - a['start'])), default=None) if k not in paar else None
            if l:
                log[q].remove(l)
                paar[k] = l
    eigene = [dict(x) for x in _eigene()]
    for l in [*log[hier], *(l for k, l in paar.items() if not str(auf[k].get('quelle')).startswith('A1'))]:          # (seen by both: one print; ours adds the slots and how far it got)
        x = next((x for x in eigene if _derselbe(x, l['n'], l['t'], l['e'])), None)
        l.pop('eigen', None)
        if x:
            eigene.remove(x)
            l['eigen'] = x
    log[hier] += [dict(n=x['n'], t=x['t'], e=x['e'], netto=x.get('netto') or x['e'] - x['t'], z=x['z'], eigen=x) for x in eigene]
    for k, a in sorted(auf.items(), key=lambda a: a[1].get('start') or 0):
        wege = ['/'.join((HISTORY, a.get('ordner') or '', x)) for x in a.get('dateien') or []]
        gesehen.update(wege)
        q, roh = 'A1' if str(a.get('quelle')).startswith('A1') else hier, str(a.get('auftrag') or '')
        if SYSTEM.search(roh):
            continue
        l = paar.get(k)
        datei, film = next((w for w in wege if w in dat), None), next((w for w in wege if w in da and w.lower().endswith(('.mp4', '.avi'))), None)
        runs.append(dict(id='x%d' % l['t'] if l and q == hier else None, t=a['start'], e=l['e'] if l else None, netto=l['netto'] if l else None, z=l['z'] if l else 'geschickt' if 'Sendezeit' in str(a.get('quelle')) else '',
                         drucker=q, roh=roh, datei=datei, film=film, film_min=round((a.get('videodauer') or 0) / 60) or None, sicher=True, eigen=(l or {}).get('eigen')))
        if datei:
            nach_name.setdefault(schlicht(roh), []).append((a['start'], datei))
    for q, l in log.items():
        for x in l:
            runs.append(dict(id='x%d' % x['t'] if q == hier else None, t=x['t'], e=x['e'], netto=x['netto'], z=x['z'], drucker=q, roh=x['n'], datei=None, film=None, film_min=None, sicher=False, eigen=x.get('eigen')))
    for w in da:          # (filed by hand, by the app itself (werkstatt_aufnahme.py), or newer than the list)
        ist_film = w.lower().endswith(('.mp4', '.avi'))
        if w not in gesehen and (w in dat or ist_film):
            tag = os.path.basename(w)[:8]
            r = _lauf_dazu(runs, tag, os.path.basename(w)[8:], 'film' if ist_film else 'datei')          # (day and name say whose it is)
            if r and ist_film:
                r.update(film=w, film_min=None)
            elif r:
                nach_name.setdefault(schlicht(r['roh']), []).append((1, w))          # (a copy: the file in its project goes first, it says which project)
            if r or ist_film:
                continue
            try:
                t = datetime.datetime.strptime(tag, '%Y%m%d').timestamp() + 43200
            except ValueError:
                t = da[w][1]
            runs.append(dict(id=None, t=t, e=None, netto=None, z='', drucker=dat[w].get('drucker') or '', roh=ohne_endung(os.path.basename(w)[8:]), datei=w, film=None, film_min=None, sicher=True, eigen=None))
    import werkstatt_historie
    werkstatt_historie.dazu(runs, schlicht)          # (what was printed before vibeFab: reports out of the Bambu account or from Klipper)
    runs.sort(key=lambda r: r['t'])
    letzt = max((r['t'] for r in runs if r['drucker'] == DR.kurz() and r['datei']), default=0)          # (since then the archive got nothing new)
    fehlt = [r for r in runs if r['drucker'] == DR.kurz() and r['z'] in ('fertig', 'abbruch') and r['t'] > letzt and r['e'] and time.time() - r['e'] > 7200]
    for r in runs:
        if r['datei'] or not r['id']:
            continue
        if (r['eigen'] or {}).get('pfad') in dat:
            r['datei'], r['sicher'] = r['eigen']['pfad'], True
            continue
        k = schlicht(r['roh'])
        kand = [(w, s[1]) for w, *s in ix['projekte'].get(k) or [] if not dat.get(w, {}).get('kaputt') and w in dat] + [(w, t) for t, w in nach_name.get(k) or []]
        gut = [(w, t) for w, t in kand if _passt(r, dat[w], w, t)]
        if gut or kand:          # (the newest one that already existed; if none fits, the last one stands for the picture only)
            r['datei'], r['sicher'] = max(gut or kand, key=lambda x: (x[1] <= r['t'] + 3600, x[1]))[0], bool(gut)
    e, nach = {}, {}
    for r in runs:
        d = dat.get(r['datei']) or r.get('geholt') or {}
        titel = d.get('titel') or ''
        name, projekt = (titel, '') if titel else lesbar(r['roh'])
        r['name'], r['projekt'] = name, projekt or _projekt(r['datei'])
        k = '%s#%s#%s' % (schlicht(name) if name != 'Ohne Namen' else r['roh'] + str(r['t']), d.get('platte') or '', '|'.join(sorted(d.get('teile') or []))[:600])
        if not d and schlicht(r['roh']) in nach:
            k = nach[schlicht(r['roh'])]
        nach[schlicht(r['roh'])] = k
        e.setdefault(k, []).append(r)
    out, platten = [], {}
    for k, l in e.items():
        l.sort(key=lambda r: -r['t'])
        kopf = next((r for r in l if r['datei'] and r['sicher']), None) or next((r for r in l if r['datei']), l[0])
        d = dat.get(kopf['datei']) or next((r['geholt'] for r in l if r.get('geholt')), {})
        platten.setdefault(schlicht(kopf['name']), set()).add(d.get('platte') or 0)
        out.append(dict(id=hashlib.sha1(k.encode()).hexdigest()[:12], name=kopf['name'], projekt=next((r['projekt'] for r in l if r['projekt']), ''), laeufe=l, datei=kopf['datei'], d=d, sicher=kopf['sicher'], nur=all(r.get('nur') for r in l)))
    for x in out:
        x['platte'] = x['d'].get('platte') if x['d'] and platten[schlicht(x['name'])] - {0, 1} else None
        x['form'] = 'bahnen' if x['id'] in nur_bahnen() else 'datei' if x['d'].get('form') else 'gefunden' if x['d'].get('teile') and all(_formweg(ix, t, x['laeufe'][-1]['t']) for t in x['d']['teile']) else 'bahnen' if x['d'].get('gcode') else ''          # (bahnen: the shape can be had from the paths alone, archiv_bahnen.py)
        x['such'] = _suchtext(x)
    out.sort(key=lambda x: -x['laeufe'][0]['t'])
    import werkstatt_archivkorb
    out = werkstatt_archivkorb.fort(out)          # (what the user has deleted; the runs stay for the consumption)
    with _lock:
        _lage.update(e=out, nach={**{'x%d' % r['eigen']['t']: x for x in out for r in x['laeufe'] if r['eigen']}, **{r['id']: x for x in out for r in x['laeufe'] if r['id']}, **{x['id']: x for x in out}}, laeufe=runs, formen=ix['formen'], dateien=dat, klemmt=dict(seit=fehlt[0]['t'], n=len(fehlt)) if len(fehlt) >= 3 else None)
    return runs


def _formweg(ix, name, t):
    """the shape of this name as it was when it was printed: the newest file older than the print, else the oldest"""
    l = (ix.get('formen') or {}).get(os.path.basename(name).lower()) or []
    alt = [x for x in l if x[2] <= t + 43200]
    return max(alt, key=lambda x: x[2])[0] if alt else min(l, key=lambda x: x[2])[0] if l else None


MONATE = 'Januar Februar März April Mai Juni Juli August September Oktober November Dezember'.split()


def _farbe(d, f):
    """the colour of a filament; Bambu's green in a file nobody coloured says nothing"""
    return None if not f['farbe'] or (f['farbe'] == VORGABE and not d.get('titel')) else f['farbe']


def _suchtext(x):
    d, m = x['d'], {time.localtime(r['t'])[:2] for r in x['laeufe']}
    fil = ' '.join('%s %s %s' % (f['typ'], PROFILE.get(f['idx'], ''), farbname(_farbe(d, f))) for f in d.get('fil') or [])
    return unicodedata.normalize('NFKC', ' '.join([x['name'], x['projekt'], fil, 'Film' if any(r['film'] for r in x['laeufe']) else '', ' '.join('%s %d' % (MONATE[b - 1], a) for a, b in m), *{r['roh'] for r in x['laeufe']}])).casefold()


# ---------------------------------------------------------------- pictures
MALEN = '''import io, json, os, sys, zipfile
from PIL import Image
for quelle, platte, foto, ziel in json.load(sys.stdin):
    try:
        with zipfile.ZipFile(quelle) as z:
            i = Image.open(io.BytesIO(z.read('Metadata/plate_%d.png' % platte))).convert('RGBA')
            b = i.getchannel('A').point(lambda a: 255 if a > 8 else 0).getbbox()
            if b:          # (Bambu leaves half of the picture empty: cut to the thing, square, a little air)
                k = int(max(b[2] - b[0], b[3] - b[1]) * 1.1) + 2
                x, y = (b[0] + b[2] - k) // 2, (b[1] + b[3] - k) // 2
                q = Image.new('RGBA', (k, k)); q.paste(i.crop((x, y, x + k, y + k)), (0, 0)); i = q
            bilder = [('', i, 90), ('.k', i.resize((320, 320), Image.LANCZOS), 82)]
            if foto:
                f = Image.open(io.BytesIO(z.read('Auxiliaries/.thumbnails/thumbnail_middle.png'))).convert('RGB'); f.thumbnail((900, 900)); bilder.append(('.f', f, 82))
        for e, b, q in reversed(bilder):
            b.save(ziel + e + '.tmp', 'WEBP', quality=q, method=4); os.replace(ziel + e + '.tmp', ziel + e + '.webp')
    except Exception as e:
        print('%s: %s' % (quelle, e), file=sys.stderr)
'''


def _bildname(weg, d):
    return hashlib.sha1(('%s|%s' % (weg, d.get('s'))).encode()).hexdigest()[:20]


def _bilder(liste):
    """the pictures of these files, all in one go in the CAD environment (40 ms each)"""
    if not liste:
        return
    BILDER.mkdir(parents=True, exist_ok=True)
    with _malen:
        r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', MALEN], input=json.dumps([[str(V.NAS / w), d['platte'], d.get('foto'), str(BILDER / _bildname(w, d))] for w, d in liste]),
                           capture_output=True, text=True, timeout=60 + len(liste))
    if r.stderr:
        print('archiv bilder:', r.stderr[-400:], flush=True)


def bild(ident, art=''):
    """-> (type, bytes); art: '' as big as it is, 'k' small, 'f' the maker's photo"""
    x = finde(ident)
    if art == 'n':
        import werkstatt_umfaerben
        return werkstatt_umfaerben.bild(x)
    if x['d'].get('geholt'):
        import werkstatt_historie
        return werkstatt_historie.bild(x['d']['geholt'], art)
    if not x['d'].get('bild') or art not in ('', 'k', 'f') or (art == 'f' and not x['d'].get('foto')):
        raise LookupError('Dieses Bild gibt es nicht.')
    f = BILDER / (_bildname(x['datei'], x['d']) + ('.' + art if art else '') + '.webp')
    if not f.is_file():
        _bilder([(x['datei'], x['d'])])
    try:
        return 'image/webp', f.read_bytes()
    except OSError as e:
        raise LookupError('Dieses Bild gibt es nicht.') from e


# ---------------------------------------------------------------- what the page reads
def finde(ident):
    if not _lage['e']:          # (the server has just been started anew: a moment, and the list is there)
        _anstossen(0)
        ende = time.time() + 9
        while not _lage['e'] and time.time() < ende and not _lage.get('fehler'):
            time.sleep(.2)
    x = _lage['nach'].get(str(ident)) or _aus_datei(str(ident))
    if not x:
        raise LookupError('Diesen Druck gibt es im Archiv nicht mehr.')
    return x


# ---------------------------------------------------------------- a print file of a project, printed or not: the same page and the same actions as for a print of the archive (clicking a file in a project opens the existing menu with re-slicing and so on, instead of just loading the images)
_dateien = {}          # {id: (when, entry)}


def kennung(weg):
    """the number under which this file opens here"""
    return hashlib.sha1(('datei|' + weg).encode()).hexdigest()[:12]


def _aus_datei(ident):
    """its entry: the file itself stands first (z 'datei', it is no print), then the prints that were made of it"""
    import werkstatt_dateien as D
    import werkstatt_projekte as PJ
    a = _dateien.get(ident)
    if a and time.time() - a[0] < 20:
        return a[1]
    f = next((f for w, f in D._index()['alle'].items() if f.get('ordner') and kennung(w) == ident), None)
    if not f:
        return None
    weg = f['d']
    try:
        s = (V.NAS / weg).stat()
    except OSError:
        return None
    s = [s.st_size, int(s.st_mtime)]
    d = a[1]['d'] if a and a[1]['d'].get('s') == s else None
    if d is None:
        ix = dict(dateien={})
        _lies(ix, weg, s)
        d = ix['dateien'][weg]
    x2d = {round(r['t']): r for r in _lage['laeufe'] if r['drucker'] == DR.kurz()}
    runs = [r for r in (x2d.get(round(q[0])) for q in PJ.laeufe(f['ordner']).get(f['name']) or []) if r]
    nr, wort, _, _ = D._druckname(f['name'], f['ordner'].replace('_', ' '))
    name = ('%02d ' % nr if nr is not None else '') + (wort or lesbar(f['name'])[0])
    kopf = dict(id=None, t=s[1], e=None, netto=None, z='datei', drucker=d.get('drucker') or '', roh=ohne_endung(f['name']), datei=weg, film=None, film_min=None, sicher=True, eigen=None, name=name, projekt=f['ordner'].replace('_', ' '))
    x = dict(id=ident, name=name, projekt=kopf['projekt'], laeufe=[kopf, *sorted(runs, key=lambda r: -r['t'])], datei=weg, d=d, sicher=True, platte=None, ordner=f['ordner'], such='')
    x['form'] = 'datei' if d.get('form') else 'gefunden' if d.get('teile') and all(_formweg(dict(formen=_lage.get('formen') or {}), t, s[1]) for t in d['teile']) else 'bahnen' if d.get('gcode') else ''
    if len(_dateien) > 200:
        _dateien.clear()
    _dateien[ident] = (time.time(), x)
    return x


def _filament(d, f, roh=''):
    farbe, s = _farbe(d, f), stoff(f['idx'], f['typ'], roh)
    return dict(n=f['n'], stoff=s, profil=PROFILE.get(f['idx']) or f['typ'], farbe=farbe, farbname=farbname(farbe), g=f['g'], duese={1: 'links', 2: 'rechts'}.get(f['duese'], ''))


def schau(x):
    """the photo out of Blender: of the file in its project, where there is one, else of the history's own copy (werkstatt_druckbild)"""
    import werkstatt_dateien as D
    import werkstatt_druckbild as DB
    try:
        a = DB.schau(ohne_endung(x['laeufe'][0]['roh']), suchen=False) if not x.get('ordner') else None          # (never a look through the folders for it: there are hundreds)
        if a and not (D._index()['alle'].get(DB._teilen(a['datei'])[0]) or {}).get('ordner'):          # (by its name only out of a project. Three plates of one thing are three files in the history, all of one name: each used to show the newest of them)
            a = None
        return a if a and a['foto'] else DB.schau(DB.mit_platte(x), suchen=False) or a
    except (OSError, ValueError, KeyError, LookupError, TypeError) as e:
        print('archiv schau: %s: %s' % (type(e).__name__, str(e)[:120]), flush=True)
        return None


def _render(x):
    import werkstatt_projekte
    return werkstatt_projekte._schaubild(schau(x))


def _heim(x):
    """the name of the project it belongs to (werkstatt_heimat)"""
    try:
        import werkstatt_heimat
        return werkstatt_heimat.titel(x['id']) or x['projekt']
    except (OSError, ValueError, KeyError, LookupError, RuntimeError, TypeError) as e:
        print('archiv heimat: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
        return x['projekt']


def _kurz(x):
    d, l = x['d'], x['laeufe']
    return dict(render=_render(x), id=x['id'], name=x['name'], platte=x['platte'], projekt=_heim(x), t=l[0]['t'], n=sum(r['z'] != 'datei' for r in l), z=l[0]['z'], min=round(d['min']) if d.get('min') else round((l[0]['netto'] or 0) / 60) or None, g=d.get('gramm'),
                fil=[dict(farbe=_farbe(d, f), stoff=f['typ']) for f in d.get('fil') or []], bild=_bildname(x['datei'], d) if d.get('bild') else '', film=any(r['film'] for r in l), form=x['form'])


def stand(suche='', ab=0, n=40, art=''):
    """the tiles, newest first. art: '' what is in use, 'archiv' what is put aside, 'korb' what lies in the bin, 'ohne' what has no print file any more"""
    import werkstatt_archivkorb as AK
    _anstossen()
    neben = AK.zaehlt()
    if art == 'korb':
        return dict(eintraege=[], korb=AK.korb(), gesamt=0, ab=0, neben=neben)
    alle, worte = [x for x in _lage['e'] if AK.beiseite(x) == (art == 'archiv')] if neben['archiv'] else [] if art == 'archiv' else _lage['e'], unicodedata.normalize('NFKC', str(suche or '')).casefold().split()[:8]
    if art == 'ohne':
        alle = [x for x in _lage['e'] if AK.ohne_datei(x) and not AK.beiseite(x)]
    l = [x for x in alle if all(w in x['such'] + ' ' + unicodedata.normalize('NFKC', _heim(x)).casefold() for w in worte)] if worte else alle          # (also by the name of its project)
    ab, n = max(0, int(ab or 0)), max(1, min(120, int(n or 40)))
    return dict(eintraege=[_kurz(x) for x in l[ab:ab + n]], gesamt=len(l), ab=ab, neben=neben, baut=_lage['baut'] or ([0, 0] if not alle and not _lage.get('fehler') and _lage['laeuft'] else None), klemmt=_lage.get('klemmt'),
                fehler=_lage.get('fehler') if not alle else None)


def druck(ident):
    """one entry in full"""
    x = finde(ident)
    d, runs = x['d'], []
    try:
        import werkstatt_verbrauch as B
        verbraucht = B.zu_laeufen([r['id'] for r in x['laeufe'] if r['id']])
    except Exception as e:
        print('archiv verbrauch:', type(e).__name__, str(e)[:160], flush=True)
        verbraucht = {}
    import werkstatt_aufnahme
    for i, r in enumerate(x['laeufe']):
        if r['z'] == 'datei':
            continue
        rd, film = _lage['dateien'].get(r['datei']) or r.get('geholt') or {}, None
        if r['film']:
            film = dict(art=r['film'].rsplit('.', 1)[-1].lower(), min=r['film_min'])
            try:
                film['mb'] = round((V.NAS / r['film']).stat().st_size / 1e6)
                import werkstatt_film
                film['zr'] = werkstatt_film.druck(r['film'])          # (its time lapse: hours in half a minute)
            except OSError:
                film = None
        holt = werkstatt_aufnahme.stand(r['t'], r['e']) if not film and r['drucker'] == DR.kurz() and r['z'] in ('fertig', 'abbruch') and not r.get('nur') else ''          # (what is on its way from the printer, in words)
        runs.append(dict(n=i, t=r['t'], z=r['z'], holt=holt, min=round(r['netto'] / 60) if r['netto'] else None, g=rd.get('gramm') if r['sicher'] or rd.get('geholt') else None, drucker=r['drucker'], film=film, datei=bool(r['datei'] and r['sicher']),
                         spulen=verbraucht.get(r['id']) or []))
    out = dict(_kurz(x), roh=ohne_endung(x['laeufe'][0]['roh']), laeufe=runs, foto=bool(d.get('foto')), von=d.get('von') or '', filamente=[_filament(d, f, x['laeufe'][0]['roh']) for f in d.get('fil') or []],
               werte={k: d.get(k) for k in ('lage', 'fuellung', 'waende', 'stuetzen', 'duese', 'drucker')} if d else None, teile=[os.path.basename(t) for t in d.get('teile') or []][:12],
               x2d=_x2d_name(x['laeufe'][0]) if d.get('drucker') == DR.kurz() and d.get('gcode') and any(r['datei'] and r['sicher'] for r in x['laeufe']) else '', makerworld='https://makerworld.com/de/search/models?keyword=' + quote(d['titel']) if d.get('titel') and d.get('von') and not x['form'] else '')
    import werkstatt_umfaerben
    out['anders'] = werkstatt_umfaerben.stand(x['id'])          # (the same in another filament)
    if out['anders'] and out['anders']['z'] == 'fertig':
        out['x2d'] = out['anders']['name']
    elif not out['x2d']:
        import werkstatt_x2dvorrat
        out['x2d_nicht'] = werkstatt_x2dvorrat.grund(x['id'])          # (why there is none, though it was tried)
    import werkstatt_archivkorb
    out['beiseite'] = werkstatt_archivkorb.beiseite(x)
    import werkstatt_projekte
    out['wo'] = werkstatt_projekte.wo('archiv', x['id'])
    import werkstatt_bambu
    out['titel'] = (werkstatt_bambu.namen().get(x['name']) or {}).get('deutsch') or ''
    s = schau(x)          # (every print has its picture, also one that is only in the history. The one being opened is made before all others)
    if s:
        out['schau'] = s
        import werkstatt_schaubild
        if not s['foto'] or werkstatt_schaubild.veraltet('druck', s['datei']):
            try:
                out['bild_z'] = werkstatt_schaubild.bestellen('druck', s['datei'], eilig=True, neues_licht=True)
            except (OSError, ValueError, LookupError) as e:
                print('archiv bestellen: %s: %s' % (type(e).__name__, str(e)[:120]), flush=True)
    if x.get('ordner'):
        out['eigen'] = True
    out['kann'] = bool(d.get('fil')) and (bool(x['form']) or bool(out['x2d']))
    if x['form'] == 'gefunden':
        out['woher'] = _projekt(_formweg(dict(formen=_lage['formen']), d['teile'][0], x['laeufe'][-1]['t'])) or 'Deine Ablage'
    return out


def _x2d_name(r):
    return re.sub(r'[/\\\x00-\x1f]+', '-', ohne_endung(r['roh'])).lstrip('.-')[:110] + '.gcode.3mf'


def laden(ident):
    """the print file as it is onto the printer again (werkstatt_x2d_netz.laden: it only puts it there). Only a file that was cut for this printer"""
    import werkstatt_x2d_netz as N
    x = finde(ident)
    if x['d'].get('drucker') != DR.kurz() or not x['d'].get('gcode'):
        raise ValueError('Diese Datei ist nicht für den %s geslict.' % DR.kurz())
    name = _x2d_name(x['laeufe'][0])
    N.laden(V.NAS / _weg(x, 0, 'datei'), name, x['projekt'])
    return N.kurz(name)


def _weg_da(x):
    try:
        return (V.NAS / _weg(x, 0, 'datei')).is_file()
    except (LookupError, OSError):
        return False


def tat(was, d):
    import werkstatt_umfaerben as U
    if was in ('archivieren', 'auspacken', 'weg', 'zurueck', 'endgueltig'):
        import werkstatt_archivkorb
        return werkstatt_archivkorb.tat(was, d)
    if was == 'laden':
        e = U.stand(str(d.get('id')))
        return U.laden(str(d.get('id'))) if e and e['z'] == 'fertig' else laden(d.get('id'))
    if was == 'filament':
        U.setze(finde(d.get('id'))['id'], int(d.get('n') or 0), str(d.get('spule') or ''))
        return dict(druck=druck(d.get('id')))
    if was == 'x2d':
        U.fuer_x2d(finde(d.get('id'))['id'])
        return dict(druck=druck(d.get('id')))
    if was == 'heimat':          # (the user says which project it belongs to)
        import werkstatt_heimat
        vorher = werkstatt_heimat.setze(str(d.get('id')), d.get('ziel'))
        return dict(druck=druck(d.get('id')), vorher=vorher)
    raise ValueError('Das gibt es hier nicht.')


# ---------------------------------------------------------------- for the consumption
def laeufe():
    """the X2D's prints that are over, oldest first: {id, name, roh, t, e, netto (min), z, soll (min), mm (nozzle), fil: [{n, stoff, farbe, g, duese}] or None, datei: path or None,
    rollen: [what lay in the slot of filament 1, 2 …: {fach, tag, farbe, stoff}], prozent: how far it got; both only where vibeFab itself watched}. finde() knows a print by this id too"""
    out = []
    for r in _lage['laeufe']:
        if r['drucker'] == DR.kurz() and r['id'] and r['z'] in ('fertig', 'abbruch') and r['e'] and not r.get('nur'):          # (nur: brought in afterwards, the spools of today have nothing to do with it)
            d = _lage['dateien'].get(r['datei']) if r['sicher'] else None
            out.append(dict(id=r['id'], name=r['name'], roh=r['roh'], mm=(d or {}).get('duese'), rollen=(r['eigen'] or {}).get('rollen') or [], prozent=(r['eigen'] or {}).get('prozent'), t=r['t'], e=r['e'], netto=r['netto'] / 60, z=r['z'], soll=(d or {}).get('min'), datei=str(V.NAS / r['datei']) if d else None,
                            fil=[dict(n=f['n'], stoff=stoff(f['idx'], f['typ'], r['roh']), farbe=_farbe(d, f), g=f['g'], duese=f['duese']) for f in d['fil']] if d and d.get('fil') else None))
    return out


def gramm_je_minute(art=None):
    """what the printer lays down in a minute, from its own finished prints: the estimate for a print without a file"""
    l = [(familie(f[0]['stoff']), sum(q['g'] for q in f) / r['netto']) for r in laeufe() for f in [r['fil']] if f and r['z'] == 'fertig' and r['netto'] > 20 and (r['mm'] or .4) >= .4]
    eng = [g for s, g in l if s == art]
    return statistics.median(eng if len(eng) >= 4 else [g for _, g in l]) if l else .4


# ---------------------------------------------------------------- vibeFab's own log of the prints, and how often a part was made
def _eigene():
    if not _merk.get('einmal'):
        _merk['einmal'] = True
        _einmal()
    try:
        m = EIGEN.stat().st_mtime_ns
        if (_merk.get('eigen') or (0,))[0] != m:
            _merk['eigen'] = (m, [x for x in json.loads(EIGEN.read_text(encoding='utf-8')) if isinstance(x, dict) and x.get('n')])
        return _merk['eigen'][1]
    except (OSError, ValueError):
        return []


def _dazu(x, y):
    """what the second telling of a print knows beside the first"""
    x['t'] = min(x['t'], y.get('t') or x['t'])
    x['z'] = 'fertig' if 'fertig' in (x['z'], y.get('z')) else 'abbruch'          # (one of the two saw it finish: then it did)
    for k in ('rollen', 'prozent', 'netto', 'pfad', 'teile'):
        v = y.get(k)
        if v not in (None, [], '') and not (k in ('prozent', 'netto') and x.get(k, -1) > v):
            x[k] = v


def _einmal():
    """what stands in the list twice becomes one (a new version of this program going live shortly before a print was broken off made the freshly started watcher record a second entry, and the spool was counted twice)"""
    try:
        l, out = [x for x in json.loads(EIGEN.read_text(encoding='utf-8')) if isinstance(x, dict) and x.get('n')], []
        for y in l:
            x = next((x for x in reversed(out[-60:]) if _derselbe(x, y['n'], y['t'], y['e'], y.get('netto')) or _derselbe(y, x['n'], x['t'], x['e'], x.get('netto'))), None)
            if x is None:
                out.append(y)
            else:
                _dazu(x, y)
        if len(out) < len(l):
            tmp = EIGEN.with_suffix('.tmp')
            tmp.write_text(json.dumps(out, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            os.replace(tmp, EIGEN)
            print('archiv: %d Drucke standen doppelt da' % (len(l) - len(out)), flush=True)
    except (OSError, ValueError, KeyError, TypeError):
        pass


def _derselbe(x, name, t, e, netto=None):
    """one print told twice: same name, and the two times lie on each other (two prints of the same file follow each other, they never overlap)"""
    if schlicht(x['n']) != schlicht(name) or not e:
        return False
    t = t or e
    if netto == 0 and t < e and x['t'] < t <= x['e'] + 10:          # (seen with one single look, when it was nearly over: its beginning is only when somebody began to look)
        return True
    if t < e and x['t'] < x['e']:
        return min(e, x['e']) - max(t, x['t']) > .5 * min(e - t, x['e'] - x['t'])
    von, bis = min(t, x['t']), max(e, x['e'])          # (of one only the end is known: it lies at the other's end, not at its beginning)
    return abs(e - x['e']) <= 300 and (t == e and x['t'] == x['e'] or min(e, x['e']) > (von + bis) / 2)


def druck_fertig(dateiname, beginn=None, ende=None, erfolg=True, rollen=None, prozent=None, netto=None, pfad=''):
    """a print is over: called by whoever watches the printer, once or several times, it counts once -> is it new?
    dateiname as the printer names it, beginn and ende in seconds (beginn may be unknown), erfolg False: aborted; rollen: what lay in the slot of filament 1, 2 …, prozent: how far
    it got, pfad: the file on the NAS it was loaded from (what the slicer wrote beside it is kept with the print, the file may be tidied away later)"""
    name, e = ohne_endung(dateiname), round(float(ende or time.time()))
    if not name or SYSTEM.search(name):
        return False
    t, weg, teile = round(float(beginn)) if beginn and float(beginn) < e else None, '', None
    try:
        weg = Path(pfad).relative_to(V.NAS).as_posix() if pfad else ''
        teile = [str(k) for k in json.loads((V.NAS / (weg + '.json')).read_text(encoding='utf-8')).get('components') or []] if weg else None
    except (OSError, ValueError, AttributeError):
        pass
    with _lock:
        l = [dict(x) for x in _eigene()]
        x = next((x for x in reversed(l[-60:]) if _derselbe(x, name, t, e, netto)), None)
        neu = x is None
        if neu:
            x = dict(n=name[:200], t=t or e, e=e, z='')
            l.append(x)
        vorher = dict(x)
        _dazu(x, dict(t=t, z='fertig' if erfolg else 'abbruch', rollen=rollen, prozent=None if prozent is None else round(float(prozent)), netto=None if netto is None else round(netto), pfad=weg, teile=teile))
        if x != vorher or neu:
            EIGEN.parent.mkdir(parents=True, exist_ok=True)
            tmp = EIGEN.with_suffix('.tmp')
            l = l[-3000:]
            tmp.write_text(json.dumps(l, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            os.replace(tmp, EIGEN)
            _merk['eigen'] = (EIGEN.stat().st_mtime_ns, l)          # (two calls in the same moment would carry the same time)
    if neu:
        print('archiv: gedruckt: %s, %s' % (name[:60], x['z']), flush=True)
        _anstossen(0)
        import werkstatt_verbrauch
        werkstatt_verbrauch.bald()          # (what it took comes off the spool, a print that was broken off as far as it got)
    return neu


def druck_vorbei(x):
    """the same out of the printer's notices (werkstatt_meldungen: {datei, projekt, pfad, beginn, ende, erfolg, grund})"""
    return druck_fertig(x.get('datei'), x.get('beginn'), x.get('ende'), bool(x.get('erfolg')), pfad=x.get('pfad') or '')


def laeuft():
    """the print that runs now, as far as it has been watched: {n: its name, t: since when, rollen: what feeds filament 1, 2 …} or None"""
    s = dict(_seh)
    return s if s.get('n') and time.time() - (s.get('letzt') or 0) < 900 else None


def beobachten():
    """one look a minute over vibeFab's own line to the printer: which spools feed the job and how far it is. When it ends it is written down, as druck_fertig does"""
    try:
        import werkstatt_x2d_netz
        l = werkstatt_x2d_netz.lage()
    except ImportError:
        return
    if not _merk.get('gesehen'):          # (what the program before this one had been watching: it goes on where that one was stopped)
        _merk['gesehen'] = True
        try:
            _seh.update(json.loads(SEHEN.read_text(encoding='utf-8')))
        except (OSError, ValueError, TypeError):
            pass
    jetzt, z, name, alt = time.time(), l.get('z'), ohne_endung(l.get('name')), _seh.get('n')
    if z == 'aus' or (z in ('druckt', 'pause') and not name):          # (no line right now: what it was doing stays as it was)
        return
    an = z in ('druckt', 'pause') and l.get('art') != 'system' and not SYSTEM.search(name)
    if alt and (not an or schlicht(alt) != schlicht(name) or jetzt - _seh['letzt'] > 600 and (l.get('prozent') or 0) < _seh['prozent']):          # (the last: nobody looked for a while, and it is further back than it was. the same file once more)
        fertig = schlicht(alt) == schlicht(name or alt) and z == 'fertig' or _seh['prozent'] >= 99
        druck_fertig(alt, _seh['t'], _seh['letzt'] if an or jetzt - _seh['letzt'] > 300 else jetzt, fertig, _seh['rollen'], 100 if fertig else _seh['prozent'], _seh['netto'])
        _seh.clear()
        SEHEN.unlink(missing_ok=True)
    if an:
        if not _seh:
            _seh.update(n=name, t=jetzt, letzt=jetzt, netto=0, prozent=0, rollen=[])
        if z == 'druckt':
            _seh['netto'] += min(180, jetzt - _seh['letzt'])
        drin = {s.get('fach'): s for s in l.get('spulen') or []}
        rollen = [dict(fach=f, **{k: drin[f][k] for k in ('tag', 'farbe', 'stoff') if (drin.get(f) or {}).get(k)}) if f else None for f in l.get('zuordnung') or []]
        _seh.update(letzt=jetzt, prozent=l.get('prozent') or _seh['prozent'], rollen=rollen if any(rollen) else _seh['rollen'])
        tmp = SEHEN.with_suffix('.tmp')
        tmp.write_text(json.dumps(_seh, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, SEHEN)


def _druckordner(pid):
    """(the project's folder of sliced plates, its name, the names of all others), kept for five minutes"""
    a = _name.get(pid)
    if not a or time.time() - a[0] > 300:
        import projects as P
        with P.database() as db:
            a = _name[pid] = (time.time(), ABLAGE.druck(pid, db), V.project_name(db, pid), [V.project_name(db, i) for i, in db.execute('SELECT id FROM project').fetchall() if i != pid])
    return a[1:]


def _platten(ordner):
    """{print name as a key: [a part's id per piece]} of the plates the slicer made for a project, out of the file it leaves beside each one; read again once a minute and when the folder changed"""
    try:
        m = ordner.stat().st_mtime_ns
    except OSError:
        return {}
    a = _platte.get(str(ordner))
    if not a or a[0] != m or time.time() - a[2] > 60:
        out = {}
        for f in ordner.glob('*.gcode.3mf.json'):
            try:
                out[schlicht(f.name[:-5])] = [str(k) for k in json.loads(f.read_text(encoding='utf-8')).get('components') or []]          # (three of one part on the bed stand there three times)
            except (OSError, ValueError, AttributeError):
                continue
        a = _platte[str(ordner)] = (m, out, time.time())
    return a[1]


def _fertige():
    """every print of the X2D that ended well, the archive's and vibeFab's own, each once: [(name as a key, name, end, project folder of its file, its parts if vibeFab sliced it)]"""
    l, eigen = _lage['laeufe'], _eigene()
    if (_merk.get('fertige') or (None,))[0] != (id(l), id(eigen)):
        nach, ordner = {}, lambda w: (re.match(r'Projects/([^/]+)/', w or '') or ('', ''))[1]
        for r in l:
            if r['drucker'] == DR.kurz() and r['z'] == 'fertig':
                x = r['eigen'] or {}
                nach.setdefault(schlicht(r['roh']), []).append(dict(n=r['roh'], t=r['t'], e=r['e'] or r['t'], wo=ordner(x.get('pfad') or (r['datei'] if r['sicher'] else '')), teile=x.get('teile')))
        for x in eigen:
            da = nach.setdefault(schlicht(x['n']), [])
            y = next((y for y in da if _derselbe(x, y['n'], y['t'], y['e'])), None)
            if y:
                y.update(wo=y['wo'] or ordner(x.get('pfad')), teile=y['teile'] or x.get('teile'))
            elif x['z'] == 'fertig':
                da.append(dict(x, wo=ordner(x.get('pfad')), teile=x.get('teile')))
        _merk['fertige'] = ((id(l), id(eigen)), [(k, ohne_endung(y['n']), y['e'], y['wo'], y['teile']) for k, da in nach.items() for y in da], l, eigen)
    return _merk['fertige'][1]


def je_datei(pid):
    """{print name as a key: when it came off the printer well, each time} of this project's files"""
    if not _lage['laeufe']:
        _anstossen(0)
    _, projekt, _ = _druckordner(pid)
    out = {}
    for k, _, e, wo, _ in _fertige():
        if not wo or wo == projekt:
            out.setdefault(k, []).append(round(e))
    return out


def gedruckt(pid, teile):
    """how often each part of a project came off the printer: {part id: {zahl, zuletzt}}, only parts that did; a plate with three pieces counts three.
    teile: [{id, name, gruppe}]; parts of one gruppe are pieces of the same thing (a print named after it is shared out among them). vibeFab's own plates say themselves what lay on them.
    A print from elsewhere counts if its name (NN-Teil-MAT[-Zusatz]_Projekt) or its folder means this project, no other one, and exactly one of the parts"""
    import werkstatt_x2d as X
    if not _lage['laeufe']:
        _anstossen(0)
    ordner, projekt, andere = _druckordner(pid)
    platten, da, out = _platten(ordner), {str(t.get('id')) for t in teile}, {}
    wort = lambda s, n=60: schlicht(X._kurz(s, n)) if re.search(r'[A-Za-z0-9]', str(s or '')) else ''
    kurz = lambda p: {wort(p, n) for n in range(3, 13)} | {wort(p)}
    mein, fremd = kurz(projekt), set().union(*map(kurz, andere)) if andere else set()
    genau, grob = {}, {}          # what a part may be called in a file's name: {word: {group: its ids}}
    for t in teile:
        k, name = str(t.get('id')), str(t.get('name') or '')
        for ziel, worte in ((genau, {wort(name), wort(k)}), (grob, {wort(name, 10), wort((re.split(r'\W+', name.strip()) or [''])[0])})):
            for w in worte - {''}:
                ziel.setdefault(w, {}).setdefault(t.get('gruppe') or k, []).append(k)

    def dazu(k, e):
        a = out.setdefault(k, dict(zahl=0, zuletzt=0))
        a.update(zahl=a['zahl'] + 1, zuletzt=max(a['zuletzt'], round(e)))
    for k, roh, e, wo, drauf in _fertige():
        if wo and wo != projekt:
            continue
        drauf = drauf or platten.get(k)
        if drauf is not None:
            for t in drauf:
                if t in da:
                    dazu(t, e)
            continue
        m = KURZNAME.fullmatch(roh)
        if not m or re.match('probe|test', m[4] or '', re.I) or not (wo or (schlicht(m[5]) in mein and (schlicht(m[5]) not in fremd or schlicht(m[5]) == wort(projekt)))):
            continue
        wer = genau.get(schlicht(m[2] + (m[4] or ''))) or genau.get(schlicht(m[2])) or grob.get(schlicht(m[2])) or {}
        if len(wer) == 1:
            x = re.fullmatch(r'x(\d{1,2})|(\d{1,2})x', m[4] or '')
            for _ in range(int(x[1] or x[2]) if x else 1):
                dazu(min(next(iter(wer.values())), key=lambda t: out.get(t, {}).get('zahl', 0)), e)
    return out


# ---------------------------------------------------------------- its parts for the slicer
def _teile(x):
    """the folder with the parts' triangles, worked out once per file (archiv_netz.py in the CAD environment)"""
    d, erst = x['d'], x['laeufe'][-1]['t']
    if not x['form']:
        raise ValueError('Nur die Druckdatei, die Form ist nicht dabei.')
    ziel = NETZE / (_bildname(x['datei'], d) + {'datei': '', 'gefunden': '-stl'}.get(x['form'], '-bahn5' + ('-grob' if x['id'] in nur_bahnen('grob') else '')))
    if (ziel / 'teile.json').is_file():
        os.utime(ziel)
        return ziel
    auftrag = dict(datei=str(V.NAS / x['datei']), platte=d['platte'])
    if x['form'] == 'bahnen':
        auftrag.update(bahnen=True, grob=x['id'] in nur_bahnen('grob'))
    elif x['form'] != 'datei':
        auftrag['stl'] = {os.path.basename(t).lower(): str(V.NAS / _formweg(dict(formen=_lage['formen']), t, erst)) for t in d['teile']}
    NETZE.mkdir(parents=True, exist_ok=True)
    alt = sorted((f for f in NETZE.iterdir() if f.is_dir()), key=lambda f: f.stat().st_mtime)
    for f in alt[:-11]:          # (a cache: the newest dozen stays)
        shutil.rmtree(f, ignore_errors=True)
    work = Path(tempfile.mkdtemp(prefix='.neu-', dir=NETZE))
    try:
        (work / 'auftrag.json').write_text(json.dumps(auftrag), encoding='utf-8')
        r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', str(HIER / 'archiv_netz.py'), 'lesen', str(work / 'auftrag.json'), str(work)], capture_output=True, text=True, timeout=240)
        if r.returncode < 0:          # (stopped from outside, by a new version going live: says nothing about the file)
            raise RuntimeError('Beim Lesen der Form unterbrochen. Noch einmal, bitte.')
        if r.returncode or not (work / 'teile.json').is_file():
            print('archiv form %s: %s' % (x['datei'], r.stderr[-500:]), flush=True)
            raise ValueError('Die Form in dieser Datei lässt sich nicht lesen.')
        shutil.rmtree(ziel, ignore_errors=True)
        os.replace(work, ziel)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return ziel


NURBAHNEN = ABLAGE.werkstatt('archiv_bahnen.json')          # [ids of prints whose model on the server is another one than what was printed: a later version of the same name, or its pieces lay otherwise]
_nurbahnen = {}


def nur_bahnen(wie=''):
    """wie 'grob': those whose outlines are taken with fewer corners, because Bambu Studio did not come to an end with all of them"""
    f, m = NURBAHNEN.with_name(NURBAHNEN.stem + '_grob.json') if wie else NURBAHNEN, _nurbahnen.setdefault(wie, dict(t=-1.0, l=set()))
    try:
        t = f.stat().st_mtime
        if t != m['t']:
            m.update(t=t, l=set(json.loads(f.read_text(encoding='utf-8'))))
    except (OSError, ValueError):
        pass
    return m['l']


def nimm_grob(ident):
    f = NURBAHNEN.with_name(NURBAHNEN.stem + '_grob.json')
    tmp = f.with_suffix('.tmp')
    tmp.write_text(json.dumps(sorted(nur_bahnen('grob') | {ident})), encoding='utf-8')
    os.replace(tmp, f)


def nimm_bahnen(ident):
    """from now on this print's shape is read out of its paths, not taken from the model that was found (werkstatt_x2dvorrat has laid both upon each other)"""
    l = sorted(nur_bahnen() | {ident})
    NURBAHNEN.parent.mkdir(parents=True, exist_ok=True)
    tmp = NURBAHNEN.with_suffix('.tmp')
    tmp.write_text(json.dumps(l), encoding='utf-8')
    os.replace(tmp, NURBAHNEN)
    x = finde(ident)
    x['form'] = 'bahnen'
    return x


_gestuetzt = {}


def _mit_stuetzen(x):
    """was it printed on supports? What its paths say counts, not the setting: in Bambu Studio they can be switched on for one object alone, and then the file's own settings say "none" """
    d = x['d']
    k = (x['datei'], d.get('platte'))
    if k not in _gestuetzt:
        try:
            with zipfile.ZipFile(V.NAS / x['datei']) as z:
                _gestuetzt[k] = b'; FEATURE: Support' in z.read('Metadata/plate_%d.gcode' % d['platte'])
        except (OSError, KeyError, zipfile.BadZipFile):
            _gestuetzt[k] = False
    return _gestuetzt[k]


def _wie(x):
    """the old file's own settings that make the shape (werkstatt_x2d.WIE)"""
    import werkstatt_x2d as X
    try:
        with zipfile.ZipFile(V.NAS / x['datei']) as z:
            j = json.loads(z.read('Metadata/project_settings.config'))
    except (OSError, KeyError, ValueError, zipfile.BadZipFile):
        return {}
    eins = lambda v: str(v[0] if isinstance(v, list) and v else v)
    return {k: eins(j[k]) for k in (*X.WIE, *(X.WIE_FORM if x['form'] == 'datei' else ())) if j.get(k) not in (None, [], '') and re.fullmatch(r'[\w%.,+ -]{1,40}', eins(j[k]))}


def slicer(ident):
    """the entry as the slicer takes a project: {teile, start, hinweise}. A part is one object of the file, turned (m) and placed (x, y: the middle of its box) as it was printed
    (fest); f counts into start.filamente; start.einst: the settings it was cut with. An object of several pieces (writing in another colour) has 'stuecke': its triangles come in that order"""
    import werkstatt_x2d as X
    x = finde(ident)
    d, roh = x['d'], x['laeufe'][0]['roh']
    t = json.loads((_teile(x) / 'teile.json').read_text(encoding='utf-8'))
    hinweise, fil, nr = list(t.get('hinweise') or []), [], {}
    spulen = _spulen_dazu([_filament(d, f, roh) for f in d['fil']])
    for f, sp in zip(d['fil'], spulen):
        s = stoff(f['idx'], f['typ'], roh)
        if s not in DR.filamente():
            hinweise.append('War aus %s. Das kennt der Slicer noch nicht.' % s)
            s = 'PETG'
        nr[f['n']] = len(fil)
        fil.append(dict(stoff=s, farbe=(_farbe(d, f) or X.FARBE.get(s, '#9AA0A6')).upper(), duese=2 if f['duese'] == 2 and s != 'TPU' and DR.zwei() else 1, spule=sp, gramm=f['g']))
    if d.get('vase'):
        hinweise.append('War im Vasen-Modus gedruckt, den kennt der Slicer nicht.')
    if d.get('drucker') not in (DR.kurz(), ''):
        hinweise.append('War für den %s geslict.' % d['drucker'])
    f0, teile = (lambda e: nr.get(e, 0)), []
    for p in t['teile']:
        p['f'] = f0(p.pop('ext'))
        for s in p.get('stuecke') or []:
            s['f'] = f0(s.pop('ext'))
        p['name'], farbe = x['name'] if len(t['teile']) == 1 and p['name'].startswith(('Teil', 'Assembly', 'Object')) else lesbar(p['name'])[0], fil[p['f']]
        teile.append(dict(p, material=farbe['stoff'], filament=farbe['stoff'], farbe=farbe['farbe'], grund='So lag es beim Druck' if p['fest'] else '', gelegt=p['fest']))
    _stuecknamen(x, teile, fil)
    duese = min(DR.groessen(), key=lambda k: abs(float(k) - (d.get('duese') or .4)))          # (as it was)
    lagen = sorted(DR.lagen(duese), key=lambda l: abs(float(l) - d.get('lage', .2)))
    wie = dict(_wie(x), **({'wall_generator': 'arachne'} if any(h.startswith('Feine Linien') for h in hinweise) else {}))          # (a joint of one line's width: the other way draws it twice)
    start = dict(filamente=fil, lage=lagen[0], duese=duese, wie=wie, einst=dict(muster=d.get('muster') or 'grid', fuellung=d.get('fuellung', 15), waende=min(12, d.get('waende', 2)), stuetzen='baum' if d.get('stuetzen', 'aus') == 'aus' and d.get('gcode') and _mit_stuetzen(x) else d.get('stuetzen', 'aus'), nurbett=bool(d.get('nurbett')),
                 winkel=min(80, max(5, d.get('winkel') or 30)), rand=d.get('rand', 'auto'), randbreite=min(30, max(1, d.get('randbreite') or 5)), platte=d.get('platte_art') or 'textur'))
    return dict(teile=teile, start=start, hinweise=hinweise)


def _stuecknamen(x, teile, fil):
    """the pieces of a thing of several colours get a name one can tap and say: the body, the writing (many small bodies, thin), an inlay; and where it lies"""
    if not any(p.get('stuecke') for p in teile):
        return
    o = _teile(x)
    f = o / 'stuecke.json'
    try:
        if not f.is_file():
            auf, neu = o / 'stuecke.auftrag', o / 'stuecke.neu'
            auf.write_text(json.dumps(dict(netze=str(o))), encoding='utf-8')
            r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', str(HIER / 'archiv_netz.py'), 'stuecke', str(auf), str(neu)], capture_output=True, text=True, timeout=120)
            if r.returncode:
                raise RuntimeError(r.stderr[-300:])
            os.replace(neu, f)
        je = json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError, RuntimeError, subprocess.TimeoutExpired) as e:
        print('archiv stuecke %s: %s' % (x['id'], str(e)[:300]), flush=True)
        return
    for p in teile:
        l = je.get(p['id']) or []
        if not l or len(l) != len(p.get('stuecke') or []):
            continue
        lo, hi = min(q['lo'][2] for q in l), max(q['hi'][2] for q in l)
        raum = [(q['hi'][0] - q['lo'][0]) * (q['hi'][1] - q['lo'][1]) * (q['hi'][2] - q['lo'][2]) for q in l]
        gross, je_name = raum.index(max(raum)), {}
        for n, (s, q) in enumerate(zip(p['stuecke'], l)):
            dick = q['hi'][2] - q['lo'][2]
            wo = '' if n == gross or dick > .5 * (hi - lo) else 'unten' if q['lo'][2] < lo + .5 else 'oben' if q['hi'][2] > hi - .5 else ''
            s.update(name='Körper' if n == gross else 'Schrift' if q['inseln'] > 3 and dick < 4 else 'Einlage' if dick < 4 else 'Teil', wo=wo)
            je_name.setdefault(s['name'], []).append(s)
        for l2 in je_name.values():
            for s in l2 if len(l2) > 1 else []:
                import werkstatt_zusammenbau
                s['name'] += ' ' + werkstatt_zusammenbau._farbname(fil[s['f']]['farbe'])


def _spulen_dazu(fil):
    """the spool of the stock that fits each filament, or ''"""
    try:
        import werkstatt_verbrauch as B
        return [B.passende(f['stoff'], f['farbe'], 2 if f['duese'] == 'rechts' else 1) for f in fil]
    except Exception as e:
        print('archiv spulen:', type(e).__name__, str(e)[:160], flush=True)
        return [''] * len(fil)


def netz(ident, teil):
    """a part's triangles in its own frame, millimetres: float32 x y z per corner, gzip (as slicer/netz of a project)"""
    if not re.fullmatch(r'\d{1,3}', str(teil)):
        raise LookupError('Dieses Teil gibt es nicht.')
    try:
        return (_teile(finde(ident)) / (str(teil) + '.f32.gz')).read_bytes()
    except OSError as e:
        raise LookupError('Dieses Teil gibt es nicht.') from e


def legen(ident, liste, ordner):
    """what the slicer cuts: [{id, m, x, y}] -> STL files in `ordner` as they lie on the bed, [{datei, gr: [x, y, z], stuecke: [files]}] in the same order.
    The pieces of an object keep their place to each other; its lowest point lies on the bed"""
    ordner = Path(ordner)
    auf = ordner / 'legen.json'
    try:
        teile = [dict(id=str(t['id']), m=[float(a) for a in t['m']], x=float(t['x']), y=float(t['y'])) for t in liste]
    except (KeyError, TypeError, ValueError):
        raise ValueError('Lage des Teils unklar.') from None
    auf.write_text(json.dumps(dict(netze=str(_teile(finde(ident))), teile=teile)), encoding='utf-8')
    r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', str(HIER / 'archiv_netz.py'), 'legen', str(auf), str(ordner)], capture_output=True, text=True, timeout=240)
    if r.returncode:
        print('archiv legen %s: %s' % (ident, r.stderr[-500:]), flush=True)
        raise ValueError('Die Teile ließen sich nicht auf das Bett legen.')
    return json.loads((ordner / 'gelegt.json').read_text(encoding='utf-8'))


def gelegt(ident, liste):
    """the same for werkstatt_slicer.schneiden: [(the STL, [x, y, z] of its box)]"""
    with tempfile.TemporaryDirectory(prefix='legen-', dir=NETZE) as d:
        return [((Path(d) / t['datei']).read_bytes(), t['gr'], [(Path(d) / s).read_bytes() for s in t.get('stuecke') or []]) for t in legen(ident, liste, d)]


def projektname(ident):
    """what stands for the project's name when a print of the archive is cut anew: its own"""
    import werkstatt_bambu
    n = finde(ident)['name']
    return V.safe((werkstatt_bambu.namen().get(n) or {}).get('deutsch') or n, 'Druck')[:40]


# ---------------------------------------------------------------- films and files
def _weg(x, n, was):
    if not re.fullmatch(r'\d{0,4}', str(n or '')) or int(n or 0) >= len(x['laeufe']):
        raise LookupError('Diesen Druck gibt es nicht.')
    r = x['laeufe'][int(n or 0)]
    w = r['film'] if was == 'film' else r['datei'] if r['sicher'] else None
    if not w and was == 'datei' and not int(n or 0):
        w = x['datei']
    if not w:
        raise LookupError('Diese Datei gibt es nicht.')
    return w


def senden(h, pfad, typ, name=None):
    """a big file of the NAS, piece by piece; a player asks with Range"""
    try:
        f = open(pfad, 'rb')
    except OSError:
        return h._send(404, {'error': 'Diese Datei liegt nicht mehr auf dem Server.'})
    with f:
        st = os.fstat(f.fileno())
        gross, ab, bis, code = st.st_size, 0, st.st_size - 1, 200
        m = re.fullmatch(r'bytes=(\d*)-(\d*)', (h.headers.get('Range') or '').strip())
        if m and (m[1] or m[2]):
            ab, bis = (int(m[1]), min(gross - 1, int(m[2]) if m[2] else gross - 1)) if m[1] else (max(0, gross - int(m[2])), gross - 1)
            if ab > bis:
                h.send_response(416)
                h.send_header('Content-Range', 'bytes */%d' % gross)
                h.send_header('Content-Length', '0')
                h.end_headers()
                return None
            code = 206
        h.send_response(code)
        h.send_header('Content-Type', typ)
        h.send_header('Content-Length', str(bis - ab + 1))
        h.send_header('Accept-Ranges', 'bytes')
        h.send_header('ETag', '"%x-%x"' % (gross, st.st_mtime_ns))
        h.send_header('Cache-Control', 'private, max-age=3600')
        h.send_header('X-Content-Type-Options', 'nosniff')
        if code == 206:
            h.send_header('Content-Range', 'bytes %d-%d/%d' % (ab, bis, gross))
        if name:
            h.send_header('Content-Disposition', 'attachment; filename="%s"; filename*=UTF-8\'\'%s' % (re.sub(r'[^A-Za-z0-9 ._+-]+', '_', name), quote(name, safe='')))
        h.end_headers()
        if h.command == 'HEAD':
            return None
        f.seek(ab)
        rest = bis - ab + 1
        try:
            while rest > 0:
                b = f.read(min(262144, rest))
                if not b:
                    break
                h.wfile.write(b)
                rest -= len(b)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            h.close_connection = True          # (skipped on in the film, or closed)
    return None


def http(h, sub, q, req=None):
    """/werkstatt/archiv/film and /datei?id=…&n=…; /werkstatt/archiv/<id>/slicer… is the slicer with this print on its bed (werkstatt_slicer.http, the same calls as in a project)"""
    eins, m = lambda k: (q.get(k) or [''])[0], re.fullmatch(r'([0-9a-f]{12})/(slicer(?:/[a-z]{2,12})?)', sub)
    if m:
        import projects as P
        import werkstatt_slicer as S
        finde(m[1])
        with P.database() as db:
            return S.http(h, db, 'archiv-' + m[1], m[2], req is not None, req, q)
    if sub in ('film', 'datei') and req is None:
        w = _weg(finde(eins('id')), eins('n'), sub)
        typ = {'mp4': 'video/mp4', 'avi': 'video/x-msvideo'}.get(w.rsplit('.', 1)[-1].lower(), 'application/octet-stream')
        return senden(h, V.NAS / w, typ, None if sub == 'film' and typ == 'video/mp4' and not eins('laden') else re.sub(r'^\d{8}', '', os.path.basename(w)))
    return h._send(404, {'error': 'Not found.'})


if __name__ == '__main__':          # (for whoever looks after it: what the archive holds; writes nothing)
    ix, t0 = dict(fassung=FASSUNG, dateien={}, projekte={}, formen={}, gesucht=0), time.time()
    da = _durchsehen()
    for w in da:
        if w.lower().endswith('.3mf'):
            _lies(ix, w, da[w])
    t1 = time.time()
    _zusammen(ix, da)
    print(json.dumps(dict(dateien=len(da), gelesen=len(ix['dateien']), eintraege=len(_lage['e']), laeufe=len(_lage['laeufe']), lesen_s=round(t1 - t0, 2), ordnen_s=round(time.time() - t1, 2))), file=sys.stdout)

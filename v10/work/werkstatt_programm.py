"""vibeFab: a milling program that lies in a project's folder and is not yet an order at the mill. It is viewed like one (in 3D, step by step, with its instructions), and one button makes an order of it.

  kennung(weg)            'Projects/<project>/<folder>@0': the name under which werkstatt_fassungen, the 3D view and the pictures know it, as they know an earlier version of an order ('<order>@<nr>')
  blatt(weg)              its page: jobs, bits, board, instructions, and why it must not run, if so (sperre)
  mappe(k), packen(k, z)  the same as an order, for the 3D view (werkstatt_zeit)
  auftrag(weg, bits, material)   an order at the mill, through vibemill's own last step (werkstatt_abschluss): it checks, asks for what is missing and may say no. Nothing moves by it

Which bit a number means is written in the program only in words. For the picture the nearest one of the catalogue will do; for an order the user confirms every single one.

Two things lock a program. gesperrt.json in its folder ({grund, seit}): it ran, and it went wrong. And the paths themselves (lose): several pieces that come loose in one channel, held by nothing but tape, jam and break the bit.
Then they need tabs, or the skin stays and is cut out by hand."""
import json
import os
import re
import shutil
import subprocess
import time
import tomllib
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F
import werkstatt_vibemill as V

WEG = re.compile(r'Projects/[^/]+(?:/[^/]+)+')
BILD = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.svg': 'image/svg+xml'}
_merk = {}


def ist(kennung):
    return str(kennung).startswith('Projects/')


def kennung(weg):
    return weg + '@0'


def _ordner(weg):
    weg = str(weg).removesuffix('@0').strip('/')
    if not WEG.fullmatch(weg) or any(t in ('..', '.', 'hand') or t[:1] in '._' for t in weg.split('/')):
        raise LookupError('Dieses Programm gibt es nicht.')
    o = V.NAS / weg
    if not o.is_dir() or not _nc(o):
        raise LookupError('Dieses Programm gibt es nicht mehr.')
    return o


def _nc(o):
    return sorted((f.name for f in o.iterdir() if f.suffix.lower() == '.nc' and f.is_file()), key=F.folge)


def _lies(f):
    try:
        return json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


# ---------------------------------------------------------------- what stands in the program
def _kopf(f):
    """{bits: {number: its name in the program}, stock: [l, b, t] or None}: read once per file"""
    s = f.stat()
    k = ('kopf', str(f), s.st_size, s.st_mtime_ns)
    if k not in _merk:
        bits, nr, stock = {}, [], None
        with f.open(encoding='utf-8', errors='replace') as d:
            for l in d:
                if l[:1] == '(':
                    m = re.match(r'\((?:=+\s*)?(?:.*- )?T(\d+)[ :]+(.*?)\s*(?:=+)?\)', l)
                    if m and int(m[1]) not in bits:
                        bits[int(m[1])] = re.sub(r':\s*\d.*$', '', m[2]).strip()
                    m = stock is None and re.search(r'(\d+(?:[.,]\d+)?)\s*x\s*(\d+(?:[.,]\d+)?)(?:\s*x\s*|\s*mm,\s*)(\d+(?:[.,]\d+)?)(?:\s*mm)?(?:\s*dick)?', l) if re.search(r'brett|stock|rohling|werkst', l, re.I) else None
                    if m:
                        stock = [float(q.replace(',', '.')) for q in m.groups()]
                elif 'M6' in l:
                    m = re.search(r'\bT(\d+)\s*M0?6\b|\bM0?6\s*T(\d+)\b', l)
                    if m:
                        nr.append(int(m[1] or m[2]))
        _merk[k] = dict(bits={t: bits.get(t, '') for t in dict.fromkeys(nr) if t < 900}, stock=stock)
    return _merk[k]


def _katalog():
    """vibemill's catalogue with what the user has of it: [{id, name, typ, d, l, dose, etikett, erkennung, da}]"""
    o = ABLAGE.stamm('daten')
    try:
        k = ('katalog', (o / 'fraeser.toml').stat().st_mtime_ns, (o / 'bestand.toml').stat().st_mtime_ns)
        if k not in _merk:
            hat = {}
            for b in tomllib.loads((o / 'bestand.toml').read_text(encoding='utf-8')).get('bit') or []:
                if b.get('status') == 'bestand':
                    hat[b['fraeser']] = hat.get(b['fraeser'], 0) + int(b.get('anzahl') or 0)
            _merk[k] = [dict({n: q.get(n) for n in ('id', 'name', 'typ', 'd', 'l', 'dose', 'etikett', 'erkennung')}, da=hat.get(q['id'], 0)) for q in tomllib.loads((o / 'fraeser.toml').read_text(encoding='utf-8'))['fraeser']]
        return _merk[k]
    except (OSError, ValueError, KeyError) as e:
        print('programm katalog: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
        return []


ARTEN = (('kugel', r'kugel|ball'), ('fase', r'fase|chamfer'), ('v', r'gravur|stichel|v-?bit|spitz'), ('bohrer', r'bohr|drill'), ('maiskolben', r'mais|corn'), ('gewinde', r'gewinde'), ('flach', r'spiral|flach|schaft|finger|fraes|end ?mill|vhm'))


def _naechster(text):
    """the bit of the catalogue that fits these words best -> its id or ''"""
    t = str(text).lower().replace(',', '.')
    zahlen, best = [float(z) for z in re.findall(r'\d+(?:\.\d+)?', t)], (0, '')
    art = next((a for a, m in ARTEN if re.search(m, t)), '')
    for q in _katalog():
        typ = str(q['typ'] or '')
        p = 4 * bool(art and typ.startswith(art)) - 4 * bool(art and not typ.startswith(art))
        name = str(q['name']).lower().replace(',', '.')
        p += sum(1.5 for z in zahlen if re.search(r'(?<![\d.])%s(?![\d.])' % re.escape('%g' % z), name))
        p += 2 * bool(q['dose'] and re.search(r'%se?\w* dose' % re.escape(str(q['dose']).replace('ü', 'ue')), t.replace('ü', 'ue')))
        p += .5 * (('metal' in t) == ('metal' in name)) + .2 * bool(q['da'])
        best = max(best, (p, q['id']))
    return best[1] if best[0] > 2 else ''


def _bits(o):
    """[{t, name, id, sicher}]: sicher where the folder itself says which one was meant"""
    fest, aus = _lies(o / 'mappe.json').get('bits') or {}, {}
    for n in _nc(o):
        for t, name in _kopf(o / n)['bits'].items():
            aus[t] = aus.get(t) or name
    return [dict(t=t, name=name, id=str(fest.get(str(t)) or _naechster(name)), sicher=str(t) in fest) for t, name in sorted(aus.items())]


def _brett(o):
    """[l, b, t] of the board the programs are written for"""
    m = re.search(r'(\d+(?:[.,]\d+)?)\s*[x×]\s*(\d+(?:[.,]\d+)?)\s*[x×]\s*(\d+(?:[.,]\d+)?)', str(_lies(o / 'mappe.json').get('material') or ''))
    return [float(q.replace(',', '.')) for q in m.groups()] if m else next((s for n in _nc(o) for s in [_kopf(o / n)['stock']] if s), None)


def _titel(o):
    m = _lies(o / 'mappe.json').get('titel')
    try:
        z = (o / 'EINRICHTEN.md').read_text(encoding='utf-8', errors='replace').splitlines()[0].lstrip('# ').strip()
    except (OSError, IndexError):
        z = ''
    teile = [t.strip() for t in re.split(r' – | · ', str(m or z)) if t.strip()]
    return (teile[1] if m and len(teile) > 1 else teile[0]) if teile else re.sub(r'[-_]v\d+$', '', o.name).replace('_', ' ').replace('-', ' ').capitalize()


def _holz(o):
    m = str(_lies(o / 'mappe.json').get('material') or '')
    if m:
        return m
    try:
        z = [t.strip() for t in (o / 'EINRICHTEN.md').read_text(encoding='utf-8', errors='replace').splitlines()[0].split(' · ')[1:]]
    except (OSError, IndexError):
        z = []
    import werkstoff
    b = _brett(o)
    return ' '.join(x for x in (next((t for t in z if werkstoff.art(t)[0]), ''), ' × '.join(('%g' % q).replace('.', ',') for q in b) + ' mm' if b else '') if x)


# ---------------------------------------------------------------- must it run?
LOSE = r'''
import json, sys
import numpy as np
from PIL import Image, ImageDraw
from scipy.ndimage import binary_dilation, label
a = json.load(sys.stdin); R = .25; L, B = a['brett'][:2]; W, H = int(L / R) + 1, int(B / R) + 1
im = Image.new('1', (W, H)); d = ImageDraw.Draw(im); x = y = 0.0; z = 9.0; t = None
import re
zahl = re.compile(r'([XYZ])(-?\d+\.?\d*)'); wz = re.compile(r'\bT(\d+)\s*M0?6\b')
for f in a['dateien']:
    for l in open(f, encoding='utf-8', errors='replace'):
        if l[:1] in '(;': continue
        m = wz.search(l)
        if m: t = m[1]
        if l[:1] != 'G' and l[:1] not in 'XYZ': continue
        w = dict(zahl.findall(l)); nx, ny, nz = float(w.get('X', x)), float(w.get('Y', y)), float(w.get('Z', z))
        if min(z, nz) <= -a['brett'][2] + .02 and l[:2] != 'G0' and max(z, nz) <= -a['brett'][2] + .6:
            r = a['radius'].get(t, 0)
            if r > .4:
                p, q = (x / R, y / R), (nx / R, ny / R); d.line([p, q], fill=1, width=max(1, round(2 * r / R)))
                for c in (p, q): d.ellipse([c[0] - r / R, c[1] - r / R, c[0] + r / R, c[1] + r / R], fill=1)
        x, y, z = nx, ny, nz
durch = np.asarray(im, bool); fest, n = label(~durch); rand = set(np.unique(np.concatenate([fest[0], fest[-1], fest[:, 0], fest[:, -1]])))
frei = [k for k in range(1, n + 1) if k not in rand and (fest == k).sum() * R * R > 120]; eng = False
if len(frei) > 1 and a['brett'][2] > 8:          # (a piece more than twice as tall as the channel is wide tilts and jams; flat ones only lie there: 28 parts of the bird house at a time, out of plywood)
    breit = max(1, round(a['brett'][2] / 2 / R))
    for k in frei:
        nah = np.unique(fest[binary_dilation(fest == k, iterations=breit)]); eng = eng or any(q in frei and q != k for q in nah)
print(json.dumps(dict(frei=len(frei), eng=eng)))
'''


def lose(o, brett, bits):
    """{frei: how many pieces come loose, eng: do two of them stand in one narrow channel}: out of the paths that go through the board"""
    dateien = [o / n for n in _nc(o)]
    k = ('lose', tuple((str(f), f.stat().st_mtime_ns) for f in dateien), tuple(brett or ()))
    if k in _merk or not brett:
        return _merk.get(k) or {}
    je = {q['id']: q for q in _katalog()}
    radius = {str(b['t']): (je.get(b['id']) or {}).get('d', 0) / 2 for b in bits if (je.get(b['id']) or {}).get('typ') in ('flach', 'maiskolben')}
    try:
        r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', LOSE], input=json.dumps(dict(brett=brett, dateien=[str(f) for f in dateien], radius=radius)), capture_output=True, text=True, timeout=120) if radius else None
        _merk[k] = json.loads(r.stdout) if r and not r.returncode else {}
        if r and r.returncode:
            print('programm lose %s: %s' % (o.name, r.stderr[-300:]), flush=True)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        print('programm lose %s: %s: %s' % (o.name, type(e).__name__, str(e)[:160]), flush=True)
        _merk[k] = {}
    return _merk[k]


def sperre(o, brett, bits):
    """why it must not run like this, '' when nothing speaks against it"""
    g = _lies(o / 'gesperrt.json')
    if g.get('grund'):
        return str(g['grund'])[:400]
    l = lose(o, brett, bits)
    if l.get('eng'):
        return '%d Teile lösen sich beim Ausschneiden im selben Kanal und halten dann nur noch am Klebeband. Verkeilen sie sich, bricht der Fräser. Es fehlen Haltestege.' % l['frei']
    return ''


# ---------------------------------------------------------------- the page
def auftrag_dazu(weg):
    """the order at the mill that was made of this folder, '' when there is none"""
    import werkstatt_projekt as PT
    return PT.beim_fraesdienst().get(str(weg).removesuffix('@0').strip('/')) or ''


def blatt(weg):
    import werkstatt_fassungen as FA
    import werkstatt_projekte as PJ
    o = _ordner(weg)
    weg = o.relative_to(V.NAS).as_posix()
    bits, brett, katalog = _bits(o), _brett(o), {q['id']: q for q in _katalog()}
    b = FA._blatt(o).get('dateien') or {}
    minuten = lambda d: round(((b.get(d) or {}).get('blatt') or b.get(d) or {}).get('laufzeit_min') or 0) if isinstance(b, dict) else 0
    try:
        veraltet = (o / 'VERALTET.md').read_text(encoding='utf-8', errors='replace').strip()[:300]
    except OSError:
        veraltet = ''
    art = lambda i: F.FR.fraeser(None, katalog[i]['name'], katalog[i]['dose']) if i in katalog else None
    return dict(kennung=kennung(weg), weg=weg, titel=_titel(o), projekt=PJ._titel(weg.split('/')[1]), material=_holz(o), brett=brett, wann=time.strftime('%d.%m.%Y', time.localtime(max((o / n).stat().st_mtime for n in _nc(o)))),
                jobs=[dict(datei=n, voll=FA._namen(dict(projekt=weg.split('/')[1]), [n]).get(n) or n[:-3], min=minuten(n)) for n in _nc(o)], bits=[dict(b, fraeser=art(b['id']), da=(katalog.get(b['id']) or {}).get('da', 0)) for b in bits],
                katalog=[dict(id=q['id'], name=q['name'], dose=q['dose'], da=q['da'], fraeser=art(q['id'])) for q in sorted(katalog.values(), key=lambda q: (not q['da'], q['name']))], schritte=FA._schritte(o), veraltet=veraltet,
                sperre=sperre(o, brett, bits), mappe=auftrag_dazu(weg))


def mappe(k):
    o = _ordner(k)
    b = _brett(o)
    return dict(id=str(k), titel=_titel(o), projekt=str(k).split('/')[1], werkstueck=_titel(o), material=_holz(o), erstellt=time.strftime('%d.%m.%Y %H:%M', time.localtime(o.stat().st_mtime)), ordner=str(o), bits=_auftragsbits(o, {}), jobs=[dict(datei=n) for n in _nc(o)], stock=b)


def _auftragsbits(o, wahl):
    je, out = {q['id']: q for q in _katalog()}, []
    for b in _bits(o):
        q = je.get(wahl.get(str(b['t'])) or b['id'])
        if q:
            out.append(dict(t=b['t'], beschriftung='', fraeser=q['id'], **{'in': [n for n in _nc(o) if b['t'] in _kopf(o / n)['bits']]}, name=q['name'], d=q['d'], l=q['l'], etikett=q['etikett'] or '', dose=q['dose'] or '', erkennung=q['erkennung'] or ''))
    return out


def packen(k, ziel):
    """the folder as an order would lie at the mill, under ziel/CNC/_bereit -> its id"""
    return als_auftrag(_ordner(k), mappe(k), ziel)


def handschritte(o):
    """what is done by hand between its programs, as the engine reads it (vibemill/extern.py)"""
    import sys
    q = str(ABLAGE.bildcode())
    if q not in sys.path:
        sys.path.append(q)
    from vibemill import extern
    return [extern.fuer_auftrag(extern.lesen(f, o)) for f in extern.dateien(o)]


def als_auftrag(o, m, ziel):
    import hashlib
    z = ziel / 'CNC' / '_bereit' / 'Programm'
    (z / 'makera').mkdir(parents=True)
    dateien = []
    for n in _nc(o):
        shutil.copyfile(o / n, z / 'makera' / n)
        dateien.append(dict(datei=n, bytes=(o / n).stat().st_size, sha256=hashlib.sha256((o / n).read_bytes()).hexdigest(), werkzeuge=list(_kopf(o / n)['bits']), beschriftung={}, kopf=[], laufzeit_min=0))
    if (o / 'einrichten.json').is_file():
        shutil.copyfile(o / 'einrichten.json', z / 'einrichten.json')
    (z / 'auftrag.json').write_text(json.dumps(dict(name='Programm', titel=m['titel'], material=m['material'], erstellt=m['erstellt'], beschreibung='', dateien=dateien, bits=m['bits'], extern=handschritte(o)), ensure_ascii=False), encoding='utf-8')
    return '_bereit/Programm'


def bild(k, name):
    f = _ordner(k) / Path(str(name or '')).name
    if f.suffix.lower() not in BILD or not f.is_file():
        raise LookupError('Dieses Bild gibt es nicht.')
    return BILD[f.suffix.lower()], f.read_bytes()


def datei(k, name):
    o = _ordner(k)
    if name not in _nc(o):
        raise LookupError('Diese Datei gibt es nicht.')
    return o / name


# ---------------------------------------------------------------- the button
def auftrag(weg, bits, material=''):
    """-> {mappe}: an order at the mill. bits: {number: id of the catalogue}, each one confirmed by the user"""
    import werkstatt_abschluss as AB
    import werkstatt_projekte as PJ
    o = _ordner(weg)
    weg = o.relative_to(V.NAS).as_posix()
    da = auftrag_dazu(weg)
    if da:
        return dict(mappe=da)
    nein = sperre(o, _brett(o), _bits(o))
    if nein:
        raise ValueError('So nicht noch einmal: ' + nein)
    gibt, brauch = {q['id'] for q in _katalog()}, [str(b['t']) for b in _bits(o)]
    wahl = {t: str((bits or {}).get(t) or '') for t in brauch}
    if any(w not in gibt for w in wahl.values()):
        raise ValueError('Sag erst für jede Nummer, welcher Fräser es ist.')
    f, titel = o / 'mappe.json', '%s – %s' % (PJ._titel(weg.split('/')[1]), _titel(o))
    alt = f.read_bytes() if f.is_file() else None
    f.write_text(json.dumps(dict(_lies(f), bits=wahl, titel=titel, material=str(material or '').strip()[:160] or _holz(o)), ensure_ascii=False, indent=1), encoding='utf-8')
    try:
        mid = AB.uebernehmen(o, titel)
    except Exception:
        if alt is None:
            f.unlink(missing_ok=True)
        else:
            f.write_bytes(alt)
        raise
    import werkstatt_projekt as PT
    PT._mf['t'] = 0
    return dict(mappe=mid)

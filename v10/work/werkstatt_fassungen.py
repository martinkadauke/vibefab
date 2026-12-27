"""vibeFab: the earlier versions of an order at the mill, like those of a plan: every one with its date and what was changed, open to look at, and one tap takes it back, as a new version.

vibemill keeps in auftrag.json where each version came from and what its files were. A new version is a new folder beside the old one (Projects/<project>/fraesen/<piece>-v2), so the old files are
still there. A folder that was changed in place has only its last state: the ones before it stand in the list with their date, without anything to open.

  liste(folder)            all versions, the newest first
  eine(folder, nr)         one of them: its jobs, why it was replaced, its instructions
  mappe('<folder>@<nr>')   the same as an order, for the 3D view (werkstatt_zeit) · packen() lays it out the way vibemill's own code reads it
  bild(), datei()          a picture or a job file out of it
  nehmen(folder, nr)       this one again: copied as the newest version and handed to vibemill"""
import hashlib
import json
import re
import shutil
import time
from pathlib import Path

import nasweg
import werkstatt_fraese as F
import werkstatt_programm as PG

NAME = re.compile(r'[^/\\]{1,140}')
BILD = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.svg': 'image/svg+xml'}
_summe, _merk = {}, {}


def _auftrag(mid):
    try:
        return json.loads((F.V.NAS / 'CNC' / str(mid) / 'auftrag.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise LookupError('Diesen Auftrag gibt es nicht mehr.') from None


def _mappe(mid):
    m = next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == mid), None)
    if not m or str(mid).startswith('hand/'):
        raise LookupError('Diesen Auftrag gibt es nicht mehr.')
    return m


def _ordner(quelle):
    """vibemill writes the folder as Windows names it. Only folders of a project are opened"""
    t = nasweg.rest(quelle)
    p = F.V.NAS / t
    return p if t.startswith('Projects/') and p.is_dir() else None


def _alle(mid):
    a = _auftrag(mid)
    l = [dict(quelle=f.get('quelle'), erstellt=f.get('erstellt'), dateien=f.get('dateien') or {}) for f in a.get('fassungen') or []]
    l.append(dict(quelle=a.get('quelle'), erstellt=a.get('erstellt'), dateien={d['datei']: d.get('sha256') for d in a.get('dateien') or [] if d.get('datei')}))
    return [dict(f, nr=i + 1) for i, f in enumerate(l)], a


def _iso(t):
    return re.sub(r'^(\d\d)\.(\d\d)\.(\d{4})', r'\3-\2-\1', str(t or ''))


def _warum(o):
    """what is written in the folder about why it holds no more ('' too when the folder is gone)"""
    try:
        t = (o / 'VERALTET.md').read_text(encoding='utf-8') if o else ''
    except OSError:
        return ''
    t = ' '.join(re.sub(r'^#+\s*', '', t, flags=re.M).replace('*', '').replace('`', '').split())
    if re.match(r'Ersetzt durch \S+ \(vibeFab', t):
        return ''
    t = re.sub(r'^(?:Es gilt|Gilt|Ersetzt durch|Neu ist|Veraltet[,:]?)[^:]{0,80}:\s*', '', t)
    return t if len(t) <= 260 else t[:260].rsplit(' ', 1)[0] + ' …'


def _namen(m, dateien):
    nr = lambda d: (re.match(r'(\d+[a-z]?)_', d) or [None, ''])[1]
    return {d: (nr(d) + ' ' + F.jobname(d, m.get('werkstueck'), m.get('projekt'))).strip() for d in dateien}


def liste(mid):
    import werkstatt_fraesjob as J
    m = _mappe(mid)
    alle, _ = _alle(mid)
    out = []
    for i, f in enumerate(alle):
        vor, d = alle[i - 1]['dateien'] if i else {}, f['dateien']
        n = _namen(m, {**vor, **d})
        letzte, o = not any(q['quelle'] == f['quelle'] for q in alle[i + 1:]), _ordner(f['quelle'])
        jetzt = i == len(alle) - 1
        out.append(dict(nr=f['nr'], wann=J._wann(_iso(f['erstellt'])), jetzt=jetzt, offen=jetzt or bool(o and letzte and d and all((o / x).is_file() for x in d)), warum='' if jetzt or not letzte else _warum(o),
                        anders=[n[x] for x in d if i and x in vor and vor[x] != d[x]], neu=[n[x] for x in d if i and x not in vor], weg=[n[x] for x in vor if x not in d], jobs=len(d)))
    return out[::-1]


def _eine(kennung):
    """'<folder>@<nr>' -> (its order, that version, its folder)"""
    mid, _, nr = str(kennung or '').rpartition('@')
    if not mid or not nr.isdigit():
        raise LookupError('Diese Fassung gibt es nicht.')
    alle, a = _alle(mid)
    f = next((f for f in alle if f['nr'] == int(nr)), None)
    if not f or any(q['quelle'] == f['quelle'] for q in alle[f['nr']:]):
        raise LookupError('Diese Fassung gibt es nicht mehr.')
    o = _ordner(f['quelle'])
    if not o or not f['dateien'] or not all(NAME.fullmatch(d) and (o / d).is_file() for d in f['dateien']):
        raise LookupError('Die Dateien dieser Fassung sind nicht mehr da.')
    return mid, a, f, o


def _blatt(o):
    try:
        return json.loads((o / 'einrichten.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def eine(mid, nr):
    import werkstatt_fraesjob as J
    _, a, f, o = _eine('%s@%s' % (mid, nr))
    m, alle = _mappe(mid), _alle(mid)[0]
    n, jetzt, b = _namen(m, f['dateien']), alle[-1]['dateien'], _blatt(o).get('dateien') or {}
    zeit = {j['datei']: j.get('laufzeit_min') for j in m.get('jobs') or []}

    def minuten(d):
        w = b.get(d) if isinstance(b, dict) else None
        w = (w or {}).get('blatt') or w or {}
        t = w.get('laufzeit_min') or (w.get('laser_min') or 0) + (w.get('fraesen_min') or 0)
        return round(t or (zeit.get(d) if jetzt.get(d) == f['dateien'][d] else 0) or 0)
    return dict(mappe=mid, kennung='%s@%s' % (mid, f['nr']), titel=m.get('titel') or '', nr=f['nr'], wann=J._wann(_iso(f['erstellt'])), warum=_warum(o), jetzt=f['nr'] == len(alle), neueste=len(alle), kann=True,
                jobs=[dict(datei=d, voll=n[d], min=minuten(d), stand='weg' if d not in jetzt else 'gleich' if jetzt[d] == f['dateien'][d] else 'anders') for d in sorted(f['dateien'], key=F.folge)],
                schritte=_schritte(o))


def _schritte(o):
    """its instructions as the plain list the pages draw (werkstatt_fraesjob.bloecke), read from the Markdown"""
    import werkstatt_fraesjob as J
    try:
        z = (o / 'EINRICHTEN.md').read_text(encoding='utf-8').splitlines()
    except OSError:
        return []
    out, absatz, nr = [], [], 0

    def fertig():
        if absatz:
            out.append(dict(a='p', t=J._klar(' '.join(absatz))))
            absatz.clear()
    for l in z[1:]:
        l = re.sub(r'\[([^\]]+)\]\([^)]*\)', r'\1', re.sub(r'(?<!!)[*`_]{1,3}(?=\S)|(?<=\S)[*`]{1,3}', '', l)).rstrip() if '![' not in l else l.strip()
        b, h, p = re.match(r'!\[([^\]]*)\]\(([^)]+)\)', l), re.match(r'#+\s+(.*)', l), re.match(r'\s*(?:[-*•]|(\d+)[.)])\s+(.*)', l)
        if not l.strip() or b or h or p or l.startswith('|'):
            fertig()
        if b and (o / b[2]).suffix.lower() in BILD and NAME.fullmatch(b[2]):
            out.append(dict(a='bild', n=b[2], t=b[1]))
        elif h:
            out.append(dict(a='h', t=J._klar(h[1])))
        elif p:
            out.append(dict(a='li', t=J._klar(p[2]), **(dict(n=int(p[1])) if p[1] else {})))
        elif l.startswith('|'):
            q = [x.strip() for x in l.strip('| ').split('|')]
            if any(re.search(r'\w', x) for x in q):
                out.append(dict(a='tab', t=' · '.join(x for x in q if x)))
        elif l.strip() and not b:
            absatz.append(l.strip())
    fertig()
    return [x for x in out if x.get('t') or x['a'] == 'bild'][:90]


# ---------------------------------------------------------------- for the 3D view
def mappe(kennung):
    """this version as an order of its own, as far as werkstatt_zeit needs one"""
    if str(kennung).startswith('opfer/'):          # (what is planned for a sacrificial piece can be looked at the same way)
        import werkstatt_opferstueck as OP
        return OP.plan_mappe(kennung)
    if str(kennung).startswith('plan/'):          # (a checked plan nobody has handed to the mill yet)
        import werkstatt_cam
        return werkstatt_cam.plan_mappe(kennung)
    if PG.ist(kennung):          # (a program in a project's folder that is no order yet)
        return PG.mappe(kennung)
    mid, _, f, o = _eine(kennung)
    m = _mappe(mid)
    return dict(id=str(kennung), titel='%s · Fassung %d' % (m.get('titel') or '', f['nr']), projekt=m.get('projekt'), werkstueck=m.get('werkstueck'), material=m.get('material'), erstellt=f['erstellt'], ordner=str(o), bits=m.get('bits') or [],
                jobs=[dict(datei=d) for d in sorted(f['dateien'], key=F.folge)])


def packen(kennung, ziel):
    """the folder as it lay at the mill then, under ziel/CNC/_bereit: vibemill's code finds it there like any other -> its id"""
    if str(kennung).startswith('opfer/'):
        import werkstatt_opferstueck as OP
        return OP.plan_packen(kennung, ziel)
    if str(kennung).startswith('plan/'):
        import werkstatt_cam
        m = werkstatt_cam.plan_mappe(kennung)
        return PG.als_auftrag(Path(m['ordner']), m, ziel)
    if PG.ist(kennung):
        return PG.packen(kennung, ziel)
    mid, a, f, o = _eine(kennung)
    name = 'Fassung_%d' % f['nr']
    z = ziel / 'CNC' / '_bereit' / name
    (z / 'makera').mkdir(parents=True)
    for d in f['dateien']:
        shutil.copyfile(o / d, z / 'makera' / d)
    if (o / 'einrichten.json').is_file():
        shutil.copyfile(o / 'einrichten.json', z / 'einrichten.json')
    da = {d.get('datei'): d for d in a.get('dateien') or []}
    bits = {b.get('t'): b for b in a.get('bits') or []}
    try:          # (which bit was meant by a number then may have been another one)
        alt = json.loads((o / 'mappe.json').read_text(encoding='utf-8')).get('bits') or {}
    except (OSError, ValueError):
        alt = {}
    je = {b.get('fraeser'): b for b in a.get('bits') or []}
    for t, w in alt.items():
        if str(t).isdigit() and w in je:
            bits[int(t)] = dict(je[w], t=int(t))
    dateien = []
    for d in sorted(f['dateien'], key=F.folge):
        s = (o / d).read_text(encoding='utf-8', errors='replace')
        dateien.append(dict(da.get(d) or {}, datei=d, bytes=(o / d).stat().st_size, sha256=f['dateien'][d], werkzeuge=sorted({int(x) for x in re.findall(r'^\s*(?:N\d+\s*)?T(\d+)\s*M0?6\b', s, re.M)} & set(bits)) or (da.get(d) or {}).get('werkzeuge') or []))
    (z / 'auftrag.json').write_text(json.dumps(dict({k: a.get(k) for k in ('titel', 'material', 'beschreibung', 'vibemill')}, name=name, erstellt=f['erstellt'], dateien=dateien, bits=[bits[t] for t in sorted(bits, key=str)]), ensure_ascii=False), encoding='utf-8')
    return '_bereit/' + name


def bild(kennung, name):
    if PG.ist(kennung):
        return PG.bild(kennung, name)
    _, _, _, o = _eine(kennung)
    p = o / str(name or '')
    if not NAME.fullmatch(str(name or '')) or p.suffix.lower() not in BILD or not p.is_file():
        raise LookupError('Dieses Bild gibt es nicht.')
    return BILD[p.suffix.lower()], p.read_bytes()


def datei(kennung, name):
    if PG.ist(kennung):
        return PG.datei(kennung, name)
    _, _, f, o = _eine(kennung)
    if name not in f['dateien']:
        raise LookupError('Diese Datei gibt es nicht.')
    return o / name


# ---------------------------------------------------------------- taking one back
def _holz(ziel, alle, f):
    """a version taken back is the same piece of wood it was: what has been milled in it counts on. Not what is older than the last board that was begun, by it or by one that came after. (That a later one had the
    part at another place in the same board is no new board: werkstatt_stelle knows where each job ran)"""
    ab = ''
    for q in alle[f['nr'] - 1:]:
        d = _blatt(_ordner(q['quelle']) or ziel)
        if d.get('von_vorn') and (q is f or not d.get('verlegt')):
            ab = max(ab, _iso(d['von_vorn'] if isinstance(d['von_vorn'], str) else q['erstellt'])[:16])
    e = ziel / 'einrichten.json'
    d = _blatt(ziel)
    if d.get('von_vorn') or ab:
        d.pop('von_vorn', None)
        if ab:
            d['von_vorn'] = ab
        e.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')


def nehmen(mid, nr):
    """this version again, as the newest one: nothing is lost by it"""
    import werkstatt_cam as C
    _, a, f, o = _eine('%s@%s' % (mid, nr))
    alle, m = _alle(mid)[0], _mappe(mid)
    if f['nr'] == len(alle):
        raise ValueError('Diese Fassung gilt schon.')
    for d, s in f['dateien'].items():          # (only what it was then)
        if s and hashlib.sha256((o / d).read_bytes()).hexdigest() != s:
            raise ValueError('Die Dateien dieser Fassung wurden inzwischen geändert.')
    stamm, war, n = re.sub(r'-v\d+$', '', o.name), _ordner(alle[-1]['quelle']), 1
    while (o.parent / ('%s-v%d' % (stamm, n))).exists():
        n += 1
    ziel = o.parent / ('%s-v%d' % (stamm, n))
    shutil.copytree(o, ziel, ignore=shutil.ignore_patterns('VERALTET.md'))
    _holz(ziel, alle, f)
    alt = war / 'VERALTET.md' if war and not (war / 'VERALTET.md').exists() else None
    try:
        if alt:
            alt.write_text((C.MARKE + ', %s: zurück zu Fassung %d).\n') % (ziel.name, time.strftime('%d.%m.%Y %H:%M'), f['nr']), encoding='utf-8')
        neu = C._nimm(ziel, m.get('titel') or '')
    except Exception:
        shutil.rmtree(ziel, ignore_errors=True)
        if alt and alt.exists():
            alt.unlink()
        raise
    F._vergiss('/api/mappen')
    return dict(mappe=neu)

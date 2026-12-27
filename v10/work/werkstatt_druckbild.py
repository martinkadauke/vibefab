"""vibeFab: a print gets its pictures like every other job, whoever sent it. Every job that arrives must run through this pipeline, which produces the pictures first. First the plate's own picture out of the print file, then the photo: what lies on the plate when it is done, in its own colours.

  schau(name)        for the pages: {mappe: 'druck', datei, klein, v, foto}, the same words as for a mill job, so every page that shows one shows the other
  ordner(datei)      (what werkstatt_schaubild needs to know of it, the folder its photos lie in)
  form(datei, ziel)  the scene: druck_form.py in the CAD environment, here on the server, in seconds
  neue()             print files that came in the last days and have no photo yet, the newest first

The queue, the compute server and the studio are werkstatt_schaubild's."""
import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path

import werkstatt_dateien as D
import werkstatt_vibemill as V

HIER = Path(__file__).resolve().parent
DATA = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'schaubilder'
FASSUNG = '1'          # (a new look: count up)
FRISCH = 4 * 86400


_alt = {}


PLATTE = re.compile(r'(.+)#(\d{1,3})')


def _teilen(d):
    """'<path>#<plate>': one plate of a file that has several -> (the path, the plate or None). Each plate needs its own photo, not one photo for all of them"""
    m = PLATTE.fullmatch(str(d))
    return (m[1], int(m[2])) if m else (str(d), None)


def pfad(f):
    """where the file itself lies"""
    return V.NAS / _teilen(f['d'])[0]


def _datei(d):
    d, n = _teilen(d)
    f = _ganz(d)
    return dict(f, d='%s#%d' % (d, n), platte=n) if f and n else f


def _ganz(d):
    """a print file by its path: out of the list of the user's files, or one that is only in the print history (those are not all called .gcode.3mf). None: there is none"""
    f = D._index()['alle'].get(str(d))
    if f or not str(d).startswith(D.VERLAUF + '/') or '..' in str(d).split('/'):
        return f
    t, f = _alt.get(d) or (0, None)
    if time.time() - t > 600:
        try:
            s = (V.NAS / d).stat()
            n = re.sub(r'^\d{8}', '', str(d).rsplit('/', 1)[-1])
            f = dict(d=str(d), name=n, key=D._schlicht(n), bytes=s.st_size, t=int(s.st_mtime), ordner='')
        except OSError:
            f = None
        if len(_alt) > 2000:
            _alt.clear()
        _alt[d] = (time.time(), f)
    return f


_ohne = {}


def ohne_form(d):
    """has this print file kept no shape, so that it is read back from its paths?"""
    f = _datei(d)
    if not f:
        return False
    k = (f['d'], f['bytes'], f['t'])
    if k not in _ohne:
        try:
            with zipfile.ZipFile(pfad(f)) as z:
                l = {i.filename: i.file_size for i in z.infolist()}
                _ohne[k] = not (any(n.startswith('3D/Objects/') and b > 300 for n, b in l.items()) or l.get('3D/3dmodel.model', 0) > 5e7 or '3D/3dmodel.model' in l and b'<mesh' in z.read('3D/3dmodel.model'))
        except (OSError, zipfile.BadZipFile, KeyError):
            return False
    return _ohne[k]


def mit_platte(x):
    """the address of a print of the archive (its entry): with the plate, where its file has several"""
    return '%s#%d' % (x['datei'], x['platte']) if x.get('platte') else x['datei']


def nur_geschichte():
    """the prints there are only in the history, each once, the newest first. They get renders too, not only what lies in a project. What was printed out of a project has its photo there"""
    import werkstatt_archiv as A
    A.stand('', 0, 1)
    if _geschichte['e'] is not A._lage['e']:
        nam = {f['key'] for f in D._index()['alle'].values() if f.get('ordner')}
        _geschichte.update(e=A._lage['e'], l=[mit_platte(x) for x in sorted(A._lage['e'], key=lambda x: -x['laeufe'][0]['t']) if str(x.get('datei') or '').startswith(D.VERLAUF + '/') and D._schlicht(x['laeufe'][0].get('roh') or '') not in nam],
                           n={mit_platte(x): x['name'] for x in A._lage['e']})
    return _geschichte['l']


_geschichte = dict(e=None, l=[], n={})


def _finde(name, suchen=True):
    """a print by its name, as the printer says it, or by its path -> the newest such file on the server, or None"""
    ix = D._index()
    f = _datei(name)
    if f:
        return f
    l = ix['name'].get(D._schlicht(name)) or []
    if not l and name and suchen:
        D.nachsehen(D._schlicht(name))
    return max((x for x in l if x.get('ordner')), key=lambda x: x['t'], default=None) or max(l, key=lambda x: x['t'], default=None)


def _platz(f):
    return DATA / ('druck-' + hashlib.sha256('|'.join((FASSUNG, f['d'], str(f['bytes']), str(f['t']), *(x for x in [','.join(_wirklich().get(_teilen(f['d'])[0]) or gemeint(f))] if x))).encode()).hexdigest()[:20])


# ---------------------------------------------------------------- the colours it is really printed in
_merk = dict(t=-1.0, d={})


def _farbbuch():
    return DATA.parent / 'druck_farben.json'


def _wirklich():
    """{print file: the colours of the spools it was printed with, '' where nobody knows}, only where they are others than the file says"""
    f = _farbbuch()
    try:
        t = f.stat().st_mtime
        if t != _merk['t']:
            _merk.update(t=t, d=json.loads(f.read_text(encoding='utf-8')))
    except (OSError, ValueError):
        return {} if _merk['t'] < 0 else _merk['d']
    return _merk['d']


# ---------------------------------------------------------------- the colours it is meant in
# a colour as it stands in the name of a file ("01-Haube-PETG-oliv_Keiler"): how to say it, how it looks
FARBWORT = dict(oliv=('oliv', '#6b6f3a'), sand=('sand', '#cbb58b'), grau=('grau', '#8a8f94'), schwarz=('schwarz', '#111111'), weiss=('weiß', '#ffffff'), weiß=('weiß', '#ffffff'), rot=('rot', '#c23b30'), blau=('blau', '#2f6fd0'), gruen=('grün', '#2e8b57'),
                grün=('grün', '#2e8b57'), gelb=('gelb', '#e8c020'), orange=('orange', '#e8761f'), beige=('beige', '#d9c7a3'), anthrazit=('anthrazit', '#3a3f44'), terrakotta=('terrakotta', '#b5613c'), gold=('gold', '#c9a24a'), holz=('holzfarben', '#b98a5a'), braun=('braun', '#6f4a2f'), glas=('durchsichtig', '#dfe7ea'), klar=('durchsichtig', '#dfe7ea'))
STANDARD = '#00AE42'          # (the slicer's own green: a file that says it has been told nothing)
_gem, _schloss = dict(d=None, nicht=set()), threading.Lock()


def farbwort(name):
    """-> (how to say it, how it looks) of the colour in a file's name, or ('', '')"""
    m = re.match(r'\d+-[^-_]+-[A-Za-z0-9+]+-([A-Za-zäöüß]{3,})(?=[-_.]|$)', str(name))
    if m:
        return FARBWORT.get(m[1].lower(), ('', ''))
    worte = [w for w in re.split(r'[\W_]+', str(name).lower()) if w in FARBWORT]          # (older files have no such order: "OG_weiss_A1", "UG_Fenster_Holz_A1". One colour is said, two are a guess)
    return FARBWORT[worte[0]] if len({FARBWORT[w][1] for w in worte}) == 1 else ('', '')


def _nach_gefuehl(f):
    a = _auftrag(f, echt=False)
    if not any(c.upper() == STANDARD for c in a['farben']):
        return []
    import werkstatt_slicer as SL
    import werkstatt_x2d as X
    aus, wort = [], farbwort(f['name'])[1]
    for farbe, stoff in zip(a['farben'], a['stoffe']):
        da = [str(s.get('farbe') or '')[:7] for s in SL._alle_spulen() if s.get('stoff') == stoff and re.fullmatch(r'#[0-9a-fA-F]{6}', str(s.get('farbe') or '')[:7])]
        einig = bool(da) and all(_fern(da[0], x) < 45 for x in da)          # (white and black PETG on the shelf: then nobody knows, and it stays as it is)
        aus.append('' if farbe.upper() != STANDARD else (wort if len(a['farben']) == 1 else '') or (da[0].upper() if einig else X.FARBE.get(stoff, '') if stoff.endswith('-CF') and not da else ''))
    return aus if any(aus) else []


def gemeint(f):
    """A file sliced elsewhere says the slicer's green for everything, even for tires and an olive bonnet. What is meant is in its name, or on the shelf (a single TPU in stock is black), and carbon-filled is always dark. Settled once per file, so that a new spool does not have everything photographed again; [] where the file says it itself"""
    b = DATA.parent / 'druck_gemeint.json'
    with _schloss:
        if _gem['d'] is None:
            try:
                _gem['d'] = json.loads(b.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                _gem['d'] = {}
        e = _gem['d'].get(f['d'])
    if e and e[0] == f['t'] and (e[1] or len(e) > 2 or not farbwort(f['name'])[1]):          # (settled before the older names were understood: once more)
        return e[1]
    if (f['d'], f['t']) in _gem['nicht']:
        return []
    try:
        l = _nach_gefuehl(f)
    except (OSError, ValueError, KeyError, LookupError, RuntimeError, TypeError, zipfile.BadZipFile) as x:
        print('druckbild gemeint %s: %s: %s' % (f['name'], type(x).__name__, str(x)[:120]), flush=True)
        _gem['nicht'].add((f['d'], f['t']))          # (nothing is settled by that: after the next start it is looked at again)
        return []
    with _schloss:
        _gem['d'].pop(f['d'], None)
        _gem['d'][f['d']] = [f['t'], l, 2]
        b.parent.mkdir(parents=True, exist_ok=True)
        t = b.with_suffix('.tmp')
        t.write_text(json.dumps(dict(list(_gem['d'].items())[-3000:]), ensure_ascii=False), encoding='utf-8')
        os.replace(t, b)
    return l


def _fern(a, b):
    z = lambda f: [int(f[i:i + 2], 16) for i in (1, 3, 5)]
    try:
        return sum((p - q) ** 2 for p, q in zip(z(a), z(b))) ** .5
    except (ValueError, TypeError, IndexError):
        return 999.0


def gesehen(d, f):
    """a file says green, but white was loaded. While it prints, the printer says which slot each filament of the file comes from;
    from then on its photo is in those colors"""
    if d.get('z') not in ('druckt', 'pause') or (d.get('prozent') or 0) < 1:
        return
    if 'zuordnung' not in d:          # (the page's short answer leaves that out)
        import werkstatt_x2d_netz as X
        d = X.lage()
    je = {s.get('fach'): str(s.get('farbe') or '')[:7].upper() for s in d.get('spulen') or [] if not s.get('leer') and re.fullmatch(r'#[0-9a-fA-F]{6}', str(s.get('farbe') or '')[:7])}
    l = [je.get(q, '') for q in d.get('zuordnung') or []]
    dran = next((je.get(s.get('fach'), '') for s in d.get('spulen') or [] if s.get('aktiv')), '')
    k = (f['d'], f['t'], tuple(l), dran if not any(l) else '')
    if not any(l) and not dran or _merk.get('k') == k:
        return
    _merk['k'] = k          # (looked at once per print: the file has to be opened for it)
    laut = _auftrag(f, echt=False)['farben']
    if not any(l):          # (no list of slots, a print of one filament: it is the one in the nozzle)
        if len(laut) != 1:
            return
        l = [dran]
    l = [e if e and _fern(e, a) > 45 else '' for e, a in zip(l + [''] * len(laut), laut)]
    alle = dict(_wirklich())
    if (alle.get(f['d']) or []) == (l if any(l) else []):
        return
    alle.pop(f['d'], None)
    if any(l):
        alle[f['d']] = l
    o = _farbbuch()
    o.parent.mkdir(parents=True, exist_ok=True)
    t = o.with_suffix('.tmp')
    t.write_text(json.dumps(dict(list(alle.items())[-400:]), ensure_ascii=False), encoding='utf-8')
    os.replace(t, o)
    print('druckbild: %s ist wirklich %s' % (f['name'], ', '.join(l)), flush=True)


def titel(f):
    """-> (its name as a person says it, its project)"""
    if not f.get('ordner') and f['d'] in _geschichte['n']:          # (its name as the history shows it, German where there is one)
        import werkstatt_bambu
        n = _geschichte['n'][f['d']]
        return ((werkstatt_bambu.namen().get(n) or {}).get('deutsch') or n) + (' · Platte %d' % f['platte'] if f.get('platte') else ''), 'Druckgeschichte'
    nr, name, _, kurz = D._druckname(f['name'], f.get('ordner') or '')
    return ('%02d %s' % (nr, name) if nr is not None else name) or D._stamm(f['name']), (f.get('ordner') or kurz or '').replace('_', ' ')


def schau(name, suchen=True):
    f = _finde(name, suchen) if name else None
    if not f:
        return None
    o = _platz(f)
    foto = (o / 'fertig.json').is_file()
    return dict(mappe='druck', datei=f['d'], klein=f['d'], v='%d-%s' % (f['t'], o.name[-6:]) if foto else f['t'], foto=foto)          # (v: a photo in other colours has another address, else the phone shows the old one)


def dazu(d):
    """what the printer prints, in a person's words and as a picture, also when another thread has sent it (d: werkstatt_meldungen.drucker)"""
    if not d or not d.get('name'):
        return d
    try:
        f = _finde(d['name'])
        if f:
            gesehen(d, f)
            n, p = titel(f)
            return dict(d, sagt=n, titel=p, schau=schau(f['d']))          # (name stays the file's: others look it up by that)
    except (OSError, ValueError, KeyError, LookupError, RuntimeError, TypeError) as e:
        print('druckbild: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
    return d


def ordner(datei):
    f = _datei(datei)
    if not f:
        raise LookupError('Diese Druckdatei gibt es nicht.')
    n, p = titel(f)
    return dict(id='druck', titel=p, projekt=p, name=n, werkstueck=''), _platz(f)


def alle():
    """every print file there is, the newest first"""
    return [f['d'] for f in sorted((f for f in D._index()['alle'].values() if f.get('ordner')), key=lambda f: -f['t'])]


def neue():
    """those of the last days without a photo"""
    ix, ab = D._index()['alle'], time.time() - FRISCH
    return [d for d in alle() if ix[d]['t'] > ab and not (_platz(ix[d]) / 'fertig.json').is_file()][:12]


def _auftrag(f, echt=True):
    """what the scene needs beside the shapes: which plate, the filaments' colours (echt: as they are really printed, where that is known), how high a layer is"""
    a = dict(datei=str(pfad(f)), platte=1, farben=[], stoffe=[], schicht=.2, titel=titel(f)[0])
    with zipfile.ZipFile(a['datei']) as z:
        x = z.read('Metadata/slice_info.config').decode('utf-8', 'replace')
        m = re.search(r'key="index" value="(\d+)"', x)
        a['platte'] = f.get('platte') or (int(m[1]) if m else 1)
        je = {}
        for t in re.findall(r'<filament\b([^>]*)>', x):
            w = dict(re.findall(r'(\w+)="([^"]*)"', t))
            if str(w.get('id', '')).isdigit():
                je[int(w['id'])] = (w.get('color') or '', w.get('type') or '')
        for i in range(1, max(je, default=0) + 1):
            farbe, stoff = je.get(i) or ('', '')
            a['farben'].append(farbe[:7] if re.match(r'#[0-9a-f]{6}', farbe, re.I) else '#8a9099')
            a['stoffe'].append(stoff)
        n = 'Metadata/plate_%d.gcode' % a['platte']
        if n in z.namelist():
            with z.open(n) as g:
                m = re.search(rb'^; layer_height = ([\d.]+)', g.read(200_000), re.M)
            a['schicht'] = float(m[1]) if m else .2
    if echt:
        a['farben'] = [e or c for e, c in zip((_wirklich().get(_teilen(f['d'])[0]) or gemeint(f)) + [''] * len(a['farben']), a['farben'])]
    return a


def form(datei, ziel):
    f = _datei(datei)
    if not f:
        raise LookupError('Diese Druckdatei gibt es nicht.')
    with tempfile.NamedTemporaryFile('w', suffix='.json', encoding='utf-8') as t:
        json.dump(_auftrag(f), t)
        t.flush()
        r = subprocess.run(['nice', '-n', '15', os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-B', str(HIER / 'druck_form.py'), t.name, str(ziel)], capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
    if r.returncode or not (Path(ziel) / 'netze.json').is_file():
        raise RuntimeError('Form: ' + ' '.join((r.stdout + r.stderr).split())[-400:])

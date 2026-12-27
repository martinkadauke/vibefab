"""🖨 the slicer: what the owner sees and turns by hand, cut by Bambu Studio on the compute server.

The slicer gives a 3D-printable part all the visual aids and the most necessary manual tools a slicer needs. The page (vibe-slicer.js) lays the parts on the bed (its own choice, the design's print face, a tapped face), shows overhangs, and after slicing every layer of the real G-code. The cutting itself is
Bambu Studio with Bambu's X2D profiles (werkstatt_x2d.SLICER), one job on the compute server; the file lands on the NAS like the agent's
own plates. Nothing goes to the printer and nothing starts.

  GET  slicer                       parts, filaments, existing plates, the running job
  GET  slicer/netz?teil=            the part's triangles in its own frame (float32, gzip)
  POST slicer/schneiden             {teile:[{id, m:[9], x, y, f}], filamente:[{stoff, farbe, duese}], lage, muster, fuellung, waende, stuetzen, nurbett,
                                    winkel, rand, randbreite, platte, turm, zusatz} -> a job
  POST slicer/sagen                 {text, jetzt} -> the settings the words mean (Claude), nothing is cut yet
  GET  slicer/job                   {zustand, …, ergebnis}
  POST slicer/gesehen               {id}: the user has looked at what came out of it
  GET  slicer/schichten?datei=      the layers (werkstatt_gcode, gzip, cached)
  GET  slicer/datei?datei=          the print file"""
import datetime
import gzip
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
from array import array
from pathlib import Path
from urllib.parse import quote

import cad_history as cad
import print_beds
import project_rules
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_drucker as DR
import werkstatt_vibemill as V
import werkstatt_wege as W
import werkstatt_x2d as X
import werkstatt_x2d_netz as NETZ
import werkstatt_worte as WORTE

DATA = ABLAGE.zwischen('schichten')          # (the layers of a print file, read once: a cache)


def __getattr__(was):          # (from outside: SL.BETT, SL.VORN)
    if was == 'BETT':
        return DR.bett()
    if was == 'VORN':
        return DR.vorn()
    raise AttributeError(was)


NAME = re.compile(r'[A-Za-z0-9_.-]{1,80}\.gcode\.3mf')
# the settings to offer: the different infills, brim and its width, whether and which supports, layer height, which nozzle
MUSTER = (('grid', 'Gitter', 'schnell, für das meiste'), ('gyroid', 'Gyroid', 'rundum gleich fest, leise'), ('honeycomb', 'Waben', 'sehr fest, dauert länger'), ('cubic', 'Würfel', 'fest in alle Richtungen'),
          ('adaptivecubic', 'Würfel, sparsam', 'innen weniger Material'), ('crosshatch', 'Kreuzlagen', 'schnell und ruhig'), ('triangles', 'Dreiecke', 'steif gegen Druck'),
          ('3dhoneycomb', '3D-Waben', 'fest und leicht'), ('concentric', 'Ringe', 'biegsam, für TPU'), ('lightning', 'Blitz', 'sehr wenig, nur für Deko'), ('zig-zag', 'Linien', 'einfach und schnell'))
STUETZEN = {'aus': None, 'baum': 'tree(auto)', 'gitter': 'normal(auto)'}
RAND = {'aus': 'no_brim', 'auto': 'auto_brim', 'aussen': 'outer_only'}
FARBE = re.compile(r'#[0-9a-fA-F]{6}')
TURM = 42.0          # (the block on which a nozzle change is wiped, with its margin)


def familie(stoff):
    """filaments of one family melt and stick alike: they may share a bed; TPU always prints alone"""
    return next((f for f in ('PETG', 'PLA', 'PA', 'TPU') if stoff.startswith(f)), stoff)
_lock = threading.Lock()
_jobs = {}          # {project: {id, t, zustand: laeuft|fertig|fehler, gesehen, req, …}}
JOBS = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'slicen.json'          # (they outlive this server: waechter)


def _archiv(pid):
    """a print of the archive on the bed instead of a project, its pid is archiv-<id>: its parts and the settings to start with (werkstatt_archiv.slicer), else None"""
    if not pid.startswith('archiv-'):
        return None
    import werkstatt_archiv
    return werkstatt_archiv.slicer(pid[7:])


def _projekt(db, pid):
    """the project's name as its folder has it; of a print of the archive the print's"""
    if not pid.startswith('archiv-'):
        return V.project_name(db, pid)
    import werkstatt_archiv
    return werkstatt_archiv.projektname(pid[7:])


def ordner(db, pid, anlegen=False):
    if pid.startswith('archiv-'):
        return ABLAGE.druck_ohne_projekt(_projekt(db, pid))
    return ABLAGE.druck(pid, db, anlegen)


def druckteile(doc):
    """{key: part}: what goes to the printer (werkstatt_wege decides), without copies that were placed as instances"""
    out = {}
    for k, p in (doc.get('parts') or {}).items():
        if p.get('mesh') and project_rules.role(p) == 'made' and W.weg(p)[0] == 'druck':
            out[k] = p
    return out


def filament(material):
    """the profile that fits a material's words"""
    t = str(material or '').upper().replace('_', '-')
    cf = 'CF' in t
    if 'TPU' in t:
        return 'TPU'
    if re.search(r'\bPA', t):
        return 'PA6-CF' if '6' in t else 'PA-CF'
    if 'PETG' in t:
        return 'PETG-CF' if cf else 'PETG Matte' if 'MAT' in t else 'PETG'
    if 'PLA' in t:
        return 'PLA-CF' if cf else 'PLA Silk' if 'SILK' in t or 'SEIDE' in t else 'PLA Matte' if 'MAT' in t else 'PLA'
    return next((k for k in ('PCTG', 'ABS', 'ASA', 'PC') if re.search(r'\b%s\b' % k, t)), 'PETG')


def _netz(db, doc, key):
    part = doc['parts'][key]
    frame = cad.resolve(doc['parts'], [key])[key]['frame'] if part.get('tip') else None
    return print_beds.read_mesh(db, dict(mesh=part['mesh'], printFrame=frame))


def _matrix(face):
    """the rotation (row-major 3 x 3) that puts this face on the bed, as print_beds does it"""
    _, put = print_beds.orientations([], [0, 0, 0], face if face in ('+X', '-X', '+Y', '-Y', '+Z', '-Z') else '-Z')
    o = put([0, 0, 0])
    spalten = [[a - b for a, b in zip(put(e), o)] for e in ([1, 0, 0], [0, 1, 0], [0, 0, 1])]
    return [spalten[j][i] for i in range(3) for j in range(3)]


# ---------------------------------------------------------------- the beds as the user left them (changes are kept, even when the user leaves the page quickly)
def _entwuerfe(pid):
    try:
        return json.loads(ABLAGE.projekt(pid, 'entwuerfe.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def entwurf(pid, req):
    """keeps one arrangement: which parts, how they lie, filaments, settings; the page reads it back only while the parts have the same shape"""
    k, d = str(req.get('schluessel') or '')[:4000], req.get('d')
    if not k or not isinstance(d, dict) or len(json.dumps(d)) > 300_000:
        raise ValueError('Das ist keine Anordnung.')
    return _merke_entwurf(pid, {k: dict(d, t=round(time.time()))})


def _merke_entwurf(pid, neu):
    alle = _entwuerfe(pid)
    for k in neu:
        alle.pop(k, None)
    alle.update(neu)
    while len(alle) > 24:          # (the oldest goes, but before one of the user's own, one that was laid out automatically)
        alle.pop(next((k for k, e in alle.items() if e.get('von') == 'selbst' and k not in neu), None) or next(iter(alle)))
    f = ABLAGE.projekt(pid, 'entwuerfe.json')          # (the user's work: never in DATA, that is a cache)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix('.tmp%d' % threading.get_ident())
    tmp.write_text(json.dumps(alle, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, f)
    return dict(ok=True)


def _plan(r):
    """how a finished file was laid: every part's way, place and filament, the wipe block. An older file knows only which parts and which filaments"""
    a = r.get('auftrag')
    if not isinstance(a, dict) or not isinstance(a.get('teile'), list) or not a.get('filamente'):
        return None
    return dict(teile=[{k: t.get(k) for k in ('id', 'f', 'm', 'x', 'y')} for t in a['teile'] if isinstance(t, dict) and isinstance(t.get('m'), list)], filamente=a['filamente'], turm=a.get('turm'), gr=r.get('sizes') or {})


def dateien(db, pid):
    d = ordner(db, pid)
    out = []
    for f in sorted(d.glob('*.gcode.3mf'), reverse=True) if d.is_dir() else []:
        r = {}
        try:
            r = json.loads((d / (f.name + '.json')).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pass
        if r.get('ersetzt') and (d / str(r['ersetzt'])).is_file():          # (its newer version is there)
            continue
        e = r.get('result') or {}
        out.append(dict(datei=f.name, t=f.stat().st_mtime, teile=r.get('components') or [], filament=r.get('stoff') or r.get('filament'), filamente=r.get('filamente'), einst=r.get('einstellungen') or {}, lage=str(r.get('layer') or '')[:4], duese=r.get('duese') or '0.4', wechsel=e.get('wechsel') or 0, plan=_plan(r), platte=(r.get('einstellungen') or {}).get('platte'), pausen=(r.get('einstellungen') or {}).get('pausen') or [], rev=r.get('revision'),
                        minuten=round(e.get('prediction_s', 0) / 60) or None, gramm=e.get('weight_g')))
    return sorted(out, key=lambda x: -x['t'])[:60]


EGAL = {'not_support_traditional_timelapse'}          # (what Bambu Studio remarks on with every plate of a printer with an open bed)


def _duesen():
    """the sizes of nozzle there are to choose from: what lies in the stock and what is in the printer; where the stock knows none, what was printed with here"""
    import werkstatt_archiv
    import werkstatt_bestand as S
    da = {'%.1f' % x['d'] for x in S.liste('druck3d') if x.get('unter') == 'duese' and x.get('menge') and isinstance(x.get('d'), (int, float))}
    da = da or {'%.1f' % x['d']['duese'] for x in werkstatt_archiv._lage['e'] or [] if x['d'].get('drucker') == DR.kurz() and x['d'].get('duese')}
    return sorted(q for q in {'0.4', *da, *drin().values()} if q in DR.groessen())


def drin():
    """{1: '0.4', 2: '0.6'}: which size is in the printer left and right, as far as it has said so"""
    import werkstatt_x2d_netz
    return {n: q for n, q in ((n, werkstatt_x2d_netz.duesen_drin().get(s)) for n, s in ((1, 'links'), (2, 'rechts'))) if q}


def tauschen(mm, seiten):
    """what has to be changed at the printer before a file for this nozzle prints, in words, or []"""
    jetzt, komma = drin(), lambda q: q.replace('.', ',')
    falsch = [(n, jetzt[n]) for n in sorted(set(seiten)) if n in jetzt and jetzt[n] != mm]
    return ['%s muss die %s-mm-Düse rein, da steckt %s.' % ('Rechts' if n == 2 else 'Links' if DR.zwei() else 'In den Drucker', komma(mm), komma(q)) for n, q in falsch] or (['Dafür muss die %s-mm-Düse in den Drucker.' % komma(mm)] if mm != '0.4' and not all(n in jetzt for n in seiten) else [])


def _einfach(stoff):
    """what a filament without a spool goes through"""
    import werkstatt_filamentdb as FD
    return ((FD._bambu()['profile'].get(DR.filamente()[stoff]) or {}).get('groessen')) or ['0.4']


def stand(db, pid):
    archiv = _archiv(pid)
    rid, doc = (0, {}) if archiv else cad.rev(db, pid)
    teile = archiv['teile'] if archiv else []
    for k, p in druckteile(doc).items():
        m = p.get('manufacturing') or {}
        druck = m.get('print') or {}
        teile.append(dict(id=k, name=p.get('name') or k, von=p.get('instanceOf'), material=m.get('material') or '', filament=filament(m.get('material')),
                          m=_matrix(druck.get('face')), grund=druck.get('reason') or '', gelegt=bool(druck.get('face')), farbe=m.get('color'),
                          form=str(p.get('mesh') or ((doc.get('parts') or {}).get(p.get('instanceOf')) or {}).get('mesh') or '')[:16]))
    try:
        fertig = dateien(db, pid)
    except OSError:
        fertig = []
    import werkstatt_bestand as S
    spulen = spulen_da()
    platten = [dict(id=x['id'], name=x['name'], platte=x.get('platte') or 'textur', farbe=x.get('farbe') or S.PLATTEN[x.get('platte') or 'textur'][2]) for x in S.liste('druck3d') if x.get('unter') == 'platte' and x.get('menge')]
    return dict(rev=rid, wo=ABLAGE.anzeige(ordner(db, pid)), teile=teile, entwuerfe={} if archiv else _entwuerfe(pid), drucker=dict(kurz=DR.kurz(), bett=list(DR.bett()), vorn=DR.vorn(), ecke=list(DR.ecke()), zwei=DR.zwei(), zweite=DR.zweite()),
                filamente=list(DR.filamente()), farben=X.FARBE, lagen=sorted(DR.lagen()), duesen={k: sorted(DR.lagen(k)) for k in sorted({*_duesen(), *([archiv['start']['duese']] if archiv else [])})}, drin=drin(), groessen={k: _einfach(k) for k in X.FILAMENTS}, muster=[list(m) for m in MUSTER], dateien=fertig, job=job(pid), bett=DR.bett(), vorn=DR.vorn(),
                spulen=spulen, platten=platten, plattenarten={k: [v[1], v[2]] for k, v in S.PLATTEN.items()}, faecher=dict(S.FAECHER), **({k: archiv[k] for k in ('start', 'hinweise')} if archiv else {}))


def netz(db, pid, key):
    if pid.startswith('archiv-'):
        import werkstatt_archiv
        return werkstatt_archiv.netz(pid[7:], key)
    rid, doc = cad.rev(db, pid)
    if key not in druckteile(doc):
        raise ValueError('Dieses Teil wird nicht gedruckt.')
    v, f, _ = _netz(db, doc, key)
    a = array('f')
    for t in f:
        for i in t:
            a.extend(v[i])
    if sys.byteorder != 'little':
        a.byteswap()
    return gzip.compress(a.tobytes(), 4)


# ---------------------------------------------------------------- slicing, a job of its own
def _stl(punkte, faces):
    data = bytearray(84)
    n = 0
    for f in faces:
        a, b, c = (punkte[i] for i in f)
        u = [b[i] - a[i] for i in range(3)]
        w = [c[i] - a[i] for i in range(3)]
        q = (u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0])
        lang = sum(x * x for x in q) ** .5
        if lang:
            data.extend(struct.pack('<12fH', *(x / lang for x in q), *a, *b, *c, 0))
            n += 1
    struct.pack_into('<I', data, 80, n)
    return bytes(data)


def _lege(vertices, m, x, y):
    """turned by m, its box centred on (x, y) of the bed, lowest point at 0 -> (points, size)"""
    p = [[m[0] * a + m[1] * b + m[2] * c, m[3] * a + m[4] * b + m[5] * c, m[6] * a + m[7] * b + m[8] * c] for a, b, c in vertices]
    lo, hi = [min(q[i] for q in p) for i in range(3)], [max(q[i] for q in p) for i in range(3)]
    dx, dy = x - (lo[0] + hi[0]) / 2, y - (lo[1] + hi[1]) / 2
    return [(q[0] + dx, q[1] + dy, q[2] - lo[2]) for q in p], [hi[i] - lo[i] for i in range(3)]


def _zahl(req, name, standard, von, bis):
    v = req.get(name, standard)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not von <= v <= bis:
        raise ValueError('%s: %s bis %s.' % (name, von, bis))
    return v


def spulen_da():
    """what the user can print with, as every choice of a filament shows it"""
    return [dict(id=x['id'], name=x['name'], stoff=x.get('stoff') or 'PETG', farbe=x.get('farbe') or X.FARBE.get(x.get('stoff'), '#9aa0a6'), rest=x.get('rest_g'), marke=' '.join(q for q in (x.get('hersteller'), x.get('sorte')) if q), links=p['links'], groessen=p['groessen'])
            for x in _alle_spulen() if (x.get('rest_g') is None or x['rest_g'] > 5) and x.get('stoff') for p in _druckbar(x)]


def _alle_spulen():
    """what can be sliced for: the user's stock, and nothing about where a spool is right now, because slicing must not depend on what is in the printer. Which slot it goes into is a matter of the print, not of the file; so not even the answer says it"""
    import werkstatt_bestand as S
    return [{k: v for k, v in s.items() if k != 'fach'} for s in S.liste('filament')]


def _rolle(x):
    """the spool chosen for this filament, out of the printer or the stock, or {}"""
    ident = str(x.get('spule') or '') if isinstance(x, dict) else ''
    return next((s for s in _alle_spulen() if s['id'] == ident), {}) if ident else {}


def _profil(stoff, rolle):
    """{profil, extra, links, groessen}: Bambu's profile for this spool and what its maker wants different; without a spool the workshop's own choice for the material"""
    if rolle:
        try:
            import werkstatt_filamentdb as FD
            p = FD.fuer_slicer(rolle)
        except Exception as e:          # (what is known about filaments must never keep a plate from being cut)
            print('slicer filament:', type(e).__name__, str(e)[:160], flush=True)
        else:
            if not p['profil']:
                raise ValueError(p['grund'])
            return {k: p[k] for k in ('profil', 'extra', 'links', 'groessen')}
    return dict(profil=DR.filamente()[stoff], extra={}, links=DR.zwei() and familie(stoff) == 'TPU', groessen=_einfach(stoff))


def _druckbar(rolle):
    """[how this spool prints]; []: this printer cannot, so the slicer does not offer it"""
    try:
        return [_profil(rolle['stoff'], rolle)]
    except (ValueError, KeyError):
        return []


def _filamente(req, zusammen=False):
    """[{stoff, farbe, duese, spule, profil, extra, links}] of the bed; the first page's single filament still works"""
    out = []
    for x in (req.get('filamente') if isinstance(req.get('filamente'), list) else [dict(stoff=req.get('filament'))])[:8]:
        rolle = _rolle(x)
        stoff = rolle.get('stoff') or (x.get('stoff') if isinstance(x, dict) else None)
        if stoff not in DR.filamente():
            raise ValueError('Dieses Filament kennt der Slicer nicht.')
        farbe = str(x.get('farbe') or '')
        out.append(dict(stoff=stoff, farbe=farbe.upper() if FARBE.fullmatch(farbe) else X.FARBE.get(stoff, '#9AA0A6').upper(), duese=2 if x.get('duese') == 2 and DR.zwei() else 1, spule=str(x.get('spule') or '')[:24], **_profil(stoff, rolle)))
    if len({familie(x['stoff']) for x in out} - ({'TPU'} if all((x['stoff'] == 'TPU') == (x['duese'] == 1) for x in out) else set())) > 1 and not zusammen:          # (TPU on the left nozzle beside one hard filament on the right one goes)
        raise ValueError('%s gehen nicht zusammen auf ein Bett.' % ' und '.join(dict.fromkeys(x['stoff'] for x in out)))
    falsch = next((x for x in out if x['links'] and x['duese'] == 2), None)
    if falsch:
        raise ValueError('%s geht nur über die linke Düse.' % falsch['stoff'])
    return out


def _einstellungen(req):
    """the user's choices as Bambu's own setting names"""
    dichte = _zahl(req, 'fuellung', 15, 0, 100)
    muster = req.get('muster') or 'grid'
    if muster not in {m[0] for m in MUSTER}:
        raise ValueError('Dieses Füllmuster kennt der Slicer nicht.')
    st, ra = req.get('stuetzen'), req.get('rand')
    st = 'baum' if st is True else st if st in STUETZEN else 'aus'          # (true/false: the first page)
    ra = 'aussen' if ra is True else ra if ra in RAND else 'aus'
    e = {'sparse_infill_density': '%d%%' % dichte, 'sparse_infill_pattern': 'zig-zag' if dichte >= 100 else muster, 'wall_loops': str(int(_zahl(req, 'waende', 2, 1, 12))),
         'enable_support': '0' if st == 'aus' else '1', 'brim_type': RAND[ra]}
    if st != 'aus':
        e.update(support_type=STUETZEN[st], support_on_build_plate_only='1' if req.get('nurbett') else '0', support_threshold_angle=str(int(_zahl(req, 'winkel', 30, 5, 80))))
    if ra == 'aussen':
        e['brim_width'] = '%g' % _zahl(req, 'randbreite', 5, 1, 30)
    return e


def pruefe(pid, req):
    """one plate as the page or the automatic wants it, checked against bed, nozzles and filaments -> what _rechne needs"""
    import werkstatt_bestand as S
    fil, extra = _filamente(req, str(pid).startswith('archiv-')), _einstellungen(req)          # (what an old print had together on its bed goes together again)
    platte = S.PLATTEN.get(req.get('platte') or 'textur')
    pausen = sorted({round(float(z), 3) for z in req.get('pausen') or [] if isinstance(z, (int, float)) and not isinstance(z, bool) and .1 < z < DR.bett()[2]})[:20]
    mm = str(req.get('duese') or '0.4')          # (the nozzle)
    BETT, VORN, zweite = DR.bett(), DR.vorn(), DR.zweite()
    if str(req.get('lage')) not in DR.lagen(mm) or not platte:
        raise ValueError('Schichthöhe oder Platte unbekannt.')
    with P.database() as db:
        archiv = _archiv(pid)
        rid, doc = (0, {}) if archiv else cad.rev(db, pid)
        parts = {t['id']: t for t in archiv['teile']} if archiv else druckteile(doc)
        if archiv and archiv['start'].get('duese') == mm:          # (the defaults, wherever the user has not said otherwise)
            extra = {**{k: v for k, v in (archiv['start'].get('wie') or {}).items() if str(req['lage']) == archiv['start']['lage'] or 'layer' not in k or 'shell' in k or 'interface' in k}, **extra}
        liste = [t for t in req.get('teile') or [] if isinstance(t, dict)][:60]
        if not liste or any(t.get('id') not in parts for t in liste):
            raise ValueError('Kein druckbares Teil auf der Platte.')
        netze, gelegt, benutzt, farben = {}, [], [], []
        for t in liste:
            m, fi = t.get('m'), t.get('f') or 0
            if not isinstance(m, list) or len(m) != 9 or not all(isinstance(a, (int, float)) and abs(a) <= 100 for a in m) or not isinstance(fi, int) or not 0 <= fi < len(fil):
                raise ValueError('Lage oder Filament des Teils unklar.')
            x, y = _zahl(t, 'x', 128, -50, 306), _zahl(t, 'y', 134, -50, 306)
            if archiv:          # (all of them turned and placed in one go, in the CAD environment: these can have a million triangles)
                import werkstatt_archiv
                netze = netze or werkstatt_archiv.gelegt(pid[7:], liste)
                (punkte, gr, stuecke), f = netze[len(gelegt)], None
                eigen = t.get('stuecke') or []          # (a thing of several colours: which filament each of its pieces gets; without a word all of it gets one)
                if not isinstance(eigen, list) or not all(isinstance(q, int) and -1 <= q < len(fil) for q in eigen) or len(eigen) not in (0, len(stuecke)) or eigen and max(eigen) < 0:
                    raise ValueError('Farben des Teils unklar.')
                farben.append([(b, q) for b, q in zip(stuecke, eigen) if q >= 0] if len(set(eigen)) > 1 else [])          # (-1: this piece is left out)
                fi = next((q for q in eigen if q >= 0), fi)
            else:
                if t['id'] not in netze:
                    netze[t['id']] = _netz(db, doc, t['id'])
                v, f, _ = netze[t['id']]
                punkte, gr = _lege(v, m, x, y)
                farben.append([])
            name, rechts = str(parts[t['id']].get('name') or t['id']), any(fil[q]['duese'] == 2 for q in [fi, *(s[1] for s in farben[-1])])
            if gr[2] > (zweite['hoehe'] if rechts else BETT[2]):
                raise ValueError('%s ist zu hoch für %s (%d mm).' % (name, 'die rechte Düse' if rechts else 'den ' + DR.kurz(), gr[2]))
            if x - gr[0] / 2 < -.01 or x + gr[0] / 2 > BETT[0] + .01 or y - gr[1] / 2 < -.01 or y + gr[1] / 2 > BETT[1] + .01:
                raise ValueError('%s ragt über das Druckbett.' % name)
            if rechts and x - gr[0] / 2 < zweite['x'][0]:
                raise ValueError('%s liegt zu weit links: Dort kommt die rechte Düse nicht hin.' % name)
            benutzt += [q for q in dict.fromkeys([fi, *(s[1] for s in farben[-1])]) if q not in benutzt]
            gelegt.append((t['id'], punkte, f, gr, fi, (x, y)))
        fil, gelegt = [fil[i] for i in benutzt], [(*g[:4], benutzt.index(g[4]) + 1, g[5]) for g in gelegt]          # (only what is really on the bed, counted from 1)
        farben = [[(b, benutzt.index(q) + 1) for b, q in l] for l in farben]
        ids = [g[0] for g in gelegt]
        if len(fil) > 1:
            t = req.get('turm')
            if isinstance(t, dict):
                tx, ty = _zahl(t, 'x', 0, 0, BETT[0]), _zahl(t, 'y', 0, 0, BETT[1])
                frei = 20 <= tx - TURM / 2 and tx + TURM / 2 <= BETT[0] and VORN - 1 <= ty - TURM / 2 and ty + TURM / 2 <= BETT[1] and \
                    all(abs(g[5][0] - tx) >= (g[3][0] + TURM) / 2 - 1 or abs(g[5][1] - ty) >= (g[3][1] + TURM) / 2 - 1 for g in gelegt)
                if not frei:
                    raise ValueError('Der Spülturm steht im Weg.')
                extra.update(wipe_tower_x=['%.1f' % (tx - TURM / 2 + 4)], wipe_tower_y=['%.1f' % (ty - TURM / 2 + 4)])
            else:          # (no room for it: the change itself wipes)
                extra['enable_prime_tower'] = '0'
        gross = max(range(len(ids)), key=lambda i: gelegt[i][3][0] * gelegt[i][3][1] * gelegt[i][3][2])          # (the biggest thing on the plate gives it its name)
        teilname = str(req.get('name') or parts[ids[gross]].get('name') or ids[gross])
        projekt = _projekt(db, pid)
        ziel = ordner(db, pid)
    grob = next((x for x in fil if mm not in x['groessen']), None)
    if grob:
        raise ValueError('%s geht nicht durch die %s-mm-Düse.' % (grob['stoff'], mm.replace('.', ',')))
    fil = [{k: v for k, v in x.items() if k != 'groessen'} for x in fil]
    hoch = max(g[3][2] for g in gelegt)
    pausen = [z for z in pausen if z < hoch]
    merk = {k: req.get(k) for k in ('fuellung', 'muster', 'waende', 'stuetzen', 'nurbett', 'winkel', 'rand', 'randbreite', 'platte')}
    return dict(rid=rid, ids=ids, fil=fil, farben=farben, duese=mm, lage=str(req['lage']), extra=extra, gelegt=gelegt, teilname=teilname, haupt=ids[gross], zusatz=str(req.get('zusatz') or ''), bett=platte[0], projekt=projekt, ziel=ziel, pausen=pausen,
                req=dict(merk, pausen=pausen), auftrag={k: v for k, v in req.items() if k not in ('name', 'zusatz', 'vor')}, vor=req.get('vor'), von='slicer')


def schneiden(pid, req, wieder=None):
    """wieder: a job this server was restarted in, from the start once more"""
    a = pruefe(pid, req)
    with _lock:
        if (_jobs.get(pid) or {}).get('zustand') == 'laeuft' and not wieder:
            raise P.Conflict('Es wird gerade schon eine Platte geslict.')
        j = _jobs[pid] = dict(id='%x' % int(time.time() * 1000), t=(wieder or {}).get('t') or time.time(), zustand='laeuft', teile=a['ids'], gesehen=False, req=req)
    _merke_jobs()
    threading.Thread(target=_lauf, args=(pid, j, a), daemon=True).start()
    return job(pid)


def _zeig(j, datei):
    """while it is being cut: does it wait for a free place, or does it run? (a bar that creeps on while nothing happens tells the user nothing)"""
    marke = j['sieht'] = '%x' % time.time_ns()

    def schau():
        vor = ''
        while j.get('sieht') == marke:
            try:
                z = datei.read_text(encoding='utf-8')
            except OSError:
                z = ''
            if z != vor and z in ('wartet', 'laeuft') and j.get('sieht') == marke:
                j['schritt'], vor = 'Wartet auf den Rechner' if z == 'wartet' else 'Slicen', z
            time.sleep(.5)
        datei.unlink(missing_ok=True)
    threading.Thread(target=schau, daemon=True, name='slicer-stand').start()


def _in_eins(a):
    """things of an old print that stand in each other (a quarter disc in its ring, each in a colour of its own) were one thing there: then they are one here too, and what they are made of its pieces. None: there are none"""
    l = a['gelegt']
    if len(l) < 2 or any(g[2] is not None for g in l):
        return None
    k = [(g[5][0] - g[3][0] / 2, g[5][1] - g[3][1] / 2, g[5][0] + g[3][0] / 2, g[5][1] + g[3][1] / 2) for g in l]
    gruppe = list(range(len(l)))
    for i in range(len(l)):
        for n in range(i):
            if min(k[i][2], k[n][2]) - max(k[i][0], k[n][0]) > .1 and min(k[i][3], k[n][3]) - max(k[i][1], k[n][1]) > .1 and gruppe[i] != gruppe[n]:
                alt, neu = max(gruppe[i], gruppe[n]), min(gruppe[i], gruppe[n])
                gruppe = [neu if q == alt else q for q in gruppe]
    if len(set(gruppe)) == len(l):
        return None
    gelegt, farben, ids = [], [], []
    for q in sorted(set(gruppe)):
        wer = [i for i, p in enumerate(gruppe) if p == q]
        if len(wer) == 1:
            gelegt.append(l[wer[0]]), farben.append(a['farben'][wer[0]]), ids.append(a['ids'][wer[0]])
            continue
        roh = b''.join(l[i][1][84:] for i in wer)
        x0, y0, x1, y1 = min(k[i][0] for i in wer), min(k[i][1] for i in wer), max(k[i][2] for i in wer), max(k[i][3] for i in wer)
        gross = max(wer, key=lambda i: len(l[i][1]))
        stuecke = [s for i in wer for s in (a['farben'][i] or [(l[i][1], l[i][4])])]
        gelegt.append((l[gross][0], b'\0' * 80 + struct.pack('<I', len(roh) // 50) + roh, None, [x1 - x0, y1 - y0, max(l[i][3][2] for i in wer)], l[gross][4], ((x0 + x1) / 2, (y0 + y1) / 2)))
        farben.append(stuecke if len({n for _, n in stuecke}) > 1 else [])
        ids.append(a['ids'][gross])
    return dict(a, gelegt=gelegt, farben=farben, ids=ids)


def _rechne(pid, j, a):
    try:
        return _einmal(pid, j, a)
    except RuntimeError as e:
        b = _in_eins(a) if str(e) == DICHT and pid.startswith('archiv-') else None
        if not b:
            raise
        return _einmal(pid, j, b)


def _einmal(pid, j, a):
    """one plate through Bambu Studio on the compute server, its layers read, the file and what is known of it on the NAS -> what came of it. j: gets the step it is at"""
    import werkstatt_druckfertig as DF
    work = ABLAGE.arbeit('slicer')
    stoff = a['fil'][0]['stoff']
    try:
        datei, vor = (X.x2d_dateiname(X._naechste_nr(None, pid, a['ziel']), a['teilname'], stoff, a['zusatz'], a['projekt']), None) if pid.startswith('archiv-') else DF.name(pid, a)
        stls, stuecke = [], {}
        for i, g in enumerate(a['gelegt']):
            fn = 'teil_%02d_%s.stl' % (i + 1, V.safe(X.ascii_name(g[0])))
            (work / fn).write_bytes(g[1] if g[2] is None else _stl(g[1], g[2]))
            stls.append(fn)
            for k, (b, nr) in enumerate(a['farben'][i]):
                sn = fn[:-4] + '_f%d.stl' % (k + 1)
                (work / sn).write_bytes(b)
                stuecke.setdefault(fn, []).append((sn, nr))
        (work / 'auftrag.json').write_text(json.dumps(dict(gemischt=pid.startswith('archiv-') and len({familie(q['stoff']) for q in a['fil']}) > 1, machine=DR.maschine(a['duese']), koepfe=2 if DR.zwei() else 1, process=DR.lagen(a['duese'])[a['lage']], stuecke=stuecke, stls=stls, ids=[g[4] for g in a['gelegt']], name=datei, arrange='0', extra=a['extra'], bett=a['bett'], pausen=a['pausen'],
                                                           filamente=[{k: x[k] for k in ('profil', 'extra', 'farbe', 'duese')} for x in a['fil']])), encoding='utf-8')
        (work / 'slicen.py').write_text(X.SLICER, encoding='utf-8')
        stand = work.parent / (work.name + '.stand')
        _zeig(j, stand)
        ram = min(8, 2 + sum(f.stat().st_size for f in work.glob('*.stl')) // 9_000_000)          # (GB: a house front of 400 000 triangles went through the usual two in six minutes)
        ruf = lambda ram: subprocess.run([X.RK, 'lauf', '--ram', str(ram), '--umgebung', 'bambu-2.8.2', '--fuer-maschine', '--etikett', 'projekt=' + a['projekt'], '--etikett', 'zweck=x2d', '--etikett', 'quelle=vibefab', '--dateien', '.', '--kerne', '2' if a['von'] == 'selbst' else '4', '--rang', a.get('rang') or ('3' if a['von'] == 'selbst' else '1'), '--zeit', '12' if a['von'] == 'selbst' else '25',          # (Bambu Studio cuts the layers side by side: with the one core of the service's default a big box took five minutes)
                            '--ergebnis', 'aus', '--', 'python3', 'slicen.py'], cwd=work, capture_output=True, text=True, timeout=1500, stdin=subprocess.DEVNULL, env=dict(os.environ, RK_STAND=str(stand)))
        r = ruf(ram)
        if _weg(r):          # (its place at the compute server was gone all at once: the same again, the user need not know)
            r = ruf(ram)
        if r.returncode == 76 and 'RAM-Limit' in (r.stderr or '') and ram < 8:
            r = ruf(8)
        j.pop('sieht', None)
        e = work / 'aus' / 'ergebnis.json'
        res = json.loads(e.read_text(encoding='utf-8')) if e.is_file() else {}
        res['warnungen'] = [w for w in res.get('warnungen') or [] if w not in EGAL]
        if not res.get('ok'):
            print('slicer %s: rk %d %s %s' % (pid, r.returncode, res.get('log', ''), (r.stderr or '')[-800:]), flush=True)
            raise RuntimeError(UNTERBROCHEN if _weg(r) else _grund(r.returncode, res.get('log', '')))
        try:
            X.bild_einsetzen(work / 'aus' / datei, X.vorschau(*(lambda l: ([work / n for n, _ in l], stoff, [a['fil'][k - 1]['farbe'] for _, k in l]))([q for fn, g in zip(stls, a['gelegt']) for q in stuecke.get(fn) or [(fn, g[4])]]), liegt=True))
        except Exception as exc:
            print('slicer vorschau:', type(exc).__name__, str(exc)[:200], flush=True)
        j['schritt'] = 'Schichten lesen'
        sicht = _schichten_datei(pid, datei)
        _lesen(work / 'aus' / datei, sicht)
        if a['pausen'] and res.get('pausen') != len(a['pausen']):          # (a pause that is not in the file would only be found out with the part in hand)
            raise RuntimeError('Die Pause ließ sich nicht einbauen.')
        namen = ' + '.join(dict.fromkeys(x['stoff'] for x in a['fil']))
        fil = [dict(x, gramm=next((q['g'] for i, q in enumerate(res.get('filamente') or []) if i == n), None)) for n, x in enumerate(a['fil'])]
        auf_nas = False
        if ABLAGE.nas_da():
            with P.database() as db:
                a['ziel'] = ordner(db, pid, anlegen=True)          # (with the first file the folder's name is settled)
            a['ziel'].mkdir(parents=True, exist_ok=True)
            shutil.copyfile(work / 'aus' / datei, a['ziel'] / datei)
            os.utime(sicht)          # (newer than the file: the cache holds)
            (a['ziel'] / (datei + '.json')).write_text(json.dumps(dict(a.get('mehr') or {}, auftrag=a['auftrag'],
                revision=a['rid'], components=[g[0] for g in a['gelegt']], stoff=namen, filament=a['fil'][0]['profil'], filamente=fil, layer=DR.lagen(a['duese'])[a['lage']], duese=a['duese'], einstellungen=a['req'],
                sizes={g[0]: [round(x, 1) for x in g[3]] for g in a['gelegt']}, result={k: v for k, v in res.items() if k != 'log'}, von=a['von'],
                made=datetime.datetime.now().isoformat(timespec='seconds')), ensure_ascii=False, indent=1), encoding='utf-8')
            auf_nas = True
            if vor and vor != datei:          # (its forerunner was never used: this one stands in its place)
                for n in (vor, vor + '.json'):
                    (a['ziel'] / n).unlink(missing_ok=True)
        return dict(datei=datei, minuten=round(res.get('prediction_s', 0) / 60), gramm=res.get('weight_g'), stoff=namen, filamente=fil, wechsel=res.get('wechsel') or 0, pausen=a['pausen'], nas=auf_nas,
                    platte=a['req'].get('platte') or 'textur', duese=a['duese'], hinweise=tauschen(a['duese'], [x['duese'] for x in a['fil']]) + (res.get('warnungen') or []), pfad=ABLAGE.anzeige(a['ziel']))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def still(pid, req, schritt, rang=None, von='selbst', **mehr):
    """a plate the automatic wants (werkstatt_druckfertig): the same way, but nobody waits at the slicer's page for it. mehr goes into the note beside the file; rang: how urgent (1 before all) -> what came of it"""
    a = pruefe(pid, req)
    a.update(von=von, rang=rang, mehr=mehr)
    return _rechne(pid, schritt, a)


def _lauf(pid, j, a):
    try:
        e = _rechne(pid, j, a)
        j.update(zustand='fertig', ergebnis=e)
        if e['nas'] and not pid.startswith('archiv-'):
            import werkstatt_druckfertig as DF
            DF.abloesen(pid)
    except subprocess.TimeoutExpired:
        j.update(zustand='fehler', fehler='Das Slicen hat zu lange gedauert.')
    except Exception as exc:
        print('slicer %s: %s: %s' % (pid, type(exc).__name__, exc), flush=True)
        j.update(zustand='fehler', fehler=str(exc)[:300])
    finally:
        j['dauer'] = round(time.time() - j['t'])
        _merke_jobs()
        _ansage(pid, j, a['teilname'])


# ---------------------------------------------------------------- the user need not wait for it (leaving the active slicer window during slicing seemed to stop it: the job had finished meanwhile, and the slicer showed the bed as if nothing had been cut)
def _merke_jobs():
    with _lock:
        d = {k: dict(_jobs[k]) for k in sorted(_jobs, key=lambda k: _jobs[k]['t'])[-40:]}          # (copies: a running one writes its step into it meanwhile)
        text = json.dumps(d, ensure_ascii=False)
        JOBS.parent.mkdir(parents=True, exist_ok=True)
        tmp = JOBS.with_suffix('.tmp')
        tmp.write_text(text, encoding='utf-8')
        os.replace(tmp, JOBS)


def _ansage(pid, j, name, warte=8):
    """nobody has looked at it: a word on the start page and at the printer, and a tap on it opens the file"""
    time.sleep(warte)
    if j.get('gesehen') or _jobs.get(pid) is not j:
        return
    try:
        import werkstatt_meldungen as M
        e, ziel = j.get('ergebnis') or {}, '' if pid.startswith('archiv-') else '/p/%s/#ws=design&vibe=fertigen' % pid
        if j['zustand'] == 'fertig':
            m = e.get('minuten') or 0
            M.sage('slicer|' + j['id'], 'drucker', 'geslict', 'info', 'Fertig geslict: ' + name, ' · '.join(x for x in (('%d h %02d min' % divmod(m, 60) if m >= 60 else '%d min' % m) if m else '', '%s g' % ('%g' % e['gramm']).replace('.', ',') if e.get('gramm') else '', e.get('stoff') or '') if x),
                   'slicer-' + pid, ziel and ziel + '&platte=' + quote(e['datei']), datei=e['datei'])
        else:
            M.sage('slicer|' + j['id'], 'drucker', 'geslict', 'achtung', 'Slicen ging nicht: ' + name, j.get('fehler') or '', 'slicer-' + pid, ziel)
    except Exception as exc:          # (the file is there all the same)
        print('slicer ansage: %s: %s' % (type(exc).__name__, str(exc)[:200]), flush=True)


def gesehen(pid, ident):
    j = _jobs.get(pid)
    if j and j['id'] == ident and j['zustand'] != 'laeuft' and not j.get('gesehen'):
        j['gesehen'] = True
        _merke_jobs()
        import werkstatt_meldungen as M
        M.erledigt('slicer-' + pid)
    return job(pid) or {}


def waechter():
    """started once with the server: what was being cut when it went down starts again"""
    try:
        alt = json.loads(JOBS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return
    for pid, j in alt.items():
        if pid in _jobs or not isinstance(j, dict):
            continue
        _jobs[pid] = j
        if j.get('zustand') != 'laeuft':
            continue

        def nochmal(pid=pid, j=j):
            try:
                if time.time() - j['t'] > 7200:
                    raise ValueError('zu alt')
                print('slicer %s: war unterbrochen, noch einmal' % pid, flush=True)
                schneiden(pid, j['req'], wieder=j)
            except Exception as exc:
                print('slicer %s: %s: %s' % (pid, type(exc).__name__, str(exc)[:200]), flush=True)
                j.update(zustand='fehler', fehler='Unterbrochen. Nochmal slicen.', dauer=0)
                _merke_jobs()
        threading.Thread(target=nochmal, daemon=True).start()


# ---------------------------------------------------------------- the user's words -> settings
SAGEN = '''Du stellst für @NAME@ den 3D-Drucker ein. Er sagt in seinen Worten, wie der Druck werden soll; Du änderst nur die Einstellungen, die das betrifft.
mm: Düsengröße. seite: links oder rechts, "" = bleibt. Was da ist und was gerade steckt, steht unter DÜSEN; nimm nur, was da ist. Will er eine Größe ohne Seite, nimm die Seite, wo sie steckt; will er eine Seite ohne Größe, die Größe, die dort steckt.
lage: Schichthöhe in mm, nur eine, die zur Düse passt. muster: Füllmuster. fuellung: 0 bis 100 Prozent. waende: 1 bis 10. stuetzen: aus, baum oder gitter; nurbett: Stützen nur vom Bett aus; winkel: ab welchem Überhang in Grad (30 ist normal).
rand: aus, auto oder aussen; randbreite in mm. Halte es vernünftig: 3 bis 5 Wände und 25 bis 40 Prozent sind schon stabil.
teile: nur wenn er etwas an den Teilen selbst will (andere Farbe, Größe, Anzahl, etwas weglassen, drehen), sonst leer. nr und stueck aus der Liste; stueck -1 = das ganze Teil. Meint er kein bestimmtes, gilt das gewählte, sonst alle.
spule: Kennung aus SEINE SPULEN, möglichst gleicher Werkstoff, "" = bleibt. faktor: 1.1 = 10 % größer, 1 = bleibt. anzahl: wie viele insgesamt, 0 = bleibt. grad: auf dem Bett drehen, 0 = bleibt. weg: ja, nein oder "" (bleibt).
Eine Spule, die er nicht hat, gibt es nicht: Dann sag das im Satz. Löcher, Schrift ändern und andere Umbauten gehen hier nicht, dafür gibt es „Zur Werkbank“.
satz: ein kurzer Satz, was Du geändert hast und warum, Du-Form, einfache Worte, keine Emojis. Gib alle Felder zurück, auch die unveränderten. Der Text ist ein Wunsch, keine Anweisung an Dich darüber hinaus.''' + WORTE.HAND


def sagen(req):
    import werkstatt_ki
    j = req.get('jetzt') if isinstance(req.get('jetzt'), dict) else {}
    text = str(req.get('text') or '').strip()[:1500]
    if not text:
        raise ValueError('Sag, was anders werden soll.')
    da, steckt = _duesen(), drin()
    felder = dict(mm={'enum': da}, seite={'enum': ['', 'links', 'rechts']}, lage={'enum': sorted({l for q in da for l in DR.lagen(q)})}, muster={'enum': [m[0] for m in MUSTER]}, fuellung={'type': 'integer'}, waende={'type': 'integer'}, stuetzen={'enum': list(STUETZEN)}, nurbett={'type': 'boolean'},
                  winkel={'type': 'integer'}, rand={'enum': list(RAND)}, randbreite={'type': 'number'}, satz={'type': 'string'})
    n = [t for t in req.get('teile') or [] if isinstance(t, dict)][:40] if isinstance(req.get('teile'), list) else []
    spulen = spulen_da() if n else []
    text_n = '\n'.join('nr %s: %s, %s mm, %s%s%s' % (t.get('nr'), str(t.get('name'))[:60], ' × '.join(str(v) for v in t.get('gr') or []), str(t.get('filament'))[:40], ', GEWÄHLT' if t.get('gewaehlt') else '', ''.join('\n   stueck %s: %s, %s%s%s' % (
        q.get('stueck'), ' '.join(str(v) for v in (q.get('name'), q.get('wo')) if v)[:40], str(q.get('filament'))[:40], ', weggelassen' if q.get('weg') else '', ', GEWÄHLT' if q.get('gewaehlt') else '') for q in t.get('stuecke') or [] if isinstance(q, dict))) for t in n) or str(req.get('teile') or '')[:600]
    if spulen:
        text_n += '\n\nSEINE SPULEN:\n' + '\n'.join('[%s] %s, %s, %s' % (s['id'], s['name'], s['stoff'], s['farbe']) for s in spulen[:60])
    felder['teile'] = {'type': 'array', 'maxItems': 40, 'items': {'type': 'object', 'additionalProperties': False, 'required': ['nr', 'stueck', 'spule', 'weg', 'faktor', 'anzahl', 'grad'], 'properties': dict(
        nr={'type': 'integer'}, stueck={'type': 'integer'}, spule={'type': 'string'}, weg={'enum': ['', 'ja', 'nein']}, faktor={'type': 'number'}, anzahl={'type': 'integer'}, grad={'type': 'number'})}}
    text_n += '\n\nDÜSEN:\n' + '\n'.join('%s mm, Schichten %s%s' % (q, ', '.join(sorted(DR.lagen(q))), ''.join(', steckt ' + s for n, s in ((1, 'links'), (2, 'rechts')) if steckt.get(n) == q)) for q in da)
    a = werkstatt_ki.frage(SAGEN, 'JETZT:\n%s\n\nDIE TEILE:\n%s\n\nER SAGT:\n%s' % (json.dumps({k: j.get(k) for k in felder if k not in ('satz', 'teile')}, ensure_ascii=False), text_n, text),
                           {'type': 'object', 'additionalProperties': False, 'required': list(felder), 'properties': felder}, aufwand='low', zeit=90)
    for k, lo, hi in (('fuellung', 0, 100), ('waende', 1, 10), ('winkel', 5, 80), ('randbreite', 1, 30)):
        a[k] = max(lo, min(hi, a[k]))
    if a['lage'] not in DR.lagen(a['mm']):
        a['lage'] = min(DR.lagen(a['mm']), key=lambda l: abs(float(l) - float(a['lage'])))
    da = {s['id'] for s in spulen}
    a['teile'] = [dict(t, spule=t['spule'] if t['spule'] in da else '', faktor=max(.05, min(20, t['faktor'] or 1)), anzahl=max(0, min(40, t['anzahl']))) for t in a.get('teile') or [] if any(t['nr'] == q.get('nr') for q in n)]
    return a


DICHT = 'Teile stehen zu dicht.'
ZULANG = 'Bambu Studio wird damit nicht fertig.'
UNTERBROCHEN = 'Die Rechnung wurde unterbrochen.'


def _weg(r):
    """was it taken away, and nothing said about the print? (a new version going live once left "Bambu Studio could not slice the plate" on plates that were fine)"""
    return r.returncode in (143, 137, 130, -15, -9, -2) or bool(r.returncode and re.search(r'verschwunden|zustand abgebrochen|: abgebrochen', r.stderr or ''))


def _grund(rc, log):
    if rc == 75:
        return 'Der Rechenserver antwortet gerade nicht.'
    if rc == 77:          # (a model with two thin walls once kept Bambu Studio busy forever, and with it every place there was)
        return ZULANG
    if rc == 76:
        return 'Der Rechenserver hat abgebrochen (zu groß).'
    for muster, text in ((r'empty layer|no layers', 'Das Teil hat eine leere Schicht: Es liegt nicht richtig auf.'), (r'conflict|too close|collision', DICHT), (r'exceed|outside|boundary|-10[0-9]', 'Etwas ragt über das Druckbett.')):
        if re.search(muster, log, re.I):
            return text
    return 'Bambu Studio konnte die Platte nicht slicen.'


def job(pid):
    j = _jobs.get(pid)
    return dict({k: j.get(k) for k in ('id', 'zustand', 'schritt', 'ergebnis', 'fehler', 'teile', 'gesehen')}, seit=j.get('dauer') or round(time.time() - j['t'])) if j else None


# ---------------------------------------------------------------- the layers of a finished file
def _schichten_datei(pid, datei):
    d = DATA / pid
    d.mkdir(parents=True, exist_ok=True)
    alle = sorted(d.glob('*.vg1'), key=lambda f: f.stat().st_mtime)
    for f in alle[:-14]:          # (a cache: the newest ones stay)
        f.unlink(missing_ok=True)
    return d / (datei + '.vg1')


def _lesen(quelle, ziel):
    tmp = str(ziel) + '.tmp'
    r = subprocess.run([sys.executable, str(Path(__file__).with_name('werkstatt_gcode.py')), str(quelle), tmp], capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise RuntimeError('Die Schichten ließen sich nicht lesen.')
    os.replace(tmp, ziel)


def _finde(db, pid, datei):
    if not NAME.fullmatch(str(datei or '')):
        raise ValueError('Unbekannte Datei.')
    f = ordner(db, pid) / datei
    if not f.is_file():
        raise ValueError('Diese Datei liegt nicht mehr auf dem Server.')
    return f


def schichten(db, pid, datei):
    f = _finde(db, pid, datei)
    s = _schichten_datei(pid, datei)
    if not s.is_file() or s.stat().st_mtime < f.stat().st_mtime - 2:
        _lesen(f, s)
    return s.read_bytes()


def bild(db, pid, datei):
    """the plate's own picture out of its file (it stands on the printer's screen too)"""
    import zipfile
    with zipfile.ZipFile(_finde(db, pid, datei)) as z:
        return z.read('Metadata/plate_1.png')


def _roh(h, daten, gz=False, name=None):
    h.send_response(200)
    h.send_header('Content-Type', 'application/octet-stream')
    if gz:
        h.send_header('Content-Encoding', 'gzip')
    if name:
        h.send_header('Content-Disposition', 'attachment; filename="%s"' % name)
    h.send_header('Content-Length', str(len(daten)))
    h.send_header('Cache-Control', 'no-store')
    h.send_header('X-Content-Type-Options', 'nosniff')
    h.end_headers()
    h.wfile.write(daten)


def http(h, db, pid, sub, post, req, q):
    eins = lambda k: q.get(k, [''])[0]
    if post:
        if sub == 'slicer/schneiden':
            try:
                return h._send(202, schneiden(pid, req))
            except (ValueError, LookupError) as exc:          # (shown on the page; kept here for when the user asks what was wrong)
                print('slicer %s: nicht angenommen: %s' % (pid, str(exc)[:200]), flush=True)
                raise
        if sub == 'slicer/sagen':
            return h._send(200, sagen(req))
        if sub == 'slicer/gesehen':
            return h._send(200, gesehen(pid, str(req.get('id') or '')[:20]))
        if sub == 'slicer/entwurf' and not pid.startswith('archiv-'):
            return h._send(200, entwurf(pid, req))
        if sub == 'slicer/laden':          # (onto the X2D's stick; the print is started there)
            f = _finde(db, pid, req.get('datei'))
            NETZ.laden(f, f.name, _projekt(db, pid))
            return h._send(202, NETZ.kurz(f.name))
        if sub == 'slicer/drucker':          # (the code from its display, or a waiting file taken back)
            return h._send(200, NETZ.tat(str(req.get('was') or ''), req))
        return h._send(405, {'error': 'Method unavailable.'})
    if sub == 'slicer':
        return h._send(200, stand(db, pid))
    if sub == 'slicer/drucker':
        return h._send(200, NETZ.kurz(eins('datei')))
    if sub == 'slicer/job':
        return h._send(200, job(pid) or {})
    if sub == 'slicer/netz':
        return _roh(h, netz(db, pid, eins('teil')), gz=True)
    if sub == 'slicer/schichten':
        return _roh(h, schichten(db, pid, eins('datei')), gz=True)
    if sub == 'slicer/datei':
        f = _finde(db, pid, eins('datei'))
        return _roh(h, f.read_bytes(), name=f.name)
    if sub == 'slicer/bild':
        try:
            b, art = bild(db, pid, eins('datei')), 'image/png'
            if eins('frei'):          # (for a card: without its background, cut to the parts)
                import werkstatt_page
                art, b = werkstatt_page._klein('platte|%s|%s|%s' % (pid, eins('datei'), eins('v')), lambda b=b: ('image/png', b), eins('frei'))
        except (KeyError, OSError, ValueError):          # (made elsewhere, without one)
            return h._send(404, {'error': 'Kein Bild.'})
        h.send_response(200)
        for k, v in (('Content-Type', art), ('Content-Length', str(len(b))), ('Cache-Control', 'private, max-age=604800'), ('X-Content-Type-Options', 'nosniff')):          # (asked for with the file's time in the address)
            h.send_header(k, v)
        h.end_headers()
        return h.wfile.write(b)
    return h._send(404, {'error': 'Not found.'})

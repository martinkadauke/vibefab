"""vibeFab: everything that has a shape can be turned with a finger, in the print archive and wherever 3D models for the printer and the mill are shown, with zoom too. drei_form.py makes the small file for the phone, vibe-drei.js shows it.

  stand(q)      q: archiv=<id> | mappe=druck&datei=<print file> | mappe=<order>&datei=<job> | mappe=bestand&datei=<id> | ganz=<project>          -> {z: da | rechnet | ohne, k: where to fetch it}
                asked for the first time it is worked out right away, two at a time; what is there stays until its source changes
  datei(k)      the bytes
                leise=1: only looking whether it is there; what takes minutes is not begun for that (z: spaeter)
  aus(szene, mappe, datei)     beside a photo (werkstatt_schaubild._machen): the shape is there anyway"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import zipfile
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_vibemill as V

HIER, FASSUNG = Path(__file__).resolve().parent, '2'          # (2: with the cameras of its photos)
DATEN = ABLAGE.zwischen('drei')
_lock, _platz = threading.Lock(), threading.Semaphore(2)
_laeuft, _nein = {}, {}          # {key: since}, {key: (when, why)}


def _key(*w):
    return hashlib.sha256('|'.join(str(x) for x in (FASSUNG, *w)).encode()).hexdigest()[:24]


def rechne(szene, ziel, zeit=600):
    """a folder with netze.json -> the file for the phone"""
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_suffix('.tmp%d' % threading.get_ident())
    r = subprocess.run(['nice', '-n', '10', os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-B', str(HIER / 'drei_form.py'), str(szene), str(tmp)], capture_output=True, text=True, timeout=zeit, stdin=subprocess.DEVNULL,
                       env=dict(os.environ, OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2'))
    if r.returncode or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise RuntimeError('drei_form: ' + ' '.join((r.stderr or r.stdout).split())[-300:])
    os.replace(tmp, ziel)


def aus(szene, mappe, datei):
    """what has just been photographed, for the finger as well; never in the way of the photo"""
    try:
        k = _job(mappe, datei)[0]
        if not (DATEN / k).is_file():
            rechne(szene, DATEN / k)
    except (OSError, LookupError, RuntimeError, subprocess.SubprocessError) as e:
        print('drei:', str(e)[:300], flush=True)


# ---------------------------------------------------------------- the sources: (key, what makes the folder with netze.json)
def _druck(datei, auftrag):
    """a print file, the parts as they lie on the plate"""
    def mache(work):
        (work / 'auftrag.json').write_text(json.dumps(auftrag), encoding='utf-8')
        r = subprocess.run(['nice', '-n', '10', os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-B', str(HIER / 'druck_form.py'), str(work / 'auftrag.json'), str(work / 'netz')], capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise RuntimeError('druck_form: ' + ' '.join((r.stderr or r.stdout).split())[-300:])
        return work / 'netz'
    import werkstatt_druckbild as DB
    s = DB.pfad(dict(d=datei)).stat()
    import werkstatt_schaubild as S
    weg = ('bahnen%d' % S.BAHNEN,) if not auftrag.get('stl') and DB.ohne_form(datei) else ()
    return _key('druck', datei, s.st_size, s.st_mtime_ns, auftrag.get('farben'), sorted((auftrag.get('stl') or {}).items()), *weg), mache


def _archiv(ident):
    import werkstatt_archiv as A
    import werkstatt_druckbild as DB
    x = A.finde(ident)
    if not x.get('datei') or not x.get('form'):
        raise LookupError('Von diesem Druck gibt es keine Form.')
    a = DB._auftrag(dict(d=x['datei'], name=os.path.basename(x['datei']), platte=x['platte']), echt=False)
    import werkstatt_umfaerben as UM
    neu = ((UM.stand(ident) or {}).get('spulen')) or {}
    a['farben'] = [(neu.get(str(n + 1)) or {}).get('farbe') or f for n, f in enumerate(a['farben'])]
    if x['form'] == 'gefunden':          # (the file itself has kept no shape, but its models lie elsewhere on the server)
        a['stl'] = {os.path.basename(t).lower(): str(V.NAS / A._formweg(dict(formen=A._lage['formen']), t, x['laeufe'][-1]['t'])) for t in x['d'].get('teile') or []}
    return _druck(DB.mit_platte(x), a)


def job_key(o):
    return _key('job', o.name, 'frei')          # (the finished piece, out of its board or block)


def _bestand(ident):
    import werkstatt_werkstueck as WS
    ort = WS.CAD / ident
    if not WS.B.ID.fullmatch(ident) or not (ort / 'netze.json').is_file():
        raise LookupError('Von diesem Stück gibt es keine Form.')
    s = (ort / 'netze.json').stat()
    return _key('bestand', ident, s.st_size, s.st_mtime_ns), lambda work: ort


def _job(mappe, datei):
    if mappe == 'bestand':
        return _bestand(datei)
    if mappe == 'druck':
        import werkstatt_druckbild as DB
        f = DB._finde(datei)
        if not f:
            raise LookupError('Diese Druckdatei gibt es nicht.')
        return _druck(f['d'], DB._auftrag(f))
    import werkstatt_schaubild as S
    o = S._ordner(mappe, datei)[1]
    netz = S.form_ort(o)

    def mache(work):
        if (netz / 'netze.json').is_file():
            return netz
        import werkstatt_zeit as Z          # (the user waits for it: worked out now, before everything else)
        aus = work / 'form'
        aus.mkdir()
        Z.packe(aus, 'schaubild_netz.py')
        wie, start = Z.reise(aus, mappe, 'schaubild_netz.py', True)
        S._rk(aus, ['--umgebung', 'cam-py312', *wie, '--rang', '1', '--kerne', '1', '--zeit', '30', '--ergebnis', 'aus', '--etikett', 'projekt=' + mappe.rsplit('/', 1)[-1][:60], '--etikett', 'job=' + datei,
                    '--etikett', 'zweck=Schaubild: Form', '--etikett', 'quelle=vibefab', '--', *start, mappe, datei, 'aus'], 1800)
        return aus / 'aus'
    return job_key(o), mache


def _ganz(name):
    import werkstatt_ganzbild as G
    import werkstatt_render as R
    f = G.bestes(name)
    if not f:
        raise LookupError('Von diesem Projekt gibt es kein Modell.')

    def mache(work):
        G.formen(f, work)
        teile = json.loads((work / 'teile.json').read_text(encoding='utf-8'))
        farbe = lambda t: '#%02x%02x%02x' % tuple(round(255 * v) for v in t['farbe']) if t.get('farbe') else ''
        (work / 'netze.json').write_text(json.dumps(dict(teile=[dict(datei=t['file'], name=t['name'], farbe=farbe(t)) for t in teile], aufnahmen=G.aufnahmen(teile), blicke=R.VIEWS)), encoding='utf-8')
        return work
    return _key('ganz', name, G.zeit(f), 'nah'), mache


def _aus_ordner(weg):
    """a shape or a plate that lies in a project's folder"""
    if not re.fullmatch(r'Projects/[^/]+(?:/[^/]+)+', weg) or any(t in ('..', '.', 'hand') or t[:1] == '.' for t in weg.split('/')) or not (V.NAS / weg).is_file():
        raise LookupError('Diese Datei gibt es nicht mehr.')
    f = V.NAS / weg
    if weg.lower().endswith('.stl'):
        s = f.stat()

        def mache(work):
            shutil.copyfile(f, work / 'teil.stl')
            (work / 'netze.json').write_text(json.dumps(dict(teile=[dict(datei='teil.stl', name=f.stem, farbe='')])), encoding='utf-8')
            return work
        return _key('stl', weg, s.st_size, s.st_mtime_ns), mache
    import werkstatt_druckbild as DB
    try:
        return _druck(weg, DB._auftrag(dict(d=weg, name=f.name), echt=False))
    except (KeyError, zipfile.BadZipFile):          # (never sliced: only the shapes)
        return _druck(weg, dict(datei=str(f), platte=1, farben=[], stoffe=[], schicht=.2, titel=f.stem))


def _quelle(q):
    eins = lambda k: str((q.get(k) or [''])[0])
    if eins('pfad'):
        return _aus_ordner(eins('pfad'))
    if re.fullmatch(r'[0-9a-f]{12}', eins('archiv')):
        return _archiv(eins('archiv'))
    if eins('ganz'):
        return _ganz(eins('ganz'))
    return _job(eins('mappe'), eins('datei'))


def stand(q):
    try:
        k, mache = _quelle(q)
    except (LookupError, OSError, ValueError, KeyError, TypeError) as e:
        return dict(z='ohne', text=str(e)[:160] if isinstance(e, LookupError) else '')
    if (DATEN / k).is_file():
        return dict(z='da', k=k)
    mappe = str((q.get('mappe') or [''])[0])
    if q.get('leise') and mappe not in ('', 'druck', 'bestand') and k not in _laeuft:
        return dict(z='spaeter')
    with _lock:
        t, warum = _nein.get(k) or (0, '')
        if time.time() - t < 600:
            return dict(z='ohne', text=warum)
        if k not in _laeuft:
            _laeuft[k] = time.time()
            threading.Thread(target=_los, args=(k, mache), name='drei', daemon=True).start()
    return dict(z='rechnet', k=k)


def _los(k, mache):
    work = ABLAGE.arbeit('drei')
    try:
        with _platz:
            rechne(mache(work), DATEN / k)
    except Exception as e:
        print('drei: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
        _nein[k] = (time.time(), str(e)[:160] if isinstance(e, LookupError) else '')
    finally:
        shutil.rmtree(work, ignore_errors=True)
        with _lock:
            _laeuft.pop(k, None)


def datei(k):
    if not re.fullmatch(r'[0-9a-f]{24}', str(k)) or not (DATEN / k).is_file():
        raise LookupError('Diese Form gibt es nicht.')
    return 'application/octet-stream', (DATEN / k).read_bytes()

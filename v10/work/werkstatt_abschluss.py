"""vibeFab: a finished job folder becomes an order for the mill. This used to be done by vibemill (POST /api/cam, art "fertig"), and three buttons ("An die Fräse", "Job anlegen", "Diese Fassung nehmen") waited for a version of it that was not on the server yet. The same steps, in the same order, with the same code (v10/vm), now here:

  uebernehmen(ziel, titel)   1 were exactly these files checked?  2 every rule once more, guide, drawings, the folder on the mill's list  3 in line for the night -> the order's id
  pruefe(ziel)               the checker over all files, on the compute server -> {ok, fehler, hinweise}
  bereit(ziel)               vibemill's `bereit` -> {fehlt, gebaut, hinweise}

Nothing here starts the mill or moves it. What is wrong is said in one sentence (RuntimeError), and the folder is the caller's to take away again."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import nasweg
import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F

PY = os.environ.get('BOARD_CAD_PYTHON') or 'python3'
LAEUFER = 'import os, sys\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\nsys.dont_write_bytecode = True\nfrom vibemill.cam.job import main\nmain()\n'


def auftrag(mid):
    """what the order's folder says about itself, {} when there is none"""
    try:
        return json.loads((F.V.NAS / 'CNC' / mid / 'auftrag.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _davor(ziel):
    """{order: what its folder says now} of the orders this folder is a version of: same place, same name but for the number"""
    stamm = lambda q: re.sub(r'-v\d+$', '', nasweg.rest(q))
    try:
        ich, orte = stamm(Path(ziel).relative_to(F.V.NAS).as_posix()), sorted((F.V.NAS / 'CNC' / '_bereit').iterdir())
    except (OSError, ValueError):
        return {}
    alle = {'_bereit/' + o.name: auftrag('_bereit/' + o.name) for o in orte if (o / 'auftrag.json').is_file()}
    return {k: a for k, a in alle.items() if stamm(a.get('quelle')) == ich}


def _aufschreiben(mid, davor):
    """every folder that was handed in is a version of its own. vibemill's last step writes the one before down only when a file has changed: a part that was pushed to another place in its board left no trace, and
    there was no way back to where it had been"""
    a, vorher = auftrag(mid), davor.get(mid) or {}
    l = list(a.get('fassungen') or [])
    if not a or not vorher.get('quelle') or a.get('quelle') == vorher['quelle'] or l and all(l[-1].get(k) == vorher.get(k) for k in ('quelle', 'erstellt')):
        return
    a['fassungen'] = (l + [dict(quelle=vorher['quelle'], erstellt=vorher.get('erstellt') or '', dateien={d['datei']: d.get('sha256') for d in vorher.get('dateien') or [] if d.get('datei')})])[-10:]
    z = F.V.NAS / 'CNC' / mid / 'auftrag.json'
    t = z.with_suffix('.tmp')
    t.write_text(json.dumps(a, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(t, z)


def bereit(ziel):
    """vibemill's own last step for a job folder. It asks what runs and what lies on the bed, and takes the real bits: catalogue and stock together, as they lie on the server (one without the other names bits the other does not know)"""
    vorher = _davor(ziel)
    tmp, echt = ABLAGE.arbeit('abschluss'), ABLAGE.stamm('daten')
    try:
        shutil.copytree(ABLAGE.bildcode(), tmp / 'code', ignore=shutil.ignore_patterns('__pycache__'))
        if all((echt / n).is_file() for n in ('bestand.toml', 'fraeser.toml')):
            for n in ('bestand.toml', 'fraeser.toml'):
                shutil.copyfile(echt / n, tmp / 'code' / 'daten' / n)
        env = dict(os.environ, VIBEMILL_NAS=str(F.V.NAS), VIBEMILL_APP_DATEN=str(tmp), VIBEMILL_EDGE=shutil.which('chromium') or '/usr/bin/chromium', VIBEMILL_SERVER=str(F.V.VIBEMILL or 'http://127.0.0.1:9'), HOME='/tmp', PYTHONUTF8='1')
        r = subprocess.run(['nice', '-n', '5', PY, '-B', str(Path(__file__).with_name('abschluss_lauf.py')), str(tmp / 'code'), str(ziel), str(F.V.NAS / 'CNC')], capture_output=True, text=True, timeout=900, env=env, stdin=subprocess.DEVNULL)
        z = next((x[2:] for x in reversed(r.stdout.splitlines()) if x.startswith('@@')), '')
        if r.returncode or not z:
            print('abschluss %s: %s' % (Path(ziel).name, (r.stderr or r.stdout)[-900:]), flush=True)
            raise RuntimeError('Der Abschluss ging schief.')
        b = json.loads(z)
        for mid in b['gebaut']:
            _aufschreiben(str(mid).replace('\\', '/'), vorher)          # (vorher: by its folder's name on the mill's list)
        return b
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def summen(ordner):
    return {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(Path(ordner).glob('*.nc'))}


def geprueft(ziel):
    """has the checker been over exactly these files? The computation writes down their sums when it has (cam_lauf.py)"""
    try:
        e = json.loads((Path(ziel) / 'ergebnis.json').read_text(encoding='utf-8'))
        blaetter = json.loads((Path(ziel) / 'einrichten.json').read_text(encoding='utf-8')).get('dateien') or {}
    except (OSError, ValueError, AttributeError):
        return False
    # (and has every one of them its sheet? A file without one was never meant to go to the mill)
    return bool(e.get('ok') and e.get('summen')) and e['summen'] == summen(ziel) and set(e['summen']) <= set(blaetter)


def pruefe(ziel):
    import werkstatt_cam as C
    ziel, work = Path(ziel), ABLAGE.arbeit('abschluss')
    try:
        ABLAGE.rechencode(work, ('vibemill', 'vibemill/cam', 'vibemill/app'))
        (work / 'lauf_pruefen.py').write_text(LAEUFER, encoding='utf-8', newline='\n')
        (work / 'eingabe').mkdir()
        for f in [*ziel.glob('*.nc'), *ziel.glob('*.npz'), ziel / 'pruefung.json']:
            shutil.copyfile(f, work / 'eingabe' / f.name)
        aus = C.auf_dem_knecht(work, ['python3', 'lauf_pruefen.py', 'pruefen', 'eingabe', 'aus'], 'Auftrag prüfen', {}, zeit=60, ram=8)
        return json.loads((aus / 'ergebnis.json').read_text(encoding='utf-8'))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def knapp(s, n=200):
    """what vibemill finds missing, in a readable length: whole sentences, never cut in the middle of a word"""
    s = re.sub(r'\s+', ' ', str(s)).strip()
    if len(s) <= n:
        return s
    e = max(s.rfind('. ', 0, n), s.rfind('? ', 0, n), s.rfind('! ', 0, n))
    return s[:e + 1] if e > 30 else s[:s.rfind(' ', 0, n)].rstrip(' ,;:(') + ' …'


def luecken(alt, d):
    """einrichten.json of an order's new version. Its numbers may jump (05, then 09), and vibemill wants to know why, else it accepts no version (its numbering rule). A gap the previous version had is no mistake of this one: it is explained as what it is. (Otherwise "Auftrag anpassen" failed there every time)"""
    nr = lambda n: int(re.match(r'\d+', n)[0]) if re.match(r'\d+', n) else None
    da = {nr(f.name) for f in Path(alt).iterdir() if f.is_file() and (f.suffix.lower() == '.nc' or 'extern' in f.name.lower())} | {nr(n) for n, e in (d.get('dateien') or {}).items() if isinstance(e, dict) and e.get('ausstehend')}
    da -= {None}
    erklaert = set()
    for k in d.get('luecken') or {}:
        z = [int(v) for v in re.findall(r'\d+', str(k))[:2]]
        erklaert |= set(range(z[0], z[-1] + 1)) if z else set()
    offen = [n for n in range(min(da), max(da)) if n not in da and n not in erklaert] if da else []
    neu, i = {}, 0
    while i < len(offen):
        k = i
        while k + 1 < len(offen) and offen[k + 1] == offen[k] + 1:
            k += 1
        neu['%02d' % offen[i] if k == i else '%02d-%02d' % (offen[i], offen[k])] = 'Diese Nummern gab es in der Fassung davor auch nicht'
        i = k + 1
    return dict(d, luecken=dict(d.get('luecken') or {}, **neu)) if neu else d


def _satz(s):
    return re.sub(r'\s+', ' ', str(s)).strip()[:240]


def uebernehmen(ziel, titel=''):
    ziel = Path(ziel)
    if (ziel / 'pruefung.json').is_file() and not geprueft(ziel):
        e = pruefe(ziel)
        if not e.get('ok'):
            raise RuntimeError('Die Prüfung lehnt den Job ab: ' + _satz((e.get('fehler') or ['ohne Grund'])[0]))
    b = bereit(ziel)
    if b['fehlt']:
        raise RuntimeError('Noch nicht startklar: ' + _satz(b['fehlt'][0]))
    mid = next((str(q).replace('\\', '/') for q in [*b['gebaut'], *b['mappen']] if q), '')
    if not mid:
        raise RuntimeError('Daraus wurde kein Auftrag.')
    F._vergiss('/api/mappen')
    threading.Thread(target=laden, args=(mid,), daemon=True, name='abschluss-laden').start()
    return mid


def laden(mid, jetzt=False, sagen=None, dateien=None):
    """into the mill's queue as soon as vibemill has seen the folder (it reads its folders anew every few seconds) -> did that work?"""
    import werkstatt_fraesjob as J
    for _ in range(20):
        try:
            J._vergiss(mid)
            J.hochladen(mid, dateien, jetzt)
            return True
        except (LookupError, ValueError, RuntimeError) as e:
            if sagen:
                sagen(str(e)[:200])
            time.sleep(6)
            F._vergiss('/api/mappen')
    print('abschluss: %s ist nicht in der Warteschlange der Fräse' % mid, flush=True)
    return False

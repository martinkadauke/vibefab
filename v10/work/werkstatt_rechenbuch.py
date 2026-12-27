"""vibeFab: the book of everything that is computed for the user, wherever it runs. Every calculation of the fabrication process is shown: CAD drawings, Blender images, and jobs computed after probing.

What goes through the compute server (slicing, milling paths, photos, 3D courses) stands in its own list. Here is the rest:

  with mit('CAD-Modell', was='3 Teile'):          the places that know what they do say it themselves (cad_history.kernel builds every model, werkstatt_ki asks Claude, werkstatt_film makes films …)
  FUER.pid / FUER.alle                            for which project: the page's request sets it for its thread, a turn of the agent for its whole process
  waechter()                                      what nobody says is seen anyway: every second a look at this container's programs (which of ours, for which project; nothing else of a call is kept), and at vibemill, which
                                                  fits a file to the board after probing and then sends it to the mill
  laeuft() · liste(ab)                            what is at work now · what was, newest first

Several processes write here (every turn of the agent is one of its own), so what runs is a small file each, and what is done a line at the end of one."""
import contextlib
import json
import os
import re
import threading
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE

PROC = Path('/proc')
BEHALTEN = 3 * 86400          # (s)
# our programs that draw or compute, and what they are called. Not here: the ones that say it themselves, and the ones that only make a picture smaller
PROGRAMM = {'project_view.py': 'CAD-Ansicht', 'feature_timeline.py': 'CAD-Verlauf', 'installed_fit.py': 'Passt alles zusammen?', 'project_motion.py': 'Bewegung prüfen', 'project_analysis.py': 'Belastung rechnen',
            'case_field.py': 'Belastung rechnen', 'native_stress.py': 'Belastung rechnen', 'project_stability.py': 'Kippt es?', 'project_drawing.py': 'Zeichnung', 'project_assembly.py': 'Bauanleitung', 'board_draft.py': 'Platine',
            'project_render.py': 'CAD-Bild', 'werkstatt_edit_cad.py': 'CAD-Modell', 'werkstatt_mcp_cad.py': 'CAD-Modell', 'werkstueck_cad.py': 'Werkstück als CAD', 'opferstueck_cam.py': 'Opferplatte', 'product_step.py': 'Kaufteil als CAD',
            'druck_lage.py': 'Teile auf der Platte anordnen', 'druck_form.py': 'Form fürs Bild', 'archiv_netz.py': 'Druck lesen', 'aufbau_weg.py': 'Platz auf der Opferplatte'}
ID = re.compile(r'(?<![0-9a-f])[0-9a-f]{20}(?![0-9a-f])')
FUER = threading.local()
_alle = dict(pid=None)          # (a whole process at work for one project)
_nr, _titel, _gesehen, _vm = [0], {}, {}, {}
_lock = threading.Lock()


def _ordner():
    return ABLAGE.werkstatt('rechnet')


LAUF = os.urandom(6).hex()          # (this start of the program)
ENDET = [False]          # (serve.py is about to take on new code: what stops now was stopped, it did not fail)


def _buch():
    return ABLAGE.werkstatt('rechenbuch.jsonl')


def fuer(pid, alle=False):
    """what this thread (alle: this process) computes from now on is for this project; None: for none"""
    if alle:
        _alle['pid'] = pid
    FUER.pid = pid


def titel(pid):
    """the project's name"""
    if not pid:
        return ''
    t = _titel.get(pid)
    if not t or time.time() - t[0] > 60:
        try:
            import projects
            with projects.database() as db:
                r = db.execute('SELECT name FROM project WHERE id=?', (pid,)).fetchone()
            t = (time.time(), str(r[0]) if r else '')
        except Exception:          # (the name is only the line's heading)
            t = (time.time(), '')
        _titel[pid] = t
    return t[1]


# ---------------------------------------------------------------- writing
def _an(e):
    with _lock:
        _nr[0] += 1
        e['id'] = '%d-%d-%d' % (os.getpid(), _nr[0], round(e['start']))
    try:
        o = _ordner()
        o.mkdir(parents=True, exist_ok=True)
        t = o / ('.%s.tmp' % e['id'])
        t.write_text(json.dumps(dict(e, proc=os.getpid(), seit=_seit(os.getpid()), lauf=LAUF), ensure_ascii=False), encoding='utf-8')
        os.replace(t, o / (e['id'] + '.json'))
    except OSError:
        pass
    return e


def _aus(e, z='fertig', ende=None):
    e = dict({k: v for k, v in e.items() if k not in ('id', 'proc', 'seit', 'lauf')}, ende=round(ende or time.time(), 1), z=z)
    try:
        if e['ende'] - e['start'] >= .4 or e.get('immer'):          # (a look that takes no time is not worth a line)
            e.pop('immer', None)
            with open(_buch(), 'a', encoding='utf-8') as h:
                h.write(json.dumps(e, ensure_ascii=False) + '\n')
    except OSError:
        pass


def _raus(ident):
    try:
        (_ordner() / (ident + '.json')).unlink(missing_ok=True)
    except OSError:
        pass


@contextlib.contextmanager
def mit(zweck, was='', titel_='', pid=None, wo='server', gpu=False):
    """while this lasts, it stands under "Rechnen"; afterwards in the list. Never in the way: an error in here is nobody's problem"""
    p = pid or getattr(FUER, 'pid', None) or _alle['pid']
    e = _an(dict(zweck=zweck, was=str(was or '')[:80], titel=titel_ or titel(p), projekt=p or '', wo=wo, gpu=bool(gpu), start=round(time.time(), 1)))
    z, w = 'fertig', {}
    try:
        yield e
    except BaseException as x:
        z, w = ('abgebrochen', {}) if ENDET[0] else ('fehlgeschlagen', dict(fehler=('%s: %s' % (type(x).__name__, x))[-300:]))          # (why: werkstatt_rechenfehler makes a sentence of it)
        raise
    finally:
        _raus(e['id'])
        _aus(dict(e, **w), z)


# ---------------------------------------------------------------- reading
def _seit(proc):
    """when this process began, as the system counts it ('' when it is gone). The number alone says nothing: after a restart the server has the same one again, and what was cut off looked as if it still ran"""
    try:
        return (PROC / str(proc) / 'stat').read_text(errors='replace').rsplit(')', 1)[1].split()[19]
    except (OSError, IndexError):
        return ''


def _lebt(e):
    if e.get('proc') == os.getpid() and e.get('lauf') != LAUF:          # (the server took on new code: the same process, but what it computed before is gone with the old one)
        return False
    s = _seit(e.get('proc'))
    return bool(s) and str(e.get('seit') or '') == s


def laeuft():
    out = []
    try:
        dateien = list(_ordner().glob('*.json'))
    except OSError:
        return []
    for f in dateien:
        try:
            e = json.loads(f.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not _lebt(e):          # (its process was ended in the middle of it: a restart, a stop)
            _raus(f.stem)
            _aus(e, 'abgebrochen')
            continue
        out.append(e)
    return sorted(out, key=lambda e: e['start'])


def liste(ab, hoechstens=400):
    """what was done since then, newest first"""
    try:
        with open(_buch(), 'rb') as h:
            h.seek(0, 2)
            h.seek(max(0, h.tell() - 400000))
            zeilen = h.read().decode('utf-8', 'replace').splitlines()
    except OSError:
        return []
    out = []
    for z in reversed(zeilen):
        try:
            e = json.loads(z)
        except ValueError:
            continue
        if e.get('ende', 0) < ab or len(out) >= hoechstens:
            break
        out.append(e)
    return out


# ---------------------------------------------------------------- seeing what nobody says
def _programme():
    """[(process, start mark, purpose, project, where)] of our own programs at work in this container"""
    daten, roh, out = str(ABLAGE.werkstatt('x').parents[1]), {}, []
    for p in PROC.iterdir():
        if not p.name.isdigit():
            continue
        try:
            with open(p / 'cmdline', 'rb') as h:
                a = h.read(6000).decode('utf-8', 'replace').split('\0')
            s = (p / 'stat').read_text(errors='replace').rsplit(')', 1)[1].split()          # (state, parent, …, started: the 22nd of the line)
            roh[p.name] = (a, s[1], s[19])
        except (OSError, IndexError):
            continue
    for n, (a, eltern, start) in roh.items():
        skript = next((x for x in a[:6] if x.endswith('.py')), '')
        if a[0].endswith('_bundled/claude'):
            try:
                cwd = os.readlink(PROC / n / 'cwd')
            except OSError:
                continue
            pid = ID.search(cwd)
            if pid and cwd.startswith(daten + '/'):          # (a turn on a project. The short questions say it themselves)
                out.append((n, start, 'Denkt nach', pid[0], 'claude'))
            continue
        z = PROGRAMM.get(skript.rsplit('/', 1)[-1])
        if not z or not skript.startswith('/app/') or a[0].endswith('nice'):          # (a copy somewhere else is a test)
            continue
        e = roh.get(eltern)
        if e and PROGRAMM.get(next((x for x in e[0][:6] if x.endswith('.py')), '').rsplit('/', 1)[-1]) == z:
            continue
        pid = next((m[0] for m in (ID.search(x) for x in a[1:8] if len(x) < 400) if m), None)
        out.append((n, start, z, pid, 'server'))
    return out


def _blick():
    da = set()
    for n, start, zweck, pid, wo in _programme():
        k = (n, start)
        da.add(k)
        if k not in _gesehen:
            _gesehen[k] = _an(dict(zweck=zweck, was='', titel=titel(pid), projekt=pid or '', wo=wo, gpu=False, start=round(time.time(), 1)))
    for k in [k for k in _gesehen if k not in da]:
        e = _gesehen.pop(k)
        _raus(e['id'])
        _aus(e)


def _vibemill():
    """after probing: the file is fitted to the board, then sent to the mill. Nobody but vibemill knows"""
    import werkstatt_fraese as F
    import werkstatt_vibemill as V
    if not V.VIBEMILL:
        return False
    b = ((F._leise('/api/status', 3, {}) or {}).get('verbindung') or {}).get('belegt') or {}
    if b.get('art') not in ('brettcheck', 'gedreht') and not _vm.get('e'):
        return False
    try:
        z = V._call('GET', '/api/fraese/brettcheck', timeout=4, tries=1) or {}
    except (ValueError, RuntimeError):
        return True
    s = z.get('schritt') if z.get('laeuft') else ''
    if z.get('beginn') != _vm.get('beginn'):
        _vm.update(beginn=z.get('beginn'), gerechnet=False, schritt='')
    if s != _vm.get('schritt') and _vm.get('e'):
        e = _vm.pop('e')
        _raus(e['id'])
        _aus(e)
    if s in ('rechnen', 'hochladen') and s != _vm.get('schritt'):
        m = next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == z.get('mappe')), {})
        kopf = dict(titel=m.get('titel') or str(z.get('mappe') or '').split('/')[-1].replace('_', ' '), projekt='', wo='server', gpu=False, was=F.jobname(z.get('datei')), start=round(time.time(), 1))
        if s == 'hochladen' and not _vm['gerechnet']:          # (over before the next look: a second or two)
            _aus(dict(kopf, zweck='An das Brett anpassen', start=round(time.time() - 1, 1), immer=True))
        _vm['gerechnet'] = True
        _vm['e'] = _an(dict(kopf, zweck='An das Brett anpassen' if s == 'rechnen' else 'Auf die Fräse kopieren'))
    _vm['schritt'] = s
    return True


def _kuerzen():
    """three days are enough"""
    try:
        f = _buch()
        if not f.exists() or f.stat().st_size < 1500000:
            return
        neu = [json.dumps(e, ensure_ascii=False) for e in reversed(liste(time.time() - BEHALTEN, 3000))]
        t = f.with_suffix('.tmp')
        t.write_text('\n'.join(neu) + '\n', encoding='utf-8')
        os.replace(t, f)
    except OSError:
        pass


def _wachen():
    n = 0
    while True:
        dicht = False
        try:
            _blick()
            dicht = _vibemill() if n % 2 == 0 or _vm.get('schritt') else False
            if n % 1800 == 0:
                _kuerzen()
        except Exception as x:
            print('rechenbuch: %s: %s' % (type(x).__name__, str(x)[:200]), flush=True)
            time.sleep(20)
        n += 1
        time.sleep(.7 if dicht else 1.2)


def waechter():
    laeuft()          # (what a restart cut off is put away)
    threading.Thread(target=_wachen, name='rechenbuch', daemon=True).start()

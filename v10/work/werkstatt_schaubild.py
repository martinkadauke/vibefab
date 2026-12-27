"""vibeFab: the show picture of a mill job: how the piece looks when THIS job is done, as a photo. A render is generated while the mill works, and clicking the thumbnail shows it.

  bestellen(folder, job)   makes it once per job and state of the folder; waechter() orders it by itself while the mill works on a job
  1. the shape      schaubild_netz.py on the compute server (cam-py312) with vibemill's own simulation: /vibemill is its code, read only
  2. the pictures   schaubild_szene.py in Blender: on the compute server as soon as it has a Blender environment (a graphics card, or the
                    owner's PC: the service chooses), else here on the processor, last in line
  stand(), datei()         what the page shows; until the picture is there, vibemill's own small one of the same job

Folders of the photo corner (hand/) are never drawn: they may hold private pictures."""
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import nasweg
import werkstatt_ablage as ABLAGE
import rk_dienst
import werkstatt_vorrang
import werkstatt_fraese as F
import werkstatt_rechenfehler as RF

HIER = Path(__file__).resolve().parent
DATA = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'schaubilder'
CAM = ABLAGE.bildcode()
RK = os.environ.get('RK', 'rk')
BLENDER = os.environ.get('BLENDER', '/opt/blender/blender')
FASSUNG = '1'          # (a new look: count up, the pictures are made again when asked for)
JOB = re.compile(r'[^/\\]{1,140}\.nc', re.I)
_lock = threading.Condition()
_warten, _jetzt, _fehler = {}, {}, {}


def _mappe(mid):
    return next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == mid), None) if not str(mid).startswith('hand/') else None


def _ordner(mid, datei):
    """where this job's pictures lie; a changed folder (new date) gets its own"""
    if mid == 'druck':
        import werkstatt_druckbild as DB
        return DB.ordner(datei)
    m = _mappe(mid)
    if not m or not JOB.fullmatch(str(datei or '')) or not any(j.get('datei') == datei for j in m.get('jobs') or []):
        raise LookupError('Diesen Job gibt es nicht.')
    j = next(j for j in m['jobs'] if j.get('datei') == datei)
    alt = DATA / hashlib.sha256('|'.join((FASSUNG, mid, datei, str(m.get('erstellt')), str(j.get('version')), str(F.bildstand(m)))).encode()).hexdigest()[:20]
    k = (mid, datei, str(m.get('erstellt')))
    if time.time() - _merk.get(k, (0, ''))[0] > 60:          # (every list of jobs asks for all of them)
        if len(_merk) > 4000:
            _merk.clear()
        _merk[k] = (time.time(), _inhalt(m, mid, datei))
    neu = DATA / _merk[k][1]
    if not neu.exists() and (alt / 'fertig.json').is_file():          # (made under the old name)
        try:
            alt.rename(neu)
        except OSError:
            return m, alt
    return m, neu


_gelesen, _merk = {}, {}


def _inhalt(m, mid, datei):
    """what this job's picture hangs on: the files up to it, how the board lies and what is missing in it. A new version that only changes a later job, or the words, leaves it as it is"""
    import brett_loecher as BL
    nah = '|nah2' if mid.startswith('_bereit') and [j.get('datei') for j in m.get('jobs') or []][-1:] != [datei] else ''          # (from close up when the job is small; what lies in the archive keeps its photo)
    o, h = F.V.NAS / 'CNC' / mid, hashlib.sha256(('%s|%s|%s%s' % (FASSUNG, mid, m.get('material'), nah)).encode())
    anders = {d: z for d, z in BL.nullhoehen(m, [str(j.get('datei') or '') for j in m.get('jobs') or []], o / 'makera').items() if z}
    if anders:          # (jobs with a zero of their own: their pictures used to be wrong. All others keep theirs)
        h.update(json.dumps(['z0b', anders, sorted(BL.fremd(m))], sort_keys=True).encode())
    if BL.dazwischen(m, datei):          # (what came after the pins in the board below used to be drawn into that board: the back of a wooden sword)
        h.update(b'brett')
    if any(a.get('art') == 'laser' for j in m.get('jobs') or [] for a in j.get('ablauf') or []):          # (a burnt picture now has its tones)
        h.update(b'ton')
    f = o / 'auftrag.json'
    try:          # (vibemill has worked the marks of all files out when the order came in)
        k = (str(f), f.stat().st_mtime_ns, str(m.get('erstellt')))
        if k not in _gelesen:
            _gelesen[k] = {d['datei']: d.get('sha256') for d in json.loads(f.read_text(encoding='utf-8')).get('dateien') or [] if d.get('datei')}
        summen = _gelesen[k]
    except (OSError, ValueError, AttributeError):
        summen = {}
    for j in m.get('jobs') or []:
        n = str(j.get('datei') or '')
        if j.get('extern') and isinstance(j.get('guss'), dict):          # (poured before it: the pockets are full then)
            h.update(json.dumps(['guss', n, j['guss']], sort_keys=True).encode())
        if not JOB.fullmatch(n) or j.get('extern'):
            continue
        if summen.get(n):
            h.update(('|%s %s' % (n, summen[n])).encode())
            b = BL.blatt(m, n)
            h.update(json.dumps([b.get(q) for q in ('stock', 'stock_ecke', 'stock_lage', 'stock_loecher', 'aufspannung')], sort_keys=True).encode())
            if n == datei:
                break
            continue
        try:
            f = o / 'makera' / n
            s = f.stat()
            k = (str(f), s.st_size, s.st_mtime_ns)
            if k not in _gelesen:
                with open(f, 'rb') as q:
                    _gelesen[k] = hashlib.file_digest(q, 'sha256').hexdigest()
            h.update(('|%s %s' % (n, _gelesen[k])).encode())
        except OSError:
            h.update(('|%s ?' % n).encode())
        b = BL.blatt(m, n)
        h.update(json.dumps([b.get(q) for q in ('stock', 'stock_ecke', 'stock_lage', 'stock_loecher', 'aufspannung')], sort_keys=True).encode())
        if n == datei:
            break
    return h.hexdigest()[:20]


_code = {}


KENNT = 3          # (what vibemill's pictures changed up to this version is known below; a later one is not judged here)


def _eben(o, m):
    """does the board of this folder lie the plain way, for every file the same: no skew, not turned, one corner per side, no bit whose shape the older code draws differently?"""
    if (o / 'bilder' / 'werkstuecke.json').is_file() and (json.loads((o / 'bilder' / 'werkstuecke.json').read_text(encoding='utf-8')) or {}).get('dateien'):          # (corrected by hand afterwards)
        return False
    q = nasweg.rest((m if m.get('quelle') else json.loads((o / 'auftrag.json').read_text(encoding='utf-8'))).get('quelle'))
    q = F.V.NAS / q if q else None
    f = next((x for x in (o / 'einrichten.json', q and q / 'einrichten.json') if x and x.is_file()), None)
    d = json.loads(f.read_text(encoding='utf-8')) if f else {}
    alle, lage = d.get('dateien') or {}, {}
    for b in [d] + [x.get('blatt') or x for x in (alle.values() if isinstance(alle, dict) else alle) if isinstance(x, dict)]:
        if b.get('stock_lage'):
            return False
        if b.get('stock') and b is not d:
            lage.setdefault(str(b.get('aufspannung') or ''), set()).add(json.dumps([[round(float(v), 2) for v in b['stock'][:2]], b.get('stock_ecke') or d.get('stock_ecke') or [0, 0]]))
    return all(len(v) == 1 for v in lage.values()) and not any(re.search(r'konisch|kegel|tapered', '%s %s' % (b.get('fraeser'), b.get('name')), re.I) for b in m.get('bits') or [])


def zu_alt(m, datei):
    """were vibemill's own pictures of this folder drawn by a newer vibemill than the one whose code lies here? That one knows how the board really lay and which side was up, the older one does not (on four tiles front and back were taken for one side): then no photo of our own, vibemill's picture is the right one. Work on the 4th axis was never concerned, and neither is a board that simply lies there: both draw it alike."""
    try:
        o, f = F.V.NAS / 'CNC' / str(m['id']), CAM / 'vibemill' / 'app' / 'bilder.py'
        t = f.stat().st_mtime
        if _code.get('t') != t:
            q = re.search(r'^FASSUNG\s*=\s*(\d+)', f.read_text(encoding='utf-8'), re.M)
            _code.update(t=t, n=int(q[1]) if q else 1)
        soll = int(json.loads((o / 'bilder' / 'ergebnis.json').read_text(encoding='utf-8')).get('fassung') or 1)
        if soll <= _code['n'] or soll <= KENNT and _eben(o, m):
            return False
        with open(o / 'makera' / str(datei), encoding='utf-8', errors='replace') as h:          # (a file that turns the A axis is work on the 4th axis)
            return not re.search(r'^G0?[01]\b[^;(\n]*\bA-?\d', h.read(12000), re.M)
    except (OSError, ValueError, AttributeError, TypeError, KeyError):
        return False


LICHT = int(re.search(r'^LICHT = (\d+)', (HIER / 'blender_licht.py').read_text(encoding='utf-8'), re.M)[1])
_licht_merk = {}


BAHNEN = 3          # (how a shape is read back from the paths of a print file, archiv_bahnen.py. Count up: the pictures of such prints are made once more. 2: no skins in the eye sockets of a skull. 3: the last layer of what was ironed, floors drawn by hand)
_krumm = set()          # the folders of prints whose shape comes from their paths


def _altes_licht(o):
    """was this picture made in an older light, or of a shape that is read better today? (it stays until the new one is there)"""
    f = o / 'fertig.json'
    try:
        t = f.stat().st_mtime_ns
        if _licht_merk.get(o.name, (0, 0, 0))[0] != t:
            d = json.loads(f.read_text(encoding='utf-8'))
            _licht_merk[o.name] = (t, int(d.get('licht') or 1), int(d.get('bahnen') or 0))
    except (OSError, ValueError):
        return False
    _, licht, bahnen = _licht_merk[o.name]
    return licht < (2 if o.name.startswith('druck-') else LICHT) or o.name in _krumm and bahnen < BAHNEN          # (3 changed only what comes from the mill)


def veraltet(mid, datei):
    """would the picture of it be a better one today?"""
    if mid == 'druck':
        import werkstatt_druckbild as DB
        if DB.ohne_form(datei):
            _krumm.add(_ordner(mid, datei)[1].name)
    return _altes_licht(_ordner(mid, datei)[1])


def bestellen(mid, datei, eilig=False, neues_licht=False):
    """-> 'da', 'wartet', 'laeuft', 'ohne' (there will be none) or the reason it cannot be made"""
    m, o = _ordner(mid, datei)
    if mid != 'druck' and zu_alt(m, datei):
        return 'ohne'
    if (o / 'fertig.json').is_file() and not (neues_licht and _altes_licht(o)):
        return 'da'
    k = o.name
    with _lock:
        if k in _jetzt:
            if eilig and werkstatt_vorrang.ist():
                _heben(_jetzt[k])
            return 'laeuft'
        if k in _fehler and time.time() - _fehler[k][0] < 3600:
            return 'fehler'
        if k not in _warten or eilig:
            _warten.pop(k, None)
            alt = dict(_warten)
            _warten.clear()
            neu = {k: dict(mid=mid, datei=datei, ordner=o, projekt=m.get('projekt') or '', eilig=eilig, wer=werkstatt_vorrang.wer())}
            _warten.update({**neu, **alt} if eilig else {**alt, **neu})
        _lock.notify()
    return 'wartet'


def _heben(j):
    """the background is at it already, and now the user waits for it: from here on it is the user's, also at the compute server (looked at again while the page asks, it may only be on its way there)"""
    a = j.get('a')
    if not a or a.get('eilig') and j.get('gehoben', 0) >= 5 or time.time() - j.get('hob', 0) < 4 or a.get('eilig') and not j.get('gehoben'):          # (ordered by the user in the first place: nothing to do)
        return
    a.update(eilig=True, wer=werkstatt_vorrang.wer())
    j.update(gehoben=j.get('gehoben', 0) + 1, hob=time.time())
    threading.Thread(target=rk_dienst.hebe, args=('bild|%s|%s' % (a['mid'], a['datei']),), daemon=True).start()


def nochmal(mid, datei):
    k = 'bestand-' + datei if mid == 'bestand' else _ordner(mid, datei)[1].name
    _fehler.pop(k, None)
    if mid == 'bestand':
        with _lock:
            _warten[k] = dict(mid=mid, datei=datei, ordner=None, projekt='Bestand', eilig=True, wer=werkstatt_vorrang.wer())
            _lock.notify()
    else:
        bestellen(mid, datei, eilig=True)


def wartend():
    """what the user has ordered and what has not begun yet: [(folder, file, labels as its job will carry them)]"""
    out = []
    for a in list(_warten.values()):
        if a.get('eilig'):
            e = dict(projekt=a['projekt'] or 'Werkstatt', job=a['datei'], mappe=a['mid'], zweck='Schaubild: Foto')
            try:
                if a['mid'] == 'druck':
                    import werkstatt_druckbild as DB
                    m = DB.ordner(a['datei'])[0]
                    e = dict(titel=m['titel'] or 'Druck', job=m['name'], projekt=m['projekt'] or 'Druck', zweck=e['zweck'])
                elif a['mid'] == 'bestand':
                    import werkstatt_bestand as B
                    e = dict(projekt='Bestand', job=next((B.nenn(x) for x in B.liste() if x['id'] == a['datei']), 'Werkstück'), zweck=e['zweck'])
            except (LookupError, OSError):
                pass
            out.append((a['mid'], a['datei'], e))
    return out


def stand(mid, datei, machen=True):
    m, o = _ordner(mid, datei)
    z = 'da' if (o / 'fertig.json').is_file() and (mid == 'druck' or not zu_alt(m, datei)) else bestellen(mid, datei, eilig=True) if machen else ''
    out = dict(z=z, mappe=mid, datei=datei, titel=m.get('titel') or '', name=m['name'] if mid == 'druck' else F.jobname(datei, m.get('werkstueck'), m.get('projekt')), klein=datei if mid == 'druck' else 'ergebnis_%s_schraeg.png' % datei[:-3])
    if z == 'da':
        f = json.loads((o / 'fertig.json').read_text(encoding='utf-8'))
        out.update(bilder=len(f['bilder']), auf=f.get('karte') or '')
    elif z == 'laeuft':
        out['schritt'] = (_jetzt.get(o.name) or {}).get('schritt')
    return out


def bild(mid, datei, n, klein=False):
    _, o = _ordner(mid, datei)
    try:
        f = o / json.loads((o / 'fertig.json').read_text(encoding='utf-8'))['bilder'][int(n)]
        return 'image/jpeg', ((o / ('klein_' + f.name)) if klein and (o / ('klein_' + f.name)).is_file() else f).read_bytes()
    except (OSError, ValueError, IndexError, KeyError) as e:
        raise LookupError('Dieses Bild gibt es noch nicht.') from e


# ---------------------------------------------------------------- making one
class Spaeter(RuntimeError):
    """the compute server was away for a moment, or the job was taken back: nothing is wrong with it, it is simply done again (after a service restart, pictures that were just being made would otherwise have waited a day)"""


def _rk(work, args, zeit):
    r = subprocess.run([RK, 'lauf', *args], cwd=work, capture_output=True, text=True, timeout=zeit, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise (Spaeter if r.returncode in (75, -15) else RuntimeError)('rk %d: %s' % (r.returncode, ' '.join((r.stdout + r.stderr).split())[-500:]))
    return r.stdout


def _leise_hier(befehl, **k):
    """here on the server, last in line and only on the cores the compute server uses too (the virtual machines keep theirs)"""
    vor = ['nice', '-n', '19']
    if shutil.which('taskset') and (os.cpu_count() or 1) >= 20:
        vor += ['taskset', '-c', os.environ.get('SCHAUBILD_KERNE', '10-19')]
    return subprocess.run(vor + befehl, capture_output=True, text=True, stdin=subprocess.DEVNULL, **k)


def _blender_dort():
    """the compute server's Blender environment, the one with a graphics card first. Which computer and which card takes the job is the service's
    choice (--wandern: the user's laptop when it is free, else the server; without a card after a minute's wait)"""
    try:
        import werkstatt_page
        da = [u for u in werkstatt_page._rk('/umgebungen').get('umgebungen') or [] if str(u.get('name') or '').startswith('blender')]
        return next((u['name'] for u in sorted(da, key=lambda u: not u.get('gpu'))), None)
    except (OSError, ValueError, AttributeError):
        return None


def blender(work, skript, worte, etikett, eilig=True):
    """THE way to Blender, for every picture there is: a folder with everything the script needs; it writes into its folder "bilder". On the computer the service chooses, the laptop's card first -> False: there is none, do it here.
    worte(card?) gives the script's arguments"""
    umgebung = _blender_dort()
    if not umgebung:
        return False
    shutil.copyfile(HIER / 'blender_sauber.py', work / 'blender_sauber.py')          # (before and after: a scene that breaks off never reaches the second one)
    for ram in ('3', '6'):          # (the laptop takes a job only when that much is free beside its own programs. The photos so far needed 2.5 GB; one that needs more: once more with room)
        try:
            _rk(work, ['--umgebung', umgebung, '--wandern', '--dateien', '.', '--rang', '1' if eilig else '4', '--ram', ram, '--kerne', '2' if 'cuda' in umgebung else '4', '--zeit', '60', '--ergebnis', 'bilder', *etikett,
                       '--', 'blender', '-b', '--factory-startup', '--python-exit-code', '1', '--python', 'blender_sauber.py', '--python', skript, '--python', 'blender_sauber.py', '--', *worte('cuda' in umgebung)], 4000)
            return True
        except RuntimeError as e:
            if ram != '3' or not str(e).startswith('rk 76'):
                raise
    return True


def beilegen(ordner):
    """what every scene for Blender needs beside it: the light and the camera, the same for all"""
    for q in ('blender_licht.py', 'kamera.py'):
        shutil.copyfile(HIER / q, ordner / q)


def foto(szene, etikett, eilig=True):
    """a folder with netze.json and its meshes -> the folder with the pictures and fertig.json (also for a workpiece of the stock: werkstatt_werkstueck)"""
    shutil.copyfile(HIER / 'schaubild_szene.py', szene / 'schaubild_szene.py')
    beilegen(szene)
    if blender(szene, 'schaubild_szene.py', lambda karte: ['.', 'bilder', '256' if karte else '112'], etikett, eilig):
        return szene / 'bilder'
    aus = szene / 'bilder'
    r = _leise_hier([BLENDER, '-b', '--factory-startup', '--python', str(HIER / 'schaubild_szene.py'), '--', str(szene), str(aus), '96'], timeout=3600)
    if not (aus / 'fertig.json').is_file():
        raise RuntimeError('Blender: ' + ' '.join((r.stdout + r.stderr).split())[-500:])
    return aus


def form_ort(o):
    """where the shape of a job waits for its photo. (The number: what the shapes are made by has changed, an older one is not taken)"""
    return ABLAGE.zwischen('formen', o.name + ('-3' if o.name.startswith('druck-') else '-2'))


def _machen(a, sag):
    if a['mid'] == 'bestand':          # (a piece of the stock: it has its CAD file already)
        import werkstatt_werkstueck as WS
        sag('Foto machen')
        WS._render(a['datei'])
        return
    import werkstatt_zeit as Z
    o = a['ordner']
    sagt = {}
    if a['mid'] == 'druck':          # (a print: its name and its project, not the path of its file)
        import werkstatt_druckbild as DB
        m = DB.ordner(a['datei'])[0]
        sagt = dict(titel=m['titel'] or 'Druck', job=m['name'], projekt=m['projekt'] or 'Druck')
    etikett = [x for k, v in dict(dict(projekt=a['projekt'] or 'Werkstatt', job=a['datei'], mappe=a['mid'].rsplit('/', 1)[-1], quelle='vibefab', ruf='bild|%s|%s' % (a['mid'], a['datei'])), **sagt).items() for x in ('--etikett', '%s=%s' % (k, v))]
    work = ABLAGE.arbeit('schaubild')
    try:
        netz = work / 'netz'
        netz.mkdir()
        if a['mid'] != 'druck':
            Z.packe(netz, 'schaubild_netz.py')
        if a['mid'] == 'druck':          # (its shapes are in the print file: no job for the compute server)
            sag('Form lesen')
            import werkstatt_druckbild as DB
            DB.form(a['datei'], netz / 'aus')
        form = form_ort(o)
        if (form / 'form.json').is_file():          # (worked out already: the server was started anew before the photo was done)
            shutil.copytree(form, netz / 'aus')
        sag('Form rechnen')
        if not (netz / 'aus').is_dir():
            wie, start = Z.reise(netz, a['mid'], 'schaubild_netz.py', a['eilig'])
            with werkstatt_vorrang.mit(a.get('wer')):          # (whose it is may have changed since this began: _heben)
                _rk(netz, ['--umgebung', 'cam-py312', *wie, '--rang', '1' if a['eilig'] else '4', '--kerne', '1', '--zeit', '60', '--ergebnis', 'aus',
                   *etikett, '--etikett', 'zweck=Schaubild: Form', '--', *start, a['mid'], a['datei'], 'aus'], 4000)
            shutil.rmtree(form, ignore_errors=True)
            form.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(netz / 'aus', form)
            (form / 'form.json').write_text('{}', encoding='utf-8')
        sag('Foto machen')
        with werkstatt_vorrang.mit(a.get('wer')):
            aus = foto(netz / 'aus', [*etikett, '--etikett', 'zweck=Schaubild: Foto'], a['eilig'])
        f = json.loads((aus / 'fertig.json').read_text(encoding='utf-8'))
        for b in f['bilder']:          # (small ones for the lists)
            subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', "import sys;from PIL import Image;i=Image.open(sys.argv[1]);i.thumbnail((420,420));i.save(sys.argv[2],'JPEG',quality=84)",
                            str(aus / b), str(aus / ('klein_' + b))], timeout=60)
        o.parent.mkdir(parents=True, exist_ok=True)
        shutil.rmtree(o, ignore_errors=True)
        shutil.copytree(aus, o)
        import werkstatt_drei          # (its shape is at hand now and gone in a moment: kept small, to be turned with a finger)
        werkstatt_drei.aus(netz / 'aus', a['mid'], a['datei'])
        shutil.rmtree(form, ignore_errors=True)
        (o / 'job.json').write_text(json.dumps(dict(mappe=a['mid'], datei=a['datei'], t=round(time.time()))), encoding='utf-8')
        for alt in list(o.parent.glob('*/job.json')):          # (the photo of the state before is not shown any more)
            try:
                d = json.loads(alt.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if alt.parent != o and (d.get('mappe'), d.get('datei')) == (a['mid'], a['datei']):
                shutil.rmtree(alt.parent, ignore_errors=True)
        print('schaubild: %s %s fertig (%s)' % (a['mid'], a['datei'], f.get('karte')), flush=True)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _arbeiter():
    while True:
        with _lock:
            while not _warten:
                _lock.wait()
            k, a = next(iter(_warten.items()))
            _warten.pop(k)
            _jetzt[k] = dict(schritt='', a=a)
        try:
            with werkstatt_vorrang.mit(a.get('wer')):
                _machen(a, lambda s: _jetzt[k].update(schritt=s))
            _fehler.pop(k, None)
            RF.gemeldet('bild')
        except Spaeter as e:
            print('schaubild: %s %s später noch einmal: %s' % (a['mid'], a['datei'], str(e)[-160:]), flush=True)
            time.sleep(20)
            if a.get('eilig'):          # (the user waits for it; all others are found missing again by the watcher)
                with _lock:
                    _warten.setdefault(k, a)
                    _lock.notify()
        except Exception as e:
            _fehler[k] = (time.time(), str(e))
            RF.gemeldet('bild', str(e))
            print('schaubild: %s %s: %s' % (a['mid'], a['datei'], str(e)[:600]), flush=True)
        _jetzt.pop(k, None)


ZUGLEICH = 7          # (the Mac Studio takes photos too. As many as the compute server takes at a time: shapes on its processor, photos on its card and on the laptop's. With two, 400 jobs waited while seven of eight cores had nothing to do.
# What the user taps himself goes before them, one of them leaves its place at once: rk_dienst.py)


def _jobs(m):
    return [j['datei'] for j in m.get('jobs') or [] if JOB.fullmatch(str(j.get('datei') or '')) and not j.get('ausstehend') and not j.get('extern')]


def _alles():
    """everything there is a photo of, what the user sees next first: the order on the mill from its present job on, new prints, the orders that wait, the stock, then all that is over: of each order the finished piece first, then its jobs on the way there. Everything must be pre-rendered in Blender, and again whenever the object changes. The projects themselves have their own watcher (werkstatt_selbst: when their design rests)"""
    import werkstatt_bestand as B
    import werkstatt_druckbild as DB
    l = (F._leise('/api/status', 20, {}) or {}).get('lauf') or {}
    alle = sorted((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') and not str(m['id']).startswith('hand/')), key=lambda m: -F._datum(m.get('erstellt')))
    dran = next((m for m in alle if m['id'] == l.get('mappe')), None)
    if dran and l.get('status') in ('laeuft', 'gestartet', 'pause', 'fertig'):
        j = _jobs(dran)
        k = j.index(l['datei']) if l.get('datei') in j else 0
        yield from ((dran['id'], d) for d in j[k:] + j[:k])
    drucke = DB.alle()
    yield from (('druck', d) for d in drucke[:12])
    offen, vorbei = [m for m in alle if not (m.get('archiviert') or m.get('ort') == 'archiv')], [m for m in alle if m.get('archiviert') or m.get('ort') == 'archiv']
    for m in offen[:6]:
        j = _jobs(m)
        yield from ((m['id'], d) for d in j[-1:] + j[:-1])
    yield from (('bestand', x['id']) for x in B.liste() if x['art'] in ('werkstueck', 'opferstueck') and not x.get('entwurf') and x.get('cad') and not x.get('render'))
    rest = offen[6:] + vorbei
    yield from ((m['id'], _jobs(m)[-1]) for m in rest if _jobs(m))
    yield from (('druck', d) for d in drucke[12:])
    for m in rest:
        yield from ((m['id'], d) for d in _jobs(m)[:-1])
    yield from (('druck', d) for d in DB.nur_geschichte())          # (last of all: what is only in the print history)


def _dunkler():
    """[(folder, file)] of the pictures in an older light, in the order in which they are made anew: when nothing is missing any more"""
    for mid, datei in dict.fromkeys(_alles()):
        if mid == 'bestand':
            continue
        try:
            m, o = _ordner(mid, datei)
        except (LookupError, OSError):
            continue
        if _altes_licht(o) and o.name not in _warten and o.name not in _jetzt and time.time() - _fehler.get(o.name, (0,))[0] >= 86400 and (mid == 'druck' or not zu_alt(m, datei)):
            yield mid, datei


def _falsche():
    """[(folder, file)] of the photos that show the wrong shape (read from the paths in an older way): before everything that has none yet, a wrong picture is worse than none. The older light alone can wait (_dunkler)"""
    return [q for q in _dunkler() if q[0] == 'druck' and _ordner(*q)[1].name in _krumm] if _krumm else []


def _fehlt(mid, datei):
    """-> its key when it has no photo as it is now and none is being made"""
    if mid == 'bestand':
        k = 'bestand-' + datei
        return None if k in _warten or k in _jetzt or time.time() - _fehler.get(k, (0,))[0] < 86400 else k
    try:
        m, o = _ordner(mid, datei)
    except (LookupError, OSError):
        return None
    if (o / 'fertig.json').is_file() or o.name in _warten or o.name in _jetzt or time.time() - _fehler.get(o.name, (0,))[0] < 86400 or mid != 'druck' and zu_alt(m, datei):
        return None
    return o.name


def _naechstes():
    """orders the next photo that is missing, one at a time and only when there is room for it"""
    if RF.pause('bild'):
        return
    for mid, datei in _falsche():
        if bestellen(mid, datei, neues_licht=True) == 'wartet':
            return
    for mid, datei in _alles():
        k = _fehlt(mid, datei)
        if not k:
            continue
        if mid == 'bestand':
            with _lock:
                _warten[k] = dict(mid=mid, datei=datei, ordner=None, projekt='Bestand', eilig=False)
                _lock.notify()
            return
        if bestellen(mid, datei) == 'wartet':
            return
    for mid, datei in _dunkler():
        if bestellen(mid, datei, neues_licht=True) == 'wartet':
            return


_zahl = dict(t=0.0, da=0, offen=0)


def kommt():
    """what is still to be photographed, in the order in which it is ordered (werkstatt_warteschlange): what waits already first, then all that has no picture: [(folder, file)]"""
    out = [(a['mid'], a['datei']) for a in list(_warten.values())]
    da = set(out)
    if not RF.pause('bild'):
        for q in _falsche():
            if q not in da:
                out.append(q)
                da.add(q)
        for q in dict.fromkeys(_alles()):
            if q not in da and _fehlt(*q):
                out.append(q)
        out += [q for q in _dunkler() if q not in da]
    return out


def zahl():
    """{da, offen}: how many there are and how many are still to be made, for the page of the computers"""
    return dict(da=_zahl['da'], offen=_zahl['offen'])


def _zaehlen():
    da = offen = 0
    for mid, datei in set(_alles()):
        if mid == 'bestand':
            offen += 1
            continue
        try:
            m, o = _ordner(mid, datei)
            if (o / 'fertig.json').is_file() and not (o.name in _krumm and _altes_licht(o)):
                da += 1
            elif mid == 'druck' or not zu_alt(m, datei):
                offen += 1
        except (LookupError, OSError):
            pass
    _zahl.update(t=time.time(), da=da, offen=offen)


def _bahnbilder():
    """which prints have their shape from their paths alone: once after a start, a few seconds in all"""
    import werkstatt_druckbild as DB
    for mid, datei in dict.fromkeys(_alles()):
        if mid == 'druck':
            try:
                if DB.ohne_form(datei):
                    _krumm.add(_ordner(mid, datei)[1].name)
            except (LookupError, OSError, ValueError):
                pass


_bahn_t = 0.0


def _wachen():
    global _bahn_t
    while True:
        if time.time() - _bahn_t > 1800:
            _bahn_t = time.time()
            try:
                _bahnbilder()
            except Exception as e:
                print('schaubild bahnen:', type(e).__name__, str(e)[:200], flush=True)
        try:
            l = (F._hol('/api/status', 20) or {}).get('lauf') or {}
            if l.get('status') in ('laeuft', 'gestartet', 'pause') and l.get('mappe') and l.get('datei'):
                bestellen(l['mappe'], l['datei'])
        except (LookupError, ValueError, RuntimeError):
            pass
        try:          # (what the printer prints right now: the user looks at it, so it goes before everything that is made beforehand)
            import werkstatt_meldungen
            d = werkstatt_meldungen.drucker() or {}
            if d.get('z') in ('druckt', 'pause') and d.get('schau') and not d['schau'].get('foto'):
                bestellen('druck', d['schau']['datei'], eilig=True)
        except (LookupError, ValueError, RuntimeError, OSError, KeyError, TypeError):
            pass
        try:
            if len(_warten) + len(_jetzt) < ZUGLEICH:
                _naechstes()
            if time.time() - _zahl['t'] > 300:
                _zaehlen()
        except (LookupError, ValueError, RuntimeError, OSError):
            pass
        except Exception as e:
            print('schaubild waechter:', type(e).__name__, str(e)[:200], flush=True)
        time.sleep(8 if len(_warten) + len(_jetzt) < ZUGLEICH else 20)


def waechter():
    """started once with the server; without vibemill or its code there is nothing to draw"""
    if not (CAM / 'vibemill' / 'app' / 'bilder.py').is_file():
        print('schaubild: vibemills Code fehlt unter %s, keine Schaubilder' % CAM, flush=True)
        return

    def los():
        for i in range(ZUGLEICH):
            threading.Thread(target=_arbeiter, name='schaubild-%d' % i, daemon=True).start()
        threading.Thread(target=_wachen, name='schaubild-wacht', daemon=True).start()
    F.V.sobald_da(los)

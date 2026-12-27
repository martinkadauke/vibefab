"""vibeFab: where everything lies. This module knows every place; no other one makes up a path.

The NAS (VIBE_NAS) holds what the user handles by hand. One project, one folder, the same names in each:
  Projects/<Projekt>/druck         print files, beside each what the slicer said of it (.json); the parts' STL in druck/teile
                    /fraesen       mill jobs, <job>-v<N>: vibemill puts them there when a plan is handed in
                    /platinen      boards, <brett>-v<N>            /bilder   renders, one folder per run
                    /filme         time lapses                     /unterlagen   drawings, guides
  3DPrint/vibefab/<Druck>          a print of the archive that was cut anew and belongs to no project
  3DPrint/zeitraffer               the prints' short films, by year and month as in history/
  Projects/_vibefab-bestand        the workpieces of the stock as CAD
  not ours, never moved: CNC/ and Projects/_vibemill-postfach (vibemill), 3DPrint/history (the print archive: werkstatt_aufnahme writes it)

The server (BOARD_WORK_DATA) holds what the program remembers:
  projects/                        Own Everything's store: the database and, per purpose, a folder for each project
  projects/vibefab/<id>/           all that vibeFab itself keeps of one project: plan, konzept, einkauf, bewegung, stufen, wege, entwuerfe, anhang (.json), cam/, renders/, uebergaben/
  werkstatt/                       the workshop: stock, machines, archive, notices
  pcb/ kontext/ kontext-aus/       in each one folder per project. The sealed box (kiste.py) gets exactly these three and nothing else, so they stay by themselves
  zwischen/<zweck>/                may be thrown away at any moment; aufraeumen() does it by age
  sicherung/                       a whole copy of the database, made every night (sichern)
  umzug/                           what umziehen() did, for the way back (zurueck)

A project's folder on the NAS gets its name once, with the first file, and keeps it. Before, it was worked out from the project's name each time: a renamed project lost its print files, and two projects of one name shared a folder.

  python3 werkstatt_ablage.py stand | probe | umziehen | zurueck <protokoll> | aufraeumen | sichern"""
import contextlib
import fcntl
import hashlib
import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path
from urllib.parse import quote

WERK = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk'))
NAS = Path(os.environ.get('VIBE_NAS', '/mnt/documents'))
EIGEN, UMZUG, SICHERUNG = WERK / 'projects' / 'vibefab', WERK / 'umzug', WERK / 'sicherung'
NAMEN = EIGEN / 'ordner.json'          # {projekte: {id: folder on the NAS}, frueher: [folders of deleted projects]}
PID = re.compile(r'[0-9a-f]{20}')
BEISPIEL = 'folding-board'          # (Own Everything's example project: the one id that is a word)
UM = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss'})
# where the same things lay before; read there as long as umziehen() has not moved them
ALT = {'plan.json': 'plan/{}.json', 'konzept.json': 'konzept/{}.json', 'einkauf.json': 'einkauf/{}.json', 'bewegung.json': 'bewegung/{}.json', 'stufen.json': 'stufen/{}.json',
       'wege.json': 'wege/{}.json', 'entwuerfe.json': 'slicer/entwurf/{}.json', 'anhang.json': 'kontext/.marken/{}.json', 'cam': 'cam/{}', 'renders': 'renders/{}'}
ALT_NAS = {'druck': 'drucken', 'platinen': 'platinen', 'bilder': 'renders'}          # (below Projects/<Projekt>/vibe-engineer)
ALT_WERK = (('wege/_ansehen.json', 'werkstatt/ansehen.json', ''), ('harz/vorlage.gcode.3mf', 'werkstatt/harz-vorlage.gcode.3mf', ''),          # (the third: what may lie in a cache. Anything else stays where it is)
            ('harz', 'zwischen/reste/harz', r'probe|vorschau_test\.png'), ('editor', 'zwischen/editor', r'[0-9a-f]{20}|tmp\w+'), ('slicer', 'zwischen/schichten', r'[0-9a-f]{20}|archiv-[0-9a-f]{12}'),
            ('werkstatt/bilder', 'zwischen/bilder', r'[0-9a-f]{24}\.jpg'), ('werkstatt/archiv/bilder', 'zwischen/archiv-bilder', r'[0-9a-f]{20}(?:\.[kf])?\.(?:webp|tmp)'),
            ('werkstatt/archiv/netze', 'zwischen/archiv-netze', r'[0-9a-f]{20}(?:-stl)?|\.neu-\w+|legen-\w+'), ('werkstatt/x2d_geholt', 'zwischen/vom-drucker', r'.+'))
EIGENS = ('vorlage.gcode.3mf', 'entwurf')          # (in those folders, but moved by a line of their own)
ARBEIT = re.compile(r'(?:slicer|x2d|schaubild|werkstueck|fraesplan)-[a-z0-9_]{8}')
KISTE, KISTE_ORT = ('pcb', 'kontext', 'kontext-aus'), Path(os.environ.get('VIBE_KISTE') or WERK)
OBEN = ('workspaces', 'reviews', 'guides', 'previews', 'chats', 'renders', 'supplier-document-checks')          # (Own Everything's folders per project, below projects/)
TAGE = {'anleitungen': 30, 'arbeit': .25, 'formen': 14, 'editor': 60, 'schichten': 60, 'bilder': 90, 'zeitachsen': 400, 'vom-drucker': 30, 'reste': 60}          # how long after its last change a thing in zwischen/ stays
_lock = threading.RLock()
_merk = {'t': None, 'd': None}
_offen = []          # (the lock's file: open as long as the server lives)


# ---------------------------------------------------------------- the server
def projekt(pid, *teile):
    """what vibeFab keeps of one project: projekt(pid, 'plan.json'), projekt(pid, 'cam', 'x.json')"""
    if not PID.fullmatch(str(pid)) and pid != BEISPIEL:
        raise ValueError('Projekt unbekannt.')
    neu = EIGEN / pid
    if teile and teile[0] in ALT and not (neu / teile[0]).exists():
        alt = WERK / ALT[teile[0]].format(pid)
        if alt.exists():
            return alt.joinpath(*teile[1:])
    return neu.joinpath(*teile)


def bildcode():
    """the code that reads paths and reckons what they take away, for vibeFab's own pictures: its own copy (v10/vm, HERKUNFT.md), so that they do not depend on which vibemill runs on the server today"""
    hier = Path(__file__).resolve().parents[1] / 'vm'
    return hier if (hier / 'vibemill' / 'app' / 'bilder.py').is_file() else Path(os.environ.get('VIBEMILL_CODE', '/vibemill'))


def fraescode():
    """the program that plans, checks and runs a job at the mill: ours (v10/vm), the same for all three. VIBEMILL_CODE names another one, for a comparison"""
    return Path(os.environ.get('VIBEMILL_CODE') or bildcode())


def stamm(*teile):
    """the owner's bits, clamps, boards and rules: a folder with daten/ and regeln/ beside the program. The example that ships with the program is used only where there is none"""
    l = [Path(p) for p in (os.environ.get('VIBE_STAMM'), '/vibemill') if p] + [WERK.parent / 'fraesdienst' / 'stamm', bildcode()]          # (the third: what the settings page makes, werkstatt_einstellungen.fraese_an)
    return next((o for o in l if (o / 'daten' / 'fraeser.toml').is_file()), l[-1]).joinpath(*teile)


def rechencode(ziel, nur=None):
    """the computing code as a folder of its own, with the owner's bits, boards and clamps in it, never those of the example: a job on the compute server sees nothing but this folder. nur: only these parts of the program"""
    for u in nur or ['vibemill']:
        if nur:
            (ziel / u).mkdir(parents=True, exist_ok=True)
            for f in sorted((bildcode() / u).glob('*.py')):
                shutil.copyfile(f, ziel / u / f.name)
        else:
            shutil.copytree(bildcode() / u, ziel / u, ignore=shutil.ignore_patterns('__pycache__', 'static', '*.pyc'))
    (ziel / 'daten').mkdir(parents=True, exist_ok=True)
    for q in (bildcode(), stamm()):          # (what the owner has no list of his own for comes from the program)
        for f in sorted((q / 'daten').glob('*.*')):
            if f.suffix in ('.toml', '.json') and f.is_file():
                shutil.copyfile(f, ziel / 'daten' / f.name)


os.environ.setdefault('VIBEMILL_STAMM', str(stamm()))          # (whoever starts that program from here reads the same lists)


def kiste(*teile):
    """the three folders the sealed box sees (kiste_start.py): kiste('pcb', project). They lie by themselves, so that the way to them leads past nothing else"""
    return KISTE_ORT.joinpath(*teile)


def werkstatt(*teile):
    return WERK.joinpath('werkstatt', *teile)


def zwischen(zweck, *teile):
    """a place for what can be made again. Whoever puts something there must do without it tomorrow"""
    return WERK.joinpath('zwischen', zweck, *teile)


def _marke():
    """the mark by which backup programs know a folder of throw-away things (bford.info/cachedir): Kopia leaves it out"""
    f = zwischen('CACHEDIR.TAG')
    if not f.is_file():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text('Signature: 8a477f597d28d172789f06886806bc55\n# vibeFab: Zwischenablage, darf jederzeit weg.\n', encoding='utf-8')


def arbeit(zweck=''):
    """a new empty folder for one run of something. Who takes it removes it; what a restart leaves lying goes with aufraeumen(). Without a word: the place itself, for tempfile's own.
    (Not /tmp: that is the fixed image all containers share)"""
    o = zwischen('arbeit')
    o.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=zweck + '-', dir=o)) if zweck else o


def leer():
    """where a program is started that is to find nothing around it (Claude's command line)"""
    o = zwischen('leer')
    o.mkdir(parents=True, exist_ok=True)
    return o


# ---------------------------------------------------------------- the NAS: one project, one folder
def nas_da():
    """is the share mounted? (Without the mount it is an empty folder of the container: what is written there is lost.) A folder that is mounted and still empty gets its first room"""
    if (NAS / 'Projects').is_dir():
        return True
    if not (os.path.ismount(NAS) or os.environ.get('VIBE_NAS_ANLEGEN') == '1') or any(NAS.iterdir() if NAS.is_dir() else ()):          # (a share that sleeps, or somebody else's things)
        return False
    try:
        (NAS / 'Projects').mkdir(parents=True)
        return True
    except OSError:
        return False


def sauber(text, hoch=40, sonst='Projekt'):
    """a name for a folder, in the same style as the existing ones: letters, digits, - and _, umlauts written out, at most 40 characters, cut between two words"""
    t = unicodedata.normalize('NFKD', str(text or '').translate(UM)).encode('ascii', 'ignore').decode()
    t = re.sub(r'[^A-Za-z0-9-]+', '_', t).strip('_-')
    if len(t) > hoch:
        k = re.match(r'(.{%d,%d})[_-]' % (hoch // 2, hoch), t)
        t = (k[1] if k else t[:hoch]).strip('_-')
    return t or sonst


def _frueher(name):
    """the folder's name as it was made in the earlier scheme (umlauts kept): the folders that already exist are called so"""
    return re.sub(r'[^A-Za-z0-9ÄÖÜäöüß_-]+', '_', str(name or '')).strip('_')[:40] or 'Vibe_Engineer'


def teil(name):
    """a part's folder below uebergaben/: one for "Fußplatte", as the project has it, and "Fussplatte", as vibemill does (werkstatt_vibemill.klar, which cuts at 40)"""
    return re.sub(r'[^A-Za-z0-9_-]+', '_', str(name or '').translate(UM)).strip('_')[:40].strip('_') or 'Teil'


def _gleichnamig(text):
    """a name as a key: 'Garden Street Birdhouse', 'Garden_Street_Birdhouse' and 'garden-street-birdhouse' are one"""
    return re.sub(r'[^a-z0-9]+', '', unicodedata.normalize('NFKD', str(text or '').translate(UM)).encode('ascii', 'ignore').decode().lower())


def _namen():
    try:
        t = NAMEN.stat().st_mtime_ns
    except OSError:
        return dict(projekte={}, frueher=[])
    with _lock:
        if _merk['t'] != t:
            try:
                d = json.loads(NAMEN.read_text(encoding='utf-8'))
            except (OSError, ValueError) as e:          # (never seen: it is written whole or not at all. The names can be worked out again)
                print('ablage: %s: %s' % (NAMEN, e), flush=True)
                d = {}
            _merk.update(t=t, d=dict(projekte=d.get('projekte') or {}, frueher=d.get('frueher') or []))
        return _merk['d']


@contextlib.contextmanager
def _namen_aendern():
    """one writer at a time, also between processes (the agent runs in one of its own)"""
    EIGEN.mkdir(parents=True, exist_ok=True)
    with _lock, open(EIGEN / '.ordner.lock', 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        _merk['t'] = None
        d = json.loads(json.dumps(_namen()))
        yield d
        _schreibe(NAMEN, d)
        _merk['t'] = None


def _schreibe(datei, d):
    tmp = datei.with_name('%s.%x.tmp' % (datei.name, threading.get_ident()))
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, datei)


def _frage(db, sql, *a):
    if db is not None:
        return [tuple(r) for r in db.execute(sql, a)]
    with contextlib.closing(sqlite3.connect('file:%s?mode=ro' % quote(str(WERK / 'projects' / 'index.sqlite')), uri=True, timeout=10)) as d:
        return d.execute(sql, a).fetchall()


def _vorschlag(pid, name, d):
    """the first name nobody else has: Lampe, Lampe_2, Lampe_3"""
    vergeben = {n.casefold() for p, n in d['projekte'].items() if p != pid} | {n.casefold() for n in d['frueher']}
    n, k = sauber(name), 1
    while n.casefold() in vergeben:
        k += 1
        n = '%s_%d' % (sauber(name, 37), k)
    return n


def ordnername(pid, db=None):
    """the name of the folder for this project. Asks nothing of the NAS (its disks may sleep); before the first file it is the name it would get"""
    pid, d = str(pid), _namen()
    if pid in d['projekte']:
        return d['projekte'][pid]
    z = _frage(db, 'SELECT name FROM project WHERE id=?', pid)
    if z and not (UMZUG / 'nas-fertig').is_file():          # (umziehen() has not been to the NAS yet: a folder that is there is called as before)
        alt = _frueher(z[0][0])
        if alt not in d['projekte'].values() and (NAS / 'Projects' / alt / 'vibe-engineer').is_dir():
            return alt
    return _vorschlag(pid, z[0][0] if z else pid, d)


def projektordner(pid, db=None, anlegen=False):
    """the folder of this project on the NAS. anlegen: something is put there now, and with that its name is settled. (A look settles nothing: the title of a new project may still change, and a name may for a moment belong to a folder that has long been there)"""
    pid = str(pid)
    if anlegen and not nas_da():
        raise OSError('Die Ablage ist gerade nicht da.')
    if anlegen and pid not in _namen()['projekte']:
        with _namen_aendern() as d:
            d['projekte'].setdefault(pid, ordnername(pid, db))          # (asked under the lock: another process may be about to take the same name)
    o = NAS / 'Projects' / ordnername(pid, db)
    if anlegen:
        o.mkdir(exist_ok=True)
    return o


def _fach(pid, fach, db, anlegen):
    o = projektordner(pid, db, anlegen)
    if fach in ALT_NAS and not (o / fach).exists() and (o / 'vibe-engineer' / ALT_NAS[fach]).is_dir():
        return o / 'vibe-engineer' / ALT_NAS[fach]
    if anlegen:
        (o / fach).mkdir(exist_ok=True)
    return o / fach


def druck(pid, db=None, anlegen=False):
    return _fach(pid, 'druck', db, anlegen)


def fraesen(pid, db=None, anlegen=False):
    return _fach(pid, 'fraesen', db, anlegen)


def platinen(pid, db=None, anlegen=False):
    return _fach(pid, 'platinen', db, anlegen)


def bilder(pid, db=None, anlegen=False):
    return _fach(pid, 'bilder', db, anlegen)


def unterlagen(pid, db=None, anlegen=False):
    return _fach(pid, 'unterlagen', db, anlegen)


def filme(wer, db=None, anlegen=False):
    """for the films of a project: wer is its id, or a name as vibemill or the print archive have it: most of what is milled was never a project here"""
    if PID.fullmatch(str(wer)):
        return _fach(wer, 'filme', db, anlegen)
    pid = '' if str(wer).startswith('druck:') else wem(wer, db)
    if pid:
        return _fach(pid, 'filme', db, anlegen)
    if anlegen and not nas_da():
        raise OSError('Die Ablage ist gerade nicht da.')
    if str(wer).startswith('druck:'):          # (out of Bambu Studio: it has no folder below Projects/. By the name in its file, that one stays)
        import werkstatt_bambu
        o = NAS / '3DPrint' / 'vibefab' / '_filme' / sauber(werkstatt_bambu.finde(wer)['titel'])
    else:
        o = NAS / 'Projects' / zu_name(wer) / 'filme'
    if anlegen:
        o.mkdir(parents=True, exist_ok=True)
    return o


def zu_name(name):
    """the folder below Projects/ that a name means: the one that is called so (umlauts, spaces, capitals do not count), else a new one"""
    k = _gleichnamig(name)
    try:
        da = [f.name for f in os.scandir(NAS / 'Projects') if not f.name.startswith(('.', '_')) and f.is_dir()]
    except OSError:
        da = []
    return next((n for n in sorted(da) if n == name), None) or next((n for n in sorted(da) if k and _gleichnamig(n) == k), None) or sauber(name)


_systeme = dict(t=0, d={})


def systeme():
    """{system: [its devices]}: projects that together form one thing, where a system is the umbrella and its devices belong to it. werkstatt/systeme.json"""
    if time.time() - _systeme['t'] > 20:
        try:
            d = json.loads(werkstatt('systeme.json').read_text(encoding='utf-8'))
            d = {str(s): [str(g) for g in l if (NAS / 'Projects' / str(g)).is_dir()] for s, l in d.items() if (NAS / 'Projects' / str(s)).is_dir()}
        except (OSError, ValueError, AttributeError, TypeError):
            d = {}
        _systeme.update(t=time.time(), d={s: l for s, l in d.items() if l})
    return _systeme['d']


def geraet(ordner, weg=''):
    """whose is a file in a project's folder? In the folder of a system lie the things of its devices, in folders that begin with the device's name ('druck/intercom-v4.0/…'): those are the device's"""
    teile = [t.casefold() for t in str(weg).split('/')]
    return next((g for g in systeme().get(ordner) or [] if any(re.match(re.escape(g.casefold()) + r'(?![a-zäöüß])', t) for t in teile)), ordner)


def system(ordner):
    """the system a device belongs to, or ''"""
    return next((s for s, l in systeme().items() if ordner in l), '')


def zu_mappe(mid, name=''):
    """the same for a folder of the mill ('_bereit/Relief_Base'): vibemill notes in it where its plan came from. The photo corner (hand/) may hold personal pictures: never touched"""
    if str(mid).startswith('hand/') or '..' in str(mid).split('/'):
        raise LookupError('Diese Mappe bleibt, wo sie ist.')
    try:
        aus = re.search(r'/Projects/([^/]+)/(.*)', str(json.loads((NAS / 'CNC' / str(mid) / 'auftrag.json').read_text(encoding='utf-8')).get('anleitung_quelle') or '').replace('\\', '/'))
    except (OSError, ValueError, AttributeError):
        aus = None
    return geraet(aus[1], aus[2]) if aus and (NAS / 'Projects' / aus[1]).is_dir() else zu_name(name or str(mid).rsplit('/', 1)[-1])


def druck_ohne_projekt(name):
    return NAS / '3DPrint' / 'vibefab' / sauber(name, sonst='Druck')


def druckfilme():
    return NAS / '3DPrint' / 'zeitraffer'


def werkstuecke():
    return NAS / 'Projects' / '_vibefab-bestand' / 'Werkstuecke'


def postfach():
    """(vibemill's) the seam to the sessions that keep its files"""
    return NAS / 'Projects' / '_vibemill-postfach'


def uebergaben(pid, db=None):
    """the uebergabe.json of every part that went to vibemill; those still on the NAS first, so that a newer one counts"""
    alt = [] if (UMZUG / 'nas-fertig').is_file() else sorted((projektordner(pid, db) / 'vibe-engineer' / 'fraesen').glob('*/uebergabe.json'))
    return alt + sorted(projekt(pid, 'uebergaben').glob('*/uebergabe.json'))


def wem(name, db=None):
    """whose folder is that -> the project's id or ''. The project's own name will do as well: the printer's queue carries now the one, now the other"""
    d, k = _namen()['projekte'], _gleichnamig(name)
    pid = next((p for p, n in d.items() if n == name), '')
    if pid or not k:
        return pid
    return next((p for p, n in _frage(db, 'SELECT id, name FROM project ORDER BY archived IS NOT NULL, created DESC') if PID.fullmatch(p) and k in (_gleichnamig(n), _gleichnamig(d.get(p)))), '')


def anzeige(pfad):
    """a path on the NAS the way it appears in the file explorer: Projects/Lampe/druck"""
    try:
        return Path(pfad).relative_to(NAS).as_posix()
    except ValueError:
        return str(pfad)


def ist_platte(weg):
    """is this (a path below the NAS) a print file in a project's own folder, with the slicer's word beside it?"""
    return bool(re.fullmatch(r'Projects/[^/]+/(?:druck|vibe-engineer/drucken)/[^/]+', str(weg)))


# ---------------------------------------------------------------- a project is deleted
def geloescht(pid):
    """projects.delete() has taken its rows: now everything else that belonged only to it. Its folder on the NAS stays (print files, jobs and films are the owner's); its name is kept back, or a new project of the same name would take the old one's plates for its own"""
    if not PID.fullmatch(str(pid)):
        return
    wege = [EIGEN / pid, zwischen('editor', pid), zwischen('schichten', pid), WERK / 'editor' / pid, WERK / 'slicer' / pid, *(KISTE_ORT / o / pid for o in KISTE), *(WERK / 'projects' / o / pid for o in OBEN),
            *(WERK / a.format(pid) for a in ALT.values())]
    for o in ('.claude/projects', '.cache/claude-cli-nodejs'):          # (the agent's conversations and its logs: Claude's command line files them under the folder it was started in)
        with contextlib.suppress(OSError):
            wege += [f for f in (Path(os.environ.get('HOME') or '/nirgends') / o).iterdir() if pid in f.name]
    for w in wege:
        _weg(w)
    with contextlib.suppress(OSError):
        if pid in _namen()['projekte']:
            with _namen_aendern() as d:
                n = d['projekte'].pop(pid, None)
                if n and n not in d['frueher'] and (NAS / 'Projects' / n).is_dir():
                    d['frueher'].append(n)


def _weg(p):
    try:
        shutil.rmtree(p) if p.is_dir() and not p.is_symlink() else p.unlink(missing_ok=True)
    except FileNotFoundError:
        pass
    except OSError as e:
        print('ablage: %s bleibt liegen: %s' % (p, e), flush=True)


# ---------------------------------------------------------------- tidying up
def _juengste(p):
    """the last change of a thing, whatever lies deepest"""
    t = p.lstat().st_mtime
    for w, _, dateien in os.walk(p) if p.is_dir() and not p.is_symlink() else ():
        for n in ['', *dateien]:
            with contextlib.suppress(OSError):
                t = max(t, os.lstat(os.path.join(w, n)).st_mtime)
    return t


TMP, TMP_TAGE = Path('/tmp'), 2


def _reste():
    """what lies in the container's own /tmp. The app works elsewhere (arbeit()), but trials and other programs leave things there, and it is a folder on the server's disk that a new container does not empty.
    Only there: on anybody's own computer /tmp is not ours. A socket is somebody's door, however old: it stays, and so does the folder it lies in"""
    if not os.environ.get('VIBE_SERVER_MODE') or not os.path.ismount(TMP):
        return []
    tuer = lambda x: x.is_socket() or not x.is_symlink() and x.is_dir() and any(q.is_socket() for q in x.rglob('*'))
    out = []
    for x in TMP.iterdir():
        with contextlib.suppress(OSError):
            if x.name != 'CACHEDIR.TAG' and not tuer(x):
                out.append(x)
    return out


def aufraeumen(jetzt=None):
    """throws away what in zwischen/ was not touched for its time, and nothing anywhere else but the server's own old marks -> (things, bytes)"""
    jetzt, n, b = jetzt or time.time(), 0, 0
    for zweck, tage in TAGE.items():
        o = zwischen(zweck)
        for f in list(o.iterdir()) if o.is_dir() else []:
            stuecke = [f] if zweck not in ('editor', 'schichten') or not f.is_dir() else [*f.iterdir()]          # (these two: file by file, they lie in a folder per project)
            for x in stuecke:
                with contextlib.suppress(OSError):
                    if jetzt - _juengste(x) > tage * 86400:
                        n, b = n + 1, b + _inhalt(x)[1]
                        _weg(x)
            with contextlib.suppress(OSError):
                if zweck in ('editor', 'schichten') and f.is_dir():
                    f.rmdir()          # (only an empty one goes)
    for x in _reste():
        with contextlib.suppress(OSError):
            if time.time() - _juengste(x) > TMP_TAGE * 86400:          # (by the real clock, whatever a trial says)
                n, b = n + 1, b + _inhalt(x)[1]
                _weg(x)
    for f in (WERK / 'procs').glob('closing-*.json'):          # (a small file per start: Own Everything keeps them while a process of the same number lives, and in a container one always does)
        with contextlib.suppress(OSError):
            if jetzt - f.stat().st_mtime > 2 * 86400:
                f.unlink()
    return n, b


# ---------------------------------------------------------------- the nightly copy
def sichern():
    """a whole copy of the database, made by SQLite itself while it is in use, beside the data: the server's own backup (Kopia, every half hour) takes it along with the rest. One that is not
    sound never takes the place of a good one"""
    SICHERUNG.mkdir(parents=True, exist_ok=True)
    neu, ziel = SICHERUNG / 'index.neu', SICHERUNG / 'index.sqlite'
    neu.unlink(missing_ok=True)
    try:
        with contextlib.closing(sqlite3.connect('file:%s?mode=ro' % quote(str(WERK / 'projects' / 'index.sqlite')), uri=True, timeout=30)) as von, contextlib.closing(sqlite3.connect(str(neu))) as nach:
            von.backup(nach)
            gut = nach.execute('PRAGMA integrity_check').fetchone()[0]
            if gut != 'ok':
                raise RuntimeError('Die Kopie der Datenbank ist nicht in Ordnung: %s' % str(gut)[:200])
        os.chmod(neu, 0o600)
        if ziel.is_file():
            os.replace(ziel, SICHERUNG / 'index.vorher.sqlite')
        os.replace(neu, ziel)
    finally:
        neu.unlink(missing_ok=True)
    return ziel


def _nachts():
    """the copy once a night, at half past three (the server's own appdata backup has started at midnight and is through by then), or right away when the last one is older than a day"""
    nochmal = 0
    while True:
        try:
            alt = time.time() - (SICHERUNG / 'index.sqlite').stat().st_mtime
        except OSError:
            alt = 9e9
        l = time.localtime()
        if time.time() > nochmal and (alt > 26 * 3600 or (alt > 12 * 3600 and (l.tm_hour, l.tm_min // 15) == (3, 2))):
            nochmal = time.time() + 6 * 3600
            try:
                sichern()
                print('ablage: Datenbank gesichert', flush=True)
            except Exception as e:
                print('ablage: Sicherung ging nicht: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
            try:
                n, b = aufraeumen()
                if n:
                    print('ablage: aufgeräumt: %d, %.1f MB' % (n, b / 1e6), flush=True)
            except Exception as e:
                print('ablage: Aufräumen ging nicht: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
        time.sleep(600)


def beim_start():
    """(serve.py, before anything else is started) what still lies in the old places moves; then the nightly copy. Never keeps the server from starting: what could not move is read where it lies"""
    try:
        e = umziehen(probe=False)          # (from here on this process holds the lock)
        if e['getan'] or e['zweifel'] or e['hinweise']:
            print(bericht(e), flush=True)
    except Exception as e:
        print('ablage: Umzug ging nicht: %s: %s' % (type(e).__name__, str(e)[:400]), flush=True)
    try:
        _marke()
    except OSError as e:
        print('ablage: %s' % e, flush=True)
    threading.Thread(target=_nachts, name='ablage', daemon=True).start()


# ---------------------------------------------------------------- the move to the new locations
# (when nothing lies in the old places any more, everything from here on and ALT, ALT_NAS, ALT_WERK, ARBEIT can go)
class Zweifel(RuntimeError):
    """something is not as it should be: this part stays where it is"""


def _inhalt(p):
    """(files, bytes)"""
    if p.is_symlink() or not p.is_dir():
        return 1, p.lstat().st_size
    n = b = 0
    for w, _, dateien in os.walk(p):
        for f in dateien:
            n, b = n + 1, b + os.lstat(os.path.join(w, f)).st_size
    return n, b


def _summe(p):
    h = hashlib.sha256()
    with open(p, 'rb') as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.digest()


def _gleich(a, b):
    """the same names with the same bytes?"""
    if a.is_dir() != b.is_dir():
        return False
    if a.is_dir():
        x, y = sorted(f.name for f in a.iterdir()), sorted(f.name for f in b.iterdir())
        return x == y and all(_gleich(a / n, b / n) for n in x)
    return a.stat().st_size == b.stat().st_size and _summe(a) == _summe(b)


def _plane(von, nach, schritte, zweifel):
    """what it takes for `von` to lie at `nach`: one move, or, where something lies there already, one for each thing in it. Two different things of one name are a doubt"""
    if not os.path.lexists(nach):
        schritte.append(('hin', von, nach))
    elif von.is_dir() and nach.is_dir():
        for f in sorted(von.iterdir()):
            _plane(f, nach / f.name, schritte, zweifel)
        schritte.append(('leer', von, None))
    elif von.is_file() and nach.is_file() and _gleich(von, nach):
        schritte.append(('doppelt', von, nach))
    else:
        zweifel.append('%s liegt schon am neuen Ort und ist anders als %s' % (nach, von))


class _Protokoll:
    """every step is written down before it is done: with this file the way back is known, also after a power cut in the middle"""

    def __init__(self):
        UMZUG.mkdir(parents=True, exist_ok=True)
        n = time.strftime('%Y%m%d-%H%M%S')
        while (UMZUG / (n + '.jsonl')).exists():
            n += 'a'
        self.datei, self.ablage, self.n = UMZUG / (n + '.jsonl'), UMZUG / n, 0

    def sag(self, **k):
        with open(self.datei, 'a', encoding='utf-8') as f:
            f.write(json.dumps(k, ensure_ascii=False) + '\n')
            f.flush()
            os.fsync(f.fileno())

    def merke(self, datei):
        """a file whose words are changed: as it was"""
        self.ablage.mkdir(exist_ok=True)
        self.n += 1
        ziel = self.ablage / ('%03d-%s' % (self.n, datei.name))
        shutil.copy2(datei, ziel)
        return str(ziel)


def _kopiere(von, nach):
    """to another drive: whole, compared, and only then under its name"""
    teil = nach.with_name(nach.name + '.teil')
    _weg(teil)
    nach.parent.mkdir(parents=True, exist_ok=True)
    if von.is_dir():
        shutil.copytree(von, teil)
    else:
        shutil.copy2(von, teil)
    if not _gleich(von, teil):
        _weg(teil)
        raise Zweifel('%s kam nicht heil an' % nach)
    os.rename(teil, nach)


def _vereine(p, von, nach):
    """one part's hand-overs to vibemill, kept in two folders ("Fußplatte" when it was sent, "Fussplatte" when it was computed): one again, the newest word counts"""
    alle = sorted((f for f in [*(o / 'uebergabe.json' for o in von), nach / 'uebergabe.json'] if f.is_file()), key=lambda f: f.stat().st_mtime)
    stl = sorted((f for f in [*(o / 'teil.stl' for o in von), nach / 'teil.stl'] if f.is_file()), key=lambda f: f.stat().st_mtime)[-1:]
    p.sag(was='vereint', nach=str(nach), vorher=[[str(f), p.merke(f)] for o in [*von, nach] if o.is_dir() for f in sorted(o.iterdir()) if f.is_file()])
    d = {}
    for f in alle:
        d.update(json.loads(f.read_text(encoding='utf-8')))
    nach.mkdir(parents=True, exist_ok=True)
    if stl and stl[0].parent != nach:
        shutil.copy2(stl[0], nach / 'teil.stl')
    _schreibe(nach / 'uebergabe.json', d)
    for o in von:
        _weg(o)


def _da_oben(p):
    """the nearest folder above that exists"""
    while not p.exists():
        p = p.parent
    return p


def _tu(p, was, von, nach):
    if was == 'vereint':
        return _vereine(p, von, nach)
    if was == 'leer':
        p.sag(was=was, von=str(von))
        with contextlib.suppress(OSError):          # (something new in it: it stays, and is looked at the next time)
            von.rmdir()
        return
    n, b = _inhalt(von)
    if was == 'hin' and von.stat().st_dev != _da_oben(nach).stat().st_dev:
        was = 'kopie'
    p.sag(was=was, von=str(von), nach=str(nach), n=n, bytes=b)
    if was != 'doppelt' and os.path.lexists(nach):          # (a rename would silently take its place)
        raise Zweifel('%s ist inzwischen da' % nach)
    if was == 'hin':
        nach.parent.mkdir(parents=True, exist_ok=True)
        os.rename(von, nach)
    elif was == 'kopie':
        _kopiere(von, nach)
        _weg(von)
    elif _gleich(von, nach):
        von.unlink()
    if _inhalt(nach) != (n, b) or os.path.lexists(von):
        raise Zweifel('%s liegt nicht richtig am neuen Ort (%s)' % (von, nach))


def _sperre():
    """the server holds it as long as it lives, seen from any container; who moves things needs it -> the open file or None"""
    f = open(WERK / '.ablage.lock', 'w')
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


def _wer_laeuft():
    """who may be writing right now: another server on this data, an agent at work. This process itself does not count"""
    if not _offen:
        f = _sperre()
        if not f:
            return 'Der Server läuft: Er zieht beim nächsten Start selbst um'
        _offen.append(f)
    for p in Path('/proc').glob('[0-9]*'):
        try:
            a = (p / 'cmdline').read_bytes().split(b'\0')
        except OSError:
            continue
        if int(p.name) == os.getpid() or b'python' not in os.path.basename(a[0]):
            continue
        skript = next((os.path.basename(x).decode('utf-8', 'replace') for x in a[1:] if x.endswith(b'.py')), '')
        if skript in ('serve.py', 'project_chat.py', 'brief_editor.py', 'werkstatt_ablage.py'):
            try:
                werk = next((x[16:].decode() for x in (p / 'environ').read_bytes().split(b'\0') if x.startswith(b'BOARD_WORK_DATA=')), '/data/werk')
            except OSError:
                werk = str(WERK)
            if os.path.realpath(werk) == os.path.realpath(WERK):
                return {'serve.py': 'Der Server läuft: Er zieht beim nächsten Start selbst um', 'werkstatt_ablage.py': 'Es läuft schon ein Umzug'}.get(skript, 'Gerade arbeitet ein Agent')
    return ''


def _alte(muster):
    """[(project, path)] of all that lies in an old place, 'plan/{}.json' or 'cam/{}'"""
    ort = WERK / muster
    vor, nach = ort.name.split('{}')
    da = [(f.name[len(vor):len(f.name) - len(nach)], f) for f in sorted(ort.parent.iterdir()) if f.name.startswith(vor) and f.name.endswith(nach)] if ort.parent.is_dir() else []
    return [(p, f) for p, f in da if PID.fullmatch(p)]


def _plan(nas):
    """([{name, schritte, zweifel, ...}], hints): each part stands for itself, a doubt in one leaves the others alone. Only reads"""
    projekte = {p: n for p, n in _frage(None, 'SELECT id, name FROM project ORDER BY created') if PID.fullmatch(p)}
    if not projekte:          # (an empty database, or a wrong one: then everything would look like the remains of deleted projects)
        if any(_alte(m) for m in ALT.values()):
            raise Zweifel('In der Datenbank steht kein Projekt')
        return [], []
    teile, hinweise = [], []

    def dazu(name, wege, schritte=(), **k):
        s, z = list(schritte), []
        for von, nach in wege:
            if os.path.lexists(von):
                _plane(von, nach, s, z)
        if s or z:
            teile.append(dict(k, name=name, schritte=s, zweifel=z))
    # what vibeFab keeps of its projects, and what is left of projects that were deleted
    je = {}
    for was, muster in ALT.items():
        for p, f in _alte(muster):
            je.setdefault(p, []).append((f, EIGEN / p / was if p in projekte else zwischen('reste', p, was)))
    # (only this once: from now on geloescht() leaves none, and with an older database put back a project must not be taken for one that was deleted)
    for o in [*('projects/' + x for x in OBEN), *KISTE] if not (UMZUG / 'nas-fertig').is_file() else ():
        for p, f in _alte(o + '/{}'):
            if p not in projekte:
                je.setdefault(p, []).append((f, zwischen('reste', p, o.replace('/', '-'))))
    for p, l in je.items():
        dazu('Projekt „%s“' % projekte[p] if p in projekte else 'Reste des gelöschten Projekts %s' % p, l)
    # caches, and what a run that was cut off left behind
    for von, nach, muster in ALT_WERK:
        o = WERK / von
        drin = sorted(o.iterdir()) if o.is_dir() else []
        fremd = [f.name for f in drin if not re.fullmatch(muster, f.name)]
        dazu(von, [(f, WERK / nach / f.name) for f in drin if f.name not in fremd] if fremd else [(o, WERK / nach)])
        if set(fremd) - set(EIGENS):
            hinweise.append('In %s liegt etwas, das kein Zwischenspeicher ist (%s). Es bleibt.' % (von, ', '.join(sorted(set(fremd) - set(EIGENS))[:4])))
    formen = werkstatt('schaubilder')
    dazu('Abgebrochene Rechnungen', [(f, zwischen('arbeit', f.name)) for f in sorted(WERK.iterdir()) if f.is_dir() and ARBEIT.fullmatch(f.name)] +
         [(f, zwischen('formen', f.name[:-5])) for f in (sorted(formen.glob('*.form')) if formen.is_dir() else [])])
    # the NAS: only the folders of vibeFab's own projects, and in them only what lay in vibe-engineer/
    d, noch = _namen()['projekte'], {}
    for p, name in projekte.items() if nas else ():
        n = d.get(p) or _frueher(name)
        o = NAS / 'Projects' / n
        alt = o / 'vibe-engineer'
        if not alt.is_dir():
            continue
        if n in noch or (p not in d and n in d.values()):
            hinweise.append('Zwei Projekte heißen „%s“ und hatten einen Ordner: Was darin liegt, gehört jetzt zum älteren, das andere bekommt einen eigenen.' % name)
            continue
        noch[n] = p
        wege = [(alt / frueher, o / fach) for fach, frueher in ALT_NAS.items() if fach != 'druck']
        for f in sorted((alt / 'drucken').iterdir()) if (alt / 'drucken').is_dir() else []:          # (the parts' STL lay among the print files)
            wege.append((f, o / 'druck' / 'teile' / f.name if re.fullmatch(r'teil_.+\.stl', f.name) else o / 'druck' / f.name))
        eins, zwei = {}, []          # (what went to vibemill: the program's own notes, read each time a page opens, so they belong to the server)
        for f in sorted((alt / 'fraesen').iterdir()) if (alt / 'fraesen').is_dir() else []:
            if f.is_dir():
                eins.setdefault(EIGEN / p / 'uebergaben' / teil(f.name), []).append(f)
        for ziel, l in eins.items():
            if len(l) > 1 or ziel.exists():
                zwei.append(('vereint', l, ziel))
            else:
                wege.append((l[0], ziel))
        dazu('NAS „%s“' % n, wege, zwei, pid=p, ordner=n, alt=alt)
        if not teile or teile[-1].get('alt') != alt:          # (nothing in it but empty folders)
            teile.append(dict(name='NAS „%s“' % n, schritte=[], zweifel=[], pid=p, ordner=n, alt=alt))
    return teile, hinweise


NOTIERT = re.compile(r'^((?:/mnt/documents/|%s/)?Projects/([^/]+)/)(?:(vibe-engineer)/(drucken|platinen|renders)|(druck|platinen|bilder))(/.*|)$' % re.escape(str(NAS)))


def _neuer_weg(s, ordner):
    """a path on the NAS as it was noted somewhere -> as it is now, if that project's folder has moved"""
    m = NOTIERT.match(s)
    if not m or not m[3] or m[2] not in ordner:
        return s
    fach = next(f for f, a in ALT_NAS.items() if a == m[4])
    return m[1] + fach + (re.sub(r'^/(teil_[^/]+\.stl)$', r'/teile/\1', m[6]) if fach == 'druck' else m[6])


def _alter_weg(s, ordner):
    """the other way round (zurueck)"""
    m = NOTIERT.match(s)
    return m[1] + 'vibe-engineer/' + ALT_NAS[m[5]] + re.sub(r'^/teile/(teil_[^/]+\.stl)$', r'/\1', m[6]) if m and m[5] and m[2] in ordner else s


def _umschreiben(d, weg, ordner):
    if isinstance(d, str):
        return weg(d, ordner) if 'Projects/' in d else d
    if isinstance(d, list):
        return [_umschreiben(x, weg, ordner) for x in d]
    if isinstance(d, dict):
        return {_umschreiben(k, weg, ordner): _umschreiben(v, weg, ordner) for k, v in d.items()}
    return d


def _notizen(weg, ordner, p=None):
    """the files in which vibeFab notes where a print file or a picture lies: the paths in them follow"""
    l = [werkstatt(n) for n in ('dateien.json', 'druckdateien.json', 'archiv.json', 'gedruckt.json', 'x2d_schlange.json', 'x2d_drucke.json')]
    for f in [*l, *EIGEN.glob('*/renders/*/stand.json'), *(WERK / 'renders').glob('*/*/stand.json')]:
        try:
            alt = json.loads(f.read_text(encoding='utf-8'))
        except (OSError, ValueError):          # (not there, or a broken cache: whoever owns it makes it anew)
            continue
        neu = _umschreiben(alt, weg, ordner)
        if neu != alt:
            if p:
                p.sag(was='text', datei=str(f), vorher=p.merke(f), ordner=sorted(ordner))
            modus, tmp = f.stat().st_mode & 0o777, f.with_name(f.name + '.neu')
            tmp.write_text(json.dumps(neu, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
            os.chmod(tmp, modus)
            os.replace(tmp, f)


def umziehen(probe=True, nas=True):
    """brings vibeFab's own things from their old places to the new ones -> {probe, getan: [(part, files, bytes, paths)], zweifel, hinweise, protokoll}. May be called again and again: what has
    moved is not found any more, what was interrupted goes on. Inside a drive it renames; between two it copies, compares every byte, and only then takes the old one away. Nothing that exists
    only once is ever deleted. probe: it only looks, and says what it would do"""
    fertig = UMZUG / 'nas-fertig'
    nas = nas and not fertig.is_file()          # (once that part is done, a start does not wake the disks for it)
    grund = '' if probe else _wer_laeuft()
    if grund:
        return dict(probe=False, getan=[], zweifel=[grund], hinweise=[], protokoll=None)
    da = nas and nas_da()
    teile, hinweise = _plan(da)
    if nas and not da:
        hinweise.append('Das NAS ist nicht da: Dieser Teil kommt beim nächsten Start dran.')
    getan, zweifel, p = [], [], None
    for t in teile:
        if t['zweifel']:
            zweifel += ['%s: %s' % (t['name'], z) for z in t['zweifel']]
            continue
        n = b = 0
        for was, von, _ in t['schritte']:
            for x in von if isinstance(von, list) else [von] if was != 'leer' else []:
                n, b = n + _inhalt(x)[0], b + _inhalt(x)[1]
        if probe:
            if t['schritte']:
                getan.append((t['name'], n, b, [(' + '.join(map(_kurz, v if isinstance(v, list) else [v])), _kurz(z)) for w, v, z in t['schritte'] if w != 'leer']))
            continue
        p = p or _Protokoll()
        try:
            if t.get('pid') and t['pid'] not in _namen()['projekte']:
                p.sag(was='name', pid=t['pid'], ordner=t['ordner'])
                with _namen_aendern() as d:
                    d['projekte'].setdefault(t['pid'], t['ordner'])
            for was, von, nach in t['schritte']:
                _tu(p, was, von, nach)
            for o in [*(t['alt'] / x for x in (*ALT_NAS.values(), 'fraesen')), t['alt'], t['alt'].parent] if t.get('alt') else ():          # (no empty folder stays visible)
                if o.is_dir() and not any(o.iterdir()):
                    _tu(p, 'leer', o, None)
            if t.get('alt') and t['alt'].is_dir():
                hinweise.append('%s: In vibe-engineer liegt noch etwas, das vibeFab nicht kennt. Es bleibt.' % t['name'])
            if t['schritte']:
                getan.append((t['name'], n, b, []))
        except (OSError, ValueError, Zweifel) as e:
            zweifel.append('%s: %s' % (t['name'], e))
            p.sag(was='halt', grund=str(e)[:300])
    if not probe:
        if da:
            _notizen(_neuer_weg, {n for n in _namen()['projekte'].values() if not (NAS / 'Projects' / n / 'vibe-engineer' / 'drucken').is_dir()}, p)
        for o in ('plan', 'konzept', 'einkauf', 'bewegung', 'stufen', 'wege', 'cam', 'renders', 'editor', 'slicer/entwurf', 'slicer', 'harz', 'kontext/.marken', 'werkstatt/archiv'):
            if (WERK / o).is_dir() and not any((WERK / o).iterdir()):
                p = p or _Protokoll()
                _tu(p, 'leer', WERK / o, None)
        if da and not zweifel:
            UMZUG.mkdir(parents=True, exist_ok=True)
            fertig.write_text(time.strftime('%d.%m.%Y %H:%M'), encoding='utf-8')
    return dict(probe=probe, getan=getan, zweifel=zweifel, hinweise=hinweise, protokoll=str(p.datei) if p else None)


def zurueck(protokoll):
    """the way back: every step of that move, the last one first; what the new code has made since for a project goes along to where the old one looks for it. Then start the old code"""
    if _wer_laeuft():
        raise Zweifel('Erst den Server anhalten')
    f, n, bleibt, ordner = Path(protokoll), 0, [], set(_namen()['projekte'].values())
    for z in reversed([json.loads(z) for z in (f if f.is_absolute() else UMZUG / f).read_text(encoding='utf-8').splitlines() if z.strip()]):
        von, nach = Path(z.get('von') or '/'), Path(z.get('nach') or '/')
        try:
            if z['was'] == 'leer':
                von.mkdir(parents=True, exist_ok=True)
            elif z['was'] == 'name':
                with _namen_aendern() as d:
                    d['projekte'].pop(z['pid'], None)
            elif z['was'] == 'text':          # (unchanged since: exactly as it was; else the paths in it are turned back, below)
                alt = json.loads(Path(z['vorher']).read_text(encoding='utf-8'))
                if json.loads(Path(z['datei']).read_text(encoding='utf-8')) != _umschreiben(alt, _neuer_weg, set(z['ordner'])):
                    continue
                shutil.copy2(z['vorher'], z['datei'])
            elif z['was'] == 'vereint':
                _weg(nach)
                for wo, kopie in z['vorher']:
                    Path(wo).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(kopie, wo)
            elif z['was'] in ('hin', 'kopie', 'doppelt') and os.path.lexists(nach):
                if os.path.lexists(von):
                    bleibt.append('%s liegt an beiden Orten' % von)
                    continue
                von.parent.mkdir(parents=True, exist_ok=True)
                if z['was'] == 'hin':
                    os.rename(nach, von)
                else:
                    _kopiere(nach, von)
                    if z['was'] == 'kopie':
                        _weg(nach)
            else:
                continue
            n += 1
        except (OSError, ValueError, Zweifel) as e:
            bleibt.append('%s: %s' % (z.get('datei') or von, e))
    for o in sorted(EIGEN.iterdir()) if EIGEN.is_dir() else []:          # (made since then)
        for was, muster in ALT.items() if PID.fullmatch(o.name) else ():
            ziel = WERK / muster.format(o.name)
            if os.path.lexists(o / was) and not os.path.lexists(ziel):
                ziel.parent.mkdir(parents=True, exist_ok=True)
                os.rename(o / was, ziel)
                n += 1
        if o.is_dir():
            for w, _, _ in os.walk(o, topdown=False):          # (only the empty ones go)
                with contextlib.suppress(OSError):
                    os.rmdir(w)
            if o.is_dir():
                bleibt.append('%s: neu seit dem Umzug, der alte Code kennt es nicht' % o)
    if nas_da():
        for x in sorted(ordner):
            for fach in ALT_NAS:
                with contextlib.suppress(OSError):
                    os.rmdir(NAS / 'Projects' / x / fach / 'teile')
                with contextlib.suppress(OSError):
                    os.rmdir(NAS / 'Projects' / x / fach)
                if (NAS / 'Projects' / x / fach).is_dir():
                    bleibt.append('Projects/%s/%s: neu seit dem Umzug, der alte Code sucht in vibe-engineer' % (x, fach))
        _notizen(_alter_weg, {x for x in ordner if (NAS / 'Projects' / x / 'vibe-engineer').is_dir()})
    (UMZUG / 'nas-fertig').unlink(missing_ok=True)
    return dict(zurueck=n, bleibt=bleibt)


# ---------------------------------------------------------------- the command line
def _kurz(p):
    return next((p.relative_to(o).as_posix() for o in (WERK, NAS) if p.is_relative_to(o)), str(p))


def _mb(b):
    return ('%.1f MB' % (b / 1e6)).replace('.', ',') if b >= 1e5 else '%d KB' % max(1, round(b / 1e3))


def bericht(e):
    z = ['ablage: %s' % ('So würde umgezogen (geändert ist nichts):' if e['probe'] else 'Umgezogen:' if e['getan'] else 'Nichts umgezogen.')]
    for name, n, b, wege in e['getan']:
        z.append('  %s: %d Dateien, %s' % (name, n, _mb(b)))
        z += ['      %s -> %s' % w for w in wege[:4]] + (['      und %d weitere' % (len(wege) - 4)] if len(wege) > 4 else [])
    return '\n'.join(z + ['  Offen: ' + x for x in e['zweifel']] + ['  ' + x for x in e['hinweise']] + (['  Protokoll: ' + e['protokoll']] if e['protokoll'] else []))


def stand():
    """how much lies where on the server"""
    z = []
    for f in sorted(WERK.iterdir()):
        n, b = _inhalt(f)
        z.append('%-24s %7d Dateien  %10s' % (f.name + ('/' if f.is_dir() else ''), n, _mb(b)))
        for x in sorted(f.iterdir()) if f.name in ('projects', 'zwischen') else ():
            n, b = _inhalt(x)
            z.append('    %-20s %7d Dateien  %10s' % (x.name, n, _mb(b)))
    with contextlib.suppress(OSError):
        z.append('Letzte Sicherung der Datenbank: ' + time.strftime('%d.%m.%Y %H:%M', time.localtime((SICHERUNG / 'index.sqlite').stat().st_mtime)))
    return '\n'.join(z)


if __name__ == '__main__':
    was = sys.argv[1] if len(sys.argv) > 1 else 'stand'
    os.umask(0)          # (as the server itself: the files on the NAS may be changed from a PC)
    if was == 'stand':
        print(stand())
    elif was in ('probe', 'umziehen'):
        print(bericht(umziehen(probe=was == 'probe')))
    elif was == 'zurueck' and len(sys.argv) > 2:
        e = zurueck(sys.argv[2])
        print('\n'.join(['ablage: %d Schritte zurück' % e['zurueck'], *('  Offen: ' + b for b in e['bleibt'])]))
    elif was == 'aufraeumen':
        print('ablage: aufgeräumt: %d, %s' % (lambda r: (r[0], _mb(r[1])))(aufraeumen()))
    elif was == 'sichern':
        print('ablage: gesichert nach %s' % sichern())
    else:
        sys.exit(__doc__.rsplit('\n\n', 1)[-1])

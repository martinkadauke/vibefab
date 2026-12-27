"""vibeFab: the compute server for whoever has none. The same commands as the client of the compute server (rk), worked through on this computer, so that nobody who hands something in has to know which of the two it is
(rk_dienst.einrichten chooses).

  lauf [--nicht-warten] [--json] [--umgebung NAME] [--dateien .] [--mit here=there] [--rang n] [--ram GB] [--kerne n] [--zeit min] [--ergebnis folder] [--nach folder] -- command
  zustand ID · holen ID [--nach folder] · abbrechen ID · warteschlange · verlauf · umgebungen · kontingent          (all with --json)

A job is a folder of its own (ORT/<id>): its files, what it writes, job.json with its state. Each has a small process beside it (_laeufer) that waits until it is its turn: the lower rank first, then the older; as many at once
as fit the processor and the memory. The states, the fields and the exit codes are those of the compute server (75 no place, 76 memory, 77 time).
An environment is a name (UMGEBUNGEN) for the programs a job finds first on its PATH; what is not installed here is not offered."""
import argparse
import contextlib
import fcntl
import fnmatch
import json
import os
import re
import secrets
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ORT = Path(os.environ.get('VIBE_RECHNET_HIER') or Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'zwischen' / 'rechnet-hier')
ENDE = ('fertig', 'fehlgeschlagen', 'abgebrochen', 'ram_limit', 'zeitlimit')
KEIN_PLATZ, RAM, ZEIT = 75, 76, 77
BEHALTEN = 2 * 86400          # (s) a finished job's files
IDENT = re.compile(r'[0-9a-f]{16}')


# ---------------------------------------------------------------- what there is on this computer
def _cad():
    return os.path.expanduser(os.environ.get('BOARD_CAD_PYTHON') or sys.executable)


def _bambu():
    return shutil.which('bambu-studio') or next((p for p in ('/opt/bambu/bin/bambu-studio', '/opt/bambu/AppRun') if os.path.isfile(p)), '')


def _blender():
    p = os.environ.get('BLENDER') or '/opt/blender/blender'
    return p if os.path.isfile(p) else shutil.which('blender') or ''


UMGEBUNGEN = (('cam-py312', ('cam', 'cnc', 'freecad'), _cad, 'Fräsbahnen, Prüfungen, 3D'), ('bambu-2.8.2', ('bambu',), _bambu, 'Bambu Studio'), ('blender-hier', ('blender',), _blender, 'Blender'))


def umgebungen():
    return [dict(name=n, beschreibung=b, gpu=False) for n, _, f, b in UMGEBUNGEN if f()]


def _programm(name):
    """the program behind an environment's name; a sentence when it is not there"""
    for n, arten, f, b in UMGEBUNGEN:
        if str(name).startswith(arten):
            p = f()
            if not p:
                raise LookupError('%s ist auf diesem Rechner nicht eingerichtet.' % b)
            return p
    raise LookupError('Diese Umgebung gibt es hier nicht: %s' % name)


def kerne():
    try:
        return len(os.sched_getaffinity(0))
    except AttributeError:
        return os.cpu_count() or 1


def speicher():
    """GB this process may use: the machine's, or less when its container has a limit"""
    gb = 4.0
    with contextlib.suppress(OSError, ValueError, StopIteration):
        gb = int(next(z for z in Path('/proc/meminfo').read_text().splitlines() if z.startswith('MemTotal')).split()[1]) / 1048576
    for f in ('/sys/fs/cgroup/memory.max', '/sys/fs/cgroup/memory/memory.limit_in_bytes'):
        with contextlib.suppress(OSError, ValueError):
            gb = min(gb, int(Path(f).read_text()) / 2 ** 30)
    return gb


# ---------------------------------------------------------------- the jobs
@contextlib.contextmanager
def _schloss():
    ORT.mkdir(parents=True, exist_ok=True)
    with open(ORT / '.schloss', 'a+') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _lies(jid):
    if not IDENT.fullmatch(str(jid)):
        raise LookupError('Diesen Auftrag gibt es nicht: %s' % str(jid)[:40])
    try:
        return json.loads((ORT / jid / 'job.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        raise LookupError('Diesen Auftrag gibt es nicht: %s' % jid) from None


def _schreib(j):
    f = ORT / j['id'] / 'job.json'
    tmp = f.with_suffix('.%d.tmp' % os.getpid())
    tmp.write_text(json.dumps(j, ensure_ascii=False), encoding='utf-8')
    tmp.replace(f)


def _lebt(pid):
    try:
        os.kill(int(pid or 0), 0)
        return bool(pid) and b'rk_hier' in Path('/proc/%d/cmdline' % pid).read_bytes()          # (a number alone says nothing after a restart)
    except (OSError, ValueError):
        return False


def _alle():
    out = []
    for d in ORT.iterdir() if ORT.is_dir() else ():
        with contextlib.suppress(LookupError):
            if IDENT.fullmatch(d.name):
                out.append(_lies(d.name))
    return out


def _offen():
    """what waits and what runs, in the order of their turns. A job whose process is gone (this computer was switched off) is over"""
    out = []
    for j in _alle():
        if j['zustand'] in ENDE:
            if time.time() - (j.get('ende') or 0) > BEHALTEN:
                shutil.rmtree(ORT / j['id'], ignore_errors=True)
        elif not _lebt(j.get('laeufer')) and time.time() - j['t'] > 10:
            _schreib(dict(j, zustand='abgebrochen', exitcode=KEIN_PLATZ, ende=time.time(), meldung='Der Rechner wurde zwischendurch neu gestartet.'))
        else:
            out.append(j)
    return sorted(out, key=lambda j: (j['rang'], j['t']))


def _zeig(j):
    """a job as whoever asks gets it"""
    j = dict(j, rechner='server', ergebnis_da=j['zustand'] in ENDE and (ORT / j['id'] / 'aus').is_dir())
    for was in ('stdout', 'stderr'):
        with contextlib.suppress(OSError):
            b = (ORT / j['id'] / was).read_bytes()
            j[was] = b[-60000:].decode('utf-8', 'replace')
    if j.get('gestartet'):
        j['laufzeit_s'] = round((j.get('ende') or time.time()) - j['gestartet'], 1)
    return j


def warteschlange():
    with _schloss():
        return [dict(id=j['id'], zustand=j['zustand'], rang=j['rang'], umgebung=j['umgebung'], etiketten=j['etiketten'], kerne=j['kerne'], ram_gb=j['ram_gb'], rechner='server', angelegt=j['t'], gestartet=j.get('gestartet'),
                     laufzeit_s=round(time.time() - j['gestartet'], 1) if j.get('gestartet') else 0, befehl=j['befehl']) for j in _offen()]


def kontingent():
    l = warteschlange()
    an, k, r = [j for j in l if j['zustand'] == 'laeuft'], kerne(), round(speicher(), 1)
    b = dict(kerne=sum(j['kerne'] for j in an), ram_gb=round(sum(j['ram_gb'] for j in an), 1), jobs=len(an))
    return dict(kontingent=dict(kerne=k, ram_gb=r, jobs=k), benutzt=b, frei=dict(kerne=max(0, k - b['kerne']), ram_gb=max(0, round(r - b['ram_gb'], 1)), jobs=max(0, k - b['jobs'])), warteschlange=len(l) - len(an), hier=True)


def verlauf(n=50):
    return sorted((dict(id=j['id'], zustand=j['zustand'], umgebung=j['umgebung'], etiketten=j['etiketten'], rang=j['rang'], kerne=j['kerne'], rechner='server', angelegt=j['t'], gestartet=j.get('gestartet'), ende=j.get('ende'),
                        befehl=j['befehl'], laufzeit_s=round((j.get('ende') or time.time()) - (j.get('gestartet') or j['t']), 1)) for j in _alle() if j['zustand'] in ENDE), key=lambda j: -(j['ende'] or 0))[:n]


def antworte(weg, art='GET'):
    """the compute server's own addresses, answered here (the page "Rechnen")"""
    weg, _, q = weg.partition('?')
    if weg.startswith('/jobs/'):
        if art == 'DELETE':
            brich_ab(weg[6:])
            return {}
        return _zeig(_lies(weg[6:]))
    if weg == '/gesund':
        return dict(status='ok', probleme=[], hinweise=[], gpu=False, pc_erlaubt=None, hier=True)
    if weg == '/kontingent':
        return kontingent()
    if weg == '/umgebungen':
        return dict(umgebungen=umgebungen())
    if weg == '/warteschlange':
        return dict(jobs=warteschlange())
    if weg == '/verlauf':
        m = re.search(r'\bn=(\d+)', q)
        return dict(verlauf=verlauf(int(m[1]) if m else 50))
    if weg == '/jobs':
        return dict(jobs=warteschlange() + [j for j in verlauf(200) if time.time() - (j['ende'] or 0) < 86400])
    if weg == '/rechner':
        k = kontingent()
        return dict(rechner=[dict(name='server', erreichbar=True, bereit=True, kerne=dict(belegt=k['benutzt']['kerne'], gesamt=k['kontingent']['kerne']), ram_gb=dict(belegt=k['benutzt']['ram_gb'], gesamt=k['kontingent']['ram_gb']),
                                  jobs=[j for j in warteschlange() if j['zustand'] == 'laeuft'])])
    raise ValueError('Das gibt es hier nicht: %s' % weg)


# ---------------------------------------------------------------- the files
def _sammle(muster, mit, hier):
    """what goes along -> {its place in the job: the file}"""
    out = {}
    for m in muster:
        o = hier / m
        l = [p for p in o.rglob('*') if not {'__pycache__', '.git'} & set(p.relative_to(o).parts)] if o.is_dir() else [o] if o.is_file() else sorted(hier.glob(m))
        out.update({p.resolve().relative_to(hier.resolve()).as_posix(): p for p in l if p.is_file()})
    for x in mit:
        q, _, ziel = x.partition('=')
        q = Path(q).expanduser()
        if q.is_dir():
            out.update({(Path(ziel) / p.relative_to(q)).as_posix(): p for p in q.rglob('*') if p.is_file() and '__pycache__' not in p.parts})
        elif q.is_file():
            out[ziel] = q
    if any(z.startswith('/') or '..' in Path(z).parts for z in out):
        raise LookupError('Eine Datei läge außerhalb des Auftrags.')
    return out


def _passt(p, muster):
    return any(p == m or p.startswith(m.rstrip('/') + '/') or fnmatch.fnmatch(p, m) for m in muster)


def hole(jid, nach):
    """what the job made, into a folder -> the names"""
    aus, l = ORT / jid / 'aus', []
    for p in sorted(aus.rglob('*')) if aus.is_dir() else ():
        if p.is_file():
            z = Path(nach) / p.relative_to(aus)
            z.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(p, z)
            l.append(p.relative_to(aus).as_posix())
    return l


# ---------------------------------------------------------------- working one through
def reiche_ein(a, hier=None):
    _programm(a.umgebung)          # (a sentence now, not after waiting for its turn)
    if not a.befehl:
        raise LookupError('Es fehlt der Befehl.')
    hier, jid = Path(hier or os.getcwd()), secrets.token_hex(8)
    o = ORT / jid
    (o / 'arbeit').mkdir(parents=True)
    for z, p in _sammle(a.dateien, a.mit, hier).items():
        (o / 'arbeit' / z).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, o / 'arbeit' / z)
    j = dict(id=jid, zustand='wartet', t=time.time(), rang=a.rang, umgebung=a.umgebung, kerne=a.kerne, ram_gb=a.ram, zeitlimit_min=a.zeit, ergebnis_muster=a.ergebnis, befehl=a.befehl, etiketten=dict(e.split('=', 1) for e in a.etikett if '=' in e),
             exitcode=None, meldung='')
    _schreib(j)
    p = subprocess.Popen([sys.executable, '-B', os.path.abspath(__file__), '_laeufer', jid], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, cwd=o)
    with _schloss():
        j = _lies(jid)
        if not j.get('laeufer'):
            _schreib(dict(j, laeufer=p.pid))
    return jid


def _dran(jid):
    """its turn? As many as fit; one that asks for more than there is runs alone"""
    with _schloss():
        l = _offen()
        j = next((x for x in l if x['id'] == jid), None)
        if j is None or j['zustand'] != 'wartet':
            return j and None
        an, vor = [x for x in l if x['zustand'] == 'laeuft'], [x for x in l if x['zustand'] == 'wartet' and l.index(x) < l.index(j)]
        if vor or an and (sum(x['kerne'] for x in an) + j['kerne'] > max(kerne(), 1) or sum(x['ram_gb'] for x in an) + j['ram_gb'] > speicher() * .85):
            return False
        j.update(zustand='laeuft', gestartet=time.time())
        _schreib(j)
        return j


def _umgebung(j):
    prog = _programm(j['umgebung'])
    nas = os.environ.get('VIBE_NAS') or '/mnt/documents'
    e = {k: v for k, v in os.environ.items() if k not in ('CLAUDE_CODE_OAUTH_TOKEN', 'ANTHROPIC_API_KEY', 'RK_TOKEN')}          # (what a calculation has no use for it does not get)
    e.update(PATH=os.path.dirname(prog) + os.pathsep + e.get('PATH', '/usr/local/bin:/usr/bin:/bin'), PYTHONDONTWRITEBYTECODE='1', OMP_NUM_THREADS=str(j['kerne']), OPENBLAS_NUM_THREADS=str(j['kerne']))
    # (on the compute server the shared folder lies under /nas)
    return e, [nas + b[4:] if b == '/nas' or b.startswith('/nas/') else b for b in j['befehl']]


def _laeufer(jid):
    """the process beside one job: waits for its turn, starts it, writes down how it ended"""
    o = ORT / jid
    with _schloss():
        _schreib(dict(_lies(jid), laeufer=os.getpid()))
    while True:
        j = _dran(jid)
        if j is None:
            return
        if j:
            break
        time.sleep(.4)
    arbeit = o / 'arbeit'
    vorher = {p.relative_to(arbeit).as_posix(): p.stat().st_mtime_ns for p in arbeit.rglob('*') if p.is_file()}
    code, z, meldung = 1, 'fehlgeschlagen', ''
    try:
        env, befehl = _umgebung(j)
        with open(o / 'stdout', 'wb') as raus, open(o / 'stderr', 'wb') as err:
            p = subprocess.Popen(['nice', '-n', '10' if j['rang'] <= 2 else '19', *befehl], cwd=arbeit, env=env, stdin=subprocess.DEVNULL, stdout=raus, stderr=err, start_new_session=True)
            frist = time.time() + j['zeitlimit_min'] * 60
            while p.poll() is None:
                weg = (o / 'weg').exists()
                if weg or time.time() > frist:
                    with contextlib.suppress(OSError):
                        os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
                    code, z, meldung = (1, 'abgebrochen', '') if weg else (ZEIT, 'zeitlimit', 'Zeitlimit %d Minuten' % j['zeitlimit_min'])
                    break
                time.sleep(.15)
            else:
                code = p.returncode
                z = 'fertig' if not code else 'ram_limit' if code == -signal.SIGKILL else 'fehlgeschlagen'          # (nobody here ends it so: the memory was not enough)
    except (LookupError, OSError) as e:
        (o / 'stderr').write_text(str(e), encoding='utf-8')
        meldung = str(e)
    muster = j['ergebnis_muster']
    for p in sorted(arbeit.rglob('*')):
        r = p.relative_to(arbeit).as_posix()
        if p.is_file() and '__pycache__' not in p.parts and (_passt(r, muster) if muster else vorher.get(r) != p.stat().st_mtime_ns):
            (o / 'aus' / r).parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(o / 'aus' / r))
    (o / 'aus').mkdir(exist_ok=True)
    shutil.rmtree(arbeit, ignore_errors=True)
    with _schloss():
        _schreib(dict(_lies(jid), zustand=z, exitcode=RAM if z == 'ram_limit' else code, meldung=meldung, ende=time.time()))


def brich_ab(jid):
    j = _lies(jid)
    if j['zustand'] in ENDE:
        return
    (ORT / jid / 'weg').touch()
    with _schloss():
        j = _lies(jid)
        if j['zustand'] == 'wartet':
            _schreib(dict(j, zustand='abgebrochen', exitcode=1, ende=time.time()))


def warte(jid):
    while True:
        j = _lies(jid)
        if j['zustand'] in ENDE:
            return _zeig(j)
        if not _lebt(j.get('laeufer')) and time.time() - j['t'] > 10:
            with _schloss():
                _offen()
        time.sleep(.2)


# ---------------------------------------------------------------- the commands
def _leser():
    p = argparse.ArgumentParser(prog='rk')
    u = p.add_subparsers(dest='was', required=True)
    l = u.add_parser('lauf')
    l.add_argument('--umgebung', default='cam-py312')
    for n in ('--dateien', '--mit', '--etikett', '--nas', '--ergebnis'):
        l.add_argument(n, action='append', default=[])
    l.add_argument('--kerne', type=int, default=1)
    l.add_argument('--ram', type=float, default=2.0)
    l.add_argument('--zeit', type=int, default=60)
    l.add_argument('--rang', type=int, default=3)
    l.add_argument('--nach')
    l.add_argument('--idempotenz')
    for n in ('--nicht-warten', '--still', '--json', '--kein-holen', '--wandern', '--fuer-maschine', '--kern-belegt'):
        l.add_argument(n, action='store_true')
    l.add_argument('befehl', nargs=argparse.REMAINDER)
    for n in ('zustand', 'holen', 'abbrechen'):
        x = u.add_parser(n)
        x.add_argument('id')
        x.add_argument('--nach')
        x.add_argument('--json', action='store_true')
    for n in ('warteschlange', 'verlauf', 'umgebungen', 'kontingent'):
        x = u.add_parser(n)
        x.add_argument('--n', type=int, default=50)
        x.add_argument('--json', action='store_true')
    return p


def _raus(d):
    print(json.dumps(d, ensure_ascii=False, indent=1), flush=True)


def main(args):
    if args[:1] == ['_laeufer']:
        return _laeufer(args[1])
    a = _leser().parse_args(args)
    if a.was == 'warteschlange':
        return _raus(dict(jobs=warteschlange()))
    if a.was == 'verlauf':
        return _raus(dict(jobs=verlauf(a.n)))
    if a.was == 'umgebungen':
        return _raus(dict(umgebungen=umgebungen(), nas_lesend=[]))
    if a.was == 'kontingent':
        return _raus(kontingent())
    if a.was == 'abbrechen':
        brich_ab(a.id)
        return print('abgebrochen: %s' % a.id)
    if a.was == 'zustand':
        return _raus(_zeig(_lies(a.id)))
    if a.was == 'holen':
        j = _zeig(_lies(a.id))
        if not j['ergebnis_da']:
            raise LookupError('Hier gibt es nichts zu holen: %s' % j['zustand'])
        return _raus(dict(id=a.id, zustand=j['zustand'], exitcode=j['exitcode'], dateien=hole(a.id, a.nach or '.')))
    a.befehl = a.befehl[1:] if a.befehl[:1] == ['--'] else a.befehl
    jid = reiche_ein(a)
    if not a.still:
        print('rk: Job %s' % jid, file=sys.stderr, flush=True)
    if a.nicht_warten:
        return _raus(_zeig(_lies(jid)))
    signal.signal(signal.SIGTERM, lambda *_: (brich_ab(jid), sys.exit(143)))          # (whoever asked has gone)
    j = warte(jid)
    sys.stdout.write(j.get('stdout') or '')
    sys.stderr.write(j.get('stderr') or '')
    if not a.kein_holen:
        hole(jid, a.nach or '.')
    if a.json:
        _raus(j)
    return j['exitcode'] or 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except LookupError as e:
        print('RK-ABBRUCH: %s' % e, file=sys.stderr)
        sys.exit(2)

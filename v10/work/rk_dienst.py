"""vibeFab: stands between this server and the client of the compute server (rk). Everything handed in is written down until its result has been fetched. A server that takes on new code, or is stopped, leaves such jobs
behind: nobody waits for them any more, they go on taking a place, and the next start hands in the same again (once the same 3D job of one board lay in the queue five times, once for each time new pages were
put on). So the first thing a start does is to take back what the last one had left.

  einrichten()     called by serve.py before anything else: from then on RK and VIBE_RK lead here, and what lies there from before is taken back in the background
  as a program     the same arguments, output and exit code as rk itself

What the user waits for goes first, so it is sliced on the fly ahead of everything else (otherwise a job could stand in the queue for minutes behind pictures nobody was waiting for). A job of
rank 1 that finds no free place sends one of our own background jobs (rank 3 and up) off the server, the one that has worked the least; that one hands itself in again when the user has got the result, and whoever asked for it does not
notice. Jobs of others are never touched. RK_STAND: a file that says at any time whether the job waits or runs"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ORT = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'zwischen' / 'rechnet-fern'
ID = re.compile(rb'\b([0-9a-f]{16})\b')


def knecht():
    """is there a compute server? 'eigen': a client of its own is installed here; 'fern': address and key stand in the settings (rk_fern.py); '': everything is worked through on this computer (rk_hier.py)"""
    if shutil.which('rk') and (os.environ.get('RK_TOKEN') or os.path.isfile(os.path.expanduser('~/.rechenknecht/token')) or os.path.isfile(os.path.join(os.environ.get('VIBE_GEHEIM', '/geheim'), 'rk_token'))):
        return 'eigen'
    return 'fern' if os.environ.get('RK_DIENST') and os.environ.get('RK_TOKEN') else ''


def _hier(d):
    """the client of whoever has not installed one -> its path. It looks each time which of the two it is, so a compute server entered on the settings page counts from the next job on"""
    f, o = d / 'rk-hier', Path(__file__).resolve().parent
    f.write_text('#!/bin/sh\nif [ -n "$RK_DIENST" ] && [ -n "$RK_TOKEN" ]; then w=rk_fern; else w=rk_hier; fi\nexec "%s" -B "%s/$w.py" "$@"\n' % (sys.executable, o))
    f.chmod(0o755)
    return str(f)


def _echt():
    """the client itself, never this program again"""
    return os.environ.get('RK_ECHT') or shutil.which('rk') or 'rk'


def _merk(ident):
    try:
        ORT.mkdir(parents=True, exist_ok=True)
        (ORT / ident).write_text(str(round(time.time())))
    except OSError:
        pass


def _vergiss(ident):
    if re.fullmatch(r'[0-9a-f]{16}', str(ident)):
        try:
            (ORT / ident).unlink(missing_ok=True)
        except OSError:
            pass


def _wo(code=None):
    """the folder of the stand-in: its own for every copy of the code. A test in the same container had put its path in the place of the running server's; when the test was cleared away, nothing could be handed in any
    more: no photo, no 3D, no plan"""
    return Path(tempfile.gettempdir()) / ('rk-dienst-%d-%s' % (os.getuid(), hashlib.sha1((code or os.path.abspath(__file__)).encode()).hexdigest()[:8]))


def einrichten():
    d = _wo()
    d.mkdir(exist_ok=True)
    os.environ['RK_ECHT'] = os.environ.get('RK_ECHT') or (_echt() if knecht() == 'eigen' else _hier(d))
    f = d / 'rk'
    f.write_text('#!/bin/sh\nexec "%s" -B "%s" "$@"\n' % (sys.executable, os.path.abspath(__file__)))
    f.chmod(0o755)
    os.environ['RK'] = os.environ['VIBE_RK'] = str(f)
    try:
        alt = sorted(p.name for p in ORT.iterdir() if re.fullmatch(r'[0-9a-f]{16}', p.name))
    except OSError:
        alt = []

    def zurueck():
        n = 0
        for i in alt:
            try:
                r = subprocess.run([os.environ['RK_ECHT'], 'abbrechen', i], capture_output=True, timeout=60, stdin=subprocess.DEVNULL)
                n += not r.returncode
            except (OSError, subprocess.TimeoutExpired):
                continue          # (the compute server does not answer: the next start tries again)
            _vergiss(i)
        if n:
            print('rechenknecht: %d Rechnungen von vor dem Neustart zurückgenommen' % n, flush=True)
    if alt:
        threading.Thread(target=zurueck, daemon=True, name='rk-zurueck').start()


def _schlange():
    r = subprocess.run([_echt(), 'warteschlange', '--json'], capture_output=True, timeout=20, stdin=subprocess.DEVNULL)
    return json.loads(r.stdout or b'{}').get('jobs') or []


def _macht_platz(jobs, mein):
    """which of our background jobs goes, so that this one can begin: None when it runs already or there is none"""
    ich = next((j for j in jobs if j['id'] == mein), None)
    if not ich or ich['zustand'] != 'wartet':
        return None
    l = [j for j in jobs if j['zustand'] == 'laeuft' and j.get('rechner') != 'pc' and (j.get('rang') or 0) >= 3 and (j.get('etiketten') or {}).get('quelle') == 'vibefab' and (ORT / j['id']).is_file()]
    return min(l, key=lambda j: j.get('laufzeit_s') or 0)['id'] if l else None


def hebe(ruf):
    """what the background had handed in and the user has just opened (pictures asked for shortly before the user came could stand behind others in the queue): what still waits is taken
    back, and its client hands the very same in again as the user's. What runs already goes on"""
    try:
        l = [j['id'] for j in _schlange() if j['zustand'] == 'wartet' and (j.get('rang') or 0) > 1 and (j.get('etiketten') or {}).get('ruf') == ruf and (ORT / j['id']).is_file()]
        for i in l:
            (ORT / (i + '.platz')).write_text('hoch')
            subprocess.run([_echt(), 'abbrechen', i], capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
        return len(l)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        return 0          # (then it waits its turn, as before)


def _vorfahrt(mein, fertig, eilig, stand):
    """beside a running client: what its job is doing goes into the file; an urgent one that waits gets a place"""
    warte, letzter = .6, 0.0
    while not fertig.wait(warte):
        try:
            if not mein:
                continue
            i = next(iter(mein)).decode()
            jobs = _schlange()
            ich = next((j for j in jobs if j['id'] == i), None)
            if stand and ich:
                Path(stand).write_text(ich['zustand'], encoding='utf-8')
            if ich and ich['zustand'] == 'laeuft':
                return
            weg = _macht_platz(jobs, i) if eilig and time.time() - letzter > 4 else None
            if weg:
                (ORT / (weg + '.platz')).write_text(i)          # (its own client sees by this that it was not broken off for good)
                subprocess.run([_echt(), 'abbrechen', weg], capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
                letzter = time.time()
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            pass          # (then it waits its turn, as before)
        warte = 1.5


def _rang(args):
    try:
        return int(args[args.index('--rang') + 1])
    except (ValueError, IndexError):
        return 3


def _mit_rang(args):
    """the rank is not for the caller to say: what the user waits for gets 1, what goes on by itself 3 or later (werkstatt_vorrang)"""
    import werkstatt_vorrang
    r = str(werkstatt_vorrang.rang(_rang(args)))
    if '--rang' in args:
        i = args.index('--rang')
        return [*args[:i + 1], r, *args[i + 2:]]
    return [args[0], '--rang', r, *args[1:]]


def _verdraengt(da):
    out = ''
    for i in da:
        f = ORT / (i.decode() + '.platz')
        if f.is_file():
            out = 'hoch' if f.read_text() == 'hoch' else 'platz'
            f.unlink(missing_ok=True)
    return out


def main(args):
    was = args[0] if args else ''
    if was == 'zustand' and len(args) > 1 and (ORT / (args[1] + '.eilig')).is_file():          # (asked for by its number, by a page the user is looking at: the same right of way)
        try:
            jobs = _schlange()
            weg = _macht_platz(jobs, args[1])
            if weg:
                (ORT / (weg + '.platz')).write_text(args[1])
                subprocess.run([_echt(), 'abbrechen', weg], capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
            if not any(j['id'] == args[1] and j['zustand'] == 'wartet' for j in jobs):
                (ORT / (args[1] + '.eilig')).unlink(missing_ok=True)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            pass
    if was not in ('lauf', 'batch', 'holen', 'abbrechen'):
        os.execvp(_echt(), [_echt(), *args])
    if was in ('holen', 'abbrechen'):
        c = subprocess.run([_echt(), *args]).returncode
        if not c and len(args) > 1:
            _vergiss(args[1])
        return c
    if was == 'lauf':
        args = _mit_rang(args)
    if '--nicht-warten' in args:          # (whoever asked goes on asking for it by its number, and fetches it)
        r = subprocess.run([_echt(), *args], stdout=subprocess.PIPE)
        for i in ID.findall(r.stdout)[:1]:
            _merk(i.decode())
            if _rang(args) == 1:
                (ORT / (i.decode() + '.eilig')).write_text('')
        sys.stdout.buffer.write(r.stdout)
        sys.stdout.flush()
        return r.returncode
    eilig, stand = _rang(args) == 1, os.environ.get('RK_STAND')
    for versuch in range(20):
        c, da = _einmal(args, eilig, stand)
        w = _verdraengt(da)
        if not c or not w:
            return c
        if w == 'hoch':          # (it is the user's now)
            i, eilig = args.index('--rang'), True
            args = [*args[:i + 1], '1', *args[i + 2:]]
        else:
            time.sleep(4)          # (the user goes first; then the same once more)
    return c


def _einmal(args, eilig, stand):
    p, da, alles, fertig = subprocess.Popen([_echt(), *args], stderr=subprocess.PIPE), set(), b'', threading.Event()
    if eilig or stand:
        threading.Thread(target=_vorfahrt, args=(da, fertig, eilig, stand), daemon=True).start()
    while True:
        b = os.read(p.stderr.fileno(), 65536)
        if not b:
            break
        sys.stderr.buffer.write(b)
        sys.stderr.flush()
        if len(alles) < 20000:
            alles += b
            for i in re.findall(rb'\bJob ([0-9a-f]{16})\b', alles):
                if i not in da:
                    da.add(i)
                    _merk(i.decode())
    c = p.wait()
    fertig.set()
    if c not in (75, -15, -9):          # (it is through, whichever way)
        for i in da:
            _vergiss(i.decode())
    return c, da


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))

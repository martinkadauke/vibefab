"""The built-in milling service and its watchdog (werkstatt_motor, fraesdienst). In test mode it runs on its own port with empty data: it talks neither to the mill nor to Home Assistant. pytest.sh test_motor.py"""
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
s = socket.socket()
s.bind(('127.0.0.1', 0))
PORT = s.getsockname()[1]
s.close()
os.environ['FRAESDIENST_PORT'] = str(PORT)
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_ablage as ABLAGE
import werkstatt_motor as M

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:900] for m in mehr]), flush=True)


t = Path(tempfile.mkdtemp())
(t / 'daten').mkdir()
code = t / 'code'
shutil.copytree(Path(os.environ['VIBE_WORK']).parent / 'vm', code, ignore=shutil.ignore_patterns('ersatz', 'markdown*', '__pycache__'))
log = lambda: ABLAGE.werkstatt('fraesdienst.log').read_text(errors='replace')[-900:] if ABLAGE.werkstatt('fraesdienst.log').is_file() else ''
setz = lambda **k: ABLAGE.werkstatt('fraesdienst.json').write_text(json.dumps(dict(dict(an=True, code=str(code), daten=str(t / 'daten'), mehr=['--testbetrieb'], umgebung=dict(VIBEMILL_NAS=str(t / 'nas'), VIBEMILL_RK_TOKEN_DATEI='/gibt/es/nicht', VIBEMILL_HA_TOKEN_DATEI='/gibt/es/nicht')), **k)))
ABLAGE.werkstatt('fraesdienst.log').unlink(missing_ok=True)


def warte(zeit=25):
    ende = time.time() + zeit
    while time.time() < ende:
        try:
            return M._frag()
        except (OSError, ValueError):
            time.sleep(.3)
    return None


# ---- the real one at the mill: its number is in the copy of the data, and still nobody touches it here (a test once ended it)
fremder = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)', 'fraesdienst.py', '--host', '0.0.0.0', '--port', '8091'])
time.sleep(.3)
ABLAGE.werkstatt('fraesdienst.json').unlink(missing_ok=True)
ABLAGE.werkstatt('fraesdienst.pid').write_text(json.dumps(dict(pid=fremder.pid, t=0, code='')))
ist('der echte auf Port 8091 ist nicht meiner', not M._mein(fremder.pid) and M.runde() == '' and fremder.poll() is None)
mein, M.PORT = M.PORT, 8091
ist('auch auf seinem Port: mit einer Kopie der Daten geschieht nichts', M.runde() == '' and fremder.poll() is None and not M._z['pid'])
ABLAGE.werkstatt('fraesdienst.json').write_text(json.dumps(dict(an=True, daten=str(t / 'daten'))))
ist('und gestartet wird dort auch keiner', M.runde() == '' and not M._z['pid'])
M.PORT = mein
fremder.kill()
fremder.wait()
ABLAGE.werkstatt('fraesdienst.pid').unlink(missing_ok=True)
M._z.update(proc=None, pid=0, t=0.0, starts=[], code='')
ABLAGE.werkstatt('fraesdienst.json').unlink(missing_ok=True)
ist('ohne Einstellung startet nichts', M.runde() == '' and not M.stand()['laeuft'])
setz()
fremd = subprocess.Popen([sys.executable, '-m', 'http.server', str(PORT), '--bind', '127.0.0.1'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=str(t / 'daten'))
for _ in range(50):
    if M._besetzt():
        break
    time.sleep(.1)
ist('antwortet dort schon jemand, wartet er: nie zwei an einer Fräse', M.runde() == 'wartet' and not M.stand()['laeuft'])
r = subprocess.run([sys.executable, '-B', str(Path(os.environ['VIBE_WORK']) / 'fraesdienst.py'), '--port', str(PORT)], capture_output=True, text=True, timeout=30)
ist('auch von Hand gestartet nicht', r.returncode and 'läuft schon ein Fräsdienst' in r.stderr, r.stderr)
fremd.kill()
fremd.wait()
time.sleep(.5)
ist('dann startet er', M.runde() == 'start')
s = warte()
ist('und antwortet wie vibemill', bool(s) and s.get('version') and 'lauf' in s and s.get('verbindung') is None, s, log())
pid = M._z['pid']
ist('unsere Schlüssel für Claude bekommt er nicht', b'CLAUDE_CODE_OAUTH_TOKEN' not in Path('/proc/%d/environ' % pid).read_bytes())
# ---- vibeFab restarts: it keeps running, and the new watchdog recognizes it
M._z.update(proc=None, pid=0, t=0.0, starts=[], code='')
ist('nach einem Neustart von vibeFab läuft derselbe weiter', M.runde() == '' and M._z['pid'] == pid and M.stand()['laeuft'])
# ---- er stirbt
os.kill(pid, signal.SIGKILL)
for _ in range(50):
    try:
        os.waitpid(pid, os.WNOHANG)
    except ChildProcessError:
        pass
    if not M._mein(pid) and not M._besetzt():
        break
    time.sleep(.1)
r = M.runde()
ist('stirbt er, kommt er wieder', r == 'start' and M._z['pid'] != pid and bool(warte()), r, M._besetzt(), M._z, log())
# ---- neues Programm
(code / 'vibemill' / 'app' / 'server.py').open('a').write('\n# neu\n')
M._z.update(t=time.time() - 100, geschaut=0)
alt = M._z['pid']
echt, M._ruht = M._ruht, lambda: False
ist('neues Programm, aber die Fräse arbeitet: er bleibt', M.runde() == '' and M._z['pid'] == alt)
M._ruht = echt
M._z.update(geschaut=0)
ist('steht sie, startet er mit dem neuen', M.runde() == 'neu' and M._z['pid'] != alt and bool(warte()), log())
# ---- its cutters, workholding and rules sit next to the program
M._ende()
stamm = t / 'stamm'
for u in ('daten', 'regeln'):
    shutil.copytree(code / u, stamm / u)
q = stamm / 'daten' / 'fraeser.toml'
q.write_text(q.read_text(encoding='utf-8').replace('name = "', 'name = "Probe ', 1), encoding='utf-8')
setz(stamm=str(t / 'fehlt'))
M._z['starts'] = []
try:
    M.runde()
    r = 'gestartet'
except RuntimeError as e:
    r = str(e)
ist('ohne seine Fräserliste startet er nicht mit fremden', 'Fräserliste fehlt' in r, r)
setz(stamm=str(stamm))
ist('mit ihr schon', M.runde() == 'start' and bool(warte()), log())
import urllib.request
bits = urllib.request.urlopen('http://127.0.0.1:%d/api/bits' % PORT, timeout=20).read().decode()
ist('er liest die Liste von dort, nicht die beim Programm', 'Probe ' in bits, bits[:300])
umg = dict(x.split('=', 1) for x in Path('/proc/%d/environ' % M._z['pid']).read_text().split('\0') if '=' in x)
ist('Dateien auf dem NAS darf auch der PC ändern', 'Umask:\t0000' in Path('/proc/%d/status' % M._z['pid']).read_text())
ist('sein Zuhause liegt in seinen Daten', (umg['HOME'], umg['XDG_CACHE_HOME'], umg['VIBEMILL_PORT']) == (str(t / 'daten' / 'heim'), str(t / 'daten' / 'heim' / '.cache'), str(PORT)) and (t / 'daten' / 'heim' / '.vibemill').is_dir(), umg.get('HOME'))
# ---- into a folder owned by someone else: only its owner may set permissions and time
sys.path[:0] = [str(code), str(Path(os.environ['VIBE_WORK']).parent / 'vm')]
from vibemill import mappe as MA
von, nach = t / 'von', t / 'nach'
(von / 'makera').mkdir(parents=True)
(nach / 'makera').mkdir(parents=True)
(von / 'makera' / 'a.nc').write_text('neu')
os.utime(von / 'makera' / 'a.nc', (1000000, 1000000))
(nach / 'makera' / 'a.nc').write_text('alt')
(nach / 'bleibt.txt').write_text('x')
echt_utime, echt_chmod = os.utime, os.chmod


def nur_eigene(echt):
    def f(p, *a, **k):
        if str(p).startswith(str(nach)) and '.neu-' not in str(p):
            raise PermissionError(1, 'Operation not permitted', str(p))
        return echt(p, *a, **k)
    return f


os.utime, os.chmod = nur_eigene(echt_utime), nur_eigene(echt_chmod)
try:
    MA.hinein(von, nach)
    r = ''
except OSError as e:
    r = str(e)
os.utime, os.chmod = echt_utime, echt_chmod
ist('ein Auftragsordner vom PC wird trotzdem fertig', not r and (nach / 'makera' / 'a.nc').read_text() == 'neu' and (nach / 'bleibt.txt').is_file() and (nach / 'makera' / 'a.nc').stat().st_mtime == 1000000 and len(list((nach / 'makera').iterdir())) == 1, r)
# ---- back
setz(an=False)
ist('abgeschaltet: er hört auf und gibt die Leitung frei', M.runde() == 'aus' and not M._besetzt())
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

"""New code without stopping the container (serve.py: SIGUSR2, restart_later, end_helpers; vibe/deploy/neustart.sh): the same process keeps running, whatever only works for it ends, agents and the milling service stay. A real server on its own port, with empty data, no devices, no outside network. pytest.sh test_sanft.py"""
import json
import os
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
WORK = Path(os.environ['VIBE_WORK'])
schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:900] for m in mehr]), flush=True)


# ---- wer endet, wer bleibt
probe = subprocess.run([sys.executable, '-B', '-c', '''
import os, subprocess, sys, time
sys.path.insert(0, %r)
import serve
nur = subprocess.Popen(["sh", "-c", "sleep 300 & wait"])
eigen = subprocess.Popen(["sleep", "300"], start_new_session=True)
time.sleep(.4)
serve.end_helpers()
enkel = [p for p in os.listdir("/proc") if p.isdigit() and os.path.exists("/proc/%%s/stat" %% p) and open("/proc/%%s/stat" %% p).read().rsplit(")", 1)[1].split()[1] == str(nur.pid)]
print(nur.poll() is not None, eigen.poll() is None, len(enkel))
eigen.kill()
''' % str(WORK)], capture_output=True, text=True, timeout=60, env=dict(os.environ, VIBE_SERVER_MODE='1'))
ist('Hilfsprogramme enden samt ihren Kindern, was eine eigene Sitzung hat, bleibt', probe.stdout.split()[-3:] == ['True', 'True', '0'], probe.stdout, probe.stderr[-600:])

# ---- the whole server
t = Path(tempfile.mkdtemp())
s = socket.socket()
s.bind(('127.0.0.1', 0))
PORT = s.getsockname()[1]
s.close()
(t / 'nas' / 'CNC' / '_bereit').mkdir(parents=True)
(t / 'daten' / 'werkstatt').mkdir(parents=True)
umwelt = {k: v for k, v in os.environ.items() if k in ('PATH', 'LANG', 'TZ', 'PYTHONPATH')}
umwelt.update(HOME=str(t), VIBE_SERVER_MODE='1', BOARD_WORK_DATA=str(t / 'daten'), VIBE_NAS=str(t / 'nas'), VIBEMILL_URL='http://127.0.0.1:9', HA_TOKEN_DATEI='/gibt/es/nicht', VIBE_KELVIN=str(t / 'kelvin'), PYTHONDONTWRITEBYTECODE='1',
              BOARD_CONFIG=str(t / 'config.env'), FRAESDIENST_PORT='9', VIBE_STT_URL='http://127.0.0.1:9')
log = open(t / 'log.txt', 'wb')
p = subprocess.Popen([sys.executable, '-B', str(WORK / 'serve.py'), '--port', str(PORT), '--no-browser', '--no-lan'], stdout=log, stderr=subprocess.STDOUT, env=umwelt, cwd=str(t))
marke = t / 'daten' / 'werkstatt' / 'gestartet.json'


def antwort(ab=0, zeit=40):
    ende = time.time() + zeit
    while time.time() < ende:
        try:
            if marke.is_file() and json.loads(marke.read_text())['t'] > ab:
                with urllib.request.urlopen('http://127.0.0.1:%d/werkstatt' % PORT, timeout=5) as r:
                    return r.status
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.1)
    return 0


text = lambda: (t / 'log.txt').read_text(errors='replace')[-1500:]
ist('der Server antwortet und meldet sich', antwort() == 200, text())
ist('mit seiner Prozessnummer', json.loads(marke.read_text())['pid'] == p.pid, marke.read_text())
sys.path.insert(0, str(WORK))
import werkstatt_rechenbuch as RB  # noqa: E402
t0 = time.time()
os.kill(p.pid, signal.SIGUSR2)
a = antwort(t0)
ist('SIGUSR2: derselbe Prozess ist mit neuem Code wieder da', a == 200 and p.poll() is None and json.loads(marke.read_text())['pid'] == p.pid, a, p.poll(), text())
print('      nach %.1f s' % (json.loads(marke.read_text())['t'] - t0))
RB.LAUF, echt = 'jetzt', os.getpid
os.getpid = lambda: p.pid
ist('eine Rechnung von vor dem Neustart lebt nicht mehr', not RB._lebt(dict(proc=p.pid, seit=RB._seit(p.pid), lauf='frueher')) and RB._lebt(dict(proc=p.pid, seit=RB._seit(p.pid), lauf='jetzt')))
os.getpid = echt
t0 = time.time()
os.kill(p.pid, signal.SIGUSR2)
ist('auch ein zweites Mal', antwort(t0) == 200 and p.poll() is None, text())
p.terminate()
try:
    p.wait(15)
except subprocess.TimeoutExpired:
    p.kill()
ist('SIGTERM beendet ihn wie bisher', p.poll() is not None, p.poll())
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

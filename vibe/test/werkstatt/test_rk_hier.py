"""Without a compute server, this machine computes itself, with the same commands, states and final digits (rk_hier). pytest.sh test_rk_hier.py"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
WORK = Path(os.environ['VIBE_WORK'])
t = Path(tempfile.mkdtemp())
os.environ['BOARD_WORK_DATA'] = str(t / 'werk')
for k in ('RK_ECHT', 'RK_TOKEN', 'RK_DIENST', 'RK', 'VIBE_RK'):
    os.environ.pop(k, None)
os.environ['VIBE_NAS'] = str(t / 'nas')
sys.path.insert(0, str(WORK))
import rk_dienst as D  # noqa: E402
import rk_hier as H  # noqa: E402
schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


D.shutil.which = lambda n, w=D.shutil.which: None if n == 'rk' else w(n)          # (the real client is here: not for this test)
D.einrichten()
RK = os.environ['VIBE_RK']
ist('ohne Rechenserver führt der Weg auf diesen Rechner', os.environ['RK_ECHT'].endswith('rk-hier'), os.environ['RK_ECHT'])


def rk(*args, cwd=None, zeit=60):
    r = subprocess.run([RK, *args], cwd=cwd, capture_output=True, text=True, timeout=zeit, stdin=subprocess.DEVNULL)
    return r.returncode, r.stdout, r.stderr


w = t / 'arbeit'
(w / 'unter').mkdir(parents=True)
(w / 'plan.json').write_text('{"zahl": 21}')
(w / 'unter' / 'mehr.txt').write_text('da')
(w / 'rechne.py').write_text('''import json, os, pathlib, sys, time
print('{"schritt": "Rechnet", "anteil": 0.5}', flush=True)
time.sleep(float(sys.argv[1]))
os.makedirs('aus', exist_ok=True)
json.dump(dict(erg=json.load(open('plan.json'))['zahl'] * 2, unter=open('unter/mehr.txt').read(), schluessel=[k for k in os.environ if 'TOKEN' in k and 'CLAUDE' in k]), open('aus/ergebnis.json', 'w'))
open('daneben.txt', 'w').write('x')
''')
os.environ['CLAUDE_CODE_OAUTH_TOKEN'] = 'nur-ein-test'
c, o, e = rk('lauf', '--umgebung', 'cam-py312', '--dateien', '.', '--rang', '1', '--ram', '1', '--kerne', '1', '--ergebnis', 'aus', '--etikett', 'projekt=Probe', '--', 'python3', 'rechne.py', '0', cwd=w)
d = json.loads((w / 'aus' / 'ergebnis.json').read_text())
ist('ein Auftrag rechnet und bringt sein Ergebnis zurück', c == 0 and d['erg'] == 42 and d['unter'] == 'da', c, e, d)
ist('nur, was gewollt ist, kommt zurück', not (w / 'daneben.txt').exists())
ist('und kein Schlüssel geht mit in die Rechnung', d['schluessel'] == [], d)

c, o, e = rk('lauf', '--nicht-warten', '--json', '--umgebung', 'cam-py312', '--fuer-maschine', '--dateien', '.', '--rang', '1', '--ram', '1', '--kerne', '1', '--zeit', '5', '--ergebnis', 'aus', '--', 'python3', 'rechne.py', '1.5', cwd=w)
a = json.loads(o[o.index('{'):])
ist('einreichen und gehen', c == 0 and H.IDENT.fullmatch(a['id']) and a['zustand'] in ('wartet', 'laeuft'), c, o, e)
gesehen, ende = set(), time.time() + 20
while a['zustand'] not in H.ENDE and time.time() < ende:
    time.sleep(.2)
    a = json.loads(rk('zustand', a['id'], '--json')[1])
    gesehen.add((a['zustand'], '"anteil"' in (a.get('stdout') or '')))
ist('man sieht, wie weit er ist', ('laeuft', True) in gesehen, gesehen)
ist('und er wird fertig', a['zustand'] == 'fertig' and a['exitcode'] == 0 and 1 < a['laufzeit_s'] < 9, a)
z = t / 'geholt'
z.mkdir()
c, o, _ = rk('holen', a['id'], '--nach', str(z), '--json')
ist('sein Ergebnis kann man holen', c == 0 and (z / 'aus' / 'ergebnis.json').is_file(), c, o)

(w / 'kaputt.py').write_text('import sys; print("so nicht", file=sys.stderr); sys.exit(3)')
c, o, e = rk('lauf', '--dateien', '.', '--', 'python3', 'kaputt.py', cwd=w)
ist('geht es schief, sagt er warum, mit derselben Endeziffer', c == 3 and 'so nicht' in e, c, e)
c, o, e = rk('lauf', '--umgebung', 'gibtesnicht', '--dateien', '.', '--', 'x', cwd=w)
ist('was hier nicht eingerichtet ist, sagt er gleich', c == 2 and 'gibt es hier nicht' in e, c, e)

p = subprocess.Popen([RK, 'lauf', '--dateien', '.', '--ergebnis', 'aus', '--', 'python3', 'rechne.py', '60'], cwd=w, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
time.sleep(2)
l = json.loads(rk('warteschlange', '--json')[1])['jobs']
ist('was läuft, steht in der Schlange', len(l) == 1 and l[0]['zustand'] == 'laeuft', l)
rk('abbrechen', l[0]['id'])
p.wait(20)
ist('abgebrochen heißt abgebrochen', json.loads(rk('zustand', l[0]['id'], '--json')[1])['zustand'] == 'abgebrochen' and p.returncode, p.returncode)

# more than fits: in order, the urgent one first
H.kerne = lambda: 1
ids = []
for name, rang in (('erster', 3), ('spaeter', 4), ('eilig', 1)):
    os.environ['VIBE_KERNE_TEST'] = '1'
    ids.append(H.reiche_ein(H._leser().parse_args(['lauf', '--rang', str(rang), '--kerne', str(max(1, len(os.sched_getaffinity(0)))), '--dateien', '.', '--ergebnis', 'aus', '--etikett', 'job=' + name, '--', 'python3', 'rechne.py', '1']), w))
    time.sleep(.6 if name == 'erster' else .05)
for i in ids:
    H.warte(i)
beginn = {H._lies(i)['etiketten']['job']: H._lies(i)['gestartet'] for i in ids}
ist('voll: der Reihe nach, der Eilige vor dem Rest', beginn['erster'] < beginn['eilig'] < beginn['spaeter'], beginn)

j = H.reiche_ein(H._leser().parse_args(['lauf', '--zeit', '0', '--dateien', '.', '--', 'python3', 'rechne.py', '30']), w)
ist('zu lange: Schluss, mit eigener Endeziffer', H.warte(j)['exitcode'] == H.ZEIT and H._lies(j)['zustand'] == 'zeitlimit', H._lies(j))

(t / 'nas' / 'CNC').mkdir(parents=True)
(t / 'nas' / 'CNC' / 'x.txt').write_text('vom gemeinsamen Ordner')
c, o, e = rk('lauf', '--nas', 'CNC', '--dateien', '.', '--', 'cat', '/nas/CNC/x.txt', cwd=w)
ist('der gemeinsame Ordner liegt, wo der Auftrag ihn sucht', 'vom gemeinsamen' in o, c, o, e)

import werkstatt_page as W  # noqa: E402
k = W._knecht()
ist('die Seite „Rechnen“ zeigt diesen Rechner', k['da'] and k['ok'] and k['rechner'] and k['rechner'][0]['kerne'][1] >= 1, k)
import werkstatt_cam as C  # noqa: E402
(w / 'cam_lauf.py').write_text((w / 'rechne.py').read_text().replace('float(sys.argv[1])', '.1'))
ist('und der Fräsplaner merkt keinen Unterschied', (C.auf_dem_knecht(w, ['python3', 'cam_lauf.py'], 'Probe', {}) / 'ergebnis.json').is_file())

# ---- the same order on a second machine in the house
import socket  # noqa: E402
import urllib.request  # noqa: E402
with socket.socket() as s:
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
fern = t / 'zweiter'
sicher = dict(os.environ, BOARD_WORK_DATA=str(fern))
sicher.pop('VIBE_RECHNET_HIER', None)
p = subprocess.Popen([sys.executable, '-B', str(WORK / 'rechner_dienst.py'), '--port', str(port), '--host', '127.0.0.1'], env=sicher, stdout=subprocess.PIPE, text=True)
zeilen = [p.stdout.readline() for _ in range(3)]
schl = zeilen[2].strip()
ist('der zweite Rechner nennt beim ersten Start seinen Schlüssel', len(schl) > 20, zeilen)
os.environ['RK_DIENST'] = 'http://127.0.0.1:%d' % port
c, o, e = rk('lauf', '--dateien', '.', '--ergebnis', 'aus', '--', 'python3', 'rechne.py', '0', cwd=w)
n0 = len(list((t / 'werk' / 'zwischen' / 'rechnet-hier').glob('*/job.json')))
os.environ['RK_TOKEN'] = 'ein-falscher-schluessel'
ist('mit falschem Schlüssel rechnet er nicht', rk('lauf', '--dateien', '.', '--', 'python3', 'rechne.py', '0', cwd=w)[0] == H.KEIN_PLATZ)
os.environ['RK_TOKEN'] = schl
(w / 'aus' / 'ergebnis.json').unlink()
c, o, e = rk('lauf', '--umgebung', 'cam-py312', '--dateien', '.', '--ergebnis', 'aus', '--etikett', 'projekt=Probe', '--', 'python3', 'rechne.py', '0', cwd=w)
ist('mit dem richtigen kommt das Ergebnis zurück', c == 0 and json.loads((w / 'aus' / 'ergebnis.json').read_text())['erg'] == 42, c, o, e)
ist('gerechnet hat wirklich der andere', len(list((fern / 'zwischen' / 'rechnet-hier').glob('*/job.json'))) == 1 and len(list((t / 'werk' / 'zwischen' / 'rechnet-hier').glob('*/job.json'))) == n0)
ist('auch der Fräsplaner nimmt ihn', (C.auf_dem_knecht(w, ['python3', 'cam_lauf.py'], 'Probe', {}) / 'ergebnis.json').is_file() and len(list((fern / 'zwischen' / 'rechnet-hier').glob('*/job.json'))) == 2)
ist('scheitert es dort, kommt der Grund an', (lambda r: r[0] == 3 and 'so nicht' in r[2])(rk('lauf', '--dateien', '.', '--', 'python3', 'kaputt.py', cwd=w)))
ist('was dort heraus will, bleibt draußen', __import__('rk_fern').entpacke(__import__('rk_fern').packe({'../boese.txt': w / 'plan.json', 'gut.txt': w / 'plan.json'}), t / 'ent') == ['gut.txt'] and not (t / 'boese.txt').exists())
ist('ohne Schlüssel sieht man nur, was er kann', (lambda u: [urllib.request.urlopen(u + '/umgebungen').status, (lambda: 1)()])(os.environ['RK_DIENST'])[0] == 200)
try:
    urllib.request.urlopen(os.environ['RK_DIENST'] + '/jobs')
    offen = True
except urllib.error.HTTPError as x:
    offen = x.code != 401
ist('seine Aufträge nicht', not offen)
k = W._knecht()
ist('die Seite „Rechnen“ zeigt dann ihn', k['da'] and k['ok'], k)
p.kill()
print('%d Fehler' % schlecht)
sys.exit(bool(schlecht))

"""Cut videos where it is fastest (werkstatt_schnitt): the same commands there as here, and if no answer comes, the video is made here"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_cam as C
import werkstatt_schnitt as S

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


T = Path(tempfile.mkdtemp())
for n in range(12):
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=0x%02x4060:s=320x240' % (n * 20), '-frames:v', '1', '-y', str(T / ("bild %d's.jpg" % n))], check=True)
subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'color=c=red:s=320x240', '-frames:v', '1', '-y', str(T / 'karte.png')], check=True)
liste = T / 'l.txt'
liste.write_text(''.join("file '%s'\n" % str(T / ("bild %d's.jpg" % n)).replace("'", "'\\''") for n in range(12)), encoding='utf-8')


def bau():
    s = S.Schnitt('Probe', 'Probe', True)
    with S.sammeln(s) as q:
        q.ff(['-loop', '1', '-framerate', '30', '-i', T / 'karte.png', '-vf', 'scale=320:240,format=yuv420p', '-t', '1.00', '-c:v', 'libx264', T / 'a.mp4'])
        q.ff(['-f', 'concat', '-safe', '0', '-r', '12', '-i', liste, '-vf', 'scale=320:240,format=yuv420p', '-r', '30', '-t', '1.00', '-c:v', 'libx264', T / 'b.mp4'])
        (T / 'alle.txt').write_text("file '%s'\nfile '%s'\n" % (T / 'a.mp4', T / 'b.mp4'), encoding='utf-8')
        q.ff(['-f', 'concat', '-safe', '0', '-i', T / 'alle.txt', '-c:v', 'libx264', '-pix_fmt', 'yuv420p', T / 'roh.mp4'], 2)
    return s


ist('außerhalb schreibt niemand mit', S.offen() is None)
s = bau()
alles = json.dumps(s.dort)
ist('drüben kennt kein Befehl einen Weg von hier', str(T) not in alles and not any(os.path.isabs(a) for x in s.dort for a in x['a']), alles)
ist('was ein Schritt schrieb, liest der nächste', "file 'p/000.mp4'\nfile 'p/001.mp4'" in (s.o / s.dort[2]['a'][s.dort[2]['a'].index('-i') + 1]).read_text(), alles)
ist('nur was zu sehen ist, reist mit', len(list((s.o / 'ein').iterdir())) == 13 and all(f.is_symlink() for f in (s.o / 'ein').iterdir()))
ist('die Helligkeit bleibt', alles.count('scale=out_range=tv,format=yuv420p') == 2)
ist('jeder Schritt weiß, wie lang er wird', [x['s'] for x in s.dort] == [1.0, 1.0, 2])
# the same commands as the other machine receives them
(s.o / 'befehle.json').write_text(json.dumps(s.dort), encoding='utf-8')
(s.o / 'film.py').write_text(S.DORT, encoding='utf-8')
r = subprocess.run([sys.executable, 'film.py'], cwd=s.o, capture_output=True, text=True, timeout=120)
ist('das mitgeschickte Programm macht den Film', r.returncode == 0 and (s.o / s.dort[-1]['a'][-1]).stat().st_size > 1000, r.stderr[-500:])
gefragt = []


def nimmt_nicht(args, cwd=None, zeit=0):
    gefragt.append(args[0])
    return 75, {}


S._nicht['t'], C._rk = 0, nimmt_nicht
s, j = bau(), dict(anteil=0)
s.laufen(j, T / 'roh.mp4')
ist('antwortet keiner, entsteht er hier', (T / 'roh.mp4').stat().st_size > 1000 and j['rechner'] == 'Server' and gefragt == ['lauf'] and not s.o.exists(), j, gefragt)
(T / 'roh.mp4').unlink()
s = bau()
s.laufen(dict(anteil=0), T / 'roh.mp4')
ist('und er wird zehn Minuten nicht wieder gefragt', gefragt == ['lauf'] and (T / 'roh.mp4').is_file())
# it stays there
zeit_, schlaf_ = time.time, time.sleep
uhr = [zeit_()]
time.time, time.sleep = lambda: uhr[0], lambda n: uhr.__setitem__(0, uhr[0] + max(n, 10))
gefragt.clear()


def steht(args, cwd=None, zeit=0):
    gefragt.append(args[0])
    return 0, dict(id='x', zustand='laeuft', rechner='mac', stdout='{"schritt": "Schneidet", "anteil": 0.7}')


S._nicht['t'], C._rk = 0, steht
(T / 'roh.mp4').unlink()
s, j = bau(), dict(anteil=0)
s.laufen(j, T / 'roh.mp4')
time.time, time.sleep = zeit_, schlaf_
ist('bleibt er drüben stehen, wird er dort beendet und hier gemacht', 'abbrechen' in gefragt and (T / 'roh.mp4').stat().st_size > 1000, gefragt[-4:])
s = bau()
try:
    S._nicht['t'] = 0
    s.laufen(dict(anteil=0, weg=True), T / 'x.mp4')
    ist('abbrechen geht überall', False)
except ValueError:
    ist('abbrechen geht überall', gefragt[-1] == 'abbrechen' and not (T / 'x.mp4').exists())
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(bool(schlecht))

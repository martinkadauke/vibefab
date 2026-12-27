"""What is left behind in the container's /tmp (test copies once piled up to several GB in the fixed Docker file). pytest.sh test_reste.py"""
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_ablage as A


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


o = Path(tempfile.mkdtemp())
ist('ein Test arbeitet in seinem eigenen Ordner', Path(tempfile.gettempdir()).resolve() in Path(os.environ['BOARD_WORK_DATA']).resolve().parents)
A.TMP, A.WERK, echt = o, Path(tempfile.mkdtemp()), os.path.ismount
alt = time.time() - 5 * 86400
(o / 'CACHEDIR.TAG').write_text('x')
for n in ('pt_1', 'pt_2', 'tuer', 'gemischt'):
    (o / n).mkdir()
    (o / n / 'a.stl').write_text('x' * 1000)
s = socket.socket(socket.AF_UNIX)
s.bind(str(o / 'tuer' / 's'))
for p in sorted(o.rglob('*'), reverse=True):
    if 'pt_2' not in str(p):
        os.utime(p, (alt, alt))
(o / 'gemischt' / 'neu').write_text('eben')
os.path.ismount = lambda p: False
A.aufraeumen()
ist('auf einem fremden Rechner nichts', len(list(o.iterdir())), 5)
os.path.ismount = lambda p: Path(p) == o or echt(p)
A.aufraeumen()
ist('weg ist nur, was zwei Tage niemand angefasst hat', sorted(p.name for p in o.iterdir()), ['CACHEDIR.TAG', 'gemischt', 'pt_2', 'tuer'])
A.aufraeumen(jetzt=time.time() + 99 * 86400)
ist('eine Probe mit falscher Uhr räumt hier nichts weg', (o / 'pt_2').is_dir())
print('ALLES GUT')

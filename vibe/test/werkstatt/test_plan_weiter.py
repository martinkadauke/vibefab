"""A restart does not abort a thinking run. Claude is simulated, so NO request goes out.
Run like probelauf.py: code in $VIBE_WORK, a COPY of the data in $BOARD_WORK_DATA."""
import json
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_plan as W


def ist(name, a, b):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name)


A, B, C, D = ('%020x' % n for n in (0xa1, 0xb2, 0xc3, 0xd4))
gedacht = []
W._denken = lambda pid, wunsch, dateien, neu, eigen='', seit=0, danach=False: gedacht.append((pid, wunsch, tuple(dateien), neu, eigen, danach))
for f in W._file('0' * 20).parent.parent.glob('*/plan.json'):          # (what is in the copy stays out of it)
    d = json.loads(f.read_text(encoding='utf-8'))
    if d.pop('denkt', None):
        f.write_text(json.dumps(d), encoding='utf-8')
leer = lambda **k: dict(versionen=[], vermerke=[], gebaut=0, **k)
W._save(A, leer(denkt=True))          # (as it was kept until today)
W._save(B, leer(denkt=dict(text='kleiner', dateien=['x1'], neu=False, eigen='kleiner', danach=True, mal=1)))
W._save(C, leer(denkt=dict(text='', dateien=[], neu=True, eigen='', danach=False, mal=3)))
W._save(D, leer())


def los():
    gedacht.clear()
    W._jobs.clear()
    W.waechter()
    time.sleep(.4)
    return sorted(g for g in gedacht if g[0] in (A, B, C, D))


ist('was unterbrochen war, geht von selbst weiter, mit seinen Worten und Dateien', los(), [(A, '', (), False, '', False), (B, 'kleiner', ('x1',), False, 'kleiner', True)])
ist('und noch einmal', len(los()), 2)
ist('aber nicht endlos', los(), [])
ist('dann steht es ihm da', W._load(A)['denkt']['mal'], 3)
print('alles gut')
os._exit(0)

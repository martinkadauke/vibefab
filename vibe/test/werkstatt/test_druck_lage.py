"""Orientation on the print bed (druck_lage.py, runs in the CAD environment): does it lie the right way up, and does it really need supports? Uses built bodies whose answer is known beforehand.
Usage: /opt/boardcad/bin/python test_druck_lage.py (code in $VIBE_WORK)"""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import cadquery as cq
import numpy as np

WORK = Path(os.environ.get('VIBE_WORK') or Path(__file__).resolve().parents[3] / 'v10' / 'work')


def netz(k):
    v, f = k.val().tessellate(.05, .2)
    p = np.array([[q.x, q.y, q.z] for q in v])
    return p[np.array(f)].astype('<f4').reshape(-1, 9)


KASTEN = lambda x, y, z: cq.Workplane('XY').box(x, y, z, centered=(True, True, False))
KOERPER = dict(
    platte=(KASTEN(60, 40, 6), lambda t: t['stuetz'] == 0 and t['gr'][2] < 6.1),
    bohrung=(KASTEN(40, 30, 14).faces('>Y').workplane(centerOption='CenterOfBoundBox').hole(5.5), lambda t: t['stuetz'] == 0),          # (a cross bore of 5.5 mm: a support in it never comes out again)
    mutterschlitz=(KASTEN(40, 30, 20).cut(KASTEN(8.4, 60, 5).translate((0, 0, 8))), lambda t: t['stuetz'] == 0),          # (a slot right through, 8.4 mm wide: the ceiling is a bridge)
    tasche=(KASTEN(40, 40, 20).cut(KASTEN(18, 18, 8).translate((0, 0, 6))), lambda t: t['stuetz'] == 0),          # (a closed hollow of 18 mm: its ceiling is a bridge all round)
    halle=(KASTEN(80, 80, 30).cut(KASTEN(60, 60, 20).translate((0, 0, 5))), lambda t: t['stuetz'] > 2000 and t['zu']),          # (a closed hollow of 60 mm: too far, and nobody gets the support out)
    tisch=(KASTEN(80, 60, 4).translate((0, 0, 30)).union(KASTEN(12, 12, 30)), lambda t: t['stuetz'] < 5 and t['gr'][2] < 35),          # (turned over it needs none)
    haken=(KASTEN(10, 30, 40).union(KASTEN(40, 30, 6).translate((15, 0, 34))), lambda t: t['stuetz'] < 5),          # (an L: lies on its back)
)


def lauf(teile, **mehr):
    with tempfile.TemporaryDirectory() as d:
        for n, k in {t['datei']: t.pop('koerper') for t in teile if 'koerper' in t}.items():
            netz(k).tofile(Path(d) / n)
        r = subprocess.run([sys.executable, '-I', '-B', str(WORK / 'druck_lage.py')], input=json.dumps(dict(bett=[256, 256, 261], vorn=12, ordner=d, teile=teile, **mehr)), capture_output=True, text=True, timeout=240)
        assert r.returncode == 0, r.stderr[-1500:]
        return json.loads(r.stdout)


UNTEN = [1, 0, 0, 0, 1, 0, 0, 0, 1]
a = lauf([dict(id=n, datei=n, koerper=k, m=UNTEN, gruppe=n) for n, (k, _) in KOERPER.items()])
for n, (_, gut) in KOERPER.items():
    t = a['teile'][n]
    print('ok  ' if gut(t) else 'FEHLER', n, {k: t[k] for k in ('gr', 'boden', 'luft', 'stuetz', 'vom_bett', 'zu', 'wackelt')})
    assert gut(t), n
# laid by hand it stays as it lies, also when that needs a support, and that one stands on the bed
t = lauf([dict(id='tisch', datei='t', koerper=KOERPER['tisch'][0], m=UNTEN, fest=True, gruppe='a')])['teile']['tisch']
assert t['stuetz'] > 3000 and t['vom_bett'] == 1 and not t['zu'] and t['gr'][2] > 33, t
print('ok   von Hand gelegt', t)


# the beds: nothing over the edge, nothing in front, nothing into another
def ueberlappt(b, teile):
    for i, (n, x, y) in enumerate(b['teile']):
        w, h = teile[n]['gr'][:2]
        assert x - w / 2 >= 0 and x + w / 2 <= 256 and y - h / 2 >= 12 and y + h / 2 <= 256, (n, x, y, w, h)
        for m, u, v in b['teile'][:i]:
            c, d = teile[m]['gr'][:2]
            assert abs(x - u) >= (w + c) / 2 + 3 or abs(y - v) >= (h + d) / 2 + 3, (n, m)


for anzahl, betten in ((1, 1), (4, 1), (9, 1), (30, 3)):
    a = lauf([dict(id='p%d' % i, datei='p', koerper=KASTEN(60, 40, 6), m=UNTEN, gruppe='g') for i in range(anzahl)])
    for b in a['betten']:
        ueberlappt(b, a['teile'])
    assert sum(len(b['teile']) for b in a['betten']) == anzahl and len(a['betten']) <= betten, (anzahl, len(a['betten']))
    print('ok  ', anzahl, 'Teile auf', len(a['betten']), 'Betten')
a = lauf([dict(id='lang', datei='l', koerper=KASTEN(300, 20, 5), m=UNTEN, gruppe='g'), dict(id='riese', datei='r', koerper=KASTEN(300, 280, 5), m=UNTEN, gruppe='g')])
assert a['zu_gross'] == ['riese'] and a['teile']['lang']['gr'][0] < 240, a
print('ok   lang liegt schräg, zu groß wird gesagt')
print('ALLES GUT')

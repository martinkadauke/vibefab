"""A new part from a board in which something is already missing: the spot never lies in the hole and leaves the largest remainder, tabs sit only where there is wood, and thick boards get strong tabs.
The board is that of a base cut from a board: on the right a square hole, on the left the cut-out base with exact outline. Computed with the real runner.
Called with $BOARD_CAD_PYTHON, code in $VIBE_WORK. Writes only into a folder of its own."""
import json
import os
import sys
import tempfile
from pathlib import Path

if not os.environ.get('SCHON'):
    os.environ.update(SCHON='1', VIBEMILL_CODE=os.environ.get('VIBEMILL_CODE') or '/vibemill', VIBEMILL_APP_DATEN=tempfile.mkdtemp())
    py = os.environ.get('BOARD_CAD_PYTHON') or '/opt/boardcad/bin/python'
    os.execv(py, [py, '-B', *sys.argv])
sys.path.insert(0, os.environ['VIBE_WORK'])
import cadquery as cq
import numpy as np
import shapely
import cam_lauf as C
import kontur as K

C.STILL.append(1)
schlecht = 0
os.chdir(tempfile.mkdtemp())
Path('aus').mkdir()


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:500] for m in mehr]), flush=True)


# a slot of two straight lines and two arcs (tan(180°/4) = 1), 130 × 78 mm around 100/60, and the square hole
oval = [[74, 21, 0], [126, 21, 1], [126, 99, 0], [74, 99, 1]]
loch = [[212, 60, 0], [291, 60, 0], [291, 139, 0], [212, 139, 0]]
brett = dict(L=300.0, B=146.0, T_min=18.0, T_max=18.0, fehlt=[dict(art='kontur', zug=oval), dict(art='kontur', zug=loch)])
X, Y = np.meshgrid(np.arange(300) + .5, np.arange(146) + .5)
h, unten, _ = C.holz(brett, X, Y)
flaeche = K.flaeche(oval) + K.flaeche(loch)
ist('Holz: der genaue Ausschnitt fehlt', abs((h < -.05).sum() - abs(flaeche)) < 60, (h < -.05).sum(), flaeche)
g = C.gewendet(brett)
hg, _, _ = C.holz(g, X, Y)
ist('gewendet: um die lange Kante gespiegelt', ((hg < -.05) == (h < -.05)[::-1]).mean() > .999)
ist('gewendet: zweimal ist wieder dasselbe', all(abs(a - b) < 1e-6 for p, q in zip(C.gewendet(g)['fehlt'][0]['zug'], oval) for a, b in zip(p, q)))


def teil(l, b, d=17.5, rund=0):
    w = cq.Workplane('XY').box(l, b, d, centered=False)
    cq.exporters.export(w.edges('|Z').fillet(rund) if rund else w, 'teil.stl', tolerance=.05)


def plan(l, b, d=17.5, br=None, **k):
    teil(l, b, d)
    return dict(name='Test', material=dict(name='Massaranduba', profil='holz'), unterlage='platte', brett=dict(br or brett), operationen=[], **k)


def frei(l, br):
    """is the part entirely in the wood, with a good two millimeters of clearance to the hole?"""
    k = shapely.box(l.px, l.py, l.px + l.Lp, l.py + l.Bp)
    return min(shapely.Polygon(K.punkte(m['zug'])).distance(k) for m in br['fehlt']) > 2.2


for masse, wie in (((55, 40), 'klein'), ((38, 100), 'zwischen die Löcher'), ((70, 30), 'flach')):
    l, *_ = C.durchlauf(plan(*masse), False, Path('aus'))
    ist('Platz: %s × %s (%s) liegt neben den Löchern' % (*masse, wie), frei(l, brett) and not any(f['kenn'] == 'fehlt' for f in l.funde), (l.px, l.py, l.dz), l.funde)
    wo = [(q['x'], q['y']) for q in l.stege_da]
    weg = l.kanal / 2 + 3
    halt = []
    for q in l.stege_da:
        r = [(q['x'] + s * q['ty'] * weg, q['y'] - s * q['tx'] * weg) for s in (1, -1)]
        aussen = next(p for p in r if not (l.px <= p[0] <= l.px + l.Lp and l.py <= p[1] <= l.py + l.Bp))
        halt.append(float(C.holz(brett, np.array([[aussen[0]]]), np.array([[aussen[1]]]))[0][0, 0]) > -.05)
    ist('Stege: %d Stück, jeder hat drüben Holz' % len(wo), len(wo) >= 3 and all(halt), wo, halt)
    ist('Stege: 6,3 mm hoch und lang bei 18 mm Holz', all(abs(q['hoehe'] - 6.3) < .11 and abs(q['breite'] - 6.3) < .11 for q in l.stege_da), l.stege_da)

# across the grain only when there is no other way
schmal = dict(brett, L=300.0, B=146.0, fehlt=[dict(art='kontur', zug=[[90, -5, 0], [305, -5, 0], [305, 150, 0], [90, 150, 0]])])
l, *_ = C.durchlauf(plan(90, 40, br=schmal), False, Path('aus'))
ist('nur quer ist Platz: das Teil wird gedreht', round(l.dz) % 180 == 90 and frei(l, schmal), (l.px, l.py, l.Lp, l.Bp, l.dz), l.funde)
l, *_ = C.durchlauf(plan(55, 40, br=dict(brett, fehlt=[dict(art='kontur', zug=oval)])), False, Path('aus'))
ist('längs ist Platz: es bleibt längs', round(l.dz) % 180 == 0, l.dz)

# the largest leftover: in an empty right-hand part it sits in the corner, not in the middle
eins = dict(brett, fehlt=[dict(art='kontur', zug=oval)])
l, *_ = C.durchlauf(plan(55, 40, br=eins), False, Path('aus'))
m = (C.holz(eins, X, Y)[0] > -.05)
m[max(0, int(l.py - l.kanal)):int(l.py + l.Bp + l.kanal) + 1, max(0, int(l.px - l.kanal)):int(l.px + l.Lp + l.kanal) + 1] = False
rest, alle = C.groesstes(m[::2, ::2]) * 4, C.groesstes((C.holz(eins, X, Y)[0] > -.05)[::2, ::2]) * 4
ist('Verschnitt: das größte freie Stück bleibt groß', rest > .55 * alle, rest, alle, (l.px, l.py))
f = np.zeros((40, 60), bool)
f[5:25, 10:50] = True
f[20:40, 0:12] = True
ist('größtes Rechteck', C.groesstes(f) == 800, C.groesstes(f))

# a whole board stays as vibemill lays it out; thin wood keeps the small tabs
l, *_ = C.durchlauf(plan(55, 40, 8.0, br=dict(L=300.0, B=146.0, T_min=8.2, T_max=8.2)), False, Path('aus'))
ist('ganzes Brett: vorn links, kleine Stege', abs(l.px - l.rand) < .01 and abs(l.py - l.rand) < .01 and all(q['hoehe'] == 1.5 for q in l.stege_da), (l.px, l.py, l.rand), l.stege_da)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

"""The shape of an old print from its toolpaths (archiv_bahnen): what was misread in some stubborn prints. An invented G-code file, nothing else."""
import os
import sys

sys.path.insert(0, os.environ['VIBE_WORK'])
import archiv_bahnen as B

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


def rand(x, y, a):
    return ['G1 X%g Y%g F9000' % (x, y), '; FEATURE: Outer wall', '; LINE_WIDTH: 0,42', *('G1 X%g Y%g E1' % q for q in ((x + a, y), (x + a, y + a), (x, y + a), (x, y)))]


def flaeche(x, y, a, art='Bottom surface', neu=True):
    return (['; FEATURE: ' + art] if neu else []) + ['G1 X%g Y%g' % (x + .2, y + 1), 'G1 X%g Y%g E2' % (x + a - .2, y + 1), 'G1 X%g Y%g' % (x + a - .2, y + a - 1), 'G1 X%g Y%g E2' % (x + .2, y + a - 1)]


schicht = lambda z: ['; CHANGE_LAYER', '; Z_HEIGHT: %g' % z, '; LAYER_HEIGHT: 0.2']
lies = lambda *t: B.lagen([(z + '\n').encode() for l in t for z in l])
kopf = ['; FEATURE: Custom']
l = lies(['    M620 S4A   ; switch material if AMS exist', 'T1000'], kopf, schicht(.2), rand(0, 0, 20), flaeche(0, 0, 20), ['M620 S1A', 'T1'], rand(30, 0, 20), flaeche(30, 0, 20))
ist('womit eine Datei anfängt, steht nur am Anfang', sorted(k[1] for k in l[0]['teile']) == [1, 4], list(l[0]['teile']))
ist('eine Zahl mit Komma ist auch eine Zahl', all(abs(q[1] - .42) < 1e-9 for t in l[0]['teile'].values() for q in t['ketten']))
g = [B.umriss(t) for t in l[0]['teile'].values()]
ist('eine Matte aus einer Schicht ist voll, kein Rahmen', all(abs(q.area - 20.42 ** 2) < .5 for q in g), [q.area for q in g])
l = lies(kopf, schicht(.2), rand(0, 0, 10), rand(20, 0, 10), rand(40, 0, 10), flaeche(0, 0, 10, 'Top surface'), flaeche(20, 0, 10, neu=False), flaeche(40, 0, 10, neu=False))
g = B.umriss(next(iter(l[0]['teile'].values())))
ist('drei Buchstaben, eine Fläche nach der anderen: alle drei sind voll', abs(g.area - 3 * 10.42 ** 2) < .5, g.area)
l = lies(kopf, schicht(.2), rand(0, 0, 20), schicht(.4), rand(0, 0, 20))
g = B.umriss(next(iter(l[0]['teile'].values())))
ist('und eine Vase bleibt hohl', g.area < 40, g.area)
# ---- the plaster on the facades. Every layer jitters differently, the wall behind stays: an angle with a window in it, roughened the way the slicer does it
import random as _r
import numpy as _np
import shapely as _s
from shapely.geometry import box as _box, Polygon as _P
_r.seed(4)
def _rau(g, um=.3, schritt=.5):
    def ring(q):
        n = int(q.length / schritt)
        l = []
        for k in range(n):
            a, b = q.interpolate(k * schritt), q.interpolate(k * schritt + .01)
            u = _r.uniform(-um, um)
            l.append((a.x - (b.y - a.y) / .01 * u, a.y + (b.x - a.x) / .01 * u))
        return l
    return _s.union_all([_s.make_valid(_P(ring(q.exterior))) for q in getattr(g, 'geoms', [g])])
wand = _box(0, 0, 60, 3).union(_box(0, 0, 3, 40))
offen = wand.difference(_box(20, -1, 32, 5))
echt = [wand] * 20 + [offen] * 25 + [wand] * 10
roh = [(.2 * (k + 1), .2, _rau(g)) for k, g in enumerate(echt)]
glatt = B.ohne_putz(roh)
ist('es bleibt bei jeder Schicht', len(glatt) == len(roh))
pl = B.platten(glatt, 0, None, .03)
ist('aus 55 zitternden Schichten werden drei Stücke: Wand, Fenster, Wand', [(round(a, 1), round(b, 1)) for a, b, _ in pl] == [(0.0, 4.0), (4.0, 9.0), (9.0, 11.0)], [(a, b) for a, b, _ in pl])
ab = [round(_s.hausdorff_distance(g.boundary, e.boundary), 2) for (_, _, g), e in zip(pl, (wand, offen, wand))]
print('    weicht ab um', ab, 'mm, Fläche', [round(g.area / e.area, 3) for (_, _, g), e in zip(pl, (wand, offen, wand))])
ist('und die Wand ist, wo sie war', max(ab) < .25 and all(abs(g.area / e.area - 1) < .02 for (_, _, g), e in zip(pl, (wand, offen, wand))))
ist('mit wenigen Ecken', sum(_s.get_num_coordinates(g) for _, _, g in pl) < 400, [_s.get_num_coordinates(g) for _, _, g in pl])
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(bool(schlecht))

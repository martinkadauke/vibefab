"""The load test against textbook values: cantilever beam, tension rod, perforated plate. CAD=1 pytest.sh test_tragen_rechnung.py"""
import math
import os
import sys
import time

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import cadquery as cq
import tragen_rechnen as T


def ist(name, a, b, tol):
    ok = abs(a - b) <= tol * abs(b)
    print('ok' if ok else 'FEHLER', '%s: %.4g, Lehrbuch %.4g (%+.1f %%)' % (name, a, b, 100 * (a / b - 1)), flush=True)
    if not ok:
        raise SystemExit(1)


koerper = {}
T.K.build = lambda features: (koerper['k'], None)


def rechne(k, fest, last, kraft, E=2600, schicht=None, radius=1.0):
    koerper['k'] = k
    f = k.Faces()
    wahl = lambda g: [i for i, x in enumerate(f) if g(x)]
    a, b = wahl(fest), wahl(last)
    t = time.time()
    r = T.rechne(dict(component=dict(features=[1], tip=1), fest=a, last=b, kraft=kraft, E=E, nu=.36, schicht=schicht, radius=radius, flaechen=[dict(i=i, lc=f[i].Center().toTuple(), area=f[i].Area()) for i in a + b]))
    print('   %d Zellen, %d Unbekannte, %d Schritte, %.1f s' % (r['zellen'], r['knoten'], r['schritte'], time.time() - t), r['zeit'], flush=True)
    return r


links, rechts = lambda x: x.Center().x < .01, lambda x: x.Center().x > 99.9
r = rechne(cq.Workplane().box(100, 10, 10, centered=(False, True, True)).val(), links, rechts, [0, 0, -10])
ist('Kragbalken 100 x 10 x 10, 10 N: Biegung', r['biegt'], 10 * 100 ** 3 / (3 * 2600 * 10 ** 4 / 12), .03)
ist('und Spannung an der Einspannung, gemittelt über 1 mm', r['spitze']['vm'], 10 * 99 * 4.4 / (10 ** 4 / 12), .12)
r = rechne(cq.Workplane().box(100, 10, 2, centered=(False, True, True)).val(), links, rechts, [0, 0, -1], radius=.4)
ist('dünn, 2 mm: Biegung', r['biegt'], 1 * 100 ** 3 / (3 * 2600 * 10 * 8 / 12), .04)
r = rechne(cq.Workplane().box(100, 10, 10, centered=(False, True, True)).val(), links, rechts, [1000, 0, 0], schicht=[1, 0, 0])
ist('Zugstab: Zug quer zu den Schichten (an der starren Einspannung etwas mehr: auf der sicheren Seite)', r['zug']['s'], 11.5, .15)
r = rechne(cq.Workplane().box(100, 10, 10, centered=(False, True, True)).val(), links, rechts, [1000, 0, 0], schicht=[0, 0, 1])
ist('dieselbe Kraft längs der Schichten: nur noch an der Einspannung etwas, unter der Hälfte', r['zug']['s'], 5, .2)
p = cq.Workplane().box(100, 40, 4, centered=(False, True, True)).faces('>Z').workplane(centerOption='CenterOfBoundBox').hole(10).val()
r = rechne(p, links, rechts, [1600, 0, 0], radius=.3)
ist('Lochplatte: Kerbe am Loch', r['spitze']['vm'], 1600 / (30 * 4) * 2.42, .15)
ist('sie sitzt am Loch', math.hypot(r['spitze']['ort'][0] - 50, r['spitze']['ort'][1]), 5.3, .15)
print('ALLES GUT')

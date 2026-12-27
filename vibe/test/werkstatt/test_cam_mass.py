"""Walls to size (cam_mass): before this, every part came out 0.16 mm too large and every hole correspondingly too tight. Measured on the finished tool path against the drawing (circles and segments from the formula, not from the mesh):
distance of the cutter center from the wall minus radius. Called like test_cam_platte"""
import json
import math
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
from vibemill import opferplatte

C.STILL.append(1)
schlecht = 0
os.chdir(tempfile.mkdtemp())
opferplatte.eingetragen = lambda *a, **k: dict(name='MDF', dicke_mm=17.9, sperren=[])


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


def lauf(teil, prof, brett, name='Test', netz=.01):
    cq.exporters.export(teil, 'teil.stl', tolerance=netz, angularTolerance=.05)
    aus = Path(tempfile.mkdtemp())
    p = dict(name=name, material=dict(name={'holz': 'Eiche', 'alu': 'Aluminium', 'messing': 'Messing'}[prof], profil=prof), unterlage='platte', brett=dict(brett), operationen=[])
    l, d = C.durchlauf(p, False, aus)
    l, d = C.abhilfen(l, d, aus, 2, 9e9)
    l, d = C.durchlauf(C.rein(l.plan), True, aus)
    pr = C.checker(l, d, aus)
    return l, d, pr, C.ergebnis(l, d, C.ordner(l, d, aus, pr), pr, 0)


def waende(l, d, linie, tief, aussen):
    """line: the wall in the part's own dimensions (unrotated, corner 0/0). -> per half millimeter of wall: how much was left standing (+) or removed too much (−), at depth `tief` below the board top"""
    dreh = round(l.dz) % 360
    q = shapely.affinity.rotate(linie, dreh, origin=(0, 0))
    ecke = shapely.affinity.rotate(shapely.box(0, 0, *GROSS), dreh, origin=(0, 0)).bounds
    q = shapely.affinity.translate(q, l.px - ecke[0], l.py - ecke[1])
    p = shapely.get_coordinates(shapely.line_interpolate_point(q, np.arange(0, q.length, .5)))
    best = np.full(len(p), 9.0)
    for e in d:
        i, r = e['info'], e['w']['d'] / 2
        x, y, z, a = (np.asarray(i[k], float) for k in ('_x', '_y', '_z', '_art'))
        s = np.nonzero((a == 1) & (np.maximum(z[:-1], z[1:]) <= tief + 1e-6))[0]
        if e['w'].get('typ', 'flach') != 'flach' or not len(s):
            continue
        A, B = np.column_stack([x[s], y[s]]), np.column_stack([x[s + 1], y[s + 1]])
        for k, w in enumerate(p):
            v = B - A
            t = np.clip(((w - A) * v).sum(1) / np.maximum((v * v).sum(1), 1e-12), 0, 1)
            best[k] = min(best[k], float(np.hypot(*(A + t[:, None] * v - w).T).min()) - r)
    return best, p


kreis = lambda x, y, r: shapely.LineString([(x + r * math.cos(a), y + r * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 721)])
GROSS = (73.3, 48.7)
L_, B_, T_ = *GROSS, 8.0
platte = cq.Workplane('XY').box(L_, B_, T_, centered=False).cut(cq.Workplane('XY', origin=(9.2, 11.4, 4)).rect(26.3, 21.7, centered=False).extrude(9))
LOECHER = [(47.15, 20.35, 5.0), (62.4, 11.85, 3.0), (62.4, 24.1, 2.0), (62.4, 34.6, 1.8), (50.2, 38.3, 1.75), (4.6, 4.9, 1.7), (4.6, 43.8, 1.7), (41.33, 41.04, 1.7), (23.37, 5.52, 1.61)]          # (jedes liegt anders im Raster)
for x, y, r in LOECHER:
    platte = platte.cut(cq.Workplane('XY', origin=(x, y, -1)).circle(r).extrude(20))
for prof in ('alu', 'holz'):
    brett = dict(L=130.0, B=105.0, T_min=T_, T_max=T_)
    l, d, pr, e = lauf(platte, prof, brett)
    ist('%s: der Prüfer sagt OK' % prof, pr['ok'] and e['ok'], pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde])
    werte = {}
    werte['außen %s × %s' % GROSS], _ = waende(l, d, shapely.LineString([(0, 0), (L_, 0), (L_, B_), (0, B_), (0, 0)]), -T_ / 2, True)
    werte['Tasche, vordere Wand'], _ = waende(l, d, shapely.LineString([(9.2 + 2, 11.4), (9.2 + 24.3, 11.4)]), -4.0, False)
    werte['Tasche, linke Wand'], _ = waende(l, d, shapely.LineString([(9.2, 11.4 + 2), (9.2, 33.1 - 2)]), -4.0, False)
    for x, y, r in LOECHER:
        werte['Loch Ø %.2f bei %g/%g' % (2 * r, x, y)], _ = waende(l, d, kreis(x, y, r), -T_ / 2, False)
    for n, w in werte.items():
        w = np.asarray(w)
        ist('%s: %s auf Maß (%+.3f bis %+.3f)' % (prof, n, w.min(), w.max()), w.min() > -.03 and w.max() < .035)
    print('       %.0f min' % e['minuten'], [f['text'][:70] for f in l.funde], flush=True)

# ---- pockets whose depth falls exactly on one level (0.3 mm in aluminum, 0.1 in brass): there the old allowance remained, with the walls 0.07 mm too far away
GROSS = (50.0, 34.0)
stufig = cq.Workplane('XY').box(50, 34, 6, centered=False).cut(cq.Workplane('XY', origin=(6.15, 7.05, 3)).rect(14.3, 18.2, centered=False).extrude(9)).cut(cq.Workplane('XY', origin=(27.1, 7.05, 1.5)).rect(15.45, 18.2, centered=False).extrude(9))
for prof in ('alu', 'messing'):
    l, d, pr, e = lauf(stufig, prof, dict(L=100.0, B=80.0, T_min=6.0, T_max=6.0))
    ist('%s, stufige Taschen: der Prüfer sagt OK' % prof, pr['ok'] and e['ok'], pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde])
    for n, (x0, y0, b_, h_, tief_) in dict(flach=(6.15, 7.05, 14.3, 18.2, -3.0), tiefer=(27.1, 7.05, 15.45, 18.2, -4.5)).items():
        alle = np.concatenate([waende(l, d, shapely.LineString(q), tief_ + .02, False)[0] for q in ([(x0 + 2, y0), (x0 + b_ - 2, y0)], [(x0 + 2, y0 + h_), (x0 + b_ - 2, y0 + h_)], [(x0, y0 + 2), (x0, y0 + h_ - 2)], [(x0 + b_, y0 + 2), (x0 + b_, y0 + h_ - 2)])])
        ist('%s: Tasche %s auf Maß (%+.3f bis %+.3f)' % (prof, n, alle.min(), alle.max()), alle.min() > -.03 and alle.max() < .035)

# ---- slanted edges and an arc: a hexagon with a hole, plus a step of 0.3 mm (vibemill's checker measures it on its grid, so the old distance remains)
r6 = 24.4
ecken = [(r6 + r6 * math.cos(math.radians(60 * k + 17)), r6 + r6 * math.sin(math.radians(60 * k + 17))) for k in range(6)]
x0, y0 = min(p[0] for p in ecken), min(p[1] for p in ecken)
ecken = [(x - x0, y - y0) for x, y in ecken]
GROSS = (max(p[0] for p in ecken), max(p[1] for p in ecken))
mx, my = GROSS[0] / 2, GROSS[1] / 2
sechs = cq.Workplane('XY').polyline(ecken).close().extrude(6).cut(cq.Workplane('XY', origin=(mx, my, -1)).circle(7.95).extrude(20)).cut(cq.Workplane('XY', origin=(mx, my, 5.7)).circle(13).extrude(20))
l, d, pr, e = lauf(sechs, 'messing', dict(L=100.0, B=100.0, T_min=6.0, T_max=6.0))
ist('Sechseck: der Prüfer sagt OK', pr['ok'] and e['ok'], pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde])
if round(l.dz) % 90 == 0:
    w, _ = waende(l, d, shapely.LineString(ecken + ecken[:1]), -3.0, True)
    ist('Sechseck: schräge Kanten auf Maß (%+.3f bis %+.3f)' % (w.min(), w.max()), w.min() > -.03 and w.max() < .035)
    w, _ = waende(l, d, kreis(mx, my, 7.95), -3.0, False)
    ist('Sechseck: Bohrung Ø 15,9 auf Maß (%+.3f bis %+.3f)' % (w.min(), w.max()), w.min() > -.03 and w.max() < .035)
# ---- the foot of a rounding: there the lowest loop of the ball lay up to one cell too close to the wall, 0.05 mm deep over 109 mm length. The box with rounded corners and top edges is a smaller one inflated by 3
GROSS = (50.0, 30.0)
l, d, pr, e = lauf(cq.Workplane('XY').box(50, 30, 8, centered=False).edges('|Z').fillet(3).faces('>Z').edges().fillet(3), 'alu', dict(L=100.0, B=80.0, T_min=8.0, T_max=8.0))
ist('Rundung aus Alu: geprüft', e['ok'], e['funde'])
kugel = [q for q in d if q['w'].get('typ') == 'kugel']
ist('mit dem Kugelfräser', bool(kugel), [q['datei'] for q in d])
for q in kugel:
    r, i = q['w']['d'] / 2, q['info']
    x, y, z, a = (np.asarray(i[k], float) for k in ('_x', '_y', '_z', '_art'))
    s = np.nonzero(a == 1)[0]
    P = np.concatenate([np.column_stack([v[s] + (v[s + 1] - v[s]) * u for v in (x, y, z)]) for u in np.linspace(0, 1, 9)]) - [l.px, l.py, -r]
    LB = GROSS if round(l.dz) % 180 == 0 else GROSS[::-1]
    waag = shapely.distance(shapely.box(3, 3, LB[0] - 3, LB[1] - 3), shapely.points(P[:, :2]))
    ab = np.where(P[:, 2] > -3, np.hypot(waag, P[:, 2] + 3) - 3, waag - 3) - r
    ist('keine Rille am Fuß der Rundung: höchstens %.3f mm' % -ab.min(), ab.min() > -.025, ab.min())
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

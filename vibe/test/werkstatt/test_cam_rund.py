"""All-around milling on the 4th axis (cam_rund). Turned parts whose radius is given by a formula: they are checked only against the finished files, on a separate cylinder grid, plus built-in faults that the checker must find.
Usage as for test_cam_platte"""
import json
import math
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path

if not os.environ.get('SCHON'):
    os.environ.update(SCHON='1', VIBEMILL_CODE=os.environ.get('VIBEMILL_CODE') or '/vibemill', VIBEMILL_APP_DATEN=tempfile.mkdtemp())
    py = os.environ.get('BOARD_CAD_PYTHON') or '/opt/boardcad/bin/python'
    os.execv(py, [py, '-B', *sys.argv])
sys.path.insert(0, os.environ['VIBE_WORK'])
import cadquery as cq
import numpy as np
import cam_lauf as C
import cam_rund as R

C.STILL.append(1)
schlecht = 0
os.chdir(tempfile.mkdtemp())


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:900] for m in mehr]), flush=True)


def plan(prof='holz', name='Griff', **k):
    return dict(dict(name=name, material=dict(name={'holz': 'Eiche', 'alu': 'Aluminium', 'messing': 'Messing'}[prof], profil=prof), operationen=[]), **k)


def lauf(teil, p, voll=True, netz=.01):
    cq.exporters.export(teil, 'teil.stl', tolerance=netz, angularTolerance=.05)
    aus = Path(tempfile.mkdtemp())
    t0 = time.time()
    r, liste, faults, werte = R.laufen(p, voll, aus)
    e = R.ergebnis(r, liste, faults, werte, voll, t0)
    return r, liste, faults, werte, e, aus


def haut(r, liste, aus, dx=.5, winkel=360):
    """Replays all files -> the radius that remains at every x and in every direction. The cutter is taken as a point cloud of its cutting edge, with its own rotation; none of this comes from cam_rund"""
    xs = np.arange(r.x_teil, -R.VORN + 1e-9, dx)
    stehen = np.full((len(xs), winkel), 99.0)
    for d in liste:
        w = d['w']
        rad, ball = w['d'] / 2, w.get('typ') == 'kugel'
        a, modal, pos = None, None, [None] * 3
        for z in (aus / d['datei']).read_text().splitlines():
            z = re.sub(r'\(.*?\)', '', z)
            q = dict(re.findall(r'([GXYZA])(-?[\d.]+)', z))
            if q.get('G') in ('0', '1'):
                modal = q['G']
            if 'A' in q:
                a = math.radians(float(q['A']))
                continue
            if not any(k in q for k in 'XYZ') or q.get('G') in ('21', '90', '94', '17', '54'):
                continue
            neu = [float(q[k]) if k in q else pos[i] for i, k in enumerate('XYZ')]
            if modal == '1' and None not in pos:
                n = max(1, int(math.ceil(math.dist(pos, neu) / .25)))
                for t in range(1, n + 1):
                    x, y, h = (pos[i] + (neu[i] - pos[i]) * t / n for i in range(3))
                    i0, i1 = np.searchsorted(xs, [x - rad, x + rad])
                    for i in range(i0, i1):
                        e = xs[i] - x
                        s = np.linspace(-math.sqrt(max(rad * rad - e * e, 0)), math.sqrt(max(rad * rad - e * e, 0)), 41)
                        zz = h + (rad - np.sqrt(np.maximum(rad * rad - e * e - s * s, 0)) if ball else 0 * s)
                        # rotated back into the stock (A rotates +Y toward +Z)
                        yb, zb = (y + s) * math.cos(a) + zz * math.sin(a), -(y + s) * math.sin(a) + zz * math.cos(a)
                        k = np.round(np.degrees(np.arctan2(zb, yb)) / (360 / winkel)).astype(int) % winkel
                        np.minimum.at(stehen[i], k, np.hypot(yb, zb))
            pos = neu
    return xs, stehen


def luecke(r, liste, aus, n=6000):
    """Distance of the ball surfaces from the skin of the part, for random points on it: + material still stands, - too much removed. Computed from the files and the mesh, over the ball centers"""
    from scipy.spatial import cKDTree
    M, flach = [], {}
    for d in liste:
        ball = d['w'].get('typ') == 'kugel'
        rad, a, modal, pos = d['w']['d'] / 2, None, None, [None] * 3
        for z in (aus / d['datei']).read_text().splitlines():
            z = re.sub(r'\(.*?\)', '', z)
            q = dict(re.findall(r'([GXYZA])(-?[\d.]+)', z))
            if q.get('G') in ('0', '1'):
                modal = q['G']
            if 'A' in q:
                a = math.radians(float(q['A']))
                continue
            if not any(k in q for k in 'XYZ') or q.get('G') in ('21', '90', '94', '17', '54'):
                continue
            neu = [float(q[k]) if k in q else pos[i] for i, k in enumerate('XYZ')]
            if modal == '1' and None not in pos:
                m = max(1, int(math.ceil(math.dist(pos, neu) / .1)))
                p = np.array(pos) + (np.array(neu) - np.array(pos)) * (np.arange(1, m + 1) / m)[:, None]
                if not ball:          # (for the flat cutter: the locations of its center per rotation and height)
                    if abs(pos[2] - neu[2]) < 1e-6:
                        flach.setdefault((a, round(neu[2], 3), rad), []).append(p[:, :2])
                    pos = neu
                    continue
                h = p[:, 2] + rad
                M.append(np.column_stack([p[:, 0], p[:, 1] * math.cos(a) + h * math.sin(a), -p[:, 1] * math.sin(a) + h * math.cos(a)]))
            pos = neu
    T = r.tri
    e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
    fl = np.linalg.norm(np.cross(e1, e2), axis=1)
    z_ = np.random.default_rng(3)
    k = z_.choice(len(fl), n, p=fl / fl.sum())
    u, v = z_.random((2, n))
    u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
    H = T[k, 0] + e1[k] * u[:, None] + e2[k] * v[:, None]
    H = H[H[:, 0] > r.x_teil + 2]
    aus_ = cKDTree(np.concatenate(M)).query(H)[0] - 3.175 / 2
    for (a, z, rad), p in flach.items():
        q = np.column_stack([H[:, 0], H[:, 1] * math.cos(a) - H[:, 2] * math.sin(a), H[:, 1] * math.sin(a) + H[:, 2] * math.cos(a)])
        ueber = q[:, 2] > z + 1e-6
        g_ = cKDTree(np.concatenate(p)).query(q[ueber, :2])[0] - rad
        g_ = np.where(g_ < 0, -np.minimum(-g_, q[ueber, 2] - z), g_)
        aus_[ueber] = np.minimum(aus_[ueber], g_)
        unter = ~ueber          # (and what it smoothed from above with the floor: right into the corner at the foot of a wall)
        drin = cKDTree(np.concatenate(p)).query(q[unter, :2])[0] <= rad + 1e-3
        aus_[np.nonzero(unter)[0][drin]] = np.minimum(aus_[np.nonzero(unter)[0][drin]], z - q[unter, 2][drin])
    global PUNKTE
    PUNKTE = H
    return aus_


# ---- 1. an oak handle: barrel with a groove, rounded at the front
def radius(x):          # (x from 0 at the front to -80 at the chuck, without rim)
    s = -x
    r = 14 - 3 * ((s - 40) / 40) ** 2          # Tonne
    r = np.where(np.abs(s - 55) < 5, r - 2 * np.cos((s - 55) / 5 * math.pi / 2) ** 2, r)          # Rille
    return np.where(s < 8, r * np.sqrt(np.clip(1 - ((8 - s) / 8) ** 2, 0, 1)), r)


def drehteil(f, L, n=161):
    s = np.concatenate([8 * (1 - np.cos(np.linspace(0, math.pi / 2, 40))), np.linspace(8, L, n)[1:]])
    p = [(-float(v), float(max(f(-v), 1e-3))) for v in s]
    return cq.Workplane('XY').moveTo(-L, 0).lineTo(-L, p[-1][1]).polyline(p[::-1][1:], includeCurrent=True).lineTo(0, 0).close().revolve(360, (0, 0, 0), (1, 0, 0))


griff = drehteil(radius, 80.0)
r, liste, faults, werte, e, aus = lauf(griff, plan(), voll='voll' in sys.argv or os.environ.get('KURZ') is None)
print('      ', '%.0f min' % e['minuten'], [(d['datei'], d['minuten'], d['werkzeug']) for d in e['dateien']], e['kantel'], 'Hals', e['hals'], werte, '%.0f s' % e['sekunden'], [(f['stufe'], f['text']) for f in e['funde']], flush=True)
ist('Griff: der Prüfer sagt OK', e['ok'] and not faults, faults[:4])
xs, s = haut(r, liste, aus)
soll = radius(xs + R.VORN)[:, None]
steigung = np.abs(np.gradient(radius(xs + R.VORN), .5))
m = (xs > r.x_teil + 2.5) & (xs < -R.VORN - 1.0)
ab = ((s - soll) / np.sqrt(1 + steigung[:, None] ** 2))[m]
print('       Abweichung: p1 %.3f p50 %.3f p99 %.3f max %.3f min %.3f' % (*np.percentile(ab, (1, 50, 99)), ab.max(), ab.min()))
ist('Griff: rundum auf Maß, nirgends mehr als ein Zehntel daneben', np.percentile(ab, 99) < .1 and ab.min() > -.08, float(np.percentile(ab, 99)), float(ab.min()))
# ---- 2. a block where no side resembles another: pocket on top, slot underneath, cross hole, nose at the front
klotz = cq.Workplane('XY').box(60, 24, 18).edges('|X').fillet(4).cut(cq.Workplane('XY', origin=(-5, 2, 5)).rect(26, 10).extrude(9).edges('|Z').fillet(2)).cut(cq.Workplane('XZ', origin=(20, 20, 0)).circle(4).extrude(40)).cut(
    cq.Workplane('XY', origin=(-12, 0, -10)).rect(16, 40).extrude(4)).union(cq.Workplane('YZ', origin=(29, 3, -2)).circle(6).workplane(offset=14).circle(3).loft())
r, liste, faults, werte, e, aus = lauf(klotz, plan(name='Klotz'))
print('      ', '%.0f min' % e['minuten'], e['kantel'], 'Hals', e['hals'], werte, '%.0f s' % e['sekunden'], e['lage'], [(f['stufe'], f['text']) for f in e['funde']], flush=True)
ist('Klotz: der Prüfer sagt OK', e['ok'] and not faults, faults[:4])
g = luecke(r, liste, aus)
print('       Haut: p1 %.3f p50 %.3f p90 %.3f p95 %.3f p99 %.3f min %.3f' % (*np.percentile(g, (1, 50, 90, 95, 99)), g.min()))
ist('Klotz: die Haut ist fast überall auf Maß, und nirgends geht es hinein', np.percentile(g, 50) < .01 and np.percentile(g, 95) < .07 and np.percentile(g, 99) < .2 and g.min() > -.05)          # (the rest are inner corners the 6 mm cutter cannot reach)
stirn = PUNKTE[:, 0] > -R.VORN - 1e-3
ist('Klotz: Das freie Ende ist genau auf Maß', stirn.sum() > 10 and np.abs(g[stirn]).max() < .01, g[stirn])
# ---- 2b. shafts with shoulders: no rotation sees a shoulder from above. It still sits exactly, and no groove is left at the bottom for the ball (a case of 0.2 mm too long and 1.6 mm radius at the bearing seat)
welle = cq.Workplane('YZ').circle(8).extrude(30).union(cq.Workplane('YZ', origin=(30, 0, 0)).circle(5).extrude(12)).union(cq.Workplane('YZ', origin=(42, 0, 0)).circle(7).extrude(4)).union(cq.Workplane('YZ', origin=(46, 0, 0)).circle(4).extrude(10))
sechs = cq.Workplane('YZ').polygon(6, 24).extrude(30).union(cq.Workplane('YZ', origin=(30, 0, 0)).polygon(4, 15).extrude(12)).union(cq.Workplane('YZ', origin=(42, 0, 0)).polygon(3, 22).extrude(8))
for teil, p, p99 in ((welle, plan(name='Welle'), .12), (welle, plan('alu', 'Welle'), .12), (sechs, plan(name='Sechskant'), .6)):
    r, liste, faults, werte, e, aus = lauf(teil, p)
    g = luecke(r, liste, aus)
    print('       %s %s %.0f min' % (p['name'], p['material']['name'], e['minuten']), 'p95 %.3f p99 %.3f max %.3f min %.3f' % (*np.percentile(g, (95, 99)), g.max(), g.min()), {k: round(v, 3) for k, v in werte.items()})
    ist('%s aus %s: der Prüfer sagt OK' % (p['name'], p['material']['name']), not faults and werte['tief'] < .08, faults[:3], werte)
    ist('%s aus %s: Absätze sitzen genau, am Fuß bleibt fast nichts' % (p['name'], p['material']['name']), np.percentile(g, 95) < .03 and np.percentile(g, 99) < p99 and g.min() > -.05, *np.percentile(g, (95, 99)), g.min())

# ---- 2c. narrow spots: the 6 mm cutter does not fit into a 4 mm slot. The thin one then takes over, and only there. And over a ridge one cell wide, the ball does not jump upward (56 mm)
gabel = cq.Workplane('YZ').circle(8).extrude(40).cut(cq.Workplane('XY', origin=(35, 0, 0)).rect(20, 4).extrude(20, both=True)).cut(cq.Workplane('XZ', origin=(34, 12, 0)).circle(2.2).extrude(24))
r, liste, faults, werte, e, aus = lauf(gabel, plan(name='Gabel'))
g = luecke(r, liste, aus)
print('       Gabel %.0f min' % e['minuten'], [(d['datei'], d['minuten']) for d in e['dateien']], 'p95 %.3f p99 %.3f min %.3f' % (*np.percentile(g, (95, 99)), g.min()), {k: round(v, 3) for k, v in werte.items()})
ist('Gabel mit 4-mm-Schlitz: ein eigener Gang mit dem dünnen Fräser', r.grob['d'] < 4 or [d['datei'] for d in e['dateien']] == ['01_rundum_schruppen.nc', '02_rundum_ecken.nc', '03_rundum_schlichten.nc'] and e['ok'], e['dateien'], e['funde'])
ist('Gabel: Der Schlitz ist frei', werte['rest'] < .02 and np.percentile(g, 95) < .25 and g.min() > -.05, werte, *np.percentile(g, (95, 99)), g.min())
hoch = [max(float(m[1]) for z in (aus / d['datei']).read_text().splitlines() for m in [re.search(r'Z(-?[\d.]+)', z)] if m) for d in liste]
ist('nichts fährt höher, als die Achse dreht', max(hoch) <= r.z_dreh + .01, hoch, r.z_dreh)

# ---- 3. built-in faults: a checker counts only once it finds them
r, liste, faults, werte, e, aus = lauf(klotz, plan(name='Klotz'), voll=False)          # (the coarse version: the checker reads the same files, only faster)
ist('auch die grobe Fassung ist in Ordnung', not faults, faults[:4], werte)
heil = {d['datei']: (aus / d['datei']).read_text() for d in liste}
fein_, grob_ = liste[-1]['datei'], liste[0]['datei']


def teilweise(text, lage, f):          # (only the lines of one layer)
    z, an, out = text.splitlines(), False, []
    for q in z:
        if q.startswith('G0 A'):
            an = q == 'G0 A' + lage
        out.append(f(q) if an and not q.startswith('G0 A') else q)
    return '\n'.join(out) + '\n'


tiefer = lambda q: re.sub(r'(G1.* Z)(-?[\d.]+)', lambda m: m[1] + R.zahl(float(m[2]) - .3), q)
FEHLER = {
    'eine Lage der Kugel 0,3 mm zu tief': {fein_: teilweise(heil[fein_], '60', tiefer)},
    'zwei Lagen vertauscht': {fein_: heil[fein_].replace('G0 A30\n', 'G0 A77\n').replace('G0 A120\n', 'G0 A30\n').replace('G0 A77\n', 'G0 A120\n')},
    'falsch herum gedreht': {fein_: re.sub(r'G0 A(\d+)', lambda m: 'G0 A%d' % ((360 - int(m[1])) % 360), heil[fein_])},
    'Eilgang ins Holz': {grob_: re.sub(r'(G0 Z[\d.]+\n)G1 Z([\d.]+) F\d+\n', lambda m: m[1] + 'G0 Z' + R.zahl(float(m[2]) - 2) + '\nG1 Z' + m[2] + ' F300\n', heil[grob_], count=3)},
    'ohne Schruppen': {grob_: heil[grob_].split('(Lage A0)')[0] + 'M5\nG0 Z40\nM30\n'},
    '3 mm zu nah am Futter': {grob_: re.sub(r'X(-[\d.]+)', lambda m: 'X' + R.zahl(float(m[1]) - 3), heil[grob_])},
    'doppelter Vorschub': {fein_: re.sub(r'F(\d+)', lambda m: 'F%d' % (2 * int(m[1])), heil[fein_])},
    'dreht unten': {fein_: re.sub(r'\nG0 Z[\d.]+\n(\(Lage A90\)\n)G0 Z[\d.]+\n', r'\n\1', heil[fein_])},
    'so tief, dass die Spindelplatte aufsetzt': {grob_: re.sub(r'Z-0\.5\b', 'Z-30', heil[grob_], count=1) if 'Z-0.5' in heil[grob_] else re.sub(r'(G1 X[-\d.]+ Y[-\d.]+) Z(-?[\d.]+)', r'\1 Z-30', heil[grob_], count=1)},
    'Wechsel falsch herum': {fein_: re.sub(r'T(\d) M6', r'M6 T\1', heil[fein_])}}
gefunden = 0
for name, neu in FEHLER.items():
    ziel = Path(tempfile.mkdtemp())
    for d, x in dict(heil, **neu).items():
        (ziel / d).write_text(x)
    anders = any(x != heil[d] for d, x in neu.items())
    try:
        f, _, _ = R.pruefe(r, liste, ziel)
    except Exception as ex:
        f = ['%s: %s' % (type(ex).__name__, ex)]
    gefunden += bool(f) and anders
    ist('findet: %s (%s)' % (name, f[0][2] if f and isinstance(f[0], tuple) else f[:1]), bool(f) and anders, 'verändert' if anders else 'NICHT verändert')

# ---- 4. a brass knob, and what does not work
knauf = drehteil(lambda x: np.where(-x < 8, 7 * np.sqrt(np.clip(1 - ((8 + x) / 8) ** 2, 0, 1)), 7 - 2.2 * np.sin(np.clip((-x - 8) / 14, 0, 1) * math.pi)), 24.0)
r, liste, faults, werte, e, aus = lauf(knauf, plan('messing', 'Knauf'))
print('      ', '%.0f min' % e['minuten'], e['kantel'], 'Hals', e['hals'], werte, '%.0f s' % e['sekunden'], [(f['stufe'], f['text']) for f in e['funde']], [d['werkzeug'] for d in liste], flush=True)
ist('Messingknauf: der Prüfer sagt OK', e['ok'] and not faults, faults[:4])
g = luecke(r, liste, aus)
print('       Haut: p1 %.3f p50 %.3f p95 %.3f p99 %.3f min %.3f' % (*np.percentile(g, (1, 50, 95, 99)), g.min()))
ist('Messingknauf: auf Maß', np.percentile(g, 95) < .05 and g.min() > -.05)
for name, teil, p, wort in (('zu dick', cq.Workplane('XY').box(120, 60, 60), plan(), 'höchstens'), ('zu dick für Metall', cq.Workplane('XY').box(60, 52, 48), plan('alu'), 'zu dick'), ('zu dünne Stange', klotz, plan(kantel=dict(b=20, h=20)), 'zu dünn'),
                            ('zu kurze Stange', klotz, plan(kantel=dict(b=30, h=30, l=60)), 'zu kurz'), ('zu dicke Stange in Alu', cq.Workplane('XY').box(40, 12, 12), plan('alu', kantel=dict(b=55)), 'Die Stange ist zu dick für die 4. Achse: höchstens 50 mm'), ('rechteckige Stange', klotz, plan(kantel=dict(b=40, h=30)), 'Säg oder hobel sie auf 30 × 30 mm')):
    try:
        lauf(teil, p, voll=False)
        ist(name + ' wird gesagt', False)
    except C.PlanFehler as x:
        ist('%s wird gesagt: %s' % (name, x), wort in str(x))
# ---- 5. the neck: it must carry the load, otherwise the plan does not go to the mill. And a round bar with rounded ends is not thin (the cut ran exactly through a ring of corners)
for r_ in (.5, 1.0, 2.0, 3.0):
    stab = cq.Workplane('YZ').circle(6).extrude(60).edges().fillet(r_)
    r, liste, faults, werte, e, aus = lauf(stab, plan(name='Stab'), voll=False)
    ist('Rundstab, Enden mit %g mm gerundet: Hals %.1f mm' % (r_, e['hals']), e['hals'] > 6, [(f['stufe'], f['text']) for f in e['funde']])
welle = cq.Workplane('YZ').circle(1.7).extrude(100).union(cq.Workplane('YZ', origin=(45, 0, 0)).circle(6).extrude(12))
r, liste, faults, werte, e, aus = lauf(welle, plan('alu', 'Welle'), voll=False)
f = [f for f in e['funde'] if f['kenn'] == 'hals']
ist('eine lange Welle an 3,4 mm: gesperrt, mit dem Maß, das nötig wäre', not e['ok'] and f and f[0]['stufe'] == 'stopp' and 'nötig sind' in f[0]['text'] and not f[0]['wege'], f)
keule = cq.Workplane('YZ').circle(1.7).extrude(70).union(cq.Workplane('YZ', origin=(60, 0, 0)).circle(7).extrude(12))
r, liste, faults, werte, e, aus = lauf(keule, plan('alu', 'Keule', lage=dict(andersrum=False)), voll=False)
f = [f for f in e['funde'] if f['kenn'] == 'hals']
ist('hält das andere Ende besser, steht der Knopf da', f and f[0]['wege'] and f[0]['wege'][0]['text'] == 'Andersherum', f)
r, liste, faults, werte, e, aus = lauf(keule, plan('alu', 'Keule'), voll=False)
ist('und von selbst nimmt er es', e['ok'] and e['lage']['andersrum'] and e['hals'] > 5, e['hals'], e['funde'])
# ---- 6. the stock: nobody probes it. Half a millimeter extra is allowed for, three millimeters extra break the cutter (the checker sees it if it knows: hence the question about the dimension)
welle = cq.Workplane('YZ').circle(6).extrude(22).union(cq.Workplane('YZ', origin=(22, 0, 0)).circle(4).extrude(10))
r, liste, faults, werte, e, aus = lauf(welle, plan('alu', 'Welle'))
ist('Alu: ein Maß, das es zu kaufen gibt, und rund, weil das Teil rund ist', r.b == 15 and r.rund and r.dick == 16 and not faults, r.b, r.rund, faults[:3])
q = C.bahn.lesen(aus / liste[0]['datei'])['rohling_dreh']
ist('die Bilder kennen das echte Maß der Stange', q['halb_y'] == q['halb_z'] == 7.5 and q['rund'], q)
for mehr, soll in ((1.0, True), (5.0, False)):
    r.dick = r.b + mehr
    r.ecke = r.dick / 2
    f = R.pruefe(r, liste, aus)[0]
    ist('%g mm dicker eingespannt: %s' % (mehr, 'schadet nichts' if soll else f[0][2] if f else 'nichts gemerkt'), (not f) == soll, f[:3])
for prof in ('alu', 'holz'):
    zeiten = [lauf(welle, plan(prof, 'Welle', glatt=g), voll=False)[4]['minuten'] for g in R.GLATT[prof]]
    ist('%s: je gröber, desto schneller: %s min' % (prof, ' / '.join('%.0f' % z for z in zeiten)), zeiten == sorted(zeiten) and zeiten[0] < zeiten[-1])
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

"""Curves and slopes with the ball end mill (cam_kugel): smooth, nowhere too deep, never too much at once, and only where there is something to smooth. Computed with the real runner; measured again on its
own finer, offset grid, where the target surface comes from the formula and not from the mesh. Called like test_cam_platte"""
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
from scipy import ndimage
import cam_lauf as C
import cam_plan as CP
from vibemill import opferplatte

C.STILL.append(1)
schlecht = 0
os.chdir(tempfile.mkdtemp())
opferplatte.eingetragen = lambda *a, **k: dict(name='MDF', dicke_mm=17.9, sperren=[])


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


def plan(prof, brett, **k):
    return dict(dict(name='Test', material=dict(name={'holz': 'Eiche', 'alu': 'Aluminium', 'tropenholz': 'Massaranduba'}[prof], profil=prof), unterlage='platte', brett=dict(brett), operationen=[]), **k)


def lauf(teil, p, neu=True, fein=.005):
    cq.exporters.export(teil, 'teil.stl', tolerance=fein, angularTolerance=.05)
    aus = Path(tempfile.mkdtemp())
    if neu:
        l, d = C.durchlauf(p, False, aus)
        l, d = C.abhilfen(l, d, aus, 2, 9e9)
        p = C.rein(l.plan)
    l, d = C.durchlauf(p, True, aus)
    l, d = C.abhilfen(l, d, aus, 0, 9e9) if not neu else (l, d)
    pr = C.checker(l, d, aus)
    P = C.ordner(l, d, aus, pr)
    C.packe(l, d, aus / 'bahn.vc1')
    return l, d, pr, C.ergebnis(l, d, P, pr, 0), aus


def nachfahren(l, d, res=.08, versatz=.031):
    """the board after all files, on its own grid -> (X, Y, height, the most material that stood at once in front of the ball end mill, measured at the edge of its path)"""
    x0, y0, x1, y1 = l.px - 4, l.py - 4, l.px + l.Lp + 4, l.py + l.Bp + 4
    X, Y = np.meshgrid(np.arange(x0 + versatz, x1, res), np.arange(y0 + versatz, y1, res))
    h = np.where((X >= 0) & (X <= l.L) & (Y >= 0) & (Y <= l.B), 0.0, -99.0)
    vor = 0.0
    for q in d:
        i, w = q['info'], q['w']
        r, ball = w['d'] / 2, w.get('typ') == 'kugel'
        x, y, z, a = (np.asarray(i[k], float) for k in ('_x', '_y', '_z', '_art'))
        for s in np.nonzero(a == 1)[0]:
            lang = math.hypot(x[s + 1] - x[s], y[s + 1] - y[s])
            k = max(1, int(math.ceil(max(lang / .25, abs(z[s + 1] - z[s]) / .15))))
            for n in range(1, k + 1):
                t = n / k
                px, py, pz = x[s] + (x[s + 1] - x[s]) * t, y[s] + (y[s + 1] - y[s]) * t, z[s] + (z[s + 1] - z[s]) * t
                j0, j1 = max(0, int((py - r - Y[0, 0]) / res)), int((py + r - Y[0, 0]) / res) + 2
                i0, i1 = max(0, int((px - r - X[0, 0]) / res)), int((px + r - X[0, 0]) / res) + 2
                if j1 <= 0 or i1 <= 0 or j0 >= h.shape[0] or i0 >= h.shape[1]:
                    continue
                f = np.s_[j0:j1, i0:i1]
                e = np.hypot(X[f] - px, Y[f] - py)
                u = np.where(e <= r, pz + (r - np.sqrt(np.maximum(r * r - e * e, 0)) if ball else 0.0), 99.0)
                if ball and lang > .01:
                    m = (e < .8 * r) & (h[f] > -90)
                    if m.any():
                        vor = max(vor, float((h[f] - u)[m].max()))
                h[f] = np.where(h[f] < -90, h[f], np.minimum(h[f], u))
    return X, Y, h, vor


# ---- 1. small oak board, top rounded all around with 5 mm, plus a flat dome in the middle
L_, B_, T_, R_ = 80.0, 60.0, 14.0, 5.0
KR, KH = 40.0, 5.0          # (sphere of 40 mm radius, 5 mm high above the surface at 9 mm height)
grund = cq.Workplane('XY').box(L_, B_, 9.0, centered=False).edges('>Z').fillet(R_)
kuppe = cq.Workplane('XY').sphere(KR).translate((L_ / 2, B_ / 2, 9.0 + KH - KR)).intersect(cq.Workplane('XY').box(L_, B_, 30, centered=False).translate((0, 0, 8.9)))
teil = grund.union(kuppe)


def soll(u, v):          # (height above the underside, from the formula)
    q = R_ - np.minimum(np.minimum(u, L_ - u), np.minimum(v, B_ - v))          # (distance outward from the start of the rounding; at the sharp vertical corner two roundings meet in a ridge)
    rand = 9.0 - R_ + np.sqrt(np.maximum(R_ ** 2 - np.clip(q, 0, R_) ** 2, 0))
    k = 9.0 + KH - KR + np.sqrt(np.maximum(KR ** 2 - (u - L_ / 2) ** 2 - (v - B_ / 2) ** 2, 0))
    return np.maximum(rand, k), q


brett = dict(L=130.0, B=110.0, T_min=14.0, T_max=14.0)
l, d, pr, e, aus = lauf(teil, plan('holz', brett))
print('      ', '%.0f min' % e['minuten'], [(o['art'], o.get('werkzeug'), o.get('ae')) for o in l.plan['operationen']], [(f['stufe'], f['text'][:90]) for f in l.funde])
ist('der Vorschlag nimmt von selbst den Kugelfräser dazu, vor dem Freischneiden', [o['art'] for o in l.plan['operationen']].index('rundungen') < [o['art'] for o in l.plan['operationen']].index('freischneiden') and next(o for o in l.plan['operationen'] if o['art'] == 'rundungen')['werkzeug'] == 'kugel_metall_3175x10')
ist('der Prüfer sagt OK', pr['ok'] and e['ok'], pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde])
ist('und nichts mehr von Treppen', not [h for h in pr['hinweise'] if 'Treppen' in h], pr['hinweise'])
X, Y, h, vor = nachfahren(l, d)
u, v = X - l.px, Y - l.py
if abs(l.Lp - L_) > .5:          # (quer gelegt)
    u, v = v, u
z, q = soll(u, v)
drin = (u > .4) & (v > .4) & (u < L_ - .4) & (v < B_ - .4) & (q < R_ - .35) & (h > -90)          # (the last piece of the rounding is a wall)
ab = h - (z - T_)
grad = np.hypot(*np.gradient(z, .08))
rund = drin & (grad > .05) & (grad < 3) & (np.abs(z - 9.0) > .02)
ist('Rundung und Kuppe glatt: höchstens ein Zehntel stehen geblieben', np.percentile(ab[rund], 99) < .1 and ab[rund].max() < .22, 'p50 %.3f p99 %.3f max %.3f' % (np.percentile(ab[rund], 50), np.percentile(ab[rund], 99), ab[rund].max()))
ist('und nirgends zu tief', ab[drin].min() > -.06 and np.percentile(ab[drin], .1) > -.02, 'min %.3f, 0,1 %%: %.3f' % (ab[drin].min(), np.percentile(ab[drin], .1)))          # (the sharp ridge at the corner lies between the cells)
ist('der Kugelfräser nimmt nie viel mehr als erlaubt auf einmal', vor < 1.2 * 1.35, 'vorn standen %.2f mm' % vor)
kug = next(q for q in d if q['w'].get('typ') == 'kugel')
print('       Kugel: %.1f min, Last bis %.2f, vorn bis %.2f mm; Abweichung p50 %.3f p99 %.3f max %.3f min %.3f' % (kug['info']['dauer_s'] / 60, float(kug['last'].max()), vor, np.percentile(ab[rund], 50), np.percentile(ab[rund], 99), ab[rund].max(), ab[drin].min()))
ist('mit eigener Datei und eigenem Namen', kug['datei'].endswith('_rundungen.nc') and 'rundungen.nc' in (aus / 'EINRICHTEN.md').read_text(encoding='utf-8'), kug['datei'])

# ---- 1b. fillets at the pocket floor: with a 2 mm radius the ball fits in, and then nothing is left standing there
for R2, darf in ((2.0, .13), (3.0, .1)):
    tasche = cq.Workplane('XY').box(80, 60, 14, centered=False).cut(cq.Workplane('XY', origin=(15, 15, 6)).rect(50, 30, centered=False).extrude(20).edges('|Z').fillet(6).faces('<Z').edges().fillet(R2))
    l, d, pr, e, aus = lauf(tasche, plan('holz', brett))
    ist('Kehle %g mm: OK' % R2, pr['ok'] and e['ok'], pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde])
    X, Y, h, vor = nachfahren(l, d)
    mx, my = X - l.px - l.Lp / 2, Y - l.py - l.Bp / 2
    if abs(l.Lp - 80) > .5:
        mx, my = my, mx
    # (distance to the pocket wall: a 50 × 30 rectangle with corner radius 6)
    qx, qy = np.abs(mx) - (25 - 6), np.abs(my) - (15 - 6)
    zur_wand = 6 - (np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0))
    kehle = (zur_wand > .12) & (zur_wand < R2) & (h > -90)
    z = 6 + R2 - np.sqrt(np.maximum(R2 ** 2 - (R2 - np.clip(zur_wand, 0, R2)) ** 2, 0)) - 14
    ab_ = (h - z)[kehle] * np.sqrt(np.maximum(1 - ((R2 - zur_wand[kehle]) / R2) ** 2, 0))          # (measured perpendicular to the surface, not upward)
    print('       Kehle %g: p50 %.3f p95 %.3f p99 %.3f max %.3f min %.3f, %.0f min' % (R2, *np.percentile(ab_, (50, 95, 99)), ab_.max(), ab_.min(), e['minuten']))
    ist('Kehle %g mm: ausgefräst, nirgends zu tief' % R2, np.percentile(ab_, 97) < darf and ab_.min() > -.06, float(np.percentile(ab_, 97)))

# ---- 1c. between the points: no straight segment of the ball cuts into the rounding (brass edge r = 3, where a notch of 0.07 mm appeared)
def zwischen(l, d):
    """the lowest point of all ball segments below the allowed height, on the runner's grid"""
    tief, wo = 0.0, None
    for q in d:
        if q['w'].get('typ') != 'kugel':
            continue
        i, r = q['info'], q['w']['d'] / 2
        K, _ = C.cam_kugel.cl(l.S, r, l.res)
        x, y, z, a = (np.asarray(i[k_], float) for k_ in ('_x', '_y', '_z', '_art'))
        for s in np.nonzero(a == 1)[0]:
            n = max(2, int(math.ceil(math.dist((x[s], y[s], z[s]), (x[s + 1], y[s + 1], z[s + 1])) / .05)))
            t = np.linspace(0, 1, n + 1)
            px, py, pz = x[s] + (x[s + 1] - x[s]) * t, y[s] + (y[s + 1] - y[s]) * t, z[s] + (z[s + 1] - z[s]) * t
            u, v = (px - l.rs.xs[0]) / l.res, (py - l.rs.ys[0]) / l.res
            e = pz - ndimage.map_coordinates(K, [v, u], order=1)
            if e.min() < tief:
                tief, wo = float(e.min()), (q['datei'], [round(float(w_), 3) for w_ in (x[s], y[s], z[s], x[s + 1], y[s + 1], z[s + 1])])
    return tief, wo


kante = cq.Workplane('XY').box(40, 30, 6, centered=False).edges('>Z').fillet(3)
for stoff, prof in (('Messing', 'messing'), ('Eiche', 'holz')):
    l, d, pr, e, aus = lauf(kante, dict(plan('holz', dict(L=90.0, B=80.0, T_min=6.0, T_max=6.0)), material=dict(name=stoff, profil=prof)))
    t, wo = zwischen(l, d)
    ist('%s-Kante r = 3: keine Strecke schneidet in die Rundung (%.3f)' % (stoff, t), pr['ok'] and t > -.035, wo, pr['fehler'][:2])
    ist('%s-Kante: nichts zu warnen' % stoff, not [f for f in l.funde if f['stufe'] in ('stopp', 'warnung') or f['kenn'].startswith('last:')], [(f['stufe'], f['text']) for f in l.funde])

# ---- 2. an old plan without the step: a hint with a button that helps
p = C.rein(l.plan)
p['operationen'] = [o for o in p['operationen'] if o['art'] != 'rundungen']
l2, d2 = C.durchlauf(p, False, Path(tempfile.mkdtemp()))
l2, d2 = C.abhilfen(l2, d2, Path(tempfile.mkdtemp()), 0, 9e9)
f = next((f for f in l2.funde if f['kenn'] == 'stufen'), {})
ist('ohne ihn wird er angeboten', bool(f.get('tun')) and f['tun']['edits'][0].get('art') == 'rundungen', [(f['stufe'], f['text'], f.get('tun')) for f in l2.funde])

# ---- 3. everything flat and upright: no ball end mill, and nothing got slower
klotz = cq.Workplane('XY').box(60, 40, 10, centered=False).cut(cq.Workplane('XY', origin=(10, 10, 5)).rect(30, 20, centered=False).extrude(9))
cq.exporters.export(klotz, 'teil.stl', tolerance=.05)
l3, d3 = C.durchlauf(plan('holz', dict(L=110.0, B=90.0, T_min=10.0, T_max=10.0)), False, Path(tempfile.mkdtemp()))
ist('ebenes Teil: ohne Rundungen', not any(o['art'] == 'rundungen' for o in l3.plan['operationen']) and not [f for f in l3.funde if f['kenn'] == 'stufen'])

# ---- 4. a ramp in aluminum: several passes, because the ball takes only 0.2 mm there
rampe = cq.Workplane('XZ').polyline([(0, 0), (50, 0), (50, 3), (35, 8), (0, 8)]).close().extrude(-40)
l, d, pr, e, aus = lauf(rampe, plan('alu', dict(L=100.0, B=90.0, T_min=8.0, T_max=8.0)))
ist('Rampe in Alu: OK, mit dem Kugelfräser', pr['ok'] and e['ok'] and any(o['art'] == 'rundungen' for o in l.plan['operationen']), pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde])
X, Y, h, vor = nachfahren(l, d)
u, v = X - l.px, Y - l.py
if abs(l.Lp - 50) > .5:
    u, v = v, u
# (rotated it can also lie the other way round: the side with 8 mm height is inside or outside)
z = lambda t: np.where(t < 35, 8.0, 8.0 - (t - 35) / 3)
m = (u > 1) & (u < 49) & (v > 1) & (v < 39) & (h > -90)
ab = min((h - (z(t) - 8.0) for t in (u, 50 - u)), key=lambda a: np.abs(a[m]).max())
auf = m & (np.abs(ab) < 5) & (np.minimum(np.abs(u - 35), np.abs(50 - u - 35)) > .8)
ist('auch sie ist glatt und nirgends zu tief', ab[auf].max() < .12 and ab[auf].min() > -.05, 'max %.3f min %.3f' % (ab[auf].max(), ab[auf].min()))
ist('nie mehr als eine halbe Millimeter auf einmal vor der Kugel', vor < .5, 'vorn standen %.2f mm' % vor)
print('       Rampe: %.0f min, vorn bis %.2f mm' % (e['minuten'], vor), [(o['art'], o['werkzeug']) for o in l.plan['operationen']])
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

"""A part longer than the mill reaches, in several layers of one sheet (cam_lagen), and slanted grooves with the chamfer mill (cam_nut). Computed with the real runner; both layers are then traced again on the same sheet
(own height field) and compared with the shape from the formula. Called like test_cam_platte: CAD=1 pytest.sh test_cam_lagen.py"""
import copy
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
import cam_lauf as C
import cam_mass
from vibemill import opferplatte
from vibemill.cam import job

C.STILL.append(1)
schlecht = 0
os.chdir(tempfile.mkdtemp())
opferplatte.eingetragen = lambda *a, **k: dict(name='MDF', dicke_mm=17.9, sperren=[])


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


# ---- a strip 320 × 80 × 2 with a rabbet groove across (45°, 1.5 deep, bottom 0.6), a hole and a countersink
T, NUT, GRUND, REST = 2.0, 250.0, .6, .5
h = GRUND / 2
teil = cq.Workplane('XZ').polyline([(0, 0), (320, 0), (320, T), (NUT + h + T - REST, T), (NUT + h, REST), (NUT - h, REST), (NUT - h - T + REST, T), (0, T)]).close().extrude(-80)
teil = teil.cut(cq.Workplane('XY').center(60, 40).circle(10).extrude(T)).cut(cq.Workplane('XY', origin=(150, 40, 0)).circle(3).extrude(T)).cut(cq.Workplane('XZ', origin=(150, 40, 0)).polyline([(0, T - 1), (3.6, T - 1), (4.6, T), (4.6, T + 1), (0, T + 1)]).close().revolve(360, (0, 0, 0), (0, 1, 0)))
cq.exporters.export(teil, 'teil.stl', tolerance=.005)
EINS = [[1, 0, 0], [0, 1, 0], [0, 0, 1]]
lage = lambda x, kehrt=False, tx=12.0, ty=30.0, y=-20.0, **k: dict(x=x, y=y, r=[[-1, 0, 0], [0, -1, 0], [0, 0, 1]] if kehrt else EINS, tx=350 - 320 - tx if kehrt else tx, ty=140 - 80 - ty if kehrt else ty, kehrt=kehrt, neben=[], notizen=[], **k)
blech = lambda *l: dict(name='Blech', L=350.0, B=140.0, T=T, platte='OP1', l=list(l))


def rechne(lagen, nr=0, plan=None):
    aus = Path(tempfile.mkdtemp())
    p = copy.deepcopy(plan) if plan else dict(name='Streifen', material=dict(name='Messing', profil='messing'), unterlage='platte')
    return C.durchlauf(dict(p, lagen=lagen, lage_nr=nr), False, aus)


def geht_nicht(lagen, nr=0):
    try:
        rechne(lagen, nr)
    except C.PlanFehler as e:
        return str(e)
    return ''


# ---- what does not suffice is stated in dimensions
ist('ohne Verschieben ragt es hinaus', 'mehr' in geht_nicht(blech(lage(-15), lage(-20))) and 'Lage 2 ragt das Teil rechts' in geht_nicht(blech(lage(-15), lage(-20))), geht_nicht(blech(lage(-15), lage(-20))))
ist('zu weit geschoben: dazwischen bleibt ein Streifen', 'bleibt ein Streifen' in geht_nicht(blech(lage(-15), lage(-15 - 320, tx=12))) or 'ragt' in geht_nicht(blech(lage(-15), lage(-335))), geht_nicht(blech(lage(-15), lage(-335))))
ist('quer dazu muss jede Lage alles erreichen', 'Lage 2 kommt die Fräse hinten nicht weit genug' in geht_nicht(blech(lage(-15), lage(-60, y=100))), geht_nicht(blech(lage(-15), lage(-60, y=100))))


def nachfahren(dateien, h0, res, umgedreht):
    """every file on the same sheet, in the dimensions of the first layer; cone and cylinder from the formula"""
    for d in dateien:
        i, w = d['info'], d['w']
        x, y, z, a = (np.asarray(i[k], float) for k in ('_x', '_y', '_z', '_art'))
        if umgedreht:
            x, y = 350 - x, 140 - y
        r = w['d'] / 2
        n = int(r / res) + 1
        jj, ii = np.mgrid[-n:n + 1, -n:n + 1]
        ab = np.hypot(ii, jj) * res
        m = ab <= r
        jj, ii, form = jj[m], ii[m], (np.maximum(ab[m] - w['spitze'] / 2, 0) if w.get('winkel') else np.zeros(int(m.sum())))
        for s in np.nonzero(a == 1)[0]:
            k = max(1, int(math.ceil(math.hypot(x[s + 1] - x[s], y[s + 1] - y[s]) / res)))
            for t in np.arange(k + 1) / k:
                J, I = np.round((y[s] + (y[s + 1] - y[s]) * t + 10) / res).astype(int) + jj, np.round((x[s] + (x[s + 1] - x[s]) * t + 20) / res).astype(int) + ii
                g = (J >= 0) & (J < h0.shape[0]) & (I >= 0) & (I < h0.shape[1])
                np.minimum.at(h0, (J[g], I[g]), z[s] + (z[s + 1] - z[s]) * t + form[g])
    return h0


for name, l in (('verschoben', blech(lage(-15), lage(-60))), ('flach gedreht', blech(lage(-15), lage(-15, kehrt=True)))):
    g, _ = rechne(l)
    p = C.rein(g.plan)
    p.pop('lagen'), p.pop('lage_nr', None)
    arten = [o['art'] for o in p['operationen']]
    ist(name + ': ein Plan fürs Ganze, die Nut macht der Fasenfräser', 'kerben' in arten and 'rundungen' not in arten and next(o['werkzeug'] for o in p['operationen'] if o['art'] == 'kerben') == 'fase_90', arten)
    ist('keine Sperre', not [f for f in g.funde if f['stufe'] == 'stopp'], g.funde)
    n = g.naht[0]
    ist('die Naht liegt neben Nut, Loch und Senkung', all(abs(n - 12 - q) > um for q, um in ((NUT, 4), (60, 12), (150, 7))), n)
    res = .2
    hoch, stege = np.zeros((int(160 / res), int(390 / res))), g.stege_da
    for nr in (1, 2):
        e, dateien = rechne(l, nr, p)
        vx, vy = e.versatz
        x, y = ([v for d in dateien for v in d['info'][k]] for k in ('_x', '_y'))
        ist('Lage %d bleibt in ihrem Bereich' % nr, job.X_MIN_MITTE - .01 <= min(x) + vx and max(x) + vx <= job.X_MAX_MITTE + .01 and job.Y_MIN_MITTE - .01 <= min(y) + vy and max(y) + vy <= job.Y_MAX_MITTE + .01, min(x) + vx, max(x) + vx)
        ist('auf ihrer Seite der Naht', (max(x) < e.lagen_grenze()[0] + 3 if nr == 1 or l['l'][1]['kehrt'] else min(x) > e.lagen_grenze()[0] - 3), min(x), max(x), e.lagen_grenze())
        ist('und ohne Sperre', not [f for f in e.funde if f['stufe'] == 'stopp'], e.funde)
        P = e.antasten(e.R, {d['datei']: d['info'] for d in dateien})
        ist('angetastet wird auf Blech, das noch da ist', P is not None and 0 < P[0] < 350 and 0 < P[1] < 140 and e.S[tuple(e.rs.zelle(*P)[::-1])] > -.01 and job.X_MIN_MITTE < P[0] + vx < job.X_MAX_MITTE, P)
        nachfahren(dateien, hoch, res, bool(l['l'][nr - 1]['kehrt']))
    # the shape from the formula, in millimeters of the sheet
    X, Y = np.meshgrid(np.arange(hoch.shape[1]) * res - 20 - 12, np.arange(hoch.shape[0]) * res - 10 - 30)
    im = (X > .4) & (X < 319.6) & (Y > .4) & (Y < 79.6)
    soll = np.minimum(0, np.maximum(-1.5, np.abs(X - NUT) - h - 1.5))
    rl, rs = np.hypot(X - 60, Y - 40), np.hypot(X - 150, Y - 40)
    soll = np.where(rs < 4.6, np.minimum(soll, np.maximum(-1, rs - 4.6)), soll)
    frei = (rl < 10.4) | (rs < 3.4)
    eben = im & ~frei & ((np.abs(X - NUT) > 2.3) & (rs > 5.2) | (np.abs(X - NUT) < .06))
    ist('auf den ebenen Flächen nirgends zu tief, an den Schrägen höchstens so viel, wie das Raster hier unscharf ist', float((soll - hoch)[eben].max()) < .08 and float((soll - hoch)[im & ~frei].max()) < 1.2 * res + .03, float((soll - hoch)[eben].max()), float((soll - hoch)[im & ~frei].max()))
    nut = im & (np.abs(X - NUT) < 1.6)
    ist('die Falznut ist bis auf den Grund da', float((hoch - soll)[nut].max()) < .3 * res + .09, float((hoch - soll)[nut].max()))
    rand = (np.minimum(np.minimum(X, 320 - X), np.minimum(Y, 80 - Y)) < -.4) & (np.minimum(np.minimum(X, 320 - X), np.minimum(Y, 80 - Y)) > -2.4)
    steg = np.zeros_like(rand)
    for q in stege:
        steg |= np.hypot(X + 12 - q['x'], Y + 30 - q['y']) < q['breite'] / 2 + 3
    ist('rundherum ist es durch, auch an der Naht', float((hoch[rand & ~steg] < -T).mean()) > .999, float((hoch[rand & ~steg] < -T).mean()))
    ist('nur an den Stegen hängt es noch', any((hoch[rand & (np.hypot(X + 12 - q['x'], Y + 30 - q['y']) < 1.0)] > -1.6).any() for q in stege), len(stege))

# ---- the start of a loop: never such that the plunge goes through a tab
k = np.linspace(0, 2 * math.pi, 801)[:-1]
ring = np.column_stack([10 * np.cos(k), 10 * np.sin(k)])
frei = np.abs(np.degrees(k) - 225) > 10
i = cam_mass.anfang(ring, frei, 4.0)
ist('auf den letzten vier Millimetern davor steht kein Steg', all(frei[(i - q) % 800] for q in range(int(4 / (20 * math.pi / 800)))) and abs(math.degrees(k[i]) - 225) < 40, math.degrees(k[i]))
ist('ohne Steg vorn links', abs(math.degrees(k[cam_mass.anfang(ring, np.ones(800, bool), 4.0)]) - 225) < 1)
l = cam_mass.offene(np.concatenate([np.degrees(k) % 180 > 60, [True]]))
ist('offene Stücke laufen in der Richtung des Umlaufs', len(l) == 2 and all((np.diff(q) % 800 == 1).all() for q in l), [len(q) for q in l])
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(bool(schlecht))

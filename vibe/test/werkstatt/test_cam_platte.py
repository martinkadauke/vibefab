"""Cutting through on the sacrificial board: through everywhere, nowhere deeper than needed and never more than 2 mm into the MDF. Small parts, made-up height maps, computed with the real runner.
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
import cam_lauf as C
from vibemill import opferplatte
from vibemill.app import hoehenkarte

C.STILL.append(1)
schlecht = 0
os.chdir(tempfile.mkdtemp())


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *mehr, flush=True)


teil = cq.Workplane('XY').box(80, 50, 8, centered=False).cut(cq.Workplane('XY', origin=(20, 25, -1)).circle(6).extrude(20))
cq.exporters.export(teil, 'teil.stl', tolerance=.05)
karte = lambda f: dict(zeit='x', punkte=[[x, y, round(f(x, y), 4)] for x in range(6, 300, 22) for y in range(6, 200, 22)])
brett = dict(L=160.0, B=120.0, T_min=8.2, T_max=8.4)


def plan(mdf=None, halten='stege', **k):
    p = dict(name='Test', material=dict(name='Eiche', profil='holz'), unterlage='platte', brett=dict(brett), operationen=[], **({'mdf': mdf} if mdf else {}))
    neu = C.durchlauf(dict(p, operationen=[]), False, Path('aus'))[0].plan          # (the proposal: its steps)
    q = C.rein(neu)
    next(o for o in q['operationen'] if o['art'] == 'freischneiden').update(halten=halten)
    q.update(k)
    return q


def tiefe(l, dateien, mdf):
    """(shallowest, deepest) point of the average against the underside of the thickest board, deepest against that of the thinnest"""
    H = hoehenkarte.hoehe_fn(mdf) if mdf else lambda x, y: 0.0
    P, aus = l.antasten(l.R, {d['datei']: d['info'] for d in dateien}), []
    for d in dateien:
        i = d['info']
        x, y, z, a = (np.asarray(i[k], float) for k in ('_x', '_y', '_z', '_art'))
        for n in np.nonzero((a == 1) & (np.maximum(z[:-1], z[1:]) < l.boden + .02))[0]:
            for f in np.linspace(0, 1, max(2, int(np.hypot(x[n + 1] - x[n], y[n + 1] - y[n]) / 3))):
                u, v = x[n] + (x[n + 1] - x[n]) * f, y[n] + (y[n + 1] - y[n]) * f
                aus.append(-min(z[n], z[n + 1]) + H(u, v) - H(*P))
    return min(aus) - l.Tmax, max(aus) - l.Tmin, P


Path('aus').mkdir()
opferplatte.eingetragen = lambda *a, **k: dict(name='MDF', dicke_mm=17.9, sperren=[])
for name, f in (('eben', lambda x, y: 0.0), ('rechts höher', lambda x, y: (x - 60) * .004), ('hinten tiefer', lambda x, y: -.35 * max(0, y - 50) / 60), ('Beule am Antasten', lambda x, y: .3 * np.exp(-((x - 12) ** 2 + (y - 12) ** 2) / 900.0))):
    m = karte(f)
    l, d = C.durchlauf(plan(m), False, Path('aus'))
    von, bis, P = tiefe(l, d, m)
    ist('%s: überall durch' % name, von > .05, 'flachste Stelle %.2f' % von)
    ist('%s: nicht tiefer als nötig' % name, von < .2, 'tiefste %.2f, gesagt %.2f, angetastet %s' % (bis, l.mdf['bis'], P))
    ist('%s: gesagt wie gerechnet' % name, abs(bis - l.mdf['bis']) < .06 and l.mdf['karte'], l.mdf)
    ist('%s: nichts zu melden' % name, not [q for q in l.funde if q['kenn'].startswith('mdf')])
l, d = C.durchlauf(plan(), False, Path('aus'))
ist('nicht vermessen: 0,4 mm', abs(l.boden + 8.8) < 1e-6 and not l.mdf['karte'], l.mdf)
ist('und es steht dabei', [q['stufe'] for q in l.funde if q['kenn'] == 'mdf_karte'] == ['hinweis'])
wild = karte(lambda x, y: .024 * (x - 80))
l, d = C.durchlauf(plan(wild), False, Path('aus'))
ist('viel zu schief: gesperrt', [q['stufe'] for q in l.funde if q['kenn'] == 'mdf'] == ['stopp'], [q['text'] for q in l.funde if q['kenn'] == 'mdf'])
l, d = C.abhilfen(l, d, Path('aus'), 0, 9e9)
tun = [q.get('tun') for q in l.funde if q['kenn'] == 'mdf']
ist('mit einem Knopf, der hilft', bool(tun and tun[0]), tun)
l, d = C.durchlauf(plan(karte(lambda x, y: .3), halten='haut'), False, Path('aus'))
ist('Haut bleibt Haut', abs(l.boden + 8.2 - .5) < 1e-6 and l.mdf is None, l.boden)
q = plan(karte(lambda x, y: (x - 60) * .004), unterlage='bett')
l, d = C.durchlauf(q, False, Path('aus'))
ist('auf dem schwarzen Bett nie tiefer als das Brett', l.boden == -8.2 and l.mdf is None, l.boden)
kurz = C.fraeser('holz')
C.fraeser = lambda profil: {k: dict(v, l=9.6) if v.get('typ', 'flach') == 'flach' else v for k, v in kurz.items()}
try:
    C.durchlauf(plan(karte(lambda x, y: -.35 * max(0, y - 50) / 60)), False, Path('aus'))
    ist('zu kurzer Fräser wird gemerkt', False)
except C.PlanFehler as e:
    ist('zu kurzer Fräser wird gemerkt', 'reicht nur' in str(e), e)
print('\n%s' % ('alles gut' if not schlecht else '%d Fehler' % schlecht))
sys.exit(1 if schlecht else 0)

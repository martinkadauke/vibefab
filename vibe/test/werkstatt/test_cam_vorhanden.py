"""A part that already exists (e.g. a bamboo lid that stays as it is): nothing is cut out, only what is new is milled, laser engravings from the design are put in place, and the zero point comes from the fixture in the design. Uses built bodies and the real runner. Run with $BOARD_CAD_PYTHON, code in $VIBE_WORK."""
import json
import os
import re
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

C.STILL.append(1)
schlecht, BILDER = 0, os.environ.get('BILDER')
os.chdir(tempfile.mkdtemp())


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *mehr, flush=True)


# the lid: a disc with a stopper below and a broken edge, five square steps let into its top, as in the design
deckel = cq.Workplane('XY').circle(40).extrude(11.9).union(cq.Workplane('XY', origin=(0, 0, 11.9)).circle(46).workplane(offset=4).circle(49.6).loft()).union(cq.Workplane('XY', origin=(0, 0, 15.9)).circle(49.6).extrude(6).faces('>Z').chamfer(1.7))
for i, (dx, dy) in enumerate([(0, 0), (0.7, 0.5), (0.2, 1.2), (-0.5, 0.9), (0.1, 0.3)]):
    deckel = deckel.cut(cq.Workplane('XY', origin=(dx, dy, 21.9 - .4 * (i + 1))).rect(36 - 7 * i, 36 - 7 * i).extrude(5).edges('|Z').fillet(.5))
cq.exporters.export(deckel, 'teil.stl', tolerance=.02, angularTolerance=.1)


def gravur(name, *formen):          # (a thin body on the top: its upper faces, as the server hands them over)
    tri = []
    for x, y, a, b in formen:
        z = 21.95
        p = [(x - a / 2, y - b / 2, z), (x + a / 2, y - b / 2, z), (x + a / 2, y + b / 2, z), (x - a / 2, y + b / 2, z)]
        tri += [[p[0], p[1], p[2]], [p[0], p[2], p[3]]]
    return dict(teil=name, name=name.title(), tri=tri)


balken = gravur('quadrat', (0, 24, 30, 2.4), (0, -24, 30, 2.4), (24, 0, 2.4, 30), (-24, 0, .36, 30))
spannt = dict(r=[[1, 0, 0], [0, 1, 0], [0, 0, 1]], x=83.29, y=54.94, platte='OP1', hoch=5.0, halter='Grundkörper der Halterung', neben=[dict(name='Grundkörper der Halterung', box=[-25, -20, 125, 119], hoch=-3.2)],
              notizen=dict(teil=['Reihenfolge: fräsen, leicht schleifen, lasern, ölen.'], halter=['4 Schrauben M5 × 30']))
BAMBUS = dict(holz='Bambus', s=.55, f=1000, quelle='geschätzt', geschaetzt='Birke')
plan = lambda **k: json.loads(json.dumps(dict(dict(name='Bambusdeckel', material=dict(name='Bambus', profil='holz'), unterlage='platte', brett=dict(selbst=True), spannt=spannt, gravuren=[balken], laser=BAMBUS), **k)))

aus = Path('aus')
aus.mkdir()
C.schreib(aus / '../plan.json', plan())
C.main('plan.json', 'aus', 'voll')
e = json.loads((aus / 'ergebnis.json').read_text(encoding='utf-8'))
print('     ', {k: e.get(k) for k in ('ok', 'geprueft', 'fehler', 'minuten', 'sekunden')}, [(d['datei'], d['minuten']) for d in e.get('dateien') or []])
for f in e['funde']:
    print('     ', f['stufe'], f['text'], f.get('roh') or '')
print('     ', e.get('pruefung') and {k: e['pruefung'][k] for k in ('ok', 'ergebnis', 'fehler', 'vergleich', 'zier')})
ist('gerechnet und geprüft', bool(e.get('ok') and e.get('geprueft')))
o = {q['art']: q for q in e['plan']['operationen']}
ist('nichts wird ausgeschnitten', 'freischneiden' not in o, list(o))
w = e['operationen'][o['schlichten']['id']]
ist('der 1-mm-Fräser, weil die Ecken 0,5 mm rund sind', w['d'] == 1.0, w['werkzeug'], w)
ist('der dünne Fräser bekommt nirgends mehr, als er darf', max(q['last'] for q in e['operationen'].values()) < 1.5 and not any('auf einmal' in f['text'] for f in e['funde']), {k: (q['d'], q['last'], q['minuten']) for k, q in e['operationen'].items()})
ist('so tief wie die Stufen', abs(max(q['tiefe'] for q in e['operationen'].values() if q['werkzeug'] != 'laser') - 2.0) < .03)
ist('erst fräsen, dann lasern', [d['werkzeug'] == 'laser' for d in e['dateien']] == [False] * (len(e['dateien']) - 1) + [True])
nc = {d['datei']: C.bahn.lesen(aus / d['datei']) for d in e['dateien']}
mitte = np.array([49.6, 49.6])
for n, i in nc.items():
    x, y, z, a = (np.asarray(i[k], float) for k in ('_x', '_y', '_z', '_art'))
    m = a == (2 if 'laser' in n else 1)
    u, v = x[1:][m] - mitte[0], y[1:][m] - mitte[1]
    if 'laser' in n:
        ist('gelasert wird nur, wo gezeichnet ist', bool((np.maximum(np.abs(u), np.abs(v)) < 25.6).all() and (np.maximum(np.abs(u), np.abs(v)) > 14.5).all()), n, round(float(np.abs(u).max()), 2))
    else:
        ist('gefräst wird nur im Quadrat, der Rand bleibt', bool((np.maximum(np.abs(u), np.abs(v)) < 19.5).all()), n, round(float(max(np.abs(u).max(), np.abs(v).max())), 2))
blatt = json.loads((aus / 'einrichten.json').read_text(encoding='utf-8'))
ist('der Nullpunkt kommt aus dem Entwurf', all('Versatz X 83.29 / Y 54.94' in b['origin'] for b in blatt['dateien'].values()) and C.verfahrweg.versatz_aus(next(iter(blatt['dateien'].values()))['origin']) == (83.29, 54.94))
P = blatt['antaststelle']
r, q = float(np.hypot(P[0] - 49.6, P[1] - 49.6)), max(abs(P[0] - 49.6), abs(P[1] - 49.6))
ist('angetastet auf der Oberfläche, nicht auf der Fase und nicht in den Stufen', r < 47 and q > 19, P, round(r, 1))
md = (aus / 'EINRICHTEN.md').read_text(encoding='utf-8')
ist('die Anleitung passt dazu', all(t in md for t in ('schon da', 'Grundkörper der Halterung', 'leicht schleifen', 'M5 × 30', *nc)) and 'L-Winkel an Anker 1' not in md and 'Doppelklebeband' not in md)
if BILDER:
    for f in ('pruefung.png', 'aufspannung.png', 'simulation.png'):
        if (aus / f).is_file():
            (Path(BILDER) / f).write_bytes((aus / f).read_bytes())
    (Path(BILDER) / 'EINRICHTEN.md').write_text(md, encoding='utf-8')

# turned in its holder by 30 degrees: the steps and the words turn with it
c, s = np.cos(np.radians(30)), np.sin(np.radians(30))
l, d = C.durchlauf(plan(spannt=dict(spannt, r=[[c, -s, 0], [s, c, 0], [0, 0, 1]])), False, aus)
z = next(iter(l.zier.values()))
k = np.array([p.centroid.coords[0] for p in z['flaechen']]) - np.array([l.L / 2, l.B / 2])
ist('gedreht eingespannt: alles dreht sich mit', abs(l.dz - 30) < .01 and any(np.hypot(*(p - np.array([-24 * s, 24 * c]))) < .1 for p in k), l.dz, k.round(1).tolist())
# something stands in the way of the bit
l, d = C.durchlauf(plan(spannt=dict(spannt, neben=[dict(name='Backe', box=[30, 60, 45, 75], hoch=1.0)])), False, aus)
ist('was höher steht, wird gemeldet', any(f['stufe'] == 'stopp' and 'Backe' in f['text'] for f in l.funde), [f['text'] for f in l.funde if f['stufe'] == 'stopp'])
# only words, nothing to mill; and nothing at all
cq.exporters.export(cq.Workplane('XY').circle(30).extrude(8), 'teil.stl', tolerance=.02)
flach = dict(balken, tri=[[[x, y, 8.05] for x, y, _ in t] for t in gravur('q', (0, 0, 20, 5))['tri']])
l, d = C.durchlauf(plan(gravuren=[flach]), False, aus)
ist('nur Gravur: nur ein Laserjob', [q['werkzeug'] for q in d] == ['laser'])
try:
    C.durchlauf(plan(gravuren=[]), False, aus)
    ist('nichts zu tun wird gesagt', False)
except C.PlanFehler as ex:
    ist('nichts zu tun wird gesagt', 'nichts zu fräsen' in str(ex), str(ex))
# the same words on a part that is cut out of a board: burnt first, at their place on the part
cq.exporters.export(cq.Workplane('XY').box(90, 60, 10, centered=(True, True, False)), 'teil.stl', tolerance=.02)
schild = dict(balken, tri=[[[x, y, 10.05] for x, y, _ in t] for t in gravur('q', (-20, 10, 20, 5))['tri']])
l, d = C.durchlauf(dict(plan(gravuren=[schild]), brett=dict(L=160., B=120., T_min=10., T_max=10.), spannt=None), False, aus)
q = next(iter(l.zier.values()))['flaechen'][0].centroid
ist('auf einem Teil aus dem Brett: zuerst gelasert, an seiner Stelle', d[0]['werkzeug'] == 'laser' and abs(q.x - l.px - 25) < .1 and abs(q.y - l.py - 40) < .1, [x['werkzeug'] for x in d], (round(q.x - l.px, 1), round(q.y - l.py, 1)))
print('ALLES GUT' if not schlecht else 'FEHLER: %d' % schlecht)
sys.exit(1 if schlecht else 0)

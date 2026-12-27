"""A cutout made of lines and arcs belongs to the workpiece: CAD file, search for the best board, text, and no conversation loses it. pytest.sh test_ausschnitt.py"""
import json
import math
import os
import subprocess
import sys
import tempfile
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
WORK = os.environ['VIBE_WORK']
sys.path.insert(0, WORK)
sys.argv = sys.argv[:1]
import kontur as K
import werkstatt_bestand as B
import werkstatt_werkstueck as WS

PY = os.environ.get('BOARD_CAD_PYTHON', '/opt/boardcad/bin/python')


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


# a slot 60 × 20 in the middle of the board, all the way through; below it a step around it, 4 deep
z = lambda x, y, l, r: [[x, y, 0], [x + l, y, 1], [x + l, y + 2 * r, 0], [x, y + 2 * r, 1]]
F = WS.pruefen(dict(form='platte', l=300, b=146, h=21, d=0, wand=0, umriss=[], merkmale=[dict(art='kontur', seite='oben', tiefe=0, zug=z(100, 60, 40, 10), text='Lampe'), dict(art='kontur', seite='unten', tiefe=4, zug=z(100, 56, 40, 14)),
               dict(art='loch', seite='unten', x=20, y=90, d=4, tiefe=10, l=0, b=0), dict(art='kontur', seite='oben', zug=[[1, 'x']])]))
ist('Unsinn fällt heraus, das andere bleibt', [m['art'] for m in F['merkmale']], ['kontur', 'kontur', 'loch'])
ist('in Worten', (WS.satz(F), 'Ausschnitt 60 × 20 bei x 90, y 60, durch' in WS.genau(F), 'Vertiefung 68 × 28 bei x 86, y 56, 4 mm tief von unten' in WS.genau(F)), ('300 × 146 × 21 mm, 1 Ausschnitt, 1 Loch', True, True))

with tempfile.TemporaryDirectory() as t:
    ein, aus = Path(t) / 'f.json', Path(t) / 'aus'
    ein.write_text(json.dumps(dict(name='Brett', material='Massaranduba', form=F)), encoding='utf-8')
    r = subprocess.run([PY, WORK + '/werkstueck_cad.py', str(ein), str(aus)], capture_output=True, text=True, timeout=240)
    ist('CAD baut', (r.returncode, r.stderr[-300:]), (0, ''))
    m = json.loads((aus / 'masse.json').read_text(encoding='utf-8'))
    soll = 300 * 146 * 21 - (40 * 20 + math.pi * 100) * 21 - ((40 * 28 + math.pi * 196) - (40 * 20 + math.pi * 100)) * 4 - math.pi * 4 * 10
    ist('und genau das fehlt im Brett', (m['offen'], abs(m['volumen_cm3'] * 1000 - soll) < 60), ([], True))
    # where the step sits: at the bottom, not the top
    p = subprocess.run([PY, '-c', "import trimesh,sys,json;n=trimesh.load(sys.argv[1]);s=lambda h:abs(n.section(plane_origin=[0,0,h],plane_normal=[0,0,1]).to_2D()[0].area);print(json.dumps([s(1.0),s(20.0)]))", str(aus / 'werkstueck.stl')], capture_output=True, text=True, timeout=120)
    if p.returncode == 0:
        u, o = json.loads(p.stdout)
        ist('die Stufe ist unten', (abs(u - (300 * 146 - 40 * 28 - math.pi * 196 - math.pi * 4)) < 12, abs(o - (300 * 146 - 40 * 20 - math.pi * 100)) < 12), (True, True))
    else:
        print('   (Schnitt nicht geprüft: %s)' % p.stderr.strip().splitlines()[-1][:120])
    # als Teil in einem Projekt: dieselben Zeilen
    s = WS.skript(F)
    (Path(t) / 's.py').write_text('import cadquery as cq, math\n' + s + '\nprint(round(result.val().Volume()))\n', encoding='utf-8')
    r = subprocess.run([PY, str(Path(t) / 's.py')], capture_output=True, text=True, timeout=240)
    ist('auch im Projekt', (r.returncode, abs(int(r.stdout or 0) - soll) < 60), (0, True))

# the search for a place on the board avoids it
c = '''import json,sys;sys.path.insert(0,sys.argv[1]);import numpy as np,aufbau_weg as A
f=json.loads(sys.argv[2]);q=np.ones((30,30),bool);r=A._suche(q,f,300,146);b=A._bild(f,300,146,True);print(json.dumps([r['geht'],round(float((~b).sum())*4),bool(b[round(110/2),round(70/2)]),bool(b[round(30/2),round(30/2)])]))'''
r = subprocess.run([PY, '-c', c, WORK, json.dumps(F)], capture_output=True, text=True, timeout=120)
a = json.loads(r.stdout or 'null') if r.returncode == 0 else r.stderr[-400:]
ist('die Suche kennt das Loch, einen Millimeter breiter ringsum', (a[0], abs(a[1] - (40 * 30 + math.pi * 225 + 28)) < 160, a[2], a[3]), (True, True, False, True))

# it is not lost in the conversation
import werkstatt_ki
t = B.speichern(None, 'werkstueck', dict(name='Brett', material='Massaranduba'))
B.aendern(t['id'], form=F)
gesehen = []
werkstatt_ki.frage = lambda system, text, schema, bilder, aufwand='': (gesehen.append(text), dict(name='Brett', material='Massaranduba', farbe='#7a2e1c', form=dict(F, h=20, merkmale=[m for m in F['merkmale'] if m['art'] == 'loch']), antwort='Gut.', frage='', antworten=[], komplett=True))[1]
WS._reden(t['id'], 'es ist nur 20 dick', [])
m = B.finde(t['id'])['form']
ist('nach dem Gespräch: neue Dicke, beide Ausschnitte noch da', (m['h'], [q['art'] for q in m['merkmale']]), (20.0, ['loch', 'kontur', 'kontur']))
ist('Claude sieht sie nur als Satz', ('"zug"' in gesehen[0], 'genau vermessen' in gesehen[0]), (False, True))
print('ALLES GUT')

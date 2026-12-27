"""What the agent receives to read when the user circles something in the 3D view. Uses a copy of the data; nothing goes out. pytest.sh test_einkreisen.py"""
import os
import sys

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import cad_history as cad
import werkstatt_edit as E
import werkstatt_stufe as ST


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


# ---- Abstand eines Punkts von einem Dreieck: innen, an einer Kante, an einer Ecke
D = ([0, 0, 0], [10, 0, 0], [0, 10, 0])
ist('über der Fläche', round(E._dreieck([2, 2, 3], *D), 6), 9)
ist('neben einer Kante', round(E._dreieck([5, -4, 0], *D), 6), 16)
ist('neben der schrägen', round(E._dreieck([10, 10, 0], *D), 6), 50)
ist('hinter einer Ecke', round(E._dreieck([-3, -4, 0], *D), 6), 25)
gesagt = []
ST.send = lambda db, pid, text, stufe: gesagt.append((text, stufe)) or dict(id=1)
cad.rev = lambda db, pid, r=None: (7, dict(parts=dict(topf=dict(name='Topf'), fuss=dict(name='Fuß'), griff=dict(name='Griff'))))
f = lambda z, n: dict(kind='PLANE', ln=n, axis='+Z' if n[2] > 0 else '-Z', lp=[5, 5, z], area=100, size=[10, 10], tw=[0, 0, z, 10, 0, z, 0, 10, z, 10, 10, z], ti=[0, 1, 2, 1, 3, 2], edges=[])
T = dict(faces=[f(0, [0, 0, -1]), f(20, [0, 0, 1])], edges=[], verts=[], frame=None, name='Topf', master='topf', rev=7)
E.topo = lambda db, pid, key, rev=None: T if key == 'topf' else (_ for _ in ()).throw(ValueError('keine eigene Form'))
E._local = lambda t, w: w
E._plane = lambda f: dict(origin=f['lp'])
E._dazu = lambda pid, ids, ohne=(): ['', 'Dazu: ' + ','.join(i for i in ids or [] if i not in ohne)]
B = 'b' * 20
E.frage(None, 'p', dict(text='Hier drei Rippen', rev=7, dateien=[B, 'c' * 20], stift=[dict(bild=B, striche=[
    dict(kreis=True, teile=[dict(id='topf', orte=[[2, 2, 20.1], [3, 3, 19.9], [4, 1, 20], [1, 1, .1]])], neben=[dict(id='fuss')]),
    dict(kreis=True, teile=[dict(id='griff', ganz=True), dict(id='gibtsnicht', ganz=True)]), dict(teile=[dict(id='fuss', orte=[[1, 2, 3], [4, 5, 6]])]), dict(kreis=True, teile=[])]), 'Unsinn']))
t, stufe = gesagt[0]
print('\n'.join('    ' + z[:170] for z in t.split('\n')))
ist('seine Worte zuerst, als CAD-Runde', (t.split('\n')[0], stufe), ('Hier drei Rippen', 'cad'))
ist('das Bild mit den Strichen', 'Eintrag ' + B in t and '/media/' + B in t)
ist('die meisten Punkte liegen oben', t.index('+Z') < t.index('-Z') and '75 %' in t)
ist('ganz eingekreist heißt das ganze Teil', '`griff` „Griff“' in t and 'gibtsnicht' not in t)
ist('ein Teil ohne eigene Form: der Bereich', 'Strich 3, eine Stelle an `fuss`' in t and 'x 1 bis 4' in t)
ist('neben allem', 'freien Stelle' in t)
ist('was nur gestreift wurde', 'angeschnitten, wohl nicht gemeint: `fuss`' in t)
ist('das Bild steht nicht zweimal da', 'Dazu: ' + 'c' * 20 in t)
print('ALLES GUT')

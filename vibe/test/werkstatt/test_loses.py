"""A model that only lies in the folder (.stl, .3mf, .step) becomes the shape of its project: everything where it stands, in millimetres.  CAD=1 pytest.sh test_loses.py"""
import json
import os
import struct
import sys
import tempfile
import zipfile
from pathlib import Path

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import ablage_form as L
import archiv_netz as N
import numpy as np


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


ECKEN = np.array([[x, y, z] for x in (0, 1) for y in (0, 1) for z in (0, 1)], float)
FLAECHEN = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1), (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
T = Path(tempfile.mkdtemp())


def lauf(datei):
    z = Path(tempfile.mkdtemp())
    L.main(str(datei), str(z))
    t = json.loads((z / 'teile.json').read_text(encoding='utf-8'))
    ist('%s: jede Datei da' % datei.name, all((z / x['file']).is_file() for x in t))
    return t, z


# an STL is one body and keeps its place and size
v = ECKEN * [30, 20, 10] + [5, 0, 0]
tri = v[np.array(FLAECHEN)]
a = np.zeros(12, np.dtype([('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')]))
a['v'] = tri
(T / 'Becher.stl').write_bytes(b'\0' * 80 + struct.pack('<I', 12) + a.tobytes())
t, z = lauf(T / 'Becher.stl')
ist('stl: ein Körper, benannt wie die Datei', [(x['name'], x['box']) for x in t], [('Becher', [5.0, 0.0, 0.0, 35.0, 20.0, 10.0])])
ist('stl: lesbar', len(N.stl(z / t[0]['file'])), 12)

# a 3mf with two things, the second one moved: both where they stand
netz = lambda nr, s: '<object id="%d" type="model" name="%s"><mesh><vertices>%s</vertices><triangles>%s</triangles></mesh></object>' % (
    nr, 'Teil %d' % nr, ''.join('<vertex x="%g" y="%g" z="%g"/>' % tuple(p * s) for p in ECKEN), ''.join('<triangle v1="%d" v2="%d" v3="%d"/>' % f for f in FLAECHEN))
with zipfile.ZipFile(T / 'zwei.3mf', 'w') as q:
    q.writestr('3D/3dmodel.model', '<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>' + netz(1, 10) + netz(2, 4)
               + '</resources><build><item objectid="1"/><item objectid="2" transform="1 0 0 0 1 0 0 0 1 50 0 0"/></build></model>')
t, z = lauf(T / 'zwei.3mf')
ist('3mf: beide, wo sie stehen', sorted(x['box'] for x in t), [[0.0, 0.0, 0.0, 10.0, 10.0, 10.0], [50.0, 0.0, 0.0, 54.0, 4.0, 4.0]])

# a STEP file in millimetres
import cadquery as cq
cq.exporters.export(cq.Workplane().box(40, 10, 6, centered=False), str(T / 'Klotz.step'))
t, z = lauf(T / 'Klotz.step')
ist('step: Maße stimmen', [x['box'] for x in t], [[0.0, 0.0, 0.0, 40.0, 10.0, 6.0]])
print('ALLES GUT')

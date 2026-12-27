"""vibeFab: a loose model file (.stl, .3mf, .step) as the shape of a whole project, for its photo and for the finger (werkstatt_ganzbild.ablagemodell). Runs in the CAD environment:

  ablage_form.py <file> <folder>     -> teil_<n>.stl in millimetres, everything where it lies in the file, and teile.json: [{file, name, farbe, stoff, box}]

A .3mf is read without slicing it: every object of its build where it stands, as Bambu Studio, PrusaSlicer or CAD programs write it. What stands for itself in an STL stays one body. A mesh finer than a picture can show is thinned."""
import json
import struct
import sys
from pathlib import Path

import numpy as np

import archiv_netz as N
import drei_form as D

FEIN, HOECHSTENS = 600_000, 60
FARBE = (.56, .60, .65)


def dreimf(pfad):
    """[(name, triangles)] of all that is to be built, on whichever plate, where it stands"""
    out = []
    for name, stuecke, r, t in N.aus_3mf(pfad, 0)[0]:
        for _, _, tri in stuecke:
            out.append((name, tri.reshape(-1, 3) @ r.T + t))
    return [(n, v.reshape(-1, 3, 3)) for n, v in out]


def step(pfad):
    import cadquery as cq
    form, out = cq.importers.importStep(str(pfad)), []
    for s in form.solids().vals() or form.vals():
        v, f = s.tessellate(.1, .2)
        v = np.array([[p.x, p.y, p.z] for p in v], float)
        if len(f):
            out.append(('', v[np.array(f)]))
    return out


def main(quelle, ziel):
    q, z, out = Path(quelle), Path(ziel), []
    e = q.suffix.lower()
    l = [('', N.stl(q))] if e == '.stl' else dreimf(q) if e == '.3mf' else step(q)
    l = sorted((x for x in l if len(x[1])), key=lambda x: -len(x[1]))
    if len(l) > HOECHSTENS:          # (a plate full of small things: what is left over becomes one body)
        l = [*l[:HOECHSTENS - 1], ('Weitere', np.concatenate([t for _, t in l[HOECHSTENS - 1:]]))]
    for n, (name, tri) in enumerate(l):
        v, i = np.unique(np.round(tri.reshape(-1, 3), 4), axis=0, return_inverse=True)
        v, i = D.duenner(v, i.reshape(-1, 3), max(20_000, FEIN // len(l)))
        a = np.zeros(len(i), np.dtype([('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')]))
        a['v'] = v[i]
        (z / ('teil_%03d.stl' % n)).write_bytes(b'\0' * 80 + struct.pack('<I', len(i)) + a.tobytes())
        out.append(dict(file='teil_%03d.stl' % n, name=name or q.stem, farbe=list(FARBE), stoff='kunststoff', box=[round(float(b), 2) for b in (*v.min(0), *v.max(0))]))
    (z / 'teile.json').write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])

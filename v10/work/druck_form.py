"""vibeFab: a print file as a scene for the photo studio (schaubild_szene.py): what lies on the plate when it is done, every filament its own body in its own colour. Runs in the CAD environment (numpy):

  druck_form.py <auftrag.json> <output dir>     {datei, platte, farben: ["#00AE42", …], stoffe: ["PETG", …], schicht, stl: {name: path} where the file holds no shape}
  -> teil_<n>.ply (millimetres, on the bed as they were printed), netze.json

The shapes come out of the file itself (archiv_netz.py). A file that has kept none (an export without its model) is read back from its own G-code, the same way as for the slicer (archiv_bahnen.py). A rougher method that closed every broken outline with a straight line was dropped: it left skins in holes such as eye sockets."""
import json
import sys
from pathlib import Path

import archiv_netz as N
import numpy as np

GRENZE = 2_500_000          # triangles: more than that is thinned out, a photo shows no more


def ply(pfad, tri):
    """one closed skin with shared corners, so that round things look round"""
    p = np.round(tri.reshape(-1, 3), 4).astype('<f4')
    v, f = np.unique(p.view([('', p.dtype)] * 3), return_inverse=True)
    v, f = v.view(p.dtype).reshape(-1, 3), f.reshape(-1, 3)
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 2] != f[:, 0])]
    kopf = 'ply\nformat binary_little_endian 1.0\nelement vertex %d\nproperty float x\nproperty float y\nproperty float z\nelement face %d\nproperty list uchar int vertex_indices\nend_header\n' % (len(v), len(f))
    a = np.zeros(len(f), dtype=[('n', 'u1'), ('i', '<i4', 3)])
    a['n'], a['i'] = 3, f
    Path(pfad).write_bytes(kopf.encode() + v.tobytes() + a.tobytes())
    return len(f)


def main():
    a, ziel = json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')), Path(sys.argv[2])
    ziel.mkdir(parents=True, exist_ok=True)
    farben, stoffe, je, woher = a.get('farben') or ['#8a9099'], a.get('stoffe') or [''], {}, 'form'
    try:
        roh = N.aus_stl(a['datei'], a['platte'], a['stl']) if a.get('stl') else N.aus_3mf(a['datei'], a['platte'])[0]
    except (KeyError, ValueError, IndexError):
        roh = []
    if not roh:
        import archiv_bahnen
        roh, woher = archiv_bahnen.aus_bahnen(a['datei'], a['platte'])[0], 'gcode'
    for t in roh:
        _, stuecke, r, ort = t[:4]
        alles = np.concatenate([s[2] for s in stuecke]).reshape(-1, 3) @ r.T
        tief = np.array([(alles[:, 0].min() + alles[:, 0].max()) / 2, (alles[:, 1].min() + alles[:, 1].max()) / 2, alles[:, 2].min()]) if a.get('stl') else np.array([0, 0, alles[:, 2].min() + ort[2]])
        for _, ext, tri in stuecke:
            q = tri @ r.T + (ort - tief if a.get('stl') else ort - np.array([0, 0, tief[2]]))
            je.setdefault(max(0, (ext or 1) - 1), []).append(q[:, ::-1] if np.linalg.det(r) < 0 else q)
    if not je:
        raise SystemExit('keine Teile')
    alle = np.concatenate([t.reshape(-1, 3) for l in je.values() for t in l])
    lo, hi = alle.min(0), alle.max(0)
    out = []
    for n, (f, l) in enumerate(sorted(je.items())):
        tri = np.concatenate(l)
        if len(tri) > GRENZE:
            raise SystemExit('zu fein')
        k = ply(ziel / ('teil_%d.ply' % n), tri)
        out.append(dict(datei='teil_%d.ply' % n, name='Filament %d' % (f + 1), rund=False, dreiecke=k, farbe=farben[f] if f < len(farben) else farben[0], stoff=stoffe[f] if f < len(stoffe) else stoffe[0], masse=[round(float(v), 2) for v in hi - lo]))
    (ziel / 'netze.json').write_text(json.dumps(dict(druck=True, schicht=float(a.get('schicht') or .2), teile=out, material='', titel=a.get('titel') or '', woher=woher, bahnen=3, lo=[round(float(v), 2) for v in lo], hi=[round(float(v), 2) for v in hi]), ensure_ascii=False), encoding='utf-8')
    print(json.dumps(dict(woher=woher, teile=len(out), dreiecke=sum(t['dreiecke'] for t in out), masse=out[0]['masse'])))


if __name__ == '__main__':
    main()

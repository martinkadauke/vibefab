"""vibeFab: what the door for other threads (werkstatt_mcp.py) needs from the CAD environment. Each a run of its own, JSON in and out:

  werkstatt_mcp_cad.py lesen <file> <auftrag.json>     a finished shape without source (STL, OBJ, PLY, 3MF, STEP) -> {teile: [{name, v, f, volume, mm, dicht}]}: the mesh as feature_cad.mesh writes it
  werkstatt_mcp_cad.py probe < {teil, proben}          does every slider hold at both of its ends? One build each, four at a time -> [{name, wert, mm | fehler}]
  werkstatt_mcp_cad.py step <file> < {teil}            the exact solid of a part, as a file to hand on
  werkstatt_mcp_cad.py modell <folder> <auftrag.json>  a whole model that was made elsewhere (werkstatt_uebernehmen.py), its bodies as STL in their places -> {teile: [{name, stoff, farbe, v, f, volume, mm, dicht}]}"""
import concurrent.futures
import copy
import json
import math
import sys
from pathlib import Path

import numpy as np

EINS = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
GRENZE = 400_000          # triangles of one part: beyond that the 3D view of a phone gets slow and nothing is gained


def drehung(rx, ry, rz):
    """as cad_history.resolve turns a part: about X, then Y, then Z, in degrees"""
    (cx, sx), (cy, sy), (cz, sz) = ((math.cos(math.radians(a)), math.sin(math.radians(a))) for a in (rx, ry, rz))
    return np.array([[cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx], [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx], [-sy, cy * sx, cy * cx]])


def netz(v, f):
    """points that lie on one another become one; triangles without area go"""
    v = np.round(np.asarray(v, float), 3) + 0.0
    v, wo = np.unique(v, axis=0, return_inverse=True)
    f = wo.reshape(-1)[np.asarray(f, np.int64)]
    f = f[(f[:, 0] != f[:, 1]) & (f[:, 1] != f[:, 2]) & (f[:, 0] != f[:, 2])]
    da, neu = np.unique(f, return_inverse=True)
    return v[da], neu.reshape(-1, 3)


def fertig(name, v, f, gross=10000):
    v, f = netz(v, f)
    if not len(f):
        raise ValueError('%s: keine Form darin.' % name)
    if len(f) > GRENZE:
        raise ValueError('%s ist zu fein: %d Dreiecke, höchstens %d. Vereinfache das Netz vorher.' % (name, len(f), GRENZE))
    a, b, c = (v[f[:, i]] for i in range(3))
    inhalt = float(np.einsum('ij,ij->i', a, np.cross(b, c)).sum()) / 6
    if inhalt < 0:          # (turned inside out)
        f, inhalt = f[:, ::-1], -inhalt
    mm = v.max(0) - v.min(0)
    if mm.min() <= 1e-3 or not np.isfinite(mm).all():
        raise ValueError('%s ist flach, kein Körper.' % name)
    if mm.max() > gross:
        raise ValueError('%s ist %d mm groß. Stimmt die Einheit? Alles ist in Millimetern; mit massstab lässt es sich umrechnen.' % (name, mm.max()))
    k = np.sort(np.concatenate([f[:, [0, 1]], f[:, [1, 2]], f[:, [2, 0]]]), axis=1)
    return dict(name=name, v=v.tolist(), f=f.tolist(), volume=round(inhalt, 5), mm=[round(float(x), 2) for x in mm], dicht=bool((np.unique(k, axis=0, return_counts=True)[1] == 2).all()))


def lesen(pfad, a):
    """a: {endung, name, einzeln, massstab, ort, drehung}. A file with several bodies is one part, or one for each of them (einzeln)"""
    e, name, stuecke = a['endung'], a.get('name') or 'Teil', []
    if e in ('step', 'stp'):
        import cadquery as cq
        for s in [s for w in cq.importers.importStep(str(pfad)).vals() for s in (w.Solids() or [w])]:
            p, d = s.tessellate(.08, .25)
            stuecke.append(('', np.array([q.toTuple() for q in p], float), np.array(d, np.int64)))
    else:
        import archiv_netz as A
        if e == '3mf':
            for n, teile, r, t in A.aus_3mf(pfad, None)[0]:
                d = np.concatenate([q[2] for q in teile]) @ r.T + t
                stuecke.append((n, d.reshape(-1, 3), np.arange(len(d) * 3).reshape(-1, 3)))
        elif e == 'stl':
            d = A.stl(pfad)
            stuecke.append(('', d.reshape(-1, 3), np.arange(len(d) * 3).reshape(-1, 3)))
        else:
            import trimesh
            t = trimesh.load(str(pfad), file_type=e, force='mesh')
            stuecke.append(('', np.asarray(t.vertices), np.asarray(t.faces)))
    stuecke = [s for s in stuecke if len(s[2])]
    if not stuecke:
        raise ValueError('In der Datei steckt kein Körper.')
    m = float(a.get('massstab') or 1) * drehung(*(a.get('drehung') or (0, 0, 0)))
    stuecke = [(n, v @ m.T + np.array(a.get('ort') or (0, 0, 0), float), f) for n, v, f in stuecke]
    if a.get('einzeln') and len(stuecke) > 1:
        return [fertig(n or '%s %d' % (name, i + 1), v, f) for i, (n, v, f) in enumerate(stuecke)]
    ab = np.cumsum([0] + [len(v) for _, v, _ in stuecke])
    return [fertig(name, np.concatenate([v for _, v, _ in stuecke]), np.concatenate([f + k for (_, _, f), k in zip(stuecke, ab)]))]


def modell(ordner, a):
    """a: {teile: [{file, name, stoff, farbe: [r, g, b] 0 … 1}], dreiecke: at most for one part, hoechstens: parts}. More bodies than that: those of one name (without its number) and one material become one part; three times as many still:
    those of one material. What is no body is left out"""
    import re
    import drei_form as D
    da = []
    for t in a['teile']:
        try:
            v, f = D.lies(ordner / t['file'])
            if len(f) and (v.max(0) - v.min(0)).min() > 1e-3:
                da.append((t, v, f))
        except (OSError, ValueError, KeyError):
            continue
    stamm = lambda t: re.sub(r'[\s_.-]*\d+$', '', str(t['name'])) or 'Teil'
    for wie, ab_ in ((lambda t: (stamm(t), t.get('stoff'), str(t.get('farbe'))), 1), (lambda t: (t.get('stoff'), str(t.get('farbe'))), 3), (lambda t: (t.get('stoff'),), 3)):
        if len(da) <= a['hoechstens'] * ab_:
            continue
        g = {}
        for t, v, f in da:
            g.setdefault(wie(t), []).append((t, v, f))
        neu = []
        for l in g.values():
            ab = np.cumsum([0] + [len(v) for _, v, _ in l])
            neu.append((dict(l[0][0], name=stamm(l[0][0]) if len(l) > 1 else l[0][0]['name']), np.concatenate([v for _, v, _ in l]), np.concatenate([f + k for (_, _, f), k in zip(l, ab)])))
        da = neu
    out = []
    for t, v, f in da:
        v, f = D.duenner(v, f, a['dreiecke'])
        try:
            k = fertig(re.sub(r'\s+', ' ', str(t['name']).replace('_', ' ')).strip()[:100] or 'Teil', v, f, gross=1_000_000)          # (a house is drawn in its real size. The ten metres are to catch a wrong unit in a file that is
            # handed in; here they once took walls, floors and roof out of a house without a word)
        except ValueError as e:
            print('WEG %s: %s' % (t['name'], e), file=sys.stderr)
            continue
        c = t.get('farbe')
        out.append(dict(k, stoff=t.get('stoff') or '', farbe='#%02x%02x%02x' % tuple(round(255 * min(1, max(0, x))) for x in c) if c else ''))
    return out


def probe(teil, proben):
    """proben: [{name, wert, merkmal (its place among the features)}]; the part is built with this one value changed"""
    import feature_cad as K

    def eine(p):
        t = copy.deepcopy(teil)
        t['features'][p['merkmal']]['args'][p['name']] = p['wert']
        try:
            b = K.make(dict(t, frame=EINS)).BoundingBox()
            return dict(name=p['name'], wert=p['wert'], mm=[round(x, 1) for x in (b.xlen, b.ylen, b.zlen)])
        except Exception as e:
            return dict(name=p['name'], wert=p['wert'], fehler=str(e)[:240])
    with concurrent.futures.ThreadPoolExecutor(4) as x:          # (the scripts run in processes of their own)
        return list(x.map(eine, proben))


def main():
    was = sys.argv[1]
    if was == 'lesen':
        return dict(teile=lesen(Path(sys.argv[2]), json.loads(Path(sys.argv[3]).read_text(encoding='utf-8'))))
    if was == 'modell':
        return dict(teile=modell(Path(sys.argv[2]), json.loads(Path(sys.argv[3]).read_text(encoding='utf-8'))))
    d = json.loads(sys.stdin.read())
    if was == 'probe':
        return probe(d['teil'], d['proben'])
    if was == 'step':
        import cadquery as cq
        import feature_cad as K
        cq.exporters.export(cq.Workplane(obj=K.make(d['teil'])), sys.argv[2], 'STEP')
        return dict(ok=True)
    raise ValueError('unbekannt: ' + was)


if __name__ == '__main__':
    try:
        print(json.dumps(main(), ensure_ascii=False, separators=(',', ':')))
    except (ValueError, KeyError) as e:
        print(str(e), file=sys.stderr)
        sys.exit(1)

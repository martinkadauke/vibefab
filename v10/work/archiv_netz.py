"""vibeFab: the shapes in a print file as triangles, and back onto the bed (werkstatt_archiv.py). Runs in the CAD environment (numpy):

  archiv_netz.py lesen <auftrag.json> <dir>     {datei, platte, stl: {name: path} where the file holds no shape} -> teile.json, <id>.f32.gz
  archiv_netz.py legen <auftrag.json> <dir>     {netze: dir, teile: [{id, m, x, y}]} -> teil_01.stl …, gelegt.json

A Bambu project keeps each object as components (3D/Objects/*.model) with a place of their own, and puts the object on the bed with a build item.
A part here is one object: its triangles (float32, three corners of x y z) in the object's frame, all its pieces one after the other; m turns it
(row by row, a point is a column), x and y are the middle of its box on the bed, its lowest point lies on the bed."""
import gzip
import json
import re
import struct
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np

EINS = np.eye(3)
BETT, SCHRITT = 256.0, 307.2          # (plates of one project lie side by side, 1.2 beds apart)
GRENZE = 3_000_000          # triangles: more than that no phone turns
NUR_ZAHLEN = bytes(c if c in b'0123456789.+-' else 32 for c in range(256))


def zahlen(b):
    """all numbers in a piece of XML, in their order"""
    if re.search(rb'\d[eE][-+]?\d', b):
        b = re.sub(rb'"([-+]?[\d.]+[eE][-+]?\d+)"', lambda m: b'"%.9f"' % float(m[1]), b)
    return np.fromstring(b.translate(NUR_ZAHLEN), sep=' ')


def matrix(text):
    """a 3MF transform -> (3 x 3 for points as columns, shift)"""
    if not text:
        return EINS, np.zeros(3)
    v = np.array([float(x) for x in text.split()])
    return v[:9].reshape(3, 3).T, v[9:12]


class Datei:
    def __init__(self, z):
        self.z, self.namen, self.modelle = z, {n.lstrip('/'): n for n in z.namelist()}, {}

    def modell(self, weg):
        """{object id: (mesh or None, [(path, id, transform)])} of one .model file"""
        weg = weg.lstrip('/')
        if weg not in self.modelle:
            b, out = self.z.read(self.namen[weg]), {}
            for m in re.finditer(rb'<object\b([^>]*)>', b):
                ende = b.find(b'</object>', m.end())
                nr = re.search(rb'\bid="(\d+)"', m[1])
                if not nr or ende < 0:
                    continue
                v0, v1, t0, t1 = (b.find(s, m.end(), ende) for s in (b'<vertices', b'</vertices>', b'<triangles', b'</triangles>'))
                netz = None
                if min(v0, v1, t0, t1) >= 0:
                    d = b[t0 + 10:t1]
                    gemalt = d.count(b'paint_color=')
                    d = d.replace(b'v1=', b'').replace(b'v2=', b'').replace(b'v3=', b'')
                    if b'paint_' in d or b'pid=' in d or b'p1=' in d:
                        d = re.sub(rb'\s(?:paint_\w+|pid|p[123])="[^"]*"', b'', d)
                    netz = (zahlen(b[v0 + 9:v1]).reshape(-1, 3), zahlen(d).reshape(-1, 3).astype(np.int64), gemalt)
                teile = []
                for k in re.findall(rb'<component\b([^>]*)>', b[m.end():ende]) if netz is None else []:
                    a = {n.decode(): w.decode() for n, w in re.findall(rb'([\w:]+)="([^"]*)"', k)}
                    teile.append((a.get('p:path') or weg, a['objectid'], a.get('transform')))
                out[nr[1].decode()] = (netz, teile)
            self.modelle[weg] = out
        return self.modelle[weg]

    def dreiecke(self, weg, nr, r=EINS, t=np.zeros(3), tiefe=0):
        """[(id of the piece, triangles, painted)] of an object with everything in it"""
        netz, teile = self.modell(weg).get(nr) or (None, [])
        if netz is not None:
            v, f, gemalt = netz
            tri = (v @ r.T + t)[f]
            return [(nr, tri[:, ::-1] if np.linalg.det(r) < 0 else tri, gemalt)]
        out = []
        for w, n, tr in teile if tiefe < 6 else []:
            r2, t2 = matrix(tr)
            out += [(n if tiefe == 0 else nr, d, g) for _, d, g in self.dreiecke(w, n, r @ r2, r @ t2 + t, tiefe + 1)]
        return out


def aus_3mf(pfad, platte):
    hinweise, teile = [], []
    with zipfile.ZipFile(pfad) as z:
        d = Datei(z)
        kopf = z.read(d.namen['3D/3dmodel.model']).decode('utf-8', 'replace')
        art, gewollt = {}, set()
        try:
            c = ET.fromstring(z.read('Metadata/model_settings.config'))
        except (KeyError, ET.ParseError):
            c = ET.Element('config')
        wert = lambda e, k: next((x.get('value') for x in e.findall('metadata') if x.get('key') == k), None)
        for o in c.findall('object'):
            art[o.get('id')] = dict(name=wert(o, 'name') or '', ext=wert(o, 'extruder'), teile={p.get('id'): (wert(p, 'name') or '', wert(p, 'extruder'), p.get('subtype') or 'normal_part') for p in o.findall('part')})
        for p in c.findall('plate'):
            if wert(p, 'plater_id') == str(platte):
                gewollt = {wert(i, 'object_id') for i in p.findall('model_instance')} - {None}
        zahl = lambda s: int(s) if s and s.isdigit() and int(s) > 0 else None
        for m in re.finditer(r'<item\b([^>]*)>', kopf):
            a = dict(re.findall(r'([\w:]+)="([^"]*)"', m[1]))
            nr = a.get('objectid')
            if a.get('printable') == '0' or (gewollt and nr not in gewollt):
                continue
            o = art.get(nr) or dict(name='', ext=None, teile={})
            stuecke, bemalt = [], 0
            for t, tri, g in d.dreiecke(a.get('p:path') or '3D/3dmodel.model', nr):
                name, ext, unter = o['teile'].get(t) or ('', None, 'normal_part')
                if unter != 'normal_part':          # (a helper that only changes settings or cuts away: not a thing to print)
                    hinweise.append('Zusatzkörper „%s“ fehlt.' % (name or unter)[:40])
                    continue
                bemalt += g
                stuecke.append((name, zahl(ext) or zahl(o['ext']) or 1, tri))
            if stuecke:
                r, t = matrix(a.get('transform'))
                teile.append((o['name'] or stuecke[0][0], stuecke, r, t))
                if bemalt:
                    hinweise.append('Aufgemalte Farben gehen verloren.')
    return teile, hinweise


def stl(pfad):
    b = Path(pfad).read_bytes()
    n = struct.unpack('<I', b[80:84])[0] if len(b) >= 84 else 0
    if len(b) != 84 + 50 * n:
        v = np.array([l.split()[1:4] for l in b.decode('ascii', 'replace').splitlines() if l.strip().startswith('vertex')], float)
        return v.reshape(-1, 3, 3)
    return np.frombuffer(b, dtype=np.dtype([('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')]), offset=84)['v'].astype(float)


def aus_stl(pfad, platte, wege):
    """the shapes of the same names, where the print file says they lay (their own way up; whether that is how they were printed shows their outline)"""
    with zipfile.ZipFile(pfad) as z:
        info = z.read('Metadata/slice_info.config').decode('utf-8', 'replace')
        try:
            kasten = json.loads(z.read('Metadata/plate_%d.json' % platte)).get('bbox_objects') or []
        except (KeyError, ValueError):
            kasten = []
    namen, teile, da = re.findall(r'<object identify_id="\d+" name="([^"]*)"', info), [], {}
    frei = {}
    for k in kasten:
        frei.setdefault(str(k.get('name')), []).append(k.get('bbox'))
    for n in namen:
        s = n.replace('&amp;', '&').rsplit('/', 1)[-1].lower()
        if s not in da:
            da[s] = stl(wege[s])
        g = np.ptp(da[s].reshape(-1, 3), axis=0)
        box = (frei.get(n) or [None]).pop(0) if frei.get(n) else None
        fest, r, ort = False, EINS, np.array([BETT / 2, BETT / 2 + 6, 0])
        if box:          # (the outline of the first layer: a foot or a bevel makes it a little smaller, a brim bigger by the same on all sides)
            w = np.array([box[2] - box[0], box[3] - box[1]])
            for dreh in (0, 1):
                soll = g[:2] if not dreh else g[1::-1]
                u = w - soll
                if (np.all(u <= 1.5) and np.all(w >= soll * .9 - 1.5)) or (np.all(u > -1.5) and u.max() <= 22 and (abs(u[0] - u[1]) <= 2 or w.max() >= 250)):
                    fest, r = True, np.array([[0., -1, 0], [1, 0, 0], [0, 0, 1]]) if dreh else EINS
                    break
            ort = np.array([(box[0] + box[2]) / 2, (box[1] + box[3]) / 2, 0])
        teile.append((re.sub(r'\.stl$', '', s, flags=re.I), [('', None, da[s])], r, ort, fest))
    return teile


def inhalt(tri):
    """the volume of a closed piece (mm³)"""
    return abs(float(np.einsum('ij,ij->i', tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum())) / 6


def rund(v, n=3):
    return [round(float(a), n) for a in v]


def lesen(a, ziel):
    if a.get('stl'):
        roh, hinweise = aus_stl(a['datei'], a['platte'], a['stl']), []
    elif a.get('bahnen'):          # (a file with nothing in it but the paths)
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import archiv_bahnen
        roh, hinweise = archiv_bahnen.aus_bahnen(a['datei'], a['platte'], grob=bool(a.get('grob')))
    else:
        roh, hinweise = aus_3mf(a['datei'], a['platte'])
    if sum(len(s[2]) for t in roh for s in t[1]) > GRENZE:
        raise SystemExit('zu fein')
    if not roh:
        raise SystemExit('keine Teile')
    out, gleich = [], {}
    for i, t in enumerate(roh):
        name, stuecke, r, ort, fest = (*t, True)[:5]
        if np.abs(r @ r.T - EINS).max() > 1e-4 or np.linalg.det(r) < 0:          # (scaled or mirrored on the bed: that goes into the shape)
            stuecke, r = [(n, e, (tri @ r.T)[:, ::-1] if np.linalg.det(r) < 0 else tri @ r.T) for n, e, tri in stuecke], EINS
        tri = np.concatenate([s[2] for s in stuecke])
        mitte = tri.reshape(-1, 3).min(0)
        kern = (tri - mitte).astype('<f4')
        p = (tri @ r.T).reshape(-1, 3)
        lo, hi = p.min(0), p.max(0)
        m = (lo + hi) / 2 + ort if not a.get('stl') else ort
        d = dict(id=str(i + 1), name=(name or 'Teil %d' % (i + 1))[:80], von=None, m=rund(r.reshape(-1), 7), x=round(float(m[0]), 3), y=round(float(m[1]), 3), gr=rund(hi - lo, 2), dreiecke=len(tri), fest=bool(fest), ext=max(stuecke, key=lambda s: inhalt(s[2]))[1])
        if len(stuecke) > 1:
            d['stuecke'] = [dict(name=n[:80], ext=e, dreiecke=len(q)) for n, e, q in stuecke]
        k = (len(kern), kern.tobytes()) if len(kern) < 200_000 else (i,)
        d['von'] = gleich.setdefault(hash(k), d['id'])          # (a copy: the page loads its shape once)
        if d['von'] == d['id']:
            d['von'] = None
        with gzip.open(ziel / (d['id'] + '.f32.gz'), 'wb', compresslevel=4) as f:
            f.write(kern.tobytes())
        out.append(d)
    xs = [(d['x'], d['y']) for d in out]          # (a project of many plates: this one moved to where the bed is)
    for i, k in enumerate(('x', 'y')):
        weit = round((np.mean([x[i] for x in xs]) - BETT / 2) / SCHRITT) * SCHRITT
        for d in out if weit else []:
            d[k] = round(d[k] - weit, 3)
    (ziel / 'teile.json').write_text(json.dumps(dict(teile=out, hinweise=list(dict.fromkeys(hinweise))), ensure_ascii=False), encoding='utf-8')


def schreib_stl(pfad, tri):
    q = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    l = np.linalg.norm(q, axis=1)
    gut = l > 0
    a = np.zeros(int(gut.sum()), dtype=[('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')])
    a['n'], a['v'] = q[gut] / l[gut][:, None], tri[gut]
    Path(pfad).write_bytes(bytes(80) + struct.pack('<I', len(a)) + a.tobytes())


def legen(a, ziel):
    netze, out = Path(a['netze']), []
    info = {t['id']: t for t in json.loads((netze / 'teile.json').read_text(encoding='utf-8'))['teile']}
    for i, t in enumerate(a['teile']):
        with gzip.open(netze / (t['id'] + '.f32.gz')) as f:
            tri = np.frombuffer(f.read(), dtype='<f4').reshape(-1, 3, 3).astype(float) @ np.array(t['m'], float).reshape(3, 3).T
        p = tri.reshape(-1, 3)
        lo, hi = p.min(0), p.max(0)
        tri += np.array([t['x'], t['y'], 0]) - np.array([(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]])
        fn = 'teil_%02d.stl' % (i + 1)
        schreib_stl(ziel / fn, tri)
        stuecke, ab = [], 0
        for n, s in enumerate(info[t['id']].get('stuecke') or []):
            stuecke.append('teil_%02d_%d.stl' % (i + 1, n + 1))
            schreib_stl(ziel / stuecke[-1], tri[ab:ab + s['dreiecke']])
            ab += s['dreiecke']
        out.append(dict(datei=fn, gr=rund(hi - lo, 2), stuecke=stuecke))
    (ziel / 'gelegt.json').write_text(json.dumps(out), encoding='utf-8')


def stuecke(a, ziel):
    """what the pieces of a thing of several colours are: how many separate bodies each has and where it lies in the whole -> {part: [{inseln, lo, hi}]} (a: the folder with the shapes)"""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    netze, out = Path(a['netze']), {}
    for t in json.loads((netze / 'teile.json').read_text(encoding='utf-8'))['teile']:
        if not t.get('stuecke'):
            continue
        with gzip.open(netze / ((t.get('von') or t['id']) + '.f32.gz')) as f:
            tri = np.frombuffer(f.read(), dtype='<f4').reshape(-1, 3, 3)
        ab, l = 0, []
        for s in t['stuecke']:
            p = np.round(tri[ab:ab + s['dreiecke']].reshape(-1, 3) * 100).astype(np.int64)
            ab += s['dreiecke']
            _, i = np.unique(p, axis=0, return_inverse=True)
            i = i.reshape(-1, 3)
            n = int(i.max()) + 1
            z, w = connected_components(coo_matrix((np.ones(2 * len(i)), (np.r_[i[:, 0], i[:, 1]], np.r_[i[:, 1], i[:, 2]])), shape=(n, n)), directed=False)
            l.append(dict(inseln=int(z), lo=rund(p.min(0) / 100, 2), hi=rund(p.max(0) / 100, 2)))
        out[t['id']] = l
    Path(ziel).write_text(json.dumps(out), encoding='utf-8')


if __name__ == '__main__':
    {'lesen': lesen, 'legen': legen, 'stuecke': stuecke}[sys.argv[1]](json.loads(Path(sys.argv[2]).read_text(encoding='utf-8')), Path(sys.argv[3]))

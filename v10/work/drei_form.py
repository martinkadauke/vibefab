"""vibeFab: a shape for the finger. A folder with netze.json and its meshes (druck_form.py, werkstatt_ganzbild) -> one small file for the phone (werkstatt_drei.py, vibe-drei.js). Runs in the CAD environment (numpy, scipy):

  drei_form.py <folder> <output file> [triangles at most]

'VD1 ', the length of the head, the head (JSON: {box: [[x, y, z], [x, y, z]], teile: [{farbe, name, n}], kameras: where the camera of each of its photos stands, kamera.py}), then for every body its corners as 3 x uint16 (their place in the box) and after them their normals as 3 x int8 and a
filler. Three corners a triangle, none shared: round things look round, edges stay edges (up to 38 degrees between two faces is round). gzip around it all."""
import gzip
import json
import re
import struct
import sys
from pathlib import Path

import numpy as np

import kamera as K

HOECHSTENS, RUND = 160_000, np.cos(np.radians(38))


# what a milled piece is made of has no colour in its file (the same words as in schaubild_szene.STOFFE)
STOFFE = [('messing|brass|ms58', '#e3b866'), ('kupfer|copper', '#d9895f'), ('alu|al ?mg|6061|5083|7075|stahl|steel', '#c9ccd0'), ('fr4|platine|mdf|hdf', '#a9825a'), ('nuss|walnut', '#7a5034'), ('massaranduba|tropen|padouk|mahagoni', '#8a4632'), ('kirsch|cherry', '#a96a42'),
          ('buche|beech', '#d0a077'), ('eiche|oak', '#bd9059'), ('esche|ash|ahorn|maple|birke|birch|sperrholz|multiplex|pappel', '#dcbf92'), ('kiefer|fichte|pine|tanne|leimholz', '#dfb67c'), ('.', '#d0a26c')]


def lies(pfad):
    """(corners, faces) out of the binary PLY of druck_form.ply, or out of an STL"""
    b = Path(pfad).read_bytes()
    if b[:3] == b'ply':
        e = b.index(b'end_header\n') + 11
        kopf = b[:e].decode('ascii', 'replace')
        zahl = lambda w: int(kopf.split('element %s ' % w)[1].split()[0])
        nv, nf = zahl('vertex'), zahl('face')
        felder = [z.split() for z in kopf.split('element vertex')[1].split('element face')[0].splitlines() if z.startswith('property')]
        art = {'float': '<f4', 'float32': '<f4', 'double': '<f8', 'uchar': 'u1', 'uint8': 'u1', 'char': 'i1', 'int': '<i4', 'uint': '<u4', 'short': '<i2', 'ushort': '<u2'}
        v = np.frombuffer(b, np.dtype([(f[2], art[f[1]]) for f in felder]), nv, e)
        f = np.frombuffer(b, np.dtype([('n', 'u1'), ('i', '<i4', 3)]), nf, e + nv * v.dtype.itemsize)
        return np.stack([v['x'], v['y'], v['z']], 1).astype(float), f['i'].astype(np.int64)
    n = struct.unpack_from('<I', b, 80)[0]
    t = np.frombuffer(b, np.dtype([('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')]), n, 84)['v'].reshape(-1, 3)
    v, i = np.unique(np.round(t.astype(float), 4), axis=0, return_inverse=True)
    return v, i.reshape(-1, 3)


def duenner(v, f, soll):
    """fewer triangles: corners that lie in the same little cube become one. The cube grows until it is few enough"""
    if len(f) <= soll:
        return v, f
    gr = float((v.max(0) - v.min(0)).max())
    zelle = gr / 900
    for _ in range(14):
        k = np.floor((v - v.min(0)) / zelle).astype(np.int64)
        _, i = np.unique(k[:, 0] * (1 << 42) + k[:, 1] * (1 << 21) + k[:, 2], return_inverse=True)
        i = i.reshape(-1)
        n = np.bincount(i).astype(float)
        w = np.stack([np.bincount(i, v[:, a]) / n for a in range(3)], 1)
        g = i[f]
        g = g[(g[:, 0] != g[:, 1]) & (g[:, 1] != g[:, 2]) & (g[:, 2] != g[:, 0])]
        g = g[np.unique(np.sort(g, 1), axis=0, return_index=True)[1]]
        if len(g) <= soll:
            break
        zelle *= max(1.18, min(2.0, (len(g) / soll) ** .5))
    return w, g


def normalen(v, f):
    """for every corner of every triangle: the mean of the faces around it that lean less than RUND from this one"""
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    fl = np.cross(b - a, c - a)
    l = np.linalg.norm(fl, axis=1)
    n = fl / np.maximum(l, 1e-12)[:, None]
    ecke, fn = f.reshape(-1), np.repeat(np.arange(len(f)), 3)
    ord_ = np.argsort(ecke, kind='stable')
    e, fo = ecke[ord_], fn[ord_]
    anf = np.searchsorted(e, np.arange(len(v)))
    zahl = np.bincount(e, minlength=len(v))
    summe = np.zeros((len(ecke), 3))
    for d in range(int(min(zahl.max(initial=0), 24))):          # (the d-th face around each corner; beyond 24 nothing changes that could be seen)
        hat = zahl[ecke] > d
        q = fo[anf[ecke[hat]] + d]
        nah = np.einsum('ij,ij->i', n[q], n[fn[hat]]) > RUND
        w = np.nonzero(hat)[0][nah]
        summe[w] += fl[q[nah]]
    s = np.linalg.norm(summe, axis=1)
    return np.where(s[:, None] > 1e-12, summe / np.maximum(s, 1e-12)[:, None], n[fn])


def main(ordner, ziel, soll=HOECHSTENS):
    o = Path(ordner)
    cfg = json.loads((o / 'netze.json').read_text(encoding='utf-8'))
    teile = [(t, *lies(o / t['datei'])) for t in cfg['teile']]
    teile = [t for t in teile if len(t[2])]
    ganz = sum(len(f) for _, _, f in teile)
    kiste = lambda: [(v.min(0).tolist(), v.max(0).tolist()) for _, v, _ in teile]
    if cfg.get('aufnahmen'):          # (a whole model: everything where it belongs, werkstatt_ganzbild.py)
        kameras = K.ganz(kiste(), cfg['aufnahmen'], cfg['blicke'])
    else:
        if not cfg.get('druck'):
            teile = [(t, v + np.array(w), f) for (t, v, f), w in zip(teile, K.reihe(kiste()))]
        kameras = K.foto(kiste(), bool(cfg.get('druck')), bool(cfg.get('von_oben')))
    kameras = [{a: [round(x, 5) for x in b] if a == 'mitte' else [[round(x, 3) for x in q] for q in b] if a == 'lage' else round(b, 6) if isinstance(b, float) else b for a, b in k.items()} for k in kameras]
    stoff = next(c for w, c in STOFFE if re.search(w, str(cfg.get('material') or 'holz').lower())) if cfg.get('material') else ''
    out = []
    for t, v, f in teile:
        v, f = duenner(v, f, max(400, int(soll * len(f) / ganz)))
        out.append((t, v, f, normalen(v, f)))
    lo, hi = np.min([v.min(0) for _, v, _, _ in out], 0), np.max([v.max(0) for _, v, _, _ in out], 0)
    weit = np.maximum(hi - lo, 1e-6)
    kopf = json.dumps(dict(box=[lo.round(3).tolist(), hi.round(3).tolist()], teile=[dict(farbe=t.get('farbe') or stoff, name=t.get('name') or '', n=len(f) * 3) for t, _, f, _ in out], kameras=kameras), ensure_ascii=False).encode()
    kopf += b' ' * (-len(kopf) % 4)
    daten = [b'VD1 ', struct.pack('<I', len(kopf)), kopf]
    for _, v, f, n in out:
        p = np.clip(np.round((v[f.reshape(-1)] - lo) / weit * 65535), 0, 65535).astype('<u2')
        a = np.zeros((len(p), 4), 'i1')
        a[:, :3] = np.clip(np.round(n * 127), -127, 127)
        daten += [p.tobytes() + b'\0' * (-p.nbytes % 4), a.tobytes()]
    Path(ziel).write_bytes(gzip.compress(b''.join(daten), 6))
    print(json.dumps(dict(dreiecke=int(sum(len(f) for _, _, f, _ in out)), vorher=int(ganz), kb=round(Path(ziel).stat().st_size / 1024))))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) > 3 else HOECHSTENS)

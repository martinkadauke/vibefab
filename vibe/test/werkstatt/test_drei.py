"""Every shape for the phone: small enough, edges stay edges, round things are round. CAD=1 pytest.sh test_drei.py"""
import gzip
import json
import os
import struct
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import drei_form as D
import numpy as np


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


def stl(f, tri):
    a = np.zeros(len(tri), np.dtype([('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')]))
    a['v'] = tri
    f.write_bytes(b'\0' * 80 + struct.pack('<I', len(tri)) + a.tobytes())


def rohr(n, m=1, r=10.0, h=20.0):
    w = np.linspace(0, 2 * np.pi, n + 1)
    p = np.c_[r * np.cos(w), r * np.sin(w)]
    out = []
    for k in range(m):
        u, o = np.full(n, h * k / m), np.full(n, h * (k + 1) / m)
        a, b, c, d = np.c_[p[:-1], u], np.c_[p[1:], u], np.c_[p[1:], o], np.c_[p[:-1], o]
        out += [np.stack([a, b, c], 1), np.stack([a, c, d], 1)]
    for z, um in ((0.0, True), (h, False)):
        a, b, m0 = np.c_[p[:-1], np.full(n, z)], np.c_[p[1:], np.full(n, z)], np.tile([0, 0, z], (n, 1))
        out.append(np.stack([b, a, m0] if um else [a, b, m0], 1))
    return np.concatenate(out)


def lies(f):
    b = gzip.decompress(f.read_bytes())
    l = struct.unpack_from('<I', b, 4)[0]
    k, o = json.loads(b[8:8 + l]), 8 + l
    lo, hi = map(np.array, k['box'])
    for t in k['teile']:
        t['p'] = np.frombuffer(b, '<u2', t['n'] * 3, o).reshape(-1, 3) / 65535 * (hi - lo) + lo
        o += t['n'] * 6
        o += -o % 4
        t['nr'] = np.frombuffer(b, 'i1', t['n'] * 4, o).reshape(-1, 4)[:, :3] / 127
        o += t['n'] * 4
    ist('nichts bleibt übrig', o, len(b))
    return k


T = Path(tempfile.mkdtemp())
stl(T / 'a.stl', rohr(64))
stl(T / 'b.stl', rohr(6, 1, 3.0, 5.0) + [30, 0, 0])
(T / 'netze.json').write_text(json.dumps(dict(teile=[dict(datei='a.stl', farbe='#ff0000', name='Rot'), dict(datei='b.stl')], material='Eiche 20 mm', druck=True)))
D.main(T, T / 'aus')
k = lies(T / 'aus')
ist('drei Kameras, für jedes Foto eine', [q['name'] for q in k['kameras']], ['vorne', 'nah', 'oben'])
ist('zwei Teile, jedes in seiner Farbe, das ohne in der seines Holzes', [t['farbe'] for t in k['teile']], ['#ff0000', '#bd9059'])
a = k['teile'][0]
ist('es bleibt, wie groß es war', np.abs(np.array(k['box']) - [[-10, -10, 0], [33, 10, 20]]).max() < .02)
wand = np.abs(a['nr'][:, 2]) < .3
soll = a['p'][:, :2] / np.linalg.norm(a['p'][:, :2], axis=1).clip(1e-9)[:, None]
ist('Rundes ist rund: jede Ecke der Wand zeigt nach außen', (np.einsum('ij,ij->i', a['nr'][wand][:, :2], soll[wand]) > .995).all())
ist('und seine Kante bleibt eine Kante', bool((np.abs(a['nr'][~wand][:, 2]) > .99).all()))
b = k['teile'][1]
ist('ein Sechskant bleibt eckig', len({tuple(np.round(n, 1)) for n in b['nr']}), 8)
stl(T / 'a.stl', rohr(400, 400))
D.main(T, T / 'aus', 60000)
k = lies(T / 'aus')
z = sum(t['n'] for t in k['teile']) // 3
ist('zu viele Dreiecke werden weniger', 8000 < z <= 61000)
r = np.linalg.norm(k['teile'][0]['p'][:, :2], axis=1)
ist('und die Form bleibt', abs(r.max() - 10) < .15)
print('ALLES GUT')


# ---- the photo camera (kamera.py): everything is in the picture, and a milling job lies side by side as in the photo
import math

import kamera as K


def im_bild(k, boxen):
    re_, ob, hin = K._achsen(k['dreh'], k['neig'])
    out = []
    for lo, hi in boxen:
        for n in range(8):
            p = [(hi if n >> i & 1 else lo)[i] - k['mitte'][i] for i in range(3)]
            tief = k['weit'] - K._mal(p, hin)
            out.append(max(abs(K._mal(p, re_)) / tief / k['tx'], abs(K._mal(p, ob)) / tief / k['tx'] / .75))
    return max(out)


kiste = [([0, 0, 0], [300, 60, 20]), ([10, 5, 20], [40, 30, 90])]
for wie in (dict(druck=True), dict(von_oben=True), {}):
    for k in K.foto(kiste, **wie):
        g = im_bild(k, kiste)
        ist('%s %s: %.2f des Bildes' % (sorted(wie), k['name'], g), .8 < g <= 1.17 if k['name'] == 'nah' else .75 < g <= 1)
import werkstatt_render as R
alle = [dict(view=v, explode=False) for v in R.VIEWS] + [dict(view='schraeg', explode=True)]
for k in K.ganz(kiste, alle, R.VIEWS):
    da = K._schieb(kiste, k['lage']) if k.get('lage') else kiste
    ist('ganz %s: alles im Bild' % k['name'], im_bild(k, da) <= 1)
    s, hin = K.ort(k)
    ist('und die Kamera steht, wo sie hinsieht', math.isclose(math.dist(s, k['mitte']), k['weit'], rel_tol=1e-9))
(T / 'netze.json').write_text(json.dumps(dict(teile=[dict(datei='a.stl'), dict(datei='b.stl')], material='Alu')))
D.main(T, T / 'aus')
k = lies(T / 'aus')
a, b = (t['p'] for t in k['teile'])
ist('ein Fräsjob: die Stücke nebeneinander auf dem Tisch', abs(a[:, 0].mean()) < .1 and abs(np.ptp(b[:, 0]) - 6) < .1 and b[:, 1].min() > a[:, 1].max() and abs(b[:, 2].min()) < .02)

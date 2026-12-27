"""vibeFab: the pieces of a project, put together for one picture (werkstatt_titelbild.py). Runs in the CAD environment (numpy, scipy, PIL):

  titel_form.py zeig <folder>      liste.json: [{id, name, datei (a VD1 of drei_form.py), farbe, stoff}] -> every separate body of every shape as <id>a.npz, <id>b.npz …, tafel_<n>.jpg (all of them drawn from two sides with
                                   their name and size, for Claude to see) and stuecke.json: [{form, von, masse, anteil}]
  titel_form.py bau <folder>       plan.json (what Claude has put together) -> teil_<n>.stl in millimetres, bau.json: [{file, masse, unten}]"""
import gzip
import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components


def vd1(pfad):
    """[(corners, faces, colour, name)] out of a shape made for the phone; the shared corners are found again"""
    b = gzip.decompress(Path(pfad).read_bytes())
    l = struct.unpack_from('<I', b, 4)[0]
    k, o = json.loads(b[8:8 + l]), 8 + l
    lo, hi = map(np.array, k['box'])
    out = []
    for t in k['teile']:
        p = np.frombuffer(b, '<u2', t['n'] * 3, o).reshape(-1, 3).astype(np.int64)
        o += t['n'] * 6
        o += -o % 4 + t['n'] * 4
        _, eins, i = np.unique(p[:, 0] << 32 | p[:, 1] << 16 | p[:, 2], return_index=True, return_inverse=True)
        out.append((p[eins] / 65535 * (hi - lo) + lo, i.reshape(-1, 3), t.get('farbe') or '', t.get('name') or ''))
    return out


def stuecke(v, f):
    """its separate bodies, the biggest first; crumbs are left out"""
    n = len(v)
    k = coo_matrix((np.ones(len(f) * 2), (np.r_[f[:, 0], f[:, 1]], np.r_[f[:, 1], f[:, 2]])), shape=(n, n))
    z, m = connected_components(k, directed=False)
    fm, out = m[f[:, 0]], []
    gr = np.linalg.norm(v.max(0) - v.min(0))
    for i in np.argsort(-np.bincount(fm, minlength=z))[:40]:
        g = f[fm == i]
        if len(g) < 8:
            break
        e, h = np.unique(g, return_inverse=True)
        w = v[e]
        if np.linalg.norm(w.max(0) - w.min(0)) > .07 * gr:
            out.append((w, h.reshape(-1, 3)))
    return sorted(out, key=lambda q: -float(np.prod(np.maximum(q[0].max(0) - q[0].min(0), 1e-3))))[:6]


def bild(v, f, farbe, blick, gr=300):
    """a small drawing without a graphics card: points all over the skin, the nearest wins, shaded by its slope. blick: (turn, tilt) in degrees"""
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    n = np.cross(b - a, c - a)
    l = np.linalg.norm(n, axis=1)
    ok = l > 1e-9
    a, b, c, n, l = a[ok], b[ok], c[ok], n[ok] / l[ok][:, None], l[ok]
    rng = np.random.default_rng(1)
    i = rng.choice(len(l), 260_000, p=l / l.sum())
    s, t = rng.random(len(i)), rng.random(len(i))
    um = s + t > 1
    s[um], t[um] = 1 - s[um], 1 - t[um]
    p = a[i] + (b[i] - a[i]) * s[:, None] + (c[i] - a[i]) * t[:, None]
    d, k = np.radians(blick)
    rechts, hin = np.array([np.cos(d), np.sin(d), 0]), np.array([-np.sin(d) * np.cos(k), np.cos(d) * np.cos(k), -np.sin(k)])
    hoch = np.cross(rechts, hin)
    m = (v.max(0) + v.min(0)) / 2
    x, y, z = (p - m) @ rechts, (p - m) @ hoch, (p - m) @ hin
    ecken = (np.array([[q >> j & 1 for j in range(3)] for q in range(8)]) - .5) * (v.max(0) - v.min(0))
    mass = .46 * gr / max(np.abs(ecken @ rechts).max(), np.abs(ecken @ hoch).max(), 1e-6)
    u, w = (gr / 2 + x * mass).astype(int).clip(0, gr - 1), (gr / 2 - y * mass).astype(int).clip(0, gr - 1)
    licht = np.abs(n[i] @ -hin) * .55 + np.maximum(0, n[i][:, 2]) * .3 + .2
    feld = np.full((gr, gr, 3), 245, np.uint8)
    o = np.argsort(-z)          # (the farthest first)
    grund = np.array([int((farbe or '#c0a080')[q:q + 2], 16) for q in (1, 3, 5)]) * .6 + 90
    feld[w[o], u[o]] = (grund * licht[o][:, None]).clip(0, 255).astype(np.uint8)
    return Image.fromarray(feld)


def zeig(o):
    liste, kacheln, alle = json.loads((o / 'liste.json').read_text(encoding='utf-8')), [], []
    for x in liste:
        try:
            teile = vd1(x['datei'])
        except (OSError, ValueError, KeyError, struct.error):
            continue
        n = 0
        for v, f, farbe, name in teile:
            for w, g in stuecke(v, f):
                form = x['id'] + 'abcdefghijklmnopqrstuvwxyz'[n % 26] * (1 + n // 26)
                n += 1
                np.savez_compressed(o / (form + '.npz'), v=w, f=g)
                m = w.max(0) - w.min(0)
                alle.append(dict(form=form, von=x['name'], teil=name if len(teile) > 1 else '', masse=[round(float(q), 1) for q in m], stoff=x.get('stoff') or '', modell=bool(x.get('modell')), farbe=farbe or x.get('farbe') or ''))
                kacheln.append((form, m, bild(w, g, farbe or x.get('farbe'), (28, 28)), bild(w, g, farbe or x.get('farbe'), (0, 89))))
                if n >= 52:
                    break
            if n >= 52:
                break
    try:
        schrift = ImageFont.load_default(size=19)
    except TypeError:
        schrift = ImageFont.load_default()
    for s in range(0, len(kacheln), 9):
        l = kacheln[s:s + 9]
        t = Image.new('RGB', (3 * 620, 340 * ((len(l) + 2) // 3)), 'white')
        d = ImageDraw.Draw(t)
        for q, (form, m, a, b) in enumerate(l):
            X, Y = q % 3 * 620, q // 3 * 340
            t.paste(a, (X + 4, Y + 32))
            t.paste(b, (X + 310, Y + 32))
            d.text((X + 6, Y + 5), '%s   x %.0f  y %.0f  z %.0f mm   (rechts: von oben, x nach rechts, y nach oben)' % (form, *m), fill='black', font=schrift)
        t.save(o / ('tafel_%d.jpg' % (s // 9)), quality=85)
    (o / 'stuecke.json').write_text(json.dumps(alle, ensure_ascii=False), encoding='utf-8')


def dreh(w):
    x, y, z = np.radians([float(q) for q in w])
    c, s = np.cos, np.sin
    return np.array([[c(z), -s(z), 0], [s(z), c(z), 0], [0, 0, 1]]) @ np.array([[c(y), 0, s(y)], [0, 1, 0], [-s(y), 0, c(y)]]) @ np.array([[1, 0, 0], [0, c(x), -s(x)], [0, s(x), c(x)]])


def karte(v, f, x0, y0, z=1.0, nx=1, ny=1, oben=True):
    """how high its skin stands over every spot of a raster (or how low it hangs): the greatest of many points on it"""
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    l = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    rng = np.random.default_rng(2)
    i = rng.choice(len(l), 400_000, p=l / l.sum())
    s, t = rng.random(len(i)), rng.random(len(i))
    um = s + t > 1
    s[um], t[um] = 1 - s[um], 1 - t[um]
    p = np.r_[a[i] + (b[i] - a[i]) * s[:, None] + (c[i] - a[i]) * t[:, None], v]
    u, w = np.floor((p[:, 0] - x0) / z).astype(int), np.floor((p[:, 1] - y0) / z).astype(int)
    drin = (u >= 0) & (u < nx) & (w >= 0) & (w < ny)
    k = np.full(nx * ny, -np.inf)
    np.maximum.at(k, w[drin] * nx + u[drin], p[drin, 2] if oben else -p[drin, 2])
    return k


def bau(o):
    plan, fertig, aus = json.loads((o / 'plan.json').read_text(encoding='utf-8')), [], []
    for n, t in enumerate(plan['teile']):
        d = np.load(o / (t['form'] + '.npz'))
        if int(t.get('auf', -1)) == -2:          # (where the model itself has it, with all the others of the same model)
            fertig.append((d['v'], d['f']))
            continue
        v, f = d['v'] - (d['v'].max(0) + d['v'].min(0)) / 2, d['f']
        v = v @ dreh(t.get('drehen') or [0, 0, 0]).T * max(.01, float(t.get('massstab') or 1))
        v[:, 2] -= v[:, 2].min()
        auf = int(t.get('auf', -1))
        dx, dy = (float(q) for q in (t.get('versatz') or [0, 0])[:2])
        if 0 <= auf < n:          # (it is let down onto the other one until they touch, somewhere: into a hollow as well as onto a flat top)
            u, g = fertig[auf]
            m = (u.max(0) + u.min(0)) / 2
            v[:, 0] += m[0] + dx
            v[:, 1] += m[1] + dy
            x0, y0, z = v[:, 0].min() - 1, v[:, 1].min() - 1, max(.4, float((v[:, :2].max(0) - v[:, :2].min(0)).max()) / 260)
            nx, ny = (int(np.ceil((v[:, q].max() + 1 - w) / z)) for q, w in ((0, x0), (1, y0)))
            oben, unten = karte(u, g, x0, y0, z, nx, ny), -karte(v, f, x0, y0, z, nx, ny, oben=False)
            nah = np.isfinite(oben) & np.isfinite(unten)
            v[:, 2] += float((oben[nah] - unten[nah]).max()) if nah.any() else u[:, 2].max()
        else:
            v[:, 0] += dx
            v[:, 1] += dy
        v[:, 2] += float(t.get('hoehe') or 0)
        fertig.append((v, f))
    lo = min(v[:, 2].min() for v, _ in fertig)
    for n, (v, f) in enumerate(fertig):
        v = v - [0, 0, lo]
        a = np.zeros(len(f), np.dtype([('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')]))
        a['v'] = v[f]
        (o / ('teil_%d.stl' % n)).write_bytes(b'\0' * 80 + struct.pack('<I', len(f)) + a.tobytes())
        aus.append(dict(file='teil_%d.stl' % n, masse=[round(float(q), 1) for q in v.max(0) - v.min(0)], unten=round(float(v[:, 2].min()), 1), box=[round(float(q), 2) for q in (*v.min(0), *v.max(0))]))
    (o / 'bau.json').write_text(json.dumps(aus), encoding='utf-8')


if __name__ == '__main__':
    dict(zeig=zeig, bau=bau)[sys.argv[1]](Path(sys.argv[2]))

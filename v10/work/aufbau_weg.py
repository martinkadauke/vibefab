"""vibeFab: an order laid on what it could lie on, and cut out of what it could be made of, with the real tool path, so that collisions are understood in three-dimensional space. Run by werkstatt_aufbau.py as a process of its own (numpy, scipy, shapely; vibemill's path reader).

  in    {code, dateien: [{pfad, name, versatz, ecke, seite, T, werkzeuge: {number: [[form, r, h, name] …]}, stifte: {piece: [{name, x, y, d, oben}]}}], platten: {piece: {h, umriss, taster: [x, y, r, oben]}},
         stock: [l, b], stuecke: {id: {form}}}
  out   {dateien: {name: {tief, platten: {piece: {luft, stoesst: [{was, womit, um, x, y, z}], bett}}}}, stuecke: {id: {geht, dreh, x, y, ecke, rest, wege: […]}}, flaeche}

Places count from anchor 1, heights from the top of the board. A tool is a stack of discs (the module with the laser: a square), each from its own height upwards: bit, shank, collar, nut, the plate
under the spindle. What stands on the bed is a disc up to its height. Both are exact, nothing is rounded to a grid; only the wood of a board is laid out in squares of 2 mm."""
import json
import math
import sys

import numpy as np

import kontur as K

NAH = .5          # (closer than this counts as touching: a pin is never quite straight)
RASTER = 2.0


def _weg(pfad, bahn):
    e = bahn.lesen(pfad)
    if e.get('dreh'):
        return None
    f = lambda k: np.array([np.nan if v is None else v for v in e[k]], float)
    x, y, z = f('_x'), f('_y'), f('_z')
    n = len(x) - 1
    a, w = np.asarray(e['_art'][:n]), np.asarray(e['_wz'][:n])
    m = len(a)
    ok = ~(np.isnan(x[:m]) | np.isnan(x[1:m + 1]) | np.isnan(y[:m]) | np.isnan(y[1:m + 1]) | np.isnan(z[:m]) | np.isnan(z[1:m + 1]))
    return x[:m][ok], y[:m][ok], z[:m][ok], x[1:m + 1][ok], y[1:m + 1][ok], z[1:m + 1][ok], a[ok], w[ok]


def _luft(weg, schichten, cx, cy, R, oben):
    """(gap, layer, x, y, z) where the tool comes nearest to a disc that stands up to `oben`; a gap below zero: they touch, so deep"""
    x0, y0, z0, x1, y1, z1 = weg
    weit = max((r if form == 'rund' else r * 1.42) for form, r, h, _ in schichten) + R + 3
    q = (np.minimum(x0, x1) < cx + weit) & (np.maximum(x0, x1) > cx - weit) & (np.minimum(y0, y1) < cy + weit) & (np.maximum(y0, y1) > cy - weit)
    q &= np.minimum(z0, z1) < oben - min(h for _, _, h, _ in schichten) + 3
    i = np.nonzero(q)[0]
    best = (99.0, '', 0.0, 0.0, 0.0)
    if not len(i):
        return best
    lang = np.sqrt((x1[i] - x0[i]) ** 2 + (y1[i] - y0[i]) ** 2 + (z1[i] - z0[i]) ** 2)
    n = np.maximum(1, np.ceil(lang / .5)).astype(int)
    for a in range(0, len(i), 200000):          # (in pieces: a long job has millions of points)
        j, k = i[a:a + 200000], n[a:a + 200000]
        w = np.repeat(j, k + 1)
        t = (np.arange(len(w)) - np.repeat(np.cumsum(k + 1) - (k + 1), k + 1)) / np.repeat(k, k + 1)
        X, Y, Z = x0[w] + t * (x1[w] - x0[w]), y0[w] + t * (y1[w] - y0[w]), z0[w] + t * (z1[w] - z0[w])
        for form, r, h, name in schichten:
            d = (np.hypot(X - cx, Y - cy) if form == 'rund' else np.maximum(np.abs(X - cx), np.abs(Y - cy))) - R - r
            v = Z + h - oben
            g = np.where(d < 0, v, np.where(v < 0, d, np.hypot(np.maximum(d, 0), np.maximum(v, 0))))
            g = np.where((d < 0) & (v < 0), np.maximum(d, v), g)          # (both below zero: so far it would have to move to be free)
            m = int(g.argmin())
            if g[m] < best[0]:
                best = (float(g[m]), name, float(X[m]), float(Y[m]), float(Z[m]))
    return best


def _innen(P, x, y):
    """points in an outline"""
    drin, n = np.zeros(len(x), bool), len(P)
    for i in range(n):
        (ax, ay), (bx, by) = P[i], P[(i + 1) % n]
        if ay == by:
            continue
        q = (ay > y) != (by > y)
        drin ^= q & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
    return drin


def _platte(d, weg, name, p):
    """one job on one piece"""
    x0, y0, z0, x1, y1, z1, art, wz = weg
    (xo, yo), T = d['versatz'], d['T']
    x0, y0, x1, y1 = x0 + xo, y0 + yo, x1 + xo, y1 + yo
    hinder = [('Stift ' + s['name'] if s.get('name') else 'Stift', s['x'], s['y'], s['d'] / 2, -T + s['oben']) for s in (d.get('stifte') or {}).get(name) or []]
    tx, ty, tr, to = p['taster']
    hinder.append(('Werkzeugtaster', tx, ty, tr, -T - p['h'] + to))
    luft, out = 99.0, []
    for nr, schichten in d['werkzeuge'].items():
        q = wz == int(nr)
        if not q.any():
            continue
        s = (x0[q], y0[q], z0[q], x1[q], y1[q], z1[q])
        for was, cx, cy, R, oben in hinder:
            g, womit, x, y, z = _luft(s, schichten, cx, cy, R, oben)
            luft = min(luft, g)
            if g < NAH:
                out.append(dict(was=was, womit=womit, um=round(max(0.0, -g), 2), nah=round(g, 2), T=int(nr), x=round(x - xo, 1), y=round(y - yo, 1), z=round(z, 2)))
    # what goes past the piece: into the bed when it comes that far down
    u, tief = p.get('umriss') or [], (art == 1) & (np.minimum(z0, z1) < -T - .05)
    bett = None
    if len(u) > 2 and tief.any():
        i = np.nonzero(tief)[0]
        X, Y, Z = np.concatenate([x0[i], x1[i]]), np.concatenate([y0[i], y1[i]]), np.concatenate([z0[i], z1[i]])
        neben = ~_innen(u, X, Y)
        if neben.any():
            j = np.nonzero(neben)[0]
            j = j[int(Z[j].argmin())]
            bett = dict(tief=round(float(-Z[j] - T), 2), x=round(float(X[j] - xo), 1), y=round(float(Y[j] - yo), 1), an=bool(Z[j] < -T - p['h'] + .3))
    return dict(luft=round(luft, 2), stoesst=sorted(out, key=lambda q: q['nah']), bett=bett)


# ---------------------------------------------------------------- out of which piece of wood
def _bild(form, l, b, gut):
    """the wood of a piece as squares of 2 mm: True where it is sound"""
    n, m = max(1, int(round(l / RASTER))), max(1, int(round(b / RASTER)))
    X, Y = np.meshgrid((np.arange(n) + .5) * RASTER, (np.arange(m) + .5) * RASTER, indexing='ij')
    x, y = X.ravel(), Y.ravel()
    ok = np.ones(len(x), bool)
    if form.get('form') in ('rund', 'rohr'):
        ok &= np.hypot(x - l / 2, y - b / 2) <= l / 2
        if form.get('form') == 'rohr' and form.get('wand'):
            ok &= np.hypot(x - l / 2, y - b / 2) >= l / 2 - form['wand']
    elif len(form.get('umriss') or []) > 2:
        ok &= _innen(form['umriss'], x, y)
    if gut:
        for f in form.get('merkmale') or []:
            q = l / 2 if form.get('form') in ('rund', 'rohr') else 0          # (round pieces count from their middle)
            fx, fy, r = f.get('x') or 0, f.get('y') or 0, (f.get('d') or 0) / 2 + 1
            if f.get('art') in ('loch', 'riss', 'ast', 'fleck') and not (f.get('l') and f.get('b')):
                ok &= np.hypot(x - fx - q, y - fy - q) > r
            elif f.get('art') == 'langloch':
                w, h = math.radians(f.get('winkel') or 0), max(0.0, (f.get('l') or 0) - (f.get('d') or 0)) / 2
                u, v = (x - fx - q) * math.cos(w) + (y - fy - q) * math.sin(w), -(x - fx - q) * math.sin(w) + (y - fy - q) * math.cos(w)
                ok &= np.hypot(np.maximum(np.abs(u) - h, 0), v) > r
            elif f.get('art') == 'kontur':          # (cut out by an earlier order, exactly known: a millimetre to spare all round)
                P = K.punkte(f['zug'], .05)
                x0, y0, x1, y1 = min(p[0] for p in P) - 1, min(p[1] for p in P) - 1, max(p[0] for p in P) + 1, max(p[1] for p in P) + 1
                j = np.nonzero((x > x0) & (x < x1) & (y > y0) & (y < y1))[0]
                a, b = np.array(P), np.roll(np.array(P), -1, 0)
                d = b - a
                for h in range(0, len(j), 4000):
                    i = j[h:h + 4000]
                    u, v = x[i][:, None] - a[:, 0], y[i][:, None] - a[:, 1]
                    t = np.clip((u * d[:, 0] + v * d[:, 1]) / np.maximum((d ** 2).sum(1), 1e-12), 0, 1)
                    ok[i] &= ~_innen(P, x[i], y[i]) & (np.hypot(u - t * d[:, 0], v - t * d[:, 1]).min(1) > 1)
            elif f.get('art') in ('ausschnitt', 'nut', 'loch', 'riss', 'ast', 'fleck') and f.get('l') and (f.get('b') or f.get('d')):
                ok &= ~((x > fx + q - 1) & (x < fx + q + f['l'] + 1) & (y > fy + q - 1) & (y < fy + q + (f.get('b') or f['d']) + 1))
    return ok.reshape(n, m)


def _suche(brauch, form, l, b):
    """where the order's board lies in this piece: sound wood under all of it that becomes a part. Corners first: two edges are straight already"""
    from scipy.signal import fftconvolve
    out = None
    for gut in (True, False):
        holz = _bild(form, l, b, gut)
        for dreh in (0, 180, 90, 270):          # (along the grain first)
            q = np.rot90(brauch, dreh // 90)
            if q.shape[0] > holz.shape[0] or q.shape[1] > holz.shape[1]:
                continue
            fehlt = np.rint(fftconvolve((~holz).astype(float), q[::-1, ::-1].astype(float), mode='valid'))
            frei = np.argwhere(fehlt <= 0)
            if not len(frei):
                continue
            N, M = fehlt.shape[0] - 1, fehlt.shape[1] - 1
            weg = np.minimum(frei[:, 0], N - frei[:, 0]) + np.minimum(frei[:, 1], M - frei[:, 1]) + (frei[:, 0] > N / 2) * .1 + (frei[:, 1] > M / 2) * .2
            i, j = (int(v) for v in frei[int(weg.argmin())])
            r = dict(geht=gut, dreh=dreh, x=round(i * RASTER, 1), y=round(j * RASTER, 1), ecke=('h' if M and j > M / 2 else 'v') + ('r' if N and i > N / 2 else 'l') if i in (0, N) and j in (0, M) else '')
            if gut and dreh in (0, 180):
                return r
            out = out or r
        if out and out['geht']:
            return out
    return out


def _teil(wege, l, b):
    """what of the order's board is needed: everything inside the lines that are cut right through; without such lines all that is milled or burned. Turned over, a board is its own mirror image:
    the side with the through cuts counts"""
    from scipy import ndimage
    seiten = {}
    for w, T, ecke, seite in wege:
        t = (w[6] == 1) & (np.maximum(w[2], w[5]) <= -T + .6)
        seiten[seite] = seiten.get(seite, 0) + float(np.hypot(w[3] - w[0], w[4] - w[1])[t].sum())
    nimm = max(seiten, key=seiten.get)
    n, m = max(1, int(round(l / RASTER))), max(1, int(round(b / RASTER)))
    durch, alles = np.zeros((n, m), bool), np.zeros((n, m), bool)
    for weg, T, ecke, seite in wege:
        if seite != nimm:
            continue
        x0, y0, z0, x1, y1, z1, art, wz = weg
        x0, x1, y0, y1 = x0 - ecke[0], x1 - ecke[0], y0 - ecke[1], y1 - ecke[1]
        for ziel, q in ((durch, (art == 1) & (np.maximum(z0, z1) <= -T + .6)), (alles, (art == 1) & (np.minimum(z0, z1) < -.3))):
            i = np.nonzero(q)[0]
            if not len(i):
                continue
            k = np.maximum(1, np.ceil(np.hypot(x1[i] - x0[i], y1[i] - y0[i]) / (RASTER / 2))).astype(int)
            w = np.repeat(i, k + 1)
            t = (np.arange(len(w)) - np.repeat(np.cumsum(k + 1) - (k + 1), k + 1)) / np.repeat(k, k + 1)
            u, v = np.floor((x0[w] + t * (x1[w] - x0[w])) / RASTER).astype(int), np.floor((y0[w] + t * (y1[w] - y0[w])) / RASTER).astype(int)
            g = (u >= 0) & (u < n) & (v >= 0) & (v < m)
            ziel[u[g], v[g]] = True
    voll = ndimage.binary_fill_holes(ndimage.binary_closing(np.pad(durch, 3), iterations=2))[3:-3, 3:-3] if durch.any() else durch
    if voll.sum() < 1.5 * durch.sum() or voll.sum() * RASTER ** 2 < 150:          # (only slits, or nothing at all: then all of it)
        voll = ndimage.binary_closing(np.pad(alles, 3), iterations=2)[3:-3, 3:-3] if alles.any() else np.ones((n, m), bool)
    return ndimage.binary_dilation(voll, iterations=1)


def rechne(d):
    sys.path.insert(0, d['code'])
    sys.dont_write_bytecode = True
    from vibemill.app import bahn
    out, wege, l, b = dict(dateien={}, stuecke={}), [], *d['stock']
    for f in d['dateien']:
        w = _weg(f['pfad'], bahn)
        if w is None or not len(w[0]):
            continue
        wege.append((w, f['T'], f['ecke'], f.get('seite') or ''))
        q = w[6] == 1
        out['dateien'][f['name']] = dict(tief=round(float(-w[5][q].min()), 2) if q.any() else 0.0, platten={k: _platte(f, w, k, p) for k, p in d['platten'].items()})
    if d.get('stuecke') and wege and l and b:
        brauch = _teil(wege, l, b)
        out['flaeche'] = round(float(brauch.sum()) * RASTER ** 2)
        for k, s in d['stuecke'].items():
            f = s['form']
            L, B = (f['d'], f['d']) if f.get('form') in ('rund', 'rohr') else (f.get('l') or 0, f.get('b') or 0)
            out['stuecke'][k] = _suche(brauch, f, L + .9, B + .9) if L and B else None          # (a hair short is not too small)
    return out


if __name__ == '__main__':
    print(json.dumps(rechne(json.load(sys.stdin))))

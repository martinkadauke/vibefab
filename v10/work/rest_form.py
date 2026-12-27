"""what is left of a board after an order, exactly. Leftover boards at the end of a job can be marked as workpieces, and such a board must already carry its cut-out holes as CAD, or better as a mathematical equation.

Run by werkstatt_rest.py on the compute server (numpy, scipy; vibemill's path reader).
  in    {code, stock: [l, b, t], heim: 'A'|'B', dateien: [{pfad, name, seite: 'A'|'B', ecke: [x, y], werkzeuge: {number: {d, typ, winkel}}}], da: [features that are known already, as the board lies at `heim`]}
  out   {merkmale: [{art: kontur|loch, seite, tiefe, zug | x, y, d}], teile, rest_mm2, frei: [x, y, l, b], ganz}

How: the real paths of every file that ran, each bit in its true shape, give the depth everywhere (squares of 0.25 mm: only to see what hangs together). What a cut all round separates is the part, and falls out with
the kerf, also when it hung on tabs. The outlines are not taken from the squares: every point of an edge is moved to where the edge of the bit really was, then all is written as few lines and arcs (kontur.py, a
hundredth of a millimetre). A board is turned over its long edge: x stays, y runs the other way."""
import json
import math
import sys

import numpy as np

import kontur as K

RES = .25
AB = .3          # (mm) less is a scratch
HAUT = 1.2          # (mm) so little wood left counts as cut through: the user breaks it out
GLEICH = .12          # (mm) two edges closer than this, one from each side, are one
X0, Y0, Z0, X1, Y1, Z1, R, FORM, D, W, ZUG = range(11)          # the columns of a move: from, to, half the width it leaves on top, then the bit: 0 flat, 1 ball, 2 pointed; its radius; its angle; the number of its run


def _lesen(f, bahn):
    """the cutting moves of a file on its board, front left corner 0/0"""
    e = bahn.lesen(f['pfad'])
    if e.get('dreh'):
        return None
    g = lambda k: np.array([np.nan if v is None else v for v in e[k]], float)
    x, y, z = g('_x') - f['ecke'][0], g('_y') - f['ecke'][1], g('_z')
    n = min(len(x) - 1, len(e['_art']))
    return wege(x[:n + 1], y[:n + 1], z[:n + 1], np.asarray(e['_art'][:n]) == 1, np.asarray(e['_wz'][:n]), f.get('werkzeuge') or {})


def wege(x, y, z, schnitt, wz, werkzeuge):
    n = len(x) - 1
    S = np.zeros((n, 11))
    S[:, X0:R] = np.stack([x[:-1], y[:-1], z[:-1], x[1:], y[1:], z[1:]], 1)
    tief = -np.minimum(S[:, Z0], S[:, Z1])
    ok = schnitt & ~np.isnan(S).any(1) & (tief > .05)
    for t in np.unique(wz[ok]):
        q, b = ok & (wz == t), werkzeuge.get(str(int(t)))
        if not b or not b.get('d'):          # (the laser takes nothing away that counts)
            ok &= ~q
            continue
        r, w, d = float(b['d']) / 2, math.tan(math.radians(float(b.get('winkel') or 30) / 2)), np.maximum(0, tief[q] - .05)
        form = {'kugel': 1, 'v': 2, 'fase': 2}.get(b.get('typ'), 0)
        S[q, FORM], S[q, D], S[q, W] = form, r, w
        S[q, R] = r if form == 0 else np.sqrt(np.maximum(0, r * r - np.maximum(0, r - d) ** 2)) if form == 1 else np.minimum(r, .1 + d * w)
    i = np.nonzero(ok)[0]
    if len(i):          # (a run: cut without coming out of the wood. Straight up over a tab and down again behind it is still the same)
        hoch = np.r_[0, np.cumsum(np.nan_to_num(np.maximum(S[:, Z0], S[:, Z1]), nan=9.0) > .01)]          # (how many moves so far were above the board)
        fort = np.hypot(S[i[1:], X0] - S[i[:-1], X1], S[i[1:], Y0] - S[i[:-1], Y1]) < .02
        S[i, ZUG] = np.cumsum(np.r_[0, ~(fort & (hoch[i[1:]] == hoch[i[:-1] + 1]))])
    return S[i]


def _proben(S, schritt):
    """points along the moves -> (move, x, y, z)"""
    k = np.maximum(1, np.ceil(np.hypot(S[:, X1] - S[:, X0], S[:, Y1] - S[:, Y0]) / schritt)).astype(int)
    w = np.repeat(np.arange(len(S)), k + 1)
    f = (np.arange(len(w)) - np.repeat(np.cumsum(k + 1) - (k + 1), k + 1)) / np.repeat(k, k + 1)
    return w, S[w, X0] + f * (S[w, X1] - S[w, X0]), S[w, Y0] + f * (S[w, Y1] - S[w, Y0]), S[w, Z0] + f * (S[w, Z1] - S[w, Z0])


def _tiefe(S, nx, ny):
    """how deep, on squares: the lowest point of the bit over each square, widened by the shape of the bit"""
    from scipy import ndimage
    aus = np.zeros((nx, ny), np.float32)
    for form, r, tan in sorted({tuple(q) for q in np.round(S[:, [FORM, D, W]], 4)}):
        q = S[(np.abs(S[:, FORM] - form) < .1) & (np.abs(S[:, D] - r) < 1e-3) & (np.abs(S[:, W] - tan) < 1e-3)]
        w, x, y, z = _proben(q, RES * .7)
        n = int(math.ceil(r / RES)) + 1
        i, j = np.floor(x / RES).astype(int) + n, np.floor(y / RES).astype(int) + n
        g = (i >= 0) & (i < nx + 2 * n) & (j >= 0) & (j < ny + 2 * n)
        m = np.full((nx + 2 * n, ny + 2 * n), -99, np.float32)
        np.maximum.at(m, (i[g], j[g]), -z[g].astype(np.float32))
        u, v = np.meshgrid(np.arange(-n, n + 1) * RES, np.arange(-n, n + 1) * RES, indexing='ij')
        ab = np.hypot(u, v)
        fuss = ab <= max(r, RES * .75)
        hoch = np.zeros_like(ab) if form == 0 else r - np.sqrt(np.maximum(0, r * r - np.minimum(ab, r) ** 2)) if form == 1 else np.maximum(0, ab - .1) / max(tan, 1e-3)
        np.maximum(aus, ndimage.grey_dilation(m, footprint=fuss, structure=-hoch.astype(np.float32))[n:-n, n:-n], out=aus)
    return aus


class Feld:
    """how far a point is from the edge of what these moves have swept (below zero: inside), and where to"""

    def __init__(self, S):
        from scipy.spatial import cKDTree
        self.teile = []
        for r in np.unique(np.round(S[:, R], 2)):
            q = S[np.abs(S[:, R] - r) <= .0051]
            w, x, y, _ = _proben(q, .4)
            self.teile.append((q, w, cKDTree(np.column_stack([x, y]))))

    def __call__(self, P):
        best, ziel = np.full(len(P), 1e9), np.zeros((len(P), 2))
        for S, w, baum in self.teile:
            k = min(6, len(w))
            _, i = baum.query(P, k=k)
            i = w[np.asarray(i).reshape(len(P), k)]
            a, d = S[i][:, :, [X0, Y0]], S[i][:, :, [X1, Y1]] - S[i][:, :, [X0, Y0]]
            l = (d ** 2).sum(2)
            t = np.clip(np.where(l > 1e-12, ((P[:, None] - a) * d).sum(2) / np.maximum(l, 1e-12), 0), 0, 1)
            c = a + t[:, :, None] * d
            f = np.hypot(*(P[:, None] - c).transpose(2, 0, 1)) - S[i][:, :, R]
            j = f.argmin(1)
            n = np.arange(len(P))
            besser = f[n, j] < best
            best[besser], ziel[besser] = f[n, j][besser], c[n, j][besser]
        return best, ziel


def _treppe(q):
    """round the squares of one place (its holes are filled), the place on the left -> corners"""
    q = np.pad(q, 1)
    nach = {}
    for i, j in np.argwhere(q):
        for di, dj, a, b in ((0, -1, (i, j), (i + 1, j)), (1, 0, (i + 1, j), (i + 1, j + 1)), (0, 1, (i + 1, j + 1), (i, j + 1)), (-1, 0, (i, j + 1), (i, j))):
            if not q[i + di, j + dj]:
                nach.setdefault((int(a[0]), int(a[1])), []).append((int(b[0]), int(b[1])))
    best = []
    while nach:
        s = min(nach)
        zug, p, vor = [s], s, None
        while True:
            l = nach[p]
            n = l[0] if len(l) == 1 or vor is None else max(l, key=lambda c: vor[0] * (c[1] - p[1]) - vor[1] * (c[0] - p[0]))          # (two places touch at a corner: stay with the own one)
            l.remove(n)
            if not l:
                del nach[p]
            vor, p = (n[0] - p[0], n[1] - p[1]), n
            if p == s:
                break
            zug.append(p)
        if len(zug) > len(best):
            best = zug
    return (np.array(best, float) - 1) * RES


def _rand(q, feld):
    """the edge of a place as the bit really made it -> points, a tenth of a millimetre apart"""
    from scipy import ndimage
    q = ndimage.binary_fill_holes(q)
    P = _treppe(q)
    d = np.roll(P, -1, 0) - P
    P = np.vstack([P + d * f for f in (0, .4, .8)]).reshape(3, -1, 2).transpose(1, 0, 2).reshape(-1, 2)
    P = np.stack([ndimage.gaussian_filter1d(P[:, a], 2.0, mode='wrap') for a in (0, 1)], 1)          # (the steps taken out: the way to the edge goes straight)
    for _ in range(12):
        f, c = feld(P)
        v = P - c
        l = np.maximum(np.hypot(v[:, 0], v[:, 1]), 1e-9)
        P = P - (np.clip(f, -.5, .5) / l)[:, None] * v
        if np.abs(f).max() < 2e-4:
            break
    aus = [P[0]]
    for p in P[1:]:
        if np.hypot(*(p - aus[-1])) > .03:
            aus.append(p)
    n = len(aus)
    gut = [aus[i] for i in range(n) if (aus[i] - aus[i - 1]) @ (aus[(i + 1) % n] - aus[i]) > -1e-4]          # (no step back)
    return np.array(gut)


def _was_faellt(dick, durch, da, T):
    """what a cut all round separates, with its kerf -> (squares, how many parts). Tabs hold a part at three or four places, and it is thinner itself than the board was: so wood counts as in the way only as far as
    needed, thicker and thicker, until something comes free that is cut round for more than half of it"""
    from scipy import ndimage
    fern = ndimage.distance_transform_edt(~durch) * RES if durch.any() else np.full(dick.shape, 1e9)
    for grenze in (HAUT, .15 * T, .25 * T, .4 * T, .55 * T, .7 * T):
        kerbe = (dick <= grenze) & ~da
        fest, n = ndimage.label(~kerbe & ~da)
        groesse = np.bincount(fest.ravel(), minlength=n + 1)
        rand = set(np.concatenate([fest[0], fest[-1], fest[:, 0], fest[:, -1]]).tolist()) - {0}
        kern = max(rand or range(1, n + 1), key=lambda i: groesse[i], default=0)          # (the rest is the biggest piece at the board's edge)
        ringe, _ = ndimage.label(kerbe, structure=np.ones((3, 3)))
        weg, teile = np.zeros(dick.shape, bool), 0
        for i in range(1, n + 1):
            if i == kern or groesse[i] * RES ** 2 < 4:
                continue
            ich = ndimage.binary_fill_holes(fest == i)
            um = ndimage.binary_dilation(ich, iterations=1) & ~ich
            if um.any() and (fern[um] < 5).mean() > .5:
                r = np.isin(ringe, list(set(ringe[ndimage.binary_dilation(ich, iterations=2) & kerbe].tolist()) - {0}))
                weg |= ich | r
                teile += groesse[i] * RES ** 2 > 80
        if teile:
            return ndimage.binary_fill_holes(weg), int(teile)
    return np.zeros(dick.shape, bool), 0


def _loch(q, t, tief, feld, T, durch):
    """the hole that is really through at this place: made by the runs that went all the way, also where they were lifted over a tab -> (its edge, squares)"""
    from scipy import ndimage
    nahe = ndimage.binary_dilation(q, iterations=3)
    da = {s: float(np.median(t[s][q & durch])) if (q & durch).any() else 0.0 for s in feld}          # (the kerf is most of it; a screw's hole in the part is deeper and does not count)
    felder = {}
    for s in feld:
        braucht = T - sum(v for u, v in da.items() if u != s) - HAUT - .05
        if da[s] < max(AB, braucht):
            continue
        S = tief[s]
        i, j = (np.clip(np.floor((S[:, a] + S[:, b]) / 2 / RES).astype(int), 0, n - 1) for a, b, n in ((X0, X1, q.shape[0]), (Y0, Y1, q.shape[1])))
        laeufe = np.unique(S[(-np.minimum(S[:, Z0], S[:, Z1]) >= braucht) & nahe[i, j], ZUG])
        if len(laeufe):
            felder[s] = Feld(S[np.isin(S[:, ZUG], laeufe) & nahe[i, j]])
    allein = [s for s in felder if da[s] >= T - HAUT - .05]
    if allein:
        felder = {s: felder[s] for s in allein[:1]}
    if not felder:
        return None, None
    F = list(felder.values())

    def feldlinie(P):          # (cut from both sides: through is only what both have taken)
        r = [f(P) for f in F]
        f, c = r[0]
        for g, e in r[1:]:
            weiter = g > f
            f, c = np.where(weiter, g, f), np.where(weiter[:, None], e, c)
        return f, c
    i, j = np.nonzero(nahe)
    m = np.zeros(q.shape, bool)
    m[i, j] = feldlinie(np.column_stack([(i + .5) * RES, (j + .5) * RES]))[0] <= 0
    voll = ndimage.binary_fill_holes(m)
    if voll.sum() < .5 * q.sum():          # (the ring does not close: lifted out at the tabs. Then the kerf as a whole is the hole)
        s = max(feld, key=lambda s: da[s])
        voll = ndimage.binary_fill_holes(q)
        return _rand(voll, feld[s]), voll
    marken, n = ndimage.label(voll)
    voll = marken == int(np.bincount(marken.ravel())[1:].argmax()) + 1
    return _rand(voll, feldlinie), voll


def _merkmal(P, tiefe, seite, tol=.01):
    z = K.pruefen(K.aus_punkten(P.tolist(), tol)) if len(P) > 5 else None
    if not z:
        return None
    k, tiefe = K.kreis(z, .04), round(float(tiefe), 2)
    return dict(art='loch', seite=seite, x=round(k[0], 2), y=round(k[1], 2), d=round(k[2], 2), tiefe=tiefe) if k else dict(art='kontur', seite=seite, zug=z, tiefe=tiefe)


def _rechteck(frei):
    """the biggest free rectangle in the squares -> (i, j, how many i, how many j)"""
    best, h = (0, 0, 0, 0, 0), np.zeros(frei.shape[1], int)
    for i in range(frei.shape[0]):
        h = np.where(frei[i], h + 1, 0)
        st = []
        for j in range(len(h) + 1):
            v, a = (int(h[j]) if j < len(h) else 0), j
            while st and st[-1][1] >= v:
                a, u = st.pop()
                if u * (j - a) > best[0]:
                    best = (u * (j - a), i - u + 1, a, u, j - a)
            st.append((a, v))
    return best[1:]


def _da(merkmale, T, nx, ny):
    """what is missing already, on squares"""
    da = np.zeros((nx, ny), bool)
    for m in merkmale:
        if m.get('tiefe') and m['tiefe'] < T - HAUT:
            continue
        P = K.punkte(m['zug'], .05) if m['art'] == 'kontur' else K.punkte([[m['x'] + m['d'] / 2, m['y'], 1], [m['x'] - m['d'] / 2, m['y'], 1]], .05) if m['art'] == 'loch' else K.rechteck(m['x'], m['y'], m['l'], m['b']) if m['art'] in ('ausschnitt', 'nut') else None
        if not P:
            continue
        i0, i1 = max(0, int(min(p[0] for p in P) / RES) - 1), min(nx, int(max(p[0] for p in P) / RES) + 2)
        j0, j1 = max(0, int(min(p[1] for p in P) / RES) - 1), min(ny, int(max(p[1] for p in P) / RES) + 2)
        if i1 <= i0 or j1 <= j0:
            continue
        x, y = np.meshgrid((np.arange(i0, i1) + .5) * RES, (np.arange(j0, j1) + .5) * RES, indexing='ij')
        drin, n = np.zeros(x.shape, bool), len(P)
        for a in range(n):
            (ax, ay), (bx, by) = P[a][:2], P[(a + 1) % n][:2]
            if ay != by:
                drin ^= ((ay > y) != (by > y)) & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
        da[i0:i1, j0:j1] |= drin
    return da


def rechne(d, lesen=None):
    from scipy import ndimage
    if lesen is None:
        sys.path.insert(0, d['code'])
        sys.dont_write_bytecode = True
        from vibemill.app import bahn
        lesen = lambda f: _lesen(f, bahn)
    L, B, T = (float(v) for v in d['stock'])
    nx, ny, heim = int(math.ceil(L / RES)), int(math.ceil(B / RES)), d['heim']
    w, lauf = {'A': [], 'B': []}, 0
    for f in d['dateien']:
        S = lesen(f)
        if S is not None and len(S):
            if f['seite'] != heim:          # (as if one looked through the board)
                S = S.copy()
                S[:, [Y0, Y1]] = B - S[:, [Y0, Y1]]
            S[:, ZUG] += lauf
            lauf = S[:, ZUG].max() + 1
            w[f['seite']].append(S)
    w = {k: np.vstack(v) if v else np.zeros((0, 11)) for k, v in w.items()}
    da = _da(d.get('da') or [], T, nx, ny)
    t = {k: _tiefe(S, nx, ny) for k, S in w.items()}
    tief = {k: S[-np.minimum(S[:, Z0], S[:, Z1]) >= AB] for k, S in w.items()}
    feld = {k: Feld(S) for k, S in tief.items() if len(S)}
    dick = np.where(da, 0.0, T - t['A'] - t['B'])
    durch = (dick <= HAUT) & ~da
    weg, stuecke = _was_faellt(dick, durch, da, T)
    out = []
    # ---- what comes out: the hole itself, and on each side the step round it when that side was cut wider
    alle, k = ndimage.label(weg | durch)
    for i in range(1, k + 1):
        q = alle == i
        if q.sum() * RES ** 2 < 2:
            continue
        loch, maske = _loch(q, t, tief, feld, T, durch)
        if loch is None:
            continue
        m = _merkmal(loch, 0, 'oben')
        if m:
            out.append(m)
        for s in feld:
            breit = ndimage.binary_fill_holes(q & (t[s] >= AB) | maske)
            stufe = breit & ~ndimage.binary_dilation(maske, iterations=2)
            if stufe.sum() * RES ** 2 < 4:
                continue
            m = _merkmal(_rand(breit, feld[s]), float(np.percentile(t[s][stufe], 90)), 'oben' if s == heim else 'unten', .04)          # (the ledge: a roughing bit's steps are not worth a line each)
            if m:
                out.append(m)
    # ---- what stays but is not whole any more
    fehlt = weg | durch | da
    for s in feld:
        q0, k = ndimage.label((t[s] >= AB) & ~ndimage.binary_dilation(fehlt, iterations=2))
        for i in range(1, k + 1):
            q = q0 == i
            if q.sum() * RES ** 2 >= 3:
                m = _merkmal(_rand(q, feld[s]), float(t[s][q].max()), 'oben' if s == heim else 'unten')
                if m:
                    out.append(m)
    # ---- what it is still good for
    ganz, f = ~fehlt & (dick > T - AB), max(1, int(round(2 / RES)))
    i, j, u, v = _rechteck(ganz[:nx // f * f, :ny // f * f].reshape(nx // f, f, ny // f, f).all((1, 3)))
    return dict(merkmale=out, teile=stuecke, rest_mm2=round(float((~fehlt).sum()) * RES ** 2), frei=[round(q * f * RES, 1) for q in (i, j, u, v)], ganz=not out)


if __name__ == '__main__':
    e = json.load(open(sys.argv[1], encoding='utf-8')) if len(sys.argv) > 1 else json.load(sys.stdin)
    a = json.dumps(rechne(e))
    if len(sys.argv) > 2:
        open(sys.argv[2], 'w', encoding='utf-8').write(a)
    else:
        print(a)

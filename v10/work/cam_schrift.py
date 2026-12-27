"""vibeFab: letters on wood (cam_lauf.py writes with them).

The fonts lie in vibe-schriften.json, the same file the page draws from: what the user sees while typing is what is burnt or milled. Everything here is geometry in the frame of the words:
millimetres, x along the line, y up, the middle of the words at 0/0. Nothing here knows a mill.

  setze     words, font, height -> letters as areas, or as lines (the font "linie" is one stroke per line)
  furchen   areas -> the way of a pointed bit through them: along the middle, as deep as the letter is wide there (the pointed bit just touches both edges), up to the surface in every corner,
            and where a letter is wider than the bit may go deep, a level floor. That is what sign makers call V carving
  zeilen    areas -> rows of pixels for the laser, as vibemill's own laser generator takes them"""
import json
import math
import re
from pathlib import Path

import numpy as np
import shapely
from scipy.spatial import Voronoi
from shapely import affinity
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union


def enthaelt(q, x, y):
    """which of these points lie in q? Prepared first: otherwise every point is compared with every corner, and a labyrinth of twenty thousand corners on a grid of a million cells never finished (25 minutes at one step, then stopped)"""
    shapely.prepare(q)
    return shapely.contains_xy(q, x, y)

WINKEL_AB = 40.0          # degrees: a corner sharper than this gets a branch of the way up to its tip; what is flatter is a bend


def lade():
    """the letters: beside the plan where it is computed, else the page's own file"""
    hier = Path(__file__).resolve().parent
    p = next((p for p in (Path('schriften.json'), hier / 'schriften.json', hier.parent / 'page' / 'vibe-schriften.json') if p.is_file()), None)
    if not p:
        raise FileNotFoundError('vibe-schriften.json')
    return json.loads(p.read_text(encoding='utf-8'))


# ---------------------------------------------------------------- words -> outlines
def _punkte(pfad, s, tol):
    """'M..L..Q..Z' -> [(points, closed)], in millimetres; curves in pieces that stay within tol of them"""
    out, jetzt = [], []
    for art, zahlen in re.findall(r'([MLQZHV])([^MLQZHV]*)', pfad):
        z = [float(v) * s for v in re.findall(r'-?\d+(?:\.\d+)?', zahlen)]
        if art == 'M':
            if len(jetzt) > 1:
                out.append((jetzt, False))
            jetzt = [(z[0], z[1])]
            z, art = z[2:], 'L'
        if art == 'L':
            jetzt += list(zip(z[::2], z[1::2]))
        elif art == 'H':
            jetzt += [(v, jetzt[-1][1]) for v in z]
        elif art == 'V':
            jetzt += [(jetzt[-1][0], v) for v in z]
        elif art == 'Q':
            for k in range(0, len(z) - 3, 4):
                (ax, ay), (bx, by, cx, cy) = jetzt[-1], z[k:k + 4]
                n = max(1, int(math.ceil(math.sqrt(math.hypot(ax - 2 * bx + cx, ay - 2 * by + cy) / (4 * tol)))))
                jetzt += [((1 - t) ** 2 * ax + 2 * t * (1 - t) * bx + t * t * cx, (1 - t) ** 2 * ay + 2 * t * (1 - t) * by + t * t * cy) for t in (i / n for i in range(1, n + 1))]
        elif art == 'Z' and jetzt:
            out.append((jetzt, True))
            jetzt = []
    if len(jetzt) > 1:
        out.append((jetzt, False))
    return out


def _flaeche(ringe):
    """the contours of one letter -> its area. The outer ones run the other way round than the holes; the biggest is an outer one"""
    p = [Polygon(r) for r, _ in ringe if len(r) > 2]
    p = [(q if q.is_valid else q.buffer(0), shapely.is_ccw(shapely.LinearRing(r))) for q, (r, _) in zip(p, [x for x in ringe if len(x[0]) > 2])]
    p = [(q, d) for q, d in p if not q.is_empty]
    if not p:
        return Polygon()
    aussen = max(p, key=lambda v: v[0].area)[1]
    return unary_union([q for q, d in p if d == aussen]).difference(unary_union([q for q, d in p if d != aussen]))


def zeilen_von(text):
    """what the user typed -> its lines; at most four, no empty ones around them"""
    return [' '.join(z.split()) for z in str(text or '').replace('\r', '\n').split('\n') if z.strip()][:4]


def setze(schriften, schrift, text, hoehe, tol=.01):
    """-> dict(flaechen: the letters as areas, linien: as lines (only the font of lines), breite, hoch: what the ink takes, oben: how far it reaches up from 0, fehlt: signs the font has not)"""
    f = schriften[schrift]
    s, kern, strich = hoehe / f['cap'], f['kern'], bool(f.get('strich'))
    zl, flaechen, linien, fehlt = zeilen_von(text), [], [], []
    abstand = f['zeile'] * hoehe
    y0 = (hoehe - (len(zl) - 1) * abstand) / 2          # (the block from the first line's capitals down to the last base line has its middle at 0)
    for k, z in enumerate(zl):
        x, vor, teile, lin = 0.0, '', [], []
        for c in z:
            g = f['zeichen'].get(c)
            if g is None:
                if c not in fehlt:
                    fehlt.append(c)
                continue
            x += kern.get(vor + c, 0) * s if vor else 0
            for p, zu in _punkte(g[1], s, tol):
                lin.append(([(a + x, b) for a, b in p] + ([(p[0][0] + x, p[0][1])] if zu and p[0] != p[-1] else [])))
            if not strich:
                a = _flaeche(_punkte(g[1], s, tol))
                if not a.is_empty:
                    teile.append(affinity.translate(a, x, 0))
            x, vor = x + g[0] * s, c
        if not lin:
            continue
        u = [q[0] for l in lin for q in l]
        dx, dy = -(min(u) + max(u)) / 2, y0 - hoehe - k * abstand + (len(zl) - 1) * abstand
        flaechen += [affinity.translate(t, dx, dy) for t in teile]
        linien += [[(a + dx, b + dy) for a, b in l] for l in lin] if strich else []
    ganz = [q for q in getattr(unary_union(flaechen), 'geoms', [unary_union(flaechen)]) if not q.is_empty] if flaechen else []
    mitten = [y0 - hoehe - k * abstand + (len(zl) - 1) * abstand + .35 * hoehe for k in range(len(zl))]          # (as they are written: line by line, from left to right, a dot with its letter)
    ganz.sort(key=lambda q: (min(range(len(mitten)), key=lambda k: abs(q.centroid.y - mitten[k])), q.bounds[0]))
    box = unary_union([*ganz, *(LineString(l) for l in linien if len(l) > 1)]).bounds if ganz or linien else (0, 0, 0, 0)
    return dict(flaechen=ganz, linien=linien, box=[float(v) for v in box], fehlt=fehlt, zeilen=len(zl))


def strichbreite(hoehe):
    """how thick a line of the font of lines looks best: a tenth of the letters' height, never thinner than what a laser or a pointed bit leaves anyway"""
    return max(.35, .1 * hoehe)


def als_flaechen(satz, breite):
    """the letters as areas, also those of the font of lines (the laser fills areas)"""
    if satz['flaechen'] or not satz['linien']:
        return satz['flaechen']
    g = unary_union([LineString(l).buffer(breite / 2, quad_segs=8) for l in satz['linien'] if len(l) > 1])
    return [q for q in getattr(g, 'geoms', [g]) if not q.is_empty]


# ---------------------------------------------------------------- the way of a pointed bit
def _proben(ring, h):
    """points along a ring, h apart at most, every corner among them"""
    p = np.asarray(ring.coords)[:-1]
    q = np.roll(p, -1, axis=0)
    n = np.maximum(1, np.ceil(np.hypot(*(q - p).T) / h).astype(int))
    t = np.concatenate([np.arange(k) / k for k in n])
    a, b = np.repeat(p, n, axis=0), np.repeat(q, n, axis=0)
    return a + (b - a) * t[:, None]


def mitte(q, h):
    """the middle lines of one area (its medial axis), from the Voronoi diagram of points on its edge -> (nodes [x, y, distance to the edge], pieces [(i, j, angle)]). angle: how far apart, seen from the
    middle, the two nearest points of the edge lie: 180 between two parallel edges, less where it runs into a corner"""
    pts = np.concatenate([_proben(r, h) for r in (q.exterior, *q.interiors)])
    if len(pts) < 4:
        return np.zeros((0, 3)), []
    v = Voronoi(pts)
    rv = np.asarray(v.ridge_vertices)
    rp = np.asarray(v.ridge_points)
    gut = (rv >= 0).all(axis=1)
    rv, rp = rv[gut], rp[gut]
    shapely.prepare(q)
    drin = enthaelt(q, v.vertices[:, 0], v.vertices[:, 1])
    gut = drin[rv].all(axis=1)
    rv, rp = rv[gut], rp[gut]
    if not len(rv):
        return np.zeros((0, 3)), []
    r = np.linalg.norm(v.vertices[rv] - pts[rp[:, 0]][:, None], axis=2)          # (both ends of a piece, to one of its two nearest points)
    sehne = np.linalg.norm(pts[rp[:, 0]] - pts[rp[:, 1]], axis=1)
    win = np.degrees(2 * np.arcsin(np.minimum(1, sehne / np.maximum(2 * r.max(axis=1), 1e-9))))
    gut = win > WINKEL_AB
    rv, r, win = rv[gut], r[gut], win[gut]
    nr, neu = np.unique(rv, return_inverse=True)
    neu = neu.reshape(rv.shape)
    abst = np.zeros(len(nr))
    np.maximum.at(abst, neu.ravel(), r.ravel())
    return np.column_stack([v.vertices[nr], abst]), [(int(a), int(b), float(w)) for (a, b), w in zip(neu, win) if a != b]


def spitzen(q):
    """the corners of an area that point outwards, sharp enough for a branch -> [(x, y)]"""
    out = []
    for ring, vor in [(q.exterior, 1), *((r, -1) for r in q.interiors)]:
        p = np.asarray(ring.coords)[:-1]
        if not shapely.is_ccw(ring) == (vor > 0):
            p = p[::-1]
        a, b = p - np.roll(p, 1, axis=0), np.roll(p, -1, axis=0) - p
        w = np.degrees(np.arctan2(a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0], (a * b).sum(axis=1)))
        out += [tuple(x) for x in p[w > WINKEL_AB]]
    return out


def _ketten(n, stuecke):
    """the pieces of a graph -> chains of nodes between its forks and ends"""
    nach = [[] for _ in range(n)]
    for k, (a, b, _) in enumerate(stuecke):
        nach[a].append((b, k))
        nach[b].append((a, k))
    benutzt, out = np.zeros(len(stuecke), bool), []

    def lauf(i, j, k):
        w = [i, j]
        benutzt[k] = True
        while len(nach[w[-1]]) == 2:
            z = next(((b, q) for b, q in nach[w[-1]] if not benutzt[q]), None)
            if not z:
                break
            benutzt[z[1]] = True
            w.append(z[0])
        return w
    for i in range(n):
        if len(nach[i]) not in (0, 2):
            for j, k in nach[i]:
                if not benutzt[k]:
                    out.append(lauf(i, j, k))
    for k, (a, b, _) in enumerate(stuecke):          # (what is left are closed rounds: an O)
        if not benutzt[k]:
            out.append(lauf(a, b, k))
    return out


def _duenn(p, tol=.006):
    """points (n, 3) that lie on the line between others fall away"""
    n, keep, a, k = len(p), [0], 0, 2
    while k < n:
        g = p[k] - p[a]
        l2 = float(g @ g)
        t = np.clip(((p[a:k + 1] - p[a]) @ g) / l2, 0, 1) if l2 > 1e-18 else np.zeros(k + 1 - a)
        if np.linalg.norm(p[a:k + 1] - (p[a] + t[:, None] * g), axis=1).max() > tol:
            keep.append(k - 1)
            a = k - 1
        k += 1
    keep.append(n - 1)
    return p[keep]


def furchen(flaechen, winkel, spitze, tief, hoechstens, je, mindestens=.15):
    """flaechen: letters as areas · winkel, spitze: the bit's cone (whole angle, width of its flat tip) · tief: no deeper than this · hoechstens: no deeper than its cone is high · je: so deep in one go
    -> [[(x, y, z)…]…]: ways in the order they are cut, letter by letter, level by level; z below the surface. mindestens: a stroke thinner than the tip is still drawn, this deep"""
    s, steil = spitze / 2, 1 / math.tan(math.radians(winkel / 2))          # (steil: so much deeper per millimetre of width)
    tief = min(tief, hoechstens)
    R = s + tief / steil          # (from here on the letter is wider than the bit goes deep: a level floor)
    out = []
    for q in flaechen:
        q = q.simplify(.003, preserve_topology=True)
        for q in getattr(q, 'geoms', [q]):
            u = q.length
            h = min(.12, max(.025, u / 9000, math.sqrt(q.area) / 160))
            kn, st = mitte(q, h)
            wege = []
            if len(kn):
                # a corner's branch goes on to its very tip, where the depth is none
                ende = np.bincount(np.array([x for a, b, _ in st for x in (a, b)]), minlength=len(kn)) == 1 if st else np.zeros(len(kn), bool)
                eck = spitzen(q)
                w_an = np.zeros(len(kn))
                for a, b, w in st:
                    w_an[a], w_an[b] = max(w_an[a], w), max(w_an[b], w)
                t = np.clip((kn[:, 2] - s) * steil, 0, tief)
                weich = np.clip((w_an - 120) / 40, 0, 1)          # (between two edges that run beside each other a hairline gets its least depth; towards a corner it may come up to nothing)
                t = np.maximum(t, np.minimum(mindestens, tief) * weich)
                xyz = np.column_stack([kn[:, :2], -t])
                for w in _ketten(len(kn), st):
                    p = xyz[w]
                    for end in (0, -1):
                        if ende[w[end]] and w_an[w[end]] < 150 and eck:
                            e = min(eck, key=lambda e: math.hypot(e[0] - p[end][0], e[1] - p[end][1]))
                            if math.hypot(e[0] - p[end][0], e[1] - p[end][1]) < 2.2 * kn[w[end], 2] + 2 * h:
                                p = np.vstack([[*e, 0.0], p]) if end == 0 else np.vstack([p, [*e, 0.0]])
                    if np.linalg.norm(np.diff(p, axis=0), axis=1).sum() > (1.5 * h if len(kn) > 6 else 0):
                        wege.append(p)
            innen = q.buffer(-R, quad_segs=16)
            n = max(1, int(math.ceil((tief - 1e-9) / je)))
            for k in range(1, n + 1):
                z = tief * k / n
                vor = tief * (k - 1) / n
                gang = []
                for p in wege:
                    m = -p[:, 2] > vor + 1e-9          # (only where the level before did not get down; with a neighbour on each side, so the way comes up out of it)
                    if k > 1:
                        m = np.convolve(m, [1, 1, 1], 'same') > 0
                    for a, b in _laeufe(m):
                        if b - a > 1:
                            g = p[a:b].copy()
                            g[:, 2] = np.maximum(g[:, 2], -z)
                            gang.append(_duenn(g))
                if not innen.is_empty:          # the floor: rounds from its edge inwards, as close as the bit's tip is wide
                    rk = s + z / steil
                    eng = (2 * s + .08 / steil) if k == n else (2 * s + .8 / steil)
                    i = 0
                    while i < 400:
                        g = q.buffer(-(rk + i * eng), quad_segs=16)
                        if g.is_empty:
                            break
                        for t in getattr(g, 'geoms', [g]):
                            for ring in (t.exterior, *t.interiors):
                                c = np.asarray(ring.simplify(.004).coords)
                                if ring.length > .3:
                                    gang.append(np.column_stack([c, np.full(len(c), -z)]))
                        i += 1
                out += _reihe(gang, q, s, steil)
    return [[tuple(float(round(v, 4)) for v in x) for x in p] for p in out]


def _laeufe(m):
    """runs of True -> [(from, to)]"""
    k = np.flatnonzero(np.diff(np.concatenate([[0], np.asarray(m, int), [0]])))
    return list(zip(k[::2].tolist(), k[1::2].tolist()))


def _reihe(wege, q, s, steil):
    """ways of one letter in a good order: always the nearest next, turned round when its other end is nearer. Where they touch they become one, and over a short gap the bit goes straight across, as deep as
    the letter is wide on that line: every time it need not come up saves a second"""
    offen, out, platz = [np.asarray(w) for w in wege], [], {}
    if not offen:
        return out

    def hinueber(a, b):
        z, d = max(a[2], b[2]), math.dist(a[:2], b[:2])
        if d > 2.5 or z > -.03:
            return False
        k = round(-z, 2)
        if k not in platz:
            platz[k] = q.buffer(-(s + k / steil) + .02, quad_segs=8)
            shapely.prepare(platz[k])
        return bool(platz[k].covers(LineString([a[:2], b[:2]]))) if d > 1e-6 else True
    offen.sort(key=lambda w: (w[0][0], w[0][1]))
    jetzt = offen.pop(0)
    if jetzt[0][2] < jetzt[-1][2] - 1e-6:          # (begin where it is shallow)
        jetzt = jetzt[::-1]
    while offen:
        e = jetzt[-1]
        i, kehrt, d = min(((i, k, math.dist(w[-1 if k else 0], e)) for i, w in enumerate(offen) for k in (0, 1)), key=lambda v: (round(v[2], 4), v[1], v[0]))
        w = offen.pop(i)
        if len(w) > 3 and math.dist(w[0], w[-1]) < 1e-6:          # (a closed round begins at its point next to the bit)
            j = int(np.argmin(np.hypot(w[:-1, 0] - e[0], w[:-1, 1] - e[1])))
            w = np.vstack([w[j:-1], w[:j + 1]])
        elif kehrt:
            w = w[::-1]
        if math.dist(w[0], e) < .02:
            jetzt = np.vstack([jetzt, w[1:]])
        elif hinueber(e, w[0]):
            z = max(e[2], w[0][2])
            jetzt = np.vstack([jetzt, *([[e[0], e[1], z]] if z > e[2] + 1e-6 else []), *([[w[0][0], w[0][1], z]] if z > w[0][2] + 1e-6 else []), w])
        else:
            out.append(jetzt)
            jetzt = w
    out.append(jetzt)
    return out


def kegel(d, winkel, spitze):
    """how high the bit's edge stands above its tip, at a distance d from its middle"""
    return np.maximum(np.asarray(d) - spitze / 2, 0) / math.tan(math.radians(winkel / 2))


# ---------------------------------------------------------------- rows for the laser
def zeilen(flaechen, p):
    """areas (already where they lie on the board) -> (x0, y0, rows as bytes, 1 where it burns; the first row is the one in front)"""
    g = unary_union(flaechen)
    a, b, c, d = g.bounds
    x0, y0 = math.floor(a / p) * p - p, math.floor(b / p) * p - p
    nx, ny = int(math.ceil((c - x0) / p)) + 1, int(math.ceil((d - y0) / p)) + 1
    X, Y = np.meshgrid(x0 + (np.arange(nx) + .5) * p, y0 + (np.arange(ny) + .5) * p)
    m = np.zeros(X.shape, bool)
    for q in flaechen:
        i0, j0, i1, j1 = (int((v - o) / p) for v, o in zip(q.bounds, (x0, y0, x0, y0)))
        f = np.s_[max(j0 - 1, 0):j1 + 2, max(i0 - 1, 0):i1 + 2]
        shapely.prepare(q)
        m[f] |= enthaelt(q, X[f], Y[f])
    return round(x0, 4), round(y0, 4), m.astype('u1')


def bloecke(m, leer):
    """the picture of the laser cut into rectangles where whole stretches of it are empty: a line round the edge is four narrow ones then, not every row across the whole part.
    m: rows of cells, leer: more empty cells than this side by side are worth a cut -> [(first row, last + 1, first column, last + 1)], none over another, from the front to the back"""
    out = []

    def teile(j0, j1, i0, i1):
        a = m[j0:j1, i0:i1] > 0
        zj, zi = np.flatnonzero(a.any(1)), np.flatnonzero(a.any(0))
        if not zj.size:
            return
        a, j0, j1 = a[zj[0]:zj[-1] + 1], j0 + int(zj[0]), j0 + int(zj[-1]) + 1
        schnitt = [0, *(np.flatnonzero(np.diff(zi) > leer) + 1), zi.size]          # (columns that are empty all the way up)
        if len(schnitt) > 2:
            for u, v in zip(schnitt, schnitt[1:]):
                teile(j0, j1, i0 + int(zi[u]), i0 + int(zi[v - 1]) + 1)
            return
        weit = np.array([np.diff(np.flatnonzero(r)).max(initial=0) > leer for r in a])          # (the rows that would have to cross a gap)
        if weit.any() and (j1 - j0 > 12 or not weit.all()):
            grenze = [0, *(np.flatnonzero(np.diff(weit.astype(int))) + 1), weit.size] if not weit.all() else [0, weit.size // 2, weit.size]
            for u, v in zip(grenze, grenze[1:]):
                teile(j0 + int(u), j0 + int(v), i0, i1)
            return
        out.append((j0, j1, i0 + int(zi[0]), i0 + int(zi[-1]) + 1))
    teile(0, m.shape[0], 0, m.shape[1])
    return out


def rahmen(aussen, abstand, breite):
    """a line that runs round inside an outline, `abstand` from its edge -> its middle lines (rings of points)"""
    g = aussen.buffer(-(abstand + breite / 2), join_style='mitre', mitre_limit=2.0)
    return [[(float(x), float(y)) for x, y in t.exterior.simplify(.01).coords] for t in getattr(g, 'geoms', [g]) if not t.is_empty and t.exterior.length > 5]


def in_brett(p, dreh, x, y, hin):
    """points of the words -> on the board: turned in quarters, moved to their place on the part, and with the part onto the board"""
    c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][int(round(dreh / 90)) % 4]
    return [(*hin(a * c - b * s + x, a * s + b * c + y), *r) for a, b, *r in p]


def flaeche_in_brett(q, dreh, x, y, hin):
    um = lambda r: [v[:2] for v in in_brett(list(r.coords), dreh, x, y, hin)]
    return Polygon(um(q.exterior), [um(r) for r in q.interiors])


def punkt(x, y):
    return Point(x, y)

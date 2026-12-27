"""vibeFab: the walls to size. vibemill keeps every bit six tenths of a grid cell and a bit more away from the part, so that no cell is ever cut by mistake: each part came out 0.16 mm too big, each hole as much too tight. On an oak
base nobody sees that; a shaft does not go into its bore. A third of cam_lauf.Lauf, kept in a file of its own.

Near its walls the part is looked at again on a grid four times finer, taken from the design itself; there the laps along a wall keep exactly the bit's radius. Everything else (floors, slopes, tabs, the board) stays with the coarse grid
and its reserve. Only in the exact pass: a quick look needs no hundredths."""
import math

import numpy as np
import shapely
from scipy import ndimage
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

import cam_metall as MT
from vibemill.cam import bahnen, hoehenfeld

FEIN, KACHEL = .025, 512
STUFE = .35          # (mm) a lower step is no wall: vibemill's checker measures it on its own grid, and there the reserve stays
UNTEN = -1e9


# which way the edge runs through four neighbouring cells, the part on its left: bits 1 lower left, 2 lower right, 4 upper right, 8 upper left -> (from, to), each the middle of a side: 0 below, 1 right, 2 above, 3 left
LAUF = {1: [(0, 3)], 2: [(1, 0)], 4: [(2, 1)], 8: [(3, 2)], 3: [(1, 3)], 6: [(2, 0)], 12: [(3, 1)], 9: [(0, 2)], 7: [(2, 3)], 11: [(1, 2)], 13: [(0, 1)], 14: [(3, 0)], 5: [(0, 3), (2, 1)], 10: [(1, 0), (3, 2)]}


def umrisse(m, rs, min_flaeche):
    """bahnen.maske_zu_polygonen for a fine and very large grid: the same outlines (half way between the cells), but only the cells along an edge are looked at one by one. Twenty million cells took four seconds each time and
    a hundred times in a row, of which only some ten thousand lie on an edge"""
    ny, nx = m.shape
    v = np.zeros((ny + 2, nx + 2), np.uint8)
    v[1:-1, 1:-1] = m
    q = v[:-1, :-1] | v[:-1, 1:] << 1 | v[1:, 1:] << 2 | v[1:, :-1] << 3          # (ny + 1, nx + 1) squares of four cells
    da = np.flatnonzero((q > 0) & (q < 15))
    if not len(da):
        return []
    art, w = q.ravel()[da], nx + 2
    j, i = np.divmod(da, nx + 1)
    ecke = j * w + i          # (the lower left cell of the square)
    # (the middle of a side is named by the cell it starts at: twice its number, and one more where the side runs upwards)
    seite = np.stack([2 * ecke, 2 * (ecke + 1) + 1, 2 * (ecke + w), 2 * ecke + 1])
    von, nach = [], []
    for k, l in LAUF.items():
        s = np.flatnonzero(art == k)
        for a, b in l if len(s) else ():
            von.append(seite[a, s])
            nach.append(seite[b, s])
    von, nach = np.concatenate(von), np.concatenate(nach)
    o = np.argsort(von)
    von, folgt = von[o], np.searchsorted(von[o], nach[o])          # (every side is entered once and left once: rings)
    hoch = von & 1
    zj, zi = np.divmod(von >> 1, w)
    x, y = rs.xs[0] + (zi - 1 + .5 * (1 - hoch)) * rs.res, rs.ys[0] + (zj - 1 + .5 * hoch) * rs.res
    folgt, frei, aussen, innen = folgt.tolist(), bytearray(len(von)), [], []
    for s in range(len(von)):
        if frei[s]:
            continue
        ring, k = [], s
        while not frei[k]:
            frei[k] = 1
            ring.append(k)
            k = folgt[k]
        p = np.column_stack([x[ring], y[ring]])
        d = np.diff(np.vstack([p[-1:], p, p[:1]]), axis=0)          # (only where it bends)
        p = p[np.abs(d[:-1, 0] * d[1:, 1] - d[:-1, 1] * d[1:, 0]) > 1e-12]
        if len(p) < 3:
            continue
        f = float(np.dot(p[:, 0] - p[0, 0], np.roll(p[:, 1], -1) - np.roll(p[:, 1], 1))) / 2
        (aussen if f > 0 else innen).append((abs(f), p))
    aussen.sort(key=lambda a: a[0])
    voll = [shapely.Polygon(p) for _, p in aussen]
    for g in voll:
        shapely.prepare(g)
    loch = [[] for _ in voll]
    for f, p in innen:          # (a hole belongs to the smallest outline it lies in)
        k = next((k for k, (a, _) in enumerate(aussen) if a > f and shapely.contains_xy(voll[k], *(p[0] + p[1]) / 2)), None)
        if k is not None:
            loch[k].append(p)
    out = [shapely.Polygon(p, l) for (_, p), l in zip(aussen, loch)]
    out = [g if g.is_valid else g.buffer(0) for g in out]
    return sorted((g for g in out if g.area >= min_flaeche), key=lambda g: (round(g.bounds[1], 3), round(g.bounds[0], 3)))


def anfang(pts, frei, weit):
    """where a lap begins: in front on the left, but with nothing in its way for so many millimetres before it. (The bit sinks to the next level along the last piece of the lap, and where a tab stood there it went through it, e.g. a round hole whose tab happened to stand where the laps begin)"""
    n = len(pts)
    k = min(n, max(1, int(math.ceil(weit / max(1e-6, float(np.hypot(*np.diff(pts, axis=0).T).mean()))))))
    s = np.concatenate([[0], np.cumsum(np.concatenate([~frei, ~frei]))])
    ok = s[np.arange(n) + n] - s[np.arange(n) + n - k] == 0
    ok &= frei
    return int(np.argmin(np.where(ok, pts.sum(axis=1), np.inf) if ok.any() else pts.sum(axis=1)))


def offene(drin):
    """the stretches of a closed ring (its first point stands at the end once more) that lie inside -> [the numbers of their points, in the ring's own direction]; what is shorter than half a millimetre is none"""
    n = len(drin) - 1
    d = np.roll(drin[:n], -int(np.argmin(drin[:n])))          # (it begins outside: no stretch is cut in two)
    marke, zahl = ndimage.label(d)
    ort = (np.arange(n) + int(np.argmin(drin[:n]))) % n
    return [ort[marke == q] for q in range(1, zahl + 1) if (marke == q).sum() > 10]


class Mass:
    def genau_moeglich(self):
        return bool((self.voll or self.lagen) and self.genau_an and not self.selbst)

    def feinraster(self):
        """the part's upper side on the fine grid -> (heights, x of the first cell's edge, y, cell). Tiles without a wall are taken from the coarse one"""
        if getattr(self, '_fein', None) is None:
            tri, res, rs = self.t3, self.res, self.rs
            x0, y0 = self.px - .5, self.py - .5
            c = max(FEIN, math.sqrt((self.Lp + 1) * (self.Bp + 1) / 2e7))
            nx, ny = int(math.ceil((self.Lp + 1) / c)), int(math.ceil((self.Bp + 1) / c))
            top = np.full((ny, nx), -np.inf, np.float32)
            grob = np.where(self.teil, self.top, -999.0)
            wand = ndimage.maximum_filter(grob, 3) - ndimage.minimum_filter(grob, 3) > .1
            unten, oben = tri.min(axis=1), tri.max(axis=1)
            nah = lambda o, n, g0, zahl: np.clip(((o + (np.arange(n) + .5) * c - g0) / res).astype(int), 0, zahl - 1)
            for j in range(0, ny, KACHEL):
                for i in range(0, nx, KACHEL):
                    h, w = min(KACHEL, ny - j), min(KACHEL, nx - i)
                    kx, ky = x0 + i * c, y0 + j * c
                    J, I = nah(ky, h, rs.gy0, rs.ny), nah(kx, w, rs.gx0, rs.nx)
                    if not wand[max(0, J[0] - 1):J[-1] + 2, max(0, I[0] - 1):I[-1] + 2].any():
                        g = grob[np.ix_(J, I)]
                        top[j:j + h, i:i + w] = np.where(g < -900, -np.inf, g)
                        continue
                    da = (oben[:, 0] >= kx) & (unten[:, 0] <= kx + w * c) & (oben[:, 1] >= ky) & (unten[:, 1] <= ky + h * c)
                    if da.any():
                        t, _ = hoehenfeld.rastern(tri[da], kx, ky, c, w, h)
                        top[j:j + h, i:i + w] = np.where(np.isnan(t), -np.inf, t)
            self._fein = top, x0, y0, c
        return self._fein

    def hoeher(self, z, fenster=None):
        """what of the part stands higher than z, as polygons, inside a window (x0, y0, x1, y1)"""
        top, x0, y0, c = self.feinraster()
        ny, nx = top.shape
        i0, j0, i1, j1 = (0, 0, nx, ny) if fenster is None else (int(np.clip((v - o) / c + s, 0, n)) for v, o, s, n in zip(fenster, (x0, y0, x0, y0), (0, 0, 1, 1), (nx, ny, nx, ny)))
        if i1 - i0 < 2 or j1 - j0 < 2:
            return shapely.Polygon()
        m = top[j0:j1, i0:i1] > z + .02
        if not m.any():
            return shapely.Polygon()
        l = umrisse(m, bahnen.Raster(x0 + i0 * c, y0 + j0 * c, c, i1 - i0, j1 - j0), .02)
        return unary_union([q.simplify(.6 * c, preserve_topology=True) for q in l])

    def genau(self, q, z, r, andere):
        """a region the bit's middle may be in at this height, from the coarse grid -> the same with its walls to size: [polygon]. andere: where everything but the part's own walls allows it"""
        x0, y0, x1, y1 = q.bounds
        f = (x0 - r - .8, y0 - r - .8, x1 + r + .8, y1 + r + .8)
        hoch, alles = self.hoeher(z + STUFE, f), self.hoeher(z, f)
        niedrig = [p for p in bahnen._polys(alles.difference(hoch.buffer(.02))) if p.area > .05]
        zu = unary_union([hoch.buffer(r, quad_segs=24), *(p.buffer(r + .6 * self.res, quad_segs=12) for p in niedrig)])
        frei = q.buffer(3 * self.res, quad_segs=4).intersection(andere).difference(zu)
        teile = [p for p in bahnen._polys(frei) if p.area > .01]
        # (a slot hardly wider than the bit: on the coarse grid its strip lies up to a cell beside the true one. The true one counts, and where there is none, the bit does not go in)
        return [p.simplify(.004, preserve_topology=True) for p in [p for p in teile if p.intersection(q).area > min(.3 * p.area, .3 * q.area)] or [p for p in teile if p.distance(q) < self.res]]

    def zu_nah(self, h, r, f):
        """where the middle of a ball at height h would touch the part, and the edge of that; both prepared. Seen through the window f; a height whose windows together have covered the whole part is worked out once for all of it.
        (Without this, the hundreds of laps in a labyrinth each looked at nearly the whole part anew, half an hour for what takes seconds)"""
        top, _, _, c = self.feinraster()
        if not hasattr(self, '_nah'):
            self._nah, self._gesehen, self._stufen, self._formen, self._rand = {}, {}, {}, {}, {}
        l = []          # (heights between which nothing of the part ends show the same of it: the number of cells names that shape)
        for t in (.35 * r, .6 * r, .78 * r, .9 * r, r):
            z = round(h + t, 4)
            if z not in self._stufen:
                self._stufen[z] = int(np.count_nonzero(top > z + .02))
            l.append((self._stufen[z], h + t, round(math.sqrt(r * r - (r - t) ** 2) - .003, 4)))
        k = tuple((n, um) for n, _, um in l)
        if k in self._nah:
            return self._nah[k]
        gross, zu, alle = (f[2] - f[0]) * (f[3] - f[1]) / c / c, [], True
        for n, z, um in l:
            if not n:
                continue
            if n not in self._formen:
                self._gesehen[n] = self._gesehen.get(n, 0) + gross
                if self._gesehen[n] > top.size:
                    self._formen[n] = self.hoeher(z)
            if n in self._formen:
                if (n, um) not in self._rand:
                    self._rand[n, um] = self._formen[n].buffer(um, quad_segs=24)
                zu.append(self._rand[n, um])
            else:
                alle, q = False, self.hoeher(z, f)
                if not q.is_empty:
                    zu.append(q.buffer(um, quad_segs=24))
        out = (None, None)
        if zu:
            zu = unary_union(zu)
            out = zu, zu.boundary
            for q in out:
                shapely.prepare(q)
        if alle:
            self._nah[k] = out
        return out

    def vom_teil(self, p, r):
        """a lap of the ball as the coarse grid has it -> the same, nowhere nearer to a wall than the ball is thick there: within a cell that grid does not know where the wall stands, and a groove remained at the foot of a rounding"""
        zu, rand = self.zu_nah(float(p[0, 2]), r, (p[:, 0].min() - r - .3, p[:, 1].min() - r - .3, p[:, 0].max() + r + .3, p[:, 1].max() + r + .3))
        if zu is None:
            return p
        orte = shapely.points(p[:, :2])
        drin = shapely.contains(zu, orte)
        if not drin.any():
            return p
        neu = shapely.get_coordinates(shapely.shortest_line(rand, orte[drin])).reshape(-1, 2, 2)[:, 0]
        weit = np.hypot(*(neu - p[drin, :2]).T)
        gut = (weit > .012) & (weit < 1.5 * self.res)          # (a hundredth is the fine grid itself)
        out, k = p.copy(), np.nonzero(drin)[0][gut]
        out[k, :2] = neu[gut]
        return out

    def ausschneiden(self, w, ap):
        """vibemill's cut-out (bahnen.freischneiden) round the exact outline: every lap exactly the bit's radius beside it. The part itself needs no other guard then; what a lap climbs over are the tabs"""
        S, rs, res, G, boden = self.S, self.rs, self.res, self.grenzen, self.boden
        r = w['d'] / 2.0
        re_ = r + .6 * res
        CL = bahnen.cl_flach(np.where(self.teil, bahnen.LUFT, S), re_, res)
        b = bahnen.Bahn(w, rs, self.R)
        # (a sheet hardly thicker than its tabs: there vibemill's checker measures the part's edge on its own grid, and the reserve stays)
        nah = r + (.6 * res + .02 if min([self.Tmin - q['hoehe'] for q in self.stege_da] or [9]) < STUFE + .05 else 0)
        abstaende, aussen_max = [(nah, False)], self.kanal - re_ - .05 - 1.5 * res
        if aussen_max > r + .05:
            k = int(math.ceil((aussen_max - r) / (.8 * w['d'])))
            abstaende += [(r + (aussen_max - r) * i / k, True) for i in range(1, k + 1)]
        ringe = []
        for poly in bahnen._polys(self.hoeher(UNTEN)):
            for ab, aussen in abstaende:
                for q in bahnen._polys(orient(poly.buffer(ab, quad_segs=24).simplify(.004, preserve_topology=True), -1.0) if poly.buffer(ab).geom_type == 'Polygon' else poly.buffer(ab, quad_segs=24)):
                    q = orient(q, -1.0)          # (outside clockwise, in the holes the other way round: climb milling, W21)
                    ringe.append((q.exterior, aussen))
                    ringe += [(h, aussen) for h in q.interiors if h.length > .5]
        ebenen = list(np.round(np.arange(-ap, boden - 1e-9, -ap), 4))
        if not ebenen or ebenen[-1] > boden + 1e-6:
            ebenen.append(round(boden, 4))
        unten = [z for z in ebenen if z <= boden + 2 * ap + 1e-6] or [round(boden, 4)]
        alle_in = True
        for ring, aussen in ringe:
            L = ring.length
            pts = shapely.get_coordinates(shapely.line_interpolate_point(ring, np.arange(max(8, int(math.ceil(L / .05)))) * L / max(8, int(math.ceil(L / .05)))))
            zelle = lambda pts: (np.clip(np.floor((pts[:, k] - o) / res).astype(int), 0, n - 1) for k, o, n in ((0, rs.gx0, rs.nx), (1, rs.gy0, rs.ny)))
            i, j = zelle(pts)
            k0 = anfang(pts, CL[j, i] <= boden + .01, 1.0 + 2.5 * ap / MT.STEIL)
            pts = np.concatenate([pts[k0:], pts[:k0 + 1]])
            i, j = zelle(pts)
            if not G[j, i].all():
                alle_in = False
                if self.lagen:          # (the lap goes on in another position: here it is run piece by piece, each from its beginning, so it climbs all the way)
                    for lauf in offene(G[j, i]):
                        for z in (unten if aussen else ebenen):
                            weg = bahnen._vereinfachen(bahnen._treppe(np.column_stack([pts[lauf], np.maximum(z, CL[j[lauf], i[lauf]])])))
                            b.anfahren(*weg[0])
                            b.linie([tuple(q) for q in weg[1:]])
                            b.hoch()
                continue
            for z in (unten if aussen else ebenen):
                weg = bahnen._vereinfachen(bahnen._treppe(np.column_stack([pts, np.maximum(z, CL[j, i])])))
                p0 = weg[0]
                if b.pos is not None and b.pos[2] is not None and math.hypot(p0[0] - b.pos[0], p0[1] - b.pos[1]) < 1e-6:
                    b._g('G1', z=p0[2], f=b.fz)
                else:
                    b.anfahren(p0[0], p0[1], p0[2])
                b.linie([tuple(q) for q in weg[1:]])
            b.hoch()
        return b, dict(ringe=len(ringe), ebenen=len(ebenen), alle_in_grenzen=alle_in)

    def loch(self, x, y, boden, r):
        """a narrow round hole here -> (its middle, how far round the bit may go), to a hundredth; None where it is no round hole"""
        q = self.hoeher(boden + .05, (x - r - 3, y - r - 3, x + r + 3, y + r + 3))
        ort = shapely.Point(x, y)
        for p in bahnen._polys(q):
            for h in p.interiors:
                g = shapely.Polygon(h)
                rund = 4 * math.pi * g.area / h.length ** 2
                if g.covers(ort) and rund > .9:          # (a circle: its area says its size better than its nearest cell; a hexagon has .907)
                    m = g.centroid
                    return m.x, m.y, (math.sqrt(g.area / math.pi) if rund > .96 else m.distance(h)) - r
        return None

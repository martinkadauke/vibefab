"""vibeFab: slopes and roundings with the ball bit. A flat bit leaves steps on everything that is neither level nor upright, which then need sanding, and rounding edges is a common first change to a part. A third of cam_lauf.Lauf, kept in a file of its own, as cam_zier is.

The ball is dropped onto the part from above, for every place of its middle (cl): never lower than where it touches. Where a slope has the same shape all along (a rounded edge, a dome, a ramp) it goes round in laps of one height each,
from below upwards, each no further from the last than the row distance, measured on the surface: the traces then run along the edge, and Z rests. Where laps would leave gaps (a relief) it goes in rows, up and down the steep parts.
What is level or upright is left to the flat bits, they do that better."""
import math

import contourpy
import numpy as np
from scipy import ndimage

from cam_plan import fund
from vibemill.cam import bahnen

FLACH, STEIL = .03, 7.0          # (rise per millimetre) less is level, more is a wall (82°: there a flat bit's steps are a tenth of a millimetre deep)
SPRUNG = 8.0          # (cells high) so much between neighbours is a wall for the reserve beside it
NUTZEN = 30.0          # (mm²) less sloped surface than that is not worth a bit of its own
FREI = 18.0          # (mm) deeper under the board's surface the nut above the bit would come down on it
LUECKE = .03          # (share) more of a slope than that between two laps, and it gets rows instead


def kugeln(wz):
    return {i: w for i, w in wz.items() if w.get('typ') == 'kugel'}


def form(d, r):
    """how high the ball's surface stands above its tip, at a distance d from its middle"""
    d = np.minimum(np.asarray(d, dtype=float), r)
    return r - np.sqrt(np.maximum(r * r - d * d, 0))


def querschnitt(w):
    """the area a full slot of the catalogue's depth has, for the load"""
    r, t = w['d'] / 2, min(w['ap'], w['d'] / 2)
    return r * r * math.acos(1 - t / r) - (r - t) * math.sqrt(max(0.0, 2 * r * t - t * t))


def tief(w, ae):
    """how much may stand before the ball when its rows lie ae apart: half the load of such a slot, and never more than twice the catalogue's depth"""
    return min(2 * w['ap'], .5 * querschnitt(w) / ae)


def stellen(r, res):
    """the cells under the ball, from its middle outwards -> [(distance, rows, columns)]"""
    n = int(math.ceil(r / res + .6))
    return sorted(q for q in ((math.hypot(a, b) * res, a, b) for a in range(-n, n + 1) for b in range(-n, n + 1)) if q[0] <= r + res)


def cl(S, r, res, wand=None, form=form):
    """how low the ball's tip may go with its middle over each cell -> (heights, which of stellen() it touches there). A cell of a wall counts a whole cell nearer than its middle lies: so far beyond the
    last cell the wall may really stand, and the ball would cut a groove at the foot of a rounding. On a slope that would only leave material standing"""
    S = np.asarray(S, dtype=np.float32)
    best, wo, luft = np.full(S.shape, bahnen.LUFT, np.float32), np.zeros(S.shape, np.int16), res
    W = None if wand is None else np.where(wand, S, np.float32(bahnen.LUFT))
    ny, nx = S.shape
    for k, (d, a, b) in enumerate(stellen(r, res)):
        hier, da = np.s_[max(0, -a):ny - max(0, a), max(0, -b):nx - max(0, b)], np.s_[max(0, a):ny - max(0, -a), max(0, b):nx - max(0, -b)]
        z = S[da] - np.float32(form(d, r)) if d <= r else None
        if W is not None:
            z = W[da] - np.float32(form(max(0.0, d - luft), r)) if z is None else np.maximum(z, W[da] - np.float32(form(max(0.0, d - luft), r)))
        if z is None:
            continue
        m = z > best[hier]
        np.copyto(best[hier], z, where=m)
        np.copyto(wo[hier], np.int16(k), where=m)
    return best, wo


class Kugel:
    def schraegen(self, alle=False):
        """-> (cells of the part that slope, how steep each cell is, cells beside a wall). What the pointed bit does (cam_nut) is not the ball's any more, unless all is asked for"""
        if getattr(self, '_schraeg', None) is None:
            S, res = self.S, self.res
            t = np.where(self.teil & self.brett, S, np.nan)
            nah = ndimage.distance_transform_edt(np.isnan(t), return_distances=False, return_indices=True)          # (beside the part it goes on as high as its edge: that edge is a wall, no slope)
            H = t[tuple(nah)]
            g = np.hypot(ndimage.convolve1d(H, [1, 0, -1], axis=1), ndimage.convolve1d(H, [1, 0, -1], axis=0)) / (2 * res)
            steil = ndimage.binary_dilation(g >= STEIL)
            m = ndimage.binary_opening(self.teil & self.brett & (g > FLACH) & ~steil, np.ones((3, 3)))          # (one line of cells beside a wall is the grid)
            roh = ndimage.maximum_filter(S, 3) - ndimage.minimum_filter(S, 3) > SPRUNG * res          # (walls of what is to stand there, the edge of the part and its tabs among them)
            self._schraeg = m, g, roh
        kerbe = None if alle else next((self.wz.get(o['werkzeug']) for o in self.ops if o['art'] == 'kerben'), None)
        return (self._schraeg[0] & ~ndimage.binary_dilation(self.kerbzellen(kerbe), iterations=3), *self._schraeg[1:]) if kerbe else self._schraeg

    def lohnt_kugel(self):
        return float(self.schraegen()[0].sum()) * self.res ** 2 > NUTZEN and bool(kugeln(self.wz))

    def rundungen(self, o, w, rest):
        """the step's path, and into rest what stands after it -> [(title, path)]"""
        m, g, wand = self.schraegen()
        rs, res, r, ae = self.rs, self.res, w['d'] / 2, o['ae']
        if not m.any():
            return []
        # what the flat bits had to leave between two slopes belongs to them
        ziel = m | ndimage.binary_opening(self.teil & self.brett & (rest - self.S > .06) & ~m & bahnen.scheibe_um(m, r, res), np.ones((2, 2)))
        j, i = np.nonzero(ziel)
        n = int(math.ceil(r / res)) + 3
        f = np.s_[max(0, j.min() - n):j.max() + n + 1, max(0, i.min() - n):i.max() + n + 1]
        K, k = cl(self.S[f], r, res, wand[f])
        d, a, b = (np.array(q) for q in zip(*stellen(r, res)))
        J, I = np.indices(K.shape)
        J, I = np.clip(J + a[k], 0, K.shape[0] - 1), np.clip(I + b[k], 0, K.shape[1] - 1)
        dort = g[f][J, I]
        # (it is to roll over the slope, not round the slope's lower edge: there it would only rub along the wall)
        wo = ziel[f][J, I] & self.grenzen[f] & (d[k] <= r * dort / np.sqrt(1 + dort * dort) + 1.5 * res + .05)
        # the shank is as thick as the ball: where material stands beside it higher than its edge is long, it would rub; and no deeper than the nut allows
        steht = np.minimum(rest, 0.0)
        geht = (bahnen.cl_flach(steht[f], r + .1, res) - K <= w['l'] - .5) & (K >= -FREI)
        zu = wo & ~geht
        if float(zu.sum()) * res * res > 4:
            q = np.argwhere(zu)[int(zu.sum()) // 2]
            self.funde.append(fund('hinweis', 'Hier kommt der Kugelfräser nicht hin, dort bleiben Stufen.', [(float(rs.xs[f[1]][q[1]]), float(rs.ys[f[0]][q[0]]), float(self.S[f][q[0], q[1]]))], op=o['id'], kenn='kugel_tief:' + o['id']))
        wo &= geht
        # (a speck the size of a pin's head in the middle of a slope: straight over it, not up and down again)
        zu = ndimage.binary_fill_holes(wo) & ~wo & geht & self.grenzen[f]
        l, zahl = ndimage.label(zu)
        if zahl:
            wo |= (np.bincount(l.ravel()) * res * res < 4)[l] & zu
        if not wo.any():
            return []
        CL = np.full(self.S.shape, bahnen.LUFT)
        CL[f] = K
        steigt = np.gradient(K.astype(float), res)
        # (how far the ball's touch moves on the part while its middle moves a millimetre up the slope: much further in a hollow hardly wider than the ball, less over an edge)
        P = [ndimage.uniform_filter(np.where(wo, q, 0.0), 5) / np.maximum(ndimage.uniform_filter(wo.astype(float), 5), 1e-9) for q in (rs.xs[f[1]][I], rs.ys[f[0]][J], self.S[f][J, I])]
        g_ = np.maximum(np.hypot(*steigt), 1e-9)
        gleitet = np.sqrt(sum((q[0] * steigt[0] + q[1] * steigt[1]) ** 2 for q in (np.gradient(q, res) for q in P))) / g_
        ueber = ndimage.grey_opening(np.where(ziel, steht - self.S, 0.0)[f], size=(2, 2))          # (hoch: so much the steps of the clearing stand over it, a single line of cells being the grid)
        bahn, hoch, dick = bahnen.Bahn(w, rs, self.R), float(ueber.max()), tief(w, ae)
        for zug in range(max(1, int(math.ceil((hoch - .12) / dick))) - 1, -1, -1):          # (from the outside inwards, each time no more than the ball may take)
            hier = wo & bahnen.scheibe_um(ziel & (steht - self.S > zug * dick + .03), r, res)[f] if zug else wo
            l, _ = ndimage.label(hier, np.ones((3, 3)))
            gebiete = [(q, e) for q, e in enumerate(ndimage.find_objects(l), 1) if e and int((l[e] == q).sum()) * res * res > .5]
            while gebiete:
                hin = bahn.pos or (rs.xs[0], rs.ys[0], 0)
                weit = lambda e: math.hypot(max(0, rs.xs[f[1]][e[1]][0] - hin[0], hin[0] - rs.xs[f[1]][e[1]][-1]), max(0, rs.ys[f[0]][e[0]][0] - hin[1], hin[1] - rs.ys[f[0]][e[0]][-1]))
                q, e = gebiete.pop(min(range(len(gebiete)), key=lambda x: weit(gebiete[x][1])))
                um = np.zeros(self.S.shape, bool)
                um[f][e] = l[e] == q
                linien = None if zug else self.hoehenlinien(K, l == q, geht & self.grenzen[f], np.hypot(*steigt), gleitet, ae, f, e)
                if linien:
                    self.umlaeufe(bahn, [(self.vom_teil(p, r), zu_) for p, zu_ in linien] if self.genau_moeglich() else linien, CL, um, ae)
                else:
                    self.zeilen(bahn, CL + zug * dick, um, steigt, f, ae * (2 if zug else 1), w)
        # (what stands now: the lowest the ball has been over each cell)
        rest[f] = np.minimum(rest[f], -cl(np.where(wo, -K, bahnen.LUFT), r, res)[0] + .015)
        return [('Rundungen', bahn)] if bahn.befehle else []

    def hoehenlinien(self, K, um, darf, g, gleitet, ae, f, e):
        """laps of one height each over one slope -> [(points, closed)] from below upwards; None where they would lie too far apart somewhere"""
        res, rand = self.res, 5
        e = tuple(slice(max(0, s.start - rand), s.stop + rand) for s in e)
        K, um, darf, g, gleitet = K[e].astype(float), um[e], darf[e], g[e], gleitet[e]
        z, s = K[um], g[um]
        u, o = float(z.min()), float(z.max())
        if o - u < .05:
            return None
        # how long the way up the slope is per millimetre of height, for every height: the laps lie evenly along it
        n = max(8, int(math.ceil((o - u) / .02)))
        k = np.minimum(((z - u) / (o - u) * n).astype(int), n - 1)
        weg, steigung, dort = (np.convolve(np.bincount(k, q, n), np.ones(5), 'same') for q in (np.sqrt(1 + s * s), s, gleitet[um]))
        gut = steigung > 1e-6
        # (the ridge between two laps is to be as low as on a level face: in a hollow they lie closer, for the middle of the ball hardly moves there; over an edge a little further apart)
        je = np.interp(np.arange(n), np.nonzero(gut)[0], weg[gut] / steigung[gut] * np.sqrt(np.clip(dort[gut] / weg[gut], .5, 12)))
        lang = np.concatenate([[0.0], np.cumsum(je * (o - u) / n)])
        # (the lowest lap lies right at the slope's foot, or the ball would leave a seam there; the highest half a row under its upper end)
        erst, letzt = .05 * ae, lang[-1] - .45 * ae
        zahl = 1 + int(math.ceil(max(0.0, letzt - erst) / ae))
        if zahl > 1500:
            return None
        xs, ys = self.rs.xs[f[1]][e[1]], self.rs.ys[f[0]][e[0]]
        if min(len(xs), len(ys)) < 2:
            return None
        gen = contourpy.contour_generator(x=xs, y=ys, z=np.ma.array(K, mask=~(ndimage.binary_dilation(um, iterations=3) & darf)))          # (three cells more: a lap is not to break off where the slope's edge is ragged on the grid)
        out, belegt = [], np.zeros(um.shape, bool)
        for h in np.interp(np.linspace(erst, letzt, zahl) if zahl > 1 else [lang[-1] / 2], lang, np.linspace(u, o, n + 1)):
            for p in gen.lines(float(h)):
                p = np.asarray(p, dtype=float)
                if len(p) < 2 or float(np.hypot(*np.diff(p, axis=0).T).sum()) < .3:
                    continue
                belegt[np.clip(np.round((p[:, 1] - ys[0]) / res).astype(int), 0, len(ys) - 1), np.clip(np.round((p[:, 0] - xs[0]) / res).astype(int), 0, len(xs) - 1)] = True
                out.append((np.column_stack([p, np.full(len(p), h)]), bool(math.dist(p[0], p[-1]) < 1e-9)))
        if not out:
            return None
        fern = ndimage.distance_transform_edt(~belegt) * res
        return out if float((fern[um] > .5 * ae / np.sqrt(1 + s * s) + 1.2 * res).mean()) <= LUECKE else None

    def umlaeufe(self, b, linien, CL, um, ae):
        """the laps one after the other; from one to the next along the surface, without lifting, as long as it lies close by"""
        offen, res, rs = list(linien), self.res, self.rs
        gang = ndimage.binary_dilation(um, iterations=4) & self.grenzen
        while offen:
            nah, start = None, 0
            if b.pos is not None and b.pos[2] is not None and b.pos[2] < bahnen.EILGANG_Z:
                for n, (p, zu) in enumerate(offen):
                    e = np.hypot(p[:, 0] - b.pos[0], p[:, 1] - b.pos[1])
                    i = int(np.argmin(e)) if zu else 0 if e[0] <= e[-1] else len(p) - 1
                    if e[i] <= 2.5 * ae + res:
                        nah, start = n, i
                        break
            p, zu = offen.pop(nah or 0)
            if zu:
                p = np.concatenate([p[start:-1], p[:start + 1]])
                if not self.gleichlauf(p, CL):
                    p = p[::-1]
            elif start:
                p = p[::-1]
            weg = bahnen._verbinder(b.pos, tuple(p[0]), CL, rs, gang) if nah is not None else None
            if weg is None:
                b.anfahren(*p[0])
            else:
                b.linie(weg)
            b.linie([tuple(q) for q in bahnen._vereinfachen(p)[1:]])
        b.hoch()

    def gleichlauf(self, p, CL):
        """a lap from below upwards cuts on its uphill side: that side has to lie to the right"""
        n = np.unique(np.linspace(0, len(p) - 2, 24).astype(int))
        t = p[n + 1, :2] - p[n, :2]
        t = t / np.maximum(np.hypot(*t.T), 1e-9)[:, None] * 2 * self.res
        ort = lambda q: tuple(np.clip(np.round((q[:, k] - (self.rs.xs, self.rs.ys)[k][0]) / self.res).astype(int), 0, CL.shape[1 - k] - 1) for k in (1, 0))
        rechts = np.column_stack([t[:, 1], -t[:, 0]])
        return float(np.sum(CL[ort(p[n, :2] + rechts)] - CL[ort(p[n, :2] - rechts)])) >= 0

    def zeilen(self, b, CL, um, steigt, f, ae, w):
        """rows; where it is steep they run up and down it, so that two of them are nowhere much further apart on the surface than on a level one"""
        res, (gy, gx) = self.res, (np.abs(q) for q in steigt)
        m = um[f]
        steil, laengs = m & (np.hypot(gx, gy) > .8), gx >= gy
        if float(steil.sum()) * res * res < 3:
            x = np.full(m.shape, float(gx[m].sum()) >= float(gy[m].sum()))
        else:
            nah = ndimage.distance_transform_edt(~steil, return_distances=False, return_indices=True)
            x = ndimage.uniform_filter(laengs[tuple(nah)].astype(float), max(3, int(3 / res) | 1)) >= .5
            if ndimage.label(m & x)[1] + ndimage.label(m & ~x)[1] > 40:          # (a relief that turns every way: one way for all of it)
                x = np.full(m.shape, float(gx[steil].sum()) >= float(gy[steil].sum()))
        alt = bahnen.cl_flach
        for richtung, seite in (('x', x), ('y', ~x)):
            l, zahl = ndimage.label(m & seite, np.ones((3, 3)))
            for q in range(1, zahl + 1):
                if float((l == q).sum()) * res * res < .5:
                    continue
                hier = np.zeros(self.S.shape, bool)
                hier[f] = ndimage.binary_dilation(l == q, iterations=2) & m          # (two parts of a slope overlap by two cells)
                bahnen.cl_flach = lambda S, radius, aufl: CL          # (vibemill's rows, laid over the ball's heights)
                try:
                    neu, _ = bahnen.schlichten_raster(self.S, self.rs, w, self.grenzen, hier, self.R, ae, richtung)
                finally:
                    bahnen.cl_flach = alt
                if neu.befehle:
                    b.befehle += neu.befehle
                    b.pos = neu.pos

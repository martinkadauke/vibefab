"""vibeFab: a part milled all round, on the 4th axis of the Carvera Air.

    python cam_rund.py <plan.json> <output dir> [geht|schau|voll]          (teil.stl in the working directory. geht: no paths, only whether the available bits reach every place of it, in half a minute)

The way it goes has run on this very mill: a figure turned on the 4th axis and a long aluminium job. A bar sits in the chuck. It turns only in rapids and high above it, and is cut with X, Y and Z while it
stands still ("3+1"). X0 is the bar's free end, Y0 and Z0 the axis; turned by A, +Y goes towards +Z.
  1. Clearing from four sides, each down to just under the axis: vibemill's own laps, on the height field of what still stands.
  2. The ball in rows along the bar, twelve turns of 30°, in each only over what looks up in it.
  3. A neck holds the part on the rest of the bar. It is sawn through by hand.
What is left of the bar is kept as small cubes. A checker of its own (pruefe) reads nothing but the finished files.

Nothing here knows the server; werkstatt_rund.py starts it."""
import hashlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path

import numpy as np
from scipy import ndimage

import cam_lauf as C          # (first: it knows where vibemill lies, puts its faster functions in place, and the ramp for metal)
import cam_kugel as KU
import cam_mass
import cam_metall as MT
import cam_rundmass as RM
from cam_rundmass import FREI, FUTTER, NASE, RINGS, SCHLAG, STANGEN, UNTER, VORN
from cam_plan import PlanFehler, fund, komma
from shapely.ops import unary_union
from vibemill.app import bahn
from vibemill.cam import bahnen, hoehenfeld, netz

LUFT = bahnen.LUFT
GLATT = dict(holz=(.6, .4, .25), kunststoff=(.6, .4, .25), alu=(.3, .2), messing=(.3, .2))          # how far apart the ball's rows lie: coarse, usual, fine (in metal coarse rows save nothing: they may take less at once and need a pass more)
SCHAFT = 3.175          # the thinnest shank there is
LUECKE = .3          # beside collar and nose, over what the cubes and the grids leave uncertain
PLATTE = 27.0          # the wide plate under the spindle hangs so far over the collar, and reaches far over the bar: it once pressed on a corner of the block ("Motorfehler Z")
GROB = (0, 180, 90, 270)
UEBER = 4.0          # (degrees) two neighbouring turns overlap by so much on either side
FEST = dict(holz=(15.0, 40.0), kunststoff=(15.0, 40.0), alu=(30.0, 150.0), messing=(30.0, 150.0))          # (N at the bit, N/mm² the neck stands): how thick the neck has to be
DATEI_MIN = 240.0          # (minutes) a longer file is cut in two at a turn


def drehe(p, grad):
    """turned about X: +Y goes towards +Z"""
    c, s = math.cos(math.radians(grad)), math.sin(math.radians(grad))
    return np.stack([p[..., 0], p[..., 1] * c - p[..., 2] * s, p[..., 1] * s + p[..., 2] * c], -1)


def ueberstand(w):
    """from the tip to the collar on the bit: 19 mm as on the short ones, or just over the edge"""
    return max(19.0, w['l'] + 1.0)


def halter(w):
    """what is thicker than the edge above the tip: (radius, from how high)"""
    s = ueberstand(w)
    return [(max(w['d'], SCHAFT) / 2 + .15, w['l'] - .5), (4.05, s), (8.5, s + 6.5), (17.5, s + 22.5)]


def schlank(w):
    """its shank is no thicker than its edge: it may go deeper than the edge is long, level by level, as long as nothing touches shank, collar and nose (a figure came out of a 50 mm block with an edge of 12 mm)"""
    return w['d'] >= SCHAFT - .01


def tiefst(CL, G, R, rs, w, mehr=0.0):
    """how low the tip may go at each place, by what stands beside it once everything is cleared that can be: shank, collar and nose stay out of it. All heights as in CL; R: what stands now; mehr: so much higher still"""
    r, res, T = w['d'] / 2, rs.res, np.full(CL.shape, -np.inf)
    R = np.where(np.isfinite(R) & (R > -1e5), R, -1e5)
    for _ in range(12):
        z = np.where(G, np.maximum(CL, T), 1e5)
        steht = np.minimum(R, -bahnen.cl_flach(-z, r, res))
        neu = np.full(CL.shape, -np.inf)
        for rh, ab in halter(w):
            q = ndimage.maximum_filter(steht, size=2 * int(math.ceil((rh + LUECKE) / res)) + 1) if rh > 3 else bahnen.cl_flach(steht, rh, res)
            neu = np.maximum(neu, q - ab + w['ap'] + .3 + mehr)          # (a level may stand so much higher)
        if (neu <= T + 1e-6).all():
            break
        T = np.maximum(T, neu)
    return T


class Sacht(C.BAHN):
    """wood and plastic: steeply down it goes no faster than straight down, as cam_lauf's ramp does it in metal (the ball ran 4.9 mm down into a narrow slot at 25 mm a second)"""

    def _g(self, cmd, x=None, y=None, z=None, f=None):
        if cmd == 'G1' and z is not None and f and self.pos and None not in self.pos and z < self.pos[2] - 1e-6:
            runter, weit = self.pos[2] - z, math.hypot((self.pos[0] if x is None else x) - self.pos[0], (self.pos[1] if y is None else y) - self.pos[1])
            if runter > weit:
                f = min(f, max(self.fz, round(self.fz * math.hypot(runter, weit) / runter)))
        super()._g(cmd, x, y, z, f)


class Stange:
    """what still stands of the bar, as small cubes: v[across, high, along]"""

    def __init__(self, x0, b, h, rund, zelle):
        self.c = zelle
        self.nx, self.ny, self.nz = (int(math.ceil(v / zelle)) for v in (-x0, b, h))
        self.x = x0 + (np.arange(self.nx) + .5) * zelle
        self.y, self.z = (-n * zelle / 2 + (np.arange(n) + .5) * zelle for n in (self.ny, self.nz))
        self.v = np.ones((self.ny, self.nz, self.nx), bool)
        if rund:
            self.v[np.hypot(self.y[:, None], self.z[None, :]) > b / 2] = False

    def _gedreht(self, grad):
        c, s = math.cos(math.radians(grad)), math.sin(math.radians(grad))
        return self.y[:, None] * c - self.z[None, :] * s, self.y[:, None] * s + self.z[None, :] * c, self.c / 2 * (abs(c) + abs(s))

    def oben(self, grad, rs):
        """the height of what stands, seen from above when it is turned by this much; -inf where nothing is"""
        Y, Z, rand = self._gedreht(grad)
        c = self.c
        n = int(math.ceil((abs(self.y[0]) + abs(self.z[0]) + 3) / c))
        S = np.full((2 * n + 1, self.nx), -np.inf)
        j = np.clip(np.round(Y / c).astype(int) + n, 0, 2 * n)
        for k in np.argsort(Z, axis=None):          # (from below upwards: the last one written is the highest)
            a, b = divmod(int(k), self.nz)
            v = self.v[a, b]
            S[j[a, b]][v] = Z[a, b] + rand
        S = ndimage.maximum_filter(S, size=(3, 1), mode='constant', cval=-np.inf)          # (turned askew a row of the grid may get no cube of its own)
        J, I = np.round(rs.ys / c).astype(int) + n, np.floor((rs.xs - (self.x[0] - c / 2)) / c).astype(int)
        gut = (J >= 0) & (J <= 2 * n)
        out = np.full((rs.ny, rs.nx), -np.inf)
        drin = (I >= 0) & (I < self.nx)
        out[np.ix_(gut, drin)] = S[np.ix_(J[gut], I[drin])]
        return out

    def weg(self, grad, boden, rs):
        """everything above this floor is gone (+inf: untouched)"""
        Y, Z, _ = self._gedreht(grad)
        J = np.clip(np.floor((Y - rs.gy0) / rs.res).astype(int), 0, rs.ny - 1)
        I = np.clip(np.floor((self.x - rs.gx0) / rs.res).astype(int), 0, rs.nx - 1)
        B = boden[:, I]
        for a in range(self.ny):
            self.v[a] &= ~(Z[a][:, None] >= B[J[a]])


def kanten(S, res, nur_grat=False):
    """an edge that points up lies between two cells and higher than both: the heights with that added. nur_grat: only on such edges, the slopes stay as they are"""
    S = np.asarray(S, dtype=float)
    out, leer = S.copy(), S < -50          # (where nothing stands there is no neighbour to lie over: a strip one cell wide got 56 mm added)
    for ax in (0, 1):
        d = np.diff(S, axis=ax)
        d[(leer[1:] | leer[:-1]) if ax == 0 else (leer[:, 1:] | leer[:, :-1])] = 0
        vor, nach = [(0, 0), (0, 0)], [(0, 0), (0, 0)]
        vor[ax], nach[ax] = (1, 0), (0, 1)
        a, b = np.pad(d, vor), -np.pad(d, nach)          # (how far it lies over its two neighbours)
        m = np.where((a >= 0) & (b >= 0), 1.05 * a * b / np.maximum(a + b, 1e-9), 0)          # (so high it can be between them, at the most)
        if not nur_grat:
            steil = np.maximum(np.where(np.abs(a) > 4 * res, 0, np.abs(a)), np.where(np.abs(b) > 4 * res, 0, np.abs(b)))          # (a wall's top is no higher than its cells)
            m = np.where((a >= 0) & (b >= 0), m, .55 * steil)
        out = np.maximum(out, S + m)
    return out


class Seite(cam_mass.Mass):
    """the part in one turn, for its walls to size: cam_mass looks at them again on its fine grid"""

    def __init__(self, r, grad, rs, H):
        self.t3, self.res, self.rs = drehe(r.tri, grad), rs.res, rs
        e = self.t3.reshape(-1, 3)
        (self.px, self.py), (x1, y1) = e.min(0)[:2], e.max(0)[:2]
        self.Lp, self.Bp = x1 - self.px, y1 - self.py
        self.teil, self.top = np.isfinite(H) & (np.meshgrid(rs.xs, rs.ys)[0] > r.x_teil), H
        # (neck and bar have no walls to size: from them the bit keeps its distance as before)
        self.andere = bahnen.cl_flach(np.where(self.teil | ~np.isfinite(H), -99.0, H), r.grob['d'] / 2 + .6 * rs.res, rs.res)


def wandlaeufe(S, rs, w, ok, R, ap, seite=None, oben=0.0, frei=None):
    """vibemill's laps along walls, level by level, and one more on every flat floor: its levels count from the top, so a pocket whose floor lies between two of them kept the reserve at the foot of its walls.
    seite: the walls to size (only in the exact pass). frei: how low the tip may go for shank and nose, out of its own heights"""
    CL = bahnen.cl_flach(np.where(S < -50, S, kanten(S, rs.res)), w['d'] / 2 + .6 * rs.res, rs.res)
    if frei is not None:          # (deeper than the edge is long: there every lap keeps off the walls by a cell, and the skin that stays on the steps is taken by flanken(), level by level. To size at some depths only, the bit ran into it along its whole edge)
        CL, seite = np.maximum(CL, frei(CL, ok)), None
    b, tief = bahnen.Bahn(w, rs, R), float(np.min(np.where(ok, CL, np.inf)))
    if not np.isfinite(tief) or tief > -.05:
        return b
    eben = ok & (ndimage.maximum_filter(CL, 3) - ndimage.minimum_filter(CL, 3) < .004) & (CL < -.05)
    hoehen, zahl = np.unique(np.round(CL[eben], 2), return_counts=True)
    boden = {}          # (every floor by its own true height)
    for h, n in zip(hoehen, zahl):
        if n * rs.res ** 2 > .2 and not any(abs(h - q) < .015 for q in boden):
            boden[float(h)] = float(np.max(CL[eben & (np.abs(CL - h) < .015)]))
    stufen = [round(-ap * k, 4) for k in range(1, int((-tief - 1e-9) // ap) + 1)]
    for z in sorted({*stufen, *boden.values(), tief}, reverse=True):
        reg = (CL <= z + 1e-4) & ok
        if z not in stufen and z > tief + 1e-6:          # (a floor concerns the pocket it belongs to)
            l, n = ndimage.label(reg)
            reg &= np.isin(l, np.unique(l[eben & (np.abs(CL - z) < .015)]))
        andere = unary_union(bahnen.maske_zu_polygonen(ok & (seite.andere <= z + oben + 1e-4), rs)) if seite is not None and reg.any() else None
        for poly in bahnen.maske_zu_polygonen(reg, rs):
            for q in seite.genau(poly, z + oben, w['d'] / 2, andere) if seite is not None else [poly.simplify(.01, preserve_topology=True)]:
                q = bahnen.orient(q, 1.0)
                for ring in [q.exterior, *q.interiors]:
                    if ring.length < 1.0:
                        continue
                    if seite is not None:          # (nothing higher than this level is within the bit's radius of it)
                        bahn = np.column_stack([np.asarray(ring.coords)[:, :2], np.full(len(ring.coords), z)])
                    else:
                        pts, cl, _ = bahnen._abtasten(ring, CL, rs)
                        bahn = bahnen._vereinfachen(bahnen._treppe(np.column_stack([pts, np.maximum(z, cl)])))
                    b.anfahren(*bahn[0])
                    b.linie([tuple(p) for p in bahn[1:]])
    b.hoch()
    return b


class Rund:
    def __init__(self, plan, voll):
        self.plan, self.voll, self.funde = plan, voll, []
        self.prof = plan['material']['profil']
        self.gruppe = MT.gruppe(self.prof)
        self.wz = C.fraeser(self.prof)
        bahnen.Bahn = C.Rampe if self.gruppe in ('alu', 'messing') else Sacht
        self.legen(netz.lade('teil.stl'))
        self.werkzeuge()
        self.stange()

    def tiefer(self, w):
        """does this bit have to go deeper into this bar than its edge is long?"""
        return self.dick / 2 + UNTER > w['l'] - .5 + 1e-6

    def unterstes(self, w):
        """lower the tip never goes: the wide plate under the spindle would come down on the bar's corner, wherever that stands"""
        return self.ecke - ueberstand(w) - PLATTE + 1

    def hohe_waende(self, w):
        """deep and narrow, or deeper than its edge: then no lap may come nearer to a high wall than the ones above it, or it meets the skin they left along its whole edge at once"""
        return bool(w.get('schael')) or self.tiefer(w)

    # ---- the part in the bar
    def legen(self, tri):
        g = self.plan.setdefault('lage', {})
        achse = g.get('achse') or 'xyz'[int(np.argmax(np.ptp(tri.reshape(-1, 3), axis=0)))]
        tri = tri[:, :, {'x': (0, 1, 2), 'y': (1, 2, 0), 'z': (2, 0, 1)}[achse]].astype(float)          # (going round keeps left and right as they are)
        quer = np.unique(np.round(tri.reshape(-1, 3)[:, 1:], 3), axis=0)
        breit = lambda a: max(np.ptp(quer[:, 0] * math.cos(a) - quer[:, 1] * math.sin(a)), np.ptp(quer[:, 0] * math.sin(a) + quer[:, 1] * math.cos(a)))
        if g.get('drehung') is None:          # (as it was drawn, unless turned it fits a clearly thinner bar)
            b = min(range(90), key=lambda a: breit(math.radians(a)))
            g['drehung'] = b if breit(math.radians(b)) < .92 * breit(0.0) else 0
        tri = drehe(tri, g['drehung'])
        lo, hi = tri.reshape(-1, 3).min(0), tri.reshape(-1, 3).max(0)
        self.weg_von = np.array([hi[0], (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2])
        tri = tri - self.weg_von
        self.Lp = float(hi[0] - lo[0])
        if g.get('andersrum') is None:          # (the end with more flesh towards the chuck: there the neck holds it. A cup is wide and has only its rim)
            self.tri, tief = tri, min(1.0, self.Lp / 20)
            links, rechts = (self.dickste(x)[2] for x in (tief - self.Lp, -tief))
            g['andersrum'] = bool(rechts > 1.15 * links)
        if g['andersrum']:
            tri = tri * np.array([-1.0, -1.0, 1.0]) - np.array([self.Lp, 0, 0])
        g['achse'] = achse
        self.tri = tri - np.array([VORN, 0, 0])
        e = self.tri.reshape(-1, 3)
        self.hy, self.hz = float(np.abs(e[:, 1]).max()), float(np.abs(e[:, 2]).max())
        self.rmax = float(np.hypot(e[:, 1], e[:, 2]).max())

    def im_teil(self, p):
        """a place on the bar, in the part's own frame"""
        p, g = np.asarray(p, float) + np.array([VORN, 0, 0]), self.plan['lage']
        if g['andersrum']:
            p = (p + np.array([self.Lp, 0, 0])) * np.array([-1.0, -1.0, 1.0])
        p = drehe(p + self.weg_von, -g['drehung'])
        return p[..., np.argsort({'x': (0, 1, 2), 'y': (1, 2, 0), 'z': (2, 0, 1)}[g['achse']])]

    def erreicht(self, tiefen=(.3, .6, 1.0, 1.6, 2.5, 4.0), n=36000):
        """Where does none of the bits get to? No paths, only the part itself: in every turn the lowest the ball can be over each place (and the flat bit in the four turns it clears in), with shank, collar and nose clear of the part and of the
        stump. What no turn takes away stays -> [{tief: so much stays at least, flaeche, ort: in the part's own frame, gross}], the worst first"""
        a, b, c = self.tri[:, 0], self.tri[:, 1], self.tri[:, 2]
        q = np.cross(b - a, c - a)
        fl = np.linalg.norm(q, axis=1) / 2
        gut = fl > 1e-9
        a, b, c, q, fl = a[gut], b[gut], c[gut], q[gut] / (2 * fl[gut])[:, None], fl[gut]
        zufall = np.random.default_rng(1)
        k = zufall.choice(len(fl), size=n, p=fl / fl.sum())
        u, v = zufall.random((2, n))
        u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
        P, N = a[k] + (b - a)[k] * u[:, None] + (c - a)[k] * v[:, None], q[k]
        da = P[:, 0] > self.x_teil + 1.5          # (at the neck it is sawn and filed)
        P, N, je = P[da], N[da], float(fl.sum()) / n
        weg, res = np.zeros((len(P), len(tiefen)), bool), .2
        for m in range(self.lagen):
            grad = m * 360.0 / self.lagen
            C.melde('Kommt der Fräser überall hin?', .05 + .9 * m / self.lagen)
            for w in (self.fein, self.grob) if grad in GROB else (self.fein,):
                r, ball = w['d'] / 2, w.get('typ') == 'kugel'
                rs = self.raster(res, w)
                H = self.feld(grad, rs)
                S = np.where(np.isfinite(H), H, -99.0)
                K = KU.cl(S, r, res)[0] if ball else bahnen.cl_flach(S, r + .1, res)
                for rh, ab in halter(w):
                    K = np.maximum(K, (ndimage.maximum_filter(S, size=2 * int(math.ceil((rh + LUECKE) / res)) + 1) if rh > 3 else bahnen.cl_flach(S, rh, res)) - ab + .3)
                K = np.maximum(K, self.unterstes(w) + .1)
                K[:, (rs.xs < self.x_backen + NASE) | (rs.xs > r + 1.2)] = 1e5
                E = -(KU.cl(-K, r, res)[0] if ball else bahnen.cl_flach(-K, r, res))
                for t, d in enumerate(tiefen):
                    Q = drehe(P + N * d, grad)
                    j, i = np.clip(np.round((Q[:, 1] - rs.ys[0]) / res).astype(int), 0, rs.ny - 1), np.clip(np.round((Q[:, 0] - rs.xs[0]) / res).astype(int), 0, rs.nx - 1)
                    weg[:, t] |= Q[:, 2] >= E[j, i] - .15
        # (so much stays there as a ball would find room in: beside a sharp inner edge it is six tenths at most, the edge gets round; in a gap half its width)
        from scipy.spatial import cKDTree
        baum, bleibt = cKDTree(P), np.zeros(len(P))
        for t, d in enumerate(tiefen):
            i = np.nonzero(~weg[:, t])[0]
            if len(i):
                Q = P[i] + N[i] * d
                weit, s = baum.query(Q)
                draussen = ((Q - P[s]) * N[s]).sum(axis=1) > 0
                bleibt[i] = np.maximum(bleibt[i], np.where(draussen, np.minimum(weit, d), 0.0))
        bleibt[bleibt < .25] = 0
        out, nummer = [], np.zeros(len(P), int)
        zu = bleibt > 0
        if zu.any():
            z = np.floor((P[zu] - P.min(0)) / 1.5).astype(int) + 1
            raum = np.zeros(z.max(0) + 2, bool)
            raum[tuple(z.T)] = True
            l, zahl_ = ndimage.label(raum, np.ones((3, 3, 3)))
            nummer[zu] = l[tuple(z.T)]
            for s in range(1, zahl_ + 1):
                m = nummer == s
                schlimm = P[m][bleibt[m] >= bleibt[m].max() - 1e-9]
                ort = schlimm[np.argmin(np.linalg.norm(schlimm - schlimm.mean(0), axis=1))]
                out.append(dict(tief=float(bleibt[m].max()), tief_flaeche=float((bleibt[m] >= .6).sum() * je), flaeche=float(m.sum() * je), ort=[round(float(x), 1) for x in self.im_teil(ort)], gross=[round(float(x), 1) for x in np.ptp(self.im_teil(P[m]), axis=0)]))
        return sorted(out, key=lambda f: (-f['tief_flaeche'], -f['flaeche']))

    def werkzeuge(self):
        """the thickest flat bit whose edge reaches the axis (walls come out exact with it), else the thickest that gets there at all, and the ball"""
        k = self.plan.get('kantel') or {}
        halb = max(float(k.get('b') or 0), float(k.get('h') or 0), 2 * max(self.hy, self.hz) + 2 * RINGS) / 2
        self.mal = lambda w: w['l'] - .5 < halb + SCHLAG + UNTER - 1e-6          # (deeper than its edge is long)
        lang = [w for w in C.flach(self.wz).values() if w['d'] >= 2.4 and (schlank(w) or not self.mal(w))]
        if not lang:
            l = max((w['l'] for w in C.flach(self.wz).values() if w['d'] >= 2.4), default=0)
            darf = math.floor(2 * (l - .5 - UNTER - SCHLAG))
            if 2 * max(self.hy, self.hz) + 2 * RINGS <= darf:          # (the part would do, only the bar is too thick)
                raise PlanFehler('Die Stange ist zu dick: Die Fräser reichen für höchstens %s mm%s.' % (komma(darf, 0), '' if self.gruppe == 'holz' else ' in ' + MT.NAMEN[self.gruppe].split(',')[0]))
            raise PlanFehler('So dick geht es rundum nicht: Die Fräser reichen für höchstens %s mm%s.' % (komma(math.floor(2 * (l - .5 - UNTER - SCHLAG - RINGS)), 0), '' if self.gruppe == 'holz' else ' in ' + MT.NAMEN[self.gruppe].split(',')[0]))
        kugeln = KU.kugeln(self.wz)
        if not kugeln:
            raise PlanFehler('Für rundum braucht es einen Kugelfräser. Es ist keiner im Bestand.')
        self.grob, self.fein = max(lang, key=lambda w: (not self.mal(w), w['d'], bool(w.get('schael')), -w['l'])), max(kugeln.values(), key=lambda w: (w['d'], w['l']))
        self.schmal = max((w for w in lang if w['d'] < .7 * self.grob['d']), key=lambda w: (not self.mal(w), w['d'], -w['l']), default=None)          # (for slots and corners the thick one does not get into)

    def stange(self):
        """how thick and how long the bar has to be, where the chuck begins, and the neck"""
        k = self.plan.setdefault('kantel', {})
        reicht = RM.STANGE if schlank(self.grob) else min(2 * (self.grob['l'] - .5 - UNTER - SCHLAG), RM.STANGE)
        braucht_ = lambda rund: 2 * (self.rmax if rund else max(self.hy, self.hz)) + 2 * RINGS
        kauf = lambda rund: float(next((v for v in STANGEN[self.gruppe] if braucht_(rund) - .01 <= v <= reicht), math.ceil(braucht_(rund) - .01)))          # (as long as the bit reaches through it)
        rund = k.get('form') == 'rund' or not k.get('form') and not k.get('b') and self.gruppe in ('alu', 'messing') and math.pi / 4 * (kauf(True) + 1) ** 2 < .95 * (kauf(False) + 1) ** 2          # (metal is sold round as well, and every corner less is an hour less; wood is sawn by the user)
        braucht = braucht_(rund)
        if k.get('b') and k.get('h') and not rund and abs(float(k['b']) - float(k['h'])) > .5:
            raise PlanFehler('Das Futter hält nur quadratische oder runde Stangen. Säg oder hobel sie auf %s × %s mm.' % ((komma(min(float(k['b']), float(k['h'])), 0),) * 2))
        if not k.get('b'):
            k.update(b=kauf(rund), geraten=True)
        k['h'] = k['b']
        self.b, self.h, self.rund, self.braucht = float(k['b']), float(k['b']), rund, braucht - 1.0
        if self.b < self.braucht - .01:
            raise PlanFehler('Die Stange ist zu dünn: Es braucht mindestens %s.' % (('Ø %s mm' if rund else '%s × %s mm') % ((komma(math.ceil(self.braucht - .01), 0),) * (1 if rund else 2))))
        self.dick = self.b + 2 * SCHLAG          # (what everything reckons with: nobody touches off a bar, so it may stand out a little further than measured)
        self.ecke, self.z_dreh = RM.ecke(self.b, rund), RM.dreht(self.b, rund)
        if self.z_dreh is None:
            raise PlanFehler('Die Stange ist zu dick für die 4. Achse: höchstens %s mm, das Teil darin höchstens %s mm.' % (komma(RM.STANGE, 0), komma(RM.DICK_MAX, 0)))
        self.r_klein = min(self.grob['d'], self.fein['d']) / 2
        self.x_teil = -(VORN + self.Lp)
        # (the stump at the chuck stays as thick as the bar. Down at the neck collar and nose hang beside it)
        hoch = self.dick / 2 + UNTER + .5
        self.x_hals = self.x_teil - max(self.grob['d'], self.fein['d'], *(rh + .9 - 2.5 + self.grob['d'] / 2 for rh, ab in halter(self.grob)[1:3] if hoch > ab)) - 2.5
        self.x_backen = self.x_hals + self.r_klein - NASE
        self.L = math.ceil(-self.x_backen + RM.griff(self.b))
        if k.get('l') and self.b >= RM.BACKEN_DICK[0]:          # (so wide a block goes in no further than the step of the jaws: all the rest sticks out)
            self.x_backen = min(self.x_backen, RM.griff(self.b) - float(k['l']))
        if k.get('l') and float(k['l']) < self.L - .01:
            raise PlanFehler('Die Stange ist zu kurz: Es braucht mindestens %s mm.' % komma(self.L, 0))
        k['l'] = float(k.get('l') or self.L)
        frei = -self.x_backen
        if frei > FREI:
            raise PlanFehler('Das Teil ist zu lang für die 4. Achse: höchstens etwa 160 mm.')
        self.hals()
        n = self.innenkanten()
        if n > 4:
            self.funde.append(fund('hinweis', 'Innenecken können rund bleiben, mit bis zu %s mm Radius.' % komma(max(self.grob['d'], self.fein['d']) / 2, 1), kenn='innen'))
        self.biegt = self.durchbiegung()
        if self.biegt > .25:          # (a finished shaft is no longer the bar: at its free end it gives way under the bit)
            zu = self.biegt > 1.5
            self.funde.append(fund('stopp' if zu else 'warnung', 'Frei herausragend gibt das Teil vorn etwa %s mm nach. %s' % (komma(self.biegt, 1), 'So wird es nichts: Mach es kürzer oder dicker, oder teil es.' if zu else 'Dort wird es ungenau und kann rattern.'), kenn='federt'))

    def schnitt(self, x):
        """the part's cross-section at this x -> [polygons in (y, z)], only where there is material"""
        import shapely
        from shapely.ops import polygonize
        t = self.tri[(self.tri[:, :, 0].min(1) < x) & (self.tri[:, :, 0].max(1) > x)]
        linien = []
        for q in t:
            p = []
            for a, b in ((0, 1), (1, 2), (2, 0)):
                u, v = q[a], q[b]
                if (u[0] - x) * (v[0] - x) < 0:
                    s = (x - u[0]) / (v[0] - u[0])
                    p.append(tuple(np.round(u[1:] + s * (v[1:] - u[1:]), 4)))
            if len(p) == 2 and p[0] != p[1]:
                linien.append(shapely.LineString(p))
        l = list(polygonize(unary_union(linien))) if linien else []
        # (a bore is a face of its own too: what lies inside an even number of outlines is air)
        return [q for q in l if sum(shapely.Polygon(g.exterior).covers(q.representative_point()) for g in l) % 2]

    def innenkanten(self):
        """-> mm of sharp inner corners (two faces that meet by more than 40 degrees with the material outside)"""
        ecken, nr = np.unique(np.round(self.tri.reshape(-1, 3), 4), axis=0, return_inverse=True)
        nr = nr.reshape(-1, 3)
        n = np.cross(self.tri[:, 1] - self.tri[:, 0], self.tri[:, 2] - self.tri[:, 0])
        lang = np.linalg.norm(n, axis=1)
        n = n / np.maximum(lang, 1e-12)[:, None]
        k = np.concatenate([nr[:, [0, 1]], nr[:, [1, 2]], nr[:, [2, 0]]])
        von, dritte = np.tile(np.arange(len(nr)), 3), np.concatenate([nr[:, 2], nr[:, 0], nr[:, 1]])
        schl = np.sort(k, axis=1)
        o = np.lexsort((schl[:, 1], schl[:, 0]))
        a, b = o[:-1], o[1:]
        paar = (schl[a] == schl[b]).all(axis=1) & (lang[von[a]] > 1e-9) & (lang[von[b]] > 1e-9)
        a, b = a[paar], b[paar]
        knick = (n[von[a]] * n[von[b]]).sum(axis=1) < math.cos(math.radians(40))
        innen = ((ecken[dritte[b]] - ecken[schl[a, 0]]) * n[von[a]]).sum(axis=1) > 1e-4
        return float(np.linalg.norm(ecken[schl[a, 0]] - ecken[schl[a, 1]], axis=1)[knick & innen].sum())

    def durchbiegung(self):
        """how far the finished part gives way at its free end under the last, light cut (a cantilever, every slice as stiff as a round one of the same area)"""
        r, c = float(np.abs(self.tri[:, :, 1:]).max()) + 1, 1.0
        nx = max(2, int(math.ceil(self.Lp / c)))
        top, bot = hoehenfeld.rastern(self.tri, self.x_teil, -r, .5, 2 * nx, int(math.ceil(4 * r)))
        f = np.maximum(np.nansum(top - bot, axis=0) * .5, .5)          # (mm² of every half millimetre along the part)
        weit = -(self.x_teil + (np.arange(len(f)) + .5) * .5)          # (from the bar's free end)
        kraft, steif = dict(holz=(4.0, 9000.0), kunststoff=(4.0, 2500.0), alu=(6.0, 70000.0), messing=(6.0, 100000.0))[self.gruppe]
        hals = np.arange(self.x_hals, self.x_teil, .5)
        return float(kraft / steif * .5 * ((weit ** 2 / (f ** 2 / (4 * math.pi))).sum() + (hals ** 2 / (math.pi * self.r_hals ** 4 / 4)).sum()))

    def dickste(self, x):
        """where the part has most flesh in this cross-section -> (y, z, how far to the nearest edge)"""
        from shapely.ops import polylabel          # (the compute server's shapely is an older one)
        # (exactly through a ring of the net's own corners there is no closed outline: a hair beside it)
        l = next((l for dx in (.0137, -.0311, .0671) for l in [[(float(q.boundary.distance(m)), m) for q in self.schnitt(x + dx) if q.area > .5 for m in [polylabel(q, .05)]]] if l), [])
        if not l:
            return 0.0, 0.0, 0.0
        r, m = max(l, key=lambda q: q[0])
        return m.x, m.y, r

    def hals(self):
        """the neck: as thick as the load asks for, there where the part is thickest at that end"""
        kraft, traegt = FEST[self.gruppe]
        soll = max(2.0 if self.gruppe in ('alu', 'messing') else 3.0, (8 * kraft * self.Lp / (math.pi * traegt)) ** (1 / 3))
        tief = min(1.0, self.Lp / 20)
        *self.mitte, ri = self.dickste(self.x_teil + tief)
        drueben = self.dickste(-VORN - tief)[2]
        self.r_hals = round(min(soll, .95 * ri, .45 * min(self.b, self.h)), 2)
        if self.r_hals < 1.0 and drueben < 1.1:
            raise PlanFehler('An beiden Enden ist das Teil zu dünn zum Festhalten. Mach ein Ende dicker.')
        # (soll stands twice the load. Under eight tenths of it the neck gives way: that is no warning, that plan does not go to the mill)
        if self.r_hals < soll - .01:
            reisst = self.r_hals < .77 * soll          # (there it bears a tenth more than it should)
            self.funde.append(fund('stopp' if reisst else 'hinweis', 'Am Futter hält das Teil nur ein Hals von %s mm. %s' % (komma(2 * self.r_hals, 1), 'Der bricht beim Fräsen ab, nötig sind %s mm. Mach das Teil an einem Ende dicker, oder teil es.' % komma(math.ceil(20 * soll) / 10, 1) if reisst else 'Das ist knapp: Bleib dabei.'),
                                   wege=[('Andersherum', [dict(was='andersrum', zahl=0 if self.plan['lage']['andersrum'] else 1)])] if drueben > 1.1 * ri else [], kenn='hals'))

    # ---- what is to stand, seen from above
    def raster(self, res, w):
        r = w['d'] / 2
        x0, y0 = self.x_hals - 3 * r - 1, -(self.ecke + r + 2)
        return bahnen.Raster(x0, y0, res, int(math.ceil((r + 2 - x0) / res)), int(math.ceil(-2 * y0 / res)))

    def rest_oben(self, grad, Y):
        """the bar itself, seen from above when it is turned by this much"""
        if self.rund:
            return np.where(np.abs(Y) < self.dick / 2, np.sqrt(np.maximum((self.dick / 2) ** 2 - Y * Y, 0)), -np.inf)
        c, s = math.cos(math.radians(grad)), math.sin(math.radians(grad))
        hoch, tief = np.full(Y.shape, np.inf), np.full(Y.shape, -np.inf)
        for a, o, q in ((s, self.dick / 2, -Y * c), (c, self.dick / 2, Y * s)):          # (|y c + z s| <= b/2 and |z c - y s| <= h/2)
            if abs(a) > 1e-9:
                u, v = (o + q) / a, (-o + q) / a
                hoch, tief = np.minimum(hoch, np.maximum(u, v)), np.maximum(tief, np.minimum(u, v))
            else:
                hoch = np.where(np.abs(q) <= o + 1e-9, hoch, -np.inf)
        return np.where(hoch >= tief, hoch, -np.inf)

    def feld(self, grad, rs, rastern=None):
        """the part with its neck and the rest of the bar -> heights, -inf where nothing is to stand"""
        top, _ = (rastern or hoehenfeld.rastern)(drehe(self.tri, grad), rs.gx0, rs.gy0, rs.res, rs.nx, rs.ny)
        H = np.where(np.isnan(top), -np.inf, top)
        X, Y = np.meshgrid(rs.xs, rs.ys)
        m = drehe(np.array([0.0, *self.mitte]), grad)
        q = self.r_hals ** 2 - (Y - m[1]) ** 2
        hals = (X > self.x_hals - .5) & (X < self.x_teil + .5) & (q > 0)
        H[hals] = np.maximum(H[hals], m[2] + np.sqrt(q[hals]))
        rest = X <= self.x_hals
        H[rest] = self.rest_oben(grad, Y)[rest]
        return H

    def schaele(self, S, rs, w, G, R):
        """From the open sides inwards, row by row along the bar: deep and narrow, so that each row takes hold of a strip only. A block went that way three times as fast as in thin layers. What is not open to a side stays for those.
        S, R: heights from the bar's top; R is cut down -> the commands"""
        p, r, res = w['schael'], w['d'] / 2, rs.res
        X, Y = np.meshgrid(rs.xs, rs.ys)
        ziel = float(S.min())
        CL = bahnen.cl_flach(np.where(S > ziel + 1e-6, S + .35, S), r + .6 * res + .3, res)          # (beside the part right down to the floor, three tenths away from it: deep and narrow the bit gives way)
        CL = np.maximum(CL, tiefst(CL, G, R, rs, dict(w, ap=p['ap'])))
        weit = max(1, int(round(p['ae'] / res)))
        stufen = [-p['ap'] * k for k in range(1, int((-ziel - .01) / p['ap']) + 1)] + [ziel]
        b = C.Rampe.__base__(dict(w, f=p['f']), rs, R)          # (it goes down where nothing stands: no ramp)
        for z in [round(v, 4) for v in stufen]:
            erl = (CL <= z + 1e-6) & G
            hoch = bahnen.cl_flach(R, r, res) - z
            soll = erl & (hoch > .3)
            zu = ~erl & (np.abs(Y) <= self.ecke + r + .5)
            unten = np.cumsum(zu, axis=0) == 0
            oben = np.cumsum(zu[::-1], axis=0)[::-1] == 0
            weg = np.zeros(erl.shape, bool)
            for offen, s in ((unten, 1), (oben & ~unten, -1)):
                m, vor = soll & offen & (hoch <= p['ap'] + .1), True
                for j in range(rs.ny)[::s * weit]:
                    i = np.nonzero(m[j])[0]
                    if not len(i):
                        continue
                    l = [q for q in np.split(i, np.nonzero(np.diff(i) > 1)[0] + 1) if len(q) * res > .4]
                    for q in (l if vor else [q[::-1] for q in l[::-1]]):
                        a, e, y = int(q[0]), int(q[-1]), float(rs.ys[j])
                        nah = False
                        if b.pos is not None and None not in b.pos and abs(b.pos[2] - z) < 1e-6 and .5 * res < (y - b.pos[1]) * s <= weit * res + 1e-6:          # (the next row lies beside: along the one just cut to where it begins, and over)
                            k, da = rs.zelle(b.pos[0], b.pos[1])[0], j - s * weit
                            nah = bool(erl[da, min(k, a):max(k, a) + 1].all())
                            if nah:
                                b.linie([(float(rs.xs[a]), float(rs.ys[da]), z)])
                        if not nah:          # (down beside it, where the row before has cleared)
                            b.anfahren(float(rs.xs[a]), y - s * weit * res, z)
                        b.linie([(float(rs.xs[a]), y, z), (float(rs.xs[e]), y, z)])
                        weg[j, min(a, e):max(a, e) + 1] = True
                    vor = not vor
            if weg.any():
                n = ndimage.binary_dilation(weg, np.ones((2 * weit - 1, 1))) & erl if weit > 1 else weg          # (between two rows)
                f = bahnen.scheibe_um(n, r, res)
                R[f] = np.minimum(R[f], z)
        b.hoch()
        return b.befehle

    # ---- the paths. Each turn has its own heights: Z0 of vibemill's functions is the highest that still stands
    def schruppe(self, grad, stange):
        w, r = self.grob, self.grob['d'] / 2
        rs = self.raster(.25 if self.voll or w.get('schael') else .4, w)
        H, R = self.feld(grad, rs), stange.oben(grad, rs)
        X, Y = np.meshgrid(rs.xs, rs.ys)
        oben = float(R[np.isfinite(R)].max())
        S = np.maximum(np.where(np.isfinite(H), H, -UNTER), -UNTER)
        vorn = max(self.x_backen + NASE, self.x_hals + r + .6 if self.hohe_waende(w) else -np.inf)          # (the stump's wall is nobody's: well clear of it)
        aufmass = MT.START[self.gruppe]['aufmass'] if self.gruppe != 'holz' else .3
        G = (X >= vorn) & (X <= r + 1.2) & (np.abs(Y) <= self.ecke + r + .5)
        # what stands no more than a thin layer over the part is the ball's (and the cubes' own unevenness): from above, and beside it, where another side has left its steps
        dick = .9 if self.gruppe in ('holz', 'kunststoff') else .45
        daneben = bahnen.cl_flach(S, aufmass + w['ap'] + .1, rs.res) if grad != GROB[0] else S
        Rz = np.where(np.isfinite(R) & (R - daneben - aufmass > dick), R - oben, LUFT)
        if not (Rz > LUFT / 2).any():
            return [], oben
        davor = np.where(np.isfinite(R), R - oben, LUFT)
        erst = []
        if w.get('schael'):
            Q = davor.copy()
            erst = self.schaele(S - oben, rs, w, G, Q)
            R = np.where(Q > LUFT / 2, Q + oben, -np.inf)
            # (the skin this very pass has left on a wall is not the ball's: it goes level by level from the top, or a lap further down meets all of it at once)
            eben = bahnen.scheibe_um(Q < davor - .5, 1.0, rs.res)
            Rz = np.where(np.isfinite(R) & (R - np.where(eben, S, daneben) - aufmass > dick), R - oben, LUFT)
        C.Rampe.raeumt = True
        T = tiefst(bahnen.cl_flach(S - oben + aufmass, r + .6 * rs.res, rs.res), G, R - oben, rs, w) if self.tiefer(w) else None
        b, _ = bahnen.schruppen(S - oben, rs, w, G, Rz, w['ap'], aufmass, ueberlapp=.4, tiefst=T, rand=2.5 * rs.res if erst else 0.0)
        C.Rampe.raeumt = False
        if not b.befehle and not erst:
            return [], oben
        befehle = self.schnell_hinunter([*erst, *b.befehle], rs, davor, lambda h: bahnen.cl_flach(h, r + .6, rs.res), w)
        stange.weg(grad, self.stempel(befehle, w, rs) + oben, rs)
        return befehle, oben

    def nur_schmal(self, grad):
        """where the thick bit leaves something standing that the thin one gets at, seen in this turn -> (mask on the thin one's grid, that grid), or None"""
        rs = self.raster(.25, self.grob)
        H = self.feld(grad, rs)
        S = np.maximum(np.where(np.isfinite(H), H, -UNTER), -UNTER)
        bleibt = lambda w: -bahnen.cl_flach(-bahnen.cl_flach(S, w['d'] / 2, rs.res), w['d'] / 2, rs.res)
        m = ndimage.binary_opening(bleibt(self.grob) - bleibt(self.schmal) > .6, np.ones((2, 2))) & (np.meshgrid(rs.xs, rs.ys)[0] > self.x_teil + .5)
        return (m, rs) if float(m.sum()) * rs.res ** 2 > 3 else None

    def waende(self, grad, stange, nur=None):
        """The ball only finishes what looks up. What stands upright in a turn, the walls of holes and pockets, gets laps with the clearing bit, to size, level by level. (The part's outline from above is no wall: other turns see it)"""
        w, r = self.grob, self.grob['d'] / 2
        rs = self.raster(.125 if self.voll else .25, w)
        H = self.feld(grad, rs)
        da = np.isfinite(H)
        roh = np.where(da, H, -99.0)
        unten = ndimage.binary_fill_holes(da) & ~da          # (a hole right through)
        unten |= da & (ndimage.maximum_filter(roh, 3) - roh > 2 * KU.STEIL * rs.res) & (ndimage.maximum_filter(roh, 3) - roh > .5)
        X, Y = np.meshgrid(rs.xs, rs.ys)
        unten &= X > self.x_hals + 3 * r
        l, n = ndimage.label(ndimage.binary_dilation(unten, iterations=2))
        if n:
            unten &= (np.bincount(l.ravel()) * rs.res ** 2 > 1.5)[l]
        if nur is not None:          # (the thin bit: only where the thick one has not been)
            m, g = nur
            j, i = (np.clip(np.floor((v - o) / g.res).astype(int), 0, n_ - 1) for v, o, n_ in ((rs.ys, g.gy0, g.ny), (rs.xs, g.gx0, g.nx)))
            unten &= ndimage.binary_dilation(m, iterations=max(1, int(1.2 / g.res)))[np.ix_(j, i)]
            if not unten.any():
                return [], 0.0
        if not unten.any() and not self.absaetze():
            return [], 0.0
        R = stange.oben(grad, rs)
        oben = float(R[np.isfinite(R)].max())
        S = np.maximum(np.where(da, H, -UNTER), -UNTER)
        G = (X >= self.x_backen + NASE) & (X <= r + 1.2) & (np.abs(Y) <= self.ecke + r + .5)
        if self.hohe_waende(w):          # (the skin on a high step belongs to flanken(), and the stump's to nobody)
            G &= X >= self.x_hals + r + .6
            for xs, s in self.absaetze():
                G &= ~(((X - xs) * s > -.2) & ((X - xs) * s < r + .5))
        steht = np.where(np.isfinite(R), R - oben, LUFT)
        b = wandlaeufe(S - oben, rs, w, G & bahnen.scheibe_um(unten, r + .4, rs.res), steht.copy(), w['ap'], Seite(self, grad, rs, H) if self.voll else None, oben, (lambda cl, ok: tiefst(cl, ok, R - oben, rs, w, .7)) if self.tiefer(w) else None) if unten.any() else bahnen.Bahn(w, rs, steht.copy())
        if nur is None:
            self.flanken(b, H, rs, oben, R)
        if not b.befehle:
            return [], oben
        befehle = self.schnell_hinunter(b.befehle, rs, steht, lambda h: bahnen.cl_flach(h, r + .6, rs.res), w)
        stange.weg(grad, self.stempel(befehle, w, rs) + oben, rs)
        return befehle, oben

    def absaetze(self):
        """faces that look along the bar, its ends and every step between two thicknesses -> [(x, +1 towards the free end or -1)]. No turn sees them from above"""
        if getattr(self, '_absaetze', None) is None:
            n = np.cross(self.tri[:, 1] - self.tri[:, 0], self.tri[:, 2] - self.tri[:, 0])
            lang = np.linalg.norm(n, axis=1)
            q = np.abs(n[:, 0]) > .9995 * np.maximum(lang, 1e-12)
            je = {}
            for x, f, s in zip(self.tri[q].mean(axis=1)[:, 0], lang[q] / 2, np.sign(n[q, 0])):
                a = je.setdefault((round(float(x), 2), int(s)), [0.0, 0.0])
                a[0] += float(f)
                a[1] += float(f * x)
            self._absaetze = sorted(((a[1] / a[0], s) for (_, s), a in je.items() if a[0] > 3), reverse=True)[:60]
        return self._absaetze

    def flanken(self, b, H, rs, oben, R, nur_fuss=False):
        """The bit's flank along those faces, exactly where they are and not to a cell: level by level, down to what stands in front of it, and once more just over that. So a step comes out square at its foot"""
        w, r, res = self.grob, self.grob['d'] / 2, rs.res
        S = kanten(np.maximum(np.where(np.isfinite(H), H, -UNTER), -UNTER), res)
        breit = lambda v, weit: ndimage.maximum_filter1d(v, 2 * int(math.ceil(weit / res)) + 1)
        steht = np.maximum(S, np.where(np.isfinite(R), R, -np.inf))          # (what collar and nose have beside them)
        neben = [(ndimage.maximum_filter(steht, size=2 * int(math.ceil((rh + LUECKE) / res)) + 1), ab - .3) for rh, ab in halter(w)[1:3]] if self.tiefer(w) else []
        for xs, s in self.absaetze():
            xm = xs + s * r
            if not self.x_backen + NASE <= xm <= r + 1.2:
                continue
            davor = np.full(rs.ny, -UNTER)          # (how low the bit may go there, by what stands before the face)
            for c in np.nonzero(((rs.xs - xs) * s > .3 * res) & ((rs.xs - xs) * s < 2 * r + .6 * res))[0]:
                q = (r + .6 * res) ** 2 - (rs.xs[c] - xm) ** 2
                if q > 0:
                    davor = np.maximum(davor, breit(S[:, c], math.sqrt(q)))
            c = int(np.argmin(np.abs(rs.xs - (xs - s * .8 * res))))
            da = np.maximum(np.where(S[:, c] > -UNTER, S[:, c], -99.0), np.where(np.isfinite(R[:, c]) & (R[:, c] > S[:, c] + .45), R[:, c], -99.0) if self.tiefer(w) else -99.0)          # (a high wall with what another side has left standing beyond the part: the shank would rub on it)
            wand = breit(da, r + .5)
            fuss = float(davor.max())
            stufen = [] if nur_fuss else [z for z in (oben - w['ap'] * k for k in range(1, int((oben + UNTER) / w['ap']) + 1))] + [-UNTER]
            for z in sorted({round(v, 4) for v in [*stufen, *([fuss] if fuss > -UNTER else [])]}, reverse=True):
                m = (davor <= z + 1e-4) & (wand > z + .45)          # (lower than that it is no step to the checker, and the next level down takes it along)
                for q, ab in neben:
                    m &= q[:, int(np.argmin(np.abs(rs.xs - xm - s * .25)))] - z < ab
                if not m.any():
                    continue
                weg = .25 if self.tiefer(w) and float(wand[m].max()) - z > w['l'] - .6 else 0.0          # (the wall is higher than the edge is long: the shank keeps off it)
                i = np.nonzero(m)[0]
                for q in np.split(i, np.nonzero(np.diff(i) > 1)[0] + 1):
                    if len(q) * res < .5:
                        continue
                    unten, hinauf = int(q[0]), int(q[-1])
                    frei = [k < 0 or k >= rs.ny or davor[k] <= z + 1e-4 for k in (unten - 1, hinauf + 1)]
                    ab = [hinauf, unten] if s > 0 else [unten, hinauf]          # (with the part on its right: climb milling)
                    if not frei[1 if ab[0] == hinauf else 0] and frei[0 if ab[0] == hinauf else 1]:          # (but it starts in the open, not down beside what stands there)
                        ab = ab[::-1]
                    b.anfahren(xm + s * weg, float(rs.ys[ab[0]]), z - oben)
                    b.linie([(xm + s * weg, float(rs.ys[ab[1]]), z - oben)])
        b.hoch()

    def fuesse(self, grad, stange):
        """between the four sides: only the foot of every step, so that it is round and not square"""
        w, r = self.grob, self.grob['d'] / 2
        rs = self.raster(.125 if self.voll else .25, w)
        H, R = self.feld(grad, rs), stange.oben(grad, rs)
        oben = float(R[np.isfinite(R)].max())
        steht = np.where(np.isfinite(R), R - oben, LUFT)
        b = bahnen.Bahn(w, rs, steht.copy())
        self.flanken(b, H, rs, oben, R, nur_fuss=True)
        if not b.befehle:
            return [], oben
        befehle = self.schnell_hinunter(b.befehle, rs, steht, lambda h: bahnen.cl_flach(h, r + .6, rs.res), w)
        stange.weg(grad, self.stempel(befehle, w, rs) + oben, rs)
        return befehle, oben

    def schnell_hinunter(self, befehle, rs, steht, spitze, w):
        """Through air it goes down in a rapid, to half a millimeter over what stands there: the bar before this turn, less every level that is finished. (vibemill plunges from the top each time, which was half of the time on a 77-hour job)"""
        steht, r, res = steht.copy(), w['d'] / 2, rs.res
        out, pos, ebene, mitte, H = [], [None] * 3, None, [], spitze(steht)
        # (a run's level is the lowest it gets before it is lifted again: into metal it goes down a ramp, the plunge itself ends above. Earlier, no level counted as finished there, and it crept down through air each time)
        tief, unten = [0.0] * len(befehle), math.inf
        for n in range(len(befehle) - 1, -1, -1):
            cmd, p = befehle[n]
            unten = math.inf if cmd == 'G0' else min(unten, p.get('Z', math.inf))
            tief[n] = unten
        for (cmd, p), lauf in zip(befehle, tief):
            neu = [p.get(k, v) for k, v in zip('XYZ', pos)]
            if cmd == 'G1' and 'X' not in p and 'Y' not in p and None not in pos and neu[2] < pos[2] - .8 and pos[2] >= bahnen.EILGANG_Z - 1e-6:
                if mitte and w.get('typ') != 'kugel' and lauf < ebene - 1e-6:          # (a level is done: all it has run over is down to it)
                    m = np.ones((rs.ny, rs.nx), bool)
                    q = np.concatenate(mitte)
                    m[np.clip(np.floor((q[:, 1] - rs.gy0) / res).astype(int), 0, rs.ny - 1), np.clip(np.floor((q[:, 0] - rs.gx0) / res).astype(int), 0, rs.nx - 1)] = False
                    weg = ndimage.distance_transform_edt(m) * res <= r - res
                    steht[weg] = np.minimum(steht[weg], ebene)
                    mitte, H = [], spitze(steht)
                i, j = rs.zelle(pos[0], pos[1])
                h = max(float(H[max(j - 1, 0):j + 2, max(i - 1, 0):i + 2].max()), neu[2]) + .5
                if h < pos[2] - .5:
                    out.append(('G0', {'Z': round(h, 4)}))
                ebene = lauf
            elif cmd == 'G1' and None not in pos and ebene is not None and max(abs(pos[2] - ebene), abs(neu[2] - ebene)) < 1e-6:
                n = max(1, int(math.ceil(math.dist(pos[:2], neu[:2]) / (res * .7))))
                mitte.append(np.array(pos[:2]) + (np.array(neu[:2]) - np.array(pos[:2])) * np.linspace(0, 1, n + 1)[:, None])
            out.append((cmd, p))
            pos = neu
        return out

    def stempel(self, befehle, w, rs):
        """the lowest the bit has been over each cell (+inf: never)"""
        r, res = w['d'] / 2, rs.res
        ball, tiefste = w.get('typ') == 'kugel', np.full((rs.ny, rs.nx), np.inf)
        pos, P = [None, None, None], []
        for cmd, p in befehle:
            neu = [p.get(k, v) for k, v in zip('XYZ', pos)]
            if cmd == 'G1' and None not in pos:
                n = max(1, int(math.ceil(math.dist(pos, neu) / (res * .7))))
                t = np.linspace(0, 1, n + 1)[:, None]
                P.append(np.array(pos) + (np.array(neu) - np.array(pos)) * t)
            pos = neu
        if not P:
            return tiefste
        P = np.concatenate(P)
        i, j = (np.clip(np.floor((P[:, k] - o) / res).astype(int), 0, n - 1) for k, o, n in ((0, rs.gx0, rs.nx), (1, rs.gy0, rs.ny)))
        spitze = np.full((rs.ny, rs.nx), np.inf)
        np.minimum.at(spitze, (j, i), P[:, 2])
        neg = np.where(np.isfinite(spitze), -spitze, LUFT)
        aus = -(KU.cl(neg, r, res)[0] if ball else bahnen.cl_flach(neg, r, res))
        return np.where(aus < 1e5, aus, np.inf)

    def schlichte(self, grad, halb, stange):
        """rows of the ball along the bar, over everything of the part that looks up in this turn (not over the neck: that gets sawn off)"""
        w, r, ae = self.fein, self.fein['d'] / 2, self.ae
        rs = self.raster(.125 if self.voll else .25 if self.gruppe in ('holz', 'kunststoff') else .175, w)
        res = rs.res
        H = self.feld(grad, rs)
        X, Y = np.meshgrid(rs.xs, rs.ys)
        da = np.isfinite(H)
        roh = np.where(da, H, -99.0)
        wand = ndimage.maximum_filter(roh, 3) - ndimage.minimum_filter(roh, 3) > KU.SPRUNG * res
        stufe = roh - ndimage.minimum_filter(np.where(wand, roh, np.inf), 3)          # (where the drop is no sheer one, its first cell hardly lies below the last one on top: that one is the edge then. On a rounding that gets steeper and steeper no cell is one)
        wand |= (stufe > res) & (stufe < KU.SPRUNG * res) & (ndimage.maximum_filter(roh, 3) - roh < .35 * stufe)
        K, k = KU.cl(np.where(da, kanten(roh, res, nur_grat=True), LUFT), r, res, wand)
        d, a, b = (np.array(q) for q in zip(*KU.stellen(r, res)))
        J, I = np.indices(K.shape)
        J, I = np.clip(J + a[k], 0, rs.ny - 1), np.clip(I + b[k], 0, rs.nx - 1)
        nah = ndimage.distance_transform_edt(~da, return_distances=False, return_indices=True)
        gy, gx = np.gradient(H[tuple(nah)], res)
        gxd, gyd = np.abs(gx[J, I]), np.abs(gy[J, I])
        # which way it looks there, seen along the bar; an end face looks along the bar, there the place counts
        quer = np.degrees(np.arctan(gyd))
        stirn = gxd / np.sqrt(1 + gyd * gyd) > 2.5
        phi = np.where(stirn, np.abs(np.degrees(np.arctan2(Y[J, I], np.where(da[J, I], H[J, I], 0.0)))), quer)
        g = np.hypot(gxd, gyd)
        wo = da[J, I] & (X[J, I] > self.x_teil - .3) & (phi <= halb + UEBER) & (d[k] <= r * g / np.sqrt(1 + g * g) + 1.5 * res + .05)
        darf = (X >= self.x_backen + NASE) & (X <= r + 1.2) & (K > self.unterstes(w) + .1)
        R = stange.oben(grad, rs)
        steht = np.where(np.isfinite(R), R, LUFT)
        for rh, ab in halter(w):          # (shank, collar and nose above what still stands)
            q = ndimage.maximum_filter(steht, size=2 * int(math.ceil((rh + LUECKE) / res)) + 1) if rh > 3 else bahnen.cl_flach(steht, rh, res)
            darf &= q - K < ab - .3
        zu = wo & ~darf
        self.zu += float(zu.sum()) * res * res
        self.ganz += float(wo.sum()) * res * res
        wo &= darf
        if not wo.any():
            return [], 0.0
        # small gaps in a row: straight over, following the part
        wo = ndimage.binary_closing(wo, np.ones((1, 2 * int(1.5 / res) + 1))) & darf | wo
        oben = float(R[np.isfinite(R)].max())
        M, _ = KU.cl(steht, r, res)
        ueber = np.where(wo, np.minimum(M, 99.0) - K, 0.0)
        mittel = GLATT[self.gruppe][-2]
        # what the last pass may take with its own rows, and the ones before it with theirs (coarse rows would else need more passes than fine ones). The first row in a slot no other bit has been in cuts on its whole width: no deeper than that allows
        letzter, dick = (min(KU.tief(w, a), 1.3 * w['ap']) for a in (ae, mittel))
        ueber = ndimage.grey_opening(ueber, size=(3, 3)) - .7 * stange.c          # (the cubes stand a little too high)
        bahn_ = bahnen.Bahn(w, rs, np.where(np.isfinite(R), R - oben, LUFT))
        for zug in range(max(0, int(math.ceil((float(ueber.max()) - 1.1 * letzter) / dick))) - 1, -1, -1):
            auf = letzter + zug * dick
            self.reihen(bahn_, np.minimum(K + auf, np.maximum(K, M + .2)) - oben, wo & ndimage.binary_dilation(ueber > auf, iterations=max(1, int(.6 / res))), darf, rs, 2 * mittel)
        self.reihen(bahn_, K - oben, wo, darf, rs, ae)
        bahn_.hoch()
        befehle = self.schnell_hinunter(bahn_.befehle, rs, M - oben, lambda h: ndimage.maximum_filter(h, size=2 * int(math.ceil(.7 / res)) + 1), w)          # (and nowhere nearer than seven tenths beside what stands)
        stange.weg(grad, self.stempel(befehle, w, rs) + oben, rs)
        return befehle, oben

    def reihen(self, b, K, wo, darf, rs, ae):
        """rows along the bar, there and back; from one to the next over the part when it lies close by"""
        res, n = rs.res, max(1, int(round(ae / rs.res)))
        vor = True
        for j in range(int(np.argmax(wo.any(axis=1))), rs.ny, n):
            zeile = wo[j]
            if not zeile.any():
                continue
            i = np.nonzero(zeile)[0]
            l = np.split(i, np.nonzero(np.diff(i) > 1)[0] + 1)
            l = [q for q in l if len(q) * res > .4]
            for q in (l if vor else [q[::-1] for q in l[::-1]]):
                p = bahnen._vereinfachen(np.column_stack([rs.xs[q], np.full(len(q), rs.ys[j]), K[j, q]]))
                weg = None
                if b.pos is not None and None not in b.pos and b.pos[2] < bahnen.EILGANG_Z and math.dist(b.pos[:2], p[0, :2]) <= 3 * ae + 2 * res:
                    weg = bahnen._verbinder(b.pos, tuple(p[0]), K, rs, darf)
                if weg is None:
                    b.anfahren(*p[0])
                else:
                    b.linie(weg)
                b.linie([tuple(v) for v in p[1:]])
            vor = not vor

    # ---- every pass played through as the checker will do it, and mended before it sees it
    def zuege(self, befehle):
        """the moves of one turn as they will stand in the file (rounded, nothing goes down before the first place is reached) -> (from, to, rapid, feed, which command)"""
        V, N, E, F, I, pos, f, erst = [], [], [], [], [], [None, None, round(self.z_dreh, 3)], 0.0, True
        for n, (cmd, p) in enumerate(befehle):
            q = dict(p)
            if erst:
                q.pop('Z', None)
                erst = not ('X' in q and 'Y' in q)
            f = p.get('F') or f
            neu = [round(float(q[k]), 3) if k in q else pos[i] for i, k in enumerate('XYZ')]
            if None not in pos and neu != pos:
                V.append(pos), N.append(neu), E.append(cmd == 'G0'), F.append(f if cmd == 'G1' else 0.0), I.append(n)
            pos = neu
        return np.array(V, float).reshape(-1, 3), np.array(N, float).reshape(-1, 3), np.array(E, bool), np.array(F, float), np.array(I, int)

    def nachbessern(self, w, grad, befehle, null, probe, res):
        """Whatever the checker would refuse is changed here. Where the bit would take too much, the same way comes before it higher up, as often as it needs; where it would go too deep, the way is lifted; a rapid through material becomes a slow
        move; and a run that still does not work out is left out, what stands there stays. (A figure was once planned to the end and refused in one narrow place. Rules for every shape there is cannot be written; playing it through can be done)"""
        w, darf = dict(w, z_dreh=self.z_dreh), grenzen(self.gruppe, w.get('typ') == 'kugel', self.voll)
        B = [(c, dict(p, Z=p['Z'] + null) if 'Z' in p else dict(p)) for c, p in befehle]
        for runde in range(16):
            von, nach, eil, f, wo = self.zuege(B)
            if not len(wo):
                return B
            zu_tief = np.zeros(len(wo))
            im_teil(self, w, grad, von, nach, res, zu_tief)
            if (zu_tief > .75 * darf['tief']).any() and runde < 6:          # (both ends of such a move go up by what is too much. Every place gets its own height written down: none may inherit the lifted one)
                mehr = np.where(zu_tief > .75 * darf['tief'], zu_tief - .5 * darf['tief'], 0)
                heben = np.maximum(mehr, np.append(mehr[1:], 0))
                for k, n in enumerate(wo):
                    if B[n][0] == 'G1' or heben[k]:
                        B[n] = (B[n][0], dict(B[n][1], X=nach[k, 0], Y=nach[k, 1], Z=nach[k, 2] + heben[k]))
                self.gebessert['tief'] += int((mehr > 0).sum())
                continue
            je = {k: np.zeros(len(wo)) for k in ('last', 'eil', 'halter', 'dick')}
            nachfahren(self, w, grad, von, nach, eil, probe, f, je)
            viel, schnell, stoesst = ~eil & (je['last'] > .88 * darf['last']), eil & (je['eil'] > .8 * darf['eil']), je['halter'] > 0
            raus = stoesst | (nach[:, 2] < self.unterstes(w) + .01) | (nach[:, 0] < self.x_backen + NASE) & ~eil | (zu_tief > .95 * darf['tief']) | (viel if runde > 9 else viel & (je['dick'] < .04)) | (schnell if runde > 9 else False)
            if raus.any():
                self.gebessert['raus'] += 1
                B = self.ohne(B, wo[np.nonzero(raus)[0]])
            elif schnell.any():
                self.gebessert['eil'] += int(schnell.sum())
                for k in np.nonzero(schnell)[0][::-1]:
                    q = [('G1', dict(Z=nach[k, 2], F=w['fz']))]
                    if math.dist(von[k, :2], nach[k, :2]) > 1e-6:
                        q = [('G0', dict(Z=self.z_dreh)), ('G0', dict(X=nach[k, 0], Y=nach[k, 1])), *q]
                    B[wo[k]:wo[k] + 1] = q
            elif viel.any():
                l = np.nonzero(viel)[0]
                for g in np.split(l, np.nonzero(np.diff(l) > 3)[0] + 1)[::-1]:          # (from the end: the places before stay where they are)
                    a = int(g[0])
                    e = a
                    while e < g[-1] and not eil[e + 1]:
                        e += 1
                    self.gebessert['last'] += 1
                    B[wo[a]:wo[a]] = self.davor(w, von[a], nach[a:e + 1], f[a:e + 1], float(je['dick'][a:e + 1].max()), max(2, math.ceil(float(je['last'][a:e + 1].max()) / (.66 * darf['last']))))
            else:
                je['weg']()
                return B
        # (after so many rounds: out with all that is left. That cannot fail, for what is not milled takes nothing)
        while True:
            von, nach, eil, f, wo = self.zuege(B)
            je = {k: np.zeros(len(wo)) for k in ('last', 'eil', 'halter', 'dick')}
            if not len(wo):
                return B
            nachfahren(self, w, grad, von, nach, eil, probe, f, je)
            raus = ~eil & (je['last'] > .95 * darf['last']) | eil & (je['eil'] > .95 * darf['eil']) | (je['halter'] > 0)
            if not raus.any():
                je['weg']()
                return B
            self.gebessert['raus'] += 1
            n = len(B)
            B = self.ohne(B, wo[np.nonzero(raus)[0]])
            if len(B) == n:
                return B

    def davor(self, w, start, punkte, tempo, dick, stufen):
        """the same way, higher up and lower each time, there and back, and to where it began"""
        hin = [tuple(start), *(tuple(p) for p in punkte)]
        f = [0.0, *(min(t or w['f'], w['f']) for t in tempo)]
        out, pos, vor = [], hin[0], True

        def geh(p, schnell):
            nonlocal pos
            runter, weit = pos[2] - p[2], math.dist(pos[:2], p[:2])
            t = w['fz'] if weit < 1e-6 else min(schnell, max(w['fz'], round(w['fz'] * math.hypot(runter, weit) / runter))) if runter > weit else schnell
            out.append(('G1', dict(X=p[0], Y=p[1], Z=p[2], F=float(t))))
            pos = p
        hoehen = [dick * k / stufen for k in range(stufen - 1, 0, -1)]
        pos = (pos[0], pos[1], pos[2] + hoehen[0])
        out.append(('G0', dict(Z=pos[2])))
        for h in hoehen:
            weg = [(x, y, z + h) for x, y, z in (hin if vor else hin[::-1])]
            schnell = f[1:] if vor else f[:0:-1]
            geh(weg[0], w['fz'])
            for p, t in zip(weg[1:], schnell):
                geh(p, t)
            vor = not vor
        if not vor:          # (it stands at the far end: back over what is cleared)
            for (x, y, z), t in zip(hin[-2::-1], f[:0:-1]):
                geh((x, y, z + hoehen[-1]), t)
        geh(hin[0], w['fz'])
        return out

    def ohne(self, B, stellen):
        """without the runs these commands are in: from where it has gone to in a rapid to where it is lifted again"""
        weg, quer = np.zeros(len(B), bool), [c == 'G0' and ('X' in p or 'Y' in p) for c, p in B]
        for n in stellen:
            if weg[n]:
                continue
            a = n
            while a > 0 and not quer[a] and not quer[a - 1]:          # (is it the way over itself, that goes too)
                a -= 1
            e = n + 1
            while e < len(B) and not quer[e]:
                e += 1
            hoch = e - 1 if e - 1 > n and B[e - 1][0] == 'G0' else e          # (the lift before the next traverse stays)
            weg[a:hoch] = True
        return [b for b, w_ in zip(B, weg) if not w_]

    def rechne(self):
        """-> [(bit, step, title, [(turn, commands, height of their Z0)])]"""
        self.ae = float(self.plan.get('glatt') or GLATT[self.gruppe][-2])
        self.lagen = int(self.plan.get('lagen') or 12)
        self.zu = self.ganz = 0.0
        self.gebessert = dict(last=0, tief=0, eil=0, raus=0)
        stange = self.holz = Stange(min(self.x_backen, self.x_hals - 3), self.dick, self.dick, self.rund, (.4 if self.voll else .6) if self.gruppe in ('holz', 'kunststoff') else .25)
        self.ganz_voll = int(stange.v.sum())
        grob, fein = [], []
        for n, a in enumerate(GROB):
            C.melde('Schruppt rundum, Seite %d von 4' % (n + 1), .05 + .2 * n / 4)
            for was in (self.schruppe, self.waende):
                q, z = was(a, stange)
                if q:
                    grob.append((a, q, z))
        weit = 360.0 / self.lagen
        for n in range(self.lagen):
            if n * weit not in GROB and any(self.x_teil + .5 < x < -VORN - .5 for x, _ in self.absaetze()):
                q, z = self.fuesse(n * weit, stange)
                if q:
                    grob.append((n * weit, q, z))
        eng, dick = [], self.grob
        if self.schmal:
            C.melde('Räumt enge Stellen', .25)
            wo = [(a, self.nur_schmal(a)) for a in GROB]
            self.grob = self.schmal          # (the same two steps once more with the thin bit; the bar knows what still stands)
            for a, m in wo:
                for q, z in (self.schruppe(a, stange), self.waende(a, stange, m)) if m else ():
                    if q:
                        eng.append((a, q, z))
            self.grob = dick
        for n in range(self.lagen):
            C.melde('Glättet rundum, %d von %d' % (n + 1, self.lagen), .26 + .19 * n / self.lagen)
            q, z = self.schlichte(n * weit, weit / 2, stange)
            if q:
                fein.append((n * weit, q, z))
        if not grob or not fein:
            raise PlanFehler('Bei diesem Teil gibt es rundum nichts zu fräsen.')
        if self.zu > .01 * self.ganz:
            self.funde.append(fund('hinweis', 'An %d %% der Fläche kommt der Kugelfräser nicht heran. Dort bleibt es rau.' % max(1, round(100 * self.zu / self.ganz)), kenn='nicht_hin'))
        probe, res = pruefraster(self)
        for w, l in ((self.grob, grob), (self.schmal, eng), (self.fein, fein)):
            for n, (a, q, z) in enumerate(l):
                C.melde('Spielt jeden Gang nach', .45 + .27 * (n + (l is not grob) * len(grob) + (l is fein) * len(eng)) / (len(grob) + len(eng) + len(fein)))
                l[n] = (a, self.nachbessern(w, a, q, z, probe, res), 0.0)
            l[:] = [q for q in l if any(c == 'G1' for c, _ in q[1])]
        return [(self.grob, 'schruppen', 'Rundum schruppen, von vier Seiten', grob), *([(self.schmal, 'ecken', 'Rundum enge Stellen, mit %s mm' % komma(self.schmal['d'], 1), eng)] if eng else []), (self.fein, 'schlichten', 'Rundum glatt, %d Drehungen' % len(fein), fein)]


# ---------------------------------------------------------------- the files
def zahl(v):
    s = ('%.3f' % v).rstrip('0').rstrip('.')
    return '0' if s in ('-0', '') else s


def programm(r, kopf, w, t, titel, lagen):
    """one file with one bit. (The order of words that has run on this mill: M5, forget the bit, T M6, up, spindle, turn, and only then down)"""
    asc = lambda s: s.translate(str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss', '×': 'x', '°': ' Grad', '–': '-', 'Ø': 'D', '(': '[', ')': ']'})).encode('ascii', 'replace').decode()
    z = ['(%s)' % asc(k) for k in kopf] + ['G21', 'G90', 'G94', 'G17', 'G54', '', '(=== %s - T%d %s ===)' % (asc(titel), t, asc(w['name'])), 'M5', 'M493.2 T-1', 'T%d M6' % t, 'G4 P3', 'G0 Z%s' % zahl(r.z_dreh), 'M3 S%d' % w['n'], 'G4 P3']
    for grad, befehle, null in lagen:
        z += ['(Lage A%s)' % zahl(grad), 'G0 Z%s' % zahl(r.z_dreh), 'G0 A%s' % zahl(grad)]
        f, erst, da = None, True, [None] * 3
        for cmd, p in befehle:
            q = dict(p)
            if 'Z' in q:
                q['Z'] = q['Z'] + null
            if erst:          # (over the bar to the first place, before anything goes down)
                q.pop('Z', None)
                erst = not ('X' in q and 'Y' in q)
            if not any(k in q for k in 'XYZ'):
                continue
            neu, tempo = [zahl(q[k]) if k in q else da[i] for i, k in enumerate('XYZ')], p.get('F')
            if cmd == 'G1' and None not in da:
                if neu == da:          # (rounded to a thousandth it is no way at all)
                    continue
                if neu[:2] == da[:2] and float(neu[2]) < float(da[2]) and tempo:          # (or one straight down, however slanted it was meant)
                    tempo = min(tempo, w['fz'])
            da = neu
            zeile = cmd + ''.join(' %s%s' % (k, zahl(q[k])) for k in 'XYZ' if k in q)
            if cmd == 'G1' and tempo and tempo != f:
                f = tempo
                zeile += ' F%s' % zahl(f)
            z.append(zeile)
        z.append('G0 Z%s' % zahl(r.z_dreh))
    return '\n'.join(z + ['', '(=== Ende ===)', 'M5', 'G0 Z%s' % zahl(r.z_dreh), 'G0 A0', 'M30']) + '\n'


def dateien(r, schritte, aus):
    for f in aus.glob('*.nc'):
        f.unlink()
    out, nummer = [], {}
    kopf = ['%s - rundum auf der 4. Achse' % (r.plan.get('name') or 'Teil'), 'geplant in vibeFab - nicht von Hand aendern', '%s %s x %s x %s mm, X0 = freies Ende, Y0/Z0 = Drehachse' % ('Rundstange' if r.rund else 'Stange', zahl(r.b), zahl(r.h), zahl(float(r.plan['kantel']['l']))),          # (cam_lauf reads it for the pictures)
            'Backen-Vorderkante %s mm ab freiem Ende; A0 = O oben' % zahl(round(-r.x_backen, 1))]          # (vibemill draws the jaws there and says the number: without this line it guesses)
    for w, art, titel, lagen in schritte:
        t = nummer.setdefault(w['id'], len(nummer) + 1)
        # a long file is cut where the bar turns
        lang = [sum(_weg(q) for q in [l[1]]) for l in lagen]
        je, stapel, summe = [], [], 0.0
        for l, m in zip(lagen, lang):
            if stapel and summe + m / (.6 * w['f']) > DATEI_MIN:
                je.append(stapel)
                stapel, summe = [], 0.0
            stapel.append(l)
            summe += m / (.6 * w['f'])
        je.append(stapel)
        for n, q in enumerate(je):
            name = '%02d_rundum_%s%s.nc' % (len(out) + 1, art, '_%d' % (n + 1) if len(je) > 1 else '')
            ti = titel + (' (%d von %d)' % (n + 1, len(je)) if len(je) > 1 else '')
            C.schreib(aus / name, programm(r, [*kopf, ti], w, t, ti, q))
            out.append(dict(datei=name, titel=ti, art=art, w=w, werkzeug=w['id'], T=t, info=bahn.lesen(aus / name), lagen=[l[0] for l in q]))
    return out, nummer


def _weg(befehle):
    pos, s = None, 0.0
    for cmd, p in befehle:
        neu = tuple(p.get(k, (pos or (0, 0, 0))[i]) for i, k in enumerate('XYZ'))
        s += math.dist(pos, neu) if cmd == 'G1' and pos else 0.0
        pos = neu
    return s


# ---------------------------------------------------------------- the checker: reads the finished files, the part and the bits, and takes nothing from the paths above
def lies(pfad, w):
    """every move -> arrays (a, eil, von, nach, zeile), and what is wrong with the words themselves"""
    pos, a, modal, f, spindel, m5 = [None] * 3, None, None, None, False, True
    A, E, V, N, Z, T, L, lage, fehler = [], [], [], [], [], [], [], 0, []
    for nr, roh in enumerate(Path(pfad).read_text(encoding='ascii').splitlines(), 1):
        z = re.sub(r'\(.*?\)', '', roh).strip()
        if not z:
            continue
        if 'M6' in z.split():
            if not re.fullmatch(r'T\d+ M6', z) or not m5:
                fehler.append((nr, 'Werkzeugwechsel nicht als „T M6“ nach M5'))
            spindel = m5 = False
            continue
        if z.startswith('M3 '):
            spindel, m5 = True, False
            if int(re.search(r'S(\d+)', z)[1]) != int(w['n']):
                fehler.append((nr, 'Drehzahl'))
            continue
        if z == 'M5':
            spindel, m5 = False, True
            continue
        q = dict(re.findall(r'([GXYZAF])(-?\d+(?:\.\d+)?)', z))
        if q.get('G') in ('0', '1'):
            modal = 'G' + q['G']
        elif 'G' in q or not any(k in q for k in 'XYZA'):
            continue
        if 'A' in q:
            if modal != 'G0' or any(k in q for k in 'XY') or pos[2] is None or pos[2] < w['z_dreh'] - .01:
                fehler.append((nr, 'dreht nicht im Eilgang auf sicherer Höhe'))
            a, lage = float(q['A']), lage + 1
            continue
        if 'F' in q:
            f = float(q['F'])
            if modal == 'G0':
                fehler.append((nr, 'F auf einem Eilgang'))
        neu = [float(q[k]) if k in q else pos[i] for i, k in enumerate('XYZ')]
        if modal == 'G1':
            if not spindel or f is None:
                fehler.append((nr, 'fräst ohne Spindel oder Vorschub'))
            if None not in pos and f > (w['fz'] if neu[:2] == pos[:2] and neu[2] < pos[2] - 1e-6 else max(w['f'], (w.get('schael') or {}).get('f', 0))) + 1e-6:
                fehler.append((nr, 'zu schnell'))
        if None not in pos and None not in neu and neu != pos:
            if a is None:
                fehler.append((nr, 'fährt, bevor die Lage steht'))
            A.append(a or 0.0), E.append(modal == 'G0'), V.append(pos), N.append(neu), Z.append(nr), T.append(f or 0.0), L.append(lage)
        pos = neu
    return dict(a=np.array(A), eil=np.array(E, bool), von=np.array(V, float).reshape(-1, 3), nach=np.array(N, float).reshape(-1, 3), zeile=np.array(Z, int), f=np.array(T, float), lage=np.array(L, int)), fehler


def grenzen(gruppe, ball, voll):
    """what the checker lets pass (load: 1 = a full slot as deep as the catalogue allows; the cubes make it out by up to a half, under the ball in metal by two. tief: a sharp edge between two cells of the grid loses up to eight hundredths;
    the quick look is reckoned coarsely, nothing of it goes to the mill)"""
    fein = gruppe in ('alu', 'messing')
    return dict(eil=.35 if fein else .6, halter=0.0, last=4.5 if ball and fein else 2.4, tief=.1 if voll else .25)


def pruefraster(r):
    fein = r.gruppe in ('alu', 'messing')
    return Stange(min(r.x_backen, r.x_hals - 3), r.dick, r.dick, r.rund, .25 if fein else .5), .12 if r.voll else .16 if fein else .2


def pruefe(r, liste, aus):
    """-> (faults [(file, line, what)], figures, where most is left). The part once more from its triangles, on a grid of its own (laid beside the one of the paths), the bar once more in cubes, and every move after the other"""
    t0, faults, werte = time.time(), [], dict(tief=0.0, eil=0.0, halter=0.0, last=0.0)
    stange, res = pruefraster(r)
    for d in liste:
        w = dict(d['w'], z_dreh=r.z_dreh)
        m, worte = lies(aus / d['datei'], w)
        faults += [(d['datei'], nr, was) for nr, was in worte]
        darf = grenzen(r.gruppe, w.get('typ') == 'kugel', r.voll)
        g1 = ~m['eil']
        if len(m['nach']) and m['nach'][:, 2].min() < r.unterstes(w):          # (the bar's corner may stand anywhere under it)
            faults.append((d['datei'], int(m['zeile'][np.argmin(m['nach'][:, 2])]), 'die Platte unter der Spindel käme auf die Stange'))
        if len(m['nach']) and m['nach'][:, 2].max() > r.z_dreh + .01:
            faults.append((d['datei'], int(m['zeile'][np.argmax(m['nach'][:, 2])]), 'fährt höher als nötig'))
        if (m['nach'][g1, 0] < r.x_backen + NASE - .01).any():
            faults.append((d['datei'], int(m['zeile'][g1][np.argmin(m['nach'][g1, 0])]), 'zu nah ans Futter'))
        # (the turns in the order of the file; the same turn twice is looked at twice. The same pieces nachbessern() has played through: both say the same of the same place)
        wechsel = np.concatenate([[0], np.nonzero(np.diff(m['lage']))[0] + 1, [len(m['a'])]])
        for u, o in zip(wechsel[:-1], wechsel[1:]):
            if o <= u:
                continue
            C.melde('Prüft %s' % d['titel'], .72 + .2 * (liste.index(d) + u / len(m['a'])) / len(liste))
            grad, von, nach, eil, zeile = float(m['a'][u]), m['von'][u:o], m['nach'][u:o], m['eil'][u:o], m['zeile'][u:o]
            tief, wo = im_teil(r, w, grad, von, nach, res)
            werte['tief'] = max(werte['tief'], tief)
            if tief > darf['tief']:
                faults.append((d['datei'], int(zeile[wo]), 'schneidet %s mm zu tief ins Teil' % komma(tief, 2)))
            for was, (wert, nr) in nachfahren(r, w, grad, von, nach, eil, stange, m['f'][u:o]).items():
                werte[was] = max(werte[was], wert)
                if wert > darf[was]:
                    faults.append((d['datei'], int(zeile[nr]), dict(eil='Eilgang durch das Material', halter='Schaft oder Halter stößt an', last='nimmt %d-mal so viel, wie der Fräser darf' % round(wert))[was]))
    werte['rest'], ort = rest(r, stange)
    werte['sekunden'] = round(time.time() - t0, 1)
    return faults, werte, ort


def fuss(rad, ball, c):
    n = int(math.ceil(rad / c))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    e = np.hypot(yy, xx) * c
    m = e <= rad
    return yy[m], xx[m], (rad - np.sqrt(np.maximum(rad * rad - e[m] ** 2, 0))) if ball else np.zeros(int(m.sum())), m


def proben(von, nach, c):
    lang = np.linalg.norm(nach - von, axis=1)
    k = np.maximum(1, np.ceil(lang / c).astype(int))
    wer = np.repeat(np.arange(len(k)), k)
    s = (np.concatenate([np.arange(v) for v in k]) + 1) / np.repeat(k, k)
    return von[wer] + (nach - von)[wer] * s[:, None], wer


def im_teil(r, w, grad, von, nach, res, je=None):
    """how far the bit goes into the part at most, and in which move. je: filled with that for every move"""
    rad, ball = w['d'] / 2, w.get('typ') == 'kugel'
    x0, y0 = r.x_hals - 3 * rad - 1 - .37 * res, -(r.ecke + rad + 2) - .37 * res
    rs = bahnen.Raster(x0, y0, res, int(math.ceil((rad + 3 - x0) / res)), int(math.ceil(-2 * y0 / res)))
    merk = r.__dict__.setdefault('_tiefste', {})          # (the part in this turn, felt with this bit: the same for whoever asks)
    if (grad, w['id'], res, r.ecke) not in merk:
        H = r.feld(grad, rs)
        _, _, _, m = fuss(rad, ball, res)
        n = m.shape[0] // 2
        yy, xx = np.mgrid[-n:n + 1, -n:n + 1] * res
        form = np.where(m, rad - np.sqrt(np.maximum(rad * rad - np.minimum(np.hypot(yy, xx), rad) ** 2, 0)) if ball else 0.0, 0.0)
        merk[(grad, w['id'], res, r.ecke)] = ndimage.grey_dilation(np.where(np.isfinite(H), H, -1e6), footprint=m, structure=-form, mode='constant', cval=-1e6).astype(np.float32)
    tiefste = merk[(grad, w['id'], res, r.ecke)]
    P, wer = proben(von, nach, res * .8)
    u, v = (P[:, 0] - rs.xs[0]) / res, (P[:, 1] - rs.ys[0]) / res
    # (between the cells the height runs straight. Beside a wall, and where it is as steep as one, the lowest neighbour counts: the wall stands somewhere between them)
    genau = ndimage.map_coordinates(tiefste, [v, u], order=1, mode='nearest')
    hier = np.clip(np.round(v).astype(int), 0, rs.ny - 1), np.clip(np.round(u).astype(int), 0, rs.nx - 1)
    rand = ndimage.minimum_filter(tiefste, 3)[hier]
    tief = np.where(ndimage.maximum_filter(tiefste, 3)[hier] - rand > .4, rand, genau) - P[:, 2]
    tief[P[:, 0] < r.x_hals - rad] = 0
    if je is not None:
        np.maximum.at(je, wer, tief)
    b = int(np.argmax(tief))
    return float(tief[b]), int(wer[b])


def nachfahren(r, w, grad, von, nach, eil, stange, tempo, je=None):
    """one move after the other through what still stands: how deep a rapid runs in it, how much the bit takes at once, how far collar and nose reach into it -> {what: (most, in which move)}; the bar loses what is cut.
    je: {what: array} to be filled for every move (dick: how high it stands over the tip); the bar stays as it is then, je['weg']() takes it off"""
    c = stange.c * .8
    rad, ball = w['d'] / 2, w.get('typ') == 'kugel'
    x0, y0 = stange.x[0] - 1, -(r.ecke + rad + 2)
    rs = bahnen.Raster(x0, y0, c, int(math.ceil((rad + 3 - x0) / c)), int(math.ceil(-2 * y0 / c)))
    R = stange.oben(grad, rs)
    luft = stange._gedreht(grad)[2]          # (the cubes' own half height, which oben() adds)
    R = np.where(np.isfinite(R), R - luft, -1e6)
    boden = np.full(R.shape, np.inf)
    dj, di, form, _ = fuss(rad, ball, c)
    P, wer = proben(von, nach, c)
    j, i = np.round((P[:, 1] - rs.ys[0]) / c).astype(int), np.round((P[:, 0] - rs.xs[0]) / c).astype(int)
    hoch = (nach[:, 2] >= von[:, 2] - 1e-9) & (np.hypot(*(nach - von)[:, :2].T) < 1e-6)          # (straight up: nothing to hit)
    halt = [(np.stack(fuss(rh, False, c)[:2]), ab) for rh, ab in ((max(w['d'], SCHAFT) / 2 - 1.5 * c, w['l']), *halter(w)[1:3])]          # (the shank: a wall the bit itself has cut stands within a cell of it)
    voll = (KU.querschnitt(w) if ball else 2 * rad * w['ap']) * math.pi / 4 * 2 * rad / (c * c)          # (what stands under the whole bit in a full slot, in cells times height)
    out = dict(eil=(0.0, 0), halter=(0.0, 0), last=(0.0, 0))
    e, schnell = eil[wer], np.maximum(tempo[wer] / w['f'], 1.0)
    # pieces that belong together: the same kind of move, on one height or no longer than a row
    neu = np.nonzero(np.diff(e.astype(int)) | (np.abs(np.diff(P[:, 2])) > .3) | (np.diff(wer) > 0) & (schnell[1:] > 1))[0] + 1          # (deep and narrow every row by itself: the one before has cleared beside it)
    # (and none in which it comes back over its own way: in a narrow groove several passes lie one below the other within a few millimetres, and all of them together looked like one)
    d = (nach - von)[:, :2]
    weit = np.hypot(*d.T)
    knick = np.ones(len(d), bool)
    knick[1:] = (weit[1:] < 1e-6) | (weit[:-1] < 1e-6) | ((d[1:] * d[:-1]).sum(axis=1) < .1 * weit[1:] * weit[:-1])
    neu = np.concatenate([neu, np.nonzero((np.diff(wer) > 0) & knick[wer[1:]])[0] + 1])
    stuecke = np.unique(np.concatenate([[0], neu, [len(P)]]))
    stuecke = np.concatenate([*(np.arange(a, b, 120) for a, b in zip(stuecke[:-1], stuecke[1:])), [len(P)]]).astype(int)          # (each counted from its own beginning: the same way is cut up the same, whatever stands before it)
    for a, b in zip(stuecke[:-1], stuecke[1:]):
        J, I = np.clip(j[a:b, None] + dj, 0, rs.ny - 1), np.clip(i[a:b, None] + di, 0, rs.nx - 1)
        ueber = R[J, I] - form - P[a:b, 2][:, None]
        was = 'eil' if e[a] else 'last'
        steht = ueber.max(axis=1) if e[a] else np.maximum(ueber, 0).sum(axis=1) / voll * schnell[a:b]          # (twice as fast is twice as much)
        if je is not None:
            np.maximum.at(je[was], wer[a:b], np.where(hoch[wer[a:b]], 0, steht))
            np.maximum.at(je['dick'], wer[a:b], ueber.max(axis=1))
        k = int(np.argmax(np.where(hoch[wer[a:b]], -9, steht)))
        if steht[k] > out[was][0] and not hoch[wer[a + k]]:
            out[was] = (float(steht[k]), int(wer[a + k]))
        for (yy, xx), ab in halt:
            q = slice(a, b, 6)
            h = R[np.clip(j[q, None] + yy, 0, rs.ny - 1), np.clip(i[q, None] + xx, 0, rs.nx - 1)].max(axis=1) - P[q, 2] - ab
            if je is not None:
                np.maximum.at(je['halter'], wer[q], h)
            k = int(np.argmax(h))
            if h[k] > out['halter'][0]:
                out['halter'] = (float(h[k]), int(wer[a + 6 * k]))
        if not e[a]:
            unten = P[a:b, 2][:, None] + form
            np.minimum.at(R, (J, I), unten)
            np.minimum.at(boden, (J, I), unten)
    if je is None:
        stange.weg(grad, boden, rs)
    else:
        je['weg'] = lambda: stange.weg(grad, boden, rs)
    return out


def rest(r, stange):
    """the share of the part's skin over which more than a millimetre still stands (undercuts, or a turn that is missing) -> (share, the worst place)"""
    a, b, c = r.tri[:, 0], r.tri[:, 1], r.tri[:, 2]
    n = np.cross(b - a, c - a)
    fl = np.linalg.norm(n, axis=1) / 2
    gut = fl > 1e-6
    a, b, c, n, fl = a[gut], b[gut], c[gut], (n / np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None])[gut], fl[gut]
    zufall = np.random.default_rng(1)
    k = zufall.choice(len(fl), size=40000, p=fl / fl.sum())
    u, v = zufall.random((2, len(k)))
    u, v = np.where(u + v > 1, 1 - u, u), np.where(u + v > 1, 1 - v, v)
    P = a[k] + (b - a)[k] * u[:, None] + (c - a)[k] * v[:, None] + n[k] * 1.1
    P = P[P[:, 0] > r.x_teil + 1.5]          # (at the neck it is meant to stand)
    i = [np.floor((P[:, q] - o) / stange.c).astype(int) for q, o in ((1, stange.y[0] - stange.c / 2), (2, stange.z[0] - stange.c / 2), (0, stange.x[0] - stange.c / 2))]
    drin = np.all([(w >= 0) & (w < m) for w, m in zip(i, stange.v.shape)], axis=0)
    da = np.zeros(len(P), bool)
    da[drin] = stange.v[i[0][drin], i[1][drin], i[2][drin]]
    return float(da.mean()), P[da].mean(0).tolist() if da.any() else None


# ---------------------------------------------------------------- the sheet and the drawing
def zeichnung(r, aus):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from matplotlib.patches import Circle, Rectangle
    L = float(r.plan['kantel']['l'])
    # (made for a phone, 360 points wide: the bar from the side, and below it from its free end)
    fig = plt.figure(figsize=(7.2, 6.2))
    ax, ay = fig.add_axes([.02, .47, .96, .5]), fig.add_axes([.02, .01, .46, .45])
    gross, em = 15.5, L / 100 + .3          # (em: about what a point of the lettering takes in millimetres)
    X, Y = np.meshgrid(np.linspace(r.x_hals, .5, 500), np.linspace(-r.ecke, r.ecke, 260))
    rs = bahnen.Raster(r.x_hals, -r.ecke, (.5 - r.x_hals) / 500, 500, int(2 * r.ecke / ((.5 - r.x_hals) / 500)))
    H = r.feld(90, rs)
    H = np.where(np.isfinite(H), H, np.nan)
    gy, gx = np.gradient(H, rs.res)
    licht = (.55 + .45 * (.5 * -gx + .5 * gy + 1) / np.sqrt(gx ** 2 + gy ** 2 + 1))
    farbe, hell, rand = dict(holz=((.86, .60, .34), '#ecd9b8', '#8a6b3f'), alu=((.80, .83, .87), '#e8ebef', '#7b838d'), messing=((.90, .72, .30), '#f3e6bd', '#96772a'), kunststoff=((.88, .89, .90), '#f1f2f3', '#8a8f96'))[r.gruppe]
    ax.add_patch(Rectangle((-L, -r.h / 2), L, r.h, fc=hell, ec=rand, lw=1.2))
    bild = np.zeros((*H.shape, 4))
    bild[..., :3], bild[..., 3] = np.clip(np.nan_to_num(licht)[..., None] * np.array(farbe) * 1.08, 0, 1), np.isfinite(H) & np.isfinite(licht)
    ax.imshow(bild, extent=(rs.xs[0], rs.xs[-1], rs.ys[0], rs.ys[-1]), origin='lower', zorder=3)
    for u in (-r.h / 2 - 8 * em, r.h / 2):
        ax.add_patch(Rectangle((-L - 6 * em, u), 6 * em + (L + r.x_backen), 8 * em, fc='#6b7280', zorder=4))
    ax.axhline(0, color='#c0392b', lw=.8, ls='-.', zorder=5)
    mass = lambda x0, x1, y, t: (ax.annotate('', (x0, y), (x1, y), arrowprops=dict(arrowstyle='<->', color='#333', lw=1.4)), ax.text((x0 + x1) / 2, y - 1.5 * em, t, ha='center', va='top', fontsize=gross, bbox=dict(fc='white', ec='none', pad=1)))
    unten = -r.h / 2 - 11 * em
    mass(r.x_backen, 0, unten, 'ragt mindestens %s mm heraus' % komma(-r.x_backen, 0))
    ax.text(-L - 6 * em, r.h / 2 + 10 * em, 'Futter', fontsize=gross, color='#444')
    ax.text(0, r.h / 2 + 3 * em, 'freies Ende', ha='right', fontsize=gross, color='#444')
    ax.set_xlim(-L - 8 * em, 4 * em), ax.set_ylim(unten - 12 * em, r.h / 2 + 18 * em)
    ay.add_patch(Circle((0, 0), r.b / 2, fc=hell, ec=rand) if r.rund else Rectangle((-r.b / 2, -r.h / 2), r.b, r.h, fc=hell, ec=rand))
    p = np.concatenate([r.tri[:, k, 1:] for k in range(3)])
    from scipy.spatial import ConvexHull
    h = p[ConvexHull(p).vertices]
    ay.fill(h[:, 0], h[:, 1], fc=tuple(.82 * v for v in farbe), ec=rand)
    ay.text(0, .56 * r.b, 'O', ha='center', fontsize=gross + 2, fontweight='bold'), ay.text(.56 * r.b, 0, 'H', va='center', fontsize=gross + 2, fontweight='bold')
    ay.set_xlim(-.8 * r.b, .8 * r.b), ay.set_ylim(-.62 * r.b, .78 * r.b)
    fig.text(.5, .27, '\n'.join(['Stange, vom freien Ende:', ('Ø %s mm' % komma(r.b, 1) if r.rund else '%s × %s mm' % ((komma(r.b, 1),) * 2)) + ', nicht dicker', 'mindestens %s mm lang' % komma(L, 0), '', 'Schreib O (oben) und', 'H (hinten) darauf.']), fontsize=gross, va='center', linespacing=1.35)
    for a in (ax, ay):
        a.set_aspect('equal'), a.axis('off')
    fig.savefig(aus / 'aufspannen.png', dpi=130)
    plt.close(fig)


def ordner(r, liste, nummern, aus, faults, werte):
    """guide, sheets and what `vibemill bereit` asks for"""
    p, L = r.plan, float(r.plan['kantel']['l'])
    zeichnung(r, aus)
    form = 'Ø %s' % komma(r.b, 1) if r.rund else '%s × %s' % (komma(r.b, 1), komma(r.h, 1))
    stoff = p['material'].get('name') or 'Holz'
    dreh = '- **Drehrichtung:** Tipp **Auf 90°**. Jetzt muss **H** oben liegen. Liegt H unten, nicht fräsen: Sieh nach, ob H bei 0° wirklich hinten war. Dann tipp **Auf 0°**.'
    saege = 'Spann aus, säg den dünnen Hals (Ø %s mm) dicht am Teil mit der Feinsäge durch und %s die Stelle glatt.' % (komma(2 * r.r_hals, 0), 'schleif' if r.gruppe == 'holz' else 'feil')
    metall = r.gruppe in ('alu', 'messing')
    md = ['# %s · rundum auf der 4. Achse' % p['name'], '', 'In vibeFab geplant, gerechnet und geprüft. Die Werte gelten nur für diese Fassung.', '', '![So sitzt die Stange im Futter](aufspannen.png)', '',
          '## Material', '', '- %s, Stange **%s mm, nicht dicker**, mindestens **%s mm lang**. Miss an der dicksten Stelle: Rundum tastet die Fräse nichts an.' % (stoff, form, komma(r.L, 0)), '- Ein Ende bleibt frei. Schreib darauf **O** (oben) und **H** (hinten, zur Rückwand der Fräse), wie im Bild.', '',
          '## Aufspannen', '', '- Nimm Opferplatte, L-Winkel und **Staubhaube** ab.',
          '- Schalt die Fräse aus. Setz das Modul der 4. Achse ein: der silberne Kasten mit dem Futter ganz links, zwei Stifte, sechs Schrauben M5 × 20, Kabel stecken. Das Gegenstück für rechts (**Reitstock**) bleibt weg. Schalt sie wieder an.',
          '- Schieb die Stange so tief ins Futter, wie die Backen es zulassen, und zieh sie fest. Greifen die Backen nicht, dreh sie um. Das beschriftete Ende ist frei.',
          '- Miss nach: Sie muss mindestens **%s mm** aus den Backen ragen. Zieh einen Strich rundum, genau an den Backen: Vor jeder Datei muss er noch dort sitzen.' % komma(-r.x_backen, 0),
          '- Tipp auf **Joggen**. Dreh die Stange einmal ganz herum: Sie darf höchstens 1 mm eiern, sonst spann sie neu.',
          '- Dreh sie, bis **O** oben liegt%s, und halt **Hier ist 0°** gedrückt.' % ('' if r.rund else ' und die Fläche waagrecht ist'), dreh,
          '- Miss **D**: von der rechten Wand des silbernen Kastens bis zum freien Ende der Stange, mindestens **%s mm**. Danach fragt vibeFab vor dem Start.' % komma(math.ceil(-r.x_backen + 38.9), 0), '- Hier wird beim Fräsen nicht abgesaugt: Setz %s auf.' % ('die Schutzbrille' if metall else 'Brille und Maske'), '', '## Fräser', '']
    da = {d['werkzeug']: d for d in liste}
    for i, t in nummern.items():
        w = da[i]['w']
        dose = re.sub(r'^(gelb|grün|rot|blau|schwarz|weiß|grau)$', r'\1e', str(w.get('dose') or ''))
        md.append('- **T%d** – %s%s. Vom Kragen bis zur Spitze mindestens %s mm.' % (t, w['name'], ', %s Dose' % dose if dose else '', komma(ueberstand(w), 0)))
        if C.erkennung(w):
            md.append('  - Daran erkennst Du ihn: %s' % C.erkennung(w))
    md += ['', '## Dateien', '']
    blaetter = {}
    for n, d in enumerate(liste, 1):
        letzte = n == len(liste)
        danach = saege if letzte else 'Lass die Stange eingespannt und saug die Späne weg. Weiter mit der nächsten Datei.'
        md += ['### %d. %s' % (n, d['datei']), '', '- %s, T%d, etwa %d min.' % (d['titel'], d['T'], max(1, round(d['info']['dauer_s'] / 60))), '- Danach: ' + danach, '']
        blaetter[d['datei']] = {'stock': [L, r.b, r.h], 'origin': '4. Achse: X0 = freies Ende der Stange (D ab dem silbernen Kasten), Y0/Z0 = Drehachse', 'z_probe': 'automatisch am Modul der 4. Achse', 'leveling': 'aus (4. Achse)',
                                'winkel': 'ab (4. Achse: Stange im Futter, kein L-Winkel, keine Pratzen)', 'halten': 'Im Futter der 4. Achse, ragt mindestens %s mm heraus' % komma(-r.x_backen, 0), 'werkzeug': d['T'], 'danach': danach, 'aufspannung': 'A', 'quelle': 'vibeFab',
                                'laufzeit_min': round(d['info']['dauer_s'] / 60, 1), 'pruefen_vor_start': ['Stange gemessen: %s mm, nicht dicker' % form, 'Opferplatte, L-Winkel und Staubhaube sind ab', 'Stange sitzt fest und ragt mindestens %s mm heraus' % komma(-r.x_backen, 0), 'Bei 0° liegt O oben', 'Bei 90° liegt H oben'] if n == 1 else ['Der Strich sitzt noch an den Backen'],
                                'checkliste': ['Reitstock, Opferplatte, L-Winkel und Staubhaube ab', 'Stange fest im Futter, ragt mindestens %s mm heraus' % komma(-r.x_backen, 0), ('Schutzbrille' if metall else 'Brille und Maske') + ' auf']}
    md += ['## Prüfung', '', '- Alle Dateien nacheinander durchgespielt und mit dem Teil verglichen: %s.' % ('**in Ordnung**' if not faults else '**%d Fehler**' % len(faults)),
           '- Tiefster Schnitt ins Teil %s mm, kein Eilgang im Material, Halter und Futter frei.' % komma(max(0.0, werte['tief']), 2) if not faults else '- ' + '; '.join('%s Zeile %d: %s' % f for f in faults[:5]), '']
    C.schreib(aus / 'EINRICHTEN.md', '\n'.join(md))
    C.schreib(aus / 'einrichten.json', {'stock': [L, r.b, r.h], 'dateien': blaetter, 'checkliste': ['Reitstock, Opferplatte, L-Winkel und Staubhaube ab', 'Stange fest im Futter', 'Bei 90° liegt H oben']})
    C.schreib(aus / 'mappe.json', {'name': p['name'], 'titel': p['name'], 'material': '%s, Stange %s × %s mm' % (stoff, form, komma(L, 0)), 'beschreibung': 'Rundum auf der 4. Achse, in vibeFab geplant und geprüft', 'bits': {str(t): i for i, t in nummern.items()}})
    C.schreib(aus / 'pruefung.txt', '\n'.join(['Dateien: ' + ', '.join(d['datei'] for d in liste), *('%s: %s' % kv for kv in werte.items()), *('FEHLER %s Zeile %d: %s' % f for f in faults), 'ERGEBNIS: ' + ('OK' if not faults else 'FEHLER %d' % len(faults))]) + '\n')


def laufen(plan, voll, aus):
    r = Rund(plan, voll)
    schritte = r.rechne()
    liste, nummern = dateien(r, schritte, aus)
    faults, werte, ort = pruefe(r, liste, aus)
    zu = [f for f in kommt_hin(r) if f['stufe'] == 'stopp']          # (no harm to the mill: the user sees it, and may have it changed)
    if zu:
        r.funde.append(dict(fund('warnung', 'An %s kommt keiner der vorhandenen Fräser hinein. Dort bleiben bis zu %s mm stehen.' % ('einer Stelle' if len(zu) == 1 else '%d Stellen' % len(zu), komma(max(f['tief'] for f in zu), 1)), kenn='kommt_nicht_hin'), im_teil=zu[0]['im_teil']))
    elif werte['rest'] > .01:
        r.funde.append(fund('warnung' if werte['rest'] > .06 else 'hinweis', 'An %d %% vom Teil bleibt %s stehen. Dorthin kommt rundum kein Fräser, zum Beispiel in ein Loch längs der Achse.' % (max(1, round(100 * werte['rest'])), 'Holz' if r.gruppe == 'holz' else 'Material'), kenn='rest'))
    for f in faults[:6]:
        r.funde.append(fund('stopp', 'Beim Nachspielen fiel etwas auf: %s. Das ist ein Fehler im Rechner, nicht an Deinem Teil.' % f[2], roh='%s Zeile %d' % f[:2], kenn='pruefer:' + f[2][:12]))
    ordner(r, liste, nummern, aus, faults, werte)
    return r, liste, faults, werte


def ergebnis(r, liste, faults, werte, voll, t0):
    k = r.plan['kantel']
    return dict(ok=not faults and not any(f['stufe'] == 'stopp' for f in r.funde), geprueft=bool(voll), minuten=round(sum(d['info']['dauer_s'] for d in liste) / 60, 1), sekunden=round(time.time() - t0, 1),
                dateien=[dict(datei=d['datei'], titel=d['titel'], werkzeug=d['werkzeug'], T=d['T'], minuten=round(d['info']['dauer_s'] / 60, 1)) for d in liste],
                kantel=dict(b=r.b, h=r.h, l=r.L, da=k.get('l'), rund=r.rund, geraten=bool(k.get('geraten')), braucht=round(r.braucht, 2)), glatt=GLATT[r.gruppe], teil=[round(r.Lp, 1), round(2 * r.hy, 1), round(2 * r.hz, 1)], hals=round(2 * r.r_hals, 1), biegt=round(r.biegt, 2), ragt=round(-r.x_backen, 1),
                lage=r.plan['lage'], gebessert=r.gebessert, werte={q: (round(v, 3) if isinstance(v, float) else v) for q, v in werte.items()}, funde=[{q: v for q, v in f.items() if q[0] != '_'} | dict(wege=[dict(text=t, edits=e) for t, e in f.get('_wege') or ()]) for f in r.funde])


def kommt_hin(r):
    """the findings about places none of the bits gets to, for the agent and for the owner's page alike"""
    out = []
    for f in r.erreicht()[:14]:
        schwer = f['tief'] >= .8 and f['tief_flaeche'] >= 3
        if schwer or f['flaeche'] >= 6:
            f1 = fund('stopp', 'Hier kommt keiner der vorhandenen Fräser hinein: Es bleiben bis zu %s mm stehen, auf etwa %d mm².' % (komma(f['tief'], 1), round(f['tief_flaeche'])), kenn='kommt_nicht_hin') if schwer else \
                fund('warnung', 'Eine Innenkante ist schärfer als der Kugelfräser: Sie wird rund, mit %s mm Radius.' % komma(r.fein['d'] / 2, 1), kenn='innenkante')
            out.append(dict(f1, im_teil=f['ort'], gross=f['gross'], tief=f['tief'], flaeche=round(f['tief_flaeche'])))
    return out


def geht(plan, t0):
    """can it be milled like this with the available bits? The part and its bar, and every place no bit gets to"""
    r = Rund(plan, False)
    r.lagen = int(plan.get('lagen') or 12)
    r.funde += kommt_hin(r)
    return dict(ok=not any(f['stufe'] == 'stopp' for f in r.funde), geprueft=False, minuten=0, funde=[{q: v for q, v in f.items() if q[0] != '_'} for f in r.funde], kantel=dict(b=r.b, l=r.L, rund=r.rund), teil=[round(r.Lp, 1), round(2 * r.hy, 1), round(2 * r.hz, 1)],
                fraeser=[dict(id=w['id'], d=w['d'], l=w['l'], kugel=w.get('typ') == 'kugel') for w in (r.grob, r.fein)], sekunden=round(time.time() - t0, 1))


def main(plan_datei, aus, art='schau'):
    t0, aus, voll = time.time(), Path(aus), art == 'voll'
    aus.mkdir(parents=True, exist_ok=True)
    plan = json.loads(Path(plan_datei).read_text(encoding='utf-8'))
    try:
        C.melde('Teil ansehen', .02)
        if art == 'geht':
            C.schreib(aus / 'ergebnis.json', geht(plan, t0))
            return
        r, liste, faults, werte = laufen(plan, voll, aus)
        e = ergebnis(r, liste, faults, werte, voll, t0)
        if {f.name for f in aus.glob('*.nc')} != {d['datei'] for d in liste}:
            raise PlanFehler('Im Ordner liegen andere Dateien als im Plan. Rechne ihn noch einmal.')
        if e['ok'] and voll:          # (the checker has been over exactly these files: werkstatt_abschluss.geprueft)
            e['summen'] = {f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sorted(aus.glob('*.nc'))}
        if not voll:
            for f in aus.glob('*.nc'):
                f.unlink()
    except C.FEHLER as ex:
        e = dict(ok=False, geprueft=False, fehler=str(ex), funde=[], sekunden=round(time.time() - t0, 1))
    C.schreib(aus / 'ergebnis.json', e)
    print(json.dumps({k: e.get(k) for k in ('ok', 'geprueft', 'fehler', 'minuten', 'sekunden')}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else 'schau')

# -*- coding: utf-8 -*-
"""Milling paths from a target height field, flat end mills only (ball mills have no cutting data for wood yet, W09).

Coordinates: workpiece zero = board corner at anchor 1 (H05), Z0 = board top. The grid covers the board plus
margin; outside the board is air. Everything is deterministic (no set ordering, fixed rounding).

- Roughing: layers spaced ap apart. For each layer the area where the cutter center may stand (CL ≤ layer, with allowance),
  and only where material is still above. Contour-parallel rings from inside to outside, climb milling (W21).
- Finishing: rows along X (drop cutter on the target without allowance), zigzag.
- Cutting free: contour around each part clockwise (climb), layer by layer down to the channel floor; over
  tabs the path lifts by itself because it follows the tabs in the target (z = max(layer, CL)).
"""
import math

import numpy as np
from scipy import ndimage
from shapely import affinity  # noqa: F401  (für Erweiterungen)
from shapely.geometry import LineString, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union

LUFT = -1.0e6
SICHER_Z = 3.0          # travel height between areas (Z0 = board top)
EILGANG_Z = 1.0         # no rapid move below 1 mm above Z0 (M04)


# ------------------------------------------------------------------------------------------ Raster
class Raster:
    def __init__(self, gx0, gy0, res, nx, ny):
        self.gx0, self.gy0, self.res, self.nx, self.ny = gx0, gy0, res, nx, ny
        self.xs = gx0 + (np.arange(nx) + 0.5) * res
        self.ys = gy0 + (np.arange(ny) + 0.5) * res

    def zelle(self, x, y):
        i = int(math.floor((x - self.gx0) / self.res))
        j = int(math.floor((y - self.gy0) / self.res))
        return min(max(i, 0), self.nx - 1), min(max(j, 0), self.ny - 1)


def cl_flach(S, radius, res):
    """Cutter center height (drop cutter) of a flat end mill: maximum of S over a circular disk.
    Split into row maxima (one 1D filter per row offset), O(N·diameter)."""
    R = radius / res
    n = int(math.floor(R))
    out = np.full(S.shape, LUFT)
    for dy in range(-n, n + 1):
        w = int(math.floor(math.sqrt(max(R * R - dy * dy, 0.0))))
        m = ndimage.maximum_filter1d(S, size=2 * w + 1, axis=1, mode="constant", cval=LUFT)
        if dy > 0:
            out[:-dy] = np.maximum(out[:-dy], m[dy:])
        elif dy < 0:
            out[-dy:] = np.maximum(out[-dy:], m[:dy])
        else:
            out = np.maximum(out, m)
    return out


def scheibe_um(maske, radius, res):
    """All cells at most `radius` away from a cell of the mask."""
    if not maske.any():
        return np.zeros_like(maske)
    return ndimage.distance_transform_edt(~maske) * res <= radius + 1e-9


def maske_zu_polygonen(maske, raster, min_flaeche=None):
    """Boolean raster -> polygons (edge halfway between cell centers), with holes."""
    import contourpy
    if not maske.any():
        return []
    z = np.pad(maske.astype(np.float64), 1)
    xs = np.concatenate([[raster.xs[0] - raster.res], raster.xs, [raster.xs[-1] + raster.res]])
    ys = np.concatenate([[raster.ys[0] - raster.res], raster.ys, [raster.ys[-1] + raster.res]])
    gen = contourpy.contour_generator(x=xs, y=ys, z=z, fill_type=contourpy.FillType.OuterOffset)
    punkte, offsets = gen.filled(0.5, 1.5)
    out = []
    mf = min_flaeche if min_flaeche is not None else (raster.res * 2) ** 2
    for p, o in zip(punkte, offsets):
        ringe = [p[o[k]:o[k + 1]] for k in range(len(o) - 1)]
        if len(ringe[0]) < 4:
            continue
        poly = Polygon(ringe[0], [r for r in ringe[1:] if len(r) >= 4])
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.area >= mf:
            out.append(poly)
    out.sort(key=lambda q: (round(q.bounds[1], 3), round(q.bounds[0], 3)))
    return out


def _polys(g):
    if g.is_empty:
        return []
    if g.geom_type == "Polygon":
        return [g]
    return [q for q in getattr(g, "geoms", []) if q.geom_type == "Polygon" and not q.is_empty]


def _ring_punkte(ring, start_bei=None):
    p = np.asarray(ring.coords)[:-1]
    if start_bei is not None and len(p):
        k = int(np.argmin(np.hypot(p[:, 0] - start_bei[0], p[:, 1] - start_bei[1])))
        p = np.concatenate([p[k:], p[:k]])
    return np.concatenate([p, p[:1]])


# ------------------------------------------------------------------------------------------ Bahnbausteine
class Bahn:
    """Collects commands for a post_carvera section and tracks the remaining material roughly."""

    def __init__(self, wz, raster, R):
        self.wz, self.raster, self.R = wz, raster, R
        self.befehle = []
        self.pos = None                     # (x, y, z)
        self.f = float(wz["f"])
        self.fz = float(wz["fz"])

    def _g(self, cmd, x=None, y=None, z=None, f=None):
        p = {}
        if x is not None:
            p["X"] = round(float(x), 4)
        if y is not None:
            p["Y"] = round(float(y), 4)
        if z is not None:
            p["Z"] = round(float(z), 4)
        if f is not None:
            p["F"] = f
        self.befehle.append((cmd, p))
        q = list(self.pos) if self.pos else [None, None, None]
        for k, v in zip(range(3), (x, y, z)):
            if v is not None:
                q[k] = round(float(v), 4)
        self.pos = tuple(q)

    def hoch(self, z=SICHER_Z):
        if self.pos is None or self.pos[2] is None or self.pos[2] < z - 1e-9:
            self._g("G0", z=z)

    def anfahren(self, x, y, z):
        """Up, across, rapid to just above the remaining material, then at plunge feed to z."""
        if self.pos is None:
            self._g("G0", x=x, y=y)                 # first point: post_carvera approaches here from above
        elif abs(self.pos[0] - x) > 1e-6 or abs(self.pos[1] - y) > 1e-6:
            self.hoch(max(SICHER_Z, EILGANG_Z))
            self._g("G0", x=x, y=y)
        if self.pos[2] is None or self.pos[2] > EILGANG_Z:
            self._g("G0", z=EILGANG_Z)
        # vertical only at plunge feed (M21), even through air already cleared
        if z < self.pos[2] - 1e-9:
            self._g("G1", z=z, f=self.fz)

    def _rest_unter(self, x, y):
        rs = self.raster
        r = self.wz["d"] / 2.0
        i0, j0 = rs.zelle(x - r, y - r)
        i1, j1 = rs.zelle(x + r, y + r)
        block = self.R[j0:j1 + 1, i0:i1 + 1]
        return float(block.max()) if block.size else 0.0

    def linie(self, punkte, f=None):
        f = f or self.f
        for x, y, z in punkte:
            senkrecht_runter = (self.pos is not None and self.pos[0] is not None and self.pos[2] is not None
                                and abs(x - self.pos[0]) < 1e-3 and abs(y - self.pos[1]) < 1e-3
                                and z < self.pos[2] - 1e-4)
            self._g("G1", x=x, y=y, z=z, f=self.fz if senkrecht_runter else f)      # M21


def _vereinfachen(p, tol=0.004):
    """Merge points (n,3) on a line as long as all points between lie < tol from the chord."""
    if len(p) <= 2:
        return p
    keep = [0]
    a = 0
    for k in range(2, len(p)):
        seg = p[a:k + 1]
        d = p[k] - p[a]
        L = np.linalg.norm(d)
        if L < 1e-12:
            continue
        t = np.clip(((seg - p[a]) @ d) / (L * L), 0, 1)
        abw = np.linalg.norm(seg - (p[a] + t[:, None] * d), axis=1).max()
        if abw > tol:
            keep.append(k - 1)
            a = k - 1
    keep.append(len(p) - 1)
    return p[keep]


# ------------------------------------------------------------------------------------------ Schruppen
def schruppen(S, raster, wz, grenzen, R, ap, aufmass, ueberlapp=0.4, ebenen_min=None, tiefst=None, rand=0.0):
    """S: target; grenzen: where the cutter center may go; R: remaining material (updated); tiefst: the tip may not go lower there (shank, collar, nose);
    rand: this much further around the remaining material (a narrow strip at a wall would otherwise fall to erosion and stay standing).
    Returns (path, metrics)."""
    res = raster.res
    r = wz["d"] / 2.0
    re_ = r + 0.6 * res
    CL = cl_flach(S + aufmass, re_, res)
    if tiefst is not None:
        CL = np.maximum(CL, tiefst)
    s = ueberlapp * wz["d"]
    b = Bahn(wz, raster, R)
    im_brett = R > LUFT / 2
    ziel = float(np.min(np.where(im_brett, S + aufmass, np.inf)))
    if not np.isfinite(ziel) or ziel >= -1e-6:
        return b, {"ebenen": 0}
    ebenen = list(np.round(np.arange(-ap, ziel - 1e-9, -ap), 4))
    if not ebenen or ebenen[-1] > ziel + 1e-6:
        ebenen.append(round(ziel, 4))
    zaehler = {"ebenen": len(ebenen), "ringe": 0}
    for z in ebenen:
        mitte_ok = (CL <= z + 1e-6) & grenzen
        material = R > z + 0.02
        noetig = scheibe_um(material, r + 0.05 + rand, res)
        reg = ndimage.binary_erosion(mitte_ok & noetig, iterations=1)
        polys = maske_zu_polygonen(reg, raster)
        if not polys:
            continue
        for poly in polys:
            ringe = []
            k = 0
            g = poly.simplify(0.02, preserve_topology=True)
            while not g.is_empty and k < 2000:
                for q in _polys(g):
                    q = orient(q, 1.0)                       # outer CCW (pocket: climb milling), islands CW (W21)
                    ringe.append((k, q.exterior))
                    for h in q.interiors:
                        ringe.append((k, h))
                k += 1
                g = poly.buffer(-k * s, quad_segs=8).simplify(0.02, preserve_topology=True)
            ringe.sort(key=lambda kr: (-kr[0], round(kr[1].bounds[1], 3), round(kr[1].bounds[0], 3)))
            for k, ring in ringe:
                start = b.pos[:2] if b.pos and b.pos[0] is not None else None
                pts = _ring_punkte(ring, start)
                p0 = pts[0]
                nah = (b.pos is not None and b.pos[2] is not None and abs(b.pos[2] - z) < 1e-6
                       and math.hypot(p0[0] - b.pos[0], p0[1] - b.pos[1]) <= 1.6 * s
                       and poly.buffer(1e-6).covers(LineString([b.pos[:2], tuple(p0)])))
                if nah:
                    b._g("G1", x=p0[0], y=p0[1], z=z, f=b.f)
                else:
                    b.anfahren(p0[0], p0[1], z)
                b.linie([(x, y, z) for x, y in pts[1:]])
                zaehler["ringe"] += 1
        weg = scheibe_um(reg, r, res)
        R[weg] = np.minimum(R[weg], z)
    b.hoch()
    return b, zaehler


# ------------------------------------------------------------------------------------------ Schlichten
def schlichten_raster(S, raster, wz, grenzen, bereich, R, zeilen_abstand, richtung="x"):
    """Rows along X (or Y) over `bereich` (mask of the cutter center), drop cutter onto S."""
    res = raster.res
    r = wz["d"] / 2.0
    CL = cl_flach(S, r + 0.6 * res, res)
    erlaubt = bereich & grenzen
    b = Bahn(wz, raster, R)
    if not erlaubt.any():
        return b, {"zeilen": 0}
    if richtung == "y":
        CLt, Et, achse = CL.T, erlaubt.T, raster.xs
        laengs = raster.ys
    else:
        CLt, Et, achse = CL, erlaubt, raster.ys
        laengs = raster.xs
    zeilen_idx = np.nonzero(Et.any(axis=1))[0]
    a0, a1 = achse[zeilen_idx[0]], achse[zeilen_idx[-1]]
    n = max(1, int(math.ceil((a1 - a0) / zeilen_abstand)))
    positionen = [a0 + (a1 - a0) * k / n for k in range(n + 1)]
    zahl = 0
    vor = True
    for pos in positionen:
        j = int(np.argmin(np.abs(achse - pos)))
        zeile = Et[j]
        if not zeile.any():
            continue
        laeufe = []
        idx = np.nonzero(zeile)[0]
        brueche = np.nonzero(np.diff(idx) > 1)[0]
        anf = np.concatenate([[0], brueche + 1])
        end = np.concatenate([brueche, [len(idx) - 1]])
        for a, e in zip(anf, end):
            laeufe.append(idx[a:e + 1])
        if not vor:
            laeufe = [l[::-1] for l in laeufe[::-1]]
        for lauf in laeufe:
            z = CLt[j, lauf]
            if richtung == "y":
                pts = np.column_stack([np.full(len(lauf), achse[j]), laengs[lauf], z])
            else:
                pts = np.column_stack([laengs[lauf], np.full(len(lauf), achse[j]), z])
            pts = _vereinfachen(pts)
            p0 = pts[0]
            if b.pos is not None and b.pos[2] is not None and b.pos[2] < EILGANG_Z and \
                    math.hypot(p0[0] - b.pos[0], p0[1] - b.pos[1]) <= 2.0 * zeilen_abstand + res:
                verb = _verbinder(b.pos, p0, CL, raster, erlaubt)
                if verb is not None:
                    b.linie(verb)
                else:
                    b.anfahren(p0[0], p0[1], p0[2])
            else:
                b.anfahren(p0[0], p0[1], p0[2])
            b.linie([tuple(p) for p in pts[1:]])
            zahl += 1
        vor = not vor
    b.hoch()
    return b, {"zeilen": zahl}


def _verbinder(a, bpt, CL, raster, erlaubt):
    """Short link between two rows on the surface (drop cutter), only inside the allowed area."""
    L = math.hypot(bpt[0] - a[0], bpt[1] - a[1])
    n = max(2, int(math.ceil(L / (raster.res * 0.5))))
    out = []
    for k in range(1, n + 1):
        t = k / n
        x, y = a[0] + (bpt[0] - a[0]) * t, a[1] + (bpt[1] - a[1]) * t
        i, j = raster.zelle(x, y)
        if not erlaubt[j, i]:
            return None
        blk = CL[max(j - 1, 0):j + 2, max(i - 1, 0):i + 2]
        out.append((x, y, float(blk.max())))
    out[-1] = (bpt[0], bpt[1], max(out[-1][2], bpt[2]))
    return [tuple(p) for p in _vereinfachen(np.array(out))]


def _abtasten(ring, CL, raster, schritt=0.05):
    """Points on the ring (boundary of the free cells, lying on cell edges) and their height: the lowest of the cells
    adjacent to the point (up to 0.1 cell beside a grid line the neighboring cell counts too, so the point stays
    within the CL margin of 0.6·res around its center). Previously the cell the point falls in was used: at the right
    and back that is already the wall, so `waende` cut through the air above the material (with wide rows, 7032 cells were left standing)."""
    L = ring.length
    n = max(8, int(math.ceil(L / schritt)))
    pts = np.array([ring.interpolate(L * k / n).coords[0] for k in range(n)])
    k0 = int(np.argmin(pts[:, 0] + pts[:, 1]))
    pts = np.concatenate([pts[k0:], pts[:k0], pts[k0:k0 + 1]])
    ij = np.array([raster.zelle(x, y) for x, y in pts])
    fx = (pts[:, 0] - raster.gx0) / raster.res
    fy = (pts[:, 1] - raster.gy0) / raster.res
    tol = 0.1

    def spalten(f, n):
        r = np.round(f)
        nah = np.abs(f - r) <= tol                                # on a grid line: both cells beside it
        a = np.where(nah, r - 1, np.floor(f)).astype(int)
        b = np.where(nah, r, np.floor(f)).astype(int)
        return np.clip(a, 0, n - 1), np.clip(b, 0, n - 1)
    i0, i1 = spalten(fx, raster.nx)
    j0, j1 = spalten(fy, raster.ny)
    cl = np.minimum(np.minimum(CL[j0, i0], CL[j0, i1]), np.minimum(CL[j1, i0], CL[j1, i1]))
    return pts, cl, ij


def waende(S, raster, wz, grenzen, bereich, R, schritt):
    """Wall finishing (waterline): for each level, trace the boundary up to which the cutter center may go at that height,
    using climb milling. Clears the strips that rows along X leave standing at walls parallel to the row."""
    res = raster.res
    r = wz["d"] / 2.0
    CL = cl_flach(S, r + 0.6 * res, res)
    b = Bahn(wz, raster, R)
    ok = bereich & grenzen
    tief = float(np.min(np.where(ok, CL, np.inf)))
    if not np.isfinite(tief) or tief > -0.05:
        return b, {"ebenen": 0, "ringe": 0}
    ebenen = list(np.round(np.arange(-schritt, tief - 1e-9, -schritt), 4))
    if not ebenen or ebenen[-1] > tief + 1e-6:
        ebenen.append(round(tief, 4))
    ringe_n = 0
    for z in ebenen:
        reg = (CL <= z + 1e-6) & ok          # without erosion: the CL margin of 0.6·res covers half a cell of the contour
        for poly in maske_zu_polygonen(reg, raster):
            q = orient(poly.simplify(0.01, preserve_topology=True), 1.0)
            for ring in [q.exterior] + list(q.interiors):
                if ring.length < 1.0:
                    continue
                # Ring lies in the eroded area (⊂ ok), at most half a cell beside it: no boundary check needed
                pts, cl, ij = _abtasten(ring, CL, raster)
                bahn = _vereinfachen(_treppe(np.column_stack([pts, np.maximum(z, cl)])))
                b.anfahren(bahn[0][0], bahn[0][1], bahn[0][2])
                b.linie([tuple(p) for p in bahn[1:]])
                ringe_n += 1
    b.hoch()
    return b, {"ebenen": len(ebenen), "ringe": ringe_n}


def _treppe(p, stufe=0.02):
    """Never move diagonally through an edge between two probe points: if z rises, go up first and then move on; if z falls, move on first and then go down. This way the path between the points does not cut into tabs or part edges."""
    out = [p[0]]
    for a, b in zip(p[:-1], p[1:]):
        if b[2] > a[2] + stufe:
            out.append(np.array([a[0], a[1], b[2]]))
        elif b[2] < a[2] - stufe:
            out.append(np.array([b[0], b[1], a[2]]))
        out.append(b)
    return np.array(out)


# ------------------------------------------------------------------------------------------ Freischneiden
def freischneiden(S, raster, wz, grenzen, teil_polys, R, ap, boden, kanal=None):
    """Contour around the parts, level by level down to `boden`; z = max(level, CL) lifts over tabs and part edges.
    kanal (width, mm): adds outer passes out to the channel edge, only in the lowest levels (down to boden + 2·ap). Otherwise the channel beyond one cutter width from the part stayed at the roughing allowance, and higher still beside tabs (checker error "channel not cut to Z…", a disc with tabs only cut to −4.0 instead of −6.1)."""
    res = raster.res
    r = wz["d"] / 2.0
    re_ = r + 0.6 * res
    CL = cl_flach(S, re_, res)
    b = Bahn(wz, raster, R)
    versatz = re_ + 0.02
    abstaende = [(versatz, False)]
    if kanal:
        aussen_max = kanal - re_ - 0.05 - 1.5 * res             # Cutter edge stays inside the channel (grid), never onto the board
        if aussen_max > versatz + 0.05:
            k = int(math.ceil((aussen_max - versatz) / (0.8 * wz["d"])))
            abstaende += [(versatz + (aussen_max - versatz) * i / k, True) for i in range(1, k + 1)]
    ringe = []
    for poly in teil_polys:
        for ab, aussen in abstaende:
            g = orient(poly.buffer(ab, quad_segs=16).simplify(0.01, preserve_topology=True), -1.0)
            for q in _polys(g):
                q = orient(q, -1.0)                           # outer CW = climb milling (W21), holes CCW
                ringe.append((q.exterior, aussen))
                ringe += [(h, aussen) for h in q.interiors]
    ebenen = list(np.round(np.arange(-ap, boden - 1e-9, -ap), 4))
    if not ebenen or ebenen[-1] > boden + 1e-6:
        ebenen.append(round(boden, 4))
    unten = [z for z in ebenen if z <= boden + 2 * ap + 1e-6] or [round(boden, 4)]
    pfade = []
    for ring, aussen in ringe:
        p = np.asarray(ring.coords)
        # probe evenly (0.3 mm), start: point with the smallest x + y
        L = ring.length
        n = max(8, int(math.ceil(L / 0.05)))          # fine, so the path lifts only at the tab edge
        pts = np.array([ring.interpolate(L * k / n).coords[0] for k in range(n)])
        k0 = int(np.argmin(pts[:, 0] + pts[:, 1]))
        pts = np.concatenate([pts[k0:], pts[:k0], pts[k0:k0 + 1]])
        cl = np.array([CL[raster.zelle(x, y)[1], raster.zelle(x, y)[0]] for x, y in pts])
        ok = np.array([grenzen[raster.zelle(x, y)[1], raster.zelle(x, y)[0]] for x, y in pts])
        pfade.append((pts, cl, ok, aussen))
        del p
    for pts, cl, ok, aussen in pfade:
        if not ok.all():
            continue                                          # outside the limits: reported in the job
        for z in (unten if aussen else ebenen):
            zz = np.maximum(z, cl)
            bahn = _vereinfachen(_treppe(np.column_stack([pts, zz])))
            p0 = bahn[0]
            if b.pos is not None and b.pos[2] is not None and math.hypot(p0[0] - b.pos[0], p0[1] - b.pos[1]) < 1e-6:
                b._g("G1", z=p0[2], f=b.fz)
            else:
                b.anfahren(p0[0], p0[1], p0[2])
            b.linie([tuple(q) for q in bahn[1:]])
        b.hoch()
    weg_ok = all(ok.all() for _, _, ok, _ in pfade)
    return b, {"ringe": len(pfade), "ebenen": len(ebenen), "alle_in_grenzen": weg_ok}

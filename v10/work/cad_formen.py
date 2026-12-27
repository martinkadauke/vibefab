"""vibeFab: ready-made shapes for a part's script (cad_script.py puts them beside cq, math and np). Writing these by hand takes an agent long trial and error, so they are provided once, tried out:

  drehform(aussen, hoehe, wand, boden, innen, oben)   anything round that is no plain circle: ribbed, twisted, wavy, with an arched rim
  gewinde(d, steigung, laenge)                         a round thread that prints well, as a bolt; cut it out for the nut
  schrift(text, hoehe, dicke)                          letters as bodies, in the middle
  waben(laenge, breite, dicke, weite, steg)            a honeycomb to cut out
  rund(koerper, kanten, r), fase(koerper, kanten, f)   a rounding or a bevel that never makes the part fail: it takes the biggest that goes

Everything in millimetres, standing on z = 0, in the middle of x and y. This text runs inside the script's sandbox, before the script does; it is part of a model's address in the store (cad_script.cache_key), so an old part keeps
its shape only as long as nothing here gives another one: new things get a new name."""
import math
import os

import cadquery as cq
import numpy as np
import numpy.fft          # (all of it now: once the script runs, nothing more can be loaded)
import numpy.linalg
from OCP.BRep import BRep_Tool
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing
from OCP.BRepLib import BRepLib
from OCP.Geom import Geom_BSplineSurface
from OCP.ShapeFix import ShapeFix_Solid
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal
from OCP.TColgp import TColgp_Array2OfPnt
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Pnt

# (the page's own fonts draw a letter out of strokes that lie over one another: no body comes of that. In these two every letter is one clean outline)
SCHRIFT = next((f for f in ('/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf') if os.path.isfile(f)), None)


def _stuetzen(p):
    """the control points of a smooth curve through the rows of p, and its knots: cubic, the ends free"""
    n = len(p)
    k = np.concatenate([[0.0] * 4, np.arange(2, n - 2, dtype=float), [n - 1.0] * 4])          # (not-a-knot: the second and the last but one stay out)
    a = np.zeros((n, n))
    for i in range(n):
        x, s = float(i), min(max(np.searchsorted(k, i, side='right') - 1, 3), n - 1)
        b = np.zeros(4)
        b[0] = 1.0
        for q in range(1, 4):          # (Cox and de Boor)
            alt = 0.0
            for r in range(q):
                l, h = k[s - q + 1 + r], k[s + 1 + r]
                w = b[r] / (h - l) if h > l else 0.0
                b[r], alt = alt + (h - x) * w, (x - l) * w
            b[q] = alt
        a[i, s - 3:s + 1] = b
    return np.linalg.solve(a, p.reshape(n, -1)).reshape(p.shape), k


def _flaeche(punkte):
    """points [height][round] -> a smooth face around the axis, closed without a seam to be felt, through every one of them. (OCC's own interpolation of a closed surface is off by a quarter of a percent)"""
    p = np.asarray(punkte, float)
    nv, nu = p.shape[:2]
    # round: evenly spaced, closed. Each point is 1/6 of its two neighbours' control points and 2/3 of its own
    f = (4 + 2 * np.cos(2 * np.pi * np.arange(nu // 2 + 1) / nu)) / 6
    c = np.fft.irfft(np.fft.rfft(p, axis=1) / f[None, :, None], nu, axis=1)
    c, k = _stuetzen(c)
    c = np.roll(c, 1, axis=1)
    a = TColgp_Array2OfPnt(1, nu, 1, nv)
    for j in range(nv):
        for i in range(nu):
            a.SetValue(i + 1, j + 1, gp_Pnt(*(float(q) for q in c[j, i])))

    def reihe(l, art):
        z = art(1, len(l))
        for n, q in enumerate(l):
            z.SetValue(n + 1, q)
        return z
    kn, mv = np.unique(k, return_counts=True)
    s = Geom_BSplineSurface(a, reihe([float(i) for i in range(nu + 1)], TColStd_Array1OfReal), reihe([float(q) for q in kn], TColStd_Array1OfReal), reihe([1] * (nu + 1), TColStd_Array1OfInteger), reihe([int(q) for q in mv], TColStd_Array1OfInteger), 3, 3, True, False)
    return cq.Face(BRepBuilderAPI_MakeFace(s, 1e-6).Face())


def _raender(f):
    """the closed edges of such a face, the lowest first (its seam is not one)"""
    k = [e for e in f.Edges() if not BRep_Tool.IsClosed_s(e.wrapped, f.wrapped)]
    return sorted(k, key=lambda e: e.Center().z)


def _naehen(flaechen):
    n = BRepBuilderAPI_Sewing(2e-2)
    for f in flaechen:
        n.Add(f.wrapped)
    n.Perform()
    s = cq.Shape.cast(n.SewedShape())
    schalen = s.Shells()
    if len(schalen) != 1:
        raise ValueError('drehform: Die Flächen schließen sich nicht (%d Stücke).' % len(schalen))
    k = BRepBuilderAPI_MakeSolid(schalen[0].wrapped).Solid()
    BRepLib.OrientClosedSolid_s(k)
    r = cq.Solid(k)
    if not r.isValid():
        h = ShapeFix_Solid(k)
        h.Perform()
        r = cq.Solid(TopoDS.Solid_s(h.Solid()))
    return r


def drehform(aussen, hoehe, wand=0.0, boden=3.0, innen=None, oben=None, rundum=0, hoch=0):
    """aussen(w, t): the radius in mm at the angle w (0 to 2 pi) and the height t (0 at the bottom, 1 at the rim). hoehe: how tall.
    wand 0: solid. Else hollow and open above, that thick everywhere (also on the slope of a rib), with a floor of boden mm; innen(w, t) gives the inside itself instead, as a radius.
    oben(w): the height of the rim at the angle w, where it is not the same all round (arches); hoehe is then its highest. rundum, hoch: how many points round and up; by itself as many as the shape needs
      drehform(lambda w, t: 60 + 8 * t + 4 * math.cos(12 * (w - 0.8 * t)), 130, wand=2.4, oben=lambda w: 122 + 8 * abs(math.cos(6 * w)))"""
    hoehe, wand, boden = float(hoehe), float(wand or 0), float(boden)
    rand = (lambda w: float(oben(w))) if oben else (lambda w: hoehe)
    r = lambda w, t: max(.2, float(aussen(w, t)))
    if not rundum:          # (as many points as the shape has waves, twelve for each)
        probe = np.array([[r(2 * math.pi * i / 720, t) for i in range(720)] for t in (0.03, .37, .71, .97)] + ([[rand(2 * math.pi * i / 720) for i in range(720)]] if oben else []))
        f = np.abs(np.fft.rfft(probe - probe.mean(axis=1, keepdims=True), axis=1))
        wellen = max((int(np.nonzero(z > max(z.max() * .06, 720 * .01))[0].max(initial=0)) for z in f), default=0)
        rundum = min(360, max(48, wellen * 10))
    if not hoch:
        verlauf = np.array([[r(w, t) for t in np.linspace(0, 1, 201)] for w in (0.0, .7, 2.1)])
        knick = np.abs(np.diff(verlauf, 2, axis=1)).sum(axis=1).max()
        hoch = int(min(90, max(14, hoehe / 9, 14 + 5 * knick)))
    ws = [2 * math.pi * i / rundum for i in range(rundum)]
    hs = [rand(w) for w in ws]

    def netz(radius, ab):
        """from the height ab (the same all round) up to the rim"""
        out = []
        for j in range(hoch + 1):
            q, z = j / hoch, []
            for w, h in zip(ws, hs):
                y = ab + (h - ab) * q
                x = radius(w, min(1.0, y / hoehe))
                z.append((x * math.cos(w), x * math.sin(w), y))
            out.append(z)
        return out
    a = _flaeche(netz(r, 0.0))
    unten, saum = _raender(a)
    teile = [a, cq.Face.makeFromWires(cq.Wire.assembleEdges([unten]))]
    if not wand and innen is None:
        if oben:
            raise ValueError('drehform: Ein voller Körper hat oben eine ebene Fläche. oben nur mit wand.')
        teile.append(cq.Face.makeFromWires(cq.Wire.assembleEdges([saum])))
        return cq.Workplane(obj=_naehen(teile))
    if innen is None:
        def innen(w, t):          # (measured square to the surface: on the slope of a rib the wall would be thinner otherwise)
            e, x = 1e-3, r(w, t)
            rw = (r(w + e, t) - r(w - e, t)) / (2 * e) / x
            rt = (r(w, min(1, t + e)) - r(w, max(0, t - e))) / ((min(1, t + e) - max(0, t - e)) * hoehe)
            return x - wand * min(1.8, math.sqrt(1 + rw * rw + rt * rt))
    i = _flaeche(netz(lambda w, t: max(.2, float(innen(w, t))), boden))
    grund, kragen = _raender(i)
    teile += [i, cq.Face.makeFromWires(cq.Wire.assembleEdges([grund])), cq.Face.makeRuledSurface(saum, kragen)]
    return cq.Workplane(obj=_naehen(teile))


def gewinde(d, steigung, laenge, tief=0.0):
    """a bolt with a round thread, d across, standing on z = 0. The nut: cut out gewinde(d + 0.6, steigung, laenge). tief: how deep the groove is (by itself 0.45 of the pitch, at most 2 mm)"""
    d, p, l = float(d), float(steigung), float(laenge)
    tief = float(tief) or min(2.0, .45 * p)

    def r(w, t):
        x = (t * l / p - w / (2 * math.pi)) % 1.0
        x = abs(2 * x - 1)          # (a triangle with a flat top and a flat bottom: 45 degrees or less, no supports)
        return d / 2 - tief + tief * min(1.0, max(0.0, (x - .16) / .62))
    return drehform(r, l, rundum=48, hoch=int(min(400, max(16, 14 * l / p))))


def _buchstaben(text, groesse, dicke):
    """the letters of a line one by one, each a clean body, melted into one where they touch"""
    l = [s for v in cq.Workplane('XY').text(text, groesse, dicke, fontPath=SCHRIFT, halign='center', valign='center', combine=False).vals() for s in v.Solids()]
    if not l:
        raise ValueError('schrift: Für diesen Text gibt es keine Zeichen.')
    l.sort(key=lambda s: s.Center().x)
    out = [l[0]]
    for s in l[1:]:          # (in some fonts the letters run into one another: laid side by side they would be no body to cut with)
        a, b = out[-1].BoundingBox(), s.BoundingBox()
        if b.xmin < a.xmax + 1e-3:
            z = out[-1].fuse(s).clean()
            out[-1:] = z.Solids()
            out.sort(key=lambda q: q.BoundingBox().xmax)
        else:
            out.append(s)
    return out


def schrift(text, hoehe=8.0, dicke=1.0, breite=0.0):
    """letters as bodies: hoehe is that of a capital, dicke how far they stand up from z = 0; breite: no wider than that. In the middle of x and y. union them with a plate they reach into a little, or cut them out of it"""
    h = _buchstaben('H', 10.0, 1.0)[0].BoundingBox().ylen / 10
    g = float(hoehe) / h
    l = _buchstaben(str(text), g, float(dicke))
    masse = lambda l: cq.Compound.makeCompound(l).BoundingBox()
    b = masse(l)
    if breite and b.xlen > breite:
        l = _buchstaben(str(text), g * float(breite) / b.xlen, float(dicke))
        b = masse(l)
    return cq.Workplane(obj=cq.Compound.makeCompound(l)).translate((-(b.xmin + b.xmax) / 2, -(b.ymin + b.ymax) / 2, 0))


def waben(laenge, breite, dicke, weite=8.0, steg=1.6):
    """hexagonal holes over laenge x breite, dicke deep, weite across the flats with webs of steg between them: to cut out of a plate. Only whole ones"""
    s, r = float(weite) + float(steg), float(weite) / math.sqrt(3)
    orte = []
    for j in range(-200, 201):
        y = j * s * math.sqrt(3) / 2
        if abs(y) + r > breite / 2:
            continue
        for i in range(-200, 201):
            x = i * s + (s / 2 if j % 2 else 0)
            if abs(x) + weite / 2 <= laenge / 2:
                orte.append((x, y))
    if not orte:
        raise ValueError('waben: In dieser Fläche hat keine Wabe Platz.')
    return cq.Workplane('XY').transformed(rotate=(0, 0, 30)).pushPoints([(x * math.cos(math.pi / 6) + y * math.sin(math.pi / 6), -x * math.sin(math.pi / 6) + y * math.cos(math.pi / 6)) for x, y in orte]).polygon(6, 2 * r).extrude(float(dicke), combine='a')


def _kanten(k, wahl):
    if wahl is None or wahl == '':
        return k.edges().vals()
    if isinstance(wahl, str):
        return k.edges(wahl).vals()
    if isinstance(wahl, cq.Workplane):
        return wahl.edges().vals() if wahl.vals() and not isinstance(wahl.vals()[0], cq.Edge) else wahl.vals()
    return list(wahl)


def _weich(koerper, wahl, mass, wie):
    k = koerper if isinstance(koerper, cq.Workplane) else cq.Workplane(obj=koerper)
    if mass <= 0:
        return k
    kanten = _kanten(k, wahl)
    if not kanten:
        return k
    s, n = k.val() if len(k.vals()) == 1 else k.combine().val(), len(k.solids().vals())

    def geht(q, l):
        try:
            x = wie(s, q, l)
            return x if x.isValid() and len(x.Solids()) == n and x.Volume() > 0 else None
        except Exception:
            return None
    for q in (mass, mass * .8, mass * .6, mass * .4, mass * .25):
        x = geht(q, kanten)
        if x is not None:
            return cq.Workplane(obj=x)
    for e in kanten[:40]:          # (some of them do not go: then the ones that do)
        x = geht(mass * .5, [e])
        if x is not None:
            return cq.Workplane(obj=x)
    return k


def rund(koerper, kanten='', r=1.0):
    """rounds edges: kanten as in cq ('|Z', '>Z', '' for all of them). It takes the biggest radius up to r that the part allows, and leaves it as it is when none goes"""
    return _weich(koerper, kanten, float(r), lambda s, q, l: s.fillet(q, l))


def fase(koerper, kanten='', f=0.6):
    """bevels edges, in the same way"""
    return _weich(koerper, kanten, float(f), lambda s, q, l: s.chamfer(q, None, l))


NAMEN = dict(drehform=drehform, gewinde=gewinde, schrift=schrift, waben=waben, rund=rund, fase=fase)

# -*- coding: utf-8 -*-
"""Mill circuit boards: Gerber + drill file → folder with 01 isolate, 02 drill, 03 outline, on the Carvera Air.

    python -I -m vibemill.cam.job platine <auftrag.json> <ausgabe-ordner>

Input (package from vibeFab, read only): fraesen.json (kupferseite, gespiegelt, …), gerber/*-B_Cu.g* or
*-F_Cu.g*, gerber/*-Edge_Cuts.g*, bohren/*.drl. Single-sided: the other copper layer must have no traces.

Setup on the mill: copper side up on a carrier board (≥ 2 mm, scrap MDF/plywood), both glued over the full area, corner at front left in the L-angle (anchor 1). B.Cu is viewed from below, so X is mirrored. The board sits
RAND mm from the plate corner (vibeFab: "board + 10 mm per side"). Z0 = copper top at the probe point.

Cutting values: Makera wiki "Speeds & Feeds", PCB column: engraving bit 0.2 × 30° (Metal)
RPM 12000 Feed 500 PFeed 200 DOC 0.1; Corn 0.8 and Corn 2 each RPM 12000 Feed 500 PFeed 300 DOC 0.3.

Isolate: path k at distance r_k = b/2 + k·b·(1 − ÜBERLAPP) around the copper (b = bit width in ISO_TIEFE). Where two copper areas are closer than b, the bit does not fit through: error instead of a short circuit. The height map over the
whole plate (board check, z_bezug "oberseite", grid HOEHEN_RASTER) is made by vibemill itself at the start of 01.
Drill: Corn 0.8 for Ø < GROSS_AB, otherwise Corn 2 (in 03 before the outline). Ø larger than the cutter: circle per step-down.
Outline: Corn 2 around the outside, step-down DOC, down to DURCH mm below the board, leave tabs of STEG_DICKE standing.
Check: vibemill/pruefer.py simulates all files and compares with soll.npz (copper islands, holes, board):
no short circuit, no copper damaged, every hole through, outline through except the tabs.
Same input = same bytes.
"""
import json
import math
import time
from pathlib import Path

import numpy as np
from shapely import affinity, contains_xy
from shapely.geometry import LineString, MultiPolygon, Point, Polygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from shapely.strtree import STRtree

from .. import post_carvera
from . import gerber

RAND = 10.0                   # Board distance from the plate corner (per side)
TRAEGER = 2.0                 # Minimum carrier board, in mm
DICKE = 1.6
KUPFER = 0.035
ISO_TIEFE = 0.1               # Makera PCB DOC 0,1
ISO_BAHNEN = 2                # Isolierbreite ≥ 0,4 mm (vibeFab: Abstand ≥ 0,4)
UEBERLAPP = 0.2
DURCH = 0.4                   # How far to cut below the plate (into the carrier)
STEG_DICKE = 0.6
STEG_BREITE = 3.0
GROSS_AB = 1.95               # ab diesem Ø bohrt Corn 2
FAHR_Z = 1.5                  # Travel height between paths (Z0 = copper)
SICHER_Z = 3.0
ANTAST = (6.0, 6.0)           # Z probe point from the plate corner: on the copper edge, at least 3 mm from any cut
HOEHEN_RASTER = 10.0
HOEHEN_RAND = 8.0
PUNKT_ABW = 0.05              # mm: maximum deviation of any measuring point from the flat surface (chips, bubble in the tape)
HOEHEN_TOL = 0.05             # Checker: copper only counts as cut through if a plate 0.05 mm higher would also be cut through
RES_SOLL = 0.05
X_MAX_MITTE, Y_MAX_MITTE = 285.0, 199.3


class PlatinenFehler(ValueError):
    pass


def _schreiben(pfad, text):
    Path(pfad).write_text(text, encoding="utf-8", newline="\n")


def _json(pfad, daten):
    _schreiben(pfad, json.dumps(daten, ensure_ascii=False, indent=1))


def _ascii(s):
    """G-code comments are ASCII only (the post processor rejects anything else)."""
    import unicodedata
    for a, b in (("Ø", "D"), ("×", "x"), ("–", "-"), ("≥", ">="), ("≤", "<="), ("²", "2"), ("°", "Grad"),
                 ("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")


def _zahl(v, n=2):
    s = ("%." + str(n) + "f") % v
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def _wz(d, rolle, typen):
    pflicht = ("id", "name", "typ", "d", "n", "f", "fz", "ap")
    fehlt = [k for k in pflicht if d.get(k) in (None, "")]
    if fehlt:
        raise PlatinenFehler("Fräser für %s unvollständig (%s)" % (rolle, ", ".join(fehlt)))
    if d["typ"] not in typen:
        raise PlatinenFehler("%s: %s ist kein %s" % (rolle, d["name"], " / ".join(typen)))
    if d["typ"] == "v" and not (d.get("winkel") and d.get("spitze")):
        raise PlatinenFehler("%s: Gravierstichel ohne Winkel/Spitze" % rolle)
    return dict(d)


def _eine(ordner, muster, was):
    treffer = sorted(p for m in muster for p in ordner.glob(m))
    if not treffer:
        raise PlatinenFehler("%s fehlt im Paket (%s)" % (was, ", ".join(muster)))
    return treffer


def _flaechen(g):
    if g.is_empty:
        return []
    return list(g.geoms) if isinstance(g, MultiPolygon) else [g]


def _linien(g):
    if g.is_empty:
        return []
    if g.geom_type == "LineString":
        return [g]
    if g.geom_type in ("MultiLineString", "GeometryCollection"):
        return [x for t in g.geoms for x in _linien(t)]
    if g.geom_type == "LinearRing":
        return [LineString(g.coords)]
    return []


# ------------------------------------------------------------------------------------------ Bahnen
class Bahn:
    """Commands for post_carvera (cmd, {X, Y, Z, F}); remembers the position."""

    def __init__(self):
        self.befehle = []
        self.pos = None
        self.laenge = 0.0

    def g0(self, **p):
        self.befehle.append(("G0", {k: round(v, 4) for k, v in p.items()}))
        self._setzen(p)

    def g1(self, f, **p):
        q = {k: round(v, 4) for k, v in p.items()}
        if self.pos is not None and all(k in self.pos for k in "XY"):
            self.laenge += math.hypot(q.get("X", self.pos["X"]) - self.pos["X"], q.get("Y", self.pos["Y"]) - self.pos["Y"])
        q["F"] = float(f)
        self.befehle.append(("G1", q))
        self._setzen(p)

    def _setzen(self, p):
        self.pos = dict(self.pos or {})
        self.pos.update({k: round(v, 4) for k, v in p.items()})

    def hoch(self):
        if self.pos is None or self.pos.get("Z") is None or self.pos["Z"] < FAHR_Z:
            self.g0(Z=FAHR_Z)

    def hin(self, x, y):
        self.hoch()
        self.g0(X=x, Y=y)


def _reihenfolge(pfade, start=(0.0, 0.0)):
    """Nearest neighbor; closed paths start at the nearest point. pfade: lists of (x, y)."""
    rest = [list(p) for p in pfade]
    out, pos = [], start
    while rest:
        best, bi, bk, brev = None, -1, 0, False
        for i, p in enumerate(rest):
            zu = len(p) > 2 and math.dist(p[0], p[-1]) < 1e-6
            if zu:
                for k, q in enumerate(p[:-1]):
                    d = math.dist(pos, q)
                    if best is None or d < best - 1e-9:
                        best, bi, bk, brev = d, i, k, False
            else:
                for k, rev in ((0, False), (len(p) - 1, True)):
                    d = math.dist(pos, p[k])
                    if best is None or d < best - 1e-9:
                        best, bi, bk, brev = d, i, 0, rev
        p = rest.pop(bi)
        if len(p) > 2 and math.dist(p[0], p[-1]) < 1e-6:
            p = p[bk:-1] + p[:bk] + [p[bk]]
        elif brev:
            p = p[::-1]
        out.append(p)
        pos = p[-1]
    return out


def isolieren(kupfer, platte, w):
    """Returns (paths per pass, width b, distances r_k)."""
    a = math.radians(float(w["winkel"]) / 2.0)
    b = float(w["spitze"]) + 2.0 * ISO_TIEFE * math.tan(a)
    radien = [b / 2.0 + k * b * (1.0 - UEBERLAPP) for k in range(ISO_BAHNEN)]
    pfade = []
    for r in radien:
        ring = kupfer.buffer(r, quad_segs=8).boundary
        for ls in _linien(ring.intersection(platte)):
            ls = ls.simplify(0.003)
            pts = [(round(x, 4), round(y, 4)) for x, y in ls.coords]
            if len(pts) >= 2 and ls.length > 0.05:
                pfade.append(pts)
    return pfade, b, radien


def zu_eng(inseln, b):
    """Copper islands closer together than b (the engraving bit does not fit through) → [(distance, x, y)]."""
    baum = STRtree(inseln)
    out = []
    for i, p in enumerate(inseln):
        for j in baum.query(p.buffer(b)):
            j = int(j)
            if j <= i:
                continue
            d = p.distance(inseln[j])
            if d < b - 1e-4:
                from shapely.ops import nearest_points
                a_, b_ = nearest_points(p, inseln[j])
                out.append((round(d, 3), round((a_.x + b_.x) / 2, 2), round((a_.y + b_.y) / 2, 2)))
    return sorted(out)


def _kreis(x, y, r, n_min=12):
    n = max(n_min, int(math.ceil(2 * math.pi * r / 0.05)))
    return [(x + r * math.cos(2 * math.pi * k / n), y + r * math.sin(2 * math.pi * k / n)) for k in range(1, n + 1)]


def bohren(bahn, loecher, w, z_ende, start):
    """Holes (x, y, d) with cutter w: plunge per step, rings for diameters larger than the cutter, retract to clear chips."""
    D, ap = float(w["d"]), float(w["ap"])
    stufen = []
    z = 0.0
    while z > z_ende + 1e-9:
        z = max(z_ende, z - ap)
        stufen.append(round(z, 4))
    reihe =[q[0] for q in _reihenfolge([[(lx, ly)] for lx, ly, _ in loecher], start)]
    dm = {(round(lx, 4), round(ly, 4)): ld for lx, ly, ld in loecher}
    for x, y in reihe:
        d = dm[(round(x, 4), round(y, 4))]
        r = (d - D) / 2.0
        radien = []
        rr = r
        while rr > 0.01:
            radien.append(rr)
            if rr - D / 2.0 <= 0.0:
                break
            rr -= 0.8 * D
        bahn.hin(x, y)
        vorher = 0.0
        for z in stufen:
            if vorher < 0:
                bahn.g0(Z=round(vorher + 0.1, 4))           # back into the hole (the post processor turns this into a feed move)
            bahn.g1(w["fz"], Z=z)
            for rr in radien:
                bahn.g1(w["f"], X=x + rr, Y=y)
                for px, py in _kreis(x, y, rr):
                    bahn.g1(w["f"], X=px, Y=py)
                bahn.g1(w["f"], X=x, Y=y)
            bahn.g0(Z=0.5)                                   # Clear chips
            vorher = z
        bahn.hoch()
    return reihe[-1] if reihe else start


def stege_setzen(ring, n, breite):
    """Mitten der Stege entlang des Rings (gleich verteilt, halber Abstand vom Anfang) → [(s_von, s_bis)]."""
    L = ring.length
    return [((k + 0.5) * L / n - breite / 2.0, (k + 0.5) * L / n + breite / 2.0) for k in range(n)]


def umriss_fahren(bahn, ring_pts, w, z_ende, steg_oben, stege):
    """Geschlossener Ring, Zustellung ap bis z_ende; in den Steg-Abschnitten nicht tiefer als steg_oben."""
    ap = float(w["ap"])
    stufen = []
    z = 0.0
    while z > z_ende + 1e-9:
        z = max(z_ende, z - ap)
        stufen.append(round(z, 4))
    # Ring with tab boundaries as separate points
    s_pts = [0.0]
    for a, b in zip(ring_pts, ring_pts[1:]):
        s_pts.append(s_pts[-1] + math.dist(a, b))
    grenzen = sorted({g for s in stege for g in s if 0 < g < s_pts[-1]})
    pts = []
    for i, (a, b) in enumerate(zip(ring_pts, ring_pts[1:])):
        pts.append((a, s_pts[i]))
        for g in grenzen:
            if s_pts[i] < g < s_pts[i + 1] - 1e-9:
                t = (g - s_pts[i]) / (s_pts[i + 1] - s_pts[i])
                pts.append(((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t), g))
    pts.append((ring_pts[-1], s_pts[-1]))

    def im_steg(s0, s1):
        m = (s0 + s1) / 2.0
        return any(a <= m <= b for a, b in stege)
    bahn.hin(*ring_pts[0])
    for z in stufen:
        bahn.g1(w["fz"], Z=max(z, steg_oben) if im_steg(-1e-6, 1e-6) else z)
        for (p, s), (q, s2) in zip(pts, pts[1:]):
            zz = max(z, steg_oben) if im_steg(s, s2) else z
            if abs(zz - bahn.pos["Z"]) > 1e-6:
                bahn.g1(w["fz"], Z=zz)                        # senkrecht hoch/runter am Steg
            bahn.g1(w["f"], X=q[0], Y=q[1])
    bahn.hoch()


# ------------------------------------------------------------------------------------------ rechnen
def rechnen(auftrag_pfad, aus):
    t0 = time.time()
    auftrag_pfad = Path(auftrag_pfad)
    a = json.loads(auftrag_pfad.read_text(encoding="utf-8"))
    aus = Path(aus)
    aus.mkdir(parents=True, exist_ok=True)
    paket = auftrag_pfad.parent / a.get("eingabe", "platine")
    fj = json.loads((paket / "fraesen.json").read_text(encoding="utf-8"))
    hinweise, fehler = [], []
    w_iso = _wz(a["werkzeuge"]["isolieren"], "Isolieren", ("v",))
    w_bo = _wz(a["werkzeuge"]["bohren"], "Bohren", ("maiskolben", "flach"))
    w_um = _wz(a["werkzeuge"]["umriss"], "Umriss", ("maiskolben", "flach"))

    seite = str(fj.get("kupferseite") or "B.Cu")
    if seite not in ("B.Cu", "F.Cu"):
        raise PlatinenFehler("kupferseite „%s“: nur B.Cu oder F.Cu" % seite)
    spiegeln = seite == "B.Cu"
    if "gespiegelt" in fj and bool(fj["gespiegelt"]) != spiegeln:
        raise PlatinenFehler("gespiegelt = %s passt nicht zu kupferseite %s (B.Cu wird von unten gefräst = gespiegelt)"
                             % (fj["gespiegelt"], seite))
    g_ordner = paket / "gerber"
    kenn = "B_Cu" if spiegeln else "F_Cu"
    andere = "F_Cu" if spiegeln else "B_Cu"
    kupfer_datei = _eine(g_ordner, ["*-%s.g*" % kenn], "Kupfer %s" % seite)[0]
    umriss_datei = _eine(g_ordner, ["*-Edge_Cuts.g*"], "Umriss (Edge_Cuts)")[0]
    bohr_dateien = _eine(paket / "bohren", ["*.drl"], "Bohrdatei")
    k = gerber.lesen(kupfer_datei.read_text(encoding="utf-8", errors="replace"))
    for f in sorted(g_ordner.glob("*-%s.g*" % andere)):
        o = gerber.lesen(f.read_text(encoding="utf-8", errors="replace"))
        if o["leiterbahnen"]:
            raise PlatinenFehler("%s hat %d Leiterbahnen: einseitig fräsbar ist nur, wenn alle Bahnen auf %s liegen"
                                 % (f.name, o["leiterbahnen"], seite))
    platte_g = gerber.umriss(umriss_datei.read_text(encoding="utf-8", errors="replace"))
    loecher_g = []
    for f in bohr_dateien:
        loecher_g += gerber.bohrungen(f.read_text(encoding="utf-8", errors="replace"))

    # ---- mirror and place on the plate
    gx0, gy0, gx1, gy1 = platte_g.bounds
    W, H = gx1 - gx0, gy1 - gy0
    m = [-1.0, 0.0, 0.0, 1.0, RAND + gx1, RAND - gy0] if spiegeln else [1.0, 0.0, 0.0, 1.0, RAND - gx0, RAND - gy0]

    def tr(g):
        return affinity.affine_transform(g, m)
    kupfer = tr(k["flaeche"]).buffer(0)
    platine = orient(tr(platte_g).buffer(0), 1.0)
    loecher = sorted({(round(m[0] * x + m[4], 4), round(y + m[5], 4), round(d, 4)) for x, y, d in loecher_g})
    L_min, B_min = W + 2 * RAND, H + 2 * RAND
    pm = a.get("platte_mm")
    L, B = (float(pm[0]), float(pm[1])) if pm else (round(L_min, 2), round(B_min, 2))
    if L < L_min - 1e-6 or B < B_min - 1e-6:
        raise PlatinenFehler("Platte %s × %s mm ist zu klein: gebraucht mindestens %s × %s (Platine %s × %s + %s mm je Seite)"
                             % (_zahl(L), _zahl(B), _zahl(L_min), _zahl(B_min), _zahl(W), _zahl(H), _zahl(RAND, 0)))
    dicke = float(a.get("dicke_mm") or DICKE)
    traeger = float(a.get("traeger_mm") or TRAEGER)
    T = dicke + traeger
    z_durch = -(dicke + DURCH)
    if DURCH > traeger - 0.5:
        raise PlatinenFehler("Trägerbrett %s mm ist zu dünn (Durchschnitt %s mm tief hinein)" % (_zahl(traeger), _zahl(DURCH)))
    if RAND + W + w_um["d"] > X_MAX_MITTE or RAND + H + w_um["d"] > Y_MAX_MITTE:
        raise PlatinenFehler("Die Platine reicht über den Verfahrweg (Fräsermitte X ≤ %g, Y ≤ %g ab Anker 1)"
                             % (X_MAX_MITTE, Y_MAX_MITTE))

    # ---- check what is to be milled
    inseln = _flaechen(kupfer)
    if not inseln:
        raise PlatinenFehler("Auf %s ist kein Kupfer" % kupfer_datei.name)
    raus = kupfer.difference(platine.buffer(0.01))
    if raus.area > 0.01:
        fehler.append("Kupfer ragt über den Umriss (%.2f mm²)" % raus.area)
    eng = zu_eng(inseln, float(w_iso["spitze"]) + 2 * ISO_TIEFE * math.tan(math.radians(float(w_iso["winkel"]) / 2)))
    for d_, x_, y_ in eng[:5]:
        fehler.append("Kupfer zu eng bei X%.2f Y%.2f: %s mm Abstand, der Stichel schneidet breiter – Kurzschluss" % (
            x_, y_, _zahl(d_, 3)))
    klein, gross = [], []
    for x, y, d in loecher:
        if not platine.buffer(-d / 2).contains(Point(x, y)):
            fehler.append("Bohrung Ø %s bei X%.2f Y%.2f liegt nicht ganz in der Platine" % (_zahl(d), x, y))
        if d < float(w_bo["d"]) - 0.05:
            fehler.append("Bohrung Ø %s bei X%.2f Y%.2f ist kleiner als der Fräser (%s)" % (_zahl(d), x, y, _zahl(w_bo["d"])))
        (gross if d >= GROSS_AB else klein).append((x, y, d))
    for x, y, d in gross:
        if d < float(w_um["d"]) - 0.05:
            fehler.append("Bohrung Ø %s ist kleiner als %s" % (_zahl(d), w_um["name"]))

    # ---- Bahnen
    pfade_iso, b_iso, radien = isolieren(kupfer, platine, w_iso)
    iso = Bahn()
    pos = (0.0, 0.0)
    for p in _reihenfolge(pfade_iso, pos):
        iso.hin(*p[0])
        iso.g1(w_iso["fz"], Z=-ISO_TIEFE)
        for q in p[1:]:
            iso.g1(w_iso["f"], X=q[0], Y=q[1])
        iso.hoch()
        pos = p[-1]
    bo = Bahn()
    if klein:
        bohren(bo, klein, w_bo, z_durch, (0.0, 0.0))
    um = Bahn()
    ende = bohren(um, gross, w_um, z_durch, (0.0, 0.0)) if gross else (0.0, 0.0)
    del ende
    R_um = float(w_um["d"]) / 2.0
    weg_um = orient(platine.buffer(R_um, quad_segs=8), -1.0)     # W21 climb milling: outside clockwise, cutouts counterclockwise
    stege_alle = []
    ringe = []
    for innen in weg_um.interiors:                           # Ausschnitte zuerst (Kontur innen, im Uhrzeigersinn)
        ringe.append(("innen", list(LineString(innen.coords).coords)[::1]))
    aussen = list(weg_um.exterior.coords)
    i0 = min(range(len(aussen) - 1), key=lambda i: (aussen[i][0] + aussen[i][1], aussen[i][0]))
    aussen = aussen[i0:-1] + aussen[:i0] + [aussen[i0]]
    ringe.append(("aussen", aussen))
    steg_oben = round(-dicke + STEG_DICKE, 4)
    for art, pts in ringe:
        ring = LineString(pts)
        n = 2 if art == "innen" or ring.length < 60 else 4 if ring.length < 300 else 6
        st = stege_setzen(ring, n, STEG_BREITE + 2 * R_um)
        for a_, b_ in st:
            mp = ring.interpolate((a_ + b_) / 2.0)
            stege_alle.append((round(mp.x, 3), round(mp.y, 3)))
        umriss_fahren(um, [(round(x, 4), round(y, 4)) for x, y in pts], w_um, z_durch, steg_oben, st)

    # ---- Probe point (S02: at least 3 mm from any cut; vibemill only starts at least 5 mm from the plate edge, with 1 mm clearance,
    # since X 5 / Y 5 sat exactly on the limit and failed due to rounding). Edge corners first, then the midpoints.
    schnitte = unary_union([LineString(p).buffer(b_iso / 2) for p in pfade_iso if len(p) >= 2]
                           + [Point(x, y).buffer(d / 2) for x, y, d in loecher]
                           + [LineString(pts).buffer(R_um) for _, pts in ringe])
    kand = [ANTAST, (ANTAST[0], B - ANTAST[1]), (L - ANTAST[0], ANTAST[1]), (L - ANTAST[0], B - ANTAST[1]),
            (round(L / 2, 1), ANTAST[1]), (ANTAST[0], round(B / 2, 1))]
    P = next((q for q in kand if Point(q).distance(schnitte) >= 3.0), ANTAST)
    abstand_P = Point(P).distance(schnitte)
    if abstand_P < 3.0 - 1e-6 or not (5.5 <= P[0] <= L - 5.5 and 5.5 <= P[1] <= B - 5.5):
        fehler.append("Keine Antaststelle ≥ 3 mm von jedem Schnitt (S02) und ≥ 5,5 mm vom Rand: Platte größer wählen")

    # ---- Dateien
    nummern = {w_iso["id"]: 1, w_bo["id"]: 2, w_um["id"]: 3}
    plan = [("isolieren", "Isolieren: %d Bahnen um das Kupfer, %s mm tief (Stichel %s mm breit)"
             % (ISO_BAHNEN, _zahl(ISO_TIEFE), _zahl(b_iso, 3)), w_iso, iso)]
    if klein:
        plan.append(("bohren", "Bohren: %d Löcher Ø %s mit %s" % (len(klein), " / ".join(_zahl(d) for d in sorted({d for _, _, d in klein})),
                                                                 w_bo["name"]), w_bo, bo))
    plan.append(("umriss", "Umriss%s mit %d Haltestegen (%s mm stark)" % (
        " und %d Löcher Ø %s" % (len(gross), " / ".join(_zahl(d) for d in sorted({d for _, _, d in gross}))) if gross else "",
        len(stege_alle), _zahl(STEG_DICKE)), w_um, um))
    titel = a.get("titel") or "Platine %s" % fj.get("platine", "")
    dateien = []
    for nr, (kurz, text, w, bahn) in enumerate(plan, 1):
        name = "%02d_%s.nc" % (nr, kurz)
        if not bahn.befehle:
            fehler.append("%s: keine Bahnen" % name)
            continue
        ab = [{"typ": "fraesen", "titel": kurz.capitalize(), "werkzeug": nummern[w["id"]], "werkzeug_name": _ascii(w["name"]),
               "drehzahl": int(w["n"]), "vorschub": float(w["f"]), "eintauchen": float(w["fz"]), "sicher_z": SICHER_Z,
               "befehle": bahn.befehle}]
        kopf = [_ascii("%s - %s" % (titel, text)),
                "erzeugt von der vibemill-App (vibemill.cam.platine) - nicht von Hand aendern",
                "Platte %s x %s x %s auf Traeger >= %s, Platine %s x %s bei X%s Y%s, %s" % (
                    _zahl(L), _zahl(B), _zahl(dicke), _zahl(traeger), _zahl(W), _zahl(H), _zahl(RAND), _zahl(RAND),
                    "gespiegelt (Kupfer unten = B.Cu)" if spiegeln else "nicht gespiegelt (F.Cu)")]
        _schreiben(aus / name, post_carvera.gcode(kopf, ab, sicher_z_ende=SICHER_Z + 7.0))
        dateien.append((name, text, w, bahn))
    nc_namen = [d[0] for d in dateien]

    # ---- Target values for the checker
    nx, ny = int(math.ceil(L / RES_SOLL)), int(math.ceil(B / RES_SOLL))
    xs = (np.arange(nx) + 0.5) * RES_SOLL
    ys = (np.arange(ny) + 0.5) * RES_SOLL
    X, Y = np.meshgrid(xs, ys)
    netz = np.zeros((ny, nx), dtype=np.int16)
    for i, p in enumerate(inseln, 1):
        bx0, by0, bx1, by1 = p.bounds
        sx = slice(max(0, int(bx0 / RES_SOLL) - 1), min(nx, int(bx1 / RES_SOLL) + 2))
        sy = slice(max(0, int(by0 / RES_SOLL) - 1), min(ny, int(by1 / RES_SOLL) + 2))
        drin = contains_xy(p, X[sy, sx], Y[sy, sx])
        netz[sy, sx][drin] = i
    in_platine = contains_xy(platine, X, Y)
    np.savez_compressed(aus / "soll.npz", netz=netz, platine=in_platine, gx0=0.0, gy0=0.0, res=RES_SOLL,
                        loecher=np.array(loecher, dtype=np.float64).reshape(-1, 3),
                        stege=np.array(stege_alle, dtype=np.float64).reshape(-1, 2))
    spec = {"datei": ", ".join(nc_namen), "rohteil": [0.0, L, 0.0, B, -T, 0.0], "durch_z": z_durch - 0.01,
            "werkzeuge": {str(nummern[w["id"]]): _pruef_wz(w) for w in (w_iso, w_bo, w_um)},
            "platine": {"npz": "soll.npz", "kupfer_mm": KUPFER, "dicke_mm": dicke, "hoehen_tol_mm": HOEHEN_TOL,
                        "iso_tiefe_mm": ISO_TIEFE, "steg_oben": steg_oben, "steg_breite_mm": STEG_BREITE,
                        "umriss_fraeser_mm": float(w_um["d"])}}
    _json(aus / "pruefung.json", spec)
    pruef = pruefen(aus, nc_namen, spec)

    # ---- Bilder, Anleitung, Mappe
    from ..app import bahn as zeitmodell
    infos = {n: zeitmodell.lesen(aus / n) for n in nc_namen}
    punkte = hoehen_punkte(L, B)
    bilder_zeichnen(aus, L, B, platine, kupfer, pfade_iso, loecher, ringe, stege_alle, P, punkte, spiegeln)
    projekt = str(a.get("projekt") or fj.get("projekt") or "Platine")
    einrichten, md = anleitung(a, fj, dateien, infos, nummern, P, (L, B, dicke, traeger), (W, H), spiegeln, pruef,
                               hinweise, b_iso, punkte, len(stege_alle), klein, gross, projekt)
    _json(aus / "einrichten.json", einrichten)
    _schreiben(aus / "EINRICHTEN.md", md)
    _json(aus / "mappe.json", {"name": a.get("name"), "titel": titel,
                               "material": "Kupferkaschierte Platte FR4/FR1 einseitig %s × %s × %s mm auf Trägerbrett ≥ %s mm"
                                           % (_zahl(L), _zahl(B), _zahl(dicke), _zahl(traeger)),
                               "beschreibung": "Platine aus %s mit der vibemill-App gerechnet" % kupfer_datei.name,
                               "bits": {str(t): fid for fid, t in sorted(nummern.items(), key=lambda kv: kv[1])
                                        if any(d[2]["id"] == fid for d in dateien)}})
    erg = {"ok": not fehler and pruef["ok"], "fehler": fehler + pruef["fehler"][:20], "hinweise": hinweise,
           "dateien": nc_namen, "pruefung": pruef, "antaststelle": list(P), "platine_mm": [round(W, 3), round(H, 3)],
           "lage_in_platte": [RAND, RAND], "platte_mm": [L, B], "dicke_mm": dicke, "traeger_mm": traeger,
           "gespiegelt": spiegeln, "kupferseite": seite, "inseln": len(inseln), "iso_breite_mm": round(b_iso, 4),
           "iso_abstaende_mm": [round(r, 4) for r in radien], "abstand_min_mm": round(min(
               (inseln[i].distance(inseln[j]) for i in range(len(inseln)) for j in range(i + 1, len(inseln))), default=0.0), 3),
           "bohrungen": {_zahl(d): sum(1 for _, _, e in loecher if e == d) for d in sorted({d for _, _, d in loecher})},
           "stege": len(stege_alle), "hoehenkarte_punkte": len(punkte),
           "laufzeit_min": round(sum(i["dauer_s"] for i in infos.values()) / 60.0, 1),
           "sekunden": round(time.time() - t0, 1)}
    _json(aus / "ergebnis.json", erg)
    return erg


def _pruef_wz(w):
    out = {"typ": "v" if w["typ"] == "v" else "flach", "d": float(w["d"]), "n": int(w["n"]), "f": float(w["f"]),
           "fz": float(w["fz"])}
    if w["typ"] == "v":
        out.update({"winkel": float(w["winkel"]), "spitze": float(w["spitze"])})
    return out


def hoehen_punkte(L, B):
    """Like app/brettcheck.brett_punkte (grid, edge), only for the image and the instructions; at start vibemill computes
    the points itself (with travel range and probe exclusion zone)."""
    x0, x1, y0, y1 = HOEHEN_RAND, L - HOEHEN_RAND, HOEHEN_RAND, B - HOEHEN_RAND
    nx = max(2, int(round((x1 - x0) / HOEHEN_RASTER)) + 1)
    ny = max(2, int(round((y1 - y0) / HOEHEN_RASTER)) + 1)
    return [(x0 + (x1 - x0) * i / (nx - 1), y0 + (y1 - y0) * j / (ny - 1)) for j in range(ny) for i in range(nx)]


def pruefen(aus, nc_namen, spec):
    from ..pruefer import Pruefer
    import os
    alt = Path.cwd()
    os.chdir(aus)
    try:
        p = Pruefer(spec)
        for n in nc_namen:
            vor = len(p.fehler)
            p.lauf(n)
            p.fehler[vor:] = ["%s: %s" % (n, f) for f in p.fehler[vor:]]
        p.vergleich_platine()
        p.bild_platine("pruefung.png")
        zeilen = ["Dateien: %s" % ", ".join(nc_namen), "Laufzeit (Prüfer, ohne Wechsel): %.1f min" % p.zeit_min]
        zeilen += ["  %s: %s" % (k, v) for k, v in p.bericht_vergleich.items()]
        zeilen += ["HINWEIS %s" % h for h in p.hinweise[:10]]
        zeilen += ["FEHLER %s" % f for f in p.fehler[:60]]
        zeilen.append("ERGEBNIS: %s" % ("OK" if not p.fehler else "FEHLER %d" % len(p.fehler)))
        _schreiben("pruefung.txt", "\n".join(zeilen) + "\n")
        return {"ok": not p.fehler, "fehler": p.fehler[:60], "hinweise": p.hinweise[:10],
                "vergleich": {k: (v if isinstance(v, (int, float, str)) else str(v)) for k, v in p.bericht_vergleich.items()},
                "ergebnis": "OK" if not p.fehler else "FEHLER %d" % len(p.fehler)}
    finally:
        os.chdir(alt)


def bilder_zeichnen(aus, L, B, platine, kupfer, pfade_iso, loecher, ringe, stege, P, punkte, spiegeln):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Polygon as MPoly, Rectangle

    def flaeche(ax, g, **k):
        for p in _flaechen(g):
            ax.add_patch(MPoly(np.array(p.exterior.coords), closed=True, **k))
            for r in p.interiors:
                ax.add_patch(MPoly(np.array(r.coords), closed=True, fc="white", ec="none"))
    # Aufspannen
    fig, ax = plt.subplots(figsize=(8, 8 * (B + 26) / (L + 26)), dpi=110)
    ax.add_patch(Rectangle((0, 0), L, B, fc="#d9a36b", ec="#6b4a2b", lw=1.2))
    flaeche(ax, platine, fc="none", ec="#333", lw=1.0, ls="--")
    ax.plot([-6, -6, L * 0.5], [B * 0.7, -6, -6], "-", color="#2a6fd6", lw=6, solid_capstyle="butt")
    ax.text(-4, -9, "L-Winkel / Anker 1", color="#2a6fd6", fontsize=9, va="top")
    ax.plot([q[0] for q in punkte], [q[1] for q in punkte], "+", color="#555", ms=6)
    ax.plot([P[0]], [P[1]], "o", ms=12, mfc="#e3342f", mec="white", mew=2)
    ax.annotate("Antaststelle X %s / Y %s" % (_zahl(P[0]), _zahl(P[1])), P, xytext=(10, 8), textcoords="offset points",
                color="#e3342f", fontsize=10, weight="bold")
    ax.set_xlim(-12, L + 8)
    ax.set_ylim(-14, B + 8)
    ax.set_aspect("equal")
    ax.set_title("Aufspannen: Platte %s × %s, Kupfer oben%s; + = Höhenkarte (%d Punkte)" % (
        _zahl(L), _zahl(B), ", Platine gespiegelt" if spiegeln else "", len(punkte)), fontsize=10)
    fig.tight_layout()
    fig.savefig(Path(aus) / "aufspannung.png")
    plt.close(fig)
    # Bahnen
    fig, ax = plt.subplots(figsize=(10, 10 * (B + 4) / (L + 4)), dpi=120)
    ax.add_patch(Rectangle((0, 0), L, B, fc="#efe6d6", ec="#999", lw=0.8))
    flaeche(ax, kupfer, fc="#d08a3c", ec="none")
    for p in pfade_iso:
        a_ = np.array(p)
        ax.plot(a_[:, 0], a_[:, 1], "-", color="#1d4ed8", lw=0.5)
    for _, pts in ringe:
        a_ = np.array(pts)
        ax.plot(a_[:, 0], a_[:, 1], "-", color="#111", lw=1.0)
    for x, y, d in loecher:
        ax.add_patch(plt.Circle((x, y), d / 2, fc="#222", ec="none"))
    for x, y in stege:
        ax.plot([x], [y], "s", ms=7, mfc="#e3342f", mec="white")
    ax.set_xlim(-2, L + 2)
    ax.set_ylim(-2, B + 2)
    ax.set_aspect("equal")
    ax.set_title("Bahnen: blau Isolieren, schwarz Umriss, rot Haltestege (Sicht von oben auf das Kupfer)", fontsize=10)
    fig.tight_layout()
    fig.savefig(Path(aus) / "platine.png")
    plt.close(fig)


def anleitung(a, fj, dateien, infos, nummern, P, platte, plat, spiegeln, pruef, hinweise, b_iso, punkte, n_stege,
              klein, gross, projekt):
    L, B, dicke, traeger = platte
    W, H = plat
    titel = a.get("titel") or "Platine"
    blaetter = {}
    md = ["# %s" % titel, "",
          "Gerechnet von der vibemill-App ohne KI aus dem Paket von vibeFab (%s). Gleiche Eingabe gibt gleiche "
          "Dateien." % fj.get("platine", ""), "",
          "## Material", "",
          "- Kupferkaschierte Platte FR4 oder FR1, **einseitig**, %s mm, mindestens **%s × %s mm** (Platine %s × %s + %s mm "
          "je Seite). Größer geht auch: die Ecke vorne links zählt." % (_zahl(dicke), _zahl(L), _zahl(B), _zahl(W), _zahl(H),
                                                                        _zahl(RAND, 0)),
          "- Trägerbrett darunter: Rest-MDF oder Sperrholz, mindestens %s mm, mindestens so groß wie die Platte. Bohren und "
          "Umriss gehen %s mm tief hinein – nie ins Bett." % (_zahl(traeger), _zahl(DURCH)),
          "- Kupfer vorher sauber (Isopropanol), keine Fingerabdrücke: die Probe tastet auf dem Kupfer.", "",
          "## Aufspannen", "",
          "- Platte mit dünnem Doppelklebeband **vollflächig** auf den Träger, Träger ebenso aufs Bett. Keine Blasen: "
          "0,05 mm Buckel stören schon (Isolieren ist nur %s mm tief)." % _zahl(ISO_TIEFE),
          "- **Kupferseite nach oben**, Ecke vorne links bündig in den L-Winkel (Anker 1). %s" % (
              "Die Platine ist gespiegelt gerechnet: Bahnen auf der Unterseite (B.Cu), Bauteile kommen später von der "
              "anderen Seite." if spiegeln else "Nicht gespiegelt (F.Cu)."),
          "- Antaststelle **X %s / Y %s** auf dem Kupferrand; sie bleibt für alle Dateien dieselbe." % (_zahl(P[0]), _zahl(P[1])),
          "- Höhenkarte: beim Start von 01 fragt vibemill nach der Probe und tastet die Platte an %d Punkten ab (Raster "
          "%s mm). Die Bahn folgt der Oberfläche; weicht ein Punkt mehr als %s mm von der glatten Fläche ab (Span, Blase), "
          "stoppt vibemill vorher." % (len(punkte), _zahl(HOEHEN_RASTER, 0), _zahl(PUNKT_ABW)),
          "", "![Aufspannen](aufspannung.png)", "", "![Bahnen](platine.png)", "", "## Fräser", ""]
    werkzeug_je = {d[0]: d[2] for d in dateien}
    for fid, t in sorted(nummern.items(), key=lambda kv: kv[1]):
        w = next((d[2] for d in dateien if d[2]["id"] == fid), None)
        if w is not None:
            md.append("- **T%d %s** – %s Dose, Etikett „%s“. %s" % (t, w["name"], (w.get("dose") or "?").upper(),
                                                                     w.get("etikett", ""), w.get("erkennung", "")))
    md += ["", "Vor jedem Wechsel fragt die Fräse (M493.2 T-1) – erst bestätigen, wenn der richtige Fräser steckt.",
           "", "## Dateien", ""]
    danach_je = {"isolieren": "Das Kupfer ist in Inseln getrennt. Prüfen: kein Kupferfaden zwischen den Bahnen "
                              "(Lupe; im Zweifel mit dem Multimeter Durchgang messen).",
                 "bohren": "Alle kleinen Löcher sind durch.",
                 "umriss": "Die Platine hängt nur noch an %d Stegen: mit Cutter einritzen und herausbrechen, Kante mit "
                           "Schleifpapier (400er, nass) entgraten – FR4-Staub nicht einatmen." % n_stege}
    for nr, (n, text, w, _) in enumerate(dateien, 1):
        info = infos[n]
        t = nummern[w["id"]]
        mn = info["g1_min"]
        ox, oy = round(P[0] - mn[0], 3), round(P[1] - mn[1], 3)
        kurz = n[3:-3]
        blatt = {"stock": [L, B, round(dicke + traeger, 3)], "origin": "Anchor 1, X 0 / Y 0",
                 "z_probe": "Relative to Path Origin: X %s / Y %s → Antaststelle X %s / Y %s ab Plattenecke (Kupfer)"
                            % (_zahl(ox, 3), _zahl(oy, 3), _zahl(P[0]), _zahl(P[1])),
                 "z_probe_versatz": [ox, oy], "antaststelle": list(P),
                 "leveling": "aus – vibemill tastet die Höhenkarte selbst (Brett-Check)" if kurz == "isolieren" else "aus",
                 "winkel": "bleibt dran (alle Bahnen ≥ 8 mm entfernt)", "werkzeug": t,
                 "laufzeit_min": round(info["dauer_s"] / 60.0, 1), "danach": danach_je.get(kurz, ""),
                 "aufspannung": "A", "quelle": "vibemill-App (Platine)"}
        if kurz == "isolieren":
            blatt["genau"] = True
            blatt["z_bezug"] = {"art": "oberseite", "raster_mm": HOEHEN_RASTER, "brett_rand_mm": HOEHEN_RAND,
                                "punkt_abw_mm": PUNKT_ABW, "grenze_mm": 0.5}
        blaetter[n] = blatt
        md += ["### %d. %s" % (nr, n), "", "- %s" % text,
               "- Fräser: **T%d %s**, %s Dose" % (t, w["name"], (w.get("dose") or "?").upper()),
               "- Z: %s" % ("Probe fragt, Höhenkarte, dann Z an der Antaststelle" if kurz == "isolieren" else
                            "aus der ersten Antastung übernehmen (Platte nicht bewegen)"),
               "- Schnittwerte: %s/min, Vorschub %s, Eintauchen %s mm/min (Makera-Wiki, Spalte PCB)" % (
                   int(w["n"]), _zahl(w["f"], 0), _zahl(w["fz"], 0)),
               "- Laufzeit etwa %s min (vibemill-Zeitmodell)" % _zahl(blatt["laufzeit_min"], 1),
               "- Danach: %s" % blatt["danach"], ""]
    md += ["## Prüfung", "",
           "Alle Dateien nacheinander simuliert und mit dem Kupferbild verglichen (Prüfer): **%s**." % pruef["ergebnis"], ""]
    md += ["- %s: %s" % (k, v) for k, v in pruef["vergleich"].items()]
    md += ["", "![Simulation](pruefung.png)", ""]
    if hinweise:
        md += ["## Hinweise", ""] + ["- %s" % h for h in hinweise] + [""]
    md += ["## Sicherheit", "", "- Brille, Staubhaube zu, Sauger an (FR4-Staub ist Glasfaser). Nicht in die Maschine greifen.", ""]
    from ..app.mappen import CHECKLISTE
    return {"stock": [L, B, round(dicke + traeger, 3)], "dateien": blaetter, "antaststelle": list(P),
            "checkliste": CHECKLISTE, "modus": "platine", "projekt": projekt}, "\n".join(md)

"""Rotate G-code in the plane (needed when re-measured towers show a rotation error, not just an offset).

The Carvera firmware has no G68 (coordinate rotation). So vibemill writes a rotated copy of the .nc:
each X/Y point p becomes R(θ)·(p − c) + c (c = center of rotation, work coordinates of the file). The offset is applied
as before via the zero point (G10 L2). Only unambiguous content is rotated:
- G0/G1 and drilling cycles (G81 …): points. G91 with X/Y is rejected by vibemill (bahn.lesen only computes absolute).
- G2/G3 in the XY plane (G17): end point as a point, I/J as a vector (G91.1) or a point (G90.1); R is kept.
- G53 (machine coordinates) is left unchanged.
Rejected (error): 4th axis (A/B/C), arcs in G18/G19, G28/G30/G92/G10 with X/Y, M commands with X/Y (probe …),
G38 with X/Y, variables and expressions (# or [), a first move without X or Y.
Line count and line numbers stay the same (vibemill maps runtime to lines by line number); the note about the
rotation is a comment on the last line. Comments are kept as they are.
"""
import math
import re

_WORT = re.compile(r"([A-Za-z])\s*([-+]?\d*\.?\d+)")
_KLAMMER = re.compile(r"\([^)]*\)")


class Fehler(ValueError):
    pass


def _zahl(v):
    s = ("%.4f" % v).rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def _maske(zeile):
    """Replace comments with spaces (same length) so word positions still match the line."""
    m = _KLAMMER.sub(lambda x: " " * len(x.group()), zeile)
    i = m.find(";")
    return m if i < 0 else m[:i] + " " * (len(m) - i)


def _g_ist(v, soll):
    return abs(v - soll) < 1e-6


def punkt(x, y, grad, drehpunkt):
    """Ein Punkt, gedreht um drehpunkt."""
    th = math.radians(float(grad))
    dx, dy = x - float(drehpunkt[0]), y - float(drehpunkt[1])
    return (float(drehpunkt[0]) + math.cos(th) * dx - math.sin(th) * dy,
            float(drehpunkt[1]) + math.sin(th) * dx + math.cos(th) * dy)


def drehen(text, grad, drehpunkt, notiz=""):
    """text (str) → rotated text. Raises an error for anything that cannot be rotated safely."""
    th = math.radians(float(grad))
    c, s = math.cos(th), math.sin(th)
    cx, cy = float(drehpunkt[0]), float(drehpunkt[1])

    def punkt(x, y):
        dx, dy = x - cx, y - cy
        return cx + c * dx - s * dy, cy + s * dx + c * dy

    def vektor(x, y):
        return c * x - s * y, s * x + c * y

    absolut, ij_absolut, ebene, modus = True, False, 17, None
    x = y = None
    aus = []
    for ln, roh in enumerate(text.splitlines(keepends=True), 1):
        zeile = roh.rstrip("\r\n")
        ende = roh[len(zeile):]
        maske = _maske(zeile)
        woerter = [(m.group(1).upper(), float(m.group(2)), m.span()) for m in _WORT.finditer(maske)]
        if not woerter:
            aus.append(roh)
            continue
        if "#" in maske or "[" in maske:
            raise Fehler("Zeile %d: Variablen oder Ausdrücke kann vibemill nicht drehen" % ln)
        hat = {a for a, _, _ in woerter}
        gs = [v for a, v, _ in woerter if a == "G"]
        if hat & {"A", "B", "C"}:
            raise Fehler("Zeile %d: 4. Achse (A/B/C) lässt sich nicht um Z drehen" % ln)
        for g in gs:
            if any(_g_ist(g, k) for k in (0, 1, 2, 3)):
                modus = int(round(g))
            elif _g_ist(g, 90):
                absolut = True
            elif _g_ist(g, 91):
                absolut = False
            elif _g_ist(g, 90.1):
                ij_absolut = True
            elif _g_ist(g, 91.1):
                ij_absolut = False
            elif any(_g_ist(g, k) for k in (17, 18, 19)):
                ebene = int(round(g))
            elif _g_ist(g, 80):
                modus = None
            elif any(_g_ist(g, k) for k in range(81, 90)):
                modus = int(round(g))
        xy = "X" in hat or "Y" in hat
        if any(_g_ist(g, 53) for g in gs):
            if xy:
                x = y = None                         # Machine coordinates: position in the workpiece is unknown afterwards
            aus.append(roh)
            continue
        nullpunkt = any(_g_ist(g, k) for g in gs for k in (10, 92))            # setzt Nullpunkte: nie
        heim = any(_g_ist(g, k) for g in gs for k in (28, 30, 92.1))           # only without X/Y (intermediate point)
        if nullpunkt or (heim and xy):
            raise Fehler("Zeile %d: G10/G92/G28/G30 mit Koordinaten kann vibemill nicht drehen" % ln)
        if xy and any(38 <= g < 39 for g in gs):
            raise Fehler("Zeile %d: Antasten (G38) mit X/Y kann vibemill nicht drehen" % ln)
        if xy and "M" in hat:
            raise Fehler("Zeile %d: M-Befehl mit X/Y (Taster, Leveling …) kann vibemill nicht drehen" % ln)
        bogen = modus in (2, 3) and ("I" in hat or "J" in hat)
        if modus in (2, 3) and (xy or bogen or "R" in hat) and ebene != 17:
            raise Fehler("Zeile %d: Bogen außerhalb der XY-Ebene (G18/G19) lässt sich nicht um Z drehen" % ln)
        if not xy and not bogen:
            aus.append(roh)
            continue
        w = {a: v for a, v, _ in woerter if a in "XYIJ"}
        neu = []
        if xy:
            if absolut:
                nx = w.get("X", x)
                ny = w.get("Y", y)
                if nx is None or ny is None:
                    raise Fehler("Zeile %d: Bewegung ohne %s, und wo das Werkzeug steht, ist nicht bekannt"
                                 % (ln, "X" if nx is None else "Y"))
                rx, ry = punkt(nx, ny)
                x, y = nx, ny
            else:
                # bahn.lesen (cross-check, travel range [M16], display) only computes absolute: cannot be verified, so not allowed
                raise Fehler("Zeile %d: relative X/Y-Bewegung (G91) kann vibemill nicht prüfen, also nicht drehen" % ln)
            neu.append("X%s Y%s" % (_zahl(rx), _zahl(ry)))
        if bogen:
            if ij_absolut:
                if "I" not in w or "J" not in w:
                    raise Fehler("Zeile %d: Bogen mit G90.1 braucht I und J" % ln)
                ri, rj = punkt(w["I"], w["J"])
            else:
                ri, rj = vektor(w.get("I", 0.0), w.get("J", 0.0))
            neu.append("I%s J%s" % (_zahl(ri), _zahl(rj)))
        weg = sorted(sp for a, _, sp in woerter if a in ("X", "Y") or (bogen and a in ("I", "J")))
        teile, pos = [], 0
        for i, (a0, a1) in enumerate(weg):
            teile.append(zeile[pos:a0])
            if i == 0:
                teile.append(" ".join(neu))
            pos = a1
        teile.append(zeile[pos:])
        neu_zeile = "".join(teile)
        # collapse double spaces only in code (not in comments)
        if "(" not in neu_zeile and ";" not in neu_zeile:
            neu_zeile = re.sub(r"[ \t]{2,}", " ", neu_zeile)
        aus.append(neu_zeile + ende)
    if aus and not aus[-1].endswith("\n"):
        aus[-1] += "\n"
    aus.append("(vibemill: gedreht um %+.4f Grad um X %.3f Y %.3f%s)\n"
               % (float(grad), cx, cy, (", " + notiz) if notiz else ""))
    return "".join(aus)


def _je_zeile(info):
    """Zeile → Indizes ihrer Bahnpunkte (bahn.lesen: _zeile je Segment, Punkt i+1)."""
    d = {}
    for i, ln in enumerate(info["_zeile"]):
        d.setdefault(ln, []).append(i + 1)
    return d


def vergleichen(alt, neu, grad, drehpunkt, tol=0.002, kurz=0.01):
    """alt/neu = bahn.lesen() of the original and the rotated copy (independent reader). For each G-code line, the end point
    of the copy must be the rotated end point of the original (same Z); arcs with the same number of sub-points are compared point by point
    (rounding to 0.1 µm can give an arc one more sub-point, then only the end point is compared). A line may only be
    missing if its move is shorter than `kurz` (zero-length moves vanish when rounding).
    Returns the largest deviation, otherwise raises an error."""
    th = math.radians(float(grad))
    c, s = math.cos(th), math.sin(th)
    cx, cy = float(drehpunkt[0]), float(drehpunkt[1])
    za, zn = _je_zeile(alt), _je_zeile(neu)

    def laenge(info, idx):
        i0 = idx[0] - 1
        return math.dist((info["_x"][i0], info["_y"][i0], info["_z"][i0]),
                         (info["_x"][idx[-1]], info["_y"][idx[-1]], info["_z"][idx[-1]]))
    for ln in set(za) ^ set(zn):
        info, idx = (alt, za[ln]) if ln in za else (neu, zn[ln])
        if laenge(info, idx) > kurz:
            raise Fehler("Gegenprobe: Zeile %d bewegt sich nur in %s" % (ln, "dem Original" if ln in za else "der Kopie"))
    groesste = 0.0
    for ln in sorted(set(za) & set(zn)):
        ia, inn = za[ln], zn[ln]
        paare = list(zip(ia, inn)) if len(ia) == len(inn) else [(ia[-1], inn[-1])]
        for i, j in paare:
            if i == 0:
                continue                      # bahn.lesen sets an unknown start position to 0/0
            dx, dy = alt["_x"][i] - cx, alt["_y"][i] - cy
            ex, ey = cx + c * dx - s * dy, cy + s * dx + c * dy
            d = max(math.hypot(neu["_x"][j] - ex, neu["_y"][j] - ey), abs(neu["_z"][j] - alt["_z"][i]))
            if d > groesste:
                groesste = d
                if d > tol:
                    raise Fehler("Gegenprobe: Zeile %d liegt %.4f mm neben der Drehung" % (ln, d))
    return groesste

"""Travel range of the Carvera Air as a hard lock [M16], added after the alarm "Soft Endstop Y was exceeded": out-of-bounds programs must never pass the calculation.

Limits in machine coordinates (MPos), read from the mill:
- lower: soft_endstop.x_min -302, y_min -212 (config-get sd)
- upper: x_max/y_max are not in the config; the limit is the home position MPos -1/-1. Evidence: a figure job with
  X 288 from anchor 1 worked (MPos -1.03); a laser job with Y 200.8 from anchor 1 (MPos -0.5) -> soft limit alarm.
Checked is the tool center or laser point (laser offset 0/0) at every point of G0/G1/G2/G3, arcs
computed (bahn.lesen), with RESERVE distance to the limit. Z depends on probing and is not checked here.
"""
import re

MPOS_MIN = {"X": -302.0, "Y": -212.0}
MPOS_MAX = {"X": -1.0, "Y": -1.0}
ANKER1 = {"X": -289.032, "Y": -201.304}      # coordinate.anchor1_x/_y (Config); beim Start gelten die gelesenen
RESERVE = 0.5


def grenzen(versatz=(0.0, 0.0), anker=None):
    """Allowed range in workpiece coordinates of the file (zero = anchor 1 + versatz): {X: (lo, hi), Y: ...}."""
    a = {"X": ANKER1["X"], "Y": ANKER1["Y"]}
    if anker:
        a.update({k: float(v) for k, v in anker.items() if v is not None})
    out = {}
    for i, k in enumerate(("X", "Y")):
        null = a[k] + float(versatz[i] or 0.0)
        out[k] = (round(MPOS_MIN[k] - null + RESERVE, 3), round(MPOS_MAX[k] - null - RESERVE, 3))
    return out


def versatz_aus(origin_text):
    """"Anchor 1, offset X 10 / Y 5" -> (10, 5); if not given, 0/0 (rule S04)."""
    m = re.search(r"Versatz\s*X\s*(-?\d+(?:[.,]\d+)?)\s*/\s*Y\s*(-?\d+(?:[.,]\d+)?)", origin_text or "")
    if not m:
        return 0.0, 0.0
    return float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))


def _z(v):
    return ("%.2f" % v).replace(".", ",")


def pruefen(info, versatz=(0.0, 0.0), anker=None):
    """info = bahn.lesen(nc). Gibt Probleme zurück (leer = alles im Verfahrweg)."""
    g = grenzen(versatz, anker)
    xs = [x for x in info.get("_x") or [] if x is not None]
    ys = [y for y in info.get("_y") or [] if y is not None]
    out = []
    for k, werte in (("X", xs), ("Y", ys)):
        if not werte:
            continue
        lo, hi = g[k]
        if max(werte) > hi + 1e-9:
            out.append("%s bis %s ab Nullpunkt, erlaubt höchstens %s (Softendschalter, %g mm Reserve) [M16]"
                       % (k, _z(max(werte)), _z(hi), RESERVE))
        if min(werte) < lo - 1e-9:
            out.append("%s bis %s ab Nullpunkt, erlaubt mindestens %s (Softendschalter, %g mm Reserve) [M16]"
                       % (k, _z(min(werte)), _z(lo), RESERVE))
    if info.get("g53_xy"):
        out.append("G53 mit X/Y (Maschinenkoordinaten): Verfahrweg so nicht prüfbar, bitte ohne G53 X/Y [M16]")
    return out

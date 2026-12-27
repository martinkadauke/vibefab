# -*- coding: utf-8 -*-
"""Grooves in the spoilboard. Cutting paths of earlier jobs can leave grooves in the board, and later measurements must not touch them, or the cutter would go too deep.

A source is a finished .nc whose cutting paths went (or may have gone) into the board. Only its XY paths from anchor 1 (offset included) are stored, simplified to TOL mm. Height-map probe points and the MDF points of the board check keep `abstand_mm` from the path center (cutter radius + probe ball + clearance).

File: daten/opferplatte_furchen.json. A source only applies to the board with the same id (catalog; older sources without an id: same name) and the same seit (new board = no grooves). Register for the board the app says is currently installed (otherwise the one from daten/opferplatte.toml), or use --platte <id or name>:
    python -m vibemill.furchen <datei.nc> --mappe <Mappe> [--versatz X Y] [--z-unter 0] [--abstand 3] [--notiz …]
"""
import json
import math
import threading

from . import pfade

DATEI = pfade.DATEN / "opferplatte_furchen.json"
TOL = 0.05                     # Path simplification (mm); counts toward the distance
ZELLE = 10.0                   # Search grid (mm)

_lock = threading.Lock()
_cache = {}


# ------------------------------------------------------------------------------------------ from the .nc
def _rdp(pts, tol):
    """Douglas-Peucker: points of a chain that keep the path accurate to tol."""
    if len(pts) < 3:
        return pts
    behalten = [False] * len(pts)
    behalten[0] = behalten[-1] = True
    stapel = [(0, len(pts) - 1)]
    while stapel:
        a, b = stapel.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        dmax, imax = -1.0, -1
        for i in range(a + 1, b):
            d = _abstand_segment(pts[i][0], pts[i][1], ax, ay, bx, by)
            if d > dmax:
                dmax, imax = d, i
        if dmax > tol:
            behalten[imax] = True
            stapel += [(a, imax), (imax, b)]
    return [p for p, k in zip(pts, behalten) if k]


def segmente_aus(erg, versatz=(0.0, 0.0), z_unter=0.0, tol=TOL):
    """erg = app.bahn.lesen(). Cutting segments (G1/G2/G3, no rapid, no laser) below z_unter,
    as XY segments [x0, y0, x1, y1] from anchor 1. Plunging at one spot -> segment of length 0."""
    xs, ys, zs, art = erg["_x"], erg["_y"], erg["_z"], erg["_art"]
    ox, oy = float(versatz[0]), float(versatz[1])
    ketten, kette = [], []
    for i in range(1, len(xs)):
        if art[i - 1] == 1 and min(zs[i - 1], zs[i]) < z_unter - 1e-6:
            a, b = (xs[i - 1] + ox, ys[i - 1] + oy), (xs[i] + ox, ys[i] + oy)
            if kette and math.hypot(kette[-1][0] - a[0], kette[-1][1] - a[1]) < 1e-4:
                if math.hypot(b[0] - a[0], b[1] - a[1]) >= 1e-4:
                    kette.append(b)
            else:
                if kette:
                    ketten.append(kette)
                kette = [a] if math.hypot(b[0] - a[0], b[1] - a[1]) < 1e-4 else [a, b]
        elif kette:
            ketten.append(kette)
            kette = []
    if kette:
        ketten.append(kette)
    gesehen, aus = set(), []
    for k in ketten:
        k = _rdp(k, tol)
        if len(k) == 1:
            k = [k[0], k[0]]
        for p, q in zip(k, k[1:]):
            s = (round(p[0], 2), round(p[1], 2), round(q[0], 2), round(q[1], 2))
            schl = min(s, (s[2], s[3], s[0], s[1]))          # Direction does not matter: keep each pass of the same path only once
            if schl not in gesehen:
                gesehen.add(schl)
                aus.append(list(s))
    return aus


# ------------------------------------------------------------------------------------------ Abstand
def _abstand_segment(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    ll = dx * dx + dy * dy
    t = 0.0 if ll < 1e-12 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ll))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


class Index:
    """Strecken in einem 10-mm-Raster: Abstand eines Punkts zur nächsten Bahn bis `weit` mm schnell."""

    def __init__(self, segmente, weit):
        self.weit = float(weit)
        self.zellen = {}
        for s in segmente:
            x0, y0, x1, y1 = s
            for i in range(int(math.floor((min(x0, x1) - weit) / ZELLE)), int(math.floor((max(x0, x1) + weit) / ZELLE)) + 1):
                for j in range(int(math.floor((min(y0, y1) - weit) / ZELLE)), int(math.floor((max(y0, y1) + weit) / ZELLE)) + 1):
                    self.zellen.setdefault((i, j), []).append(s)

    def abstand(self, x, y):
        """Distance to the nearest path; inf if none is closer than `weit`."""
        best = math.inf
        for s in self.zellen.get((int(math.floor(x / ZELLE)), int(math.floor(y / ZELLE))), ()):
            d = _abstand_segment(x, y, *s)
            if d < best:
                best = d
        return best


# ------------------------------------------------------------------------------------------ Datei
def lesen():
    try:
        return json.loads(DATEI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"quellen": []}


def quellen(op):
    """The sources that belong to the installed board."""
    if not op:
        return []
    from . import opferplatte
    return [q for q in lesen().get("quellen") or [] if opferplatte.gleich(q, op)]


def _indizes(op):
    try:
        stempel = DATEI.stat().st_mtime_ns
    except OSError:
        return []
    schl = (stempel, op.get("id"), op.get("name"), op.get("seit"))
    with _lock:
        if schl not in _cache:
            _cache.clear()
            _cache[schl] = [(float(q.get("abstand_mm", 3.0)) + TOL, Index(q.get("segmente") or [], float(q.get("abstand_mm", 3.0)) + TOL))
                            for q in quellen(op)]
        return _cache[schl]


def gesperrt(x, y, op):
    """True if x/y (from anchor 1) is closer than abstand_mm to a groove of this board."""
    if not op:
        return False
    for weit, idx in _indizes(op):
        if idx.abstand(x, y) < weit:
            return True
    return False


def eintragen(pfad, mappe, op, versatz=(0.0, 0.0), z_unter=0.0, abstand_mm=3.0, notiz=""):
    """Bahnen einer gelaufenen .nc als Furchen der liegenden Platte eintragen (gleiche Datei + SHA ersetzt)."""
    from pathlib import Path
    from .app import bahn
    erg = bahn.lesen(pfad)
    seg = segmente_aus(erg, versatz, z_unter)
    d = lesen()
    name = Path(pfad).name
    from . import opferplatte
    d["quellen"] = [q for q in d.get("quellen") or []
                    if not (q.get("datei") == name and q.get("sha256") == erg["sha256"] and opferplatte.dieselbe(q, op))]
    d["quellen"].append({
        "platte": op["name"], "id": op.get("id"), "seit": op["seit"], "mappe": mappe, "datei": name, "sha256": erg["sha256"],
        "versatz": [float(versatz[0]), float(versatz[1])], "z_unter": float(z_unter), "abstand_mm": float(abstand_mm),
        "notiz": notiz, "segmente": seg,
    })
    DATEI.write_text(_text(d), encoding="utf-8")
    return len(seg)


def _text(d):
    """JSON, one segment per line (readable, small diffs)."""
    teile = []
    for q in d.get("quellen") or []:
        kopf = {k: v for k, v in q.items() if k != "segmente"}
        seg = ",\n    ".join(json.dumps(s) for s in q.get("segmente") or [])
        teile.append("  " + json.dumps(kopf, ensure_ascii=False)[:-1] + ', "segmente": [\n    ' + seg + "\n  ]}")
    return '{"quellen": [\n' + ",\n".join(teile) + "\n]}\n"


if __name__ == "__main__":
    import argparse
    from . import opferplatte
    ap = argparse.ArgumentParser(description="Furchen einer gelaufenen .nc in die Opferplatte eintragen")
    ap.add_argument("nc")
    ap.add_argument("--mappe", required=True)
    ap.add_argument("--versatz", nargs=2, type=float, default=[0.0, 0.0])
    ap.add_argument("--z-unter", type=float, default=0.0)
    ap.add_argument("--abstand", type=float, default=3.0)
    ap.add_argument("--notiz", default="")
    ap.add_argument("--platte", default="", help="id oder Name (Standard: was laut App liegt, sonst die toml-Platte)")
    a = ap.parse_args()
    st = opferplatte.stand_von_app() or {}
    if a.platte:
        op = (opferplatte.verlangt(a.platte, platten=lambda: st.get("platten") or []) or {}).get("platte")
    else:                                   # the grooves belong to the board the job ran on
        op = opferplatte.aktuell(st) or opferplatte.eingetragen()
    if not op:
        raise SystemExit("Keine Opferplatte eingetragen")
    print("Platte: %s %s (seit %s)" % (op.get("id") or "", op["name"], op.get("seit")))
    n = eintragen(a.nc, a.mappe, op, a.versatz, a.z_unter, a.abstand, a.notiz)
    print("%d Strecken eingetragen (%s)" % (n, DATEI))

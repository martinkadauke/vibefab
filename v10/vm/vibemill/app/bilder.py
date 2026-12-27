# -*- coding: utf-8 -*-
"""Images of a folder, deterministic: same folder -> same files, no thinking needed.

vibemill creates a CAD drawing of how the workpiece is to be placed in the machine. This happens automatically on upload, triggered by the respective Claude Code thread, so it is not a task for Claude but deterministic. Blender renders of the final result are also made for the project and are visible or clickable as images in the project.

- aufbau_<Seite>.svg per setup: top view (L-bracket at anchor 1, workpiece with dimensions, where it is milled/lasered, clamps, probe point or 3D probe corner, "front") and side view (thickness, sacrificial plate). From aufspannen.plan and the start plan (steuerung), so exactly what the 3D setup view and the start use.
- ergebnis_<ansicht>.png: removal simulation of all files as a height field (cutter shape as in sim.js), sides A and B combined (B is flipped about the long edge: X stays, Y -> width - Y), laser trace dark, passed as a mesh to Blender (Cycles, fixed camera, fixed samples and seed), wood color by the material of the folder.

Usage: `vibemill bereit` creates the drawing at once and computes the render in the background (only on a PC with Blender).
  python -m vibemill.app.bilder <mappe-id> [--nur-zeichnung]
"""
import glob
import json
import math
import os
import struct
import subprocess
import sys
import zlib
from pathlib import Path

try:                                    # only for the render (PC, uv with the versions of cnc-py312); the drawing
    import numpy as np                  # does not need it, it also runs in the container
except ImportError:
    np = None

from . import aufspannen, bahn, mappen

PAKETE = ["numpy==2.2.6", "scipy==1.15.3", "markdown>=3.5,<4"]   # numpy/scipy = cnc-py312 (rechnen.PAKETE)

ZEICHNUNG = "aufbau_%s.svg"
ERGEBNIS = "ergebnis_%s.png"
ANSICHTEN = ("schraeg", "oben", "unten")
# Version of the drawing code, stored in bilder/ergebnis.json ("fassung"); vibemill redraws older folders (bilder --veraltet). 2 = real position of the board (stock_lage: skewed, rotated 90°), side per file from the setting, position check before the image, so a wrong position must not happen again. 3 = conical ball-nose cutter with its real cone angle instead of a fixed ~27° per side; the blunt cone made a remaining ridge vanish in the final image of a relief. 4 = view "oben" was rotated by 180°, the front was at the top of the image (bilder_blender.py).
FASSUNG = 4


def _konischer_kugelfraeser(ordner):
    """Does the folder have a conical ball-nose cutter with a cone angle (only its images change in version 3)?"""
    from .. import fraeser
    a = mappen._lies_json(Path(ordner) / "auftrag.json") or {}
    try:
        kat = fraeser.katalog()
    except Exception:  # noqa: BLE001 – ohne Katalog lieber neu zeichnen als ein falsches Bild behalten
        return True
    for b in a.get("bits") or []:
        if not isinstance(b, dict):
            continue
        w = dict(kat.get(b.get("fraeser") or "", {}), **{k: v for k, v in b.items() if v not in (None, "")})
        try:
            if w.get("typ") == "kugel_konisch" and float(w.get("winkel") or 0) > 0:
                return True
        except (TypeError, ValueError):
            return True
    return False


# Version -> which folders it really changes. No entry: all. So a bump affecting only one cutter type does not redraw all 40+ folders.
NUR_BETROFFEN = {3: _konischer_kugelfraeser}
LAGE_LASER_MM = 1.0                      # gelaserte Punkte bis so weit neben dem Brett: Lage gilt noch
LAGE_TIEF_MM = 0.3                       # milling counts only from this depth below the top (approach/scratching does not count)
LAGE_FRAES_ANTEIL = 0.10                 # if more than this share of the milling path is > 1 cutter diameter beside the board: position wrong
WINKEL_BREIT = 8.0                       # L-bracket as in the 3D setup view (einrichten3d.js)


# ================================================================== Aufbau-Zeichnung (SVG)
def _png(bits, nx, ny, farbe):
    """1-Bit-Raster (Zeile 0 = unten) als PNG-Data-URI, deterministisch (zlib Stufe 9, keine Zeitstempel)."""
    r, g, b, a = farbe
    roh = bytearray()
    for j in range(ny - 1, -1, -1):
        roh.append(0)
        for i in range(nx):
            roh += bytes((r, g, b, a)) if bits[j * nx + i] else b"\0\0\0\0"

    def stueck(art, daten):
        return struct.pack(">I", len(daten)) + art + daten + struct.pack(">I", zlib.crc32(art + daten) & 0xFFFFFFFF)
    png = (b"\x89PNG\r\n\x1a\n" + stueck(b"IHDR", struct.pack(">IIBBBBB", nx, ny, 8, 6, 0, 0, 0))
           + stueck(b"IDAT", zlib.compress(bytes(roh), 9)) + stueck(b"IEND", b""))
    import base64
    return "data:image/png;base64," + base64.b64encode(png).decode("ascii")


def _n(v):
    """Number for SVG attributes (dot, at most 2 decimals)."""
    return ("%.2f" % v).rstrip("0").rstrip(".")


def _z(v):
    """Dimension for reading (comma)."""
    return ("%.1f" % v).rstrip("0").rstrip(".").replace(".", ",")


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def zeichnung(m, a, start=None):
    """SVG of a setup. m = mappen.mappe(), a = entry from aufspannen.plan()["aufspannungen"],
    start = {"antasten": [x, y]} or {"taster_3d": {...}, "taster_start": [x, y], "ecke": "..."} (steuerung)."""
    L, B, T = a["stock"]
    ex, ey = a.get("ecke") or (0.0, 0.0)          # workpiece corner from the zero point (stock_ecke)
    lage = a.get("lage")                           # stock_lage: real corner and rotation of the board
    dreh = 0.0
    if lage:
        (ex, ey), dreh = lage["ecke"], float(lage.get("winkel") or 0.0)
    winkel = not a.get("winkel_ab")
    op = a.get("opferplatte")                      # liegende Opferplatte (daten/opferplatte.toml), sonst Kit-Platte 2 mm
    hd = float(op["dicke_mm"]) if op else 2.0
    wh = float(op.get("winkel_hoehe_mm") or 6.0) if op else 6.0
    links, rechts, unten, ganz_oben = min(0.0, ex), max(0.0, ex + L), min(0.0, ey), max(0.0, ey + B)
    g = a["raster"]
    import base64
    bits = base64.b64decode(g["bahn"])
    # Drawing area: workpiece coordinates in mm, X to the right, Y up (SVG: y = -Y); the side view is below
    schrift = max(4.0, min(9.0, L / 34.0))
    rand_l, rand_r, rand_o = 14.0 + 5.5 * schrift, 16.0 + 5.0 * schrift, 26.0   # room on the left for "Nullpunkt"
    if a.get("pratzen"):
        rand_r, rand_o = max(rand_r, 34.0), 36.0               # Clamps protrude 24 mm beyond the wood
    breite = (rechts - links) + rand_l + rand_r
    oben = ganz_oben + rand_o
    yl = oben - unten + WINKEL_BREIT + schrift * 2.4           # length dimension below the bracket
    y0 = yl + schrift * 3.6 + T                                # Seitenansicht: Oberkante Opferplatte
    hoehe = y0 + hd + 2.0 + schrift * 5.0
    sx = lambda x: x - links + rand_l                          # noqa: E731
    sy = lambda y: oben - y                                    # noqa: E731
    o = []
    o.append('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %s %s" width="%smm" height="%smm" '
             'font-family="Segoe UI, Roboto, Arial, sans-serif" font-size="%s">'
             % (_n(breite), _n(hoehe), _n(breite), _n(hoehe), _n(schrift)))
    o.append('<rect x="0" y="0" width="%s" height="%s" fill="#f4f1ec"/>' % (_n(breite), _n(hoehe)))
    # Sacrificial plate (MDF) and bed edge
    if op:
        (ox, oy), (ol, ob) = op["ecke_mm"], op["masse_mm"]
        o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#d8c7a8" stroke="#b9a684" stroke-width="0.4"/>'
                 % (_n(sx(ox)), _n(sy(oy + ob)), _n(ol), _n(ob)))
    else:
        o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#d8c7a8" stroke="#b9a684" stroke-width="0.4"/>'
                 % (_n(sx(ex - 14)), _n(sy(ey + B + 12)), _n(L + 26), _n(B + 26)))
    # L-bracket at the board corner (missing for "winkel: AB ...")
    wl, wb = max(60.0, L * 0.6), max(50.0, B * 0.6)
    if winkel:
        o.append('<path d="M%s %s h%s v%s h-%s v%s h-%s z" fill="#2a6fd6" stroke="#174a99" stroke-width="0.4"/>'
                 % (_n(sx(ex - WINKEL_BREIT)), _n(sy(ey - WINKEL_BREIT)), _n(wl + WINKEL_BREIT), _n(-WINKEL_BREIT), _n(wl),
                    _n(-wb), _n(WINKEL_BREIT)))
    # Workpiece (skewed, as it lay on the plate), with the milled/lasered areas on it
    o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#e2b98a" stroke="#5b4026" stroke-width="0.6"%s/>'
             % (_n(sx(ex)), _n(sy(ey + B)), _n(L), _n(B),
                ' transform="rotate(%s %s %s)"' % ("%g" % round(-dreh, 4), _n(sx(ex)), _n(sy(ey))) if abs(dreh) > 1e-6 else ""))
    o.append('<image x="%s" y="%s" width="%s" height="%s" preserveAspectRatio="none" '
             'href="%s"/>' % (_n(sx(g["x0"])), _n(sy(g["y0"] + g["ny"] * g["mm"])), _n(g["nx"] * g["mm"]),
                              _n(g["ny"] * g["mm"]), _png(bits, g["nx"], g["ny"], (214, 92, 40, 150))))
    # Pratzen
    for p in a.get("pratzen") or []:
        o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#ff9f1c" stroke="#a35f00" stroke-width="0.5"/>'
                 % (_n(sx(p["x"])), _n(sy(p["y"] + p["tief"])), _n(p["breit"]), _n(p["tief"])))
    # Nullpunkt (Anker 1 + Brettecke)
    o.append('<circle cx="%s" cy="%s" r="2.2" fill="#e3342f"/>' % (_n(sx(0)), _n(sy(0))))
    o.append('<text x="%s" y="%s" text-anchor="end" fill="#b3201b">Nullpunkt</text>'
             % (_n(sx(-3)), _n(sy(0) + schrift * 1.9)))
    # Probing: probe (cross) or 3D probe (corner + start point)
    start = start or {}
    if start.get("taster_start"):
        tx, ty = start["taster_start"]
        o.append('<g stroke="#7a1fa2" stroke-width="0.8" fill="none"><circle cx="%s" cy="%s" r="2.5"/>'
                 '<path d="M%s %s l3 -3"/></g>' % (_n(sx(tx)), _n(sy(ty)), _n(sx(tx) + 1.8), _n(sy(ty) - 1.8)))
        o.append('<text x="%s" y="%s" fill="#7a1fa2">3D-Taster: Ecke %s</text>'
                 % (_n(sx(tx) + 4), _n(sy(ty) - 4), _esc(start.get("ecke", "").replace("_", " "))))
    elif start.get("antasten"):
        px, py = start["antasten"]
        o.append('<g stroke="#c0161b" stroke-width="0.8"><path d="M%s %s h6 M%s %s v6"/></g>'
                 % (_n(sx(px) - 3), _n(sy(py)), _n(sx(px)), _n(sy(py) - 3)))
        o.append('<text x="%s" y="%s" fill="#c0161b">Z antasten</text>' % (_n(sx(px) + 4), _n(sy(py) - 2)))
    # Dimensions: length at the bottom, width on the left
    o.append('<g stroke="#333" stroke-width="0.35"><path d="M%s %s h%s M%s %s v%s M%s %s v%s"/></g>'
             % (_n(sx(ex)), _n(yl), _n(L), _n(sx(ex)), _n(yl - 2), _n(4), _n(sx(ex + L)), _n(yl - 2), _n(4)))
    o.append('<text x="%s" y="%s" text-anchor="middle" font-weight="700">%s mm</text>'
             % (_n(sx(ex + L / 2)), _n(yl - 1.2), _z(L)))
    xl = sx(links) - WINKEL_BREIT - schrift * 1.6
    o.append('<g stroke="#333" stroke-width="0.35"><path d="M%s %s v%s M%s %s h%s M%s %s h%s"/></g>'
             % (_n(xl), _n(sy(ey + B)), _n(B), _n(xl - 2), _n(sy(ey + B)), _n(4), _n(xl - 2), _n(sy(ey)), _n(4)))
    o.append('<text transform="translate(%s %s) rotate(-90)" text-anchor="middle" font-weight="700">%s mm</text>'
             % (_n(xl - 1.2), _n(sy(ey + B / 2)), _z(B)))
    # Kopf: Seite oben, vorne
    o.append('<text x="%s" y="%s" font-weight="700" font-size="%s">%s</text>'
             % (_n(sx(links)), _n(schrift * 1.6), _n(schrift * 1.3),
                _esc("Aufbau · Seite %s oben" % a["seite"] if a["seite"] not in ("-", "", None) else "Aufbau")))
    o.append('<text x="%s" y="%s" text-anchor="end">%s</text>'
             % (_n(breite - 3), _n(schrift * 1.6), _esc(a.get("halten") or "")))
    o.append('<text x="%s" y="%s" text-anchor="middle" fill="#555">▼ vorne (zu dir)</text>'
             % (_n(sx(ex + L / 2)), _n(yl + schrift * 1.8)))
    # Side view (from the front): sacrificial plate, workpiece T high, L-bracket
    k = 1.0
    o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#d8c7a8" stroke="#b9a684" stroke-width="0.3"/>'
             % (_n(sx(ex - 14)), _n(y0), _n(L + 26), _n(hd)))
    if op:
        o.append('<text x="%s" y="%s" fill="#6b5a3c">%s</text>' % (_n(sx(ex - 12)), _n(y0 + hd / 2 + schrift / 3),
                                                                  _esc("MDF %s mm" % _z(hd))))
    o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#e2b98a" stroke="#5b4026" stroke-width="0.6"/>'
             % (_n(sx(ex)), _n(y0 - T * k), _n(L), _n(T * k)))
    if winkel:
        o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#2a6fd6"/>'
                 % (_n(sx(ex - WINKEL_BREIT)), _n(y0 - wh), _n(WINKEL_BREIT), _n(wh)))
    o.append('<g stroke="#333" stroke-width="0.35"><path d="M%s %s v%s M%s %s h4 M%s %s h4"/></g>'
             % (_n(sx(ex + L) + 5), _n(y0 - T), _n(T), _n(sx(ex + L) + 3), _n(y0 - T), _n(sx(ex + L) + 3), _n(y0)))
    o.append('<text x="%s" y="%s" font-weight="700">%s mm</text>' % (_n(sx(ex + L) + 8), _n(y0 - T / 2 + schrift / 3), _z(T)))
    o.append('<text x="%s" y="%s" fill="#555">von vorne</text>' % (_n(sx(links)), _n(y0 + schrift * 2.2)))
    titel = "%s – %s · %s" % (m.get("projekt") or m.get("titel"), m.get("werkstueck") or "", ", ".join(a["dateien"]))
    o.append('<text x="%s" y="%s" fill="#555" font-size="%s">%s</text>'
             % (_n(sx(links)), _n(hoehe - 4), _n(schrift * 0.85), _esc(titel)))
    o.append("</svg>")
    return "\n".join(o) + "\n"


def _startpunkte(mid, datei, stock):
    """Probe point as at the start (steuerung.startplan) or the corner for the 3D probe."""
    from . import steuerung
    m = mappen.mappe(mid)
    d = next((x for x in m["dateien"] if x["datei"] == datei), {})
    t3 = (d.get("blatt") or {}).get("taster_3d")
    if t3:
        t = steuerung.taster_3d_plan(t3, stock)
        return {"taster_start": t["start"], "ecke": t["ecke"]}
    try:
        return {"antasten": steuerung.startplan(mid, datei).get("antasten")}
    except Exception:  # noqa: BLE001 - ohne Startplan: Zeichnung ohne Antaststelle
        return {}


def zeichnung_name(datei):
    return ZEICHNUNG % Path(datei).stem


def zeichnungen(mid):
    """One setup drawing per file in <folder>/bilder/aufbau_<datei>.svg: where it is milled comes only from this file (e.g. a project where each file is its own board), clamps come from the whole setup (they stay clamped, so safe)."""
    m = mappen.mappe(mid)
    plan = aufspannen.plan(mid)
    ordner = mappen.ordner_fuer(mid)
    ziel = ordner / "bilder"
    ziel.mkdir(exist_ok=True)
    namen = []
    vorgabe = (mappen._lies_json(ziel / "werkstuecke.json") or {}).get("dateien") or {}
    for a in plan["aufspannungen"]:
        for datei in a["dateien"]:
            d = next(x for x in m["dateien"] if x["datei"] == datei)
            e = bahn.lesen(ordner / "makera" / datei)
            if e.get("dreh"):                          # 4th axis: chuck, blank at the rotary axis (zeichnung_dreh)
                r = dreh_info(e)
                if r:
                    svg = zeichnung_dreh(m, datei, r)
                    p = ziel / zeichnung_name(datei)
                    if not p.exists() or p.read_text(encoding="utf-8") != svg:
                        p.write_bytes(svg.encode("utf-8"))
                    namen.append(zeichnung_name(datei))
                continue
            st = [float(x) for x in ((d.get("blatt") or {}).get("stock") or a["stock"])[:3]]   # dimension of this file
            eigen = aufspannen._aufspannung(a["seite"], [(d, e)], st, m)
            blatt = dict(a, stock=st, raster=eigen["raster"], dateien=[datei])
            vg = vorgabe.get(datei) or {}                  # vibemill's addition before planning
            if vg.get("stock_ecke"):
                blatt["ecke"] = [float(v) for v in vg["stock_ecke"][:2]]
            blatt["lage"] = lage_von(vg.get("stock_lage") or (d.get("blatt") or {}).get("stock_lage"))
            svg = zeichnung(m, blatt, _startpunkte(mid, datei, st))
            name = zeichnung_name(datei)
            p = ziel / name
            if not p.exists() or p.read_text(encoding="utf-8") != svg:
                p.write_bytes(svg.encode("utf-8"))
            namen.append(name)
    return namen


# ================================================================== Endergebnis: Simulation → Netz → Blender
def _form(w, d):
    """Lower edge of the tool above the tip at distance d (as sim.js formFn); outside the radius: inf."""
    r = float(w.get("d") or 3.175) / 2
    typ = w.get("typ") or "flach"
    z = np.full(d.shape, np.inf)
    m = d <= r
    if typ in ("v", "fase"):
        halb = math.radians(float(w.get("winkel") or 90) / 2)
        s = float(w.get("spitze") or 0) / 2
        z[m] = np.maximum(d[m] - s, 0.0) / math.tan(halb)
    elif typ in ("kugel", "kugel_konisch"):
        rk = r if typ == "kugel" else max(0.1, float(w.get("spitze") or 0.25))
        dd = d[m]
        kugel = rk - np.sqrt(np.maximum(rk * rk - dd * dd, 0))
        halb = math.radians(float(w.get("winkel") or 0) / 2) if typ == "kugel_konisch" else 0.0
        if 0 < halb < math.radians(89):
            # Real cone (W01001: 5.12° per side). The ball merges tangentially into the cone at d = rk·cos(a) at height rk·(1 - sin a); above that the flank rises by 1/tan(a) per mm, up to the shank radius.
            dt = rk * math.cos(halb)
            z[m] = np.where(dd <= dt, kugel, rk * (1 - math.sin(halb)) + (dd - dt) / math.tan(halb))
        else:                                    # without an angle as before (~27° per side)
            z[m] = np.where(dd <= rk, kugel, rk + (dd - rk) * 2)
    else:
        z[m] = 0.0
    return z


def simulieren(infos, werkzeuge, L, B, res, start=None, x0=0.0, y0=0.0, oben=0.0, lage=None):
    """Height field (row 0 = small Y) of the top after all files of a setup, Z0 = top.
    infos: bahn.lesen() per file in order; werkzeuge: {T: {d, typ, winkel, spitze}}.
    4th axis: x0/y0 = corner of the grid, oben = top of the blank in this position, lage = only segments with this A angle (rounded, degrees)."""
    nx, ny = int(math.ceil(L / res)), int(math.ceil(B / res))
    if start is not None:                                  # continue from the state after the previous jobs
        h, laser = start[0].copy(), start[1].copy()
    else:
        h = np.full((ny, nx), float(oben))
        laser = np.zeros((ny, nx), dtype=bool)
    xs = x0 + (np.arange(nx) + 0.5) * res
    ys = y0 + (np.arange(ny) + 0.5) * res
    for e in infos:
        X, Y, Z, art, wz = e["_x"], e["_y"], e["_z"], e["_art"], e["_wz"]
        A = e.get("_a")
        for s in range(len(art)):
            k = art[s]
            if k == 0:
                continue
            if lage is not None and (A is None or round(A[s]) % 360 != lage):
                continue
            ax, ay, az, bx, by, bz = X[s], Y[s], Z[s], X[s + 1], Y[s + 1], Z[s + 1]
            if k == 1 and min(az, bz) >= oben:
                continue                                  # feed above the wood
            w = werkzeuge.get(int(wz[s])) or {"d": 3.175, "typ": "flach"}
            r = 0.5 * res if k == 2 else float(w.get("d") or 3.175) / 2
            i0 = max(int((min(ax, bx) - r - x0) / res) - 1, 0)
            i1 = min(int((max(ax, bx) + r - x0) / res) + 2, nx)
            j0 = max(int((min(ay, by) - r - y0) / res) - 1, 0)
            j1 = min(int((max(ay, by) + r - y0) / res) + 2, ny)
            if i0 >= i1 or j0 >= j1:
                continue
            Xw, Yw = xs[None, i0:i1], ys[j0:j1, None]
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            if l2 < 1e-12:
                t = np.zeros((j1 - j0, i1 - i0))
                d = np.hypot(Xw - ax, Yw - ay)
            else:
                t = np.clip(((Xw - ax) * dx + (Yw - ay) * dy) / l2, 0.0, 1.0)
                d = np.hypot(Xw - ax - t * dx, Yw - ay - t * dy)
            if k == 2:
                laser[j0:j1, i0:i1] |= d <= r
                continue
            zt = az + t * (bz - az) + _form(w, d)
            np.minimum(h[j0:j1, i0:i1], zt, out=h[j0:j1, i0:i1])
    return h, laser


def _ecken(f, maske):
    """Values at the cell corners (ny+1, nx+1): mean over the adjacent cells with material."""
    ny, nx = f.shape
    s = np.zeros((ny + 1, nx + 1))
    n = np.zeros((ny + 1, nx + 1))
    w = np.where(maske, f, 0.0)
    mk = maske.astype(float)
    for dj in (0, 1):
        for di in (0, 1):
            s[dj:dj + ny, di:di + nx] += w
            n[dj:dj + ny, di:di + nx] += mk
    return np.where(n > 0, s / np.maximum(n, 1), 0.0)


def netz(oben, unten, laser, res):
    """Closed mesh made of a top and a bottom surface (Z per cell) with vertical walls at the edge of the material.
    Returns (vertices float32 n×3, colors uint8 n×3, triangles int32 m×3)."""
    ny, nx = oben.shape
    mat = (oben - unten) > 0.05
    zo, zu = _ecken(oben, mat), _ecken(unten, mat)
    las = _ecken(laser.astype(float), mat) > 0.25
    gx, gy = np.meshgrid(np.arange(nx + 1) * res, np.arange(ny + 1) * res)
    n_e = (ny + 1) * (nx + 1)
    ecken = np.concatenate([np.stack([gx, gy, zo], -1).reshape(-1, 3),
                            np.stack([gx, gy, zu], -1).reshape(-1, 3)]).astype(np.float32)
    farbe = np.full((2 * n_e, 3), 255, dtype=np.uint8)
    farbe[:n_e][las.reshape(-1)] = (40, 24, 14)                # Laserspur
    idx = np.arange(n_e).reshape(ny + 1, nx + 1)
    a, b, c, d = idx[:-1, :-1], idx[:-1, 1:], idx[1:, 1:], idx[1:, :-1]   # Zelle: unten-links, -rechts, oben-rechts, -links
    jj, ii = np.nonzero(mat)
    A, Bv, C, D = a[jj, ii], b[jj, ii], c[jj, ii], d[jj, ii]
    dreiecke = [np.stack([A, Bv, C], 1), np.stack([A, C, D], 1),                     # oben (gegen den Uhrzeiger)
                np.stack([A + n_e, C + n_e, Bv + n_e], 1), np.stack([A + n_e, D + n_e, C + n_e], 1)]   # unten
    rand = np.pad(mat, 1)

    def wand(p, q, aussen):
        # Wall between corners p→q (counter-clockwise seen from outside), where the neighboring cell has no material
        p, q = p[aussen], q[aussen]
        dreiecke.append(np.stack([p + n_e, q + n_e, q], 1))
        dreiecke.append(np.stack([p + n_e, q, p], 1))
    wand(a[jj, ii], b[jj, ii], ~rand[jj, ii + 1])        # Nachbar darunter (Y−): Kante a→b
    wand(b[jj, ii], c[jj, ii], ~rand[jj + 1, ii + 2])    # rechts (X+): b→c
    wand(c[jj, ii], d[jj, ii], ~rand[jj + 2, ii + 1])    # oben (Y+): c→d
    wand(d[jj, ii], a[jj, ii], ~rand[jj + 1, ii])        # links (X−): d→a
    return ecken, farbe, np.concatenate(dreiecke).astype(np.int32)


def ply_schreiben(pfad, ecken, farbe, dreiecke):
    """Binary PLY with vertex colors (Blender reads it as a color attribute)."""
    kopf = ("ply\nformat binary_little_endian 1.0\nelement vertex %d\nproperty float x\nproperty float y\n"
            "property float z\nproperty uchar red\nproperty uchar green\nproperty uchar blue\nelement face %d\n"
            "property list uchar int vertex_indices\nend_header\n" % (len(ecken), len(dreiecke))).encode("ascii")
    v = np.zeros(len(ecken), dtype=[("p", "<f4", 3), ("c", "u1", 3)])
    v["p"], v["c"] = ecken, farbe
    f = np.zeros(len(dreiecke), dtype=[("n", "u1"), ("i", "<i4", 3)])
    f["n"], f["i"] = 3, dreiecke
    with open(pfad, "wb") as out:
        out.write(kopf)
        out.write(v.tobytes())
        out.write(f.tobytes())


# Wood colors by keyword in the project's material (light, and dark for the grain), otherwise plywood
FARBEN = [("massaranduba", (0.24, 0.075, 0.04), (0.17, 0.05, 0.028)), ("mdf", (0.55, 0.40, 0.27), (0.50, 0.36, 0.24)),
          ("buche", (0.80, 0.56, 0.38), (0.70, 0.46, 0.30)), ("ahorn", (0.88, 0.75, 0.57), (0.80, 0.66, 0.48)),
          ("eiche", (0.72, 0.53, 0.33), (0.60, 0.42, 0.25)), ("nuss", (0.42, 0.27, 0.16), (0.32, 0.20, 0.12)),
          ("messing", (0.85, 0.65, 0.25), None), ("alu", (0.80, 0.80, 0.82), None),
          ("sperrholz", (0.86, 0.68, 0.47), (0.76, 0.57, 0.38)), ("pappel", (0.88, 0.76, 0.58), (0.80, 0.67, 0.49))]


def farbe_fuer(material):
    t = (material or "").lower()
    for wort, hell, dunkel in FARBEN:
        if wort in t:
            return {"hell": hell, "dunkel": dunkel, "metall": dunkel is None}
    return {"hell": FARBEN[-2][1], "dunkel": FARBEN[-2][2], "metall": False}


def blender_pfad():
    for p in sorted(glob.glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe"), reverse=True):
        return p
    return os.environ.get("VIBEMILL_BLENDER") or ""


# ==================================================================
# 4th axis (3+1): setup and final result
# The setup view of a part on the 4th axis used to look wrong: a flat board in an L-shaped corner, tape, and the paths of all A positions flat on top of each other. Cause: the setup plan, the 3D setup view and these images only knew the flat 3-axis clamping. For files with an A axis the following holds (G-code header from cam4.py):
# Y0/Z0 = rotary axis, X0 = free end of the blank, chuck on the left (jaw front edge "N mm from the free end"), A0 = the position in which the board surface is horizontal. Rotation direction as in sim.js: y' = y·cos a − z·sin a, z' = y·sin a + z·cos a.
import re as _re


def dreh_info(e):
    """Blank and clamping of a 4-axis file, from bahn.lesen (rohling_dreh) and the header."""
    r = dict(e.get("rohling_dreh") or {})
    if not r:
        return None
    kopf = " ".join(e.get("kopf") or [])
    m = _re.search(r"Backen-Vorderkante\s+(\d+(?:[.,]\d+)?)\s*mm", kopf)
    r["backen"] = float(m.group(1).replace(",", ".")) if m else round(-r["x_von"] + 5.0, 1)
    m = next((t for t in (_re.search(r"A0\s*=\s*([^;\]]+)", z) for z in (e.get("kopf") or [])) if t), None)  # je Kopfzeile
    r["a0"] = m.group(1).strip() if m else ""
    return r


def zeichnung_dreh(m, datei, r):
    """SVG: side view (chuck on the left, blank up to X0 at the free end, rotary axis, where milling happens) and
    end view (cross section at A0)."""
    hy, hz, b = r["halb_y"], r["halb_z"], r["backen"]
    schrift = 6.0
    x_lo = -b - 15.0                                     # Rohling steckt etwa 15 mm im Futter
    futter = 40.0
    rand_l = futter + 26.0
    breite_seite = -x_lo + rand_l + 30.0
    stirn_b = 2 * hy + 50.0
    breite = breite_seite + stirn_b
    hoch_ansicht = 2 * max(hy, hz) + 40.0
    hoehe = 26.0 + hoch_ansicht + 4.5 * schrift + 14.0
    ym = 26.0 + hoch_ansicht / 2                        # Height of the rotary axis in the drawing
    sx = lambda x: rand_l + (x - x_lo)                   # noqa: E731
    sz = lambda z: ym - z                                # noqa: E731
    o = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %s %s" width="%smm" height="%smm" '
         'font-family="Segoe UI, Roboto, Arial, sans-serif" font-size="%s">' % (_n(breite), _n(hoehe), _n(breite), _n(hoehe), _n(schrift)),
         '<rect x="0" y="0" width="%s" height="%s" fill="#f4f1ec"/>' % (_n(breite), _n(hoehe))]
    o.append('<text x="6" y="%s" font-weight="700" font-size="%s">Aufbau · 4. Achse</text>' % (_n(schrift * 1.7), _n(schrift * 1.3)))
    o.append('<text x="%s" y="%s" text-anchor="end">Spannzapfen im Futter, kein L-Winkel, kein Klebeband</text>'
             % (_n(breite - 6), _n(schrift * 1.7)))
    # Chuck (left) with jaws
    rf = max(hy, hz) + 14.0
    o.append('<rect x="%s" y="%s" width="%s" height="%s" rx="3" fill="#8a9099" stroke="#4a4f57" stroke-width="0.6"/>'
             % (_n(sx(-b) - futter), _n(sz(rf)), _n(futter - 6), _n(2 * rf)))
    for z0 in (hz, -hz - 8.0):
        o.append('<rect x="%s" y="%s" width="10" height="8" fill="#5d636b"/>' % (_n(sx(-b) - 10), _n(sz(z0 + 8))))
    o.append('<text x="%s" y="%s" text-anchor="middle">Futter</text>' % (_n(sx(-b) - futter / 2), _n(sz(-rf) + schrift * 1.4)))
    # Blank, where milling happens (orange), rotary axis
    o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#e2b98a" stroke="#5b4026" stroke-width="0.6"/>'
             % (_n(sx(x_lo)), _n(sz(hz)), _n(-x_lo), _n(2 * hz)))
    o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#d65c28" fill-opacity="0.35"/>'
             % (_n(sx(r["x_von"])), _n(sz(hz)), _n(min(0.0, r["x_bis"]) - r["x_von"]), _n(2 * hz)))
    o.append('<path d="M%s %s H%s" stroke="#333" stroke-width="0.4" stroke-dasharray="6 2 1 2"/>'
             % (_n(sx(-b) - futter - 4), _n(ym), _n(sx(0) + 12)))
    o.append('<circle cx="%s" cy="%s" r="2.2" fill="#e3342f"/>' % (_n(sx(0)), _n(ym)))
    o.append('<text x="%s" y="%s" fill="#b3201b">X0 · Y0/Z0 = Achse</text>' % (_n(sx(0) + 4), _n(ym - 3)))
    # Dimensions: jaws → free end, thickness
    yd = sz(-rf) + schrift * 3.2
    o.append('<g stroke="#333" stroke-width="0.35"><path d="M%s %s H%s M%s %s v4 M%s %s v4"/></g>'
             % (_n(sx(-b)), _n(yd), _n(sx(0)), _n(sx(-b)), _n(yd - 2), _n(sx(0)), _n(yd - 2)))
    o.append('<text x="%s" y="%s" text-anchor="middle" font-weight="700">%s mm Backen → freies Ende</text>'
             % (_n(sx(-b / 2)), _n(yd - 1.5), _z(b)))
    o.append('<g stroke="#333" stroke-width="0.35"><path d="M%s %s V%s"/></g>' % (_n(sx(0) + 8), _n(sz(hz)), _n(sz(-hz))))
    o.append('<text x="%s" y="%s" font-weight="700">%s</text>' % (_n(sx(0) + 10), _n(ym + schrift * 1.8), _z(2 * hz)))
    o.append('<text x="%s" y="%s" fill="#555">von vorne, A0</text>' % (_n(sx(r["x_von"])), _n(sz(-hz) + schrift * 1.5)))
    # End view (from the free end): cross section at A0
    cx = breite_seite + stirn_b / 2
    o.append('<rect x="%s" y="%s" width="%s" height="%s" fill="#e2b98a" stroke="#5b4026" stroke-width="0.6"/>'
             % (_n(cx - hy), _n(sz(hz)), _n(2 * hy), _n(2 * hz)))
    o.append('<path d="M%s %s h12 M%s %s v12" stroke="#333" stroke-width="0.4"/>' % (_n(cx - 6), _n(ym), _n(cx), _n(ym - 6)))
    o.append('<text x="%s" y="%s" text-anchor="middle" font-weight="700">%s × %s mm</text>'
             % (_n(cx), _n(sz(-hz) + schrift * 1.6), _z(2 * hy), _z(2 * hz)))
    o.append('<text x="%s" y="%s" text-anchor="middle" fill="#555">Stirnseite, A0%s</text>'
             % (_n(cx), _n(sz(hz) - 3), (": " + _esc(r["a0"])) if r.get("a0") else ""))
    o.append('<text x="6" y="%s" fill="#555" font-size="%s">%s</text>'
             % (_n(hoehe - 4), _n(schrift * 0.85), _esc("%s – %s · %s" % (m.get("projekt") or m.get("titel"), m.get("werkstueck") or "", datei))))
    o.append("</svg>")
    return "\n".join(o) + "\n"


def dreh_fest(dateien_info, werkzeuge, r, res=0.3, vres=0.35, vorher=None):
    """Voxels of the blank (x, y, z at A0) that remain after all files: one height field per A position in the machine frame; a voxel remains if it is above the cut in NO position (as in sim.js).
    vorher = state at the chuck before the last job (same grid): if that job cut a large piece off, the piece is the result (final image), not the remainder in the chuck."""
    hy, hz = r["halb_y"], r["halb_z"]
    x_lo, x_hi = -r["backen"], max(0.0, r["x_bis"])
    R = math.hypot(hy, hz) + 1.0
    lagen = sorted({round(a) % 360 for e in dateien_info for a, k in zip(e["_a"], e["_art"]) if k == 1})
    vx, vy, vz = (max(2, int(math.ceil(v / vres))) for v in (x_hi - x_lo, 2 * hy, 2 * hz))
    xs = x_lo + (np.arange(vx) + 0.5) * vres
    Y, Z = np.meshgrid(-hy + (np.arange(vy) + 0.5) * vres, -hz + (np.arange(vz) + 0.5) * vres, indexing="ij")
    fest = np.ones((vx, vy, vz), dtype=bool)
    for a in lagen:
        rad = math.radians(a)
        oben = hy * abs(math.sin(rad)) + hz * abs(math.cos(rad))
        h, _ = simulieren(dateien_info, werkzeuge, x_hi - x_lo + 2 * res, 2 * R, res, x0=x_lo - res, y0=-R,
                          oben=oben + 0.5, lage=a)
        c, s = math.cos(rad), math.sin(rad)
        y2, z2 = Y * c - Z * s, Y * s + Z * c
        jj = np.floor((y2 + R) / res).astype(int)
        gueltig = (jj >= 0) & (jj < h.shape[0])
        ix = np.clip(np.floor((xs - (x_lo - res)) / res).astype(int), 0, h.shape[1] - 1)
        hx = h[np.clip(jj, 0, h.shape[0] - 1)][:, :, ix]                  # (vy, vz, vx)
        weg = (z2[:, :, None] > hx) & gueltig[:, :, None]
        fest &= ~np.transpose(weg, (2, 0, 1))
    # Whatever is no longer connected to the part in the chuck falls off (this also shows where the assumed box-shaped blank is wider than the real one, e.g. after the blank job with a cut-out contour): only the piece at the chuck remains
    try:
        from scipy import ndimage
        marken, n = ndimage.label(fest)
        am_futter = set(np.unique(marken[0][fest[0]]).tolist()) - {0}
        if vorher is not None and n > 1:
            # After a part is cut off, the part is the free piece that was still attached to the chuck before (chips that were already loose earlier do not count)
            groesse = np.bincount(marken.ravel(), minlength=n + 1)
            drin = np.bincount(marken[vorher], minlength=n + 1)
            frei = [k for k in range(1, n + 1) if k not in am_futter and drin[k] >= 0.9 * groesse[k]]
            if frei:
                k = max(frei, key=lambda k: groesse[k])
                if groesse[k] >= 0.05 * vorher.sum():
                    return marken == k, (x_lo, -hy, -hz), vres
        if am_futter:
            fest &= np.isin(marken, list(am_futter))
    except ImportError:
        pass
    return fest, (x_lo, -hy, -hz), vres


def voxel_netz(fest, ursprung, vres):
    """Surface of the voxels as triangles (one square per free face, wound outward)."""
    x0, y0, z0 = ursprung
    p = np.pad(fest, 1)
    ecken, drei = [], []
    n = 0
    for achse in range(3):
        for richtung in (1, -1):
            nb = np.roll(p, -richtung, axis=achse)
            seite = (p & ~nb)[1:-1, 1:-1, 1:-1]
            i, j, k = np.nonzero(seite)
            if not len(i):
                continue
            base = np.stack([i, j, k], 1).astype(float)
            if richtung == 1:
                base[:, achse] += 1
            a1, a2 = (achse + 1) % 3, (achse + 2) % 3          # cyclic: normal = +axis at a1, a2 ascending
            q = np.repeat(base[:, None, :], 4, axis=1)
            q[:, 1, a1] += 1
            q[:, 2, a1] += 1
            q[:, 2, a2] += 1
            q[:, 3, a2] += 1
            if richtung == -1:
                q = q[:, ::-1, :]
            pts = q.reshape(-1, 3) * vres + np.array([x0, y0, z0])
            m = len(i)
            idx = n + np.arange(m * 4).reshape(m, 4)
            drei += [idx[:, [0, 1, 2]], idx[:, [0, 2, 3]]]
            ecken.append(pts)
            n += m * 4
    e = np.concatenate(ecken).astype(np.float32)
    return e, np.full((len(e), 3), 255, dtype=np.uint8), np.concatenate(drei).astype(np.int32)


def dreh_stufen(mid, teil):
    """Je 4-Achs-Job der Stand danach (fortlaufend am selben Rohling) als Voxel-Netz."""
    m = mappen.mappe(mid)
    ordner = mappen.ordner_fuer(mid)
    werkzeuge = {}
    for d in m["dateien"]:
        for w in d.get("werkzeuge", []):
            werkzeuge[int(w.get("t", 0))] = w
    bisher = []
    fest = None
    for n, x in enumerate(teil["dateien"]):
        e = bahn.lesen(ordner / "makera" / x["datei"])
        bisher.append(e)
        r = dreh_info(bisher[0])
        letzter = n == len(teil["dateien"]) - 1
        fest, ursprung, vres = dreh_fest(bisher, werkzeuge, r, vorher=fest if letzter else None)
        ecken, farbe, dreiecke = voxel_netz(fest, ursprung, vres)
        yield Path(x["datei"]).stem, ecken, farbe, dreiecke, {
            "material": m.get("material", ""), "b_oben": False, "ansichten": list(ANSICHTEN)}


def teil_buchstabe(datei):
    """A lowercase letter as its own word in the file name = part ("01_birdhouse_a_side_wall_right" → "a"), as in mappen.aufspannung_von (UPPERCASE = side A/B, lowercase = part). Otherwise ''."""
    worte = _re.split(r"[_\-\s]+", Path(datei).stem)
    return next((w for w in worte[1:] if _re.fullmatch(r"[a-z]", w)), "")


def seite_von(aufspannung):
    """Side B = flipped: any setup that starts with B (a "B_underside" setup used to run as A, so the final result showed the countersinks of the underside on top). Everything else ("A_topside", "-", "C_laser") = A."""
    return "B" if str(aufspannung or "").strip().upper().startswith("B") else "A"


def teile(mid):
    """Which files work on ONE workpiece (a fixed rule, no guessing case by case). Principle: a project folder = 1 workpiece, and after a successful A the board has already lost a lot of material: all jobs run in sequence on the same part, side B flipped about the long edge. A new board starts only if
    - the file's einrichten.json says "neues_brett": true (or any file says "ergebnis": "einzeln": each file is its own board, like the six birdhouse panels), or
    - length or width of the stock change on the same side (birdhouse A 240 → B 290), or
    - the files carry different part letters (…_a_…, …_b_…): one board per letter, since the machine makes single boards that are then finished, not everything on one board.
    Returns [{"dateien": [{"datei", "seite": "A"|"B", "stock"}] in project folder order}]. 4-axis files are not included."""
    m = mappen.mappe(mid)
    ordner = mappen.ordner_fuer(mid)
    alle = [d for d in m["dateien"] if (ordner / "makera" / d["datei"]).is_file()]
    dreh = [d for d in alle if bahn.lesen(ordner / "makera" / d["datei"]).get("dreh")]
    ds = [d for d in alle if d not in dreh]                                 # 4. Achse: eigenes Teil (Voxel)
    dreh_teil = [{"dreh": True, "dateien": [{"datei": d["datei"], "seite": "A", "stock": [0, 0, 0]} for d in dreh]}] if dreh else []
    # vibemill's own preset in the images folder (for finished project folders without planning data, e.g. a birdhouse); "dateien": per file seite, stock_ecke, stock_lage (added later from EINRICHTEN.md, job folders remain)
    vorgabe = mappen._lies_json(ordner / "bilder" / "werkstuecke.json") or {}
    vd = lambda d: (vorgabe.get("dateien") or {}).get(d["datei"]) or {}  # noqa: E731
    st = lambda d: [float(x) for x in ((d.get("blatt") or {}).get("stock") or m.get("stock") or [0, 0, 0])[:3]]  # noqa: E731
    ecke = lambda d: [float(v) for v in (vd(d).get("stock_ecke") or (d.get("blatt") or {}).get("stock_ecke")  # noqa: E731
                                         or [0, 0])[:2]]

    def eintrag(d):
        e = {"datei": d["datei"], "seite": vd(d).get("seite") or seite_von(d.get("aufspannung")), "stock": st(d),
             "ecke": ecke(d), "lage": lage_von(vd(d).get("stock_lage") or (d.get("blatt") or {}).get("stock_lage"))}
        e["brett"] = brett_mass(e)
        return e
    if vorgabe.get("regel") == "einzeln" or any((d.get("blatt") or {}).get("ergebnis") == "einzeln" for d in ds):
        return [{"dateien": [eintrag(d)]} for d in ds] + dreh_teil
    out = []
    buchst = {d["datei"]: teil_buchstabe(d["datei"]) for d in ds}
    je_teil = len(set(buchst.values())) >= 2 and all(buchst.values())
    for d in ds:
        e, vor = eintrag(d), (out[-1]["dateien"][-1] if out else None)
        anders = vor is not None and vor["seite"] == e["seite"] and \
            [round(v, 2) for v in vor["brett"][:2]] != [round(v, 2) for v in e["brett"][:2]]
        if anders and [round(v, 2) for v in vor["brett"][1::-1]] == [round(v, 2) for v in e["brett"][:2]]:
            # only length and width swapped: the same board, rotated 90° (K4 00a/00b). Without a rotation direction (stock_lage.drehung) no guess is made: the part gets no image (lage_unklar).
            anders = False
            e["unklar"] = ("%s liegt 90° gedreht (%s × %s statt %s × %s), die Drehrichtung fehlt (stock_lage.drehung)"
                           % (Path(d["datei"]).stem, _z(e["stock"][0]), _z(e["stock"][1]), _z(vor["brett"][0]),
                              _z(vor["brett"][1])))
        neu = (not out or (d.get("blatt") or {}).get("neues_brett") is True
               or (je_teil and buchst[d["datei"]] != buchst[vor["datei"]]) or anders)
        if neu:
            out.append({"dateien": []})
        out[-1]["dateien"].append(e)
    return out + dreh_teil


def lage_von(v):
    """stock_lage: {"ecke": [x, y], "winkel": degrees counter-clockwise, "drehung": 0|90|-90|180}.
    ecke = actual front-left corner of this file's stock (as given in its "stock"), winkel = rotation of the board about it (the pins set it at an angle), drehung = how the board is turned relative to its normal position (first file of the side), counter-clockwise (K4 00a/00b: "right" toward the back = 90). → validated or None."""
    if not isinstance(v, dict):
        return None
    try:
        e = [float(v["ecke"][0]), float(v["ecke"][1])]
        w, dr = float(v.get("winkel") or 0.0), int(v.get("drehung") or 0)
    except (KeyError, TypeError, ValueError, IndexError):
        return None
    if dr not in (0, 90, -90, 180) or not math.isfinite(w) or abs(w) > 45:
        return None
    return {"ecke": e, "winkel": w, "drehung": dr}


def brett_mass(x):
    """Board size in its normal position: the stock of this file, with length and width swapped for drehung ±90."""
    L, B, T = (list(x["stock"]) + [0, 0, 0])[:3]
    return [B, L, T] if (x.get("lage") or {}).get("drehung") in (90, -90) else [L, B, T]


def ins_brett(e, x):
    """Toolpath of a file (bahn.lesen) in the coordinates of its board (front-left corner = 0/0, normal position): without a position only shifted by stock_ecke, with stock_lage rotated back and, if needed, turned by 90°/180°. → copy of e."""
    X, Y = np.asarray(e["_x"], dtype=float), np.asarray(e["_y"], dtype=float)
    lage = x.get("lage")
    if not lage:
        u, v = X - x["ecke"][0], Y - x["ecke"][1]
    else:
        w = math.radians(lage["winkel"])
        c, s = math.cos(w), math.sin(w)
        dx, dy = X - lage["ecke"][0], Y - lage["ecke"][1]
        u, v = c * dx + s * dy, -s * dx + c * dy
        Lf, Bf = float(x["stock"][0]), float(x["stock"][1])
        if lage["drehung"] == 90:
            u, v = v, Lf - u
        elif lage["drehung"] == -90:
            u, v = Bf - v, u
        elif lage["drehung"] == 180:
            u, v = Lf - u, Bf - v
    out = dict(e)
    out["_x"], out["_y"] = u, v
    return out


def lage_pruefen(teil, infos, werkzeuge):
    """Is the position correct? In board coordinates: lasered points more than LAGE_LASER_MM beside the board, or milled in the wood (Z below the top surface) farther beside the board than the cutter is wide → reason (then no image), otherwise "". infos: ins_brett() per file."""
    for x, e in zip(teil["dateien"], infos):
        if x.get("unklar"):
            return x["unklar"]
        L, B = teil["brett_b" if x["seite"] == "B" else "brett_a"][:2]
        art = np.asarray(e["_art"])
        if len(art) == 0:
            continue
        X, Y, Z = e["_x"], e["_y"], np.asarray(e["_z"], dtype=float)
        weg = np.maximum.reduce([-X, X - L, -Y, Y - B, np.zeros_like(X)])
        seg = np.arange(len(art))
        bis = np.maximum(weg[seg], weg[seg + 1])
        las = art == 2
        if las.any() and bis[las].max() > LAGE_LASER_MM:
            return "%s: gelaserte Punkte bis %s mm neben dem Brett (%s × %s)" % (
                Path(x["datei"]).stem, _z(round(float(bis[las].max()), 1)), _z(L), _z(B))
        fr = (art == 1) & (np.minimum(Z[seg], Z[seg + 1]) < -LAGE_TIEF_MM)
        if fr.any():
            d = np.array([float((werkzeuge.get(int(t)) or {}).get("d") or 3.175) for t in np.asarray(e["_wz"])[seg]])
            # Facing runs a few mm over the edge (4 mm, under 1% of the path), and dowel pins and strips on the spoilboard are intended: the position is only wrong when a significant part of the milling path in the wood lies more than one cutter width beside the board (a shifted corner: a whole strip)
            xy = np.hypot(X[seg + 1] - X[seg], Y[seg + 1] - Y[seg])
            zu = fr & (bis > d)
            anteil = float(xy[zu].sum()) / max(float(xy[fr].sum()), 1e-9)
            if zu.any() and anteil > LAGE_FRAES_ANTEIL:
                i = int(np.argmax(np.where(zu, bis, -1)))
                return "%s: %s %% des Fräswegs mehr als einen Fräser (%s mm) neben dem Brett (%s × %s), bis %s mm" % (
                    Path(x["datei"]).stem, _z(round(100 * anteil)), _z(d[i]), _z(L), _z(B), _z(round(float(bis[i]), 1)))
    return ""


def ergebnis_name(name, ansicht):
    return ERGEBNIS % ("%s_%s" % (name, ansicht))


MANIFEST = "ergebnis.json"


def stufen_rechnen(mid, teil, res=None):
    """After a successful A the board has already lost a lot of material, so each job shows the state AFTER that job, continuing over the earlier jobs on the same part. Jobs on side B show the part with side B up (as it then lies in the mill). Returns per job (file stem, vertices, colors, triangles, info) as a generator, so only one mesh is in memory at a time."""
    m = mappen.mappe(mid)
    ordner = mappen.ordner_fuer(mid)
    brett_seiten(teil)
    L, B, T = teil["brett_a"]
    if not (L > 0 and B > 0 and T > 0):
        raise ValueError("Stock-Maß unbekannt")
    Lb, Bb = teil["brett_b"][:2]
    # Every file in the coordinates of its board (ins_brett): stock_ecke per file (without it the part was shifted by 39 mm), also tilt and 90° rotation (stock_lage; without it the engraving appeared tilted and beyond the edge in the image).
    res = res or max(0.25, round(max(L, B) / 700.0, 2))
    werkzeuge = werkzeuge_von(m)
    oben_st = unten_st_b = None                        # (height field, laser) side A or side B (in B coordinates)
    zweiseitig = any(x["seite"] == "B" for x in teil["dateien"])
    from . import harz as harz_mod                        # (casting happens between the jobs, so the pockets are full afterward)
    guesse, harz = harz_mod.guesse(m, teil), {}
    for n, x in enumerate(teil["dateien"]):
        for g in guesse:
            if g["nach"] == n and n:
                y = teil["dateien"][n - 1]
                if y["seite"] == "B" and unten_st_b is not None:
                    unten_st_b = (harz_mod.giesse(np.asarray(unten_st_b[0]), g, y, res), *unten_st_b[1:])
                elif y["seite"] != "B" and oben_st is not None:
                    oben_st = (harz_mod.giesse(np.asarray(oben_st[0]), g, y, res, harz), *oben_st[1:])
        e = ins_brett(bahn.lesen(ordner / "makera" / x["datei"]), x)
        if x["seite"] == "B":
            unten_st_b = simulieren([e], werkzeuge, Lb, Bb, res, unten_st_b)
        else:
            oben_st = simulieren([e], werkzeuge, L, B, res, oben_st)
        ny, nx = int(math.ceil(B / res)), int(math.ceil(L / res))
        hA, lA = oben_st if oben_st is not None else (np.zeros((ny, nx)), np.zeros((ny, nx), dtype=bool))
        oben = np.maximum(hA, -T)
        unten = np.full(oben.shape, -T)
        l_unten = np.zeros(oben.shape, dtype=np.float32)           # (how dark, not just whether; laserton.py)
        if unten_st_b is not None:
            # Side B lies with its own corner in the L-shaped corner: front = the (possibly milled) back edge of A, left = the left end face. Hence x_A = x_B + (L_A − L_B), y_A = B_B − y_B (e.g. 3 mm).
            hb, lb = unten_st_b
            xa = (np.arange(nx) + 0.5) * res
            ya = (np.arange(ny) + 0.5) * res
            ib = np.floor((xa - (L - Lb)) / res).astype(int)
            jb = np.floor((Bb - ya) / res).astype(int)
            ok_i, ok_j = (ib >= 0) & (ib < hb.shape[1]), (jb >= 0) & (jb < hb.shape[0])
            hb_a = np.zeros(oben.shape)
            J, I = np.ix_(np.nonzero(ok_j)[0], np.nonzero(ok_i)[0])
            hb_a[J, I] = hb[np.ix_(jb[ok_j], ib[ok_i])]
            l_unten[J, I] = lb[np.ix_(jb[ok_j], ib[ok_i])]
            unten = np.maximum(unten, -T - hb_a)
        b_oben = x["seite"] == "B"
        if b_oben:                                     # show flipped: B up, as it lies in the mill
            oben, unten = (-T - unten)[::-1, :], (-T - oben)[::-1, :]
            l_o, l_u = l_unten[::-1, :], lA[::-1, :]
        else:
            l_o, l_u = lA, l_unten
        letzter = n == len(teil["dateien"]) - 1
        teil_maske = nur_teile(oben, unten, T) if letzter else None
        if teil_maske is not None:                     # Final image: only the separated part, without the remaining board
            oben = np.where(teil_maske, oben, unten)
        ecken, farbe, dreiecke = netz(oben, unten, l_o, res)
        if harz and not b_oben:
            mat = (oben - unten) > 0.05
            for eckmaske, ton in harz_mod.farben(mat, harz, oben, lambda w: _ecken(w.astype(float), mat)):
                farbe[:eckmaske.size][eckmaske.reshape(-1)] = ton
        if l_u.any():
            n_e = (oben.shape[0] + 1) * (oben.shape[1] + 1)
            mat = (oben - unten) > 0.05
            farbe[n_e:][(_ecken(l_u.astype(float), mat) > 0.25).reshape(-1)] = (40, 24, 14)
        if teil_maske is not None:                     # remove unused vertices, otherwise Blender frames the whole board
            ecken, farbe, dreiecke = kompakt(ecken, farbe, dreiecke)
        yield Path(x["datei"]).stem, ecken, farbe, dreiecke, {
            "L": L, "B": B, "T": T, "res": res, "material": m.get("material", ""), "b_oben": b_oben,
            # B up: "bottom" shows the already milled side A; the last two-sided part is also shown from below
            "ansichten": list(ANSICHTEN if (b_oben or (zweiseitig and letzter)) else ANSICHTEN[:2])}


def brett_seiten(teil):
    """Board size per side in normal position (first file of the side) into teil["brett_a"] / teil["brett_b"]."""
    a = next((x for x in teil["dateien"] if x["seite"] != "B"), teil["dateien"][0])
    b = next((x for x in teil["dateien"] if x["seite"] == "B"), a)
    teil["brett_a"] = [float(v) for v in (a.get("brett") or brett_mass(a))]
    teil["brett_b"] = [float(v) for v in (b.get("brett") or brett_mass(b))]
    return teil


def werkzeuge_von(m):
    out = {}
    for d in m["dateien"]:
        for w in d.get("werkzeuge", []):
            out[int(w.get("t", 0))] = w
    return out


def lage_unklar(mid, teil):
    """Position check of a part before computing: reason or "" (4th axis: "")."""
    if teil.get("dreh"):
        return ""
    ordner = mappen.ordner_fuer(mid)
    brett_seiten(teil)
    infos = [ins_brett(bahn.lesen(ordner / "makera" / x["datei"]), x) for x in teil["dateien"]]
    return lage_pruefen(teil, infos, werkzeuge_von(mappen.mappe(mid)))


def nur_teile(oben, unten, T):
    """If after the last job a part is cut free all around from the board (holding tabs up to min(2.5 mm, 0.3·T) count as cut through), the final image shows only the part: pieces that do not touch the board edge, without slugs in their holes. Returns the cell mask or None (nothing cut free, e.g. a relief or engraving across the whole board)."""
    try:
        from scipy import ndimage
    except ImportError:
        return None
    dick = oben - unten
    marken, n = ndimage.label(dick > min(2.5, 0.3 * T))
    if n < 2:
        return None
    rand = set(np.concatenate([marken[0], marken[-1], marken[:, 0], marken[:, -1]]).tolist()) - {0}
    groesse = np.bincount(marken.ravel(), minlength=n + 1)
    innen = sorted((k for k in range(1, n + 1) if k not in rand), key=lambda k: -groesse[k])
    if not innen or groesse[innen[0]] < 0.02 * dick.size:
        return None
    behalten = np.zeros(dick.shape, dtype=bool)
    for k in innen:
        if groesse[k] < 0.05 * groesse[innen[0]]:
            break
        stueck = marken == k
        if (ndimage.binary_fill_holes(behalten) & stueck).any():
            continue                                   # Butzen in einem Loch eines Teils
        behalten |= stueck
    return ndimage.binary_fill_holes(behalten) & (dick > 0.05)   # thin areas in the part (pockets) belong to it


def kompakt(ecken, farbe, dreiecke):
    """Only the vertices used by a triangle (renumbered)."""
    benutzt, neu = np.unique(dreiecke, return_inverse=True)
    return ecken[benutzt], farbe[benutzt], neu.reshape(dreiecke.shape).astype(np.int32)


BLENDER_SKRIPT = Path(__file__).with_name("bilder_blender.py")


def rendern(mid, melden=print):
    """Per job the state afterward (continuing per part): mesh → PLY → Blender → <project>/bilder/ergebnis_<job>_<view>.png.
    Also bilder/ergebnis.json: per part the jobs in order (the project shows the last = the final result).
    Old ergebnis_*.png that no longer belong are deleted."""
    blender = blender_pfad()
    if not blender:
        raise RuntimeError("Blender nicht gefunden")
    ziel = mappen.ordner_fuer(mid) / "bilder"
    ziel.mkdir(exist_ok=True)
    arbeit = Path.home() / ".vibemill" / "bilder"
    arbeit.mkdir(parents=True, exist_ok=True)
    namen, manifest, unklar = [], {"teile": [], "fassung": FASSUNG}, []
    for teil in teile(mid):
        manifest["teile"].append([Path(x["datei"]).stem for x in teil["dateien"]])
        grund = lage_unklar(mid, teil)
        if grund:                                      # better no image than a wrong one (vibeFab then shows none)
            melden("Lage unklar, kein Bild: " + grund)
            unklar.append(grund)
            continue
        for stamm_job, ecken, farbe, dreiecke, info in (dreh_stufen(mid, teil) if teil.get("dreh")
                                                          else stufen_rechnen(mid, teil)):
            melden("%s: Blender (%d Dreiecke) …" % (stamm_job, len(dreiecke)))
            stamm = "".join(c if c.isalnum() else "_" for c in mid + "_" + stamm_job)
            ply = arbeit / (stamm + ".ply")
            ply_schreiben(ply, ecken, farbe, dreiecke)
            auftrag = {"ply": str(ply), "ziel": str(ziel), "muster": ERGEBNIS % (stamm_job + "_%s"),
                       "farbe": farbe_fuer(info["material"]), "ansichten": info["ansichten"]}
            auftrag_pfad = arbeit / (stamm + ".json")
            auftrag_pfad.write_text(json.dumps(auftrag), encoding="utf-8")
            r = subprocess.run([blender, "-b", "--factory-startup", "-noaudio", "--python", str(BLENDER_SKRIPT), "--",
                                str(auftrag_pfad)], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=1800)
            if r.returncode != 0 or "FERTIG" not in r.stdout:
                raise RuntimeError("Blender: " + (r.stderr or r.stdout)[-800:])
            for pfad in (ply, auftrag_pfad):
                try:
                    pfad.unlink()
                except OSError:
                    pass
            namen += [ergebnis_name(stamm_job, a) for a in info["ansichten"]]
    if unklar:
        manifest["lage_unklar"] = "; ".join(unklar)
    (ziel / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    for p in ziel.glob("ergebnis_*.png"):
        if p.name not in namen:
            try:
                p.unlink()
            except OSError:
                pass
    return namen


def render_befehl(mid):
    """Render on the PC: under a lease (vibemill platz lauf, rank 4 = background) with uv and pinned versions."""
    from .. import pfade
    import shutil
    innen = [shutil.which("uv") or "uv", "run", "--no-project", "--python", "3.12"]
    for p in PAKETE:
        innen += ["--with", p]
    innen += ["python", "-m", "vibemill.app.bilder", "--render", mid]
    return [str(pfade.WURZEL / ".venv" / "Scripts" / "python.exe"), "-m", "vibemill.cli", "platz", "lauf", "--gb", "3",
            "--rang", "4", "--zweck", "vibemill bilder %s" % mid, "--wer", "vibemill-bilder", "--warten", "120", "--"] + innen


def im_hintergrund(mid):
    """Render as a separate process (vibemill bereit does not wait for it). Log: ~/.vibemill/bilder/<project>.log.
    Only on the PC (Windows, Blender present); in the container only the drawing is produced."""
    if os.name != "nt" or not blender_pfad():
        return False
    from .. import pfade
    arbeit = Path.home() / ".vibemill" / "bilder"
    arbeit.mkdir(parents=True, exist_ok=True)
    log = open(arbeit / ("".join(c if c.isalnum() else "_" for c in mid) + ".log"), "w", encoding="utf-8")
    flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP | 0x00004000   # BELOW_NORMAL
    subprocess.Popen(render_befehl(mid), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                     cwd=str(pfade.WURZEL), creationflags=flags, close_fds=True,
                     env=dict(os.environ, PYTHONIOENCODING="utf-8"))
    return True


def veraltet_von(ordner):
    """Does the project have images from an older version of the drawing code (ergebnis.json without or with a smaller "fassung")? Without a manifest: False (never rendered, bereit does that)."""
    man = mappen._lies_json(Path(ordner) / "bilder" / MANIFEST)
    if not isinstance(man, dict):
        return False
    try:
        f = int(man.get("fassung") or 1)
    except (TypeError, ValueError):
        return True
    return any(n not in NUR_BETROFFEN or NUR_BETROFFEN[n](ordner) for n in range(f + 1, FASSUNG + 1))


def neu_zeichnen(zuerst=(), alle=False, melden=print):
    """Regenerate images for folders with old images (or all): first the drawings, then one render per folder under its own lease
    (rank 4, one after another). first: these folders go first (the user is looking at them right now). Never laser by hand (hand/: the
    user's own images). → {folder: "ok" | error}"""
    liste = [mid for mid, o, _ in mappen.mappen_ordner() if not mappen.ist_hand(mid) and (alle or veraltet_von(o))]
    liste = [m for m in zuerst if m in liste or alle] + [m for m in liste if m not in zuerst]
    out = {}
    for mid in liste:
        try:
            zeichnungen(mid)
            r = subprocess.run(render_befehl(mid), capture_output=True, text=True, encoding="utf-8", errors="replace",
                               cwd=str(Path(__file__).resolve().parents[2]), timeout=6 * 3600,
                               env=dict(os.environ, PYTHONIOENCODING="utf-8"))
            out[mid] = "ok" if r.returncode == 0 else ((r.stdout or "") + (r.stderr or "")).strip()[-300:]
        except Exception as ex:  # noqa: BLE001 - eine Mappe hält die anderen nicht auf
            out[mid] = "%s: %s" % (type(ex).__name__, ex)
        melden("%s: %s" % (mid, out[mid]))
    return out


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if "--veraltet" in sys.argv or "--alle" in sys.argv:          # at night / after a new version
        erg = neu_zeichnen(zuerst=args, alle="--alle" in sys.argv, melden=lambda t: print(t, flush=True))
        print("FERTIG: %d Mappen, %d mit Fehler" % (len(erg), sum(1 for v in erg.values() if v != "ok")), flush=True)
        sys.exit(0)
    if not args:
        print(__doc__)
        sys.exit(2)
    for mid in args:
        try:
            if "--render" in sys.argv:                       # already under a lease and with numpy (render_befehl)
                print("Render: " + ", ".join(rendern(mid, lambda t: print(t, flush=True))), flush=True)
            else:
                print("Zeichnung: " + ", ".join(zeichnungen(mid)), flush=True)
                if "--nur-zeichnung" not in sys.argv:
                    print("Render im Hintergrund: %s" % im_hintergrund(mid), flush=True)
        except Exception as ex:  # noqa: BLE001
            print("FEHLER %s: %s" % (mid, ex), flush=True)
            sys.exit(1)

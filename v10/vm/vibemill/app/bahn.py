# -*- coding: utf-8 -*-
"""Read the G-code of a Carvera file: path points, tools, tool changes and a time axis.

Standard library only (the server does no heavy computing). The time axis is a model:
- G1/G2/G3: distance / feed, plus acceleration and braking (trapezoid, A_MM_S2) when the path bends by more than ECKE_GRAD. So rasters with many short Z moves automatically take almost twice as long as distance/feed (rule A17), contours almost exactly as long.
- G0: rapid EIL_XY / EIL_Z.
- M6: tool change = event of WECHSEL_S seconds (changed by hand, the machine measures afterward).
Same file -> same numbers (deterministic).
"""
import base64
import hashlib
import math
import re
import struct
import threading
from array import array
from pathlib import Path

A_MM_S2 = 350.0          # Acceleration with a stop at every corner. Calibrated on a real job (engraving bit T3 real
                         # 162 min, model 164 min); gives the factor ~1.9 from A17 for rasters
ECKE_GRAD = 20.0
EIL_XY = 3000.0          # mm/min
EIL_Z = 1500.0
WECHSEL_S = 90.0         # manual change + length measurement, estimate
LASER_T = 8888           # this is what the Carvera firmware calls the laser module (tool change at M321)
PROBE_T = 0              # the probe (probing Z before the program requires it first)
TASTER_3D_T = 9999       # the 3D probe (Makera 3D Wired Probe; firmware ATCHandler.cpp: measures it in like the probe)
BOGEN_GRAD = 5.0

_WORT = re.compile(r"([A-Z])\s*([-+]?\d*\.?\d+)")
_CACHE = {}
# vibemill once hit the 1 GB memory limit 20 s after every start (OOM loop, a project with 5 files of 20–36 MB): every status request read and parsed the same large files again at the same time. Hence: cached by (path, mtime, size), without re-reading the file for the SHA, and only ONE parse at a time (the others wait and use its result).
_PFADE = {}
_PARSE = threading.Lock()


def _woerter(zeile):
    # First parenthesized comments, then ";": a ";" INSIDE a parenthesized comment once cut the line off, and "(… X0 = free end of blank; …)" produced phantom moves (4th-axis part).
    kommentar = ""
    m = re.search(r"\(([^)]*)\)", zeile)
    if m:
        kommentar = m.group(1)
    z = re.sub(r"\([^)]*\)", " ", zeile).split(";", 1)[0].upper()
    return [(a, float(b)) for a, b in _WORT.findall(z)], kommentar


def _dauer(d, v_mm_min, halt):
    """Seconds for distance d at feed v; with stop = trapezoid (accelerate + brake)."""
    if d <= 0:
        return 0.0
    v = max(v_mm_min, 1.0) / 60.0
    if not halt:
        return d / v
    if d >= v * v / A_MM_S2:
        return d / v + v / A_MM_S2
    return 2.0 * math.sqrt(d / A_MM_S2)


def lesen(pfad):
    """Reads the file once (cache by path + mtime + size, then SHA-256). Returns a dict with points and time axis. Only one parse at a time."""
    try:
        st = Path(pfad).stat()
        schl = (str(pfad), st.st_mtime_ns, st.st_size)
    except OSError:
        schl = None
    erg = _PFADE.get(schl) if schl else None
    if erg is not None:
        return erg
    with _PARSE:
        erg = _PFADE.get(schl) if schl else None
        if erg is None:
            erg = _lesen(pfad)
            if schl:
                if len(_PFADE) > 48:
                    _PFADE.clear()
                _PFADE[schl] = erg
    return erg


def _lesen(pfad):
    roh = Path(pfad).read_bytes()
    sha = hashlib.sha256(roh).hexdigest()
    if sha in _CACHE:
        return _CACHE[sha]
    text = roh.decode("ascii", "replace")
    xs, ys, zs, ts = array("f"), array("f"), array("f"), array("f")
    art, wz, zeilen = array("B"), array("H"), array("I")      # je Segment (Punkt i-1 -> i)
    drehung = array("f")                                      # per segment: 4th-axis position (A in degrees)
    a_akt, a_gesehen = 0.0, False
    ereignisse = []
    pos = [None, None, None]
    modus, f, t_akt, laser, spindel = 0, 0.0, 0, False, 0
    t = 0.0
    letzte_richtung = None
    g53_xy = False
    kopf = []
    g1_min = [math.inf, math.inf, math.inf]
    g1_max = [-math.inf, -math.inf, -math.inf]
    abschnitt = ""
    zeit_je_wz = {}
    weg_je_wz = {}
    # Where the milling time goes (in one project: 60% rapids and plunges, 20% braking at stair corners, a lot of cutting in the air). Milling only, no laser; seconds from the same model.
    anteile = {"fahrt": 0.0, "ecken": 0.0, "eintauchen": 0.0, "eilgang": 0.0}
    zaehler = {"eilgang_kurz": 0, "treppe": 0, "eintauchen": 0}
    letzte_art = [None]                     # direction of the last G1: "xy", "z" or "schraeg"

    def punkt(p, a, ln, halt_moeglich=True):
        nonlocal t, letzte_richtung
        if pos[0] is None or pos[1] is None or pos[2] is None:
            for i in range(3):
                pos[i] = p[i] if p[i] is not None else (pos[i] if pos[i] is not None else 0.0)
            if not xs:
                xs.append(pos[0]); ys.append(pos[1]); zs.append(pos[2]); ts.append(t)
            return
        q = [p[i] if p[i] is not None else pos[i] for i in range(3)]
        dx, dy, dz = q[0] - pos[0], q[1] - pos[1], q[2] - pos[2]
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        if d < 1e-9:
            return
        r = (dx / d, dy / d, dz / d)
        fraesen = not laser and t_akt not in (PROBE_T, LASER_T, TASTER_3D_T)
        if a == 0:
            dxy = math.hypot(dx, dy)
            dt = max(dxy / (EIL_XY / 60.0), abs(dz) / (EIL_Z / 60.0)) + 0.05
            letzte_richtung = None
            letzte_art[0] = None
            if fraesen:
                anteile["eilgang"] += dt
                zaehler["eilgang_kurz"] += d < 3.0
        else:
            halt = True
            nach_eilgang = letzte_richtung is None
            if letzte_richtung is not None and halt_moeglich:
                c = sum(r[i] * letzte_richtung[i] for i in range(3))
                halt = c < math.cos(math.radians(ECKE_GRAD))
            dt = _dauer(d, f, halt)
            letzte_richtung = r
            if fraesen:
                rein = d / (max(f, 1.0) / 60.0)
                if nach_eilgang and dz < 0 and -dz >= 0.7 * d:     # Anfahren nach dem Eilgang: senkrecht hinein
                    anteile["eintauchen"] += dt
                    zaehler["eintauchen"] += 1
                else:
                    anteile["fahrt"] += rein
                    anteile["ecken"] += max(0.0, dt - rein)
                art_jetzt = "z" if abs(dx) + abs(dy) < 1e-6 else "xy" if abs(dz) < 1e-6 else "schraeg"
                if d < 1.0 and {art_jetzt, letzte_art[0]} == {"z", "xy"}:
                    zaehler["treppe"] += 1               # short X/Y step and Z step separate: corner with stop
                letzte_art[0] = art_jetzt
            for i in range(3):
                g1_min[i] = min(g1_min[i], pos[i], q[i])
                g1_max[i] = max(g1_max[i], pos[i], q[i])
            weg_je_wz[t_akt] = weg_je_wz.get(t_akt, 0.0) + d
        t += dt
        zeit_je_wz[t_akt] = zeit_je_wz.get(t_akt, 0.0) + dt
        xs.append(q[0]); ys.append(q[1]); zs.append(q[2]); ts.append(t)
        art.append(2 if (a == 1 and laser and spindel) else a)
        wz.append(t_akt if not laser else 0)
        zeilen.append(ln)
        drehung.append(a_akt)
        pos[:] = q

    for ln, zeile in enumerate(text.splitlines(), 1):
        w, kommentar = _woerter(zeile)
        if kommentar and not w:
            if ln <= 12:
                kopf.append(kommentar)
            if kommentar.startswith("==="):
                abschnitt = kommentar.strip("= ").strip()
            continue
        if not w:
            continue
        d = {}
        gs, ms = [], []
        for a, v in w:
            if a == "G":
                gs.append(int(round(v)))
            elif a == "M":
                ms.append(int(round(v)))
            else:
                d[a] = v
        if "T" in d and 6 in ms:
            neu = int(d["T"])
            ereignisse.append({"art": "wechsel", "t": round(t, 2), "punkt": len(xs) - 1, "T": neu,
                               "zeile": ln, "abschnitt": abschnitt})
            t += WECHSEL_S
            t_akt = neu
            letzte_richtung = None
            pos[:] = [None, None, None]
        if 321 in ms:
            # M321 = laser on. The Carvera firmware requires a tool change to "tool 8888" (mount the laser module) and halts there (a job once waited at line 10 for T8888).
            if not laser and t_akt != LASER_T:
                ereignisse.append({"art": "wechsel", "t": round(t, 2), "punkt": len(xs) - 1, "T": LASER_T,
                                   "zeile": ln, "abschnitt": abschnitt or "Laser"})
                t += WECHSEL_S
                t_akt = LASER_T
                letzte_richtung = None
            laser = True
            ereignisse.append({"art": "laser_an", "t": round(t, 2), "punkt": len(xs) - 1, "zeile": ln})
        if 322 in ms:
            laser = False
        if 3 in ms:
            spindel = 1
        if 5 in ms:
            spindel = 0
        if 4 in gs and "P" in d:
            t += d["P"]                      # G4 P in Sekunden (M15)
        if 28 in gs:
            letzte_richtung = None
            continue
        if "F" in d:
            f = d["F"]
        if "A" in d:
            # 4th axis: A rotates only in rapid moves between layers. The position applies to all following segments; rotating costs some time (rapid move of the rotary axis, estimated).
            if abs(d["A"] - a_akt) > 1e-6:
                t += 0.5 + abs(d["A"] - a_akt) / 180.0
            a_akt, a_gesehen = d["A"], True
        for g in gs:
            if g in (0, 1, 2, 3):
                modus = g
        if 53 in gs:                         # Maschinenkoordinaten (G53 G0 Z-3 …): keine Bahn ab Nullpunkt [M16]
            g53_xy = g53_xy or "X" in d or "Y" in d
            letzte_richtung = None
            continue
        if not any(k in d for k in "XYZ"):
            continue
        ziel = [d.get("X"), d.get("Y"), d.get("Z")]
        if modus in (2, 3) and pos[0] is not None:
            cx, cy = pos[0] + d.get("I", 0.0), pos[1] + d.get("J", 0.0)
            ex = ziel[0] if ziel[0] is not None else pos[0]
            ey = ziel[1] if ziel[1] is not None else pos[1]
            ez = ziel[2] if ziel[2] is not None else pos[2]
            r0 = math.hypot(pos[0] - cx, pos[1] - cy)
            a0 = math.atan2(pos[1] - cy, pos[0] - cx)
            a1 = math.atan2(ey - cy, ex - cx)
            if modus == 2:
                while a1 >= a0 - 1e-12:
                    a1 -= 2 * math.pi
            else:
                while a1 <= a0 + 1e-12:
                    a1 += 2 * math.pi
            n = max(2, int(math.ceil(abs(a1 - a0) / math.radians(BOGEN_GRAD))))
            z0 = pos[2]
            for i in range(1, n + 1):
                s = i / n
                a = a0 + (a1 - a0) * s
                p = [cx + r0 * math.cos(a), cy + r0 * math.sin(a), z0 + (ez - z0) * s]
                if i == n:
                    p = [ex, ey, ez]
                punkt(p, 1, ln, halt_moeglich=True)
        else:
            punkt(ziel, 0 if modus == 0 else 1, ln)

    if not xs:
        xs.append(0.0); ys.append(0.0); zs.append(0.0); ts.append(0.0)
    werkzeuge = sorted({e["T"] for e in ereignisse if e["art"] == "wechsel" and e["T"] != LASER_T})
    erg = {
        "sha256": sha,
        "punkte": len(xs),
        "kopf": kopf,
        "dauer_s": round(t, 1),
        "werkzeuge": werkzeuge,
        "zeit_je_wz_s": {str(k): round(v, 1) for k, v in sorted(zeit_je_wz.items())},
        "weg_je_wz_m": {str(k): round(v / 1000.0, 2) for k, v in sorted(weg_je_wz.items())},
        "anteile_s": {k: round(v, 1) for k, v in anteile.items()},
        "zaehler": dict(zaehler),
        "ereignisse": ereignisse,
        "g1_min": [round(v, 3) if math.isfinite(v) else None for v in g1_min],
        "g1_max": [round(v, 3) if math.isfinite(v) else None for v in g1_max],
        "laser": any(e["art"] == "laser_an" for e in ereignisse),
        "dreh": a_gesehen,
        "a_lagen": sorted({round(v, 3) for v in drehung}) if a_gesehen else [],
        "rohling_dreh": _rohling_dreh(kopf, drehung, art, xs, zs) if a_gesehen else None,
        "_a": drehung,
        "_x": xs, "_y": ys, "_z": zs, "_t": ts, "_art": art, "_wz": wz, "_zeile": zeilen, "g53_xy": g53_xy,
    }
    if len(_CACHE) > 24:
        _CACHE.clear()
    _CACHE[sha] = erg
    return erg


LEER_AB_S = 30 * 60      # shorter files are not checked by laufzeit_hinweis
LEER_ANTEIL = 0.55       # from this share of the milling time on, rapids + plunging + corner stops make bereit give a hint


def _zahl(n):
    return "{:,}".format(int(n)).replace(",", ".")


def _stunden(s):
    return ("%.1f h" % (s / 3600.0)).replace(".", ",") if s >= 5400 else "%d min" % round(s / 60.0)


def laufzeit_hinweis(erg):
    """Hint for vibemill bereit when a milling file spends its time mostly on non-cutting moves. Reason: files of a relief took 9-15 h each, only a little over 20% of it travel at feed rate. The rest was hopping (G0 up, across, down, slow plunge) and braking at stair-step corners (separate X/Y and Z steps). Waiting that long for such fine operations is not acceptable. A hint while building, never a block and nothing on the mill. None if the file is short or the time is mostly travel."""
    a, z = erg.get("anteile_s") or {}, erg.get("zaehler") or {}
    ges = sum(a.values())
    if ges < LEER_AB_S or ges - a.get("fahrt", 0.0) < LEER_ANTEIL * ges:
        return None
    pct = lambda k: round(100.0 * a.get(k, 0.0) / ges)
    teile = ["Laufzeit %s, davon nur %d %% Fahrt mit Vorschub (Eilgang %d %%, Eintauchen %d %%, Bremsen an Ecken %d %%)"
             % (_stunden(ges), pct("fahrt"), pct("eilgang"), pct("eintauchen"), pct("ecken"))]
    if z.get("treppe", 0) >= 1000 and a.get("ecken", 0.0) >= 0.1 * ges:
        teile.append("%s Treppenecken (X/Y- und Z-Schritt getrennt, die Fräse hält an jeder): Punkte schräg verbinden, "
                     "G1 X… Y… Z… in einer Zeile" % _zahl(z["treppe"]))
    if z.get("eilgang_kurz", 0) >= 1000 and a.get("eilgang", 0.0) + a.get("eintauchen", 0.0) >= 0.3 * ges:
        teile.append("%s Eilgänge unter 3 mm: auf einer Fläche unten durchfahren statt hochzuhüpfen, sonst niedriger "
                     "abheben" % _zahl(z["eilgang_kurz"]))
    if a.get("eintauchen", 0.0) >= 0.15 * ges:
        teile.append("%s-mal Eintauchen, zusammen %s: im Eilgang dichter heran, nur den letzten Rest langsam"
                     % (_zahl(z.get("eintauchen", 0)), _stunden(a["eintauchen"])))
    return "; ".join(teile)


LASER_LANG_MM = 20.0           # minimum length of the conspicuous burn segment
LASER_FAKTOR = 10.0            # ... and by this factor longer than the second longest
LASER_MIN_ZAHL = 5             # only from this many burned segments on is "all the others" a meaningful statement


def laser_ausreisser(erg):
    """Hint for vibemill bereit: a single burned segment (G1 with laser on) much longer than all the others. Case: after a rework the approach move was missing from the head, the laser burned a 159 mm line across the board, all other segments at most 5 mm; bereit noticed nothing.
    -> text or None. Never a block: real long lines exist."""
    xs, ys, art, zl = erg["_x"], erg["_y"], erg["_art"], erg.get("_zeile") or []
    best, zweit, zahl = None, 0.0, 0
    for j in range(min(len(art), len(xs) - 1)):
        if art[j] != 2:
            continue
        zahl += 1
        d = math.hypot(xs[j + 1] - xs[j], ys[j + 1] - ys[j])
        if best is None or d > best[0]:
            if best is not None:
                zweit = max(zweit, best[0])
            best = (d, j)
        else:
            zweit = max(zweit, d)
    if best is None or zahl < LASER_MIN_ZAHL or best[0] < LASER_LANG_MM or best[0] < LASER_FAKTOR * zweit:
        return None
    d, j = best
    zeile = (" (Zeile %d)" % zl[j]) if j < len(zl) else ""
    z = lambda v: ("%.1f" % v).replace(".", ",")
    return ("eine gebrannte Strecke ist %s mm lang%s, X %s / Y %s → X %s / Y %s, alle anderen höchstens %s mm: fehlt "
            "davor eine Anfahrt (G0 … S0)?" % (z(d), zeile, z(xs[j]), z(ys[j]), z(xs[j + 1]), z(ys[j + 1]), z(zweit)))


def ablauf(erg):
    """Simple sections of a file: consecutive segments with the same tool, the laser as its own section. Example use: a 2 minute probe, 3 min laser, 2 hours T1 (bit name and can color). Tool change times (WECHSEL_S, estimated) are not counted. [{"art": "laser"|"fraeser", "T": n, "dauer_s": s}]"""
    art, wz, ts = erg["_art"], erg["_wz"], erg["_t"]
    wechsel_an = {}
    for e in erg["ereignisse"]:
        if e["art"] == "wechsel":
            wechsel_an[e["punkt"]] = wechsel_an.get(e["punkt"], 0) + 1
    out = []
    for i in range(len(art)):
        dt = float(ts[i + 1] - ts[i]) - WECHSEL_S * wechsel_an.get(i, 0)
        if art[i] == 2 or (wz[i] == 0 and out and out[-1]["art"] == "laser"):
            schl = ("laser", 0)
        elif wz[i] == 0:
            schl = None                                        # Vorspann vor dem ersten Werkzeug
        else:
            schl = ("fraeser", int(wz[i]))
        if schl is None:
            continue
        if out and (out[-1]["art"], out[-1]["T"]) == schl:
            out[-1]["dauer_s"] += max(0.0, dt)
        else:
            out.append({"art": schl[0], "T": schl[1], "dauer_s": max(0.0, dt)})
    for p in out:
        p["dauer_s"] = round(p["dauer_s"], 1)
    return [p for p in out if p["dauer_s"] >= 1.0]


def _rohling_aus_kopf(kopf):
    """Cross section of the blank of a 4-axis file, taken from the header comment, e.g. "Rohling bis 21.40 dick" or "Rohling 21.4 x 21.4". None if nothing is stated; the view then estimates."""
    for k in kopf:
        m = re.search(r"Rohling\b[^0-9]{0,20}(\d+(?:[.,]\d+)?)(?:\s*[x×]\s*(\d+(?:[.,]\d+)?))?", k, re.I)
        if m:
            a = float(m.group(1).replace(",", "."))
            b = float(m.group(2).replace(",", ".")) if m.group(2) else a
            return [a, b]
    return None


def _rohling_dreh(kopf, drehung, art, xs, zs):
    """Blank of a 4-axis file for the view: cross section and length along X.
    For each position the top lies about 0.5 mm above the highest toolpath point (first depth step). Example, a handle: A0/A180 -> 10.7 (= 21.4 thick, as in the header), A90/A270 -> ~17 (board width). If the thickness is in the header, it applies to A0/A180."""
    oben = {}
    x_min, x_max = math.inf, -math.inf
    for i, k in enumerate(art):
        if k != 1:
            continue
        a = round(drehung[i]) % 360
        oben[a] = max(oben.get(a, -math.inf), zs[i + 1])
        x_min, x_max = min(x_min, xs[i + 1]), max(x_max, xs[i + 1])
    if not oben:
        return None
    alle = max(oben.values()) + 0.5
    dick = max(oben.get(0, -1), oben.get(180, -1)) + 0.5
    breit = max(oben.get(90, -1), oben.get(270, -1)) + 0.5
    kopf_mass = _rohling_aus_kopf(kopf)
    if kopf_mass:
        dick = kopf_mass[0] / 2.0
    dick = dick if dick > 0 else alle
    breit = breit if breit > 0 else dick
    # On the 4th axis X0 is usually the free end of the blank; paths going beyond it cut air
    x_ende = 0.0 if x_min < -10 < 0 < x_max < 10 else x_max
    return {"halb_z": round(dick, 2), "halb_y": round(breit, 2), "x_von": round(x_min - 3, 2),
            "x_bis": round(x_ende, 2), "aus_kopf": bool(kopf_mass)}


def _b64(a):
    return base64.b64encode(a.tobytes()).decode("ascii")


_DUENN = {}


def verduennt(erg, ab=150000):
    """For the browser view of large files (hand-made laser file: ~800,000 points, 24 MB): points in the middle of a straight move of the same kind along X (a laser raster line with changing power) are dropped. The remaining points keep time, kind, tool and line; the time course stays correct, only the power changes are missing."""
    n = len(erg["_x"])
    if n <= ab:
        return erg
    if erg["sha256"] in _DUENN:
        return _DUENN[erg["sha256"]]
    x, y, z, art, wz = erg["_x"], erg["_y"], erg["_z"], erg["_art"], erg["_wz"]
    behalten = [0]
    for i in range(1, n - 1):            # Punkte 0..n-1, Segment s = Punkt s -> s+1 (art, wz, zeile, a)
        if (art[i - 1] == art[i] and wz[i - 1] == wz[i] and y[i - 1] == y[i] == y[i + 1] and z[i - 1] == z[i] == z[i + 1]
                and (x[i] - x[i - 1]) * (x[i + 1] - x[i]) > 0):
            continue
        behalten.append(i)
    behalten.append(n - 1)
    out = dict(erg)
    for k in ("_x", "_y", "_z", "_t"):
        out[k] = array(erg[k].typecode, (erg[k][i] for i in behalten))
    for k in ("_art", "_wz", "_zeile", "_a"):              # per segment: the first of the merged ones
        if k in erg and len(erg[k]) == n - 1:
            out[k] = array(erg[k].typecode, (erg[k][i] for i in behalten[:-1]))
    out["punkte"] = len(behalten)
    out["verduennt"] = n
    if len(_DUENN) > 4:
        _DUENN.clear()
    _DUENN[erg["sha256"]] = out
    return out


def fuer_ansicht(erg):
    """Compact for the browser: Float32/Uint16 fields as Base64 (little endian, as in the browser)."""
    assert struct.pack("=H", 1) == b"\x01\x00", "Rechner ist nicht little endian"
    out = {k: v for k, v in erg.items() if not k.startswith("_")}
    out.update({"x": _b64(erg["_x"]), "y": _b64(erg["_y"]), "z": _b64(erg["_z"]), "t": _b64(erg["_t"]),
                "art": _b64(erg["_art"]), "wz": _b64(erg["_wz"]), "zeile": _b64(erg["_zeile"])})
    if erg.get("dreh"):
        out["a"] = _b64(erg["_a"])
    return out


def zeit_zu_zeile(erg, t):
    """For feedback: program line and position at time t (seconds from file start)."""
    ts = erg["_t"]
    lo, hi = 0, len(ts) - 1
    while lo < hi:
        m = (lo + hi) // 2
        if ts[m] < t:
            lo = m + 1
        else:
            hi = m
    i = max(1, lo)
    seg = i - 1
    return {"punkt": i, "zeile": int(erg["_zeile"][seg]) if seg < len(erg["_zeile"]) else 0,
            "x": round(erg["_x"][i], 3), "y": round(erg["_y"][i], 3), "z": round(erg["_z"][i], 3),
            "T": int(erg["_wz"][seg]) if seg < len(erg["_wz"]) else 0}


def zeile_zu_zeit(erg, zeile):
    """Program time (s) at the start of line `zeile` (for exact matching via HA: auftrag_zeilen)."""
    zl = erg["_zeile"]
    lo, hi = 0, len(zl)
    while lo < hi:
        m = (lo + hi) // 2
        if zl[m] < zeile:
            lo = m + 1
        else:
            hi = m
    return float(erg["_t"][lo]) if lo < len(zl) else float(erg["dauer_s"])


def ausschnitt(pfad, zeile, um=6):
    """G-code lines around a given line (for the Claude prompt)."""
    zeilen = Path(pfad).read_text(encoding="ascii", errors="replace").splitlines()
    a, b = max(0, zeile - 1 - um), min(len(zeilen), zeile + um)
    return [{"zeile": i + 1, "text": zeilen[i]} for i in range(a, b)]

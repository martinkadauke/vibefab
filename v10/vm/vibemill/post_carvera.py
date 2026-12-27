# -*- coding: utf-8 -*-
"""vibemill post-processor for the Makera Carvera Air (milling + 5 W laser), deterministic.  [F11]

Origin: cnc/werkzeugkette/carvera_post.py. The rule IDs in [..] refer to regeln/regeln.toml - `vibemill regeln --pruefen` requires every implemented rule to appear in this code.
No FreeCAD needed: takes sections with finished moves (feed already in mm/min) and writes G-code.
  - [M01] M5 before every M6, M6 before M3
  - [M02] each tool gets its own T number 1..999 (same T = no change, no measurement)
  - [S01] tool change as "T<n> M6" (T first) - otherwise Makera Studio reads the file as empty
  - M6 measures the tool length itself, no M491
  - [M03] never F on G0 (would change the rapid rate and stays in effect); F on every feed line
  - [M04] rapid only from 1 mm above Z0, below that feed
  - [M05] no drilling cycles G81-G83, no G41/42/43, no own G92, no M106/M107
  - [M07] spindle speed 3000..12000, feed XY <= 3000, Z <= 2000
  - [M08] Laser: M5, M321 (requests the laser module, measures it, sets Z offset), M3, G1 ... S0..1 explicit,
    G0 never fires; end M5, M322 (cancels G92). Program Z in laser mode = the surface that should be in focus.
  - [M06] End: M5, safe up, G28 (= park position, no homing), M30 (does nothing, does no harm)
  - [A02] z_versatz > 0 = air run (everything higher, no laser)
  - [M03] modal (large files upload slowly, e.g. 40 MB took 35 min at ~20 KB/s): kuerzen() omits in pure G0/G1 lines
    what does not change (G, axes, F, trailing zeros). After EVERY other line (M6, M3, G4, arc ...) everything is written in full again: the tool change moves with its own G0/G1 and F (firmware ATCHandler.cpp), so what the file said last no longer holds. Line count stays (run -> line, height-map mapping).
Output is byte-identical for identical inputs (no timestamp in the header), line ending always LF.
"""
import math
import re

MAX_DREHZAHL = 12000          # Makera-Tabellen gehen bis 12000, Spindel kann 13000
MAX_VORSCHUB_XY = 3000.0      # config2.default
MAX_VORSCHUB_Z = 2000.0
HELIX_SCHRITT_GRAD = 5.0      # schraeg verlaufende Boegen werden in Geraden zerlegt
EILGANG_MIN_Z = 1.0           # unterhalb (Z0 = Materialoberseite) nur Vorschub, nie Eilgang


class PostFehler(Exception):
    pass


def _f(v):
    s = "%.3f" % v
    return "0.000" if s == "-0.000" else s


def _ascii(text):
    ers = {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss", "°": " Grad",
           "×": "x", "–": "-", "→": "->", "Ø": "D", "ø": "d", "·": "-", "’": "'", "„": '"', "“": '"', "…": "...", "≤": "<=", "≥": ">=", "±": "+-", "µ": "u"}
    for k, v in ers.items():
        text = text.replace(k, v)
    text = text.replace("(", "[").replace(")", "]")
    if any(ord(c) > 126 for c in text):
        raise PostFehler("Kommentar mit Nicht-ASCII-Zeichen: %r" % text)
    return text


def _kommentar(text):
    return "(" + _ascii(text) + ")"


class _Ausgabe:
    def __init__(self, z_versatz=0.0):
        self.z = []
        self.pos = {"X": None, "Y": None, "Z": None}   # Programmlage OHNE Versatz (fuer alle Regeln)
        self.zv = z_versatz                             # only for the air run: every Z output that much higher

    def zeile(self, s):
        self.z.append(s)

    def bewegung(self, g, ziel, f=None, extra=""):
        teile = [g]
        for a in "XYZ":
            if a in ziel and ziel[a] is not None:
                teile.append(a + _f(ziel[a] + (self.zv if a == "Z" else 0.0)))
        if len(teile) == 1:
            return
        if f is not None:
            teile.append("F%d" % round(f))
        if extra:
            teile.append(extra)
        self.zeile(" ".join(teile))
        for a in "XYZ":
            if a in ziel and ziel[a] is not None:
                self.pos[a] = ziel[a]


def _helix_zerlegen(start, cmd, p):
    """G2/G3 mit Z-Aenderung -> Geraden (deterministisch, max. HELIX_SCHRITT_GRAD je Segment)."""
    cx, cy = start["X"] + p.get("I", 0.0), start["Y"] + p.get("J", 0.0)
    ex, ey, ez = p.get("X", start["X"]), p.get("Y", start["Y"]), p.get("Z", start["Z"])
    r0 = math.hypot(start["X"] - cx, start["Y"] - cy)
    a0 = math.atan2(start["Y"] - cy, start["X"] - cx)
    a1 = math.atan2(ey - cy, ex - cx)
    if cmd == "G2":
        while a1 >= a0 - 1e-12:
            a1 -= 2 * math.pi
    else:
        while a1 <= a0 + 1e-12:
            a1 += 2 * math.pi
    n = max(2, int(math.ceil(abs(a1 - a0) / math.radians(HELIX_SCHRITT_GRAD))))
    pts = []
    for i in range(1, n + 1):
        t = i / n
        a = a0 + (a1 - a0) * t
        pts.append((cx + r0 * math.cos(a), cy + r0 * math.sin(a), start["Z"] + (ez - start["Z"]) * t))
    pts[-1] = (ex, ey, ez)
    return pts


def _fraesen(out, ab, aktiv):
    t = int(ab["werkzeug"])
    if not 1 <= t <= 999:
        raise PostFehler("Werkzeugnummer %d ausserhalb 1..999" % t)
    n = int(ab["drehzahl"])
    if not 3000 <= n <= MAX_DREHZAHL:
        raise PostFehler("Drehzahl %d ausserhalb 3000..%d" % (n, MAX_DREHZAHL))
    befehle = ab["befehle"]
    erste_xy = next(((p["X"], p["Y"]) for c, p in befehle if "X" in p and "Y" in p), None)
    if erste_xy is None:
        raise PostFehler("Abschnitt ohne XY-Bewegung: " + ab["titel"])
    out.zeile("")
    out.zeile(_kommentar("=== %s - T%d %s ===" % (ab["titel"], t, ab["werkzeug_name"])))
    out.zeile("M5")
    if aktiv != t:
        # T BEFORE M6 (like Makera's own files "T1M6"/"T1 M6"): with "M6 T2" Makera Studio (preview,
        # scan margin, Z-probe "Path Origin") recognizes NO path at all, bounds 0/0.
        # [M13] The prompt must always ask whether the right tool is already in: the mill forgets its remembered tool, so the change always asks (firmware ATCHandler: M6 only when new != active)
        out.zeile("M493.2 T-1")
        out.zeile("T%d M6" % t)
        out.zeile("G4 P3")      # 3 s for the tool guard in vibemill (probe still in -> halt before M3)
        out.pos = {"X": None, "Y": None, "Z": None}
    # after the change the head is up: first XY, then down
    if out.pos["Z"] is None or out.pos["Z"] < ab["sicher_z"]:
        if out.pos["Z"] is not None:
            out.bewegung("G0", {"Z": ab["sicher_z"]})
    out.bewegung("G0", {"X": erste_xy[0], "Y": erste_xy[1]})
    out.zeile("M3 S%d" % n)
    out.zeile("G4 P2")
    out.bewegung("G0", {"Z": ab["sicher_z"]})
    for cmd, p in befehle:
        if cmd in ("G0", "G1", "G2", "G3") and out.pos["X"] is None:
            raise PostFehler("Bewegung vor bekannter Position")
        if cmd == "G0":
            if "F" in p:
                p = {k: v for k, v in p.items() if k != "F"}
            z0 = out.pos["Z"]
            z1 = p.get("Z", z0)
            xy = any(abs(p.get(a, out.pos[a]) - out.pos[a]) > 1e-9 for a in "XY")
            if z0 is not None and (z1 < EILGANG_MIN_Z or (xy and z0 < EILGANG_MIN_Z)) and not (not xy and z1 >= z0):
                # Eilgang nah am/im Material (FreeCAD-Adaptive verbindet auf Schnitttiefe im Eilgang):
                # als Vorschub ausgeben. Reine Rueckzuege nach oben bleiben Eilgang.
                f = ab["eintauchen"] if not xy else ab["vorschub"]
                out.bewegung("G1", p, f)
            else:
                out.bewegung("G0", p)
        elif cmd == "G1":
            f = p.get("F")
            if not f or f <= 0:
                raise PostFehler("G1 ohne Vorschub in " + ab["titel"])
            _vorschub_pruefen(out.pos, p, f, ab["titel"])
            out.bewegung("G1", p, f)
        elif cmd in ("G2", "G3"):
            f = p.get("F")
            if not f or f <= 0:
                raise PostFehler("Bogen ohne Vorschub in " + ab["titel"])
            if "K" in p and abs(p["K"]) > 1e-9:
                raise PostFehler("Bogen ausserhalb XY (K) in " + ab["titel"])
            ez = p.get("Z", out.pos["Z"])
            if abs(ez - out.pos["Z"]) > 1e-6:
                for x, y, z in _helix_zerlegen(dict(out.pos), cmd, p):
                    out.bewegung("G1", {"X": x, "Y": y, "Z": z}, f)
            else:
                ex, ey = p.get("X", out.pos["X"]), p.get("Y", out.pos["Y"])
                i, j = p.get("I", 0.0), p.get("J", 0.0)
                r0 = math.hypot(i, j)
                r1 = math.hypot(ex - (out.pos["X"] + i), ey - (out.pos["Y"] + j))
                if abs(r0 - r1) > 0.005:
                    raise PostFehler("Bogenradius inkonsistent (%.4f/%.4f) in %s" % (r0, r1, ab["titel"]))
                _vorschub_pruefen(out.pos, p, f, ab["titel"])
                out.zeile("%s X%s Y%s I%s J%s F%d" % (cmd, _f(ex), _f(ey), _f(i), _f(j), round(f)))
                out.pos["X"], out.pos["Y"] = ex, ey
        else:
            raise PostFehler("Befehl %s nicht erlaubt (%s)" % (cmd, ab["titel"]))
    out.bewegung("G0", {"Z": ab["sicher_z"]})
    return t


def _vorschub_pruefen(pos, p, f, titel):
    dz = p.get("Z", pos["Z"]) - pos["Z"] if pos["Z"] is not None else 0.0
    dxy = math.hypot(p.get("X", pos["X"]) - pos["X"], p.get("Y", pos["Y"]) - pos["Y"])
    if dxy < 1e-9 and abs(dz) > 0 and f > MAX_VORSCHUB_Z:
        raise PostFehler("Z-Vorschub %d > %d in %s" % (f, MAX_VORSCHUB_Z, titel))
    if f > MAX_VORSCHUB_XY:
        raise PostFehler("Vorschub %d > %d in %s" % (f, MAX_VORSCHUB_XY, titel))


def _laser(out, ab):
    """ab['gruppen']: [{'titel', 'z', 'leistung' (0..1), 'vorschub' (mm/min), 'bahnen': [[(x, y), ...], ...]}]
    All groups in ONE laser mode (one M321 = one module query)."""
    gruppen = ab["gruppen"]
    for g in gruppen:
        if not 0.0 < float(g["leistung"]) <= 1.0:
            raise PostFehler("Laserleistung %.3f ausserhalb 0..1" % g["leistung"])
        if not 50 <= float(g["vorschub"]) <= MAX_VORSCHUB_XY:
            raise PostFehler("Laservorschub %.0f unplausibel" % g["vorschub"])
        if not [b for b in g["bahnen"] if len(b) >= 2]:
            raise PostFehler("Lasergruppe ohne Bahnen: " + g["titel"])
    out.zeile("")
    out.zeile(_kommentar("=== %s - Laser ===" % ab["titel"]))
    out.zeile("M5")
    out.zeile("M321")
    out.pos = {"X": None, "Y": None, "Z": None}
    erste = gruppen[0]["bahnen"][0][0]
    out.bewegung("G0", {"X": erste[0], "Y": erste[1]}, extra="S0")
    out.bewegung("G0", {"Z": float(gruppen[0]["z"])}, extra="S0")
    out.zeile("M3")
    for g in gruppen:
        s, f, z = float(g["leistung"]), float(g["vorschub"]), float(g["z"])
        out.zeile(_kommentar("%s: %.0f mm/min, %.0f %%, Z%s" % (g["titel"], f, s * 100, _f(z))))
        sw = "S%.3f" % s
        for b in g["bahnen"]:
            if len(b) < 2:
                continue
            x0, y0 = b[0]
            if (out.pos["X"], out.pos["Y"]) != (x0, y0):
                out.bewegung("G0", {"X": x0, "Y": y0}, extra="S0")
            if out.pos["Z"] != z:
                out.bewegung("G0", {"Z": z}, extra="S0")
            for x, y in b[1:]:
                out.bewegung("G1", {"X": x, "Y": y}, f, extra=sw)
    out.zeile("M5")
    out.zeile("M322")
    return 8888


_WORT_GANZ = re.compile(r"([A-Z])([-+]?\d*\.?\d+)")
_WORT_IN = re.compile(r"([A-Za-z])\s*([-+]?\d*\.?\d+)")


def _kurz(s):
    """Zahl ohne Nullen hinten: 68.650 -> 68.65, 5.000 -> 5, -0.000 -> 0 (Ziffern sonst unveraendert)."""
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    s = s.lstrip("+")
    return "0" if s in ("", "-", "-0") else s


def _code(zeile):
    """Line without comments ((...) and ;...)."""
    return re.sub(r"\([^)]*\)", " ", zeile).split(";", 1)[0]


def _rein(zeile, modus, absolut):
    """Pure G0/G1 line (only G0/G1, X, Y, Z, F; each letter once; separated by spaces; G90; no F on G0)?
    -> (g, {axis: text}, f-text or None) or None."""
    if not absolut:
        return None
    teile = zeile.split()
    if not teile:
        return None
    w = {}
    for t in teile:
        m = _WORT_GANZ.fullmatch(t)
        if not m or m.group(1) not in "GXYZF" or m.group(1) in w:
            return None
        w[m.group(1)] = m.group(2)
    g = modus
    if "G" in w:
        try:
            g = float(w.pop("G"))
        except ValueError:
            return None
        if g not in (0.0, 1.0):
            return None
        g = int(g)
    if g not in (0, 1) or not any(a in w for a in "XYZ"):
        return None
    f = w.pop("F", None)
    if g == 0 and f is not None:
        return None                     # [M03] F on G0 stays as it is (the checker reports it)
    return g, w, f


def _modal_folgen(code, modus, absolut):
    """Mode and G90/G91 after any line (like the firmware: it remembers G0..G3, G53 G0 counts as G0).
    Tool change, re-measuring (M491: the firmware runs G53 G0/G38.6/G91 and restores only via pop_state),
    laser module, reference, probing, scan: afterwards the mill's mode is unknown (use own G0/G1)."""
    for a, v in _WORT_IN.findall(code):
        a, x = a.upper(), float(v)
        if a == "M" and x in (6.0, 321.0, 322.0, 491.0, 495.0, 496.0):
            modus = None
        elif a != "G":
            continue
        elif x in (0.0, 1.0, 2.0, 3.0):
            modus = int(x)
        elif x == 90.0:
            absolut = True
        elif x == 91.0:
            absolut = False
        elif x in (28.0, 30.0) or 38.0 <= x < 39.0:
            modus = None
    return modus, absolut


def kuerzen(text):
    """[M03] Modal G-code: in pure G0/G1 lines, write only what changed since the last full statement. Every other
    line (except comment/empty) stays word for word and resets the remembered state, so the next move states G, F and
    its axes explicitly again. Line count and line endings stay."""
    modus, absolut = None, True
    gesagt = {}
    aus = []
    for roh in text.splitlines(keepends=True):
        zeile = roh.rstrip("\r\n")
        ende = roh[len(zeile):]
        code = _code(zeile)
        if not code.strip():
            aus.append(roh)                 # Comment or empty: the mill does nothing
            continue
        r = _rein(zeile, modus, absolut) if code.strip() == zeile.strip() else None
        if r is None:
            aus.append(roh)
            modus, absolut = _modal_folgen(code, modus, absolut)
            gesagt = {}
            continue
        g, w, f = r
        teile = []
        if gesagt.get("G") != g:
            teile.append("G%d" % g)
        for a in "XYZ":
            if a in w and gesagt.get(a) != float(w[a]):
                teile.append(a + _kurz(w[a]))
        if not any(t[0] in "XYZ" for t in teile):
            a = next(a for a in "XYZ" if a in w)    # Move in place: an axis stands still
            teile.append(a + _kurz(w[a]))
        if f is not None and gesagt.get("F") != float(f):
            teile.append("F" + _kurz(f))
            gesagt["F"] = float(f)
        for a in "XYZ":
            if a in w:
                gesagt[a] = float(w[a])
        gesagt["G"] = modus = g
        aus.append(" ".join(teile) + ende)
    return "".join(aus)


def ausschreiben(text):
    """Inverse for verification (cross-check): every pure G0/G1 line in full form, "G1 X.. Y.. Z.. F.." with three
    decimals and all axes known since the last non-motion command. Same meaning, same
    line count; other lines stay."""
    modus, absolut = None, True
    pos, f_akt = {}, None
    aus = []
    for roh in text.splitlines(keepends=True):
        zeile = roh.rstrip("\r\n")
        ende = roh[len(zeile):]
        code = _code(zeile)
        if not code.strip():
            aus.append(roh)
            continue
        r = _rein(zeile, modus, absolut) if code.strip() == zeile.strip() else None
        if r is None:
            aus.append(roh)
            modus, absolut = _modal_folgen(code, modus, absolut)
            pos, f_akt = {}, None
            continue
        g, w, f = r
        for a in "XYZ":
            if a in w:
                pos[a] = float(w[a])
        if f is not None:
            f_akt = float(f)
        teile = ["G%d" % g] + [a + _f(pos[a]) for a in "XYZ" if a in pos]
        if g == 1 and f_akt is not None:
            teile.append("F%d" % round(f_akt) if abs(f_akt - round(f_akt)) < 1e-9 else "F" + _kurz(repr(f_akt)))
        modus = g
        aus.append(" ".join(teile) + ende)
    return "".join(aus)


def modal_luecken(text):
    """[M03] Line numbers whose move relies on the mill's mode or F, although none was given in the file since the start
    or since the last tool change/laser module/G28/probing (the firmware then uses what the change last ran). -> [(line, "G" or "F")]"""
    modus, absolut, f_da = None, True, False
    out = []
    for ln, roh in enumerate(text.splitlines(), 1):
        code = _code(roh)
        if not code.strip():
            continue
        woerter = [(a.upper(), float(v)) for a, v in _WORT_IN.findall(code)]
        buchst = {a for a, _ in woerter}
        gs = [v for a, v in woerter if a == "G"]
        ms = [v for a, v in woerter if a == "M"]
        g_hier = [int(g) for g in gs if g in (0.0, 1.0, 2.0, 3.0)]
        sonder = [g for g in gs if g in (4.0, 10.0, 28.0, 30.0, 92.0) or 38.0 <= g < 39.0]
        if buchst & set("XYZ") and not ms and not sonder:
            g = g_hier[-1] if g_hier else modus
            if g is None:
                out.append((ln, "G"))
            elif g in (1, 2, 3) and "F" not in buchst and not f_da:
                out.append((ln, "F"))
        if "F" in buchst and (g_hier[-1] if g_hier else modus) in (1, 2, 3):
            f_da = True
        vorher = modus
        modus, absolut = _modal_folgen(code, modus, absolut)
        if modus is None and (vorher is not None or any(m in (6.0, 321.0, 322.0, 491.0, 495.0, 496.0) for m in ms)
                              or any(g in (28.0, 30.0) or 38.0 <= g < 39.0 for g in gs)):
            f_da = False
    return out


def gcode(kopf, abschnitte, sicher_z_ende, z_versatz=0.0, modal=True):
    """kopf: list of comment lines; abschnitte: dicts with typ 'fraesen' or 'laser'.
    z_versatz > 0 only for air runs (no laser allowed). modal=False: every line in full, as in earlier versions."""
    if z_versatz and any(ab["typ"] == "laser" for ab in abschnitte):
        raise PostFehler("Luftlauf mit Laser nicht erlaubt")
    out = _Ausgabe(z_versatz)
    for k in kopf:
        out.zeile(_kommentar(k))
    out.zeile("G21")
    out.zeile("G90")
    out.zeile("G94")
    out.zeile("G17")
    out.zeile("G54")
    aktiv = None
    for ab in abschnitte:
        if ab["typ"] == "fraesen":
            aktiv = _fraesen(out, ab, aktiv)
        elif ab["typ"] == "laser":
            aktiv = _laser(out, ab)
        else:
            raise PostFehler("unbekannter Abschnitt " + ab["typ"])
    out.zeile("")
    out.zeile(_kommentar("=== Ende ==="))
    out.zeile("M5")
    if aktiv != 8888:
        out.bewegung("G0", {"Z": sicher_z_ende})
    out.zeile("G28")
    out.zeile("M30")
    text = "\n".join(out.z) + "\n"
    return kuerzen(text) if modal else text

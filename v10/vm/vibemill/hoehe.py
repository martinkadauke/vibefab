"""Corrects Z using the height map of the spoilboard. The owner does not want the MDF board damaged needlessly, so its warp is measured, so that the material is cut through cleanly without going too deep or into the MDF at all.

The .nc is computed as if the MDF lay flat (Z0 = top of the board at the probe point). If the board lies flat on the MDF, everything follows the warp: every Z is shifted by dz(x, y) = MDF(x, y) − MDF(probe point). Segments longer than `teil` are split so that Z follows the warp (the board edge is traveled up to 260 mm in one piece).
Only absolute G0/G1 (G90); vibemill rejects G2/G3 and G91 with axes. G53 lines (machine coordinates) stay as they are. As long as X/Y are still unknown (header: G0 Z5), Z stays unchanged.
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
    m = _KLAMMER.sub(lambda x: " " * len(x.group()), zeile)
    i = m.find(";")
    return m if i < 0 else m[:i] + " " * (len(m) - i)


def _g(v, soll):
    return abs(v - soll) < 1e-6


def korrigieren(text, dz, teil=5.0, notiz="", boden=None):
    """text → (new text, mapping). dz(x, y) → mm. mapping[old line] = new line (last part of the move).
    boden(x, y) → lowest allowed Z (board check: MDF − overhang); anything deeper is raised to boden."""
    def neu_z(x, y, z):
        zn = z + dz(x, y)
        return max(zn, boden(x, y)) if boden else zn
    absolut, modus = True, None
    x = y = z = None
    aus, zuordnung = [], {}
    for ln, roh in enumerate(text.splitlines(keepends=True), 1):
        zeile = roh.rstrip("\r\n")
        ende = roh[len(zeile):] or "\n"
        maske = _maske(zeile)
        woerter = [(m.group(1).upper(), float(m.group(2)), m.span()) for m in _WORT.finditer(maske)]
        hat = {a for a, _, _ in woerter}
        gs = [v for a, v, _ in woerter if a == "G"]
        for g in gs:
            if any(_g(g, k) for k in (0, 1)):
                modus = int(round(g))
            elif any(_g(g, k) for k in (2, 3)):
                raise Fehler("Zeile %d: Bögen (G2/G3) kann vibemill der Höhenkarte noch nicht anpassen" % ln)
            elif _g(g, 90):
                absolut = True
            elif _g(g, 91):
                absolut = False
            elif any(_g(g, k) for k in range(80, 90)) and not _g(g, 80):
                raise Fehler("Zeile %d: Bohrzyklen kann vibemill der Höhenkarte noch nicht anpassen" % ln)
        achsen = hat & {"X", "Y", "Z"}
        if not woerter or not achsen:
            aus.append(roh)
            zuordnung[ln] = len(aus)
            continue
        if "#" in maske or "[" in maske:
            raise Fehler("Zeile %d: Variablen oder Ausdrücke kann vibemill nicht anpassen" % ln)
        if hat & {"A", "B", "C"}:
            raise Fehler("Zeile %d: 4. Achse" % ln)
        if any(_g(g, 53) for g in gs):
            aus.append(roh)
            zuordnung[ln] = len(aus)
            if hat & {"X", "Y"}:
                x = y = None
            if "Z" in hat:
                z = None
            continue
        if any(_g(g, k) for g in gs for k in (10, 92, 28, 30, 92.1)) or any(38 <= g < 39 for g in gs):
            raise Fehler("Zeile %d: G10/G92/G28/G30/G38 mit Achsen kann vibemill nicht anpassen" % ln)
        if "M" in hat:
            raise Fehler("Zeile %d: M-Befehl mit Achsen (Taster, Leveling …) kann vibemill nicht anpassen" % ln)
        if not absolut:
            raise Fehler("Zeile %d: relative Bewegung (G91) kann vibemill nicht anpassen" % ln)
        if modus not in (0, 1):
            raise Fehler("Zeile %d: Bewegung ohne G0/G1" % ln)
        w = {a: v for a, v, _ in woerter if a in "XYZ"}
        nx, ny, nz = w.get("X", x), w.get("Y", y), w.get("Z", z)
        if nx is None or ny is None or nz is None:
            aus.append(roh)                    # Position still unknown (header): Z stays
            zuordnung[ln] = len(aus)
            x, y, z = nx, ny, nz
            continue
        punkte = [(nx, ny, nz)]
        if x is not None and y is not None and z is not None:
            lang = math.hypot(nx - x, ny - y)
            n = max(1, int(math.ceil(lang / teil - 1e-9)))
            punkte = [(x + (nx - x) * i / n, y + (ny - y) * i / n, z + (nz - z) * i / n) for i in range(1, n + 1)]
        weg = sorted(sp for a, _, sp in woerter if a in ("X", "Y", "Z"))
        for i, (px, py, pz) in enumerate(punkte):
            neu = "X%s Y%s Z%s" % (_zahl(px), _zahl(py), _zahl(neu_z(px, py, pz)))
            if i == 0:                          # The line itself (with F, S … and comment) carries the first part
                teile, pos = [], 0
                for k, (a0, a1) in enumerate(weg):
                    teile.append(zeile[pos:a0])
                    if k == 0:
                        teile.append(neu)
                    pos = a1
                teile.append(zeile[pos:])
                z1 = "".join(teile)
                if "(" not in z1 and ";" not in z1:
                    z1 = re.sub(r"[ \t]{2,}", " ", z1)
                aus.append(z1 + ende)
            else:
                aus.append("G%d %s%s" % (modus, neu, ende))
        zuordnung[ln] = len(aus)
        x, y, z = nx, ny, nz
    if aus and not aus[-1].endswith("\n"):
        aus[-1] += "\n"
    aus.append("(vibemill: Z nach der Hoehenkarte der Opferplatte%s)\n" % ((", " + notiz) if notiz else ""))
    return "".join(aus), zuordnung


def vergleichen(alt, neu, zuordnung, dz, tol=0.002, boden=None):
    """old/new = bahn.lesen() (independent reader). For each old line with a move: the end point in the copy is the old end point with Z + dz(x, y). → largest deviation, otherwise error."""
    def je_zeile(info):
        d = {}
        for i, ln in enumerate(info["_zeile"]):
            d[ln] = i + 1                      # last point of the line
        return d
    za, zn = je_zeile(alt), je_zeile(neu)
    groesste = 0.0
    for ln, i in za.items():
        if i == 0:
            continue
        j = zn.get(zuordnung.get(ln))
        if j is None:
            raise Fehler("Gegenprobe: Zeile %d fehlt in der Kopie" % ln)
        x, y = alt["_x"][i], alt["_y"][i]
        soll = alt["_z"][i] + dz(x, y)
        if boden:
            soll = max(soll, boden(x, y))
        d = max(math.hypot(neu["_x"][j] - x, neu["_y"][j] - y), abs(neu["_z"][j] - soll))
        groesste = max(groesste, d)
        if d > tol:
            raise Fehler("Gegenprobe: Zeile %d liegt %.4f mm daneben" % (ln, d))
    return groesste

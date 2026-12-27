# -*- coding: utf-8 -*-
"""vibemill checker: independent check of a Carvera Air G-code file against a target specification from the CAD.

Origin: cnc/werkzeugkette/pruefe_gcode.py. Messages carry the rule ID from regeln/regeln.toml.
[P03] Knows nothing about FreeCAD or the postprocessor: reads only the .nc file and the *.pruefung.json.
  1. Dialect rules of the Air (firmware v1.0.8): [M01] [M02] [M03] [M05] [M06] [M08] [S01]
  2. Removal simulation as a height field (tool shape per T from the specification), laser trace separate
  3. [M04] Rapid moves against the remaining material (clearance >= 0.2 mm)
  4. Comparison with the target geometry. Backpack mode: levels, chamfers, hole, contour, laser.
     Parts mode (key "teile"): [H01] skin, [P04]/[K01] fillets are reachable instead of residue, [K06] slivers.
     [A02] air run: lowest point >= offset + cutting depth.
Usage:
  "C:\\\\Program Files\\\\FreeCAD 1.1\\\\bin\\\\python.exe" -I -m vibemill.pruefer <datei.nc> <vorgabe.json> <bild.png>
Output: report on stdout (last line RESULT: OK / ERROR n), image with height field + problem spots.
"""
import json
import math
import re
import sys

import numpy as np

RES = 0.05
ABSTAND_EILGANG = 0.2
ERLAUBT_G = {0, 1, 2, 3, 4, 17, 21, 28, 54, 90, 94}
ERLAUBT_M = {3, 5, 6, 30, 321, 322, 493}      # 493: only M493.2 T-1 (clear the remembered tool, M13)


class Pruefer:
    def __init__(self, spec):
        self.spec = spec
        x0, x1, y0, y1, zb, zt = spec["rohteil"]
        pad = 6.0
        self.x0, self.y0 = x0 - pad, y0 - pad
        self.nx = int(round((x1 - x0 + 2 * pad) / RES))
        self.ny = int(round((y1 - y0 + 2 * pad) / RES))
        self.h = np.full((self.ny, self.nx), np.nan, dtype=np.float64)
        xs = self.x0 + (np.arange(self.nx) + 0.5) * RES
        ys = self.y0 + (np.arange(self.ny) + 0.5) * RES
        self.X, self.Y = np.meshgrid(xs, ys)
        innen = (self.X >= x0) & (self.X <= x1) & (self.Y >= y0) & (self.Y <= y1)
        self.h[innen] = zt
        self.h[~innen] = zb - 50.0            # beside the board: air (no material)
        self.boden = zb
        self.laser = np.zeros((self.ny, self.nx), dtype=bool)
        self.fehler = []
        self.hinweise = []
        self.zeit_min = 0.0
        self.weg = {}
        self._masken = {}
        self.bericht_vergleich = {}
        self.z_min = np.inf
        self.laser_benutzt = False

    # ---------- Werkzeugform ----------
    def wz(self, t):
        w = self.spec["werkzeuge"].get(str(t))
        if w is None:
            return None
        return w

    def form(self, w, d):
        """Height of the tool underside relative to the tip at distance d from the axis (inf = does not touch)."""
        r = w["d"] / 2
        z = np.full(d.shape, np.inf)
        if w["typ"] == "flach":
            z[d <= r] = 0.0
        elif w["typ"] == "v90":
            s = w["spitze"] / 2
            m = d <= r
            z[m] = np.maximum(d[m] - s, 0.0)
        elif w["typ"] == "v":                  # Engraving bit with angle (PCB: 30°, tip 0.2)
            s = w["spitze"] / 2
            m = d <= r
            z[m] = np.maximum(d[m] - s, 0.0) / math.tan(math.radians(w["winkel"] / 2))
        return z

    def fenster(self, xa, ya, xb, yb, r):
        i0 = max(int((min(xa, xb) - r - self.x0) / RES) - 1, 0)
        i1 = min(int((max(xa, xb) + r - self.x0) / RES) + 2, self.nx)
        j0 = max(int((min(ya, yb) - r - self.y0) / RES) - 1, 0)
        j1 = min(int((max(ya, yb) + r - self.y0) / RES) + 2, self.ny)
        return slice(j0, j1), slice(i0, i1)

    def abstand(self, sl, xa, ya, xb, yb):
        X, Y = self.X[sl], self.Y[sl]
        dx, dy = xb - xa, yb - ya
        L2 = dx * dx + dy * dy
        if L2 < 1e-12:
            return np.hypot(X - xa, Y - ya), np.zeros(X.shape)
        t = np.clip(((X - xa) * dx + (Y - ya) * dy) / L2, 0, 1)
        return np.hypot(X - (xa + t * dx), Y - (ya + t * dy)), t

    def fraesen(self, w, a, b, ln):
        """Remove material along segment a->b (x,y,z) with tool w; Z linear along the segment."""
        stuecke = max(1, int(math.ceil(abs(b[2] - a[2]) / 0.02)))
        for k in range(stuecke):
            p = [a[i] + (b[i] - a[i]) * k / stuecke for i in range(3)]
            q = [a[i] + (b[i] - a[i]) * (k + 1) / stuecke for i in range(3)]
            z = (p[2] + q[2]) / 2
            sl = self.fenster(p[0], p[1], q[0], q[1], w["d"] / 2)
            d, _ = self.abstand(sl, p[0], p[1], q[0], q[1])
            zt = z + self.form(w, d)
            self.h[sl] = np.minimum(self.h[sl], zt)
        if min(a[2], b[2]) < self.spec["durch_z"] - 0.05:
            self.fehler.append("Z%d: [H01] zu tief (Z %.3f < %.3f): Haut/Opferplatte/Bett" % (ln, min(a[2], b[2]), self.spec["durch_z"]))

    def eilgang(self, w, a, b, ln):
        if w is None:
            return
        if abs(b[0] - a[0]) < 1e-9 and abs(b[1] - a[1]) < 1e-9 and b[2] >= a[2]:
            return                                   # reiner Rueckzug nach oben
        n = max(1, int(math.ceil(math.hypot(b[0] - a[0], b[1] - a[1]) / 1.0)), int(math.ceil(abs(b[2] - a[2]) / 0.1)))
        for k in range(1, n + 1):                    # Start point: the cutter is already there
            p = [a[i] + (b[i] - a[i]) * k / n for i in range(3)]
            sl = self.fenster(p[0], p[1], p[0], p[1], w["d"] / 2)
            d, _ = self.abstand(sl, p[0], p[1], p[0], p[1])
            frei = (p[2] + self.form(w, d)) - self.h[sl]
            m = np.nanmin(frei) if frei.size else np.inf
            if m < ABSTAND_EILGANG:
                self.fehler.append("Z%d: [M04] Eilgang nur %.3f mm ueber Material bei X%.2f Y%.2f Z%.2f" % (ln, m, p[0], p[1], p[2]))
                return

    def lasern(self, a, b, z, ln):
        sl = self.fenster(a[0], a[1], b[0], b[1], 0.06)
        d, _ = self.abstand(sl, a[0], a[1], b[0], b[1])
        spur = d <= 0.05
        self.laser[sl] |= spur
        if self.spec.get("nur_laser"):
            return                    # Lasertest: Fokuslinien liegen absichtlich ueber/unter der Oberflaeche
        unter = self.h[sl][spur]
        unter = unter[unter > -40]
        if unter.size and (np.nanmax(np.abs(unter - z)) > 0.1):
            self.fehler.append("Z%d: Laser unscharf: Flaeche %.2f..%.2f, Fokus Z %.2f" % (ln, unter.min(), unter.max(), z))

    # ---------- Datei ----------
    def lauf(self, pfad):
        pos = [None, None, None]
        modus, f, s_laser = None, None, None
        spindel, n_spindel, tool, lasermodus, laser_scharf = False, 0, None, False, False
        m5_seit_m3 = True
        letzte = []
        for ln, roh in enumerate(open(pfad, encoding="ascii"), 1):
            zeile = re.sub(r"\(.*?\)", "", roh).strip().upper()
            if not zeile:
                continue
            letzte.append(zeile)
            if ";" in zeile:
                self.fehler.append("Z%d: ';'-Kommentar" % ln)
            woerter = re.findall(r"([A-Z])\s*([-+]?\d*\.?\d+)", zeile)
            if "".join(k + v for k, v in woerter).replace(" ", "") != zeile.replace(" ", ""):
                self.fehler.append("Z%d: unlesbar: %s" % (ln, zeile))
                continue
            gs = [float(v) for k, v in woerter if k == "G"]
            ms = [int(float(v)) for k, v in woerter if k == "M"]
            wd = {k: float(v) for k, v in woerter if k not in "GM"}
            for g in gs:
                if g not in ERLAUBT_G:
                    self.fehler.append("Z%d: [M05] G%g nicht erlaubt" % (ln, g))
            for m in ms:
                if m not in ERLAUBT_M:
                    self.fehler.append("Z%d: [M05] M%d nicht erlaubt" % (ln, m))
            bew = [g for g in gs if g in (0, 1, 2, 3)]
            if bew:
                modus = int(bew[-1])
            if 4 in gs and "P" not in wd:
                self.fehler.append("Z%d: G4 ohne P" % ln)
            elif 4 in gs and not 0.1 <= wd["P"] <= 10.0:
                self.fehler.append("Z%d: [M15] G4 P%g: P ist in SEKUNDEN (erlaubt 0,1..10)" % (ln, wd["P"]))
            for achse in "ABC":
                if achse in wd:
                    self.fehler.append("Z%d: [M17] %s-Achse im G-Code (4. Achse liegt ausserhalb des Kastens)"
                                       % (ln, achse))
            if 28 in gs:
                if spindel:
                    self.fehler.append("Z%d: G28 bei laufender Spindel" % ln)
                pos = [None, None, None]
                modus = f = None                # [M03] modal: afterwards G and F explicitly again
                continue
            # --- M-Befehle ---
            if 493 in ms:                       # M493.2 T-1: the mill forgets its tool, the next M6 asks (M13)
                if zeile.replace(" ", "") != "M493.2T-1":
                    self.fehler.append("Z%d: [M13] nur „M493.2 T-1“ erlaubt: %s" % (ln, zeile))
                tool = None
                continue
            if 6 in ms:
                if not re.match(r"^T\d+\s*M0*6$", zeile):
                    self.fehler.append("Z%d: [S01] Werkzeugwechsel nicht als 'T<n> M6' (Makera Studio erkennt sonst "
                                       "keine Bahnen): %s" % (ln, zeile))
                if spindel:
                    self.fehler.append("Z%d: [M01] M6 ohne vorheriges M5" % ln)
                if lasermodus:
                    self.fehler.append("Z%d: M6 im Lasermodus" % ln)
                t = int(wd.get("T", -1))
                if not 1 <= t <= 999 or self.wz(t) is None:
                    self.fehler.append("Z%d: Werkzeug T%d unbekannt/ungueltig" % (ln, t))
                if t == tool:
                    self.fehler.append("Z%d: [M02] T%d M6 = aktives Werkzeug -> Maschine misst NICHT neu" % (ln, t))
                tool = t
                pos = [None, None, None]
                modus = f = None                # [M03] the change runs with its own G0/G1 and F (ATCHandler.cpp)
                continue
            if "T" in wd:
                self.fehler.append("Z%d: T ohne M6" % ln)
            if 321 in ms:
                if spindel:
                    self.fehler.append("Z%d: M321 bei laufender Spindel" % ln)
                lasermodus, tool, s_laser, laser_scharf = True, 8888, None, False
                self.laser_benutzt = True
                pos = [None, None, None]
                modus = f = None
                continue
            if 322 in ms:
                if laser_scharf:
                    self.fehler.append("Z%d: M322 ohne vorheriges M5" % ln)
                lasermodus = False
                modus = f = None
                continue
            if 3 in ms:
                if lasermodus:
                    laser_scharf = True
                else:
                    if tool is None or tool == 8888:
                        self.fehler.append("Z%d: M3 ohne Fraeser (T%s)" % (ln, tool))
                    n = wd.get("S")
                    w = self.wz(tool) or {}
                    if n is None or abs(n - w.get("n", -1)) > 0.5:
                        self.fehler.append("Z%d: [M07] Drehzahl S%s passt nicht zu T%s (soll %s)" % (ln, n, tool, w.get("n")))
                    spindel, n_spindel = True, n or 0
                continue
            if 5 in ms:
                spindel = laser_scharf = False
                continue
            if 30 in ms:
                continue
            if 4 in gs:
                continue
            # --- Bewegungen ---
            if not any(k in wd for k in "XYZ"):
                continue
            if modus is None:
                # [M03] modal: after file start, tool change, laser module or G28 the mill's mode applies
                self.fehler.append("Z%d: [M03] Bewegung ohne G0/G1 nach Werkzeugwechsel/Dateianfang (die Fräse "
                                   "nähme ihren eigenen letzten Modus)" % ln)
                pos = [wd.get("X", pos[0]), wd.get("Y", pos[1]), wd.get("Z", pos[2])]
                continue
            if modus == 0 and "F" in wd:
                self.fehler.append("Z%d: [M03] F auf G0 (stellt Eilgang um)" % ln)
            if modus in (1, 2, 3):
                f = wd.get("F", f)
                if f is None:
                    # [M03] modal: F stays valid, but not across a tool change (which runs with its own F)
                    self.fehler.append("Z%d: [M03] Vorschubzeile ohne F (seit Dateianfang/Werkzeugwechsel keins)" % ln)
                    pos = [wd.get("X", pos[0]), wd.get("Y", pos[1]), wd.get("Z", pos[2])]
                    continue
            neu = [wd.get("X", pos[0]), wd.get("Y", pos[1]), wd.get("Z", pos[2])]
            if neu[2] is not None:
                self.z_min = min(self.z_min, neu[2])
            if None in neu:
                if modus != 0:
                    self.fehler.append("Z%d: Schnitt von unbekannter Position" % ln)
                pos = neu
                continue
            if None in pos:
                pos = neu
                continue
            w = self.wz(tool)
            if lasermodus:
                if modus == 0:
                    if wd.get("S", 0) != 0:
                        self.fehler.append("Z%d: G0 im Laser mit S != 0" % ln)
                elif modus == 1:
                    s = wd.get("S")
                    if s is None:
                        self.fehler.append("Z%d: [M08] Laserzeile ohne S" % ln)
                    elif not 0 < s <= 1:
                        self.fehler.append("Z%d: [M08] Laserleistung S%g ausserhalb 0..1" % (ln, s))
                    if not laser_scharf:
                        self.fehler.append("Z%d: Laser-G1 ohne M3" % ln)
                    if abs(neu[2] - pos[2]) > 1e-9:
                        self.fehler.append("Z%d: Laser aendert Z beim Brennen" % ln)
                    sp = self.spec.get("laser", {})
                    if s is not None and sp and (abs(s - sp["s"]) > 1e-6 or abs(f - sp["f"]) > 0.5):
                        self.hinweise.append("Z%d: Laser S%g F%g (Vorgabe S%g F%g)" % (ln, s, f, sp["s"], sp["f"]))
                    self.lasern(pos, neu, pos[2], ln)
                    L = math.hypot(neu[0] - pos[0], neu[1] - pos[1])
                    self.zeit_min += L / f
                    self.weg["laser"] = self.weg.get("laser", 0) + L
                else:
                    self.fehler.append("Z%d: Bogen im Laser" % ln)
                if modus == 0:
                    self.zeit_min += math.dist(pos, neu) / 3000.0
                pos = neu
                continue
            if "S" in wd:
                self.fehler.append("Z%d: S auf Bewegung beim Fraesen" % ln)
            if modus == 0:
                self.eilgang(w, pos, neu, ln)
                self.zeit_min += math.dist(pos, neu) / 3000.0
                pos = neu
                continue
            if not spindel:
                self.fehler.append("Z%d: [M21] Schnitt bei stehender Spindel" % ln)
            if w is None:
                self.fehler.append("Z%d: Schnitt ohne bekanntes Werkzeug" % ln)
                pos = neu
                continue
            dxy = math.hypot(neu[0] - pos[0], neu[1] - pos[1])
            if dxy < 1e-6 and neu[2] < pos[2] and f > w["fz"] + 0.5:
                self.fehler.append("Z%d: [M21] Eintauchen F%g > %g" % (ln, f, w["fz"]))
            if f > w["f"] + 0.5:
                self.fehler.append("Z%d: [M07] Vorschub F%g > %g fuer T%d" % (ln, f, w["f"], tool))
            if modus in (2, 3):
                cx, cy = pos[0] + wd.get("I", 0.0), pos[1] + wd.get("J", 0.0)
                r0 = math.hypot(pos[0] - cx, pos[1] - cy)
                r1 = math.hypot(neu[0] - cx, neu[1] - cy)
                if abs(r0 - r1) > 0.005:
                    self.fehler.append("Z%d: Bogen inkonsistent %.4f/%.4f" % (ln, r0, r1))
                a0 = math.atan2(pos[1] - cy, pos[0] - cx)
                a1 = math.atan2(neu[1] - cy, neu[0] - cx)
                if modus == 2:
                    while a1 >= a0 - 1e-12:
                        a1 -= 2 * math.pi
                else:
                    while a1 <= a0 + 1e-12:
                        a1 += 2 * math.pi
                n = max(2, int(abs(a1 - a0) * r0 / 0.1) + 1)
                p = pos
                for k in range(1, n + 1):
                    a = a0 + (a1 - a0) * k / n
                    q = [cx + r0 * math.cos(a), cy + r0 * math.sin(a), pos[2] + (neu[2] - pos[2]) * k / n]
                    self.fraesen(w, p, q, ln)
                    p = q
                L = abs(a1 - a0) * r0
            else:
                self.fraesen(w, pos, neu, ln)
                L = math.dist(pos, neu)
            self.zeit_min += L / f
            self.weg["T%d" % tool] = self.weg.get("T%d" % tool, 0) + L
            pos = neu
        if spindel:
            self.fehler.append("Dateiende: Spindel laeuft noch")
        if lasermodus:
            self.fehler.append("Dateiende: noch im Lasermodus (M322 fehlt)")
        if not letzte or letzte[-1] != "M30" or "G28" not in letzte[-2]:
            self.fehler.append("Dateiende: [M06] erwartet ... G28 / M30")

    # ---------- Comparison with the CAD ----------
    def maske(self, polys):
        """Polygone (aussen + Loecher) -> Rastermaske, gerade-ungerade-Regel; je Polygon nur sein Umriss-Fenster."""
        from matplotlib.path import Path as MPath
        key = id(polys)
        if key in self._masken:
            return self._masken[key]
        m = np.zeros(self.X.shape, dtype=bool)
        for poly in polys:
            a = np.array(poly)
            sl = self.fenster(a[:, 0].min(), a[:, 1].min(), a[:, 0].max(), a[:, 1].max(), 0.1)
            pts = np.column_stack([self.X[sl].ravel(), self.Y[sl].ravel()])
            m[sl] ^= MPath(a).contains_points(pts).reshape(self.X[sl].shape)
        self._masken[key] = m
        return m

    def vergleich(self):
        sp = self.spec
        tag = self.maske(sp["kontur"])
        lx, ly, lr = sp["loch"]
        dl = np.hypot(self.X - lx, self.Y - ly)
        loch = dl <= lr
        soll = np.where(tag & ~loch, 0.0, np.nan)
        for e in sp["ebenen"]:
            soll[self.maske(e["flaeche"]) & tag] = e["z"]
        # Fasen: 45 Grad, Abstand zur Kontur bzw. zum Lochrand
        d_kontur = grenzabstand(tag, RES)
        fa = sp["fase_aussen"]
        m = tag & ~loch & (d_kontur < fa)
        soll[m] = np.minimum(soll[m], -(fa - d_kontur[m]))
        fl = sp["fase_loch"]
        m = tag & ~loch & (dl - lr < fl)
        soll[m] = np.minimum(soll[m], -(fl - (dl[m] - lr)))
        # Kanten-Toleranz: an Ebenengrenzen 0,1 mm Rasterunschaerfe
        grenze = np.zeros(tag.shape, dtype=bool)
        for e in sp["ebenen"]:
            # Betrag! (vorzeichenbehaftet <= 0,1 schloss frueher alles AUSSERHALB jeder Ebene vom Vergleich aus;
            # gefunden durch gegenprobe.py, Fall "Fase 1 mm zu tief")
            grenze |= np.abs(grenzabstand(self.maske(e["flaeche"]), RES)) <= 0.1
        grenze |= np.abs(d_kontur) <= 0.1
        grenze |= np.abs(dl - lr) <= 0.1
        ok = ~np.isnan(soll) & ~grenze
        diff = self.h - soll
        zu_tief = ok & (diff < -0.03)
        zu_hoch = ok & (diff > 0.05)
        self.bericht_vergleich = {
            "Zellen im Anhaenger": int(ok.sum()),
            "zu tief (> 0,03)": int(zu_tief.sum()),
            "Rest (> 0,05)": int(zu_hoch.sum()),
            "max zu tief": float(-diff[ok].min()) if ok.any() else 0,
            "max Rest": float(diff[ok].max()) if ok.any() else 0,
        }
        if zu_hoch.any():
            jj, ii = np.nonzero(zu_hoch)
            self.bericht_vergleich["Rest-Stellen (X, Y, mm Rest)"] = sorted(
                {(round(float(self.X[j, i]), 1), round(float(self.Y[j, i]), 1), round(float(diff[j, i]), 2))
                 for j, i in zip(jj, ii)})[:12]
        if zu_tief.sum() > 0:
            j, i = np.unravel_index(np.argmin(np.where(zu_tief, diff, np.inf)), diff.shape)
            self.fehler.append("Anhaenger zu tief gefraest: %d Zellen, max %.3f mm bei X%.2f Y%.2f"
                               % (zu_tief.sum(), -diff[j, i], self.X[j, i], self.Y[j, i]))
        if zu_hoch.sum() > 0.001 * ok.sum():
            j, i = np.unravel_index(np.argmax(np.where(zu_hoch, diff, -np.inf)), diff.shape)
            self.fehler.append("Material stehen geblieben: %d Zellen, max %.3f mm bei X%.2f Y%.2f"
                               % (zu_hoch.sum(), diff[j, i], self.X[j, i], self.Y[j, i]))
        # through: ring 0.15..0.8 mm outside the contour and hole interior
        ring = (~tag) & (-d_kontur > 0.15) & (-d_kontur < 0.8)
        nicht_durch = ring & (self.h > self.boden - 0.05)
        if nicht_durch.any():
            self.fehler.append("Kontur nicht durchgeschnitten an %d Zellen" % nicht_durch.sum())
        innen_loch = dl <= lr - 0.15
        if (self.h[innen_loch] > self.boden - 0.05).any():
            self.fehler.append("Loch nicht durch")
        # Laser
        if sp.get("laser"):
            soll_l = np.zeros(tag.shape, dtype=bool)
            for fl_ in sp["laser"]["flaechen"]:
                soll_l |= self.maske(fl_)
            d_l = grenzabstand(soll_l, RES)
            innen_l = soll_l & (d_l > 0.08)
            aussen_l = (~soll_l) & (-d_l > 0.12)
            deck = self.laser[innen_l].mean() if innen_l.any() else 0
            daneben = int((self.laser & aussen_l).sum())
            self.bericht_vergleich["Laser deckt Name"] = round(float(deck) * 100, 2)
            self.bericht_vergleich["Laser daneben (Zellen)"] = daneben
            if deck < 0.99:
                self.fehler.append("[P06] Laser deckt den Namen nur zu %.1f %%" % (deck * 100))
            if daneben:
                self.fehler.append("[P06] Laser brennt ausserhalb des Namens (%d Zellen)" % daneben)
        self.soll = soll

    def vergleich_teile(self):
        """General specification: parts (outlines) with levels, waste around them down to 'durch_z' (e.g. skin).

        Target S: part top teil_z (default 0), levels at their z, waste at durch_z. Reachable A: the most a flat end mill with
        radius r + 0.1 (stricter than real) can remove from target S (gray opening, per tool only
        its levels), so inner corners keep their fillet and do not count as residue.
        Checked: inside the part nowhere lower than S, nowhere higher than A; ring 0.15..0.8 mm around each part down to
        durch_z where reachable; thin remaining walls in the waste as a hint.
        """
        from scipy.ndimage import distance_transform_edt, label, maximum
        sp = self.spec
        zb = sp["durch_z"]
        x0, x1, y0, y1, _, _ = sp["rohteil"]
        brett = (self.X >= x0) & (self.X <= x1) & (self.Y >= y0) & (self.Y <= y1)
        teil = self.maske(sp["teile"])
        ebenen = [(e, self.maske(e["flaeche"]) & teil) for e in sp["ebenen"]]
        # teil_z: top of the parts (< 0 if the board is faced first, then from plan_werkzeug)
        tz = float(sp.get("teil_z", 0.0))
        plan_wz = sp.get("plan_werkzeug")
        S = np.where(teil, tz, zb)
        for e, m in ebenen:
            S[m] = np.minimum(S[m], e["z"])
        A = np.full(S.shape, np.inf)
        for t, w in sp["werkzeuge"].items():
            oben = tz if plan_wz is not None and int(plan_wz) == int(t) else 0.0
            St = np.where(teil, oben, zb if int(sp["aussen_werkzeug"]) == int(t) else 0.0)
            for e, m in ebenen:
                if int(e["werkzeug"]) == int(t):
                    St[m] = np.minimum(St[m], e["z"])
            St[~brett] = zb                       # beside the board is air: the cutter may stand there
            A = np.minimum(A, oeffnung(St, w["d"] / 2 + 0.1, RES))
        d_teil = grenzabstand(teil, RES)
        band = np.abs(d_teil) <= 0.1
        for e, m in ebenen:
            band |= np.abs(grenzabstand(m, RES)) <= 0.1
        ok = teil & ~band
        diff = self.h - S
        zu_tief = ok & (diff < -0.03)
        rest = ok & (self.h > A + 0.05)
        ring = brett & ~teil & (d_teil < -0.15) & (d_teil > -0.8)
        ring_soll = ring & (A <= zb + 1e-6)
        nicht_durch = ring_soll & (self.h > zb + 0.05)
        self.bericht_vergleich = {
            "Zellen in den Teilen": int(ok.sum()),
            "zu tief (> 0,03)": int(zu_tief.sum()),
            "Rest (> 0,05 ueber erreichbar)": int(rest.sum()),
            "max zu tief": round(float(-diff[ok].min()), 3) if ok.any() else 0,
            "max Rest": round(float((self.h - A)[ok].max()), 3) if ok.any() else 0,
            "Ring um die Teile (Zellen)": int(ring.sum()),
            "davon Hohlkehlen innerer Ecken": int((ring & ~ring_soll).sum()),
            "Ring nicht bis Soll": int(nicht_durch.sum()),
            "tiefster Punkt": round(float(np.nanmin(np.where(brett, self.h, np.inf))), 3),
        }
        for e, m in ebenen:
            mm = m & ~band
            if mm.any():
                self.bericht_vergleich["Ebene Z%.2f (T%s): Zellen / Mittel" % (e["z"], e["werkzeug"])] = (
                    int(mm.sum()), round(float(self.h[mm].mean()), 3))
        if zu_tief.any():
            j, i = np.unravel_index(np.argmin(np.where(zu_tief, diff, np.inf)), diff.shape)
            self.fehler.append("[P03] Teil zu tief gefraest: %d Zellen, max %.3f mm bei X%.2f Y%.2f"
                               % (zu_tief.sum(), -diff[j, i], self.X[j, i], self.Y[j, i]))
        if rest.sum() > 0.001 * ok.sum():
            ue = np.where(rest, self.h - A, -np.inf)
            j, i = np.unravel_index(np.argmax(ue), ue.shape)
            self.fehler.append("Material stehen geblieben: %d Zellen, max %.3f mm bei X%.2f Y%.2f"
                               % (rest.sum(), ue[j, i], self.X[j, i], self.Y[j, i]))
        if nicht_durch.any():
            ue = np.where(nicht_durch, self.h, -np.inf)
            j, i = np.unravel_index(np.argmax(ue), ue.shape)
            self.fehler.append("Kontur nicht bis Z%.2f geschnitten an %d Zellen, z. B. X%.2f Y%.2f (Z %.2f)"
                               % (zb, nicht_durch.sum(), self.X[j, i], self.Y[j, i], ue[j, i]))
        # Waste that stays high (without the fillets of inner corners, which are unavoidable):
        # thinner than 2 mm -> hint; cut free all around -> attached only to the skin/the band
        steht = brett & ~teil & (self.h > zb + 1.0) & (A <= zb + 1e-6)
        lab, n = label(steht)
        if n:
            dicke = distance_transform_edt(steht) * RES
            mx = maximum(dicke, lab, index=np.arange(1, n + 1))
            rand = set(np.unique(np.concatenate([lab[brett & ~np.roll(brett, s, a)]
                                                 for s in (1, -1) for a in (0, 1)])).tolist()) - {0}
            inseln = 0
            for k, m in enumerate(mx, 1):
                jj, ii = np.nonzero(lab == k)
                if jj.size < 20:
                    continue                      # Rasterkruemel
                if m < 1.0:
                    self.hinweise.append("[K06] duenne Restwand im Abfall (%.1f mm dick, %d Zellen) bei X%.1f Y%.1f"
                                         % (2 * m, jj.size, self.X[jj[0], ii[0]], self.Y[jj[0], ii[0]]))
                if k not in rand:
                    inseln += 1
            self.bericht_vergleich["freistehende Abfallkloetze (nur Haut/Band halten sie)"] = inseln
        self.soll = S

    def vergleich_hoehenfeld(self):
        """Target as height field (from the 3D model, vibemill app/CAM): spec['hoehenfeld'] = {'npz': path}.

        The .npz contains S (target per cell, Z0 = board top), gx0/gy0/res (grid), teil (part mask),
        kanal (clearing channel without tabs), steg (holding tabs). Checked after ALL files of the job
        are simulated: inside the part nowhere lower than S, nowhere higher than reachable (per flat end mill with r + 0.1 the lowest
        it reaches from above without violating S = gray closing of the height field, equivalent to the
        opening of the depths in vergleich_teile; inner corners keep their fillet, P04), channel down to the bottom,
        tabs stand. Steep walls (grid jump > 0.3 mm) are excluded, since comparing two grids is
        imprecise there. Own code, nothing from the CAM (P03).
        """
        from scipy import ndimage
        hf = self.spec["hoehenfeld"]
        d = np.load(hf["npz"])
        S, gx0, gy0, res = d["S"], float(d["gx0"]), float(d["gy0"]), float(d["res"])
        ny, nx = S.shape
        ii = np.clip(np.floor((self.X - gx0) / res).astype(np.int64), 0, nx - 1)
        jj = np.clip(np.floor((self.Y - gy0) / res).astype(np.int64), 0, ny - 1)
        im = (self.X >= gx0) & (self.X < gx0 + nx * res) & (self.Y >= gy0) & (self.Y < gy0 + ny * res)
        teil_c = d["teil"].astype(bool)
        # reachable: gray closing per flat end mill, only around the part (computing time)
        jt, it = np.nonzero(teil_c)
        A = np.full(S.shape, np.inf)
        if jt.size:
            # The height-field target has grid size res: a cutter that must never violate S keeps up to
            # ~2 cells more distance there than with an exact polygon target. Hence r + 0.1 + 1.5·res instead of r + 0.1 (P04).
            zuschlag = 0.1 + 1.5 * res
            rmax = max(w["d"] / 2 for w in self.spec["werkzeuge"].values()) + zuschlag
            rand = int(math.ceil(rmax / res)) + 3
            j0, j1 = max(jt.min() - rand, 0), min(jt.max() + rand + 1, ny)
            i0, i1 = max(it.min() - rand, 0), min(it.max() + rand + 1, nx)
            Sc = S[j0:j1, i0:i1]
            for t, w in self.spec["werkzeuge"].items():
                if w["typ"] != "flach":
                    continue
                R = (w["d"] / 2 + zuschlag) / res
                n = int(math.ceil(R))
                yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
                fp = (xx * xx + yy * yy) <= R * R
                A[j0:j1, i0:i1] = np.minimum(A[j0:j1, i0:i1], ndimage.grey_closing(Sc, footprint=fp, mode="nearest"))
        spanne_c = ndimage.maximum_filter(S, size=3) - ndimage.minimum_filter(S, size=3)
        # Wall tolerance: at steep walls (jump > 0.3 mm per cell) and 2 cells beside them nothing is compared.
        # For safety against the grid the cutter keeps up to ~0.2 mm distance there; that is allowance, not an error.
        steil_c = ndimage.binary_dilation(spanne_c > 0.3, iterations=2)
        soll = np.where(im, S[jj, ii], np.nan)
        erreichbar = np.where(im, A[jj, ii], np.inf)
        # Two grids (target res, simulation 0.05) agree only to half a cell: on slopes the
        # slope × cell offset is uncertainty, not error. Tolerance per cell is therefore 0.05 + 0.75 · span.
        tol = 0.05 + 0.75 * np.where(im, spanne_c[jj, ii], 0.0)
        teil = im & teil_c[jj, ii] & ~steil_c[jj, ii]
        kanal = im & d["kanal"].astype(bool)[jj, ii] & ~steil_c[jj, ii] if "kanal" in d else np.zeros_like(teil)
        steg = im & d["steg"].astype(bool)[jj, ii] & ~steil_c[jj, ii] if "steg" in d else np.zeros_like(teil)
        diff = self.h - soll
        zu_tief = (teil | steg) & (diff < -tol)
        # Residue on slopes (gradient > 1:10) is the stair steps between the passes of a flat end mill: W20 allows
        # them only with sanding afterwards -> hint with step height. Residue on flat surfaces remains an error.
        schraeg = np.where(im, spanne_c[jj, ii], 0.0) > 0.02
        rest_alle = teil & (self.h > erreichbar + 0.10)
        rest = rest_alle & ~schraeg
        treppe = rest_alle & schraeg
        if treppe.any():
            stufe = float(np.max(np.where(treppe, self.h - erreichbar, 0.0)))
            self.bericht_vergleich["Treppen an Schrägen (Flachfräser), max mm"] = round(stufe, 2)
            self.hinweise.append("[W20] Treppen an Schrägen bis %.2f mm (%d Zellen): Flachfräser-Zeilen; nach dem "
                                 "Fräsen schleifen oder feiner schlichten" % (stufe, int(treppe.sum())))
        boden = float(d["boden"]) if "boden" in d else self.spec["durch_z"]
        # Do not require it next to holding tabs (up to cutter radius plus grid margin): the clearing passes end before a tab with the
        # cutter's half-round, and in the corners to the straight tab edge wood remains at tab height. That belongs to the tab and does not hold the
        # part additionally; the closing above computes with arbitrarily placed cutters and considered these corners reachable.
        if steg.any() and jt.size:
            rs = int(math.ceil(rmax / res))
            yy, xx = np.mgrid[-rs:rs + 1, -rs:rs + 1]
            steg_nah_c = ndimage.binary_dilation(d["steg"].astype(bool), structure=(xx * xx + yy * yy) <= rs * rs)
            kanal = kanal & ~steg_nah_c[jj, ii]
        kanal_soll = kanal & (erreichbar <= boden + 0.02)
        nicht_durch = kanal_soll & (self.h > boden + 0.10)
        ok = teil
        self.bericht_vergleich = {
            "Zellen im Teil (ohne steile Wände)": int(ok.sum()),
            "zu tief (> 0,05 + Rasterunschärfe)": int(zu_tief.sum()),
            "Rest (> 0,10 über erreichbar)": int(rest.sum()),
            "max zu tief": round(float(-np.nanmin(np.where(teil | steg, diff, np.inf))), 3) if (teil | steg).any() else 0,
            "max Rest": round(float(np.max(np.where(teil, self.h - erreichbar, -np.inf))), 3) if teil.any() else 0,
            "Kanal nicht bis Boden (Zellen)": int(nicht_durch.sum()),
            "Steg-Zellen": int(steg.sum()),
        }
        if zu_tief.any():
            j, i = np.unravel_index(np.argmin(np.where(zu_tief, diff, np.inf)), diff.shape)
            self.fehler.append("[P03] Teil zu tief gefraest: %d Zellen, max %.3f mm bei X%.2f Y%.2f"
                               % (zu_tief.sum(), -diff[j, i], self.X[j, i], self.Y[j, i]))
        if rest.sum() > 0.001 * max(ok.sum(), 1):
            ue = np.where(rest, self.h - erreichbar, -np.inf)
            j, i = np.unravel_index(np.argmax(ue), ue.shape)
            self.fehler.append("Material stehen geblieben: %d Zellen, max %.3f mm bei X%.2f Y%.2f"
                               % (rest.sum(), ue[j, i], self.X[j, i], self.Y[j, i]))
        elif rest.any():
            self.hinweise.append("%d Zellen Rest > 0,10 mm (unter 0,1 %% des Teils)" % rest.sum())
        if nicht_durch.sum() > 0.002 * max(kanal_soll.sum(), 1):
            ue = np.where(nicht_durch, self.h, -np.inf)
            j, i = np.unravel_index(np.argmax(ue), ue.shape)
            self.fehler.append("Kanal nicht bis Z%.2f geschnitten an %d Zellen, z. B. X%.2f Y%.2f (Z %.2f)"
                               % (boden, nicht_durch.sum(), self.X[j, i], self.Y[j, i], ue[j, i]))
        self.soll = soll

    def vergleich_platine(self):
        """PCB (vibemill app, cam/platine.py): spec['platine'] = {npz, kupfer_mm,
        dicke_mm, hoehen_tol_mm, iso_tiefe_mm, steg_oben, steg_breite_mm, umriss_fraeser_mm}. The .npz contains
        netz (copper islands 1..n per cell, 0 = no copper), platine (inside the outline), loecher [x, y, d],
        stege [x, y] and gx0/gy0/res. Checked after ALL files are simulated:
          1. Copper intact: no target copper cell (2 cells from the edge, without holes) cut deeper than 0.01 mm.
          2. No short circuit: residual copper in the board = not removed deeper than copper + tolerance (so the
             separation holds even if the board lies 0.05 mm higher there). Each connected area (8 neighbors)
             contains at most ONE target island.
          3. Every hole goes through the board inside, none more than 0.1 mm too large.
          4. Outline: a band 0–0.25 mm outside the board is cut through, except at the tabs; every tab still stands.
          5. Inside the board nothing else deeper than isolation + 0.05 (except at the holes).
        Own code, nothing from the CAM (P03)."""
        from scipy import ndimage
        sp = self.spec["platine"]
        d = np.load(sp["npz"])
        netz_s, plat_s = d["netz"], d["platine"].astype(bool)
        gx0, gy0, res = float(d["gx0"]), float(d["gy0"]), float(d["res"])
        ny, nx = netz_s.shape
        im = (self.X >= gx0) & (self.X < gx0 + nx * res) & (self.Y >= gy0) & (self.Y < gy0 + ny * res)
        ii = np.clip(np.floor((self.X - gx0) / res).astype(np.int64), 0, nx - 1)
        jj = np.clip(np.floor((self.Y - gy0) / res).astype(np.int64), 0, ny - 1)
        netz = np.where(im, netz_s[jj, ii], 0)
        plat = im & plat_s[jj, ii]
        h = self.h
        cu, dicke, tol = float(sp["kupfer_mm"]), float(sp["dicke_mm"]), float(sp["hoehen_tol_mm"])
        loecher = d["loecher"].reshape(-1, 3)
        stege = d["stege"].reshape(-1, 2)

        def ort(maske):
            j, i = np.unravel_index(np.argmax(maske), maske.shape)
            return float(self.X[j, i]), float(self.Y[j, i])
        loch_nah = np.zeros(h.shape, dtype=bool)
        loch_aus = []
        for x, y, dd in loecher:
            sl = self.fenster(x, y, x, y, dd / 2 + 0.5)
            r = np.hypot(self.X[sl] - x, self.Y[sl] - y)
            loch_nah[sl] |= r <= dd / 2 + 0.3
            innen = r <= dd / 2 - 0.05
            if innen.any() and np.nanmax(h[sl][innen]) > -dicke + 0.01:
                loch_aus.append("Loch Ø %.2f bei X%.2f Y%.2f nicht durch (bis Z %.3f)" % (dd, x, y, np.nanmax(h[sl][innen])))
            ring = (r >= dd / 2 + 0.1) & (r <= dd / 2 + 0.2)
            if ring.any() and np.nanmin(h[sl][ring]) < -0.2:
                loch_aus.append("Loch Ø %.2f bei X%.2f Y%.2f zu groß" % (dd, x, y))
        self.fehler += loch_aus[:10]
        # 1. Kupfer heil
        kupfer = netz > 0
        kern = ndimage.binary_erosion(kupfer, structure=np.ones((3, 3)), iterations=2) & ~loch_nah
        verletzt = kern & (h < -0.01)
        if verletzt.any():
            x, y = ort(verletzt)
            self.fehler.append("Kupfer angeschnitten (%.2f mm²), z. B. X%.2f Y%.2f" % (verletzt.sum() * RES * RES, x, y))
        # 2. Kurzschluss
        rest = plat & (h > -(cu + tol))
        lab, _ = ndimage.label(rest, structure=np.ones((3, 3)))
        sel = rest & kupfer
        paare = np.unique(np.stack([lab[sel], netz[sel]]), axis=1) if sel.any() else np.zeros((2, 0), dtype=np.int64)
        komp, anzahl = np.unique(paare[0], return_counts=True) if paare.size else (np.array([]), np.array([]))
        kurz = [int(c) for c, k in zip(komp, anzahl) if k > 1]
        self._kurz = np.isin(lab, kurz) if kurz else np.zeros(h.shape, dtype=bool)
        for c in kurz[:5]:
            nets = sorted(int(v) for v in paare[1][paare[0] == c])
            x, y = ort((lab == c) & (netz == nets[1]))
            self.fehler.append("Kurzschluss: Kupferinseln %s hängen zusammen, z. B. X%.2f Y%.2f" % (
                " + ".join(str(v) for v in nets[:4]), x, y))
        n_soll = int(netz_s.max())
        getrennt = len(set(int(v) for v in paare[1])) if paare.size else 0     # Target islands from which copper remained
        # 4. Outline and tabs
        dist_aus = ndimage.distance_transform_edt(~plat) * RES
        band = ~plat & (dist_aus > 0) & (dist_aus <= 0.25)
        steg_nah = np.zeros(h.shape, dtype=bool)
        r_steg = float(sp["steg_breite_mm"]) / 2 + float(sp["umriss_fraeser_mm"]) / 2 + 0.3
        stehen = 0
        for x, y in stege:
            sl = self.fenster(x, y, x, y, r_steg + 0.5)
            r = np.hypot(self.X[sl] - x, self.Y[sl] - y)
            steg_nah[sl] |= r <= r_steg
            kern_s = band[sl] & (r <= 1.0)
            if kern_s.any() and np.nanmin(h[sl][kern_s]) >= float(sp["steg_oben"]) - 0.05:
                stehen += 1
            else:
                self.fehler.append("Haltesteg bei X%.2f Y%.2f fehlt (die Platine fiele heraus)" % (x, y))
        offen = band & ~steg_nah & (h > -dicke + 0.01)
        if offen.any():
            x, y = ort(offen)
            self.fehler.append("Umriss nicht durch (%.2f mm²), z. B. X%.2f Y%.2f" % (offen.sum() * RES * RES, x, y))
        # 5. nothing else deep in the board
        innen = ndimage.binary_erosion(plat, structure=np.ones((3, 3)), iterations=6) & ~loch_nah
        tief = innen & (h < -(float(sp["iso_tiefe_mm"]) + 0.05))
        if tief.any():
            x, y = ort(tief)
            self.fehler.append("In der Platine zu tief gefräst (Z %.3f), z. B. X%.2f Y%.2f" % (np.nanmin(h[tief]), x, y))
        self.bericht_vergleich.update({
            "Kupferinseln (Soll)": n_soll, "davon getrennt erhalten": getrennt, "Kurzschlüsse": len(kurz),
            "Kupfer angeschnitten mm²": round(float(verletzt.sum() * RES * RES), 3),
            "Löcher durch": "%d/%d" % (len(loecher) - sum(1 for t in loch_aus if "nicht durch" in t), len(loecher)),
            "Haltestege": "%d/%d" % (stehen, len(stege)), "Umriss offen mm²": round(float(offen.sum() * RES * RES), 3)})

    def bild_platine(self, png):
        """Simulation of the PCB: copper (orange), milled FR4 (light), through (dark), short circuit (red)."""
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        sp = self.spec["platine"]
        cu, dicke, tol = float(sp["kupfer_mm"]), float(sp["dicke_mm"]), float(sp["hoehen_tol_mm"])
        h = self.h
        rgb = np.ones(h.shape + (3,))
        roh = h > self.boden - 10
        rgb[roh] = (0.82, 0.54, 0.24)                                   # Kupfer
        rgb[roh & (h <= -(cu + tol))] = (0.86, 0.88, 0.74)              # FR4 freigelegt
        rgb[roh & (h <= -dicke + 0.01)] = (0.25, 0.25, 0.25)            # durch
        if getattr(self, "_kurz", None) is not None and self._kurz.any():
            rgb[self._kurz] = (0.9, 0.1, 0.1)
        fig, ax = plt.subplots(figsize=(11, 11 * self.ny / self.nx), dpi=130)
        ax.imshow(rgb, origin="lower", extent=[self.x0, self.x0 + self.nx * RES, self.y0, self.y0 + self.ny * RES],
                  interpolation="nearest")
        for f in self.fehler[:40]:
            m = re.search(r"X([-\d.]+) Y([-\d.]+)", f)
            if m:
                ax.plot(float(m.group(1)), float(m.group(2)), "o", mfc="none", mec="red", ms=14, mew=2)
        ax.set_title("Simulation Platine (%.2f mm): orange Kupfer, hell FR4, dunkel durch, rot Kurzschluss – %d Fehler"
                     % (RES, len(self.fehler)), fontsize=10)
        ax.set_xlabel("X (mm)")
        ax.set_ylabel("Y (mm)")
        fig.tight_layout()
        fig.savefig(png)
        plt.close(fig)

    def bild(self, png):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        from matplotlib.colors import LightSource
        h = np.where(self.h < self.boden - 10, np.nan, self.h)
        ls = LightSource(azdeg=315, altdeg=35)
        hh = np.nan_to_num(h, nan=self.boden - 1)
        rgb = ls.shade(hh, cmap=plt.cm.copper, vert_exag=6, blend_mode="soft",
                       vmin=self.boden - 0.5, vmax=0.2)
        rgb[self.laser] = [0.15, 0.08, 0.04, 1]
        fig, ax = plt.subplots(figsize=(16, 7), dpi=110)
        ax.imshow(rgb, origin="lower", extent=[self.x0, self.x0 + self.nx * RES, self.y0, self.y0 + self.ny * RES])
        for poly in self.spec.get("teile", []):
            a = np.array(poly + poly[:1])
            ax.plot(a[:, 0], a[:, 1], "-", color="cyan", lw=0.6)
        for f in self.fehler[:40]:
            m = re.search(r"X([-\d.]+) Y([-\d.]+)", f)
            if m:
                ax.plot(float(m.group(1)), float(m.group(2)), "o", mfc="none", mec="red", ms=14, mew=2)
        ax.set_title("Simulation (Hoehenfeld %.2f mm) - %s - %d Fehler" % (RES, self.spec["datei"], len(self.fehler)))
        ax.set_xlabel("X (mm)")
        ax.set_ylabel("Y (mm)")
        fig.tight_layout()
        fig.savefig(png)


def oeffnung(S, r, res):
    """Gray opening of a stepped target height field with a flat end mill (radius r) over thresholds:
    A <= t exactly where a cutter disc fits entirely in {S <= t} and covers the spot."""
    from scipy.ndimage import distance_transform_edt
    stufen = sorted(set(np.round(S[np.isfinite(S)], 6).tolist()))
    A = np.full(S.shape, stufen[-1])
    for t in reversed(stufen[:-1]):
        frei = S <= t + 1e-9
        mitte = distance_transform_edt(frei) * res - res / 2 >= r
        if not mitte.any():
            continue
        erreicht = distance_transform_edt(~mitte) * res <= r
        A[erreicht] = t
    return A


def grenzabstand(maske, res):
    """Vorzeichenbehafteter Abstand zur Maskengrenze in mm (innen +, aussen -), Zellmitte zu Zellmitte."""
    from scipy.ndimage import distance_transform_edt
    innen = distance_transform_edt(maske) * res - res / 2
    aussen = distance_transform_edt(~maske) * res - res / 2
    return np.where(maske, innen, -aussen)


def main():
    nc, js, png = sys.argv[1], sys.argv[2], sys.argv[3]
    spec = json.load(open(js))
    p = Pruefer(spec)
    p.lauf(nc)
    if spec.get("luftlauf") is not None:
        grenze = spec["luftlauf"] + spec["durch_z"] - 0.01
        if p.z_min < grenze:
            p.fehler.append("[A02] Luftlauf faehrt bis Z%.3f herunter (erlaubt >= %.2f)" % (p.z_min, grenze))
        if p.laser_benutzt:
            p.fehler.append("Luftlauf enthaelt Laser")
        p.bericht_vergleich["tiefstes Z im Luftlauf"] = round(p.z_min, 3)
    elif spec.get("hoehenfeld"):
        p.vergleich_hoehenfeld()
    elif spec.get("teile"):
        p.vergleich_teile()
    elif not spec.get("nur_laser"):
        p.vergleich()
    p.bild(png)
    print("Datei:", nc)
    print("Laufzeit geschaetzt: %.1f min (ohne Werkzeugwechsel)" % p.zeit_min)
    print("Wege:", {k: round(v / 1000, 2) for k, v in p.weg.items()}, "m")
    for k, v in p.bericht_vergleich.items():
        print("  %s: %s" % (k, v))
    for h in p.hinweise[:5]:
        print("HINWEIS", h)
    if len(p.hinweise) > 5:
        print("HINWEIS ... %d weitere" % (len(p.hinweise) - 5))
    for f in p.fehler[:int(__import__("os").environ.get("NFEHLER", "60"))]:
        print("FEHLER", f)
    if len(p.fehler) > 60:
        print("FEHLER ... %d weitere" % (len(p.fehler) - 60))
    print("ERGEBNIS:", "OK" if not p.fehler else "FEHLER %d" % len(p.fehler))


if __name__ == "__main__":
    main()

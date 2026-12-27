# -*- coding: utf-8 -*-
"""vibemill analysis of a CAD file for the 2.5D box. Runs in its own freecadcmd (pfade.freecad_skript).

Input (VIBEMILL_ARGS, JSON): {"datei": ..., "oben": "auto" | "+Z" | "-Y" | ..., "masstab": 1.0,
                                "brett_dicke": null | mm, "plan": 0.0}
Output (VIBEMILL_AUS, JSON): findings with orientation, dimensions, steps, walls, narrow spots per cutter from the inventory, verdict.
Deterministic: fixed order of candidates, fixed sampling, grid 0.05 mm.

Rules:
  [K09] exactly one valid solid from STEP
  [K04] choose an orientation without undercuts from above (or reject)
  [K14] closed cavity (more than one shell) -> reject with a suggestion
  [K10] 2.5D only: every face horizontal or with a constant slope
  [K03] detect and report draft angles (milling is vertical at the largest outline)
  [K11] 45° faces up to 1.5 mm height are chamfers (90° chamfer cutter), not draft angles
  [K02] narrow spots per cutter: width >= Ø + 0.4 and depth <= cutting length - 1
  [K01] inside corners get the cutter radius
  [W01] [W09] only cutters from the owner's inventory (daten/bestand.toml + daten/fraeser.toml), optionally including ordered ones
  [M10] part fits lying flat in the travel range (otherwise reject immediately, without the expensive grid computation)
  [F10] dimensions from optimalBoundingBox and sections, never from face.BoundBox
Grid size: 0.05 mm, coarser for large parts (at most ~4 million cells per section); stated in the result.
"""
import json
import math
import os
import sys
import traceback

import FreeCAD as App
import Part

V = App.Vector
RES = 0.05                  # Standard-Rasterweite; aktuell gültige steht in RASTER["res"]
RASTER = {"res": RES}
MAX_ZELLEN = 4.0e6
VERFAHRWEG = (300.0, 200.0)  # [M10] daten/maschine_carvera_air.toml
RAND_WEG = 3.0
RAND = 6.0                  # mm of clearance around the part in the grid (the cutter may stand there)
SPIEL_LUECKE = 0.4          # K02
RESERVE_TIEFE = 1.0         # K02: depth <= cutting length - 1
KANDIDATEN = [("+Z", (0, 0, 1)), ("-Z", (0, 0, -1)), ("-Y", (0, -1, 0)), ("+Y", (0, 1, 0)),
              ("-X", (-1, 0, 0)), ("+X", (1, 0, 0))]


def lade_werkzeuge(wurzel, mit_bestellt=False):
    """[W01] [W09] Flat cutters from the owner's inventory (daten/bestand.toml), type data from daten/fraeser.toml."""
    if wurzel not in sys.path:
        sys.path.insert(0, wurzel)
    from vibemill import fraeser
    return [w for w in fraeser.verfuegbar(mit_bestellt) if w["typ"] == "flach"]


def normalen(face, n=5):
    """Normalen an n×n Stellen im Parameterbereich (innen, ohne Rand). Deterministisch."""
    u0, u1, v0, v1 = face.ParameterRange
    out = []
    for i in range(n):
        for j in range(n):
            u = u0 + (u1 - u0) * (i + 0.5) / n
            v = v0 + (v1 - v0) * (j + 0.5) / n
            try:
                out.append(face.normalAt(u, v))
            except Exception:  # noqa: BLE001
                pass
    return out


def lage_bewerten(solid, richtung):
    """Undercuts (number of faces, area) and height along 'richtung' [K04]."""
    u = V(*richtung)
    hoehe = [v.Point.dot(u) for v in solid.Vertexes]
    zmin = min(hoehe)
    unter, unter_flaeche = 0, 0.0
    for f in solid.Faces:
        ns = normalen(f)
        if not ns:
            continue
        nz = [n.dot(u) for n in ns]
        if min(nz) >= -0.01:
            continue
        unten = f.Surface.TypeId == "Part::GeomPlane" and max(nz) < -0.999 and abs(f.CenterOfMass.dot(u) - zmin) < 0.01
        if not unten:
            unter += 1
            unter_flaeche += f.Area
    return unter, unter_flaeche, max(hoehe) - zmin


def ausrichten(solid, richtung):
    """Rotation richtung -> +Z, longest side in X, top at Z0, XY minimum 0 (for the analysis)."""
    s = solid.copy()
    rot = App.Rotation(V(*richtung), V(0, 0, 1))
    s.Placement = App.Placement(V(0, 0, 0), rot).multiply(s.Placement)
    s = s.copy()
    bb = s.optimalBoundingBox()                               # [F10]
    if bb.YLength > bb.XLength + 1e-6:
        s.rotate(V(0, 0, 0), V(0, 0, 1), 90)
        bb = s.optimalBoundingBox()
    s.translate(V(-bb.XMin, -bb.YMin, -bb.ZMax))
    return s


def raster_schnitt(s, z, bb):
    """Cross section at height z as a grid mask (even-odd over all wires)."""
    import numpy as np
    from matplotlib.path import Path as MPath
    res = RASTER["res"]
    nx = int(round((bb.XLength + 2 * RAND) / res))
    ny = int(round((bb.YLength + 2 * RAND) / res))
    xs = bb.XMin - RAND + (np.arange(nx) + 0.5) * res
    ys = bb.YMin - RAND + (np.arange(ny) + 0.5) * res
    X, Y = np.meshgrid(xs, ys)
    pts = np.column_stack([X.ravel(), Y.ravel()])
    m = np.zeros(X.shape, dtype=bool)
    for w in s.slice(V(0, 0, 1), z):
        p = [(q.x, q.y) for q in w.discretize(Deflection=0.01)]
        if len(p) >= 3:
            m ^= MPath(p).contains_points(pts).reshape(X.shape)
    return m, X, Y


def engstellen(material, X, Y, d):
    """Free areas a flat cutter of Ø d cannot reach, excluding the fillets of inside corners. [K02] [K01]"""
    import numpy as np
    from scipy.ndimage import distance_transform_edt, label
    res = RASTER["res"]
    frei = ~material
    r = d / 2
    abstand = distance_transform_edt(frei) * res - res / 2     # Abstand zum Material
    mitte = abstand >= r
    erreicht = distance_transform_edt(~mitte) * res <= r if mitte.any() else np.zeros_like(frei)
    nicht = frei & ~erreicht
    lab, n = label(nicht)
    kehle = (1 - math.pi / 4) * r * r          # Hohlkehle an einer 90°-Ecke
    out = []
    for k in range(1, n + 1):
        mk = lab == k
        flaeche = mk.sum() * res * res
        if flaeche <= 4 * kehle + 0.1:
            continue
        breite = 2 * float(abstand[mk].max()) + res
        jj, ii = np.nonzero(mk)
        out.append({"breite": round(breite, 2), "flaeche": round(float(flaeche), 2),
                    "x": round(float(X[jj, ii].mean()), 1), "y": round(float(Y[jj, ii].mean()), 1)})
    out.sort(key=lambda e: (e["x"], e["y"]))
    return out


def analysiere(a, wurzel):
    befunde = []

    def befund(regel, art, text):
        befunde.append({"regel": regel, "art": art, "text": text})

    datei = a["datei"]
    ergebnis = {"datei": datei, "masstab": a.get("masstab", 1.0), "befunde": befunde, "machbar": False}
    endung = os.path.splitext(datei)[1].lower()
    if endung not in (".step", ".stp"):
        befund("K09", "ablehnen", "Nur STEP im Kasten v0 (Datei ist %s). STL/Netze kommen später." % endung)
        return ergebnis
    shape = Part.read(datei)
    solids = shape.Solids
    if len(solids) != 1 or not solids[0].isValid():
        befund("K09", "ablehnen", "Erwartet genau einen gültigen Volumenkörper, gefunden: %d (gültig: %s)"
               % (len(solids), [s.isValid() for s in solids]))
        return ergebnis
    solid = solids[0]
    if len(solid.Shells) > 1:                                    # [K14]
        befund("K14", "ablehnen", "Der Körper hat %d Hüllen, also einen geschlossenen Hohlraum. Der ist aus einem Block "
               "von oben nicht fräsbar. Vorschlag: Hohlraum nach unten öffnen und einen eigenen Deckel vorsehen "
               "(zwei Teile)." % len(solid.Shells))
        return ergebnis
    m = float(a.get("masstab", 1.0))
    if abs(m - 1.0) > 1e-9:
        solid = solid.copy()
        solid.scale(m)
    # --- Lage [K04]
    tabelle = []
    for name, r in KANDIDATEN:
        unter, ufl, h = lage_bewerten(solid, r)
        tabelle.append({"oben": name, "hinterschnitte": unter, "hinterschnitt_flaeche": round(ufl, 1),
                        "hoehe": round(h, 3)})
    ergebnis["lagen"] = tabelle
    if a.get("oben", "auto") != "auto":
        wahl = next(t for t in tabelle if t["oben"] == a["oben"])
    else:
        wahl = sorted(tabelle, key=lambda t: (t["hinterschnitte"], t["hoehe"], tabelle.index(t)))[0]
    ergebnis["oben"] = wahl["oben"]
    if wahl["hinterschnitte"]:
        befund("K04", "ablehnen", "Keine Lage ohne Hinterschnitte von oben (beste: %s mit %d Flächen, %.1f mm²)."
               % (wahl["oben"], wahl["hinterschnitte"], wahl["hinterschnitt_flaeche"]))
    s = ausrichten(solid, dict(KANDIDATEN)[wahl["oben"]])
    bb = s.optimalBoundingBox()
    ergebnis["masse"] = {"x": round(bb.XLength, 3), "y": round(bb.YLength, 3), "z": round(bb.ZLength, 3)}
    # --- Arbeitsraum [M10]: vor jeder teuren Rechnung
    if bb.XLength > VERFAHRWEG[0] - 2 * RAND_WEG or bb.YLength > VERFAHRWEG[1] - 2 * RAND_WEG:
        befund("M10", "ablehnen", "Teil liegt %.1f × %.1f mm, der Verfahrweg der Air ist %.0f × %.0f (mit %.0f mm Rand "
               "je Seite). Nur in mehreren Aufspannungen machbar, außerhalb des Kastens."
               % (bb.XLength, bb.YLength, VERFAHRWEG[0], VERFAHRWEG[1], RAND_WEG))
        return ergebnis
    zellen = (bb.XLength + 2 * RAND) * (bb.YLength + 2 * RAND) / (RES * RES)
    RASTER["res"] = RES if zellen <= MAX_ZELLEN else math.ceil(
        100 * math.sqrt((bb.XLength + 2 * RAND) * (bb.YLength + 2 * RAND) / MAX_ZELLEN)) / 100
    ergebnis["raster_mm"] = RASTER["res"]
    # --- Faces: planes, walls, freeform [K10] [K03]
    ebenen, waende, freiform, fasen = {}, [], [], []
    for i, f in enumerate(s.Faces):
        ns = normalen(f)
        if not ns:
            continue
        nz = [n.z for n in ns]
        if min(nz) > 0.999:
            z = round(f.CenterOfMass.z, 2) + 0.0          # + 0.0: avoids "-0.0"
            ebenen[z] = ebenen.get(z, 0.0) + f.Area
        elif max(nz) < -0.999:
            continue                                            # Underside (undercuts already checked above)
        elif max(nz) - min(nz) > 0.02:
            freiform.append(i + 1)
        else:
            neigung = math.degrees(math.asin(max(-1.0, min(1.0, sum(nz) / len(nz)))))
            hoehe = f.BoundBox.ZLength if f.Surface.TypeId == "Part::GeomPlane" else _hoehe(f)
            if abs(neigung - 45.0) <= FASE_TOLERANZ and hoehe <= FASE_MAX_HOEHE:   # [K11] chamfer, not a draft angle
                fasen.append((round(hoehe, 2), i + 1))
            else:
                waende.append(neigung)
    ergebnis["ebenen"] = [{"z": z, "flaeche": round(fl, 1)} for z, fl in sorted(ebenen.items(), reverse=True)]
    schraeg = [w for w in waende if abs(w) > 0.05]
    ergebnis["waende"] = {"anzahl": len(waende), "schraeg": len(schraeg),
                          "neigung_min": round(min(schraeg), 2) if schraeg else 0.0,
                          "neigung_max": round(max(schraeg), 2) if schraeg else 0.0}
    if freiform:
        befund("K10", "ablehnen", "%d Fläche(n) mit wechselnder Neigung (Freiform/Rundung), z. B. Face%d. "
               "Das ist kein 2,5D-Teil." % (len(freiform), freiform[0]))
    if schraeg:
        befund("K03", "warnung", "%d Wände sind schräg (%.1f° bis %.1f°, z. B. Formschräge). Gefräst wird senkrecht "
               "am größten Umriss (unten)." % (len(schraeg), min(schraeg), max(schraeg)))
    ergebnis["fasen"] = [{"face": n, "hoehe": h} for h, n in sorted(fasen, key=lambda t: t[1])]
    if fasen:
        befund("K11", "info", "%d Fläche(n) mit 45° bis %.2f mm Höhe: Fase, gefräst mit dem Fasenfräser 90° "
               "(nicht als Formschräge behandelt)." % (len(fasen), max(h for h, _ in fasen)))
    # --- Height against cutting length [W01]: cheap, so done before the narrow spots
    werkzeuge = lade_werkzeuge(wurzel, bool(a.get("mit_bestellt")))
    ergebnis["fraeser"] = [{"id": w["id"], "d": w["d"], "l": w["l"], "status": w["bestand"]["status"],
                            "bestaetigt": w["bestand"]["bestaetigt"]} for w in werkzeuge]
    unbestaetigt = [w["name"] for w in werkzeuge if not w["bestand"]["bestaetigt"]]
    if unbestaetigt:
        befund("W09", "info", "Gerechnet mit %d Flachfräsern aus dem Bestand%s; davon %d noch nicht bestätigt "
               "(nur laut Recherche): %s." % (len(werkzeuge), " inkl. bestellter" if a.get("mit_bestellt") else "",
                                              len(unbestaetigt), ", ".join(unbestaetigt)))
    if bb.ZLength + 0.5 > max(w["l"] for w in werkzeuge):
        befund("W01", "ablehnen", "Teil %.1f mm hoch, längste Schneide im Bestand %.0f mm." % (bb.ZLength, max(w["l"] for w in werkzeuge)))
    # --- Narrow spots per cutter [K02], over all steps (expensive: only if nothing has been rejected yet)
    if any(b["art"] == "ablehnen" for b in befunde):
        befund("K02", "info", "Engstellen nicht geprüft: das Teil ist schon aus anderen Gründen abgelehnt.")
    else:
        engstellen_pruefen(s, bb, ergebnis, werkzeuge, befund)
    befund("K01", "info", "Innenecken werden rund: " + ", ".join("r %.2f mit %s" % (w["d"] / 2, w["name"])
                                                               for w in sorted(werkzeuge, key=lambda w: -w["d"])))
    brett_pruefen(a, bb, befund)
    ergebnis["machbar"] = not any(b["art"] == "ablehnen" for b in befunde)
    return ergebnis


MAX_MELDUNGEN = 5
FASE_TOLERANZ = 1.5          # [K11] Grad um 45°
FASE_MAX_HOEHE = 1.55        # Cutting height of the 90° chamfer cutter (daten/fraeser.toml: fase_90 l = 1.5) + grid


def _hoehe(f):
    """Z extent of a face from its edges (not from BoundBox, rule F10)."""
    zs = [e.valueAt(e.FirstParameter + (e.LastParameter - e.FirstParameter) * k / 8).z
          for e in f.Edges for k in range(9)]
    return max(zs) - min(zs) if zs else 0.0


def engstellen_pruefen(s, bb, ergebnis, werkzeuge, befund):
    """[K02] Narrow spots over all steps; at most MAX_MELDUNGEN individual reports (narrowest first), the rest counted."""
    zs = sorted({0.0} | {e["z"] for e in ergebnis["ebenen"]}, reverse=True)
    schnitte = [(z - 0.05, (zs[k + 1] if k + 1 < len(zs) else bb.ZMin)) for k, z in enumerate(zs)]
    schnitte.append((bb.ZMin + 0.05, bb.ZMin))
    eng = []
    for z, z_bis in schnitte:
        mat, X, Y = raster_schnitt(s, z, bb)
        for w in sorted(werkzeuge, key=lambda w: -w["d"]):
            for e in engstellen(mat, X, Y, w["d"]):
                eng.append(dict(e, z=round(z, 2), z_bis=round(z_bis, 2), werkzeug=w["id"], d=w["d"]))
    # merge the same spot across several sections: the lowest bottom edge counts for reach,
    # the narrowest width for the diameter
    # (a spot shifts slightly from section to section with the draft angle: neighbors within 2 mm are the same spot)
    stellen = []
    for e in sorted(eng, key=lambda e: (e["werkzeug"], e["x"], e["y"], -e["z"])):
        alt = next((s_ for s_ in stellen if s_["werkzeug"] == e["werkzeug"]
                    and abs(s_["x"] - e["x"]) <= 2.0 and abs(s_["y"] - e["y"]) <= 2.0), None)
        if alt is None:
            stellen.append(dict(e))
        else:
            alt["z_bis"] = min(alt["z_bis"], e["z_bis"])
            alt["breite"] = min(alt["breite"], e["breite"])
    ergebnis["engstellen"] = sorted(stellen, key=lambda e: (e["werkzeug"], e["x"], e["y"]))
    # for each spot the largest cutter cannot handle: does any cutter in the kit fit (width + depth)?
    groesster = max(werkzeuge, key=lambda w: w["d"])
    probleme = []
    for e in [e for e in ergebnis["engstellen"] if e["werkzeug"] == groesster["id"]]:
        tiefe = -e["z_bis"]
        passend = [w for w in werkzeuge if w["d"] + SPIEL_LUECKE <= e["breite"] + 1e-6
                   and tiefe <= w["l"] - RESERVE_TIEFE]
        e["passend"] = [w["id"] for w in passend]
        if not passend:
            breit_genug = [w for w in werkzeuge if w["d"] + SPIEL_LUECKE <= e["breite"] + 1e-6]
            tief_genug = [w for w in werkzeuge if tiefe <= w["l"] - RESERVE_TIEFE]
            noetig = min(w["d"] for w in tief_genug) + SPIEL_LUECKE if tief_genug else None
            grund = []
            for w in breit_genug:
                grund.append("%s reicht nur %.0f mm tief (Schneide %.0f)" % (w["name"], w["l"] - RESERVE_TIEFE, w["l"]))
            if noetig:
                grund.append("Vorschlag: Lücke auf ≥ %.1f mm verbreitern" % (math.ceil(noetig * 10 - 1e-9) / 10))
            probleme.append((e["breite"], e["x"], e["y"], tiefe, "; ".join(grund)))
    probleme.sort()
    for breite, x, y, tiefe, grund in probleme[:MAX_MELDUNGEN]:
        befund("K02", "ablehnen", "Engstelle %.2f mm breit, %.1f mm tief bei X%.1f Y%.1f: kein Fräser aus dem Bestand passt. %s"
               % (breite, tiefe, x, y, grund))
    if len(probleme) > MAX_MELDUNGEN:
        befund("K02", "ablehnen", "… und %d weitere Engstellen (alle in ergebnis['engstellen'])."
               % (len(probleme) - MAX_MELDUNGEN))


def brett_pruefen(a, bb, befund):
    """[K07] Part height against board minus facing."""
    if a.get("brett_dicke"):
        t, plan = float(a["brett_dicke"]), float(a.get("plan", 0.0))
        rest = t - plan
        if bb.ZLength > rest + 1e-6:
            befund("K07", "warnung", "Teil ist %.2f mm hoch, Brett gibt nach Planen nur %.2f: das Teil wird %.2f dick "
                   "(Rückseite fehlt %.2f mm)." % (bb.ZLength, rest, rest, bb.ZLength - rest))
        else:
            befund("K07", "info", "Teil %.2f mm, Brett %.2f (−%.2f Planen): %.2f mm bleiben unter dem Teil."
                   % (bb.ZLength, t, plan, rest - bb.ZLength))


def main():
    a = json.loads(os.environ["VIBEMILL_ARGS"])
    wurzel = os.environ["VIBEMILL_WURZEL"]
    try:
        e = analysiere(a, wurzel)
    except Exception:  # noqa: BLE001
        e = {"fehler": traceback.format_exc()}
    with open(os.environ["VIBEMILL_AUS"], "w", encoding="utf-8") as f:
        json.dump(e, f, ensure_ascii=False, indent=1)


main()
os._exit(0)

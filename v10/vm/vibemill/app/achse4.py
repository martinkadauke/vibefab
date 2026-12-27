# -*- coding: utf-8 -*-
"""Start the 4th axis through vibemill, replacing the Makera app: everything runs through vibemill, and it should be as easy as making 3-axis models.

Start sequence like the Makera app at the "4th Axis" zero point (Carvera community controller main.py play/apply/set_work_origin, Controller.py autoCommand/wcsClearRotation/liftToClearance; firmware ATCHandler.cpp M495 and fill_zprobe_abs_scripts):
  1. G90 G53 G0 Z<clearance_z>          Z all the way up
  2. G10L2R0P0                           coordinate system rotation off
  3. G10L2P0 X<anchor1_x + rotation_offset_x + D> Y<anchor1_y + rotation_offset_y>
                                         X0 = free end of the workpiece: D = distance from the right wall of the silver
                                         box (headstock) to it; Y0 = rotation axis
  4. M493.2 T-1, M220 S100               as in the 3-axis start: the mill asks for the probe every time
  5. buffer M495 X<xmin>Y<ymin>O0P1       O without F = Z for the 4th axis. The mill raises Z, moves Y out of the chuck
                                         (clearance_y), changes to the probe, probes at the module's fixed point
                                         and sets G10 L20 P0 Z<rotation_offset_z>: Z0 = rotation axis. P1: then moves over the
                                         zero point. The firmware only checks X/Y of the line for plausibility.
  6. play <file>
The Makera app does not set A 0 at start. The user aligns beforehand in 🕹 Fahren and taps "📐 A = 0 hier"
(fahren.a_null, G10 L20 P0 A0). D applies per folder until the user changes it: follow-up jobs take it over like the first probing.

Taking over Z: Z0 here is the rotation axis, probed at the module's fixed point. No workpiece and no milling moves it. So, as with the board (app/z_null.py): a follow-up file of the same folder and setup skips step 5 as long as G54 Z matches and no fault occurred since probing. The mill asks for the tool via M493.2 T-1 + T<n> M6 and measures it. Ends only with "📍 Neu antasten" or "🔄 Neu gespannt" (brett_geaendert), or a job from another folder. If taking over is not possible (G54 Z differs, fault, nothing remembered), probing at the module happens as before; this is always safe there, so there is no ⛔ as with the board.
"""
import json
import time

from .. import hochladen
from . import carvera, mappen

D_MIN, D_MAX = 5.0, 260.0          # mm; working space of the Air module is ~200 long
A_TOL = 0.01                       # degrees: how closely the mill's A offset must still match the one from "📐 A = 0 hier"
# Tailstock: at the far right it hits the frame when moving Y (Y Axis Motor Error)
REITSTOCK = "🔧 Reitstock ab"
D_FRAGE = "D = Abstand von der rechten Wand des silbernen Kastens (links, Spindelstock) bis zum freien Werkstückende"


def _datei():
    return mappen.APP_DATEN / "achse4_d.json"


def _alle():
    try:
        return json.loads(_datei().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def d_lesen(mid):
    """Remembered D of this folder: {d_mm, zeit, wer} or None."""
    r = _alle().get(mid)
    return r if isinstance(r, dict) and r.get("d_mm") is not None else None


def d_setzen(mid, d_mm, wer="nutzer"):
    try:
        d = round(float(str(d_mm).replace(",", ".")), 2)
    except (TypeError, ValueError):
        raise ValueError("D: eine Zahl in mm, z. B. 134,9")
    if not D_MIN <= d <= D_MAX:
        raise ValueError("D %g mm: erlaubt %g bis %g mm" % (d, D_MIN, D_MAX))
    alle = _alle()
    alle[mid] = {"d_mm": d, "zeit": time.strftime("%Y-%m-%d %H:%M:%S"), "wer": wer}
    p = _datei()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(alle, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(p)
    return alle[mid]


def _z(x):
    return ("%.1f" % x).replace(".", ",")


def startplan(m, mid, d, b, info, nc, probleme, reihenfolge, warten="", neu_antasten=False):
    """Start plan of a file with A words, in the same form as steuerung.startplan. neu_antasten: the user chose "📍 Neu antasten" (or the app showed no "♻️ Z übernommen"), then never take over."""
    from .. import verfahrweg
    from . import fahren, z_null
    datei = d["datei"]
    probleme, hinweise = list(probleme), []
    pfad = "%s/%s/%s" % (hochladen.ZIEL, hochladen.ordnername(m["name"]), datei)
    v = carvera.VERBINDUNG
    anker = (v.anker if v else {}) or {}
    a1x, a1y, cz = anker.get("anchor1_x"), anker.get("anchor1_y"), anker.get("clearance_z")
    rx, ry, rz = anker.get("rotation_offset_x"), anker.get("rotation_offset_y"), anker.get("rotation_offset_z")
    if None in (a1x, a1y, cz, rx, ry, rz):
        probleme.append("Anker 1, sichere Höhe oder Lage der Drehachse (rotation_offset) noch nicht aus der Fräse "
                        "gelesen (Verbindung?)")
    s = (v.status if v is not None and v.frisch(5.0) else None) or {}
    if s and not s.get("achse4_frei"):
        probleme.append("Die Fräse meldet keine 4. Achse (Drehachse nicht freigeschaltet)")
    # D: the value remembered per folder in the app (📏 ✏️) applies first; otherwise einrichten.json "d_mm", so the user does not have to enter it again. Only if both are missing: ⛔
    dg = d_lesen(mid)
    if not dg and b.get("d_mm") is not None:
        try:
            d_blatt = float(b["d_mm"])
        except (TypeError, ValueError):
            d_blatt = None
        if d_blatt is not None and D_MIN <= d_blatt <= D_MAX:
            dg = {"d_mm": d_blatt, "zeit": "", "wer": "mappe"}
        else:
            probleme.append("einrichten.json d_mm %r: erlaubt %g bis %g mm" % (b["d_mm"], D_MIN, D_MAX))
    if not dg:
        probleme.append("D fehlt: 📏 D eintragen (%s)" % D_FRAGE)
    # A 0 from 🕹 Fahren; if the mill's A offset has changed since (Makera app, other G10), realign
    an = fahren.a_stand()
    if not an:
        probleme.append("A 0 noch nicht gesetzt: 🕹 Fahren → 🔄 4. Achse ausrichten, dann 📐 A = 0 hier")
    elif s.get("maschine_a") is not None and s.get("werkstueck_a") is not None and an.get("maschine_a") is not None:
        jetzt = float(s["maschine_a"]) - float(s["werkstueck_a"])
        if abs(jetzt - float(an["maschine_a"])) > A_TOL:
            probleme.append("A 0 ist seit „📐 A = 0 hier“ (%s) verstellt (Versatz %.3f° statt %.3f°): in 🕹 Fahren neu "
                            "ausrichten" % (str(an.get("zeit", "?"))[11:16], jetzt, float(an["maschine_a"])))
    if not str(b.get("leveling") or "aus").lower().startswith("aus"):
        hinweise.append("Leveling gibt es auf der 4. Achse nicht: bleibt aus")
    xmin, ymin = info["g1_min"][0], info["g1_min"][1]
    xmax, ymax = info["g1_max"][0], info["g1_max"][1]
    if xmin is None or ymin is None:
        probleme.append("Die Datei hat keine Fräsbahn")
        xmin = ymin = xmax = ymax = 0.0
    xo = yo = None
    if dg and None not in (rx, ry):
        xo, yo = float(rx) + float(dg["d_mm"]), float(ry)
        if a1x is not None and a1y is not None:          # [M16] as in the 3-axis start, with the zero point of the 4th axis
            probleme += ["Verfahrweg: " + x for x in verfahrweg.pruefen(info, (xo, yo), {"X": a1x, "Y": a1y})]
    # ✋ Beforehand: many ⚠ were unsettling, so a routine step is a checkmark in the app, not a warning
    pruefen = [REITSTOCK] + [str(x) for x in b.get("pruefen_vor_start") or []]
    erstes = next((e["T"] for e in info["ereignisse"] if e["art"] == "wechsel"), None)
    if erstes is None and d.get("werkzeuge"):
        erstes = d["werkzeuge"][0]["t"]
    from .steuerung import VERGESSEN
    # Taking over Z: the probing spot is the module's fixed point (rotation axis in machine coordinates), not D
    z0 = {"stelle": "Modul", "uebernommen": False, "moeglich": False}
    if None not in (a1x, a1y, rx, ry) and erstes is not None:
        z0.update(stelle_mcs=[round(float(a1x) + float(rx), 3), round(float(a1y) + float(ry), 3)], moeglich=True)
        if neu_antasten:
            z0["nein"] = "📍 Neu antasten"
        else:
            try:
                w, grund = z_null.angebot(mid, d, z0["stelle_mcs"], v)
            except Exception as ex:  # noqa: BLE001 - im Zweifel antasten
                w, grund = None, "nicht prüfbar (%s)" % ex
            if w and not w.get("warnung"):
                z0.update(uebernommen=True, von=w)
            elif w:
                z0["nein"] = w["warnung"]            # Fault since probing: probe again at the module, without asking
            elif grund:
                z0["nein"] = str(grund)
                if isinstance(grund, z_null.Warten) and not warten:
                    # as with the board: wait briefly, the app fetches the start plan again as soon as the mill reports "Ready"
                    warten = ("⏳ warte auf die Fräse: %s. Danach wird das Z der ersten Antastung übernommen" % grund)
        lg = z_null.lage(mid, d.get("aufspannung"))
        if lg:
            z0["lage"] = lg
    befehle = []
    if not probleme:
        befehle = (["G90 G53 G0 Z%.3f" % cz, "G10L2R0P0", "G10L2P0X%.3fY%.3f" % (a1x + xo, a1y + yo), VERGESSEN,
                    "M220 S100"] + ([] if z0["uebernommen"] else ["buffer M495 X%.3fY%.3fO0P1" % (xmin, ymin)])
                   + ["play " + pfad])
    von = z0.get("von") or {}
    q = von.get("quelle") or {}
    text = [
        "Nullpunkt 4. Achse: X0 = freies Werkstückende, D %s mm ab dem silbernen Kasten%s; Y0/Z0 = Drehachse" % (
            _z(dg["d_mm"]) if dg else "?", "" if not dg else " (aus der Mappe)" if dg.get("wer") == "mappe"
            else " (gemerkt %s)" % str(dg.get("zeit", ""))[11:16]),
        "A 0: %s" % ("gesetzt %s in 🕹 Fahren" % str(an.get("zeit", ""))[11:16] if an else "fehlt"),
        ("♻️ Z von %s übernommen (Drehachse, angetastet %s) – keine Probe, kein Antasten" % (
            q.get("datei") or "?", time.strftime("%H:%M", time.localtime(float(q.get("t") or 0)))))
        if z0["uebernommen"] else
        "Z: automatisch am festen Antastpunkt des Moduls (wie die Makera-App), vorher fährt Y aus dem Futter%s" % (
            " (nicht übernommen: %s)" % z0["nein"] if z0.get("nein") and z0.get("lage") else ""),
        "Leveling: aus",
        "Unterlage: keine, das Werkstück hängt im Futter der 4. Achse",
        "Datei: %s" % pfad,
        "Keine Probe: die Fräse fragt gleich nach T%d und misst ihn ein" % int(erstes) if z0["uebernommen"] else
        "Zuerst fragt die Fräse IMMER nach der Probe (Werkzeug 0), auch wenn sie schon steckt; nach dem Antasten %s"
        % ("T%d" % int(erstes) if erstes is not None else "das erste Werkzeug"),
    ]
    return {"mappe": mid, "datei": datei, "pfad_karte": pfad, "befehle": befehle, "text": text, "probleme": probleme,
            "hinweise": hinweise, "taster_3d": False, "korrektur": None, "gedreht": None, "brettcheck": None,
            "z_bezug": None, "stock": b.get("stock") or m.get("stock"), "stock_ecke": [0.0, 0.0], "ohne_karte": False,
            "antasten": None, "bahn": [xmin, ymin, xmax, ymax], "versatz": [xo, yo] if xo is not None else None,
            "sha256": d.get("sha256", ""), "nc": str(nc), "aufspannung": d.get("aufspannung") or "-",
            "z0": z0, "reihenfolge": reihenfolge,
            "warten": warten, "unterlage": None, "pruefen": pruefen,
            "dreh": {"d": dg, "d_vorschlag": b.get("d_mm"), "d_frage": D_FRAGE, "a_null": an}}

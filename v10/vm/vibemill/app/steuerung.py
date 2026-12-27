# -*- coding: utf-8 -*-
"""Stage 2: vibemill controls the Carvera Air (instead of the Makera app).

All settings that must be made in the Makera app are to be set automatically when the job is started through vibemill.

What the Makera app sends at start (MakeraInc/CarveraController, Controller.py/makera.py; firmware v1.0.8 ATCHandler.cpp/Player.cpp):
  1. Zero point: `G10L2P0X<anchor1_x + offset X>Y<anchor1_y + offset Y>` (machine coordinates, anchor from the mill's configuration)
  2. `buffer M495 X<xmin>Y<ymin>O<ox>F<oy>`: before the program, probe Z at (xmin+ox, ymin+oy); xmin/ymin = smallest point of the non-rapid path in workpiece coordinates. (C/D edge tracing, A/B/I/J/H leveling: not here.)
  3. Wait 0.5 s, then `play /sd/gcodes/<folder>/<file>`
  Confirm tool change: `M490.2` (like a short press of the button in the "Tool" state).
  Pause `suspend`/`resume`, feed hold `!`/`~`, stop `abort`, emergency halt 0x18, unlock `$X`.

Safety rules (the goal requires motion; before that the AI assistant was bound to "never start, never move"):
- A job is started only on the user's tap in the app, after a dialog that lists every setting; never automatically, never from Telegram or HA. The AI assistant starts nothing itself.
- Only when "Idle", no active job, anchor read from the mill, file on the card identical to the folder by MD5.
- Probe only at a spot at least 5 mm inside the workpiece; otherwise no start.
- Leveling as per the manual is not (yet) started by vibemill. 4-axis files: own start sequence in app/achse4.py (zero point from D and rotation_offset, Z at the module's fixed point, A 0 beforehand in Jog).
"""
import hashlib
import math
import re
import time
from pathlib import Path

from .. import drehen, hochladen, opferplatte
from . import bahn, carvera, gedreht, lauf, mappen, z_null

PROBE_STANDARD = (5.0, 5.0)        # Makera-App: Z-Antasten 5/5 neben dem kleinsten Bahnpunkt

# 3D probe (Makera 3D Wired Probe). From the firmware (MakeraInc/CarveraFirmware ATCHandler.cpp) and the Makera app (CarveraController makera.py ProbeOutsideCorner):
# - Tool 9999 = 3D probe: the tool change calibrates it like the probe and switches it on; M495 probes Z with it too.
# - M480.1/.2/.3/.4 = outside corner rear left / rear right / front right / front left. X/Y: how far it moves outward from the start spot (default 20), Z: how deep below the top it probes the edges (2), D: ball diameter (2).
#   From the current spot: Z down -> Z0, X outward, down in -Z, edge -> X0 (ball radius subtracted), likewise Y -> Y0, back to the start height and to X0 Y0. So it sets X0 Y0 Z0 itself (G10 L20).
# A file requests it in einrichten.json: "taster_3d": {"ecke": "links_vorne", "abstand": 20, "tiefe": 2}. The program's zero point is then exactly this corner of the workpiece, Z0 its top at the start spot.
TASTER_3D_ECKEN = {"links_hinten": 1, "rechts_hinten": 2, "rechts_vorne": 3, "links_vorne": 4}
TASTER_3D_KUGEL = 2.0              # Ball diameter (default of the Makera app), unverified on the owner's probe
TASTER_3D_HOEHE = 10.0             # height above the top at which it moves outward (over the L-bracket)
WINKEL_HOEHE = 6.0                 # Height of the L-bracket (6 mm)


def taster_3d_plan(t3, stock):
    """Buffer commands before "play", text, hints and problems for probing a corner with the 3D probe.
    stock = [length X, width Y, thickness]. Beforehand the approximate zero point from anchor 1 (G10 L2) is set, so the start spot lies over the wood."""
    ecke = str(t3.get("ecke") or "links_vorne")
    abstand = float(t3.get("abstand") or 20.0)
    tiefe = float(t3.get("tiefe") or 2.0)
    kugel = float(t3.get("kugel") or TASTER_3D_KUGEL)
    probleme, hinweise = [], []
    n = TASTER_3D_ECKEN.get(ecke)
    if n is None:
        probleme.append("3D-Taster: Ecke „%s“ unbekannt (%s)" % (ecke, ", ".join(TASTER_3D_ECKEN)))
        n = 4
    s = min(10.0, abstand - kugel / 2 - 5.0)         # Start spot far enough inside that it safely clears the edge
    if s < 5.0:
        probleme.append("3D-Taster: abstand %g zu klein (mindestens %g)" % (abstand, 10.0 + kugel / 2))
    if not stock or len(stock) < 2:
        probleme.append("3D-Taster: Stock-Maß unbekannt, die Startstelle ist nicht bestimmbar")
        stock = [0.0, 0.0]
    sx = s if ecke.startswith("links") else float(stock[0]) - s
    sy = s if ecke.endswith("vorne") else float(stock[1]) - s
    dicke = float(stock[2]) if len(stock) > 2 else None
    op = opferplatte.aktuell()                         # L-bracket on the MDF board: as high as measured
    wh = float(op.get("winkel_hoehe_mm") or WINKEL_HOEHE) if op else WINKEL_HOEHE
    if ("links" in ecke or "vorne" in ecke) and (dicke is None or dicke - tiefe < wh + 1.0):
        hinweise.append("L-Winkel vor dem Antasten abnehmen: der Taster taucht neben der Kante %g mm unter die "
                        "Oberseite%s" % (tiefe, " (Brett %g mm)" % dicke if dicke is not None else ""))
    befehle = ["buffer M6T%d" % bahn.TASTER_3D_T,                    # 3D-Taster einsetzen, einmessen
               "buffer M495X%.3fY%.3fO0F0" % (sx, sy),               # Find the top quickly (Z0 provisional)
               "buffer G90G0X%.3fY%.3f" % (sx, sy),
               "buffer G90G0Z%.3f" % TASTER_3D_HOEHE,                # 10 mm above it, otherwise M480 crawls at 60 mm/min
               "buffer M400",                                        # be there first: M480 remembers the start spot
               "buffer M480.%d X%g Y%g Z%g D%g" % (n, abstand, abstand, tiefe, kugel)]
    text = ["Zuerst fragt die Fräse IMMER nach dem 3D-Taster (Werkzeug 9999), auch wenn er schon steckt, und misst ihn ein",
            "Er tastet die Oberseite bei X %.1f / Y %.1f an und dann die Ecke %s: X0 Y0 = die Kanten "
            "(Kugel %g mm), Z0 = Oberseite" % (sx, sy, ecke.replace("_", " "), kugel),
            "Dafür fährt er %g mm über die Kanten hinaus und taucht dort %g mm unter die Oberseite" % (abstand - s, tiefe)]
    return {"befehle": befehle, "text": text, "hinweise": hinweise, "probleme": probleme, "start": [sx, sy],
            "ecke": ecke}
VERGESSEN = "M493.2 T-1"           # [M13] The mill forgets its remembered tool: the next change/probing asks
RAND_MIN = 5.0                     # Antaststelle mindestens so weit im Holz
RAND_SICHER = 10.0                 # vibemill moves a default probing spot there


def _versatz(origin_text):
    from .. import verfahrweg
    return verfahrweg.versatz_aus(origin_text)


def _abtrag_an(m, mid, d, lg, punkt):
    """Has the point nahe punkt (anchor frame: workpiece + offset) been milled since the first probing of position lg? Files of the same setup marked "milled" since then, cutting paths below Z0 within the radius brettcheck.WIEDER_SCHNITT (cutter + probe ball). -> (deepest point mm, file) or None. An unreadable file counts as milled."""
    from .. import furchen
    from . import brettcheck
    ab = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(lg.get("t") or 0)))
    r, tief = brettcheck.WIEDER_SCHNITT, None
    for dd in m["dateien"]:
        g = dd.get("gefraest") or {}
        if (dd.get("aufspannung") or "-") != (d.get("aufspannung") or "-") or str(g.get("zeit") or "") < ab:
            continue
        vx, vy = _versatz((dd.get("blatt") or {}).get("origin"))
        k = dd.get("korrektur") or {}
        ox, oy = vx + float(k.get("dx") or 0.0), vy + float(k.get("dy") or 0.0)
        try:
            erg = bahn.lesen(mappen.nc_pfad(mid, dd["datei"]))
        except (OSError, KeyError):
            return (0.0, dd["datei"] + " nicht lesbar")
        xs, ys, zs, art = erg["_x"], erg["_y"], erg["_z"], erg["_art"]
        for i in range(min(len(art), len(xs) - 1)):
            z = min(zs[i], zs[i + 1])
            if art[i] != 1 or z >= -0.05 or (tief and -z <= tief[0]):
                continue
            if furchen._abstand_segment(punkt[0], punkt[1], xs[i] + ox, ys[i] + oy, xs[i + 1] + ox, ys[i + 1] + oy) < r:
                tief = (-z, dd["datei"])
    return tief


TASTKUGEL_R = 1.5       # mm: probe ball Ø 2 + 0.5 clearance - a planned surface must be flat this far around the probing spot
FLACH = ("flach", "maiskolben")         # Cutters with a flat bottom: only they plane a surface
FLAECHE_TOL = 0.02      # mm


def _flaeche_pruefen(m, mid, d, lg, punkt, fl):
    """einrichten.json z0_flaeche = {"von": "<file>", "z": <Z in the frame of the first probing>}: the Z0 of this file is the surface that <von> milled flat to z at its probing spot (example: file 03 probes raw wood, files 04 ff. the roof planed by 03). Checked against the paths of all files of the same setup milled since position lg (point in the anchor frame as in _abtrag_an):
    - <von> has run since the first probing (otherwise "seit" is False: the position is newer than the surface);
    - at the center <von> milled with a flat cutter to z ±0.02, and no cut goes deeper there;
    - within the radius TASTKUGEL_R it is milled at least to z everywhere (otherwise the ball would hit higher wood).
    -> {"von", "z", "seit", "ok", "grund"}. Only calculates, moves nothing."""
    from .. import furchen
    try:
        von, zf = str(fl["von"]), float(fl["z"])
    except (KeyError, TypeError, ValueError):
        return {"von": str((fl or {}).get("von") or "?"), "z": None, "seit": True, "ok": False,
                "grund": "z0_flaeche in einrichten.json braucht „von“ (Datei) und „z“ (mm)"}
    ab = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(lg.get("t") or 0)))
    seit = [dd for dd in m["dateien"] if (dd.get("aufspannung") or "-") == (d.get("aufspannung") or "-")
            and str((dd.get("gefraest") or {}).get("zeit") or "") >= ab]
    out = {"von": von, "z": zf, "seit": any(dd["datei"] == von for dd in seit), "ok": False, "grund": ""}
    if not out["seit"]:
        out["grund"] = "%s ist seit der ersten Antastung nicht gelaufen" % von
        return out
    px, py = punkt
    ring = [(px + TASTKUGEL_R * math.cos(k * math.pi / 4), py + TASTKUGEL_R * math.sin(k * math.pi / 4)) for k in range(8)]
    bedeckt = [False] * len(ring)
    tief, von_mitte = None, False            # tief: (z, file) deepest cut that reaches the center
    for dd in seit:
        wzs = {int(w["t"]): w for w in dd.get("werkzeuge") or [] if w.get("t") is not None}
        vx, vy = _versatz((dd.get("blatt") or {}).get("origin"))
        k = dd.get("korrektur") or {}
        ox, oy = vx + float(k.get("dx") or 0.0), vy + float(k.get("dy") or 0.0)
        try:
            erg = bahn.lesen(mappen.nc_pfad(mid, dd["datei"]))
        except (OSError, KeyError):
            out["grund"] = "%s nicht lesbar" % dd["datei"]
            return out
        xs, ys, zs, art, wz = erg["_x"], erg["_y"], erg["_z"], erg["_art"], erg["_wz"]
        for i in range(min(len(art), len(xs) - 1)):
            if art[i] != 1:
                continue
            z_lo, z_hi = min(zs[i], zs[i + 1]), max(zs[i], zs[i + 1])
            if z_lo >= -0.05:
                continue
            w = wzs.get(int(wz[i])) or {}
            try:
                r = float(w["d"]) / 2.0
            except (KeyError, TypeError, ValueError):
                out["grund"] = "Durchmesser von T%d (%s) unbekannt" % (int(wz[i]), dd["datei"])
                return out
            ax, ay, bx, by = xs[i] + ox, ys[i] + oy, xs[i + 1] + ox, ys[i + 1] + oy
            rr = r + TASTKUGEL_R
            if min(ax, bx) > px + rr or max(ax, bx) < px - rr or min(ay, by) > py + rr or max(ay, by) < py - rr:
                continue
            if furchen._abstand_segment(px, py, ax, ay, bx, by) < r:
                if tief is None or z_lo < tief[0]:
                    tief = (z_lo, dd["datei"])
                if dd["datei"] == von and str(w.get("typ") or "") in FLACH and abs(z_hi - zf) <= FLAECHE_TOL \
                        and abs(z_lo - zf) <= FLAECHE_TOL:
                    von_mitte = True
            if str(w.get("typ") or "") in FLACH and z_hi <= zf + FLAECHE_TOL:
                for j, (qx, qy) in enumerate(ring):
                    if not bedeckt[j] and furchen._abstand_segment(qx, qy, ax, ay, bx, by) < r:
                        bedeckt[j] = True
    if not von_mitte:
        out["grund"] = "%s fräst an der Antaststelle nicht eben auf Z %.2f" % (von, zf)
    elif tief[0] < zf - FLAECHE_TOL:
        out["grund"] = "an der Antaststelle reicht ein Schnitt tiefer (Z %.2f, %s): dort ist es nicht eben" % tief
    elif not all(bedeckt):
        out["grund"] = ("im Umkreis der Tastkugel (%.1f mm) ist nicht überall bis Z %.2f gefräst: die Kugel träfe "
                        "höheres Holz" % (TASTKUGEL_R, zf))
    else:
        out["ok"] = True
    return out


def startplan(mid, datei, ohne_karte=False, neu_messen=False, neu_antasten=False, offen=None, z0_trotz=False):
    """What vibemill would set at start, without sending anything to the mill. neu_messen: do not reuse the height map (brettcheck.weiterverwenden), the user chose "Measure again". neu_antasten: do not take over Z0 of the remembered position (z_null), the user chose "Probe again". z0_trotz: the user accepts Z0 despite a warning (disturbance since probing, different probing spot). offen: assigned open runs of the milling archive (count for "already run" as in the jobs list)."""
    m = mappen.mappe(mid, offen)
    d = next((x for x in m["dateien"] if x["datei"] == datei), None)
    if d is None:
        raise KeyError(datei)
    b = d.get("blatt") or {}
    nc = mappen.nc_pfad(mid, datei)
    info = bahn.lesen(nc)
    probleme = []
    warten = ""                                 # ⏳ blocks the start only briefly: the app asks again right away
    b_ = carvera.belegung()                     # Broker: who currently has the mill?
    if b_ is not None:
        probleme.append("Die Fräse ist belegt: %s" % b_["wer"])
    from . import referenz                      # after an abort or fault: $H first
    ref = referenz.offen(carvera.VERBINDUNG)
    if ref is not None:
        probleme.append(referenz.text(ref))
    if d.get("sperre"):                         # Placeholder job before it is missing/has not run, external job
        probleme.append(mappen.sperre_text(d["sperre"]))    # Earlier step (epoxy ...) is open or not yet cured
    # The file is itself a computed placeholder: has the measuring job run and not been redone since?
    es = mappen.eigene_sperre(m, datei)
    if es.get("problem"):
        probleme.append(es["problem"])
    # A preceding job is missing or a milling job of the same side never ran: only after confirmation (start)
    reihenfolge = mappen.reihenfolge(m, datei)
    if info.get("dreh"):                        # 4th axis: own start sequence like the Makera app, app/achse4.py
        from . import achse4
        r = achse4.startplan(m, mid, d, b, info, nc, probleme, reihenfolge, warten, neu_antasten=neu_antasten)
        if es.get("hinweis"):
            r.setdefault("hinweise", []).append(es["hinweis"])
        r["nachrechnen"] = es.get("nachrechnen") or ""
        r["referenz"] = referenz.text(ref) if ref is not None else ""
        return r
    if not str(b.get("leveling") or "aus").lower().startswith("aus"):
        probleme.append("Laut Anleitung mit Leveling: das stellt vibemill noch nicht ein")
    xo, yo = _versatz(b.get("origin"))
    pfad = "%s/%s/%s" % (hochladen.ZIEL, hochladen.ordnername(m["name"]), datei)
    # Towers were re-measured and the board sits rotated: the rotated copy is started. Probing, path and travel [M16] then apply to the rotated path.
    gd, info_neu = None, None
    k0 = d.get("korrektur") if not b.get("taster_3d") else None
    if gedreht.noetig(k0) and not info.get("dreh"):
        try:
            gd = gedreht.vorbereiten(mid, datei, k0, (xo, yo), pfad.rsplit("/", 1)[0])
            nc, pfad = Path(gd["lokal"]), gd["karte"]
            info_neu = bahn.lesen(nc)
        except (drehen.Fehler, OSError, KeyError) as ex:
            probleme.append("Brett ist um %.3f° verdreht, aber die Datei lässt sich nicht drehen: %s"
                            % (k0["drehung_grad"], ex))
    # Probe point and stock check on the board (= coordinates of the original); the point is rotated afterwards with
    xmin, ymin = info["g1_min"][0], info["g1_min"][1]
    xmax, ymax = info["g1_max"][0], info["g1_max"][1]
    if xmin is None or ymin is None:
        probleme.append("Die Datei hat keine Fräs-/Laserbahn")
        xmin = ymin = xmax = ymax = 0.0
    if b.get("z_probe_versatz"):
        pox, poy = (float(v) for v in b["z_probe_versatz"][:2])
        probe_quelle = "aus der Mappe (vibemill-CAM)"
    else:
        pox, poy = PROBE_STANDARD
        probe_quelle = "Makera-Standard: 5/5 mm neben dem kleinsten Bahnpunkt"
    px, py = xmin + pox, ymin + poy
    st = b.get("stock") or m.get("stock")
    ex, ey = (float(v) for v in (b.get("stock_ecke") or (0.0, 0.0))[:2])    # Workpiece corner from the zero point
    if not st:
        probleme.append("Stock-Maß unbekannt: ob die Antaststelle auf dem Holz liegt, ist nicht prüfbar")
    elif not b.get("z_probe_versatz") and not (ex + RAND_SICHER <= px <= ex + st[0] - RAND_SICHER
                                                and ey + RAND_SICHER <= py <= ey + st[1] - RAND_SICHER):
        # Before the program nothing has been milled yet: any spot on the top surface works for Z0. So move onto the wood
        # (example: a toolpath starting outside the board, where the default would be X 2 / Y 2).
        px = min(max(px, ex + RAND_SICHER), ex + st[0] - RAND_SICHER)
        py = min(max(py, ey + RAND_SICHER), ey + st[1] - RAND_SICHER)
        pox, poy = px - xmin, py - ymin
        probe_quelle = "auf das Werkstück gerückt (≥ %g mm vom Rand)" % RAND_SICHER
    if st and not (ex + RAND_MIN <= px <= ex + st[0] - RAND_MIN and ey + RAND_MIN <= py <= ey + st[1] - RAND_MIN):
        probleme.append("Antaststelle X %.1f / Y %.1f liegt nicht sicher auf dem Werkstück (%g × %g, Rand mindestens %g mm)"
                        % (px, py, st[0], st[1], RAND_MIN))
    if info_neu is not None:                  # the same spot on the board, in the rotated toolpath
        info = info_neu
        px, py = drehen.punkt(px, py, gd["grad"], gd["drehpunkt"])
        xmin, ymin = info["g1_min"][0], info["g1_min"][1]
        xmax, ymax = info["g1_max"][0], info["g1_max"][1]
        pox, poy = px - xmin, py - ymin
    v = carvera.VERBINDUNG
    anker = (v.anker if v else {}) or {}
    a1x, a1y = anker.get("anchor1_x"), anker.get("anchor1_y")
    if a1x is None or a1y is None:
        probleme.append("Anker 1 noch nicht aus der Fräse gelesen (Verbindung?)")
    befehle, hinweise = [], []
    if es.get("hinweis"):
        hinweise.append(es["hinweis"])
    if b.get("taster_3d"):
        # Probe check, item 11: the corner would be probed blind from the buffer (no height check before M480,
        # rapid move sideways), which could damage the 3D probe. Blocked until vibemill monitors it step by step
        # like the tower probing.
        probleme.append("3D-Taster-Ecke beim Start ist gesperrt (noch nicht überwacht): Nullpunkt anders setzen")
    if b.get("taster_3d") and (ex or ey):
        probleme.append("3D-Taster mit stock_ecke (Werkstück nicht am Nullpunkt) kann vibemill noch nicht")
    t3 = taster_3d_plan(b["taster_3d"], st) if b.get("taster_3d") else None
    if t3:                                        # the Z probe point of the Makera kind does not apply then
        probleme = [x for x in probleme if not x.startswith("Antaststelle")] + t3["probleme"]
        hinweise += t3["hinweise"]
    # Height map of the spoilboard: z_bezug "opferplatte" in einrichten.json -> copy <stem>_hoehe.nc,
    # every Z shifted by MDF(x, y) - MDF(probe point) (app/hoehenkarte.py, vibemill/hoehe.py)
    # Board check (it must be part of the job): at start, probe the board first, then the copy
    bc = None
    zb = b.get("z_bezug")
    if b.get("genau") and not (isinstance(zb, dict) and zb.get("art") in ("opferplatte", "oberseite")):
        probleme.append("genau = true: diese Datei startet nur mit Höhenkarte (z_bezug in einrichten.json)")
    if isinstance(zb, dict) and zb.get("art") == "oberseite":
        # For every board or job, first a very precise height map:
        # probe the top surface, the toolpath follows the smooth surface; no spoilboard map needed
        from . import brettcheck
        if t3:
            probleme.append("Höhenkarte zusammen mit der 3D-Taster-Ecke kann vibemill noch nicht")
        else:
            pk, txt, fehler = brettcheck.plan_text(zb, st, (ex, ey))
            probleme += fehler
            if len(pk) < 3:
                probleme.append("Höhenkarte: zu wenig Antastpunkte (%d)" % len(pk))
            if gd:                            # First rotate, then probe the top surface on the rotated toolpath –
                pk = [[round(c, 3) for c in drehen.punkt(x, y, gd["grad"], gd["drehpunkt"])] for x, y in pk]   # Points with
                txt += " (Punkte mitgedreht, Kopie aus der gedrehten Fassung)"
            bc = {"punkte": pk, "text": txt, "karte": None}
    elif isinstance(zb, dict) and zb.get("art") == "opferplatte":
        from . import brettcheck, hoehenkarte
        k = hoehenkarte.gueltig()
        if gd or t3:
            probleme.append("Brett-Check zusammen mit %s kann vibemill noch nicht" % ("Drehkorrektur" if gd else "3D-Taster-Ecke"))
        elif (not k or "mitte_abs" not in k) and not ohne_karte:
            probleme.append("Höhenkarte der Opferplatte fehlt: erst vermessen (Fahren → 📏 Opferplatte vermessen)")
        elif not st or len(st) < 3 or not zb.get("brett_dicke"):
            probleme.append("Brett-Check braucht stock [L, B, T] und z_bezug.brett_dicke in einrichten.json")
        else:
            pk, txt, fehler = brettcheck.plan_text(zb, st, (ex, ey))
            probleme += fehler
            if len(pk) < 3:
                probleme.append("Brett-Check: zu wenig Antastpunkte auf dem Brett (%d)" % len(pk))
            if float(zb.get("ueberstand") or 0) > 1.5:
                probleme.append("Brett-Check: ueberstand %s mm ist mehr als 1,5" % zb.get("ueberstand"))
            if info["g1_min"][2] is not None and info["g1_min"][2] < -(float(zb["brett_dicke"]) + float(zb.get("ueberstand") or 0)) - 0.05:
                probleme.append("Datei fräst bis Z %.2f, tiefer als brett_dicke + ueberstand (%.2f)"
                                % (info["g1_min"][2], float(zb["brett_dicke"]) + float(zb.get("ueberstand") or 0)))
            bc = {"punkte": pk, "text": txt, "karte": (k or {}).get("zeit")}
    korr = d.get("korrektur") if not t3 else None
    if d.get("korrektur") and t3:
        hinweise.append("Türme-Korrektur gilt hier nicht: der 3D-Taster tastet die Ecke selbst an")
    if korr:                                  # Control towers re-measured (app/messen.py)
        xo, yo = xo + korr["dx"], yo + korr["dy"]
    if not info.get("dreh"):                  # [M16] hard lock also at start
        from .. import verfahrweg
        for x in verfahrweg.pruefen(info, (xo, yo), {"X": a1x, "Y": a1y} if a1x is not None and a1y is not None else None):
            probleme.append("Verfahrweg: " + x)
    op = opferplatte.aktuell()                 # None: default, directly on the black bed
    # einrichten.json "unterlage": the file is planned for exactly this underlay.
    # If the 🛏 Unterlage setting differs, it does not start – not even with "trotzdem"
    try:
        soll_u = opferplatte.verlangt(b.get("unterlage"))
    except ValueError as fehler_u:               # not "ex": here this is the workpiece corner (stock_ecke)
        soll_u = None
        probleme.append("einrichten.json: %s" % fehler_u)
    falsch_u = bool(soll_u) and (not opferplatte.dieselbe(soll_u["platte"], op) if soll_u["art"] == "platte" else bool(op))
    if falsch_u and soll_u["art"] == "platte":
        probleme.append("Diese Datei braucht die %s: auflegen, L-Winkel an die Laserlinien, dann Mehr → 🛏 Unterlage → "
                        "🟫 Platte" % soll_u["name"])
    elif falsch_u:
        probleme.append("Diese Datei braucht das schwarze Bett ohne Opferplatte: %s abnehmen, dann Mehr → 🛏 Unterlage "
                        "→ ⬛ Bett" % op["name"])
    # [H16] Workpiece = the plate lying on the bed itself: the limit is the bed, no MDF guard
    selbst = bool(st and len(st) > 2 and not info.get("dreh") and not falsch_u
                  and opferplatte.ist_selbst(st, (ex + xo, ey + yo), op))
    if st and len(st) > 2 and not info.get("dreh") and not falsch_u:    # never into the black bed, with or without a plate
        pr, hw = opferplatte.tiefe_pruefen(info["g1_min"][2], float(st[2]), op, selbst=selbst)
        probleme += ["Bett: " + x for x in pr]
        hinweise += hw
    if selbst:
        hinweise.append("Werkstück ist die %s selbst: Grenze ist das schwarze Bett, keine MDF-Wache" % op["name"])
    # Clamps lying flat act as stops: no move over them lower than 10 mm above the bed
    from . import aufspannen
    ans, ans_pr = aufspannen.anschlaege_lesen(b.get("anschlaege"))
    probleme += ["Anschläge in einrichten.json: " + x for x in ans_pr]
    if ans and st and len(st) > 2:
        probleme += aufspannen.anschlaege_pruefen(info, ans, float(st[2]), {
            int(w.get("t", 0)): float(w.get("d") or 2 * aufspannen.ANSCHLAG_R) / 2 for w in d.get("werkzeuge") or []})
    erstes = next((e["T"] for e in info["ereignisse"] if e["art"] == "wechsel"), None)
    if erstes is None and d.get("werkzeuge"):
        erstes = d["werkzeuge"][0]["t"]
    # Board-check follow-up file: if a layer of this setup exists together with its map, the file takes over Z AND the map – no probe, no measuring, the copy is made from the stored map (the first probing holds until the board is changed; expected
    # ⛔ do not belong at the mill). Points near paths milled since then are dropped (reuse).
    kw, kw_grund, karte_ueb, karte_nein = None, "", None, ""
    if bc and (zb or {}).get("art") == "oberseite" and a1x is not None and a1y is not None:
        from . import brettcheck as _bc
        try:
            kw, kw_grund = _bc.weiterverwenden(mid, m, d, bc["punkte"], (xo, yo), v, zb=zb)
        except Exception as ex:  # noqa: BLE001 - im Zweifel neu messen
            kw, kw_grund = None, "nicht prüfbar (%s)" % ex
        if not gd and not t3 and not neu_messen:
            karte_ueb, karte_nein = _bc.karte_uebernehmbar(kw, kw_grund, bc["punkte"], zb, (px, py))
    # Take over Z0: a follow-up file of the same folder on a board that was never moved starts without M495 if z_null.angebot confirms everything
    z0 = {"stelle": z_null.stelle_name(b), "uebernommen": False, "moeglich": False}
    if a1x is not None and a1y is not None:
        z0["stelle_mcs"] = [round(a1x + xo + px, 3), round(a1y + yo + py, 3)]
        # The 4th axis is handled in app/achse4.py (does not get here). The others remain:
        # - Board check/height map: measures with the probe anyway, the map applies against the freshly probed Z
        #   (unless the map is taken over, karte_ueb);
        # - rotated: the probe point is rotated too, it does not match the stored point without conversion;
        # - 3D probe: also probes X/Y at the corner, not only Z;
        # - first tool unknown: without M6 nobody measures the tool.
        # Laser first is handled separately: M321 = M6T8888, measured like a milling bit,
        # G92.5 only the fixed laser offset; G54 Z stays (see top of z_null.py).
        nicht = ("Brett-Check/Höhenkarte" if bc and not karte_ueb else "gedreht" if gd else "3D-Taster" if t3 else
                 "erstes Werkzeug unbekannt" if erstes is None else "")
        z0["moeglich"] = not nicht
        if not nicht:
            try:
                w, grund = z_null.angebot(mid, d, z0["stelle_mcs"], v)
            except Exception as ex:  # noqa: BLE001 - im Zweifel nicht übernehmen
                w, grund = None, "nicht prüfbar (%s)" % ex
            if w and (neu_antasten or (w.get("warnung") and not z0_trotz)):
                z0["abgewaehlt"] = w                 # Fault/other point: only on the user's explicit yes
            elif w:
                z0.update(uebernommen=True, von=w)
                if karte_ueb and not w.get("warnung"):   # Board-check follow-up file: take the map along
                    bc["uebernehmen"] = karte_ueb
                    bc["text"] = _bc.uebernehmen_text(karte_ueb)
            elif grund:
                z0["nein"] = str(grund)
                if isinstance(grund, z_null.Warten):
                    z0["warten"] = str(grund)
        lg = z_null.lage(mid, d.get("aufspannung"))
        # Different reference: if the file is computed for a surface that was milled only after the first
        # probing, the Z of the layer would be off by exactly the removed amount (e.g. 3.9 mm too deep). Then there is
        # no takeover, not even with "trotzdem":
        # - einrichten.json says so (z0_flaeche: {"von", "z"}), and <von> ran after the first probing;
        # - z0_flaeche is set, but the layer lies at a different point;
        # - without z0_flaeche: different probe point than the layer, and it has been milled there since.
        fl = b.get("z0_flaeche")
        anders = ""
        if lg and fl and not nicht:
            z0["flaeche"] = f_ = _flaeche_pruefen(m, mid, d, lg, (xo + px, yo + py), fl)
            wo = z0.get("stelle") or "X %.1f / Y %.1f" % (px, py)
            if f_["seit"]:
                anders = ("diese Datei rechnet auf die Fläche, die %s an %s %s gefräst hat (z0_flaeche), nicht auf "
                          "die erste Antastung" % (f_["von"], wo, "auf Z %.2f" % f_["z"] if f_["z"] is not None else ""))
                if not f_["ok"]:
                    anders += "; z0_flaeche passt nicht zum G-Code: " + f_["grund"]
            elif (z0.get("von") or z0.get("abgewaehlt") or {}).get("andere_stelle"):
                anders = "diese Datei rechnet auf die Fläche an %s (z0_flaeche), die erste Antastung lag woanders" % wo
        elif lg and not nicht and (z0.get("von") or z0.get("abgewaehlt") or {}).get("andere_stelle"):
            ab = _abtrag_an(m, mid, d, lg, (xo + px, yo + py))
            if ab:
                anders = ("an der Antaststelle (%s) wurde seit der ersten Antastung bis %.2f mm tief gefräst (%s): die "
                          "Datei rechnet dort auf eine andere Fläche als die erste Antastung"
                          % (z0.get("stelle") or "X %.1f / Y %.1f" % (px, py), ab[0], ab[1]))
        if anders:
            z0.update(uebernommen=False, nein=anders, bezug_anders=True)
            z0.pop("von", None)
            z0.pop("abgewaehlt", None)
            z0.pop("warten", None)
        # Basic rule: as long as a board stays in place, the first probing holds, unless the user presses a button
        # called re-probe. If a layer of this setup exists, vibemill never re-probes by itself – not
        # even if the sheet demands a board check. If takeover does not work silently, the user decides.
        if lg and (not nicht or nicht == "Brett-Check/Höhenkarte"):
            z0["lage"], z0["regel"] = lg, True
            if not z0["uebernommen"] and not neu_antasten and z0.get("warten") and not nicht:
                # A status that is not freshly "Ready" says nothing about the board. No ⛔ and nothing to decide: the app waits,
                # fetches the start plan again as soon as the mill reports "Ready", and then shows "♻️ Z übernommen" as usual.
                # Starting is not possible meanwhile (starten() blocks on "warten").
                warten = ("⏳ warte auf die Fräse: %s. Das Z der ersten Antastung (%s%s) wird übernommen, sobald sie "
                          "frisch „Bereit“ meldet" % (z0["warten"], lg["datei"] or "?",
                                                     ", " + lg["stelle"] if lg.get("stelle") else ""))
            elif not z0["uebernommen"] and not neu_antasten and z0.get("bezug_anders") and \
                    (z0.get("flaeche") or {}).get("seit") and (z0.get("flaeche") or {}).get("ok"):
                # The file is computed for the surface planned by <von> (z0_flaeche), and the G-code confirms it. This is the planned path, not a ⛔: a quiet line, and
                # starting happens only after "📍 Neu antasten" (the app locks the button, starten() blocks without neu_antasten).
                f_ = z0["flaeche"]
                z0["antasten_noetig"] = ("📍 Geplant: diese Datei tastet die von %s geplante Fläche%s an%s. Tippe "
                                         "„📍 Neu antasten“" % (Path(f_["von"]).stem.replace("_", " "),
                                                               " (Z %s)" % ("%.2f" % f_["z"]).replace(".", ",")
                                                               if f_.get("z") is not None else "",
                                                               " " + z0["stelle"] if z0.get("stelle") else ""))
            elif not z0["uebernommen"] and not neu_antasten:
                warum = (("diese Datei verlangt einen Brett-Check, und die Karte lässt sich nicht ohne Messen übernehmen: "
                          + karte_nein) if nicht == "Brett-Check/Höhenkarte" and karte_nein else
                         "diese Datei verlangt einen Brett-Check (ohne Messen übernehmen kann vibemill ihn noch nicht)"
                         if nicht else (z0.get("abgewaehlt") or {}).get("warnung") or z0.get("nein") or "?")
                z0["entscheiden"] = warum
                probleme.append("Es gilt die erste Antastung dieses Bretts (%s%s): %s. Neu antasten nur mit "
                                "„📍 Neu antasten“" % (lg["datei"] or "?", ", " + lg["stelle"] if lg.get("stelle") else "",
                                                     warum))
            elif neu_antasten and not z0["uebernommen"] and (z0.get("flaeche") or {}).get("seit"):
                # The file is computed for a surface planned since then (z0_flaeche): probing there is right if the
                # G-code confirms that the spot lies exactly at z and the probe ball hits no higher wood anywhere
                f_ = z0["flaeche"]
                if f_["ok"]:
                    hinweise.append("📍 tastet die Fläche an, die %s dort auf Z %.2f geplant hat (am G-Code geprüft: "
                                    "eben, Tastkugel frei). Danach übernehmen die Folgedateien dieses Z"
                                    % (f_["von"], f_["z"]))
                else:
                    probleme.append("📍 Neu antasten geht hier nicht: z0_flaeche passt nicht zum G-Code (%s)" % f_["grund"])
            elif neu_antasten and not z0["uebernommen"]:
                # The removed material must of course be subtracted. A new Z0 at a point
                # milled since the first probing would be off by exactly that amount. Until the comparison with the
                # height map and the target removal exists: do not re-probe there.
                ab = _abtrag_an(m, mid, d, lg, (xo + px, yo + py))
                if ab:
                    z0["abtrag"] = {"mm": round(ab[0], 2), "datei": ab[1]}
                    probleme.append("📍 Neu antasten geht hier noch nicht: an der Antaststelle (%s) wurde seit der ersten "
                                    "Antastung bis %.2f mm tief gefräst (%s). Ein neues Z0 dort zöge das nicht ab. Brett "
                                    "nicht bewegt: Z übernehmen; sonst Claude fragen" % (
                                        z0.get("stelle") or "X %.1f / Y %.1f" % (px, py), ab[0], ab[1]))
        # FORGOTTEN: the mill had remembered tool 0 [M13]. M493.2 T-1 clears the remembered number (firmware ATCHandler: active_tool = T, TLO stays), so M495/M6 asks every time. Probing must never start without asking whether the probe is inserted.
        # M220 S100: a halt in the middle of M480 would otherwise leave 10 % speed set
        befehle = (["G10L2P0X%.3fY%.3f" % (a1x + xo, a1y + yo), VERGESSEN, "M220 S100"]
                   + ([] if z0["uebernommen"] else t3["befehle"] if t3
                      else ["buffer M495 X%.3fY%.3fO%.3fF%.3f" % (xmin, ymin, pox, poy)])
                   + ["play " + pfad])
    # [H16] At most 2 mm into the spoilboard, seen via the height map from the probe point:
    # where the MDF is higher than there, the same cut goes deeper. Files with board check follow the surface, so for them
    # the file's value applies (tiefe_pruefen above). mdf goes to the run: after probing it checks again with the real
    # board thickness (lauf._mdf_wache).
    mdf = None
    if (op and st and len(st) > 2 and not falsch_u and not bc and not t3 and not selbst and a1x is not None
            and a1y is not None):
        from . import hoehenkarte
        k_ = hoehenkarte.gueltig(op)
        s_mcs = (z_null._lesen() or {}).get("stelle_mcs") if z0["uebernommen"] else z0.get("stelle_mcs")
        if k_ and k_.get("mitte_abs") is not None and s_mcs:
            stelle = [round(float(s_mcs[0]) - a1x, 3), round(float(s_mcs[1]) - a1y, 3)]
            try:
                sig = (str(nc), d.get("sha256") or "", Path(nc).stat().st_mtime_ns, Path(nc).stat().st_size)
            except OSError:
                sig = (str(nc), d.get("sha256") or "", None, None)
            r_ = hoehenkarte.mdf_tiefe_gemerkt(sig, info, float(st[2]), (xo, yo), stelle, k_)
            if r_:
                if r_["tiefe"] > opferplatte.MDF_MAX_MM + 1e-6 and not any(x.startswith("Bett: ") for x in probleme):
                    probleme.append(opferplatte.mdf_text(r_["tiefe"], r_["wo"]))
                elif r_["tiefe"] > 0.02:
                    hinweise.append("Mit der Höhenkarte bis %s mm in die Opferplatte" % ("%.2f" % r_["tiefe"]).replace(".", ","))
                mdf = dict(r_, mitte_abs=float(k_["mitte_abs"]), stelle=stelle, dicke=float(st[2]), karte=k_.get("zeit"))
    text = [
        "Nullpunkt: 4. Achse, %s" % (b.get("origin") or "laut Anleitung") if info.get("dreh") else   # Relief
        "Nullpunkt: Anker 1 + Versatz X %g / Y %g (%s)" % (
            xo, yo, "ohne L-Winkel" if str(b.get("winkel") or "").strip().lower().startswith("ab") else "Brettecke im L-Winkel"),
        z_null.text(z0["von"]) if z0["uebernommen"] else
        "Z antasten bei X %.1f / Y %.1f (%s). Z0 = Oberseite des Werkstücks dort – stimmt das mit der Anleitung?%s" % (
            px, py, probe_quelle, " (Z0 nicht übernommen: %s)" % z0["nein"] if z0.get("nein") else ""),
        "Leveling: aus",
        "Unterlage: keine, das Werkstück hängt im Futter der 4. Achse" if info.get("dreh") else
        "Unterlage: %s (%s mm)" % (op["name"], str(op["dicke_mm"]).replace(".", ",")) if op
        else "Unterlage: schwarzes Bett, keine Opferplatte",
        "Datei: %s" % pfad,
        # The Carvera always wants the probe first (M495 with Z probing requires tool 0)
        "Zuerst fragt die Fräse IMMER nach der Probe (Werkzeug 0), auch wenn sie schon steckt; nach dem Antasten %s"
        % ("das Lasermodul (Werkzeug 8888)" if erstes == bahn.LASER_T else "T%d" % int(erstes) if erstes is not None
           else "das erste Werkzeug"),
    ]
    if z0["uebernommen"]:
        text[-1] = ("Keine Probe: die Fräse fragt gleich nach dem Lasermodul (Werkzeug 8888) und misst es ein"
                    if erstes == bahn.LASER_T else "Keine Probe: die Fräse fragt gleich nach T%d und misst ihn ein" % int(erstes))
    if korr:
        text.insert(1, "Korrigiert um X %+.3f / Y %+.3f mm (Türme nachgemessen %s)" % (korr["dx"], korr["dy"], korr.get("zeit", "")))
    if bc and ohne_karte and (zb or {}).get("art") == "opferplatte":
        # Board already glued on, spoilboard not yet measured – only on the user's hint
        # Text follows what really happens: without free MDF points next to the board there is NO gap check
        from . import brettcheck as _bc, hoehenkarte as _hk
        n_mdf = len(_bc.mdf_punkte({"punkte": [[x, y, 0.0] for x, y in _hk.messpunkte()]}, st, (ex, ey), (xo, yo)))
        if n_mdf:
            bc["text"] = ("⚠️ Ohne Höhenkarte: Opferplatte als eben angenommen. Probe (fragt), Brett an %d "
                          "Punkten + %d MDF-Punkte daneben antasten, Spalt ≤ 0,8 mm gegen die Ebene, nie tiefer als Ebene − "
                          "%s mm, Bahn folgt der Brettoberseite, Kopie hochladen"
                          % (len(bc["punkte"]), n_mdf, str(zb.get("ueberstand") or 0).replace(".", ",")))
        else:
            bc["text"] = ("⚠️ Ohne Höhenkarte, KEINE Spaltprüfung (neben dem Brett ist kein MDF frei): Probe (fragt), nur "
                          "Brett an %d Punkten antasten, Bahn folgt der Brettoberseite, Durchschnitt %s mm unter der "
                          "Brettunterseite. Vorher selbst prüfen, dass das Brett überall satt aufliegt"
                          % (len(bc["punkte"]), str(zb.get("ueberstand") or 0).replace(".", ",")))
            hinweise.append("Ohne Höhenkarte und ohne MDF neben dem Brett: ein Spalt unter dem Brett wird NICHT erkannt")
    if bc and not bc.get("uebernehmen") and (zb or {}).get("art") == "oberseite" and a1x is not None and a1y is not None:
        # Reuse the last map of the same folder if the board stayed in place (with probe and
        # counter-check; without both if Z is also taken over: bc["uebernehmen"] above)
        w, grund = kw, kw_grund
        if w and neu_messen:
            bc["wieder_abgewaehlt"] = {"alter_min": w["alter_min"], "datei": w["datei"]}
        elif w:
            bc["wieder"] = w
            bc["text"] = _bc.wieder_text(w)
        elif grund:
            bc["wieder_nein"] = grund
            bc["text"] += " (alte Karte nicht übernommen: %s)" % grund
    if bc:
        text.insert(2, bc["text"])
    if gd:
        text.insert(2, "Gedreht um %+.3f° um X %.1f / Y %.1f (Schwerpunkt der Türme): startet die Kopie %s"
                    % (gd["grad"], gd["drehpunkt"][0], gd["drehpunkt"][1], gd["name"]))
    if t3:
        text = [text[0].replace("Anker 1 + Versatz", "vorläufig Anker 1 + Versatz")] + t3["text"] + text[2:5]
    return {"mappe": mid, "datei": datei, "pfad_karte": pfad, "befehle": befehle, "text": text, "probleme": probleme,
            "nachrechnen": es.get("nachrechnen") or "",      # 🧮 anbieten (eigene_sperre)
            "referenz": referenz.text(ref) if ref is not None else "",   # Knopf Referenzfahrt (app/referenz.py)
            "hinweise": hinweise, "taster_3d": bool(t3), "korrektur": korr,
            "gedreht": {k: gd[k] for k in ("name", "karte", "grad", "drehpunkt", "kb", "md5", "abweichung_mm")} if gd else None,
            "brettcheck": bc, "z_bezug": zb if bc else None, "stock": st, "stock_ecke": [ex, ey],
            "ohne_karte": bool(ohne_karte and bc and (zb or {}).get("art") == "opferplatte"),
            "antasten": [round(px, 2), round(py, 2)], "bahn": [xmin, ymin, xmax, ymax], "versatz": [xo, yo],
            "sha256": d.get("sha256", ""), "nc": str(nc), "aufspannung": d.get("aufspannung") or "-", "z0": z0,
            "reihenfolge": reihenfolge, "warten": warten,
            "unterlage": {"platte": op["name"], "dicke_mm": op["dicke_mm"]} if op else None, "mdf": mdf,
            # if the file cuts into the plate itself, its height map no longer applies after the start (starten)
            "platte_selbst": bool(selbst), "platte_schneidet": bool(selbst and (info.get("g1_min") or [0, 0, 0])[2] < -0.01)}


def starten(mid, datei, ohne_karte=False, neu_messen=False, neu_antasten=False, z0_uebernehmen=False,
            reihenfolge_ok=None, offen=None, z0_trotz=False):
    """Starts the job over the persistent connection. Only on the user's tap in the app (after the dialog).
    z0_uebernehmen: the dialog showed "♻️ Z … übernommen". Only then vibemill starts without probing; if that is no longer
    certain, it does not start (never silently differently from what was shown). If a layer of this board exists, probing happens only with
    neu_antasten ("📍 Neu antasten"). reihenfolge_ok: the keys of the
    order warnings the user confirmed in the dialog (mappen.reihenfolge); if one is missing, no start."""
    v = carvera.VERBINDUNG
    if v is None or not v.frisch(3.0):
        raise RuntimeError("vibemill ist nicht mit der Fräse verbunden")
    from . import brettcheck, fahren, hoehenkarte, messen
    if messen.laeuft() or hoehenkarte.laeuft() or brettcheck.laeuft() or fahren._heim["laeuft"]:
        raise RuntimeError("Es läuft gerade ein Antasten, ein Brett-Check oder Home: erst abwarten")
    s = v.status or {}
    if s.get("zustand_roh") != "Idle" or s.get("auftrag_laeuft"):
        raise RuntimeError("Die Fräse meldet „%s“%s; gestartet wird nur bei „Bereit“ ohne laufenden Auftrag"
                           % (s.get("zustand") or "?", " (Auftrag läuft)" if s.get("auftrag_laeuft") else ""))
    p = startplan(mid, datei, ohne_karte, neu_messen, neu_antasten or not z0_uebernehmen, offen, z0_trotz)
    if p["probleme"]:
        raise RuntimeError("Nicht gestartet: " + "; ".join(p["probleme"]))
    if p.get("warten"):
        raise RuntimeError("Noch nicht gestartet, %s. Gleich nochmal" % p["warten"].lstrip("⏳ "))
    lg = p["z0"].get("lage")
    if p["z0"].get("regel") and not z0_uebernehmen and not neu_antasten:
        raise RuntimeError("Nicht gestartet: es gilt die erste Antastung dieses Bretts (%s). Neu antasten nur mit "
                           "„📍 Neu antasten“" % ((lg or {}).get("datei") or "?"))
    warn = [k for w in p["reihenfolge"] for k in w["schluessel"]]
    if set(warn) - set(reihenfolge_ok or []):
        raise RuntimeError("Nicht gestartet, erst die Warnung bestätigen: " + "; ".join(w["text"] for w in p["reihenfolge"]))
    if z0_uebernehmen and not p["z0"]["uebernommen"]:
        raise RuntimeError("Nicht gestartet: Z0 lässt sich nicht mehr übernehmen (%s). Startplan neu ansehen"
                           % (p["z0"].get("nein") or "geht bei dieser Datei nicht"))
    carvera.frei()                            # Broker: nobody else at the mill (measuring, uploading, home …)
    mappen.reihenfolge_bestaetigen(mid, warn)  # confirmed: do not ask again for this folder
    if p.get("brettcheck"):                   # erst Brett antasten, dann Kopie hochladen und starten (Hintergrund)
        from . import brettcheck, hoehenkarte, messen
        if messen.laeuft() or hoehenkarte.laeuft():
            raise RuntimeError("Es läuft gerade ein Antasten")
        return {"ok": True, "brettcheck": brettcheck.starten(mid, datei, p), "plan": p}
    # Is exactly this file on the card? (MD5 over the connection, as with uploading; rotated: the copy)
    daten = Path(p["nc"]).read_bytes()
    soll = hashlib.md5(daten).hexdigest()
    marke = carvera.belegen("start", "Start %s (MD5 prüfen)" % datei)       # Broker; busy -> "belegt durch …"
    try:
        f = v.leihen(marke=marke)
        if f is None:
            raise RuntimeError("Die Verbindung ist gerade beschäftigt, gleich nochmal")
        try:
            ist = f.md5_auf_karte(p["pfad_karte"])
        finally:
            f.schliessen()
    finally:
        carvera.freigeben(marke)
    if ist != soll and p.get("gedreht"):
        z = gedreht.hochladen_starten(mid) or {}
        stand = (z.get("dateien") or {}).get(datei) or "startet"
        raise RuntimeError("Die gedrehte Kopie %s (%d KB) ist noch nicht auf der Karte. vibemill lädt sie hoch (%s); "
                           "danach nochmal starten." % (p["gedreht"]["name"], p["gedreht"]["kb"], stand))
    if ist != soll:
        halb = hochladen.offen(p["pfad_karte"])              # aborted upload: stub on the card
        raise RuntimeError("Auf der Karte liegt %s nicht in dieser Fassung (%s). Erst „Auf die Fräse laden“."
                           % (p["pfad_karte"], ("nur halb: Upload von %s abgebrochen" % str(halb.get("seit", "?"))[:16])
                                               if halb else "fehlt" if not ist else "andere MD5"))
    # Z0 of this run for the following files of the same setup (kept until "board changed")
    lauf.bereitlegen(mid, datei, z0=z_null.lauf_info(p, daten), aufspannung=p.get("aufspannung"), mdf=p.get("mdf"))
    # Zero point, then the buffer commands (the mill runs them one after another after "play", before the first line)
    for b in p["befehle"][:-1]:
        v.befehl(b + "\n")
        time.sleep(0.3)
    time.sleep(0.2)
    v.befehl(hochladen._befehl("play", p["pfad_karte"], "\n"))
    lauf.starten(0.0)                         # Clock armed: runs with the first program line (persistent connection)
    if p.get("platte_schneidet"):             # [H16] the plate itself is milled: its height map no longer applies
        try:
            from . import hoehenkarte
            hoehenkarte.bearbeitet(opferplatte.aktuell(), datei)
        except Exception as ex_hk:  # noqa: BLE001 - der Start ist schon raus, das darf ihn nicht melden lassen
            lauf._melden("Höhenkarte nicht als ungültig gemerkt: %s" % ex_hk, "warnung")
    return {"ok": True, "plan": p}


BEFEHLE = {
    "pause": ("text", "suspend", ("Run",)),
    "weiter": ("text", "resume", ("Pause", "Suspend")),       # also after M600 (dust extraction stop in the file)
    "halten": ("zeichen", b"!", ("Run",)),
    "freigeben": ("zeichen", b"~", ("Hold",)),
    "stopp": ("text", "abort", None),
    "nothalt": ("zeichen", b"\x18", None),
    "wechsel_ok": ("text", "M490.2", ("Tool",)),
    "entsperren": ("text", "$X", ("Alarm",)),
}


LAUFENDE_ZUSTAENDE = ("Run", "Hold", "Pause", "Tool", "Wait", "Suspend")


def abbrechen():
    """"Abort job": aborts the program in the mill (abort, also during pause, hold or tool change), stops a running tower probing and
    ends the run in vibemill. Without a connection (Makera app at the device) only the run in vibemill."""
    from . import brettcheck, hoehenkarte, lauf, messen
    v = carvera.VERBINDUNG
    in_fraese = False
    if brettcheck.laeuft():
        brettcheck.stoppen()
        in_fraese = True
    if messen.laeuft():
        messen.stoppen()
        in_fraese = True
    if hoehenkarte.laeuft():
        hoehenkarte.stoppen()
        in_fraese = True
    from . import fahren
    if fahren._heim["laeuft"] and v is not None and v.zustand == "verbunden":
        v.zeichen(b"\x18")                     # Referenzfahrt: sofort halten
        in_fraese = True
    if v is not None and v.zustand == "verbunden":
        s = v.status or {}
        if s.get("auftrag_laeuft") or s.get("zustand_roh") in LAUFENDE_ZUSTAENDE:
            v.befehl("abort\n")
            in_fraese = True
            if s.get("zustand_roh") in ("Tool", "Wait"):
                # "abort" does not end the tool-change wait state (the mill stayed in "tool change", uploads waited). The immediate halt 0x18 ends it without motion; afterwards use 🔓 Unlock
                time.sleep(0.3)
                v.zeichen(b"\x18")
    lauf.beenden()
    if in_fraese:
        # After an "abort" in the middle of a cut, the mill was off by more than 3 mm in Z and the next start drove into the limit switch. Nothing starts until the next homing run (app/referenz.py)
        from . import referenz
        referenz.merken("dem Abbruch")
    return {"ok": True, "fraese": in_fraese, "referenz": in_fraese,
            "text": "In der Fräse abgebrochen, Lauf beendet. Vor dem nächsten Start: Referenzfahrt" if in_fraese
            else "Lauf beendet (in der Fräse lief nichts)"}


def befehl(art):
    """Pause, resume, hold, stop, emergency halt, confirm tool change, unlock - each only in the matching state (emergency halt and stop always)."""
    v = carvera.VERBINDUNG
    if v is None or v.zustand != "verbunden":
        raise RuntimeError("vibemill ist nicht mit der Fräse verbunden")
    if art not in BEFEHLE:
        raise ValueError("unbekannter Befehl %s" % art)
    weg, was, erlaubt = BEFEHLE[art]
    roh = (v.status or {}).get("zustand_roh")
    if erlaubt and roh not in erlaubt:
        raise RuntimeError("Die Fräse meldet „%s“ – „%s“ geht nur bei %s" % ((v.status or {}).get("zustand") or "?", art,
                                                                            " oder ".join(carvera.ZUSTAENDE.get(z, z) for z in erlaubt)))
    m = carvera.motor_sperre(v) if art == "entsperren" and roh == "Alarm" else None
    if m:                                      # [M23] Motor alarm: $X does not clear it, only power off/on
        raise RuntimeError(carvera.motor_sperre_text(m))
    if art == "entsperren" and ((v.status or {}).get("halt_grund") or 0) > 20:
        raise RuntimeError("Dieser Alarm braucht ein Rücksetzen oder Aus/An, kein Entsperren (%s)" % (v.status or {}).get("halt_grund_text"))
    if weg == "zeichen":
        v.zeichen(was)
    else:
        v.befehl(was + "\n")
    if art == "entsperren":                    # nach einem Halt mitten in M480: Geschwindigkeit 100 %, absolut
        time.sleep(0.5)
        v.befehl("M220 S100\n")
        v.befehl("G90\n")
        # If the probe or the 3D touch probe is mounted, first move straight up to the safe height (after a halt the ball could still be standing over the workpiece). Only Z upward.
        w = (v.status or {}).get("werkzeug")
        cz = (v.anker or {}).get("clearance_z")
        if w is not None and round(w) in (0, 9999) and cz is not None:
            v.befehl("G53G0Z%.3f\n" % float(cz))
    return {"ok": True, "befehl": art}

"""Manual jogging: typing X/Y/Z and homing (Home) from the app.

Only on a button press in the app, only over the persistent connection, never during a job or probing.
Safety rules:
- X/Y only if the cutter is above the workpiece (work Z >= 0). If it is buried, any sideways move breaks it; raise Z first.
- Targets are clipped to the travel range (vibemill/verfahrweg.py: the mill's soft limits with 0.5 mm margin; Z up to 1 mm below the limit switch). Z downward at most 10 mm per tap; Z always slow (F300).
- Home: clear the alarm (not with the emergency stop engaged), move the cutter slowly vertically to 3 mm above the workpiece, Z to the mill's safe height (clearance_z), only then $H. X/Y move only once Z is up.
  If the position is known, Home does not search for the switches but parks 1.5 mm in front of them with G53 (_modus). $H only after power cycle, restart, abort, fault or on "homing".
  After a motor alarm neither unlock nor Home: only a power cycle helps (carvera.motor_sperre).
- Probe laser: the laser dot of the Wired Probe, not the laser module. Firmware ATCHandler.cpp (Air): M494.0 on, M494.2 off; it switches off by itself after ~300 s and immediately if a tool other than 0 is active. On only when Ready, with no job or probing, when the mill reports tool 0 and no change is pending (werkzeug_ziel 0): i.e. after change + measuring.
  After a socket change the mill may still report T1. With {"drin": true} (the user confirms the probe is inserted) vibemill sends "M493.2 T0" and switches on only when the mill reports tool 0. Firmware ATCHandler.cpp (master): M493.2 sets only active_tool (and the EEPROM), no movement, the TLO stays; target_tool (werkzeug_ziel) stays the old one. The laser depends only on active_tool. All vibemill sequences send VERGESSEN (M493.2 T-1) before a change and probing.
- 4th axis: type A in degrees, move A to 0°/90°, "📐 A = 0 here" (G10 L20 P0 A0) after aligning with a spirit level. Only with the rotary axis enabled (status C: bit 0), only when Ready, and Z always fully up first.
"""
import threading
import time

from .. import verfahrweg
from . import carvera, messen

XY_F = 1500                    # mm/min beim Tippen in X/Y
Z_F = 300                      # mm/min in Z (also when lifting before Home)
XY_MAX = 50.0                  # largest step per tap
Z_AUF_MAX = 50.0
Z_AB_MAX = 10.0
Z_OBEN = -1.0                  # Machine Z: do not go higher, or the limit switch trips
FREI_UEBER = 3.0               # Home: first slowly lift the cutter this far above workpiece Z 0
NOTAUS = 13                    # Hold reason "emergency stop triggered": release the button first
PROBE_LASER_S = 300            # how long the firmware keeps the probe laser on
PROBE_T0_S = 4.0               # "Probe is inserted": wait this long for tool 0 in the status (after M493.2 T0)
PROBE_FEHLT = "erst Probe einsetzen (Wechsel T0)"
TASTER_3D = 9999
PROBE_AB = 2.0                 # with probe, 3D probe or unknown tool: maximum Z travel downward per tap
PROBE_XY_F = 600               # with probe: X/Y probing move at this speed
# 4th axis. The user wants a button to confirm that A has been homed to 0, because the workpiece was leveled with a spirit level. A rotates only with Z fully up (the mill's clearance_z, first straight up with A_Z_F); G0 without F (G0 F is modal); the firmware moves A at most 1800 °/min.
A_MAX = 360.0                  # largest step / largest target in degrees
A_Z_F = 600                    # mm/min: straight up to the safe height before A rotates
ACHSE4_STAND = None            # Datei mit dem letzten „A = 0“ (gesetzt beim ersten Gebrauch: mappen.APP_DATEN)

_lock = threading.Lock()
_heim = {"laeuft": False, "schritt": "", "fehler": "", "seit": 0.0}
_laser = {"an": False, "seit": 0.0, "drin_ziel": None}    # drin_ziel: the werkzeug_ziel when the user confirmed "probe inserted"
SCHRITTE = {"entsperren": "🔓 entsperren", "raus": "⤒ Fräser raus", "oben": "⤒ Z oben", "home": "🏠 Referenzfahrt",
            "fertig": "✅ zu Hause", "fehler": "⚠️ abgebrochen", "parken": "⇗ parken", "geparkt": "✓ geparkt"}


def zustand():
    with _lock:
        z = dict(_heim)
        la = dict(_laser)
    z["text"] = SCHRITTE.get(z["schritt"], "")
    v = carvera.VERBINDUNG
    s = (v.status if v is not None else None) or {}
    rest = PROBE_LASER_S - (time.time() - la["seit"])
    an = la["an"] and rest > 0 and _ist_probe(s)
    grund = _laser_grund(v, s)
    # asks: only the guided tool is in the way; {"an": true, "drin": true} helps (vibeFab asks "Probe inserted?")
    z["probe_laser"] = {"an": an, "rest_s": int(rest) if an else 0, "grund": grund, "fragt": grund == PROBE_FEHLT}
    z["a_null"] = a_stand()                                  # last "A = 0 here"
    # what Home would do now, and whether a confirmation is asked before a search ($H) (motor alarm since the last one)
    m = carvera.motor_sperre(v) if s.get("zustand_roh") == "Alarm" else None
    z["nur_strom"] = carvera.motor_sperre_text(m) if m else ""
    try:
        z["parken"] = bool(v is not None and s and _modus(v, s) == "parken")
    except Exception:  # noqa: BLE001 - der Stand darf nie scheitern
        z["parken"] = False
    z["vorsicht"] = carvera.motor_vorsicht(v)
    return z


def _ist_probe(s):
    w, ziel = s.get("werkzeug"), s.get("werkzeug_ziel")
    if w is None or round(w) != 0:
        _laser["drin_ziel"] = None                          # different tool: the confirmation no longer applies
        return False
    # M493.2 T0 after the user's "probe inserted" leaves werkzeug_ziel unchanged (firmware): this target then counts as 0
    return ziel is None or round(ziel) == 0 or (_laser["drin_ziel"] is not None and round(ziel) == _laser["drin_ziel"])


def _laser_grund(v, s):
    """Why the probe laser cannot be switched on right now ("" = it can)."""
    if v is None or v.zustand != "verbunden" or not v.frisch(3.0):
        return "nicht verbunden"
    from . import brettcheck, hoehenkarte
    if s.get("auftrag_laeuft") or messen.laeuft() or _heim["laeuft"] or hoehenkarte.laeuft() or brettcheck.laeuft():
        return "Job, Antasten oder Home läuft"
    if s.get("zustand_roh") != "Idle":
        return "nur bei Bereit"
    if not _ist_probe(s):
        return PROBE_FEHLT
    return ""


def _probe_melden(v, s):
    """The user confirmed the probe is inserted: send M493.2 T0 and wait until the mill reports tool 0."""
    ziel = s.get("werkzeug_ziel")
    t0 = time.time()
    v.befehl("M493.2 T0\n")
    while time.time() - t0 < PROBE_T0_S:
        s = v.status or {}
        w = s.get("werkzeug")
        if getattr(v, "stand", t0 + 1) > t0 and w is not None and round(w) == 0:
            _laser["drin_ziel"] = None if ziel is None else round(ziel)
            return s
        time.sleep(0.1)
    raise RuntimeError("Probe-Laser: die Fräse meldet nach M493.2 T0 kein Werkzeug 0 – Laser bleibt aus")


def probe_laser(an, drin=False):
    """Wired Probe laser dot on (M494.0) or off (M494.2). drin: the user confirms the probe is in the spindle; if only the guided tool is in the way, vibemill first tells the mill tool 0 (M493.2 T0)."""
    v = _verbindung()
    s = v.status or {}
    if an:
        grund = _laser_grund(v, s)
        if grund == PROBE_FEHLT and drin:
            s = _probe_melden(v, s)
            grund = _laser_grund(v, s)
        if grund:
            raise RuntimeError("Probe-Laser: " + grund)
        v.befehl("M494.0\n")
    else:
        if s.get("auftrag_laeuft"):
            raise RuntimeError("Ein Job läuft")
        v.befehl("M494.2\n")
    with _lock:
        _laser.update(an=bool(an), seit=time.time())
    return {"ok": True, "an": bool(an)}


def _verbindung():
    v = carvera.VERBINDUNG
    if v is None or v.zustand != "verbunden":
        raise RuntimeError("vibemill ist nicht mit der Fräse verbunden")
    if not v.frisch(3.0):
        carvera.frei()                           # busy (uploading …): report that, not "no status"
        raise RuntimeError("Kein frischer Stand von der Fräse")
    return v


def _frei(v):
    carvera.frei()                                # Broker: nobody else is at the mill
    s = v.status or {}
    if s.get("auftrag_laeuft"):
        raise RuntimeError("Ein Job läuft")
    if messen.laeuft():
        raise RuntimeError("Antasten läuft")
    from . import brettcheck, hoehenkarte
    if hoehenkarte.laeuft() or brettcheck.laeuft():
        raise RuntimeError("Höhenkarte oder Brett-Check läuft")
    if _heim["laeuft"]:
        raise RuntimeError("Referenzfahrt läuft")
    return s


def _kuerzen(weg, ist, unten, oben):
    """Shorten the move so that current + move stays within [lower, upper]."""
    return max(unten - ist, min(oben - ist, weg))


def tippen(achse, weg):
    """A relative step in X, Y or Z (mm, signed) or A (degrees). Returns the distance actually moved."""
    achse = str(achse).upper()
    if achse == "A":
        return a_drehen(weg)
    if achse not in ("X", "Y", "Z"):
        raise ValueError("Achse X, Y, Z oder A")
    weg = float(weg)
    grenze = XY_MAX if achse != "Z" else (Z_AUF_MAX if weg > 0 else Z_AB_MAX)
    if not 0.01 <= abs(weg) <= grenze:
        raise ValueError("Schritt %s: 0,01 bis %g mm" % (achse, grenze))
    v = _verbindung()
    s = _frei(v)
    if s.get("zustand_roh") != "Idle":
        raise RuntimeError("Die Fräse meldet „%s“ – Fahren geht nur bei Bereit" % (s.get("zustand") or "?"))
    if achse in ("X", "Y"):
        wz = s.get("werkstueck_z")
        if wz is not None and wz < 0:
            raise RuntimeError("Fräser steckt im Werkstück (Z %.2f) – erst Z hoch" % wz)
        m = s.get("maschine_x" if achse == "X" else "maschine_y")
        if m is None:
            raise RuntimeError("Lage der Fräse unbekannt")
        weg = _kuerzen(weg, m, verfahrweg.MPOS_MIN[achse] + verfahrweg.RESERVE, verfahrweg.MPOS_MAX[achse] - verfahrweg.RESERVE)
    else:
        mz = s.get("maschine_z")
        if mz is not None and weg > 0:
            weg = min(weg, Z_OBEN - mz)
    # Probe, 3D probe or unknown tool: a tap becomes a G38.3 probing move (stops on contact without alarm, reads the probe directly, also at T -1 where the firmware guard is off), downward at most PROBE_AB mm per tap. Up (Z+) stays a normal G1.
    w = s.get("werkzeug")
    probe = w is None or round(w) in (-1, 0, TASTER_3D)
    if probe and achse == "Z" and weg < 0:
        weg = max(weg, -PROBE_AB)
    if abs(weg) < 0.01:
        raise RuntimeError("Ende des Verfahrwegs in %s" % achse)
    with _lock:
        if probe and not (achse == "Z" and weg > 0):
            v.befehl("M494.1\n")                              # Taster-Strom an, sonst meldet er keinen Kontakt
            g38 = "G38.3 %s%.3f F%d" % (achse, weg, Z_F if achse == "Z" else PROBE_XY_F)            # relativ
            carvera.ruhe_fuer(v, g38)
            v.befehl(g38 + "\n")
        else:
            v.befehl("G91 G1 %s%.3f F%d\n" % (achse, weg, Z_F if achse == "Z" else XY_F))
        v.befehl("G90\n")
    return {"ok": True, "achse": achse, "weg": round(weg, 3), "antasten": probe}


# ------------------------------------------------------------------------------------------ 4. Achse
def _achse4_bereit():
    """Connected, nobody else at the mill, Ready, rotary axis enabled → (connection, status)."""
    v = _verbindung()
    s = _frei(v)
    if s.get("zustand_roh") != "Idle":
        raise RuntimeError("Die Fräse meldet „%s“ – A dreht nur bei Bereit" % (s.get("zustand") or "?"))
    if not s.get("achse4_frei"):
        raise RuntimeError("Die Fräse meldet keine 4. Achse (Drehachse nicht freigeschaltet)")
    from . import referenz                       # A moves Z up with G53: after an abort or fault, run $H first
    referenz.pruefen(v)
    if s.get("werkstueck_a") is None:
        raise RuntimeError("Die Fräse meldet keine A-Lage")
    return v, s


def _z_hoch(v, s):
    """Command that lifts the cutter straight up to the mill's safe height; "" if it is already up."""
    cz = (v.anker or {}).get("clearance_z")
    if cz is None:
        raise RuntimeError("Sichere Höhe der Fräse (clearance_z) unbekannt – A dreht nur mit Z oben")
    mz = s.get("maschine_z")
    if mz is not None and mz >= cz - 0.05:
        return ""
    return "G90 G53 G1 Z%.3f F%d\n" % (cz, A_Z_F)


def a_drehen(weg):
    """A um weg Grad drehen (mit Vorzeichen), vorher Z senkrecht ganz hoch."""
    weg = float(weg)
    if not 0.01 <= abs(weg) <= A_MAX:
        raise ValueError("Schritt A: 0,01 bis %g°" % A_MAX)
    v, s = _achse4_bereit()
    with _lock:
        hoch = _z_hoch(v, s)
        if hoch:
            v.befehl(hoch)
        v.befehl("G91 G0 A%.3f\n" % weg)
        v.befehl("G90\n")
    return {"ok": True, "achse": "A", "weg": round(weg, 3), "z_hoch": bool(hoch)}


def a_auf(ziel):
    """A to ziel degrees (workpiece A, e.g. 0 or 90 for checking), after first raising Z straight up fully."""
    ziel = float(ziel)
    if abs(ziel) > A_MAX:
        raise ValueError("Ziel A: −%g bis %g°" % (A_MAX, A_MAX))
    v, s = _achse4_bereit()
    with _lock:
        hoch = _z_hoch(v, s)
        if hoch:
            v.befehl(hoch)
        v.befehl("G90 G0 A%.3f\n" % ziel)
    return {"ok": True, "ziel": ziel, "z_hoch": bool(hoch)}


def _stand_datei():
    from . import mappen
    return ACHSE4_STAND or mappen.APP_DATEN / "achse4.json"


def a_stand():
    """The last "A = 0 here": {zeit, maschine_a, vorher_a} or None."""
    import json
    try:
        return json.loads(_stand_datei().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def a_null():
    """The current position counts as A 0 (G10 L20 P0 A0: G54 offset in A, which the mill remembers). X/Y/Z stay."""
    import json
    v, s = _achse4_bereit()
    vorher = s.get("werkstueck_a")
    seit = time.time()
    with _lock:
        v.befehl("G10 L20 P0 A0\n")
    try:
        s2 = _warten(v, seit, lambda x: x.get("werkstueck_a") is not None and abs(x["werkstueck_a"]) < 0.01, 6,
                     mindestens=0.3)
    except TimeoutError:
        raise RuntimeError("Die Fräse meldet A noch nicht 0 (jetzt %s°) – nochmal tippen"
                           % (v.status or {}).get("werkstueck_a"))
    stand = {"zeit": time.strftime("%Y-%m-%d %H:%M:%S"), "maschine_a": s2.get("maschine_a"), "vorher_a": vorher}
    p = _stand_datei()
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(stand), encoding="utf-8")
    tmp.replace(p)
    v._melden("📐 A = 0 gesetzt (vorher A %s°)" % vorher)
    return dict(stand, ok=True)


def park_ziel():
    """Parkstelle hinten rechts, Maschinenkoordinaten: 0,5 mm vor dem Softendschalter, also 1,5 mm vor den Schaltern."""
    return {k: verfahrweg.MPOS_MAX[k] - verfahrweg.RESERVE for k in ("X", "Y")}


def _modus(v, s, suchen=False):
    """What Home would do now: "parken" (position known: Z up, then G53 to in front of the switches, without searching for them) or "suchen" ($H). After a failed homing run (Y ran 4.9 mm past the switch, then a motor alarm): every search drives toward the switches, so only do it when needed. Park only if vibemill saw a homing run finish in THIS connection (a power cycle, a restart or the Makera app in between breaks the connection) and no abort or fault has happened since (app/referenz.py)."""
    from . import referenz
    if suchen or referenz.offen(v) is not None:
        return "suchen"
    roh, hg = s.get("zustand_roh"), int(s.get("halt_grund") or 0)
    if roh == "Alarm" and hg not in _HARMLOS():
        return "suchen"
    if roh not in ("Idle", "Alarm") or (v.anker or {}).get("clearance_z") is None:
        return "suchen"
    fertig, seit = float(getattr(v, "home_fertig_t", 0.0) or 0.0), float(getattr(v, "seit", 0.0) or 0.0)
    return "parken" if fertig > seit > 0 else "suchen"


def heim(suchen=False):
    """Home in the background: unlock, cutter straight out, Z up, then park (position known, _modus) or $H.
    suchen=True: always $H ("homing run")."""
    v = _verbindung()
    s = _frei(v)
    roh = s.get("zustand_roh")
    hg = int(s.get("halt_grund") or 0)
    if roh == "Alarm" and hg == NOTAUS:
        raise RuntimeError("Notaus ist noch eingerastet – roten Knopf drehen, bis er herausspringt")
    m = carvera.motor_sperre(v)
    if roh == "Alarm" and m:                     # [M23] Motor alarm: $X does not clear it, $H searched again
        raise RuntimeError(carvera.motor_sperre_text(m))
    if roh == "Alarm" and hg > 20:
        raise RuntimeError("Dieser Alarm braucht ein Rücksetzen oder Aus/An (%s)" % s.get("halt_grund_text"))
    if roh not in ("Idle", "Alarm"):
        raise RuntimeError("Die Fräse meldet „%s“ – Home geht nur bei Bereit oder Alarm" % (s.get("zustand") or "?"))
    modus = _modus(v, s, suchen)
    with _lock:
        if _heim["laeuft"]:
            raise RuntimeError("Referenzfahrt läuft")
        marke = carvera.belegen("heim", "Parken (Home)" if modus == "parken" else "Referenzfahrt (Home)")
        _heim.update(laeuft=True, schritt="", fehler="", seit=time.time(), modus=modus)
    # Position uncertain (abort, fault): no move to a target from the wrong position, go straight to $H (app/referenz.py)
    from . import referenz
    direkt = referenz.offen(v) is not None or (roh == "Alarm" and hg not in _HARMLOS())

    def ablauf():
        try:
            _heim_ablauf(v, direkt, parken=modus == "parken")
        finally:
            carvera.freigeben(marke)
    threading.Thread(target=ablauf, name="heim", daemon=True).start()
    return {"ok": True, "modus": modus}


def _schritt(name):
    with _lock:
        _heim["schritt"] = name
    v = carvera.VERBINDUNG
    if v is not None:
        v._melden("Home: %s" % SCHRITTE.get(name, name))


def _warten(v, seit, gut, zeit, mindestens=0.6, alarm_ok=False):
    """Bis gut(status) in zwei frischen Statuszeilen nacheinander gilt; Alarm bricht ab (außer alarm_ok)."""
    frist = time.monotonic() + zeit
    time.sleep(mindestens * messen.ZEITFAKTOR)
    treffer, letzte = 0, seit
    while time.monotonic() < frist:
        if v.zustand != "verbunden":
            raise RuntimeError("Verbindung zur Fräse weg")
        if v.stand <= letzte:
            time.sleep(0.1)
            continue
        letzte = v.stand
        s = v.status or {}
        if s.get("zustand_roh") == "Alarm" and not alarm_ok:
            raise RuntimeError("Alarm: %s" % (s.get("halt_grund_text") or "?"))
        treffer = treffer + 1 if gut(s) else 0
        if treffer >= 2:
            return s
    raise TimeoutError("Zeit abgelaufen")


def _idle(s):
    return s.get("zustand_roh") == "Idle"


def _HARMLOS():
    from . import z_null
    return z_null.HARMLOS


def _heim_ablauf(v, direkt=False, parken=False):
    """direkt: the position is uncertain (abort in mid-run, limit switch, motor fault …). Then neither "cutter out" nor "Z up": both rely on the reported position, and such a move once ran into the limit switch.
    $H lifts Z itself first (firmware Endstops.cpp, home_z_first) and searches for the switch.
    parken: position known (_modus) – after "out" and "Z up", G53 to park_ziel(), without $H."""
    try:
        s = v.status or {}
        if s.get("zustand_roh") == "Alarm":
            _schritt("entsperren")
            seit = time.time()
            v.befehl("$X\n")
            s = _warten(v, seit, _idle, 10, alarm_ok=True)
        wz, mz = s.get("werkstueck_z"), s.get("maschine_z")
        if direkt:
            v._melden("Home: Lage unsicher – gleich $H, Z fährt zuerst hoch")
        elif wz is not None and wz < FREI_UEBER:
            dz = min(30.0, FREI_UEBER - wz)
            if mz is not None:
                dz = min(dz, Z_OBEN - mz)
            if dz > 0.01:
                _schritt("raus")
                seit = time.time()
                v.befehl("G91 G1 Z%.3f F%d\n" % (dz, Z_F))
                v.befehl("G90\n")
                s = _warten(v, seit, _idle, 20 + dz / Z_F * 60 * 2, mindestens=1.0)
        cz = (v.anker or {}).get("clearance_z")
        if not direkt and cz is not None and (s.get("maschine_z") is None or s.get("maschine_z") < cz - 0.05):
            _schritt("oben")
            seit = time.time()
            v.befehl("G90 G53 G0 Z%.3f\n" % cz)
            s = _warten(v, seit, _idle, 60, mindestens=1.0)
        if parken and not direkt:
            if cz is None or (s.get("maschine_z") is not None and s["maschine_z"] < cz - 0.05):
                raise RuntimeError("Parken: Z ist nicht oben (clearance_z unbekannt)")
            ziel = park_ziel()
            _schritt("parken")
            seit = time.time()
            v.befehl("G90 G53 G0 X%.3f Y%.3f\n" % (ziel["X"], ziel["Y"]))
            s = _warten(v, seit, _idle, 60, mindestens=1.0)
            for k, feld in (("X", "maschine_x"), ("Y", "maschine_y")):
                if s.get(feld) is not None and abs(float(s[feld]) - ziel[k]) > 0.05:
                    raise RuntimeError("Parken: Maschinen-%s %.2f statt %.2f" % (k, s[feld], ziel[k]))
            with _lock:
                _heim.update(laeuft=False, schritt="geparkt")
            v._melden("Home: geparkt ohne Referenzfahrt (Lage bekannt)")
            return
        _schritt("home")
        seit = time.time()
        v.befehl("$H\n")
        _warten(v, seit, _idle, 240, mindestens=3.0)
        from . import referenz
        referenz.erledigt()                       # the position is valid again
        with _lock:
            _heim.update(laeuft=False, schritt="fertig")
        v._melden("Home: ✅ zu Hause")
    except Exception as ex:          # Errors belong in the app, not only in the server log
        with _lock:
            _heim.update(laeuft=False, schritt="fehler", fehler=str(ex)[:300])
        try:
            v._melden("Home abgebrochen: %s" % ex)
        except Exception:
            pass

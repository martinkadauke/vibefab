# -*- coding: utf-8 -*-
"""Persistent connection to the Carvera Air: vibemill is the controller.

Goal: never have to start the Makera app; do everything through vibemill. vibemill stays connected unless the user presses the stop-connection button, for the case that the Makera app is needed. vibemill and Home Assistant should share the same connection.

Stage 1 (this module): read only.
- Connects as soon as the broadcast (UDP 3333) explicitly reports "free". If the Makera app is connected, it waits; knocking would kick the app out (reference_carvera_protokoll).
- Polls the status every 0.5 s (`?` in the 0xA1 frame, like the official software) and parses it exactly like the HA script /config/scripts/carvera_abfrage.py (same keys). So `abfrage()` returns the same JSON as the HA query, and HA can fetch it here instead of from the mill: one connection for both.
- "Stop connection" (`stoppen()`) disconnects and stays disconnected (remembered in the app data) until `verbinden()`.
- Other work on the mill (uploading) borrows the connection (`leihen()`): polling pauses meanwhile.
It moves nothing and starts nothing. Control comes in stage 2, only on explicit user request.
"""
import os
import re
import threading
import time

from .. import hochladen
from . import mappen

ZUSTAENDE = {
    "Idle": "Bereit", "Run": "Fraest", "Hold": "Angehalten", "Pause": "Pause",
    "Alarm": "Alarm", "Home": "Referenzfahrt", "Sleep": "Schlaf",
    "Suspend": "Unterbrochen", "Wait": "Wartet", "Tool": "Werkzeugwechsel",
    "Jog": "Handfahrt", "Check": "Prueflauf", "Door": "Haube offen",
}
HALT_GRUENDE = {      # "No reset needed" meant "no restart": unlocking ($X) is still required
    1: ("Von Hand angehalten", "Entsperren noetig ($X)"), 2: ("Referenzfahrt fehlgeschlagen", "Entsperren ($X) oder Referenzfahrt"),
    3: ("Antasten fehlgeschlagen", "Entsperren noetig ($X)"), 4: ("Kalibrierung fehlgeschlagen", "Entsperren noetig ($X)"),
    5: ("Werkzeugwechsler: Referenzfahrt fehlgeschlagen", "Entsperren noetig ($X)"),
    6: ("Werkzeugwechsler: Werkzeug ungueltig", "Entsperren noetig ($X)"),
    7: ("Werkzeugwechsler: kein Werkzeug", "Entsperren noetig ($X)"),
    8: ("Werkzeugwechsler: Werkzeug noch eingespannt", "Entsperren noetig ($X)"),
    9: ("Spindel ueberhitzt", "abkuehlen lassen, dann entsperren ($X)"),
    10: ("Softwareendschalter erreicht", "Entsperren noetig ($X), Lage bleibt gueltig"), 11: ("Haube offen", "Haube schliessen, dann entsperren ($X)"),
    12: ("Taster ungueltig", "Entsperren noetig ($X)"), 13: ("Notaus ausgeloest", "Notaus-Knopf drehen, dann entsperren ($X)"),
    14: ("Netzteil ueberhitzt", "abkuehlen lassen, dann entsperren ($X)"), 15: ("Nicht referenziert", "Referenzfahrt starten"),
    16: ("Kollision erkannt", "Entsperren noetig ($X)"), 21: ("Harter Endschalter", "RUECKSETZEN noetig"),
    22: ("Motorfehler X", "RUECKSETZEN noetig"), 23: ("Motorfehler Y", "RUECKSETZEN noetig"),
    24: ("Motorfehler Z", "RUECKSETZEN noetig"), 25: ("Spindel blockiert", "RUECKSETZEN noetig"),
    26: ("SD-Karten-Fehler", "RUECKSETZEN noetig"), 41: ("Spindelalarm", "STROM AUS UND WIEDER AN"),
}
ATC_ZUSTAENDE = {0: "nichts", 1: "Werkzeug ablegen", 2: "Werkzeug holen", 3: "kalibrieren", 4: "Rand antasten",
                 5: "Z antasten", 6: "Flaeche vermessen", 9: "fertig"}

TAKT_S = 0.5                    # Status query while connected
STUMM_MAX = 4                   # this many status queries in a row (2 s each) without an answer, only then disconnect
ANKER_SCHLUESSEL = ("anchor1_x", "anchor1_y", "anchor2_offset_x", "anchor2_offset_y", "clearance_z",
                    "rotation_offset_x", "rotation_offset_y", "rotation_offset_z")
ANKER_NACH_S = 20.0               # if an anchor is missing after connecting: ask this many times (the status loop reads the answer)
FW_FEHLER = re.compile(r"error|alarm|abort|exceeded|required|fail|halt", re.I)
FW_FEHLER_ALTER_S = 1800        # how long the app shows a firmware error message on alarm
# [M23] Motor alarm (seen during homing: Y ran 4.9 mm past the switch, then "ALARM: Y motor alarm
# triggered -  reset required" and "ALARM: Homing fail"). Firmware Endstops.cpp: on_idle sets MOTOR_ERROR_X + axis (22–24) when the motor driver's alarm pin is active; homing then ends without a switch and overwrites it with HOME_FAIL (2). So the status says "homing failed" although only a power cycle helps: $X clears any halt (SimpleShell.cpp), the driver trips again at once or, if not, $H searches for the switch again. Therefore vibemill remembers the firmware line itself (file, survives restarts) and keeps the lock until the mill no longer reports alarm (power cycle: after power-on it is not halted). The confirmation prompt before the next homing stays until one succeeds.
MOTOR_ALARM = re.compile(r"\b([XYZA]) motor alarm")        # Capital letter: not "a motor alarm"
MOTOR_DATEI = None              # Tests setzen eine eigene Datei; sonst APP_DATEN/motoralarm.json
MOTOR_LOESEN_S = 2.0            # only a status that arrives this long after the line counts (lines sent earlier do not)
# Cause: the sheet-metal lever at the Y end switch had fallen off. During the alarm, M119 was queried (firmware GcodeDispatch.cpp: allowed while halted, moves nothing; Endstops.cpp: "X_max:1 Y_max:0 Z_max:1 A_min:1 pins- …", 1 = pressed); the table was at the front stop and Y reported 0. So after "homing failed" or a motor alarm, vibemill queries once per alarm itself and adds which switch is not pressed.
SCHALTER = re.compile(r"\b([XYZ])_(min|max):([01])\b")
FREMD_S = 60.0                  # for this long, "busy" after the own abort still counts as the own old session (z_null)
TASTER_TLO_NAH = 1.0            # TLO this close to the probe/touch-probe TLO = the probe is still in the spindle (tool guard)
STOPP_DATEI = mappen.APP_DATEN / "fraese_getrennt.json"
# Tool breakage guard (a fine tool broke right at the start of a file; the job then ran for 2 h with a tool 1.1 mm shorter and nobody noticed). If the mill re-measures the same tool in the same run (M491 or M493.2 T-1 + T<n> M6), vibemill compares the length (TLO) with the first measurement of the run.
LAENGE_HALT_MM = 0.3            # shorter (broken) or longer (wrong tool, slipped) by this much: halt immediately (0x18)
LAENGE_HALT_FEIN_MM = 0.1       # [M22] fine tools (diameter ≤ LAENGE_FEIN_D_MM, e.g. ball nose R0.25): a chip on the ball stays under 0.3
LAENGE_FEIN_D_MM = 1.0          # (expert review of a relief project thread)
LAENGE_HINWEIS_MM = 0.05        # above this, a message; LONGER by this much: ⚠️ warning (aluminum buildup at the tip, announces breakage)
LAENGE_VERSCHLEISS_MM = 0.15    # shorter than at the start by this much in total: ⚠️ wear (Telegram), halt only from LAENGE_HALT_MM
LAENGE_RUHE_S = 5.0             # this long without a job (file finished, abort): the next measurement counts as the first
LAENGE_DATEI = mappen.APP_DATEN / "laengen_wache.json"      # first measurement, survives a restart in the middle of a run
LAENGE_GUT = ("erst", "gleich", "hinweis", "aufbau", "verschleiss")      # measurements the next one is compared against


def laengen_vergleich(erst_tlo, tlo, halt_kuerzer=None, vorige_tlo=None):
    """(kind, mm). TLO = probe Z of the tool − reference: a shorter tool hits the probe lower, so its TLO is smaller. A tool wears about 0.007 mm/h; compared against the FIRST measurement, the chain would have falsely reported "break?" after about 10 h. Therefore:
      break = JUMP against the previous good measurement (vorige_tlo, else erst_tlo) beyond halt_kuerzer → "kuerzer" (halt)
      too worn = total against the first beyond LAENGE_HALT_MM → "abgenutzt" (halt)
      longer beyond LAENGE_HALT_MM (against previous or first) → "laenger" (halt: wrong tool, slipped)
      longer from LAENGE_HINWEIS_MM against the previous → "aufbau" (⚠️ aluminum buildup)
      total shorter beyond LAENGE_VERSCHLEISS_MM → "verschleiss" (⚠️, keeps running)
      shorter beyond LAENGE_HINWEIS_MM against the previous → "hinweis"; otherwise None.
    mm: on halt the absolute amount, otherwise the signed change against the previous (+ longer)."""
    grenze = LAENGE_HALT_MM if halt_kuerzer is None else float(halt_kuerzer)
    d_e = round(float(tlo) - float(erst_tlo), 4)
    d_v = round(float(tlo) - float(erst_tlo if vorige_tlo is None else vorige_tlo), 4)
    if -d_v > grenze:
        return "kuerzer", -d_v
    if -d_e > LAENGE_HALT_MM:
        return "abgenutzt", -d_e
    if d_v > LAENGE_HALT_MM or d_e > LAENGE_HALT_MM:
        return "laenger", max(d_v, d_e)
    if d_v >= LAENGE_HINWEIS_MM:
        return "aufbau", d_v
    if -d_e > LAENGE_VERSCHLEISS_MM:
        return "verschleiss", d_v
    if -d_v > LAENGE_HINWEIS_MM:
        return "hinweis", d_v
    return None, d_v


def laengen_grenze(w):
    """"Shorter" halt limit for tool w: fine tip (diameter ≤ 1 mm) 0.1 mm, otherwise/unknown 0.3 mm. Tip = 2 × radius from the catalog (tapered ball: d there is the shank/cone diameter, e.g. R0.25 has d 3.175!), otherwise d.
    Reads the run's cache and the catalog in the repo (only on a measurement, no NAS in the status thread)."""
    try:
        from . import lauf
        from .. import fraeser
        c = lauf._bits_cache
        b = (c.get("bits") or {}).get(int(w)) if c.get("mappe") == lauf._z.get("mappe") else None
        if not b:
            return LAENGE_HALT_MM
        t = fraeser.katalog().get(b.get("fraeser") or "", {}) if b.get("fraeser") else {}
        r = b.get("radius", t.get("radius"))
        d = 2.0 * float(r) if r not in (None, "") else float(b["d"]) if b.get("d") not in (None, "") else None
    except Exception:  # noqa: BLE001
        d = None
    return LAENGE_HALT_FEIN_MM if d is not None and d <= LAENGE_FEIN_D_MM else LAENGE_HALT_MM


def _mm(x):
    return ("%.2f" % abs(x)).replace(".", ",")


def _lauf_ort():
    """Folder and file of the run (for the length history), without NAS."""
    try:
        from . import lauf
        return {"mappe": lauf._z.get("mappe") or "", "datei": lauf._z.get("datei") or ""}
    except Exception:  # noqa: BLE001
        return {"mappe": "", "datei": ""}


def _kette_haelt():
    try:
        from . import kette, lauf
        return kette.aktiv_fuer(lauf._z.get("mappe"))
    except Exception:  # noqa: BLE001
        return False


def _motor_datei():
    return MOTOR_DATEI or mappen.APP_DATEN / "motoralarm.json"


def motor_sperre(v):
    """Motor alarm that still holds (the mill has reported only alarm since): {achse, seit, zeit, text, bei_referenzfahrt}
    or None. Then only a power cycle helps: no unlocking, no homing."""
    m = getattr(v, "motor_alarm", None) if v is not None else None
    return m if m and not m.get("geloest") else None


def motor_sperre_text(m):
    a = m["achse"]
    return ("Motoralarm %s: nur Aus/An hilft. Fräse ausschalten, %s-Achse ansehen (läuft sie frei? Schalter?), wieder "
            "einschalten, dann Referenzfahrt" % (a, a))


def motor_vorsicht(v):
    """Confirmation prompt before the next homing, as long as none has succeeded since the motor alarm (also after a power cycle), otherwise
    "". Y once ran 4.9 mm past the switch; if it does not respond, $H drives to the stop again."""
    m = getattr(v, "motor_alarm", None) if v is not None else None
    if not m:
        return ""
    a = m["achse"]
    return ("%s Motoralarm %s%s.%s Vorher %s-Achse ansehen: läuft sie frei bis ans Ende, sind Schalter (Hebel) und "
            "Kabel in Ordnung?" % (str(m.get("zeit") or "")[11:16], a, " bei der Referenzfahrt" if m.get("bei_referenzfahrt")
                                   else "", " " + m["schalter"] + "." if m.get("schalter") else "", a)).strip()


def schalter_text(werte):
    """M119 values {"X_max": 1, "Y_max": 0, …} → "Switch afterwards (M119): Y_max not pressed (X_max, Z_max pressed)"."""
    aus = [k for k, w in werte.items() if not w]
    an = [k for k, w in werte.items() if w]
    if not aus:
        return "Schalter danach (M119): alle gedrückt (%s)" % ", ".join(an)
    return "Schalter danach (M119): %s nicht gedrückt%s" % (", ".join(aus), " (%s gedrückt)" % ", ".join(an) if an else "")
# 4th axis. Source: Carvera community firmware (Kernel.cpp get_query_string, FactorySettings.cpp): status "|C:model,FuncSetting,inch,absolute", FuncSetting bit 0 = rotary axis enabled (factory setting A_Axis_home_enable in EEPROM, NOT a plug contact; always 1 on the tested Air). Only the diagnostic ("*" → 0x82) would give the A end switch; firmware 1.0.8 does not answer it over the network connection (no frame). So vibemill cannot see whether the module is plugged in.


# ------------------------------------------------------------------------------------------ Broker
# An upload once borrowed the connection in the middle of tower probing and aborted it, so ONE place decides who currently has the mill. Every measuring/moving routine (towers, height map, board check, home) and every loan (upload, rotated copies, MD5 at start) registers here (belegen → token) and unregisters (freigeben). Whoever is not up gets "busy by …". Short single commands (typing, probe laser, start) only check frei(). EMERGENCY STOP (0x18) always works.
class Belegt(RuntimeError):
    pass


_belegung_lock = threading.Lock()
_belegung = {"jetzt": None}


def belegung():
    """Who currently has the mill: {"art", "wer", "seit", "marke"} or None."""
    with _belegung_lock:
        b = _belegung["jetzt"]
        return dict(b) if b else None


def belegen(art, wer):
    """Reserve the mill for a routine or loan. → token; raises Belegt if someone already has it."""
    import uuid
    with _belegung_lock:
        b = _belegung["jetzt"]
        if b is not None:
            raise Belegt("Die Fräse ist belegt: %s (seit %s)" % (b["wer"], time.strftime("%H:%M:%S", time.localtime(b["seit"]))))
        marke = uuid.uuid4().hex[:10]
        _belegung["jetzt"] = {"art": art, "wer": wer, "seit": time.time(), "marke": marke}
        return marke


def freigeben(marke):
    with _belegung_lock:
        b = _belegung["jetzt"]
        if b is not None and b["marke"] == marke:
            _belegung["jetzt"] = None


def frei(marke=None):
    """Raise Belegt if someone other than the token holder has the mill."""
    b = belegung()
    if b is not None and b["marke"] != marke:
        raise Belegt("Die Fräse ist belegt: %s (seit %s)" % (b["wer"], time.strftime("%H:%M:%S", time.localtime(b["seit"]))))


def ruhe_fuer(v, befehl):
    """Before sending: if the command takes as long as a probing move (G38.x: distance/feed, M480: up to 7 min), the firmware may stay silent that long without the connection dropping (an abort once happened during G38.2 F60)."""
    t = befehl.strip().upper()
    if not hasattr(v, "ruhe"):
        return
    if t.startswith("G38"):
        w = dict((a, float(b)) for a, b in re.findall(r"([XYZF])\s*(-?\d+(?:\.\d+)?)", t[5:]))
        weg = max(abs(w.get(k, 0.0)) for k in "XYZ")
        f = w.get("F") or 60.0
        v.ruhe(weg / f * 60.0 + 8.0)
    elif t.startswith("M480") or t.startswith("M495"):
        v.ruhe(420.0)


def warte_frisch(v, zeit=60.0):
    """For retreats in the error path: wait until no loan is running and the status is fresh (otherwise a command lands in the middle of a file upload). True when that point is reached."""
    frist = time.monotonic() + zeit
    while time.monotonic() < frist:
        geliehen = getattr(v, "_geliehen", None)
        if not (geliehen is not None and geliehen.is_set()) and v.frisch(3.0):
            return True
        time.sleep(0.2)
    return False


def _zahl(liste, i):
    try:
        return liste[i]
    except (IndexError, TypeError):
        return None


def zerlege_status(zeile, e):
    """Status line -> keys as in carvera_abfrage.py (HA); field meanings as in the Makera software's parseBracketAngle."""
    kern = zeile.strip().lstrip("<").rstrip(">")
    teile = kern.split("|")
    roh = teile[0].strip()
    e["zustand_roh"], e["zustand"] = roh, ZUSTAENDE.get(roh, roh)
    d = {}
    for t in teile[1:]:
        if ":" not in t:
            continue
        name, wert = t.split(":", 1)
        werte = []
        for y in wert.split(","):
            try:
                werte.append(float(y.strip()))
            except ValueError:
                werte.append(None)
        d[name.strip()] = werte
    skala = 1.0
    if "C" in d:
        e["modell"], e["zoll_modus"], e["absolut_modus"] = _zahl(d["C"], 0), _zahl(d["C"], 2), _zahl(d["C"], 3)
        fs = _zahl(d["C"], 1)
        if fs is not None:
            e["funktionen"] = int(fs)
            e["achse4_frei"] = bool(int(fs) & 1)          # Bit 0: Drehachse freigeschaltet (FactorySettings)
        if e["zoll_modus"] == 1:
            skala = 25.4
    for name, schl in (("MPos", "maschine"), ("WPos", "werkstueck")):
        if name in d:
            for j, achse in enumerate("xyza"):
                w = _zahl(d[name], j)
                if w is not None:
                    e["%s_%s" % (schl, achse)] = round(w * skala, 4)
    if "F" in d:
        e["vorschub"], e["vorschub_soll"], e["vorschub_uebersteuerung"] = (_zahl(d["F"], i) for i in range(3))
    if "S" in d:
        for i, k in enumerate(("spindel", "spindel_soll", "spindel_uebersteuerung", "absaugung", "spindel_temperatur",
                               "netzteil_temperatur", "ausblasen", "bettreinigung", "extout")):
            e[k] = _zahl(d["S"], i)
    if "T" in d:
        e["werkzeug"], e["werkzeug_laengenkorrektur"], e["werkzeug_ziel"] = (_zahl(d["T"], i) for i in range(3))
    if "W" in d:
        e["werkstueck_spannung"] = _zahl(d["W"], 0)
    if "L" in d:
        for i, k in enumerate(("laser_modus", "laser_zustand", "laser_test", "laser_leistung", "laser_skalierung")):
            e[k] = _zahl(d["L"], i)
    if "A" in d:
        e["werkzeugwechsler"] = _zahl(d["A"], 0)
        if e["werkzeugwechsler"] is not None:
            e["werkzeugwechsler_text"] = ATC_ZUSTAENDE.get(int(e["werkzeugwechsler"]), "Code %d" % int(e["werkzeugwechsler"]))
    if "H" in d:
        e["halt_grund"] = _zahl(d["H"], 0)
        if e["halt_grund"] is not None:
            nr = int(e["halt_grund"])
            e["halt_grund_text"], e["halt_grund_handlung"] = HALT_GRUENDE.get(nr, ("Haltegrund %d" % nr, "unbekannt"))
            if nr == 0:
                e["halt_grund_text"] = e["halt_grund_handlung"] = None
    if "P" in d:                                            # only during a job
        e["auftrag_laeuft"] = True
        e["auftrag_zeilen"], e["auftrag_prozent"], e["auftrag_sekunden"] = (_zahl(d["P"], i) for i in range(3))
    else:
        e["auftrag_laeuft"] = False
        e["auftrag_zeilen"] = e["auftrag_prozent"] = e["auftrag_sekunden"] = None
    return e


def achse4_aus(status):
    """What the mill reports about the 4th axis: free (FuncSetting bit 0), A in work and machine coordinates."""
    return {"frei": status.get("achse4_frei"), "funktionen": status.get("funktionen"),
            "a": status.get("werkstueck_a"), "a_maschine": status.get("maschine_a")}


class Verbindung(threading.Thread):
    daemon = True

    def __init__(self):
        super().__init__(name="carvera")
        self._lock = threading.RLock()
        self._f = None                      # hochladen.Fraese, solange verbunden
        self._geliehen = threading.Event()
        self._frei_fuer_leihe = threading.Event()
        self.zustand = "startet"            # starting | searching | busy | off | connected | stopped
        self.status = {}                    # letzte zerlegte Statuszeile
        self.stand = 0.0                    # time.time() of the last status line
        self.seit = 0.0
        self.firmware = None
        self.rundruf = None
        self.fehler = ""
        self.meldungen = []
        self.anker = {}                     # coordinate.anchor1_x ... from the mill's configuration (config-get)
        self.fw_fehler = []                 # Firmware error messages ("error: Soft Endstop ...", "Aborted by halt")
        self._sende_lock = threading.Lock()
        self.gestoppt = bool((mappen._lies_json(STOPP_DATEI) or {}).get("gestoppt"))
        self.ruhe_bis = 0.0                 # until then, missing status is not a disconnect (the firmware is probing, see ruhe())
        # Taking over Z0 (app/z_null.py): when the last alarm, homing, foreign client and job were seen; erstellt = start of this vibemill app (nothing before that is known without gaps)
        self.erstellt = time.time()
        self.alarm_t = self.home_t = self.fremd_t = self.auftrag_t = 0.0
        self.home_fertig_t = 0.0           # Homing -> Ready seen (app/referenz.py)
        # real fault (hold reason outside z_null.HARMLOS: collision, limit switch, emergency stop, motor ...)
        self.stoerung_t, self.stoerung, self._stoerung_an = 0.0, "", False
        self._getrennt_t = self._belegt_ab = 0.0
        self._roh_vorher = None             # State of the previous status line of the same connection
        m = mappen._lies_json(_motor_datei())                             # A motor alarm survives a restart
        self.motor_alarm = m if isinstance(m, dict) and m.get("achse") and m.get("seit") else None

    def _motor_speichern(self):
        p = _motor_datei()
        try:
            if self.motor_alarm:
                mappen._schreiben(p, self.motor_alarm)
            elif p.exists():
                p.unlink()
        except OSError:
            pass

    def _motor_alarm_merken(self, achse, text):
        """Firmware line "Y motor alarm triggered": locked until power cycle, position uncertain (home first)."""
        jetzt = time.time()
        alt = motor_sperre(self)                    # dieselbe Sperre (Zeile doppelt, grbl und Klartext): Herkunft behalten
        self.motor_alarm = {"achse": achse.upper(), "seit": jetzt, "zeit": time.strftime("%Y-%m-%d %H:%M:%S",
                            time.localtime(jetzt)), "text": text.strip()[:200],
                            "bei_referenzfahrt": getattr(self, "_roh_vorher", None) == "Home"
                            or bool(alt and alt.get("bei_referenzfahrt"))}
        self._motor_speichern()
        try:
            from . import referenz
            referenz.merken("dem Motoralarm %s" % achse.upper(), jetzt)
        except Exception:  # noqa: BLE001 - das Lesen der Statuszeile darf nie stören
            pass

    def _schalter_merken(self, werte):
        """Reply to M119: in an alarm, show it as a firmware error (banner, Telegram) and note it on a motor alarm."""
        t = schalter_text(werte)
        self.schalter = {"zeit": time.time(), "werte": werte, "text": t}
        if (self.status or {}).get("zustand_roh") == "Alarm":
            self.fw_fehler = (self.fw_fehler + [{"zeit": time.time(), "text": t}])[-4:]
        m = getattr(self, "motor_alarm", None)
        if m:
            m["schalter"] = t
            self._motor_speichern()
        self._melden(t)

    def _motor_status(self, roh, vorher):
        """Per status line: record a motor alarm in the status (motor_alarm, action: power cycle), clear it once the mill no longer reports an alarm, and forget it after a successful homing."""
        m = getattr(self, "motor_alarm", None)
        if not m:
            return
        if vorher == "Home" and roh == "Idle" and self.stand > m["seit"]:
            self.motor_alarm = None
            self._motor_speichern()
            self._melden("Referenzfahrt gelungen: Motoralarm %s erledigt" % m["achse"])
            return
        if m.get("geloest"):
            return
        if roh == "Alarm":
            s = self.status
            s["motor_alarm"] = m["achse"]
            s["halt_grund_handlung"] = "STROM AUS UND WIEDER AN (Motoralarm %s)" % m["achse"]
            if int(s.get("halt_grund") or 0) not in (22, 23, 24):
                s["halt_grund_text"] = "Motorfehler %s · %s" % (m["achse"], s.get("halt_grund_text") or "Alarm")
        elif roh and self.stand - m["seit"] > MOTOR_LOESEN_S:
            m["geloest"] = self.stand
            self._motor_speichern()
            self._melden("Motoralarm %s gelöst: die Fräse meldet „%s“. Vor der nächsten Referenzfahrt %s-Achse ansehen"
                         % (m["achse"], ZUSTAENDE.get(roh, roh), m["achse"]))

    def _stoerung_pruefen(self, s):
        """Alarm: a hold reason outside z_null.HARMLOS (or unknown) is a real fault, as steps may have been lost. Report once per alarm to z_null; it keeps the remembered position, even across a restart."""
        from . import z_null
        hg = s.get("halt_grund")
        if hg is not None and int(hg) in z_null.HARMLOS:
            return
        self.stoerung_t = self.stand
        self.stoerung = "Alarm „%s“" % (s.get("halt_grund_text") or "ohne Haltegrund")
        if not self._stoerung_an:
            self._stoerung_an = True
            try:
                z_null.stoerung_melden(self.stoerung, self.stand)
            except Exception:  # noqa: BLE001 - das Lesen der Statuszeile darf nie stören
                pass
            try:                                   # Steps lost: run $H before the next start
                from . import referenz
                referenz.merken("dem " + self.stoerung, self.stand)
            except Exception:  # noqa: BLE001
                pass

    def ruhe(self, sekunden):
        """Before a probing move (G38.x, M480): for this long, missing status is not a connection loss."""
        self.ruhe_bis = max(getattr(self, "ruhe_bis", 0.0), time.time() + float(sekunden))

    def in_ruhe(self):
        return time.time() < getattr(self, "ruhe_bis", 0.0)

    # -------------------------------------------------------------------- Controlling the connection (not the mill)
    def stoppen(self):
        """"Stop connection": disconnect and stay disconnected (e.g. for the Makera app)."""
        self.gestoppt = True
        self.fremd_t = time.time()
        mappen._schreiben(STOPP_DATEI, {"gestoppt": True, "zeit": time.strftime("%Y-%m-%d %H:%M:%S")})
        self._trennen("von Hand getrennt")
        self.zustand = "gestoppt"

    def verbinden(self):
        self.gestoppt = False
        mappen._schreiben(STOPP_DATEI, {"gestoppt": False, "zeit": time.strftime("%Y-%m-%d %H:%M:%S")})
        self.zustand = "sucht"

    def leihen(self, zeit=20.0, marke=None):
        """For other work on the mill over THIS connection (uploading): pauses polling and returns a Fraese object whose schliessen() releases polling again. None if not connected or the mill is occupied by someone else (broker: only with the holder's token)."""
        if self.zustand != "verbunden" or self._f is None:
            return None
        b = belegung()
        if b is not None and b["marke"] != marke:
            return None
        self._frei_fuer_leihe.clear()
        self._geliehen.set()
        if not self._frei_fuer_leihe.wait(zeit):
            self._geliehen.clear()
            return None
        f = self._f
        geteilt = object.__new__(hochladen.Fraese)
        geteilt.s, geteilt.puffer = f.s, f.puffer
        geteilt.schliessen = lambda: self._geliehen.clear()
        return geteilt

    def befehl(self, text):
        """Sends one command line (0xA2) over the persistent connection, e.g. "M490.2". Replies (0x90) end up in meldungen."""
        if self.zustand != "verbunden" or self._f is None:
            raise RuntimeError("vibemill ist nicht mit der Fräse verbunden")
        with self._sende_lock:
            self._f.senden(hochladen.A_TEXT, text.encode("ascii") if isinstance(text, str) else text)
        self._melden("→ %s" % (text if isinstance(text, str) else text.decode("ascii", "replace")))

    def zeichen(self, b):
        """Ein Einzelzeichen-Befehl (0xA1): b"!" Vorschub halten, b"~" weiter, b"\x18" Not-Halt."""
        if self.zustand != "verbunden" or self._f is None:
            raise RuntimeError("vibemill ist nicht mit der Fräse verbunden")
        with self._sende_lock:
            self._f.senden(hochladen.A_EIN, b)
        self._melden("→ Zeichen %r" % b)

    def _trennen(self, grund):
        with self._lock:
            if self._f is not None:
                self._f.schliessen()
                self._f = None
                self._getrennt_t = time.time()
                self._melden("getrennt: %s" % grund)

    def _melden(self, text):
        self.meldungen = (self.meldungen + [{"zeit": time.time(), "text": text}])[-40:]

    # -------------------------------------------------------------------- Schleife
    def run(self):
        warte = 1.0
        while True:
            try:
                if self.gestoppt:
                    self.zustand, self.fremd_t = "gestoppt", time.time()
                    time.sleep(1.0)
                    continue
                r = hochladen.lies_rundruf(3.0)
                self.rundruf = r
                if not r or not r.get("ip"):
                    self.zustand = "aus"
                    time.sleep(2.0)
                    continue
                if not r["frei"]:
                    # Another client (Makera app, Studio): do not knock. Shortly after our own abort (the firmware probes during M6/M495 and does not answer) this can still be our own old session: treat it as foreign only after FREMD_S
                    jetzt = time.time()
                    if self.zustand != "belegt":
                        self._belegt_ab = jetzt
                        self._melden("belegt: ein anderer Client ist an der Fräse")
                    if jetzt - self._belegt_ab > FREMD_S or self._belegt_ab - self._getrennt_t > FREMD_S:
                        self.fremd_t = jetzt
                    self.zustand = "belegt"
                    time.sleep(3.0)
                    continue
                self._verbunden(r)
                warte = 1.0
            except Exception as ex:  # noqa: BLE001 - Netz weg, Fräse aus: neu suchen
                self.fehler = str(ex)[:200]
                self._trennen(self.fehler)
                self.zustand = "sucht"
                time.sleep(warte)
                warte = min(30.0, warte * 2)

    def _verbunden(self, r):
        f = hochladen.Fraese(r["ip"], r["port"], zeit=5.0)
        with self._lock:
            self._f = f
        self.zustand, self.seit, self.fehler = "verbunden", time.time(), ""
        self._roh_vorher = None
        self._melden("verbunden mit %s (%s)" % (r.get("name", ""), r["ip"]))
        try:
            f.senden(hochladen.A_TEXT, b"version")
            self._lesen(f, 1.5)
            # Anchors from the mill's configuration (for the zero point when starting via vibemill, never guessed)
            # rotation_offset_*: position of the rotation axis from anchor 1 (4th axis, controller "from Headstock")
            for k in ANKER_SCHLUESSEL:
                f.senden(hochladen.A_TEXT, ("config-get sd coordinate.%s" % k).encode())
                self._lesen(f, 1.0)
        except (OSError, TimeoutError):
            pass
        nachfragen, versuche = time.time() + ANKER_NACH_S, 0
        stumm = 0
        while not self.gestoppt:
            if self._geliehen.is_set():
                self._frei_fuer_leihe.set()
                while self._geliehen.is_set() and not self.gestoppt:
                    time.sleep(0.1)
                f.puffer.clear()
                stumm = 0
                continue
            with self._sende_lock:
                f.senden(hochladen.A_EIN, b"?")
            try:
                self._lesen(f, 2.0, bis_status=True)
                if stumm:
                    self._melden("Statusantwort wieder da nach %d stummen Abfragen" % stumm)
                stumm = 0
            except TimeoutError:
                # During a direct probing move (G38.x) the firmware does not answer status queries; no reason to disconnect as long as the announced move may last
                if time.time() < self.ruhe_bis:
                    continue
                # Every 30-90 min a single reply was missing for 2 s without the Wi-Fi being down. Disconnecting immediately meant ~40 s without the mill (it holds the old session and reports busy), and a start failed. So disconnect only after STUMM_MAX silent queries in a row. A real drop arrives as OSError.
                stumm += 1
                if stumm < STUMM_MAX:
                    self._melden("keine Statusantwort (%d/%d), frage weiter" % (stumm, STUMM_MAX))
                    continue
                raise
            # The mill once returned "coordifate.anchor1_x is not in config": an anchor was missing until the next connect, so no start was possible. If one is missing, ask for each individually every ANKER_NACH_S.
            if versuche < 6 and time.time() > nachfragen and not self._geliehen.is_set():
                nachfragen, versuche = time.time() + ANKER_NACH_S, versuche + 1
                for k in [k for k in ANKER_SCHLUESSEL if k not in self.anker][:2]:
                    with self._sende_lock:
                        f.senden(hochladen.A_TEXT, ("config-get sd coordinate.%s" % k).encode())
                    self._melden("Anker %s fehlt: nachgefragt" % k)
            if getattr(self, "_m119_bitte", False) and not self._geliehen.is_set():     # only asks, nothing moves
                self._m119_bitte = False
                with self._sende_lock:
                    f.senden(hochladen.A_TEXT, b"M119")
                self._melden("→ M119 (welcher Schalter ist gedrückt?)")
            time.sleep(TAKT_S)
        self._trennen("gestoppt")

    def _lesen(self, f, zeit, bis_status=False):
        frist = time.monotonic() + zeit
        while time.monotonic() < frist:
            try:
                art, inhalt = f.empfangen(max(0.05, frist - time.monotonic()))
            except TimeoutError:
                if bis_status:
                    raise TimeoutError("keine Statusantwort")
                return
            text = inhalt.decode("utf-8", "replace")
            if art == hochladen.R_STATUS or text.lstrip().startswith("<"):
                # previous line only from THIS connection (_verbunden sets None): otherwise "homing" before a drop and "Ready" after power-on would look like a finished homing
                vorher = getattr(self, "_roh_vorher", (self.status or {}).get("zustand_roh"))
                self.status = zerlege_status(text, {})
                self.stand = time.time()
                roh = self._roh_vorher = self.status.get("zustand_roh")
                if vorher == "Home" and roh == "Idle":                 # Homing finished (also from the Makera app/MDI)
                    self.home_fertig_t = self.stand
                try:
                    self._motor_status(roh, vorher)
                except Exception:  # noqa: BLE001 - nie das Lesen stören
                    pass
                if roh == "Alarm":
                    self.alarm_t = self.stand
                    self._stoerung_pruefen(self.status)
                    # ask the switches once per alarm (M119), after a failed homing or motor alarm
                    if ((int(self.status.get("halt_grund") or 0) == 2 or motor_sperre(self))
                            and not getattr(self, "_m119_gefragt", False)):
                        self._m119_gefragt = self._m119_bitte = True
                else:
                    self._stoerung_an = False
                    self._m119_gefragt = False
                if roh == "Home" or self.status.get("halt_grund") == 15:       # Homing / not homed
                    self.home_t = self.stand
                if self.status.get("auftrag_laeuft"):
                    self.auftrag_t = self.stand
                    try:                                                     # 🎤 Ton → Programmzeile (app/ton.py)
                        if self.status.get("auftrag_zeilen") is not None:
                            zv = getattr(self, "zeilen_verlauf", None)
                            if zv is None:
                                import collections
                                zv = self.zeilen_verlauf = collections.deque(maxlen=4000)   # ~30 min at 0.5 s
                            zv.append((self.stand, int(self.status["auftrag_zeilen"])))
                    except Exception:  # noqa: BLE001 - nie das Lesen stören
                        pass
                try:
                    self._werkzeug_wache(self.status)
                except Exception:  # noqa: BLE001 - die Wache darf das Lesen nie stören
                    pass
                try:
                    self._laengen_wache(self.status)
                except Exception:  # noqa: BLE001
                    pass
                if bis_status:
                    return
            elif "version" in text and "=" in text:
                self.firmware = text.split("=")[-1].strip()
            elif "Controller version" in text:
                raise ConnectionError(text.strip())
            elif text.strip():
                m = re.search(r"coordinate\.(anchor\d_(?:offset_)?[xy]|clearance_z|rotation_offset_[xyz])\D*?(-?\d+(?:\.\d+)?)\s*$",
                              text.strip())
                if m:
                    self.anker[m.group(1)] = float(m.group(2))
                if FW_FEHLER.search(text) and text.strip().lower() not in ("error:", "error"):
                    self.fw_fehler = (self.fw_fehler + [{"zeit": time.time(), "text": text.strip()[:200]}])[-4:]
                ma = MOTOR_ALARM.search(text)
                if ma:
                    self._motor_alarm_merken(ma.group(1), text)
                self._melden(text.strip()[:200])
                sw = SCHALTER.findall(text)
                if len(sw) >= 2:                                         # Reply to M119
                    self._schalter_merken({"%s_%s" % (a, r): int(w) for a, r, w in sw})

    def achse4(self):
        """4th axis according to the mill (achse4_aus), only with fresh status."""
        return achse4_aus(self.status if self.frisch(5.0) else {})

    def _werkzeug_wache(self, s):
        """Probe still inserted (probe check, point 1): the user confirms a change to T1...999 (in vibemill or at the mill's button) without removing the probe/3D probe, so the mill measures the probe as a cutter and would allow M3 (the firmware blocks M3 only for T -1/0/9999). Detectable by length: after the change the TLO equals the last measured probe TLO (cutters differ by ~15 mm). Then halt immediately (0x18)."""
        w, tlo = s.get("werkzeug"), s.get("werkzeug_laengenkorrektur")
        if w is None or tlo is None:
            return
        w = int(round(w))
        if not hasattr(self, "taster_tlo"):
            self.taster_tlo, self._wz_vorher = {}, None
        vorher, self._wz_vorher = self._wz_vorher, w
        if w in (0, 9999) and s.get("zustand_roh") == "Idle":
            self.taster_tlo[w] = float(tlo)                          # last measured length of the probe / touch probe
            return
        if 1 <= w <= 999 and vorher is not None and vorher != w and vorher in (-1, 0, 9999):
            for t, l in self.taster_tlo.items():
                if abs(float(tlo) - l) < TASTER_TLO_NAH:
                    self.zeichen(b"\x18")
                    text = ("Angehalten: nach dem Wechsel auf T%d misst die Fräse die Länge der %s (TLO %.2f ≈ %.2f). "
                            "Steckt sie noch? Rausnehmen, dann Entsperren und den Wechsel wiederholen"
                            % (w, "Probe" if t == 0 else "3D-Taster", float(tlo), l))
                    self.fw_fehler = (self.fw_fehler + [{"zeit": time.time(), "text": text}])[-4:]
                    self._melden("🚨 " + text)
                    return

    def _lw(self):
        if not hasattr(self, "_lw_stand"):
            d = mappen._lies_json(LAENGE_DATEI) or {}
            self._lw_stand = {"erst": d.get("erst"), "messungen": list(d.get("messungen") or []), "vorher_w": None,
                              "vorher_tlo": None, "ohne_seit": None}
            self.laengen_alarm = self.laengen_warnung = None
        return self._lw_stand

    def _lw_speichern(self):
        try:
            mappen._schreiben(LAENGE_DATEI, {"erst": self._lw_stand["erst"],
                                             "messungen": self._lw_stand["messungen"][-300:]})
        except OSError:
            pass

    def _lw_erst(self, erst):
        self._lw_stand["erst"] = erst
        self._lw_speichern()

    def _lw_messung(self, s, w, tlo, art, d, jetzt):
        """Length history per measurement (recorded), with the program line for "resume from checkpoint"."""
        ort = _lauf_ort()
        self._lw_stand["messungen"].append({"zeit": jetzt, "T": w, "tlo": round(tlo, 4), "d": None if d is None else
                                            round(d, 4), "art": art, "zeile": s.get("auftrag_zeilen"), **ort})
        self._lw_stand["messungen"] = self._lw_stand["messungen"][-300:]
        self._lw_speichern()

    def laengen_messungen(self, mappe=None, datei=None):
        m = self._lw()["messungen"]
        return [x for x in m if (mappe is None or x.get("mappe") == mappe) and (datei is None or x.get("datei") == datei)]

    def laengen_vorher(self):
        """Which tool the run measured last (for "re-measure T3, already inserted"), otherwise None."""
        e = self._lw().get("erst")
        return int(e["w"]) if e else None

    def _laengen_wache(self, s, jetzt=None):
        """Tool breakage guard. Per run it remembers the first measured length of each tool. If the mill re-measures the same tool with no other tool in between, it compares: more than LAENGE_HALT_MM shorter or longer -> halt immediately (0x18), banner (fw_fehler) and Telegram (lauf.hinweise via laengen_alarm); more than LAENGE_HINWEIS_MM -> a message only.
        Firmware (ATCHandler.cpp): M6 sets T only AFTER measuring (M493.1, then M493.2 T<n>), so the change -1 -> T<n> already carries the new length; M491 measures the active tool without a change, T stays, only the TLO jumps."""
        jetzt = time.time() if jetzt is None else jetzt
        w, tlo = s.get("werkzeug"), s.get("werkzeug_laengenkorrektur")
        if w is None or tlo is None:
            return
        w, tlo = int(round(w)), float(tlo)
        lw = self._lw()
        laeuft = bool(s.get("auftrag_laeuft"))
        if laeuft:
            lw["ohne_seit"] = None
        elif lw["ohne_seit"] is None:
            lw["ohne_seit"] = jetzt
        elif jetzt - lw["ohne_seit"] >= LAENGE_RUHE_S and lw["erst"] and not _kette_haelt():
            self._lw_erst(None)                                   # Run over: the next file measures anew
            #                                                       (in einer ⛓ Kette gilt die erste Messung weiter)
        vw, vt = lw["vorher_w"], lw["vorher_tlo"]
        lw["vorher_w"], lw["vorher_tlo"] = w, tlo
        if not laeuft or not 1 <= w <= 999 or vw is None:
            return
        gewechselt = vw != w                                      # -1 (or probe) -> w: just measured
        vor_ort = vw == w and vt is not None and abs(tlo - vt) > 0.0005      # M491: T stays, the length jumps
        if not (gewechselt or vor_ort):
            return
        erst = lw["erst"]
        if not erst or int(erst["w"]) != w:                       # first measurement in the run, or another tool was in between
            self._lw_erst(dict({"w": w, "tlo": tlo, "zeit": jetzt}, **_lauf_ort()))
            self._lw_messung(s, w, tlo, "erst", None, jetzt)
            self._melden("📏 T%d gemessen: TLO %.3f (Werkzeugbruch-Wache vergleicht spätere Messungen damit)" % (w, tlo))
            return
        grenze = laengen_grenze(w)
        # previous GOOD measurement of the same tool (wear of ~0.007 mm/h is not a breakage)
        vorige = next((m_["tlo"] for m_ in reversed(lw["messungen"]) if int(m_.get("T", -9)) == w
                       and m_.get("art") in LAENGE_GUT), erst["tlo"])
        art, mm = laengen_vergleich(erst["tlo"], tlo, grenze, vorige)
        if art in ("kuerzer", "laenger", "abgenutzt"):
            text = ("🔴 T%d ist %s mm kürzer als bei der letzten Messung – Fräser gebrochen? Spitze ansehen" % (w, _mm(mm))
                    if art == "kuerzer" else
                    "🔴 T%d ist insgesamt %s mm kürzer als beim Start – zu stark abgenutzt, neuer Fräser?" % (w, _mm(mm))
                    if art == "abgenutzt" else
                    "🔴 T%d ist %s mm länger als beim Start – falsches Werkzeug oder in der Zange gerutscht?" % (w, _mm(mm)))
            try:
                self.zeichen(b"\x18")
            finally:
                self.laengen_alarm = {"zeit": jetzt, "T": w, "art": art, "mm": round(mm, 3), "text": text,
                                      "tlo_erst": erst["tlo"], "tlo": tlo}
                self.fw_fehler = (self.fw_fehler + [{"zeit": jetzt, "text": text + " (TLO %.3f, beim Start %.3f)"
                                                     % (tlo, erst["tlo"])}])[-4:]
                self._melden("🚨 Angehalten: " + text)
                self._lw_messung(s, w, tlo, art, tlo - erst["tlo"], jetzt)
            return
        verschleiss_vorher = any(m_.get("art") == "verschleiss" and int(m_.get("T", -9)) == w for m_ in lw["messungen"])
        self._lw_messung(s, w, tlo, art or "gleich", mm, jetzt)
        gesamt = tlo - erst["tlo"]
        if art == "aufbau":
            text = ("⚠️ T%d ist %s mm länger als bei der letzten Messung – Alu-Aufbau an der Spitze? Kündigt oft einen "
                    "Bruch an (läuft weiter, Halt ab %s mm)" % (w, _mm(mm), _mm(LAENGE_HALT_MM)))
            self.laengen_warnung = {"zeit": jetzt, "T": w, "mm": round(mm, 3), "text": text}
            self._melden(text)
        elif art == "verschleiss":
            text = ("⚠️ T%d ist insgesamt %s mm kürzer als beim Start – Verschleiß (läuft weiter, Halt erst ab %s mm "
                    "insgesamt oder %s mm Sprung)" % (w, _mm(gesamt), _mm(LAENGE_HALT_MM), _mm(grenze)))
            if not verschleiss_vorher:                         # once per chain, not at every measurement
                self.laengen_warnung = {"zeit": jetzt, "T": w, "mm": round(gesamt, 3), "text": text}
            self._melden(text)
        elif art == "hinweis":
            self._melden("ℹ️ T%d nachgemessen: %s mm kürzer als zuletzt, %s seit dem Start (läuft weiter, Halt ab %s mm "
                         "Sprung)" % (w, _mm(mm), _mm(gesamt), _mm(grenze)))
        else:
            self._melden("📏 T%d nachgemessen: gleich lang wie zuletzt (%+.3f mm, seit dem Start %+.3f mm)" % (w, mm, gesamt))

    # -------------------------------------------------------------------- Ausgabe
    def frisch(self, max_s=3.0):
        return self.zustand == "verbunden" and time.time() - self.stand < max_s

    def abfrage(self):
        """Dasselbe JSON wie /config/scripts/carvera_abfrage.py, damit HA es hier abholen kann."""
        e = {"zustand": "unbekannt", "zustand_roh": None, "erreichbar": False, "belegt": False, "abfrage_aus": False,
             "firmware": self.firmware, "fehler": None, "gemessen_ms": 0, "rundruf_gehoert": bool(self.rundruf),
             "rundruf_roh": (self.rundruf or {}).get("text") or (self.rundruf or {}).get("roh"), "stand_alt": False, "stand_alter_s": None,
             "quelle": "vibemill", "vibemill_verbindung": self.zustand}
        if self.frisch(5.0):
            e.update(self.status)
            e.update(erreichbar=True, stand_alter_s=round(time.time() - self.stand, 1))
        elif self.zustand == "gestoppt":
            e.update(zustand="vibemill getrennt", erreichbar=bool(self.rundruf), belegt=bool(self.rundruf and not self.rundruf.get("frei")))
        elif self.zustand == "belegt":
            e.update(zustand="Controller verbunden", erreichbar=True, belegt=True)
        elif self.zustand == "aus":
            e.update(zustand="aus", fehler="kein Rundruf")
        else:
            e.update(zustand="keine Antwort", fehler=self.fehler or self.zustand)
        return e

    def kurz(self):
        """For the UI and the run comparison: connection state and the key points of the status."""
        s = self.status if self.frisch(5.0) else {}
        return {"verbindung": self.zustand, "seit": self.seit, "firmware": self.firmware, "fehler": self.fehler,
                "frisch": self.frisch(5.0), "alter_s": round(time.time() - self.stand, 1) if self.stand else None,
                "zustand": s.get("zustand"), "zeile": s.get("auftrag_zeilen"), "prozent": s.get("auftrag_prozent"),
                "sekunden": s.get("auftrag_sekunden"), "werkzeug": s.get("werkzeug"), "werkzeug_ziel": s.get("werkzeug_ziel"),
                "x": s.get("werkstueck_x"), "y": s.get("werkstueck_y"), "z": s.get("werkstueck_z"),
                "a": s.get("werkstueck_a"), "achse4": self.achse4() if s else None,
                "spindel": s.get("spindel"), "vorschub": s.get("vorschub"), "laser": s.get("laser_modus"),
                "halt": s.get("halt_grund_text"), "auftrag_laeuft": s.get("auftrag_laeuft"),
                "halt_grund": s.get("halt_grund"), "halt_handlung": s.get("halt_grund_handlung"),
                "motor_alarm": s.get("motor_alarm"),              # Axis: power cycle only, no unlock
                "fw_fehler": self.fw_fehler_jetzt(),
                "belegt": belegung(), "geliehen": bool(getattr(self, "_geliehen", None) and self._geliehen.is_set()),
                "meldungen": self.meldungen[-8:]}

    def fw_fehler_jetzt(self):
        """The firmware error messages for the current alarm (only during an alarm, only those of the last 30 min)."""
        s = self.status if self.frisch(5.0) else {}
        if s.get("zustand_roh") != "Alarm":
            return []
        out = [x["text"] for x in self.fw_fehler if time.time() - x["zeit"] < FW_FEHLER_ALTER_S][-3:]
        m = motor_sperre(self)                    # the motor alarm stays until a power cycle clears it
        if m and not any(" motor alarm" in x for x in out):
            out = [m["text"]] + out[-2:]
        return out


VERBINDUNG = None


def starten():
    """At server start, not in test mode (the PC must not take the single connection away from the container)."""
    global VERBINDUNG
    if os.environ.get("VIBEMILL_TESTBETRIEB") == "1" or os.environ.get("VIBEMILL_OHNE_FRAESE") == "1":
        return None
    VERBINDUNG = Verbindung()
    VERBINDUNG.start()
    hochladen.fremde_verbindung = _fuer_hochladen
    return VERBINDUNG


def _fuer_hochladen():
    v = VERBINDUNG
    if v is None:
        return None
    # An upload once borrowed the connection in the middle of tower probing, so the measurement lost the status and aborted. Now via the broker: an upload occupies the mill itself or waits ("busy" -> later).
    try:
        marke = belegen("hochladen", "Hochladen %s" % (hochladen.AKTUELL or "über die App"))
    except Belegt as ex:
        raise hochladen.Fehler("%s – Hochladen danach" % ex)
    f = v.leihen(marke=marke)
    if f is None:
        freigeben(marke)
        return None
    schliessen = f.schliessen

    def schliessen_und_freigeben():
        try:
            schliessen()
        finally:
            freigeben(marke)
    f.schliessen = schliessen_und_freigeben
    z = (v.status or {}).get("zustand_roh") or "?"
    return f, v.rundruf or {"name": "", "ip": "", "port": 0, "roh": ""}, z


def maschine_fuer_lauf():
    """Status in the format of ha.kurz()['maschine'] (for lauf.ha_abgleich), or None without a fresh connection."""
    v = VERBINDUNG
    if v is None or not v.frisch(3.0):
        return None
    s = v.status
    return {"erreichbar": True, "belegt": False, "auftrag_laeuft": s.get("auftrag_laeuft"), "zeile": s.get("auftrag_zeilen"),
            "prozent": s.get("auftrag_prozent"), "sekunden": s.get("auftrag_sekunden"), "werkzeug": s.get("werkzeug"),
            "werkzeug_ziel": s.get("werkzeug_ziel"), "halt": s.get("halt_grund_text"), "zustand": s.get("zustand"),
            "x": s.get("werkstueck_x"), "y": s.get("werkstueck_y"), "z": s.get("werkstueck_z"),
            "stand": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(v.stand)) + "+00:00", "quelle": "vibemill"}

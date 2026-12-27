"""Position uncertain → reference run first.

A "cancel" in the middle of a cut (Z about -15), followed a minute later by a restart with "Re-probe", made the first move of the start, G90 G53 G0 Z-3, run into the upper limit switch ("ALARM: Hard limit +Z"). The mill was off in Z by at least 3.17 mm.

Firmware (MakeraInc/CarveraFirmware): `abort` (Player.cpp abort_command) clears the queue and resets the position from the motor steps (Robot.cpp: after an abrupt abort, current_position is not equal to machine_position). The exact cause is not proven; all that is certain is that the position was wrong afterwards.

So the position counts as uncertain:
- after every abort during which something was running in the mill (steuerung.abbrechen: program, probing, board check, home);
- after a real fault (alarm outside z_null.HARMLOS: collision, limit switch, motor error, emergency stop ...).

This is stored in APP_DATEN/referenz.json, which survives a restart of vibemill. Until a reference run is finished (the status loop saw "Referenzfahrt" and then "Bereit", or Home in vibemill completed), no job, no probing and no move with G53 starts. Home then sends $H right away, without first moving to a height: the firmware lifts Z first (Endstops.cpp, home_z_first, default true) and searches for the switch, instead of driving to a target computed from the wrong position. That target is what once ran into the limit switch.
"""
import json
import os
import threading
import time

DATEI = None                   # Tests setzen eine eigene Datei; sonst APP_DATEN/referenz.json
_lock = threading.Lock()


def _datei():
    from . import mappen
    return DATEI or mappen.APP_DATEN / "referenz.json"


def _lesen():
    try:
        r = json.loads(_datei().read_text(encoding="utf-8"))
        return r if isinstance(r, dict) and r.get("seit") else None
    except (OSError, ValueError):
        return None


def merken(grund, t=None):
    """Position is now uncertain (grund: "abort in the middle of a run", "alarm 'hard limit'" ...)."""
    t = float(t if t is not None else time.time())
    r = {"seit": t, "zeit": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)), "grund": str(grund)[:200]}
    p = _datei()
    with _lock:
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(r, ensure_ascii=False), encoding="utf-8")
            tmp.replace(p)
        except OSError:
            pass                 # saving must never disturb the abort or the reading of the status line
    return r


def erledigt():
    """Reference run finished: the position is valid again."""
    with _lock:
        try:
            os.remove(_datei())
        except OSError:
            pass


def offen(v=None):
    """Is the position uncertain? → {seit, zeit, grund} or None. If the connection has seen a finished reference run since then (Referenzfahrt → Bereit, also from the Makera app or MDI), it is resolved."""
    r = _lesen()
    if r is None:
        return None
    fertig = float(getattr(v, "home_fertig_t", 0.0) or 0.0) if v is not None else 0.0
    if fertig > float(r["seit"]):
        erledigt()
        return None
    return r


def text(r):
    uhr = str(r.get("zeit") or "")[11:16]
    return ("Erst Referenzfahrt: seit %s%s weiß die Fräse ihre Lage nicht sicher. Tippe „Referenzfahrt“"
            % (r.get("grund") or "einem Abbruch", " (%s)" % uhr if uhr else ""))


def pruefen(v=None):
    """RuntimeError while the position is uncertain (before every move with G53, every probing, every start)."""
    r = offen(v)
    if r is not None:
        raise RuntimeError(text(r))

# -*- coding: utf-8 -*-
"""Adopt Z0 instead of probing again.

The files of a folder run one after another on the same board, which is never moved. Previously every start probed Z again (buffer M495: insert probe, probe the probing spot, remove probe). That costs a probe change per file and ~2 min, and adds a 0.01-0.02 mm jump between two files. Now the start may adopt the Z0 of the previous file: G10 L2 (X/Y only), M493.2 T-1, M220 S100, play. The mill asks for the first tool via M6 and measures it (TLO as usual).

Why this holds (firmware MakeraInc/CarveraFirmware, Robot.cpp G10 and ATCHandler.cpp):
- Z0 depends only on G54 Z and the reference length ref_tool_mz (the tool at the last G10 … Z, after M495 the probe). Both change only together, on G10 with Z (M495, probing the towers, "Z0 here" in the Makera app), and are stored in EEPROM.
- M6 only measures the TLO of the new tool (M493.1: TLO = cur - ref); G54 Z and ref stay.
- vibemill reads G54 Z from every status line without its own command: MPos Z - WPos Z - TLO (WPos 4, TLO 3 decimals).

The position is valid until the board is changed. Previously it only applied to the start right after, at most 12 h, and a restart of vibemill or an abort deleted it.
- It is stored (z0.json, survives restarts) once the program of a run started via the start dialog is running, i.e. after probing, and once more on "done". An abort after that costs nothing. Board-check runs also probe Z at the probing spot and pass it on.
- It ends only with the event "board changed" (brett_geaendert), which appears in the history:
  - the user taps "🔄 Board moved";
  - a job of another folder or clamping starts (gestartet);
  - the counter-check of a board check deviates (brettcheck).
  If G54 Z differs from the stored value (someone reset Z), nothing is adopted. This is logged, and the next run stores the new position.
- Restart, new start, age, manual halt, hood, soft limit switch, foreign connection and jobs without vibemill no longer matter. What shifts Z0 meanwhile is shown by the G54 Z check (±0.003).
- Real faults since probing are never silently ignored: collision, hard limit switch, emergency stop, motor fault, spindle blocked, homing failed, unknown alarm, mill power off. Then "♻️ Adopt Z" is no longer the default, only a button with warning and confirmation (z0_trotz).
- It is also offered only for the same folder and clamping and the same probing spot in machine coordinates (±0.05 mm), when the mill has just reported "Ready" and G54 Z matches. The file itself must also be free of: G10, G92, G38.x, M495, M480, G55…, $H.
- For the file that adopts: no board check and no height map, not rotated, no 3D touch probe. Laser first is allowed (verified in the firmware): M321 calls M6T8888 on the Air, the laser module is measured at the probe like a tool (TLO = cur_tool_mz - ref_tool_mz), then G92.5 only sets the fixed laser_module_offset from the config; G54 Z and ref_tool_mz stay. In laser mode this offset is in WPos, though, so g54z() is then considered unreadable; comparison happens only after M322 (G92.1).
  4th axis (app/achse4.py): the probing spot is the fixed point of the module, Z0 is the rotation axis.
History per folder: APP_DATEN/hoehe/<folder>/lage.jsonl. Kinds: angetastet, uebernommen, fertig, stoerung, z0_anders, brett_geaendert, each with values. The user can always choose "📍 Probe again".
"""
import json
import math
import re
import time

from . import carvera, mappen

G54_TOL = 0.003             # mm: WPos comes with 4, the TLO with 3 decimals
STELLE_TOL = 0.05           # mm: dieselbe Antaststelle in Maschinenkoordinaten
# Hold reasons (carvera.HALT_GRUENDE) for which the position stays valid: nothing moved and no steps were lost
HARMLOS = {1, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 26}
# Commands with which a file itself changes zero point, reference or datum (comments removed beforehand)
_KOMMENTAR = re.compile(rb"\([^)\r\n]*\)|;[^\r\n]*")
_NULLPUNKT = re.compile(rb"(?i)(G0*10|G0*92(?:\.\d)?|G0*38\.\d|G5[5-9](?:\.\d)?|M495|M480|\$H)(?![\d])")


def _datei():
    return mappen.APP_DATEN / "z0.json"


def g54z(s):
    """G54 Z (minus G92) from a parsed status line: MPos Z - WPos Z - TLO, or None. In laser mode (status L: first value 1) None: G92.5 puts the laser module offset on WPos (Laser.cpp, Robot.cpp setLaserOffset)."""
    if s.get("laser_modus"):
        return None
    try:
        return round(float(s["maschine_z"]) - float(s["werkstueck_z"]) - float(s["werkzeug_laengenkorrektur"]), 4)
    except (KeyError, TypeError, ValueError):
        return None


def stelle_name(blatt):
    """"Tower 3" from z_probe "Tower 3 X 125.2 / Y 162.8 (planned area) …" (vibemill CAM), otherwise ""."""
    m = re.match(r"\s*(.+?)\s+X\s*-?\d", str((blatt or {}).get("z_probe") or ""))
    return m.group(1) if m else ""


def nullpunkt_befehl(daten):
    """Does the file itself change zero point, reference or datum? Returns the first such word ("G10") or ""."""
    m = _NULLPUNKT.search(_KOMMENTAR.sub(b"", daten))
    return m.group(1).decode("ascii", "replace").upper() if m else ""


def _lesen():
    try:
        return json.loads(_datei().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _uhr(t):
    return time.strftime("%H:%M", time.localtime(t))


# ------------------------------------------------------------------------------------------ Verlauf
def _verlauf_datei(mid):
    name = str(mid or "").replace("\\", "/").strip("/").split("/")[-1]
    if not name or name in (".", ".."):
        return None
    return mappen.APP_DATEN / "hoehe" / name / "lage.jsonl"


def _verlauf(mid, art, **werte):
    """Record an event of this folder's position, so it is traceable when probing, adopting and board changes happened and why. Write errors never block anything."""
    f = _verlauf_datei(mid)
    if f is None:
        return
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        e = {"zeit": time.strftime("%Y-%m-%d %H:%M:%S"), "t": round(time.time(), 3), "art": art, "mappe": mid}
        e.update({k: v for k, v in werte.items() if v is not None})
        with open(f, "a", encoding="utf-8") as h:
            h.write(json.dumps(e, ensure_ascii=False) + "\n")
    except OSError:
        pass


def verlauf_lesen(mid, n=50):
    f = _verlauf_datei(mid)
    try:
        z = f.read_text(encoding="utf-8").splitlines() if f else []
    except OSError:
        return []
    out = []
    for x in z[-n:]:
        try:
            out.append(json.loads(x))
        except ValueError:
            continue
    return out


def geaendert_seit(mid, t0):
    """Was the board of this folder changed since t0 (event brett_geaendert)? Returns the reason or "" (brettcheck)."""
    for e in reversed(verlauf_lesen(mid, 500)):
        if float(e.get("t") or 0) <= t0:
            break
        if e.get("art") == "brett_geaendert":
            return "%s (%s)" % (e.get("grund") or "Brett geändert", str(e.get("zeit", ""))[11:16])
    return ""


# ------------------------------------------------------------------------------------------ Ereignisse
def brett_geaendert(mid, grund, von="nutzer"):
    """Event "board changed": the position of this folder ends (Z0, and brettcheck no longer uses the height map).
    From: user (🔄 in the app), start (another job), messung (board-check counter-check). Returns {"ok", "war"}."""
    r = _lesen()
    war = r if r and r.get("mappe") == mid else None
    _verlauf(mid, "brett_geaendert", grund=str(grund), von=von, g54z=(war or {}).get("g54z"),
             quelle=((war or {}).get("quelle") or {}).get("datei"))
    if war:
        try:
            _datei().unlink()
        except OSError:
            pass
    return {"ok": True, "war": bool(war)}


def gestartet(mid, datei, aufspannung=None):
    """Every start (lauf.starten). A job of another folder or clamping means another board or different clamping, so the board is changed. A start with the same clamping leaves the position in place."""
    r = _lesen()
    if not r or not r.get("mappe"):
        return
    if r["mappe"] != mid:
        brett_geaendert(r["mappe"], "%s aus %s gestartet (andere Mappe)" % (datei, str(mid).split("/")[-1]), "start")
    elif aufspannung and (r.get("aufspannung") or "-") != (aufspannung or "-"):
        brett_geaendert(mid, "%s gestartet: Aufspannung %s statt %s" % (datei, aufspannung, r.get("aufspannung") or "-"),
                        "start")


def stoerung_melden(text, t=None):
    """carvera: alarm with a hold reason outside HARMLOS. Note it on the stored position so it survives a restart of vibemill; the next adoption then needs the user's explicit yes."""
    t = time.time() if t is None else t
    r = _lesen()
    if not r:
        return
    alt = r.get("stoerung") or {}
    if alt.get("text") == text and t - float(alt.get("t") or 0) < 300:
        return
    r["stoerung"] = {"t": t, "text": text}
    mappen._schreiben(_datei(), r)
    _verlauf(r.get("mappe"), "stoerung", text=text)


def _stoerung(r, v, t0):
    """Real fault since t0? Returns text or "" (stored in z0.json, in this session from carvera, power from HA)."""
    from . import brettcheck
    st = r.get("stoerung") or {}
    if float(st.get("t") or 0) > t0:
        return "%s (%s)" % (st.get("text") or "Alarm", _uhr(float(st["t"])))
    t = float(getattr(v, "stoerung_t", 0.0) or 0.0) if v is not None else 0.0
    if t > t0:
        return "%s (%s)" % (getattr(v, "stoerung", "") or "Alarm", _uhr(t))
    return brettcheck._strom_seit(t0)


# ------------------------------------------------------------------------------------------ Angebot beim Start
class Warten(str):
    """Reason from angebot that resolves itself shortly: status slightly old, mill still changing tools or moving, connection briefly gone. This decides nothing about the board. The app shows "⏳", refetches the start plan as soon as the mill reports "Ready", and then adopts as usual (otherwise only "📍 Probe again" and "🔄 Board moved" were offered, with no way to choose the right option)."""


def angebot(mid, d, stelle_mcs, v, jetzt=None):
    """May this start adopt Z0 of the stored position? Returns (angebot, grund). angebot = {datei, quelle, g54z, alter_min, stelle, warnung?} or None; grund is empty if there was nothing to adopt in this folder.
    warnung: real fault since probing - then only on the user's explicit yes (steuerung z0_trotz).
    d = entry of the file in the folder, stelle_mcs = probing spot of this start in machine coordinates."""
    r = _lesen()
    if not r or r.get("mappe") != mid:
        return None, ""
    jetzt = time.time() if jetzt is None else jetzt
    q = r.get("quelle") or {}
    try:
        t_quelle, t_start = float(q["t"]), float(r["t_start"])
        g_alt, s_alt = float(r["g54z"]), [float(x) for x in r["stelle_mcs"][:2]]
    except (KeyError, TypeError, ValueError):
        return None, "das Gemerkte ist unvollständig"
    if (r.get("aufspannung") or "-") != (d.get("aufspannung") or "-"):
        return None, "andere Aufspannung"
    if stelle_mcs is None:
        return None, "Antaststelle unbekannt"
    anders = math.hypot(stelle_mcs[0] - s_alt[0], stelle_mcs[1] - s_alt[1]) > STELLE_TOL
    if v is None:
        return None, Warten("vibemill ist gerade nicht mit der Fräse verbunden")
    s = v.status if v.frisch(3.0) else None
    if not s:
        return None, Warten("der Status der Fräse ist gerade nicht frisch (G54 Z noch nicht prüfbar)")
    if s.get("zustand_roh") != "Idle" or s.get("auftrag_laeuft"):
        return None, Warten("die Fräse meldet „%s“%s statt „Bereit“ (G54 Z noch nicht prüfbar)"
                            % (s.get("zustand") or s.get("zustand_roh") or "?",
                               ", Auftrag läuft" if s.get("auftrag_laeuft") else ""))
    g = g54z(s)
    if g is None:
        return None, Warten("die Fräse ist noch im Lasermodus (G54 Z erst nach M322 prüfbar)" if s.get("laser_modus")
                            else "G54 Z gerade nicht lesbar")
    if abs(g - g_alt) > G54_TOL:
        if (r.get("z0_anders") or {}).get("g54z") != g:          # einmal je Wert in den Verlauf
            r["z0_anders"] = {"g54z": g, "t": jetzt}
            mappen._schreiben(_datei(), r)
            _verlauf(mid, "z0_anders", g54z=g, gemerkt=g_alt, quelle=q.get("datei"))
        return None, "Z0 hat sich geändert (G54 Z %.3f statt %.3f mm)" % (g, g_alt)
    w = {"datei": r.get("datei", ""), "quelle": q, "g54z": g, "alter_min": int(round((jetzt - t_quelle) / 60.0)),
         "stelle": q.get("stelle") or ""}
    warn = []
    if anders:      # Basic rule: later jobs are based on the first probing - if the sheet names another one
        w["andere_stelle"] = True       # Spot: ask the user (steuerung blocks it if milling has happened there since)
        name = stelle_name(d.get("blatt")) or "X %.1f / Y %.1f" % tuple(stelle_mcs[:2])
        warn.append("diese Datei will an %s antasten, die Lage ist von %s – nur übernehmen, wenn sie auf dasselbe Z0 "
                    "gerechnet ist" % (name, q.get("stelle") or "anderer Stelle"))
    st = _stoerung(r, v, t_start)
    if st:
        warn.append("seit dem Antasten: " + st)
    if warn:
        w["warnung"] = "; ".join(warn)
    return w, ""


def lage(mid, aufspannung):
    """Stored position of this folder and clamping (z0.json) or None. If one exists, vibemill probes again only on "📍 Probe again" (as long as a board is in place, the first probing applies)."""
    r = _lesen()
    if not r or r.get("mappe") != mid or (r.get("aufspannung") or "-") != (aufspannung or "-"):
        return None
    q = r.get("quelle") or {}
    return {"datei": q.get("datei") or r.get("datei") or "", "stelle": q.get("stelle") or "", "t": q.get("t"),
            "g54z": r.get("g54z"), "stoerung": (r.get("stoerung") or {}).get("text")}


def text(w):
    q = w["quelle"]
    return ("♻️ Z von %s übernommen (%s%s) – Brett seitdem nicht bewegt? Keine Probe, kein Antasten%s"
            % (q.get("datei") or "?", (q["stelle"] + ", ") if q.get("stelle") else "", _uhr(float(q["t"])),
               " – trotz %s" % w["warnung"] if w.get("warnung") else ""))


# ------------------------------------------------------------------------------------------ Merken im Lauf
def lauf_info(p, daten, jetzt=None, brettcheck=False):
    """What the run carries over for Z0 (lauf.bereitlegen), or None if this start may not pass anything on.
    p = start plan, daten = the started .nc (bytes). brettcheck: the board-check run probes Z at the probing spot like any other (it just cannot adopt, since the probe is already mounted)."""
    z = p.get("z0") or {}
    if not z.get("stelle_mcs") or not (z.get("moeglich") or (brettcheck and not z.get("uebernommen"))):
        return None
    jetzt = time.time() if jetzt is None else jetzt
    von = z.get("von") if z.get("uebernommen") else None
    info = {"t_start": jetzt, "stelle_mcs": z["stelle_mcs"], "aufspannung": p.get("aufspannung") or "-",
            "quelle": dict(von["quelle"]) if von else {"datei": p["datei"], "t": jetzt, "stelle": z.get("stelle") or ""},
            "g54z": von["g54z"] if von else None, "nullpunkt_befehl": nullpunkt_befehl(daten)}
    if von and von.get("warnung"):
        info["trotz"] = von["warnung"]
    fl = z.get("flaeche") or {}
    if not von and fl.get("ok"):         # probed again on the surface planned since then (z0_flaeche)
        info["flaeche"] = {"von": fl["von"], "z": fl["z"]}
    return info


def merken(z, fertig=False):
    """Remember the position of this run: once its program is running (probing done, lauf._z0_angetastet) and again at "done" (lauf._z0_merken). Returns the remembered position (dict) or None. The caller holds lauf._lock; this only reads state and writes a file.
    Nothing is remembered if there was a fault in this run, if the file itself sets Z, or if G54 Z differs from the adopted value."""
    info = z.get("z0")
    if not info or info.get("nullpunkt_befehl"):
        return None
    v = carvera.VERBINDUNG
    if v is None:
        return None
    t0 = float(info["t_start"])
    if float(getattr(v, "stoerung_t", 0.0) or 0.0) > t0:
        return None
    s = v.status if v.frisch(3.0) else None
    if not s or (fertig and (s.get("auftrag_laeuft") or s.get("zustand_roh") != "Idle")):
        return None
    g = g54z(s)
    if g is None or (info.get("g54z") is not None and abs(g - float(info["g54z"])) > G54_TOL):
        return None
    alt = _lesen() or {}
    neu_angetastet = info.get("g54z") is None
    r = {"mappe": z.get("mappe"), "datei": z.get("datei"), "t_start": t0, "t_ende": time.time() if fertig else None,
         "g54z": g, "stelle_mcs": info["stelle_mcs"], "aufspannung": info.get("aufspannung") or "-",
         "quelle": info["quelle"], "zeit": time.strftime("%Y-%m-%d %H:%M:%S"), "bestaetigt": bool(fertig)}
    if not neu_angetastet and alt.get("mappe") == r["mappe"] and alt.get("stoerung") and not info.get("trotz"):
        r["stoerung"] = alt["stoerung"]                     # Fault not skipped: it stays recorded
    gleich = (alt.get("mappe") == r["mappe"] and alt.get("datei") == r["datei"]
              and float(alt.get("t_start") or 0) == t0 and alt.get("bestaetigt") == r["bestaetigt"])
    mappen._schreiben(_datei(), r)
    if not gleich:
        q = info["quelle"]
        art = "fertig" if fertig else "angetastet" if neu_angetastet else "uebernommen"
        _verlauf(r["mappe"], art, datei=r["datei"], g54z=g, stelle=q.get("stelle") or None,
                 stelle_mcs=info["stelle_mcs"], aufspannung=r["aufspannung"],
                 von=None if neu_angetastet else q.get("datei"), trotz=info.get("trotz"), flaeche=info.get("flaeche"))
    return r


def nachtragen(mid, datei):
    """Remember the position of the last job afterwards, if its run did not provide one (started before this feature existed).
    Only if exactly this file was the last run, the mill now reports a fresh "Ready", and the file itself sets no Z. Probe location and clamping come from the start plan, G54 Z from now. Moves nothing, sends nothing."""
    from . import lauf, steuerung
    z = lauf._z
    if z.get("mappe") != mid or z.get("datei") != datei or z.get("status") not in ("fertig", "frei"):
        raise RuntimeError("%s ist nicht der zuletzt gelaufene Job (Lauf: %s, %s)" % (datei, z.get("datei"), z.get("status")))
    v = carvera.VERBINDUNG
    s = v.status if v is not None and v.frisch(3.0) else None
    if not s or s.get("zustand_roh") != "Idle" or s.get("auftrag_laeuft"):
        raise RuntimeError("die Fräse meldet nicht frisch „Bereit“")
    g = g54z(s)
    p = steuerung.startplan(mid, datei, neu_antasten=True)
    zz = p.get("z0") or {}
    if g is None or not zz.get("stelle_mcs"):
        raise RuntimeError("G54 Z oder Antaststelle nicht bestimmbar")
    if nullpunkt_befehl(open(p["nc"], "rb").read()):
        raise RuntimeError("die Datei setzt selbst Z")
    t0 = float(z.get("gestartet_um") or time.time())
    q = {"datei": datei, "t": t0, "stelle": zz.get("stelle") or ""}
    r = {"mappe": mid, "datei": datei, "t_start": t0, "t_ende": time.time(), "g54z": g, "stelle_mcs": zz["stelle_mcs"],
         "aufspannung": p.get("aufspannung") or "-", "quelle": q, "zeit": time.strftime("%Y-%m-%d %H:%M:%S"),
         "bestaetigt": True, "nachgetragen": True}
    mappen._schreiben(_datei(), r)
    _verlauf(mid, "angetastet", datei=datei, g54z=g, stelle=q["stelle"] or None, stelle_mcs=zz["stelle_mcs"],
             aufspannung=r["aufspannung"], nachgetragen=True)
    return r


def lauf_fertig(z):
    """lauf.ha_abgleich reports "done": confirm the position. Returns the remembered position (dict) or None."""
    return merken(z, fertig=True)

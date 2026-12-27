# -*- coding: utf-8 -*-
"""The running milling job in real time: which file, where in the program, when the next tool change comes.

During a run the mill itself is connected to the Makera app (only ONE connection, N03); vibemill therefore does not query it. The position in the program is a time model (bahn.py), anchored to what is known for sure:
- Start: the user taps "File started", or Home Assistant reports "running" while a file is ready.
- Tool change: the mill stops at every M6 (power drops, HA reports "stopped"). When it runs again afterwards, vibemill sets the clock exactly to the point after that change. Every change thus re-calibrates the estimate.
- "I am here": the user moves the time slider to the spot they see and taps the button.
The state is the same on all devices (iPad, phone, PC) and survives a server restart.
"""
import datetime as dt
import json
import os
import threading
import time
import urllib.parse
from pathlib import Path

from . import archiv, bahn, carvera, ha, mappen, start, z_null

# in the container: VIBEMILL_APP_DATEN (volume); on a PC as before ~/.vibemill/app_lauf.json
DATEI = (Path(os.environ["VIBEMILL_APP_DATEN"]) / "lauf.json" if os.environ.get("VIBEMILL_APP_DATEN")
         else Path.home() / ".vibemill" / "app_lauf.json")
VORWARNUNG_S = 120.0
WECHSEL_FENSTER_S = 600.0       # if the mill is stopped within 10 min before/after a planned M6, it counts as a change
# Pause of the mill (suspend: ⏸ in vibemill or M600 in the file, dust-extraction stops): raw state / German
PAUSE_ROH, PAUSE_DE = ("Pause", "Suspend"), ("Pause", "Unterbrochen")

_lock = threading.Lock()
_z = {"mappe": "", "datei": "", "status": "frei", "anker_wand": 0.0, "anker_t": 0.0, "t_pause": 0.0,
      "wechsel": None, "ha_lief": None, "meldungen": [], "aktualisiert": 0.0,
      "gemeldet": "", "gepusht": []}      # Start ans Fräsarchiv gemeldet (mappe|datei); Telegram-Hinweise schon raus


def _laden():
    try:
        _z.update(json.loads(DATEI.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass


def _speichern():
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    DATEI.write_text(json.dumps(_z, ensure_ascii=False), encoding="utf-8")


_laden()


def _info():
    if not _z["mappe"] or not _z["datei"]:
        return None
    try:
        if _z.get("nc"):                    # started copy with different lines (height map)
            return bahn.lesen(_z["nc"])
        return bahn.lesen(mappen.nc_pfad(_z["mappe"], _z["datei"]))
    except (KeyError, OSError):
        return None


_stopps_merk = {}


def _absaugstopp(zeile):
    """Is the mill stopped at an M600 of the running file? First M600 from the reported line on (the report can only lag behind) → {zeile, text}, text from the comment before it ("(ABSAUGEN 3/11 …)"), otherwise "Absaugstopp n/N". None: no M600 left from there, so the user tapped ⏸ themselves."""
    import re
    try:
        pfad = Path(_z["nc"]) if _z.get("nc") else mappen.nc_pfad(_z["mappe"], _z["datei"])
        st = pfad.stat()
    except (KeyError, OSError, TypeError):
        return None
    schl = (str(pfad), st.st_mtime, st.st_size)
    if _stopps_merk.get("schl") != schl:
        stopps, vorher = [], []
        with open(pfad, encoding="utf-8", errors="replace") as f:
            for nr, zeile_ in enumerate(f, 1):
                code = re.sub(r"\(.*?\)|;.*", "", zeile_).strip()
                if re.match(r"^(N\d+\s*)?M600(?![.\d])", code, re.I):
                    k = next((c for c in reversed(vorher) if c), "")
                    stopps.append((nr, k))
                m = re.search(r"\((.*?)\)", zeile_)
                vorher = (vorher + [m.group(1).strip() if m else ""])[-6:]
        _stopps_merk.update(schl=schl, stopps=stopps)
    stopps = _stopps_merk["stopps"]
    z = int(zeile or 0)
    for i, (nr, k) in enumerate(stopps):
        if nr >= z - 2:
            return {"zeile": nr, "text": k or "Absaugstopp %d/%d" % (i + 1, len(stopps))}
    return None


def _pausiert():
    """Does the mill currently report pause? None without a fresh status."""
    v = carvera.VERBINDUNG
    if v is None or not v.frisch(10.0):
        return None
    return (v.status or {}).get("zustand_roh") in PAUSE_ROH


def _melden(text, art="info"):
    _z["meldungen"] = (_z["meldungen"] + [{"zeit": time.time(), "text": text, "art": art}])[-30:]


def jetzt_t(info=None):
    if _z["status"] == "laeuft":
        t = _z["anker_t"] + (time.time() - _z["anker_wand"])
    else:
        t = _z["t_pause"]
    if info:
        t = min(t, info["dauer_s"])
    return max(0.0, t)


def bereitlegen(mid, datei, nc=None, z0=None, aufspannung=None, mdf=None):
    """z0: what this run may pass on to the following files of the same setup (z_null.lauf_info), only when started through the start dialog (steuerung.starten, brettcheck). aufspannung: for "board changed" (z_null.gestartet). mdf: depth into the spoilboard from the start plan, for the check after touch-off (_mdf_wache)."""
    with _lock:
        mappen.nc_pfad(mid, datei)
        _z.update({"mappe": mid, "datei": datei, "status": "bereit", "anker_t": 0.0, "t_pause": 0.0,
                   "wechsel": None, "gemeldet": "", "t_genau": 0.0, "nc": str(nc) if nc else None, "z0": z0,
                   "aufspannung": aufspannung or (z0 or {}).get("aufspannung"), "mdf": dict(mdf) if mdf else None})
        _melden("Bereit: %s" % datei)
        _speichern()
        return zustand()


def starten(t=0.0, wand=None, sofort=False):
    """"Started" (the user pressed Start in the Makera app). The mill then probes and levels and asks for the first tool before the program runs (a long job once stood at line 10 after 106 s). So "Started" only arms the clock (status "gestartet"). It starts running as soon as the mill reports a program line, the spindle starts (power socket) or the user taps "Running now" (sofort=True)."""
    with _lock:
        if not _z["datei"]:
            raise RuntimeError("Erst eine Datei bereitlegen")
        # Different folder or setup = board changed; otherwise the position is kept (it was forgotten before)
        try:
            z_null.gestartet(_z["mappe"], _z["datei"], _z.get("aufspannung"))
        except Exception as ex:  # noqa: BLE001 - nie den Start aufhalten
            _melden("Lage nicht geprüft: %s" % ex, "warnung")
        if sofort:
            _z.update({"status": "laeuft", "anker_wand": wand or time.time(), "anker_t": float(t), "wechsel": None,
                       "t_genau": 0.0})
            _melden("Läuft: %s ab %s" % (_z["datei"], _uhr(float(t))))
        else:
            _z.update({"status": "gestartet", "anker_t": 0.0, "t_pause": 0.0, "wechsel": None, "gemeldet": "",
                       "t_genau": 0.0, "gestartet_um": time.time()})
            _melden("Gestartet: %s – wartet auf den Programmbeginn (Antasten, Leveling, erstes Werkzeug)" % _z["datei"])
        _start_ans_archiv()
        _speichern()
        return zustand()


def hier_bin_ich(t):
    with _lock:
        if _z["status"] == "laeuft":
            _z.update({"anker_wand": time.time(), "anker_t": float(t)})
        else:
            _z["t_pause"] = float(t)
        _melden("Abgeglichen auf %s" % _uhr(t))
        _speichern()
        return zustand()


def beenden():
    with _lock:
        if _z["status"] in ("laeuft", "pause", "gestartet"):
            _zange_merken(jetzt_t(_info()))
        _z.update({"status": "frei", "wechsel": None})
        _melden("Lauf beendet")
        _speichern()
        return zustand()


def _uhr(s):
    s = int(round(s))
    return "%d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)


def _naechster_wechsel(info, t):
    for e in info["ereignisse"]:
        if e["art"] == "wechsel" and e["t"] > t - 1.0 and e["t"] > 0.5:
            return e
    return None


_bits_cache = {"mappe": None, "zeit": 0.0, "bits": {}, "danach": {}, "erledigt": {}, "m": None}
_bits_lock = threading.Lock()      # OOM loop: only ONE thread rereads the folder, the others use the old state


def _bit(T):
    """Cutter T of the running folder (name, dose, etikett); cached for one minute, mappe() reads over the NAS."""
    c = _bits_cache
    if (c["mappe"] != _z["mappe"] or time.time() - c["zeit"] > 60) and _bits_lock.acquire(blocking=False):
      try:
        try:
            try:
                offen = [{"mappe": l["zuordnung"]["mappe"], "datei": l["zuordnung"].get("datei"), "lauf": l.get("lauf")}
                         for l in archiv.offene().get("laeufe", []) if l.get("zuordnung")]
            except Exception:  # noqa: BLE001 - Fräsarchiv nicht erreichbar
                offen = []
            m = mappen.mappe(_z["mappe"], offen)
            bits = {int(b.get("t", -1)): b for b in m["bits"]}
            danach = {d["datei"]: (d.get("blatt") or {}).get("danach", "") for d in m["dateien"]}
            # done = milled (also an older version), unless this version ran badly (like istFertig in app.js)
            erledigt = {d["datei"]: bool(d.get("gefraest")) and not (d["gefraest"]["aktuell"] and d["gefraest"]["ergebnis"] == "schlecht")
                        for d in m["dateien"]}
        except (KeyError, OSError, ValueError):
            bits, danach, erledigt, m = {}, {}, {}, None
        c.update(mappe=_z["mappe"], zeit=time.time(), bits=bits, danach=danach, erledigt=erledigt, m=m)
      finally:
        _bits_lock.release()
    if c["mappe"] != _z["mappe"]:
        return None                    # is another thread currently reading the new folder
    return c["bits"].get(int(T))


def _bit_text(T):
    if int(T) == bahn.TASTER_3D_T:
        return "3D-Taster (Werkzeug 9999)"
    if int(T) == bahn.LASER_T:
        return "Lasermodul (Werkzeug 8888)"
    if int(T) == bahn.PROBE_T:
        return "Probe (Werkzeug 0, zum Z-Antasten)"
    b = _bit(T)
    if not b:
        return "T%d" % T
    return "T%d %s, %s Dose – „%s“" % (T, b.get("name", ""), (b.get("dose") or "?").upper(), b.get("etikett", ""))


def _bit_kurz(T):
    """Brief for the app (the old text was too wordy): "T1 Spiral-O 2 × 12", "Laser", "Probe"; the app shows the dose color as a dot (_bit_dose). Telegram keeps _bit_text with the label."""
    if int(T) == bahn.LASER_T:
        return "Laser"
    if int(T) == bahn.PROBE_T:
        return "Probe"
    if int(T) == bahn.TASTER_3D_T:
        return "3D-Taster"
    b = _bit(T) if _z["mappe"] else None
    if not b:
        return "T%d" % T
    return "T%d %s" % (T, str(b.get("name", "")).replace("Makera ", "", 1))


def _bit_dose(T):
    b = _bit(T) if _z["mappe"] and int(T) not in (bahn.LASER_T, bahn.PROBE_T, bahn.TASTER_3D_T) else None
    return (b or {}).get("dose", "")


# Collet. The 6 mm collet is for the Spiral-O 6 × 22, all other cutters use 1/8″. Every file begins with the probe (tool 0) in the 1/8″ collet, because the probe has to touch off first; it switches to 6 mm only when the cutter comes. The collet of the last cutter of a run is stored (_z["zange"]): if 6 mm is still fitted afterwards, the probe announces "collet 1/8″" at the next start.
ZANGE_WERK = 3.175          # from the factory 1/8″ (W06); also the shank of the probe


def _schaft(T):
    """Shank of tool T in mm (fraeser.toml). Probe: 1/8″. Laser: None, since it does not count for the collet. Cutters
    without a catalog entry: 1/8″, like almost all."""
    if int(T) == bahn.PROBE_T:
        return ZANGE_WERK
    if int(T) in (bahn.LASER_T, bahn.TASTER_3D_T):      # 3D probe: shank not recorded yet
        return None
    try:
        return float((_bit(T) or {}).get("schaft") or ZANGE_WERK)
    except (TypeError, ValueError):
        return ZANGE_WERK


def zange_name(s):
    return {3.175: "1/8″", 6.0: "6 mm", 6.35: "1/4″"}.get(round(float(s), 3), "%g mm" % float(s))


def _zange_vor(info, t):
    """Shank of the collet that is mounted before program time t: the last cutter before it; before the first, that of the probe."""
    s = None
    for e in (info or {}).get("ereignisse", []):
        if e["art"] == "wechsel" and e["t"] < t - 0.5:
            s = _schaft(e["T"]) or s
    return s or ZANGE_WERK


def _zange_tausch(info, T, t):
    """Name of the collet ("6 mm") if tool T needs a different one at the change at program time t, otherwise "".
    The probe at the start is compared with the collet still mounted from the last run."""
    neu = _schaft(T)
    if neu is None:
        return ""
    vorher = _zange_vor(info, t)
    if int(T) == bahn.PROBE_T and not any(e["art"] == "wechsel" and e["t"] < t - 0.5 and _schaft(e["T"])
                                          for e in (info or {}).get("ereignisse", [])):
        vorher = float(_z.get("zange") or ZANGE_WERK)
    return zange_name(neu) if abs(neu - vorher) > 0.01 else ""


def _t_wechsel(info, T, t):
    """Program time of the planned change to T that is closest to t (the mill only reports the target)."""
    ws = [e["t"] for e in (info or {}).get("ereignisse", []) if e["art"] == "wechsel" and int(e["T"]) == int(T)]
    return min(ws, key=lambda x: abs(x - t)) if ws else t


def _mit_zange(text, zange):
    return "Spannzange %s + %s" % (zange, text) if zange else text


def _zange_merken(t=None):
    """After the run (finished or ended), remember the collet of the last cutter up to t."""
    info = _info()
    if info:
        _z["zange"] = _zange_vor(info, (info["dauer_s"] + 1.0) if t is None else t + 1.0)


_ha_zuletzt = {"daten": None, "zeit": 0.0}


def ha_veroeffentlichen(z=None):
    """Publish the run as sensor.vibemill_lauf in Home Assistant (REST state, for dashboards). Only on change or every
    minute; HA forgets it on restart, and the app then writes it again by itself."""
    z = z or zustand()
    w, n = z.get("wechsel_jetzt"), z.get("naechster_wechsel")
    zustand_ha = "wechsel" if w else z.get("status", "frei")

    def bit(T):
        b = _bit(T) or {}
        return {"name": b.get("name", ""), "dose": b.get("dose", ""), "etikett": b.get("etikett", "")}
    attr = {"friendly_name": "vibemill Lauf", "icon": "mdi:cog-transfer" if w else "mdi:router",
            "mappe": z.get("mappe", ""), "datei": z.get("datei", ""), "stand": z.get("uhr", ""),
            "dauer_min": round(z["dauer_s"] / 60, 1) if z.get("dauer_s") else None,
            "rest_min": round(z["rest_s"] / 60, 1) if z.get("rest_s") is not None else None,
            "fertig_um": z.get("fertig_um", ""), "genau": bool(z.get("genau")),
            "wechsel_jetzt": w["text"] if w else "", "wechsel_t": w["T"] if w else None,
            "wechsel_dose": bit(w["T"])["dose"] if w else "", "wechsel_zange": (w or {}).get("zange", ""),
            "naechster_wechsel": n["text"] if n else "", "naechster_t": n["T"] if n else None,
            "naechster_dose": bit(n["T"])["dose"] if n else "", "naechster_zange": (n or {}).get("zange", ""),
            "naechster_in_min": round(n["in_s"] / 60, 1) if n else None,
            "naechster_bald": bool(n and n.get("bald")), "quelle": "vibemill-App",
            "job_nr": (z.get("job") or {}).get("nr"), "jobs_gesamt": (z.get("job") or {}).get("gesamt"),
            "naechster_job": (z.get("naechster_job") or {}).get("datei", ""),
            "naechster_job_nr": (z.get("naechster_job") or {}).get("nr"),
            "naechster_job_werkzeug": (z.get("naechster_job") or {}).get("werkzeug_text", "")}
    attr["instanz"] = INSTANZ
    daten = {"state": zustand_ha, "attributes": attr}
    vergleich = json.dumps({k: v for k, v in attr.items() if k not in ("stand", "rest_min", "fertig_um",
                                                                     "naechster_in_min")} | {"s": zustand_ha})
    if vergleich == _ha_zuletzt["daten"] and time.time() - _ha_zuletzt["zeit"] < 60:
        return
    if not _darf_veroeffentlichen(zustand_ha):
        return
    ha.zustand_setzen("sensor.vibemill_lauf", daten)
    _ha_zuletzt.update(daten=vergleich, zeit=time.time())


# If two apps run (PC and container `vibemill`), only one writes to HA: the one with a run beats the one without ("free");
# otherwise the current one keeps the sensor until it has been silent for 3 min.
INSTANZ = os.environ.get("VIBEMILL_INSTANZ") or "%s:%s" % (__import__("socket").gethostname(),
                                                           os.environ.get("VIBEMILL_PORT", "8090"))


def _darf_veroeffentlichen(mein_zustand):
    try:
        alt = ha._http("/api/states/sensor.vibemill_lauf")
    except Exception:  # noqa: BLE001 - gibt es noch nicht
        return True
    andere = (alt.get("attributes") or {}).get("instanz")
    if not andere or andere == INSTANZ:
        return True
    # last_reported: also when the other instance writes unchanged again (last_updated would stay put)
    zuletzt = max(_zeit_aus(alt.get("last_reported")) or 0, _zeit_aus(alt.get("last_updated")) or 0)
    frisch = time.time() - zuletzt < 180
    if not frisch:
        return True
    return mein_zustand != "frei" and alt.get("state") == "frei"


def ha_abgleich():
    """Called regularly: reads HA 'running' and switches start/pause/change."""
    k = ha.kurz()
    if k["laeuft"] is None:
        return
    with _lock:
        info = _info()
        # Real time from the persistent connection (app/carvera.py), otherwise the HA query (every 30 s)
        m = carvera.maschine_fuer_lauf() or k.get("maschine") or {}
        frisch = (time.time() - (_zeit_aus(m.get("stand")) or 0)) < 120
        # HA keeps the last attributes even when the mill is off: only trust them if the mill is reachable and idle
        if (info is not None and frisch and m.get("erreichbar") and not m.get("belegt") and m.get("auftrag_laeuft")
                and m.get("zeile")):
            # exact: the mill reports the program line (only when no app is connected)
            stand = _zeit_aus(m.get("stand")) or time.time()
            t = bahn.zeile_zu_zeit(info, int(m["zeile"]))
            # The reported line lags (e.g. line 10506 reported while the position put the head at line 10676,
            # shortly before the end of the laser part; it only jumps about 1100 lines every 1.5–2 min). Where the head really is
            # is told by the position from the same query: the nearest point of the path around the reported line.
            t_lage = _t_aus_lage(info, int(m["zeile"]), m.get("x"), m.get("y"), m.get("z"))
            if t_lage is not None:
                t = t_lage
            if _z["status"] not in ("laeuft", "pause", "gestartet"):
                _start_ans_archiv()
            # Progress: last program line per file,
            # for ⛓ normal_beendet and "continue from checkpoint"; lauf.json is written here every second anyway
            _z["fortschritt"] = {"mappe": _z["mappe"], "datei": _z["datei"], "zeile": int(m["zeile"]),
                                 "prozent": m.get("prozent"), "zeit": time.time()}
            if m.get("zustand") == "Werkzeugwechsel":
                # The mill is waiting for a tool (also the laser module): the clock stops at this line
                if _z["status"] != "pause" or abs((_z.get("t_pause") or 0) - t) > 1:
                    _melden("Fräse wartet bei Zeile %s auf %s" % (m["zeile"], _bit_text(int(float(m.get("werkzeug_ziel") or 0)))), "wechsel")
                _z.update({"status": "pause", "t_pause": t, "wechsel": None, "genau": True, "ha_lief": True, "t_genau": t})
                _speichern()
                return
            if m.get("zustand") in PAUSE_DE:
                # M600 dust-extraction stop or ⏸: the clock stops at this line until "▶ Continue"
                if _z["status"] != "pause" or abs((_z.get("t_pause") or 0) - t) > 1:
                    _melden("Fräse wartet (Pause) bei Zeile %s – in vibemill ▶ Weiter" % m["zeile"], "warnung")
                _z.update({"status": "pause", "t_pause": t, "wechsel": None, "genau": True, "ha_lief": True, "t_genau": t})
                _speichern()
                return
            neu = _z["status"] != "laeuft" or abs(jetzt_t(info) - (t + time.time() - stand)) > 20
            _z.update({"status": "laeuft", "anker_wand": stand, "anker_t": t, "wechsel": None, "genau": True,
                       "ha_lief": True, "t_genau": t})
            if neu:
                _melden("Abgleich über die Fräse: Zeile %s (%s)" % (m["zeile"], _uhr(t)))
            _speichern()
            return
        _z["genau"] = False
        # When the mill itself reports its state (no Makera app connected), that state takes precedence over any rule of thumb.
        # Once a job ended 8 min after the planned T1 change and counted as a tool change under the 10-min rule;
        # Telegram sent "Change now" although the mill reported "Ready".
        maschine = info is not None and frisch and m.get("erreichbar") and not m.get("belegt") and bool(m.get("zustand"))
        t_letzt = max(jetzt_t(info), _z.get("t_genau") or 0.0) if info is not None else 0.0
        if (maschine and not m.get("auftrag_laeuft") and m.get("zustand") != "Werkzeugwechsel"
                and _z["status"] in ("laeuft", "pause") and t_letzt >= info["dauer_s"] - WECHSEL_FENSTER_S):
            _z.update({"status": "fertig", "wechsel": None, "t_pause": info["dauer_s"], "ha_lief": k["laeuft"]})
            _melden("Datei fertig: %s (Fräse meldet %s)" % (_z["datei"], m.get("zustand")), "fertig")
            _gefraest_merken()
            _z0_merken()
            _zange_merken()
            _speichern()
            return
        lief = _z.get("ha_lief")
        _z["ha_lief"] = k["laeuft"]
        if lief is None or lief == k["laeuft"] or info is None:
            _speichern()
            return
        seit = _zeit_aus(k.get("seit")) or time.time()
        if k["laeuft"]:
            if _z["status"] in ("bereit", "gestartet") and not (frisch and m.get("erreichbar") and not m.get("belegt")):
                # Without a program line (Makera app connected), HA only sees the spindle through the power socket. Probing,
                # leveling and lasering draw little power: so the clock starts at the first milling, not at 0.
                t0 = _t_spindel(info)
                _z.update({"status": "laeuft", "anker_wand": seit, "anker_t": t0})
                _melden("Spindel läuft (Steckdose) – %s ab %s" % (_z["datei"], _uhr(t0)))
                _start_ans_archiv()
            elif _z["status"] == "pause":
                w = _z.get("wechsel")
                if w:
                    _z.update({"anker_t": w["t"] + bahn.WECHSEL_S, "anker_wand": seit})
                    _melden("Weiter nach Werkzeugwechsel T%d" % w["T"])
                else:
                    _z.update({"anker_t": _z["t_pause"], "anker_wand": seit})
                    _melden("Läuft wieder")
                _z.update({"status": "laeuft", "wechsel": None})
        else:
            if _z["status"] == "laeuft":
                t = jetzt_t(info)
                _z.update({"status": "pause", "t_pause": t})
                w = _naechster_wechsel(info, t - WECHSEL_FENSTER_S)
                if maschine:
                    # A tool change is shown by zustand() directly from the mill; otherwise it is standing still (pause, alarm …)
                    if m.get("zustand") != "Werkzeugwechsel":
                        _melden("Fräse steht bei %s (Fräse meldet %s)" % (_uhr(t), m.get("zustand")), "warnung")
                elif w and abs(w["t"] - t) <= WECHSEL_FENSTER_S:
                    _z["wechsel"] = w
                    _z["t_pause"] = w["t"]
                    _melden("Werkzeugwechsel jetzt: %s" % _bit_text(w["T"]), "wechsel")
                elif t >= info["dauer_s"] - WECHSEL_FENSTER_S:
                    _z["status"] = "fertig"
                    _melden("Datei fertig: %s" % _z["datei"], "fertig")
                    _gefraest_merken()
                    _z0_merken()
                    _zange_merken()
                else:
                    _melden("Fräse steht (Home Assistant) bei %s" % _uhr(t), "warnung")
        _speichern()


SUCH_ZEILEN = 6000          # how far (forward and back) the reported line may deviate from the real position
_lage_merk = {"key": None, "t": None}


def _t_aus_lage(info, zeile, x, y, z):
    """Program time at the point of the path nearest to the reported head position (work coordinates),
    searched in the segments of lines zeile−SUCH_ZEILEN … zeile+SUCH_ZEILEN. On equal distance the point
    near the reported line wins. None if nothing is closer than 1 mm."""
    try:
        x, y, z = float(x), float(y), float(z)
    except (TypeError, ValueError):
        return None
    key = (info.get("sha256"), zeile, round(x, 3), round(y, 3), round(z, 3))
    if _lage_merk["key"] == key:
        return _lage_merk["t"]
    import bisect
    zl, xs, ys, zs, ts = info["_zeile"], info["_x"], info["_y"], info["_z"], info["_t"]
    lo, hi = bisect.bisect_left(zl, max(0, zeile - SUCH_ZEILEN)), min(len(zl), bisect.bisect_right(zl, zeile + SUCH_ZEILEN))
    best = None
    for s in range(lo, hi):
        ax, ay, az = xs[s], ys[s], zs[s]
        dx, dy, dz = xs[s + 1] - ax, ys[s + 1] - ay, zs[s + 1] - az
        l2 = dx * dx + dy * dy + dz * dz
        u = 0.0 if l2 <= 0 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy + (z - az) * dz) / l2))
        d2 = (x - ax - u * dx) ** 2 + (y - ay - u * dy) ** 2 + (z - az - u * dz) ** 2
        nah = abs(zl[s] - zeile)
        if best is None or d2 < best[0] - 1e-6 or (abs(d2 - best[0]) <= 1e-6 and nah < best[3]):
            best = (d2, s, u, nah)
    t = None
    if best and best[0] <= 1.0:
        _, s, u, _ = best
        t = float(ts[s] + u * (ts[s + 1] - ts[s]))
    _lage_merk.update(key=key, t=t)
    return t


def _t_spindel(info):
    """Program time at which the file first mills with the spindle (not rapid, not laser)."""
    art, wz, ts = info["_art"], info["_wz"], info["_t"]
    for i in range(len(art)):
        if art[i] == 1 and wz[i] not in (0, bahn.LASER_T):
            return float(ts[i])
    return 0.0


def _zeit_aus(iso):
    if not iso:
        return None
    try:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def zustand():
    info = _info()
    t = jetzt_t(info)
    out = {k: v for k, v in _z.items() if k != "meldungen"}
    out["meldungen"] = _z["meldungen"][-10:]
    out["t"] = round(t, 1)
    out["uhr"] = _uhr(t)
    out["jetzt"] = time.time()
    # Job = file of the folder; which one it is and what comes after
    if _z["mappe"] and _z["datei"]:
        job, naechster, gesamt = start.stelle(_z["mappe"], _z["datei"])
        if job:
            out["job"] = {"nr": job["nr"], "gesamt": gesamt}
            out["naechster_job"] = ({"nr": naechster["nr"], "datei": naechster["datei"],
                                     "werkzeug_text": naechster["werkzeug_text"]} if naechster else None)
        # What is to be done after this file (setup sheet "after") when it is finished: shown live instead of as a
        # warning on the start page of the next job (it was confusing there)
        if _z["status"] == "fertig":
            _bit(0)                                            # fills the folder cache
            out["danach"] = _bits_cache["danach"].get(_z["datei"], "")
            # "Continue" = the next job still open, not simply the next file (the
            # banner once suggested B after A although B was already milled)
            erl = _bits_cache["erledigt"]
            if erl:
                alle = start.jobs(_z["mappe"])
                hier = next((i for i, j in enumerate(alle) if j["datei"] == _z["datei"]), -1)
                offen_j = [j for j in alle[hier + 1:] + alle[:max(hier, 0)] if j["datei"] != _z["datei"] and not erl.get(j["datei"])]
                out["naechster_job"] = ({"nr": offen_j[0]["nr"], "datei": offen_j[0]["datei"],
                                         "werkzeug_text": offen_j[0]["werkzeug_text"]} if offen_j else None)
        if job and _z["status"] in ("fertig", "gestartet", "laeuft", "pause"):     # then the app shows "Continue"/"after"
            _reihe_pruefen(out, _z["status"] == "fertig")
    if info:
        out["dauer_s"] = info["dauer_s"]
        out["rest_s"] = round(max(0.0, info["dauer_s"] - t), 1)
        out["fertig_um"] = (dt.datetime.now() + dt.timedelta(seconds=out["rest_s"])).strftime("%H:%M")
        w = _naechster_wechsel(info, t)
        if w:
            zg = _zange_tausch(info, w["T"], w["t"])
            out["naechster_wechsel"] = {"T": w["T"], "t": w["t"], "in_s": round(w["t"] - t, 1),
                                        "text": _mit_zange(_bit_text(w["T"]), zg), "kurz": _bit_kurz(w["T"]),
                                        "dose": _bit_dose(w["T"]), "zange": zg,
                                        "bald": _z["status"] == "laeuft" and 0 <= w["t"] - t <= VORWARNUNG_S}
        if _z["status"] == "pause" and _z.get("wechsel"):
            wz = _z["wechsel"]
            zg = _zange_tausch(info, wz["T"], wz["t"])
            out["wechsel_jetzt"] = {"T": wz["T"], "text": _mit_zange(_bit_text(wz["T"]), zg),
                                    "kurz": _bit_kurz(wz["T"]), "dose": _bit_dose(wz["T"]), "zange": zg}
    # The mill itself says "tool change" (sensor.carvera_abfrage, only without a connected Makera app): this always applies,
    # even where the time model knows no change. Once a laser job (no T number) was followed by T1 and the app stayed silent.
    w = _wechsel_laut_fraese()
    if w:
        if info and w.get("kurz") != "Werkzeug":                     # Target known (also 0 = probe)
            w["zange"] = _zange_tausch(info, w["T"], _t_wechsel(info, w["T"], t))
            w["text"] = _mit_zange(w["text"], w["zange"])
        out["wechsel_jetzt"] = w
        out.pop("naechster_wechsel", None)
    # 📷 Banner: the mill is milling, but no image arrives from the iPad anymore
    from . import zeitraffer
    zl = zeitraffer.stand_luecke()
    if zl["luecke"] and zl["mappe"] == _z["mappe"]:
        out["zeitraffer_luecke"] = zl["luecke"]
    return out


def _reihe_pruefen(out, fertig):
    """What comes next, checked against placeholders and order (once after 02 vibemill offered 04
    although 03 was not yet in the folder):
    - if a placeholder job (einrichten.json "ausstehend") blocks the next job, no "Continue", but out["wartet"]
    - only when finished: if a job is missing before it or one of the same side never ran, out["naechster_job"]["warnung"]
    - only when finished: if a still missing placeholder waits for exactly this file, out["rechnen"] (Telegram, mailbox)
    The running or just finished file counts as run (gefraest.json is written only afterwards)."""
    _bit(0)                                                    # fills the folder cache
    m, jetzt = _bits_cache.get("m"), _z["datei"]
    if not m or _bits_cache.get("mappe") != _z["mappe"]:
        return
    ph = [dict(p, offen=False, gelaufen=True) if p["datei"] == jetzt else
          dict(p, wartet_gelaufen=True) if p["wartet_auf"] == jetzt else p for p in m.get("platzhalter") or []]
    if fertig:
        out["rechnen"] = [p for p in ph if p["wartet_auf"] == jetzt and not p["da"] and p["offen"]]
    n = out.get("naechster_job")
    if not n:
        # after the last existing job: if a placeholder is still missing, the folder is not finished
        p = next((p for p in ph if p["offen"] and not p["da"]), None)
        if p:
            s = {"art": "ausstehend", **{k: p[k] for k in ("datei", "da", "wartet_auf", "grund", "sitzung", "wartet_gelaufen")}}
            out["wartet"] = dict(s, text=mappen.sperre_text(s))
        return
    s = mappen.sperre([], n["datei"], ph)
    if s:
        out["naechster_job"] = None
        out["wartet"] = s                    # datei, text (Telegram), da, wartet_auf, wartet_gelaufen (App knapp)
        return
    w = mappen.reihenfolge(dict(m, platzhalter=ph), n["datei"], {jetzt}) if fertig else []
    if w:
        n["warnung"] = "; ".join(x["text"] for x in w)


def _wechsel_laut_fraese():
    try:
        m = carvera.maschine_fuer_lauf() or (ha.kurz().get("maschine") or {})
    except Exception:  # noqa: BLE001
        return None
    frisch = (time.time() - (_zeit_aus(m.get("stand")) or 0)) < 120
    if not (frisch and m.get("erreichbar") and not m.get("belegt") and m.get("zustand") == "Werkzeugwechsel"):
        return None
    try:
        ziel = int(float(m.get("werkzeug_ziel")))
    except (TypeError, ValueError):
        return {"T": 0, "text": "Werkzeug laut Fräse", "kurz": "Werkzeug", "von": "fraese", "zeile": m.get("zeile")}
    w = {"T": ziel, "text": _bit_text(ziel) if _z["mappe"] else "T%d" % ziel, "kurz": _bit_kurz(ziel), "dose": _bit_dose(ziel), "von": "fraese",
         "zeile": m.get("zeile")}
    # Re-measuring (tool-breakage guard): the same tool as last in the run – it is already mounted, only confirm.
    # Inserting a fresh cutter here triggers the guard (longer than at start).
    v = carvera.VERBINDUNG
    try:
        if v is not None and _z["status"] in ("gestartet", "laeuft", "pause") and 1 <= ziel <= 999 \
                and v.laengen_vorher() == ziel:
            w["nachmessen"] = True
    except Exception:  # noqa: BLE001
        pass
    return w


def _gefraest_merken():
    """Remember the finished file for the ✓ in the jobs list (mappen.gefraest_merken), in the background like the archive."""
    mid, datei = _z["mappe"], _z["datei"]
    if not mid or not datei:
        return

    def los():
        try:
            mappen.gefraest_merken(mid, datei)
        except Exception:  # noqa: BLE001 - NAS weg: dann eben ohne ✓
            pass
    threading.Thread(target=los, daemon=True).start()


def _z0_merken():
    """Confirm the position of this run on "finished" (z_null). Caller holds _lock."""
    try:
        r = z_null.lauf_fertig(_z)
    except Exception as ex:  # noqa: BLE001 - nie den Lauf-Zustand stören
        r = None
        _melden("Z0 nicht gemerkt: %s" % ex, "warnung")
    if r:
        _melden("Z0 gemerkt: gilt für die folgenden Jobs dieser Aufspannung, bis das Brett geändert wird (G54 Z %.3f)"
                % r["g54z"])


def _mdf_wache():
    """[H16] After probing, before the first cut (at most 2 mm into the sacrificial board: the case
    nobody can see before the start). Real stock thickness at the probe point = G54 Z − MDF there (height map,
    mitte_abs + H). If the job would then go deeper than 2 mm into the MDF (thinner stock, stock forgotten, probed
    beside it), vibemill aborts, does not remember this probing, ends the position and says why. Once per run,
    as soon as the probe is gone: the mill requests the first tool or it is already mounted (tool > 0)."""
    from .. import opferplatte
    with _lock:
        m = _z.get("mdf")
        if not m or m.get("geprueft") or _z["status"] not in ("gestartet", "laeuft", "pause"):
            return
        v = carvera.VERBINDUNG
        s = v.status if v is not None and v.frisch(3.0) else None
        if not s:
            return
        roh = s.get("zustand_roh")
        try:
            w, ziel = float(s.get("werkzeug") or 0), float(s.get("werkzeug_ziel") or 0)
        except (TypeError, ValueError):
            return
        if not ((roh == "Tool" and ziel > 0) or (w > 0 and roh in ("Run", "Hold", "Pause"))):
            return                                   # Probe still attached (M495 first asks for tool 0)
        g = z_null.g54z(s)
        if g is None:
            return
        m["geprueft"] = True
        echt = g - (float(m["mitte_abs"]) + float(m["h0"]))
        tiefe = float(m["a"]) - echt
        m.update(brett=round(echt, 3), tiefe_echt=round(tiefe, 3))
        zahl = lambda x: ("%.2f" % x).replace(".", ",")
        if tiefe <= opferplatte.MDF_MAX_MM + 1e-6:
            _melden("Angetastet: Oberseite %s mm über der Opferplatte (geplant %s), bis %s mm in die MDF"
                    % (zahl(echt), zahl(float(m["dicke"])), zahl(max(0.0, tiefe))))
            _speichern()
            return
        text = ("Abgebrochen vor dem ersten Schnitt: an der Antaststelle liegt die Oberseite %s mm über der Opferplatte, "
                "geplant war ein %s mm dickes Brett. Damit ginge %s bis %s mm in die MDF, erlaubt sind höchstens %s. "
                "Brett vergessen, dünner als geplant oder daneben angetastet? Beim nächsten Start neu antasten."
                % (zahl(echt), zahl(float(m["dicke"])), _z["datei"], zahl(tiefe), zahl(opferplatte.MDF_MAX_MM)))
        _z["z0"] = None                              # do not remember this probing as a position
        mid, datei = _z["mappe"], _z["datei"]
        _melden(text, "warnung")
        _speichern()

    def halt():
        from . import steuerung
        try:
            steuerung.abbrechen()
        except Exception as ex:  # noqa: BLE001
            print("MDF-Wache: abbrechen ging nicht: %s" % ex, flush=True)
        try:
            z_null.brett_geaendert(mid, "Antastung passt nicht zur Höhenkarte (%s mm Brett statt %s)"
                                   % (zahl(echt), zahl(float(m["dicke"]))), "vibemill")
        except Exception:  # noqa: BLE001
            pass
        try:
            telegram_merken("mdf|%s|%d" % (datei, int(time.time())), text, "/#/live", mappe=mid)
        except Exception:  # noqa: BLE001
            pass
    threading.Thread(target=halt, daemon=True).start()


def _z0_angetastet():
    """Once the program runs, probing is over: remember the position right away, not only on "finished"
    (an abort afterwards should not cost it). Once per run."""
    with _lock:
        z0 = _z.get("z0")
        if not z0 or z0.get("gemerkt") or _z["status"] not in ("laeuft", "pause") or not _z.get("genau"):
            return
        try:
            r = z_null.merken(_z)
        except Exception as ex:  # noqa: BLE001
            r = None
            _melden("Z0 nicht gemerkt: %s" % ex, "warnung")
        if r:
            z0["gemerkt"] = True
            _melden("Z0 gemerkt (G54 Z %.3f): gilt für die folgenden Jobs dieser Aufspannung" % r["g54z"])
            _speichern()


def _start_ans_archiv():
    """Report the started file to the milling archive (archiv.start_melden), once per start, in the background: the NAS must
    never hold up the run state. Caller holds _lock."""
    mid, datei = _z["mappe"], _z["datei"]
    schluessel = "%s|%s" % (mid, datei)
    if not mid or not datei or _z.get("gemeldet") == schluessel:
        return
    _z["gemeldet"] = schluessel
    if mappen.ist_hand(mid):
        # Manual laser: the user's photo is in the G-code; no copy to the NAS (handlaser.py, privacy)
        _melden("Fräsarchiv: Laser von Hand wird nicht gemeldet (bleibt in vibemill)")
        return

    def los():
        try:
            e = archiv.start_melden(mid, datei)
            text, art = "Fräsarchiv: Start von %s gemeldet (SHA %s…)" % (datei, e["sha256"][:8]), "info"
        except Exception as ex:  # noqa: BLE001
            text, art = "Fräsarchiv: Start nicht gemeldet (%s)" % ex, "warnung"
        with _lock:
            _melden(text, art)
            _speichern()
    threading.Thread(target=los, daemon=True).start()


def hinweise(nur_merken=False):
    """Tool change in 2 min, change now and file finished are each sent once to the phone (Telegram bot via n8n).
    If a notice no longer applies (change done, alarm gone, next job ready, the job to compute handed in),
    it disappears from the chat after 30 s (_tg_aufraeumen).
    nur_merken: at server start treat the current state as already reported, send nothing twice."""
    if not archiv.telegram_an():
        return
    z = zustand()
    name = _z["datei"]
    neu = []
    w = z.get("naechster_wechsel")
    # Early warning only with real lead time ("Tool change in 0:32" once came 10–15 s before the change and looked
    # like a premature "Now"). Under one minute only "Change now" is sent, when the mill itself is waiting.
    if w and w.get("bald") and w.get("in_s", 0) >= 60:
        neu.append(("bald|%s|%s|%d" % (name, w["T"], int(w["t"])),
                    "⏳ Vorwarnung: in etwa %s Werkzeugwechsel auf %s\n%s – noch nicht wechseln, die Fräse hält von selbst an."
                    % (_uhr(w["in_s"]), w["text"], name)))
    wj = z.get("wechsel_jetzt")
    if wj:
        stelle = wj.get("zeile") if wj.get("von") == "fraese" else _z.get("t_pause")
        neu.append(("jetzt|%s|%s|%d" % (name, wj["T"], int(float(stelle or 0))),
                    "📏 Nachmessen: %s steckt schon – nicht tauschen, nur ✓ bestätigen\n%s misst die Länge (Werkzeugbruch-Wache)."
                    % (wj["text"], name) if wj.get("nachmessen") else
                    "🔧 Jetzt wechseln: %s\n%s steht am Werkzeugwechsel." % (wj["text"], name)))
    v = carvera.VERBINDUNG          # Alarm in the middle of a run (e.g. soft endstop, which showed only as a red light)
    st = (v.status or {}) if v is not None and v.frisch(10.0) else {}
    # 🔴 Tool-breakage guard: one message with the length first, instead of the general alarm
    la = getattr(v, "laengen_alarm", None) if v is not None else None
    la = la if la and time.time() - la["zeit"] < 1800 and _z["status"] in ("gestartet", "laeuft", "pause") else None
    if la:
        neu.append(("laenge|%s|%d|%d" % (name, la["T"], int(la["zeit"])),     # [A18] Chips before a new cutter
                    "%s\n%s – vibemill hat angehalten.\n👉 Fräser ansehen. Gebrochen: erst Hartmetall-Splitter im Werkstück"
                    " suchen und absaugen, dann neuer Fräser. In vibemill: 🔓 Entsperren, dann ■ Job abbrechen"
                    % (la["text"], name)))
    lw = getattr(v, "laengen_warnung", None) if v is not None else None      # ⚠️ longer: aluminum buildup (keeps running)
    if lw and time.time() - lw["zeit"] < 1800 and _z["status"] in ("gestartet", "laeuft", "pause"):
        neu.append(("lwarn|%s|%d|%d" % (name, lw["T"], int(lw["zeit"])), "%s\n%s" % (lw["text"], name)))
    if not la and st.get("zustand_roh") == "Alarm" and _z["status"] in ("gestartet", "laeuft", "pause"):
        fw = "; ".join(v.fw_fehler_jetzt()[-2:])
        strom = bool(st.get("motor_alarm")) or int(st.get("halt_grund") or 0) > 20    # do not offer $X
        neu.append(("alarm|%s|%d|%d" % (name, int(st.get("halt_grund") or 0), int(_z.get("anker_wand") or 0)),
                    "🚨 Alarm: %s\n%s%s\n👉 %s – %s"
                    % (st.get("halt_grund_text") or "?", name, " – " + fw if fw else "", st.get("halt_grund_handlung") or "",
                       "kein Entsperren; danach in vibemill ■ Job abbrechen" if strom
                       else "in vibemill: 🔓 Entsperren, dann ■ Job abbrechen")))
    # M600 in the file (dust-extraction stop): otherwise the mill stands unnoticed. A manual ⏸ reports nothing.
    if st.get("zustand_roh") in PAUSE_ROH and _z["status"] in ("gestartet", "laeuft", "pause"):
        stopp = _absaugstopp(st.get("auftrag_zeilen"))
        if stopp:
            neu.append(("steht|%s|%d" % (name, stopp["zeile"]),
                        "⏸ Fräse wartet: %s\n%s – absaugen oder ausblasen, dann in vibemill ▶ Weiter"
                        % (stopp["text"], name), "/#/live"))
    if _z["status"] == "fertig":
        job, n = z.get("job"), z.get("naechster_job")
        text = "✅ Job %s fertig: %s (%s)" % ("%d/%d" % (job["nr"], job["gesamt"]) if job else "", name,
                                            _z["mappe"].split("/")[-1])
        pfad = "/#/live"
        if n:
            text += "\nAls Nächstes: Job %d/%d %s – %s" % (n["nr"], job["gesamt"], n["datei"], n["werkzeug_text"])
            if n.get("warnung"):
                text += "\n⚠️ %s" % n["warnung"]
            pfad = "/#/start?mappe=%s&datei=%s" % (urllib.parse.quote(_z["mappe"], safe=""),
                                                   urllib.parse.quote(n["datei"], safe=""))
        elif z.get("wartet"):                    # Placeholder job still missing: no "Up next"
            text += "\n⏳ %s. Bis dahin startet vibemill keinen späteren Job." % z["wartet"]["text"]
            pfad = "/#/job?mappe=%s&datei=%s" % (urllib.parse.quote(_z["mappe"], safe=""),
                                                 urllib.parse.quote(z["wartet"]["datei"], safe=""))
        elif job:
            text += "\nDas war der letzte Job dieser Mappe. 🎉"
        neu.append(("fertig|%s|%d" % (name, int(_z.get("anker_wand") or 0)), text, pfad))
        # Measuring job finished, a placeholder waits for it: let the owner and the planning know
        # that Claude must compute now. The mailbox package is created exactly once (key as for Telegram).
        for p in z.get("rechnen") or []:
            schl = "rechnen|%s|%s|%d" % (name, p["datei"], int(_z.get("anker_wand") or 0))
            if schl in (_z.get("gepusht") or []):
                continue
            if p.get("auto"):
                # This must run in vibemill on the server, not on the Windows PC: vibemill
                # computes by itself on the compute server (app/nachrechnen.py); Claude is only notified if that fails. If it cannot be started at all (job folder not under Projects …), it goes to Claude as before.
                from . import nachrechnen
                grund = ""
                if not nur_merken:
                    st = nachrechnen.stand_von(_z["mappe"], p["datei"])
                    if not (st and st.get("zustand") in ("laeuft", "hochladen")):
                        try:
                            nachrechnen.starten(_z["mappe"], p["datei"], mess=name, von="lauf")
                        except Exception as ex:  # noqa: BLE001
                            grund = str(ex)
                if not grund:
                    neu.append((schl, "🧮 vibemill rechnet jetzt %s aus den Messwerten von %s (ein paar Minuten).\n"
                                      "Danach kommt er von selbst auf die Fräse." % (
                                          nachrechnen.titel_aus(_bits_cache.get("m"), p["datei"]), name)))
                    continue
                with _lock:
                    _melden("Nachrechnen %s nicht gestartet: %s – Claude muss rechnen" % (p["datei"], grund), "warnung")
            pid = "" if nur_merken else _rechnen_paket(_z["mappe"], name, p)
            neu.append((schl, "🧮 Jetzt muss Claude %s rechnen%s%s.\nSag es der Sitzung%s: Postfach %s" % (
                p["datei"], " – " + p["grund"] if p.get("grund") else "", " (Messwerte von %s sind da)" % name,
                " „%s“" % p["sitzung"] if p.get("sitzung") else "", pid or "– (Paket nicht angelegt)")))
    # Time-lapse gap (e.g. the tablet screen was off and no image arrived for hours): reported once per gap, then "back again"
    # as soon as an image arrives. Counts only while milling (app/zeitraffer.py), never during pause/M600/tool change.
    from . import zeitraffer
    zl = zeitraffer.stand_luecke()
    if zl["mappe"] and zl["mappe"] == _z["mappe"]:
        wo = "%s · %s" % (_z["mappe"].split("/")[-1], name)
        if zl["luecke"]:
            neu.append(("zrluecke|%d" % int(zl["luecke"]["seit"]), zl["luecke"]["text"] + "\n" + wo, "/#/live"))
        if zl["zurueck"]:
            neu.append(("zrda|%d" % int(zl["zurueck"]["seit"]), zl["zurueck"]["text"], "/#/live"))
    alarm = (st.get("zustand_roh") == "Alarm") if st else None       # None: no fresh status right now
    with _lock:
        gesendet = list(_z.get("gepusht") or [])
        tg = _z.setdefault("tg", {})
        for schluessel, text, *pfad in neu:
            if schluessel in gesendet:
                continue
            gesendet.append(schluessel)
            if not nur_merken:
                raus = archiv.telegram(text, *pfad, gemerkt=_tg_gemerkt(schluessel))
                if raus:
                    tg[schluessel] = {"ids": [], "seit": time.time(), "weg_ab": None, "mappe": _z["mappe"]}
                _melden(("Telegram: " if raus else "") + text.split("\n")[0])     # Telegram off (archive)
        anders = _tg_aufraeumen(tg, z, alarm, nur_merken)
        if gesendet != (_z.get("gepusht") or []) or anders:
            _z["gepusht"] = gesendet[-40:]
            _speichern()


TG_WEG_S = 30.0                 # how long a notice must have stopped applying before it disappears (no flicker)
TG_LOESCHBAR_S = 47 * 3600.0    # Telegram only deletes messages younger than 48 h


def _gilt_noch(k, z, alarm, e=None):
    """Does the Telegram notice with this key (structure: see hinweise) still apply? e: its entry in _z["tg"]
    (folder). Caller holds _lock."""
    t = k.split("|")
    if t[0] in ("rechnen", "nfehler") and len(t) == 4:
        # rechnen|messdatei|platzhalter|anker: until the job is delivered; if vibemill computes it itself and that fails,
        # nfehler|messdatei|platzhalter|versuch takes its place (until the next attempt or until the job exists)
        from . import nachrechnen
        st = nachrechnen.stand_von((e or {}).get("mappe"), t[2])
        if t[0] == "rechnen" and st and st["zustand"] == "fehler":
            return False
        if t[0] == "nfehler" and not (st and st["zustand"] == "fehler" and nachrechnen.versuch(st) == t[3]):
            return False
        m = _bits_cache.get("m")
        if not m or _bits_cache.get("mappe") != (e or {}).get("mappe"):
            return True                     # another folder is open: do not check over the NAS, rather leave it as is
        p = next((p for p in m.get("platzhalter") or [] if p.get("datei") == t[2]), None)
        return bool(p) and not p.get("da")
    if t[0] == "gerechnet" and len(t) == 4:  # gerechnet|messdatei|platzhalter|versuch: bis er startet, andere Mappe
        return _z["mappe"] == (e or {}).get("mappe") and not (
            _z["datei"] == t[2] and _z["status"] in ("gestartet", "laeuft", "pause", "fertig"))
    if t[0] == "mdf" and len(t) == 3:       # mdf|datei|zeit (_mdf_wache aborted): until the next start, at most 12 h
        return time.time() - float(t[2]) < 12 * 3600 and not (
            _z["datei"] == t[1] and _z["status"] in ("gestartet", "laeuft", "pause", "fertig"))
    if t[0] == "kette" and len(t) == 3:     # kette|seit|zeit (⛓ gestartet/angehalten/fertig): 12 h, dann weg
        return time.time() - float(t[2]) < 12 * 3600
    if t[0] in ("zrluecke", "zrda") and len(t) == 2:
        # Gap: until an image arrives again (across pauses and jobs of the folder); "back again": until the next
        # gap, so at most one time-lapse message is in the chat. Other folder: both removed.
        from . import zeitraffer
        zl = zeitraffer.stand_luecke()
        if not zl["mappe"] or zl["mappe"] != (e or {}).get("mappe"):
            return False
        if t[0] == "zrluecke":
            return bool(zl["luecke"]) and "%d" % int(zl["luecke"]["seit"]) == t[1]
        return not zl["luecke"] and bool(zl["zurueck"]) and "%d" % int(zl["zurueck"]["seit"]) == t[1]
    if len(t) < 3 or t[1] != _z["datei"]:
        return False
    s = _z["status"]
    lauf = s in ("gestartet", "laeuft", "pause")
    w, wj = z.get("naechster_wechsel"), z.get("wechsel_jetzt")
    if t[0] == "bald":              # bald|datei|T|t: until "change now" arrives or the change is over
        return lauf and not wj and bool(w) and t[2:4] == [str(w["T"]), "%d" % int(w["t"])]
    if t[0] == "steht":             # steht|datei|zeile: until the mill continues after the M600
        return lauf and _pausiert() is not False
    if t[0] == "jetzt":             # jetzt|datei|T|stelle: until the tool is in and the file continues
        return (bool(wj) and t[2] == str(wj["T"])) or (s == "pause" and not wj)
    if t[0] == "alarm":             # alarm|datei|grund|anker: until the alarm is gone; without a fresh status it stays
        return lauf and alarm is not False
    if t[0] in ("laenge", "lwarn"):  # laenge|datei|T|zeit (tool breakage watch, ⚠️ structure): until the job is over
        return lauf
    if t[0] == "fertig":            # fertig|datei|anker: until the next job is ready or the run has ended
        return s == "fertig" and t[-1] == "%d" % int(_z.get("anker_wand") or 0)
    return False


def _tg_aufraeumen(tg, z, alarm, nur_merken):
    """Notices that no longer apply disappear from Telegram, so the chat does not fill up with them. tg: key → {ids, seit, weg_ab}. Caller holds _lock. True if tg changed."""
    jetzt, weg, anders = time.time(), [], False
    for k in list(tg):
        e = tg[k]
        if jetzt - (e.get("seit") or 0) > TG_LOESCHBAR_S:
            del tg[k]
            anders = True
            continue
        if _gilt_noch(k, z, alarm, e):
            if e.get("weg_ab"):
                e["weg_ab"] = None
                anders = True
            continue
        if not e.get("weg_ab"):
            e["weg_ab"] = jetzt
            anders = True
            continue
        if nur_merken or jetzt - e["weg_ab"] < TG_WEG_S:
            continue
        if not e.get("ids") and jetzt - (e.get("seit") or 0) < 120:
            continue                                    # the number is still to come
        weg += e.get("ids") or []
        del tg[k]
        anders = True
    if weg:
        archiv.telegram_weg(weg)
        _melden("Telegram: " + ("1 alter Hinweis gelöscht" if len(weg) == 1 else "%d alte Hinweise gelöscht" % len(weg)))
    return anders


def telegram_merken(schluessel, text, pfad="/#/live", mappe=None):
    """Send a notice from another part of the app (nachrechnen) once per key and remember it like the app's own:
    it disappears as soon as _gilt_noch no longer lets it apply. mappe: what it belongs to (default: the run's folder).
    Also appears in the app's messages when Telegram is off."""
    an = archiv.telegram_an()
    with _lock:
        gesendet = list(_z.get("gepusht") or [])
        if schluessel in gesendet:
            return False
        _z["gepusht"] = (gesendet + [schluessel])[-40:]
        raus = bool(an and archiv.telegram(text, pfad, gemerkt=_tg_gemerkt(schluessel)))
        if raus:
            _z.setdefault("tg", {})[schluessel] = {"ids": [], "seit": time.time(), "weg_ab": None,
                                                    "mappe": mappe if mappe is not None else _z["mappe"]}
        _melden(("Telegram: " if raus else "") + text.split("\n")[0])
        _speichern()
    return True


def _tg_gemerkt(schluessel):
    """Store the number of the sent message for the key (archiv.telegram calls this in the background)."""
    def gemerkt(nr):
        if not nr:
            return
        with _lock:
            e = (_z.get("tg") or {}).get(schluessel)
            if e is None:                               # already no longer applies: removed right away
                archiv.telegram_weg([nr])
                return
            e["ids"] = (e.get("ids") or []) + [nr]
            _speichern()
    return gemerkt


def _rechnen_paket(mid, mess_datei, p):
    """Mailbox package "rechnen" for the planning session (feedback.rechnen_melden). ID or ""."""
    try:
        from . import feedback
        return feedback.rechnen_melden(mid, p["datei"], mess_datei, p.get("grund", ""), p.get("sitzung", ""))["id"]
    except Exception as ex:  # noqa: BLE001 - NAS weg: Telegram geht trotzdem raus
        _melden("Postfach-Paket für %s nicht angelegt: %s" % (p["datei"], ex))
        return ""


class Waechter(threading.Thread):
    """Fragt HA alle paar Sekunden, gleicht den Lauf ab und schickt Hinweise aufs Handy."""
    daemon = True

    def run(self):
        erst = True
        while True:
            try:
                ha_abgleich()
                _mdf_wache()                            # before remembering: a wrong probing does not become a position
                _z0_angetastet()
                try:
                    from . import kette
                    kette.wachen()                      # ⛓ next job starts by itself
                except Exception as ex:  # noqa: BLE001
                    print("Kette: %s" % ex, flush=True)
                try:
                    from . import zeitraffer
                    zeitraffer.wachen()                 # 📷 image gap while milling
                except Exception:  # noqa: BLE001 - NAS kurz weg: nächste Runde
                    pass
                if erst:
                    erst = False
                    hinweise(nur_merken=True)
                    # Server restarted while a file is running (HA confirms): still report the start
                    if _z["status"] in ("laeuft", "pause") and ha.kurz().get("laeuft"):
                        with _lock:
                            _start_ans_archiv()
                else:
                    hinweise()
                ha_veroeffentlichen()
            except Exception:  # noqa: BLE001 - HA kurz weg: nächster Versuch
                pass
            # every second with a persistent connection, otherwise at the pace of the HA polling
            time.sleep(1.0 if carvera.VERBINDUNG is not None and carvera.VERBINDUNG.frisch() else ha.ABFRAGE_S)

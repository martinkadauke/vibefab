# -*- coding: utf-8 -*-
"""Studio reporter (FRAESARCHIV.md): tells the milling archive which file the mill is running.

The Carvera is always started with Makera Studio on this laptop. While Studio is connected, the machine itself gives no file name, but Studio writes everything to its log:
    %APPDATA%\\\\MakeraStudio\\\\logs\\\\log_<start>.txt          (one file per Studio start)
    "__uploadFinishedOperations localFilePath : \\"<path>\\""  + "remoteFilePath: \\"/sd/gcodes/<file>.lz\\""  -> origin
    "Playing file: /sd/gcodes/<file>"                       -> start (also anew after an abort)
    "Normal info: Aborted by halt"                          -> abort
Studio keeps the content of the started file in %APPDATA%\\\\MakeraStudio\\\\GCodes\\\\<file> (matched with the machine by MD5 when selected).

The reporter runs every minute as the Windows task "vibemill\\\\Studio-Melder" (pythonw -m vibemill.studio) and
- appends every event to CNC/.fraes-history/studio.jsonl (Home Assistant reads it at the end of a run),
- stores the started file as CNC/.fraes-history/studio/<sha256>.nc (Home Assistant archives it from there),
- builds a folder at CNC/_bereit/<name> if none exists yet for this file (SHA-256) and the source file
  in the project folder is still the same: all .nc of the folder, the instructions (EINRICHTEN.md ...) and images alongside.
  Cutters, title and material come from <folder>/mappe.json (written by "vibemill bereit"). If it is missing, no cutters
  are assigned: vibemill forbids guessing them from prose or diameter. The PDF and Telegram then say so.
"""
import datetime as dt
import hashlib
import json
import os
import re
import sys
import traceback
from pathlib import Path

from . import pfade              # mappe (Markdown, Edge) erst beim Bauen laden: der Melder startet jede Minute
from .bereit import ANLEITUNGEN, BILDER, gleicher_ordner, name_aus, titel_aus  # noqa: F401 (titel_aus, name_aus: Tests)
from .hochladen import eintrag_fuer

_APP = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
_LOKAL = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
LOGS = Path(os.environ.get("VIBEMILL_STUDIO_LOGS") or _APP / "MakeraStudio" / "logs")
KOPIEN = Path(os.environ.get("VIBEMILL_STUDIO_GCODES") or _APP / "MakeraStudio" / "GCodes")
# State is NOT kept under AppData: Claude Desktop is an MSIX package and redirects writes of its child processes to AppData
# into the package cache (...\Packages\Claude_...\LocalCache\Local). A run from a Claude session and the
# Windows task would then see two different states, and the task would report everything twice.
STAND = Path(os.environ.get("VIBEMILL_STUDIO_STAND") or Path.home() / ".vibemill" / "studio_stand.json")
PROTOKOLL = STAND.with_name("studio.log")
_ALT = _LOKAL / "vibemill"           # the state used to live there; the task migrates it once
FRISCH_H = 12                    # read older starts (first run over old logs) only for the origin

_ZEILE = re.compile(r"^\S+\s*\|\s*(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)[^|]*\|[^|]*\|\s?(.*)$")
_HOCH_LOKAL = re.compile(r'__uploadFinishedOperations localFilePath :\s*"([^"]+)"')
_HOCH_ZIEL = re.compile(r'__uploadFinishedOperations remoteFilePath:\s*"([^"]+)"')
_START = re.compile(r' - Playing file: (/[^"]+?)(?:\\r)?(?:\\n)?"?\s*$')
_ABBRUCH = re.compile(r"Normal info: Aborted by halt")


def ereignisse_lesen(text, herkunft, offen=None):
    """Log lines -> events. herkunft (machine path -> {quelle, zeit}) is extended in the process.
    offen: localFilePath whose remoteFilePath line is still missing. Returns (events, offen)."""
    evs = []
    for zeile in text.splitlines():
        m = _ZEILE.match(zeile)
        if not m:
            continue
        zeit, msg = m.group(1), m.group(2)
        h = _HOCH_LOKAL.search(msg)
        if h:
            offen = h.group(1)
            continue
        h = _HOCH_ZIEL.search(msg)
        if h:
            ziel = h.group(1)[:-3] if h.group(1).endswith(".lz") else h.group(1)
            if offen:
                herkunft[ziel] = {"quelle": offen, "zeit": zeit}
            offen = None
            continue
        h = _START.search(msg)
        if h:
            evs.append({"zeit": zeit, "art": "gestartet", "maschine": h.group(1),
                        "quelle": herkunft.get(h.group(1), {}).get("quelle", "")})
            continue
        if _ABBRUCH.search(msg):
            evs.append({"zeit": zeit, "art": "abgebrochen"})
    return evs, offen


def _sha(pfad):
    return hashlib.sha256(Path(pfad).read_bytes()).hexdigest()


def _auftrag(ordner):
    try:
        return json.loads((Path(ordner) / "auftrag.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def mappe_mit(cnc, sha):
    """Folder (relative to CNC) that contains a file with this SHA-256: first _bereit, then the archive (newest)."""
    cnc = Path(cnc)
    for muster, rueckwaerts in (("_bereit/*/auftrag.json", False), ("[0-9][0-9][0-9][0-9]/[0-9][0-9]/*/auftrag.json", True)):
        try:
            treffer = sorted(cnc.glob(muster), reverse=rueckwaerts)
        except OSError:
            continue
        for aj in treffer:
            a = _auftrag(aj.parent)
            if a and any(d.get("sha256") == sha for d in a.get("dateien", [])):
                return aj.parent.relative_to(cnc).as_posix()
    return ""


def _mappe_bauen(quelle, cnc):
    """Folder built from the directory of the started file, with the same rules as "vibemill bereit" but without rejection:
    better a folder with gaps (the PDF and Telegram name them) than none."""
    from . import bereit, fraeser, mappe
    ordner = Path(quelle).parent
    b = bereit.pruefen(ordner, cnc=cnc)
    v = b["vorgabe"]
    ziel = Path(cnc) / "_bereit"
    basis = name = b["name"] or name_aus(titel_aus(None, quelle))
    ersetzen, i = False, 1
    while True:
        try:
            da = (ziel / name).exists()
        except OSError:
            da = True
        if not da:
            break
        a = bereit._auftrag(ziel / name)
        if a and gleicher_ordner(a.get("quelle"), ordner):
            ersetzen = True                                  # folder from the same directory, but with old files
            break
        i += 1
        name = "%s_%d" % (basis, i)
    kat = fraeser.katalog()
    r = mappe.erstellen(ordner, name, anleitung=b["anleitung"] or None, titel=b["titel"] or None,
                        material=v.get("material", ""),
                        beschreibung=v.get("beschreibung") or "Automatisch vom Studio-Melder gebaut, als Makera Studio "
                                                              "die Datei startete. Quelle: %s" % ordner,
                        bits={t: f for t, f in v.get("bits", {}).items() if f in kat}, ziel=ziel, ersetzen=ersetzen,
                        bilder=b["bilder"], quelle=pfade.anzeige(ordner), automatisch=True)
    return {"mappe": "_bereit/" + name, "mappe_neu": True, "warnungen": r["warnungen"]}


def _gestartet(e, kopien, cnc, bauen):
    datei = e["maschine"].rsplit("/", 1)[-1]
    r = {"datei": datei, "sha256": "", "kopie": "", "quelle_passt": False, "mappe": "", "mappe_neu": False,
         "fehler": ""}
    daten = None
    h = eintrag_fuer(cnc, e["maschine"])       # written by `vibemill hochladen` (N06): Studio has no copy
    if h:
        try:
            q = pfade.lokal(h["quelle"]).read_bytes()
            if hashlib.sha256(q).hexdigest() == h["sha256"]:
                daten = q
                if not e.get("quelle"):
                    e["quelle"] = h["quelle"]
        except OSError:
            pass
        if daten is None:                      # source changed since: the SHA of the file on the card applies
            r.update(sha256=h["sha256"], mappe=mappe_mit(cnc, h["sha256"]),
                     fehler="Quelle des Uploads fehlt oder ist geändert: %s" % h["quelle"])
            return r
    else:
        k = Path(kopien) / datei
        if not k.exists():
            r["fehler"] = "Studio-Kopie fehlt: %s" % k
            return r
        daten = k.read_bytes()
    sha = r["sha256"] = hashlib.sha256(daten).hexdigest()
    ablage = Path(cnc) / ".fraes-history" / "studio" / (sha + ".nc")
    if not ablage.exists():
        ablage.parent.mkdir(parents=True, exist_ok=True)
        tmp = ablage.with_suffix(".tmp")
        tmp.write_bytes(daten)
        os.replace(tmp, ablage)
    r["kopie"] = "studio/%s.nc" % sha
    try:
        r["quelle_passt"] = bool(e.get("quelle")) and _sha(e["quelle"]) == sha
    except OSError:
        pass
    r["mappe"] = mappe_mit(cnc, sha)
    if r["mappe"] or not bauen or not r["quelle_passt"]:
        return r
    try:
        r.update(_mappe_bauen(e["quelle"], cnc))
    except Exception as ex:  # noqa: BLE001 – eine kaputte Quelle darf den Melder nicht anhalten
        r["fehler"] = "Mappe nicht gebaut: %s" % ex
    return r


def melden(logs=None, kopien=None, cnc=None, stand=None, jetzt=None, bauen=True):
    """One pass: read new log lines, write events to studio.jsonl. Returns the events written."""
    logs, kopien, cnc = Path(logs or LOGS), Path(kopien or KOPIEN), Path(cnc or pfade.CNC)
    stand = Path(stand or STAND)
    jetzt = jetzt or dt.datetime.now()
    intern = cnc / ".fraes-history"
    if not (intern / "ARCHIV").exists():
        raise SystemExit("Fräsarchiv nicht erreichbar (%s/ARCHIV fehlt)" % intern)
    alt = _ALT / "studio_stand.json" if stand == STAND else None
    quelle_stand = stand if stand.exists() else (alt if alt and alt.exists() else None)
    st = json.loads(quelle_stand.read_text(encoding="utf-8")) if quelle_stand else {}
    versatz, herkunft, offen = st.get("versatz", {}), st.get("herkunft", {}), st.get("offen")
    neu = []
    for log in sorted(logs.glob("log_*.txt")) if logs.exists() else []:
        ab, groesse = versatz.get(log.name, 0), log.stat().st_size
        if ab > groesse:
            ab = 0
        if ab == groesse:
            continue
        with open(log, "rb") as f:
            f.seek(ab)
            roh = f.read()
        schluss = roh.rfind(b"\n")
        if schluss < 0:
            continue
        evs, offen = ereignisse_lesen(roh[:schluss + 1].decode("utf-8", "replace"), herkunft, offen)
        versatz[log.name] = ab + schluss + 1
        neu += evs
    aus = []
    for e in neu:
        t = dt.datetime.strptime(e["zeit"], "%Y-%m-%d %H:%M:%S")
        if jetzt - t > dt.timedelta(hours=FRISCH_H):
            continue
        e["zeit"] = t.astimezone().isoformat(timespec="seconds")
        if e["art"] == "gestartet":
            e.update(_gestartet(e, kopien, cnc, bauen))
        aus.append(e)
    if aus:
        with open(intern / "studio.jsonl", "a", encoding="utf-8", newline="\n") as f:
            for e in aus:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")
    stand.parent.mkdir(parents=True, exist_ok=True)
    tmp = stand.with_suffix(".tmp")
    tmp.write_text(json.dumps({"versatz": {k: v for k, v in versatz.items() if (logs / k).exists()},
                               "herkunft": herkunft, "offen": offen,
                               "gelesen": jetzt.isoformat(timespec="seconds")}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    os.replace(tmp, stand)
    if alt:                                                   # clean up the old location (AppData), own files only
        for p in (alt, _ALT / "studio.log", _ALT / "studio_stand.tmp"):
            try:
                p.unlink()
            except OSError:
                pass
        try:
            _ALT.rmdir()
        except OSError:
            pass
    return aus


def _protokoll(text):
    try:
        PROTOKOLL.parent.mkdir(parents=True, exist_ok=True)
        if PROTOKOLL.exists() and PROTOKOLL.stat().st_size > 1_000_000:
            os.replace(PROTOKOLL, PROTOKOLL.with_suffix(".log.alt"))
        with open(PROTOKOLL, "a", encoding="utf-8") as f:
            f.write("%s %s\n" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), text))
    except OSError:
        pass


def main():
    """For the Windows task (pythonw: no window, no stdout). Errors end up in %LOCALAPPDATA%\\\\vibemill\\\\studio.log."""
    try:
        for e in melden():
            _protokoll(json.dumps(e, ensure_ascii=False))
    except SystemExit as e:
        _protokoll("übersprungen: %s" % e)
    except Exception:  # noqa: BLE001
        _protokoll("FEHLER\n" + traceback.format_exc())
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

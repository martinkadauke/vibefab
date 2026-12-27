# -*- coding: utf-8 -*-
"""💾 Map of the mill: a file explorer for the mill that shows which files/folders belong to which project, their size, how often they were milled to 100 %, whether they were ever started, whether they failed, and lets the user select some to delete from the mill while the file stays in the vibemill file stock.

- Reading: `ls -e -s <folder>` over the persistent connection, borrowed as for uploading, registered with the broker as "karte".
  Protocol like the Makera controller (src/Controller.py lsCommand/rmCommand, makera.py fillRemoteDir; a first real attempt showed that vibemill waiting for a 0x04 let the mill disconnect after ~10 s without a query):
  command as a 0xA2 frame WITHOUT line ending, spaces in the path as 0x01; the lines arrive in 0x83 frames
  (PTYPE_LOAD_INFO), the end in 0x84 (LOAD_FINISH), errors 0x85 (LOAD_ERROR). Line: "name size YYYYMMDDHHMMSS",
  folders end in /, names with a leading . are hidden.
  /sd/gcodes and one level below are read (one folder per project, hochladen.ordnername). Never /ud: the firmware blocks it. Reading happens only while the mill is idle and no upload runs, otherwise the app shows the last read state with its time (karte.json).
- Matching: folder → project by folder name, file → job by file name.
  - ▶ started = start messages with this map path (studio.jsonl: app and studio reporter).
  - ✓ 100 % = finished runs that vibemill saw (gefraest.json).
  - 👎 = rating "bad" (feedback.json of the project).
  - ✗ = started but not finished (starts − finished runs, never below 0).
  - "alt" = the map holds an older version than vibemill (hochgeladen.jsonl).
- Deleting: `rm <path> -e` per file, only under /sd/gcodes, afterwards what is really gone is read again.
  - Never the file that is ready or running, never during an upload.
  - The file stays in vibemill (CNC/_bereit, job folder); it is gone only from the map.
  - Recorded in karte_geloescht.json. archiv._hochgeladen_auf reads it so that "⬆ Auf die Fräse laden" appears again.
- Shortened names: The mill lists every path at most 65 characters long, without a trailing dot (e.g. a long name like …/Project_Folder/01_part_name_long gets cut). Same short path (kurz()) = same file. A shortened entry gets the job whose full path is shortened to it, with full name and path; if several fit, the listed name stays (job, mehrdeutig). So 🧹 Reste no longer shows real jobs, and a ready job with a long name is protected.
"""
import json
import re
import threading
import time
from pathlib import Path

from .. import hochladen
from . import carvera, mappen

WURZEL = hochladen.ZIEL                      # /sd/gcodes
STAND_DATEI = mappen.APP_DATEN / "karte.json"
GELOESCHT_DATEI = mappen.APP_DATEN / "karte_geloescht.json"
LS_FRIST = 6.0                               # s per folder (the mill disconnects after ~10 s without a query; the controller gives up after 8 s)
LESEN = 2                                    # protocol version for reading; the app shows ⟳ only if the server reports it
GRENZE = 65                                  # the maximum length at which the mill lists a path
_lock = threading.Lock()


def kurz(pfad):
    """Path as the map lists it: at most GRENZE characters, no trailing dot. Same short path = same file."""
    return str(pfad)[:GRENZE].rstrip(".")


def _kurz_dict(d, zeit=False):
    """{path: value} → {short path: value}; zeit: for two paths with the same short path the most recent entry applies."""
    out = {}
    for k, v in (d or {}).items():
        kk = kurz(k)
        if not zeit or kk not in out or str(v.get("zeit", "")) > str(out[kk].get("zeit", "")):
            out[kk] = v
    return out


class Beschaeftigt(RuntimeError):
    """The mill is milling, uploading or busy: read/delete later (the app shows the old state)."""


# ------------------------------------------------------------------------------------------ Protokoll
def _zeit(s):
    """Zeitstempel der Firmware (14 Ziffern JJJJMMTTHHMMSS) → '2026-12-19 12:30', sonst ''."""
    m = re.match(r"^(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)(\d\d)?$", s or "")
    return "%s-%s-%s %s:%s" % m.groups()[:5] if m else ""


def zeilen_lesen(text):
    """Response of `ls -e -s` → [{name, ordner, bytes, zeit}]. Spaces arrive as \\\\x01 (-e), folders end in /, then the size (-s) and, if the firmware sends it, a timestamp. Ends with \\\\x04."""
    if isinstance(text, (bytes, bytearray)):
        text = bytes(text).split(b"\x04")[0].decode("utf-8", "replace")
    else:
        text = text.split("\x04")[0]
    out = []
    for z in text.replace("\r", "\n").split("\n"):
        z = z.strip()
        if not z or z.startswith("<") or z.lower() in ("ok",) or z.lower().startswith(("error", "could not", "ls ")):
            continue
        t = z.split()
        name = t[0].replace("\x01", " ")
        if name.startswith("."):                       # hidden (like the Makera controller)
            continue
        zahlen = [x for x in t[1:] if x.isdigit()]
        out.append({"name": name.rstrip("/"), "ordner": name.endswith("/"),
                    "bytes": int(zahlen[0]) if zahlen else None,
                    "zeit": _zeit(zahlen[1]) if len(zahlen) > 1 else ""})
    return out


LADE_INFO = 0x83                             # PTYPE_LOAD_INFO: Zeilen von ls/cat (Ende: R_FERTIG = LOAD_FINISH 0x84)


def _ls(f, ordner):
    f.senden(hochladen.A_TEXT, hochladen._befehl("ls -e -s", ordner))
    roh, frist = bytearray(), time.monotonic() + LS_FRIST
    while True:
        rest = frist - time.monotonic()
        if rest <= 0:
            raise TimeoutError("Die Fräse hat die Liste von %s nicht zu Ende geschickt" % ordner)
        art, inhalt = f.empfangen(rest)
        if art == hochladen.R_FEHLER:
            raise RuntimeError("Die Fräse meldet bei %s: %s" % (ordner, inhalt.decode("utf-8", "replace").strip() or "Fehler"))
        if art == LADE_INFO:
            roh += inhalt + b"\n"
        if art == hochladen.R_FERTIG or b"\x04" in inhalt:
            return zeilen_lesen(roh)


def _rm(f, pfad):
    """rm; the firmware answers with done/error or not at all. Only reading the card back shows whether the file is gone."""
    f.senden(hochladen.A_TEXT, hochladen._befehl("rm", pfad, " -e"))
    frist = time.monotonic() + 5
    while time.monotonic() < frist:
        try:
            art, inhalt = f.empfangen(frist - time.monotonic())
        except TimeoutError:
            return None
        if art == hochladen.R_FEHLER:
            return inhalt.decode("utf-8", "replace").strip() or "Fehler"
        if art == hochladen.R_FERTIG:
            return ""
    return None


def _verbindung():
    """The persistent connection if reading/deleting is allowed now, otherwise Busy."""
    v = carvera.VERBINDUNG
    if v is None or getattr(v, "zustand", "") != "verbunden" or not v.frisch(5.0):
        raise Beschaeftigt("vibemill ist gerade nicht mit der Fräse verbunden")
    s = v.status or {}
    if s.get("auftrag_laeuft") or s.get("zustand_roh") not in ("Idle", None):
        raise Beschaeftigt("die Fräse meldet „%s“%s" % (s.get("zustand") or s.get("zustand_roh") or "?",
                                                         ", Auftrag läuft" if s.get("auftrag_laeuft") else ""))
    from . import fraese
    if hochladen._aktiv["halt"] is not None or any(u.get("laeuft") for u in fraese._uploads.values()):
        raise Beschaeftigt("es läuft gerade ein Upload")
    return v


def _leihen(v, wer):
    try:
        marke = carvera.belegen("karte", wer)
    except carvera.Belegt as ex:
        raise Beschaeftigt(str(ex))
    f = v.leihen(marke=marke)
    if f is None:
        carvera.freigeben(marke)
        raise Beschaeftigt("die Verbindung ist gerade beschäftigt, gleich nochmal")
    return marke, f


def lesen():
    """Read the card now (while the mill is idle). Returns the state {zeit, eintraege} and stores it in karte.json."""
    with _lock:
        v = _verbindung()
        marke, f = _leihen(v, "Karte lesen")
        try:
            oben = _ls(f, WURZEL)
            for e in oben:
                if e["ordner"]:
                    e["dateien"] = _ls(f, "%s/%s" % (WURZEL, e["name"]))
        finally:
            f.schliessen()
            carvera.freigeben(marke)
        stand = {"zeit": time.time(), "eintraege": oben}
        mappen._schreiben(STAND_DATEI, stand)
        return stand


# ------------------------------------------------------------------------------------------ Zuordnen
def _jsonl(p):
    try:
        zeilen = Path(p).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out = []
    for z in zeilen:
        try:
            out.append(json.loads(z))
        except ValueError:
            continue
    return out


def _geloescht():
    return mappen._lies_json(GELOESCHT_DATEI) or {}


def geloescht_seit(pfad, zeit_iso):
    """Was pfad deleted from the card after zeit_iso (upload)? (archiv._hochgeladen_auf)"""
    g = _kurz_dict(_geloescht(), zeit=True).get(kurz(pfad))
    return bool(g and str(g.get("zeit", "")) > str(zeit_iso or ""))


def _aktive_pfade():
    """Card paths (kurz()) that must not be deleted: the job that is ready or running, and a running upload."""
    from . import lauf, schlange
    out = {}
    z = lauf._z
    if z.get("mappe") and z.get("datei") and z.get("status") in ("bereit", "gestartet", "laeuft", "pause"):
        try:
            a = mappen._lies_json(mappen.ordner_fuer(z["mappe"]) / "auftrag.json") or {}
            out[kurz("%s/%s/%s" % (WURZEL, hochladen.ordnername(a.get("name") or Path(z["mappe"]).name), z["datei"]))] = (
                "läuft" if z["status"] != "bereit" else "liegt bereit")
        except (KeyError, OSError):
            pass
    try:
        for e in schlange._laden().get("eintraege", []):
            if e.get("status") == "laedt" and e.get("karte"):
                out[kurz(e["karte"])] = "wird gerade hochgeladen"
    except Exception:  # noqa: BLE001 - Anzeige
        pass
    return out


def zuordnen(stand):
    """State of the card with folders, jobs and runs. Returns {ordner: [...], lose: [...], summe_bytes, dateien}"""
    from . import archiv
    try:
        liste = mappen.liste()
    except Exception:  # noqa: BLE001 - ohne Mappen trotzdem die Karte zeigen
        liste = []
    nach_ordner = {}
    for m in sorted(liste, key=lambda x: bool(x.get("archiviert"))):          # entries not archived win
        nach_ordner.setdefault(hochladen.ordnername(m.get("name") or Path(m["id"]).name), m)
    hist = archiv.intern()
    starts, hoch = {}, {}
    for e in _jsonl(hist / "studio.jsonl"):
        if e.get("art") == "gestartet" and e.get("maschine"):
            starts.setdefault(kurz(e["maschine"]), []).append(str(e.get("zeit", "")))
    for e in _jsonl(hist / "hochgeladen.jsonl"):
        if e.get("maschine"):
            hoch[kurz(e["maschine"])] = e
    eigene = mappen._lies_json(mappen.GEFRAEST_DATEI) or {}
    geloescht, aktiv = _kurz_dict(_geloescht(), zeit=True), _aktive_pfade()

    def datei_info(pfad, e, m, auftrag, fb):
        name, mehrdeutig = e["name"], []
        shas = {d.get("datei"): d.get("sha256") for d in auftrag.get("dateien", [])} if m else {}
        if m and not name.lower().endswith(".nc") and len(pfad) >= GRENZE - 1:      # listed in shortened form
            o_pfad = pfad.rsplit("/", 1)[0]
            # per job: the job itself or its rotated copy (with a long name they share the same file)
            passt = {}
            for d in shas:
                for x in (d, re.sub(r"\.nc$", "_gedreht.nc", d or "")):
                    if d and kurz("%s/%s" % (o_pfad, x)) == pfad:
                        passt.setdefault(d, x)
            if len(passt) == 1:
                name = next(iter(passt.values()))
                pfad = "%s/%s" % (o_pfad, name)
            mehrdeutig = sorted(passt) if len(passt) > 1 else []
        info = {"name": name, "pfad": pfad, "bytes": e.get("bytes"), "zeit": e.get("zeit", "")}
        if name != e["name"]:
            info["gekuerzt"] = e["name"]                     # this is how it appears in the mill's list
        if mehrdeutig:
            info["mehrdeutig"] = mehrdeutig
        st = starts.get(kurz(pfad), [])
        info["gestartet"] = len(st)
        info["zuletzt"] = max(st)[:16].replace("T", " ") if st else ""
        if m:
            o = Path(m["id"]).name
            basis = re.sub(r"_gedreht(?=\.nc$)", "", name)
            info["job"] = basis in shas or bool(mehrdeutig)       # ambiguous: one of these jobs, never a leftover
            info["kopie"] = basis != name
            fertig = (eigene.get(o) or {}).get(basis) or []
            info["fertig"] = len(fertig)
            info["schlecht"] = sum(1 for b in fb if b.get("datei") == basis and b.get("ergebnis") == "schlecht")
            info["gut"] = sum(1 for b in fb if b.get("datei") == basis and b.get("ergebnis") == "gut")
            h = hoch.get(kurz(pfad))
            info["alt"] = bool(h and basis in shas and h.get("sha256") and h["sha256"] != shas[basis])
        else:
            info.update(job=False, kopie=False, fertig=0, schlecht=0, gut=0, alt=False)
        info["abgebrochen"] = max(0, info["gestartet"] - info["fertig"])
        info["gesperrt"] = aktiv.get(kurz(pfad), "")
        return info

    ordner, lose, summe, n = [], [], 0, 0
    for e in stand.get("eintraege") or []:
        if not e.get("ordner"):
            pfad = "%s/%s" % (WURZEL, e["name"])
            if kurz(pfad) not in geloescht or str(geloescht[kurz(pfad)].get("zeit", "")) < _iso(stand.get("zeit")):
                lose.append(datei_info(pfad, e, None, {}, []))
                summe += e.get("bytes") or 0
                n += 1
            continue
        m = nach_ordner.get(e["name"])
        auftrag, fb = {}, []
        if m:
            try:
                o = mappen.ordner_fuer(m["id"])
                auftrag = mappen._lies_json(o / "auftrag.json") or {}
                fb = mappen._lies_json(o / "feedback.json") or []
            except (KeyError, OSError, ValueError):
                auftrag, fb = {}, []
        ds = []
        for d in e.get("dateien") or []:
            if d.get("ordner"):
                continue
            pfad = "%s/%s/%s" % (WURZEL, e["name"], d["name"])
            g = geloescht.get(kurz(pfad))
            if g and str(g.get("zeit", "")) >= _iso(stand.get("zeit")):
                continue                                   # deleted since the read
            ds.append(datei_info(pfad, d, m, auftrag, fb))
        b = sum(x.get("bytes") or 0 for x in ds)
        summe += b
        n += len(ds)
        ordner.append({"name": e["name"], "pfad": "%s/%s" % (WURZEL, e["name"]), "bytes": b, "dateien": ds,
                       "mappe": {"id": m["id"], "titel": m.get("titel") or "", "projekt": m.get("projekt") or "",
                                 "werkstueck": m.get("werkstueck") or "", "archiviert": bool(m.get("archiviert"))}
                       if m else None})
    ordner.sort(key=lambda o: -o["bytes"])
    return {"ordner": ordner, "lose": lose, "summe_bytes": summe, "dateien": n}


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(float(t))) if t else ""


def uebersicht(neu=False):
    """For the app. New: read now if the mill is free; otherwise the stored state and why it is not fresh."""
    stand, warum = None, ""
    if neu:
        try:
            stand = lesen()
        except (Beschaeftigt, TimeoutError, OSError, RuntimeError) as ex:
            warum = str(ex)
    if stand is None:
        stand = mappen._lies_json(STAND_DATEI)
    if not stand:
        return {"zeit": None, "warum": warum or "noch nie gelesen", "ordner": [], "lose": [], "summe_bytes": 0, "dateien": 0,
                "lesen": LESEN}
    out = zuordnen(stand)
    out.update(zeit=_iso(stand.get("zeit")), warum=warum, frisch=bool(neu and not warum), lesen=LESEN)
    return out


# ------------------------------------------------------------------------------------------ Löschen
def loeschen(pfade):
    """Delete files from the card (card only; vibemill keeps them). Returns {geloescht, fehler, stand}"""
    pfade = [str(p) for p in pfade or []]
    if not pfade:
        raise ValueError("nichts gewählt")
    for p in pfade:
        if not p.startswith(WURZEL + "/") or ".." in p or p.endswith("/") or "\\" in p or p.count("/") > 4:
            raise ValueError("nur Dateien unter %s: %s" % (WURZEL, p))
    aktiv = _aktive_pfade()
    gesperrt = [p for p in pfade if kurz(p) in aktiv]
    if gesperrt:
        raise ValueError("Nicht gelöscht, %s: %s" % (aktiv[kurz(gesperrt[0])], gesperrt[0].split("/")[-1]))

    def noch_da(p):
        return kurz(p) in {kurz("%s/%s" % (p.rsplit("/", 1)[0], n)) for n in nachher.get(p.rsplit("/", 1)[0], set())}
    with _lock:
        v = _verbindung()
        marke, f = _leihen(v, "Dateien auf der Karte löschen")
        antworten, nachher = {}, {}
        try:
            for p in pfade:
                antworten[p] = _rm(f, p)
            # read back: only that counts (the firmware does not always answer rm)
            for o in sorted({p.rsplit("/", 1)[0] for p in pfade}):
                nachher[o] = {e["name"] for e in _ls(f, o) if not e["ordner"]}
            # full name of a job listed in shortened form is still there: try again with the name the mill lists
            zweit = [p for p in pfade if kurz(p) != p and noch_da(p)]
            for p in zweit:
                antworten[p] = _rm(f, kurz(p))
            for o in sorted({p.rsplit("/", 1)[0] for p in zweit}):
                nachher[o] = {e["name"] for e in _ls(f, o) if not e["ordner"]}
            # also remove folders that are now empty (ignore errors)
            for o, rest in nachher.items():
                if o != WURZEL and not rest:
                    _rm(f, o)
        finally:
            f.schliessen()
            carvera.freigeben(marke)
    jetzt = time.strftime("%Y-%m-%dT%H:%M:%S")
    weg = [p for p in pfade if not noch_da(p)]
    fehler = [{"pfad": p, "text": antworten.get(p) or "noch da"} for p in pfade if p not in weg]
    if weg:
        g = _geloescht()
        for p in weg:
            g[p] = {"zeit": jetzt}
            hochladen.offen_setzen(p, None)              # the note for a stub (aborted upload) is removed too
        mappen._schreiben(GELOESCHT_DATEI, g)
        stand = mappen._lies_json(STAND_DATEI)
        if stand:                                        # update the stored state without reading again
            for e in stand.get("eintraege") or []:
                if e.get("ordner"):
                    o = "%s/%s" % (WURZEL, e["name"])
                    if o in nachher:
                        e["dateien"] = [d for d in e.get("dateien") or [] if d.get("ordner") or d["name"] in nachher[o]]
                elif "%s/%s" % (WURZEL, e["name"]) in {kurz(p) for p in weg}:
                    e["weg"] = True
            stand["eintraege"] = [e for e in stand.get("eintraege") or []
                                  if not e.get("weg") and not (e.get("ordner") and "%s/%s" % (WURZEL, e["name"]) in nachher
                                                               and not nachher["%s/%s" % (WURZEL, e["name"])])]
            mappen._schreiben(STAND_DATEI, stand)
    return {"geloescht": weg, "fehler": fehler, "karte": uebersicht()}

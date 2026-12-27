# -*- coding: utf-8 -*-
"""Read folders from the milling archive (CNC/_bereit and CNC/<year>/<month>/<name>) and build a setup sheet for each file.

A setup sheet contains everything needed at the mill for exactly this file: file, stock, origin, Z probe offset, leveling, cutter with box and label, risk of mix-up, L-square, run time. Folders the app computed itself bring this as einrichten.json. For older folders the app assembles what is certain (auftrag.json, G-code, inventory) and shows the matching section of EINRICHTEN.md beside it. Nothing is guessed: unknown items read "see manual".
"""
import datetime as dt
import json
import os
import re
import threading
import time
from pathlib import Path

from .. import extern, fraeser, pfade
from . import bahn

# Folders archived (hidden) under "Jobs" and tags set by hand. Only lists of the app; everything on the NAS stays as it is. The key is the folder name (see archivieren).
APP_DATEN = Path(os.environ.get("VIBEMILL_APP_DATEN", str(Path.home() / ".vibemill" / "app")))
ARCHIV_DATEI = APP_DATEN / "jobs_archiv.json"
TAGS_DATEI = APP_DATEN / "jobs_tags.json"
NAMEN_DATEI = APP_DATEN / "jobs_namen.json"     # Display names (rename jobs)
ABLAUF_DATEI = APP_DATEN / "ablauf_je_sha.json"  # simple sections per file (bahn.ablauf), for the jobs list
# Manual laser (handlaser.py): folders with the user's photos live ONLY in the app data, never on the NAS.
# Same structure as CNC (_bereit/<name>), folder ID "hand/_bereit/<name>".
HAND = APP_DATEN / "hand"
HAND_PRAEFIX = "hand/"
EXTERN_DATEI = APP_DATEN / "extern_erledigt.json"  # abgehakte externe Jobs: {Mappe: {Datei: {zeit, fest_ab, sha}}}
GEFRAEST_DATEI = APP_DATEN / "gefraest.json"     # finished runs that vibemill saw itself: {folder: {file: [..]}}
_ablauf_cache = None
_archiv_lock = threading.Lock()

# Tags under "Jobs". Order = display order; app.js knows the same lists.
TAGS = {"art": ["Laser", "3D Probe", "CNC", "4th Axis", "Plotter"],
        "material": ["Alu", "Hartholz", "Weichholz", "Messing", "PCB", "Plexiglas"]}
# Detection from the folder's material text. Plywood and MDF deliberately stay open (birch or poplar?).
_MATERIAL_WORTE = [
    ("Alu", r"\balu(minium)?\b|\balu-"),
    ("Messing", r"messing"),
    ("PCB", r"\bpcb\b|\bfr-?4\b|platine|leiterplatte"),
    ("Plexiglas", r"plexi|acryl|pmma"),
    ("Hartholz", r"massaranduba|eiche|buche|esche|ahorn|walnuss|nussbaum|kirsch|teak|mahagoni|wenge|jatoba|\bip[eé]\b|hartholz"),
    ("Weichholz", r"nadelholz|kiefer|fichte|tanne|lärche|zirbe|douglasie|pappel|linde|balsa|weichholz"),
]

_MASS =re.compile(r"(\d+(?:[.,]\d+)?)\s*[x×]\s*(\d+(?:[.,]\d+)?)\s*[x×]\s*(\d+(?:[.,]\d+)?)")


def cnc():
    return Path(pfade.CNC)


def _lies_json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _hat_auftrag(m):
    """Is auftrag.json there? A folder this machine may not read does not count (the server once created a _bereit subfolder with drwx------ permissions, which broke the whole list on the PC)."""
    try:
        return (m / "auftrag.json").exists()
    except OSError:
        return False


def mappen_ordner():
    """(id, folder, location) for all folders: first _bereit, then the archive (newest first)."""
    basis = cnc()
    out = []
    bereit = basis / "_bereit"
    if bereit.is_dir():
        for m in sorted(bereit.iterdir(), key=lambda p: p.name.lower()):
            if _hat_auftrag(m):
                out.append(("_bereit/" + m.name, m, "bereit"))
    for jahr in sorted([p for p in basis.glob("20[0-9][0-9]") if p.is_dir()], reverse=True):
        for monat in sorted([p for p in jahr.iterdir() if p.is_dir()], reverse=True):
            for m in sorted(monat.iterdir(), key=lambda p: p.name.lower()):
                if _hat_auftrag(m):
                    out.append(("%s/%s/%s" % (jahr.name, monat.name, m.name), m, "archiv"))
    if (HAND / "_bereit").is_dir():
        for m in sorted((HAND / "_bereit").iterdir(), key=lambda p: p.name.lower()):
            if _hat_auftrag(m):
                out.append((HAND_PRAEFIX + "_bereit/" + m.name, m, "bereit"))
    return out


def ist_hand(mid):
    return str(mid or "").replace("\\", "/").strip("/").startswith(HAND_PRAEFIX)


def ordner_fuer(mid):
    mid = mid.replace("\\", "/").strip("/")
    if ".." in mid.split("/"):
        raise KeyError(mid)
    if mid.startswith(HAND_PRAEFIX):
        p = HAND / mid[len(HAND_PRAEFIX):]
        if not (p / "auftrag.json").exists():
            raise KeyError(mid)
        return p
    p = cnc() / mid
    if not (p / "auftrag.json").exists():
        # After a "good" rating, HA moves the whole folder from _bereit to the archive, even if jobs are still missing (e.g. job 01 rated, job 02 still in the wizard). Then the same folder is there, newest first.
        teile = mid.split("/")
        if len(teile) == 2 and teile[0] == "_bereit":
            for q in sorted((x for x in cnc().glob("[0-9][0-9][0-9][0-9]/[0-9][0-9]/*") if x.name == teile[1]), reverse=True):
                if (q / "auftrag.json").exists():
                    return q
        raise KeyError(mid)
    return p


def fassung(a):
    """What changed compared to the previous version. bereit.py keeps earlier versions in auftrag.json under 'fassungen' (e.g. jobs 02–06 redesigned, job 01 kept). None without an earlier version."""
    f = a.get("fassungen") or []
    if not f:
        return None
    alt = f[-1].get("dateien") or {}
    neu = {d.get("datei"): d.get("sha256") for d in a.get("dateien", [])}
    return {"nr": len(f) + 1, "seit": a.get("erstellt", ""), "vorher_erstellt": f[-1].get("erstellt", ""),
            "quelle": a.get("quelle", ""), "quelle_vorher": f[-1].get("quelle", ""),
            "geaendert": [n for n in neu if n in alt and alt[n] != neu[n]], "neu": [n for n in neu if n not in alt],
            "gleich": [n for n in neu if alt.get(n) == neu[n]], "entfallen": [n for n in alt if n not in neu]}


def gefraest_merken(mid, datei, zeit=None):
    """Run finished (lauf.py): remember the file with SHA and time, for the ✓ in the jobs list."""
    o = ordner_fuer(mid)
    a = _lies_json(o / "auftrag.json") or {}
    sha = next((d.get("sha256", "") for d in a.get("dateien", []) if d.get("datei") == datei), "")
    with _archiv_lock:
        g = _lies_json(GEFRAEST_DATEI) or {}
        g.setdefault(o.name, {}).setdefault(datei, []).append(
            {"sha": sha, "zeit": zeit or time.strftime("%Y-%m-%d %H:%M")})
        _schreiben(GEFRAEST_DATEI, g)


def _zeit_lauf(lauf):
    """Lauf-ID '20261127-1900…' → '2026-11-27 19:00'."""
    m = re.match(r"(\d{4})(\d\d)(\d\d)-(\d\d)(\d\d)", str(lauf or ""))
    return "%s-%s-%s %s:%s" % m.groups() if m else ""


def _zeit_fassung(s):
    """'29.11.2026 10:51' → '2026-11-29 10:51'."""
    m = re.match(r"(\d\d)\.(\d\d)\.(\d{4})\s+(\d\d):(\d\d)", str(s or ""))
    return "%s-%s-%s %s:%s" % (m.group(3), m.group(2), m.group(1), m.group(4), m.group(5)) if m else ""


def gefraest(ordner, a, fb=None, offen=None, eigene=None):
    """Which jobs have run before. File → {zeit, aktuell, ergebnis, zahl}; aktuell = this version of the file (otherwise an older one). Sources: rated runs (feedback.json), assigned open runs of the milling archive, finished runs from vibemill (gefraest.json, with SHA).
    zahl (a counter of how often it was milled): finished runs in gefraest.json, all versions; ratings other than "test" count only where there are more (the same run is not counted twice); at least 1."""
    name = Path(ordner).name
    shas = {d.get("datei"): d.get("sha256") for d in a.get("dateien", [])}
    fs = fassung(a)
    neu_seit = _zeit_fassung(fs["seit"]) if fs else ""
    alle, n_eigene, n_bewertet = {}, {}, {}

    def eintragen(datei, zeit, ergebnis="", sha=None):
        if datei not in shas or not zeit:
            return
        if sha:
            aktuell = sha == shas[datei]
        else:
            aktuell = not (fs and datei in fs["geaendert"] + fs["neu"] and zeit < neu_seit)
        alle.setdefault(datei, []).append((aktuell, zeit, ergebnis))
    for e in fb if fb is not None else (_lies_json(Path(ordner) / "feedback.json") or []):
        if e.get("ergebnis") != "test":
            eintragen(e.get("datei"), _zeit_lauf(e.get("lauf")), e.get("ergebnis") or "")
            if e.get("datei") in shas and _zeit_lauf(e.get("lauf")) and e.get("ergebnis") != "abgebrochen":
                n_bewertet[e["datei"]] = n_bewertet.get(e["datei"], 0) + 1
    for l in offen or []:
        if str(l.get("mappe", "")).split("/")[-1] == name:
            eintragen(l.get("datei"), _zeit_lauf(l.get("lauf")))
    eigene = (_lies_json(GEFRAEST_DATEI) or {}) if eigene is None else eigene
    for datei, laeufe in (eigene.get(name) or {}).items():
        for l in laeufe:
            eintragen(datei, l.get("zeit", ""), "", l.get("sha") or None)
        n_eigene[datei] = len([l for l in laeufe if l.get("zeit")])
    out = {}
    for datei, rs in alle.items():
        aktuell, zeit, _ = max(rs)
        # Rating of the newest rated run of the same version, if it is at most one day before the newest
        # run (vibemill records the end, the milling archive the start of the same run)
        bew = [r for r in rs if r[0] == aktuell and r[2] and r[1][:10] >= _tag_vorher(zeit)]
        out[datei] = {"zeit": zeit, "aktuell": aktuell, "ergebnis": max(bew)[2] if bew else "",
                      "zahl": max(1, n_eigene.get(datei, 0), n_bewertet.get(datei, 0))}
    return out


# ------------------------------------------------------------------------------------------ External jobs
# A kind of job that is not a milling job but an external one (e.g. epoxy curing). Format in vibemill/extern.py. The user ticks it off; "fest ab" (firm from) = done + aushaerten_h. Until then the later milling jobs of the same folder are blocked (steuerung.startplan); "⏩ schon fest" (already firm) lifts the block earlier.
def _uhr_jetzt():
    return time.strftime("%Y-%m-%d %H:%M")


def extern_setzen(mid, datei, aktion):
    """aktion: erledigt | fest | zurueck. Gibt den neuen Stand des Jobs zurück."""
    o = ordner_fuer(mid)
    a = _lies_json(o / "auftrag.json") or {}
    e = next((x for x in a.get("extern") or [] if x.get("datei") == datei), None)
    if e is None:
        raise KeyError(datei)
    jetzt = dt.datetime.now().replace(second=0, microsecond=0)
    with _archiv_lock:
        g = _lies_json(EXTERN_DATEI) or {}
        st = g.setdefault(o.name, {})
        if aktion == "erledigt":
            ab = jetzt + dt.timedelta(hours=float(e.get("aushaerten_h") or 0))
            st[datei] = {"zeit": jetzt.strftime("%Y-%m-%d %H:%M"), "fest_ab": ab.strftime("%Y-%m-%d %H:%M"),
                         "sha": e.get("sha256", "")}
        elif aktion == "fest":
            if datei not in st:
                raise ValueError("erst „erledigt“ abhaken")
            st[datei]["fest_ab"] = min(st[datei]["fest_ab"], jetzt.strftime("%Y-%m-%d %H:%M"))
            st[datei]["fest_von_hand"] = True
        elif aktion == "zurueck" and (st.get(datei) or {}).get("fest_von_hand"):     # not hard after all: the clock keeps running
            z = dt.datetime.strptime(st[datei]["zeit"], "%Y-%m-%d %H:%M")
            st[datei]["fest_ab"] = (z + dt.timedelta(hours=float(e.get("aushaerten_h") or 0))).strftime("%Y-%m-%d %H:%M")
            st[datei].pop("fest_von_hand")
        elif aktion == "zurueck":
            st.pop(datei, None)
        else:
            raise ValueError("aktion: erledigt, fest oder zurueck")
        if not st:
            g.pop(o.name, None)
        _schreiben(EXTERN_DATEI, g)
    return _extern_job(e, st, _uhr_jetzt())


def _extern_job(e, st, jetzt):
    s = st.get(e.get("datei"))
    j = {k: e.get(k) for k in ("datei", "titel", "ort", "abnehmen", "dauer_min", "topfzeit_min", "aushaerten_h",
                               "mischung", "mischung_nach", "sha256", "parallel", "messen", "art", "wartet", "guss") if e.get(k) is not None}
    j.update(extern=True, material=e.get("material") or [], laufzeit_min=e.get("dauer_min"),
             erledigt=({"zeit": s["zeit"], "fest_ab": s["fest_ab"], "fest": jetzt >= s["fest_ab"],
                        "von_hand": bool(s.get("fest_von_hand"))} if s else None))
    return j


def extern_jobs(ordner, a, alle=None):
    st = (((_lies_json(EXTERN_DATEI) or {}) if alle is None else alle).get(Path(ordner).name)) or {}
    jetzt = _uhr_jetzt()
    return [_extern_job(e, st, jetzt) for e in a.get("extern") or []]


# ------------------------------------------------------------------------------------------ Placeholders, order
# A job such as 03_vorne_planen_schruppen can only arise from the height map of job 01 (board thickness). After 02, vibemill once offered 04 because 03 was not yet in the folder; starting it would have left the tool about 3.7 mm more wood than planned. vibemill must never allow this when the plan requires a computation from measured values.
# The planning enters such jobs in einrichten.json as placeholders (the .nc may still be missing):
#   "dateien": {"03_….nc": {"ausstehend": true, "wartet_auf": "01_….nc", "grund": "…", "sitzung": "…"}}
# As long as the placeholder job is missing or has not run in this version, all jobs with a higher number are blocked: no "Weiter", no start (steuerung.startplan), and no button overrides it.
# In general: if skipping a job could endanger something because less material is expected than is really there, it needs a proper warning. If a number is missing before or a milling job of the same side never ran, vibemill starts only after confirmation (reihenfolge).
REIHENFOLGE_DATEI = APP_DATEN / "reihenfolge_ok.json"   # confirmed gaps/skips: {folder: {key: time}}


def einrichten(m, a):
    """einrichten.json of the folder, otherwise the one in the job folder (quelle). None if none."""
    app = _lies_json(Path(m) / "einrichten.json")
    if app is None and a.get("quelle"):
        app = _lies_json(pfade.lokal(a["quelle"]) / "einrichten.json")
    return app if isinstance(app, dict) else None


def rechnen_spec(e):
    """"rechnen" of a placeholder (vibemill computes it itself, app/nachrechnen.py), validated:
    {skript (under Documents, only Projects/…/*.py), args, umgebung, ram, zeit} or None."""
    r = (e or {}).get("rechnen") if isinstance(e, dict) else None
    if not isinstance(r, dict):
        return None
    s = str(r.get("skript") or "").replace("\\", "/").strip("/")
    kopf = pfade.NAS_NAME.replace("\\", "/").strip("/").lower()
    if s.lower().startswith(kopf + "/"):
        s = s[len(kopf) + 1:]
    teile = [t for t in s.split("/") if t]
    args = r.get("args") if r.get("args") is not None else []
    if (len(teile) < 3 or teile[0].lower() != "projects" or ".." in teile or not s.lower().endswith(".py")
            or not isinstance(args, list) or not all(isinstance(x, (str, int, float)) for x in args)):
        return None
    try:
        ram, zeit = min(max(int(r.get("ram") or 4), 1), 8), min(max(int(r.get("zeit") or 20), 1), 60)
    except (TypeError, ValueError):
        return None
    et = r.get("etiketten") if isinstance(r.get("etiketten"), dict) else {}
    return {"skript": "/".join(teile), "args": [str(x) for x in args], "umgebung": str(r.get("umgebung") or ""),
            "ram": ram, "zeit": zeit, "etiketten": {str(k): str(v) for k, v in et.items()}}


VORAB_TOLERANZ = 0.05     # mm, like brettcheck.WIEDER_ABW: beyond this vibemill no longer trusts a height map
_VORAB_ID = re.compile(r"^[a-z0-9_]{1,30}$")


def vorab_spec(e):
    """"rechnen.vorab" of a placeholder (enter dimensions in advance), validated like rechnen_spec:
    {masse: [{id, name, einheit, min, max, toleranz, wie}], args, mass_args} or None.
    1–6 dimensions, id [a-z0-9_] unique, min < max, toleranz > 0 (default 0.05 mm); {masse} in args, {brett} and
    {messungen} not there (no measurement exists in advance); mass_args: list (the real measurement, with --nur-mass)."""
    if rechnen_spec(e) is None:
        return None
    v = (e.get("rechnen") or {}).get("vorab")
    if not isinstance(v, dict):
        return None
    masse, args, mass_args = v.get("masse"), v.get("args"), v.get("mass_args")
    if not isinstance(masse, list) or not 1 <= len(masse) <= 6:
        return None
    for liste_ in (args, mass_args):
        if not isinstance(liste_, list) or not liste_ or not all(isinstance(x, (str, int, float)) for x in liste_):
            return None
    args, mass_args = [str(x) for x in args], [str(x) for x in mass_args]
    text = " ".join(args)
    if "{masse}" not in text or "{brett}" in text or "{messungen}" in text:
        return None
    out, ids = [], set()
    for m in masse:
        if not isinstance(m, dict) or not _VORAB_ID.match(str(m.get("id") or "")) or m["id"] in ids:
            return None
        try:
            lo, hi = float(m.get("min")), float(m.get("max"))
            tol = float(m["toleranz"]) if m.get("toleranz") is not None else VORAB_TOLERANZ
        except (TypeError, ValueError, KeyError):
            return None
        if not lo < hi or not tol > 0:
            return None
        ids.add(m["id"])
        wie = m.get("wie") if isinstance(m.get("wie"), list) else []
        out.append({"id": m["id"], "name": str(m.get("name") or m["id"]), "einheit": str(m.get("einheit") or "mm"),
                    "min": lo, "max": hi, "toleranz": tol, "wie": [str(x) for x in wie]})
    return {"masse": out, "args": args, "mass_args": mass_args}


def platzhalter(app, a, gf):
    """Placeholder jobs from einrichten.json: [{datei, wartet_auf, grund, sitzung, da, gelaufen, wartet_gelaufen,
    offen, auto}] in folder order. da = the .nc is now in the folder; offen = blocks the later jobs;
    auto = vibemill computes it itself (valid "rechnen")."""
    da = {d.get("datei") for d in a.get("dateien", [])}
    out = []
    for name, e in ((app or {}).get("dateien") or {}).items():
        if not isinstance(e, dict) or not e.get("ausstehend"):
            continue
        w = str(e.get("wartet_auf") or "")
        gelaufen = bool((gf.get(name) or {}).get("aktuell"))
        out.append({"datei": name, "wartet_auf": w, "grund": str(e.get("grund") or ""),
                    "sitzung": str(e.get("sitzung") or ""), "da": name in da, "gelaufen": gelaufen,
                    "wartet_gelaufen": bool(w and gf.get(w)), "offen": not gelaufen,
                    "auto": rechnen_spec(e) is not None, "vorab_spec": vorab_spec(e)})
    return sorted(out, key=lambda x: extern.reihe(x["datei"]))


def ausstehend_jobs(ph):
    """Placeholders whose .nc is still missing, as jobs for the app's list (⏳ is computed after 01)."""
    return [{"datei": p["datei"], "ausstehend": True, "wartet_auf": p["wartet_auf"], "grund": p["grund"],
             "sitzung": p["sitzung"], "wartet_gelaufen": p["wartet_gelaufen"], "auto": p.get("auto", False),
             "stand": p.get("stand"), "vorab": p.get("vorab"), "version": 1}
            for p in ph if not p["da"]]


def _stamm(datei):
    return Path(str(datei or "")).stem


NEU_GEMESSEN_TOLERANZ_S = 5 * 60   # The end of the measuring run is only noticed in the background; a genuinely new measuring run takes longer


def _mess_zeit(md, w):
    """Letzter Lauf des Mess-Jobs w in dieser Mappe ('JJJJ-MM-TT HH:MM') oder ''. .nc: gefraest; externer Job: erledigt."""
    d = next((x for x in md.get("dateien") or [] if x.get("datei") == w), None)
    if d is not None:
        return str((d.get("gefraest") or {}).get("zeit") or "")
    x = next((x for x in md.get("extern") or [] if x.get("datei") == w), None)
    return str(((x or {}).get("erledigt") or {}).get("zeit") or "")


def eigene_sperre(md, datei):
    """If the .nc of a placeholder with a valid "rechnen" is in the folder, it can only be started if its measuring job ran in this folder and no new measurement has happened since the calculation (sperre() only holds back the later jobs). → {problem, hinweis, nachrechnen}; empty = nothing against it. Without a state (computed by hand, old folders) only a note is given, so that nothing running is blocked."""
    p = next((x for x in md.get("platzhalter") or [] if x.get("datei") == datei), None)
    if not p or not p.get("auto") or not p.get("da") or not p.get("wartet_auf"):
        return {}
    n, w = _stamm(datei), _stamm(p["wartet_auf"])
    mz = _mess_zeit(md, p["wartet_auf"])
    if not mz:
        return {"problem": "Erst %s fräsen: %s ist aus seiner Messung gerechnet" % (w, n)}
    st = p.get("stand")
    if not st:
        return {"hinweis": "%s ist aus Messwerten gerechnet, vibemill weiß nicht aus welcher Messung (von Hand "
                           "gerechnet): sicher, dass %s für dieses Brett gelaufen ist?" % (n, w)}
    if st.get("zustand") in ("laeuft", "hochladen"):
        return {"problem": "vibemill rechnet %s gerade neu: erst danach starten" % n}
    ok = st.get("gerechnet")
    if ok is None and st.get("zustand") == "fertig":
        ok = st.get("seit")
    if ok is None:
        return {"problem": "Die letzte Rechnung von %s ist fehlgeschlagen (%s): erst 🧮 neu rechnen" % (
            n, st.get("meldung") or "?"), "nachrechnen": datei}
    try:
        mess_t = time.mktime(time.strptime(mz[:16], "%Y-%m-%d %H:%M"))
    except ValueError:
        return {"problem": "%s: Zeit des letzten Laufs von %s unlesbar (%s)" % (n, w, mz)}
    if mess_t > float(ok) + NEU_GEMESSEN_TOLERANZ_S:
        return {"problem": "%s hat neu gemessen (%s): %s muss neu gerechnet werden" % (w, mz[5:16], n),
                "nachrechnen": datei}
    return {}


def sperre(ext, datei, ph=None):
    """Does a placeholder job or an external job before this file hold it back?
    {art: ausstehend|offen|haertet, datei, titel, bis, text …} or None."""
    for p in ph or []:                         # Placeholders first: there is no "already hardened" for them
        if p["offen"] and p["datei"] != datei and extern.reihe(p["datei"]) < extern.reihe(datei):
            s = {"art": "ausstehend", "datei": p["datei"], "titel": _stamm(p["datei"]), "da": p["da"],
                 "wartet_auf": p["wartet_auf"], "grund": p["grund"], "sitzung": p["sitzung"],
                 "wartet_gelaufen": p["wartet_gelaufen"], "auto": p.get("auto", False), "stand": p.get("stand")}
            s["text"] = sperre_text(s)
            return s
    # parallel = true (loops, masking …) does not hold back the mill
    vorher = [x for x in ext if extern.reihe(x["datei"]) < extern.reihe(datei) and not x.get("parallel")]
    offen = [x for x in vorher if not x["erledigt"]]
    if offen:
        return {"art": "offen", "datei": offen[0]["datei"], "titel": offen[0].get("titel", "")}
    haertet = [x for x in vorher if not x["erledigt"]["fest"]]
    if haertet:
        x = max(haertet, key=lambda y: y["erledigt"]["fest_ab"])
        return {"art": "haertet", "datei": x["datei"], "titel": x.get("titel", ""), "bis": x["erledigt"]["fest_ab"]}
    return None


def sperre_text(s):
    if not s:
        return ""
    if s["art"] == "ausstehend":
        n, w = _stamm(s["datei"]), _stamm(s.get("wartet_auf"))
        grund = " (%s)" % s["grund"] if s.get("grund") else ""
        if s.get("da"):
            return "Erst %s fräsen: es ist aus Messwerten berechnet%s" % (n, grund)
        st = s.get("stand") or {}
        if s.get("auto") and st.get("zustand") == "fehler":
            return "%s fehlt noch – vibemill konnte es nicht rechnen (%s)%s" % (
                n, st.get("meldung") or "?", ", Claude ist informiert" if st.get("postfach") else "")
        if s.get("auto") and st.get("zustand") in ("laeuft", "hochladen"):
            return "%s fehlt noch – vibemill rechnet es gerade auf dem Server%s" % (n, grund)
        wer = "vibemill" if s.get("auto") else "Claude" + (" in „%s“" % s["sitzung"] if s.get("sitzung") else "")
        if w and not s.get("wartet_gelaufen"):
            return "%s fehlt noch – %s rechnet es nach %s%s" % (n, wer, w, grund)
        return "%s fehlt noch – %s rechnet es%s" % (n, wer, grund or " aus den Messwerten")
    if s["art"] == "offen":
        return "Erst den externen Job „%s“ (%s) erledigen und abhaken" % (s["titel"], s["datei"])
    m = re.match(r"\d{4}-(\d\d)-(\d\d) (\d\d:\d\d)", s["bis"])
    bis = "%d.%d. %s" % (int(m.group(2)), int(m.group(1)), m.group(3)) if m else s["bis"]
    return "„%s“ härtet noch bis %s" % (s["titel"], bis)


def zusammen(jobs, ext):
    """.nc jobs and external jobs (placeholders too) in file name order, numbered consecutively."""
    alle = sorted(list(jobs) + list(ext), key=lambda j: extern.reihe(j["datei"]))
    for i, j in enumerate(alle):
        j["nr"] = i + 1
    return alle


def _reihenfolge_ok(name):
    return ((_lies_json(REIHENFOLGE_DATEI) or {}).get(name)) or {}


def reihenfolge_bestaetigen(mid, schluessel):
    """The user confirmed the warning at start (steuerung.starten): do not ask again for this folder."""
    if not schluessel:
        return
    name = ordner_fuer(mid).name
    with _archiv_lock:
        g = _lies_json(REIHENFOLGE_DATEI) or {}
        st = g.setdefault(name, {})
        for k in schluessel:
            st.setdefault(str(k), _uhr_jetzt())
        _schreiben(REIHENFOLGE_DATEI, g)


def _nur_laser(d):
    """Laser-only file: removes no wood, so skipping it endangers no later milling job."""
    ts = [int(w.get("t", -1)) for w in d.get("werkzeuge") or []]
    return bool(d.get("laser")) and all(t == bahn.LASER_T for t in ts)


def _nummern_text(ks):
    """[3] → „03“, [6, 7, 8] → „06–08“, [3, 6] → „03, 06“."""
    teile, i = [], 0
    while i < len(ks):
        j = i
        while j + 1 < len(ks) and ks[j + 1] == ks[j] + 1:
            j += 1
        teile.append("%02d" % ks[i] if i == j else "%02d–%02d" % (ks[i], ks[j]))
        i = j + 1
    return ", ".join(teile)


def reihenfolge(md, datei, gelaufen_extra=()):
    """Warnings before starting datei (md = mappe()): [{schluessel: [...], text}], empty = nothing skipped.
    - Gap: a number between the smallest in the folder and this one is missing (no .nc, no external job, no
      placeholder). Not warned for gaps that einrichten.json declares intentional ("luecken", md["luecken"]); bereit builds those only with a declaration.
    - Skipped: a milling job with a smaller number and the same setup never ran. Laser-only files
      do not count (they remove no wood); placeholders and external jobs block anyway (sperre).
    gelaufen_extra: files that just finished (gefraest.json is written in the background). What the user has already confirmed for this folder is not asked again."""
    nr = extern.nummer(datei)
    ds = md.get("dateien") or []
    d = next((x for x in ds if x["datei"] == datei), None)
    if nr is None or d is None:
        return []
    try:
        ok = _reihenfolge_ok(ordner_fuer(md["id"]).name)
    except KeyError:
        ok = {}
    ph = {p["datei"] for p in md.get("platzhalter") or []}
    alle = [x["datei"] for x in ds] + [x["datei"] for x in md.get("extern") or []] + list(ph)
    nummern = {extern.nummer(x) for x in alle} - {None}
    erklaert = {x["nr"] for x in md.get("luecken") or []}       # einrichten.json "luecken": intentional
    out = []
    fehlen = [k for k in range(min(nummern), nr) if k not in nummern and k not in erklaert and "fehlt:%02d" % k not in ok]
    if fehlen:
        out.append({"schluessel": ["fehlt:%02d" % k for k in fehlen],
                    "text": "%s in der Mappe: dann liegt mehr Holz da, als diese Datei erwartet"
                    % (("Job %s fehlt" if len(fehlen) == 1 else "Jobs %s fehlen") % _nummern_text(fehlen))})
    seite, gl = d.get("aufspannung") or "-", set(gelaufen_extra)
    nie = [x for x in ds if extern.reihe(x["datei"]) < extern.reihe(datei) and (x.get("aufspannung") or "-") == seite
           and not x.get("gefraest") and x["datei"] not in gl and x["datei"] not in ph and not _nur_laser(x)
           and "nie:" + x["datei"] not in ok]
    if nie:
        out.append({"schluessel": ["nie:" + x["datei"] for x in nie],
                    "text": "%s nie gefräst (gleiche Seite): dann liegt mehr Holz da, als diese Datei erwartet"
                    % ", ".join(_stamm(x["datei"]) for x in nie)})
    return out


_IMG = re.compile(r'(<img[^>]*src=")([^"]+)(")')


def extern_html(mid, ordner, e):
    """Schritte eines externen Jobs als HTML; Bilder über /api/mappe/bild (bereit legt sie nach bilder/)."""
    from urllib.parse import quote
    md = extern.schritte_von(Path(ordner) / "extern" / e["datei"])
    h = _md_html(md)
    return _IMG.sub(lambda m: m.group(1) + "/api/mappe/bild?mappe=%s&amp;name=%s" % (quote(mid, safe=""), quote(
        Path(m.group(2)).name)) + m.group(3) if not re.match(r"^[a-z]+:", m.group(2)) else m.group(0), h)


def _tag_vorher(zeit):
    try:
        return (dt.datetime.strptime(zeit[:10], "%Y-%m-%d") - dt.timedelta(days=1)).strftime("%Y-%m-%d")
    except ValueError:
        return ""


def _archiv():
    return _lies_json(ARCHIV_DATEI) or {}


def archivieren(mid, ja=True):
    """Hide a job under "Jobs" (yes) or bring it back. The key is the folder name: if HA moves the folder from _bereit to the milling archive after the evaluation, it stays hidden; a folder of the same name in _bereit and in the archive (BEREIT refreshes both) is the same job."""
    name = ordner_fuer(mid).name
    with _archiv_lock:
        a = _archiv()
        if ja:
            a[name] = {"zeit": time.strftime("%Y-%m-%d %H:%M"), "id": mid}
        else:
            a.pop(name, None)
        _schreiben(ARCHIV_DATEI, a)
    return {"name": name, "archiviert": bool(ja)}


def _schreiben(pfad, daten):
    pfad.parent.mkdir(parents=True, exist_ok=True)
    tmp = pfad.with_name(".%s.%d.tmp" % (pfad.name, os.getpid()))
    tmp.write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(pfad)


LASER_DATEI = APP_DATEN / "laser_je_sha.json"
_laser_cache = None


def _hat_laser(ordner, a):
    """Does a .nc in the folder switch the laser on (M321)? A job running the laser first, then T1, once showed only as CNC.
    Cached per SHA-256 from auftrag.json, also across restarts (laser_je_sha.json): over SMB even a stat costs up to 0.7 s; so each file is read only once."""
    global _laser_cache
    if _laser_cache is None:
        _laser_cache = _lies_json(LASER_DATEI) or {}
    neu = False
    try:
        for d in a.get("dateien", []):
            sha = d.get("sha256")
            if not sha:
                continue
            if sha not in _laser_cache:
                try:
                    _laser_cache[sha] = re.search(rb"(?m)^\s*M321\b",
                                                  (Path(ordner) / "makera" / Path(d["datei"]).name).read_bytes()) is not None
                except (OSError, KeyError):
                    continue
                neu = True
            if _laser_cache[sha]:
                return True
        return False
    finally:
        if neu:
            with _archiv_lock:
                _schreiben(LASER_DATEI, _laser_cache)


def tags_auto(mid, a, ordner=None):
    """Tags the app reads from the folder itself. What it does not know for sure stays empty; the user sets it."""
    text = " ".join([mid, a.get("titel", ""), a.get("name", "")] + [d.get("datei", "") for d in a.get("dateien", [])]).lower()
    art = []
    if "laser" in text or (a.get("dateien") and not a.get("bits")) or (ordner is not None and _hat_laser(ordner, a)):
        art.append("Laser")
    if re.search(r"3d[-_ ]?(probe|taster)|abtast|scan", text):
        art.append("3D Probe")
    if re.search(r"4[-_ .]?(achse|th[-_ ]?axis)|vierte[-_ ]achse|drehachse", text):
        art.append("4th Axis")
    elif a.get("bits"):
        art.append("CNC")
    if "plot" in text:
        art.append("Plotter")
    mat_text = (a.get("material") or "").lower()
    material = [t for t, muster in _MATERIAL_WORTE if re.search(muster, mat_text)]
    return {"art": [t for t in TAGS["art"] if t in art], "material": [t for t in TAGS["material"] if t in material]}


def tags_setzen(mid, art=None, material=None):
    """Set the tags of a job by hand. art and material None → automatic again."""
    name = ordner_fuer(mid).name
    with _archiv_lock:
        t = _lies_json(TAGS_DATEI) or {}
        if art is None and material is None:
            t.pop(name, None)
        else:
            t[name] = {"art": [x for x in TAGS["art"] if x in (art or [])],
                       "material": [x for x in TAGS["material"] if x in (material or [])]}
        _schreiben(TAGS_DATEI, t)
    return t.get(name)


def umbenennen(mid, titel):
    """Set a job's display name in the app; empty → the title from auftrag.json again. Folder, auftrag.json,
    milling archive and Telegram stay untouched (HA finds folders by folder name)."""
    name = ordner_fuer(mid).name
    titel = " ".join(str(titel or "").split())[:80]
    with _archiv_lock:
        n = _lies_json(NAMEN_DATEI) or {}
        if titel:
            n[name] = titel
        else:
            n.pop(name, None)
        _schreiben(NAMEN_DATEI, n)
    return {"name": name, "titel": titel}


def projekt_und_werkstueck(ordner, a):
    """Hierarchy: project → n folders (exactly one workpiece each) → n jobs (files).
    Project = folder under Projects\\\\ from auftrag.json "quelle" (Projects\\\\Sword\\\\fraesen\\\\handle-4axis-v1 →
    "Sword"). Workpiece = folder name without the leading project (Sword-Handle-4-Axis → "Handle 4 Axis");
    if nothing (or only "v2") remains, the job folder without version (abplanen-v2 → "Abplanen")."""
    try:
        Path(ordner).relative_to(HAND)
        return "Laser von Hand", a.get("titel") or Path(ordner).name.replace("_", " ")
    except ValueError:
        pass
    q = str(a.get("quelle") or "").replace("\\", "/")
    m = re.search(r"/Projects/([^/]+)/", q + "/", re.I)
    projekt = m.group(1).replace("_", " ") if m else (a.get("titel") or Path(ordner).name)
    teile = [t for t in re.split(r"[\s_-]+", Path(ordner).name) if t]
    pteile = [t.lower() for t in re.split(r"[\s_-]+", projekt) if t]
    k = 0
    while k < len(teile) and k < len(pteile) and teile[k].lower() == pteile[k]:
        k += 1
    rest = " ".join(teile[k:]) if k == len(pteile) else " ".join(teile)
    if not rest or re.fullmatch(r"v\d+", rest, re.I):
        job = q.rstrip("/").split("/")[-1] if m else ""
        job = re.sub(r"[-_]v\d+$", "", job, flags=re.I)
        rest = " ".join(t for t in re.split(r"[\s_-]+", job) if t).capitalize() or "Hauptteil"
    return projekt, rest


def _anzeigename(ordner, a, namen=None):
    namen = _lies_json(NAMEN_DATEI) or {} if namen is None else namen
    return namen.get(Path(ordner).name) or a.get("titel", Path(ordner).name)


def _ablauf_alle():
    global _ablauf_cache
    if _ablauf_cache is None:
        _ablauf_cache = _lies_json(ABLAUF_DATEI) or {}
    return _ablauf_cache


def _ablauf_merken(sha, ab):
    c = _ablauf_alle()
    if sha and c.get(sha) != ab:
        c[sha] = ab
        with _archiv_lock:
            _schreiben(ABLAUF_DATEI, c)
    return ab


def ablauf_vorwaermen():
    """Beim Serverstart im Hintergrund: Abschnitte aller Dateien einmal rechnen (danach aus ablauf_je_sha.json)."""
    for _mid, ordner, _ort in mappen_ordner():
        a = _lies_json(ordner / "auftrag.json") or {}
        for d in a.get("dateien", []):
            sha, nc = d.get("sha256"), ordner / "makera" / d.get("datei", "")
            if sha and sha not in _ablauf_alle() and nc.is_file():
                try:
                    _ablauf_merken(sha, bahn.ablauf(bahn.lesen(nc)))
                except (OSError, ValueError, KeyError):
                    continue


def versionen(a):
    """Version per file, so that one can see when the job was computed and which version it is: v1 is the
    first version, each new SHA of exactly this file in auftrag.json (fassungen, oldest first) counts one up."""
    out = {}
    for d in a.get("dateien", []):
        shas = []
        for f in a.get("fassungen") or []:
            s = (f.get("dateien") or {}).get(d.get("datei"))
            if s and s not in shas:
                shas.append(s)
        cur = d.get("sha256")
        out[d.get("datei")] = shas.index(cur) + 1 if cur in shas else len(shas) + 1
    return out


def berechnet(nc):
    """When the planning wrote the .nc (modification time; bereit/mappe copy with copy2, so the time is kept)."""
    try:
        return dt.datetime.fromtimestamp(Path(nc).stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return ""


_BILD = re.compile(r"^(aufbau|ergebnis)_(.+?)(?:_(schraeg|oben|unten))?\.(svg|png)$")


def bilder_von(m):
    """Images of a folder generated by vibemill (app/bilder.py): {"aufbau": {file stem: name},
    "ergebnis": {part: [names in the order oblique, top, bottom]}}. Part = file stem or "gesamt"."""
    out = {"aufbau": {}, "ergebnis": {}, "ende": []}
    try:
        namen = sorted(os.listdir(m / "bilder"))
    except OSError:
        return out
    reihe = {"schraeg": 0, "oben": 1, "unten": 2}
    for n in namen:
        t = _BILD.match(n)
        if not t:
            continue
        if t.group(1) == "aufbau":
            out["aufbau"][t.group(2)] = n
        elif t.group(3):
            out["ergebnis"].setdefault(t.group(2), []).append(n)
    for k in out["ergebnis"]:
        out["ergebnis"][k].sort(key=lambda n: reihe.get(_BILD.match(n).group(3), 9))
    # Endergebnis je Teil = Stand nach dessen letztem Job (bilder/ergebnis.json, app/bilder.rendern); ohne Liste: alle
    teile = (_lies_json(m / "bilder" / "ergebnis.json") or {}).get("teile") or [[k] for k in sorted(out["ergebnis"])]
    out["ende"] = [out["ergebnis"][t[-1]][0] for t in teile if t and out["ergebnis"].get(t[-1])]
    return out


def _auf_karte_fn():
    """→ f(mid, ordner, auftrag, datei, sha, blatt, ext): "da" | "alt" | "fehlt" | "selbst". Reads
    hochgeladen.jsonl and the deletion notes once per call of liste(), not per job.
    selbst: vibemill uploads its own copy at start (height map z_bezug, rotated after the towers measurement)."""
    from .. import hochladen
    from . import archiv, gedreht, karte, messen
    logs, gel, mess = {}, karte._kurz_dict(karte._geloescht(), zeit=True), {}

    def log(hist):
        if str(hist) not in logs:
            d = {}
            try:
                zeilen = (Path(hist) / "hochgeladen.jsonl").read_text(
                    encoding="utf-8", errors="replace").splitlines()
            except OSError:
                zeilen = []
            for z in zeilen:
                try:
                    e = json.loads(z)
                except ValueError:
                    continue
                if e.get("maschine"):
                    d[karte.kurz(e["maschine"])] = e
            logs[str(hist)] = d
        return logs[str(hist)]

    def f(mid, m, a, datei, sha, blatt, ext):
        if (blatt or {}).get("z_bezug"):
            return "selbst"
        if any(isinstance(x.get("messen"), dict) for x in a.get("extern") or []):
            if "alle" not in mess:
                mess["alle"] = messen._lies()
            if gedreht.noetig(messen.korrektur_fuer(m, a, datei, mess["alle"])):
                return "selbst"
        pfad = "%s/%s/%s" % (hochladen.ZIEL, hochladen.ordnername(a.get("name") or Path(m).name), datei)
        e = log(HAND / ".fraes-history" if ist_hand(mid) else archiv.intern()).get(karte.kurz(pfad))
        if not e:
            return "fehlt"
        g = gel.get(karte.kurz(pfad))
        if (g and str(g.get("zeit", "")) > str(e.get("zeit", ""))) or hochladen.offen(pfad):
            return "fehlt"
        return "da" if e.get("sha256") and e.get("sha256") == sha else "alt"
    return f


def liste(offen=None):
    """offen: assigned open runs of the milling archive [{mappe, datei, lauf}] (for the ✓ per job)."""
    out = []
    auf_karte = _auf_karte_fn()
    archiv = _archiv()
    hand = _lies_json(TAGS_DATEI) or {}
    namen = _lies_json(NAMEN_DATEI) or {}
    eigene = _lies_json(GEFRAEST_DATEI) or {}
    ext_alle = _lies_json(EXTERN_DATEI) or {}
    kat = fraeser.katalog()
    for mid, m, ort in mappen_ordner():
        a = _lies_json(m / "auftrag.json") or {}
        fb = _lies_json(m / "feedback.json") or []
        projekt, werkstueck = projekt_und_werkstueck(m, a)
        gf = gefraest(m, a, fb, offen, eigene)
        vs = versionen(a)
        ext = extern_jobs(m, a, ext_alle)
        app = einrichten(m, a)
        ph = platzhalter(app, a, gf)
        if any(p["auto"] and not p["da"] for p in ph):
            from . import nachrechnen
            for p in ph:
                p["stand"] = nachrechnen.stand_von(mid, p["datei"]) if p["auto"] else None
                p["vorab"] = nachrechnen.vorab_feld(mid, p) if p.get("vorab_spec") else None
        out.append({"id": mid, "name": a.get("name", m.name), "titel": _anzeigename(m, a, namen),
                    "projekt": projekt, "werkstueck": namen.get(m.name) or werkstueck,
                    "titel_mappe": a.get("titel", m.name), "umbenannt": m.name in namen, "ort": ort,
                    "erstellt": a.get("erstellt", ""), "material": a.get("material", ""),
                    "laufzeit_min": a.get("laufzeit_min"), "dateien": len(a.get("dateien", [])),
                    "bits": [{"t": b.get("t"), "name": b.get("name", ""),          # Tin like mappe(): if missing, from the catalog
                              "dose": b.get("dose") or kat.get(b.get("fraeser") or "", {}).get("dose", "")}
                             for b in a.get("bits", [])],
                    "bewertungen": [{"datei": e.get("datei"), "ergebnis": e.get("ergebnis"),
                                     "sterne": e.get("sterne")} for e in fb],
                    "aufnahmen": sum(1 for e in fb if any(str(v).endswith("Zeitraffer.mp4") for v in e.get("videos", []))),
                    "jobs": zusammen([{"nr": i + 1, "datei": d.get("datei", ""), "ablauf": _ablauf_alle().get(d.get("sha256") or ""),
                                       "laufzeit_min": d.get("laufzeit_min"), "gefraest": gf.get(d.get("datei", "")),
                                       "version": vs.get(d.get("datei", ""), 1), "sperre": sperre(ext, d.get("datei", ""), ph),
                                       "karte": auf_karte(mid, m, a, d.get("datei", ""), d.get("sha256"),
                                                          ((app or {}).get("dateien") or {}).get(d.get("datei", "")), ext)}
                                      for i, d in enumerate(a.get("dateien", []))], ext + ausstehend_jobs(ph)),
                    "fassung": fassung(a),
                    "app": (m / "einrichten.json").exists(), "archiviert": m.name in archiv,
                    "tags": hand.get(m.name) or tags_auto(mid, a, m), "tags_hand": m.name in hand,
                    "ergebnis": bilder_von(m)["ende"]})          # per part the final result (oblique)
    return out


def stock_aus(material):
    """'Massaranduba 300 × 145,5 × 20,8–21,8 mm' -> [300, 145.5, 20.8] (erste Zahl eines Bereichs), sonst None."""
    # "250 x 197 x ca. 17 mm": "ca."/"approx." before a number only gets in the way
    text = re.sub(r"\b(?:ca\.?|etwa|ungef\.?)\s*(?=\d)", "", (material or "").replace("–", "-"), flags=re.I)
    m = _MASS.search(text)
    if m:
        return [float(g.replace(",", ".")) for g in m.groups()]
    # "Plywood 3-ply 4.3 mm, 6 blanks of 290 × 185 mm each": area and thickness separate
    f = re.search(r"(\d+(?:[.,]\d+)?)\s*[x×]\s*(\d+(?:[.,]\d+)?)\s*mm", text)
    rest = text[:f.start()] + text[f.end():] if f else ""
    d = re.search(r"(\d+(?:[.,]\d+)?)\s*mm", rest)
    if f and d and float(d.group(1).replace(",", ".")) < 60:
        return [float(f.group(1).replace(",", ".")), float(f.group(2).replace(",", ".")), float(d.group(1).replace(",", "."))]
    return None


def _verwechslung(bit, verfuegbar):
    """Other existing cutters with the same tin color or the same diameter and type (W05, E20261124-04)."""
    out = []
    for f in verfuegbar:
        if f["id"] == bit.get("fraeser"):
            continue
        gleich_dose = f.get("dose") and f.get("dose") == bit.get("dose")
        gleich_form = abs(float(f.get("d", 0)) - float(bit.get("d") or 0)) < 1e-6 and f.get("typ") == bit.get("typ")
        if gleich_dose or gleich_form:
            grund = []
            if gleich_dose:
                grund.append("auch %s Dose" % f["dose"])
            if gleich_form:
                grund.append("gleicher Ø %s" % f.get("d"))
            out.append({"id": f["id"], "name": f["name"], "etikett": f.get("etikett", ""),
                        "erkennung": f.get("erkennung", ""), "grund": ", ".join(grund)})
    return out


def _anleitung_abschnitt(auftrag, datei):
    """Section of EINRICHTEN.md that mentions this file (from its heading to the next one of equal level)."""
    q = auftrag.get("anleitung_quelle")
    if not q:
        return ""
    try:
        text = pfade.lokal(q).read_text(encoding="utf-8")
    except OSError:
        return ""
    zeilen = text.splitlines()
    stamm = Path(datei).stem
    for i, z in enumerate(zeilen):
        if z.lstrip().startswith("#") and (datei in z or stamm in z):
            ebene = len(z) - len(z.lstrip("#"))
            j = i + 1
            while j < len(zeilen):
                zz = zeilen[j]
                if zz.startswith("#") and len(zz) - len(zz.lstrip("#")) <= ebene:
                    break
                j += 1
            return "\n".join(zeilen[i:j]).strip()
    # no heading: all paragraphs that mention the file
    absaetze = [a for a in text.split("\n\n") if datei in a or stamm in a]
    return "\n\n".join(absaetze[:4]).strip()


def _md_html(md_text):
    import markdown
    return markdown.markdown(md_text or "", extensions=["tables", "sane_lists"])


def aufspannung_von(datei):
    """Same setup = same group. File names with _A_/_B_ or seite_a/seite_b separate the sides."""
    # A single letter only in CAPITALS (01_B_…, 03_A_…). In lowercase they are part letters (01_birdhouse_a_
    # side_wall_right = part a), not sides; otherwise the assistant would wrongly report "UMSPANNEN" there.
    m = re.search(r"(?:^|_)seite_?([abAB])(?:_|\.|$)", datei, re.I) or re.search(r"(?:^|_)([AB])(?:_)", datei)
    return m.group(1).upper() if m else "-"


def mappe(mid, offen=None):
    m = ordner_fuer(mid)
    a = _lies_json(m / "auftrag.json") or {}
    gf = gefraest(m, a, None, offen)
    vs = versionen(a)
    bilder = bilder_von(m)
    app = einrichten(m, a)
    ph = platzhalter(app, a, gf)
    if any(p["auto"] for p in ph):                             # also with .nc: eigene_sperre needs the state
        from . import nachrechnen                              # hier: nachrechnen liest selbst mappen
        for p in ph:
            p["stand"] = nachrechnen.stand_von(mid, p["datei"]) if p["auto"] else None
            p["vorab"] = nachrechnen.vorab_feld(mid, p) if p.get("vorab_spec") else None
    verfuegbar = fraeser.verfuegbar()
    kat = fraeser.katalog()
    bits = {}
    for b in a.get("bits", []):
        if b.get("t") is None:
            continue
        b = dict(b)
        t = kat.get(b.get("fraeser") or "", {})
        for k in ("typ", "winkel", "spitze", "d", "l", "erkennung", "dose", "etikett", "name", "schaft"):   # schaft: Spannzange
            if b.get(k) in (None, "") and t.get(k) not in (None, ""):
                b[k] = t[k]
        bits[int(b["t"])] = b
    stock = (app or {}).get("stock") or stock_aus(a.get("material", ""))
    fs = fassung(a)
    ext = extern_jobs(m, a)
    from . import messen                                      # hier: messen liest selbst mappen
    messungen = messen._lies() if ext else {}
    dateien = []
    for i, d in enumerate(a.get("dateien", [])):
        nc = m / "makera" / d["datei"]
        info = bahn.lesen(nc) if nc.exists() else None
        blatt = (app or {}).get("dateien", {}).get(d["datei"]) if app else None
        werkzeuge = []
        for t in (info["werkzeuge"] if info else d.get("werkzeuge", [])):
            b = dict(bits.get(int(t), {"t": t, "name": d.get("beschriftung", {}).get(str(t), "T%s" % t)}))
            b["verwechslung"] = _verwechslung(b, verfuegbar) if b.get("fraeser") else []
            werkzeuge.append(b)
        g1_min = info["g1_min"] if info else None
        eintrag = {
            "nr": i + 1, "datei": d["datei"], "sha256": d.get("sha256", ""), "kopf": d.get("kopf", []),
            "laufzeit_min_mappe": d.get("laufzeit_min"),
            "laufzeit_min_modell": round(info["dauer_s"] / 60.0, 1) if info else None,
            "werkzeuge": werkzeuge, "g1_min": g1_min, "g1_max": info["g1_max"] if info else None,
            "laser": bool(info and info["laser"]),
            "ablauf": _ablauf_merken(d.get("sha256"), bahn.ablauf(info)) if info else [],
            "ereignisse": info["ereignisse"] if info else [],
            "aufspannung": (blatt or {}).get("aufspannung") or aufspannung_von(d["datei"]),
            "pfad_karte": "gcodes → %s → %s" % (a.get("name", m.name), d["datei"]),
            "fassung": ("neu" if fs and d["datei"] in fs["neu"] else "geaendert" if fs and d["datei"] in fs["geaendert"]
                        else None),
            "gefraest": gf.get(d["datei"]),
            "version": vs.get(d["datei"], 1), "berechnet": berechnet(nc),      # v2 · when the planning wrote it
            # app/bilder.py: Aufbau-Zeichnung dieser Datei, Endergebnis ihres Teils (eigenes Brett oder „gesamt“)
            "aufbau_bild": bilder["aufbau"].get(Path(d["datei"]).stem, ""),
            "ergebnis_bilder": bilder["ergebnis"].get(Path(d["datei"]).stem) or [],      # Stand nach diesem Job
            "sperre": sperre(ext, d["datei"], ph),     # placeholder before it is missing / external job open or hardening
            "korrektur": messen.korrektur_fuer(m, a, d["datei"], messungen) if ext else None,   # towers re-measured
        }
        if blatt:
            eintrag["blatt"] = blatt                                  # complete, computed by the app
        elif info and info.get("dreh"):
            # 4th axis without its own sheet (otherwise "Anchor 1" and "L-angle" showed up and were read as clamps and angle also for the jobs in the chuck): values of the 4th Axis Module instead of bed and anchor 1
            eintrag["blatt"] = dict(BLATT_DREH, stock=stock)
            eintrag["anleitung_html"] = _md_html(_anleitung_abschnitt(a, d["datei"]))
        else:
            eintrag["blatt"] = {
                "stock": stock, "origin": "Anchor 1, Versatz X 0 / Y 0 (Regel S04), außer die Anleitung sagt anderes",
                "z_probe": ("Makera misst „Relative to Path Origin“ ab dem kleinsten Fräsbahn-Punkt dieser Datei: "
                            "X %.2f / Y %.2f. Den Versatz nennt die Anleitung." % (g1_min[0], g1_min[1]))
                if g1_min and g1_min[0] is not None else "siehe Anleitung",
                "leveling": "aus (Regel S08), außer die Anleitung sagt anderes",
                "winkel": "siehe Anleitung", "danach": "",
                "quelle": "zusammengesetzt aus auftrag.json, G-Code und Bestand; Abschnitt der Anleitung darunter",
            }
            eintrag["anleitung_html"] = _md_html(_anleitung_abschnitt(a, d["datei"]))
        dateien.append(eintrag)
    for x in ext:
        x["schritte_html"] = extern_html(mid, m, x)
        x["version"] = 1
        if x.get("messen"):
            x["messung"] = messen.letzte(m.name, x["datei"], messungen)
    projekt, werkstueck = projekt_und_werkstueck(m, a)
    return {"id": mid, "name": a.get("name", m.name), "titel": _anzeigename(m, a), "titel_mappe": a.get("titel", m.name),
            "projekt": projekt, "werkstueck": werkstueck,
            "material": a.get("material", ""), "stock": stock, "erstellt": a.get("erstellt", ""),
            "laufzeit_min": a.get("laufzeit_min"), "pdf": a.get("pdf", ""), "quelle": a.get("quelle", ""),
            "bits": list(bits.values()), "dateien": dateien, "app": bool(app), "fassung": fs,
            "checkliste": (app or {}).get("checkliste") or CHECKLISTE,
            # externe Jobs (Tischarbeit) getrennt: aufspannen, bilder, lauf, start lesen 'dateien' als .nc; die App
            # bekommt beides zusammen (server /api/mappe, zusammen())
            "extern": ext,
            # Placeholders (einrichten.json "ausstehend"): all of them, and those without .nc as jobs for the app's list
            "platzhalter": ph, "ausstehend": ausstehend_jobs(ph),
            # intentional number gaps (einrichten.json "luecken"): no "Jobs … missing" warning at start
            "luecken": [{"nr": k, "grund": g} for k, g in sorted(extern.luecken(app)[0].items())],
            "bewertungen": _lies_json(m / "feedback.json") or []}


# Default sheet of a file with A words (bahn.lesen → dreh), if einrichten.json says nothing for it
BLATT_DREH = {
    "origin": "4th Axis: X0 = freies Werkstückende (D ab dem silbernen Kasten), Y/Z = Drehachse",
    "z_probe": "automatisch am Modul (4th Axis)",
    "leveling": "aus (4. Achse)",
    "winkel": "ab (4. Achse: Werkstück im Futter, kein L-Winkel, keine Pratzen)",
    "halten": "Spannzapfen im Futter der 4. Achse",
    "danach": "",
    "quelle": "4.-Achs-Standard (G-Code mit A-Wörtern), Abschnitt der Anleitung darunter",
}


CHECKLISTE = [
    "Brett liegt am L-Winkel (Anker 1), vollflächig auf Doppelklebeband (H03)",
    "MDF-Opferplatte liegt drunter (H06), Längentaster hinten mittig ist frei",
    "Richtiger Fräser: Dosenfarbe UND Etikett geprüft, Kragen sitzt",
    "Staubhaube zu, Sauger an der Haube",
    "CarveraCam fest, nichts kann auf den Notaus fallen",
    "Brille auf (Laser: Laserschutzbrille)",
]


def nc_pfad(mid, datei):
    m = ordner_fuer(mid)
    p = m / "makera" / Path(datei).name
    if not p.exists():
        raise KeyError(datei)
    return p

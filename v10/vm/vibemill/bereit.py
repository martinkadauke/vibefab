# -*- coding: utf-8 -*-
"""Hand-over of a milling job to the milling archive (FRAESARCHIV.md, skill /fraesjob). [A16]

    vibemill bereit <Job-Ordner> [--bit 1=spiral_o_3175x25 …] [--name …] [--titel …] [--material …] [--nur-pruefen]

Every planning session (Claude Code) ends a job with this. bereit checks the job folder against what the automation needs and says BEREIT or exactly what is missing:
- the .nc of this job, none with "M6 T<n>" [S01], each with at least one tool change "T<n> M6"
- no VERALTET.md in the folder [A04]
- an instruction file (EINRICHTEN.md …) that begins with "# Titel"
- every T number assigned to a catalog cutter that is in stock. The assignment comes from planning, never guessed.
- Placeholders for jobs that only arise from measured values (einrichten.json) may stand without a .nc:
    "dateien": {"03_….nc": {"ausstehend": true, "wartet_auf": "01_….nc", "grund": "…", "sitzung": "<Claude-Sitzung>"}}
  vibemill then blocks all jobs with a higher number until 03 is in the folder and has run.
- no gap in numbering: between the first and last number every one has a .nc, an EXTERN job or a placeholder. An intentional gap is declared in einrichten.json: "luecken": {"06-08": "reason"}.
If everything is there, bereit builds the folder (mappe.py) at CNC/_bereit/<Name>. If folders with these files already exist, in _bereit or in the archive, it brings them up to date. In the archive, videos and ratings stay in place. This also completes a folder that the studio notifier built without cutters, or a run that was stored without a folder.
bereit remembers the settings (name, title, material, description, cutters) in <Job-Ordner>/mappe.json. The studio notifier also builds from it if a file is started for which no folder exists yet.
"""
import hashlib
import json
import math
import os
import re
from pathlib import Path

from . import extern, fraeser, pfade  # load mappe (Markdown, Edge) only when checking: the studio notifier imports this module

VORGABE = "mappe.json"
ANLEITUNGEN = ("EINRICHTEN.md", "ANLEITUNG.md", "Anleitung.md", "README.md")
BILDER = (".png", ".jpg", ".jpeg")
FELDER = ("name", "titel", "material", "beschreibung")
NAME_OK = re.compile(r"^[A-Za-z0-9ÄÖÜäöüß_-]{2,60}$")          # as mappe.NAME_OK
_M6T = re.compile(r"\bM0?6[ \t]*T\d")                            # as mappe.erstellen [S01]
_LASER = re.compile(r"^[ \t]*M321\b", re.M)                       # Lasermodul anfordern
_WECHSEL = re.compile(r"^T\d+\s*M0*6\b")
_FRAGE = re.compile(r"^M493\.2\s*T-1$")


def wechsel_ohne_frage(text):
    """[M13] Lines with "T<n> M6" that are not preceded by "M493.2 T-1" (blank and comment lines in between do not count). The mill must always ask whether the right tool is already in: it remembers its tool (M13) and changes without asking when the number is the same (firmware: M6 only if new != active)."""
    out, vorher = [], ""
    for ln, roh in enumerate(text.splitlines(), 1):
        z = re.sub(r"\([^)]*\)", "", roh).split(";", 1)[0].strip().upper()
        if not z:
            continue
        if _WECHSEL.match(z) and not _FRAGE.match(vorher):
            out.append(ln)
        vorher = z
    return out
_ARCHIV = "[0-9][0-9][0-9][0-9]/[0-9][0-9]/*"
LOCH_LUFT = 5.0          # probe point as far from the hole edge as in vibeFab (werkstatt_eingang._loch)


def loch_umrisse(liste):
    """einrichten.json "stock_loecher" (what is already missing from the board, mm from the front-left board corner, as the board lies for this file): per hole [x, y, L, B], [[x, y], …] or {"zug": [[x, y, b], …]} (b as in DXF: arc 4·atan(b), > 0 counterclockwise) -> outlines as corner points. Unreadable -> ValueError."""
    out = []
    for q in liste or []:
        try:
            if isinstance(q, dict):
                zug = [[float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 and p[2] else 0.0] for p in q["zug"]]
                pk = []
                for i, (x0, y0, b) in enumerate(zug):
                    x1, y1 = zug[(i + 1) % len(zug)][:2]
                    pk.append([x0, y0])
                    if abs(b) > 1e-7:            # arc in pieces ≤ 0.05 mm from the curve
                        h = (1 - b * b) / (4 * b)
                        cx, cy = (x0 + x1) / 2 - (y1 - y0) * h, (y0 + y1) / 2 + (x1 - x0) * h
                        r, a, w = math.hypot(x0 - cx, y0 - cy), math.atan2(y0 - cy, x0 - cx), 4 * math.atan(b)
                        n = max(1, math.ceil(abs(w) / (2 * math.acos(max(-1.0, 1 - min(0.05, r) / r))))) if r > 1e-9 else 1
                        pk += [[cx + r * math.cos(a + w * k / n), cy + r * math.sin(a + w * k / n)] for k in range(1, n)]
            elif len(q) >= 3 and isinstance(q[0], (list, tuple)):
                pk = [[float(p[0]), float(p[1])] for p in q]
            else:
                x, y, l, b = (float(v) for v in q[:4])
                if l <= 0 or b <= 0:
                    raise ValueError
                pk = [[x, y], [x + l, y], [x + l, y + b], [x, y + b]]
        except (TypeError, ValueError, IndexError, KeyError):
            raise ValueError("stock_loecher: %r ist kein Loch ([x, y, L, B], [[x, y], …] oder {\"zug\": …})" % (q,))
        if len(pk) < 3:
            raise ValueError("stock_loecher: %r hat weniger als drei Ecken" % (q,))
        out.append(pk)
    return out


def im_loch(umrisse, x, y, luft=LOCH_LUFT):
    """Is the point (from the board corner) inside a hole or closer than luft to its edge?"""
    for P in umrisse:
        drin, best = False, float("inf")
        for i in range(len(P)):
            (ax, ay), (bx, by) = P[i], P[(i + 1) % len(P)]
            if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
                drin = not drin
            dx, dy = bx - ax, by - ay
            t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
            best = min(best, math.hypot(ax + t * dx - x, ay + t * dy - y))
        if drin or best < luft:
            return True
    return False


# ------------------------------------------------------------------------------------------- kleine Helfer
def _sha(pfad):
    return hashlib.sha256(Path(pfad).read_bytes()).hexdigest()


def _auftrag(ordner):
    try:
        a = json.loads((Path(ordner) / "auftrag.json").read_text(encoding="utf-8"))
        return a if isinstance(a, dict) else None
    except (OSError, ValueError):
        return None


def gleicher_ordner(a, b):
    """The same folder, even if it is written once as "//server/…" and once as "\\\\\\\\SERVER\\\\…"."""
    if not a or not b:
        return False
    a, b = pfade.lokal(a), pfade.lokal(b)                 # in the container: Windows name -> mounted path
    return os.path.normcase(os.path.normpath(str(a))) == os.path.normcase(os.path.normpath(str(b)))


_FASSUNG = re.compile(r"[-_ ]?v\d+$", re.I)


def gleiches_werkstueck(a, b):
    """Two versions of the same workpiece (skill /fraesjob: a new version = a new folder <workpiece>-v<N+1>):
    same parent folder, name equal except for "-vN", e.g. fraesen/birdhouse-house-v1 and fraesen/birdhouse-house-v2."""
    if not a or not b:
        return False
    a, b = Path(pfade.lokal(a)), Path(pfade.lokal(b))
    norm = lambda p: os.path.normcase(os.path.normpath(str(p)))       # noqa: E731
    stamm_a, stamm_b = _FASSUNG.sub("", a.name).lower(), _FASSUNG.sub("", b.name).lower()
    return bool(stamm_a) and norm(a.parent) == norm(b.parent) and stamm_a == stamm_b


def vorgaenger(cnc, name, ordner):
    """The previous folder of this workpiece: _bereit/<name>, otherwise the newest one of the same name in the archive (after a
    "good" result HA moves the folder there). Only if it comes from this folder or from another version of the same
    workpiece. {pfad, auftrag} or None."""
    cnc = Path(cnc)
    kandidaten = [cnc / "_bereit" / name]
    try:
        kandidaten += sorted((p for p in cnc.glob(_ARCHIV) if p.name == name), reverse=True)
    except OSError:
        pass
    for o in kandidaten:
        a = _auftrag(o)
        if a and (gleicher_ordner(a.get("quelle"), ordner) or gleiches_werkstueck(a.get("quelle"), ordner)):
            return {"pfad": o.relative_to(cnc).as_posix(), "auftrag": a}
    return None


def fassung_vergleichen(alt_auftrag, dateien):
    """What the new files change compared with the previous folder (per file name, via SHA-256)."""
    alt = {d.get("datei"): d.get("sha256") for d in (alt_auftrag or {}).get("dateien", [])}
    neu = {d["datei"]: d["sha256"] for d in dateien}
    return {"geaendert": [n for n in neu if n in alt and alt[n] != neu[n]], "neu": [n for n in neu if n not in alt],
            "gleich": [n for n in neu if alt.get(n) == neu[n]], "entfallen": [n for n in alt if n not in neu]}


def fassungen_fortschreiben(alt_auftrag, dateien):
    """List of earlier versions for auftrag.json ('fassungen', oldest first, at most 10). The app uses it to show
    which jobs are new or changed since the last version."""
    if not alt_auftrag:
        return []
    liste = list(alt_auftrag.get("fassungen") or [])
    u = fassung_vergleichen(alt_auftrag, dateien)
    if u["geaendert"] or u["neu"] or u["entfallen"]:
        liste.append({"quelle": alt_auftrag.get("quelle", ""), "erstellt": alt_auftrag.get("erstellt", ""),
                      "dateien": {d.get("datei"): d.get("sha256") for d in alt_auftrag.get("dateien", [])}})
    return liste[-10:]


def lauf_im_container():
    """What the vibemill app is currently running ({mappe, datei, status}) or None (not reachable)."""
    import urllib.request
    from . import hochladen
    if not hochladen.SERVER:
        return None
    try:
        with urllib.request.urlopen(hochladen.SERVER + "/api/status", timeout=4) as antwort:
            return (json.loads(antwort.read().decode("utf-8")) or {}).get("lauf")
    except (OSError, ValueError):
        return None


def anleitung_finden(ordner):
    """(path, '') or (None, problem): fixed names first, otherwise the only .md in the folder."""
    ordner = Path(ordner)
    for n in ANLEITUNGEN:
        if (ordner / n).is_file():
            return ordner / n, ""
    mds = sorted(p for p in ordner.glob("*.md") if p.name.upper() != "VERALTET.MD" and not extern.ist_extern(p.name))
    if len(mds) == 1:
        return mds[0], ""
    if mds:
        return None, "mehrere .md (%s), keine heißt EINRICHTEN.md" % ", ".join(p.name for p in mds)
    return None, "keine Anleitung: EINRICHTEN.md fehlt"


def titel_aus(anleitung, nc):
    """Title: first heading of the instructions (up to " · "), otherwise the file name without the number ("01_figure_wood" -> "Figure Wood")."""
    if anleitung:
        for zeile in Path(anleitung).read_text(encoding="utf-8", errors="replace").splitlines():
            if zeile.startswith("# "):
                t = re.sub(r"[*`_]", "", zeile[2:].split(" · ")[0]).strip()
                if t:
                    return t
                break
    worte = [w for w in re.split(r"[_\-\s]+", re.sub(r"^\d+[_\-\s]*", "", Path(nc).stem)) if w]
    return " ".join(w[:1].upper() + w[1:] for w in worte) or Path(nc).parent.name


def name_aus(titel):
    n = re.sub(r"_+", "_", re.sub(r"[^A-Za-z0-9ÄÖÜäöüß_-]", "_", titel)).strip("_-")[:60].rstrip("_-")
    return n if len(n) >= 2 else "Auftrag"


def vorgabe_lesen(ordner):
    try:
        v = json.loads((Path(ordner) / VORGABE).read_text(encoding="utf-8"))
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def vorgabe_mischen(alt, neu):
    """mappe.json + neue Angaben. Leerer Wert löscht ('--material ""', '--bit 2=')."""
    v = {k: str(alt[k]) for k in FELDER if alt.get(k)}
    bits = {str(t): str(f) for t, f in (alt.get("bits") or {}).items() if f}
    for k in FELDER:
        if (neu or {}).get(k) is not None:
            if neu[k]:
                v[k] = str(neu[k])
            else:
                v.pop(k, None)
    for t, f in ((neu or {}).get("bits") or {}).items():
        if f:
            bits[str(t)] = str(f)
        else:
            bits.pop(str(t), None)
    if bits:
        v["bits"] = dict(sorted(bits.items(), key=lambda kv: (not kv[0].isdigit(), int(kv[0]) if kv[0].isdigit() else 0)))
    return v


def fingerabdruck(dateien, anleitung, bilder, v, titel, ext=None):
    """Everything that goes into the folder. Equal = the folder is up to date (auftrag.json 'eingaben')."""
    teile = {"nc": [[d["datei"], d["sha256"]] for d in dateien], "anleitung": _sha(anleitung) if anleitung else "",
             "bilder": [[Path(p).name, _sha(p)] for p in bilder], "bits": v.get("bits", {}), "titel": titel,
             "material": v.get("material", ""), "beschreibung": v.get("beschreibung", "")}
    if ext:                                   # only with external jobs: old folders keep their fingerprint
        teile["extern"] = [[e["datei"], e["sha256"]] for e in ext]
    return hashlib.sha256(json.dumps(teile, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def mappen_suchen(cnc, shas, fp=""):
    """Folders whose files all belong to this job, in _bereit and in the archive. An archive folder without auftrag.json
    (run filed without a folder) counts via its makera/*.nc. Never _fehlgeschlagen: everything there stays as it ran."""
    cnc, out = Path(cnc), []
    for muster, archiv in (("_bereit/*", False), (_ARCHIV, True)):
        try:
            ordner = sorted(p for p in cnc.glob(muster) if p.is_dir())
        except OSError:
            continue
        for o in ordner:
            a = _auftrag(o)
            if a is not None:
                eigene = {d.get("sha256") for d in a.get("dateien", [])}
            elif archiv:
                eigene = {_sha(p) for p in (o / "makera").glob("*.nc")}
            else:
                continue
            if eigene and eigene <= set(shas):
                out.append({"pfad": o.relative_to(cnc).as_posix(), "archiviert": archiv, "auftrag": a is not None,
                            "aktuell": bool(a and fp and a.get("eingaben") == fp), "pdf_alt": (a or {}).get("pdf", "")})
    return out


def _json_schreiben(pfad, daten):
    tmp = pfad.with_name(".%s.tmp" % pfad.name)
    tmp.write_text(json.dumps(daten, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, pfad)


# ------------------------------------------------------------------------------------------- Remembered BEREIT
# `vibemill hochladen` used to re-check all eleven files (up to 36 MB) in full, 1½–3 min without output.
# The session aborted with a timeout before the job was queued. So a BEREIT from this machine stays valid for hochladen for a few
# hours, as long as nothing changed in the job folder, in vibemill (code, data, rules) or in the folder. Position, backing, travel and clamps are re-checked by the start anyway (steuerung.startplan).
STEMPEL = Path.home() / ".vibemill" / "bereit_stempel.json"
STEMPEL_STUNDEN = 6


def _ordner_stand(ordner):
    out = {}
    for p in sorted(Path(ordner).rglob("*")):
        try:
            if p.is_file():
                st = p.stat()
                out[p.relative_to(ordner).as_posix()] = [st.st_size, st.st_mtime_ns]
        except OSError:
            pass
    return out


def _code_stand():
    wurzel = Path(__file__).resolve().parent
    h = hashlib.sha256()
    for p in sorted([*wurzel.rglob("*.py"), *wurzel.parent.glob("daten/*.toml"), *wurzel.parent.glob("regeln/*.toml")]):
        try:
            st = p.stat()
        except OSError:
            continue
        h.update(("%s|%d|%d\n" % (p.as_posix(), st.st_size, st.st_mtime_ns)).encode("utf-8"))
    return h.hexdigest()


def _stempel_schluessel(ordner, cnc):
    return "%s|%s" % (str(ordner).replace("\\", "/").rstrip("/").lower(), str(cnc).replace("\\", "/").lower())


def stempeln(b, ordner, cnc):
    """After BEREIT with an up-to-date folder, remember the folder state (for hochladen). On error: remember nothing."""
    m = next((m["pfad"] for m in b.get("mappen") or [] if m.get("aktuell")), None)
    if b.get("fehlt") or not m or not b.get("eingaben"):
        return
    import time
    try:
        alle = json.loads(STEMPEL.read_text(encoding="utf-8")) if STEMPEL.exists() else {}
        jetzt = time.time()
        alle = {k: s for k, s in alle.items() if jetzt - s.get("zeit", 0) < STEMPEL_STUNDEN * 3600}
        alle[_stempel_schluessel(ordner, cnc)] = {
            "zeit": jetzt, "stand": _ordner_stand(ordner), "code": _code_stand(), "mappe": m,
            "eingaben": b["eingaben"], "titel": b.get("titel", ""), "name": b.get("name", ""),
            "hinweise": list(b.get("hinweise") or [])}
        STEMPEL.parent.mkdir(parents=True, exist_ok=True)
        _json_schreiben(STEMPEL, alle)
    except (OSError, ValueError, AttributeError):
        pass


def gemerkt(ordner, cnc=None):
    """The remembered BEREIT for this folder (like pruefen, only the fields for hochladen) if nothing has changed since.
    Otherwise None: then check as usual."""
    import time
    ordner, cnc = Path(ordner), Path(cnc or pfade.CNC)
    try:
        s = json.loads(STEMPEL.read_text(encoding="utf-8")).get(_stempel_schluessel(ordner, cnc))
    except (OSError, ValueError, AttributeError):
        return None
    if not isinstance(s, dict) or time.time() - s.get("zeit", 0) > STEMPEL_STUNDEN * 3600:
        return None
    if s.get("code") != _code_stand() or s.get("stand") != _ordner_stand(ordner):
        return None
    a = _auftrag(cnc / s["mappe"])
    if not a or a.get("eingaben") != s.get("eingaben"):
        return None
    return {"fehlt": [], "hinweise": s.get("hinweise") or [], "titel": s.get("titel", ""), "name": s.get("name", ""),
            "mappen": [{"pfad": s["mappe"], "aktuell": True}], "eingaben": s["eingaben"],
            "gemerkt": time.strftime("%H:%M", time.localtime(s["zeit"]))}


# ------------------------------------------------------------------------------------------- Prüfen
def pruefen(ordner, vorgabe=None, cnc=None, ersetzen=False):
    """Befund, ohne etwas zu schreiben. vorgabe: neue Angaben (name, titel, material, beschreibung, bits {T: ID}),
    sie gelten über mappe.json. 'fehlt' leer = BEREIT."""
    from . import mappe
    ordner, cnc = Path(ordner), Path(cnc or pfade.CNC)
    b = {"ordner": str(ordner), "bereit": False, "fehlt": [], "hinweise": [], "name": "", "titel": "", "anleitung": "",
         "dateien": [], "bits": [], "bilder": [], "vorgabe": {}, "eingaben": "", "mappen": [], "neu": "", "fassung": None,
         "extern": []}
    fehlt, hinweis = b["fehlt"].append, b["hinweise"].append
    if not ordner.is_dir():
        fehlt("den Ordner %s gibt es nicht, oder er ist von diesem Rechner aus nicht lesbar" % ordner)
        return b
    v = b["vorgabe"] = vorgabe_mischen(vorgabe_lesen(ordner), vorgabe)
    ncs = sorted(ordner.glob("*.nc"))
    if not ncs:
        fehlt("keine .nc im Ordner")
        return b
    if (ordner / "VERALTET.md").exists():
        fehlt("VERALTET.md liegt im Ordner: diese Fassung soll nicht mehr gefräst werden [A04]")

    dateien = []
    for p in ncs:
        d = mappe.lies_nc(p)
        dateien.append(d)
        if _M6T.search(p.read_text(errors="replace").upper()):
            fehlt("%s: Werkzeugwechsel als „M6 T<n>“, das liest Makera Studio als leer. Richtig: „T<n> M6“ [S01]" % p.name)
        ohne = wechsel_ohne_frage(p.read_text(errors="replace"))
        if ohne:
            fehlt("%s: Werkzeugwechsel ohne „M493.2 T-1“ direkt davor (Zeile %s): die Fräse wechselt sonst ohne zu "
                  "fragen, wenn sie dieselbe Nummer gemerkt hat [M13]" % (p.name, ", ".join(map(str, ohne[:5]))))
        from .post_carvera import modal_luecken
        luecken = modal_luecken(p.read_text(errors="replace"))
        if luecken:
            # hint only (no silent tightening): G and F are written out for files checked so far anyway
            hinweis("%s: Zeile %s bewegt ohne eigenes G bzw. F nach Dateianfang/Werkzeugwechsel. Die Fräse nähme dann "
                    "Modus und Vorschub ihres Werkzeugwechsels [M03]"
                    % (p.name, ", ".join("%d (%s fehlt)" % (ln, was) for ln, was in luecken[:5])))
        if not d["werkzeuge"] and not _M6T.search(p.read_text(errors="replace").upper()) \
                and not _LASER.search(p.read_text(errors="replace")):
            # pure laser files (M321, no milling cutter) are allowed (E20261114-10, manual laser)
            fehlt("%s: kein Werkzeugwechsel „T<n> M6“, damit steht nirgends, welcher Fräser fräst" % p.name)
    b["dateien"] = [{k: d[k] for k in ("datei", "sha256", "laufzeit_min", "werkzeuge")} for d in dateien]
    # [M16] travel range as a hard block (a soft endstop hit during laser work must never happen again)
    from . import opferplatte, verfahrweg
    from .app import bahn
    try:
        einr = json.loads((ordner / "einrichten.json").read_text(encoding="utf-8")) if (ordner / "einrichten.json").exists() else {}
    except ValueError:
        einr = {}
    unterlage = []                          # what is currently on the bed, queried once from the app
    nur_auf = set()                         # einrichten.json "unterlage" of the files

    def app_stand():
        if not unterlage:
            st_app = opferplatte.stand_von_app()
            if st_app is None:
                hinweis("Unterlage in der App nicht abfragbar: Tiefe gegen das schwarze Bett geprüft (Standard)")
            unterlage.append(st_app or {})
        return unterlage[0]

    def op_jetzt():
        return opferplatte.aktuell(app_stand())

    def app_platten():                      # Catalog: lives in the app data of the container
        return app_stand().get("platten") or []
    for p in ncs:
        info = bahn.lesen(p)
        leer = bahn.laufzeit_hinweis(info) if hasattr(bahn, "laufzeit_hinweis") else None
        if leer:                            # show rapid moves when building, not at the mill
            hinweis("%s: %s" % (p.name, leer))
        lang = bahn.laser_ausreisser(info) if hasattr(bahn, "laser_ausreisser") else None
        if lang:                            # line straight across the board, approach move was missing
            hinweis("%s: %s" % (p.name, lang))
        if info.get("dreh"):
            hinweis("%s: 4. Achse – Verfahrweg ab Anker 1 nicht geprüft (anderer Nullpunkt) [M16]" % p.name)
            continue
        origin = ((einr.get("dateien") or {}).get(p.name) or {}).get("origin") or ""
        blatt_e = (einr.get("dateien") or {}).get(p.name) or {}
        if blatt_e.get("genau") and not (isinstance(blatt_e.get("z_bezug"), dict)
                                         and blatt_e["z_bezug"].get("art") in ("opferplatte", "oberseite")):
            fehlt("%s: genau = true verlangt z_bezug (Höhenkarte beim Start) in einrichten.json" % p.name)
        for x in verfahrweg.pruefen(info, verfahrweg.versatz_aus(origin)):
            fehlt("%s verlässt den Verfahrweg: %s" % (p.name, x))
        # Never into the black bed: default is no plate, with a sacrificial plate as deep as it is thick
        st = ((einr.get("dateien") or {}).get(p.name) or {}).get("stock") or einr.get("stock")
        if not st:
            from .app.mappen import stock_aus
            st = stock_aus(v.get("material", "") if isinstance(v, dict) else "")
        # einrichten.json "unterlage": planned for exactly this backing -> depth is measured against it, not against the app state; the start blocks while 🛏 Unterlage is set differently (steuerung.startplan)
        try:
            soll_u = opferplatte.verlangt(blatt_e.get("unterlage"), platten=app_platten)
        except ValueError as ex:
            fehlt("%s: %s" % (p.name, ex))
            soll_u = False
        if soll_u:
            nur_auf.add(soll_u["name"])
        if st and len(st) > 2 and soll_u is not False:
            pl_ = soll_u["platte"] if soll_u else op_jetzt()
            # [H16] Workpiece = the plate itself (preparing OP1): the limit is the bed, not −(thickness + plate)
            vx_, vy_ = verfahrweg.versatz_aus(origin)
            ek_ = [float(v) for v in (blatt_e.get("stock_ecke") or einr.get("stock_ecke") or (0.0, 0.0))[:2]]
            pr, hw = opferplatte.tiefe_pruefen(info["g1_min"][2], float(st[2]), pl_,
                                               selbst=opferplatte.ist_selbst(st, (ek_[0] + vx_, ek_[1] + vy_), pl_))
            for x in pr:
                fehlt("%s: %s" % (p.name, x))
            for x in hw:
                hinweis("%s: %s" % (p.name, x))
        # Flat clamps as stops: format, and no path over them lower than 10 mm above the bed
        # (bereit only knows the tool numbers: radius conservatively 3 mm)
        from .app import aufspannen
        ans, ans_pr = aufspannen.anschlaege_lesen(blatt_e.get("anschlaege"))
        for x in ans_pr + (aufspannen.anschlaege_pruefen(info, ans, float(st[2])) if ans and st and len(st) > 2
                           else ["anschlaege brauchen die Werkstückdicke (stock)"] if ans else []):
            fehlt("%s: %s" % (p.name, x))
        # Probe points of the height map already when building: what the start at the mill would block
        # (probe exclusion zone, travel range, not on the board), plus no point over a hole in the board (stock_loecher)
        zb = blatt_e.get("z_bezug")
        if isinstance(zb, dict) and zb.get("art") in ("opferplatte", "oberseite"):
            from .app import brettcheck
            ecke = [float(v) for v in (blatt_e.get("stock_ecke") or (0.0, 0.0))[:2]]
            pk, fehler = brettcheck.punkte_fuer(zb, st, ecke)
            for x in fehler:
                fehlt("%s: %s" % (p.name, x))
            try:
                lo = loch_umrisse(blatt_e.get("stock_loecher", einr.get("stock_loecher")))
            except ValueError as ex:
                fehlt("%s: %s" % (p.name, ex))
                lo = []
            drin = [q for q in pk if im_loch(lo, q[0] - ecke[0], q[1] - ecke[1])]
            if drin:
                fehlt("%s: z_bezug: %d Antastpunkt(e) liegen in einem Loch des Bretts oder näher als %g mm an seinem "
                      "Rand (stock_loecher): %s%s" % (p.name, len(drin), LOCH_LUFT,
                                                      ", ".join("X %g / Y %g" % (q[0], q[1]) for q in drin[:6]),
                                                      "" if zb.get("punkte") else ". z_bezug.punkte ohne diese vorgeben"))
    for n in sorted(nur_auf):
        hinweis("läuft nur auf %s: vibemill sperrt den Start, solange Mehr → 🛏 Unterlage anders steht" % n)
    if len(ncs) > 1 and any(not re.match(r"^\d", p.name) for p in ncs):
        hinweis("die PDF ordnet die Dateien nach Namen: nummeriere sie in Fräsreihenfolge (01_…, 02_…)")

    # External jobs (e.g. epoxy at the table between two milling jobs), format in extern.py
    ext = [extern.lesen(p, ordner) for p in extern.dateien(ordner)]
    for e in ext:
        for x in e["probleme"]:
            fehlt("%s: %s" % (e["datei"], x))
    b["extern"] = [extern.fuer_auftrag(e) for e in ext]
    if ext:
        nummern = {}
        for n in [p.name for p in ncs] + [e["datei"] for e in ext]:
            nummern.setdefault(extern.nummer(n), []).append(n)
        for e in ext:
            andere = [n for n in nummern.get(e["nr"], []) if n != e["datei"]]
            if andere:
                fehlt("%s: die Nummer %02d hat auch %s. Jeder Job braucht seine eigene Nummer, sonst stimmt die "
                      "Reihenfolge nicht" % (e["datei"], e["nr"], ", ".join(andere)))
    referenzen = []
    for e in ext:                             # Probe towers: re-measuring compares with the preceding reference
        m = e.get("messen") if isinstance(e.get("messen"), dict) else None
        if m and m.get("art") == "referenz":
            referenzen.append(m.get("tuerme"))
        elif m and m.get("art") == "nachmessen" and m.get("tuerme") not in referenzen:
            hinweis("%s: keine Referenz mit denselben Türmen davor. Dann misst vibemill gegen die Soll-Mitten, und der "
                    "Rundlauf des Tasters geht voll in die Korrektur ein" % e["datei"])
    for p in [p for p in ordner.glob("*.md") if re.search(r"extern", p.name, re.I) and not extern.ist_extern(p.name)]:
        hinweis("%s heißt nicht NN_EXTERN_<kurz>.md und wird darum nicht als externer Job gelesen" % p.name)

    # Placeholders: jobs that only arise from measured values are in einrichten.json with
    # "ausstehend": true; the .nc may still be missing. vibemill blocks all later jobs until the placeholder job exists
    # and has run (app/mappen.py platzhalter/sperre), and reports after the measuring job (wartet_auf) that calculation is in progress.
    for name, e in (einr.get("dateien") or {}).items():
        if not isinstance(e, dict) or not e.get("ausstehend"):
            continue
        if extern.nummer(name) is None:
            fehlt("%s: ein Platzhalter braucht vorn eine Nummer (03_…), sonst weiß vibemill nicht, welche Jobs danach "
                  "kommen" % name)
            continue
        w = str(e.get("wartet_auf") or "")
        if w and not (ordner / w).is_file():
            fehlt("%s: wartet_auf „%s“ gibt es im Ordner nicht" % (name, w))
        elif w and extern.reihe(w) >= extern.reihe(name):
            fehlt("%s wartet auf %s, das kommt aber nicht davor" % (name, w))
        elif not w:
            hinweis("%s: ohne wartet_auf meldet vibemill nicht, wann gerechnet werden kann (Telegram, Postfach)" % name)
        spaeter = [q.name for q in ncs if extern.reihe(q.name) > extern.reihe(name)]
        sperrt = ("sperrt %s" % ", ".join(q[:2] for q in spaeter)) if spaeter else "sperrt nichts (kein Job danach)"
        if (ordner / name).is_file():
            hinweis("Platzhalter %s liegt jetzt vor; vibemill %s, bis er gelaufen ist" % (name, sperrt))
        else:
            hinweis("Platzhalter %s (noch ohne .nc%s); vibemill %s, bis er da ist und gelaufen ist"
                    % (name, ", wartet auf " + w if w else "", sperrt))

    # Number gaps: a gap between the first and last number (no .nc, no EXTERN, no placeholder)
    # is NOT BEREIT, unless einrichten.json declares it intentional ("luecken": {"06-08": "reason"}). A warning about missing jobs
    # shown only at the mill is too late.
    from .app.mappen import _nummern_text
    erklaert, lp = extern.luecken(einr)
    for x in lp:
        fehlt(x)
    ph_namen = [n for n, e in (einr.get("dateien") or {}).items() if isinstance(e, dict) and e.get("ausstehend")]
    da_nr = {extern.nummer(n) for n in [p.name for p in ncs] + [e["datei"] for e in ext] + ph_namen} - {None}
    if da_nr:
        innen = set(range(min(da_nr), max(da_nr)))
        offen_nr = sorted(k for k in innen if k not in da_nr and k not in erklaert)
        if offen_nr:
            t = _nummern_text(offen_nr)
            fehlt("%s in der Nummernfolge (keine .nc, kein EXTERN, kein Platzhalter). Fehlt da wirklich etwas: "
                  "nachholen. Ist die Lücke Absicht, in einrichten.json erklären, sonst warnt vibemill an der Fräse: "
                  "\"luecken\": {\"%s\": \"Grund\"}"
                  % (("Job %s fehlt" if len(offen_nr) == 1 else "Jobs %s fehlen") % t, t.split(", ")[0].replace("–", "-")))
        doppelt = sorted(k for k in erklaert if k in da_nr)
        if doppelt:
            fehlt("luecken nennt %s, die Nummer gibt es aber als Job" % _nummern_text(doppelt))
        genutzt = sorted(k for k in erklaert if k in innen and k not in da_nr)
        if genutzt:
            hinweis("absichtliche Lücke %s: %s" % (_nummern_text(genutzt),
                                                  "; ".join(sorted({erklaert[k] for k in genutzt}))))

    anl, problem = anleitung_finden(ordner)
    if anl is None:
        fehlt(problem)
    else:
        b["anleitung"] = str(anl)
        text = anl.read_text(encoding="utf-8", errors="replace")
        erste = next((z for z in text.splitlines() if z.strip()), "")
        if not erste.startswith("# "):
            fehlt("%s beginnt nicht mit der Überschrift „# Titel“" % anl.name)
        for p in ncs + [Path(e["datei"]) for e in ext]:
            if p.name not in text and p.stem not in text:
                hinweis("%s nennt %s nicht. Jede Datei gehört beim Namen in die Schritte" % (anl.name, p.name))
    b["titel"] = titel = v.get("titel") or titel_aus(anl, ncs[0])
    b["name"] = name = v.get("name") or name_aus(titel)
    if not NAME_OK.match(name):
        fehlt("„%s“ geht nicht als Ordnername (Buchstaben, Ziffern, _ und -, 2–60 Zeichen): --name angeben" % name)

    kat, da = fraeser.katalog(), {t["id"] for t in fraeser.verfuegbar()}
    wahl = v.get("bits", {})
    alle_t = sorted({t for d in dateien for t in d["werkzeuge"]})
    for t in alle_t:
        fid = wahl.get(str(t))
        label = next((d["beschriftung"][str(t)] for d in dateien if str(t) in d["beschriftung"]), "")
        wo = ", ".join(d["datei"] for d in dateien if t in d["werkzeuge"])
        if not fid:
            fehlt("T%d%s (in %s) ist keinem Fräser zugeordnet: --bit %d=<Katalog-ID>, Liste mit „vibemill bits“"
                  % (t, " „%s“" % label if label else "", wo, t))
        elif fid not in kat:
            fehlt("T%d: „%s“ steht nicht im Katalog daten/fraeser.toml" % (t, fid))
        elif fid not in da:
            fehlt("T%d: %s ist nicht im Bestand (vibemill bits). Ohne ihn lässt sich der Job nicht fräsen" % (t, fid))
    for t in wahl:
        if not t.isdigit() or int(t) not in alle_t:
            hinweis("die Zuordnung T%s passt zu keinem Werkzeugwechsel in den Dateien" % t)
    gueltig = {t: f for t, f in wahl.items() if f in kat}
    b["bits"] = [{k: x.get(k) for k in ("t", "fraeser", "name", "dose", "etikett", "bestand", "beschriftung")}
                 for x in mappe.bits_zuordnen(dateien, gueltig)]

    bilder = sorted(p for p in ordner.iterdir() if p.is_file() and p.suffix.lower() in BILDER)
    b["bilder"] = [str(p) for p in bilder]
    if not bilder:
        hinweis("keine Bilder im Ordner (Aufspannen, Simulation); die PDF kommt ohne aus, aber ein Bild hilft")
    if not pfade.anzeige(ordner).startswith(("\\\\", "//")):
        hinweis("der Ordner liegt nicht auf dem NAS; dann ist er nur auf diesem Rechner zu finden")

    b["eingaben"] = fp = fingerabdruck(dateien, anl, bilder, v, titel, b["extern"])
    b["mappen"] = mappen_suchen(cnc, {d["sha256"] for d in dateien}, fp)
    if not b["mappen"] and NAME_OK.match(name):
        b["neu"] = "_bereit/" + name
        ziel = cnc / "_bereit" / name
        if ziel.exists() and not ersetzen:
            a = _auftrag(ziel)
            if not (a and (gleicher_ordner(a.get("quelle"), ordner) or gleiches_werkstueck(a.get("quelle"), ordner))):
                fehlt("_bereit/%s gibt es schon, mit Dateien aus einem anderen Ordner: anderen Namen mit --name "
                      "(oder --ersetzen, wenn die alte Mappe weg soll)" % name)
    # New version: the later files except 01 may be rebuilt, so vibemill must support updates: the same folder is refreshed, the app shows which jobs are new.
    vorher = vorgaenger(cnc, name, ordner) if NAME_OK.match(name) else None
    if vorher:
        u = fassung_vergleichen(vorher["auftrag"], b["dateien"])
        if u["geaendert"] or u["neu"] or u["entfallen"]:
            b["fassung"] = dict(u, vorher=vorher["pfad"], quelle_vorher=vorher["auftrag"].get("quelle", ""))
            teile = [("geändert: " + ", ".join(u["geaendert"])) if u["geaendert"] else "",
                     ("neu: " + ", ".join(u["neu"])) if u["neu"] else "",
                     ("entfällt: " + ", ".join(u["entfallen"])) if u["entfallen"] else "",
                     ("gleich: " + ", ".join(u["gleich"])) if u["gleich"] else ""]
            hinweis("neue Fassung von %s (bisher aus %s) – %s" % (vorher["pfad"], Path(str(vorher["auftrag"].get("quelle")
                    or "?").replace("\\", "/")).name, "; ".join(t for t in teile if t)))
            lauf = lauf_im_container() or {}
            if (lauf.get("status") in ("gestartet", "laeuft", "pause") and lauf.get("mappe") == vorher["pfad"]
                    and lauf.get("datei") in u["geaendert"] + u["entfallen"]):
                fehlt("%s läuft gerade auf der Fräse (vibemill). Die neue Fassung erst nach diesem Lauf übergeben"
                      % lauf["datei"])
    mappen = {m["pfad"] for m in b["mappen"]}
    try:
        for o in sorted((cnc / "_bereit").glob("*")):
            a = _auftrag(o)
            rel = "_bereit/" + o.name
            if a and gleicher_ordner(a.get("quelle"), ordner) and rel not in mappen and rel != b["neu"]:
                hinweis("%s stammt auch aus diesem Ordner, hat aber andere Dateien (alte Fassung?)" % rel)
    except OSError:
        pass
    b["bereit"] = not b["fehlt"]
    return b


# ------------------------------------------------------------------------------------------- Bauen
def bereit(ordner, vorgabe=None, cnc=None, nur_pruefen=False, ersetzen=False):
    """Check, remember the settings in mappe.json, build or refresh folders. Returns the result with 'gebaut'."""
    from . import mappe
    ordner, cnc = Path(ordner), Path(cnc or pfade.CNC)
    b = pruefen(ordner, vorgabe, cnc, ersetzen)
    b["gebaut"] = []
    if nur_pruefen or not ordner.is_dir():
        stempeln(b, ordner, cnc)                       # only with an up-to-date folder (otherwise build anyway)
        return b
    if vorgabe and b["vorgabe"] != vorgabe_lesen(ordner):
        _json_schreiben(ordner / VORGABE, b["vorgabe"])
    if b["fehlt"]:
        return b
    v = b["vorgabe"]
    ziele = [m for m in b["mappen"] if not m["aktuell"]] if b["mappen"] else [{"pfad": b["neu"], "pdf_alt": ""}]
    vorher = vorgaenger(cnc, b["name"], ordner)
    for m in ziele:
        o = cnc / m["pfad"]
        zusatz = {"eingaben": b["eingaben"]}
        # Carry earlier versions along: from the folder itself, for a new _bereit folder from the previous one in the archive
        alt_auftrag = _auftrag(o) or (vorher["auftrag"] if vorher and m["pfad"] == b["neu"] else None)
        fassungen = fassungen_fortschreiben(alt_auftrag, b["dateien"])
        if fassungen:
            zusatz["fassungen"] = fassungen
        r = mappe.erstellen(ordner, o.name, anleitung=b["anleitung"], titel=b["titel"], material=v.get("material", ""),
                            beschreibung=v.get("beschreibung", ""), bits=v.get("bits", {}), ziel=o.parent,
                            ersetzen=True, bilder=b["bilder"], quelle=pfade.anzeige(ordner), zusatz=zusatz,
                            extern=[ordner / e["datei"] for e in b["extern"]])
        alt = m.get("pdf_alt")
        if alt and alt != Path(r["pdf"]).name and (o / alt).is_file():
            (o / alt).unlink()                                # the own PDF under its old name, according to auftrag.json
        m["aktuell"] = True
        b["gebaut"].append(m["pfad"])
    if not b["mappen"]:
        b["mappen"] = [{"pfad": b["neu"], "archiviert": False, "auftrag": True, "aktuell": True}]
    b["bilder"] = _bilder(b["gebaut"], cnc)
    stempeln(b, ordner, cnc)
    return b


def _bilder(gebaut, cnc):
    """The assembly drawing and Blender render are created automatically and deterministically on upload
    (app/bilder.py). The drawing immediately, the render in the background (on the PC with Blender). An error here never holds
    the folder up; only in the real CNC folder (not in tests with another one)."""
    out = []
    try:
        if Path(cnc).resolve() != Path(pfade.CNC).resolve():
            return out
        from .app import bilder
    except Exception:  # noqa: BLE001
        return out
    for pfad in gebaut:
        mid = str(pfad).replace("\\", "/")
        try:
            namen = bilder.zeichnungen(mid)
            # How the jobs are grouped into workpieces (rendered consecutively); if that is wrong, the planning sets in
            # einrichten.json "neues_brett": true (per file) or "ergebnis": "einzeln" (each file one board)
            teile = " | ".join("+".join(x["datei"][:2] + ("B" if x["seite"] == "B" else "") for x in t["dateien"])
                               for t in bilder.teile(mid))
            out.append("%s: Aufbau-Zeichnung %s; Render je Job (Werkstücke: %s) %s" % (
                mid, ", ".join(namen), teile,
                "läuft im Hintergrund" if bilder.im_hintergrund(mid) else "nur am PC mit Blender"))
        except Exception as ex:  # noqa: BLE001
            out.append("%s: Bilder nicht erzeugt (%s)" % (mid, ex))
    return out


def bericht(b):
    """The result as text for the planning session."""
    z = ["BEREIT: %s" % (b["titel"] or b["name"])] if b["bereit"] else ["NICHT BEREIT: %s" % b["ordner"]]
    z += ["  fehlt: " + f for f in b["fehlt"]]
    for m in b["mappen"]:
        wie = ("neu gebaut" if m["pfad"] in b.get("gebaut", []) else "auf dem Stand" if m["aktuell"] else
               "veraltet, wird neu gebaut, sobald BEREIT" if not b["bereit"] else "veraltet, wird ohne --nur-pruefen neu gebaut")
        z.append("  Mappe %s (%s)%s" % (m["pfad"], wie, ", im Archiv: Videos und Bewertung bleiben" if m.get("archiviert") else ""))
    if b["bereit"] and not b["mappen"] and b["neu"]:
        z.append("  Mappe %s wird ohne --nur-pruefen gebaut" % b["neu"])
    z += ["  Hinweis: " + h for h in b["hinweise"]]
    z += ["  Bilder: " + x for x in b.get("bilder", [])]
    if b["dateien"]:
        z.append("  Dateien: " + ", ".join("%s (%.0f min)" % (d["datei"], d["laufzeit_min"]) for d in b["dateien"]))
    for e in b.get("extern", []):
        z.append("  Extern: %s „%s“ (%s%s, aushärten %g h)" % (e["datei"], e.get("titel", "?"), e.get("ort", "?"),
                 ", Brett abnehmen" if e.get("abnehmen") else "", e.get("aushaerten_h", 0)))
    if b["bits"]:
        z.append("  Fräser: " + ", ".join("T%d %s" % (x["t"], x["fraeser"] or "?") for x in b["bits"]))
    return "\n".join(z)

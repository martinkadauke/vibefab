# -*- coding: utf-8 -*-
"""Read and check the rule set. Standard library only.

`pruefen()` is the guard for the maturing of the rules:
  - every ID unique, required fields present, level/target valid, target not below the level
  - level pruefung/automatik  -> at least one implementation, and every named file contains '[ID]'
  - gegenprobe = true         -> vibemill/gegenprobe.py contains '[ID]'
  - conversely: every '[ID]' marker in the code belongs to a rule (no orphaned markers)
"""
import re
import tomllib

from . import pfade

STUFEN = ["notiz", "pruefung", "automatik"]
BEREICHE = {"M": "Maschine/Firmware", "S": "Makera Studio", "N": "Netz", "F": "FreeCAD headless",
            "K": "Konstruktion fürs Fräsen", "H": "Halten/Aufspannen", "W": "Werkzeuge/Schnittwerte",
            "P": "Prüfung", "A": "Anleitung", "R": "Rechnen/Ressourcen"}
PFLICHT = ["id", "titel", "bereich", "stufe", "ziel", "quelle", "text", "umsetzung", "gegenprobe"]


def laden(pfad=None):
    with open(pfad or pfade.REGELN, "rb") as f:
        return tomllib.load(f)["regel"]


def nach_id(pfad=None):
    return {r["id"]: r for r in laden(pfad)}


def pruefen(pfad=None):
    """List of problems (empty = everything is fine)."""
    probleme = []
    regeln = laden(pfad)
    ids = [r.get("id") for r in regeln]
    for i in sorted({i for i in ids if ids.count(i) > 1}):
        probleme.append("ID doppelt: %s" % i)
    code = {}
    for r in regeln:
        rid = r.get("id", "?")
        for feld in PFLICHT:
            if feld not in r:
                probleme.append("%s: Feld '%s' fehlt" % (rid, feld))
        if not re.fullmatch(r"[A-Z]\d\d", rid):
            probleme.append("%s: ID-Form muss Buchstabe + 2 Ziffern sein" % rid)
        if r.get("bereich") not in BEREICHE or not rid.startswith(r.get("bereich", "#")):
            probleme.append("%s: Bereich '%s' passt nicht" % (rid, r.get("bereich")))
        st, zi = r.get("stufe"), r.get("ziel")
        if st not in STUFEN or zi not in STUFEN:
            probleme.append("%s: Stufe/Ziel ungültig (%s/%s)" % (rid, st, zi))
        elif STUFEN.index(zi) < STUFEN.index(st):
            probleme.append("%s: Ziel '%s' liegt unter der Stufe '%s'" % (rid, zi, st))
        if st in ("pruefung", "automatik") and not r.get("umsetzung"):
            probleme.append("%s: Stufe %s ohne Umsetzung im Code" % (rid, st))
        for u in r.get("umsetzung", []):
            datei, _, marke = u.partition(":")
            if marke != rid:
                probleme.append("%s: Umsetzung '%s' muss auf die eigene ID zeigen" % (rid, u))
            p = pfade.WURZEL / datei
            if not p.exists():
                probleme.append("%s: Datei fehlt: %s" % (rid, datei))
                continue
            text = code.setdefault(datei, p.read_text(encoding="utf-8"))
            if "[%s]" % rid not in text:
                probleme.append("%s: Marke [%s] steht nicht in %s" % (rid, rid, datei))
        if r.get("gegenprobe"):
            datei = "vibemill/gegenprobe.py"
            p = pfade.WURZEL / datei
            text = code.setdefault(datei, p.read_text(encoding="utf-8") if p.exists() else "")
            if "[%s]" % rid not in text:
                probleme.append("%s: gegenprobe = true, aber kein Fall [%s] in %s" % (rid, rid, datei))
    # verwaiste Marken im Code
    bekannt = set(ids)
    for p in sorted((pfade.WURZEL / "vibemill").glob("*.py")):
        for m in sorted(set(re.findall(r"\[([A-Z]\d\d)\]", p.read_text(encoding="utf-8")))):
            if m not in bekannt:
                probleme.append("Marke [%s] in %s gehört zu keiner Regel" % (m, p.relative_to(pfade.WURZEL)))
    return probleme


def uebersicht(pfad=None):
    regeln = laden(pfad)
    z = {s: 0 for s in STUFEN}
    for r in regeln:
        z[r["stufe"]] += 1
    reifen = [r["id"] for r in regeln if r["ziel"] != r["stufe"]]
    return {"regeln": len(regeln), "je_stufe": z, "noch_zu_reifen": reifen}

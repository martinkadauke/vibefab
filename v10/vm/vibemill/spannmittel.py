# -*- coding: utf-8 -*-
"""The clamping hardware (daten/spannmittel.toml): dowel pins, screws, carrier plate. Standard library only. [H13]

Counterpart to the cutter inventory (fraeser.py). Later the generator uses it to check whether a setup works with what is on hand (e.g. whether the screw length suffices for the clamping thickness, whether enough pins are available).
"""
import tomllib

from . import pfade

DATEI = pfade.DATEN / "spannmittel.toml"
ARTEN = ("stift", "schraube", "platte")
STATUS = ("bestand", "bestellt", "geplant")


def laden():
    with open(DATEI, "rb") as f:
        return tomllib.load(f).get("spannmittel", [])


def verfuegbar():
    return [s for s in laden() if s["status"] == "bestand" and s["anzahl"] > 0]


def pruefen():
    probleme, ids = [], set()
    for s in laden():
        sid = s.get("id", "?")
        if sid in ids:
            probleme.append("Spannmittel %s doppelt" % sid)
        ids.add(sid)
        for feld in ("name", "art", "masse", "anzahl", "status", "bestaetigt", "quelle"):
            if feld not in s:
                probleme.append("Spannmittel %s: Feld %s fehlt" % (sid, feld))
        if s.get("art") not in ARTEN:
            probleme.append("Spannmittel %s: art %r (erlaubt %s)" % (sid, s.get("art"), ARTEN))
        if s.get("status") not in STATUS:
            probleme.append("Spannmittel %s: status %r (erlaubt %s)" % (sid, s.get("status"), STATUS))
        if not isinstance(s.get("anzahl"), int) or s["anzahl"] < 0:
            probleme.append("Spannmittel %s: anzahl muss eine ganze Zahl ≥ 0 sein" % sid)
        if s.get("status") == "bestand" and s.get("anzahl", 0) == 0:
            probleme.append("Spannmittel %s: im Bestand, aber anzahl 0" % sid)
    return probleme


def schrauben_fuer(klemmdicke, einschraubtiefe=8.0):
    """[H13] Shortest available screw with thread >= clamping thickness + engagement depth. Whether it protrudes from the bottom of the bed
    can only be said once the bed thickness is measured (daten/maschine_carvera_air.toml, [bett])."""
    noetig = klemmdicke + einschraubtiefe
    passend = sorted((s for s in verfuegbar() if s["art"] == "schraube" and s["masse"]["l"] >= noetig),
                     key=lambda s: s["masse"]["l"])
    return {"noetig_mm": noetig, "schraube": passend[0]["id"] if passend else None,
            "hinweis": "" if passend else "keine vorhandene Schraube ist lang genug"}

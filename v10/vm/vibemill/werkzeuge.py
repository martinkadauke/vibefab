# -*- coding: utf-8 -*-
"""The functions behind the CLI and the MCP server. Standard library only; heavy work runs in FreeCAD processes."""
import re
from pathlib import Path

from . import VERSION, erkenntnis, fraeser, pfade, regeln


def status():
    u = regeln.uebersicht()
    b = fraeser.bestand()
    return {"vibemill": VERSION, "wurzel": str(pfade.WURZEL), "freecad_soll": pfade.FREECAD_VERSION,
            "freecad_ist": pfade.freecad_version(), "regeln": u, "regelwerk_probleme": regeln.pruefen(),
            "erkenntnisse_offen": len(erkenntnis.offen()),
            "fraeser": {"im_bestand": sum(x["anzahl"] for x in b if x["status"] == "bestand"),
                        "unbestaetigt": sum(1 for x in b if x["status"] == "bestand" and not x["bestaetigt"]),
                        "bestellt": sum(1 for x in b if x["status"] == "bestellt"),
                        "probleme": fraeser.pruefen()}}


def bits(status=""):
    return fraeser.tabelle((status,) if status else fraeser.STATUS)


def bit_passend(breite, tiefe, werkstoff="holz", mit_bestellt=False, mit_vorgeschlagen=False):
    mit = ("bestand",) + (("bestellt",) if mit_bestellt or mit_vorgeschlagen else ()) + \
          (("vorgeschlagen",) if mit_vorgeschlagen else ())
    return fraeser.passend(breite, tiefe, werkstoff, mit)


def bit_setzen(fraeser_id, herkunft=None, **felder):
    return fraeser.setzen(fraeser_id, herkunft, **{k: v for k, v in felder.items() if v is not None})


def spannmittel():
    """The clamping hardware (dowel pins, screws, carrier plate) with open items and problems."""
    from . import spannmittel as _s
    return {"spannmittel": _s.laden(), "probleme": _s.pruefen()}


def mappe(nc, name, anleitung=None, titel=None, material="", beschreibung="", bits=None, ziel=None, ersetzen=False):
    """Ready-to-mill folder at CNC/_bereit/<name> (FRAESARCHIV.md). nc: folder or list of .nc files."""
    from . import mappe as _m
    if isinstance(nc, (list, tuple)) and len(nc) == 1:
        nc = nc[0]
    return _m.erstellen(nc, name, anleitung, titel, material, beschreibung, bits or {}, ziel, ersetzen)


def bereit(ordner, vorgabe=None, nur_pruefen=False, ersetzen=False):
    """Check the job folder and build or refresh the complete folder (bereit.py, skill /fraesjob)."""
    from . import bereit as _b
    return _b.bereit(ordner, vorgabe or {}, nur_pruefen=nur_pruefen, ersetzen=ersetzen)


def regel_liste(bereich="", stufe=""):
    return [{"id": r["id"], "titel": r["titel"], "stufe": r["stufe"], "ziel": r["ziel"]}
            for r in regeln.laden() if (not bereich or r["bereich"] == bereich) and (not stufe or r["stufe"] == stufe)]


def regel(rid):
    r = regeln.nach_id().get(rid.upper())
    if r is None:
        raise KeyError("Regel %s gibt es nicht" % rid)
    return r


def analysiere(datei, oben="auto", masstab=1.0, brett_dicke=None, plan=0.0, mit_bestellt=False):
    p = Path(datei)
    if not p.exists():
        raise FileNotFoundError(datei)
    e = pfade.freecad_skript(str(pfade.WURZEL / "vibemill" / "fc_analyse.py"),
                             {"datei": str(p), "oben": oben, "masstab": masstab, "brett_dicke": brett_dicke,
                              "plan": plan, "mit_bestellt": mit_bestellt})
    if "fehler" in e:
        raise RuntimeError("Analyse abgebrochen:\n" + e["fehler"])
    ablehnen = [b for b in e["befunde"] if b["art"] == "ablehnen"]
    e["zusammenfassung"] = ("MACHBAR im 2,5D-Kasten" if e["machbar"] else
                            "ABGELEHNT (%d Grund/Gründe): " % len(ablehnen) + " | ".join(
                                "[%s] %s" % (b["regel"], b["text"]) for b in ablehnen))
    return e


def _bericht(r):
    zeilen = (r.stdout or "").splitlines()
    ergebnis = next((l for l in reversed(zeilen) if l.startswith(("ERGEBNIS", "GEGENPROBE"))), None)
    return {"ok": bool(ergebnis) and (ergebnis.endswith(": OK") or bool(re.search(r": (\d+)/\1 ", ergebnis + " "))),
            "ergebnis": ergebnis or "kein Ergebnis", "bericht": zeilen, "stderr": (r.stderr or "")[-3000:]}


def pruefe_gcode(nc, vorgabe, bild=""):
    bild = bild or str(Path(nc).with_suffix("")) + "_pruefung.png"
    return _bericht(pfade.freecad_python("vibemill.pruefer", [nc, vorgabe, bild]))


def gegenprobe(nc, vorgabe, ordner=""):
    ordner = ordner or str(Path(nc).parent / "gegenprobe")
    return _bericht(pfade.freecad_python("vibemill.gegenprobe", [nc, vorgabe, ordner], timeout=3600))

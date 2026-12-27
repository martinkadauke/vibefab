# -*- coding: utf-8 -*-
"""Cutter catalog (daten/fraeser.toml) + the owner's inventory (daten/bestand.toml). Standard library only. [W01] [W09]

- verfuegbar(): what vibemill may use for calculation (status bestand, anzahl > 0), merged with the type data.
- passend(breite, tiefe): which flat cutters fit into a gap (K02: Ø + 0.4 ≤ width, depth ≤ cutting length − 1).
- setzen(): change the inventory (count, status, collar, condition, confirmed …) and write it back deterministically.
- pruefen(): every inventory entry points to a catalog type, fields are valid, no duplicate entries.
"""
import os
import tomllib
from pathlib import Path

from . import pfade

KATALOG = pfade.DATEN / "fraeser.toml"
# VIBEMILL_BESTAND: a different inventory, e.g. the frozen one of the analysis tests (also applies in freecadcmd, which inherits the environment)
BESTAND = Path(os.environ.get("VIBEMILL_BESTAND") or pfade.DATEN / "bestand.toml")
STATUS = ("bestand", "bestellt", "vorgeschlagen")
KRAGEN = ("ja", "nein", "unbekannt")
ZUSTAND = ("neu", "benutzt", "stumpf", "gebrochen")
FELDER = ["fraeser", "status", "anzahl", "kragen", "zustand", "herkunft", "ort", "bestaetigt", "notiz"]
SPIEL_LUECKE, RESERVE_TIEFE = 0.4, 1.0     # K02


def katalog():
    with open(KATALOG, "rb") as f:
        return {t["id"]: t for t in tomllib.load(f)["fraeser"]}


def bestand():
    with open(BESTAND, "rb") as f:
        return tomllib.load(f).get("bit", [])


def eintraege(mit=("bestand",)):
    """Inventory entries with the chosen status, merged with the type data (type fields + 'bestand' fields)."""
    kat = katalog()
    out = []
    for b in bestand():
        if b["status"] in mit:
            t = dict(kat[b["fraeser"]])
            t["bestand"] = dict(b)
            out.append(t)
    return out


def verfuegbar(mit_bestellt=False):
    """[W09] Only what is actually on hand (and, if requested, already ordered), anzahl > 0, not broken."""
    mit = ("bestand", "bestellt") if mit_bestellt else ("bestand",)
    return [t for t in eintraege(mit) if t["bestand"]["anzahl"] > 0 and t["bestand"]["zustand"] != "gebrochen"]


def passend(breite, tiefe, werkstoff="holz", mit=("bestand",)):
    """Flat cutters that fit a gap of 'breite' × 'tiefe' and have cutting values for the material."""
    out = []
    for t in eintraege(mit):
        if t["typ"] != "flach" or t["bestand"]["anzahl"] <= 0 or t["bestand"]["zustand"] == "gebrochen":
            continue
        ok_breite = t["d"] + SPIEL_LUECKE <= breite + 1e-9
        ok_tiefe = tiefe <= t["l"] - RESERVE_TIEFE + 1e-9
        out.append({"id": t["id"], "name": t["name"], "d": t["d"], "l": t["l"], "status": t["bestand"]["status"],
                    "passt": ok_breite and ok_tiefe, "breite_ok": ok_breite, "tiefe_ok": ok_tiefe,
                    "werte_fuer_werkstoff": werkstoff in t.get("schnitt", {})})
    return sorted(out, key=lambda e: (not e["passt"], -e["d"], e["id"]))


def pruefen():
    probleme = []
    kat = katalog()
    for tid, t in kat.items():
        for feld in ("name", "typ", "d", "l", "schaft", "quelle"):
            if feld not in t:
                probleme.append("Katalog %s: Feld %s fehlt" % (tid, feld))
        if t.get("schaft") not in (3.175, 6.0, 6.35):
            probleme.append("Katalog %s: Schaft %s passt in keine Spannzange der Air (W06)" % (tid, t.get("schaft")))
        for wst, s in t.get("schnitt", {}).items():
            if not s.get("quelle"):
                probleme.append("Katalog %s: Schnittwerte %s ohne Quelle" % (tid, wst))
    gesehen = set()
    for b in bestand():
        k = (b.get("fraeser"), b.get("status"), b.get("herkunft"))
        if k in gesehen:
            probleme.append("Bestand: doppelter Eintrag %s" % (k,))
        gesehen.add(k)
        if b.get("fraeser") not in kat:
            probleme.append("Bestand: unbekannter Fräser %s" % b.get("fraeser"))
        for feld, erlaubt in (("status", STATUS), ("kragen", KRAGEN), ("zustand", ZUSTAND)):
            if b.get(feld) not in erlaubt:
                probleme.append("Bestand %s: %s = %r (erlaubt %s)" % (b.get("fraeser"), feld, b.get(feld), erlaubt))
        if not isinstance(b.get("anzahl"), int) or b["anzahl"] < 0:
            probleme.append("Bestand %s: anzahl muss eine ganze Zahl ≥ 0 sein" % b.get("fraeser"))
        if not isinstance(b.get("bestaetigt"), bool):
            probleme.append("Bestand %s: bestaetigt muss true/false sein" % b.get("fraeser"))
    return probleme


def _toml_wert(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, int):
        return str(v)
    return '"%s"' % str(v).replace("\\", "\\\\").replace('"', '\\"')


def _schreiben(bits):
    kopf = []
    for zeile in BESTAND.read_text(encoding="utf-8").splitlines():
        if zeile.startswith("[[bit]]"):
            break
        kopf.append(zeile)
    while kopf and not kopf[-1].strip():
        kopf.pop()
    teile = ["\n".join(kopf), ""]
    for b in bits:
        teile.append("[[bit]]")
        teile += ["%s = %s" % (f, _toml_wert(b.get(f, "" if f not in ("anzahl", "bestaetigt") else 0))) for f in FELDER]
        teile.append("")
    tmp = BESTAND.with_suffix(".tmp")
    tmp.write_text("\n".join(teile), encoding="utf-8", newline="\n")
    tomllib.loads(tmp.read_text(encoding="utf-8"))          # muss lesbar bleiben
    tmp.replace(BESTAND)


def setzen(fraeser, herkunft=None, **felder):
    """Change or create an inventory entry. Without 'herkunft', the (only) entry of this cutter is changed."""
    if fraeser not in katalog():
        raise KeyError("Fräser %s steht nicht im Katalog daten/fraeser.toml – erst dort anlegen" % fraeser)
    bits = bestand()
    treffer = [b for b in bits if b["fraeser"] == fraeser and (herkunft is None or b["herkunft"] == herkunft)]
    if len(treffer) > 1:
        raise ValueError("Mehrere Einträge für %s – bitte 'herkunft' angeben: %s"
                         % (fraeser, [b["herkunft"] for b in treffer]))
    if treffer:
        b = treffer[0]
    else:
        b = {"fraeser": fraeser, "status": "bestand", "anzahl": 0, "kragen": "unbekannt", "zustand": "neu",
             "herkunft": herkunft or "", "ort": "", "bestaetigt": False, "notiz": ""}
        bits.append(b)
    for k, v in felder.items():
        if k not in FELDER or k == "fraeser":
            raise KeyError("Feld %s gibt es nicht (erlaubt: %s)" % (k, FELDER[1:]))
        if v is not None:
            b[k] = v
    if herkunft is not None:
        b["herkunft"] = herkunft
    _schreiben(bits)
    p = [x for x in pruefen() if fraeser in x]
    if p:
        raise ValueError("Bestand nach Änderung ungültig: %s" % p)
    return b


def tabelle(mit=STATUS):
    zeilen = []
    for t in eintraege(mit):
        b = t["bestand"]
        zeilen.append({"id": t["id"], "name": t["name"], "typ": t["typ"], "d": t["d"], "l": t["l"],
                       "status": b["status"], "anzahl": b["anzahl"], "kragen": b["kragen"], "zustand": b["zustand"],
                       "bestaetigt": b["bestaetigt"], "herkunft": b["herkunft"],
                       "werkstoffe_mit_werten": sorted(t.get("schnitt", {}))})
    return zeilen

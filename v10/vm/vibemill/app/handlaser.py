# -*- coding: utf-8 -*-
"""Hand-run laser: laser a photo and cut out the plate, without a Claude session.

The user wants to choose the material, its thickness, the size of the workpiece and the image to load, without Claude looking at the image.

Flow
- Page #/laser: material, thickness, finished size (+ corner radius), blank, holding, fineness, cutter, image. The phone scales the image down to the laser grid (crop, grayscale) and sends only that grid (raster.pgm, one row = one laser line). The original stays alongside so the crop can be changed later.
- If vibemill does not know the material yet, the laser test comes first: test strip 100 × 60, two ladders of 16 fields each, 4–80 % (F1000 top, F2000 bottom). The user then taps the first visible and the darkest wanted field; the 16 levels lie geometrically between them (kennlinien.json). Do not guess.
- Computing: levels (auto contrast 1–99 %, brightness), G-code (laser like cad/katze/laserraster.py, then T1 cuts the outline clockwise, through and UEBER_OPFER into the MDF sacrificial plate), own checker, cross-check, 3× byte-identical, then vibemill ready in the app data (folder hand/_bereit/<name>).

Privacy (hard limit): image, grid, G-code, folder and preview live ONLY in the app data (<APP_DATEN>/hand), never on the NAS, never in the mailbox. No Blender render, no copy into the mill archive (lauf does not report hand/ folders). Logs and check reports contain only numbers. No Claude session opens these files.

Standard library only: the container has no numpy and no PIL.
"""
import datetime as dt
import hashlib
import json
import math
import re
import shutil
import struct
import threading
import time
import uuid
import zlib
from array import array
from collections import Counter
from pathlib import Path

from .. import bereit as bereit_mod
from .. import fraeser, verfahrweg
from . import mappen

HAND = mappen.HAND                         # Mappen-Wurzel wie CNC: _bereit/<Name>, .fraes-history/hochgeladen.jsonl
AUFTRAEGE = HAND / "auftraege"
KENNLINIEN = HAND / "kennlinien.json"
PRAEFIX = mappen.HAND_PRAEFIX              # Mappen-ID hand/_bereit/<Name>

# Laser (cad/katze/laserraster.py, run on the Air)
BESCHL = 150.0                             # mm/s², ControllerConfig.txt "acceleration 150"
EILGANG = 3000.0
LEITER = [0.04, 0.05, 0.06, 0.07, 0.09, 0.11, 0.13, 0.16, 0.20, 0.24, 0.29, 0.36, 0.44, 0.54, 0.65, 0.80]
STUFEN = 16
F_TEST = (1000.0, 2000.0)
FEINHEITEN = (0.1, 0.15, 0.2)              # Zeilenabstand = Pixel, mm
ANSCHNITT = 1.0                            # Margin 0: the image runs 1 mm past the milled edge (no light stripe)
LASER_Z = 0.0
# Cutting out (0.3 mm into the MDF was not enough; 1.2 mm separates cleanly)
UEBER_OPFER = 1.2
SCHLICHT = 0.2
STEG_L = 5.0
STEG_H = 1.0
STEG_MIN_KANTE = 30.0
Z_SICHER = 5.0
Z_ENDE = 15.0
# Position: 12 mm margin at the angle-bracket sides, X ≤ 240 keeps the length probe free
RAND_WINKEL = 12.0
RAND_FERN = 8.0
WINKEL_ABSTAND = 8.0                       # H05
ROHLING_MAX = (280.0, 200.0)               # any piece that fits on the mill (the checker verifies the travel)
LASER_RAND_MIN = 7.0                       # laser only: image at least this far from the workpiece edge (L-bracket, like the test strip)
DICKE_MAX = 60.0
VERFAHR = tuple(verfahrweg.grenzen()["X"]) + tuple(verfahrweg.grenzen()["Y"])   # ab Anker 1, Softendschalter [M16]
FRAESER_WAHL = ("spiral_o_metall_3175x12", "spiral_o_3175x25", "spiral_o_2x12")
# Teststreifen
TEST_ROHLING = (100.0, 60.0)
TEST_P = 0.1
TEST_FELD = (4.0, 6.0)                     # width, height
TEST_TEILUNG = 5.5
TEST_X0 = 7.0
TEST_Y = {1000.0: 36.0, 2000.0: 24.0}      # lower edge of the ladder
TEST_MARKE_S = 0.30                        # Count marks under fields 4, 8, 12, 16 and row dots on the left, F1000

# Material for cutting out (cutting values in the catalog): wood, otherwise by keyword
WERKSTOFFE = (("alu", ("alu", "aluminium", "aluminum")), ("messing", ("messing",)),
              ("kunststoff", ("acryl", "plexi", "pom", "kunststoff", "pvc")))
FARBEN = {"alu": (192, 194, 198), "leder": (150, 105, 70), "kork": (196, 160, 112), "mdf": (188, 150, 106), "sperrholz": (226, 200, 160), "birke": (228, 204, 166), "fichte": (236, 212, 168),
          "kiefer": (234, 206, 160), "buche": (222, 186, 146), "leimholz": (236, 212, 168)}
HOLZ_STANDARD = (226, 196, 152)
BRAND = (46, 28, 16)

FORMEN = ("eckig", "rund", "oval")         # Cutout: rectangle with corner 0 / with corner radius / corner = half the short side
                                           # (B = H: circle, otherwise slot). The user defines the cutout
TEXT_MAX = 20                              # Texts per job (insert, move, font, size)
TEXT_MM = (1.5, 120.0)                     # Height of capital letters
_FONT_OK = re.compile(r"^[A-Za-z0-9 ._-]{1,60}$")

VORLAGEN = [{
    # Any kind of laser engraving: enter the name, material, size and thickness, then start. Default: laser only onto the piece as it is; cutting out can be switched on.
    "vorlage": "frei", "titel": "Neuer Laserauftrag", "material": "", "dicke": 3.0, "fertig": [100.0, 100.0],
    "rohling": [100.0, 100.0], "eck_r": 0.0, "rand": 8.0, "feinheit": 0.1, "halten": "band", "form": "eckig",
    "ausfraesen": False, "fraeser_wahl": "auto", "helligkeit": 0, "texte": [], "notiz": "",
}, {
    "vorlage": "geschenkbox", "titel": "Geschenkbox · Familienporträt", "material": "MDF", "dicke": 3.0,
    "fertig": [176.0, 166.0], "eck_r": 4.0, "rohling": [210.0, 190.0], "rand": 0.0, "feinheit": 0.1,
    "halten": "band", "form": "rund", "fraeser_wahl": "auto", "helligkeit": 0, "texte": [],
    "notiz": "Liegt in der Geschenkbox oben auf dem Inhalt (Innenraum 180 × 170). Rohling selbst sägen: "
             "Ziel 210 × 190, erlaubt 200–240 × 186–200.",
}]

_lock = threading.Lock()
_laeufe = {}                               # id → {"laeuft", "schritt", "log", "ergebnis"}
RUN = re.compile(rb"([\x01-\xff])\1*")
WORT = re.compile(r"([A-Z])([-+]?(?:\d+\.?\d*|\.\d+))")


# ------------------------------------------------------------------------------------------ kleine Helfer
def _jetzt():
    return dt.datetime.now().strftime("%d.%m.%Y %H:%M")


def _lies(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _schreiben(p, daten):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(".%s.tmp" % p.name)
    tmp.write_bytes(json.dumps(daten, ensure_ascii=False, indent=1).encode("utf-8"))
    tmp.replace(p)


def _f(v):
    s = "%.3f" % v
    return "0.000" if s == "-0.000" else s


def _ascii(text):
    ers = {"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss", "°": " Grad", "×": "x",
           "–": "-", "→": "->", "·": "-", "%": " Prozent", "„": "", "“": "", "″": " Zoll"}
    for k, v in ers.items():
        text = text.replace(k, v)
    text = text.replace("(", "[").replace(")", "]")
    return "".join(c if 32 <= ord(c) < 127 else "-" for c in text)


def schluessel(material):
    """Characteristic curves apply per material (surface), not per thickness."""
    return re.sub(r"\s+", " ", str(material or "").strip()).lower()


def holzfarbe(material):
    s = schluessel(material)
    return next((v for k, v in FARBEN.items() if k in s), HOLZ_STANDARD)


def anlauf_mm(f):
    v = f / 60.0
    return v * v / (2 * BESCHL)


def ueberlauf_mm(f):
    """Überlauf je Zeilenende: Anlaufstrecke + 0,5 mm, auf 0,5 mm aufgerundet, mindestens 1 mm (laserraster.py)."""
    return max(1.0, math.ceil((anlauf_mm(f) + 0.5) * 2) / 2)


def mappe_id(name):
    return PRAEFIX + "_bereit/" + name


def _name(titel):
    t = titel.translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"}))
    t = re.sub(r"[^A-Za-z0-9]+", "_", t).strip("_")
    return (t or "Laser")[:50]


# ------------------------------------------------------------------------------------------ Kennlinien
def kennlinien():
    return _lies(KENNLINIEN) or {}


# Without its own test, the curve measured earlier (spruce, F1000, test photo, cad/katze/ausgabe/laser_kennlinie.json) is used as the starting value. A custom laser test (kennlinie_setzen) is still possible and then takes precedence over the starting value.
STANDARD_KENNLINIE = {"f": 1000.0, "feld_a": None, "feld_b": None, "standard": True, "datum": "15.11.2026",
                      "leistung": [0.118, 0.126, 0.134, 0.143, 0.198, 0.218, 0.234, 0.258,
                                   0.284, 0.316, 0.335, 0.348, 0.402, 0.420, 0.438, 0.517],
                      "name": "Katzenkopf (Fichte)",
                      "quelle": "Startwert: Lasertest Katzenkopf (Fichte, F1000), kein eigener Test"}


def _leiter_kennlinie(f, a, b):
    """Level 1..16 geometrically between ladder values a and b (like kennlinie_setzen)."""
    sa, sb = LEITER[a - 1], LEITER[b - 1]
    return [round(sa * (sb / sa) ** (k / (STUFEN - 1)), 3) for k in range(STUFEN)]


# Built-in default values per material (keyword matched as a whole word in the material, like holzfarbe). Edge test on an offcut strip, evaluated from a photo: fields 1-6 invisible, 7 (13%) blotchy, 16 (80%) even, not saturated.
MATERIAL_KENNLINIEN = {
    "mdf": {"f": 1000.0, "feld_a": 7, "feld_b": 16, "standard": True, "datum": "08.12.2026", "name": "MDF",
            "leistung": _leiter_kennlinie(1000.0, 7, 16),
            "quelle": "Startwert MDF: Randprobe Geschenkbox 08.12.2026 (F1000, Feld 7–16)"},
}


def kennlinie(material):
    """Eigener Lasertest (genau dieses Material) vor eingebautem Startwert je Stichwort vor dem Katzenkopf-Startwert."""
    k = kennlinien().get(schluessel(material))
    if k:
        return k
    worte = set(re.findall(r"[a-zäöüß0-9]+", schluessel(material)))
    eingebaut = next((v for w, v in MATERIAL_KENNLINIEN.items() if w in worte), None)
    return dict(eingebaut or STANDARD_KENNLINIE, material=str(material or "").strip())


def kennlinie_setzen(material, f, feld_a, feld_b):
    """The user taps the first visible field (a) and the darkest wanted field (b) of the same ladder on the test strip. Level 1..16 lies geometrically between ladder values a and b (the ladder itself is geometric)."""
    f, a, b = float(f), int(feld_a), int(feld_b)
    if f not in F_TEST:
        raise ValueError("Leiter F%g gibt es nicht (F1000 oder F2000)" % f)
    if not (1 <= a < b <= STUFEN):
        raise ValueError("Felder: das erste sichtbare muss links vom dunkelsten liegen (1–16)")
    sa, sb = LEITER[a - 1], LEITER[b - 1]
    stufen = [round(sa * (sb / sa) ** (k / (STUFEN - 1)), 3) for k in range(STUFEN)]
    k = kennlinien()
    k[schluessel(material)] = {"material": str(material).strip(), "f": f, "feld_a": a, "feld_b": b,
                               "leistung": stufen, "datum": _jetzt(), "quelle": "Lasertest-Streifen, von Hand abgelesen"}
    _schreiben(KENNLINIEN, k)
    return k[schluessel(material)]


# ------------------------------------------------------------------------------------------ Eingaben, Lage
def _zahl(v, name, probleme, lo=None, hi=None):
    try:
        x = float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        probleme.append("%s fehlt" % name)
        return None
    if (lo is not None and x < lo) or (hi is not None and x > hi):
        probleme.append("%s %g liegt nicht zwischen %g und %g" % (name, x, lo, hi))
    return x


def eingaben_pruefen(e):
    """(clean inputs, problems). Empty problems = computable (except for the image and the characteristic curve)."""
    p = []
    s = {"titel": str(e.get("titel") or "").strip()[:80] or "Laser von Hand",
         "material": str(e.get("material") or "").strip()[:40], "vorlage": e.get("vorlage", ""),
         "notiz": str(e.get("notiz") or "")[:400]}
    if not s["material"]:
        p.append("Material fehlt")
    s["ausfraesen"] = bool(e.get("ausfraesen", True))
    s["dicke"] = _zahl(e.get("dicke"), "Dicke", p, 0.5, DICKE_MAX)
    fe = e.get("fertig") or [None, None]
    ro = e.get("rohling") or [None, None]
    # The finished size only counts when cutting out; when only lasering, the piece is the part (below = blank, up to 280 × 200). Previously "laser only" rejected boards over 260 × 190.
    s["fertig"] = ([_zahl(fe[0], "Fertigmaß Breite", p, 20.0, 260.0), _zahl(fe[1], "Fertigmaß Höhe", p, 20.0, 190.0)]
                   if s["ausfraesen"] else [None, None])
    s["rohling"] = [_zahl(ro[0], "Rohling Breite", p, 20.0, ROHLING_MAX[0]),
                    _zahl(ro[1], "Rohling Höhe", p, 20.0, ROHLING_MAX[1])]
    s["form"] = e.get("form") if e.get("form") in FORMEN else ("eckig" if not e.get("eck_r") else "rund")
    # Corner radius only counts for "round"; square = 0, oval = half the short side (below, if the dimensions are valid)
    s["eck_r"] = _zahl(e.get("eck_r", 0), "Eckradius", p, 0.0, 130.0) if s["form"] == "rund" else 0.0
    s["rand"] = _zahl(e.get("rand", 0), "Bildrand", p, 0.0, 40.0)
    s["feinheit"] = _zahl(e.get("feinheit", 0.1), "Feinheit", p)
    if s["feinheit"] is not None and not any(abs(s["feinheit"] - x) < 1e-9 for x in FEINHEITEN):
        p.append("Feinheit %g: nur %s mm" % (s["feinheit"], " / ".join("%g" % x for x in FEINHEITEN)))
    s["halten"] = e.get("halten") if e.get("halten") in ("band", "stege") else "band"
    # Cutter: "auto" (default, the program finds the best cutter itself) or the user's choice. s["fraeser"] is the one used for the calculation.
    wahl = e.get("fraeser_wahl", "auto")
    s["fraeser_wahl"] = wahl if wahl in FRAESER_WAHL else "auto"
    s["texte"] = texte_pruefen(e.get("texte"), p)
    try:
        s["helligkeit"] = max(-4, min(4, int(e.get("helligkeit") or 0)))
    except (TypeError, ValueError):
        s["helligkeit"] = 0
    a = e.get("ausschnitt") or {}
    try:
        s["ausschnitt"] = {"zoom": max(1.0, min(8.0, float(a.get("zoom", 1.0)))),
                           "x": max(-1.0, min(1.0, float(a.get("x", 0.0)))),
                           "y": max(-1.0, min(1.0, float(a.get("y", 0.0)))), "ganz": bool(a.get("ganz"))}
    except (TypeError, ValueError):
        s["ausschnitt"] = {"zoom": 1.0, "x": 0.0, "y": 0.0, "ganz": False}
    if not s["ausfraesen"]:                 # laser only: the piece is the part, its corner sits in the L-angle
        s["fertig"], s["form"], s["eck_r"], s["halten"] = list(s["rohling"]), "eckig", 0.0, "band"
        s["fraeser"], s["fraeser_grund"] = "", "nur lasern"
        if s["rand"] is not None and s["rand"] < LASER_RAND_MIN:
            p.append("Bildrand %g: beim reinen Lasern mindestens %g mm (L-Winkel)" % (s["rand"], LASER_RAND_MIN))
        if not p and min(s["rohling"]) - 2 * s["rand"] < 5:
            p.append("Bildrand %g lässt auf %g × %g kein Bild übrig" % (s["rand"], *s["rohling"]))
        return s, p
    s["fraeser"], s["fraeser_grund"] = fraeser_auto(s) if s["fraeser_wahl"] == "auto" else (s["fraeser_wahl"], "von Hand")
    if p:
        return s, p
    B, H = s["fertig"]
    RB, RH = s["rohling"]
    if s["form"] == "eckig":
        s["eck_r"] = 0.0
    elif s["form"] == "oval":
        s["eck_r"] = round(min(B, H) / 2, 3)
    R = s["eck_r"]
    if R > min(B, H) / 2 + 1e-9:
        p.append("Eckradius %g ist größer als die halbe Seite" % R)
    if s["halten"] == "stege" and max(B, H) - 2 * R < STEG_MIN_KANTE:
        p.append("Stege brauchen eine gerade Kante ab %g mm: bei dieser Form Band nehmen" % STEG_MIN_KANTE)
    if s["rand"] and s["rand"] > min(B, H) / 2 - 5:
        p.append("Bildrand %g lässt kein Bild übrig" % s["rand"])
    x0, y0 = lage(s)
    if RB - B - x0 < RAND_FERN or RH - H - y0 < RAND_FERN:
        p.append("Rohling zu klein: er braucht %g mm Rand am L-Winkel und %g mm gegenüber, also mindestens "
                 "%g × %g" % (RAND_WINKEL, RAND_FERN, B + RAND_WINKEL + RAND_FERN, H + RAND_WINKEL + RAND_FERN))
    k = fraeser.katalog().get(s["fraeser"], {})
    if s["fraeser"] and not (k.get("schnitt") or {}).get(werkstoff(s["material"])):
        p.append("%s hat keine Schnittwerte für %s: nur lasern oder anderen Fräser" % (k.get("name", s["fraeser"]),
                                                                                       werkstoff(s["material"])))
    if not s["fraeser"]:
        p.append("Kein passender Fräser im Bestand (%s)" % s["fraeser_grund"])
    elif s["fraeser"] not in {t["id"] for t in fraeser.verfuegbar()}:
        p.append("Fräser %s ist nicht im Bestand" % k.get("name", s["fraeser"]))
    elif k.get("l") and s["dicke"] + UEBER_OPFER > float(k["l"]) - 1.0:
        p.append("%s schneidet nur %g mm tief, nötig sind %g" % (k.get("name"), k["l"], s["dicke"] + UEBER_OPFER))
    return s, p


def werkstoff(material):
    m = schluessel(material)
    return next((w for w, worte in WERKSTOFFE if any(x in m for x in worte)), "holz")


def fraeser_auto(s):
    """Best cutter for cutting out: cuts deep enough (thickness + spoilboard + 1 mm clearance), then one with a spare in stock before the last of its kind, new before used, short flute (stiffer) before long, thicker before thinner.
    Outer contour: the corner radius does not constrain the cutter (outside, every corner stays as drawn).
    (id, reason) - id empty if none fits."""
    da = {t["id"]: t for t in fraeser.verfuegbar()}
    kat = fraeser.katalog()
    noetig = (s.get("dicke") or 0) + UEBER_OPFER + 1.0
    kand = []
    for f in FRAESER_WAHL:
        k, t = kat.get(f, {}), da.get(f)
        if not t or not (k.get("schnitt") or {}).get(werkstoff(s.get("material"))) or float(k.get("l") or 0) < noetig:
            continue
        b = t["bestand"]
        kand.append(((b["anzahl"] < 2, b.get("zustand") != "neu", float(k["l"]), -float(k["d"])), f, k, b))
    if not kand:
        return "", "nötig %g mm Schneide und Schnittwerte für %s" % (noetig, werkstoff(s.get("material")))
    kand.sort(key=lambda x: x[0])
    _, f, k, b = kand[0]
    return f, "Ø %s, %g mm Schneide (nötig %s), %d im Bestand%s" % (
        ("%g" % k["d"]).replace(".", ","), k["l"], ("%g" % noetig).replace(".", ","), b["anzahl"],
        ", neu" if b.get("zustand") == "neu" else "")


def texte_pruefen(roh, probleme):
    """Texts of the image: {text, font, mm (height of capital letters), x, y (center, mm from the lower left corner of the finished part), fett, hell (hell = left blank instead of burned)}. They are drawn into the raster in the browser."""
    out = []
    for t in (roh if isinstance(roh, list) else [])[:TEXT_MAX]:
        if not isinstance(t, dict):
            continue
        try:
            mm = max(TEXT_MM[0], min(TEXT_MM[1], float(t.get("mm", 10))))
            x, y = max(-50.0, min(300.0, float(t.get("x", 0)))), max(-50.0, min(250.0, float(t.get("y", 0))))
        except (TypeError, ValueError):
            probleme.append("Text: Zahl kaputt")
            continue
        font = str(t.get("font") or "Georgia")
        out.append({"text": str(t.get("text") or "")[:120], "font": font if _FONT_OK.match(font) else "Georgia",
                    "mm": round(mm, 2), "x": round(x, 2), "y": round(y, 2), "fett": bool(t.get("fett")),
                    "hell": bool(t.get("hell"))})
    return out


def lage(s):
    """Left front corner of the finished part: centered in the blank, but at least RAND_WINKEL from the L-angle. Laser only: the piece itself, corner in the L-angle."""
    if not s.get("ausfraesen", True):
        return 0.0, 0.0
    B, H = s["fertig"]
    RB, RH = s["rohling"]
    return max(RAND_WINKEL, round((RB - B) / 2, 3)), max(RAND_WINKEL, round((RH - H) / 2, 3))


def raster_mass(s):
    """Image area in machine coordinates and pixels. Margin 0: finished part + ANSCHNITT all around (the mill cuts off the excess), otherwise finished part minus margin."""
    x0, y0 = lage(s)
    B, H = s["fertig"]
    p, r = s["feinheit"], s["rand"] or 0.0
    if r <= 0:
        ax, ay, aw, ah = x0 - ANSCHNITT, y0 - ANSCHNITT, B + 2 * ANSCHNITT, H + 2 * ANSCHNITT
    else:
        ax, ay, aw, ah = x0 + r, y0 + r, B - 2 * r, H - 2 * r
    nx, ny = int(round(aw / p)), int(round(ah / p))
    return {"nx": nx, "ny": ny, "p": p, "x0": round(ax + (aw - nx * p) / 2, 3), "y0": round(ay + (ah - ny * p) / 2, 3),
            "breite_mm": round(nx * p, 3), "hoehe_mm": round(ny * p, 3)}


# ------------------------------------------------------------------------------------------ Raster, Stufen, Bilder
def pgm_schreiben(pfad, nx, ny, daten):
    if len(daten) != nx * ny:
        raise ValueError("Raster hat %d Bytes, erwartet %d × %d" % (len(daten), nx, ny))
    Path(pfad).write_bytes(b"P5\n%d %d\n255\n" % (nx, ny) + bytes(daten))


def pgm_lesen(pfad):
    roh = Path(pfad).read_bytes()
    m = re.match(rb"P5\s+(\d+)\s+(\d+)\s+255\s", roh)
    if not m:
        raise ValueError("raster.pgm ist kein 8-Bit-PGM")
    nx, ny = int(m.group(1)), int(m.group(2))
    daten = roh[m.end():]
    if len(daten) != nx * ny:
        raise ValueError("raster.pgm ist unvollständig")
    return nx, ny, daten


def stufen_lut(grau, helligkeit=0):
    """Auto-contrast (1st-99th percentile) and brightness → 256 gray values mapped to level 0..16 (0 = no burn).
    Returns (LUT as bytes, numbers). Same input → same LUT."""
    n = len(grau)
    zaehl = Counter(grau)
    hist = [zaehl.get(v, 0) for v in range(256)]

    def perzentil(q):
        grenze, summe = q * n, 0
        for v in range(256):
            summe += hist[v]
            if summe >= grenze:
                return v
        return 255
    lo, hi = perzentil(0.01), perzentil(0.99)
    if hi - lo < 8:
        lo, hi = 0, 255
    gamma = 0.85 ** int(helligkeit)
    lut = bytearray(256)
    for v in range(256):
        hell = min(1.0, max(0.0, (v - lo) / float(hi - lo))) ** gamma
        lut[v] = min(STUFEN, int((1.0 - hell) * (STUFEN + 1)))
    return bytes(lut), {"lo": lo, "hi": hi, "gamma": round(gamma, 4)}


def png_rgb(breite, hoehe, zeilen):
    """Minimaler PNG-Schreiber (8 Bit RGB). zeilen: je Zeile 3*breite Bytes."""
    roh = b"".join(b"\x00" + z for z in zeilen)

    def chunk(t, d):
        return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", breite, hoehe, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(roh, 6)) + chunk(b"IEND", b""))


def _innen_x(s, y):
    """x range of the finished part (rounded rectangle) at height y, or None."""
    x0, y0 = lage(s)
    B, H = s["fertig"]
    R = s["eck_r"] or 0.0
    if y < y0 or y > y0 + H:
        return None
    dy = max(y0 + R - y, y - (y0 + H - R), 0.0)
    if dy > R:
        return None
    dx = R - math.sqrt(max(0.0, R * R - dy * dy))
    return x0 + dx, x0 + B - dx


def nur_im_teil(s, st_bild, nx, ny):
    """Sets levels outside the finished part (+ ANSCHNITT) to 0: what the mill cuts away need not be burned by the laser (oval/circle: saves about 21% of the area for a circle). Row 0 = top as in the image."""
    m = raster_mass(s)
    x0, y0 = lage(s)
    B, H = s["fertig"]
    a, R, p = ANSCHNITT, (s["eck_r"] or 0.0), m["p"]
    out = bytearray(st_bild)
    for r in range(ny):
        y = m["y0"] + (ny - 1 - r + 0.5) * p
        innen = _innen_x_rr(x0 - a, y0 - a, B + 2 * a, H + 2 * a, R + a, y)
        z = r * nx
        if innen is None:
            out[z:z + nx] = bytes(nx)
            continue
        i0 = max(0, min(nx, math.ceil((innen[0] - m["x0"]) / p - 0.5)))
        i1 = max(0, min(nx, math.floor((innen[1] - m["x0"]) / p - 0.5) + 1))
        out[z:z + i0] = bytes(i0)
        out[z + i1:z + nx] = bytes(nx - i1)
    return bytes(out)


def _innen_x_rr(x0, y0, B, H, R, y):
    if y < y0 or y > y0 + H:
        return None
    dy = max(y0 + R - y, y - (y0 + H - R), 0.0)
    if dy > R:
        return None
    dx = R - math.sqrt(max(0.0, R * R - dy * dy))
    return x0 + dx, x0 + B - dx


def vorschau_png(s, st_bild, nx, ny, max_breite=900):
    """Burn simulation in image orientation (row 0 = back): level k → fraction k/16 between wood and burn; what the mill cuts off is darkened. Only in the app data, only for the user."""
    holz, brand = holzfarbe(s["material"]), BRAND
    farbe = [bytes(int(round(h + (b - h) * k / STUFEN)) for h, b in zip(holz, brand)) for k in range(STUFEN + 1)]
    schatten = [bytes(int(c * 0.35 + 40) for c in f) for f in farbe]
    schritt = max(1, int(math.ceil(nx / float(max_breite))))
    m = raster_mass(s)
    p = m["p"]
    spalten = range(0, nx, schritt)
    zeilen = []
    for jj in range(0, ny, schritt):
        y = m["y0"] + (ny - 1 - jj + 0.5) * p
        innen = _innen_x(s, y)
        z = st_bild[jj * nx:(jj + 1) * nx]
        teile = []
        for i in spalten:
            x = m["x0"] + (i + 0.5) * p
            drin = innen is not None and innen[0] <= x <= innen[1]
            teile.append((farbe if drin else schatten)[z[i]])
        zeilen.append(b"".join(teile))
    return png_rgb(len(spalten), len(zeilen), zeilen)


# ------------------------------------------------------------------------------------------ G-Code
class Gcode:
    """Wie cad/katze/laserraster.LaserGcode, ohne numpy. Raster-Elemente: Zeilen als bytes (Code je Pixel, 0 = kein
    Brand), S-Tabelle je Code; Zeile 0 = vorn (kleinstes Y)."""

    def __init__(self, kopf):
        self.z = ["(%s)" % _ascii(k) for k in kopf] + ["G21", "G90", "G94", "G17", "G54"]
        self.pos = None
        self.bewegungen = []
        self.scharf = False

    def zeile(self, s):
        self.z.append(s)

    def g0(self, x, y, z=None):
        if self.pos is not None and (x, y) == self.pos[:2] and (z is None or z == self.pos[2]):
            return
        teile = ["G0", "X" + _f(x), "Y" + _f(y)]
        if self.pos is not None and (x, y) == self.pos[:2]:
            teile = ["G0"]
        if z is not None and (self.pos is None or z != self.pos[2]):
            teile.append("Z" + _f(z))
        teile.append("S0")
        self.zeile(" ".join(teile))
        if self.pos is not None:
            self.bewegungen.append((self.pos[:2], (x, y), EILGANG))
        self.pos = (x, y, self.pos[2] if (z is None and self.pos is not None) else z)

    def g1(self, x, y, f, s):
        if not 0.0 < s <= 1.0:
            raise ValueError("S %.4f außerhalb 0..1" % s)
        if not self.scharf:
            raise ValueError("G1 vor M3")
        self.zeile("G1 X%s Y%s F%d S%.3f" % (_f(x), _f(y), round(f), s))
        self.bewegungen.append((self.pos[:2], (x, y), f))
        self.pos = (x, y, self.pos[2])

    def laser_an(self, x, y, z):
        self.zeile("M5")
        self.zeile("M321")
        self.pos = None
        self.g0(x, y)
        self.zeile("G0 Z%s S0" % _f(z))
        self.pos = (x, y, z)
        self.zeile("M3")
        self.scharf = True

    def laser_aus(self):
        self.zeile("M5")
        self.zeile("M322")
        self.scharf = False

    def element(self, el):
        p, f, z, S = el["p"], float(el["f"]), float(el["z"]), el["S"]
        ue = ueberlauf_mm(f)
        self.zeile("(%s: F%d, Z%s, Zeilen x, Ueberlauf %.1f mm)" % (_ascii(el["name"]), f, _f(z), ue))
        if self.pos is not None and z != self.pos[2]:
            self.zeile("G0 Z%s S0" % _f(z))
            self.pos = (self.pos[0], self.pos[1], z)
        vor = True
        for j, zeile in enumerate(el["zeilen"]):
            laeufe = [(m.start(), m.end(), zeile[m.start()]) for m in RUN.finditer(zeile)]
            if not laeufe:
                continue
            y = round(el["y0"] + (j + 0.5) * p, 4)
            st = [(round(el["x0"] + a * p, 4), round(el["x0"] + b * p, 4), S[c]) for a, b, c in laeufe]
            if not vor:
                st = [(b, a, s) for a, b, s in reversed(st)]
            d = 1.0 if vor else -1.0
            self.g0(round(st[0][0] - d * ue, 4), y)
            for a, b, s in st:
                self.g0(a, y)
                self.g1(b, y, f, s)
            self.g0(round(st[-1][1] + d * ue, 4), y)
            vor = not vor

    def erster_punkt(self, el):
        """Startpunkt vor M3: erste Brennzeile, Überlauf vor dem ersten Lauf."""
        for j, zeile in enumerate(el["zeilen"]):
            m = RUN.search(zeile)
            if m:
                return (round(el["x0"] + m.start() * el["p"] - ueberlauf_mm(float(el["f"])), 4),
                        round(el["y0"] + (j + 0.5) * el["p"], 4))
        raise ValueError("Element %s brennt nichts" % el["name"])

    def zeit_min(self):
        """Run time with acceleration (laserraster.zeit_min): corner = standstill, straight continuation = the slower of the two speeds."""
        bw = [(a, b, f / 60.0) for a, b, f in self.bewegungen if math.dist(a, b) > 1e-9]
        n = len(bw)
        if not n:
            return 0.0
        L = [math.dist(a, b) for a, b, _ in bw]
        rich = [((b[0] - a[0]) / ln, (b[1] - a[1]) / ln) for (a, b, _), ln in zip(bw, L)]
        vj = [0.0] * (n + 1)
        for k in range(1, n):
            gerade = abs(rich[k][0] * rich[k - 1][0] + rich[k][1] * rich[k - 1][1] - 1) < 1e-9
            vj[k] = min(bw[k - 1][2], bw[k][2]) if gerade else 0.0
        for k in range(n):
            vj[k + 1] = min(vj[k + 1], math.sqrt(vj[k] ** 2 + 2 * BESCHL * L[k]))
        for k in range(n - 1, -1, -1):
            vj[k] = min(vj[k], math.sqrt(vj[k + 1] ** 2 + 2 * BESCHL * L[k]))
        t = 0.0
        for k in range(n):
            v0, v1, vm, ln = vj[k], vj[k + 1], bw[k][2], L[k]
            vp = min(vm, math.sqrt((2 * BESCHL * ln + v0 ** 2 + v1 ** 2) / 2))
            s_a, s_b = (vp ** 2 - v0 ** 2) / (2 * BESCHL), (vp ** 2 - v1 ** 2) / (2 * BESCHL)
            t += (vp - v0) / BESCHL + (vp - v1) / BESCHL + max(0.0, ln - s_a - s_b) / vp if vp > 0 else 0.0
        return t / 60.0

    def text(self):
        return "\n".join(self.z) + "\n"


def schnitt_daten(s):
    """Tool and geometry for cutting out (for generator AND checker). None: laser only."""
    if not s.get("ausfraesen", True):
        return None
    k = fraeser.katalog()[s["fraeser"]]
    w = (k.get("schnitt") or {}).get(werkstoff(s.get("material"))) or {}
    d = float(k["d"])
    tiefe = round(s["dicke"] + UEBER_OPFER, 3)
    ap = float(w.get("ap", 1.0))
    n = int(math.ceil(tiefe / ap - 1e-9))
    x0, y0 = lage(s)
    return {"t": 1, "fraeser": s["fraeser"], "name": k["name"], "dose": k.get("dose", ""), "d": d, "r": d / 2,
            "n": int(w.get("n", 10000)), "f": int(w.get("f", 1000)), "fz": int(w.get("fz", 300)), "ap": ap,
            "z_ende": -tiefe, "ebenen": [round(-min(ap * (i + 1), tiefe), 3) for i in range(n)],
            "steg_z": round(-(s["dicke"] - STEG_H), 3) if s["halten"] == "stege" else None,
            "x0": x0, "y0": y0, "B": s["fertig"][0], "H": s["fertig"][1], "R": s["eck_r"] or 0.0,
            "o_grob": round(d / 2 + SCHLICHT, 4), "o_fein": round(d / 2, 4)}


def _umriss(sd, o):
    """Cutter path outside the finished part, clockwise (outside + M3 = climb milling, W21). Starts at the bottom of the left edge. Segments: ('L', a, b, side) and ('A', a, b, center)."""
    x0, y0, B, H, R = sd["x0"], sd["y0"], sd["B"], sd["H"], sd["R"]
    p = [(x0 - o, y0 + R), (x0 - o, y0 + H - R), (x0 + R, y0 + H + o), (x0 + B - R, y0 + H + o),
         (x0 + B + o, y0 + H - R), (x0 + B + o, y0 + R), (x0 + B - R, y0 - o), (x0 + R, y0 - o)]
    mitten = [(x0 + R, y0 + H - R), (x0 + B - R, y0 + H - R), (x0 + B - R, y0 + R), (x0 + R, y0 + R)]
    seg = []
    for i in range(4):
        a, b, c = p[2 * i], p[2 * i + 1], p[(2 * i + 2) % 8]
        if math.dist(a, b) > 1e-9:
            seg.append(("L", a, b, i))
        seg.append(("A", b, c, mitten[i]))
    return seg


def stege(sd):
    """One tab in the middle of each straight edge ≥ STEG_MIN_KANTE: (center x, center y, direction, half length of the cutter center that must stay above steg_z)."""
    if sd is None or sd["steg_z"] is None:
        return []
    out = []
    for art, a, b, *_ in _umriss(sd, sd["o_fein"]):
        if art == "L" and math.dist(a, b) >= STEG_MIN_KANTE:
            ln = math.dist(a, b)
            out.append(((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, ((b[0] - a[0]) / ln, (b[1] - a[1]) / ln),
                        STEG_L / 2 + sd["r"]))
    return out


def ausfraesen(sd):
    """Lines for T1: contour in layers with allowance, then a finishing pass at full depth; tabs raised."""
    o = ["", "(=== T1 %s [%s Dose] ===)" % (_ascii(sd["name"]), _ascii(sd["dose"] or "?")), "M5", "M493.2 T-1", "T1 M6", "G4 P3"]
    st = stege(sd)

    def runde(off, z, zeilen):
        for art, a, b, x in _umriss(sd, off):
            if art == "A":
                zeilen.append("G2 X%s Y%s I%s J%s F%d" % (_f(b[0]), _f(b[1]), _f(x[0] - a[0]), _f(x[1] - a[1]), sd["f"]))
                continue
            stueck = []
            if sd["steg_z"] is not None and z < sd["steg_z"] - 1e-9:
                ln = math.dist(a, b)
                ux, uy = (b[0] - a[0]) / ln, (b[1] - a[1]) / ln
                for mx, my, _r, h in st:
                    s_m = (mx - a[0]) * ux + (my - a[1]) * uy
                    quer = abs(-(mx - a[0]) * uy + (my - a[1]) * ux)
                    if 0 < s_m < ln and abs(quer - (off - sd["o_fein"])) < 0.5:
                        stueck.append(s_m)
            for s_m in stueck:
                pa = (a[0] + (s_m - h) * ux, a[1] + (s_m - h) * uy)
                pb = (a[0] + (s_m + h) * ux, a[1] + (s_m + h) * uy)
                zeilen += ["G1 X%s Y%s F%d" % (_f(pa[0]), _f(pa[1]), sd["f"]),
                           "G1 Z%s F%d" % (_f(sd["steg_z"]), sd["fz"]),
                           "G1 X%s Y%s F%d" % (_f(pb[0]), _f(pb[1]), sd["f"]),
                           "G1 Z%s F%d" % (_f(z), sd["fz"])]
            zeilen.append("G1 X%s Y%s F%d" % (_f(b[0]), _f(b[1]), sd["f"]))

    start_g = _umriss(sd, sd["o_grob"])[0][1]
    o += ["G0 X%s Y%s" % (_f(start_g[0]), _f(start_g[1])), "M3 S%d" % sd["n"], "G4 P2", "G0 Z%s" % _f(Z_SICHER)]
    for z in sd["ebenen"]:
        o.append("G1 X%s Y%s Z%s F%d" % (_f(start_g[0]), _f(start_g[1]), _f(z), sd["fz"]))
        runde(sd["o_grob"], z, o)
    start_f = _umriss(sd, sd["o_fein"])[0][1]
    o.append("(Schlichtgang %.1f mm)" % SCHLICHT)
    o += ["G0 Z%s" % _f(Z_SICHER), "G0 X%s Y%s" % (_f(start_f[0]), _f(start_f[1])),
          "G1 Z%s F%d" % (_f(sd["z_ende"]), sd["fz"])]                   # plunge in the already milled slot
    runde(sd["o_fein"], sd["z_ende"], o)
    o.append("G0 Z%s" % _f(Z_SICHER))
    return o


def ende_zeilen():
    return ["", "(=== Ende ===)", "M5", "G0 Z%s" % _f(Z_ENDE), "G28", "M30"]


def portraet_elemente(s, st_bild, nx, ny, kl):
    m = raster_mass(s)
    zeilen = [st_bild[(ny - 1 - j) * nx:(ny - j) * nx] for j in range(ny)]      # Maschine: Zeile 0 = vorn
    return [{"name": "Bild", "zeilen": zeilen, "x0": m["x0"], "y0": m["y0"], "p": m["p"], "nx": nx, "ny": ny,
             "f": float(kl["f"]), "z": LASER_Z, "S": [0.0] + [float(v) for v in kl["leistung"]]}]


def portraet_gcode(s, st_bild, nx, ny, kl):
    """G-code + target for the checker. Laser (if anything burns), then T1 cuts out."""
    els = portraet_elemente(s, st_bild, nx, ny, kl)
    sd = schnitt_daten(s)
    m = raster_mass(s)
    B, H = s["fertig"]
    RB, RH = s["rohling"]
    brennt = any(RUN.search(z) for z in els[0]["zeilen"])
    if sd is None:                          # laser only (any kind of lasering)
        kopf = ["%s - Laser von Hand - Carvera Air, nur Laser 5 W" % s["titel"],
                "erzeugt von vibemill/app/handlaser.py - nicht von Hand aendern",
                "Werkstueck %g x %g x %g %s, Ecke im L-Winkel, Nullpunkt Anker 1 0/0, Z0 = Oberseite"
                % (RB, RH, s["dicke"], s["material"]),
                "Bild %d x %d Pixel zu %g mm, %g mm vom Rand" % (nx, ny, m["p"], s["rand"]),
                "Laser F%d, Leistung Stufe 1-16: %s" % (els[0]["f"], " ".join("%.3f" % v for v in els[0]["S"][1:]))]
    elif not brennt:                        # cut out only: lasering is already done (the board had come loose)
        kopf = ["%s - Laser von Hand - Carvera Air, NUR T1 ausfraesen (gelasert ist schon)" % s["titel"],
                "erzeugt von vibemill/app/handlaser.py - nicht von Hand aendern",
                "Rohling %g x %g x %g %s auf MDF-Opferplatte, Nullpunkt Anker 1 0/0, Z0 = Oberseite"
                % (RB, RH, s["dicke"], s["material"]),
                "Fertigteil %g x %g, Ecken R %g, bei X %g Y %g" % (B, H, sd["R"], sd["x0"], sd["y0"]),
                "Ausfraesen %s, durch bis Z%s (%g mm in die Opferplatte), %s"
                % (sd["name"], _f(sd["z_ende"]), UEBER_OPFER,
                   "Stege %g lang, %g hoch" % (STEG_L, STEG_H) if sd["steg_z"] is not None else "ohne Stege, vollflaechig geklebt")]
    else:
        kopf = ["%s - Laser von Hand - Carvera Air, erst Laser 5 W, dann T1 ausfraesen" % s["titel"],
                "erzeugt von vibemill/app/handlaser.py - nicht von Hand aendern",
                "Rohling %g x %g x %g %s auf MDF-Opferplatte, Nullpunkt Anker 1 0/0, Z0 = Oberseite"
                % (RB, RH, s["dicke"], s["material"]),
                "Fertigteil %g x %g, Ecken R %g, bei X %g Y %g; Bild %d x %d Pixel zu %g mm"
                % (B, H, sd["R"], sd["x0"], sd["y0"], nx, ny, m["p"]),
                "Laser F%d, Leistung Stufe 1-16: %s" % (els[0]["f"], " ".join("%.3f" % v for v in els[0]["S"][1:])),
                "Ausfraesen %s, durch bis Z%s (%g mm in die Opferplatte), %s"
                % (sd["name"], _f(sd["z_ende"]), UEBER_OPFER,
                   "Stege %g lang, %g hoch" % (STEG_L, STEG_H) if sd["steg_z"] is not None else "ohne Stege, vollflaechig geklebt")]
    g = Gcode(kopf)
    if brennt:
        g.zeile("")
        g.zeile("(=== %s - Laser ===)" % _ascii(s["titel"]))
        g.laser_an(*g.erster_punkt(els[0]), LASER_Z)
        g.element(els[0])
        g.laser_aus()
    laser_min = g.zeit_min()
    for z in (ausfraesen(sd) if sd is not None else []) + ende_zeilen():
        g.zeile(z)
    soll = {"elemente": [{k: v for k, v in e.items() if k != "zeilen"} | {"daten": b"".join(e["zeilen"])}
                         for e in els] if brennt else [],
            "rohling": [RB, RH, s["dicke"]], "schnitt": sd, "stege": stege(sd), "laser_z": LASER_Z}
    return g.text(), soll, laser_min


def teststreifen_elemente():
    """Two ladders (F1000 top, F2000 bottom), 16 fields each, ladder value 4-80%; count marks under fields 4/8/12/16 and row dots on the left (1 dot top, 2 bottom), with F1000 and TEST_MARKE_S."""
    p = TEST_P
    fb, fh = int(round(TEST_FELD[0] / p)), int(round(TEST_FELD[1] / p))
    tl = int(round(TEST_TEILUNG / p))
    nx = 15 * tl + fb
    zeile = bytearray(nx)
    for k in range(STUFEN):
        zeile[k * tl:k * tl + fb] = bytes([k + 1]) * fb
    els = []
    for f in F_TEST:
        els.append({"name": "Leiter F%d" % f, "zeilen": [bytes(zeile)] * fh, "x0": TEST_X0, "y0": TEST_Y[f], "p": p,
                    "nx": nx, "ny": fh, "f": f, "z": LASER_Z, "S": [0.0] + LEITER})
    # Count marks 1 × 1 mm, 2.5 mm below the lower ladder, centered under fields 4, 8, 12, 16
    mk = int(round(1.0 / p))
    mz = bytearray(nx)
    for k in (3, 7, 11, 15):
        a = k * tl + (fb - mk) // 2
        mz[a:a + mk] = b"\x01" * mk
    els.append({"name": "Zaehlmarken", "zeilen": [bytes(mz)] * mk, "x0": TEST_X0, "y0": TEST_Y[2000.0] - 3.5, "p": p,
                "nx": nx, "ny": mk, "f": 1000.0, "z": LASER_Z, "S": [0.0, TEST_MARKE_S]})
    # Reihenpunkte links: oben 1, unten 2 (je 0,8 × 0,8, Abstand 1,6)
    pk, px0 = int(round(0.8 / p)), 2.6
    breite = int(round(2.6 / p))
    rp = []
    for f, anzahl in ((2000.0, 2), (1000.0, 1)):
        y_mitte = TEST_Y[f] + TEST_FELD[1] / 2
        rp.append((y_mitte, anzahl))
    y_min = min(y for y, _ in rp) - 2.0
    ny = int(round((max(y for y, _ in rp) + 2.0 - y_min) / p))
    zeilen = [bytearray(breite) for _ in range(ny)]
    for y_mitte, anzahl in rp:
        j0 = int(round((y_mitte - y_min) / p)) - pk // 2
        for q in range(anzahl):
            i0 = q * 2 * pk
            for j in range(j0, j0 + pk):
                zeilen[j][i0:i0 + pk] = b"\x01" * pk
    els.append({"name": "Reihenpunkte", "zeilen": [bytes(z) for z in zeilen], "x0": px0, "y0": round(y_min, 3), "p": p,
                "nx": breite, "ny": ny, "f": 1000.0, "z": LASER_Z, "S": [0.0, TEST_MARKE_S]})
    return els


def teststreifen_layout():
    """For the app: fields of the strip in mm (to tap after the test)."""
    return {"rohling": list(TEST_ROHLING), "leiter": LEITER, "feld": list(TEST_FELD), "teilung": TEST_TEILUNG,
            "x0": TEST_X0, "reihen": [{"f": f, "y0": TEST_Y[f]} for f in F_TEST]}


def teststreifen_gcode(material):
    els = teststreifen_elemente()
    kopf = ["Lasertest %s - Laser von Hand - Carvera Air, Laser 5 W" % material,
            "erzeugt von vibemill/app/handlaser.py - nicht von Hand aendern",
            "Streifen %g x %g, Nullpunkt Anker 1 0/0 [Streifenecke im L-Winkel], Z0 = Oberseite" % TEST_ROHLING,
            "oben Leiter F1000 [1 Punkt], unten F2000 [2 Punkte], je 16 Felder, Leistung: %s"
            % " ".join("%d" % round(v * 100) for v in LEITER),
            "Zaehlmarken unter Feld 4, 8, 12, 16"]
    g = Gcode(kopf)
    g.zeile("")
    g.zeile("(=== Lasertest - Laser ===)")
    g.laser_an(*g.erster_punkt(els[0]), LASER_Z)
    for el in els:
        g.element(el)
    g.laser_aus()
    minuten = g.zeit_min()
    for z in ende_zeilen():
        g.zeile(z)
    soll = {"elemente": [{k: v for k, v in e.items() if k != "zeilen"} | {"daten": b"".join(e["zeilen"])} for e in els],
            "rohling": list(TEST_ROHLING) + [None], "schnitt": None, "stege": [], "laser_z": LASER_Z}
    return g.text(), soll, minuten


# ------------------------------------------------------------------------------------------ Prüfer
def _abstand_teil(sd, x, y):
    """Vorzeichenbehafteter Abstand eines Punkts zum Fertigteil (abgerundetes Rechteck), außen positiv."""
    cx, cy = sd["x0"] + sd["B"] / 2, sd["y0"] + sd["H"] / 2
    hx, hy, R = sd["B"] / 2 - sd["R"], sd["H"] / 2 - sd["R"], sd["R"]
    qx, qy = abs(x - cx) - hx, abs(y - cy) - hy
    return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - R


def pruefen(text, soll, max_fehler=25):
    """Independent check: reads only the G-code and compares it with the target (raster per element, contour, tabs).
    Returns {"ok", "fehler": [...], "zahlen": {...}}; messages contain only numbers (never image content)."""
    fehler = []
    weitere = [0]

    def fehl(msg):
        if len(fehler) < max_fehler:
            fehler.append(msg)
        else:
            weitere[0] += 1
    els = soll["elemente"]
    ist = [array("H", bytes(2 * e["nx"] * e["ny"])) for e in els]
    RB, RH = soll["rohling"][0], soll["rohling"][1]
    sd = soll.get("schnitt")
    phase = "kopf"
    x = y = z = None
    modus, f_akt, s_akt = None, None, None
    m5_zuletzt = False
    werkzeug = None
    spindel = None
    laser_bew = []                                   # (x0, y0, x1, y1, f, brennt)
    schnitt = {"z_min": None, "laenge": Counter(), "punkte": 0}
    gesehen_m321 = gesehen_m322 = gesehen_m30 = gesehen_g28 = False
    n_zeilen = 0

    def laser_g1(nr, x, y, z, nx_, ny_, f, s, mit_z):
        if s is None or not 0.0 < s <= 1.0:
            fehl("Zeile %d: Laser-G1 mit S %s (erlaubt 0 < S ≤ 1)" % (nr, s))
        elif z is None or abs(z - soll["laser_z"]) > 1e-6 or mit_z:
            fehl("Zeile %d: gebrannt nicht in Fokushöhe Z%s" % (nr, _f(soll["laser_z"])))
        elif abs(ny_ - y) > 1e-9:
            fehl("Zeile %d: Brennlinie nicht waagerecht" % nr)
        elif not (0.0 <= min(x, nx_) and max(x, nx_) <= RB and 0.0 <= ny_ <= RH):
            fehl("Zeile %d: Brennlinie außerhalb des Rohlings" % nr)
        else:
            _brennen(els, ist, x, nx_, ny_, f, s, nr, fehl)
        laser_bew.append((x, y, nx_, ny_, f or 0.0, True))

    for nr, roh in enumerate(text.split("\n"), 1):
        # Fast path for the raster lines (almost all lines): "G1 X… Y… F… S…" and "G0 X… Y… S0", same checks
        if phase == "scharf" and x is not None and not gesehen_m30 and roh[:4] in ("G1 X", "G0 X"):
            t = roh.split(" ")
            try:
                if t[0] == "G1" and len(t) == 5 and t[2][0] == "Y" and t[3][0] == "F" and t[4][0] == "S":
                    nx_, ny_, f_akt, s = float(t[1][1:]), float(t[2][1:]), float(t[3][1:]), float(t[4][1:])
                    modus = 1
                elif t[0] == "G0" and len(t) == 4 and t[2][0] == "Y" and t[3] == "S0":
                    nx_, ny_, s = float(t[1][1:]), float(t[2][1:]), None
                    modus = 0
                else:
                    t = None
            except (ValueError, IndexError):
                t = None
            if t is not None:
                n_zeilen += 1
                if not (VERFAHR[0] <= nx_ <= VERFAHR[1] and VERFAHR[2] <= ny_ <= VERFAHR[3]):
                    fehl("Zeile %d: X %.1f / Y %.1f außerhalb des Verfahrwegs" % (nr, nx_, ny_))
                if modus == 0:
                    laser_bew.append((x, y, nx_, ny_, EILGANG, False))
                else:
                    laser_g1(nr, x, y, z, nx_, ny_, f_akt, s, False)
                x, y = nx_, ny_
                continue
        zeile = (re.sub(r"\([^)]*\)", "", roh) if "(" in roh else roh).strip().upper()
        if not zeile:
            continue
        n_zeilen += 1
        if gesehen_m30:
            fehl("Zeile %d: nach M30 steht noch G-Code" % nr)
            break
        if re.search(r"\bM0?6\s*T\d", zeile):
            fehl("Zeile %d: „M6 T…“ statt „T… M6“ [S01]" % nr)
        woerter = WORT.findall(zeile)
        if not woerter or "".join(b + w for b, w in woerter) != zeile.replace(" ", ""):
            fehl("Zeile %d: nicht lesbar" % nr)
            continue
        w = {}
        gs, ms = [], []
        for b, v in woerter:
            if b == "G":
                gs.append(float(v))
            elif b == "M":
                ms.append(float(v))
            else:
                w[b] = float(v)
        for g in gs:
            if g not in (0, 1, 2, 4, 17, 21, 28, 54, 90, 94):
                fehl("Zeile %d: G%g ist hier nicht vorgesehen" % (nr, g))
        for m in ms:
            if m not in (3, 5, 6, 30, 321, 322, 493.2):
                fehl("Zeile %d: M%g ist hier nicht vorgesehen" % (nr, m))
        if 493.2 in ms:                              # [M13] clear the remembered tool: the change afterwards asks
            if w.get("T") != -1:
                fehl("Zeile %d: M493.2 nur mit T-1" % nr)
            continue
        if 6 in ms:
            t = int(w.get("T", -1))
            if phase not in ("kopf", "nach_laser") or not m5_zuletzt:
                fehl("Zeile %d: Werkzeugwechsel nicht nach M5 / mitten im Laser" % nr)
            if sd is None or t != sd["t"]:
                fehl("Zeile %d: Werkzeug T%d, erwartet %s" % (nr, t, "keins" if sd is None else "T%d" % sd["t"]))
            werkzeug, phase, spindel = t, "fraese", None
            z = None                                 # nach dem Wechsel steht Z oben, aber unbekannt
            continue
        if 321 in ms:
            if phase != "kopf" or not m5_zuletzt:
                fehl("Zeile %d: M321 nicht am Anfang nach M5" % nr)
            phase, gesehen_m321 = "laser", True
            x = y = z = None
            continue
        if 322 in ms:
            if phase not in ("laser", "laser_aus") or not m5_zuletzt:
                fehl("Zeile %d: M322 ohne M5 davor (Laser noch an)" % nr)
            phase, gesehen_m322 = "nach_laser", True
            continue
        if 3 in ms:
            if phase == "laser":
                phase = "scharf"
            elif phase == "fraese":
                spindel = w.get("S")
                if sd and spindel != sd["n"]:
                    fehl("Zeile %d: Drehzahl %s, erwartet %d" % (nr, spindel, sd["n"]))
            else:
                fehl("Zeile %d: M3 außerhalb von Laser und Fräsen" % nr)
            m5_zuletzt = False
            continue
        if 5 in ms:
            m5_zuletzt = True
            if phase == "scharf":
                phase = "laser_aus"
            spindel = None
            continue
        if 30 in ms:
            gesehen_m30 = True
            if not m5_zuletzt:
                fehl("Zeile %d: M30 ohne M5 davor" % nr)
            continue
        if 28 in gs:
            gesehen_g28 = True
            continue
        if 4 in gs:
            if w.get("P", 0) > 5:
                fehl("Zeile %d: G4 P%g – P sind Sekunden [M15]" % (nr, w["P"]))
            continue
        bew = [g for g in gs if g in (0, 1, 2)]
        if bew:
            modus = bew[-1]
        if not any(k in w for k in "XYZ"):
            if "F" in w or "S" in w:
                fehl("Zeile %d: F/S ohne Bewegung" % nr)
            continue
        if modus is None:
            fehl("Zeile %d: Bewegung ohne G0/G1" % nr)
            continue
        if "F" in w:
            f_akt = w["F"]
        nx_, ny_, nz_ = w.get("X", x), w.get("Y", y), w.get("Z", z)
        if nx_ is None or ny_ is None:
            fehl("Zeile %d: erste Bewegung ohne X und Y" % nr)
            x, y, z = nx_, ny_, nz_
            continue
        if not (VERFAHR[0] <= nx_ <= VERFAHR[1] and VERFAHR[2] <= ny_ <= VERFAHR[3]):
            fehl("Zeile %d: X %.1f / Y %.1f außerhalb des Verfahrwegs" % (nr, nx_, ny_))
        if phase in ("laser", "scharf", "laser_aus"):
            if modus == 2:
                fehl("Zeile %d: Bogen im Laserteil" % nr)
            elif modus == 0:
                if w.get("S") != 0.0:
                    fehl("Zeile %d: G0 im Laserteil ohne S0" % nr)
                if x is not None and y is not None:
                    laser_bew.append((x, y, nx_, ny_, EILGANG, False))
            else:
                if phase != "scharf":
                    fehl("Zeile %d: G1 ohne M3 im Laserteil" % nr)
                laser_g1(nr, x, y, z, nx_, ny_, f_akt, w.get("S"), "Z" in w)
        elif phase == "fraese":
            _schnitt_bewegung(sd, soll, schnitt, modus, (x, y, z), (nx_, ny_, nz_), w, f_akt, spindel, nr, fehl)
        else:
            if modus != 0:
                fehl("Zeile %d: Vorschub-Bewegung außerhalb von Laser und Fräsen" % nr)
            if "S" in w and w["S"] != 0:
                fehl("Zeile %d: S außerhalb des Lasers" % nr)
        x, y, z = nx_, ny_, nz_
    # Overrun: every straight move along a line with burn segments needs a run-up at the front and back (BESCHL)
    _ueberlauf(laser_bew, fehl)
    # Soll ⟷ Ist je Element
    for e, a in zip(els, ist):
        soll_a = array("H", (int(round(e["S"][c] * 1000)) for c in e["daten"]))
        if a != soll_a:
            zu_viel = sum(1 for u, v in zip(a, soll_a) if u and not v)
            fehlt = sum(1 for u, v in zip(a, soll_a) if v and not u)
            anders = sum(1 for u, v in zip(a, soll_a) if u and v and u != v)
            fehl("%s: %d Pixel fehlen, %d zu viel, %d mit anderer Leistung" % (e["name"], fehlt, zu_viel, anders))
    if els and not gesehen_m321:
        fehl("kein M321 (Lasermodul)")
    if els and not gesehen_m322:
        fehl("kein M322 am Laserende")
    if not gesehen_m30:
        fehl("kein M30 am Ende")
    if not gesehen_g28:
        fehl("kein G28 (Parken) am Ende")
    if sd:
        _schnitt_abschluss(sd, schnitt, werkzeug, fehl)
    if weitere[0]:
        fehler.append("… und %d weitere" % weitere[0])
    return {"ok": not fehler, "fehler": fehler,
            "zahlen": {"zeilen": n_zeilen, "brennstuecke": sum(1 for b in laser_bew if b[5]),
                       "schnitt_z_min": schnitt["z_min"]}}


def _brennen(els, ist, xa, xb, y, f, s, nr, fehl):
    for k, e in enumerate(els):
        p = e["p"]
        if not (e["y0"] - 1e-6 <= y <= e["y0"] + e["ny"] * p + 1e-6):
            continue
        lo, hi = min(xa, xb), max(xa, xb)
        if not (e["x0"] - 1e-6 <= lo and hi <= e["x0"] + e["nx"] * p + 1e-6):
            continue
        jf = (y - e["y0"]) / p - 0.5
        j = int(round(jf))
        ia_f, ib_f = (lo - e["x0"]) / p, (hi - e["x0"]) / p
        ia, ib = int(round(ia_f)), int(round(ib_f))
        if abs(jf - j) > 0.01 or abs(ia_f - ia) > 0.01 or abs(ib_f - ib) > 0.01 or not (0 <= j < e["ny"]) or ia >= ib:
            fehl("Zeile %d: Brennstück liegt nicht auf dem Pixelraster von %s" % (nr, e["name"]))
            return
        if f is None or abs(f - e["f"]) > 1e-6:
            fehl("Zeile %d: Vorschub F%s statt F%d" % (nr, f, e["f"]))
        a = ist[k]
        o = j * e["nx"]
        if max(a[o + ia:o + ib]):
            fehl("Zeile %d: Pixel doppelt gebrannt" % nr)
        a[o + ia:o + ib] = array("H", [int(round(s * 1000))]) * (ib - ia)
        return
    fehl("Zeile %d: Brennstück außerhalb aller Bildfelder" % nr)


def _ueberlauf(bew, fehl):
    i, n = 0, len(bew)
    while i < n:
        x0, y0, x1, y1 = bew[i][:4]
        if abs(y1 - y0) > 1e-9 or abs(x1 - x0) < 1e-9:
            i += 1
            continue
        richtung = 1 if x1 > x0 else -1
        k = i
        while k + 1 < n:
            a0, b0, a1, b1 = bew[k + 1][:4]
            if abs(b0 - y0) > 1e-9 or abs(b1 - y0) > 1e-9 or (a1 - a0) * richtung <= 1e-9:
                break
            k += 1
        brenn = [j for j in range(i, k + 1) if bew[j][5]]
        if brenn:
            f = max(bew[j][4] for j in brenn)
            vor = abs(bew[brenn[0]][0] - bew[i][0])
            nach = abs(bew[k][2] - bew[brenn[-1]][2])
            if vor < anlauf_mm(f) - 1e-6 or nach < anlauf_mm(f) - 1e-6:
                fehl("Zeile bei Y %.3f: Überlauf %.2f / %.2f mm, nötig %.2f (F%d)" % (y0, vor, nach, anlauf_mm(f), f))
        i = k + 1


def _proben(a, b, modus, w):
    """Punkte entlang einer Bewegung (Strecke alle 0,5 mm, Bogen alle 2°)."""
    if modus == 2:
        cx, cy = a[0] + w.get("I", 0.0), a[1] + w.get("J", 0.0)
        r0, r1 = math.hypot(a[0] - cx, a[1] - cy), math.hypot(b[0] - cx, b[1] - cy)
        w0, w1 = math.atan2(a[1] - cy, a[0] - cx), math.atan2(b[1] - cy, b[0] - cx)
        while w1 >= w0 - 1e-12:
            w1 -= 2 * math.pi                        # G2 = im Uhrzeigersinn: Winkel nimmt ab
        n = max(2, int(math.ceil(math.degrees(w0 - w1) / 2.0)))
        pts = [(cx + r0 * math.cos(w0 + (w1 - w0) * k / n), cy + r0 * math.sin(w0 + (w1 - w0) * k / n),
                a[2] + (b[2] - a[2]) * k / n) for k in range(n + 1)]
        return pts, abs(r0 - r1), r0 * (w0 - w1)
    ln = math.dist(a[:2], b[:2])
    n = max(1, int(math.ceil(ln / 0.5)))
    return [tuple(a[q] + (b[q] - a[q]) * k / n for q in range(3)) for k in range(n + 1)], 0.0, ln


def _schnitt_bewegung(sd, soll, sch, modus, a, b, w, f, spindel, nr, fehl):
    if a[0] is None or a[2] is None:
        if modus != 0:
            fehl("Zeile %d: Fräsbewegung ohne bekannte Höhe" % nr)
        return
    bz = b[2] if b[2] is not None else a[2]
    b = (b[0], b[1], bz)
    if modus == 0:
        quer = abs(b[0] - a[0]) > 1e-9 or abs(b[1] - a[1]) > 1e-9
        # sideways only at a safe height; vertical only up or down to Z_SICHER (pulling up out of the slot is ok)
        if (quer and min(a[2], bz) < Z_SICHER - 1e-6) or (not quer and bz < a[2] and bz < Z_SICHER - 1e-6):
            fehl("Zeile %d: Eilgang im oder dicht über dem Holz" % nr)
        return
    if spindel is None:
        fehl("Zeile %d: Fräsen ohne laufende Spindel" % nr)
    xy = abs(b[0] - a[0]) > 1e-9 or abs(b[1] - a[1]) > 1e-9
    if xy and f != sd["f"]:
        fehl("Zeile %d: Vorschub F%s statt F%d" % (nr, f, sd["f"]))
    if not xy and bz < a[2] - 1e-9 and f != sd["fz"]:
        fehl("Zeile %d: Eintauchen mit F%s statt F%d" % (nr, f, sd["fz"]))
    if bz < sd["z_ende"] - 1e-6:
        fehl("Zeile %d: Z%s tiefer als %s" % (nr, _f(bz), _f(sd["z_ende"])))
    sch["z_min"] = bz if sch["z_min"] is None else min(sch["z_min"], bz)
    pts, r_fehler, laenge = _proben(a, b, modus, w)
    if r_fehler > 0.01:
        fehl("Zeile %d: Bogen mit ungleichem Radius" % nr)
    unten = [q for q in pts if q[2] < -1e-6]
    if not unten:
        return
    if xy:
        offs = {round(_abstand_teil(sd, q[0], q[1]), 2) for q in unten}
        bekannt = [o for o in (sd["o_grob"], sd["o_fein"]) if all(abs(v - o) <= 0.01 for v in offs)]
        if not bekannt:
            fehl("Zeile %d: Fräsbahn nicht im Abstand %.3f / %.3f vom Fertigteil (%.3f … %.3f)"
                 % (nr, sd["o_grob"], sd["o_fein"], min(offs), max(offs)))
        elif abs(a[2] - bz) < 1e-9:
            sch["laenge"][(round(bz, 3), bekannt[0])] += laenge
    r = sd["r"]
    for q in unten:
        if q[0] - r < WINKEL_ABSTAND - 1e-6 or q[1] - r < WINKEL_ABSTAND - 1e-6:
            fehl("Zeile %d: Fräser näher als %g mm am L-Winkel [H05]" % (nr, WINKEL_ABSTAND))
            break
        if q[0] + r > soll["rohling"][0] + 0.01 or q[1] + r > soll["rohling"][1] + 0.01:
            fehl("Zeile %d: Fräser außerhalb des Rohlings" % nr)
            break
    if sd["steg_z"] is not None:
        for q in unten:
            if q[2] >= sd["steg_z"] - 1e-6:
                continue
            for mx, my, (ux, uy), h in soll["stege"]:
                laengs = abs((q[0] - mx) * ux + (q[1] - my) * uy)
                quer = abs(-(q[0] - mx) * uy + (q[1] - my) * ux)
                if laengs < h - 0.01 and quer < 1.0:
                    fehl("Zeile %d: fräst durch den Steg bei X %.1f / Y %.1f" % (nr, mx, my))
                    return


def _schnitt_abschluss(sd, sch, werkzeug, fehl):
    if werkzeug != sd["t"]:
        fehl("Ausfräsen fehlt (kein T%d M6)" % sd["t"])
        return
    if sch["z_min"] is None or abs(sch["z_min"] - sd["z_ende"]) > 1e-6:
        fehl("nicht durch: tiefster Punkt %s statt %s" % (sch["z_min"], _f(sd["z_ende"])))

    def umfang(o):
        R = sd["R"]
        return 2 * (sd["B"] - 2 * R) + 2 * (sd["H"] - 2 * R) + 2 * math.pi * (R + o)
    n_steg = len(stege(sd)) if sd["steg_z"] is not None else 0
    for z in sd["ebenen"]:
        soll_l = umfang(sd["o_grob"]) - (n_steg * (STEG_L + sd["d"]) if sd["steg_z"] is not None and z < sd["steg_z"] - 1e-9 else 0)
        if sch["laenge"][(round(z, 3), sd["o_grob"])] < soll_l - 0.5:
            fehl("Ebene Z%s: Umriss nur %.1f von %.1f mm gefräst" % (_f(z), sch["laenge"][(round(z, 3), sd["o_grob"])], soll_l))
    soll_l = umfang(sd["o_fein"]) - (n_steg * (STEG_L + sd["d"]) if sd["steg_z"] is not None else 0)
    if sch["laenge"][(round(sd["z_ende"], 3), sd["o_fein"])] < soll_l - 0.5:
        fehl("Schlichtgang: nur %.1f von %.1f mm" % (sch["laenge"][(round(sd["z_ende"], 3), sd["o_fein"])], soll_l))


# ------------------------------------------------------------------------------------------ Gegenprobe
def _ersetze_zeile(zeilen, i, neu):
    z = list(zeilen)
    z[i] = neu
    return z


def gegenprobe(text, soll):
    """Build in known errors; the checker must find each one. Returns [(case, found)]."""
    zeilen = text.split("\n")
    brenn = [i for i, z in enumerate(zeilen) if z.startswith("G1 ") and " S" in z]
    faelle = []
    if brenn:
        i = brenn[len(brenn) // 2]
        z = zeilen[i]
        s = float(re.search(r"S([\d.]+)", z).group(1))
        faelle.append(("Leistung eines Brennstücks geändert", _ersetze_zeile(zeilen, i, re.sub(
            r"S[\d.]+", "S%.3f" % (s + 0.011 if s < 0.9 else s - 0.011), z))))
        faelle.append(("Brennstück fehlt", zeilen[:i] + zeilen[i + 1:]))
        xv = float(re.search(r"X(-?[\d.]+)", z).group(1))
        p = soll["elemente"][0]["p"]
        faelle.append(("Brennstück um ein Pixel verschoben", _ersetze_zeile(zeilen, i, re.sub(
            r"X-?[\d.]+", "X%s" % _f(xv + p), z, count=1))))
        faelle.append(("Vorschub eines Brennstücks", _ersetze_zeile(zeilen, i, re.sub(r"F\d+", "F%d" % 2500, z))))
        faelle.append(("G1 mit S0", _ersetze_zeile(zeilen, i, re.sub(r"S[\d.]+", "S0.000", z))))
        faelle.append(("Leistung über 1", _ersetze_zeile(zeilen, i, re.sub(r"S[\d.]+", "S1.200", z))))
        j = brenn[0] - 1
        while j > 0 and not zeilen[j].startswith("G0 X"):
            j -= 1
        faelle.append(("Überlauf vor der ersten Zeile fehlt", zeilen[:j] + zeilen[j + 1:]))
        k = next((q for q in range(brenn[len(brenn) // 3], len(zeilen)) if zeilen[q].startswith("G0") and " S0" in zeilen[q]), None)
        if k is not None:
            faelle.append(("Eilgang mit Laserleistung", _ersetze_zeile(zeilen, k, zeilen[k].replace(" S0", " S0.5"))))
        m = next(q for q, zz in enumerate(zeilen) if zz == "M322")
        faelle.append(("M5 vor M322 fehlt", zeilen[:m - 1] + zeilen[m:]))
    sd = soll.get("schnitt")
    if sd:
        tief = [i for i, z in enumerate(zeilen) if z.startswith("G1") and ("Z%s" % _f(sd["z_ende"])) in z]
        if tief:
            faelle.append(("zu tief", _ersetze_zeile(zeilen, tief[0], zeilen[tief[0]].replace(
                "Z%s" % _f(sd["z_ende"]), "Z%s" % _f(sd["z_ende"] - 0.5)))))
        if sd["steg_z"] is not None:
            hoch = [i for i, z in enumerate(zeilen) if z.startswith("G1 Z%s " % _f(sd["steg_z"]))]
            if hoch:
                i = hoch[-1]
                faelle.append(("Steg weggefräst", _ersetze_zeile(zeilen, i, zeilen[i].replace(
                    "Z%s" % _f(sd["steg_z"]), "Z%s" % _f(sd["z_ende"])))))
        cx = sd["x0"] + sd["B"] / 2
        fl = [i for i, z in enumerate(zeilen) if re.match(r"G1 X[-\d.]+ Y[-\d.]+ F%d$" % sd["f"], z)
              and abs(float(re.search(r"X(-?[\d.]+)", z).group(1)) - cx) > sd["B"] / 2]     # Points of the side edges
        if fl:
            i = fl[len(fl) // 2]
            xv = float(re.search(r"X(-?[\d.]+)", zeilen[i]).group(1))
            yv = float(re.search(r"Y(-?[\d.]+)", zeilen[i]).group(1))
            faelle.append(("Fräsbahn ins Teil", _ersetze_zeile(zeilen, i, "G1 X%s Y%s F%d" % (
                _f(xv + (0.5 if xv < cx else -0.5)), _f(yv), sd["f"]))))
        g2 = [i for i, z in enumerate(zeilen) if z.startswith("G2 ")]
        if g2:
            faelle.append(("Ecke als Gerade abgekürzt", _ersetze_zeile(zeilen, g2[0], re.sub(r" I.*?(F\d+)$", r" \1",
                                                                                         zeilen[g2[0]]).replace("G2", "G1"))))
        sp = next((i for i, z in enumerate(zeilen) if z.startswith("M3 S")), None)
        if sp is not None:
            faelle.append(("Fräsen ohne Spindel", zeilen[:sp] + zeilen[sp + 1:]))
    out = []
    for name, z in faelle:
        r = pruefen("\n".join(z), soll, max_fehler=3)
        out.append((name, not r["ok"]))
    return out


# ------------------------------------------------------------------------------------------ Aufträge
def _ordner(aid):
    if not re.fullmatch(r"[0-9a-f]{8}", str(aid or "")):
        raise KeyError(aid)
    p = AUFTRAEGE / aid
    if not (p / "eingaben.json").exists():
        raise KeyError(aid)
    return p


def liste():
    out = []
    if AUFTRAEGE.is_dir():
        for p in sorted(AUFTRAEGE.iterdir()):
            e = _lies(p / "eingaben.json")
            if not e:
                continue
            erg = _lies(p / "ergebnis.json") or {}
            out.append({"id": p.name, "titel": e.get("titel"), "material": e.get("material"), "geaendert": e.get("geaendert"),
                        "bild": (p / "raster.pgm").exists(), "mappe": erg.get("mappe", ""), "ok": erg.get("ok"),
                        "_t": (p / "eingaben.json").stat().st_mtime})
    out.sort(key=lambda a: a.pop("_t"), reverse=True)
    return out


def neu(vorlage="frei"):
    v = next((x for x in VORLAGEN if x["vorlage"] == vorlage), VORLAGEN[0])
    aid = uuid.uuid4().hex[:8]
    e = json.loads(json.dumps(v))
    e["geaendert"] = _jetzt()
    _schreiben(AUFTRAEGE / aid / "eingaben.json", e)
    return lesen(aid)


def lesen(aid):
    p = _ordner(aid)
    e = _lies(p / "eingaben.json") or {}
    s, probleme = eingaben_pruefen(e)
    kl = kennlinie(s["material"]) if s.get("material") else None
    erg = _lies(p / "ergebnis.json") or {}
    raster = raster_mass(s) if not probleme else None
    vorhanden = None
    if (p / "raster.pgm").exists():
        try:
            kopf = (p / "raster.pgm").read_bytes()[:40]
            m = re.match(rb"P5\s+(\d+)\s+(\d+)", kopf)
            vorhanden = [int(m.group(1)), int(m.group(2))] if m else None
        except OSError:
            vorhanden = None
    bild = next((q.name for q in p.glob("bild.*")), "")
    with _lock:
        lauf = dict(_laeufe.get(aid) or {})
    return {"id": aid, "eingaben": s, "probleme": probleme, "raster": raster, "raster_da": vorhanden,
            "raster_passt": bool(raster and vorhanden == [raster["nx"], raster["ny"]]), "bild": bild,
            "kennlinie": kl, "lage": list(lage(s)) if not probleme else None, "ergebnis": erg,
            "ergebnis_fraesen": _lies(p / "ergebnis_fraesen.json") or {},
            "lauf": {k: lauf.get(k) for k in ("laeuft", "schritt", "log")} if lauf else None,
            "schnitt": _schnitt_kurz(s) if not probleme else None}


def _schnitt_kurz(s):
    sd = schnitt_daten(s)
    if sd is None:
        return None
    return {"fraeser": sd["name"], "dose": sd["dose"], "z_ende": sd["z_ende"], "ebenen": len(sd["ebenen"]),
            "stege": len(stege(sd)), "auto": s.get("fraeser_wahl") == "auto", "grund": s.get("fraeser_grund", ""),
            "id": s["fraeser"], "d": sd["d"]}


def speichern(aid, e):
    p = _ordner(aid)
    alt = _lies(p / "eingaben.json") or {}
    neu_e = dict(alt)
    if "fraeser" in e and "fraeser_wahl" not in e:          # older app: "fraeser" was the choice
        e = dict(e, fraeser_wahl=e["fraeser"])
    for k in ("titel", "material", "dicke", "fertig", "eck_r", "rohling", "rand", "feinheit", "halten", "fraeser_wahl",
              "helligkeit", "ausschnitt", "notiz", "form", "texte", "ausfraesen"):
        if k in e:
            neu_e[k] = e[k]
    s, _ = eingaben_pruefen(neu_e)
    s["geaendert"] = _jetzt()
    _schreiben(p / "eingaben.json", s)
    return lesen(aid)


def bild_speichern(aid, name, daten):
    p = _ordner(aid)
    endung = Path(name or "bild.jpg").suffix.lower()
    if endung not in (".jpg", ".jpeg", ".png", ".webp", ".heic", ".heif", ".gif"):
        raise ValueError("Bildformat %s geht nicht" % endung)
    if len(daten) > 40 * 1024 * 1024:
        raise ValueError("Bild größer als 40 MB")
    for alt in p.glob("bild.*"):
        alt.unlink()
    (p / ("bild" + endung)).write_bytes(daten)
    return lesen(aid)


def bild_pfad(aid):
    p = _ordner(aid)
    q = next(iter(p.glob("bild.*")), None)
    if q is None:
        raise KeyError("kein Bild")
    return q


def raster_speichern(aid, nx, ny, daten):
    p = _ordner(aid)
    s, probleme = eingaben_pruefen(_lies(p / "eingaben.json") or {})
    if probleme:
        raise ValueError("; ".join(probleme))
    m = raster_mass(s)
    if (nx, ny) != (m["nx"], m["ny"]):
        raise ValueError("Raster %d × %d passt nicht zu den Maßen (%d × %d) – Seite neu laden" % (nx, ny, m["nx"], m["ny"]))
    pgm_schreiben(p / "raster.pgm", nx, ny, daten)
    return lesen(aid)


def vorschau_pfad(aid):
    q = _ordner(aid) / "vorschau.png"
    if not q.exists():
        raise KeyError("noch keine Vorschau")
    return q


def loeschen(aid):
    """Delete a job with image, raster and job folders, plus its folders: the laser folder and, if calculated, the folder <name>_nur_ausfraesen. Not while one of them is running."""
    from . import lauf
    p = _ordner(aid)
    mids = [m for m in ((_lies(p / "ergebnis.json") or {}).get("mappe"),
                        (_lies(p / "ergebnis_fraesen.json") or {}).get("mappe")) if m]
    z = lauf.zustand()
    if z.get("mappe") in mids and z.get("status") in ("gestartet", "laeuft", "pause"):
        raise RuntimeError("Die Mappe läuft gerade auf der Fräse")
    for mid in mids:
        try:
            shutil.rmtree(mappen.ordner_fuer(mid))
        except (KeyError, FileNotFoundError):
            pass
    shutil.rmtree(p)
    return {"ok": True}


# ------------------------------------------------------------------------------------------ Rechnen
def _lauf_setzen(aid, **kw):
    with _lock:
        _laeufe.setdefault(aid, {"laeuft": False, "schritt": "", "log": []}).update(kw)


def _log(aid, text):
    with _lock:
        _laeufe.setdefault(aid, {"laeuft": True, "schritt": "", "log": []})["log"].append(
            "%s %s" % (time.strftime("%H:%M:%S"), text))


def rechnen_starten(aid, nur_fraesen=False):
    _ordner(aid)
    with _lock:
        if (_laeufe.get(aid) or {}).get("laeuft"):
            raise RuntimeError("Rechnet schon")
        _laeufe[aid] = {"laeuft": True, "schritt": "Start", "log": []}

    def los():
        try:
            erg = rechnen(aid, melden=lambda t: (_log(aid, t), _lauf_setzen(aid, schritt=t)), nur_fraesen=nur_fraesen)
            _lauf_setzen(aid, laeuft=False, schritt="fertig" if erg.get("ok") else "nicht bereit")
        except Exception as ex:  # noqa: BLE001
            _log(aid, "Fehler: %s" % ex)
            _lauf_setzen(aid, laeuft=False, schritt="Fehler")
            ziel = _ordner(aid) / ("ergebnis_fraesen.json" if nur_fraesen else "ergebnis.json")
            _schreiben(ziel, dict(_lies(ziel) or {}, ok=False, fehler=[str(ex)], zeit=_jetzt()))
    threading.Thread(target=los, daemon=True).start()
    return lesen(aid)


def _job_schreiben(ordner, dateien, einrichten, anleitung, vorgabe):
    """Job folder (like a planning folder): .nc, einrichten.json, EINRICHTEN.md, mappe.json."""
    ordner.mkdir(parents=True, exist_ok=True)
    for alt in ordner.glob("*.nc"):
        if alt.name not in dateien:
            alt.unlink()
    for name, text in dateien.items():
        q = ordner / name
        daten = text.encode("ascii")
        if not q.exists() or q.read_bytes() != daten:
            q.write_bytes(daten)
    _schreiben(ordner / "einrichten.json", einrichten)
    (ordner / "EINRICHTEN.md").write_bytes(anleitung.encode("utf-8"))
    _schreiben(ordner / "mappe.json", vorgabe)


def _pruefen_und_gegenprobe(text, soll, erzeugen, melden):
    melden("Prüfer")
    r = pruefen(text, soll)
    melden("Prüfer: %s (%d Zeilen)" % ("OK" if r["ok"] else "FEHLER %d" % len(r["fehler"]), r["zahlen"]["zeilen"]))
    melden("Gegenprobe")
    gp = gegenprobe(text, soll)
    gefunden = sum(1 for _, ok in gp if ok)
    melden("Gegenprobe %d/%d" % (gefunden, len(gp)))
    melden("3× byte-gleich")
    shas = {hashlib.sha256(text.encode("ascii")).hexdigest()}
    for _ in range(2):
        shas.add(hashlib.sha256(erzeugen().encode("ascii")).hexdigest())
    return r, gp, len(shas) == 1


def _bereit(job, name, titel, material, melden):
    melden("Mappe bauen")
    from . import lauf
    mid = mappe_id(name)
    z = lauf.zustand()
    if z.get("mappe") == mid and z.get("status") in ("gestartet", "laeuft", "pause"):
        raise RuntimeError("Die Mappe läuft gerade auf der Fräse – erst danach neu rechnen")
    b = bereit_mod.bereit(job, {"name": name, "titel": titel, "material": material, "bits": _bits(job)}, cnc=HAND)
    if not b.get("bereit"):
        raise RuntimeError("vibemill bereit: " + "; ".join(b.get("fehlt") or ["?"]))
    return mid, b


def _bits(job):
    v = _lies(job / "mappe.json") or {}
    return v.get("bits") or {}


def rechnen(aid, melden=print, nur_fraesen=False):
    p = _ordner(aid)
    s, probleme = eingaben_pruefen(_lies(p / "eingaben.json") or {})
    if probleme:
        raise ValueError("; ".join(probleme))
    if nur_fraesen:
        return _nur_fraesen(p, s, melden)
    kl = kennlinie(s["material"])                          # ohne eigenen Test: Startwert (STANDARD_KENNLINIE)
    nx, ny, grau = pgm_lesen(p / "raster.pgm")
    m = raster_mass(s)
    if (nx, ny) != (m["nx"], m["ny"]):
        raise ValueError("Das Raster passt nicht mehr zu den Maßen – Bild neu übernehmen")
    melden("Stufen")
    lut, zahlen = stufen_lut(grau, s["helligkeit"])
    st = nur_im_teil(s, grau.translate(lut), nx, ny)
    melden("G-Code")
    text, soll, laser_min = portraet_gcode(s, st, nx, ny, kl)
    r, gp, gleich = _pruefen_und_gegenprobe(text, soll, lambda: portraet_gcode(s, st, nx, ny, kl)[0], melden)
    name = _name(s["titel"])
    datei = "01_lasern_ausfraesen.nc" if s["ausfraesen"] else "01_lasern.nc"    # job name is correct
    erg = {"zeit": _jetzt(), "datei": datei, "bytes": len(text), "zeilen": r["zahlen"]["zeilen"],
           "laser_min": round(laser_min, 1), "stufen": zahlen, "kennlinie": {k: kl.get(k) for k in ("f", "feld_a", "feld_b", "standard", "name", "quelle")},
           "pruefer": {"ok": r["ok"], "fehler": r["fehler"]}, "gegenprobe": [{"fall": a, "gefunden": b} for a, b in gp],
           "byte_gleich": gleich, "anteil_je_stufe": _anteile(st), "ok": False, "mappe": "",
           # after calculating, it is visible which cutter cuts out
           "fraeser": ({"name": soll["schnitt"]["name"], "dose": soll["schnitt"]["dose"], "d": soll["schnitt"]["d"],
                        "auto": s["fraeser_wahl"] == "auto", "grund": s["fraeser_grund"]} if soll["schnitt"] else None),
           "ausfraesen": s["ausfraesen"],
           "form": s["form"], "texte": len(s["texte"])}
    if not r["ok"] or not all(b for _, b in gp) or not gleich:
        erg["fehler"] = (r["fehler"] + ["Gegenprobe nicht gefunden: " + a for a, b in gp if not b]
                         + ([] if gleich else ["nicht byte-gleich"]))
        _schreiben(p / "ergebnis.json", erg)
        melden("NICHT BEREIT")
        return erg
    melden("Vorschau")
    (p / "vorschau.png").write_bytes(vorschau_png(s, st, nx, ny))
    sd = soll["schnitt"]
    job = p / "job"
    einr = {"dateien": {datei: {
        "stock": [s["rohling"][0], s["rohling"][1], s["dicke"]],
        "origin": "Anker 1, Versatz X 0 / Y 0 (Rohlingecke im L-Winkel)",
        "z_probe_versatz": [5.0, 5.0],
        "z_probe": "vibemill tastet 5/5 mm neben dem kleinsten Bahnpunkt ab (auf dem Rohling)",
        "leveling": "aus",
        "winkel": "bleibt dran; kein Fräsweg näher als %g mm, der Laser schwebt über dem Holz" % WINKEL_ABSTAND,
        "danach": ("Werkstück abnehmen" if sd is None else
                   "Platte an den %d Stegen mit dem Cutter herausschneiden, nicht brechen" % len(stege(sd))
                   if sd["steg_z"] is not None else "Platte vorsichtig vom Klebeband lösen (Spachtel)"),
        "ergebnis": "einzeln",
        "quelle": "vibemill Laser von Hand (%s)" % _jetzt()}},
        "checkliste": (["Werkstück mit Doppelklebeband, Ecke im L-Winkel", "Lasermodul + Laserschutzbrille, Staubhaube ab",
                        "Luftreiniger an"] if sd is None else
                       ["MDF-Opferplatte liegt, L-Winkel darauf", "Rohling vollflächig mit Doppelklebeband, Ecke im Winkel",
                        "Lasermodul + Laserschutzbrille, Staubhaube ab", "T1 %s (%s Dose)" % (sd["name"], sd["dose"] or "?"),
                        "Gehörschutz, Sauger"])}
    anl = anleitung_portraet(s, sd, datei, erg)
    _job_schreiben(job, {datei: text}, einr, anl, {"name": name, "titel": s["titel"], "material": _material_text(s),
                                                  "bits": {"1": s["fraeser"]} if sd is not None else {}})
    mid, b = _bereit(job, name, s["titel"], _material_text(s), melden)
    _bilder(mid, datei, p / "vorschau.png", melden)
    erg.update(ok=True, mappe=mid, name=name, fehler=[])
    _schreiben(p / "ergebnis.json", erg)
    melden("BEREIT")
    return erg


def probe_versatz_im_teil(sd):
    """Z probing for cut-out only: not in the half-milled slot and not at the L-angle, but 6 mm inside the part (also at a round corner). Offset from the smallest G1 point (= contour with o_grob)."""
    R = sd["R"] or 0.0
    a = 6.0 if R <= 6.0 else max(6.0, R - (R - 6.0) / math.sqrt(2))
    a = min(a, sd["B"] / 2, sd["H"] / 2)
    return [round(a + sd["o_grob"], 3), round(a + sd["o_grob"], 3)]


def _nur_fraesen(p, s, melden):
    """The laser ran, but the board came loose during cutting out. Separate folder <name>_nur_ausfraesen with only the T1 part from the same inputs (raster empty: nothing burns, the image is not read)."""
    if not s.get("ausfraesen", True):
        raise ValueError("Dieser Auftrag fräst nicht aus")
    m = raster_mass(s)
    nx, ny = m["nx"], m["ny"]
    leer = bytes(nx * ny)
    kl = kennlinie(s["material"])
    melden("G-Code (nur ausfräsen)")
    text, soll, _ = portraet_gcode(s, leer, nx, ny, kl)
    r, gp, gleich = _pruefen_und_gegenprobe(text, soll, lambda: portraet_gcode(s, leer, nx, ny, kl)[0], melden)
    sd = soll["schnitt"]
    name = _name(s["titel"])[:36] + "_nur_ausfraesen"
    datei = "01_ausfraesen.nc"
    erg = {"zeit": _jetzt(), "datei": datei, "bytes": len(text), "zeilen": r["zahlen"]["zeilen"],
           "pruefer": {"ok": r["ok"], "fehler": r["fehler"]}, "gegenprobe": [{"fall": a, "gefunden": b} for a, b in gp],
           "byte_gleich": gleich, "ok": False, "mappe": "",
           "fraeser": {"name": sd["name"], "dose": sd["dose"], "d": sd["d"]}}
    if not r["ok"] or not all(b for _, b in gp) or not gleich:
        erg["fehler"] = (r["fehler"] + ["Gegenprobe nicht gefunden: " + a for a, b in gp if not b]
                         + ([] if gleich else ["nicht byte-gleich"]))
        _schreiben(p / "ergebnis_fraesen.json", erg)
        melden("NICHT BEREIT")
        return erg
    halten = ("Platte an den %d Stegen mit dem Cutter herausschneiden, nicht brechen" % len(stege(sd))
              if sd["steg_z"] is not None else "Platte vorsichtig vom Klebeband lösen (Spachtel)")
    einr = {"dateien": {datei: {
        "stock": [s["rohling"][0], s["rohling"][1], s["dicke"]],
        "origin": "Anker 1, Versatz X 0 / Y 0 (Rohlingecke wieder im L-Winkel, wie beim Lasern)",
        "z_probe_versatz": probe_versatz_im_teil(sd),
        "z_probe": "vibemill tastet 6 mm im Teil ab, nicht im schon gefrästen Schlitz",
        "leveling": "aus",
        "winkel": "bleibt dran; kein Fräsweg näher als %g mm" % WINKEL_ABSTAND,
        "danach": halten, "ergebnis": "einzeln",
        "quelle": "vibemill Laser von Hand, nur ausfräsen (%s)" % _jetzt()}},
        "checkliste": ["Gelaserte Platte vollflächig verklebt, Ecke wieder im L-Winkel",
                       "T1 %s (%s Dose)" % (sd["name"], sd["dose"] or "?"), "Staubhaube dran, Gehörschutz, Sauger"]}
    B, H = s["fertig"]
    anl = "\n".join([
        "# %s – nur ausfräsen" % s["titel"], "",
        "Laser von Hand (vibemill), gerechnet %s. Gelasert ist schon: diese Datei fräst nur das Teil aus." % erg["zeit"],
        "", "## `%s`" % datei, "",
        "- **Platte:** die gelaserte, %s %g mm, Rohling %g × %g, vollflächig verklebt, Ecke wieder genau im L-Winkel "
        "(sonst passt der Schnitt nicht zum Bild)." % (s["material"], s["dicke"], s["rohling"][0], s["rohling"][1]),
        "- **Fertigteil:** %g × %g, Ecken R %g, bei X %g / Y %g. Der Fräser fährt in den schon angefangenen Schlitz; die "
        "ersten Ebenen schneiden Luft." % (B, H, sd["R"], sd["x0"], sd["y0"]),
        "- **Ausfräsen:** T1 %s (%s Dose), %d Ebenen bis Z %s, %g mm in die Opferplatte." % (
            sd["name"], sd["dose"] or "?", len(sd["ebenen"]), _f(sd["z_ende"]), UEBER_OPFER),
        "- %s." % halten, ""])
    job = p / "job_fraesen"
    _job_schreiben(job, {datei: text}, einr, anl, {"name": name, "titel": s["titel"] + " – nur ausfräsen",
                                                  "material": _material_text(s), "bits": {"1": s["fraeser"]}})
    mid, b = _bereit(job, name, s["titel"] + " – nur ausfräsen", _material_text(s), melden)
    _bilder(mid, datei, p / "vorschau.png", melden)
    erg.update(ok=True, mappe=mid, name=name, fehler=[])
    _schreiben(p / "ergebnis_fraesen.json", erg)
    melden("BEREIT")
    return erg


def _material_text(s):
    if not s.get("ausfraesen", True):
        return "%s %g × %g × %g mm (nur lasern)" % (s["material"], s["rohling"][0], s["rohling"][1], s["dicke"])
    return "%s %g mm, Rohling %g × %g mm, auf MDF-Opferplatte" % (s["material"], s["dicke"], s["rohling"][0], s["rohling"][1])


def _anteile(st):
    c = Counter(st)
    n = float(len(st)) or 1.0
    return [round(c.get(k, 0) / n, 4) for k in range(STUFEN + 1)]


def _bilder(mid, datei, vorschau, melden):
    """Setup drawing (like bilder.zeichnungen) and the burn preview as "result" - only in the folder in the app data. No Blender."""
    ziel = mappen.ordner_fuer(mid) / "bilder"
    ziel.mkdir(exist_ok=True)
    if vorschau and Path(vorschau).exists():
        shutil.copyfile(vorschau, ziel / ("ergebnis_%s_oben.png" % Path(datei).stem))
    try:
        from . import bilder
        melden("Aufbau-Zeichnung")
        bilder.zeichnungen(mid)
    except Exception as ex:  # noqa: BLE001 - die Mappe ist auch ohne Zeichnung gut
        melden("Aufbau-Zeichnung fehlt (%s)" % type(ex).__name__)


def _kl_text(kl):
    if not kl.get("standard"):
        return "Kennlinie aus dem eigenen Lasertest"
    return "Startwert %s, kein eigener Test" % (kl.get("name") or "Katzenkopf")


def anleitung_portraet(s, sd, datei, erg):
    B, H = s["fertig"]
    RB, RH = s["rohling"]
    if sd is None:
        return "\n".join([
            "# %s" % s["titel"], "",
            "Laser von Hand (vibemill), gerechnet %s. Nur lasern, kein Fräser." % erg["zeit"],
            "", "## `%s`" % datei, "",
            "- **Werkstück:** %s, **%g × %g × %g mm**, mit Doppelklebeband aufkleben, Ecke im L-Winkel." % (
                s["material"], RB, RH, s["dicke"]),
            "- **Laser:** ca. %d min, F%d, %d Stufen (%s), %g mm vom Rand. Laserschutzbrille, Staubhaube ab." % (
                round(erg["laser_min"]), erg["kennlinie"]["f"], STUFEN,
                _kl_text(erg["kennlinie"]), s["rand"]), ""])
    x0, y0 = sd["x0"], sd["y0"]
    halten = ("**%d Stege** (%g mm lang, %g mm hoch) halten die Platte. Danach mit dem Cutter schneiden, nicht brechen."
              % (len(stege(sd)), STEG_L, STEG_H) if sd["steg_z"] is not None
              else "**Ohne Stege**: das Klebeband hält die Platte. Es muss vollflächig kleben.")
    return "\n".join([
        "# %s" % s["titel"], "",
        "Laser von Hand (vibemill), gerechnet %s. Eine Datei, eine Aufspannung: erst lasern, dann T1 ausfräsen." % erg["zeit"],
        "", "## `%s`" % datei, "",
        "- **Rohling:** %s %g mm, **%g × %g** (%g nach rechts, %g nach hinten), vollflächig mit Doppelklebeband auf der "
        "MDF-Opferplatte, Ecke im L-Winkel." % (s["material"], s["dicke"], RB, RH, RB, RH),
        "- **Fertigteil:** %g × %g, Ecken R %g, liegt bei X %g / Y %g." % (B, H, sd["R"], x0, y0),
        "- **Laser:** ca. %d min, F%d, %d Stufen (%s). Laserschutzbrille, Staubhaube ab."
        % (round(erg["laser_min"]), erg["kennlinie"]["f"], STUFEN,
           _kl_text(erg["kennlinie"])),
        "- **Ausfräsen:** T1 %s (%s Dose), %d Ebenen bis Z %s, %g mm in die Opferplatte." % (
            sd["name"], sd["dose"] or "?", len(sd["ebenen"]), _f(sd["z_ende"]), UEBER_OPFER),
        "- %s" % halten, ""])


# ------------------------------------------------------------------------------------------ Lasertest
def test_rechnen(material, dicke=3.0):
    """Mappe Lasertest_<Material> mit dem Teststreifen (reines Laser)."""
    material = str(material or "").strip()
    if not material:
        raise ValueError("Material fehlt")
    dicke = float(dicke or 3.0)
    text, soll, minuten = teststreifen_gcode(material)
    r, gp, gleich = _pruefen_und_gegenprobe(text, soll, lambda: teststreifen_gcode(material)[0], lambda t: None)
    if not r["ok"] or not all(b for _, b in gp) or not gleich:
        raise RuntimeError("Lasertest nicht bereit: " + "; ".join(r["fehler"] + [a for a, b in gp if not b]))
    name = "Lasertest_" + _name(material)
    job = AUFTRAEGE / ("_test_" + _name(material).lower()) / "job"
    datei = "01_lasertest.nc"
    einr = {"dateien": {datei: {
        "stock": [TEST_ROHLING[0], TEST_ROHLING[1], dicke], "origin": "Anker 1, Versatz X 0 / Y 0 (Streifenecke im L-Winkel)",
        "z_probe_versatz": [5.0, 5.0], "z_probe": "vibemill tastet 5/5 mm neben dem kleinsten Bahnpunkt ab",
        "leveling": "aus", "winkel": "bleibt dran, der Laser schwebt über dem Holz",
        "danach": "Streifen ansehen und in vibemill unter „🔥 Laser von Hand“ die zwei Felder antippen",
        "ergebnis": "einzeln", "quelle": "vibemill Laser von Hand, Lasertest"}},
        "checkliste": ["Streifen %g × %g aus derselben Platte, Ecke im L-Winkel, Klebeband" % TEST_ROHLING,
                       "Lasermodul + Laserschutzbrille, Staubhaube ab"]}
    anl ="\n".join(["# Lasertest %s" % material, "",
                     "Laser von Hand (vibemill): zwei Leitern mit je 16 Feldern, oben F1000 (1 Punkt links), unten "
                     "F2000 (2 Punkte). Zählmarken unter Feld 4, 8, 12, 16.", "", "## `%s`" % datei, "",
                     "- Streifen **%g × %g** aus derselben Platte, mit Doppelklebeband in den L-Winkel." % TEST_ROHLING,
                     "- Laser ca. %d min. Laserschutzbrille, Staubhaube ab." % max(1, round(minuten)),
                     "- Danach in vibemill: erstes sichtbares Feld und dunkelstes gewünschtes Feld antippen.", ""])
    _job_schreiben(job, {datei: text}, einr, anl, {"name": name, "titel": "Lasertest " + material,
                                                   "material": "%s, Streifen %g × %g" % ((material,) + TEST_ROHLING),
                                                   "bits": {}})
    mid, _ = _bereit(job, name, "Lasertest " + material, "%s, Streifen %g × %g" % ((material,) + TEST_ROHLING), lambda t: None)
    try:
        from . import bilder
        bilder.zeichnungen(mid)
    except Exception:  # noqa: BLE001
        pass
    return {"mappe": mid, "datei": datei, "minuten": round(minuten, 1), "gegenprobe": "%d/%d" % (sum(b for _, b in gp), len(gp))}

# -*- coding: utf-8 -*-
"""External jobs: work at the bench between the milling jobs of a folder (for example pouring epoxy).

A file NN_EXTERN_<short>.md sits in the job folder next to the .nc files and is numbered consecutively with them
(03_…nc, 04_EXTERN_epoxid_vorn.md, 05_…nc). At the top is a TOML header between two "+++" lines, below it the
steps in Markdown. The user gets told what to do when, and how much of what to mix:

    +++
    titel = "Epoxid schwarz: Rinnen und Schriftband"
    ort = "Tisch"              # oder "Fräse" (Brett bleibt eingespannt)
    abnehmen = true            # Brett vorher von der Fräse nehmen
    dauer_min = 20             # Arbeitszeit (optional)
    topfzeit_min = 40          # optional
    aushaerten_h = 24          # Pflicht; frühestens weiter = „erledigt“ + so viele Stunden
    mischung = "100:35"        # optional, Harz:Härter
    mischung_nach = "gewicht"  # gewicht (g) | volumen (ml), Pflicht mit mischung

    [[material]]
    name = "Epoxidharz Resin 20 (A)"
    rolle = "harz"             # harz | haerter | pigment | sonst
    menge = 40
    einheit = "g"
    hinweis = "…"              # optional
    +++
    ## Schritte
    1. …
    ![Rinnen füllen](epoxid_rinnen.png)

Optional additionally:
    parallel = true            # does NOT lock the later milling jobs (sanding, masking another part …):
                               # done while the mill keeps running
    [messen]                   # only with ort = "Fräse": probe check towers with the 3D probe (app/messen.py)
    art = "referenz"           # referenz (right after roughing) | nachmessen (after re-mounting)
    tuerme = [[15, 15], [285, 15], [15, 185]]   # ≥ 3 nominal centers X/Y as in the G-code
    turm_d = 8                 # tower Ø; also abstand (7), tiefe (2), kugel (2), toleranz_mm (0.02),
                               # max_drehung_grad (0.5: more = board mounted wrongly; smaller rotations are compensated by vibemill,
                               # app/gedreht.py), max_fehler_mm (no effect, only still allowed)

bereit.py checks the files (lesen → probleme), mappe.py puts them in extern/ and describes them in auftrag.json under
'extern'. The app shows them in place; the user ticks them off, and until "fest ab" vibemill locks the later
milling jobs of the same folder (app/mappen.py).
"""
import hashlib
import math
import re
import tomllib
from pathlib import Path

MUSTER = re.compile(r"^(\d+)_EXTERN_[A-Za-z0-9ÄÖÜäöüß_-]+\.md$", re.I)
ORTE = ("Tisch", "Fräse")
ROLLEN = ("harz", "haerter", "pigment", "sonst")
NACH = {"gewicht": "g", "volumen": "ml"}
TOLERANZ = 0.02                                   # Allowed deviation of the hardener-to-resin ratio from the mixing ratio
BILDER = (".png", ".jpg", ".jpeg")
FELDER = ("titel", "ort", "abnehmen", "dauer_min", "topfzeit_min", "aushaerten_h", "mischung", "mischung_nach",
          "parallel", "messen", "art", "wartet", "guss")
WARTET = ("härtet", "zieht an", "trocknet", "kühlt ab")          # what happens during aushaerten_h, for the clock
GUSS_FELDER = ("farben", "ml", "tief", "dick")          # what is poured, for the 3D view: shades, amount, depth; thick = only a coat
# [messen]: probe check towers with the 3D probe (the board leaves the mill for epoxy
# and returns on dowel pins). Firmware M480.10 (Boss): from the start above the tower center probe Z on top, then X and
# Y from both sides at "tiefe" below the top edge, center → zero point. app/messen.py runs this.
MESSEN_ARTEN = ("referenz", "nachmessen")
MESSEN_FELDER = ("art", "tuerme", "turm_d", "abstand", "tiefe", "kugel", "toleranz_mm", "max_fehler_mm",
                 "max_drehung_grad", "ring_d", "ring_tiefe", "max_kipp_mm", "dach_toleranz_mm")
RING_LUFT = 1.5                  # minimum clearance between ball and ring wall or ring floor (probe check)
MESSEN_STANDARD = {"abstand": 7.0, "tiefe": 2.0, "kugel": 2.0, "toleranz_mm": 0.02, "max_fehler_mm": 0.05,
                   "max_drehung_grad": 0.5, "max_kipp_mm": 0.05, "dach_toleranz_mm": 1.0}
TURM_LUFT = 1.5                  # minimum clearance between ball and tower before the ball lowers
_KOPF = re.compile(r"\A﻿?\+\+\+[ \t]*\r?\n(.*?)^\+\+\+[ \t]*\r?$\n?(.*)\Z", re.S | re.M)
_BILD = re.compile(r"!\[[^\]]*\]\(\s*<?([^)>\s]+)>?(?:\s+\"[^\"]*\")?\s*\)")
_SCHRITT = re.compile(r"^[ \t]*(?:\d+[.)]|[-*+])[ \t]+\S", re.M)


def ist_extern(name):
    return bool(MUSTER.match(Path(str(name)).name))


def nummer(name):
    m = re.match(r"^(\d+)", Path(str(name)).name)
    return int(m.group(1)) if m else None


def reihe(name):
    """Sort key for .nc files and external jobs together: number first, otherwise the name."""
    n = nummer(name)
    return (n if n is not None else 10 ** 6, Path(str(name)).name.lower())


_LUECKE = re.compile(r"^\s*(\d{1,3})\s*(?:[-–]\s*(\d{1,3}))?\s*$")


def luecken(einr):
    """Intentional number gaps from einrichten.json (for example K3/K4 jump from 05 to 09 because 06–08 were manual steps and are dropped). Format: "luecken": {"06-08": "reason", "11": "reason"}; range with - or –, a
    reason is required. → ({nr: reason}, [problems])."""
    roh = (einr or {}).get("luecken") if isinstance(einr, dict) else None
    if roh is None:
        return {}, []
    if not isinstance(roh, dict):
        return {}, ["„luecken“ in einrichten.json muss ein Objekt sein: {\"06-08\": \"Grund\"}"]
    out, probleme = {}, []
    for k, grund in roh.items():
        m = _LUECKE.match(str(k))
        a = int(m.group(1)) if m else None
        b = int(m.group(2)) if m and m.group(2) else a
        if a is None or b < a:
            probleme.append("luecken: „%s“ ist keine Nummer und kein Bereich wie „06-08“" % k)
            continue
        if not str(grund or "").strip():
            probleme.append("luecken: „%s“ ohne Grund. Schreib dazu, warum die Jobs fehlen" % k)
            continue
        for n in range(a, b + 1):
            out[n] = str(grund).strip()
    return out, probleme


def dateien(ordner):
    try:
        return sorted((p for p in Path(ordner).iterdir() if p.is_file() and ist_extern(p.name)), key=lambda p: reihe(p.name))
    except OSError:
        return []


def zerlegen(text):
    """(header as dict, Markdown below, problem or '')."""
    m = _KOPF.match(text)
    if not m:
        return {}, text, "kein Kopf: die Datei muss mit einer Zeile „+++“ beginnen, TOML, wieder „+++“"
    try:
        return tomllib.loads(m.group(1)), m.group(2), ""
    except tomllib.TOMLDecodeError as ex:
        return {}, m.group(2), "Kopf ist kein gültiges TOML (%s)" % ex


def _zahl(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def verhaeltnis(text):
    """'100:35' → (100.0, 35.0), sonst None."""
    m = re.fullmatch(r"\s*(\d+(?:[.,]\d+)?)\s*:\s*(\d+(?:[.,]\d+)?)\s*", str(text or ""))
    if not m:
        return None
    a, b = (float(g.replace(",", ".")) for g in m.groups())
    return (a, b) if a > 0 and b > 0 else None


def kopf_pruefen(k):
    """Probleme im Kopf (leer = gut)."""
    p = []
    if not str(k.get("titel") or "").strip():
        p.append("titel fehlt")
    if k.get("ort") not in ORTE:
        p.append("ort muss „Tisch“ oder „Fräse“ sein, nicht %r" % k.get("ort"))
    if not isinstance(k.get("abnehmen"), bool):
        p.append("abnehmen muss true oder false sein")
    if not _zahl(k.get("aushaerten_h")) or k["aushaerten_h"] < 0:
        p.append("aushaerten_h fehlt (Stunden bis zum nächsten Fräsjob, 0 = keine Wartezeit)")
    for f in ("dauer_min", "topfzeit_min"):
        if f in k and (not _zahl(k[f]) or k[f] < 0):
            p.append("%s muss eine Zahl ≥ 0 sein" % f)
    unbekannt = sorted(set(k) - set(FELDER) - {"material"})
    if unbekannt:
        p.append("unbekannte Angaben im Kopf: %s" % ", ".join(unbekannt))
    if "parallel" in k and not isinstance(k["parallel"], bool):
        p.append("parallel muss true oder false sein")
    if "messen" in k:
        p += messen_pruefen(k)
    if "wartet" in k and k["wartet"] not in WARTET:
        p.append("wartet muss %s sein" % " | ".join(WARTET))
    if "guss" in k:
        g = k["guss"]
        if not isinstance(g, dict) or set(g) - set(GUSS_FELDER):
            p.append("guss: Tabelle mit %s" % ", ".join(GUSS_FELDER))
        elif not isinstance(g.get("farben", []), list) or any(not re.fullmatch(r"#[0-9a-fA-F]{6}", str(f)) for f in g.get("farben", [])):
            p.append("guss.farben: Liste von Farbtönen wie „#111111“")
    mat = k.get("material", [])
    if not isinstance(mat, list):
        p.append("material muss eine Liste sein ([[material]])")
        mat = []
    for i, x in enumerate(mat, 1):
        if not isinstance(x, dict):
            p.append("material %d ist keine Tabelle" % i)
            continue
        wer = str(x.get("name") or "").strip() or "material %d" % i
        if not str(x.get("name") or "").strip():
            p.append("material %d: name fehlt" % i)
        if not _zahl(x.get("menge")) or x["menge"] <= 0:
            p.append("%s: menge muss eine Zahl > 0 sein" % wer)
        if not str(x.get("einheit") or "").strip():
            p.append("%s: einheit fehlt" % wer)
        if x.get("rolle", "sonst") not in ROLLEN:
            p.append("%s: rolle muss %s sein" % (wer, " | ".join(ROLLEN)))
        rest = sorted(set(x) - {"name", "rolle", "menge", "einheit", "hinweis"})
        if rest:
            p.append("%s: unbekannte Angaben %s" % (wer, ", ".join(rest)))
    if "mischung" in k:
        v = verhaeltnis(k["mischung"])
        nach = k.get("mischung_nach")
        if not v:
            p.append("mischung „%s“: erwartet „Harz:Härter“, z. B. „100:35“" % k["mischung"])
        if nach not in NACH:
            p.append("mischung_nach muss „gewicht“ oder „volumen“ sein")
        harz = [x for x in mat if isinstance(x, dict) and x.get("rolle") == "harz" and _zahl(x.get("menge"))]
        haerter = [x for x in mat if isinstance(x, dict) and x.get("rolle") == "haerter" and _zahl(x.get("menge"))]
        if not harz or not haerter:
            p.append("mischung steht da, aber kein material mit rolle „harz“ und eines mit „haerter“")
        elif v and nach in NACH:
            for x in harz + haerter:
                if str(x.get("einheit", "")).strip() != NACH[nach]:
                    p.append("%s: einheit %s passt nicht zu mischung_nach = %s (%s)"
                             % (x.get("name"), x.get("einheit"), nach, NACH[nach]))
            ha, he = sum(x["menge"] for x in harz), sum(x["menge"] for x in haerter)
            soll, ist = v[1] / v[0], he / ha
            if abs(ist / soll - 1) > TOLERANZ:
                p.append("Härter %g zu Harz %g ist %s:%s, laut mischung %s (Abweichung %+.0f %%, erlaubt ±%g %%)"
                         % (he, ha, _g(100), _g(round(100 * ist, 1)), k["mischung"], 100 * (ist / soll - 1), 100 * TOLERANZ))
    elif "mischung_nach" in k:
        p.append("mischung_nach ohne mischung")
    return p


def messen_pruefen(k):
    """Problems of the [messen] table (empty = fine)."""
    m, p = k.get("messen"), []
    if not isinstance(m, dict):
        return ["messen muss eine Tabelle sein ([messen])"]
    if k.get("ort") != "Fräse":
        p.append("messen geht nur mit ort = \"Fräse\"")
    if k.get("abnehmen"):
        p.append("messen mit abnehmen = true geht nicht (gemessen wird das eingespannte Brett)")
    if k.get("parallel"):
        p.append("messen kann nicht parallel sein (es braucht die Fräse)")
    rest = sorted(set(m) - set(MESSEN_FELDER))
    if rest:
        p.append("messen: unbekannte Angaben %s" % ", ".join(rest))
    if m.get("art") not in MESSEN_ARTEN:
        p.append("messen.art muss „referenz“ oder „nachmessen“ sein")
    tuerme = m.get("tuerme")
    if not (isinstance(tuerme, list) and len(tuerme) >= 3 and all(
            isinstance(t, list) and len(t) == 2 and all(_zahl(v) for v in t) for t in tuerme)):
        p.append("messen.tuerme: mindestens 3 Mitten als [[x, y], …] in Werkstück-Koordinaten wie im G-Code")
        tuerme = []
    for f in ("turm_d",) + tuple(MESSEN_STANDARD):
        if (f in m or f == "turm_d") and (not _zahl(m.get(f)) or m[f] <= 0):
            p.append("messen.%s muss eine Zahl > 0 sein" % f)
    w = dict(MESSEN_STANDARD, **{f: m[f] for f in MESSEN_STANDARD if _zahl(m.get(f))})
    if _zahl(m.get("turm_d")) and m["turm_d"] > 0:
        noetig = m["turm_d"] / 2 + w["kugel"] / 2 + TURM_LUFT
        if w["abstand"] < noetig:
            p.append("messen.abstand %g: die Kugel (Ø %g) stünde zu dicht am Turm (Ø %g), mindestens %g"
                     % (w["abstand"], w["kugel"], m["turm_d"], noetig))
        if m["turm_d"] < 2 * (w["kugel"] / 2 + 1.0):
            p.append("messen.turm_d %g: zu dünn, die Kugel muss oben sicher aufsetzen" % m["turm_d"])
    # Ring around the tower (probe check): M480.10 lowers the ball by "tiefe" at ±abstand at RAPID (10 %), which is not a probing move. There must be clearance: not at the ring wall, not on the ring floor.
    for f in ("ring_d", "ring_tiefe"):
        if f in m and (not _zahl(m.get(f)) or m[f] <= 0):
            p.append("messen.%s muss eine Zahl > 0 sein" % f)
    if _zahl(m.get("ring_d")) and m["ring_d"] > 0 and w["abstand"] > m["ring_d"] / 2 - w["kugel"] / 2 - RING_LUFT:
        p.append("messen.abstand %g: die Kugel (Ø %g) käme der Ringwand (Ø %g) zu nah, höchstens %g"
                 % (w["abstand"], w["kugel"], m["ring_d"], m["ring_d"] / 2 - w["kugel"] / 2 - RING_LUFT))
    if _zahl(m.get("ring_tiefe")) and m["ring_tiefe"] > 0 and w["tiefe"] > m["ring_tiefe"] - RING_LUFT:
        p.append("messen.tiefe %g: die Kugel käme dem Ringboden (%g tief) zu nah, höchstens %g"
                 % (w["tiefe"], m["ring_tiefe"], m["ring_tiefe"] - RING_LUFT))
    if w["dach_toleranz_mm"] > 5:
        p.append("messen.dach_toleranz_mm %g: höchstens 5" % w["dach_toleranz_mm"])
    if _zahl(m.get("ring_tiefe")) and m["ring_tiefe"] > 0 and w["dach_toleranz_mm"] > m["ring_tiefe"] - 0.5:
        p.append("messen.dach_toleranz_mm %g: so groß erkennt die Dach-Vorprüfung eine Kugel im Ring (%g tief) nicht mehr, "
                 "höchstens %g" % (w["dach_toleranz_mm"], m["ring_tiefe"], m["ring_tiefe"] - 0.5))
    if w["max_drehung_grad"] > 5:
        p.append("messen.max_drehung_grad %g: höchstens 5" % w["max_drehung_grad"])
    if w["abstand"] > 20:
        p.append("messen.abstand %g: höchstens 20" % w["abstand"])
    if not 1 <= w["tiefe"] <= 5:
        p.append("messen.tiefe %g: 1 bis 5 mm unter der Turmoberkante" % w["tiefe"])
    for i in range(len(tuerme)):
        for j in range(i + 1, len(tuerme)):
            if math.dist(tuerme[i], tuerme[j]) < 20:
                p.append("messen.tuerme %d und %d liegen nur %.1f mm auseinander (mindestens 20)"
                         % (i + 1, j + 1, math.dist(tuerme[i], tuerme[j])))
    if len(tuerme) >= 3:
        # not collinear: the smallest height of the triangle formed by the three farthest towers is >= 20% of the longest side
        a, b, c = tuerme[:3]
        flaeche2 = abs((b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]))
        seite = max(math.dist(a, b), math.dist(b, c), math.dist(a, c))
        if seite and flaeche2 / seite < 0.2 * seite:
            p.append("messen.tuerme 1–3 liegen fast auf einer Linie: so ist die Drehung nicht messbar")
    return p


def _g(x):
    return ("%g" % x).replace(".", ",")


def bilder_in(md):
    return [m.group(1) for m in _BILD.finditer(md or "")]


def lesen(pfad, ordner=None):
    """External job as a dict for auftrag.json: datei, sha256, nr, the header fields, material, bilder, plus 'probleme'
    (empty = good) and 'schritte' (the Markdown below the header)."""
    pfad = Path(pfad)
    ordner = Path(ordner) if ordner else pfad.parent
    roh = pfad.read_bytes()
    text = roh.decode("utf-8", errors="replace")
    k, md, problem = zerlegen(text)
    probleme = [problem] if problem else kopf_pruefen(k)
    if not _SCHRITT.search(md or ""):
        probleme.append("unter dem Kopf steht kein Schritt (nummerierte Liste oder Spiegelstriche)")
    bilder = bilder_in(md)
    for b in bilder:
        if re.match(r"^[a-z]+:", b) or "/" in b or "\\" in b:
            probleme.append("Bild %s: nur Dateinamen direkt aus dem Job-Ordner (keine Unterordner, kein Link)" % b)
        elif Path(b).suffix.lower() not in BILDER:
            probleme.append("Bild %s: nur %s" % (b, ", ".join(BILDER)))
        elif not (ordner / b).is_file():
            probleme.append("Bild %s liegt nicht im Job-Ordner" % b)
    info = {"datei": pfad.name, "sha256": hashlib.sha256(roh).hexdigest(), "nr": nummer(pfad.name)}
    info.update({f: k[f] for f in FELDER if f in k})
    info["material"] = [{f: x[f] for f in ("name", "rolle", "menge", "einheit", "hinweis") if f in x}
                        for x in k.get("material", []) if isinstance(x, dict)] if isinstance(k.get("material"), list) else []
    info["bilder"] = bilder
    info["probleme"] = probleme
    info["schritte"] = md.strip()
    return info


def fuer_auftrag(info):
    """What goes into auftrag.json (without problems and without the text of the steps, which is stored under extern/)."""
    return {k: v for k, v in info.items() if k not in ("probleme", "schritte")}


def schritte_von(pfad):
    """The Markdown below the header (for the app)."""
    try:
        return zerlegen(Path(pfad).read_text(encoding="utf-8", errors="replace"))[1].strip()
    except OSError:
        return ""

"""Underlay on the black bed of the Air.

The black bed is the standard and its position and height never change.

- Standard: the workpiece lies directly on the black bed. The lowest cutter point must not go below the workpiece underside (Z0 = top, the bed is at Z -thickness).
- With a sacrificial plate (MDF plate 1, dimensions in daten/opferplatte.toml), the bed lies workpiece thickness + plate thickness lower; bett_reserve_mm of MDF stays. Cutting into the plate is its purpose and only gives a note.
- What currently lies on the bed is set in the app (More -> Underlay). It is stored in the app data (unterlage.json), not in the repo (the app only reads that). Without an entry the standard applies. On the PC, bereit asks the app (stand_von_app).
- Fixture view: plate in its real position, size and thickness; L-bracket at its measured height.
- The keep-out zones around the tool length sensor belong to the bed: they apply with and without a plate (taster_sperren).
- When milling, never cut more than 0.2 cm into the sacrificial plate, preferably less (MDF_MAX_MM). bereit and the start block above that; the start uses the height map (hoehenkarte.mdf_tiefe), and after probing the run checks again with the real board thickness (lauf._mdf_wache).
  Jobs whose workpiece is the plate itself (facing, dowel holes) never go below its own underside.
  This was once only documented here and not enforced in code, which aborted such a job wrongly. ist_selbst now recognizes such a job by stock and stock_ecke (size of the plate on the bed ±SELBST_MASS_MM, corner ±SELBST_ECKE_MM). For it the black bed is the limit (-thickness + bett_reserve_mm), with no MDF guard and no height map calculation; if it cuts, the height map no longer applies afterwards (hoehenkarte.bearbeitet).
- Catalog: more than one plate. vibeFab keeps the catalog (OP1, OP2 ...: photo, CAD, "to the mill") and sends the piece being placed: POST /api/unterlage {"platte": {id, name, art, dicke_mm, masse_mm, ecke_mm, sperren ...}}. vibemill stores it in the app data (KATALOG) and treats it like the plate from the toml. The toml plate remains; if its name arrives with an id, it is that plate (the id is stored).
  art "schraubstock": metal, so never below the workpiece underside (like the bed); opferplatte and vorrichtung may be cut into up to MDF_MAX_MM. Non-rectangular pieces carry umriss_mm (from the front left corner): the height map then probes only inside, UMRISS_RAND_MM from the edge (hoehenkarte.messpunkte).
  Sacrificial pieces are numbered OP1, OP2 ..., vises SB1 ...
"""
import json
import re
import time
import tomllib

from . import pfade

DATEI = pfade.DATEN / "opferplatte.toml"
STAND = "unterlage.json"
KATALOG = "unterlagen.json"      # App data: {"platten": {id: plate}} from vibeFab
MDF_MAX_MM = 2.0                 # [H16] Maximum depth allowed into the sacrificial plate
SELBST_MASS_MM = 1.0             # Workpiece = the plate on the bed: length, width, thickness close to its dimensions
SELBST_ECKE_MM = 5.0             # ... and the workpiece corner close to its corner (from anchor 1)
UMRISS_RAND_MM = 5.0             # Probe points this far inside the outline
ARTEN = ("opferplatte", "vorrichtung", "schraubstock")
SPERR_ARTEN = ("loch", "senkung", "stift")
# if missing in the catalog entry: as in the toml, otherwise these
VORGABEN = {"raster_mm": 20.0, "rand_mm": 4.0, "rand_stift_mm": 8.0, "winkel_frei_mm": 6.0, "bett_reserve_mm": 1.0}
# around the tool length probe and its screw: the machine's own, also when no file says so
TASTER_ZONEN = [[291.15, 205.10, 40.0, "taster_sperrzone"], [279.94, 195.19, 40.0, "taster_sperrzone"]]
_JETZT = object()


def _roh():
    try:
        return tomllib.loads(DATEI.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def eingetragen():
    """The sacrificial plate that exists (dimensions, holes, keep-outs from daten/opferplatte.toml), whether or not it is on the bed. None: the file names no plate, only what belongs to the machine."""
    p = _roh()
    return p if p and p.get("name") and p.get("dicke_mm") else None


def stand_datei():
    from .app import mappen
    return mappen.APP_DATEN / STAND


def stand():
    """What currently lies on the bed? {"platte": name or None, "id", "t", "seit"}. Without an entry: standard (bed)."""
    try:
        d = json.loads(stand_datei().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    return {"platte": d.get("platte") or None, "id": d.get("id") or None, "t": d.get("t"), "seit": d.get("seit")}


def _json_schreiben(f, d):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(f)


# ------------------------------------------------------------------------------------------ Catalog
def katalog_datei():
    from .app import mappen
    return mappen.APP_DATEN / KATALOG


def katalog():
    """{id: plate} from the app data (sent by the catalog in vibeFab). The toml plate appears here only as a reference."""
    try:
        d = json.loads(katalog_datei().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in (d.get("platten") or {}).items() if isinstance(v, dict)}


def _toml_link():
    """(id, reference) of the toml plate in the catalog, otherwise (None, {})."""
    p = eingetragen() or {}
    for k, v in katalog().items():
        if v.get("toml") and v.get("name") == p.get("name"):
            return k, v
    return None, {}


def _toml_id():
    """The id with which vibeFab last sent the toml plate (otherwise the one from the toml, or None)."""
    k = _toml_link()[0]
    return k or (eingetragen() or {}).get("id")


def _toml_platte(pid=None):
    """The toml plate with its id and, if vibeFab sent one, its outline (for example a cut-out at the back right). Dimensions and keep-outs stay those of the toml."""
    p = eingetragen()
    if not p:
        return None
    k, v = _toml_link()
    q = dict(p, id=pid or p.get("id") or k)
    if v.get("umriss_mm"):
        q["umriss_mm"] = v["umriss_mm"]
    return q


def _umriss(u):
    if not isinstance(u, (list, tuple)) or len(u) < 3:
        raise ValueError("platte.umriss_mm: mindestens drei Punkte [[x, y], …] ab der Ecke vorn links")
    return [_paar(pt, "platte.umriss_mm[%d]" % i, -400, 400) for i, pt in enumerate(u)]


def _zahl(v, was, lo=None, hi=None):
    try:
        x = float(v)
    except (TypeError, ValueError):
        raise ValueError("%s: keine Zahl (%r)" % (was, v))
    if x != x or (lo is not None and x <= lo) or (hi is not None and x > hi):
        raise ValueError("%s: %g liegt nicht in (%s, %s]" % (was, x, lo, hi))
    return x


def _paar(v, was, lo=None, hi=None):
    if not isinstance(v, (list, tuple)) or len(v) != 2:
        raise ValueError("%s: zwei Zahlen [x, y]" % was)
    return [_zahl(v[0], was, lo, hi), _zahl(v[1], was, lo, hi)]


def normal(p, alt=None):
    """Validate and complete a catalog entry: required id, name, dicke_mm, masse_mm, ecke_mm; art (default opferplatte), sperren [[x, y, r, loch|senkung|stift]]; missing grid/edge values as in the toml; plus the sensor keep-out zones of the bed. seit: as sent, otherwise as in the first entry (old), otherwise today. ValueError on wrong values."""
    if not isinstance(p, dict):
        raise ValueError("platte: ein Objekt mit id, name, dicke_mm, masse_mm, ecke_mm")
    pid, name = str(p.get("id") or "").strip(), str(p.get("name") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", pid):
        raise ValueError("platte.id: 1–20 Zeichen aus Buchstaben, Ziffern, _ . - (z. B. OP2)")
    if not name or len(name) > 80:
        raise ValueError("platte.name fehlt (höchstens 80 Zeichen)")
    art = str(p.get("art") or "opferplatte").strip().lower()
    if art not in ARTEN:
        raise ValueError("platte.art: %s" % " | ".join(ARTEN))
    toml = eingetragen() or {}
    q = {"id": pid, "name": name, "art": art, "dicke_mm": _zahl(p.get("dicke_mm"), "platte.dicke_mm", 0, 150),
         "masse_mm": _paar(p.get("masse_mm"), "platte.masse_mm", 0, 400),
         "ecke_mm": _paar(p.get("ecke_mm"), "platte.ecke_mm", -400, 400)}
    for k, v in VORGABEN.items():
        q[k] = _zahl(p[k], "platte." + k, -1e-9, 100) if p.get(k) is not None else float(toml.get(k, v))
    if p.get("winkel_hoehe_mm") is not None:
        q["winkel_hoehe_mm"] = _zahl(p["winkel_hoehe_mm"], "platte.winkel_hoehe_mm", 0, 100)
    if p.get("umriss_mm") is not None:          # non-rectangular: [[x, y], ...] from the front left corner
        q["umriss_mm"] = _umriss(p["umriss_mm"])
    sperren = []
    for i, z in enumerate(p.get("sperren") or []):
        if not isinstance(z, (list, tuple)) or len(z) != 4:
            raise ValueError("platte.sperren[%d]: [x, y, r, art]" % i)
        if str(z[3]) == "taster_sperrzone":
            continue                                # belong to the bed, added below from the toml
        if str(z[3]) not in SPERR_ARTEN:
            raise ValueError("platte.sperren[%d]: art %s" % (i, " | ".join(SPERR_ARTEN)))
        sperren.append([_zahl(z[0], "sperren x"), _zahl(z[1], "sperren y"), _zahl(z[2], "sperren r", 0, 200), str(z[3])])
    q["sperren"] = sperren + taster_sperren()
    seit = str(p.get("seit") or (alt or {}).get("seit") or time.strftime("%Y-%m-%d"))
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", seit):
        raise ValueError("platte.seit: JJJJ-MM-TT")
    q["seit"] = seit
    q["quelle"] = "katalog"
    return q


def annehmen(p):
    """Accept and store a catalog entry. If it carries the name of the toml plate, it is that plate: the toml applies and only the id is stored. -> the plate as aktuell() returns it."""
    if not isinstance(p, dict):
        raise ValueError("platte: ein Objekt mit id, name, dicke_mm, masse_mm, ecke_mm")
    toml = eingetragen() or {}
    pid = str(p.get("id") or "").strip()
    d = {"platten": katalog()}
    if toml.get("name") and str(p.get("name") or "").strip() == toml["name"]:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,20}", pid):
            raise ValueError("platte.id: 1–20 Zeichen aus Buchstaben, Ziffern, _ . - (z. B. OP1)")
        link = {"id": pid, "name": toml["name"], "toml": True}
        if p.get("umriss_mm") is not None:     # only the outline comes from vibeFab, otherwise the toml applies
            link["umriss_mm"] = _umriss(p["umriss_mm"])
        d["platten"] = {k: v for k, v in d["platten"].items() if not (v.get("toml") and k != pid)}
        d["platten"][pid] = link
        _json_schreiben(katalog_datei(), d)
        return _toml_platte(pid)
    q = normal(p, d["platten"].get(pid))
    if any(v.get("toml") for k, v in d["platten"].items() if k == pid):
        raise ValueError("platte.id %s ist schon die %s" % (pid, toml.get("name")))
    d["platten"][pid] = q
    _json_schreiben(katalog_datei(), d)
    return q


def dieselbe(a, b):
    """Same piece? If both have an id: the id, otherwise the name (height map and grooves carry it as "platte")."""
    if not a or not b:
        return False
    if a.get("id") and b.get("id"):
        return a["id"] == b["id"]
    return (a.get("platte") or a.get("name")) == (b.get("platte") or b.get("name"))


def gleich(a, b):
    """Same plate in the same state (seit): for the height map and grooves."""
    return dieselbe(a, b) and a.get("seit") == b.get("seit")


LAGE_FELDER = ("dicke_mm", "ecke_mm", "masse_mm", "umriss_mm")    # if one changes, the piece lies differently


def nur_geplant(vorher, neu):
    """The same piece in the same place, only thinner and with a new "seit": it was flattened and still lies there, nobody removed it. Its calculated height (hoehenkarte.uebernehmen) still applies."""
    try:
        duenner = 0 <= float(vorher["dicke_mm"]) - float(neu["dicke_mm"]) <= 4
    except (KeyError, TypeError, ValueError):
        return False
    return duenner and vorher.get("seit") != neu.get("seit") and all(vorher.get(k) == neu.get(k) for k in LAGE_FELDER if k != "dicke_mm")


def setzen(liegt, wer="nutzer", platte=None):
    """User in the app: sacrificial plate on (liegt=True), directly on the bed (False) or a piece from the catalog (platte: dict). -> new state + previous + changed.
    If the catalog piece on the bed comes back under the same id with a different thickness, position, size or outline, it counts as newly placed: height map invalid, position ends. New holes alone do not; when replanned, vibeFab sends a new seit (then it is a different plate anyway)."""
    anders = False
    if platte is not None:
        vorher = katalog().get(str(platte.get("id") or "").strip()) if isinstance(platte, dict) else None
        q = annehmen(platte)
        name, pid = q["name"], q["id"]
        anders = bool(vorher and not vorher.get("toml") and not q.get("toml") and q.get("quelle") == "katalog"
                      and any(vorher.get(k) != q.get(k) for k in LAGE_FELDER) and not nur_geplant(vorher, q))
    elif liegt:
        p = eingetragen()
        name = (p or {}).get("name")
        if not name:
            raise ValueError("keine Opferplatte in daten/opferplatte.toml eingetragen")
        pid = _toml_id()
    else:
        name = pid = None
    alt = stand()
    if alt["platte"] == name and alt.get("t") and (not alt.get("id") or not pid or alt["id"] == pid) and not anders:
        # same choice again: nothing switched, the height map still applies (a new id is only stored)
        if pid and alt.get("id") != pid:
            try:
                d = json.loads(stand_datei().read_text(encoding="utf-8"))
            except (OSError, ValueError):
                d = {}
            d["id"] = pid
            _json_schreiben(stand_datei(), d)
        return dict(alt, id=pid or alt.get("id"), war=alt["platte"], war_id=alt.get("id"), gewechselt=False)
    d = {"platte": name, "id": pid, "t": time.time(), "seit": time.strftime("%Y-%m-%d"), "wer": wer}
    if anders:
        d["grund"] = "Lage oder Maße geändert"
    _json_schreiben(stand_datei(), d)
    return dict(d, war=alt["platte"], war_id=alt.get("id"), gewechselt=True)


def aktuell(st=None):
    """The plate currently on the bed as a dict (toml or catalog, with id), otherwise None: standard, directly on the bed.
    st: external state (bereit on the PC: stand_von_app, there with "aktuell" = the plate itself), otherwise that of the app."""
    st = stand() if st is None else st
    name, pid = st.get("platte"), st.get("id")
    if not name:
        return None
    p = eingetragen()
    if p and name == p.get("name"):
        return _toml_platte(pid)
    k = katalog()
    q = k.get(pid) if pid else next((v for v in k.values() if v.get("name") == name), None)
    if q is None and isinstance(st.get("aktuell"), dict) and st["aktuell"].get("name") == name:
        q = st["aktuell"]                       # on the PC: the catalog is in the app data of the container
    return q if q and not q.get("toml") else None


def bekannt():
    """All plates vibemill knows: the toml plate and the catalog (without references)."""
    out = []
    p = _toml_platte()
    if p:
        out.append(p)
    out += [v for v in katalog().values() if not v.get("toml")]
    return out


BETT_NAMEN = ("bett", "schwarzes bett")


def verlangt(wert, platten=None):
    """einrichten.json "unterlage" of a file (allows building job folders for the MDF plate even when it is not on the bed) -> None without the field, {"art": "platte", "name", "id", "platte": dict} or {"art": "bett", "name", "platte": None}. Name or id of a known plate (toml or catalog); platten: callable that supplies more (bereit on the PC: the app's catalog). Unknown: ValueError."""
    if wert in (None, ""):
        return None
    w = str(wert).strip()
    if w.casefold() in BETT_NAMEN:
        return {"art": "bett", "name": "schwarzes Bett", "platte": None}
    alle = bekannt()
    for runde in range(2):
        for q in alle:
            if w.casefold() in (str(q.get("name") or "").casefold(), str(q.get("id") or "").casefold()):
                return {"art": "platte", "name": q["name"], "id": q.get("id"), "platte": q}
        if runde or platten is None:
            break
        try:
            alle = [q for q in (platten() or []) if isinstance(q, dict) and q.get("name")]
        except Exception:  # noqa: BLE001 - App nicht erreichbar: dann eben unbekannt
            alle = []
    raise ValueError("unterlage „%s“ ist keine bekannte Platte (bekannt: %s; oder „Bett“)"
                     % (w, ", ".join("%s %s" % (q.get("id") or "", q["name"]) for q in bekannt()) or "keine"))


def stand_von_app(zeit=4.0):
    """For the PC (bereit): ask the app what lies on the bed. None if it does not answer."""
    import urllib.request
    from . import hochladen
    try:
        with urllib.request.urlopen(hochladen.SERVER + "/api/unterlage", timeout=zeit) as antwort:
            return json.loads(antwort.read().decode("utf-8"))
    except Exception:  # noqa: BLE001 - dann gilt der Standard
        return None


def taster_sperren():
    """Keep-out zones around the tool length sensor [x, y, r, art] from anchor 1: they belong to the bed and always apply."""
    return [z for z in (_roh() or {}).get("sperren") or TASTER_ZONEN if z[3] == "taster_sperrzone"] or TASTER_ZONEN


def _z(v):
    return ("%.2f" % v).replace(".", ",")


def ist_selbst(st, ecke, platte=_JETZT):
    """[H16] Is the workpiece the plate on the bed itself (facing, dowel holes, marking)? st: stock [L, W, thickness],
    ecke: workpiece corner from anchor 1 (stock_ecke + zero point offset). Never for vises."""
    platte = aktuell() if platte is _JETZT else platte
    if not platte or platte.get("art") == "schraubstock" or not st or len(st) < 3 or ecke is None:
        return False
    try:
        m, e = platte["masse_mm"], platte["ecke_mm"]
        return (abs(float(st[0]) - float(m[0])) <= SELBST_MASS_MM and abs(float(st[1]) - float(m[1])) <= SELBST_MASS_MM
                and abs(float(st[2]) - float(platte["dicke_mm"])) <= SELBST_MASS_MM
                and abs(float(ecke[0]) - float(e[0])) <= SELBST_ECKE_MM
                and abs(float(ecke[1]) - float(e[1])) <= SELBST_ECKE_MM)
    except (KeyError, TypeError, ValueError, IndexError):
        return False


def tiefe_pruefen(z_min, dicke, platte=_JETZT, selbst=False):
    """z_min: lowest point of the toolpath (Z0 = top), dicke: workpiece thickness. platte: the plate on the bed,
    None or {} = directly on the black bed (standard); if omitted: what the app currently reports. selbst: the workpiece
    is this plate (ist_selbst), lying directly on the bed. -> (probleme, hinweise)."""
    platte = aktuell() if platte is _JETZT else platte
    if z_min is None or not dicke:
        return [], []
    if selbst and platte:
        d = min(float(dicke), float(platte["dicke_mm"]))
        grenze = -d + float(platte.get("bett_reserve_mm", 1.0))
        if z_min < grenze - 1e-9:
            return ["Fräst bis Z %s: das Werkstück ist die %s selbst (%s mm), darunter liegt das schwarze Bett, erlaubt "
                    "höchstens Z %s" % (_z(z_min), platte["name"], _z(d), _z(grenze))], []
        return [], []
    if not platte:
        bett = -float(dicke)
        if z_min < bett - 1e-9:
            return ["Fräst bis Z %s: das Werkstück liegt direkt auf dem schwarzen Bett (Z %s, Werkstück %s), keine "
                    "Opferplatte drauf. Liegt eine: Mehr → 🛏 Unterlage" % (_z(z_min), _z(bett), _z(dicke))], []
        return [], []
    if platte.get("art") == "schraubstock" and z_min < -float(dicke) - 1e-9:       # Metal: never cut into it
        return ["Fräst bis Z %s: unter dem Werkstück (Z %s) liegt der Schraubstock %s" % (
            _z(z_min), _z(-float(dicke)), platte["name"])], []
    bett = -(float(dicke) + float(platte["dicke_mm"]))
    grenze = bett + float(platte.get("bett_reserve_mm", 1.0))
    if z_min < grenze - 1e-9:
        return ["Fräst bis Z %s: das schwarze Bett liegt bei Z %s (Werkstück %s + %s %s), erlaubt höchstens Z %s"
                % (_z(z_min), _z(bett), _z(dicke), platte["name"], _z(platte["dicke_mm"]), _z(grenze))], []
    if z_min < -float(dicke) - 1e-9:
        tief = -float(dicke) - z_min
        if tief > MDF_MAX_MM + 1e-6:
            return ["Fräst %s mm in die %s: höchstens %s mm" % (_z(tief), platte["name"], _z(MDF_MAX_MM))], []
        return [], ["Fräst %s mm in die %s (dafür ist sie da)" % (_z(tief), platte["name"])]
    return [], []


def mdf_text(tiefe, wo):
    """Problem if the path, seen through the height map, goes deeper than MDF_MAX_MM into the plate."""
    return ("Mit der Höhenkarte fräst die Datei bis %s mm in die Opferplatte (bei X %.0f / Y %.0f steht die MDF höher "
            "als an der Antaststelle): höchstens %s mm" % (_z(tiefe), wo[0], wo[1], _z(MDF_MAX_MM)))

# -*- coding: utf-8 -*-
"""Height map of the MDF spoilboard, so that the warp of the board is known at a reasonable resolution and the places to cut can always be found from it, without needlessly damaging the board.

Measuring (only on the user's tap, hold 1 s): no board on the spoilboard. Over the permanent connection, like Makera's own M495 (G0 over the spot, G38.2, read in the mill log):
  0. ALWAYS M493.2 T-1 + M6T0 [M13]: the mill asks for the probe, the user confirms in the app (M490.2), it measures the probe in (never probe without asking whether the right tool is in)
  1. G90, G53 G0 Z<clearance_z>, zero point X/Y = anchor 1 (G10 L2), M494.1 (probe current)
  2. first point: G38.2 from above to just before the Z soft endstop (F300) → rough height
  3. per point: G53 G0 to travel height (highest point + 15 mm: the pins stand about 10 mm high), G0 X/Y,
     G38.2 from there to 4 mm below the expected height (nearest measured point) at F300 - never rapid downward, so the probe only bumps into a forgotten board -, 1 mm up, G38.2 at F100 → machine Z of the
     contact. Without contact (firmware alarm or target reached) or contact > 3 mm above expectation: abort.
  4. G53 G0 Z<clearance_z>, M494.2.
Grid and keep-out zones from daten/opferplatte.toml (no holes, countersinks, pins, probe keep-out zones, L-angle), and no point closer than 3 mm to a groove from earlier jobs (vibemill/furchen.py, daten/opferplatte_furchen.json).
Stored in the app data (hoehenkarte.json) with date; valid for the board currently in place (id or name, plus since). For each board (catalog) the last map is also kept in hoehenkarten.json: if another board is in place, lesen() shows its map.
Used relatively: dz(x, y) = H(x, y) − H(probe point). Between the points: plane through the 6 nearest points (weighted), precomputed onto a 2 mm grid.
"""
import datetime as dt
import json
import math
import re
import threading
import time

from .. import furchen, opferplatte, verfahrweg
from . import carvera, mappen

KARTE = mappen.APP_DATEN / "hoehenkarte.json"
REISE_UEBER = 15.0             # mm above the highest measured point between the points (pins about 10 mm high)
TIEFE = 4.0                    # G38.2 searches at most this far below the expected height
HOEHER_MAX = 3.0               # if the contact is this much higher than expected: something lies on the board (a workpiece?)
F_SUCHEN, F_MESSEN = 300, 100
Z_SOFT_MIN = -121.0            # soft_endstop.z_min (MPos, read from the mill)
GITTER = 2.0
ZEITFAKTOR = 1.0

_lock = threading.RLock()
_lauf = {}
_stopp = threading.Event()
_gitter = {}                   # key → precomputed grid (spoilboard and board check)


class Abbruch(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------ Raster
def _frei(x, y, op):
    for sx, sy, sr, art in op.get("sperren") or []:
        rand = 0.0 if art == "taster_sperrzone" else float(op.get("rand_stift_mm", 8.0)) if art == "stift" \
            else float(op.get("rand_mm", 4.0))
        if math.hypot(x - sx, y - sy) < sr + rand:
            return False
    return not furchen.gesperrt(x, y, op)          # never into a groove left by an earlier job (daten/opferplatte_furchen.json)


def _im_umriss(x, y, op):
    """Non-rectangular spoilboard piece (umriss_mm measured from the front-left corner): x/y lies inside and at least opferplatte.UMRISS_RAND_MM from the edge. Without an outline: True (messpunkte checks the rectangle itself)."""
    u = op.get("umriss_mm")
    if not u:
        return True
    ox, oy = (float(v) for v in op["ecke_mm"])
    pts = [(ox + float(a), oy + float(b)) for a, b in u]
    drin = False
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            drin = not drin
    if not drin:
        return False
    return min(furchen._abstand_segment(x, y, ax, ay, bx, by)
               for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1])) >= opferplatte.UMRISS_RAND_MM - 1e-9


def messpunkte(op=None):
    """Grid over the plate within the travel range, without blocked zones (blocked grid points are shifted by up to 8 mm, otherwise skipped). With an outline only inside it, 5 mm from the edge (_im_umriss)."""
    op = op or opferplatte.aktuell()
    if not op:
        return []
    r = float(op.get("raster_mm", 20.0))
    g = verfahrweg.grenzen()
    (ox, oy), (L, B) = op["ecke_mm"], op["masse_mm"]
    w = float(op.get("winkel_frei_mm", 6.0))
    x0, x1 = max(w, ox + 5, g["X"][0] + 1), min(ox + L - 5, g["X"][1] - 1)
    y0, y1 = max(w, oy + 5, g["Y"][0] + 1), min(oy + B - 5, g["Y"][1] - 1)
    nx, ny = max(1, int(round((x1 - x0) / r))), max(1, int(round((y1 - y0) / r)))
    schritte = [(0, 0)] + [(dx, dy) for d in (4, 8) for dx, dy in ((d, 0), (-d, 0), (0, d), (0, -d), (d, d), (-d, d),
                                                                    (d, -d), (-d, -d))]
    weg = []
    for j in range(ny + 1):
        zeile = []
        for i in range(nx + 1):
            x, y = x0 + (x1 - x0) * i / nx, y0 + (y1 - y0) * j / ny
            for dx, dy in schritte:
                px, py = x + dx, y + dy
                if x0 <= px <= x1 and y0 <= py <= y1 and _frei(px, py, op) and _im_umriss(px, py, op):
                    zeile.append([round(px, 2), round(py, 2)])
                    break
        weg += sorted(zeile, key=lambda p: p[0], reverse=bool(j % 2))        # Schlangenlinie: kurze Wege
    return weg


# ------------------------------------------------------------------------------------------ Karte
def _karten_datei():
    return KARTE.with_name("hoehenkarten.json")      # per plate, next to KARTE (tests relocate both)


def _schluessel(op):
    return "%s|%s" % (op.get("id") or op.get("name"), op.get("seit"))


def lesen():
    """The map of the plate currently in place: the most recently measured one, or, if that belongs to another plate, the latest one of this plate from hoehenkarten.json. With neither: the most recently measured one (shows "other plate")."""
    try:
        k = json.loads(KARTE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        k = None
    try:
        op = opferplatte.aktuell()
    except Exception:  # noqa: BLE001 - die Karte zu lesen darf daran nicht scheitern
        op = None
    if op and not (k and opferplatte.gleich(k, op)):
        try:
            je = json.loads(_karten_datei().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            je = {}
        return je.get(_schluessel(op)) or k
    return k


def _karte_t(k):
    """When the map was measured (s). New maps carry "t"; older ones only "zeit", to the minute: then the end of that minute."""
    t = k.get("t")
    if isinstance(t, (int, float)):
        return float(t)
    try:
        return dt.datetime.strptime(str(k.get("zeit")), "%Y-%m-%d %H:%M").timestamp() + 59
    except ValueError:
        return None


def warum_ungueltig(k, op):
    """"" = the map is valid for the plate in place, otherwise the reason in a few words."""
    if not op:
        return "keine Opferplatte drauf"
    if not k:
        return "keine Karte"
    if not opferplatte.gleich(k, op):             # id (catalog) or name, plus since
        return "andere Platte"
    if len(k.get("punkte") or []) < 6:
        return "zu wenige Punkte"
    # The plate was re-screwed after 5 days, without the thin MDF underneath, yet the old map stayed valid. Switching the underlay after the measurement means the plate has since been positioned differently.
    try:
        seit = float(opferplatte.stand().get("t") or 0)
    except (TypeError, ValueError):
        seit = 0.0
    kt = _karte_t(k)
    if seit and (kt is None or seit > kt):
        return "Platte nach der Messung neu aufgelegt"
    # A job was planned while the earlier map stayed valid. A job on the plate itself (machined)
    b = _bearbeitet().get(_schluessel(op)) or {}
    try:
        bt = float(b.get("t") or 0)
    except (TypeError, ValueError):
        bt = 0.0
    if bt and (kt is None or bt > kt):
        return "Platte nach der Messung gefräst (%s)" % (b.get("datei") or "?")
    return ""


BEARBEITET = mappen.APP_DATEN / "platte_bearbeitet.json"     # {plate key: {t, datei}}


def _bearbeitet():
    try:
        d = json.loads(BEARBEITET.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


# Holes and lines do not change the height of the surface, only planning does (the map should stay valid until the plate is next changed).
FLAECHE_BLEIBT = re.compile(r"loech|loch|stift|markier|linien|laser|gravur", re.I)


def uebernehmen(punkte, vorher, datei=""):
    """After straightening, the surface is known: wherever the cutter was, the milled plane, otherwise the old measurement. punkte: the same positions as in the "vorher" map (time), at its heights; nothing may be higher than before. The absolute remainder (a few hundredths) drops out in the board check, which measures the plate next to the board."""
    op = opferplatte.aktuell()
    if not op:
        raise ValueError("keine Opferplatte drauf")
    try:
        je = json.loads(_karten_datei().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        je = {}
    try:
        eine = json.loads(KARTE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        eine = None
    alt = next((k for k in [eine, *je.values()] if k and k.get("zeit") == vorher and "mitte_abs" in k
                and (k.get("id") or k.get("platte")) == (op.get("id") or op.get("name"))), None)
    if not alt:
        raise ValueError("die Messung von %s gibt es nicht mehr" % vorher)
    b = max(_bearbeitet().values(), key=lambda q: float(q.get("t") or 0), default={})
    if b and float(opferplatte.stand().get("t") or 0) > float(b.get("t") or 0):
        raise ValueError("die Platte wurde nach dem Fräsen neu aufgelegt")
    a = alt["punkte"]
    if len(a) != len(punkte) or any(abs(p[0] - q[0]) > 0.01 or abs(p[1] - q[1]) > 0.01 or not p[2] <= q[2] + 0.002
                                    for p, q in zip(punkte, a)):
        raise ValueError("die gerechneten Höhen passen nicht zur Messung")
    z = sorted(float(p[2]) for p in punkte)
    mitte = z[len(z) // 2]
    karte = {"zeit": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "t": time.time(), "platte": op.get("name"),
             "id": op.get("id"), "seit": op.get("seit"), "werkzeug": 0, "bezug": alt.get("bezug"),
             "gerechnet": datei or True, "mitte_abs": round(float(alt["mitte_abs"]) + mitte, 4),
             "punkte": [[q[0], q[1], round(float(p[2]) - mitte, 4)] for p, q in zip(punkte, a)]}
    mappen._schreiben(KARTE, karte)
    je[_schluessel(op)] = karte
    mappen._schreiben(_karten_datei(), je)
    return karte


def ohne_loecher(gemessen):
    """A point lay 1.23 mm below all its neighbors (the ball sat in an unknown hole). A point more than LOCH_MM lower than the center of its six neighbors is a hole, not a height. Higher ones stay."""
    raus = []
    for i, p in enumerate(gemessen):
        nah = sorted((q for j, q in enumerate(gemessen) if j != i), key=lambda q: (q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2)[:6]
        if len(nah) == 6 and p[2] < sorted(q[2] for q in nah)[2] - LOCH_MM:
            raus.append(i)
    if not raus or len(raus) > max(1, len(gemessen) // 10) or len(gemessen) - len(raus) < 6:
        return list(gemessen)
    return [p for i, p in enumerate(gemessen) if i not in raus]


LOCH_MM = 0.4


def bearbeitet(op, datei):
    """A job whose workpiece is the plate in place has started and cuts it (steuerung.starten): its height map is no longer valid until it is measured again."""
    if not op or FLAECHE_BLEIBT.search(str(datei)):
        return
    d = _bearbeitet()
    d[_schluessel(op)] = {"t": time.time(), "datei": datei}
    mappen._schreiben(BEARBEITET, d)


def gueltig(op=None):
    """The map if it belongs to the plate in place and the plate has not been re-seated since the measurement, otherwise None."""
    op = op or opferplatte.aktuell()
    k = lesen()
    return k if k and not warum_ungueltig(k, op) else None


_tiefen = {}                   # mdf_tiefe je (Datei, Dicke, Versatz, Stelle, Karte): der Startplan fragt oft


def mdf_tiefe_gemerkt(schluessel, info, dicke, versatz, stelle, karte):
    k = (schluessel, round(float(dicke), 3), round(float(versatz[0]), 3), round(float(versatz[1]), 3),
         round(float(stelle[0]), 2), round(float(stelle[1]), 2), karte.get("zeit"), karte.get("t"), len(karte.get("punkte") or []))
    with _lock:
        if k in _tiefen:
            return _tiefen[k]
    r = mdf_tiefe(info, dicke, versatz, stelle, karte)
    with _lock:
        if len(_tiefen) > 50:
            _tiefen.clear()
        _tiefen[k] = r
    return r


def mdf_tiefe(info, dicke, versatz, stelle, karte):
    """How deep the toolpath really goes into the spoilboard, seen through the height map from the probe point (at most 2 mm): tiefe(x, y) = −z − dicke + H(x, y) − H(probe point). The MDF is not flat: where it stands higher than under the probe point, the same cut goes deeper.
    info: bahn.lesen (G1 segments), versatz: file → anchor 1, stelle: probe point from anchor 1, karte: valid map.
    → {"tiefe", "wo" (file coordinates), "a", "h0"} or None. a = largest −z + H − H(probe point): with the real board thickness T the path goes a − T deep into the MDF (check after probing, lauf._mdf_wache)."""
    x, y, z, art = info.get("_x"), info.get("_y"), info.get("_z"), info.get("_art")
    zmin = (info.get("g1_min") or [None] * 3)[2]
    pts = karte.get("punkte") or []
    if not art or zmin is None or len(pts) < 3:
        return None
    H = hoehe_fn(karte)
    xo, yo = float(versatz[0]), float(versatz[1])
    h0 = H(float(stelle[0]), float(stelle[1]))
    rel = [p[2] for p in pts]
    grenze = zmin + (max(rel) - min(rel)) + 0.01       # only what maximizes −z + H can lie deeper than this
    best, wo = None, None
    for i in range(min(len(art), len(x) - 1)):
        if art[i] != 1:
            continue
        za, zb = z[i], z[i + 1]
        if za > grenze and zb > grenze:
            continue
        xa, ya, xb, yb = x[i], y[i], x[i + 1], y[i + 1]
        k = max(1, int(math.ceil(math.hypot(xb - xa, yb - ya))))          # every 1 mm (map on a 2 mm grid)
        for j in range(k + 1):
            t = j / k
            zt = za + (zb - za) * t
            if zt > grenze:
                continue
            px, py = xa + (xb - xa) * t, ya + (yb - ya) * t
            w = -zt + H(px + xo, py + yo)
            if best is None or w > best:
                best, wo = w, (px, py)
    if best is None:
        return None
    a = best - h0
    return {"tiefe": round(a - float(dicke), 3), "wo": [round(wo[0], 1), round(wo[1], 1)], "a": round(a, 4),
            "h0": round(h0, 4)}


def _ebene(pts, x, y, k=6):
    """Height at x/y: weighted plane through the k nearest points (exact when tilted, otherwise smooth)."""
    near = sorted(pts, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)[:k]
    sw = sx = sy = sz = sxx = sxy = syy = sxz = syz = 0.0
    for px, py, pz in near:
        w = 1.0 / ((px - x) ** 2 + (py - y) ** 2 + 25.0)
        dx, dy = px - x, py - y
        sw += w; sx += w * dx; sy += w * dy; sz += w * pz
        sxx += w * dx * dx; sxy += w * dx * dy; syy += w * dy * dy; sxz += w * dx * pz; syz += w * dy * pz
    # Normal equations for z = a + b·dx + c·dy → a is the height at x/y
    m = [[sw, sx, sy], [sx, sxx, sxy], [sy, sxy, syy]]
    v = [sz, sxz, syz]
    det = (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
           + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))
    if abs(det) < 1e-12:
        return sz / sw
    a = (v[0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1]) - m[0][1] * (v[1] * m[2][2] - m[1][2] * v[2])
         + m[0][2] * (v[1] * m[2][1] - m[1][1] * v[2])) / det
    return a


def hoehe_fn(karte):
    """→ H(x, y) in mm (as measured), bilinear on a 2 mm grid from _ebene."""
    pts = [tuple(p) for p in karte["punkte"]]
    schluessel = (karte.get("zeit"), len(pts), pts[0] if pts else None, pts[-1] if pts else None)
    with _lock:
        if schluessel not in _gitter:
            if len(_gitter) > 6:
                _gitter.clear()
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            x0, y0 = min(-20.0, min(xs) - 20), min(-20.0, min(ys) - 20)
            x1, y1 = max(310.0, max(xs) + 20), max(230.0, max(ys) + 20)
            nx, ny = int(math.ceil((x1 - x0) / GITTER)) + 1, int(math.ceil((y1 - y0) / GITTER)) + 1
            werte = [[_ebene(pts, x0 + i * GITTER, y0 + j * GITTER) for i in range(nx)] for j in range(ny)]
            _gitter[schluessel] = dict(x0=x0, y0=y0, nx=nx, ny=ny, werte=werte)
        g = _gitter[schluessel]

    def H(x, y):
        fx = min(max((x - g["x0"]) / GITTER, 0.0), g["nx"] - 1.000001)
        fy = min(max((y - g["y0"]) / GITTER, 0.0), g["ny"] - 1.000001)
        i, j = int(fx), int(fy)
        tx, ty = fx - i, fy - j
        w = g["werte"]
        return ((w[j][i] * (1 - tx) + w[j][i + 1] * tx) * (1 - ty) + (w[j + 1][i] * (1 - tx) + w[j + 1][i + 1] * tx) * ty)
    return H


def abstand_zur_messung(karte, x, y):
    return min(math.hypot(p[0] - x, p[1] - y) for p in karte["punkte"])


# ------------------------------------------------------------------------------------------ Plan / Messen
def zustand():
    with _lock:
        z = dict(_lauf)
    k = lesen()
    op = opferplatte.aktuell()
    if k:
        zs = [p[2] for p in k.get("punkte") or []]
        grund = warum_ungueltig(k, op)
        k = {"zeit": k.get("zeit"), "punkte": k.get("punkte"), "spanne_mm": round(max(zs) - min(zs), 3) if zs else None,
             "platte": k.get("platte"), "id": k.get("id"), "seit": k.get("seit"), "gueltig": not grund,
             "ungueltig": grund}
    return {"lauf": z, "karte": k, "plan": plan(op)}


def laeuft():
    with _lock:
        return bool(_lauf.get("laeuft"))


def plan(op=None):
    """What measuring needs. Empty probleme = ready to start."""
    from . import fahren, lauf, messen
    op = op or opferplatte.aktuell()
    probleme = []
    from . import referenz                  # after an abort or fault: $H first
    ref = referenz.offen(carvera.VERBINDUNG)
    if ref is not None:
        probleme.append(referenz.text(ref))
    if not op:
        probleme.append("Keine Opferplatte drauf (Mehr → 🛏 Unterlage)" if opferplatte.eingetragen()
                        else "Keine Opferplatte eingetragen (daten/opferplatte.toml)")
    v = carvera.VERBINDUNG
    s = (v.status if v is not None else None) or {}
    anker = (v.anker if v else {}) or {}
    if v is None or v.zustand != "verbunden" or not v.frisch(5.0):
        b0 = carvera.belegung()                  # busy (e.g. an upload borrows the connection) is not "disconnected"
        probleme.append(("Die Fräse ist belegt: %s" % b0["wer"]) if b0 else "vibemill ist nicht mit der Fräse verbunden")
    else:
        if s.get("zustand_roh") != "Idle" or s.get("auftrag_laeuft"):
            probleme.append("Die Fräse meldet „%s“: gemessen wird nur bei „Bereit“" % (s.get("zustand") or "?"))
        if anker.get("anchor1_x") is None or anker.get("clearance_z") is None:
            probleme.append("Anker 1 / sichere Höhe noch nicht aus der Fräse gelesen")
    if lauf.zustand().get("status") in ("gestartet", "laeuft", "pause") or messen.laeuft() or fahren._heim["laeuft"]:
        probleme.append("Es läuft gerade ein Job, ein Antasten oder Home")
    if laeuft():
        probleme.append("Die Höhenkarte wird schon gemessen")
    from . import brettcheck
    if brettcheck.laeuft():
        probleme.append("Der Brett-Check eines Starts läuft")
    b = carvera.belegung()                       # Broker: who currently has the mill?
    if b is not None and not any(x.startswith("Die Fräse ist belegt") for x in probleme):
        probleme.append("Die Fräse ist belegt: %s" % b["wer"])
    pk = messpunkte(op) if op else []
    return {"punkte": pk, "probleme": probleme, "dauer_min": round(len(pk) * 6 / 60.0 + 1, 0),
            "furchen": [q.get("datei") for q in furchen.quellen(op)]}


def starten():
    """Only on the user's tip (hold 1 s in the app)."""
    with _lock:
        op = opferplatte.aktuell()
        p = plan(op)
        if p["probleme"]:
            raise RuntimeError("Nicht gestartet: " + "; ".join(p["probleme"]))
        marke = carvera.belegen("hoehenkarte", "Opferplatte vermessen")
        _stopp.clear()
        _lauf.clear()
        _lauf.update(laeuft=True, schritt="startet", i=0, n=len(p["punkte"]), fehler="", beginn=time.time())
    threading.Thread(target=_belegt_laufen, args=(_ablauf, marke, op, p["punkte"]), name="hoehenkarte", daemon=True).start()
    return zustand()


def _belegt_laufen(ziel, marke, *args):
    """Thread target: the routine runs with the broker's claim, afterwards the mill is released."""
    try:
        ziel(*args)
    finally:
        carvera.freigeben(marke)


def stoppen():
    _stopp.set()
    v = carvera.VERBINDUNG
    if v is not None and v.zustand == "verbunden" and laeuft():
        zeichen = getattr(v, "zeichen", None)          # hold immediately (0x18), "abort" only works for files
        if zeichen:
            zeichen(b"\x18")


def _setzen(**k):
    with _lock:
        _lauf.update(k)


def _pruefen(v):
    if _stopp.is_set():
        raise Abbruch("abgebrochen")
    if v is None or v.zustand != "verbunden":
        raise RuntimeError("Verbindung zur Fräse weg")
    s = v.status or {}
    if s.get("zustand_roh") == "Alarm":
        hinweis = " (kein Kontakt? Probe prüfen)" if int(s.get("halt_grund") or 0) == 3 else ""   # 3 = Antasten fehlgeschlagen
        raise RuntimeError("Alarm: %s%s" % (s.get("halt_grund_text") or "?", hinweis))


def _warten(v, zeit, start=None, mindestens=0.4):
    """Until the mill reports "Idle" in two consecutive new status lines. start (status before the command): only after it has moved (not reported "Idle" or Z changed); when probing only the position afterwards counts."""
    frist = time.monotonic() + zeit
    time.sleep(mindestens * ZEITFAKTOR)
    gut, letzte, bewegt = 0, v.stand, start is None
    while time.monotonic() < frist:
        _pruefen(v)
        if v.stand > letzte:
            letzte = v.stand
            s = v.status or {}
            if not bewegt and (s.get("zustand_roh") != "Idle"
                               or abs((s.get("maschine_z") or 0) - (start.get("maschine_z") or 0)) > 0.005):
                bewegt = True
            gut = gut + 1 if (bewegt and s.get("zustand_roh") == "Idle") else 0
            if gut >= 2:
                return s
        time.sleep(0.05 * ZEITFAKTOR)
    raise TimeoutError("Zeit abgelaufen")


def _probe_abwarten(v, zeit=900.0):
    """After M6T0: until the mill has requested the change, the user has confirmed, and it has measured the probe (Ready with tool 0)."""
    frist = time.monotonic() + zeit
    time.sleep(1.0 * ZEITFAKTOR)
    gut, letzte = 0, v.stand
    while time.monotonic() < frist:
        _pruefen(v)
        if v.stand > letzte:
            letzte = v.stand
            s = v.status or {}
            w = s.get("werkzeug")
            gut = gut + 1 if (s.get("zustand_roh") == "Idle" and w is not None and round(w) == 0) else 0
            if gut >= 2:
                return s
        time.sleep(0.05 * ZEITFAKTOR)
    raise TimeoutError("Probe nicht eingesetzt (15 min)")


def _fahren(v, text, zeit=60.0, antasten=False):
    _pruefen(v)
    start = dict(v.status or {}) if antasten else None
    carvera.ruhe_fuer(v, text)                   # Probing move: silence from the firmware is not an abort
    v.befehl(text + "\n")
    return _warten(v, zeit, start)


def tlo(s):
    """Tool length offset (TLO) from the status. vibemill compares heights as machine Z − TLO: this stays the same even if the probe was re-clamped and re-measured (both refer to the tool length sensor)."""
    return float(s.get("werkzeug_laengenkorrektur") or 0.0)


def probe_einsetzen(v, cz, nullpunkt, setzen):
    """G90, safe height, ALWAYS M493.2 T-1 + M6T0 [M13] (the user confirms in the app), X/Y zero, probe current."""
    setzen(schritt="sichere Höhe")
    _fahren(v, "G90")
    _fahren(v, "G53G0Z%.3f" % cz)
    setzen(schritt="probe")                          # App: "Insert probe, then ✓"
    _fahren(v, "M493.2 T-1")
    v.befehl("M6T0\n")
    s = _probe_abwarten(v)
    t3, tl = (getattr(v, "taster_tlo", None) or {}).get(9999), s.get("werkzeug_laengenkorrektur")
    if t3 is not None and tl is not None and abs(float(tl) - t3) < carvera.TASTER_TLO_NAH:
        raise RuntimeError("Eingemessen wurde die Länge des 3D-Tasters (TLO %.2f ≈ %.2f), nicht die der Probe T0. "
                           "Probe einsetzen und neu starten" % (float(tl), t3))
    setzen(schritt="sichere Höhe")
    _fahren(v, "G53G0Z%.3f" % cz)
    _fahren(v, "G10L2P0X%.3fY%.3f" % tuple(nullpunkt))
    _fahren(v, "M494.1")


def antasten(v, punkte, cz, erwartet_fn=None, setzen=None, reise_min=None):
    """Probe the surface at each point (workpiece X/Y). → [[x, y, h]], h = machine Z of the contact − TLO.
    erwartet_fn(x, y, gemessen) → expected h or None (then the nearest measured point, for the first: from above).
    reise_min: travel height (machine Z) at least this high (board check: above the board, not just above the MDF).
    🔴 In the Carvera firmware G38.x moves RELATIVELY (ZProbe::probe_XYZ → delta_move): the distance from the current position is sent, never a target."""
    gemessen, reise = [], reise_min
    for i, (x, y) in enumerate(punkte):
        if setzen:
            setzen(i)
        if reise is not None:
            _fahren(v, "G53G0Z%.3f" % reise)
        s = _fahren(v, "G90G0X%.3fY%.3f" % (x, y))
        t = tlo(s)
        e = erwartet_fn(x, y, gemessen) if erwartet_fn else None
        if e is None and gemessen:
            e = min(gemessen, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)[2]
        erwartet = None if e is None else e + t                  # in Maschinen-Z
        ziel = Z_SOFT_MIN + 3.0 if erwartet is None else erwartet - TIEFE
        weg = ziel - s["maschine_z"]
        if not (-(abs(Z_SOFT_MIN) + 5.0) <= weg <= -0.5) or (erwartet is not None and weg < -(TIEFE + REISE_UEBER + 15.0)):
            raise RuntimeError("Antastweg %.1f mm bei X %.1f / Y %.1f unplausibel – nichts gefahren" % (weg, x, y))
        s = _fahren(v, "G38.2Z%.3fF%d" % (weg, F_SUCHEN), zeit=120.0, antasten=True)
        grob = s["maschine_z"]
        if grob <= ziel + 0.05:
            raise RuntimeError("Kein Kontakt bei X %.1f / Y %.1f: Probe prüfen" % (x, y))
        if erwartet is not None and grob > erwartet + HOEHER_MAX:
            raise RuntimeError("Bei X %.1f / Y %.1f liegt etwas %.1f mm höher als erwartet (Brett, Späne, Klemme?)"
                               % (x, y, grob - erwartet))
        _fahren(v, "G53G0Z%.3f" % (grob + 1.0))
        s = _fahren(v, "G38.2Z-3.000F%d" % F_MESSEN, zeit=30.0, antasten=True)      # 1 mm above, 3 mm travel
        h = s["maschine_z"]
        if h <= grob - 2.0 + 0.05:
            raise RuntimeError("Kein Kontakt beim Nachmessen bei X %.1f / Y %.1f" % (x, y))
        gemessen.append([x, y, round(h - tlo(s), 4)])
        reise = min(max(max(p[2] for p in gemessen) + t + REISE_UEBER, reise_min or -1e9), cz)
        _fahren(v, "G53G0Z%.3f" % reise)
    return gemessen


def _ablauf(op, punkte):
    v = carvera.VERBINDUNG
    try:
        a = v.anker
        cz = float(a["clearance_z"])
        probe_einsetzen(v, cz, (float(a["anchor1_x"]), float(a["anchor1_y"])), _setzen)
        gemessen = antasten(v, punkte, cz, setzen=lambda i: _setzen(schritt="punkt", i=i + 1))
        _setzen(schritt="zurück")
        _fahren(v, "G53G0Z%.3f" % cz)
        _fahren(v, "M494.2")
        gemessen = ohne_loecher(gemessen)
        mitte = sorted(p[2] for p in gemessen)[len(gemessen) // 2]
        karte = {"zeit": dt.datetime.now().strftime("%Y-%m-%d %H:%M"), "t": time.time(), "platte": op.get("name"),
                 "id": op.get("id"), "seit": op.get("seit"),
                 "werkzeug": 0, "bezug": "Maschinen-Z des Kontakts minus Werkzeuglänge (TLO), minus mitte_abs",
                 "mitte_abs": round(mitte, 4), "punkte": [[p[0], p[1], round(p[2] - mitte, 4)] for p in gemessen]}
        mappen._schreiben(KARTE, karte)
        try:                                     # remember per plate (catalog)
            je = mappen._lies_json(_karten_datei()) or {}
            je[_schluessel(op)] = karte
            mappen._schreiben(_karten_datei(), je)
        except OSError:
            pass
        _setzen(laeuft=False, schritt="fertig", punkte=gemessen)
    except Abbruch as ex:
        _setzen(laeuft=False, schritt="abgebrochen", fehler=str(ex))
    except Exception as ex:  # noqa: BLE001 - jeder Fehler hält an, die Fräse bleibt stehen
        _setzen(laeuft=False, schritt="fehler", fehler=str(ex)[:300])
        try:
            if v is not None and carvera.warte_frisch(v, 30.0)                     and (v.status or {}).get("zustand_roh") == "Idle":
                v.befehl("G53G0Z%.3f\n" % float(v.anker["clearance_z"]))
        except Exception:  # noqa: BLE001
            pass

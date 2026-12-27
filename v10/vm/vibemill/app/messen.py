# -*- coding: utf-8 -*-
"""3D probe: probe control towers and correct the zero point of the later jobs.

A board leaves the mill for epoxy and returns on dowel pins, so 3 towers are left on such boards for the 3D probe to touch off and triangulate. vibemill supports the 3D probe.

An external job with ort = "Fräse" and a table [messen] (vibemill/extern.py) says where the towers stand. On the user's tap (hold 1 s) vibemill drives over the persistent connection:
  1. G53 G0 Z<clearance_z> (safe height from the mill's configuration)
  2. ALWAYS M493.2 T-1 + M6T9999 (never probe without asking whether the probe is in): the mill
     asks for the 3D probe, the user inserts it and confirms (M490.2), the mill calibrates it
  3. per tower: zero point X/Y as at start (G10 L2 P0 anchor 1 + offset), G0 over the nominal center (tower 1 from the
     safe height, the others 5 mm above the top of tower 1), then M480.10 X<distance> Y<distance> Z<depth>
     D<ball>. The firmware (v1.0.8, ATCHandler.cpp fill_OutPocket_scripts) probes Z on top (G10 L20
     Z0), then X and Y from both sides each and sets X0/Y0 to the center; it ends above the center. vibemill
     then reads the machine position: that is the actual center.
  4. Zero point X/Y back, Z to the safe height.
The result is evaluated against the reference (the same towers measured right after roughing) or, without a reference, against
the nominal centers: rigid-body fit from all towers (shift + rotation). The residual at the towers shows whether
the measurement is consistent (toleranz_mm). Then shift AND rotation apply to all later .nc of the folder
(steuerung.startplan): re-measuring towers needs a rotation correction, not just a shift. If the rotation at the board edge exceeds gedreht.DREH_AB, every later .nc starts as a rotated copy (about the
centroid of the towers, app/gedreht.py). Only a rotation above max_drehung_grad (0.5°: board mounted wrongly) is rejected. max_fehler_mm no longer blocks. Measuring is always done in the folder's base zero point (anchor 1 +
offset without earlier correction); each tower is approached where the earlier correction expects it: so
a second re-measurement against the reference is fully valid too.

Safety: only on the user's tap, only when "Ready" without a job, anchor and safe height from the mill; any alarm,
connection loss or timeout aborts. Claude starts nothing.
"""
import datetime as dt
import json
import math
import threading
import time

from .. import extern
from . import carvera, gedreht, lauf, mappen

TASTER_T = 9999
Z_UEBER = 7.0                  # Towers 2, 3 …: lower to this height above the previous roof (≥ depth + 5, probe check)
DACH_ABW = 1.0                 # Turm 2, 3 …: Dach vorab angetastet, so weit darf es vom Dach davor abweichen
DACH_GROB = 1.5                # Move coarsely (F300) up to this height above the expected roof, then slowly (F60)
REFERENZ_MAX = 0.5             # Reference: how far an actual center may be from the nominal center (otherwise the nominal is wrong)
KIPP_MAX = 0.05                # Re-measure: how much higher or lower a tower roof may be than the reference compared with the
                               # other roofs (a tilt of 0.1° on a 281 mm board is 0.5 mm depth error)
VERSATZ_MAX = 2.0              # Re-measure: more offset than this means the board was placed wrongly
MESSUNGEN = mappen.APP_DATEN / "messungen.json"

_lock = threading.RLock()
_laeufe = {}                   # (folder, file) → state of the running or last measurement
_stopp = threading.Event()
ZEITFAKTOR = 1.0               # Tests with a simulated mill shorten the minimum wait times


class Abbruch(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------ Rechnen
def einpassen(a, b):
    """Rigid-body transform a → b in the plane (least squares). {"drehung_grad", "dx", "dy" (shift of the centroids),
    "rest_mm" (largest distance after rotating + shifting), "schwerpunkt" (of a), "R" (cos, sin)}."""
    n = len(a)
    cax, cay = sum(p[0] for p in a) / n, sum(p[1] for p in a) / n
    cbx, cby = sum(p[0] for p in b) / n, sum(p[1] for p in b) / n
    sxx = sum((p[0] - cax) * (q[0] - cbx) + (p[1] - cay) * (q[1] - cby) for p, q in zip(a, b))
    sxy = sum((p[0] - cax) * (q[1] - cby) - (p[1] - cay) * (q[0] - cbx) for p, q in zip(a, b))
    th = math.atan2(sxy, sxx)
    c, s = math.cos(th), math.sin(th)
    rest = max(math.hypot(c * (p[0] - cax) - s * (p[1] - cay) + cbx - q[0],
                          s * (p[0] - cax) + c * (p[1] - cay) + cby - q[1]) for p, q in zip(a, b))
    return {"drehung_grad": math.degrees(th), "dx": cbx - cax, "dy": cby - cay, "rest_mm": rest,
            "schwerpunkt": [cax, cay], "R": [c, s]}


def fehler_ueber(fit, ecken):
    """How far a point of the board is off when it is only shifted (not rotated): |(R − I)(p − c)|, maximum."""
    th = math.radians(fit["drehung_grad"])
    k = 2 * abs(math.sin(th / 2))
    cx, cy = fit["schwerpunkt"]
    return max(k * math.hypot(x - cx, y - cy) for x, y in ecken) if ecken else 0.0


def _drehgrenze(m, w, fit, ecken):
    """max_drehung_grad. If a folder only names a generous max_fehler_mm (the limit used earlier, e.g. 2.0 for
    a manual trial), it stays that generous: the rotation that amounts to max_fehler_mm at the board edge, if larger."""
    g = w["max_drehung_grad"]
    if "max_drehung_grad" not in m and "max_fehler_mm" in m and ecken:
        cx, cy = fit["schwerpunkt"]
        r = max(math.hypot(x - cx, y - cy) for x, y in ecken)
        if r > 0:
            g = max(g, math.degrees(2 * math.asin(min(1.0, float(m["max_fehler_mm"]) / (2 * r)))))
    return g


def dach_erwartet(ist, dach, ziel):
    """Expected roof height at the next tower in workpiece Z (Z0 = last measured roof). ist/dach: centers and roof heights
    already measured (machine Z − TLO). One roof: 0. Two or more: along the line through the first and the last
    (projection), so a skewed board is accounted for."""
    if len(dach) < 2 or len(ist) < 2:
        return 0.0
    (x1, y1), (x2, y2) = ist[0], ist[-1]
    lx, ly = x2 - x1, y2 - y1
    q = lx * lx + ly * ly
    if q < 1e-6:
        return 0.0
    t = ((ziel[0] - x1) * lx + (ziel[1] - y1) * ly) / q
    return (dach[0] + (dach[-1] - dach[0]) * t) - dach[-1]


def auswerten(m, ist, basis, stock=None, dach=None):
    """m: [messen] table, ist: measured centers (workpiece), basis: {"art": "referenz"|"soll", "mitten": […]}.
    Returns the result with ok and grund (numbers rounded)."""
    w = dict(extern.MESSEN_STANDARD, **{k: v for k, v in m.items() if k in extern.MESSEN_STANDARD})
    soll = [list(map(float, t)) for t in m["tuerme"]]
    e = {"art": m["art"], "basis": basis["art"], "soll": soll, "ist": [[round(x, 4), round(y, 4)] for x, y in ist],
         "abweichung": [[round(x - b[0], 4), round(y - b[1], 4)] for (x, y), b in zip(ist, basis["mitten"])]}
    fit = einpassen(basis["mitten"], ist)
    ecken = [[0, 0], [stock[0], 0], [0, stock[1]], [stock[0], stock[1]]] if stock else [p for p in soll]
    fehler = fehler_ueber(fit, ecken)
    e.update({"dx": round(fit["dx"], 4), "dy": round(fit["dy"], 4), "drehung_grad": round(fit["drehung_grad"], 4),
              "rest_mm": round(fit["rest_mm"], 4), "fehler_mm": round(fehler, 4), "ok": True, "grund": ""})
    weit = max(math.hypot(*d) for d in e["abweichung"])
    if fit["rest_mm"] > w["toleranz_mm"]:
        e.update(ok=False, grund="Türme passen untereinander nicht zusammen: Rest %.3f mm (erlaubt %.3f). Späne am Turm, "
                 "Taster locker oder ein Turm beschädigt?" % (fit["rest_mm"], w["toleranz_mm"]))
    elif m["art"] == "referenz" and weit > REFERENZ_MAX:
        e.update(ok=False, grund="Referenz: ein Turm liegt %.2f mm neben seiner Soll-Mitte (höchstens %.1f). Stimmen die "
                 "Soll-Mitten in der Datei?" % (weit, REFERENZ_MAX))
    elif m["art"] == "nachmessen" and math.hypot(fit["dx"], fit["dy"]) > VERSATZ_MAX:
        e.update(ok=False, grund="Brett liegt %.2f mm daneben (mehr als %.0f mm): richtig auf die Stifte gesetzt?"
                 % (math.hypot(fit["dx"], fit["dy"]), VERSATZ_MAX))
    elif m["art"] == "nachmessen" and abs(fit["drehung_grad"]) > _drehgrenze(m, w, fit, ecken):
        e.update(ok=False, grund="Brett ist um %.3f° verdreht (höchstens %.2f°): richtig auf die Stifte gesetzt?"
                 % (fit["drehung_grad"], _drehgrenze(m, w, fit, ecken)))
    # Pivot = centroid of the base centers (fitting rotates there); drehen = the later .nc starts rotated
    e["drehpunkt"] = [round(v, 4) for v in fit["schwerpunkt"]]
    e["drehen"] = m["art"] == "nachmessen" and fehler > gedreht.DREH_AB
    # Tilt: roof heights (machine Z − TLO, M480.10 sets Z0 to the roof) relative to the mean, against the reference
    if dach and len(dach) == len(ist):
        e["dach"] = [round(z, 4) for z in dach]
        bd = basis.get("dach")
        if m["art"] == "nachmessen" and bd and len(bd) == len(dach):
            mi, mb = sum(dach) / len(dach), sum(bd) / len(bd)
            kipp = [(z - mi) - (b - mb) for z, b in zip(dach, bd)]
            e["kipp_mm"] = [round(k, 4) for k in kipp]
            i = max(range(len(kipp)), key=lambda k: abs(kipp[k]))
            kmax = float(w.get("max_kipp_mm") or KIPP_MAX)       # [messen] max_kipp_mm (manual trial: more generous)
            if e["ok"] and abs(kipp[i]) > kmax:
                e.update(ok=False, grund="Brett kippt: Turm %d liegt %+.3f mm %s als bei der Referenz (erlaubt ±%.2f). "
                         "Späne unter dem Brett, Klebeband, Stift nicht ganz drin?" % (
                             i + 1, kipp[i], "höher" if kipp[i] > 0 else "tiefer", kmax))
    if m["art"] == "referenz":
        e.update(dx=0.0, dy=0.0)                 # A reference corrects nothing, it only records the position
    return e


# ------------------------------------------------------------------------------------------ Gespeichertes
def _lies():
    try:
        return json.loads(MESSUNGEN.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _merken(name, datei, e):
    with _lock:
        alle = _lies()
        liste = alle.setdefault(name, {}).setdefault(datei, [])
        liste.append(e)
        alle[name][datei] = liste[-5:]
        MESSUNGEN.parent.mkdir(parents=True, exist_ok=True)
        tmp = MESSUNGEN.with_suffix(".tmp")
        tmp.write_text(json.dumps(alle, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(MESSUNGEN)


def letzte(name, datei, alle=None):
    liste = ((alle if alle is not None else _lies()).get(name) or {}).get(datei) or []
    return liste[-1] if liste else None


def korrektur_fuer(ordner, a, datei, alle=None):
    """Offset for a .nc: the most recent successful re-measure before it in the folder. {dx, dy, von, zeit} or None."""
    alle = _lies() if alle is None else alle
    best = None
    for e in a.get("extern") or []:
        m = e.get("messen")
        if not (isinstance(m, dict) and m.get("art") == "nachmessen"):
            continue
        if extern.reihe(e["datei"]) >= extern.reihe(datei):
            continue
        r = letzte(ordner.name, e["datei"], alle)
        if r and r.get("ok") and (best is None or extern.reihe(e["datei"]) > extern.reihe(best["von"])):
            dp = r.get("drehpunkt")
            if dp is None and r.get("ist") and r.get("abweichung"):       # Result from an earlier version
                b = [[i[0] - w[0], i[1] - w[1]] for i, w in zip(r["ist"], r["abweichung"])]
                dp = [sum(p[0] for p in b) / len(b), sum(p[1] for p in b) / len(b)]
            dreh = r.get("drehen")
            if dreh is None:
                dreh = (r.get("fehler_mm") or 0) > gedreht.DREH_AB
            best = {"dx": r["dx"], "dy": r["dy"], "von": e["datei"], "zeit": r.get("zeit", ""),
                    "drehung_grad": r.get("drehung_grad") or 0.0, "basis": r.get("basis"), "drehpunkt": dp,
                    "drehen": bool(dreh), "versatz": r.get("versatz")}
    return best


def anfahren(korr, tuerme, versatz):
    """Where the towers stand after an earlier correction (workpiece coordinates in the base zero point)."""
    if not korr:
        return [list(map(float, t)) for t in tuerme]
    th = math.radians(korr.get("drehung_grad") or 0.0)
    c, s = math.cos(th), math.sin(th)
    cx, cy = gedreht.drehpunkt_fuer(korr, versatz) if korr.get("drehpunkt") else (0.0, 0.0)
    if not korr.get("drehpunkt"):
        c, s = 1.0, 0.0
    return [[cx + c * (x - cx) - s * (y - cy) + korr["dx"], cy + s * (x - cx) + c * (y - cy) + korr["dy"]]
            for x, y in tuerme]


def _referenz(ordner, a, e):
    """Measured reference with the same towers before this re-measure, otherwise None."""
    m = e["messen"]
    for x in sorted(a.get("extern") or [], key=lambda y: extern.reihe(y["datei"]), reverse=True):
        mx = x.get("messen")
        if (isinstance(mx, dict) and mx.get("art") == "referenz" and mx.get("tuerme") == m["tuerme"]
                and extern.reihe(x["datei"]) < extern.reihe(e["datei"])):
            r = letzte(ordner.name, x["datei"])
            if r and r.get("ok"):
                return r
    return None


# ------------------------------------------------------------------------------------------ Plan
def plan(mid, datei):
    """What the measurement needs and would do. Empty probleme = can start."""
    from . import steuerung
    o = mappen.ordner_fuer(mid)
    a = mappen._lies_json(o / "auftrag.json") or {}
    e = next((x for x in a.get("extern") or [] if x.get("datei") == datei), None)
    if e is None or not isinstance(e.get("messen"), dict):
        raise KeyError(datei)
    m = e["messen"]
    w = dict(extern.MESSEN_STANDARD, **{k: v for k, v in m.items() if k in extern.MESSEN_STANDARD})
    probleme = []
    from . import referenz                  # after an abort or fault: send $H first
    ref = referenz.offen(carvera.VERBINDUNG)
    if ref is not None:
        probleme.append(referenz.text(ref))
    # Offset (board corner in the L-angle) as for the preceding .nc, otherwise the following one: the towers are in its coordinates
    mp = mappen.mappe(mid)
    ncs = sorted(mp["dateien"], key=lambda d: extern.reihe(d["datei"]))
    vor = [d for d in ncs if extern.reihe(d["datei"]) < extern.reihe(datei)]
    nach = [d for d in ncs if extern.reihe(d["datei"]) > extern.reihe(datei)]
    bezug = (vor[-1] if vor else nach[0] if nach else None)
    xo, yo = steuerung._versatz((bezug or {}).get("blatt", {}).get("origin")) if bezug else (0.0, 0.0)
    korr = korrektur_fuer(o, a, datei)          # an earlier re-measure: the towers are now approximately there
    ziele = anfahren(korr, m["tuerme"], (xo, yo))
    v = carvera.VERBINDUNG
    anker = (v.anker if v else {}) or {}
    a1x, a1y, cz = anker.get("anchor1_x"), anker.get("anchor1_y"), anker.get("clearance_z")
    if v is None or not v.frisch(5.0):
        b0 = carvera.belegung()                  # busy (e.g. an upload borrows the connection) is not "disconnected"
        probleme.append(("Die Fräse ist belegt: %s" % b0["wer"]) if b0 else "vibemill ist nicht mit der Fräse verbunden")
    else:
        s = v.status or {}
        if s.get("zustand_roh") != "Idle" or s.get("auftrag_laeuft"):
            probleme.append("Die Fräse meldet „%s“: gemessen wird nur bei „Bereit“" % (s.get("zustand") or "?"))
    if probleme:
        pass                                  # not connected: then it cannot supply anchor and height either
    elif a1x is None or a1y is None:
        probleme.append("Anker 1 noch nicht aus der Fräse gelesen")
    elif cz is None:
        probleme.append("Sichere Höhe (clearance_z) noch nicht aus der Fräse gelesen")
    st = mp.get("stock")
    if st:
        for i, (x, y) in enumerate(m["tuerme"], 1):
            if not (0 < x < st[0] and 0 < y < st[1]):
                probleme.append("Turm %d (X %g / Y %g) liegt nicht auf dem Brett (%g × %g)" % (i, x, y, st[0], st[1]))
    l = lauf.zustand()
    if l.get("status") in ("gestartet", "laeuft", "pause"):
        probleme.append("Es läuft gerade ein Job (%s)" % l.get("datei"))
    from . import fahren
    if fahren._heim["laeuft"]:
        probleme.append("Die Referenzfahrt (Home) läuft")
    b = carvera.belegung()                       # Broker: who currently has the mill?
    if b is not None and not any(x.startswith("Die Fräse ist belegt") for x in probleme):
        probleme.append("Die Fräse ist belegt: %s" % b["wer"])
    from . import brettcheck, hoehenkarte
    if hoehenkarte.laeuft() or brettcheck.laeuft():
        probleme.append("Die Höhenkarte oder ein Brett-Check läuft gerade")
    basis = None
    if m["art"] == "nachmessen":
        r = _referenz(o, a, e)
        basis = {"art": "referenz", "mitten": r["ist"], "zeit": r.get("zeit")} if r else None
    ursprung = [a1x + xo, a1y + yo] if a1x is not None and a1y is not None else None
    befehle = []
    if ursprung and cz is not None:
        befehle.append("G90")
        befehle.append("G53G0Z%.3f" % cz)
        befehle += ["M493.2 T-1", "M6T%d" % TASTER_T]
        for i, (x, y) in enumerate(ziele):
            befehle.append("G10L2P0X%.3fY%.3f" % tuple(ursprung))
            befehle.append("G53G0Z%.3f" % cz)
            befehle.append("G90G0X%.3fY%.3f" % (x, y))
            if i:
                tol = float(w.get("dach_toleranz_mm") or DACH_ABW)
                befehle += ["G90G1Z… %g über das erwartete Dach F600" % Z_UEBER,
                            "G38.3Z… bis %g über das erwartete Dach F300" % DACH_GROB,
                            "G38.2Z%.3fF60" % -(DACH_GROB + tol + 0.5), "G91G1Z5F600", "G90"]
            befehle.append("M480.10 X%g Y%g Z%g D%g" % (w["abstand"], w["abstand"], w["tiefe"], w["kugel"]))
        befehle += ["G10L2P0X%.3fY%.3f" % tuple(ursprung), "G53G0Z%.3f" % cz]
    return {"mappe": mid, "datei": datei, "art": m["art"], "tuerme": m["tuerme"], "anfahren": ziele, "werte": w,
            "versatz": [xo, yo],
            "korrektur_davor": korr, "ursprung": ursprung, "sichere_hoehe": cz, "basis": basis["art"] if basis else "soll",
            "befehle": befehle, "probleme": probleme, "stock": st, "taster_drin": bool(
                v and (v.status or {}).get("werkzeug") == TASTER_T)}


# ------------------------------------------------------------------------------------------ Ablauf
def zustand(mid, datei):
    with _lock:
        z = dict(_laeufe.get((mid, datei)) or {})
    try:
        o = mappen.ordner_fuer(mid)
        z["letzte"] = letzte(o.name, datei)
    except KeyError:
        z["letzte"] = None
    return z


def laeuft():
    with _lock:
        return any(z.get("laeuft") for z in _laeufe.values())


def starten(mid, datei):
    """Only on the user's explicit request (hold 1 s in the app)."""
    with _lock:
        if laeuft():
            raise RuntimeError("Es läuft schon eine Messung")
        p = plan(mid, datei)
        if p["probleme"]:
            raise RuntimeError("Nicht gestartet: " + "; ".join(p["probleme"]))
        _stopp.clear()
        # Measuring again clears the old "done": until a new result is valid, later jobs stay locked
        # (otherwise they would start without correction after a failed repeat)
        try:
            mappen.extern_setzen(mid, datei, "zurueck")
        except KeyError:
            pass
        marke = carvera.belegen("messen", "Türme antasten %s" % datei)        # Broker: nobody else is at the mill
        p["marke"] = marke
        _laeufe[(mid, datei)] = {"laeuft": True, "schritt": "startet", "turm": 0, "von": len(p["tuerme"]),
                                 "ist": [], "fehler": "", "beginn": time.time()}
    threading.Thread(target=_belegt_laufen, args=(_ablauf, marke, mid, datei, p), name="messen", daemon=True).start()
    return zustand(mid, datei)


def _belegt_laufen(ziel, marke, *args):
    """Thread target: the routine runs holding the broker's claim, then the mill is released."""
    try:
        ziel(*args)
    finally:
        carvera.freigeben(marke)


def stoppen():
    _stopp.set()
    v = carvera.VERBINDUNG
    if v is not None and v.zustand == "verbunden" and laeuft():
        # 🔴 Immediate hold (0x18): "abort" only works on a running file, and the firmware reads text commands only
        # after M480/G38 (probe check). Afterwards the mill is in alarm: 🔓 Unlock.
        zeichen = getattr(v, "zeichen", None)
        if zeichen:
            zeichen(b"\x18")


def _setzen(mid, datei, **k):
    with _lock:
        _laeufe[(mid, datei)].update(k)


def _status_neu(v, seit):
    """Waits for a status line that arrived after `seit`."""
    frist = time.monotonic() + 6.0
    while v.stand <= seit:
        if getattr(v, "in_ruhe", None) and v.in_ruhe():          # Firmware tastet gerade: schweigt erlaubt
            frist = time.monotonic() + 6.0
        if time.monotonic() > frist:
            b = carvera.belegung()
            if getattr(v, "_geliehen", None) is not None and v._geliehen.is_set():
                raise RuntimeError("Kein Status: die Verbindung ist geliehen (%s)" % ((b or {}).get("wer") or "Hochladen?"))
            raise RuntimeError("Die Fräse antwortet nicht mehr (6 s kein Status)")
        _pruefen(v)
        time.sleep(0.1)
    return v.status or {}


def _pruefen(v):
    if _stopp.is_set():
        raise Abbruch("abgebrochen")
    if v is None or v.zustand != "verbunden":
        raise RuntimeError("Verbindung zur Fräse weg")
    s = v.status or {}
    if s.get("zustand_roh") == "Alarm":
        raise RuntimeError("Alarm: %s" % (s.get("halt_grund_text") or "?"))


def _senden(v, text):
    if _stopp.is_set():                         # after a stop nothing is sent any more (probe check)
        raise Abbruch("abgebrochen")
    seit = time.time()
    carvera.ruhe_fuer(v, text)                  # Probing move: silence from the firmware is not an abort
    v.befehl(text + "\n")
    return seit


def _warten(v, seit, fertig, zeit, mindestens=0.6):
    """Bis fertig(status) in zwei Statuszeilen nacheinander gilt (nach `mindestens` s), sonst Zeitablauf."""
    frist = time.monotonic() + zeit
    time.sleep(mindestens * ZEITFAKTOR)
    gut, letzte = 0, seit
    while time.monotonic() < frist:
        s = _status_neu(v, letzte)
        letzte = v.stand
        gut = gut + 1 if fertig(s) else 0
        if gut >= 2:
            return s
    raise TimeoutError("Zeit abgelaufen")


def _null(w):
    return w is not None and abs(w) < 0.005


def _bereit(s):
    return s.get("zustand_roh") == "Idle"


def _fahren(v, text, zeit=60.0):
    return _warten(v, _senden(v, text), _bereit, zeit)


def _ablauf(mid, datei, p):
    v = carvera.VERBINDUNG
    ist, dach = [], []
    try:
        _setzen(mid, datei, schritt="sichere Höhe")
        _fahren(v, "G90")
        _fahren(v, "G53G0Z%.3f" % p["sichere_hoehe"])
        # always ask, even if it has remembered the probe [M13]
        _setzen(mid, datei, schritt="taster")                  # App: "Insert 3D probe, then ✓"
        _fahren(v, "M493.2 T-1")
        seit = _senden(v, "M6T%d" % TASTER_T)
        s = _warten(v, seit, lambda s: _bereit(s) and s.get("werkzeug") == TASTER_T, 900.0, mindestens=2.0)
        # Wrong probe (probe check, item 2): the length of the T0 sample was calibrated, not of the 3D probe
        # → M480.10 would drive the stylus sideways into the tower
        t0, tl = (getattr(v, "taster_tlo", None) or {}).get(0), s.get("werkzeug_laengenkorrektur")
        if t0 is not None and tl is not None and abs(float(tl) - t0) < carvera.TASTER_TLO_NAH:
            raise RuntimeError("Eingemessen wurde die Länge der Probe T0 (TLO %.2f ≈ %.2f), nicht die des 3D-Tasters. "
                               "3D-Taster einsetzen und neu messen" % (float(tl), t0))
        _fahren(v, "G53G0Z%.3f" % p["sichere_hoehe"])
        w, ux, uy = p["werte"], p["ursprung"][0], p["ursprung"][1]
        for i, (x, y) in enumerate(p.get("anfahren") or p["tuerme"]):
            _setzen(mid, datei, schritt="turm", turm=i + 1)
            _fahren(v, "G10L2P0X%.3fY%.3f" % (ux, uy))
            # Probe check: M480.10 ends at its start height – never across the board below the safe height
            _fahren(v, "G53G0Z%.3f" % p["sichere_hoehe"])
            _fahren(v, "G90G0X%.3fY%.3f" % (x, y))
            if i:
                # Expected roof (workpiece Z, Z0 = previous roof): from the roofs already measured along their line
                # (the trial leftover piece is 1.2 mm skewed – "around 0" gave a false alarm)
                erw = dach_erwartet(ist, dach, (x, y))
                tol = float(w.get("dach_toleranz_mm") or DACH_ABW)
                # up to Z_UEBER above the expected roof as a G38.3 probing move (stops on contact without alarm, relative), then
                # probe the roof slowly: if it is off by more than tol, the ball landed next to the tower → no M480.10
                # direct G38 moves make the firmware go silent – hold briefly. Coarse at F300 up to
                # 1.5 mm above the expected roof (G38.3 stops on contact), then only the last mm slowly (G38.2 F60)
                s = dict(v.status or {})
                weg = (erw + DACH_GROB) - (s.get("werkstueck_z") or 0.0)
                if weg < -0.05:
                    s = _fahren(v, "G38.3Z%.3fF300" % weg, zeit=90.0)
                wz = s.get("werkstueck_z") or 0.0
                if wz > erw + DACH_GROB + 0.05:           # already in contact: roof higher than expected
                    if wz - erw > tol:
                        raise RuntimeError("Turm %d: Kontakt schon bei Z %+.2f (erwartet Dach um %+.2f, ±%.1f) – etwas "
                                           "Hohes im Weg? Nichts weiter angetastet" % (i + 1, wz, erw, tol))
                    _fahren(v, "G91G0Z1")                 # 1 mm hoch, dann langsam nachmessen
                    _fahren(v, "G90")
                    wz += 1.0
                s = _fahren(v, "G38.2Z%.3fF60" % -((wz - erw) + tol + 0.5), zeit=60.0)
                if abs((s.get("werkstueck_z") or 0.0) - erw) > tol:
                    raise RuntimeError("Turm %d: Dach bei Z %+.2f statt um %+.2f (±%.1f; Kugel neben dem Turm, Turm fehlt?)"
                                       " – nichts weiter angetastet" % (i + 1, s.get("werkstueck_z") or 0.0, erw, tol))
                _fahren(v, "G91G1Z5F600")                 # 5 mm above the roof: M480.10 starts there
                _fahren(v, "G90")
            start = dict(v.status or {})
            seit = _senden(v, "M480.10 X%g Y%g Z%g D%g" % (w["abstand"], w["abstand"], w["tiefe"], w["kugel"]))
            bewegt = {"ja": False}

            def fertig(s, start=start, bewegt=bewegt):
                if s.get("zustand_roh") != "Idle" or abs((s.get("maschine_z") or 0) - (start.get("maschine_z") or 0)) > 0.05:
                    bewegt["ja"] = True
                return bewegt["ja"] and _bereit(s) and _null(s.get("werkstueck_x")) and _null(s.get("werkstueck_y"))
            s = _warten(v, seit, fertig, 420.0 if i == 0 else 180.0, mindestens=1.5)
            ist.append([s["maschine_x"] - ux, s["maschine_y"] - uy])
            if s.get("werkstueck_z") is not None and s.get("maschine_z") is not None:
                dach.append(s["maschine_z"] - s["werkstueck_z"] - float(s.get("werkzeug_laengenkorrektur") or 0.0))
            _setzen(mid, datei, ist=list(ist))
        _setzen(mid, datei, schritt="zurück")
        _fahren(v, "G10L2P0X%.3fY%.3f" % (ux, uy))
        _fahren(v, "G53G0Z%.3f" % p["sichere_hoehe"])
        _abschliessen(mid, datei, p, ist, dach)
    except Abbruch as ex:
        _setzen(mid, datei, laeuft=False, schritt="abgebrochen", fehler=str(ex))
    except Exception as ex:  # noqa: BLE001 - jeder Fehler hält die Messung an, die Fräse bleibt stehen
        _setzen(mid, datei, laeuft=False, schritt="fehler", fehler=str(ex)[:300])
        try:
            # Retract only when no borrow is running and the status is fresh (otherwise in the middle of an upload)
            if v is not None and carvera.warte_frisch(v, 30.0)                     and (v.status or {}).get("zustand_roh") == "Idle":
                # first straight up to the safe height: the ball may still be on the roof
                v.befehl("G53G0Z%.3f\n" % p["sichere_hoehe"])
            if v is not None and v.zustand == "verbunden" and p.get("ursprung"):
                v.befehl("G10L2P0X%.3fY%.3f\n" % tuple(p["ursprung"]))      # Do not leave the zero point on a tower
        except Exception:  # noqa: BLE001
            pass


def _abschliessen(mid, datei, p, ist, dach=None):
    o = mappen.ordner_fuer(mid)
    a = mappen._lies_json(o / "auftrag.json") or {}
    e = next(x for x in a.get("extern") or [] if x.get("datei") == datei)
    m = e["messen"]
    if m["art"] == "nachmessen":
        r = _referenz(o, a, e)
        basis = ({"art": "referenz", "mitten": r["ist"], "dach": r.get("dach")} if r
                 else {"art": "soll", "mitten": m["tuerme"]})
    else:
        basis = {"art": "soll", "mitten": m["tuerme"]}
    erg = auswerten(m, ist, basis, p.get("stock"), dach)
    erg.update(zeit=dt.datetime.now().strftime("%Y-%m-%d %H:%M"), ursprung=p["ursprung"], versatz=p["versatz"])
    if basis["art"] == "soll" and m["art"] == "nachmessen":
        erg["hinweis"] = "ohne Referenz gegen die Soll-Mitten gemessen: der Rundlauf des Tasters steckt in der Korrektur"
    _merken(o.name, datei, erg)
    if erg["ok"]:
        mappen.extern_setzen(mid, datei, "erledigt")
    _setzen(mid, datei, laeuft=False, schritt="fertig" if erg["ok"] else "nicht_ok", ergebnis=erg)
    if erg["ok"] and erg.get("drehen"):
        try:                                   # put rotated copies of the later .nc on the card right away (background)
            gedreht.hochladen_starten(mid)
        except Exception:  # noqa: BLE001 - beim Start wird es nochmal versucht
            pass

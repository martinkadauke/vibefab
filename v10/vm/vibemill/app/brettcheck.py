# -*- coding: utf-8 -*-
"""Board check as part of the start. It should run before every such job: measure the board height once beforehand, then the job can go, because boards bulge to different heights when clamped. So it must be part of the job.

For files with z_bezug = {"art": "opferplatte", "brett_dicke", "ueberstand"} in einrichten.json. After "Start halten"
it runs in the background:
  1. Insert the probe: ALWAYS M493.2 T-1 + M6T0 [M13], the user confirms in the app, the mill measures it in.
  2. Probe the board top in a grid (≥ 8 mm from the edge, about every 60 mm), plus up to 2 free MDF points beside the
     board as a cross-check against the height map (> 0.15 mm off: halt). Heights = machine Z − TLO (app/hoehenkarte.py).
  3. Gap = top − brett_dicke − MDF: > 0.8 mm → halt "press down at X/Y"; < −0.5 → halt (board thinner or
     map wrong). Nothing is milled.
  4. Copy <stem>_hoehe.nc: Z follows the measured top (Z + top(x, y) − top(probe point)), never deeper than
     MDF − ueberstand; segments ≤ 5 mm, cross-check (vibemill/hoehe.py). Upload over the persistent connection, MD5.
  5. Start as usual (G10 L2, buffer M495 at the probe point, play the copy) – without asking again about the probe:
     it was just confirmed in step 1 and is in place.
"""
import hashlib
import math
import threading
import time
from pathlib import Path

from .. import hoehe, hochladen, opferplatte, post_carvera, verfahrweg
from . import bahn, carvera, hoehenkarte, lauf, mappen

SPALT_MAX = 0.8
DUENNER_MAX = 0.5
KARTE_ABW = 0.15
RAND = 8.0
RASTER = 60.0
MDF_ABSTAND = 12.0             # Gegenprobe-Punkte so weit neben dem Brett
PUNKT_ABW = 0.1                # kind "oberseite": how far a point may deviate from the smooth surface (chips?)
GRENZE = 0.5                   # kind "oberseite": how much the surface may be tilted/bulged across the measured points

_lock = threading.RLock()
_lauf = {}


def laeuft():
    with _lock:
        return bool(_lauf.get("laeuft"))


def zustand():
    with _lock:
        return dict(_lauf)


def _setzen(**k):
    with _lock:
        _lauf.update(k)


def brett_punkte(st, ecke=(0.0, 0.0), raster=None, raster_mm=None, rand=None):
    """Probing grid on the board (workpiece coordinates), ≥ rand from the edge (z_bezug.brett_rand_mm, default RAND;
    a loose waste edge up to the masking tape needs ≥ 12 mm inside), not in the probe exclusion zone."""
    L, B = float(st[0]), float(st[1])
    ex, ey = float(ecke[0]), float(ecke[1])
    r0 = max(RAND, float(rand)) if rand else RAND
    x0, x1, y0, y1 = ex + r0, ex + L - r0, ey + r0, ey + B - r0
    r = max(5.0, float(raster_mm)) if raster_mm else RASTER
    if raster:
        nx, ny = max(2, int(raster[0])), max(2, int(raster[1]))
    else:
        nx, ny = max(2, int(round((x1 - x0) / r)) + 1), max(2, int(round((y1 - y0) / r)) + 1)
    g = verfahrweg.grenzen()
    sperr = opferplatte.taster_sperren()          # belong to the bed, apply even without a plate
    out = []
    for j in range(ny):
        zeile = []
        for i in range(nx):
            x, y = x0 + (x1 - x0) * i / (nx - 1), y0 + (y1 - y0) * j / (ny - 1)
            if not (g["X"][0] <= x <= g["X"][1] and g["Y"][0] <= y <= g["Y"][1]):
                continue
            if any(math.hypot(x - sx, y - sy) < sr for sx, sy, sr, _ in sperr):
                continue
            zeile.append([round(x, 2), round(y, 2)])
        out += sorted(zeile, key=lambda p: p[0], reverse=bool(j % 2))
    return out


def mdf_punkte(karte, st, ecke=(0.0, 0.0), versatz=(0.0, 0.0), n=2):
    """Up to n points of the height map that lie ≥ MDF_ABSTAND beside the board (workpiece coordinates), widely spread."""
    L, B = float(st[0]), float(st[1])
    ex, ey = float(ecke[0]), float(ecke[1])
    frei = []
    for x, y, _ in karte["punkte"]:
        xj, yj = x - versatz[0], y - versatz[1]
        dx = max(ex - xj, 0.0, xj - (ex + L))
        dy = max(ey - yj, 0.0, yj - (ey + B))
        if math.hypot(dx, dy) >= MDF_ABSTAND:
            frei.append([round(xj, 2), round(yj, 2)])
    if len(frei) <= n:
        return frei
    frei.sort(key=lambda p: (p[0], p[1]))
    return [frei[0], frei[-1]] if n == 2 else frei[:n]


def punkte_fuer(zb, st, ecke):
    """Probing points: z_bezug.punkte (given, e.g. only frame/tower roofs after roughing) or the grid
    (z_bezug.raster_mm or brett_raster). → (points, error)"""
    fehler = []
    if zb.get("punkte"):
        g = verfahrweg.grenzen()
        sperr = opferplatte.taster_sperren()      # belong to the bed, apply even without a plate
        pk = []
        for q in zb["punkte"]:
            try:
                x, y = float(q[0]), float(q[1])
            except (TypeError, ValueError, IndexError):
                fehler.append("z_bezug.punkte: %r ist kein [x, y]" % (q,))
                continue
            if not (g["X"][0] <= x <= g["X"][1] and g["Y"][0] <= y <= g["Y"][1]):
                fehler.append("z_bezug.punkte: X %g / Y %g außerhalb des Verfahrwegs" % (x, y))
            elif any(math.hypot(x - sx, y - sy) < sr for sx, sy, sr, _ in sperr):
                fehler.append("z_bezug.punkte: X %g / Y %g in der Taster-Sperrzone" % (x, y))
            elif st and len(st) >= 2 and not (float(ecke[0]) <= x <= float(ecke[0]) + float(st[0])
                                              and float(ecke[1]) <= y <= float(ecke[1]) + float(st[1])):
                fehler.append("z_bezug.punkte: X %g / Y %g liegt nicht auf dem Brett" % (x, y))
            else:
                pk.append([round(x, 3), round(y, 3)])
        return pk, fehler
    if not st or len(st) < 2:
        return [], ["Brett-Check braucht stock [L, B, T] in einrichten.json (oder z_bezug.punkte)"]
    return brett_punkte(st, ecke, zb.get("brett_raster"), zb.get("raster_mm"), zb.get("brett_rand_mm")), fehler


def plan_text(zb, st, ecke):
    pk, fehler = punkte_fuer(zb, st, ecke)
    if zb.get("art") == "oberseite":
        txt = ("Vor dem Programm: Probe einsetzen (fragt), Oberseite an %d Punkten antasten, glatte Fläche: Abweichung "
               "≤ %s mm, schief/gewölbt ≤ %s mm, Kopie nach der Oberseite hochladen (~1 min)"
               % (len(pk), str(zb.get("punkt_abw_mm", PUNKT_ABW)).replace(".", ","),
                  str(zb.get("grenze_mm", GRENZE)).replace(".", ",")))
    else:
        txt = ("Vor dem Programm: Probe einsetzen (fragt), Brett an %d Punkten antasten, Spalt ≤ %s mm prüfen, "
               "Kopie nach der Oberseite hochladen (~1 min)" % (len(pk), str(SPALT_MAX).replace(".", ",")))
    return pk, txt, fehler


def flaeche(pts):
    """Smooth surface through the points [[x, y, h]]: quadratic (from 6 points), otherwise a plane; least squares.
    → S(x, y). No steps, bulges at most once (an accurate height map per job)."""
    n = len(pts)
    mx, my = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n

    def basis(x, y):
        u, v = (x - mx) / 100.0, (y - my) / 100.0
        return [1.0, u, v, u * u, u * v, v * v] if n >= 6 else [1.0, u, v]
    k = len(basis(0.0, 0.0))
    a = [[0.0] * k for _ in range(k)]
    b = [0.0] * k
    for x, y, h in pts:
        f = basis(x, y)
        for i in range(k):
            b[i] += f[i] * h
            for j in range(k):
                a[i][j] += f[i] * f[j]
    for i in range(k):                                  # Gauss with pivoting
        piv = max(range(i, k), key=lambda r: abs(a[r][i]))
        a[i], a[piv], b[i], b[piv] = a[piv], a[i], b[piv], b[i]
        if abs(a[i][i]) < 1e-12:
            raise RuntimeError("Antastpunkte liegen auf einer Linie: keine Fläche bestimmbar")
        for r in range(i + 1, k):
            q = a[r][i] / a[i][i]
            for j in range(i, k):
                a[r][j] -= q * a[i][j]
            b[r] -= q * b[i]
    c = [0.0] * k
    for i in reversed(range(k)):
        c[i] = (b[i] - sum(a[i][j] * c[j] for j in range(i + 1, k))) / a[i][i]

    def S(x, y):
        return sum(ci * fi for ci, fi in zip(c, basis(x, y)))
    return S


def rechnen_oberseite(oben, zb, antast):
    """kind "oberseite": the path follows the smooth surface through the measured top, relative to the probe point."""
    if len(oben) < 3:
        raise RuntimeError("Zu wenig Antastpunkte (%d) für die Oberseite" % len(oben))
    S = flaeche(oben)
    abw_max, grenze = float(zb.get("punkt_abw_mm", PUNKT_ABW)), float(zb.get("grenze_mm", GRENZE))
    rest = [[x, y, round(h - S(x, y), 4)] for x, y, h in oben]
    schlimm = max(rest, key=lambda r: abs(r[2]))
    if abs(schlimm[2]) > abw_max:
        raise RuntimeError("Bei X %.0f / Y %.0f weicht die Oberseite %+.3f mm von der glatten Fläche ab (erlaubt ±%.2f): "
                           "Späne, Kante, Loch?" % (schlimm[0], schlimm[1], schlimm[2], abw_max))
    werte = [S(x, y) for x, y, _ in oben]
    spanne = max(werte) - min(werte)
    if spanne > grenze:
        raise RuntimeError("Die Oberseite ist auf den Messpunkten um %.2f mm schief/gewölbt (erlaubt %.2f): Brett andrücken "
                           "oder neu aufspannen" % (spanne, grenze))
    s0 = S(float(antast[0]), float(antast[1]))
    return {"dz": lambda x, y: S(x, y) - s0, "boden": None, "spalt": rest, "spanne_mm": round(spanne, 3),
            "abw_max_mm": round(abs(schlimm[2]), 4), "an_antast_mm": None, "karte_abw": None}


def rechnen_ohne_karte(oben, ref, zb, antast):
    """Without a sacrificial plate map (only when the user decides the sacrificial board is fairly flat): MDF as a PLANE at the height of the MDF points beside the board (without points:
    top at the probe point − brett_dicke). The gap check (> 0.8 halt) and lower limit (MDF −
    ueberstand) apply as with a map, but against the plane. The path follows the board top."""
    dicke, ueber = float(zb["brett_dicke"]), float(zb.get("ueberstand") or 0.0)
    Hb = hoehenkarte.hoehe_fn({"zeit": "ohne %s" % time.time(), "punkte": oben})
    o0 = Hb(float(antast[0]), float(antast[1]))
    mdf = (sum(h for _, _, h in ref) / len(ref)) if ref else o0 - dicke
    spalt = [[x, y, round(h - dicke - mdf, 3)] for x, y, h in oben]
    hoch = max(spalt, key=lambda q: q[2])
    tief = min(spalt, key=lambda q: q[2])
    if ref and hoch[2] > SPALT_MAX:
        raise RuntimeError("Bei X %.0f / Y %.0f steht das Brett %.2f mm hoch (gegen die als eben angenommene Platte) → "
                           "andrücken, dann neu starten" % (hoch[0], hoch[1], hoch[2]))
    if ref and tief[2] < -DUENNER_MAX:
        raise RuntimeError("Bei X %.0f / Y %.0f sind Brett + Band nur %.2f mm (Soll %.2f): Brett dünner oder Platte nicht "
                           "eben" % (tief[0], tief[1], dicke + tief[2], dicke))
    return {"dz": lambda x, y: Hb(x, y) - o0, "boden": lambda x, y: mdf - o0 - ueber, "spalt": spalt,
            "spalt_max": hoch, "an_antast_mm": round(o0 - mdf, 3), "karte_abw": None}


# ------------------------------------------------------------------------------------------ Reuse the map
# Probing 62 points, then the start failed, the second start probed everything again, and a second job of the same folder a third time – although the board had not moved.
# The last map (kind "oberseite") of the same folder stays valid unless something suggests the board was moved; points close to paths milled since are measured again, WIEDER_PRUEF spread points are cross-checked.
# The start plan shows this and the user can choose "📏 neu messen" (board moved, turned over …).
WIEDER_TOL = 0.5               # mm: how close a stored point must be to the wanted one (zero point + offset)
WIEDER_ABW = 0.05              # mm: if a cross-check point deviates more, everything is measured again
WIEDER_SCHNITT = 8.0           # mm around paths milled since (cutter + probe ball + rotated copy): measure again there
WIEDER_PRUEF = 3
WIEDER_MIN = 4                 # fewer reusable points are not worth it (the cross-check measures 3 anyway)

_schnitt_cache = {}


def _schl(x, y):
    return (round(float(x), 3), round(float(y), 3))


def _nahe_schnitt(erg, versatz, punkte, r=WIEDER_SCHNITT, merken=None):
    """Indices of the points (anchor frame: workpiece coordinates + offset) that are closer than r to a cutting path
    below the file's Z0. Pure Python (no numpy in the container), points in grid r; remember = SHA of the file."""
    from .. import furchen
    schl = (merken, round(versatz[0], 3), round(versatz[1], 3), tuple(punkte), r)
    if merken and schl in _schnitt_cache:
        return _schnitt_cache[schl]
    ox, oy = float(versatz[0]), float(versatz[1])
    zellen = {}
    for i, (px, py) in enumerate(punkte):
        zellen.setdefault((math.floor(px / r), math.floor(py / r)), []).append(i)
    xs, ys, zs, art = erg["_x"], erg["_y"], erg["_z"], erg["_art"]
    nah = set()
    for i in range(min(len(art), len(xs) - 1)):
        if art[i] != 1 or min(zs[i], zs[i + 1]) >= -1e-6:
            continue
        ax, ay, bx, by = xs[i] + ox, ys[i] + oy, xs[i + 1] + ox, ys[i + 1] + oy
        for cx in range(math.floor((min(ax, bx) - r) / r), math.floor((max(ax, bx) + r) / r) + 1):
            for cy in range(math.floor((min(ay, by) - r) / r), math.floor((max(ay, by) + r) / r) + 1):
                for j in zellen.get((cx, cy), ()):
                    if j not in nah and furchen._abstand_segment(punkte[j][0], punkte[j][1], ax, ay, bx, by) < r:
                        nah.add(j)
    if merken:
        if len(_schnitt_cache) > 50:
            _schnitt_cache.clear()
        _schnitt_cache[schl] = nah
    return nah


def _strom_seit(t0, verlauf=None, v=None):
    """Power gap since t0? The mill is on a smart plug (ha.ENTITAETEN["steckdose"]). → reason or "" (no
    indication). A new last_changed alone is NOT a gap (a Home Assistant restart reset last_changed while the mill kept
    running with gapless lines, and the chain halted with "power was off since"):
    only a real "off" in the HA history since t0 counts. Without history information it counts as a
    gap, as before (when in doubt, probe). verlauf: for tests (t0 → [(time, state)])."""
    import datetime as dt
    from . import ha
    try:
        if not ha.ENTITAETEN["steckdose"]:          # (no socket to ask: the line to the mill, when it has stood all the time)
            return "" if 0 < float(getattr(v, "seit", 0) or 0) <= t0 else "Die Verbindung zur Fräse war seitdem unterbrochen"
        dose = (ha.zustaende().get("zustaende") or {}).get(ha.ENTITAETEN["steckdose"])
    except Exception:  # noqa: BLE001
        dose = None
    if not dose:
        return "Steckdose der Fräse in HA nicht lesbar (Strom seitdem aus?)"
    if dose.get("state") != "on":
        return "Steckdose der Fräse ist aus"
    try:
        seit = dt.datetime.fromisoformat(str(dose.get("last_changed"))).timestamp()
    except (TypeError, ValueError):
        return "Steckdose der Fräse: Schaltzeit unbekannt"
    if seit <= t0:
        return ""
    try:
        zustaende = (verlauf or (lambda t: ha.verlauf(ha.ENTITAETEN["steckdose"], t)))(t0)
    except Exception:  # noqa: BLE001
        zustaende = None
    if zustaende is None:
        return "Strom der Fräse war seitdem aus (%s; HA-Historie nicht lesbar)" % time.strftime("%H:%M", time.localtime(seit))
    aus = [t for t, s in zustaende if s == "off"]
    if aus:
        return "Strom der Fräse war seitdem aus (%s)" % time.strftime("%H:%M", time.localtime(aus[0]))
    return ""


def _verteilt(punkte, n):
    """n widely spread points (first the one farthest from the centroid, then each time the one farthest from all chosen)."""
    if len(punkte) <= n:
        return [list(p) for p in punkte]
    mx, my = sum(p[0] for p in punkte) / len(punkte), sum(p[1] for p in punkte) / len(punkte)
    wahl = [max(punkte, key=lambda p: math.hypot(p[0] - mx, p[1] - my))]
    while len(wahl) < n:
        wahl.append(max(punkte, key=lambda p: min(math.hypot(p[0] - q[0], p[1] - q[1]) for q in wahl)))
    return [list(p) for p in wahl]


def weiterverwenden(mid, m, d, pk, versatz, v, jetzt=None, zb=None):
    """Can the board check reuse the last map of this folder? → (again, reason). again = {vom, datei,
    alter_min, basis_t, alt: [[x, y, h]] (points of this file with reused height), pruefen, messen} or None;
    reason = why not (empty if there was no map). m = mappen.mappe(mid), d = entry of the file in it,
    pk = probing points of this file (workpiece coordinates), versatz = zero-point offset of this start.
    A rejected map also counts (measurement complete, only the check failed, e.g. twice 62 points,
    twice the same dent at X 108 / Y −7): its outliers (> half of punkt_abw_mm from the smooth surface) are measured
    again, the rest reused – after removing chips or changing the limit not everything is redone."""
    from . import archiv
    from .steuerung import _versatz
    alle = [e for e in protokoll_lesen(mid, n=500) if e.get("art") == "oberseite" and len(e.get("oben") or []) >= 3]
    if not alle or len(pk) < WIEDER_MIN:          # 3 tower roofs: the cross-check measures them all anyway
        return None, ""
    e = alle[-1]
    if not all(k in e for k in ("t", "anker", "versatz", "verbindung_seit", "oben")):
        return None, "die Karte von %s ist ohne Lage gemerkt (vor dem 10.12.)" % e.get("zeit", "?")[11:16]
    jetzt = time.time() if jetzt is None else jetzt
    t0 = float(e["t"])
    # No 12-hour limit: the program should simply remember until the board is moved.
    # It ends with the event "board changed" (z_null); the cross-check catches wood that has moved
    from . import z_null
    g = z_null.geaendert_seit(mid, t0)
    if g:
        return None, "Brett seitdem geändert: %s" % g
    if (e.get("aufspannung") or "-") != (d.get("aufspannung") or "-"):
        return None, "andere Aufspannung"
    a = (getattr(v, "anker", None) or {}) if v is not None else {}
    if a.get("anchor1_x") is None or a.get("anchor1_y") is None or math.hypot(
            float(a["anchor1_x"]) - float(e["anker"][0]), float(a["anchor1_y"]) - float(e["anker"][1])) > 0.01:
        return None, "Anker 1 ist anders"
    grund = _strom_seit(t0, v=v)
    if grund:
        return None, grund
    name = mappen.ordner_fuer(mid).name
    ab = time.strftime("%Y-%m-%d %H:%M", time.localtime(t0))
    if hoehenkarte.KARTE.is_file() and hoehenkarte.KARTE.stat().st_mtime > t0:
        return None, "seitdem wurde die Opferplatte vermessen"
    for datei, x in ((mappen._lies_json(mappen.EXTERN_DATEI) or {}).get(name) or {}).items():
        if str((x or {}).get("zeit", "")) >= ab:
            return None, "seitdem externer Job %s" % datei
    if not (archiv.intern() / "studio.jsonl").is_file():
        return None, "Fräsarchiv nicht lesbar (welche Jobs liefen seitdem?)"
    gelaufen = set()
    for ts, _, datei, mappe in archiv._studio_starts():
        if ts > t0:
            if str(mappe).split("/")[-1] != name:
                return None, "seitdem lief %s%s" % (datei, " (andere Mappe)" if mappe else " (nicht aus vibemill)")
            gelaufen.add(datei)
    for mname, dateien in (mappen._lies_json(mappen.GEFRAEST_DATEI) or {}).items():
        for datei, laeufe in dateien.items():
            if any(str(l.get("zeit", "")) >= ab for l in laeufe):
                if mname != name:
                    return None, "seitdem lief %s (andere Mappe)" % datei
                gelaufen.add(datei)
    alt = [(float(x) + float(e["versatz"][0]), float(y) + float(e["versatz"][1]), float(h)) for x, y, h in e["oben"]]
    lage = [(x, y) for x, y, _ in alt]
    nah = set()
    for datei in sorted(gelaufen):                   # milled since: the top has changed there
        dd = next((x for x in m["dateien"] if x["datei"] == datei), None)
        if dd is None:
            return None, "seitdem lief %s, die Datei ist nicht mehr in der Mappe" % datei
        vx, vy = _versatz((dd.get("blatt") or {}).get("origin"))
        k = dd.get("korrektur") or {}
        try:
            erg = bahn.lesen(mappen.nc_pfad(mid, datei))
        except (OSError, KeyError) as ex:
            return None, "%s nicht lesbar (%s)" % (datei, ex)
        nah |= _nahe_schnitt(erg, (vx + float(k.get("dx") or 0.0), vy + float(k.get("dy") or 0.0)), lage,
                             merken=dd.get("sha256") or None)
    aus = set()
    if not e.get("ok"):
        try:
            S = flaeche(e["oben"])
        except RuntimeError:
            return None, "die Karte von %s ist nicht auswertbar" % e.get("zeit", "?")[11:16]
        grenze = float((zb or {}).get("punkt_abw_mm", PUNKT_ABW)) / 2.0
        aus = {i for i, (x, y, h) in enumerate(e["oben"]) if abs(float(h) - S(float(x), float(y))) > grenze}
    nutzbar = [p for i, p in enumerate(alt) if i not in nah and i not in aus]
    ox, oy = float(versatz[0]), float(versatz[1])
    uebernommen, messen = [], []
    for q in pk:
        zx, zy = float(q[0]) + ox, float(q[1]) + oy
        b = min(nutzbar, key=lambda p: math.hypot(p[0] - zx, p[1] - zy)) if nutzbar else None
        if b is not None and math.hypot(b[0] - zx, b[1] - zy) <= WIEDER_TOL:
            uebernommen.append([q[0], q[1], b[2]])
        else:
            messen.append([q[0], q[1]])
    if len(uebernommen) < WIEDER_MIN:
        return None, "nur %d Punkte übernehmbar%s" % (len(uebernommen), " (seither gefräst)" if nah else "")
    return {"vom": e.get("zeit", ""), "datei": e.get("datei", ""), "alter_min": int(round((jetzt - t0) / 60.0)),
            "basis_t": float(e.get("basis_t") or t0), "alt": uebernommen,
            "pruefen": _verteilt([p[:2] for p in uebernommen], WIEDER_PRUEF), "messen": messen,
            "nah_bahn": len(nah), "abgelehnt": not e.get("ok"), "ausreisser": len(aus)}, ""


UEB_MIN = 6                    # Board-check follow-up file without measuring: at least this many points (quadratic surface)
UEB_ANTEIL = 0.6               # and this share of the points of this file


def karte_uebernehmbar(w, grund, pk, zb, antast):
    """May a board-check file reuse the stored map WITHOUT measuring (second file after the first of a project)?
    w/grund = weiterverwenden(…). → (uebernehmen, warum_nicht). uebernehmen = {alt, vom, datei, alter_min, weg,
    spanne_mm}. Only with enough points, from an accepted map (no open outliers), and if the smooth surface
    from it passes the same checks as when measuring (rechnen_oberseite)."""
    if not w:
        return None, grund or "keine Karte dieser Aufspannung gemerkt"
    if w.get("abgelehnt") or w.get("ausreisser"):
        return None, "die Karte von %s war abgelehnt (Ausreißer müssen neu gemessen werden)" % (w.get("datei") or "?")
    n, u = len(pk), len(w["alt"])
    if u < max(UEB_MIN, math.ceil(UEB_ANTEIL * n)):
        return None, "nur %d von %d Punkten übernehmbar%s" % (u, n, " (seither gefräst)" if w.get("nah_bahn") else "")
    try:
        r = rechnen_oberseite(w["alt"], zb, antast)
    except RuntimeError as ex:
        return None, "die Fläche aus der Karte besteht die Prüfung nicht: %s" % ex
    return {"alt": w["alt"], "vom": w["vom"], "datei": w["datei"], "alter_min": w["alter_min"], "weg": len(w["messen"]),
            "spanne_mm": r["spanne_mm"]}, ""


def uebernehmen_text(u):
    return ("♻️ Höhenkarte von %s (%s) übernommen – keine Probe, kein Messen: Kopie aus %d Punkten%s rechnen und "
            "hochladen (~1 min)" % (Path(u["datei"] or "?").stem.replace("_", " "), (u["vom"] or "?")[11:16], len(u["alt"]),
                                     ", %d nahe seither gefräster Bahnen weggelassen" % u["weg"] if u["weg"] else ""))


def wieder_text(w):
    return ("♻️ Höhenkarte von vor %d min (%s%s) weiterverwenden – Brett nicht bewegt? Probe (fragt), %d Punkte "
            "gegenprüfen (> %s mm daneben: alles neu messen)%s, Kopie hochladen"
            % (w["alter_min"], w["datei"] or "?", ", damals abgelehnt" if w.get("abgelehnt") else "", len(w["pruefen"]),
               str(WIEDER_ABW).replace(".", ","), ", %d Punkte neu" % len(w["messen"]) if w["messen"] else ""))


def protokoll(mid, datei, eintrag):
    """Every board check is stored (to compare before/after epoxy, tilt)."""
    import json
    try:
        d = mappen.APP_DATEN / "hoehe" / mappen.ordner_fuer(mid).name
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "protokoll.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(dict(eintrag, datei=datei, zeit=time.strftime("%Y-%m-%d %H:%M:%S")), ensure_ascii=False) + "\n")
    except (OSError, KeyError):
        pass


def protokoll_lesen(mid, datei=None, n=20):
    import json
    try:
        z = (mappen.APP_DATEN / "hoehe" / mappen.ordner_fuer(mid).name / "protokoll.jsonl").read_text(encoding="utf-8").splitlines()
    except (OSError, KeyError):
        return []
    out = [json.loads(x) for x in z if x.strip()]
    return [e for e in out if datei is None or e.get("datei") == datei][-n:]


def starten(mid, datei, p):
    with _lock:
        if laeuft():
            raise RuntimeError("Der Brett-Check läuft schon")
        marke = carvera.belegen("brettcheck", "Brett-Check + Start %s" % datei)
        p["marke"] = marke
        _lauf.clear()
        _lauf.update(laeuft=True, mappe=mid, datei=datei, schritt="startet", i=0, n=0, fehler="", beginn=time.time())
    hoehenkarte._stopp.clear()
    threading.Thread(target=hoehenkarte._belegt_laufen, args=(_ablauf, marke, mid, datei, p), name="brettcheck",
                     daemon=True).start()
    return zustand()


def stoppen():
    hoehenkarte._stopp.set()
    v = carvera.VERBINDUNG
    if v is not None and v.zustand == "verbunden" and laeuft():
        zeichen = getattr(v, "zeichen", None)          # halt immediately (0x18), "abort" only works on files
        if zeichen:
            zeichen(b"\x18")


def rechnen(oben, ref, karte, zb, antast, versatz=(0.0, 0.0)):
    """From the measured points: the check and the functions for the copy. → dict (errors: RuntimeError)."""
    H = hoehenkarte.hoehe_fn(karte)
    mitte = float(karte["mitte_abs"])

    def mdf(x, y):                                     # MDF top (h) in the file's workpiece coordinates
        return H(x + versatz[0], y + versatz[1]) + mitte
    c = 0.0
    if ref:
        abw = [h - mdf(x, y) for x, y, h in ref]
        c = sum(abw) / len(abw)
        if max(abs(a) for a in abw) > KARTE_ABW:
            raise RuntimeError("Die Höhenkarte passt nicht: MDF neben dem Brett liegt %s mm anders als gemessen. Platte "
                               "neu vermessen (Fahren → 📏)" % ", ".join("%+.2f" % a for a in abw))
    dicke, ueber = float(zb["brett_dicke"]), float(zb.get("ueberstand") or 0.0)
    spalt = [[x, y, round(h - dicke - (mdf(x, y) + c), 3)] for x, y, h in oben]
    hoch = max(spalt, key=lambda s: s[2])
    tief = min(spalt, key=lambda s: s[2])
    if hoch[2] > SPALT_MAX:
        raise RuntimeError("Bei X %.0f / Y %.0f steht das Brett %.2f mm hoch → andrücken, dann neu starten"
                           % (hoch[0], hoch[1], hoch[2]))
    if tief[2] < -DUENNER_MAX:
        raise RuntimeError("Bei X %.0f / Y %.0f sind Brett + Band nur %.2f mm (Soll %.2f): Brett dünner oder Karte "
                           "falsch" % (tief[0], tief[1], dicke + tief[2], dicke))
    Hb = hoehenkarte.hoehe_fn({"zeit": "brett %s" % time.time(), "punkte": oben})
    o0 = Hb(float(antast[0]), float(antast[1]))
    an_antast = o0 - (mdf(float(antast[0]), float(antast[1])) + c)

    def dz(x, y):
        return Hb(x, y) - o0

    def boden(x, y):
        return (mdf(x, y) + c) - o0 - ueber
    return {"dz": dz, "boden": boden, "spalt": spalt, "spalt_max": hoch, "an_antast_mm": round(an_antast, 3),
            "karte_abw": round(c, 3)}


def _ablauf(mid, datei, p):
    from .steuerung import VERGESSEN
    v = carvera.VERBINDUNG
    try:
        zb, st = p["z_bezug"], p["stock"]
        ecke = p.get("stock_ecke") or (0.0, 0.0)
        a = v.anker
        cz = float(a["clearance_z"])
        xo, yo = p["versatz"]
        oberseite = zb.get("art") == "oberseite"
        ohne = bool(p.get("ohne_karte")) and not oberseite           # board only, at the user's suggestion
        karte = None if (oberseite or ohne) else hoehenkarte.gueltig()
        if not oberseite and not ohne and (not karte or "mitte_abs" not in karte):
            raise RuntimeError("Höhenkarte der Opferplatte fehlt: erst vermessen (Fahren → 📏)")
        if (p.get("brettcheck") or {}).get("punkte"):
            bp, fehler = p["brettcheck"]["punkte"], []          # from the start plan (rotated: rotated along)
        else:
            bp, fehler = punkte_fuer(zb, st, ecke)
        if fehler or len(bp) < 3:
            raise RuntimeError("; ".join(fehler) or "Zu wenig Antastpunkte")
        # Z AND map reused → no probe, nothing probed, the copy comes from the stored map; the mill asks for the cutter via M493.2 T-1 + T<n> M6 (VERGESSEN stays in the commands)
        ueb = (p.get("brettcheck") or {}).get("uebernehmen") if (p.get("z0") or {}).get("uebernommen") else None
        if ueb and oberseite:
            return _ablauf_uebernommen(mid, datei, p, ueb, zb, v, a, xo, yo)
        hoehenkarte.probe_einsetzen(v, cz, (float(a["anchor1_x"]) + xo, float(a["anchor1_y"]) + yo), _setzen)
        if ohne:                                   # MDF points beside the board from the plate's grid (without holes)
            mp = mdf_punkte({"punkte": [[x, y, 0.0] for x, y in hoehenkarte.messpunkte()]}, st, ecke, (xo, yo))
        else:
            mp = [] if oberseite else mdf_punkte(karte, st, ecke, (xo, yo))
        w = (p.get("brettcheck") or {}).get("wieder") if oberseite else None
        wieder = None
        if w:                                      # Karte weiterverwenden: erst Gegencheck + fehlende Punkte
            alt = {_schl(x, y): float(h) for x, y, h in w["alt"]}
            erst = [q for q in w["pruefen"] + w["messen"]]
            _setzen(schritt="gegencheck", i=0, n=len(erst))
            # Travel height as in full probing: to the first point at a safe height, then 15 mm above the freshly
            # measured value – never by the old map (if something taller is there now, the probe would hit it)
            try:
                neu = hoehenkarte.antasten(v, erst, cz, erwartet_fn=lambda x, y, g: alt.get(_schl(x, y)) if g else None,
                                           setzen=lambda i: _setzen(i=i + 1))
            except RuntimeError as ex:
                raise RuntimeError("Gegencheck der Höhenkarte von %s: %s – „📏 neu messen“ wählen, wenn das Brett "
                                   "bewegt wurde" % (w["vom"][11:16], ex))
            gem = {_schl(x, y): h for x, y, h in neu}
            abw = [round(gem[_schl(x, y)] - alt[_schl(x, y)], 4) for x, y in w["pruefen"]]
            schlimm = max(abs(a) for a in abw)
            wieder = {"vom": w["vom"], "datei": w["datei"], "abw": abw, "gemessen": len(neu),
                      "uebernommen": len(bp) - len(neu), "alles_neu": schlimm > WIEDER_ABW}
            if wieder["alles_neu"]:                # Board differs after all: the rest fresh, nothing old
                from . import z_null              # Event "board changed": the layer's Z0 is no longer valid either
                z_null.brett_geaendert(mid, "Brett-Check %s: Gegencheck weicht %.2f mm ab" % (datei, schlimm), "messung")
                rest = [q for q in bp if _schl(q[0], q[1]) not in gem]
                _setzen(schritt="brett", i=0, n=len(rest), wieder=wieder)
                for x, y, h in hoehenkarte.antasten(v, rest, cz, setzen=lambda i: _setzen(i=i + 1)):
                    gem[_schl(x, y)] = h
                wieder["uebernommen"] = 0
            _setzen(wieder=wieder)
            oben = [[q[0], q[1], gem[_schl(q[0], q[1])] if _schl(q[0], q[1]) in gem else alt[_schl(q[0], q[1])]]
                    for q in bp]
        else:
            _setzen(schritt="brett", i=0, n=len(bp) + len(mp))
            oben = hoehenkarte.antasten(v, bp, cz, setzen=lambda i: _setzen(i=i + 1))
        ref = []
        if mp and ohne:
            dicke = float(zb["brett_dicke"])
            ueber_brett = max(o[2] for o in oben) + hoehenkarte.tlo(v.status or {}) + hoehenkarte.REISE_UEBER
            ref = hoehenkarte.antasten(v, mp, cz, erwartet_fn=lambda x, y, g: min(o[2] for o in oben) - dicke,
                                       setzen=lambda i: _setzen(schritt="mdf", i=len(bp) + i + 1), reise_min=ueber_brett)
        elif mp:
            H = hoehenkarte.hoehe_fn(karte)
            # zwischen den MDF-Punkten nie unter Brett-Oberseite + 15 (sie liegen oft auf beiden Seiten des Bretts)
            ueber_brett = max(o[2] for o in oben) + hoehenkarte.tlo(v.status or {}) + hoehenkarte.REISE_UEBER
            ref = hoehenkarte.antasten(v, mp, cz, erwartet_fn=lambda x, y, g: H(x + xo, y + yo) + float(karte["mitte_abs"]),
                                       setzen=lambda i: _setzen(schritt="mdf", i=len(bp) + i + 1), reise_min=ueber_brett)
        hoehenkarte._fahren(v, "G53G0Z%.3f" % cz)
        _setzen(schritt="rechnen", oben=oben, ref=ref)
        # Also store the layer, so a later start of the same folder can reuse the measurement
        jetzt = time.time()
        lage = {"t": jetzt, "anker": [float(a["anchor1_x"]), float(a["anchor1_y"])], "versatz": [xo, yo],
                "aufspannung": p.get("aufspannung") or "-", "verbindung_seit": getattr(v, "seit", 0.0),
                "basis_t": w["basis_t"] if wieder and not wieder["alles_neu"] else jetzt, "wieder": wieder}
        try:
            r = (rechnen_oberseite(oben, zb, p["antasten"]) if oberseite
                 else rechnen_ohne_karte(oben, ref, zb, p["antasten"]) if ohne
                 else rechnen(oben, ref, karte, zb, p["antasten"], (xo, yo)))
        except RuntimeError as ex:
            protokoll(mid, datei, dict(lage, art=zb.get("art"), oben=oben, ref=ref, ok=False, grund=str(ex)))
            raise
        protokoll(mid, datei, dict(lage, art=zb.get("art"), oben=oben, ref=ref, ok=True, spalt=r["spalt"],
                                   spanne_mm=r.get("spanne_mm"), an_antast_mm=r.get("an_antast_mm")))
        _setzen(spalt=r["spalt"], an_antast_mm=r["an_antast_mm"], karte_abw=r["karte_abw"], spanne_mm=r.get("spanne_mm"),
                abw_max_mm=r.get("abw_max_mm"))
        quelle = Path(p["nc"]) if p.get("nc") else mappen.nc_pfad(mid, datei)    # rotated: the rotated copy
        text, zu = hoehe.korrigieren(quelle.read_bytes().decode("latin-1"), r["dz"], boden=r["boden"],
                                     notiz="Brett-Check %s, Antaststelle X %.1f Y %.1f" % (time.strftime("%Y-%m-%d %H:%M"),
                                                                                          p["antasten"][0], p["antasten"][1]))
        text = post_carvera.kuerzen(text)    # [M03] modal like the post: half the upload time, lines are kept (applies to closed)
        daten = text.encode("latin-1")
        name = Path(datei).stem + "_hoehe.nc"
        ziel = mappen.APP_DATEN / "hoehe" / mappen.ordner_fuer(mid).name / name
        ziel.parent.mkdir(parents=True, exist_ok=True)
        tmp = ziel.with_suffix(".tmp")
        tmp.write_bytes(daten)
        tmp.replace(ziel)
        neu = bahn.lesen(ziel)
        hoehe.vergleichen(bahn.lesen(quelle), neu, zu, r["dz"], boden=r["boden"])
        probleme = verfahrweg.pruefen(neu, (xo, yo), {"X": a["anchor1_x"], "Y": a["anchor1_y"]})
        if probleme:
            raise RuntimeError("Kopie verlässt den Verfahrweg: " + "; ".join(probleme))
        karte_pfad = p["pfad_karte"].rsplit("/", 1)[0] + "/" + name
        md5 = hashlib.md5(daten).hexdigest()
        _setzen(schritt="hochladen", kb=len(daten) // 1024)
        hochladen.ANHALTEN.clear()                 # an earlier "stop upload" does not apply to this start
        hoehenkarte._pruefen(v)
        f = v.leihen(marke=p.get("marke"))
        if f is None:
            raise RuntimeError("Die Verbindung ist gerade beschäftigt")
        try:
            if f.md5_auf_karte(karte_pfad) != md5:
                f.ordner_anlegen(karte_pfad.rsplit("/", 1)[0])
                f.hochladen(karte_pfad, daten)
                if f.md5_auf_karte(karte_pfad) != md5:
                    raise RuntimeError("MD5 der Kopie auf der Karte weicht ab")
        finally:
            f.schliessen()
        hoehenkarte._pruefen(v)
        s = v.status or {}
        w = s.get("werkzeug")
        if s.get("zustand_roh") != "Idle" or w is None or round(w) != 0:
            raise RuntimeError("Vor dem Start nicht mehr „Bereit“ mit der Probe (%s)" % (s.get("zustand") or "?"))
        _setzen(schritt="start")
        from . import z_null                       # Z at the probing point applies to the following jobs
        lauf.bereitlegen(mid, datei, nc=str(ziel), z0=z_null.lauf_info(p, daten, brettcheck=True),
                         aufspannung=p.get("aufspannung"))
        for b in [x for x in p["befehle"][:-1] if x != VERGESSEN]:          # Probe just confirmed: do not ask a second time
            v.befehl(b + "\n")
            time.sleep(0.3)
        time.sleep(0.2)
        v.befehl(hochladen._befehl("play", karte_pfad, "\n"))
        lauf.starten(0.0)
        _setzen(laeuft=False, schritt="gestartet", kopie=name)
    except hoehenkarte.Abbruch as ex:
        _setzen(laeuft=False, schritt="abgebrochen", fehler=str(ex))
    except Exception as ex:  # noqa: BLE001 - jeder Fehler: nichts wird gefräst, Probe hoch
        _setzen(laeuft=False, schritt="fehler", fehler=str(ex)[:300])
        try:
            if v is not None and carvera.warte_frisch(v, 30.0)                     and (v.status or {}).get("zustand_roh") == "Idle":
                v.befehl("G53G0Z%.3f\n" % float(v.anker["clearance_z"]))
                v.befehl("M494.2\n")
        except Exception:  # noqa: BLE001
            pass


def _kopie_hochladen_starten(mid, datei, p, r, v, a, xo, yo, notiz, z0_info, vergessen_lassen):
    """Write the copy to r["dz"], check it, upload it (MD5) and start it. vergessen_lassen: also send FORGET (M493.2 T-1). Needed when adopting, so the mill always asks for the tool."""
    from .steuerung import VERGESSEN
    quelle = Path(p["nc"]) if p.get("nc") else mappen.nc_pfad(mid, datei)
    text, zu = hoehe.korrigieren(quelle.read_bytes().decode("latin-1"), r["dz"], boden=r["boden"], notiz=notiz)
    text = post_carvera.kuerzen(text)
    daten = text.encode("latin-1")
    name = Path(datei).stem + "_hoehe.nc"
    ziel = mappen.APP_DATEN / "hoehe" / mappen.ordner_fuer(mid).name / name
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_suffix(".tmp")
    tmp.write_bytes(daten)
    tmp.replace(ziel)
    neu = bahn.lesen(ziel)
    hoehe.vergleichen(bahn.lesen(quelle), neu, zu, r["dz"], boden=r["boden"])
    probleme = verfahrweg.pruefen(neu, (xo, yo), {"X": a["anchor1_x"], "Y": a["anchor1_y"]})
    if probleme:
        raise RuntimeError("Kopie verlässt den Verfahrweg: " + "; ".join(probleme))
    karte_pfad = p["pfad_karte"].rsplit("/", 1)[0] + "/" + name
    md5 = hashlib.md5(daten).hexdigest()
    _setzen(schritt="hochladen", kb=len(daten) // 1024)
    hochladen.ANHALTEN.clear()
    hoehenkarte._pruefen(v)
    f = v.leihen(marke=p.get("marke"))
    if f is None:
        raise RuntimeError("Die Verbindung ist gerade beschäftigt")
    try:
        if f.md5_auf_karte(karte_pfad) != md5:
            f.ordner_anlegen(karte_pfad.rsplit("/", 1)[0])
            f.hochladen(karte_pfad, daten)
            if f.md5_auf_karte(karte_pfad) != md5:
                raise RuntimeError("MD5 der Kopie auf der Karte weicht ab")
    finally:
        f.schliessen()
    hoehenkarte._pruefen(v)
    s = v.status or {}
    if s.get("zustand_roh") != "Idle" or s.get("auftrag_laeuft"):
        raise RuntimeError("Vor dem Start nicht mehr „Bereit“ (%s)" % (s.get("zustand") or "?"))
    _setzen(schritt="start")
    lauf.bereitlegen(mid, datei, nc=str(ziel), z0=z0_info(daten), aufspannung=p.get("aufspannung"))
    for b in [x for x in p["befehle"][:-1] if vergessen_lassen or x != VERGESSEN]:
        v.befehl(b + "\n")
        time.sleep(0.3)
    time.sleep(0.2)
    v.befehl(hochladen._befehl("play", karte_pfad, "\n"))
    lauf.starten(0.0)
    _setzen(laeuft=False, schritt="gestartet", kopie=name)


def _ablauf_uebernommen(mid, datei, p, ueb, zb, v, a, xo, yo):
    """Brett-Check follow-up file with the adopted Z and adopted map: compute, copy, upload, start.
    No probe, no movement until the start; the commands are those of adopting (without M495, with M493.2 T-1)."""
    from . import z_null
    oben = [[float(x), float(y), float(h)] for x, y, h in ueb["alt"]]
    _setzen(schritt="rechnen", oben=oben, ref=[])
    r = rechnen_oberseite(oben, zb, p["antasten"])
    protokoll(mid, datei, {"t": time.time(), "art": "uebernommen", "von": ueb.get("datei"), "vom": ueb.get("vom"),
                           "punkte": len(oben), "weg": ueb.get("weg"), "ok": True, "spanne_mm": r.get("spanne_mm"),
                           "aufspannung": p.get("aufspannung") or "-"})
    _setzen(spanne_mm=r.get("spanne_mm"), abw_max_mm=r.get("abw_max_mm"), uebernommen=len(oben))
    _kopie_hochladen_starten(
        mid, datei, p, r, v, a, xo, yo,
        "Brett-Check %s: Karte von %s übernommen (%d Punkte), Antaststelle X %.1f Y %.1f" % (
            time.strftime("%Y-%m-%d %H:%M"), ueb.get("datei") or "?", len(oben), p["antasten"][0], p["antasten"][1]),
        lambda daten: z_null.lauf_info(p, daten, brettcheck=True), vergessen_lassen=True)

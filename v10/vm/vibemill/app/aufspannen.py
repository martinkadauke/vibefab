# -*- coding: utf-8 -*-
"""How the workpiece sits on the mill and where clamps may go (for the 3D setup view).

Shows a picture of how the workpiece must sit and where which clamps go, preferably as a 3D view. Per setup (side A/B, aufspannung_von) of the folder:
- Workpiece: stock L × W × T with the corner at the zero point at anchor 1 in the L-bracket (H05), directly on the black bed (default) or on the spoilboard if the app says it is in place (opferplatte.aktuell).
- Path: where the cutter cuts (G1/G2/G3 below the top surface) or the laser works, each with tool radius.
- Clamps only per H04/H07: not with laser in this setup, only under 20 mm material thickness, outside all paths + 10 mm (clamp nut), not on the bracket sides (front, left), and only where no rapid move deeper than PRATZE_HOEHE above the wood passes over them. Otherwise: double-sided tape over the full area (H03).
- Stops: clamps lying flat on the bed, nose at the workpiece's bottom edge, from einrichten.json "anschlaege". No move may pass over them deeper than ANSCHLAG_FREI above the bed (start and bereit block).
- 4th axis: files with A words are a separate group without bed, clamps and stops.
"""
import base64
import math

from .. import opferplatte
from . import bahn, mappen

RASTER = 1.0                 # mm
ABSTAND_BAHN = 10.0          # H04: Spannmutter-Radius um alle Wege
PRATZE_AUF = 10.0            # how far the clamp rests on the wood
PRATZE_BREIT = 16.0          # along the edge
PRATZE_AUSSEN = 24.0         # body outside the wood
PRATZE_HOEHE = 8.0           # top edge above the wood (H04: "more than 5 mm")
MAX_DICKE = 20.0             # H04: clamps only under 2 cm material thickness
RAND = 30.0                  # the grid extends this far beyond the wood
# Clamps flat on the bed as stops (e.g. a 50 mm aluminum block on double-sided tape in the L-bracket, 3 Makera clamps flat beside it, nose at the bottom edge). einrichten.json per file: "anschlaege": [{"x": 24, "y": 50, "zu": "-y"}, …]
ANSCHLAG_LANG = PRATZE_AUF + PRATZE_AUSSEN   # body away from the workpiece
ANSCHLAG_BREIT = PRATZE_BREIT
ANSCHLAG_HOEHE = 8.0                          # lying flat, top edge above the bed
ANSCHLAG_FREI = 10.0                          # above a stop, the cutter and rapid moves stay this high above the bed
ANSCHLAG_R = 3.0                              # tool radius when unknown (bereit only knows the numbers)
_ZU = {"-y": (0, 1), "+y": (0, -1), "-x": (1, 0), "+x": (-1, 0)}    # pushes toward … → body lies toward …


def _stock(m, ds):
    for d in ds:
        st = (d.get("blatt") or {}).get("stock")
        if st:
            return [float(x) for x in st[:3]]
    st = m.get("stock")
    return [float(x) for x in st[:3]] if st else None


def _feld(ds, key):
    for d in ds:
        v = (d.get("blatt") or {}).get(key)
        if v not in (None, "", []):
            return v
    return None


def lage_von(ds):
    """From einrichten.json (spoilboard flush with the bed): stock_ecke [x, y] = workpiece corner from the zero point (otherwise 0/0 in the L-bracket), winkel "AB …" = no L-bracket, halten "klebeband" = no clamps."""
    e = _feld(ds, "stock_ecke") or [0.0, 0.0]
    ab = str(_feld(ds, "winkel") or "").strip().lower().startswith("ab")
    klebe = str(_feld(ds, "halten") or "").strip().lower().startswith("klebe")
    return float(e[0]), float(e[1]), ab, klebe


def anschlaege_lesen(roh):
    """einrichten.json "anschlaege": [{"x", "y", "zu"}] → (list, problems). x/y: where the nose touches the workpiece's bottom edge, in workpiece coordinates like the path (zero point anchor 1 + offset); zu: direction the clamp pushes (-x, +x, -y, +y). The clamp lies flat on the bed, its body on the other side of the nose."""
    if roh in (None, [], ""):
        return [], []
    if not isinstance(roh, list):
        return [], ['anschlaege muss eine Liste sein, z. B. [{"x": 24, "y": 50, "zu": "-y"}]']
    out, pr = [], []
    for i, a in enumerate(roh, 1):
        try:
            x, y, zu = float(a["x"]), float(a["y"]), str(a["zu"]).strip()
        except (KeyError, TypeError, ValueError):
            pr.append('anschlaege[%d]: braucht x, y und zu, z. B. {"x": 24, "y": 50, "zu": "-y"}' % i)
            continue
        if zu not in _ZU:
            pr.append("anschlaege[%d]: zu „%s“: erlaubt sind -x, +x, -y, +y (die Richtung, in die die Pratze drückt)"
                      % (i, zu))
            continue
        dx, dy = _ZU[zu]
        if dx:
            a0 = x if dx > 0 else x - ANSCHLAG_LANG
            r = (a0, y - ANSCHLAG_BREIT / 2, a0 + ANSCHLAG_LANG, y + ANSCHLAG_BREIT / 2)
        else:
            a0 = y if dy > 0 else y - ANSCHLAG_LANG
            r = (x - ANSCHLAG_BREIT / 2, a0, x + ANSCHLAG_BREIT / 2, a0 + ANSCHLAG_LANG)
        out.append({"nr": i, "x": x, "y": y, "zu": zu, "rechteck": [round(v, 3) for v in r], "hoehe": ANSCHLAG_HOEHE})
    return out, pr


def _schneidet(ax, ay, bx, by, x0, y0, x1, y1):
    """Does segment A–B hit the rectangle (Liang–Barsky)?"""
    t0, t1, dx, dy = 0.0, 1.0, bx - ax, by - ay
    for p, q in ((-dx, ax - x0), (dx, x1 - ax), (-dy, ay - y0), (dy, y1 - ay)):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            if t > t1:
                return False
            t0 = max(t0, t)
        else:
            if t < t0:
                return False
            t1 = min(t1, t)
    return t0 <= t1


def anschlaege_pruefen(info, liste, dicke, radien=None):
    """Does a move (cut, rapid, laser) with tool radius pass over a stop deeper than ANSCHLAG_FREI above the bed? → problems. radien: {T: radius}; unknown → ANSCHLAG_R. 4th axis: not checked (different zero point)."""
    if not liste or not dicke or info.get("dreh"):
        return []
    grenze = -float(dicke) + ANSCHLAG_FREI
    X, Y, Z, art, wz = info["_x"], info["_y"], info["_z"], info["_art"], info["_wz"]
    radien = radien or {}
    pr = []
    for a in liste:
        x0, y0, x1, y1 = a["rechteck"]
        tief = None
        for s in range(len(art)):
            z = min(Z[s], Z[s + 1])
            if z >= grenze or (tief is not None and z >= tief):
                continue
            r = 0.3 if art[s] == 2 else float(radien.get(int(wz[s]), ANSCHLAG_R))
            if _schneidet(X[s], Y[s], X[s + 1], Y[s + 1], x0 - r, y0 - r, x1 + r, y1 + r):
                tief = z
        if tief is not None:
            pr.append("Pratze %d (Anschlag an X %g / Y %g): der Fräser kommt darüber bis Z %.2f, über Anschlägen erst "
                      "ab Z %.2f (%g mm über dem Bett)" % (a["nr"], a["x"], a["y"], tief, grenze, ANSCHLAG_FREI))
    return pr


def _opfer(ds=()):
    """The spoilboard currently in place (daten/opferplatte.toml, MDF board 1), for the view. If a file of the setup requires a base (einrichten.json "unterlage"), the view shows that instead."""
    o = opferplatte.aktuell()
    for d in ds:
        try:
            v = opferplatte.verlangt((d.get("blatt") or {}).get("unterlage"))
        except ValueError:
            v = None
        if v:
            o = v["platte"]
            break
    return {k: o[k] for k in ("name", "dicke_mm", "masse_mm", "ecke_mm", "winkel_hoehe_mm") if k in o} if o else None


def plan(mid):
    m = mappen.mappe(mid)
    ordner = mappen.ordner_fuer(mid)
    st = _stock(m, m["dateien"])
    # Files in the 4th-axis chuck form their own group: otherwise they would inherit stops, clamps and bracket of the bed files on the same side, and "winkel ab" of a 4th-axis file would remove the L-bracket from the preceding bed file
    gruppen = {}
    for d in m["dateien"]:
        nc = ordner / "makera" / d["datei"]
        e = bahn.lesen(nc) if nc.is_file() else None
        ds, infos = gruppen.setdefault((d.get("aufspannung") or "-", bool(e and e.get("dreh"))), ([], []))
        ds.append(d)
        if e is not None:
            infos.append((d, e))
    out = []
    for (seite, dreh), (ds, infos) in gruppen.items():
        out.append(_im_futter(seite, infos, st, ds) if dreh else _aufspannung(seite, infos, st, m, ds))
    return {"mappe": mid, "titel": m["titel"], "stock": st, "aufspannungen": out,
            "hinweis": "" if st else "Stock-Maß unbekannt: aus dem Fräsbereich geschätzt."}


def _im_futter(seite, infos, st, ds):
    """4th-axis files of one side: workpiece in the chuck, no bed, no L-bracket, no clamps or stops. The app shows the DrehAnsicht for them (start.assistent → bilder.dreh_info); the fields here only give every reader of the plan the same shape."""
    return {"seite": seite, "dreh": True, "dateien": [d["datei"] for d, _ in infos],
            "stock": [float(x) for x in st[:3]] if st else [0.0, 0.0, 0.0],
            "pratzen": [], "ohne_pratzen": ["4. Achse: das Werkstück hängt im Futter"],
            "anschlaege": [], "anschlag_probleme": [],
            "halten": str(_feld(ds, "halten") or mappen.BLATT_DREH["halten"]),
            "ecke": [0.0, 0.0], "winkel_ab": True, "opferplatte": None, "eilgang_min_z": None,
            "raster": {"x0": 0.0, "y0": 0.0, "nx": 0, "ny": 0, "mm": RASTER, "bahn": ""}}


def _aufspannung(seite, infos, st, m, ds=()):
    # milling area, if no stock size is available
    xs = [v for _, e in infos for v in (e["g1_min"][0], e["g1_max"][0]) if v is not None]
    ys = [v for _, e in infos for v in (e["g1_min"][1], e["g1_max"][1]) if v is not None]
    L, B, T = st if st else (max(xs or [100]) + 5, max(ys or [100]) + 5, 10.0)
    ex, ey, ab, klebe = lage_von(ds)
    x0, y0 = ex - RAND, ey - RAND
    nx, ny = int(math.ceil((L + 2 * RAND) / RASTER)), int(math.ceil((B + 2 * RAND) / RASTER))
    bahn_feld = bytearray(nx * ny)          # 1 = cutter/laser (with radius), for display
    eil_min = [math.inf] * (nx * ny)        # lowest rapid move over the cell (Z relative to the top surface)
    laser = False
    radien = {}
    for d, e in infos:
        for w in d.get("werkzeuge", []):
            radien[int(w.get("t", 0))] = float(w.get("d") or 3.175) / 2
    for d, e in infos:
        X, Y, Z, art, wz = e["_x"], e["_y"], e["_z"], e["_art"], e["_wz"]
        for s in range(len(art)):
            k = art[s]
            ax, ay, az, bx, by, bz = X[s], Y[s], Z[s], X[s + 1], Y[s + 1], Z[s + 1]
            if k == 0:
                _strecke(eil_min, nx, ny, x0, y0, ax, ay, bx, by, min(az, bz))
                continue
            if k == 2:
                laser = True
            elif min(az, bz) > 0.2:
                continue                     # feed above the wood cuts nothing
            r = 0.3 if k == 2 else radien.get(int(wz[s]), 1.6)
            _stempeln(bahn_feld, nx, ny, x0, y0, ax, ay, bx, by, r)
    # exclusion area = path, widened by ABSTAND_BAHN (square: blocks more rather than less than needed, so it is safe)
    sperr = _aufweiten(bahn_feld, nx, ny, int(math.ceil(ABSTAND_BAHN / RASTER)))
    gruende = []
    if klebe:
        gruende.append("Laut Mappe nur Klebeband")
    if laser:
        gruende.append("Laser in dieser Aufspannung: nichts darf höher als 5 mm stehen (H07)")
    if T >= MAX_DICKE:
        gruende.append("Material %g mm: Pratzen nur unter 20 mm (H04)" % T)
    pratzen = [] if gruende else _pratzen_suchen(sperr, eil_min, nx, ny, x0, y0, L, B, ex, ey)
    if not gruende and not pratzen:
        gruende.append("Keine Stelle frei: überall Bahnen oder Eilgänge zu tief für Pratzen (H04)")
    tief = min((v for v in eil_min if v < math.inf), default=None)
    ans, ans_pr = anschlaege_lesen(_feld(ds, "anschlaege"))
    for d, e in infos:                       # every file of this setup must stay above the stops
        ans_pr += ["%s: %s" % (d["datei"], x) for x in anschlaege_pruefen(e, ans, T, {
            int(w.get("t", 0)): float(w.get("d") or 2 * ANSCHLAG_R) / 2 for w in d.get("werkzeuge", [])})]
    halten = ("Pratzen + Doppelklebeband" if pratzen else "Doppelklebeband vollflächig, Streifen stoßend (H03)")
    if ans:
        halten = "Doppelklebeband + %d Pratze%s flach als Anschl%s" % (len(ans), "n" if len(ans) > 1 else "",
                                                                       "äge" if len(ans) > 1 else "ag")
    return {"seite": seite, "dateien": [d["datei"] for d, _ in infos], "stock": [L, B, T],
            "pratzen": pratzen, "ohne_pratzen": gruende, "anschlaege": ans, "anschlag_probleme": ans_pr,
            "halten": halten,
            "ecke": [ex, ey], "winkel_ab": ab, "opferplatte": _opfer(ds),
            "eilgang_min_z": round(tief, 2) if tief is not None else None,
            "raster": {"x0": x0, "y0": y0, "nx": nx, "ny": ny, "mm": RASTER,
                       "bahn": base64.b64encode(bytes(bahn_feld)).decode("ascii")}}


_offsets_merk = {}


def _offsets(r):
    key = round(r, 1)
    if key not in _offsets_merk:
        n = int(math.ceil(r / RASTER))
        _offsets_merk[key] = [(di, dj) for dj in range(-n, n + 1) for di in range(-n, n + 1)
                              if (di * RASTER) ** 2 + (dj * RASTER) ** 2 <= (r + RASTER * 0.5) ** 2]
    return _offsets_merk[key]


def _punkte(ax, ay, bx, by):
    n = max(1, int(math.hypot(bx - ax, by - ay) / (RASTER * 0.5)) + 1)
    for q in range(n + 1):
        yield ax + (bx - ax) * q / n, ay + (by - ay) * q / n


def _stempeln(feld, nx, ny, x0, y0, ax, ay, bx, by, r):
    offs = _offsets(r)
    for px, py in _punkte(ax, ay, bx, by):
        ci, cj = int((px - x0) / RASTER), int((py - y0) / RASTER)
        for di, dj in offs:
            i, j = ci + di, cj + dj
            if 0 <= i < nx and 0 <= j < ny:
                feld[j * nx + i] = 1


def _strecke(eil_min, nx, ny, x0, y0, ax, ay, bx, by, z):
    for px, py in _punkte(ax, ay, bx, by):
        i, j = int((px - x0) / RASTER), int((py - y0) / RASTER)
        if 0 <= i < nx and 0 <= j < ny and z < eil_min[j * nx + i]:
            eil_min[j * nx + i] = z


def _aufweiten(feld, nx, ny, k):
    """Binary dilation with a (2k+1)² square, done separately over rows and columns via prefix sums."""
    zw = bytearray(nx * ny)
    for j in range(ny):
        pre = [0]
        for i in range(nx):
            pre.append(pre[-1] + feld[j * nx + i])
        for i in range(nx):
            if pre[min(nx, i + k + 1)] - pre[max(0, i - k)]:
                zw[j * nx + i] = 1
    out = bytearray(nx * ny)
    for i in range(nx):
        pre = [0]
        for j in range(ny):
            pre.append(pre[-1] + zw[j * nx + i])
        for j in range(ny):
            if pre[min(ny, j + k + 1)] - pre[max(0, j - k)]:
                out[j * nx + i] = 1
    return out


def _frei(sperr, eil_min, nx, ny, x0, y0, rx0, ry0, rx1, ry1, nur_eilgang=False):
    for j in range(max(0, int((ry0 - y0) / RASTER)), min(ny, int(math.ceil((ry1 - y0) / RASTER)))):
        for i in range(max(0, int((rx0 - x0) / RASTER)), min(nx, int(math.ceil((rx1 - x0) / RASTER)))):
            k = j * nx + i
            if (not nur_eilgang and sperr[k]) or eil_min[k] < PRATZE_HOEHE:
                return False
    return True


def _pratzen_suchen(sperr, eil_min, nx, ny, x0, y0, L, B, ex=0.0, ey=0.0):
    """Clamps at the rear and right edges (the L-bracket is at front and left, H05). Free spots per edge; up to two per edge are taken, as far apart as possible."""
    kanten = []
    hinten, rechts = [], []
    p = PRATZE_BREIT / 2 + 4
    while p <= L - PRATZE_BREIT / 2 - 4:
        auf = (ex + p - PRATZE_BREIT / 2, ey + B - PRATZE_AUF, ex + p + PRATZE_BREIT / 2, ey + B)
        aussen = (ex + p - PRATZE_BREIT / 2, ey + B, ex + p + PRATZE_BREIT / 2, ey + B + PRATZE_AUSSEN)
        if _frei(sperr, eil_min, nx, ny, x0, y0, *auf) and _frei(sperr, eil_min, nx, ny, x0, y0, *aussen, nur_eilgang=True):
            hinten.append(p)
        p += 4
    p = PRATZE_BREIT / 2 + 4
    while p <= B - PRATZE_BREIT / 2 - 4:
        auf = (ex + L - PRATZE_AUF, ey + p - PRATZE_BREIT / 2, ex + L, ey + p + PRATZE_BREIT / 2)
        aussen = (ex + L, ey + p - PRATZE_BREIT / 2, ex + L + PRATZE_AUSSEN, ey + p + PRATZE_BREIT / 2)
        if _frei(sperr, eil_min, nx, ny, x0, y0, *auf) and _frei(sperr, eil_min, nx, ny, x0, y0, *aussen, nur_eilgang=True):
            rechts.append(p)
        p += 4

    def zwei(liste):
        if not liste:
            return []
        if len(liste) == 1 or liste[-1] - liste[0] < PRATZE_BREIT * 2:
            return [liste[len(liste) // 2]]
        return [liste[0], liste[-1]]
    for q in zwei(hinten):
        kanten.append({"kante": "hinten", "x": ex + q - PRATZE_BREIT / 2, "y": ey + B - PRATZE_AUF, "breit": PRATZE_BREIT,
                       "tief": PRATZE_AUF + PRATZE_AUSSEN, "hoehe": PRATZE_HOEHE})
    for q in zwei(rechts):
        kanten.append({"kante": "rechts", "x": ex + L - PRATZE_AUF, "y": ey + q - PRATZE_BREIT / 2, "breit": PRATZE_AUF + PRATZE_AUSSEN,
                       "tief": PRATZE_BREIT, "hoehe": PRATZE_HOEHE})
    for n, k in enumerate(kanten, 1):
        k["nr"] = n
    return kanten

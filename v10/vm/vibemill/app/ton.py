# -*- coding: utf-8 -*-
"""🎤 Microphone during time-lapse: compare what is heard with the contact expected from the G-code, even if the match is not perfect. This first runs as a test on one project and may later be offered for all jobs in time-lapse mode. Reason: a job once ran for two hours with a broken tip cutting air, and only a human ear noticed.

First stage = test: only record and compare, no warning, no halt.
- The iPad (📷 time-lapse, switch 🎤) records NOTHING. Every 100 ms it sends features: level (RMS, dB) and band energies (dB), plus the time, bundled with the images.
- The server assigns each sample to the program line (mill status every 0.5 s, carvera.zeilen_verlauf, linear in between) and stores them per run: CNC\\\\_zeitraffer\\\\<folder>\\\\ton\\\\<file>__<start>.jsonl.
- Expectation per line: `<file stem>.eingriff.json` ({"version": 1, "quelle": …, "zeilen": [[nr, mm3, kontakt], …]}) in the `eingriff/` directory of the folder or its job folder (quelle). Later generated generally from app/abtrag.py.
- vergleich(): per window (10 s) the share of "contact expected" and mean levels; per band the difference contact minus air and the correlation. The app shows this as an "expected vs. heard" curve.
"""
import bisect
import json
import math
import re
import time
from pathlib import Path

from .. import pfade
from . import mappen

MAX_PROBEN = 2000               # per bundle (5 s × 10/s, generous)
FENSTER_S = 10.0


def _stamm(datei):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", (datei or "").rsplit(".", 1)[0])[:60] or "job"


def _ordner(mid):
    from . import zeitraffer
    return zeitraffer.ordner(mid) / "ton"


def _lauf_beginn():
    from . import lauf
    t = lauf._z.get("gestartet_um") or lauf._z.get("anker_wand") or time.time()
    return time.strftime("%Y%m%d-%H%M", time.localtime(float(t)))


def zeile_zu(t, verlauf):
    """Program line at time t (s) from [(time, line), …] (ascending), linear in between; None outside."""
    if not verlauf:
        return None
    zeiten = [v[0] for v in verlauf]
    i = bisect.bisect_right(zeiten, t)
    if i == 0:
        return None if zeiten[0] - t > 1.0 else verlauf[0][1]
    if i == len(verlauf):
        return verlauf[-1][1] if t - zeiten[-1] <= 1.0 else None
    (t0, z0), (t1, z1) = verlauf[i - 1], verlauf[i]
    if t1 - t0 > 5.0 or z1 < z0:
        return z0
    return int(round(z0 + (z1 - z0) * (t - t0) / (t1 - t0)))


def speichern(mid, datei, daten):
    """Ein Bündel Proben ablegen. daten = {"baender": [Namen], "proben": [[t_ms, rms_db, b0_db, …], …]}."""
    from . import carvera, zeitraffer
    proben = (daten or {}).get("proben") or []
    baender = [str(b)[:16] for b in (daten or {}).get("baender") or []][:12]
    if not isinstance(proben, list) or len(proben) > MAX_PROBEN:
        raise ValueError("zu viele oder keine Proben")
    v = carvera.VERBINDUNG
    verlauf = list(getattr(v, "zeilen_verlauf", None) or []) if v is not None else []
    pause = zeitraffer.steht()
    o = _ordner(mid)
    o.mkdir(parents=True, exist_ok=True)
    p = o / ("%s__%s.jsonl" % (_stamm(datei), _lauf_beginn()))
    neu = not p.exists()
    n = 0
    with open(p, "a", encoding="utf-8") as f:
        if neu:
            f.write(json.dumps({"kopf": 1, "mappe": mid, "datei": datei, "baender": baender,
                                "felder": ["t", "zeile", "pause", "rms"] + baender}, ensure_ascii=False) + "\n")
        for pr in proben:
            if not isinstance(pr, (list, tuple)) or len(pr) < 2:
                continue
            t = float(pr[0]) / 1000.0
            werte = [None if x is None else round(float(x), 1) for x in pr[1:2 + len(baender)]]
            f.write(json.dumps([round(t, 3), zeile_zu(t, verlauf), 1 if pause else 0] + werte) + "\n")
            n += 1
    return {"ok": True, "proben": n, "datei": p.name}


def _erwartung_pfad(mid, datei):
    name = _stamm(datei) + ".eingriff.json"
    kandidaten = [mappen.ordner_fuer(mid) / "eingriff" / name]
    a = mappen._lies_json(mappen.ordner_fuer(mid) / "auftrag.json") or {}
    q = str(a.get("quelle") or "").replace("\\", "/")
    if "/Projects/" in q:
        kandidaten.append(pfade.PROJECTS / q.split("/Projects/", 1)[1] / "eingriff" / name)
    return next((k for k in kandidaten if k.exists()), None)


def erwartung(mid, datei):
    """(zeilen aufsteigend, kontakt je Zeile, mm3 je Zeile, Pfad) oder None."""
    p = _erwartung_pfad(mid, datei)
    if p is None:
        return None
    d = json.loads(p.read_text(encoding="utf-8"))
    z = sorted((int(r[0]), float(r[1] or 0.0), int(r[2] or 0)) for r in d.get("zeilen") or [])
    return [r[0] for r in z], [r[2] for r in z], [r[1] for r in z], str(p)


def _letzte_datei(mid, datei):
    o = _ordner(mid)
    ds = sorted(o.glob("%s__*.jsonl" % _stamm(datei))) if o.exists() else []
    return ds[-1] if ds else None


def _korrelation(a, b):
    n = len(a)
    if n < 3:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 0 or vb <= 0:
        return None
    return round(sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb), 3)


def vergleich(mid, datei, fenster_s=FENSTER_S, pfad=None):
    """Expected vs. heard for the latest run of this file. Windows: [t_rel_s, line, contact_share, {band: db}]."""
    p = Path(pfad) if pfad else _letzte_datei(mid, datei)
    if p is None or not p.exists():
        return {"ok": False, "grund": "noch keine Tonproben"}
    kopf, proben = None, []
    for zeile in open(p, encoding="utf-8"):
        try:
            r = json.loads(zeile)
        except ValueError:
            continue
        if isinstance(r, dict):
            kopf = r
        elif r[1] is not None and not r[2]:
            proben.append(r)
    if not kopf or not proben:
        return {"ok": False, "grund": "keine Proben mit Programmzeile"}
    namen = ["rms"] + kopf["baender"]
    e = erwartung(mid, datei)
    out = {"ok": True, "datei": p.name, "proben": len(proben), "baender": namen, "erwartung": e[3] if e else None,
           "zeilen": [min(r[1] for r in proben), max(r[1] for r in proben)], "fenster": []}
    t0 = proben[0][0]
    fen = {}
    for r in proben:
        k = None
        if e:
            i = bisect.bisect_right(e[0], r[1]) - 1
            if i >= 0 and r[1] - e[0][i] < 50:           # only near a G1 line of the expectation
                k = e[1][i]
        w = fen.setdefault(int((r[0] - t0) // fenster_s), {"z": r[1], "k": [], "w": [[] for _ in namen]})
        if k is not None:
            w["k"].append(k)
        for j, x in enumerate(r[3:3 + len(namen)]):
            if x is not None and x > -200:
                w["w"][j].append(x)
    for i in sorted(fen):
        w = fen[i]
        anteil = round(sum(w["k"]) / len(w["k"]), 3) if w["k"] else None
        out["fenster"].append([round(i * fenster_s, 1), w["z"], anteil,
                               {n: (round(sum(v) / len(v), 1) if v else None) for n, v in zip(namen, w["w"])}])
    if e:
        trennung = {}
        for n in namen:
            kon = [f[3][n] for f in out["fenster"] if f[2] is not None and f[2] >= 0.9 and f[3][n] is not None]
            luft = [f[3][n] for f in out["fenster"] if f[2] is not None and f[2] <= 0.1 and f[3][n] is not None]
            paar = [(f[2], f[3][n]) for f in out["fenster"] if f[2] is not None and f[3][n] is not None]
            trennung[n] = {"kontakt_db": round(sum(kon) / len(kon), 1) if kon else None,
                           "luft_db": round(sum(luft) / len(luft), 1) if luft else None,
                           "diff_db": round(sum(kon) / len(kon) - sum(luft) / len(luft), 1) if kon and luft else None,
                           "r": _korrelation([a for a, _ in paar], [b for _, b in paar]),
                           "fenster_kontakt": len(kon), "fenster_luft": len(luft)}
        out["trennung"] = trennung
        gut = [n for n in namen if trennung[n]["r"] is not None]
        out["bestes_band"] = max(gut, key=lambda n: trennung[n]["r"]) if gut else None
    return out

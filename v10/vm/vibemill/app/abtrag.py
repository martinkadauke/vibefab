# -*- coding: utf-8 -*-
"""Material removal across the jobs of one setup for the 3D preview. The preview of a job starts with the end state of the previous job, so the start of job 5 shows what job 4 removed. This applies to all jobs.

The preview is computed in the browser (static/sim.js): a height field over the board, voxels in the blank for the 4th axis. Previously every job started with a full blank. Now job N starts with the end state of job N−1 of the same setup. The browser computes the end state (once, then it is stored here) and stores it with PUT; the server computes nothing.

Chain = the earlier jobs of the same setup: same side (aufspannung), both in the chuck (4th axis) or both on the bed, with .nc. External jobs and placeholders without .nc remove nothing. Side B after side A starts full again: a height field from above cannot show what was removed from below.

Key per job = hash over the compute version (VERSION), side, blank, and for each job of the chain up to here: SHA of the file, tools (diameter, shape), stock and Z offset. If anything before changes, the key changes and the browser recomputes. The 4th-axis blank is the envelope over ALL jobs of the setup, so every job has the same voxel grid.
"""
import hashlib
import json
import os
import re
import time

from . import bahn, mappen

VERSION = 1                     # Version of sim.js (stamping, grid): increase when the computation changes
MAGIC = b"VMAB"
GROESSTE = 64 * 1024 * 1024     # one state: height field ~1 MB, voxels ~1–3 MB; more means it is broken
BEHALTEN = 80                   # keep the newest states per folder
_SCHLUESSEL = re.compile(r"^[0-9a-f]{32}$")


def ordner(mid):
    return mappen.APP_DATEN / "abtrag" / hashlib.sha1(mid.encode("utf-8")).hexdigest()[:16]


def _info(mid, datei):
    nc = mappen.ordner_fuer(mid) / "makera" / datei
    return bahn.lesen(nc) if nc.is_file() else None


def _gruppen(mid):
    """Per file with .nc: (group, info). Group = (side, in chuck?) as in aufspannen.plan."""
    m = mappen.mappe(mid)
    out = []
    for d in m["dateien"]:
        info = _info(mid, d["datei"])
        if info is None:
            continue
        out.append((d, info, (d.get("aufspannung") or "-", bool(info.get("dreh")))))
    return m, out


def _huelle(infos):
    """Blank of the 4th axis over all jobs of the setup (estimated per job from the toolpath, bahn._rohling_dreh)."""
    rs = [i.get("rohling_dreh") for i in infos if i.get("rohling_dreh")]
    if not rs:
        return None
    return {"x_von": min(r["x_von"] for r in rs), "x_bis": max(r["x_bis"] for r in rs),
            "halb_y": max(r["halb_y"] for r in rs), "halb_z": max(r["halb_z"] for r in rs)}


def _versatz(d):
    """Z0 of this job within the frame of the first probing (einrichten.json z0_flaeche)."""
    zf = (d.get("blatt") or {}).get("z0_flaeche")
    try:
        return float(zf["z"]) if isinstance(zf, dict) and zf.get("z") is not None else None
    except (TypeError, ValueError):
        return None


def _werkzeuge(d):
    # "kegel2": sim.js computes the conical ball end mill with its real angle. Only these states are recomputed by the browser; all others keep their key.
    return [[int(w.get("t", 0)), w.get("d"), w.get("typ"), w.get("winkel"), w.get("spitze")]
            + (["kegel2"] if w.get("typ") == "kugel_konisch" and w.get("winkel") else [])
            for w in d.get("werkzeuge") or []]


def ketten(mid):
    """Alle Ketten einer Mappe: {datei: {gruppe, dreh, rohling, dz, schluessel, vorher: [datei …]}}."""
    m, alle = _gruppen(mid)
    nach_gruppe = {}
    for d, info, g in alle:
        nach_gruppe.setdefault(g, []).append((d, info))
    out = {}
    for (seite, dreh), liste in nach_gruppe.items():
        liste.sort(key=lambda x: x[0]["nr"])
        roh = _huelle([i for _, i in liste]) if dreh else None
        h = hashlib.sha256(json.dumps({"v": VERSION, "mappe": mid, "seite": seite, "dreh": dreh, "rohling": roh},
                                      sort_keys=True).encode("utf-8"))
        dz, bisher = 0.0, []
        for d, _ in liste:
            v = _versatz(d)
            if v is not None and not dreh:
                dz = v                                   # applies from here on to the following jobs (they take over Z0)
            blatt = d.get("blatt") or {}
            h.update(json.dumps([d.get("sha256") or d["datei"], _werkzeuge(d), blatt.get("stock") or m.get("stock"),
                                 blatt.get("stock_ecke"), round(dz, 3)], sort_keys=True, default=str).encode("utf-8"))
            out[d["datei"]] = {"nr": d["nr"], "seite": seite, "dreh": dreh, "rohling": roh, "dz": round(dz, 3),
                               "schluessel": h.hexdigest()[:32], "vorher": list(bisher)}
            bisher.append(d["datei"])
    return out


def kette(mid, datei):
    """For the preview of `datei`: the earlier jobs with their key and whether their end state is already stored here."""
    k = ketten(mid)
    if datei not in k:
        raise KeyError(datei)
    ich = k[datei]
    o = ordner(mid)
    da = lambda s: (o / (s + ".bin")).is_file()          # noqa: E731
    return {"datei": datei, "seite": ich["seite"], "dreh": ich["dreh"], "rohling": ich["rohling"], "dz": ich["dz"],
            "schluessel": ich["schluessel"], "da": da(ich["schluessel"]),
            "vorher": [{"datei": v, "nr": k[v]["nr"], "dz": k[v]["dz"], "schluessel": k[v]["schluessel"],
                        "da": da(k[v]["schluessel"])} for v in ich["vorher"]]}


def pfad(mid, schluessel):
    if not _SCHLUESSEL.match(schluessel or ""):
        return None
    p = ordner(mid) / (schluessel + ".bin")
    return p if p.is_file() else None


def ablegen(mid, schluessel, daten):
    """Store an end state from the browser. Only keys that exist in this folder, and only the own format."""
    if not _SCHLUESSEL.match(schluessel or ""):
        raise ValueError("Schlüssel ungültig")
    if not daten or len(daten) > GROESSTE or daten[:4] != MAGIC:
        raise ValueError("kein Abtrag-Stand")
    if schluessel not in {v["schluessel"] for v in ketten(mid).values()}:
        raise ValueError("Schlüssel passt zu keinem Job dieser Mappe (Datei geändert?)")
    o = ordner(mid)
    o.mkdir(parents=True, exist_ok=True)
    ziel = o / (schluessel + ".bin")
    tmp = o / (schluessel + ".%d.tmp" % os.getpid())
    tmp.write_bytes(daten)
    os.replace(tmp, ziel)
    _aufraeumen(o)
    return {"ok": True, "bytes": len(daten)}


def _aufraeumen(o):
    try:
        alle = sorted(o.glob("*.bin"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return
    for p in alle[BEHALTEN:]:
        try:
            p.unlink()
        except OSError:
            pass
    jetzt = time.time()
    for p in o.glob("*.tmp"):
        try:
            if jetzt - p.stat().st_mtime > 3600:
                p.unlink()
        except OSError:
            pass


def kopf(daten):
    """Header of a stored state (for tests and debugging)."""
    n = int.from_bytes(daten[4:8], "little")
    return json.loads(daten[8:8 + n].decode("utf-8"))


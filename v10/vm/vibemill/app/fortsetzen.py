# -*- coding: utf-8 -*-
"""⏯ Resume from checkpoint, so that after a break at 50% the first half need not be milled again in the air to finish the rest.

The file carries checkpoints as a comment `(KP n A=… X=… Y=… Z=… …)`, each directly after a G0 line and directly after each re-measure block (M491). The firmware cannot play from line N (Player.cpp: `play` only knows file and -v; `goto N` only in suspend and without modal state), so the planning session builds a remainder file from the KP (cam/rest_ab_kp.py) – vibemill says from which one:
- Breakage (tool breakage guard): the first KP AFTER the last good re-measure. Before that the cutter was demonstrably intact; what came after is suspect, because it broke at some point before the next measurement.
- Other stop: the last KP before the last reported program line (the mill reports the line of the motion block currently executing).
"""
import re

from . import carvera, mappen

_KP = re.compile(r"\(\s*KP\s+(\d+)([^)]*)\)", re.I)
_WERT = re.compile(r"\b([AXYZt])\s*=\s*(-?[\d.]+)")
_merk = {}


def kps(pfad):
    """[{n, zeile, A, X, Y, Z, …}] from the KP comments of the file (cached per file version)."""
    st = pfad.stat()
    schl = (str(pfad), st.st_mtime, st.st_size)
    if _merk.get("schl") == schl:
        return _merk["kps"]
    out = []
    with open(pfad, encoding="utf-8", errors="replace") as f:
        for nr, zeile in enumerate(f, 1):
            if "KP" not in zeile and "kp" not in zeile:
                continue
            m = _KP.search(zeile)
            if not m:
                continue
            k = {"n": int(m.group(1)), "zeile": nr}
            for a, w in _WERT.findall(m.group(2)):
                k[a] = float(w)
            out.append(k)
    _merk.update(schl=schl, kps=out)
    return out


def stelle(mid, datei):
    from . import lauf
    liste = kps(mappen.nc_pfad(mid, datei))
    v = carvera.VERBINDUNG
    mess = v.laengen_messungen(mid, datei) if v is not None and hasattr(v, "laengen_messungen") else []
    gut = [x for x in mess if x.get("art") in ("erst", "gleich", "hinweis", "aufbau", "verschleiss") and x.get("zeile")]
    f = lauf._z.get("fortschritt") or {}
    letzte = int(f["zeile"]) if f.get("mappe") == mid and f.get("datei") == datei and f.get("zeile") else None
    r = {"mappe": mid, "datei": datei, "kps": len(liste), "letzte_zeile": letzte,
         "letzte_gute_messung": gut[-1] if gut else None, "messungen": mess[-40:]}
    if gut:
        n = int(gut[-1]["zeile"])
        r["nach_guter_messung"] = next((k for k in liste if k["zeile"] > n), None)
    if letzte:
        vor = [k for k in liste if k["zeile"] <= letzte]
        r["vor_letzter_zeile"] = vor[-1] if vor else None
    bruch = any(x.get("art") == "kuerzer" for x in mess)
    r["empfehlung"] = r.get("nach_guter_messung") if bruch else (r.get("vor_letzter_zeile") or r.get("nach_guter_messung"))
    r["warum"] = ("Bruch erkannt: ab dem ersten KP nach der letzten guten Nachmessung" if bruch else
                  "kein Bruch erkannt: ab dem letzten KP vor der zuletzt gemeldeten Zeile")
    return r

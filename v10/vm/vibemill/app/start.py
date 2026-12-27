# -*- coding: utf-8 -*-
"""The jobs of a folder in sequence: what comes next, and the "Start job" wizard.

A project often has several jobs. The user wants to be notified when a job is finished and told what comes next, and after the first job to click "Start job" directly and be guided through the setup with the Makera app. Decisions:
- A job is a file of the folder (01_, 02_ ...).
- The notification goes through the app and Home Assistant (Telegram is switched off: archiv.TELEGRAM_SENDEN).
- The wizard guides step by step.

Note: vibemill is meant to replace the Makera app later. Therefore every step has an `art` (werkstueck, werkzeug, laser, datei, stock, origin, zprobe, leveling, start). Today the step says what to tap in the Makera app; later vibemill can run the same step itself at the mill (select file, set origin, probe, start) without changing the flow.
"""
import json
import time

from . import archiv, bahn, mappen

_auftraege = {}          # Folder -> (time, auftrag.json); the watcher asks for the job order every 5 s
_MERKEN_S = 60


def _auftrag(mid):
    z, a = _auftraege.get(mid, (0.0, None))
    if a is None or time.time() - z > _MERKEN_S:
        a = json.loads((mappen.ordner_fuer(mid) / "auftrag.json").read_text(encoding="utf-8"))
        _auftraege[mid] = (time.time(), a)
    return a


def _wz_text(a, T):
    for b in a.get("bits", []):
        if int(b.get("t", -1)) == int(T):
            return "T%d %s, %s Dose" % (int(T), b.get("name") or b.get("beschriftung", ""), (b.get("dose") or "?").upper())
    return "T%d" % int(T)


def jobs(mid):
    """[{nr, datei, werkzeuge, laufzeit_min}] in the order of the folder."""
    a = _auftrag(mid)
    return [{"nr": i + 1, "datei": d["datei"], "werkzeuge": d.get("werkzeuge", []), "laufzeit_min": d.get("laufzeit_min"),
             "werkzeug_text": ", ".join(_wz_text(a, t) for t in d.get("werkzeuge", [])) or "kein Fräser (Laser?)"}
            for i, d in enumerate(a.get("dateien", []))]


def stelle(mid, datei):
    """(job of this file, next job or None, number of jobs). If the folder is missing: (None, None, 0)."""
    try:
        js = jobs(mid)
    except (KeyError, OSError, ValueError):
        return None, None, 0
    for i, j in enumerate(js):
        if j["datei"] == datei:
            return j, (js[i + 1] if i + 1 < len(js) else None), len(js)
    return None, None, len(js)


def assistent(mid, datei, offen=None):
    """The steps of "Start job" for this file, from the setup sheet of the folder. offen: assigned open runs
    (for "already milled", see mappen.gefraest)."""
    m = mappen.mappe(mid, offen)
    ds = m["dateien"]
    d = next((x for x in ds if x["datei"] == datei), None)
    if d is None:
        raise KeyError(datei)
    vorher = ds[d["nr"] - 2] if d["nr"] > 1 else None
    nachher = ds[d["nr"]] if d["nr"] < len(ds) else None
    b = d.get("blatt") or {}
    st = b.get("stock") or m.get("stock")
    stock = " × ".join(("%g" % x).replace(".", ",") for x in st) + " mm" if st else "siehe Anleitung"
    schritte = []

    werkstueck = ["Material: %s" % (m.get("material") or "–"), "Stock: %s" % stock]
    if b.get("winkel"):
        werkstueck.append("L-Winkel: %s" % b["winkel"])
    hinweis = ""
    kurz = []                # the same in short for the start page (without file names and mount text)
    if vorher:
        if (vorher.get("blatt") or {}).get("danach"):
            kurz.append(vorher["blatt"]["danach"])
        if d.get("aufspannung") not in ("-", None) and d.get("aufspannung") != vorher.get("aufspannung"):
            gleich = str(d["aufspannung"])[:1] == str(vorher.get("aufspannung") or "")[:1]      # A, A2, A3: dieselbe Seite, neu aufgelegt
            kurz.append("Brett neu aufgelegt" if gleich else "Umspannen: Seite %s nach oben" % d["aufspannung"])
        if (vorher.get("blatt") or {}).get("danach"):
            hinweis = "Nach Job %d (%s): %s" % (vorher["nr"], vorher["datei"], vorher["blatt"]["danach"])
        if d.get("aufspannung") not in ("-", None) and d.get("aufspannung") != vorher.get("aufspannung"):
            gleich = str(d["aufspannung"])[:1] == str(vorher.get("aufspannung") or "")[:1]
            hinweis = (hinweis + "\n" if hinweis else "") + ("Das Brett liegt neu auf, dieselbe Seite oben." if gleich else "UMSPANNEN: jetzt Seite %s nach oben (vorher Seite %s)." % (
                d["aufspannung"], vorher.get("aufspannung")))
    elif d.get("aufspannung") not in ("-", None):
        werkstueck.append("Seite %s nach oben" % str(d["aufspannung"])[:1])
    if d.get("fassung") and m.get("fassung"):
        hinweis = (hinweis + "\n" if hinweis else "") + "%s in Fassung %d (seit %s)." % (
            "Neue Datei" if d["fassung"] == "neu" else "Diese Datei ist geändert", m["fassung"]["nr"], m["fassung"]["seit"])
    schritte.append({"art": "werkstueck", "titel": "Werkstück", "punkte": werkstueck, "hinweis": hinweis})

    # Tools in the order of the file (change events; M321 = laser module, 8888). A file can begin with the laser, but the wizard used to have T1 inserted first.
    reihe = []
    for e in d.get("ereignisse", []):
        if e.get("art") == "wechsel" and (not reihe or reihe[-1] != e["T"]):
            reihe.append(int(e["T"]))
    if not reihe:
        reihe = [int(w["t"]) for w in d.get("werkzeuge", [])]
    # The mill itself queries the probe and tools, and the alarm in vibemill reports every change. Therefore no separate step here anymore.

    auf_karte = archiv._hochgeladen_auf(d.get("sha256", "")) if d.get("sha256") else ""
    schritte.append({"art": "datei", "titel": "Datei auf der Fräse wählen", "auf_karte": auf_karte,
                     "punkte": ["In der Makera-App: File Storage → %s → Select" % d["pfad_karte"]],
                     "hinweis": "" if auf_karte else ("Diese Fassung liegt noch nicht auf der Fräse." if d.get("fassung")
                                                      else "Laut Protokoll noch nicht hochgeladen (oder per Studio).")})
    for art, titel, wert in (("stock", "Set Stock", stock), ("origin", "Set Origin", b.get("origin")),
                             ("zprobe", "Z antasten", b.get("z_probe")), ("leveling", "Leveling", b.get("leveling"))):
        schritte.append({"art": art, "titel": titel, "punkte": [wert or "siehe Anleitung"], "hinweis": ""})
    lz = b.get("laufzeit_min") or d.get("laufzeit_min_modell")
    schritte.append({"art": "start", "titel": "Start", "punkte": [
        "In der Makera-App ▶ Start.",
        "Dann hier „Gestartet“ tippen; Home Assistant merkt den Start sonst auch selbst.",
        "Tipp: Makera-App danach trennen, dann läuft vibemill zeilengenau mit."]
        + (["Laufzeit etwa %d min." % round(lz)] if lz else []),
        # If vibemill is connected to the mill, vibemill starts the job itself (stage 2); the Makera app stays closed
        "punkte_steuernd": ["vibemill stellt Nullpunkt und Z-Antasten selbst ein und startet die Datei; die "
                            "Makera-App bleibt zu."] + (["Laufzeit etwa %d min." % round(lz)] if lz else []),
        "hinweis": ""})
    # 3D probe: what to note during setup (remove the L-bracket ...), also without a connection to the mill
    hinweise_3d = []
    # 4th axis: blank on the rotary axis and chuck instead of a board in the L-bracket (bilder.dreh_info)
    dreh = None
    try:
        e = bahn.lesen(mappen.nc_pfad(mid, datei))
        if e.get("dreh"):
            from . import bilder
            dreh = bilder.dreh_info(e)
    except (KeyError, OSError, ValueError):
        dreh = None
    if b.get("taster_3d"):
        from . import steuerung                                   # erst hier: steuerung → lauf → start
        hinweise_3d = steuerung.taster_3d_plan(b["taster_3d"], st)["hinweise"]
    # One page instead of a step wizard: the values individually, the app shows them briefly
    return {"mappe": mid, "titel": m["titel"], "nr": d["nr"], "gesamt": len(ds), "datei": datei, "stock": st,
            "material": m.get("material") or "", "winkel": b.get("winkel") or "", "hinweis": hinweis,
            "hinweise": kurz, "fassung": d.get("fassung"), "gefraest": d.get("gefraest"),
            "seite": str(d.get("aufspannung"))[:1] if d.get("aufspannung") not in ("-", None) else "",
            "auf_karte": auf_karte, "laufzeit_min": lz, "laser": bahn.LASER_T in reihe,
            "makera": {"pfad": d["pfad_karte"], "origin": b.get("origin") or "", "z_probe": b.get("z_probe") or "",
                       "leveling": b.get("leveling") or ""},
            "ablauf": d.get("ablauf", []), "reihe": reihe, "werkzeuge": d.get("werkzeuge", []),
            "leveling": not str(b.get("leveling") or "").lower().startswith("aus"),
            "anleitung_html": d.get("anleitung_html", ""), "schritte": schritte,
            "taster_3d": b.get("taster_3d") or None, "hinweise_3d": hinweise_3d, "dreh": dreh,             # einrichten.json: probe the corner with the 3D probe
            "naechster": {"nr": nachher["nr"], "datei": nachher["datei"]} if nachher else None}

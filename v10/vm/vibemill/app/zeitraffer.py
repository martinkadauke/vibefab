# -*- coding: utf-8 -*-
"""Time-lapse with a second camera (a tablet is a much better camera than the Makera cam, so the whole job is filmed from start to end and saved automatically).

The app page 📷 Zeitraffer runs on the device with the camera (a tablet, Safari over https, otherwise Safari does not release the camera). While a job runs in vibemill (started/running), it sends a JPEG every few seconds. While the mill stands still (⏸, M600 dust-extraction stop, tool change), the server stores no image, even from an old page that was not reloaded (otherwise a pause overnight produced thousands of stills).
Images are stored per folder on the NAS: CNC\\\\_zeitraffer\\\\<folder>\\\\bilder\\\\<time>__<file>.jpg. All jobs of a folder make one film. "🎬 Film" renders it with ffmpeg (in the container) to CNC\\\\_zeitraffer\\\\<folder>\\\\Zeitraffer_<folder>.mp4, about FILM_S long (24-60 frames/s).

Image gap (e.g. the tablet screen went off and no images arrived for hours, so milling is missing from the film): if the folder already receives images and the mill cuts longer than LUECKE_S without a new image, vibemill reports it once per gap via Telegram and as a banner ("📷 no images since HH:MM - wake the tablet"); when one arrives again: "📷 back". Counting happens only while the mill is really cutting (state Run), never during ⏸, M600 or a change.
"""
import os
import re
import subprocess
import threading
import time

from .. import hochladen, pfade
from . import mappen

ZIEL = pfade.CNC / "_zeitraffer"
MAX_BYTES = 6_000_000           # one image
FILM_S = 120.0                  # target length of the film
FPS_MIN, FPS_MAX = 24, 60
# longer side at most 1920, landscape or portrait (e.g. 1080 × 1920 for a tablet standing upright); even dimensions for x264
SKALIEREN = ("scale='if(gte(iw,ih),min(1920,iw),-2)':'if(gte(iw,ih),-2,min(1920,ih))'")
LUECKE_S = 60.0                 # cutting this long without an image = gap (the tablet sends one every 5 s)
_lock = threading.Lock()
_filme = {}                     # Mappe → {laeuft, fehler, seit, datei}
_wlock = threading.Lock()
# Gap watcher: folder of the run, time of the last image, since when cutting has been uninterrupted, open gap, most recently closed gap ("back")
_wacht = {"mappe": None, "letzt": None, "aktiv_seit": None, "luecke": None, "zurueck": None}


def ordner(mid):
    a = mappen._lies_json(mappen.ordner_fuer(mid) / "auftrag.json") or {}
    return ZIEL / hochladen.ordnername(a.get("name") or mid.rsplit("/", 1)[-1])


def steht():
    """Is the mill standing still (run "pause" or the mill reports pause/suspend)? Then no image goes into the film."""
    from . import lauf
    return lauf._z.get("status") == "pause" or bool(lauf._pausiert())


def bild_speichern(mid, datei, daten):
    """Store one JPEG from the camera. Returns the number of images in this folder (discarded while the mill stands still, pause=True)."""
    if not daten or len(daten) > MAX_BYTES or daten[:2] != b"\xff\xd8":
        raise ValueError("kein JPEG (oder größer als %d MB)" % (MAX_BYTES // 1_000_000))
    if steht():
        return {"ok": True, "pause": True, "bilder": None}
    stamm = re.sub(r"[^A-Za-z0-9_-]+", "_", (datei or "").rsplit(".", 1)[0])[:60] or "job"
    b = ordner(mid) / "bilder"
    b.mkdir(parents=True, exist_ok=True)
    t = time.time()
    name = "%s-%03d__%s.jpg" % (time.strftime("%Y%m%d-%H%M%S", time.localtime(t)), int(t * 1000) % 1000, stamm)
    tmp = b / (name + ".teil")
    tmp.write_bytes(daten)
    tmp.replace(b / name)
    _bild_da(mid, t)
    return {"ok": True, "bilder": sum(1 for _ in b.glob("*.jpg"))}


def _zeit_aus_name(name):
    try:
        return time.mktime(time.strptime(name[:15], "%Y%m%d-%H%M%S"))
    except (ValueError, OverflowError):
        return None


def _letztes_auf_platte(mid):
    """Time of the newest image of the folder on the NAS (otherwise the watcher knows nothing after a restart)."""
    try:
        with os.scandir(ordner(mid) / "bilder") as it:
            neu = max((e.name for e in it if e.name.endswith(".jpg")), default=None)
    except (OSError, KeyError, ValueError):
        return None
    return _zeit_aus_name(neu) if neu else None


def _bild_da(mid, t):
    with _wlock:
        w = _wacht
        if w["mappe"] != mid:
            return                                  # Image of another folder: the watcher only sees the run
        if w["luecke"]:
            w["zurueck"] = {"seit": w["luecke"]["seit"], "bis": t}
            w["luecke"] = None
        w["letzt"] = t


def fraest():
    """Is the mill really cutting (state Run)? Without a fresh status: as long as it does not report pause."""
    from . import carvera, lauf
    v = carvera.VERBINDUNG
    if v is not None and v.frisch(10.0):
        return (v.status or {}).get("zustand_roh") == "Run"
    return not lauf._pausiert()


def wachen(jetzt=None):
    """One round of the gap watcher (lauf.Waechter, about every second). Returns stand_luecke()."""
    from . import lauf
    jetzt = time.time() if jetzt is None else jetzt
    mid, status = lauf._z.get("mappe") or "", lauf._z.get("status")
    if mid != _wacht["mappe"]:
        letzt = _letztes_auf_platte(mid) if mid else None       # NAS: outside the lock
        with _wlock:
            _wacht.update(mappe=mid, letzt=letzt, aktiv_seit=None, luecke=None, zurueck=None)
    aktiv = status == "laeuft" and fraest()
    with _wlock:
        w = _wacht
        if not aktiv:
            w["aktiv_seit"] = None                  # ⏸/M600/change/job off: the clock stops, an open gap stays
        else:
            if w["aktiv_seit"] is None:
                w["aktiv_seit"] = jetzt
            # only if the folder has already received images (otherwise nobody is filming); counted from the last image or the restart after a pause, whichever was later
            if w["letzt"] and not w["luecke"] and jetzt - max(w["letzt"], w["aktiv_seit"]) > LUECKE_S:
                w["luecke"] = {"seit": w["letzt"]}
    return stand_luecke()


def stand_luecke():
    """{"luecke": {seit, text} or None, "zurueck": {seit, bis, text} or None} for banner and Telegram."""
    with _wlock:
        lu, zu = _wacht["luecke"], _wacht["zurueck"]
        uhr = lambda t: time.strftime("%H:%M", time.localtime(t))  # noqa: E731
        return {"mappe": _wacht["mappe"],
                "luecke": dict(lu, text="📷 Zeitraffer: seit %s keine Bilder – iPad wecken" % uhr(lu["seit"])) if lu else None,
                "zurueck": dict(zu, text="📷 Zeitraffer wieder da (Lücke %s–%s)" % (uhr(zu["seit"]), uhr(zu["bis"])))
                if zu else None}


def _film_datei(mid):
    o = ordner(mid)
    return o / ("Zeitraffer_%s.mp4" % o.name)


def stand(mid):
    o = ordner(mid)
    bilder = sorted((o / "bilder").glob("*.jpg")) if (o / "bilder").is_dir() else []
    f = _film_datei(mid)
    with _lock:
        fl = dict(_filme.get(mid) or {})
    return {"mappe": mid, "bilder": len(bilder), "mb": round(sum(p.stat().st_size for p in bilder[-50:]) /
                                                            max(1, min(50, len(bilder))) * len(bilder) / 1e6, 1)
            if bilder else 0, "erstes": bilder[0].name[:15] if bilder else None,
            "letztes": bilder[-1].name[:15] if bilder else None,
            "film": {"da": f.is_file(), "mb": round(f.stat().st_size / 1e6, 1) if f.is_file() else None,
                     "pfad": pfade.anzeige(f),
                     "laeuft": bool(fl.get("laeuft")), "fehler": fl.get("fehler") or ""},
            "ordner": str(o)}


def fps_fuer(n):
    return max(FPS_MIN, min(FPS_MAX, int(round(n / FILM_S))))


def film(mid):
    """Film im Hintergrund rechnen (ffmpeg). Läuft schon einer: nichts Neues."""
    o = ordner(mid)
    bilder = sorted((o / "bilder").glob("*.jpg")) if (o / "bilder").is_dir() else []
    if len(bilder) < 10:
        raise ValueError("Erst %d Bilder – für einen Film braucht es mindestens 10" % len(bilder))
    with _lock:
        if (_filme.get(mid) or {}).get("laeuft"):
            return stand(mid)
        _filme[mid] = {"laeuft": True, "fehler": "", "seit": time.time()}
    liste = o / "bilder.txt"
    liste.write_text("".join("file 'bilder/%s'\n" % p.name for p in bilder), encoding="utf-8")
    ziel = _film_datei(mid)
    teil = ziel.with_suffix(".teil.mp4")
    befehl = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-r", str(fps_fuer(len(bilder))),
              "-i", str(liste), "-vf", SKALIEREN + ",format=yuv420p", "-c:v", "libx264", "-preset", "veryfast",
              "-crf", "21", "-movflags", "+faststart", str(teil)]

    def lauf():
        fehler = ""
        try:
            r = subprocess.run(befehl, cwd=str(o), capture_output=True, text=True, timeout=3 * 3600)
            if r.returncode != 0 or not teil.is_file():
                fehler = (r.stderr or "ffmpeg ohne Ausgabe").strip()[-300:]
            else:
                teil.replace(ziel)
        except (OSError, subprocess.TimeoutExpired) as ex:
            fehler = str(ex)[:300]
        with _lock:
            _filme[mid] = {"laeuft": False, "fehler": fehler, "seit": time.time()}
    threading.Thread(target=lauf, name="zeitraffer", daemon=True).start()
    return stand(mid)

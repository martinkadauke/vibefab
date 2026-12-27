# -*- coding: utf-8 -*-
"""vibemill-app: web server (FastAPI). Start:  uv run --extra app vibemill-app  [--port 8090] [--host 0.0.0.0]

Pages: Jobs (folders + setup sheet + 3D with time slider + feedback), Neu (model → CAM), Live, Bestand, Wissen.
The server only reads the vibemill repo (rules, catalog, inventory). It writes: the milling archive (CNC, via vibemill), job folders (Projects), app data (VIBEMILL_APP_DATEN or ~/.vibemill/app) and the mailbox for Claude Code (Projects/_vibemill-postfach: feedback packages, inventory and finding reports). It never starts or moves the mill.
"""
import argparse
import json
import os
import mimetypes
import threading
import time
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from starlette.concurrency import run_in_threadpool
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES

from .. import fraeser, pfade, regeln
from . import archiv, bahn, carvera, feedback, fraese, ha, handlaser, lauf, mappen, rechnen, schlange, start

STATIC = Path(__file__).parent / "static"
VERSION = "0.1"
# In the container (Linux) create everything with the permissions of the NAS share: files 666, folders 777, as the share itself sets them. Folders, images and makera/ created by the container were partly 755/644, so the PC could not write images there and users could not delete anything in the file explorer. VIBEMILL_UMASK=022 or similar makes it stricter.
if os.name == "posix":
    os.umask(int(os.environ.get("VIBEMILL_UMASK", "000"), 8))
app = FastAPI(title="vibemill-app", version=VERSION)
# never compress the camera stream (multipart/x-mixed-replace of JPEGs): it only costs time, and buffered it stutters
app.add_middleware(GZipMiddleware, minimum_size=2000,
                   exclude_content_types=tuple(DEFAULT_EXCLUDED_CONTENT_TYPES) + ("multipart/x-mixed-replace",))


def _fehler(ex, code=400):
    raise HTTPException(status_code=code, detail=str(ex))


@app.exception_handler(KeyError)
async def _keyerror(_req: Request, ex: KeyError):
    return JSONResponse({"detail": "nicht gefunden: %s" % ex}, status_code=404)


# ------------------------------------------------------------------------------------------ Seiten
@app.get("/")
def index():
    return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/static/{pfad:path}")
def statisch(pfad: str):
    p = (STATIC / pfad).resolve()
    if STATIC.resolve() not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "no-cache"})


@app.get("/manifest.webmanifest")
def manifest():
    return JSONResponse({"name": "vibemill", "short_name": "vibemill", "start_url": "/", "display": "standalone",
                         "orientation": "any", "background_color": "#16130f", "theme_color": "#16130f",
                         "icons": [{"src": "/static/icon.svg", "sizes": "any", "type": "image/svg+xml"}]})


# ------------------------------------------------------------------------------------------ Überblick
@app.get("/api/status")
def status():
    v = carvera.VERBINDUNG
    if v is not None and v.zustand == "verbunden":
        rr = {"name": (v.rundruf or {}).get("name", ""), "ip": (v.rundruf or {}).get("ip", ""), "frei": True, "vibemill": True}
    else:
        try:
            rr = fraese.rundruf()
        except OSError:
            rr = None
    try:
        n_schlange = schlange.anzahl()
    except Exception:  # noqa: BLE001
        n_schlange = None
    try:
        from . import kette
        k = kette.zeigen()
        k = {x: k.get(x) for x in ("aktiv", "mappe", "dateien", "bestaetigen", "stand", "glied", "grund")}
    except Exception:  # noqa: BLE001
        k = None
    return {"version": VERSION, "ha": ha.kurz(), "fraese": rr, "lauf": lauf.zustand(),
            "verbindung": v.kurz() if v is not None else None, "schlange": n_schlange, "kette": k}


# ------------------------------------------------------------------------------------------ ⛓ Chain
@app.get("/api/kette")
def kette_zeigen():
    """⛓ Kette: vibemill startet den nächsten Job derselben Mappe selbst (app/kette.py)."""
    from . import kette
    return kette.zeigen()


@app.post("/api/kette")
def kette_setzen(daten: dict = Body(...)):
    """{mappe, dateien: [08…, 09…], bestaetigen?: false, von}. bestaetigen (✓ at the tool change for the same tool, already measured in the chain) only on the user's explicit yes (rule M13)."""
    from . import kette
    try:
        return kette.setzen(str(daten.get("mappe") or ""), daten.get("dateien") or [], daten.get("bestaetigen") is True,
                            str(daten.get("von") or ""))
    except RuntimeError as ex:
        _fehler(ex)


@app.post("/api/kette/bestaetigen")
def kette_bestaetigen(daten: dict = Body(...)):
    """User switch: give the ✓ at the tool change within the chain itself ({an: true/false})."""
    from . import kette
    try:
        return kette.bestaetigen_setzen(daten.get("an") is True, str(daten.get("von") or "app"))
    except RuntimeError as ex:
        _fehler(ex)


@app.post("/api/kette/ende")
def kette_ende(daten: dict = Body(default={})):
    from . import kette
    return kette.beenden(str((daten or {}).get("grund") or "Kette von Hand beendet"), "nutzer")


@app.get("/api/fortsetzen")
def fortsetzen_zeigen(mappe: str, datei: str):
    """⏯ Where to continue: KP after the last GOOD re-measurement, KP before the last reported line, length history of the file. Only reads, sends nothing."""
    from . import fortsetzen
    try:
        return fortsetzen.stelle(mappe, datei)
    except (KeyError, OSError) as ex:
        _fehler(ex)


# ------------------------------------------------------------------------------------------ Dauerverbindung zur Fräse
@app.get("/api/fraese/abfrage")
def fraese_abfrage(nur_verbunden: int = 0):
    """The same JSON as the Home Assistant script /config/scripts/carvera_abfrage.py: HA fetches the status here instead of from the mill (one connection for vibemill and HA). nur_verbunden=1: without a fresh connection HTTP 503, so that HA (curl -f … || own script) queries the mill itself as before, e.g. when the Makera app is connected."""
    v = carvera.VERBINDUNG
    if nur_verbunden and (v is None or not v.frisch(5.0)):
        raise HTTPException(status_code=503, detail="vibemill gerade nicht mit der Fräse verbunden")
    if v is None:
        return {"zustand": "vibemill ohne Verbindung", "erreichbar": False, "belegt": False, "abfrage_aus": False,
                "quelle": "vibemill", "vibemill_verbindung": "aus"}
    return v.abfrage()


@app.get("/api/fraese/verbindung")
def fraese_verbindung():
    v = carvera.VERBINDUNG
    return v.kurz() if v is not None else {"verbindung": "aus (Testbetrieb oder abgeschaltet)"}


@app.get("/api/fraese/startplan")
def fraese_startplan(mappe: str, datei: str, ohne_karte: int = 0, neu_messen: int = 0, neu_antasten: int = 0,
                     z0_trotz: int = 0):
    """What vibemill would set at start (zero point, probe position, file, commands), without sending anything. ohne_karte=1: board check without a spoilboard map (only on the user's hint). neu_antasten=1: do not adopt the stored Z0 (z_null, "Re-probe"). z0_trotz=1: adopt Z0 despite a warning (the user's yes)."""
    from . import steuerung
    return steuerung.startplan(mappe, datei, bool(ohne_karte), bool(neu_messen), bool(neu_antasten), _offen_zugeordnet(),
                               bool(z0_trotz))


@app.get("/api/lage")
def lage_lesen(mappe: str):
    """Stored position of the board (Z0, probe position) and its history per folder (to keep it traceable)."""
    from . import z_null
    r = z_null._lesen()
    return {"aktiv": r if r and r.get("mappe") == mappe else None, "verlauf": z_null.verlauf_lesen(mappe, 100)}


@app.post("/api/lage/nachtragen")
def lage_nachtragen(daten: dict = Body(...)):
    """Store the position of the last job run afterwards ({mappe, datei}) if its run did not record one (started before this was added). Only reads status and start plan, sends nothing to the mill."""
    from . import z_null
    try:
        return z_null.nachtragen(str(daten.get("mappe") or ""), str(daten.get("datei") or ""))
    except (RuntimeError, KeyError) as ex:
        _fehler(ex)


@app.post("/api/lage/brett")
def lage_brett_geaendert(daten: dict = Body(...)):
    """🔄 Board moved / re-clamped ({mappe}): event "board changed", the position of this folder ends."""
    from . import z_null
    mid = str(daten.get("mappe") or "")
    if not mid:
        _fehler("mappe fehlt")
    return z_null.brett_geaendert(mid, str(daten.get("grund") or "Brett verschoben / neu aufgespannt"), "nutzer")


@app.post("/api/fraese/start")
def fraese_start(daten: dict = Body(...)):
    """Start a job via vibemill. Only on the user's hint in the app, after the confirmation dialog (bestaetigt: true)."""
    from . import steuerung
    if daten.get("bestaetigt") is not True:
        _fehler("Start nur nach Bestätigung in der App")
    try:
        return steuerung.starten(str(daten["mappe"]), str(daten["datei"]), daten.get("ohne_karte") is True,
                                 daten.get("neu_messen") is True, daten.get("neu_antasten") is True,
                                 daten.get("z0_uebernehmen") is True,
                                 [str(k) for k in daten.get("reihenfolge_ok") or []], _offen_zugeordnet(),
                                 daten.get("z0_trotz") is True)
    except (RuntimeError, KeyError) as ex:
        _fehler(ex)


@app.post("/api/fraese/befehl")
def fraese_befehl(daten: dict = Body(...)):
    """pause, weiter, halten, freigeben, stopp, nothalt, wechsel_ok, entsperren."""
    from . import steuerung
    try:
        return steuerung.befehl(str(daten.get("art", "")))
    except (RuntimeError, ValueError) as ex:
        _fehler(ex)


@app.post("/api/fraese/abbrechen")
def fraese_abbrechen(daten: dict = Body(...)):
    """Cancel the job: in the mill (abort) and the run in vibemill."""
    from . import steuerung
    if daten.get("bestaetigt") is not True:
        _fehler("Abbrechen nur nach Bestätigung in der App")
    return steuerung.abbrechen()


@app.post("/api/fraese/tippen")
def fraese_tippen(daten: dict = Body(...)):
    """Jog by hand: {achse: X|Y|Z, weg: signed mm}. Only when ready, never during a job or probing."""
    from . import fahren
    try:
        return fahren.tippen(daten.get("achse", ""), daten.get("weg", 0))
    except (RuntimeError, ValueError, TypeError) as ex:
        _fehler(ex)


@app.post("/api/zeitraffer/bild")
async def zeitraffer_bild(request: Request, mappe: str, datei: str = ""):
    """Time-lapse: add one JPEG (request body = image) to the current folder."""
    from . import zeitraffer
    daten = await request.body()
    try:
        mappen.ordner_fuer(mappe)
        return await run_in_threadpool(zeitraffer.bild_speichern, mappe, datei, daten)
    except (KeyError, ValueError, OSError) as ex:
        _fehler(ex)


@app.get("/api/zeitraffer")
def zeitraffer_stand(mappe: str):
    from . import zeitraffer
    try:
        mappen.ordner_fuer(mappe)
        return zeitraffer.stand(mappe)
    except KeyError as ex:
        _fehler(ex)


@app.post("/api/zeitraffer/film")
def zeitraffer_film(daten: dict = Body(...)):
    """Render a video from the folder's images (ffmpeg, in the background)."""
    from . import zeitraffer
    try:
        mappen.ordner_fuer(daten.get("mappe") or "")
        return zeitraffer.film(daten["mappe"])
    except (KeyError, ValueError, OSError) as ex:
        _fehler(ex)


@app.get("/api/zeitraffer/film.mp4")
def zeitraffer_film_holen(mappe: str):
    from . import zeitraffer
    try:
        mappen.ordner_fuer(mappe)
        f = zeitraffer._film_datei(mappe)
    except KeyError as ex:
        _fehler(ex)
    if not f.is_file():
        raise HTTPException(status_code=404, detail="Noch kein Film")
    return FileResponse(f, media_type="video/mp4", filename=f.name)


@app.post("/api/zeitraffer/ton")
async def zeitraffer_ton(mappe: str, datei: str = "", daten: dict = Body(...)):
    """Audio features from the tablet: {baender, proben: [[t_ms, rms_db, band_db ...], ...]}. No recording, only levels. The server assigns them to the program line (app/ton.py)."""
    from . import ton
    try:
        mappen.ordner_fuer(mappe)
        return await run_in_threadpool(ton.speichern, mappe, datei, daten)
    except (KeyError, ValueError, TypeError) as ex:
        _fehler(ex)


@app.get("/api/zeitraffer/ton/vergleich")
def zeitraffer_ton_vergleich(mappe: str, datei: str):
    """Expected (eingriff.json) versus heard, per 10 s window, for the last run of the file."""
    from . import ton
    try:
        return ton.vergleich(mappe, datei)
    except (KeyError, ValueError, OSError) as ex:
        _fehler(ex)


@app.post("/api/achse4/d")
def achse4_d(daten: dict = Body(...)):
    """4th axis: remember the folder's D ({mappe, d_mm}): distance from the right wall of the silver box to the free end of the workpiece. Applies to all jobs of the folder until the user changes it."""
    from . import achse4
    try:
        mappen.ordner_fuer(daten.get("mappe") or "")
        return achse4.d_setzen(daten["mappe"], daten.get("d_mm"))
    except (KeyError, ValueError, TypeError) as ex:
        _fehler(ex)


@app.post("/api/fraese/a")
def fraese_a(daten: dict = Body(...)):
    """4. Achse: {art: "null"} = jetzige Lage gilt als A 0; {art: "auf", ziel: 90} = A dorthin (Z vorher ganz hoch)."""
    from . import fahren
    try:
        if daten.get("art") == "null":
            return fahren.a_null()
        if daten.get("art") == "auf":
            return fahren.a_auf(daten.get("ziel", 0))
        raise ValueError("art: null oder auf")
    except (RuntimeError, ValueError, TypeError) as ex:
        _fehler(ex)


@app.post("/api/fraese/home")
def fraese_home(daten: dict = Body(None)):
    """Home: unlock, retract the tool vertically, Z up, then park (position known) or $H; {"suchen": true} always does $H (homing). Runs in the background; status in GET /api/fraese/home (parken, vorsicht, nur_strom)."""
    from . import fahren
    try:
        return fahren.heim(suchen=bool((daten or {}).get("suchen")))
    except RuntimeError as ex:
        _fehler(ex)


@app.get("/api/fraese/brettcheck")
def fraese_brettcheck():
    """Stand des Brett-Checks beim Start (Probe, Punkte, Spalt, Hochladen, gestartet/fehler)."""
    from . import brettcheck
    return brettcheck.zustand()


@app.get("/api/fraese/brettcheck/protokoll")
def fraese_brettcheck_protokoll(mappe: str, datei: str = ""):
    """Measured tops and board checks per folder, to compare before and after the epoxy."""
    from . import brettcheck
    return {"eintraege": brettcheck.protokoll_lesen(mappe, datei or None)}


@app.get("/api/opferplatte")
def opferplatte_stand():
    """Height map of the spoilboard: map, probing plan (points, problems), running measurement."""
    from . import hoehenkarte
    return hoehenkarte.zustand()


@app.post("/api/opferplatte/gerechnet")
def opferplatte_gerechnet(daten: dict = Body(...)):
    """Heights after straightening, computed from the preceding measurement. Moves nothing."""
    from . import hoehenkarte
    try:
        k = hoehenkarte.uebernehmen(daten.get("punkte") or [], str(daten.get("vorher") or ""), str(daten.get("datei") or "")[:80])
    except (ValueError, TypeError, IndexError, KeyError) as ex:
        raise HTTPException(409, str(ex))
    return {"ok": True, "zeit": k["zeit"], "mitte_abs": k["mitte_abs"]}


@app.post("/api/opferplatte/vermessen")
def opferplatte_vermessen(daten: dict = Body(...)):
    """Only on the user's tap (hold 1 s): measure the height map. Always asks for the probe first (M493.2 T-1, M6T0)."""
    from . import hoehenkarte
    if not daten.get("bestaetigt"):
        raise HTTPException(400, "nur mit bestaetigt")
    try:
        return hoehenkarte.starten()
    except RuntimeError as ex:
        _fehler(ex)


@app.post("/api/opferplatte/stopp")
def opferplatte_stopp():
    from . import hoehenkarte
    hoehenkarte.stoppen()
    return {"ok": True}


@app.get("/api/unterlage")
def unterlage_lesen():
    """What lies on the black bed (More → Underlay). platte None = default, workpiece directly on the bed. eingetragen: the plates from daten/opferplatte.toml that can be put on."""
    from .. import opferplatte
    p = opferplatte.eingetragen()
    st = opferplatte.stand()
    a = opferplatte.aktuell(st)
    # Catalog U1, U2 ...: id of the plate in place, the plate itself (current, for ready on the PC) and all known ones; "kann" shows vibeFab that {"platte": {...}} is accepted
    return dict(st, id=(a or {}).get("id") or st.get("id"), aktuell=a, kann=["platten"],
                platten=opferplatte.bekannt(),
                eingetragen={"name": p.get("name"), "dicke_mm": p.get("dicke_mm")} if p else None)


@app.post("/api/unterlage")
def unterlage_setzen(daten: dict = Body(...)):
    """The user in the app: spoilboard on ({"platte": true}) or directly on the bed ({"platte": false}); one piece from the vibeFab catalog ({"platte": {id, name, art, dicke_mm, masse_mm, ecke_mm, sperren ...}}). A change means the board was removed: the position (first probing) ends, as with Board moved."""
    from .. import opferplatte
    from . import brettcheck, hoehenkarte, lauf, z_null
    if lauf._z.get("status") in ("gestartet", "laeuft", "pause"):
        _fehler("Während ein Job läuft, bleibt die Unterlage, wie sie ist")
    if hoehenkarte.laeuft() or brettcheck.laeuft():
        _fehler("Es läuft gerade ein Antasten: erst abwarten")
    try:
        w = daten.get("platte")
        neu = opferplatte.setzen(True, platte=w) if isinstance(w, dict) else opferplatte.setzen(bool(w))
    except ValueError as ex:
        _fehler(str(ex))
    if neu.get("gewechselt", neu["platte"] != neu["war"]):
        r = z_null._lesen()
        if r and r.get("mappe"):
            z_null.brett_geaendert(r["mappe"], "Unterlage %s: %s" % (
                "neu aufgelegt (%s)" % neu["grund"] if neu.get("grund") else "gewechselt", neu["platte"] or "schwarzes Bett"),
                "nutzer")
    return unterlage_lesen()


@app.post("/api/fraese/probe-laser")
def fraese_probe_laser(daten: dict = Body(...)):
    """Laser dot of the Wired Probe: {an: true|false[, drin: true]}. On only with the probe (T0), when ready and no job is running.
    drin: the user confirms the probe is inserted; if the mill still holds a tool, vibemill sets T0 first."""
    from . import fahren
    try:
        return fahren.probe_laser(bool(daten.get("an")), drin=bool(daten.get("drin")))
    except RuntimeError as ex:
        _fehler(ex)


@app.get("/api/fraese/home")
def fraese_home_stand():
    from . import fahren
    return fahren.zustand()


@app.post("/api/fraese/verbindung")
def fraese_verbindung_schalten(daten: dict = Body(...)):
    """"Stop connection" (an: false) releases the mill, e.g. for the Makera app; an: true reconnects."""
    v = carvera.VERBINDUNG
    if v is None:
        _fehler("Keine Dauerverbindung in diesem Server (Testbetrieb?)")
    if daten.get("an"):
        v.verbinden()
    else:
        v.stoppen()
    return v.kurz()


# ------------------------------------------------------------------------------------------ Mappen
_offen_merk = {"zeit": 0.0, "liste": []}


def _offen_zugeordnet():
    """Assigned open runs [{mappe, datei, lauf}] for the check mark per job; empty without a milling archive. Cached for 20 s (the jobs list polls every few seconds, offen.json lives on the NAS)."""
    if time.time() - _offen_merk["zeit"] < 20:
        return _offen_merk["liste"]
    try:
        liste = [{"mappe": l["zuordnung"]["mappe"], "datei": l["zuordnung"].get("datei"), "lauf": l.get("lauf")}
                 for l in archiv.offene().get("laeufe", []) if l.get("zuordnung")]
    except Exception:  # noqa: BLE001
        liste = []
    _offen_merk.update(zeit=time.time(), liste=liste)
    return liste


# Performance: /api/mappen read about 300 files of all folders over the network share (FUSE) on every call, taking 4 s, and 14-19 s during backups, each time the list or a folder menu opened. So the result is cached: after own changes (POST/PUT/DELETE except mill, HA, measuring, spoilboard) it is re-read on the next call; otherwise the cached state returns at once, and while someone uses the app a background thread refreshes it every MAPPEN_FRISCH_S (new folders from "vibemill ready", check marks after a run). If the app was closed longer than MAPPEN_ALT_S, it is re-read before answering.
MAPPEN_FRISCH_S = 20.0
MAPPEN_ALT_S = 600.0
_MAPPEN_OHNE = ("/api/fraese/", "/api/ha/", "/api/messen/", "/api/opferplatte/", "/api/unterlage", "/api/achse4/",
                "/api/zeitraffer")
_mappen_merk = {"zeit": 0.0, "stand": -1, "liste": None, "abruf": 0.0, "waermer": False}
_mappen_stand = [0]                   # counts own changes
_mappen_lock = threading.Lock()       # only one reader at the share at a time


def _mappen_geaendert(methode, pfad):
    """Changing calls invalidate the cached folder list (except mill, HA, measuring, spoilboard)."""
    if methode in ("POST", "PUT", "DELETE", "PATCH") and not pfad.startswith(_MAPPEN_OHNE):
        _mappen_stand[0] += 1
        _offen_merk["zeit"] = 0.0                               # Also re-read the assignments (check mark per job)


class _MappenMiddleware:
    """Pure ASGI (not BaseHTTPMiddleware): the camera stream and uploads pass through unchanged. Counts before and after the call; a reader that read during the write then has a stale state."""

    def __init__(self, asgi):
        self.asgi = asgi

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.asgi(scope, receive, send)
        _mappen_geaendert(scope.get("method", ""), scope.get("path", ""))
        try:
            await self.asgi(scope, receive, send)
        finally:
            _mappen_geaendert(scope.get("method", ""), scope.get("path", ""))


app.add_middleware(_MappenMiddleware)


def _mappen_rechnen():
    stand, t = _mappen_stand[0], time.time()
    liste = mappen.liste(_offen_zugeordnet())
    # The time-lapse badge on the card also counts unrated runs assigned to a job of the folder
    try:
        extra = {}
        for l in archiv.offene().get("laeufe", []):
            z = l.get("zuordnung") or {}
            if z and l.get("zeitraffer"):
                extra[z["mappe"]] = extra.get(z["mappe"], 0) + 1
        for m in liste:
            m["aufnahmen"] = m.get("aufnahmen", 0) + extra.get(m["id"], 0)
    except Exception:  # noqa: BLE001 - Fräsarchiv nicht erreichbar
        pass
    _mappen_merk.update(zeit=t, stand=stand, liste=liste)
    return liste


def _mappen_vorwaermen():
    with _mappen_lock:
        _mappen_rechnen()


def _mappen_gueltig(max_s):
    m = _mappen_merk
    return m["liste"] is not None and m["stand"] == _mappen_stand[0] and time.time() - m["zeit"] < max_s


def _mappen_auffrischen():
    """Re-read in the background unless someone is already reading."""
    if not _mappen_lock.acquire(blocking=False):
        return False

    def los():
        try:
            _mappen_rechnen()
        except Exception:  # noqa: BLE001 - beim nächsten Aufruf wieder
            pass
        finally:
            _mappen_lock.release()
    threading.Thread(target=los, name="mappen-auffrischen", daemon=True).start()
    return True


def _mappen_waermer():
    while True:
        time.sleep(MAPPEN_FRISCH_S)
        if time.time() - _mappen_merk["abruf"] < MAPPEN_ALT_S and not _mappen_gueltig(MAPPEN_FRISCH_S):
            _mappen_auffrischen()


def mappen_gemerkt():
    m = _mappen_merk
    m["abruf"] = time.time()
    if not m["waermer"]:
        m["waermer"] = True
        threading.Thread(target=_mappen_waermer, name="mappen-waermer", daemon=True).start()
    if _mappen_gueltig(MAPPEN_ALT_S):
        liste = m["liste"]
        if not _mappen_gueltig(MAPPEN_FRISCH_S):
            _mappen_auffrischen()
        return liste
    with _mappen_lock:
        if _mappen_gueltig(MAPPEN_FRISCH_S):                  # another call has just read
            return m["liste"]
        return _mappen_rechnen()


@app.get("/api/mappen")
def mappen_liste():
    return mappen_gemerkt()


@app.post("/api/mappen/archiv")
def mappe_archivieren(daten: dict = Body(...)):
    """Hide a job under "Jobs" ({"id", "archiviert": true}) or restore it (false). Only affects the app's list."""
    return mappen.archivieren(str(daten["id"]), bool(daten.get("archiviert", True)))


@app.post("/api/mappen/name")
def mappe_name(daten: dict = Body(...)):
    """Rename a job ({"id", "titel"}); an empty title restores the one from the folder. Display in the app only."""
    return mappen.umbenennen(str(daten["id"]), daten.get("titel") or "")


@app.post("/api/mappen/tags")
def mappe_tags(daten: dict = Body(...)):
    """Tags eines Jobs setzen ({"id", "art": [...], "material": [...]}); ohne art und material wieder automatisch."""
    return {"tags": mappen.tags_setzen(str(daten["id"]), daten.get("art"), daten.get("material"))}


@app.get("/api/mappe")
def mappe(id: str):
    m = mappen.mappe(id, _offen_zugeordnet())
    # external jobs and still-missing placeholder jobs ("being computed after 01") in their place
    m["dateien"] = mappen.zusammen(m["dateien"], m.pop("extern", []) + m.pop("ausstehend", []))
    try:
        m["offene_laeufe"] = archiv.offene_fuer(id)          # not yet rated, but assigned to this job
    except Exception:  # noqa: BLE001 - Fräsarchiv nicht erreichbar: Mappe trotzdem zeigen
        m["offene_laeufe"] = []
    return m


@app.post("/api/mappe/nachrechnen")
def mappe_nachrechnen(daten: dict = Body(...)):
    """Compute a placeholder job now on the compute server ({mappe, datei}; app/nachrechnen.py). This happens automatically when the measuring job is done; the button is for "once more"."""
    from . import nachrechnen
    try:
        return nachrechnen.starten(str(daten.get("mappe") or ""), str(daten.get("datei") or ""), von="app")
    except (RuntimeError, ValueError) as ex:
        _fehler(ex)


def _vorab_fehler(ex):
    """Errors: 404 no placeholder / folder gone, 409 already measured / already computing / .nc exists, otherwise 400."""
    from . import nachrechnen
    if isinstance(ex, KeyError):
        _fehler(ex.args[0] if ex.args else ex, 404)
    _fehler(ex, 409 if isinstance(ex, nachrechnen.Konflikt) else 400)


@app.post("/api/mappe/vorab")
def mappe_vorab(daten: dict = Body(...)):
    """Enter dimensions in advance and have them computed ({mappe, datei, werte: {id: number}, von}). The result stays in the app data until the real measurement confirms it (app/nachrechnen.py). → field "vorab" of the placeholder."""
    from . import nachrechnen
    try:
        return nachrechnen.vorab_starten(str(daten.get("mappe") or ""), str(daten.get("datei") or ""),
                                         daten.get("werte"), von=str(daten.get("von") or "app"))
    except (KeyError, RuntimeError, ValueError) as ex:
        _vorab_fehler(ex)


@app.post("/api/mappe/vorab/weg")
def mappe_vorab_weg(daten: dict = Body(...)):
    """Discard advance values and result, abort a running advance computation ({mappe, datei})."""
    from . import nachrechnen
    try:
        return nachrechnen.vorab_weg(str(daten.get("mappe") or ""), str(daten.get("datei") or ""))
    except (KeyError, RuntimeError, ValueError) as ex:
        _vorab_fehler(ex)


@app.post("/api/mappe/extern")
def mappe_extern(daten: dict = Body(...)):
    """Check off an external job (erledigt), report it stuck earlier (fest), or take it back (zurueck)."""
    try:
        return mappen.extern_setzen(daten.get("mappe", ""), daten.get("datei", ""), daten.get("aktion", ""))
    except KeyError as ex:
        raise HTTPException(404, "kein externer Job %s" % ex)
    except ValueError as ex:
        raise HTTPException(400, str(ex))


@app.get("/api/messen")
def messen_zustand(mappe: str, datei: str):
    """Türme antasten (3D-Taster): Plan, laufende Messung, letztes Ergebnis."""
    from . import messen
    try:
        p = messen.plan(mappe, datei)
    except KeyError:
        raise HTTPException(404, "kein Messjob %s" % datei)
    p.pop("befehle", None)
    from . import gedreht
    return {"plan": p, "zustand": messen.zustand(mappe, datei), "gedreht": gedreht.zustand(mappe)}


@app.post("/api/messen/start")
def messen_start(daten: dict = Body(...)):
    from . import messen
    if not daten.get("bestaetigt"):
        raise HTTPException(400, "nur nach Bestätigung in der App")
    try:
        return messen.starten(daten.get("mappe", ""), daten.get("datei", ""))
    except KeyError as ex:
        raise HTTPException(404, "kein Messjob %s" % ex)
    except RuntimeError as ex:
        raise HTTPException(409, str(ex))


@app.post("/api/messen/stopp")
def messen_stopp():
    from . import messen
    messen.stoppen()
    return {"ok": True}


@app.get("/api/bahn")
def bahn_daten(mappe: str, datei: str):
    return bahn.fuer_ansicht(bahn.verduennt(bahn.lesen(mappen.nc_pfad(mappe, datei))))


# Mill's card: what is on the SD card, who owns it, how it ran; deleting only there (app/karte.py)
@app.get("/api/karte")
def karte_zeigen(neu: int = 0):
    from . import karte
    return karte.uebersicht(bool(neu))


@app.post("/api/karte/loeschen")
def karte_loeschen(daten: dict = Body(...)):
    from . import karte
    if not daten.get("bestaetigt"):
        raise HTTPException(400, "nur nach Bestätigung in der App")
    try:
        return karte.loeschen(daten.get("pfade") or [])
    except karte.Beschaeftigt as ex:
        raise HTTPException(409, "Jetzt nicht: %s" % ex)
    except ValueError as ex:
        raise HTTPException(400, str(ex))
    except (TimeoutError, OSError, RuntimeError) as ex:
        raise HTTPException(502, str(ex))


# Material removal of the preceding jobs: job N starts in the 3D preview with the end state of job N−1 (app/abtrag.py)
@app.get("/api/abtrag/kette")
def abtrag_kette(mappe: str, datei: str):
    from . import abtrag
    return abtrag.kette(mappe, datei)


@app.get("/api/abtrag/stand")
def abtrag_stand(mappe: str, schluessel: str):
    from . import abtrag
    p = abtrag.pfad(mappe, schluessel)
    if not p:
        raise HTTPException(404, "noch nicht gerechnet")
    return FileResponse(p, media_type="application/octet-stream", headers={"Cache-Control": "private, max-age=86400"})


@app.put("/api/abtrag/stand")
async def abtrag_stand_ablegen(mappe: str, schluessel: str, request: Request):
    from . import abtrag
    daten = await request.body()
    try:
        return await run_in_threadpool(abtrag.ablegen, mappe, schluessel, daten)
    except ValueError as ex:
        raise HTTPException(400, str(ex))


@app.get("/api/mappe/bild")
def mappe_bild(mappe: str, name: str):
    m = mappen.ordner_fuer(mappe)
    for p in (m / "bilder" / Path(name).name, m / Path(name).name):
        if p.is_file():
            return FileResponse(p)
    raise HTTPException(404)


_aufspann_merk = {}


@app.get("/api/aufspannen")
def aufspannen_plan(mappe: str):
    """Workpiece, toolpath area and clamp positions per setup (3D setup view). Cached per folder and state."""
    from . import aufspannen
    ordner = mappen.ordner_fuer(mappe)
    stand = [(ordner / "auftrag.json").stat().st_mtime]
    # einrichten.json counts too (a later-added stock_ecke left the view stale); it lies in the folder or, without a copy there, in the job folder (quelle), which mappen.mappe() then reads
    quelle = (mappen._lies_json(ordner / "auftrag.json") or {}).get("quelle")
    for e in [ordner / "einrichten.json"] + ([pfade.lokal(quelle) / "einrichten.json"] if quelle else []):
        try:
            stand.append(e.stat().st_mtime)
        except OSError:
            stand.append(None)
    from .. import opferplatte                    # Opferplatte gewechselt/abgenommen: Ansicht neu
    for f in (opferplatte.DATEI, opferplatte.stand_datei(), opferplatte.katalog_datei()):
        try:
            stand.append(f.stat().st_mtime)
        except OSError:
            stand.append(None)
    stand = tuple(stand)
    if _aufspann_merk.get(mappe, (None,))[0] != stand:
        _aufspann_merk[mappe] = (stand, aufspannen.plan(mappe))
    return _aufspann_merk[mappe][1]


@app.get("/api/mappe/jobs")
def mappe_jobs(mappe: str):
    """Jobs (Dateien) einer Mappe, schnell aus auftrag.json (ohne G-Code zu lesen)."""
    return start.jobs(mappe)


@app.get("/api/mappe/aufnahme")
def mappe_aufnahme(mappe: str, datei: str):
    """Time-lapse of this job's last milling run (or null)."""
    return archiv.aufnahme(mappe, datei)


@app.get("/api/mappe/video")
def mappe_video(mappe: str, name: str):
    """Still image (.jpg) or time-lapse (.mp4) of a past run from the folder's videos/ (stored by the milling archive)."""
    m = mappen.ordner_fuer(mappe)
    p = m / "videos" / Path(name).name
    if p.suffix.lower() not in (".jpg", ".mp4") or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "max-age=3600"})


@app.get("/api/mappe/pdf")
def mappe_pdf(mappe: str):
    m = mappen.ordner_fuer(mappe)
    pdfs = sorted(m.glob("*.pdf"))
    if not pdfs:
        raise HTTPException(404)
    return FileResponse(pdfs[0], media_type="application/pdf", filename=pdfs[0].name)


# ------------------------------------------------------------------------------------------ Lauf (Echtzeit)
@app.get("/api/lauf")
def lauf_zustand():
    return lauf.zustand()


@app.get("/api/start")
def job_start(mappe: str, datei: str):
    """Steps of the "Start job" wizard for a file (job) of the folder."""
    return start.assistent(mappe, datei, _offen_zugeordnet())


@app.post("/api/lauf/bereit")
def lauf_bereit(daten: dict = Body(...)):
    return lauf.bereitlegen(daten["mappe"], daten["datei"])


@app.post("/api/lauf/start")
def lauf_start(daten: dict = Body(default={})):
    try:
        return lauf.starten(float(daten.get("t", 0.0)), sofort=bool(daten.get("sofort")))
    except RuntimeError as ex:
        _fehler(ex)


@app.post("/api/lauf/hier")
def lauf_hier(daten: dict = Body(...)):
    return lauf.hier_bin_ich(float(daten["t"]))


@app.post("/api/lauf/ende")
def lauf_ende():
    return lauf.beenden()


# ------------------------------------------------------------------------------------------ Feedback
@app.get("/api/feedback")
def feedback_liste(art: str = ""):
    return feedback.liste(art or None)


@app.post("/api/feedback")
def feedback_neu(daten: dict = Body(...)):
    return feedback.anlegen(daten["mappe"], daten.get("titel", ""))


@app.get("/api/feedback/{pid}")
def feedback_lesen(pid: str):
    return feedback.lesen(pid)


@app.post("/api/feedback/{pid}/notiz")
async def feedback_notiz(pid: str, datei: str = Form(...), t: float = Form(...), text: str = Form(""),
                         bewertung: str = Form(""), werte: str = Form("[]"), quelle: str = Form("vorab"),
                         bild: str = Form(""), dauer_s: float = Form(None), audio: UploadFile = File(None)):
    roh, typ = b"", ""
    if audio is not None:
        roh = await audio.read()
        typ = audio.content_type or ""
    try:
        w = json.loads(werte or "[]")
    except ValueError:
        w = []
    try:
        return feedback.notiz(pid, datei, t, text=text, bild_b64=bild, quelle=quelle, audio=roh, audio_typ=typ,
                              werte=w, bewertung=bewertung, dauer_s=dauer_s)
    except ValueError as ex:
        _fehler(ex, 409)


@app.post("/api/feedback/{pid}/fertig")
def feedback_fertig(pid: str):
    return feedback.abschliessen(pid)


@app.delete("/api/feedback/{pid}/notiz/{nr}")
def feedback_notiz_weg(pid: str, nr: int):
    return feedback.loeschen_notiz(pid, nr)


@app.get("/api/feedback/{pid}/datei")
def feedback_datei(pid: str, pfad: str):
    p = (feedback._ordner(pid) / pfad).resolve()
    if feedback._ordner(pid).resolve() not in p.parents or not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, media_type=mimetypes.guess_type(p.name)[0] or "application/octet-stream")


# ------------------------------------------------------------------------------------------ Milling archive
@app.get("/api/archiv/offen")
def archiv_offen():
    """Runs waiting for a rating (HA: CNC/.fraes-history/offen.json)."""
    return archiv.offene()


@app.get("/api/archiv/lauf/{lauf_id}/{name}")
def archiv_lauf_datei(lauf_id: str, name: str):
    return FileResponse(archiv.lauf_datei(lauf_id, name), headers={"Cache-Control": "max-age=600"})


@app.post("/api/archiv/zuordnen")
def archiv_zuordnen(daten: dict = Body(...)):
    """Offenen Lauf einem Job zuordnen, ohne Bewertung ({"lauf", "mappe", "datei"}; ohne mappe → löschen)."""
    try:
        return {"zuordnung": archiv.zuordnen(str(daten.get("lauf", "")), daten.get("mappe") or "", daten.get("datei") or "")}
    except ValueError as ex:
        _fehler(ex)


@app.get("/api/archiv/fehlgeschlagen")
def archiv_fehlgeschlagen(ordner: str, name: str):
    return FileResponse(archiv.fehlgeschlagen_datei(ordner, name), headers={"Cache-Control": "max-age=600"})


# ------------------------------------------------------------------------------------------ Fräse / HA
@app.post("/api/ha/steckdose")
def steckdose(daten: dict = Body(...)):
    try:
        return ha.steckdose(bool(daten.get("an")))
    except Exception as ex:  # noqa: BLE001
        _fehler(ex)


@app.get("/api/ha/kamera")
def kamera():
    try:
        return Response(ha.kamerabild(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})
    except Exception as ex:  # noqa: BLE001
        _fehler(ex, 503)


KAMERA_STROM_S = 1800          # reconnect after 30 min at the latest (the page does this by itself)


@app.get("/api/ha/kamera/live")
async def kamera_live():
    """MJPEG stream of the CarveraCam, passed through from Home Assistant (as in the HA dashboard, ~6 frames/s)."""
    try:
        r = await run_in_threadpool(ha.kamerastrom)
    except Exception as ex:  # noqa: BLE001
        _fehler(ex, 503)

    async def fluss():
        ende = time.monotonic() + KAMERA_STROM_S
        try:
            while time.monotonic() < ende:
                stueck = await run_in_threadpool(r.read1, 65536)
                if not stueck:
                    break
                yield stueck
        finally:                                   # Page left or connection lost: close the HA stream
            await run_in_threadpool(r.close)

    return StreamingResponse(fluss(), media_type=r.headers.get("Content-Type", "multipart/x-mixed-replace"),
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.post("/api/hochladen")
def hochladen(daten: dict = Body(...)):
    try:
        return fraese.hochladen_starten(daten["mappe"], int(daten.get("warten_min", 30)), nur=daten.get("nur") or None)
    except Exception as ex:  # noqa: BLE001
        _fehler(ex)


@app.get("/api/hochladen")
def hochladen_liste():
    """The latest uploads, to see after an abort whether the app is already uploading."""
    return {"uploads": fraese.uploads()}


@app.post("/api/hochladen/stopp")
def hochladen_stopp(daten: dict = Body(default={})):
    """Stop uploading: cleanly aborts the current file (D_ABBRUCH), no further files, no retry. Only ONE upload: {"id": uid} stops exactly that one, without id the one currently connected to the mill (also a rotated copy); waiting ones continue. {"id": uid, "pause": false}: the session replaces a stale upload, the queue does not pause."""
    daten = daten or {}
    try:
        return fraese.anhalten(str(daten.get("id") or "") or None, pause=daten.get("pause", True) is not False)
    except KeyError:
        raise HTTPException(404, "Diesen Upload kennt die App nicht (neu gestartet?)")


@app.get("/api/hochladen/{uid}")
def hochladen_zustand(uid: str):
    from .. import hochladen
    u = dict(fraese.upload(uid))
    u["fortschritt"] = hochladen.fortschritt() if u.get("laeuft") else None      # progress bar in the dialog
    return u


# ------------------------------------------------------------------------------------------ Upload-Warteschlange
@app.get("/api/schlange")
def schlange_zeigen():
    """Queue as a page; at night from 23:00 or on "Free", one entry per file."""
    return schlange.zeigen()


@app.post("/api/schlange")
def schlange_einreihen(daten: dict = Body(...)):
    """{"mappe": "_bereit/<Name>", "dateien": [..] (sonst alle), "von": "<Sitzung>", "jetzt": false}"""
    try:
        return schlange.einreihen(daten["mappe"], daten.get("dateien") or None, str(daten.get("von") or ""),
                                  bool(daten.get("jetzt")))
    except Exception as ex:  # noqa: BLE001
        _fehler(ex)


@app.post("/api/schlange/freigabe")
def schlange_freigabe(daten: dict = Body(default={})):
    return schlange.freigeben(bool((daten or {}).get("an", True)))


@app.post("/api/schlange/reihenfolge")
def schlange_reihenfolge(daten: dict = Body(...)):
    return schlange.reihenfolge([str(i) for i in daten.get("ids") or []])


@app.post("/api/schlange/vorschlag")
def schlange_vorschlag():
    return schlange.vorschlag()


@app.post("/api/schlange/{eid}/nochmal")
def schlange_nochmal(eid: str):
    return schlange.nochmal(eid)


@app.delete("/api/schlange/{eid}")
def schlange_entfernen(eid: str):
    try:
        return schlange.entfernen(eid)
    except RuntimeError as ex:
        _fehler(ex, 409)


# ------------------------------------------------------------------------------------------ CAM
@app.get("/api/cam")
def cam_liste():
    return {"projekte": rechnen.liste(), "werkzeuge": rechnen.werkzeuge(),
            "material": {k: v["name"] for k, v in rechnen.MATERIAL.items()}}


@app.post("/api/cam")
async def cam_neu(request: Request):
    """Upload a model (multipart, field "modell") → orientation analysis. Or a circuit board, JSON {"art": "platine", "ordner": "Projects/<project>/vibefab/platinen/<board>-vN", "platte_mm": [L, W]?, "traeger_mm": 2?, "name": "<folder>"?} → read Gerber + drill file, compute and check isolation/drilling/outline."""
    if request.headers.get("content-type", "").split(";")[0].strip() == "application/json":
        daten = await request.json()
        if isinstance(daten, dict) and daten.get("art") == "fertig":
            # take over a finished, checked job folder (rechnen.fertig_uebernehmen)
            try:
                return await run_in_threadpool(rechnen.fertig_uebernehmen, daten.get("ordner"), daten.get("projekt"),
                                               daten.get("titel"))
            except rechnen.Pruefungsfehler as ex:
                _fehler(ex, 422)
            except KeyError as ex:
                _fehler(ex.args[0] if ex.args else ex, 404)
            except (ValueError, RuntimeError, OSError, TypeError) as ex:
                _fehler(ex)
        if not isinstance(daten, dict) or daten.get("art") != "platine":
            _fehler(ValueError("JSON nur mit art = „platine“ oder „fertig“ (3D-Modelle als Datei-Upload im Feld „modell“)"))
        try:
            return await run_in_threadpool(rechnen.platine_anlegen, daten.get("ordner"), daten.get("platte_mm"),
                                           daten.get("traeger_mm"), daten.get("name"))
        except (ValueError, RuntimeError, OSError, TypeError, IndexError) as ex:
            _fehler(ex)
    form = await request.form()
    modell = form.get("modell")
    if modell is None or not hasattr(modell, "read"):
        _fehler(ValueError("Feld „modell“ (Datei) fehlt"))
    try:
        d = rechnen.anlegen(getattr(modell, "filename", None) or "modell.stl", await modell.read())
    except ValueError as ex:
        _fehler(ex)
    return rechnen.starten(d["id"], "analyse")


@app.get("/api/cam/{pid}")
def cam_lesen(pid: str):
    return rechnen.lesen(pid)


@app.post("/api/cam/{pid}/rechnen")
def cam_rechnen(pid: str, daten: dict = Body(...)):
    try:
        profil = daten.get("material_profil", "holz")
        wz = {k: rechnen.werkzeug_fuer(v, profil) for k, v in (daten.get("werkzeuge") or {}).items() if v}
        if "schruppen" not in wz:
            raise ValueError("Ein Fräser zum Schruppen muss gewählt sein")
        auftrag = {"name": daten.get("name"), "titel": daten.get("titel") or daten.get("name"),
                   "lage": daten.get("lage", "+Z"), "drehung_z": daten.get("drehung_z"),
                   "skala": float(daten.get("skala", 1.0)),
                   "material": {"name": daten.get("material_name") or rechnen.MATERIAL[profil]["name"],
                                "profil": profil},
                   "stock": daten["stock"], "teil_lage": daten.get("teil_lage") or {},
                   "modus": daten.get("modus", "ausschneiden"), "halten": daten.get("halten", "stege"),
                   "qualitaet": daten.get("qualitaet", "normal"), "werkzeuge": wz}
        return rechnen.starten(pid, "rechnen", auftrag)
    except (ValueError, RuntimeError, KeyError) as ex:
        _fehler(ex)


@app.get("/api/cam/{pid}/bild")
def cam_bild(pid: str, name: str):
    p = rechnen.ordner(pid)
    for q in (p / "analyse" / Path(name).name, p / "aus" / Path(name).name):
        if q.is_file() and q.suffix.lower() == ".png":
            return FileResponse(q)
    raise HTTPException(404)


@app.get("/api/cam/{pid}/datei")
def cam_datei(pid: str, name: str):
    q = rechnen.ordner(pid) / "aus" / Path(name).name
    if not q.is_file():
        raise HTTPException(404)
    return FileResponse(q, media_type="text/plain; charset=utf-8")


@app.get("/api/cam/{pid}/bahn")
def cam_bahn(pid: str, datei: str):
    q = rechnen.ordner(pid) / "aus" / Path(datei).name
    if not q.is_file():
        raise HTTPException(404)
    return bahn.fuer_ansicht(bahn.lesen(q))


@app.post("/api/cam/{pid}/abgeben")
def cam_abgeben(pid: str, daten: dict = Body(default={})):
    try:
        return rechnen.abgeben(pid, daten.get("projekt"))
    except Exception as ex:  # noqa: BLE001
        _fehler(ex)


# ------------------------------------------------------------------------------------------ Hand laser
# Photos are kept only in the app data (handlaser.py). Image and preview go only to the app page.
_PRIVAT = {"Cache-Control": "no-store, private"}


@app.get("/api/hand")
def hand_liste():
    return {"auftraege": handlaser.liste(), "vorlagen": handlaser.VORLAGEN, "kennlinien": handlaser.kennlinien(),
            "feinheiten": list(handlaser.FEINHEITEN), "teststreifen": handlaser.teststreifen_layout(),
            "fraeser": [{"id": f, "name": fraeser.katalog().get(f, {}).get("name", f),
                         "dose": fraeser.katalog().get(f, {}).get("dose", ""),
                         "da": f in {t["id"] for t in fraeser.verfuegbar()}} for f in handlaser.FRAESER_WAHL]}


@app.post("/api/hand")
def hand_neu(daten: dict = Body(default={})):
    return handlaser.neu(daten.get("vorlage") or "frei")


@app.get("/api/hand/{aid}")
def hand_lesen(aid: str):
    return handlaser.lesen(aid)


@app.post("/api/hand/{aid}")
def hand_speichern(aid: str, daten: dict = Body(...)):
    return handlaser.speichern(aid, daten)


@app.delete("/api/hand/{aid}")
def hand_loeschen(aid: str):
    try:
        return handlaser.loeschen(aid)
    except RuntimeError as ex:
        _fehler(ex)


@app.post("/api/hand/{aid}/bild")
async def hand_bild(aid: str, bild: UploadFile = File(...)):
    try:
        return handlaser.bild_speichern(aid, bild.filename or "bild.jpg", await bild.read())
    except ValueError as ex:
        _fehler(ex)


@app.get("/api/hand/{aid}/bild")
def hand_bild_lesen(aid: str):
    return FileResponse(handlaser.bild_pfad(aid), headers=_PRIVAT)


@app.post("/api/hand/{aid}/raster")
async def hand_raster(aid: str, request: Request, nx: int, ny: int):
    daten = await request.body()
    try:
        return handlaser.raster_speichern(aid, nx, ny, daten)
    except ValueError as ex:
        _fehler(ex)


@app.post("/api/hand/{aid}/rechnen")
def hand_rechnen(aid: str):
    try:
        return handlaser.rechnen_starten(aid)
    except RuntimeError as ex:
        _fehler(ex)


@app.post("/api/hand/{aid}/nur-fraesen")
def hand_nur_fraesen(aid: str):
    """Only the milling path (without laser) as its own folder <name>_nur_ausfraesen."""
    try:
        return handlaser.rechnen_starten(aid, nur_fraesen=True)
    except RuntimeError as ex:
        _fehler(ex)


@app.get("/api/hand/{aid}/vorschau")
def hand_vorschau(aid: str):
    return FileResponse(handlaser.vorschau_pfad(aid), media_type="image/png", headers=_PRIVAT)


@app.post("/api/hand-test")
def hand_test(daten: dict = Body(...)):
    try:
        return handlaser.test_rechnen(daten.get("material"), daten.get("dicke") or 3.0)
    except (ValueError, RuntimeError) as ex:
        _fehler(ex)


@app.post("/api/hand-kennlinie")
def hand_kennlinie(daten: dict = Body(...)):
    try:
        return handlaser.kennlinie_setzen(daten.get("material"), daten.get("f"), daten.get("feld_a"), daten.get("feld_b"))
    except (ValueError, TypeError) as ex:
        _fehler(ex)


# ------------------------------------------------------------------------------------------ Bestand, Wissen
@app.get("/api/bits")
def bits():
    kat = fraeser.katalog()
    gemeldet = feedback.offene_bestandsmeldungen()
    out = []
    for b in fraeser.bestand():
        t = kat.get(b["fraeser"], {})
        out.append({"id": b["fraeser"], "name": t.get("name", b["fraeser"]), "typ": t.get("typ"), "d": t.get("d"),
                    "l": t.get("l"), "dose": t.get("dose", ""), "etikett": t.get("etikett", ""),
                    "erkennung": t.get("erkennung", ""), "status": b.get("status"), "anzahl": b.get("anzahl"),
                    "zustand": b.get("zustand", ""), "herkunft": b.get("herkunft", ""),
                    "bestaetigt": b.get("bestaetigt", False), "holz": bool((t.get("schnitt") or {}).get("holz")),
                    "gemeldet": gemeldet.get(b["fraeser"], []) if b.get("status") == "bestand" else []})
    return out


def _bestand_offen():
    """Does vibeFab run this list itself? Only where it lies in its own folder and is writable (werkstatt_einstellungen.fraese_an)."""
    return bool(os.environ.get("VIBEMILL_STAMM")) and os.access(fraeser.BESTAND, os.W_OK) and os.access(fraeser.BESTAND.parent, os.W_OK)


@app.get("/api/bits/katalog")
def bits_katalog():
    da = {b["fraeser"]: b["anzahl"] for b in fraeser.bestand() if b.get("status") == "bestand"}
    return {"schreibbar": _bestand_offen(), "fraeser": [
        {"id": t["id"], "name": t["name"], "typ": t["typ"], "d": t["d"], "l": t["l"], "dose": t.get("dose", ""), "etikett": t.get("etikett", ""), "fuer": t.get("fuer", []), "hersteller": t.get("hersteller", ""),
         "anzahl": da.get(t["id"], 0)} for t in fraeser.katalog().values()]}


@app.post("/api/bits/setzen")
def bits_setzen(daten: dict = Body(...)):
    """How many of a catalog tool are in stock."""
    if not _bestand_offen():
        raise HTTPException(409, "Diese Liste wird anderswo geführt.")
    try:
        n = max(0, min(999, int(daten.get("anzahl") or 0)))
        fraeser.setzen(str(daten.get("fraeser") or ""), anzahl=n, status="bestand", zustand="neu" if n else None, bestaetigt=True)
        return bits_katalog()
    except (KeyError, ValueError) as ex:
        _fehler(ValueError(str(ex)))


@app.post("/api/bits/verbraucht")
def bit_verbraucht(daten: dict = Body(...)):
    """The user reports at the machine: a piece is broken or used up. This is the user's statement (stock changes only on their word). The app does not write to daten/bestand.toml itself but puts a package in the mailbox; a session enters it."""
    try:
        return feedback.bestand_melden(daten["fraeser"], daten.get("grund", "gebrochen"))
    except ValueError as ex:
        _fehler(ex)


@app.get("/api/regeln")
def regeln_liste(q: str = ""):
    q = q.lower().strip()
    out = []
    for r in regeln.laden():
        text = " ".join(str(r.get(k, "")) for k in ("id", "titel", "text", "quelle")).lower()
        if not q or all(w in text for w in q.split()):
            out.append({k: r.get(k, "") for k in ("id", "titel", "text", "stufe", "quelle")})
    return out


@app.post("/api/erkenntnis")
def erkenntnis_melden(daten: dict = Body(...)):
    try:
        return feedback.erkenntnis_melden(daten["text"], projekt=daten.get("projekt", ""), beleg=daten.get("beleg", ""))
    except ValueError as ex:
        _fehler(ex)


def _still(f):
    try:
        f()
    except Exception:  # noqa: BLE001 - nur Vorwärmen
        pass


def main():
    import uvicorn
    ap = argparse.ArgumentParser(description="vibemill-app (Web-Oberfläche)")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--testbetrieb", action="store_true",
                    help="Oberfläche ausprobieren, während der Container die echte App ist: kein Wächter, nichts an "
                         "Fräsarchiv, Telegram, HA oder die Fräse")
    a = ap.parse_args()
    if a.testbetrieb:
        os.environ["VIBEMILL_TESTBETRIEB"] = "1"
        print("vibemill-app im TESTBETRIEB: schreibt nichts nach außen")
    else:
        carvera.starten()                                  # Persistent connection to the mill (stage 1: read only)
        lauf.Waechter().start()
        schlange.starten()                                 # Upload queue (at night / when set to "Free")
    # Laser detection of the tags reads each .nc file once (about 10 s over SMB): do it at startup, not on first open;
    # also fill the remembered folder list
    threading.Thread(target=lambda: (_still(_mappen_vorwaermen), _still(mappen.ablauf_vorwaermen)), daemon=True).start()
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()

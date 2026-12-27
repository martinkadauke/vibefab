# -*- coding: utf-8 -*-
"""Mill: listen to the broadcast (on/free/busy) and upload a READY folder. Never start, never move.

Uploading runs in the background via vibemill.hochladen.hochladen_wartend (lease 'carvera', N03/N04: knocks only when the broadcast says 'free'). If the Makera app on the tablet is connected, the upload waits until it is disconnected.
"""
import datetime as dt
import os
import threading
import time
import uuid

from .. import hochladen, pfade
from . import mappen

_lock = threading.Lock()
_rundruf = {"zeit": 0.0, "daten": None}
_uploads = {}
_halt = {}                      # uid → threading.Event (⏹ per upload; kept out of _uploads, which is sent out as JSON)


def rundruf(max_alter=12.0):
    with _lock:
        if time.time() - _rundruf["zeit"] < max_alter:
            return _rundruf["daten"]
        if any(u["laeuft"] for u in _uploads.values()):
            return _rundruf["daten"]        # During an upload the mill sends no broadcast (E20261115-07)
    d = hochladen.lies_rundruf(2.5)
    with _lock:
        _rundruf.update({"zeit": time.time(), "daten": d})
    return d


def hochladen_starten(mid, warten_min=30, nur=None, eintrag=None):
    """nur: only these files (queue); eintrag: id of the queue entry (display only)."""
    if os.environ.get("VIBEMILL_TESTBETRIEB") == "1":
        raise RuntimeError("Testbetrieb: Hochladen auf die Fräse ist gesperrt")
    # Read only auftrag.json, do not call mappen.mappe(): it reads all G-code files (a relief with 11 files, ~150 MB, next to running renders made the command line give up after 10 s). The reply must come at once; the rest runs in the thread.
    a = mappen._lies_json(mappen.ordner_fuer(mid) / "auftrag.json") or {}
    if not a.get("quelle"):
        raise RuntimeError("Die Mappe nennt keinen Job-Ordner (quelle) – hochladen geht nur mit vibemill bereit")
    with _lock:
        for alt in _uploads.values():           # the same folder is already uploading (e.g. a retry after a timeout): do not start a second one
            if alt["laeuft"] and alt["mappe"] == mid:
                return dict(alt, schon=True)
        uid = uuid.uuid4().hex[:8]
        _halt[uid] = halt = threading.Event()   # separate ⏹ signal per upload (a global STOP used to hit all of them)
        u = {"id": uid, "mappe": mid, "quelle": a["quelle"], "laeuft": True, "log": [], "bericht": None,
             "start": dt.datetime.now().strftime("%H:%M:%S"), "nur": list(nur) if nur else None, "eintrag": eintrag}
        _uploads[uid] = u

    def melden(text):
        u["log"].append(text)

    def lauf():
        hochladen.halt_fuer_thread(halt)
        try:
            melden("Prüfe BEREIT und höre auf die Fräse …")
            # Hand-run laser: folder and log in the app data (mappen.HAND), never on the NAS
            cnc = mappen.HAND if mappen.ist_hand(mid) else None
            r = hochladen.hochladen_wartend(pfade.lokal(a["quelle"]), warten_min, melden=melden, cnc=cnc, nur=nur)
            u["bericht"] = r
            melden(hochladen.bericht(r))
        except Exception as ex:  # noqa: BLE001
            melden("Fehler: %s" % ex)
            u["bericht"] = {"ok": False, "fehlt": [str(ex)]}
        finally:
            u["laeuft"] = False
    threading.Thread(target=lauf, daemon=True).start()
    return u


def upload(uid):
    return _uploads[uid]


def anhalten(uid=None, pause=True):
    """⏹ Stop uploading (the global stop also aborted an upload that was only waiting for the mill). uid: exactly this upload. Without it: the one currently connected to the mill (🔒 ⏹ in the app), including a rotated copy; waiting ones keep going. Stopped means no new attempt, not even from the command line.
    pause=False (only with uid): a session replaces an outdated upload, so the queue does not pause."""
    if uid:
        with _lock:
            if uid not in _uploads:
                raise KeyError(uid)
            u = _uploads[uid]
            if not pause:
                u["ohne_pause"] = True
            _halt[uid].set()
            if u["laeuft"]:
                u["log"].append("⏹ angehalten")
        return {"ok": True, "angehalten": [uid] if u["laeuft"] else []}
    return {"ok": True, "angehalten": ["aktiv"] if hochladen.aktiven_anhalten() else []}


def uploads():
    """Die letzten 10 Uploads, neuester zuletzt (GET /api/hochladen: nach einem Abbruch nachsehen, ob schon einer läuft)."""
    with _lock:
        return [dict(u, log=u["log"][-8:]) for u in list(_uploads.values())[-10:]]

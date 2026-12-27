# -*- coding: utf-8 -*-
"""Rotated versions after re-measuring the towers (the board never sits exactly the same after the epoxy cures, because of the dowel pins; 0.05 mm at the edge is already 0.017° at 281 × 190).

If the re-measurement yields a rotation that amounts to more than DREH_AB at the board, every later .nc of the folder starts as a rotated copy <name>_gedreht.nc (vibemill/drehen.py, point-by-point cross-check via bahn.lesen). The copy is stored in the app data under gedreht/<folder>/ and on the card next to the original. Right after re-measuring, vibemill uploads the copies in the background (only when "Ready" with no job, over the persistent connection); at startup the MD5 is compared as for the original.
"""
import datetime as dt
import hashlib
import json
import os
import threading
import time
from pathlib import Path

from .. import drehen, hochladen, post_carvera
from . import bahn, carvera, mappen

ORDNER = mappen.APP_DATEN / "gedreht"
DREH_AB = 0.01                 # mm at the board edge: below this, shifting is enough (no copy, no upload)
WARTEN_S = 30 * 60             # how long the upload waits for "Ready"

_lock = threading.RLock()
_laden = {}                    # Mappe → {"laeuft", "dateien": {datei: text}, "fehler"}


def name(datei):
    return Path(datei).stem + "_gedreht.nc"


def noetig(korr):
    return bool(korr and korr.get("drehen") and korr.get("drehpunkt") and abs(korr.get("drehung_grad") or 0) > 0)


def drehpunkt_fuer(korr, versatz_nc):
    """Pivot in the coordinates of this .nc: measured with the offset of the measurement (zero point anchor 1 + v)."""
    c, v = korr["drehpunkt"], korr.get("versatz") or versatz_nc
    return [c[0] + v[0] - versatz_nc[0], c[1] + v[1] - versatz_nc[1]]


def vorbereiten(mid, datei, korr, versatz_nc, kartenordner):
    """Writes the rotated copy (or reuses one that already fits) and checks it against the original.
    → {lokal, karte, name, grad, drehpunkt, md5, kb, abweichung_mm}; raises drehen.Fehler if it cannot be done."""
    quelle = mappen.nc_pfad(mid, datei)
    roh = quelle.read_bytes()
    sha = hashlib.sha256(roh).hexdigest()
    grad = float(korr["drehung_grad"])
    dp = [round(v, 4) for v in drehpunkt_fuer(korr, versatz_nc)]
    ziel = ORDNER / mappen.ordner_fuer(mid).name / name(datei)
    merk = ziel.with_suffix(".json")
    schluessel = {"quelle_sha256": sha, "grad": grad, "drehpunkt": dp}
    with _lock:
        alt = mappen._lies_json(merk) or {}
        if ziel.exists() and all(alt.get(k) == v for k, v in schluessel.items()):
            daten = ziel.read_bytes()
            if hashlib.md5(daten).hexdigest() == alt.get("md5"):
                return dict(alt, lokal=str(ziel), karte="%s/%s" % (kartenordner, name(datei)), name=name(datei))
        text = drehen.drehen(roh.decode("latin-1"), grad, dp, notiz="Nachmessen %s, Quelle %s" % (korr.get("zeit", ""), datei))
        text = post_carvera.kuerzen(text)    # [M03] modal like the post, lines are kept
        daten = text.encode("latin-1")
        ziel.parent.mkdir(parents=True, exist_ok=True)
        tmp = ziel.with_suffix(".tmp")
        tmp.write_bytes(daten)
        tmp.replace(ziel)
        abw = drehen.vergleichen(bahn.lesen(quelle), bahn.lesen(ziel), grad, dp)
        e = dict(schluessel, md5=hashlib.md5(daten).hexdigest(), kb=len(daten) // 1024, abweichung_mm=round(abw, 5),
                 zeit=dt.datetime.now().strftime("%Y-%m-%d %H:%M"))
        mappen._schreiben(merk, e)
        return dict(e, lokal=str(ziel), karte="%s/%s" % (kartenordner, name(datei)), name=name(datei))


def alle_fuer(mid, von=None):
    """Copies of all .nc files of the folder whose correction is rotated (von = only those after this re-measurement).
    → [(file, info or None, error)]"""
    m = mappen.mappe(mid)
    kartenordner = "%s/%s" % (hochladen.ZIEL, hochladen.ordnername(m["name"]))
    out = []
    from .steuerung import _versatz
    for d in m["dateien"]:
        k = d.get("korrektur")
        if not noetig(k) or (von and k.get("von") != von) or (d.get("blatt") or {}).get("taster_3d"):
            continue
        try:
            out.append((d["datei"], vorbereiten(mid, d["datei"], k, _versatz((d.get("blatt") or {}).get("origin")),
                                                kartenordner), ""))
        except (drehen.Fehler, OSError, KeyError) as ex:
            out.append((d["datei"], None, str(ex)))
    return out


def zustand(mid):
    with _lock:
        z = _laden.get(mid)
        return json.loads(json.dumps(z)) if z else None


def _setzen(mid, datei, text):
    with _lock:
        _laden[mid]["dateien"][datei] = text


def hochladen_starten(mid, liste=None):
    """Uploads the rotated copies to the card in the background (a copy that is already identical there is skipped).
    liste = [(file, info, error)] from alle_fuer(); without it: all of the folder."""
    halt = threading.Event()                    # separate ⏹ signal (no longer STOP for all)
    with _lock:
        if (_laden.get(mid) or {}).get("laeuft"):
            return zustand(mid)
        _laden[mid] = {"laeuft": True, "dateien": {}, "fehler": "", "start": time.strftime("%H:%M:%S")}
    if os.environ.get("VIBEMILL_TESTBETRIEB") == "1":
        with _lock:
            _laden[mid].update(laeuft=False, fehler="Testbetrieb: nicht hochgeladen")
        return zustand(mid)

    def lauf():
        hochladen.halt_fuer_thread(halt)
        try:
            ls = liste if liste is not None else alle_fuer(mid)
            for datei, info, fehler in ls:
                _setzen(mid, datei, ("⛔ " + fehler) if fehler else "wartet")
            for datei, info, fehler in ls:
                if info:
                    _eine(mid, datei, info)
        except Exception as ex:  # noqa: BLE001
            with _lock:
                _laden[mid]["fehler"] = str(ex)[:300]
        finally:
            with _lock:
                _laden[mid]["laeuft"] = False
    threading.Thread(target=lauf, name="gedreht-hochladen", daemon=True).start()
    return zustand(mid)


def _eine(mid, datei, info):
    from . import lauf
    frist = time.monotonic() + WARTEN_S
    daten = Path(info["lokal"]).read_bytes()
    while True:
        if hochladen.angehalten():
            _setzen(mid, datei, "⏹ angehalten")
            return
        v = carvera.VERBINDUNG
        s = (v.status if v is not None else None) or {}
        from . import brettcheck, fahren, hoehenkarte, messen
        frei = (v is not None and getattr(v, "leihen", None) and v.zustand == "verbunden"
                and s.get("zustand_roh") == "Idle" and not s.get("auftrag_laeuft")
                and lauf.zustand().get("status") not in ("gestartet", "laeuft", "pause")
                # never during probing: borrowing the connection pauses the status query
                and not (messen.laeuft() or hoehenkarte.laeuft() or brettcheck.laeuft() or fahren._heim["laeuft"]))
        marke = None
        if frei:
            try:
                marke = carvera.belegen("gedreht", "Gedrehte Kopie hochladen %s" % datei)
            except carvera.Belegt:
                frei = False
        if frei:
            f = v.leihen(marke=marke)
            if f is None:
                carvera.freigeben(marke)
            if f is not None:
                hochladen._aktiv["halt"] = getattr(hochladen._lokal, "halt", None)    # ⏹ am 🔒 trifft diesen
                try:
                    if f.md5_auf_karte(info["karte"]) == info["md5"]:
                        _setzen(mid, datei, "✓ schon drauf")
                        return
                    _setzen(mid, datei, "lädt (%d KB) …" % info["kb"])
                    f.ordner_anlegen(info["karte"].rsplit("/", 1)[0])
                    t0 = time.monotonic()
                    f.hochladen(info["karte"], daten)
                    ok = f.md5_auf_karte(info["karte"]) == info["md5"]
                    _setzen(mid, datei, ("✓ drauf (%.0f s)" % (time.monotonic() - t0)) if ok else "⛔ MD5 auf der Karte weicht ab")
                    return
                except Exception as ex:  # noqa: BLE001 - WLAN, Zeitablauf: nochmal, solange Zeit ist
                    _setzen(mid, datei, "wartet (%s)" % str(ex)[:120])
                finally:
                    hochladen._aktiv["halt"] = None
                    f.schliessen()
                    carvera.freigeben(marke)
        if time.monotonic() > frist:
            _setzen(mid, datei, "⛔ nicht hochgeladen: die Fräse war %d min nicht frei" % (WARTEN_S // 60))
            return
        time.sleep(5)


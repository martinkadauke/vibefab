# -*- coding: utf-8 -*-
"""Upload queue. Uploads from different sessions are queued here instead of being sent repeatedly in several versions; one button releases the mill for download, and the order can be changed by hand and is suggested automatically.

- One entry per file on the card (folder + file). A new version replaces the entry; it does not add a second one. The current state of the job folder is always what gets loaded (hochladen() checks BEREIT and SHA only when sending); anything the card already has with the same MD5 is skipped.
- Loading starts only when the mill is idle (connected, Bereit, no job, not occupied, not lent, no run) and
  · the user pressed "Free" (valid until the queue is empty or a job starts), or
  · it is night (23-7 h) and the mill has been idle for NACHT_RUHE_S, or
  · the entry is "jetzt" (the next job that is being waited for: `vibemill hochladen --jetzt`).
- ⏹ on a queue upload pauses the queue until "Free" or the next night. `grund` then says since when and why. A session that only replaces an outdated upload stops with {"id": …, "pause": false}: then nothing is paused (a session stop at night once silently blocked the whole night).
"""
import datetime as dt
import os
import re
import threading
import time
import uuid

from .. import hochladen, pfade
from . import carvera, fraese, lauf, mappen

DATEI = mappen.APP_DATEN / "warteschlange.json"
NACHT = (23, 7)                  # from 23 to 7 h the queue loads by itself
NACHT_RUHE_S = 600               # … if the mill has been idle that long (user between two jobs at the board)
KB_S = 18.0                      # measured (13-20 KB/s over Wi-Fi)
TAKT_S = 15.0
FERTIG_HALTEN_S = 24 * 3600      # how long finished entries stay visible
# Once a week the server backup briefly stops the service. A half file would stay recorded and be resumed afterwards, but an hour of loading would be wasted. VIBEMILL_RUHE = "Di 00:00 45" (day, start, minutes; several separated by ;): anything that would not finish by then begins only afterwards. "Jetzt" always goes.
RUHE = os.environ.get("VIBEMILL_RUHE", "")
TAGE = ("mo", "di", "mi", "do", "fr", "sa", "so")
_lock = threading.RLock()
_still_seit = None               # since when the mill has been continuously idle (for the night)


# ------------------------------------------------------------------------------------------ Datei
def _laden():
    d = mappen._lies_json(DATEI) or {}
    d.setdefault("eintraege", [])
    d.setdefault("freigabe", None)
    d.setdefault("pause_bis", None)
    return d


def _speichern(d):
    mappen._schreiben(DATEI, d)


def _jetzt():
    return dt.datetime.now().astimezone()


def _iso(t=None):
    return (t or _jetzt()).isoformat(timespec="seconds")


def _nummer(datei):
    k = ""
    for c in datei:
        if not c.isdigit():
            break
        k += c
    return int(k) if k else 999


# ------------------------------------------------------------------------------------------ Vorschlag
def _naechster():
    """(Mappe, Datei) des nächsten Jobs laut Lauf, sonst (Mappe des Laufs, None)."""
    try:
        z = lauf.zustand()
    except Exception:  # noqa: BLE001
        return None, None
    n = z.get("naechster_job") or {}
    return z.get("mappe"), n.get("datei")


def _schluessel(e, gruppen, mappe_lauf, naechste):
    """Suggestion: "jetzt" first, then the next job according to the run, then the folder currently being milled (in file order), then the other folders in the order of their first entry; within each folder by number."""
    return (not e.get("jetzt"), not (e["mappe"] == mappe_lauf and e["datei"] == naechste),
            e["mappe"] != mappe_lauf, gruppen.get(e["mappe"], e["seit"]), _nummer(e["datei"]), e["datei"])


def _gruppen(eintraege):
    g = {}
    for e in eintraege:
        g[e["mappe"]] = min(g.get(e["mappe"], e["seit"]), e["seit"])
    return g


def _einordnen(liste, neu):
    """Insert a new entry into the list of waiting entries (possibly sorted by hand) according to the suggestion."""
    mappe_lauf, naechste = _naechster()
    g = _gruppen(liste + [neu])
    k = _schluessel(neu, g, mappe_lauf, naechste)
    for i, e in enumerate(liste):
        if e["status"] == "wartet" and _schluessel(e, g, mappe_lauf, naechste) > k:
            liste.insert(i, neu)
            return
    liste.append(neu)


def vorschlag():
    """↺ alle Wartenden nach dem Vorschlag sortieren (Handsortierung verwerfen)."""
    with _lock:
        d = _laden()
        mappe_lauf, naechste = _naechster()
        g = _gruppen(d["eintraege"])
        wartend = sorted((e for e in d["eintraege"] if e["status"] == "wartet"),
                         key=lambda e: _schluessel(e, g, mappe_lauf, naechste))
        rest = [e for e in d["eintraege"] if e["status"] != "wartet"]
        d["eintraege"] = [e for e in rest if e["status"] == "laedt"] + wartend + [e for e in rest if e["status"] != "laedt"]
        _speichern(d)
        return zeigen()


def reihenfolge(ids):
    """Handsortierung: ids in der neuen Reihenfolge (fehlende behalten ihre relative Lage hinten)."""
    with _lock:
        d = _laden()
        nach_id = {e["id"]: e for e in d["eintraege"]}
        neu = [nach_id[i] for i in ids if i in nach_id]
        neu += [e for e in d["eintraege"] if e["id"] not in set(ids)]
        d["eintraege"] = neu
        _speichern(d)
        return zeigen()


# ------------------------------------------------------------------------------------------ Einreihen
def einreihen(mid, dateien=None, von="", jetzt=False):
    """Queue a folder (or only the given `dateien` from it). One entry per file; a new version replaces the old one.
    → {"neu": [...], "ersetzt": [...], "schon_drauf": [...], "eintraege": [...]}"""
    a = mappen._lies_json(mappen.ordner_fuer(mid) / "auftrag.json") or {}
    if not a.get("quelle"):
        raise RuntimeError("Die Mappe %s nennt keinen Job-Ordner (quelle) – erst vibemill bereit" % mid)
    alle = {x["datei"]: x for x in a.get("dateien") or []}
    wahl = list(dateien) if dateien else sorted(alle)
    fehlen = [x for x in wahl if x not in alle]
    if fehlen:
        raise RuntimeError("Nicht in der Mappe: %s" % ", ".join(fehlen))
    ziel = "%s/%s" % (hochladen.ZIEL, hochladen.ordnername(a.get("name") or mappen.ordner_fuer(mid).name))
    cnc = mappen.HAND if mappen.ist_hand(mid) else pfade.CNC
    erg = {"neu": [], "ersetzt": [], "schon_drauf": []}
    from . import karte as kartenstand                     # here: the card reads the queue itself
    with _lock:
        d = _laden()
        for datei in wahl:
            x = alle[datei]
            karte = "%s/%s" % (ziel, datei)
            oben = hochladen.eintrag_fuer(cnc, karte)
            alt = next((e for e in d["eintraege"] if e["karte"] == karte and e["status"] in ("wartet", "fehler",
                                                                                            "angehalten")), None)
            # in 💾 Carvera: deleted from the card since the upload, so no longer on it
            if (oben and oben.get("sha256") == x.get("sha256") and not hochladen.offen(karte)
                    and not kartenstand.geloescht_seit(karte, oben.get("zeit", ""))):
                erg["schon_drauf"].append(datei)
                if alt:
                    d["eintraege"].remove(alt)
                continue
            e = {"id": uuid.uuid4().hex[:8], "mappe": mid, "datei": datei, "karte": karte, "titel": a.get("titel", ""),
                 "bytes": int(x.get("bytes") or 0), "sha256": x.get("sha256", ""), "von": von, "seit": _iso(),
                 "jetzt": bool(jetzt), "status": "wartet", "meldung": "", "upload": None, "ende": None}
            if alt:                                         # neue Fassung: an derselben Stelle ersetzen
                e["id"], e["seit"] = alt["id"], alt["seit"]
                e["jetzt"] = bool(jetzt or alt.get("jetzt"))
                d["eintraege"][d["eintraege"].index(alt)] = e
                erg["ersetzt"].append(datei)
            elif jetzt:
                d["eintraege"].insert(_erste_wartende(d["eintraege"]), e)
                erg["neu"].append(datei)
            else:
                _einordnen(d["eintraege"], e)
                erg["neu"].append(datei)
        _speichern(d)
    erg.update(zeigen())
    return erg


def _erste_wartende(liste):
    return next((i for i, e in enumerate(liste) if e["status"] == "wartet"), len(liste))


def entfernen(eid):
    with _lock:
        d = _laden()
        e = next((e for e in d["eintraege"] if e["id"] == eid), None)
        if e is None:
            raise KeyError(eid)
        if e["status"] == "laedt":
            raise RuntimeError("Lädt gerade – erst ⏹")
        d["eintraege"].remove(e)
        _speichern(d)
        return zeigen()


def nochmal(eid):
    """Fehler/angehalten → wieder wartend (an derselben Stelle)."""
    with _lock:
        d = _laden()
        e = next((e for e in d["eintraege"] if e["id"] == eid), None)
        if e is None:
            raise KeyError(eid)
        if e["status"] in ("fehler", "angehalten", "fertig"):
            e.update(status="wartet", meldung="", upload=None, ende=None)
        _speichern(d)
        return zeigen()


def freigeben(an=True):
    """The button "Mill free for upload" (on) or back again (off)."""
    with _lock:
        d = _laden()
        d["freigabe"] = {"seit": _iso()} if an else None
        if an:
            d["pause_bis"] = d["pause_grund"] = None
        _speichern(d)
    if an:
        threading.Thread(target=_takt, daemon=True).start()
    return zeigen()


# ------------------------------------------------------------------------------------------ Zustand
def _nacht(t=None):
    h = (t or _jetzt()).hour
    return h >= NACHT[0] or h < NACHT[1]


def _naechste_nacht(t):
    n = t.replace(hour=NACHT[0], minute=0, second=0, microsecond=0)
    return n if n > t + dt.timedelta(hours=1) else n + dt.timedelta(days=1)


def _ruhe(jetzt, text=None):
    """(start, end) of the current or next quiet period, None if there is none."""
    alle = []
    for m in re.finditer(r"\b(mo|di|mi|do|fr|sa|so)\s+(\d{1,2}):(\d\d)\s+(\d{1,3})\b", (RUHE if text is None else text).lower()):
        tag = jetzt.replace(hour=int(m[2]) % 24, minute=int(m[3]) % 60, second=0, microsecond=0)
        tag += dt.timedelta(days=(TAGE.index(m[1]) - jetzt.weekday()) % 7)
        for v in (tag - dt.timedelta(days=7), tag, tag + dt.timedelta(days=7)):
            alle.append((v, v + dt.timedelta(minutes=int(m[4]))))
    return min((r for r in alle if r[1] > jetzt), default=None)


def _passt_davor(e, jetzt, text=None):
    """Will this entry finish before the quiet period? Calculated with a fifth of margin and two minutes."""
    r = _ruhe(jetzt, text)
    return not r or jetzt + dt.timedelta(minutes=e["bytes"] / 1024.0 / KB_S / 60.0 * 1.2 + 2) < r[0]


def fraese_steht():
    """(idle, grund). Idle = connected, Bereit, no job, not occupied, not lent, no run, no upload."""
    v = carvera.VERBINDUNG
    if v is None:
        return False, "keine Verbindung"
    k = v.kurz()
    if k.get("verbindung") != "verbunden" or not k.get("frisch"):
        return False, "Fräse nicht verbunden"
    if k.get("geliehen"):
        return False, "Fräse geliehen"
    if k.get("belegt"):
        return False, "Fräse belegt"
    if k.get("auftrag_laeuft"):
        return False, "fräst"
    if k.get("zustand") != "Bereit":
        return False, "Fräse: %s" % (k.get("zustand") or "?")
    try:
        if lauf.zustand().get("status") in ("laeuft", "pause", "gestartet"):
            return False, "Lauf aktiv"
    except Exception:  # noqa: BLE001
        pass
    if any(u["laeuft"] for u in fraese.uploads()):
        return False, "lädt schon"
    return True, ""


def anzahl():
    """Waiting + loading entries (number on ⇪ in the navigation)."""
    with _lock:
        return sum(1 for e in _laden()["eintraege"] if e["status"] in ("wartet", "laedt"))


def zeigen():
    with _lock:
        d = _laden()
    jetzt = _jetzt()
    steht, grund = fraese_steht()
    wartend = [e for e in d["eintraege"] if e["status"] == "wartet"]
    pause = d.get("pause_bis") and d["pause_bis"] > _iso(jetzt)
    offen = [e for e in d["eintraege"] if e["status"] in ("wartet", "fehler", "angehalten")]
    if any(e["status"] == "laedt" for e in d["eintraege"]):
        stand = "laedt"
    elif pause and offen and not any(e.get("jetzt") for e in wartend):
        stand = "pause"
    elif not wartend:
        stand = "leer"
    elif not (d["freigabe"] or _nacht(jetzt) or any(e.get("jetzt") for e in wartend)):
        stand = "wartet_freigabe"
    elif not steht:
        stand = "wartet_fraese"
    elif not any(e.get("jetzt") or _passt_davor(e, jetzt) for e in wartend):
        stand = "wartet_fraese"
        grund = "Sicherung des Servers um %s, danach geht es weiter" % _ruhe(jetzt)[0].strftime("%H:%M")
    else:
        stand = "gleich"
    if stand == "pause":       # grund was "", so the queue stayed stopped after a ⏹ at night until 23 h
        bis = dt.datetime.fromisoformat(d["pause_bis"])
        grund = "gesperrt bis %s%s (%s) – ▶ Frei hebt auf" % (
            "" if bis.date() == jetzt.date() else bis.strftime("%d.%m. "), bis.strftime("%H:%M"),
            d.get("pause_grund") or "⏹ Stopp")
    for e in d["eintraege"]:
        e["minuten"] = round(e["bytes"] / 1024.0 / KB_S / 60.0, 1)
        if e["status"] == "laedt":                     # progress bar in 💾 Carvera
            e["fortschritt"] = hochladen.fortschritt(e.get("karte"))
    return {"eintraege": d["eintraege"], "freigabe": d["freigabe"], "pause_bis": d.get("pause_bis") if pause else None,
            "pause_grund": d.get("pause_grund") if pause else None,
            "nacht": list(NACHT), "ist_nacht": _nacht(jetzt), "stand": stand, "grund": grund, "steht": steht,
            "kb_s": KB_S, "summe_bytes": sum(e["bytes"] for e in wartend),
            "summe_min": round(sum(e["bytes"] for e in wartend) / 1024.0 / KB_S / 60.0, 1)}


# ------------------------------------------------------------------------------------------ Läufer
def _takt():
    """One step: evaluate the running upload, otherwise start the next one if the window is open."""
    global _still_seit
    with _lock:
        d = _laden()
        geaendert = False
        jetzt = _jetzt()
        # 1) laufender Eintrag fertig?
        for e in d["eintraege"]:
            if e["status"] != "laedt":
                continue
            try:
                u = fraese.upload(e["upload"])
            except KeyError:                                 # app restarted: the upload is gone
                e.update(status="wartet", meldung="App neu gestartet, nochmal", upload=None)
                geaendert = True
                continue
            if u["laeuft"]:
                continue
            r = u.get("bericht") or {}
            datei = next((x for x in r.get("dateien") or [] if x.get("datei") == e["datei"]), {})
            if r.get("ok"):
                e.update(status="fertig", meldung=datei.get("status") or "drauf", ende=_iso(jetzt))
            elif r.get("angehalten") and u.get("ohne_pause"):
                e.update(status="angehalten", meldung="⏹ (Sitzung, ohne Pause)", ende=_iso(jetzt))   # see anhalten()
            elif r.get("angehalten"):
                e.update(status="angehalten", meldung="⏹", ende=_iso(jetzt))
                d["freigabe"] = None                         # the user wants the mill: do not continue right away
                d["pause_bis"] = _iso(_naechste_nacht(jetzt))
                d["pause_grund"] = "⏹ %s %s" % (jetzt.strftime("%H:%M"), e["datei"])   # make the reason visible
            elif r.get("spaeter"):
                e.update(status="wartet", meldung=(r.get("fehlt") or ["später"])[-1], upload=None)
            else:
                e.update(status="fehler", meldung="; ".join(r.get("fehlt") or ["?"])[:300], ende=_iso(jetzt))
            geaendert = True
        # 2) Clean up: remove finished entries after one day
        grenze = _iso(jetzt - dt.timedelta(seconds=FERTIG_HALTEN_S))
        vorher = len(d["eintraege"])
        d["eintraege"] = [e for e in d["eintraege"] if e["status"] != "fertig" or (e.get("ende") or "") > grenze]
        geaendert |= len(d["eintraege"]) != vorher
        wartend = [e for e in d["eintraege"] if e["status"] == "wartet"]
        laedt = any(e["status"] == "laedt" for e in d["eintraege"])
        steht, _ = fraese_steht()
        _still_seit = (_still_seit or time.monotonic()) if steht else None
        v = carvera.VERBINDUNG
        if d["freigabe"] and v is not None and (v.kurz().get("auftrag_laeuft")):
            d["freigabe"] = None                             # the user is milling again
            geaendert = True
        if d["freigabe"] and not wartend and not laedt:
            d["freigabe"] = None                             # alles drauf
            geaendert = True
        # 3) start the next one?
        pause = d.get("pause_bis") and d["pause_bis"] > _iso(jetzt)
        kandidat = None
        if wartend and not laedt and steht:
            jetzt_e = next((e for e in wartend if e.get("jetzt")), None)
            if jetzt_e:
                kandidat = jetzt_e
            elif _kette_nur_jetzt():
                pass                                         # ⛓ Chain: no foreign upload occupies the mill
            elif not pause and (d["freigabe"] or (_nacht(jetzt) and _still_seit is not None
                                                    and time.monotonic() - _still_seit >= NACHT_RUHE_S)):
                kandidat = next((e for e in wartend if _passt_davor(e, jetzt)), None)
        if kandidat is not None:
            try:
                u = fraese.hochladen_starten(kandidat["mappe"], 0, nur=[kandidat["datei"]], eintrag=kandidat["id"])
                kandidat.update(status="laedt", upload=u["id"], meldung="", ende=None)
            except Exception as ex:  # noqa: BLE001
                kandidat.update(status="fehler", meldung=str(ex)[:300], ende=_iso(jetzt))
            geaendert = True
        if geaendert:
            _speichern(d)


def _kette_nur_jetzt():
    try:
        from . import kette
        return kette.nur_jetzt()
    except Exception:  # noqa: BLE001
        return False


def starten():
    def schleife():
        while True:
            try:
                _takt()
            except Exception as ex:  # noqa: BLE001 - der Läufer darf nie sterben
                print("Warteschlange: %s" % ex, flush=True)
            time.sleep(TAKT_S)
    threading.Thread(target=schleife, daemon=True, name="warteschlange").start()

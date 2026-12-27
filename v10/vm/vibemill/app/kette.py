# -*- coding: utf-8 -*-
"""⛓ Chain: vibemill starts the next job of the same folder by itself. The work is split into separate jobs, and vibemill takes over starting the next one on its own, because the touch-off does not need to be repeated if the bit is not broken.

- A chain = folder + files in milling order (POST /api/kette). It stays active until the last file is done, the user ends it (■), or a link ends abnormally.
- Normal means: the run reports "done", the mill reports "Ready" without a job, no alarm, no tool-break guard since the start of the link, and the last reported program line is at the end of the file (last cutting line).
- Then the chain fetches the next file onto the card (queue with "now"; while a chain runs, the queue loads only "now" entries so no foreign upload occupies the mill) and starts it as soon as it is on the card by MD5, through the same start as the app (steuerung.starten) and only if the start plan shows "♻️ Z taken over" with no warning, no problems and no order warning. Otherwise the chain stops (Telegram). Never silently different from usual.
- ✓ at the tool change (switch `bestaetigen`, OFF until the user agrees; rule M13 "always ask for the tool"): if the mill in a link waits for exactly the tool that was already measured in this chain, vibemill confirms (M490.2). The mill measures it again and the tool-break guard compares with the first measurement of the chain (carvera.py).
- The guard does not reset its first measurement between two links (aktiv_fuer).
"""
import threading
import time

from . import carvera, mappen

DATEI = mappen.APP_DATEN / "kette.json"
LAUFEND = ("gestartet", "laeuft", "pause")
BESTAETIGEN_NACH_S = 5.0        # how long the mill has been waiting in the tool change before vibemill gives ✓
START_VERSUCHE = 6              # "try again right away" (status, connection busy) this many times, then stop
_lock = threading.RLock()
_k = {"geladen": False, "daten": None}
_arbeit = {"laeuft": False}
_tool_seit = {}                 # key of the tool change → since when the mill has been waiting there


# ------------------------------------------------------------------------------------------ Zustand
def _lesen():
    with _lock:
        if not _k["geladen"]:
            _k["daten"] = mappen._lies_json(DATEI) or None
            _k["geladen"] = True
        return _k["daten"]


def _schreiben(k):
    with _lock:
        _k["daten"], _k["geladen"] = k, True
        mappen._schreiben(DATEI, k)


def _log(k, text):
    k["log"] = (k.get("log") or []) + [{"zeit": time.time(), "text": text}]
    k["log"] = k["log"][-60:]
    try:
        from . import lauf
        with lauf._lock:                    # never call from a thread that already holds lauf._lock
            lauf._melden("⛓ " + text, "info")
    except Exception:  # noqa: BLE001
        pass


def zeigen():
    k = _lesen()
    if not k:
        return {"aktiv": False}
    return dict(k, log=(k.get("log") or [])[-12:])


def aktiv_fuer(mid):
    """Is a chain of this folder running? (tool-break guard: do not reset the first measurement)"""
    k = _lesen()
    return bool(k and k.get("aktiv") and k.get("mappe") == mid)


def nur_jetzt():
    """While a chain runs, the queue loads only "now" entries (the next job of the chain)."""
    k = _lesen()
    return bool(k and k.get("aktiv"))


def setzen(mid, dateien, bestaetigen=False, von=""):
    dateien = [str(x) for x in dateien or []]
    if not mid or len(dateien) < 2:
        raise RuntimeError("Eine Kette braucht eine Mappe und mindestens zwei Dateien")
    if len(set(dateien)) != len(dateien):
        raise RuntimeError("Eine Datei steht doppelt in der Kette")
    a = mappen._lies_json(mappen.ordner_fuer(mid) / "auftrag.json") or {}
    da = {x["datei"] for x in a.get("dateien") or []}
    fehlen = [x for x in dateien if x not in da]
    if fehlen:
        raise RuntimeError("Nicht in der Mappe %s: %s" % (mid, ", ".join(fehlen)))
    k = {"aktiv": True, "mappe": mid, "dateien": dateien, "bestaetigen": bool(bestaetigen), "seit": time.time(),
         "von": von, "stand": "wartet", "grund": "", "glied_seit": {}, "bestaetigt": [], "log": []}
    _log(k, "Kette %s: %s%s" % (mid.split("/")[-1], " → ".join(dateien), " · ✓ selbst" if bestaetigen else ""))
    _schreiben(k)
    return zeigen()


def bestaetigen_setzen(an, von=""):
    k = _lesen()
    if not k or not k.get("aktiv"):
        raise RuntimeError("Es läuft keine Kette")
    k["bestaetigen"] = bool(an)
    _log(k, "✓ am Werkzeugwechsel %s (%s)" % ("gibt vibemill selbst" if an else "gibst du", von or "?"))
    _schreiben(k)
    return zeigen()


def beenden(grund, von="nutzer", telegram=False):
    k = _lesen()
    if not k or not k.get("aktiv"):
        return zeigen()
    k.update(aktiv=False, stand="angehalten" if von != "fertig" else "fertig", grund=grund, ende=time.time())
    _log(k, ("Kette fertig: " if von == "fertig" else "Kette angehalten: ") + grund)
    _schreiben(k)
    if telegram:
        text = ("⛓✅ Kette fertig: %s" if von == "fertig" else "⛓🛑 Kette angehalten: %s") % grund
        if von != "fertig":
            try:                                            # ⏯ wo weitermachen (app/fortsetzen.py)
                from . import fortsetzen, lauf
                d = lauf._z.get("datei")
                if d in k["dateien"]:
                    e = fortsetzen.stelle(k["mappe"], d).get("empfehlung")
                    if e:
                        text += "\n⏯ Weiter ab KP %d in %s (Zeile %d)" % (e["n"], d, e["zeile"])
            except Exception:  # noqa: BLE001
                pass
        _telegram(k, text)
    return zeigen()


def _telegram(k, text):
    try:
        from . import lauf
        lauf.telegram_merken("kette|%d|%d" % (int(k.get("seit") or 0), int(time.time())), text, "/#/live",
                             mappe=k.get("mappe"))
    except Exception:  # noqa: BLE001
        pass


# ------------------------------------------------------------------------------------------ Wächter (jede Sekunde)
def wachen():
    """From lauf.Waechter: stop the chain, give ✓, and after a normal end fetch and start the next link."""
    k = _lesen()
    if not k or not k.get("aktiv"):
        return
    from . import lauf
    z = lauf._z
    v = carvera.VERBINDUNG
    st = (v.status or {}) if v is not None and v.frisch(10.0) else {}
    datei, status = z.get("datei"), z.get("status")
    gs = (k.get("glied_seit") or {}).get(datei) or k.get("seit") or 0
    # 1) something did not run normally → stop
    la = getattr(v, "laengen_alarm", None) if v is not None else None
    if la and la.get("zeit", 0) >= (k.get("seit") or 0):
        beenden("Werkzeugbruch-Wache: %s" % la.get("text"), "wache", telegram=True)
        return
    if z.get("mappe") != k["mappe"]:
        if status in LAUFEND:
            beenden("ein Job einer anderen Mappe läuft (%s)" % z.get("mappe"), "lauf", telegram=True)
        return
    if datei not in k["dateien"]:
        if status in LAUFEND:
            beenden("%s gehört nicht zur Kette" % datei, "lauf", telegram=True)
        return
    if status in LAUFEND and st.get("zustand_roh") == "Alarm":
        beenden("Alarm in %s: %s" % (datei, st.get("halt_grund_text") or "?"), "alarm", telegram=True)
        return
    if status in LAUFEND:
        if k.get("stand") != "laeuft" or k.get("glied") != datei:
            k.update(stand="laeuft", glied=datei, grund="")
            _schreiben(k)
        if k.get("bestaetigen"):
            _bestaetigen(k, v, st, datei)
        return
    if status != "fertig" or _arbeit["laeuft"]:
        return
    i = k["dateien"].index(datei)
    if (k.get("fertig") or {}).get(datei) is None:
        gut, warum = normal_beendet(z, datei, st, gs)
        if not gut:
            beenden("%s endete nicht normal (%s)" % (datei, warum), "lauf", telegram=True)
            return
        k.setdefault("fertig", {})[datei] = time.time()
        _log(k, "%s normal fertig" % datei)
        _schreiben(k)
    if i == len(k["dateien"]) - 1:
        beenden("alle %d Jobs gelaufen (%s)" % (len(k["dateien"]), " → ".join(k["dateien"])), "fertig", telegram=True)
        return
    nxt = k["dateien"][i + 1]
    _arbeit["laeuft"] = True
    threading.Thread(target=_weiter, args=(nxt,), daemon=True, name="kette").start()


def normal_beendet(z, datei, st, seit):
    """(ok, why). See header: done, Ready, no alarm, no guard, last line at the end of the file."""
    if st.get("zustand_roh") != "Idle" or st.get("auftrag_laeuft"):
        return False, "die Fräse meldet „%s“" % (st.get("zustand") or st.get("zustand_roh") or "nichts")
    v = carvera.VERBINDUNG
    la = getattr(v, "laengen_alarm", None) if v is not None else None
    if la and la.get("zeit", 0) >= seit:
        return False, "Werkzeugbruch-Wache"
    f = z.get("fortschritt") or {}
    if f.get("datei") != datei or not f.get("zeile"):
        return False, "keine Programmzeile von der Fräse gesehen"
    try:
        letzte = letzte_schnittzeile(mappen.nc_pfad(z["mappe"], datei))
    except (KeyError, OSError) as ex:
        return False, "Datei nicht lesbar (%s)" % ex
    # the line arrives every second: at the end at most a few hundred short cuts are missing (large files 0.5%)
    toleranz = int(min(max(200, 0.005 * letzte), 0.5 * letzte))
    if int(f["zeile"]) < letzte - toleranz:
        return False, "zuletzt Zeile %d gemeldet, die letzte Schnittzeile ist %d" % (int(f["zeile"]), letzte)
    return True, ""


_schnitt_merk = {}


def letzte_schnittzeile(pfad):
    """Number of the last G1/G2/G3 line (the mill reports in the P field the line of the motion block G1–G3)."""
    import re
    st = pfad.stat()
    schl = (str(pfad), st.st_mtime, st.st_size)
    if _schnitt_merk.get("schl") == schl:
        return _schnitt_merk["zeile"]
    muster, modal, letzte = re.compile(r"(?i)\bG0*([0-3])(?![\d.])"), None, 0
    with open(pfad, encoding="utf-8", errors="replace") as f:
        for nr, zeile in enumerate(f, 1):
            code = re.sub(r"\(.*?\)|;.*", "", zeile)
            g = muster.findall(code)
            if g:
                modal = int(g[-1])
            if modal in (1, 2, 3) and re.search(r"(?i)[XYZAIJ]\s*-?[\d.]", code):
                letzte = nr
    _schnitt_merk.update(schl=schl, zeile=letzte)
    return letzte


def _bestaetigen(k, v, st, datei):
    """✓ at the tool change only for the same tool already measured in this chain (see header)."""
    if v is None or st.get("zustand_roh") != "Tool":
        _tool_seit.clear()
        return
    try:
        ziel = int(round(float(st.get("werkzeug_ziel"))))
    except (TypeError, ValueError):
        return
    erst = (v._lw().get("erst") or {}) if hasattr(v, "_lw") else {}
    if not (1 <= ziel <= 999 and erst and int(erst.get("w", -9)) == ziel and erst.get("datei") in k["dateien"]):
        return                                         # different or unknown tool: the user confirms
    la = getattr(v, "laengen_alarm", None)
    if la and la.get("zeit", 0) >= (k.get("seit") or 0):
        return
    schl = "%s|%d|%s" % (datei, ziel, st.get("auftrag_zeilen"))
    if schl in (k.get("bestaetigt") or []):
        return
    t0 = _tool_seit.setdefault(schl, time.time())
    if time.time() - t0 < BESTAETIGEN_NACH_S:
        return
    from . import steuerung
    try:
        steuerung.befehl("wechsel_ok")
    except Exception as ex:  # noqa: BLE001
        _log(k, "✓ für T%d nicht gesendet: %s" % (ziel, ex))
        return
    k["bestaetigt"] = ((k.get("bestaetigt") or []) + [schl])[-40:]
    _log(k, "✓ T%d in %s selbst bestätigt (steckt seit %s, die Fräse misst es jetzt nach)" % (
        ziel, datei, (erst.get("datei") or "?")))
    _schreiben(k)


def _weiter(nxt):
    """Next link: onto the card (queue "now"), then start like the app with "♻️ Z taken over"."""
    from . import schlange, steuerung
    try:
        k = _lesen()
        mid = k["mappe"]
        k.update(stand="laedt", glied=nxt)
        _schreiben(k)
        # a) onto the card (if it is already loading, do not enqueue again: enqueuing would create a second one)
        e = _eintrag(mid, nxt)
        r = {"schon_drauf": []} if e and e["status"] == "laedt" else schlange.einreihen(mid, [nxt], von="⛓ Kette",
                                                                                         jetzt=True)
        if nxt not in r.get("schon_drauf", []):
            _log(k, "%s wird hochgeladen (Warteschlange, jetzt)" % nxt)
            _schreiben(k)
            while True:
                if not nur_jetzt():
                    return                                  # Kette inzwischen beendet
                e = _eintrag(mid, nxt)
                if e is None or e["status"] == "fertig":
                    break
                if e["status"] in ("fehler", "angehalten"):
                    beenden("Upload von %s: %s" % (nxt, e.get("meldung") or e["status"]), "upload", telegram=True)
                    return
                time.sleep(10)
        # b) start (check the start plan, then the same start as the app; it checks MD5 on the card itself)
        k = _lesen()
        k.update(stand="startet")
        _schreiben(k)
        _lage_nachtragen(k, mid)
        for versuch in range(START_VERSUCHE):
            if not nur_jetzt():
                return
            p = steuerung.startplan(mid, nxt)
            if p.get("probleme"):
                beenden("%s startet nicht: %s" % (nxt, "; ".join(p["probleme"])), "start", telegram=True)
                return
            if p.get("warten"):
                time.sleep(15)
                continue
            z0 = p.get("z0") or {}
            if not z0.get("uebernommen"):
                beenden("%s: Z lässt sich nicht übernehmen (%s) – bitte neu antasten" % (nxt, z0.get("nein") or "?"),
                        "start", telegram=True)
                return
            if p.get("reihenfolge"):
                beenden("%s: Reihenfolge-Warnung (%s)" % (nxt, "; ".join(w["text"] for w in p["reihenfolge"])),
                        "start", telegram=True)
                return
            try:
                steuerung.starten(mid, nxt, z0_uebernehmen=True, reihenfolge_ok=[])
            except RuntimeError as ex:
                text = str(ex)
                if "nochmal" in text or "beschäftigt" in text or "Noch nicht" in text:
                    time.sleep(15)
                    continue
                beenden("%s startet nicht: %s" % (nxt, text), "start", telegram=True)
                return
            k = _lesen()
            k.setdefault("glied_seit", {})[nxt] = time.time()
            k.update(stand="laeuft", glied=nxt)
            _log(k, "%s von selbst gestartet (Z von %s übernommen, keine Probe)" % (
                nxt, ((z0.get("von") or {}).get("quelle") or {}).get("datei") or "?"))
            _schreiben(k)
            _telegram(k, "⛓ %s startet von selbst – Z übernommen, keine Probe.\n%s" % (
                nxt, "Die Fräse fragt gleich nach dem Fräser: vibemill bestätigt selbst, er wird nachgemessen."
                if k.get("bestaetigen") else "Die Fräse fragt gleich nach dem Fräser: bitte ✓ in vibemill "
                                             "(steckt schon, nicht tauschen)."))
            return
        beenden("%s: Start %d× verschoben (Fräse nicht bereit)" % (nxt, START_VERSUCHE), "start", telegram=True)
    except Exception as ex:  # noqa: BLE001 - die Kette darf nie still hängen
        beenden("Fehler beim nächsten Glied %s: %s" % (nxt, ex), "fehler", telegram=True)
    finally:
        _arbeit["laeuft"] = False


def _lage_nachtragen(k, mid):
    """Handover: a file may have run with a vibemill version that did not store Z on the 4th axis (z0-achse4 came later), so z0.json has no position for this folder. If the bridge has verified that G54 Z stayed the same during that file (lage_nachtragen), the chain adds that file's position (z_null.nachtragen: status and start plan, sends nothing). Otherwise the start plan does not take it over and the chain stops."""
    if not k.get("lage_nachtragen"):
        return
    from . import lauf, z_null
    r = z_null._lesen()
    if r and r.get("mappe") == mid:
        return
    try:
        z_null.nachtragen(mid, lauf._z.get("datei"))
        _log(k, "Lage von %s nachgetragen (G54 Z %s, von der Brücke geprüft)" % (lauf._z.get("datei"),
                                                                              k.get("lage_nachtragen")))
    except Exception as ex:  # noqa: BLE001
        _log(k, "Lage nicht nachgetragen: %s" % ex)
    k.pop("lage_nachtragen", None)
    _schreiben(k)


def _eintrag(mid, datei):
    from . import schlange
    with schlange._lock:
        d = schlange._laden()
    es = [e for e in d["eintraege"] if e["mappe"] == mid and e["datei"] == datei]
    return es[-1] if es else None

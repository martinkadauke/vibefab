# -*- coding: utf-8 -*-
"""Recompute placeholder jobs in situ: on the compute server, never on the PC, never in the server process.

This must run in vibemill on the server, not on a Windows PC, which is not always available. No shadow IT: everything runs in Docker, so it is traceable what was computed when, on the compute server, for all milling projects.

The planning stores in the placeholder (einrichten.json, mappen.platzhalter) how to compute:
  "03_….nc": {"ausstehend": true, "wartet_auf": "01_….nc", "grund": "…", "sitzung": "…",
              "rechnen": {"skript": "Projects/<Projekt>/rechnen/<skript>.py",
                          "args": ["4", "{mappe}", "--brett", "{brett}", "--mdf", "{mdf}", "--aus", "{aus}"],
                          "umgebung": "cam-py312", "ram": 4, "zeit": 15, "etiketten": {"kachel": "4"}}}
- skript: lives under Documents\\\\Projects (the package: script, frozen generators, data, README, acceptance test).
  The compute server reads it read-only with --nas Projects as /nas/Projects/….
- {mappe}: the job folder on the NAS (/nas/Projects/…, read-only). {aus}: output folder; everything in it is put by vibemill
  into the job folder with the same relative path (only on exit 0).
- Measured values as files, only those that appear in args: {brett} board-check log of the measuring job (wartet_auf), like
  GET /api/fraese/brettcheck/protokoll · {mdf} height map of the spoilboard, like GET /api/opferplatte ·
  {messungen} all measurements of external jobs of this folder (towers …), as in messen.json.
- Exit 0 = job is in {aus} · 2 = measurement missing · 3 = check failed · 4 = environment does not fit · otherwise error.
  A line "KURZ: …" in the output goes into the Telegram message (e.g. "KURZ: Brett 25,16 mm").
- Labels on the compute server: projekt, zweck=insitu, job=<file>, mappe=<job folder>, quelle=vibemill-app (+ etiketten).
Flow: measuring job done (lauf.hinweise) or 🧮 in the app → compute server (rank 1, the user waits at the board) → {aus} into
the job folder → ready → upload "now" (queue) → Telegram. If anything goes wrong, the lock stays; Telegram and
mailbox package "rechnen" carry the output for the planning session.

Precompute: rechnen.vorab in the placeholder (mappen.vorab_spec), so the computation can be sent to the compute server from typed-in dimensions before it is needed. Top rule: a file made from typed dimensions is never milled until the real measurement has confirmed it. Until then it exists only in the app data (VORAB_ORDNER): not in the job folder, not in the folder, not in the queue, not on the card; no ready, no upload, no Telegram, no mailbox. When the real computation arrives, vibemill first computes only the dimension from the real measurement (mass_args, --nur-mass, last line "MASS {…}"). If every dimension is within its tolerance and the seal still holds, the precomputed result is adopted, otherwise it is fully computed – also on any error in the comparison. If the precomputation is still running, it is aborted: the real one wins.
"""
import hashlib
import json
import os
import re
import shutil
import threading
import time
import traceback
import urllib.parse
import uuid
from pathlib import Path

from .. import extern, pfade
from . import mappen

UMGEBUNG = os.environ.get("VIBEMILL_NACHRECHNEN_UMGEBUNG", "cam-py312")   # compute server doc: RECHENKNECHT_INSITU_CAM.md
STAND_DATEI = mappen.APP_DATEN / "nachrechnen.json"
ARBEIT = mappen.APP_DATEN / "nachrechnen"
DOKUMENTE = pfade.NAS                    # script and job folder are below it (Projects/…)
HOCHLADEN_FRIST_S = 20 * 60              # how long the Telegram message waits for the upload
TAKT_S = 10.0
CODES = {2: "Messung fehlt", 3: "Prüfung fehlgeschlagen", 4: "Umgebung im Rechenknecht passt nicht",
         75: "Rechenknecht nicht erreichbar", 76: "zu wenig Speicher (RAM-Grenze)", 77: "Zeitgrenze überschritten"}
MESSWERTE = {"{brett}": "brett.json", "{mdf}": "mdf.json", "{messungen}": "messungen.json"}
_lock = threading.Lock()
_stand = None                            # Key "folder|file" → {state, since, end, message, code, short, …}
VORAB_DATEI = mappen.APP_DATEN / "vorab.json"
VORAB_ORDNER = mappen.APP_DATEN / "vorab"   # per placeholder <hash>/aus: the preliminary result, until the measurement confirms it
_vorab = None                            # Key as in _stand → {state, values, since, end, message, rk_job, seal, …}


# ------------------------------------------------------------------------------------------ Stand
def _schl(mid, datei):
    return "%s|%s" % (mid, datei)


def _laden():
    """Unter _lock. Beim ersten Mal: was beim Neustart noch rechnete, gilt als abgebrochen."""
    global _stand
    if _stand is None:
        _stand = mappen._lies_json(STAND_DATEI) or {}
        for st in _stand.values():
            if st.get("zustand") == "laeuft":
                st.update(zustand="fehler", meldung="vibemill wurde während der Rechnung neu gestartet", ende=time.time())
            elif st.get("zustand") == "hochladen":
                st.update(zustand="fertig", meldung="nach dem Neustart: Upload läuft in ⇪ weiter", ende=time.time())
    return _stand


def _setzen(k, **werte):
    with _lock:
        st = _laden().setdefault(k, {})
        st.update(werte)
        mappen._schreiben(STAND_DATEI, _stand)
        return dict(st)


def versuch(st):
    """ID of a calculation attempt for Telegram keys (ms: two quick attempts stay distinct)."""
    return "%d" % int(float((st or {}).get("seit") or 0) * 1000)


def stand_von(mid, datei):
    """State of the last calculation for this placeholder, or None (for the app, lock text, Telegram)."""
    with _lock:
        st = _laden().get(_schl(mid, datei))
        return dict(st) if st else None


# ------------------------------------------------------------------------------------------ Namen
def job_name(datei, *weg):
    """Same as jobName in app.js: drop the project's number and words, turn ae into ä after a consonant, capitalize the first word."""
    raus = {x for x in re.split(r"[\s_-]+", " ".join(str(w or "") for w in weg).lower()) if x}
    s = re.sub(r"\.(nc|md)$", "", str(datei or ""), flags=re.I)
    s = re.sub(r"^EXTERN[_-]", "", re.sub(r"^\d+[_-]?", "", s), flags=re.I)
    w = [x for x in re.split(r"[_-]+", s) if x]
    rest = [x for x in w if x.lower() not in raus]
    gross = {"a": "ä", "o": "ö", "u": "ü", "A": "Ä", "O": "Ö", "U": "Ü"}
    teile = [re.sub(r"([^aeiouq])(a|o|u)e(?!ll)", lambda m: m.group(1) + gross[m.group(2)], x, flags=re.I)
             for x in (rest or w)]
    if teile:
        teile[0] = teile[0][:1].upper() + teile[0][1:]
    if len(teile) > 1 and len(teile[0]) == 1:
        teile[1] = teile[1][:1].upper() + teile[1][1:]
    return " ".join(teile)


def titel_aus(m, datei):
    """"05 Vorne planen schruppen": number as in the app's jobs list (.nc files, external ones and placeholders together)."""
    if not m:
        return Path(str(datei)).stem
    namen = {d["datei"] for d in m.get("dateien") or []} | {x["datei"] for x in m.get("extern") or []}
    namen |= {x["datei"] for x in m.get("ausstehend") or []} | {datei}
    nr = sorted(namen, key=extern.reihe).index(datei) + 1
    return "%02d %s" % (nr, job_name(datei, m.get("projekt", ""), m.get("werkstueck", "")))


def _titel(mid, datei):
    try:
        return titel_aus(mappen.mappe(mid), datei)
    except Exception:  # noqa: BLE001
        return Path(str(datei)).stem


# ------------------------------------------------------------------------------------------ Start
def _platzhalter(mid, datei):
    """(auftrag, Eintrag in einrichten.json, geprüftes rechnen, Job-Ordner lokal, Job-Ordner relativ zu Documents)."""
    if mappen.ist_hand(mid):
        raise ValueError("Laser von Hand rechnet vibemill nicht nach")
    m = mappen.ordner_fuer(mid)
    a = mappen._lies_json(m / "auftrag.json") or {}
    e = ((mappen.einrichten(m, a) or {}).get("dateien") or {}).get(datei)
    if not isinstance(e, dict) or not e.get("ausstehend"):
        raise KeyError("%s ist in %s kein Platzhalter" % (datei, mid))
    sp = mappen.rechnen_spec(e)
    if not sp:
        raise ValueError("%s hat kein gültiges „rechnen“ in einrichten.json (skript unter Projects/…, args als Liste)"
                         % datei)
    quelle = pfade.lokal(a.get("quelle") or "")
    try:
        rel = quelle.resolve().relative_to(Path(DOKUMENTE).resolve())
    except (ValueError, OSError):
        rel = None
    if not a.get("quelle") or rel is None or not rel.parts or rel.parts[0].lower() != "projects":
        raise ValueError("Der Job-Ordner (quelle) liegt nicht unter Documents\\Projects – der Rechenknecht kann ihn "
                         "nicht lesen: %s" % a.get("quelle"))
    return a, e, sp, quelle, rel


def starten(mid, datei, mess="", von="app", im_hintergrund=True):
    """Start the calculation for the placeholder datei. → state. Errors (no placeholder, already running) are raised as exceptions."""
    a, e, sp, quelle, rel = _platzhalter(mid, datei)
    mess = mess or str(e.get("wartet_auf") or "")
    k = _schl(mid, datei)
    with _lock:
        alt = _laden().get(k)
        if alt and alt.get("zustand") in ("laeuft", "hochladen"):
            raise RuntimeError("%s wird schon gerechnet" % datei)
        # gerechnet = start of the last calculation that succeeded: mappen.eigene_sperre compares it with the last
        # run of the measuring job, even if a later attempt fails
        ok = (alt or {}).get("gerechnet")
        if ok is None and (alt or {}).get("zustand") == "fertig":
            ok = alt.get("seit")
        st = {"zustand": "laeuft", "seit": time.time(), "ende": None, "meldung": "wird beim Rechenknecht eingereicht",
              "code": None, "kurz": "", "postfach": "", "rk_job": "", "von": von, "mess": mess, "dateien": [],
              "gerechnet": ok}
        _stand[k] = st
        mappen._schreiben(STAND_DATEI, _stand)
    t = threading.Thread(target=_lauf, args=(k, mid, datei, mess, a, e, sp, quelle, rel), daemon=True,
                         name="nachrechnen")
    if im_hintergrund:
        t.start()
    else:
        t.run()
    return stand_von(mid, datei)


# ------------------------------------------------------------------------------------------ Rechnung
def _messwerte(w, sp, mid, mess):
    """Write only the measurement files named in args. → list of file names."""
    from . import brettcheck, hoehenkarte
    text = " ".join(sp["args"])
    out = []
    for platz, name in MESSWERTE.items():
        if platz not in text:
            continue
        if platz == "{brett}":
            daten = {"mappe": mid, "datei": mess, "eintraege": brettcheck.protokoll_lesen(mid, mess or None)}
        elif platz == "{mdf}":
            daten = hoehenkarte.zustand()
            # After a restart "lauf" is empty; the stored map has points relative to mitte_abs. Converted back to absolute
            # they equal the measured values (137 of 137 identical in a check); the relief needs them absolute.
            k = hoehenkarte.lesen() or {}
            lauf = daten.get("lauf") or {}
            if not lauf.get("punkte") and k.get("punkte") and k.get("mitte_abs") is not None:
                daten["lauf"] = dict(lauf, punkte=[[p[0], p[1], round(p[2] + k["mitte_abs"], 4)] for p in k["punkte"]],
                                     punkte_aus="karte " + str(k.get("zeit") or ""))
        else:
            from . import messen
            daten = {"mappe": mid, "messungen": messen._lies().get(mappen.ordner_fuer(mid).name) or {}}
        (w / name).write_text(json.dumps(daten, ensure_ascii=False, indent=1), encoding="utf-8")
        out.append(name)
    return out


def _zurueck(aus, quelle):
    """Copy everything from {aus} with the same relative path into the job folder; only new or changed files. → relative list."""
    out = []
    for f in sorted(p for p in Path(aus).rglob("*") if p.is_file()):
        rel = f.relative_to(aus)
        if ".." in rel.parts or rel.parts[0] in ("__pycache__",) or f.suffix == ".pyc":
            continue
        z = quelle / rel
        if z.is_file() and z.read_bytes() == f.read_bytes():
            continue
        z.parent.mkdir(parents=True, exist_ok=True)
        tmp = z.with_name(z.name + ".vibemill-neu")
        shutil.copyfile(f, tmp)
        os.replace(tmp, z)
        out.append(rel.as_posix())
    return out


def _zeile(ausgabe, *vorn):
    """Last line that starts with one of the prefixes (prefix removed), otherwise ""."""
    for z in reversed(str(ausgabe or "").splitlines()):
        for p in vorn:
            if z.strip().startswith(p):
                return z.strip()[len(p):].strip()
    return ""


def _letzte(text):
    z = [x.strip() for x in str(text or "").splitlines() if x.strip()]
    return z[-1][:200] if z else ""


def _etikett(v):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", str(v))[:60].strip("_") or "x"


def _lauf(k, mid, datei, mess, a, e, sp, quelle, rel):
    from .. import bereit as bereit_mod
    from . import feedback, rechnen
    w = ARBEIT / uuid.uuid4().hex[:10]
    titel, ausgabe, code = Path(datei).stem, "", None
    try:
        titel = _titel(mid, datei)
        if not (DOKUMENTE / sp["skript"]).is_file():
            return _fehler(k, mid, datei, mess, e, titel, "Skript fehlt: %s" % sp["skript"], "", None)
        (w / "aus").mkdir(parents=True)
        dateien = _messwerte(w, sp, mid, mess)
        etik = _etiketten(a, e, sp, datei, quelle, "insitu")
        # Calculated in advance? First only the dimension from the real measurement, then accept it or calculate fully
        vorab_aus, vorab_kurz = _vorab_abgleich(k, mid, datei, mess, e, sp, rel, etik)
        if vorab_aus is not None:
            ausgabe, code = "KURZ: %s" % vorab_kurz, 0
            neu = _zurueck(vorab_aus, quelle)
            shutil.rmtree(vorab_aus.parent, ignore_errors=True)
            _setzen(k, meldung="bereit … (vorab gerechnet, Maße bestätigt)", dateien=neu, vorab="uebernommen")
        else:
            befehl = ["python", "-I", "-X", "utf8", "/nas/" + sp["skript"]] + _args(sp["args"], rel)
            _setzen(k, meldung="Rechenknecht (%s) …" % (sp["umgebung"] or UMGEBUNG))
            code, job, text = rechnen._rk(w, sp["umgebung"] or UMGEBUNG, befehl, etik, "aus", ram=sp["ram"],
                                         zeit=sp["zeit"], rang=1, dateien=dateien, nas=["Projects"],
                                         melden=lambda t: _setzen(k, meldung=t))
            ausgabe = "\n".join(x for x in ((job.get("stdout") or ""), (job.get("stderr") or "")) if x) or text
            if job.get("id"):
                _setzen(k, rk_job=job["id"])
            if not job.get("id"):
                return _fehler(k, mid, datei, mess, e, titel, "Rechenknecht nimmt den Job nicht an: %s" % (
                    _letzte(text) or "Code %s" % code), text, code)
            if code != 0:
                grund = CODES.get(code, "Fehler (Exit %s)" % code)
                z = _zeile(ausgabe, "PRÜFUNG:", "MESSUNG FEHLT:", "UMGEBUNG:") or _letzte(ausgabe)
                return _fehler(k, mid, datei, mess, e, titel, "%s: %s" % (grund, z) if z else grund, ausgabe, code)
            if not (w / "aus" / datei).is_file():
                return _fehler(k, mid, datei, mess, e, titel, "Exit 0, aber %s liegt nicht in {aus}" % datei, ausgabe, code)
            neu = _zurueck(w / "aus", quelle)
            _setzen(k, meldung="bereit …", dateien=neu)
        b = bereit_mod.bereit(quelle, cnc=mappen.cnc())
        if not b.get("bereit"):
            return _fehler(k, mid, datei, mess, e, titel, "NICHT BEREIT: %s" % "; ".join(b.get("fehlt") or ["?"])[:300],
                           ausgabe + "\n\n" + bereit_mod.bericht(b), code)
        ziel = (b.get("gebaut") or [mid])[0].replace("\\", "/")
        kurz = _zeile(ausgabe, "KURZ:")[:80]
        _cache_leeren()
        st = _setzen(k, zustand="hochladen", meldung="⇪ wird hochgeladen", kurz=kurz, code=0,
                     gerechnet=(stand_von(mid, datei) or {}).get("seit"))
        ok, wie = _hochladen(ziel, datei)
        st = _setzen(k, zustand="fertig", ende=time.time(), meldung="gerechnet · " + wie)
        from . import lauf
        lauf.telegram_merken("gerechnet|%s|%s|%s" % (mess, datei, versuch(st)),
                             "🧮 %s gerechnet%s · %s" % (titel, " (%s)" % kurz if kurz else "",
                                                       "auf der Fräse · jetzt starten" if ok else wie),
                             "/#/start?mappe=%s&datei=%s" % (urllib.parse.quote(ziel, safe=""),
                                                             urllib.parse.quote(datei, safe="")), mappe=ziel)
    except Exception as ex:  # noqa: BLE001 - nie still: Sperre bleibt, Claude bekommt die Ausgabe
        _fehler(k, mid, datei, mess, e, titel, "Fehler in vibemill: %s" % ex,
                (ausgabe + "\n\n" if ausgabe else "") + traceback.format_exc(), code)
    finally:
        shutil.rmtree(w, ignore_errors=True)


def _args(liste, rel, extra=None):
    """Platzhalter in args ersetzen: {mappe} → Job-Ordner unter /nas, {aus}, Messdateien, extra ({masse} …)."""
    nas_mappe = "/nas/" + "/".join(rel.parts)
    out = []
    for x in liste:
        x = x.replace("{mappe}", nas_mappe).replace("{aus}", "aus")
        for platz, name in list(MESSWERTE.items()) + list((extra or {}).items()):
            x = x.replace(platz, name)
        out.append(x)
    return out


def _etiketten(a, e, sp, datei, quelle, zweck):
    from . import feedback
    etik = {"quelle": "vibemill-app", "projekt": feedback._projekt_aus(a.get("quelle")) or "vibemill",
            "zweck": zweck, "job": datei, "mappe": quelle.name}
    etik.update(sp.get("etiketten") or {})
    return {_etikett(x): _etikett(y) for x, y in etik.items()}


# ------------------------------------------------------------------------------------------ Preliminary calculation
class Konflikt(RuntimeError):
    """409: measuring job already ran, a calculation is already running, the .nc already exists."""


def _vorab_laden():
    """Under _lock. On the first call: anything that was still calculating at restart counts as failed (no late result)."""
    global _vorab
    if _vorab is None:
        _vorab = mappen._lies_json(VORAB_DATEI) or {}
        for st in _vorab.values():
            if st.get("zustand") == "laeuft":
                st.update(zustand="fehler", meldung="vibemill wurde während der Vorab-Rechnung neu gestartet",
                          ende=time.time())
    return _vorab


def _vorab_ordner(k):
    return VORAB_ORDNER / hashlib.sha256(k.encode("utf-8")).hexdigest()[:16]


def vorab_stand(mid, datei):
    with _lock:
        st = _vorab_laden().get(_schl(mid, datei))
        return dict(st) if st else None


def _vorab_aussen(st):
    if not st:
        return None
    return {x: st.get(x) for x in ("zustand", "werte", "seit", "ende", "meldung", "rk_job", "kurz", "abgleich")}


def vorab_feld(mid, p):
    """Field "vorab" of a placeholder for /api/mappen and /api/mappe: {masse, geht, warum, stand}; None if not given."""
    vs = p.get("vorab_spec")
    if not vs:
        return None
    st, echt = vorab_stand(mid, p["datei"]), stand_von(mid, p["datei"])
    n = Path(p["datei"]).stem
    warum = ("%s liegt schon in der Mappe" % n if p.get("da")
             else "Schon gemessen: vibemill rechnet %s mit den echten Werten" % n if p.get("wartet_gelaufen")
             else "Die echte Rechnung von %s läuft gerade" % n if echt and echt.get("zustand") in ("laeuft", "hochladen")
             else "Die Vorab-Rechnung von %s läuft schon" % n if st and st.get("zustand") == "laeuft" else "")
    return {"masse": vs["masse"], "geht": not warum, "warum": warum, "stand": _vorab_aussen(st)}


def _ph(mid, datei):
    """Placeholder entry like mappen.platzhalter, without reading the whole folder (no G-code)."""
    m = mappen.ordner_fuer(mid)
    a = mappen._lies_json(m / "auftrag.json") or {}
    ph = mappen.platzhalter(mappen.einrichten(m, a), a, mappen.gefraest(m, a))
    p = next((x for x in ph if x["datei"] == datei), None)
    if p is None:
        raise KeyError("%s ist in %s kein Platzhalter" % (datei, mid))
    return p


def _zahl(v):
    return ("%g" % v).replace(".", ",")


def _siegel(mid, sp, vs, werte):
    """SHA-256 over everything the preliminary calculation was based on: einrichten.json (as in mappen.einrichten), the script, the
    checked rechnen including vorab, the values and, with {mdf}, the time of the spoilboard map. Needed because {aus} can bring a whole
    einrichten.json that would otherwise overwrite newer planning changes."""
    from . import hoehenkarte
    m = mappen.ordner_fuer(mid)
    a = mappen._lies_json(m / "auftrag.json") or {}
    einr = m / "einrichten.json"
    if mappen._lies_json(einr) is None and a.get("quelle"):
        einr = pfade.lokal(a["quelle"]) / "einrichten.json"
    h = hashlib.sha256()
    for teil in (einr.read_bytes() if einr.is_file() else b"", (DOKUMENTE / sp["skript"]).read_bytes(),
                 json.dumps([sp, vs], sort_keys=True).encode("utf-8"), json.dumps(werte, sort_keys=True).encode("utf-8")):
        h.update(hashlib.sha256(teil).digest())
    if "{mdf}" in " ".join(vs["args"]):
        h.update(str((hoehenkarte.lesen() or {}).get("zeit") or "").encode("utf-8"))
    return h.hexdigest()


def vorab_starten(mid, datei, werte, von="app", im_hintergrund=True):
    """POST /api/mappe/vorab: check typed dimensions and calculate in advance (rank 2; the real calculation has rank 1).
    → field "vorab". KeyError = 404, ValueError = 400, conflict = 409, each with a German sentence."""
    if mappen.ist_hand(mid):
        raise ValueError("Laser von Hand rechnet vibemill nicht vorab")
    try:
        m = mappen.ordner_fuer(mid)
    except KeyError:
        raise KeyError("Die Mappe %s gibt es nicht (mehr)" % mid)
    a = mappen._lies_json(m / "auftrag.json") or {}
    e = ((mappen.einrichten(m, a) or {}).get("dateien") or {}).get(datei)
    if not isinstance(e, dict) or not e.get("ausstehend"):
        raise KeyError("%s ist in %s kein Platzhalter" % (datei, mid))
    vs = mappen.vorab_spec(e)
    if not vs:
        raise ValueError("%s: die Planung sieht keine Vorab-Rechnung vor (rechnen.vorab in einrichten.json fehlt "
                         "oder ist ungültig)" % Path(datei).stem)
    if not isinstance(werte, dict):
        raise ValueError("Maße fehlen: werte als {id: Zahl}")
    ids = {x["id"] for x in vs["masse"]}
    fremd = sorted(str(x) for x in werte if x not in ids)
    if fremd:
        raise ValueError("Unbekanntes Maß: %s" % ", ".join(fremd))
    sauber = {}
    for x in vs["masse"]:
        if x["id"] not in werte or werte[x["id"]] in (None, ""):
            raise ValueError("%s fehlt" % x["name"])
        v = werte[x["id"]]
        try:
            if isinstance(v, bool):
                raise ValueError
            f = float(str(v).strip().replace(",", "."))
        except ValueError:
            raise ValueError("%s: „%s“ ist keine Zahl" % (x["name"], v))
        if f != f or not x["min"] <= f <= x["max"]:
            raise ValueError("%s: %s liegt außerhalb %s bis %s %s" % (x["name"], _zahl(f), _zahl(x["min"]),
                                                                    _zahl(x["max"]), x["einheit"]))
        sauber[x["id"]] = f
    a, e, sp, quelle, rel = _platzhalter(mid, datei)
    n = Path(datei).stem
    if datei in {d.get("datei") for d in a.get("dateien", [])}:
        raise Konflikt("%s liegt schon in der Mappe" % n)
    w_ = str(e.get("wartet_auf") or "")
    if w_ and mappen.gefraest(m, a).get(w_):
        raise Konflikt("%s ist schon gelaufen: vibemill rechnet %s mit den echten Messwerten" % (Path(w_).stem, n))
    if (stand_von(mid, datei) or {}).get("zustand") in ("laeuft", "hochladen"):
        raise Konflikt("Die echte Rechnung von %s läuft gerade" % n)
    k = _schl(mid, datei)
    siegel = _siegel(mid, sp, vs, sauber)
    with _lock:
        if (_vorab_laden().get(k) or {}).get("zustand") == "laeuft":
            raise Konflikt("Die Vorab-Rechnung von %s läuft schon" % n)
        seit = time.time()
        _vorab[k] = {"zustand": "laeuft", "werte": sauber, "seit": seit, "ende": None, "kurz": "", "rk_job": "",
                     "meldung": "wird beim Rechenknecht eingereicht", "von": von, "siegel": siegel, "abgleich": None}
        mappen._schreiben(VORAB_DATEI, _vorab)
    shutil.rmtree(_vorab_ordner(k), ignore_errors=True)
    t = threading.Thread(target=_vorab_lauf, args=(k, mid, datei, a, e, sp, vs, quelle, rel, seit), daemon=True,
                         name="vorab")
    if im_hintergrund:
        t.start()
    else:
        t.run()
    return vorab_feld(mid, _ph(mid, datei))


def vorab_weg(mid, datei):
    """POST /api/mappe/vorab/weg: discard values and result; a running preliminary calculation is aborted (cancel on the compute server)."""
    try:
        p = _ph(mid, datei)
    except KeyError as ex:
        raise KeyError(ex.args[0] if ex.args and " " in str(ex.args[0]) else "Die Mappe %s gibt es nicht (mehr)" % mid)
    k = _schl(mid, datei)
    with _lock:
        if _vorab_laden().pop(k, None) is not None:
            mappen._schreiben(VORAB_DATEI, _vorab)
    shutil.rmtree(_vorab_ordner(k), ignore_errors=True)
    return vorab_feld(mid, p)


def _vorab_lauf(k, mid, datei, a, e, sp, vs, quelle, rel, seit):
    """Preliminary calculation: like _lauf, but with masse.json instead of the measurement. Result only goes to VORAB_ORDNER. A result that arrives
    after "discard" or after the real calculation started is no longer accepted (seit = attempt)."""
    w = ARBEIT / uuid.uuid4().hex[:10]

    def aktuell():                      # unter _lock
        st = _vorab_laden().get(k)
        return bool(st) and st.get("seit") == seit and st.get("zustand") == "laeuft"

    def setzen(**x):
        with _lock:
            if not aktuell():
                return False
            _vorab[k].update(x)
            mappen._schreiben(VORAB_DATEI, _vorab)
            return True

    def stopp():
        with _lock:
            return not aktuell()
    try:
        if not (DOKUMENTE / sp["skript"]).is_file():
            setzen(zustand="fehler", ende=time.time(), meldung="Skript fehlt: %s" % sp["skript"])
            return
        (w / "aus").mkdir(parents=True)
        with _lock:
            werte = dict((_vorab_laden().get(k) or {}).get("werte") or {})
        (w / "masse.json").write_text(json.dumps(werte, ensure_ascii=False), encoding="utf-8")
        dateien = ["masse.json"] + _messwerte(w, {"args": vs["args"]}, mid, "")
        befehl = ["python", "-I", "-X", "utf8", "/nas/" + sp["skript"]] + _args(vs["args"], rel, {"{masse}": "masse.json"})
        setzen(meldung="Rechenknecht (%s) …" % (sp["umgebung"] or UMGEBUNG))
        code, job, text = rechnen_rk()(w, sp["umgebung"] or UMGEBUNG, befehl, _etiketten(a, e, sp, datei, quelle, "insitu-vorab"),
                                       "aus", ram=sp["ram"], zeit=sp["zeit"], rang=2, dateien=dateien, nas=["Projects"],
                                       melden=lambda t: setzen(meldung=t), stopp=stopp)
        ausgabe = "\n".join(x for x in ((job.get("stdout") or ""), (job.get("stderr") or "")) if x) or text
        if job.get("id"):
            setzen(rk_job=job["id"])
        if not job.get("id"):
            setzen(zustand="fehler", ende=time.time(), code=code,
                   meldung="Rechenknecht nimmt den Job nicht an: %s" % (_letzte(text) or "Code %s" % code))
        elif code != 0:
            grund = CODES.get(code, "Fehler (Exit %s)" % code)
            z = _zeile(ausgabe, "PRÜFUNG:", "MESSUNG FEHLT:", "UMGEBUNG:") or _letzte(ausgabe)
            setzen(zustand="fehler", ende=time.time(), code=code, meldung="%s: %s" % (grund, z) if z else grund)
        elif not (w / "aus" / datei).is_file():
            setzen(zustand="fehler", ende=time.time(), code=code, meldung="Exit 0, aber %s liegt nicht in {aus}" % datei)
        else:
            ziel = _vorab_ordner(k)
            with _lock:
                if not aktuell():
                    return                                     # discarded, or the real calculation came in between
                shutil.rmtree(ziel, ignore_errors=True)
                shutil.copytree(w / "aus", ziel / "aus")
                _vorab[k].update(zustand="gerechnet", ende=time.time(), code=0, meldung="vorab gerechnet",
                                 kurz=_zeile(ausgabe, "KURZ:")[:80])
                mappen._schreiben(VORAB_DATEI, _vorab)
    except Exception as ex:  # noqa: BLE001 - Vorab: nur der Stand, die echte Rechnung bleibt wie sie ist
        setzen(zustand="fehler", ende=time.time(), meldung="Fehler in vibemill: %s" % ex)
    finally:
        shutil.rmtree(w, ignore_errors=True)


def rechnen_rk():
    from . import rechnen
    return rechnen._rk


def _vorab_abgleich(k, mid, datei, mess, e, sp, rel, etik):
    """At the start of the real calculation. → (folder with the preliminary result, KURZ) if the real measurement confirms every dimension
    within its tolerance and the seal is valid, otherwise (None, ""): then _lauf calculates fully. Never
    release anything that was not compared."""
    with _lock:
        st = _vorab_laden().get(k)
        if not st:
            return None, ""
        if st.get("zustand") == "laeuft":
            st.update(zustand="verworfen", ende=time.time(),
                      meldung="Die echte Messung kam vor dem Ende der Vorab-Rechnung: vibemill rechnet voll")
            mappen._schreiben(VORAB_DATEI, _vorab)
            return None, ""
        if st.get("zustand") != "gerechnet":
            return None, ""
        st = dict(st)

    def verwerfen(grund, abgleich=None):
        with _lock:
            x = _vorab_laden().get(k)
            if x and x.get("seit") == st["seit"]:
                x.update(zustand="verworfen", ende=time.time(), meldung=grund, abgleich=abgleich)
                mappen._schreiben(VORAB_DATEI, _vorab)
        shutil.rmtree(_vorab_ordner(k), ignore_errors=True)
        _setzen(k, meldung="Vorab-Ergebnis verworfen (%s): vibemill rechnet voll" % grund, vorab="verworfen")
        return None, ""
    vs = mappen.vorab_spec(e)
    if not vs:
        return verwerfen("die Planung sieht keine Vorab-Rechnung mehr vor")
    aus = _vorab_ordner(k) / "aus"
    if not (aus / datei).is_file():
        return verwerfen("Vorab-Ergebnis fehlt")
    try:
        siegel = _siegel(mid, sp, vs, st.get("werte") or {})
    except Exception as ex:  # noqa: BLE001
        return verwerfen("Siegel nicht prüfbar: %s" % ex)
    if siegel != st.get("siegel"):
        return verwerfen("seit der Vorab-Rechnung haben sich Planung, Skript oder Opferplatten-Karte geändert")
    w = ARBEIT / uuid.uuid4().hex[:10]
    try:
        (w / "aus").mkdir(parents=True)
        dateien = _messwerte(w, {"args": vs["mass_args"]}, mid, mess)
        befehl = ["python", "-I", "-X", "utf8", "/nas/" + sp["skript"]] + _args(vs["mass_args"], rel)
        _setzen(k, meldung="Maß aus der Messung prüfen (Rechenknecht) …")
        code, job, text = rechnen_rk()(w, sp["umgebung"] or UMGEBUNG, befehl, dict(etik, zweck="insitu-mass"), "aus",
                                       ram=sp["ram"], zeit=sp["zeit"], rang=1, dateien=dateien, nas=["Projects"],
                                       melden=lambda t: _setzen(k, meldung=t))
        ausgabe = "\n".join(x for x in ((job.get("stdout") or ""), (job.get("stderr") or "")) if x) or text
        if not job.get("id"):
            return verwerfen("Maß nicht prüfbar, Rechenknecht nimmt nicht an: %s" % (_letzte(text) or "Code %s" % code))
        if code != 0:
            return verwerfen("Maß nicht prüfbar: %s" % CODES.get(code, "Exit %s" % code))
        try:
            gem = json.loads(_zeile(ausgabe, "MASS ") or "null")
        except ValueError:
            gem = None
        if not isinstance(gem, dict):
            return verwerfen("keine Zeile „MASS {…}“ in der Ausgabe")
        gemessen, abw, passt, fehlt = {}, {}, True, []
        for x in vs["masse"]:
            g = gem.get(x["id"])
            if isinstance(g, bool) or not isinstance(g, (int, float)):
                fehlt.append(x["name"])
                continue
            gemessen[x["id"]] = float(g)
            abw[x["id"]] = round(abs(float(g) - float(st["werte"][x["id"]])), 4)
            if abs(float(g) - float(st["werte"][x["id"]])) > x["toleranz"] + 1e-9:
                passt = False
        abgleich = {"gemessen": gemessen, "abweichung": abw, "passt": passt and not fehlt,
                    "zeit": time.strftime("%Y-%m-%d %H:%M")}
        if fehlt:
            return verwerfen("Maß fehlt in der Messung: %s" % ", ".join(fehlt), abgleich)
        if not passt:
            zu = [x for x in vs["masse"] if abw[x["id"]] > x["toleranz"] + 1e-9]
            return verwerfen("gemessen weicht ab: %s" % "; ".join(
                "%s %s statt %s %s (±%s)" % (x["name"], _zahl(gemessen[x["id"]]), _zahl(st["werte"][x["id"]]),
                                            x["einheit"], _zahl(x["toleranz"])) for x in zu), abgleich)
        with _lock:
            x = _vorab_laden().get(k)
            if not (x and x.get("seit") == st["seit"] and x.get("zustand") == "gerechnet"):
                return None, ""                                    # inzwischen verworfen: voll rechnen
            x.update(zustand="uebernommen", ende=time.time(), meldung="Maße bestätigt: Vorab-Ergebnis übernommen",
                     abgleich=abgleich)
            mappen._schreiben(VORAB_DATEI, _vorab)
        kurz = st.get("kurz") or ""
        return aus, ("%s · vorab, Maß bestätigt" % kurz if kurz else "vorab gerechnet, Maß bestätigt")
    except Exception as ex:  # noqa: BLE001 - scheitert der Vergleich, wird voll gerechnet, nie freigegeben
        return verwerfen("Vergleich gescheitert: %s" % ex)
    finally:
        shutil.rmtree(w, ignore_errors=True)


def _cache_leeren():
    """The run and the jobs list should see the new job right away, not only after a minute."""
    try:
        from . import lauf
        lauf._bits_cache["zeit"] = 0.0
    except Exception:  # noqa: BLE001
        pass


def _hochladen(mid, datei, frist_s=None):
    """Put into the upload queue with "now" (the user is waiting at the machine) and wait until it is queued. → (ok, text)."""
    from . import schlange
    erg = schlange.einreihen(mid, [datei], von="vibemill nachrechnen", jetzt=True)
    if datei in (erg.get("schon_drauf") or []):
        return True, "schon auf der Fräse"
    eid = next((x["id"] for x in erg.get("eintraege") or [] if x.get("mappe") == mid and x.get("datei") == datei
                and x.get("status") in ("wartet", "laedt")), None)
    ende = time.time() + (HOCHLADEN_FRIST_S if frist_s is None else frist_s)
    while True:
        with schlange._lock:
            x = next((x for x in schlange._laden()["eintraege"] if x["id"] == eid), None)
        if x is None or x["status"] == "fertig":
            return True, "auf der Fräse"
        if x["status"] in ("fehler", "angehalten"):
            return False, "Hochladen: %s – in vibemill ⇪" % (x.get("meldung") or x["status"])
        if time.time() >= ende:
            return False, "wartet in ⇪ auf die Fräse (%s)" % (schlange.fraese_steht()[1] or "noch nicht frei")
        time.sleep(TAKT_S)


def _fehler(k, mid, datei, mess, e, titel, grund, ausgabe, code):
    """The lock stays. Mailbox package "rechnen" with output for the planning session, Telegram to the owner."""
    from . import feedback, lauf
    pid = ""
    try:
        pid = feedback.rechnen_melden(mid, datei, mess, e.get("grund", ""), e.get("sitzung", ""),
                                      versuch={"grund": grund, "code": code}, ausgabe=ausgabe)["id"]
    except Exception as ex:  # noqa: BLE001
        grund += " (Postfach-Paket nicht angelegt: %s)" % ex
    st = _setzen(k, zustand="fehler", ende=time.time(), meldung=grund, code=code, postfach=pid)
    lauf.telegram_merken("nfehler|%s|%s|%s" % (mess, datei, versuch(st)),
                         "⚠️ %s: vibemill konnte nicht rechnen – %s\nDie späteren Jobs bleiben gesperrt.%s" % (
                             titel, grund, " Claude ist informiert: Postfach %s" % pid if pid else ""),
                         "/#/job?mappe=%s&datei=%s" % (urllib.parse.quote(mid, safe=""),
                                                       urllib.parse.quote(datei, safe="")), mappe=mid)
    return st

# -*- coding: utf-8 -*-
"""Link between the app and the milling archive (HA package fraes_history).

- **Reporting a start:** When a file is started in the app, the app appends an event to `CNC/.fraes-history/studio.jsonl`. The trigger is the "Gestartet" button or HA reporting "running" while a file is ready. The format is that of the Studio reporter, which only sees Makera Studio on the PC, not the Makera app on the iPad. This way HA can still match the run to the folder by SHA-256 at the end.
- **Open runs:** HA writes them to `CNC/.fraes-history/offen.json` (fraes_history.py, `status_schreiben`).
- **Rating and Telegram are gone** (replaced by the time-lapse). "Open" now only means: the recording of this run is still in `_laeufe`, where the time-lapse picks it up.
"""
import datetime as dt
import hashlib
import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from .. import pfade
from . import ha, mappen

LAUF_OK = re.compile(r"^\d{8}-\d{4}(-\d{1,2})?$")
NAME_OK = re.compile(r"^[A-Za-z0-9ÄÖÜäöüß_-]{2,60}$")          # as in fraes_history.py
_KONFIG = Path.home() / ".vibemill"


def intern():
    return Path(pfade.CNC) / ".fraes-history"


def _jetzt():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def _einstellung(env, datei):
    v = os.environ.get(env, "").strip()
    if v:
        return v
    try:
        return (_KONFIG / datei).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


# ------------------------------------------------------------------------------------------ Start melden
def _hochgeladen_auf(sha):
    """Path on the card if `vibemill hochladen` uploaded this file (hochgeladen.jsonl)."""
    try:
        zeilen = (intern() / "hochgeladen.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return ""
    for z in reversed(zeilen):
        try:
            e = json.loads(z)
        except ValueError:
            continue
        if e.get("sha256") == sha:
            # deleted from the card in 💾 Carvera (after this upload) → no longer on it
            from . import karte
            return "" if karte.geloescht_seit(e.get("maschine", ""), e.get("zeit", "")) else e.get("maschine", "")
    return ""


def start_melden(mid, datei):
    """Event "gestartet" to studio.jsonl (format as in vibemill/studio.py), copy to studio/<sha>.nc."""
    ha._nicht_im_test("Start ans Fräsarchiv melden")
    ordner = mappen.ordner_fuer(mid)
    a = json.loads((ordner / "auftrag.json").read_text(encoding="utf-8"))
    nc = mappen.nc_pfad(mid, datei)
    inhalt = nc.read_bytes()
    sha = hashlib.sha256(inhalt).hexdigest()
    soll = next((d.get("sha256") for d in a.get("dateien", []) if d.get("datei") == datei), "")
    ziel = intern()
    if not (ziel / "ARCHIV").exists():
        raise OSError("Fräsarchiv nicht erreichbar (%s)" % pfade.anzeige(ziel))
    kopie = ziel / "studio" / ("%s.nc" % sha)
    if not kopie.exists():
        kopie.parent.mkdir(parents=True, exist_ok=True)
        tmp = kopie.with_name(".%s.%d.tmp" % (kopie.name, os.getpid()))
        tmp.write_bytes(inhalt)
        tmp.replace(kopie)
    quelle = nc
    if a.get("quelle"):
        q = pfade.lokal(a["quelle"]) / datei
        if q.is_file():
            quelle = q
    e = {"zeit": _jetzt(), "art": "gestartet", "maschine": _hochgeladen_auf(sha), "quelle": pfade.anzeige(quelle),
         "datei": datei, "sha256": sha, "kopie": "studio/%s.nc" % sha, "quelle_passt": not soll or soll == sha,
         "mappe": mid, "mappe_neu": False, "fehler": "" if not soll or soll == sha else "weicht von auftrag.json ab",
         "von": "vibemill-app"}
    with open(ziel / "studio.jsonl", "a", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return e


# ------------------------------------------------------------------------------------------ Offene Läufe
def offene():
    """Runs whose recording is still in _laeufe (written by HA). Newest first."""
    try:
        d = json.loads((intern() / "offen.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"laeufe": [], "aktualisiert": "", "fehlt": True}
    laeufe = sorted(d.get("laeufe", []), key=lambda l: l.get("lauf", ""), reverse=True)
    hand = _lies(ZUORDNUNG_DATEI)
    studio = _studio_starts()
    for l in laeufe:
        ordner = Path(pfade.CNC) / "_laeufe" / l.get("lauf", "")
        l["bild"] = (ordner / "bild.jpg").is_file()
        l["zeitraffer"] = (ordner / "zeitraffer.mp4").is_file()
        l["zuordnung"] = _zuordnung(l, hand, studio)
    return {"laeufe": laeufe, "aktualisiert": d.get("aktualisiert", "")}


# ------------------------------------------------------------------------------------------ Run → job (without rating)
# A rating must not be a precondition for assigning the video file to the folder or job. Which file an open run was comes therefore (in this order) from a manual choice in the app, from the app's own start report (with folder), from the milling archive's safe assignment (SHA from studio.jsonl, kandidaten[0].datei_sicher), or from studio.jsonl (Studio reporter), matched to the run time as in fraes_history.py (45 min lead).
ZUORDNUNG_DATEI = mappen.APP_DATEN / "aufnahmen_zuordnung.json"
STUDIO_VORLAUF_S = 45 * 60
_sha_index = {"zeit": 0.0, "index": {}}


def _lies(pfad):
    try:
        return json.loads(Path(pfad).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _sha_zu_job():
    """SHA-256 → (folder, file) across all folders (_bereit before the archive); cached for one minute."""
    if time.time() - _sha_index["zeit"] > 60:
        index = {}
        for mid, ordner, _ in reversed(mappen.mappen_ordner()):          # _bereit zuletzt = gewinnt
            a = _lies(ordner / "auftrag.json") or {}
            # earlier versions too (a run of an older version would otherwise stay "unassigned" and without ✓ after the folder moved to a newer version)
            for f in a.get("fassungen") or []:
                for datei, sha in (f.get("dateien") or {}).items():
                    if sha:
                        index[sha] = (mid, datei)
            for d in a.get("dateien", []):
                if d.get("sha256"):
                    index[d["sha256"]] = (mid, d["datei"])
        _sha_index.update(zeit=time.time(), index=index)
    return _sha_index["index"]


def _studio_starts():
    out = []
    try:
        zeilen = (intern() / "studio.jsonl").read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for z in zeilen:
        try:
            e = json.loads(z)
            if e.get("art") == "gestartet" and e.get("sha256"):
                # (time, SHA, file, folder); the folder only from start reports of the app (start_melden), the Studio reporter does not know it
                out.append((dt.datetime.fromisoformat(e["zeit"]).timestamp(), e["sha256"], e.get("datei", ""),
                            (e.get("mappe") or "") if e.get("von") == "vibemill-app" else ""))
        except (ValueError, KeyError, TypeError):
            continue
    return out


def _zeit(iso):
    try:
        return dt.datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return None


def _zuordnung(l, hand, studio):
    lauf = l.get("lauf", "")
    if lauf in hand:
        return dict(hand[lauf], quelle="hand")
    index = _sha_zu_job()
    k = (l.get("kandidaten") or [{}])[0]
    a, b = _zeit(l.get("start")), _zeit(l.get("ende")) or time.time()
    fenster = []
    if a:
        vorher = [e for e in studio if a - STUDIO_VORLAUF_S <= e[0] < a]
        fenster = vorher[-1:] + [e for e in studio if a <= e[0] <= b]
    # Several projects share most files byte for byte, and only a few files carry the name. The milling archive then guesses the first project by SHA. If vibemill started the run itself, the folder is in the start report, and that takes precedence over guessing.
    ids = {m for m, _ in index.values()}

    def jetzt(mid):
        # After a good rating, HA moves the folder from _bereit into the archive (mappen.ordner_fuer); the startup message still knows the old location
        if mid in ids:
            return mid
        return max((m for m in ids if m.split("/")[-1] == mid.split("/")[-1]), default=mid)
    if k.get("datei_sicher"):
        e = next((e for e in fenster if e[3] and e[2] == k["datei_sicher"]), None)
        if e:
            return {"mappe": jetzt(e[3]), "datei": e[2], "quelle": "vibemill"}
        mid = next((m for m, _ in index.values() if m.split("/")[-1] == k["name"]), None)
        if mid:
            return {"mappe": mid, "datei": k["datei_sicher"], "quelle": "fraesarchiv"}
    for e in fenster:
        if e[3]:
            return {"mappe": jetzt(e[3]), "datei": e[2], "quelle": "vibemill"}
        if e[1] in index:
            mid, datei = index[e[1]]
            return {"mappe": mid, "datei": datei, "quelle": "start"}
    return None


def zuordnen(lauf, mid="", datei=""):
    """Manually assign an open run to a job (without a rating); empty clears the manual assignment."""
    if not LAUF_OK.match(lauf or ""):
        raise ValueError("Lauf-ID ungültig")
    if mid:
        mappen.nc_pfad(mid, datei)                                       # gibt es den Job?
    with mappen._archiv_lock:
        z = _lies(ZUORDNUNG_DATEI)
        if mid:
            z[lauf] = {"mappe": mid, "datei": datei, "zeit": time.strftime("%Y-%m-%d %H:%M")}
        else:
            z.pop(lauf, None)
        mappen._schreiben(ZUORDNUNG_DATEI, z)
    return z.get(lauf)


def offene_fuer(mid):
    """Open runs assigned to a job of this folder (for "Previous runs" in the folder)."""
    return [{k: l.get(k) for k in ("lauf", "start", "ende", "dauer_min", "bild", "zeitraffer")} | {"datei": l["zuordnung"]["datei"],
            "zuordnung": l["zuordnung"]["quelle"]}
            for l in offene().get("laeufe", []) if (l.get("zuordnung") or {}).get("mappe") == mid]


def lauf_datei(lauf, name):
    """bild.jpg or zeitraffer.mp4 of an open run."""
    if not LAUF_OK.match(lauf or "") or name not in ("bild.jpg", "zeitraffer.mp4"):
        raise KeyError(name)
    p = Path(pfade.CNC) / "_laeufe" / lauf / name
    if not p.is_file():
        raise KeyError(name)
    return p


def aufnahme(mid, datei):
    """Time-lapse of the last milling of this job (a file of the folder), for the folder view (shown instead of the live image for inactive jobs, and the 3D time slider scrubs along).
    Sources: rated runs in the folder's feedback.json (videos/), otherwise a still open run that HA assigned via the SHA of this file (_laeufe/<run>/zeitraffer.mp4). MP4 only: aufnahme.avi (MJPEG) plays in no browser.
    The time-lapse condenses the whole HA run into ZEITRAFFER_S = 180 s (fraes_history.py); the view scales proportionally over the video length. Pauses at tool changes shift this slightly."""
    ordner = mappen.ordner_fuer(mid)
    kandidaten = []
    try:
        eintraege = json.loads((ordner / "feedback.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        eintraege = []
    for e in eintraege:
        if e.get("datei") != datei:
            continue
        zr = next((v for v in e.get("videos", []) if v.endswith("Zeitraffer.mp4")), "")
        if zr and (ordner / zr).is_file():
            kandidaten.append({"lauf": e.get("lauf", ""), "start": e.get("start"), "dauer_min": e.get("dauer_min"),
                               "ergebnis": e.get("ergebnis"), "quelle": "archiv",
                               "url": "/api/mappe/video?mappe=%s&name=%s" % (_q(mid), _q(Path(zr).name))})
    for l in offene().get("laeufe", []):
        z = l.get("zuordnung") or {}
        if z.get("mappe") == mid and z.get("datei") == datei and l.get("zeitraffer"):
            kandidaten.append({"lauf": l["lauf"], "start": l.get("start"), "dauer_min": l.get("dauer_min"),
                               "ergebnis": "", "quelle": "offen",
                               "url": "/api/archiv/lauf/%s/zeitraffer.mp4" % l["lauf"]})
    # badly rated runs are in _fehlgeschlagen/<run> <job>/ (the last recording counts there too)
    for fb in Path(pfade.CNC).glob("_fehlgeschlagen/*/feedback.json"):
        for e in _lies(fb) or []:
            if e.get("auftrag") != ordner.name or e.get("datei") != datei:
                continue
            zr = next((v for v in e.get("videos", []) if v.endswith("Zeitraffer.mp4")), "")
            if zr and (fb.parent / zr).is_file():
                kandidaten.append({"lauf": e.get("lauf", ""), "start": e.get("start"), "dauer_min": e.get("dauer_min"),
                                   "ergebnis": "schlecht", "quelle": "fehlgeschlagen",
                                   "url": "/api/archiv/fehlgeschlagen?ordner=%s&name=%s" % (_q(fb.parent.name), _q(Path(zr).name))})
    return max(kandidaten, key=lambda x: x["lauf"]) if kandidaten else None


def fehlgeschlagen_datei(ordner, name):
    """Time-lapse or still image from _fehlgeschlagen/<ordner>/ (only .mp4/.jpg, no path escape)."""
    p = Path(pfade.CNC) / "_fehlgeschlagen" / Path(ordner).name / Path(name).name
    if p.suffix.lower() not in (".mp4", ".jpg") or not p.is_file():
        raise KeyError(name)
    return p


def _q(s):
    return urllib.parse.quote(str(s), safe="")


# ------------------------------------------------------------------------------------------ Telegram
# The old vibemill/n8n/Telegram feature for rating CNC runs is replaced by the time-lapse function. The n8n flow is switched off, nothing goes to a bot anymore. lauf.py and start.py still call the two functions: what they meant to say is in the app's messages.
def telegram(text, pfad="/#/live", gemerkt=None):
    return False


def telegram_weg(nummern):
    return False


def telegram_an():
    return False

# -*- coding: utf-8 -*-
"""The vibemill app's mailbox for Claude Code: a shared folder on the workshop server, <ID> per package.

The app evaluates nothing; the user does that with Claude Code. It only stores packages, each with a 4-character ID (without confusable 0/O, 1/I/L). All milling and laser sessions know the folder (skill /fraesjob, section 6; LIESMICH.md in the mailbox). It is a separate folder so that all laser and milling threads know something may be waiting there for them.

Kinds (field art):
  feedback    The user's notes on places in the milling program: voice note as MP3, time, file, line, position, cutter, typed values, good/not good, an image of the 3D view. The user closes the package when done.
  bestand     The user tapped "1 piece broken" on the device. The app does not write to daten/bestand.toml itself (in the container that would be a copy); a session enters it.
  erkenntnis  a lesson the user reported in the app; a session moves it into the lesson inbox.
  rechnen     a measuring job is finished and a placeholder job (einrichten.json "ausstehend") is waiting: the session that built the folder now computes it from the measured values.

Per package:
  PROMPT.md        task for Claude Code
  notizen.json     the same, machine-readable (id, art, mappe, projekt, titel, angelegt, fertig, notizen, meldung)
  audio/<n>.mp3    the voice note (original alongside, in case the conversion fails)
  bilder/<n>.png   the 3D view at the moment of the note
  ERLEDIGT.md      written by the session that handled the package (the app only reads it)
Paths in PROMPT.md always use the Windows name of the share (pfade.anzeige), even when the app runs in the container.
"""
import base64
import datetime as dt
import json
import os
import random
import re
import shutil
import subprocess
import threading
from pathlib import Path

from .. import fraeser, pfade
from . import bahn, mappen

ZEICHEN = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
VIBEMILL = os.environ.get("VIBEMILL_BEFEHL") or "vibemill"
_lock = threading.Lock()

LIESMICH = """# vibemill-Postfach

Hier legt die vibemill-App (iPad an der Fräse, Handy, PC) Pakete für Claude Code ab. Jeder Ordner ist ein Paket mit
einer ID aus 4 Zeichen. Die App wertet nichts aus, das machen die Claude-Code-Sitzungen für Fräsen und Lasern.

## Arten (Feld `art` in `notizen.json`, steht auch oben in `PROMPT.md`)

- **feedback:** Notizen des Nutzers zu Stellen in einem Fräsprogramm: Sprachnotiz als MP3, Zeitpunkt, G-Code-Zeile, Werte,
  gut/nicht gut, Bild der 3D-Ansicht.
- **bestand:** der Nutzer hat am Gerät „1 Stück gebrochen“ getippt. Das ist eine Aussage; eintragen in `daten/bestand.toml`.
- **erkenntnis:** eine gemeldete Lehre. In den Erkenntnis-Eingang übernehmen.
- **rechnen:** ein Mess-Job ist fertig gelaufen, ein Platzhalter-Job wartet auf dessen Messwerte. Die Sitzung, die die
  Mappe gebaut hat (Feld `projekt`, `meldung.sitzung`), rechnet ihn jetzt. Bis dahin sperrt vibemill alle späteren Jobs.

## Wann eine Sitzung ein Paket bearbeitet

- Nennt der Nutzer eine ID („schau dir Feedback K7QD an“): dieses Paket, egal in welchem Stand.
- Sonst nur abgeschlossene Pakete (`fertig` gesetzt) ohne `ERLEDIGT.md`:
  - `feedback` nur, wenn es zum eigenen Projekt gehört (Feld `projekt`, Mappe, Job-Ordner);
  - `bestand` und `erkenntnis` jede Fräs- oder Laser-Sitzung;
  - `rechnen` nur die Sitzung des Projekts (sie hat den Platzhalter in `einrichten.json` gesetzt).
- Ein Paket mit `ERLEDIGT.md` ist fertig. Nicht noch einmal bearbeiten.

## Ablauf

1. `PROMPT.md` lesen und danach arbeiten. Unklares nicht raten, nachfragen.
2. Danach `ERLEDIGT.md` in den Paketordner: ein, zwei Sätze, was daraus wurde (neue Fassung, Regel, Bestand), mit
   Datum und Sitzung.
3. Pakete nie löschen, verschieben oder umbenennen.
"""


def basis():
    return Path(pfade.POSTFACH)


def _neue_id():
    vorhanden = {p.name for p in basis().glob("*")} if basis().exists() else set()
    rnd = random.SystemRandom()
    for _ in range(1000):
        i = "".join(rnd.choice(ZEICHEN) for _ in range(4))
        if i not in vorhanden:
            return i
    raise RuntimeError("keine freie ID")


def _ordner(pid):
    if not re.fullmatch(r"[A-Z0-9]{4}", pid or ""):
        raise KeyError(pid)
    p = basis() / pid
    if not (p / "notizen.json").exists():
        raise KeyError(pid)
    return p


def _jetzt():
    return dt.datetime.now().isoformat(timespec="seconds")


def _schreiben(p, d):
    (p / "notizen.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    _prompt(p, d)


def _projekt_aus(quelle):
    """Projects\\\\<project>\\\\fraesen\\\\… → <project> (for a session's question: does this belong to me?)."""
    teile = [t for t in re.split(r"[\\/]+", str(quelle or "")) if t]
    for i, t in enumerate(teile[:-1]):
        if t.lower() == "projects":
            return teile[i + 1]
    return ""


def _neues_paket(daten):
    """Create a folder with a free ID (call under _lock). daten without id; returns (path, daten)."""
    basis().mkdir(parents=True, exist_ok=True)
    liesmich = basis() / "LIESMICH.md"
    try:
        if not liesmich.exists() or liesmich.read_text(encoding="utf-8") != LIESMICH:
            liesmich.write_text(LIESMICH, encoding="utf-8")
    except OSError:
        pass
    pid = _neue_id()
    p = basis() / pid
    (p / "bilder").mkdir(parents=True)
    d = {"id": pid, "angelegt": _jetzt(), "fertig": "", "notizen": []} | daten
    _schreiben(p, d)
    return p, d


def anlegen(mid, titel=""):
    mappen.ordner_fuer(mid)
    try:
        quelle = mappen.mappe(mid).get("quelle", "")
    except KeyError:
        quelle = ""
    with _lock:
        _, d = _neues_paket({"art": "feedback", "mappe": mid, "titel": titel, "quelle": quelle,
                             "projekt": _projekt_aus(quelle)})
        return d


def abschliessen(pid):
    """The user is done: from now on a session may also process the package on its own."""
    with _lock:
        p = _ordner(pid)
        d = json.loads((p / "notizen.json").read_text(encoding="utf-8"))
        if not d.get("fertig"):
            d["fertig"] = _jetzt()
            _schreiben(p, d)
        return lesen(pid)


def bestand_melden(fid, grund="gebrochen"):
    """"1 piece broken" on the device: as a package for a session that enters it in daten/bestand.toml."""
    eintr = [b for b in fraeser.bestand() if b["fraeser"] == fid and b["status"] == "bestand"]
    if len(eintr) != 1:
        raise ValueError("Für %s gibt es %d Bestandseinträge – bitte in einer Claude-Sitzung klären" % (fid, len(eintr)))
    b = eintr[0]
    name = fraeser.katalog().get(fid, {}).get("name", fid)
    with _lock:
        _, d = _neues_paket({"art": "bestand", "mappe": "", "titel": "1 Stück %s %s" % (name, grund), "projekt": "",
                             "fertig": _jetzt(),
                             "meldung": {"fraeser": fid, "name": name, "grund": grund, "anzahl_laut_app": b.get("anzahl"),
                                         "datum": dt.date.today().strftime("%d.%m.%Y")}})
        return d


def erkenntnis_melden(text, projekt="", beleg=""):
    text = (text or "").strip()
    if len(text) < 10:
        raise ValueError("Erkenntnis zu kurz – bitte in einem ganzen Satz: was beobachtet, wobei, warum wichtig")
    with _lock:
        _, d = _neues_paket({"art": "erkenntnis", "mappe": "", "titel": text[:60], "projekt": projekt or "",
                             "fertig": _jetzt(), "meldung": {"text": text, "projekt": projekt or "", "beleg": beleg or ""}})
        return d


def rechnen_melden(mid, datei, mess_datei, grund="", sitzung="", versuch=None, ausgabe=""):
    """Measuring job finished, placeholder datei is waiting for it (lauf.hinweise): package for the planning session.
    versuch: vibemill computed it itself and it failed (app/nachrechnen.py): {"grund", "code"};
    ausgabe: what the script wrote meanwhile (ausgabe.txt in the package)."""
    try:
        m = mappen.mappe(mid)
    except KeyError:
        m = {"titel": mid, "quelle": ""}
    quelle = m.get("quelle", "")
    meldung = {"datei": datei, "mess_datei": mess_datei, "grund": grund, "sitzung": sitzung,
               "mappe_titel": m.get("titel", mid)}
    if versuch:
        meldung["vibemill"] = {"grund": str(versuch.get("grund") or ""), "code": versuch.get("code")}
    with _lock:
        p, d = _neues_paket({"art": "rechnen", "mappe": mid, "titel": "%s rechnen (%s)" % (datei, m.get("titel", mid)),
                             "quelle": quelle, "projekt": _projekt_aus(quelle), "fertig": _jetzt(), "meldung": meldung})
        if ausgabe:
            (p / "ausgabe.txt").write_text(ausgabe, encoding="utf-8")
        return d


def _erledigt(p):
    e = p / "ERLEDIGT.md"
    try:
        return e.read_text(encoding="utf-8").strip() if e.exists() else ""
    except OSError:
        return "(ERLEDIGT.md nicht lesbar)"


def lesen(pid):
    p = _ordner(pid)
    d = json.loads((p / "notizen.json").read_text(encoding="utf-8"))
    d.setdefault("art", "feedback")
    d["erledigt"] = _erledigt(p)
    return d


def liste(art=None):
    if not basis().exists():
        return []
    out = []
    for p in sorted((x for x in basis().iterdir() if x.is_dir()), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            d = json.loads((p / "notizen.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if art and d.get("art", "feedback") != art:
            continue
        out.append({"id": d["id"], "art": d.get("art", "feedback"), "mappe": d.get("mappe", ""),
                    "projekt": d.get("projekt", ""), "titel": d.get("titel", ""), "angelegt": d["angelegt"],
                    "fertig": d.get("fertig", ""), "erledigt": bool(_erledigt(p)), "notizen": len(d["notizen"]),
                    "meldung": d.get("meldung")})
    return out[:80]


def offene_bestandsmeldungen():
    """{fraeser_id: [ID, …]} – reported, but not yet entered by any session."""
    out = {}
    for e in liste("bestand"):
        if not e["erledigt"] and e.get("meldung"):
            out.setdefault(e["meldung"]["fraeser"], []).append(e["id"])
    return out


AUDIO_ENDUNG = {"audio/webm": "webm", "audio/ogg": "ogg", "audio/mp4": "m4a", "audio/aac": "aac",
                "audio/mpeg": "mp3", "audio/wav": "wav", "audio/x-m4a": "m4a"}


def _mp3(quelle, ziel):
    """Convert to MP3 with ffmpeg (64 kbit/s mono is enough for speech). Returns True on success."""
    ff = shutil.which("ffmpeg")
    if not ff:
        return False
    r = subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(quelle), "-ac", "1", "-b:a", "64k", str(ziel)],
                       capture_output=True, timeout=120, stdin=subprocess.DEVNULL)
    return r.returncode == 0 and Path(ziel).exists() and Path(ziel).stat().st_size > 0


def notiz(pid, datei, t, text="", bild_b64="", quelle="vorab", audio=b"", audio_typ="", werte=None,
          bewertung="", dauer_s=None):
    """Append a note. werte: [{"name": "Dicke vorn", "wert": "21,4", "einheit": "mm"}],
    bewertung: "" | "gut" | "nicht gut"."""
    with _lock:
        p = _ordner(pid)
        d = json.loads((p / "notizen.json").read_text(encoding="utf-8"))
        if d.get("art", "feedback") != "feedback":
            raise ValueError("Paket %s ist keine Feedback-Sammlung" % pid)
        if d.get("fertig"):
            raise ValueError("Paket %s ist abgeschlossen – für weitere Notizen ein neues anfangen" % pid)
        nc = mappen.nc_pfad(d["mappe"], datei)
        info = bahn.lesen(nc)
        stelle = bahn.zeit_zu_zeile(info, float(t))
        n = max([x["nr"] for x in d["notizen"]] + [0]) + 1
        bild = ""
        if bild_b64:
            roh = base64.b64decode(bild_b64.split(",", 1)[-1])
            bild = "bilder/%02d.png" % n
            (p / "bilder").mkdir(exist_ok=True)
            (p / bild).write_bytes(roh)
        ton, ton_original = "", ""
        if audio:
            (p / "audio").mkdir(exist_ok=True)
            endung = AUDIO_ENDUNG.get((audio_typ or "").split(";")[0].strip(), "bin")
            original = p / "audio" / ("%02d.%s" % (n, endung))
            original.write_bytes(audio)
            if endung == "mp3":
                ton = "audio/%s" % original.name
            elif _mp3(original, p / "audio" / ("%02d.mp3" % n)):
                ton = "audio/%02d.mp3" % n
                original.unlink()
            else:
                ton_original = "audio/%s" % original.name
        e = {"nr": n, "zeit": _jetzt(), "datei": datei,
             "t_s": round(float(t), 1), "t_uhr": _uhr(float(t)), "quelle": quelle, "text": (text or "").strip(),
             "bewertung": bewertung or "", "werte": werte or [], "audio": ton or ton_original,
             "audio_dauer_s": dauer_s,
             "stelle": stelle, "gcode": bahn.ausschnitt(nc, stelle["zeile"]), "bild": bild,
             "sha256": info["sha256"]}
        d["notizen"].append(e)
        _schreiben(p, d)
        return e


def loeschen_notiz(pid, nr):
    with _lock:
        p = _ordner(pid)
        d = json.loads((p / "notizen.json").read_text(encoding="utf-8"))
        d["notizen"] = [n for n in d["notizen"] if n["nr"] != int(nr)]
        _schreiben(p, d)
        return d


def _uhr(s):
    s = int(round(s))
    return "%d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)


def _stand(d):
    if d.get("fertig"):
        return "abgeschlossen am %s" % d["fertig"].replace("T", " ")
    return "wird noch gesammelt (nur bearbeiten, wenn der Nutzer die ID nennt)"


def _kopf(p, d, titel):
    return ["# %s" % titel, "",
            "- Art: **%s** · Stand: %s" % (d.get("art", "feedback"), _stand(d)),
            "- Paket: `%s` (ID %s)" % (pfade.anzeige(p), d["id"]),
            "- Fertig bearbeitet? Dann `ERLEDIGT.md` hierher: ein, zwei Sätze, was daraus wurde, mit Datum und "
            "Sitzung. Das Paket nicht löschen oder verschieben.", ""]


def _prompt(p, d):
    art = d.get("art", "feedback")
    if art == "bestand":
        m = d["meldung"]
        z = _kopf(p, d, "Bestand %s: 1 Stück %s %s" % (d["id"], m["name"], m["grund"])) + [
            "Der Nutzer hat am %s in der vibemill-App „1 Stück %s“ getippt, für `%s` (%s). Das ist eine Aussage am Gerät; "
            "der Bestand ändert sich nur auf sein Wort, und dies ist sein Wort." % (m["datum"], m["grund"], m["fraeser"],
                                                                                 m["name"]),
            "",
            "**Aufgabe:**",
            "1. Gibt es hier schon eine `ERLEDIGT.md`, hat eine andere Sitzung das eingetragen: nichts tun.",
            "2. Aktuellen Stand ansehen: `%s bits` (Zeile `%s`). Die App sah beim Tippen Anzahl %s." % (
                VIBEMILL, m["fraeser"], m.get("anzahl_laut_app")),
            "3. Anzahl um 1 senken, die bisherige Notiz behalten und ergänzen um „%s: 1 Stück %s (gemeldet in der "
            "vibemill-App, Postfach %s)“:" % (m["datum"], m["grund"], d["id"]),
            "   `%s bit %s --anzahl <alt − 1> --notiz \"<bisherige Notiz> | <Ergänzung>\"`" % (VIBEMILL, m["fraeser"]),
            "   Steht die Anzahl danach auf 0 und der Grund ist „gebrochen“: zusätzlich `--zustand gebrochen`.",
            "4. Sofort `ERLEDIGT.md` schreiben (alter → neuer Stand).", ""]
    elif art == "erkenntnis":
        m = d["meldung"]
        z = _kopf(p, d, "Erkenntnis %s" % d["id"]) + [
            "In der vibemill-App wurde eine Erkenntnis gemeldet%s:" % (
                " (Projekt %s)" % m["projekt"] if m.get("projekt") else ""), "",
            "> " + m["text"].replace("\n", "\n> "), "",
            "**Aufgabe:**",
            "1. Gibt es hier schon eine `ERLEDIGT.md`: nichts tun.",
            "2. In den Erkenntnis-Eingang übernehmen, Text unverändert:",
            "   `%s erkenntnis \"<Text>\" --sitzung vibemill-app --projekt \"%s\" --beleg \"Postfach %s%s\"`" % (
                VIBEMILL, m.get("projekt", ""), d["id"], ("; " + m["beleg"]) if m.get("beleg") else ""),
            "3. `ERLEDIGT.md` mit der neuen Eingangs-ID (E…).", ""]
    elif art == "rechnen":
        from urllib.parse import quote
        from .. import hochladen
        m = d["meldung"]
        url = "%s/api/fraese/brettcheck/protokoll?mappe=%s&datei=%s" % (
            hochladen.SERVER.rstrip("/"), quote(d.get("mappe", ""), safe=""), quote(m["mess_datei"], safe=""))
        z = _kopf(p, d, "Rechnen %s: %s für „%s“" % (d["id"], m["datei"], m.get("mappe_titel", ""))) + [
            "Der Mess-Job `%s` der Mappe `%s` ist fertig gelaufen (%s). In `einrichten.json` steht `%s` als Platzhalter, "
            "der darauf wartet%s. Bis `%s` in der Mappe liegt und gelaufen ist, startet vibemill keinen späteren Job "
            "dieser Mappe und bietet auch keinen an." % (
                m["mess_datei"], d.get("mappe", ""), d["angelegt"].replace("T", " ")[:16], m["datei"],
                " (%s)" % m["grund"] if m.get("grund") else "", m["datei"]),
            "",
            "**Wer:** nur die Sitzung, die diese Mappe gebaut hat%s, Job-Ordner `%s`." % (
                " („%s“)" % m["sitzung"] if m.get("sitzung") else "", d.get("quelle") or "?"),
            ""]
        v = m.get("vibemill")
        if v:
            z += ["**vibemill hat es selbst gerechnet, und es ging nicht:** %s%s. Gerechnet wurde mit dem Skript aus "
                  "„rechnen“ in `einrichten.json` auf dem Rechenknecht. Die Ausgabe steht in `ausgabe.txt` neben dieser "
                  "Datei. Der Job-Ordner ist unverändert. Ist die Ursache behoben (Messung, Skript), reicht in der "
                  "vibemill-App am Job 🧮 „Noch einmal rechnen“. Sonst wie unten von Hand." % (
                      v.get("grund") or "?", " (Exit %s)" % v["code"] if v.get("code") is not None else ""), ""]
        z += [
            "**Aufgabe:**",
            "1. Gibt es hier schon eine `ERLEDIGT.md`: nichts tun.",
            "2. Messwerte holen (Brett-Checks dieser Mappe, jüngster zuletzt): `%s`" % url,
            "3. `%s` daraus rechnen, in den Job-Ordner legen und mit `%s bereit <Job-Ordner>` bis BEREIT abschließen "
            "(Skill /fraesjob). Den Platzhalter in `einrichten.json` stehen lassen: die Sperre endet von selbst, wenn "
            "die Datei gelaufen ist." % (m["datei"], VIBEMILL),
            "4. Dem Nutzer sagen, dass die Datei bereit ist, und `ERLEDIGT.md` schreiben.", ""]
    else:
        z = _prompt_feedback(p, d)
    (p / "PROMPT.md").write_text("\n".join(z), encoding="utf-8")


def _prompt_feedback(p, d):
    try:
        m = mappen.mappe(d["mappe"])
    except KeyError:
        m = {"titel": d["mappe"], "quelle": "", "bits": []}
    z = _kopf(p, d, "Feedback %s zur Mappe „%s“" % (d["id"], m.get("titel", d["mappe"]))) + [
         "Der Nutzer hat sich das Fräsprogramm in der vibemill-App angesehen (3D-Ansicht mit Zeitschieber, vorab oder "
         "während des Laufs) und an den Stellen unten Notizen hinterlassen: meist als Sprachnotiz (MP3), dazu "
         "eingetippte Werte und gut/nicht gut. Die App hat nichts ausgewertet. Zeiten sind Programmzeit ab Dateistart "
         "nach dem vibemill-Zeitmodell; die Zeile ist die Stelle im G-Code zu diesem Zeitpunkt.",
         "",
         "**Aufgabe:**",
         "1. Jede Sprachnotiz abhören bzw. transkribieren (z. B. Whisper) und mit Zeitpunkt, Zeile, Werten und Bild "
         "zusammenlesen.",
         "2. Kurz zusammenfassen, was je Stelle gesagt wurde, und was daraus folgt.",
         "3. Zeigt eine Notiz einen Fehler im Fräsprogramm: im Job-Ordner beheben (neue Fassung `-v<N+1>`, Skill "
         "/fraesjob, Abschluss `vibemill bereit`). Steckt eine Lehre drin: an vibemill melden (Erkenntnis-Eingang).",
         "4. Nichts raten. Ist eine Notiz unklar oder unverständlich, nachfragen.",
         "5. Danach `ERLEDIGT.md` (siehe oben).",
         "",
         "- Mappe: `%s`" % pfade.anzeige(mappen.cnc() / d["mappe"]),
         "- Job-Ordner (Quelle): `%s`" % (m.get("quelle") or "unbekannt"),
         "- Projekt: %s" % (d.get("projekt") or "unbekannt"), ""]
    bits = {int(b["t"]): b for b in m.get("bits", []) if b.get("t") is not None}
    for e in d["notizen"]:
        s = e["stelle"]
        b = bits.get(int(s.get("T") or 0), {})
        kopf = "## %d. %s bei %s" % (e["nr"], e["datei"], e["t_uhr"])
        if e.get("bewertung"):
            kopf += " – %s" % e["bewertung"].upper()
        z += [kopf, ""]
        if e.get("audio"):
            z.append("- Sprachnotiz: `%s`%s" % (pfade.anzeige(p / e["audio"]), " (%.0f s)" % e["audio_dauer_s"]
                                                 if e.get("audio_dauer_s") else ""))
        if e.get("text"):
            z.append("- Text: %s" % e["text"].replace("\n", " / "))
        for w in e.get("werte") or []:
            z.append("- Wert: %s = %s %s" % (w.get("name", "?"), w.get("wert", ""), w.get("einheit", "")))
        z += ["- Zeile %d, Lage X %.2f Y %.2f Z %.2f, Fräser T%d %s" % (s["zeile"], s["x"], s["y"], s["z"], s["T"],
                                                                     b.get("name", "")),
              "- Aufgenommen %s (%s)" % (e["zeit"], "während des Laufs" if e.get("quelle") == "lauf" else "vorab"),
              "- Datei-SHA-256: `%s`" % e["sha256"]]
        if e.get("bild"):
            z.append("- Bild: `%s`" % pfade.anzeige(p / e["bild"]))
        z += ["", "```gcode"] + ["%5d  %s" % (g["zeile"], g["text"]) for g in e["gcode"]] + ["```", ""]
    return z

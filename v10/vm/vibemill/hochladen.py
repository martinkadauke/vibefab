# -*- coding: utf-8 -*-
"""vibemill upload [N06]: puts the .nc files of a READY job folder on the SD card of the Carvera Air.

Purpose: CNC sessions load the finished files onto the mill themselves, instead of the user uploading each one by hand with Makera Studio.

What it does, and only that:
- Only after `vibemill bereit` (folder is up to date), so the mill archive can find the files again by SHA-256.
- Only if the broadcast (UDP 3333) explicitly reports "free" (N03) and the machine reports Idle or Alarm.
- Writes only to /sd/gcodes/<folder name>/, one folder per job. Files of the same name are replaced there.
- Checks every file afterwards: the machine reports the MD5 of the file on the card, and it must match.
- Logs every file to CNC/.fraes-history/hochgeladen.jsonl. If the user starts one in Makera Studio, the Studio watcher finds there which file it was (Studio itself then has no copy of its own).
- NEVER starts, NEVER moves, sets no zero point. That stays a manual step in the Studio wizard (N01).

Protocol (firmware ≥ 1.0, open source MakeraInc/CarveraController: src/Controller.py, src/XMODEM.py, src/makera.py):
  Frame   [0x8668][length 2 B][type][content][CRC16-XMODEM over length+type+content][0x55AA]   (N02)
  Command 0xA1 single character ('?'), 0xA2 text ('mkdir … -e'), 0xB0 file command ('upload <path>\\\\n', 'download …')
  File    0xB1 MD5 · 0xB2 overview (packets 4 B, packet size 2 B) · 0xB3 data (sequence number 4 B + content)
          0xB4 end · 0xB5 abort · 0xB6 retry
  Upload: we 'upload', MD5 → machine asks for overview → we send count/size → machine asks for packet n → … → end.
  Verify: we 'download' → machine sends its MD5 → we abort (as Studio does when selecting a file).
Makera Studio compresses large files (QuickLZ, .lz) and the machine unpacks them. vibemill sends them uncompressed, as the official software always does for files up to 4 KB. This is slower but needs no QuickLZ library.
"""
import datetime as dt
import hashlib
import json
import math
import os
import re
import socket
import struct
import threading
import time
from pathlib import Path

from . import bereit, pfade, platz

KOPF, ENDE = b"\x86\x68", b"\x55\xaa"
A_EIN, A_TEXT, A_DATEI = 0xA1, 0xA2, 0xB0
R_STATUS, R_FERTIG, R_FEHLER = 0x81, 0x84, 0x85
D_MD5, D_UEBERSICHT, D_DATEN, D_ENDE, D_ABBRUCH, D_NOCHMAL = 0xB1, 0xB2, 0xB3, 0xB4, 0xB5, 0xB6
PAKET = 8192                     # wifiMode of the official software
SENDE_FRIST = 20.0               # seconds for one sendall (8 KB), even on poor Wi-Fi
STILLSTAND = 45.0                # seconds without a new packet request from the mill: the upload counts as aborted
RUNDRUF_PORT = 3333
ZIEL = "/sd/gcodes"
ERLAUBT = ("Idle", "Alarm")      # Writing files moves nothing; not allowed during Run/Hold/Pause/Home/Tool
DATEINAME_OK = re.compile(r"^[A-Za-z0-9._-]+$")
_UMLAUT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "ß": "ss"})


class Fehler(Exception):
    pass


# vibemill app (container): if it holds a permanent connection to the mill (app/carvera.py), the upload borrows that connection instead of opening a second one. The app sets a function here that returns (mill, broadcast, state) or None.
fremde_verbindung = None
AKTUELL = ""                    # what is currently being uploaded (for the reservation in the app's broker, carvera.belegen)
ANHALTEN = threading.Event()     # "Stop upload" in the app: aborts cleanly (D_ABBRUCH), no restart
# ANHALTEN used to be global: stopping one job also aborted an upload that was only waiting for the mill, and every new upload reset it (the command line restarted the stopped one after 120 s). Now each app upload has its own signal (halt_fuer_thread); ANHALTEN only stops all of them at once.
_lokal = threading.local()
# Progress of the upload that is currently sending: one entry here per requested packet (8 KB), from which the app shows a bar. Costs nothing while sending.
_fortschritt = {"pfad": None}
_aktiv = {"halt": None}          # Signal of the upload currently connected to the mill (stop button on the lock in the app)

# An upload aborted midway (stop, Wi-Fi, restart) leaves a partial file on the card, and on "download" the firmware still reports the MD5 announced at upload start (0xB1), not that of the content. vibemill then reported "already there", and the mill ran only part of the file (4,071,424 of 9,457,784 bytes, 497 packets) and stopped mid-workpiece with the spindle running. So every upload is noted here BEFORE the first packet and cleared only after the last (D_ENDE). While the note exists, the file on the card counts as missing (md5_auf_karte → None): vibemill uploads it again and does not start it. The file lives in the mill archive so the app and command line read the same one.
OFFEN = None                     # Vermerkdatei; None = CNC/.fraes-history/karte_unvollstaendig.json
_offen_lock = threading.Lock()


def _offen_datei():
    return Path(OFFEN) if OFFEN else Path(pfade.CNC) / ".fraes-history" / "karte_unvollstaendig.json"


def _offen_lesen():
    try:
        d = json.loads(_offen_datei().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return d if isinstance(d, dict) else {}


def offen(pfad):
    """Note "upload aborted" for this path on the card (dict) or None. If the note file is unreadable, assume partial: an extra upload costs minutes, a stub on the card costs a workpiece."""
    try:
        return _offen_lesen().get(pfad)
    except (OSError, ValueError) as ex:
        return {"seit": "?", "grund": "Vermerkdatei nicht lesbar: %s" % ex}


def offen_setzen(pfad, eintrag):
    """Set the note (dict) or clear it (None). Write errors propagate: without a note, no upload."""
    with _offen_lock:
        p = _offen_datei()
        try:
            d = _offen_lesen()
        except ValueError:
            d = {}                                         # kaputt: neu anfangen (offen() wertete bis hier alles als halb)
        if eintrag is None:
            if pfad not in d:
                return
            del d[pfad]
        else:
            d[pfad] = eintrag
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_name("%s.%d.tmp" % (p.name, os.getpid()))
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)


def fortschritt(pfad=None):
    """State of the upload currently sending (pfad: only if it is this one) → {pfad, anteil, kb_s, rest_s} or None."""
    f = dict(_fortschritt)
    if not f.get("pfad") or (pfad and f["pfad"] != pfad) or not f.get("gesamt"):
        return None
    dauer = max(0.5, float(f["t"]) - float(f["start"]))
    kb_s = f["bytes"] / 1024.0 / dauer if f["bytes"] else 0.0
    rest = (f["gesamt"] - f["bytes"]) / 1024.0 / kb_s if kb_s > 0 else None
    return {"pfad": f["pfad"], "bytes": f["bytes"], "gesamt": f["gesamt"], "anteil": round(f["bytes"] / float(f["gesamt"]), 4),
            "kb_s": round(kb_s, 1), "rest_s": round(rest) if rest is not None else None}


def halt_fuer_thread(ev):
    """From now on the calling thread (an app upload) checks its own signal ev."""
    _lokal.halt = ev


def angehalten():
    ev = getattr(_lokal, "halt", None)
    return ANHALTEN.is_set() or (ev is not None and ev.is_set())


def aktiven_anhalten():
    """Stops the upload currently connected to the mill (not the waiting ones). → True if one was running."""
    ev = _aktiv["halt"]
    if ev is None:
        return False
    ev.set()
    return True


def _als_angehalten(r):
    if "Hochladen angehalten (in der App)" not in r["fehlt"]:
        r["fehlt"].append("Hochladen angehalten (in der App)")
    r["angehalten"], r["spaeter"] = True, False         # no retry, not even from the command line
    return r
SERVER = __import__("os").environ.get("VIBEMILL_SERVER", "http://0.0.0.0:8091")
APP_ZEIT, APP_ZEIT_START, APP_TAKT = 30.0, 120.0, 3.0   # seconds: queries / POST upload / interval (10 s was too tight)


def crc16(daten):
    """CRC16-CCITT/XMODEM (Start 0, Polynom 0x1021). Selbsttest: crc16(b'123456789') == 0x31C3."""
    crc = 0
    for b in daten:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) if crc & 0x8000 else crc << 1
            crc &= 0xFFFF
    return crc


def rahmen(art, inhalt=b""):
    teil = (1 + len(inhalt) + 2).to_bytes(2, "big") + bytes([art]) + inhalt
    return KOPF + teil + crc16(teil).to_bytes(2, "big") + ENDE


def _befehl(wort, pfad, zusatz=""):
    """Wie Controller.mkdirCommand() & Co.: Leerzeichen NUR im Pfad werden \\x01, danach escape() über alles."""
    text = "%s %s%s" % (wort, pfad.replace(" ", "\x01"), zusatz)
    return text.replace("?", "\x02").replace("*", "\x03").replace("!", "\x04").replace("~", "\x05").encode()


def ordnername(name):
    """Folder name → folder on the SD card: only ASCII letters, digits, _ and -."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name.translate(_UMLAUT))[:60]


def lies_rundruf(zeit=4.0):
    """[N03] Listens on UDP 3333. Returns {name, ip, port, frei, roh} or None if nothing was heard.
    frei is True only with an explicit '0' in the last field."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("", RUNDRUF_PORT))
        s.settimeout(zeit)
        roh, _ = s.recvfrom(512)
    except OSError:
        return None
    finally:
        s.close()
    text = roh.decode("ascii", "replace").strip(" \t\r\n\x00")     # as text, like the Home Assistant query (rundruf_roh)
    t = text.split(",")
    if len(t) < 4 or not t[2].strip().isdigit():
        return {"name": "", "ip": "", "port": 0, "frei": False, "roh": repr(roh), "text": text}
    return {"name": t[0], "ip": t[1].strip(), "port": int(t[2]), "frei": t[3] == "0", "roh": repr(roh), "text": text}


class Fraese:
    """A short connection to the machine. Only the commands that uploading needs."""

    def __init__(self, ip, port, zeit=15.0):
        self.s = socket.create_connection((ip, port), timeout=5)
        self.s.settimeout(zeit)
        self.puffer = bytearray()

    def schliessen(self):
        try:
            self.s.close()
        except OSError:
            pass

    def senden(self, art, inhalt=b""):
        # empfangen() leaves the socket timeout at its remainder (often fractions of a second); an 8 KB packet on slow Wi-Fi then failed with "timed out" in the middle of a frame. Sending gets its own timeout.
        self.s.settimeout(SENDE_FRIST)
        self.s.sendall(rahmen(art, inhalt))

    def empfangen(self, zeit=15.0):
        """Next valid frame as (type, content). Foreign data and frames with a bad CRC are skipped."""
        frist = time.monotonic() + zeit
        while True:
            i = self.puffer.find(KOPF)
            if i > 0:
                del self.puffer[:i]
            elif i < 0 and len(self.puffer) > 1:
                del self.puffer[:-1]                           # the last byte could be the start of a header
            if i >= 0 and len(self.puffer) >= 4:
                laenge = int.from_bytes(self.puffer[2:4], "big")
                gesamt = 4 + laenge + 2
                if laenge < 3 or laenge > 8200:
                    del self.puffer[:2]
                    continue
                if len(self.puffer) >= gesamt:
                    paket, fuss = bytes(self.puffer[2:4 + laenge]), bytes(self.puffer[4 + laenge:gesamt])
                    if fuss == ENDE and crc16(paket[:-2]) == int.from_bytes(paket[-2:], "big"):
                        del self.puffer[:gesamt]
                        return paket[2], paket[3:-2]
                    del self.puffer[:2]
                    continue
            rest = frist - time.monotonic()
            if rest <= 0:
                raise TimeoutError("Die Fräse antwortet nicht")
            self.s.settimeout(rest)
            neu = self.s.recv(65536)
            if not neu:
                raise ConnectionError("Die Fräse hat die Verbindung geschlossen (anderes Programm verbunden?)")
            self.puffer.extend(neu)

    def zustand(self):
        self.senden(A_EIN, b"?")
        frist = time.monotonic() + 5
        while time.monotonic() < frist:
            art, inhalt = self.empfangen(5)
            if art == R_STATUS:
                text = inhalt.decode("ascii", "replace")
                return text.lstrip("<").split("|")[0].split(":")[0]
        raise TimeoutError("keine Statuszeile")

    def ordner_anlegen(self, pfad):
        """mkdir; the firmware reports an existing folder as an error, which does not matter here."""
        self.senden(A_TEXT, _befehl("mkdir", pfad, " -e"))
        frist = time.monotonic() + 5
        while time.monotonic() < frist:
            try:
                art, _ = self.empfangen(frist - time.monotonic())
            except TimeoutError:
                return None
            if art in (R_FERTIG, R_FEHLER):
                return art == R_FERTIG
        return None

    def md5_auf_karte(self, pfad):
        """MD5 of the file on the card (header of a 'download', then abort) or None if it does not exist.
        If an "upload aborted" note is open for the path, returns None without asking: otherwise the firmware reports the MD5 of the full file even when only a stub is on the card."""
        if offen(pfad):
            return None
        self.senden(A_DATEI, _befehl("download", pfad, "\n"))
        try:
            while True:
                art, inhalt = self.empfangen(8)
                if art == D_MD5:
                    self.senden(D_ABBRUCH)
                    self._leeren()
                    return inhalt.decode("ascii", "replace").strip() or None
                if art in (D_ABBRUCH, R_FEHLER):
                    self._leeren()
                    return None
        except TimeoutError:
            self.senden(D_ABBRUCH)
            self._leeren()
            return None

    def _leeren(self, zeit=0.3):
        try:
            while True:
                self.empfangen(zeit)
        except (TimeoutError, OSError):
            pass

    def hochladen(self, pfad, daten, zeit=15.0):
        """Write one file. Returns its MD5; raises an error on abort or timeout."""
        md5 = hashlib.md5(daten).hexdigest().encode()
        pakete = math.ceil(len(daten) / PAKET)
        offen_setzen(pfad, {"seit": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "md5": md5.decode(),
                            "bytes": len(daten), "grund": "Upload begonnen, aber nicht bis zum letzten Paket"})
        self.senden(A_DATEI, _befehl("upload", pfad, "\n"))
        _fortschritt.update(pfad=pfad, bytes=0, gesamt=len(daten), start=time.time(), t=time.time())
        time.sleep(0.2)
        letzte = (D_MD5, md5)
        self.senden(*letzte)
        fortschritt = time.monotonic()
        try:
            while True:
                # Watchdog: after "Machine receive file time out!" the mill gave up but kept sending messages, and the loop waited 11 minutes. Abort after STILLSTAND s without a new request.
                if angehalten():
                    raise Fehler("Hochladen angehalten (in der App)")
                if time.monotonic() - fortschritt > STILLSTAND:
                    raise TimeoutError("Die Fräse nimmt keine Daten mehr an (%d s ohne Anfrage)" % STILLSTAND)
                art, inhalt = self.empfangen(zeit)
                if art < D_MD5:
                    if b"receive file time out" in inhalt.lower():
                        raise TimeoutError("Die Fräse meldet: Machine receive file time out")
                    continue                                   # Statuszeilen, Meldungen
                fortschritt = time.monotonic()
                if art == D_ABBRUCH:
                    raise Fehler("Die Fräse hat das Hochladen von %s abgebrochen" % pfad)
                if art == D_NOCHMAL:
                    self.senden(*letzte)
                elif art == D_MD5:
                    letzte = (D_MD5, md5)
                    self.senden(*letzte)
                elif art == D_UEBERSICHT:
                    letzte = (D_UEBERSICHT, struct.pack(">IH", pakete, PAKET))
                    self.senden(*letzte)
                elif art == D_DATEN:
                    nr = int.from_bytes(inhalt[:4], "big")
                    if not 1 <= nr <= pakete:
                        raise Fehler("Die Fräse verlangt Paket %d von %d" % (nr, pakete))
                    letzte = (D_DATEN, inhalt[:4] + daten[(nr - 1) * PAKET:nr * PAKET])
                    self.senden(*letzte)
                    _fortschritt.update(bytes=max(_fortschritt.get("bytes") or 0, min(len(daten), nr * PAKET)), t=time.time())
                elif art == D_ENDE:
                    offen_setzen(pfad, None)
                    _fortschritt.update(pfad=None)
                    return md5.decode()
        except (TimeoutError, Fehler):
            _fortschritt.update(pfad=None)
            try:
                self.senden(D_ABBRUCH)
            except OSError:
                pass
            raise


def _verbinden(rundruf, versuche=3):
    """[N03] Connects only when 'free'. If the slot is taken after all (Home Assistant query at the same moment), wait briefly."""
    if fremde_verbindung is not None:
        geliehen = fremde_verbindung()
        if geliehen:
            return geliehen
    letzter = None
    for n in range(versuche):
        r = rundruf()
        if not r:
            raise Fehler("Kein Rundruf der Fräse zu hören (UDP 3333). Ist sie eingeschaltet und im WLAN?")
        if not r["frei"]:
            raise Fehler("Die Fräse ist belegt (Rundruf %s): Makera Studio oder die Handy-App ist verbunden. "
                         "Dort trennen (Disconnect) und neu aufrufen." % r["roh"])
        f = None
        try:
            f = Fraese(r["ip"], r["port"])
            z = f.zustand()
            return f, r, z
        except (OSError, TimeoutError) as ex:
            letzter = ex
            if f:
                f.schliessen()
            time.sleep(3 * (n + 1))
    raise Fehler("Keine Verbindung zur Fräse: %s" % letzter)


def _protokoll(cnc, eintraege):
    p = Path(cnc) / ".fraes-history" / "hochgeladen.jsonl"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        for e in eintraege:
            f.write(json.dumps(e, ensure_ascii=False) + "\n")


def hochladen(ordner, cnc=None, trocken=False, rundruf=None, nur=None):
    """Uploads the .nc files of a READY job folder to /sd/gcodes/<folder name>/. Returns a report (dict).
    nur: file names to upload (queue, one file per entry); None = all."""
    ordner, cnc = Path(ordner), Path(cnc or pfade.CNC)
    rundruf = rundruf or lies_rundruf
    b = bereit.pruefen(ordner, cnc=cnc)
    r = {"ok": False, "ordner": str(ordner), "titel": b.get("titel", ""), "fehlt": list(b["fehlt"]), "dateien": [],
         "ziel": "", "trocken": trocken, "fraese": "", "zustand": ""}
    if b["fehlt"]:
        r["fehlt"].insert(0, "Der Job ist nicht BEREIT; erst die Punkte unter „fehlt“ beheben und vibemill bereit")
        return r
    if not any(m["aktuell"] for m in b["mappen"]):
        r["fehlt"].append("Keine Mappe auf dem Stand: erst `vibemill bereit` aufrufen, sonst findet das Fräsarchiv "
                          "die Dateien nicht")
        return r
    r["ziel"] = "%s/%s" % (ZIEL, ordnername(b["name"]))
    global AKTUELL
    AKTUELL = r["ziel"]
    for d in b["dateien"]:
        if not DATEINAME_OK.match(d["datei"]):
            r["fehlt"].append("Dateiname %s: nur Buchstaben ohne Umlaut, Ziffern, . _ - (SD-Karte)" % d["datei"])
        r["dateien"].append({"datei": d["datei"], "maschine": "%s/%s" % (r["ziel"], d["datei"]),
                             "sha256": d["sha256"], "status": "geplant"})
    if nur is not None:
        fehlen = sorted(set(nur) - {d["datei"] for d in r["dateien"]})
        if fehlen:
            r["fehlt"].append("Nicht (mehr) im Job-Ordner: %s" % ", ".join(fehlen))
        r["dateien"] = [d for d in r["dateien"] if d["datei"] in set(nur)]
    if r["fehlt"]:
        return r
    if trocken:
        rr = rundruf()
        r["fraese"] = rr["roh"] if rr else "kein Rundruf gehört"
        r["ok"] = bool(rr and rr["frei"])
        if not r["ok"]:
            r["fehlt"].append("Die Fräse ist gerade nicht frei (%s)" % r["fraese"])
        return r
    if fremde_verbindung is None:
        # Command line on the PC: if the vibemill app holds the mill (permanent connection), it does the upload.
        ueber = _ueber_app(b, r, cnc, nur=nur)
        if ueber is not None:
            return ueber
    try:                                                   # [R01] never two sessions on the mill at once
        with platz.leihe(geraete=("carvera",), rang=2, zweck="hochladen " + r["ziel"], warten_min=10):
            return _verbunden(r, ordner, cnc, rundruf)
    except platz.Fehler as ex:
        r["fehlt"].append("Eine andere Sitzung ist gerade an der Fräse: %s" % ex)
        r["spaeter"] = True
        return r


def _ueber_app(b, r, cnc, warten_s=900, nur=None):
    """While the vibemill app (container) is permanently connected to the mill, the broadcast query reports "busy". If it is connected, the command line asks the app to upload the folder and waits for its report.
    Returns None if the app is not connected or not reachable (then the caller uploads itself)."""
    import urllib.error
    import urllib.request

    def hole(pfad, daten=None, zeit=None):
        req = urllib.request.Request(SERVER + pfad, data=json.dumps(daten).encode() if daten is not None else None,
                                     headers={"Content-Type": "application/json"}, method="POST" if daten is not None else "GET")
        with urllib.request.urlopen(req, timeout=zeit or APP_ZEIT) as antwort:
            return json.loads(antwort.read().decode("utf-8"))

    def zeitablauf(ex):
        return isinstance(ex, TimeoutError) or isinstance(getattr(ex, "reason", None), TimeoutError)

    def http_text(ex):
        try:
            return json.loads(ex.read().decode("utf-8")).get("detail") or str(ex)
        except Exception:  # noqa: BLE001
            return str(ex)

    def langsam(was):
        # The app was busy computing renders and did not answer within 10 s, which caused a traceback. Now it cleanly reports "later".
        r["fehlt"].append("Die vibemill-App antwortet nicht (%s, %s) – später nochmal" % (was, SERVER))
        r["spaeter"] = True
        return r
    try:
        if hole("/api/fraese/verbindung").get("verbindung") != "verbunden":
            return None
    except Exception as ex:  # noqa: BLE001 - App nicht erreichbar: wie bisher selbst; nur langsam: nicht selbst ran
        return langsam("Verbindung") if zeitablauf(ex) else None
    pfad = next((m["pfad"] for m in b["mappen"] if m.get("aktuell")), None)
    try:
        mid = Path(pfad).relative_to(Path(cnc)).as_posix()         # _bereit/<name> or <YYYY>/<MM>/<name>
    except (TypeError, ValueError):
        mid = "_bereit/" + Path(pfad or b["name"]).name

    def laufender():
        """Is the app already uploading this folder (the POST arrived, only the response did not)?"""
        try:
            return next((x for x in reversed(hole("/api/hochladen").get("uploads") or [])
                         if x.get("mappe") == mid and x.get("laeuft")), None)
        except Exception:  # noqa: BLE001
            return None
    try:
        u = hole("/api/hochladen", {"mappe": mid, "warten_min": 30, "nur": list(nur) if nur else None},
                 zeit=APP_ZEIT_START)
    except urllib.error.HTTPError as ex:
        r["fehlt"].append("Die vibemill-App lädt nicht hoch: %s" % http_text(ex))
        return r
    except Exception as ex:  # noqa: BLE001
        u = laufender()
        if u is None:
            return langsam("hochladen") if zeitablauf(ex) else langsam("hochladen: %s" % ex)
    frist = time.monotonic() + warten_s
    fehler = 0
    while time.monotonic() < frist:
        time.sleep(APP_TAKT)
        try:
            u = hole("/api/hochladen/" + u["id"])
            fehler = 0
        except urllib.error.HTTPError as ex:
            if ex.code == 404:                                  # App was restarted: the upload is gone
                r["fehlt"].append("Die vibemill-App wurde während des Hochladens neu gestartet – später nochmal")
                r["spaeter"] = True
                return r
            fehler += 1
        except Exception:  # noqa: BLE001 - kurz langsam/weg: weiter warten
            fehler += 1
        if fehler >= 20:
            return langsam("Bericht")
        if not u.get("laeuft"):
            break
    bericht = u.get("bericht") or {}
    r.update({k: v for k, v in bericht.items() if k in ("ok", "fehlt", "dateien", "ziel", "fraese", "zustand", "spaeter",
                                                        "angehalten")})
    r["fraese"] = (r.get("fraese") or "") + " (über die vibemill-App, %s)" % SERVER
    if not bericht:
        if u.get("laeuft"):
            r["fehlt"].append("Die vibemill-App lädt noch hoch (seit %s): %s – später nochmal nachsehen"
                              % (u.get("start"), "; ".join(u.get("log", [])[-2:])))
            r["spaeter"] = True
        else:
            r["fehlt"].append("Die vibemill-App hat keinen Bericht geliefert (%s)" % "; ".join(u.get("log", [])[-3:]))
    return r


def einreihen(ordner, jetzt=False, dateien=None, von="", warten_min=0.0, cnc=None):
    """App queue. Checks BEREIT, enqueues the files (one entry per file, a newer version replaces the old one) and returns immediately. jetzt=True: the next job the user is waiting for. It uploads as soon as the mill is idle and waits up to max(15, warten_min) minutes for the report. If the app is not reachable: with jetzt it uploads directly, otherwise nothing happens."""
    import urllib.error
    import urllib.request
    import sys
    ordner, cnc = Path(ordner), Path(cnc or pfade.CNC)
    b = bereit.gemerkt(ordner, cnc)          # Fresh BEREIT, folder unchanged: do not recheck everything
    if b:
        print("BEREIT von %s übernommen (Ordner, Mappe und vibemill unverändert)" % b["gemerkt"], file=sys.stderr,
              flush=True)
    else:
        print("prüfe BEREIT … (große Dateien: einige Minuten, nicht abbrechen)", file=sys.stderr, flush=True)
        b = bereit.pruefen(ordner, cnc=cnc)
    r = {"ok": False, "ordner": str(ordner), "titel": b.get("titel", ""), "fehlt": list(b["fehlt"]), "dateien": [],
         "ziel": "", "trocken": False, "fraese": "", "zustand": "", "eingereiht": None, "gemerkt": b.get("gemerkt")}
    if b["fehlt"]:
        r["fehlt"].insert(0, "Der Job ist nicht BEREIT; erst die Punkte unter „fehlt“ beheben und vibemill bereit")
        return r
    pfad = next((m["pfad"] for m in b["mappen"] if m.get("aktuell")), None)
    if not pfad:
        r["fehlt"].append("Keine Mappe auf dem Stand: erst `vibemill bereit` aufrufen")
        return r
    try:
        mid = Path(pfad).relative_to(cnc).as_posix()
    except ValueError:
        mid = "_bereit/" + Path(pfad).name
    r["ziel"] = "%s/%s" % (ZIEL, ordnername(b["name"]))

    def hole(pfad_api, daten=None):
        req = urllib.request.Request(SERVER + pfad_api, data=json.dumps(daten).encode() if daten is not None else None,
                                     headers={"Content-Type": "application/json"},
                                     method="POST" if daten is not None else "GET")
        with urllib.request.urlopen(req, timeout=APP_ZEIT) as antwort:
            return json.loads(antwort.read().decode("utf-8"))
    try:
        e = hole("/api/schlange", {"mappe": mid, "dateien": list(dateien or []), "von": von, "jetzt": bool(jetzt)})
    except urllib.error.HTTPError as ex:
        text = ex.read().decode("utf-8", "replace")
        try:
            detail = json.loads(text).get("detail") or str(ex)
        except Exception:  # noqa: BLE001
            detail = str(ex)
        if ex.code in (404, 405) and detail in ("Not Found", "Method Not Allowed"):
            # App still runs without a queue (before its restart): go directly through the app
            return hochladen(ordner, cnc=cnc, nur=dateien)
        r["fehlt"].append("Die vibemill-App reiht nicht ein: %s" % detail)
        return r
    except Exception as ex:  # noqa: BLE001 - App nicht erreichbar
        if jetzt:
            return hochladen(ordner, cnc=cnc, nur=dateien)
        r["fehlt"].append("Die vibemill-App ist nicht erreichbar (%s): nichts eingereiht – später nochmal" % ex)
        r["spaeter"] = True
        return r
    r["eingereiht"] = {k: e.get(k) for k in ("neu", "ersetzt", "schon_drauf", "stand", "grund", "summe_min")}
    meine = [x for x in e.get("eintraege") or [] if x.get("mappe") == mid and (not dateien or x["datei"] in dateien)]
    wartend = [x for x in e.get("eintraege") or [] if x.get("status") in ("wartet", "laedt")]
    for x in meine:
        platz = next((i + 1 for i, y in enumerate(wartend) if y["id"] == x["id"]), None)
        r["dateien"].append({"datei": x["datei"], "maschine": x["karte"], "sha256": x["sha256"],
                             "status": x["status"] + (" (Platz %d)" % platz if platz else ""), "id": x["id"]})
    for datei in e.get("schon_drauf") or []:
        r["dateien"].append({"datei": datei, "maschine": "%s/%s" % (r["ziel"], datei), "status": "war schon drauf"})
    if not jetzt:
        r["ok"] = True
        return r
    ids = {x["id"] for x in meine if x.get("status") in ("wartet", "laedt")}
    frist = time.monotonic() + max(15.0, warten_min) * 60
    while ids and time.monotonic() < frist:
        time.sleep(APP_TAKT * 3)
        try:
            e = hole("/api/schlange")
        except Exception:  # noqa: BLE001
            continue
        stand = {x["id"]: x for x in e.get("eintraege") or []}
        for d in r["dateien"]:
            x = stand.get(d.get("id"))
            if x:
                d["status"] = x["status"] + (": " + x["meldung"] if x.get("meldung") else "")
        ids = {i for i in ids if (stand.get(i) or {}).get("status") in ("wartet", "laedt")}
    offen_ = [d for d in r["dateien"] if d["status"].split(":")[0] in ("wartet", "laedt", "fehler", "angehalten")]
    for d in offen_:
        r["fehlt"].append("%s: %s" % (d["datei"], d["status"]))
    r["spaeter"] = any(d["status"].startswith(("wartet", "laedt")) for d in offen_)
    r["ok"] = not offen_
    r["eingereiht"]["fertig"] = r["ok"]
    return r


def _verbunden(r, ordner, cnc, rundruf):
    try:
        f, rr, z = _verbinden(rundruf)
    except Fehler as ex:
        r["fehlt"].append(str(ex))
        r["spaeter"] = "belegt" in str(ex)               # Studio/app connected: try again later
        return r
    r["fraese"], r["zustand"] = "%s %s:%s" % (rr["name"], rr["ip"], rr["port"]), z
    jetzt = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    protokoll = []
    _aktiv["halt"] = getattr(_lokal, "halt", None)
    try:
        if z not in ERLAUBT:
            r["fehlt"].append("Die Fräse meldet „%s“; hochgeladen wird nur bei %s" % (z, " oder ".join(ERLAUBT)))
            r["spaeter"] = True                            # A job is running: upload afterwards
            return r
        f.ordner_anlegen(r["ziel"])
        for d in r["dateien"]:
            if angehalten():
                _als_angehalten(r)
                break
            daten = (ordner / d["datei"]).read_bytes()
            if hashlib.sha256(daten).hexdigest() != d["sha256"]:
                d["status"] = "Datei hat sich seit der Prüfung geändert"
                r["fehlt"].append("%s: geändert, erst vibemill bereit" % d["datei"])
                break
            md5 = hashlib.md5(daten).hexdigest()
            halb = offen(d["maschine"])
            if f.md5_auf_karte(d["maschine"]) == md5:
                d["status"] = "war schon drauf"
            else:
                t0 = time.monotonic()
                f.hochladen(d["maschine"], daten)
                if f.md5_auf_karte(d["maschine"]) != md5:
                    d["status"] = "MD5 auf der Karte stimmt nicht"
                    r["fehlt"].append("%s: nach dem Hochladen weicht die MD5 auf der Karte ab" % d["datei"])
                    break
                d["status"] = "hochgeladen (%d KB, %.0f s)" % (len(daten) // 1024, time.monotonic() - t0)
                if halb:
                    d["status"] += ", ersetzt den abgebrochenen Upload von %s" % str(halb.get("seit", "?"))[:16]
            d["md5"] = md5
            protokoll.append({"zeit": jetzt, "maschine": d["maschine"], "sha256": d["sha256"], "md5": md5,
                              "quelle": pfade.anzeige(ordner / d["datei"]), "titel": r["titel"]})
    except (Fehler, OSError, TimeoutError) as ex:
        r["fehlt"].append("Abgebrochen: %s" % ex)
        # Timeout/Wi-Fi: try again later (hochladen_wartend); the MD5 detects what is already on the mill and skips it
        r["spaeter"] = isinstance(ex, (OSError, TimeoutError)) or "abgebrochen" in str(ex)
        if angehalten():
            _als_angehalten(r)
    finally:
        _aktiv["halt"] = None
        f.schliessen()
        if protokoll:
            _protokoll(cnc, protokoll)
    r["ok"] = not r["fehlt"]
    return r


def hochladen_wartend(ordner, warten_min, alle_s=120, melden=print, **kw):
    """Like hochladen(), but while the mill is milling or Studio is connected, retry every `alle_s` seconds, for at most `warten_min` minutes. Each attempt only knocks when the broadcast query says 'free' (N03), like the HA query."""
    frist = time.monotonic() + warten_min * 60
    while True:
        r = hochladen(ordner, **kw)
        if angehalten() and not r["ok"]:
            return _als_angehalten(r)
        if r["ok"] or not r.get("spaeter") or r.get("angehalten") or time.monotonic() + alle_s > frist:
            return r
        melden("%s warte: %s" % (dt.datetime.now().strftime("%H:%M"), r["fehlt"][-1]))
        ende = time.monotonic() + alle_s                  # Wait, but notice a "⏹" immediately
        while time.monotonic() < ende:
            if angehalten():
                return _als_angehalten(r)
            time.sleep(min(1.0, max(0.0, ende - time.monotonic())))


def eintrag_fuer(cnc, maschine):
    """Studio reporter: the last upload entry for exactly this path on the card, or None."""
    p = Path(cnc) / ".fraes-history" / "hochgeladen.jsonl"
    try:
        zeilen = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    for z in reversed(zeilen):
        try:
            e = json.loads(z)
        except ValueError:
            continue
        if e.get("maschine") == maschine:
            return e
    return None


def bericht(r):
    z = []
    ein = r.get("eingereiht")
    if ein and r["ok"] and not ein.get("fertig"):
        z.append("EINGEREIHT: %s → %s (Warteschlange der App: nachts ab %d Uhr oder auf „Frei“ in vibemill, nur wenn "
                 "die Fräse steht)" % (r["titel"], r["ziel"], 23))
        if ein.get("schon_drauf"):
            z.append("  schon drauf: %s" % ", ".join(ein["schon_drauf"]))
        z.append("  Wartet insgesamt: ~%s min. Ist es der nächste Job, auf den jemand wartet: --jetzt"
                 % ein.get("summe_min"))
        z += ["  %s  %s" % (d["maschine"], d["status"]) for d in r["dateien"]]
        return "\n".join(z)
    if r["ok"] and r["trocken"]:
        z.append("PROBE OK: %s → %s (nichts geschrieben; Fräse frei: %s)" % (r["titel"], r["ziel"], r["fraese"]))
    elif r["ok"]:
        z.append("HOCHGELADEN: %s → %s" % (r["titel"], r["ziel"]))
    else:
        z.append("NICHT HOCHGELADEN: %s" % r["ordner"])
        z += ["  fehlt: " + f for f in r["fehlt"]]
        if r.get("angehalten"):
            z.append("  ⏹ In der App angehalten – kein neuer Versuch von selbst; neu: vibemill hochladen")
    if r["fraese"] and not r["trocken"]:
        z.append("Fräse: %s, Zustand %s" % (r["fraese"], r["zustand"] or "?"))
    if r["dateien"]:
        z.append("Dateien:")
        z += ["  %s  %s" % (d["maschine"], d["status"]) for d in r["dateien"]]
    if r["ok"] and not r["trocken"]:
        z.append("In Makera Studio: File Storage → gcodes → %s → %s → Select. Starten, Nullpunkt und Antasten "
                 "bleiben beim Nutzer." % (r["ziel"].rsplit("/", 1)[-1], r["dateien"][0]["datei"]))
    return "\n".join(z)

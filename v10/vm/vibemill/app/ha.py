# -*- coding: utf-8 -*-
"""Reads Home Assistant (running/stopped, power, camera) and switches the mill's socket.

Access, in this order:
1. Long-lived token created by the owner: file ~/.vibemill/ha_token (token only) or environment variable
   VIBEMILL_HA_TOKEN; address VIBEMILL_HA_URL (without it nothing is asked). vibemill never creates tokens itself.
2. Otherwise, only on the owner's PC: SSH to the terminal add-on (nutzer@0.0.0.0) and the Supervisor API, as the
   Claude sessions do. Slow (~1–2 s per query), so it is queried at most every ABFRAGE_S seconds.
Without either, the app shows "Home Assistant not connected" and otherwise runs normally.
"""
import json
import os
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

ABFRAGE_S = 5.0
SSH_ZIEL = os.environ.get("VIBEMILL_HA_SSH", "")
URL = os.environ.get("VIBEMILL_HA_URL", "").rstrip("/")
TOKEN_DATEI = Path(os.environ.get("VIBEMILL_HA_TOKEN_DATEI", str(Path.home() / ".vibemill" / "ha_token")))

ENTITAETEN = {
    "lauf": os.environ.get("VIBEMILL_HA_LAUF", ""),                         # Mill archive: running according to power draw
    "steckdose": os.environ.get("VIBEMILL_HA_STECKDOSE", ""),
    "leistung": os.environ.get("VIBEMILL_HA_LEISTUNG", ""),
    "kamera": os.environ.get("VIBEMILL_HA_KAMERA", ""),
    "luft": os.environ.get("VIBEMILL_HA_LUFT", ""),
    # packages/carvera.yaml: polls every 30 s, only when NO controller is connected (one connection, N03).
    # Then it gives line, percent, tool and position exactly. If the Makera app is disconnected after the start,
    # vibemill knows exactly where the program stands.
    "abfrage": os.environ.get("VIBEMILL_HA_ABFRAGE", ""),
    "lage": os.environ.get("VIBEMILL_HA_LAGE", ""),
}

_lock = threading.Lock()
_stand = {"zeit": 0.0, "zustaende": {}, "fehler": "", "weg": ""}


def _token():
    t = os.environ.get("VIBEMILL_HA_TOKEN", "").strip()
    if t:
        return t
    try:
        return TOKEN_DATEI.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _http(pfad, daten=None, roh=False, zeit=6.0):
    req = urllib.request.Request(URL + pfad, data=json.dumps(daten).encode() if daten is not None else None,
                                 headers={"Authorization": "Bearer " + _token(), "Content-Type": "application/json"},
                                 method="POST" if daten is not None else "GET")
    with urllib.request.urlopen(req, timeout=zeit) as r:
        b = r.read()
    return b if roh else json.loads(b.decode("utf-8"))


def _ssh(befehl, zeit=20.0, roh=False):
    skript = ('export SUPERVISOR_TOKEN="$(cat /run/s6/container_environment/SUPERVISOR_TOKEN)"; ' + befehl)
    # Otherwise Windows OpenSSH fails against the add-on with "Corrupted MAC on input"; it works with SHA-256 MACs
    r = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6",
                        "-o", "MACs=hmac-sha2-256-etm@openssh.com,hmac-sha2-256", SSH_ZIEL, skript],
                       capture_output=True, timeout=zeit, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        raise OSError("ssh: " + r.stderr.decode("utf-8", "replace")[-300:])
    return r.stdout if roh else r.stdout.decode("utf-8", "replace")


def _ssh_get(pfad):
    return ("curl -s -m 8 -H \"Authorization: Bearer $SUPERVISOR_TOKEN\" "
            "http://supervisor/core/api%s" % pfad)


def _nicht_im_test(was):
    """--testbetrieb (PC neben dem Container): nichts nach außen schreiben."""
    if os.environ.get("VIBEMILL_TESTBETRIEB") == "1":
        raise RuntimeError("Testbetrieb: %s ist gesperrt" % was)


def weg():
    if _token() and URL:
        return "token"
    return "ssh" if SSH_ZIEL else ""


def zustaende(erzwingen=False):
    """States of the mill entities (cached, refreshed at most every ABFRAGE_S seconds)."""
    with _lock:
        if not erzwingen and time.time() - _stand["zeit"] < ABFRAGE_S:
            return dict(_stand)
        ids = [e for e in ENTITAETEN.values() if e]
        z, fehler = {}, ""
        if not ids or not weg():
            _stand.update({"zeit": time.time(), "zustaende": z, "fehler": fehler, "weg": weg()})
            return dict(_stand)
        try:
            if weg() == "token":
                for e in ids:
                    try:
                        z[e] = _http("/api/states/" + e)
                    except Exception:  # noqa: BLE001 - fehlende Entität
                        pass
            else:
                cmd = "; ".join("echo '@@%s'; %s" % (e, _ssh_get("/states/" + e)) for e in ids)
                text = _ssh(cmd)
                for block in text.split("@@")[1:]:
                    eid, _, rest = block.partition("\n")
                    try:
                        j = json.loads(rest.strip())
                        if "entity_id" in j:
                            z[eid.strip()] = j
                    except ValueError:
                        pass
        except Exception as ex:  # noqa: BLE001
            fehler = str(ex)[:300]
        _stand.update({"zeit": time.time(), "zustaende": z, "fehler": fehler, "weg": weg()})
        return dict(_stand)


def verlauf(entitaet, t0, t1=None):
    """States of an entity between t0 and t1 (epoch s) from the HA history: [(time, state)], ascending. Raises on errors (the caller decides what applies without an answer)."""
    import datetime as dt
    import urllib.parse
    von = dt.datetime.fromtimestamp(float(t0), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
    pfad = "/history/period/%s?filter_entity_id=%s&minimal_response&no_attributes" % (urllib.parse.quote(von),
                                                                                    urllib.parse.quote(entitaet))
    if t1:
        bis = dt.datetime.fromtimestamp(float(t1), dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+00:00")
        pfad += "&end_time=" + urllib.parse.quote(bis)
    if weg() == "token":
        d = _http("/api" + pfad, zeit=10.0)
    else:
        d = json.loads(_ssh(_ssh_get(pfad), zeit=25.0))
    out = []
    for z in (d[0] if d else []):
        try:
            t = dt.datetime.fromisoformat(str(z.get("last_changed"))).timestamp()
        except (TypeError, ValueError):
            continue
        out.append((t, z.get("state")))
    return sorted(out)


def kurz():
    """For the UI: running, since, socket on, power in W."""
    s = zustaende()
    z = s["zustaende"]

    def st(rolle):
        e = ENTITAETEN.get(rolle)
        return z.get(e) if e else None
    lauf, dose, leist = st("lauf"), st("steckdose"), st("leistung")
    ab = (st("abfrage") or {}).get("attributes", {})
    luft = st("luft")
    return {
        "verbunden": bool(z) and not s["fehler"],
        "weg": s["weg"], "fehler": s["fehler"],
        "laeuft": (lauf or {}).get("state") == "on" if lauf else None,
        "seit": (lauf or {}).get("last_changed"),
        "steckdose_an": (dose or {}).get("state") == "on" if dose else None,
        "leistung_w": _zahl((leist or {}).get("state")),
        "kamera": bool(st("kamera")),
        "lage": (st("lage") or {}).get("state", ""),
        "luft": (luft or {}).get("state") if luft else None,
        "maschine": {
            "erreichbar": ab.get("erreichbar"), "belegt": ab.get("belegt"),
            "auftrag_laeuft": ab.get("auftrag_laeuft"), "zeile": ab.get("auftrag_zeilen"),
            "prozent": ab.get("auftrag_prozent"), "sekunden": ab.get("auftrag_sekunden"),
            "werkzeug": ab.get("werkzeug"), "werkzeug_ziel": ab.get("werkzeug_ziel"),
            "halt": ab.get("halt_grund_text"), "zustand": (st("abfrage") or {}).get("state"),
            "x": ab.get("werkstueck_x"), "y": ab.get("werkstueck_y"), "z": ab.get("werkstueck_z"),
            "stand": (st("abfrage") or {}).get("last_updated"),
        },
        "abgefragt": s["zeit"],
    }


def _zahl(v):
    try:
        return round(float(v), 1)
    except (TypeError, ValueError):
        return None


def steckdose(an):
    """Switch the mill's socket. Switching off is refused while HA reports 'running'."""
    _nicht_im_test("Steckdose schalten")
    if not an:
        k = kurz()
        if k.get("laeuft"):
            raise RuntimeError("Die Fräse läuft laut Home Assistant – Ausschalten nur im Stillstand")
    if not ENTITAETEN["steckdose"] or not weg():
        raise RuntimeError("Für die Fräse ist keine Steckdose eingerichtet")
    dienst = "turn_on" if an else "turn_off"
    daten = {"entity_id": ENTITAETEN["steckdose"]}
    if weg() == "token":
        _http("/api/services/switch/" + dienst, daten)
    else:
        _ssh("curl -s -m 8 -X POST -H \"Authorization: Bearer $SUPERVISOR_TOKEN\" -H 'Content-Type: application/json' "
             "-d '%s' http://supervisor/core/api/services/switch/%s" % (json.dumps(daten), dienst))
    zustaende(erzwingen=True)
    return kurz()


def dienst(domain, service, daten):
    """Call an HA service (e.g. shell_command.fraes_history_ablegen for evaluating a run)."""
    _nicht_im_test("HA-Dienst %s.%s" % (domain, service))
    if weg() == "token":
        return _http("/api/services/%s/%s" % (domain, service), daten, zeit=20)
    roh = json.dumps(daten)
    if "'" in roh:
        raise ValueError("Daten mit Hochkomma gehen über SSH nicht")
    return _ssh("curl -s -m 15 -X POST -H \"Authorization: Bearer $SUPERVISOR_TOKEN\" -H 'Content-Type: application/json' "
                "-d '%s' http://supervisor/core/api/services/%s/%s" % (roh, domain, service))


def zustand_setzen(entitaet, daten):
    """Set the state of an app-owned entity in HA (REST /api/states, e.g. sensor.vibemill_lauf). Token only."""
    _nicht_im_test("HA-Zustand %s" % entitaet)
    if weg() != "token":
        return None
    return _http("/api/states/" + entitaet, daten, zeit=10)


def kamerabild():
    e = ENTITAETEN["kamera"]
    if not e or not weg():
        raise OSError("Für die Fräse ist keine Kamera eingerichtet")
    if weg() == "token":
        return _http("/api/camera_proxy/" + e, roh=True, zeit=10)
    return _ssh("curl -s -m 10 -H \"Authorization: Bearer $SUPERVISOR_TOKEN\" "
                "http://supervisor/core/api/camera_proxy/%s" % e, roh=True)


def kamerastrom():
    """Running MJPEG stream of the CarveraCam, as the HA dashboard shows it (camera_proxy_stream, ~6 frames/s).
    Token only; returns the open response (the caller reads and closes it)."""
    if weg() != "token":
        raise OSError("Live-Bild braucht ein Home-Assistant-Token (über SSH nur Einzelbilder)")
    req = urllib.request.Request(URL + "/api/camera_proxy_stream/" + ENTITAETEN["kamera"],
                                 headers={"Authorization": "Bearer " + _token()})
    return urllib.request.urlopen(req, timeout=10)

# -*- coding: utf-8 -*-
"""Compute slot [R01]: coordinates the heavy computations of the CNC and 3D-printing sessions on this PC, without gridlock.

All CNC and 3D-printing sessions use the PC and the server, coordinate with each other and form rankings and orders. The goal is maximum efficiency without gridlocks. The server part (the compute server) is built only by the infrastructure thread (RECHENKNECHT_VIBEMILL.md); until it exists: PC, coordinated.

No service, only files under ~/.vibemill/plaetze/ (not AppData: Claude Desktop redirects writes there):
- Every heavy computation first borrows everything it needs AT ONCE: GB of commit memory, cores, devices (carvera,
  x2d). Whoever gets everything at once or nothing never holds anything while waiting for something else.
- The bottleneck is the free commit memory, not RAM: GlobalMemoryStatusEx.ullAvailPageFile.
- Granting is by rank (RAENGE), by arrival at equal rank. Only an entry that shares nothing with a waiting one (no memory, no cores, no device) may pass it. So no large computation starves behind many small ones.
- Every entry has a heartbeat. Without a heartbeat it expires after leihe_s: a crashed session holds nothing.
- [R03] Never kill foreign processes. Note: on Windows os.kill(pid, 0) KILLS the process; hence heartbeat only.
  The only exception (when too little RAM is free, these 3 programs may always be closed: Firefox, Bambu Studio, FreeCAD; Firefox restores its tabs): freiraeumen() closes them GENTLY (taskkill without /F = like the ×), waits briefly and leaves them alone if they do not close (a save prompt = unsaved work). FreeCAD listening on a TCP port (a Claude session controls it via MCP) stays open.
- `lauf` measures the peak commit memory of the whole process tree (Windows job object) and writes it with the duration to verlauf.jsonl. Sessions use it to estimate their need next time (`vibemill platz verlauf`).
- 🔴 External interface: the compute-server collector on the laptop (fetches server jobs and computes them here, entry "rechenknecht-abholer") calls einstellung(), eintraege(), frei_gb() and leihe(gb=, kerne=, rang=, zweck=,
  wer=, warten_min=, cfg=). Do not change names and keyword arguments without notifying the compute-server session (test "platz-Schnittstelle").
"""
import ctypes
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import tomllib
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import pfade

EINSTELLUNG = pfade.DATEN / "rechenplatz.toml"
RAENGE = {1: "jemand wartet an der Maschine", 2: "Job vorbereiten", 3: "Gegenprobe oder Serie", 4: "Hintergrund"}
GERAETE = ("carvera", "x2d")


class Fehler(Exception):
    pass


def ordner():
    p = Path(os.environ.get("VIBEMILL_PLAETZE") or Path.home() / ".vibemill" / "plaetze")
    p.mkdir(parents=True, exist_ok=True)
    return p


def einstellung():
    with open(EINSTELLUNG, "rb") as f:
        return tomllib.load(f)["pc"]


class _Speicher(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + \
               [(n, ctypes.c_ulonglong) for n in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile",
                                                   "ullAvailPageFile", "ullTotalVirtual", "ullAvailVirtual",
                                                   "ullAvailExtendedVirtual")]


def speicher():
    """Commit memory in GB: (free, total). Outside Windows (None, None)."""
    if os.name != "nt":
        return None, None
    s = _Speicher()
    s.dwLength = ctypes.sizeof(s)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s)):
        return None, None
    return s.ullAvailPageFile / 2 ** 30, s.ullTotalPageFile / 2 ** 30


def frei_gb():
    return speicher()[0]


# ---------------------------------------------------------------- Freeing memory
SCHLIESSEN = ("firefox.exe", "bambu-studio.exe", "FreeCAD.exe")
SCHLIESSEN_WARTEN_S = 10.0


def _prozesse():
    """[(name, pid)] aller laufenden Prozesse (tasklist, ohne Fremdpakete)."""
    try:
        out = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=20,
                             creationflags=0x08000000 if os.name == "nt" else 0).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    r = []
    for z in out.splitlines():
        teile = [t.strip('"') for t in z.split('","')]
        if len(teile) >= 2 and teile[1].strip('"').isdigit():
            r.append((teile[0].strip('"'), int(teile[1].strip('"'))))
    return r


def _lauschende_pids():
    try:
        out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True, timeout=20,
                             creationflags=0x08000000 if os.name == "nt" else 0).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    return {int(z.split()[-1]) for z in out.splitlines() if "LISTENING" in z and z.split()[-1].isdigit()}


HAKEN = Path.home() / ".rechenknecht" / "schliessen.json"     # The user's tray checkboxes; only the tray writes them


def haken(pfad=None):
    """The user's checkboxes in the tray (whether Firefox may be killed or not):
    {program (lowercase): allowed}. File missing -> {} (everything allowed). Unreadable -> None (close nothing)."""
    try:
        d = json.loads(Path(pfad or HAKEN).read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    return {str(k).lower(): v is not False for k, v in d.items()}


def _fenster_schliessen(name):
    """Like a click on the ×, in EVERY visible window of the program (WM_CLOSE). A Firefox with two windows stayed open with taskkill without /F; with WM_CLOSE it closed after 2 s and all tabs were back on restart.
    If there is no visible window: taskkill without /F. Never forced. -> number of windows addressed."""
    if os.name != "nt":
        return 0
    from ctypes import wintypes as w
    pids = {p for (n, p) in _prozesse() if n.lower() == name.lower()}
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    rueck = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    u32.EnumWindows.argtypes = [rueck, w.LPARAM]
    u32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
    u32.IsWindowVisible.argtypes = [w.HWND]
    u32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    fenster = []

    @rueck
    def pruefen(hwnd, _):
        p = w.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value in pids and u32.IsWindowVisible(hwnd):
            fenster.append(hwnd)
        return True
    u32.EnumWindows(pruefen, 0)
    for hwnd in fenster:
        u32.PostMessageW(hwnd, 0x0010, 0, 0)                   # WM_CLOSE
    if not fenster:
        subprocess.run(["taskkill", "/IM", name], capture_output=True, timeout=20)
    return len(fenster)


def freiraeumen(bedarf_gb, cfg=None, melden=None, prozesse=None, lauschen=None, schliessen=None,
                warten_s=SCHLIESSEN_WARTEN_S, frei=None, haken_fn=None):
    """Too little commit memory: gently closes the allowed programs until bedarf_gb + reserve is free.
    -> list of closed programs. Windows only. Testable via prozesse/lauschen/schliessen/frei/haken_fn.
    Order of the first seven arguments is fixed: the compute-server collector calls (bedarf_gb, cfg, melden, prozesse,
    lauschen, schliessen, warten_s). The user's tray checkboxes (haken()) take precedence."""
    if os.name != "nt" and prozesse is None:
        return []
    cfg = cfg or einstellung()
    erlaubt = {n.lower() for n in cfg.get("schliessen", SCHLIESSEN)}
    prozesse, lauschen = prozesse or _prozesse, lauschen or _lauschende_pids
    frei = frei or frei_gb
    schliessen = schliessen or _fenster_schliessen
    h = (haken_fn or haken)()
    if h is None:
        if melden:
            melden("Tray-Haken (%s) unlesbar – vorsichtshalber nichts geschlossen" % HAKEN)
        return []
    ziel = float(bedarf_gb) + float(cfg.get("reserve_gb", 2))
    zu = []
    for name in [n for n in cfg.get("schliessen", SCHLIESSEN)]:
        f = frei()
        if f is not None and f >= ziel:
            break
        pids = [p for (n, p) in prozesse() if n.lower() == name.lower()]
        if not pids or name.lower() not in erlaubt:
            continue
        if h.get(name.lower()) is False:
            if melden:
                melden("%s bleibt offen: im Tray abgewählt" % name)
            continue
        if name.lower().startswith("freecad") and set(pids) & lauschen():
            if melden:
                melden("FreeCAD bleibt offen: es lauscht auf einem Port (eine Claude-Sitzung steuert es)")
            continue
        schliessen(name)                                  # without /F: like a click on the ×
        t0 = time.monotonic()
        while time.monotonic() - t0 < warten_s and any(n.lower() == name.lower() for (n, _) in prozesse()):
            time.sleep(0.5)
        if any(n.lower() == name.lower() for (n, _) in prozesse()):
            if melden:
                melden("%s geht nicht zu (wohl eine Speichern-Frage) – bleibt offen" % name)
            continue
        zu.append(name)
        if melden:
            melden("%s geschlossen, um Speicher frei zu machen" % name)
    return zu


# ---------------------------------------------------------------- Einträge
def _schreiben(p, e):
    tmp = p.with_suffix(".tmp%d" % os.getpid())
    tmp.write_text(json.dumps(e, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, p)


@contextmanager
def _sperre(o, frist=15.0):
    """Short mutual lock only for the decision (milliseconds). Stale locks (> 10 s) are removed by
    anyone."""
    p = o / ".sperre"
    ende = time.monotonic() + frist
    while True:
        try:
            fd = os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.close(fd)
            break
        except FileExistsError:
            try:
                if time.time() - p.stat().st_mtime > 10:
                    p.unlink()
            except OSError:
                pass
            if time.monotonic() > ende:
                raise Fehler("Die Platz-Sperre %s hängt" % p)
            time.sleep(0.03)
    try:
        yield
    finally:
        try:
            p.unlink()
        except OSError:
            pass


def eintraege(o=None, cfg=None, jetzt=None):
    """All live entries; expired ones (without heartbeat) are deleted in the process."""
    o, cfg, jetzt = o or ordner(), cfg or einstellung(), jetzt or time.time()
    out = []
    for f in o.glob("*.json"):
        try:
            e = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if jetzt - e.get("herz", 0) > cfg["leihe_s"]:
            try:
                f.unlink()
            except OSError:
                pass
            continue
        out.append(e)
    return sorted(out, key=lambda e: (e["rang"], e["ankunft"]))


def _teilt(a, b):
    return (a["gb"] > 0 and b["gb"] > 0) or (a["kerne"] > 0 and b["kerne"] > 0) or bool(set(a["geraete"]) &
                                                                                     set(b["geraete"]))


def _passt(e, alle, cfg, frei):
    """(fits, reason). A request above the budget gets its slot when nobody else borrows memory."""
    aktiv = [a for a in alle if a["zustand"] == "leiht" and a["id"] != e["id"]]
    besetzt = set(g for a in aktiv for g in a["geraete"]) & set(e["geraete"])
    if besetzt:
        return False, "Gerät belegt: " + ", ".join(sorted(besetzt))
    if e["gb"] > 0:
        gb = sum(a["gb"] for a in aktiv)
        if gb and gb + e["gb"] > cfg["budget_gb"]:
            return False, "Speicher-Budget: %.1f von %.1f GB verliehen" % (gb, cfg["budget_gb"])
        f = frei()
        if f is not None and f - e["gb"] < cfg["reserve_gb"]:
            return False, "nur %.1f GB Zusagespeicher frei (Reserve %.1f GB)" % (f, cfg["reserve_gb"])
    if e["kerne"] > 0:
        k = sum(a["kerne"] for a in aktiv)
        if k and k + e["kerne"] > cfg["kerne"]:
            return False, "Kerne: %d von %d verliehen" % (k, cfg["kerne"])
    return True, ""


def versuchen(eid, o=None, cfg=None, frei=None):
    """One grant attempt for the own waiting entry. Returns (granted, reason)."""
    o, cfg, frei = o or ordner(), cfg or einstellung(), frei or frei_gb
    with _sperre(o):
        alle = eintraege(o, cfg)
        ich = next((e for e in alle if e["id"] == eid), None)
        if ich is None:
            raise Fehler("Eintrag %s ist verfallen (kein Herzschlag)" % eid)
        if ich["zustand"] == "leiht":
            return True, ""
        vor = [v for v in alle if v["zustand"] == "wartet" and v["id"] != eid and
               (v["rang"], v["ankunft"]) < (ich["rang"], ich["ankunft"]) and _teilt(v, ich)]
        if vor:
            return False, "hinter %d Wartenden (zuerst: %s, Rang %d)" % (len(vor), vor[0]["zweck"], vor[0]["rang"])
        ok, grund = _passt(ich, alle, cfg, frei)
        if ok:
            ich.update(zustand="leiht", herz=time.time(), bekommen=time.time())
            _schreiben(o / (eid + ".json"), ich)
        return ok, grund


def anmelden(gb=0.0, kerne=0, geraete=(), rang=3, zweck="", wer="", o=None):
    """Creates a waiting entry and returns its ID."""
    if rang not in RAENGE:
        raise Fehler("Rang %s gibt es nicht: %s" % (rang, RAENGE))
    unbekannt = set(geraete) - set(GERAETE)
    if unbekannt:
        raise Fehler("Unbekanntes Gerät: %s (bekannt: %s)" % (", ".join(unbekannt), ", ".join(GERAETE)))
    o = o or ordner()
    jetzt = time.time()
    e = {"id": uuid.uuid4().hex[:12], "zustand": "wartet", "rang": int(rang), "gb": float(gb), "kerne": int(kerne),
         "geraete": sorted(set(geraete)), "zweck": zweck or "?", "wer": wer or "pid %d" % os.getpid(),
         "pid": os.getpid(), "ankunft": jetzt, "herz": jetzt,
         "seit": dt.datetime.now().astimezone().isoformat(timespec="seconds")}
    _schreiben(o / (e["id"] + ".json"), e)
    return e["id"]


def _herz(eid, o):
    p = o / (eid + ".json")
    try:
        e = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    e["herz"] = time.time()
    _schreiben(p, e)
    return True


def abmelden(eid, o=None):
    try:
        ((o or ordner()) / (eid + ".json")).unlink()
    except OSError:
        pass


@contextmanager
def leihe(gb=0.0, kerne=0, geraete=(), rang=3, zweck="", wer="", warten_min=60.0, melden=None, o=None, cfg=None,
          frei=None, takt_s=2.0):
    """Waits for the slot (everything at once), keeps it with a heartbeat and releases it at the end.
    Returns a dict with id, warte_s."""
    o, cfg = o or ordner(), cfg or einstellung()
    eid = anmelden(gb, kerne, geraete, rang, zweck, wer, o)
    t0, letzte_meldung, letzter_grund = time.monotonic(), 0.0, ""
    halt, faden = threading.Event(), None
    geraeumt = False
    try:
        while True:
            ok, grund = versuchen(eid, o, cfg, frei)
            if ok:
                break
            if not geraeumt and "Zusagespeicher frei" in grund and cfg.get("schliessen"):
                geraeumt = True                          # einmal je Leihe: Firefox, Bambu Studio, FreeCAD sanft zu
                if freiraeumen(gb, cfg, melden):
                    continue
            jetzt = time.monotonic()
            if jetzt - t0 > warten_min * 60:
                raise Fehler("Kein Platz nach %.0f min: %s" % (warten_min, grund))
            if melden and (grund != letzter_grund or jetzt - letzte_meldung > 60):
                melden("wartet auf Platz (%s): %s" % (zweck, grund))
                letzte_meldung, letzter_grund = jetzt, grund
            _herz(eid, o)
            time.sleep(takt_s)

        def schlagen():
            while not halt.wait(cfg["herzschlag_s"]):
                _herz(eid, o)
        faden = threading.Thread(target=schlagen, daemon=True)
        faden.start()
        yield {"id": eid, "warte_s": round(time.monotonic() - t0, 1)}
    finally:
        halt.set()
        if faden:
            faden.join(5)                              # otherwise a last heartbeat rewrites the file
        abmelden(eid, o)


# ---------------------------------------------------------------- Messen (Windows-Jobobjekt)
class _Basis(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                ("LimitFlags", ctypes.c_ulong), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", ctypes.c_ulong),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", ctypes.c_ulong), ("SchedulingClass", ctypes.c_ulong)]


class _Erweitert(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", _Basis), ("IoInfo", ctypes.c_ulonglong * 6),
                ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]


class _Messung:
    """Peak commit memory of a process including children. Without Windows or on errors: None (never an abort)."""

    def __init__(self, proc):
        self.h = None
        if os.name != "nt":
            return
        try:
            k = ctypes.windll.kernel32
            k.CreateJobObjectW.restype = ctypes.c_void_p
            k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            k.QueryInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong,
                                                    ctypes.c_void_p]
            k.CloseHandle.argtypes = [ctypes.c_void_p]
            h = k.CreateJobObjectW(None, None)
            if h and k.AssignProcessToJobObject(h, int(proc._handle)):
                self.h = h
            elif h:
                k.CloseHandle(h)
        except (AttributeError, OSError):
            self.h = None

    def spitze_gb(self):
        if not self.h:
            return None
        k = ctypes.windll.kernel32
        i = _Erweitert()
        ok = k.QueryInformationJobObject(self.h, 9, ctypes.byref(i), ctypes.sizeof(i), None)
        k.CloseHandle(self.h)
        self.h = None
        return round(i.PeakJobMemoryUsed / 2 ** 30, 3) if ok else None


def _verlauf(o, e):
    with open(o / "verlauf.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")


def lauf(befehl, gb=0.0, kerne=0, geraete=(), rang=3, zweck="", wer="", warten_min=60.0, melden=print, cwd=None):
    """Borrows a slot, runs the command (input/output as if direct), releases the slot. Returns the command's exit code.
    Ranks 3 and 4 run at lower Windows priority so that the user and the sessions stay responsive."""
    befehl = list(befehl)
    if not befehl:
        raise Fehler("Kein Befehl nach --")
    if befehl[0].endswith(".sh"):
        befehl.insert(0, "bash")
    # Windows looks for a program without a path in System32 first: "bash" would be the WSL bash there, not Git Bash.
    # So resolve via PATH, as the session's shell does.
    if os.sep not in befehl[0] and "/" not in befehl[0]:
        befehl[0] = shutil.which(befehl[0]) or befehl[0]
    o = ordner()
    flags = 0x4000 if os.name == "nt" and rang >= 3 else 0         # BELOW_NORMAL_PRIORITY_CLASS
    with leihe(gb, kerne, geraete, rang, zweck, wer, warten_min, melden, o) as l:
        t0 = time.monotonic()
        p = subprocess.Popen(befehl, cwd=cwd, creationflags=flags)
        m = _Messung(p)
        code = p.wait()
        spitze = m.spitze_gb()
        dauer = round(time.monotonic() - t0, 1)
    _verlauf(o, {"zeit": dt.datetime.now().astimezone().isoformat(timespec="seconds"), "zweck": zweck, "rang": rang,
                 "gb": gb, "kerne": kerne, "geraete": sorted(set(geraete)), "wer": wer, "warte_s": l["warte_s"],
                 "dauer_s": dauer, "spitze_gb": spitze, "exit": code, "befehl": " ".join(befehl)[:300]})
    if melden:
        melden("Platz frei (%s): %.0f s, Spitze %s GB Zusagespeicher (geliehen %.1f), Exit %d"
               % (zweck, dauer, spitze if spitze is not None else "?", gb, code))
    return code


# ---------------------------------------------------------------- Anzeigen
def gesund(o=None, cfg=None):
    """The same question in the same form as the compute server (GET :8095/gesund), so a caller can ask the machines
    in turn (PC first, if full the next machine)."""
    o, cfg = o or ordner(), cfg or einstellung()
    alle = eintraege(o, cfg)
    leiht = [e for e in alle if e["zustand"] == "leiht"]
    frei, gesamt = speicher()
    try:
        gpu = bool(shutil.which("nvidia-smi"))
    except Exception:  # noqa: BLE001
        gpu = False
    gb = sum(e["gb"] for e in leiht)
    return {"status": "ok", "rechner": "pc", "jobs_laufen": len(leiht), "jobs_warten": len(alle) - len(leiht),
            "gpu": gpu, "gpu_frei": (1 if gpu else 0), "frei_gb": None if frei is None else round(frei, 2),
            "budget_frei_gb": round(cfg["budget_gb"] - gb, 2), "reserve_gb": cfg["reserve_gb"],
            "kerne_frei": cfg["kerne"] - sum(e["kerne"] for e in leiht),
            "schliessen_erlaubt": list(cfg.get("schliessen", []))}


def zeigen(o=None, cfg=None):
    o, cfg = o or ordner(), cfg or einstellung()
    frei, gesamt = speicher()
    alle = eintraege(o, cfg)
    return {"frei_gb": round(frei, 1) if frei is not None else None,
            "commit_gesamt_gb": round(gesamt, 1) if gesamt is not None else None,
            "einstellung": cfg, "leihen": [e for e in alle if e["zustand"] == "leiht"],
            "wartende": [e for e in alle if e["zustand"] == "wartet"]}


def verlauf(zweck="", o=None, n=20):
    """Latest runs (newest last), optionally only those whose purpose contains the text."""
    try:
        zeilen = ((o or ordner()) / "verlauf.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for z in zeilen:
        try:
            e = json.loads(z)
        except ValueError:
            continue
        if zweck.lower() in (e.get("zweck") or "").lower():
            out.append(e)
    return out[-n:]


def bericht(z):
    s = ["Zusagespeicher frei: %s GB von %s · Budget %s GB, Reserve %s GB, %s Kerne"
         % (z["frei_gb"], z["commit_gesamt_gb"], z["einstellung"]["budget_gb"], z["einstellung"]["reserve_gb"],
            z["einstellung"]["kerne"])]
    for titel, liste in (("Leihen", z["leihen"]), ("Wartende", z["wartende"])):
        s.append("%s: %d" % (titel, len(liste)))
        s += ["  Rang %d  %4.1f GB  %2d Kerne  %-14s %s  (%s, seit %s)"
              % (e["rang"], e["gb"], e["kerne"], ",".join(e["geraete"]) or "-", e["zweck"], e["wer"], e["seit"][11:16])
              for e in liste]
    return "\n".join(s)


if __name__ == "__main__":
    print(bericht(zeigen()))
    sys.exit(0)

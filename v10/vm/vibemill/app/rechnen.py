# -*- coding: utf-8 -*-
"""CAM projects of the app: upload model → analyze position → calculate → hand over as job folder → vibemill ready.

Calculation NEVER happens in the server process. Each step is its own Python run:
1. Compute server (`rk lauf`, environment cnc-py312, or freecad-1.1.3 for STEP), rank 2, label quelle=vibemill-app.
2. If the compute server fails (exit code 75/76/77), on the PC: `vibemill platz lauf` (lease by rank) with
   `uv run --python 3.12` and exactly the package versions of cnc-py312, so the bytes stay identical (P02/V9).
   This exists only when the app runs on the owner's PC. In the container (Linux) only the compute server calculates; if it
   fails, the app reports that instead of calculating in the server.
Projects live under ~/.vibemill/app/cam/<id>/ (eingabe/, analyse/, aus/, protokoll.txt, projekt.json).
"""
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path

from .. import bereit as bereit_mod
from .. import fraeser, pfade

BASIS = Path(os.environ.get("VIBEMILL_APP_DATEN", str(Path.home() / ".vibemill" / "app"))) / "cam"
RK = Path(os.environ.get("VIBEMILL_RK", str(Path.home() / "rk" / "rk.py")))     # standard library only
RK_ABBRUCH = (75, 76, 77, 126, 127)      # 75/76/77 per rk; 126/127 = client cannot start -> PC
# Falling back to the PC only on Windows with the vibemill .venv (VIBEMILL_PC_AUSWEICHEN=0 disables it)
PC_AUSWEICHEN = (os.name == "nt" and os.environ.get("VIBEMILL_PC_AUSWEICHEN", "1") != "0"
                 and (pfade.WURZEL / ".venv" / "Scripts" / "python.exe").exists())
PAKETE = ["numpy==2.2.6", "scipy==1.15.3", "shapely==2.0.6", "matplotlib==3.10.3", "pillow==11.2.1"]   # = cnc-py312
ENDUNGEN = (".stl", ".3mf", ".obj", ".step", ".stp")
LAEUFER = "import os, sys\nsys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))\n" \
          "from vibemill.cam.job import main\nmain()\n"
MATERIAL = {
    "holz": {"name": "Holz (Hartholz-Werte)", "quelle": "Fräserkatalog schnitt.holz (Makera Hartholz, W02)"},
    "tropenholz": {"name": "Tropenholz (Massaranduba)", "f": 800, "fz": 200, "ap": 0.5,
                   "quelle": "Siegel 07.11. in Massaranduba, Spiral-O 3,175 F800 ap 0,5 Eintauchen 200: gut, "
                             "5 Sterne (E20261107-07, E20261108-02)"},
}
_lock = threading.Lock()
_laeufe = {}


def _jetzt():
    return dt.datetime.now().strftime("%H:%M:%S")


def ordner(pid):
    if not re.fullmatch(r"[a-f0-9]{10}", pid or ""):
        raise KeyError(pid)
    p = BASIS / pid
    if not (p / "projekt.json").exists():
        raise KeyError(pid)
    return p


def _neustart_pruefen(pid, p, d):
    """If a project is in state "analyse"/"rechnet" but no calculation is running in this process, a restart aborted it
    (otherwise it would hang silently forever). → "fehler" with a log line."""
    if d.get("zustand") in ("analyse", "rechnet") and not _laeufe.get(pid, {}).get("laeuft"):
        d["zustand"] = "fehler"
        _log(p, "FEHLER: abgebrochen durch Neustart von vibemill – bitte noch einmal starten")
        _speichern(p, d)
    return d


def lesen(pid):
    p = ordner(pid)
    d = _neustart_pruefen(pid, p, json.loads((p / "projekt.json").read_text(encoding="utf-8")))
    for teil, datei in (("analyse", "analyse/analyse.json"), ("ergebnis", "aus/ergebnis.json"),
                        ("auftrag", "auftrag.json")):
        q = p / datei
        d[teil] = json.loads(q.read_text(encoding="utf-8")) if q.exists() else None
    try:
        d["protokoll"] = (p / "protokoll.txt").read_text(encoding="utf-8").splitlines()[-40:]
    except OSError:
        d["protokoll"] = []
    d["laeuft"] = _laeufe.get(pid, {}).get("laeuft", False)
    return d


def _speichern(p, d):
    """Atomic: starten() reads right away while the run thread writes; write_text left the file briefly empty
    → JSONDecodeError, 500/400 on 3 of 5 calls. First a temp file, then os.replace."""
    tmp = p / ("projekt.json.%d.tmp" % threading.get_ident())
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    for _ in range(50):                  # Windows (PC-Ausweichen): replace scheitert, solange ein Leser offen hat
        try:
            os.replace(tmp, p / "projekt.json")
            return
        except PermissionError:
            time.sleep(0.02)
    tmp.unlink(missing_ok=True)
    raise PermissionError("projekt.json ließ sich nicht ersetzen")


def _log(p, text):
    with open(p / "protokoll.txt", "a", encoding="utf-8") as f:
        f.write("%s %s\n" % (_jetzt(), text))


def liste():
    if not BASIS.exists():
        return []
    out = []
    for q in sorted(BASIS.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True)[:30]:
        try:
            d = _neustart_pruefen(q.name, q, json.loads((q / "projekt.json").read_text(encoding="utf-8")))
            out.append({k: d.get(k) for k in ("id", "name", "datei", "angelegt", "zustand", "mappe", "art")})
        except (OSError, ValueError):
            continue
    return out


def anlegen(dateiname, inhalt):
    ext = Path(dateiname).suffix.lower()
    if ext not in ENDUNGEN:
        raise ValueError("Nur %s" % ", ".join(ENDUNGEN))
    if len(inhalt) > 200 * 1024 * 1024:
        raise ValueError("Datei größer als 200 MB")
    pid = uuid.uuid4().hex[:10]
    p = BASIS / pid
    (p / "eingabe").mkdir(parents=True)
    stamm = re.sub(r"[^A-Za-z0-9_-]+", "_", Path(dateiname).stem).strip("_")[:40] or "Teil"
    ziel = "modell.step" if ext in (".step", ".stp") else "modell" + ext
    (p / "eingabe" / ziel).write_bytes(inhalt)
    d = {"id": pid, "name": stamm, "datei": dateiname, "eingabe": ziel, "angelegt": dt.datetime.now().isoformat(
        timespec="seconds"), "zustand": "neu", "mappe": "", "ort": ""}
    _speichern(p, d)
    _log(p, "Modell %s (%d KB)" % (dateiname, len(inhalt) // 1024))
    return d


# ------------------------------------------------------------------------------------------ Läufe
def _arbeitsordner(p, art):
    """Copy of the vibemill source code (.py only) + runner + input, as the compute server receives it."""
    w = p / ("lauf_" + art)
    if w.exists():
        shutil.rmtree(w)
    (w / "vibemill").mkdir(parents=True)
    quelle = pfade.WURZEL / "vibemill"
    for unter in ("", "cam", "app"):
        z = w / "vibemill" / unter
        z.mkdir(exist_ok=True)
        for f in sorted((quelle / unter).glob("*.py")):
            shutil.copy2(f, z / f.name)
    (w / "lauf_cam.py").write_text(LAEUFER, encoding="utf-8", newline="\n")
    shutil.copytree(p / "eingabe", w / "eingabe")
    return w


RK_VERTRAG = 1                  # LIESMICH.md "Der Vertrag für Programme": higher = field changed -> abort
RK_ENDE = {"fertig": None, "fehlgeschlagen": None, "abgebrochen": 75, "ram_limit": 76, "zeitlimit": 77}
RK_TOKEN_DATEI = Path(os.environ.get("VIBEMILL_RK_TOKEN_DATEI", str(Path.home() / ".vibemill" / "rk_token")))


def _rk_env():
    """The app's own token (line vibemill-app in tokens.conf), if the owner placed it in ~/.vibemill/rk_token.
    Otherwise rk.py uses the PC's existing token. The token never appears in the command line or log."""
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    if not env.get("RK_TOKEN"):
        try:
            t = RK_TOKEN_DATEI.read_text(encoding="utf-8").strip()
        except OSError:
            t = ""
        if t:
            env["RK_TOKEN"] = t
    return env


def _rk_json(args, cwd, timeout=300):
    """Call rk.py with --json; returns (exit code, last JSON object of the output, text)."""
    import sys
    r = subprocess.run([sys.executable, str(RK)] + args, cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=_rk_env())
    j = None
    roh = r.stdout.strip()
    try:
        j = json.loads(roh) if roh else None
    except ValueError:
        for m in reversed(list(re.finditer(r"(?m)^\{", roh))):
            try:
                j = json.loads(roh[m.start():])
                break
            except ValueError:
                continue
    if isinstance(j, dict) and int(j.get("rk_vertrag", RK_VERTRAG)) > RK_VERTRAG:
        raise RuntimeError("rk spricht Vertrag %s, die App kennt %d – erst die App anpassen"
                           % (j.get("rk_vertrag"), RK_VERTRAG))
    return r.returncode, (j if isinstance(j, dict) else {}), (r.stdout[-2000:] + r.stderr[-2000:])


def _rk(w, umgebung, befehl, etiketten, ergebnis, ram=8, zeit=90, rang=2, melden=None, dateien=None, nas=(),
        stopp=None):
    """Submit (--nicht-warten), query state, fetch result. Returns (code, job, text):
    code = exit code of the job, or 75/76/77 as in rk (unreachable/RAM/time). If the result has no job ID, the
    compute server did not accept the job at all (then code is rk's, not the script's).
    dateien: what goes along from w (default: CAM run); nas: shares read-only under /nas (Projects, CNC).
    stopp: function, True = abort (nachrechnen: the real calculation wins over the preliminary one) → 75."""
    cmd = ["lauf", "--nicht-warten", "--json", "--umgebung", umgebung]
    for d in dateien if dateien is not None else ("vibemill", "eingabe", "lauf_cam.py"):
        cmd += ["--dateien", d]
    for n in nas:
        cmd += ["--nas", n]
    cmd += ["--rang", str(rang), "--ram", str(ram), "--zeit", str(zeit), "--ergebnis", ergebnis]
    for k, v in etiketten.items():
        cmd += ["--etikett", "%s=%s" % (k, v)]
    code, job, text = _rk_json(cmd + ["--"] + befehl, w)
    if code != 0 or not job.get("id"):
        return (code or 75), job, text
    jid, zuletzt = job["id"], None
    frist = time.time() + (zeit + 30) * 60
    while job.get("zustand") not in RK_ENDE:
        if time.time() > frist:
            _rk_json(["abbrechen", jid], w, timeout=60)
            return 77, job, "Zeit überschritten, abgebrochen"
        if stopp is not None and stopp():
            _rk_json(["abbrechen", jid], w, timeout=60)
            return 75, job, "abgebrochen"
        time.sleep(3)
        c, j, text = _rk_json(["zustand", jid, "--json"], w, timeout=60)
        if j.get("zustand"):
            job = j
        elif c in RK_ABBRUCH:
            continue                                     # briefly unreachable: keep asking until the deadline
        stand = job.get("zustand")
        if melden and stand != zuletzt:
            melden("Rechenknecht: %s%s" % (stand, " (Platz %s)" % job["warteposition"]
                                           if stand == "wartet" and job.get("warteposition") else ""))
            zuletzt = stand
    if RK_ENDE[job["zustand"]] is not None:
        return RK_ENDE[job["zustand"]], job, job.get("meldung", "")
    c, h, text = _rk_json(["holen", jid, "--nach", str(w), "--json"], w, timeout=600)
    if c != 0:
        return (c if c in RK_ABBRUCH else 75), job, "holen: %s" % (h.get("fehler") or text)
    return int(job.get("exitcode") or 0), job, (job.get("stdout", "")[-2000:] + job.get("stderr", "")[-2000:])


def _pc(w, befehl, zweck, gb=4):
    """On the PC under a lease (vibemill platz lauf), with the package versions of cnc-py312."""
    uv = shutil.which("uv") or "uv"
    innen = [uv, "run", "--no-project", "--python", "3.12"]
    for p in PAKETE:
        innen += ["--with", p]
    innen += befehl
    cmd = [str(pfade.WURZEL / ".venv" / "Scripts" / "python.exe"), "-m", "vibemill.cli", "platz", "lauf", "--gb",
           str(gb), "--rang", "2", "--zweck", zweck, "--wer", "vibemill-app", "--warten", "30", "--"] + innen
    env = dict(os.environ, PYTHONIOENCODING="utf-8")
    r = subprocess.run(cmd, cwd=w, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=4 * 3600, stdin=subprocess.DEVNULL, env=env)
    return r.returncode, (r.stdout[-3000:] + r.stderr[-2000:])


def _step(p, d, w):
    """STEP → STL: first the compute server (freecad-1.1.3), otherwise local freecadcmd."""
    _log(p, "STEP → Netz (FreeCAD 1.1.3) …")
    code, info, text = _rk(w, "freecad-1.1.3", ["freecadcmd", "vibemill/cam/step_netz.py"],
                           {"quelle": "vibemill-app", "projekt": d["name"], "zweck": "step-netz"}, "eingabe", ram=4, zeit=20,
                           melden=lambda t: _log(p, t))
    stl = w / "eingabe" / "modell.stl"
    if code in RK_ABBRUCH or not stl.exists():
        grund = info.get("meldung") or "Code %s" % code
        if not PC_AUSWEICHEN:
            raise RuntimeError("Rechenknecht: %s – STEP lässt sich gerade nicht umwandeln (kein Ausweichplatz)" % grund)
        _log(p, "Rechenknecht: %s – rechne STEP auf dem PC" % grund)
        erg = pfade.freecad_skript(str(pfade.WURZEL / "vibemill" / "cam" / "step_netz.py"),
                                   {"step": str(w / "eingabe" / "modell.step"), "stl": str(stl)})
        if not erg.get("ok"):
            raise RuntimeError(erg.get("fehler") or "STEP nicht lesbar")
    shutil.copy2(stl, p / "eingabe" / "modell.stl")
    return "modell.stl"


def _lauf(pid, art, auftrag=None):
    p = ordner(pid)
    d = json.loads((p / "projekt.json").read_text(encoding="utf-8"))
    st = _laeufe.setdefault(pid, {})
    st["laeuft"] = True
    try:
        d["zustand"] = "analyse" if art == "analyse" else "rechnet"
        _speichern(p, d)
        w = _arbeitsordner(p, art)
        netz = d["eingabe"]
        if netz.endswith(".step"):
            if not (p / "eingabe" / "modell.stl").exists():
                netz = _step(p, d, w)
                w = _arbeitsordner(p, art)
            else:
                netz = "modell.stl"
            d["netz"] = netz
        if art == "rechnen":
            auftrag = dict(auftrag or {})
            auftrag["netz"] = netz
            (w / "eingabe" / "auftrag.json").write_text(json.dumps(auftrag, ensure_ascii=False, indent=1),
                                                       encoding="utf-8")
            (p / "auftrag.json").write_text(json.dumps(auftrag, ensure_ascii=False, indent=1), encoding="utf-8")
            befehl = ["python", "-I", "lauf_cam.py", "platine" if d.get("art") == "platine" else "rechnen",
                      "eingabe/auftrag.json", "aus"]
        else:
            befehl = ["python", "-I", "lauf_cam.py", "analyse", "eingabe/" + netz, "aus"]
        t0 = time.time()
        _log(p, "%s auf dem Rechenknecht …" % ("Lage-Analyse" if art == "analyse" else "CAM + Prüfer"))
        code, info, text = _rk(w, "cnc-py312", befehl, {"quelle": "vibemill-app", "projekt": d["name"],
                                                      "zweck": "cam-" + art}, "aus", melden=lambda t: _log(p, t))
        ort = "Rechenknecht"
        if (code in RK_ABBRUCH or (code != 0 and not info.get("id"))) and PC_AUSWEICHEN:
            _log(p, "Rechenknecht: %s – rechne auf dem PC" % (text.strip().splitlines()[-1:] or ["?"])[0][:200])
            code, text = _pc(w, befehl, "vibemill-app %s %s" % (art, d["name"]))
            ort = "PC"
        elif code in RK_ABBRUCH:
            text = "Rechenknecht nicht verfügbar (Code %s), kein Ausweichplatz: später noch einmal „Rechnen“. %s" % (
                code, text)
        ziel = p / ("analyse" if art == "analyse" else "aus")
        if ziel.exists():
            shutil.rmtree(ziel)
        if (w / "aus").exists():
            shutil.copytree(w / "aus", ziel)
        d = json.loads((p / "projekt.json").read_text(encoding="utf-8"))
        d["ort"] = ort
        if code == 0 and ziel.exists():
            d["zustand"] = "analysiert" if art == "analyse" else "gerechnet"
            _log(p, "fertig auf %s in %.0f s" % (ort, time.time() - t0))
        else:
            d["zustand"] = "fehler"
            _log(p, "FEHLER (Code %s): %s" % (code, text.strip()[-600:]))
        if info.get("id"):
            d.setdefault("rk_jobs", []).append(info["id"])
        _speichern(p, d)
        shutil.rmtree(w, ignore_errors=True)
    except Exception as ex:  # noqa: BLE001
        d = json.loads((p / "projekt.json").read_text(encoding="utf-8"))
        d["zustand"] = "fehler"
        _speichern(p, d)
        _log(p, "FEHLER: %s" % ex)
    finally:
        st["laeuft"] = False


def starten(pid, art, auftrag=None):
    ordner(pid)
    with _lock:
        if _laeufe.get(pid, {}).get("laeuft"):
            raise RuntimeError("Für dieses Projekt läuft schon eine Rechnung")
        if sum(1 for v in _laeufe.values() if v.get("laeuft")) >= 2:
            raise RuntimeError("Es laufen schon 2 Rechnungen; bitte kurz warten")
        _laeufe[pid] = {"laeuft": True}
    threading.Thread(target=_lauf, args=(pid, art, auftrag), daemon=True).start()
    return lesen(pid)


# ------------------------------------------------------------------------------------------ Cutters for the form
def werkzeuge():
    """Flat end mills from stock with cutting values for wood (W09); only these are offered by the form."""
    out = []
    for f in fraeser.verfuegbar():
        s = (f.get("schnitt") or {}).get("holz")
        if f["typ"] != "flach" or not s:
            continue
        out.append({"id": f["id"], "name": f["name"], "typ": f["typ"], "d": f["d"], "l": f["l"],
                    "n": s["n"], "f": s["f"], "fz": s["fz"], "ap": s["ap"], "dose": f.get("dose", ""),
                    "etikett": f.get("etikett", ""), "erkennung": f.get("erkennung", ""),
                    "anzahl": f["bestand"]["anzahl"], "zustand": f["bestand"].get("zustand", "")})
    out.sort(key=lambda w: (-w["d"], -w["l"], w["id"]))
    return out


def werkzeug_fuer(fid, profil):
    w = next((x for x in werkzeuge() if x["id"] == fid), None)
    if w is None:
        raise ValueError("Fräser %s ist nicht im Bestand oder hat keine Holz-Schnittwerte" % fid)
    m = MATERIAL.get(profil, MATERIAL["holz"])
    w = dict(w)
    for k in ("f", "fz"):
        if k in m:
            w[k] = min(w[k], m[k] if w["d"] >= 3 else m[k] * 0.8)
    if "ap" in m:
        w["ap"] = min(w["ap"], m["ap"] if w["d"] >= 3 else m["ap"] / 2)
    w["schnitt_quelle"] = m["quelle"]
    return w


# ------------------------------------------------------------------------------------------ PCBs
# vibemill should be able to mill PCBs (Gerber + drill file → isolation, drilling, outline).
# Cutting values: Makera wiki "Speeds & Feeds", PCB column (vibemill/cam/platine.py).
PLATINE_QUELLE = "Makera-Wiki Speeds & Feeds, Spalte PCB (gelesen 18.12.2026)"
PLATINE_WZ = {
    "isolieren": ("gravur_30_02_metall", {"n": 12000, "f": 500, "fz": 200, "ap": 0.1}),
    "bohren": ("maiskolben_08", {"n": 12000, "f": 500, "fz": 300, "ap": 0.3}),
    "umriss": ("maiskolben_20", {"n": 12000, "f": 500, "fz": 300, "ap": 0.3}),
}
PLATINE_DATEIEN = ("fraesen.json", "gerber/*.g*", "bohren/*.drl")


def platine_werkzeuge(nur_bestand=True):
    """Cutters for PCB milling from catalog + stock, with the Makera PCB values."""
    kat = fraeser.katalog()
    da = {t["id"] for t in fraeser.verfuegbar()}
    out = {}
    for rolle, (fid, s) in PLATINE_WZ.items():
        f = kat.get(fid)
        if f is None:
            raise ValueError("%s (%s) steht nicht im Fräserkatalog" % (fid, rolle))
        if nur_bestand and fid not in da:
            raise ValueError("%s (%s) ist nicht im Bestand" % (f["name"], rolle))
        w = {k: f.get(k) for k in ("id", "name", "typ", "d", "l", "winkel", "spitze", "dose", "etikett", "erkennung")
             if f.get(k) is not None}
        w.update(s)
        w["schnitt_quelle"] = PLATINE_QUELLE
        out[rolle] = w
    return out


def platine_ordner(ordner):
    """NAS-Pfad des Platinen-Pakets (Projects/<Projekt>/…, UNC oder /mnt/documents/…) → Path unter pfade.PROJECTS."""
    s = str(ordner or "").replace("\\", "/").strip().rstrip("/")
    m = re.search(r"(?:^|/)Projects/(.+)$", s)
    if not m:
        raise ValueError("ordner muss unter Projects/ liegen (z. B. Projects/<Projekt>/vibefab/platinen/<brett>-v1)")
    teile = [t for t in m.group(1).split("/") if t]
    if any(t in (".", "..") for t in teile):
        raise ValueError("ordner: kein . oder ..")
    p = pfade.PROJECTS.joinpath(*teile)
    if not (p / "fraesen.json").is_file():
        raise ValueError("%s: fraesen.json fehlt (Platinen-Paket von vibeFab?)" % pfade.anzeige(p))
    return p


def platine_anlegen(ordner, platte_mm=None, traeger_mm=None, name=None):
    """Paket nach eingabe/platine kopieren (nur fraesen.json, Gerber, Bohrdatei), Projekt anlegen, rechnen starten."""
    quelle = platine_ordner(ordner)
    fj = json.loads((quelle / "fraesen.json").read_text(encoding="utf-8"))
    projekt = re.sub(r"[^A-Za-z0-9_-]+", "_", str(fj.get("projekt") or "")).strip("_")
    brett = re.sub(r"[^A-Za-z0-9_-]+", "_", str(fj.get("platine") or quelle.name)).strip("_") or "platine"
    if platte_mm is not None:
        platte_mm = [float(platte_mm[0]), float(platte_mm[1])]
    wz = platine_werkzeuge()
    pid = uuid.uuid4().hex[:10]
    p = BASIS / pid
    ziel = p / "eingabe" / "platine"
    ziel.mkdir(parents=True)
    n = 0
    for muster in PLATINE_DATEIEN:
        for f in sorted(quelle.glob(muster)):
            (ziel / f.parent.relative_to(quelle)).mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, ziel / f.relative_to(quelle))
            n += 1
    mname = (name or ("%s_%s" % (projekt, brett) if projekt else brett))[:60]
    d = {"id": pid, "name": brett, "art": "platine", "datei": pfade.anzeige(quelle), "eingabe": "platine",
         "projekt": projekt, "mappe_name": mname,
         "angelegt": dt.datetime.now().isoformat(timespec="seconds"), "zustand": "neu", "mappe": "", "ort": ""}
    _speichern(p, d)
    _log(p, "Platine %s (%d Dateien aus %s)" % (brett, n, pfade.anzeige(quelle)))
    # Skill /fraesjob: "# <project> – <workpiece> · <addition>"
    titel = "%s – Platine%s · FR4 einseitig" % (projekt.replace("_", " ") or "vibemill",
                                                "" if brett.lower() == "platine" else " " + brett)
    auftrag = {"name": mname, "titel": titel,
               "projekt": projekt, "eingabe": "platine", "platte_mm": platte_mm, "traeger_mm": traeger_mm,
               "werkzeuge": wz}
    return starten(pid, "rechnen", auftrag)


# ------------------------------------------------------------------------------------------ Abgabe
class Pruefungsfehler(ValueError):
    """422: the vibemill checker or bereit rejects a finished job folder; saetze = their sentences."""

    def __init__(self, text, saetze):
        super().__init__(text)
        self.saetze = list(saetze)


_FERTIG_NAME = re.compile(r"^[A-Za-z0-9ÄÖÜäöüß_.-]+-v[0-9]+$")


def fertig_ordner(ordner):
    """Path of a finished job folder: exactly Projects/<project>/fraesen/<part>-v<N>, no . or .., no link pointing
    outside (resolved under Projects), with .nc, pruefung.json, EINRICHTEN.md and mappe.json, not
    VERALTET. → Path"""
    s = str(ordner or "").replace("\\", "/").strip().rstrip("/")
    m = re.search(r"(?:^|/)Projects/(.+)$", s)
    teile = [t for t in m.group(1).split("/") if t] if m else []
    if (len(teile) != 3 or teile[1] != "fraesen" or not _FERTIG_NAME.match(teile[2])
            or any(t in (".", "..") or t.startswith(".") for t in teile)):
        raise ValueError("ordner muss genau Projects/<Projekt>/fraesen/<teil>-v<N> sein: %s" % (ordner or "–"))
    p = pfade.PROJECTS.joinpath(*teile)
    try:
        p.resolve().relative_to(Path(pfade.PROJECTS).resolve())
    except (ValueError, OSError):
        raise ValueError("ordner zeigt aus Projects hinaus: %s" % ordner)
    if not p.is_dir():
        raise KeyError("Den Ordner %s gibt es nicht" % pfade.anzeige(p))
    if (p / "VERALTET.md").exists():
        raise ValueError("%s ist VERALTET – die neue Fassung übergeben" % pfade.anzeige(p))
    fehlt = [n for n in ("pruefung.json", "EINRICHTEN.md", "mappe.json") if not (p / n).is_file()]
    if not list(p.glob("*.nc")):
        fehlt.insert(0, ".nc")
    if fehlt:
        raise ValueError("%s: es fehlt %s" % (pfade.anzeige(p), ", ".join(fehlt)))
    return p


def fertig_pruefen(p, name="fertig"):
    """Check all .nc files of the folder again with the vibemill checker (cam/job.py pruefen) on the compute server, like the
    app CAM (on failure on the PC, where allowed). → ergebnis {ok, fehler, hinweise, dateien}; raises if it could not
    be calculated."""
    w = BASIS / ("fertig_" + uuid.uuid4().hex[:10])
    try:
        (w / "vibemill").mkdir(parents=True)
        quelle = pfade.WURZEL / "vibemill"
        for unter in ("", "cam", "app"):
            z = w / "vibemill" / unter
            z.mkdir(exist_ok=True)
            for f in sorted((quelle / unter).glob("*.py")):
                shutil.copy2(f, z / f.name)
        (w / "lauf_cam.py").write_text(LAEUFER, encoding="utf-8", newline="\n")
        (w / "eingabe").mkdir()
        for f in list(p.glob("*.nc")) + list(p.glob("*.npz")) + [p / "pruefung.json"]:
            shutil.copy2(f, w / "eingabe" / f.name)
        befehl = ["python", "-I", "lauf_cam.py", "pruefen", "eingabe", "aus"]
        code, info, text = _rk(w, "cnc-py312", befehl, {"quelle": "vibemill-app", "projekt": name, "zweck": "pruefen-fertig"},
                               "aus")
        if (code in RK_ABBRUCH or (code != 0 and not info.get("id"))) and PC_AUSWEICHEN:
            code, text = _pc(w, befehl, "vibemill-app prüfen %s" % name)
        try:
            erg = json.loads((w / "aus" / "ergebnis.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise RuntimeError("Der Prüfer lief nicht durch (Code %s): %s" % (code, (text or "").strip()[-300:]))
        return erg
    finally:
        shutil.rmtree(w, ignore_errors=True)


def fertig_uebernehmen(ordner, projekt=None, titel=None):
    """POST /api/cam {"art": "fertig", ordner, projekt, titel}: accept a finished, checked job folder. Check the path, check all .nc
    with the vibemill checker again (do not trust the sender's pruefung.json), then as after abgeben: bereit, enqueue
    (at night/"Frei", never "jetzt"). Nothing starts the mill. The same folder twice = the same folder entry (bereit recognizes it). → {mappe, jobs}"""
    from . import schlange
    p = fertig_ordner(ordner)
    erg = fertig_pruefen(p, name=p.name)
    if not erg.get("ok"):
        saetze = [str(x) for x in (erg.get("fehler") or ["Prüfer: nicht OK"])]
        raise Pruefungsfehler("Der vibemill-Prüfer lehnt %s ab: %s" % (p.name, " · ".join(saetze[:20])), saetze)
    from . import mappen
    b = bereit_mod.bereit(p, cnc=mappen.cnc())
    if not b.get("bereit"):
        saetze = [str(x) for x in (b.get("fehlt") or ["NICHT BEREIT"])]
        raise Pruefungsfehler("NICHT BEREIT %s: %s" % (p.name, " · ".join(saetze[:20])), saetze)
    mid = str(((b.get("gebaut") or []) + [""])[0]).replace("\\", "/")
    if not mid:                                      # already there, unchanged: the folder that bereit knows for it
        for m in b.get("mappen") or []:
            q = str(m.get("pfad") or m.get("id") or "").replace("\\", "/")
            q = q.split("/CNC/", 1)[-1] if "/CNC/" in q else q
            if q:
                mid = q
                break
    if not mid:
        raise RuntimeError("bereit meldet BEREIT, aber keine Mappe (%s)" % bereit_mod.bericht(b)[-300:])
    a = mappen._lies_json(mappen.ordner_fuer(mid) / "auftrag.json") or {}
    try:
        schlange.einreihen(mid, von="vibeFab")
    except Exception:  # noqa: BLE001 - einreihen ist Komfort; die Mappe steht
        pass
    return {"mappe": mid, "jobs": len(a.get("dateien") or []), "projekt": projekt or "", "titel": titel or "",
            "pruefung": {"dateien": erg.get("dateien"), "hinweise": erg.get("hinweise")}}


def abgeben(pid, projekt=None):
    """Result as job folder on the NAS (Projects/<project>/fraesen/<name>-v<N>) and vibemill bereit."""
    p = ordner(pid)
    d = json.loads((p / "projekt.json").read_text(encoding="utf-8"))
    aus = p / "aus"
    erg = json.loads((aus / "ergebnis.json").read_text(encoding="utf-8"))
    if not erg.get("ok"):
        raise RuntimeError("Das Ergebnis ist nicht OK (Prüfer/Fehler) – so geht es nicht ins Fräsarchiv")
    projekt = re.sub(r"[^A-Za-z0-9ÄÖÜäöüß_-]+", "_", projekt or d.get("projekt") or d["name"]).strip("_") or "vibemill"
    basis = pfade.PROJECTS / projekt / "fraesen"
    n = 1
    while (basis / ("%s-v%d" % (d["name"].lower(), n))).exists():
        n += 1
    ziel = basis / ("%s-v%d" % (d["name"].lower(), n))
    ziel.mkdir(parents=True)
    for f in sorted(aus.iterdir()):
        if f.suffix.lower() in (".nc", ".md", ".png", ".json", ".txt") or f.name == "soll.npz":
            shutil.copy2(f, ziel / f.name)
    alt = basis / ("%s-v%d" % (d["name"].lower(), n - 1))
    if n > 1 and alt.exists() and not (alt / "VERALTET.md").exists():
        (alt / "VERALTET.md").write_text("Ersetzt durch %s (vibemill-App, %s).\n" % (ziel.name, _jetzt()),
                                         encoding="utf-8")
    b = bereit_mod.bereit(ziel)
    d.update({"job_ordner": pfade.anzeige(ziel), "bereit": b.get("bereit"), "mappe": b.get("neu") or
              (b["mappen"][0]["pfad"] if b.get("mappen") else "")})
    _speichern(p, d)
    _log(p, "Abgegeben nach %s: %s" % (pfade.anzeige(ziel), "BEREIT" if b.get("bereit") else "NICHT BEREIT"))
    return {"bereit": b.get("bereit"), "fehlt": b.get("fehlt", []), "hinweise": b.get("hinweise", []),
            "ordner": pfade.anzeige(ziel), "mappe": d["mappe"], "bericht": bereit_mod.bericht(b)}

# -*- coding: utf-8 -*-
"""Fixed paths and the pinned FreeCAD version. Standard library only (runs in uv Python and in FreeCAD's Python)."""
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

WURZEL = Path(__file__).resolve().parent.parent
# The program lives in vibeFab, while the owner's cutters, clamping tools, plates and rules live beside it (VIBEMILL_STAMM: a folder with daten/ and regeln/). Without it, they are located with the program as before.
STAMM = Path(os.environ.get("VIBEMILL_STAMM") or WURZEL)
REGELN = STAMM / "regeln" / "regeln.toml"
DATEN = STAMM / "daten"
EINGANG = WURZEL / "erkenntnisse" / "eingang.jsonl"
JOBS = WURZEL / "jobs"
# NAS share Documents. Job folders, logs and prompts always store its Windows name (NAS_NAME), because that is what the PC sessions, Home Assistant and Telegram read. In the vibemill app container the share is mounted elsewhere (VIBEMILL_NAS, e.g. /mnt/documents): lokal() and anzeige() translate then. Without VIBEMILL_NAS (PC) neither changes anything.
NAS_NAME = os.environ.get("VIBEMILL_NAS_NAME") or os.environ.get("VIBEMILL_NAS") or str(WURZEL / "ablage")
NAS = Path(os.environ.get("VIBEMILL_NAS") or NAS_NAME)
# Milling archive (FRAESARCHIV.md): ready-to-mill job folders go to _bereit; filing after runs is done by Home Assistant
CNC = Path(os.environ.get("VIBEMILL_CNC") or NAS / "CNC")
PROJECTS = Path(os.environ.get("VIBEMILL_PROJECTS") or CNC.parent / "Projects")
# Mailbox of the vibemill app for Claude Code (feedback packages, inventory and insight reports), see the README there
POSTFACH = Path(os.environ.get("VIBEMILL_POSTFACH") or PROJECTS / "_vibemill-postfach")


def lokal(pfad):
    """Stored path (\\\\\\\\SERVER\\\\Documents\\\\… or //server/documents/…) -> path on this machine."""
    s = str(pfad or "")
    if os.environ.get("VIBEMILL_NAS"):
        t = s.replace("\\", "/")
        kopf = NAS_NAME.replace("\\", "/").lower()
        if t.lower() == kopf or t.lower().startswith(kopf + "/"):
            return NAS.joinpath(*[x for x in t[len(kopf):].split("/") if x])
        # written down under another name (another computer, another share, a job on the compute server): the two folders all of them lie in are the same everywhere
        m = re.search(r"(?:^|/)((?:Projects|CNC)/.+)$", t.strip("/").split("/", 1)[-1] if t.startswith("//") else t)
        if m and ".." not in m[1].split("/") and not Path(s).exists():
            return NAS.joinpath(*[x for x in m[1].split("/") if x])
    return Path(s)


def anzeige(pfad):
    """Path on this machine -> the form in which it is stored (Windows share name). Unchanged on the PC."""
    s = str(pfad or "")
    if os.environ.get("VIBEMILL_NAS"):
        try:
            teile = Path(s).relative_to(NAS).parts
        except ValueError:
            return s
        return ("\\" if NAS_NAME.startswith("\\\\") else "/").join((NAS_NAME,) + teile)
    return s


EDGE = Path(os.environ.get("VIBEMILL_EDGE", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"))

FREECAD_BIN = Path(os.environ.get("VIBEMILL_FREECAD_BIN", r"C:\Program Files\FreeCAD 1.1\bin"))
FREECADCMD = FREECAD_BIN / "freecadcmd.exe"
FREECAD_PY = FREECAD_BIN / "python.exe"      # has numpy, scipy, matplotlib (checker, analysis)
FREECAD_GUI = FREECAD_BIN / "freecad.exe"
FREECAD_VERSION = "1.1.3"                     # [F16] gepinnt: andere Versionen erzeugen anderen G-Code (Bogen-Fitter)


def freecad_version():
    """Version of freecadcmd as '1.1.3' (or an error text)."""
    with tempfile.TemporaryDirectory() as tmp:
        skript = Path(tmp) / "v.py"
        aus = Path(tmp) / "v.json"
        skript.write_text("import FreeCAD, json, os\n"
                          "open(os.environ['VM_AUS'], 'w').write(json.dumps(FreeCAD.Version()[:3]))\n"
                          "os._exit(0)\n", encoding="utf-8")
        env = dict(os.environ, VM_AUS=str(aus))
        try:
            subprocess.run([str(FREECADCMD), str(skript)], env=env, capture_output=True, timeout=120,
                           stdin=subprocess.DEVNULL)     # [F13]
            return ".".join(json.loads(aus.read_text()))
        except Exception as e:  # noqa: BLE001
            return "FEHLER: %r" % (e,)


def freecad_skript(skript, argumente, timeout=900):
    """Starts a vibemill script in its OWN freecadcmd (never the shared GUI, rule F07).
    Arguments are passed as JSON via VIBEMILL_ARGS, the result comes back as a JSON file."""
    with tempfile.TemporaryDirectory() as tmp:
        aus = Path(tmp) / "ergebnis.json"
        env = dict(os.environ, VIBEMILL_ARGS=json.dumps(argumente), VIBEMILL_AUS=str(aus),
                   VIBEMILL_WURZEL=str(WURZEL))
        r = subprocess.run([str(FREECADCMD), str(skript)], env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)  # [F13]
        if not aus.exists():
            raise RuntimeError("freecadcmd lieferte kein Ergebnis (Code %s): %s" % (r.returncode, (r.stdout + r.stderr)[-2000:]))
        return json.loads(aus.read_text(encoding="utf-8"))


def freecad_python(modul, argumente, timeout=900):
    """Starts a vibemill module with FreeCAD's Python (numpy/scipy/matplotlib), isolated (-I)."""
    env = dict(os.environ, PYTHONPATH=str(WURZEL), PYTHONIOENCODING="utf-8")
    cmd = [str(FREECAD_PY), "-c", "import sys; sys.path.insert(0, %r); import runpy; sys.argv = [%r] + %r; "
           "runpy.run_module(%r, run_name='__main__')" % (str(WURZEL), modul, list(map(str, argumente)), modul)]
    return subprocess.run(cmd, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, stdin=subprocess.DEVNULL)    # [F13]

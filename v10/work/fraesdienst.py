"""vibeFab: the engine at the mill (connection, start, run, queue, orders; vibemill's own server, v10/vm), as a program of its own beside serve.py. It outlives a restart of vibeFab, so putting a new version on never
cuts the line to a mill that works.

  python3 fraesdienst.py --port 8091                 the real one: exactly one may run, the mill takes one connection
  python3 fraesdienst.py --port 8795 --testbetrieb   writes nothing outside, never speaks to the mill

The goal is a single piece of software: everything lives in vibeFab, and vibemill no longer runs as a separate container.
FRAESDIENST_CODE: another folder with the same program (the test compares the two)."""
import importlib.util
import os
import re
import socket
import sys
from pathlib import Path

HIER = Path(__file__).resolve().parent
VM = Path(os.environ.get('FRAESDIENST_CODE') or HIER.parent / 'vm')
ERSATZ = HIER.parent / 'vm' / 'ersatz'


def lade():
    """vibemill's server, on the stand-in for FastAPI where there is none -> the module"""
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(VM))
    if VM != HIER.parent / 'vm':
        sys.path.append(str(HIER.parent / 'vm'))          # (markdown)
    if importlib.util.find_spec('fastapi') is None:
        sys.path.append(str(ERSATZ))
    if str(HIER) in sys.path:          # (our own modules never stand in the way of its names)
        sys.path.remove(str(HIER))
    from vibemill.app import server
    server.STATIC = _seite()          # (it has no pages of its own any more: its address leads to the workshop)
    return server


def _seite():
    """the one page at its old address, which sends on to the workshop: by https to vibeFab's own https name, at home to its port"""
    hier, name = HIER.parent / 'vm' / 'seite', (os.environ.get('VIBE_PUBLIC_HOST') or '').strip()
    daten = os.environ.get('VIBEMILL_APP_DATEN')
    if not name or not daten:
        return hier
    try:
        o = Path(daten) / 'heim' / 'seite'
        o.mkdir(parents=True, exist_ok=True)
        t = (hier / 'index.html').read_text(encoding='utf-8')
        (o / 'index.html').write_text(t.replace("location.replace('http://'", "location.replace(location.protocol === 'https:' ? 'https://%s/werkstatt#fraese' : 'http://'" % re.sub(r'[^\w.-]', '', name)), encoding='utf-8')
        return o
    except OSError:
        return hier


def frei(port):
    """nobody listens there. Asked BEFORE anything speaks to the mill: it takes one connection, and a second engine would take it away from the first"""
    try:
        with socket.create_connection(('127.0.0.1', port), timeout=2):
            return False
    except OSError:
        return True


if __name__ == '__main__':
    a = sys.argv[1:]
    port = int(a[a.index('--port') + 1]) if '--port' in a else 8090
    if not frei(port):
        sys.exit('Auf Port %d läuft schon ein Fräsdienst.' % port)
    lade().main()

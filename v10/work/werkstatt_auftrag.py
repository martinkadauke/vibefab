"""vibeFab: pictures the user has asked for survive a restart of the server, as the films do (werkstatt_film.py). A video that was finished during a restart once never arrived. What was asked for stands in a small file from the tap until the picture is there; what stands there when the server starts is made again, the same way the tap took.

  merke(key, bereich, was, d)   before it begins
  erledigt(key, gut)            it is there, or it did not work. (a step that breaks off because the server is going down looks like a mistake: so a mistake is only forgotten after a while in which the server still lives)
  offen()                       is anything still awaited? (the deploy waits for it: vibe/deploy/auf_stand.sh)
  waechter()                    at the start: once more what is left"""
import json
import os
import threading
import time
from pathlib import Path

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'bildauftraege.json'
ALT, MAL, NACHHER = 6 * 3600, 2, 20
_lock = threading.RLock()


def _lies():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _schreib(d):
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    t = DATEI.with_suffix('.tmp')
    t.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    os.replace(t, DATEI)


def merke(key, bereich, was, d):
    with _lock:
        a = _lies()
        a[key] = dict(bereich=bereich, was=was, d=d, t=time.time(), mal=(a.get(key) or {}).get('mal', 0))
        _schreib(a)


def erledigt(key, gut=True):
    t0 = (_lies().get(key) or {}).get('t')

    def weg():
        with _lock:
            a = _lies()
            if key in a and a[key].get('t') == t0:          # (not a newer one of the same thing)
                del a[key]
                _schreib(a)
    if gut:
        weg()
    else:
        u = threading.Timer(NACHHER, weg)
        u.daemon = True
        u.start()


def offen():
    return any(time.time() - x.get('t', 0) < 1800 for x in _lies().values())


def _nochmal():
    with _lock:
        a = {k: dict(x, mal=x.get('mal', 0) + 1) for k, x in _lies().items() if time.time() - x.get('t', 0) < ALT and x.get('mal', 0) < MAL}
        _schreib(a)
    for k, x in a.items():
        try:
            if x['bereich'] == 'blatt':
                import werkstatt_blatt
                werkstatt_blatt.tat(x['was'], x['d'])
            else:
                import werkstatt_projektfilm
                werkstatt_projektfilm.tat(x['was'], x['d'])
            print('auftrag: noch einmal:', k[:120], flush=True)
        except Exception as e:
            print('auftrag: %s: %s: %s' % (k[:80], type(e).__name__, str(e)[:200]), flush=True)
            erledigt(k)


def waechter():
    if _lies():
        u = threading.Timer(12, _nochmal)          # (the archive and the models are read first)
        u.daemon = True
        u.start()

"""vibeFab switches the printer or the mill on when something is waiting for it, for example to upload files. Only ever on, never off, and nothing is started by it: a file is loaded, no more.

  waechter()     checks every 20 seconds: does a file wait for a machine that has no power? Then its socket is switched on, once for this file. If the power is taken away again, it stays off until something new waits
  wartet()       {machine: [ids of what waits for it now]}"""
import json
import os
import threading
import time
from pathlib import Path

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'wecken.json'
TAKT, NACHT = 20, (23, 7)          # (the mill's queue loads big files at night by itself: only then does such a one need the power)
NAME = dict(drucker='Drucker', fraese='Fräse')
_lock = threading.Lock()


def _lies():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _merke(d):
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    t = DATEI.with_suffix('.tmp')
    t.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    os.replace(t, DATEI)


def wartet(jetzt=None):
    import werkstatt_fraese as F
    import werkstatt_x2d_netz as NETZ
    h = time.localtime(jetzt).tm_hour
    nachts = h >= NACHT[0] or h < NACHT[1]
    drucker = [] if NETZ._bereit() else [e['id'] for e in list(NETZ._q()['eintraege']) if e.get('z') == 'wartet']          # (without its code nothing gets there, power or not)
    fraese = [str(e.get('id')) for e in (F._leise('/api/schlange', 4, {}) or {}).get('eintraege') or [] if e.get('status') == 'wartet' and (e.get('jetzt') or nachts)]
    return dict(drucker=drucker, fraese=fraese)


def _aus():
    """the machines that have no power, as far as Home Assistant can say so for certain"""
    import werkstatt_geraete as G
    s = G.stand()
    return {g['id'] for g in s.get('geraete') or [] if g['id'] in NAME and g.get('art') == 'strom' and not g.get('weg') and g.get('an') is False} if s.get('da') else set()


def blick(jetzt=None):
    """-> the machines it has switched on"""
    w, an = {k: v for k, v in wartet(jetzt).items() if v}, []
    if not w:
        return an
    with _lock:
        d = _lies()
        aus = _aus()
        for g, ids in w.items():
            alt = set(d.get(g) or [])
            if g not in aus or not set(ids) - alt:
                continue
            import werkstatt_geraete as G
            d[g] = (list(alt & set(ids)) + [i for i in ids if i not in alt])[-200:]          # (written down before: a socket that does not answer is not tried again and again)
            _merke(d)
            G.tat(dict(id=g, was='an'))
            print('wecken: %s eingeschaltet, %d Datei%s warten' % (NAME[g], len(ids), '' if len(ids) == 1 else 'en'), flush=True)
            an.append(g)
    return an


def waechter():
    def runde():
        time.sleep(30)
        while True:
            try:
                blick()
            except (RuntimeError, ValueError, LookupError, OSError, KeyError, TypeError) as e:
                print('wecken: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            time.sleep(TAKT)
    threading.Thread(target=runde, name='wecken', daemon=True).start()

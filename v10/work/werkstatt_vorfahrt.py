"""vibeFab: a start has the right of way before the loading at night. Once the mill had stood idle for ten minutes between two jobs, so another order began to be loaded (22 minutes), and the page the user starts from only said "Die Fräse verbindet sich".

  sagt(mid, datei)      what that page says while something is being loaded; platz=True: it stands in the user's way
  platz(mid, datei)     the page asks for the mill: what is being loaded stops (the user's own next file does not), and what it was is kept
  waechter()            it goes on by itself when nobody needs the mill: at night, when it has stood long enough. In the middle of an order that is a good deal longer. How long it has stood comes from the last job
                        (new pages put on do not start the clock again)
  pause()               what is held back for the user, for the pages: it is no fault

Nothing here moves the mill: it is vibemill's queue of files (POST /api/hochladen/stopp, /api/schlange/<id>/nochmal, /api/schlange/freigabe)."""
import json
import threading
import time

import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F

STEHT, MITTEN = 600, 2700          # (s) it has stood so long; in the middle of an order so long
_lock = threading.RLock()
_z = dict(unruhe=0.0, wollte=0.0)          # (when it was last seen at work, or taken; when it was last asked for)


def _datei():
    return ABLAGE.werkstatt('vorfahrt.json')


def _lies():
    try:
        return json.loads(_datei().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _schreib(d):
    f = _datei()
    if not d:
        f.unlink(missing_ok=True)
        return
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')


def _laedt():
    """the file that is on its way right now, as vibemill's queue has it"""
    import werkstatt_fraesjob as J
    return next((e for e in (J._frisch('/api/schlange', 1) or {}).get('eintraege') or [] if e.get('status') == 'laedt'), None)


def _eigen(e, mid, datei):
    return bool(e) and e.get('mappe') == mid and e.get('datei') == datei


def sagt(mid, datei):
    e = _laedt()
    if _eigen(e, mid, datei):
        return dict(z='warten', text='Diese Datei wird noch geladen')
    return dict(z='warten', text='Unterbricht das Laden', platz=True)


def platz(mid, datei):
    import werkstatt_fraesjob as J
    with _lock:
        _z['wollte'] = time.time()
        e = _laedt()
        if not e or _eigen(e, mid, datei):
            return False
        J._frag('POST', '/api/hochladen/stopp', dict(id=e.get('upload')) if e.get('upload') else {}, 15)
        d = _lies()
        _schreib(dict(ids=list(dict.fromkeys([*(d.get('ids') or []), e['id']])), t=round(time.time())))
        F._vergiss('/api/status', '/api/schlange')
        print('vorfahrt: Laden von %s unterbrochen für %s' % (e.get('datei'), datei), flush=True)
        return True


def _mitten(l):
    """the last job belongs to an order that is not done yet"""
    m = next((x for x in F._leise('/api/mappen', 45, []) or [] if x.get('id') == l.get('mappe')), None)
    return bool(m) and any(j.get('datei', '').endswith('.nc') and not (j.get('gefraest') or {}).get('aktuell') for j in m.get('jobs') or [])


def _dann(s, d, jetzt):
    """when it goes on, or None while somebody has the mill"""
    import werkstatt_fraesjob as J
    l, v = s.get('lauf') or {}, s.get('verbindung') or {}
    if l.get('status') in J.AKTIV or v.get('zustand') != 'Bereit' or v.get('belegt'):
        _z['unruhe'] = jetzt
        return None
    return max(_z['unruhe'], _z['wollte'], d.get('t') or 0, F.R.ende(l)) + (MITTEN if _mitten(l) else STEHT)


def pause():
    d = _lies()
    if not d.get('ids'):
        return None
    import werkstatt_fraesjob as J
    t = _dann(J._status(5) or {}, d, time.time())
    nacht = t and not 7 <= time.localtime(t).tm_hour < 23
    return dict(ids=d['ids'], text='Pausiert, die Fräse gehört Dir' if not t else 'Ab 23 Uhr' if not nacht else 'Geht gleich weiter' if t < time.time() + 90 else 'Geht um %d:%02d weiter' % time.localtime(t)[3:5])


def _schau(jetzt=None):
    """one look -> did it go on?"""
    import werkstatt_fraesjob as J
    jetzt = jetzt or time.time()
    d = _lies()
    t = _dann(J._status(5), d, jetzt)
    if not d or t is None or jetzt < t:
        return False
    with _lock:
        for i in d.get('ids') or []:
            try:
                J._frag('POST', '/api/schlange/%s/nochmal' % i, {}, 15)
            except (ValueError, RuntimeError):          # (it is not in the queue any more)
                pass
        if not 7 <= time.localtime(jetzt).tm_hour < 23:          # (by day it waits for the night, as always)
            J._frag('POST', '/api/schlange/freigabe', {'an': True}, 15)
        _schreib(None)
        F._vergiss('/api/schlange')
    print('vorfahrt: das Laden geht weiter', flush=True)
    return True


def waechter():
    def runde():
        time.sleep(30)
        while True:
            try:
                _schau()
            except Exception as e:
                print('vorfahrt: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            time.sleep(60)
    F.V.sobald_da(lambda: threading.Thread(target=runde, daemon=True, name='vorfahrt').start())

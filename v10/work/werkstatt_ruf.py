"""vibeFab: what the machines want from the user, in the second they want it. Errors from the printer and the mill, and requests to do something, should arrive at once as a toast at the top of the start page, not late.

One watcher looks at the machines (werkstatt_meldungen: the mill twice a second while it does anything, every few seconds while it rests; the printer over its own line) and leaves here what it saw. Strip, rings,
start page, the mill's own page and the phone all live from that one look, so they say the same thing at the same time, and no page asks a machine by itself whether something has happened.

  melde(fraese, drucker, rufe, musik)   what was seen; a new number when anything of it is different. ruck counts for each machine only what matters (another state, another job, another request), not every percent
  stand()                               what the bar on every page shows, at once and without asking anybody
  warte(nr)                             the same, but held open: answered the moment the number is another one, at the latest after HALT seconds (/werkstatt/stand?was=leiste&seit=<nr>)
  wach()                                the user has just ordered something: the watcher looks now, not in five seconds          schlaf(s)   the watcher's rest until then"""
import json
import threading
import time

HALT, STILL = 25, 4          # (s) how long a question is held open; how old a look may be where nobody watches
FLUSS = ('prozent', 'text')          # (what moves on all the time)
_c, _weck = threading.Condition(), threading.Event()
_d = dict(n=0, t=0, teile=dict(fraese=None, drucker=None, rufe=[], musik=None), ruck=dict(fraese=0, drucker=0))
_musik = dict(t=0, fragt=False)
ANFANG = '%x' % int(time.time())          # (a number from before a restart is never the present one)


def _s(x):
    return json.dumps(x, sort_keys=True, ensure_ascii=False, default=str)


def _kern(teile, m):
    """what tells one state of a machine from another"""
    return _s([{k: v for k, v in (teile.get(m) or {}).items() if k not in FLUSS}, [r['id'] for r in teile['rufe'] if r['maschine'] == m]])


def melde(gesehen=True, **teile):
    with _c:
        neu = dict(_d['teile'], **teile)
        if gesehen:
            _d['t'] = time.time()
        if _s(neu) == _s(_d['teile']):
            return
        for m in _d['ruck']:
            _d['ruck'][m] += _kern(neu, m) != _kern(_d['teile'], m)
        _d['n'] += 1
        _d['teile'] = neu
        _c.notify_all()


def _nr():
    return '%s-%d' % (ANFANG, _d['n'])


def _antwort():
    t = _d['teile']
    return dict({m: {k: v for k, v in t[m].items() if k != 'kern'} if t[m] and not t[m].get('ruht') else None for m in ('fraese', 'drucker')}, rufe=t['rufe'], musik=t['musik'], nr=_nr(), ruck=dict(_d['ruck']))


def _musik_neu():
    """what plays: asked for while a page is open, at most every four seconds, and never while somebody waits for it: the box may take its time, and a machine that wants something does not wait for a song"""
    with _c:
        if _musik['fragt'] or time.time() - _musik['t'] < 4:
            return
        _musik.update(t=time.time(), fragt=True)
    threading.Thread(target=_musik_frage, name='leiste-musik', daemon=True).start()


def _musik_frage():
    try:
        import werkstatt_musik as M
        m = M.stand() or {}
        d = dict(an=bool(m.get('spielt')), titel=' · '.join(x for x in (m.get('titel'), m.get('interpret')) if x)) if m.get('box') and (m.get('spielt') or m.get('pause')) else None
    except Exception as e:          # (no music is no reason for a bar without the machines)
        print('leiste musik: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
        d = None
    _musik.update(t=time.time(), fragt=False)
    melde(gesehen=False, musik=d)


def _nachsehen():
    """where no watcher runs (a trial instance) a page's question looks for itself"""
    import werkstatt_meldungen as M
    if not M._z['an'] and time.time() - _d['t'] > STILL:
        M.nur_ansehen()


def stand():
    _nachsehen()
    _musik_neu()
    with _c:
        return _antwort()


def warte(nr, zeit=HALT):
    ende = time.time() + zeit
    while True:
        with _c:
            if nr != _nr():
                return _antwort()
            rest = ende - time.time()
            if rest <= 0:
                return _antwort()
            _c.wait(min(rest, 5))
            if nr != _nr():
                return _antwort()
        _nachsehen()
        _musik_neu()


# ---------------------------------------------------------------- the watcher's pace
def wach():
    _weck.set()


def schlaf(s):
    _weck.wait(s)
    _weck.clear()


# ---------------------------------------------------------------- one machine in the bar
def ring(x, wartet=False, kern=None):
    """x: a machine as werkstatt_fraese._jetzt or werkstatt_meldungen.drucker describe it -> its ring; ruht: it does nothing, and has none"""
    z = (x or {}).get('z')
    if z not in ('laeuft', 'druckt', 'pause', 'stoerung'):
        return dict(ruht=True, z=z or '', kern=kern)
    wartet = bool(wartet or x.get('wechsel') or z == 'pause')
    return dict(prozent=x.get('prozent'), text='Wartet auf Dich' if wartet and z != 'stoerung' else '%s%s' % (x.get('text') or '', ', noch %d min' % x['rest_min'] if x.get('rest_min') else ''), wartet=wartet, steht=z == 'stoerung', z=z, kern=kern, **(dict(laser=True) if x.get('laser') else {}))


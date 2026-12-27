"""vibeFab: the mill's restart, offered directly when a fault can only be cleared by one.

  los(grund, job)   the held button: power off, ten seconds, power on, until the mill answers again. It goes on here in the server, whatever the phone does
  stand(bereit)     how far it is, for the pages: None or {z: laeuft | fertig | fehler, text, prozent, rest, mappe, datei}
  weg()             the user has read it
  waechter()        started with the server: a restart the server itself was restarted in goes on, so that the mill never stays without power

Switching goes through vibemill (POST /api/ha/steckdose), which refuses while a job runs. As soon as its power is back the mill homes by itself: 33 to 42 s later it stands at
-1/-1/-1 and A 0 (measured in Home Assistant's history over three restarts). So the page tells the user to keep hands out BEFORE the button is held."""
import json
import os
import threading
import time
from pathlib import Path

import werkstatt_vibemill as V

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'fraese_neustart.json'
AUS_S, HOCH_S, LANG_S, TAKT = 10, 45, 180, 2          # (s) without power · what coming back takes · after that long something is wrong · between two looks
GEHT = ('aus', 'an', 'hoch')
WORTE = {'aus': 'Der Strom ist aus', 'an': 'Der Strom geht wieder an', 'hoch': 'Sie fährt hoch und dann von selbst nach Hause'}
_lock = threading.Lock()
_z = dict(d=None, an=False)


def _lies():
    if _z['d'] is None:
        try:
            _z['d'] = json.loads(DATEI.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            _z['d'] = {}
    return _z['d']


def _merk(**k):
    with _lock:
        d = _z['d'] = dict(_lies(), **k) if k else {}
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATEI.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, DATEI)
    return d


def _status():
    try:
        return V._call('GET', '/api/status', timeout=8, tries=1) or {}
    except (ValueError, RuntimeError):
        return {}


def _strom(an, zeit):
    """the plug, until Home Assistant itself says it is so. Switching on is tried until it works; switching off is taken for a no when vibemill says no"""
    frist, letzter = time.time() + zeit, None
    while time.time() < frist:
        try:
            r = V._call('POST', '/api/ha/steckdose', {'an': an}, timeout=20, tries=1) or {}
            if r.get('steckdose_an') is an:
                return
        except (ValueError, RuntimeError) as e:
            letzter = e
            if not an and isinstance(e, ValueError):
                raise
        time.sleep(TAKT)
        if (_status().get('ha') or {}).get('steckdose_an') is an:
            return
    raise letzter or RuntimeError('Die Steckdose antwortet nicht.')


def _wieder_da(s):
    """it answers over its own line, and that word is fresh: ready, or with a new fault of its own"""
    v = s.get('verbindung') or {}
    return v.get('zustand') if v.get('verbindung') == 'verbunden' and v.get('frisch') and v.get('zustand') in ('Bereit', 'Alarm') else None


def _geh():
    d, wo = _lies(), 'aus'
    try:
        if d['schritt'] == 'aus':
            _strom(False, 20)
            try:          # (its firmware has dropped the job long ago; without this vibemill would go on calling it interrupted)
                V._call('POST', '/api/lauf/ende', {}, timeout=10, tries=1)
            except (ValueError, RuntimeError) as e:
                print('neustart: Lauf nicht beendet: %s' % str(e)[:160], flush=True)
            time.sleep(AUS_S)
            d = _merk(schritt='an')
        if d['schritt'] == 'an':
            wo = 'an'
            _strom(True, 90)
            d = _merk(schritt='hoch', hoch=time.time())
        wo, da = 'hoch', []
        while time.time() < d['hoch'] + LANG_S and len(da) < 3:
            time.sleep(TAKT)
            z = _wieder_da(_status())
            da = da + [z] if z else []
        if len(da) < 3:
            raise RuntimeError('Der Strom ist an, aber sie meldet sich nicht.')
        print('neustart: nach %d s wieder da (%s)' % (time.time() - d['t'], da[-1]), flush=True)
        _merk(schritt='fertig' if da[-1] == 'Bereit' else '', ende=time.time())          # (with a fault of its own that fault says the rest)
    except Exception as e:
        print('neustart: %s: %s: %s' % (wo, type(e).__name__, str(e)[:200]), flush=True)
        import werkstatt_fraesjob as J
        text = {'aus': 'Der Strom ließ sich nicht ausschalten. ' + J._satz(J._nein(e)), 'an': 'Der Strom ist noch aus. Schalte sie unter Geräte ein.'}.get(wo) or str(e)
        _merk(schritt='fehler', text=text, ende=time.time())


def _start():
    threading.Thread(target=_geh, name='fraese-neustart', daemon=True).start()


def laeuft():
    return _lies().get('schritt') in GEHT


def los(grund, job=None):
    with _lock:
        if _lies().get('schritt') in GEHT:
            raise ValueError('Sie startet schon neu.')
        _z['d'] = dict(schritt='aus')          # (taken: a second tap of the same moment gets the line above)
    _merk(t=time.time(), schritt='aus', grund=grund, text='', mappe=(job or {}).get('mappe') or '', datei=(job or {}).get('datei') or '')
    print('neustart: Haltegrund %s' % grund, flush=True)
    _start()


def weg():
    if not laeuft():
        _merk()


def stand(bereit=False):
    """bereit: the mill answers and stands ready (it may take longer than LANG_S and still come)"""
    d, t = _lies(), time.time()
    if d.get('schritt') in GEHT:
        ganz = AUS_S + HOCH_S
        return dict(z='laeuft', text=WORTE[d['schritt']], prozent=max(3, min(97, round(100 * (t - d['t']) / ganz))), rest=max(5, 5 * round((ganz - t + d['t']) / 5)))
    if d.get('schritt') == 'fehler' and t - d['ende'] < 3600 and not bereit:
        return dict(z='fehler', text=d['text'])
    if d.get('schritt') in ('fertig', 'fehler') and bereit and t - d['ende'] < 900:
        return dict(z='fertig', mappe=d.get('mappe') or '', datei=d.get('datei') or '')
    return None


def waechter():
    """started once with the server"""
    if _z['an']:
        return
    _z['an'] = True
    d = _lies()
    if d.get('schritt') in GEHT:
        if time.time() - d.get('t', 0) < 1800:
            print('neustart: geht weiter bei „%s“' % d['schritt'], flush=True)
            _start()
        else:
            _merk()

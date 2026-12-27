"""vibeFab: the workshop's devices (/werkstatt, tab Geräte), through the owner's Home Assistant. Light, sockets, fans, music.

Which devices there are, which entities belong to them and what may be done with each stands in a settings file on the owner's server
(DATEI; docs/devices.example.json shows its shape). Nothing else can be switched from here: an order names a device of that file
and one of the actions its kind has (TATEN); the server looks up entity and service itself. What the file lists under "nie" is refused
even if a device names it by mistake.

The key is Home Assistant's long-lived access token (werkstatt_einrichtung: ha_token). Without it the page says so and shows what works without:
the mill's socket, which goes through vibemill in any case, because vibemill refuses to cut the power while the mill runs."""
import http.client
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlparse

import geraete as TREIBER
import werkstatt_einrichtung as E
import werkstatt_worte as WORTE

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'geraete.json'
FRISCH = 1.5          # (s) two open pages ask Home Assistant once
WEG = (None, '', 'unavailable', 'unknown')

# what can be done with a device, per kind: the domain its entity must have, the service, the key the value goes under
TATEN = {
    'strom': {'an': ('switch', 'turn_on', None), 'aus': ('switch', 'turn_off', None)},          # (a machine's power: off asks once)
    'dose': {'an': ('switch', 'turn_on', None), 'aus': ('switch', 'turn_off', None)},
    'licht': {'an': ('light', 'turn_on', None), 'aus': ('light', 'turn_off', None)},
    'schalter': {'an': ('input_boolean', 'turn_on', None), 'aus': ('input_boolean', 'turn_off', None)},
    'luefter': {'an': ('fan', 'turn_on', None), 'aus': ('fan', 'turn_off', None), 'stufe': ('fan', 'set_preset_mode', 'preset_mode')},
    'regler': {'an': ('fan', 'turn_on', None), 'aus': ('fan', 'turn_off', None), 'staerke': ('fan', 'set_percentage', 'percentage')},          # (a blower or fan without steps)
    'musik': {'spiel': ('media_player', 'media_play_pause', None), 'weiter': ('media_player', 'media_next_track', None),
              'zurueck': ('media_player', 'media_previous_track', None), 'laut': ('media_player', 'volume_set', 'volume_level')},
}
_lock, _merk, _bild = threading.Lock(), {'t': 0, 'ids': None, 'd': {}}, {}


class Fern(RuntimeError):
    """Home Assistant did not answer"""


def _cfg():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _token():
    f = os.environ.get('HA_TOKEN_DATEI')          # (a test's own)
    try:
        return Path(f).read_text(encoding='utf-8').strip() if f else E.schluessel('ha_token')
    except OSError:
        return ''


def _verbindung(cfg, zeit=5):
    u = urlparse(str(E.wert('zuhause', 'adresse') or cfg.get('adresse') or ''))
    if not u.hostname:
        raise Fern('Home Assistant ist nicht eingerichtet.')
    art = http.client.HTTPSConnection if u.scheme == 'https' else http.client.HTTPConnection
    return art(u.hostname, u.port or (443 if u.scheme == 'https' else 8123), timeout=zeit)


def _ruf(c, art, weg, daten=None, roh=False):
    """one request over this connection -> its JSON (roh: type and bytes), None where Home Assistant does not know the thing"""
    kopf = {'Authorization': 'Bearer ' + _token()}
    if daten is not None:
        kopf['Content-Type'] = 'application/json'
    try:
        c.request(art, weg, body=json.dumps(daten) if daten is not None else None, headers=kopf)
        r = c.getresponse()
        b = r.read()
    except (OSError, http.client.HTTPException) as e:
        raise Fern('Home Assistant antwortet nicht.') from e
    if r.status == 404:
        return None
    if r.status in (401, 403):
        raise Fern('Home Assistant nimmt den Schlüssel nicht an.')
    if r.status >= 400:
        raise Fern('Home Assistant lehnt ab (%d).' % r.status)
    if roh:
        return r.getheader('Content-Type') or 'image/jpeg', b
    return json.loads(b or b'null')


def _namen(cfg):
    """every entity the page reads"""
    out = []
    for g in cfg.get('geraete') or []:
        out += [g.get(k) for k in ('entitaet', 'leistung', 'heute', 'arbeitet', 'zustand', 'hinweis', 'stoerung')]
        out += [n.get('entitaet') for n in (g.get('neben') or []) + (g.get('werte') or [])]
    d = cfg.get('drucker') or {}
    if d.get('praefix'):
        out += [d['praefix'] + k for k in DRUCKER]
        a = d.get('ams') or d['praefix'] + 'ams_2_pro_'
        out += [a + k for k in ('humidity', 'temperature', 'remaining_drying_time')] + [re.sub('^sensor', 'binary_sensor', a) + 'drying']
        out += d.get('faecher') or []
        out += [d.get('meldung'), d.get('feuchte')]
    return sorted({x for x in out if x})


def zustaende(cfg=None):
    """{entity: its state object}, over one connection; kept for FRISCH seconds"""
    cfg = cfg or _cfg()
    ids = _namen(cfg)
    with _lock:
        if time.time() - _merk['t'] < FRISCH and _merk['ids'] == ids:
            return _merk['d']
        c = _verbindung(cfg)
        try:
            d = {i: _ruf(c, 'GET', '/api/states/' + quote(i)) or {} for i in ids}
        finally:
            c.close()
        _merk.update(t=time.time(), ids=ids, d=d)
        return d


# ---------------------------------------------------------------- how a state reads
def _zahl(x, stellen=1):
    try:
        s = '%.*f' % (stellen, float(x))
    except (TypeError, ValueError):
        return ''
    return (s.rstrip('0').rstrip('.') if '.' in s else s).replace('.', ',')


def _huelle(g, weg):
    """what the page draws of a device before anything is known about it: its tile with its controls, greyed while it is not there (weg)"""
    out = dict(id=g['id'], name=g.get('name') or g['id'], symbol=g.get('symbol') or 'power', art=g.get('art'), gruppe=g.get('gruppe') or '', weg=weg, an=False, werte=[],
               neben=[dict(id=n['id'], name=n.get('name') or n['id'], an=False) for n in g.get('neben') or []])
    if g.get('stufen'):
        out['stufen'] = [dict(id=k, name=n, an=False) for k, n in g['stufen'].items()]
    if g.get('art') == 'regler':
        out['staerke'] = 0
    if g.get('art') == 'musik':
        out['laut'] = 0
    return out


def _geraet(g, z):
    e = z.get(g.get('entitaet')) or {}
    s, a = e.get('state'), e.get('attributes') or {}
    lies = lambda k: (z.get(g.get(k)) or {}).get('state') if g.get(k) else None
    out = _huelle(g, s in WEG)
    out['an'] = s in ('on', 'playing', 'buffering')
    text = ('Nicht erreichbar' if g.get('entitaet') else 'Kommt noch') if out['weg'] else 'An' if out['an'] else 'Aus'
    if g.get('art') in ('strom', 'dose') and not out['weg']:
        w, h = lies('leistung'), lies('heute')
        if out['an'] and w not in WEG:
            text = _zahl(w, 0) + ' W'
        if h not in WEG:
            out['klein'] = 'heute ' + (_zahl(h, 2) or '0') + ' kWh'
        if g['art'] == 'strom':
            arbeitet = lies('arbeitet') == 'on'
            out['frage'] = (g.get('frage_arbeitet') if arbeitet else None) or g.get('frage') or 'Strom wirklich ausschalten?'
            out['arbeitet'] = arbeitet
            import werkstatt_aufnahme
            if werkstatt_aufnahme.jetzt() and g.get('id') == ((_cfg().get('drucker') or {}).get('strom') or 'drucker'):          # (off now, and the recording waits until it is on again)
                out['frage'], out['arbeitet'] = 'Das Video vom letzten Druck wird noch geholt. Trotzdem ausschalten?', True
    if g.get('art') == 'regler' and not out['weg']:
        p = a.get('percentage')
        out['staerke'] = round(p) if isinstance(p, (int, float)) else 100 if out['an'] else 0
        text = '%d %%' % out['staerke'] if out['an'] else 'Aus'
    if g.get('art') == 'luefter' and not out['weg']:
        if lies('zustand') not in WEG:
            text = WORTE.aus_ha(lies('zustand'))
        if g.get('stufen'):
            out['stufen'] = [dict(id=k, name=n, an=out['an'] and a.get('preset_mode') == k) for k, n in g['stufen'].items()]
    if g.get('art') == 'musik' and not out['weg']:
        text = {'playing': 'Läuft', 'paused': 'Pause', 'idle': 'Aus', 'off': 'Aus', 'standby': 'Aus'}.get(s, 'Aus')
        if a.get('media_title') and s in ('playing', 'paused'):
            out['titel'] = ' · '.join(str(x) for x in (a.get('media_title'), a.get('media_artist')) if x)[:120]
        if isinstance(a.get('volume_level'), (int, float)):
            out['laut'] = round(a['volume_level'], 2)
    out['text'] = text
    out['werte'] = [' '.join(x for x in (w.get('vor') or '', _zahl((z.get(w['entitaet']) or {}).get('state'), w.get('stellen', 0)), w.get('einheit') or '') if x)
                    for w in g.get('werte') or [] if (out['an'] or w.get('immer')) and (z.get(w.get('entitaet')) or {}).get('state') not in WEG]
    for n, m in zip(out['neben'], g.get('neben') or []):
        n['an'] = (z.get(m.get('entitaet')) or {}).get('state') == 'on'
    if lies('stoerung') == 'on':
        out['warnung'] = g.get('stoerung_text') or 'Störung'
    elif lies('hinweis') == 'on' and not (out['an'] and not out['weg']):
        out['warnung'] = g.get('hinweis_text') or 'Nötig'
    return out


# the printer's own readings (ha-bambulab's names after the prefix)
DRUCKER = ('print_status', 'print_progress', 'remaining_time', 'end_time', 'current_layer', 'total_layer_count', 'task_name', 'current_stage', 'bed_temperature', 'bed_target_temperature',
           'left_nozzle_temperature', 'left_nozzle_target_temperature', 'right_nozzle_temperature', 'right_nozzle_target_temperature', 'chamber_temperature')
STATUS = {'running': 'Druckt', 'printing': 'Druckt', 'prepare': 'Bereitet vor', 'slicing': 'Bereitet vor', 'init': 'Startet', 'pause': 'Pause', 'paused': 'Pause', 'finish': 'Fertig',
          'finished': 'Fertig', 'failed': 'Abgebrochen', 'idle': 'Bereit'}


def drucker(cfg, z):
    d = cfg.get('drucker') or {}
    if not d.get('praefix'):
        return None
    w = {k: (z.get(d['praefix'] + k) or {}).get('state') for k in DRUCKER}
    w = {k: (None if v in WEG else v) for k, v in w.items()}
    s = str(w['print_status'] or '').lower()
    out = dict(an=bool(s) and s != 'offline', z='druckt' if s in ('running', 'printing', 'prepare', 'slicing') else 'pause' if s in ('pause', 'paused') else 'fertig' if s in ('finish', 'finished') else
               'abbruch' if s == 'failed' else 'bereit' if s else 'aus', text=STATUS.get(s, 'Aus' if not s or s == 'offline' else 'Bereit'))
    if out['z'] in ('druckt', 'pause', 'fertig'):
        out['name'] = str(w['task_name'] or '')[:80]
    if out['z'] in ('druckt', 'pause'):
        out['prozent'] = round(float(w['print_progress'] or 0))
        out['schicht'] = [int(float(w['current_layer'] or 0)), int(float(w['total_layer_count'] or 0))]
        try:          # (ha-bambulab counts the rest in hours or minutes, by the entity's unit)
            e = z.get(d['praefix'] + 'remaining_time') or {}
            out['rest_min'] = round(float(w['remaining_time']) * (60 if (e.get('attributes') or {}).get('unit_of_measurement') == 'h' else 1))
        except (TypeError, ValueError):
            pass
    grad = lambda ist, soll: _zahl(w[ist], 0) + (' / ' + _zahl(w[soll], 0) if w.get(soll) and float(w[soll]) > 0 else '') + ' °C'
    out['werte'] = [[n, grad(i, s)] for n, i, s in (('Bett', 'bed_temperature', 'bed_target_temperature'), ('Düse links', 'left_nozzle_temperature', 'left_nozzle_target_temperature'),
                                                    ('Düse rechts', 'right_nozzle_temperature', 'right_nozzle_target_temperature')) if w[i]]
    if w['chamber_temperature']:
        out['werte'].append(['Bauraum', _zahl(w['chamber_temperature'], 0) + ' °C'])
    out['faecher'] = faecher(cfg, z)
    m = z.get(d.get('meldung')) or {}
    if m.get('state') == 'on':
        import werkstatt_x2d_codes as C          # (the integration's own words are English, and long: by the number we have ours)
        k = next((x for x in (C.klartext(v) for k, v in sorted((m.get('attributes') or {}).items()) if re.fullmatch(r'\d+-Code', k)) if x['bekannt']), None)
        out['warnung'] = '%s%s' % (k['titel'], '. ' + k['tun'] if k['tun'] else '') if k else 'Der Drucker meldet einen Fehler'
    return out


def faecher(cfg, z):
    """what lies in the AMS: [{nr, name, farbe, art, rest, aktiv, leer}]"""
    out = []
    for i, k in enumerate((cfg.get('drucker') or {}).get('faecher') or []):
        e = z.get(k) or {}
        s, a = e.get('state'), e.get('attributes') or {}
        if s in WEG:
            continue
        leer = bool(a.get('empty')) or str(s).lower() in ('empty', 'leer')
        f = str(a.get('color') or '')
        out.append(dict(nr=i + 1, name='Leer' if leer else str(a.get('name') or s)[:60], art=str(a.get('type') or ''), farbe=f[:7] if re.fullmatch(r'#[0-9A-Fa-f]{6,8}', f) else None,
                        rest=a.get('remain') if isinstance(a.get('remain'), (int, float)) and a.get('remain') >= 0 else None, aktiv=bool(a.get('active')), leer=leer))
    return out


def _eigen(g, x):
    """a device that answers for itself, without Home Assistant (the speaker: werkstatt_musik; a socket with a driver of its own: geraete/)"""
    if TREIBER.kennt(g):
        s = TREIBER.stand(g)
        if s.get('fehler'):
            return dict(x, weg=True, an=False, text=s['fehler'])
        an, w = bool(s.get('an')), s.get('leistung')
        x = dict(x, weg=False, an=an, text=_zahl(w, 0) + ' W' if an and isinstance(w, (int, float)) else 'An' if an else 'Aus', arbeitet=False)
        if g.get('art') == 'strom':
            x['frage'] = g.get('frage') or 'Strom wirklich ausschalten?'
        return dict(x, klein='heute %s kWh' % (_zahl(s['heute'], 2) or '0')) if isinstance(s.get('heute'), (int, float)) else x
    if g.get('weg') != 'sonos':
        return x
    import werkstatt_musik
    return dict(x, **werkstatt_musik.kachel(g))


def _ohne_schluessel(cfg):
    """without Home Assistant every tile is there but greyed; only the mill's socket works, through vibemill"""
    import werkstatt_vibemill as V
    h = {}
    if V.VIBEMILL and any(g.get('weg') == 'vibemill' for g in cfg.get('geraete') or []):
        try:
            h = V._call('GET', '/api/status', timeout=6, tries=1).get('ha') or {}
        except (ValueError, RuntimeError):
            pass
    out = []
    for g in cfg.get('geraete') or []:
        x = _huelle(g, True)
        x['text'] = 'Nicht verbunden' if g.get('entitaet') else 'Kommt noch'
        if g.get('weg') == 'vibemill' and h.get('steckdose_an') is not None:
            an, w = bool(h['steckdose_an']), h.get('leistung_w')
            x.update(weg=False, an=an, arbeitet=bool(h.get('laeuft')), text=(_zahl(w, 0) + ' W' if an and w is not None else 'An' if an else 'Aus'),
                     frage=(g.get('frage_arbeitet') if h.get('laeuft') else None) or g.get('frage') or 'Strom wirklich ausschalten?')
        x = _eigen(g, x)
        if not (x['weg'] and g.get('nur_wenn_da')):
            out.append(x)
    return out


def stand():
    cfg = _cfg()
    if not cfg.get('geraete'):
        return dict(da=False, grund='einrichten', geraete=[])
    TREIBER.lies(cfg['geraete'])          # (all at once, before each is looked at)
    if not _token() and all(TREIBER.kennt(g) for g in cfg['geraete']):          # (none of them needs Home Assistant)
        return dict(da=True, gruppen=cfg.get('gruppen') or {}, geraete=[_eigen(g, _huelle(g, True)) for g in cfg['geraete']], drucker=None)
    if not _token():
        return dict(da=False, grund='schluessel', gruppen=cfg.get('gruppen') or {}, geraete=_ohne_schluessel(cfg))
    try:
        z = zustaende(cfg)
    except Fern as e:
        return dict(da=False, grund='fern', text=str(e), gruppen=cfg.get('gruppen') or {}, geraete=_ohne_schluessel(cfg))
    alle = [(g, _eigen(g, _geraet(g, z))) for g in cfg['geraete']]          # (a lamp inside the printer has nothing to say while the printer is off: nur_wenn_da)
    return dict(da=True, gruppen=cfg.get('gruppen') or {}, geraete=[x for g, x in alle if not (x['weg'] and g.get('nur_wenn_da'))], drucker=drucker(cfg, z))


def drucker_stand():
    """the printer alone (the tab Drucker, the start page); None without a key or a printer in the settings"""
    cfg = _cfg()
    if not _token() or not (cfg.get('drucker') or {}).get('praefix'):
        return None
    try:
        z = zustaende(cfg)
    except Fern:
        return None
    d = drucker(cfg, z)
    strom = next((g for g in cfg.get('geraete') or [] if g['id'] == (cfg['drucker'].get('strom') or 'drucker')), None)
    if strom:
        s = _geraet(strom, z)
        d['strom'] = dict(id=s['id'], an=s['an'], weg=s['weg'], text=s['text'], frage=s.get('frage'))
        d['geraet'] = s['name']
    lampe = next((g for g in cfg.get('geraete') or [] if g['id'] == (cfg['drucker'].get('licht') or 'kammerlicht')), None)
    if lampe:
        s = _geraet(lampe, z)
        d.update(licht=None if s['weg'] else bool(s['an']), licht_id=lampe['id'])
    a = cfg['drucker'].get('ams') or cfg['drucker']['praefix'] + 'ams_2_pro_'          # (the box of spools: how damp it is, and whether it dries)
    w = {k: (z.get(a + k) or {}).get('state') for k in ('humidity', 'temperature')}
    t = (z.get(re.sub('^sensor', 'binary_sensor', a) + 'drying') or {}).get('state')
    if w['humidity'] not in WEG or w['temperature'] not in WEG:
        rest = (z.get(a + 'remaining_drying_time') or {}).get('state')
        d['ams'] = dict(feuchte=None if w['humidity'] in WEG else round(float(w['humidity'])), grad=None if w['temperature'] in WEG else round(float(w['temperature'])), trocknet=t == 'on', rest_min=0 if rest in WEG else round(float(rest) * 60))
    d['kamera'] = bool(d['an'] and (cfg.get('kameras') or {}).get('drucker'))
    return d


# ---------------------------------------------------------------- what the owner taps
def tat(d):
    """one order of the page: {id, was, wert, ja}"""
    cfg = _cfg()
    g = next((g for g in cfg.get('geraete') or [] if g.get('id') == d.get('id')), None)
    if not g:
        raise ValueError('Dieses Gerät gibt es hier nicht.')
    was, wert, entitaet, art = str(d.get('was') or ''), d.get('wert'), str(g.get('entitaet') or ''), g.get('art')
    if was in ('neben_an', 'neben_aus'):
        n = next((n for n in g.get('neben') or [] if n.get('id') == wert), None)
        if not n:
            raise ValueError('Diesen Schalter gibt es hier nicht.')
        entitaet, art, was, wert = str(n.get('entitaet') or ''), 'schalter', was[6:], None
    if TREIBER.kennt(g) and was in ('an', 'aus'):
        if g.get('adresse') in (cfg.get('nie') or []):
            raise ValueError('Dieses Gerät wird hier nie geschaltet.')
        if art == 'strom' and was == 'aus' and d.get('ja') is not True:
            raise ValueError('Strom aus: Bestätige es.')
        try:
            TREIBER.schalte(g, was == 'an')
        except TREIBER.Fehler as e:
            raise ValueError(str(e)) from e
        print('werkstatt: %s %s' % (g['id'], was), flush=True)
        return stand()
    if not entitaet:
        raise ValueError('Dieses Gerät ist noch nicht angeschlossen.')
    dienst = (TATEN.get(art) or {}).get(was)
    if not dienst or entitaet.split('.')[0] != dienst[0]:
        raise ValueError('Das kann dieses Gerät nicht.')
    if entitaet in (cfg.get('nie') or []):
        raise ValueError('Dieses Gerät wird hier nie geschaltet.')
    if art == 'strom' and was == 'aus' and d.get('ja') is not True:
        raise ValueError('Strom aus: Bestätige es.')
    daten = {'entity_id': entitaet}
    if was == 'stufe':
        if wert not in (g.get('stufen') or {}):
            raise ValueError('Diese Stufe gibt es nicht.')
        daten[dienst[2]] = wert
    if was == 'staerke':
        if isinstance(wert, bool) or not isinstance(wert, (int, float)) or not 0 <= wert <= 100:
            raise ValueError('Stärke: 0 bis 100 %.')
        daten[dienst[2]] = round(wert)
    if was == 'laut':
        if isinstance(wert, bool) or not isinstance(wert, (int, float)) or not 0 <= wert <= 1:
            raise ValueError('Lautstärke: 0 bis 100 %.')
        daten[dienst[2]] = round(float(wert), 2)
    if g.get('weg') == 'vibemill' and art == 'strom':
        import werkstatt_vibemill as V
        V._call('POST', '/api/ha/steckdose', {'an': was == 'an'}, timeout=20)
    else:
        if not _token():
            raise ValueError('Home Assistant ist noch nicht verbunden.')
        c = _verbindung(cfg, 12)
        try:
            _ruf(c, 'POST', '/api/services/%s/%s' % (dienst[0], dienst[1]), daten)
        except Fern as e:
            raise ValueError(str(e)) from e
        finally:
            c.close()
    print('werkstatt: %s %s%s' % (g['id'], was, '' if wert is None else ' ' + str(wert)[:40]), flush=True)
    time.sleep(.5)          # (the socket's own answer is back by then)
    _merk['t'] = 0
    return stand()


def bild(was):
    """a camera's picture or the running print's own (settings: kameras, drucker.bild) -> (type, bytes)"""
    cfg = _cfg()
    e = (cfg.get('drucker') or {}).get('bild') if was == 'druck' else (cfg.get('kameras') or {}).get(was)
    if not e or not _token():
        raise LookupError('Dieses Bild gibt es nicht.')
    alt = _bild.get(was)
    if alt and time.time() - alt[0] < 1:
        return alt[1]
    c = _verbindung(cfg, 8)
    try:
        r = _ruf(c, 'GET', '/api/%s_proxy/%s' % ('image' if e.startswith('image.') else 'camera', quote(e)), roh=True)
    except Fern as x:
        raise LookupError(str(x)) from x
    finally:
        c.close()
    if not r or not r[0].startswith('image/'):
        raise LookupError('Gerade kein Bild.')
    _bild[was] = (time.time(), r)
    return r

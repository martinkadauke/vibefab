"""vibeFab: all that belongs to whoever uses it and not to the program, in one place: the name, the language, which printer and which mill, the addresses of what else there is in the house, the keys.

  DATEI        <data>/werkstatt/einrichtung.json          written by the settings page (vibe-einstellungen.js), nowhere else
  SCHLUESSEL   <data>/werkstatt/schluessel/<name>          one key per file, only for this server to read (0600). Never sent to a page, never written to a log, never handed to a calculation

  wert(area, field, else)      a setting. What was typed on the page counts first, then what the container was started with (UMGEBUNG), then the older file geraete.json
  schluessel(name)             a key: the environment, then a file laid beside the container (/geheim, read only), then the one typed on the page
  setze(area, {...})           checked, saved, and in force at once
  einrichten()                 called once when the server starts: name, language and keys go where the rest of the program looks for them
  neu()                        nobody has set anything up yet: the first page is the setup

A setting names a place or a thing; none of them names a program that is started here."""
import ipaddress
import json
import os
import re
import threading
from pathlib import Path
from urllib.parse import urlsplit

WERK = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk'))
DATEI, SCHLUESSEL, GEHEIM = WERK / 'werkstatt' / 'einrichtung.json', WERK / 'werkstatt' / 'schluessel', Path(os.environ.get('VIBE_GEHEIM', '/geheim'))
SPRACHEN = {'de': 'Deutsch', 'en': 'English'}
# area -> field -> what may stand in it
FELDER = {
    'person': dict(name='name', land='land'),
    'ansicht': dict(sprache='sprache'),
    'drucker': dict(modell='text', adresse='adresse', serie='text'),
    'fraese': dict(modell='text'),
    'rechnen': dict(adresse='url'),
    'zuhause': dict(adresse='url'),
    'filme': dict(adresse='url'),
    'diktat': dict(adresse='url'),
    'kelvin': dict(an='schalter'),
    'erste': dict(fertig='ja'),
}
UMGEBUNG = {('person', 'name'): 'BOARD_OWNER_NAME', ('person', 'land'): 'BOARD_SHIP_TO', ('ansicht', 'sprache'): 'VIBE_LANG', ('drucker', 'modell'): 'VIBE_DRUCKER', ('drucker', 'adresse'): 'VIBE_DRUCKER_ADRESSE', ('fraese', 'modell'): 'VIBE_FRAESE',
            ('rechnen', 'adresse'): 'RK_DIENST', ('zuhause', 'adresse'): 'VIBE_HA_URL', ('filme', 'adresse'): 'VIBE_JELLYFIN_URL', ('diktat', 'adresse'): 'VIBE_STT_URL'}
# (the older file with the devices of the house: where the same things stood in it)
FRUEHER = {('drucker', 'adresse'): ('drucker', 'adresse'), ('zuhause', 'adresse'): ('adresse',), ('filme', 'adresse'): ('musik', 'jellyfin')}
# key -> (what the program asks the environment for, how one looks like)
KEYS = {'claude_code_oauth_token': ('CLAUDE_CODE_OAUTH_TOKEN', r'sk-ant-[\w-]{20,}'), 'anthropic_api_key': ('ANTHROPIC_API_KEY', r'sk-ant-[\w-]{20,}'), 'ha_token': ('', r'[\w.\-]{40,}'), 'rk_token': ('RK_TOKEN', r'\S{12,}'),
        'mcp_token': ('', r'\S{20,}'), 'durchsage_token': ('', r'\S{12,}')}
_lock, _merk, _vorher = threading.RLock(), {'t': None, 'd': {}}, {}


# ---------------------------------------------------------------- reading
def alles():
    """the file as it is now"""
    try:
        t = DATEI.stat().st_mtime_ns
    except OSError:
        return {}
    with _lock:
        if _merk['t'] != t:
            try:
                d = json.loads(DATEI.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                d = {}
            _merk.update(t=t, d=d if isinstance(d, dict) else {})
        return _merk['d']


def _frueher(weg):
    try:
        d = json.loads((WERK / 'werkstatt' / 'geraete.json').read_text(encoding='utf-8'))
        for k in weg:
            d = d[k]
        return d if isinstance(d, str) else ''
    except (OSError, ValueError, KeyError, TypeError):
        return ''


def wert(bereich, feld, sonst=''):
    b = alles().get(bereich)
    if isinstance(b, dict) and feld in b:          # (also when it is empty: taken out on the page is taken out)
        return b[feld]
    u = UMGEBUNG.get((bereich, feld))
    v = (_vorher.get(u) if u in _vorher else os.environ.get(u)) if u else ''
    return v or (_frueher(FRUEHER[bereich, feld]) if (bereich, feld) in FRUEHER else '') or sonst


def name(gross=False):
    """how the owner is called in what is said to the agent"""
    return ' '.join(str(wert('person', 'name')).split())[:40] or ('Der Nutzer' if gross else 'der Nutzer')


def genannt():
    """has the user given a name?"""
    return bool(str(wert('person', 'name')).strip())


def sprache():
    s = str(wert('ansicht', 'sprache')).lower()[:2]
    return s if s in SPRACHEN else 'de' if os.environ.get('VIBE_SERVER_MODE') == '1' else 'en'


def fraese():
    """the mill there is: 'carvera-air', or '' for none"""
    return str(wert('fraese', 'modell') or ('carvera-air' if os.environ.get('VIBEMILL_URL') else ''))


def neu():
    """does the setup still wait? Until its last button is pressed, also after a page was loaded anew in the middle of it. An installation from before there was a setup has devices, but no settings of ours"""
    return not wert('erste', 'fertig') and (bool(alles()) or not (WERK / 'werkstatt' / 'geraete.json').is_file())


def seite():
    """what every page may know of it (vibe-wer.js)"""
    import werkstatt_drucker as DR
    return dict(drucker=DR.kurz(), zwei=DR.zwei(), name=str(wert('person', 'name') or ''), sprache=sprache(), da=dict(drucker=DR.da(), fraese=bool(fraese())), erste=neu())


# ---------------------------------------------------------------- keys
def schluessel(was):
    umg = KEYS.get(was, ('',))[0]
    if umg and os.environ.get(umg):
        return os.environ[umg].strip()
    for f in (GEHEIM / was, SCHLUESSEL / was):
        try:
            v = f.read_text(encoding='utf-8').strip()
            if v:
                return v
        except OSError:
            continue
    return ''


def schluesseldatei(was):
    """the file a key lies in, for a program of its own that reads it (the mill's engine)"""
    return next((f for f in (GEHEIM / was, SCHLUESSEL / was) if os.access(f, os.R_OK)), SCHLUESSEL / was)


def fest(was):
    """laid beside the container by whoever runs it: the page can not change it"""
    return os.access(GEHEIM / was, os.R_OK)


def setze_schluessel(was, v):
    if was not in KEYS:
        raise ValueError('Diesen Schlüssel kenne ich nicht.')
    v, (umg, form) = ''.join(str(v or '').split()), KEYS[was]
    if v and not re.fullmatch(form, v):
        raise ValueError('Das sieht nicht nach dem richtigen Schlüssel aus.')
    if fest(was):
        raise ValueError('Dieser Schlüssel liegt neben dem Container, er wird dort geändert.')
    SCHLUESSEL.mkdir(parents=True, exist_ok=True)
    os.chmod(SCHLUESSEL, 0o700)
    f = SCHLUESSEL / was
    if v:
        tmp = f.with_suffix('.tmp')
        with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as h:
            h.write(v)
        os.replace(tmp, f)
    else:
        f.unlink(missing_ok=True)
    if umg:
        if v:
            os.environ[umg] = v
        else:
            os.environ.pop(umg, None)


# ---------------------------------------------------------------- writing
def _pruefe(art, v):
    if art == 'schalter':
        return v is True
    v = ' '.join(str(v if v is not None else '').split())
    if not v:
        return ''
    if art == 'ja':
        return True
    if art == 'sprache':
        if v not in SPRACHEN:
            raise ValueError('Diese Sprache gibt es noch nicht.')
        return v
    if art == 'land':
        if not re.fullmatch(r'[A-Za-z]{2}', v):
            raise ValueError('Das Land bitte mit zwei Buchstaben, zum Beispiel DE.')
        return v.upper()
    if art == 'name':
        return re.sub(r'[^\w .\-]', '', v)[:40]
    if art == 'adresse':          # (a device: its number or its name in the network, nothing else)
        v = re.sub(r'^\w+://', '', v).split('/')[0]
        if not re.fullmatch(r'[A-Za-z0-9]([A-Za-z0-9.\-]{0,80}[A-Za-z0-9])?(:\d{2,5})?', v):
            raise ValueError('Das ist keine Adresse, zum Beispiel 192.168.178.40.')
        with_ip = re.fullmatch(r'(\d{1,3}(?:\.\d{1,3}){3})(?::\d+)?', v)
        if with_ip and not _im_haus(with_ip[1]):
            raise ValueError('Diese Adresse liegt nicht im Heimnetz.')
        return v
    if art == 'url':
        u = urlsplit(v if '://' in v else 'http://' + v)
        if u.scheme not in ('http', 'https') or not u.hostname or u.username or u.password or u.query or u.fragment:
            raise ValueError('Das ist keine Adresse, zum Beispiel http://192.168.178.20:8123.')
        return (u.scheme + '://' + u.netloc + u.path).rstrip('/')
    return re.sub(r'[\x00-\x1f]', '', v)[:80]


def _im_haus(ip):
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return a.is_private and not a.is_unspecified and not a.is_multicast


def setze(bereich, werte):
    felder = FELDER.get(bereich)
    if not felder or not isinstance(werte, dict):
        raise ValueError('Diese Einstellung kenne ich nicht.')
    neu_ = {k: _pruefe(felder[k], v) for k, v in werte.items() if k in felder}
    with _lock:
        d = json.loads(json.dumps(alles()))
        d.setdefault(bereich, {}).update(neu_)
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATEI.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
        tmp.replace(DATEI)
        _merk['t'] = None
    _wirkt()
    return d[bereich]


def _wirkt():
    """into the environment, where the rest of the program and all it starts look for them"""
    for (b, f), u in UMGEBUNG.items():
        if u in ('VIBE_LANG', 'BOARD_OWNER_NAME', 'BOARD_SHIP_TO', 'RK_DIENST', 'VIBE_HA_URL', 'VIBE_STT_URL'):
            if u not in _vorher:
                _vorher[u] = os.environ.get(u) or ''
            v = str(wert(b, f) or '')
            if v:
                os.environ[u] = v
            else:
                os.environ.pop(u, None)


def einrichten():
    _wirkt()
    for was, (umg, _) in KEYS.items():
        if umg and not os.environ.get(umg):
            v = schluessel(was)
            if v:
                os.environ[umg] = v

"""vibeFab: music in the workshop. The owner's own Jellyfin library on the workshop's Sonos speaker (/werkstatt, the tile Musik).

The user taps Musik and finds artists and genres; one tap plays or shuffles them. Two local devices do it, no cloud:
  Jellyfin   the library. vibeFab is let in once with Jellyfin's Quick Connect: a code the owner confirms in Jellyfin, so no
             password and no key is ever typed here. The token it gets lies in DATA/jellyfin.json (600), can only be taken back there
  Sonos      the speaker, over its own UPnP on the local network (port 1400): its queue is filled with the tracks, it fetches them itself
             from Jellyfin. Where Jellyfin wants a token for that, the track goes through vibeFab under a signed address instead, so the
             token is never in the speaker's queue, which anyone on the network can read

Addresses and the speaker's room name are settings (geraete.json, "musik"). Whatever else plays on the speaker shows as it is and can be
paused; it is only replaced when the owner starts something here."""
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from html import escape, unescape
from pathlib import Path
from urllib.parse import quote, unquote, urlencode, urlparse

DATA = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt'
DATEI = DATA / 'jellyfin.json'
ID = re.compile(r'[0-9a-f]{32}')
MISCHEN = 200          # tracks of a shuffled queue: about thirteen hours
_lock = threading.RLock()
_code = {}             # the Quick Connect that waits for the owner: {secret, code, t}
_merk, _titel, _box = {}, {}, {'t': 0, 'ip': '', 'uuid': ''}
_direkt = {'ok': None, 't': 0}
_lauf = {'nr': 0}      # a newer order stops the filling of an older queue


class Fern(RuntimeError):
    """Jellyfin or the speaker did not answer"""


def _cfg():
    import werkstatt_geraete as G
    import werkstatt_einrichtung as E
    d = G._cfg().get('musik')
    return dict(d if isinstance(d, dict) else {}, jellyfin=str(E.wert('filme', 'adresse') or ''))


# ---------------------------------------------------------------- Jellyfin
def _konto():
    try:
        return json.loads(DATEI.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _sichern(d):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = DATEI.with_suffix('.tmp')
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(d, f)
    os.chmod(tmp, 0o600)
    tmp.replace(DATEI)


def _eigenes(name):
    """'geraet': the name Jellyfin knows vibeFab by; 'siegel': what signs the track addresses. Made once and kept: a queue in the speaker
    outlives a restart of the server"""
    with _lock:
        k = _konto()
        if not k.get(name):
            k[name] = 'vibefab-' + secrets.token_hex(8) if name == 'geraet' else secrets.token_hex(32)
            _sichern(k)
        return k[name]


def _jf(weg, q=None, daten=None, art=None, roh=False, zeit=12):
    basis = (_cfg().get('jellyfin') or '').rstrip('/')
    if not basis:
        raise Fern('Jellyfin ist nicht eingerichtet.')
    token = _konto().get('token')
    kopf = {'Authorization': 'MediaBrowser Client="vibeFab", Device="Werkstatt", DeviceId="%s", Version="1"%s' % (_eigenes('geraet'), ', Token="%s"' % token if token else '')}
    if daten is not None:
        kopf['Content-Type'] = 'application/json'
    url = basis + weg + ('?' + urlencode({k: v for k, v in q.items() if v is not None}) if q else '')
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data=json.dumps(daten).encode() if daten is not None else None, headers=kopf, method=art or ('POST' if daten is not None else 'GET')), timeout=zeit) as r:
            b = r.read()
            return (r.headers.get('Content-Type') or '', b) if roh else (json.loads(b) if b else None)
    except urllib.error.HTTPError as e:
        if e.code == 401 and token:          # (the owner took the access back in Jellyfin)
            k = _konto()
            k.pop('token', None)
            _sichern(k)
            raise Fern('Jellyfin kennt vibeFab nicht mehr. Bitte neu verbinden.') from e
        if e.code == 404:
            raise LookupError('Das gibt es in Jellyfin nicht (mehr).') from e
        raise Fern('Jellyfin lehnt ab (%d).' % e.code) from e
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as e:
        raise Fern('Jellyfin antwortet nicht.') from e


def verbinden():
    """A new code; the owner confirms it in Jellyfin (the link carries it there)"""
    d = _jf('/QuickConnect/Initiate', art='POST')
    _code.clear()
    _code.update(secret=d['Secret'], code=str(d['Code']), t=time.time())


def _nachsehen():
    """Has the code been confirmed? Then the token is ours"""
    if not _code or _konto().get('token'):
        return
    if time.time() - _code['t'] > 570:          # (Jellyfin forgets a code after ten minutes)
        _code.clear()
        return
    try:
        if (_jf('/QuickConnect/Connect', dict(secret=_code['secret'])) or {}).get('Authenticated'):
            a = _jf('/Users/AuthenticateWithQuickConnect', daten=dict(Secret=_code['secret']))
            _sichern(dict(_konto(), token=a['AccessToken'], nutzer=a['User']['Id'], name=a['User'].get('Name') or ''))
            _code.clear()
            _merk.clear()
            print('musik: mit Jellyfin verbunden', flush=True)
    except LookupError:
        _code.clear()


def _liste(weg, alter=900, **q):
    """A list of the library, kept for a while: the artists do not change while the user scrolls"""
    q['userId'] = _konto().get('nutzer')
    k = weg + '?' + urlencode(sorted((a, b) for a, b in q.items() if b is not None))
    m = _merk.get(k)
    if not m or time.time() - m[0] > alter:
        if len(_merk) > 300:
            _merk.clear()
        m = _merk[k] = (time.time(), (_jf(weg, q) or {}).get('Items') or [])
    return m[1]


_wort = lambda n: '' if re.fullmatch(r'[-–—_.\s]*|[\[(<]?unknown(?: artist)?[\])>]?', n or '', re.I) else n          # ("-" and "[unknown]" are what a file says that knows no artist)


def _eintrag(x, art):
    d = dict(id=x['Id'], name=_wort(x.get('Name')) or 'Unbekannt', art=art)
    if (x.get('ImageTags') or {}).get('Primary'):
        d['bild'] = x['Id']
    elif x.get('AlbumId') and x.get('AlbumPrimaryImageTag'):
        d['bild'] = x['AlbumId']
    elif art in ('interpret', 'genre'):
        d['bild'] = x['Id']          # (none of its own: bild() takes the cover of one of its albums)
    if art == 'album':
        d['klein'] = ' · '.join(str(s) for s in (_wort(x.get('AlbumArtist')), x.get('ProductionYear')) if s)
    if art == 'titel':
        d['von'] = ', '.join(filter(_wort, (x.get('Artists') or [])[:3])) or _wort(x.get('AlbumArtist'))
        d['klein'] = ' · '.join(s for s in (d['von'], x.get('Album')) if s)
        d['s'] = round((x.get('RunTimeTicks') or 0) / 1e7)
        d['nr'] = x.get('IndexNumber')
    return d


FELDER = dict(enableImageTypes='Primary', imageTypeLimit=1, enableUserData='false')
ALBEN = dict(FELDER, includeItemTypes='MusicAlbum', recursive='true', sortBy='ProductionYear,SortName', sortOrder='Descending', limit=300)


def bibliothek(was, ident='', suche=''):
    """what the page lists: interpreten, genres, alben; one of them opened; or a search over all"""
    if suche:
        s = suche[:80]
        a = [_eintrag(x, 'interpret') for x in _liste('/Artists', 60, searchTerm=s, limit=12, **FELDER)]
        r = _liste('/Items', 60, searchTerm=s, includeItemTypes='MusicAlbum,Audio', recursive='true', limit=60, **FELDER)
        return dict(interpreten=a, alben=[_eintrag(x, 'album') for x in r if x.get('Type') == 'MusicAlbum'][:18], titel=[_eintrag(x, 'titel') for x in r if x.get('Type') == 'Audio'][:40])
    if was == 'interpreten':
        return dict(interpreten=sorted((_eintrag(x, 'interpret') for x in _liste('/Artists/AlbumArtists', sortBy='SortName', limit=5000, **FELDER)), key=lambda a: a['name'] == 'Unbekannt'))          # (without a name: last, not first)
    if was == 'genres':
        return dict(genres=[_eintrag(x, 'genre') for x in _liste('/MusicGenres', sortBy='SortName', recursive='true', limit=1000, **FELDER) if not re.fullmatch(r'\W*\d*\W*|<.*>', x.get('Name') or '')])
    if was == 'alben':
        return dict(alben=[_eintrag(x, 'album') for x in _liste('/Items', **dict(ALBEN, sortBy='DateCreated,SortName', limit=60))])
    if not ID.fullmatch(ident):
        raise LookupError('Das gibt es nicht.')
    if was == 'interpret':
        return dict(alben=[_eintrag(x, 'album') for x in _liste('/Items', albumArtistIds=ident, **ALBEN)] or [_eintrag(x, 'album') for x in _liste('/Items', artistIds=ident, **ALBEN)])
    if was == 'genre':
        a = [_eintrag(x, 'album') for x in _liste('/Items', genreIds=ident, **ALBEN)]
        return dict(alben=a) if a else dict(titel=[_eintrag(x, 'titel') for x in _lieder('genre', ident)])          # (many a genre stands only with the tracks)
    if was == 'album':
        return dict(titel=[_eintrag(x, 'titel') for x in _lieder('album', ident)])
    raise LookupError('Das gibt es nicht.')


def _lieder(art, ident, mischen=False):
    """the tracks behind a choice, in their order or shuffled by Jellyfin over everything that fits (not only the first few hundred)"""
    q = dict(FELDER, includeItemTypes='Audio', recursive='true', fields='MediaSources', limit=MISCHEN if mischen else 500,
             sortBy='Random' if mischen else 'ParentIndexNumber,IndexNumber,SortName' if art == 'album' else 'Album,ParentIndexNumber,IndexNumber,SortName')
    if art == 'titel':
        q.update(ids=ident)
    elif art != 'alles':
        q[{'interpret': 'artistIds', 'genre': 'genreIds', 'album': 'parentId'}[art]] = ident
    q['userId'] = _konto().get('nutzer')
    return [x for x in (_jf('/Items', q) or {}).get('Items') or [] if x.get('Type') == 'Audio']


def bild(ident):
    """a picture of the library; an artist or a genre without one shows the cover of one of its albums"""
    if not ID.fullmatch(ident):
        raise LookupError('Dieses Bild gibt es nicht.')

    def hol(i):
        typ, b = _jf('/Items/%s/Images/Primary' % i, dict(fillWidth=300, fillHeight=300, quality=86), roh=True)
        if not typ.startswith('image/'):
            raise LookupError('Dieses Bild gibt es nicht.')
        return typ, b
    try:
        return hol(ident)
    except (Fern, LookupError) as e:
        try:
            for feld in ('albumArtistIds', 'artistIds', 'genreIds'):
                for x in _liste('/Items', 3600, includeItemTypes='MusicAlbum', recursive='true', imageTypes='Primary', limit=1, sortBy='SortName', **{feld: ident}):
                    return hol(x['Id'])
        except Fern:          # (Jellyfin stumbles over a picture now and then: the page does without it)
            pass
        raise LookupError(str(e)) from e


# ---------------------------------------------------------------- the speaker
def _raum(ip, zeit=2.5):
    """(room name, uuid) of the Sonos at this address, or None"""
    c = http.client.HTTPConnection(ip, 1400, timeout=zeit)
    try:
        c.request('GET', '/xml/device_description.xml')
        t = c.getresponse().read().decode('utf-8', 'replace')
    except (OSError, http.client.HTTPException):
        return None
    finally:
        c.close()
    n, u = re.search(r'<roomName>([^<]*)', t), re.search(r'<UDN>uuid:(RINCON_[0-9A-F]+)', t)
    return (unescape(n[1]), u[1]) if n and u else None


def _lautsprecher():
    """the speaker's address. The router may give it a new one: then the home network is asked for the room's name, once in ten minutes"""
    if _box['ip'] and time.time() - _box['t'] < 600:
        return _box['ip']
    cfg = _cfg()
    ip, raum = str(cfg.get('lautsprecher') or ''), str(cfg.get('raum') or '')
    r = _raum(ip) if ip else None
    if not (r and (not raum or r[0] == raum)) and ip and raum:
        netz = ip.rsplit('.', 1)[0]
        with ThreadPoolExecutor(64) as p:
            alle = ['%s.%d' % (netz, i) for i in range(2, 255)]
            ip, r = next(((i, x) for i, x in zip(alle, p.map(lambda i: _raum(i, .8), alle)) if x and x[0] == raum), ('', None))
    if not r:
        raise Fern('Der Lautsprecher antwortet nicht.')
    _box.update(t=time.time(), ip=ip, uuid=r[1])
    return ip


def _soap(dienst, aktion, args=(), zeit=8):
    """one UPnP order -> its answer as {name: text}"""
    ip = _lautsprecher()
    leib = ('<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" s:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
            '<u:%s xmlns:u="urn:schemas-upnp-org:service:%s:1"><InstanceID>0</InstanceID>%s</u:%s></s:Body></s:Envelope>'
            % (aktion, dienst, ''.join('<%s>%s</%s>' % (k, escape(str(v), quote=True), k) for k, v in args), aktion)).encode('utf-8')
    c = http.client.HTTPConnection(ip, 1400, timeout=zeit)
    try:
        c.request('POST', '/MediaRenderer/%s/Control' % dienst, body=leib, headers={'Content-Type': 'text/xml; charset="utf-8"', 'SOAPACTION': '"urn:schemas-upnp-org:service:%s:1#%s"' % (dienst, aktion)})
        r = c.getresponse()
        t = r.read().decode('utf-8', 'replace')
    except (OSError, http.client.HTTPException) as e:
        _box['t'] = 0
        raise Fern('Der Lautsprecher antwortet nicht.') from e
    finally:
        c.close()
    if r.status != 200:
        f = re.search(r'<errorCode>(\d+)', t)
        raise ValueError('Der Lautsprecher kann das gerade nicht%s.' % (' (%s)' % f[1] if f else ''))
    return {k: unescape(v) for k, v in re.findall(r'<([A-Za-z]+)>([^<]*)</\1>', t)}


def _sek(s):
    m = re.fullmatch(r'(\d+):(\d\d):(\d\d)(?:\.\d+)?', str(s or ''))
    return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) if m else 0


def _merke(x):
    wer, haupt = x.get('ArtistItems') or x.get('AlbumArtists') or [], {q.get('Id') for q in x.get('AlbumArtists') or []}
    w = next((q for q in wer if q.get('Id') in haupt), wer[0] if wer else {})          # (whose track it is: a guest singer is not the artist being looked for)
    _titel[x['Id']] = dict(wer=dict(id=w['Id'], name=w.get('Name') or '') if w.get('Id') else None, titel=x.get('Name') or '', interpret=', '.join((x.get('Artists') or [])[:3]) or x.get('AlbumArtist') or '', album=x.get('Album') or '',
                           bild=x['Id'] if (x.get('ImageTags') or {}).get('Primary') else x.get('AlbumId') if x.get('AlbumPrimaryImageTag') else None)


def spieler():
    """what the speaker does now"""
    t, p, l, m = (_soap('AVTransport', 'GetTransportInfo'), _soap('AVTransport', 'GetPositionInfo'), _soap('RenderingControl', 'GetVolume', [('Channel', 'Master')]),
                  _soap('AVTransport', 'GetTransportSettings'))
    z = t.get('CurrentTransportState')
    uri, meta = p.get('TrackURI') or '', p.get('TrackMetaData') or ''
    out = dict(spielt=z in ('PLAYING', 'TRANSITIONING'), pause=z == 'PAUSED_PLAYBACK', laut=int(l.get('CurrentVolume') or 0), mischt='SHUFFLE' in (m.get('PlayMode') or ''), pos=_sek(p.get('RelTime')), dauer=_sek(p.get('TrackDuration')))
    ident = re.search(r'/(?:Audio|werkstatt/ton)/([0-9a-f]{32})', unquote(uri))
    if ident:
        i = ident[1]
        if i not in _titel:
            try:
                for x in _lieder('titel', i):
                    _merke(x)
            except (Fern, LookupError):
                pass
        out.update(_titel.get(i) or {}, id=i)
    if not out.get('titel') and uri and (out['spielt'] or out['pause']):          # (started elsewhere: shown as it names itself)
        f = {k: unescape(v) for k, v in re.findall(r'<(?:dc|upnp|r):(title|creator|album|streamContent)[^>]*>([^<]*)<', meta)}
        n = f.get('streamContent') or f.get('title') or ''
        out.update(titel='Etwas anderes' if not n or re.search(r'\.(mp3|m3u|aac|flac)\b|[?&=]|^stream', n) else n[:120], interpret=(f.get('creator') or '')[:80])
    return out


# ---------------------------------------------------------------- a track's address for the speaker
SONOS = {'mp3': 'audio/mpeg', 'flac': 'audio/flac', 'm4a': 'audio/mp4', 'aac': 'audio/aac', 'ogg': 'audio/ogg', 'wav': 'audio/wav', 'wma': 'audio/x-ms-wma', 'aiff': 'audio/aiff'}


def _form(x):
    """(ending, its type, the original as it is?) the speaker plays the usual formats up to 48 kHz; anything else Jellyfin makes an MP3 of"""
    q = (x.get('MediaSources') or [{}])[0]
    c = str(q.get('Container') or '').split(',')[0].lower()
    c = {'mp4': 'm4a', 'oga': 'ogg', 'aif': 'aiff', 'mpeg': 'mp3'}.get(c, c)
    s = next((s for s in q.get('MediaStreams') or [] if s.get('Type') == 'Audio'), {})
    if c in SONOS and (s.get('SampleRate') or 0) <= 48000 and (s.get('Channels') or 2) <= 2 and not (c == 'ogg' and str(s.get('Codec')).lower() == 'opus'):
        return c, SONOS[c], True
    return 'mp3', 'audio/mpeg', False


def _jf_weg(i, endung, original):
    return '/Audio/%s/stream.%s?%s' % (i, endung, 'static=true' if original else urlencode(dict(audioCodec='mp3', audioBitRate=320000, audioChannels=2, audioSampleRate=44100, deviceId='vibefab-ton')))


def _offen(i, endung, original):
    """does Jellyfin give this track without a token? then the speaker asks it straight, and music goes on while vibeFab restarts"""
    if _direkt['ok'] is None or time.time() - _direkt['t'] > 3600:
        try:
            with urllib.request.urlopen(urllib.request.Request(_cfg()['jellyfin'].rstrip('/') + _jf_weg(i, endung, original), headers={'Range': 'bytes=0-1'}), timeout=6) as r:
                ok = r.status in (200, 206) and (r.headers.get('Content-Type') or '').startswith('audio/')
        except (urllib.error.URLError, OSError):
            ok = False
        _direkt.update(ok=ok, t=time.time())
    return _direkt['ok']


def _zeichen(i, endung, original):
    return hmac.new(_eigenes('siegel').encode(), ('ton/%s/%s/%d' % (i, endung, original)).encode(), hashlib.sha256).hexdigest()[:32]


def _adresse(x, basis):
    endung, typ, original = _form(x)
    if _offen(x['Id'], endung, original):
        return _cfg()['jellyfin'].rstrip('/') + _jf_weg(x['Id'], endung, original), typ
    return '%s/werkstatt/ton/%s/%d/%s/titel.%s' % (basis, x['Id'], original, _zeichen(x['Id'], endung, original), endung), typ


TON = re.compile(r'/werkstatt/ton/([0-9a-f]{32})/([01])/([0-9a-f]{32})/titel\.([a-z0-9]{2,4})')


def ton(h, pfad):
    """GET/HEAD of a signed track address: Jellyfin's answer passed on, piece by piece (the speaker asks with Range)"""
    m = TON.fullmatch(pfad)
    if not m or not hmac.compare_digest(m[3], _zeichen(m[1], m[4], int(m[2]))):
        return h._send(404, {'error': 'Unbekannt.'})
    kopf = {'Authorization': 'MediaBrowser Client="vibeFab", Device="Werkstatt", DeviceId="%s", Version="1", Token="%s"' % (_eigenes('geraet'), _konto().get('token') or '')}
    return durchreichen(h, _cfg()['jellyfin'].rstrip('/') + _jf_weg(m[1], m[4], bool(int(m[2]))), kopf, 'Jellyfin gibt den Titel nicht.')


def durchreichen(h, url, kopf, sonst):
    """a big file of another service in the home, passed on piece by piece with its Range answers"""
    if h.headers.get('Range'):
        kopf['Range'] = h.headers['Range']
    try:
        r = urllib.request.urlopen(urllib.request.Request(url, headers=kopf, method=h.command), timeout=20)
    except urllib.error.HTTPError as e:
        return h._send(e.code if e.code in (404, 416) else 502, {'error': sonst})
    except (urllib.error.URLError, OSError):
        return h._send(502, {'error': sonst})
    with r:
        h.send_response(r.status)
        for k in ('Content-Type', 'Content-Length', 'Content-Range', 'Accept-Ranges'):
            if r.headers.get(k):
                h.send_header(k, r.headers[k])
        if not r.headers.get('Content-Length'):
            h.send_header('Connection', 'close')
            h.close_connection = True
        h.end_headers()
        if h.command == 'HEAD':
            return None
        try:
            while True:
                b = r.read(65536)
                if not b:
                    return None
                h.wfile.write(b)
        except (BrokenPipeError, ConnectionResetError, TimeoutError):
            h.close_connection = True          # (skipped to the next one)
    return None


def _didl(x, uri, typ):
    n = lambda s: escape(str(s or ''), quote=True)
    t = _titel[x['Id']]
    s = round((x.get('RunTimeTicks') or 0) / 1e7)
    return ('<DIDL-Lite xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:upnp="urn:schemas-upnp-org:metadata-1-0/upnp/" xmlns:r="urn:schemas-rinconnetworks-com:metadata-1-0/" '
            'xmlns="urn:schemas-upnp-org:metadata-1-0/DIDL-Lite/"><item id="%s" parentID="-1" restricted="true"><dc:title>%s</dc:title><upnp:class>object.item.audioItem.musicTrack</upnp:class>'
            '<dc:creator>%s</dc:creator><upnp:album>%s</upnp:album>%s<res protocolInfo="http-get:*:%s:*" duration="%d:%02d:%02d">%s</res></item></DIDL-Lite>'
            % (x['Id'], n(t['titel']), n(t['interpret']), n(t['album']),
               '<upnp:albumArtURI>%s/Items/%s/Images/Primary?maxWidth=400</upnp:albumArtURI>' % (n(_cfg()['jellyfin'].rstrip('/')), t['bild']) if t['bild'] else '', typ, s // 3600, s // 60 % 60, s % 60, n(uri)))


def _anhaengen(stueck, basis):
    a = [(x, *_adresse(x, basis)) for x in stueck]
    _soap('AVTransport', 'AddMultipleURIsToQueue', [('UpdateID', 0), ('NumberOfURIs', len(a)), ('EnqueuedURIs', ' '.join(u for _, u, _ in a)),
                                                    ('EnqueuedURIsMetaData', ' '.join(_didl(x, u, t) for x, u, t in a)), ('ContainerURI', ''), ('ContainerMetaData', ''),
                                                    ('DesiredFirstTrackNumberEnqueued', 0), ('EnqueueAsNext', 0)], zeit=20)


def spiele(art, ident, mischen, ab, basis):
    """a fresh queue from this choice; the first tracks at once, the rest while it already plays"""
    if art not in ('alles', 'interpret', 'genre', 'album', 'titel') or (art != 'alles' and not ID.fullmatch(ident)):
        raise ValueError('Das gibt es nicht.')
    lieder = _lieder(art, ident, mischen)
    if not lieder:
        raise ValueError('Dazu gibt es keine Titel.')
    if len(_titel) > 6000:
        _titel.clear()
    for x in lieder:
        _merke(x)
    start = next((i for i, x in enumerate(lieder) if x['Id'] == ab), 0) if ab else 0
    if start:          # (from this track on, the ones before it at the end)
        lieder = lieder[start:] + lieder[:start]
    with _lock:
        _lauf['nr'] += 1
        nr = _lauf['nr']
        _lautsprecher()
        _soap('AVTransport', 'RemoveAllTracksFromQueue')
        _anhaengen(lieder[:8], basis)
        _soap('AVTransport', 'SetAVTransportURI', [('CurrentURI', 'x-rincon-queue:%s#0' % _box['uuid']), ('CurrentURIMetaData', '')])
        _soap('AVTransport', 'SetPlayMode', [('NewPlayMode', 'NORMAL')])
        _soap('AVTransport', 'Play', [('Speed', 1)])

    def rest():
        for i in range(8, len(lieder), 16):
            with _lock:
                if _lauf['nr'] != nr:
                    return
                try:
                    _anhaengen(lieder[i:i + 16], basis)
                except (Fern, ValueError) as e:
                    print('musik: Warteschlange ab %d: %s' % (i, e), flush=True)
                    return
    threading.Thread(target=rest, daemon=True).start()
    print('musik: %s%s, %d Titel' % (art, ' gemischt' if mischen else '', len(lieder)), flush=True)


# ---------------------------------------------------------------- the page
def stand():
    """the state behind the tile and the player bar"""
    cfg = _cfg()
    if not cfg.get('jellyfin') and not cfg.get('lautsprecher'):
        return None
    out = dict(verbunden=False, box=False)
    try:
        _nachsehen()
        k = _konto()
        out.update(verbunden=bool(k.get('token')), name=k.get('name') or '')
        if _code and not out['verbunden']:
            out.update(code=_code['code'], link=(cfg.get('web') or cfg['jellyfin'].rstrip('/') + '/web/') + '#/quickconnect?code=' + quote(_code['code']))
    except Fern as e:
        out['fehler'] = str(e)
    try:
        out.update(spieler(), box=True)
    except (Fern, ValueError) as e:
        out['fehler'] = str(e)
    return out


def kachel(g):
    """the tile Musik (werkstatt_geraete): the speaker straight, no Home Assistant needed"""
    s = stand()
    if not s or not s['box']:
        return dict(weg=True, text='Nicht erreichbar')
    return dict(weg=False, an=s['spielt'], laut=s['laut'] / 100, text='Läuft' if s['spielt'] else 'Pause' if s['pause'] else 'Aus',
                **({'titel': ' · '.join(x for x in (s.get('titel'), s.get('interpret')) if x)} if s.get('titel') and (s['spielt'] or s['pause']) else {}), bild=s.get('bild') if s['spielt'] or s['pause'] else None)


def tat(was, d):
    basis = str(_cfg().get('basis') or '').rstrip('/')          # (vibeFab's own address as the speaker reaches it)
    if was == 'verbinden':
        verbinden()
    elif was == 'trennen':
        k = _konto()
        if k.get('token'):
            try:
                _jf('/Sessions/Logout', art='POST')
            except (Fern, LookupError):
                pass
        _sichern({x: k[x] for x in ('geraet', 'siegel') if x in k})
        _merk.clear()
    elif was == 'spiele':
        spiele(str(d.get('art') or ''), str(d.get('id') or ''), bool(d.get('mischen')), str(d.get('ab') or ''), basis)
        time.sleep(.6)
    elif was == 'spiel':
        s = spieler()
        if s['spielt']:
            try:
                _soap('AVTransport', 'Pause')
            except ValueError:          # (a radio stream cannot pause)
                _soap('AVTransport', 'Stop')
        else:
            _soap('AVTransport', 'Play', [('Speed', 1)])
        time.sleep(.3)
    elif was in ('weiter', 'zurueck'):
        vor = spieler().get('titel')
        _soap('AVTransport', 'Next' if was == 'weiter' else 'Previous')
        for _ in range(9):          # (the speaker names the old track for a moment yet, and the page shows which one comes)
            time.sleep(.3)
            if spieler().get('titel') not in (vor, '', None):
                break
    elif was == 'laut':
        w = d.get('wert')
        if isinstance(w, bool) or not isinstance(w, (int, float)) or not 0 <= w <= 1:
            raise ValueError('Lautstärke: 0 bis 100 %.')
        _soap('RenderingControl', 'SetVolume', [('Channel', 'Master'), ('DesiredVolume', round(w * 100))])
    else:
        raise ValueError('Das gibt es hier nicht.')
    return stand()

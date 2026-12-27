"""vibeFab: real notifications on the owner's phone and iPad, also while the app is closed, for all notices and warnings about the X2D and Carvera. Web Push as the standards have it, with `cryptography` only:

  RFC 8291, 8188   the words are encrypted for this one device; the push service of its browser (Google's, Apple's) carries them and cannot read them
  RFC 8292         every order is signed with this server's own key (VAPID), made once and kept in DATA/push.json (600)

  sende(notice)            a notice of werkstatt_meldungen to every device that wants it; in a thread of its own, tried again when the service is busy
  stand(), tat(was, d)     a device signs on or off, chooses (Fräse, Drucker, nur Wichtiges), asks for a test

A device is the address its browser gave it. That address is as good as a key: it is never logged and never sent back to a page. A device whose
address is gone (404, 410) is forgotten. Only the known push services are ever called."""
import base64
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import struct
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import urlparse

try:
    import cryptography  # noqa: F401
except ImportError:          # (the server's own Python has none, the agent's environment in the same image has one, for the same Python. Only while it loads is that folder on the path, so nothing else of the agent's gets into the server)
    _ort = str(Path(os.environ.get('BOARD_GENERATOR_PYTHON') or '/opt/agent/bin/python').parents[1] / 'lib' / ('python%d.%d' % sys.version_info[:2]) / 'site-packages')
    sys.path.append(_ort)
    try:
        import cryptography.hazmat.primitives.ciphers.aead  # noqa: F401
    finally:
        sys.path.remove(_ort)

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

DATA = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt'
DATEI = DATA / 'push.json'
NAME = (os.environ.get('VIBE_PUBLIC_HOST') or '').strip()
DIENSTE = re.compile(r'fcm\.googleapis\.com|[\w-]+\.google\.com|[\w.-]+\.push\.apple\.com|updates\.push\.services\.mozilla\.com|[\w-]+\.notify\.windows\.com')
WAHL = ('fraese', 'drucker', 'wichtig')
FRIST = {'stopp': 86400, 'achtung': 43200, 'info': 14400}          # (s) how long the service keeps it for a phone that is off
NOCHMAL = (0, 20, 90, 600)          # (s) before each try
_lock = threading.RLock()


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()


def _roh(s):
    s = str(s or '')
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


# ---------------------------------------------------------------- what is kept: this server's key and the devices
def _lies():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    return dict(privat=d.get('privat') or '', abos=d.get('abos') if isinstance(d.get('abos'), dict) else {})


def _schreib(d):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = DATEI.with_name('push.%x.tmp' % threading.get_ident())
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, DATEI)


def _schluessel():
    """this server's own key; made at the first need, then always the same (a new one would make every device sign on again)"""
    with _lock:
        d = _lies()
        if not d['privat']:
            d['privat'] = _b64(ec.generate_private_key(ec.SECP256R1()).private_numbers().private_value.to_bytes(32, 'big'))
            _schreib(d)
        return ec.derive_private_key(int.from_bytes(_roh(d['privat']), 'big'), ec.SECP256R1())


def _punkt(schluessel):
    return schluessel.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)


# ---------------------------------------------------------------- the two standards
def _hmac(k, d):
    return hmac.new(k, d, hashlib.sha256).digest()


def verschluessle(klartext, p256dh, auth, salz=None, eigen=None):
    """RFC 8291: the body of a push message, one record of aes128gcm (RFC 8188). salz and eigen (a key used once) are only given by the test vector"""
    fremd, geheim = _roh(p256dh), _roh(auth)
    eigen, salz = eigen or ec.generate_private_key(ec.SECP256R1()), salz or secrets.token_bytes(16)
    ich = _punkt(eigen)
    ecdh = eigen.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), fremd))
    ikm = _hmac(_hmac(geheim, ecdh), b'WebPush: info\0' + fremd + ich + b'\1')
    prk = _hmac(salz, ikm)
    cek, nonce = _hmac(prk, b'Content-Encoding: aes128gcm\0\1')[:16], _hmac(prk, b'Content-Encoding: nonce\0\1')[:12]
    if len(klartext) > 3900:
        raise ValueError('Diese Nachricht ist zu lang.')
    return salz + struct.pack('>IB', 4096, len(ich)) + ich + AESGCM(cek).encrypt(nonce, klartext + b'\2', None)


def ausweis(endpunkt, jetzt=None):
    """RFC 8292: the Authorization header: who sends this, for this push service, valid for half a day"""
    u, k = urlparse(endpunkt), _schluessel()
    # (the contact the service may use is the address of this vibeFab, which signed the device on: no name, no mail address)
    wer = 'https://' + NAME if NAME else 'mailto:push@example.org'
    t = '.'.join(_b64(json.dumps(x, separators=(',', ':')).encode()) for x in ({'typ': 'JWT', 'alg': 'ES256'}, {'aud': '%s://%s' % (u.scheme, u.netloc), 'exp': int((jetzt or time.time()) + 43200), 'sub': wer}))
    r, s = decode_dss_signature(k.sign(t.encode(), ec.ECDSA(hashes.SHA256())))
    return 'vapid t=%s.%s, k=%s' % (t, _b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big')), _b64(_punkt(k)))


# ---------------------------------------------------------------- sending
def _post(endpunkt, kopf, rumpf):
    if kopie():
        raise RuntimeError('eine Kopie der Daten schickt nichts')
    u = urlparse(endpunkt)
    c = http.client.HTTPSConnection(u.hostname, timeout=15)
    try:
        c.request('POST', u.path + ('?' + u.query if u.query else ''), body=rumpf, headers=kopf)
        r = c.getresponse()
        r.read(4000)
        return r.status
    finally:
        c.close()


def _einmal(abo, daten, stufe, eilig, thema):
    """one try -> the service's answer: 2xx taken, 404 and 410 this device is gone, 429 and 5xx later"""
    rumpf = verschluessle(json.dumps(daten, ensure_ascii=False).encode('utf-8'), abo['p256dh'], abo['auth'])
    return _post(abo['endpunkt'], {'Authorization': ausweis(abo['endpunkt']), 'Content-Encoding': 'aes128gcm', 'Content-Type': 'application/octet-stream', 'TTL': str(FRIST.get(stufe, 14400)),
                                   'Urgency': 'high' if eilig else 'normal', 'Topic': _b64(hashlib.sha256(thema.encode()).digest())[:32]}, rumpf)          # (Topic: of two about the same matter still on their way, only the newer arrives)


def _weg(ident):
    with _lock:
        d = _lies()
        if d['abos'].pop(ident, None):
            _schreib(d)


def _liefern(ident, daten, stufe, eilig, thema, gilt):
    for warte in NOCHMAL:
        time.sleep(warte)
        abo = _lies()['abos'].get(ident)
        if not abo or (warte and gilt and not gilt()):          # (signed off, or the matter is settled meanwhile)
            return
        try:
            n = _einmal(abo, daten, stufe, eilig, thema)
        except (OSError, http.client.HTTPException) as e:
            n = type(e).__name__
        except Exception as e:
            print('push: %s: %s: %s' % (abo.get('geraet'), type(e).__name__, str(e)[:160]), flush=True)
            return
        print('push: %s: %s (%s)' % (abo.get('geraet'), n, daten.get('tag')), flush=True)
        if n in (404, 410):
            _weg(ident)
            return
        if isinstance(n, int) and n < 500 and n != 429:          # (taken, or refused for good)
            return


def nachricht(x):
    """what the lock screen gets of a notice: what, which piece, where a tap leads. Nothing else of it leaves this house"""
    import werkstatt_fraeser as FR          # (a bit in it is written out: there is nothing to draw on a lock screen)
    from werkstatt_englisch import t          # (in the language the user has chosen)
    return dict(titel=t(str(FR.worte(x.get('titel')) or 'vibeFab'))[:90], text=t(str(FR.worte(x.get('text')) or ''))[:180], ziel=str(x.get('ziel') or '/projects')[:900], tag=str(x.get('tag') or 'vibefab')[:80], stufe=x.get('stufe') or 'info',
                t=round(x.get('t') or time.time()), **(dict(bild=str(x['foto'])[:300]) if x.get('foto') else {}))


def will(abo, x):
    return bool(abo.get(x.get('maschine') or 'drucker', True)) and not (abo.get('wichtig') and (x.get('stufe') or 'info') == 'info')


def kopie():
    """a copy of the data in the system's temporary folder is a test: it knows the real devices, and must never reach them (made-up notices once did)"""
    return Path(tempfile.gettempdir()).resolve() in DATA.resolve().parents


def sende(x, gilt=None):
    """x: a notice {maschine, stufe, titel, text, ziel, tag, eilig}; gilt() says before a later try whether it still stands"""
    if kopie():
        print('push: nur eine Kopie der Daten, nichts geschickt (%s)' % x.get('tag'), flush=True)
        return
    try:
        abos = _lies()['abos']
        for i in list(abos):          # (what goes to the phones is chosen in one place for all of them: werkstatt_kanaele)
            threading.Thread(target=_liefern, args=(i, nachricht(x), x.get('stufe') or 'info', bool(x.get('eilig')) or x.get('stufe') in ('stopp', 'achtung'), str(x.get('tag') or ''), gilt), name='push', daemon=True).start()
    except Exception as e:          # (a notice stands on the start page in any case)
        print('push: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)


# ---------------------------------------------------------------- the devices
def _ident(endpunkt):
    return hashlib.sha256(str(endpunkt or '').encode()).hexdigest()[:20]


def _pruefe(a):
    a = a if isinstance(a, dict) else {}
    e, k = str(a.get('endpoint') or ''), a.get('keys') if isinstance(a.get('keys'), dict) else {}
    u = urlparse(e)
    if u.scheme != 'https' or u.netloc != (u.hostname or '') or not DIENSTE.fullmatch(u.hostname or '') or len(e) > 1200:
        raise ValueError('Dieser Browser gibt keine brauchbare Adresse für Nachrichten.')
    try:
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _roh(k.get('p256dh')))
        ok = len(_roh(k.get('auth'))) == 16
    except ValueError:
        ok = False
    if not ok:
        raise ValueError('Dieser Browser gibt keinen brauchbaren Schlüssel für Nachrichten.')
    return dict(endpunkt=e, p256dh=str(k['p256dh']), auth=str(k['auth']))


def stand(endpunkt=None):
    a = _lies()['abos'].get(_ident(endpunkt)) if endpunkt else None
    return dict(schluessel=_b64(_punkt(_schluessel())), an=bool(a), **{w: bool(a.get(w)) if a else w != 'wichtig' for w in WAHL})


def tat(was, d):
    e = str((d.get('abo') or {}).get('endpoint') if isinstance(d.get('abo'), dict) else d.get('endpunkt') or '')
    i = _ident(e)
    with _lock:
        s = _lies()
        a = s['abos'].get(i)
        if was == 'an':
            neu = _pruefe(d.get('abo'))
            s['abos'][i] = {**{w: w != 'wichtig' for w in WAHL}, **(a or {}), **neu, 'geraet': re.sub(r'[^\w .-]', '', str(d.get('geraet') or 'Gerät'))[:30], 't': (a or {}).get('t') or round(time.time())}
            if len(s['abos']) > 12:          # (old ones of a browser set up anew; the oldest goes)
                s['abos'].pop(min(s['abos'], key=lambda k: s['abos'][k].get('t') or 0))
            _schreib(s)
        elif was == 'aus':
            _weg(i)
        elif was == 'wahl':
            if not a:
                raise ValueError('Dieses Gerät ist nicht angemeldet.')
            a.update({w: d[w] for w in WAHL if isinstance(d.get(w), bool)})
            _schreib(s)
        elif was not in ('da', 'test'):
            raise ValueError('Das gibt es hier nicht.')
    if was == 'test':
        if not a:
            raise ValueError('Dieses Gerät ist nicht angemeldet.')
        try:
            n = _einmal(a, nachricht(dict(titel='vibeFab', text='So kommen Meldungen von Fräse und Drucker an.', ziel='/projects', tag='test')), 'info', True, 'test')
        except (OSError, http.client.HTTPException) as x:
            raise ValueError('Der Nachrichtendienst ist gerade nicht erreichbar.') from x
        print('push: Test an %s: %d' % (a.get('geraet'), n), flush=True)
        if n in (404, 410):
            _weg(i)
            raise ValueError('Dieses Gerät ist nicht mehr angemeldet. Schalt es hier einmal aus und wieder ein.')
        if n >= 300:
            raise ValueError('Der Nachrichtendienst lehnt ab (%d).' % n)
    return stand(e)

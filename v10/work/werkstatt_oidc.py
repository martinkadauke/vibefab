"""vibeFab: a device pairs itself by signing in with the home's own login (OpenID Connect: Authelia, Authentik, Keycloak and the like), from anywhere,
instead of once at home. Only in server mode, through the https name (VIBE_PUBLIC_HOST); the home network's way in (/heim) stays as it is.

Settings, in the environment:
  VIBE_OIDC_ISSUER      the login's address, as its /.well-known/openid-configuration names it, for example https://auth.example.org
  VIBE_OIDC_CLIENT_ID   this vibeFab's name there
  VIBE_OIDC_ALLOWED     who may come in, comma separated: e-mail addresses, user names, group:<name>. Without it nobody comes in this way.
  The client secret:    the file oidc_client_secret in VIBE_GEHEIM (read only here, never put into the environment of what vibeFab starts),
                        or VIBE_OIDC_CLIENT_SECRET
The login sends the browser back to https://<VIBE_PUBLIC_HOST>/oidc/callback: enter that address there.

How it is safe: the code flow with PKCE (S256), a state and a nonce, and the state is also bound to the browser by a cookie, so nobody can hand
somebody else a sign-in of theirs. The ID token comes straight from the login's token endpoint, over https, for this client's secret: its signature
is not checked (OpenID Connect Core 1.0, 3.1.3.7, 6), its issuer, audience, expiry and nonce are. What the login says about the user comes from the
ID token and its userinfo endpoint (some logins name the groups only there); both must be about the same user."""
import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

RUECKWEG = '/oidc/callback'          # (the path the login sends the browser back to)
KEKS = 'vibe_oidc'          # (the cookie that binds a sign-in to the browser that began it)
DAUER = 600          # (a sign-in begun is good for 10 minutes)
_LAEUFT = {}          # state -> what the sign-in needs at its end
_SCHLOSS = threading.Lock()
_ADRESSEN = {}          # (the login's own addresses, from its discovery document, for an hour)


class Abgelehnt(Exception):
    """a sign-in that does not let the device in; the text is for the log (no code, no token in it)"""


def einstellungen():
    """(issuer, client id, who may) as set; empty when not set"""
    aussteller = (os.environ.get('VIBE_OIDC_ISSUER') or '').strip().rstrip('/')
    kunde = (os.environ.get('VIBE_OIDC_CLIENT_ID') or '').strip()
    wer = [x.strip() for x in (os.environ.get('VIBE_OIDC_ALLOWED') or '').split(',') if x.strip()]
    return aussteller, kunde, wer


def _geheimnis():
    try:
        with open(os.path.join(os.environ.get('VIBE_GEHEIM') or '/geheim', 'oidc_client_secret'), encoding='utf-8') as f:
            g = f.read().strip()
        if g: return g
    except OSError:
        pass
    return (os.environ.get('VIBE_OIDC_CLIENT_SECRET') or '').strip()


def _sicher(adresse):
    """https, or plain http to this computer itself (a login on the same machine, and the tests)"""
    u = urllib.parse.urlparse(adresse or '')
    return u.scheme == 'https' and bool(u.hostname) or (u.scheme == 'http' and u.hostname in ('127.0.0.1', 'localhost', '::1'))


def an(public_host):
    """is signing in set up? It needs the https name, the issuer, the client and who may"""
    aussteller, kunde, wer = einstellungen()
    return bool(public_host and aussteller and kunde and wer and _sicher(aussteller) and _geheimnis())


class _Geradeaus(urllib.request.HTTPRedirectHandler):
    """no redirects: the request carries the client's secret or a user's token, and those go to the address the login has named and nowhere else"""
    def redirect_request(self, *a, **k):
        return None


_OEFFNER = urllib.request.build_opener(_Geradeaus)


def _holen(adresse, daten=None, kopf=None):
    """JSON from the login: GET, or POST of a form; https only (_sicher); at most 1 MB, 10 s"""
    if not _sicher(adresse):
        raise Abgelehnt('not https: %s' % urllib.parse.urlparse(adresse or '').netloc)
    anfrage = urllib.request.Request(adresse, data=urllib.parse.urlencode(daten).encode() if daten is not None else None,
                                     headers=dict({'Accept': 'application/json', 'User-Agent': 'vibeFab'}, **(kopf or {})))
    try:
        with _OEFFNER.open(anfrage, timeout=10) as a:
            roh = a.read(1 << 20)
    except urllib.error.HTTPError as e:
        raise Abgelehnt('%s answered %d' % (urllib.parse.urlparse(adresse).path, e.code))
    except (OSError, ValueError) as e:
        raise Abgelehnt('%s: %s' % (urllib.parse.urlparse(adresse).netloc, type(e).__name__))
    try:
        return json.loads(roh)
    except ValueError:
        raise Abgelehnt('%s: no JSON' % urllib.parse.urlparse(adresse).path)


def _adressen():
    """the login's discovery document; its issuer must be the one set"""
    aussteller = einstellungen()[0]
    d = _ADRESSEN.get(aussteller)
    if d and d[0] > time.time():
        return d[1]
    doc = _holen(aussteller + '/.well-known/openid-configuration')
    if not isinstance(doc, dict) or str(doc.get('issuer') or '').rstrip('/') != aussteller:
        raise Abgelehnt('the discovery document names another issuer')
    for k in ('authorization_endpoint', 'token_endpoint'):
        if not _sicher(doc.get(k)):
            raise Abgelehnt('no https %s' % k)
    _ADRESSEN[aussteller] = (time.time() + 3600, doc)
    return doc


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()


def anfang(public_host, weiter):
    """a sign-in begins -> (the login's address to send the browser to, the value of the cookie KEKS)"""
    aussteller, kunde, wer = einstellungen()
    doc = _adressen()
    zustand, einmal, pruef = secrets.token_urlsafe(24), secrets.token_urlsafe(24), secrets.token_urlsafe(48)
    jetzt = time.time()
    with _SCHLOSS:
        for k in [k for k, v in _LAEUFT.items() if v['bis'] < jetzt]:
            del _LAEUFT[k]
        while len(_LAEUFT) >= 100:          # (somebody who only begins: the oldest go)
            del _LAEUFT[min(_LAEUFT, key=lambda k: _LAEUFT[k]['bis'])]
        _LAEUFT[zustand] = dict(pruef=pruef, einmal=einmal, weiter=weiter, bis=jetzt + DAUER)
    umfang = 'openid profile email' + (' groups' if any(w.startswith('group:') for w in wer) else '')
    frage = urllib.parse.urlencode(dict(response_type='code', client_id=kunde, redirect_uri='https://%s%s' % (public_host, RUECKWEG), scope=umfang,
                                        state=zustand, nonce=einmal, code_challenge=_b64(hashlib.sha256(pruef.encode()).digest()), code_challenge_method='S256'))
    ziel = doc['authorization_endpoint']
    return ziel + ('&' if '?' in ziel else '?') + frage, zustand


def _inhalt(jwt):
    """the claims of a JWT (its middle part)"""
    try:
        teil = jwt.split('.')[1]
        d = json.loads(base64.urlsafe_b64decode(teil + '=' * (-len(teil) % 4)))
    except (IndexError, ValueError, AttributeError):
        raise Abgelehnt('the ID token cannot be read')
    if not isinstance(d, dict):
        raise Abgelehnt('the ID token cannot be read')
    return d


def darf(angaben, wer):
    """is the user one of VIBE_OIDC_ALLOWED? Names: the e-mail address (unless the login says it is not verified), the user name, the subject"""
    namen = {str(angaben.get('preferred_username') or '').lower(), str(angaben.get('sub') or '')}
    if angaben.get('email') and str(angaben.get('email_verified')).lower() != 'false':          # (some logins send it as a word)
        namen.add(str(angaben['email']).lower())
    gruppen = angaben.get('groups') if isinstance(angaben.get('groups'), list) else []
    namen.discard('')
    for w in wer:
        if w.startswith('group:'):
            if w[6:] in gruppen: return True
        elif w.lower() in namen or w in namen:
            return True
    return False


def ende(public_host, frage, keks):
    """the login sent the browser back -> (who signed in, as a short name; where to go on); Abgelehnt when this does not let the device in"""
    aussteller, kunde, wer = einstellungen()
    zustand = (frage.get('state') or [''])[0]
    with _SCHLOSS:
        lauf = _LAEUFT.pop(zustand, None) if zustand else None          # (one use)
    if not lauf or lauf['bis'] < time.time():
        raise Abgelehnt('no sign-in begun with this state, or it expired')
    if not keks or not hmac.compare_digest(keks, zustand):
        raise Abgelehnt('this sign-in was begun in another browser')
    if frage.get('error'):
        raise Abgelehnt('the login said: %s' % str(frage['error'][0])[:60])
    code = (frage.get('code') or [''])[0]
    if not code:
        raise Abgelehnt('no code')
    doc = _adressen()
    zurueck = 'https://%s%s' % (public_host, RUECKWEG)
    wer_ich = base64.b64encode(('%s:%s' % (urllib.parse.quote(kunde, safe=''), urllib.parse.quote(_geheimnis(), safe=''))).encode()).decode()
    marken = _holen(doc['token_endpoint'], dict(grant_type='authorization_code', code=code, redirect_uri=zurueck, code_verifier=lauf['pruef']),
                    {'Authorization': 'Basic ' + wer_ich})
    if not isinstance(marken, dict) or not marken.get('id_token'):
        raise Abgelehnt('the token endpoint gave no ID token')
    angaben = _inhalt(marken['id_token'])
    zielgruppe = angaben.get('aud') if isinstance(angaben.get('aud'), list) else [angaben.get('aud')]
    if str(angaben.get('iss') or '').rstrip('/') != aussteller:
        raise Abgelehnt('the ID token is from another issuer')
    if kunde not in zielgruppe or (len(zielgruppe) > 1 and angaben.get('azp') != kunde):
        raise Abgelehnt('the ID token is for another client')
    if not isinstance(angaben.get('exp'), (int, float)) or angaben['exp'] < time.time() - 30:
        raise Abgelehnt('the ID token has expired')
    if not hmac.compare_digest(str(angaben.get('nonce') or ''), lauf['einmal']):
        raise Abgelehnt('the ID token has another nonce')
    if doc.get('userinfo_endpoint') and marken.get('access_token') and str(marken.get('token_type') or '').lower() == 'bearer':
        mehr = _holen(doc['userinfo_endpoint'], kopf={'Authorization': 'Bearer ' + marken['access_token']})
        if not isinstance(mehr, dict) or mehr.get('sub') != angaben.get('sub'):
            raise Abgelehnt('userinfo is about another user')
        angaben = dict(mehr, **{k: v for k, v in angaben.items() if v not in (None, '', [])})
    if not darf(angaben, wer):
        raise Abgelehnt('%s is not in VIBE_OIDC_ALLOWED' % str(angaben.get('preferred_username') or angaben.get('email') or angaben.get('sub'))[:60])
    name = str(angaben.get('preferred_username') or angaben.get('email') or angaben.get('sub'))[:40]
    return name, lauf['weiter']

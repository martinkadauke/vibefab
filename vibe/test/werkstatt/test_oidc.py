"""Signing in with the home's own login (werkstatt_oidc) pairs a device, with a stand-in for the login on this computer: the way there and back, PKCE,
the client's secret; every way it must not let a device in (another browser, a state used twice, another nonce, issuer or client, an expired token,
somebody not allowed, userinfo about somebody else, the login saying no); and what the server does with it: only a page load through the https name
is sent to sign in, the callback pairs the browser, and nothing loops"""
import base64
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HOST = 'werkstatt.example.org'
os.environ['VIBE_SERVER_MODE'] = '1'
os.environ['VIBE_PUBLIC_HOST'] = HOST
os.environ['VIBE_GEHEIM'] = tempfile.mkdtemp()
for k in ('VIBE_OIDC_ISSUER', 'VIBE_OIDC_CLIENT_ID', 'VIBE_OIDC_ALLOWED', 'VIBE_OIDC_CLIENT_SECRET'):
    os.environ.pop(k, None)
sys.path.insert(0, os.environ.get('VIBE_WORK') or str(Path(__file__).resolve().parents[3] / 'v10' / 'work'))
import common as W
import serve as S
import werkstatt_oidc as O

KUNDE, GEHEIM = 'vibefab', 'geheim-' + 'x' * 20
ZURUECK = 'https://%s/oidc/callback' % HOST


def b64(d):
    return base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b'=').decode()


class Login:
    """the stand-in: discovery, a code for what /authorize was asked, the token endpoint, userinfo; what the next token says can be changed"""
    def __init__(self):
        self.codes, self.anders, self.info, self.woanders = {}, {}, {}, False
        login = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def antwort(self, code, d):
                b = json.dumps(d).encode(); self.send_response(code); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)

            def do_GET(self):
                u = urlparse(self.path)
                if u.path == '/.well-known/openid-configuration':
                    return self.antwort(200, dict(issuer=login.iss, authorization_endpoint=login.iss + '/authorize', token_endpoint=login.iss + '/token', userinfo_endpoint=login.iss + '/userinfo'))
                if u.path == '/userinfo':
                    if self.headers.get('Authorization') != 'Bearer zugang-1': return self.antwort(401, {})
                    return self.antwort(200, dict(dict(sub='u-1', preferred_username='anna', email='Anna@Example.org', email_verified=True, groups=['werkstatt']), **login.info))
                self.antwort(404, {})

            def do_POST(self):
                f = parse_qs(self.rfile.read(int(self.headers['Content-Length'])).decode())
                if login.woanders:          # (a login that sends the secret on to somebody else)
                    self.send_response(302); self.send_header('Location', login.iss + '/fremd'); self.send_header('Content-Length', '0'); self.end_headers(); return
                if self.headers.get('Authorization') != 'Basic ' + base64.b64encode(('%s:%s' % (KUNDE, GEHEIM)).encode()).decode(): return self.antwort(401, dict(error='invalid_client'))
                c = login.codes.pop(f.get('code', [''])[0], None)
                if not c or f.get('redirect_uri') != [ZURUECK] or f.get('grant_type') != ['authorization_code']: return self.antwort(400, dict(error='invalid_grant'))
                pruef = base64.urlsafe_b64encode(hashlib.sha256(f['code_verifier'][0].encode()).digest()).rstrip(b'=').decode()
                if pruef != c['code_challenge']: return self.antwort(400, dict(error='invalid_grant', why='pkce'))
                angaben = dict(dict(iss=login.iss, aud=KUNDE, sub='u-1', exp=time.time() + 300, iat=time.time(), nonce=c['nonce']), **login.anders)
                self.antwort(200, dict(id_token='%s.%s.unterschrift' % (b64(dict(alg='RS256')), b64(angaben)), access_token='zugang-1', token_type='Bearer'))

        self.srv = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.iss = 'http://127.0.0.1:%d' % self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def anmelden(self, adresse):
        """what the login does when the user signs in: a code for this request, and the way back"""
        u = urlparse(adresse); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        assert u.path == '/authorize' and q['client_id'] == KUNDE and q['redirect_uri'] == ZURUECK and q['response_type'] == 'code' and q['code_challenge_method'] == 'S256', q
        code = 'code-%d' % len(self.codes); self.codes[code] = q
        return {'state': [q['state']], 'code': [code]}, q


L = Login()


def einrichten(**mehr):
    os.environ.update(dict(VIBE_OIDC_ISSUER=L.iss, VIBE_OIDC_CLIENT_ID=KUNDE, VIBE_OIDC_ALLOWED='group:werkstatt'), **mehr)


def abgelehnt(f, *a):
    try:
        f(*a)
    except O.Abgelehnt as e:
        return str(e)
    raise AssertionError('let in: %r' % (a,))


def runde(**anders):
    """one sign-in through the module, with the next token saying `anders` -> (frage, keks)"""
    L.anders = anders
    adresse, keks = O.anfang(HOST, '/projects')
    frage, q = L.anmelden(adresse)
    return frage, keks, q


if __name__ == '__main__':
    # not set up: nothing happens
    assert not O.an(HOST)
    einrichten()
    assert not O.an(HOST), 'no secret yet'
    Path(os.environ['VIBE_GEHEIM'], 'oidc_client_secret').write_text(GEHEIM + '\n')
    assert O.an(HOST) and not O.an('')
    os.environ['VIBE_OIDC_ALLOWED'] = ''; assert not O.an(HOST); einrichten()
    os.environ['VIBE_OIDC_ISSUER'] = 'http://auth.example.org'; assert not O.an(HOST), 'plain http to another computer'; einrichten()

    # the way there and back
    frage, keks, q = runde()
    assert 'groups' in q['scope'].split() and q['state'] == keks and len(q['nonce']) >= 30
    assert O.ende(HOST, frage, keks) == ('anna', '/projects')
    assert 'no sign-in begun' in abgelehnt(O.ende, HOST, frage, keks), 'a state used twice'

    # every way it must not let a device in
    frage, keks, _ = runde(); assert 'another browser' in abgelehnt(O.ende, HOST, frage, 'x' * len(keks))
    frage, keks, _ = runde(); assert 'another browser' in abgelehnt(O.ende, HOST, frage, '')
    frage, keks, _ = runde(nonce='fremd'); assert 'nonce' in abgelehnt(O.ende, HOST, frage, keks)
    frage, keks, _ = runde(iss='https://evil.example'); assert 'issuer' in abgelehnt(O.ende, HOST, frage, keks)
    frage, keks, _ = runde(aud='anderer'); assert 'client' in abgelehnt(O.ende, HOST, frage, keks)
    frage, keks, _ = runde(aud=[KUNDE, 'anderer']); assert 'client' in abgelehnt(O.ende, HOST, frage, keks), 'several audiences, no azp'
    frage, keks, _ = runde(aud=[KUNDE, 'anderer'], azp=KUNDE); assert O.ende(HOST, frage, keks)[0] == 'anna'
    frage, keks, _ = runde(exp=time.time() - 120); assert 'expired' in abgelehnt(O.ende, HOST, frage, keks)
    frage, keks, _ = runde(); frage['error'] = ['access_denied']; assert 'access_denied' in abgelehnt(O.ende, HOST, frage, keks)
    frage, keks, _ = runde(); frage['code'] = ['erfunden']; assert '400' in abgelehnt(O.ende, HOST, frage, keks)
    L.info = dict(sub='u-2'); frage, keks, _ = runde(); assert 'another user' in abgelehnt(O.ende, HOST, frage, keks); L.info = {}
    L.info = dict(groups=['gast']); frage, keks, _ = runde(); assert 'not in VIBE_OIDC_ALLOWED' in abgelehnt(O.ende, HOST, frage, keks); L.info = {}
    Path(os.environ['VIBE_GEHEIM'], 'oidc_client_secret').write_text('falsch')
    frage, keks, _ = runde(); assert '401' in abgelehnt(O.ende, HOST, frage, keks)
    Path(os.environ['VIBE_GEHEIM'], 'oidc_client_secret').write_text(GEHEIM)

    L.woanders = True; frage, keks, _ = runde(); assert '302' in abgelehnt(O.ende, HOST, frage, keks), 'the secret is not carried on'; L.woanders = False

    # who may: e-mail (not when the login says it is not verified), user name, group; nothing else
    a = dict(sub='u-1', preferred_username='anna', email='Anna@Example.org', groups=['werkstatt'])
    assert O.darf(a, ['anna@example.org']) and O.darf(a, ['ANNA']) and O.darf(a, ['group:werkstatt']) and O.darf(a, ['u-1'])
    assert not O.darf(a, ['group:Werkstatt']) and not O.darf(a, ['bob', 'group:gast']) and not O.darf(dict(a, email_verified=False), ['anna@example.org']) and not O.darf(dict(a, email_verified='false'), ['anna@example.org']) and O.darf(dict(a, email_verified='true'), ['anna@example.org'])
    assert not O.darf(dict(sub='', preferred_username=''), ['']) and not O.darf(dict(groups='werkstatt'), ['group:werkstatt'])

    # the server: only a page load through the https name, on a device not paired, is sent to sign in
    os.environ['VIBE_OIDC_ALLOWED'] = 'anna'

    class Kopf(dict):
        pass

    class H(S.Handler):
        def __init__(self, pfad, host=HOST, befehl='GET', **kopf):
            self.headers = Kopf(dict({'Host': host, 'Sec-Fetch-Mode': 'navigate', 'Sec-Fetch-Dest': 'document', 'User-Agent': 'Mozilla/5.0 (iPhone) Safari/604.1'}, **kopf))
            self.path, self.command, self.client_address = pfad, befehl, ('10.42.0.7', 5000)
            self.server = type('X', (), dict(server_address=('0.0.0.0', 8765), lan=True))()
            self.gesendet = []

        def _send(self, code, body, ctype='application/json', extra=None, cache='no-store'):
            self.gesendet.append((code, body, extra or {}))

    h = H('/p/regal/?x=1'); h._notpaired(); code, _, extra = h.gesendet[0]
    assert code == 303 and extra['Location'].startswith(L.iss + '/authorize?'), h.gesendet
    keks = extra['Set-Cookie'].split(';')[0].split('=', 1)[1]
    assert extra['Set-Cookie'].endswith('; Path=/oidc; Max-Age=600; HttpOnly; Secure; SameSite=Lax')
    for k in (dict(**{'Sec-Fetch-Mode': 'cors', 'Sec-Fetch-Dest': 'empty'}), dict(Referer='https://%s/oidc/callback?state=x' % HOST)):
        assert H('/projects', **k)._oidc_weg() is None, k
    assert H('/projects', host='192.168.178.20:8765')._oidc_weg() is None, 'straight to the listener: the way at home'
    h = H('/api/state'); h._notpaired(); assert h.gesendet[0][0] == 403

    # the callback pairs this browser and opens the page it asked for
    frage, _ = L.anmelden(extra['Location'])
    vorher = len(W._devs()['devices'])
    h = H('/oidc/callback?state=%s&code=%s' % (frage['state'][0], frage['code'][0]), Cookie='%s=%s' % (O.KEKS, keks))
    h._oidc_zurueck(urlparse(h.path)); code, body, extra = h.gesendet[0]
    assert code == 200 and extra['Set-Cookie'].startswith(W.DEV_COOKIE + '=') and 'url=/p/regal/?x=1' in body, h.gesendet
    neu = W._devs()['devices'][vorher:]
    assert len(neu) == 1 and neu[0]['name'] == 'iPhone · Safari · anna', neu
    assert W.device_of(extra['Set-Cookie'].split(';')[0].split('=', 1)[1])['id'] == neu[0]['id']
    h = H(h.path, Cookie='%s=%s' % (O.KEKS, keks)); h._oidc_zurueck(urlparse(h.path)); assert h.gesendet[0][0] == 403, 'the same callback again'
    assert len(W._devs()['devices']) == vorher + 1
    print('ALLES GUT')

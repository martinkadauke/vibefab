"""Who may enter, and that the user's own phone is not treated as a stranger when opening. The real server on its own port with a COPY of the data; 127.0.0.1 simulates the route via https (NPM), 127.0.0.2 a device on the home network. Invoked like probelauf.py."""
import http.client
import os
import re
import sys
import threading
from urllib.parse import parse_qs, urlsplit

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
os.environ.update(VIBE_SERVER_MODE='1', VIBE_PUBLIC_HOST='ve.test', VIBE_PROXY_IPS='127.0.0.1', VIBE_HEIMNETZE='127.0.0.2/32', BOARD_LAN_ADDRESS='127.0.0.1')
sys.path.insert(0, os.environ['VIBE_WORK'])
import serve as S

W = S.W
srv = S.ThreadingHTTPServer(('127.0.0.1', 0), S.LanHandler)
srv.daemon_threads, srv.lan, PORT = True, True, srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
W.HOME_IP = '127.0.0.1'


def ist(name, a, b):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name)


def ruf(weg, direkt=False, art='GET', host=None, keks='', mode='navigate', dest='empty', site='cross-site', **k):
    c = http.client.HTTPConnection('127.0.0.1', PORT, timeout=60, source_address=('127.0.0.2' if direkt else '127.0.0.1', 0))
    h = {'Host': host or ('127.0.0.1:%d' % PORT if direkt else 've.test'), 'User-Agent': 'Mozilla/5.0 (Linux; Android 16) Chrome/156.0', 'Accept': 'text/html'}
    if not direkt:
        h.update({'X-Real-IP': '192.168.178.114', 'X-Forwarded-For': '192.168.178.114', 'X-Forwarded-Proto': 'https'})
    h.update({'Sec-Fetch-Mode': mode, 'Sec-Fetch-Dest': dest, 'Sec-Fetch-Site': site})
    h.update({'Cookie': keks} if keks else {}, **k)
    c.request(art, weg, headers=h)
    r = c.getresponse()
    return r.status, dict(r.getheaders()), r.read().decode('utf-8', 'replace') if r.getheader('Content-Encoding') != 'gzip' else ''


vorher = len(W.devices())
fremd = lambda r: 'kenne ich noch nicht' in r[2]
# ---------------------------------------------------------------- ohne Erkennungszeichen, zu Hause
r = ruf('/projects')
ist('über den Startbildschirm geöffnet: erst nach Hause fragen, nicht abweisen', (r[0], fremd(r)), (303, False))
ziel = r[1]['Location']
ist('auf der eigenen Adresse im Heimnetz', ziel, 'http://127.0.0.1:%d/heim?weiter=%%2Fprojects' % PORT)
r = ruf(ziel.split(str(PORT))[1], direkt=True)
u = urlsplit(r[1]['Location'])
ist('von dort mit einem Einmalcode zurück', (r[0], u.scheme, u.netloc, u.path, parse_qs(u.query)['weiter']), (303, 'https', 've.test', '/heim', ['/projects']))
r = ruf(u.path + '?' + u.query)
keks = r[1]['Set-Cookie']
ist('erkannt', (r[0], len(W.devices()) - vorher), (200, 1))
ist('mit einem Zeichen, das auch beim Öffnen von außen mitkommt', sorted(x.strip() for x in keks.split(';')[1:]), sorted(['Path=/', 'Max-Age=34560000', 'HttpOnly', 'Secure', 'SameSite=Lax']))
wert = keks.split(';')[0]
r = ruf(u.path + '?' + u.query)
ist('der Code gilt nur einmal', (r[0], 'Set-Cookie' in r[1]), (403, False))
# ---------------------------------------------------------------- mit ihm
r = ruf('/projects', keks=wert)
ist('danach geht jede Seite', (r[0], fremd(r)), (200, False))
ist('und das Zeichen wird dabei erneuert, dasselbe', r[1].get('Set-Cookie'), keks)
ist('kein weiteres Gerät', len(W.devices()) - vorher, 1)
ist('Abfragen der Seite setzen nichts', 'Set-Cookie' in ruf('/projects/list', keks=wert, mode='cors', site='same-origin')[1], False)
# ---------------------------------------------------------------- was draußen bleibt
falsch = 'fb_device=' + 'x' * 43
ist('ein falsches Zeichen ist keins', ruf('/projects', keks=falsch)[0], 303)
r = ruf('/projects', keks=falsch, mode='cors')
ist('kein Umweg für Abfragen', (r[0], fremd(r)), (403, True))
ist('auch nicht in einem fremden Rahmen', ruf('/projects', dest='iframe')[0], 403)
r = ruf('/projects', Referer='https://ve.test/heim?code=x', site='same-origin')
ist('nie im Kreis', (r[0], fremd(r)), (403, True))
ist('die Schnittstelle bleibt zu', ruf('/api/state', mode='cors')[0], 403)
ist('fremder Name: keine Seite', ruf('/projects', host='boese.test', keks=wert)[0] in (303, 403), True)
ist('eine fremde Seite darf mit dem Zeichen nichts ändern', ruf('/projects/archive', art='POST', keks=wert, mode='cors', Origin='https://boese.test', **{'Content-Type': 'application/json', 'Content-Length': '0'})[0], 403)
ist('auch nicht ohne den Schlüssel der Seite', ruf('/projects/archive', art='POST', keks=wert, mode='cors', Origin='https://ve.test', **{'Content-Type': 'application/json', 'Content-Length': '0'})[0] in (400, 403), True)
r = ruf('/projects', direkt=True)
ist('im Heimnetz direkt: ohne Zeichen, und es wird keins gesetzt', (r[0], 'Set-Cookie' in r[1]), (200, False))
W.revoke([x for x in W.devices()][-1]['id'])
r = ruf('/projects', keks=wert)
ist('entfernt heißt entfernt', (r[0], 'Set-Cookie' in r[1]), (303, False))
print('\nalles gut')

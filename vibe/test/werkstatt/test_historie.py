"""Bringing in the whole print history (werkstatt_historie), against stand-ins for Bambu's service and for a printer with Klipper: signing in by code, page by page, pictures, nothing twice, the spools untouched, nothing of the access kept"""
import contextlib
import io
import json
import os
import struct
import sys
import threading
import time
import zlib
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

os.environ['VIBE_HISTORIE_TEST'] = '1'
sys.path.insert(0, os.environ.get('VIBE_WORK') or str(Path(__file__).resolve().parents[3] / 'v10' / 'work'))
import werkstatt_ablage as ABLAGE

assert not str(ABLAGE.WERK).startswith('/data/'), 'only on a copy'
import tempfile

nas = Path(tempfile.mkdtemp())
import werkstatt_archiv as A
import werkstatt_archivkorb as K
import werkstatt_drucker as DR
import werkstatt_historie as H

ABLAGE.NAS = A.V.NAS = nas
(nas / '3DPrint/history').mkdir(parents=True)
(nas / 'Projects').mkdir()
K.DATEI.unlink(missing_ok=True)
A.EIGEN.unlink(missing_ok=True)
A.INDEX.unlink(missing_ok=True)
H.DATEI.unlink(missing_ok=True)
teil = lambda k, d: struct.pack('>I', len(d)) + k + d + struct.pack('>I', zlib.crc32(k + d))
PNG = b'\x89PNG\r\n\x1a\n' + teil(b'IHDR', struct.pack('>IIBBBBB', 40, 40, 8, 2, 0, 0, 0)) + teil(b'IDAT', zlib.compress((b'\0' + b'\x2f\x9e\x58' * 40) * 40)) + teil(b'IEND', b'')
MAIL, TOKEN, T0 = 'jemand@example.org', 'geheim-' + 'x' * 30, 1700000000
iso = lambda t: datetime.fromtimestamp(t, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
AUFGABEN = [dict(id=9000 - i, title='Halter %d' % (i % 40), designTitle='', cover='http://127.0.0.1:%d/bild/%d.png', status=3 if i % 10 == 9 else 2, startTime=iso(T0 - i * 7200), endTime=iso(T0 - i * 7200 + 3000), weight=12.5, costTime=3100, plateIndex=1, plateName='',
                 deviceModel='A1' if i % 2 else 'X1 Carbon', deviceName='Drucker', amsDetailMapping=[dict(ams=1, targetColor='2F9E58FF', filamentId='GFG99', filamentType='PETG', weight=12.5)]) for i in range(230)]
AUFGABEN.insert(0, dict(id=9999, title='Läuft gerade', cover='', status=4, startTime=iso(T0 + 9000), endTime=iso(T0 + 9020), weight=5, costTime=900, deviceModel='A1', amsDetailMapping=[]))
JOBS = [dict(job_id='%06X' % i, filename='kisten/Kiste_%d.gcode' % i, status='completed' if i else 'cancelled', start_time=T0 + i * 9000.5, end_time=T0 + i * 9000.5 + 4000, print_duration=3900.0,
             metadata=dict(estimated_time=3800, filament_weight_total=20.0, filament_type='PLA;PETG', thumbnails=[dict(width=32, relative_path='.thumbs/a-32.png'), dict(width=300, relative_path='.thumbs/a-300.png')])) for i in range(3)]
kennt_after, art, gesehen = True, 'code', []


class S(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def gib(self, d, s=200, typ='application/json'):
        b = d if isinstance(d, bytes) else json.dumps(d).encode()
        self.send_response(s)
        self.send_header('Content-Type', typ)
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def do_POST(self):
        d, w = json.loads(self.rfile.read(int(self.headers['Content-Length']))), urlsplit(self.path).path
        if w.endswith('/sendemail/code'):
            return self.gib({} if d == dict(email=MAIL, type='codeLogin') else dict(code=1), 200 if d.get('email') == MAIL else 400)
        if w.endswith('/user/login'):
            if d != dict(account=MAIL, code='123456'):
                return self.gib(dict(code=2, error='incorrect'), 400)
            return self.gib(dict(accessToken='', loginType='tfa', tfaKey='k1') if art == 'tfa' else dict(accessToken=TOKEN, loginType=''))
        if w.endswith('/tfa'):
            return self.gib(dict(token=TOKEN)) if d == dict(tfaKey='k1', tfaCode='654321') else self.gib({}, 400)
        self.gib({}, 404)

    def do_GET(self):
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path.endswith('/my/tasks'):
            if self.headers.get('Authorization') != 'Bearer ' + TOKEN:
                return self.gib(dict(error='Please login.'), 401)
            gesehen.append(q)
            ab = int(q.get('offset') or 0)
            if q.get('after') and kennt_after:
                ab = next(i for i, x in enumerate(AUFGABEN) if str(x['id']) == q['after']) + 1
            return self.gib(dict(total=len(AUFGABEN), hits=[dict(x, cover=x['cover'] % (PORT, x['id']) if x['cover'] else '') for x in AUFGABEN[ab:ab + 100]]))
        if u.path.startswith('/bild/') or u.path == '/server/files/gcodes/kisten/.thumbs/a-300.png':
            assert 'Authorization' not in self.headers, 'the access goes to nobody else'
            return self.gib(PNG, typ='image/png')
        if u.path == '/server/history/list':
            return self.gib(dict(result=dict(count=len(JOBS), jobs=JOBS[int(q['start']):int(q['start']) + 100])))
        if u.path == '/printer/info':
            return self.gib(dict(result=dict(hostname='voron')))
        self.gib({}, 404)


def warte(z='fertig'):
    ende = time.time() + 60
    while time.time() < ende and H._lauf['z'] == 'holt':
        time.sleep(.1)
    assert H._lauf['z'] == z, H._lauf
    for _ in range(100):
        if not A._lage['laeuft']:
            break
        time.sleep(.1)
    A.auffrischen()
    return A.stand('', 0, 120)


def wirft(f, wort):
    try:
        f()
    except (ValueError, RuntimeError) as e:
        assert wort in str(e), e
        return
    raise AssertionError(wort)


srv = ThreadingHTTPServer(('127.0.0.1', 0), S)
PORT = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
H.BAMBU = {k: 'http://127.0.0.1:%d' % PORT for k in H.BAMBU}
H.TFA = {k: 'http://127.0.0.1:%d/api/sign-in/tfa' % PORT for k in H.TFA}
assert H._https_bild('https://public-cdn.bblmw.com/a.png?x=1') and not H._https_bild('http://public-cdn.bblmw.com/a.png') and not H._https_bild('https://bambulab.com.evil.example/a.png') and not H._https_bild('https://192.168.178.1/a.png')
H._https_bild = lambda u: u

if __name__ == '__main__':
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        wirft(lambda: H.tat(dict(tun='mail', mail='keine Adresse')), 'E-Mail')
        wirft(lambda: H.tat(dict(tun='holen', quelle='konto')), 'Melde')
        assert H.tat(dict(tun='mail', mail=MAIL))['z'] == 'code'
        wirft(lambda: H.tat(dict(tun='code', code='999999')), 'stimmt nicht')
        assert H.stand()['z'] == 'code'
        H.tat(dict(tun='code', code='123 456'))
        s = warte()
        assert H.stand()['geholt'] == 230 and H._lauf['neu'] == 230, H.stand()
        assert len(gesehen) == 3 and 'after' in gesehen[1], gesehen
        assert s['gesamt'] == 40, s['gesamt']          # (forty things, printed again and again)
        x = s['eintraege'][0]
        assert x['bild'] and x['name'] == 'Halter 0' and x['fil'] == [dict(farbe='#2F9E58', stoff='PETG')], x
        g = A.druck(x['id'])
        assert len(g['laeufe']) == 6 and g['laeufe'][0]['drucker'] == 'X1C' and g['laeufe'][0]['g'] == 12.5 and g['laeufe'][0]['min'] == 50 and not g['laeufe'][0]['datei'], g['laeufe'][0]
        assert A.bild(x['id'], 'k')[1][:4] == b'RIFF' and any(r['z'] == 'abbruch' for q in s['eintraege'] for r in A.finde(q['id'])['laeufe'])
        assert s['neben']['ohne'] == 0, 'they are not offered for throwing away'
        assert A.laeufe() == [], 'they cost no filament'
        # once more: nothing twice. And a service that does not know "after" is read by counting
        kennt_after = False
        gesehen.clear()
        H.tat(dict(tun='holen', quelle='konto'))
        s = warte()
        assert H._lauf['neu'] == 0 and H.stand()['geholt'] == 230 and s['gesamt'] == 40 and any('offset' in q for q in gesehen), (H._lauf, gesehen)
        # a print vibeFab saw itself is the same one: it stays one
        DR_kurz, DR.kurz = DR.kurz, lambda sonst='': 'A1'
        a1 = next(q for q in AUFGABEN[1:] if q['deviceModel'] == 'A1')
        t = H._zeit(a1['startTime'])
        A.EIGEN.write_text(json.dumps([dict(n=a1['title'], t=t + 40, e=t + 3010, netto=2900, z='fertig')]), encoding='utf-8')
        A._merk.pop('eigen', None)
        A.auffrischen()
        n = [r for q in A._lage['e'] for r in q['laeufe'] if abs(r['t'] - t) < 600]
        assert len(n) == 1 and n[0]['id'] == 'x%d' % (t + 40) and n[0]['geholt']['gramm'] == 12.5, n
        assert [r['roh'] for r in A.laeufe()] == [a1['title']], 'only the one it saw itself counts for the spools'
        DR.kurz = DR_kurz
        # Klipper
        wirft(lambda: H.tat(dict(tun='holen', quelle='klipper', adresse='https://example.org')), 'Adresse')
        wirft(lambda: H.tat(dict(tun='holen', quelle='klipper', adresse='8.8.8.8')), 'Adresse')
        H.tat(dict(tun='holen', quelle='klipper', adresse='127.0.0.1:%d' % PORT))
        warte()
        k = [q for q in A.stand('kiste', 0, 40)['eintraege']]
        assert len(k) == 3 and k[0]['bild'] and [f['stoff'] for f in k[0]['fil']] == ['PLA', 'PETG'] and A.druck(k[0]['id'])['laeufe'][0]['drucker'] == 'voron', k
        # an account with a second code
        H.tat(dict(tun='vergessen'))
        assert H.stand()['geholt'] == 0 and not H.stand()['angemeldet']
        art = 'tfa'
        H.tat(dict(tun='mail', mail=MAIL))
        assert H.tat(dict(tun='code', code='123456'))['z'] == 'tfa'
        wirft(lambda: H.tat(dict(tun='code', code='111111')), 'stimmt nicht')
        H.tat(dict(tun='code', code='654321'))
        warte()
        assert H.stand()['geholt'] == 230
        # a file that is none
        assert H.nimm('Foto.3mf', T0, b'kein zip') == dict(neu=False)
    alles = log.getvalue() + ''.join(f.read_text(encoding='utf-8', errors='replace') for f in ABLAGE.WERK.rglob('*') if f.is_file() and f.suffix in ('.json', '.log', '.tmp'))
    assert MAIL not in alles and TOKEN not in alles and TOKEN not in json.dumps(H.stand()) and MAIL not in json.dumps(H.stand()), 'neither address nor access is written down'
    print('ALLES GUT')

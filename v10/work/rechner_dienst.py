"""vibeFab as a mere calculator: this computer works through what another vibeFab in the house hands to it (its settings: compute server, address and key). Started by VIBE_ROLLE=rechner (docker/start.sh):

    python3 rechner_dienst.py [--port 8095]

What it does is rk_hier.py's work, the same as on the computer of whoever has no compute server; here only the door is another one: HTTP, every address but /gesund and /umgebungen with the key (Authorization: Bearer). The key is
made at the first start (DATA/werkstatt/schluessel/rechner_token) and shown in the log until somebody has used it. A job runs programs of the one who hands it in: whoever has the key can do on this computer what the
container can do, no more. So it belongs into the home network, never on the internet."""
import argparse
import hmac
import io
import json
import os
import re
import secrets
import shutil
import sys
import tarfile
import threading
import types
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import rk_fern
import rk_hier as H

WERK = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk'))
SCHLUESSEL, EINGANG = WERK / 'werkstatt' / 'schluessel' / 'rechner_token', H.ORT / 'eingang'
GROSS = 2 << 30
_benutzt = threading.Event()


def token():
    try:
        return SCHLUESSEL.read_text(encoding='utf-8').strip()
    except OSError:
        t = secrets.token_urlsafe(24)
        SCHLUESSEL.parent.mkdir(parents=True, exist_ok=True)
        with os.fdopen(os.open(SCHLUESSEL, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
            f.write(t)
        return t


def auftrag(d):
    """a job as rk_fern sends it -> its number"""
    e, o = str(d.get('eingang') or ''), None
    if e:
        o = EINGANG / e
        if not re.fullmatch(r'[0-9a-f]{32}', e) or not o.is_dir():
            raise LookupError('Die Dateien dazu fehlen.')
    text = lambda l: [str(x) for x in l or []][:400]
    a = types.SimpleNamespace(umgebung=str(d.get('umgebung') or ''), befehl=text(d.get('befehl')), dateien=['.'] if o else [], mit=[], rang=int(d.get('rang') or 3), kerne=max(1, int(d.get('kerne') or 1)), ram=float(d.get('ram_gb') or 2), zeit=min(1440, int(d.get('zeitlimit_min') or 60)),
                              ergebnis=text(d.get('ergebnis_muster')), etikett=['%s=%s' % (k, v) for k, v in (d.get('etiketten') or {}).items()])
    try:
        return H.reiche_ein(a, o or EINGANG)
    finally:
        if o:
            shutil.rmtree(o, ignore_errors=True)


class Tuer(BaseHTTPRequestHandler):
    protocol_version, timeout = 'HTTP/1.1', 900

    def log_message(self, *a):
        pass

    def _raus(self, code, d, art='application/json'):
        b = d if isinstance(d, bytes) else json.dumps(d, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header('Content-Type', art)
        self.send_header('Content-Length', str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def _tu(self, art):
        weg = self.path.split('?')[0].rstrip('/')
        n = int(self.headers.get('Content-Length') or 0)
        if n > GROSS:
            self.close_connection = True
            return self._raus(413, dict(fehler='Das ist zu groß.'))
        if weg not in ('/gesund', '/umgebungen') and not hmac.compare_digest((self.headers.get('Authorization') or '').encode(), ('Bearer ' + token()).encode()):
            self.close_connection = True
            return self._raus(401, dict(fehler='Der Schlüssel stimmt nicht.'))
        if weg not in ('/gesund', '/umgebungen'):
            _benutzt.set()
        roh = self.rfile.read(n) if n else b''
        try:
            if art == 'POST' and weg == '/eingang':
                e = secrets.token_hex(16)
                (EINGANG / e).mkdir(parents=True)
                rk_fern.entpacke(roh, EINGANG / e)
                return self._raus(200, dict(eingang=e))
            if art == 'POST' and weg == '/jobs':
                return self._raus(200, dict(id=auftrag(json.loads(roh)), schon_gerechnet=False))
            m = re.fullmatch(r'/jobs/([0-9a-f]{16})/(ergebnis|ergebnis\.json)', weg)
            if m and art == 'GET':
                H._lies(m[1])
                aus = H.ORT / m[1] / 'aus'
                l = {p.relative_to(aus).as_posix(): p for p in sorted(aus.rglob('*')) if p.is_file()} if aus.is_dir() else {}
                return self._raus(200, dict(dateien=[dict(datei=k) for k in l])) if m[2].endswith('json') else self._raus(200, rk_fern.packe(l), 'application/gzip')
            if art in ('GET', 'DELETE'):
                return self._raus(200, H.antworte(self.path, art))
            self._raus(404, dict(fehler='Das gibt es hier nicht.'))
        except (LookupError, ValueError, KeyError, TypeError, tarfile.TarError) as e:
            self._raus(404 if isinstance(e, LookupError) else 400, dict(fehler=str(e)[:200]))

    def do_GET(self):
        self._tu('GET')

    def do_POST(self):
        self._tu('POST')

    def do_DELETE(self):
        self._tu('DELETE')


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--port', type=int, default=8095)
    p.add_argument('--host', default='0.0.0.0')
    a = p.parse_args()
    shutil.rmtree(EINGANG, ignore_errors=True)
    EINGANG.mkdir(parents=True)
    neu = not SCHLUESSEL.is_file()
    token()
    print('vibeFab rechnet mit: Port %d, %s' % (a.port, ', '.join(u['name'] for u in H.umgebungen()) or 'nichts eingerichtet'), flush=True)
    if neu:
        print('Schlüssel für die Einstellungen des anderen vibeFab (steht nur hier, auch in %s):\n  %s' % (SCHLUESSEL, token()), flush=True)
    ThreadingHTTPServer((a.host, a.port), Tuer).serve_forever()


if __name__ == '__main__':
    sys.exit(main())

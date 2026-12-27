"""Under which names the page answers at home, and that no site from the internet can reach it through somebody's browser (DNS rebinding)"""
import os
import sys
from pathlib import Path

os.environ['VIBE_SERVER_MODE'] = '1'
os.environ['VIBE_NAMEN'] = 'werkstatt.example.org'
sys.path.insert(0, os.environ.get('VIBE_WORK') or str(Path(__file__).resolve().parents[3] / 'v10' / 'work'))
import serve as S

if __name__ == '__main__':
    for h in ('localhost:8765', '127.0.0.1:8765', '192.168.178.20:8765', '192.168.178.20', '10.0.0.4:9000', '172.18.0.2:8765', '[::1]:8765', '[fe80::1]:8765', 'nas:8765', 'nas', 'NAS.local:8765', 'pc.fritz.box:8765', 'werkstatt.example.org'):
        assert S.home_name(h), h
    for h in ('', None, 'example.org:8765', 'evil.example', '8.8.8.8:8765', '192.168.178.20.evil.example', 'local.evil.example:8765', 'nas.local.evil.example', 'fritz.box.evil.example', '[2001:4860:4860::8888]:8765', 'a b', 'nas/../x'):
        assert not S.home_name(h), h

    class Kopf(dict):
        pass

    class H(S.Handler):
        def __init__(self, host, herkunft=None, von='192.168.178.31', **mehr):
            self.headers = Kopf({'Host': host, **({'Origin': herkunft} if herkunft else {}), **mehr})
            self.client_address = (von, 5000)
            self.server = type('X', (), dict(server_address=('0.0.0.0', 8765), lan=True))()
    assert H('nas:9000', 'http://nas:9000')._ours() and not H('nas:9000', 'http://evil.example')._ours() and not H('evil.example', 'http://evil.example')._ours()
    assert H('nas:8765')._heimnetz()
    for k in ('X-Forwarded-For', 'X-Real-IP', 'Forwarded', 'Via', 'CF-Connecting-IP', 'X-Forwarded-Host'):          # (behind a proxy nobody has told us of: every request looks like home, so none is)
        assert not H('nas:8765', **{k: '1.2.3.4'})._heimnetz(), k
    assert not H('nas:8765', von='8.8.8.8')._heimnetz()
    print('ALLES GUT')

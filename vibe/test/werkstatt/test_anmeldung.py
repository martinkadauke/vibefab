"""Signing in to Claude from the settings, with a stand-in for Claude's own program: the address, the code, the key; a wrong code; a program that ends the moment it has shown the key; the key never in the log"""
import contextlib
import io
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.environ.get('VIBE_WORK') or str(Path(__file__).resolve().parents[3] / 'v10' / 'work'))
os.environ['VIBE_GEHEIM'] = tempfile.mkdtemp()          # (keys that lie beside the container are not ours to try with)
for k in ('CLAUDE_CODE_OAUTH_TOKEN', 'ANTHROPIC_API_KEY'):
    os.environ.pop(k, None)
import werkstatt_anmeldung as A
import werkstatt_einrichtung as E

KEY = 'sk-ant-' + 'oat01-' + 'Beispiel_' * 9 + 'xyz'
ADR = 'https://claude.ai/oauth/authorize?code=true&client_id=beispiel&state=abc'
PROGRAMM = r'''#!/usr/bin/env python3
import os, sys, time, tty
assert sys.argv[1:] == ['setup-token'] and 'ANTHROPIC_API_KEY' not in os.environ
tty.setraw(0)
print('\x1b[2J\x1b[1mWelcome\x1b[0m\r\nOpen this address:\r\n\r\n%(adr)s\r\n\r\nPaste code here > ', end='', flush=True)
z = b''
while not z.endswith(b'\r'):
    z += os.read(0, 100)
print('\r\n', end='')
if z.strip() != b'richtiger-code-%%s#zustand' %% (b'x' * 20):
    print('OAuth error: Invalid code. Press Enter to retry.', flush=True); time.sleep(30)
time.sleep(.3)
print('\x1b[32mYour token:\x1b[0m\r\n\r\n%(key)s\r\n\r\nStore it securely.', flush=True)
time.sleep(%(bleibt)s)
'''


def warte(z, zeit=20):
    ende = time.time() + zeit
    while time.time() < ende and A.stand()['z'] != z:
        time.sleep(.1)
    assert A.stand()['z'] == z, (z, A.stand())


def lauf(bleibt, code):
    f = Path(tempfile.mkdtemp()) / 'claude'
    f.write_text(PROGRAMM % dict(adr=ADR, key=KEY, bleibt=bleibt))
    f.chmod(0o755)
    A._cli = lambda: str(f)
    A.starte()
    warte('wartet')
    assert A.stand()['url'] == ADR, A.stand()
    A.code(code)
    warte('fertig' if code.startswith('richtig') else 'fehler')


if __name__ == '__main__':
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        for bleibt in (0, 30):
            lauf(bleibt, 'richtiger-code-' + 'x' * 20 + '#zustand')
            assert E.schluessel('claude_code_oauth_token') == KEY, bleibt
            assert A.stand()['da'] and A.stand()['art'] == 'abo' and KEY not in str(A.stand())
            A.ab()
            assert not A.stand()['da']
        lauf(0, 'falscher-code-' + 'y' * 20)
        assert not A.stand()['da'] and 'Code' in A.stand()['text']
        for schlecht in ('kurz', 'a b; rm -rf /' * 3):
            try:
                A.starte()
                warte('wartet')
                A.code(schlecht)
                raise AssertionError('genommen: ' + schlecht)
            except ValueError:
                pass
        A.abbrechen()
    assert 'Beispiel_' not in log.getvalue()
    print('ALLES GUT')

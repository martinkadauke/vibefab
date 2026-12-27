"""vibeFab: signing in to Claude from the settings page. Claude's own program does it (claude setup-token, the one the agent comes with): it names an address at claude.ai, the owner signs in there in a browser, gets a code and
puts it in here; the program turns it into a key that is good for a year. No password passes through vibeFab. The other way is an API key, typed on the page.

  stand()            {da, art: abo | schluessel, fest, z: '' | startet | wartet | prueft | fertig | fehler, url, text}
  starte()           begins a sign-in          code(text)  the code claude.ai showed          abbrechen()          api(key), ab()          pruefe()  asks Claude one word, to confirm that it works

The key is kept by werkstatt_einrichtung; it is never written to the log and never sent to a page."""
import fcntl
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import tempfile
import termios
import threading
import time

import werkstatt_einrichtung as E

ADRESSE = re.compile(rb'https://[a-z.]*claude\.(?:ai|com)/[^\x00-\x20\x07\x1b"\']+')
SCHLUESSEL = re.compile(r'sk-ant-oat\d\d-[\w-]{40,}')
ZEIT = 15 * 60
_lock, _st = threading.RLock(), dict(z='', url='', text='', p=None, t=0, eingabe=None, probe=None)


def _cli():
    import werkstatt_konzept as K
    return K.claude_cli()


def _ohne(b):
    """what a terminal would show: without the signs that move its cursor and colour its letters"""
    return re.sub(r'\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b[()][0-9A-B]|\x1b[=>78]', '', b.decode('utf-8', 'replace'))


def stand():
    abo, api = E.schluessel('claude_code_oauth_token'), E.schluessel('anthropic_api_key')
    with _lock:
        return dict(da=bool(abo or api), art='abo' if abo else 'schluessel' if api else '', fest=E.fest('claude_code_oauth_token') or E.fest('anthropic_api_key'), programm=bool(_cli()), z=_st['z'], url=_st['url'] if _st['z'] == 'wartet' else '', text=_st['text'], probe=_st['probe'])


def _lies(p, m, heim):
    """beside the program: finds the address, waits for the code, takes the key out of what it says at the end"""
    puffer, ab, gesagt = b'', 0, 0.0

    def nimm():
        l = SCHLUESSEL.findall(_ohne(puffer[ab:])) if gesagt else []
        if l:
            E.setze_schluessel('claude_code_oauth_token', max(l, key=len))
            _st.update(z='fertig', text='')
            print('claude: angemeldet', flush=True)
        return bool(l)
    try:
        while p.poll() is None and time.time() - _st['t'] < ZEIT and _st['p'] is p:
            if select.select([m], [], [], .2)[0]:
                try:
                    puffer += os.read(m, 65536)
                except OSError:
                    break
            if _st['z'] == 'startet':
                a = ADRESSE.findall(puffer)
                if a and (puffer.rstrip().endswith((b'>', b'\x07')) or time.time() - _st['t'] > 6):
                    _st.update(z='wartet', url=max(a, key=len).decode())
                    ab = len(puffer)
                elif time.time() - _st['t'] > 45:
                    raise RuntimeError('Claude nennt keine Adresse. Hat dieser Rechner Internet?')
            if _st['eingabe']:
                c, _st['eingabe'] = _st['eingabe'], None
                ab, gesagt = len(puffer), time.time()
                os.write(m, c.encode())
                time.sleep(.4)          # (typed and then sent: in one piece the program takes the end for a part of the text)
                os.write(m, b'\r')
            t = _ohne(puffer[ab:])
            if gesagt and time.time() - gesagt > 1.5 and nimm():          # (not at once: the key may still be on its way)
                return
            if gesagt and re.search(r'(?i)invalid|error|failed|expired', t) and time.time() - gesagt > 2:
                raise RuntimeError('Claude nimmt diesen Code nicht an. Fang bitte noch einmal an.')
        while _st['p'] is p and select.select([m], [], [], .3)[0]:          # (it has ended: what it said last)
            try:
                puffer += os.read(m, 65536)
            except OSError:
                break
        if _st['p'] is p and nimm():
            return
        if _st['p'] is p and _st['z'] in ('startet', 'wartet', 'prueft'):
            raise RuntimeError('Die Anmeldung ist abgelaufen. Fang bitte noch einmal an.')
    except (RuntimeError, ValueError, OSError) as e:
        if _st['p'] is p:
            _st.update(z='fehler', text=str(e) if not isinstance(e, OSError) else 'Die Anmeldung ist abgebrochen.')
        print('claude: Anmeldung: %s' % type(e).__name__, flush=True)
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.wait()
        os.close(m)
        shutil.rmtree(heim, ignore_errors=True)
        with _lock:
            if _st['p'] is p:
                _st.update(p=None, url='')


def starte():
    cli = _cli()
    if not cli:
        raise ValueError('Claude ist auf diesem Rechner nicht installiert.')
    if E.fest('claude_code_oauth_token'):
        raise ValueError('Die Anmeldung liegt neben dem Container, sie wird dort geändert.')
    with _lock:
        abbrechen()
        heim = tempfile.mkdtemp(prefix='claude-an-')          # (a home of its own: what the program writes down goes with it)
        env = {k: v for k, v in os.environ.items() if k in ('PATH', 'LANG', 'TZ', 'HTTPS_PROXY', 'HTTP_PROXY', 'NO_PROXY', 'SSL_CERT_FILE')}
        env.update(HOME=heim, CLAUDE_CONFIG_DIR=heim, TERM='xterm-256color', BROWSER='/bin/false')
        m, s = pty.openpty()
        fcntl.ioctl(s, termios.TIOCSWINSZ, struct.pack('HHHH', 60, 2000, 0, 0))          # (wide enough that nothing long is broken into two lines)
        p = subprocess.Popen([cli, 'setup-token'], stdin=s, stdout=s, stderr=s, env=env, cwd=heim, start_new_session=True)
        os.close(s)
        _st.update(z='startet', url='', text='', p=p, t=time.time(), eingabe=None, probe=None)
        threading.Thread(target=_lies, args=(p, m, heim), daemon=True, name='claude-anmelden').start()


def code(text):
    c = ''.join(str(text or '').split())
    if _st['z'] != 'wartet' or not _st['p']:
        raise ValueError('Fang die Anmeldung bitte noch einmal an.')
    if not re.fullmatch(r'[\w#.~-]{20,400}', c):
        raise ValueError('Das ist nicht der ganze Code.')
    _st.update(z='prueft', eingabe=c)


def abbrechen():
    p = _st['p']
    _st.update(p=None, z='', url='', text='', eingabe=None)
    if p and p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass


def api(v):
    E.setze_schluessel('anthropic_api_key', v)
    _st.update(z='', text='', probe=None)


def ab():
    abbrechen()
    for k in ('claude_code_oauth_token', 'anthropic_api_key'):
        if E.schluessel(k) and not E.fest(k):
            E.setze_schluessel(k, '')
    _st['probe'] = None


def pruefe():
    """one word from the smallest model -> does the key work?"""
    cli = _cli()
    if not cli or not stand()['da']:
        raise ValueError('Claude ist noch nicht angemeldet.')
    try:
        r = subprocess.run([cli, '-p', '--model', 'haiku', '--tools', '', '--setting-sources', '', '--no-session-persistence', 'Say: ok'], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, cwd=tempfile.gettempdir())
        ok = r.returncode == 0 and bool(r.stdout.strip())
        if not ok:
            print('claude: Probe: %s' % ' '.join((r.stdout + r.stderr).split())[-160:], flush=True)
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    _st['probe'] = dict(ok=ok, t=time.time())
    return ok

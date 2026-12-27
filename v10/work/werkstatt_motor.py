"""vibeFab: looks after the engine at the mill (fraesdienst.py) once it lives here and no longer in vibemill's own container, so everything is in one program and the vibemill container can be stopped.

  werkstatt/fraesdienst.json  {"an": true, "daten": "/data/fraesdienst", "stamm": "/vibemill"}; no file or "an": false: vibemill runs in its own container, and nothing here is started.
                              nur_hier: only this server may ask it (what the settings page sets up: whoever reaches it can move the mill). The program is our own (v10/vm; "code" names another one, for a comparison); stamm: the folder with the bits, clamps, boards and rules (daten/, regeln/)
  waechter()                  starts it, starts it again when it has died, and once more when its program was changed (only while the mill stands). It is a process of its own: vibeFab's restart (os.execv, SIGUSR2)
                              leaves it alone, so the line to a mill that works is never cut by putting a new version on
  stand()                     dict(an, laeuft, seit, starts)

It listens where vibemill listened (port 8091 of this server), so everybody who asks there goes on as before: Home Assistant, other sessions, vibeFab itself. The mill takes exactly one connection: nothing is
started while anybody answers on that port. The move and the way back: vibe/deploy/umzug_fraesdienst.sh."""
import hashlib
import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import rk_dienst
import werkstatt_ablage as ABLAGE

ECHT = 8091          # (where the one at the mill listens)
PORT = int(os.environ.get('FRAESDIENST_PORT') or ECHT)
TAKT, GEDULD = 5, 40          # (s) looked at so often; so long it may take to answer
_z = dict(proc=None, pid=0, t=0.0, starts=[], code='', stumm=0)


def _konf():
    try:
        return json.loads(ABLAGE.werkstatt('fraesdienst.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _zettel():
    return ABLAGE.werkstatt('fraesdienst.pid')


def _besetzt():
    """does anybody listen on its port?"""
    try:
        with socket.create_connection(('127.0.0.1', PORT), timeout=2):
            return True
    except OSError:
        return False


def _frag(weg='/api/status', zeit=8):
    with urllib.request.urlopen('http://127.0.0.1:%d%s' % (PORT, weg), timeout=zeit) as r:
        return json.loads(r.read())


def _mein(pid):
    """Is this process our engine? (A number alone says nothing after a restart. And the port has to be ours: a test with a copy of the data once found the number of the real engine in it and ended it)"""
    try:
        w = Path('/proc/%d/cmdline' % pid).read_bytes().split(b'\0') if pid > 1 else []
        return any(x.endswith(b'fraesdienst.py') for x in w) and b'--port' in w and w[w.index(b'--port') + 1] == str(PORT).encode()
    except OSError:
        return False


def _marke(code):
    """Changes when its program does (the stock of bits, daten/, it reads anew by itself)"""
    h = hashlib.sha1()
    for f in sorted(p for u in ('vibemill', 'regeln') for p in (Path(code) / u).rglob('*') if p.suffix in ('.py', '.toml')):
        try:
            h.update(str(f.relative_to(code)).encode() + b'|' + f.read_bytes())          # (what is in it, not when it was laid there: putting vibeFab on writes every file anew)
        except OSError:
            continue
    return h.hexdigest()[:16]


def _umgebung(k):
    import werkstatt_einrichtung as E
    daten = Path(k['daten'])
    ha = str(E.wert('zuhause', 'adresse') or '')
    heim = daten / 'heim'
    e = {q: v for q, v in os.environ.items() if q not in ('CLAUDE_CODE_OAUTH_TOKEN', 'ANTHROPIC_API_KEY', 'RK_TOKEN') and not q.startswith('BOARD_')}          # (what it has no use for it does not get; and it is no job of vibeFab's that ends with it)
    e.update(FRAESDIENST_CODE=k.get('code') or '', VIBEMILL_APP_DATEN=str(daten), VIBEMILL_NAS=str(ABLAGE.NAS), VIBEMILL_RK='/rk/rk.py' if rk_dienst.knecht() == 'eigen' else str(Path(__file__).with_name('rk_fern.py' if rk_dienst.knecht() else 'rk_hier.py')), VIBEMILL_RK_TOKEN_DATEI=str(E.schluesseldatei('rk_token')), VIBEMILL_HA_TOKEN_DATEI=str(E.schluesseldatei('ha_token')), VIBEMILL_HA_URL=ha,
                VIBEMILL_EDGE='/usr/bin/chromium', VIBEMILL_SERVER='http://127.0.0.1:%d' % PORT, VIBEMILL_URL=os.environ.get('VIBEMILL_PUBLIC_URL') or '', HOME=str(heim), XDG_CONFIG_HOME=str(heim / '.config'), XDG_CACHE_HOME=str(heim / '.cache'),
             VIBEMILL_HOST='127.0.0.1' if k.get('nur_hier') else '0.0.0.0', VIBEMILL_PORT=str(PORT), VIBEMILL_UMASK='000', PYTHONUNBUFFERED='1', PYTHONDONTWRITEBYTECODE='1')
    import werkstatt_geraete as G
    f = next((g for g in G._cfg().get('geraete') or [] if g.get('id') == 'fraese'), {})          # (its socket, as it stands on the dashboard)
    e.update({q: str(v) for q, v in (('VIBEMILL_HA_STECKDOSE', f.get('entitaet')), ('VIBEMILL_HA_LEISTUNG', f.get('leistung')), ('VIBEMILL_HA_LAUF', f.get('arbeitet')), ('VIBEMILL_HA_KAMERA', (G._cfg().get('kameras') or {}).get('fraese'))) if v})
    if k.get('stamm'):
        e['VIBEMILL_STAMM'] = str(k['stamm'])
    e.update(k.get('umgebung') or {})
    return e


def _starte(k):
    daten = Path(k['daten'])
    if not daten.is_dir():
        raise RuntimeError('die Daten des Fräsdienstes fehlen: %s' % daten)
    if k.get('stamm') and not (Path(k['stamm']) / 'daten' / 'bestand.toml').is_file():          # (never with somebody else's bits: the program has an example of its own)
        raise RuntimeError('seine Fräserliste fehlt: %s' % k['stamm'])
    for u in ('.vibemill', '.config', '.cache'):
        (daten / 'heim' / u).mkdir(parents=True, exist_ok=True)
    log = ABLAGE.werkstatt('fraesdienst.log')
    if log.is_file() and log.stat().st_size > 8 << 20:
        log.replace(log.with_suffix('.log.alt'))
    with open(log, 'ab') as raus:
        p = subprocess.Popen([sys.executable, '-B', str(Path(__file__).with_name('fraesdienst.py')), '--host', '127.0.0.1' if k.get('nur_hier') else '0.0.0.0', '--port', str(PORT), *(k.get('mehr') or [])], stdout=raus, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True, env=_umgebung(k), cwd=str(daten), umask=0)          # (umask: what it puts on the NAS can be changed by the user and by other sessions as well)
    _z.update(proc=p, pid=p.pid, t=time.time(), code=_marke(k.get('code') or Path(__file__).resolve().parents[1] / 'vm'), stumm=0)
    _z['starts'] = [t for t in _z['starts'] if time.time() - t < 900] + [time.time()]
    _zettel().write_text(json.dumps(dict(pid=p.pid, t=_z['t'], code=_z['code'])), encoding='utf-8')
    print('fraesdienst: gestartet (%d)' % p.pid, flush=True)


def _ende(warte=12):
    pid = _z['pid']
    if not _mein(pid):
        return
    os.kill(pid, signal.SIGTERM)
    ende = time.time() + warte
    while _mein(pid) and time.time() < ende:
        if _z['proc']:
            _z['proc'].poll()
        time.sleep(.2)
    if _mein(pid):
        os.kill(pid, signal.SIGKILL)
    while _besetzt() and time.time() < ende + 5:          # (gone from the list before its line is closed: whoever follows must find the port free)
        if _z['proc']:
            _z['proc'].poll()
        time.sleep(.1)


def _ruht():
    """may it be started anew now? Nothing runs, nothing is loaded, nobody measures"""
    s = _frag()
    l, v = s.get('lauf') or {}, s.get('verbindung') or {}
    return l.get('status') not in ('laeuft', 'gestartet', 'pause') and not v.get('belegt') and not v.get('auftrag_laeuft') and v.get('zustand') in ('Bereit', None, 'Alarm') and not (s.get('kette') or {}).get('aktiv')


def runde():
    """one look -> what was done: '', 'start', 'neu', 'wartet'. Whoever has only a copy of the data never touches the real one"""
    if PORT == ECHT and ABLAGE.WERK.resolve() != Path('/data/werk'):
        return ''
    k = _konf()
    if _z['proc']:
        _z['proc'].poll()
    if not _z['pid']:          # (it may run already: it outlives our restart)
        try:
            d = json.loads(_zettel().read_text(encoding='utf-8'))
            if _mein(d['pid']):
                _z.update(pid=d['pid'], t=d['t'], code=d['code'])
        except (OSError, ValueError, KeyError):
            pass
    lebt = _mein(_z['pid'])
    if not k.get('an'):
        if lebt:          # (moved back)
            _ende()
            _z.update(pid=0, proc=None)
            _zettel().unlink(missing_ok=True)
            return 'aus'
        return ''
    if not lebt:
        if _besetzt():          # (vibemill's own container still has the port, and with it the one line to the mill)
            return 'wartet'
        if len([t for t in _z['starts'] if time.time() - t < 900]) >= 5:
            if time.time() - _z['starts'][-1] < 120:
                return 'wartet'
        _starte(k)
        return 'start'
    if time.time() - _z['t'] < GEDULD:
        return ''
    if time.time() - _z.get('geschaut', 0) > 60:
        _z['geschaut'] = time.time()
        if _marke(k.get('code') or Path(__file__).resolve().parents[1] / 'vm') != _z['code'] and _ruht():
            print('fraesdienst: neues Programm', flush=True)
            _ende()
            _starte(k)
            return 'neu'
    try:
        _frag()
        _z['stumm'] = 0
    except (OSError, ValueError):
        _z['stumm'] += 1
        if _z['stumm'] * TAKT > 90:          # (it hangs: the job on the mill goes on by itself, and it finds it again)
            print('fraesdienst: antwortet nicht mehr, wird neu gestartet', flush=True)
            _ende()
            _starte(k)
            return 'neu'
    return ''


def stand():
    k = _konf()
    return dict(an=bool(k.get('an')), laeuft=_mein(_z['pid']), seit=round(_z['t']), starts=len(_z['starts']))


def waechter():
    def los():
        while True:
            try:
                runde()
            except Exception as e:
                print('fraesdienst: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
                time.sleep(20)
            time.sleep(TAKT)
    threading.Thread(target=los, daemon=True, name='fraesdienst').start()

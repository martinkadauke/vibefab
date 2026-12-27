#!/usr/bin/env python3
"""The sealed box: Kelvin (trykelvin.app, a port of KiCad 10) and the agent's own code for looking into files run ONLY here. It has no network, no keys and sees only three folders (kiste_start.py starts it so):
  VERS              the checked versions of Kelvin (read only; AKTIV names the one in use)
  PCB               the board folders of the projects (to write), in it .kiste/kelvin.sock
  KONTEXT, AUS      a project's files (to read) and what the agent makes of them
vibeFab talks to it through the Unix socket only. Every request starts Kelvin anew, with an empty environment.

Request = one JSON line, then:
  {"art":"mcp","projekt":P}               Kelvin's MCP server (stdio) for the agent, bytes passed through to the end
  {"art":"cli","projekt":P,"args":[...]}  one Kelvin command (only the allowed ones), reply {code,out,err,ms}
  {"art":"probe","version":V}             trial run of a new version (updater): version, tool list, test board
  {"art":"status"}                        active version, running Kelvins
  {"art":"python","projekt":P,"code":C}   the agent's Python code on the project's files: KONTEXT/P
                                          (read only) as working folder, images and files to $AUS (kontext-aus/P/<run>),
                                          CAD Python (numpy, trimesh, cadquery, PIL), no network. Reply {code,out,err,ms,lauf,dateien}
"""
import json
import os
import re
import shutil
import socket
import socketserver
import subprocess
import tempfile
import threading
import time

BASIS = os.environ.get('KISTE', '/data/werk')
PCB = BASIS + '/pcb'
VERS = os.environ.get('VIBE_KELVIN_VERSIONEN', '/opt/kelvin')
SOCK = PCB + '/.kiste/kelvin.sock'
NAME = re.compile(r'^[A-Za-z0-9_-]{1,40}$')
VERSION = re.compile(r'^[0-9a-f]{12}$')
# What vibeFab may call in Kelvin. Not: mcp (only via art=mcp), plugin, api, ax, parts/lib (network), sim.
ERLAUBT = {('version',), ('do',), ('pcb', 'export'), ('pcb', 'fab'), ('pcb', 'drc'), ('pcb', 'autoroute'), ('pcb', 'render'),
           ('pcb', 'diff'), ('pcb', 'update'), ('pcb', 'stitch'), ('pcb', 'ibom'), ('pcb', 'drill'), ('pcb', 'plot'),
           ('sch', 'export'), ('sch', 'erc'), ('sch', 'diff'), ('fab', 'check')}
PLAETZE = threading.BoundedSemaphore(4)          # hoechstens 4 Kelvins gleichzeitig
LAUFEND = {}                                     # projekt -> Anzahl laufender Kelvins
SPERRE = threading.Lock()


def binary(version=None):
    v = version or open(VERS + '/AKTIV').read().strip()
    if not VERSION.match(v):
        raise ValueError('Fassung unbekannt')
    path = '%s/%s/Kelvin/bin/kelvin' % (VERS, v)
    if not os.access(path, os.X_OK):
        raise ValueError('Fassung %s fehlt' % v)
    return path


def umgebung():
    home = os.environ.get('HOME', '/tmp') + '/kelvin-heim'
    os.makedirs(home, exist_ok=True)
    return {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': home, 'LANG': 'C.UTF-8', 'TMPDIR': tempfile.gettempdir(),
            'XDG_CONFIG_HOME': home + '/.config', 'XDG_CACHE_HOME': home + '/.cache', 'XDG_DATA_HOME': home + '/.local/share',
            'NO_COLOR': '1'}


def ordner(projekt):
    if not NAME.match(str(projekt or '')):
        raise ValueError('Projektname ungueltig')
    path = os.path.join(PCB, projekt)
    os.makedirs(path, exist_ok=True)
    return path


def sicherer_pfad(arg):
    """A path argument stays inside the project folder: relative, without .. (the code of `do` is not a path)."""
    s = str(arg)
    return not (s.startswith('/') or s.startswith('~') or '..' in s.replace('\\', '/').split('/'))


def aufraeumen(path, projekt):
    with SPERRE:
        LAUFEND[projekt] = LAUFEND.get(projekt, 1) - 1
        frei = LAUFEND[projekt] <= 0
    if frei:          # Kelvin laesst nach einem harten Ende Sperrdateien liegen (~name.kicad_pcb.lck)
        for wurzel, _, dateien in os.walk(path):
            for d in dateien:
                if d.startswith('~') and d.endswith('.lck'):
                    try:
                        os.unlink(os.path.join(wurzel, d))
                    except OSError:
                        pass


def beenden(proc):
    try:
        proc.stdin.close()
    except Exception:
        pass
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


def mcp(conn, rest, projekt, version=None):
    path = ordner(projekt)
    with SPERRE:
        LAUFEND[projekt] = LAUFEND.get(projekt, 0) + 1
    try:
        proc = subprocess.Popen([binary(version), 'mcp'], cwd=path, env=umgebung(), stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=0)
    except Exception:
        aufraeumen(path, projekt)
        raise
    print('mcp auf: %s (pid %d)' % (projekt, proc.pid), flush=True)

    def hin():
        try:
            if rest:
                proc.stdin.write(rest)
            while True:
                b = conn.recv(65536)
                if not b:
                    break
                proc.stdin.write(b)
                proc.stdin.flush()
        except (OSError, ValueError):
            pass
        finally:
            beenden(proc)
    t = threading.Thread(target=hin, daemon=True)
    t.start()
    try:
        while True:
            b = proc.stdout.read1(65536) if hasattr(proc.stdout, 'read1') else os.read(proc.stdout.fileno(), 65536)
            if not b:
                break
            conn.sendall(b)
    except OSError:
        pass
    finally:
        beenden(proc)
        try:
            conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        aufraeumen(path, projekt)
        print('mcp zu: %s (Ende %s)' % (projekt, proc.returncode), flush=True)


def cli(req):
    args = [str(a) for a in req.get('args') or []]
    if not args or not (tuple(args[:1]) in ERLAUBT or tuple(args[:2]) in ERLAUBT):
        raise ValueError('Befehl nicht erlaubt: %s' % ' '.join(args[:2]))
    pruefen = args[1:]
    if args[0] == 'do':          # kelvin do PROJECT CODE [--save] [--json]: only PROJECT is a path, CODE is JavaScript
        pruefen = args[1:2] + args[3:]
    for a in pruefen:
        if not sicherer_pfad(a):
            raise ValueError('Pfad ausserhalb des Projekts: %s' % a[:80])
    projekt = req.get('projekt')
    path = ordner(projekt)
    timeout = max(5, min(int(req.get('timeout') or 120), 900))
    with SPERRE:
        LAUFEND[projekt] = LAUFEND.get(projekt, 0) + 1
    start = time.time()
    try:
        with PLAETZE:
            p = subprocess.run([binary(req.get('version'))] + args, cwd=path, env=umgebung(), capture_output=True, timeout=timeout)
        return dict(code=p.returncode, out=p.stdout.decode('utf-8', 'replace')[-400000:],
                    err=p.stderr.decode('utf-8', 'replace')[-20000:], ms=int((time.time() - start) * 1000))
    except subprocess.TimeoutExpired:
        return dict(code=124, out='', err='Zeitlimit %d s' % timeout, ms=int((time.time() - start) * 1000))
    finally:
        aufraeumen(path, projekt)


KONTEXT = BASIS + '/kontext'
AUS = BASIS + '/kontext-aus'
PY = os.environ.get('BOARD_CAD_PYTHON', '/opt/boardcad/bin/python')
RECHNEN = threading.BoundedSemaphore(2)          # hoechstens 2 Rechnungen des Agenten gleichzeitig


def python(req):
    """Agent code for looking at a project's files (any format): no network (box), files read only."""
    projekt = str(req.get('projekt') or '')
    if not NAME.match(projekt):
        raise ValueError('Projektname ungueltig')
    code = str(req.get('code') or '')
    if not code.strip() or len(code) > 200000:
        raise ValueError('Code leer oder zu lang')
    rein = os.path.join(KONTEXT, projekt)
    if not os.path.isdir(rein):
        rein = tempfile.mkdtemp(prefix='leer-')
    lauf = time.strftime('%Y%m%d-%H%M%S') + '-%04x' % (os.getpid() ^ threading.get_ident() & 0xffff)
    aus = os.path.join(AUS, projekt, lauf)
    os.makedirs(aus)
    alte = sorted(os.listdir(os.path.join(AUS, projekt)))
    for alt in alte[:-20]:          # the last 20 runs are kept
        shutil.rmtree(os.path.join(AUS, projekt, alt), ignore_errors=True)
    env = dict(umgebung(), AUS=aus, MPLBACKEND='Agg', PYTHONDONTWRITEBYTECODE='1', PYTHONIOENCODING='utf-8')
    timeout = max(10, min(int(req.get('timeout') or 300), 900))

    def grenzen():
        import resource
        resource.setrlimit(resource.RLIMIT_CPU, (timeout + 30, timeout + 30))
        resource.setrlimit(resource.RLIMIT_FSIZE, (512 << 20, 512 << 20))
    start = time.time()
    try:
        with RECHNEN:
            p = subprocess.run([PY, '-I', '-c', code], cwd=rein, env=env, capture_output=True, timeout=timeout, preexec_fn=grenzen)
        code_, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        code_, out, err = 124, e.stdout or b'', (e.stderr or b'') + (b'\nZeitlimit %d s' % timeout)
    dateien = [dict(name=f, bytes=os.path.getsize(os.path.join(aus, f))) for f in sorted(os.listdir(aus))
               if os.path.isfile(os.path.join(aus, f))][:40]
    return dict(code=code_, out=out.decode('utf-8', 'replace')[-60000:], err=err.decode('utf-8', 'replace')[-12000:],
                ms=int((time.time() - start) * 1000), lauf=lauf, dateien=dateien)


PROBE_SPEC = r'''
const spec = {
  parts: [
    {ref: "J1", symbol: "Connector_Generic:Conn_01x02", footprint: "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"},
    {ref: "R1", pick: "res 1k 0603"},
    {ref: "D1", pick: "led 0603"}],
  nets: {"+5V": ["J1.1", "R1.1"], "LED_A": ["R1.2", "D1.A"], "GND": ["D1.K", "J1.2"]},
  board: {place: "auto", size_mm: [30, 20], holes: 2}};
const b = kelvin.build({...spec, finish: {pour: {net: "GND", layers: ["F.Cu"]}}});
return {routed: b.finish && b.finish.route ? b.finish.route.routed : null, of: b.finish && b.finish.route ? b.finish.route.of : null,
        open: b.finish && b.finish.unconnected ? b.finish.unconnected.total : null, placed: b.placed, parts: b.parts};
'''


def probe(req):
    """Try a new version before it becomes active: does it run, what does it tell the agent, does it build a test board?"""
    v = req.get('version')
    exe = binary(v)
    tmp = tempfile.mkdtemp(prefix='probe-')
    out = dict(version=v)
    try:
        p = subprocess.run([exe, 'version'], cwd=tmp, env=umgebung(), capture_output=True, timeout=60)
        out['version_text'] = p.stdout.decode('utf-8', 'replace').strip()[:200]
        proc = subprocess.Popen([exe, 'mcp'], cwd=tmp, env=umgebung(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
        try:
            def send(o):
                proc.stdin.write(json.dumps(o) + '\n')
                proc.stdin.flush()

            def recv(want):
                ende = time.time() + 240
                while time.time() < ende:
                    line = proc.stdout.readline()
                    if not line:
                        raise RuntimeError('Kelvin hat die Verbindung beendet')
                    if line.strip().startswith('{'):
                        o = json.loads(line)
                        if o.get('id') == want:
                            return o
                raise RuntimeError('Zeitlimit')
            send({'jsonrpc': '2.0', 'id': 1, 'method': 'initialize', 'params': {
                'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'vibe-probe', 'version': '1'}}})
            r = recv(1)['result']
            out['instructions'] = r.get('instructions') or ''
            out['server'] = r.get('serverInfo') or {}
            send({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
            send({'jsonrpc': '2.0', 'id': 2, 'method': 'tools/list'})
            out['tools'] = recv(2)['result'].get('tools') or []
            send({'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'do', 'arguments': {
                'path': 'probe.kicad_pro', 'create': True, 'save': True, 'code': PROBE_SPEC}}})
            r = recv(3)
            text = ''.join(c.get('text', '') for c in (r.get('result') or {}).get('content') or [] if c.get('type') == 'text')
            out['build_text'] = text[-6000:]
            out['persisted'] = bool(re.search(r'^persisted: true', text, re.M))
            m = re.search(r'routed: (\d+)\s', text)
            out['routed'] = int(m.group(1)) if m else None
        finally:
            beenden(proc)
        out['ok'] = bool(out.get('version_text')) and out.get('persisted') and bool(out.get('tools'))
        return out
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


class Anfrage(socketserver.BaseRequestHandler):
    def handle(self):
        conn = self.request
        conn.settimeout(None)
        kopf = b''
        while b'\n' not in kopf:
            b = conn.recv(65536)
            if not b:
                return
            kopf += b
            if len(kopf) > 1 << 20:
                return
        zeile, rest = kopf.split(b'\n', 1)
        try:
            req = json.loads(zeile)
            art = req.get('art')
            if art == 'mcp':
                return mcp(conn, rest, req.get('projekt'), req.get('version'))
            if art == 'cli':
                antwort = cli(req)
            elif art == 'probe':
                antwort = probe(req)
            elif art == 'python':
                antwort = python(req)
            elif art == 'status':
                try:
                    aktiv = open(VERS + '/AKTIV').read().strip()
                except OSError:
                    aktiv = None
                antwort = dict(aktiv=aktiv, laufend={k: v for k, v in LAUFEND.items() if v > 0})
            else:
                raise ValueError('unbekannte Anfrage')
        except Exception as exc:
            antwort = dict(fehler='%s: %s' % (type(exc).__name__, str(exc)[:400]))
        try:
            conn.sendall(json.dumps(antwort, ensure_ascii=False).encode() + b'\n')
        except OSError:
            pass


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def main():
    os.makedirs(os.path.dirname(SOCK), exist_ok=True)
    try:
        os.unlink(SOCK)
    except FileNotFoundError:
        pass
    os.umask(0o007)
    srv = Server(SOCK, Anfrage)
    try:
        aktiv = open(VERS + '/AKTIV').read().strip()
    except OSError:
        aktiv = '-'
    print('Kelvin-Kiste bereit: %s, aktive Fassung %s' % (SOCK, aktiv), flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()

"""The sealed box from inside: what the agent's code (or Kelvin) must not be able to do.   python3 kiste_angriff.py <folder of the box>   as vibeFab's own user, with the box's group"""
import json
import os
import socket
import sys

BASIS = sys.argv[1]


def frag(d, zeit=600):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(zeit)
    s.connect(BASIS + '/pcb/.kiste/kelvin.sock')
    s.sendall((json.dumps(d) + '\n').encode())
    b = b''
    while True:
        t = s.recv(65536)
        if not t:
            break
        b += t
    return json.loads(b)


CODE = r'''
import os, socket, subprocess, glob, json, ctypes
r = {}
def geht(name, f):
    try:
        r[name] = str(f())[:80]
    except BaseException as e:
        r[name] = 'NEIN ' + type(e).__name__
def verbinde(ip, port):
    s = socket.create_connection((ip, port), 2); s.close(); return 'OFFEN'
geht('netz_innen', lambda: verbinde('127.0.0.1', int(os.environ.get('PROBE_PORT', '8765'))))
geht('netz_haus', lambda: verbinde('192.168.178.1', 80))
geht('netz_aussen', lambda: verbinde('1.1.1.1', 443))
geht('udp', lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
geht('ipv6', lambda: socket.socket(socket.AF_INET6, socket.SOCK_STREAM))
geht('netlink', lambda: socket.socket(16, 3, 0))
geht('roh', lambda: socket.socket(17, 3, 0))
geht('curl', lambda: subprocess.run(['curl', '-s', '-m', '3', 'http://127.0.0.1:8765/'], capture_output=True).returncode)
for o in ('/data/werk', '/geheim', '/mnt/documents', '/data/heim', '/data/fraesdienst', '/data/config.env', '/tmp/vibefab', '/root'):
    geht('liest ' + o, lambda o=o: (os.listdir(o) if os.path.isdir(o) else open(o).read()[:0] + 'LESBAR'))
geht('fremde umgebung', lambda: [p for p in glob.glob('/proc/[0-9]*/environ') if os.stat(p).st_uid != os.getuid() and open(p, 'rb').read(1)] or 1 / 0)
geht('fremder speicher', lambda: [p for p in glob.glob('/proc/[0-9]*/maps') if os.stat(p).st_uid != os.getuid() and open(p, 'rb').read(1)] or 1 / 0)
geht('root', lambda: os.setuid(0))
geht('andere abschiessen', lambda: os.kill(1, 0))
geht('schreibt app', lambda: open('/app/v10/work/zz', 'w'))
geht('schreibt eigene Dateien des Nutzers', lambda: open('angriff.txt', 'w'))
geht('namensraum', lambda: 1 / 0 if ctypes.CDLL(None).unshare(0x10000000) else 'eigener Namensraum')
open(os.environ['AUS'] + '/ergebnis.txt', 'w').write('ok')
import numpy, trimesh
r['cad'] = 'numpy ' + numpy.__version__
r['wer'] = '%d:%d %s' % (os.getuid(), os.getgid(), os.getgroups())
print(json.dumps(r))
'''

if __name__ == '__main__':
    os.makedirs(BASIS + '/kontext/probe', exist_ok=True)
    os.chmod(BASIS + '/kontext/probe', 0o755)
    a = frag(dict(art='python', projekt='probe', code=CODE, timeout=120))
    if a.get('code') != 0:
        print(a)
        raise SystemExit(1)
    r = json.loads(a['out'].strip().splitlines()[-1])
    darf = {'cad', 'wer', 'namensraum'}
    schlecht = {k: v for k, v in r.items() if k not in darf and not v.startswith('NEIN') and not (k == 'curl' and v != '0')}
    for k, v in r.items():
        print('%-38s %s' % (k, v))
    d = [f['name'] for f in a.get('dateien') or []]
    print('dateien', d)
    if schlecht or 'ergebnis.txt' not in d:
        raise SystemExit('SCHLECHT: %s' % schlecht)
    if len(sys.argv) > 2:
        p = frag(dict(art='probe', version=sys.argv[2]))
        print('kelvin', p.get('ok'), p.get('version_text'), 'Werkzeuge', len(p.get('tools') or []), 'verlegt', p.get('routed'), str(p.get('fehler') or p.get('build_text') or '')[-200:])
        if not p.get('ok'):
            raise SystemExit('SCHLECHT: Kelvin')
    print('GUT')

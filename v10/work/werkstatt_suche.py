"""vibeFab: which machines are there in this network? One look, when the owner asks for it (settings, setup), never by itself.

  starte(netz)      in the background: listens and asks around for a few seconds          stand()  {laeuft, anteil, funde, netze}

How each one is found:
  Bambu Lab         the printers announce themselves (UDP 2021, multicast 1990) and answer a call for them; those who do not are known by their encrypted line (port 8883): the certificate names Bambu's serial number
  Makera Carvera    calls out by itself every second or two (UDP 3333). It takes one connection only, so nothing ever connects to it from here: whoever does could throw out the one that works
  sockets           each maker has a small file that knows its own (geraete/)
  Klipper, OctoPrint, Home Assistant, Jellyfin, another vibeFab that computes          a port that is open, and one harmless question (GET) that only this program answers so

In a container with a network of its own no calls arrive, only connections work: the page says so (ruf). Only private networks are looked at, at most 256 addresses each."""
import http.client
import ipaddress
import json
import os
import re
import select
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import geraete as TREIBER
import werkstatt_drucker as DR

RUF = (b'M-SEARCH * HTTP/1.1\r\nHOST:239.255.255.250:%d\r\nMAN:"ssdp:discover"\r\nMX:1\r\nST:urn:bambulab-com:device:3dprinter:1\r\n\r\n')
GRUPPE, LAUSCHT = '239.255.255.250', 7.0          # (s) the printers call every five seconds or so
SERIE = {'00M': 'X1C', '03W': 'X1E', '01S': 'P1P', '01P': 'P1S', '030': 'A1 mini', '039': 'A1', '094': 'H2D', '239': 'H2D Pro', '20P': 'X2D'}          # (how their numbers begin, as far as known; the printer itself says it once it has its code)
PORTS = {8883: 'drucker', 7125: 'klipper', 4408: 'klipper', 5000: 'octoprint', 8123: 'zuhause', 8096: 'filme', 8095: 'rechner'}
_lock, _st = threading.Lock(), dict(laeuft=False, t=0, anteil=0.0, funde={}, netze=[], ruf=False, fehler='')


# ---------------------------------------------------------------- where to look
def _privat(ip):
    try:
        a = ipaddress.ip_address(ip)
        return a.version == 4 and a.is_private and not a.is_loopback and not a.is_link_local
    except ValueError:
        return False


def _eigene():
    """this computer's own address on its network"""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(('192.168.0.1', 9))          # (sends nothing: it only picks the way)
            return s.getsockname()[0]
        except OSError:
            return ''


def im_behaelter():
    """in a container whose network is not the house's: calls to everybody do not come in"""
    ip = _eigene()
    return bool(os.path.exists('/.dockerenv') and ip and ipaddress.ip_address(ip) in ipaddress.ip_network('172.16.0.0/12'))


def netze(adressen=(), netz=''):
    """the /24 of every address that is known to lie in the local network: what the user typed, the address this page was opened under, this computer's own"""
    if netz:
        n = ipaddress.ip_network(netz if '/' in netz else netz + '/24', strict=False)
        if n.version != 4 or not n.is_private or n.num_addresses > 256:
            raise ValueError('Ein Heimnetz bitte, zum Beispiel 192.168.178.0/24.')
        return [n]
    out = []
    for a in [*adressen, os.environ.get('BOARD_LAN_ADDRESS') or '', '' if im_behaelter() else _eigene()]:
        a = str(a or '').strip()
        if a and not re.fullmatch(r'[\d.]+', a):
            try:
                a = socket.gethostbyname(a)
            except OSError:
                continue
        if _privat(a):
            n = ipaddress.ip_network(a + '/24', strict=False)
            if n not in out and not (im_behaelter() and ipaddress.ip_address(_eigene()) in n):          # (the container's own little net: nobody lives there)
                out.append(n)
    return out[:3]


# ---------------------------------------------------------------- listening
def lies_ssdp(roh):
    """a printer's own announcement -> {serie, kennung, name, adresse}; None: somebody else's"""
    t = roh.decode('utf-8', 'replace')
    k = {a.strip().lower(): b.strip() for a, _, b in (z.partition(':') for z in t.splitlines()[1:])}
    if 'bambulab-com:device:3dprinter' not in (k.get('nt', '') + k.get('st', '')) or not k.get('usn'):
        return None
    return dict(serie=k['usn'][:20], kennung=k.get('devmodel.bambu.com', ''), name=k.get('devname.bambu.com', '')[:40], adresse=k.get('location', '').split('/')[-1])


def lies_carvera(roh):
    """'CARVERA_AIR_01234,192.168.178.50,2222,0' -> {name, adresse, belegt}"""
    t = roh.decode('ascii', 'replace').strip(' \t\r\n\x00').split(',')
    if len(t) < 3 or not t[0].upper().startswith('CARVERA') or not _privat(t[1]):
        return None
    return dict(name=t[0][:40], adresse=t[1], belegt=len(t) > 3 and t[3].strip('\x00 ')[:1] == '1')


def _modell(kennung, serie=''):
    return next((n for n, (_, _, k) in DR.MODELLE.items() if k == kennung), '') or next((n for n, (kurz, _, _) in DR.MODELLE.items() if kurz == SERIE.get(serie[:3])), '')


def _fund(art, adresse, **k):
    with _lock:
        a = _st['funde'].setdefault((art, adresse.split(':')[0]), dict(art=art, adresse=adresse))
        a.update({q: v for q, v in k.items() if v not in (None, '')})


def _lausche(bis):
    offen = {}
    for port in (2021, 1990, 3333):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, 'SO_REUSEPORT'):
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            s.bind(('', port))
            if port != 3333:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, struct.pack('4s4s', socket.inet_aton(GRUPPE), socket.inet_aton('0.0.0.0')))
        except OSError:          # (the mill's own engine listens there already: it is asked instead, _fraese)
            if port == 3333:
                s.close()
                continue
        offen[s] = port
    rufer = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    offen[rufer], naechst = 0, 0.0
    try:
        while time.time() < bis:
            if time.time() > naechst:
                naechst = time.time() + 2
                for port in (2021, 1990):
                    try:
                        rufer.sendto(RUF % port, (GRUPPE, port))
                    except OSError:
                        pass
            for s in select.select(list(offen), [], [], .25)[0]:
                try:
                    roh, von = s.recvfrom(4096)
                except OSError:
                    continue
                if offen[s] == 3333:
                    c = lies_carvera(roh)
                    if c:
                        _st['ruf'] = True
                        _fund('fraese', c['adresse'], name='Carvera Air' if 'AIR' in c['name'].upper() else 'Carvera', modell='carvera-air' if 'AIR' in c['name'].upper() else 'carvera')
                else:
                    d = lies_ssdp(roh)
                    if d and _privat(d['adresse'] or von[0]):
                        _st['ruf'] = True
                        m = _modell(d['kennung'], d['serie'])
                        _fund('drucker', d['adresse'] or von[0], serie=d['serie'], modell=m, name=d['name'] or m)
    finally:
        for s in offen:
            s.close()


def _fraese():
    """the mill's engine, if it runs here already, has heard it for a long time"""
    try:
        import werkstatt_vibemill as V
        r = ((V._call('GET', '/api/status', timeout=3) or {}).get('fraese') or {}) if V.VIBEMILL else {}
        if _privat(str(r.get('ip') or '')):
            _fund('fraese', r['ip'], name='Carvera Air' if 'AIR' in str(r.get('name')).upper() else 'Carvera', modell='carvera-air' if 'AIR' in str(r.get('name')).upper() else 'carvera')
    except Exception:
        pass


# ---------------------------------------------------------------- knocking
def _frag(ip, port, weg, zeit=1.5):
    c = http.client.HTTPConnection(ip, port, timeout=zeit)
    try:
        c.request('GET', weg, headers={'Accept': 'application/json'})
        r = c.getresponse()
        b = r.read(65536)
        try:
            return r.status, json.loads(b)
        except ValueError:
            return r.status, b.decode('utf-8', 'replace')[:2000]
    except (OSError, http.client.HTTPException):
        return 0, None
    finally:
        c.close()


def _wer(ip, port):
    """who sits behind an open door"""
    t = TREIBER.erkenne(ip, port)
    if t:
        return _fund('steckdose', ip, name=t['name'], marke=t['marke'], modell=t['modell'], treiber=t['treiber'], kanaele=t.get('kanaele') or 1)
    art = PORTS.get(port)
    if art == 'drucker':
        import werkstatt_x2d_netz as X
        try:
            s, sn = X._verbinde(ip, port, 3)
            s.close()
        except OSError:
            return
        if re.fullmatch(r'[0-9A-Z]{15,16}', sn or ''):
            _fund('drucker', ip, serie=sn, modell=_modell('', sn), name=_modell('', sn) or 'Bambu Lab')
    elif art == 'klipper':
        z, d = _frag(ip, port, '/printer/info')
        if z == 200 and isinstance(d, dict) and isinstance(d.get('result'), dict) and 'state' in d['result']:
            _fund('klipper', '%s:%d' % (ip, port), name=str(d['result'].get('hostname') or 'Klipper-Drucker')[:40])
    elif art == 'octoprint':
        z, d = _frag(ip, port, '/api/version')
        if isinstance(d, dict) and 'octoprint' in str(d.get('text')).lower() or z in (401, 403) and 'octoprint' in str(_frag(ip, port, '/')[1]).lower():
            _fund('octoprint', '%s:%d' % (ip, port), name='OctoPrint')
    elif art == 'zuhause':
        z, d = _frag(ip, port, '/manifest.json')
        if z == 200 and isinstance(d, dict) and 'home assistant' in str(d.get('name')).lower():
            _fund('zuhause', 'http://%s:%d' % (ip, port), name='Home Assistant')
    elif art == 'filme':
        z, d = _frag(ip, port, '/System/Info/Public')
        if z == 200 and isinstance(d, dict) and 'jellyfin' in str(d.get('ProductName')).lower():
            _fund('filme', 'http://%s:%d' % (ip, port), name=str(d.get('ServerName') or 'Jellyfin')[:40])
    elif art == 'rechner':
        z, d = _frag(ip, port, '/gesund')
        if isinstance(d, dict) and 'status' in d and 'probleme' in d:
            _fund('rechner', 'http://%s:%d' % (ip, port), name='Rechenserver')


def _offen(q):
    ip, port = q[:2]
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(q[2] if len(q) > 2 else .7)
    try:
        return s.connect_ex((ip, port)) == 0
    except OSError:
        return False
    finally:
        s.close()


def _klopfe(l):
    paare = [(str(h), p) for n in l for p in dict.fromkeys([*PORTS, *TREIBER.ports()]) for h in n.hosts()]
    with ThreadPoolExecutor(max_workers=160) as pool:
        zu = []
        for i, (q, da) in enumerate(zip(paare, pool.map(_offen, paare))):
            if da:
                pool.submit(_wer, *q)
            else:
                zu.append((*q, 1.5))
            if i % 50 == 0:
                _st['anteil'] = max(_st['anteil'], round(.6 * i / max(1, len(paare)), 2))
        for q, da in zip(zu, pool.map(_offen, zu)):          # (once more: over Wi-Fi the first knock is often not heard)
            if da:
                pool.submit(_wer, *q[:2])


# ---------------------------------------------------------------- one look
def starte(adressen=(), netz=''):
    l = netze(adressen, netz)
    with _lock:
        if _st['laeuft']:
            return
        _st.update(laeuft=True, t=time.time(), anteil=0.0, funde={}, netze=[str(n) for n in l], ruf=False, fehler='')

    def los():
        try:
            f = [threading.Thread(target=g, args=a, daemon=True) for g, a in ((_lausche, (time.time() + LAUSCHT,)), (_klopfe, (l,)), (_fraese, ()))]
            for x in f:
                x.start()
            for x in f:
                x.join(60)
        except Exception as e:
            _st['fehler'] = 'Die Suche ist abgebrochen.'
            print('suche: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
        finally:
            _st.update(laeuft=False, anteil=1.0)
            print('suche: %s: %s' % (', '.join(_st['netze']) or 'kein Netz', ', '.join('%s %s' % (x['art'], x.get('modell') or x.get('name') or '') for x in _st['funde'].values()) or 'nichts'), flush=True)
    threading.Thread(target=los, daemon=True, name='suche').start()


def stand():
    with _lock:
        t = _st['t']
        l = sorted((dict(x) for x in _st['funde'].values()), key=lambda x: (['drucker', 'fraese', 'klipper', 'octoprint', 'steckdose', 'zuhause', 'filme', 'rechner'].index(x['art']), x['adresse']))
        for x in l:
            x.pop('serie', None)
        return dict(laeuft=_st['laeuft'], t=t, anteil=max(_st['anteil'], min(.95, (time.time() - t) / LAUSCHT)) if _st['laeuft'] else 1.0 if t else 0.0, funde=l, netze=_st['netze'], ruf=not im_behaelter(), fehler=_st['fehler'])

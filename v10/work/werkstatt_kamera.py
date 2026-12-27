"""the printer's camera as a live picture.

Most of Bambu's printers serve their camera as RTSP over TLS (port 322, user bblp, the access code from the display: "LAN Only Liveview" must be on there); the A1, the A1 mini and the P1 send single JPEGs over a line
of their own (port 6000, _bilder). While somebody watches, one ffmpeg reads the first and makes small JPEGs of it; every page that watches gets the newest one as multipart/x-mixed-replace, which a plain <img>
shows. Nobody watches: ffmpeg ends a few seconds later, so the printer's camera has nothing to do. The address with the code goes to ffmpeg through its
standard input, never on its command line, and nothing ffmpeg says is written anywhere before the login is taken out of it."""
import re
import struct
import subprocess
import threading
import time

PORT, WEG, BILDER, BREIT = 322, '/streaming/live/1', 12, 1280
LEER = 8          # (s) without a watcher until ffmpeg ends
_lock = threading.RLock()
_neu = threading.Condition(_lock)
_st = dict(p=None, bild=b'', nr=0, t=0, zuschauer=0, leer=0, grund='', versuch=0)


def _zugang():
    import werkstatt_x2d_netz as X
    k, a = X._lies(X.KONTO), X._adresse()
    return (a, k.get('code')) if a and k.get('code') and not k.get('falsch') else (a, '')


def _lesen(p):
    """ffmpeg's stream of JPEGs cut into pictures"""
    puffer = b''
    try:
        while True:
            neu = p.stdout.read1(65536)
            if not neu:
                break
            puffer += neu
            while True:
                a = puffer.find(b'\xff\xd8')
                e = puffer.find(b'\xff\xd9', a + 2) if a >= 0 else -1
                if e < 0:
                    puffer = puffer[a:] if a > 0 else puffer[-6_000_000:]
                    break
                with _neu:
                    _st.update(bild=puffer[a:e + 2], nr=_st['nr'] + 1, t=time.time(), grund='')
                    _neu.notify_all()
                puffer = puffer[e + 2:]
    except (OSError, ValueError):
        pass
    wort = re.sub(r'//[^/@\s]*@', '//', p.stderr.read(4000).decode('utf-8', 'replace')) if p.stderr else ''
    p.wait()
    with _neu:
        if _st['p'] is p:
            _st['p'] = None
            if _st['zuschauer']:
                _st['grund'] = 'Der Drucker nimmt den Code nicht an.' if '401' in wort else 'Die Kamera antwortet nicht.'
                print('kamera: %s' % ' '.join(wort.split())[-240:], flush=True)
        _neu.notify_all()


EINZELN = ('A1', 'A1 mini', 'P1P', 'P1S')          # (their camera has no RTSP)


class _Bilder:
    """stands where ffmpeg stands for the others: it can be asked whether it still runs, and ended"""
    def __init__(self):
        self.ende = threading.Event()

    def poll(self):
        return 0 if self.ende.is_set() else None

    def wait(self, zeit=None):
        self.ende.wait(zeit)

    terminate = kill = lambda self: self.ende.set()


def anmeldung(code):
    """what such a printer wants to hear first: four numbers, then name and code, each in 32 bytes"""
    return struct.pack('<IIII', 0x40, 0x3000, 0, 0) + b'bblp'.ljust(32, b'\0') + code.encode()[:32].ljust(32, b'\0')


def _bilder(p, adresse, code):
    """the line of the A1 and the P1: a head of 16 bytes with the length, then a JPEG, again and again"""
    import werkstatt_x2d_netz as X
    grund = 'Die Kamera antwortet nicht.'
    try:
        s, sn = X._verbinde(adresse, 6000)
        with s:
            X._ausweis(sn, X._lies(X.KONTO))
            s.sendall(anmeldung(code))
            s.settimeout(15)
            puffer = b''
            while not p.ende.is_set():
                while len(puffer) < 16 or len(puffer) < 16 + struct.unpack_from('<I', puffer)[0]:
                    b = s.recv(65536)
                    if not b:
                        grund = 'Der Drucker nimmt den Code nicht an.' if not _st['nr'] else grund
                        raise OSError('aufgelegt')
                    puffer += b
                    if len(puffer) >= 16 and struct.unpack_from('<I', puffer)[0] > 8_000_000:
                        raise ValueError('kein Bild')
                n = struct.unpack_from('<I', puffer)[0]
                bild, puffer = puffer[16:16 + n], puffer[16 + n:]
                if bild[:2] == b'\xff\xd8':
                    with _neu:
                        _st.update(bild=bild, nr=_st['nr'] + 1, t=time.time(), grund='')
                        _neu.notify_all()
    except (OSError, ValueError, RuntimeError) as e:
        print('kamera: %s' % type(e).__name__, flush=True)
    p.ende.set()
    with _neu:
        if _st['p'] is p:
            _st['p'] = None
            if _st['zuschauer']:
                _st['grund'] = grund
        _neu.notify_all()


def _an():
    """(under _lock) one reader for all who watch"""
    if _st['p'] or time.time() - _st['versuch'] < 2:
        return
    adresse, code = _zugang()
    if not code:
        _st['grund'] = 'code'
        return
    _st.update(versuch=time.time(), grund='')
    import werkstatt_drucker as DR
    if DR.kurz() in EINZELN:
        p = _Bilder()
        _st.update(p=p, leer=0)
        threading.Thread(target=_bilder, args=(p, adresse, code), daemon=True).start()
        threading.Thread(target=_aufraeumen, args=(p,), daemon=True).start()
        return
    p = subprocess.Popen(['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-protocol_whitelist', 'pipe,rtsp,rtsps,tls,tcp,udp,rtp,crypto,file', '-fflags', 'nobuffer', '-f', 'concat', '-safe', '0', '-i', 'pipe:0',
                          '-an', '-vf', 'fps=%d,scale=%d:-2' % (BILDER, BREIT), '-q:v', '6', '-f', 'image2pipe', '-c:v', 'mjpeg', 'pipe:1'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        p.stdin.write(('ffconcat version 1.0\nfile rtsps://bblp:%s@%s:%d%s\n' % (code, adresse, PORT, WEG)).encode())
        p.stdin.close()
    except OSError:
        pass
    _st.update(p=p, leer=0)
    threading.Thread(target=_lesen, args=(p,), daemon=True).start()
    threading.Thread(target=_aufraeumen, args=(p,), daemon=True).start()


def _aufraeumen(p):
    while p.poll() is None:
        time.sleep(1)
        with _lock:
            stumm = _st['p'] is p and time.time() - max(_st['t'], _st['versuch']) > 20          # (connected, but no picture any more)
            if (not _st['zuschauer'] and _st['leer'] and time.time() - _st['leer'] > LEER) or stumm or _st['p'] is not p:
                p.terminate()
                break
    try:
        p.wait(5)
    except subprocess.TimeoutExpired:
        p.kill()


def bereit():
    """can there be a running picture at all? the page then shows the live one, else the still from Home Assistant"""
    return bool(_zugang()[1])


def strom(h):
    """GET /werkstatt/live: pictures until the page goes away"""
    with _neu:
        _st['zuschauer'] += 1
        _an()
        if _st['grund'] == 'code':
            _st['zuschauer'] -= 1
            return h._send(409, {'error': 'code'})
    kopf = False
    try:
        nr, ende = 0, time.time() + 25
        while True:
            with _neu:
                if _st['nr'] == nr or not _st['bild'] or time.time() - _st['t'] > 10:
                    _neu.wait(1)
                _an()
                bild, neu, frisch = _st['bild'], _st['nr'], time.time() - _st['t'] < 10
            if frisch and neu != nr:
                if not kopf:
                    h.send_response(200)
                    for k, v in (('Content-Type', 'multipart/x-mixed-replace; boundary=bild'), ('Cache-Control', 'no-store'), ('X-Accel-Buffering', 'no'), ('Connection', 'close'), ('X-Content-Type-Options', 'nosniff')):
                        h.send_header(k, v)
                    h.end_headers()
                    h.close_connection = kopf = True
                h.wfile.write(b'--bild\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n' % len(bild) + bild + b'\r\n')
                h.wfile.flush()
                nr, ende = neu, time.time() + 25
            elif time.time() > ende:
                break
        if not kopf:
            return h._send(504, {'error': _st['grund'] or 'Gerade kein Bild.'})
    except OSError:          # (the user went on to another page)
        pass
    finally:
        with _lock:
            _st['zuschauer'] -= 1
            if not _st['zuschauer']:
                _st['leer'] = time.time()

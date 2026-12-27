"""vibeFab's own line to a Bambu Lab X2D in the home network: put a print file on it and see what it does. Every print is started by the user at the printer. Nothing here can start, pause, stop or
change a print: there is no such function, and the one message ever sent over MQTT (FRAGE) asks for the state.

  laden(file, name, project)     into a small queue that survives a restart; printer off: it waits, and goes as soon as the printer answers. statt=[names]: vibeFab's own older
                                 versions of it leave the stick once it has arrived, so the old version is gone and the new one is on the printer
  kurz(name), schlange(), weg()  what the page shows of it; a waiting entry taken back
  lage()                         the state: job, minutes left, temperatures, filament, door, light, error numbers
  stand()                        the same in the shape the pages know from Home Assistant (werkstatt_geraete.drucker)
  spulen()                       the spools and what is left on them, also when the printer is off since (the last answer is kept: x2d_stand.json)
  liste(), holen(), loeschen()   the single files on its stick, in /cache and in the root; never a folder, never what is being printed
  datei_stand(names)             how far each print file is: not loaded, waits, loads, on the machine, printing. Out of what is known, no call to the printer
  herkunft(name)                 the file and the project behind the name of a print
  einrichten(code)               the access code from the printer's display, typed once

The address is a setting (geraete.json: drucker.adresse), never a literal here. The code lies in DATA/x2d.json (600) with the serial number the
printer's certificate names; from then on the code goes only to a device that shows the same number. The code is never written to the log."""
import calendar
import contextlib
import ftplib
import hashlib
import json
import os
import re
import secrets
import socket
import ssl
import struct
import threading
import time
from pathlib import Path
from urllib.parse import quote

import werkstatt_ablage as ABLAGE
import werkstatt_drucker as DR
import werkstatt_einrichtung as E
import werkstatt_x2d_codes as C

DATA = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt'
KONTO, SCHLANGE, STAND, GEHOLT = DATA / 'x2d.json', DATA / 'x2d_schlange.json', DATA / 'x2d_stand.json', ABLAGE.zwischen('vom-drucker')
NUTZER, ZIEL = 'bblp', '/cache'
PORT_MQTT, PORT_FTPS = 8883, 990
TAKT = 20          # (s) a printer that is off is looked for this often
WACH = 30          # (s) MQTT keep-alive
STICK = 1800          # (s) the files on its stick are looked at again by itself, while it does not print
FRAGE = {'pushing': {'sequence_id': '0', 'command': 'pushall'}}          # the only thing ever said to the printer: "tell me your state"
DATEI = re.compile(r'(?![.\-])[^/\\\x00-\x1f\x7f]{1,120}\.gcode\.3mf', re.I)
PFAD = re.compile(r'/(?:cache/)?(?!\.\.?$)[^/\\\x00-\x1f\x7f]{1,200}')
OHNE = re.compile(r'(\.gcode)?\.3mf$|\.gcode$', re.I)

_lock, _ftp_lock = threading.RLock(), threading.Lock()
_wach, _ruf = threading.Event(), threading.Event()          # a new code or address; something to load
_faeden, _gesagt = [], {}
hoerer = []          # (whoever has to know at once what the printer does: f(state, the job's name), OFFLINE when the line is gone. Called on the line itself, so it must not wait for anything)
_ansteher = [0]          # (how many wait for the printer's files right now)
_st = dict(p={}, an=False, grund='', sn='', t=0, seit=0, tuer=None, tuer_t=0, z='', z_t=0, fertig_t=0, fehler='', fehler_t=0, name_fehlt=0, gesichert=0, geschrieben=0, stick_t=0, leer=set(), gemeldet=None)
_auf = {'d': None}


class Aus(OSError):
    """the printer does not answer: off, or not in the network"""


class Spaeter(Aus):
    """it is there, but not for this file now; the sentence says why"""


class CodeFalsch(RuntimeError):
    """it does not take the code"""


class Fremd(RuntimeError):
    """another device answers under this address"""


class Fehler(RuntimeError):
    """a sentence for the page: this will not get better by waiting"""


# ---------------------------------------------------------------- settings and what is kept
def _adresse():
    return str(E.wert('drucker', 'adresse') or '').strip() if DR.da() else ''


def _lies(datei):
    try:
        d = json.loads(datei.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _schreib(datei, d):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = datei.with_name('%s.%x.tmp' % (datei.name, threading.get_ident()))
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, datei)


def _sag(was, text):
    """to the log, but a thing that stays as it is only once"""
    if _gesagt.get(was) != text:
        _gesagt[was] = text
        if text:
            print('x2d: ' + text, flush=True)


def _bereit():
    """'' when the printer can be talked to, else what is missing: adresse, code"""
    k = _lies(KONTO)
    return 'adresse' if not _adresse() else 'code' if not k.get('code') or k.get('falsch') else ''


# ---------------------------------------------------------------- the encrypted line and who is at the other end
def _tls():
    """(the printer's certificate is signed by its maker for its serial number, not for a name in this network: it is checked by that number, _ausweis.
    TLS 1.2: its firmware leaves a 1.3 greeting without an answer, and the file transfer wants the session of the first channel again)"""
    c = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    c.check_hostname = False
    c.verify_mode = ssl.CERT_NONE
    c.maximum_version = ssl.TLSVersion.TLSv1_2
    return c


def seriennummer(der):
    """the name the certificate is made out to (its subject's CN) = the printer's serial number; '' when there is none. Read by hand: the server's Python has no
    library for it, and ssl only hands out the names of certificates it could verify"""
    def teile(a, e):          # (the elements between a and e: kind, start, end)
        out = []
        while a < e:
            art, n, a = der[a], der[a + 1], a + 2
            if n & 128:
                k = n & 127
                n, a = int.from_bytes(der[a:a + k], 'big'), a + k
            out.append((art, a, a + n))
            a += n
        return out
    try:
        rumpf = teile(*teile(*teile(0, len(der))[0][1:])[0][1:])
        rumpf = rumpf[1:] if rumpf[0][0] == 0xA0 else rumpf          # (the version stands in front of newer ones)
        for _, a, e in teile(*rumpf[4][1:]):          # (number, algorithm, who signed it, from when to when, and then whose it is)
            for _, b, f in teile(a, e):
                was, wert = teile(b, f)[:2]
                if der[was[1]:was[2]] == b'\x55\x04\x03':
                    return der[wert[1]:wert[2]].decode('utf-8', 'replace').strip()
    except (IndexError, ValueError):
        pass
    return ''


def _ausweis(sn, k):
    if not sn:
        raise Aus('kein Ausweis')
    if k.get('sn') and k['sn'] != sn:
        raise Fremd('Unter der Adresse des Druckers antwortet ein anderes Gerät.')
    return sn


def _verbinde(adresse, port, zeit=6):
    """an encrypted connection -> (socket, serial number of who answers)"""
    try:
        roh = socket.create_connection((adresse, port), timeout=zeit)
    except OSError as e:
        raise Aus('keine Antwort') from e
    try:
        s = _tls().wrap_socket(roh)
        return s, seriennummer(s.getpeercert(binary_form=True) or b'')
    except (OSError, ValueError) as e:
        roh.close()
        raise Aus('keine Antwort') from e


# ---------------------------------------------------------------- MQTT 3.1.1, as much of it as is needed to listen
def _laenge(n):
    out = bytearray()
    while True:
        n, b = n >> 7, n & 127
        out.append(b | (128 if n else 0))
        if not n:
            return bytes(out)


def _text(s):
    b = s.encode('utf-8')
    return struct.pack('>H', len(b)) + b


def p_anmelden(kennung, nutzer, wort, wach=WACH):
    k = _text('MQTT') + b'\x04\xc2' + struct.pack('>H', wach) + _text(kennung) + _text(nutzer) + _text(wort)          # (level 4; name, password, clean session)
    return b'\x10' + _laenge(len(k)) + k


def p_abonnieren(thema, nr=1):
    k = struct.pack('>H', nr) + _text(thema) + b'\x00'
    return b'\x82' + _laenge(len(k)) + k


def p_frage(sn):
    k = _text('device/%s/request' % sn) + json.dumps(FRAGE).encode()
    return b'\x30' + _laenge(len(k)) + k


PING, ENDE = b'\xc0\x00', b'\xe0\x00'


class Pakete:
    """the byte stream cut into packets: feed(bytes) -> [(kind, flags, body)]"""
    def __init__(self):
        self.b = bytearray()

    def feed(self, neu):
        self.b += neu
        out = []
        while len(self.b) >= 2:
            n = i = 0
            while True:
                if i == 4:
                    raise ValueError('MQTT: Länge')
                if 1 + i >= len(self.b):
                    return out          # (the length itself is not complete yet)
                x = self.b[1 + i]
                n |= (x & 127) << 7 * i
                i += 1
                if not x & 128:
                    break
            if n > 8_000_000:
                raise ValueError('MQTT: %d Bytes' % n)
            if len(self.b) < 1 + i + n:
                break
            out.append((self.b[0] >> 4, self.b[0] & 15, bytes(self.b[1 + i:1 + i + n])))
            del self.b[:1 + i + n]
        return out


def nachricht(flags, rumpf):
    """a PUBLISH body -> (topic, content)"""
    n = struct.unpack_from('>H', rumpf)[0]
    return rumpf[2:2 + n].decode('utf-8', 'replace'), rumpf[2 + n + (2 if flags & 6 else 0):]


def _begruessen(s, k, sn, zeit=8):
    """log in on a fresh connection; the answer is one packet"""
    s.settimeout(zeit)
    s.sendall(p_anmelden('vibefab-' + secrets.token_hex(4), NUTZER, k['code']))
    pakete = Pakete()
    while True:
        b = s.recv(4096)
        if not b:
            raise Aus('aufgelegt')
        alle = pakete.feed(b)
        if alle:
            break
    art, _, rumpf = alle[0]
    if art != 2 or len(rumpf) < 2:
        raise Aus('unklare Antwort')
    if rumpf[1] in (4, 5):          # (only these two say something about the code; 3 is "not now")
        raise CodeFalsch('Der Drucker nimmt den Code nicht an.')
    if rumpf[1]:
        raise Aus('Antwort %d' % rumpf[1])
    return pakete, alle[1:]


def _sitzung(adresse, k):
    """one connection, for as long as it holds. Only the certificate's number decides whether the code is sent at all"""
    s, sn = _verbinde(adresse, PORT_MQTT)
    try:
        _ausweis(sn, k)
        pakete, alle = _begruessen(s, k, sn)
        if k.get('sn') != sn or not k.get('geprueft'):
            _schreib(KONTO, dict(_lies(KONTO), sn=sn, geprueft=round(time.time())))
        s.sendall(p_abonnieren('device/%s/report' % sn))
        s.sendall(p_frage(sn))
        with _lock:
            _st.update(p={}, an=False, grund='', sn=sn, seit=time.time(), tuer=None, name_fehlt=0)
        _sag('linie', 'verbunden')
        _ruf.set()          # (the printer is on: whatever waits can go)
        s.settimeout(5)
        letzt = ping = blick = time.monotonic()
        while True:
            for art, flags, rumpf in alle:
                if art == 3:
                    _neu(nachricht(flags, rumpf)[1])
            alle = []
            try:
                b = s.recv(65536)
                if not b:
                    return
                letzt = time.monotonic()
                alle = pakete.feed(b)
            except TimeoutError:
                pass
            jetzt = time.monotonic()
            if jetzt - ping > WACH / 2:
                s.sendall(PING)
                ping = jetzt
            if jetzt - letzt > 2 * WACH:
                raise Aus('still')          # (its power is gone: nobody closes the line then)
            if _st['name_fehlt'] and time.time() > _st['name_fehlt']:          # (a print started at its display often has no name in the short messages: asked again, seldom)
                _st['name_fehlt'] = time.time() + 300
                s.sendall(p_frage(sn))
            if _wach.is_set() or jetzt - blick > 60:
                blick = jetzt
                if _wach.is_set() or _adresse() != adresse:
                    s.sendall(ENDE)
                    return
    finally:
        s.close()


def _leitung():
    """keeps the line while the printer is on; off, it looks for it every TAKT seconds. With a wrong code it waits for a new one, it never tries again by itself"""
    while True:
        try:
            _wach.clear()
            fehlt = _bereit()
            if not fehlt:
                try:
                    _sitzung(_adresse(), _lies(KONTO))
                    fehlt = 'aus'
                except CodeFalsch:
                    _falsch()
                    fehlt = 'code'
                except Fremd as e:
                    _sag('linie', str(e))
                    fehlt = 'fremd'
                except (OSError, ValueError, struct.error):          # (Aus is one of them)
                    fehlt = 'aus'
            _getrennt(fehlt)
        except Exception as e:
            print('x2d: %s: %s' % (type(e).__name__, _ohne_code(e)), flush=True)
        _wach.wait(TAKT if _st['grund'] == 'aus' else 60)


def _falsch():
    _schreib(KONTO, dict(_lies(KONTO), falsch=True, geprueft=0))
    _sag('linie', 'der Zugangscode stimmt nicht')


def _melde(z, name):
    if _st['gemeldet'] == (z, name):
        return
    _st['gemeldet'] = (z, name)
    for h in hoerer:
        try:
            h(z, name)
        except Exception as e:          # (nobody who listens may break the line)
            print('x2d: %s: %s' % (type(e).__name__, _ohne_code(e)), flush=True)


def _getrennt(grund):
    with _lock:
        war = _st['an']
        if war:
            _sichern(True)
            _st['seit'] = time.time()
        _st.update(an=False, grund=grund, name_fehlt=0)
    if war:
        _sag('linie', 'nicht mehr verbunden')
        _melde('OFFLINE', (_st['gemeldet'] or ('', ''))[1])


def _ohne_code(e):
    c = _lies(KONTO).get('code')
    t = str(e)[:300]
    return t.replace(c, '***') if c else t


def starte():
    """the two threads, once: called by the watcher at the server's start and by whoever needs them first"""
    with _lock:
        if not _faeden:
            for f, n in ((_leitung, 'x2d-linie'), (_lader, 'x2d-lader')):
                _faeden.append(threading.Thread(target=f, name=n, daemon=True))
                _faeden[-1].start()


# ---------------------------------------------------------------- what the printer says
def _mische(alt, neu):
    """it sends what changed: fields go into fields, entries of a list by their id. A slot that comes with nothing but its id was emptied"""
    for k, v in neu.items():
        a = alt.get(k)
        if isinstance(v, dict) and isinstance(a, dict):
            _mische(a, v)
        elif isinstance(v, list) and v and isinstance(a, list) and all(isinstance(x, dict) and ('id' in x or 'node' in x) for x in v):
            nr = lambda x: str(x.get('id', x.get('node')))
            nach = {nr(x): x for x in a if isinstance(x, dict)}
            for x in v:
                e = nach.get(nr(x))
                if e is None:
                    a.append(x)
                elif k == 'tray' and set(x) <= {'id', 'state'}:
                    e.clear()
                    e.update(x)
                else:
                    _mische(e, x)
        else:
            alt[k] = v
    return alt


def tuer_offen(p, sn=''):
    """bit 23 of 'stat' (X2, H2, P2), of 'home_flag' on the X1 (as the Home Assistant integration ha-bambulab reads it). None: not said yet"""
    try:
        if sn[:3] in ('00M', '03W'):          # (X1C, X1E)
            return bool(int(p['home_flag']) & 0x00800000)
        return bool(int(str(p['stat']), 16) & 0x00800000)
    except (KeyError, TypeError, ValueError):
        return None


ZUSTAND = {'RUNNING': ('druckt', 'Druckt'), 'PREPARE': ('druckt', 'Bereitet vor'), 'SLICING': ('druckt', 'Bereitet vor'), 'INIT': ('druckt', 'Startet'), 'PAUSE': ('pause', 'Pause'), 'FINISH': ('fertig', 'Fertig'),
           'FAILED': ('abbruch', 'Abgebrochen'), 'IDLE': ('bereit', 'Bereit')}
SCHRITT = {1: 'Vermisst das Bett', 2: 'Bett heizt', 3: 'Misst Schwingungen', 4: 'Wechselt Filament', 7: 'Düse heizt', 8: 'Misst den Fluss', 9: 'Prüft das Bett', 10: 'Prüft die erste Schicht', 11: 'Prüft die Platte',
           13: 'Sucht den Nullpunkt', 14: 'Reinigt die Düse', 19: 'Misst den Fluss', 22: 'Zieht Filament heraus', 24: 'Lädt Filament', 29: 'Kühlt den Bauraum', 39: 'Misst die Düsen', 40: 'Vermisst das Bett',
           47: 'Vermisst das Bett', 48: 'Vermisst das Bett', 49: 'Heizt den Bauraum', 50: 'Bett kühlt ab', 51: 'Druckt Probelinien', 54: 'Bett heizt', 63: 'Heizt den Bauraum', 73: 'Prüft die Platte', 74: 'Prüft das Bett', 77: 'Bereitet das AMS vor'}


def _neu(roh):
    """one message merged into what is known; what the owner may want to know later gets its time here, not when somebody looks"""
    try:
        d = json.loads(roh).get('print')
    except (ValueError, AttributeError):
        return
    if not isinstance(d, dict) or d.get('command') not in (None, 'push_status'):          # (answers to what others order)
        return
    jetzt = time.time()
    with _lock:
        if len(d) > 40 and not d.get('msg'):
            _st['p'] = d          # (the whole state: what is not in it any more is gone)
        else:
            _mische(_st['p'], d)
        p = _st['p']
        _st['t'] = jetzt
        if 'ams' in d:          # (a slot that stood empty for a moment has another spool in it afterwards)
            _st['leer'] |= {s['fach'] for s in spulen_aus(p) if s['leer'] and s['fach'].startswith('ams')}
        if 'gcode_state' in p:
            _st['an'] = True
        z = str(p.get('gcode_state') or '')
        if z != _st['z']:
            lief = ZUSTAND.get(_st['z'], ('',))[0] in ('druckt', 'pause')
            _st.update(z=z, z_t=jetzt, fertig_t=jetzt if z == 'FINISH' else _st['fertig_t'])
            if not lief and ZUSTAND.get(z, ('',))[0] == 'druckt':
                _st['name_fehlt'] = jetzt + 30
        if p.get('subtask_name') or ZUSTAND.get(z, ('',))[0] not in ('druckt', 'pause'):
            _st['name_fehlt'] = 0
        f = C.druckfehler(d.get('print_error'))
        if f:
            _st.update(fehler=f, fehler_t=jetzt)          # (the number of a stop by hand stands there for two seconds only)
        auf = tuer_offen(p, _st['sn']) if ('stat' in d or 'home_flag' in d) else None
        if auf is not None:
            if _st['tuer'] is not None and auf != _st['tuer']:
                _st['tuer_t'] = jetzt
            _st['tuer'] = auf
        neu = (z, str(p.get('subtask_name') or '').strip())
    if z:
        _melde(*neu)
    _sichern()


def _fach(n, voll=True):
    """where an extruder gets its filament ('snow': unit and slot in one number) -> ams1…, links, rechts; '' for nothing"""
    n = int(n or 0)
    e, f = n >> 8, n & 255
    if n == 255:
        return ''
    if e in (254, 255):          # (slot 255 = none; the filament sensor of the extruder has the last word)
        return ('links' if e == 254 else 'rechts') if f != 255 or voll else ''
    return 'ht%d' % (e - 127) if e >= 128 else 'ams%d' % (e * 4 + f + 1)


def _zahl(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _spule(x, fach, da):
    rfid = next((str(x.get(k)) for k in ('tray_uuid', 'tag_uid') if str(x.get(k) or '').strip('0')), '')          # (a Bambu spool has two tags, one a side: only tray_uuid is the same on both)
    farbe, rest, voll = str(x.get('tray_color') or ''), _zahl(x.get('remain')), _zahl(x.get('tray_weight'))
    art = str(x.get('tray_type') or '')
    return dict(fach=fach, leer=not da, tag=rfid if da else '', stoff=art if da else '', sub_brand=str(x.get('tray_sub_brands') or '') if da else '', tray_info_idx=str(x.get('tray_info_idx') or '') if da else '',
                farbe='#' + farbe[:6].lower() if da and re.fullmatch(r'[0-9A-Fa-f]{8}', farbe) and farbe != '00000000' else None,
                rest_prozent=round(rest) if da and rfid and rest is not None and 0 <= rest <= 100 else None, voll_g=round(voll) if da and voll else None)


def spulen_aus(p):
    """every slot of the printer: its AMS, then the two spools outside. Who feeds which nozzle: the AMS says it itself, outside 254 is left, 255 right"""
    ex = ((p.get('device') or {}).get('extruder') or {})
    steckt = {}
    for e in ex.get('info') or []:
        if isinstance(e, dict) and e.get('snow') is not None:
            f = _fach(e['snow'], bool(int(e.get('info') or 0) & 2))
            steckt[e.get('id')] = '' if int(e['snow']) & 255 == 255 and f != {0: 'rechts', 1: 'links'}.get(e.get('id')) else f
    dran = (int(ex.get('state') or 0) >> 4) & 15          # (0 right, 1 left, 15 while it changes)
    aktiv = steckt.get(dran, '')
    ams, out = p.get('ams') or {}, []
    if not ex:          # (one nozzle, the older way: one number for all, 254 the spool outside, 255 none)
        jetzt = _zahl(ams.get('tray_now'))
        aktiv = '' if jetzt is None or jetzt == 255 else 'links' if jetzt == 254 else _fach(int(jetzt) // 4 << 8 | int(jetzt) % 4)
    eine = not DR.zwei()
    try:
        da = int(str(ams['tray_exist_bits']), 16)
    except (KeyError, ValueError):
        da = None
    for a in ams.get('ams') or []:
        nr = int(_zahl(a.get('id')) or 0)
        try:
            seite = 'links' if eine else {0: 'rechts', 1: 'links'}.get(int(str(a.get('info') or ''), 16) >> 8 & 15, 'links')
        except ValueError:
            seite = 'links'
        for t in a.get('tray') or []:
            i = int(_zahl(t.get('id')) or 0)
            s = int(_zahl(t.get('state')) or 0)
            drin = bool(da >> (nr * 4 + i) & 1) if da is not None and nr < 8 else bool(s & 1) if 'state' in t else bool(t.get('tray_type') or t.get('tray_info_idx'))
            fach = _fach(nr << 8 | i)
            out.append(dict(_spule(t, fach, drin), duese=seite, aktiv=bool(aktiv) and fach == aktiv))
    for t in p.get('vir_slot') or ([p['vt_tray']] if isinstance(p.get('vt_tray'), dict) else []):
        fach = 'links' if eine and str(t.get('id')) in ('254', '255') else {'254': 'links', '255': 'rechts'}.get(str(t.get('id')))
        if fach:          # (there is no sensor on the holder: what was set for it at the printer is all that is known, never how much is left)
            out.append(dict(_spule(t, fach, bool(t.get('tray_type') or t.get('tray_info_idx'))), duese=fach, aktiv=fach == aktiv, rest_prozent=None))
    return out


STAHL, FLUSS = {'00': 'Edelstahl', '01': 'gehärtet', '05': 'Hartmetall'}, {'H': 'High Flow', 'U': 'High Flow für TPU'}


def duesen_aus(p):
    """which nozzles are in: [{seite, mm, art}]. The printer names them by a short code: H for its own kind, S or H for how much
    flows through, two digits for what it is made of"""
    out = []
    for n in ((p.get('device') or {}).get('nozzle') or {}).get('info') or []:
        seite, d = {0: 'rechts', 1: 'links'}.get(n.get('id') if isinstance(n, dict) else None), _zahl(n.get('diameter')) if isinstance(n, dict) else None
        if seite and d:
            m = re.fullmatch(r'H([A-Z])(\d\d)', str(n.get('type') or '').strip())
            out.append(dict(seite=seite if DR.zwei() else '', mm=round(d, 2), art=' · '.join(q for q in (STAHL.get(m[2], ''), FLUSS.get(m[1], '')) if q) if m else ''))
    if not out and _zahl(p.get('nozzle_diameter')):          # (one nozzle, told the old way)
        out = [dict(seite='', mm=round(_zahl(p['nozzle_diameter']), 2), art={'hardened_steel': 'gehärtet', 'stainless_steel': 'Edelstahl'}.get(str(p.get('nozzle_type')), ''))]
    return sorted(out, key=lambda q: q['seite'])


def duesen_drin():
    """{'links': '0.4', 'rechts': '0.6'}: the sizes that are in the printer, from its last word; never waits for it"""
    with _lock:
        l = duesen_aus(_st['p']) if _st['an'] else []
    return {q.get('seite') or 'links': '%.1f' % q['mm'] for q in l or _lies(STAND).get('duesen') or [] if q.get('mm') and (q.get('seite') or not DR.zwei())}


def _grad(n):
    """current value in the low half, target in the high half"""
    n = int(n or 0)
    return [n & 0xFFFF, n >> 16 & 0xFFFF]


def lage():
    """what is known now. grund: '' connected · aus · code · adresse · fremd (another device under this address)"""
    starte()
    with _lock:
        p, s = _st['p'], {k: _st[k] for k in ('an', 'grund', 't', 'seit', 'tuer', 'tuer_t', 'z_t', 'fertig_t', 'fehler', 'fehler_t')}
        out = dict(an=s['an'], grund='' if s['an'] else _bereit() or s['grund'] or 'aus', stand=s['t'], seit=s['seit'])
        if not s['an']:
            return dict(out, z='aus', text='Aus', hms=[], fehler='', spulen=[], tuer=None, tuer_t=s['tuer_t'], z_t=s['z_t'])
        z, text = ZUSTAND.get(str(p.get('gcode_state') or ''), ('bereit', 'Bereit'))
        dev = p.get('device') or {}
        schritt = int(_zahl(p.get('stg_cur')) or 0)
        out.update(z=z, text=text, z_t=s['z_t'], fertig_t=s['fertig_t'], schritt=schritt, schritt_text=SCHRITT.get(schritt, '') if z == 'druckt' else '', name=OHNE.sub('', str(p.get('subtask_name') or '')).strip(), art=str(p.get('print_type') or ''),
                   auftrag='%s|%s' % (p.get('subtask_name') or '', p.get('task_id') or ''), prozent=0 if p.get('gcode_state') in ('PREPARE', 'SLICING') else int(_zahl(p.get('mc_percent')) or 0),
                   rest_min=int(_zahl(p.get('mc_remaining_time')) or 0), schicht=[int(_zahl(p.get('layer_num')) or 0), int(_zahl(p.get('total_layer_num')) or 0)])
        ex = {e.get('id'): _grad(e.get('temp')) for e in ((dev.get('extruder') or {}).get('info') or []) if isinstance(e, dict)}
        bett, raum = ((dev.get('bed') or {}).get('info') or {}).get('temp'), ((dev.get('ctc') or {}).get('info') or {}).get('temp')
        out['grad'] = dict(bett=_grad(bett) if bett is not None else [round(_zahl(p.get('bed_temper')) or 0), round(_zahl(p.get('bed_target_temper')) or 0)],
                           links=ex.get(1) or [round(_zahl(p.get('nozzle_temper')) or 0), round(_zahl(p.get('nozzle_target_temper')) or 0)], rechts=ex.get(0), bauraum=_grad(raum) if raum is not None else None)
        out['spulen'], out['duesen'] = spulen_aus(p), duesen_aus(p)
        a = next((a for a in (p.get('ams') or {}).get('ams') or [] if isinstance(a, dict)), None)
        if a:          # (dry_time: the minutes left, 0 while it does not dry)
            rest = int(_zahl(a.get('dry_time')) or 0)
            out['ams'] = dict(feuchte=round(_zahl(a.get('humidity_raw'))) if _zahl(a.get('humidity_raw')) else None, grad=round(_zahl(a.get('temp'))) if _zahl(a.get('temp')) else None, trocknet=rest > 0, rest_min=rest)
        out['zuordnung'] = [_fach(n, False) for n in p.get('mapping') or [] if isinstance(n, int)]          # (filament 1, 2 … of the job -> slot)
        licht = next((x.get('mode') for x in p.get('lights_report') or [] if x.get('node') == 'chamber_light'), None)
        out.update(licht=None if licht is None else licht == 'on', tuer=s['tuer'], tuer_t=s['tuer_t'], hms=[C.hms(h.get('attr'), h.get('code')) for h in p.get('hms') or [] if isinstance(h, dict)],
                   fehler=C.druckfehler(p.get('print_error')), fehler_zuletzt=s['fehler'], fehler_t=s['fehler_t'])
        return out


def fachname():
    """the spool holders outside; with one nozzle there is no left and right"""
    return {'links': 'links außen', 'rechts': 'rechts außen'} if DR.zwei() else {'links': 'außen'}


def stand():
    """the printer as werkstatt_geraete.drucker describes it, so every page can show it without Home Assistant; None while there is no line to it"""
    l = lage()
    if l['grund'] in ('adresse', 'code', 'fremd'):
        return None
    out = dict(an=l['an'], z=l['z'], text=l.get('schritt_text') or l['text'], werte=[], faecher=[], quelle='netz')
    if not l['an']:
        out['spulen'] = spulen()
        out['faecher'], out['aussen'], out['duesen'] = _faecher(out['spulen']), _aussen(out['spulen']), _lies(STAND).get('duesen') or []
        return out
    if l['z'] in ('druckt', 'pause', 'fertig'):
        out['name'] = l['name'][:80]
    if l['z'] in ('druckt', 'pause'):
        out.update(prozent=l['prozent'], schicht=l['schicht'], rest_min=l['rest_min'])
        if l['rest_min']:
            out['um'] = time.strftime('%H:%M', time.localtime(time.time() + 60 * l['rest_min']))
    for n, k in (('Bett', 'bett'), ('Düse links', 'links'), ('Düse rechts', 'rechts'), ('Bauraum', 'bauraum')) if DR.zwei() else (('Bett', 'bett'), ('Düse', 'links'), ('Bauraum', 'bauraum')):
        g = l['grad'].get(k)
        if g:
            out['werte'].append([n, '%d%s °C' % (g[0], ' / %d' % g[1] if g[1] else '')])
    out['duesen'] = l.get('duesen') or []
    out['faecher'], out['tuer'], out['licht'], out['ams'] = _faecher(l['spulen']), l['tuer'], l['licht'], l.get('ams')
    out['aussen'] = _aussen(l['spulen'])
    for c in ([l['fehler']] if l['fehler'] and l['z'] in ('druckt', 'pause') else []) + l['hms']:
        k = C.klartext(c)
        if k['stufe'] in ('stopp', 'achtung') and k['art'] != 'selbst':
            out['warnung'] = k['titel'] + ('. ' + k['tun'] if k['tun'] else '')
            break
    return out


def leer_gewesen():
    """the slots of the AMS that were empty at some time since this was asked last"""
    with _lock:
        l, _st['leer'] = _st['leer'], set()
    return l


def _am_drucker(x):
    """what the user sets for this spool at the printer's own screen: Bambu's name for the filament, and the color"""
    import werkstatt_archiv as A
    import werkstatt_filamentdb as FD
    try:
        p = re.split(r'\s*@', str(FD.fuer_slicer(x).get('profil') or ''))[0]
    except (OSError, ValueError, KeyError, TypeError):
        p = ''
    return ', '.join(q for q in (p or A.familie(x.get('stoff')), str(x.get('farbname') or A.farbname(x.get('farbe') or '') or '').lower()) if q)


def _aussen(l):
    """the two holders outside, as the pages show them"""
    return [dict(f, fach=s['fach'], name=fachname()[s['fach']] if f['leer'] else f['name'], ort=fachname()[s['fach']]) for s, f in ((s, _faecher([s])[0]) for s in l if s['fach'] in fachname())]


def faecher_sagt():
    """{'ams1': 'PETG|#fabbcb', 'rechts': 'PLA|#f98c36', …}: what the printer has for each slot and holder ('' nothing), from its last word; never waits for it"""
    with _lock:
        l = spulen_aus(_st['p']) if _st['an'] else []
    return {s['fach']: '' if s.get('leer') else '%s|%s' % (s.get('stoff') or '', s.get('farbe') or '') for s in l or _lies(STAND).get('spulen') or [] if s.get('fach')}


def aussen_sagt():
    """the same for the holders outside. It is all the printer knows of them: there is no reader and no scale"""
    return {f: s for f, s in faecher_sagt().items() if f in fachname()}


def im_drucker(d):
    """the spools in the printer for every page that shows them: the four of the AMS, then the two outside that hold one. A slot whose chip the printer cannot read holds the spool the user has assigned to it (werkstatt_bestand.in_fach); sag: what the printer itself does not know of it yet, it takes that only from its own screen. Outside there is no chip, only the kind and the color set at the printer; where exactly one spool
    of the stock matches, it is that one, until the user says which one hangs there. The right holder always stands there: that nozzle is fed from nowhere else"""
    l = [dict(f) for f in (d or {}).get('faecher') or []] + [dict(f) for f in (d or {}).get('aussen') or []]
    if l:
        import werkstatt_archiv as A
        import werkstatt_bestand as S
        try:
            alle = S.liste('filament')
        except (OSError, ValueError):
            alle = []
        frei = [x for x in alle if not x.get('tag') and (x.get('rest_g') or 0) > 0]
        for f in l:
            x = next((x for x in alle if f.get('ort') and f.get('fach') and x.get('fach') == f['fach'] and x.get('hand') == f['fach']), None)
            if x:          # (the user has said so. What it is set to there only matters when it is another kind of plastic: that would print too hot or too cold)
                kennt = f.get('leer') or not f.get('art') or A.familie(f['art']) == A.familie(x.get('stoff'))
                f.update(ding=x['id'], art=x.get('stoff') or f.get('art'), name=x.get('name') or f['name'], farbe=x.get('farbe') or f.get('farbe'), rest=round(100 * (x.get('rest_g') or 0) / (x.get('voll_g') or 1000)), rest_g=round(x.get('rest_g') or 0), hand=True, leer=False,
                         sag='' if kennt else _am_drucker(x))
                continue
            if f.get('art') in ('?', 'Unbekannt'):          # (Home Assistant's word for a spool without a chip)
                f.update(art='', name='Unbekannt')
            x = next((x for x in alle if x.get('fach') == 'ams%s' % f.get('nr')), None) if not f.get('ort') and not f.get('leer') else None
            if x:
                f['ding'] = x['id']
                if not x.get('tag') or x.get('hand') == x['fach']:
                    kennt = bool(f.get('art')) and A.familie(f['art']) == A.familie(x.get('stoff')) and (not f.get('farbe') or not x.get('farbe') or A.abstand(f['farbe'], x['farbe']) < 25)
                    f.update(art=x.get('stoff') or f.get('art'), name=x.get('name') or f.get('name'), farbe=x.get('farbe') or f.get('farbe'), rest=round(100 * (x.get('rest_g') or 0) / (x.get('voll_g') or 1000)), rest_g=round(x.get('rest_g') or 0),
                             hand=True, sag='' if kennt else _am_drucker(x))
            if f.get('ort') and f.get('farbe') and not f.get('leer'):
                k = [x for x in frei if A.familie(x.get('stoff')) == A.familie(f.get('art')) and x.get('farbe') and A.abstand(x['farbe'], f['farbe']) < 14]
                k = k if len(k) < 2 else [x for x in k if A.abstand(x['farbe'], f['farbe']) < 5]
                if len(k) == 1:
                    f.update(rest=round(100 * k[0]['rest_g'] / (k[0].get('voll_g') or 1000)), rest_g=round(k[0]['rest_g']), ding=k[0]['id'], name=k[0].get('name') or f['name'])
    return [f for f in l if not (f.get('ort') and f.get('leer') and f.get('fach') != 'rechts')]


def _faecher(l):
    return [dict(nr=int(s['fach'][3:]) if s['fach'].startswith('ams') else 0, name='Leer' if s['leer'] else s['sub_brand'] or s['stoff'] or 'Unbekannt', art=s['stoff'], farbe=s['farbe'], rest=s['rest_prozent'],
                 aktiv=s['aktiv'], leer=s['leer']) for s in l if s['fach'].startswith('ams') or len(l) == 1]


def _sichern(jetzt=False):
    """the spools stay readable while the printer is off: looked at once a minute, written when they changed, every ten minutes and at the end"""
    t = time.time()
    with _lock:
        if not _st['an'] or (not jetzt and t - _st['gesichert'] < 60):
            return
        _st['gesichert'] = t
        l, m, alt = spulen_aus(_st['p']), duesen_aus(_st['p']), _lies(STAND)
        if l and (jetzt or t - _st['geschrieben'] > 600 or alt.get('spulen') != l or alt.get('duesen') != m):
            _st['geschrieben'] = t
            _schreib(STAND, dict(t=round(_st['t']), quelle='netz', spulen=l, duesen=m))


def spulen():
    """[{fach, tag, stoff, sub_brand, tray_info_idx, farbe, rest_prozent, voll_g, aktiv, duese, leer, t}] from the printer, from Home Assistant where that
    is the only way to it, else the last answer that was kept (t says from when)"""
    starte()
    with _lock:
        an, l, t = _st['an'], spulen_aus(_st['p']) if _st['an'] else [], _st['t']
    if not l and _bereit():
        l, t = _spulen_ha()
        an = bool(l)
        if l and _lies(STAND).get('spulen') != l:
            _schreib(STAND, dict(t=round(t), quelle='ha', spulen=l, duesen=_lies(STAND).get('duesen') or []))
    if not l:
        d = _lies(STAND)
        l, t, an = [s for s in d.get('spulen') or [] if isinstance(s, dict) and s.get('fach')], d.get('t') or 0, False
    return [dict(s, aktiv=bool(s.get('aktiv')) and an, t=round(t)) for s in l]


def _spulen_ha():
    """the same out of the AMS sensors of Home Assistant (their attributes carry all of it); the spools outside only if geraete.json names their sensors: drucker.aussen {links, rechts}"""
    import werkstatt_geraete as G
    try:
        cfg = G._cfg()
        d = cfg.get('drucker') or {}
        namen = {'ams%d' % (i + 1): e for i, e in enumerate(d.get('faecher') or [])} | {k: e for k, e in (d.get('aussen') or {}).items() if k in fachname()}
        if not namen or not G._token():
            return [], 0
        c = G._verbindung(cfg)
        try:
            z = {k: G._ruf(c, 'GET', '/api/states/' + quote(e)) or {} for k, e in namen.items()}
        finally:
            c.close()
    except (G.Fern, ValueError):
        return [], 0
    out = []
    for k, e in z.items():
        a = e.get('attributes') or {}
        if e.get('state') in G.WEG:
            continue
        x = dict(tray_uuid=a.get('tray_uuid'), tag_uid=a.get('tag_uid'), tray_type=a.get('type'), tray_sub_brands=a.get('name'), tray_info_idx=a.get('filament_id'), tray_color=str(a.get('color') or '').lstrip('#'),
                 remain=a.get('remain'), tray_weight=a.get('tray_weight'))
        out.append(dict(_spule(x, k, not a.get('empty') and str(e.get('state')).lower() not in ('empty', 'leer')), duese='rechts' if k == 'rechts' else 'links', aktiv=bool(a.get('active'))))
    return out, time.time()


# ---------------------------------------------------------------- the files on its stick
class Ftps(ftplib.FTP_TLS):
    """FTPS as the printer speaks it (vsFTPd): encrypted from the first byte, the data channel in the session of the first one, and after an upload a
    word of goodbye (close_notify): without it the printer throws the file away (426). Its own goodbye is not waited for"""
    _s = None

    @property
    def sock(self):
        return self._s

    @sock.setter
    def sock(self, v):
        if v is not None and not isinstance(v, ssl.SSLSocket):
            try:
                v = self.context.wrap_socket(v)
            except BaseException:
                v.close()
                raise
        self._s = v

    def ntransfercmd(self, cmd, rest=None):
        c, n = ftplib.FTP.ntransfercmd(self, cmd, rest)
        try:
            return self.context.wrap_socket(c, server_hostname=self.host, session=self.sock.session), n
        except BaseException:
            c.close()
            raise

    @staticmethod
    def _tschuess(c):
        c.settimeout(5)
        try:
            c.unwrap()
        except OSError:          # (ssl.SSLError is one)
            pass

    def schicke(self, ziel, quelle, melde):
        self.voidcmd('TYPE I')
        n = 0
        with self.transfercmd('STOR ' + ziel) as c:
            while b := quelle.read(65536):
                c.sendall(b)
                n += len(b)
                melde(n)
            self._tschuess(c)
        return self.voidresp()

    def lies(self, befehl, melde, art='I', ab=0):
        """ab: go on behind so many bytes"""
        self.voidcmd('TYPE ' + art)
        with self.transfercmd(befehl, ab or None) as c:
            while b := c.recv(65536):
                melde(b)
            self._tschuess(c)
        return self.voidresp()

    def groesse(self, pfad):
        """bytes, None when there is no such file"""
        self.voidcmd('TYPE I')
        try:
            return self.size(pfad)
        except ftplib.error_perm as e:
            if str(e)[:3] == '550':
                return None
            raise


@contextlib.contextmanager
def _dran():
    """one after the other. Who fetches something big looks at wartet() while it does, and lets the others go first"""
    with _lock:
        _ansteher[0] += 1
    try:
        _ftp_lock.acquire()
    finally:
        with _lock:
            _ansteher[0] -= 1
    try:
        yield
    finally:
        _ftp_lock.release()


def wartet():
    """does anybody wait for the printer's files right now?"""
    return _ansteher[0] > 0


@contextlib.contextmanager
def _ftps():
    """one session at a time. The code goes over it only after the printer has shown its number: on this connection, and on MQTT's where that is known"""
    fehlt = _bereit()
    if fehlt == 'adresse':
        raise Fehler('Die Adresse des Druckers fehlt in den Einstellungen.')
    if fehlt:
        raise CodeFalsch('Der Zugangscode fehlt.')
    k, adresse = _lies(KONTO), _adresse()
    with _dran():
        if not _st['an']:          # (MQTT is connected: that is the look already)
            s, sn = _verbinde(adresse, PORT_MQTT)
            s.close()
            _ausweis(sn, k)
        f = Ftps(context=_tls(), timeout=8)
        try:
            try:
                f.connect(adresse, PORT_FTPS)
                sn = seriennummer(f.sock.getpeercert(binary_form=True) or b'')
                if k.get('sn') and sn != k['sn'] and re.fullmatch(r'[0-9A-Z]{15}', sn):
                    raise Fremd('Unter der Adresse des Druckers antwortet ein anderes Gerät.')
            except (OSError, EOFError, ftplib.Error) as e:
                raise Aus('keine Antwort') from e
            try:
                f.login(NUTZER, k['code'])
            except ftplib.error_perm as e:
                if str(e)[:3] == '530':
                    raise CodeFalsch('Der Drucker nimmt den Code nicht an.') from None          # (without the server's own words: some repeat what was typed)
                raise Aus('keine Antwort') from None
            f.prot_p()
            f.timeout = 90          # (a slow stick needs its time after the last byte)
            f.sock.settimeout(90)
            yield f
        finally:
            try:
                f.sock and f.sock.settimeout(4)
                f.quit()
            except (OSError, EOFError, ftplib.Error, AttributeError):
                f.close()


@contextlib.contextmanager
def _fuer_seite():
    """the same for whoever shows it: what goes wrong with the printer becomes one plain sentence (Fehler, a RuntimeError)"""
    try:
        with _ftps() as f:
            yield f
    except Aus as e:
        raise Fehler('Der Drucker ist aus oder nicht im Netz.') from e
    except CodeFalsch as e:
        if not _bereit():
            _falsch()
            _wach.set()
        raise Fehler(str(e)) from None
    except (OSError, EOFError, ftplib.Error) as e:
        print('x2d: %s: %s' % (type(e).__name__, _ohne_code(e)), flush=True)
        raise Fehler('Der Drucker hat abgebrochen. Nochmal versuchen.') from e


ZEILE = re.compile(r'(\S)\S{9}\S?\s+\d+\s+\S+\s+\S+\s+(\d+)\s+([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{4}|\d{1,2}:\d{2})\s(.+)')
MONATE = dict(zip('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(), range(1, 13)))


def zeile(text, jetzt=None):
    """one line of LIST -> (kind, name, bytes, time) or None. The printer writes universal time, and the year only for old files"""
    m = ZEILE.fullmatch(text.rstrip('\r\n'))
    if not m or m[3] not in MONATE:
        return None
    jetzt = jetzt or time.time()
    if ':' in m[5]:
        std, mi = map(int, m[5].split(':'))
        jahr = time.gmtime(jetzt).tm_year
        t = calendar.timegm((jahr, MONATE[m[3]], int(m[4]), std, mi, 0))
        if t > jetzt + 86400:
            t = calendar.timegm((jahr - 1, MONATE[m[3]], int(m[4]), std, mi, 0))
    else:
        t = calendar.timegm((int(m[5]), MONATE[m[3]], int(m[4]), 0, 0, 0))
    return m[1], m[6], int(m[2]), t


def _dateien(f):
    unsere, out, voll = _q()['unsere'], [], False
    for ordner in (ZIEL, ''):
        b = bytearray()
        f.lies('LIST ' + (ordner or '/'), b.extend, 'A')
        for t in b.decode('utf-8', 'replace').splitlines():
            z = zeile(t)
            voll = voll or bool(z)
            if z and z[0] == '-' and not z[1].startswith('.'):
                out.append(dict(name=z[1], pfad='%s/%s' % (ordner, z[1]), groesse=z[2], t=z[3], unsere=bool(ordner) and unsere.get(z[1], {}).get('groesse') == z[2]))
    if voll:          # (not even a folder in it: the stick is not there, or not yet. What was on it is still on it)
        with _lock:
            alt, neu = _q()['stick'], {x['pfad']: [x['groesse'], x['t']] for x in out}
            _q()['stick'] = dict(t=round(time.time()), dateien=neu)
            if neu != alt['dateien'] or not alt['t']:
                _merk()
    return out


def _faellig():
    """time to look at the stick without being asked? A minute after the printer came on, then seldom, and not while it prints"""
    t, s = time.time(), _q()['stick']['t']
    if not _st['an'] or _bereit() or t - _st['seit'] < 60 or t - _st['stick_t'] < 300:
        return False
    return s < _st['seit'] or (t - s > STICK and ZUSTAND.get(_st['z'], ('',))[0] not in ('druckt', 'pause'))


def _wird_gedruckt(name):
    """True, False, None = it cannot be seen just now (then nothing is overwritten and nothing deleted)"""
    l = lage()
    if not l['an']:
        return None
    if l['z'] not in ('druckt', 'pause'):
        return False
    if not l['name']:
        return None
    return _stamm(name) == _stamm(l['name'])


def _stamm(name):
    return OHNE.sub('', str(name or '')).strip().lower()


def datei_stand(namen):
    """how far each of these print files is -> {name: {stufe, prozent, t, groesse, unklar}}. Out of what is known anyway (the queue, the last look at the stick, the
    printer's state), without a call to the printer, so a page may ask as often as it likes.
      stufe     nicht_geladen, wartet, laedt (prozent), auf_der_maschine, laeuft (prozent)
      t         when it was put there; groesse: its bytes there. A file that was sliced anew since is not the one on the machine
      unklar    the stick was never seen yet, so 'nicht_geladen' is only the best guess"""
    l, out = lage(), {}
    druckt = _stamm(l['name']) if l['an'] and l['z'] in ('druckt', 'pause') else ''
    with _lock:
        q = _q()
        reihe, stick = {e['name']: e for e in q['eintraege'] if e['z'] in ('wartet', 'laedt')}, q['stick']
        for n in dict.fromkeys(str(n) for n in namen or []):
            u, da, e = q['unsere'].get(n) or {}, stick['dateien'].get(ZIEL + '/' + n) or stick['dateien'].get('/' + n), reihe.get(n)
            if da and u and not u.get('ganz') and da[0] != u['groesse']:          # (half of it: that upload broke off)
                da = None
            x = dict(stufe='auf_der_maschine' if da else 'nicht_geladen', prozent=None, t=(u['t'] if u.get('groesse') == da[0] else da[1]) if da else None, groesse=da[0] if da else None, unklar=not da and not stick['t'])
            if druckt and _stamm(n) == druckt:
                x.update(stufe='laeuft', prozent=l['prozent'], unklar=False)
            elif e:
                x.update(stufe=e['z'], prozent=e.get('prozent') or 0 if e['z'] == 'laedt' else None, t=None, groesse=None, unklar=False)
            out[n] = x
    return out


def herkunft(name):
    """a print's name (the printer leaves the ending out) -> {datei, projekt, pfad}: the file, and the project vibeFab loaded it from ('' when it came another way)"""
    k = _stamm(name)
    with _lock:
        q = _q()
        da = {p.rsplit('/', 1)[1]: v for p, v in q['stick']['dateien'].items()}
        datei = next((n for n in [*q['unsere'], *da] if _stamm(n) == k), '')
        u = q['unsere'].get(datei) or {}
        if datei in da and da[datei][0] != u.get('groesse'):          # (somebody else has put another one there since)
            u = {}
        return dict(datei=datei or str(name or ''), projekt=u.get('projekt') or '', pfad=u.get('pfad') or '')


def liste():
    """[{name, pfad, groesse, t, unsere, druckt}] of the single files in /cache and in the root, newest first"""
    with _fuer_seite() as f:
        l = _dateien(f)
    return sorted((dict(x, druckt=_wird_gedruckt(x['name']) is True) for x in l), key=lambda x: -x['t'])


def _pfad(name):
    p = str(name or '')
    p = p if p.startswith('/') else ZIEL + '/' + p
    if not PFAD.fullmatch(p):
        raise ValueError('Diese Datei gibt es nicht.')
    return p


def holen(name, ziel=None):
    """one file from the stick ('/cache/x', '/x', or a bare name = /cache) -> its Path here: ziel, or a small store of the last twenty"""
    p = _pfad(name)
    ziel = Path(ziel) if ziel else GEHOLT / p.rsplit('/', 1)[1]
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_name(ziel.name + '.%s.teil' % secrets.token_hex(4))
    try:
        with _fuer_seite() as f:
            soll = f.groesse(p)
            if soll is None:
                raise LookupError('Diese Datei liegt nicht mehr auf dem Drucker.')
            with open(tmp, 'wb') as aus:
                f.lies('RETR ' + p, aus.write)
        if tmp.stat().st_size != soll:
            raise Fehler('Die Datei kam nicht ganz an. Nochmal versuchen.')
        os.replace(tmp, ziel)
    finally:
        tmp.unlink(missing_ok=True)
    if ziel.parent == GEHOLT:
        for alt in sorted((x for x in GEHOLT.iterdir() if x.is_file()), key=lambda x: -x.stat().st_mtime)[20:]:
            alt.unlink(missing_ok=True)
    return ziel


def loeschen(pfade):
    """single files off the stick -> {weg: [...], nicht: {path: why}}. Only what stands in the listing as a file, only /cache and the root; what is being
    printed stays, and while nobody can see what the printer does, everything stays"""
    l = list(dict.fromkeys(_pfad(p) for p in pfade or []))
    if not l or len(l) > 200:
        raise ValueError('Nichts gewählt.')
    weg, nicht = [], {}
    with _fuer_seite() as f:
        da = {x['pfad'] for x in _dateien(f)}
        for p in l:
            name = p.rsplit('/', 1)[1]
            druckt = _wird_gedruckt(name)          # (asked for each one, right before it goes)
            if p not in da:
                nicht[p] = 'Liegt nicht mehr auf dem Drucker.'
            elif druckt is None:
                nicht[p] = 'Gerade ist nicht zu sehen, was der Drucker macht.'
            elif druckt:
                nicht[p] = 'Wird gerade gedruckt.'
            else:
                try:
                    f.delete(p)
                    weg.append(p)
                    if p.startswith(ZIEL + '/'):          # (while the line is still held: the next upload may bring the same name)
                        _q()['unsere'].pop(name, None)
                    _q()['stick']['dateien'].pop(p, None)
                except (ftplib.error_perm, ftplib.error_reply):
                    nicht[p] = 'Der Drucker löscht sie nicht.'
    if weg:
        _merk()
        print('x2d: gelöscht: %s' % ', '.join(weg)[:600], flush=True)
    return dict(weg=weg, nicht=nicht)


# ---------------------------------------------------------------- the queue: what goes onto the printer
def _q():
    """{eintraege: [{id, pfad, name, projekt, z: wartet|laedt|da|fehler, …}], unsere: {name: {groesse, sha, t, projekt, pfad}}: what vibeFab itself put on the
    stick, stick: {t, dateien: {path: [bytes, time]}}: all that lay on it when it was last seen (t 0: never), raeumen: {name: its newer version}: what still has to leave the stick}"""
    with _lock:
        if _auf['d'] is None:
            d = _lies(SCHLANGE)
            d = dict(eintraege=[e for e in d.get('eintraege') or [] if isinstance(e, dict) and e.get('id') and e.get('name')], unsere=d.get('unsere') or {},
                     stick=d.get('stick') or dict(t=0, dateien={}), raeumen=d.get('raeumen') or {})
            for e in d['eintraege']:
                if e.get('z') == 'laedt':          # (the server went down in the middle: from the start)
                    e.update(z='wartet', prozent=0)
            _auf['d'] = d
        return _auf['d']


def _merk(e=None, **k):
    with _lock:
        d = _q()
        if e is not None:
            e.update(k)
        fertig = [x for x in d['eintraege'] if x['z'] in ('da', 'fehler')]
        for x in sorted(fertig, key=lambda x: -(x.get('ende') or 0))[30:]:
            d['eintraege'].remove(x)
        _schreib(SCHLANGE, d)


def _zeig(e):
    z = 'code' if e['z'] == 'wartet' and _bereit() else e['z']
    text = {'wartet': e.get('text') or 'Geht los, sobald der Drucker an ist', 'code': 'Der Drucker will einmal seinen Code', 'da': 'Start am Drucker', 'laedt': '', 'fehler': e.get('text') or 'Das ging nicht'}[z]
    druckt = None
    if z == 'da':          # (it lies there and is being printed: "Start am Drucker" would be nonsense)
        l = lage()
        if l.get('z') in ('druckt', 'pause') and l.get('name') and OHNE.sub('', e['name']) == l['name']:
            druckt, text = l.get('prozent') or 0, ''
    return dict(id=e['id'], name=e['name'], projekt=e.get('projekt') or '', z=z, druckt=druckt, text=text, prozent=e.get('prozent') or 0, t=e.get('t'), ende=e.get('ende'), gewartet=e.get('gewartet') or 0, statt=e.get('statt') or [])


def laden(pfad, name=None, projekt='', statt=(), vor=''):
    """puts a print file on the printer (never starts it) -> its entry in the queue. The same name again replaces the older order; statt: names of older versions that go when this one is there.
    vor: where the very same file lies on the stick by now. It goes and comes again, because the printer's own list has the newest on top"""
    f = Path(pfad)
    name = str(name or f.name)
    if not DATEI.fullmatch(name):
        raise ValueError('Diese Datei kann der Drucker nicht lesen.')
    try:
        with open(f, 'rb') as x:
            kopf = x.read(4)
    except OSError as e:
        raise ValueError('Die Druckdatei ist nicht mehr da.') from e
    if kopf != b'PK\x03\x04':
        raise ValueError('Das ist keine Druckdatei.')
    with _lock:
        d = _q()
        if any(e['name'] == name and e['z'] == 'laedt' for e in d['eintraege']):
            raise ValueError('Diese Datei wird gerade geladen.')
        statt = {str(n) for n in statt or ()} - {name}
        for e in [e for e in d['eintraege'] if e['z'] == 'wartet' and (e['name'] == name or e['name'] in statt)]:          # (an older version that still waits need not go there at all; what it was to replace goes with it)
            statt |= set(e.get('statt') or []) - {name}
        d['eintraege'] = [e for e in d['eintraege'] if e['name'] != name and not (e['z'] == 'wartet' and e['name'] in statt)]
        d['raeumen'].pop(name, None)
        e = dict(id=secrets.token_hex(6), pfad=str(f), name=name, projekt=str(projekt or '')[:80], z='wartet', prozent=0, text='', t=time.time(), ende=None, versuche=0, statt=sorted(statt), **(dict(vor=_pfad(vor)) if vor else {}))
        d['eintraege'].append(e)
        _merk()
    starte()
    _ruf.set()
    return _zeig(e)


def weg(ident):
    """an entry taken back; what is on its way right now is there in seconds"""
    with _lock:
        d = _q()
        e = next((e for e in d['eintraege'] if e['id'] == ident), None)
        if e and e['z'] == 'laedt':
            raise ValueError('Diese Datei wird gerade geladen.')
        if e:
            d['eintraege'].remove(e)
            _merk()


def _fort(e):
    """loaded once, and the stick has been seen since without it: deleted at the printer or by hand. "Liegt auf dem Drucker · Start am Drucker" would send the user there for nothing"""
    s = _q()['stick']
    return e['z'] == 'da' and s['t'] > (e.get('ende') or 0) and not any(p + e['name'] in s['dateien'] for p in (ZIEL + '/', '/'))


def schlange():
    with _lock:
        return [_zeig(e) for e in _q()['eintraege'] if not _fort(e)]


def kennt(name):
    """did vibeFab ever put this file on the printer, or is it on its way there?"""
    with _lock:
        q = _q()
        return name in q['unsere'] or any(e['name'] == name for e in q['eintraege'])


def veraltet(name):
    """the newer version of a print file that lies on the stick only until it may be deleted, else ''"""
    with _lock:
        return next((neu for n, neu in _q()['raeumen'].items() if _stamm(n) == _stamm(name)), '')


def _raeume():
    """the older versions whose successor has arrived leave the stick: only what vibeFab itself put there, never what is being printed, and nothing while nobody can see what the printer does"""
    with _lock:
        offen = list(_q()['raeumen'])
    if not offen or not _st['an'] or _bereit():
        return
    offen = [n for n in offen if _wird_gedruckt(n) is False]
    if not offen:
        return
    weg = []
    with _ftps() as c:
        for n in offen:
            p, u = ZIEL + '/' + n, _q()['unsere'].get(n)
            da = c.groesse(p)
            if da is not None and u and (da == u['groesse'] or not u.get('ganz')):
                if _wird_gedruckt(n) is not False:
                    continue
                c.delete(p)
                weg.append(n)
            with _lock:          # (it is gone, or somebody else has put another one there under this name: that one stays)
                q = _q()
                q['raeumen'].pop(n, None)
                if da is None or n in weg:
                    q['unsere'].pop(n, None)
                    q['stick']['dateien'].pop(p, None)
    _merk()
    if weg:
        print('x2d: alte Fassung gelöscht: %s' % ', '.join(weg)[:600], flush=True)


_blicke = {}          # (name -> when a page last asked for it: whoever is looking needs no notice)


def kurz(name=''):
    """for the button of the slicer: is there a printer to load onto, and how far is this file"""
    starte()
    if name:
        _blicke[str(name)] = time.time()
    with _lock:
        e = next((_zeig(e) for e in reversed(_q()['eintraege']) if e['name'] == name and not _fort(e)), None)
        fehlt, k = _bereit(), _lies(KONTO)
        return dict(fehlt=fehlt, falsch=bool(k.get('falsch')), geprueft=bool(k.get('geprueft')), an=_st['an'], grund=_st['grund'] if not _st['an'] else '', z=ZUSTAND.get(_st['z'], ('',))[0] if _st['an'] else 'aus', eintrag=e)


def geschaut(name, zeit=20):
    return time.time() - _blicke.get(name, 0) < zeit


def _lade(e):
    f = Path(e['pfad'])
    if not f.is_file():
        raise Fehler('Die Druckdatei ist nicht mehr da.')
    soll, h = f.stat().st_size, hashlib.sha256()
    with open(f, 'rb') as x:
        while b := x.read(1 << 20):
            h.update(b)
    sha, name, ziel = h.hexdigest(), e['name'], ZIEL + '/' + e['name']
    with _ftps() as c:
        try:
            c.mkd(ZIEL)
        except ftplib.error_perm:          # (it is there already)
            pass
        if e.get('vor'):          # (once more, to stand on top of the printer's list: the old one goes first, but only the same file, never under a print, and never blindly)
            if c.groesse(e['vor']) == soll:
                druckt = _wird_gedruckt(name)
                if druckt is not False:
                    raise Spaeter('Wird gerade gedruckt, kommt danach nach oben' if druckt else 'Wartet, bis zu sehen ist, was der Drucker macht')
                c.delete(e['vor'])
                with _lock:
                    _q()['stick']['dateien'].pop(e['vor'], None)
                    if e['vor'] == ziel:
                        _q()['unsere'].pop(name, None)
            _merk(e, vor='')          # (from here on it is an upload like any other: when it breaks off, it is tried again)
        da, alt = c.groesse(ziel), _q()['unsere'].get(name)
        if da is not None and not (alt and (da == alt['groesse'] or not alt.get('ganz'))):          # (another size than the one vibeFab put there: somebody else's by now)
            raise Fehler('Auf dem Drucker liegt schon eine andere Datei mit diesem Namen.')
        if da is not None and da == soll and alt.get('ganz') and alt.get('sha') == sha:
            with _lock:
                _q()['stick']['dateien'].setdefault(ziel, [soll, alt['t']])
            return 0
        if da is not None:          # (its own older one is replaced, but never under a print, and never blindly)
            druckt = _wird_gedruckt(name)
            if druckt is not False:
                raise Spaeter('Wird gerade gedruckt, lädt danach' if druckt else 'Wartet, bis zu sehen ist, was der Drucker macht')
        with _lock:
            _q()['unsere'][name] = dict(groesse=soll, sha=sha, t=round(time.time()), ganz=False, projekt=e.get('projekt') or '', pfad=e['pfad'])
        _merk(e, z='laedt', prozent=0, text='')

        def melde(n):
            e['prozent'] = min(99, int(100 * n / (soll or 1)))
        with open(f, 'rb') as x:
            c.schicke(ziel, x, melde)
        if c.groesse(ziel) != soll:
            raise OSError('nicht ganz angekommen')
        with _lock:
            _q()['unsere'][name].update(ganz=True, t=round(time.time()))
            _q()['stick']['dateien'][ziel] = [soll, round(time.time())]
    return soll


def _lader():
    """one file after the other; a printer that is off costs nothing but a look every TAKT seconds"""
    while True:
        _ruf.clear()
        with _lock:          # (the one that was tried longest ago: a file that has to wait holds up no other)
            e = min((e for e in _q()['eintraege'] if e['z'] == 'wartet'), key=lambda e: e.get('dran') or 0, default=None)
        if not e or _bereit():
            if _q()['raeumen'] and _st['an'] and time.time() - _st.get('raeum_t', 0) > TAKT:
                _st['raeum_t'] = time.time()
                try:
                    _raeume()
                except Exception as x:          # (another time)
                    _sag('raeumen', 'Alte Fassung: %s' % _ohne_code(x))
            if _faellig():
                _st['stick_t'] = time.time()
                try:
                    with _fuer_seite() as f:
                        _dateien(f)
                except Exception as x:          # (another time; this thread has to live)
                    _sag('stick', 'Dateiliste: %s' % _ohne_code(x))
            _ruf.wait(TAKT if _q()['raeumen'] and _st['an'] else 60)
            continue
        t0 = e['dran'] = time.time()
        try:
            n = _lade(e)
            with _lock:          # (it has arrived: now, and only now, the older ones may go)
                _q()['raeumen'].update({alt: e['name'] for alt in e.get('statt') or [] if alt != e['name']})
                _st['raeum_t'] = 0
            _merk(e, z='da', prozent=100, ende=time.time(), gewartet=round(t0 - e['t']), text='')
            print('x2d: %s liegt auf dem Drucker (%d KB, %.0f s)' % (e['name'], n // 1024, time.time() - t0), flush=True)
            continue
        except CodeFalsch:
            _falsch()
            _wach.set()
            _merk(e, z='wartet')
            continue
        except (Fehler, Fremd) as x:
            _merk(e, z='fehler', text=str(x), ende=time.time())
            print('x2d: %s: %s' % (e['name'], x), flush=True)
            continue
        except Aus as x:
            _merk(e, z='wartet', prozent=0, text=str(x) if isinstance(x, Spaeter) else '')
        except (OSError, EOFError, ftplib.Error) as x:          # (it answered, then something broke: a few more times. Right after switching on, its stick is not there yet)
            v, voll = e.get('versuche', 0) + 1, str(x)[:3] in ('452', '552')
            _merk(e, z='fehler' if voll or v >= 8 else 'wartet', versuche=v, prozent=0, ende=time.time() if voll or v >= 8 else None,
                  text='Auf dem Drucker ist kein Platz mehr.' if voll else 'Der Drucker nimmt die Datei nicht an. Steckt der USB-Stick?' if isinstance(x, ftplib.error_perm) else 'Das Laden bricht immer wieder ab.' if v >= 8 else 'Nochmal …')
            print('x2d: %s, Versuch %d: %s: %s' % (e['name'], v, type(x).__name__, _ohne_code(x)), flush=True)
        except Exception as x:
            _merk(e, z='fehler', text='Das ging nicht.', ende=time.time())
            print('x2d: %s: %s: %s' % (e['name'], type(x).__name__, _ohne_code(x)), flush=True)
            continue
        _ruf.wait(TAKT)


# ---------------------------------------------------------------- the code from its display
def einrichten(code):
    """tried at once when the printer is on; off, it is kept and tried when it answers"""
    c = re.sub(r'\s', '', str(code or ''))
    if not re.fullmatch(r'[0-9A-Za-z]{8}', c):
        raise ValueError('Der Code hat 8 Zeichen.')
    adresse = _adresse()
    if not adresse:
        raise ValueError('Die Adresse des Druckers fehlt in den Einstellungen.')
    k = dict(code=c, sn=_lies(KONTO).get('sn') or '', falsch=False, geprueft=0, t=round(time.time()))
    try:
        s, sn = _verbinde(adresse, PORT_MQTT)
        try:
            if not sn:
                raise Aus('kein Ausweis')
            _begruessen(s, k, sn)          # (typed from this printer's display: it may be another one than before)
            s.sendall(ENDE)
            k.update(sn=sn, geprueft=round(time.time()))
        finally:
            s.close()
    except CodeFalsch:
        raise ValueError('Der Drucker nimmt diesen Code nicht an.') from None
    except OSError:
        pass
    _schreib(KONTO, k)
    _gesagt.clear()
    starte()
    _wach.set()
    _ruf.set()
    print('x2d: Zugangscode %s' % ('angenommen' if k['geprueft'] else 'gemerkt, der Drucker ist aus'), flush=True)
    return kurz()


def tat(was, d):
    """the workshop page's orders: code, weg"""
    if was == 'code':
        return einrichten(d.get('code'))
    if was == 'weg':
        weg(str(d.get('id') or ''))
        return kurz()
    raise ValueError('Das gibt es hier nicht.')

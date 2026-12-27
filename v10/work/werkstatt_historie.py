"""vibeFab: everything that was printed before there was vibeFab, brought into the print archive with one button. From where:

  konto      the Bambu account: every print of every printer that ever was in it, with its picture, its filament and its time. Bambu sends a code by mail, the owner types it in here. Address, code and access live in the memory of
             this process only and are gone with it; nothing of them is written down, logged or sent to anybody but Bambu
  drucker    the print files on the Bambu printer's own storage (werkstatt_x2d_netz)
  klipper    the history of a printer with Klipper (Moonraker), with its pictures; no account
  datei      print files (.3mf) the owner chooses on the phone or the computer

A file goes into the archive like any other (3DPrint/history). A print of which there is only the report is kept in DATA/werkstatt/geholt.json, its picture beside it; werkstatt_archiv lays them among the others (dazu). What stands
there already is never doubled, and it never costs filament: the spools in the stock are the ones of today (werkstatt_archiv.laeufe leaves them out).

  stand()     what the page shows          tat(d)      an order of the page          nimm(name, t, raw)     one chosen file          dazu(runs)     for the archive

Titles and names in the reports are other people's text: shown, never followed."""
import bisect
import datetime
import hashlib
import ipaddress
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote, urlsplit

import werkstatt_ablage as ABLAGE
import werkstatt_drucker as DR

DATEI, BILDER = ABLAGE.werkstatt('geholt.json'), ABLAGE.werkstatt('geholt-bilder')
BAMBU = {'': 'https://api.bambulab.com', 'CN': 'https://api.bambulab.cn'}
TFA = {'': 'https://bambulab.com/api/sign-in/tfa', 'CN': 'https://bambulab.cn/api/sign-in/tfa'}
BILD_VON = re.compile(r'(?:^|\.)(?:bambulab\.(?:com|cn)|makerworld\.(?:com|com\.cn)|bblmw\.(?:com|cn)|aliyuncs\.com|amazonaws\.com|cloudfront\.net)\Z')
MODELL = re.compile(r'\b(X2D|A1 mini|A1|A2L|P1P|P1S|P2S|X1 Carbon|X1C|X1E|X1|H2D Pro|H2D|H2S|H2C)\b')
HOECHSTENS = 20000
_lock, _lauf = threading.RLock(), dict(z='', quelle='', n=0, von=0, neu=0, text='')
_konto = dict(mail='', region='', token='', tfa='')
_merk = dict(m=None, d={})


def _lies():
    try:
        m = DATEI.stat().st_mtime_ns
        if _merk['m'] != m:
            _merk.update(m=m, d=json.loads(DATEI.read_text(encoding='utf-8')))
    except (OSError, ValueError):
        _merk.update(m=None, d={})
    return _merk['d']


def _schreib(neu):
    with _lock:
        d = dict(_lies())
        d.update(neu)
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATEI.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        os.replace(tmp, DATEI)
        _merk['m'] = None


def _zahl(x, sonst=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else sonst
    except (TypeError, ValueError):
        return sonst


def _text(x, n=160):
    return ' '.join(re.sub(r'[\x00-\x1f\x7f]', ' ', str(x or '')).split())[:n]


def _zeit(x):
    try:
        return round(datetime.datetime.fromisoformat(str(x).replace('Z', '+00:00')).timestamp()) if x else 0
    except ValueError:
        return 0


# ---------------------------------------------------------------- one print out of each kind of report -> {n, t, e, netto, z, drucker, d, cover}; None: it is no print that is over
def aus_bambu(h):
    t, e = _zeit(h.get('startTime')), _zeit(h.get('endTime'))
    if t < 1.5e9 or e < t or (e - t < 60 and h.get('status') not in (2, 3)):          # (its end stands right at its beginning as long as it is being printed)
        return None
    fil = []
    for i, f in enumerate(h.get('amsDetailMapping') or []):
        if isinstance(f, dict):
            c = str(f.get('targetColor') or f.get('sourceColor') or '')[:6].upper()
            fil.append(dict(n=i + 1, idx=_text(f.get('filamentId'), 12), typ=_text(f.get('filamentType') or f.get('targetFilamentType'), 24), farbe='#' + c if re.fullmatch('[0-9A-F]{6}', c) else '',
                            g=round(_zahl(f.get('weight')), 2), m=0, duese=0))
    soll, art = _zahl(h.get('costTime')), h.get('status')
    m = MODELL.search(_text(h.get('deviceModel'))) or MODELL.search(_text(h.get('deviceName')))
    name = _text(h.get('designTitle') or h.get('title'))
    return dict(n=_text(h.get('title')) or name or 'Ohne Namen', t=t, e=e, netto=e - t, z='fertig' if art == 2 or art != 3 and soll and e - t > .9 * soll else 'abbruch',
                drucker=m[1].replace('X1 Carbon', 'X1C') if m else _text(h.get('deviceName') or h.get('deviceModel'), 20), cover=str(h.get('cover') or ''),
                d=dict(titel=name, teil=_text(h.get('plateName'), 60), platte=int(_zahl(h.get('plateIndex'), 1)) or 1, min=round(soll / 60, 1), gramm=round(_zahl(h.get('weight')), 2), fil=fil))


def aus_klipper(h, wer):
    t, e, m = _zahl(h.get('start_time')), _zahl(h.get('end_time')), h.get('metadata') if isinstance(h.get('metadata'), dict) else {}
    if t < 1.5e9 or e < t or h.get('status') in ('in_progress', None):
        return None
    pfad = str(h.get('filename') or '')
    name = _text(re.sub(r'\.(?:gcode|g|gco|ufp)$', '', pfad.rsplit('/', 1)[-1], flags=re.I)) or 'Ohne Namen'
    g, typ = _zahl(m.get('filament_weight_total')), [_text(x, 24).upper() for x in str(m.get('filament_type') or '').split(';') if x.strip()]
    farben = [c.upper() if re.fullmatch('#[0-9A-Fa-f]{6}', str(c or '')) else '' for c in (m.get('filament_colors') if isinstance(m.get('filament_colors'), list) else [])]
    bild = max((b for b in m.get('thumbnails') or [] if isinstance(b, dict) and b.get('relative_path')), key=lambda b: _zahl(b.get('width')), default=None)
    ordner = pfad.rpartition('/')[0]
    return dict(n=name, t=round(t), e=round(e), netto=round(_zahl(h.get('print_duration')) or e - t), z='fertig' if h.get('status') == 'completed' else 'abbruch', drucker=wer,
                cover=(ordner + '/' if ordner else '') + str(bild['relative_path']) if bild else '',
                d=dict(titel='', teil='', platte=1, min=round(_zahl(m.get('estimated_time')) / 60, 1), gramm=round(g, 2),
                       fil=[dict(n=i + 1, idx='', typ=x, farbe=farben[i] if i < len(farben) else '', g=round(g / len(typ), 2), m=0, duese=0) for i, x in enumerate(typ)]))


# ---------------------------------------------------------------- the lines to the outside
class _Nirgends(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):          # (an answer that sends us elsewhere would take the access along)
        return None


_auf = urllib.request.build_opener(_Nirgends)


def _ruf(url, daten=None, token='', zeit=25):
    k = {'User-Agent': 'vibeFab', 'Accept': 'application/json', **({'Content-Type': 'application/json'} if daten is not None else {}), **({'Authorization': 'Bearer ' + token} if token else {})}
    try:
        with _auf.open(urllib.request.Request(url, data=json.dumps(daten).encode() if daten is not None else None, headers=k), timeout=zeit) as r:
            return r.status, json.loads(r.read(32 << 20) or b'{}'), r.headers
    except urllib.error.HTTPError as e:
        b = e.read(4000)
        try:
            d = json.loads(b)
        except ValueError:
            d = None
        return e.code, d if isinstance(d, dict) else dict(blockiert=b'cloudflare' in b.lower()), e.headers
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise RuntimeError('Keine Verbindung.') from e


def _bambu_fehler(s, d):
    if s == 429 or d.get('blockiert'):
        return 'Bambu lässt gerade keine weiteren Versuche zu. Probier es in einer Stunde noch einmal.'
    return 'Bambu hat das nicht angenommen.'


def mail(text, region=''):
    """has Bambu send a code to this address (or, for an account in China, to this telephone number)"""
    a = str(text or '').strip()
    nummer = bool(re.fullmatch(r'\+?\d{8,15}', a))
    if not nummer and not re.fullmatch(r'[^@\s]{1,80}@[^@\s]{1,80}\.[^@\s]{2,20}', a):
        raise ValueError('Das ist keine E-Mail-Adresse.')
    r = 'CN' if nummer or region == 'CN' else ''
    s, d, _ = _ruf(BAMBU[r] + '/v1/user-service/user/' + ('sendsmscode' if nummer else 'sendemail/code'), {'phone' if nummer else 'email': a, 'type': 'codeLogin'})
    if s != 200:
        raise ValueError(_bambu_fehler(s, d))
    with _lock:
        _konto.update(mail=a, region=r, token='', tfa='')
        _lauf.update(z='code', quelle='konto', text='')


def code(text):
    c = re.sub(r'\s', '', str(text or ''))
    if not re.fullmatch(r'\d{4,8}', c):
        raise ValueError('Der Code besteht aus Ziffern.')
    if _lauf['z'] == 'tfa' and _konto['tfa']:
        s, d, k = _ruf(TFA[_konto['region']], dict(tfaKey=_konto['tfa'], tfaCode=c))
        t = str(d.get('token') or d.get('accessToken') or '') or next((m[1] for v in (k.get_all('Set-Cookie') or []) for m in [re.match(r'token=([^;]+)', v)] if m), '')
        if s != 200 or not t:
            raise ValueError(_bambu_fehler(s, d) if s != 400 else 'Dieser Code stimmt nicht.')
    else:
        if not _konto['mail']:
            raise ValueError('Fang bitte mit Deiner Adresse an.')
        s, d, _ = _ruf(BAMBU[_konto['region']] + '/v1/user-service/user/login', dict(account=_konto['mail'], code=c))
        if s == 400:
            raise ValueError('Dieser Code ist abgelaufen. Lass Dir einen neuen schicken.' if d.get('code') == 1 else 'Dieser Code stimmt nicht.')
        t = str(d.get('accessToken') or '')
        if s == 200 and not t and d.get('loginType') == 'tfa' and d.get('tfaKey'):
            with _lock:
                _konto['tfa'] = str(d['tfaKey'])
                _lauf.update(z='tfa', text='')
            return
        if s != 200 or not t:
            raise ValueError(_bambu_fehler(s, d))
    with _lock:
        _konto.update(token=t, tfa='', mail='')
    holen('konto')


def _alle_bambu():
    """every task of the account, newest first, page by page"""
    da, weiter = {}, 'after'
    while len(da) < HOECHSTENS:
        zusatz = '' if not da else '&after=%s' % quote(str(next(reversed(da)))) if weiter == 'after' else '&offset=%d' % len(da)
        s, d, _ = _ruf(BAMBU[_konto['region']] + '/v1/user-service/my/tasks?limit=100' + zusatz, token=_konto['token'])
        if s in (401, 403):
            _konto['token'] = ''
            raise RuntimeError('Bambu hat die Anmeldung beendet. Fang bitte noch einmal an.' if s == 401 else _bambu_fehler(s, d))
        if s != 200 or not isinstance(d.get('hits'), list):
            raise RuntimeError(_bambu_fehler(s, d))
        neu, ganz = [h for h in d['hits'] if isinstance(h, dict) and h.get('id') and h['id'] not in da], int(_zahl(d.get('total')))
        da.update((h['id'], h) for h in neu)
        _lauf.update(von=max(ganz, len(da)), n=len(da))
        if not neu and weiter == 'after' and da and len(da) < ganz:          # (it does not know "after": counted then)
            weiter = 'offset'
        elif not neu or len(da) >= ganz:
            break
    return list(da.values())


def _heimadresse(a):
    """http://<address in the home network>:<port> of a printer with Klipper"""
    u = urlsplit(a if '//' in str(a) else 'http://' + str(a or '').strip())
    try:
        ip = ipaddress.ip_address(u.hostname or '')
        gut = ip.version == 4 and ip.is_private and (not ip.is_loopback or os.environ.get('VIBE_HISTORIE_TEST') == '1')
    except ValueError:
        gut = bool(re.fullmatch(r'[a-z0-9-]+(?:\.(?:local|lan|home|fritz\.box))?', u.hostname or ''))
    if not gut or u.scheme != 'http':
        raise ValueError('Das ist keine Adresse, zum Beispiel 192.168.178.40.')
    return 'http://%s:%d' % (u.hostname, u.port or 7125)


def _alle_klipper(basis):
    out, n = [], 0
    while len(out) < HOECHSTENS:
        s, d, _ = _ruf('%s/server/history/list?limit=100&start=%d&order=desc' % (basis, n))
        r = d.get('result') if isinstance(d.get('result'), dict) else {}
        if s != 200 or not isinstance(r.get('jobs'), list):
            raise RuntimeError('Hier antwortet kein Klipper mit einem Verlauf.')
        out += [j for j in r['jobs'] if isinstance(j, dict)]
        n += 100
        _lauf.update(von=max(int(_zahl(r.get('count'))), len(out)), n=len(out))
        if len(r['jobs']) < 100 or n >= _zahl(r.get('count')):
            break
    return out


def _lade_bild(url, ziel):
    try:
        with _auf.open(urllib.request.Request(url, headers={'User-Agent': 'vibeFab'}), timeout=20) as r:
            b = r.read((4 << 20) + 1)
        if 60 < len(b) <= 4 << 20:
            Path(ziel).write_bytes(b)
            return True
    except (OSError, ValueError):
        pass
    return False


MALEN = '''import json, os, sys
from PIL import Image
Image.MAX_IMAGE_PIXELS = 40000000
for quelle, ziel in json.load(sys.stdin):
    try:
        i = Image.open(quelle); i = i.convert('RGBA' if i.mode in ('RGBA', 'LA', 'P') else 'RGB'); i.thumbnail((900, 900)); k = i.copy(); k.thumbnail((320, 320))
        for e, b, q in (('.k', k, 82), ('', i, 86)):
            b.save(ziel + e + '.tmp', 'WEBP', quality=q, method=4); os.replace(ziel + e + '.tmp', ziel + e + '.webp')
    except Exception as e:
        print(type(e).__name__, file=sys.stderr)
'''


def _bilder(l, woher):
    """[(name, address)] -> the pictures beside the reports; the addresses Bambu names are good for a while only"""
    offen = [(k, w) for k, u in l if u and not (BILDER / (k + '.webp')).is_file() for w in [woher(u)] if w]
    if not offen:
        return
    BILDER.mkdir(parents=True, exist_ok=True)
    _lauf.update(n=0, von=len(offen), text='bilder')
    with tempfile.TemporaryDirectory() as t, ThreadPoolExecutor(8) as pool:
        for a in range(0, len(offen), 80):
            teil = offen[a:a + 80]
            da = [k for (k, _), ok in zip(teil, pool.map(lambda x: _lade_bild(x[1], Path(t) / x[0]), teil)) if ok]
            if da:
                subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', MALEN], input=json.dumps([[str(Path(t) / k), str(BILDER / k)] for k in da]), text=True, capture_output=True, timeout=300)
            for k in da:
                (Path(t) / k).unlink(missing_ok=True)
            _lauf['n'] += len(teil)


def _https_bild(u):
    w = urlsplit(u)
    return u if w.scheme == 'https' and not w.username and BILD_VON.search(w.hostname or '') else ''


# ---------------------------------------------------------------- the files on the printer, and chosen ones
def _ablegen(quelle, name, t):
    """a print file into the archive's folder of its month, under its day; False: it is there already, or it is no print file"""
    import werkstatt_archiv as A
    try:
        A.lies_datei(quelle)
    except Exception:          # (a project nobody has sliced, a broken one, something else)
        return False
    t = t if 1.5e9 < t < time.time() + 86400 else time.time()
    tag, name = time.localtime(t), re.sub(r'[/\\\x00-\x1f]+', '-', str(name)).lstrip('.-')[-140:]
    if not name.lower().endswith('.3mf') or not ABLAGE.nas_da():
        return False
    s, g = A.schlicht(A.ohne_endung(name)), os.path.getsize(quelle)
    for w, d in (A._index().get('dateien') or {}).items():
        if (d.get('s') or [0])[0] == g and A.schlicht(A.ohne_endung(re.sub(r'^\d{8}', '', os.path.basename(w)))) == s:
            return False
    ziel = A.V.NAS / A.HISTORY / time.strftime('%Y', tag) / time.strftime('%m', tag) / (time.strftime('%Y%m%d', tag) + name)
    if ziel.exists():
        return False
    ziel.parent.mkdir(parents=True, exist_ok=True)
    tmp = ziel.with_name('.' + ziel.name + '.teil')
    shutil.copyfile(quelle, tmp)
    os.utime(tmp, (t, t))
    os.replace(tmp, ziel)
    return True


def _vom_drucker():
    import werkstatt_x2d_netz as N
    if (N.lage() or {}).get('z') in ('druckt', 'pause'):
        raise RuntimeError('Der Drucker druckt gerade. Hol die Dateien danach.')
    l = [x for x in N.liste() if x['name'].lower().endswith('.3mf')]
    _lauf.update(von=len(l))
    o = ABLAGE.arbeit('historie')
    try:
        for i, x in enumerate(l):
            f = o / 'x.3mf'
            try:
                N.holen(x['pfad'], f)
                _lauf['neu'] += bool(_ablegen(f, x['name'], x['t']))
            except (OSError, LookupError, RuntimeError, ValueError) as e:
                print('historie: %s' % type(e).__name__, flush=True)
            f.unlink(missing_ok=True)
            _lauf['n'] = i + 1
    finally:
        shutil.rmtree(o, ignore_errors=True)


def nimm(name, t, roh):
    """one file the owner chose"""
    o = ABLAGE.arbeit('historie')
    try:
        (o / 'x.3mf').write_bytes(roh)
        neu = _ablegen(o / 'x.3mf', name, _zahl(t))
    finally:
        shutil.rmtree(o, ignore_errors=True)
    if neu:
        _frisch()
    return dict(neu=neu)


# ---------------------------------------------------------------- one after the other, in the background
def _frisch():
    import werkstatt_archiv as A
    A._lage['t'] = 0
    A._anstossen(0)


def _berichte(quelle, l, woher):
    da, neu = _lies(), {}
    for schluessel, x in l:
        if x:
            neu[hashlib.sha1(('%s|%s' % (quelle, schluessel)).encode()).hexdigest()[:16]] = x
    _lauf['neu'] = sum(k not in da for k in neu)
    c = [(k, x.pop('cover', '')) for k, x in neu.items()]
    _schreib({k: dict(x, q=quelle.split(':')[0]) for k, x in neu.items()})
    _frisch()          # (the prints stand there at once, the pictures come after them)
    _bilder(c, woher)
    _frisch()


def holen(quelle, adresse=''):
    if quelle not in ('konto', 'drucker', 'klipper'):
        raise ValueError('Das gibt es hier nicht.')
    if quelle == 'konto' and not _konto['token']:
        raise ValueError('Melde Dich zuerst an.')
    basis = _heimadresse(adresse) if quelle == 'klipper' else ''
    with _lock:
        if _lauf['z'] == 'holt':
            raise ValueError('Es wird schon geholt.')
        _lauf.update(z='holt', quelle=quelle, n=0, von=0, neu=0, text='')

    def los():
        try:
            if quelle == 'konto':
                _berichte('bambu', [(h['id'], aus_bambu(h)) for h in _alle_bambu()], _https_bild)
            elif quelle == 'klipper':
                wer = 'Klipper'
                try:
                    wer = _text((_ruf(basis + '/printer/info', zeit=6)[1].get('result') or {}).get('hostname'), 20) or wer
                except (RuntimeError, AttributeError):
                    pass
                _berichte('klipper:' + basis, [(h.get('job_id') or h.get('start_time'), aus_klipper(h, wer)) for h in _alle_klipper(basis)], lambda w: '%s/server/files/gcodes/%s' % (basis, quote(w)))
            else:
                _vom_drucker()
                _frisch()
            _lauf.update(z='fertig', text='')
        except (RuntimeError, ValueError, OSError, LookupError) as e:
            _lauf.update(z='fehler', text='Keine Verbindung.' if isinstance(e, OSError) else str(e)[:200])
            print('historie: %s: %s' % (quelle, type(e).__name__), flush=True)
        except Exception as e:
            _lauf.update(z='fehler', text='Das hat nicht geklappt.')
            print('historie: %s: %s: %s' % (quelle, type(e).__name__, str(e)[:120]), flush=True)
    threading.Thread(target=los, name='historie', daemon=True).start()


def vergessen():
    """what was brought in as a report goes again (files stay: they are files like any other)"""
    with _lock:
        if _lauf['z'] == 'holt':
            raise ValueError('Es wird gerade geholt.')
        DATEI.unlink(missing_ok=True)
        shutil.rmtree(BILDER, ignore_errors=True)
        _merk['m'] = None
        _konto.update(mail='', token='', tfa='')
        _lauf.update(z='', quelle='', n=0, von=0, neu=0, text='')
    _frisch()


def stand():
    import werkstatt_suche
    drucker = False
    if DR.da():
        try:
            import werkstatt_x2d_netz as N
            drucker = bool(N.lage()['an'])
        except (OSError, KeyError, RuntimeError):
            pass
    klipper = [dict(name=f.get('name') or 'Klipper', adresse=f['adresse']) for f in werkstatt_suche.stand().get('funde') or [] if f.get('art') == 'klipper']
    return dict(_lauf, angemeldet=bool(_konto['token']), geholt=len(_lies()), drucker=drucker, kurz=DR.kurz() if DR.da() else '', klipper=klipper)


def tat(d):
    w = str(d.get('tun') or '')
    if w == 'mail':
        import werkstatt_einrichtung as E
        mail(d.get('mail'), 'CN' if E.wert('person', 'land') == 'CN' else '')
    elif w == 'code':
        code(d.get('code'))
    elif w == 'holen':
        holen(str(d.get('quelle') or ''), str(d.get('adresse') or ''))
    elif w == 'zurueck':
        with _lock:
            if _lauf['z'] != 'holt':
                _konto.update(mail='', tfa='')
                _lauf.update(z='', text='')
    elif w == 'vergessen':
        vergessen()
    else:
        raise ValueError('Das gibt es hier nicht.')
    return stand()


# ---------------------------------------------------------------- for the archive
def dazu(runs, schlicht):
    """lays the reports among the runs the archive knows itself. One that is known (the same printer, the times on each other; or a file of that day with the same name) only gets what the report adds; the others become runs of
    their own"""
    d = _lies()
    if not d:
        return
    frei = sorted(runs, key=lambda r: r['t'])
    zeiten, vergeben = [r['t'] for r in frei], set()
    for k, g in sorted(d.items(), key=lambda q: q[1]['t']):
        a, b = bisect.bisect_left(zeiten, g['t'] - 90000), bisect.bisect_right(zeiten, g['e'] + 90000)
        nah = [r for r in frei[a:b] if id(r) not in vergeben and (not r['drucker'] or r['drucker'] == g['drucker'])]
        name = {schlicht(g['n']), schlicht(g['d'].get('titel') or g['n'])} - {''}
        zusammen = lambda r: min(r['e'], g['e']) - max(r['t'], g['t'])
        r = max((r for r in nah if r['e'] and zusammen(r) > .5 * max(1, min(r['e'] - r['t'], g['e'] - g['t']))), key=zusammen, default=None)
        r = r or next((r for r in nah if not r['e'] and r['z'] and abs(r['t'] - g['t']) < 900), None)
        r = r or next((r for r in nah if not r['e'] and not r['z'] and r['datei'] and time.localtime(r['t'])[:3] == time.localtime(g['t'])[:3] and schlicht(r['roh']) in name), None)
        extra = dict(platte=g['d'].get('platte') or 1, min=g['d'].get('min') or 0, gramm=g['d'].get('gramm') or 0, fil=g['d'].get('fil') or [], teile=[g['d']['teil']] if g['d'].get('teil') else [], anzahl=0,
                     titel=g['d'].get('titel') or '', von='', profil='', drucker=g['drucker'], form=False, bild=(BILDER / (k + '.webp')).is_file(), foto=False, gcode=False, hoch=0, s=k, geholt=k)
        if r:
            vergeben.add(id(r))
            r['geholt'] = extra
            if not r['e']:
                r.update(t=g['t'], e=g['e'], netto=g['netto'], z=g['z'], drucker=r['drucker'] or g['drucker'])
        else:
            runs.append(dict(id='g' + k, t=g['t'], e=g['e'], netto=g['netto'], z=g['z'], drucker=g['drucker'], roh=g['n'], datei=None, film=None, film_min=None, sicher=False, eigen=None, geholt=extra, nur=True))


def bild(k, art=''):
    f = BILDER / (re.sub('[^0-9a-f]', '', str(k)) + ('.k' if art == 'k' else '') + '.webp')
    try:
        return 'image/webp', f.read_bytes()
    except OSError as e:
        raise LookupError('Dieses Bild gibt es nicht.') from e

"""vibeFab: every print's recording and print file, fetched from the X2D the moment the print is over.

Formerly a Home Assistant automation did this, and vibeFab only looked after what that one had left behind. It waited three minutes after each end, could go a whole week without reaching the printer and nobody being
told, and threw away a five-hour film several times because one of its pieces reported a wrong length. Fetching is now triggered directly by the end of a print.

  gehoert(state, name)   the printer's line (werkstatt_x2d_netz) reports every change here at once. It goes into the log, the start of a print saves its file (the printer clears /cache by itself), its end sets off the fetching
  hole(run)              one print: its pieces, joined, its print file, and the entry in the archive's list
  waechter()             both threads. What was missed (the printer off, the server being restarted) is made up for: whatever the log has and the list has not is still to be fetched

On the NAS, 3DPrint/history (werkstatt_archiv reads it): <year>/<month>/<day><print>.mp4 and .gcode.3mf; .bambu-history/beobachtung.jsonl the log, archiv.json the list, archiv.log what happened, tmp/<print> what is half here.
Nothing is ever deleted on the printer, and nothing that has been fetched is thrown away because it looks odd.

The printer records in pieces of 250 MB, 160 of them in a ring (/ipcam). A piece's name carries its beginning in the printer's own time zone, the listing its end in universal time.
  stuecke(lines)     the listing -> [{name, g, von, bis}]
  fuer(l, t, e)      the pieces of a print"""
import datetime
import ftplib
import hashlib
import html
import json
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import zipfile
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_drucker as DR

ZEILE = re.compile(r'\s(\d+)\s+([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{4}|\d\d:\d\d)\s+(ipcam-record\.(\d{4}-\d\d-\d\d)_(\d\d-\d\d-\d\d)\.\d+\.mp4)\s*$')
MON = {m: i for i, m in enumerate('Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(), 1)}
AKTIV, ENDE = ('PREPARE', 'RUNNING', 'PAUSE', 'SLICING'), ('FINISH', 'FAILED')
BUENDEL = 10          # (s) state and name of a new job come one after the other: what changes so close together is one change
RUHE = 20          # (s) after the end, before the last piece can count as closed
GESCHLOSSEN = 240          # (s) after the end the last piece is closed for certain; can it not be read then, it never will be
TAKT = 10          # (s) between two looks at a piece that is still being written
TAGE = 10 * 86400          # (longer ago than that is not looked for any more)
MAL = 5          # (so often a print is tried when the printer answers and it goes wrong all the same)
_post, _los, _eine = queue.Queue(), threading.Event(), threading.Lock()
_z = dict(jetzt=None, naechst={}, umgeschaut=0, offen=(0, ()))
FRISCH = set()          # (recordings filed here: complete the moment they lie there)


# ---------------------------------------------------------------- the stick's listing
def stuecke(zeilen):
    out = []
    for l in zeilen:
        m = ZEILE.search(l)
        if not m or int(m[1]) < 1_000_000:
            continue
        kopf = datetime.datetime.strptime(m[6] + ' ' + m[7], '%Y-%m-%d %H-%M-%S').replace(tzinfo=datetime.timezone.utc).timestamp()
        h, mi = (int(q) for q in m[4].split(':')) if ':' in m[4] else (12, 0)
        ende = datetime.datetime(int(m[6][:4]), MON[m[2]], int(m[3]), h, mi, tzinfo=datetime.timezone.utc).timestamp()
        ende -= 366 * 86400 if ende - kopf > 300 * 86400 else 0
        zone = round((kopf - ende) / 3600) * 3600          # (its clock runs in another time zone: whole hours apart from the end)
        out.append(dict(name=m[5], g=int(m[1]), von=kopf - zone if kopf - zone <= ende + 60 else kopf - zone - 3600, bis=ende + 59))
    return sorted(out, key=lambda x: x['von'])


def fuer(l, t, e):
    return [x for x in l if x['bis'] > t + 30 and x['von'] < e - 30]


def schnitt(l, t, e):
    """two prints can follow each other so closely that they share a piece: where in the first piece this one begins, and where in the last it ends -> (seconds or None, seconds or None)"""
    if not l:
        return None, None
    a, b = t - l[0]['von'], l[-1]['bis'] - e
    return (a - 10 if a > 90 else None), (e - l[-1]['von'] + 10 if b > 150 else None)


def _liste(N):
    b = bytearray()
    with N._ftps() as f:
        f.lies('LIST /ipcam', b.extend, 'A')
    return stuecke(b.decode('utf-8', 'replace').splitlines())


# ---------------------------------------------------------------- names (as they have been in this folder since November: day, print, _2 for the second of a day)
def roh(name):
    return re.sub(r'(\.gcode)?\.3mf$|\.gcode$|\.bbl$', '', str(name).strip(), flags=re.I)


def _entities(s):
    for _ in range(3):
        s, alt = html.unescape(s), s
        if s == alt:
            break
    return s


def sicher(name):
    n = re.sub(r'\.(stl|step|stp|obj)\b', '', _entities(name), flags=re.I)
    n = re.sub(r'\s+', ' ', re.sub(r'[<>:"/\\|?*\x00-\x1f]', '-', n)).strip(' .-_')
    return n[:100].rstrip(' .-_') or 'Druck'


def _gleich(name):
    """the slicer writes _ for what a file name may not have"""
    return re.sub(r'\s+', ' ', re.sub(r'[<>:"/\\|?*]', '_', roh(_entities(name)))).strip().lower()


def _titel(pfad):
    """what comes from MakerWorld is called after its profile ("0.2mm layer, 2 walls"): the model's own name stands in the file"""
    try:
        with zipfile.ZipFile(pfad) as z, z.open('3D/3dmodel.model') as f:
            m = re.search(r'<metadata name="Title">([^<]*)</metadata>', f.read(200_000).decode('utf-8', 'replace'))
        return _entities(m[1]).strip() if m else ''
    except (OSError, KeyError, zipfile.BadZipFile):
        return ''


def _basis(ordner, stamm, auftraege):
    da, vergeben = os.listdir(ordner) if ordner.is_dir() else [], {a.get('basis') for a in auftraege.values()}
    for i in range(1, 200):
        b = stamm if i == 1 else '%s_%d' % (stamm, i)
        if b not in vergeben and not any(f.startswith((b + '.', b + '_timelapse.')) for f in da):
            return b
    raise RuntimeError('Kein freier Name für ' + stamm)


# ---------------------------------------------------------------- the folder
def _ort():
    return ABLAGE.NAS / '3DPrint' / 'history'


def _akte(name):
    return _ort() / '.bambu-history' / name


def _archiv():
    """the list. A file that is there and cannot be read is an error, never an empty list: it would be written back empty"""
    try:
        d = json.loads(_akte('archiv.json').read_text(encoding='utf-8'))
    except FileNotFoundError:
        d = {}
    for k in ('auftraege', 'segmente', 'zeitraffer', 'versuche'):
        d.setdefault(k, {})
    return d


def _schreib(d):
    f = _akte('archiv.json')
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name('archiv.json.neu')
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, f)
    _z['offen'] = (0, ())


def sag(text):
    print('aufnahme: ' + text, flush=True)
    try:
        with open(_akte('archiv.log'), 'a', encoding='utf-8') as f:
            f.write('%s %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), text))
    except OSError:
        pass


def _zeilen():
    out = []
    try:
        for z in _akte('beobachtung.jsonl').read_text(encoding='utf-8', errors='replace').splitlines():
            try:
                x = json.loads(z)
                if isinstance(x, dict) and isinstance(x.get('t'), (int, float)):
                    out.append(x)
            except ValueError:
                pass
    except FileNotFoundError:
        pass
    return sorted(out, key=lambda x: x['t'])


def _schluessel(r):
    return '%d_%s' % (r['t'], sicher(r['n'])[:40])


def _tmp(r):
    return _akte('tmp') / re.sub(r'[^\w.-]', '_', _schluessel(r))


# ---------------------------------------------------------------- the log
def gehoert(z, name):
    _post.put((round(time.time()), z, str(name or '').strip()))


def naechste(offen, x):
    """one more change, (time, state, name) -> ([what is written now], what waits a moment for its other half). An end waits for nothing"""
    if x[1] in ENDE:
        return ([offen] if offen and offen[1] in AKTIV else []) + [x], None
    return [], (offen[0], x[1], x[2]) if offen else x


def _protokoll():
    alt, offen, rueck, beginn = None, None, [], time.time()
    while True:
        try:
            x = _post.get(timeout=max(.1, offen[0] + BUENDEL - time.time()) if offen else 30)
            fertig, offen = naechste(offen, x)
        except queue.Empty:
            fertig, offen = ([offen] if offen else []), None
        rueck += fertig
        try:
            if alt is None:
                l = _zeilen()
                alt = (l[-1].get('s'), str(l[-1].get('n') or '')) if l else ('OFFLINE', '')
            if beginn and time.time() - beginn > 180:          # (it was printing when the program before this one ended, and now it is off)
                beginn = 0
                import werkstatt_x2d_netz as N
                if alt[0] in AKTIV and not rueck and not offen and not N.lage().get('an'):
                    rueck.append((round(time.time()), 'OFFLINE', alt[1]))
            while rueck:
                t, z, n = rueck[0]
                if (z, n) != alt:
                    _akte('beobachtung.jsonl').parent.mkdir(parents=True, exist_ok=True)
                    with open(_akte('beobachtung.jsonl'), 'a', encoding='utf-8') as f:
                        f.write(json.dumps(dict(t=t, s=z, n=n, id='', f='', typ='', q='vibefab'), ensure_ascii=False) + '\n')
                    alt, _z['offen'] = (z, n), (0, ())
                    if z == 'RUNNING':
                        threading.Thread(target=_beginnt, name='druckdatei', daemon=True).start()
                    else:
                        _los.set()          # (an end: now. The printer came on or went: look what there is)
                rueck.pop(0)
        except Exception as e:          # (the server's files are away for a moment: it is written later, with its own time)
            print('aufnahme protokoll: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
            time.sleep(10)


# ---------------------------------------------------------------- the print file
def _druckdatei_hier(r):
    work = _tmp(r)
    return next((f for f in sorted(work.glob('druckdatei*')) if f.name.lower().endswith(('.3mf', '.gcode'))), None) if work.is_dir() else None


def _druckdatei(r):
    """the file this print is made from, kept while it still lies on the printer -> its path here or None"""
    with _eine:
        return _druckdatei_hier(r) or _druckdatei_holen(r)


def _druckdatei_holen(r):
    import werkstatt_x2d_netz as N
    work, name = _tmp(r), _gleich(r['n'])

    def ablegen(endung, tu, quelle):
        work.mkdir(parents=True, exist_ok=True)
        ziel, tmp = work / ('druckdatei' + endung), work / 'druckdatei.halb'
        tu(tmp)
        (work / (ziel.name + '.quelle')).write_text(quelle, encoding='utf-8')
        os.replace(tmp, ziel)
        return ziel
    with N._lock:
        eigen = next((dict(v, name=k) for k, v in (N._q().get('unsere') or {}).items() if _gleich(k) == name and v.get('ganz') and v.get('pfad')), None)
    if eigen and N.herkunft(eigen['name']).get('pfad'):          # (loaded from here, and unchanged since: no need to ask the printer for it)
        p = Path(eigen['pfad'])
        try:
            if p.stat().st_size == eigen.get('groesse') and hashlib.sha256(p.read_bytes()).hexdigest() == eigen.get('sha'):
                return ablegen('.gcode.3mf', lambda t: shutil.copyfile(p, t), N.ZIEL + '/' + eigen['name'])
        except OSError:
            pass
    with N._ftps() as f:
        l = [x for x in N._dateien(f) if x['name'].lower().endswith(('.3mf', '.gcode')) and _gleich(x['name']) == name]
        l = [x for x in l if x['t'] <= r['t'] + 300] or l          # (the last one written before it began)
        if not l:
            return None
        x = max(l, key=lambda x: (x['name'].lower().endswith('.3mf'), x['t']))

        def tu(tmp):
            with open(tmp, 'wb') as h:
                f.lies('RETR ' + x['pfad'], h.write)
            if tmp.stat().st_size != x['groesse']:
                raise OSError('nicht ganz angekommen')
        return ablegen('.gcode.3mf' if x['name'].lower().endswith('.gcode.3mf') else os.path.splitext(x['name'])[1].lower(), tu, x['pfad'])


def _laeuft():
    import werkstatt_archiv as A
    return next((r for r in reversed(A.aus_protokoll(_zeilen())) if r['z'] == 'laeuft'), None)


def _beginnt():
    for i in range(3):          # (a print sent by the cloud never has one)
        try:
            r = _laeuft()
            if not r or _druckdatei_hier(r):
                return
            if _druckdatei(r):
                sag('  Druckdatei beim Druckstart gesichert: ' + r['n'])
                return
        except Exception as e:
            print('aufnahme druckdatei: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
        time.sleep(20 + 20 * i)


# ---------------------------------------------------------------- the film
class _Platz(Exception):
    """somebody else needs the printer"""


def _lade(N, x, ziel):
    """one piece. What is half here stays and goes on from there; whoever else wants something from the printer comes first"""
    tmp, fehler = ziel.with_name(ziel.name + '.teil'), 0
    while True:
        schon = tmp.stat().st_size if tmp.is_file() else 0
        if schon > x['g']:
            tmp.unlink()
            schon = 0
        if schon == x['g']:
            os.replace(tmp, ziel)
            return
        try:
            with N._ftps() as f, open(tmp, 'ab') as h:
                def nimm(b):
                    h.write(b)
                    if N.wartet():
                        raise _Platz
                f.lies('RETR /ipcam/' + x['name'], nimm, ab=schon)
            if tmp.stat().st_size == schon:
                raise EOFError('es kam nichts')
        except _Platz:
            time.sleep(.5)
        except N.Aus:
            raise
        except (OSError, EOFError, ftplib.Error) as e:
            fehler += 1
            print('aufnahme %s: %s: %s' % (x['name'], type(e).__name__, N._ohne_code(e)[:120]), flush=True)
            if fehler >= 4:
                raise
            time.sleep(5 * fehler)


def dauer(f):
    """seconds, None: nobody can read it"""
    r = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(f)], capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
    try:
        return float(r.stdout.strip()) or None
    except ValueError:
        return None


def verbinde(teile, film, von=None, bis=None):
    """the pieces -> one film, nothing re-encoded; von, bis: where in the first and in the last piece the print begins and ends -> its seconds. A piece may report a wrong length, so a film that comes out shorter
    than its pieces say is no reason to throw it away: then it is joined another way too, and the longer one stays"""
    gut = [(q, d) for q, d in ((q, dauer(q)) for q in teile) if d]
    if not gut:
        raise RuntimeError('Keines der Videostücke ist lesbar')
    if gut[0][0] != teile[0] or (von or 0) >= gut[0][1]:
        von = None
    if gut[-1][0] != teile[-1] or bis is not None and bis >= gut[-1][1]:
        bis = None
    soll = sum(d for _, d in gut) - (von or 0) - (gut[-1][1] - bis if bis else 0)
    liste, wege, ts = film.with_name('.' + film.stem + '.liste'), [film.with_name('.%s.%d.mp4' % (film.stem, i)) for i in (1, 2)], []

    def lauf(quellen, tmp):
        zeilen = []
        for i, q in enumerate(quellen):
            zeilen.append("file '%s'" % str(q).replace("'", "'\\''"))
            if i == 0 and von:
                zeilen.append('inpoint %.2f' % von)
            if i == len(quellen) - 1 and bis:
                zeilen.append('outpoint %.2f' % bis)
        liste.write_text('\n'.join(zeilen) + '\n', encoding='utf-8')
        r = subprocess.run(['ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(liste), '-map', '0:v:0', '-c', 'copy', '-movflags', '+faststart', '-f', 'mp4', str(tmp)], capture_output=True, text=True,
                           timeout=3 * 3600, stdin=subprocess.DEVNULL)
        return dauer(tmp) if tmp.is_file() else None, (r.stderr or '')[-200:]
    try:
        ist, wort = lauf([q for q, _ in gut], wege[0])
        gewinnt = wege[0]
        if not ist or ist < .9 * soll:
            for q, _ in gut:
                z = q.with_name(q.name + '.ts')
                ts.append(z)
                subprocess.run(['ffmpeg', '-y', '-v', 'error', '-i', str(q), '-map', '0:v:0', '-c', 'copy', '-f', 'mpegts', str(z)], capture_output=True, timeout=1800, stdin=subprocess.DEVNULL)
            zwei, _ = lauf([z for z in ts if z.is_file()], wege[1])
            if zwei and zwei > (ist or 0) + 5:
                ist, gewinnt = zwei, wege[1]
        if not ist:
            raise RuntimeError('ffmpeg: ' + wort)
        if ist < .9 * soll:
            sag('  %s: %d von %d min, mehr war nicht zu lesen' % (film.stem, ist / 60, soll / 60))
        os.replace(gewinnt, film)
        return ist
    finally:
        for f in (liste, *wege, *ts):
            f.unlink(missing_ok=True)


def _stuecke_holen(N, r, work, nur_da):
    """all pieces of a print, those closed already at once, the last one as soon as the printer has closed it -> ([paths], von, bis)"""
    merk = work / 'stuecke.json'
    try:
        l = json.loads(merk.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        l = []
    da, vorher = lambda x: (work / x['name']).is_file(), {}
    while not nur_da:
        alle, spaet = _liste(N), time.time() - r['e']
        if not alle:
            raise RuntimeError('Auf dem Stick des Druckers liegt keine einzige Aufnahme')
        neu = fuer(alle, r['t'], r['e'])
        l = sorted({x['name']: x for x in [*l, *neu]}.values(), key=lambda x: x['von'])          # (the printer may have written over one that is here by now)
        if not l:
            if spaet < GESCHLOSSEN:
                time.sleep(TAKT)
                continue
            break
        work.mkdir(parents=True, exist_ok=True)
        merk.write_text(json.dumps(l), encoding='utf-8')
        if shutil.disk_usage(work).free < 2.2 * sum(x['g'] for x in l if not da(x)) + 5e8:
            raise RuntimeError('Auf dem Server ist kein Platz für die Aufnahme')
        offen, auf = False, {x['name'] for x in neu}
        for i, x in enumerate(l):
            _z['jetzt'].update(i=i + 1, n=len(l))
            if da(x) or x['name'] not in auf:
                continue
            if any(y['von'] > x['von'] for y in alle) or vorher.get(x['name']) == x['g'] and spaet > RUHE or spaet > GESCHLOSSEN:          # (closed)
                _lade(N, x, work / x['name'])
            else:
                offen = True
        vorher, letzt = {x['name']: x['g'] for x in alle}, work / l[-1]['name']
        if not offen and letzt.is_file() and time.time() - r['e'] < GESCHLOSSEN and dauer(letzt) is None:          # (its end is not written yet)
            letzt.unlink()
            offen, vorher = True, {}
        if not offen:
            break
        time.sleep(TAKT)
    l = [x for x in l if da(x)]
    return ([work / x['name'] for x in l], *schnitt(l, r['t'], r['e']))


def hole(r, quelle='', nur_da=False):
    """r: {n, t, e} out of the log -> the film's path below the NAS, '' when there was none to be had. nur_da: with what is here already (the printer has been off for days)"""
    import werkstatt_archiv as A
    import werkstatt_x2d_netz as N
    key, work, anfang, datei = _schluessel(r), _tmp(r), time.time(), None
    _z['jetzt'] = dict(name=r['n'], t=r['t'], i=0, n=0)
    try:
        try:
            datei = _druckdatei_hier(r) if nur_da else _druckdatei(r)
        except N.Aus:
            raise
        except (OSError, EOFError, ftplib.Error, RuntimeError) as e:          # (then the film alone)
            print('aufnahme druckdatei: %s: %s' % (type(e).__name__, N._ohne_code(e)[:160]), flush=True)
        teile, von, bis = _stuecke_holen(N, r, work, nur_da)
        ordner = _ort() / time.strftime('%Y/%m', time.localtime(r['t']))
        ordner.mkdir(parents=True, exist_ok=True)
        basis = _basis(ordner, time.strftime('%Y%m%d', time.localtime(r['t'])) + sicher((_titel(datei) if datei else '') or roh(r['n'])), _archiv()['auftraege'])
        e = dict(auftrag=r['n'], basis=basis, ordner=ordner.relative_to(_ort()).as_posix(), start=r['t'], quelle=quelle or DR.kurz(), dateien=[], segmente=[q.name for q in teile], von='vibeFab')
        gb = sum(q.stat().st_size for q in teile) / 1e9
        if teile:
            film = ordner / (basis + '.mp4')
            FRISCH.add(film.relative_to(ABLAGE.NAS).as_posix())
            e['videodauer'] = round(verbinde(teile, film, von, bis))
            e['dateien'].append(film.name)
        if datei:
            ziel = ordner / (basis + datei.name[len('druckdatei'):])
            shutil.copyfile(datei, ziel.with_name('.' + ziel.name))
            os.replace(ziel.with_name('.' + ziel.name), ziel)
            e['dateien'].append(ziel.name)
            e['druckdatei_quelle'] = (work / (datei.name + '.quelle')).read_text(encoding='utf-8').strip()
        else:
            e['druckdatei_fehlt'] = True
        e['abgelegt'] = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
        d = _archiv()          # (read once more: joining takes minutes)
        d['auftraege'][key] = e
        d['segmente'].update({n: key for n in e['segmente']})
        d['versuche'].pop(key, None)
        _schreib(d)
        shutil.rmtree(work, ignore_errors=True)
        sag('✓ %s/%s: %s, %s, %d s nach dem Druckende (davon %d s geholt)' % (e['ordner'], basis, 'Video %d Stücke, %.1f GB, %d min' % (len(teile), gb, e['videodauer'] / 60) if teile else 'kein Video',
                                                                             'Druckdatei' if datei else 'keine Druckdatei', time.time() - r['e'], time.time() - anfang))
        A._anstossen(0)
        return (ordner / (basis + '.mp4')).relative_to(ABLAGE.NAS).as_posix() if teile else ''
    finally:
        _z['jetzt'] = None


# ---------------------------------------------------------------- what is still to be fetched
def offene(jetzt=None):
    """the prints that are over and stand in no list yet, the oldest first (its pieces are the ones the printer writes over next) -> [{n, t, e}]"""
    import werkstatt_archiv as A
    jetzt, d = jetzt or time.time(), _archiv()
    da = [(a.get('start') or 0, A.schlicht(str(a.get('auftrag') or ''))) for a in d['auftraege'].values()]
    laeufe = [r for r in A._lage['laeufe'] or [] if r['drucker'] == DR.kurz() and not r.get('nur')]
    film = {r['t'] for r in laeufe if r['film']}
    l = [dict(n=r['n'], t=r['t'], e=r['e']) for r in A.aus_protokoll(_zeilen()) if r['e'] and r['z'] in ('fertig', 'abbruch')]
    l += [dict(n=r['roh'], t=r['t'], e=r['e']) for r in laeufe if r['z'] in ('fertig', 'abbruch') and r['e'] and jetzt - r['e'] > 1800 and not any(x['t'] < r['e'] and r['t'] < x['e'] for x in l)]          # (seen only by the app itself)
    return sorted((r for r in l if jetzt - r['e'] < TAGE and r['t'] not in film and not any(abs(t - r['t']) <= 90 and n == A.schlicht(r['n']) for t, n in da) and d['versuche'].get(_schluessel(r), 0) < MAL), key=lambda r: r['t'])


def herrenlos(alle, zeilen, bekannt, laeufe, ab, jetzt):
    """recordings of a print nobody saw (the server was off, the printer was used at its own display) -> [[pieces]]. ab: since when this program keeps the log; bekannt: pieces that are filed"""
    import werkstatt_archiv as A
    zeiten = [(r['t'] - 120, (r['e'] or jetzt) + 120) for r in A.aus_protokoll(zeilen, True)] + [(r['t'] - 120, r['e'] + 120) for r in laeufe if r.get('e')]
    out = []
    for x in alle:
        if x['von'] <= ab or x['name'] in bekannt or any(a < x['bis'] and x['von'] < b for a, b in zeiten):
            continue
        if out and x['von'] - out[-1][-1]['bis'] < 150:
            out[-1].append(x)
        else:
            out.append([x])
    return [g for g in out if jetzt - g[-1]['bis'] > 900 and sum(x['g'] for x in g) > 2e7]


def _umschauen(N):
    import werkstatt_archiv as A
    zeilen = _zeilen()
    ab = next((x['t'] for x in zeilen if x.get('q') == 'vibefab'), None)
    if ab is None or zeilen[-1]['s'] in AKTIV:
        return
    for g in herrenlos(_liste(N), zeilen, _archiv()['segmente'], [r for r in A._lage['laeufe'] or [] if r['drucker'] == DR.kurz() and not r.get('nur')], ab, time.time()):
        t, e = round(g[0]['von']), round(g[-1]['bis'])
        with N._ftps() as f:
            l = [x for x in N._dateien(f) if x['name'].lower().endswith('.3mf') and t - 3600 <= x['t'] <= t + 300]
        n = max(l, key=lambda x: x['t'])['name'] if l else 'Aufnahme_' + time.strftime('%H%M', time.localtime(t))
        hole(dict(n=roh(n), t=t, e=e), DR.kurz() + ' (ohne Auftrag)')


def _arbeit():
    """one round over everything that is open -> seconds until the next one, unless something happens"""
    import werkstatt_x2d_netz as N
    l = N.lage()
    seit = time.time() - (l.get('seit') or 0) if l.get('an') else 0
    an, druckt = seit > 60, l.get('z') in ('druckt', 'pause')          # (right after the power its stick is not there yet)
    if an and druckt:
        r = _laeuft()          # (the server was started anew in the middle of it: its file may not be here yet)
        if r and time.time() - _z['naechst'].get(r['t'], 0) > 900 and not _druckdatei_hier(r):
            _z['naechst'][r['t']] = time.time()
            try:
                _druckdatei(r)
            except (OSError, EOFError, ftplib.Error, RuntimeError) as e:
                print('aufnahme druckdatei: %s: %s' % (type(e).__name__, N._ohne_code(e)[:160]), flush=True)
    for r in offene():
        key = _schluessel(r)
        if not an and not (time.time() - r['e'] > 3 * 86400 and list(_tmp(r).glob('*.mp4'))) or _z['naechst'].get(key, 0) > time.time():
            continue
        try:
            hole(r, nur_da=not an)
            _gelungen()
        except N.Aus:          # (switched off in the middle of it: it goes on where it stopped when the printer is there again)
            return 60
        except Exception as e:
            if an and seit < 300:
                _z['naechst'][key] = time.time() + 45
                print('aufnahme: %s: %s: %s' % (r['n'], type(e).__name__, N._ohne_code(e)[:200]), flush=True)
                continue
            d = _archiv()
            mal = d['versuche'][key] = d['versuche'].get(key, 0) + 1
            _schreib(d)
            _z['naechst'][key] = time.time() + 300 * mal
            sag('✗ %s: %s: %s (Versuch %d)' % (r['n'], type(e).__name__, N._ohne_code(e)[:200], mal))
            if mal == 3:
                _klemmt(r, e)
    if an and not druckt and time.time() - _z['umgeschaut'] > 1800:
        _z['umgeschaut'] = time.time()
        _umschauen(N)
    return 60 if l.get('an') and (seit < 400 or offene()) else 300


def _klemmt(r, e):
    """nobody noticed for a week that no recordings came any more (Dec 2026)"""
    import werkstatt_archiv as A
    import werkstatt_meldungen as M
    grund = str(e) if isinstance(e, RuntimeError) and not str(e).startswith('ffmpeg') else 'Der Drucker bricht beim Holen immer wieder ab'
    M.sage('druckvideo|' + _schluessel(r), 'drucker', 'weg', 'achtung', 'Druckvideo kommt nicht an', '%s: %s' % (A.lesbar(r['n'])[0], grund), tag='druckvideo', ziel='/werkstatt#druck')


def _gelungen():
    try:
        import werkstatt_film
        import werkstatt_meldungen as M
        M.erledigt('druckvideo')
        werkstatt_film.weck.set()          # (its time lapse is made from it now)
    except Exception as e:
        print('aufnahme: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)


# ---------------------------------------------------------------- for the pages
def jetzt():
    """what is being fetched right now: {name, t, i, n} or None (the printer had better stay on)"""
    return dict(_z['jetzt']) if _z['jetzt'] else None


def wort(j):
    return 'Video wird geholt' + (' · %d von %d' % (j['i'], j['n']) if j and j.get('n', 0) > 1 and j['i'] else '')


def stand(t, e):
    """of one print that is over and has no film: '' (none will come any more), else a few words"""
    j = jetzt()
    if j and abs(j['t'] - t) <= 90:
        return wort(j)
    try:
        if not e or e - t < 60 or time.time() - e > TAGE:
            return ''
        if time.time() - _z['offen'][0] > 20:
            _z['offen'] = (time.time(), tuple(r['t'] for r in offene()))
        if not any(abs(x - t) <= 90 for x in _z['offen'][1]):
            return ''
        import werkstatt_x2d_netz as N
        return 'Video wird geholt' if N.lage().get('an') else 'Video kommt, wenn der %s an ist' % DR.kurz()
    except (OSError, ValueError, KeyError, TypeError):
        return ''


# ---------------------------------------------------------------- old recordings that lie on the server in pieces
ALT = ('3DPrint/Fotos/ipcam', '3DPrint/a1_Backup/ipcam')          # (what the user copied off the A1's card, in pieces of ten minutes)
STUECK = re.compile(r'ipcam-record\.(\d{4}-\d\d-\d\d_\d\d-\d\d-\d\d)\.\d+\.avi$')


def alte(orte=ALT):
    """[(a print of the A1 without a film, [its pieces])]. A piece belongs to the last print sent before it began, as long as that can have taken. (Once many pieces lay there while none of these prints had a recording)"""
    import werkstatt_archiv as A
    l = sorted((r for r in A._lage['laeufe'] or [] if r['drucker'] == 'A1' and not r.get('nur')), key=lambda r: r['t'])
    out = {}
    for o in orte:
        try:
            namen = sorted(os.listdir(ABLAGE.NAS / o))
        except OSError:
            continue
        for n in namen:
            m = STUECK.search(n)
            if not m:
                continue
            t = datetime.datetime.strptime(m[1], '%Y-%m-%d_%H-%M-%S').timestamp()
            i = max((i for i, r in enumerate(l) if r['t'] - 300 <= t), default=None)
            if i is not None and not l[i]['film'] and t < l[i]['t'] + ((A._lage['dateien'].get(l[i]['datei']) or {}).get('min') or 0) * 60 + 5400:
                out.setdefault(i, []).append((t, ABLAGE.NAS / o / n))
    return [(l[i], [p for _, p in sorted(q)]) for i, q in sorted(out.items())]


def hole_alte(r, teile):
    """its pieces as one film beside the other recordings, in the kind every browser plays"""
    import werkstatt_archiv as A
    film = ABLAGE.NAS / '3DPrint' / 'history' / time.strftime('%Y/%m', time.localtime(r['t'])) / (time.strftime('%Y%m%d', time.localtime(r['t'])) + re.sub(r'[/\\:*?"<>|]+', '-', A.ohne_endung(r['roh'])) + '.mp4')
    if film.exists():
        return film.relative_to(ABLAGE.NAS).as_posix()
    film.parent.mkdir(parents=True, exist_ok=True)
    liste, tmp = film.with_suffix('.liste'), film.with_name('.' + film.name)
    liste.write_text(''.join("file '%s'\n" % str(q).replace("'", "'\\''") for q in teile), encoding='utf-8')
    try:
        q = subprocess.run(['nice', '-n', '15', 'ffmpeg', '-y', '-v', 'error', '-f', 'concat', '-safe', '0', '-i', str(liste), '-map', '0:v:0', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '25', '-pix_fmt', 'yuv420p', '-threads', '6', '-movflags', '+faststart', '-f', 'mp4', str(tmp)],
                           capture_output=True, text=True, timeout=4 * 3600, stdin=subprocess.DEVNULL)
        if q.returncode or not tmp.is_file() or tmp.stat().st_size < 100000:
            raise RuntimeError('ffmpeg: ' + (q.stderr or '')[-200:])
        os.replace(tmp, film)
    finally:
        liste.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    A._anstossen(0)
    return film.relative_to(ABLAGE.NAS).as_posix()


def waechter():
    import werkstatt_push
    import werkstatt_x2d_netz as N
    if werkstatt_push.kopie():          # (a copy of the data without a line to the printer sees the same folders on the server: it would write into the real log that the printer is off)
        return
    if gehoert not in N.hoerer:
        N.hoerer.append(gehoert)

    def runde():
        time.sleep(30)
        versucht = {}
        while True:
            _los.clear()
            warte = 300
            try:
                import werkstatt_archiv as A
                if A._lage['laeufe'] is None or not A._lage['laeufe']:          # (what has a film already stands there)
                    A._anstossen(0)
                    warte = 20
                else:
                    warte = _arbeit()
                    for r, teile in alte():
                        if versucht.get(r['t'], 0) < 2:
                            versucht[r['t']] = versucht.get(r['t'], 0) + 1
                            print('aufnahme: %s: %s aus %d alten Stücken' % (r['roh'], hole_alte(r, teile), len(teile)), flush=True)
            except Exception as e:
                print('aufnahme: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            _los.wait(warte)
    threading.Thread(target=_protokoll, name='druckprotokoll', daemon=True).start()
    threading.Thread(target=runde, name='aufnahme', daemon=True).start()

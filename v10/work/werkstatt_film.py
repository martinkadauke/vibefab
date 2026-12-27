"""vibeFab: time lapses to view and to share. CNC jobs' time lapses and CAM files can be viewed and shared directly from vibeFab, as can the X2D's time lapses. For jobs where an iPad was set up as a time lapse camera, individual sub-jobs can be picked by multiple selection with checkboxes, and a time lapse is computed from them and shown as a video that can be shared.

What there is to make one of (all of it only read):
  the iPad    CNC/_zeitraffer/<piece>/bilder/<time>__<job>.jpg, one every five seconds while the mill cuts (vibe-zeitraffer.js sends them, vibemill keeps them)
  the mill    its own camera: Home Assistant makes a film of three minutes from every run, and keeps the recording behind it (AVI, no browser plays it)
  the X2D     no time lapse at all, but a recording of the whole print: hours, up to 22 GB. Half a minute is made of it here

A film is made by ffmpeg on this server, last in line (nice 19, cores 10-19), one at a time, and never over 45 MB: a phone's share sheet takes no more than 50. Of a recording only the
pictures that are shown are read (schluesselbilder): seconds instead of minutes. Where films lie: Projects/<project>/filme, and 3DPrint/zeitraffer/<year>/<month> for prints; beside
each a .json that says what it shows and a .jpg to look at.

  alle()                the pieces there is something of: first those the iPad filmed
  stand(piece)          films, the iPad's pictures by job, the mill camera's runs, what is being made
  tat('rechnen'|'weg')  http(…) hands out films, stills and the jobs' own files        waechter() makes the prints' films by itself"""
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import tempfile
import threading
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_vorrang
import werkstatt_fraese as F
import werkstatt_vibemill as V

DATA = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt'
CNC, DRUCK = V.NAS / 'CNC', V.NAS / '3DPrint'
MAX_MB, FPS, LAENGEN = 45, 30, (15, 30, 60, 120)
BILD = re.compile(r'(\d{8}-\d{6})-\d{3}__([A-Za-z0-9_-]{1,60})\.jpg')
_lock = threading.Condition()
_reihe, _jobs, _serien = [], {}, {}


def _leise(befehl):
    vor = ['nice', '-n', '19']
    if shutil.which('taskset') and (os.cpu_count() or 1) >= 20:
        vor += ['taskset', '-c', os.environ.get('SCHAUBILD_KERNE', '10-19')]
    return vor + befehl


def _t(s):
    try:
        return time.mktime(time.strptime(str(s)[:15], '%Y%m%d-%H%M%S'))
    except (ValueError, OverflowError):
        return None


# ---------------------------------------------------------------- the piece and its sources
def _mappe(mid):
    m = next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == mid), None) if not str(mid).startswith('hand/') else None          # (the photo corner is a family's)
    if not m:
        raise LookupError('Dieses Werkstück gibt es nicht.')
    return m


def _projektordner(m):
    """where this piece's project lies on the NAS: the folder its plan came from, else the one of its project's name. Never below CNC/: that is vibemill's"""
    return ABLAGE.NAS / 'Projects' / ABLAGE.zu_mappe(m['id'], m.get('projekt') or '')


DAVOR = '~davor'


def _bilderordner(mid):
    d = F._leise('/api/zeitraffer?mappe=' + F.quote(mid, safe=''), 20)
    o = Path(str((d or {}).get('ordner') or '')) / 'bilder'
    return o if str(o).startswith(str(CNC) + os.sep) else None


def _stamm(datei):
    return re.sub(r'[^A-Za-z0-9_-]+', '_', str(datei or '').rsplit('.', 1)[0])[:60] or 'job'          # (as vibemill writes it into the picture's name)


def _namen(mid):
    """every picture of this piece by job -> {stem: [names in order]}. There can be fifty thousand: looked through at most every half minute. A piece made once more has two boards in its folder:
    the pictures of the first stand under a stem of their own, so that no film shows both"""
    a = _serien.get(mid)
    if a and time.time() - a[0] < 30:
        return a[1], a[2]
    o, je, ab = _bilderordner(mid), {}, F.R.seit(mid)
    ab = time.mktime(time.strptime(ab, '%Y-%m-%d %H:%M')) if ab else 0
    try:
        with os.scandir(o) as it:
            for e in it:
                q = BILD.fullmatch(e.name)
                if q:
                    je.setdefault(q.group(2) + (DAVOR if ab and (_t(e.name) or ab) < ab else ''), []).append(e.name)
    except (OSError, TypeError):
        pass
    for l in je.values():
        l.sort()
    _serien[mid] = (time.time(), o, je)
    while len(_serien) > 4:
        _serien.pop(next(iter(_serien)))
    return o, je


def _voll(datei, m):
    """'08_T3_feinschlichten_1.nc' -> '08 T3 feinschlichten 1', as the jobs are called everywhere (two of a piece may differ only by their number)"""
    j = next((j for j in m.get('jobs') or [] if j.get('datei') == datei), None)
    if j and j.get('nr'):
        return F.voll(j, m)
    n = re.match(r'(?:EXTERN[_-])?(\d{1,3}[a-z]?)[_-]', str(datei or ''), re.I)          # (a job that is no longer in the order: only its file still knows a number)
    return (n[1] + ' ' if n else '') + F.jobname(datei, m.get('werkstueck'), m.get('projekt'))


def serien(m):
    je, out = _namen(m['id'])[1], []
    jobs = {_stamm(j.get('datei')): (n, j) for n, j in enumerate(m.get('jobs') or [])}
    for s, l in je.items():
        n, j = jobs.get(s.removesuffix(DAVOR), (99, None))
        out.append(dict(job=s, name=_voll(j['datei'] if j else s.removesuffix(DAVOR), m) + (', erstes Mal' if s.endswith(DAVOR) else ''), bilder=len(l), von=_t(l[0]), bis=_t(l[-1]), da=bool(j)))
    return sorted(out, key=lambda x: x['von'] or 0)


def _lies(f, sonst):
    try:
        return json.loads(Path(f).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return sonst


def _k(pfad):
    return hashlib.sha256(str(pfad).encode()).hexdigest()[:16]


def laeufe(m):
    """what the mill's own camera filmed of this piece, the newest first; runs that have been rated lie with the piece, the others where Home Assistant puts them"""
    mid, out = m['id'], []
    def dazu(lauf, datei, start, dauer, film, bild, roh, gut=''):
        if film and film.is_file():
            out.append(dict(k=_k(film), lauf=lauf, datei=datei, name=_voll(datei, m) if datei else 'Lauf', t=_t(str(lauf) + '00') or 0, min=round(dauer or 0), mb=round(film.stat().st_size / 1e6, 1),
                            bild=_k(bild) if bild and bild.is_file() else '', roh=[dict(k=_k(r), mb=round(r.stat().st_size / 1e6)) for r in roh if r.is_file()], gut=gut, _wege=[film, bild, *roh]))
    wo = [(CNC / mid, e) for e in _lies(CNC / mid / 'feedback.json', [])] + [(f.parent, e) for f in CNC.glob('_fehlgeschlagen/*/feedback.json') for e in _lies(f, []) if e.get('auftrag') == mid.rsplit('/', 1)[-1]]
    for o, e in wo:
        if isinstance(e, dict):
            v = [o / 'videos' / Path(str(x)).name for x in e.get('videos') or []]
            dazu(e.get('lauf'), e.get('datei'), e.get('start'), e.get('dauer_min'), next((x for x in v if x.name.endswith('Zeitraffer.mp4')), None), next((x for x in v if x.suffix == '.jpg'), None), [x for x in v if x.suffix == '.avi'], e.get('ergebnis') or '')
    for l in (F._leise('/api/archiv/offen', 60) or {}).get('laeufe') or []:
        z = l.get('zuordnung') or {}
        if z.get('mappe') == mid and re.fullmatch(r'\d{8}-\d{4}', str(l.get('lauf'))):
            o = CNC / '_laeufe' / l['lauf']
            dazu(l['lauf'], z.get('datei'), l.get('start'), l.get('dauer_min'), o / 'zeitraffer.mp4', o / 'bild.jpg', [o / 'aufnahme.avi'])
    return sorted(out, key=lambda x: -x['t'])


def filme(m):
    """the films made here of this piece, the newest first"""
    out = []
    for f in (_projektordner(m) / 'filme').glob('*.json'):
        d = _lies(f, {})
        film = f.with_suffix('.mp4')
        if d.get('mappe') == m['id'] and film.is_file():
            out.append(dict({k: d.get(k) for k in ('namen', 'jobs', 'sek', 't', 'bilder', 'hoch')}, k=_k(film), name=film.stem, mb=round(film.stat().st_size / 1e6, 1), bild=_k(film.with_suffix('.jpg')), _wege=[film, film.with_suffix('.jpg')]))
    return sorted(out, key=lambda x: -(x['t'] or 0))


def _ohne(l):
    return [{k: v for k, v in x.items() if k != '_wege'} for x in l]


def _laufend(schluessel):
    with _lock:
        j = next((j for j in reversed(list(_jobs.values())) if j['wo'] == schluessel and (j['z'] in ('wartet', 'laeuft') or time.time() - j['ende'] < 600)), None)
        return dict({k: j.get(k) for k in ('id', 'z', 'anteil', 'fehler', 'sek', 'k', 'rechner')}, seit=round((j.get('ende') or time.time()) - j['t'])) if j else None


def stand(mid):
    m = _mappe(mid)
    import werkstatt_projektfilm as PF
    return dict(mappe=mid, titel=m.get('titel') or m.get('name') or '', filme=_ohne(filme(m)), serien=serien(m), laeufe=_ohne(laeufe(m)), rechnet=_laufend(mid), laengen=LAENGEN, projekt=PF.zu(mid))


def ipadbild(mid, job):
    """a picture out of the middle of this job's -> (its name, its bytes)"""
    o, je = _namen(_mappe(mid)['id'])
    l = je.get(str(job)) or []
    if not l:
        raise LookupError('Davon gibt es kein Bild.')
    n = l[len(l) // 2]
    return n, lambda: ('image/jpeg', (o / n).read_bytes())


_alle = dict(t=0, d=[])


def alle():
    """every piece there are pictures or films of -> [{mappe, titel, jobs (with pictures of the iPad), filme, laeufe, t, bild}], what the iPad filmed first, then the newest first"""
    if time.time() - _alle['t'] < 60:
        return _alle['d']
    try:
        ipad, out = {e.name for e in os.scandir(CNC / '_zeitraffer') if e.is_dir()}, []
    except OSError:
        ipad, out = set(), []
    for m in F._leise('/api/mappen', 45, []) or []:
        if str(m.get('id')).startswith('hand/'):
            continue
        s, f = serien(m) if m['id'].rsplit('/', 1)[-1] in ipad else [], filme(m)
        l = laeufe(m) if m.get('aufnahmen') or s or f else []
        if s or f or l:
            out.append(dict(mappe=m['id'], titel=m.get('titel') or m.get('name') or '', jobs=len(s), filme=len(f), laeufe=len(l), t=max([x['bis'] or 0 for x in s] + [x['t'] or 0 for x in f + l]),
                            bild=dict(job=s[-1]['job'], n=s[-1]['bilder'] // 500) if s else dict(k=next((x['bild'] for x in f + l if x['bild']), ''))))
    _alle.update(t=time.time(), d=sorted(out, key=lambda x: (not x['jobs'], -x['t'])))
    return _alle['d']


def kurz(mid):
    """only how far the film is that is being made"""
    return dict(mappe=mid, rechnet=_laufend(_mappe(mid)['id']))


def hat(m):
    """for the piece's page: is there anything to look at? (cheap: no picture is counted)"""
    try:
        o = _bilderordner(m['id'])
        return bool(m.get('aufnahmen') or (o and o.is_dir()) or any((_projektordner(m) / 'filme').glob('*.json')))
    except (OSError, RuntimeError):
        return False


# ---------------------------------------------------------------- one picture in many out of a long recording
def _kasten(f, bis):
    """the boxes of an MP4 from here to there -> (kind, begin of its content, end)"""
    while f.tell() < bis - 7:
        a = f.tell()
        g, art = struct.unpack('>I4s', f.read(8))
        k = 8
        if g == 1:
            g, k = struct.unpack('>Q', f.read(8))[0], 16
        e = bis if g == 0 else a + g
        if e <= a or e > bis:
            raise ValueError('mp4')
        yield art.decode('latin-1'), a + k, e
        f.seek(e)


def schluesselbilder(pfad, zahl):
    """an H.264 recording in MP4 -> (how many, generator of that many whole pictures, evenly over its length, as a stream ffmpeg takes). Only those bytes are read: of 22 GB some
    hundred MB. The pictures that stand for themselves come once a second; those between them need all the ones before and are left out"""
    with open(pfad, 'rb') as f:
        moov = next(((a, e) for art, a, e in _kasten(f, os.path.getsize(pfad)) if art == 'moov'), None)
        if not moov:
            raise ValueError('mp4')
        f.seek(moov[0])
        kopf = f.read(moov[1] - moov[0])
    import io
    b = io.BytesIO(kopf)

    def finde(weg, a, e):
        b.seek(a)
        for art, x, y in list(_kasten(b, e)):
            if art == weg[0]:
                if len(weg) == 1:
                    yield x, y
                else:
                    yield from finde(weg[1:], x, y)
    for a, e in finde(['trak', 'mdia', 'minf', 'stbl'], 0, len(kopf)):
        t = {art: (x, y) for art, x, y in list(_an(b, a, e))}
        if not all(k in t for k in ('stsd', 'stss', 'stsz', 'stsc')) or kopf[t['stsd'][0] + 12:t['stsd'][0] + 16] != b'avc1':
            continue
        c = kopf.find(b'avcC', t['stsd'][0], t['stsd'][1]) + 4
        lang, p, satz = (kopf[c + 4] & 3) + 1, c + 6, b''
        for _ in range(2):          # (how the pictures are to be read: once before each of them)
            n = kopf[p - 1] & (31 if not satz else 255)
            for _ in range(n):
                g = struct.unpack_from('>H', kopf, p)[0]
                satz += b'\0\0\0\1' + kopf[p + 2:p + 2 + g]
                p += 2 + g
            p += 1
        feld = lambda art, form, ab=4: struct.unpack_from('>%d%s' % (struct.unpack_from('>I', kopf, t[art][0] + ab)[0], form), kopf, t[art][0] + ab + 4)
        gleich, menge = struct.unpack_from('>II', kopf, t['stsz'][0] + 4)
        gross = [gleich] * menge if gleich else feld('stsz', 'I', 8)
        stueck = feld('co64', 'Q') if 'co64' in t else feld('stco', 'I')
        n3 = struct.unpack_from('>I', kopf, t['stsc'][0] + 4)[0]
        je = struct.unpack_from('>%dI' % (3 * n3), kopf, t['stsc'][0] + 8)
        wahl = feld('stss', 'I')
        if len(wahl) > zahl:
            wahl = [wahl[i * len(wahl) // zahl] for i in range(zahl)]
        wo, nr, i = {}, 1, 0          # (sample number -> its place in the file)
        soll = set(wahl)
        for s in range(1, len(stueck) + 1):
            while i + 1 < n3 and je[3 * (i + 1)] <= s:
                i += 1
            ort = stueck[s - 1]
            for _ in range(je[3 * i + 1]):
                if nr > menge:
                    break
                if nr in soll:
                    wo[nr] = ort
                ort += gross[nr - 1]
                nr += 1

        def bilder():
            with open(pfad, 'rb') as f:
                for s in wahl:
                    if s not in wo:
                        continue
                    f.seek(wo[s])
                    roh, q, aus = f.read(gross[s - 1]), 0, [satz]
                    while q + lang < len(roh):
                        g = int.from_bytes(roh[q:q + lang], 'big')
                        if g <= 0 or q + lang + g > len(roh):
                            break
                        aus.append(b'\0\0\0\1' + roh[q + lang:q + lang + g])
                        q += lang + g
                    yield b''.join(aus)
        return len(wahl), bilder()
    raise ValueError('mp4')


def _an(b, a, e):
    b.seek(a)
    yield from _kasten(b, e)


# ---------------------------------------------------------------- making a film
def _bauen(j, *a, **k):
    import werkstatt_rechenbuch as RB
    with RB.mit('Zeitraffer', str(j.get('name') or ''), str(j.get('titel') or 'Zeitraffer')):
        return _film(j, *a, **k)


def _film(j, eingabe, ziel, zahl, rate, strom=None, wahl=''):
    """ffmpeg with its progress; the finished film appears whole or not at all"""
    sek = max(1.0, zahl / rate)
    kbit = int(min(7000, MAX_MB * 8000 * .92 / sek))
    ziel.parent.mkdir(parents=True, exist_ok=True)
    teil = ziel.with_name('.' + ziel.stem + '.teil.mp4')
    v = (wahl + ',' if wahl else '') + "scale='if(gte(iw,ih),min(1920,iw),-2)':'if(gte(iw,ih),-2,min(1920,ih))',scale=trunc(iw/2)*2:trunc(ih/2)*2,deflicker=size=5:mode=pm,format=yuv420p"
    raus = ['-an', '-vf', v, '-r', str(FPS), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23', '-maxrate', '%dk' % kbit, '-bufsize', '%dk' % (2 * kbit), '-movflags', '+faststart', str(teil)]
    import werkstatt_schnitt as SCHNITT
    s = SCHNITT.Schnitt(str(j.get('mappe') or j.get('name') or 'Film').rsplit('/', 1)[-1], str(j.get('name') or j.get('titel') or 'Zeitraffer'), j.get('er', True))
    try:
        if strom:          # (the pictures read out of a long recording: a file, so that they can travel)
            with open(s.o / 'strom.h264', 'wb') as f:
                for b in strom:
                    f.write(b)
                    if j.get('weg'):
                        raise ValueError('Abgebrochen.')
            eingabe = [str(s.o / 'strom.h264') if e == 'pipe:0' else e for e in eingabe]
        s.ff([*eingabe, *raus], sek)
        if wahl:          # (it would have to take a whole recording along)
            s.gross = SCHNITT.HOECHSTENS + 1
        s.laufen(j, teil)
        if not teil.is_file() or teil.stat().st_size < 1000:
            raise RuntimeError('ffmpeg: leerer Film')
    except BaseException:
        teil.unlink(missing_ok=True)
        shutil.rmtree(s.o, ignore_errors=True)
        raise
    teil.replace(ziel)
    subprocess.run(_leise(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-nostdin', '-ss', '%.1f' % (sek * .6), '-i', str(ziel), '-frames:v', '1', '-vf', "scale='min(720,iw)':-2", str(ziel.with_suffix('.jpg'))]), timeout=60, stdin=subprocess.DEVNULL)
    return round(sek, 1)


def _masse(pfad):
    """a JPEG's width and height, out of its first bytes; None: it cannot be read"""
    try:
        with open(pfad, 'rb') as f:
            if f.read(2) != b'\xff\xd8':
                return None
            while True:
                b = f.read(4)
                if len(b) < 4 or b[0] != 0xFF:
                    return None
                n = struct.unpack('>H', b[2:])[0]
                if 0xC0 <= b[1] <= 0xCF and b[1] not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack('>xHH', f.read(5))
                    return w, h
                f.seek(n - 2, 1)
    except (OSError, struct.error):
        return None


def _ein_format(o, alle, seh=None):
    """only the pictures of the format there are most of, in their order (the iPad may be turned from upright to lying while a job runs, and the longer part should be filmed, not the beginning). There can be fifty thousand: every fortieth is looked at, and those in between only where it changes"""
    je, seh = {}, seh or _masse

    def da(i):
        if i not in je:
            je[i] = seh(o / alle[i])
        return je[i]
    offen, art = [(0, len(alle) - 1)], [None] * len(alle)
    while offen:
        a, b = offen.pop()
        if b - a <= 1 or da(a) == da(b) and b - a <= 40:
            for i in range(a, b + 1):
                art[i] = da(i) if i in je or b - a <= 1 else da(a)
            continue
        m = (a + b) // 2
        offen += [(a, m), (m, b)]
    zahl = {}
    for x in art:
        if x:
            zahl[x] = zahl.get(x, 0) + 1
    if len(zahl) < 2:
        return alle, lambda n: True
    viel = max(zahl, key=lambda x: zahl[x])
    gut = [n for n, x in zip(alle, art) if x == viel]
    return (gut, lambda n: seh(o / n) == viel) if len(gut) >= 10 else (alle, lambda n: True)


def _aus_bildern(j):
    m = _mappe(j['mappe'])
    o, je = _namen(m['id'])
    alle = sorted(n for s in j['jobs'] for n in je.get(s, []))
    if len(alle) < 10:
        raise ValueError('Dafür gibt es zu wenige Bilder.')
    alle, passt = _ein_format(o, alle)
    soll = j['sek'] * FPS
    zahl = min(len(alle), soll)
    rate = FPS if len(alle) >= soll else max(12, min(FPS, round(len(alle) / j['sek'])))
    wahl = [n for n in (alle[i * len(alle) // zahl] for i in range(zahl)) if passt(n)]          # (a single one of the other format, between two that were looked at, is found here)
    zahl = len(wahl)
    titel = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '-', str(m.get('titel') or m.get('name') or 'Zeitraffer')).strip(' .')[:60]
    ziel = _projektordner(m) / 'filme' / ('%s %s.mp4' % (titel, time.strftime('%Y-%m-%d %H%M', time.localtime(j['t']))))
    with tempfile.NamedTemporaryFile('w', suffix='.txt', encoding='utf-8') as l:
        l.write(''.join("file '%s'\n" % str(o / n).replace("'", "'\\''") for n in wahl))
        l.flush()
        sek = _bauen(j, ['-f', 'concat', '-safe', '0', '-r', str(rate), '-i', l.name], ziel, zahl, rate)
    namen, drin = {s['job']: s['name'] for s in serien(m)}, set(alle)
    jobs = [s for s in j['jobs'] if not drin.isdisjoint(je.get(s, []))]          # (what is really to be seen in it)
    ziel.with_suffix('.json').write_text(json.dumps(dict(mappe=m['id'], titel=m.get('titel') or '', kamera='ipad', jobs=jobs, namen=[namen.get(s, s) for s in jobs], sek=sek, bilder=len(alle), t=round(time.time()), hoch=True), ensure_ascii=False), encoding='utf-8')
    return ziel


def _druckziel(film):
    """history/<year>/<month>/<print>.mp4 -> its time lapse, in a folder of the same order beside it"""
    w = Path(film)
    return ABLAGE.druckfilme() / Path(*w.parts[2:]).with_suffix('.mp4') if w.parts[:2] == ('3DPrint', 'history') else ABLAGE.druckfilme() / (w.stem + '.mp4')


def _aus_aufnahme(j):
    quelle, ziel = V.NAS / j['film'], _druckziel(j['film'])
    soll = j['sek'] * FPS
    if quelle.suffix.lower() == '.mp4':
        try:
            zahl, strom = schluesselbilder(quelle, soll)
            if zahl >= 20:
                sek = _bauen(j, ['-f', 'h264', '-r', str(FPS), '-i', 'pipe:0'], ziel, zahl, FPS, strom)
                return _druck_fertig(j, ziel, sek)
        except (ValueError, struct.error, IndexError):
            pass
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=avg_frame_rate:format=duration', '-of', 'json', str(quelle)], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    d = json.loads(r.stdout or '{}')
    a, b = (int(x) for x in str((d.get('streams') or [{}])[0].get('avg_frame_rate') or '0/1').split('/'))
    ganz = float((d.get('format') or {}).get('duration') or 0) * (a / b if b else 0)
    if ganz < 20:
        raise ValueError('Diese Aufnahme ist zu kurz.')
    jedes = max(1, int(ganz // soll))
    sek = _bauen(j, ['-i', str(quelle)], ziel, int(ganz / jedes), FPS, wahl='select=not(mod(n\\,%d)),setpts=N/%d/TB' % (jedes, FPS))
    return _druck_fertig(j, ziel, sek)


def _druck_fertig(j, ziel, sek):
    ziel.with_suffix('.json').write_text(json.dumps(dict(film=j['film'], name=j.get('name') or '', sek=sek, t=round(time.time())), ensure_ascii=False), encoding='utf-8')
    return ziel


def _sichern():
    f = DATA / 'filme.json'
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps([{k: j[k] for k in ('id', 'wo', 't', 'sek', 'mappe', 'jobs', 'film', 'name', 'projekt', 'clips', 'titel', 'mal', 'er', 'druck') if k in j} for j in _reihe + [x for x in _jobs.values() if x['z'] == 'laeuft'] if not j.get('weg')], ensure_ascii=False), encoding='utf-8')


def bestellen(wo, sek, eilig=True, **k):
    with _lock:
        j = next((j for j in _jobs.values() if j['wo'] == wo and j['z'] in ('wartet', 'laeuft')), None)
        if j:
            raise ValueError('Ein Film davon entsteht gerade schon.')
        t = time.time()
        j = dict(id='%x' % int(t * 1000), wo=wo, t=t, sek=sek if sek in LAENGEN else 60, z='wartet', anteil=0, er=eilig, wer=werkstatt_vorrang.wer(), **k)
        _jobs[j['id']] = j
        _reihe.insert(0, j) if eilig else _reihe.append(j)
        for alt in [x for x in _jobs.values() if x.get('ende') and t - x['ende'] > 3600]:
            _jobs.pop(alt['id'])
        _sichern()
        _lock.notify_all()
    return j


def halt(wo):
    with _lock:
        for j in _jobs.values():
            if j['wo'] == wo and j['z'] in ('wartet', 'laeuft'):
                j['weg'] = True
                if j['z'] == 'wartet':
                    j.update(z='weg', ende=time.time())
        _sichern()


ABGEWUERGT = re.compile(r'ffmpeg (?:255|-2|-9|-15|130|137|143)\b')


def _sag(j, k):
    """the film is there (k), or did not work (''): a message to the user's phone that leads right to it (werkstatt_meldungen.gemacht). Not for the films that are made by themselves"""
    if not j.get('er'):
        return
    try:
        import werkstatt_meldungen as M
        film = '&film=' + k if k else ''
        if j.get('projekt'):
            wo, name, bild = 'projektvideo=' + F.quote(j['projekt'], safe=''), j.get('titel') or j['projekt'].replace('_', ' '), '/werkstatt/filme/datei?projekt=%s&k=' % F.quote(j['projekt'], safe='')
            import werkstatt_projektfilm as PF
            bild += next((f['bild'] for f in PF.filme(j['projekt']) if f['k'] == k), '') if k else ''
        elif j.get('mappe'):
            wo, name, bild = 'jobvideo=' + F.quote(j['mappe'], safe=''), _mappe(j['mappe']).get('titel') or 'Zeitraffer', ''
        else:
            i, n = (j.get('druck') or ['', 0])[:2]
            wo, film, name, bild = 'druckvideo=%s&n=%s&name=%s' % (F.quote(str(i), safe=''), n, F.quote((j.get('name') or 'Druck')[:60], safe='')), '', j.get('name') or 'Druck', '/werkstatt/filme/datei?druck=%s&n=%s&bild=1' % (F.quote(str(i), safe=''), n) if k else ''
        M.gemacht('film', 'film|' + j['wo'], name + (': Video ist fertig' if k else ': Video ging nicht'), '/werkstatt#' + wo + film, foto=bild if bild and not bild.endswith('=') else '', text='Tipp zum Verschicken' if k else '')
    except Exception as e:          # (the film is there in any case)
        print('film sag:', type(e).__name__, str(e)[:200], flush=True)


def _arbeiter():
    while True:
        with _lock:
            while not _reihe:
                _lock.wait()
            j = _reihe.pop(0)
            if j.get('weg'):
                continue
            j['z'] = 'laeuft'
        try:
            with werkstatt_vorrang.mit(j.get('wer')):
                if j.get('projekt'):
                    import werkstatt_projektfilm as PF
                    ziel = PF.bauen(j)
                else:
                    ziel = _aus_bildern(j) if j.get('mappe') else _aus_aufnahme(j)
            _sag(j, _k(ziel))
            j.update(z='fertig', anteil=1, k=_k(ziel))
        except Exception as e:
            j.update(z='weg' if j.get('weg') else 'fehler', fehler=str(e)[:200] if isinstance(e, (ValueError, LookupError)) else 'Der Film ließ sich nicht rechnen.')
            if not j.get('weg'):
                print('film: %s: %s: %s' % (j['wo'], type(e).__name__, str(e)[:500]), flush=True)
            # (ffmpeg was told to stop from outside: the server is being restarted. That is no error of the film: it stays in the list, and is made when the server is back, so the phone is not told it is ready when no video arrived)
            if j['z'] == 'fehler' and ABGEWUERGT.search(str(e)) and j.get('mal', 0) < 3:
                j.update(z='wartet', anteil=0, fehler='', mal=j.get('mal', 0) + 1)
                with _lock:
                    _reihe.insert(0, j)
                    _sichern()
                time.sleep(4)
                continue
            if j['z'] == 'fehler':
                _sag(j, '')
        j['ende'] = time.time()
        with _lock:
            _sichern()


_schlecht = {}          # {recording: how often no film could be made of it}
GELOESCHT = ABLAGE.werkstatt('zeitraffer_weg.json')          # [recordings whose time lapse was deleted: it is not made again by itself]


def _geloescht(film=None, an=True):
    l = _lies(GELOESCHT, [])
    if film:
        l = [f for f in l if f != film] + ([film] if an else [])
        tmp = GELOESCHT.with_suffix('.tmp')
        tmp.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(l, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, GELOESCHT)
    return set(l)


def ohne_film():
    """[(print, which run, the run, its recording)] of the prints that were filmed and have no time lapse yet, the newest first. All recordings count, not only the X2D's own format, so similar cases also go into the queue without a tap"""
    import werkstatt_archiv as A
    weg = _geloescht()
    return [(x, nr, r, r['film']) for x in A._lage['e'] or [] for nr, r in enumerate(x['laeufe'])
            if r.get('film') and r['film'] not in weg and _schlecht.get(r['film'], 0) < 2 and r['film'].lower().endswith(('.mp4', '.avi', '.mkv', '.mov')) and not _druckziel(r['film']).is_file()]


weck = threading.Event()


def _drucke():
    """the prints' films by themselves: of every recording that has none yet, the newest first, one after the other while nobody waits for one"""
    import werkstatt_aufnahme
    time.sleep(90)
    while True:
        try:
            import werkstatt_archiv as A
            A.stand('', 0, 1)
            for x, nr, r, w in ohne_film():
                if not _druckziel(w).is_file():          # (or it has just been requested)
                    try:
                        if w not in werkstatt_aufnahme.FRISCH and time.time() - (V.NAS / w).stat().st_mtime < 90:          # (somebody may still be copying it there; what the app files itself is complete)
                            continue
                        j = bestellen('druck|' + w, 30, eilig=False, film=w, name=x['name'])
                    except (OSError, ValueError):
                        continue
                    while j['z'] in ('wartet', 'laeuft'):
                        time.sleep(3)
                    if j['z'] == 'fehler':
                        _schlecht[w] = _schlecht.get(w, 0) + 1
                    elif j['z'] == 'fertig' and r.get('e') and time.time() - r['e'] < 12 * 3600:          # (the print was taken out long ago, and its card went with it: so the film says itself that it is there)
                        import werkstatt_meldungen as M
                        import werkstatt_projektfilm as PF
                        o = x.get('ordner') or PF.projekt_von(x['id'])
                        M.sage('zeitraffer|' + w, 'drucker', 'zeitraffer', 'info', x['name'] + ': Zeitraffer ist da', '', tag='zeitraffer|' + x['id'], ziel='/werkstatt#druckvideo=%s&n=%d&name=%s' % (F.quote(x['id'], safe=''), nr, F.quote(x['name'][:60], safe='')), druck=r['roh'], seit=r['e'],
                               foto='/werkstatt/filme/datei?druck=%s&n=%d&bild=1' % (F.quote(x['id'], safe=''), nr))          # (a tap plays it, ready to be shared; the phone is notified of it)
                    time.sleep(20)
        except Exception as e:
            print('film waechter:', type(e).__name__, str(e)[:200], flush=True)
        if weck.wait(150):          # (a recording has just come: the archive knows it a few seconds later)
            weck.clear()
            time.sleep(8)


def waechter():
    if not shutil.which('ffmpeg'):
        print('film: ohne ffmpeg gibt es keine Zeitraffer', flush=True)
        return
    for d in _lies(DATA / 'filme.json', []):          # (what was waiting when the server was started anew)
        j = dict(d, z='wartet', anteil=0)
        _jobs[j['id']] = j
        _reihe.append(j)
    threading.Thread(target=_arbeiter, name='film', daemon=True).start()
    threading.Thread(target=_drucke, name='film-drucke', daemon=True).start()
    import werkstatt_projektfilm
    werkstatt_projektfilm.waechter()


# ---------------------------------------------------------------- the X2D's side (werkstatt_archiv shows it with the print)
def druck(film):
    """-> {da, mb, sek, rechnet} for one recording of the archive"""
    if not film:
        return None
    z = _druckziel(film)
    out = dict(rechnet=_laufend('druck|' + film))
    try:
        out.update(da=True, mb=round(z.stat().st_size / 1e6, 1), sek=_lies(z.with_suffix('.json'), {}).get('sek'))
    except OSError:
        out['da'] = False
    return out


# ---------------------------------------------------------------- orders and addresses
def tat(was, d):
    if was.startswith('projekt_'):
        import werkstatt_projektfilm as PF
        return PF.tat(was[8:], d)
    if was == 'druck':
        import werkstatt_archiv as A
        x = A.finde(str(d.get('id') or ''))
        w = A._weg(x, d.get('n') or 0, 'film')
        _geloescht(w, False)
        bestellen('druck|' + w, int(d.get('sek') or 30), film=w, name=x['name'], druck=[x['id'], int(d.get('n') or 0)])
        return dict(film=druck(w))
    if was == 'druck_weg':          # (the time lapse of a print; the recording itself stays, and it can be made again out of that)
        import werkstatt_archiv as A
        w = A._weg(A.finde(str(d.get('id') or '')), d.get('n') or 0, 'film')
        z = _druckziel(w)
        if not z.is_file():
            raise LookupError('Diesen Film gibt es nicht mehr.')
        _geloescht(w)
        for f in (z, z.with_suffix('.jpg'), z.with_suffix('.json')):
            f.unlink(missing_ok=True)
        return dict(film=druck(w))
    m = _mappe(str(d.get('mappe') or ''))
    if was == 'rechnen':
        da = {s['job'] for s in serien(m)}
        jobs = [str(x) for x in d.get('jobs') or [] if str(x) in da]
        if not jobs:
            raise ValueError('Wähle mindestens einen Job.')
        bestellen(m['id'], int(d.get('sek') or 60), mappe=m['id'], jobs=jobs)
    elif was == 'halt':
        halt(m['id'])
    elif was == 'weg':          # (only a film made here: it can be made again from the same pictures)
        f = next((f for f in filme(m) if f['k'] == d.get('k')), None)
        if not f:
            raise LookupError('Diesen Film gibt es nicht mehr.')
        for w in (f['_wege'][0], f['_wege'][1], f['_wege'][0].with_suffix('.json')):
            w.unlink(missing_ok=True)
        _alle['t'] = 0
    else:
        raise ValueError('Das gibt es hier nicht.')
    return dict(filme=stand(m['id']))


def http(h, sub, q):
    """GET /werkstatt/filme/datei?mappe=&k= (a film, a still, a recording) · ?druck=&n= (a print's film; &bild=1 its still) · nc?mappe=&datei= (a job's own file); &laden=1 to keep it"""
    import werkstatt_archiv as A
    eins = lambda k: (q.get(k) or [''])[0]
    typ = lambda w: {'.mp4': 'video/mp4', '.jpg': 'image/jpeg', '.avi': 'video/x-msvideo'}.get(w.suffix.lower(), 'application/octet-stream')
    if sub == 'datei' and eins('druck'):
        x = A.finde(eins('druck'))
        roh = A._weg(x, eins('n') or 0, 'film')
        w = _druckziel(roh)
        if eins('bild'):
            w = w.with_suffix('.jpg')
        else:          # (once played, the note that it is there is over)
            import werkstatt_meldungen as M
            M.gesehen('film|druck|' + roh, 'zeitraffer|' + x['id'])
        return A.senden(h, w, typ(w), '%s Zeitraffer%s' % (x['name'], w.suffix) if eins('laden') else None)
    if sub == 'datei' and eins('vorschau'):
        import werkstatt_vorschau
        w = werkstatt_vorschau.datei(eins('vorschau'), bool(eins('bild')))
        return A.senden(h, w, typ(w))
    if sub == 'datei' and eins('projekt'):          # (the film of a whole project)
        import werkstatt_projektfilm as PF
        w = PF.datei(eins('projekt'), eins('k'))
        return A.senden(h, w[0], typ(w[0]), w[1] if eins('laden') else None) if w else h._send(404, {'error': 'Diesen Film gibt es nicht mehr.'})
    if sub == 'nc' and '@' in eins('mappe'):          # (a file of an earlier version)
        import werkstatt_fassungen as FA
        w = FA.datei(eins('mappe'), eins('datei'))
        return A.senden(h, w, 'text/plain; charset=utf-8', '%s %s' % (re.sub(r'[\\/:*?"<>|]+', '-', FA.mappe(eins('mappe'))['titel']), w.name))
    m = _mappe(eins('mappe'))
    if sub == 'datei':
        for x in filme(m) + laeufe(m):
            for w in x['_wege']:
                if w and _k(w) == eins('k'):
                    n = w.name if x.get('namen') is not None else '%s %s%s' % (re.sub(r'[\\/:*?"<>|]+', '-', m.get('titel') or 'Zeitraffer'), x['name'], w.suffix)
                    return A.senden(h, w, typ(w), n if eins('laden') or w.suffix == '.avi' else None)
    if sub == 'nc' and any(j.get('datei') == eins('datei') for j in m.get('jobs') or []) and '/' not in eins('datei'):
        w = CNC / m['id'] / 'makera' / eins('datei')
        return A.senden(h, w, 'text/plain; charset=utf-8', '%s %s' % (re.sub(r'[\\/:*?"<>|]+', '-', m.get('titel') or ''), w.name))
    return h._send(404, {'error': 'Diese Datei gibt es nicht.'})

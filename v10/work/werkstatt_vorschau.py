"""vibeFab: quick looks at the recordings of a project, before the real film is made.

They are made in the background without the user asking: one video per job, one per piece (not relevant for 3D prints), one of the whole project with the proposed jobs, one with all jobs. All are 3x faster than the fastest normal film and are for viewing only. They can be deleted from the server again.

The shortest real film takes 15 seconds, so a look takes 5: sixty pictures, small, without sound. Those of a piece and of the whole are put together out of the jobs' own ones, so they cost next to nothing.
  stand(name, quellen)   {jobs: {k: id}, stuecke: {piece: id}, vorschlag, alles, offen}      datei(id) -> path
A look goes when nobody has wanted it for two weeks, and with the recordings it was made of."""
import hashlib
import json
import subprocess
import threading
import time

import werkstatt_ablage as ABLAGE
import werkstatt_film as FI

DATEN = ABLAGE.werkstatt('vorschau')
ZAHL, FPS, B, H = 60, 12, 480, 360
FORMAT = 'scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d,setsar=1' % (B, H, B, H)
AUS = ['-an', '-r', str(FPS), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '29', '-pix_fmt', 'yuv420p', '-g', '12', '-video_track_timescale', '12000', '-movflags', '+faststart', '-threads', '2']
_vorn, _kaputt, _wach, _z = [], {}, threading.Event(), {'an': False}


def _id(*was):
    return hashlib.sha1('|'.join(str(w) for w in was).encode()).hexdigest()[:20]


def _job(q):
    return _id('job1', q['k'], q.get('n'), q.get('min'))


def _reihe(l):
    return _id('reihe1', *[_job(q) for q in l])


def _da(i):
    f = DATEN / (i + '.mp4')
    return f if f.is_file() else None


def _stuecke(quellen):
    d = {}
    for q in quellen:
        if q['art'] != 'druck' and not q.get('dazu'):
            d.setdefault(q['stueck'], []).append(q)
    return {s: l for s, l in d.items() if len(l) > 1}


def stand(name, quellen):
    """what there is, and it is made next what is missing"""
    if name in _vorn:
        _vorn.remove(name)
    _vorn.insert(0, name)
    del _vorn[12:]
    _wach.set()
    jobs = {q['k']: _job(q) for q in quellen}
    vor = [q for q in quellen if q['an']]
    ids = dict(stuecke={s: _reihe(l) for s, l in _stuecke(quellen).items()}, vorschlag=_reihe(vor) if len(vor) > 1 else '', alles=_reihe(quellen) if len(quellen) > len(vor) and len(quellen) > 1 else '')
    da = lambda i: i if i and _da(i) else ''
    offen = sum(1 for i in [*jobs.values(), *ids['stuecke'].values(), ids['vorschlag'], ids['alles']] if i and not _da(i) and i not in _kaputt)
    return dict(jobs={k: i for k, i in jobs.items() if _da(i)}, stuecke={s: i for s, i in ids['stuecke'].items() if _da(i)}, vorschlag=da(ids['vorschlag']), alles=da(ids['alles']), offen=offen)


def fertig(q):
    i = _job(q)
    return i if _da(i) else ''


def datei(i, bild=False):
    f = _da(str(i)) if str(i).isalnum() else None
    if not f:
        raise LookupError('Diese Vorschau gibt es nicht mehr.')
    f.touch()          # (wanted: it stays)
    if bild:          # (a still out of its second half: there is something to see by then)
        b = f.with_suffix('.jpg')
        if not b.is_file():
            subprocess.run(['ffmpeg', '-y', '-v', 'error', '-nostdin', '-i', str(f), '-vf', 'select=gte(n\\,%d)' % (ZAHL * 7 // 10), '-frames:v', '1', '-q:v', '5', str(b)], capture_output=True, timeout=30, stdin=subprocess.DEVNULL)
        return b if b.is_file() else f
    return f


def _ff(args, ziel):
    tmp = ziel.with_suffix('.neu.mp4')
    try:
        r = subprocess.run(FI._leise(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-nostdin', *args, *AUS, str(tmp)]), capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
        if r.returncode or not tmp.is_file() or tmp.stat().st_size < 1000:
            raise RuntimeError((r.stderr or 'leer')[-200:])
        tmp.replace(ziel)
    finally:
        tmp.unlink(missing_ok=True)


def _liste(wege, ziel):
    f = ziel.with_suffix('.txt')
    f.write_text(''.join("file '%s'\n" % str(w).replace("'", "'\\''") for w in wege), encoding='utf-8')
    return f


def _mach_job(q, x):
    import werkstatt_projektfilm as PF
    ziel = DATEN / (_job(q) + '.mp4')
    e = PF._quelle(q, x)
    if e.get('film'):
        _ff(['-i', str(e['film']), '-vf', 'select=not(mod(n\\,%d)),setpts=N/%d/TB,%s' % (max(1, e['menge'] // ZAHL), FPS, FORMAT), '-frames:v', str(ZAHL)], ziel)
        return
    l = e['bilder']
    zahl = min(len(l), ZAHL)
    liste = _liste([e['ordner'] / l[i * len(l) // zahl] for i in range(zahl) if e['passt'](l[i * len(l) // zahl])], ziel)
    try:
        _ff(['-f', 'concat', '-safe', '0', '-r', str(FPS), '-i', str(liste), '-vf', FORMAT, '-frames:v', str(ZAHL)], ziel)
    finally:
        liste.unlink(missing_ok=True)


def _mach_reihe(l):
    """several jobs after each other: ten seconds for the whole, five for a piece of one or two"""
    ziel, wege = DATEN / (_reihe(l) + '.mp4'), [f for f in (_da(_job(q)) for q in l) if f]
    if not wege:
        raise RuntimeError('keine Teile')
    bilder = ZAHL if len(wege) < 4 else 2 * ZAHL
    liste = _liste(wege, ziel)
    try:
        _ff(['-f', 'concat', '-safe', '0', '-i', str(liste), '-vf', 'select=not(mod(n\\,%d)),setpts=N/%d/TB' % (max(1, round(len(wege) * ZAHL / bilder)), FPS), '-frames:v', str(bilder)], ziel)
    finally:
        liste.unlink(missing_ok=True)


def _brauchen():
    """[(id, project, what makes it)] of every look there should be, in the order they are made: first the projects being viewed, then those with the newest recordings, in the end every one there is. What is still being recorded waits until it is over: it would be another one every minute"""
    import werkstatt_projektfilm as PF
    alle, out, jetzt = PF._sammeln(), [], time.time()
    q = {n: PF.quellen(x, n) for n, x in alle.items()}
    folge = sorted((n for n in q if q[n]), key=lambda n: (_vorn.index(n) if n in _vorn else 99, -max(e['t'] for e in q[n])))
    for name in folge:
        l = [e for e in q[name] if e['t'] + 60 * (e.get('min') or 0) < jetzt - 900]
        out += [(_job(e), name, lambda e=e, x=alle[name]: _mach_job(e, PF.woher(e, x))) for e in l]
        vor = [e for e in l if e['an']]
        out += [(_reihe(r), name, lambda r=r: _mach_reihe(r)) for r in [*_stuecke(l).values(), vor if len(vor) > 1 else [], l if len(l) > max(1, len(vor)) else []] if r]
    return out


def _fehlen():
    return [w for w in _brauchen() if not _da(w[0]) and w[0] not in _kaputt]


def _naechstes():
    l = _fehlen()
    _z['fehlen'] = [w[1] for w in l]
    return (l[0][0], l[0][2]) if l else None


def kommt():
    """[(project, how many looks are still missing)], the next one first (werkstatt_warteschlange)"""
    d = {}
    for n in _z.get('fehlen') or []:
        d[n] = d.get(n, 0) + 1
    return list(d.items())


def _raeumen():
    """what no recording needs any more goes after a day: a project was given another recording, or one grew"""
    da = {w[0] for w in _brauchen()}
    for f in DATEN.glob('*.mp4') if len(da) > 5 else ():          # (the archive still sleeps: then nothing goes)
        if f.stem not in da and time.time() - f.stat().st_mtime > 86400:
            f.unlink(missing_ok=True)
            f.with_suffix('.jpg').unlink(missing_ok=True)


def waechter():
    if _z['an']:
        return
    _z['an'] = True

    def runde():
        time.sleep(150)
        DATEN.mkdir(parents=True, exist_ok=True)
        geraeumt = 0
        while True:
            warte = 300
            try:
                if time.time() - geraeumt > 6 * 3600:
                    geraeumt = time.time()
                    _raeumen()
                a = _naechstes()
                if a:
                    warte = .2 if _vorn else 2
                    try:
                        a[1]()
                    except Exception as e:          # (a recording that cannot be read has no look; tried again after the next start)
                        _kaputt[a[0]] = time.time()
                        print('vorschau: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
            except Exception as e:
                print('vorschau: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            _wach.wait(warte)
            _wach.clear()
    threading.Thread(target=runde, name='vorschau', daemon=True).start()

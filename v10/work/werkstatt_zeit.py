"""vibeFab: every job at the mill as something to move through in time, with a slider for the 3D movement of what happens in the job. The data has to be precomputed, so the server computes it as soon as a job is created.

  waechter()           checks every minute whether a folder has a job without its picture, or one from an older version of the job, and has it made. Nobody has to ask for it
  stand(folder, job)   fertig | laeuft | wartet | fehler; whoever asks puts that folder first in line
  daten(folder, job)   what the page plays (cam_zeit.packe, vibe-zeit.js)

One run on the compute server per folder: a piece in the 4th axis can only be computed from its first job on, and the runs are cheap (seconds for a board, some minutes for a large figure). Last
in line there, first when the user is waiting for it. The output lies in zwischen/zeitachsen, one place per job: a new version replaces the old one. As long as only the computing program
has changed, the old picture is shown until the new one is there. Folders of the photo corner (hand/) are never read."""
import hashlib
import json
import re
import shutil
import threading
import time
from pathlib import Path

import nasweg
import programmzeichen
import werkstatt_ablage as ABLAGE
import werkstatt_rechenfehler as RF
import werkstatt_vorrang
import werkstatt_cam as C
import werkstatt_fassungen as FA
import werkstatt_fraese as F

LAEUFER = ('cam_zeit.py', 'cam_job.py', 'brett_loecher.py', 'kontur.py', 'nasweg.py', *(n for n in C.LAEUFER if n != 'kontur.py'), 'fertig_form.py', 'laserton.py', 'nc_rest.py')          # (the planner's own list: a new module of it goes along by itself)
OHNE_LASER = ('80e5c8b6ee4d', '8d98ed7e0e4b')          # (results computed with this code hold as long as no laser is involved: a burnt picture now has its tones)
OHNE_GUSS = ('f88827d1a9fc',)          # (and with this one as long as nothing is poured on the piece: resin is now there in its color)
JOB = re.compile(r'[^/\\]{1,140}\.nc', re.I)
HAND = re.compile(r'[^/\\]{1,140}\.md', re.I)
_lock = threading.Condition()
_vorn, _jetzt, _fehler, _marke = [], {}, {}, dict(t=0.0, d='')          # folders the user looks at, the last one first · the run that is on · {folder: (when, how often, why)}


def _code():
    """a short mark of what reckons, read again every half minute"""
    if time.time() - _marke['t'] > 30:
        _marke.update(t=time.time(), d=programmzeichen.zeichen((*(C.HIER / n for n in LAEUFER[:4]), *(ABLAGE.bildcode() / 'vibemill' / 'app' / n for n in ('bahn.py', 'bilder.py', 'mappen.py', 'harz.py')))))
    return _marke['d']


def _mappen():
    return [m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') and not str(m['id']).startswith('hand/')]


def _guss(j):
    """a pour between two jobs has its time to move through as well (cam_zeit.guss)"""
    return bool(j.get('extern') and isinstance(j.get('guss'), dict) and HAND.fullmatch(str(j.get('datei') or '')))


def _jobs(m):
    """the files of a folder in the order they run"""
    return [str(j['datei']) for j in m.get('jobs') or [] if JOB.fullmatch(str(j.get('datei') or '')) or _guss(j)]


def _ort(mid, datei):
    return ABLAGE.zwischen('zeitachsen', hashlib.sha256(('%s|%s' % (mid, datei)).encode()).hexdigest()[:20])


def _zeichen(m):
    """{file: mark of everything its picture hangs on}: the file, those before it, how the board lies, and whether it is the last one (then the free piece is shown). A file that is not there yet has none"""
    o, h, aus, da = F.V.NAS / 'CNC' / str(m['id']), hashlib.sha256(), {}, _jobs(m)
    ort = Path(m['ordner']) if m.get('ordner') else o / 'makera'          # (an earlier version lies in its project's folder: werkstatt_fassungen)
    h.update(str(m.get('erstellt')).encode())
    try:
        h.update((o / 'bilder' / 'werkstuecke.json').read_bytes())
    except OSError:
        pass
    for d in da:
        try:
            s = (ort / d if m.get('ordner') or JOB.fullmatch(d) else o / 'extern' / d).stat()
        except OSError:
            break          # (a job still to be computed: what comes after it cannot be known either)
        h.update(('%s|%d|%d' % (d, s.st_size, s.st_mtime_ns)).encode())
        aus[d] = hashlib.sha256(h.digest() + (b'letzter' if d == da[-1] else b'')).hexdigest()[:16]
    return aus


def _liegt(mid, datei):
    try:
        return json.loads((_ort(mid, datei) / 'zeit.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def _gilt(e):
    """is what lies there reckoned as it would be today?"""
    return e.get('code') == _code() or e.get('code') in OHNE_GUSS or e.get('code') in OHNE_LASER and not any(str(b.get('name') or '').startswith('Laser') for b in e.get('bits') or [])


def fehlt(m):
    """the jobs of a folder whose picture is not there, or not of today"""
    return [d for d, z in _zeichen(m).items() if (lambda e: not e or e.get('v') != z or not _gilt(e))(_liegt(m['id'], d))]


def _mappe(mid, datei):
    m = FA.mappe(mid) if '@' in str(mid) else next((m for m in _mappen() if m['id'] == mid), None)
    if not m or datei not in _jobs(m):
        raise LookupError('Diesen Job gibt es nicht.')
    return m


def hat(mid, datei):
    """will there be one? (for the job's page: it makes room for it)"""
    return bool(F.V.VIBEMILL and mid and not str(mid).startswith('hand/') and (JOB.fullmatch(str(datei or '')) or HAND.fullmatch(str(datei or '')) and '_EXTERN_' in str(datei).upper()))


TON = dict(giessen='#5b6670', versiegeln='#8a5a2c', messen='#33383d')          # (a hand's step in the strip, when it has no colour of its own)


def _hand(j, wo, name, z):
    """what is done by hand, as a piece of the whole: a pour is moved through in 3D like a job, anything else has a picture of its own (vibe-tisch.js)"""
    farben = [f for f in (j.get('guss') or {}).get('farben') or [] if f]
    art = j.get('art') or ('messen' if j.get('messen') else 'sonst')
    out = dict(mappe=wo, datei=j['datei'], name=name, min=max(1, round(j.get('dauer_min') or 5)), farbe=farben[0] if farben else TON.get(art, '#9aa3ab'), z=z)
    return out if _guss(j) else dict(out, hand=dict(art=art, titel=name, ident='' if '@' in str(wo) else 'f|%s|%s' % (wo, j['datei'])))


def _danach(projekt, l):
    """the manual steps that belong to no job: what comes before the first job, and what comes after (werkstatt_weg.py)"""
    import werkstatt_hand as H
    import werkstatt_weg as WG
    vor, nach = [], []
    try:
        w = WG.stand(projekt)['schritte']
    except (LookupError, KeyError, ValueError, OSError, RuntimeError) as e:
        print('ganz %s: %s: %s' % (projekt, type(e).__name__, str(e)[:160]), flush=True)
        return l
    maschinen = {s['id'] for s in w if s['spur'] == 'fraese'}
    braucht = {n for s in w if s['id'] in maschinen for n in s['nach']}
    for s in w:
        if s['id'].startswith('p|'):
            try:
                q = H.stand(s['id'])
            except (LookupError, OSError, ValueError):
                continue
            (vor if s['id'] in braucht else nach).append(dict(mappe='', datei=s['id'], name=s['name'], min=max(3, s['min']), farbe=TON.get(s['art'], '#9aa3ab'), z='fertig' if s['z'] in ('fertig', 'haertet') else 'offen',
                                                              hand=dict({k: q.get(k) for k in ('art', 'titel', 'montage', 'platine', 'schritte')}, ident=s['id'])))
    return [*vor, *l, *nach]


def ganz(mid, projekt=''):
    """every job of a piece in its order, to move through as one, like the overview a plan gives, also for running milling jobs -> {titel, jobs: [{mappe, datei, name, min, farbe, z, da}], live: {mappe, datei, t, geht, dauer} or None}"""
    import werkstatt_fraesjob as FJ
    if '@' in str(mid):          # (a plan that is not at the mill yet)
        m, l = FA.mappe(mid), []
        je = {b['t']: F.FR.fraeser(b['t'], b.get('name'), b.get('dose')) for b in m.get('bits') or []}
        for j in m['jobs']:
            if j.get('extern'):
                l.append(_hand(j, mid, str(j.get('titel') or ''), 'offen'))
                continue
            t = re.search(r'(?m)^\s*T(\d+)\s*M0?6\b', (Path(m['ordner']) / j['datei']).read_text(encoding='ascii', errors='replace'))
            l.append(dict(mappe=mid, datei=j['datei'], name=F.jobname(j['datei'], '', m['projekt']), min=max(1, round(j.get('min') or 1)), farbe=(je.get(int(t[1])) or {}).get('farbe') or '#6b4226' if t else '#6b4226', z='offen'))
        return dict(titel=m.get('titel') or '', jobs=_danach(projekt, l) if projekt else l, live=None)
    m, l, roh = FJ.mappe(mid), [], {}
    for j in m.get('jobs') or []:
        wo = j.get('mappe') or m['id']
        if j.get('hand') and not j.get('aus'):
            if wo not in roh:
                roh[wo] = {x.get('datei'): x for x in FJ._voll(wo).get('dateien') or []}
            l.append(_hand(dict(roh[wo].get(j['datei']) or {}, datei=j['datei'], extern=True), wo, j['name'], j['z']))
            continue
        if j.get('aus') or j.get('hand') or not hat(wo, j.get('datei')):          # (what is left out, or done at the bench, takes nothing off the piece here)
            continue
        l.append(dict(mappe=wo, datei=j['datei'], name=j['voll'], min=max(1, j.get('min') or 1), farbe=(j.get('wz') or {}).get('farbe') or '#6b4226', z=j['z']))
    return dict(titel=m.get('titel') or '', jobs=_danach(projekt, l) if projekt else l, live=live())


def live():
    """where the mill is right now"""
    import werkstatt_fraesjob as FJ
    j = (FJ.lauf() or {}).get('job') or {}
    return dict(j['jetzt'], mappe=j['mappe'], datei=j['datei']) if j.get('jetzt') else None


def _bit(b):
    """a section's bit, the way it is named everywhere (cam_zeit wrote 'T2 Kugelfräser …', or 'Laser')"""
    n = str(b.get('name') or '')
    t = re.match(r'T(\d+)\b', n)
    return F.FR.fraeser(8888) if n.startswith('Laser') else F.FR.fraeser(t[1] if t else None, n, b.get('dose'))


def stand(mid, datei):
    m = _mappe(mid, datei)
    z, e = _zeichen(m).get(datei), _liegt(mid, datei)
    if not z:
        return dict(z='fehler', fehler='Diese Datei ist noch nicht da.')
    if e and e.get('v') == z:
        alt = not _gilt(e)
        if alt:
            _nach_vorn(mid)
        if not e.get('fehler'):
            return dict(z='fertig', v='%s-%s' % (z, e.get('code')), art=e.get('art'), bytes=e.get('bytes'), neuer=alt,
                        bits=[_bit(b) for b in e.get('bits') or []])          # (as the user names them: names and colors may have changed since)
        if not alt:
            return dict(z='fehler', fehler=e['fehler'], fest=True)
    with _lock:
        j = dict(_jetzt) if _jetzt.get('mid') == mid and datei in _jetzt.get('dateien', ()) else None
        f = _fehler.get(mid)
    if j:
        return dict(z='laeuft', schritt=j.get('schritt') or '', wo=j.get('wo') or '', anteil=round(j.get('anteil') or 0, 2), seit=round(time.time() - j['t']))
    if f and time.time() - f[0] < 600:
        return dict(z='fehler', fehler=f[2])
    _nach_vorn(mid)
    return dict(z='wartet', nach=_jetzt.get('titel') or '')


def _nach_vorn(mid):
    with _lock:
        if _vorn[:1] != [mid]:
            if mid in _vorn:
                _vorn.remove(mid)
            _vorn.insert(0, mid)
            del _vorn[8:]
            _lock.notify()


def daten(mid, datei):
    _mappe(mid, datei)
    try:
        return (_ort(mid, datei) / 'zeit.vz1').read_bytes()
    except OSError:
        raise LookupError('Das wird gerade erst gerechnet.') from None


# ---------------------------------------------------------------- making them
def _rang(m):
    """every job there is, computed in the background before it is asked for: the open ones first, then what lies in the archive, the newest first"""
    return bool(m.get('archiviert') or m.get('ort') == 'archiv'), -(F._datum(m.get('erstellt')) or 0)


def _naechste():
    """-> (folder, its missing jobs, whether the user is waiting) or None. First what the user looks at, then what the mill works on, then the rest, the newest first"""
    alle = {m['id']: m for m in _mappen()}
    with _lock:
        alte = [x for x in _vorn if '@' in x]
    for x in alte:          # (an earlier version is only computed when the user looks at it)
        try:
            alle[x] = FA.mappe(x)
        except LookupError:
            pass
    with _lock:
        vorn = [x for x in _vorn if x in alle]
    lauf = ((F._leise('/api/status', 20) or {}).get('lauf') or {}).get('mappe')
    if RF.pause('3d'):          # (the same mistake three times in a row: it would be the same for all the others)
        vorn, lauf, alle = [], None, {}
    rest = sorted(alle.values(), key=_rang)
    for mid in [*vorn, *([lauf] if lauf in alle else []), *(m['id'] for m in rest if '@' not in m['id'])]:
        f = _fehler.get(mid)
        if f and time.time() - f[0] < (600 if mid in vorn else 3600 * min(24, 2 ** f[1])):
            continue
        try:
            d = fehlt(alle[mid])
        except OSError:
            continue
        if d:
            return alle[mid], d, mid in vorn
        with _lock:
            if mid in _vorn:
                _vorn.remove(mid)
    return None


def kommt():
    """what is still to be worked out in 3D, in the order of _naechste: [(folder, its jobs)], without the ones that are on just now (werkstatt_warteschlange)"""
    if RF.pause('3d'):
        return []
    alle = {m['id']: m for m in _mappen()}
    with _lock:
        vorn, jetzt = [x for x in _vorn if x in alle], (_jetzt.get('mid'), set(_jetzt.get('dateien') or ()))
    lauf = ((F._leise('/api/status', 20) or {}).get('lauf') or {}).get('mappe')
    rest = sorted((m for m in alle.values() if '@' not in m['id']), key=_rang)
    out = []
    for mid in dict.fromkeys([*vorn, *([lauf] if lauf in alle else []), *(m['id'] for m in rest)]):
        f = _fehler.get(mid)
        if f and time.time() - f[0] < 3600 * min(24, 2 ** f[1]):
            continue
        try:
            l = [d for d in fehlt(alle[mid]) if not (mid == jetzt[0] and d in jetzt[1])]
        except OSError:
            continue
        if l:
            out.append((mid, l))
    return out


def packe(work, *mehr):
    """what a job on the compute server needs that reads paths: our programs and our own copy of the computing code (v10/vm). The 3D, the photos' shapes and the board's rest all start from exactly this folder, and so
    does the trial before every deployment (vibe/deploy/rechenprobe.py): once one list was missing in it, and thirty-five pictures broke off one after the other"""
    for n in (*LAEUFER, *mehr):
        shutil.copyfile(C.HIER / n, work / n)
    ABLAGE.rechencode(work / 'vm')


KLEIN = 70_000_000          # (bytes) an order as large as this stays with the server, which has its files at hand
STARTE = "import os,runpy,sys;os.environ['VIBEMILL_NAS']=os.path.abspath('nas');sys.path.insert(0,'.');sys.argv[0]='%s';runpy.run_path('%s',run_name='__main__')"


def reise(work, mid, programm, bleib=False, ram='2'):
    """-> (what the compute server is to be told, how the program is started). A job takes its files with it, and any computer may compute it: a borrowed one has no path to the NAS, so every shape used to be worked out by the server alone while the laptop sat idle. Only what the computation reads goes along: the programs of the mill, their sheets, and the folder they were made in.
    bleib: the user waits for it. The server is three times as fast at this as the laptop (measured: 23 s against 83, the same result to the last byte)"""
    hier = ['--nas', 'CNC', '--nas', 'Projects', '--dateien', '.', '--ram', '6'], ['python3', programm]
    if bleib:
        return hier
    o, liste = ABLAGE.NAS / 'CNC' / mid, []
    try:
        liste = [f for f in (*o.glob('*.json'), *(o / 'bilder').glob('*.json'), *(o / 'makera').iterdir()) if f.is_file()]
        q = nasweg.rest(json.loads((o / 'auftrag.json').read_text(encoding='utf-8')).get('quelle'))
        if q:
            liste += [f for f in (ABLAGE.NAS / q / n for n in ('einrichten.json', 'EINRICHTEN.md', 'mappe.json')) if f.is_file()]
        if sum(f.stat().st_size for f in liste) > KLEIN:
            liste = []
        for f in liste:
            z = work / 'nas' / f.relative_to(ABLAGE.NAS)
            z.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(f, z)
    except (OSError, ValueError) as e:
        print('reise %s: %s: %s' % (mid, type(e).__name__, str(e)[:160]), flush=True)
        shutil.rmtree(work / 'nas', ignore_errors=True)
        liste = []
    if not liste:
        return hier
    return ['--wandern', '--dateien', '.', '--ram', ram], ['python3', '-c', STARTE % (programm, programm)]


def vorab(mid):
    """a plan the user may look at next: worked out before it is opened"""
    try:
        if fehlt(FA.mappe(mid)):
            _nach_vorn(mid)
    except (LookupError, OSError, ValueError, KeyError) as e:
        print('zeit vorab %s: %s' % (mid, str(e)[:160]), flush=True)


def nochmal(mid):
    _fehler.pop(mid, None)
    _nach_vorn(mid)


def _machen(m, dateien, eilig):
    mid, marken, code, work = m['id'], _zeichen(m), _code(), ABLAGE.arbeit('fraesplan')
    j = dict(mid=mid, dateien=dateien, titel=str(m.get('titel') or m.get('projekt') or ''), t=time.time(), z='laeuft', schritt='Packt ein', anteil=0, wo='')
    with _lock:
        _jetzt.clear()
        _jetzt.update(j)
    try:
        packe(work)
        etikett = [x for q, v in (('ruf', '3d|%s' % mid), ('projekt', str(m.get('projekt') or m.get('titel') or 'Werkstatt')[:60]), ('titel', str(m.get('titel') or '')[:70] or 'Fräsjob'), ('job', '%d Jobs' % len(dateien) if len(dateien) > 3 else ', '.join('%s %s' % (re.match(r'\d*[a-z]?', d)[0], F.jobname(d)) for d in dateien)[:90] if len(dateien) > 1 else dateien[0][:60]), ('quelle', 'vibefab'), ('zweck', 'Fräsjobs in 3D')) for x in ('--etikett', '%s=%s' % (q, v))]
        wer = mid
        if m.get('ordner'):
            wer = FA.packen(mid, work / 'nas')
            wie, start = ['--nas', 'CNC', '--nas', 'Projects', '--dateien', '.', '--ram', '6'], ['python3', '-c', STARTE % ('cam_zeit.py', 'cam_zeit.py')]
        else:
            wie, start = reise(work, mid, 'cam_zeit.py', eilig)
        c, a = C._rk(['lauf', '--nicht-warten', '--json', '--umgebung', 'cam-py312', *wie, '--rang', '1' if eilig else '4', '--kerne', '1', '--zeit', '90', '--ergebnis', 'aus', *etikett,
                      '--', *start, wer, 'aus', *dateien], cwd=work, zeit=300)
        jid = a.get('id')
        if c or not jid:
            raise RuntimeError('Der Rechenserver antwortet gerade nicht.')
        ruhig = 0
        while a.get('zustand') not in C.ENDE:
            if time.time() - j['t'] > 6 * 3600:          # (waiting its turn counts too)
                C._rk(['abbrechen', jid], zeit=60)
                raise RuntimeError(C.ENDE['zeitlimit'])
            time.sleep(2 if time.time() - j['t'] < 120 else 6)
            q = C._rk(['zustand', jid, '--json'], zeit=60)[1]
            ruhig = 0 if q else ruhig + 1
            if ruhig > 60:
                raise RuntimeError('Der Rechenserver antwortet gerade nicht.')
            a = q or a
            C._wie_weit(j, a)
            _jetzt.update({k: j[k] for k in ('schritt', 'anteil', 'wo')})
        if C.ENDE[a['zustand']]:
            raise RuntimeError(C.ENDE[a['zustand']])
        c, _ = C._rk(['holen', jid, '--nach', str(work), '--json'], zeit=600)
        try:
            e = json.loads((work / 'aus' / 'ergebnis.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            print('zeit %s: rk %s %s' % (mid, a.get('zustand'), str(a.get('stderr') or '')[-900:]), flush=True)
            RF.gemeldet('3d', a.get('stderr') or '?')
            raise RuntimeError('Beim Rechnen ging etwas schief.') from None
        for n, d in enumerate(dateien):
            _ablegen(mid, d, dict(e.get(d) or dict(fehler='Für diesen Job gibt es noch kein bewegliches Bild.'), v=marken.get(d), code=code), work / 'aus' / ('%d.vz1' % n))
        _fehler.pop(mid, None)
        RF.gemeldet('3d')
        print('zeit: %s, %d Jobs in %d s%s' % (mid, len(dateien), time.time() - j['t'], ''.join(' · %s: %s' % (d, x.get('warum') or x['fehler']) for d, x in e.items() if x.get('fehler'))[:600]), flush=True)
    except Exception as x:
        print('zeit %s: %s: %s' % (mid, type(x).__name__, str(x)[:400]), flush=True)
        _fehler[mid] = (time.time(), (_fehler.get(mid) or (0, 0))[1] + 1, str(x)[:200] if isinstance(x, RuntimeError) else 'Beim Rechnen ging etwas schief.')
    finally:
        with _lock:
            _jetzt.clear()
        shutil.rmtree(work, ignore_errors=True)


def _ablegen(mid, datei, e, f):
    o = _ort(mid, datei)
    neu = o.with_name(o.name + '.neu')
    shutil.rmtree(neu, ignore_errors=True)
    neu.mkdir(parents=True)
    if not e.get('fehler'):
        shutil.copyfile(f, neu / 'zeit.vz1')
        e['bytes'] = f.stat().st_size
    (neu / 'zeit.json').write_text(json.dumps(dict(e, mappe=mid, datei=datei, t=round(time.time())), ensure_ascii=False), encoding='utf-8')
    shutil.rmtree(o, ignore_errors=True)
    neu.rename(o)


def _wachen():
    time.sleep(40)          # (after a start other things come first)
    while True:
        a = None
        try:
            a = _naechste()
            if a:
                with werkstatt_vorrang.nutzer(2 if a[2] else 0):          # (what the user has open is theirs, the rest is the background's)
                    _machen(*a)
        except Exception as x:
            print('zeit waechter: %s: %s' % (type(x).__name__, str(x)[:300]), flush=True)
        with _lock:
            if not a or _fehler.get(a[0]['id']):
                _lock.wait(60)


def waechter():
    """started once with the server; without vibemill or its code there is nothing to reckon"""
    if not (ABLAGE.bildcode() / 'vibemill' / 'app' / 'bilder.py').is_file():
        print('zeit: der Code zum Rechnen fehlt unter %s, keine Zeitachsen' % ABLAGE.bildcode(), flush=True)
        return
    F.V.sobald_da(lambda: threading.Thread(target=_wachen, name='zeitachsen', daemon=True).start())

""""Mill around" from the server side (werkstatt_rund): in wrap-around mode the mill does not probe the stock. So there is no order until the user has measured it, and a thicker stock gets recomputed files (20 instead of 17 mm aluminum once meant rapid moves into the metal). Own data folder, computed here instead of on the compute server; nothing goes to the mill. Takes about three minutes: pytest.sh test_rund_server.py"""
import contextlib
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

T = Path(tempfile.mkdtemp(prefix='rund-server-'))
W, NAS, CADPY, PID = T / 'werk', T / 'nas', '/opt/boardcad/bin/python', 'a' * 20
(W / 'werkstatt').mkdir(parents=True)
(W / 'projects').mkdir()
(NAS / 'Projects').mkdir(parents=True)
os.environ.update(BOARD_WORK_DATA=str(W), VIBE_NAS=str(NAS), VIBEMILL_URL='', VIBEMILL_CODE=os.environ.get('VIBEMILL_CODE') or '/vibemill')
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_cam as C          # noqa: E402
import werkstatt_rund as R          # noqa: E402

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:900] for m in mehr]), flush=True)


def wirft(name, fn, teil):
    try:
        fn()
    except (ValueError, LookupError) as e:
        return ist('%s: %s' % (name, e), teil in str(e), e)
    ist(name, False, 'kein Fehler')


with contextlib.closing(sqlite3.connect(W / 'projects/index.sqlite')) as q:
    q.execute('CREATE TABLE project (id TEXT, name TEXT, archived TEXT, created TEXT)')
    q.execute('INSERT INTO project VALUES (?, ?, NULL, 1)', (PID, 'Welle Probe'))
    q.commit()


@contextlib.contextmanager
def db():
    with contextlib.closing(sqlite3.connect(W / 'projects/index.sqlite')) as d:
        d.row_factory = sqlite3.Row
        yield d


subprocess.run([CADPY, '-c', 'import cadquery as cq\nw = cq.Workplane("YZ").circle(6).extrude(22).union(cq.Workplane("YZ", origin=(22, 0, 0)).circle(4).extrude(10))\ncq.exporters.export(w, r"%s", tolerance=.02, angularTolerance=.1)' % (T / 'teil.stl')], check=True)
C.P.database = db
C._teil = lambda d, pid, key: dict(id=key, name='Welle', rev=1, material='Aluminium', form='f' * 16, um={})
C.V.part_stl = lambda d, pid, key: (1, key, (T / 'teil.stl').read_bytes(), [1, 1, 1])
C.V.project_name = lambda d, pid: 'Welle Probe'
R.aus_bestand = lambda *a: None          # (hier gibt es keinen Bestand)
abgegeben = []


def knecht(work, args, name, j, zeit=0, ram=0):
    r = subprocess.run([CADPY, '-B', *args[1:]], cwd=work, env={'PATH': '/usr/bin:/bin', 'HOME': str(T), 'MPLCONFIGDIR': str(T), 'VIBEMILL_CODE': os.environ['VIBEMILL_CODE']}, capture_output=True, text=True, timeout=600)
    if r.returncode:
        print(r.stderr[-900:])
    return Path(work) / 'aus'


C.auf_dem_knecht = knecht
C.ablegen = lambda ort, basis, name, titel: abgegeben.append((ort, name)) or Path(ort)
C._nimm = lambda ziel, name: '_bereit/welle'
R.ABLAGE.nas_da = lambda: True


def warte(art):
    R.rechnen(None, PID, 'welle', art)
    for _ in range(600):
        j = R._job(PID, 'welle')['rechnet']
        if j['z'] != 'laeuft':
            break
        time.sleep(.5)
    return R.stand(None, PID, 'welle')


with db() as d:
    s = warte('schau')
    e = s['ergebnis']
    ist('schlägt eine Stange vor, die es zu kaufen gibt', e and e['kantel']['b'] == 15 and e['kantel']['rund'] and e['kantel']['geraten'], s)
    ist('und weiß, dass er sie noch nicht gemessen hat', e['passt'] is None and s['gemessen'] is None, e.get('passt'))
    s = warte('voll')
    e, h = s['ergebnis'], s['ergebnis']['h']
    ist('gerechnet und geprüft', e['ok'] and e['geprueft'], e['funde'])
    wirft('ohne Messung kein Auftrag', lambda: R.abgeben(d, PID, 'welle'), 'Miss erst Deine Stange')
    R.aendern(d, PID, 'welle', [dict(was='b', zahl='14,8')])
    s = R.stand(None, PID, 'welle')
    ist('14,8 gemessen: passt in den Plan für 15, nichts wird neu gerechnet', s['ergebnis'] and s['ergebnis']['h'] == h and s['ergebnis']['passt'] is True and s['n'] == 1, s)
    R.aendern(d, PID, 'welle', [dict(was='b', zahl='20')])
    s = R.stand(None, PID, 'welle')
    ist('20 gemessen: Der alte Plan gilt nicht mehr', s['ergebnis'] is None and s['n'] == 2 and s['plan']['kantel'] == dict(form='rund', b=20.0), s)
    wirft('und so lange gibt es keinen Auftrag', lambda: R.abgeben(d, PID, 'welle'), 'erst prüfen')
    s = warte('voll')
    e = s['ergebnis']
    ist('neu gerechnet für 20', e['ok'] and e['geprueft'] and e['kantel']['b'] == 20 and e['passt'], e['kantel'], e['funde'])
    R.abgeben(d, PID, 'welle')
    for _ in range(40):
        if (R._job(PID, 'welle')['gibt'] or {}).get('z') != 'laeuft':
            break
        time.sleep(.25)
    ist('jetzt wird es ein Auftrag', len(abgegeben) == 1 and R.stand(None, PID, 'welle')['ergebnis']['mappe'] == '_bereit/welle', R._job(PID, 'welle'))
    R.zurueck(PID, 'welle', 1)
    s = R.stand(None, PID, 'welle')
    ist('Rückgängig zum Plan für 15: Die gemessene 20er passt dort nicht', s['ergebnis']['passt'] is False, s['ergebnis'])
    wirft('also kein Auftrag', lambda: R.abgeben(d, PID, 'welle'), 'Miss erst')
    wirft('zwei verschiedene Maße gibt es nicht mehr', lambda: R.aendern(d, PID, 'welle', [dict(was='h', zahl=20)]), 'gibt es hier nicht')
    R.aendern(d, PID, 'welle', [dict(was='form', text='eckig')])
    s = R.stand(None, PID, 'welle')
    ist('andere Form: neu messen', s['gemessen'] is None and s['plan']['kantel'] == dict(form='eckig'), s)
    R.aendern(d, PID, 'welle', [dict(was='b', zahl='8')])
    s = warte('schau')
    ist('zu dünn: Es sagt, was nötig ist', s['job']['rechnet']['z'] == 'fehler' and 'zu dünn' in s['job']['rechnet']['fehler'], s['job'])
    R.zurueck(PID, 'welle', 1)
    s = R.stand(None, PID, 'welle')
    ist('Rückgängig: Die rote Zeile des anderen Plans ist weg', s['job']['rechnet'] is None and s['ergebnis'], s['job'])
import werkstatt_wege as W2          # noqa: E402
g = dict(weg='fraesen', ids=['welle'], key='w', name='Welle', cam=dict(rechnet=None, geprueft=True, ok=False, nein=C.nein(dict(ok=False, funde=[dict(stufe='hinweis', text='egal'), dict(stufe='stopp', text='Der bricht ab.')]))))
W2.stufen(PID, [g])
ist('geprüft und abgelehnt heißt nicht „Angesehen“, sondern sagt warum', g['stand'].get('nein') == 'Der bricht ab.' and not g['stand'].get('knopf'), g['stand'])
ist('ein guter Plan hat kein Nein', C.nein(dict(ok=True, funde=[dict(stufe='stopp', text='x')])) == '')
teil = lambda p: dict(name='Welle', manufacturing=dict(process=p, material='Aluminium'))
texte = lambda p, m: [x['text'] for x in W2.pruefe('fraesen', teil(p), m)]
ist('Ø 14 rundum: keine Warnung vor 11 mm', not texte('CNC milling, 4th axis', [53, 14, 14]), texte('CNC milling, 4th axis', [53, 14, 14]))
ist('Ø 45 rundum in Metall geht', not texte('CNC milling, 4th axis', [72, 45, 45]), texte('CNC milling, 4th axis', [72, 45, 45]))
ist('Ø 52 rundum: sagt es', any('47 mm' in t for t in texte('CNC milling, 4th axis', [53, 52, 52])))
ist('von oben gilt die alte Grenze', any('11 mm' in t for t in texte('CNC milling', [53, 14, 14])))
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)

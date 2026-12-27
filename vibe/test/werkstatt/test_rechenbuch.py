"""Everything that computes is listed under "Compute": CAD models, adjusting after measuring, Claude, time-lapses. With simulated programs and a simulated vibemill. pytest.sh test_rechenbuch.py"""
import json
import os
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import cad_history as CAD
import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F
import werkstatt_page as S
import werkstatt_rechenbuch as RB
import werkstatt_vibemill as V


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


A, B = 'a' * 20, '0123456789abcdef0123'
RB._titel.update({A: (time.time() + 1e6, 'Teedosenn-Deckel'), B: (time.time() + 1e6, 'Lampe')})
shutil.rmtree(RB._ordner(), ignore_errors=True)          # (what ran on the real server when the copy was made)
RB._buch().unlink(missing_ok=True)
t0 = time.time()

# ---- wer etwas rechnet, sagt es
RB.fuer(A)
with RB.mit('CAD-Modell', '3 Teile'):
    e = RB.laeuft()
    ist('solange es rechnet, steht es da', [(x['zweck'], x['titel'], x['was'], x['wo']) for x in e], [('CAD-Modell', 'Teedosenn-Deckel', '3 Teile', 'server')])
    time.sleep(.5)
ist('danach nicht mehr', RB.laeuft(), [])
ist('aber in der Liste, mit Dauer', [(x['zweck'], x['z'], x['ende'] - x['start'] >= .4) for x in RB.liste(t0)], [('CAD-Modell', 'fertig', True)])
with RB.mit('Blick'):
    pass
ist('was keine Zeit braucht, füllt die Liste nicht', len(RB.liste(t0)), 1)
try:
    with RB.mit('Zeichnung'):
        time.sleep(.5)
        raise ValueError('kaputt')
except ValueError:
    pass
ist('ging es schief, steht auch das da', RB.liste(t0)[0]['z'], 'fehlgeschlagen')
wer = []
halt = []
t = threading.Thread(target=lambda: (RB.fuer(B), halt.append(RB.mit('x')), halt[0].__enter__(), wer.append([x['titel'] for x in RB.laeuft()])))
t.start(), t.join()
ist('jede Anfrage gehört zu ihrem Projekt', wer, [['Lampe']])
halt[0].__exit__(None, None, None)
halt.append(RB._an(dict(zweck='x', was='', titel='Lampe', projekt=B, wo='server', gpu=False, start=time.time())))
RB.PROC = Path(tempfile.mkdtemp(prefix='proc_'))
ist('ein abgerissenes Programm bleibt nicht ewig stehen', (RB.laeuft(), RB.liste(t0)[0]['z']), ([], 'fehlgeschlagen'))          # (not even half a second old: just gone)
alt = RB._an(dict(zweck='Zeichnung', was='', titel='Lampe', projekt=B, wo='server', gpu=False, start=time.time() - 9))
ist('und eins, das länger lief, heißt abgebrochen', (RB.laeuft(), RB.liste(t0)[0]['z']), ([], 'abgebrochen'))


# ---- what nobody reports gets noticed
def prog(n, args, eltern=1, cwd=None, start='77'):
    d = RB.PROC / str(n)
    d.mkdir()
    (d / 'cmdline').write_bytes(b'\0'.join(x.encode() for x in args) + b'\0')
    (d / 'stat').write_text('%d (py (x) y) S %d 1 1 0 -1 0 0 0 0 0 1 1 0 0 20 0 1 0 %s 0 0' % (n, eltern, start))
    if cwd:
        os.symlink(cwd, d / 'cwd')


PY, W = '/opt/boardcad/bin/python', '/app/v10/work/'
daten = str(ABLAGE.werkstatt('x').parents[1])
prog(os.getpid(), ['python3', W + 'serve.py'])
prog(10, [PY, W + 'project_motion.py', A, 'recheck'], os.getpid())
prog(11, [PY, W + 'project_motion.py', A, 'kind'], 10)
prog(12, [PY, '/tmp/ui/v10/work/project_motion.py', A], os.getpid())
prog(13, ['/opt/x/_bundled/claude', '-p', '--model', 'x'], os.getpid(), daten + '/projects/vibefab/' + B)
prog(14, ['/opt/x/_bundled/claude', '-p'], os.getpid(), '/tmp/ui/daten/projects/vibefab/' + B)
prog(15, ['/usr/bin/nice', '-n', '10', PY, W + 'board_draft.py', '3'], os.getpid())
RB._blick()
ist('sieht unsere Programme und Claude, ohne Tests und ohne doppelt', sorted((x['zweck'], x['titel'], x['wo']) for x in RB.laeuft()), [('Bewegung prüfen', 'Teedosenn-Deckel', 'server'), ('Denkt nach', 'Lampe', 'claude')])
time.sleep(.6)
for n in (10, 11, 13):
    shutil.rmtree(RB.PROC / str(n))
RB._blick()
ist('ist eins fertig, wandert es in die Liste', (RB.laeuft(), sorted(x['zweck'] for x in RB.liste(t0)[:2])), ([], ['Bewegung prüfen', 'Denkt nach']))
RB._an(dict(zweck='Zeichnung', was='', titel='Lampe', projekt=B, wo='server', gpu=False, start=time.time() - 9))
ist('was dieser Prozess rechnet, steht da', [x['zweck'] for x in RB.laeuft()], ['Zeichnung'])
shutil.rmtree(RB.PROC / str(os.getpid()))
prog(os.getpid(), ['python3', W + 'serve.py'], start='78')
ist('dieselbe Nummer nach einem Neustart ist ein anderer Prozess', RB.laeuft(), [])

# ---- vibemill nach dem Messen
V.VIBEMILL = 'http://127.0.0.1:9'
lage, belegt = dict(laeuft=True, mappe='_bereit/Flamingo_Sockel', datei='01_B_unterseite.nc', schritt='brett', beginn=5.0), dict(art='brettcheck')
V._call = lambda art, weg, *a, **k: dict(lage)
F._leise = lambda weg, alter=0, sonst=None, *a: dict(verbindung=dict(belegt=belegt)) if weg == '/api/status' else [dict(id='_bereit/Flamingo_Sockel', titel='Flamingo – Sockel')] if weg == '/api/mappen' else sonst
RB._vibemill()
ist('solange sie misst, rechnet nichts', RB.laeuft(), [])
lage['schritt'] = 'rechnen'
RB._vibemill()
ist('danach passt vibemill die Datei an', [(x['zweck'], x['titel']) for x in RB.laeuft()], [('An das Brett anpassen', 'Flamingo – Sockel')])
time.sleep(.5)
lage['schritt'] = 'hochladen'
RB._vibemill()
ist('und kopiert sie', ([x['zweck'] for x in RB.laeuft()], RB.liste(t0)[0]['zweck']), (['Auf die Fräse kopieren'], 'An das Brett anpassen'))
lage.update(laeuft=False, schritt='gestartet')
time.sleep(.5)
RB._vibemill()
ist('dann ist Ruhe', (RB.laeuft(), RB.liste(t0)[0]['zweck']), ([], 'Auf die Fräse kopieren'))
n = len(RB.liste(t0))
lage.update(laeuft=True, schritt='hochladen', beginn=6.0)
RB._vibemill()
ist('ging das Anpassen zu schnell für einen Blick, steht es trotzdem da', (len(RB.liste(t0)) - n, RB.liste(t0)[0]['zweck']), (1, 'An das Brett anpassen'))
lage.update(laeuft=False)
RB._vibemill()

# ---- the page
RB.fuer(A)
antwort = {'/gesund': dict(status='ok', pc_erlaubt=True, probleme=[]), '/kontingent': dict(kontingent=dict(kerne=8, ram_gb=24), benutzt=dict(jobs=0)), '/jobs': dict(jobs=[dict(id='j1', zustand='fertig', rechner='pc', gpu=True, gestartet=time.time() - 60, beendet=time.time() - 20, laufzeit_s=40,
           etiketten=dict(quelle='vibefab', zweck='Schaubild: Foto', projekt='Vogelhaus'))]), '/verlauf?n=600': dict(verlauf=[]), '/rechner': dict(rechner=[dict(name='server', erreichbar=True, bereit=True, kerne=dict(belegt=0, gesamt=8), ram_gb=dict(belegt=0, gesamt=24), jobs=[])])}
S._rk, S._dienst = lambda w, *a, **k: antwort[w], lambda: True
with RB.mit('CAD-Modell', 'Deckel'), RB.mit('Denkt nach', wo='claude'):
    k = S._knecht()
r = {x['id']: x for x in k['rechner']}
ist('der Server zeigt das Modell, Claude steht für sich', ([(j['titel'], j['zweck'], j['was']) for j in r['server']['jobs']], [j['zweck'] for j in r['claude']['jobs']]), ([('Teedosenn-Deckel', 'CAD-Modell', 'Deckel')], ['Denkt nach']))
z = [(j['zweck'], j['z']) for j in k['jobs']]
ist('in den Aufgaben: erst was läuft, dann alles andere, das Blender-Bild heißt auch so', (set(z[:2]), ('Blender-Bild', 'fertig') in z, ('An das Brett anpassen', 'fertig') in z), ({('CAD-Modell', 'laeuft'), ('Denkt nach', 'laeuft')}, True, True))
ist('das Band der letzten 24 Stunden kennt sie', {'CAD-Modell', 'An das Brett anpassen'} <= {b['z'] for b in k['band']})

# ---- and for real: build a model
RB.PROC = Path('/proc')
n = len(RB.liste(t0))
teil = dict(name='Klotz', features=[dict(id='k', kind='box', size=[10, 10, 10])])
try:
    CAD.kernel(dict(klotz=teil))
except (ValueError, KeyError, TypeError) as x:
    print('   (das Probeteil selbst baut nicht: %s)' % str(x)[:80])
neu = RB.liste(t0)[0]
ist('jedes gebaute CAD-Modell steht mit Namen da', (len(RB.liste(t0)) > n, neu['zweck'], neu['was'], neu['titel']), (True, 'CAD-Modell', 'Klotz', 'Teedosenn-Deckel'))
print('ALLES GUT')

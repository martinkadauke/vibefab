"""While the agent computes a large model, sending and saving must still work (otherwise errors like "Couldn't send" and "database is locked" occur, seen with a shelf of 120 parts). A design step first computes and then takes the database, for a moment. The compute core is slowed down here. Usage like probelauf.py, with a COPY of the data"""
import io
import os
import sys
import threading
import time
from contextlib import redirect_stdout

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import cad_batch
import cad_history as cad
import project_queue as Q
import projects as P


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name)


rufe, LANG = [], 1.2


def kern(args, input=None, **k):          # (every compute run takes time, the result depends only on the part)
    import json
    job = json.loads(input)
    rufe.append(sorted(job))
    time.sleep(LANG)

    class R:
        returncode, stderr = 0, b''
        stdout = json.dumps({n: dict(v=[0, 0, 0, 1, 0, 0, 0, 1, 0, 0, 0, 1], f=[0, 2, 1, 0, 1, 3, 1, 2, 3, 0, 3, 2], volume=.1, name=c.get('name')) for n, c in job.items()}).encode()
    return R


cad.subprocess.run = kern
teil = lambda k, d=10: dict(component=k, definition=dict(name='Teil ' + k, role='made', features=[dict(id='k', type='script', args=dict(breit=d), source='result = cq.Workplane().box(p["breit"], 10, 5)')], tip=1,
                                                        manufacturing=dict(process='Fused deposition', material='PETG')))
with P.database() as db:
    pid = P.create(db)
    pid = pid['id'] if isinstance(pid, dict) else pid

ergebnis, wartet = {}, []


def schritt(name, **k):
    try:
        with P.database() as db:
            ergebnis[name] = cad_batch.commit_batch(db, pid, dict(message=name, **k), 'Probe')
    except Exception as e:
        ergebnis[name] = '%s: %s' % (type(e).__name__, e)


def sende(n):
    t = time.time()
    with P.database() as db:
        Q.enqueue(db, pid, 'Nachricht %d' % n, 'nachricht-%012d' % n)
    wartet.append(time.time() - t)


log = io.StringIO()
t0 = time.time()
f = threading.Thread(target=schritt, args=('viele Teile',), kwargs=dict(base=0, changes=[teil('a', 10), teil('b', 11), teil('c', 12), teil('d', 13)]))
f.start()
time.sleep(.5)
n = 0
while f.is_alive():          # (the user sends while a computation is running)
    n += 1
    sende(n)
    time.sleep(.3)
f.join()
if not isinstance(ergebnis['viele Teile'], dict):
    raise SystemExit('FEHLER: %s' % ergebnis['viele Teile'])
ist('vier Teile, vier Rechenläufe, nichts doppelt', (len(rufe), ergebnis['viele Teile']['components']), (4, ['a', 'b', 'c', 'd']))
ist('die ganze Zeit gerechnet, und jede Nachricht ging sofort hinaus', (time.time() - t0 > 4 * LANG, n >= 8, max(wartet) < .5), (True, True, True))
with P.database() as db:
    r1, doc = cad.rev(db, pid)
    ist('eine Fassung, mit allen Teilen und ihren Netzen', (r1, sorted(doc['parts']), db.execute('SELECT count(*) FROM cad_revision WHERE project=?', (pid,)).fetchone()[0],
                                                             all(db.execute('SELECT 1 FROM cad_asset WHERE hash=?', (p['mesh'],)).fetchone() for p in doc['parts'].values())), (ergebnis['viele Teile']['revision'], ['a', 'b', 'c', 'd'], 1, True))

# ---- someone saves in between: a different part does not interfere, the same part does
rufe.clear()
f = threading.Thread(target=schritt, args=('langsam an a',), kwargs=dict(base=r1, changes=[teil('a', 20)]))
f.start()
time.sleep(.4)
with P.database() as db:
    _, doc = cad.rev(db, pid)
    doc['parts']['b']['name'] = 'Er hat b umbenannt'
    r2 = cad.append(db, pid, r1, doc, 'Er', 'b umbenannt', ['b'])
f.join()
ist('sein Handgriff an einem anderen Teil bleibt, der Schritt setzt darauf auf', isinstance(ergebnis['langsam an a'], dict) and ergebnis['langsam an a']['rebased']['revisions'], [r2])
with P.database() as db:
    r3, doc = cad.rev(db, pid)
ist('beides ist da, gerechnet wurde einmal', (doc['parts']['b']['name'], doc['parts']['a']['features'][0]['args']['breit'], len(rufe)), ('Er hat b umbenannt', 20, 1))
f = threading.Thread(target=schritt, args=('noch einmal a',), kwargs=dict(base=r3, changes=[teil('a', 30)]))
f.start()
time.sleep(.4)
with P.database() as db:
    _, doc = cad.rev(db, pid)
    doc['parts']['a']['name'] = 'Er hat a umbenannt'
    cad.append(db, pid, r3, doc, 'Er', 'a umbenannt', ['a'])
f.join()
ist('am selben Teil: Der Schritt wird abgelehnt, seiner bleibt', str(ergebnis['noch einmal a']).startswith('Conflict: Conflict: since'), True)

# ---- a wrong step reports it without anyone waiting, and leaves nothing behind
with P.database() as db:
    vor = cad.rev(db, pid)[0]
schritt('falsch', base=vor, changes=[teil('e', 14), dict(component='f', definition=dict(features=[dict(id='x', type='gibt es nicht')], tip=1))])
with P.database() as db:
    ist('ein falscher Schritt: Grund genannt, nichts gespeichert', ('change 2 (f)' in str(ergebnis['falsch']), cad.rev(db, pid)[0]), (True, vor))
ist('nichts bleibt im Vorrat hängen', (cad.VORAB.__dict__.get('d'), cad.VORAB.__dict__.get('neu')), (None, None))

# ---- whoever holds the database too long shows up in the log
P.ZU_LANG = .3
with redirect_stdout(log):
    with P.database() as db:
        db.execute('BEGIN IMMEDIATE')
        time.sleep(.5)
ist('wer zu lange speichert, wird genannt', 'SPERRE: ' in log.getvalue() and 'test_sperre.py' in log.getvalue())
print('ALLES GUT')
os._exit(0)

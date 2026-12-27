"""What is already made of an adopted project is not planned or sliced again by anyone (werkstatt_gemacht). Invented project. pytest.sh test_gemacht.py"""
import os
import sys
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
os.environ['VIBE_NAS'] = str(Path(os.environ['BOARD_WORK_DATA']) / 'nas')
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import cad_history as cad
import projects as P
import werkstatt_gemacht as G
import werkstatt_projekt as PT
import werkstatt_selbst as S
import werkstatt_uebernehmen as U


def ist(name, ok, *mehr):
    if not ok:
        raise SystemExit('FEHLER %s %r' % (name, mehr))
    print('ok', name, flush=True)


def quader(x, y, z, o=(0, 0, 0)):
    v = [[o[0] + x * (i & 1), o[1] + y * (i >> 1 & 1), o[2] + z * (i >> 2 & 1)] for i in range(8)]
    return dict(v=v, f=[[0, 2, 1], [1, 2, 3], [4, 5, 6], [5, 7, 6], [0, 1, 4], [1, 5, 4], [2, 6, 3], [3, 6, 7], [0, 4, 2], [2, 4, 6], [1, 3, 5], [3, 7, 5]], volume=x * y * z)


def teil(key, name, stoff, q):
    return dict(id=key, name=name, policy='source model', features=[], tip=0, frame=cad.IDENTITY, mates=[], moves=[], role='made', manufacturing=dict(material=stoff, process='')), q


ALLE = dict(tier=teil('tier', 'Giraffe', 'Alu', quader(40, 20, 30)), sockel=teil('sockel', 'Sockel', 'Eiche', quader(100, 50, 20, (0, 0, -20))), schrift=teil('schrift', 'Widmung', 'Epoxid', quader(30, 10, 1, (10, 10, -18))),
            fuss=teil('fuss', 'Fuß', 'TPU', quader(8, 8, 3)), box=teil('box', 'Schachtel', 'PLA', quader(120, 70, 60)))


def stand(db, pid, keys, anders=None):
    head, doc = cad.rev(db, pid)
    parts = dict((doc or {}).get('parts') or {})
    neu = {k: ALLE[k][0] for k in keys}
    parts.update(neu)
    r = cad.append(db, pid, head, dict(doc or {}, parts=parts, working=True), 'Probe', 'Stand', set(neu), {k: (anders or {}).get(k) or ALLE[k][1] for k in keys})
    db.commit()
    return r


with P.database() as db:
    pid = P.create(db, 'Probetier')
    db.commit()
    r = stand(db, pid, ['tier', 'sockel', 'schrift', 'fuss'])
U._merke(pid, ordner='Probetier', zeit='1', rev=r)
PT.roh = lambda name: dict(stuecke=[dict(id='_bereit/T', teil='Alu Giraffe', material='Alu 6061 100 × 50 × 50 mm', rest=0, fertig=3, stand=5), dict(id='_bereit/S', teil='Sockel', material='Eiche 300 × 146', rest=0, fertig=2, stand=6),
                                    dict(id='_bereit/N', teil='Box', material='Eiche', rest=2, fertig=0, stand=7)], drucke=[dict(archiv='a1', name='Füße', z='fertig', t=9), dict(archiv='a2', name='nie', z='offen', t=9)])
G.achse4 = lambda m: m == '_bereit/T'
G._merk['a1'] = [(8 * 8 * 3 * 1.004, [3.0, 8.0, 8.1])]


def warte():
    G._merk.pop(('blick', pid), None)
    G.je_teil(pid)
    ende = time.time() + 30
    while pid in G._laeuft and time.time() < ende:
        time.sleep(.05)
    return G.je_teil(pid)


d = warte()
ist('gefräst: am Namen und am Material, mit der vierten Achse', (d['tier']['mappe'], d['tier']['wie'], d['sockel']['mappe']) == ('_bereit/T', '4. Achse', '_bereit/S'), d)
ist('was darin gegossen ist, ist mit ihm gemacht', d['schrift']['wie'] == 'in Sockel gegossen', d.get('schrift'))
ist('gedruckt: an der Form', d['fuss']['archiv'] == 'a1', d.get('fuss'))
with P.database() as db:
    stand(db, pid, ['box'])
    ist('nur das Neue wird noch gefräst oder gedruckt', [k for k, *_ in S._holzteile(db, pid)[0]] == [], S._holzteile(db, pid)[0])
    import werkstatt_wege as W
    s = {g['key']: g for g in W.stand(db, pid)['teile']}
ist('ein neues Teil ist offen, die anderen sind fertig', {k: g['fertig'] for k, g in s.items()} == dict(tier=True, sockel=True, schrift=True, fuss=True, box=False), {k: g['stand'] for k, g in s.items()})
ist('und niemand sagt, es ginge nicht', not any(g['warnungen'] for g in s.values() if g['fertig']))
n = G.note(pid)
ist('der Agent erfährt es', 'Giraffe (tier): milled, all round on the 4th axis' in n and 'cast into Sockel' in n and 'Schachtel' not in n, n)
with P.database() as db:
    stand(db, pid, ['tier'], dict(tier=quader(60, 30, 45)))
d = warte()
ist('hat er ein Teil seither geändert, ist es wieder zu machen', 'tier' not in d and 'sockel' in d, d)
ist('gleich heißt gleich', G.gleich((1000, [10, 10, 10]), (1008, [9, 11, 12])) and not G.gleich((1000, [10, 10, 10]), (1100, [10, 10, 11])) and not G.gleich((0, [0, 0, 0]), (0, [0, 0, 0])))
import importlib
sys.path.insert(0, str(Path(os.environ['VIBE_WORK']).parent / 'vm'))
post = importlib.import_module('vibemill.post_carvera')
ist('ein Fräser mit Ø im Namen hält kein Programm auf', post._ascii('T2 Sorotec Ø 1,0 – 2-Schneider') == 'T2 Sorotec D 1,0 - 2-Schneider', post._ascii('Ø'))
print('ALLES GUT')

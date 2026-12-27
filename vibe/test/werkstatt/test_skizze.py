"""See something right away: the rough sketch of a new project. Without Claude; with ECHT it really asks it once. pytest.sh test_skizze.py [ECHT]"""
import json
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import projects as P
import werkstatt_skizze as S
import werkstatt_stufe as ST


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


# ---- what a line may be
ist('ein Quader', S.gueltig(dict(n='Boden', f='#C9A36A', k='quader', m=[0, 0, 5], g=[400, 90, 10], r=99)), dict(n='Boden', f='#c9a36a', k='quader', m=[0, 0, 5], g=[400, 90, 10], r=5))
ist('ein Zylinder ohne d2', S.gueltig(dict(k='zylinder', d=10, h=5))['d2'], 10)
for x in (dict(k='quader', g=[1, 2]), dict(k='kugel', g=[1, float('nan'), 2]), dict(k='rohr', p=[[0, 0, 0]], d=3), dict(k='mond'), dict(k='platte', p=[[0, 0], [1, 1]], h=2), [], 'x', None, dict(k='quader', g=[1e9, 1, 1])):
    ist('Unsinn fällt weg: %s' % str(x)[:40], S.gueltig(x), None)
# ---- two sketches: first the quick one, then the good one takes its place
with P.database() as db:
    pid = P.create(db)
    db.commit()
K = [dict(n='Teil%d' % i, f='#ffffff', k='kugel', m=[0, 0, 0], g=[1, 1, 1]) for i in range(6)]
gesagt = []


def gestellt(d, worte, bilder, modell):
    gesagt.append((modell, worte))
    for i, k in enumerate(K if modell == S.GUT else K[:3]):
        time.sleep(.25 if modell == S.GUT else .1)
        d['koerper'].append(k)
    d['name'] = 'Gut' if modell == S.GUT else 'Schnell'


echt, S._zeichne = S._zeichne, gestellt
ist('vorher ist nichts da', S.stand(pid), None)
ist('ohne Worte auch keine', S.los(pid), False)
ist('mit Worten wird gezeichnet', S.los(pid, 'Ein Pilz als Lampe'), True)
time.sleep(.25)
a = S.stand(pid)
ist('gleich steht etwas da', (a['z'], 0 < a['zahl'] <= 3, a['ab']), ('zeichnet', True, 0))
b = S.stand(pid, a['zahl'], a['nr'])
ist('nur das Neue kommt nach', b['ab'], a['zahl'])
time.sleep(.6)
c = S.stand(pid, 2, a['nr'])
ist('die schnelle ist ganz', (c['nr'], c['zahl'], c['name']), (a['nr'], 3, 'Schnell'))
time.sleep(1.2)
d = S.stand(pid, 3, a['nr'])
ist('dann die gute, von vorn', (d['nr'] != a['nr'], d['ab'], len(d['koerper']), d['z'], d['name']), (True, 0, 6, 'fertig', 'Gut'))
ist('der Agent hört, was er gesehen hat', 'Teil0' in ST.note(pid, 1) and 'HE IS WATCHING' in ST.note(pid, 1))
S.los(pid, 'lieber eckig')
time.sleep(.1)
ist('eine Änderung kennt die alte Skizze', 'lieber eckig' in gesagt[-1][1] and 'DIE SKIZZE, DIE ER SCHON SIEHT' in gesagt[-1][1])
time.sleep(2)
n = len(gesagt)
S.los(pid, plan='Boden 400 x 90 mm')
time.sleep(2)
ist('nach dem Plan zeichnet nur die gute', [m for m, _ in gesagt[n:]], [S.GUT])
# ---- with a model there are no more
import cad_history as cad
rev, cad.rev = cad.rev, lambda db, p, r=None: (7, dict(parts={}))
ist('steht das echte da, wird nichts skizziert', S.los(pid, 'x'), False)
ist('und der Agent hört nur seine Stufe', 'WATCHING' in ST.note(pid, 1), False)
cad.rev = rev
if os.environ.get('ECHT'):
    S._zeichne = echt
    for w in ('Ein Vogelhaus aus Holz mit Satteldach und Sitzstange', 'Ein Spielzeugauto zum Schieben, rot, große Räder'):
        with P.database() as db:
            p2 = P.create(db)
            db.commit()
        t = time.time()
        S.los(p2, w)
        erst = 0
        while (S.stand(p2) or {}).get('z') != 'fertig' and time.time() - t < 60:
            erst = erst or ((S.stand(p2) or {}).get('zahl') and time.time() - t) or 0
            time.sleep(.1)
        x = S.stand(p2)
        print('    %s: %d Körper, erster nach %.1f s, gute nach %.1f s' % (x['name'], x['zahl'], erst, time.time() - t))
        print('JSON ' + json.dumps(x, ensure_ascii=False))
        ist('erkennbar viel', x['zahl'] >= 5 and erst < 8)
print('ALLES GUT')

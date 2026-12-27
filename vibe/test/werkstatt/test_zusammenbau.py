"""A project nobody drew as a whole enters the workbench from its parts (werkstatt_zusammenbau), like every other project.
Invented prints and milled pieces, all in the copy of the data."""
import json
import os
import struct
import sys
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import cad_history as cad
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_archiv as A
import werkstatt_bambu as BA
import werkstatt_drei as DREI
import werkstatt_projekte as PJ
import werkstatt_uebernehmen as U
import werkstatt_umfeld as UM
import werkstatt_zusammenbau as Z

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


def stl(pfad, x, y, z, a, b, c):
    n = 6
    v = lambda i, j, k: (x + a * i / n, y + b * j / n, z + c * k / n)
    f = []
    for s in range(3):          # (a box with many small triangles: what has hardly any is no thing)
        for seite in (0, n):
            for i in range(n):
                for j in range(n):
                    q = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]
                    p = [v(*(lambda e: e[-s:] + e[:-s])([u, w, seite])) for u, w in q]
                    if (seite == 0) == (s != 9):
                        p = p[::-1]
                    f += [(p[0], p[1], p[2]), (p[0], p[2], p[3])]
    Path(pfad).write_bytes(b'\0' * 80 + struct.pack('<I', len(f)) + b''.join(struct.pack('<12fH', 0, 0, 0, *t[0], *t[1], *t[2], 0) for t in f))


gelesen = []


def slicer(i):
    gelesen.append(i)
    if i == 'halter':
        return dict(teile=[dict(id='1', name='Assembly', f=0, m=[1, 0, 0, 0, 1, 0, 0, 0, 1], x=0, y=0, stuecke=[dict(name='Körper', wo='', f=0), dict(name='Schrift', wo='unten', f=1)])], start=dict(filamente=[dict(stoff='PLA', farbe='#F5547C'), dict(stoff='PLA', farbe='#FFFF00')]))
    return dict(teile=[dict(id='1', name='Kasten', f=0), dict(id='2', name='Kasten', f=0)], start=dict(filamente=[dict(stoff='PETG', farbe='#202020')]))


def legen(i, teile, ordner):
    if i == 'halter':
        stl(ordner / 'g.stl', 100, 50, 0, 40, 20, 10), stl(ordner / 'g1.stl', 100, 50, 0, 40, 20, 10), stl(ordner / 'g2.stl', 110, 55, 0, 10, 4, 1)
        return [dict(datei='g.stl', stuecke=['g1.stl', 'g2.stl'])]
    stl(ordner / 'a.stl', 0, 0, 0, 30, 30, 5), stl(ordner / 'b.stl', 40, 0, 0, 30, 30, 5)
    return [dict(datei='a.stl', stuecke=[]), dict(datei='b.stl', stuecke=[])]


A.slicer, A.legen = slicer, legen
BA.finde = lambda n: dict(titel='Support pour Probe', von='', l=[dict(id='halter', platte=None, form='bahnen', name='Support')])
BA.titel = lambda q: 'Probehalter'
import werkstatt_projekt as PT
PT.roh = lambda name: dict(titel='Probehalter', stuecke=[], drucke=[dict(archiv='halter', name='Probehalter', z='fertig', platte=None, form=True, fremd=True)])
P.initialize()
n = 'druck:probe0'
ist('es gibt Formen', Z.kann(n))
Z.vorab(n)
for _ in range(100):
    time.sleep(.1)
    if (Z.GEBAUT / 'druck_probe0' / 'modell.json').is_file():
        break
m = json.loads((Z.GEBAUT / 'druck_probe0' / 'modell.json').read_text(encoding='utf-8'))
ist('Körper und Schrift sind zwei Teile mit Namen', [t['name'] for t in m['teile']] == ['Probehalter', 'Schrift unten'] and [t['farbe'] for t in m['teile']] == ['#F5547C', '#FFFF00'], m)
ist('noch kein Projekt, nur weil er hinschaut', Z.url(n) == '')
r = Z.hin(n)
for _ in range(300):
    time.sleep(.1)
    r = Z.hin(n)
    if r['z'] != 'laeuft':
        break
ist('ein Tipp: es ist da', r['z'] == 'fertig' and r['url'].endswith('#vibe=modell'), r)
ist('und wurde nicht noch einmal gebaut', gelesen == ['halter'], gelesen)
pid = r['url'].split('/')[2]
with P.database() as db:
    rid, doc = cad.rev(db, pid)
    k = {p['name']: [[round(v, 2) for v in q] for q in UM._kasten(UM._netz(db, p['mesh'])[0])] for p in doc['parts'].values()}
ist('die Schrift sitzt, wo sie war', k == {'Probehalter': [[0, 0, 0], [40, 20, 10]], 'Schrift unten': [[10, 5, 0], [20, 9, 1]]}, k)
ist('es heißt wie auf der Seite', U.zu(pid) == n and next(iter(p for p in [U.pid(n)])) == pid)
# a project with a folder: two prints and a milled piece
o = ABLAGE.arbeit('probe')
stl(o / 'teil_0.stl', -5, -5, -20, 60, 40, 20)
(o / 'netze.json').write_text(json.dumps(dict(teile=[dict(datei='teil_0.stl')], material='Eiche 60 × 40 × 20 mm')), encoding='utf-8')
DREI._job = lambda mappe, datei: ('k', lambda work: o)
PT.roh = lambda name: dict(titel="", drucke=[dict(archiv='kiste', name='Kiste', z='fertig'), dict(archiv='alt', name='Alt', z='alt'), dict(archiv='nie', name='Nie gedruckt', z='offen')],
                             stuecke=[dict(schau=dict(mappe='_bereit/x', datei='05.nc'), teil='2'), dict(schau=dict(mappe='_bereit/y', datei='01.nc'), teil='Alt', alt=True), dict(schau=None, teil='ohne')])
ist('nur was gemacht wurde, nichts Ersetztes', Z._drucke('Probe') == [('kiste', 'Kiste')] and Z._stuecke('Probe') == [('_bereit/x', '05.nc', 'Stück 2')], Z._drucke('Probe'), Z._stuecke('Probe'))
m = json.loads(Z.bauen('Probe').read_text(encoding='utf-8'))
ist('gleiche Namen bekommen eine Zahl, das Holz seinen Namen', [t['name'] for t in m['teile']] == ['Kasten', 'Kasten 2', 'Stück 2'] and m['teile'][2]['stoff'] == 'Eiche', m['teile'])
ist('nebeneinander, und jedes steht auf dem Boden', m['teile'][2]['ort'] == [70 + Z.LUFT + 5, 5, 20], m['teile'])
with P.database() as db:
    P.archive(db, pid, True)
    db.commit()
    P.delete(db, pid)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(bool(schlecht))

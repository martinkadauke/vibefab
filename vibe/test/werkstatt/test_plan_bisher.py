"""Earlier changes hold: every refinement tells the plan and the sketch what the user changed before, not only the newest words, and the sketch is
drawn again from every new plan, not only the first. Claude is simulated, so NO request goes out.
Run like probelauf.py: code in $VIBE_WORK, a COPY of the data in $BOARD_WORK_DATA."""
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import projects as P
import werkstatt_falle
import werkstatt_plan as W
import werkstatt_skizze as S


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


# ---- which changes still hold
v = lambda n, w, **k: dict(n=n, t=n, wunsch=w, dateien=[], plan={}, **k)
ist('keine Versionen, nichts', W.bisher(dict(versionen=[])), [])
ist('alle Änderungen, älteste zuerst, ohne leere', W.bisher(dict(versionen=[v(1, ''), v(2, 'quer'), v(3, ' '), v(4, 'kleiner')])), ['quer', 'kleiner'])
ist('ab dem letzten Neubeginn', W.bisher(dict(versionen=[v(1, 'alt'), v(2, 'von vorn: ein Ständer', neu=True), v(3, 'quer')])), ['von vorn: ein Ständer', 'quer'])
ist('die letzten zwölf', W.bisher(dict(versionen=[v(i, 'w%d' % i) for i in range(20)])), ['w%d' % i for i in range(8, 20)])
z = [v(1, 'erst'), v(2, 'quer'), v(3, 'aus Glas'), v(4, 'viel größer')]
ist('zurück zu einer alten Version: was dazwischen lag, ist verworfen', W.bisher(dict(versionen=[*z, v(5, 'Zurück zu v2', zurueck=2), v(6, 'flacher')])), ['erst', 'quer', 'flacher'])
ist('auch ohne den Vermerk von heute, und zweimal hintereinander', W.bisher(dict(versionen=[*z, v(5, 'Zurück zu v3'), v(6, 'blau'), v(7, 'Zurück zu v5'), v(8, 'rot')])), ['erst', 'quer', 'aus Glas', 'rot'])
ist('zurück hinter einen Neubeginn', W.bisher(dict(versionen=[v(1, 'alt'), v(2, 'quer'), v(3, 'von vorn', neu=True), v(4, 'Zurück zu v2', zurueck=2), v(5, 'dünner')])), ['alt', 'quer', 'dünner'])
ist('die alte Version gibt es nicht mehr', W.bisher(dict(versionen=[v(30, 'Zurück zu v2', zurueck=2), v(31, 'dünner')])), ['dünner'])
ist('und im Text', W.bisher_text(dict(versionen=[v(1, 'quer\nund flach')])).splitlines()[-1], '- quer / und flach')
ist('ohne Änderungen kein Text', W.bisher_text(dict(versionen=[v(1, '')])), '')

# ---- three refinements through the plan, with the sketch
gefragt, gezeichnet = [], []
W._claude = lambda text, bilder, lauf=None: (gefragt.append(text), dict(titel='Ständer %d' % len(gefragt), satz='Ein Ständer.', baugruppen=[]))[1]
werkstatt_falle.im_plan = lambda plan, pid: []
S._zeichne = lambda d, worte, bilder, modell: (gezeichnet.append(worte), d['koerper'].append(dict(n='a', f='#ffffff', k='kugel', m=[0, 0, 0], g=[1, 1, 1])))
with P.database() as db:
    pid = P.create(db)
    db.commit()
W._einmal(pid, 'Ein Ständer für ein iPad mini', [], True)
for w in ('Ich will ihn quer', 'Und viel flacher', 'Die Lippe vorn ist zu hoch'):
    W._einmal(pid, w, [], False)
time.sleep(.5)
ist('vier Versionen', [x['n'] for x in W._load(pid)['versionen']], [1, 2, 3, 4])
letzte = gefragt[-1]
ist('der Plan kennt die früheren Änderungen', all(w in letzte for w in ('Ich will ihn quer', 'Und viel flacher')) and 'WAS ER VORHER SCHON GEÄNDERT HAT' in letzte)
ist('und die neueste als seine Änderung', letzte.index('Und viel flacher') < letzte.index('SEINE ÄNDERUNG:\nDie Lippe vorn ist zu hoch'))
ist('beim ersten gab es noch nichts von früher', 'WAS ER VORHER' in gefragt[0], False)
ist('nach jeder Version wird aus dem Plan gezeichnet', sum('DER PLAN DAZU' in w for w in gezeichnet), 4)
ist('die Skizze kennt die früheren Änderungen', all(w in gezeichnet[-1] for w in ('Ich will ihn quer', 'Und viel flacher', 'Die Lippe vorn ist zu hoch')))
S.los(pid, 'Noch schmaler')
time.sleep(.5)
ist('auch die Skizze gleich beim Wunsch', 'Noch schmaler' in gezeichnet[-1] and 'WAS ER VORHER SCHON GEÄNDERT HAT' in gezeichnet[-1] and 'Ich will ihn quer' in gezeichnet[-1])

# ---- gone back: what was thrown away stays away
W.zurueck(pid, 2)
W._einmal(pid, 'Mit Kabelschlitz', [], False)
time.sleep(.5)
ist('nach dem Zurückgehen gilt das Verworfene nicht mehr', ('Ich will ihn quer' in gefragt[-1], 'Und viel flacher' in gefragt[-1], 'Mit Kabelschlitz' in gefragt[-1]), (True, False, True))

# ---- begun anew: what came before no longer holds
W._einmal(pid, 'Doch lieber ein Halter für die Wand', [], True)
W._einmal(pid, 'Aus Holz', [], False)
time.sleep(.5)
ist('nach dem Neubeginn gilt nur, was seither kam', ('Ich will ihn quer' in gefragt[-1], 'Doch lieber ein Halter für die Wand' in gefragt[-1]), (False, True))
print('ALLES GUT')

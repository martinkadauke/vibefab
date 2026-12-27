"""The workbench sends a notification when it is done (werkstatt_werkbank). In the copy of the data, without a phone."""
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import projects as P
import werkstatt_meldungen as M
import werkstatt_plan
import werkstatt_werkbank as W

schlecht, gesagt, zu = 0, [], []
M.sage = lambda key, *a, **k: gesagt.append((a[3], a[4], k['ziel'], k['tag']))
M.erledigt = lambda tag: zu.append(tag)
M._faellig = lambda: None


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


with P.database() as db:
    db.execute("UPDATE project_message SET state='done' WHERE state IN ('queued','pending')")
    pid = P.create(db, 'Kleine Kiste')
    db.commit()


def neu(state, reply=''):
    with P.database() as db:
        i = db.execute("INSERT INTO project_message(project,text,nonce,provider,state,created,reply) VALUES(?,?,?,?,?,?,?)", (pid, 'mach', P.uid(), 'claude', state, time.time(), reply)).lastrowid
        db.commit()
    return i


def setze(i, state, reply=''):
    with P.database() as db:
        db.execute('UPDATE project_message SET state=?, reply=? WHERE id=?', (state, reply, i))
        db.commit()


W._blick(True)
ist('beim Start sagt sie nichts Altes', gesagt == [], gesagt)
a = neu('pending')
W._blick()
setze(a, 'done', '## Fertig\n\n**Der Deckel** ist jetzt 4 mm dick. Die Kanten sind rund.')
W._blick()
ist('fertig, mit dem ersten Satz und dem Weg dorthin', gesagt == [('Kleine Kiste: fertig', 'Der Deckel ist jetzt 4 mm dick.', '/p/%s/#vibe=chat' % pid, 'werkbank|' + pid)], gesagt)
W._blick()
ist('nur einmal', len(gesagt) == 1, gesagt)
gesagt.clear()
a, b = neu('pending'), neu('queued')
W._blick()
setze(a, 'done', 'Eins.')
setze(b, 'pending')
W._blick()
ist('es wartet noch etwas: still', gesagt == [], gesagt)
setze(b, 'done', 'Der Boden ist zu.')
W._blick()
ist('zwei Wünsche, eine Nachricht', [g[:2] for g in gesagt] == [('Kleine Kiste: 2 Wünsche sind fertig', 'Der Boden ist zu.')], gesagt)
gesagt.clear()
a = neu('pending')
W._blick()
setze(a, 'stopped', 'Angehalten.')
W._blick()
ist('er hat selbst angehalten: still', gesagt == [], gesagt)
a = neu('pending')
W._blick()
setze(a, 'error', 'Das Modell ließ sich nicht bauen.')
W._blick()
ist('ging nicht', [g[:2] for g in gesagt] == [('Kleine Kiste: Das ging nicht', 'Das Modell ließ sich nicht bauen.')], gesagt)
gesagt.clear()
werkstatt_plan._jobs[pid] = {}
W._blick()
werkstatt_plan._jobs.pop(pid)
W._blick()
ist('auch ein fertiger Plan', [(g[0], g[2]) for g in gesagt] == [('Kleine Kiste: Der Plan ist fertig', '/p/%s/#vibe=plan' % pid)], gesagt)
gesagt.clear()
W.fraesplan(pid, 'Deckel', 8)
W.fraesplan(pid, 'Deckel', 200)
ist('Fräsplan nur, wenn er lange genug gebraucht hat', [g[:2] for g in gesagt] == [('Kleine Kiste: Fräsplan ist fertig', 'Deckel')], gesagt)
ist('Sätze ohne Zeichen', W._satz('- **Boden:** neu\n') == 'Boden: neu' and W._satz('Ich habe [das Teil](x) um 3.5 mm verschoben. Mehr.') == 'Ich habe das Teil um 3.5 mm verschoben.', W._satz('- **Boden:** neu\n'), W._satz('Ich habe [das Teil](x) um 3.5 mm verschoben. Mehr.'))
print('ALLES GUT' if not schlecht else '%d SCHLECHT' % schlecht)
sys.exit(bool(schlecht))

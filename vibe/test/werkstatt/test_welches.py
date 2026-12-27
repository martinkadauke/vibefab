""""Which filament is this?" on the printer page, during and after a print, with an X to leave it out (once a wood spool hung outside, the printer showed orange, and the orange spool lost 189 g). Invented spools
and prints, nothing goes to the printer. Usage: pytest.sh test_welches.py"""
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_archiv as A
import werkstatt_bestand as S
import werkstatt_verbrauch as U
import werkstatt_x2d_netz as N


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


jetzt = time.time()
rolle = lambda i, name, farbe, rest, **k: dict(dict(id=i, art='filament', name=name, stoff='PLA', farbe=farbe, menge=1, voll_g=1000, rest_g=rest, t=jetzt - 200000, ge=jetzt, rest_t=jetzt - 100000), **k)
with S._lock:
    d = S._lies()
    d['dinge'] = [x for x in d['dinge'] if x['art'] != 'filament'] + [rolle('a' * 12, 'PLA orange', '#ff9100', 1000), rolle('b' * 12, 'Wood PLA Teak', '#a9744f', 250), rolle('c' * 12, 'PLA grün', '#0a5c3a', 400), rolle('d' * 12, 'PETG schwarz', '#000000', 700, stoff='PETG')]
    d['gezaehlt'] = dict(laeufe={}, merk={})
    S._schreib(d)
ORANGE, TEAK, GRUEN = 'a' * 12, 'b' * 12, 'c' * 12
rest = lambda i: S.finde(i)['rest_g']
sagt = {'rechts': 'PLA|#f98c36', 'ams4': 'PLA|#057748', 'links': ''}
N.faecher_sagt = lambda: dict(sagt)
L = []
A.laeufe = lambda: list(L)
A.finde = lambda i: (_ for _ in ()).throw(LookupError(i))


def druck(i, t, fach, farbe, g, stoff='PLA', dauer=3600, tag=''):
    return dict(id='x%d' % i, name='Teil %d' % i, roh='0%d-Teil-PLA_Probe' % (i % 10), z='fertig', t=t, e=t + dauer, netto=60, soll=60, mm=.6, datei='', prozent=100, rollen=[dict(fach=fach, farbe=farbe, stoff=stoff, tag=tag)] if fach else [], fil=[dict(n=1, stoff=stoff, farbe=farbe, g=g, duese=2 if fach == 'rechts' else 1)])


# ---- while it prints
A._seh.clear()
ist('druckt nichts, fragt niemand', U.fragen(), [])
start = jetzt - 7200
A._seh.update(n='01-Teil01-PLA_01Box', t=start, letzt=time.time(), netto=1, prozent=3, rollen=[dict(fach='rechts', farbe='#f98c36', stoff='PLA')])
f = U.fragen()
ist('außen rechts ist keine Rolle genannt: er wird gefragt', [(q['jetzt'], q['fach'], q['wo'], q['stoff'], q['farbname']) for q in f], [(True, 'rechts', 'außen rechts', 'PLA', 'orange')])
ist('die wahrscheinlichen zuerst', [w['name'] for w in f[0]['wahl']][0], 'PLA orange')
U.tat('jetzt', dict(fach='rechts', spule='keine'))
ist('X: die Frage ist weg', U.fragen(), [])
U.tat('doch', dict(fach='rechts'))
ist('zurückgenommen: sie ist wieder da', len(U.fragen()), 1)
U.tat('jetzt', dict(fach='rechts', spule=TEAK))
ist('beantwortet: weg, und die Rolle hängt dort', (U.fragen(), S.finde(TEAK).get('fach')), ([], 'rechts'))
A._seh.update(rollen=[dict(fach='ams1', farbe='#fabbcb', stoff='PETG', tag='CHIP-1')])
ist('nach einer Rolle mit Chip fragt er nie', U.fragen(), [])

# ---- afterwards: the deduction comes from the spool the user named
with S._lock:          # (the user said so during the print)
    d = S._lies()
    next(x for x in d['dinge'] if x['id'] == TEAK)['hand_t'] = start + 60
    S._schreib(d)
A._seh.clear()
L.append(druck(1000001, start, 'rechts', '#f98c36', 100))
U.zaehlen()
ist('100 g vom Holz, nichts vom Orange', (rest(TEAK), rest(ORANGE), U.fragen()), (150, 1000, []))

# ---- not named: nothing is guessed
L.append(druck(1000002, jetzt - 3500, 'ams4', '#057748', 30, dauer=600))
U.zaehlen()
f = U.fragen()
ist('ohne Antwort bleibt alles auf den Rollen', (rest(GRUEN), [(q.get('jetzt'), q['g'], q['wo'], q['name']) for q in f]), (400, [(None, 30, 'Fach 4', 'Teil 1000002')]))
S.tat('fach', dict(id=ORANGE, fach='ams4'))
U.zaehlen()
ist('eine Rolle, die erst danach ins Fach kam, war es nicht', (rest(ORANGE), len(U.fragen())), (1000, 1))
S.tat('fach', dict(id='', fach='ams4'))
U.tat('womit', dict(ids=f[0]['ids'], spule=GRUEN))
ist('beantwortet: abgezogen, und sie liegt noch in Fach 4, also fragt der nächste Druck nicht', (rest(GRUEN), U.fragen(), S.finde(GRUEN).get('fach')), (370, [], 'ams4'))
ist('die Antwort gilt dem Fach, nicht der Farbe', S._lies()['gezaehlt']['merk'], {})

# ---- the X after the print
S.tat('fach', dict(id='', fach='ams4'))
L.append(druck(1000003, jetzt - 1800, 'ams4', '#057748', 20, dauer=600))
U.zaehlen()
i = U.fragen()[0]['ids']
U.tat('womit', dict(ids=i, spule='keine'))
ist('X: nichts wird abgezogen, und er wird nicht noch einmal gefragt', (rest(GRUEN), U.fragen(), U.zaehlen(), U.fragen()), (370, [], 0, []))
U.tat('zurueck', dict(id=i[0]))
ist('und lässt sich zurücknehmen', len(U.fragen()), 1)
U.tat('womit', dict(ids=i, spule='keine'))

# ---- the X during the print also applies once it is finished
A._seh.update(n='04-Teil-PLA_Probe', t=jetzt - 900, letzt=time.time(), netto=1, prozent=50, rollen=[dict(fach='ams4', farbe='#057748', stoff='PLA')])
U.tat('jetzt', dict(fach='ams4', spule='keine'))
A._seh.clear()
L.append(druck(1000004, jetzt - 900, 'ams4', '#057748', 15, dauer=905))
U.zaehlen()
ist('nichts abgezogen, keine Frage', (rest(GRUEN), U.fragen()), (370, []))

# ---- freshly weighed: an earlier print changes nothing about it, so the user is not asked
with S._lock:
    d = S._lies()
    for x in d['dinge']:
        if x['art'] == 'filament':
            x['rest_t'] = time.time()
    S._schreib(d)
L.append(druck(1000005, jetzt - 5000, 'ams4', '#057748', 50, dauer=600))
U.zaehlen()
ist('alte Drucke verfälschen nichts', (rest(GRUEN), U.fragen()), (370, []))
print('ALLES GUT')

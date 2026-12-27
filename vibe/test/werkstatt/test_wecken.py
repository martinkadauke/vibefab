"""vibeFab switches on the printer and the mill when a file is waiting for them. Everything simulated, nothing is switched. pytest.sh test_wecken.py"""
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_fraese as F
import werkstatt_geraete as G
import werkstatt_wecken as W
import werkstatt_x2d_netz as NETZ

W.DATEI.unlink(missing_ok=True)


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


strom, tat, stick, sd, code = dict(drucker=False, fraese=False), [], [], [], ['']
G.stand = lambda: dict(da=True, geraete=[dict(id=k, art='strom', an=v, weg=v is None) for k, v in strom.items()] + [dict(id='musik', art='musik', an=False)])
G.tat = lambda d: (tat.append((d['id'], d['was'])), strom.update({d['id']: True}))
NETZ._bereit = lambda: code[0]
NETZ._q = lambda: dict(eintraege=stick)
F._leise = lambda weg, alter=0, sonst=None, *a: dict(eintraege=sd) if weg == '/api/schlange' else sonst
TAG, NACHT = (time.mktime((2026, 12, 23, h, 0, 0, 0, 0, -1)) for h in (15, 23))

ist('nichts wartet, nichts geht an', (W.blick(TAG), tat), ([], []))
stick.append(dict(id='a', z='wartet'))
ist('eine Datei wartet auf den X2D: Er geht an', (W.blick(TAG), tat), (['drucker'], [('drucker', 'an')]))
strom['drucker'] = False
ist('schaltet er ihn wieder aus, bleibt er aus', (W.blick(TAG), len(tat)), ([], 1))
stick.append(dict(id='b', z='wartet'))
ist('bis etwas Neues wartet', (W.blick(TAG), len(tat)), (['drucker'], 2))
ist('ist er an, wird nichts geschaltet', (W.blick(TAG), len(tat)), ([], 2))
strom['drucker'] = None
stick.append(dict(id='c', z='wartet'))
ist('ist die Steckdose nicht erreichbar, auch nicht', (W.blick(TAG), len(tat)), ([], 2))
strom['drucker'], code[0] = False, 'code'
ist('ohne Code hilft Strom nichts', (W.blick(TAG), len(tat)), ([], 2))
code[0] = ''
stick.clear()
sd.append(dict(id='n', status='wartet', jetzt=False))
ist('was die Fräse erst nachts lädt, weckt sie am Tag nicht', (W.blick(TAG), len(tat)), ([], 2))
ist('nachts schon', (W.blick(NACHT), tat[-1]), (['fraese'], ('fraese', 'an')))
strom['fraese'] = False
sd.append(dict(id='j', status='wartet', jetzt=True))
ist('was sofort hin soll, auch am Tag', (W.blick(TAG), len(tat)), (['fraese'], 4))
sd[:] = [dict(id='x', status='fertig', jetzt=True)]
strom['fraese'] = False
ist('Geladenes weckt niemanden', (W.blick(TAG), len(tat)), ([], 4))
ist('ausgeschaltet wird nie', {w for _, w in tat}, {'an'})
print('ALLES GUT')

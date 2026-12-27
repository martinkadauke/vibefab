"""What is deducted from which spool: a Bambu spool entered as packaged is the same spool later in the AMS, not a second one; an aborted print costs only what was actually printed,
and the calculation is shown under "Rechnen". Uses painted print files, nothing goes to the printer. Usage: bash vibe/test/pytest.sh test_verbrauch.py"""
import json
import os
import sys
import tempfile
import time
import zipfile
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_archiv as A
import werkstatt_bestand as S
import werkstatt_rechenbuch as RB
import werkstatt_verbrauch as U


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


jetzt = round(time.time())


def leeren(*rollen):
    with S._lock:
        d = S._lies()
        d['dinge'] = [x for x in d['dinge'] if x['art'] != 'filament'] + [dict(dict(art='filament', menge=1, voll_g=1000, rest_g=1000, t=jetzt - 90000, ge=jetzt), **r) for r in rollen]
        d['gezaehlt'], d['weg'] = {}, []
        S._schreib(d)


fil = lambda: {x['id']: x for x in S.liste('filament')}
im_ams = lambda fach, tag, farbe, rest=100, stoff='PETG Matte': dict(fach=fach, tag=tag, stoff=stoff, sorte='PETG Matte', hersteller='Bambu Lab', farbname='', farbe=farbe, rest=rest, voll=1000)

# ---- entered as packaged, unpacked later
leeren(dict(id='a1', name='PETG matt rot', hersteller='Bambu Lab', stoff='PETG Matte', farbe='#c1272d'), dict(id='a2', name='PETG matt rot', hersteller='Bambu Lab', stoff='PETG Matte', farbe='#c1272d'),
       dict(id='a3', name='PETG matt schwarz', hersteller='Bambu Lab', stoff='PETG Matte', farbe='#111111'), dict(id='e1', name='PETG rot', hersteller='eSUN', stoff='PETG', farbe='#c1272d'))
U.chipspulen([im_ams('ams1', 'TAG-ROT-1', '#C12E1F')])
f = fil()
ist('zwei gleiche verpackt: eine davon ist es, keine dritte', (len(f), sorted(k for k, x in f.items() if x.get('tag'))), (4, ['a1']))
ist('sie steckt jetzt im AMS', f['a1']['fach'], 'ams1')
U.chipspulen([im_ams('ams1', 'TAG-ROT-1', '#C12E1F', 80), im_ams('ams2', 'TAG-ROT-2', '#C12E1F')])
f = fil()
ist('die zweite kommt dazu: es ist die andere', (len(f), f['a2'].get('tag'), f['a1']['rest_g']), (4, 'TAG-ROT-2', 800))
U.chipspulen([im_ams('ams3', 'TAG-SCHWARZ', '#000000')])
ist('schwarz ist die schwarze', (len(fil()), fil()['a3'].get('tag')), (4, 'TAG-SCHWARZ'))
U.chipspulen([im_ams('ams4', 'TAG-BLAU', '#2050d0')])
ist('eine, die er nie eingetragen hat, kommt neu dazu', len(fil()), 5)
U.chipspulen([im_ams('ams4', 'TAG-ROT-3', '#C12E1F')])
ist('die rote von eSUN bleibt, was sie ist', (len(fil()), fil()['e1'].get('tag')), (6, None))
leeren(dict(id='b1', name='PLA schwarz', hersteller='Bambu Lab', stoff='PLA', farbe='#111111', rest_g=400), dict(id='b2', name='PLA matt schwarz', hersteller='Bambu Lab', stoff='PLA Matte', farbe='#111111'), dict(id='b3', name='PLA schwarz', hersteller='Bambu Lab', stoff='PLA', farbe='#111111'))
U.chipspulen([im_ams('ams1', 'TAG-PLA', '#000000', 100, 'PLA')])
ist('matt und normal werden nicht verwechselt, und die volle ist die volle', [k for k, x in fil().items() if x.get('tag')], ['b3'])


# ---- a spool with a chip that the printer does not currently measure (slot "Unbekannt", 269 g ran through, and the spool would have stayed full)
import time as _t
T0 = _t.time() - 20000
druck = dict(t=T0, e=T0 + 10000)
rosa = lambda **k: dict(dict(id='r', tag='TAG', t=T0 - 5000, rest_t=T0 - 5000, rest_g=1000, voll_g=1000), **k)
x, g = rosa(), dict(g=269.4)
U._abziehen(x, g, druck, 'farbe')
ist('ohne Messwert rechnet die App', (x['rest_g'], g['ab'], g['wie']), (730.6, 269.4, 'farbe'))
x, g = rosa(rest_g=740, rest_t=druck['e'] + 60), dict(g=269.4)
U._abziehen(x, g, druck, 'farbe')
ist('nach dem Druck gemessen: der Drucker hat recht, nichts doppelt', (x['rest_g'], g['ab'], g['wie']), (740, 0.0, 'chip'))
x, g = rosa(rest_g=870, rest_t=T0 + 5000), dict(g=260.0)
U._abziehen(x, g, druck, 'farbe')
ist('in der Mitte zuletzt gemessen: nur der Rest danach', (x['rest_g'], g['ab']), (740, 130.0))
leeren(dict(id='c1', name='PETG matt rosa', hersteller='Bambu Lab', stoff='PETG Matte', farbe='#fabbcb'))
U.chipspulen([im_ams('ams1', 'TAG-ROSA', '#FABBCB', 90)])
B = U._S()
with B._lock:
    d = B._lies()
    next(x for x in d['dinge'] if x['id'] == 'c1').update(rest_g=631, rest_t=1)
    B._schreib(d)
U.chipspulen([im_ams('ams1', 'TAG-ROSA', '#FABBCB', 90)])
ist('dieselbe Zahl wie vorher ist kein neuer Messwert', (fil()['c1']['rest_g'], fil()['c1']['rest_t']), (631, 1))
U.chipspulen([im_ams('ams1', 'TAG-ROSA', '#FABBCB', None)])
ist('gar keine Zahl auch nicht', fil()['c1']['rest_g'], 631)
U.chipspulen([im_ams('ams1', 'TAG-ROSA', '#FABBCB', 61)])
ist('eine andere schon', fil()['c1']['rest_g'], 610)


# ---- an aborted print
def datei(minuten=100, g=(30.0, 10.0)):
    """two colors: the first from the start, the second only in the upper half"""
    f = Path(tempfile.mkdtemp()) / 'x.gcode.3mf'
    z = ['; filament: 1', 'M73 P0 R%d' % minuten]
    for p in range(100):
        z += ['T1' if p >= 50 and p % 2 else 'T0', 'G1 X1 Y1 E1.0', 'M73 P%d R%d' % (p + 1, minuten - (p + 1) * minuten // 100)]
    with zipfile.ZipFile(f, 'w') as h:
        h.writestr('Metadata/slice_info.config', '<config><plate><metadata key="index" value="1"/></plate></config>')
        h.writestr('Metadata/plate_1.gcode', '\n'.join(z) + '\n')
    return f


D = datei()
a = U.stand_nach(D, prozent=40)
ist('bei 40 %: die zweite Farbe war noch nicht dran', (round(a[1], 2), a[2]), (.53, 0.0))
a = U.stand_nach(D, prozent=0)
ist('gleich am Anfang abgebrochen: fast nichts', max(a.values()) < .02)
leeren(dict(id='r1', name='PLA matt armeegrün', hersteller='Overture', stoff='PLA Matte', farbe='#6e8451', rest_g=660), dict(id='r2', name='PLA orange', hersteller='Geeetech', stoff='PLA', farbe='#ff9100', rest_g=1000))
lauf = lambda i, z, prozent, t: dict(id='x%d' % i, name='Halterung', roh='01-Halterung-PLA_Test_%d' % i, z=z, t=t, e=t + 2400, netto=40, soll=100, mm=.4, datei=str(D), prozent=prozent, rollen=[],
                                    fil=[dict(n=1, stoff='PLA Matte', farbe='#6e8451', g=30.0, duese=1), dict(n=2, stoff='PLA', farbe='#ff9100', g=10.0, duese=1)])
L = [lauf(1000001, 'abbruch', 40, jetzt - 9000)]
A.laeufe = lambda: L
vorher = len(RB.liste(0))
U.zaehlen()
f = fil()
ist('abgezogen wird nur, was gedruckt wurde', (round(660 - f['r1']['rest_g'], 1), f['r2']['rest_g']), (16, 1000))
b = [e for e in RB.liste(0) if e['zweck'] == 'Filament' and e['titel'] == 'Halterung']
print('   ', b[0]['titel'], '|', b[0]['was'])
ist('und es steht unter „Rechnen“', (len(b), b[0]['titel'], b[0]['was']), (1, 'Halterung', 'Abgebrochen bei 40 %: 16 g PLA matt armeegrün'))
U.zaehlen()
ist('nie zweimal', (round(660 - fil()['r1']['rest_g'], 1), len([e for e in RB.liste(0) if e['zweck'] == 'Filament' and e['titel'] == 'Halterung'])), (16, 1))
L.append(lauf(1000002, 'fertig', None, jetzt - 5000))
U.zaehlen()
f = fil()
ist('ein ganzer Druck kostet alles', (round(660 - 16 - f['r1']['rest_g'], 1), 1000 - f['r2']['rest_g']), (30.0, 10))
ist('auch der steht da, mit beiden Rollen', [e for e in RB.liste(0) if e['zweck'] == 'Filament'][0]['was'], '30 g PLA matt armeegrün, 10 g PLA orange')
L.append(dict(lauf(1000003, 'abbruch', None, jetzt - 1000), netto=5))
U.zaehlen()
ist('beim Aufheizen abgebrochen: nichts', round(660 - 46 - fil()['r1']['rest_g'], 1) < .5)
L.append(dict(lauf(1000004, 'abbruch', 60, jetzt - 500), fil=[dict(n=1, stoff='PETG', farbe='#00aa00', g=50.0, duese=1)]))
U.zaehlen()
ist('keine passende Rolle: auch das steht da', [e for e in RB.liste(0) if e['zweck'] == 'Filament'][0]['was'], 'Abgebrochen bei 60 %: 37 g PETG, keine Rolle im Bestand')
vor = U._bald[0]
A._anstossen = lambda *a: None
A.druck_fertig('02-Neuer-Druck-PLA_Test', time.time() - 600, time.time(), False, prozent=30)
ist('ein Druck ist vorbei: in ein, zwei Minuten wird abgezogen', 60 < U._bald[0] - time.time() < 120 and U._bald[0] != vor)
# ---- a failed print was deducted twice: five seconds before the abort a new version started, and the new observer recorded a second print
T0 = round(time.time()) - 5000
A.EIGEN.write_text(json.dumps([dict(n='03-Teil2-PLA_Probe', t=T0, e=T0 + 898, z='abbruch', pfad='a/b.3mf'), dict(n='03-Teil2-PLA_Probe', t=T0 + 892, e=T0 + 952, z='abbruch', prozent=9, netto=0, rollen=[dict(fach='ams4')]),
                               dict(n='03-Teil2-PLA_Probe', t=T0 + 1000, e=T0 + 3000, z='fertig', netto=1900)]))
A._merk.clear()
l = A._eigene()
ist('was doppelt da stand, wird einer, der nächste Druck derselben Datei bleibt', [(x['t'] - T0, x['e'] - T0, x['z'], x.get('prozent'), x.get('pfad')) for x in l], [(0, 898, 'abbruch', 9, 'a/b.3mf'), (1000, 3000, 'fertig', None, None)])
leeren(dict(id='r1', name='PLA matt armeegrün', hersteller='Overture', stoff='PLA Matte', farbe='#6e8451', rest_g=400))
eins = lambda i, t0, e, prozent, netto: dict(lauf(i, 'abbruch', prozent, t0), roh='03-Teil2-PLA_Probe', name='Teil2', e=e, netto=netto, fil=[dict(n=1, stoff='PLA Matte', farbe='#6e8451', g=30.0, duese=1)])
L[:] = [eins(1000011, T0, T0 + 898, None, 15), eins(1000012, T0 + 892, T0 + 952, 40, 1)]
U.zaehlen()
zweimal = 400 - fil()['r1']['rest_g']
L[:] = [eins(1000011, T0, T0 + 898, 40, 15)]
U.zaehlen()
einmal = 400 - fil()['r1']['rest_g']
print('   ', zweimal, einmal)
ist('das Doppelte kommt zurück auf die Rolle, und es gilt, wie weit er wirklich kam', (zweimal > 16, round(einmal, 1)), (True, 16.0))
U.zaehlen()
ist('und dabei bleibt es', round(400 - fil()['r1']['rest_g'], 1), 16.0)
# ---- after a restart the observer continues where the old one stopped
import types
N = types.ModuleType('werkstatt_x2d_netz')
N.lage = lambda: dict(LAGE)
sys.modules['werkstatt_x2d_netz'] = N
A.EIGEN.write_text('[]')
A._merk.clear()
A._seh.clear()
A.SEHEN.unlink(missing_ok=True)
LAGE = dict(z='druckt', name='05-Neu-PLA_Probe', prozent=8, spulen=[dict(fach='ams4', farbe='#057748', stoff='PLA')], zuordnung=['ams4'])
A.beobachten()
beginn = A._seh['t']
A._seh.clear()          # (neue Fassung)
A._merk.pop('gesehen')
LAGE['prozent'] = 9
A.beobachten()
ist('nach einem Neustart ist es derselbe Druck', (A._seh['t'], A._seh['prozent']), (beginn, 9))
LAGE.update(z='frei', name='')
A.beobachten()
ist('und steht genau einmal da', [(x['n'], x['prozent'], x['z']) for x in A._eigene()], [('05-Neu-PLA_Probe', 9, 'abbruch')])
ist('danach merkt er sich nichts mehr', A.SEHEN.exists(), False)
print('ALLES GUT')

"""A milled job counts only where the part lies now (werkstatt_stelle, werkstatt_reihe). Found earlier: after "position in board" and "never mind", and likewise after "take this version" and
"same board", jobs milled at a different position in the board counted as done; the finishing pass would have cut into solid wood beside it. Everything runs in its own small NAS. pytest.sh test_stelle.py"""
import hashlib
import json
import math
import os
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F
import werkstatt_reihe as R
import werkstatt_rest as RE
import werkstatt_stelle as ST

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


t = Path(tempfile.mkdtemp())
F.V.NAS = ST.V.NAS = t
os.environ['VIBEMILL_NAS'] = str(t)
for n in (R.NOCHMAL, R.MERK, RE.BUCH):
    ABLAGE.werkstatt(n).unlink(missing_ok=True)
R._gelesen.clear()
MID, BRETT = '_bereit/Teller_Platte', [300.0, 146.0, 20.0]
zeit = lambda minuten: time.strftime('%d.%m.%Y %H:%M', time.localtime(time.time() - 60 * minuten))
iso = lambda minuten: time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() - 60 * minuten))


def nc(x, y, r, tief=-4):
    """a circle around x/y"""
    return '\n'.join(['(Probe X999 Y999)', 'G21 G90', 'G54', 'T1 M6', 'M3 S10000', 'G53 G0 X-5 Y-5', 'G0 Z15', 'G0 X%.3f Y%.3f' % (x + r, y), 'G1 Z%.2f F300' % tief]
                     + ['G1 X%.3f Y%.3f' % (x + r * math.cos(w / 10), y + r * math.sin(w / 10)) for w in range(63)] + ['G0 Z15', 'G28', 'M30']) + '\n'


NAMEN = ('01_B_unten.nc', '02_A_platte.nc', '03_A_oben_schruppen.nc', '04_A_oben_schlichten.nc')


def fassung(nr, mitte, r=30, ecke=(-26.0, 35.0), versatz=(0, 0), nullpunkt=None, mehr=None):
    """a job folder: the part sits at mitte in the board (as side A lies). nullpunkt: where the program's zero point lies in the board, otherwise at -ecke (then the position is in the file)"""
    o = t / 'Projects' / 'Teller' / 'fraesen' / ('teller-v%d' % nr)
    o.mkdir(parents=True, exist_ok=True)
    e = list(ecke if nullpunkt is None else (-nullpunkt[0], -nullpunkt[1]))
    eb = [e[0], e[1] if nullpunkt is None else -(BRETT[1] - nullpunkt[1])]
    ax, ay = mitte[0] + e[0], mitte[1] + e[1]
    bx, by = mitte[0] + eb[0], BRETT[1] - mitte[1] + eb[1]
    (o / NAMEN[0]).write_text(nc(bx, by, r - 5))
    (o / NAMEN[1]).write_text(nc(60, 80, 1.5))
    (o / NAMEN[2]).write_text(nc(ax, ay, r))
    (o / NAMEN[3]).write_text(nc(ax, ay, r - .4))
    blatt = lambda s, ec: dict(stock=BRETT, stock_ecke=ec, aufspannung=s, origin='Anchor 1, Versatz X %s / Y %s' % versatz)
    (o / 'einrichten.json').write_text(json.dumps(dict(mehr or {}, dateien={NAMEN[0]: blatt('B_unten', eb), NAMEN[1]: dict(blatt('A_platte', [-15, -18]), stock=[305, 214, 18]), NAMEN[2]: blatt('A_oben', e), NAMEN[3]: blatt('A_oben', e)})))
    return o


summe = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
eintrag = lambda o, min_: dict(quelle='\\\\SERVER\\Documents\\' + str(o.relative_to(t)).replace('/', '\\'), erstellt=zeit(min_), dateien={n: summe(o / n) for n in NAMEN})


def auftrag(fassungen, gelaufen, ausser=()):
    """[(folder, how many minutes ago it arrived)], the last one counts · {file: (how many minutes ago, from which folder)} -> the job as vibemill reports it"""
    l = [eintrag(o, m) for o, m in fassungen]
    z = t / 'CNC' / MID
    (z / 'makera').mkdir(parents=True, exist_ok=True)
    jetzt = l[-1]
    for n in NAMEN:
        (z / 'makera' / n).write_bytes((fassungen[-1][0] / n).read_bytes())
    (z / 'einrichten.json').write_bytes((fassungen[-1][0] / 'einrichten.json').read_bytes())
    (z / 'auftrag.json').write_text(json.dumps(dict(quelle=jetzt['quelle'], erstellt=jetzt['erstellt'], fassungen=l[:-1], dateien=[dict(datei=n, sha256=s) for n, s in jetzt['dateien'].items()])))
    jobs = [dict(datei=n, nr=n[:2], gefraest=dict(zeit=iso(gelaufen[n][0]), aktuell=summe(gelaufen[n][1] / n) == jetzt['dateien'][n], ergebnis='') if n in gelaufen else None) for n in NAMEN]
    ST._urteil.clear()
    R._blatt.clear()
    return dict(id=MID, titel='Teller', erstellt=jetzt['erstellt'], quelle=jetzt['quelle'], fassung=dict(nr=len(l), quelle=jetzt['quelle']), jobs=jobs)


def dran(m):
    ST.alles(m)
    q = R.beurteile('/api/mappen', [m])[0]
    F._merk['/api/mappen'] = dict(d=[q], t=time.time())
    s = R.lage(q)
    return (s['dran'] or {}).get('datei', '')[:2] or None, [k[:2] for k, x in s['jobs'].items() if x['z'] == 'fertig'], bool(s['frage']), q


drei = lambda o, *ab: {n: (ab[i], o) for i, n in enumerate(NAMEN[:3])}
a = fassung(1, (100, 70))
ist('eine Fassung: 04 kommt dran', dran(auftrag([(a, 300)], drei(a, 200, 190, 180)))[:3] == ('04', ['01', '02', '03'], False))
b = fassung(2, (100, 70), mehr=dict(neu=1))
ist('neue Fassung, dieselben Dateien, dieselbe Stelle: es geht weiter', dran(auftrag([(a, 300), (b, 100)], drei(a, 200, 190, 180)))[:3] == ('04', ['01', '02', '03'], False))

# ---- moved: the same files, only the sheet is different
def verschoben(nr, dx, dy, mehr=None):
    o = fassung(nr, (100, 70), versatz=(dx, dy), mehr=mehr)
    d = json.loads((o / 'einrichten.json').read_text())
    for n in NAMEN:
        e = d['dateien'][n]['stock_ecke']
        d['dateien'][n]['stock_ecke'] = [e[0] - dx, e[1] - (dy if n != NAMEN[0] else -dy)]
    (o / 'einrichten.json').write_text(json.dumps(d))
    return o


v = verschoben(3, -10, -32, dict(von_vorn=True, verlegt=dict(x=-10, y=-32, von='teller-v2')))
m = auftrag([(a, 300), (b, 100), (v, 5)], drei(a, 200, 190, 180))
ist('im Brett verschoben: alles von vorn', dran(m)[:3] == ('01', [], False), dran(m)[:3])
R.sage(m, 'weiter')
ist('auch wenn einer „Doch nicht“ oder „gleiches Brett“ sagt', dran(m)[:3] == ('01', [], False), dran(m)[:3])
ist('der Lauf bleibt unter „früher“ stehen', dran(m)[3]['jobs'][0]['frueher']['gefraest']['woanders'] is True)
ist('das weiß auch eine Fassung, die nichts davon sagt', dran(auftrag([(a, 300), (verschoben(4, 0, 20), 5)], drei(a, 200, 190, 180)))[:3] == ('01', [], False))
ist('und ein Brett, das nur ein paar Zehntel anders gemessen ist, bleibt dasselbe', dran(auftrag([(a, 300), (verschoben(4, .4, .3), 5)], drei(a, 200, 190, 180)))[:3] == ('04', ['01', '02', '03'], False))
m = auftrag([(a, 300), (v, 60)], {**drei(a, 200, 190, 180), NAMEN[0]: (30, v)})
ist('01 lief an der neuen Stelle: 02 ist dran, 02 und 03 von der alten zählen nicht', dran(m)[:3] == ('02', ['01'], False), dran(m)[:3])
# ---- and back
z = fassung(5, (100, 70))
m = auftrag([(a, 300), (v, 60), (z, 2)], drei(a, 200, 190, 180))
ist('zurück an die alte Stelle: was dort gefräst ist, zählt wieder', dran(m)[:3] == ('04', ['01', '02', '03'], False), dran(m)[:3])

RE._buchen(dict(t=round(time.time() - 200 * 60), mappe=MID, datei=NAMEN[0], nas='Projects/Teller/fraesen/teller-v1', ecke=[-26.0, 35.0], seite='B', stock=BRETT))
RE._buchen(dict(t=round(time.time() - 30 * 60), mappe=MID, datei=NAMEN[0], nas='Projects/Teller/fraesen/teller-v3', ecke=[-16.0, 3.0], seite='B', stock=BRETT))
m = auftrag([(a, 300), (v, 60), (z, 2)], {**drei(a, 200, 190, 180), NAMEN[0]: (30, v)})
ist('auch wenn 01 dazwischen an der anderen Stelle lief: das Buch weiß, dass es auch hier gefräst ist', dran(m)[:3] == ('04', ['01', '02', '03'], False), dran(m)[:3], dran(m)[3]['jobs'][0])
ABLAGE.werkstatt(RE.BUCH).unlink(missing_ok=True)
m = auftrag([(a, 300), (v, 60), (z, 2)], {**drei(a, 200, 190, 180), NAMEN[0]: (30, v)})
ist('ohne Buch: 01 gilt als ausgelassen, weiter geht es trotzdem mit 04', dran(m)[0] == '04' and '01' not in dran(m)[1], dran(m)[:3])

# ---- right afterward: the times only know minutes, and the restored version arrived in the same or the next minute after the run
for seit in (30, 29):
    m = auftrag([(a, 300), (v, 60), (z, seit)], {NAMEN[0]: (30, v)})
    ist('01 lief an der neuen Stelle, %s holt er die alte Fassung zurück: 01 ist wieder dran' % ('in derselben Minute' if seit == 30 else 'eine Minute später'), dran(m)[:2] == ('01', []), dran(m)[:3])

# ---- a run missing from the book because vibeFab had just received new sides is added later, with the position it had then
m = auftrag([(a, 300), (v, 60), (z, 20)], {**drei(a, 200, 190, 180), NAMEN[0]: (30, v)})
F._leise = lambda weg, *r: [m] if weg == '/api/mappen' else (r[1] if len(r) > 1 else None)
n = RE._nachtragen()
l = {e['datei']: e for e in RE._zeilen()}
ist('nachgetragen: 01 an der verschobenen Stelle, 03 an der alten, die Bohrung in die Opferplatte nicht', n == 2 and l[NAMEN[0]]['nas'].endswith('teller-v3') and l[NAMEN[0]]['ecke'] == [-16.0, 3.0] and l[NAMEN[0]]['seite'] == 'B' and l[NAMEN[2]]['nas'].endswith('teller-v1') and NAMEN[1] not in l, n, l)
ist('nur einmal', RE._nachtragen() == 0 and len(RE._zeilen()) == 2)
ABLAGE.werkstatt(RE.BUCH).unlink(missing_ok=True)

# ---- the position is in the file (version 4 of a figure base lay in the strip above the hole)
w = fassung(6, (180, 40))
m = auftrag([(w, 400), (a, 300), (fassung(7, (180, 40)), 5)], drei(a, 200, 190, 180))
ist('eine frühere Fassung zurückgeholt, das Teil lag dort woanders: keine Frage, von vorn', dran(m)[:3] == ('01', [], False), dran(m)[:3])
R.sage(m, 'weiter')
ist('und „gleiches Brett“ ändert daran nichts', dran(m)[0] == '01', dran(m)[:3])
R._schreib(R.MERK, {})
m = auftrag([(a, 300), (fassung(8, (100, 70), r=33), 5)], drei(a, 200, 190, 180))
ist('andere Dateien, dieselbe Stelle: er wird gefragt', dran(m)[2] and dran(m)[0] is None, dran(m)[:3])
R.sage(m, 'weiter')
ist('und „gleiches Brett“ gilt', dran(m)[:3] == ('04', ['01', '02', '03'], False), dran(m)[:3])
R._schreib(R.MERK, {})
m = auftrag([(a, 300), (fassung(9, (100, 70), r=33, nullpunkt=(100, 70)), 5)], drei(a, 200, 190, 180))
ist('ein anderer Nullpunkt, aber dieselbe Stelle im Brett: gefragt, nicht verneint', dran(m)[2], dran(m)[:3])
m = auftrag([(a, 300), (fassung(9, (103, 70), r=30, nullpunkt=(100, 70)), 5)], drei(a, 200, 190, 180))
ist('drei Millimeter daneben ist woanders', dran(m)[:3] == ('01', [], False), dran(m)[:3])

# ---- was keiner sagen kann
m = auftrag([(a, 300), (fassung(10, (180, 40)), 5)], drei(a, 200, 190, 180))
os.rename(a, a.with_name('weg'))
ist('die alten Dateien sind weg: gefragt wie bisher', dran(m)[2], dran(m)[:3])
os.rename(a.with_name('weg'), a)

# ---- ein fertiger Auftrag bleibt fertig, jedes Teil kann sein eigenes Brett gehabt haben
m = auftrag([(a, 300), (fassung(11, (180, 40)), 5)], {n: (200 - i, a) for i, n in enumerate(NAMEN)})
ist('alles gefräst: der Auftrag bleibt fertig', all(j.get('gefraest') for j in dran(m)[3]['jobs']))

# ---- a new board with a time attached: what ran afterward counts
q = fassung(12, (100, 70), mehr=dict(von_vorn=iso(195)))
ist('von_vorn mit Zeit: nur was davor lief, fällt weg', dran(auftrag([(a, 300), (q, 5)], drei(a, 200, 190, 180)))[1] == ['02', '03'])

# ---- what a run recorded takes precedence over the folder (which may have been changed since)
RE._buchen(dict(t=round(time.time() - 200 * 60), mappe=MID, datei=NAMEN[0], nas='Projects/Teller/fraesen/teller-v1', ecke=[-50.0, 35.0], seite='B', stock=BRETT))
ist('das Buch der Läufe weiß es genauer', dran(auftrag([(a, 300), (b, 100)], drei(a, 200, 190, 180)))[1] == ['02', '03'])

# ---- in the background: the first answer does not wait for large files
ABLAGE.werkstatt(RE.BUCH).unlink(missing_ok=True)
m = auftrag([(a, 300), (fassung(13, (180, 40)), 5)], drei(a, 200, 190, 180))
F._merk['/api/mappen'] = dict(d=R.beurteile('/api/mappen', [m]), t=time.time())
ist('zuerst weiß es noch keiner: gefragt', bool(R.lage(F._merk['/api/mappen']['d'][0])['frage']))
ende = time.time() + 10
while time.time() < ende and R.lage(F._merk['/api/mappen']['d'][0])['frage']:
    time.sleep(.05)
ist('gleich darauf steht es fest', (R.lage(F._merk['/api/mappen']['d'][0])['dran'] or {}).get('datei') == NAMEN[0])
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

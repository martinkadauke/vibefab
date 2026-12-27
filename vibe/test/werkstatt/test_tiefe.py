"""How deep a milling job goes into the sacrificial plate, and that none can start too deep (never more than 0.2 cm). vibemill is simulated here: NO request goes out, the real mill notices nothing. Called like probelauf.py: code in $VIBE_WORK, a COPY of the data in $BOARD_WORK_DATA."""
import os
import sys
import tempfile
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import urllib.request

urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(AssertionError('hier geht nichts ins Netz'))
import werkstatt_fraese as F
import werkstatt_fraesjob as J
import werkstatt_lage
import werkstatt_tiefe as T
import werkstatt_vibemill as V


def ist(name, a, b):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name)


def etwa(name, a, b, um=.03):
    if a is None or abs(a - b) > um:
        raise SystemExit('FEHLER %s: %r statt etwa %r' % (name, a, b))
    print('ok', name, a)


V.NAS = Path(tempfile.mkdtemp())
AB = T.ABLAGE.werkstatt('opferplatte_ab.json')
AB.unlink(missing_ok=True)          # (in the copy: what was done with the real plate does not count here)
M = '_bereit/Test_Brett'
(V.NAS / 'CNC' / M / 'makera').mkdir(parents=True)


def datei(name, tief, x0=20, y0=20, x1=260, y1=160, mehr=''):
    """a rectangle all around, this deep in the last pass"""
    runde = lambda z: 'G1 Z%.3f F300\nG1 X%g F900\nG1 Y%g\nG1 X%g\nG1 Y%g\n' % (z, x1, y1, x0, y0)
    (V.NAS / 'CNC' / M / 'makera' / name).write_text('G21\nG90\nG54\nM6 T1\nM3 S12000\nG0 Z5\nG0 X%g Y%g\n%s%s%sG0 Z5\nM5\nM30\n' % (x0, y0, runde(-1.9), runde(-tief), mehr))
    return name


eben = [[x, y, 0.0] for x in range(6, 300, 24) for y in range(6, 200, 24)]
schief = [[x, y, (x - 150) * .004] for x, y, _ in eben]          # (0.5 mm higher on the right than on the left)
stand = dict(karte=dict(zeit='2026-12-22 12:01', punkte=eben, gueltig=True), plan={}, post=[])


def startplan(name, **k):
    return dict(dict(antasten=[150.0, 90.0], versatz=[0.0, 0.0], stock=[290.0, 185.0, 3.8], stock_ecke=[0.0, 0.0], bahn=[20, 20, 260, 160], unterlage=dict(platte='MDF', dicke_mm=17.9), probleme=[],
                     hinweise=['Fräst 0,60 mm in die MDF-Opferplatte Platte 1 (dafür ist sie da)', 'Noch etwas'], text=[], pruefen=[], reihenfolge=[], z0=dict(uebernommen=False, moeglich=True)), datei=name, **k)


def ruf(art, weg, daten=None, content_type='', timeout=0, tries=0, **k):
    u = urlsplit(weg)
    if art == 'POST':
        stand['post'].append((weg, daten))
        return {}
    if u.path == '/api/opferplatte':
        return dict(karte=stand['karte'])
    if u.path == '/api/fraese/startplan':
        d = parse_qs(u.query)['datei'][0]
        return stand['plan'].get(d) or startplan(d)
    if u.path in ('/api/mappen', '/api/mappe'):
        jobs = [dict(datei=d.name, nr=n + 1, laufzeit_min=5) for n, d in enumerate(sorted((V.NAS / 'CNC' / M / 'makera').glob('*.nc')))]
        return [dict(id=M, titel='Test', jobs=jobs, bits=[], dateien=len(jobs))] if u.path == '/api/mappen' else dict(id=M, titel='Test', dateien=jobs, bits=[])
    if u.path == '/api/status':
        return dict(verbindung=dict(verbindung='verbunden', frisch=True, zustand='Bereit'), lauf=dict(status='frei'), ha=dict(steckdose_an=True))
    return {}


V._call = ruf
J.R.halt = lambda *a, **k: None          # (this is about depth: each file on its own. Which job is next is checked by test_reihenfolge.py)
werkstatt_lage.merk(**werkstatt_lage.LEER)          # (in the copy: whether the mill currently knows where it stands does not count here)


def mit(punkte, gueltig=True):
    stand['karte'] = dict(zeit='2026-12-22 12:01', punkte=punkte, gueltig=gueltig)
    F._merk.clear()


# ---------------------------------------------------------------- die Rechnung
a = datei('01_durch.nc', 4.4)
p = T.pruefe(M, a, startplan(a))
etwa('ebene Platte: so tief wie die Datei', p['bis'], .6)
ist('überall durch', (p['haut'], p['karte']), (0.0, True))
mit(schief)
p = T.pruefe(M, a, startplan(a))
etwa('rechts höher: dort tiefer', p['bis'], .6 + 110 * .004)
etwa('links flacher', p['von'], .6 - 130 * .004)
p = T.pruefe(M, a, startplan(a, antasten=[270.0, 90.0]))
etwa('rechts angetastet: am tiefsten rechts', p['bis'], .6 - 10 * .004)
ist('dann bleibt links eine Haut', (p['haut'] > .3, p['wo'][-5:], round(p['dick'], 1)), (True, 'links', .4))
etwa('der erste Job hat woanders angetastet', T.pruefe(M, a, startplan(a, antasten=[270.0, 90.0]), [150.0, 90.0])['bis'], .6 + 110 * .004)
etwa('das Brett liegt versetzt', T.pruefe(M, a, startplan(a, versatz=[20.0, 0.0]))['bis'], .6 + 110 * .004)
p = T.pruefe(M, a, startplan(a, brettcheck=dict(punkte=[])))
ist('folgt die Datei dem Brett, zählt die Platte nicht', (p['bis'], p['karte']), (.6, True))
ist('auf dem schwarzen Bett keine Frage', T.pruefe(M, a, startplan(a, unterlage=None)), None)
h = datei('02_haut.nc', 3.4)
p = T.pruefe(M, h, startplan(h))
etwa('eine Haut soll bleiben, rechts reicht es bis', p['bis'] if p else None, .04)
ist('und fehlt dann nicht als Fehler', p['haut'], 0.0)
o = datei('03_oben.nc', 1.9)
ist('ein flacher Job kommt nie hin', T.pruefe(M, o, startplan(o)), None)
mit(schief, False)
p = T.pruefe(M, a, startplan(a))
ist('nicht vermessen: nur die Datei zählt', (p['bis'], p['karte']), (.6, False))
mit(schief)
b = datei('04_bohren.nc', 1.9, mehr='G0 Z5\nG0 X250 Y150\nG1 Z-5.6 F200\n')
etwa('auch ein einzelnes Loch', T.pruefe(M, b, startplan(b))['bis'], 1.8 + 100 * .004)
p = T.pruefe(M, 'gibt_es_nicht.nc', startplan('gibt_es_nicht.nc'))
ist('ohne Datei lieber zu viel als zu wenig', (p['bis'] >= .6 + 110 * .004, p['bis'] < 1.4), (True, True))

# ---------------------------------------------------------------- der Start
t = datei('05_zu_tief.nc', 5.4)          # (1.6 mm per the file: only the plate turns it into 2.04)
mit(schief)
frag = lambda d, **w: J.plan(M, d, dict(w))
r = frag(a)
ist('der gute Job darf', r['z'], 'bereit')
ist('und sagt, wie tief er geht', r['fakten'][0]['k'], 'geht bis etwa 1,1 mm hinein')
ist('ohne den alten Satz', r['hinweise'], ['Noch etwas.'])
r = frag(t)
ist('zu tief: gesperrt, und kein Knopf daran vorbei', (r['z'], [g['hilfe'] for g in r['gruende']], 'plan' in r), ('sperre', [[]], False))
ist('mit Zahl', r['gruende'][0]['text'], 'Dieser Job ginge bis 2,1 mm in die Opferplatte. Mehr als 2 mm sind gesperrt.')
ist('keine Antwort hilft', [frag(t, **w)['z'] for w in (dict(neu_antasten=True), dict(z0_trotz=True, liegt=True), dict(lage_ok=True), dict(neu_messen=True, karte=True))], ['sperre'] * 4)
mit(eben)
ist('auf ebener Platte darf derselbe', (frag(t)['z'], frag(t)['fakten'][0]['k']), ('bereit', 'geht bis etwa 1,6 mm hinein'))
mit(schief)
stand['plan'][a] = startplan(a, antasten=[270.0, 90.0])
r = frag(a)
ist('eine Haut wird gesagt', (r['z'], r['hinweise'][0].startswith('An etwa '), r['hinweise'][0].endswith('bis 0,4 mm, am dicksten links.') or r['hinweise'][0]), ('bereit', True, True))
mit(schief, False)
stand['plan'].clear()
ist('nicht vermessen: er weiß es', frag(a)['hinweise'][0], 'Die Opferplatte ist nicht vermessen. Die Tiefe kann darum abweichen.')
stand['plan'][t] = startplan(t, probleme=['Diese Datei braucht das schwarze Bett ohne Opferplatte: MDF abnehmen, dann Mehr → 🛏 Unterlage → ⬛ Bett'])
ist('falsche Unterlage: erst diese Frage', frag(t)['z'], 'frage')
ist('gestartet wurde nichts', stand['post'], [])

# ---------------------------------------------------------------- unscrewed: what was measured before no longer applies (the three screws were removed)
import time
import werkstatt_cam as C
import werkstatt_fahren as FA

mit(schief)
stand['plan'].clear()
plan = dict(unterlage='platte', operationen=[dict(art='freischneiden')])
ist('vorher gilt sie', (T.pruefe(M, a, startplan(a))['karte'], FA._karte(False)['gueltig'], len(C._mdf(plan)['punkte'])), (True, True, len(schief)))
AB.write_text('{"t": %r}' % (time.mktime(time.strptime('2026-12-22 14:34', '%Y-%m-%d %H:%M'))))
C.karte_weg()
ist('losgeschraubt: überall ungültig, auch wenn vibemill sie noch gelten lässt', (T.pruefe(M, a, startplan(a))['karte'], FA._karte(False)['gueltig'], C._mdf(plan)), (False, False, None))
ist('und der Start sagt es', frag(a)['hinweise'][0], 'Die Opferplatte ist nicht vermessen. Die Tiefe kann darum abweichen.')
stand['karte']['zeit'] = '2026-12-22 15:20'
F._merk.clear()
ist('neu gemessen: gilt wieder', (T.pruefe(M, a, startplan(a))['karte'], FA._karte(False)['gueltig'], len(C._mdf(plan)['punkte'])), (True, True, len(schief)))
FA.tat('unterlage', dict(ja=True, platte=True))
stand['karte']['zeit'] = time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() - 120))
F._merk.clear()
ist('neu aufgelegt: wieder ungültig', T.gilt(stand['karte']), False)
stand['karte']['zeit'] = time.strftime('%Y-%m-%d %H:%M')
ist('danach gemessen: gilt', T.gilt(stand['karte']), True)
ist('nur die Unterlage ging an vibemill', stand['post'], [('/api/unterlage', dict(platte=True))])
print('\nalles gut')

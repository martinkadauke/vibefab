"""What a job is made from, what it lies on, and whether anything collides (werkstatt_aufbau, aufbau_weg). Computed for real, with invented toolpaths and pieces; vibemill and the
NAS are simulated, NO request goes out. Usage like probelauf.py: code in $VIBE_WORK, a COPY of the data in $BOARD_WORK_DATA."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import urllib.request

urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(AssertionError('hier geht nichts ins Netz'))
import werkstatt_aufbau as A
import werkstatt_bestand as B
import werkstatt_fraese as F
import werkstatt_opferstueck as O
import werkstatt_vibemill as V
import werkstatt_tiefe
werkstatt_tiefe.ab = lambda: 0.0          # (when the real plate was unscrewed is recorded in the copy)

FLACH, KURZ = dict(d=3.175, l=12, typ='flach', name='Spiral-O 3,175 × 12'), dict(d=3.175, l=3, typ='flach', name='Spiral-O 1 × 3')
T = Path(tempfile.mkdtemp())


def ist(name, a, b):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name)


def nc(name, *zeilen, laser=False):
    p = T / name
    p.parent.mkdir(parents=True, exist_ok=True)
    kopf = ['G21', 'G90', 'G94', 'G17', 'G54'] + (['M321', 'G0 X0 Y0 S0', 'G0 Z0.000 S0', 'M3'] if laser else ['T1 M6', 'M3 S10000', 'G0 Z4.000'])
    p.write_text('\n'.join(kopf + list(zeilen) + (['M5', 'M322'] if laser else ['M5']) + ['G0 Z15.000', 'G28', 'M30', '']), encoding='utf-8')
    return str(p)


def rechne(**k):
    d = dict(code=os.environ.get('VIBEMILL_CODE', '/vibemill'), platten={'P': dict(h=17.9, umriss=[[-15, -15], [290, -15], [290, 200], [-15, 200]], taster=[280, 196, 6.6, 21.4])}, stock=[100, 60], stuecke={}, dateien=[])
    d.update(k)
    r = subprocess.run([A.PY, '-B', str(Path(A.__file__).with_name('aufbau_weg.py'))], input=json.dumps(d), capture_output=True, text=True, timeout=120)
    if r.returncode:
        raise SystemExit('FEHLER: ' + r.stderr[-600:])
    return json.loads(r.stdout)


def job(pfad, stifte=(), dick=10.0, bit=FLACH, versatz=(0, 0)):
    return dict(pfad=pfad, name=Path(pfad).name, versatz=list(versatz), ecke=[0, 0], seite='', T=dick, werkzeuge={'1': A._schichten(bit), '8888': A.MODUL}, stifte={'P': [dict(name=n, x=x, y=y, d=4.0, oben=o) for n, x, y, o in stifte]})


# ---------------------------------------------------------------- the tool against what stands there
durch = nc('durch.nc', 'G0 X10 Y10', 'G1 Z-10.3 F300', 'G1 X90 Y10 F800', 'G1 X90 Y50', 'G1 X10 Y50', 'G1 X10 Y10', 'G0 Z4')
# the cutter runs along x = 90; a pin's flank is at x - 2. 90 + 1.59 + 2 = 93.59 touches
r = rechne(dateien=[job(durch, [('A1', 93.0, 30, 9), ('A2', 100.0, 30, 9)])])['dateien']['durch.nc']['platten']['P']
ist('der Fräser trifft den Stift, der im Weg steht, und nur den', [(q['was'], q['womit']) for q in r['stoesst']], [('Stift A1', 'Der Fräser')])
r = rechne(dateien=[job(durch, [('A1', 94.4, 30, 9)])])['dateien']['durch.nc']['platten']['P']
ist('0,8 mm daneben ist frei', (r['stoesst'], round(r['luft'], 1)), ([], .8))
r = rechne(dateien=[job(durch, [('A1', 93.0, 30, 0)])])['dateien']['durch.nc']['platten']['P']
ist('ein versenkter Stift ist nah, sobald die Bahn in die Platte geht', [q['was'] for q in r['stoesst']], ['Stift A1'])
oben = nc('oben.nc', 'G0 X10 Y30', 'G1 Z-0.5 F300', 'G1 X90 Y30 F800', 'G0 Z4')
r = rechne(dateien=[job(oben, [('P3', 50, 30, 9)])])['dateien']['oben.nc']['platten']['P']
ist('ein Stift im Brett bleibt unter einer flachen Bahn unberührt', r['stoesst'], [])
tasche = nc('tasche.nc', 'G0 X10 Y30', 'G1 Z-3 F300', 'G1 X90 Y30 F800', 'G0 Z4')
r = rechne(dateien=[job(tasche, [('P3', 50, 30, 9)])])['dateien']['tasche.nc']['platten']['P']
ist('eine Tasche darüber trifft ihn', [(q['was'], q['um'] > 0) for q in r['stoesst']], [('Stift P3', True)])
# the nut: 8.15 in radius, 22.5 above the tip. A long pin beside a deep cut
tief = nc('tief.nc', 'G0 X10 Y10', 'G1 Z-24 F300', 'G1 X90 Y10 F800', 'G0 Z4')
r = rechne(dateien=[job(tief, [('A1', 50, 18, 25)], dick=24.0)])['dateien']['tief.nc']['platten']['P']
ist('die Spannmutter stößt an, wo der Fräser noch vorbeikommt', [q['womit'] for q in r['stoesst']], ['Die Spannmutter'])
# the module hangs 5 mm over the wood: a pin of 9 mm beside a board of 3.8 stands 5.2 high
brennt = nc('brennt.nc', 'G0 X20 Y20 S0', 'G1 X60 Y20 F800 S1.000', 'G0 X60 Y20 S0', laser=True)
r = rechne(dateien=[job(brennt, [('A1', 75, 20, 9)], dick=3.8)])['dateien']['brennt.nc']['platten']['P']
ist('das Lasermodul trifft einen Stift neben einem dünnen Brett', [q['womit'] for q in r['stoesst']], ['Das Lasermodul'])
r = rechne(dateien=[job(brennt, [('A1', 75, 20, 9)], dick=6.0)])['dateien']['brennt.nc']['platten']['P']
ist('neben einem dickeren geht es drüber', r['stoesst'], [])
taster = nc('taster.nc', 'G0 X10 Y10', 'G1 Z-10.3 F300', 'G1 X90 Y10 F800', 'G0 Z4')
r = rechne(dateien=[job(taster, versatz=(185, 180))])['dateien']['taster.nc']['platten']['P']
ist('nie an den Werkzeugtaster', [q['was'] for q in r['stoesst']], ['Werkzeugtaster'])
r = rechne(dateien=[job(taster, versatz=(230, 60))])['dateien']['taster.nc']['platten']['P']
ist('ein Schnitt neben der Platte wird gesehen', (r['bett']['tief'], r['bett']['an'], r['bett']['x']), (.3, False, 90.0))

# ---------------------------------------------------------------- out of which piece
form = lambda l, b, *m: dict(form=dict(form='platte', l=l, b=b, h=10, umriss=[], merkmale=list(m)))
loch = lambda x, y, d=8: dict(art='loch', x=x, y=y, d=d, tiefe=0)
s = rechne(dateien=[job(durch)], stuecke=dict(genau=form(100, 60), weg=form(100, 60, loch(4, 4, 4)), drin=form(100, 60, loch(50, 30)), gross=form(300, 200, loch(50, 30)), quer=form(60, 100), klein=form(90, 60)))['stuecke']
ist('das genaue Maß passt', (s['genau']['geht'], s['genau']['dreh']), (True, 0))
ist('ein Loch in der Ecke stört nicht, dort bleibt nichts vom Teil', s['weg']['geht'], True)
ist('ein Loch mitten im Teil schon', s['drin']['geht'], False)
ist('aus einem großen Brett kommt es aus einer Ecke ohne Loch', (s['gross']['geht'], s['gross']['ecke'] in ('vr', 'hl', 'hr')), (True, True))
ist('quer geht auch', (s['quer']['geht'], s['quer']['dreh'] in (90, 270)), (True, True))
ist('zu klein ist zu klein', s['klein'], None)

# ---------------------------------------------------------------- the whole, for a user's order
MAPPE = '_bereit/Test_Brett'
V.NAS = T / 'nas'
o = V.NAS / 'CNC' / MAPPE
(o / 'makera').mkdir(parents=True)
for n in ('durch.nc',):
    (o / 'makera' / ('01_' + n)).write_text((T / n).read_text())
(o / 'einrichten.json').write_text(json.dumps(dict(dateien={'01_durch.nc': dict(stock=[100, 60, 10], origin='Anchor 1, Versatz X 10 / Y 10', halten='Brett rechts an A1 und A2, hinten an A3')})), encoding='utf-8')
gefraest = {}
mappen = lambda: [dict(id=MAPPE, titel='Test – Brett', projekt='Test', werkstueck='Brett', material='Eiche 100 × 60 × 10 mm, auf MDF', bits=[dict(t=1, name='Makera Spiral-O 3,175 × 12 für Metall')], jobs=[dict(datei='01_durch.nc', gefraest=gefraest.get('01'), ablauf=[dict(art='fraeser', T=1)])]),
                  dict(id='_bereit/Anderer', titel='Anderer', projekt='Test', werkstueck='Anderer', material='Eiche', bits=[], jobs=[dict(datei='01_x.nc')])]
vm = {'/api/mappen': mappen, '/api/bits': lambda: [dict(name='Makera Spiral-O 3,175 × 12 für Metall', d=3.175, l=12, typ='flach')], '/api/unterlage': lambda: dict(platte='Testplatte', id='T1'), '/api/opferplatte': lambda: {}}
F._leise = lambda weg, *a: (vm.get(weg) or (lambda: a[1] if len(a) > 1 else None))()
d = B._lies()
d['dinge'], d['opfer_da'] = [], True
B._schreib(d)
A.DATEI.unlink(missing_ok=True)


def stueck(art, name, form, **k):
    t = B.speichern(None, art, dict(name=name, menge=1))
    return B.aendern(t['id'], entwurf=False, form=dict(dict(form='platte', d=0, wand=0, umriss=[], merkmale=[]), **form), **k)


stift = lambda n, x, y: dict(art='loch', seite='oben', ecke='', x=x, y=y, d=4.0, l=0, b=0, winkel=0, tiefe=11, text=n, sicher=True)
platte = stueck('opferstueck', 'Testplatte', dict(l=300, b=200, h=17.9, merkmale=[stift('A1', 112, 25), stift('A2', 112, 60), stift('A3', 50, 72)]), material='MDF', unter='opferplatte', vibemill='Testplatte', ecke=[0, 0])
schmal = stueck('opferstueck', 'Schraubstock', dict(l=60, b=40, h=30), material='Stahl', unter='schraubstock', ecke=[0, 0])
eiche, dick, buche = stueck('werkstueck', 'Eiche', dict(l=100, b=60, h=10), material='Eiche'), stueck('werkstueck', 'Eiche dick', dict(l=300, b=200, h=14), material='Eiche'), stueck('werkstueck', 'Buche', dict(l=100, b=60, h=10), material='Buche')


def fertig():
    for _ in range(80):
        s = A.stand(MAPPE)
        if not s['rechnet']:
            return s
        time.sleep(.25)
    raise SystemExit('FEHLER: rechnet ewig')


s = fertig()
ist('was gebraucht wird', s['braucht'], 'Eiche · 100 × 60 × 10 mm')
ist('das passende Brett zuerst, dann das dickere, das andere Holz nie', [(x['name'], x['z']) for x in s['werk']], [('Eiche', 'gut'), ('Eiche dick', 'geht'), ('Buche', 'schlecht')])
ist('warum das dickere erst zu machen ist', [g[1] for g in s['werk'][1]['gruende'] if g[0] == 'geht'], ['4 mm zu dick, erst abplanen', 'Erst auf 100 × 60 mm zusägen'])
u = {x['name']: x for x in s['unter']}
ist('die Platte trägt es und hat die Stiftlöcher', [g[1] for g in u['Testplatte']['gruende']][:3], ['Liegt auf der Fräse', 'Groß genug', 'Stiftlöcher sind da: A1, A2, A3'])
ist('der Schraubstock nicht: zu klein, und der Schnitt ginge hinein', (u['Schraubstock']['z'], 'Der Job schneidet hinein' in [g[1] for g in u['Schraubstock']['gruende']]), ('schlecht', True))
k = A.kurz(MAPPE)
ist('eine Zeile je Stück auf der Seite des Auftrags', (k['werk']['text'], k['unter']['text'].split(', ')[0]), ('100 × 60 × 10 mm, genau das Maß', 'Noch abtasten'))

A.tat('waehle', dict(mappe=MAPPE, art='werk', id=dick['id']))
ist('sein Brett steht vorn', fertig()['werk'][0]['name'], 'Eiche dick')
ist('und unter dem, was er bereitlegt', A.gewaehlt(MAPPE)['name'], 'Eiche dick')
A.tat('waehle', dict(mappe=MAPPE, art='werk', id=dick['id']))
ist('noch einmal getippt: wieder das beste', fertig()['werk'][0]['name'], 'Eiche')
A.tat('waehle', dict(mappe='_bereit/Anderer', art='werk', id=eiche['id']))
ist('ein vergebenes Brett ist nicht mehr frei', [g[1] for g in next(x for x in fertig()['werk'] if x['name'] == 'Eiche')['gruende'] if g[0] == 'geht'], ['Schon für Anderer'])

ist('ein Loch ohne Bahn dazu sieht er sich selbst an', [g[1] for g in A._holz(dict(material='Eiche', name='x', form=dict(form='platte', l=100, b=60, h=10, merkmale=[loch(50, 30)])), dict(stock=[100, 60, 10], material='Eiche'), None, '')[1] if g[0] == 'geht'], ['Loch im Brett, bitte selbst ansehen'])
ist('nichts zu tun vor dem Start', A.vorher(MAPPE, '01_durch.nc'), ([], ''))
B.aendern(platte['id'], form=dict(B.finde(platte['id'])['form'], merkmale=[stift('A1', 112, 25), stift('A2', 112, 60), stift('A3', 50, 72)]))
(o / 'makera' / '01_durch.nc').write_text((T / 'durch.nc').read_text().replace('X90', 'X98'))
fertig()
ist('geht die Bahn an den Stiften vorbei, sind sie vorher zu ziehen', A.vorher(MAPPE, '01_durch.nc'), (['Stift A1 und Stift A2 ziehen, sonst stößt der Fräser an'], ''))
(o / 'einrichten.json').write_text(json.dumps(dict(dateien={'01_durch.nc': dict(stock=[100, 60, 10], origin='Anchor 1, Versatz X 10 / Y 10', halten='auf Stifte A3 stecken')})), encoding='utf-8')
B.aendern(platte['id'], form=dict(B.finde(platte['id'])['form'], merkmale=[stift('A3', 60, 20)]))
fertig()
ist('ein Stift im Brett unter der Bahn sperrt den Start', A.vorher(MAPPE, '01_durch.nc')[1].split(':')[0], 'Stift A3 wird angefräst')
print('alles gut')

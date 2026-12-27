"""What is left of the board stays a workpiece: same name, exact cutouts. Uses a simulated vibemill, real G-code and the real computation (here instead of on the compute server). pytest.sh test_rest.py"""
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
NAS = Path(tempfile.mkdtemp(prefix='rest_'))
os.environ['VIBE_NAS'] = os.environ['VIBEMILL_NAS'] = str(NAS)
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import kontur as K
import werkstatt_aufbau as AU
import werkstatt_bestand as B
import werkstatt_fraese as F
import werkstatt_opferstueck as OP
import werkstatt_rest as RE
import werkstatt_vibemill as V
import werkstatt_werkstueck as WS

V.VIBEMILL, V.NAS = 'http://127.0.0.1:9', NAS
PY = os.environ.get('BOARD_CAD_PYTHON', '/opt/boardcad/bin/python')
D = lambda t: time.strftime('%d.%m.%Y %H:%M', time.localtime(t))
B.DATEI.write_text('{}', encoding='utf-8')          # (the copy: an empty stock)
RE._merk('x', z='weg'), RE._zurueck('x')
WS.nachziehen, WS._render = (lambda: None), (lambda i: None)


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


def nc(teile, T, d=3.175, stege=True):
    """Cut out rectangles with rounded corners, in layers, lifted at the bottom by two tabs"""
    r, z = d / 2, ['T1 M6', 'G21', 'G90', 'G54', 'M3 S10000', 'G0 Z10']
    for x, y, l, b in teile:
        x0, y0, x1, y1 = x - r, y - r, x + l + r, y + b + r
        P = [(x0, y), (x0, y + b)] + [(x - r * math.cos(w), y + b + r * math.sin(w)) for w in [i * math.pi / 40 for i in range(1, 20)]] + [(x, y1), (x + l, y1)] + [(x + l + r * math.sin(w), y + b + r * math.cos(w)) for w in [i * math.pi / 40 for i in range(1, 20)]] + \
            [(x1, y + b), (x1, y)] + [(x + l + r * math.cos(w), y - r * math.sin(w)) for w in [i * math.pi / 40 for i in range(1, 20)]] + [(x + l, y0), (x, y0)] + [(x - r * math.sin(w), y - r * math.cos(w)) for w in [i * math.pi / 40 for i in range(1, 20)]] + [(x0, y)]
        z += ['G0 X%.3f Y%.3f' % P[0], 'G0 Z1']
        for t in [q * 2.0 for q in range(1, int(T / 2) + 1)] + [T + .3]:
            z.append('G1 Z%.3f F300' % -t)
            for a, c in zip(P, P[1:]):
                lang = math.hypot(c[0] - a[0], c[1] - a[1])
                if stege and t > T - 4 and lang > 20 and abs(a[0] - c[0]) < 1e-6:          # (a tab 8 wide in the middle of the short sides)
                    m, s = (a[1] + c[1]) / 2, 1 if c[1] > a[1] else -1
                    z += ['G1 X%.3f Y%.3f F900' % (a[0], m - 4 * s), 'G1 Z%.3f' % -(T - 4), 'G1 X%.3f Y%.3f' % (a[0], m + 4 * s), 'G1 Z%.3f' % -t]
                z.append('G1 X%.3f Y%.3f F900' % c)
        z.append('G0 Z10')
    return '\n'.join(z + ['M5', 'M30']) + '\n'


def auftrag(name, teile, stock, material, v=1):
    o = NAS / 'Projects' / 'Kiste' / 'fraesen' / ('%s-v%d' % (name.lower(), v))
    o.mkdir(parents=True, exist_ok=True)
    (o / '01_A_frei.nc').write_text(nc(teile, stock[2]), encoding='ascii')
    m = dict(id='_bereit/Kiste_%s' % name, titel='Kiste – %s' % name, projekt='Kiste', werkstueck=name, material=material, erstellt=D(time.time() - 300), fassung=dict(nr=v, quelle='//WERKSERVER/Documents/Projects/Kiste/fraesen/%s' % o.name),
             bits=[dict(t=1, name='Spiral-O', d=3.175, l=12, typ='flach')], jobs=[dict(nr=1, datei='01_A_frei.nc', titel='Freischneiden')])
    BLATT[m['id']] = [dict(datei='01_A_frei.nc', stock=stock, ecke=[0, 0], versatz=[0, 0], halten='', seite='A_oben', vorher=[])]
    return m


BLATT, MAPPEN, STATUS, WAHL = {}, [], dict(lauf={}), {}
OP.blaetter = lambda mid: BLATT[mid]
F._leise = lambda weg, alter=0, sonst=None, *a: MAPPEN if weg == '/api/mappen' else STATUS if weg == '/api/status' else sonst
AU.gewaehlt = lambda mid: B.finde(WAHL[mid]) if WAHL.get(mid) else None
AU._weg = lambda m: (None, False)
rechnungen = []


def hier(m):          # (the same computation, without the compute server)
    ein = RE._eingabe(m)
    e = dict(ein, code=os.environ.get('VIBEMILL_CODE') or '/vibemill', dateien=[dict(q, pfad=str(NAS) + q['pfad'][4:]) for q in ein['dateien']])
    r = subprocess.run([PY, '-B', os.environ['VIBE_WORK'] + '/rest_form.py'], input=json.dumps(e), capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise SystemExit(r.stderr[-1500:])
    o = RE._ort(ein)
    o.parent.mkdir(parents=True, exist_ok=True)
    o.write_text(r.stdout, encoding='utf-8')
    rechnungen.append(m['id'])
    return json.loads(r.stdout)


RE.rechne = hier


def laufen(m):
    j = m['jobs'][0]
    STATUS['lauf'] = dict(mappe=m['id'], datei=j['datei'], status='laeuft')
    RE._notiere()
    STATUS['lauf'] = dict(mappe=m['id'], datei=j['datei'], status='fertig')
    RE._notiere(), RE._notiere()
    j['gefraest'] = dict(zeit=time.strftime('%Y-%m-%d %H:%M'), aktuell=True)


RE.ABLAGE.werkstatt(RE.BUCH).unlink(missing_ok=True)          # (what the real server milled today is in the copy)

# ---- a board nobody has recorded
m1 = auftrag('Boden', [(20, 20, 60, 40)], [200.0, 120.0, 12.0], 'Eiche geölt 200 × 120 × 12 mm')
MAPPEN.append(m1)
ist('vor dem Fräsen keine Frage', RE.kurz(m1['id']), None)
laufen(m1)
ist('der Lauf steht im Buch, einmal, mit seinem Ordner', [(e['datei'], e['nas']) for e in RE._zeilen()], [('01_A_frei.nc', 'Projects/Kiste/fraesen/boden-v1')])
ist('fertig, noch nicht gerechnet', (RE.fertig(m1), RE.kurz(m1['id'])), (True, dict(z='rechnet')))
a = RE.rechne(RE._naechste())
z = [q for q in a['merkmale'] if q['art'] == 'kontur']
soll = 60 * 40 + 2 * 3.175 * 100 + math.pi * 3.175 ** 2
ist('ein Ausschnitt, durch, auch wo die Stege stehen', (a['teile'], len(z), z[0]['tiefe'], abs(abs(K.flaeche(z[0]['zug'])) - soll) < 1.5), (1, 1, 0, True))
ist('als acht Stücke: vier Geraden, vier Bögen', len(z[0]['zug']) <= 10)
k = RE.kurz(m1['id'])
ist('jetzt fragt er', (k['z'], k['text'], len(k['form']['merkmale'])), ('frage', 'Größtes freies Stück 116 × 120 mm', 1))
ist('und ohne Bestand ändert er nichts von selbst', (RE._naechste(), B.liste('werkstueck')), (None, []))
k = RE.tat('behalten', dict(mappe=m1['id']))['rest']
t = B.finde(k['id'])
ist('behalten: steht im Bestand', (k['z'], t['name'], t['nr'], t['material'], k['text']), ('da', 'Eiche-Brett 1', 'EI1', 'Eiche geölt', '200 × 120 × 12 mm, 1 Ausschnitt'))
ist('mit Geschichte', [g['text'] for g in t['geschichte']], ['Kiste – Boden herausgefräst'])
RE.tat('zurueck', dict(mappe=m1['id']))
ist('zurückgenommen', (B.liste('werkstueck'), RE.kurz(m1['id'])['z']), ([], 'frage'))
RE.tat('weg', dict(mappe=m1['id']))
ist('weggeworfen', (RE.kurz(m1['id']), B.liste('werkstueck')), (dict(z='weg'), []))
RE.tat('zurueck', dict(mappe=m1['id']))
t = B.finde(RE.tat('behalten', dict(mappe=m1['id']))['rest']['id'])
ist('jede Nummer gibt es nur einmal', t['name'], 'Eiche-Brett 2')

# ---- the next order from the same board, placed flipped and rotated: it stays number 2
alt = K.kasten(t['form']['merkmale'][0]['zug'])
da = K.drehen(K.spiegeln(t['form']['merkmale'][0]['zug'], 120), 180, 200, 120)          # (this is how the old hole looks now)
x0, y0, x1, y1 = K.kasten(da)
m2 = auftrag('Deckel', [(20, 30, 50, 50)], [200.0, 120.0, 12.0], 'Eiche')
(NAS / 'Projects/Kiste/fraesen/deckel-v1/einrichten.json').write_text(json.dumps(dict(dateien={'01_A_frei.nc': dict(stock_loecher=[[x0, y0, x1 - x0, y1 - y0]])})), encoding='utf-8')
MAPPEN.append(m2)
WAHL[m2['id']] = t['id']
laufen(m2)
RE.rechne(RE._naechste())
ist('aus dem Bestand: er trägt es von selbst nach', (RE._naechste(), RE.kurz(m2['id'])['z']), (None, 'da'))
n = B.finde(t['id'])
ist('gleiche Kennung, gleicher Name, zwei Ausschnitte', (n['id'], n['name'], n['nr'], len(n['form']['merkmale']), len(n['geschichte'])), (t['id'], 'Eiche-Brett 2', 'EI2', 2, 2))
neu = K.kasten(n['form']['merkmale'][1]['zug'])
ist('der neue sitzt da, wo er im Holz wirklich ist (gewendet und gedreht zurückgerechnet)', [round(v, 1) for v in neu], [round(v, 1) for v in (200 - 70 - 3.175, 30 - 3.175, 200 - 20 + 3.175, 80 + 3.175)])
ist('der alte unverändert', K.kasten(n['form']['merkmale'][0]['zug']), alt)
RE.tat('zurueck', dict(mappe=m2['id']))
ist('auch das geht zurück', len(B.finde(t['id'])['form']['merkmale']), 1)

# ---- three identical boards: one is used, the others remain
i = B.ablegen([dict(id='', gruppe='werkstueck', name='Massaranduba-Bretter', material='Massaranduba', menge=3)])
ist('drei Bretter sind drei Stücke', [B.finde(x)['name'] for x in i], ['Massaranduba-Brett 1', 'Massaranduba-Brett 2', 'Massaranduba-Brett 3'])
ist('mit Kurzzeichen zum Draufschreiben', [B.finde(x)['nr'] for x in i], ['MA1', 'MA2', 'MA3'])
ist('gefunden am Zeichen und am Namen', (B.finde('ma2')['id'], B.finde('Massaranduba-Brett 3')['id']), (i[1], i[2]))
B.speichern(i[0], 'werkstueck', dict(name='Omas Brett'))
ist('sein eigener Name bleibt seiner', (B.aendern(i[0], notiz='x')['name'], B.speichern(i[0], 'werkstueck', dict(name=''))['name']), ('Omas Brett', 'Massaranduba-Brett 1'))
ist('Platten heißen Platte, Mahagoni und Massaranduba verwechselt keiner', [B.nenn(B.speichern(None, 'werkstueck', dict(material=x), von_selbst=True)) for x in ('Birke Multiplex 18 mm', 'Alu', 'Mahagoni')] + [B.finde('Mahagoni-Brett 1')['nr']], ['Birke-Multiplex-Platte 1', 'Alu-Platte 1', 'Mahagoni-Brett 1', 'MAH1'])

# ---- what is not worth it is not asked about
m3 = auftrag('Rahmen', [(12, 12, 176, 96)], [200.0, 120.0, 12.0], 'Buche')
MAPPEN.append(m3)
laufen(m3)
RE.rechne(m3)
ist('nur ein Rahmen bleibt: keine Frage', RE.kurz(m3['id']), None)
subprocess.run(['rm', '-rf', str(NAS)])
print('ALLES GUT')

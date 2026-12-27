"""Do the pins still fit the holes in the board? (Once the sacrificial plate was re-mounted 3.5 mm further forward; the next relief tile would have been ruined.)
A small NAS of its own, a painted job: 01 drills four holes from below, then it is flipped and plugged onto P1 to P4. pytest.sh test_stiftprobe.py"""
import json
import os
import sys
import tempfile
from pathlib import Path
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_eingang as E
import werkstatt_fraese as F
import werkstatt_opferstueck as OP
OP.lage_alt = lambda x: False          # (here it is measured)
import werkstatt_stifte as SF

schlecht = 0


def weg():
    SF._merk.clear()
    return (SF.befund(m) or {}).get('weg')


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


t = Path(tempfile.mkdtemp())
F.V.NAS = t
os.environ['VIBEMILL_NAS'] = os.environ['VIBE_NAS'] = str(t)
o, mk = t / 'Projects' / 'Relief' / 'fraesen' / 'kachel-v1', t / 'CNC' / '_bereit' / 'Relief' / 'makera'
o.mkdir(parents=True)
mk.mkdir(parents=True)
P = dict(P1=(15.0, 18.0), P2=(229.0, 37.0), P3=(10.0, 160.0), P4=(222.0, 172.0))          # (where the pins stood when planning, from anchor 1)
E0, B = (-26.0, -15.0), 200.0


def programm(versatz=0.0):
    """the holes from below: flipped over the long edge"""
    z = ['G21', 'G90', 'T1 M6', 'M3 S10000', 'G0 Z5']
    for x, y in P.values():
        z += ['G0 X%.2f Y%.2f' % (x, 2 * E0[1] + B - y + versatz), 'G1 Z-10.5 F200', 'G0 Z5']
    (mk / '01_unten_loecher.nc').write_text('\n'.join(z + ['M5', 'M30']) + '\n', encoding='utf-8')


programm()
(mk / '03_oben.nc').write_text('G21\nG90\nT1 M6\nM3 S10000\nG0 X0 Y0\nG1 Z-1 F100\nG1 X50 F500\nM30\n', encoding='utf-8')
basis = dict(stock=[300, B, 25], stock_ecke=list(E0), origin='Anchor 1, Versatz X 0 / Y 0')
(o / 'einrichten.json').write_text(json.dumps(dict(dateien={'01_unten_loecher.nc': dict(basis, aufspannung='B_unten', halten='Klebeband'), '02_kommt_noch.nc': dict(basis, aufspannung='A_oben'), '03_oben.nc': dict(basis, aufspannung='A_oben', halten='Auf P1, P2, P3 und P4 stecken')})), encoding='utf-8')          # (02 is only computed after the measurement)
(mk.parent / 'auftrag.json').write_text(json.dumps(dict(quelle=r'\\WERKSERVER\Documents\Projects\Relief\fraesen\kachel-v1')), encoding='utf-8')
m = dict(id='_bereit/Relief', titel='Relief – Kachel', quelle='//SERVER/Documents/Projects/Relief/fraesen/kachel-v1', bits=[dict(t=1, name='x', d=4.0)], jobs=[dict(datei='01_unten_loecher.nc'), dict(datei='03_oben.nc')])


def platte(dx, dy):
    ex, ey = -14.85 + dx, -14.9 + dy
    return dict(id='p', nr='OP1', name='MDF', material='MDF', ecke=[ex, ey], form=dict(form='platte', l=305, b=214, h=18, umriss=[], merkmale=[dict(art='loch', x=x + 14.85, y=y + 14.9, d=4, tiefe=11, text=n, seite='oben', ecke='') for n, (x, y) in P.items()]))


liegt = [platte(0, 0)]
OP._mappen, OP.aktiv = lambda: [m], lambda: liegt[0]
ist('liegt die Platte wie geplant, passt alles', weg() is None and E._stifte(m) == '', weg())
vorher = E._zeichen(m)
liegt[0] = platte(0, -3.5)
ist('3,5 mm weiter vorn: es fällt auf', weg() == (0.0, -3.5), weg())
ist('und steht in einem Satz da', E._stifte(m) == 'Oben käme 3,5 mm daneben.', E._stifte(m))
ist('liegt die Platte anders, wird der Auftrag neu durchgesehen', E._zeichen(m) != vorher)
programm(3.5)
ist('sind die Löcher darauf umgerechnet, ist es gut', weg() is None, weg())
programm()
liegt[0] = platte(0.2, 0.1)
ist('ein paar Zehntel sind kein Fund', weg() is None, weg())
liegt[0] = platte(2.0, 1.0)
ist('auch schräg versetzt', weg() == (2.0, 1.0) and SF.kurz(m, True)['text'].startswith('OP1 liegt 2 mm weiter rechts und 1 mm weiter hinten als geplant.'), SF.kurz(m, True))
for j in m['jobs']:
    j['gefraest'] = dict(aktuell=True, zeit='2026-12-23 09:00')
ist('ein fertiger Auftrag meldet nichts mehr', E._stifte(m) == '')
# ---- welche Seite oben liegt, steht in jedem Auftrag anders da
S = lambda **d: OP.BL.seiten({k + '.nc': v for k, v in d.items()})
ist('mit Buchstaben', S(**{'01_B_unten': 'B_unterseite', '05_A_oben': 'A_oberseite', '06_fein': 'A'}) == {'01_B_unten.nc': 'B', '05_A_oben.nc': 'A', '06_fein.nc': 'A'})
ist('Relief: die Rückseite heißt A, die Vorderseite gar nicht', S(**{'01_rueckseite_stiftloecher': 'A_rueckseite', '04_vorne_restschruppen': '-', '05_vorne_kante': ''}) == {'01_rueckseite_stiftloecher.nc': 'A', '04_vorne_restschruppen.nc': 'B', '05_vorne_kante.nc': 'B'})
ist('nur Worte', S(**{'01_rueckseite': '', '02_vorne': ''}) == {'01_rueckseite.nc': 'B', '02_vorne.nc': 'A'})
ist('gar nichts: alles von oben', set(S(**{'01_schrauben': '', '02_decke': ''}).values()) == {'A'})
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

"""How the board lies (werkstatt_lagebild, verlegen_weg.umrisse): the drawing on the job page built from what is really there. Own small NAS, painted job. pytest.sh test_lagebild.py"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_fraese as F
import werkstatt_lagebild as LB
import werkstatt_opferstueck as OP

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


rahmen = lambda x0, y0, x1, y1, z: ['G0 X%g Y%g' % (x0, y0), 'G0 Z2', 'G1 Z%g F300' % z, 'G1 X%g F800' % x1, 'G1 Y%g' % y1, 'G1 X%g' % x0, 'G1 Y%g' % y0, 'G0 Z5']
nc = lambda *t: '\n'.join(['G21', 'G90', 'G94', 'G17', 'G54', 'M5', 'M493.2 T-1', 'T1 M6', 'G4 P3', 'M3 S10000', 'G4 P2', 'G0 Z5'] + [z for q in t for z in q] + ['M5', 'G28', 'M30']) + '\n'
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    F.V.NAS = t
    os.environ['VIBEMILL_NAS'] = os.environ['VIBE_NAS'] = str(t)
    o, mk = t / 'Projects' / 'Teller' / 'fraesen' / 'teller-v1', t / 'CNC' / '_bereit' / 'Teller' / 'makera'
    o.mkdir(parents=True)
    mk.mkdir(parents=True)
    ecke = [-10.0, 30.0]
    (mk / '01_A_grob.nc').write_text(nc(rahmen(20, 60, 80, 100, -2)), encoding='utf-8')
    (mk / '02_A_platte.nc').write_text(nc(rahmen(150, 100, 152, 102, -5)), encoding='utf-8')
    (mk / '03_A_fein.nc').write_text(nc(rahmen(30, 70, 60, 90, -3)), encoding='utf-8')
    basis = dict(stock=[260, 120, 12], stock_ecke=ecke, origin='Anchor 1, Versatz X 2 / Y 1', antaststelle=[140, 45], aufspannung='A_oben', halten='Klebeband', winkel='AB (L-Winkel abschrauben)', stock_loecher=[[180, 70, 60, 40]])
    blatt = dict(dateien={'01_A_grob.nc': basis, '02_A_platte.nc': dict(basis, stock=[300, 200, 18], stock_ecke=[-15, -15], aufspannung='A_platte', stock_loecher=[]), '03_A_fein.nc': dict(basis, halten='Passstifte A1 + A2', winkel='bleibt am L-Winkel, L-Winkel dran')})
    (o / 'einrichten.json').write_text(json.dumps(blatt), encoding='utf-8')
    (mk.parent / 'auftrag.json').write_text(json.dumps(dict(quelle=r'\\WERKSERVER\Documents\Projects\Teller\fraesen\teller-v1')), encoding='utf-8')
    m = dict(id='_bereit/Teller', titel='Teller', quelle='//SERVER/Documents/Projects/Teller/fraesen/teller-v1', bits=[dict(t=1, name='x', d=3.175)], jobs=[dict(datei=d) for d in blatt['dateien']])
    loch = lambda n, x, y: dict(art='loch', x=x, y=y, d=4, tiefe=8, text=n, seite='oben', ecke='')
    OP._mappen, OP.aktiv = lambda: [m], lambda: dict(id='p', nr='OP9', name='MDF', material='MDF', ecke=[-15.0, -15.0], farbe='#cdb48c', form=dict(form='platte', l=300, b=200, h=18, umriss=[], merkmale=[loch('A1', 60, 100), loch('A2', 160, 110)]))
    d = LB.kurz(m, '03_A_fein.nc', True)
    ist('sofort da: Brett, Loch, Taster, Opferstück; der Weg kommt nach', d and d['brett'] == [-8.0, 31.0, 260.0, 120.0, 12.0] and d['rechnet'] and len(d['loecher']) == 1 and len(d['unter']['loecher']) == 2, d)
    for _ in range(200):
        d = LB.kurz(m, '03_A_fein.nc', True)
        if not d['rechnet']:
            break
        time.sleep(.1)
    x = [p[0] for u in d['weg'] for p in u]
    ist('was dieser Job fräst, liegt im Brett richtig', len(d['weg']) == 1 and abs(min(x) - (30 - 1.6 + 10)) < 1.6 and abs(max(x) - (60 + 1.6 + 10)) < 1.6, d['weg'])
    ist('was davor gefräst ist, steht da; die Löcher der Platte nicht', len(d['vor']) == 1, len(d['vor']))
    ist('die Stifte beim Namen', sorted(q['name'] for q in d['stifte']) == ['A1', 'A2'], d['stifte'])
    ist('L-Winkel nur, wenn er dran ist', d['winkel'] and not LB.kurz(m, '01_A_grob.nc')['winkel'])
    ist('Antasten nur, wenn angetastet wird', d['antasten'] is None and LB.kurz(m, '01_A_grob.nc')['antasten'] == [142.0, 46.0], LB.kurz(m, '01_A_grob.nc')['antasten'])
    p = LB.kurz(m, '02_A_platte.nc')
    ist('ein Job an der Platte zeigt die Platte', p['platte'] and p['loecher'] == [] and p['vor'] == [] and p['weg'], p)
    ist('4. Achse und Unbekanntes: kein Bild, kein Fehler', LB.kurz(m, 'gibt_es_nicht.nc') is None)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

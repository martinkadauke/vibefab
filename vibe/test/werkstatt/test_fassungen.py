"""The earlier versions of a job: list, view, restore. vibemill and the NAS are simulated here, NO request goes out.
Invoked like probelauf.py: code in $VIBE_WORK, a COPY of the data in $BOARD_WORK_DATA."""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import urllib.request

urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(AssertionError('hier geht nichts ins Netz'))
import werkstatt_fassungen as FA
import werkstatt_fraese as F
import werkstatt_vibemill as V
import werkstatt_zeit as Z


def ist(name, a, b):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name)


def wirft(name, art, fn):
    try:
        fn()
    except art as e:
        print('ok', name, '·', e)
        return
    raise SystemExit('FEHLER %s: kein %s' % (name, art.__name__))


V.NAS = Path(tempfile.mkdtemp())
V.VIBEMILL = V.VIBEMILL or 'http://vibemill.test'
P, MID = V.NAS / 'Projects' / 'Haus' / 'fraesen', '_bereit/Haus_Brett_1'
win = lambda n: '\\\\WERKSERVER\\Documents\\Projects\\Haus\\fraesen\\' + n
summe = lambda f: hashlib.sha256(f.read_bytes()).hexdigest()


def fassung(n, dateien, veraltet=''):
    o = P / n
    o.mkdir(parents=True)
    for d, t in dateien.items():
        (o / d).write_text('; %s\nT1 M6\nG0 X0 Y0 Z4\nG1 Z%s F200\nG1 X40 F600\nM5\n' % (n, t), encoding='utf-8')
    (o / 'EINRICHTEN.md').write_text('# Haus – Brett 1\n\nEin **Satz** mit [Link](x.md).\nZweite Zeile.\n\n![Lage](lageplan.png)\n\n## Der Reihe nach\n\n1. Brett auflegen\n2. `01_schrauben.nc` starten\n\n- Punkt\n\n| A | B |\n|---|---|\n| 1 | 2 |\n', encoding='utf-8')
    (o / 'lageplan.png').write_bytes(b'\x89PNG bild')
    (o / 'einrichten.json').write_text(json.dumps(dict(dateien={d: dict(stock=[290, 185, 3.8], laser_min=2, fraesen_min=5) for d in dateien})), encoding='utf-8')
    (o / 'mappe.json').write_text(json.dumps(dict(bits={'1': 'spiral_o_metall_3175x12'})), encoding='utf-8')
    if veraltet:
        (o / 'VERALTET.md').write_text(veraltet, encoding='utf-8')
    return {d: summe(o / d) for d in dateien}


a = fassung('brett-1-v1', {'01_schrauben.nc': -1, '02_decke.nc': -4}, 'Es gilt brett-1-v2 (22.12.2026, 16 Uhr): Das Brett liegt in der Ecke. In dieser Fassung stößt das Lasermodul an.\n')
b0 = {'01_schrauben.nc': 'f' * 64, '02_decke.nc': a['02_decke.nc']}          # (derselbe Ordner vor einer Änderung: seine Dateien gibt es nicht mehr)
b = fassung('brett-1-v2', {'01_schrauben.nc': -1.5, '02_decke.nc': -4, '03_rand.nc': -2})
(P / 'brett-1-v2' / '02_decke.nc').write_bytes((P / 'brett-1-v1' / '02_decke.nc').read_bytes())
b['02_decke.nc'] = a['02_decke.nc']
(V.NAS / 'CNC' / MID / 'makera').mkdir(parents=True)
AUF = dict(name='Haus_Brett_1', titel='Haus – Brett 1', erstellt='22.12.2026 16:07', material='Sperrholz 3,8 mm', quelle=win('brett-1-v2'), dateien=[dict(datei=d, sha256=s, werkzeuge=[1]) for d, s in b.items()],
           bits=[dict(t=1, fraeser='spiral_o_metall_3175x12', name='Makera Spiral-O 3,175 × 12 für Metall', dose='grün')],
           fassungen=[dict(quelle=win('brett-1-v1'), erstellt='17.12.2026 16:16', dateien=a), dict(quelle=win('brett-1-v2'), erstellt='22.12.2026 15:59', dateien=b0)])
(V.NAS / 'CNC' / MID / 'auftrag.json').write_text(json.dumps(AUF), encoding='utf-8')
MAPPE = dict(id=MID, titel='Haus – Brett 1', projekt='Haus', werkstueck='Brett 1', material='Sperrholz 3,8 mm', erstellt=AUF['erstellt'], bits=AUF['bits'], jobs=[dict(datei=d, nr=i + 1, laufzeit_min=9) for i, d in enumerate(b)])
F._leise = lambda weg, alt=0, sonst=None: [MAPPE] if weg == '/api/mappen' else sonst

l = FA.liste(MID)
ist('drei Fassungen, die neueste zuerst', [(x['nr'], x['jetzt'], x['offen']) for x in l], [(3, True, True), (2, False, False), (1, False, True)])
ist('was sich geändert hat', (l[0]['anders'], l[0]['neu'], l[1]['anders'], l[1]['neu'], l[2]['anders'], l[2]['neu']), (['01 Schrauben'], ['03 Rand'], ['01 Schrauben'], [], [], []))
ist('warum sie nicht mehr gilt', l[2]['warum'], 'Das Brett liegt in der Ecke. In dieser Fassung stößt das Lasermodul an.')
FA._merk.update(t=9e12, ja=False)
e = FA.eine(MID, 1)
ist('eine ansehen', ([(j['voll'], j['min'], j['stand']) for j in e['jobs']], e['neueste'], e['kann']), ([('01 Schrauben', 7, 'anders'), ('02 Decke', 7, 'gleich')], 3, True))
ist('ihre Anleitung', [(x['a'], x.get('t') or x.get('n')) for x in e['schritte']], [('p', 'Ein Satz mit Link. Zweite Zeile.'), ('bild', 'Lage'), ('h', 'Der Reihe nach'), ('li', 'Brett auflegen'), ('li', e['schritte'][4]['t']), ('li', 'Punkt'), ('tab', 'A · B'), ('tab', '1 · 2')])
K = MID + '@1'
ist('ihr Bild', F.bild(K, 'lageplan.png'), ('image/png', b'\x89PNG bild'))
wirft('kein anderes', LookupError, lambda: F.bild(K, '../brett-1-v2/lageplan.png'))
wirft('die überschriebene gibt es nicht', LookupError, lambda: FA.eine(MID, 2))
wirft('keine vierte', LookupError, lambda: FA.eine(MID, 9))
ist('ihre Datei', FA.datei(K, '01_schrauben.nc'), P / 'brett-1-v1' / '01_schrauben.nc')
wirft('nur ihre', LookupError, lambda: FA.datei(K, 'EINRICHTEN.md'))

m = Z._mappe(K, '02_decke.nc')
ist('3D: ein Auftrag für sich', (m['id'], list(Z._zeichen(m))), (K, ['01_schrauben.nc', '02_decke.nc']))
Z._nach_vorn(K)
n = Z._naechste()
ist('3D: kommt dran, sobald er hinschaut', (n[0]['id'], n[1], n[2]), (K, ['01_schrauben.nc', '02_decke.nc'], True))
ziel = Path(tempfile.mkdtemp())
wer = FA.packen(K, ziel)
p = json.loads((ziel / 'CNC' / wer / 'auftrag.json').read_text(encoding='utf-8'))
ist('3D: gepackt wie an der Fräse', (sorted(f.name for f in (ziel / 'CNC' / wer / 'makera').iterdir()), [d['werkzeuge'] for d in p['dateien']], p['bits'][0]['dose']), (['01_schrauben.nc', '02_decke.nc'], [[1], [1]], 'grün'))

import werkstatt_cam as C

C._nimm = lambda ziel, titel: (_ for _ in ()).throw(RuntimeError('Die Prüfung lehnt den Job ab'))
wirft('abgelehnt', RuntimeError, lambda: FA.nehmen(MID, 1))
ist('dann ist es wie vorher', (sorted(o.name for o in P.iterdir()), (P / 'brett-1-v2' / 'VERALTET.md').exists()), (['brett-1-v1', 'brett-1-v2'], False))
C._nimm = lambda ziel, titel: MID
ist('wieder nehmen', FA.nehmen(MID, 1), dict(mappe=MID))
neu = P / 'brett-1-v3'
ist('als neueste Fassung', (summe(neu / '01_schrauben.nc') == a['01_schrauben.nc'], (neu / 'VERALTET.md').exists(), (neu / 'mappe.json').exists(), (P / 'brett-1-v2' / 'VERALTET.md').exists(), (P / 'brett-1-v1' / 'VERALTET.md').exists()), (True, False, True, True, True))
wirft('die geltende nicht', ValueError, lambda: FA.nehmen(MID, 3))
print('alles gut')
os._exit(0)

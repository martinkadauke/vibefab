"""A milling program in a project folder: view it like a job, and a button turns it into one (werkstatt_programm). Invented programs, nothing goes to the mill. CAD=1 pytest.sh test_programm.py"""
import json
import os
import sys
import tempfile
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
NAS = Path(os.environ['BOARD_WORK_DATA']) / 'nas'
os.environ['VIBE_NAS'] = str(NAS)
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_abschluss as AB
import werkstatt_ablage as ABLAGE
import werkstatt_fassungen as FA
import werkstatt_fraese as F
import werkstatt_programm as PG
import werkstatt_projekt as PT
import werkstatt_vibemill as V

V.NAS = ABLAGE.NAS = NAS
F._leise = lambda weg, alter=0, sonst=None: [] if weg == '/api/mappen' else {} if 'status' in weg else sonst


def ist(name, ok, *mehr):
    if not ok:
        raise SystemExit('FEHLER %s %r' % (name, mehr))
    print('ok', name, flush=True)


def nein(fn):
    try:
        fn()
    except (ValueError, LookupError) as e:
        return str(e)
    return ''


def rahmen(x, y, b, h, z, steg=False):
    """once around the outside, down to depth z; with a tab, a piece stays standing at the front"""
    e = [(x, y), (x + b, y), (x + b, y + h), (x, y + h)]
    l = ['G0 X%.3f Y%.3f' % e[0], 'G1 Z%.3f F200' % z] + (['G1 X%.3f Y%.3f F800' % (x + b / 2 - 6, y), 'G1 Z-15.000', 'G1 X%.3f Y%.3f' % (x + b / 2 + 6, y), 'G1 Z%.3f' % z] if steg else [])
    return l + ['G1 X%.3f Y%.3f F800' % p for p in (*e[1:], e[0])] + ['G0 Z5.000']


def programm(name, dick, steg=False, mehr=()):
    o = NAS / 'Projects' / 'Probe' / 'fraesen' / name
    o.mkdir(parents=True, exist_ok=True)
    z = ['(Probe - Eiche)', '(Brett 200 x 120 mm, %.2f mm dick [x])' % dick, '(T1 Spiral-O 3,175 x 25 [Kit, gelbe Dose]: 10000/min F800)', 'G21', 'G90', '(=== T1 Spiral-O 3,175 x 25 [Kit, gelbe Dose] ===)', 'T1 M6', 'M3 S10000', 'G0 Z5.000']
    for x in (20, 70):          # (two parts, 4 mm channel between them, cleared from the outside only)
        z += rahmen(x, 20, 48.0, 60, -dick - .3, steg)
    (o / 'teil.nc').write_text('\n'.join([*z, 'M30', '']), encoding='utf-8')
    (o / 'EINRICHTEN.md').write_text('# Zwei Klötze · Eiche\n\n1. Brett auflegen\n', encoding='utf-8')
    return 'Projects/Probe/fraesen/' + name


hoch, flach, stege = programm('hoch-v1', 21.6), programm('flach-v1', 4), programm('stege-v1', 21.6, True)
b = PG.blatt(flach)
ist('Titel, Brett und Material aus dem Ordner', (b['titel'], b['brett'], b['material']) == ('Zwei Klötze', [200.0, 120.0, 4.0], 'Eiche 200 × 120 × 4 mm'), b['titel'], b['brett'], b['material'])
ist('der Fräser, den das Programm meint', [(x['t'], x['id'], x['sicher']) for x in b['bits']] == [(1, 'spiral_o_3175x25', False)], b['bits'])
ist('weitere', [PG._naechster(t) for t in ('Gravurstichel 30 Grad x 0,2 for Metal [Kit, orange Dose]', 'Fasenfraeser 90 Grad [Kit]', 'Kugelfraeser 3,175 x 10 fuer Metall')] == ['gravur_30_02_metall', 'fase_90', 'kugel_metall_3175x10'])
ist('hohe Teile in einem engen Kanal, nur am Klebeband: so nicht', 'Haltestege' in PG.blatt(hoch)['sperre'], PG.blatt(hoch)['sperre'], PG._merk)
ist('flache Teile liegen einfach da', not PG.blatt(flach)['sperre'], PG.blatt(flach)['sperre'])
ist('mit Haltestegen löst sich nichts', not PG.blatt(stege)['sperre'], PG.blatt(stege)['sperre'])
ist('die Anleitung steht dabei', any(x['t'] == 'Brett auflegen' for x in b['schritte']), b['schritte'])

# ---- for 3D it is a job like any other
k = PG.kennung(flach)
m = FA.mappe(k)
ist('dieselben Worte wie ein Auftrag', (m['id'], [j['datei'] for j in m['jobs']], m['bits'][0]['fraeser']) == (k, ['teil.nc'], 'spiral_o_3175x25'), m)
with tempfile.TemporaryDirectory() as t:
    wer = FA.packen(k, Path(t))
    a = json.loads((Path(t) / 'CNC' / wer / 'auftrag.json').read_text(encoding='utf-8'))
    ist('und eingepackt wie einer', a['dateien'][0]['werkzeuge'] == [1] and (Path(t) / 'CNC' / wer / 'makera' / 'teil.nc').is_file(), a)
ist('aus anderen Ordnern nichts', all(nein(lambda w=w: PG.blatt(w)) for w in ('Projects/Probe/../../geheim', 'Projects/Probe/hand', 'CNC/_bereit/X', 'Projects/Probe', '')))

# ---- sein Knopf
gab = []
AB.uebernehmen = lambda ziel, titel='': gab.append((Path(ziel).name, titel, json.loads((Path(ziel) / 'mappe.json').read_text(encoding='utf-8')))) or '_bereit/Probe'
ist('erst sagt er, welcher Fräser es ist', 'welcher Fräser' in nein(lambda: PG.auftrag(flach, {})) and 'welcher Fräser' in nein(lambda: PG.auftrag(flach, {'1': 'gibtsnicht'})) and not gab)
ist('dann wird es ein Auftrag', PG.auftrag(flach, {'1': 'spiral_o_3175x25'}, 'Eiche 200 × 120 × 4 mm') == dict(mappe='_bereit/Probe') and gab[0][:2] == ('flach-v1', 'Probe – Zwei Klötze') and gab[0][2]['bits'] == {'1': 'spiral_o_3175x25'}, gab)
ist('was gesperrt ist, wird keiner', 'Haltestege' in nein(lambda: PG.auftrag(hoch, {'1': 'spiral_o_3175x25'})) and len(gab) == 1)
(NAS / stege / 'gesperrt.json').write_text(json.dumps(dict(grund='Lief schon, Fräser brach.')), encoding='utf-8')
ist('auch was schon einmal schiefging', 'Fräser brach' in nein(lambda: PG.auftrag(stege, {'1': 'spiral_o_3175x25'})) and PG.blatt(stege)['sperre'] == 'Lief schon, Fräser brach.')


def weigert(ziel, titel=''):
    raise RuntimeError('Noch nicht startklar')


AB.uebernehmen = weigert
neu = programm('neu-v1', 4)
try:
    PG.auftrag(neu, {'1': 'spiral_o_3175x25'})
    ist('lehnt vibemill ab, bleibt der Ordner, wie er war', False)
except RuntimeError:
    ist('lehnt vibemill ab, bleibt der Ordner, wie er war', not (NAS / neu / 'mappe.json').exists())

# ---- from the file to where it is viewed
g = {f['name']: f['geh'] for f in PT.dateiliste('Probe')['l'] if f['ordner'] == 'fraesen/flach-v1'}
ist('ein Tipp auf die Datei öffnet sie, statt sie herunterzuladen', g['teil.nc'] == dict(was='programm', ordner=flach, datei='teil.nc') and g['EINRICHTEN.md'] == dict(was='text'), g)
print('ALLES GUT')

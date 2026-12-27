"""Wrap-around milling on the 4th axis, from part to order: computed and checked, folder stored, vibemill's `bereit` accepts it, and the instructions state every manual step as a request. Uses a small NAS of its own; nothing goes to the mill.
pytest.sh test_rund_auftrag.py ; BILDER=1 writes instructions and drawing to /tmp/anleitung"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.environ['VIBE_WORK'])
t = Path(tempfile.mkdtemp())
basis = t / 'nas' / 'Projects' / 'Probe' / 'fraesen'
basis.mkdir(parents=True)
(t / 'nas' / 'CNC' / '_bereit').mkdir(parents=True)
os.environ.update(VIBEMILL_NAS=str(t / 'nas'), VIBE_NAS=str(t / 'nas'))
schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:1200] for m in mehr]), flush=True)


LAUF = '''
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.environ['VIBE_WORK'])
import cadquery as cq
import cam_rund as R
k = cq.Workplane('XY').box(60, 24, 18).edges('|X').fillet(6).faces('>X').workplane().circle(6).extrude(14)
cq.exporters.export(k, 'teil.stl', tolerance=.02)
Path('plan.json').write_text(json.dumps(dict(name='Griff', material=dict(name='Eiche', profil='holz'))))
R.main('plan.json', 'aus', 'voll')
'''
import werkstatt_abschluss as AB
import werkstatt_cam as C
import werkstatt_fraese as F
F.V.NAS = t / 'nas'
w = Path(tempfile.mkdtemp())
(w / 'lauf.py').write_text(LAUF)
r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or '/opt/boardcad/bin/python', '-B', 'lauf.py'], cwd=w, capture_output=True, text=True, timeout=900,
                   env=dict(os.environ, VIBEMILL_CODE=os.environ.get('VIBEMILL_CODE') or '/vibemill', VIBEMILL_APP_DATEN=str(w), HOME=str(w)))
e = json.loads((w / 'aus' / 'ergebnis.json').read_text(encoding='utf-8')) if (w / 'aus' / 'ergebnis.json').is_file() else {}
ist('gerechnet und geprüft', e.get('ok') and e.get('geprueft') and set(e.get('summen') or {}) == {d['datei'] for d in e['dateien']}, e.get('fehler'), (r.stderr or '')[-900:], e.get('funde'))
schritte = [json.loads(z)['schritt'] for z in r.stdout.splitlines() if z.startswith('{"schritt"')]
ist('sagt unterwegs, was es tut', len(schritte) > 15 and 'Schruppt rundum, Seite 1 von 4' in schritte, schritte[:6])
ziel = C.ablegen(w / 'aus', basis, 'Griff rundum', 'Probe')
ist('abgelegt mit Blatt zu jeder Datei', AB.geprueft(ziel), sorted(f.name for f in ziel.iterdir()))
b = AB.bereit(ziel)
ist('vibemill nimmt ihn an', not b['fehlt'] and b['gebaut'], b)
md, ein = (ziel / 'EINRICHTEN.md').read_text(encoding='utf-8'), json.loads((ziel / 'einrichten.json').read_text(encoding='utf-8'))
ist('die Handgriffe sind Bitten an ihn', all(s in md for s in ('Nimm Opferplatte, L-Winkel und **Staubhaube** ab', 'Hier ist 0°', 'Strich rundum', 'Setz das Modul der 4. Achse ein', 'Schieb die Stange', 'dreh sie um', 'bis **O** oben liegt', 'Danach fragt vibeFab vor dem Start', 'Miss **D**', 'säg den dünnen Hals')) and not re.search(r'\bich\b|\bwir\b', md, re.I), md[:1500])
ist('er prüft die Drehrichtung, bevor etwas läuft', 'muss **H** oben liegen' in md and 'nicht fräsen' in md and 'Bei 90° liegt H oben' in json.dumps(ein, ensure_ascii=False))
ist('vor dem Futter ist kein Platz für die Haube, und Haube zu steht nirgends', 'Haube zu' not in md and 'haube zu' not in (md + json.dumps(ein, ensure_ascii=False)) and 'Sauger an' not in md + json.dumps(ein, ensure_ascii=False) and all('Staubhaube ab' in ' '.join(d['checkliste']) for d in ein['dateien'].values()), md)
ist('kein Winkel, kein Klebeband, kein Brett', not re.search(r'Klebeband|\bBrett', md) and all('kein L-Winkel' in d['winkel'] for d in ein['dateien'].values()), md)
sys.path.insert(0, os.environ.get('VIBEMILL_CODE') or '/vibemill')
from vibemill.app import bahn, bilder
i = bahn.lesen(ziel / e['dateien'][0]['datei'])
ist('vibemill liest die Datei als 4. Achse', bool(i.get('dreh')), {k: v for k, v in i.items() if k[0] != '_'})
pdf = next(iter((t / 'nas' / 'CNC').rglob('*.pdf')), None)
ragt = re.search(r'mindestens \*\*([\d,]+) mm\*\* aus den Backen', md)[1].replace(',', '.')
q = [bilder.dreh_info(bahn.lesen(ziel / d['datei'])) for d in e['dateien']]
ist('vibemill zeigt denselben Backenabstand wie das Blatt', all(abs(x['backen'] - float(ragt)) < .6 and x['a0'] == 'O oben' for x in q), q, ragt)
ist('mit PDF', bool(pdf), list((t / 'nas' / 'CNC').rglob('*'))[:20])
if os.environ.get('BILDER'):
    Path('/tmp/anleitung').mkdir(exist_ok=True)
    for f, n in ((pdf, 'rundum.pdf'), (ziel / 'aufspannen.png', 'rundum.png'), (ziel / 'EINRICHTEN.md', 'rundum.md')):
        shutil.copyfile(f, '/tmp/anleitung/' + n)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
shutil.rmtree(t, ignore_errors=True)
os._exit(1 if schlecht else 0)

"""A project is always the same thing, wherever it comes from (werkstatt_projekt): same page, same sections, never empty. Invented folders and prints, no real network drive. CAD=1 not needed: pytest.sh test_projekt.py"""
import json
import os
import sys
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
ORT = Path(os.environ['BOARD_WORK_DATA'])
NAS = ORT / 'nas'
os.environ['VIBE_NAS'] = str(NAS)
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_archiv as A
import werkstatt_bambu as BA
import werkstatt_dateien as D
import werkstatt_druckbild as DB
import werkstatt_fraese as F
import werkstatt_projekt as PT
import werkstatt_projekte as PJ
import werkstatt_projektfilm as PF
import werkstatt_uebernehmen as U
import werkstatt_vibemill as V
import werkstatt_zusammenbau as ZB

V.NAS = ABLAGE.NAS = NAS


def ist(name, ok, *mehr):
    if not ok:
        raise SystemExit('FEHLER %s %r' % (name, mehr))
    print('ok', name, flush=True)


def nein(fn):
    try:
        fn()
    except (ValueError, LookupError):
        return True
    return False


def leg(weg, text='x' * 30):
    (NAS / weg).parent.mkdir(parents=True, exist_ok=True)
    (NAS / weg).write_text(text, encoding='utf-8')


leg('Projects/Plaketten/fraesen/plaketten-v1/plaketten.nc')
leg('Projects/Plaketten/fraesen/plaketten-v1/EINRICHTEN.md', '# Plaketten – Mario und Peach · Eiche\n\n1. Brett auflegen')
leg('Projects/Plaketten/fraesen/plaketten-v1/01_simulation.png')
leg('Projects/Plaketten/svg/mario.svg', '<svg/>')
leg('Projects/Plaketten/hand/familie.jpg')
leg('Projects/Schild/fraesen/schild-v1/a.nc')
leg('Projects/Schild/fraesen/schild-v2/a.nc')
leg('Projects/Schild/fraesen/alt-v1/a.nc')
leg('Projects/Schild/fraesen/alt-v1/VERALTET.md')
leg('Projects/Schild/fraesen/brett-v1/a.nc')
leg('Projects/Schild/fraesen/brett-v2/a.nc')
leg('CNC/_bereit/B/auftrag.json', json.dumps(dict(quelle='\\\\SERVER\\Documents\\Projects\\Schild\\fraesen\\brett-v1')))
M = [dict(id='_bereit/B', titel='Schild – Brett', projekt='Schild', werkstueck='Brett', erstellt=time.strftime('%d.%m.%Y %H:%M'), jobs=[dict(datei='a.nc', nr=1, name='a', min=5)])]
F._leise = lambda weg, alter=0, sonst=None: M if weg == '/api/mappen' else {} if 'status' in weg else sonst
PF._ordner = lambda m: m['projekt']
D._index = lambda: dict(alle={}, name={}, groesse={})
D._protokoll, D._zustand = lambda: ({}, ''), lambda: None
D._merk['protokoll'] = dict(t=time.time(), d=1, laeuft=False)
DB.schau = lambda *a, **k: None
jetzt = round(time.time())
lauf = dict(id='x1', t=jetzt - 9e6, e=jetzt - 9e6 + 60, netto=60, z='geschickt', drucker='A1', roh='tea', name='tea', datei='3DPrint/history/tea.gcode.3mf', film=None, film_min=0, sicher=True, eigen=None, projekt='')
leg('3DPrint/history/tea.gcode.3mf')
e = [dict(id='tee%d' % n, name='Tea box', projekt='', platte=n, datei='3DPrint/history/tea.gcode.3mf', form='bahnen', sicher=True, such='', d=dict(titel='Tea box', von='Jemand', teile=[], fil=[]), laeufe=[dict(lauf)]) for n in (1, 2)]
A._lage.update(e=e, laeufe=[dict(lauf)], nach={x['id']: x for x in e}, laeuft=False, fehler=None)
A.stand, A._anstossen = (lambda *a, **k: None), (lambda *a, **k: None)
A.druck = lambda i: dict(id=i, name='Tea box', laeufe=[], filamente=[dict(n=1, g=20, farbe='#112233', profil='PLA', farbname='Blau')], teile=['Box.stl'], min=90, g=20, x2d='', kann=True)
PF._merk['t'] = 0

# ---- three origins, one page
with P.database() as db:
    eigen = P.create(db, 'Neues Ding')
    db.commit()
    D._merk.pop('projekte', None)
    name = V.project_name(db, eigen)
tee = BA.VOR + next(iter(BA.gruppen()))
b = {n: PT.blatt(n) for n in ('Plaketten', 'Schild', tee, name)}
ist('aus einem Ordner, aus Bambu Studio, hier gebaut: dieselben Bereiche in derselben Reihenfolge', {tuple(x) for x in b.values()} == {PT.FELDER}, {k: list(x) for k, x in b.items()})
json.dumps(b)
ist('jedes Teil hat Namen, Stand und einen Weg dahin', all(t['name'] and t['text'] and t['geh'] and t['z'] in PT.FOLGE for x in b.values() for t in x['teile']))
ist('ein Fräsprogramm, das nie an die Fräse ging, ist ein Teil wie jedes andere', [(t['name'], t['z'], t['geh']) for t in b['Plaketten']['teile']] == [('Mario und Peach', 'datei', dict(was='programm', ordner='Projects/Plaketten/fraesen/plaketten-v1'))], b['Plaketten']['teile'])
ist('nur die neueste Fassung; Ersetztes und was die Fräse kennt nicht noch einmal', [(t['maschine'], t['z'], t['geh'].get('ordner')) for t in b['Schild']['teile']] == [('fraese', 'offen', None), ('fraese', 'datei', 'Projects/Schild/fraesen/schild-v2')], b['Schild']['teile'])
ist('Platten sind Drucke wie alle anderen', [(t['maschine'], t['z'], t['geh']['was']) for t in b[tee]['teile']] == [('3d-druck', 'fertig', 'archiv')] * 2 and (b[tee]['fertig'], b[tee]['gesamt']) == (2, 2), b[tee]['teile'])
ist('für einen anderen Drucker gemacht: ein Filament, ein Knopf', [p['archiv'] for p in b[tee]['druck']] == ['tee1', 'tee2'] and not b['Plaketten']['druck'])
ist('was hier entsteht, führt schon auf die Werkbank', b[name]['werkbank']['url'].startswith('/p/' + eigen), b[name]['werkbank'])

# ---- its files, and no others
ist('alles, was im Ordner liegt, außer der Familienecke', b['Plaketten']['dateien']['gesamt'] == 4 and {a['art'] for a in b['Plaketten']['dateien']['arten']} == {'fraesen', 'bild', 'text'}, b['Plaketten']['dateien'])
l = PT.dateiliste('Plaketten', '', 'fraesen/plaketten-v1')
ist('ein Ordner für sich', {f['name'] for f in l['l']} == {'plaketten.nc', 'EINRICHTEN.md', '01_simulation.png'}, l)
ist('eine davon', PT.datei('Plaketten', 'svg/mario.svg') == ('image/svg+xml', b'<svg/>'))
ist('sonst keine', all(nein(lambda d=d: PT.datei('Plaketten', d)) for d in ('../Schild/fraesen/schild-v1/a.nc', 'hand/familie.jpg', '/etc/passwd', '')) and nein(lambda: PT.datei('../CNC', 'x')))

# ---- the workbench is always reachable
ist('noch hat sie niemand gebraucht', b['Plaketten']['werkbank'] == dict(url='', bauen=False))
ZB.hin('Plaketten')
for _ in range(100):
    h = ZB.hin('Plaketten')
    if h['z'] != 'laeuft':
        break
    time.sleep(.1)
p = U.pid('Plaketten')
ist('ein Tipp legt sie an, auch ohne eine einzige Form', h == dict(z='fertig', url='/p/%s/#vibe=chat' % p), h)
D._merk.pop('projekte', None)
with P.database() as db:
    zeilen = json.dumps([list(map(str, r)) for r in db.execute('SELECT * FROM entry WHERE project=?', (p,))], ensure_ascii=False)
    ist('und seine Dateien liegen dort bereit', all(n in zeilen for n in ('mario.svg', 'plaketten.nc', 'EINRICHTEN.md')) and 'familie' not in zeilen, zeilen)
ist('dasselbe Projekt, nicht noch eins', ZB.hin('Plaketten')['url'] == h['url'] and PT.blatt('Plaketten')['werkbank']['url'] == h['url'])
print('ALLES GUT')

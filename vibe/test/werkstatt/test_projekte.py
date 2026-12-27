"""Whole projects to look at, including those that did not originate here. Invented folders and jobs, no real network drive. pytest.sh test_projekte.py"""
import os
import sys
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
ORT = Path(os.environ['BOARD_WORK_DATA'])
NAS = ORT / 'nas'
os.environ['VIBE_NAS'] = str(NAS)
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_dateien as D
import werkstatt_druckbild as DB
import werkstatt_fraese as F
import werkstatt_projekte as PJ
import werkstatt_projektfilm as PF
import werkstatt_vibemill as V

V.NAS = NAS


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


def nein(fn):
    try:
        fn()
    except (ValueError, LookupError) as e:
        return str(e)
    return ''


PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 40
for p in ('Garten_Haus/entwurf-v2/01_nordost.png', 'Garten_Haus/entwurf-v3/02_nord.png', 'Garten_Haus/entwurf-v3/01_nordost.png', 'Garten_Haus/entwurf-v3/09_explosion.png', 'Garten_Haus/entwurf-v3/eigenes_foto_oben.jpg', 'Garten_Haus/entwurf-v3/rohlinge.png',
          'Dackel/fraesen/dackel-v1/00_aufspannen.png', 'Muelleimer_Kappe/druck/kappe-v1/bilder/platte1.png', 'Muelleimer_Kappe/druck/kappe-v2/bilder/01_einbau.png', 'Eigenes/druck/x.gcode.3mf', '_vibemill-postfach/x.png', 'Alt/druck/x.gcode.3mf'):
    (NAS / 'Projects' / p).parent.mkdir(parents=True, exist_ok=True)
    (NAS / 'Projects' / p).write_bytes(PNG)

# ---- Zeichnungen
ist('die neueste Fassung, von außen zuerst, die Explosion zuletzt', PJ._bilder('Garten_Haus'), (['entwurf-v3/01_nordost.png', 'entwurf-v3/02_nord.png', 'entwurf-v3/09_explosion.png'], True))
ist('Fotos und Hilfszeichnungen nie', [f for f in PJ._bilder('Garten_Haus')[0] if 'foto' in f or 'rohling' in f], [])
ist('Druckplatten zeigen kein Projekt', PJ._bilder('Muelleimer_Kappe'), (['druck/kappe-v2/bilder/01_einbau.png'], True))
ist('wo niemand gezeichnet hat, gibt es keine', PJ._bilder('Dackel'), ([], False))
ist('ein Bild kommt', PJ.bild('Garten_Haus', 0), ('image/png', PNG))
ist('mehr als die Liste nicht', [nein(lambda n=n, i=i: PJ.bild(n, i)) != '' for n, i in (('Garten_Haus', 9), ('../geheim', 0), ('_vibemill-postfach', 0), ('Garten_Haus/entwurf-v2', 0), ('Garten_Haus', 'x'))], [True] * 5)

# ---- the list
jetzt = time.time()
job = lambda n, fertig: dict(datei='%02d_x.nc' % n, nr=n, name='x', min=10, **(dict(gefraest=dict(zeit=time.strftime('%d.%m.%Y %H:%M', time.localtime(jetzt - 86400)))) if fertig else {}))
mappe = lambda mid, projekt, stueck, jobs, **k: dict(id=mid, titel='%s – %s' % (projekt, stueck), projekt=projekt, werkstueck=stueck, erstellt=time.strftime('%d.%m.%Y %H:%M', time.localtime(jetzt - 2 * 86400)), jobs=jobs, bits=[], ergebnis=[], ort='bereit', **k)
M = [mappe('_bereit/H1', 'Garten Haus', 'Brett 1', [job(1, True)]), mappe('_bereit/H2', 'Garten Haus', 'Brett 2', [job(1, True), job(2, False)], laufzeit_min=50), mappe('_bereit/E1', 'Dackel', 'Tier', [job(1, True)]), mappe('_bereit/X', 'Eigenes', 'Teil', [job(1, True)]), mappe('hand/f1', 'Laser von Hand', 'Foto', [])]
F._leise = lambda weg, alter=0, sonst=None: M if weg == '/api/mappen' else {} if 'status' in weg else sonst
PF._ordner = lambda m: {'Garten Haus': 'Garten_Haus'}.get(m['projekt'], m['projekt'])
f = lambda d, o, alt: dict(d=d, name=d.rsplit('/', 1)[-1], ordner=o, bytes=900, t=jetzt - alt * 86400, key='k')
IX = dict(alle={x['d']: x for x in (f('Projects/Garten_Haus/druck/03-Mutter-Scheibe-PETG_Haus.gcode.3mf', 'Garten_Haus', 1), f('Projects/Alt/druck/x.gcode.3mf', 'Alt', 60), f('Projects/Eigenes/druck/x.gcode.3mf', 'Eigenes', 1))}, name={}, groesse={})
D._index = lambda: IX
D._projekte = lambda: {'Eigenes': dict(name='Eigenes', pid='a' * 20, rev=3)}
D._merk['protokoll'] = dict(t=jetzt, d=1, laeuft=False)
D._protokoll = lambda: ({D._schlicht('03-Mutter-Scheibe-PETG_Haus'): [(jetzt - 9000, jetzt - 5000, True)]}, '')
D._zustand = lambda: None
DB.schau = lambda n: dict(mappe='druck', datei=n, klein=n, v=1, foto=False)
PF._merk.update(t=0)
l = {p['id'][7:]: p for p in PJ._alle()}
ist('jeder Ordner einmal; was hier entstanden ist, steht schon mit Plan und Modell da', sorted(l), ['Alt', 'Dackel', 'Garten_Haus'])
g = l['Garten_Haus']
ist('eine Karte wie die anderen', (g['name'], g['url'], g['stuecke'], g['offen'], g['drucke'], g['virtuell'], g['frueher'], g['zeichnung']), ('Garten Haus', '/werkstatt#projekt=Garten_Haus', 2, 1, 1, True, False, True))
ist('was lange ruht, steht bei den früheren', (l['Alt']['frueher'], l['Dackel']['frueher']), (True, False))
PJ.archiv('Dackel', True)
ist('ins Archiv', {p['id'][7:]: p['archived'] for p in PJ._alle()}, dict(Alt=False, Dackel=True, Garten_Haus=False))
PJ.archiv('Dackel', False)
ist('und zurück', [p['id'] for p in PJ._alle() if p['archived']], [])
ist('Fremdes nicht', nein(lambda: PJ.archiv('../x', True)), 'Dieses Projekt gibt es nicht mehr.')

# ---- the page
b = PJ.quelle('Garten_Haus')
ist('mit allen Stücken und Drucken', ([(s['teil'], s['rest']) for s in b['stuecke']], [(d['name'], d['stoff'], d['z']) for d in b['drucke']], len(b['bilder'])), ([('Brett 2', 1), ('Brett 1', 0)], [('03 Mutter Scheibe', 'PETG', 'fertig')], 3))
D._merk['protokoll']['d'] = None
ist('solange das Druckprotokoll noch gelesen wird, behauptet sie nichts', PJ.quelle('Garten_Haus')['liest'])

# ---- vom Job zum Projekt
ist('von einem Auftrag', PJ.wo('_bereit/H1'), dict(titel='Garten Haus', url='/werkstatt#projekt=Garten_Haus'))
ist('von einem Druck', PJ.wo('druck', 'Projects/Alt/druck/x.gcode.3mf'), dict(titel='Alt', url='/werkstatt#projekt=Alt'))
ist('zu einem, das hier entstanden ist: auf dieselbe Seite wie bei jedem anderen', [w['url'] for w in (PJ.wo('_bereit/X'), PJ.wo('druck', 'Projects/Eigenes/druck/x.gcode.3mf'))], ['/werkstatt#projekt=Eigenes'] * 2)
ist('von den Familienbildern nirgendwohin', (PJ.wo('hand/f1'), PJ.wo(''), PJ.wo('_bereit/gibtsnicht')), (None, None, None))
print('ALLES GUT')

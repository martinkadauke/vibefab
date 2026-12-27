"""Every milling job is checked on arrival, not only when the board is already glued down. Uses a simulated vibemill and a separate folder as NAS. pytest.sh test_eingang.py"""
import json
import os
import shutil
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
NAS = Path(tempfile.mkdtemp(prefix='eingang_'))
os.environ['VIBE_NAS'] = os.environ['VIBEMILL_NAS'] = str(NAS)
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import brett_loecher as BL
import werkstatt_eingang as E
import werkstatt_fraese as F
import werkstatt_fraesjob as J
import werkstatt_opferstueck as OP
import werkstatt_vibemill as V

V.VIBEMILL, V.NAS = 'http://127.0.0.1:9', NAS
D = lambda t: time.strftime('%d.%m.%Y %H:%M', time.localtime(t))


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


GITTER = [[x, y] for x in (20, 100, 180) for y in (30, 80, 130)]          # neun gute Punkte
ORDNER = NAS / 'Projects' / 'Haus' / 'fraesen' / 'brett-v1'
ORDNER.mkdir(parents=True)


def auftrag(punkte, loch=None, grenze=.5, **mehr):
    b = dict(stock=[300, 146, 21], stock_ecke=[-26, 0], z_bezug=dict(dict(art='oberseite', punkte=punkte), **({} if grenze is None else dict(grenze_mm=grenze))), **mehr)
    if loch:
        b['stock_loecher'] = [loch]
    (ORDNER / 'einrichten.json').write_text(json.dumps(dict(dateien={'01_unten.nc': b, '02_oben.nc': dict(b)})), encoding='utf-8')
    (ORDNER / 'einrichten.vor_vibefab.json').unlink(missing_ok=True)
    return dict(id='_bereit/Haus_Brett', titel='Haus – Brett', projekt='Haus', werkstueck='Brett', erstellt=D(time.time() - 60), fassung=dict(nr=1, quelle='//WERKSERVER/Documents/Projects/Haus/fraesen/brett-v1'),          # (so steht es in vibemills Liste)
               
                jobs=[dict(nr=1, datei='01_unten.nc', titel='Unten'), dict(nr=2, datei='02_oben.nc', titel='Oben')])


FEST, BAHN = [], [10, 10, 200, 130]
ZU_NAH = lambda x, y: ((x - 279.94) ** 2 + (y - 195.19) ** 2) ** .5 < 40


def frag(art, weg, *a, **k):
    ist_ = parse_qs(urlparse(weg).query)
    assert art == 'GET' and weg.startswith('/api/fraese/startplan'), weg
    b = json.loads((ORDNER / 'einrichten.json').read_text(encoding='utf-8'))['dateien'][ist_['datei'][0]]
    pk = b['z_bezug']['punkte']
    return dict(probleme=['z_bezug.punkte: X %g / Y %g in der Taster-Sperrzone' % (x, y) for x, y in pk if ZU_NAH(x, y)] + FEST, stock=b['stock'], stock_ecke=b['stock_ecke'], bahn=BAHN, brettcheck=dict(punkte=pk), antasten=[150, 60])


J._frag, OP.versteckt = frag, lambda m: False
punkte = lambda: json.loads((ORDNER / 'einrichten.json').read_text(encoding='utf-8'))['dateien']['01_unten.nc']['z_bezug']['punkte']

m = auftrag(GITTER)
e = E.pruefen(m)
ist('ein guter Auftrag ist gut, nichts wird angefasst', (e['z'], e['offen'], e['behoben'], punkte() == GITTER, (ORDNER / 'einrichten.vor_vibefab.json').exists()), ('gut', [], [], True, False))

m = auftrag(GITTER + [[255, 165]])
e = E.pruefen(m)
ist('ein Messpunkt am Werkzeugtaster fällt weg (heute stand er damit an der Fräse)', (e['z'], punkte() == GITTER, len(e['behoben'])), ('gut', True, 1))
ist('die Einstellungen von vorher liegen daneben', len(json.loads((ORDNER / 'einrichten.vor_vibefab.json').read_text(encoding='utf-8'))['dateien']['01_unten.nc']['z_bezug']['punkte']), 10)

m = auftrag(GITTER + [[210, 60]], loch=[200, 20, 79, 79])
ist('das Loch im Brett kennt er', bool(BL.loecher(m, '01_unten.nc')))
e = E.pruefen(m)
ist('ein Messpunkt im Loch fällt weg', (e['z'], [210, 60] in punkte(), len(punkte()) >= 6), ('gut', False, True))

m = auftrag(GITTER[:5] + [[255, 165]])
e = E.pruefen(m)
ist('bleiben zu wenige, sagt er es, statt zu verschlimmbessern', (e['z'], e['offen'][0]['text'], len(punkte())), ('hakt', 'Ein Messpunkt der Höhenkarte liegt am Werkzeugtaster oder in einem Loch.', 6))

m = auftrag(GITTER, loch=[166, 50, 20, 20])
ist('angetastet wird nie im Loch', [x['art'] for x in E.pruefen(m)['offen']], ['antasten'])

BAHN[:] = [10, 10, 330, 130]
ist('auf der 4. Achse zählt der Block nicht als Brett', E.pruefen(auftrag(GITTER, origin='4th Axis: X-Versatz = D = 134,9 mm'))['z'], 'gut')
e = E.pruefen(auftrag(GITTER))
ist('eine Bahn neben dem Brett fällt auf', (e['z'], e['offen'][0]['text']), ('hakt', 'Die Fräse würde bis 56 mm neben das Brett fahren.'))
BAHN[:] = [10, 10, 200, 130]

FEST[:] = ['Die Fräse ist belegt: Hochladen /sd/gcodes/Haus', 'Die Datei liegt noch nicht auf der Karte', 'Es gilt die erste Antastung', 'Höhenkarte der Opferplatte fehlt', 'Job 01 läuft gerade']
ist('was nur im Moment stört, zählt nicht', E.pruefen(auftrag(GITTER))['z'], 'gut')
FEST[:] = ['Der Fräser T4 fehlt in der Mappe']
e = E.pruefen(auftrag(GITTER))
ist('was vibemill sonst stört, steht da, einmal für beide Jobs', (e['z'], len(e['offen']), 'T4' in e['offen'][0]['text']), ('hakt', 1, True))

m = auftrag(GITTER)
os.utime(ORDNER / 'einrichten.json', (time.time() + 5, time.time() + 5))          # (later than the look before, by more than a second: a fast disk writes both in one)
E._merk(m['id'], e)
ist('was hakt, wird nicht als bereit angeboten', (E.gut(m['id']), E.stand(m['id'])['z']), (False, 'hakt'))
F._leise = lambda weg, alter=0, sonst=None, *a: [m] if weg == '/api/mappen' else sonst
ist('hat sich der Auftrag geändert, sieht er noch einmal hin', (E._naechster() or {}).get('id'), m['id'])
FEST[:] = []
E._merk(m['id'], E.pruefen(m))
ist('danach ist er gut, und Ruhe', (E.gut(m['id']), E.stand(m['id']), E._naechster()), (True, None, None))
os.utime(ORDNER / 'einrichten.json', (time.time() + 5, time.time() + 5))
ist('ändert jemand nur die Einstellungen, auch', (E._naechster() or {}).get('id'), m['id'])
m['jobs'][0]['gefraest'] = dict(aktuell=True)
FEST[:] = ['Der Fräser T4 fehlt in der Mappe']
ist('gefräste Jobs sieht er nicht mehr an', [x['datei'] for x in E.pruefen(m)['offen']], ['02_oben.nc'])
# ---- a board that merely lies slightly tilted does not stop anything (is 0.52 mm really that bad?)
FEST[:] = []
m = auftrag(GITTER, grenze=None)
e = E.pruefen(m)
grenzen = [b['z_bezug'].get('grenze_mm') for b in json.loads((ORDNER / 'einrichten.json').read_text(encoding='utf-8'))['dateien'].values()]
ist('ohne eigene Grenze gilt ein Millimeter, für jeden Job', (e['z'], len(e['behoben']), grenzen, (ORDNER / 'einrichten.vor_vibefab.json').is_file()), ('gut', 1, [1.0, 1.0], True))
ist('das nur einmal', E.pruefen(m)['behoben'], [])
E.pruefen(auftrag(GITTER, grenze=.2))
ist('eine eigene Grenze bleibt', json.loads((ORDNER / 'einrichten.json').read_text(encoding='utf-8'))['dateien']['01_unten.nc']['z_bezug']['grenze_mm'], .2)
shutil.rmtree(NAS)
print('ALLES GUT')

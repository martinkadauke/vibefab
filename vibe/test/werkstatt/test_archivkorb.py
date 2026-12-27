"""Put prints from the archive aside, delete them, restore them (werkstatt_archivkorb). In an invented NAS folder."""
import os
import sys
import tempfile
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_ablage as ABL
import werkstatt_archiv as A
import werkstatt_archivkorb as K
import werkstatt_film as FI
import werkstatt_gleich as GL
import werkstatt_meldungen as M

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


H = '3DPrint/history/2026/11/'
lauf = lambda t, roh, datei=None, film=None: dict(id='x%d' % t, t=t, e=t + 900, netto=900, z='fertig', drucker='X2D', roh=roh, datei=datei, film=film, sicher=True, eigen=None, name=roh, projekt='', film_min=1)
ein = lambda i, *l: dict(id=i, name=l[0]['roh'], platte=None, projekt='', laeufe=list(l), datei=l[0]['datei'], d={}, form='', such=l[0]['roh'].lower(), sicher=True)
M.drucker = lambda: {}
with tempfile.TemporaryDirectory() as t:
    nas = Path(t)
    ABL.NAS = A.V.NAS = nas
    ist('auf dem echten NAS bewegt ein Test nie etwas', True)
    for w in (H + '20261101Kasten.gcode.3mf', H + '20261101Kasten.mp4', H + '20261103Deckel.gcode.3mf', 'Projects/Dose/druck/01-Dose.gcode.3mf', '3DPrint/zeitraffer/2026/11/20261101Kasten.mp4', '3DPrint/zeitraffer/2026/11/20261101Kasten.jpg'):
        (nas / w).parent.mkdir(parents=True, exist_ok=True)
        (nas / w).write_bytes(w.encode())
    ist('der Zeitraffer liegt, wo er liegt', FI._druckziel(H + '20261101Kasten.mp4') == nas / '3DPrint/zeitraffer/2026/11/20261101Kasten.mp4', FI._druckziel(H + '20261101Kasten.mp4'))
    a, b, c = ein('a', lauf(100, 'Kasten', H + '20261101Kasten.gcode.3mf', H + '20261101Kasten.mp4')), ein('b', lauf(200, 'Deckel', H + '20261103Deckel.gcode.3mf')), ein('c', lauf(300, '01-Dose', 'Projects/Dose/druck/01-Dose.gcode.3mf'))
    alle = [c, b, a]
    K.DATEI.unlink(missing_ok=True)
    A._anstossen = lambda *q: None
    A._kurz = lambda x: dict(id=x['id'])
    A.finde = lambda i: next(x for x in A._lage['e'] if x['id'] == i)
    A._lage.update(e=list(alle), fehler=None, laeuft=False)
    ids = lambda art='', suche='': [x['id'] for x in A.stand(suche, 0, 40, art=art)['eintraege']]
    ist('am Anfang alles da, kein Schalter', ids() == ['c', 'b', 'a'] and A.stand()['neben'] == dict(archiv=0, korb=0, ohne=0))
    # mark 3D print files that are certain never to be repairable as they are
    leer, frisch = ein('leer', lauf(50, 'Nur im Protokoll')), ein('frisch', lauf(round(time.time()) - 600, 'Gerade erst'))
    A._lage['e'] = [frisch, *alle, leer]
    ist('ohne Druckdatei: nur, was sicher keine mehr bekommt', ids('ohne') == ['leer'] and A.stand()['neben']['ohne'] == 1, ids('ohne'))
    A._lage['e'] = list(alle)
    K.archivieren(['b'])
    ist('archiviert: aus der Liste, aber nicht weg', (ids(), ids('archiv')) == (['c', 'a'], ['b']) and (nas / H / '20261103Deckel.gcode.3mf').is_file())
    ist('auch in der Suche', ids(suche='deckel') == [] and ids('archiv', 'deckel') == ['b'])
    b['laeufe'].insert(0, lauf(900, 'Deckel', H + '20261103Deckel.gcode.3mf'))
    ist('noch einmal gedruckt: er steht wieder da', ids() == ['c', 'b', 'a'], ids())
    b['laeufe'].pop(0)
    K.archivieren(['b'], False)
    ist('zurückgeholt', ids() == ['c', 'b', 'a'])
    K.weg(['a', 'c'])
    ist('gelöscht: Datei, Aufnahme und Zeitraffer liegen im Papierkorb', ids() == ['b'] and not (nas / H / '20261101Kasten.gcode.3mf').exists() and not (nas / H / '20261101Kasten.mp4').exists() and not (nas / '3DPrint/zeitraffer/2026/11/20261101Kasten.jpg').exists()
        and len([f for f in (nas / '3DPrint/_papierkorb').rglob('*') if f.is_file()]) == 4, ids(), list((nas / '3DPrint').rglob('*')))
    ist('die Datei im Projekt bleibt beim Projekt', (nas / 'Projects/Dose/druck/01-Dose.gcode.3mf').is_file())
    k = K.korb()
    ist('im Papierkorb stehen beide', {e['name'] for e in k} == {'Kasten', '01-Dose'} and A.stand(art='korb')['neben']['korb'] == 2, k)
    ist('auch nach dem nächsten Einlesen', [x['id'] for x in K.fort(alle)] == ['b'])
    ist('ihre Aufnahme holt niemand noch einmal', K.geloescht(a['laeufe'][0]) and not K.geloescht(b['laeufe'][0]))
    K.zurueck([next(e['key'] for e in k if e['name'] == 'Kasten')])
    ist('zurückgeholt: alles liegt wieder, wo es war', (nas / H / '20261101Kasten.gcode.3mf').read_bytes() == (H + '20261101Kasten.gcode.3mf').encode() and (nas / '3DPrint/zeitraffer/2026/11/20261101Kasten.jpg').is_file() and [x['id'] for x in K.fort(alle)] == ['b', 'a'])
    A._lage['e'] = K.fort(alle)
    K.weg(['a'])
    K.endgueltig([e['key'] for e in K.korb() if e['name'] == 'Kasten'])
    ist('endgültig: die Dateien sind weg, die Ordner auch', not [f for f in (nas / '3DPrint/_papierkorb').rglob('*')] and [x['id'] for x in K.fort(alle)] == ['b'], [str(f) for f in (nas / '3DPrint/_papierkorb').rglob('*')])
    M.drucker = lambda: dict(z='druckt', name='Deckel')
    b['laeufe'][0]['e'] = None
    try:
        K.weg(['b'])
        ist('was gerade druckt, bleibt', False)
    except ValueError as e:
        ist('was gerade druckt, bleibt', 'druckt gerade' in str(e))
# ---- the gift box: printed under a name with its colour
ist('die Geschenkbox findet ihre Datei', [round(GL.verwandt(d, r), 2) >= .6 for d, r in (('geschenkbox-v2_3_band+schleife+enden_PETG-links_0.16mm.gcode.3mf', 'geschenkbox-v2_3_band+schleife_rosa_PETG-links_1h23'),
    ('geschenkbox-v2_2_deckel_PETG-links_0.20mm.gcode.3mf', 'geschenkbox-v2_2_deckel_lila_PETG-links_3h19'), ('geschenkbox-v2_1_box+katzenbild_PETG-2farbig-links_0.20mm.gcode.3mf', 'geschenkbox-v2_1_box+katzen_lila+schwarz_PETG-links_5h53'),
    ('geschenkbox-v1_2_deckel_PETG-links_0.20mm.gcode.3mf', 'geschenkbox-v2_2_deckel_lila_PETG-links_3h19'))] == [True, True, True, False])
print('ALLES GUT' if not schlecht else '%d SCHLECHT' % schlecht)
sys.exit(bool(schlecht))

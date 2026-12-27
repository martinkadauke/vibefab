"""A project designed here that has no folder on the server shows everything that exists for it on its page (e.g. eleven photos and a finished milling plan were there, but the page showed a gray box). CAD=1 bash vibe/test/pytest.sh test_eigenes_projekt.py"""
import json
import os
import sys
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
ORT = Path(os.environ['BOARD_WORK_DATA'])
os.environ['VIBE_NAS'] = str(ORT / 'nas')
(ORT / 'nas' / 'Projects').mkdir(parents=True, exist_ok=True)
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import cad_history as cad
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_cam as CAM
import werkstatt_dateien as D
import werkstatt_drei as DREI
import werkstatt_fraese as F
import werkstatt_ganzbild as G
import werkstatt_page as PAGE
import werkstatt_projekt as PT
import werkstatt_selbst as S
import werkstatt_uebernehmen as U
import werkstatt_vibemill as V

V.NAS = ABLAGE.NAS = ORT / 'nas'
F._leise = lambda weg, alter=0, sonst=None: [] if weg == '/api/mappen' else {} if 'status' in weg else sonst
D._protokoll, D._zustand = lambda: ({}, ''), lambda: None
D._merk['protokoll'] = dict(t=time.time(), d=1, laeuft=False)


def ist(name, ok, *mehr):
    if not ok:
        raise SystemExit('FEHLER %s %r' % (name, mehr))
    print('ok', name, flush=True)


def netz(l, b, h):
    e = [[x, y, z] for z in (0, h) for y in (0, b) for x in (0, l)]
    return dict(v=e, f=[[0, 2, 1], [1, 2, 3], [4, 5, 6], [5, 7, 6], [0, 1, 4], [1, 5, 4], [2, 6, 3], [3, 6, 7], [0, 4, 2], [2, 4, 6], [1, 3, 5], [3, 7, 5]])


def fassung(pid, schild, brett=(280, 195, 20)):
    """a new version of the design, as the agent would leave it"""
    with P.database() as db:
        head, doc = cad.rev(db, pid)
        doc = json.loads(json.dumps(doc))
        for k, name, mass in (('schild', 'Eichenschild', schild), ('brett', 'Eichenbrett', brett)):
            doc['parts'][k] = dict(name=name, position=[0, 0, 0], mesh=cad.store_asset(db, netz(*mass)), manufacturing=dict(process='CNC milling', material='Eiche'))
        r = cad.append(db, pid, head, doc, 'Probe', 'Probe', ['schild', 'brett'])
        db.commit()
    D._merk.pop('projekte', None)
    PT._wb.clear()
    return r


def foto(pid, rid, n=2):
    o = ABLAGE.projekt(pid, 'renders', 'deckbild')
    o.mkdir(parents=True, exist_ok=True)
    import base64
    for i in range(n):
        (o / ('%02d_schraeg.png' % i)).write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=='))
    (o / 'stand.json').write_text(json.dumps(dict(id='deckbild', state='fertig', images=['%02d_schraeg.png' % i for i in range(n)], revision=rid, v=rid)), encoding='utf-8')
    S._merke(pid, 'bild', rev=rid, code='2', t=1, fehler=[], versuche=1, nochmal=False)


with P.database() as db:
    pid = P.create(db, 'Wappen Probe')
    db.commit()
    D._merk.pop('projekte', None)
    name = V.project_name(db, pid)
b = PT.blatt(name)
ist('nur eine Idee: nichts wird versprochen, was niemand rechnet', (b['bilder'], b['foto'], b['form'], b['teile']) == ([], '', False, []), b)
import werkstatt_skizze as SK
SK._schreib(pid, dict(nr=1, name='Wappen', koerper=[dict(n='Schild', f='#aa8855', k='quader', g=[10, 10, 2], o=[0, 0, 0])]))
ist('gibt es erst die grobe Skizze, steht die da', PT.blatt(name)['skizze'] == pid)

r1 = fassung(pid, (170, 170, 17))
b = PT.blatt(name)
ist('gebaut, das Foto fehlt noch: es wird angekündigt', (b['bilder'], b['foto'], b['skizze']) == ([], 'kommt', pid), b)
with P.database() as db:
    db.execute("INSERT INTO project_message(project, nonce, text, state, created) VALUES (?, 'x', 'mehr', 'pending', ?)", (pid, time.time()))
    db.commit()
U._nachziehen()
b = PT.blatt(name)
ist('noch während der Agent baut, lässt es sich schon drehen', (b['form'], b['skizze'], b['formstand'] > 0) == (True, '', True), b)
ist('die Form für den Finger gibt es auch', DREI._ganz(name)[0] and G.modell(name).is_file())
foto(pid, r1)
b = PT.blatt(name)
ist('dann seine Fotos, unter derselben Adresse wie bei jedem Projekt', len(b['bilder']) == 2 and all(u.startswith('/werkstatt/bild?was=ganz&p=') for u in b['bilder']) and b['foto'] == '', b['bilder'])
from urllib.parse import parse_qs, urlsplit
q = parse_qs(urlsplit(b['bilder'][1]).query)
ist('und sie kommen auch', PAGE.datei('ganz', q)[0].startswith('image/') and len(PAGE.datei('ganz', q)[1]) > 20)
ist('die Seite aller Projekte nimmt dasselbe', G.bilder(name) == b['bilder'])
r2 = fassung(pid, (171, 170, 17))
U._nachziehen()
ist('hat es ein Foto, wartet das Modell, bis der Agent fertig ist', U._geschrieben(pid) == r1)
with P.database() as db:
    db.execute("UPDATE project_message SET state='done' WHERE project=?", (pid,))
    db.commit()
U._nachziehen()
ist('danach folgt es', U._geschrieben(pid) == r2)
ist('ein eigenes Projekt gilt nicht als übernommen', not U.zu(pid) and U.eigen(name) == pid)

t = {x['modell']: x for x in b['teile']}
ist('was gefräst wird, steht unter Teile, auch ohne Auftrag an der Fräse', set(t) == {'Eichenschild', 'Eichenbrett'} and all(x['geh']['url'] == '/p/%s/#vibe=fertigen' % pid and x['text'] == 'Wird gleich gerechnet' and x['z'] == 'offen' for x in t.values()), t)
S._merke(pid, 'fraesen', rev=r2, code=CAM._code(), t=1, fehler=['Eichenbrett: Das Teil ist zu groß für die Fräse.'], versuche=2, nochmal=True)
PT._wb.clear()
t = {x['modell']: x for x in PT.blatt(name)['teile']}
ist('und warum etwas nicht geht, steht dabei', t['Eichenbrett']['z'] == 'schlecht' and t['Eichenbrett']['text'].startswith('Zu groß für die Fräse') and t['Eichenschild']['z'] == 'offen', t)

ist('das Projektfoto wird nicht noch ein zweites Mal gemacht', name not in [n for n, _ in G.offen()])
with P.database() as db:
    db.execute('UPDATE project SET archived=? WHERE id=?', (time.time(), pid))
    db.commit()
    S._merke(pid, 'bild', rev=0)
    ist('im Archiv wird kein Foto mehr angekündigt', not S.bildkommt(db, pid))
(U.MODELLE / 'weg').mkdir()
U._gesehen.clear()
U._nachziehen()
ist('was zu keinem Projekt mehr gehört, geht', not (U.MODELLE / 'weg').exists() and (U.MODELLE / pid).is_dir())
print('ALLES GUT')

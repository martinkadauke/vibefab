"""The milling plan from the server's side (werkstatt_cam, werkstatt_laser): letters, edges, the laser's values, the board turned over, both sides to the mill. A data folder of its own, the runner started
here instead of on the compute server, vibemill and Claude only pretended: nothing leaves the folder and nothing is sent.

    /opt/agent/bin/python3 -B test_cam_server.py          (the server's Python; the runner and the little part are made by CADPY, /opt/boardcad/bin/python)
About two minutes"""
import contextlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import types
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
HIER = Path(__file__).resolve().parent
WORK = next((o for o in (HIER / 'work', HIER, *(p / 'v10' / 'work' for p in HIER.parents)) if (o / 'werkstatt_cam.py').is_file()), HIER)          # (beside this file, or in the repo's v10/work)
T = Path(tempfile.mkdtemp(prefix='cam-server-'))
W, NAS, CADPY, PID = T / 'werk', T / 'nas', os.environ.get('CADPY', '/opt/boardcad/bin/python'), 'a' * 20
(W / 'werkstatt').mkdir(parents=True)
(W / 'projects').mkdir()
os.environ.update(BOARD_WORK_DATA=str(W), VIBE_NAS=str(NAS), VIBEMILL_URL='')
os.environ.setdefault('VIBEMILL_CODE', '/vibemill')
sys.path[:0] = [str(WORK), *([] if (WORK / 'projects.py').is_file() else ['/app/v10/work'])]
import cam_plan          # noqa: E402,F401  (these first: modules of a running server put their own folder in front)
import werkstatt_ablage          # noqa: E402,F401
sys.path.insert(0, str(WORK))
import werkstatt_laser as L          # noqa: E402
import werkstatt_cam as C          # noqa: E402
import werkstatt_ki          # noqa: E402

with contextlib.closing(sqlite3.connect(W / 'projects/index.sqlite')) as q:
    q.execute('CREATE TABLE project (id TEXT, name TEXT, archived TEXT, created TEXT)')
    q.execute('INSERT INTO project VALUES (?, ?, NULL, 1)', (PID, 'Geschenk Probe'))
    q.commit()


@contextlib.contextmanager
def db():
    with contextlib.closing(sqlite3.connect(W / 'projects/index.sqlite')) as d:
        d.row_factory = sqlite3.Row
        yield d


HOLZ = ['Eiche-Leimholz 20 mm']
C.P.database = db
C._teil = lambda d, pid, key: dict(id=key, name='Kästchen', rev=1, material=HOLZ[0], form='f' * 16, um=dict(selbst=False, spannt=None, gravuren=[]))
C.V.part_stl = lambda d, pid, key: (1, key, (T / 'teil.stl').read_bytes(), [1, 1, 1])
C.V.project_name = lambda d, pid: C.ABLAGE.ordnername(pid, None)
C._unterlage, C._form, C.UM.umfeld, C.cad.rev = lambda: "bett", lambda *a: "f" * 16, lambda *a: dict(selbst=False, spannt=None, gravuren=[]), lambda d, pid: (1, dict(parts={}))
auftraege, rufe, antwort, sagt = {}, [], [], {}


def rk(args, cwd=None, zeit=0):
    if args[0] == 'lauf':
        i, jid = args.index('--'), uuid.uuid4().hex
        auftraege[jid] = (cwd, subprocess.Popen([CADPY, '-B', *args[i + 2:]], cwd=cwd, env={'PATH': '/usr/bin:/bin', 'HOME': str(T), 'MPLCONFIGDIR': str(T)}, stdout=open(cwd / 'raus.txt', 'w'), stderr=open(cwd / 'err.txt', 'w')))
        return 0, dict(id=jid, zustand='laeuft')
    if args[0] == 'zustand':
        c, p = auftraege[args[1]]
        z = 'laeuft' if p.poll() is None else 'fertig' if not p.returncode else 'fehlgeschlagen'
        return 0, dict(id=args[1], zustand=z, stdout=(c / 'raus.txt').read_text(), stderr=(c / 'err.txt').read_text()[-900:])
    if args[0] == 'abbrechen':
        auftraege[args[1]][1].kill()
    return 0, {}


def nimm(ziel, titel):
    rufe.append(dict(ordner=str(ziel), titel=titel))
    a = antwort.pop(0) if antwort else '_bereit/' + Path(ziel).name
    if isinstance(a, Exception):
        raise a
    return a


echt, C._rk, C._nimm = C._nimm, rk, nimm
leer = dict(op='', feld='', zahl=0, text='', x=0, y=0, drehung=0, breite=0, hoehe=0, nr=-1, vor='')
werkstatt_ki.frage = lambda system, text, schema, bilder=(), aufwand='': (sagt.update(system=system, text=text), dict(aenderungen=[dict(leer, **a) for a in sagt['a']], antwort='Gemacht.', frage='', antworten=[]))[1]


class Antwort:
    def _send(self, code, d, *a):
        self.code, self.d = code, json.loads(json.dumps(d))

    def send_response(self, c):
        self.code = c

    def send_header(self, *a):
        pass

    def end_headers(self):
        pass
    wfile = types.SimpleNamespace(write=lambda b: None)


def GET(sub, **q):
    h = Antwort()
    C.http(h, None, PID, sub, False, None, {k: [str(v)] for k, v in q.items()})
    return h.d


def POST(sub, **r):
    h = Antwort()
    with db() as d:
        C.http(h, d, PID, sub, True, r, {})
    return h.d


def warte(teil):
    while (C.job(PID, teil)['rechnet'] or {}).get('z') == 'laeuft':
        time.sleep(.1)
    j = C.job(PID, teil)['rechnet']
    return (j or {}).get('fehler') or ''


def rechne(teil, art='schau'):
    POST('cam/rechnen', teil=teil, art=art)
    f = warte(teil)
    return f or GET('cam', teil=teil)


def aendere(teil, *e):
    return POST('cam/aendern', teil=teil, edits=list(e))


def sag(teil, *a):
    sagt['a'] = a
    POST('cam/sagen', teil=teil, text='…')
    while C.job(PID, teil)['redet']['z'] == 'laeuft':
        time.sleep(.05)
    r = C.job(PID, teil)['redet']
    time.sleep(.2)
    warte(teil), warte(C._haupt(teil))
    return r


def nein(fn):
    try:
        fn()
    except (ValueError, RuntimeError, LookupError) as e:
        return str(e)
    return ''


alle = []


def pruef(was, gut, mehr=''):
    alle.append(bool(gut))
    print('ok    ' if gut else 'FEHLER', was, mehr if mehr or gut else '', flush=True)


def main():
    subprocess.run([CADPY, '-B', '-c', 'import sys; sys.path[:0] = [%r, %r]\nimport cadquery as cq\nfrom test_cam_abhilfe import stl\nt = lambda x, y, l, b, a, z: cq.Workplane("XY", origin=(x, y, a)).rect(l, b, centered=False).extrude(z).edges("|Z").fillet(3)\n'
                    'k = cq.Workplane("XY").box(70, 44, 10, centered=False).edges("|Z").fillet(5).cut(t(38, 6, 26, 32, 7, 20)).cut(t(8, 6, 14, 20, -1, 5))\nstl(k, %r)' % (str(HIER), str(WORK), str(T / 'teil.stl'))], check=True)
    d = rechne('kasten')
    pruef('Vorschlag', d['frisch'] and [o['art'] for o in d['plan']['operationen']][-1] == 'freischneiden' and 'seiten' not in d, [o['art'] for o in d['plan']['operationen']])
    # ---- the compute server is new and nobody touched the proposal: then it proposes anew (a hexagon otherwise kept the holding tabs from the previous day, and the current checker rejected them)
    q = C._lies(PID, 'kasten')
    pruef('Ein Vorschlag weiß, welcher Rechner ihn gemacht hat', q['versionen'][0].get('code') == C._code() and not C.vorschlag_alt(q))
    q['versionen'][0]['code'] = 'gestern'
    next(o for o in q['versionen'][0]['plan']['operationen'] if o['art'] == 'freischneiden')['stege'] = [dict(x=1.0, y=-1.0, breite=6.2, hoehe=1.0)]
    C._schreib(PID, 'kasten', q)
    pruef('Der von gestern gilt als überholt', C.vorschlag_alt(q))
    d = rechne('kasten')
    q = C._lies(PID, 'kasten')
    pruef('und wird durch einen neuen ersetzt, nicht nachgerechnet', len(q['versionen']) == 1 and q['versionen'][0]['code'] == C._code() and d['frisch'] and not any(s.get('breite') == 6.2 for s in next(o for o in d['plan']['operationen'] if o['art'] == 'freischneiden').get('stege') or []), q['versionen'][0].get('code'))
    q2 = json.loads(json.dumps(q))
    q2['versionen'][0]['code'] = 'gestern'
    q2['versionen'].append(dict(q2['versionen'][0], n=2, was='Haltesteg'))
    pruef('Was er geändert hat, bleibt', not C.vorschlag_alt(q2) and not C.vorschlag_alt(dict(q2, versionen=q2['versionen'][:1], abgegeben=dict(mappe='x'))) and not C.vorschlag_alt(dict(q2, versionen=q2['versionen'][:1], verlauf=[dict(wer='er', text='x')])))
    pruef('Laser: Eiche ist geschätzt, wie Massaranduba und schwächer', d['laser']['holz'] == 'Eiche' and d['laser']['wert']['geschaetzt'] == 'Massaranduba' and 0 < d['laser']['wert']['s'] < 1, d['laser']['wert'])
    r = sag('kasten', dict(was='neu', feld='beschriften', text='Für Oma\\nErika'), dict(was='feld', op='neu', feld='wo', text='vorn links'), dict(was='feld', op='neu', feld='hoehe', zahl=3.5), dict(was='neu', feld='fase', zahl=.8))
    d = GET('cam', teil='kasten')
    b, f = (next((o for o in d['plan']['operationen'] if o['art'] == a), {}) for a in ('beschriften', 'fase'))
    pruef('Worte: Schrift und Fase dazu, eine Fassung', r['z'] == 'fertig' and b.get('text') == 'Für Oma\nErika' and b.get('wo') == 'vorn links' and b.get('hoehe') == 3.5 and f.get('breite') == .8 and len(d['versionen']) == 2, (r['antwort'], d['versionen'][-1]['was']))
    pruef('Was Claude liest', all(w in sagt['text'] for w in ('LASER: auf Eiche noch nicht gemessen', 'SEINE SPITZEN FRÄSER', 'Gefräst wird nur von oben')) and 'beschriften' in sagt['system'])
    lt = [q for q in d['ergebnis']['funde'] if q.get('extra') == 'lasertest']
    pruef('Ohne Lasertest wird mit dem geschätzten Wert gelasert, ein Hinweis führt zum Test', lt and lt[0]['stufe'] == 'hinweis' and 'noch nicht gemessen' in lt[0]['text'] and any(q['werkzeug'] == 'laser' for q in d['ergebnis']['dateien']), [q['text'] for q in d['ergebnis']['funde']])
    # ---- the laser's value
    h1 = C._key(C._plan(C._lies(PID, 'kasten')), 'f' * 16)
    pruef('Falsches Feld wird abgelehnt', nein(lambda: POST('cam/laserwert', teil='kasten', f=1500, feld=3)) and nein(lambda: POST('cam/laserwert', teil='kasten', f=1000, feld=17)))
    d = POST('cam/laserwert', teil='kasten', f=1000, feld=13)
    pruef('Getipptes Feld gilt für Eiche', {k: v for k, v in d['laser']['wert'].items() if v is not None} == dict(s=.44, f=1000, quelle='Eiche, Lasertest %s' % time.strftime('%d.%m.%Y'), eigen=True) and not d['frisch'] and C._key(C._plan(C._lies(PID, 'kasten')), 'f' * 16) != h1, d['laser']['wert'])
    d = rechne('kasten')
    pruef('Jetzt wird zuerst gelasert', d['ergebnis']['dateien'][0]['werkzeug'] == 'laser' and d['plan']['operationen'][0]['art'] == 'beschriften' and d['frisch'], [q['datei'] for q in d['ergebnis']['dateien']])
    HOLZ[0] = 'MDF'
    pruef('MDF ist gemessen, Eiche gilt dort nicht', L.werte(dict(material=dict(name='MDF 18')))['s'] == .8 and L.werte(dict(material=dict(name='Birke Multiplex'))).get('geschaetzt') == 'Birke' and L.werte(dict(material=dict(name='Acryl'))).get('s') is None and L.werte(dict(material=dict(name='Sperrholz Birke')))['s'] == .85)
    HOLZ[0] = 'Eiche-Leimholz 20 mm'
    # ---- by hand
    n = len(d['versionen'])
    d = aendere('kasten', dict(was='ort', op=b['id'], x=20, y=9, hoehe=4))
    d = aendere('kasten', dict(was='ort', op=b['id'], x=21, y=9.5, hoehe=4))
    pruef('Zweimal gezogen ist eine Fassung', len(d['versionen']) == n + 1 and d['versionen'][-1]['was'] == 'Schrift verschoben')
    pruef('Grenzen', aendere('kasten', dict(was='feld', op=f['id'], feld='breite', zahl=9))['sagt'] and nein(lambda: aendere('kasten', dict(was='feld', op=b['id'], feld='schrift', text='Comic'))) and nein(lambda: aendere('kasten', dict(was='feld', op=f['id'], feld='werkzeug', text='gravur_30_03'))))
    d = POST('cam/zurueck', teil='kasten', n=1)
    pruef('Zurück auf den Vorschlag', d['frisch'] and not any(o['art'] in ('beschriften', 'fase') for o in d['plan']['operationen']))
    # ---- the side below
    d = rechne('kasten')
    k = next((q for q in d['ergebnis']['funde'] if q['kenn'] == 'unter'), {})
    pruef('Unten ist etwas: Knopf', (k.get('tun') or {}).get('text') == 'Unterseite mitfräsen', k.get('text'))
    pruef('Unterseite ohne Wenden gibt es nicht', nein(lambda: GET('cam', teil='kasten~unten')) and nein(lambda: POST('cam/rechnen', teil='kasten~unten')))
    aendere('kasten', *k['tun']['edits'])
    u = rechne('kasten~unten')          # (at once the side below, before anybody has looked at the one above again: that one is computed first by itself)
    d = GET('cam', teil='kasten')
    pruef('Gleich zur Unterseite: die Oberseite wird vorher mitgerechnet', isinstance(u, dict) and u['frisch'] and d['frisch'], u if isinstance(u, str) else '')
    pruef('Der Hinweis ist weg, zwei Seiten', d['frisch'] and not any(q['kenn'] == 'unter' for q in d['ergebnis']['funde']) and [s['unten'] for s in d['seiten']] == [True, False], [q['text'] for q in d['ergebnis']['funde']])
    u = rechne('kasten~unten')
    pruef('Vorschlag für die Unterseite', u['frisch'] and u['plan']['operationen'] and not any(o['art'] == 'freischneiden' for o in u['plan']['operationen']) and len(u['versionen']) == len(d['versionen']), [o['art'] for o in u['plan']['operationen']])
    B = d['plan']['brett']['B']
    pruef('Gespiegelt über die lange Kante', abs(u['ergebnis']['lage']['x'] - d['ergebnis']['lage']['x']) < .01 and abs(u['ergebnis']['lage']['y'] + d['ergebnis']['lage']['y'] + 44 - B) < .01, (u['ergebnis']['lage'], d['ergebnis']['lage'], B))
    pruef('Brett und Lage gehören zur Oberseite', nein(lambda: aendere('kasten~unten', dict(was='lage', x=30, y=30))) and nein(lambda: aendere('kasten~unten', dict(was='neu', art='freischneiden'))))
    o = u['plan']['operationen'][0]
    aendere('kasten~unten', dict(was='feld', op=o['id'], feld='tempo', text='vorsichtig'))
    u, d = GET('cam', teil='kasten~unten'), GET('cam', teil='kasten')
    pruef('Unten geändert: nur unten ist neu zu rechnen, eine Fassung für beide', not u['frisch'] and d['frisch'] and len(u['versionen']) == len(d['versionen']) and u['n'] == d['n'])
    aendere('kasten', dict(was='lage', x=20.0, y=20.0))
    pruef('Oben verschoben: beide sind neu zu rechnen', not GET('cam', teil='kasten')['frisch'] and not GET('cam', teil='kasten~unten')['frisch'])
    pruef('Ungeprüft geht nichts an die Fräse', 'Erst prüfen' in nein(lambda: POST('cam/abgeben', teil='kasten')))
    POST('cam/rechnen', teil='kasten', art='voll')
    x = warte('kasten') + warte('kasten~unten')
    d = GET('cam', teil='kasten')
    pruef('Prüfen prüft beide Seiten', not x and all(s['geprueft'] and s['ok'] for s in d['seiten']), (x, d['seiten']))
    # ---- to the mill
    NAS.mkdir()
    (NAS / 'Projects').mkdir()

    def gib(teil='kasten'):
        POST('cam/abgeben', teil=teil)
        while (C.job(PID, teil)['gibt'] or {}).get('z') == 'laeuft':
            time.sleep(.05)
        return C.job(PID, teil)['gibt']
    antwort[:] = ['_bereit/eins', RuntimeError('Die Prüfung lehnt den Job ab: 01: Z22')]
    g = gib()
    lies = lambda: sorted(p.name for p in next(NAS.glob('Projects/*/fraesen')).iterdir())
    pruef('Die zweite Seite abgelehnt: die erste bleibt, die zweite ist weg', g['z'] == 'fehler' and 'lehnt' in g['fehler'] and len(lies()) == 1 and 'unterseite' in lies()[0] and not GET('cam', teil='kasten').get('abgegeben'), (g['fehler'], lies()))
    n = len(rufe)
    g = gib('kasten~unten')
    m = {p.name: json.loads((p / 'mappe.json').read_text(encoding='utf-8')) for p in next(NAS.glob('Projects/*/fraesen')).iterdir()}
    pruef('Nochmal: nur die zweite geht noch hin', g['z'] == 'fertig' and g['mappe'] == '_bereit/eins' and len(rufe) == n + 1 and 'oberseite' in rufe[-1]['ordner'] and len(m) == 2, sorted(v['titel'] for v in m.values()))
    pruef('Reihenfolge am Namen', sorted(v['name'] for v in m.values())[0].endswith('1_Unterseite') and sorted(m)[0].startswith('k') and GET('cam', teil='kasten')['abgegeben'] == '_bereit/eins', sorted(v['name'] for v in m.values()))
    gib()
    pruef('Noch einmal getippt: kein neuer Auftrag', len(rufe) == n + 1)
    a = GET('cam/liste')['kasten']
    pruef('Liste der Teile', a['geprueft'] and a['ok'] and a['mappe'] == '_bereit/eins' and not a['alt'] and a['minuten'] > 5, a)
    r = sag('kasten~unten', dict(was='wenden', zahl=0))
    d = GET('cam', teil='kasten')
    pruef('Nur von oben, gesagt vor der Unterseite', r['z'] == 'fertig' and 'seiten' not in d and nein(lambda: GET('cam', teil='kasten~unten')) and d['ergebnis'], d['versionen'][-1])
    d = aendere('kasten', dict(was='wenden', zahl=1))
    pruef('Wieder an: die Schritte von unten sind noch da', GET('cam', teil='kasten~unten')['plan']['operationen'][0]['f'] < 1000)
    # ---- the strip, and this one for real: checked, finished, on the mill's list (werkstatt_abschluss.py)
    import werkstatt_abschluss as AB
    C._nimm, AB.laden = echt, lambda mid, *a: rufe.append(mid)
    (NAS / 'CNC' / '_bereit').mkdir(parents=True)
    r = POST('cam/lasertest', teil='kasten')
    while L.stand(dict(material=dict(name='Eiche')))['test']['z'] == 'laeuft':
        time.sleep(.2)
    s = GET('cam/laser', teil='kasten')
    o = next(NAS.glob('Projects/*/fraesen/lasertest*'))
    pruef('Lasertest als eigener Auftrag', s['test']['z'] == 'fertig' and s['test']['mappe'].startswith('_bereit/') and {'01_lasertest.nc', 'EINRICHTEN.md', 'mappe.json', 'pruefung.json'} <= {p.name for p in o.iterdir()}, s['test'])
    auftrag = NAS / 'CNC' / str(s['test'].get('mappe'))
    pruef('Er liegt fertig für die Fräse da: Programm, Anleitung', (auftrag / 'makera' / '01_lasertest.nc').is_file() and any(f.suffix == '.pdf' for f in auftrag.iterdir()) and rufe[-1] == s['test']['mappe'], [f.name for f in auftrag.iterdir()] if auftrag.is_dir() else None)
    pruef('Was die Prüfung gesehen hat, wird nicht zweimal geprüft', AB.geprueft(o))
    (o / '01_lasertest.nc').write_text((o / '01_lasertest.nc').read_text(encoding='utf-8') + '(anders)\n', encoding='utf-8')
    pruef('Ist eine Datei danach geändert, zählt das nicht mehr', not AB.geprueft(o))
    # ---- right through on the spoil board: the measured map belongs to the mark of a result, never into the plan
    import werkstatt_fraese as F
    karte = lambda zeit, steil, gueltig=True: dict(zeit=zeit, gueltig=gueltig, punkte=[[x, y, round((x - 40) * steil, 3)] for x in range(6, 300, 30) for y in range(6, 200, 30)])
    da = dict(a=dict(karte=karte('A', .004)))
    F._leise = lambda weg, alter, sonst=None: da['a'] if weg == '/api/opferplatte' and da['a'] else sonst
    marke = lambda: C._key(C._plan(C._lies(PID, 'platte')), 'f' * 16)
    rechne('platte')
    bett = marke()
    da['a'] = dict(karte=karte('B', .001))
    pruef('Auf dem Bett zählt die Karte nicht', marke() == bett)
    aendere('platte', dict(was='unterlage', text='platte'), dict(was='halten', text='stege'))
    d = rechne('platte')
    e, erste = d['ergebnis'], marke()
    pruef('Auf der Platte wird mit ihrer Karte gerechnet', d['frisch'] and e['mdf']['karte'] and 0 < e['mdf']['unter'] < .3 and abs(e['boden'] + d['plan']['brett']['T_max'] + e['mdf']['unter']) < .02, (e.get('mdf'), e['boden'], d['plan']['brett']))
    pruef('Und sie steht nicht im Plan', 'mdf' not in d['plan'] and 'punkte' not in json.dumps(C._lies(PID, 'platte')))
    da['a'] = None
    pruef('vibemill stumm: es gilt die letzte', marke() == erste)
    da['a'] = dict(karte=karte('C', .02))
    pruef('Neu vermessen: neu zu rechnen', marke() != erste and not GET('cam', teil='platte')['frisch'])
    d = rechne('platte')
    pruef('Schief: tiefer hinein, aber gesagt', d['frisch'] and d['ergebnis']['mdf']['bis'] > .5, d['ergebnis'].get('mdf'))
    da['a'] = dict(karte=karte('C', .02, False))
    d = rechne('platte')
    pruef('Karte gilt nicht mehr: gerechnet wie ungemessen, mit Hinweis', d['frisch'] and not d['ergebnis']['mdf']['karte'] and [q['stufe'] for q in d['ergebnis']['funde'] if q['kenn'] == 'mdf_karte'] == ['hinweis'], d['ergebnis'].get('mdf'))
    time.sleep(1.5)
    pruef('Nichts liegen gelassen', not list(C.ABLAGE.zwischen('arbeit').iterdir()), list(C.ABLAGE.zwischen('arbeit').iterdir()))


if __name__ == '__main__':
    try:
        main()
        print('%d Prüfungen, %d Fehler' % (len(alle), len([g for g in alle if not g])))
    finally:
        if os.environ.get('BEHALTEN'):
            shutil.rmtree(os.environ['BEHALTEN'], ignore_errors=True)
            shutil.copytree(T, os.environ['BEHALTEN'])
        shutil.rmtree(T, ignore_errors=True)
    sys.exit(0 if alle and all(alle) else 1)

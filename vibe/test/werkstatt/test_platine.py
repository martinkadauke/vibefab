"""The button under the finished board: until now only the agent could send it to the mill or into an order package. With a simulated Kelvin and a simulated vibemill. pytest.sh test_platine.py"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_ablage as ABLAGE
import werkstatt_kelvin as K
import werkstatt_platine as PL
import werkstatt_vibemill as V

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


def wirft(name, fn, wort):
    try:
        fn()
        ist(name, False, 'ging durch')
    except ValueError as e:
        ist(name, wort in str(e), e)


PCB = '''(kicad_pcb (version 20241229) (generator "test")
 (net 0 "") (net 1 "GND")
 (footprint "Conn:Pin" (layer "F.Cu") (at 10 10) (property "Reference" "J1") (property "Value" "Pin")
  (pad "1" thru_hole circle (at 0 0) (size 2 2) (drill 0.9) (layers "*.Cu") (net 1 "GND")))
 (gr_line (start 0 0) (end 40 0) (layer "Edge.Cuts") (width 0.1)) (gr_line (start 40 0) (end 40 30) (layer "Edge.Cuts") (width 0.1))
 (gr_line (start 40 30) (end 0 30) (layer "Edge.Cuts") (width 0.1)) (gr_line (start 0 30) (end 0 0) (layer "Edge.Cuts") (width 0.1))
 (segment (start 10 10) (end 30 10) (width 0.8) (layer "B.Cu") (net 1)))'''
t = Path(tempfile.mkdtemp())
PID, NAME = 'c' * 20, 'probe'
PL.PCB = t / 'pcb'
ABLAGE.EIGEN, ABLAGE.NAS = t / 'eigen', t / 'nas'
(PL.PCB / PID / NAME).mkdir(parents=True)
(t / 'nas').mkdir()
f = PL.PCB / PID / NAME / (NAME + '.kicad_pcb')
f.write_text(PCB, encoding='utf-8')
ABLAGE.platinen = lambda pid, db, anlegen=False: (t / 'nas' / 'Projects' / 'Probe' / 'platinen', (t / 'nas' / 'Projects' / 'Probe' / 'platinen').mkdir(parents=True, exist_ok=True))[0]
V.project_name = lambda db, pid: 'Probe'
PL.bild = lambda *a: (_ for _ in ()).throw(RuntimeError('kein Kelvin'))
rufe, geht = [], dict(rechnung=True, bereit=True)


def cli(pid, args, timeout=0):
    o = PL.PCB / pid / args[args.index('-o') + 1]
    o.mkdir(parents=True, exist_ok=True)
    (o / ('probe-pcbway.zip' if args[1] == 'fab' else 'x.gbr')).write_bytes(b'PK\x05\x06' + bytes(18))
    return dict(code=0)


K.cli = cli
PL._an_vibemill = lambda db, pid, name, nas: (time.sleep(.3), dict(id='v1', state='fertig', result=dict(ok=True)) if geht['rechnung'] else dict(id='v1', state='fertig', result=dict(ok=False, fehler=['Bahn zu nah am Rand'])))[1]
echt = V.hand_in
V.hand_in = lambda db, pid, vid: (rufe.append(vid), (dict(name=NAME), dict(bereit=geht['bereit'], mappe='_bereit\\Probe_platine', fehlt=['Umriss fehlt'])))[1]


def warte():
    for _ in range(200):
        s = PL.fertigung(PID, NAME)
        if s['z'] != 'laeuft':
            return s
        time.sleep(.05)


ist('noch nichts daraus gemacht', PL.fertigung(PID, NAME) == dict(z='nichts'))
wirft('erst wählen', lambda: PL.machen(PID, NAME), 'fräsen oder bestellen')
PL.weiche(PID, NAME, dict(zweck='Probe', stueckzahl=1, teile=[dict(typ='Stift', gehaeuse='THT', raster_mm=2.54)], groesse_mm=[40, 30], netze=1), 'fraesen')
s = PL.machen(PID, NAME)
ist('der Knopf fängt an und sagt, was er tut', s['z'] == 'laeuft' and s['schritt'] == 'Zeichnet die Fertigungsdaten', s)
ist('zweimal getippt: einmal gemacht', PL.machen(PID, NAME)['z'] == 'laeuft')
s = warte()
ist('daraus ist ein Auftrag geworden', s['z'] == 'fertig' and s['mappe'] == '_bereit/Probe_platine' and not s['alt'] and rufe == ['v1'], s)
f.write_text(PCB.replace('(end 30 10)', '(end 28 10)'), encoding='utf-8')
ist('ist die Platine danach geändert, zählt er nicht mehr', PL.fertigung(PID, NAME)['alt'])
geht['rechnung'] = False
PL.machen(PID, NAME)
s = warte()
ist('lässt sie sich nicht rechnen, steht der Grund da, und nichts geht an die Fräse', s['z'] == 'fehler' and 'Bahn zu nah am Rand' in s['text'] and len(rufe) == 1, s)
PL.weiche(PID, NAME, None, 'bestellen')
PL.machen(PID, NAME)
s = warte()
ist('bestellen: das Paket ist da', s['z'] == 'fertig' and s['zip'] and PL.paket(PID, NAME).suffix == '.zip' and s['art'] == 'bestellen', s)
ist('und was er im Laden einstellt, in dessen Worten', s['angaben'][0] == ['Size', '40 × 30 mm'] and ['Quantity', '5'] in s['angaben'] and ['Surface finish', 'HASL lead free'] in s['angaben'], s)
ist('dasselbe steht im Paket', 'Size 40 × 30 mm, Quantity 5' in next(t.rglob('*-v*/LIESMICH.txt')).parent.parent.joinpath(sorted(p.name for p in t.rglob('*-v*') if p.is_dir())[-1], 'LIESMICH.txt').read_text(encoding='utf-8'))
z = PL._zettel(PID, NAME)
z.write_text(json.dumps(dict(json.loads(z.read_text()), zip='/etc/passwd')))
try:
    PL.paket(PID, NAME)
    ist('nur Dateien vom NAS gehen hinaus', False)
except ValueError:
    ist('nur Dateien vom NAS gehen hinaus', True)
# ---- what the user says about the board: sent to the agent with the selection and images (same field as for the model)
import werkstatt_edit
import werkstatt_stufe
ging = []
werkstatt_stufe.send = lambda db, pid, text, art: ging.append((text, art)) or dict(ok=True)
werkstatt_edit._anhaenge = lambda pid, ids: ['skizze.jpg'] if ids else []
PL.frage(None, PID, dict(brett=NAME, text='Näher an den Rand', auswahl=[dict(ref='J1', wert='Pin', fp='Conn:Pin', x=10, y=10, seite='F')], dateien=['a1']))
PL.frage(None, PID, dict(brett=NAME, text='Breiter'))
ist('Worte, Auswahl und Bild kommen an', ging[0][1] == 'cad' and ging[0][0].startswith('Näher an den Rand') and 'Bauteil J1' in ging[0][0] and 'skizze.jpg' in ging[0][0], ging)
ist('ohne Bild steht auch keins da', 'anhang' not in ging[1][0], ging)
# ---- switching: the agent only steps in when the board violates the rules of the other route (it used to start silently every time, for up to four minutes, and changed a good board)
ging.clear()
r = [PL.umstellen(None, PID, NAME, w) for w in ('fraesen', 'bestellen', '', 'fraesen')]
ist('sie passt für beides: keiner läuft los', not ging and [x['agent'] for x in r] == [False] * 4 and [x['art'] for x in r] == ['fraesen', 'bestellen', 'fraesen', 'fraesen'], r, ging)
f.write_text(PCB.replace('(width 0.8)', '(width 0.3)'), encoding='utf-8')
r = PL.umstellen(None, PID, NAME, 'fraesen')
ist('zu dünne Bahn: er kommt und weiß, was es ist', r['agent'] and len(ging) == 1 and 'dünnste Bahn 0.30 mm' in ging[0][0] and 'nur das' in ging[0][0], r, ging)
PL.umstellen(None, PID, NAME, 'bestellen')
ist('zum Bestellen reicht sie', len(ging) == 1, ging)
# ---- the user's image is shown only while something is changed and not yet saved (it used to stay over the board and swallowed the next tip)
v = PL.PCB / PID / '.vibe'
(v / 'live').mkdir(parents=True)
schreibt = lambda **k: (v / 'verlauf.jsonl').open('a').write(json.dumps(dict(k, t=round(time.time(), 1), art='ende')) + '\n')
bild = lambda: (v / 'live' / ('%d.png' % (time.time() * 1000))).write_bytes(b'\x89PNG\r\n\x1a\n')
schreibt(werkzeug='render', gespeichert=False, fehler=False)
bild()
ist('nur geschaut: kein Bild', PL.live(PID) is None, PL.live(PID))
schreibt(werkzeug='do', gespeichert=False, fehler=False, warum='Dreht R1')
ist('geändert, aber noch kein Bild davon', PL.live(PID) is None or time.time() - PL.live(PID)['t'] < 1, PL.live(PID))
time.sleep(.7)
schreibt(werkzeug='do', gespeichert=False, fehler=False, warum='Dreht R1')
bild()
ist('geändert und angesehen: das zeigt die Seite', (PL.live(PID) or {}).get('warum') == 'Dreht R1', PL.live(PID))
schreibt(werkzeug='do', gespeichert=True, fehler=False)
ist('gespeichert: die Platine selbst', PL.live(PID) is None, PL.live(PID))
# ---- "Finish" knows about the board, even when the model has no part of it
u = PL.uebersicht(PID)
ist('eine Platine mit Größe, Teilen und Stand', len(u) == 1 and u[0]['groesse'] == [40, 30] and u[0]['teile'] == 1 and u[0]['titel'] == 'Bestellen' and u[0]['fertigung']['z'] == 'fertig' and u[0]['fertigung']['alt'] and u[0]['sagt'] == 'Probe' and u[0]['bild'] == 0, u)
# ---- values as people say them
import werkstatt_schaltplan as SP
for ref, a, b in (('R2', '10', '10 Ω'), ('R1', '1k', '1 kΩ'), ('R3', '4k7', '4,7 kΩ'), ('R4', '0R1', '0,1 Ω'), ('R5', '270R', '270 Ω'), ('R6', '10k 1%', '10 kΩ 1%'), ('R7', '10 kΩ', '10 kΩ'), ('C1', '100n', '100 nF'), ('C2', '470uF 16V', '470 µF 16V'), ('C3', '4u7', '4,7 µF'), ('L1', '10u', '10 µH'),
                  ('D1', 'IR 940nm', 'IR 940nm'), ('Q1', 'BC337', 'BC337'), ('J8', 'Ruecklichter', 'Rücklichter'), ('R9', '', ''), ('R10', 'NTC', 'NTC')):
    ist('Wert %s %s' % (ref, a or 'leer'), SP.wert(ref, a) == b, SP.wert(ref, a))
f.write_text(PCB.replace('"J1"', '"R2"').replace('"Pin"))', '"10"))').replace('(property "Value" "Pin")', '(property "Value" "10")'), encoding='utf-8')
ist('auf der Seite steht 10 Ω, der Agent bekommt den Wert der Datei', [(q['wert'], q['sagt']) for q in PL.brett(PID, NAME)['teile']] == [('10', '10 Ω')], PL.brett(PID, NAME)['teile'])
# ---- der Schaltplan: was zusammensteht, steht beieinander, ohne leeres Blatt
SCH = '(kicad_sch (version 1) (lib_symbols (symbol "Device:R")) (symbol (lib_id "Device:R") (at 20 20) (property "Reference" "R2" (at 1 1)) (property "Value" "10" (at 1 2))) (symbol (lib_id "power:PWR_FLAG") (property "Reference" "#FLG1") (property "Value" "PWR_FLAG")) (symbol (lib_id "Mechanical:MountingHole") (property "Reference" "H1") (property "Value" "MountingHole")))'
b = SP.bereinigt(SCH)
ist('Merkzeichen und Schraublöcher sind weg, der Wert ist lesbar', 'PWR_FLAG' not in b and 'MountingHole' not in b and '"10 Ω"' in b and b.startswith('(kicad_sch (version 1) (lib_symbols (symbol "Device:R"))') and b.endswith(')'), b)
STIL = '<g style="fill:none; stroke:%s; stroke-width:0.1524; stroke-opacity:1;">%s</g>'
SVG = '<?xml version="1.0"?><!DOCTYPE svg PUBLIC "x" "y"><svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 297 210">' + ''.join((
    '<g style="fill:#FFFFC2; fill-opacity:1.0; stroke:none;"><rect x="10" y="10" width="4" height="8" rx="0"/></g>', STIL % ('#840000', '<rect x="10" y="10" width="4" height="8" rx="0"/><path d="M12 10 L12 7"/>'),
    STIL % ('#006464', '<text x="16" y="13" textLength="5" font-size="1.69" text-anchor="start" opacity="0">R2 &lt;b&gt;</text><g class="stroked-text"><desc>R2</desc><path d="M16 13 L200 13"/></g>'),
    STIL % ('#0F0F0F', '<g transform="rotate(-90.0 12 5)"><text x="12" y="5" textLength="6" font-size="1.69" text-anchor="middle">~{LED_K}</text></g>'), '<script>alert(1)</script>',
    '<g style="fill:#009600; stroke:none;"><circle cx="150" cy="60" r="0.5"/></g>', STIL % ('#840000', '<path d="M150 60 A3 3 0.0 0 1 156 60" onclick="x()"/>'))) + '</svg>'
(PL.PCB / PID / NAME / (NAME + '.kicad_sch')).write_text(SCH, encoding='utf-8')
gelesen = []


def zeichnet(pid, args, timeout=0):
    q = PL.PCB / pid / args[3]
    gelesen.append(q.read_text(encoding='utf-8'))
    o = PL.PCB / pid / args[args.index('-o') + 1]
    o.mkdir()
    (o / '_plan.svg').write_text(SVG, encoding='utf-8')
    return dict(code=0)


K.PCB, K.cli = PL.PCB, zeichnet
p = SP.plan(PID, NAME)['inseln']
ist('zwei Stücke, jedes so groß wie sein Inhalt', len(p) == 2 and p[0][0] < 10 and p[0][2] < 16 and p[1][0] > 145 and p[1][2] < 11 and p[1][1] < 58, [q[:4] for q in p])
alles = ''.join(q[4] for q in p)
ist('lesbare Worte statt Strichen, und nichts Fremdes', 'R2 &lt;b&gt;</text>' in alles and '>LED_K</text>' in alles and 'rotate(-90 12 5)' in alles and not any(x in alles for x in ('script', 'onclick', 'alert', '<b>', '200')), alles)
ist('gezeichnet wird die bereinigte Datei, und nichts bleibt liegen', '"10 Ω"' in gelesen[0] and sorted(x.name for x in (PL.PCB / PID / NAME).iterdir() if x.name.startswith('_')) == [], gelesen)
SP.plan(PID, NAME)
ist('ohne Änderung wird nicht noch einmal gezeichnet', len(gelesen) == 1)
# ---- what has been handed in shows immediately (after "To the job" the old version was still shown)
import werkstatt_fraese as F
F._merk['/api/mappen'] = dict(t=time.time(), d=['alt'], laeuft=False)
V._call = lambda art, weg, body=None, **k: dict(name=NAME, ergebnis=dict(ok=True)) if art == 'GET' else dict(ordner='x', bereit=True, mappe='_bereit\\Probe_platine')
ABLAGE.projektordner = lambda pid, db, anlegen=False: t / 'nas' / 'Projects' / 'Probe'
V.record_dir, V.write_record = lambda *a: t, lambda *a: None
echt(None, PID, 'v1')
ist('nach dem Abgeben wird die Liste der Aufträge neu gelesen', F._merk['/api/mappen']['t'] == 0, F._merk['/api/mappen'])
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

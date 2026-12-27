"""The load test run automatically. A project of its own with a wall hook, really computed; with ECHT, Claude says what hangs on it, otherwise it is staged. CAD=1 is not needed: pytest.sh test_tragen.py [ECHT]"""
import json
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import cad_history as cad
import projects as P
import werkstatt_ki as KI
import werkstatt_teil as TE
import werkstatt_tragen as T

ECHT = os.environ.get('ECHT')


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


HAKEN = '''# regler: dicke = Dicke | 3..20 | 0.5 | mm
platte = cq.Workplane('XY').box(40, 8, 100, centered=(True, True, False)).faces('<Y').workplane(centerOption='CenterOfBoundBox').pushPoints([(0, 35), (0, -35)]).hole(5)
arm = cq.Workplane('XY').box(20, 60, dicke, centered=(True, False, False)).translate((0, -64, 30))
nase = cq.Workplane('XY').box(20, 6, 18, centered=(True, False, False)).translate((0, -64, 30))
result = platte.union(arm).union(nase)'''
WORTE = 'Ein Wandhaken aus PLA für meinen Rucksack, der wiegt 6 Kilo. Zwei Schrauben in die Wand.'


def bau(pid, dicke, alt):
    a = dict(name='Wandhaken', teile=[dict(id='haken', name='Wandhaken', skript=HAKEN, masse=[dict(name='dicke', wert=dicke)], ort=[0, 0, 0])], spule='', stoff='PLA', farbe='#cc3333', geschaetzt=[], aenderung='', mehr='')
    return TE._bauen(pid, a, [], 'Haken %g mm' % dicke, alt)


with P.database() as db:
    pid = P.create(db)
    db.execute("INSERT INTO entry (id, project, kind, content, created) VALUES (?,?,?,?,?)", ('e' * 20, pid, 'note', WORTE, time.time()))
    db.commit()
r = bau(pid, 6, [])
with P.database() as db:
    rid, doc = cad.rev(db, pid)
    import werkstatt_edit
    topo = werkstatt_edit.topo(db, pid, 'haken', rid)
print('\n'.join('    ' + z for z in T.flaechenliste(topo)[:16]))
gefragt = []
if not ECHT:
    F = topo['faces']
    oben = [i for i, f in enumerate(F) if f['kind'] == 'PLANE' and f['ln'][2] > .9 and abs(f['lc'][2] - 36) < .1]
    wand = [i for i, f in enumerate(F) if f['kind'] == 'CYLINDER']
    ist('die Liste kennt die Schraubenlöcher und die Auflage', (len(wand), len(oben)), (2, 1))

    def gestellt(system, text, schema, bilder=(), **k):
        gefragt.append(text)
        return dict(teile=[dict(teil='haken', traegt=True, was='Rucksack 6 kg', newton=80, ruhe=60, richtung=[0, 0, -1], last=oben, fest=wand, folge='schaden', biegen=5, warum='6 kg und ein Ruck')])
    KI.frage = gestellt
t = time.time()
l = T.pruefe(pid, sag=lambda s: print('      ..', s, flush=True))
print('    %.1f s: %s' % (time.time() - t, json.dumps(l, ensure_ascii=False)[:900]))
x = l[0]
ist('der Haken wurde von selbst gefunden und gerechnet', (x['teil'], x['z'] in ('nein', 'knapp', 'ja')), ('haken', True))
ist('eine Last in der richtigen Größe', 50 <= x['n'] <= 200)
print('    ' + T.satz(pid))
ist('6 mm PLA hochkant gedruckt sind zu wenig', x['z'] in ('nein', 'knapp'))
e = T.einwand(pid, 0, 0)
ist('der Zeichner bekommt es zu hören', '`haken`' in e and 'Make it hold' in e)
ist('nach zwei Runden nicht mehr', T.einwand(pid, 0, 2), '')
n = len(gefragt)
t = time.time()
T.pruefe(pid)
ist('beim zweiten Mal steht es schon da', time.time() - t < 2 and len(gefragt) == n)
bau(pid, 16, ['haken'])
ist('neue Form: noch nicht gerechnet', T.zeilen(pid)[0]['z'], 'offen')
y = T.pruefe(pid, fragen=False)[0]
print('    ' + T.satz(pid))
ist('dicker hält er mehr, ohne neue Frage', y['haelt'] > 1.4 * x['haelt'] and len(gefragt) == n)
# ---- its number is valid and recomputes nothing
T._aendere(pid, lambda q: q['faelle']['haken'].update(n=y['n'] * 2, ruhe=y['ruhe'] * 2, von='er'))
z = T.zeilen(pid)[0]
ist('doppelte Last, halbe Reserve', round(z['faktor'] * 2, 1), round(y['faktor'], 1))
T._aendere(pid, lambda q: q['faelle']['haken'].update(folge='person'))
ist('hängt ein Mensch daran, wird mehr verlangt', T.zeilen(pid)[0]['soll'], 5.0)
netz = json.loads(T._netzdatei(pid, 'haken').read_text())
ist('das Bild dazu', (len(netz['p']) // 3 == len(netz['s']) == len(netz['u']) // 3, max(netz['t']) < len(netz['s'])), (True, True))
print('    Bild: %d Ecken, %d KB' % (len(netz['s']), T._netzdatei(pid, 'haken').stat().st_size // 1024))
print('ALLES GUT')

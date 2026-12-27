"""The pin holes of the sacrificial plate are named on the plate itself the same way as in the app: ring and name at every hole, even where the laser must not get close; missing holes of upcoming jobs come with a hint;
without a measured position there is no job. All on a copy of the data. pytest.sh test_lochnamen.py [REAL: prints the drawing]"""
import json
import math
import os
import re
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_bestand as B
import werkstatt_opferstueck as OP


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


def warte(ident):
    for _ in range(600):
        r = OP._rechnet.get(ident) or {}
        if r.get('z') != 'laeuft':
            if r.get('fehler'):
                raise SystemExit('FEHLER beim Rechnen: ' + r['fehler'])
            return OP._bild(ident)
        time.sleep(.2)


x = OP.aktiv()
if not x:
    print('ALLES GUT (es liegt keine Opferplatte auf)')
    raise SystemExit(0)
ID = x['id']
OP.melden = OP.WS.nachziehen = lambda *a, **k: None          # (nothing goes to the mill)
# a plate like OP1, with its holes, measured
loch = lambda n, u, v: dict(art='loch', seite='oben', ecke='', x=u + 14.85, y=v + 14.9, d=4.0, tiefe=11, l=0, b=0, winkel=0, text=n, sicher=True)
L = dict(P1=(15, 18), P2=(229, 37), A1=(276, 40), A2=(276, 135), A3=(100, 187), P3=(10, 160), P4=(222, 172), L1=(258, 159), L2=(44, 140), L3=(263, 17), L4=(51, 5), S1=(-2, 123.5), S2=(140, 108.5))
form = dict(x['form'], merkmale=[m for m in x['form']['merkmale'] if not m.get('text')] + [loch(n, *p) for n, p in L.items()])
B.aendern(ID, form=form, ecke=[-14.85, -14.9], lagen=[[0, -14.85, -14.9]], lage_t=round(time.time()) + 60, vorhaben=None, gebohrt={}, jobs=[])
ist('die Lage ist gemessen', OP.lage_alt(B.finde(ID)), False)

# ---- every template brings the names along
OP.tat('plan', dict(id=ID, marken='normal'))
b = warte(ID)
p = B.finde(ID)['vorhaben']['schritte']
ist('„Mit Lineal“ mit Namen', (OP._wie_vorlage(p['marken']), dict(art='stifte') in p['marken'], p['namen']), ('normal', True, True))
wo = {n: (u, v) for n, u, v in b['namen']}
ist('jedes Loch hat seinen Namen', sorted(wo), sorted(L))
weit = {n: math.dist(wo[n], L[n]) for n in L}
nah = [n for n in L if math.dist(L[n], OP.TASTER) > 90]
ist('direkt am Loch, wo der Laser hindarf', [n for n in nah if weit[n] > 16], [])
ist('sonst höchstens 60 mm daneben', [n for n in L if weit[n] > 60], [])
print('   ', {n: round(w) for n, w in sorted(weit.items(), key=lambda q: -q[1])[:5]})
punkte = [tuple(map(float, q.split())) for q in re.findall(r'-?[\d.]+ -?[\d.]+', b['schild'])]
ist('kein Strich näher als 70 mm am Werkzeugtaster', min(math.dist(q, OP.TASTER) for q in punkte) >= 70)
ist('kein Strich über einem Loch', min(math.dist(q, h) for q in punkte for h in L.values()) >= 2.9)
for a in wo:
    for c in wo:
        if a < c and abs(wo[a][0] - wo[c][0]) < 7 and abs(wo[a][1] - wo[c][1]) < 5.5:
            raise SystemExit('FEHLER: %s und %s stehen übereinander' % (a, c))
print('ok kein Name über einem anderen')
nc = (OP._ort(ID) / b['schritte'][-1]['datei']).read_text(encoding='ascii')
ist('die Datei lasert', ('M321' in nc, 'M322' in nc, nc.rstrip().endswith('M30')), (True, True, True))
if os.environ.get('ECHT'):
    print('BILD', json.dumps({k: b[k] for k in ('platte', 'loch', 'fein', 'stark', 'schild', 'namen', 'box')}))

# ---- the switch
OP.tat('plan', dict(id=ID, namen=False)); b = warte(ID)
ist('aus: keine Namen, der Rest bleibt', (b.get('namen'), b['schild'], OP._wie_vorlage(B.finde(ID)['vorhaben']['schritte']['marken'])), ([], '', 'normal'))
OP.tat('plan', dict(id=ID, marken='kanten')); b = warte(ID)
ist('eine andere Vorlage lässt ihn aus', b.get('namen'), [])
OP.tat('plan', dict(id=ID, namen=True)); b = warte(ID)
ist('wieder an', len(b['namen']), 13)
ist('so heißt es danach', OP._marken_text(B.finde(ID)['vorhaben']), 'Kanten, Namen der Stiftlöcher')

# ---- what upcoming jobs still need
f = OP.fehlende(B.finde(ID))
print('    fehlen:', [(q['name'], q['x'], q['y'], q['tiefe'], q['titel']) for q in f])
ist('in einem Wort', (OP._bereich(['N1', 'N2', 'N3', 'N4']), OP._bereich(['A1', 'A2']), OP._bereich(['A1', 'A2', 'A3', 'S3'])), ('N1 bis N4', 'A1 und A2', 'A1 bis A3 und S3'))
if f:
    OP.tat('plan', dict(id=ID, loecher='fehlende')); b = warte(ID)
    ist('sie werden mitgebohrt', sorted((q['text'], q['x'], q['y']) for q in b['neu']), sorted((q['name'], q['x'], q['y']) for q in f))
    ist('und tragen ihren Namen', {q['name'] for q in f} <= {q[0] for q in b['namen']})
    ist('erst bohren, dann lasern', [s['art'] for s in b['schritte']], ['loecher', 'markieren'])
    # drilled: they are in the plate, under this name, and no longer missing
    zeit, m = time.strftime('%Y-%m-%d %H:%M'), '_bereit/Opferstuecke_Probe'
    B.aendern(ID, jobs=[dict(mappe=m, titel='Probe', t=round(time.time()), plan=B.finde(ID)['vorhaben']['v'], dateien=['01_loecher.nc'], loecher=b['neu'], fertig={})])
    echt = OP._mappen
    OP._mappen = lambda: list(echt()) + [dict(id=m, titel='Probe', jobs=[dict(datei='01_loecher.nc', gefraest=dict(zeit=zeit))])]
    OP._nachsehen(ID)
    da = {q['name']: (q['x'], q['y']) for q in OP._stifte(B.finde(ID))}
    ist('danach heißen sie in der Platte so', {q['name']: (q['x'], q['y']) for q in f}, {n: da.get(n) for n in (q['name'] for q in f)})
    ist('und fehlen nicht mehr', OP.fehlende(B.finde(ID)), [])
    OP._mappen = echt

    # if it was meant for one job: a template "for everything" leaves out that job's holes, the needed ones stay
    B.aendern(ID, form=form, jobs=[], gebohrt={})
    OP._setze(ID, OP._sauber(dict(loecher=[dict(x=20, y=-2, d=4.05, tiefe=10, text='Anlegestift vorn links')] + [dict(x=q['x'], y=q['y'], d=q['d'], tiefe=q['tiefe'], text=q['name']) for q in f], marken=OP.KANTEN)), fuer=dict(mappe='_bereit/x', titel='x'))
    OP.tat('plan', dict(id=ID, marken='normal')); warte(ID); p = B.finde(ID)['vorhaben']
    ist('nur die nötigen bleiben', (sorted(l['text'] for l in p['schritte']['loecher']), p.get('fuer')), (sorted(q['name'] for q in f), None))
    B.aendern(ID, form=dict(form, merkmale=form['merkmale'] + [loch(q['name'], q['x'], q['y']) for q in f]))

# ---- a new hole without a name gets one before it is drilled
da = [(m['x'] - 14.85, m['y'] - 14.9) for m in B.finde(ID)['form']['merkmale'] if m['art'] == 'loch']
frei = next((u, v) for u in range(40, 200, 7) for v in range(30, 150, 7) if min(math.dist((u, v), q) for q in da) > 14)
OP._setze(ID, OP._sauber(dict(loecher=[dict(x=frei[0], y=frei[1], d=4.05, tiefe=10, text='Anlegestift vorn')], marken=OP.KANTEN)))
OP._rechnen(ID); b = OP._bild(ID)
ist('S3 steht dran', [q['text'] for q in b['neu']], ['S3']); ist('und wird gelasert', 'S3' in {q[0] for q in b['namen']})

# ---- the position: no job without a measurement, and after the measurement it is recomputed
v = B.finde(ID)['vorhaben']['v']
B.aendern(ID, lage_t=1)
try:
    OP._anlegen(ID)
    raise SystemExit('FEHLER: angelegt, obwohl niemand gemessen hat')
except ValueError as e:
    ist('erst messen', 'Prüf erst die Lage' in str(e))
time.sleep(1.1)
OP.tat('lage', dict(id=ID, ecke=[-14.85, -17.2])); b = warte(ID)
ist('neue Lage, neu gerechnet', (b['ecke'], B.finde(ID)['vorhaben']['v'] > v), ([-14.85, -17.2], True))
wo = {n: (u, v) for n, u, v in b['namen']}
ist('die Namen gehen mit', math.dist(wo['P1'], (15, 18 - 2.3)) < 16)

# ---- resurfaced: the plate is thinner, the holes are less deep, each by as much as is removed there
k, gilt = OP._gemessen(B.finde(ID), True)
if gilt:
    OP.tat('plan', dict(id=ID, marken='kanten')); OP.tat('plan', dict(id=ID, begradigen=True)) if warte(ID) else None; b = warte(ID)
    x = B.finde(ID); h, tief = x['form']['h'], {q['name']: q['tiefe'] for q in OP._stifte(x)}
    ist('Begradigen steht im Plan', b['schritte'][0]['art'], 'begradigen')
    m2, zeit = '_bereit/Opferstuecke_Probe2', time.strftime('%Y-%m-%d %H:%M')
    B.aendern(ID, jobs=[dict(mappe=m2, titel='Probe', t=round(time.time()), plan=x['vorhaben']['v'], dateien=['01_begradigen.nc'], loecher=[], abtrag=dict(mittel=b['mittel'], um_loch=b['um_loch'], ecke=b['ecke']), fertig={})])
    echt, ab = OP._mappen, OP.F.R
    OP._mappen = lambda: list(echt()) + [dict(id=m2, titel='Probe', jobs=[dict(datei='01_begradigen.nc', gefraest=dict(zeit=zeit))])]
    import werkstatt_tiefe
    werkstatt_tiefe.C.karte_weg = lambda *a, **k: None
    vor = werkstatt_tiefe.ab()
    OP._nachsehen(ID); OP._mappen = echt
    ist('begradigt heißt nicht abgeschraubt: die Lage gilt weiter', (werkstatt_tiefe.ab(), OP.lage_alt(B.finde(ID))), (vor, False))
    ist('aber die Höhen von vorher gelten nicht mehr', werkstatt_tiefe.gilt(dict(gueltig=True, zeit=time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() - 300)))), False)
    ist('neu abgetastet gelten sie', werkstatt_tiefe.gilt(dict(gueltig=True, zeit=time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() + 120)))), True)
    x = B.finde(ID); neu = {q['name']: q['tiefe'] for q in OP._stifte(x)}
    ist('dünner um das, was im Schnitt weg ist', round(h - x['form']['h'], 1), round(b['mittel'], 1))
    print('    Lochtiefen:', {n: (tief[n], neu[n]) for n in tief})
    ist('kein Loch wird tiefer, keins verliert mehr als höchstens weg ist', all(0 <= tief[n] - neu[n] <= b['ab'] + .06 for n in tief))
    ist('und nicht alle gleich viel', len({round(tief[n] - neu[n], 1) for n in tief}) > 1)

# ---- the list
import werkstatt_stifte as ST
x = B.finde(ID)
print('    Lagen', OP.lagen(x), 'jetzt', x['ecke'])
for m in OP._mappen():
    if 'Kachel_1_neu' in str(m.get('id')) and ST._kommt(m):
        g = ST.wie_geplant(m, x)
        ist('Kachel 1 findet ihre Anschläge, auch wenn die Platte woanders liegt', (g['ecke'], OP.anlage(g, m['id'])[0]['wo']), ([-14.85, -14.9], 'Rechts an A1 und A2, hinten an A3'))
# ---- what the tile then knows of it: its holes are in, and the heights of the resurfaced plate are still missing
k1 = next((m for m in OP._mappen() if 'Kachel_1_neu' in str(m.get('id')) and ST._kommt(m)), None)
if k1 and gilt and f:          # (if all holes are in the real plate, there is nothing more to say here)
    B.aendern(ID, ecke=[-14.85, -14.9], form=dict(form, merkmale=form['merkmale'] + [loch(q['name'], q['x'], q['y']) for q in f if q['name'] != 'N3'] + [dict(loch(q['name'], q['x'], q['y']), tiefe=15) for q in f if q['name'] == 'N3']))
    ist('Job 03 ist nicht mehr nötig', OP.schon_drin(k1, '02b_stiftloecher_in_die_platte.nc'), 'N1 bis N4')
    B.aendern(ID, form=form); ist('ohne die Löcher schon', OP.schon_drin(k1, '02b_stiftloecher_in_die_platte.nc'), '')
    ist('erst abtasten, daraus wird 04 gerechnet', (OP.hoehen_fehlen(k1, '01_rueckseite_stiftloecher.nc'), OP.hoehen_fehlen(k1, '04_vorne_restschruppen.nc')), ('03_vorne_planen_schruppen.nc', ''))
l = OP.lochliste(ID)
print('   ', [(q['name'], q['anschlag'][:2], q['stift'][:2]) for q in l['da']][:6])
ist('jedes Loch steht drin, sortiert', [q['name'] for q in l['da']][:4], ['A1', 'A2', 'A3', 'L1'])
print('ALLES GUT')

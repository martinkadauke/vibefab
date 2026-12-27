"""Resin inlays: the milling operations are derived from the finished design, with towers for the 3D test, plus a folder of jobs in the right order. CAD=1 bash vibe/test/pytest.sh test_einlage.py"""
import json
import os
import re
import sys
import time
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
ORT = Path(os.environ['BOARD_WORK_DATA'])
os.environ['VIBE_NAS'] = str(ORT / 'nas')
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.path.insert(1, str(Path(os.environ['VIBE_WORK']).parent / 'vm'))
sys.argv = sys.argv[:1]
import numpy as np
import cad_history as cad
import projects as P
import werkstatt_cam as C
import werkstatt_einlage as E
import werkstatt_wege as W


def ist(name, ok, *mehr):
    if not ok:
        raise SystemExit('FEHLER %s %r' % (name, mehr))
    print('ok', name, flush=True)


def quader(x0, y0, z0, x1, y1, z1):
    e = [[x, y, z] for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
    return dict(v=e, f=[[0, 2, 1], [1, 2, 3], [4, 5, 6], [5, 7, 6], [0, 1, 4], [1, 5, 4], [2, 6, 3], [3, 6, 7], [0, 4, 2], [2, 4, 6], [1, 3, 5], [3, 7, 5]])


def dazu(*l):
    v, f = [], []
    for q in l:
        f += [[i + len(v) for i in d] for d in q['f']]
        v += q['v']
    return dict(v=v, f=f)


def bau(pid, teile):
    with P.database() as db:
        head, doc = cad.rev(db, pid)
        doc = json.loads(json.dumps(doc))
        doc['parts'] = {k: dict(name=n, position=[0, 0, 0], mesh=cad.store_asset(db, g), manufacturing=dict(m)) for k, (n, g, m) in teile.items()}
        r = cad.append(db, pid, head, doc, 'Probe', 'Probe', list(teile))
        db.commit()
        return r, doc


GIESSEN = lambda farbe, **k: dict(process='gegossen', material='Epoxidharz mit %s Farbpaste' % farbe, **k)
HOLZ = dict(process='CNC milling on the Carvera', material='Eiche, Leimholz')
# a 120 x 80 x 15 board with a pocket, containing black; inside that, white and red, far apart, white with a thin support web at the bottom
holz = dazu(quader(0, 0, 0, 120, 80, 10), quader(0, 0, 10, 10, 80, 15), quader(110, 0, 10, 120, 80, 15), quader(10, 0, 10, 110, 10, 15), quader(10, 70, 10, 110, 80, 15))
schwarz = dazu(quader(10, 10, 10, 110, 70, 13), quader(10, 10, 13, 30, 70, 15), quader(50, 10, 13, 70, 70, 15), quader(90, 10, 13, 110, 70, 15), quader(30, 10, 13, 50, 30, 15), quader(30, 50, 13, 50, 70, 15), quader(70, 10, 13, 90, 30, 15), quader(70, 50, 13, 90, 70, 15))
weiss, rot = dazu(quader(30, 30, 13, 50, 50, 15), quader(50, 39, 13, 60, 41, 13.1)), quader(70, 30, 13, 90, 50, 15)
teile = dict(brett=('Eichenbrett', holz, HOLZ), s=('Schwarze Einlage', schwarz, GIESSEN('schwarzer', color='#111111')), w=('Weiße Einlage', weiss, GIESSEN('weißer')), r=('Rote Einlage', rot, GIESSEN('roter')),
             haken=('Haken', quader(200, 0, 0, 210, 10, 10), dict(process='3D printing', material='PLA')))
with P.database() as db:
    pid = P.create(db, 'Einlage Probe')
    db.commit()
bau(pid, teile)
with P.database() as db:
    f = E.folge(db, pid)
ist('nur das Holz mit den Einlagen', list(f) == ['brett'], list(f))
f = f['brett']
ist('jede Farbe ihr eigener Guss, die in der anderen danach, zuletzt ausschneiden', [s['teile'] for s in f['stufen']] == [['s'], ['w'], ['r'], []] or [s['teile'] for s in f['stufen']] == [['s'], ['r'], ['w'], []], f['stufen'])
ist('nach jedem Guss ein Stück tiefer', [s['hoch'] for s in f['stufen']] == [15.9, 15.6, 15.3, 15.0], [s['hoch'] for s in f['stufen']])
ist('die erste Tasche ist ganz leer, ohne Inseln aus Holz', abs(f['stufen'][0]['ml'] - 100 * 60 * 5.9 / 1000) < .05, f['stufen'][0])
i = next(n for n, s in enumerate(f['stufen']) if s['teile'] == ['w'])
ist('der Hilfssteg am Boden wird nicht gefräst', abs(f['stufen'][i]['ml'] - 20 * 20 * (f['stufen'][i]['hoch'] - 13) / 1000) < .02, f['stufen'][i])
bau(pid, dict(teile, w=('Weiße Einlage', weiss, GIESSEN('weißer', guss=2)), r=('Rote Einlage', rot, GIESSEN('roter', guss=3))))
with P.database() as db:
    ist('die Reihenfolge, die er nennt', [s['teile'] for s in E.folge(db, pid)['brett']['stufen']] == [['s'], ['w'], ['r'], []])
bau(pid, dict(teile, w=('Weiße Einlage', weiss, GIESSEN('weißer', guss=2)), r=('Rote Einlage', rot, GIESSEN('roter', guss=2))))
with P.database() as db:
    f = E.folge(db, pid)['brett']
    ist('zwei Farben an einem Tag, wenn der Entwurf es sagt und sie weit genug auseinander sind', [sorted(s['teile']) for s in f['stufen']] == [['s'], ['r', 'w'], []], f['stufen'])
    ist('Namen, wie er sie liest', [E.titel(f, n) for n in (1, 2, 3)] in (['Eichenbrett 1 Schwarze Einlage', 'Eichenbrett 2 Weiße und Rote Einlage', 'Eichenbrett 3 Ausschneiden'], ['Eichenbrett 1 Schwarze Einlage', 'Eichenbrett 2 Rote und Weiße Einlage', 'Eichenbrett 3 Ausschneiden']), E.titel(f, 2))
    ist('geplant wird der erste Arbeitsgang, nicht das Teil auf einmal', E.auf(db, pid, 'brett') == 'brett~guss1' and E.auf(db, pid, 'haken') == 'haken')
    nah = dict(teile, w=('Weiße Einlage', weiss, GIESSEN('weißer', guss=2)), r=('Rote Einlage', quader(50.5, 30, 13, 68, 50, 15), GIESSEN('roter', guss=2)))
bau(pid, nah)
with P.database() as db:
    ist('dicht nebeneinander nie am selben Tag', [len(s['teile']) for s in E.folge(db, pid)['brett']['stufen']] == [1, 1, 1, 0])
bau(pid, teile)
with P.database() as db:
    f = E.folge(db, pid)['brett']

bau(pid, dict(teile, brett=('Eichenbrett', holz, dict(HOLZ, material='Eiche, Leimholz, etwa 15,8 mm dick'))))
with P.database() as db:
    q = E.folge(db, pid)['brett']
    ist('ein Brett, das kaum dicker ist: jedes Mal etwas weniger, statt eins zu verlangen, das es nicht gibt', q['dick'] <= 15.81 and [s['hoch'] for s in q['stufen']] == [15.6, 15.4, 15.2, 15.0], [s['hoch'] for s in q['stufen']], q['dick'])
ist('hochkant liegt es quer auf der Fräse', E.raum(dict(f, gross=[80, 120, 15])) == E.raum(f))

# ---- every letter its own part, packed tightly (three pours had become nine, and the board was suddenly too thin)
buch = {'w%d' % n: ('Einlage Weiß: %s' % 'ABCDEFG'[n], quader(31 + 2.6 * n, 32, 13, 33 + 2.6 * n, 48, 15), GIESSEN('weißer', guss=2)) for n in range(7)}
bau(pid, dict({k: v for k, v in teile.items() if k != 'w'}, r=('Einlage Rot: T', rot, GIESSEN('roter', guss=3)), **buch))
with P.database() as db:
    q = E.folge(db, pid)['brett']
    ist('eine Farbe ist ein Guss, auch aus sieben Buchstaben', [len(s['teile']) for s in q['stufen']] == [1, 7, 1, 0], [s['teile'] for s in q['stufen']])
    ist('und heißt auch so', [E.kurz(q, n) for n in (1, 2, 3, 4)] == ['Schwarze Einlage', 'Einlage Weiß', 'Einlage Rot: T', 'Ausschneiden'], [E.kurz(q, n) for n in (1, 2, 3, 4)])
    ist('auf dem Blatt steht die Farbe einmal', E._gussblatt(q, q['stufen'][1], True, 'x').count('Epoxidharz Weiß') == 1)
bau(pid, dict({k: v for k, v in teile.items() if k != 'w'}, **{k: (n, g, GIESSEN('weißer')) for k, (n, g, _) in buch.items()}))
with P.database() as db:
    ist('auch ohne Nummer vom Entwurf', sorted(len(s['teile']) for s in E.folge(db, pid)['brett']['stufen']) == [0, 1, 1, 7])
bau(pid, teile)

# ---- the space on the board, the towers, the tool numbers
rechts, quer = E.raum(f)
ist('neben dem Teil ist Platz für drei Türme', 60 < rechts < 90 and 80 < quer < 130, rechts, quer)
ist('ein langes Teil lässt keinen', E.raum(dict(f, gross=[240, 100, 15])) is None)
k = E.keys('brett', f)
plaene = {q: dict(brett=dict(id='', L=220.0, B=120.0, T_min=20.0, T_max=20.0, fehlt=[], umriss=[]), lage=dict(x=18.5, y=18.5, drehung=0), unterlage='platte', operationen=[dict(id='s1', werkzeug=w, an=True) for w in ws]) for q, ws in zip(k, (['a'], ['a', 'b'], ['a', 'c'], ['b', 'a']))}
t = E.tuerme(f, plaene.get)
(x1, y1), (x2, y2), (x3, y3) = t['orte']
ist('drei Türme, neben dem Kanal, auf dem Brett, nicht auf einer Linie', x1 == x2 > 18.5 + 120 + 20 and y2 - y1 >= 60 and x3 - x1 >= 24 and x3 + t['ring'] / 2 <= 220 and y2 + t['ring'] / 2 <= 120 and y1 >= 20, t)
from vibemill import extern
ist('ein Fräser hat in allen Arbeitsgängen dieselbe Nummer', E.nummern(f, plaene.get) == dict(a=1, b=2, c=3) and E.nummern(f, lambda q: None if q == k[2] else plaene[q]) == {})
l = E.fuer_lauf(f, k[1], plaene.get)
ist('der zweite Job weiß, was der erste hinterlassen hat', l['vorher']['hoch'] == 15.9 and l['vorher']['nass'] and l['tuerme'] == t and l['nummern']['b'] == 2 and not l['letzte'] and l['vorab'], l)
ist('und liegt, wo der letzte es festlegt', E.anfang(f, k[1], plaene.get)['lage'] == dict(x=15.5, y=15.5, drehung=0))
ist('ändert der letzte das Brett, gilt der Plan davor nicht mehr', E.form(f, k[0], plaene.get) != E.form(f, k[0], dict(plaene, **{k[3]: dict(plaene[k[3]], lage=dict(x=20.0, y=18.5, drehung=0))}).get))
ist('ein Plan gehört zu seinem Arbeitsgang, nicht zu seiner Nummer', E.gang(f, k[1]) == '2/4 ' + f['stufen'][1]['teile'][0])

# ---- one folder from everything
orte = []
for i, (s, ws) in enumerate(zip(f['stufen'], ({'1': 'a'}, {'1': 'a', '2': 'b'}, {'1': 'a', '3': 'c'}, {'1': 'a', '2': 'b'})), 1):
    o = ORT / 'gang' / str(i)
    o.mkdir(parents=True)
    namen = ['%02d_%s.nc' % (n, w) for n, w in enumerate(('schruppen', 'ecken')[:len(ws)], 1)]
    for n in namen:
        (o / n).write_text('(%d %s)\nT1 M6\n' % (i, n), encoding='utf-8')
    (o / 'aufspannung.png').write_bytes(b'x')
    (o / 'einrichten.json').write_text(json.dumps(dict(stock=[220, 120, 20], dateien={n: dict(aufspannung='A', danach='Weiter.', antaststelle=[4, 4]) for n in namen}, checkliste=['x'])), encoding='utf-8')
    (o / 'mappe.json').write_text(json.dumps(dict(name='x', titel='x', material='Eiche', bits=ws)), encoding='utf-8')
    (o / 'EINRICHTEN.md').write_text('# X\n\nIn vibeFab geplant.\n\n## Aufspannen\n\n![A](aufspannung.png)\n\n## Dateien\n\n### 1. %s\n\n- Danach: Weiter.\n\n## Sicherheit\n\n- Brille\n' % '\n### '.join(namen), encoding='utf-8')
    (o / 'pruefung.txt').write_text('OK', encoding='utf-8')
    orte.append(o)
# the resin from stock: the weight is what the gaps hold, plus a tenth more
import werkstatt_bestand as B
import werkstatt_mischung as MI
for x in B.liste('kleinteil'):
    if x.get('unter') == 'kleber':
        B.speichern(x['id'], 'kleinteil', dict(menge=0))
ist('ohne Harz im Bestand gibt es nur Milliliter', MI.harz() is None and MI.rechne(10)['a'] is None)
B.speichern(None, 'kleinteil', dict(name='Epoxidharz Resin 20', unter='kleber', mischung='100 : 35'))
h = MI.harz()
ist('das Harz im Bestand kennt sein Verhältnis und seine Zeiten', h and h['mischung'] == '100:35' and h['haerten_h'] == 36 and h['topf_min'] == 120, h)
r = MI.rechne(73, 'Schwarz', h, 4.8)
ist('Lücken plus zehn Prozent, abgewogen', abs(r['a'] + r['b'] - 73 * 1.1 * 1.10) < 2.2 and r['a'] + r['b'] >= 73 * 1.1 * 1.10 - .05 and abs(r['b'] / r['a'] - .35) < .001 and 0 < r['pigment'] <= .05 * (r['a'] + r['b']), r)
ist('jede Menge ist genau genug abzuwiegen', all(abs(q['b'] / q['a'] / .35 - 1) < .006 and q['a'] + q['b'] >= 7.9 for n in range(1, 400) for q in [MI.rechne(n / 3, '', h)]))
s0 = f['stufen'][0]
ist('die Lücke ist so groß wie gezeichnet, aufs Zehntel', abs(s0['ml'] - s0['je']['s']) < .01 and abs(s0['ml'] - (100 * 60 * (s0['hoch'] - 10)) / 1000) < .3, s0['ml'], s0['je'], s0['hoch'])
ziel = ORT / 'mappe'
ziel.mkdir()
E.zusammen(ziel, orte, f, t)
namen = [re.sub(r'^\d+_', '', p.name) for p in sorted(ziel.iterdir()) if re.match(r'\d+_', p.name)]
a, b = [re.sub(r'\W+', '_', f['namen'][f['stufen'][n]['teile'][0]]).lower().replace('ß', 'ss') for n in (1, 2)]
ist('fräsen, messen, gießen, nachmessen, fräsen', namen == ['schwarze_einlage_schruppen.nc', 'EXTERN_tuerme_antasten.md', 'EXTERN_schwarze_einlage_versiegeln.md', 'EXTERN_schwarze_einlage_giessen.md', 'EXTERN_tuerme_nachmessen.md', a + '_schruppen.nc', a + '_ecken.nc',
    'EXTERN_%s_versiegeln.md' % a, 'EXTERN_%s_giessen.md' % a, 'EXTERN_tuerme_nachmessen.md', b + '_schruppen.nc', b + '_ecken.nc', 'EXTERN_%s_versiegeln.md' % b, 'EXTERN_%s_giessen.md' % b, 'EXTERN_tuerme_nachmessen.md', 'ausschneiden_schruppen.nc', 'ausschneiden_ecken.nc'], namen)
nummern = [int(re.match(r'\d+', p.name)[0]) for p in sorted(ziel.iterdir()) if re.match(r'\d+_', p.name)]
ist('ohne Lücke nummeriert', nummern == list(range(1, len(nummern) + 1)))
for p in ziel.glob('*EXTERN*'):
    e = extern.lesen(p, ziel)
    ist('die Fräsenseite versteht %s' % p.name, not e['probleme'], e['probleme'])
    if 'giessen' in p.name or 'versiegeln' in p.name:
        ist('  mit Harz, Härter und Zeit', {x['rolle'] for x in e['material']} >= {'harz', 'haerter'} and e['mischung'] == '100:35' and e['aushaerten_h'] == (36 if 'giessen' in p.name else 6) and e['art'] in ('giessen', 'versiegeln'), e)
    if p.name.endswith('schwarze_einlage_giessen.md'):
        ist('  Schwarz mit seiner Farbe, für das 3D', e['guss']['farben'] == ['#111111'] and any(x['rolle'] == 'pigment' and 'Schwarz' in x['name'] for x in e['material']), e['guss'], e['material'])
        print(p.read_text(encoding='utf-8'))
e, m = json.loads((ziel / 'einrichten.json').read_text(encoding='utf-8')), json.loads((ziel / 'mappe.json').read_text(encoding='utf-8'))
ist('jede Datei hat ihr Blatt, nach jedem Guss ist neu aufgelegt', set(e['dateien']) == {p.name for p in ziel.glob('*.nc')} and [e['dateien'][n]['aufspannung'] for n in sorted(e['dateien'])] == ['A', 'A2', 'A2', 'A3', 'A3', 'A4', 'A4'], e)
ist('alle Fräser unter einer Nummer', m['bits'] == {'1': 'a', '2': 'b', '3': 'c'})
import werkstatt_abschluss as AB
ist('sie gilt als geprüft, denn jede Datei war beim Prüfer', AB.geprueft(ziel))
text = (ziel / 'EINRICHTEN.md').read_text(encoding='utf-8')
ist('die Anleitung nennt jede Datei und jedes Bild unter dem neuen Namen', all(n in text for n in e['dateien']) and all((ziel / x).is_file() for x in re.findall(r'\]\(([^)]+)\)', text)) and '01_schruppen.nc' not in text, text[:600])
orte[1].joinpath('mappe.json').write_text(json.dumps(dict(name='x', titel='x', material='Eiche', bits={'1': 'z'})), encoding='utf-8')
try:
    E.zusammen(ORT / 'mappe', orte, f, t)
    ist('zwei Fräser unter einer Nummer fallen auf', False)
except ValueError as x:
    ist('zwei Fräser unter einer Nummer fallen auf', 'Nummer' in str(x))

# ---- in 3D: the pour fills the pockets, not the rings around the towers, and one color can sit inside another
import cam_job as J
m = dict(extern=[dict(datei='02_EXTERN_t.md', messen=dict(tuerme=[[85, 20]], ring_d=23.0)), dict(datei='03_EXTERN_v.md', guss=dict(farben=[], dick=.15)), dict(datei='04_EXTERN_g.md', dauer_min=30, titel='Schwarz', guss=dict(farben=['#111111'], tief=4.8)), dict(datei='06_EXTERN_g.md', guss=dict(farben=['#f2f2f2'], tief=2.5)), dict(datei='07_EXTERN_x.md', material=[])])
brett = [dict(datei=n, seite='A', ecke=[0.0, 0.0]) for n in ('01_a.nc', '05_b.nc', '08_c.nc')]
gl = J.guesse(m, dict(dateien=brett))
ist('die Güsse stehen zwischen ihren Jobs', [(g['datei'][:2], g['nach'], g['farbe']) for g in gl] == [('03', 1, ''), ('04', 1, '#111111'), ('06', 2, '#f2f2f2')] and gl[1]['ring'] == 23, gl)
R = .5
hoehe = np.zeros((160, 220), np.float32)
hoehe[10:150, 10:130] = -.2
hoehe[40:120, 30:110] = -5.0
jj, ii = np.mgrid[:160, :220]
ring = np.hypot((ii + .5) * R - 85, (jj + .5) * R - 20)
hoehe[(ring < 11.5) & (ring > 4)] = -4.5
maske, feld = J.taschen(hoehe, gl[1], brett[0], R)
ist('nur die Tasche wird voll', maske.sum() == 80 * 80 and maske[40:120, 30:110].all() and abs(feld + .2) < .01, int(maske.sum()), feld)
harz = {}
h1 = J.giesse(hoehe, gl[1], brett[0], R, harz)
ist('bis knapp über das Feld, das andere bleibt', np.allclose(h1[maske], -.2 + J.KUPPE) and (h1[~maske] == hoehe[~maske]).all() and harz['farben'] == ['#111111'] and np.allclose(harz['boden'][maske], -5), harz['farben'])
h2 = np.minimum(h1, np.where((ii >= 10) & (ii < 130) & (jj >= 10) & (jj < 150), -.47, 0)).astype(np.float32)
h2[60:80, 50:70] = -2.97
h3 = J.giesse(h2, gl[2], brett[1], R, harz)
w = np.zeros_like(maske)
w[60:80, 50:70] = True
ist('Weiß steht im Schwarz, beide bleiben bekannt', harz['farben'] == ['#111111', '#f2f2f2'] and (harz['i'][w] == 2).all() and (harz['i2'][w] == 1).all() and (harz['i'][maske & ~w] == 1).all() and np.allclose(h3[w], -.47 + J.KUPPE), harz['farben'])
ist('ein klarer Anstrich macht nichts höher', J.giesse(hoehe, gl[0], brett[0], R) is hoehe)
import hashlib
ist('ändert sich die Form, ändert sich ihre Nummer', hashlib.sha256((Path(f['ort']) / 'stufe1.stl').read_bytes() + E.fassung().encode()).hexdigest()[:16] == '9570fc9801543461', hashlib.sha256((Path(f['ort']) / 'stufe1.stl').read_bytes() + E.fassung().encode()).hexdigest()[:16])
print('ALLES GUT')

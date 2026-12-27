"""A part in a clamping aid on another sacrificial piece (werkstatt_spannen). Changing the sacrificial piece and computing the milling operations that may result from it must be supported.
Everything uses made-up plates, nothing is written."""
import copy
import os
import sys

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_bestand as B
import werkstatt_opferstueck as OP
import werkstatt_spannen as SP

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


loch = lambda x, y, d=7.0, tiefe=0: dict(art='loch', x=x, y=y, d=d, tiefe=tiefe, seite='oben', text='')
platte = lambda nr, l, b, h, ecke, *m: dict(id=nr.lower() * 3, nr=nr, name='Platte ' + nr, art='opferstueck', unter='opferplatte', ecke=list(ecke), farbe='#cdb48c', form=dict(form='platte', l=l, b=b, h=h, d=0, wand=0, umriss=[], merkmale=list(m)))
raster = [(x, y) for x in (45, 90, 135, 180, 225) for y in (45, 90, 135, 180)]          # (the threads of the bed, from the corner of OP1)
eins = platte('OP1', 300, 210, 18, (-15, -15), *(loch(x, y) for x, y in raster))
halb = platte('OP2', 300, 210, 12, (-10, -12), *(loch(x - 5, y - 3) for x, y in raster[:8]))
klein = platte('OP3', 90, 80, 12, (0, 0))
versetzt = platte('OP4', 300, 210, 18, (-15, -15), *(loch(x, y) for x, y in raster if x >= 135))
liste, liegt = [eins, halb, klein, versetzt], [eins]
OP.alle, OP.aktiv = lambda: liste, lambda: liegt[0]
schrauben = [dict(name='Maschinenschraube M5 × 20', masse='', menge=10), dict(name='Maschinenschraube M5 × 30', masse='', menge=4)]
B.liste = lambda art=None: schrauben if art == 'kleinteil' else liste
B.finde = lambda i: next(x for x in liste if i in (x['nr'], x['id']))
f = dict(nr='OP1', h=18.0, ecke=[-15.0, -15.0], teile=[dict(id='h', name='Halter', weg='druck', steht=True, gross=1)], huelle=[[80, 35], [145, 35], [145, 100], [80, 100]], teil=[90, 45, 45, 45], umriss=[], dabei=[], unten=20, hoch=40,
         schrauben=[dict(x=x, y=y, m=5.0, l=30.0, unten=-7.0) for x, y in ((90, 45), (135, 45), (90, 90), (135, 90))])
l = {e['platte']: e for e in SP.lagen(f)}
ist('auf der Platte aus dem Entwurf: alles da, nichts bewegt', l['OP1']['z'] == 'gut' and (l['OP1']['x'], l['OP1']['y'], l['OP1']['fehlt']) == (0, 0, 0) and l['OP1']['schraube']['text'] == '4 × M5 × 30', l['OP1'])
ist('eine dünnere Platte: die Schraube wird kürzer', l['OP2']['schraube']['text'].startswith('4 × M5 × 2') and l['OP2']['gruende'], l['OP2'])
b = l['OP2']
ist('wo Löcher fehlen, liegen sie über den Gewinden im Bett', b['fehlt'] == sum(not q['da'] for q in b['loecher']) and all(any(abs(q['x'] - 10 - (x - 15)) < .5 and abs(q['y'] - 12 - (y - 15)) < .5 for x, y in raster) for q in b['loecher']), b)
ist('zu klein ist zu klein', l['OP3']['z'] == 'schlecht' and any('Zu klein' in g[1] for g in l['OP3']['gruende']), l['OP3'])
ist('sind die Löcher woanders, rückt die Spannhilfe dorthin statt neu zu bohren', l['OP4']['fehlt'] == 0 and l['OP4']['x'] in (45, 90), l['OP4'])
ist('ohne Platte direkt aufs Bett, mit kurzer Schraube', l['bett']['fehlt'] == 0 and l['bett']['schraube']['text'] in ('4 × M5 × 10', '4 × M5 × 12'), l['bett'])
s = dict(r=[], x=75.0, y=30.0, hoch=2.0, platte='OP1', halter='Halter', neben=[], notizen=dict(teil=['Einlegen.'], halter=['Über den Löchern von OP1 bei 90/45.', 'Boden dick.']))
SP.fest = lambda *a: f
n = SP.spannt(None, 'p', 1, {}, 'k', copy.deepcopy(s), dict(platte='OP4', x=l['OP4']['x'], y=0.0))
ist('der Nullpunkt wandert mit', n['x'] == 75 + l['OP4']['x'] and n['y'] == 30 and n['platte'] == 'OP4' and s['x'] == 75, n)
ist('und was über die alten Löcher gesagt war, gilt nicht mehr', not any('OP1' in t for t in n['notizen']['halter']) and any('OP4' in t for t in n['notizen']['halter']), n['notizen'])
SP.UM.umfeld = lambda *a: dict(selbst=True, spannt=s, gravuren=[])
ist('gewählt steht es im Plan', SP.waehle(None, 'p', 1, {}, 'k', 'OP4', {})['platte'] == 'OP4' and SP.waehle(None, 'p', 1, {}, 'k', 'OP1', {}) == {})
try:
    SP.waehle(None, 'p', 1, {}, 'k', 'OP3', {})
    ist('was nicht geht, lässt sich nicht wählen', False)
except ValueError as e:
    ist('was nicht geht, lässt sich nicht wählen', 'Zu klein' in str(e), e)
plan = dict(unterlage='platte', brett=dict(L=250, B=150))
br = {e['platte']: e for e in SP.lagen(SP._brett(plan))}
ist('ein Brett ohne Spannhilfe: was auf der Fräse liegt, ist gewählt', br['OP1']['gewaehlt'] and br['OP1']['z'] == 'gut' and br['OP3']['z'] == 'schlecht', br['OP1'], br['OP3'])
# at the mill
OP._einrichten = lambda m: dict(opferstueck='OP2', spannen=dict(halter='Halter', schraube='4 × M5 × 25', huelle=f['huelle'], stueck=[80, 35, 45, 45], loecher=[[90, 45]])) if m == 'a' else {}
ist('es liegt die falsche Platte: gesperrt, mit dem Weg zur richtigen', (SP.falsch('a') or {}).get('hilfe') == [dict(was='platte', id=halb['id'], text='Zu OP2')], SP.falsch('a'))
liegt[0] = halb
ist('es liegt die richtige', SP.falsch('a') is None and SP.falsch('b') is None)
ist('vor dem ersten Job steht, was die Hände tun', SP.vorher(dict(id='a', jobs=[{}]), '01.nc') == ['Schraub die Spannhilfe auf OP2: 4 × M5 × 25', 'Leg das Werkstück ein und spann es fest'], SP.vorher(dict(id='a', jobs=[{}]), '01.nc'))
ist('danach nicht mehr', SP.vorher(dict(id='a', jobs=[dict(gefraest=dict(zeit=1))]), '02.nc') == [])
k = SP.karte('a')
ist('die Karte am Auftrag', k['bild']['stueck'][:2] == [90, 47] and k['platte']['nr'] == 'OP2' and SP.karte('b') is None, k)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(bool(schlecht))

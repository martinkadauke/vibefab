"""What comes next, and what is already done (werkstatt_naechstes.py). vibemill, printer and plates are simulated, nothing goes out."""
import os
import sys
sys.path.insert(0, os.environ['VIBE_WORK'])
import urllib.request

urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(AssertionError('hier geht nichts ins Netz'))
import werkstatt_dateien as D
import werkstatt_druckfertig as DF
import werkstatt_naechstes as N
import werkstatt_selbst as S

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


D._projekte = lambda: {'Zimtstangenn-Uebertopf': dict(pid='p1'), 'Leer': dict(pid='p2')}
welt = dict(platten=[], offen=[], laeuft=None)
DF.stand = lambda db, p, u=None: welt
S.stand = lambda p: dict(fehler=[], rechnet=[])
P = lambda name, stufe, **k: dict(name=name, stufe=stufe, minuten=80, gramm=34, **k)
was = lambda: [(x['was'], x['name']) for x in N.liste('Zimtstangenn-Übertopf'.replace('Ü', 'Ue'), [], [])]
welt.update(platten=[P('Übertopf', 'gemacht'), P('Fußring', 'bereit'), P('Untersetzer', 'bereit')], offen=[])
ist('Gedrucktes ist kein Vorschlag, was geslict ist schon, mit einem Knopf', was() == [('laden', 'Fußring, Untersetzer')] and N.liste('Zimtstangenn-Uebertopf', [], [])[0]['knopf'] == 'Auf den X2D' and '2 h 40 min' in N.liste('Zimtstangenn-Uebertopf', [], [])[0]['text'], was(), N.liste('Zimtstangenn-Uebertopf', [], []))
welt.update(platten=[P('Übertopf', 'gemacht')], offen=['Fußring', 'Deckel', 'Griff'])
ist('was noch keine Platte hat, kann geslict werden', was() == [('slicen', 'Fußring, Deckel und 1 weitere')], was())
welt.update(laeuft=dict(was='x'))
ist('wird es gerade gemacht, steht das da, ohne Knopf', was() == [('rechnet', 'Fußring, Deckel und 1 weitere')] and 'knopf' not in N.liste('Zimtstangenn-Uebertopf', [], [])[0], was())
welt.update(laeuft=None, offen=[], platten=[P('Übertopf', 'laeuft'), P('Fußring', 'geladen')])
ist('was gerade druckt, ist nicht das Nächste; was auf dem Drucker liegt, startet er dort', was() == [('start', 'Fußring')], was())
welt.update(platten=[P('Übertopf', 'gemacht')])
ist('alles gemacht: kein Vorschlag', was() == [], was())
st = [dict(id='_bereit/A', teil='Brett 1', rest=0, naechster=None), dict(id='_bereit/B', teil='Brett 2', rest=2, naechster=dict(datei='02.nc', voll='02 Schlichten', z='offen', min=141)), dict(id='_bereit/C', teil='Brett 3', rest=1, naechster=dict(datei='01.nc', voll='01 Planen', z='laeuft', min=5))]
l = N.liste('Vogelhaus', st, [dict(name='01 Dach', z='fertig', archiv='a'), dict(name='02 Winkel', z='offen', archiv='b'), dict(name='02 Winkel alt', z='alt', archiv='c')])
ist('von anderswo: der nächste Job, dann was noch nicht gedruckt ist', [(x['was'], x['name']) for x in l] == [('fraesen', '02 Schlichten'), ('drucken', '02 Winkel')] and l[0]['text'] == 'Brett 2 · 2 h 21 min' and l[0]['datei'] == '02.nc', l)
r = N.wege([dict(id='p1'), dict(id='p2'), dict(id='p1', fragen=1), dict(id='x', url='/schon')])
ist('jede Karte führt auf die Seite des Projekts, wie weit es auch ist', [str(x.get('url')).split('=')[0] for x in r] == ['/werkstatt#projekt'] * 3 + ['/schon'] and r[0]['url'] == r[2]['url'] == '/werkstatt#projekt=Zimtstangenn-Uebertopf', r)
for w in ('drucken', 'löschen'):
    try:
        N.tat('Zimtstangenn-Uebertopf', w)
        ist('nur zwei Knöpfe tun etwas', False)
    except ValueError:
        ist('nur zwei Knöpfe tun etwas', True)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

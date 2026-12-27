"""Laser by hand on a board from stock. vibemill is simulated here, with an invented job: real laser jobs are never queried (personal photos).
Called like probelauf.py: code in $VIBE_WORK, a COPY of the data in $BOARD_WORK_DATA. Prints the boards as JSON (for laserbrett.mjs)."""
import json
import os
import sys

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_vibemill as V

sag = lambda *a: print(*a, file=sys.stderr)


def ist(name, a, b):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    sag('ok', name)


import werkstatt_bestand as B
import werkstatt_fraesjob as J
import werkstatt_handlaser as HL


def brett(name, material, **form):
    x = B.speichern(None, 'werkstueck', dict(name=name, material=material))
    return B.aendern(x['id'], form=dict(dict(form='platte', merkmale=[]), **form), entwurf=False)


loch = lambda x, y, d, **k: dict(dict(art='loch', seite='oben', x=x, y=y, d=d, l=0, b=0, tiefe=0, winkel=0, sicher=True), **k)
eiche = brett('Eiche-Brett 240 × 150', 'Eiche', l=240, b=150, h=18, merkmale=[loch(30, 120, 20), loch(200, 40, 12, tiefe=8), dict(art='ausschnitt', seite='oben', x=180, y=110, l=60, b=40, d=0, tiefe=0, winkel=0, sicher=True)])
scheibe = brett('Buche-Scheibe Ø 160', 'Buche', form='rund', d=160, h=12, merkmale=[loch(0, 60, 8)])
gross = brett('Multiplex 600 × 300', 'Birke Multiplex', l=600, b=300, h=15)
halb = B.aendern(B.speichern(None, 'werkstueck', dict(name='noch nicht fertig'))['id'], entwurf=True)
l = HL.bretter()
ist('nur fertig erfasste, passende zuerst', [(x['nr'], x['zu']) for x in l], [(scheibe['nr'], ''), (eiche['nr'], ''), (gross['nr'], 'zu groß')])
ist('Scheibe: Durchmesser als Breite und Höhe', (l[0]['l'], l[0]['b'], l[0]['h'], l[0]['rund']), (160, 160, 12, True))

A = dict(id='0a1b2c3d', eingaben=dict(titel='Probe', material='Eiche', dicke=18, rohling=[240, 150], fertig=[100, 100], ausfraesen=False, notiz='Für Oma\nWerkstück: %s Eiche-Brett 240 × 150' % eiche['nr'], texte=[]), ergebnis=dict(ok=True, zeit='22.12.2026 08:00', mappe='hand/_bereit/Probe'))
stuecke = [dict(id='hand/_bereit/Probe', titel='Probe', jobs=[dict(datei='01.nc', gefraest=None)], bits=[], dateien=[])]
post = []


def ruf(art, weg, daten=None, *a, **k):
    if art != 'GET':
        post.append((weg, daten))
        return {}
    return stuecke if weg == '/api/mappen' else dict(auftraege=[]) if weg == '/api/hand' else A if weg == '/api/hand/0a1b2c3d' else {}


V._call = ruf
V.VIBEMILL = 'http://nachgestellt'
a = HL.stand(dict(id=['0a1b2c3d']))['auftrag']
ist('der Auftrag kennt sein Brett', (a['stueck']['nr'], a['stueck']['material'], len(a['stueck']['form']['merkmale']), a['stueck']['gelasert']), (eiche['nr'], 'Eiche', 3, False))
ist('die Notiz bleibt, ohne die Zeile mit dem Brett', (a['notiz'], 'Werkstück: ' + eiche['nr'] in a['e']['notiz']), ('Für Oma', True))
HL.tat('zeigen', dict(id='0a1b2c3d'))
ist('auf der Seite des Jobs zum Bereitlegen', J._werkstueck('hand/_bereit/Probe'), [dict(i='layers', t=eiche['nr'] + ' Eiche-Brett 240 × 150', k='aus dem Bestand')])
ist('andere Jobs betrifft es nicht', (J._werkstueck('_bereit/X'), J._werkstueck('hand/_bereit/Y')), ([], []))
stuecke[0]['jobs'][0]['gefraest'] = dict(zeit='2026-12-22 09:00', aktuell=True)
HL.F._merk.clear()
ist('gelasert', HL.stand(dict(id=['0a1b2c3d']))['auftrag']['stueck']['gelasert'], True)
HL.tat('stueck_weg', dict(id='0a1b2c3d'))
ist('aus dem Bestand genommen', (HL.stand(dict(id=['0a1b2c3d']))['auftrag']['stueck'], [x['nr'] for x in HL.bretter()]), (dict(nr=eiche['nr'], weg=True), [scheibe['nr'], gross['nr']]))
B.zurueck(eiche['id'])
ist('und zurückgeholt', [x['nr'] for x in HL.bretter()], [scheibe['nr'], eiche['nr'], gross['nr']])
print(json.dumps(l, ensure_ascii=False))
os._exit(0)

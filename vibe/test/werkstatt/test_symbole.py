"""In the inventory, every item is preceded by a drawn symbol, never its photo. Called like probelauf.py, with a COPY of the data; prints the inventory with examples as JSON (for symbole.mjs)."""
import json
import os
import sys

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_bestand as B

SOLL = {('kleinteil', 'schraube', 'Schrauben M3 × 10'): 'schraube', ('kleinteil', 'schraube', 'Muttern M3'): 'nut', ('kleinteil', 'schraube', 'Einschraubmuffen M3'): 'nut', ('kleinteil', 'magnet', 'Neodym 10 × 3'): 'magnet',
        ('kleinteil', 'kleber', 'Epoxidharz E45'): 'kleber', ('kleinteil', 'andere', 'Hartwachsöl farblos'): 'droplets', ('kleinteil', 'andere', 'Gummifüße'): 'package',
        ('werkzeug', 'hand', 'Hammer klein'): 'hammer', ('werkzeug', 'hand', 'Inbusschlüssel-Satz'): 'wrench', ('werkzeug', 'spann', 'Schraubzwinge klein'): 'zwinge', ('werkzeug', 'mess', 'Messschieber'): 'ruler', ('werkzeug', 'maschine', 'Akkuschrauber'): 'drill',
        ('elektronik', '', 'ESP32-C3 SuperMini'): 'cpu', ('elektronik', '', 'LED-Streifen warmweiß'): 'lightbulb', ('elektronik', '', 'USB-C-Netzteil'): 'plug', ('elektronik', '', 'Litze 0,5 mm²'): 'cable', ('elektronik', '', 'Drehgeber EC11'): 'sliders-horizontal',
        ('elektronik', '', 'Lochrasterplatine'): 'circuit-board', ('druck3d', 'duese', 'Düse 0,4 gehärtet'): 'duese', ('druck3d', 'ersatz', 'Ersatz-Lüfter'): 'cog', ('druck3d', 'verbrauch', 'Trockenmittel'): 'droplets'}
schlecht = 0
for (art, unter, name), soll in SOLL.items():
    x = B.speichern(None, art, dict(name=name, unter=unter, menge=2))
    ist = B.zeichen(x)
    if ist != soll:
        schlecht += 1
        print('FEHLER %s: %s statt %s' % (name, ist, soll), file=sys.stderr)
s = B.stand()
print(json.dumps(s, ensure_ascii=False))
print('%d Symbole, %d falsch' % (len(SOLL), schlecht), file=sys.stderr)
os._exit(1 if schlecht else 0)

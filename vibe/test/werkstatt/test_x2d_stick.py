""""Liegt auf dem X2D" is shown only if the file really is there (once two files had long been deleted, yet the page still sent the user to the printer). Invented list, no printer."""
import os
import sys
import time
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_x2d_netz as X

X.starte = lambda: None
t = time.time()
e = lambda name, z='da', vor=3600: dict(id=name[:6], name=name, pfad='/x/' + name, z=z, t=t - vor - 60, ende=t - vor if z == 'da' else None, prozent=0, text='')
X._auf['d'] = dict(eintraege=[e('01-Weg-PLA.gcode.3mf'), e('02-Da-PLA.gcode.3mf'), e('03-Oben-PLA.gcode.3mf'), e('04-Eben-PLA.gcode.3mf', vor=10), e('05-Wartet-PLA.gcode.3mf', 'wartet')],
                   unsere={}, raeumen={}, stick=dict(t=t - 600, dateien={X.ZIEL + '/02-Da-PLA.gcode.3mf': [1, 1], '/03-Oben-PLA.gcode.3mf': [1, 1]}))
schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else mehr))


l = [q['name'][:2] for q in X.schlange()]
ist('gelöscht: steht nicht mehr als geladen da', '01' not in l, l)
ist('was dort liegt, im Ordner oder ganz oben, bleibt', '02' in l and '03' in l, l)
ist('eben geladen, seitdem nicht nachgesehen: bleibt', '04' in l, l)
ist('was noch wartet, bleibt', '05' in l, l)
k = lambda n: X.kurz(n).get('datei') or X.kurz(n).get('eintrag') or next((v for v in X.kurz(n).values() if isinstance(v, dict) and v.get('name') == n), None)
ist('der Knopf im Slicer weiß es auch', k('01-Weg-PLA.gcode.3mf') is None and k('02-Da-PLA.gcode.3mf') is not None, X.kurz('01-Weg-PLA.gcode.3mf'))
X._auf['d']['stick'] = dict(t=0, dateien={})
ist('Stick noch nie gesehen: es gilt, was geladen wurde', len(X.schlange()) == 5)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

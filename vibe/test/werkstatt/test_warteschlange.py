"""What is still being calculated, in the order it arrives. Everything simulated. pytest.sh test_warteschlange.py"""
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_fraese as F
import werkstatt_schaubild as SB
import werkstatt_warteschlange as WS
import werkstatt_zeit as Z


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


m = lambda i, titel, n: dict(id=i, titel=titel, erstellt='23.12.2026 10:00', jobs=[dict(datei='%02d_schruppen.nc' % k, nr=k) for k in range(1, n + 1)])
welt = [m('_bereit/Shelly', 'Shelly-Rahmen', 3), m('_bereit/Haus', 'Vogelhaus – Haus Muster', 2)]
F._leise = lambda weg, alt=0, sonst=None: welt if weg == '/api/mappen' else sonst
Z.kommt = lambda: [('_bereit/Haus', ['01_schruppen.nc'])]
SB.kommt = lambda n=400: [('_bereit/Shelly', '02_schruppen.nc'), ('_bereit/Shelly', '03_schruppen.nc'), ('_bereit/Haus', '02_schruppen.nc'), ('_bereit/Weg', '01_x.nc')]
WS._dauer = lambda n: 7
d = WS._sammle()
ist('in ihrer Reihenfolge, 3D zuerst', [(g['art'], g['titel'], g['n']) for g in d['gruppen']], [('3d', 'Vogelhaus – Haus Muster', 1), ('bild', 'Shelly-Rahmen', 2), ('bild', 'Vogelhaus – Haus Muster', 1), ('bild', 'Auftrag', 1)])
ist('mehrere Jobs in einer Zeile, einzeln zum Aufklappen', (d['gruppen'][1]['was'], len(d['gruppen'][1]['teile']), d['gruppen'][1]['teile'][0][:2]), ('2 Jobs', 2, '02'))
ist('mit 3D dabei keine Zeit: sie wäre geraten', d['min'], None)
Z.kommt = lambda: []
ist('nur Bilder: so lange dauert es etwa', WS._sammle()['min'], 7)
SB.kommt = lambda n=400: (_ for _ in ()).throw(OSError('weg'))
WS._merk.update(t=0.0, laeuft=False); WS.liste(); time.sleep(.5)
ist('geht es nicht, bleibt die Seite trotzdem', (WS._merk['laeuft'], isinstance(WS.liste()['n'], int)), (False, True))

# ---- the real watchers report the same thing they order next
import importlib
importlib.reload(SB)
SB._alles = lambda: iter([('_bereit/A', '1.nc'), ('_bereit/A', '2.nc'), ('_bereit/A', '1.nc'), ('_bereit/B', '1.nc')])
SB._fehlt = lambda mid, datei: None if (mid, datei) == ('_bereit/A', '2.nc') else mid + datei
ist('was kein Bild hat, jedes einmal', SB.kommt(), [('_bereit/A', '1.nc'), ('_bereit/B', '1.nc')])
SB._warten['x'] = dict(mid='_bereit/B', datei='1.nc')
ist('was schon bestellt ist, zuerst', SB.kommt(), [('_bereit/B', '1.nc'), ('_bereit/A', '1.nc')])
print('ALLES GUT')

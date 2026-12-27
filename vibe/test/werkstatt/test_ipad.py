"""The iPad as a second camera: when a job is finished and the iPad is set to filming, the iPad image appears in addition to the live image, not an old image. vibemill is simulated, nothing goes out. Invoked like probelauf.py: code in $VIBE_WORK, a COPY of the data in $BOARD_WORK_DATA."""
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import urllib.request

urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(AssertionError('hier geht nichts ins Netz'))
import werkstatt_fahren as FA
import werkstatt_fraese as F
import werkstatt_vibemill as V


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name)


V.VIBEMILL = V.VIBEMILL or 'http://nirgends'
M = '_bereit/Probe'
STATUS = dict(lauf=dict(status='laeuft', mappe=M, datei='01_a.nc', dauer_s=100, rest_s=50), verbindung=dict(verbindung='verbunden', frisch=True, zustand='Fraest'), ha=dict(steckdose_an=True, kamera='camera.x'))
FILM = dict(bilder=700, letztes=time.strftime('%Y%m%d-%H%M%S'))
post = []
hol = lambda weg, alter=0: STATUS if weg == '/api/status' else [dict(id=M, titel='Probe', projekt='Probe', jobs=[dict(datei='01_a.nc', nr=1)])] if weg == '/api/mappen' else dict(FILM) if weg.startswith('/api/zeitraffer?') else {}
F._hol = hol
V._call = lambda art, weg, *a, **k: post.append((art, weg)) or dict(bilder=701)
vor = lambda s: time.strftime('%Y%m%d-%H%M%S', time.localtime(time.time() - s))

k = F.jetzt_kurz()
ist('ein Job wird gefräst: das iPad filmt', (k['jetzt_fraese']['z'], k['jetzt_fraese']['mappe'], k['live']), ('laeuft', M, False))
F.zeitraffer_bild(M, '01_a.nc', b'\xff\xd8x')
ist('das Bild geht zu vibemill', post[-1][1].startswith('/api/zeitraffer/bild?mappe=_bereit'))
ist('und steht im Reiter Fräse', F.stand()['zweite']['mappe'], M)

STATUS['lauf'].update(status='fertig', rest_s=0)
FILM['letztes'] = vor(38 * 60)
ist('fertig: das Bild von vor 38 Minuten ist weg', F.stand()['zweite'], None)
k = F.jetzt_kurz()
ist('das iPad soll zeigen, was es sieht', k['live'])
k = F.jetzt_kurz(False)
ist('auch das iPad, das noch die alte Seite offen hat', (k['jetzt_fraese']['z'], k['jetzt_fraese']['mappe'], k['zeitraffer']), ('laeuft', 'live', None))
n = len(post)
ist('ein Livebild nimmt der Server selbst', F.zeitraffer_bild('live', '', b'\xff\xd8jetzt'), dict(bilder=None))
ist('nicht zu vibemill, in keinen Film', len(post), n)
z = F.stand()['zweite']
ist('jetzt steht es da, frisch', (z['mappe'], time.time() - z['t'] < 5), ('live', True))
ist('und ist abzuholen', F.zweites_bild('live'), ('image/jpeg', b'\xff\xd8jetzt'))
ist('beim Messen der Platte auch auf der Seite Fahren', FA.stand()['zweite']['mappe'], 'live')
import werkstatt_fraesjob as J
import werkstatt_neustart as N
N._merk(t=time.time(), schritt='hoch', hoch=time.time())
ist('und während die Fräse neu startet („immer alle momentan verfügbaren Livefeeds“)', (J.lauf()['z'], J.lauf()['zweite']['mappe']), ('neustart', 'live'))
N._merk()
F._live['t'] = time.time() - 130
ist('iPad aus: nach zwei Minuten ist es weg', F.stand()['zweite'], None)
F._live['t'] = time.time() - 400
try:
    F.zweites_bild('live')
    raise SystemExit('FEHLER altes Livebild')
except LookupError:
    print('ok ein altes Livebild gibt er nicht her')
try:
    F.zeitraffer_bild('live', '', b'<html>')
    raise SystemExit('FEHLER kein Bild')
except ValueError:
    print('ok was kein Bild ist, nimmt er nicht')

STATUS['lauf'].update(status='laeuft', rest_s=50)
FILM['letztes'] = vor(300)
ist('Job läuft, das iPad ist kurz weg: das letzte Bild bleibt mit seinem Alter', F.stand()['zweite']['mappe'], M)
STATUS['lauf'].update(status='laeuft', wechsel_jetzt=dict(kurz='T3'))
ist('Werkzeugwechsel: es zeigt live', F.jetzt_kurz()['live'])

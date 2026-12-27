"""Errors in the program itself do not go unnoticed: from the page, from a request, from a background watcher. What the app tells the user on purpose arrives as before. pytest.sh test_pannen.py"""
import json
import os
import subprocess
import sys
import threading
import urllib.error
from types import SimpleNamespace as N

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import project_http as H
import werkstatt_bestand as B
import werkstatt_pannen as PN


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


class Leitung:
    """what the page receives"""
    def __init__(self): self.antwort = None
    def _send(self, code, body, *a, **k): self.antwort = (code, body.get('error') if isinstance(body, dict) else body)


def frage(fn, vorher=None):
    h = Leitung()
    H.route = lambda h, *a: (vorher and vorher(h), fn())[1]
    H.dispatch(h, N(path='/werkstatt/tat'), '', None)
    return h.antwort


zahl = lambda: len(PN.liste())
PN.DATEI.unlink(missing_ok=True)

# ---- absichtlich gesagt: seine Worte, nichts notiert
ist('ein gewollter Satz kommt an', frage(lambda: B.finde('000000000000')), (404, 'Das gibt es im Bestand nicht mehr.'))
ist('auch als Wertfehler', frage(lambda: B.speichern(None, 'quark', {})), (400, 'Diese Gruppe gibt es nicht.'))
ist('und auch, wenn er mitten in der Zeile steht', frage(lambda: B._sauber(dict(rest_g='viel'), 'filament')), (400, '„viel“ ist keine Zahl.'))
ist('nichts davon ist eine Panne', zahl(), 0)

# ---- an error in the program
ist('ein Schlüssel, den es nicht gibt', frage(lambda: B.felder()['gibtesnicht']), (404, PN.SATZ))
ist('eine Zahl, die keine ist', frage(lambda: int('x')), (400, PN.SATZ))
ist('ein Name, den es nicht gibt', frage(lambda: gibt_es_nicht), (500, PN.SATZ))  # noqa: F821
ist('eine Datei, die fehlt', frage(lambda: open('/gibt/es/nicht')), (503, PN.SATZ))
ist('vier Pannen notiert', zahl(), 4)
ist('mit Ort', any(x['seite'] == '/werkstatt/tat' and 'NameError' in x['was'] for x in PN.liste()))
frage(lambda: int('x'))
ist('dieselbe wird gezählt, nicht noch einmal geschrieben', (zahl(), max(x['n'] for x in PN.liste())), (4, 2))

# ---- a machine is currently not there: not our error
def weg():
    raise_ = urllib.error.URLError('refused')
    exec(compile('def f(e):\n    raise e\n', '/fremd/urllib.py', 'exec'), g := {})
    g['f'](raise_)


ist('keine Antwort', frage(weg), (503, PN.STILL))
ist('zu langsam', frage(lambda: subprocess.run([sys.executable, '-c', 'import time;time.sleep(3)'], timeout=.2)), (503, 'Das hat zu lange gedauert. Gespeichert ist der Stand davor.'))
ist('das Handy ist weg', frage(lambda: (_ for _ in ()).throw(BrokenPipeError())), None)
ist('auch davon nichts notiert', zahl(), 4)
ist('hat die Antwort schon angefangen, kommt nichts dahinter', (frage(lambda: gibt_es_auch_nicht, lambda h: setattr(h, 'begonnen', True)), zahl()), (None, 5))  # noqa: F821

# ---- from the page and from the background
ist('die Seite meldet', PN.merke(json.dumps(dict(t='TypeError: x is undefined', wo='vibe-bestand.js:105:394', seite='/werkstatt#bestand')), 'abc'))
ist('Unsinn nicht', PN.merke('kein json') or PN.merke('[]') or PN.merke('{}'), False)
import serve
threading.excepthook = serve._faden_bricht
t = threading.Thread(target=lambda: B.felder()['fehlt'], name='zeit waechter')
t.start(); t.join()
ist('ein Wächter, der stirbt', any(x['seite'] == 'im Hintergrund: zeit waechter' for x in PN.liste()))
ist('neueste zuerst', PN.liste()[0]['z'] >= PN.liste()[-1]['z'])
for i in range(260):
    PN.merke(json.dumps(dict(t='Fehler %d' % i)))
ist('die Liste wächst nicht ohne Ende', zahl(), PN.HOECHSTENS)
print('ALLES GUT')

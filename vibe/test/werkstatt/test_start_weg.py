"""Starting hits exactly the half minute in which the mill's Wi-Fi is silent ("Not started: vibeFab is not connected to the mill", although it was back right afterward).
Nothing has gone to the mill yet: the job stays put, the page says what it is waiting for, the user can withdraw it, and it goes out as soon as the mill answers. vibemill is only simulated. pytest.sh test_start_weg.py"""
import os
import sys
import threading
import time
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_fraesjob as J

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:500] for m in mehr]), flush=True)


rufe, da = [], [False]
NEIN = 'vibemill refused (400): vibemill ist nicht mit der Fräse verbunden'


def ruf(art, pfad, *a, **k):
    rufe.append(pfad)
    if pfad == '/api/fraese/start' and not da[0]:
        raise ValueError(NEIN)
    return {}


J.V._call = ruf
J._frag = lambda *a, **k: rufe.append(a[1]) or {}
J._status = lambda *a: dict(verbindung=dict(frisch=da[0], zustand='Bereit' if da[0] else None), lauf={})
J._finde = lambda m, d=None: (dict(id=m, jobs=[]), None)
J._namen = lambda m: {}
J.F._vergiss = lambda *a: None
p = dict(mappe='_bereit/A', datei='06_x.nc', koerper=dict(mappe='_bereit/A', datei='06_x.nc'))


def starte():
    J._startet.clear()
    J._startet.update(z='startet', t=time.time(), mappe=p['mappe'], datei=p['datei'], halt=False)
    t = threading.Thread(target=J._start_senden, args=(p,), daemon=True)
    t.start()
    return t


t = starte()
time.sleep(2.5)
ist('die Verbindung ist weg: Der Start wartet, statt aufzugeben', J._startet['z'] == 'startet' and J._startet.get('wartet') and rufe.count('/api/fraese/start') == 1, dict(J._startet), rufe)
da[0] = True
t.join(8)
ist('sie ist wieder da: Er geht genau einmal hinaus', J._startet['z'] == 'ok' and rufe.count('/api/fraese/start') == 2 and not J._startet.get('wartet'), dict(J._startet), rufe)
da[0], rufe[:] = False, []
t = starte()
time.sleep(2.5)
J._halt('abbrechen')
da[0] = True
t.join(8)
ist('zurückgenommen, solange er wartet: Es geht nichts hinaus', J._startet['z'] == 'nein' and rufe.count('/api/fraese/start') == 1 and 'Abgebrochen' in J._startet['text'] and '/api/fraese/abbrechen' not in rufe, dict(J._startet), rufe)
da[0], rufe[:], J.WARTET_WEG = False, [], 3
t = starte()
t.join(12)
ist('kommt sie nicht wieder, sagt er es: ' + J._startet['text'], J._startet['z'] == 'nein' and 'kommt gerade nicht wieder' in J._startet['text'], dict(J._startet))
NEIN = 'vibemill refused (400): Nicht gestartet: Auf der Karte liegt x nicht in dieser Fassung'
rufe[:] = []
t = starte()
t.join(6)
ist('ein echtes Nein bleibt ein Nein, sofort', J._startet['z'] == 'nein' and rufe.count('/api/fraese/start') == 1 and J._startet.get('fehlt'), dict(J._startet))
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)

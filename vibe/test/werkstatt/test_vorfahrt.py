"""A start takes priority over the nightly loading (once the loading of project files began between two jobs, and the start page only said "Die Fräse verbindet sich").
With a simulated vibemill. pytest.sh test_vorfahrt.py"""
import os
import sys
import time
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_fraese as F
import werkstatt_fraesjob as J
import werkstatt_vorfahrt as VF

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:500] for m in mehr]), flush=True)


post = []
schlange = [dict(id='aa11', mappe='_bereit/Kachel', datei='05_rinnen.nc', status='laedt', upload='u1'), dict(id='bb22', mappe='_bereit/Kachel', datei='07_schlichten.nc', status='wartet')]
lauf = dict(mappe='_bereit/Sockel', datei='05_oben.nc', status='fertig')
verb = dict(verbindung='sucht', zustand=None, belegt=dict(art='hochladen'))
MAPPEN = [dict(id='_bereit/Sockel', jobs=[dict(datei='05_oben.nc', gefraest=dict(aktuell=True)), dict(datei='06_schlichten.nc')])]
J._frisch = lambda weg, alter, zeit=20: dict(eintraege=schlange) if weg == '/api/schlange' else None
J._status = lambda alter=1.2: dict(lauf=lauf, verbindung=verb)
J._frag = lambda art, weg, daten=None, zeit=20, roh=None: post.append((art, weg, daten))
F._leise = lambda weg, *r: MAPPEN if weg == '/api/mappen' else (r[1] if len(r) > 1 else None)
VF._schreib(None)
m = dict(id='_bereit/Sockel')
s = J._nicht_jetzt(J._status(), m, '06_schlichten.nc')
ist('die Startseite sagt, was im Weg ist, und holt sich die Fräse', s == dict(z='warten', text='Unterbricht das Laden', platz=True), s)
ist('ansehen allein unterbricht nichts', not post)
ist('das Laden hält an', VF.platz('_bereit/Sockel', '06_schlichten.nc') and post == [('POST', '/api/hochladen/stopp', dict(id='u1'))] and VF._lies()['ids'] == ['aa11'], post)
schlange[0].update(mappe='_bereit/Sockel', datei='06_schlichten.nc')
post.clear()
ist('die Datei, die er gleich braucht, lädt zu Ende', not VF.platz('_bereit/Sockel', '06_schlichten.nc') and not post and VF.sagt('_bereit/Sockel', '06_schlichten.nc')['text'] == 'Diese Datei wird noch geladen')
# ---- and afterwards it continues on its own
schlange[0].update(status='angehalten')
verb.clear()
verb.update(verbindung='verbunden', frisch=True, zustand='Bereit', belegt=None)
nacht = time.mktime((2026, 12, 23, 1, 0, 0, 0, 0, -1))
VF._schreib(dict(ids=['aa11'], t=nacht - 60))
VF._z.update(unruhe=0.0, wollte=0.0)
echt, time.time = time.time, lambda: nacht
ist('die Seite sagt, wann es weitergeht, und nennt es keinen Fehler', VF.pause() == dict(ids=['aa11'], text='Geht um 1:44 weiter'), VF.pause())
time.time = echt
ist('gleich danach noch nicht', not VF._schau(nacht))
ist('mitten in einem Auftrag auch nach zwanzig Minuten nicht', not VF._schau(nacht + 1200) and not post)
lauf.update(status='laeuft')
VF._schau(nacht + 1300)
lauf.update(status='fertig')
ist('hat sie inzwischen gefräst, zählt die Ruhe von vorn', not VF._schau(nacht + 2800) and not VF._schau(nacht + 3900))
ist('nach einer Dreiviertelstunde Ruhe lädt sie weiter', VF._schau(nacht + 4100) and [p[1] for p in post] == ['/api/schlange/aa11/nochmal', '/api/schlange/freigabe'] and not VF._lies(), post)
post.clear()
VF._schreib(dict(ids=['cc33'], t=0))
MAPPEN[0]['jobs'][1]['gefraest'] = dict(aktuell=True)
VF._z.update(unruhe=nacht, wollte=0.0)
ist('ist der Auftrag fertig, reichen zehn Minuten', not VF._schau(nacht + 500) and VF._schau(nacht + 700), post)
post.clear()
VF._schreib(dict(ids=['dd44'], t=0))
tag = time.mktime((2026, 12, 23, 12, 0, 0, 0, 0, -1))
VF._z.update(unruhe=tag - 3600, wollte=0.0)
ist('am Tag wartet es auf die nächste Nacht', VF._schau(tag) and [p[1] for p in post] == ['/api/schlange/dd44/nochmal'], post)
# ---- after a restart of vibeFab it still knows how long the mill has been idle: the end of the last job counts
VF._schreib(dict(ids=['ee55'], t=0))
VF._z.update(unruhe=0.0, wollte=0.0)
MAPPEN[0]['jobs'][1]['gefraest'] = None
lauf.update(anker_wand=nacht - 2800)
post.clear()
ist('nach einem Neustart wartet es nicht noch einmal von vorn', VF._schau(nacht) and post, post)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

"""What the milling page shows when nothing is running: the finished job for a quarter of an hour, then what is ready, or nothing. With a simulated vibemill. pytest.sh test_vorschlag.py"""
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_fraese as F
import werkstatt_fraesjob as J
import werkstatt_vibemill as V

V.VIBEMILL = 'http://127.0.0.1:9'
jetzt, D = time.time(), lambda t: time.strftime('%d.%m.%Y %H:%M', time.localtime(t))


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


job = lambda nr, name, **k: dict(nr=nr, datei='%02d_%s.nc' % (nr, name), minuten=10, laufzeit_s=600, **k)
fertig = dict(gefraest=dict(aktuell=True, zeit='2026-12-22 20:32', zahl=1))
MAPPEN = [dict(id='_bereit/Haus_Brett_6', titel='Haus – Brett 6', projekt='Haus', werkstueck='Brett 6', erstellt=D(jetzt - 7200), jobs=[job(1, 'laser', **fertig), job(2, 'wand', **fertig)]),
          dict(id='_bereit/Flamingo_Sockel', titel='Flamingo – Sockel', projekt='Flamingo', werkstueck='Sockel', erstellt=D(jetzt - 600), jobs=[job(1, 'unten'), job(2, 'oben')]),
          dict(id='_bereit/Alt_Teil', titel='Alt – Teil', projekt='Alt', werkstueck='Teil', erstellt=D(jetzt - 30 * 86400), jobs=[job(1, 'lang_her')]),
          dict(id='_bereit/Neu_Noch_Nicht', titel='Neu – noch nicht geladen', projekt='Neu', werkstueck='Teil', erstellt=D(jetzt - 60), jobs=[job(1, 'laedt')])]
KARTE = dict(ordner=[dict(mappe=dict(id=m), dateien=[dict(name=n, job=True) for n in l]) for m, l in (('_bereit/Haus_Brett_6', ['01_laser.nc', '02_wand.nc']), ('_bereit/Flamingo_Sockel', ['01_unten.nc', '02_oben.nc']), ('_bereit/Alt_Teil', ['01_lang_her.nc']))])
LAUF = dict(mappe='_bereit/Haus_Brett_6', datei='02_wand.nc', status='fertig', gestartet_um=jetzt - 3600, anker_wand=jetzt - 300, job=dict(nr=2, gesamt=2), meldungen=[dict(zeit=jetzt - 300, text='Datei fertig: 02_wand.nc')])
STATUS = dict(verbindung=dict(verbindung='verbunden', zustand='Bereit', frisch=True, alter_s=.2, x=0, y=0, z=80, werkzeug=1), lauf=LAUF, ha=dict(steckdose_an=True, kamera=True, leistung_w=15), kette={})
ANTWORT = {'/api/mappen': MAPPEN, '/api/status': STATUS, '/api/karte': KARTE, '/api/schlange': dict(eintraege=[], stand='leer')}


def hol(weg, *a, **k):
    if weg.split('?')[0] in ANTWORT and '?' not in weg:
        return ANTWORT[weg]
    raise RuntimeError('stumm')


for M in (F, J):
    for n in ('_hol', '_leise', '_frisch', '_schnell'):
        if hasattr(M, n):
            setattr(M, n, lambda weg, alter=0, sonst=None, *a, _n=n, **k: (ANTWORT.get(weg, sonst) if _n in ('_leise', '_schnell') else hol(weg)))
if hasattr(J, '_status'):
    J._status = lambda *a: STATUS
F._abgelegt['lauf'] = ''
J.LAGE.verloren = lambda s: 0
F.zweite = lambda *a: None
F.waerme = lambda: {}

d = J.lauf()
ist('fünf Minuten nach dem Ende steht der fertige Job da', (d['z'], (d.get('job') or {}).get('datei'), d.get('vorschlag')), ('fertig', '02_wand.nc', None))
LAUF['anker_wand'] = jetzt - 1000
d = J.lauf()
ist('nach einer Viertelstunde ist er weg', (d['z'], d['text'], d.get('job'), d['meldungen']), ('frei', 'Bereit', None, []))
v = d['vorschlag']
ist('dafür steht da, was bereitliegt', (v['mappe'], v['datei'], v['name'], v['gesamt'], v['fertig']), ('_bereit/Flamingo_Sockel', '01_unten.nc', '01 Unten', 2, 0))
MAPPEN[1]['jobs'][0].update(fertig)
ist('ist der erste gefräst, der zweite', J.vorschlag()['datei'], '02_oben.nc')
J.nicht_jetzt('_bereit/Flamingo_Sockel')
ist('weggetippt: nichts (was noch lädt oder lange her ist, bietet er nicht an)', J.vorschlag(), None)
MAPPEN[1]['erstellt'] = D(jetzt + 60)
ist('eine neue Fassung bietet er wieder an', J.vorschlag()['mappe'], '_bereit/Flamingo_Sockel')
F._abgelegt['lauf'], LAUF['anker_wand'] = F._lauf_id(LAUF), jetzt - 60
ist('selbst weggelegt gilt sofort', J.lauf()['z'], 'frei')
F._abgelegt['lauf'] = ''
MAPPEN[0]['jobs'].append(job(3, 'rest'))
LAUF['anker_wand'] = jetzt - 7200
ist('ist vom Stück noch etwas offen, bleibt er stehen', J.lauf()['z'], 'fertig')
# ---------------------------------------------------------------- it measures the board: for the job that comes
MAPPEN[1]['jobs'][0].pop('gefraest')
ANTWORT['/api/fraese/brettcheck'] = dict(laeuft=True, mappe='_bereit/Flamingo_Sockel', datei='01_unten.nc', schritt='brett', i=2, n=22, beginn=jetzt)
STATUS['verbindung'].update(zustand='Fraest', belegt=dict(art='brettcheck', wer='Brett-Check'))
d = J.lauf()
ist('beim Messen steht der Job da, für den gemessen wird', (d['z'], d['text'], d['job']['name'], d['job']['titel'], d['job']['nr'], d['job']['gesamt'], d['stopp'], d.get('vorschlag')), ('misst', 'Misst das Brett, 2 von 22', '01 Unten', 'Flamingo – Sockel', 1, 2, True, None))
j = F._jetzt(STATUS, MAPPEN)
ist('auf der Startseite auch', (j['z'], j['text'], j['titel'], j['name'], j['prozent']), ('laeuft', 'Misst das Brett', 'Flamingo – Sockel', 'Unten', 9))
print('ALLES GUT')

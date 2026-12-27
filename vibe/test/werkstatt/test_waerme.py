"""Spindle temperature: what the mill reports is read correctly, and a warning is given exactly once before the mill stops by itself at 70 °C.
Runs without a mill and without vibemill: docker exec -i vibefab python3 - < vibe/test/werkstatt/test_waerme.py (other folder with the .py files: -e VIBE_WORK=…)"""
import os
import sys
import time

sys.path.insert(0, os.environ.get('VIBE_WORK', '/app/v10/work'))
import werkstatt_fraese as F
import werkstatt_meldungen as M

gut = 0


def ist(name, a, b):
    global gut
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    gut += 1


# ---- reading
WEG = '/api/fraese/abfrage'


def antwort(alter=1, **d):
    F._merk[WEG] = dict(t=time.time() - alter, d=dict(dict(vibemill_verbindung='verbunden', spindel_temperatur=35.2, netzteil_temperatur=29.6), **d), laeuft=True)          # (laeuft: nothing is fetched)
    return F.waerme()


ist('normal', antwort(), dict(grad=35.2, netzteil=29.6, stufe=''))
ist('warm', antwort(spindel_temperatur=45.0)['stufe'], 'warm')
ist('heiss', antwort(spindel_temperatur=55.04)['stufe'], 'heiss')
ist('nicht verbunden', antwort(vibemill_verbindung='aus'), {})
ist('alt', antwort(alter=60), {})
ist('Fühler 0', antwort(spindel_temperatur=0), {})
ist('Fühler unendlich', antwort(spindel_temperatur=float('inf')), {})
ist('ohne Netzteil', antwort(netzteil_temperatur=None), dict(grad=35.2, stufe=''))

# ---- warning
gesagt = []
b, m = M.Buch(schick=gesagt.append), {}
s = dict(lauf=dict(status='laeuft', mappe='_bereit/Test', datei='01_T1_test.nc', gestartet_um=1000, rest_s=3600, job=dict(nr=1, gesamt=2)), verbindung=dict(frisch=True, verbindung='verbunden', zustand='Fraest', auftrag_laeuft=True), ha=dict(steckdose_an=True))


def blick(t, grad):
    f = dict(M.fraese_aus(s, dict(titel='Test', name='Test'), {}, F.jobname), warm=dict(grad=grad, stufe='heiss' if grad >= F.HEISS else 'warm' if grad >= F.WARM else '') if grad else {})
    M.fraese_schritt(b, m, f, t)
    return [x['titel'] for x in b.offen if x['tag'] == 'cnc-waerme'], len(gesagt)


ist('35 Grad', blick(2000, 35.2), ([], 0))
ist('48 Grad: warm, keine Meldung', blick(2015, 48), ([], 0))
ist('56 Grad: ein Blick reicht nicht', blick(2030, 56), ([], 0))
ist('57 Grad: gemeldet', blick(2045, 57), (['Die Spindel wird heiß'], 1))
ist('58 Grad: nicht noch einmal', blick(2060, 58), (['Die Spindel wird heiß'], 1))
ist('50 Grad: bleibt stehen', blick(2075, 50), (['Die Spindel wird heiß'], 1))
ist('56 Grad: immer noch dieselbe', blick(2090, 56), (['Die Spindel wird heiß'], 1))
ist('40 Grad: weg', blick(2105, 40), ([], 1))
ist('ein einzelner Ausreißer', (blick(2120, 90), blick(2135, 36)), (([], 1), ([], 1)))
ist('wieder heiß: neue Meldung', (blick(2150, 60), blick(2165, 61)), (([], 1), (['Die Spindel wird heiß'], 2)))
ist('keine Verbindung: nichts behauptet', blick(2180, None), ([], 2))
print('%d Prüfungen in Ordnung. Text: %s' % (gut, gesagt[0]['text']))

# ---- the operating page's values: none of them may be missing something (the page once broke while files were being loaded, and the mill had no speed to report)
import werkstatt_fraesjob as J  # noqa: E402
for v in ({}, dict(spindel=None, vorschub=None, zeile=None, werkzeug=None, x=None), dict(spindel=0, werkzeug=3, x=1.5, y=2, z=3, a=330), dict(spindel=11997.6, vorschub=300, zeile=5, werkzeug=-1, auftrag_laeuft=True)):
    for w in ({}, dict(grad=35.2, stufe=''), dict(grad=35.2, netzteil=29.6, stufe='')):
        ist('Werte %s %s' % (sorted(v), sorted(w)), all(isinstance(x, list) and x[1] for x in J._werte(v, w)), True)
ist('Spindel ganz', dict(J._werte(dict(spindel=11997.6), dict(grad=35.2)))['Spindel'], '11.998 U/min · 35,2 °C')
s2 = dict(lauf=dict(status='frei'), verbindung=dict(frisch=False, belegt=dict(art='hochladen')), ha=dict(steckdose_an=True, maschine=dict(erreichbar=False, halt='Motorfehler Z')))
ist('beim Laden keine alte Störung', (F._jetzt(s2, [])['z'], F._jetzt(s2, [])['text']), ('frei', 'Lädt Dateien'))
s2['ha']['maschine']['erreichbar'] = True
ist('echte Störung über HA', F._jetzt(s2, [])['z'], 'stoerung')
print('%d Prüfungen in Ordnung, mit der Bedienseite' % gut)

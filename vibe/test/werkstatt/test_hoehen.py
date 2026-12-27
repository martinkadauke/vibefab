"""A job computed from the height of the spoilboard is valid only with the current height (a tile computed with the previous day's height, while the board had been planned 0.3 mm lower in between). Simulated.
pytest.sh test_hoehen.py"""
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_eingang as E
import werkstatt_fraese as F
import werkstatt_fraesjob as J
import werkstatt_opferstueck as OP


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


T = time.time()
Z = lambda t: time.strftime('%Y-%m-%d %H:%M', time.localtime(t))
karte, gilt, liegt = dict(zeit=Z(T - 86400)), [False], [dict(id='op1', nr='OP1')]
OP.aktiv = OP.merke_karte = lambda: liegt[0]
OP._gemessen = lambda x, da: (karte, gilt[0])
REZEPT = dict(ausstehend=True, wartet_auf='01_hinten.nc', rechnen=dict(args=['1', '{mappe}', '--brett', '{brett}', '--mdf', '{mdf}']))
BLATT = dict(dateien={'01_hinten.nc': {}, '03_vorne.nc': REZEPT, '04_vorne.nc': {}})
OP._einrichten = lambda mid: BLATT
E._blatt = lambda m: BLATT
M = dict(id='_bereit/Kachel', titel='Kachel', erstellt=time.strftime('%d.%m.%Y %H:%M', time.localtime(T - 7200)))
stand = dict(zustand='fertig', seit=T - 600)
voll = dict(M, platzhalter=[dict(datei='03_vorne.nc', auto=True, wartet_gelaufen=True, stand=stand)])
was = lambda datei='03_vorne.nc': (J._hoehen(M, voll, datei) or {}).get('was')

ist('gefräst seit dem Abtasten: erst messen', was(), 'messen')
ist('es steht da, was zu tun ist', J._hoehen(M, voll, '03_vorne.nc')['text'], 'Nimm das Brett ab, zieh alle Stifte und tast OP1 ab. Aus dieser Höhe rechnet der Server den Job neu.')
ist('der große Knopf führt dorthin', J._erst(M, dict(datei='03_vorne.nc')), dict(platte='op1', tun='OP1 abtasten'))
ist('andere Jobs hält das nicht auf', (was('01_hinten.nc'), was('04_vorne.nc')), (None, None))
gilt[0], karte['zeit'] = True, Z(T - 1800)
ist('abgetastet und danach gerechnet: gut', was(), None)
karte['zeit'] = Z(T - 60)
ist('neu abgetastet nach dem Rechnen: noch einmal rechnen', was(), 'rechnen')

los, alle = [], [M]
F._leise = lambda weg, alter=0, sonst=None, *a: alle if weg == '/api/mappen' else sonst
J._voll = lambda mid: voll
J.rechnen = lambda mid, datei=None, neu=False: los.append((mid, datei, neu)) or [datei]
ist('das tut die App von selbst', (E._nachrechnen(), los), (True, [('_bereit/Kachel', '03_vorne.nc', True)]))
ist('einmal je Messung', (E._nachrechnen(), len(los)), (False, 1))
karte['zeit'] = Z(T + 60)
ist('bei der nächsten Messung wieder', (E._nachrechnen(), len(los)), (True, 2))
stand['zustand'] = 'laeuft'
karte['zeit'] = Z(T + 120)
ist('nicht, solange gerechnet wird', (E._nachrechnen(), len(los)), (False, 2))
stand.update(zustand='fertig', seit=T + 200)
voll['platzhalter'][0]['gelaufen'] = True
gilt[0] = False
ist('ist er gefräst, ist es vorbei', was(), None)
liegt[0] = None
voll['platzhalter'][0]['gelaufen'] = False
ist('ohne Opferplatte auf dem Bett', was(), None)

# ---- pin holes already in the board are not offered again
import werkstatt_ablage as ABLAGE
import werkstatt_reihe as R
ABLAGE.werkstatt('ausgelassen.json').unlink(missing_ok=True)
dran, drin, aus = [dict(datei='02b_stifte.nc')], ['N1 bis N4'], []
R.lage = lambda m, lauf, *a: dict(dran=dran[0], reihe=[], rest=[])
R.lass_aus = lambda m, l: aus.append((m['id'], l))
F._vergiss = lambda *a: None
OP.schon_drin = lambda m, d: drin[0] if d == '02b_stifte.nc' else ''
ist('sind alle Löcher schon da, fällt der Job weg', (E._ueberspringen(), aus), (True, [('_bereit/Kachel', ['02b_stifte.nc'])]))
ist('sagt er „Doch fräsen“, bleibt es dabei', (E._ueberspringen(), len(aus)), (False, 1))
M['erstellt'], drin[0] = time.strftime('%d.%m.%Y %H:%M', time.localtime(T - 60)), ''
ist('fehlt eines, wird er angeboten', (E._ueberspringen(), len(aus)), (False, 1))
drin[0], dran[0] = 'N1 bis N4', dict(datei='01_hinten.nc')
ist('andere Jobs bleiben', (E._ueberspringen(), len(aus)), (False, 1))
print('ALLES GUT')

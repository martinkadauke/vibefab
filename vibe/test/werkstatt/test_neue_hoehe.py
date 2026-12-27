"""After resurfacing, the app knows the height of the sacrificial plate until it is replaced. Own data, no mill. Usage: pytest.sh test_neue_hoehe.py"""
import json
import os
import pathlib
import sys
import tempfile
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
W = pathlib.Path(os.environ['VIBE_WORK'])
T = pathlib.Path(tempfile.mkdtemp())
sys.path[:0] = [str(W), str(W.parent / 'vm')]
sys.argv = sys.argv[:1]
from vibemill import opferplatte
from vibemill.app import hoehenkarte as H
from vibemill.app import mappen


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


H.KARTE, H.BEARBEITET = T / 'hoehenkarte.json', T / 'platte_bearbeitet.json'
op, gelegt = dict(id='OP1', name='Platte', seit='2026-12-20', dicke_mm=17.9, masse_mm=[300, 200], ecke_mm=[0, 0]), [time.time() - 9000]
opferplatte.aktuell = lambda: op
opferplatte.stand = lambda: dict(t=gelegt[0])
opferplatte.gleich = lambda k, o: (k.get('id'), k.get('seit')) == (o['id'], o['seit'])
wellig = [[10.0 + 40 * i, 10.0 + 40 * j, round(.05 * i - .08 * j + .1, 4)] for i in range(7) for j in range(5)]
alt = dict(zeit='2026-12-23 12:00', t=time.time() - 7200, id='OP1', seit='2026-12-20', platte='Platte', mitte_abs=-78.0, punkte=wellig)
H.KARTE.write_text(json.dumps(alt))
ist('gemessen gilt', H.warum_ungueltig(H.lesen(), op), '')
H.bearbeitet(op, '02_loecher.nc')
H.bearbeitet(op, '03_markieren.nc')
ist('Stiftlöcher und Linien lassen sie gelten', H.warum_ungueltig(H.lesen(), op), '')
H.bearbeitet(op, '01_begradigen.nc')
ist('Planen nicht', H.warum_ungueltig(H.lesen(), op), 'Platte nach der Messung gefräst (01_begradigen.nc)')

# ---- the vibeFab side: from measurement and plane the new height, one corner stayed
import werkstatt_fraesjob as J
import werkstatt_opferstueck as OP
ebene, ecke = -.25, wellig[4]
x = dict(id='op1', nr='OP1', karten=[dict(zeit=alt['zeit'], punkte=wellig)])
OP.merke_karte = lambda: None
post = []


def frag(art, weg, daten=None, zeit=20, roh=None):
    post.append(weg)
    return H.uebernehmen(daten['punkte'], daten['vorher'], daten['datei'])


J._frag = frag
op['seit'] = '2026-12-23'          # (vibeFab nennt nach dem Planen einen neuen Tag)
g = dict(karte=alt['zeit'], abtrag=dict(ebene=ebene, bleiben=[[round(ecke[0], 2), round(ecke[1], 2)]]))
ist('die neue Höhe wird übernommen', OP._neue_hoehe(x, g, '01_begradigen.nc'))
k = H.gueltig(op)
ist('und gilt', bool(k) and k['gerechnet'], '01_begradigen.nc')
f = H.hoehe_fn(k)
ist('gefräst ist eben', max(abs(q[2] + k['mitte_abs'] - (-78.0 + min(ebene, w[2]))) for q, w in zip(k['punkte'], wellig) if w is not ecke) < 1e-3)
ist('was stehen blieb, steht noch', round(k['punkte'][4][2] + k['mitte_abs'] + 78, 3), round(ecke[2], 3))
H.bearbeitet(op, '02_loecher.nc')
ist('auch nach den nächsten Stiftlöchern', bool(H.gueltig(op)))
ist('ohne bekannte Ebene bleibt es beim Abtasten', OP._neue_hoehe(x, dict(g, abtrag=dict(mittel=.2)), '01_begradigen.nc'), False)
ist('mit einer anderen Messung auch', OP._neue_hoehe(x, dict(g, karte='2026-12-01 10:00'), '01_begradigen.nc'), False)
gelegt[0] = time.time() + 5
ist('gewechselt: neu abtasten', H.warum_ungueltig(H.lesen(), op), 'Platte nach der Messung neu aufgelegt')
ist('und gerechnet wird dann auch nichts', OP._neue_hoehe(x, g, '01_begradigen.nc'), False)

# ---- thinner and otherwise the same means resurfaced, not laid anew
a = dict(dicke_mm=17.9, ecke_mm=[0, 0], masse_mm=[300, 200], umriss_mm=None, seit='2026-12-20')
ist('nur geplant', opferplatte.nur_geplant(a, dict(a, dicke_mm=17.6, seit='2026-12-23')))
ist('woanders: neu aufgelegt', opferplatte.nur_geplant(a, dict(a, dicke_mm=17.6, seit='2026-12-23', ecke_mm=[1, 0])), False)
ist('dicker: ein anderes Stück', opferplatte.nur_geplant(a, dict(a, dicke_mm=18.4, seit='2026-12-23')), False)

# ---- a point in a hole is not a height
m = [list(q) for q in wellig]
m[17][2] -= 1.23
ist('der Punkt im Loch fällt weg', len(H.ohne_loecher(m)), len(m) - 1)
ist('eine schiefe Platte verliert nichts', len(H.ohne_loecher([[a, b, .004 * a - .003 * b] for a, b, _ in wellig])), len(wellig))
m[17][2] += 3
ist('was höher steht, bleibt', len(H.ohne_loecher(m)), len(m))
print('ALLES GUT')

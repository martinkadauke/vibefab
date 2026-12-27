"""A checked milling plan stays checked when vibeFab gets a new version of its programs (after each update it used to fall back to "Viewed", and the "To the mill" button was gone)"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_ablage as ABLAGE
import werkstatt_cam as C
import werkstatt_selbst as S

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:400] for m in mehr]))


with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    ABLAGE.projekt = lambda pid, *teile: t.joinpath(pid, *teile)
    code = ['A']
    C._code = lambda: code[0]
    C._mdf = lambda plan, karte=None: None
    pid, key = 'x' * 20, 'platte'
    p = dict(name='Platte', material='Eiche', seite='oben', unterlage='bett', lage=[0, 0], form='f1', brett=dict(L=100, B=50, T_max=20, T_min=20), operationen=[dict(id='a', art='schruppen', an=True, werkzeug='x')])
    h = C._key(p, 'f1')
    o = C._ort(pid, key, h, 'voll')
    o.mkdir(parents=True)
    (o / 'ergebnis.json').write_text(json.dumps(dict(plan=p, h=h, geprueft=True, ok=True, minuten=12)), encoding='utf-8')
    (o / 'plan0').write_text(C._key(p, 'f1', code=False), encoding='utf-8')
    (o / '01.nc').write_text('G0', encoding='utf-8')
    d = dict(teil=key, n=1, versionen=[dict(n=1, t=1, was='Vorschlag', plan=p)])
    d[C._je('letztes', key)] = h
    d[C._je('abgegeben', key)] = dict(h=h, mappe='_bereit/Platte')
    C._schreib(pid, key, d)
    ist('gleiche Programme: das Ergebnis', C._ergebnis(pid, key, h, p, 'f1')[1]['geprueft'] and not C._ergebnis(pid, key, h, p, 'f1')[1].get('alt_code'))
    code[0] = 'B'
    h2 = C._key(p, 'f1')
    ist('neue Programme: eine andere Marke, dasselbe ohne sie', h2 != h and C._ergebnis(pid, key, h2) is None)
    e = C._ergebnis(pid, key, h2, p, 'f1')
    ist('das geprüfte Ergebnis bleibt, mit Vermerk', e and e[0] == 'voll' and e[1]['geprueft'] and e[1]['alt_code'] and e[1]['h'] == h2, e)
    ist('seine Dateien liegen, wo das Abgeben sie sucht', (C._ort(pid, key, h2, 'voll') / '01.nc').is_file() and not o.exists())
    n = C._lies(pid, key)
    ist('es gilt weiter als abgegeben', n[C._je('abgegeben', key)] == dict(h=h2, mappe='_bereit/Platte') and n[C._je('letztes', key)] == h2, n)
    ist('noch einmal gefragt: dasselbe', C._ergebnis(pid, key, h2, p, 'f1')[1]['alt_code'])
    q = dict(p, operationen=[dict(p['operationen'][0], werkzeug='y')])
    ist('ein geänderter Plan erbt nichts', C._ergebnis(pid, key, C._key(q, 'f1'), q, 'f1') is None and C._ergebnis(pid, key, C._key(p, 'f2'), p, 'f2') is None)
    # ---- it is recomputed in the background
    S._marke.__globals__['ABLAGE'] = ABLAGE
    jetzt = time.time()
    ist('die Automatik rechnet nach einer neuen Fassung noch einmal', S._offen(dict(fraesen=dict(rev=5, code='A', t=jetzt)), 'fraesen', 5, jetzt) and S._offen(dict(fraesen=dict(rev=5, t=jetzt)), 'fraesen', 5, jetzt))
    ist('und dann nicht mehr', not S._offen(dict(fraesen=dict(rev=5, code='B', t=jetzt)), 'fraesen', 5, jetzt))
    ist('Druck und Bild hängen nicht an den Fräsprogrammen', all(not S._offen({a: dict(rev=5, t=jetzt, code=S._marke(a))}, a, 5, jetzt) and S._marke(a) != S._marke('fraesen') for a in ('druck', 'bild')))
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

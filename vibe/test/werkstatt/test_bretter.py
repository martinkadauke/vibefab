"""Which job belongs to which board? Pins milled between the two sides of a figure went into the board underneath, then the picture computed side B into that 15 mm thin board, and the blade was gone.
CAD=1 pytest.sh test_bretter.py"""
import os
import sys
import tempfile
import types

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.path.insert(0, os.path.join(os.path.dirname(os.environ['VIBE_WORK']), 'vm'))
sys.argv = sys.argv[:1]
os.environ['VIBEMILL_APP_DATEN'] = tempfile.mkdtemp()
sys.modules.setdefault('markdown', types.SimpleNamespace(markdown=lambda t, *a, **k: t))
import brett_loecher as BL
import cam_job as J


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


e = lambda n, s, *b: dict(datei=n, seite=s, brett=list(b), stock=list(b))
BLOCK, WENDE, KATZE = (300, 146, 39.7), (297, 143, 39.7), (256, 197, 15.1)
dateien = lambda l: [[x['datei'] for x in t['dateien']] for t in l]
schwert = [dict(dateien=[e('01', 'A', *BLOCK), e('02', 'A', *BLOCK)]), dict(dateien=[e('03', 'A', *KATZE), e('03b', 'A', *KATZE), e('04', 'B', *WENDE), e('05', 'B', *WENDE)])]
ist('Seite B geht am Block weiter, nicht am Brett darunter', dateien(J._zu_seinem_brett(schwert)), [['01', '02', '04', '05'], ['03', '03b']])
ist('zwei gleiche Bretter bleiben zwei', dateien(J._zu_seinem_brett([dict(dateien=[e('a', 'A', *BLOCK)]), dict(dateien=[e('b', 'A', *BLOCK), e('b2', 'B', *WENDE)])])), [['a'], ['b', 'b2']])
ist('auf der einen Seite kleiner geschnitten: dasselbe Stück', dateien(J._zu_seinem_brett([dict(dateien=[e('a', 'A', 300, 146, 20), e('b', 'B', 240, 146, 20)])])), [['a', 'b']])
ist('4. Achse und Opferplatte nimmt niemand', dateien(J._zu_seinem_brett([dict(dreh=True, dateien=[e('d', 'A', *BLOCK)]), dict(platte=True, dateien=[e('p', 'A', *BLOCK)]), dict(dateien=[e('x', 'A', *KATZE), e('y', 'B', *WENDE)])])), [['d'], ['p'], ['x', 'y']])
BL.blatt = lambda m, d: next(j['b'] for j in m['jobs'] if j['datei'] == d)
m = dict(jobs=[dict(datei=n, b=dict(stock=list(s))) for n, s in (('01', BLOCK), ('03', KATZE), ('04', WENDE), ('05', WENDE))])
ist('nur diese Bilder werden neu gemalt', [BL.dazwischen(m, n) for n in ('01', '03', '04', '05')], [False, False, True, True])
ist('ein Auftrag für ein Brett: keins', any(BL.dazwischen(dict(jobs=[dict(datei=n, b=dict(stock=[300, 146, 20])) for n in 'abc']), n) for n in 'abc'), False)
m['jobs'][1]['b'] = dict(stock=[270, 200, 15], werkstueck='opferplatte')
ist('sagt der Auftrag, dass es die Opferplatte ist, stimmte das Bild schon', any(BL.dazwischen(m, n) for n in ('01', '03', '04', '05')), False)
print('ALLES GUT')

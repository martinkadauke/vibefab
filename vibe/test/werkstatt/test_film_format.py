"""Time-lapse from the iPad: if it was rotated in the middle of a job, the format with the most frames counts. Invoked like probelauf.py: code in $VIBE_WORK, a COPY of the data in $BOARD_WORK_DATA."""
import os
import struct
import sys
import tempfile
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_film as W


def ist(name, a, b):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name)


o = Path(tempfile.mkdtemp())
jpg = lambda w, h: b'\xff\xd8' + b'\xff\xe0' + struct.pack('>H', 16) + b'x' * 14 + b'\xff\xc0' + struct.pack('>HBHH', 17, 8, h, w) + b'y' * 10
(o / 'a.jpg').write_bytes(jpg(1920, 1080))
(o / 'b.jpg').write_bytes(b'kein Bild')
ist('Maße aus den ersten Bytes', (W._masse(o / 'a.jpg'), W._masse(o / 'b.jpg'), W._masse(o / 'fehlt.jpg')), ((1920, 1080), None, None))
HOCH, QUER, gesehen = (1080, 1920), (1920, 1080), []


def reihe(*teile):
    d = {}
    for art, n in teile:
        for _ in range(n):
            d['%05d.jpg' % len(d)] = art
    gesehen.clear()
    return sorted(d), lambda p: gesehen.append(p.name) or d[p.name]


alle, seh = reihe((HOCH, 33), (QUER, 5), (HOCH, 1), (QUER, 147))          # (board 1, as it was)
gut, passt = W._ein_format(o, alle, seh)
ist('Brett 1: nur das Querformat', (len(gut) in (152, 153), sum(passt(n) for n in gut)), (True, 152))
alle, seh = reihe((HOCH, 200), (QUER, 40))
ist('andersherum das Hochformat', len(W._ein_format(o, alle, seh)[0]), 200)
alle, seh = reihe((QUER, 5000))
gut, _ = W._ein_format(o, alle, seh)
ist('nie gedreht: alle, und kaum eins angesehen', (len(gut), len(gesehen) < 300), (5000, True))
alle, seh = reihe((HOCH, 30000), (QUER, 20000))
gut, _ = W._ein_format(o, alle, seh)
ist('fünfzigtausend', (len(gut), len(gesehen) < 3000), (30000, True))
alle, seh = reihe((HOCH, 3), (QUER, 4))
ist('zu wenige: dann lieber alle', len(W._ein_format(o, alle, seh)[0]), 7)
alle, seh = reihe((None, 2), (QUER, 60))
ist('ein kaputtes zählt nicht', len(W._ein_format(o, alle, seh)[0]) in (60, 62), True)

# a piece made once more: each board has its own film, though both lie in one folder
for n in ('20261222-163701-000', '20261222-172455-120', '20261222-200301-000', '20261222-200306-000', '20261222-200311-000'):
    (o / ('%s__02_nordwand.jpg' % n)).write_bytes(jpg(1920, 1080))
W._bilderordner = lambda mid: o
M = dict(id='B', titel='Brett 2', werkstueck='Brett 2', projekt='Haus', jobs=[dict(datei='01_schrauben.nc'), dict(datei='02_nordwand.nc')])
W.F.R.seit = lambda mid: ''
ist('einmal gemacht: ein Job', [(x['name'], x['bilder']) for x in W.serien(M)], [('02 Nordwand', 5)])
W._serien.clear()
W.F.R.seit = lambda mid: '2026-12-22 19:40' if mid == 'B' else ''
ist('nochmal gemacht: zwei, jeder mit seinen Bildern', [(x['job'], x['name'], x['bilder'], x['da']) for x in W.serien(M)], [('02_nordwand~davor', '02 Nordwand, erstes Mal', 2, True), ('02_nordwand', '02 Nordwand', 3, True)])
print('alles gut')
os._exit(0)

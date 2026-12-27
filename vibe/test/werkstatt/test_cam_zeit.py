"""The 3D timeline of the milling jobs (cam_zeit.py): is the picture right, and is it right at every point in time? Invented paths whose result can be calculated. Needs numpy, scipy and vibemill's code:
Run with $BOARD_CAD_PYTHON, code in $VIBE_WORK."""
import gzip
import json
import math
import os
import struct
import sys
import tempfile
from pathlib import Path

if not os.environ.get('SCHON'):
    os.environ.update(SCHON='1', VIBEMILL_CODE=os.environ.get('VIBEMILL_CODE') or '/vibemill', VIBEMILL_APP_DATEN=tempfile.mkdtemp())
    py = os.environ.get('BOARD_CAD_PYTHON') or '/opt/boardcad/bin/python'
    os.execv(py, [py, '-B', *sys.argv])
sys.path.insert(0, os.environ['VIBE_WORK'])
import numpy as np
import cam_zeit as Z
from vibemill.app import bilder

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *mehr)


def lies(b):
    """Unpacks cam_zeit.packe again, the way the page does"""
    b = gzip.decompress(b)
    n = struct.unpack('<I', b[4:8])[0]
    k, o, t = json.loads(b[8:8 + n]), 8 + n, []
    for x in k['teile']:
        t.append(np.frombuffer(b, np.uint8, x, o))
        o += x
    return k, t


fluss = lambda p: (np.cumsum(p[:len(p) // 2].astype(np.int64) | p[len(p) // 2:].astype(np.int64) << 8) & 65535).astype(np.uint16).view(np.int16)
zahl32 = lambda p: sum(p[i * (len(p) // 4):(i + 1) * (len(p) // 4)].astype(np.int64) << 8 * i for i in range(4)).astype(np.uint32).view(np.int32)


def weg(punkte, tempo=10.0, wz=1):
    """[(x, y, z, a, art)] with art = what happens on the way there -> as bahn.lesen"""
    p = np.array([q[:3] for q in punkte], float)
    l = np.linalg.norm(np.diff(p, axis=0), axis=1)
    return dict(_x=p[:, 0], _y=p[:, 1], _z=p[:, 2], _t=np.concatenate([[0], np.cumsum(l / tempo)]), _a=np.array([q[3] for q in punkte[1:]], float), _art=np.array([q[4] for q in punkte[1:]]), _wz=np.full(len(l), wz), ereignisse=[])


# ---------------------------------------------------------------- the shape of the cutters
kegel = dict(d=3.175, typ='kugel_konisch', winkel=10.24, spitze=0.0)
d = np.array([0, .1, .25, .5, 1.0, 1.5, 2.0])
h = Z.unterkante(kegel, d)
ist('Kegel: unten die Kugel', abs(h[1] - (.25 - math.sqrt(.25 ** 2 - .1 ** 2))) < 1e-9)
ist('Kegel: Steigung nach seinem Winkel', abs((h[4] - h[3]) / .5 - 1 / math.tan(math.radians(5.12))) < 1e-6, round(float((h[4] - h[3]) / .5), 2))
ist('Kegel: außerhalb des Schafts nichts', np.isinf(h[6]))
ist('ohne Winkel wie vibemill', np.array_equal(Z.unterkante(dict(d=2, typ='kugel'), d), bilder._form(dict(d=2, typ='kugel'), d)))

# ---------------------------------------------------------------- schnell, aber dasselbe wie vibemills eigene Simulation
r = np.random.default_rng(5)
for typ, w in (('flach', dict(d=3.0, typ='flach')), ('kugel', dict(d=2.0, typ='kugel')), ('v', dict(d=3.175, typ='v', winkel=60, spitze=.2))):
    q = [(5, 5, 5, 0, 0)]
    for _ in range(40):          # (flat: first down, then horizontal. On a ramp vibemill computes a flat cutter slightly too high: it takes only the location of the center)
        x, y, z = *r.uniform(2, 28, 2), -r.uniform(.2, 3)
        q += [(*q[-1][:2], z, 0, 1), (x, y, z, 0, 1)] if typ == 'flach' else [(x, y, z, 0, 1)]
    e = weg(q)
    a, _ = bilder.simulieren([e], {1: w}, 30, 30, .2)
    b, _ = Z.schnell([e], {1: w}, 30, 30, .2)
    u = abs(a - b)
    ist('Simulation %s wie vibemill' % typ, np.percentile(u, 95) < .06 and (u > .3).mean() < .03, 'Mitte %.4f, 95 %% unter %.3f mm, %.1f %% Randzellen' % (u.mean(), np.percentile(u, 95), 100 * (u > .3).mean()))

# ---------------------------------------------------------------- a slot in the board: when is it milled where?
res, L, B = .2, 40, 20
h = np.zeros((int(B / res), int(L / res)), np.float32)
e = weg([(5, 10, 3, 0, 0), (5, 10, -2, 0, 1), (35, 10, -2, 0, 1)], tempo=1.0)          # 5 s hinunter, 30 s nach rechts
w = {1: dict(d=4.0, typ='flach')}
p = Z.punkte(e, e['_art'] == 1, res, w)
nx = h.shape[1]
ev = Z.schneide(h, res, 0, 0, p, np.minimum(Z.N - 1, (p[3] / 35 * Z.N).astype(np.int64)), {1: Z.Form(w[1], res, nx + 4 * (int(math.ceil(2 / res)) + 2))}, w, .01)
ist('Schlitz: Tiefe', abs(h[50, 100] + 2) < 1e-6 and h[50, 20 - 12] == 0)
ist('Schlitz: Breite', abs((h[:, 100] < -1).sum() * res - 4) <= res, round((h[:, 100] < -1).sum() * res, 2))
wann = np.full(h.size, -1)
for st, c, _ in ev:
    wann[c] = st
soll = [(x, (5 + (x - 2 - 5)) / 35 * Z.N) for x in (12, 20, 30)]          # (the cutting edge is one radius ahead)
ist('Schlitz: zur richtigen Zeit', all(abs(wann[50 * nx + int(x / res)] - s) < 14 for x, s in soll), [(x, int(wann[50 * nx + int(x / res)]), round(s)) for x, s in soll])

# ---------------------------------------------------------------- a groove that runs past all four edges (e.g. a base at the end of a board)
for d in (3.175, 6.0):
    w = {1: dict(d=d, typ='flach')}
    e = weg([(-9, -9, 5, 0, 0)] + [(x, y, -1, 0, 1) for x, y in ((-9, 1), (L + 9, 1), (L + 1, -9), (L + 1, B + 9), (-9, B + 1), (-1, B + 9), (-1, -9), (L / 2, B / 2))], tempo=1.0)
    p, h = Z.punkte(e, e['_art'] == 1, res, w), np.zeros((int(B / res), int(L / res)), np.float32)
    Z.schneide(h, res, 0, 0, p, np.zeros(len(p[0]), np.int64), {1: Z.Form(w[1], res, nx + 4 * (int(math.ceil(d / 2 / res)) + 2))}, w, .01)
    a, _ = Z.schnell([e], w, L, B, res)
    ist('Ueber den Rand hinaus, Fräser %g: vorn weg, Mitte bleibt' % d, h[int(1 / res), 100] == -1 and h[int(10 / res), 150] == 0 and abs(h - a).max() < 1.01, [float(h[int(1 / res), 100]), float(h[int(10 / res), 150])])

# ---------------------------------------------------------------- a block on the 4th axis
b = Z.Block(dict(halb_y=10, halb_z=10, backen=40, x_bis=0))
oben = [(-30, -12, 15, 0, 0)]
for i, y in enumerate(np.arange(-12, 12.1, 2)):          # from above down to Z 6, x from -30 to 0, then once more at 90 degrees
    oben += [(-30 if i % 2 == 0 else 1, y, 6, 0, 1), (1 if i % 2 == 0 else -30, y, 6, 0, 1)]
e = weg(oben + [(-30, -12, 20, 90, 0)] + [(q[0], q[1], 7 if q[4] else 20, 90, q[4]) for q in oben[1:]])
t, dauer = Z.takt(e)
w, vor, nach, (x0, y0, z0) = b.job(e, t, dauer, {1: dict(d=3.0, typ='flach')}, True, True, lambda q: None)
x, y, z = (o + (np.arange(n) + .5) * b.v for o, n in ((x0, w.shape[2]), (y0, w.shape[1]), (z0, w.shape[0])))
sicher = lambda a, i: int(np.argmin(abs(a - i)))
ist('Klotz: oben weg', w[sicher(z, 6.3), sicher(y, 0), sicher(x, -15)] in range(1, Z.N + 1))
ist('Klotz: darunter steht er', w[sicher(z, 5.7), sicher(y, 0), sicher(x, -15)] > Z.N)
# at 90 degrees: z' = y; so y > 7 is gone
ist('Klotz: gedreht die andere Seite', w[sicher(z, 0), sicher(y, 7.3), sicher(x, -15)] in range(1, Z.N + 1) and w[sicher(z, 0), sicher(y, 6.7), sicher(x, -15)] > Z.N and w[sicher(z, 0), sicher(y, -7.3), sicher(x, -15)] > Z.N)
ist('Klotz: am Futter bleibt er ganz', w[sicher(z, 9), sicher(y, 9), sicher(x, -36)] > Z.N)
g = nach[:, sicher(y, 0), sicher(x, -15)] / 255
i = sicher(z, 6)
flaeche = z[i - 2] + b.v / 2 + b.v * float(sum(np.clip(g[i - 1:i + 3], 0, 1)))          # (how full the cubes are is better told by the area than by a cube)
ist('Klotz: Fläche auf den Hundertstel', abs(flaeche - 6) < .03, round(flaeche, 3))
spaet, frueh = w[sicher(z, 8), sicher(y, 8.5), sicher(x, -15)], w[sicher(z, 8), sicher(y, -8.5), sicher(x, -15)]
ist('Klotz: der Reihe nach', 0 < frueh < spaet <= Z.N, int(frueh), int(spaet))
ist('Klotz: berührt heißt später Zeitpunkt', w[sicher(z, 5.95), sicher(y, 0), sicher(x, -15)] > Z.N + 1)
ist('Klotz: hängt noch am Futter', b.haengt)

# ---------------------------------------------------------------- pack and back
hoch, da, bild, zahl = Z.bloecke(w, vor, nach)
s = bild.reshape(-1, 2, 8, Z.BREIT, 4, 8).transpose(0, 3, 1, 4, 2, 5).reshape(-1, 8, 8, 8)[:zahl]
voll = np.zeros((*da.shape, 8, 8, 8), np.uint32)
voll[:] = np.where(hoch == 0, 0, np.where(hoch > Z.N, hoch | 255 << 12, hoch | 15 << 12)).astype(np.uint32)[..., None, None, None] if hoch.dtype == np.uint32 else np.where(hoch.astype(np.uint32) == 0, 0, np.where(hoch > Z.N, hoch.astype(np.uint32) | 255 << 12, hoch.astype(np.uint32) | 15 << 12))[..., None, None, None]
voll[da] = s
voll = voll.transpose(0, 3, 1, 4, 2, 5).reshape([8 * q for q in da.shape])[:w.shape[0], :w.shape[1], :w.shape[2]]
ist('Blöcke: jeder Würfel kommt zurück', np.array_equal(voll & 4095, w) and np.array_equal(voll >> 12 & 15, vor >> 4) and np.array_equal(voll >> 16, nach >> 4), '%d von %d Blöcken aufgeschrieben' % (zahl, da.size))
f = Path(tempfile.mkdtemp()) / 'x.vz1'
zahlen, gross = r.integers(-32000, 32000, 5000), r.integers(0, 2 ** 31 - 1, 700)
Z.packe(f, dict(a='ü'), [Z.fluss(zahlen), b'\1\2\3'])
k, t = lies(f.read_bytes())
ist('Datei: Kopf und Zahlen', k['a'] == 'ü' and np.array_equal(fluss(t[0]), zahlen) and bytes(t[1]) == b'\1\2\3')

# ---------------------------------------------------------------- die Uhr
e = weg([(0, 0, 5, 0, 0), (10, 0, 5, 0, 0), (10, 0, 5, 0, 0), (20, 0, 5, 0, 0)], tempo=1.0)
e['_t'] = np.array([0, 10, 10 + Z.bahn.WECHSEL_S, 20 + Z.bahn.WECHSEL_S], float)
e['ereignisse'] = [dict(art='wechsel', punkt=1)]
t, dauer = Z.takt(e)
ist('Uhr: ohne die Zeit zum Wechseln', dauer == 20 and list(t) == [0, 10, 10, 20], dauer)
ist('Uhr: wo sie steht', Z.pausen(e) == [10.0])

# ---------------------------------------------------------------- small work on a large board: only its area, but fine (e.g. a dedication in 0.2 mm cubes)
def nc(x0, y0, x1, y1, tief):
    z = ['T1 M6', 'G21', 'G90', 'G54', 'M3 S10000', 'G0 Z5', 'G0 X%g Y%g' % (x0, y0), 'G1 Z%g F300' % -tief]
    y = y0
    while y <= y1 + 1e-6:
        z += ['G1 X%g Y%g F900' % (x1, y), 'G1 X%g Y%g' % (x0, y)]
        y += .5
    return '\n'.join(z + ['G0 Z5', 'M5', 'M30']) + '\n'


with tempfile.TemporaryDirectory() as o:
    o = Path(o)
    (o / 'makera').mkdir()
    wz = [dict(t=1, name='Spiral-O', d=3.175, l=22, typ='flach')]
    # 12 deep below, 10 deep above at the same spot: together a hole in the 20 mm board. Then a small job next to it
    for n, g in (('01_B_a.nc', nc(42, 32, 58, 38, 12)), ('02_A_b.nc', nc(46, 113, 54, 117, 10)), ('03_A_c.nc', nc(59, 108, 67, 112, 1))):
        (o / 'makera' / n).write_text(g, encoding='ascii')
    dat = [dict(datei=n, seite=n[3], stock=[200.0, 150.0, 20.0], ecke=[0.0, 0.0]) for n in ('01_B_a.nc', '02_A_b.nc', '03_A_c.nc')]
    m = dict(id='x', material='Eiche', dateien=[dict(datei=d['datei'], werkzeuge=wz) for d in dat])

    def bild(name):
        f = o / name
        r = Z.flach('x', m, o, dict(dateien=dat), 2, {1: wz[0]}, f)
        if r.get('fehler'):
            ist('Ausschnitt: rechnet', False, r)
            return None, None
        k, tt = lies(f.read_bytes())
        return k, fluss(tt[0]).astype(int).reshape(k['ny'], k['nx'])
    k1, h1 = bild('klein')
    Z.fenster, echt = (lambda *a: None), Z.fenster
    k0, h0 = bild('ganz')
    Z.fenster = echt
    ist('Ausschnitt: nur der Platz, und feiner', k0['ausschnitt'] is None and k1['ausschnitt'][2:] == [200.0, 150.0] and k1['L'] < 60 and k1['res'] < .4 * k0['res'], k1['ausschnitt'], k1['L'], k1['B'], k0['res'], k1['res'])
    wx, wy = k1['ausschnitt'][:2]
    pr = [(x, y) for x in (47, 48, 50, 52, 53, 54, 57, 60, 63, 66, 70) for y in (110, 113, 115, 117, 119, 100)]
    pr = [(x, y) for x, y in pr if 1 < x - wx < k1['L'] - 1 and 1 < y - wy < k1['B'] - 1]
    w0, w1 = ([int(h[int((y - b) / k['res']), int((x - a) / k['res'])]) for x, y in pr] for h, k, a, b in ((h0, k0, 0, 0), (h1, k1, wx, wy)))
    ist('Ausschnitt: dasselbe Holz an derselben Stelle, auch das Loch von unten', len(pr) > 12 and -32768 in w0 and all(abs(p - q) <= 2 for p, q in zip(w0, w1)), len(pr), w0, w1)
    weg_ = (np.array([80.0, 100.0]), np.array([60.0, 70.0]), np.array([-1.0, -1.0]), np.array([1]))
    ist('Foto: was die Jobs davor ringsum gemacht haben, gehört dazu, was weit weg liegt nicht', Z.fenster(*weg_, 300.0, 200.0, [[60, 40, 120, 90], [5, 5, 20, 20]]) == [46.0, 26.0, 88.0, 78.0] and Z.fenster(*weg_, 300.0, 200.0, [[2, 2, 298, 198]]) == [66.0, 46.0, 48.0, 38.0], Z.fenster(*weg_, 300.0, 200.0, [[60, 40, 120, 90], [5, 5, 20, 20]]), Z.fenster(*weg_, 300.0, 200.0, [[2, 2, 298, 198]]))
    ist('großer Job: das ganze Brett', Z.fenster(np.array([5.0, 195.0]), np.array([5.0, 145.0]), np.array([-1.0, -1.0]), np.array([1]), 200.0, 150.0) is None)
# ---------------------------------------------------------------- a job in between drills the spoilboard (e.g. 01–03 below, 04 pin holes into the board, 05–09 above)
import brett_loecher as BL
import cam_job as J
eintrag = lambda n, s, l, b: dict(datei=n, seite=s, stock=[l, b, 20.0], brett=[l, b, 20.0], ecke=[0.0, 0.0], lage=None)
alt_t, alt_m, alt_b = J.bilder.teile, J.mappen.mappe, BL.blatt
J.mappen.mappe = lambda mid: dict(dateien=[dict(datei=n) for n in ('01_B.nc', '02_A.nc', '03_A.nc', '04_A.nc')])
blaetter = {'02_A.nc': dict(aufspannung='A_platte')}
BL.blatt = lambda m, n: blaetter.get(n, dict(aufspannung='A · wenden'))
J.bilder.teile = lambda mid: [dict(dateien=[eintrag('01_B.nc', 'B', 300.0, 146.0), eintrag('02_A.nc', 'A', 305.0, 214.5)]), dict(dateien=[eintrag('03_A.nc', 'A', 300.0, 146.0), eintrag('04_A.nc', 'A', 300.0, 146.0)])]
w = [[e['datei'] for e in t['dateien']] for t in J.werkstuecke('x')]
ist('Werkstücke: nach der Platte geht es am selben Brett weiter', sorted(w) == [['01_B.nc', '03_A.nc', '04_A.nc'], ['02_A.nc']], w)
blaetter.clear()
ist('Werkstücke: ohne so einen Job wie vibemill sie teilt', [[e['datei'] for e in t['dateien']] for t in J.werkstuecke('x')] == [['01_B.nc', '02_A.nc'], ['03_A.nc', '04_A.nc']])
ist('Opferplatte: woran man es erkennt', [BL.an_platte(b) for b in (dict(aufspannung='A_platte'), dict(werkstueck='opferplatte'), dict(aufspannung='A · Deckplatten'), dict(aufspannung='B'), {})] == [True, True, False, False, False])
BL.blatt = lambda m, n: dict(aufspannung='A_platte')
ist('Opferplatte: ist sie selbst das Werkstück, ist nichts fremd', BL.fremd(dict(jobs=[dict(datei='01.nc'), dict(datei='02.nc')])) == set())
J.bilder.teile, J.mappen.mappe, BL.blatt = alt_t, alt_m, alt_b
print('%d Fehler' % schlecht)
sys.exit(1 if schlecht else 0)

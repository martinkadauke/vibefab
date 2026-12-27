"""Many figures on the 4th axis. The round pawn was checked, but a knight with its mane was not, and it took 5 times what the cutter may take. Since then the computer replays every pass and fixes it itself; this must suffice for every shape here: all chess pieces and as many random figures as requested. Usage as for test_cam_platte; ZUFALL=n (4), VOLL=1 computes exactly, STL=file,file checks other shapes"""
import os
import sys
from pathlib import Path

quelle = (Path(__file__).parent / 'test_cam_rund.py').read_text(encoding='utf-8')
exec(compile(quelle.split('\ngriff = ')[0], 'test_cam_rund', 'exec'))
VOLL = bool(os.environ.get('VOLL'))
G = float(os.environ.get('GROSS') or .55)          # (this fraction of full size: smaller is faster, and it gets tight there sooner)


def dreh(punkte):          # (outline from bottom to top: height, radius)
    return cq.Workplane('XZ').polyline([(0, punkte[0][0]), *((r, h) for h, r in punkte), (0, punkte[-1][0])]).close().revolve(360, (0, 0, 0), (0, 1, 0))


fuss_ = lambda: dreh([(0, 23), (6, 23), (9, 20), (13, 19), (16, 14), (22, 10)])
kasten = lambda x, y, z, a, b, c: cq.Workplane('XY', origin=(x, y, z)).box(a, b, c)
kugel_ = lambda x, y, z, r: cq.Workplane('XY', origin=(x, y, z)).sphere(r)


def springer():
    kopf = cq.Workplane('XZ', origin=(0, 8, 0)).polyline([(-13, 20), (-16, 34), (-11, 46), (-15, 50), (-21, 45), (-22, 52), (-12, 63), (-6, 71), (-3, 64), (6, 60), (13, 50), (15, 36), (12, 20)]).close().extrude(16)
    f = fuss_().union(kopf.edges('|Y').fillet(1.0))
    for k in range(5):          # (the mane: narrow notches, slanted)
        f = f.cut(kasten(13 - .6 * k, 0, 28 + 7 * k, 9, 40, 1.8).rotate((0, 0, 28 + 7 * k), (0, 1, 28 + 7 * k), 25))
    return f.cut(cq.Workplane('XZ', origin=(-10, 20, 54)).circle(1.7).extrude(40)).cut(kasten(-20, 0, 47, 10, 40, 1.5))


def turm():
    f = dreh([(0, 23), (6, 23), (10, 18), (16, 13), (46, 11), (50, 17), (64, 17)]).cut(cq.Workplane('XY', origin=(0, 0, 56)).circle(11).extrude(20))
    for a in (0, 60, 120):
        f = f.cut(kasten(0, 0, 62, 60, 5, 10).rotate((0, 0, 0), (0, 0, 1), a))
    return f


laeufer = lambda: dreh([(0, 23), (6, 23), (10, 17), (16, 10), (44, 7), (46, 12), (49, 12), (50, 8), (55, 12), (62, 11), (68, 6), (70, 3), (72, 2.5)]).cut(kasten(6, 0, 62, 16, 40, 2.2).rotate((0, 0, 62), (0, 1, 62), -50))


def dame():
    f = dreh([(0, 23), (6, 23), (10, 17), (16, 10), (46, 7), (48, 13), (51, 13), (53, 9), (66, 16), (67, 12), (68, 5)])
    for k in range(8):
        f = f.cut(kasten(16 * math.cos(k * math.pi / 4), 16 * math.sin(k * math.pi / 4), 66, 7, 7, 8))
    return f.union(kugel_(0, 0, 69, 3.5))


koenig = lambda: dreh([(0, 23), (6, 23), (10, 17), (16, 10), (44, 8), (46, 14), (49, 14), (51, 9), (60, 14), (62, 6), (63, 4)]).union(kasten(0, 0, 67, 4, 4, 10)).union(kasten(0, 0, 68, 11, 4, 3.5))


def zufall(n):
    z = np.random.default_rng(n)
    f = fuss_().union(cq.Workplane('XY').circle(6 + 6 * z.random()).extrude(60))
    for _ in range(int(z.integers(4, 9))):
        x, y, h = *(z.uniform(-10, 10, 2)), z.uniform(24, 62)
        art = z.integers(0, 4)
        q = kugel_(x, y, h, z.uniform(4, 9)) if art < 2 else kasten(x, y, h, *z.uniform(3, 18, 3)).rotate((x, y, h), (x + z.random(), y + z.random(), h + 1), z.uniform(0, 180)) if art == 2 else \
            cq.Workplane('XZ', origin=(x, 12, h)).circle(z.uniform(2, 6)).extrude(24)
        f = f.cut(q) if z.random() < .35 else f.union(q)
    return f.intersect(cq.Workplane('XY').circle(23).extrude(72))


# ---- 1. Does the cutter reach everywhere? In seconds, without toolpaths, and with the location
glatt = lambda: dreh([(0, 23), (5, 23), (7, 22), (11, 18), (15, 14), (22, 11), (40, 8), (42, 8.3), (44, 9.5), (45.5, 12), (47, 13), (49, 12.5), (50.5, 11), (52, 10.3), (54, 10.5), (56, 11.4), (60, 12), (64, 11.4), (68, 8.9), (71, 4.8), (72, .5)])
for name, form, geht, ort in (('Bauer mit weichen Kehlen', glatt, True, None), ('König', koenig, True, None), ('Läufer mit Schlitz 2,2 mm', laeufer, False, (62, 9)), ('Turm mit Höhlung', turm, False, (60, 8)), ('Springer mit Kerben 1,8 mm', springer, False, (40, 22))):
    cq.exporters.export(form(), 'teil.stl', tolerance=.02, angularTolerance=.1)
    e = R.geht(plan('alu', name, kantel=dict(form='eckig', b=50, l=100)), time.time())
    zu = [f for f in e['funde'] if f['stufe'] == 'stopp']
    ist('%s: %s, in %.0f s' % (name, 'geht' if geht else 'geht nicht, bei Höhe %s' % zu[0]['im_teil'][2] if zu else 'nichts gefunden', e['sekunden']), e['ok'] == geht and bool(zu) != geht and (geht or abs(zu[0]['im_teil'][2] - ort[0]) <= ort[1]) and e['sekunden'] < 30, e['funde'])

# ---- 2. and the whole plan: nothing the checker rejects
formen = [('Springer', springer), ('Turm', turm), ('Läufer', laeufer), ('Dame', dame), ('König', koenig)] + [('Zufall %d' % n, lambda n=n: zufall(n)) for n in range(1, 1 + int(os.environ.get('ZUFALL') or 4))]
if os.environ.get('NUR'):
    formen = [q for q in formen if q[0] in os.environ['NUR'].split(',')]
if os.environ.get('STL'):
    formen = [(Path(p).stem, p) for p in os.environ['STL'].split(',')]
if os.environ.get('NUR') == 'geht':
    formen = []
stoffe = (os.environ.get('STOFF') or 'alu').split(',')
for name, form in formen:
    for stoff in stoffe:
        t0 = time.time()
        aus = Path(tempfile.mkdtemp())
        try:
            if isinstance(form, str):
                shutil.copyfile(form, 'teil.stl')
            else:
                cq.exporters.export(form().val().scale(G) if G != 1 else form(), 'teil.stl', tolerance=.02, angularTolerance=.1)
            r, liste, faults, werte = R.laufen(plan(stoff, name, **({} if G != 1 and not isinstance(form, str) else dict(kantel=dict(form='eckig', b=50, l=100)))), VOLL, aus)
        except Exception as ex:
            ist('%s aus %s' % (name, stoff), False, '%s: %s' % (type(ex).__name__, ex))
            continue
        e = R.ergebnis(r, liste, faults, werte, VOLL, t0)
        print('      ', '%.0f min' % e['minuten'], {k: round(v, 2) for k, v in werte.items()}, e['gebessert'], '%.0f s' % e['sekunden'], [f['text'][:60] for f in e['funde'] if f['stufe'] == 'stopp'], flush=True)
        ist('%s aus %s: nichts, was der Prüfer ablehnt' % (name, stoff), e['ok'] and not faults, faults[:4])
        g = max(werte['last'] / R.grenzen(r.gruppe, d['w'].get('typ') == 'kugel', VOLL)['last'] for d in liste[-1:])
        ist('%s aus %s: und mit Abstand, denn der Rechner hat dasselbe schon gesehen' % (name, stoff), g < .89, g)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

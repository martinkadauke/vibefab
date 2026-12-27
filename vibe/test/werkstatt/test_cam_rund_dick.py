"""A chess pawn as large as the aluminum block allows (a case reported as something about 28 mm high that was totally wrong). Until then cam_rund stopped at 17 mm in metal because the cutting edge is only 12 mm long; a relief in aluminum was milled with the same cutter from a 50 × 50 × 100 block. Usage as for test_cam_platte; KURZ=1 computes only the coarse version"""
import os
import sys
from pathlib import Path

quelle = (Path(__file__).parent / 'test_cam_rund.py').read_text(encoding='utf-8')
exec(compile(quelle.split('\ngriff = ')[0], 'test_cam_rund', 'exec'))
import cam_rundmass as RM

VOLL = os.environ.get('KURZ') is None
H = 72.0


def bauer(x):          # (x from 0 at the head to -H at the foot)
    h, r = float(H + x), 0.0
    r = np.where(h < 5, 23.0, 0)
    r = np.where((h >= 5) & (h < 11), 23.0 - 6.0 * np.sin((h - 5) / 6 * math.pi / 2), r)
    r = np.where((h >= 11) & (h < 46), 7.0 + 10.0 * (max(46 - h, 0) / 35) ** 1.8, r)
    r = np.where((h >= 46) & (h < 49), 13.5, r)
    kopf = 49 + 11.5
    return np.where(h >= 49, np.sqrt(np.clip(12.0 ** 2 - (h - kopf) ** 2, .01, None)), r)


teil = drehteil(bauer, H)
print('       Das längste Teil aus einem 100-mm-Block: %.1f mm' % RM.lang(100, 50))
r, liste, faults, werte, e, aus = lauf(teil, plan('alu', 'Bauer', kantel=dict(form='eckig', b=50, l=100)), voll=VOLL)
print('      ', '%.0f min' % e['minuten'], [(d['datei'], d['minuten']) for d in e['dateien']], e['kantel'], 'Teil', e['teil'], 'ragt', e['ragt'], 'Hals', e['hals'], werte, '%.0f s' % e['sekunden'], [(f['stufe'], f['text']) for f in e['funde']], flush=True)
ist('Bauer 72 mm aus dem Alublock 50 × 50 × 100: der Prüfer sagt OK', e['ok'] and not faults, faults[:6])
for d, nr, was in faults[:8]:
    z = (aus / d).read_text().splitlines()
    print('        ', d, nr, was, z[max(0, nr - 4):nr + 1], [q for q in z[:nr] if q.startswith('G0 A')][-1])
ist('der Fräser kommt mit seiner 12-mm-Schneide bis zur Achse', min(d['info']['z_min'] if 'z_min' in d['info'] else -1 for d in liste) < 0)
ist('und er dreht nicht höher als der Giraffe', r.z_dreh <= 40, r.z_dreh)
if VOLL:
    g = luecke(r, liste, aus)
    print('       Haut: p50 %.3f p90 %.3f p95 %.3f p99 %.3f max %.3f min %.3f' % (*np.percentile(g, (50, 90, 95, 99)), g.max(), g.min()))
    # (between head and collar it tapers to a point: no ball fits in there)
    frei = (PUNKTE[:, 0] < -31) | (PUNKTE[:, 0] > -20)
    ist('die Haut ist auf Maß, nirgends geht es hinein', np.percentile(g[frei], 95) < .1 and np.percentile(g[frei], 99) < .3 and g.min() > -.07, *np.percentile(g[frei], (95, 99)), g.min())

# the checker sees the shank: the same files with cutters that are 6 mm thick above the cutting edge
R.SCHAFT = 6.0
f, _, _ = R.pruefe(r, liste, aus)
ist('mit einem dickeren Schaft über der Schneide lehnt der Prüfer ab', any('Schaft' in q[2] for q in f), f[:3])
R.SCHAFT = 3.175

# thin parts from thick stock, and an angular piece: pocket, cross hole, nose. The cutter must never take a high skin at once (once 3 to 5 times the allowed amount at the wall toward the chuck)
welle = cq.Workplane('YZ').circle(6).extrude(22).union(cq.Workplane('YZ', origin=(22, 0, 0)).circle(4).extrude(10))
kantig = cq.Workplane('XY').box(60, 44, 34).edges('|X').fillet(6).cut(cq.Workplane('XY', origin=(-4, 0, 5)).rect(26, 16).extrude(20)).cut(cq.Workplane('XZ', origin=(16, 30, 0)).circle(4).extrude(60)).union(cq.Workplane('YZ', origin=(29, 3, -2)).circle(9).extrude(9))
for was, t, p in [('Welle aus Ø %d' % b, welle, plan('alu', 'Welle', kantel=dict(form='rund', b=b))) for b in (18, 20, 25, 40)] + [('Kantiges Stück aus dem Alublock', kantig, plan('alu', 'Klotz', kantel=dict(form='eckig', b=50, l=100))),
                                                                                                                      ('Kantiges Stück aus Eiche 50 × 50', kantig, plan('holz', 'Klotz', kantel=dict(form='eckig', b=50, l=100))),
                                                                                                                      ('Bauer aus Messing Ø 50', teil, plan('messing', 'Bauer', kantel=dict(form='rund', b=50, l=110)))]:
    r, liste, faults, werte, e, aus = lauf(t, p, voll=VOLL and 'Messing' not in was)
    print('      ', '%.0f min' % e['minuten'], {k: round(v, 2) for k, v in werte.items()}, [f['text'] for f in e['funde']])
    ist('%s: der Prüfer sagt OK' % was, not faults, faults[:4])

for was, k, soll in (('rund 50 in Messing', dict(form='rund', b=50), True), ('55 mm', dict(form='eckig', b=55), False)):
    try:
        x = R.Rund(dict(plan('messing', 'Bauer', kantel=k)), False)
        ist('%s: geht' % was, soll and x.z_dreh <= 40, x.z_dreh)
    except R.PlanFehler as ex:
        ist('%s: %s' % (was, ex), not soll)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

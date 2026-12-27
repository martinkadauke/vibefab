"""Does "adapt job" (werkstatt_stifte) do the right thing in every situation? This program computes the truth itself, independently: where the board really lies (also skewed), where holes, pockets and front side land in the board. In X the first version doubled the error instead of fixing it, and it took holes from before re-mounting to be correct. pytest.sh test_stifte_lagen.py"""
import json
import math
import os
import re
import sys
import tempfile
import time
from pathlib import Path
sys.dont_write_bytecode = True
sys.path.insert(0, os.environ['VIBE_WORK'])
t = Path(tempfile.mkdtemp(prefix='abnahme_')); os.environ['VIBEMILL_NAS'] = os.environ['VIBE_NAS'] = str(t)
import werkstatt_fraese as F
import werkstatt_opferstueck as OP
import werkstatt_stifte as S
OP.lage_alt = lambda x: False          # (here it is measured everywhere)
F.V.NAS = S.ST.V.NAS = t
S.ABLAGE.werkstatt('stifte_angaben.json').unlink(missing_ok=True)
schlecht = 0
L, B, T = 300.0, 200.0, 25.0
P = dict(P1=(15.0, 18.0), P2=(229.0, 37.0), P3=(10.0, 160.0), P4=(222.0, 172.0), A1=(276.0, 40.0), A2=(276.0, 135.0), A3=(100.0, 187.0))          # as planned, from anchor 1
nr = [0]
def bau(ecke, halten1, halten3, gelaufen=(), stifte3=('P1', 'P2', 'P3', 'P4'), tief=10.5):
    nr[0] += 1; name = 'K%d' % nr[0]; o = t / 'Projects' / 'R' / 'fraesen' / name; mk = t / 'CNC' / '_bereit' / name / 'makera'; o.mkdir(parents=True); mk.mkdir(parents=True)
    ex, ey = ecke; vorn = (-26.0, -15.0)          # the front always rests on the pins
    loch = [(P[n][0] - vorn[0], B - (P[n][1] - vorn[1])) for n in stifte3]          # in the board, back side up
    z = ['G21', 'G90', 'T1 M6', 'M3 S10000', 'G0 Z5']
    for u, v in loch: z += ['G0 X%.2f Y%.2f' % (u + ex, v + ey), 'G1 Z-%.1f F200' % tief, 'G0 Z5']
    (mk / '01_unten_loecher.nc').write_text('\n'.join(z + ['M30']) + '\n')
    tasche = [(80, 150), (120, 150), (120, 170), (80, 170), (80, 150)]
    (mk / '02_unten_taschen.nc').write_text('\n'.join(['G21', 'G90', 'T1 M6', 'M3 S10000', 'G0 Z5', 'G0 X%.2f Y%.2f' % (tasche[0][0] + ex, tasche[0][1] + ey), 'G1 Z-7 F200'] + ['G1 X%.2f Y%.2f F600' % (u + ex, v + ey) for u, v in tasche] + ['G0 Z5', 'M30']) + '\n')
    feld = [(60, 60), (240, 60), (240, 140), (60, 140), (60, 60)]
    (mk / '03_oben.nc').write_text('\n'.join(['G21', 'G90', 'T1 M6', 'M3 S10000', 'G0 Z5', 'G0 X%.2f Y%.2f' % (feld[0][0] + vorn[0], feld[0][1] + vorn[1]), 'G1 Z-3 F200'] + ['G1 X%.2f Y%.2f F600' % (u + vorn[0], v + vorn[1]) for u, v in feld] + ['G0 Z5', 'M30']) + '\n')
    b = lambda e, **k: dict(stock=[L, B, T], stock_ecke=list(e), origin='Anchor 1, Versatz X 0 / Y 0', antaststelle=[124.0, 85.0], **k)
    d = dict(dateien={'01_unten_loecher.nc': b(ecke, aufspannung='B_unten', halten=halten1), '02_unten_taschen.nc': b(ecke, aufspannung='B_unten', halten=halten1), '03_oben.nc': b(vorn, aufspannung='A_oben', halten=halten3)})
    (o / 'einrichten.json').write_text(json.dumps(d)); (mk.parent / 'auftrag.json').write_text(json.dumps(dict(quelle=r'\\WERKSERVER\Documents\Projects\R\fraesen\%s' % name)))
    m = dict(id='_bereit/' + name, titel=name, quelle='//SERVER/Documents/Projects/R/fraesen/' + name, erstellt='22.12.2026 10:00', bits=[dict(t=1, name='x', d=4.0)], jobs=[dict(datei=q, nr=i + 1, **(dict(gefraest=dict(zeit='2026-12-22 11:00', aktuell=True)) if q in gelaufen else {})) for i, q in enumerate(d['dateien'])])
    return m, d, loch
def platte(dx, dy, dreh=0.0, seit='2026-12-22 09:00'):
    c, s = math.cos(math.radians(dreh)), math.sin(math.radians(dreh)); wahr = {n: (c * x - s * y + dx, s * x + c * y + dy) for n, (x, y) in P.items()}
    ex, ey = -14.85 + dx, -14.9 + dy
    # what the app knows: its corner, measured at a pin hole (P1); the holes in the plate itself are unchanged
    ex, ey = ex + wahr['P1'][0] - (P['P1'][0] + dx), ey + wahr['P1'][1] - (P['P1'][1] + dy)
    return dict(id='p', nr='OP1', name='MDF', material='MDF', ecke=[ex, ey], lagen=[[0, -14.85, -14.9], [time.mktime(time.strptime(seit, '%Y-%m-%d %H:%M')), ex, ey]] if seit else [[time.time() - 60, ex, ey]], form=dict(form='platte', l=305, b=214, h=18, umriss=[], merkmale=[dict(art='loch', x=x + 14.85, y=y + 14.9, d=4, tiefe=11, text=n, seite='oben', ecke='') for n, (x, y) in P.items()])), wahr
def versatz(b):
    q = re.search(r'Versatz\s*X\s*(-?[\d.]+)\s*/\s*Y\s*(-?[\d.]+)', b['origin']); return float(q[1]), float(q[2])
def lage_an(art, wahr, ecke):
    """Position of the board for 01/02 (back side up): (angle, front left corner). At A1 and A2 it aligns to their line"""
    if 'x' in art:
        (ax, ay), (bx, by) = wahr['A1'], wahr['A2']; w = math.atan2(-(bx - ax), by - ay)          # (Kante parallel zu A1-A2)
    else: w = 0.0
    c, s = math.cos(w), math.sin(w)
    # Corner off: right edge 2 mm left of A1 (otherwise x as planned), back edge 2 mm in front of A3 (otherwise y as planned)
    ux, uy = c, s; vx, vy = -s, c
    pu = (wahr['A1'][0] * ux + wahr['A1'][1] * uy) - 2 - L if 'x' in art else ecke[0] * ux + ecke[1] * uy
    pv = (wahr['A3'][0] * vx + wahr['A3'][1] * vy) - 2 - B if 'y' in art else ecke[0] * vx + ecke[1] * vy
    return w, (pu * ux + pv * vx, pu * uy + pv * vy)
def ins_brett(p, l):
    w, (x, y) = l; c, s = math.cos(w), math.sin(w); dx, dy = p[0] - x, p[1] - y; return c * dx + s * dy, -s * dx + c * dy
def passe(q, z):
    """best position (angle, corner) that maps the points q (in the board) onto z (on the machine), and the worst-fitting deviation"""
    n = len(q); qx, qy = sum(p[0] for p in q) / n, sum(p[1] for p in q) / n; zx, zy = sum(p[0] for p in z) / n, sum(p[1] for p in z) / n
    a = sum((p[0] - qx) * (r[0] - zx) + (p[1] - qy) * (r[1] - zy) for p, r in zip(q, z)); b = sum((p[0] - qx) * (r[1] - zy) - (p[1] - qy) * (r[0] - zx) for p, r in zip(q, z)); w = math.atan2(b, a)
    c, s = math.cos(w), math.sin(w); t_ = (zx - c * qx + s * qy, zy - s * qx - c * qy)
    return (w, t_), max(math.hypot(c * p[0] - s * p[1] + t_[0] - r[0], s * p[0] + c * p[1] + t_[1] - r[1]) for p, r in zip(q, z))
def wahrheit(d, art, wahr, loch, ecke, stifte3, loch_fest=None):
    v1, v2, v3 = (versatz(d['dateien'][q]) for q in ('01_unten_loecher.nc', '02_unten_taschen.nc', '03_oben.nc')); l = lage_an(art, wahr, ecke)
    L_ist = loch_fest or [ins_brett((u + ecke[0] + v1[0], v + ecke[1] + v1[1]), l) for u, v in loch]
    tasche = [(80, 150), (120, 150), (120, 170), (80, 170)]; feld = [(60, 60), (240, 60), (240, 140), (60, 140)]
    t_ = max(math.dist(ins_brett((u + ecke[0] + v2[0], v + ecke[1] + v2[1]), l), (u, v)) for u, v in tasche)
    vorn, klemmt = passe([(u, B - v) for u, v in L_ist], [wahr[n] for n in stifte3])
    f_ = max(math.dist(ins_brett((u - 26 + v3[0], v - 15 + v3[1]), vorn), (u, v)) for u, v in feld)
    return t_, f_, klemmt
def fall(wort, art, ecke, h1, h3, weg, dreh=0.0, gelaufen=(), stifte3=('P1', 'P2', 'P3', 'P4'), vorher_gebohrt=False, soll='anpassen', seit=None, wort_dazu=None):
    global schlecht
    m, d, loch = bau(ecke, h1, h3, gelaufen, stifte3); liegt, wahr = platte(*weg, dreh, ('2026-12-22 14:00' if vorher_gebohrt else '2026-12-22 09:00') if seit is None else seit); OP._mappen, OP.aktiv = lambda: [m], lambda: liegt; S._merk.clear()
    F._leise = lambda *a, **k: [m] if a and a[0] == '/api/mappen' else {}
    try:
        b = S.befund(m)
        if wort_dazu:
            S.VL._mappe = lambda mid: m
            S.tat('lag', dict(mappe=m['id'], datei=b['frage']['datei'], wort=wort_dazu))
            b = S.befund(m)
    except Exception as e:
        import traceback
        traceback.print_exc()
        schlecht += 1
        print('FEHLER %-58s ABSTURZ %s: %s' % (wort, type(e).__name__, str(e)[:120]))
        return
    neu = S.verschiebe(d, b) if b and b['schieb'] else d
    fest = loch if vorher_gebohrt else None          # (the holes are in the board since the plate still lay at the old place)
    if fest is None and '01_unten_loecher.nc' in gelaufen:          # (or since 01 ran, with its sheet from then: it now moves along in case 01 is started again, the holes do not)
        v = versatz(d['dateien']['01_unten_loecher.nc'])
        fest = [ins_brett((u + ecke[0] + v[0], q + ecke[1] + v[1]), lage_an(art, wahr, ecke)) for u, q in loch]
    t0, f0, s0 = wahrheit(d, art, wahr, loch, ecke, stifte3, fest); t1, f1, s1 = wahrheit(neu, art, wahr, loch, ecke, stifte3, fest)
    if '02_unten_taschen.nc' in gelaufen: t0 = t1 = 0.0
    sagt = b and b['was'] or 'nichts'
    trifft = max(t1, f1) < .06 and s1 < .5
    ok = sagt == soll and (trifft or soll in ('platte', 'frage', 'neu', 'schraeg'))
    # and after that all is quiet: the sheets now say what is
    # what already ran and is started again now also lies correctly: the board at the pins moved along
    if ok and soll == 'anpassen' and '02_unten_taschen.nc' in gelaufen:
        l, v = lage_an(art, wahr, ecke), versatz(neu['dateien']['02_unten_taschen.nc'])
        f = max(math.dist(ins_brett((u + ecke[0] + v[0], q + ecke[1] + v[1]), l), (u, q)) for u, q in [(80, 150), (120, 150), (120, 170), (80, 170)])
        if f > .06:
            ok, sagt = False, sagt + ', aber 02 noch einmal liefe %.1f daneben' % f
    if ok and soll == 'anpassen':
        (t / 'CNC' / m['id'] / 'einrichten.json').write_text(json.dumps(neu))
        q = next((t / 'Projects' / 'R' / 'fraesen').glob(m['titel']))
        (q / 'einrichten.json').write_text(json.dumps(neu))
        S._merk.clear()
        ruhe = S.befund(m)
        if ruhe:
            ok, sagt = False, sagt + ', danach noch einmal: ' + str(ruhe['was']) + str(ruhe['schieb'])
    schlecht += not ok
    print('%s %-58s ohne: Taschen %.1f Vorn %.1f | sagt %-8s danach: Taschen %.1f Vorn %.1f%s' % ('ok    ' if ok else 'FEHLER', wort, t0, f0, sagt, t1, f1, ' Stifte klemmen %.1f' % s1 if s1 > .3 else ''))
S_ = (-26.0, -15.0); PP = 'klebeband + Passstifte P1–P4'; BEIDE = ('01_unten_loecher.nc', '02_unten_taschen.nc')
for weg in ((0, -3.5), (0, 3.5), (2.5, 0), (2.5, -3.5), (-4.0, 1.5)):
    w = 'Platte %+.1f/%+.1f: ' % weg
    fall(w + 'Brett an A1, A2, A3', 'xy', S_, 'klebeband', PP, weg)
    fall(w + 'am L-Winkel (Ecke 0/0)', '', (0.0, 0.0), 'klebeband, Ecke am L-Winkel', PP, weg)
    fall(w + 'frei geklebt, gleiche Ecke wie an den Stiften', '', S_, 'klebeband, frei geklebt', PP, weg)
    fall(w + 'nur rechts an A1/A2, vorn frei', 'x', (-26.0, -14.0), 'klebeband', PP, weg)
    fall(w + 'nur hinten an A3, im Blatt genannt', 'y', (-24.0, -15.0), 'klebeband, hinten an A3', PP, weg)
    fall(w + 'ein Stift am Rand ist Zufall: das Brett liegt frei', '', (-24.0, -15.0), 'klebeband', PP, weg)
    fall(w + 'an A1-A3, 01+02 vor dem Umschrauben gelaufen', 'xy', S_, 'klebeband', PP, weg, gelaufen=BEIDE, vorher_gebohrt=True)
    fall(w + 'an A1-A3, 01+02 danach gelaufen (neue Löcher)', 'xy', S_, 'klebeband', PP, weg, gelaufen=BEIDE, soll='nichts' if not weg[0] else 'anpassen')
    fall(w + 'an A1-A3, vorn nur P1 + P4', 'xy', S_, 'klebeband', 'Passstifte P1 + P4', weg, stifte3=('P1', 'P4'))
    fall(w + 'niemand weiß, wo sie lag: er wird gefragt', 'xy', S_, 'klebeband', PP, weg, gelaufen=BEIDE, vorher_gebohrt=True, seit='', soll='frage')
    fall(w + '  und sagt „Nein, noch wie geplant“', 'xy', S_, 'klebeband', PP, weg, gelaufen=BEIDE, vorher_gebohrt=True, seit='', wort_dazu='plan')


def zweimal(wort, art, ecke, h1, weg1, weg2, zwischen):
    """the plate moves, the job is adapted, and it moves once more. In between: 01 and 02 run, so the holes are in the board"""
    global schlecht
    m, d, loch = bau(ecke, h1, PP)
    F._leise = lambda *a, **k: [m] if a and a[0] == '/api/mappen' else {}
    uhr = lambda h: time.mktime(time.strptime('2026-12-22 %02d:00' % h, '%Y-%m-%d %H:%M'))
    echt, fest = time.time, None
    try:
        for n, weg in enumerate((weg1, weg2)):
            time.time = lambda n=n: uhr(10 + 3 * n) + 1800
            liegt, wahr = platte(*weg, 0.0, '2026-12-22 10:00')
            if n:
                liegt['lagen'] = [[0, -14.85, -14.9], [uhr(10), -14.85 + weg1[0], -14.9 + weg1[1]], [uhr(13), -14.85 + weg2[0], -14.9 + weg2[1]]]
            OP._mappen, OP.aktiv = lambda: [m], lambda: liegt
            S._merk.clear()
            b = S.befund(m)
            d = S.verschiebe(d, b) if b and b['schieb'] else d
            for o in ((t / 'CNC' / m['id']), (t / 'Projects' / 'R' / 'fraesen' / m['titel'])):
                (o / 'einrichten.json').write_text(json.dumps(d))
            tasche, vorn, klemmt = wahrheit(d, art, wahr, loch, ecke, ('P1', 'P2', 'P3', 'P4'), fest)
            if n == 0 and zwischen:
                v = versatz(d['dateien']['01_unten_loecher.nc'])
                fest = [ins_brett((u + ecke[0] + v[0], w + ecke[1] + v[1]), lage_an(art, wahr, ecke)) for u, w in loch]
                for j in m['jobs'][:2]:
                    j['gefraest'] = dict(zeit='2026-12-22 12:00', aktuell=True)
    finally:
        time.time = echt
    if zwischen:
        tasche = 0.0
    S._merk.clear()
    ok = max(tasche, vorn) < .06 and klemmt < .5 and not S.befund(m)
    schlecht += not ok
    print('%s %-90s Taschen %.1f Vorn %.1f' % ('ok    ' if ok else 'FEHLER', wort, tasche, vorn), '' if ok else S.befund(m))


for weg1, weg2 in (((0, -3.5), (0, 0)), ((0, -3.5), (0, 2.0)), ((2.5, -3.5), (-1.0, 1.0))):
    for zwischen in (False, True):
        for art, ecke, h1, wie in (('xy', S_, 'klebeband', 'an A1-A3'), ('', (0.0, 0.0), 'am L-Winkel', 'am L-Winkel'), ('x', (-26.0, -14.0), 'klebeband', 'nur an A1/A2')):
            zweimal('Platte %s, angepasst%s, dann %s: Brett %s' % (weg1, ', 01+02 gefräst' if zwischen else '', weg2, wie), art, ecke, h1, weg1, weg2, zwischen)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
import shutil; shutil.rmtree(t, ignore_errors=True); os._exit(1 if schlecht else 0)

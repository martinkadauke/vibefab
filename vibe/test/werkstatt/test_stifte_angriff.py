"""Attacks on the pin calculation (werkstatt_stifte) not covered in test_stifte_lagen: board rotated 180° instead of flipped, flipped over the short edge, a single pin in the hole next to pins at the edge, the plate shifted WITH the glued-on board, a different plate with the same names. Then whole life histories from random choices: the plate shifts at some point, the jobs run one after another, and before each one the user does what the app offers and answers what it asks. This program computes the truth itself. pytest.sh test_stifte_angriff.py"""
import json
import math
import os
import random
import sys
import time
from pathlib import Path
sys.dont_write_bytecode = True
exec((Path(__file__).with_name('test_stifte_lagen.py')).read_text(encoding='utf-8').split('S_ = (-26.0, -15.0)')[0])          # (plate, board and offset as there)
E, NULL = (-26.0, -15.0), (0.0, 0.0)
VOR, NACH = '2026-12-22 08:00', '2026-12-22 11:00'          # (the plate shifts at 9 o'clock)
BAHN = [(60, 60), (240, 60), (240, 140), (60, 60)]
UM = dict(gleich=lambda q, l=L, b=B: q, gedreht=lambda q, l=L, b=B: (l - q[0], b - q[1]), lang=lambda q, l=L, b=B: (q[0], b - q[1]), kurz=lambda q, l=L, b=B: (l - q[0], q[1]))          # (each one cancels itself out)


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:500] for m in mehr]), flush=True)


def blatt(ecke, stock=(L, B, T), **k):
    return dict(stock=list(stock), stock_ecke=list(ecke), origin='Anchor 1, Versatz X 0 / Y 0', antaststelle=[124.0, 85.0], **k)


def auftrag(dateien, gelaufen=()):
    """dateien: {Name: (Blatt, 'loch' oder 'bahn', Punkte ab Anker 1)}"""
    nr[0] += 1
    name = 'A%d' % nr[0]
    o, mk, d = t / 'Projects' / 'R' / 'fraesen' / name, t / 'CNC' / '_bereit' / name / 'makera', dict(dateien={})
    o.mkdir(parents=True)
    mk.mkdir(parents=True)
    for n, (b, art, pts) in dateien.items():
        z = ['G21', 'G90', 'T1 M6', 'M3 S10000', 'G0 Z5']
        if art == 'loch':
            for x, y in pts:
                z += ['G0 X%.2f Y%.2f' % (x, y), 'G1 Z-10.5 F200', 'G0 Z5']
        else:
            z += ['G0 X%.2f Y%.2f' % pts[0], 'G1 Z-3 F200'] + ['G1 X%.2f Y%.2f F600' % p for p in pts[1:]] + ['G0 Z5']
        (mk / n).write_text('\n'.join(z + ['M30']) + '\n')
        d['dateien'][n] = b
    (o / 'einrichten.json').write_text(json.dumps(d))
    (mk.parent / 'auftrag.json').write_text(json.dumps(dict(quelle=r'\\WERKSERVER\Documents\Projects\R\fraesen\%s' % name)))
    m = dict(id='_bereit/' + name, titel=name, quelle='//SERVER/Documents/Projects/R/fraesen/' + name, erstellt='22.12.2026 10:00', bits=[dict(t=1, name='x', d=4.0)],
             jobs=[dict(datei=n, nr=i + 1, **(dict(gefraest=dict(zeit=gelaufen[n], aktuell=True)) if n in gelaufen else {})) for i, n in enumerate(dateien)])
    return m, d


def frag(m, x):
    OP._mappen, OP.aktiv = lambda: [m], lambda: x
    S.VL._mappe = lambda mid: m
    S._merk.clear()
    F._leise = lambda *a, **k: [m] if a and a[0] == '/api/mappen' else {}
    return S.befund(m)


def sag(m, wort):
    k = S.kurz(m, True)
    S.tat('lag', dict(mappe=m['id'], datei=k['frage']['datei'], wort=wort))


def merk(m, d):
    for o in (t / 'CNC' / m['id'], t / 'Projects' / 'R' / 'fraesen' / m['titel']):
        (o / 'einrichten.json').write_text(json.dumps(d))


def daneben(d, n, brett, soll):
    """how far the job runs beside its position in the board; brett: where the corner really lies, soll: where its sheet had it when planning"""
    v = versatz(d['dateien'][n])
    return math.hypot(v[0] + soll[0] - brett[0], v[1] + soll[1] - brett[1])


def runde(wort, m, d, x, ort, namen, soll='anpassen', antwort=None):
    """fragt, passt an, rechnet nach. ort(d): {Job: (wo das Brett wirklich liegt, wo es liegen sollte)}"""
    b = frag(m, x)
    if antwort:
        ist(wort + ': er wird gefragt', bool(b) and b['was'] == 'frage', b and b['was'], S.kurz(m, True))
        if b and b['was'] == 'frage':
            sag(m, antwort)
            b = frag(m, x)
    sagt = b['was'] if b else 'nichts'
    neu = S.verschiebe(d, b) if b and b['schieb'] else d
    fehler = {n: daneben(neu, n, *ort(neu)[n]) for n in namen}
    ohne = {n: daneben(d, n, *ort(d)[n]) for n in namen}
    ruhe = True
    if b and b['schieb']:
        merk(m, neu)
        ruhe = frag(m, x) is None
    ist('%s: ohne %.1f, die App sagt %s, danach %.1f' % (wort, max(ohne.values()), sagt, max(fehler.values())), sagt == soll and (soll in ('frage', 'neu', 'platte') or max(fehler.values()) < .06) and ruhe, 'erwartet', soll, b and b.get('nein'),
        '' if ruhe else S.kurz(m, True))


WEGE = ((0, -3.5), (2.5, 0), (2.5, -3.5), (-4.0, 1.5))
P1, P2, P3, P4 = (P[n] for n in ('P1', 'P2', 'P3', 'P4'))
im = lambda p, e=E: (p[0] - e[0], p[1] - e[1])

# ---- 1. rotated by 180 degrees (a finished tile for the laser): two pins equally far from the center, and two that are not
mitte = (E[0] + L / 2, E[1] + B / 2)
SYM = ((mitte[0] - 107, mitte[1] - 42), (mitte[0] + 107, mitte[1] + 42))
UNGLEICH = ((mitte[0] - 107, mitte[1] - 42), (mitte[0] + 90, mitte[1] + 55))
for weg in WEGE:
    for stifte, wie in ((SYM, 'gleich weit von der Mitte'), (UNGLEICH, 'ungleich')):
        for seit, wort in (({}, '01 kommt noch, frei am L-Winkel'), ({'01_loch.nc': VOR}, '01 lief vorher an A1-A3'), ({'01_loch.nc': NACH}, '01 lief danach an A1-A3')):
            for text in (', um 180 Grad gedreht', ''):
                e1 = NULL if not seit else E
                X, wahr = platte(*weg)
                X = json.loads(json.dumps(X))
                X['form']['merkmale'] += [dict(art='loch', x=p[0] + 14.85, y=p[1] + 14.9, d=4, tiefe=11, text=n, seite='oben', ecke='') for n, p in zip(('S1', 'S2'), stifte)]
                l2 = [im(p) for p in stifte]
                l1 = [UM['gedreht'](q) for q in l2]
                m, d = auftrag({'01_loch.nc': (blatt(e1, aufspannung='A_oben', halten='klebeband'), 'loch', [(a + e1[0], c + e1[1]) for a, c in l1]),
                                '02_gedreht.nc': (blatt(E, aufspannung='A_oben' + text, halten='klebeband + Passstifte S1 + S2'), 'bahn', BAHN)}, seit)

                def ort(D, d0=d):
                    v = versatz((d0 if seit else D)['dateien']['01_loch.nc'])          # (if it already ran, the holes are where its sheet had them at the time)
                    b1 = (e1[0] + weg[0], e1[1] + weg[1]) if seit.get('01_loch.nc') == NACH else e1
                    loch = [(a + e1[0] + v[0] - b1[0], c + e1[1] + v[1] - b1[1]) for a, c in l1]
                    g = UM['gedreht'](loch[0])
                    return {'02_gedreht.nc': ((stifte[0][0] + weg[0] - g[0], stifte[0][1] + weg[1] - g[1]), E)}
                rand = seit.get('01_loch.nc') == NACH
                # (drilled at A1-A3 of the shifted plate and then rotated: the shift cancels out, nothing to do; if nothing says which way around, and both fit, the user is asked)
                frage = 'gedreht' if stifte is SYM and not text and rand else None
                runde('gedreht, Stifte %s, Platte %+.1f/%+.1f, %s%s' % (wie, *weg, wort, '' if text else ', der Auftrag sagt nicht wie'), m, d, X, ort, ['02_gedreht.nc'], 'nichts' if rand else 'anpassen', frage)
# ---- 2. flipped over the short edge
for weg in WEGE:
    for namen, wie in ((('P1', 'P4'), 'zwei Stifte'), (('P1', 'P2', 'P3', 'P4'), 'vier Stifte')):
        for text in (', über die kurze Kante gewendet', ''):
            for e1, h in ((NULL, 'am L-Winkel'), (E, 'an A1-A3')):
                l1 = [UM['kurz'](im(P[n])) for n in namen]
                m, d = auftrag({'01_unten.nc': (blatt(e1, aufspannung='B_unten', halten='klebeband'), 'loch', [(a + e1[0], c + e1[1]) for a, c in l1]),
                                '02_oben.nc': (blatt(E, aufspannung='A_oben' + text, halten='klebeband + Passstifte ' + ' + '.join(namen)), 'bahn', BAHN)})
                X, wahr = platte(*weg)

                def ort(D):
                    v = versatz(D['dateien']['01_unten.nc'])
                    b1 = (e1[0] + weg[0], e1[1] + weg[1]) if e1 is E else e1
                    g = UM['kurz']((l1[0][0] + e1[0] + v[0] - b1[0], l1[0][1] + e1[1] + v[1] - b1[1]))
                    return {'02_oben.nc': ((wahr[namen[0]][0] - g[0], wahr[namen[0]][1] - g[1]), E)}
                runde('kurze Kante, %s, Platte %+.1f/%+.1f, 01 %s%s' % (wie, *weg, h, '' if text else ', der Auftrag sagt nicht wie'), m, d, X, ort, ['02_oben.nc'])
# ---- 3. one pin in a hole, plus A1 and A2 at the edge (base, version 4: "Right of A2, plug onto A3")
for weg in WEGE:
    u = im(P2)
    for e1, h in ((NULL, 'am L-Winkel'), (E, 'an A1-A3')):
        m, d = auftrag({'01_loch.nc': (blatt(e1, aufspannung='A_oben', halten='klebeband'), 'loch', [(u[0] + e1[0], u[1] + e1[1])]), '02_oben.nc': (blatt(E, aufspannung='A_oben', halten='Stift P2, rechts an A1 + A2'), 'bahn', BAHN)})
        X, wahr = platte(*weg)

        def ort(D):
            v = versatz(D['dateien']['01_loch.nc'])
            b1 = (e1[0] + weg[0], e1[1] + weg[1]) if e1 is E else e1
            g = (u[0] + e1[0] + v[0] - b1[0], u[1] + e1[1] + v[1] - b1[1])
            return {'02_oben.nc': ((wahr['P2'][0] - g[0], wahr['P2'][1] - g[1]), E)}
        runde('ein Stift und zwei am Rand, Platte %+.1f/%+.1f, 01 %s' % (*weg, h), m, d, X, ort, ['02_oben.nc'])
# ---- 4. small, loosely glued on: 01 ran, then the plate is shifted together with the board
for weg in WEGE:
    for wort, mit in (('ja', 1), ('nein', 0)):
        e = (40.0, 40.0)
        m, d = auftrag({n: (blatt(e, (120.0, 80.0, 18.0), aufspannung='A_oben', halten='klebeband'), 'bahn', [(50, 50), (100, 50), (100, 90)]) for n in ('01_oben.nc', '02_fein.nc', '03_kante.nc')}, {'01_oben.nc': VOR})
        X, wahr = platte(*weg)
        # (the job must be tied to the plate's pins somewhere, otherwise nobody knows where the plate lay when planning: here the plate's history says so)
        ort = lambda D: {n: ((e[0] + mit * weg[0], e[1] + mit * weg[1]), e) for n in ('02_fein.nc', '03_kante.nc')}
        runde('Platte mit Brett versetzt %+.1f/%+.1f, klebt es noch? %s' % (*weg, wort), m, d, X, ort, ['02_fein.nc', '03_kante.nc'], 'anpassen' if mit else 'nichts', wort)
# ---- 5. a different plate whose holes have the same names and sit 2 mm further back
for dy in (2.0, -2.0):
    l1 = [UM['lang'](im(P[n])) for n in ('P1', 'P2', 'P3', 'P4')]
    m, d = auftrag({'01_unten.nc': (blatt(E, aufspannung='B_unten', halten='klebeband'), 'loch', [(a + E[0], c + E[1]) for a, c in l1]), '03_oben.nc': (blatt(E, aufspannung='A_oben', halten='klebeband + Passstifte P1–P4'), 'bahn', BAHN)}, {'01_unten.nc': VOR})
    X, wahr = platte(0, 0, 0.0, '2026-12-22 09:00')
    X = json.loads(json.dumps(X))
    X.update(id='q', nr='OP2', lagen=[[time.mktime(time.strptime('2026-12-22 09:00', '%Y-%m-%d %H:%M')), -14.85, -14.9]])
    for q in X['form']['merkmale']:
        q['y'] += dy
    b = frag(m, X)
    ist('eine andere Platte mit gleichen Namen %+.1f: Es startet nichts, ohne dass etwas gesagt wird' % dy, bool(b) and '03_oben.nc' in (S.kurz(m, True).get('sperrt') or []), b)

# ---- complete life cycles
Q = dict(L1=(60.0, 25.0), L2=(200.0, 60.0), L3=(70.0, 150.0), L4=(180.0, 165.0))
ALLE, PLAN0 = dict(P, **Q), (-14.85, -14.9)
uhr0 = time.mktime(time.strptime('2026-12-22 06:00', '%Y-%m-%d %H:%M'))


def platte_an(lagen):
    ex, ey = lagen[-1][1:]
    return dict(id='p', nr='OP1', name='MDF', material='MDF', ecke=[ex, ey], lagen=[list(q) for q in lagen], form=dict(form='platte', l=305, b=214, h=18, umriss=[], merkmale=[dict(art='loch', x=a + 14.85, y=c + 14.9, d=4, tiefe=11, text=n, seite='oben', ecke='') for n, (a, c) in ALLE.items()]))


SAGT = dict(gleich='', gedreht=', um 180° gedreht', lang=', über die lange Kante gewendet', kurz=', über die kurze Kante gewendet')
SEITE = dict(gleich='B', gedreht='B', lang='A', kurz='A')


def lauf(saat):
    r = random.Random(saat)
    art1, kette, stumm = r.choice(['frei0', 'rand', 'rand', 'x', 'y']), r.random() < .45, r.random() < .5
    satz2, satz3, woher3 = r.choice([('P1', 'P2', 'P3', 'P4'), ('P1', 'P4'), ('P2', 'P3')]), r.choice([('L1', 'L2', 'L3', 'L4'), ('L1', 'L4')]), r.choice([1, 2])
    um2, um3 = r.choice(['lang', 'lang', 'kurz', 'gedreht', 'gleich']), r.choice(['gleich', 'gedreht', 'lang', 'kurz'])          # (how the board lies for 04 relative to 01, and for 05 relative to 04)
    e1 = {'frei0': NULL, 'rand': E, 'x': (-26.0, -14.0), 'y': (-24.0, -15.0)}[art1]
    h1 = {'frei0': 'klebeband, Ecke am L-Winkel', 'rand': 'klebeband', 'x': 'klebeband', 'y': 'klebeband, hinten an A3'}[art1]
    dreh2, dreh3 = UM[um2], UM[um3]
    # in the board, as it lies for 01 (back side up), for 04 and for 05
    loch2 = {n: dreh2(im(ALLE[n])) for n in satz2}
    loch3 = {n: dreh2(dreh3(im(ALLE[n]))) for n in satz3} if kette else {}
    s2 = SEITE[um2]
    s3 = s2 if um3 in ('gleich', 'gedreht') else 'A' if s2 == 'B' else 'B'
    satz = lambda s, um, n: blatt(E, aufspannung='%s_%s%s' % (s, n, '' if stumm and um != 'gedreht' else SAGT[um]), halten='klebeband + Passstifte ' + ' + '.join(satz2 if n == 'vorn' else satz3))
    f = {'01_unten_loecher.nc': (blatt(e1, aufspannung='B_unten', halten=h1), 'loch', [(q[0] + e1[0], q[1] + e1[1]) for q in [*loch2.values(), *(loch3.values() if woher3 == 1 else ())]]),
         '02_unten_taschen.nc': (blatt(e1, aufspannung='B_unten', halten=h1), 'bahn', [(e1[0] + a, e1[1] + c) for a, c in BAHN])}
    if kette and woher3 == 2:
        f['03_oben_loecher.nc'] = (satz(s2, um2, 'vorn'), 'loch', [(dreh2(q)[0] + E[0], dreh2(q)[1] + E[1]) for q in loch3.values()])
    f['04_oben.nc'] = (satz(s2, um2, 'vorn'), 'bahn', [(E[0] + a, E[1] + c) for a, c in BAHN])
    if kette:
        f['05_nochmal.nc'] = (satz(s3, um3, 'letzte'), 'bahn', [(E[0] + a, E[1] + c) for a, c in BAHN])
    m, d = auftrag(f)
    d0, jetzt, lagen, echt, zuege, i, namen = json.loads(json.dumps(d)), uhr0, [(0, *PLAN0)], {}, 0, 0, list(f)
    prot, alt = [art1, '%s auf %s' % (um2, '+'.join(satz2))] + (['dann %s auf %s aus %s' % (um3, '+'.join(satz3), '01' if woher3 == 1 else '03')] if kette else []) + (['stumm'] if stumm else []), time.time
    bekannt = {}

    def wo(n, lagen, d, d0, echt, bekannt):
        """how far off its place this job would run today if the board is placed as intended for it (None: jammed)"""
        wx, wy = lagen[-1][1] - PLAN0[0], lagen[-1][2] - PLAN0[1]
        e0, v = d0['dateien'][n]['stock_ecke'], versatz(d['dateien'][n])
        if n[:2] == '02':
            # (an den Stiften dorthin, wo sie heute stehen; frei dorthin, wo sein Blatt es heute sagt)
            seite = [d['dateien'][n]['stock_ecke'][k] + v[k] for k in (0, 1)]
            ort = (e0[0] + wx if art1 in ('rand', 'x') else seite[0], e0[1] + wy if art1 in ('rand', 'y') else seite[1])
        else:
            um = dreh2 if n[:2] == '04' else lambda q: dreh3(dreh2(q))
            p = [(ALLE[k][0] + wx - um(echt[k])[0], ALLE[k][1] + wy - um(echt[k])[1]) for k in (satz2 if n[:2] == '04' else satz3)]
            ort = (sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p))
            if max(math.dist(q, ort) for q in p) > .3:
                return None
        return math.hypot(e0[0] + v[0] - ort[0], e0[1] + v[1] - ort[1])
    try:
        while i < len(namen):
            jetzt += 3600
            time.time = lambda j=jetzt: j
            n = namen[i]
            # sometimes a job that already ran (pockets, front side) is started again: it may only run where it belongs, or the app stops it
            alt_ = [q for q in namen[:i] if 'loecher' not in q]
            if alt_ and r.random() < .3:
                q = r.choice(alt_)
                x = platte_an(lagen)
                frag(m, x)
                sagt = S.nein(m, q)
                wahr_ = wo(q, lagen, d, d0, echt, bekannt)
                if wahr_ is not None and wahr_ > .36 and not sagt:
                    return '%s noch einmal: %.1f mm daneben, und die App sagt nichts' % (q[:2], wahr_), prot
                if wahr_ is not None and wahr_ < .06 and sagt and 'Klebt' not in sagt and 'Wie legst' not in sagt:
                    return '%s noch einmal: liegt richtig, und die App sperrt: %s' % (q[:2], sagt), prot
                if sagt and S.hilfe(m, q) and S.hilfe(m, q)[0]['was'] == 'anpassen':
                    b = S.befund(m, True, q)
                    d = S.verschiebe(d, b)
                    merk(m, d)
                    frag(m, x)
                    prot.append('anpassen für %s noch einmal' % q[:2])
                    wahr_ = wo(q, lagen, d, d0, echt, bekannt)
                    if S.nein(m, q) or wahr_ is not None and wahr_ > .06:
                        return '%s noch einmal: nach dem Anpassen %.1f daneben (%s)' % (q[:2], wahr_ or 0, S.nein(m, q)), prot
                gezaehlt[0] += 1
            if zuege < 3 and r.random() < .38:
                w = (r.choice([0, 0, 2.5, -2.0, 1.2]), r.choice([0, -3.5, 2.0, 1.5]))
                lagen.append((jetzt, round(PLAN0[0] + w[0], 2), round(PLAN0[1] + w[1], 2)))
                zuege += 1
                prot.append('Platte %+.1f/%+.1f' % w)
                continue
            x = platte_an(lagen)
            b = frag(m, x)
            for _ in range(6):          # (what they ask, it answers as things are)
                if not b or b['was'] != 'frage':
                    break
                k = S.kurz(m, True)
                q = k['frage']
                if q['art'] == 'dreh':
                    wort = um2 if q['datei'][:2] in ('03', '04') else (um3 if woher3 == 2 else next(a for a in UM if UM[a]((1, 2)) == dreh2(dreh3((1, 2)))))
                elif q['art'] == 'klebt':          # (01 and 02: does it still lie there? It was not touched if the plate moved together with the board)
                    wort = 'ja'
                else:
                    return 'gefragt nach der Lage, obwohl sie bekannt ist', prot
                prot.append('Frage %s: %s' % (q['art'], wort))
                sag(m, wort)
                b = frag(m, x)
            else:
                return 'fragt ohne Ende', prot
            if b and n in (b.get('kommt') or {}) and b['was'] != 'anpassen':
                return 'Halt', prot + [n[:2] + ': die App sagt ' + b['was'] + ' ' + str(b.get('nein'))]          # (safe: it is stopped)
            if b and b['was'] == 'anpassen' and (n in b['kommt'] or r.random() < .5):
                d = S.verschiebe(d, b)
                prot.append('anpassen')
                merk(m, d)
                b = frag(m, x)
                if b and n in (b.get('kommt') or {}):
                    return 'nach dem Anpassen immer noch daneben: ' + b['was'], prot
            # the truth: where does the board lie?
            wx, wy = lagen[-1][1] - PLAN0[0], lagen[-1][2] - PLAN0[1]
            e0, v = d0['dateien'][n]['stock_ecke'], versatz(d['dateien'][n])
            if n[:2] in ('01', '02'):
                ort = (e0[0] + (wx if art1 in ('rand', 'x') else 0), e0[1] + (wy if art1 in ('rand', 'y') else 0))
                if n[:2] == '02' and bekannt.get('01') and bekannt['01'][1] != lagen[-1]:          # (it moved with the glued-on board)
                    a = bekannt['01'][1]
                    ort = (bekannt['01'][0][0] + lagen[-1][1] - a[1], bekannt['01'][0][1] + lagen[-1][2] - a[2])
                hin = lambda q: q
            else:
                um = dreh2 if n[:2] in ('03', '04') else lambda q: dreh3(dreh2(q))
                p = [(ALLE[k][0] + wx - um(echt[k])[0], ALLE[k][1] + wy - um(echt[k])[1]) for k in (satz2 if n[:2] in ('03', '04') else satz3)]
                ort = (sum(q[0] for q in p) / len(p), sum(q[1] for q in p) / len(p))
                if max(math.dist(q, ort) for q in p) > .3:
                    return 'Stifte klemmen %.1f mm' % max(math.dist(q, ort) for q in p), prot + [n[:2]]
                hin = dreh2
            if 'loecher' in n:
                for k, q in ({**loch2, **(loch3 if woher3 == 1 else {})} if n[:2] == '01' else loch3).items():
                    q = hin(q)
                    echt[k] = hin((q[0] + e0[0] + v[0] - ort[0], q[1] + e0[1] + v[1] - ort[1]))
            else:
                f_ = math.hypot(e0[0] + v[0] - ort[0], e0[1] + v[1] - ort[1])
                if f_ > .36:
                    return '%s ist %.1f mm daneben gelaufen' % (n[:2], f_), prot + ['die App sagte: %s' % (b and b['was'])]
            bekannt[n[:2]] = (ort, lagen[-1])
            next(j for j in m['jobs'] if j['datei'] == n)['gefraest'] = dict(zeit=time.strftime('%Y-%m-%d %H:%M', time.localtime(jetzt)), aktuell=True)
            prot.append(n[:2])
            i += 1
        return 'gut', prot
    finally:
        time.time = alt


zahl, bsp, start, angepasst, gezaehlt = {}, {}, time.time(), 0, [0]
for s in range(int(os.environ.get('N', 260))):
    w, p = lauf(s)
    k = w if w in ('gut', 'Halt') else 'FEHLER'
    zahl[k] = zahl.get(k, 0) + 1
    angepasst += 'anpassen' in p
    if k != 'gut':
        bsp.setdefault(k, []).append((len(p), s, w, ' → '.join(p)))
    if time.time() - start > 90:
        break
ist('%d Lebensläufe aus dem Zufall: %s, %d davon angepasst, %d-mal ein Job noch einmal gestartet' % (sum(zahl.values()), zahl, angepasst, gezaehlt[0]), not zahl.get('FEHLER') and zahl.get('gut', 0) > .8 * sum(zahl.values()))
for k, l in bsp.items():
    for _, s, w, p in sorted(l)[:4]:
        print('      ', k, s, w, '|', p)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
import shutil
shutil.rmtree(t, ignore_errors=True)
os._exit(1 if schlecht else 0)

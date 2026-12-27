"""vibeFab: the rest of a milling program, from the place where the mill stood still (for example after a motor fault late in a long job), so a job can be resumed from the current state instead of starting over. This is the normal, deterministic procedure.

  bauen(text, zeile, flaechen)   -> dict(text, ab, zeile, art, sek, anteil, von) · ValueError with a plain message when this program cannot be taken up in the middle
  pruefe(alt, neu, r)            -> [what is wrong], empty when it is proven right

Nothing is reckoned anew: from the place on, the lines are the old ones, letter for letter. What stands before them is only what sets the mill up (the same bit, the same speed), and the way to the place: high
above everything, and straight down where this very bit has been already. So there is no wood in its way that it has not taken away itself.

The place lies BACK of where it stood: half a minute and at least 30 mm for a bit (a motor that gives up has been slipping for a moment), the last lift off before that when there is one near; for the laser
exactly the last pause of the beam, for wood burnt twice shows.

flaechen: [(x, y, z)] surfaces of this program a later job touches off on. After a restart the bit is measured anew; they are gone over once more at their height first, so that they and the rest are of one
measurement."""
import math
import re

G, M = {0, 1, 4, 17, 21, 28, 54, 90, 94}, {3, 5, 6, 30, 321, 322, 491, 493.2, 600}          # (all that has ever appeared in the programs checked. Another word: no guessing)
WORT = re.compile(r'([A-Za-z])\s*([-+]?(?:\d+\.?\d*|\.\d+))')
WEG = re.compile(r'\([^)\n]*\)|;.*')
ZURUECK_S, ZURUECK_MM, ABGEHOBEN_S = 30, 30, 120
KUGEL = 1.5          # (mm round the place where the probe comes down)
EIL = 3000 / 60


def lies(text):
    """-> dict(z=lines, b=[moves: (line, mode, x, y, z, a, f, s, bit, laser, spindle, seconds)], w=[tool blocks: (first line, line of the M6 or M321, bit)]). Lines count from 0"""
    zeilen, b, w = text.splitlines(), [], []
    p, modus, f, s, bit, laser, spindel, t, start = dict(X=None, Y=None, Z=None, A=0.0), 0, 0.0, 0.0, 0, False, False, 0.0, None
    for n, roh in enumerate(zeilen):
        l = WEG.sub('', roh).strip()
        if not l:
            continue
        woerter = [(a.upper(), float(v)) for a, v in WORT.findall(l)]
        if re.sub(r'\s', '', WORT.sub('', l)) or not woerter:
            raise ValueError('Zeile %d ist nicht zu lesen.' % (n + 1))
        d, g, m = {}, [], []
        for a, v in woerter:
            (g if a == 'G' else m if a == 'M' else d.setdefault(a, [])).append(v)
        fremd = [x for x in g if x not in G] or [x for x in m if x not in M]
        if fremd:
            raise ValueError('Dieses Programm benutzt einen Befehl, den ich nicht kenne (Zeile %d).' % (n + 1))
        eins = {a: v[-1] for a, v in d.items()}
        if 28 in g or 30 in m:
            break
        if 5 in m or 493.2 in m or 6 in m or 321 in m:
            start = n if start is None else start          # (what belongs to a change of the bit begins with the spindle's stop)
        if 6 in m or 321 in m:
            bit, laser = (int(eins['T']) if 6 in m else 8888), 321 in m
            w.append((start, n, bit))
            p.update(X=None, Y=None, Z=None)
        if 322 in m:
            laser = False
        if 3 in m:
            spindel = True
        if 5 in m:
            spindel = False
        s, f = eins.get('S', s), eins.get('F', f)
        modus = next((int(x) for x in reversed(g) if x in (0, 1)), modus)
        if 4 in g or 491 in m or 493.2 in m or not any(a in d for a in 'XYZA'):
            continue
        start = None
        alt = dict(p)
        p.update({a: eins[a] for a in 'XYZA' if a in eins})
        weg = math.sqrt(sum((p[a] - alt[a]) ** 2 for a in 'XYZ' if p[a] is not None and alt[a] is not None))
        t += weg / (EIL if modus == 0 else max(f, 1) / 60)
        b.append((n, modus, p['X'], p['Y'], p['Z'], p['A'], f, s, bit, laser, spindel, t))
    return dict(z=zeilen, b=b, w=w)


def _abstand(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    q = dx * dx + dy * dy
    u = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / q)) if q else 0
    return math.hypot(ax + u * dx - px, ay + u * dy - py)


def _platz(b, w, zeile):
    """which move it is taken up after -> (its number, what kind of place)"""
    h = max((i for i, x in enumerate(b) if x[0] <= zeile), default=-1)
    if h < 0:
        raise ValueError('Der Job hatte noch nicht angefangen. Starte ihn einfach neu.')
    ab = max((x[1] for x in w if x[1] <= b[h][0]), default=-1)
    erst = next(i for i, x in enumerate(b) if x[0] > ab)          # (the first move with this bit)
    if b[h][9]:
        i = next((i for i in range(h, erst - 1, -1) if b[i][1] == 0), None)
        return (i, 'laser') if i is not None and None not in b[i][2:5] else (None, 'anfang')
    i, s, mm = h, 0, 0
    while i > erst and (s < ZURUECK_S or mm < ZURUECK_MM):
        if b[i][1] == 1:
            s, mm = s + b[i][11] - b[i - 1][11], mm + math.dist([q or 0 for q in b[i][2:5]], [q or 0 for q in b[i - 1][2:5]])
        i -= 1
    if i <= erst or None in b[i][2:5]:
        return None, 'anfang'
    hoch = _hoch(b)
    j = i
    while j > erst and b[i][11] - b[j][11] < ABGEHOBEN_S:
        if b[j][1] == 0 and None not in b[j][2:5] and b[j][4] >= hoch - .001:
            return j, 'abgehoben'
        j -= 1
    return i, 'mitte'


def stelle(b, zeile, x, y, z=None):
    """the line it really stood at: the mill tells its line only now and then, and late; its place it tells always -> line (from 1). The nearest piece of the way round the line it told; of two alike the later one,
    as long as it is no more than a few minutes on"""
    # (z None: seen from above only. The mill followed the measured height of the board, and the program does not know it)
    h, best = max((i for i, q in enumerate(b) if q[0] <= zeile - 1), default=0), None
    for i in range(max(1, h - 400), min(len(b), h + 6000)):
        p, q = b[i - 1], b[i]
        if None in p[2:5] or None in q[2:5] or i > h and q[11] - b[h][11] > 420:
            continue
        v, w = ([q[k] - p[k] for k in (2, 3, 4)], [c - p[k] for c, k in ((x, 2), (y, 3), (z, 4))]) if z is not None else ([q[k] - p[k] for k in (2, 3)], [c - p[k] for c, k in ((x, 2), (y, 3))])
        l = sum(c * c for c in v)
        u = max(0, min(1, sum(c * d for c, d in zip(v, w)) / l)) if l else 0
        a = math.sqrt(sum((d - u * c) ** 2 for c, d in zip(v, w)))
        if a < .6 and (best is None or a < best[0] - .02 or a < best[0] + .02 and abs(i - h) < abs(best[1] - h)):
            best = (a, i)
    return b[best[1]][0] + 1 if best else zeile


def _hoch(b):
    return max(x[4] for x in b if x[4] is not None)


def _zahl(v):
    return ('%.6f' % v).rstrip('0').rstrip('.') if abs(v) > 5e-7 else '0'


def _deckt(b, x, y, z, d):
    """do these moves make the place the probe comes down on, and what its ball could touch round it?"""
    wege = [(p, q) for p, q in zip(b, b[1:]) if q[1] == 1 and p[4] is not None and abs(p[4] - z) < .02 and abs(q[4] - z) < .02]
    ring = [(x, y)] + [(x + KUGEL * math.cos(i * math.pi / 4), y + KUGEL * math.sin(i * math.pi / 4)) for i in range(8)]
    return all(any(_abstand(*c, p[2], p[3], q[2], q[3]) < d / 2 for p, q in wege) for c in ring)


def _auffrischen(b, bis, bit, d, flaechen):
    """the passes of before that made these surfaces: [[moves that hang together]]"""
    aus = []
    for x, y, z in flaechen:
        if _deckt(b[bis:], x, y, z, d):          # (what is left to do makes it anyway)
            continue
        lauf = []
        for i in range(1, bis + 1):
            p, q = b[i - 1], b[i]
            if q[1] == 1 and q[8] == bit and None not in p[2:5] and abs(p[4] - z) < .02 and abs(q[4] - z) < .02 and p[5] == q[5] and _abstand(x, y, p[2], p[3], q[2], q[3]) < d / 2 + KUGEL:
                if lauf and lauf[-1][-1] == i - 1:
                    lauf[-1].append(i)
                else:
                    lauf.append([i])
        aus += [l for l in lauf if l not in aus]
    return sorted(aus)


def bauen(text, zeile, flaechen=(), d=None, titel='', wann=''):
    """zeile: the line (from 1) the mill was at. d: the bit's diameter, for the surfaces"""
    r = lies(text)
    b, w, z = r['b'], r['w'], r['z']
    if not b or not w:
        raise ValueError('In diesem Programm steht kein Fräser.')
    i, art = _platz(b, w, zeile - 1)
    hier = max((k for k, x in enumerate(w) if x[1] <= zeile - 1), default=0)
    wz, hoch = w[hier], _hoch(b)
    vor = [x for x in z[:w[0][0]] if WEG.sub('', x).strip()]
    if any(a in 'XYZA' for x in vor for a, _ in WORT.findall(WEG.sub('', x).upper())):
        raise ValueError('Dieses Programm fährt schon vor dem ersten Fräser. Das kann ich nicht in der Mitte anfangen.')
    erste = next(x[0] for x in b if x[0] > wz[1])
    satz, an = [], False          # (what belongs to the change of the bit. The spindle, and the wait for it, come below, when it stands over the place)
    for x in z[wz[0]:erste]:
        l = WEG.sub('', x).strip()
        an = bool(re.search(r'(?i)(?<!\w)M0*3(?![\d.])', l)) or an and bool(re.match(r'(?i)G0*4\b', l))
        if l and not an:
            satz.append(x)
    neu = ['(%s)' % re.sub(r'[()]', '', x) for x in (titel, 'Rest ab Zeile %d%s, gebaut von vibeFab' % (zeile, ', ' + wann if wann else '')) if x] + vor + ['']
    if i is None:          # (it had hardly begun with this bit: from its change on)
        if hier == 0:
            raise ValueError('Der Job hatte kaum angefangen. Starte ihn einfach neu.')
        neu += z[wz[0]:]
        ab, von, frisch = wz[0], next(k for k, x in enumerate(b) if x[0] > wz[1]), []
    else:
        x = b[i]
        n, m, X, Y, Z, A, F, S, bit, laser, spindel, _ = x
        achse4 = any(q[5] for q in b)
        dreh = lambda a: ['G0 A%s' % _zahl(a)] if achse4 else []
        neu += satz
        frisch = [] if laser or not flaechen else _auffrischen(b, i, bit, float(d or 0), flaechen)
        if laser:
            neu += dreh(A) + ['G0 X%s Y%s S0' % (_zahl(X), _zahl(Y)), 'G0 Z%s S0' % _zahl(Z)] + (['M3'] if spindel else [])
        else:
            unten = min([q[6] for p, q in zip(b, b[1:]) if q[1] == 1 and q[8] == bit and p[4] is not None and q[4] is not None and q[4] < p[4] - .5 and q[6] > 0] + [300])
            hin = lambda x, y, z: ['G0 X%s Y%s' % (_zahl(x), _zahl(y)), 'G0 Z%s' % _zahl(hoch)] + (['G1 Z%s F%s' % (_zahl(z), _zahl(unten))] if z < hoch - .001 else [])
            a = b[frisch[0][0] - 1] if frisch else x
            neu += dreh(a[5]) + ['G0 X%s Y%s' % (_zahl(a[2]), _zahl(a[3])), 'M3 S%s' % _zahl(S), 'G4 P2']
            for l in frisch:
                a = b[l[0] - 1]
                neu += dreh(a[5]) + hin(a[2], a[3], a[4]) + ['G1 X%s Y%s Z%s F%s' % (*map(_zahl, b[k][2:5]), _zahl(b[k][6])) for k in l] + ['G0 Z%s' % _zahl(hoch)]
            neu += dreh(A) + hin(X, Y, Z) + (['M5'] if not spindel else [])
        # (the way of moving and the speed the old lines count on: a bare "Y101.6" is a cut only after a G1)
        neu += ['G%d X%s Y%s Z%s%s%s' % (m, _zahl(X), _zahl(Y), _zahl(Z), ' F%s' % _zahl(F) if F and m == 1 else '', ' S0' if laser else '')]
        ab, von = n + 1, i + 1
        neu += z[ab:]
    ganz = b[-1][11] or 1
    return dict(text='\n'.join(neu) + '\n', ab=ab + 1, zeile=zeile, art=art, von=von, frisch=len(frisch), sek=round(ganz - (b[von - 1][11] if von else 0)), anteil=round((b[von - 1][11] if von else 0) / ganz, 4), bit=wz[2])


def pruefe(alt, neu, r, flaechen=(), d=None):
    """the proof: the end of the new program is the end of the old one, move by move with everything that holds during it; what comes before stays high above the work, or goes where this bit has been"""
    a, n = lies(alt), lies(neu)
    A, N, aus = a['b'], n['b'], []
    k = len(A) - r['von']
    if k < 0 or len(N) < k:
        return ['Das Restprogramm ist zu kurz.']
    ende = lambda x: (*x[1:6], x[6] if x[1] else 0, *x[7:11])          # (a speed for cutting means nothing on the way through the air)
    schlecht = next((i for i in range(k) if ende(A[r['von'] + i]) != ende(N[len(N) - k + i])), None)
    if schlecht is not None:
        aus.append('Nach dem Wiederanfang läuft es anders als das alte Programm (Zeile %d).' % (N[len(N) - k + schlecht][0] + 1))
    if [x.strip() for x in a['z'][A[-1][0]:]] != [x.strip() for x in n['z'][N[-1][0]:]]:
        aus.append('Das Ende ist ein anderes.')
    vorn, hoch, letzte = N[:len(N) - k], _hoch(A), None
    if r['von'] and vorn:
        x, y = A[r['von'] - 1], vorn[-1]
        if any(abs(p - q) > 1e-5 for p, q in zip(x[2:6], y[2:6])) or x[8:10] != y[8:10]:
            aus.append('Es fängt nicht dort an, wo der Fräser schon war.')
        war, wo = {}, lambda q: (round(q[2], 4), round(q[3], 4), round(q[5], 3))
        for i in range(1, r['von']):
            if None not in A[i][2:5] and A[i][8] == y[8]:
                war.setdefault(wo(A[i]), []).append(A[i][4])
        for q in vorn:
            if letzte and q[4] is not None and q[4] < hoch - .001 and not q[9]:
                tief = min(war.get(wo(q)) or [9e9])
                if q[4] < tief - .001 or q[1] == 0:
                    aus.append('Auf dem Weg zur Stelle wäre noch Holz im Weg (Zeile %d).' % (q[0] + 1))
                    break
                if (q[2], q[3]) != (letzte[2], letzte[3]) and letzte[4] < hoch - .001 and not any(abs(z - q[4]) < .02 for z in war[wo(q)]):
                    aus.append('Zwischen den Stellen führe es durch Holz (Zeile %d).' % (q[0] + 1))
                    break
            letzte = q
    for x, y, z in flaechen:
        if not _deckt(N, x, y, z, d):
            aus.append('Die Fläche zum Antasten bei X %s / Y %s wird nicht ganz überfahren.' % (_zahl(x), _zahl(y)))
    return aus

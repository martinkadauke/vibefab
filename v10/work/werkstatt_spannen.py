"""vibeFab: a milled part as a whole job, from the empty bed on. The milled part also needs its sacrificial board swapped, with the milling operations on the board and the workpiece that follow from it, and a fixture (here 3D printed, so single use) used besides the board. Producing that fixture, mounting it correctly on the board and placing the workpiece in it is part of the milling project.

The design draws the part in its device on one of the user's sacrificial boards (werkstatt_umfeld). From that:
  fest(...)          the device: its screws down into the bed, what of it rests on the board, the box of the part
  lagen(...)         every board available, and the bare bed, for this part: where the device goes on it (its screws need a thread of the bed under them), which holes are there, which have to be made, what speaks against it
  spannt(...)        the clamping of the design, on the board the plan has chosen (plan['auf'] = {platte, x, y}: how far the device has moved against the design): from it come the zero of the programs and the guide
  stand(...)         for the page of the plan: the board, the device and how far its printing is, the holes
  loecher(...)       the missing holes become the plan of that board (werkstatt_opferstueck), so they are checked and milled like every other hole in it
  zettel(...)        what the order takes along to the mill (einrichten.json: opferstueck, spannen), and vorher(...) what the user does there before the first job"""
import array
import base64
import copy
import math
import re
import sys

import cad_history as cad
import project_rules
import werkstatt_umfeld as UM

BETT = 'bett'
WEIT, SPIEL = 7.0, .9          # mm: a hole for M5, and how far its middle may lie beside the thread under it
FASST = (5.0, 10.5)          # mm of thread a screw takes in the bed (20 mm screws hold the L-angle with 10; longer ones could come out below)
LAENGEN = (10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 55, 60)
BETT_ECKE, BETT_FORM = (-15.0, -15.0), dict(form='platte', l=305.0, b=216.0, h=0)          # (the black bed, for the drawing)
REICHT = ((-12.97, 285.0), (-10.7, 199.3))          # (from anchor 1: the middle of the bit)
_merk = {}


def _huelle(p):
    p = sorted(set((round(x, 2), round(y, 2)) for x, y in p))
    def halb(l):
        h = []
        for q in l:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (q[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0]) <= 0:
                h.pop()
            h.append(q)
        return h[:-1]
    return [list(q) for q in halb(p) + halb(p[::-1])] if len(p) > 2 else [list(q) for q in p]


def _kurz(name):
    return str(name or '').split(' (')[0].strip()


# ---------------------------------------------------------------- the device, as the design has it
def fest(db, pid, rid, doc, key):
    k = (pid, rid, key)
    if k not in _merk:
        for alt in list(_merk)[:-60]:
            _merk.pop(alt, None)
        _merk[k] = _fest(db, doc, key)
    return _merk[k]


def _fest(db, doc, key):
    parts = doc['parts']
    op, x = UM._platte(doc)
    if not op or key not in parts:
        return None
    h = float((x.get('form') or {}).get('h') or 0)
    laser = {k for k, p in parts.items() if project_rules.role(p) == 'made' and UM.W.weg(p)[0] == 'laser'}
    alle = [k for k, p in parts.items() if p.get('mesh') and k != op and k not in laser]
    F = UM._rahmen(doc, [*alle, op])
    P = {k: [UM._in(F[op], q) for q in UM._netz(db, parts[k]['mesh'])[0]] for k in alle}
    if not P.get(key):
        return None
    lo, hi = UM._kasten(P[key])
    teile, schrauben, boden = [], [], []
    for k in alle:
        if k == key or not P[k]:
            continue
        a, b = UM._kasten(P[k])
        if a[0] > hi[0] + 60 or b[0] < lo[0] - 60 or a[1] > hi[1] + 60 or b[1] < lo[1] - 60:
            continue
        name = str((parts.get(parts[k].get('instanceOf')) or parts[k]).get('name') or parts[k].get('name') or k)
        if project_rules.role(parts[k]) == 'bought':
            m, l = re.search(r'\bM\s?(\d+(?:[.,]\d+)?)', name), re.search(r'[×x]\s*(\d+(?:[.,]\d+)?)', name)
            if m and l and a[2] < h - 1 < b[2]:          # (down through the board into the bed; the one that clamps lies above)
                schrauben.append(dict(x=round((a[0] + b[0]) / 2, 2), y=round((a[1] + b[1]) / 2, 2), m=float(m[1].replace(',', '.')), l=float(l[1].replace(',', '.')), unten=round(a[2], 2)))
        elif project_rules.role(parts[k]) == 'made':
            steht = [q[:2] for q in P[k] if q[2] < h + 1.5]
            boden += steht
            teile.append(dict(id=k, name=_kurz(name), weg=UM.W.weg(parts[k])[0], steht=bool(steht), gross=(b[0] - a[0]) * (b[1] - a[1])))
    if not boden:
        return None
    teile.sort(key=lambda t: -t['gross'])
    return dict(nr=x.get('nr') or '', h=h, ecke=list(x.get('ecke') or _ecke()), teile=teile, schrauben=sorted(schrauben, key=lambda s: (s['y'], s['x'])), huelle=_huelle(boden), teil=[lo[0], lo[1], hi[0] - lo[0], hi[1] - lo[1]], umriss=_huelle([q[:2] for q in P[key]]), dabei=[k for k in alle if k != key], unten=lo[2], hoch=hi[2])


def _ecke():
    import werkstatt_opferstueck as OP
    return OP.ECKE


def form(db, pid, key):
    """the device as a shape for the picture of the plan: each part's corners in 1/50 mm, from the front left corner of the milled part and up from its top. oben: the top of the board under it"""
    rid, doc = cad.rev(db, pid)
    f = fest(db, pid, rid, doc, key) if UM.umfeld(db, pid, rid, doc, key)['selbst'] else None
    if not f:
        return {}
    op, _ = UM._platte(doc)
    F, o, teile = UM._rahmen(doc, [*f['dabei'], op])[op], (f['teil'][0], f['teil'][1], f['hoch']), []
    for k in f['dabei']:
        v, d = UM._netz(db, doc['parts'][k]['mesh'])
        p = [UM._in(F, q) for q in v]
        if not d or len(d) > 60_000 or min(q[0] for q in p) > o[0] + f['teil'][2] + 120 or max(q[0] for q in p) < o[0] - 120:
            continue
        zahlen = array.array('h', (max(-32000, min(32000, round((p[i][n] - o[n]) * 50))) for t in d for i in t for n in range(3)))
        if sys.byteorder == 'big':
            zahlen.byteswap()
        c = str((doc['parts'][k].get('manufacturing') or {}).get('color') or doc['parts'][k].get('color') or '')
        teile.append(dict(farbe=c if re.fullmatch('#[0-9a-fA-F]{6}', c) else '#b9d9eb', p=base64.b64encode(zahlen.tobytes()).decode()))
    return dict(teile=teile, oben=round(f['h'] - f['hoch'], 2))


# ---------------------------------------------------------------- the boards
def _durch(x):
    """the holes that go through a board, from anchor 1 (a vibeFab-made one leaves a skin at the bottom, which is pushed out)"""
    f, (ex, ey) = x.get('form') or {}, x.get('ecke') or _ecke()
    q = (f.get('d') or 0) / 2 if f.get('form') in ('rund', 'rohr', 'stab') else 0
    return [(ex + q + m['x'], ey + q + m['y'], m['d']) for m in f.get('merkmale') or [] if m.get('art') == 'loch' and (m.get('d') or 0) >= 5.4 and (not m.get('tiefe') or m['tiefe'] >= (f.get('h') or 0) - 1.5)]


def gewinde():
    """where the bed has its threads, from anchor 1: the holes through the boards stand over them"""
    import werkstatt_opferstueck as OP
    out = []
    for x in OP.alle():
        for hx, hy, _ in _durch(x):
            if not any(math.hypot(hx - a, hy - b) < 2 for a, b in out):
                out.append((hx, hy))
    return out


def _umriss(x):
    f, (ex, ey) = x.get('form') or {}, x.get('ecke') or _ecke()
    if f.get('form') in ('rund', 'rohr', 'stab'):
        r = f['d'] / 2
        return [(ex + r + r * math.cos(w * math.pi / 32), ey + r + r * math.sin(w * math.pi / 32)) for w in range(64)]
    u = f.get('umriss') or []
    return [(ex + a, ey + b) for a, b in (u if len(u) > 2 else [(0, 0), (f['l'], 0), (f['l'], f['b']), (0, f['b'])])]


def _drin(q, u):
    x, y, an = q[0], q[1], False
    for (a, b), (c, d) in zip(u, u[1:] + u[:1]):
        if (b > y) != (d > y) and x < (c - a) * (y - b) / (d - b) + a:
            an = not an
    return an


def _ueber(q, u):
    """how far a point lies outside an outline (0: on it)"""
    if _drin(q, u):
        return 0.0
    best = 9e9
    for (a, b), (c, d) in zip(u, u[1:] + u[:1]):
        l = (c - a) ** 2 + (d - b) ** 2
        t = min(1, max(0, ((q[0] - a) * (c - a) + (q[1] - b) * (d - b)) / l)) if l else 0
        best = min(best, math.hypot(q[0] - a - t * (c - a), q[1] - b - t * (d - b)))
    return best


def _punkte(h):
    """an outline, and points on its edges every 5 mm: a notch in the board may lie between two corners"""
    out = []
    for (a, b), (c, d) in zip(h, h[1:] + h[:1]):
        n = max(1, int(math.hypot(c - a, d - b) // 5))
        out += [(a + (c - a) * i / n, b + (d - b) * i / n) for i in range(n)]
    return out


def _schraube(f, hoch):
    """the screw that holds the device on a board this thick -> dict(text, z, wort). None: it is held without screws"""
    if not f['schrauben']:
        return None
    s, n = f['schrauben'][0], len(f['schrauben'])
    k = s['unten'] + s['l'] - f['h'] + hoch          # (from the bed up to under its head)
    import werkstatt_bestand as B
    da = []
    for x in B.liste('kleinteil'):
        g = re.search(r'\bM\s?(\d+(?:[.,]\d+)?)\s*[×x]\s*(\d+(?:[.,]\d+)?)', '%s %s' % (x.get('name') or '', x.get('masse') or ''))
        if g and abs(float(g[1].replace(',', '.')) - s['m']) < .01 and re.search(r'schraube', str(x.get('name')), re.I):
            da.append((float(g[2].replace(',', '.')), x.get('menge') or 0))
    passt = [q for q in da if FASST[0] - .01 <= q[0] - k <= FASST[1] + .01]
    wort = lambda l: '%d × M%g × %g' % (n, s['m'], l)
    if passt:
        l, menge = min(passt, key=lambda q: abs(q[0] - k - 7))
        return dict(text=wort(l), z='gut' if menge >= n else 'geht', wort='' if menge >= n else 'nur %d da' % menge)
    l = s['l'] if FASST[0] - .01 <= s['l'] - k <= FASST[1] + .01 else next((q for q in LAENGEN if q - k >= FASST[0] - .01), None)
    return dict(text=wort(l), z='geht', wort='nicht im Bestand') if l and l - k <= FASST[1] + 1 else dict(text='%d × M%g' % (n, s['m']), z='schlecht', wort='keine Länge passt')


def _eine(f, x, s, gew, laser):
    """the device on one board (None: the bare bed), moved by s against the design -> what speaks for and against it"""
    import werkstatt_opferstueck as OP
    (ex, ey), (sx, sy) = f['ecke'], s
    h = [(a + ex + sx, b + ey + sy) for a, b in f['huelle']]
    t = [f['teil'][0] + ex + sx, f['teil'][1] + ey + sy, f['teil'][2], f['teil'][3]]
    g, loecher = [], []
    if x:
        u, ex2 = _umriss(x), x.get('ecke') or _ecke()
        weit = max(_ueber(q, u) for q in _punkte(h))
        if any(_drin(q, h) and _ueber(q, h) == 0 and min(_ueber(q, [p, r]) for p, r in zip(h, h[1:] + h[:1])) > 1 for q in u):          # (a corner of the board under the device: it hangs over a notch)
            weit = max(weit, 5)
        g.append(['gut', 'Groß genug'] if weit <= 1 else ['schlecht', 'Zu klein, %d mm fehlen' % math.ceil(weit)])
        durch = _durch(x)
        for b in f['schrauben']:
            bx, by = b['x'] + ex + sx, b['y'] + ey + sy
            loecher.append(dict(x=round(bx - ex2[0], 2), y=round(by - ex2[1], 2), da=any(math.hypot(bx - a, by - c) <= (d - b['m']) / 2 + .15 for a, c, d in durch)))
        weg = sum(not l['da'] for l in loecher)
        if loecher:
            g.append(['gut', 'Alle %d Löcher sind da' % len(loecher)] if not weg else ['geht', '%s' % ('Ein Loch fehlt' if weg == 1 else '%d Löcher fehlen' % weg)])
        stifte = sorted({q['name'] for q in OP._stifte(x) if q['name'] and _drin((q['x'], q['y']), h)})
        if stifte:
            g.append(['', 'Zieh Stifte aus ' + OP._und(stifte)])
    r = 3.0
    if not f.get('brett') and (t[0] - r < REICHT[0][0] or t[1] - r < REICHT[1][0] or t[0] + t[2] + r > REICHT[0][1] or t[1] + t[3] + r > REICHT[1][1]):
        g.append(['schlecht', 'Die Fräse kommt nicht überall hin'])
    xs, ys = [q[0] for q in h], [q[1] for q in h]
    w = OP._taster((min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)), laser)
    if w and w['z'] == 'schlecht':
        g.append(['schlecht', w['text']])
    ax, ay = (x.get('ecke') or _ecke()) if x else BETT_ECKE
    return dict(x=round(sx, 2), y=round(sy, 2), gruende=g, loecher=loecher, fehlt=sum(not l['da'] for l in loecher), bild=dict(huelle=[[round(a - ax, 1), round(b - ay, 1)] for a, b in h], umriss=[[round(a + ex + sx - ax, 1), round(b + ey + sy - ay, 1)] for a, b in f.get('umriss') or []], stueck=[round(t[0] - ax, 1), round(t[1] - ay, 1), round(t[2], 1), round(t[3], 1)],
                schrauben=[[round(b['x'] + ex + sx - ax, 1), round(b['y'] + ey + sy - ay, 1)] for b in f['schrauben']]))


def _platz(f, x, gew, laser):
    """the best place on this board: where the design has it, or one where every screw stands over a thread of the bed"""
    B0 = [(b['x'] + f['ecke'][0], b['y'] + f['ecke'][1]) for b in f['schrauben']]
    wo = [(0.0, 0.0)]
    for tx, ty in (gew if B0 else []):
        s = (tx - B0[0][0], ty - B0[0][1])
        if math.hypot(*s) > 1.5 and all(any(math.hypot(bx + s[0] - a, by + s[1] - b) <= SPIEL for a, b in gew) for bx, by in B0):
            wo.append(s)
    je = [_eine(f, x, s, gew, laser) for s in wo]
    return min(je, key=lambda e: (sum(q[0] == 'schlecht' for q in e['gruende']), e['fehlt'], math.hypot(e['x'], e['y'])))


def lagen(f, laser=False, auf=None):
    """every board available and the bare bed for this device, the best one first. auf: what the plan has chosen"""
    import werkstatt_opferstueck as OP
    import werkstatt_werkstueck as WS
    gew, aktiv, jetzt, out = gewinde(), OP.aktiv(), (auf or {}).get('platte') or f['nr'], []
    if jetzt is None:          # (a plain board: what lies on the mill now)
        jetzt = (aktiv.get('nr') or aktiv['id']) if aktiv else BETT
    for x in [q for q in OP.alle() if WS.da(q.get('form') or {}) and q.get('unter') != 'schraubstock'] + [None]:
        nr = (x.get('nr') or x['id']) if x else BETT
        mein, liegt = nr == jetzt, bool(aktiv and x and aktiv['id'] == x['id'] or not aktiv and not x)
        e = _eine(f, x, ((auf or {}).get('x') or 0, (auf or {}).get('y') or 0), gew, laser) if mein else _platz(f, x, gew, laser)
        s = _schraube(f, float(x['form']['h']) if x else 0.0)
        g = ([['gut', 'Liegt auf der Fräse']] if liegt else []) + e['gruende'] + ([[s['z'], ' '.join(q for q in (s['text'], s['wort']) if q)]] if s else [])
        z = next(q for q in ('schlecht', 'geht', 'gut') if any(r[0] == q for r in g) or q == 'gut')
        out.append(dict(e, platte=nr, id=x['id'] if x else '', nr=(x.get('nr') or '') if x else '', name=x['name'] if x else 'Schwarzes Bett', form=x['form'] if x else dict(BETT_FORM, merkmale=[dict(art='loch', x=round(a - BETT_ECKE[0], 1), y=round(b - BETT_ECKE[1], 1), d=5.0) for a, b in gew]), farbe=(x.get('farbe') or '') if x else '#2b2e33', liegt=liegt, gewaehlt=mein, schraube=s, gruende=g, z=z))
    out.sort(key=lambda q: (not q['gewaehlt'], ('gut', 'geht', 'schlecht').index(q['z']), q['fehlt'], not q['liegt']))
    return out


# ---------------------------------------------------------------- the clamping on the chosen board
def _brett(plan):
    """a part that is cut out of a board: the board itself lies there, its corner at the L-angle (anchor 1), without a device"""
    b = (plan or {}).get('brett') or {}
    if not b.get('L') or not b.get('B') or b.get('selbst'):
        return None
    L, B = float(b['L']), float(b['B'])
    return dict(nr=None if (plan or {}).get('unterlage') == 'platte' else BETT, h=0.0, ecke=[0.0, 0.0], teile=[], schrauben=[], huelle=[[0, 0], [L, 0], [L, B], [0, B]], teil=[0, 0, L, B], brett=True)


def waehle(db, pid, rid, doc, key, platte, plan):
    """what goes into the plan when a board is picked: {platte, x, y, name}; {} for the one the design stands on"""
    f = fest(db, pid, rid, doc, key) if UM.umfeld(db, pid, rid, doc, key)['selbst'] else _brett(plan)
    if not f:
        raise ValueError('Zu diesem Teil kennt der Entwurf keine Aufspannung.')
    e = next((q for q in lagen(f) if q['platte'] == platte), None)
    if not e:
        raise LookupError('Dieses Opferstück gibt es nicht mehr.')
    schlecht = next((g[1] for g in e['gruende'] if g[0] == 'schlecht'), '')
    if schlecht:
        raise ValueError('Das geht hier nicht: %s.' % schlecht)
    return {} if platte == f['nr'] and not f.get('brett') else dict(platte=platte, x=e['x'], y=e['y'], name=e['name'] if platte == BETT else e['nr'] or e['name'])


def spannt(db, pid, rid, doc, key, s, auf):
    """the clamping (werkstatt_umfeld) on the board the plan has chosen: the zero of the programs moves with the device"""
    if not s or not auf:
        return s
    f = fest(db, pid, rid, doc, key)
    if not f:
        return s
    e = next((q for q in lagen(f, auf=auf) if q['gewaehlt']), None)
    if not e:
        raise LookupError('Das gewählte Opferstück gibt es nicht mehr. Wähl ein anderes.')
    wo = 'dem Bett' if e['platte'] == BETT else e['nr'] or e['name']
    n = [t for t in (s.get('notizen') or {}).get('halter') or [] if not re.search(r'\bOP\d+\b', t)]          # (what is said there of the holes of another board)
    if e['loecher']:
        n.append('Die Schrauben gehen in %s durch die Löcher bei %s (von der Ecke vorn links).' % (wo, ', '.join('%s/%s' % tuple(('%.1f' % v).replace('.', ',') for v in (l['x'], l['y'])) for l in e['loecher'])))
    if e['schraube']:
        n.append('Schrauben für diese Unterlage: %s.' % e['schraube']['text'])
    out = copy.deepcopy(s)
    out.update(x=round(s['x'] + e['x'], 2), y=round(s['y'] + e['y'], 2), platte=wo, notizen=dict((s.get('notizen') or {}), halter=n))
    return out


# ---------------------------------------------------------------- for the page
def stand(db, pid, key, plan):
    """None: the plan is not there yet, or the design says nothing of how the part is held"""
    rid, doc = cad.rev(db, pid)
    um = UM.umfeld(db, pid, rid, doc, key)
    f = fest(db, pid, rid, doc, key) if um['selbst'] else _brett(plan)
    if not f:
        return None
    l = lagen(f, bool(um['gravuren']), (plan or {}).get('auf'))
    e = next((q for q in l if q['gewaehlt']), l[0])
    return dict(platten=l, platte=e, teile=_teile(db, pid, f), halter=f['teile'][0]['name'] if f['teile'] else '', brett=bool(f.get('brett')), fest=dict(huelle=f['huelle'], teil=f['teil'], ecke=f['ecke'], umriss=f.get('umriss') or []), notizen=(um['spannt'] or {}).get('notizen') or {}, vorhaben=_vorhaben(e))


def _teile(db, pid, f):
    """what of the device has to be made, and how far that is (werkstatt_wege says it: offen, bereit, geladen, laeuft, gemacht)"""
    if not f['teile']:
        return []
    import werkstatt_wege as W
    try:
        je = {k: g for g in W.stand(db, pid)['teile'] for k in g['ids']}
    except (OSError, ValueError, KeyError, LookupError) as e:
        print('spannen teile %s: %s: %s' % (pid, type(e).__name__, str(e)[:160]), flush=True)
        je = {}
    out = []
    for t in f['teile']:          # (the user's word that it is there counts as much as the printer's)
        g = je.get(t['id']) or {}
        s = g.get('stand') or {}
        out.append(dict(id=t['id'], name=t['name'], weg=t['weg'], stufe='gemacht' if g.get('fertig') else s.get('stufe') or 'offen', prozent=s.get('prozent'), datei=(g.get('druck') or {}).get('datei') or '', material=g.get('material') or ''))
    return out


def _vorhaben(e):
    """are the missing holes planned for this board already, or an order at the mill?"""
    if not e['id'] or not e['fehlt']:
        return None
    import werkstatt_bestand as B
    x = B.finde(e['id'])
    offen = [l for l in e['loecher'] if not l['da']]
    if not all(any(math.hypot(l['x'] - q['x'], l['y'] - q['y']) < .3 and q['d'] >= 5.4 for q in ((x.get('vorhaben') or {}).get('schritte') or {}).get('loecher') or []) for l in offen):
        return None
    j = next((g for g in reversed(x.get('jobs') or []) if g.get('plan') == x['vorhaben'].get('v')), None)
    return dict(mappe=j['mappe'] if j else '')


def loecher(db, pid, key, plan):
    """the holes the device needs in the chosen board go into that board's plan, beside what stands there; it is reckoned at once -> its id"""
    import werkstatt_bestand as B
    import werkstatt_opferstueck as OP
    s = stand(db, pid, key, plan)
    e = s and s['platte']
    if not e or not e['id'] or not e['fehlt']:
        raise ValueError('Hier fehlen keine Löcher.')
    if not _vorhaben(e):
        x = B.finde(e['id'])
        p = copy.deepcopy((x.get('vorhaben') or {}).get('schritte') or dict(begradigen=False, loecher=[], marken=[], namen=False))
        d, h = WEIT, float(x['form']['h'])
        neu = [dict(x=l['x'], y=l['y'], d=d, tiefe=h, text='') for l in e['loecher'] if not l['da']]
        p['loecher'] = [q for q in p['loecher'] if not any(math.hypot(q['x'] - l['x'], q['y'] - l['y']) < 1 for l in neu)] + neu
        r = db.execute('SELECT name FROM project WHERE id=?', (pid,)).fetchone()
        OP._setze(e['id'], p, fuer=(x.get('vorhaben') or {}).get('fuer') or dict(mappe='', titel=str(r[0]) if r else ''), sagt='', frage='', antworten=[])
        OP._lauf(e['id'], 'rechnet', lambda: OP._rechnen(e['id']))
    return e['id']


# ---------------------------------------------------------------- at the mill
def zettel(db, pid, key, plan):
    """for einrichten.json of the order: which board it is reckoned for, and the device with where it goes"""
    s = stand(db, pid, key, plan)
    if not s:
        return {}
    e, f = s['platte'], s['fest']
    if s['brett']:
        return dict(opferstueck=e['platte']) if (plan or {}).get('auf') else {}
    return dict(opferstueck=e['platte'], spannen=dict(pid=pid, teil=key, halter=s['halter'], teile=[t['name'] for t in s['teile']], ids=[t['id'] for t in s['teile']], schraube=(e['schraube'] or {}).get('text') or '', loecher=[[l['x'], l['y']] for l in e['loecher']],
                                                      notizen=s['notizen'], huelle=[[round(a + f['ecke'][0] + e['x'], 2), round(b + f['ecke'][1] + e['y'], 2)] for a, b in f['huelle']], umriss=[[round(a + f['ecke'][0] + e['x'], 2), round(b + f['ecke'][1] + e['y'], 2)] for a, b in f['umriss']],
                                                      stueck=[round(f['teil'][0] + f['ecke'][0] + e['x'], 2), round(f['teil'][1] + f['ecke'][1] + e['y'], 2), round(f['teil'][2], 2), round(f['teil'][3], 2)]))


def _zettel(mid):
    import werkstatt_opferstueck as OP
    d = OP._einrichten(mid) or {}
    return d.get('opferstueck') or '', d.get('spannen') or {}


def _platte(nr):
    import werkstatt_bestand as B
    try:
        return B.finde(nr) if nr and nr != BETT else None
    except LookupError:
        return None


def falsch(mid):
    """the order is reckoned for one board and another one lies on the mill -> dict(titel, text, hilfe) or None"""
    import werkstatt_opferstueck as OP
    nr, _ = _zettel(mid)
    if not nr:
        return None
    a = OP.aktiv()
    liegt = (a.get('nr') or a['id']) if a else BETT
    if liegt == nr:
        return None
    x, was = _platte(nr), {BETT: 'das schwarze Bett'}
    return dict(titel='Anderes Opferstück', text='Gerechnet für %s, auf der Fräse liegt %s.' % (was.get(nr) or nr, was.get(liegt) or liegt), hilfe=[dict(was='platte', id=x['id'], text='Zu %s' % nr)] if x else [])


def vorher(m, datei):
    """what the user does before the first job of an order with a device: [] as soon as one has run (it stays clamped)"""
    nr, s = _zettel(m['id'])
    if not s or any((j.get('gefraest') or {}).get('zeit') for j in m.get('jobs') or []):
        return []
    wo = 'das schwarze Bett' if nr == BETT else nr
    return ['Schraub die Spannhilfe auf %s%s' % (wo, ': ' + s['schraube'] if s.get('schraube') else ''), 'Leg das Werkstück ein und spann es fest']


def karte(mid):
    """for the order's page: the device and its place on the board, with the picture"""
    nr, s = _zettel(mid)
    if not s:
        return None
    x = _platte(nr)
    ax, ay = (x.get('ecke') or _ecke()) if x else BETT_ECKE
    lege = lambda q: [round(q[0] - ax, 1), round(q[1] - ay, 1)]
    e0 = s.get('stueck') or [0, 0, 0, 0]
    return dict(halter=s.get('halter') or 'Spannhilfe', schraube=s.get('schraube') or '', platte=dict(nr=nr if x else '', name=x['name'] if x else 'Schwarzes Bett', form=x['form'] if x else BETT_FORM, farbe=(x.get('farbe') or '') if x else '#2b2e33'), pid=s.get('pid') or '', ids=s.get('ids') or [], notizen=s.get('notizen') or {},
                bild=dict(huelle=[lege(q) for q in s.get('huelle') or []], umriss=[lege(q) for q in s.get('umriss') or []], stueck=[*lege(e0), *e0[2:]], schrauben=[list(q) for q in s.get('loecher') or []]))

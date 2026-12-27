"""vibeFab: how a project's parts lie on the printer's bed, worked out by itself (runs in the CAD environment: numpy, scipy, shapely; asked by werkstatt_druckfertig.py).

Finished 3D objects made in projects are to be sliced automatically, to the best of our knowledge.

  in   one JSON on stdin: {bett: [x, y, z], vorn, ordner, teile: [{id, datei, m | null, gruppe, duese, turm}], fest: [...]}; datei: the triangles as float32 (n × 9), in the part's own frame
  out  one JSON on stdout: {teile: {id: {m, gr, boden, luft, stuetz, vom_bett, zu, wackelt, volumen}}, betten: [{gruppe, teile: [[id, x, y], ...], turm}], zu_gross: [id, ...]}

How a part lies: as its design says, unless another side is far better (the same sums as on the slicer's page, vibe-slicer.js: kosten). Where it needs support is looked at more
closely than there: a surface that hangs is a bridge when both ends of it rest on something not too far apart (the top of a bore, a nut's slot, a pocket's ceiling), and a bridge
is printed freely. Support in a bore cannot be taken out again, so that is the point of all this.
How the parts lie on the bed: rows, the deepest behind, in the middle of the bed with room to its edge; what does not fit goes to a bed of its own (vibe-slicer.js: ordne, lege)."""
import json
import math
import sys
from pathlib import Path

import numpy as np

STEIL = -.766          # (flatter than 40°: shown as hanging, as on the page)
HAENGT = -math.cos(math.radians(35))          # (flatter than 35°: it needs something below)
BRUECKE, KRAGEN = 25.0, 1.2          # (mm) as far a line of plastic hangs between two ends; as far it may stand out from one
LUFT, RAND, TURM = 8.0, 10.0, 42.0


def lies(datei):
    v = np.fromfile(datei, dtype='<f4').reshape(-1, 3, 3).astype(float)
    e1, e2 = v[:, 1] - v[:, 0], v[:, 2] - v[:, 0]
    n = np.cross(e1, e2)
    l = np.linalg.norm(n, axis=1)
    gut = l > 1e-9
    v, n, l = v[gut], n[gut], l[gut]
    return dict(v=v, n=n / l[:, None], a=l / 2, gesamt=float(l.sum() / 2), vol=float(abs(np.einsum('ij,ij->i', v[:, 0], np.cross(v[:, 1], v[:, 2])).sum() / 6)))


def lage(g, m):
    m = np.asarray(m, float).reshape(3, 3)
    p = g['v'] @ m.T
    lo, hi = p.reshape(-1, 3).min(0), p.reshape(-1, 3).max(0)
    nz, zm = g['n'] @ m[2], p[:, :, 2].max(1) - lo[2]
    flach = nz <= STEIL
    return dict(m=m, gr=hi - lo, lo=lo, boden=float(g['a'][flach & (zm < .06)].sum()), luft=float(g['a'][flach & (zm > .3)].sum()))


def kosten(g, l):
    gr = l['gr']
    return 3 * l['luft'] / g['gesamt'] + .35 * gr[2] / max(gr) - .8 * min(1, l['boden'] / max(1, gr[0] * gr[1])) + (1 if l['boden'] < 25 else 0)


def nach_unten(n):
    """the shortest turn that points n down"""
    x, y, z = np.asarray(n, float) / np.linalg.norm(n)
    c = -z
    if c > .999999:
        return np.eye(3)
    if c < -.999999:
        return np.diag([1., -1., -1.])
    s = math.hypot(x, y)
    ux, uy, t = -y / s, x / s, 1 - c
    return np.array([[c + ux * ux * t, ux * uy * t, uy * s], [ux * uy * t, c + uy * uy * t, -ux * s], [-uy * s, ux * s, c]])


def beste(g, bett):
    k = np.round(g['n'] * 40).astype(int)
    _, wer, art = np.unique(k, axis=0, return_index=True, return_inverse=True)
    f = np.bincount(art.ravel(), weights=g['a'])
    kand = [g['n'][wer[i]] for i in np.argsort(-f)[:18]] + [np.array(q, float) for q in ((0, 0, -1), (0, 0, 1), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0))]
    best = None
    for n in kand:
        l = lage(g, nach_unten(n))
        if not passt(l['gr'], bett):
            continue
        w = kosten(g, l)
        if best is None or w < best[0] - 1e-6:
            best = (w, l)
    return best[1] if best else None


def passt(gr, bett):
    return gr[2] <= bett[2] and gr[0] <= bett[0] - 2 and gr[1] <= bett[1] - 2


# ---------------------------------------------------------------- what hangs in the air, and whether it needs a support
def haengt(g, l):
    """-> dict(stuetz: mm² that need a support, vom_bett: how much of that has nothing but the bed below, zu: the support would sit where nobody gets it out)"""
    import shapely
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    p = g['v'] @ l['m'].T - np.array([0, 0, l['lo'][2]])
    nz = g['n'] @ l['m'][2]
    h = np.flatnonzero((nz < HAENGT) & (p[:, :, 2].min(1) > .3))
    if not len(h):
        return dict(stuetz=0., vom_bett=1., zu=False)
    if len(p) > 400_000:
        return dict(stuetz=l['luft'], vom_bett=0., zu=False)
    _, ecke = np.unique(np.round(p.reshape(-1, 3), 3), axis=0, return_inverse=True)
    ecke = ecke.reshape(-1, 3)
    kanten = np.sort(np.concatenate([ecke[:, [0, 1]], ecke[:, [1, 2]], ecke[:, [2, 0]]]), axis=1)
    _, kante = np.unique(kanten, axis=0, return_inverse=True)
    kante = kante.ravel()
    f = np.tile(np.arange(len(p)), 3)          # (the triangle of each edge, and its third corner)
    dritte = np.concatenate([p[:, 2], p[:, 0], p[:, 1]])
    ab, bis = np.concatenate([p[:, 0], p[:, 1], p[:, 2]]), np.concatenate([p[:, 1], p[:, 2], p[:, 0]])
    ist = np.zeros(len(p), bool)
    ist[h] = True
    # pieces of hanging surface: triangles that share an edge
    o = np.argsort(kante, kind='stable')
    k2, f2 = kante[o], f[o]
    paar = np.flatnonzero(k2[1:] == k2[:-1])
    a, b = f2[paar], f2[paar + 1]
    gut = ist[a] & ist[b]
    _, teil = connected_components(coo_matrix((np.ones(gut.sum()), (a[gut], b[gut])), shape=(len(p), len(p))), directed=False)
    nachbar = np.full(len(f), -1)          # (for every edge the one that lies on its other side)
    nachbar[o[paar]], nachbar[o[paar + 1]] = o[paar + 1], o[paar]
    noetig, bett, offen, zu = 0., 0., 0., False
    for t in np.unique(teil[h]):
        s = h[teil[h] == t]
        flaeche = float((g['a'][s] * -nz[s]).sum())          # (seen from below)
        if flaeche < 2:
            continue
        drin = np.zeros(len(p), bool)
        drin[s] = True
        r = np.flatnonzero(drin[f])
        r = r[(nachbar[r] < 0) | ~drin[f[np.maximum(nachbar[r], 0)]]]          # (its rim)
        n = nachbar[r]
        z = (ab[r, 2] + bis[r, 2]) / 2
        haelt = (n >= 0) & (dritte[np.maximum(n, 0), 2] < z - 1e-3)          # (from here a wall goes down: this side rests on something)
        halt = shapely.multilinestrings([shapely.linestrings(np.stack([ab[r[haelt], :2], bis[r[haelt], :2]], 1))]) if haelt.any() else None
        halt = halt[0] if halt is not None else None
        gebiet = shapely.union_all(shapely.buffer(shapely.polygons(p[s][:, :, :2]), .004))
        frei = 1. if halt is None else 1 - _ueberbrueckt(gebiet, halt)
        if frei * flaeche < 3:
            continue
        noetig += frei * flaeche
        q = _punkte(gebiet, 60)
        unten, eng = _darunter(p, g['n'] @ l['m'].T, q, float(p[s][:, :, 2].min()))
        offen += len(q)
        bett += unten
        zu = zu or eng
    return dict(stuetz=round(noetig, 1), vom_bett=round(bett / offen, 2) if offen else 1., zu=bool(zu))


def _ueberbrueckt(gebiet, halt):
    """how much of a hanging surface the printer spans by itself, in the best of twelve directions"""
    import shapely
    from shapely import affinity
    m, best = gebiet.centroid, 0.
    for w in range(0, 180, 15):
        g2, h2 = affinity.rotate(gebiet, -w, origin=m), affinity.rotate(halt, -w, origin=m)
        x0, y0, x1, y1 = g2.bounds
        n = max(5, min(60, int((y1 - y0) / .4)))
        ys = y0 + (np.arange(n) + .5) * (y1 - y0) / n
        teile = shapely.get_parts(shapely.intersection(shapely.linestrings([[(x0 - 1, y), (x1 + 1, y)] for y in ys]), g2))
        teile = shapely.get_parts(teile)
        teile = teile[shapely.length(teile) > .02]
        if not len(teile):
            continue
        lang = shapely.length(teile)
        a = shapely.distance(shapely.get_point(teile, 0), h2) < .3
        b = shapely.distance(shapely.get_point(teile, -1), h2) < .3
        gut = (a & b & (lang <= BRUECKE)) | ((a | b) & (lang <= KRAGEN))
        best = max(best, float(lang[gut].sum() / lang.sum()))
        if best > .985:
            return 1.
    return best


def _punkte(gebiet, n):
    import shapely
    x0, y0, x1, y1 = gebiet.bounds
    s = max(.3, math.sqrt(max(gebiet.area, .5) / n))
    xs, ys = np.meshgrid(np.arange(x0 + s / 2, x1 + s / 2, s), np.arange(y0 + s / 2, y1 + s / 2, s))
    q = np.stack([xs.ravel(), ys.ravel()], 1)
    q = q[shapely.contains_xy(gebiet, q[:, 0], q[:, 1])][:4 * n]
    return q if len(q) else np.array([list(gebiet.representative_point().coords[0])])


def _darunter(p, n, q, z):
    """(how many of these points have only the bed below them, True when a support standing there is shut in on all sides)"""
    a, b, c = p[:, 0], p[:, 1], p[:, 2]
    oben = (n[:, 2] > .02) & (p[:, :, 2].min(1) < z - .2)
    a2, b2, c2 = a[oben, :2], b[oben, :2], c[oben, :2]
    d = (b2[:, 0] - a2[:, 0]) * (c2[:, 1] - a2[:, 1]) - (b2[:, 1] - a2[:, 1]) * (c2[:, 0] - a2[:, 0])
    bett, innen = 0, []
    for x in q:
        u = ((x[0] - a2[:, 0]) * (c2[:, 1] - a2[:, 1]) - (x[1] - a2[:, 1]) * (c2[:, 0] - a2[:, 0])) / np.where(d == 0, 1, d)
        v = ((b2[:, 0] - a2[:, 0]) * (x[1] - a2[:, 1]) - (b2[:, 1] - a2[:, 1]) * (x[0] - a2[:, 0])) / np.where(d == 0, 1, d)
        t = (u >= 0) & (v >= 0) & (u + v <= 1) & (d != 0)
        zz = (a[oben, 2] + u * (b[oben, 2] - a[oben, 2]) + v * (c[oben, 2] - a[oben, 2]))[t]
        zz = zz[zz < z - .2]
        if len(zz):
            innen.append((x[0], x[1], (zz.max() + z) / 2))
        else:
            bett += 1
    eng = bool(innen) and all(_eingeschlossen(p, np.array(o)) for o in innen[::max(1, len(innen) // 6)][:6])
    return bett, eng


def _eingeschlossen(p, o):
    e1, e2 = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
    s = o - p[:, 0]
    q = np.cross(s, e1)
    for w in range(0, 360, 20):          # (is there a way out to any side?)
        d = np.array([math.cos(math.radians(w)), math.sin(math.radians(w)), 0.])
        h = np.cross(d, e2)
        a = (e1 * h).sum(1)
        k = np.where(np.abs(a) < 1e-12, np.nan, 1 / np.where(np.abs(a) < 1e-12, 1, a))
        u, v, t = k * (s * h).sum(1), k * (q @ d), k * (e2 * q).sum(1)
        if not np.any((u >= 0) & (v >= 0) & (u + v <= 1) & (t > 1e-6)):
            return False
    return True


# ---------------------------------------------------------------- the beds
def ordne(liste, bett, vorn, form, luft, turmda):
    """-> ([[piece, x, y]], wipe block) on one bed with room to its edge, or None"""
    l = [(t, t['gr'][0], t['gr'][1]) for t in liste] + ([(None, TURM, TURM)] if turmda else [])
    l.sort(key=lambda q: (-q[2], -q[1]))
    links = RECHTS_AB if any(t['duese'] == 2 for t in liste) else 0
    frei = (bett[0] - links - 2 * RAND, bett[1] - vorn - 14)
    breit = min(frei[0], max(max(q[1] for q in l), math.sqrt(sum((q[1] + luft) * (q[2] + luft) for q in l) * form)))
    reihen = []
    for q in l:
        z = reihen[-1] if reihen else None
        if not z or z['w'] + luft + q[1] > breit + .01:
            z = dict(w=-luft, h=0, l=[])
            reihen.append(z)
        z['w'] += luft + q[1]
        z['h'] = max(z['h'], q[2])
        z['l'].append(q)
    hoch = sum(z['h'] + luft for z in reihen) - luft
    if hoch > frei[1] or max(z['w'] for z in reihen) > frei[0]:
        return None
    aus, turm, y = [], None, vorn + 4 + (frei[1] - hoch) / 2
    for z in reihen:
        x = links + RAND + (frei[0] - z['w']) / 2
        for t, w, h in z['l']:
            if t is None:
                turm = dict(x=round(x + w / 2, 2), y=round(y + z['h'] / 2, 2))
            else:
                aus.append([t, round(x + w / 2, 3), round(y + z['h'] / 2, 3)])
            x += w + luft
        y += z['h'] + luft
    return aus, turm


def lege(liste, bett, vorn, luft=6):
    """one bed filled from the front to the back, closer than ordne does -> (what lies on it, what is left)"""
    links = RECHTS_AB if any(t['duese'] == 2 for t in liste) else 0
    br, ho = bett[0] - links - 4, bett[1] - vorn - 4
    x = y = tief = 0.
    s, rest = [], []
    for t in liste:
        w, h = t['gr'][0], t['gr'][1]
        nx, ny, nt = x, y, tief
        if nx and nx + w > br:
            nx, ny, nt = 0., ny + nt + luft, 0.
        if (ny + h > ho or w > br) and s:
            rest.append(t)
            continue
        s.append([t, nx + w / 2, ny + h / 2])
        x, y, tief = nx + w + luft, ny, max(nt, h)
    mx, my = max(q[1] + q[0]['gr'][0] / 2 for q in s), max(q[2] + q[0]['gr'][1] / 2 for q in s)
    vx = max(links, links + (bett[0] - links - mx) / 2)
    vy = (bett[1] - my) / 2 if my > ho else vorn + (bett[1] - vorn - my) / 2
    return [[t, round(a + vx, 3), round(b + vy, 3)] for t, a, b in s], rest


RECHTS_AB = 21          # (mm: how far to the left the right nozzle does not reach; main() takes this printer's)
ANORD = ((1.1, 8), (1.1, 18), (2.6, 8), (.42, 8), (1.8, 14), (.6, 14))


def betten(liste, bett, vorn, weit=0):
    """weit: at least so far apart (their supports had come into each other)"""
    turmda = len({t['fil'] for t in liste}) > 1
    for form, luft in ANORD:
        o = ordne(liste, bett, vorn, form, max(luft, weit), turmda)
        if o:
            return [o]
    if turmda:          # (the wipe block leaves no room: every filament its own bed)
        return [b for f in dict.fromkeys(t['fil'] for t in liste) for b in betten([t for t in liste if t['fil'] == f], bett, vorn, weit)]
    out, rest = [], sorted(liste, key=lambda t: (-t['gr'][1], -t['gr'][0]))
    while rest:
        s, rest = lege(rest, bett, vorn, max(6, weit))
        eng = ordne([q[0] for q in s], bett, vorn, 1.1, max(8, weit), False)          # (the last one is often half empty: then in the middle)
        out.append(eng or (s, None))
    return out


def in_der_ecke(o, ecke):
    """does something lie in the corner at the front left that has to stay free on some printers?"""
    return any(x - t['gr'][0] / 2 < ecke[0] and y - t['gr'][1] / 2 < ecke[1] for l, _ in o for t, x, y in l)


def main():
    global RECHTS_AB
    ein = json.load(sys.stdin)
    ecke, zweite = ein.get('ecke') or (0, 0), ein.get('zweite') or {}
    RECHTS_AB = math.ceil((zweite.get('x') or [20.5])[0])
    bett, vorn, ordner = [float(x) for x in ein['bett']], float(ein['vorn']), Path(ein['ordner'])
    netze, fertig, teile, zu_gross, gruppen = {}, {}, {}, [], {}
    for t in ein['teile']:
        k = (t['datei'], json.dumps(t.get('m')), bool(t.get('fest')))
        if k not in fertig:
            g = netze.get(t['datei']) or netze.setdefault(t['datei'], lies(ordner / t['datei']))
            l = lage(g, t['m']) if t.get('m') else None
            if l is None or not passt(l['gr'], bett) or not t.get('fest'):          # (fest: laid by hand, so it stays)
                b = beste(g, bett)
                if b is not None and (l is None or not passt(l['gr'], bett) or kosten(g, b) < kosten(g, l) - .3):
                    l = b
            if l is not None and not passt(l['gr'], bett):          # (across the corners there is more room)
                c = math.sqrt(.5)
                q = lage(g, np.array([[c, -c, 0], [c, c, 0], [0, 0, 1]]) @ l['m'])
                l = q if passt(q['gr'], bett) else None
            if l is not None:
                l.update(haengt(g, l), volumen=g['vol'])
                l['wackelt'] = bool(l['boden'] < 60 or l['gr'][2] > 5 * math.sqrt(max(1, l['boden'])))
            fertig[k] = l
        l = fertig[k]
        if l is None or (t.get('duese') == 2 and l['gr'][2] > (zweite.get('hoehe') or 256)):
            zu_gross.append(t['id'])
            continue
        teile[t['id']] = dict(m=[round(float(x), 7) for x in l['m'].ravel()], gr=[round(float(x), 2) for x in l['gr']], boden=round(l['boden'], 1), luft=round(l['luft'], 1), stuetz=l['stuetz'], vom_bett=l['vom_bett'], zu=l['zu'],
                              wackelt=l['wackelt'], volumen=round(l['volumen'], 1))
        gruppen.setdefault(t['gruppe'], []).append(dict(id=t['id'], gr=[float(x) for x in l['gr']], duese=t.get('duese') or 1, fil=t.get('fil') or ''))
    out = []
    for g, l in gruppen.items():
        b = betten(l, bett, vorn, float(ein.get('weit') or 0))
        if in_der_ecke(b, ecke):          # (further back; what is too big for that stays as it was)
            c = betten(l, bett, max(vorn, ecke[1]), float(ein.get('weit') or 0))
            b = b if in_der_ecke(c, ecke) else c
        out += [dict(gruppe=g, teile=[[t['id'], x, y] for t, x, y in o], turm=turm) for o, turm in b]
    json.dump(dict(teile=teile, betten=out, zu_gross=zu_gross), sys.stdout)


if __name__ == '__main__':
    main()

"""vibeFab: the shapes of an inlay work, one for every job at the mill. Runs in the CAD environment (numpy, shapely), asked by werkstatt_einlage.py:

    python einlage_form.py auftrag.json aus

auftrag.json   {werkstueck: {v, f}, einlagen: [{key, v, f, guss, farbe}], dick: how thick the board is, 0 when unknown}, all where the design has them
aus/form.json  {ok, hoch, gross: [L, B, H], stufen: [{teile, hoch, ml, je, wand, vorher}], dick}      aus/stufe1.stl ... the last one is the finished thing, cut out

A pocket is milled, a colour is poured into it and hardens standing a little proud; then all of it is milled flat and the next pocket goes into what is hard now. So job by job
  the first     flat field, the pockets of the first pour
  every next    flat again a bit lower, the pockets of the next pour
  the last      flat at its final height, cut out of the board
Everything lies as it does on the mill: the side with the colours up, the front left corner of the finished thing at 0, its underside at 0."""
import json
import struct
import sys
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import Polygon
from shapely.geometry.polygon import orient

FASSUNG = '8228f42ccb788e61d8b5befaf3396409510b3873'          # (which shapes come out of this. A new one whenever they change, else never: every plan that was made for the old ones is made again. test_einlage.py looks after it)
PLAN = .3          # (mm) so much lower lies the field after every pour: the film and the dome of the resin are gone then, and whatever the board has moved while it hardened
RAND = 3.0         # (mm) the field reaches that far over the outline: every bit gets round its corners, and less than the cut-out takes away later
UEBER = 1.0        # (mm) so far the resin may stand proud
NAH = 2.0          # (mm) two colours closer together than that are not poured on the same day: a drop that runs over would be in the wrong one
UM = 6.0           # (mm) and so far beside its pocket it may have run
TASTE = .02        # (mm) what lies so close to its highest point is the top of a colour, and that is its outline: thin webs on the pocket's floor, drawn only to hold letters together, are none of it
ACHSEN = {'+Z': np.eye(3), '-Z': np.diag([1.0, -1.0, -1.0]), '+X': np.array([[0, 0, -1], [0, 1, 0], [1, 0, 0]], float), '-X': np.array([[0, 0, 1], [0, 1, 0], [-1, 0, 0]], float),
          '+Y': np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], float), '-Y': np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], float)}          # (this side of the design comes up)


class Nicht(Exception):
    pass


def dreiecke(q, A, ecke):
    """the triangles of a shape as they lie on the mill"""
    return (np.asarray(q['v'], float) @ A.T - ecke)[np.asarray(q['f'], int)]


def grundriss(t):
    """triangles seen from above -> the area they cover"""
    a = t[:, :, :2]
    d = np.abs((a[:, 1, 0] - a[:, 0, 0]) * (a[:, 2, 1] - a[:, 0, 1]) - (a[:, 1, 1] - a[:, 0, 1]) * (a[:, 2, 0] - a[:, 0, 0]))
    a = a[d > 1e-9]
    if not len(a):
        return Polygon()
    ringe = shapely.polygons(np.concatenate([a, a[:, :1]], axis=1))
    return shapely.union_all(shapely.set_precision(ringe, 1e-5), grid_size=1e-5).buffer(.002).buffer(-.002)          # (hair cracks between two triangles are none)


def ecken(g):
    """an area -> [[outer ring, hole, ...], ...]"""
    return [[[[round(x, 3), round(y, 3)] for x, y in r.coords[:-1]] for r in (q.exterior, *q.interiors)] for q in getattr(g, 'geoms', [g]) if q.geom_type == 'Polygon' and q.area > .05]


def saeule(g, bis):
    """an area standing on the board, up to a height -> its triangles"""
    out = []
    for q in getattr(g, 'geoms', [g]):
        if q.geom_type != 'Polygon' or q.area < 1e-4:
            continue
        for d in shapely.constrained_delaunay_triangles(q).geoms:
            a, b, c = np.asarray(orient(d, 1.0).exterior.coords)[:3, :2]
            out += [[(*a, bis), (*b, bis), (*c, bis)], [(*a, 0), (*c, 0), (*b, 0)]]
        o = orient(q, 1.0)
        for r in (o.exterior, *o.interiors):
            for a, b in zip(r.coords[:-1], r.coords[1:]):
                out += [[(*a[:2], 0), (*b[:2], 0), (*b[:2], bis)], [(*a[:2], 0), (*b[:2], bis), (*a[:2], bis)]]
    return np.array(out, float).reshape(-1, 3, 3)


def stl(t, weg):
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
    n /= np.maximum(np.linalg.norm(n, axis=1), 1e-12)[:, None]
    d = np.zeros(len(t), dtype=[('n', '<3f4'), ('t', '<9f4'), ('a', '<u2')])
    d['n'], d['t'] = n, t.reshape(-1, 9)
    Path(weg).write_bytes(b'\0' * 80 + struct.pack('<I', len(t)) + d.tobytes())


def richtung(w, einlagen):
    """the side of the workpiece all the colours lie open on, and have wood under them"""
    gut = []
    for name, A in ACHSEN.items():
        a = np.asarray(w['v'], float) @ A.T
        oben, unten = a[:, 2].max(), a[:, 2].min()
        if all(abs((np.asarray(e['v'], float) @ A.T)[:, 2].max() - oben) < .35 and (np.asarray(e['v'], float) @ A.T)[:, 2].min() > unten + .5 for e in einlagen):
            gut.append(name)
    if len(gut) != 1:
        raise Nicht('die Einlagen liegen auf keiner Seite offen')
    return gut[0]


def reihe(l):
    """what is poured when -> [[numbers], ...]. What lies in another one comes after it. All of one colour goes in on one day, however close together (every letter may be a part of its own); every colour has its own day, the bigger
    one first, unless the design says otherwise (guss). Two colours on the same day only when they are far enough apart for a drop that runs over"""
    darin = lambda i, j: l[j]['boden'] > l[i]['boden'] + .2 and l[i]['ganz'].buffer(.5).intersects(l[j]['um'])          # (j lies in i)
    flaeche = {}
    for q in l:
        flaeche[q['farbe']] = flaeche.get(q['farbe'], 0) + q['um'].area
    out, rest = [], list(range(len(l)))
    while rest:
        frei = [j for j in rest if not any(darin(i, j) for i in rest if i != j)] or rest          # (nothing it lies in is still to come)
        j = min(frei, key=lambda i: (l[i]['guss'] or 99, round(l[i]['boden'], 1), -flaeche[l[i]['farbe']], l[i]['farbe'], i))
        tag = [i for i in frei if l[i]['farbe'] == l[j]['farbe'] and l[i]['guss'] == l[j]['guss']]
        for i in frei:          # (another colour on the same day, when the design wants it and there is room between them)
            if i not in tag and l[j]['guss'] and l[i]['guss'] == l[j]['guss'] and all(l[i]['farbe'] == l[k]['farbe'] or l[i]['um'].distance(l[k]['um']) >= NAH for k in [*tag, *(k for k in frei if l[k]['farbe'] == l[i]['farbe'])]):
                tag.append(i)
        tag = [i for i in tag if all(l[i]['farbe'] == l[k]['farbe'] or l[i]['um'].distance(l[k]['um']) >= NAH for k in tag)] or [j]
        out.append(sorted(tag))
        rest = [i for i in rest if i not in tag]
    return out


def machen(a, aus):
    seite = richtung(a['werkstueck'], a['einlagen'])
    A = ACHSEN[seite]
    v = np.asarray(a['werkstueck']['v'], float) @ A.T
    ecke = v.min(0)
    werk = dreiecke(a['werkstueck'], A, ecke)
    (x1, y1, H), l = werk.reshape(-1, 3).max(0), []
    for e in a['einlagen']:
        t = dreiecke(e, A, ecke)
        z0, z1 = t[:, :, 2].min(), t[:, :, 2].max()
        um = grundriss(t[t[:, :, 2].min(1) > z1 - TASTE])
        if um.is_empty:
            raise Nicht('eine Einlage ist oben nicht eben')
        l.append(dict(key=e['key'], guss=int(e.get('guss') or 0), farbe=str(e.get('farbe') or e['key']), boden=float(z0), um=um, ganz=grundriss(t), t=t))
    # (a colour with others let into it is poured over the whole of its place first: letters of wood standing in it would show as a hair of wood at every edge)
    for q in l:
        drin = [o['um'].intersection(q['ganz']) for o in l if o is not q and o['boden'] > q['boden'] + .2]
        q['tasche'] = shapely.union_all([q['um'], *drin]).buffer(.03).buffer(-.03) if drin else q['um']
    if len(l) > 1 and any(q['um'].area < .5 for q in l):
        raise Nicht('eine Einlage ist winzig')
    stufen = reihe(l)
    n = len(stufen)
    aussen = shapely.union_all([Polygon(r[0]) for r in ecken(shapely.union_all([grundriss(werk), *(q['um'] for q in l)]))])
    feld = aussen.buffer(RAND)          # (round outer corners, wide enough for every bit)
    tiefer, da = PLAN, float(a.get('dick') or 0)          # (a board of 20 mm for a piece of 19: then a little less each time, rather than a board nobody sells)
    if da and .12 <= (da - .2 - H) / n < PLAN:
        tiefer = (da - .2 - H) / n
    hoch = lambda k: H + tiefer * (n - k)          # (k: 0 for the first job, n for the last)
    out, vorher = [], None
    # (a colour that is cut into another one, or a hair into the wood beside it, needs its pocket there too: what is taken away is always the outline of the colour itself, down to its own floor)
    for k in range(n + 1):
        z = round(hoch(k), 2)          # (hundredths: a height of thirds is no height for a mill)
        if k < n:
            rest, m = feld, []
            for j in stufen[k]:
                m.append(saeule(l[j]['tasche'], l[j]['boden']))
                rest = rest.difference(l[j]['tasche'])
            m = np.concatenate([saeule(rest, z), *m])
        else:
            m = np.concatenate([werk, *[q['t'] for q in l]])
        stl(m, aus / ('stufe%d.stl' % (k + 1)))
        nass = shapely.union_all([l[j]['tasche'] for j in stufen[k]]) if k < n else None
        je = {l[j]['key']: round(l[j]['tasche'].area * (z - l[j]['boden']) / 1000, 3) for j in stufen[k]} if k < n else {}          # (ml: what each of them holds, up to the field)
        wand = round(sum(l[j]['tasche'].area + l[j]['tasche'].length * (z - l[j]['boden']) for j in stufen[k]) / 100, 1) if k < n else 0          # (cm²: floor and walls, to be sealed first)
        out.append(dict(teile=[l[j]['key'] for j in stufen[k]] if k < n else [], hoch=round(z, 3), ml=round(sum(je.values()), 2), je=je, wand=wand,
                        tief=round(z - min(l[j]['boden'] for j in stufen[k]), 2) if k < n else 0, vorher=vorher))
        if nass is not None:
            rund = nass.buffer(UM, quad_segs=4).simplify(.2).intersection(feld)
            vorher = dict(hoch=round(z, 3), ueber=UEBER, feld=ecken(feld.difference(rund).simplify(.03)), nass=ecken(rund))
    return dict(ok=True, seite=seite, gross=[round(float(v), 3) for v in (x1, y1, H)], rand=RAND, dick=round(round(hoch(0), 2) + .2, 2), stufen=out)


if __name__ == '__main__':
    aus = Path(sys.argv[2])
    aus.mkdir(parents=True, exist_ok=True)
    try:
        e = machen(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')), aus)
    except Nicht as x:
        e = dict(ok=False, grund=str(x))
    (aus / 'form.json').write_text(json.dumps(e, ensure_ascii=False), encoding='utf-8')

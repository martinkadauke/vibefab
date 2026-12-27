"""vibeFab: a workpiece from the stock as CAD (werkstatt_werkstueck.py), with every hole and cut-out it already has. Runs in the CAD environment:
    python werkstueck_cad.py <form.json> <output dir>
form.json: {name, material, form: {form: platte|rund|rohr|stab, l, b, h, d, wand, umriss: [[x, y], …], merkmale: [{art, seite, x, y, d, l, b, tiefe, winkel, ecke, zug}]}}
(zug: the outline of an art "kontur" as lines and arcs, kontur.py: what an earlier job has cut out of the board)
Zero is the front left lower corner of a board (the centre below for round pieces), X to the right, Y to the back, Z up. Writes werkstueck.step,
werkstueck.stl, teil_0.ply and netze.json (what the photo scene reads) and masse.json."""
import json
import math
import sys
from pathlib import Path

import cadquery as cq
import numpy as np
import trimesh

# ---- the shape. These lines run a second time as the script of a part in a project (werkstatt_werkstueck.skript): only cq and math, no names with underscores in front
LUFT = 1.0


def flaeche(f, seite):
    """a side as (origin, direction x, direction y, inward, depth of the piece there): a hole's x and y count from the side's lower left as one looks at it"""
    L, B, H = f['l'], f['b'], f['h']
    return {'oben': ((0, 0, H), (1, 0, 0), (0, 1, 0), (0, 0, -1), H), 'unten': ((0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 0, 1), H), 'vorn': ((0, 0, 0), (1, 0, 0), (0, 0, 1), (0, 1, 0), B),
            'hinten': ((0, B, 0), (1, 0, 0), (0, 0, 1), (0, -1, 0), B), 'links': ((0, 0, 0), (0, 1, 0), (0, 0, 1), (1, 0, 0), L), 'rechts': ((L, 0, 0), (0, 1, 0), (0, 0, 1), (-1, 0, 0), L)}[seite]


def ebene(o, ex, tief):
    return cq.Plane(origin=o, xDir=ex, normal=tief)


def werkzeug(f, m):
    """what a feature takes away"""
    rund = f['form'] in ('rund', 'rohr', 'stab')
    if rund:          # (round pieces: seen from above, zero in the centre)
        o, ex, ey, tief, ganz = (0, 0, f['h']), (1, 0, 0), (0, 1, 0), (0, 0, -1), f['h']
    else:
        o, ex, ey, tief, ganz = flaeche(f, m.get('seite') or 'oben')
    t = m.get('tiefe') or 0
    durch = t <= 0 or t >= ganz
    lang = ganz + 2 * LUFT if durch else t + LUFT
    punkt = lambda x, y, z=-LUFT: tuple(o[i] + ex[i] * x + ey[i] * y + tief[i] * z for i in range(3))
    art, x, y = m['art'], m.get('x') or 0, m.get('y') or 0
    if art == 'loch':
        return cq.Workplane(ebene(punkt(x, y), ex, tief)).circle(m['d'] / 2).extrude(lang)
    if art == 'langloch':
        w = math.radians(m.get('winkel') or 0)
        r = tuple(ex[i] * math.cos(w) + ey[i] * math.sin(w) for i in range(3))
        return cq.Workplane(ebene(punkt(x, y), r, tief)).slot2D(max(m['l'], m['d'] + .01), m['d']).extrude(lang)
    if art == 'kontur':          # (each corner with the b of what runs on from it: 0 a line, else an arc of the angle 4 * atan(b), to the left when b > 0)
        quer = (tief[1] * ex[2] - tief[2] * ex[1], tief[2] * ex[0] - tief[0] * ex[2], tief[0] * ex[1] - tief[1] * ex[0])
        s = 1 if sum(quer[i] * ey[i] for i in range(3)) > 0 else -1          # (seen from inside the wood y may run the other way, and with it every arc)
        z = [(p[0], p[1] * s, (p[2] if len(p) > 2 else 0) * s) for p in m['zug']]
        w = cq.Workplane(ebene(punkt(0, 0), ex, tief)).moveTo(z[0][0], z[0][1])
        for i in range(len(z)):
            p, q = z[i], z[(i + 1) % len(z)]
            if abs(p[2]) < 1e-7:
                if i < len(z) - 1:
                    w = w.lineTo(q[0], q[1])
            else:
                w = w.threePointArc(((p[0] + q[0]) / 2 + (q[1] - p[1]) * p[2] / 2, (p[1] + q[1]) / 2 - (q[0] - p[0]) * p[2] / 2), (q[0], q[1]))
        return w.close().extrude(lang)
    if art in ('ausschnitt', 'nut'):          # (x, y: its lower left corner)
        return cq.Workplane(ebene(punkt(x + m['l'] / 2, y + m['b'] / 2), ex, tief)).rect(m['l'], m['b']).extrude(lang)
    return None


def ecke(f, e):
    return (f['l'] if e[1] == 'r' else 0, f['b'] if e[0] == 'h' else 0)


def bauen(f):
    if f['form'] in ('rund', 'rohr', 'stab'):
        k = cq.Workplane('XY').circle(f['d'] / 2).extrude(f['h'])
        if f['form'] == 'rohr' and f.get('wand'):
            k = k.cut(cq.Workplane('XY').circle(max(.1, f['d'] / 2 - f['wand'])).extrude(f['h']))
    elif len(f.get('umriss') or []) >= 3:
        k = cq.Workplane('XY').polyline([tuple(p) for p in f['umriss']]).close().extrude(f['h'])
    else:
        k = cq.Workplane('XY').box(f['l'], f['b'], f['h'], centered=False)
    offen, gleich = [], {}
    if f['form'] not in ('rund', 'rohr', 'stab'):          # (holes of one size on one side in one cut: a spoil board has seventy of them)
        for m in f.get('merkmale') or []:
            if m['art'] == 'loch' and m.get('d'):
                gleich.setdefault((m.get('seite') or 'oben', m['d'], m.get('tiefe') or 0), []).append((m.get('x') or 0, m.get('y') or 0))
        for (seite, d, t), punkte in gleich.items():
            o, ex, ey, tief, ganz = flaeche(f, seite)
            lang = ganz + 2 * LUFT if t <= 0 or t >= ganz else t + LUFT
            quer = (tief[1] * ex[2] - tief[2] * ex[1], tief[2] * ex[0] - tief[0] * ex[2], tief[0] * ex[1] - tief[1] * ex[0])
            z = sum(quer[i] * ey[i] for i in range(3))          # (seen from inside the wood, one of the two directions runs the other way)
            try:
                k = k.cut(cq.Workplane(ebene(tuple(o[i] - tief[i] * LUFT for i in range(3)), ex, tief)).pushPoints([(x, y * z) for x, y in punkte]).circle(d / 2).extrude(lang))
            except Exception as e:
                offen.append('%d Löcher: %s' % (len(punkte), str(e)[:80]))
    for m in f.get('merkmale') or []:
        if gleich and m['art'] == 'loch':
            continue
        try:
            if m['art'] in ('ecke_rund', 'ecke_schraeg'):
                x, y = ecke(f, m.get('ecke') or 'vl')
                r = m.get('d') or m.get('l') or 0
                if m['art'] == 'ecke_rund':          # (d: the radius of the rounded corner)
                    k = k.edges(cq.selectors.NearestToPointSelector((x, y, f['h'] / 2))).fillet(min(r, min(f['l'], f['b']) / 2 - .01))
                else:
                    k = k.edges(cq.selectors.NearestToPointSelector((x, y, f['h'] / 2))).chamfer(min(r, min(f['l'], f['b']) / 2 - .01))
            elif m['art'] == 'kante_rund':
                k = k.faces('>Z').edges().fillet(min(m.get('d') or 1, f['h'] / 2 - .01))
            elif m['art'] == 'kante_schraeg':
                k = k.faces('>Z').edges().chamfer(min(m.get('d') or 1, f['h'] / 2 - .01))
            else:
                w = werkzeug(f, m)
                if w is not None:
                    k = k.cut(w)
        except Exception as e:          # (one feature that cannot be cut does not cost the whole piece: it is named)
            offen.append('%s: %s' % (m.get('art'), str(e)[:80]))
    return k, offen


# ---- end of the shape
def main(ein, aus):
    d, aus = json.loads(Path(ein).read_text(encoding='utf-8')), Path(aus)
    aus.mkdir(parents=True, exist_ok=True)
    f = d['form']
    k, offen = bauen(f)
    fest = k.val()
    cq.exporters.export(k, str(aus / 'werkstueck.step'))
    v, t = fest.tessellate(.05, .2)
    netz = trimesh.Trimesh(np.array([p.toTuple() for p in v]), np.array(t), process=False)
    netz.export(aus / 'werkstueck.stl')
    netz.export(aus / 'teil_0.ply')
    box = fest.BoundingBox()
    masse = [round(box.xlen, 1), round(box.ylen, 1), round(box.zlen, 1)]
    (aus / 'netze.json').write_text(json.dumps(dict(teile=[dict(datei='teil_0.ply', name=d.get('name') or 'Werkstück', rund=False, masse=masse, dreiecke=len(t))], material=d.get('material') or '',
                                                    titel=d.get('name') or ''), ensure_ascii=False), encoding='utf-8')
    (aus / 'masse.json').write_text(json.dumps(dict(masse=masse, volumen_cm3=round(fest.Volume() / 1000, 1), offen=offen), ensure_ascii=False), encoding='utf-8')
    print(json.dumps(dict(masse=masse, offen=offen)))


if __name__ == '__main__':
    main(*sys.argv[1:3])

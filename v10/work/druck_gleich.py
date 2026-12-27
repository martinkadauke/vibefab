"""vibeFab: does the file for the X2D print the same thing as the old one did? Both are read back from their own paths, layer by layer, and laid upon each other. Runs in the CAD environment (numpy, shapely):

  druck_gleich.py < {"alt": {"datei", "platte"}, "neu": {"datei", "platte"}, "dreh": 0|1}
  -> {"gleich": bool, "grund": "" or a sentence, "hoehe": [old, new] mm, "volumen": %, "neben": % (what lies more than FERN beside the other, on average), "schlimmste": %, "lagen": how many were compared, "material": % more or less in walls, floors and filling, "stuetzen": [old, new] % of the part}

Files made for the A1 are converted for the X2D deterministically. No file goes out unchecked, and nobody has to look at them."""
import json
import sys
import zipfile

import archiv_bahnen as B
import numpy as np
import shapely
from shapely.affinity import rotate, translate

FERN = .25          # (mm) nearer than this is the same: the seam, the rounding of the paths
VOLUMEN, NEBEN, SCHLIMMSTE, HOCH, MATERIAL = 2.5, 1.0, 4.0, .35, 15.0
FLECK, SAUM = 1.0, .03          # (mm²: a speck in one layer; mm: so much wider or narrower may a line come out. A grid of single lines is all edge, e.g. gratings, and would otherwise count as 5 % "another shape")
STICH = 24          # so many heights are laid upon each other


def mengen(a):
    """(what the part itself takes, what its supports take, {filament: what the part takes of it}, what its filling takes), in mm of filament"""
    teil = stuetze = fuell = 0.0
    stehe, stuetzt, je, wz, art = False, False, {}, 0, b''
    with zipfile.ZipFile(a['datei']) as z, z.open('Metadata/plate_%d.gcode' % a['platte']) as f:
        for l in f:
            if l[:2] == b'; ' and l.startswith(b'; FEATURE:'):
                art = l[11:].strip()
                stuetzt = art.startswith(b'Support')
                stehe = not stuetzt and not art.startswith(B.KEIN_TEIL)
            elif (stehe or stuetzt) and l[:2] in (b'G1', b'G2', b'G3'):
                i = l.find(b' E')
                if i > 0 and l[i + 2:i + 3] != b'-' and (b'X' in l or b'Y' in l):
                    try:
                        e = float(l[i + 2:].split(None, 1)[0].split(b';')[0])
                    except (ValueError, IndexError):
                        continue
                    if stuetzt:
                        stuetze += e
                    else:
                        teil += e
                        je[wz] = je.get(wz, 0) + e
                        if art == b'Sparse infill':
                            fuell += e
            elif l[:1] in b' M' and B.WECHSEL.match(l) and int(B.WECHSEL.match(l)[1]) < 32:
                wz = int(B.WECHSEL.match(l)[1])
            elif l[:1] == b'T' and l[1:2].isdigit():
                n = int(l[1:].split(None, 1)[0].split(b';')[0])
                wz = n if n < 32 else wz
    return teil, stuetze, je, fuell


def stapel(a):
    """[(underside, upper side, outline of everything that belongs to the part)] of a print file"""
    with zipfile.ZipFile(a['datei']) as z:
        l = B.lies(z, a['platte'])
    out = {}          # (printed one object after the other, a height comes several times: what lies there together is the layer)
    for x in l:
        out.setdefault((round(x['z'] - x['h'], 3), round(x['z'], 3)), []).extend(B.umriss(t, .02) for t in x['teile'].values() if t['ketten'] or t.get('striche'))
    out = [(u, o, sum(x.area for x in g), B.vereint(g)) for (u, o), g in sorted(out.items()) if g]
    a['doppelt'] = 100 * (sum((o - u) * f for u, o, f, _ in out) / max(1e-9, sum((o - u) * g.area for u, o, _, g in out)) - 1)          # (%: things that stood in each other were printed twice there)
    return [(u, o, g) for u, o, _, g in out]


def vergleiche(alt, neu, dreh=0, putz=0.0, gerueckt=False):
    """putz: how far the walls tremble on purpose (B.rau): so much more may lie beside each other, both ways"""
    if not alt or not neu:
        return dict(gleich=False, grund='In einer der beiden Dateien ist kein Teil.')
    if dreh:
        alt = [(u, o, rotate(g, 90, origin=(0, 0))) for u, o, g in alt]
    h = [max(o for _, o, g in s if not g.is_empty) for s in (alt, neu)]
    hat = lambda s, z: any(u - 1e-6 <= z < o + 1e-6 for u, o, _ in s)          # (a layer without any outline, drawn by hand in the old file, says nothing about the shape)
    v = [sum((o - u) * g.area for u, o, g in s if hat(t, (u + o) / 2)) for s, t in ((alt, neu), (neu, alt))]
    # (the first layer is made smaller against its foot, a brim may hang on it: they are laid upon each other by what stands above it)
    oben = [shapely.total_bounds([g for u, o, g in s if u > .15] or [g for _, _, g in s]) for s in (alt, neu)]
    weg = ((oben[1][0] + oben[1][2] - oben[0][0] - oben[0][2]) / 2, (oben[1][1] + oben[1][3] - oben[0][1] - oben[0][3]) / 2)
    hier = lambda s, z: next((g for u, o, g in s if u - 1e-6 <= z < o + 1e-6), None)
    # (compared are layers that lie at the same height in both: on a slope another one is another outline)
    mitten = [(u + o) / 2 for u, o, g in alt if u > .15]
    da = [z for z in mitten if any(u - 1e-6 <= z < o + 1e-6 and abs((u + o) / 2 - z) < .03 for u, o, _ in neu)] or mitten
    werte = []
    for z in [da[round(i)] for i in np.linspace(0, len(da) - 1, min(STICH, len(da)))]:
        a, b = hier(alt, z), hier(neu, z)
        a = a if a is not None else shapely.Polygon()
        b = b if b is not None else shapely.Polygon()
        a = translate(a, *weg)
        gross = max(a.area, b.area)
        if gross > .5:
            werte.append(100 * max(0.0, a.difference(b.buffer(FERN + 2 * putz)).area + b.difference(a.buffer(FERN + 2 * putz)).area - FLECK) / gross)
    vol, neben, schlimm = 100 * (v[1] - v[0]) / max(v[0], 1e-9), float(np.mean(werte)) if werte else 0.0, max(werte, default=0.0)
    saum = min(6.0, 100 * SAUM * sum((o - u) * g.length for u, o, g in alt) / max(1e-9, sum((o - u) * g.area for u, o, g in alt)))
    grund = 'Die Höhe stimmt nicht: %s statt %s mm.' % tuple(('%.1f' % x).replace('.', ',') for x in h[::-1]) if abs(h[0] - h[1]) > HOCH else 'Die Form weicht vom alten Druck ab.' if gerueckt and abs(vol) > 1 + saum or not gerueckt and (neben > NEBEN or schlimm > SCHLIMMSTE or abs(vol) > VOLUMEN * (2 if putz else 1) + saum) else ''
    return dict(gleich=not grund, grund=grund, hoehe=[round(x, 2) for x in h], volumen=round(vol, 2), saum=round(saum, 2), neben=round(neben, 2), schlimmste=round(schlimm, 2), lagen=len(werte))


def raum(a):
    """{filament: what of the thing's space it fills, mm³}: out of the outlines. What is purged into the filling of the thing itself changes the masses and no colour one can see"""
    with zipfile.ZipFile(a['datei']) as z:
        l = B.lies(z, a['platte'])
    je = {}
    for x in l:
        for (_, wz), t in x['teile'].items():
            if t['ketten'] or t.get('striche'):
                je[wz] = je.get(wz, 0) + x['h'] * B.umriss(t, .02).area
    return je


def farben(f0, f1):
    """has each filament as much to do as then? (in which slot it is does not matter)"""
    a, b = (sorted((x for x in f.values() if x > 60), reverse=True) for f in (f0, f1))          # (mm: a fifth of a gram is a speck)
    return len(a) == len(b) and all(abs(p - q) < max(120, .3 * p) for p, q in zip(a, b))


def alles(a):
    if not a.get('neu'):          # (only: what did the old one do?)
        t, s, _, f = mengen(a['alt'])
        return dict(stuetzen=round(100 * s / max(t, 1e-9), 2), fuellung=round(100 * f / max(t, 1e-9), 1))
    with zipfile.ZipFile(a['alt']['datei']) as z:
        putz = B.rau(z)
    out = vergleiche(stapel(a['alt']), stapel(a['neu']), a.get('dreh') or 0, putz, bool(a.get('gerueckt')))
    (t0, s0, f0, i0), (t1, s1, f1, i1) = mengen(a['alt']), mengen(a['neu'])
    saum = 4 * out.get('saum', 0)
    t0, i0 = t0 / (1 + a['alt'].get('doppelt', 0) / 100), i0 / (1 + a['alt'].get('doppelt', 0) / 100)
    out.update(farben=[sorted((round(v / 335, 2) for v in f.values()), reverse=True) for f in (f0, f1)], material=round(100 * (t1 - t0) / max(t0, 1e-9), 1), stuetzen=[round(100 * s / max(t, 1e-9), 1) for t, s in ((t0, s0), (t1, s1))], fuellung=[round(i0 / 335, 2), round(i1 / 335, 2)])
    if out['gleich']:
        g = 'Damals mit Stützen gedruckt, die neue Datei hätte keine.' if out['stuetzen'][0] > 2 and out['stuetzen'][1] < .2 else 'Wände oder Füllung weichen vom alten Druck ab.' if abs(out['material']) > MATERIAL + saum else 'Die Farben sind anders verteilt.' if not farben(f0, f1) and not farben(raum(a['alt']), raum(a['neu'])) else ''
        out.update(gleich=not g, grund=g)
    return out


if __name__ == '__main__':
    print(json.dumps(alles(json.load(sys.stdin)), ensure_ascii=False))

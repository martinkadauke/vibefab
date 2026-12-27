"""vibeFab: the shape of a print from its paths alone. This lets the user switch the filament of an old print and re-slice it on the fly, even when its file only held the paths. The shape was missing in many archived prints, so only the very same file could be printed again.

The outermost line of every layer runs half its width inside the shape's edge: moved out by that half, the lines of a layer give back the very outline the slicer had cut there. The layers stand on each other as slabs, equal ones
as one. Cut again with the same layers, the planes run through the middle of the same slabs: the same outlines come out. Runs in the CAD environment (numpy, shapely, manifold3d), called by archiv_netz.py."""
import json
import math
import re
import zipfile

import numpy as np
import shapely
from shapely.geometry import LineString, MultiPoint, Polygon
from shapely.ops import unary_union

AUSSEN, UEBER = b'Outer wall', b'Overhang wall'
KEIN_TEIL = (b'Support', b'Support interface', b'Support transition', b'Prime tower', b'Brim', b'Skirt', b'Custom', b'Ironing', b'Undefined')
GLEICH = .02          # (mm) two layers whose outlines differ by less than this are one slab
ZAHL = re.compile(rb'([XYZEIJ])(-?\d*\.?\d+)')
WECHSEL = re.compile(rb'\s*M620 S(\d+)A')          # (indented in what the X2D begins with)
ZU = 1.2          # (mm) a line whose ends are nearer than this is a closed one (the seam leaves a small gap)


def vereint(l):
    """the outlines together. Two that touch within a hair's breadth can make the exact way fail (e.g. joints of a figure): then fall back to a grid of a ten thousandth of a millimeter, which always works"""
    l = list(l)
    try:
        return unary_union(l)
    except shapely.errors.GEOSException:
        return shapely.union_all([shapely.make_valid(x) for x in l], grid_size=1e-4)


def _zahl(b):          # (a German Windows has written some of the headings with a comma)
    return float(b.replace(b',', b'.'))


def _werte(l):
    return {k: float(v) for k, v in ZAHL.findall(l)}


def _bogen(a, b, i, j, links):
    """the points of an arc from a to b round a + (i, j), a hundredth of a millimetre true"""
    cx, cy = a[0] + i, a[1] + j
    r, w0, w1 = math.hypot(i, j), math.atan2(a[1] - cy, a[0] - cx), math.atan2(b[1] - cy, b[0] - cx)
    if links and w1 <= w0 + 1e-9:
        w1 += 2 * math.pi
    if not links and w1 >= w0 - 1e-9:
        w1 -= 2 * math.pi
    n = max(1, math.ceil(abs(w1 - w0) / (2 * math.acos(max(-1.0, 1 - .01 / max(r, .011))))))
    return [(cx + r * math.cos(w0 + (w1 - w0) * k / n), cy + r * math.sin(w0 + (w1 - w0) * k / n)) for k in range(1, n)] + [b]


def lagen(zeilen, sag=None):
    """the lines of a G-code file -> [{z, h, teile: {(object, tool): {ketten: [(points, width, sure)], innen: [points of what lies inside], striche: [(from, to, width)] of a layer that was drawn by hand}}}] """
    out, lage, teil = [], None, None
    art, breite, obj, wz, aussen, kein = b'', .42, 0, 0, False, True
    ort, roh, kette, sicher, innen, hand = (0.0, 0.0), None, [], False, False, False

    def zu():
        nonlocal kette, sicher
        if len(kette) > 1 and lage is not None:
            t = lage['teile'].setdefault((obj, wz), dict(ketten=[], innen=[]))
            t['ketten'].append((kette, breite, sicher))
        kette, sicher = [], False

    def wo():          # (positions before a line that counts are read only when they are needed: that makes 80 MB a matter of seconds)
        nonlocal ort, roh
        if roh:
            w = _werte(roh)
            ort, roh = (w.get(b'X', ort[0]), w.get(b'Y', ort[1])), None
        return ort

    for l in zeilen:
        c = l[:1]
        if c == b'G':
            if l[1:2] not in b'0123' or l[2:3] != b' ':
                continue
            if hand and lage is not None:          # (floors: every board of the parquet is a stroke of its own, in one of three colors; no outline says where they are)
                if b'X' in l or b'Y' in l:
                    w, a = _werte(l), wo()
                    ort = (w.get(b'X', a[0]), w.get(b'Y', a[1]))
                    if w.get(b'E', 0) > 0 and ort != a:
                        lage['teile'].setdefault((0, wz), dict(ketten=[], innen=[])).setdefault('striche', []).append((a, ort, breite))
                continue
            if not aussen:
                if b'X' in l or b'Y' in l:
                    if innen and b' E' in l and b' E-' not in l:          # (one point of every line that lies inside: is this outline filled?)
                        p, w = wo(), _werte(l)
                        t = lage['teile'].setdefault((obj, wz), dict(ketten=[], innen=[]))
                        t['innen'] += [p, ((p[0] + w.get(b'X', p[0])) / 2, (p[1] + w.get(b'Y', p[1])) / 2)]          # (where it begins and its middle: it may begin on the very line of the wall, and a mat of one layer was a mere frame then)
                        t['haut'] = t.get('haut') or art in HAUT
                        innen = False
                    elif b' E' not in l and not kein:          # (lifted and set down somewhere else: another island, perhaps. Only the first one of a layer used to be known as filled, and the letters beside it were treated as frames)
                        innen = lage is not None
                    roh = l
                continue
            w = _werte(l)
            a = wo()
            b = (w.get(b'X', a[0]), w.get(b'Y', a[1]))
            if b == a:
                continue
            if w.get(b'E', 0) > 0:
                if not kette:
                    kette = [a]
                if art == AUSSEN:
                    sicher = True
                kette += _bogen(a, b, w.get(b'I', 0), w.get(b'J', 0), l[1:2] == b'3') if l[1:2] in b'23' and (b'I' in w or b'J' in w) else [b]
            else:
                zu()
            ort = b
        elif c == b';':
            if l.startswith(b'; FEATURE:'):
                neu = l[10:].strip()
                if aussen and neu not in (AUSSEN, UEBER):
                    zu()
                art, aussen, kein = neu, neu in (AUSSEN, UEBER), neu in KEIN_TEIL
                innen = not aussen and not kein and lage is not None
            elif l.startswith(b'; LINE_WIDTH:'):
                b = _zahl(l[13:])
                if kette and abs(b - breite) > .03:          # (a line that grows wider on its way: two pieces of it)
                    ende, s = kette[-1], sicher
                    zu()
                    kette, sicher = [ende], s
                breite = b
            elif b'eigene Striche' in l:
                zu()
                hand, aussen = True, False
            elif l.startswith(b'; CHANGE_LAYER'):
                zu()
                hand = False
                lage = dict(z=0.0, h=0.0, teile={}, nr=len(out))
                out.append(lage)
                if sag and len(out) % 40 == 0:
                    sag(len(out))
            elif l.startswith(b'; Z_HEIGHT:') and lage is not None:
                lage['z'] = _zahl(l[11:])
            elif l.startswith(b'; LAYER_HEIGHT:') and lage is not None:
                lage['h'] = lage['h'] or _zahl(l[15:])          # (the first word counts: a bridge announces a bigger one later on, ironing .01, and this used to swallow the last layer of a plaque)
            elif l.startswith(b'; OBJECT_ID:'):
                zu()
                obj = int(l[12:])
        elif c == b'M' and l.startswith(b'M620 ') or c == b' ' and WECHSEL.match(l):          # (the filament changes: the strokes of this one are done. The very first one is named here and nowhere else: what an old file began with in its
            hand, n = False, WECHSEL.match(l)          # fifth filament was taken for the first)
            if n and int(n[1]) < 32:
                zu()
                wz = int(n[1])
        elif c == b'T' and l[1:2].isdigit():
            n = int(re.match(rb'T(\d+)', l)[1])
            if n < 32:
                zu()
                wz = n
    zu()
    return [x for x in out if x['teile']]


HAUT = (b'Top surface', b'Bottom surface')          # (what one sees. A filling in another filament has no outline either, and is no thing)


def ohne_umriss(l):
    """{layer: {(object, tool)}} where something was printed that has no outline: boards of another colour drawn into a floor, a surface alone"""
    return {i: k for i, x in enumerate(l) for k in [{k for k, t in x['teile'].items() if t.get('haut') and not t['ketten'] and not t.get('striche')}] if k}


def nachlesen(zeilen, l, wo):
    """those once more, line by line: every line of theirs is a stroke. (Only these layers: a whole file of them would not fit into memory)"""
    n, k, obj, wz, breite, kein, ort = -1, -1, 0, 0, .42, True, (0.0, 0.0)
    da = {x['nr']: i for i, x in enumerate(l)}
    for z in zeilen:
        c = z[:1]
        if c == b';':
            if z.startswith(b'; CHANGE_LAYER'):
                k += 1
                n = da.get(k, -1)
            elif z.startswith(b'; FEATURE:'):
                kein = z[10:].strip() not in (*HAUT, b'Gap infill')
            elif z.startswith(b'; LINE_WIDTH:'):
                breite = float(z[13:])
            elif z.startswith(b'; OBJECT_ID:'):
                obj = int(z[12:])
        elif c == b'T' and z[1:2].isdigit():
            t = int(re.match(rb'T(\d+)', z)[1])
            wz = t if t < 32 else wz
        elif n in wo and c == b'G' and z[1:2] in b'0123' and z[2:3] == b' ' and (b'X' in z or b'Y' in z):
            w = _werte(z)
            a, ort = ort, (w.get(b'X', ort[0]), w.get(b'Y', ort[1]))
            if not kein and (obj, wz) in wo[n] and w.get(b'E', 0) > 0 and ort != a:
                l[n]['teile'][(obj, wz)].setdefault('striche', []).append((a, ort, breite))


def lies(z, platte, sag=None):
    """the layers of a plate, with everything that has a colour"""
    n = 'Metadata/plate_%d.gcode' % platte
    with z.open(n) as f:
        l = lagen(f, sag)
    wo = ohne_umriss(l)
    if wo:
        with z.open(n) as f:
            nachlesen(f, l, wo)
    return l


def _flaeche(p):
    try:
        g = Polygon(p)
        return g if g.is_valid else vereint([x for x in getattr(shapely.make_valid(g), 'geoms', [shapely.make_valid(g)]) if x.geom_type in ('Polygon', 'MultiPolygon')])
    except (ValueError, shapely.errors.GEOSException):
        return Polygon()


def zusammen(ketten):
    """An outline runs on while its line grows wider: over a gap below it is .45 instead of .42 mm, and is written down in pieces, each beginning where the one before ended. Pieces that close to a ring are one ring again.
    (They used to be left open, and the inside of such an outline was missing: a skull had skins in its eye sockets and holes in its bone)"""
    aus, i = [], 0
    while i < len(ketten):
        j = i
        while j + 1 < len(ketten) and math.dist(ketten[j][0][-1], ketten[j + 1][0][0]) < .02:
            j += 1
        for e in range(j, i, -1):          # (as far as it closes; what does not close stays as it is: a line that swells on its way)
            if math.dist(ketten[i][0][0], ketten[e][0][-1]) < ZU:
                teile = ketten[i:e + 1]
                l = [sum(math.dist(a, b) for a, b in zip(p, p[1:])) for p, _, _ in teile]
                aus.append(([q for n, (p, _, _) in enumerate(teile) for q in (p if not n else p[1:])], sum(w * x for (_, w, _), x in zip(teile, l)) / max(sum(l), 1e-9), any(s for _, _, s in teile)))
                i = e + 1
                break
        else:
            aus.append(ketten[i])
            i += 1
    return aus


def umriss(t, fein=.006):
    """the outline of one object in one layer, from its outermost lines"""
    if t.get('striche'):
        g = vereint(LineString((a, b)).buffer(w / 2 + .02, cap_style='flat', join_style='mitre') for a, b, w in t['striche'] if a != b)
        return shapely.simplify(g.buffer(.04, join_style='mitre').buffer(-.06, join_style='mitre'), fein)
    ringe, offen = [], []
    for p, w, sicher in zusammen(t['ketten']):
        zu = len(p) > 3 and math.dist(p[0], p[-1]) < ZU and LineString(p).length > 3 * ZU
        (ringe if zu else offen).append((p, w, sicher))
    fest = [(LineString(p + p[:1]), _flaeche(p), w) for p, w, s in ringe if s]
    zweifel = [(LineString(p + p[:1]), _flaeche(p), w) for p, w, s in ringe if not s]
    # (a loop that hangs in the air all the way round is not said to be the outer one: it is not, when it runs beside one that is. Of several such loops the outer one comes last, as the slicer lays them)
    for i, q in reversed(list(enumerate(zweifel))):
        if not any(f[0].hausdorff_distance(q[0]) < 2.2 * q[2] for f in fest):
            fest.append(q)
    kern = Polygon()
    for _, f, _ in fest:          # (an outline in an outline is a hole, one in that an island again)
        kern = kern.symmetric_difference(f)
    w = max((q[2] for q in fest), default=.42)
    punkte = MultiPoint(t['innen']) if t['innen'] else None
    voll, linien = [], [LineString(p).buffer(b / 2, cap_style='flat', join_style='mitre') for p, b, s in offen if s and LineString(p).length > .3]
    for c in getattr(kern, 'geoms', [kern]):
        if c.is_empty or c.geom_type != 'Polygon':
            continue
        if c.buffer(-w).is_empty or punkte is not None and c.intersects(punkte):
            voll.append(c.buffer(w / 2, join_style='mitre', mitre_limit=2))
        else:          # (nothing in it: a wall of one line, as a vase has)
            linien.append(c.boundary.buffer(w / 2, join_style='mitre', mitre_limit=2))
    g = vereint(voll + linien)
    if linien:          # (the small notches where lines meet)
        g = g.buffer(.02, join_style='mitre').buffer(-.02, join_style='mitre')
    return shapely.simplify(g, fein)


def _gleich(a, b, nah=GLEICH):
    if abs(a.area - b.area) > max(a.length, b.length) * nah or any(abs(x - y) > nah * 2 for x, y in zip(a.bounds, b.bounds)):
        return False
    return a.buffer(nah).covers(b) and b.buffer(nah).covers(a)


def platten(l, fuss, daneben=None, nah=GLEICH):
    """[(z, h, outline)] of one object, bottom up -> [[z0, z1, outline]] with equal neighbours as one. fuss: what the slicer took away all round in the first layer (it does so again); daneben: where its other colours lie
    there, it does not grow into them"""
    out = []
    for i, (z, h, g) in enumerate(l):
        if g.is_empty:
            continue
        if i == 0 and fuss > 0 and z - h < .01:
            g = g.buffer(fuss, join_style='mitre', mitre_limit=2)
            g = g if daneben is None else g.difference(daneben)
            zwei = l[1][2] if len(l) > 1 else None
            if zwei is not None and not zwei.is_empty and g.buffer(fuss + .05).covers(zwei) and zwei.buffer(fuss + .05).covers(g):
                g = zwei
        if out and abs(out[-1][1] - (z - h)) < .005 and _gleich(out[-1][2], g, nah):
            out[-1][1] = z
        else:
            out.append([z - h, z, g])
    return out


def koerper(p):
    """slabs -> triangles (n, 3, 3) of one clean body"""
    import manifold3d as M
    teile = []
    for z0, z1, g in p:
        ringe = [np.asarray(r.coords)[:-1] for q in getattr(g, 'geoms', [g]) if q.geom_type == 'Polygon' and q.area > .01 for r in [shapely.geometry.polygon.orient(q).exterior, *shapely.geometry.polygon.orient(q).interiors]]
        if ringe:
            teile.append(M.CrossSection(ringe, M.FillRule.EvenOdd).extrude(z1 - z0).translate((0, 0, z0)))
    if not teile:
        return np.zeros((0, 3, 3))
    k = M.Manifold.batch_boolean(teile, M.OpType.Add) if len(teile) > 1 else teile[0]
    m = k.to_mesh()
    return np.asarray(m.vert_properties, float)[:, :3][np.asarray(m.tri_verts)]


GEMALT = 'Feine Linien legt der Slicer neu.'
ECKEN = 260_000          # points of all outlines together: about a million triangles, which a phone still turns. What has more is made a little coarser, by hundredths of a millimetre


def rau(z):
    """how far the slicer made the walls tremble on purpose (mm): plaster, 0 for smooth ones"""
    try:
        j = json.loads(z.read('Metadata/project_settings.config'))
        eins = lambda k: (lambda v: v[0] if isinstance(v, list) and v else v)(j.get(k))
        return float(eins('fuzzy_skin_thickness') or .3) if eins('fuzzy_skin') not in (None, '', 'none') else 0.0
    except (KeyError, ValueError, TypeError):
        return 0.0


def _raster(g, x0, y0, b, h, fein):
    """how much of every cell an outline covers, 0 … 1 (cells of 2 * fein)"""
    from PIL import Image, ImageDraw
    im = Image.new('L', (b * 2, h * 2))
    d = ImageDraw.Draw(im)
    for q in getattr(g, 'geoms', [g]):
        if q.geom_type == 'Polygon' and not q.is_empty:
            for n, r in enumerate([q.exterior, *q.interiors]):
                d.polygon([((x - x0) / fein - .5, (y - y0) / fein - .5) for x, y in r.coords], fill=0 if n else 255)
    a = np.asarray(im, np.float32) / 255
    return (a[::2, ::2] + a[1::2, ::2] + a[::2, 1::2] + a[1::2, 1::2]) / 4


def ohne_putz(v):
    """[(z, h, outline)] of one thing whose walls the slicer made tremble -> the same without the trembling. Every layer trembles in its own way, the wall behind it stays: the layers from one change of the shape to the next, laid
    upon each other, show it. (A plaster facade had a million triangles and ten thousand small overhangs, and Bambu Studio never finished the supports for them)"""
    from contourpy import contour_generator
    from scipy.ndimage import gaussian_filter, uniform_filter
    v = [x for x in v if not x[2].is_empty]
    if len(v) < 3:
        return v
    kasten = np.array([g.bounds for _, _, g in v])
    x0, y0 = kasten[:, :2].min(0) - 2
    fein = .05 if np.prod(kasten[:, 2:].max(0) - kasten[:, :2].min(0)) < 2500 else .1
    b, h = (int(math.ceil((kasten[:, i].max() + 2 - o) / fein / 2)) for i, o in ((2, x0), (3, y0)))
    zelle, enden = 2 * fein, []
    weich = lambda a: (gaussian_filter(a, .45 / zelle, truncate=3), gaussian_filter(uniform_filter(a, 3)[::3, ::3], 1.4 / zelle / 3, truncate=3))
    # what the trembling alone makes of two layers in a row: the middle of all neighbours, most of them have the same shape
    probe = range(0, len(v) - 1, max(1, len(v) // 40))
    d = []
    for i in probe:
        p, q = weich(_raster(v[i][2], x0, y0, b, h, fein)), weich(_raster(v[i + 1][2], x0, y0, b, h, fein))
        d.append([float(np.abs(s - t).max()) for s, t in zip(p, q)])
    grenze = np.median(np.array(d), 0) * 1.5
    summe, glatt, n, start, out = None, None, 0, 0, []

    def zu(bis):
        m = gaussian_filter(summe / n, max(.12, .3 / math.sqrt(n)) / zelle)
        ringe = [np.asarray(r) for r in contour_generator(z=m, name='serial').lines(.5) if len(r) > 3]
        g = Polygon()
        for r in ringe:
            g = g.symmetric_difference(_flaeche([(x0 + (x + .5) * zelle, y0 + (y + .5) * zelle) for x, y in r]))
        g = shapely.simplify(g.buffer(-fein / 2, join_style='mitre'), max(.05, .3 / math.sqrt(n)))          # (the drawing takes in every cell its line touches)
        out.extend((z, h_, g) for z, h_, _ in v[start:bis])
    for i, (z, _, g) in enumerate(v):
        a = _raster(g, x0, y0, b, h, fein)
        w = weich(a)
        if n and (any(float(np.abs(s / n - t).max()) > k for s, t, k in zip(glatt, w, grenze)) or abs(v[i - 1][0] - (z - v[i][1])) > .005):
            zu(i)
            n = 0
        if not n:
            summe, glatt, start = a.copy(), [x.copy() for x in w], i
        else:
            summe += a
            glatt = [s + t for s, t in zip(glatt, w)]
        n += 1
    zu(len(v))
    return out


def aus_bahnen(pfad, platte, sag=None, grob=False):
    """a print file -> (parts, notes) as archiv_netz.aus_3mf gives them: [(name, [(name, filament, triangles)], turn, shift)], every object where it lay on the bed"""
    with zipfile.ZipFile(pfad) as z:
        l, putz = lies(z, platte, sag), rau(z)
        info = z.read('Metadata/slice_info.config').decode('utf-8', 'replace')
        try:
            j = json.loads(z.read('Metadata/project_settings.config'))
        except (KeyError, ValueError):
            j = {}
    namen = {int(a): b.replace('&amp;', '&').replace('&quot;', '"').replace('&lt;', '<').replace('&gt;', '>') for a, b in re.findall(r'<object identify_id="(\d+)" name="([^"]*)"', info)}
    fuss = j.get('elefant_foot_compensation', 0)
    fuss = float((fuss[0] if isinstance(fuss, list) else fuss) or 0)
    je, naeher = {}, GLEICH
    for x in l:
        for k, t in x['teile'].items():
            if t['ketten'] or t.get('striche'):
                je.setdefault(k, []).append((x['z'], x['h'], umriss(t)))
    if putz:          # (the trembling is not the shape, the slicer would do it again: with a plaster facade every jag was a corner, and Bambu Studio never finished)
        naeher, glatt = .03, lambda g: shapely.simplify(g.buffer(putz, join_style='mitre').buffer(-2 * putz, join_style='mitre').buffer(putz, join_style='mitre'), putz / 2)
        try:
            je = {k: ohne_putz(v) for k, v in je.items()}
        except (ImportError, ValueError, MemoryError, shapely.errors.GEOSException):
            je, naeher = {k: [(z, h, glatt(g)) for z, h, g in v] for k, v in je.items()}, putz * 1.2
    drin = {k for x in l for k, t in x['teile'].items() if t.get('striche')}
    if any(o == 0 for o, _ in drin):          # (what was drawn by hand belongs to no object: everything on the plate is one thing then, or its floor would lie beside it)
        eins, name = {}, next((n for n in namen.values() if n), 'Teil')
        for (_, wz), v in je.items():
            for z, h, g in v:
                eins.setdefault((1, wz), {}).setdefault((z, h), []).append(g)
        je = {k: [(z, h, vereint(g) if len(g) > 1 else g[0]) for (z, h), g in sorted(v.items())] for k, v in eins.items()}
        namen = {1: name}
    if drin:
        # (a joint as thin as one line is no thing the slicer prints: the finer colour gets a little wider, the coarser one makes room)
        gemalt = {(x['z'], x['h']) for x in l for t in x['teile'].values() if t.get('striche')}
        for zh, obj in {((z, h), k[0]) for k, v in je.items() for z, h, _ in v if (z, h) in gemalt}:
            hier, da = sorted(((g.area, k, n) for k, v in je.items() if k[0] == obj for n, (z, h, g) in enumerate(v) if (z, h) == zh), key=lambda q: q[0]), None
            for i, (_, k, n) in enumerate(hier if len(hier) > 1 else []):
                g = je[k][n][2].buffer(.05, join_style='mitre') if i < len(hier) - 1 else je[k][n][2]
                g = g if da is None else g.difference(da)
                je[k][n], da = (*zh, g), g if da is None else vereint([da, g])
    # (a skull with every pore has three million triangles: it used to be refused with "zu fein")
    punkte = lambda: sum(shapely.get_num_coordinates(x[2]) for v in je.values() for x in v)
    for fein in (.015, .03, .05, .08, .12, .2, .3):          # (the last two only for walls with a rough skin, a corner every half millimetre)
        if punkte() <= ECKEN / (6 if grob else 1):          # (grob: Bambu Studio did not come to an end with all of them)
            break
        je = {k: [(z, h, shapely.simplify(g, fein)) for z, h, g in v] for k, v in je.items()}
    teile, unten = {}, min((x[0] - x[1] for v in je.values() for x in v), default=0)
    for (obj, wz), v in je.items():
        erste = [q[2] for (o2, w2), v2 in je.items() if o2 == obj and w2 != wz for q in v2[:1] if q[0] - q[1] < unten + .01]
        tri = koerper(platten(v, fuss, vereint(erste) if erste else None, max(GLEICH, naeher)))
        if len(tri):
            teile.setdefault(obj, []).append((namen.get(obj) or 'Teil', wz + 1, tri - np.array([0, 0, unten])))
    return [(namen.get(o) or 'Teil', s, np.eye(3), np.zeros(3)) for o, s in teile.items()], [GEMALT] if drin else []

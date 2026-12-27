"""vibeFab: where the camera of a photo stands. This is the one place that says it, for Blender, which takes the photo (schaubild_szene.py, SCENE in werkstatt_render.py), and for the shape under the user's finger, which begins exactly
there (drei_form.py -> vibe-drei.js). Dragging a finger over the picture switches to the 3D view, so the camera position must be exactly the one visible in the render. Plain Python and any unit of length: Blender counts in metres, the phone in millimetres.

A box is (lo, hi). A camera: dict(name, dreh, neig: how the shape is turned, in radians; weit: how far away; mitte: what it looks at; tx: half the picture's width at distance 1; schub: the picture shifted, as Blender counts it;
lage: how far each part is moved for this one picture, only when they are taken apart)"""
import math

FOTO = {'druck': (('vorne', -30, 36), ('nah', 26, 24), ('oben', 0, 74)), 'von_oben': (('vorne', -16, 60), ('nah', 14, 48), ('oben', 0, 84)),
        'flach': (('vorne', -28, 50), ('nah', 24, 34), ('oben', 0, 82)), 'hoch': (('vorne', 42, 13), ('seite', -6, 11), ('hinten', 214, 20))}          # (name, degrees around, degrees up)
FOTO_LINSE, GANZ_LINSE, SENSOR = 85, 50, 36


def um(boxen):
    return [min(b[0][i] for b in boxen) for i in range(3)], [max(b[1][i] for b in boxen) for i in range(3)]


def _halb(lo, hi):
    return [(a + b) / 2 for a, b in zip(lo, hi)]


def _schieb(boxen, lage):
    return [([a + d for a, d in zip(b[0], l)], [a + d for a, d in zip(b[1], l)]) for b, l in zip(boxen, lage)]


def traeger(boxen):
    """which body each one goes along with when the thing is taken apart -> [number]. What is only a skin (an engraving, a label) stays on what it lies on: otherwise the burnt windows of a bird house would hang in the air beside
    their walls"""
    lo, hi = um(boxen)
    fein, out = math.dist(lo, hi) * .0015, []
    for i, (a, b) in enumerate(boxen):
        dick = [y - x for x, y in zip(a, b)]
        n = min(range(3), key=lambda q: dick[q])
        wirt = None
        if dick[n] < fein:
            for j, (c, d) in enumerate(boxen):
                if j == i or min(y - x for x, y in zip(c, d)) < fein or not all(x - 2 * fein <= v and w <= y + 2 * fein for x, y, v, w in zip(c, d, a, b)):
                    continue
                gross = math.prod(y - x for x, y in zip(c, d))
                if wirt is None or gross < wirt[0]:          # (the smallest it lies on whole)
                    wirt = (gross, j)
        out.append(wirt[1] if wirt else i)
    return out


def _achsen(dreh, neig):
    """right, up and towards the camera"""
    cd, sd, cn, sn = math.cos(dreh), math.sin(dreh), math.cos(neig), math.sin(neig)
    return (cd, -sd, 0.0), (sd * sn, cd * sn, cn), (-sd * cn, -cd * cn, sn)


def _mal(a, b):
    return sum(x * y for x, y in zip(a, b))


def _nah(boxen, mitte, dreh, neig, tx, ty):
    """as close as the piece allows: every corner of its boxes just inside the picture"""
    re, ob, hi = _achsen(dreh, neig)
    weit = 0
    for b in boxen:
        for n in range(8):
            p = [b[n >> i & 1][i] - mitte[i] for i in range(3)]
            weit = max(weit, max(abs(_mal(p, re)) / tx, abs(_mal(p, ob)) / ty) + _mal(p, hi))
    return weit


def ort(k):
    """-> where the camera stands, and the direction from what it looks at towards it"""
    hin = _achsen(k['dreh'], k['neig'])[2]
    if k.get('steht'):
        return list(k['steht']), hin
    return [m + h * k['weit'] for m, h in zip(k['mitte'], hin)], hin


def reihe(boxen):
    """the pieces of a mill job stand side by side on the table -> how far each is moved there"""
    gross, out, y = max(h - l for lo, hi in boxen for l, h in zip(lo, hi)), [], 0.0
    for n, (lo, hi) in enumerate(boxen):
        b = hi[1] - lo[1]
        y += b / 2 + gross * .07 if n else 0
        out.append([-(lo[0] + hi[0]) / 2, y - (lo[1] + hi[1]) / 2, -lo[2]])
        y += b / 2
    zurueck = y / 2 - (boxen[0][1][1] - boxen[0][0][1]) / 4 if len(boxen) > 1 else 0
    return [[x, v - zurueck, z] for x, v, z in out]


def foto(boxen, druck=False, von_oben=False):
    """the photos of a print or of a mill job, in their order (schaubild_szene.py): the cameras"""
    lo, hi = um(boxen)
    flach = hi[2] - lo[2] < .22 * max(hi[0] - lo[0], hi[1] - lo[1])
    mitte, tx, out = _halb(lo, hi), SENSOR / 2 / FOTO_LINSE, []
    for name, seite, hoehe in FOTO['druck' if druck else 'von_oben' if von_oben else 'flach' if flach else 'hoch']:
        k = dict(name=name, dreh=-math.radians(seite), neig=math.radians(hoehe), mitte=mitte, tx=tx)
        out.append(dict(k, weit=_nah(boxen, mitte, k['dreh'], k['neig'], tx, tx * .75) * (.86 if name == 'nah' else 1.13)))
    return out


def ansicht(boxen, kam, groesse=(1600, 1200)):
    """as the user has turned it (vibe-drei.js, zeichne): dreh, neig, how near the user went (zoom) and how far the user pushed it (x, y: in half pictures). The same sum as there, so the photo is what the user saw"""
    lo, hi = um(boxen)
    b, h = groesse
    if kam['zoom'] <= 0:          # (nobody has said how near: as big as the picture takes it, in its middle)
        m, d, (re, ob, zu) = _halb(lo, hi), math.dist(lo, hi) / 2 / math.sin(.24) * 1.02 / min(1, b / h), _achsen(kam['dreh'], kam['neig'])
        p = [[k[n >> i & 1][i] - m[i] for i in range(3)] for k in boxen for n in range(8)]
        x, y = [_mal(q, re) / (d - _mal(q, zu)) / math.tan(.24) * h / b for q in p], [_mal(q, ob) / (d - _mal(q, zu)) / math.tan(.24) for q in p]
        z = .84 * (kam.get('nah') or 1) / max((max(x) - min(x)) / 2, (max(y) - min(y)) / 2, 1e-9)
        kam = dict(kam, zoom=z, x=-(max(x) + min(x)) / 2 * z, y=-(max(y) + min(y)) / 2 * z)
    return dict(name='eigen', dreh=kam['dreh'], neig=kam['neig'], mitte=_halb(lo, hi), weit=math.dist(lo, hi) / 2 / math.sin(.24) * 1.02 / min(1, b / h), tx=math.tan(.24) * b / h / kam['zoom'],
                schub=(-kam['x'] / 2, -kam['y'] / 2 * h / b))


def im_foto(boxen, dreh, f):
    """a camera that stands to the thing as the one of a photo stands to a place on its table, so that the thing can be put there (werkstatt_ansicht.py). f: x, y where the middle of its foot is to touch (0..1, from the upper
    left), gross: how much of the photo's width it takes, kippen: how far the camera looks down (degrees), tx: half the width at distance 1, seiten: height by width -> the camera, with its place already said (steht)"""
    lo, hi = um(boxen)
    t = math.radians(max(2, min(89, f['kippen'])))
    cd, sd, ct, st = math.cos(dreh), math.sin(dreh), math.cos(t), math.sin(t)
    vor, re, ob = (sd * ct, cd * ct, -st), (cd, -sd, 0.0), (sd * st, cd * st, ct)
    u, v = (f['x'] - .5) * 2 * f['tx'], (.5 - f['y']) * 2 * f['tx'] * f['seiten']
    v = min(v, st / ct * .92)          # (never above where the table ends)
    ecken = [[b[n >> i & 1][i] for i in range(3)] for b in boxen for n in range(8)]
    breit = max(_mal(p, re) for p in ecken) - min(_mal(p, re) for p in ecken)
    weit = breit / (max(.02, min(1.2, f['gross'])) * 2 * f['tx'])
    strahl = [a + u * b + v * c for a, b, c in zip(vor, re, ob)]
    fuss = [(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, lo[2]]
    return dict(name='eigen', dreh=dreh, neig=t, mitte=fuss, weit=weit, tx=f['tx'], steht=[p - weit * s for p, s in zip(fuss, strahl)])


def ganz(boxen, shots, views, groesse=(1600, 1200), frei=False, nah=1):
    """the photos of a whole model (werkstatt_render.SCENE). shots: [{view, explode, iso: seen from very far away, so nothing gets smaller towards the back, nah}], views: {name: direction}, frei: for a title, as big as the picture takes it, a little to the right and up (the words stand at the lower left)"""
    lo, hi = um(boxen)
    centre, tx, out = _halb(lo, hi), SENSOR / 2 / GANZ_LINSE, []
    ty = tx * groesse[1] / groesse[0]
    for s in shots:
        da, k = boxen, dict(name=s['view'], tx=tx)
        if s.get('explode'):          # apart from the centre, more in height than sideways, then back down onto the ground
            lage = [[d * w for d, w in zip((m - c for m, c in zip(_halb(*b), centre)), (.5, .5, 2.2))] for b in boxen]
            lage = [lage[j] for j in traeger(boxen)]
            tief = lo[2] - um(_schieb(boxen, lage))[0][2]
            k['lage'] = [[x, y, z + tief] for x, y, z in lage]
            da = _schieb(boxen, k['lage'])
        a, b = um(da)
        v = views[s['view']]
        if hi[0] - lo[0] > 1.3 * (hi[1] - lo[1]) and not frei:          # (long along X, a vehicle with its front at +X: vorne looks along X, seite across it)
            v = (-v[1], v[0], v[2])
        lang = math.sqrt(_mal(v, v))
        k.update(mitte=_halb(a, b), dreh=-math.atan2(v[1], v[0]) - math.pi / 2, neig=math.asin(v[2] / lang))
        k['weit'] = math.dist(a, b) / 2 / math.sin(math.atan(ty)) * 1.02
        n = max(.6, min(2.0, s.get('nah') or nah or 1))
        if s.get('iso'):          # (the same sum as for every other picture, only from forty times as far with as much longer a lens: so the phone needs no second kind of camera)
            re, ob, _ = _achsen(k['dreh'], k['neig'])
            ecken = [[c[n_ >> i & 1][i] - k['mitte'][i] for i in range(3)] for c in da for n_ in range(8)]
            halb = max(max(abs(_mal(p, re)), abs(_mal(p, ob)) * tx / ty) for p in ecken) * (1.14 if frei else 1.08) / n
            k['weit'] = 40 * math.dist(a, b)
            k.update(tx=halb / k['weit'], **(dict(schub=(-.07, -.03)) if frei else {}))
        elif frei:
            k.update(weit=_nah(da, k['mitte'], k['dreh'], k['neig'], tx, ty) * 1.22 / n, schub=(-.07, -.03))
        out.append(k)
    return out

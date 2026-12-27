"""vibeFab: what gets a sacrificial piece ready on the mill's bed (werkstatt_opferstueck.py): planed flat, holes for pins, lines burnt or engraved. Runs in the CAD environment:
    python opferstueck_cam.py <auftrag.json> <output dir>
auftrag.json: titel, platte {nr, name, material, form, ecke: [x, y]}, karte {zeit, punkte} or null, vibemill (its code), schritte: in this order any of
  {art: begradigen, wz}      {art: loecher, wz, loecher: [{x, y, d, tiefe, text}]}      {art: markieren, wie: laser | gravur, wz (to engrave), elemente: [...]}
Zero is anchor 1, the corner a workpiece is laid into: x to the right, y to the back, as at the mill. Written is the job as vibemill takes it (01_….nc, 02_….nc, einrichten.json, EINRICHTEN.md,
mappe.json, vorschau.png) and bild.json, what the page draws and says about it. Nothing here starts anything.

All steps of one job are reckoned from one touching off: the first file asks for it, the later ones take it over (vibemill keeps it as long as the piece lies there), so after planing they know the
new surface lies lower. The distances come from earlier jobs on the first board (cad/opferplatte/laser_markierungen.py and mdf_planen.py): the laser module is wide and stays
70 mm away from the tool setter, a cutter's edge 5 mm away from its silver ring; lines leave out every hole; a plane is reckoned from the height map."""
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from shapely import affinity
from shapely.geometry import LineString, MultiPoint, Point, Polygon, box
from shapely.ops import unary_union

F_LASER, S_FEIN, S_STARK = 1000, .45, .80          # (vibemill's values for MDF, tried out)
RAND, LOCH_FREI = 3.0, 1.0
DICK, STRAHL = .8, .16          # (mm: how wide a stroke of writing is burnt, and what the beam burns in one pass. Writing must be thick enough to be clearly visible on the board)
LASER_TASTER = 73.0          # (the module is wide; 3 mm more than the 70, so that the chord between two ends stays outside too)
TASTER_RING, TASTER_LUFT = 6.6, 5.0          # (rule M16: the cutter's edge to the silver ring)
SICHER, HUB = 5.0, 3.0
GRAVUR = .15
RESERVE = 1.0          # (so much stays under the deepest hole: the bed is below)
WAND = 3.0          # (between two holes)
NAMEN = {'begradigen': 'Begradigen', 'loecher': 'Löcher', 'markieren': 'Markieren'}
NAME = re.compile(r'[A-Z]{1,2}\d{1,2}')          # (a pin hole's name: A1, N3)
DANACH = {'begradigen': 'Absaugen.', 'loecher': 'Absaugen, die Löcher ausblasen.', 'markieren': 'Die Ecke vorn links jedes Werkstücks liegt am Kreuz der beiden Kanten.'}


class Fehler(Exception):
    """a sentence for the owner"""


def komma(x, n=2):
    return ('%.*f' % (n, x)).rstrip('0').rstrip('.').replace('.', ',') if n else '%d' % round(x)


# ---------------------------------------------------------------- the piece as it lies on the mill
class Platte:
    def __init__(self, a):
        sys.path.insert(0, a['vibemill'])
        from vibemill import opferplatte, verfahrweg
        p = a['platte']
        f, (self.ex, self.ey) = p['form'], p['ecke']
        self.p, self.f = p, f
        self.form = affinity.translate(umriss(f), self.ex, self.ey)
        g = verfahrweg.grenzen()
        self.weg = (g['X'][0], g['Y'][0], g['X'][1], g['Y'][1])
        self.taster = [(float(t[0]), float(t[1])) for t in opferplatte.taster_sperren()]
        self.loecher, self.neu = [affinity.translate(q, self.ex, self.ey) for q in loecher(f)], []
        q = f['d'] / 2 if f.get('form') in ('rund', 'rohr', 'stab') else 0
        self.namen = [(str(m['text']), self.ex + q + m['x'], self.ey + q + m['y'], m['d']) for m in f.get('merkmale') or [] if m['art'] == 'loch' and NAME.fullmatch(str(m.get('text') or '')) and 0 < (m.get('d') or 0) <= 6.5]

    def feld(self, taster, rand=RAND):
        """where a line may lie: on the piece, not at its very edge, where the mill gets to, and clear of the tool setter"""
        x0, y0, x1, y1 = self.weg
        return self.form.buffer(-rand).intersection(box(x0 + .5, y0 + .5, x1 - .5, y1 - .5)).difference(unary_union([Point(t).buffer(taster, 128) for t in self.taster]) if self.taster else Polygon())


def umriss(f):
    if f.get('form') in ('rund', 'rohr', 'stab'):
        return Point(f['d'] / 2, f['d'] / 2).buffer(f['d'] / 2, 96)
    u = Polygon(f['umriss']) if len(f.get('umriss') or []) >= 3 else box(0, 0, f['l'], f['b'])
    for m in f.get('merkmale') or []:
        d = m.get('d') or m.get('l') or 0
        if m['art'] in ('ecke_rund', 'ecke_schraeg') and d:
            e = m.get('ecke') or 'vl'
            x, y, dx, dy = (f['l'] if e[1] == 'r' else 0), (f['b'] if e[0] == 'h' else 0), (-d if e[1] == 'r' else d), (-d if e[0] == 'h' else d)
            if m['art'] == 'ecke_rund':
                weg = Polygon([(x, y), (x + dx, y), (x + dx, y + dy), (x, y + dy)]).difference(Point(x + dx, y + dy).buffer(d, 48))
            else:
                weg = Polygon([(x, y), (x + dx, y), (x, y + dy)])
            u = u.difference(weg)
    return u


def loecher(f):
    """every hole, cut-out and groove that is open at the top, as an area"""
    out, q = [], f['d'] / 2 if f.get('form') in ('rund', 'rohr', 'stab') else 0          # (round pieces count from their middle)
    for m in f.get('merkmale') or []:
        x, y, seite, tief = q + (m.get('x') or 0), q + (m.get('y') or 0), m.get('seite') or 'oben', m.get('tiefe') or 0
        if seite not in ('oben', 'unten') or seite == 'unten' and 0 < tief < (f.get('h') or 0):
            continue
        if m['art'] == 'loch' and m.get('d'):
            out.append(Point(x, y).buffer(m['d'] / 2, 32))
        elif m['art'] == 'langloch' and m.get('d'):
            w, h = math.radians(m.get('winkel') or 0), max(0, (m.get('l') or 0) - m['d']) / 2
            out.append(LineString([(x - h * math.cos(w), y - h * math.sin(w)), (x + h * math.cos(w) + 1e-6, y + h * math.sin(w))]).buffer(m['d'] / 2, 32))
        elif m['art'] in ('ausschnitt', 'nut') and m.get('l') and m.get('b'):
            out.append(box(x, y, x + m['l'], y + m['b']))
    return out


class Lage:
    """the one touching off all files of this job rest on, and how high the surface lies against it: measured, or a plane once it is planed"""

    def __init__(self, a, pl):
        k = (a.get('karte') or {}).get('punkte') or []
        self.karte, self.plan, self.H = [list(q[:3]) for q in k if pl.form.contains(Point(q[0], q[1]))], None, None
        if len(self.karte) >= 6:
            from vibemill.app import hoehenkarte
            self.H = hoehenkarte.hoehe_fn(dict(punkte=[list(q[:3]) for q in k], zeit=a['karte'].get('zeit')))
        self.p0, self.k0 = self.stelle(pl)

    def stelle(self, pl):
        """where the height is touched off: a measured spot (so it is free: no hole, no groove of an earlier job) of middle height, not far from the front left"""
        if self.karte:
            m = float(np.median([q[2] for q in self.karte]))
            q = min(self.karte, key=lambda q: abs(q[2] - m) * 60 + math.hypot(q[0] - 40, q[1] - 40) / 25)
            return [round(q[0], 2), round(q[1], 2)], q[2]
        b, voll = pl.form.buffer(-8), unary_union(pl.loecher) if pl.loecher else Polygon()
        for d in range(0, 160, 4):
            for x, y in ((8 + d, 8 + d), (8 + d, 8), (8, 8 + d)):
                p = Point(x, y).buffer(4)
                if b.contains(p) and not p.intersects(voll):
                    return [float(x), float(y)], 0.0
        raise Fehler('Keine freie Stelle zum Antasten gefunden.')

    def ober(self, x, y):
        return self.plan if self.plan is not None else self.H(x, y) - self.k0 if self.H else 0.0


# ---------------------------------------------------------------- marks: elements -> lines
class Zeichner:
    """what each element draws. A text looks for the first free one of its places and is left out when there is none: a number over a hole helps nobody"""

    def __init__(self, pl, schriften, setze, taster):
        self.pl, self.S, self.setze = pl, schriften, setze
        alle = pl.loecher + pl.neu
        self.feld, self.weg = pl.feld(taster), unary_union([q.buffer(LOCH_FREI, 16) for q in alle]) if alle else Polygon()
        self.texte, self.linien, self.fehlt, self.schilder = [], [], [], []
        self.x0, self.y0, self.x1, self.y1 = self.feld.bounds if not self.feld.is_empty else (0, 0, 0, 0)

    def strich(self, pts, stark=True, k=0):
        self.linien.append((LineString(pts), stark, k))

    def text(self, t, hoehe, plaetze, k=0, stark=True, wichtig=True):
        """plaetze: (x, y, where that point is of the text: l/m/r + u/m/o, turned by). Important: the user asked for this one, so the user is told when there is no place"""
        lin = [l for l in self.setze(self.S, 'linie', t, hoehe)['linien'] if len(l) > 1]
        if not lin:
            return False
        for x, y, anker, *dreh in plaetze:
            w = math.radians(dreh[0] if dreh else 0)
            g = [[(u * math.cos(w) - v * math.sin(w), u * math.sin(w) + v * math.cos(w)) for u, v in l] for l in lin]
            a, b, c, d = MultiPoint([q for l in g for q in l]).bounds
            dx, dy = x - {'l': a, 'm': (a + c) / 2, 'r': c}[anker[0]], y - {'u': b, 'm': (b + d) / 2, 'o': d}[anker[1]]
            r = box(a + dx, b + dy, c + dx, d + dy).buffer(.8)
            if self.feld.contains(r) and not r.intersects(self.weg) and not any(r.intersects(q) for q in self.texte):
                self.texte.append(r)
                self.linien += [(LineString([(u + dx, v + dy) for u, v in l]), stark, k, dick(hoehe)) for l in g]
                return True
        if wichtig:
            self.fehlt.append(t)
        return False

    def _schild(self, n, x, y, r, h, k):
        """a hole's name beside its ring: right, left, above, below, then slanting, then farther and farther off, with an arrow to the hole"""
        lin = [l for l in self.setze(self.S, 'linie', n, h)['linien'] if len(l) > 1]
        a, b, c, d = MultiPoint([q for l in lin for q in l]).bounds
        w, t, rund = (c - a) / 2, (d - b) / 2, lambda v: 0 if abs(v) < .3 else math.copysign(1, v)
        for weit in (1.8, 2.8, 4, 7, 10, 14, 19, 25, 32, 40, 50):
            for g in (0, 180, 90, 270, 45, 135, 225, 315, 20, 160, 200, 340, 70, 110, 250, 290):
                u, v = math.cos(math.radians(g)), math.sin(math.radians(g))
                cx, cy = x + u * (r + weit) + rund(u) * w, y + v * (r + weit) + rund(v) * t
                kasten = box(cx - w, cy - t, cx + w, cy + t)
                if not self.feld.contains(kasten.buffer(.8)) or kasten.buffer(.8).intersects(self.weg) or any(kasten.buffer(.8).intersects(q) for q in self.texte):
                    continue
                pfeil = []
                if weit > 4:          # (too far off to belong to it by itself)
                    p = kasten.exterior.interpolate(kasten.exterior.project(Point(x, y)))
                    f = math.dist((p.x, p.y), (x, y))
                    linie = LineString([(p.x + (x - p.x) * .9 / f, p.y + (y - p.y) * .9 / f), (x - (x - p.x) * (r + .8) / f, y - (y - p.y) * (r + .8) / f)])
                    if any(linie.buffer(.5).intersects(q) for q in self.texte if not q.contains(Point(x, y))) or any(linie.intersects(Point(q[1], q[2]).buffer(q[3] / 2 + 1)) for q in self.pl.namen if q[0] != n):
                        continue
                    teile = [q for q in getattr(linie.intersection(self.feld), 'geoms', [linie.intersection(self.feld)]) if isinstance(q, LineString) and q.length > 2]
                    if not teile:
                        continue
                    q = min(teile, key=lambda q: q.distance(p))
                    e, s = max((q.coords[0], q.coords[-1]), key=lambda z: math.dist(z, (p.x, p.y))), math.atan2(p.y - y, p.x - x)
                    pfeil = [list(q.coords)] + [[(e[0] + 2.2 * math.cos(s + o), e[1] + 2.2 * math.sin(s + o)), (e[0], e[1])] for o in (-.45, .45)]
                self.texte += [kasten.buffer(.8)] + ([LineString(pfeil[0]).buffer(.7)] if pfeil else [])
                self.linien += [(LineString([(p[0] - (a + c) / 2 + cx, p[1] - (b + d) / 2 + cy) for p in l]), True, k, dick(h)) for l in lin] + [(LineString(p), True, k, dick(h)) for p in pfeil]
                self.schilder.append([n, round(cx, 1), round(cy, 1)])
                return True
        return False

    # ---- the elements
    def stifte(self, e, k):
        """Every pin hole gets a ring and its name, so that the name (e.g. A1) can be read on the board itself. The
        laser module must not come near the tool setter: what lies there has its name as close by as it may stand, with an arrow"""
        h = max(3.0, min(9.0, float(e.get('hoehe') or 5)))
        for _, x, y, d in self.pl.namen:
            self.texte.append(Point(x, y).buffer(d / 2 + 2.8, 16))
            self.linien.append((LineString(Point(x, y).buffer(d / 2 + 2.2, 12).exterior.coords), True, k, DICK))
        # (the ones with the least room choose first)
        for n, x, y, d in sorted(self.pl.namen, key=lambda q: self.feld.contains(Point(q[1], q[2]).buffer(14))):
            if not self._schild(n, x, y, d / 2 + 2.2, h, k):
                self.fehlt.append(n)

    def kante(self, e, k):
        """an edge to lay a board against: four lines side by side, so that it is seen well"""
        b, quer = float(e.get('bei') or 0), e.get('achse') == 'y'          # (y: the front edge, it runs along x)
        von, bis = (e.get('von'), e.get('bis')) if (e.get('von') or e.get('bis')) else (None, None)
        lo, hi = (self.x0, self.x1) if quer else (self.y0, self.y1)
        lo, hi = lo if von is None else float(von), hi if bis is None else float(bis)
        for o in (-.24, -.08, .08, .24):
            self.strich([(lo, b + o), (hi, b + o)] if quer else [(b + o, lo), (b + o, hi)], True, k)

    def lineal(self, e, k):
        """marks every ten millimetres, a longer one with its number every fifty. Outside the edge they can be read while a board lies there"""
        b, s, g, r = float(e.get('bei') or 0), max(1.0, float(e.get('schritt') or 10)), float(e.get('gross') or 50), 1 if e.get('seite') == 'innen' else -1
        quer = e.get('achse') == 'y'          # (measures y, stands at x = bei)
        lo, hi = (self.y0, self.y1) if quer else (self.x0, self.x1)
        for i in range(math.ceil(lo / s), math.floor(hi / s) + 1):
            v, gross = i * s, abs(i * s / g - round(i * s / g)) < 1e-6
            l = r * (4.5 if gross else 2.5)
            if v:
                self.strich([(b, v), (b + l, v)] if quer else [(v, b), (v, b + l)], gross, k)
            if gross and v > 0 and e.get('zahlen', True) is not False:
                n = b + r * 5.4
                self.text('%g' % v, 3.4, [(n, v + d, 'rm', 90) if r < 0 else (n, v + d, 'lm') for d in (0, 5, -5, 8, -8)] if quer else [(v + d, n, 'mo' if r < 0 else 'mu') for d in (0, 5, -5, 8, -8)], k, wichtig=False) or \
                    self.text('%g' % v, 2.8, [(n, v + d, 'rm', 90) if r < 0 else (n, v + d, 'lm') for d in (0, 5, -5, 8, -8)] if quer else [(v + d, n, 'mo' if r < 0 else 'mu') for d in (0, 5, -5, 8, -8)], k, wichtig=False)

    def raster(self, e, k):
        s = max(2.0, float(e.get('schritt') or 50))
        for i in range(math.ceil(self.x0 / s), math.floor(self.x1 / s) + 1):
            if i:
                self.strich([(i * s, self.y0), (i * s, self.y1)], bool(e.get('stark')), k)
        for i in range(math.ceil(self.y0 / s), math.floor(self.y1 / s) + 1):
            if i:
                self.strich([(self.x0, i * s), (self.x1, i * s)], bool(e.get('stark')), k)

    def kreis(self, e, k):
        x, y, r = float(e['x']), float(e['y']), float(e['r'])
        if r <= 0:
            raise ValueError('r')
        self.linien.append((LineString(Point(x, y).buffer(r, max(12, int(r))).exterior.coords), e.get('stark') is not False, k))
        if e.get('text'):
            self.text(str(e['text'])[:40], 3.0, [(x + r * math.cos(math.radians(w)), y + r * math.sin(math.radians(w)) + (1.2 if w >= 0 else -1.2), 'mu' if w >= 0 else 'mo') for w in (90, 60, 120, -90, 45, 135)], k)

    def kreuz(self, e, k):
        x, y, g = float(e['x']), float(e['y']), float(e.get('r') or 6)
        self.strich([(x - g, y), (x + g, y)], True, k)
        self.strich([(x, y - g), (x, y + g)], True, k)

    def rechteck(self, e, k):
        x, y, l, b = (float(e[q]) for q in ('x', 'y', 'l', 'b'))
        if l <= 0 or b <= 0:
            raise ValueError('l, b')
        p = affinity.rotate(box(x, y, x + l, y + b), float(e.get('winkel') or 0), origin=(x, y))
        self.linien.append((LineString(p.exterior.coords), e.get('stark') is not False, k))
        if e.get('text'):
            self.text(str(e['text'])[:40], 3.5, [(x + 3, y + 3, 'lu'), (x + 3, y + b - 3, 'lo'), (x + l / 2, y + b / 2, 'mm'), (x + l - 3, y + 3, 'ru'), (x + 3, y - 2, 'lo')], k)

    def umriss(self, e, k):
        p = [(float(a), float(b)) for a, b in e['punkte']]
        if len(p) < 2:
            raise ValueError('punkte')
        self.linien.append((LineString(p + p[:1] if p[0] != p[-1] else p), e.get('stark') is not False, k))
        if e.get('text'):
            a, b, c, d = MultiPoint(p).bounds
            m = Polygon(p).representative_point() if len(p) > 2 else Point(p[0])
            self.text(str(e['text'])[:40], 3.5, [(a + 3, b + 3, 'lu'), (m.x, m.y, 'mm'), (a + 3, d - 3, 'lo'), ((a + c) / 2, b + 3, 'mu'), ((a + c) / 2, d - 3, 'mo')], k)

    def zug(self, e, k):
        """a line of many points that stays open: where a job cuts right through"""
        p = [(float(a), float(b)) for a, b in e['punkte']]
        if len(p) < 2:
            raise ValueError('punkte')
        self.strich(p, e.get('stark') is not False, k)

    def linie(self, e, k):
        self.strich([(float(e['x']), float(e['y'])), (float(e['x2']), float(e['y2']))], e.get('stark') is not False, k)

    def winkel(self, e, k):
        x, y, r, s = float(e.get('x') or 0), float(e.get('y') or 0), float(e.get('r') or 60), max(5.0, float(e.get('schritt') or 15))
        for i in range(1, math.ceil(90 / s)):
            w = math.radians(i * s)
            self.strich([(x + 8 * math.cos(w), y + 8 * math.sin(w)), (x + r * math.cos(w), y + r * math.sin(w))], False, k)
            self.text('%g°' % (i * s), 2.5, [(x + (r + d) * math.cos(w + v), y + (r + d) * math.sin(w + v), 'lm' if i * s < 60 else 'mu') for d in (1.5, 6, 12) for v in (0, .04, -.04)], k, wichtig=False)
        self.linien.append((LineString([(x + r * math.cos(math.radians(t)), y + r * math.sin(math.radians(t))) for t in range(0, 91, 2)]), True, k))

    def taster(self, e, k):
        """how close one may lay something to the tool setter"""
        if not self.pl.taster:
            return
        for l in strichel(LineString(unary_union([Point(t).buffer(LASER_TASTER + 1.5, 128) for t in self.pl.taster]).exterior.coords), 3, 3):
            self.linien.append((l, True, k))
        tx, ty = min(t[0] for t in self.pl.taster) - LASER_TASTER - 4, min(t[1] for t in self.pl.taster)
        self.text('Taster: frei lassen', 3.0, [(tx - d, ty - v, 'ro') for d in (0, 6, 14) for v in range(-4, 60, 6)] + [(tx + 60, ty - LASER_TASTER - d, 'ro') for d in (4, 10, 18)], k, wichtig=False)

    def schrift(self, e, k):
        h, x, y = max(2.0, min(20.0, float(e.get('hoehe') or 4))), float(e.get('x') or 0), float(e.get('y') or 0)
        self.text(str(e.get('text') or '')[:60], h, ([(x, y, 'lu')] if x or y else []) + [(a, b, 'lu') for b in np.arange(self.y1 - h - 2, self.y0 + 2, -4.0) for a in np.arange(max(6, self.x0 + 3), self.x1 - 20, 8.0)], k)


ELEMENTE = {'kante': Zeichner.kante, 'lineal': Zeichner.lineal, 'raster': Zeichner.raster, 'kreis': Zeichner.kreis, 'kreuz': Zeichner.kreuz, 'rechteck': Zeichner.rechteck, 'umriss': Zeichner.umriss, 'zug': Zeichner.zug,
            'linie': Zeichner.linie, 'winkel': Zeichner.winkel, 'taster': Zeichner.taster, 'text': Zeichner.schrift, 'stifte': Zeichner.stifte}


def dick(hoehe):
    """how wide the strokes of a word of this height are: small ones less, or the holes in an 8 close"""
    return min(DICK, .1 + .16 * hoehe)


def fett(l, breit):
    """a stroke as wide as that: the line, and loops around it one beam apart"""
    out, r = [l], STRAHL
    while r <= (breit - STRAHL) / 2 + .02:
        p = l.buffer(r, 6)
        out += [LineString(q.coords) for q in (p.exterior, *p.interiors)]
        r += STRAHL
    return out


def strichel(linie, an, aus):
    out, s = [], 0.0
    while s < linie.length:
        e = min(s + an, linie.length)
        out.append(LineString([linie.interpolate(s), linie.interpolate((s + e) / 2), linie.interpolate(e)]))
        s = e + aus
    return out


def zuschneiden(z, laser=True):
    """the lines without what lies over a hole, off the field or under a number -> [(points, strong, element)]"""
    frei, text = z.feld.difference(z.weg), unary_union(z.texte) if z.texte else Polygon()
    out = []
    for l, stark, k, *schrift in z.linien:
        g = l.intersection(frei) if schrift else l.intersection(frei).difference(text)
        for q in getattr(g, 'geoms', [g]):
            if isinstance(q, LineString) and q.length >= (.2 if schrift else .8):
                out += [([(round(a, 3), round(b, 3)) for a, b in s.coords], stark, k) for s in (fett(q, schrift[0]) if schrift and laser else [q])]
    return out


def reihenfolge(l, pos=(0.0, 0.0)):
    rest, out = list(l), []
    while rest:
        i, rueck = min(((i, r) for i in range(len(rest)) for r in (False, True)), key=lambda v: math.dist(rest[v[0]][0][-1 if v[1] else 0], pos))
        p, *mehr = rest.pop(i)
        out.append((p[::-1] if rueck else p, *mehr))
        pos = out[-1][0][-1]
    return out


def umweg(a, b, taster, r):
    """the way from a to b past the tool setter: straight when that keeps its distance, else round by the front left"""
    nah = lambda p, q: p != q and any(LineString([p, q]).distance(Point(t)) < r for t in taster)
    if not nah(a, b):
        return []
    tx, ty = min(t[0] for t in taster) - r - 5, min(t[1] for t in taster) - r - 5
    for um in ([(min(a[0], b[0], tx), min(a[1], b[1], ty))], [(min(a[0], tx), a[1]), (min(b[0], tx), b[1])], [(a[0], min(a[1], ty)), (b[0], min(b[1], ty))], [(min(a[0], tx), min(a[1], ty)), (min(b[0], tx), min(b[1], ty))]):
        w = [a, *um, b]
        if not any(nah(p, q) for p, q in zip(w, w[1:])):
            return um
    raise Fehler('Zwei Stellen liegen so, dass der Weg zwischen ihnen zu nah am Werkzeugtaster vorbeiführt.')


def markieren(a, s, pl, lage, ziel, funde):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import cam_schrift as SCH
    laser, wz = s.get('wie', 'laser') == 'laser', s.get('wz') or {}
    luft = LASER_TASTER if laser else TASTER_RING + TASTER_LUFT + (wz.get('d') or 6) / 2 + 15          # (a chuck is wider than its bit)
    pl.neu = [Point(l['x'], l['y']).buffer(l['d'] / 2, 24) for l in s.get('auch') or []]          # (holes that are drilled in this same job)
    pl.namen = pl.namen + [(l['text'], l['x'], l['y'], l['d']) for l in s.get('auch') or [] if NAME.fullmatch(str(l.get('text') or '')) and l['d'] <= 6.5 and not any(math.hypot(q[1] - l['x'], q[2] - l['y']) < 1 for q in pl.namen)]
    z = Zeichner(pl, SCH.lade(), SCH.setze, luft)
    if z.feld.is_empty:
        raise Fehler('Auf diesem Stück ist kein Platz zum Markieren.')
    el = s.get('elemente') or []
    # what has its place first, then the numbers of the rulers, then free text: so nothing important is left out for something that could stand elsewhere
    for k in sorted(range(len(el)), key=lambda k: ({'stifte': -1, 'lineal': 0, 'kante': 1, 'text': 9}.get(el[k].get('art'), 5), k)):
        fn = ELEMENTE.get(el[k].get('art'))
        if fn:
            try:
                fn(z, el[k], k)
            except (KeyError, TypeError, ValueError) as e:
                raise Fehler('Ein Teil der Markierung ist unvollständig: %s (%s).' % (el[k].get('art'), str(e)[:60]))
    linien = zuschneiden(z, laser)
    if not linien:
        raise Fehler('Davon liegt nichts auf dem Stück.')
    folge = reihenfolge([l for l in linien if not l[1]])
    folge += reihenfolge([l for l in linien if l[1]], folge[-1][0][-1] if folge else (0.0, 0.0))
    g1, g0 = sum(LineString(p).length for p, *_ in folge), sum(math.dist(u[0][-1], v[0][0]) for u, v in zip(folge, folge[1:]))
    je = {}
    for p, _, k in folge:
        je[k] = je.get(k, 0) + LineString(p).length
    if laser:
        nc, minuten = nc_laser(a, folge, pl.taster, lage), (g1 / F_LASER + g0 / 3000) * 1.05 + len(folge) * .1 / 60
    else:
        nc, minuten = nc_gravur(a, folge, wz, pl.taster, luft, lage), g1 / wz['f'] + g0 / 3000 + len(folge) * (2 * HUB / wz['fz'] + 1.2 / 60)
    ziel.write_bytes(nc.encode('ascii'))
    if z.fehlt:
        funde.append('Kein Platz für: %s' % ', '.join(z.fehlt[:8]))
    pts = [q for p, *_ in folge for q in p]
    schild = {k for k in range(len(el)) if el[k].get('art') == 'stifte'}          # (by itself: in a small picture the page writes the names, in a big one it shows how they will look)
    pfad = lambda st: ''.join('M' + 'L'.join('%g %g' % (round(x, 2), round(y, 2)) for x, y in p) for p, s1, k in folge if (st == 'schild') == (k in schild) and (st == 'schild' or s1 == st))
    return dict(ecke=(min(q[0] for q in pts), min(q[1] for q in pts)), min=minuten, werkzeug='Laser' if laser else wz['t'], linien=folge,
                bild=dict(fein=pfad(False), stark=pfad(True), schild=pfad('schild'), namen=z.schilder, meter=round(g1 / 1000, 1), je={str(k): round(v / (F_LASER if laser else wz['f']), 1) for k, v in je.items()}))


def nc_kopf(a, *zeilen):
    ascii_ = lambda t: ''.join({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss', '·': '-', '–': '-', '×': 'x', '°': ' Grad'}.get(c, c if 31 < ord(c) < 127 and c not in '()' else ' ') for c in str(t))
    return ['(%s)' % ascii_(t) for t in (a['titel'] + ' - Carvera Air', *zeilen, 'Nullpunkt Anker 1 0/0, Z0 = Oberseite des Opferstuecks beim ersten Antasten, KEIN Werkstueck darauf', 'erzeugt von vibeFab, opferstueck_cam.py')]


def nc_laser(a, folge, taster, lage):
    hoehe = float(np.median([lage.ober(*p[0]) for p, *_ in folge]))          # (the beam is sharp for half a millimetre up and down)
    z = nc_kopf(a, 'Laser 5 W, Linien F%d S%.2f und S%.2f' % (F_LASER, S_FEIN, S_STARK)) + ['G21', 'G90', 'G94', 'G17', 'G54', '', '(=== Laser ===)', 'M5', 'M321']
    pos, stark = None, None
    for p, s, _ in folge:
        if s != stark:
            z.append('(Linien S%.2f)' % (S_STARK if s else S_FEIN))
            stark = s
        for um in umweg(pos, p[0], taster, LASER_TASTER - 3) if pos else []:
            z.append('G0 X%.3f Y%.3f S0' % um)
        if pos != p[0]:
            z.append('G0 X%.3f Y%.3f S0' % p[0])
        if pos is None:
            z += ['G0 Z%.3f S0' % (hoehe + 0.0), 'M3']
        z += ['G1 X%.3f Y%.3f F%d S%.3f' % (x, y, F_LASER, S_STARK if s else S_FEIN) for x, y in p[1:]]
        pos = p[-1]
    return '\n'.join(z + ['M5', 'M322', '', '(=== Ende ===)', 'M5', 'G0 Z15.000', 'G28', 'M30', ''])


def fraesdatei(a, titel, wz, befehle, *zeilen):
    from vibemill import post_carvera
    return post_carvera.gcode([q[1:-1] for q in nc_kopf(a, *zeilen)], [dict(typ='fraesen', titel=titel, werkzeug=wz['t'], werkzeug_name=wz['name'], drehzahl=wz['n'], vorschub=wz['f'], eintauchen=wz['fz'], sicher_z=SICHER,
                                                                            befehle=[q for i, q in enumerate(befehle) if not i or q != befehle[i - 1]])], SICHER + 7)


def nc_gravur(a, folge, wz, taster, luft, lage):
    b, pos = [], None
    for p, s, _ in folge:
        for um in umweg(pos, p[0], taster, luft - 2) if pos else []:
            b.append(('G0', {'X': um[0], 'Y': um[1]}))
        tief, ende = GRAVUR if s else GRAVUR * .6, p[-1]
        if lage.H and lage.plan is None:          # (it follows the bulge: a tenth of a millimetre too deep or too high is seen)
            p = [q for u, v in zip(p, p[1:]) for q in LineString([u, v]).segmentize(4.0).coords[:-1]] + [ende]
        o = lage.ober(*p[0])
        b += [('G0', {'X': p[0][0], 'Y': p[0][1]}), ('G0', {'Z': round(o + .5, 3)}), ('G1', {'Z': round(o - tief, 3), 'F': wz['fz']})]
        b += [('G1', {'X': round(x, 3), 'Y': round(y, 3), 'Z': round(lage.ober(x, y) - tief, 3), 'F': wz['f']}) for x, y in p[1:]]
        b.append(('G0', {'Z': HUB}))
        pos = ende
    return fraesdatei(a, 'Markierung gravieren', wz, b, 'Gravur %.2f mm tief' % GRAVUR)


# ---------------------------------------------------------------- planing it flat
def begradigen(a, s, pl, lage, ziel, funde):
    wz = s['wz']
    if len(lage.karte) < 12:
        raise Fehler('Erst abtasten: Ohne Messung weiß die Fräse nicht, wo das Stück hoch ist.')
    R, luft = wz['d'] / 2, TASTER_RING + TASTER_LUFT + wz['d'] / 2
    x0, y0, x1, y1 = pl.weg
    dreh = pl.form.buffer(R * .8).intersection(box(x0 + .02, y0 + .02, x1 - .02, y1 - .02)).difference(unary_union([Point(t).buffer(luft + .05, 96) for t in pl.taster]) if pl.taster else Polygon())          # (where the cutter's middle may go)
    if dreh.is_empty:
        raise Fehler('Dieses Stück liegt nicht da, wo die Fräse hinkommt.')
    fx0, fy0, fx1, fy1 = pl.form.bounds
    h = np.array([lage.H(float(x), float(y)) for x in np.arange(max(fx0 + 3, x0), min(fx1 - 3, x1), 6.0) for y in np.arange(max(fy0 + 3, y0), min(fy1 - 3, y1), 6.0) if dreh.contains(Point(x, y)) and pl.form.contains(Point(x, y))])
    ebene = round(float(np.percentile(h, 5)) - .03, 3)          # (what lies lower stays as a shallow hollow: one deep spot does not cost the whole piece half a millimetre)
    hoch = max(float(h.max()), max(q[2] for q in lage.karte))
    ab = hoch - ebene
    if ab > 4:
        raise Fehler('Die Messung schwankt um %s mm. Da liegt etwas auf dem Stück, oder es ist nicht richtig fest.' % komma(ab, 1))
    ap, bahn = min(1.0, .25 * wz['d']), .75 * wz['d']
    n = max(1, math.ceil(ab / ap - 1e-6))
    b, weg, k0 = [], 0.0, lage.k0
    ys = [round(float(y), 3) for y in np.linspace(dreh.bounds[1] + .001, dreh.bounds[3] - .001, max(2, math.ceil((dreh.bounds[3] - dreh.bounds[1]) / bahn) + 1))]
    eng = dreh.buffer(.06)
    for e in [ebene + (n - 1 - i) * ap for i in range(n)]:
        z, pos = round(e - k0, 3), None
        for i, y in enumerate(ys):
            g = LineString([(dreh.bounds[0] - 1, y), (dreh.bounds[2] + 1, y)]).intersection(dreh)
            stuecke = [(q.coords[0][0], q.coords[-1][0]) for q in getattr(g, 'geoms', [g]) if isinstance(q, LineString) and q.length > .5]
            if e > ebene + 1e-6:          # (the upper levels only where the piece reaches up to them)
                stuecke = [t for q in stuecke for t in _hoch(lage.H, q, y, e, R)]
            for q in sorted(stuecke, reverse=bool(i % 2)):
                von, bis = (round(float(v), 3) for v in ((q[1], q[0]) if i % 2 else q))
                weg += abs(bis - von)
                if pos and math.dist(pos, (von, y)) < 4 * wz['d'] and eng.contains(LineString([pos, (von, y)])):
                    b.append(('G1', {'X': von, 'Y': y, 'Z': z, 'F': wz['f']}))
                else:          # (in on a slope, back, and off)
                    if pos:
                        b.append(('G0', {'Z': SICHER}))
                        b += [('G0', {'X': um[0], 'Y': um[1]}) for um in umweg(pos, (von, y), pl.taster, luft)]
                    r = max(-12.0, min(12.0, bis - von))
                    b += [('G0', {'X': von, 'Y': y}), ('G0', {'Z': round(hoch - k0 + 1.0, 3)}), ('G1', {'Z': round(hoch - k0 + .2, 3), 'F': wz['fz']}), ('G1', {'X': round(von + r, 3), 'Y': y, 'Z': z, 'F': wz['fz'] * 2}), ('G1', {'X': von, 'Y': y, 'Z': z, 'F': wz['f']})]
                b.append(('G1', {'X': bis, 'Y': y, 'Z': z, 'F': wz['f']}))
                pos = (bis, y)
        b.append(('G0', {'Z': SICHER}))
    wache(b, pl, luft)
    ziel.write_bytes(fraesdatei(a, 'Begradigen', wz, b, 'Ebene %.3f gegen den Antastpunkt X%.2f Y%.2f, hoechstens %.2f mm Abtrag' % (ebene - k0, *lage.p0, ab), 'Karte vom %s' % a['karte'].get('zeit')).encode('ascii'))
    lage.plan = round(ebene - k0, 3)
    mulde, rest = h < ebene - .02, pl.form.difference(dreh.buffer(R, 24)).buffer(-.3)
    if not rest.is_empty and rest.area > 30:
        funde.append('Ein schmaler Rand bleibt höher stehen, da kommt der Fräser nicht hin. Brich ihn von Hand.')
    return dict(ecke=(min(p['X'] for c, p in b if c == 'G1' and 'X' in p), min(p['Y'] for c, p in b if c == 'G1' and 'Y' in p)), min=weg / wz['f'] * 1.12 + 1, werkzeug=wz['t'], linien=[],
                bild=dict(ab=round(ab, 2), ebene=ebene, bleiben=[[round(q[0], 2), round(q[1], 2)] for q in lage.karte if not dreh.buffer(R - .5).contains(Point(q[0], q[1]))], mittel=round(float(np.clip(h - ebene, 0, None).mean()), 2), um_loch=[[round(q.centroid.x, 2), round(q.centroid.y, 2), round(max(0.0, lage_h(lage, q.centroid) - ebene), 2) if dreh.buffer(R).contains(q.centroid) else 0.0] for q in pl.loecher], ebenen=n, mulden=round(100 * float(mulde.mean())), mulde_tief=round(float((ebene - h[mulde]).max()) if mulde.any() else 0, 2),
                          flaeche=_pfad(dreh.intersection(pl.form)), bleibt=_pfad(rest)))


def lage_h(lage, p):
    return float(lage.H(float(p.x), float(p.y)))


def wache(b, pl, luft):
    """every move looked at once more, whatever was reckoned before: inside the mill's travel, and never past the tool setter too closely"""
    x0, y0, x1, y1 = pl.weg
    vor = None
    for _, p in b:
        q = (p.get('X', vor and vor[0]), p.get('Y', vor and vor[1]))
        if q[0] is None or q[1] is None:
            continue
        if not (x0 - 1e-6 <= q[0] <= x1 + 1e-6 and y0 - 1e-6 <= q[1] <= y1 + 1e-6):
            raise Fehler('So käme der Fräser aus seinem Verfahrweg.')
        if vor and q != vor and any(LineString([vor, q]).distance(Point(t)) < luft - .02 for t in pl.taster):
            raise Fehler('So käme der Fräser zu nah an den Werkzeugtaster.')
        vor = q


def _hoch(H, s, y, e, R):
    """the parts of a row where the piece reaches above this level"""
    out, an = [], None
    for x in [float(v) for v in np.arange(s[0], s[1] + 3.9, 4.0).clip(max=s[1])]:
        d = any(H(x, y + v) > e - .02 for v in (-R, 0, R))
        if d and an is None:
            an = x
        if not d and an is not None:
            out.append((max(s[0], an - R), min(s[1], x + R)))
            an = None
    if an is not None:
        out.append((max(s[0], an - R), s[1]))
    fertig = []
    for q in out:          # (two that touch are one)
        if fertig and q[0] <= fertig[-1][1] + 1:
            fertig[-1] = (fertig[-1][0], max(q[1], fertig[-1][1]))
        else:
            fertig.append(q)
    return [q for q in fertig if q[1] - q[0] > .5]


# ---------------------------------------------------------------- holes for pins and screws
def bohren(a, s, pl, lage, ziel, funde):
    """each hole in a spiral, with a bit that is thinner than it is; every three millimetres out, so that the chips come out"""
    wz, h = s['wz'], pl.f.get('h') or 0
    luft = TASTER_RING + TASTER_LUFT + wz['d'] / 2
    x0, y0, x1, y1 = pl.weg
    gut, b, weg, pos = [], [], 0.0, None
    for l in sorted(s['loecher'], key=lambda l: (round(l['y'] / 40), l['x'])):
        x, y, d, t = (float(l[k]) for k in ('x', 'y', 'd', 'tiefe'))
        was = 'Loch Ø %s bei %s / %s' % (komma(d), komma(x, 1), komma(y, 1))
        kreis, bahn = Point(x, y).buffer(d / 2, 32), (d - wz['d']) / 2
        if bahn < .15:
            raise Fehler('%s ist zu eng für den Fräser mit %s mm.' % (was, komma(wz['d'])))
        t = min(t, h - RESERVE) if h else t
        if t > wz['l'] - .5:
            raise Fehler('%s wird %s mm tief, der Fräser reicht %s mm.' % (was, komma(t, 1), komma(wz['l'], 1)))
        if not pl.form.buffer(-WAND).contains(kreis):
            funde.append(was + ' liegt zu nah am Rand und fällt weg.')
            continue
        if not (x0 <= x - bahn and x + bahn <= x1 and y0 <= y - bahn and y + bahn <= y1) or any(math.hypot(x - q[0], y - q[1]) - bahn < luft for q in pl.taster):
            funde.append(was + ' erreicht die Fräse nicht und fällt weg.')
            continue
        gleich = [q for q in pl.loecher if q.centroid.distance(Point(x, y)) <= .3]
        if any(2 * math.sqrt(q.area / math.pi) > d + .15 for q in gleich):          # (the same one may be made deeper, not a thin one in a wide one)
            funde.append(was + ' gibt es schon weiter.')
            continue
        if any(q.distance(kreis) < WAND for q in pl.loecher if not any(q is g for g in gleich)) or any(math.hypot(x - q['x'], y - q['y']) < (d + q['d']) / 2 + WAND for q in gut):
            funde.append(was + ' läge zu nah an einem anderen und fällt weg.')
            continue
        gut.append(dict(x=x, y=y, d=d, tiefe=round(t, 2), text=str(l.get('text') or '')[:40]))
        o = lage.ober(x, y)
        kreise = [float(r) for r in np.arange(.45 * wz['d'], bahn - .05, .6 * wz['d'])] + [bahn] if bahn > .5 * wz['d'] else [bahn]          # (a wide hole from the middle outwards)
        b += [('G0', {'X': um[0], 'Y': um[1]}) for um in (umweg(pos, (x + kreise[0], y), pl.taster, luft) if pos else [])]
        b += [('G0', {'X': round(x + kreise[0], 3), 'Y': y}), ('G0', {'Z': round(o + 1.0, 3)}), ('G1', {'Z': round(o + .2, 3), 'F': wz['fz']})]
        z = .2
        while z > -t + 1e-9:
            z1 = max(-t, z - 3.0)
            for k, r in enumerate(kreise):
                if k:
                    b.append(('G1', {'X': round(x + r, 3), 'Y': y, 'Z': round(o + z1, 3), 'F': wz['f'] * .5}))
                pts = ring(x, y, r, z1) if k else wendel(x, y, r, z, z1, .4)
                b += [('G1', {'X': round(u, 3), 'Y': round(v, 3), 'Z': round(o + w, 3), 'F': wz['f'] * .75}) for u, v, w in pts]
                weg += 2 * math.pi * r * (1 if k else (z - z1) / .4 + 1)
            if z1 > -t + 1e-9:
                b += [('G0', {'Z': round(o + 1.0, 3)}), ('G0', {'X': round(x + kreise[0], 3), 'Y': y}), ('G1', {'Z': round(o + z1 + .3, 3), 'F': wz['fz'] * 2}), ('G1', {'X': round(x + kreise[0], 3), 'Y': y, 'Z': round(o + z1, 3), 'F': wz['fz']})]
            z = z1
        b += [('G1', {'X': x, 'Y': y, 'Z': round(o - t, 3), 'F': wz['f']}), ('G0', {'Z': SICHER})]
        pos = (x, y)
    if not gut:
        raise Fehler('Keins dieser Löcher passt auf das Stück. ' + ' '.join(funde)[:200])
    wache(b, pl, luft)
    ziel.write_bytes(fraesdatei(a, 'Loecher', wz, b, '%d Loecher' % len(gut)).encode('ascii'))
    return dict(ecke=(min(p['X'] for c, p in b if c == 'G1' and 'X' in p), min(p['Y'] for c, p in b if c == 'G1' and 'Y' in p)), min=weg / (wz['f'] * .75) * 1.2 + len(gut) * .15, werkzeug=wz['t'], linien=[], bild=dict(neu=gut))


def wendel(cx, cy, r, z0, z1, steigung, grad=12.0):
    out, z, w = [], z0, 0.0
    while z > z1 + 1e-9:
        w += math.radians(grad)
        z = max(z1, z - steigung * grad / 360.0)
        out.append((cx + r * math.cos(w), cy + r * math.sin(w), z))
    for _ in range(int(360 / grad)):          # (once round at the bottom)
        w += math.radians(grad)
        out.append((cx + r * math.cos(w), cy + r * math.sin(w), z1))
    return out


def ring(cx, cy, r, z, grad=12.0):
    return [(cx + r * math.cos(math.radians(g * grad)), cy + r * math.sin(math.radians(g * grad)), z) for g in range(int(360 / grad) + 1)]


def _pfad(g):
    return ''.join('M' + 'L'.join('%g %g' % (round(x, 1), round(y, 1)) for x, y in r.coords[:-1]) + 'Z' for q in getattr(g, 'geoms', [g]) if isinstance(q, Polygon) and not q.is_empty for r in (q.exterior, *q.interiors))


# ---------------------------------------------------------------- the rest of the job's folder
def blatt(a, pl, aus, lage, fertig):
    """einrichten.json, mappe.json and the page for the user, for all files of this job"""
    f, z = pl.f, komma
    rund = f.get('form') in ('rund', 'rohr', 'stab')
    stock = [round(f['d'] if rund else f['l'], 2), round(f['d'] if rund else f['b'], 2), round(f['h'], 2)]
    kopf = dict(stock=stock, stock_ecke=[round(pl.ex, 2), round(pl.ey, 2)])
    d, bits = dict(kopf, dateien={}), {}
    for s, n, r in fertig:
        d['dateien'][n] = dict(kopf, halten='verschraubt (liegt fest auf dem Bett)', origin='Anchor 1, X 0 / Y 0', z_probe='bei X %s / Y %s ab Anker 1 (Oberseite des Opferstücks), KEIN Werkstück darauf' % (z(lage.p0[0]), z(lage.p0[1])),
                               z_probe_versatz=[round(lage.p0[0] - r['ecke'][0], 3), round(lage.p0[1] - r['ecke'][1], 3)], antaststelle=lage.p0, leveling='aus (S08)', winkel='AB (kein L-Winkel auf dem Opferstück)', werkzeug=r['werkzeug'],
                               laufzeit_min=round(r['min'], 1), quelle='vibeFab, opferstueck_cam.py', danach=DANACH[s['art']])
        if r['werkzeug'] != 'Laser':
            bits[str(r['werkzeug'])] = s['wz']['id']
    (aus / 'einrichten.json').write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    m = dict(material='%s, %s × %s × %s mm' % (pl.p.get('material') or 'Opferstück', *(z(v, 1) for v in stock)))
    if bits:
        m['bits'] = bits
    (aus / 'mappe.json').write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding='utf-8')
    wer = ('%s %s' % (pl.p.get('nr') or '', pl.p['name'])).strip()
    t = ['# ' + a['titel'], '', 'Vorbereitet wird **%s** selbst, kein Werkstück liegt darauf. %d %s, zusammen etwa %d min.' % (wer, len(fertig), 'Datei' if len(fertig) == 1 else 'Dateien', max(1, round(sum(r['min'] for _, _, r in fertig)))), '',
         '![Vorschau](vorschau.png)', '', '## Vorher', '', '- Das Stück liegt fest verschraubt auf dem Bett, nichts liegt darauf. L-Winkel und Stifte sind ab.']
    if bits:
        t.append('- Schraubenköpfe mindestens 3 mm tief versenkt. Absaugung an.')
        t += list(dict.fromkeys('- T%s: %s%s.' % (s['wz']['t'], s['wz']['name'], ', Dose ' + s['wz']['dose'] if s['wz'].get('dose') else '') for s, _, r in fertig if r['werkzeug'] != 'Laser'))
    if any(r['werkzeug'] == 'Laser' for _, _, r in fertig):
        t.append('- Schutzbrille und Lasermodul bereitlegen. Die Schutzmanschette vom Lasermodul abnehmen.')
    t += ['', '## Der Reihe nach', '']
    for i, (s, n, r) in enumerate(fertig):
        t += ['### `%s` · %s, etwa %d min' % (n, NAMEN[s['art']], max(1, round(r['min']))), '',
              ('Die Fräse tastet einmal bei X %s / Y %s an.' % (z(lage.p0[0]), z(lage.p0[1])) if not i else 'Es gilt die erste Antastung.') + (' Danach fragt sie nach dem Lasermodul: Schutzbrille auf, Haube zu.' if r['werkzeug'] == 'Laser' else ' Danach fragt sie nach dem Fräser T%s.' % r['werkzeug']), '', DANACH[s['art']], '']
    (aus / 'EINRICHTEN.md').write_text('\n'.join(t), encoding='utf-8')


def vorschau(pl, folge, pfad, neu=(), s=4):
    a, b, c, d = pl.form.bounds
    i = Image.new('RGB', (int((c - a) * s) + 20, int((d - b) * s) + 20), 'white')
    m = ImageDraw.Draw(i)
    P = lambda q: [(10 + (x - a) * s, 10 + (d - y) * s) for x, y in q]
    m.polygon(P(pl.form.exterior.coords), fill=(205, 180, 140), outline=(90, 70, 40))
    for q in pl.loecher:
        m.polygon(P(q.exterior.coords), fill=(45, 45, 45))
    for l in neu:
        m.polygon(P(Point(l['x'], l['y']).buffer(l['d'] / 2).exterior.coords), fill=(30, 90, 200))
    for p, st, _ in folge:
        m.line(P(p), fill=(60, 35, 15) if st else (130, 95, 60), width=2 if st else 1)
    i.save(pfad)


MACHT = {'begradigen': begradigen, 'loecher': bohren, 'markieren': markieren}


def main(ein, aus):
    a, aus = json.loads(Path(ein).read_text(encoding='utf-8')), Path(aus)
    aus.mkdir(parents=True, exist_ok=True)
    funde, fertig = [], []
    try:
        pl = Platte(a)
        lage = Lage(a, pl)
        for s in sorted(a['schritte'], key=lambda s: list(MACHT).index(s['art'])):
            if s['art'] == 'markieren':
                s['auch'] = [l for _, _, r in fertig for l in r['bild'].get('neu') or []]
            n = '%02d_%s.nc' % (len(fertig) + 1, s['art'])
            try:
                fertig.append((s, n, MACHT[s['art']](a, s, pl, lage, aus / n, funde)))
            except Fehler as e:          # (holes that fit nowhere do not take the rest with them)
                if s['art'] != 'loecher' or len(a['schritte']) < 2:
                    raise
                funde.append(str(e).split('. ')[0] + '.')
        if not fertig:
            raise Fehler('Es ist nichts zu tun.')
        blatt(a, pl, aus, lage, fertig)
        r = {}
        for _, _, q in fertig:
            r.update(q['bild'])
        vorschau(pl, [l for _, _, q in fertig for l in q['linien']], aus / 'vorschau.png', r.get('neu') or ())
        r.update(schritte=[dict(art=s['art'], datei=n, min=round(q['min'], 1), wz=s['wz']['id'] if q['werkzeug'] != 'Laser' else 'laser') for s, n, q in fertig], min=round(sum(q['min'] for _, _, q in fertig), 1), antasten=lage.p0, funde=funde[:8],
                 platte=_pfad(pl.form), loch=_pfad(unary_union(pl.loecher)) if pl.loecher else '', box=[round(v, 1) for v in pl.form.bounds])
    except Fehler as e:
        r = dict(fehler=str(e), funde=funde[:8])
    (aus / 'bild.json').write_text(json.dumps(r, ensure_ascii=False), encoding='utf-8')
    print(json.dumps({k: v for k, v in r.items() if k not in ('fein', 'stark', 'schild', 'platte', 'loch', 'flaeche', 'bleibt')}, ensure_ascii=False))


if __name__ == '__main__':
    main(*sys.argv[1:3])

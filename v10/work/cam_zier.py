"""vibeFab: what goes over the part when it is there: letters and a line round the edge, burnt by the laser or cut with a pointed bit, and broken edges (a 45° chamfer). A half of cam_lauf.Lauf, kept in
a file of its own; the letters' geometry is in cam_schrift.

The plan holds what the user wants (e.g. "front right", as big as fits), never what came of it: how big, where, with which bit is worked out here every time and goes back with the result (self.zier).
The laser is vibemill's own: its generator writes the file and its laser checker reads it (vibemill.app.handlaser); how strong and how fast it burns is never
made up here: the values come with the plan (werkstatt_laser: measured on finished jobs or by a test), and without them there is no laser file, only the way to a test.
What vibemill's checker does not look at (does the laser cover the letters and nothing else, is a groove as wide and deep as the letter, is an edge really broken) is measured here, on the wood its own
simulation leaves, against the letters and faces themselves and not against the paths."""
import math

import numpy as np
import shapely
from scipy import ndimage, signal
from shapely import affinity
from shapely.geometry import LineString, Polygon
from shapely.ops import unary_union

import cam_metall as MT
import cam_schrift as SCH
from cam_plan import TEMPO, WO, fund, stichel, tief
from vibemill import fraeser as FR
from vibemill import opferplatte
from vibemill.app import handlaser, rechnen
from vibemill.cam import bahnen

RAND = 2.5          # mm of quiet wood around letters: vibemill's jobs keep the laser that far from every edge
LASER_TIEF = 3.5          # the laser's focus lies 5 mm below its housing: on a floor deeper than this the housing would touch the board (E20261207-02)
TASTER = 70.0          # and the housing is wide: this far from the sensor for the tools' length (the laser was clipped)
TASTER_HOCH = 19.0          # wood that lies higher than this over the bed must keep that distance too: the housing goes down to the sensor beside it
ZEILE = .1          # mm from row to row of the laser, in every job that ever ran here
LANG = 20.0          # mm: deeper under the board's surface the collar of a pointed bit would come down on the wood (it sits some 25 mm above the tip)
LEER = 16.0          # mm: over a gap this wide it is quicker to burn left and right one after the other than to cross it in every row


def spitze(profil):
    """the pointed bits with values for wood: {id: {…}}, as rechnen.werkzeug_fuer gives the flat ones"""
    m, out = rechnen.MATERIAL.get(profil) or {}, {}
    for t in FR.verfuegbar():
        s = (t.get('schnitt') or {}).get('holz')
        if t['typ'] not in ('v', 'fase') or not s:
            continue
        w = {k: t.get(k) or '' for k in ('id', 'name', 'typ', 'd', 'l', 'dose', 'etikett', 'erkennung')}
        w.update(winkel=float(t.get('winkel') or 90), spitze=float(t.get('spitze') or 0), n=s['n'], anzahl=t['bestand']['anzahl'], zustand=t['bestand'].get('zustand', ''), **{k: min(s[k], m.get(k, s[k])) for k in ('f', 'fz', 'ap')})
        w['tief'] = tief(w)
        out[w['id']] = w
    return out


class Zier:
    # ---------------------------------------------------------------- the level faces of the part, from the mesh itself (its edges are straight and round, not steps of a grid)
    def ebenen(self):
        """-> [(z, area)], the biggest first: what lies level and is seen from above, on the board"""
        if self._ebenen is None:
            t = self.t3
            a, b, c = t[:, 0], t[:, 1], t[:, 2]
            f2 = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
            wo = (np.ptp(t[:, :, 2], axis=1) < .002) & (f2 > 1e-9)
            je = {}
            for q in t[wo]:
                je.setdefault(round(float(q[:, 2].mean()), 2), []).append(Polygon(q[:, :2]))
            out = []
            for z, p in je.items():
                g = unary_union([q.buffer(1e-4, join_style='mitre') for q in p])
                for q in getattr(g, 'geoms', [g]):
                    m = q.representative_point()
                    i, j = self.rs.zelle(m.x, m.y)
                    if q.area > 4 and abs(self.S[j, i] - min(z, 0)) < .06:
                        out.append((min(z, 0.0), q.simplify(.002)))
            self._ebenen = sorted(out, key=lambda e: -e[1].area)
        return self._ebenen

    def zier_legen(self):
        """before the paths: every step that writes gets its words laid out, and the steps their order"""
        self.zier, self._ebenen, self._schriften, belegt = {}, None, None, []
        for o in self.ops:
            if o['art'] != 'beschriften':
                continue
            z = self.legen(o, belegt)
            if z:
                self.zier[o['id']] = z
                belegt += z['um']
            o['zuerst'] = bool(z and z['roh'] and o['wie'] == 'laser' and not self.selbst)          # (nothing is milled where the words lie: burnt first, while the board is whole and clean. A thing that is there already is
            # sanded after the milling, and what was burnt before that would be gone)

    # ---------------------------------------------------------------- the words: how big, where
    def legen(self, o, belegt):
        """-> what is written and where it lies on the board: dict(x, y, drehung on the part, hoehe, z: the surface, flaechen, linien on the board, …) or None"""
        F = self.funde
        if o.get('gravur'):
            return self.aus_dem_entwurf(o)
        text = '\n'.join(SCH.zeilen_von(o.get('text')))
        if not text and not o.get('rahmen'):
            F.append(fund('hinweis', 'Hier steht noch nichts.', op=o['id'], kenn='schrift_leer:' + o['id']))
            return None
        if self._schriften is None:
            self._schriften = SCH.lade()
        fase = max([q['breite'] for q in self.ops if q['art'] == 'fase'] or [0])
        rand = max(RAND + fase, o['rahmen'] + 2.3 if o.get('rahmen') else 0)          # (with a line round the edge the words stay inside it)
        ebenen = [(z, q) for z, q in self.ebenen() if q.area > 60]
        if not ebenen:
            F.append(fund('stopp', 'Oben ist keine ebene Fläche zum Beschriften.', op=o['id'], wege=[('Schrift weg', [dict(was='weg', op=o['id'])])], kenn='schrift_eben:' + o['id']))
            return None
        dreh = o['drehung'] if o.get('drehung') is not None else int(round(-self.dz / 90.0)) * 90 % 360          # (nothing said: read from the front of the mill)
        z = dict(op=o, drehung=dreh, text=text, um=[], flaechen=[], linien=[], box=[0, 0, 0, 0], x=0.0, y=0.0, hoehe=0.0, z=ebenen[0][0], fehlt=[])
        if text:
            self.setze(o, z, text, ebenen, rand, belegt)
        else:
            z['z'] = max(ebenen, key=lambda e: e[1].area)[0]
        if o.get('rahmen'):
            self.rahmen(o, z)
        if not z['flaechen'] and not z['linien']:
            return None
        z['roh'] = z['z'] > -.02
        z['um'] = [q.buffer(1.5) for q in z['flaechen']] + [LineString(l).buffer(1.5) for l in z['linien']]
        return z

    def aus_dem_entwurf(self, o):
        """a laser part of the design (a word, a drawing, drawn as a thin body on this part): its shape as it is, at its own place"""
        F, g = self.funde, next((g for g in self.plan.get('gravuren') or [] if g['teil'] == o['gravur']), None)
        if not g or not g.get('tri'):
            F.append(fund('hinweis', '%s gibt es im Entwurf nicht mehr.' % o['name'], op=o['id'], wege=[('Weg damit', [dict(was='weg', op=o['id'])])], kenn='gravur_weg:' + o['id']))
            return None
        t = self.zum_brett(g['tri']).reshape(-1, 3, 3)
        f2 = np.abs((t[:, 1, 0] - t[:, 0, 0]) * (t[:, 2, 1] - t[:, 0, 1]) - (t[:, 1, 1] - t[:, 0, 1]) * (t[:, 2, 0] - t[:, 0, 0]))
        q = unary_union([Polygon(d[:, :2]) for d in t[f2 > 1e-7]]).buffer(0)
        teile = [p for p in getattr(q, 'geoms', [q]) if p.area > .002]
        if not teile:
            return None
        auf = sorted(((float(e.intersection(q).area), z, e) for z, e in self.ebenen()), key=lambda k: -k[0])
        if not auf or auf[0][0] < .5 * q.area:
            F.append(fund('stopp', '%s liegt auf keiner ebenen Fläche.' % o['name'], [(*p.representative_point().coords[0], 0) for p in teile[:4]], op=o['id'], kenn='gravur_eben:' + o['id']))
            return None
        _, z0, e = auf[0]
        neben = [p for p in teile if p.difference(e.buffer(.05)).area > .05 * p.area]
        if neben:
            F.append(fund('warnung', '%s ragt über die Fläche hinaus.' % o['name'], [(*p.representative_point().coords[0], z0) for p in neben[:8]], op=o['id'], kenn='gravur_daneben:' + o['id']))
        x0, y0, x1, y1 = q.bounds
        mx, my = self.zu_teil((x0 + x1) / 2, (y0 + y1) / 2)
        hoch = float(np.median([max(p.bounds[2] - p.bounds[0], p.bounds[3] - p.bounds[1]) for p in teile]))          # (small letters burn differently: how big is a single one?)
        return dict(op=o, drehung=0, text=o['name'], um=[q.buffer(1.0)], flaechen=teile, linien=[], box=[x0, y0, x1, y1], x=round(mx, 2), y=round(my, 2), hoehe=round(hoch, 2), z=z0, roh=z0 > -.02, fehlt=[], entwurf=True)

    def setze(self, o, z, text, ebenen, rand, belegt):
        F, wie = self.funde, self._schriften
        satz = lambda h: SCH.setze(wie, o['schrift'], text, h)
        eins = satz(10.0)
        if eins['fehlt']:
            ohne = '\n'.join(''.join(c for c in l if c not in eins['fehlt']) for l in text.split('\n'))
            F.append(fund('hinweis', '%s gibt es in dieser Schrift nicht und fehlt.' % ' '.join(eins['fehlt'][:6]), op=o['id'], wege=[('Weglassen', [dict(was='feld', op=o['id'], feld='text', text=ohne)])], kenn='schrift_zeichen:' + o['id']))
            z['fehlt'] = eins['fehlt']
        if not eins['flaechen'] and not eins['linien']:
            return
        form1 = unary_union([*eins['flaechen'], *(LineString(l) for l in eins['linien'])])
        breit1, hoch1 = eins['box'][2] - eins['box'][0], eins['box'][3] - eins['box'][1]
        grad = (z['drehung'] + self.dz) % 360
        quer = abs(math.cos(math.radians(grad))) < .7
        # ---- the faces as cells of half a millimetre, and what the words take there: where may their middle lie?
        g = .5
        nx, ny = int(math.ceil((self.Lp + 2) / g)), int(math.ceil((self.Bp + 2) / g))
        xs, ys = self.px - 1 + (np.arange(nx) + .5) * g, self.py - 1 + (np.arange(ny) + .5) * g
        X, Y = np.meshgrid(xs, ys)
        frei = {}

        def flaeche(e):          # (the cells of one face the words may cover)
            if e not in frei:
                q = ebenen[e][1]
                shapely.prepare(q)
                m = SCH.enthaelt(q, X, Y)
                for u in belegt:
                    if u.intersects(q):
                        shapely.prepare(u)
                        m &= ~SCH.enthaelt(u, X, Y)
                frei[e] = m
            return frei[e]

        def form(h, um):          # the words at this height with quiet wood around, turned as they lie on the board
            s = affinity.scale(form1, h / 10, h / 10, origin=(0, 0))
            dick = SCH.strichbreite(h) / 2 if eins['linien'] else 0
            return affinity.rotate(s.buffer(um + dick, quad_segs=4), grad, origin=(0, 0))

        def geht(e, h, um=rand):
            """every place on face e where the words fit at this height -> mask of their middle"""
            q = form(h, um)
            k = int(math.ceil(max(abs(v) for v in q.bounds) / g)) + 1
            if 2 * k + 1 > max(nx, ny) * 2 + 8 or q.bounds[2] - q.bounds[0] > self.Lp + 2 or q.bounds[3] - q.bounds[1] > self.Bp + 2:
                return np.zeros((ny, nx), bool)
            U, V = np.meshgrid(np.arange(-k, k + 1) * g, np.arange(-k, k + 1) * g)
            shapely.prepare(q)
            kern = SCH.enthaelt(q, U, V)
            zu = np.pad(~flaeche(e), k, constant_values=True)
            return signal.fftconvolve(zu.astype(np.float32), kern[::-1, ::-1].astype(np.float32), mode='valid') < .5

        innen = lambda m: ndimage.distance_transform_edt(np.pad(m, 1))[1:-1, 1:-1] * g

        def beste(m, h, ziel):          # the allowed place nearest to the wish; a little away from the edges where there is room (half a letter's height)
            luft = np.minimum(innen(m), .5 * h)
            j, i = np.unravel_index(np.argmin(np.where(m, np.hypot(X - ziel[0], Y - ziel[1]) - 1.2 * luft, np.inf)), m.shape)
            return tuple(v if abs(v - q) < .8 * g else q for v, q in zip(ziel, (float(X[j, i]), float(Y[j, i]))))          # (in the middle means exactly in the middle)
        hin = o.get('x') is not None and o.get('y') is not None
        fest = o.get('hoehe')
        if hin:
            mx, my = self.zu_brett(o['x'], o['y'])
        else:
            u, v = WO.get(o.get('wo') or 'mitte', (.5, .5))
            mx, my = self.px + u * self.Lp, self.py + v * self.Bp
        laser = o['wie'] == 'laser'
        hier = next((e for e, (_, q) in enumerate(ebenen) if SCH.enthaelt(q, mx, my)), None)
        wahl = [e for e, (ze, _) in enumerate(ebenen) if ze >= -(LASER_TIEF if laser else LANG)] or list(range(len(ebenen)))
        if hin and hier is not None:
            wahl = [hier] + [e for e in wahl if e != hier]
        else:          # (the face that is biggest; of two alike the upper one)
            gross = max(ebenen[e][1].area for e in wahl)
            wahl.sort(key=lambda e: (-round(ebenen[e][1].area / gross, 1), -ebenen[e][0]))
        wahl = wahl[:4]
        ort = None
        if fest is None:          # as big as looks right on this face: two thirds of its width, a quarter of its depth, and then as it fits
            qb = ebenen[wahl[0]][1].bounds
            w, t = (qb[3] - qb[1], qb[2] - qb[0]) if quer else (qb[2] - qb[0], qb[3] - qb[1])
            teil = .66 if hin or (o.get('wo') or 'mitte') in ('mitte', 'vorn', 'hinten') else .4
            h = min(25.0, 10 * teil * w / max(breit1, .1), 10 * .26 * t * (1.4 if eins['zeilen'] > 1 else 1) / max(hoch1, .1))
            h = max(3.0, round(h * 2) / 2)
            while not ort and h > 2.4:
                for e in wahl:
                    m = geht(e, h)
                    if hin:
                        i, j = int((mx - xs[0]) / g + .5), int((my - ys[0]) / g + .5)
                        if 0 <= i < nx and 0 <= j < ny and m[j, i]:
                            ort = (mx, my, e)
                    elif m.any() and (h <= 5 or innen(m).max() > .3 * h):          # (squeezed in from edge to edge is too big)
                        ort = (*beste(m, h, (mx, my)), e)
                    if ort:
                        break
                h = h if ort else round(h * .9 * 2) / 2 if h > 5 else round(h - .5, 1)
            h = max(h, 2.5)
        else:
            h = float(fest)
            if not hin:
                for e in wahl:
                    m = geht(e, h)
                    if m.any():
                        ort = (*beste(m, h, (mx, my)), e)
                        break
        # ---- where it lies now, exactly: every point of the words (with a little less quiet wood than when we choose) on one face
        if hin and not ort:
            q = affinity.translate(form(h, rand - 1), mx, my)
            e = next((e for e in wahl if ebenen[e][1].buffer(.01).covers(q) and not any(u.intersects(q) for u in belegt)), None)
            if e is not None:
                ort = (mx, my, e)
        if not ort:          # what would help: the nearest place that is free, or smaller words here
            wege, k = [], None
            for e in wahl:
                m = geht(e, h)
                if m.any():
                    x, y = self.zu_teil(*beste(m, h, (mx, my)))
                    wege.append(('Verschieben', [dict(was='ort', op=o['id'], x=round(x, 2), y=round(y, 2))]))
                    break
            klein = h
            while klein > 2.4 and k is None:
                klein = round(klein * .85, 1)
                for e in wahl:
                    m = geht(e, klein)
                    i, j = int((mx - xs[0]) / g + .5), int((my - ys[0]) / g + .5)
                    if (hin and 0 <= i < nx and 0 <= j < ny and m[j, i]) or (not hin and m.any()):
                        k = klein
                        break
            if k:
                wege.append(('Kleiner', [dict(was='feld', op=o['id'], feld='hoehe', zahl=k)]))
            wege.append(('Kleiner', [dict(was='feld', op=o['id'], feld='hoehe', zahl=0), dict(was='feld', op=o['id'], feld='wo', text='mitte')]))
            q = affinity.translate(form(h, 0), mx, my)
            weg = q.difference(ebenen[wahl[0]][1])
            stelle = weg.representative_point() if not weg.is_empty else q.representative_point()
            anders = any(u.intersects(q) for u in belegt)
            loch = weg.is_empty is False and self.umriss_ganz().contains(stelle)
            linie = weg.is_empty and not anders and o.get('rahmen')
            if o.get('rahmen'):          # (the line takes the room: closer to the edge, or none)
                eng = [('Näher an den Rand', [dict(was='feld', op=o['id'], feld='rahmen', zahl=3)]), ('Ohne Linie', [dict(was='feld', op=o['id'], feld='rahmen', zahl=0)])]
                wege = eng + wege if linie else wege + eng
            F.append(fund('stopp', 'Zwei Schriften liegen übereinander.' if anders and weg.is_empty else 'Die Schrift stößt an die Linie am Rand.' if linie else 'Die Schrift liegt über einem Loch oder einer Stufe.' if loch else 'Die Schrift ragt über den Rand.', [(stelle.x, stelle.y, ebenen[wahl[0]][0])], op=o['id'], wege=wege,
                          kenn='schrift_rand:' + o['id']))
            ort = (mx, my, wahl[0])
            z['daneben'] = True
        mx, my, e = ort
        s = satz(h)
        x, y = self.zu_teil(mx, my)
        leg = lambda p: SCH.in_brett(p, z['drehung'], x, y, self.zu_brett)
        z.update(x=round(x, 2), y=round(y, 2), hoehe=round(h, 1), z=ebenen[e][0], box=s['box'], zeilen=s['zeilen'], flaechen=[SCH.flaeche_in_brett(q, z['drehung'], x, y, self.zu_brett) for q in s['flaechen']], linien=[leg(l) for l in s['linien']])

    def umriss_ganz(self):
        """the part's outline with its holes filled"""
        return unary_union([Polygon(q.exterior) for q in self.polys])

    def rahmen(self, o, z):
        """a line round inside the outer edge, as far from it as given; it turns with every bend. Only on one level face"""
        dick = max(.8, SCH.strichbreite(z['hoehe'])) if z['hoehe'] else 1.0
        q = next((q for ze, q in self.ebenen() if abs(ze - z['z']) < .02 and q.area > 60), None)
        ringe = SCH.rahmen(Polygon(q.exterior), o['rahmen'], dick) if q is not None else []
        gut = [r for r in ringe if q.buffer(.01).covers(LineString(r).buffer(dick / 2 + .8))]
        if not ringe or len(gut) < len(ringe):
            F, k = self.funde, 'schrift_linie:' + o['id']
            F.append(fund('stopp', 'Für die Linie am Rand ist hier kein Platz.', op=o['id'], wege=[('Näher an den Rand', [dict(was='feld', op=o['id'], feld='rahmen', zahl=3)]), ('Ohne Linie', [dict(was='feld', op=o['id'], feld='rahmen', zahl=0)])], kenn=k))
            return
        z['rand_dick'], z['rahmen'] = dick, gut

    # ---------------------------------------------------------------- which bit, how deep, how fast
    def spitzer(self, o, z=None):
        """the pointed bit of this step with the feeds of its tempo. Nothing chosen: for letters the most pointed one that need not go deeper than 1.5 mm to be as wide as they are"""
        da = stichel(self.wz, o['art'])
        if not da:
            self.funde.append(fund('stopp', 'Dafür ist kein passender Fräser im Bestand.', op=o['id'], wege=[('Lasern statt fräsen', [dict(was='feld', op=o['id'], feld='wie', text='laser')])] if o['art'] == 'beschriften' else [], kenn='stichel:' + o['id']))
            return None
        w = da.get(o.get('werkzeug'))
        if not w:
            reihe = sorted(da.values(), key=lambda w: (w['winkel'], 'metall' in w['id'], abs(w['spitze'] - .3)))
            if o['art'] == 'fase':
                w = reihe[0]
            else:
                b = self.dick(z)
                noetig = lambda w: (b / 2 - w['spitze'] / 2) / math.tan(math.radians(w['winkel'] / 2))
                w = next((w for w in reihe if noetig(w) <= 1.5 and w['spitze'] <= .85 * b), reihe[-1])
        k = TEMPO[o.get('tempo') or 'vorsichtig']
        return dict(w, f=round(w['f'] * k), fz=round(w['fz'] * k))

    def dick(self, z):
        """how wide the widest stroke of the letters is"""
        if z.get('dick') is None:
            if z['flaechen']:
                gross = sorted(z['flaechen'], key=lambda q: -q.area)[:6]
                z['dick'] = 2 * max(float(SCH.mitte(q.simplify(.01), .12)[0][:, 2].max(initial=.1)) for q in gross)
            else:
                z['dick'] = SCH.strichbreite(z['hoehe']) if z['hoehe'] else 1.0
        return z['dick']

    # ---------------------------------------------------------------- letters with the pointed bit
    def schneide(self, o):
        """-> the parts of the step, as bahnen() wants them"""
        z = self.zier.get(o['id'])
        if not z:
            return []
        w = self.spitzer(o, z)
        if not w:
            return []
        z['w'] = w
        if z['z'] < -LANG:
            self.funde.append(fund('stopp', 'So tief unten kommt der spitze Fräser nicht hin.', op=o['id'], wege=[('Verschieben', [dict(was='feld', op=o['id'], feld='wo', text='mitte')])], kenn='schrift_tief:' + o['id']))
        if z.get('daneben'):
            return []
        s, steil = w['spitze'] / 2, 1 / math.tan(math.radians(w['winkel'] / 2))
        flach_genug = getattr(self, 'gruppe', 'holz') in ('alu', 'messing')          # (in metal three tenths are deep enough to read and to feel)
        tiefe, wege = min(o.get('tiefe') or (.3 if flach_genug else 1.5 if w['winkel'] < 60 else w['tief']), w['tief']), []
        if z['flaechen']:
            fein = float(np.percentile(np.concatenate([SCH.mitte(q.simplify(.01), .12)[0][:, 2] for q in sorted(z['flaechen'], key=lambda q: -q.area)[:8]]), 15)) * 2
            if fein < .75 * w['spitze']:
                hoch = lambda k: round(min(120, z['hoehe'] * k) * 2) / 2
                self.funde.append(fund('hinweis', 'So klein werden die Buchstaben mit diesem Fräser klobig.', op=o['id'], wege=[('Dünne Schrift', [dict(was='feld', op=o['id'], feld='schrift', text='linie')]), ('Größer', [dict(was='feld', op=o['id'], feld='hoehe', zahl=hoch(1.4))])],
                                       kenn='schrift_fein:' + o['id']))
            wege += SCH.furchen(z['flaechen'], w['winkel'], w['spitze'], tiefe, w['tief'], w['ap'])
            z['ziel_tief'] = tiefe
        linien = [(l, SCH.strichbreite(z['hoehe'])) for l in z['linien']] + [(l, z['rand_dick']) for l in z.get('rahmen', [])]
        for l, b in linien:          # (a line: as deep as it takes to be this wide)
            t = min(w['tief'], o.get('tiefe') or (max(.1, min(.3, (b / 2 - s) * steil)) if flach_genug else max(.2, min(1.2, (b / 2 - s) * steil))))
            n = max(1, int(math.ceil((t - 1e-9) / w['ap'])))
            for k in range(1, n + 1):
                wege.append([(x, y, -t * k / n) for x, y in l])
            z['linie_tief'] = max(z.get('linie_tief', 0), t)
        z['wege'], b = wege, self.ritze(w, wege, z['z'])
        self.stanze(w, wege, z['z'])
        return [('Beschriften', b)] if b.befehle else []

    def ritze(self, w, wege, z0):
        """ways of the pointed bit as moves: down with the plunging feed, along with the other, and where the way itself goes down steeply no faster downwards than plunging"""
        b = bahnen.Bahn(w, self.rs, self.R)
        for p in wege:
            b.anfahren(p[0][0], p[0][1], round(z0 + p[0][2], 4))
            for a, c in zip(p, p[1:]):
                ab, l = a[2] - c[2], math.dist(a, c)
                b.linie([(c[0], c[1], round(z0 + c[2], 4))], round(min(w['f'], w['fz'] * l / ab)) if ab > .01 else None)
        if b.befehle:
            b.hoch()
        return b

    def stanze(self, w, wege, z0):
        """the same ways taken out of the target height field: vibemill's checker then holds the file against them, cell by cell"""
        S, rs, res = self.SF, self.rs, self.res
        steil = 1 / math.tan(math.radians(w['winkel'] / 2))
        for p in wege:
            for a, c in zip(p, p[1:]):
                r = w['spitze'] / 2 + max(-a[2], -c[2]) / steil + res
                (i0, j0), (i1, j1) = rs.zelle(min(a[0], c[0]) - r, min(a[1], c[1]) - r), rs.zelle(max(a[0], c[0]) + r, max(a[1], c[1]) + r)
                f = np.s_[j0:j1 + 1, i0:i1 + 1]
                X, Y = rs.xs[None, f[1]], rs.ys[f[0], None]
                dx, dy, dz = (c[k] - a[k] for k in range(3))
                l2 = dx * dx + dy * dy
                t = ((X - a[0]) * dx + (Y - a[1]) * dy) / l2 if l2 > 1e-12 else np.zeros((j1 - j0 + 1, i1 - i0 + 1))
                orte = [t]
                if abs(dz) > 1e-6 and l2 > 1e-12:          # (where the way goes down steeply the cone cuts deepest not beside the cell but a little ahead or behind)
                    m = dz / math.sqrt(l2)
                    quer = np.abs((X - a[0]) * dy - (Y - a[1]) * dx) / math.sqrt(l2)
                    orte += [t - quer * m / math.sqrt(steil * steil - m * m) / math.sqrt(l2)] if abs(m) < steil - 1e-6 else [np.full(t.shape, 0.0 if dz > 0 else 1.0)]
                    orte.append(t - math.copysign(1, dz) * np.sqrt(np.maximum((w['spitze'] / 2) ** 2 - quer ** 2, 0)) / math.sqrt(l2))          # (and the flat tip with its rim)
                for t in orte:
                    t = np.clip(t, 0, 1)
                    d = np.hypot(X - a[0] - t * dx, Y - a[1] - t * dy)
                    np.minimum(S[f], z0 + a[2] + dz * t + SCH.kegel(d, w['winkel'], w['spitze']), out=S[f])

    # ---------------------------------------------------------------- letters with the laser
    def brenne(self, o):
        """the rows of pixels of this step, ready for vibemill's laser generator -> its elements, or none (then a finding says why)"""
        z, F = self.zier.get(o['id']), self.funde
        if not z:
            return []
        fraesen = ('Fräsen statt lasern', [dict(was='feld', op=o['id'], feld='wie', text='fraesen')])
        if getattr(self, 'gruppe', 'holz') != 'holz':
            F.append(fund('stopp', 'Auf %s brennt dieser Laser nichts ein.' % MT.NAMEN[self.gruppe] if self.gruppe != 'kunststoff' else 'Kunststoff nicht lasern: Der Rauch ist giftig.', op=o['id'], wege=[fraesen], kenn='laser_material:' + o['id']))
            return []
        flaechen = SCH.als_flaechen(dict(flaechen=z['flaechen'], linien=z['linien']), SCH.strichbreite(z['hoehe']) if z['hoehe'] else 1.0) + [LineString(l).buffer(z['rand_dick'] / 2, quad_segs=8) for l in z.get('rahmen', [])]
        z['brand'] = [q for q in getattr(unary_union(flaechen), 'geoms', [unary_union(flaechen)]) if not q.is_empty]
        if z['z'] < -LASER_TIEF:
            F.append(fund('stopp', 'So tief unten kommt der Laser nicht hin.', op=o['id'], wege=[fraesen], kenn='laser_tief:' + o['id']))
        bild = unary_union(z['brand']).bounds
        taster = [(t[0] - self.versatz[0], t[1] - self.versatz[1], *t[2:]) for t in opferplatte.taster_sperren()]          # (as seen from the corner of what lies there)
        nah = [t for t in taster if math.hypot(max(bild[0] - 5 - t[0], 0, t[0] - bild[2] - 5), max(bild[1] - t[1], 0, t[1] - bild[3])) < TASTER]
        platte = float((opferplatte.eingetragen() or {}).get('dicke_mm') or 0) if self.plan.get('unterlage') == 'platte' else 0.0
        hoch = platte + float((self.plan.get('spannt') or {}).get('hoch') or 0) + self.Tmax > TASTER_HOCH and any(math.hypot(max(t[0] - self.L, 0), max(t[1] - self.B, 0)) < TASTER for t in taster)
        if nah or hoch:
            F.append(fund('stopp', 'Der Laser stößt hier am Taster hinten rechts an.', op=o['id'], wege=[('Verschieben', [dict(was='feld', op=o['id'], feld='wo', text='vorn links')]), fraesen] if not hoch else [fraesen], kenn='laser_taster:' + o['id']))
        wert = self.plan.get('laser') or {}
        if not wert.get('s') or not wert.get('f'):
            F.append(fund('stopp', 'Für %s fehlt noch ein Lasertest.' % (wert.get('holz') or 'dieses Holz'), op=o['id'], wege=[fraesen], kenn='laser_wert:' + o['id'], extra='lasertest'))
            return []
        if wert.get('geschaetzt'):
            F.append(fund('hinweis', '%s ist noch nicht gemessen. Gerechnet ist wie %s, eher hell: Zu hell lässt sich noch einmal lasern, zu dunkel nicht.' % (wert.get('holz') or 'Dieses Holz', wert['geschaetzt']), op=o['id'], kenn='laser_geschaetzt', extra='lasertest'))
        if z.get('daneben'):          # (nothing is burnt beside the part: the finding says so, the page draws where the words would lie)
            return []
        s, f = (wert['klein']['s'], wert['klein']['f']) if wert.get('klein') and 0 < z['hoehe'] < wert['klein']['bis'] else (wert['s'], wert['f'])
        p = float(wert.get('zeile') or ZEILE)
        x0, y0, m = SCH.zeilen(z['brand'], p)
        z['laser'] = dict(s=s, f=f, zeile=p)
        return [dict(name='Schrift' if not k else 'Schrift, Teil %d' % (k + 1), zeilen=[bytes(r) for r in m[a:b, c:d]], x0=round(x0 + c * p, 4), y0=round(y0 + a * p, 4), p=p, nx=d - c, ny=b - a, f=float(f), z=float(z['z']), S=[0.0, float(s)])
                for k, (a, b, c, d) in enumerate(SCH.bloecke(m, int(LEER / p)))]

    def laserdatei(self, kopf, ops):
        """one file for the laser, written by vibemill's generator and read again by its laser checker -> (text, [(first line, op id)], what the checker says, minutes)"""
        els = [(o, el) for o in ops for el in self.zier[o['id']]['elemente']]
        g = handlaser.Gcode(kopf)
        g.zeile('')
        g.zeile('(=== Beschriften - Laser ===)')
        g.laser_an(*g.erster_punkt(els[0][1]), els[0][1]['z'])
        wo = []
        for o, el in els:
            wo += [(len(g.z) + 1, o['id'])] if not wo or wo[-1][1] != o['id'] else []
            g.element(el)
        g.laser_aus()
        for z in handlaser.ende_zeilen():
            g.zeile(z)
        soll = dict(elemente=[dict({k: v for k, v in el.items() if k != 'zeilen'}, daten=b''.join(el['zeilen'])) for _, el in els], rohling=[self.L, self.B, self.Tmin], schnitt=None, stege=[], laser_z=els[0][1]['z'])
        return g.text(), wo, soll, g.zeit_min()

    # ---------------------------------------------------------------- broken edges
    def kanten(self, o, steht):
        """a 45° chamfer along every edge that falls off, with the 90° bit: its flank makes the chamfer, its tip runs a little lower and beside it, in the wood that goes anyway. Before the cut-out, so the
        fibres are still held from both sides. steht: the wood as the steps before have left it"""
        w = self.spitzer(o)
        if not w:
            return []
        c, s, res, rs = float(o['breite']), w['spitze'] / 2, self.res, self.rs
        S, wege, gesamt, stellen, reibt, self.gebrochen = self.S, [], 0.0, [], [], []
        hoch, r = (w['d'] - w['spitze']) / 2 / math.tan(math.radians(w['winkel'] / 2)), w['d'] / 2          # (so far up from its tip the bit cuts; above that it is smooth shank)
        innen = self.innen if self.innen is not None else self.teil
        for z0, q in self.ebenen():
            if z0 < -LANG:
                continue
            for ring, hinaus in [(q.exterior, 1), *((g, -1) for g in q.interiors)]:
                flaeche = Polygon(ring)
                if flaeche.area < .3:
                    continue
                # what lies beside the edge: how far down it goes there, and whether that is outside the part
                L = ring.length
                n = max(8, int(math.ceil(L / .5)))
                am = shapely.get_coordinates(shapely.line_interpolate_point(ring, np.linspace(0, L, n, endpoint=False)))
                neben = flaeche.buffer(hinaus * (.15 + 1.5 * res), quad_segs=4)
                aussen = [g for g in getattr(neben, 'geoms', [neben]) if not g.is_empty]
                if not aussen:
                    continue
                r2 = unary_union([g.exterior for g in aussen])
                dr = shapely.get_coordinates(shapely.line_interpolate_point(r2, shapely.line_locate_point(r2, shapely.points(am))))
                i, j = (np.clip(((dr[:, k] - v) / res).astype(int), 0, m - 1) for k, v, m in ((0, rs.gx0, rs.nx), (1, rs.gy0, rs.ny)))
                ab = z0 - S[j, i]
                draussen = ~innen[j, i]
                will = (ab > .3) & (draussen if o.get('kanten') != 'ueberall' else True)
                if not will.any():
                    continue
                cc = min(c, float(np.min(ab[will])) - .02)          # (a step that is lower than the chamfer is wide: only as wide as it is deep)
                t = min(cc + .2, float(np.min(ab[will])) - .02, w['tief'] if cc < w['tief'] else cc)
                t = max(t, cc)
                paesse, gaenge = max(1, int(math.ceil((t - 1e-9) / w['ap']))), []          # (gaenge: how deep, and how far outwards from the edge the bit's middle runs)
                for k in range(1, paesse + 1):
                    tk = t * k / paesse
                    gaenge.append((tk, s + tk - cc))
                    if k < paesse and t > hoch - .03:          # (a chamfer wider than its edge is long: first goes the wood the shank would rub along in the last lap)
                        m = int(math.ceil((t - tk) / 1.0))
                        gaenge += [(tk, s + tk - cc + (t - tk) * q / m) for q in range(1, m + 1)]
                baum = shapely.STRtree(shapely.points(am))
                gemacht, mess = 0.0, will.copy()          # (mess: where the edge is measured afterwards; not where the bit cannot get, that has a finding of its own)
                for k, (tk, raus) in enumerate(gaenge, 1):
                    weg = flaeche.buffer(hinaus * raus, join_style='mitre' if hinaus > 0 else 'round', mitre_limit=3.0, quad_segs=16)
                    for g in getattr(weg, 'geoms', [weg]):
                        if g.is_empty or g.exterior.length < .2:
                            continue
                        ring_k = g.exterior.simplify(.004)
                        pk = shapely.get_coordinates(shapely.segmentize(ring_k, .4))
                        if shapely.is_ccw(ring_k) == (hinaus > 0):          # (climbing: clockwise round the part, the other way in a pocket)
                            pk = pk[::-1]
                        nah = baum.nearest(shapely.points(pk))
                        ok = will[nah] & self.passt_kegel(pk, z0 - tk, w, q, cc)
                        l = np.linalg.norm(np.diff(pk, axis=0), axis=1)
                        if k == len(gaenge):
                            if t > hoch - .03:
                                reibt += self.schaft(pk, will[nah], steht, z0 - t + hoch, flaeche, [hinaus * a for q, a in gaenge[:-1] if q > t - hoch], s + min(q for q, _ in gaenge) - (t - hoch), r)
                            gesamt += float(l[will[nah][1:]].sum())
                            gemacht += float(l[(ok[1:] & ok[:-1])].sum())
                            schlecht = will[nah] & ~ok
                            if schlecht.any():
                                stellen += [(*pk[a], z0) for a, _ in SCH._laeufe(schlecht)][:4]
                                for i in np.unique(nah[schlecht]):
                                    mess[(i + np.arange(-4, 5)) % n] = False
                        if ok.all():
                            wege.append((z0, np.column_stack([pk, np.full(len(pk), -tk)])))
                        else:
                            if ok[0] and ok[-1]:          # (a run over the ring's beginning is one)
                                a = int(np.flatnonzero(~ok)[-1]) + 1
                                pk, ok = np.vstack([pk[a:-1], pk[:a + 1]]), np.concatenate([ok[a:-1], ok[:a + 1]])
                            for a, b in SCH._laeufe(ok):
                                if b - a > 2:
                                    wege.append((z0, np.column_stack([pk[a:b], np.full(b - a, -tk)])))
                if gemacht:
                    self.gebrochen.append(dict(z=z0, ring=ring, flaeche=q, c=cc, will=mess, am=am))
        z = dict(op=o, w=w)
        self.zier[o['id']] = z
        if reibt:
            self.funde.append(fund('stopp', 'Für eine so breite Fase muss das Holz daneben schon weg sein.', reibt[:8], op=o['id'], wege=[('Schmaler', [dict(was='feld', op=o['id'], feld='breite', zahl=w['tief'])])], kenn='fase_schaft:' + o['id']))
        if not wege:          # (from below the part still sits in its board: only what is hollow there has edges)
            rand = self.plan.get('von_unten') and o.get('kanten') != 'ueberall'
            self.funde.append(fund('hinweis', 'Der Rand steckt noch im Brett. Brich ihn von oben.' if rand else 'Hier gibt es keine Kante zum Brechen.', op=o['id'], kenn='fase_leer:' + o['id'],
                                   wege=([('Kanten innen', [dict(was='feld', op=o['id'], feld='kanten', text='ueberall')])] if rand else []) + [('Schritt weg', [dict(was='weg', op=o['id'])])]))
            return []
        if stellen:
            self.funde.append(fund('hinweis', '%s kommt der Fasenfräser nicht an die Kante.' % ('An einer Stelle' if len(stellen) == 1 else 'An %d Stellen' % len(stellen)), stellen[:8], op=o['id'], kenn='fase_eng:' + o['id'],
                                   wege=[('Schmaler', [dict(was='feld', op=o['id'], feld='breite', zahl=round(max(.3, c * f), 1))]) for f in (.7, .4) if c > .35] + ([('Nur der Rand', [dict(was='feld', op=o['id'], feld='kanten', text='aussen')])] if o.get('kanten') == 'ueberall' else [])))
        b = bahnen.Bahn(w, rs, self.R)
        for z0, p in wege:
            p = SCH._duenn(p)
            b.anfahren(p[0][0], p[0][1], round(z0 + p[0][2], 4))
            b.linie([(x, y, round(z0 + zz, 4)) for x, y, zz in p[1:]])
            self.stanze(w, [p], z0)
        b.hoch()
        z['breite'], z['laenge'] = c, gesamt
        return [('Kanten brechen', b)]

    def schaft(self, pk, will, steht, z, flaeche, mitten, weit, r):
        """where the smooth shank would run in wood that still stands: within r of its way, higher than z, and not cleared by the laps before (their middles, and how far to both sides they go down to z)"""
        rs, res = self.rs, self.res
        (i0, j0), (i1, j1) = rs.zelle(*(pk.min(axis=0) - r - res)), rs.zelle(*(pk.max(axis=0) + r + res))
        f = np.s_[max(j0, 0):j1 + 1, max(i0, 0):i1 + 1]
        X, Y = np.meshgrid(rs.xs[f[1]], rs.ys[f[0]])
        da = steht[f] > z + .1
        if not da.any() or not will.any():
            return []
        frei = unary_union([shapely.boundary(flaeche.buffer(m, join_style='mitre' if m > 0 else 'round', quad_segs=16)).buffer(weit + res) for m in mitten]) if mitten else Polygon()
        d = shapely.distance(shapely.LineString(pk), shapely.points(X[da], Y[da]))
        schlecht = (d < r - .1) & ~SCH.enthaelt(frei, X[da], Y[da])
        if schlecht.sum() * res * res < .5:          # (a few cells are the grid)
            return []
        nah = shapely.STRtree(shapely.points(pk)).nearest(shapely.points(X[da][schlecht], Y[da][schlecht]))
        nah = np.unique(nah[will[nah]])
        return [(*pk[a], 0) for a in nah[:: max(1, len(nah) // 4)]][:4] if len(nah) > 3 else []

    def passt_kegel(self, pk, zt, w, face, c):
        """may the bit stand here with its tip at zt? Nothing of the part may be in its way but the strip of the edge it is to take -> per point"""
        S, rs, res = self.S, self.rs, self.res
        r = w['d'] / 2
        n = int(math.ceil(r / res)) + 1
        jj, ii = np.mgrid[-n:n + 1, -n:n + 1]
        kern = face.buffer(-(c + .02 + res * .75))          # (what lies further in than the chamfer stays)
        ok = np.ones(len(pk), bool)
        for k, (x, y) in enumerate(pk):
            i, j = rs.zelle(x, y)
            a, b = np.clip(jj + j, 0, rs.ny - 1), np.clip(ii + i, 0, rs.nx - 1)
            d = np.hypot(rs.xs[b] - x, rs.ys[a] - y)
            zu = (d <= r) & (S[a, b] > zt + SCH.kegel(d, w['winkel'], w['spitze']) + .03 + res * .75)
            if zu.any():          # (in the way: allowed only in the strip along this edge, on this face)
                X, Y = rs.xs[b][zu], rs.ys[a][zu]
                streif = SCH.enthaelt(face.buffer(res), X, Y) & ~SCH.enthaelt(kern, X, Y)
                ok[k] = bool(streif.all())
        if self.brett is not None:
            i, j = (np.clip(((pk[:, k] - v) / res).astype(int), 0, m - 1) for k, v, m in ((0, rs.gx0, rs.nx), (1, rs.gy0, rs.ny)))
            ok &= self.grenzen[j, i]
        return ok

    # ---------------------------------------------------------------- measured on the wood vibemill's own simulation leaves
    def zier_pruefen(self, p, F):
        """p: vibemill's checker after all files (its height field, its laser track). -> lines for the report; what is not as it should be goes to F"""
        out, X, Y, h = [], p.X, p.Y, p.h
        res = float(X[0, 1] - X[0, 0])

        def fenster(b, um):
            i0, i1 = (int(np.clip((v - X[0, 0]) / res, 0, X.shape[1] - 1)) for v in (b[0] - um, b[2] + um))
            j0, j1 = (int(np.clip((v - Y[0, 0]) / res, 0, X.shape[0] - 1)) for v in (b[1] - um, b[3] + um))
            return np.s_[j0:j1 + 1, i0:i1 + 1]

        def drin(q, f):
            shapely.prepare(q)
            return SCH.enthaelt(q, X[f], Y[f])
        alle = [q for z in self.zier.values() for q in z.get('brand', [])]
        for z in self.zier.values():
            o = z['op']
            if o['art'] == 'beschriften' and z.get('brand') and z.get('elemente'):
                g = unary_union(z['brand'])
                f = fenster(g.bounds, 6)
                kern, weit = drin(g.buffer(-.08), f), drin(unary_union(alle).buffer(.13), f)
                deckt = float(p.laser[f][kern].mean()) if kern.any() else 1.0
                daneben = int((p.laser[f] & ~weit).sum())
                out.append('Laser deckt die Schrift: %.1f %%, daneben %d Zellen' % (deckt * 100, daneben))
                if deckt < .99 or daneben:
                    F.append(fund('stopp', 'Der Laser trifft die Schrift nicht genau.', op=o['id'], roh=out[-1], kenn='laser_deckt'))
                darunter = h[f][kern]
                if darunter.size and (abs(darunter - z['z']) > .3).mean() > .01:
                    F.append(fund('stopp', 'Nach dem Lasern fräst noch etwas in die Schrift.', op=o['id'], roh='Höhe unter der Schrift %.2f bis %.2f, Soll %.2f' % (darunter.min(), darunter.max(), z['z']), kenn='laser_weg'))
            if o['art'] == 'beschriften' and z.get('wege') and z.get('w'):
                w = z['w']
                teile = z['flaechen'] + [LineString(l).buffer(w['spitze'] / 2 + z.get('linie_tief', 0) * math.tan(math.radians(w['winkel'] / 2))) for l in [*z['linien'], *z.get('rahmen', [])]]
                g = unary_union(teile)
                f = fenster(g.bounds, 3)
                hier, ziel, nah, eng = h[f] - z['z'], self.furche_soll(z, w, X[f], Y[f], res), drin(g.buffer(1.2), f), math.tan(math.radians(w['winkel'] / 2))
                spiel = .12 + .08 / eng          # (the cells of the simulation are .05 wide: on the flank of a groove that much of depth is only the grid)
                zu_viel, zu_wenig = nah & (hier < ziel - spiel), nah & (hier > ziel + spiel)
                aussen = nah & ~drin(g.buffer(w['spitze'] / 2 + .15 * eng + .08), f) & (hier < -.06)
                n = int(drin(g, f).sum())
                out.append('Furchen: %.2f %% zu tief, %.2f %% zu flach, daneben %d Zellen, tiefste Stelle %.2f mm' % (100.0 * zu_viel.sum() / max(n, 1), 100.0 * zu_wenig.sum() / max(n, 1), int(aussen.sum()), -float(hier[nah].min(initial=0))))
                if zu_viel.sum() > .004 * n or zu_wenig.sum() > .01 * n or aussen.sum() > .002 * n:
                    F.append(fund('stopp', 'Die gefräste Schrift stimmt nicht mit den Buchstaben überein.', op=o['id'], roh=out[-1], kenn='furche'))
            if o['art'] == 'fase' and z.get('w'):
                gut = zahl = 0
                tief_, schlecht = 0.0, 1.0          # (schlecht: the worst single edge; a small hole forgotten is not made up for by a long edge)
                for k in self.gebrochen:
                    baum = shapely.STRtree(shapely.points(k['am']))
                    f = fenster(k['ring'].bounds, 1)
                    m = drin(k['flaeche'], f)
                    d = np.full(m.shape, 99.0)
                    d[m] = shapely.distance(k['ring'], shapely.points(X[f][m], Y[f][m]))
                    m = d < k['c'] - .1
                    m[m] = (d[m] > .1) & k['will'][baum.nearest(shapely.points(X[f][m], Y[f][m]))]
                    if not m.any():
                        continue
                    soll = k['z'] - (k['c'] - d[m])
                    ab = h[f][m] - soll
                    gut, zahl, tief_, schlecht = gut + int((np.abs(ab) < .13).sum()), zahl + int(m.sum()), max(tief_, float(-ab.min())), min(schlecht, float((np.abs(ab) < .13).mean()))
                out.append('Gebrochene Kanten: %.1f %% wie verlangt, die schlechteste zu %.1f %%, höchstens %.2f mm zu tief' % (100.0 * gut / max(zahl, 1), 100 * schlecht, tief_))
                if zahl and (gut < .95 * zahl or schlecht < .9 or tief_ > .35):
                    F.append(fund('stopp', 'Die Kanten werden nicht so gebrochen, wie sie sollen.', op=o['id'], roh=out[-1], kenn='fase_falsch'))
        return out

    def furche_soll(self, z, w, X, Y, res):
        """the wood a bit of this shape can leave at best in these letters, worked out from the letters alone: over every point it may stand on as deep as the edge allows, never from the paths"""
        steil, s = 1 / math.tan(math.radians(w['winkel'] / 2)), w['spitze'] / 2
        r = s + w['tief'] / steil
        n = int(math.ceil(r / res)) + 1
        jj, ii = np.mgrid[-n:n + 1, -n:n + 1]
        stempel = SCH.kegel(np.hypot(jj, ii) * res, w['winkel'], w['spitze'])
        ziel = np.zeros(X.shape)
        if z['flaechen']:
            m = np.zeros(X.shape, bool)
            for q in z['flaechen']:
                shapely.prepare(q)
                m |= SCH.enthaelt(q, X, Y)
            d = ndimage.distance_transform_edt(m) * res - res / 2
            t = np.where(m & (d >= s - res), np.clip((d - s) * steil, 0, z['ziel_tief']), -np.inf)
            t = np.where(np.isfinite(t), t, -99.0)
            # (min over all places of: that place's depth, and the cone over it; letter by letter would be the same)
            ziel = np.minimum(0, ndimage.grey_erosion(-t, structure=-stempel))
        if z['linien'] or z.get('rahmen'):
            linien = shapely.MultiLineString([*z['linien'], *z.get('rahmen', [])])
            shapely.prepare(linien)
            d = shapely.distance(linien, shapely.points(X, Y))
            ziel = np.minimum(ziel, np.minimum(0, -z['linie_tief'] + SCH.kegel(d, w['winkel'], w['spitze'])))
        return ziel

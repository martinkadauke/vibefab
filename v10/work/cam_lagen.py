"""vibeFab: a part longer than the mill reaches, milled in several positions of the same sheet. The design says how the sheet lies each time (manufacturing.lagen: werkstatt_umfeld reads it), everything else is
worked out here: which stretch of the part each position mills, where the seam between two of them runs (across the place with the least to see), and whether the bit reaches everything at all.

One plan, one list of steps, one set of tabs. Position 0 is the whole part, for the eye and for the first proposal; 1, 2 … are what goes to the mill, each with its own zero. To the strategies a position is
nothing but the region the bit's middle may be in (self.grenzen), so none of them needs to know of it; only the cut-out has its laps opened at the region's edge (cam_mass.ausschneiden).

  plan['lagen']    {name, L, B, T, platte, l: [{x, y: the sheet's front left corner from anchor 1, r: the part's rotation there, tx, ty: the part's corner from the sheet's, kehrt: turned by half, neben, notizen}]}
  plan['lage_nr']  0 the whole · 1 … n"""
import math

import numpy as np
from vibemill.cam import bahnen, hoehenfeld, job
from vibemill.cam.bahnen import LUFT

from cam_plan import PlanFehler, komma

UEBER = .5          # (mm) so far beyond half the bit's width two neighbours overlap at the seam: each has then cut its own side of it completely


class Lagen:
    def lagen_ein(self, eingespannt):
        """sheet, side up, turn and place come from the design; before the first proposal, for the bits hang on them"""
        p = self.plan
        self.lagen, self.nr = p.get('lagen'), int(p.get('lage_nr') or 0) if p.get('lagen') else 0
        if not self.lagen:
            return
        if self.lagen.get('fehler'):
            raise PlanFehler(self.lagen['fehler'])
        q = self.lage_da = self.lagen['l'][max(0, self.nr - 1)]
        p['brett'] = dict(id='', name=self.lagen.get('name') or '', L=self.lagen['L'], B=self.lagen['B'], T_min=self.lagen['T'], T_max=self.lagen['T'], fehlt=[], umriss=[])
        p['unterlage'], p['lage'] = 'platte' if self.lagen.get('platte') else p.get('unterlage'), dict(x=q['tx'], y=q['ty'])
        self._eingespannt = eingespannt
        eingespannt(p, q)

    def lagen_zonen(self, D, dmax):
        """-> (the positions from the left or front end of the sheet to the other, what each reaches along that way, the seams between them, the axis), all counted on the sheet as it lies in the first position"""
        l, K = self.lagen['l'], (('x', 'tx', self.lagen['L'], job.X_MIN_MITTE, job.X_MAX_MITTE), ('y', 'ty', self.lagen['B'], job.Y_MIN_MITTE, job.Y_MAX_MITTE))

        def reicht(q, a):
            k, _, breit, lo, hi = K[a]
            lo, hi = lo - q[k], hi - q[k]
            return (breit - hi, breit - lo) if q.get('kehrt') else (lo, hi)
        t, _ = hoehenfeld.ausrichten(self.tri, *self._seite(l[0]))
        gross, ab = [float(t[:, :, k].max()) for k in range(3)], [l[0]['tx'], l[0]['ty']]
        weg = max(D, dmax) / 2 + .1          # (so far beside the part the bit's middle has to come)
        braucht = lambda a: (ab[a] - weg, ab[a] + gross[a] + weg)
        zu_lang = [gross[a] + 2 * weg > K[a][4] - K[a][3] for a in (0, 1)]
        if all(zu_lang):
            raise PlanFehler('Das Teil ist in beide Richtungen länger, als die Fräse reicht (%s × %s mm). Das geht auch in Lagen nicht.' % (komma(gross[0], 0), komma(gross[1], 0)))
        # (along the way it is too long for one position; is it so nowhere, along the way the sheet is moved)
        a = zu_lang.index(True) if any(zu_lang) else max((0, 1), key=lambda a: max(reicht(q, a)[0] for q in l) - min(reicht(q, a)[0] for q in l))
        quer, seiten = 1 - a, (('links', 'rechts'), ('vorn', 'hinten'))
        for i, q in enumerate(l):          # (across the way it is moved every position has to reach all of it)
            (lo, hi), (von, bis) = reicht(q, quer), braucht(quer)
            for fehlt, s in ((lo - von, 0), (bis - hi, 1)):
                if fehlt > .02:
                    s = 1 - s if q.get('kehrt') else s
                    raise PlanFehler('In Lage %d kommt die Fräse %s nicht weit genug, es fehlen %s mm. Leg das Werkstück so viel weiter nach %s.' % (i + 1, seiten[quer][s], komma(math.ceil(fehlt * 10) / 10, 1), seiten[quer][1 - s]))
        reihe = sorted(range(len(l)), key=lambda i: sum(reicht(l[i], a)))
        r, u, (von, bis) = [reicht(l[i], a) for i in reihe], dmax / 2 + UEBER, braucht(a)
        for fehlt, s, i in ((r[0][0] - von, 0, reihe[0]), (bis - r[-1][1], 1, reihe[-1])):
            if fehlt > .02:
                s = 1 - s if l[i].get('kehrt') else s
                raise PlanFehler('In Lage %d ragt das Teil %s %s mm aus dem Bereich der Fräse. Leg das Werkstück in dieser Lage so viel weiter nach %s, oder nimm eine Lage mehr.' % (i + 1, seiten[a][s], komma(math.ceil(fehlt * 10) / 10, 1), seiten[a][1 - s]))
        for i, (vor, nach) in enumerate(zip(r, r[1:])):
            if nach[0] + u > vor[1] - u:
                raise PlanFehler('Zwischen Lage %d und Lage %d bleibt ein Streifen, den keine erreicht. Verschieb das Werkstück um %s mm weniger, oder nimm eine Lage mehr.' % (reihe[i] + 1, reihe[i + 1] + 1, komma(math.ceil((nach[0] - vor[1] + 2 * u) * 10) / 10, 1)))
        return reihe, r, [self._naht(t, gross, a, ab[a], nach[0] + u, vor[1] - u, u + dmax / 2) for vor, nach in zip(r, r[1:])], a

    def _seite(self, q):
        p = dict(lage={})
        self._eingespannt(p, q)
        return p['seite'], p['lage']['drehung']

    def _naht(self, t, gross, a, ab, lo, hi, um):
        """where between lo and hi the seam runs: across as little as possible of what is milled into the part, and as far as may be from the ends of both reaches"""
        res = 1.0
        top, _ = hoehenfeld.rastern(t, 0.0, 0.0, res, int(math.ceil(gross[0])), int(math.ceil(gross[1])))
        neu = (np.nan_to_num(top, nan=-9.0) < gross[2] - .04).sum(axis=0 if a == 0 else 1)          # (cells per millimetre along the way that are not simply its top)
        lo, hi = max(lo, ab), min(hi, ab + gross[a])
        orte = np.arange(math.ceil(lo), math.floor(hi) + 1) if hi - lo >= 1 else np.array([(lo + hi) / 2])
        n = int(math.ceil(um))
        teuer = [float(neu[max(0, int(o - ab) - n):max(0, int(o - ab) + n + 1)].sum()) for o in orte]
        return round(float(min(zip(teuer, abs(orte - (lo + hi) / 2), orte))[2]), 2)

    def lagen_masken(self, X, Y, L, B, D, dmax, tief, kanal_m, teil, res):
        """-> (where the bit's middle may be, the zero against anchor 1); self.zone: the cells this position answers for"""
        reihe, r, naht, a = self.lagen_zonen(D, dmax)
        q, C = self.lage_da, (X, Y)[a]
        C = (L, B)[a] - C if q.get('kehrt') and self.nr else C          # (as counted on the sheet of the first position)
        rand, u = [-1e9, *naht, 1e9], dmax / 2 + UEBER
        self.naht, self.naht_achse, frei, self.zone = naht, a, np.zeros_like(teil), np.zeros_like(teil)
        for k, i in enumerate(reihe):
            if self.nr in (0, i + 1):
                frei |= (C >= max(r[k][0], rand[k] - u)) & (C <= min(r[k][1], rand[k + 1] + u))
                self.zone |= (C >= rand[k]) & (C <= rand[k + 1])
                self.letzte = i + 1 == len(reihe) or not self.nr
        frei &= (X >= -D) & (X <= L + D) & (Y >= -D) & (Y <= B + D)
        self.reich = (X + q['x'] >= job.X_MIN_MITTE + 5) & (X + q['x'] <= job.X_MAX_MITTE - 5) & (Y + q['y'] >= job.Y_MIN_MITTE + 5) & (Y + q['y'] <= job.Y_MAX_MITTE - 5)          # (where the probe can come down)
        for n in q.get('neben') or []:
            x0, y0, x1, y1 = n['box']
            self.reich &= ~((X > x0 - 8) & (X < x1 + 8) & (Y > y0 - 8) & (Y < y1 + 8))
        soll = self.zone & (teil & tief | kanal_m & bahnen.scheibe_um(teil, D * .9, res))
        leer = soll & ~bahnen.scheibe_um(frei, min(D, dmax) / 2 + 1.5 * res, res)
        if leer.sum() * res * res > .5:
            j, i = np.argwhere(leer)[0]
            raise PlanFehler('%s kommt die Fräse nicht überall hin, zum Beispiel %s mm rechts und %s mm hinter der Blechecke.' % ('In Lage %d' % self.nr if self.nr else 'Auch so', komma(float(X[j, i]), 0), komma(float(Y[j, i]), 0)))
        return frei, [float(q['x']), float(q['y'])] if self.nr else [0.0, 0.0]

    def tastbar(self):
        return self.reich

    def lagen_grenze(self):
        """where the seams lie on the sheet as it lies now"""
        breit = (self.L, self.B)[self.naht_achse]
        return [round(breit - g if self.lage_da.get('kehrt') and self.nr else g, 1) for g in self.naht]

    def lagentext(self, e, je, alle, P):
        """the lines of the guide about this position, and the zero in every sheet"""
        n, i, q, (vx, vy), l = len(self.lagen['l']), self.nr, self.lage_da, self.versatz, self.lagen
        platte, name = l.get('platte') or 'dem Bett', l.get('name') or 'Das Blech'
        wo = 'Anker 1, Versatz X %.2f / Y %.2f (Ecke vorne links vom Werkstück in Lage %d, so wie es im Entwurf auf %s liegt)' % (vx, vy, i, platte)
        vor = l['l'][i - 2] if i > 1 else None
        md = ['- **Auftrag %d von %d: Lage %d.** Das Teil ist länger, als die Fräse reicht. Darum wird es in %d Lagen gefräst, dazwischen wird das Werkstück %s.' % (i, n, i, n, 'gedreht und neu aufgelegt' if any(k.get('kehrt') for k in l['l']) else 'verschoben')]
        if vor:
            dx, dy = q['x'] - vor['x'], q['y'] - vor['y']
            zug = [t for t in ('%s mm nach %s' % (komma(abs(dx), 1), 'rechts' if dx > 0 else 'links') if abs(dx) > .05 else '', '%s mm nach %s' % (komma(abs(dy), 1), 'hinten' if dy > 0 else 'vorn') if abs(dy) > .05 else '') if t]
            md.append('- **Erst wenn Lage %d fertig ist:** Werkstück lösen, Späne und altes Klebeband weg, %s, neu festkleben und festschrauben.' % (i - 1, 'um eine halbe Drehung flach drehen und so auflegen wie im Entwurf' if bool(q.get('kehrt')) != bool(vor.get('kehrt')) else 'genau ' + ' und '.join(zug) + ' schieben' if zug else 'genauso wieder auflegen'))
            md.append('- Ob beide Lagen genau aneinander passen, hängt nur davon ab, wie genau das Werkstück jetzt liegt. An der Naht bleibt sonst eine feine Stufe.')
        if i < n:
            md.append('- **Danach nichts abbrechen:** Das Teil hängt noch am Rest. Erst Lage %d schneidet es ganz aus.' % n)
        md += ['- ' + str(t) for t in (q.get('notizen') or [])[:6]]
        md += ['- **Kein Anschlagen am Winkel:** Der Nullpunkt kommt aus dem Entwurf. Die Ecke vorne links vom Werkstück liegt %s mm %s und %s mm %s Anker 1.' % (komma(abs(vx), 2), 'rechts von' if vx >= 0 else 'links von', komma(abs(vy), 2), 'hinter' if vy >= 0 else 'vor')]
        for d in alle:
            b = e['dateien'][d['datei']]
            b.update(origin=wo, winkel='ab: Das Werkstück liegt so, wie es der Entwurf zeigt', stock=[round(self.L, 2), round(self.B, 2), round(self.Tmin, 2)])
            je[d['datei']] = je[d['datei']].replace('Set Origin: Anchor 1, X 0 / Y 0 (S04)', 'Nullpunkt: ' + wo).replace('ab Brettecke', 'ab der Ecke vom Werkstück')
        letzte = alle[-1]['datei']
        if i < n:
            e['dateien'][letzte]['danach'] = 'Lage %d ist fertig. Das Teil hängt noch am Rest: nichts abbrechen. Weiter mit dem Auftrag für Lage %d.' % (i, i + 1)
        e['checkliste'] = ['Das Werkstück liegt in Lage %d: Ecke vorne links %s mm %s Anker 1' % (i, komma(abs(vx), 1), 'rechts von' if vx >= 0 else 'links von'), 'Nichts steht im Weg, auch wenn Bett und Kopf ganz außen sind'] + [c for c in e.get('checkliste') or [] if 'inkel' not in c]
        return md

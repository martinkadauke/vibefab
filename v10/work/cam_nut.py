"""vibeFab: grooves and countersinks whose sides slope exactly as a pointed bit does: the fold line in a sheet, the seat of a screw head. A ball bit cannot get to the bottom of them and a flat one leaves steps, but the
90° bit fits their sides as a key fits its lock. A part of cam_lauf.Lauf in a file of its own, as cam_kugel is.

The bit goes round at the edge of where it may be, one thin level after the other. Its side then lies in the finished flank from the first lap to the last, and what it takes is the slice on its inner side; its tip, thin as
it is, never carries more than a level. What stands in the middle of a flat bottom goes in laps further inside."""
import math

import numpy as np
from scipy import ndimage
from shapely.geometry.polygon import orient

import cam_kugel
import cam_schrift as SCH
from vibemill.cam import bahnen

GLEICH = 5.0          # (degrees) so far the slope may be off the bit's own angle
NUTZEN = 4.0          # (mm²) less of such a slope than that is not worth a bit of its own


def spitzen(wz):
    return {i: w for i, w in wz.items() if w.get('typ') == 'fase'}


def last(w):
    """what counts as a full cut for its side: the level it may take, over the middle of its width"""
    return w['ap'] * (w['spitze'] + w['d']) / 2


class Nut:
    def kerbzellen(self, w):
        """the cells of the part that slope as this bit does"""
        m, g, _ = self.schraegen(alle=True)
        return ndimage.binary_opening(m & (np.abs(np.degrees(np.arctan(1 / np.maximum(g, 1e-6))) - w['winkel'] / 2) < GLEICH), np.ones((3, 3)))

    def lohnt_kerben(self):
        """-> the bit such slopes want, or None"""
        for w in sorted(spitzen(self.wz).values(), key=lambda w: -w['d']):
            if float(self.kerbzellen(w).sum()) * self.res ** 2 > NUTZEN:
                return w
        return None

    def kerben(self, o, w, rest):
        """the step's path, and into rest what stands after it -> [(title, path)]"""
        m, rs, res, r, S = self.kerbzellen(w), self.rs, self.res, w['d'] / 2, self.SZ
        if not m.any():
            return []
        ziel = m | (self.teil & self.brett & (S < -.05) & (rest - S > .06) & bahnen.scheibe_um(m, max(1.0, 2 * res), res))          # (and the narrow floor between two of them)
        j, i = np.nonzero(ziel)
        n = int(math.ceil(r / res)) + 4
        f = np.s_[max(0, j.min() - n):j.max() + n + 1, max(0, i.min() - n):i.max() + n + 1]
        kegel = lambda d, _: SCH.kegel(d, w['winkel'], w['spitze'])
        K = np.full(S.shape, bahnen.LUFT, dtype=float)
        K[f] = cam_kugel.cl(S[f], r, res, form=kegel)[0]
        wo = bahnen.scheibe_um(ziel, 1.5 * res, res) & self.grenzen & (K < -.02)
        if not wo.any():
            return []
        b, breit = bahnen.Bahn(w, rs, self.R), .8 * max(w['spitze'], res)
        l, zahl = ndimage.label(wo, np.ones((3, 3)))
        offen = [(q, e) for q, e in enumerate(ndimage.find_objects(l), 1) if e and int((l[e] == q).sum()) * res * res > .3]
        while offen:
            hin = b.pos or (rs.xs[0], rs.ys[0], 0)
            q, e = offen.pop(min(range(len(offen)), key=lambda x: math.hypot(rs.xs[offen[x][1][1]][0] - hin[0], rs.ys[offen[x][1][0]][0] - hin[1])))
            hier = l == q
            tief = float(K[hier].min())
            stufen = [*np.round(np.arange(-o['ap'], tief - 1e-9, -o['ap']), 4)]
            if not stufen or stufen[-1] > tief + 1e-6:
                stufen.append(tief)
            for z in stufen:
                darf = hier & (K <= z + .004)
                boden = darf & (K > z - o['ap'] + .004)          # (here the groove ends on this level: nothing comes after it, so its whole floor is run over)
                ganz = float(boden.sum()) > .3 * float(darf.sum())
                for poly in bahnen.maske_zu_polygonen(darf, rs):
                    k = 0
                    while True:
                        for p in bahnen._polys(poly.buffer(-k * breit) if k else poly):
                            p = orient(p.simplify(.01, preserve_topology=True), 1.0)
                            for ring in [p.exterior, *p.interiors]:
                                if ring.length < .4:
                                    continue
                                pts, cl, _ = bahnen._abtasten(ring, K, rs)
                                weg = bahnen._vereinfachen(np.column_stack([pts, np.maximum(z, cl)]))
                                if b.pos is not None and b.pos[2] is not None and b.pos[2] < bahnen.EILGANG_Z and math.hypot(weg[0][0] - b.pos[0], weg[0][1] - b.pos[1]) < 1.5 * breit + res and z <= b.pos[2] + 1e-6:
                                    b.linie([(weg[0][0], weg[0][1], b.pos[2]), tuple(weg[0])])          # (the next lap lies right beside this one)
                                else:
                                    b.anfahren(*weg[0])
                                b.linie([tuple(v) for v in weg[1:]])
                        k += 1
                        if not ganz or k > 12 or poly.buffer(-k * breit).is_empty:
                            break
            b.hoch()
        steht = -cam_kugel.cl(np.where(wo[f], -K[f], bahnen.LUFT), r, res, form=kegel)[0]
        rest[f] = np.minimum(rest[f], steht + .015)
        return [('Schraege Nuten', b)] if b.befehle else []

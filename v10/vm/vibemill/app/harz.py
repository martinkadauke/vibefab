"""vibeFab: what is poured between two jobs of a board. The order says it (extern.py, [guss]); every picture of the board as it lies then, small or moving, fills the same pockets with the same rule."""
import re

import numpy as np

from .. import extern
from . import bilder

KUPPE = .4          # (mm) the resin stands that much proud of the field round it, until the next job takes it down


def guesse(m, teil):
    """the pours between the jobs of this piece, as their sheets say it (vibemill/extern.py, [guss]) -> [{datei, nach: after how many of its jobs, farbe ('' for a clear coat), tief, sek, tuerme, ring}]. Without them a board would lie there with empty pockets in every job after a pour"""
    alle, out, tuerme, ring = m.get('extern') or [], [], [], 0.0
    for x in alle:
        q = x.get('messen')
        if isinstance(q, dict) and q.get('tuerme'):
            tuerme, ring = [[float(v) for v in t] for t in q['tuerme']], float(q.get('ring_d') or 0)
    for x in alle:
        g = x.get('guss')
        nach = sum(extern.reihe(y['datei']) < extern.reihe(x['datei']) for y in teil['dateien'])
        if isinstance(g, dict) and nach:
            out.append(dict(datei=x['datei'], nach=nach, farbe=str((g.get('farben') or [''])[0]), tief=float(g.get('tief') or 0), sek=60.0 * float(x.get('dauer_min') or 20), titel=str(x.get('titel') or ''), tuerme=tuerme, ring=ring))
    return sorted(out, key=lambda g: extern.reihe(g['datei']))


def taschen(h, g, y, res):
    """which cells this pour fills: what has been cut deeper than the field round it, without the rings the towers stand in -> (mask, height of the field) or None. y: the job before it (its corner is the towers' too)"""
    da = (h > -900) & (h < -.02)
    if g['ring']:
        t = np.asarray(g['tuerme'], dtype=float)
        e = bilder.ins_brett(dict(_x=t[:, 0], _y=t[:, 1], _z=np.zeros(len(t))), y)
        J, I = np.mgrid[:h.shape[0], :h.shape[1]]
        for a, b in zip(e['_x'], e['_y']):
            da &= np.hypot((I + .5) * res - a, (J + .5) * res - b) > g['ring'] / 2 + 1.2
    if not da.any():
        return None
    if g['tief']:          # (its sheet says how deep the deepest pocket is)
        feld = float(np.percentile(h[da], .5)) + g['tief']
    else:          # the highest level a good part of what was cut lies at
        q, n = np.unique(np.round(h[da] * 20), return_counts=True)
        feld = float(q[n > .04 * n.sum()].max()) / 20
    m = da & (h < feld - .3)
    return (m, feld) if m.any() else None


def giesse(h, g, y, res, harz=None):
    """the board after this pour. harz: filled with which cells are resin, in two layers (one colour may be let into another): {farben, i, boden, i2, boden2}"""
    q = taschen(h, g, y, res) if g['farbe'] else None
    if not q:
        return h
    m, feld = q
    if harz is not None:
        if 'i' not in harz:
            harz.update(farben=[], i=np.zeros(h.shape, np.uint8), boden=np.zeros(h.shape, np.float32), i2=np.zeros(h.shape, np.uint8), boden2=np.zeros(h.shape, np.float32))
        if g['farbe'] not in harz['farben']:
            harz['farben'].append(g['farbe'])
        harz['i2'][m], harz['boden2'][m] = harz['i'][m], harz['boden'][m]
        harz['i'][m], harz['boden'][m] = harz['farben'].index(g['farbe']) + 1, h[m]
    h = h.copy()
    h[m] = feld + KUPPE
    return h


def farben(maske_oben, harz, oben, ecken_von):
    """for a mesh of the board's heights (bilder.netz): [(mask of its corners, (r, g, b))] of what is resin to see. ecken_von: cells -> corners"""
    out = []
    for i, f in enumerate(harz.get('farben') or [], 1):
        m = maske_oben & (((harz['i'] == i) & (oben > harz['boden'] + .02)) | ((harz['i'] != i) & (harz['i2'] == i) & (oben <= harz['boden'] + .02) & (oben > harz['boden2'] + .02)))
        if m.any():
            out.append((ecken_von(m) > .5, rgb(f)))
    return out


def rgb(f):
    return tuple(int(f[k:k + 2], 16) for k in (1, 3, 5)) if re.fullmatch(r'#[0-9a-fA-F]{6}', str(f)) else (120, 120, 120)

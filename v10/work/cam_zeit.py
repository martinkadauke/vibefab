"""vibeFab: the jobs of a workpiece as something to move through in time, so the user can see the 3D movement of what happens in a job and not only the end result. Computed once on the compute server as soon as a job exists (werkstatt_zeit.py); the page (vibe-zeit.js) only plays it.

    python3 cam_zeit.py <folder id> <output folder> <job file> [<job file> …]          (compute server, environment cam-py312, vm/ beside it, the milling folders at /nas/CNC)
one <n>.vz1 per job, in the order asked for, and ergebnis.json: {job file: {art, …} or {fehler}}

A job is cut into N steps of the same length. What is written down is not N pictures but, for every spot, when it goes:
  flach   the board as heights: what lies there before the job, then per step the cells that got lower. The page lowers them, or puts them back
  rund    (4th axis) the piece as small cubes, each with the step in which it is cut away. A cube that stays and lies at a surface carries the step in which the bit last went over it: a finishing cut takes
          less than a cube, and is seen all the same. And each says how much of it is filled, before the job and after it (0 to 15): with that the page draws a smooth surface through the cubes, true to
          a hundredth. Most of a piece is all full or all empty: only blocks of 8 x 8 x 8 cubes with something to tell are written down
and where the bit is, four times per step. Every job stands on what the jobs before it left (one run over the files in their order), reckoned as vibemill does it: its reading of the file, its bits, its board."""
import gzip
import json
import math
import os
import re
import struct
import sys
import time
from pathlib import Path

os.environ.setdefault('VIBEMILL_NAS', '/nas')
import cam_job as J          # (it finds vibemill)
import cam_lauf as C
import brett_loecher as BL
import laserton as LT
import numpy as np
from scipy import ndimage
from vibemill.app import bahn, bilder, mappen

N = 1200          # steps: more than the slider has places
FEIN = 4          # places of the bit per step
PHASEN = 4          # a bit's tip lies somewhere in its cell: sixteen places in it are told apart
ZELLEN, WUERFEL = 1800000, 70000000          # how fine: heights a phone draws with ease; cubes in the block, as many as six gigabytes hold here
KLARTON = '#8a5a2c'          # wet wood
FEINST = .15          # mm: finer than this nobody sees in a block (a small board has room for finer: .05)
BLOECKE, BREIT = 40000, 128          # blocks of cubes a phone keeps (80 MB); how many lie side by side in its picture


def unterkante(w, d):
    """how high a bit's edge lies above its tip at the distances d from its middle: vibemill's own form, but a pointed ball with the slope its angle says (vibemill draws every one of them
    as blunt as 27 degrees a side; a bit with 5 degrees would cut into every steep wall)"""
    a = math.radians(float(w.get('winkel') or 0) / 2)
    if w.get('typ') != 'kugel_konisch' or not .01 < a < 1.4:
        return bilder._form(w, d)
    r = max(.1, float(w.get('spitze') or .25))
    bis = r * math.cos(a)          # (where the ball goes over into the cone)
    z = np.where(d <= bis, r - np.sqrt(np.maximum(r * r - d * d, 0)), r * (1 - math.sin(a)) + (d - bis) / math.tan(a))
    return np.where(d <= float(w.get('d') or 3.175) / 2, z, np.inf)


class Form:
    """a bit's lower edge as cells round its tip, for each of the sixteen places the tip can have in its cell. The upper part of a pointed one apart: it seldom cuts, a third of the points is enough for it"""

    def __init__(self, w, res, breit):
        r = float(w.get('d') or 3.175) / 2
        n = int(math.ceil(r / res)) + 1
        j, i = np.mgrid[-n:n + 1, -n:n + 1]
        self.teile, self.rand = [], n
        for q in range(PHASEN):
            for p in range(PHASEN):
                d = np.hypot(i * res - ((p + .5) / PHASEN - .5) * res, j * res - ((q + .5) / PHASEN - .5) * res)
                m = d <= r
                if not m.any():          # (a bit thinner than a cell still cuts the one it stands on)
                    m = (i == 0) & (j == 0)
                    d = np.where(m, 0.0, d)
                ab, hoch = (j[m] * breit + i[m]).astype(np.int64), unterkante(w, d)[m].astype(np.float32)
                g = hoch > 1.5 if w.get('typ') in ('v', 'fase', 'kugel_konisch') else np.zeros(len(hoch), bool)
                self.teile.append(((ab[~g], hoch[~g], 1), (ab[g], hoch[g], 3)))


def punkte(e, wahl, res, werkzeuge):
    """the cutting moves of `wahl` as points -> x, y, z, t, tool number; float32. So close that what stands between two stamps of the bit is below a hundredth, and a slope has no steps to be seen"""
    x, y, z, t = (np.asarray(e[k], dtype=np.float64) for k in ('_x', '_y', '_z', '_t'))
    s = np.nonzero(wahl)[0]
    wz = np.asarray(e['_wz'])[s]
    abstand = np.zeros(len(s))
    for T in np.unique(wz):
        w = werkzeuge.get(int(T)) or {}
        d = float(w.get('d') or 3.175)
        if w.get('typ') in ('v', 'fase', 'kugel_konisch'):          # (what counts is the tip)
            d = min(d, 2 * max(.1, float(w.get('spitze') or .25)))
        abstand[wz == T] = max(res * .6, math.sqrt(.025 * d))
    weit = np.hypot(x[s + 1] - x[s], y[s + 1] - y[s])
    n = np.maximum(1, np.ceil(np.maximum(weit / abstand, np.minimum(np.abs(z[s + 1] - z[s]) / .06, weit / (res * .6))))).astype(np.int64)
    r = np.repeat(np.arange(len(s)), n)
    f = (np.arange(len(r)) - np.repeat(np.cumsum(n) - n, n) + 1) / n[r]
    a = s[r]
    return tuple((q[a] + (q[a + 1] - q[a]) * f).astype(np.float32) for q in (x, y, z)) + (t[a] + (t[a + 1] - t[a]) * f, np.asarray(e['_wz'])[a])


def schneide(h, res, x0, y0, p, schritt, formen, werkzeuge, eps, sag=None):
    """lowers the heights h (rows of y, padded with nothing) along the points p, step by step -> events: (cells, new height) per step that changed anything"""
    ny, nx = h.shape
    x, y, z, _, wz = p
    nah = max([f.rand for f in formen.values()] or [1]) + 1
    rand = 2 * nah          # (a bit whose middle lies as far beside the board as it reaches has its far edge twice as far out: a base can stand at the end of its board, and its channel runs over the edge)
    breit = nx + 2 * rand
    g = np.full((ny + 2 * rand, breit), -np.inf, dtype=np.float32)          # (beside the board nothing can get lower)
    g[rand:-rand, rand:-rand] = h
    fl = g.ravel()
    u, v = (x - x0) / res, (y - y0) / res
    i, j = np.floor(u).astype(np.int64), np.floor(v).astype(np.int64)
    drin = (i >= -nah + 1) & (i < nx + nah - 1) & (j >= -nah + 1) & (j < ny + nah - 1)
    art = np.minimum((np.clip(v - j, 0, .9999) * PHASEN).astype(np.int64), PHASEN - 1) * PHASEN + np.minimum((np.clip(u - i, 0, .9999) * PHASEN).astype(np.int64), PHASEN - 1)
    nr = {T: k for k, T in enumerate(sorted(formen))}
    gruppe = np.array([nr[int(T)] for T in np.unique(wz)], dtype=np.int64)[np.searchsorted(np.unique(wz), wz)] * PHASEN * PHASEN + art if len(wz) else art
    zelle = (j + rand) * breit + i + rand
    o = np.nonzero(drin)[0]
    # points of the same step, bit and cell: only the lowest counts
    k = np.lexsort((z[o], zelle[o], gruppe[o], schritt[o]))
    o = o[k]
    if not len(o):
        return []
    neu = np.ones(len(o), bool)
    neu[1:] = (np.diff(zelle[o]) != 0) | (np.diff(gruppe[o]) != 0) | (np.diff(schritt[o]) != 0)
    o = o[neu]
    s, gr, c, zz = schritt[o], gruppe[o], zelle[o], z[o]
    grenze = np.concatenate([[0], np.nonzero((np.diff(s) != 0) | (np.diff(gr) != 0))[0] + 1, [len(o)]])
    formnr = {k: T for T, k in nr.items()}
    out, da, letzt = [], [], int(s[0])

    def schluss(st):
        if da:
            q = np.unique(np.concatenate(da))
            out.append((st, q, fl[q].copy()))
            da.clear()
    for a, b in zip(grenze[:-1], grenze[1:]):
        if s[a] != letzt:
            schluss(letzt)
            letzt = int(s[a])
            if sag:
                sag(letzt)
        G = int(gr[a])
        for ab, hoch, jedes in formen[formnr[G // (PHASEN * PHASEN)]].teile[G % (PHASEN * PHASEN)]:
            stueck = 20000 * jedes
            for a2 in range(a, b if len(ab) else a, stueck):          # (a long step in pieces: memory)
                cc, zc = c[a2:min(b, a2 + stueck):jedes], zz[a2:min(b, a2 + stueck):jedes]
                idx = (cc[:, None] + ab[None, :]).ravel()
                val = (zc[:, None] + hoch[None, :]).ravel()
                m = val < fl[idx] - eps
                if m.any():
                    idx, val = idx[m], val[m]
                    np.minimum.at(fl, idx, val)
                    da.append(np.unique(idx))
    schluss(letzt)
    h[:] = g[rand:-rand, rand:-rand]
    ev = []
    for st, q, w in out:          # back to the board's own cells
        jj, ii = np.divmod(q, breit)
        m = (jj >= rand) & (jj < ny + rand) & (ii >= rand) & (ii < nx + rand)
        if m.any():
            ev.append((st, (jj[m] - rand) * nx + ii[m] - rand, w[m]))
    return ev


def schnell(infos, werkzeuge, L, B, res, start=None, x0=0.0, y0=0.0, oben=0.0, lage=None):
    """bilder.simulieren, the same answer for a hundredth of the time (a cell is off by at most an eighth of its size)"""
    nx, ny = int(math.ceil(L / res)), int(math.ceil(B / res))
    if start is not None:
        h, laser = start[0].astype(np.float32).copy(), start[1].copy()
    else:
        h, laser = np.full((ny, nx), float(oben), dtype=np.float32), np.zeros((ny, nx), bool)
    for e in infos:
        k, z = np.asarray(e['_art']), np.asarray(e['_z'])
        w = (k == 1) & (np.minimum(z[:-1], z[1:]) < oben)
        if lage is not None:
            w &= np.round(np.asarray(e['_a'])).astype(int) % 360 == lage
        if not w.any():
            continue
        p = punkte(e, w, res, werkzeuge)
        T = np.unique(p[4])
        breit = nx + 4 * (max(int(math.ceil(float((werkzeuge.get(int(t)) or {}).get('d') or 3.175) / 2 / res)) + 1 for t in T) + 1)
        formen = {int(t): Form(werkzeuge.get(int(t)) or {'d': 3.175, 'typ': 'flach'}, res, breit) for t in T}
        schneide(h, res, x0, y0, p, np.zeros(len(p[0]), np.int64), formen, werkzeuge, 0.0)
    return h, laser


def takt(e):
    """the job's clock: (seconds at every point without the changes of the bit, how long it takes)"""
    t = np.asarray(e['_t'], dtype=np.float64)
    dt = np.diff(t, prepend=t[0] if len(t) else 0)
    for q in e.get('ereignisse') or []:
        if q.get('art') == 'wechsel' and 0 <= q['punkt'] + 1 < len(dt):
            dt[q['punkt'] + 1] = max(0.0, dt[q['punkt'] + 1] - bahn.WECHSEL_S)
    t = np.cumsum(dt)
    return t, max(float(t[-1]) if len(t) else 0.0, 1e-6)


def zeiten(duenn, e, t):
    """the clock of a thinned file: vibemill leaves its points out, but the moments it changes a bit at are counted in the whole one"""
    return t if duenn is e or len(duenn['_t']) == len(t) else np.interp(np.asarray(duenn['_t'], dtype=np.float64), np.asarray(e['_t'], dtype=np.float64), t)


def pausen(e):
    """the moments vibemill's clock stands still for a change of the bit (seconds of its clock): with them the page finds the place a running job is at"""
    t = e['_t']
    return [round(float(t[q['punkt']]), 1) for q in e.get('ereignisse') or [] if q.get('art') == 'wechsel' and 0 <= q['punkt'] < len(t)]


def weg(e, dauer):
    """where the bit is, FEIN times per step -> x, y, z (1/100 mm), angle (1/10 degree), number of the bit, laser on"""
    t = np.asarray(e['_t'], dtype=np.float64)
    q = (np.arange(N * FEIN + 1)) * dauer / (N * FEIN)
    aus = [np.clip(np.round(np.interp(q, t, np.asarray(e[k], dtype=np.float64)) * 100), -32000, 32000).astype('<i2') for k in ('_x', '_y', '_z')]
    s = np.clip(np.searchsorted(t, q, side='left') - 1, 0, max(0, len(t) - 2))
    a = np.asarray(e['_a'], dtype=np.float64)[s] if e.get('_a') is not None and len(e['_a']) else np.zeros(len(q))
    return aus + [np.round((a % 360) * 10).astype('<i2'), np.asarray(e['_wz'])[s].astype('<i2'), np.asarray(e['_art'])[s].astype('<i2')]


def fluss(a):
    """an array as its differences, high and low bytes apart: that packs well"""
    a = np.asarray(a).ravel().astype('<i4')
    d = np.diff(a, prepend=0).astype('<i2').view('<u2')          # (wraps round: the page adds up in 16 bits as well)
    return (d & 255).astype(np.uint8).tobytes() + (d >> 8).astype(np.uint8).tobytes()


def packe(pfad, kopf, teile):
    """'VZ1\\0', length of the head, head (JSON, filled up to four bytes), the parts one after the other; gzip"""
    k = json.dumps(dict(kopf, teile=[len(t) for t in teile]), ensure_ascii=False).encode('utf-8')
    k += b' ' * (-len(k) % 4)
    with gzip.open(pfad, 'wb', compresslevel=6) as f:
        f.write(b'VZ1\0' + struct.pack('<I', len(k)) + k)
        for t in teile:
            f.write(t)


def bits(je, eigene, werkzeuge):
    """the sections of a job, for the bar under the slider: name, bit, from step to step"""
    aus = []
    for s in je:
        w = eigene.get(s['T']) or werkzeuge.get(s['T']) or {}
        aus.append(dict(name=s['titel'], art=J.art(s['titel'], s['laser']), T=s['T'], laser=s['laser'], bit='Laser' if s['laser'] else re.sub(r'^Makera\s+', '', str(w.get('name') or '')), d=float(w.get('d') or 3.175), l=float(w.get('l') or 20), typ=w.get('typ') or 'flach',
                        winkel=float(w.get('winkel') or 0), spitze=float(w.get('spitze') or 0), dose=w.get('dose') or ''))
    return aus


# ---------------------------------------------------------------- a board on the bed
def bereich(X, Y, Z, k):
    """where a path really works, [x0, y0, x1, y1], or None"""
    q = np.nonzero((k != 0) & (np.minimum(Z[:-1], Z[1:]) < (.6 if (k == 2).any() else -.05)))[0]
    return [f(np.append(p[q], p[q + 1])) for p, f in ((X, np.min), (Y, np.min), (X, np.max), (Y, np.max))] if len(q) else None


def fenster(X, Y, Z, k, L, B, davor=()):
    """a small job on a big board: the place where it works with some wood round it, [x, y, l, b]; None: show the whole board. All the fineness there is goes into that place (small letters shown in coarse squares look bad). davor: where the jobs before it worked; what they made round this place belongs into the picture"""
    q = bereich(X, Y, Z, k)
    if not q or not L * B > 0:
        return None
    x0, y0, x1, y1 = q
    for a, b, c, d in davor:
        if a < x1 + 8 and c > x0 - 8 and b < y1 + 8 and d > y0 - 8 and (max(c, x1) - min(a, x0)) * (max(d, y1) - min(b, y0)) < .3 * L * B:
            x0, y0, x1, y1 = min(a, x0), min(b, y0), max(c, x1), max(d, y1)
    m = max(12.0, .25 * max(x1 - x0, y1 - y0)) if not davor else 14.0
    x0, y0, x1, y1 = max(0, math.floor(x0 - m)), max(0, math.floor(y0 - m)), min(L, math.ceil(x1 + m)), min(B, math.ceil(y1 + m))
    return [float(x0), float(y0), float(x1 - x0), float(y1 - y0)] if (x1 - x0) * (y1 - y0) < .4 * L * B else None


def orte_davor(ordner, m, teil, n):
    """where the jobs before this one worked, as the board lies for this one: what they made round its place belongs into the picture, and the seam between fine and coarse then runs through untouched wood"""
    x, B, out = teil['dateien'][n], J.brett(teil, teil['dateien'][n]['seite'])[1], []
    for y in teil['dateien'][:n]:
        d = next((q for q in m.get('dateien') or [] if q.get('datei') == y['datei']), {})
        e, _ = J.lies(ordner / 'makera' / y['datei'], {int(w.get('t', 0)): w for w in d.get('werkzeuge') or []}, Path(y['datei']).stem)
        if len(e['_x']) < 2:
            continue
        e = J.ins_brett(e, y)
        q = bereich(*(np.asarray(e[k], dtype=np.float64) for k in ('_x', '_y', '_z')), np.asarray(e['_art']))
        if q:
            out.append(q if y['seite'] == x['seite'] else [q[0], B - q[3], q[2], B - q[1]])
    return out


def nah(teil, n, e, lo, davor=()):
    """that place cut out of the board, for every job on it, also from the other side (turned over the long edge) -> (the jobs, the holes, [x, y, whole length, whole width]) or None: show the whole board.
    e: this job's path as it lies on its board; the 3D and the photos (schaubild_netz.py) take the same place"""
    x = teil['dateien'][n]
    L, B, T = J.brett(teil, x['seite'])
    if not min(L, B, T) > 0 or any(y.get('lage') for y in teil['dateien']) or max(abs(p - q) for p, q in zip(J.brett(teil, 'A'), J.brett(teil, 'B'))) >= .6:
        return None
    aus = fenster(*(np.asarray(e[q], dtype=np.float64) for q in ('_x', '_y', '_z')), np.asarray(e['_art']), L, B, davor)
    if not aus:
        return None
    wx, wy, l, b = aus
    teil = dict(teil, dateien=[dict(y, stock=[l, b, y['stock'][2]], brett=[l, b, y['stock'][2]], ecke=[y['ecke'][0] + wx, y['ecke'][1] + (wy if y['seite'] == x['seite'] else B - wy - b)]) for y in teil['dateien']])
    return teil, [[[p[0] - wx, p[1] - wy] for p in u] for u in lo], [wx, wy, L, B]


def flach(mid, m, ordner, teil, n, werkzeuge, pfad):
    x = teil['dateien'][n]
    d = next(q for q in m['dateien'] if q['datei'] == x['datei'])
    eigene = {int(w.get('t', 0)): w for w in d.get('werkzeuge', [])}
    e, je = J.lies(ordner / 'makera' / x['datei'], eigene, Path(x['datei']).stem)
    if len(e['_x']) < 2:
        return dict(fehler='In dieser Datei steht keine Bewegung.')
    unklar = 'Wie das Brett hier lag, ist nicht sicher. Darum gibt es kein 3D.'
    bis = dict(teil, dateien=teil['dateien'][:n + 1])
    if not hasattr(bilder, 'ins_brett') and J.nachgetragen(ordner, m, {y['datei'] for y in bis['dateien']}):
        return dict(fehler=unklar, warum='vibemill ist älter als die eingetragene Lage')
    if hasattr(bilder, 'lage_pruefen') and all(v > 0 for v in J.brett(bis, x['seite'])):
        warum = bilder.lage_pruefen(bilder.brett_seiten(bis), [bilder.ins_brett(bahn.lesen(ordner / 'makera' / y['datei']), y) for y in bis['dateien']], werkzeuge)
        if warum:
            return dict(fehler=unklar, warum=warum)
    ganz = bahn.lesen(ordner / 'makera' / x['datei'])
    t, dauer = takt(ganz)
    t = zeiten(e, ganz, t)
    e = dict(J.ins_brett(e, x), _t=t)
    X, Y, Z = (np.asarray(e[k], dtype=np.float64) for k in ('_x', '_y', '_z'))
    k = np.asarray(e['_art'])
    L, B, T = J.brett(teil, x['seite'])
    ecke = [0.0, 0.0]
    if not (L > 0 and B > 0):
        s = np.nonzero(k != 0)[0] + 1
        ecke = [math.floor(X[s].min() - 6), math.floor(Y[s].min() - 6)]
        L, B = math.ceil(X[s].max() + 6 - ecke[0]), math.ceil(Y[s].max() + 6 - ecke[1])
    else:          # does the path lie on the board at all? A picture of a cut beside the board looks wrong; then better none, and the reason in the log
        s = np.nonzero((k != 0) & (np.minimum(Z[:-1], Z[1:]) < (.6 if (k == 2).any() else -.05)))[0] + 1
        weit = np.maximum.reduce([-X[s], X[s] - L, -Y[s], Y[s] - B]) if len(s) else np.zeros(1)
        if (weit > 14).mean() > .01:
            return dict(fehler=unklar, warum='die Bahn liegt bis %.0f mm neben dem Brett (Ecke %s)' % (weit.max(), x.get('ecke')))
    lo, aus = BL.loecher(m, x['datei']), None
    teil = dict(teil, guesse=[g for g in J.guesse(m, teil) if g['nach'] <= n])
    harz = {}
    da = nah(teil, n, e, lo) if ecke == [0.0, 0.0] and not any(g['farbe'] for g in teil['guesse']) else None          # (resin has its colours only in the fine part)
    if da and n:
        da = nah(teil, n, e, lo, orte_davor(ordner, m, teil, n)) or da
    rand, drunter = None, None
    if ecke == [0.0, 0.0] and T > 0:          # (the side that lies on the table: turned round with the finger it shows how the board has to be laid)
        try:
            ru = max(.35, math.ceil(math.sqrt(L * B / 220000) * 100) / 100)
            u = J.unterseite(ordner, teil, n, werkzeuge, ru)
            if u is not None:
                hu, Lu, Bu, links = u
                hu = np.asarray(hu, dtype=np.float32)
                BL.ausschneiden(hu, ru, [], C.LUFT)
                drunter = (dict(nx=hu.shape[1], ny=hu.shape[0], res=ru, L=Lu, B=Bu, dx=-links, dy=Bu if x['seite'] != 'B' else B), np.clip(np.round(hu * 100), -32000, 32000).astype(np.int64))
        except (ValueError, KeyError, IndexError, TypeError, OSError) as f:
            print('unterseite: %s: %s' % (type(f).__name__, f), flush=True)
    if da:          # (the whole board round it, coarse, so the user sees where on it the job is)
        r2 = max(.25, math.ceil(math.sqrt(L * B / 130000) * 100) / 100)
        ny2, nx2 = int(math.ceil(B / r2)), int(math.ceil(L / r2))
        h2 = np.asarray(J.davor(ordner, dict(teil, dateien=[dict(q, stock=[L, B, T]) if i == n else q for i, q in enumerate(teil['dateien'])]), n, werkzeuge, r2, lambda i, von: None), dtype=np.float32)[:ny2, :nx2]
        h2 = np.pad(h2, ((0, ny2 - h2.shape[0]), (0, nx2 - h2.shape[1])), mode='edge')
        BL.ausschneiden(h2, r2, lo, C.LUFT)
        rand = (dict(nx=nx2, ny=ny2, res=r2, L=L, B=B), np.where(h2 < -900, -32768, np.clip(np.round(h2 * 100), -32000, 32000)).astype(np.int64))
        teil, lo, aus = da
        X, Y = X - aus[0], Y - aus[1]
        L, B = teil['dateien'][n]['stock'][:2]
    if not T > 0:
        T = max(3.0, round(-float(Z[1:][k != 0].min()) + .5, 1)) if (k != 0).any() else 10.0
    teil = dict(teil, dateien=[dict(q, stock=[L, B, T]) if i == n else q for i, q in enumerate(teil['dateien'])])
    e.update(_x=X - ecke[0], _y=Y - ecke[1])
    res = max(.05, math.ceil(math.sqrt(L * B / ZELLEN) * 200) / 200)
    ny, nx = int(math.ceil(B / res)), int(math.ceil(L / res))
    h = np.asarray(J.davor(ordner, teil, n, werkzeuge, res, lambda i, von: None, harz), dtype=np.float32)[:ny, :nx]
    h = np.pad(h, ((0, ny - h.shape[0]), (0, nx - h.shape[1])), mode='edge')
    BL.ausschneiden(h, res, lo, C.LUFT)
    luft = h < -900
    h0 = h.copy()
    lauf = np.where(luft, -np.inf, h).astype(np.float32)
    w = (k == 1) & (np.minimum(Z[:-1], Z[1:]) < 0)
    ev = []
    if w.any():
        p = punkte(e, w, res, {**werkzeuge, **eigene})
        TT = np.unique(p[4])
        breit = nx + 4 * (max(int(math.ceil(float((eigene.get(int(q)) or werkzeuge.get(int(q)) or {}).get('d') or 3.175) / 2 / res)) + 1 for q in TT) + 1)
        formen = {int(q): Form(eigene.get(int(q)) or werkzeuge.get(int(q)) or {'d': 3.175, 'typ': 'flach'}, res, breit) for q in TT}
        ev = schneide(lauf, res, 0.0, 0.0, p, np.minimum(N - 1, (p[3] / dauer * N).astype(np.int64)), formen, werkzeuge, .012)
    # through: what is lower than the board is a hole
    je_schritt, zellen, hoehen = np.zeros(N, '<u4'), [], []
    for st, q, v in ev:
        je_schritt[st] += len(q)
        zellen.append(q)
        hoehen.append(np.where(v <= -T + .02, -32768, np.clip(np.round(v * 100), -32000, 32000)))
    brand_n, brand, stark, strahl, gebrannt = np.zeros(N, '<u4'), [], None, None, np.arange(0)
    b = np.nonzero(k == 2)[0]
    if len(b):          # the laser: which cells turn brown, and when
        # (out of the whole file, never the thinned one: there a picture's tones are one line. And how dark each spot gets: laserton.py)
        g_, (tg, _) = J.ins_brett(ganz, x), takt(ganz)
        b = np.nonzero(np.asarray(ganz['_art']) == 2)[0]
        gx, gy = np.asarray(g_['_x'], dtype=np.float64) - (aus[0] if aus else 0) - ecke[0], np.asarray(g_['_y'], dtype=np.float64) - (aus[1] if aus else 0) - ecke[1]
        # (a field of its own for what is burnt, as fine as its lines: they lie a tenth of a millimetre apart, and single strokes are judged)
        bx, by = np.r_[gx[b], gx[b + 1]], np.r_[gy[b], gy[b + 1]]
        fx, fy = max(0.0, math.floor(bx.min() - 1)), max(0.0, math.floor(by.min() - 1))
        fl, fb = max(1.0, min(L, math.ceil(bx.max() + 1)) - fx), max(1.0, min(B, math.ceil(by.max() + 1)) - fy)
        fein = max(.1, math.ceil(math.sqrt(fl * fb / 1.7e6) * 100) / 100)
        lnx, lny = int(math.ceil(fl / fein)), int(math.ceil(fb / fein))
        strahl = dict(x=fx, y=fy, res=fein, nx=lnx, ny=lny)
        a, cx, cy, w = LT.proben(gx[b], gy[b], gx[b + 1], gy[b + 1], fein)
        cx, cy = cx - fx, cy - fy
        tief = LT.staerke(ordner / 'makera' / x['datei'], np.asarray(ganz['_zeile'])[b])[a]
        i, j, st = np.floor(cx / fein).astype(np.int64), np.floor(cy / fein).astype(np.int64), np.minimum(N - 1, (tg[b][a] / dauer * N).astype(np.int64))
        g = (i >= 0) & (i < lnx) & (j >= 0) & (j < lny)
        c, st, w, tief = (j * lnx + i)[g], st[g], np.maximum(w[g], 1e-6), tief[g]
        o = np.lexsort((st, c))
        c, st, w, tief = c[o], st[o], w[o], tief[o]
        ab_ = np.nonzero(np.r_[True, np.diff(c) != 0])[0]          # (a cell turns brown once, as dark as the mean of what goes over it)
        stark = np.clip(np.round(np.add.reduceat(w * tief, ab_) / np.add.reduceat(w, ab_) * 15), 0, 15).astype(np.uint8) if len(c) else np.zeros(0, np.uint8)
        c, st = c[ab_] if len(c) else c, st[ab_] if len(c) else st
        o = np.lexsort((c, st))
        brand, brand_n, stark = c[o], np.bincount(st, minlength=N).astype('<u4'), stark[o]
        gebrannt = np.unique(np.minimum(ny - 1, ((brand // lnx * fein + fy) / res).astype(np.int64)) * nx + np.minimum(nx - 1, ((brand % lnx * fein + fx) / res).astype(np.int64)))
    grund = np.where(luft, -32768, np.clip(np.round(h0 * 100), -32000, 32000)).astype(np.int64)
    alle_z = np.concatenate(zellen) if zellen else np.zeros(0, np.int64)
    # the cells of a step are in rising order: their differences, and (in the high half) jumps wider than 16 bits
    dz = np.diff(alle_z, prepend=0)
    weit = np.concatenate([[0], np.cumsum(je_schritt)[:-1]]).astype(np.int64)
    dz[weit[(je_schritt > 0)]] = alle_z[weit[(je_schritt > 0)]]
    db = np.diff(brand, prepend=0) if len(brand) else np.zeros(0, np.int64)
    if len(brand):
        wb = np.concatenate([[0], np.cumsum(brand_n)[:-1]]).astype(np.int64)[brand_n > 0]
        db[wb] = brand[wb]
    v32 = lambda a: b''.join(((np.asarray(a).astype('<u4') >> s) & 255).astype(np.uint8).tobytes() for s in (0, 8, 16, 24))
    s = bits(je, eigene, werkzeuge)
    for q, z in zip(s, je):
        q.update(von=round(float(t[z['von']]) / dauer * N, 1), bis=round(float(t[min(z['bis'], len(t) - 1)]) / dauer * N, 1))
    # where on the board this job works: the page looks there first
    wo = np.unique(np.concatenate([alle_z, gebrannt])) if len(alle_z) or len(gebrannt) else np.arange(0)
    bereich = [round(float(q) * res, 1) for q in ((wo % nx).min(), (wo // nx).min(), (wo % nx).max() + 1, (wo // nx).max() + 1)] if len(wo) else [0, 0, L, B]
    kopf = dict(art='flach', ausschnitt=aus, rand=rand and rand[0], unten=drunter and dict(drunter[0], dx=round(drunter[0]['dx'] - (aus[0] if aus else 0), 3), dy=round(drunter[0]['dy'] - (aus[1] if aus else 0), 3)), bereich=bereich, n=N, fein=FEIN, dauer=round(dauer, 1), L=L, B=B, T=T, res=res, nx=nx, ny=ny, ereignisse=int(len(alle_z)), brand=int(len(brand)), ton=stark is not None, strahl=strahl, schritte=s, material=str(m.get('material') or ''), pausen=pausen(ganz), pause=bahn.WECHSEL_S, harz=harz.get('farben') or None)
    packe(pfad, kopf, [fluss(grund), je_schritt.tobytes(), v32(dz), fluss(np.concatenate(hoehen) if hoehen else np.zeros(0)), brand_n.tobytes(), v32(db), *(q.tobytes() for q in weg(e, dauer)), *([fluss(rand[1])] if rand else []), *([fluss(drunter[1])] if drunter else []), *([stark.tobytes()] if stark is not None else []), *_harz(harz, ny, nx)])
    return dict(art='flach', dauer=round(dauer, 1), zellen=nx * ny, ereignisse=int(len(alle_z)), res=res, bits=[dict(name=q['bit'], dose=q['dose']) for q in s])


def _harz(harz, ny, nx):
    """which cells are resin, and from which height on: two layers, for a colour let into another one (the last four parts of the file, when its head has `harz`)"""
    if not harz.get('farben'):
        return []
    voll = lambda a: np.pad(a[:ny, :nx], ((0, ny - min(ny, a.shape[0])), (0, nx - min(nx, a.shape[1]))))
    tief = lambda a: fluss(np.clip(np.round(voll(a) * 100), -32000, 32000))
    return [voll(harz['i']).tobytes(), tief(harz['boden']), voll(harz['i2']).tobytes(), tief(harz['boden2'])]


def guss(m, ordner, teil, g, werkzeuge, pfad):
    """a pour as something to move through in time like a job: the resin runs through the pockets from one side to the other, pocket by pocket, out of a syringe; a clear coat only wets them"""
    n, alle = g['nach'], J.guesse(m, teil)
    x = teil['dateien'][n - 1]
    L, B, T = J.brett(teil, x['seite'])
    if not (L > 0 and B > 0 and T > 0):
        return dict(fehler='Für dieses Brett gibt es kein 3D.')
    t2 = dict(teil, dateien=[*(dict(y, stock=[L, B, T]) for y in teil['dateien'][:n]), dict(x, stock=[L, B, T], datei=g['datei'])], guesse=alle[:alle.index(g)])
    res = max(.05, math.ceil(math.sqrt(L * B / ZELLEN) * 200) / 200)
    ny, nx, harz = int(math.ceil(B / res)), int(math.ceil(L / res)), {}
    h = np.asarray(J.davor(ordner, t2, n, werkzeuge, res, lambda i, von: None, harz), dtype=np.float32)[:ny, :nx]
    h = np.pad(h, ((0, ny - h.shape[0]), (0, nx - h.shape[1])), mode='edge')
    q = J.taschen(h, g, x, res)
    if not q:
        return dict(fehler='Hier gibt es nichts zu gießen.')
    mask, feld = q
    klar = not g['farbe']
    ziel = h[mask].copy() if klar else np.full(int(mask.sum()), min(0.0, feld + J.KUPPE), np.float32)
    if klar:          # (nothing gets higher by it: it shines and the wood turns darker)
        h[mask] -= .02
    neu = dict(harz) if harz.get('farben') else dict(farben=[], i=np.zeros(h.shape, np.uint8), boden=np.zeros(h.shape, np.float32), i2=np.zeros(h.shape, np.uint8), boden2=np.zeros(h.shape, np.float32))
    farbe = g['farbe'] or KLARTON
    if farbe not in neu['farben']:
        neu['farben'] = [*neu['farben'], farbe]
    for a, b in (('i2', 'i'), ('boden2', 'boden')):
        neu[a] = np.where(mask, neu[b], neu[a])
    neu['i'], neu['boden'] = np.where(mask, neu['farben'].index(farbe) + 1, neu['i']).astype(np.uint8), np.where(mask, h, neu['boden']).astype(np.float32)
    # every cell once, in the order the syringe comes along: pocket by pocket from the left, inside one with a slanting front
    marken, zahl = ndimage.label(mask, np.ones((3, 3)))
    j, i = np.nonzero(mask)
    links = np.full(zahl + 1, np.inf)
    np.minimum.at(links, marken[j, i], i)
    rang = np.empty(zahl + 1, np.int64)
    rang[np.argsort(links)] = np.arange(zahl + 1)
    o = np.lexsort((i + .35 * j, rang[marken[j, i]]))
    schritt = np.empty(len(o), np.int64)
    schritt[o] = (np.arange(len(o)) / max(1, len(o)) * (N * .94)).astype(np.int64) + int(N * .02)
    zelle = j * nx + i
    k = np.lexsort((zelle, schritt))
    zelle, st, hoch = zelle[k], schritt[k], ziel[k]
    je = np.bincount(st, minlength=N).astype('<u4')
    dz, ab = np.diff(zelle, prepend=0), np.concatenate([[0], np.cumsum(je)[:-1]]).astype(np.int64)[je > 0]
    dz[ab] = zelle[ab]
    # where the tip is: over the middle of what it has just filled, drawn smooth
    da = np.nonzero(je)[0]
    mitte = lambda w: ndimage.gaussian_filter1d(np.interp(np.arange(N), da, np.bincount(st, weights=w[k].astype(float), minlength=N)[da] / je[da]), 6)
    t = np.arange(N * FEIN + 1) / FEIN
    ort = [np.interp(t, np.arange(N) + .5, mitte((w + .5) * res)) for w in (i, j)] + [np.full(len(t), feld + J.KUPPE + 1.5)]
    v32 = lambda a: b''.join(((np.asarray(a).astype('<u4') >> s) & 255).astype(np.uint8).tobytes() for s in (0, 8, 16, 24))
    s = [dict(name=g['titel'], art='guss', T=0, laser=False, guss=True, bit='Pinsel' if klar else 'Spritze', d=3.0, l=12.0, typ='flach', winkel=0.0, spitze=0.0, dose=farbe, von=0, bis=N)]
    kasten = [round(float(v) * res, 1) for v in (i.min(), j.min(), i.max() + 1, j.max() + 1)]
    kopf = dict(art='flach', ausschnitt=None, rand=None, unten=None, bereich=kasten, n=N, fein=FEIN, dauer=round(g['sek'], 1), L=L, B=B, T=T, res=res, nx=nx, ny=ny, ereignisse=int(len(zelle)), brand=0, ton=False, strahl=None, schritte=s, material=str(m.get('material') or ''), pausen=[], pause=0, harz=neu['farben'], guss=True)
    null = np.zeros(len(t), '<i2').tobytes()
    packe(pfad, kopf, [fluss(np.where(h < -900, -32768, np.clip(np.round(h * 100), -32000, 32000)).astype(np.int64)), je.tobytes(), v32(dz), fluss(np.clip(np.round(hoch * 100), -32000, 32000)), np.zeros(N, '<u4').tobytes(), v32(np.zeros(0)),
                       *(np.clip(np.round(w * 100), -32000, 32000).astype('<i2').tobytes() for w in ort), null, null, np.ones(len(t), '<i2').tobytes(), *_harz(neu, ny, nx)])
    return dict(art='flach', dauer=round(g['sek'], 1), zellen=nx * ny, ereignisse=int(len(zelle)), res=res, bits=[dict(name=s[0]['bit'], dose=farbe)])


# ---------------------------------------------------------------- a block in the 4th axis
class Block:
    """the piece as cubes while the jobs run over it, one after the other"""

    def __init__(self, r):
        self.hy, self.hz = float(r['halb_y']), float(r['halb_z'])
        self.x_lo, self.x_hi = -float(r['backen']), max(0.0, float(r['x_bis']))
        self.v = v = max(FEINST, math.ceil((((self.x_hi - self.x_lo) * 4 * self.hy * self.hz) / WUERFEL) ** (1 / 3) * 1000) / 1000)
        self.nx, self.ny, self.nz = (max(2, int(math.ceil(q / v))) for q in (self.x_hi - self.x_lo, 2 * self.hy, 2 * self.hz))
        self.fest = np.ones((self.nz, self.ny, self.nx), bool)          # (x the fastest: as the graphics card wants it)
        self.voll = np.full(self.fest.shape, 255, np.uint8)          # how much of each is filled; a half and more counts as standing
        self.R = math.hypot(self.hy, self.hz) + 1.0

    def job(self, e, t, dauer, werkzeuge, letzter, schreiben, sag):
        """-> (number per cube, how full it was, how full it is, the first cube's x, y, z), or None when nobody wants to see this one"""
        v, k = self.v, np.asarray(e['_art'])
        s = [np.nonzero(self.fest.any(axis=a))[0] for a in ((1, 2), (0, 2), (0, 1))]
        bz, by, bx = (slice(max(0, int(q.min()) - 2), min(n, int(q.max()) + 3)) if len(q) else slice(0, 2) for q, n in zip(s, self.fest.shape))          # (where something still stands)
        fest, voll = self.fest[bz, by, bx], self.voll[bz, by, bx]
        vorher = voll.copy() if schreiben else None
        nx = fest.shape[2]
        winkel = np.round(np.asarray(e['_a'], dtype=np.float64) % 360, 2) % 360          # (as it is in the file; only an axis that turns while it cuts is taken by the degree)
        if len(np.unique(winkel[k == 1])) > 400:
            winkel = np.round(winkel) % 360
        rs = v * .75          # (across the axis a little finer than the cubes, and read smoothly between the cells: otherwise a turned face gets holes like a sieve)
        ny2 = int(math.ceil(2 * self.R / rs))
        Z, Y = np.meshgrid(-self.hz + (np.arange(bz.start, bz.stop) + .5) * v, -self.hy + (np.arange(by.start, by.stop) + .5) * v, indexing='ij')
        weg_ab = np.full(fest.shape, N + 1, np.uint16)          # step in which a cube goes; N + 1: it stays
        beruehrt = np.zeros(fest.shape, np.uint16) if schreiben else None
        zz = np.asarray(e['_z'])
        lagen = sorted(set(winkel[k == 1].tolist()))
        for nr, a in enumerate(lagen):
            sag((nr + .2) / len(lagen))
            rad = math.radians(a)
            oben = self.hy * abs(math.sin(rad)) + self.hz * abs(math.cos(rad)) + .5
            w = (k == 1) & (winkel == a) & (np.minimum(zz[:-1], zz[1:]) < oben)
            if not w.any():
                continue
            h, ev = self.hoehen(punkte(dict(e, _t=t), w, rs, werkzeuge), rs, ny2, oben, dauer, werkzeuge, bx)
            if not ev:
                continue
            c, s = math.cos(rad), math.sin(rad)
            z2 = (Y * s + Z * c).astype(np.float32)
            jf = np.clip((Y * c - Z * s + self.R) / rs - .5, 0, ny2 - 1.001)
            j0 = jf.astype(np.int64)
            f = (jf - j0).astype(np.float32)
            nah = np.round(jf).astype(np.int64)
            gy, gx = np.gradient(h, rs, v)
            steil = (1 / (v * np.sqrt(1 + gx * gx + gy * gy))).astype(np.float32)          # (from the height over the surface to the distance from it, in cubes)
            del gx, gy
            # what each cell of the heights went through, in order of time
            zelle = np.concatenate([q for _, q, _ in ev])
            stufe = np.concatenate([np.full(len(q), st, np.int32) for st, q, _ in ev])
            tief = np.concatenate([q for _, _, q in ev])
            o = np.lexsort((stufe, zelle))
            zelle, stufe, tief = zelle[o], stufe[o], tief[o]
            ab = np.searchsorted(zelle, np.arange(ny2 * nx + 1)).astype(np.int64)
            leer = (ab[1:] == ab[:-1]).reshape(ny2, nx)
            ersatz = ndimage.distance_transform_edt(leer, return_distances=False, return_indices=True) if leer.any() else None
            xs = np.nonzero(~leer.all(axis=0))[0]
            xa, xb = max(0, int(xs.min()) - 1), min(nx, int(xs.max()) + 2)
            for z0 in range(0, fest.shape[0], 24):          # (slice by slice: memory)
                q = slice(z0, min(fest.shape[0], z0 + 24))
                da, vo = fest[q][:, :, xa:xb], voll[q][:, :, xa:xb]
                if not vo.any():
                    continue
                g = f[q][..., None]
                ueber = z2[q][..., None] - (h[j0[q], xa:xb] * (1 - g) + h[j0[q] + 1, xa:xb] * g)
                fuell = .5 - ueber * (steil[j0[q], xa:xb] * (1 - g) + steil[j0[q] + 1, xa:xb] * g)
                np.minimum(vo, np.clip(fuell * 255 + .5, 0, 255).astype(np.uint8), out=vo)
                m = (ueber > 0) & da
                if m.any():
                    kz, ky, kx = np.nonzero(m)
                    self.wann(weg_ab[q], kz, ky, kx + xa, nah[q][kz, ky], z2[q][kz, ky], ab, stufe, tief, ersatz, nx)
                if schreiben:
                    m = (ueber <= 0) & (fuell < 1.6) & da
                    if m.any():
                        kz, ky, kx = np.nonzero(m)
                        zelle_nr = nah[q][kz, ky] * nx + kx + xa
                        g = ab[zelle_nr + 1] > ab[zelle_nr]
                        kz, ky, kx, zelle_nr = kz[g], ky[g], kx[g] + xa, zelle_nr[g]
                        b = beruehrt[q]
                        b[kz, ky, kx] = np.maximum(b[kz, ky, kx], stufe[ab[zelle_nr + 1] - 1] + 1)
            sag((nr + 1) / len(lagen))
        bleibt = fest & (weg_ab > N)
        # what hangs in the air falls off; after the very last job the free piece is what should be seen, and the stub goes (as vibemill shows it)
        marken, n = ndimage.label(bleibt)
        behalten = bleibt
        self.haengt = bool(letzter and n)
        if n > 1:
            futter = set(np.unique(marken[:, :, 0]).tolist()) - {0} if not bx.start else set()
            groesse, drin = np.bincount(marken.ravel(), minlength=n + 1), fest.sum()
            frei = [q for q in range(1, n + 1) if q not in futter and groesse[q] >= .05 * drin] if letzter else []
            behalten = marken == max(frei, key=lambda q: groesse[q]) if frei else np.isin(marken, list(futter)) if futter else bleibt
            self.haengt = bool(letzter and not frei)
        weg_ab[bleibt & ~behalten] = N          # (at the very end)
        aus = None
        if schreiben:
            aus = np.where(fest, np.where(weg_ab <= N, weg_ab, N + 1 + beruehrt), 0).astype(np.uint16), vorher, None, (self.x_lo + bx.start * v, -self.hy + by.start * v, -self.hz + bz.start * v)
        # (what stands is at least half full, what is gone less: rounding and what fell off apart)
        fest[...] = behalten          # (a window into the whole block; outside it nothing stands)
        np.maximum(voll, 128, out=voll, where=behalten)
        np.minimum(voll, 127, out=voll, where=~behalten)
        voll[bleibt & ~behalten] = 0
        return aus and (*aus[:2], voll, aus[3])

    def hoehen(self, p, rs, ny2, oben, dauer, werkzeuge, bx):
        """the heights in one position of the axis: computed on square cells of rs, then along the axis brought to the cubes"""
        v = self.v
        n_fein = int(math.ceil((self.x_hi - self.x_lo) / rs))
        T = np.unique(p[4])
        breit = n_fein + 4 * (max(int(math.ceil(float((werkzeuge.get(int(q)) or {}).get('d') or 3.175) / 2 / rs)) + 1 for q in T) + 1)
        formen = {int(q): Form(werkzeuge.get(int(q)) or {'d': 3.175, 'typ': 'flach'}, rs, breit) for q in T}
        h = np.full((ny2, n_fein), oben, dtype=np.float32)
        ev = schneide(h, rs, self.x_lo, -self.R, p, np.minimum(N - 1, (p[3] / dauer * N).astype(np.int64)), formen, werkzeuge, .004)
        # cube i takes the fine cell under its middle
        von = np.minimum(n_fein - 1, ((np.arange(bx.start, bx.stop) + .5) * v / rs).astype(np.int64))
        zu = np.full(n_fein, -1, np.int64)
        zu[von] = np.arange(len(von))
        aus = []
        for st, q, w in ev:
            j, i = np.divmod(q, n_fein)
            i = zu[i]
            m = i >= 0
            if m.any():
                aus.append((st, j[m] * len(von) + i[m], w[m]))
        return h[:, von], aus

    def wann(self, ziel, kz, ky, kx, j, z2, ab, stufe, tief, ersatz, nx):
        """in which step each of these cubes goes: the first in which its cell of the heights lies under it"""
        zelle = j * nx + kx
        voll = ab[zelle + 1] > ab[zelle]
        if not voll.all() and ersatz is not None:
            q = np.nonzero(~voll)[0]
            zelle[q] = ersatz[0][j[q], kx[q]] * nx + ersatz[1][j[q], kx[q]]
        p, ende = ab[zelle].copy(), ab[zelle + 1] - 1
        offen = np.arange(len(p))
        while len(offen):
            m = (tief[p[offen]] >= z2[offen]) & (p[offen] < ende[offen])
            offen = offen[m]
            p[offen] += 1
        ziel[kz, ky, kx] = np.minimum(ziel[kz, ky, kx], (stufe[p] + 1).astype(np.uint16))


def bloecke(w, vorher, nachher):
    """the cubes as blocks of 8 x 8 x 8 -> (highest number in every block, which of them are written down, their cubes as one picture BREIT blocks wide, a block being 32 x 16 points: four slices
    side by side, two rows of them). A cube is one number: 12 bits for the step, 4 for how full it was, 4 for how full it is"""
    n = [-(-s // 8) for s in w.shape]
    b = np.zeros([8 * q for q in n], np.uint32)
    s = tuple(slice(0, q) for q in w.shape)
    b[s] = w | (vorher >> 4).astype(np.uint32) << 12 | (nachher >> 4).astype(np.uint32) << 16
    b = b.reshape(n[0], 8, n[1], 8, n[2], 8).transpose(0, 2, 4, 1, 3, 5)
    hoch = np.zeros(n, np.uint16)
    da = np.zeros(n, bool)
    for z in range(n[0]):          # (floor by floor: memory)
        q = b[z].reshape(n[1], n[2], 512)
        t = q & 4095
        hoch[z] = t.max(axis=2)
        h = hoch[z].astype(np.uint32)
        soll = np.where(h == 0, 0, np.where(h > N, h | 255 << 12, h | 15 << 12)).astype(np.uint32)          # (nothing · full and untouched · full, and gone in one step)
        da[z] = (q != soll[..., None]).any(axis=2)
    zahl = int(da.sum())
    reihen = -(-zahl // BREIT)
    bild = np.zeros((reihen * BREIT, 512), np.uint32)
    bild[:zahl] = b[da].reshape(zahl, 512)
    return hoch, da, bild.reshape(reihen, BREIT, 2, 4, 8, 8).transpose(0, 2, 4, 1, 3, 5).reshape(reihen * 16, BREIT * 32), zahl


def rund(m, ordner, teil, wollen, werkzeuge, ziel, melden):
    """all jobs of a piece in the 4th axis in their order, those that are to be written down -> {file: what came of it}"""
    dateien, aus, block = [x['datei'] for x in teil['dateien']], {}, None
    bis = max(i for i, d in enumerate(dateien) if d in wollen)
    for i, datei in enumerate(dateien[:bis + 1]):
        e = bahn.lesen(ordner / 'makera' / datei)
        if block is None:
            r = bilder.dreh_info(e)
            if not r:
                return {d: dict(fehler='Wie der Block hier sitzt, steht nicht in der Datei.') for d in wollen}
            block = Block(r)
        d = next(q for q in m['dateien'] if q['datei'] == datei)
        eigene = {int(w.get('t', 0)): w for w in d.get('werkzeuge', [])}
        t, dauer = takt(e)
        alle = {**werkzeuge, **eigene}
        w = block.job(e, t, dauer, alle, i == len(dateien) - 1, datei in wollen, lambda q: melden(i, bis + 1, q))
        if w is None:
            continue
        _, je = J.lies(ordner / 'makera' / datei, eigene, Path(datei).stem)
        td = zeiten(bahn.verduennt(e), e, t)          # (J.lies counts in the thinned file)
        s = bits(je, eigene, werkzeuge)
        for q, z in zip(s, je):
            q.update(von=round(float(td[z['von']]) / dauer * N, 1), bis=round(float(td[min(z['bis'], len(td) - 1)]) / dauer * N, 1))
        w, vorher, nachher, (x0, y0, z0) = w
        fein = block.v
        hoch, da, bild, zahl = bloecke(w, vorher, nachher)
        while zahl > BLOECKE:          # (the first job takes away most of the block, each cube at its own time: every second one in each direction is enough for it)
            w, vorher, nachher = (q[::2, ::2, ::2] for q in (w, vorher, nachher))
            x0, y0, z0, fein = x0 - fein / 2, y0 - fein / 2, z0 - fein / 2, fein * 2
            hoch, da, bild, zahl = bloecke(w, vorher, nachher)
        kopf = dict(art='rund', n=N, fein=FEIN, dauer=round(dauer, 1), v=fein, nx=da.shape[2], ny=da.shape[1], nz=da.shape[0], zahl=zahl, breit=BREIT, x0=round(x0, 3), y0=round(y0, 3), z0=round(z0, 3), futter=block.x_lo, dick=[2 * block.hy, 2 * block.hz], haengt=block.haengt,
                    schritte=s, material=str(m.get('material') or ''), pausen=pausen(e), pause=bahn.WECHSEL_S)
        zt = (bild & 4095).astype(np.uint16)
        d16 = np.diff(zt, axis=1, prepend=np.uint16(0))
        packe(ziel(datei), kopf, [fluss(hoch), np.packbits(da.ravel(), bitorder='little').tobytes(), (d16 & 255).astype(np.uint8).tobytes(), (d16 >> 8).astype(np.uint8).tobytes(), (bild >> 12).astype(np.uint8).tobytes(), *(q.tobytes() for q in weg(dict(e, _t=t), dauer))])
        aus[datei] = dict(art='rund', dauer=round(dauer, 1), wuerfel=int(w.size), v=fein, bloecke=zahl, weg=int(((w > 0) & (w <= N)).sum()), beruehrt=int((w > N + 1).sum()), bits=[dict(name=q['bit'], dose=q['dose']) for q in s])
        print(datei, aus[datei], flush=True)
    return aus


def main():
    t0, mid, aus, wollen = time.time(), sys.argv[1], Path(sys.argv[2]), sys.argv[3:]
    aus.mkdir(parents=True, exist_ok=True)
    bilder.simulieren = schnell          # (cam_job.davor asks for it)
    ordner, m, e = mappen.ordner_fuer(mid), mappen.mappe(mid), {}
    ziel = lambda datei: aus / ('%d.vz1' % wollen.index(datei))
    werkzeuge = {int(w.get('t', 0)): w for x in m['dateien'] for w in x.get('werkzeuge', [])}
    schreib = lambda: C.schreib(aus / 'ergebnis.json', e)
    for teil in J.werkstuecke(mid):
        hier = [x['datei'] for x in teil['dateien'] if x['datei'] in wollen]
        for g in [] if teil.get('dreh') or teil.get('platte') else J.guesse(m, teil):
            if g['datei'] in wollen and 'fehler' in e.get(g['datei'], dict(fehler='')):          # (between the jobs)
                try:
                    e[g['datei']] = guss(m, ordner, teil, g, werkzeuge, ziel(g['datei']))
                except Exception as x:
                    print('%s: %s: %s' % (g['datei'], type(x).__name__, str(x)[:300]), file=sys.stderr, flush=True)
                    e[g['datei']] = dict(fehler='Dieser Guss ließ sich nicht rechnen.', warum='%s: %s' % (type(x).__name__, str(x)[:200]))
                print(g['datei'], e[g['datei']], flush=True)
                schreib()
        if not hier:
            continue
        if teil.get('dreh'):
            try:
                e.update(rund(m, ordner, teil, hier, werkzeuge, ziel, lambda i, von, q: C.melde('Job %d von %d' % (i + 1, von), .02 + .95 * (i + q) / von)))
            except MemoryError:
                e.update({d: dict(fehler='Dafür reicht der Speicher nicht.') for d in hier})
            schreib()
            continue
        for k, datei in enumerate(hier):
            C.melde('Job %d von %d' % (k + 1, len(hier)), .02 + .95 * k / len(hier))
            try:
                e[datei] = flach(mid, m, ordner, teil, next(n for n, x in enumerate(teil['dateien']) if x['datei'] == datei), werkzeuge, ziel(datei))
            except Exception as x:          # (one job that cannot be read must not take the others with it)
                print('%s: %s: %s' % (datei, type(x).__name__, str(x)[:300]), file=sys.stderr, flush=True)
                e[datei] = dict(fehler='Dieser Job ließ sich nicht rechnen.', warum='%s: %s' % (type(x).__name__, str(x)[:200]))
            print(datei, e[datei], flush=True)
            schreib()
    for d in wollen:
        e.setdefault(d, dict(fehler='Dieser Job steht nicht im Auftrag.'))
    schreib()
    print(json.dumps(dict(sekunden=round(time.time() - t0, 1), jobs=len(wollen))))


if __name__ == '__main__':
    main()

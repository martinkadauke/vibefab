"""vibeFab: how dark the laser burns, spot by spot, so that the preview shows the real, nuanced laser image instead of a flat black. The program says it: every piece of the way has its power and its speed.

  staerke(pfad, zeilen)        for each piece of the way (the lines bahn.lesen names, from 1) 0 .. 1: hardly to be seen .. as dark as wood gets
  feld(x0, y0, x1, y1, t, nx, ny, res)   the same on a field of cells: the mean of what went over each

The scale is that of a typical diode laser on wood: the sixteen steps the rasters are made of (cad/katze/laserraster.py), power at 1000 mm/min."""
import math

import numpy as np

import nc_rest as NC

STUFEN = (.118, .126, .134, .143, .198, .218, .234, .258, .284, .316, .335, .348, .402, .420, .438, .517)


def ton(s, f):
    p = np.asarray(s, dtype=float) * 1000 / np.maximum(np.asarray(f, dtype=float), 1)
    return np.interp(p, (.06, *STUFEN), (0, *((i + 1) / 16 for i in range(16))))


def staerke(pfad, zeilen):
    zl = np.asarray(zeilen, dtype=np.int64)
    try:
        b = NC.lies(open(pfad, encoding='utf-8', errors='replace').read())['b']
    except (OSError, ValueError):          # (an unknown word: then as before, all of one darkness)
        return np.ones(len(zl))
    n = max([q[0] for q in b] + [int(zl.max()) if len(zl) else 0]) + 2
    s, f = np.zeros(n), np.full(n, 1000.0)
    for q in b:
        s[q[0] + 1], f[q[0] + 1] = q[7], q[6] or 1000
    return ton(s[zl], f[zl])


def proben(x0, y0, x1, y1, res):
    """places along each piece, at least two in a cell -> (its number, x, y, what it stands for in mm)"""
    l = np.hypot(x1 - x0, y1 - y0)
    n = np.maximum(1, np.ceil(l / (res * .5))).astype(np.int64)
    r = np.repeat(np.arange(len(l)), n)
    u = (np.arange(len(r)) - np.repeat(np.cumsum(n) - n, n) + .5) / n[r]
    return r, x0[r] + (x1 - x0)[r] * u, y0[r] + (y1 - y0)[r] * u, (l / n)[r]


def feld(x0, y0, x1, y1, t, nx, ny, res):
    r, x, y, w = proben(*(np.asarray(a, dtype=float) for a in (x0, y0, x1, y1)), res)
    i, j = np.floor(x / res).astype(np.int64), np.floor(y / res).astype(np.int64)
    g = (i >= 0) & (i < nx) & (j >= 0) & (j < ny)
    c, w, v = (j * nx + i)[g], np.maximum(w[g], 1e-6), np.asarray(t)[r][g]
    m = np.bincount(c, w, nx * ny)
    return np.where(m > 0, np.bincount(c, w * v, nx * ny) / np.maximum(m, 1e-9), 0).reshape(ny, nx).astype(np.float32)


def in_bilder(bilder, infos_t):
    """vibemill's simulation knows burnt or not. From here on it carries how dark. infos_t(e) -> the tone of each piece of the way of this file"""
    echt, netz, ecken = bilder.simulieren, bilder.netz, bilder._ecken

    def simulieren(infos, wz, L, B, res, start=None, *a, **k):
        alt = None
        if start is not None:
            alt, start = np.asarray(start[1], dtype=np.float32), (start[0], np.asarray(start[1]) > 0)
        h, las = echt(infos, wz, L, B, res, start, *a, **k)
        t = las.astype(np.float32)
        if las.any() and not k.get('lage') and not k.get('x0') and not k.get('y0'):
            neu, da = np.zeros(las.shape, np.float32), np.zeros(las.shape, bool)
            for e in infos:
                art = np.asarray(e['_art'])
                s = np.nonzero(art == 2)[0]
                if len(s):
                    x, y = np.asarray(e['_x'], dtype=float), np.asarray(e['_y'], dtype=float)
                    f = feld(x[s], y[s], x[s + 1], y[s + 1], infos_t(e)[s], las.shape[1], las.shape[0], res)
                    neu, da = np.maximum(neu, f), da | (f > 0)
            t = np.where(da, neu, np.where(las, _nachbar(neu, da), 0))
        return h, t if alt is None else np.maximum(t, np.where(las, alt, 0))

    def netz2(oben, unten, laser, res):
        v, c, f = netz(oben, unten, np.asarray(laser) > 0, res)
        t = np.asarray(laser, dtype=float)
        if (t > 0).any():
            q = np.clip(ecken(t, (oben - unten) > .05), 0, 1).reshape(-1, 1)
            c[:len(q)] = np.round(255 - q * (255 - np.array([40, 24, 14])))
        return v, c, f
    bilder.simulieren, bilder.netz = simulieren, netz2


def _nachbar(t, da):
    """a cell the beam's width reaches, and no line runs through: as dark as those beside it"""
    from scipy import ndimage
    w = ndimage.uniform_filter(da.astype(np.float32), 5)
    return np.where(w > 0, ndimage.uniform_filter(np.where(da, t, 0), 5) / np.maximum(w, 1e-6), 1)

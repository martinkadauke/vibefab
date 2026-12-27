# -*- coding: utf-8 -*-
"""Choose an orientation and rasterize a mesh into a height field (seen from above: upper and lower hull per cell).

Orientations: which model axis points up (+Z, -Z, +X, -X, +Y, -Y), plus a rotation about Z (0/90/180/270) so that the
long side lies along X (the X travel is the long one). Undercuts (K04) show up as volume that a height field
cannot represent: volume(height field) − volume(mesh).
"""
import math

import numpy as np

LAGEN = ("+Z", "-Z", "+X", "-X", "+Y", "-Y")


def _rx(g):
    c, s = math.cos(math.radians(g)), math.sin(math.radians(g))
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]], dtype=np.float64)


def _ry(g):
    c, s = math.cos(math.radians(g)), math.sin(math.radians(g))
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]], dtype=np.float64)


def _rz(g):
    c, s = math.cos(math.radians(g)), math.sin(math.radians(g))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]], dtype=np.float64)


_DREHUNG = {"+Z": np.eye(3), "-Z": _rx(180), "+X": _ry(-90), "-X": _ry(90), "+Y": _rx(90), "-Y": _rx(-90)}


def ausrichten(tri, lage, drehung_z=None, skala=1.0):
    """Dreht so, dass `lage` nach oben zeigt; drehung_z None = automatisch (lange Seite längs X).
    Ergebnis: min x/y/z = 0 (Teil liegt im Ursprung, Unterseite Z = 0)."""
    t = tri.reshape(-1, 3) @ _DREHUNG[lage].T * float(skala)
    if drehung_z is None:
        dx, dy = np.ptp(t[:, 0]), np.ptp(t[:, 1])
        drehung_z = 90 if dy > dx + 1e-6 else 0
    t = t @ _rz(drehung_z).T
    t = np.round(t - t.min(axis=0), 9)                     # round against noise from cos(90°)
    return t.reshape(-1, 3, 3), int(drehung_z)


def rastern(tri, x0, y0, res, nx, ny):
    """Upper/lower hull per cell (center at x0 + (i + 0.5)·res). Cells without a triangle: NaN."""
    top = np.full(nx * ny, -np.inf)
    bot = np.full(nx * ny, np.inf)
    a, b, c = tri[:, 0], tri[:, 1], tri[:, 2]
    flaeche2 = (b[:, 0] - a[:, 0]) * (c[:, 1] - a[:, 1]) - (b[:, 1] - a[:, 1]) * (c[:, 0] - a[:, 0])
    ok = np.abs(flaeche2) > 1e-14                          # vertical triangles contribute nothing
    a, b, c, flaeche2 = a[ok], b[ok], c[ok], flaeche2[ok]
    xs = np.stack([a[:, 0], b[:, 0], c[:, 0]], 1)
    ys = np.stack([a[:, 1], b[:, 1], c[:, 1]], 1)
    i0 = np.maximum(np.ceil((xs.min(1) - x0) / res - 0.5).astype(np.int64), 0)
    i1 = np.minimum(np.floor((xs.max(1) - x0) / res - 0.5).astype(np.int64), nx - 1)
    j0 = np.maximum(np.ceil((ys.min(1) - y0) / res - 0.5).astype(np.int64), 0)
    j1 = np.minimum(np.floor((ys.max(1) - y0) / res - 0.5).astype(np.int64), ny - 1)
    w, h = i1 - i0 + 1, j1 - j0 + 1
    gueltig = (w > 0) & (h > 0)
    groesse = np.maximum(w, h)
    stufen = [1, 2, 4, 8, 16, 32, 64, 128, 256, 512, 1024, 4096, 1 << 20]
    unten = 0
    for S in stufen:
        sel = np.nonzero(gueltig & (groesse > unten) & (groesse <= S))[0]
        unten = S
        if not len(sel):
            continue
        stueck = max(1, 4_000_000 // (S * S))
        for k in range(0, len(sel), stueck):
            s = sel[k:k + stueck]
            off = np.arange(S)
            ii = i0[s][:, None, None] + off[None, None, :]
            jj = j0[s][:, None, None] + off[None, :, None]
            px = x0 + (ii + 0.5) * res
            py = y0 + (jj + 0.5) * res
            ax, ay, az = a[s, 0][:, None, None], a[s, 1][:, None, None], a[s, 2][:, None, None]
            bx, by, bz = b[s, 0][:, None, None], b[s, 1][:, None, None], b[s, 2][:, None, None]
            cx, cy, cz = c[s, 0][:, None, None], c[s, 1][:, None, None], c[s, 2][:, None, None]
            f2 = flaeche2[s][:, None, None]
            e_c = ((bx - ax) * (py - ay) - (by - ay) * (px - ax)) / f2     # weight of c
            e_a = ((cx - bx) * (py - by) - (cy - by) * (px - bx)) / f2     # weight of a
            e_b = 1.0 - e_c - e_a
            tol = -1e-9
            m = (e_a >= tol) & (e_b >= tol) & (e_c >= tol) & (ii <= i1[s][:, None, None]) & (jj <= j1[s][:, None, None])
            if not m.any():
                continue
            z = e_a * az + e_b * bz + e_c * cz
            idx = (jj * nx + ii)[m]
            zm = z[m]
            np.maximum.at(top, idx, zm)
            np.minimum.at(bot, idx, zm)
    top = top.reshape(ny, nx)
    bot = bot.reshape(ny, nx)
    top[~np.isfinite(top)] = np.nan
    bot[~np.isfinite(bot)] = np.nan
    return _loecher_fuellen(top), _loecher_fuellen(bot)


def _loecher_fuellen(h):
    """Fill single empty cells inside the part (raster errors at triangle edges) with the neighbor average."""
    leer = np.isnan(h)
    if not leer.any():
        return h
    p = np.pad(h, 1, constant_values=np.nan)
    nb = np.stack([p[:-2, 1:-1], p[2:, 1:-1], p[1:-1, :-2], p[1:-1, 2:]])
    voll = ~np.isnan(nb)
    fuell = leer & (voll.sum(0) >= 3)
    h = h.copy()
    summe = np.where(voll, nb, 0.0).sum(0)
    h[fuell] = (summe / np.maximum(voll.sum(0), 1))[fuell]
    return h


def raster_fuer(tri, res):
    """Grid exactly over the part (part at 0..L, 0..B)."""
    L, B = float(tri[:, :, 0].max()), float(tri[:, :, 1].max())
    nx, ny = max(1, int(math.ceil(L / res))), max(1, int(math.ceil(B / res)))
    return rastern(tri, 0.0, 0.0, res, nx, ny)


def bewerten(tri, volumen_netz, res=None):
    """Kennzahlen einer bereits ausgerichteten Lage."""
    L, B, H = (float(tri[:, :, k].max()) for k in range(3))
    if res is None:
        res = max(0.2, math.sqrt(L * B / 150_000.0))
    top, bot = raster_fuer(tri, res)
    teil = ~np.isnan(top)
    vol_hf = float(np.nansum(top[teil]) * res * res)
    unter = max(0.0, vol_hf - volumen_netz) / vol_hf if vol_hf > 0 else 1.0
    schwebt = teil & (bot > 0.3)                    # Underside does not rest on the board there: overhang
    return {"L": round(L, 2), "B": round(B, 2), "H": round(H, 2), "res": round(res, 3),
            "flaeche_mm2": round(float(teil.sum()) * res * res, 1),
            "hinterschnitt": round(unter, 4), "ueberhang_anteil": round(float(schwebt.sum()) / max(1, teil.sum()), 4),
            "volumen_netz": round(volumen_netz, 1), "volumen_hoehenfeld": round(vol_hf, 1)}, top


def schattiert(top, res, pfad, titel=""):
    """Shaded image of the height field (preview)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.colors import LightSource
    h = np.where(np.isnan(top), np.nanmin(top) - 0.5 if np.isfinite(np.nanmin(top)) else 0, top)
    ls = LightSource(azdeg=315, altdeg=40)
    rgb = ls.shade(h, cmap=plt.cm.copper, vert_exag=2, blend_mode="soft")
    rgb[np.isnan(top)] = [1, 1, 1, 1]
    ny, nx = top.shape
    breite = 4.0
    fig, ax = plt.subplots(figsize=(breite, max(1.5, breite * ny / max(nx, 1))), dpi=90)
    ax.imshow(rgb, origin="lower", extent=[0, nx * res, 0, ny * res])
    ax.set_axis_off()
    if titel:
        ax.set_title(titel, fontsize=9)
    fig.tight_layout(pad=0.2)
    fig.savefig(pfad)
    plt.close(fig)

"""The finished piece cut from the board: waste is only what hangs on the board edge or falls out of a window. CAD=1 pytest.sh test_fertig_form.py"""
import os
import sys

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import fertig_form as FF
import numpy as np


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


def netz(h, z=.5):
    """a height map (0: cut through) -> its mesh, one step wide"""
    h = np.pad(h, 1)
    tri = []
    def flach(x, y, t, um):
        a, b, c, d = np.c_[x, y, t], np.c_[x + 1, y, t], np.c_[x + 1, y + 1, t], np.c_[x, y + 1, t]
        tri.extend([np.stack([a, b, c], 1), np.stack([a, c, d], 1)] if not um else [np.stack([b, a, c], 1), np.stack([c, a, d], 1)])
    x, y = np.nonzero(h > 0)
    flach(x, y, h[x, y], False)
    flach(x, y, np.zeros(len(x)), True)
    for dx, dy, ecken in ((1, 0, ((1, 0), (1, 1))), (-1, 0, ((0, 1), (0, 0))), (0, 1, ((1, 1), (0, 1))), (0, -1, ((0, 0), (1, 0)))):
        u = np.maximum(h[(x + dx).clip(0, h.shape[0] - 1), (y + dy).clip(0, h.shape[1] - 1)], 0)
        j = h[x, y] > u
        (ax, ay), (bx, by) = ecken
        p, q, lo, hi = np.c_[x[j] + ax, y[j] + ay], np.c_[x[j] + bx, y[j] + by], u[j][:, None], h[x, y][j][:, None]
        tri.extend([np.stack([np.c_[p, lo], np.c_[q, lo], np.c_[q, hi]], 1), np.stack([np.c_[p, lo], np.c_[q, hi], np.c_[p, hi]], 1)])
    t = np.concatenate(tri).astype(float).reshape(-1, 3) * [z, z, 1]
    v, i = np.unique(t.round(4), axis=0, return_inverse=True)
    return v, i.reshape(-1, 3)


def brett():
    return np.full((240, 200), 4.0)


def schnitt(h, x0, y0, x1, y1, w=6, steg=1.0):
    """cut around a rectangle, on two tabs"""
    m = np.zeros(h.shape, bool)
    m[x0 - w:x1 + w, y0 - w:y1 + w] = True
    m[x0:x1, y0:y1] = False
    h[m] = 0
    k = (y0 + y1) // 2
    h[x0 - w:x0, k - 4:k + 4] = h[x1:x1 + w, k - 4:k + 4] = steg


def masse(h):
    v, f, _, frei, cm3 = FF.heraus(*netz(h))
    global zuletzt
    zuletzt = cm3
    k = FF.koerper(v, f)
    return sorted(tuple(np.ptp(v[f[k == n]].reshape(-1, 3), axis=0)[:2].round().astype(int).tolist()) for n in range(k.max() + 1) if (k == n).sum() > 400), frei


h = brett()
schnitt(h, 20, 20, 100, 170)
schnitt(h, 130, 30, 220, 160)
h[150:170, 60:120] = 2.5          # (a pocket: something is done to the second one)
m, frei = masse(h)
ist('ein glattes Teil neben einem bearbeiteten ist auch ein Teil', len(m) == 2 and frei['stuecke'] == 2 and frei['rest'] == 1)
soll = (80 * 150 * 4 + 90 * 130 * 4 - 20 * 60 * 1.5) * .25 / 1000
ist('und so schwer: %.2f statt %.2f cm³' % (zuletzt, soll), abs(zuletzt - soll) < .06 * soll)
ist('und jedes ist so groß, wie es geplant war', all(abs(a - b) <= 4 for q, s in zip(m, [(40, 75), (45, 65)]) for a, b in zip(q, s)))
schnitt(h, 40, 60, 80, 120)
m, frei = masse(h)
ist('was aus dem Fenster fällt, ist Abfall', (frei['stuecke'], frei['rest'], len(m)), (2, 2, 2))
h = brett()
h[10:30, 10:190] = 2.5
schnitt(h, 80, 60, 160, 140)
m, frei = masse(h)
ist('ein bearbeitetes Brett mit Fenster ist selbst das Stück', (frei['stuecke'], frei['rest']), (1, 1))
h = brett()
schnitt(h, 60, 40, 180, 160)
ist('ist gar nichts bearbeitet, bleibt das Ganze', masse(h)[1], None)
ist('ein Brett ohne Schnitt auch', masse(brett())[1], None)

"""vibeFab: where in its board can an order lie? Everything it cuts, from both sides, is laid on the wood that is really there, moved about as one piece, and held against the mill's reach, the tool setter and
what stands on the bed. Run by werkstatt_verlegen.py as a process of its own (numpy, scipy; the path reader and the collision check are aufbau_weg.py's).

  in    {code, stock: [l, b, T], loecher: [outlines as side A lies: what is missing already], schon: [{pfad, name, seite, ecke, werkzeuge}] files that have run already, dateien: [{pfad, name, seite: 'A'|'B', platte, versatz, ecke, werkzeuge, antasten: [x, y] or null, stifte}],
         bereich: [x0, x1, y0, y1] of the mill, taster: [x, y, r], platten, bohrt: [[x, y, d] …] new holes in the sacrificial board as they lie on the bed now, drin: [[x, y, d] …] those that are in it, soll: [dx, dy] or null: then this place is checked exactly}
  out   {l, b, schon: [outlines] of what has been cut into it so far, umriss: [[x, y] …] of all that is cut, karten: {n, m, holz, kommt (base64, one bit per millimetre of dx from -n and dy from -m): is there wood, does the mill get there}, vorschlag: [dx, dy] or null, jetzt: is it all right where it is,
         fest: 'x' | 'y' | 'xy' when it reaches the board's edges, antasten: {'A': [x, y], 'B': …} in the board's own millimetres for the place asked for, stoesst: […]}

dx, dy: how far everything moves over the board as side A lies, in whole millimetres. For the side below the board is turned over its long edge: there y runs the other way."""
import base64
import json
import math
import sys

import numpy as np

import aufbau_weg as AW

LUFT = 3          # (mm) between what is cut and what is missing already
RAND = 5          # (mm) of wood left at the board's edge by the place that is proposed, wherever the board has the room for it
TASTER = 14.0          # (mm) from the ring of the tool setter to the middle of a bit, beside its radius


def _flaeche(w, werkzeuge, ecke, n, m):
    """what one file takes away and where its bit goes at all, as squares of a millimetre of the board as it lies for this file, some room round the board included -> (cut, middle of the bit)"""
    from scipy import ndimage
    x0, y0, z0, x1, y1, z1, art, wz = w
    R = 40
    weg, mitte = np.zeros((n + 2 * R, m + 2 * R), bool), np.zeros((n + 2 * R, m + 2 * R), bool)
    for nr in np.unique(wz):
        s, brennt = werkzeuge.get(str(int(nr))) or [['rund', 1.6, 0, '']], art[wz == nr].max(initial=0) == 2
        r = .2 if brennt else float(s[0][1])
        unten = np.minimum(z0, z1) < (.6 if brennt else -.05)
        for ziel, q in ((weg, (wz == nr) & (art != 0) & unten), (mitte, (wz == nr) & (np.minimum(z0, z1) < 12))):
            i = np.nonzero(q)[0]
            if not len(i):
                continue
            k = np.maximum(1, np.ceil(np.hypot(x1[i] - x0[i], y1[i] - y0[i]) / .5)).astype(int)
            j = np.repeat(i, k + 1)
            t = (np.arange(len(j)) - np.repeat(np.cumsum(k + 1) - (k + 1), k + 1)) / np.repeat(k, k + 1)
            u, v = (np.floor(a[j] + t * (b[j] - a[j]) - e).astype(int) + R for a, b, e in ((x0, x1, ecke[0]), (y0, y1, ecke[1])))
            g = (u >= 0) & (u < n + 2 * R) & (v >= 0) & (v < m + 2 * R)
            z = np.zeros_like(weg)
            z[u[g], v[g]] = True
            if ziel is weg and r > .5:
                z = ndimage.distance_transform_edt(~z) <= r
            ziel |= z
    return weg, mitte, R


def _umriss(maske):
    """the outlines of a field in millimetres (for the drawing)"""
    import contourpy
    return [(l - .5).tolist() for l in contourpy.contour_generator(z=np.pad(maske.astype(float), 1).T).lines(.5)]


def _grob(P, tol=.7):
    """fewer corners (Douglas-Peucker)"""
    P = np.array(P, float)
    if len(P) < 5:
        return P.round(1).tolist()
    bleibt, stapel = np.zeros(len(P), bool), [(0, len(P) - 1)]
    bleibt[[0, -1]] = True
    while stapel:
        a, b = stapel.pop()
        if b - a < 2:
            continue
        d = P[b] - P[a]
        l = math.hypot(*d)
        q = P[a + 1:b] - P[a]
        h = np.abs(d[0] * q[:, 1] - d[1] * q[:, 0]) / l if l > 1e-9 else np.hypot(q[:, 0], q[:, 1])
        i = int(h.argmax())
        if h[i] > tol:
            bleibt[a + 1 + i] = True
            stapel += [(a, a + 1 + i), (a + 1 + i, b)]
    return P[bleibt].round(1).tolist()


def _groesstes(frei):
    hoch, best = np.zeros(frei.shape[1] + 1, int), 0
    for z in frei:
        hoch[:-1] = np.where(z, hoch[:-1] + 1, 0)
        st = []
        for i, h in enumerate(hoch):
            a = i
            while st and st[-1][1] >= h:
                a, g = st.pop()
                best = max(best, g * (i - a))
            st.append((a, h))
    return best


def rechne(d):
    from scipy import ndimage
    from scipy.signal import fftconvolve
    sys.path.insert(0, d['code'])
    sys.dont_write_bytecode = True
    from vibemill.app import bahn
    L, B, T = d['stock']
    n, m = int(math.ceil(L)), int(math.ceil(B))
    X, Y = np.meshgrid(np.arange(n) + .5, np.arange(m) + .5, indexing='ij')
    holz = (X <= L) & (Y <= B)
    for P in d['loecher']:
        holz &= ~AW._innen(P, X.ravel(), Y.ravel()).reshape(holz.shape)
    fuellen = lambda q: ndimage.binary_fill_holes(ndimage.binary_closing(np.pad(q, 3), iterations=2))[3:-3, 3:-3]          # (what is cut, and what lies inside it)
    alt = np.zeros((n, m), bool)
    for f in d.get('schon') or []:
        w = AW._weg(f['pfad'], bahn)
        if w is not None and len(w[0]):
            weg, _, R = _flaeche(w, f['werkzeuge'], f['ecke'], n, m)
            weg = weg[R:R + n, R:R + m]
            alt |= weg if f['seite'] != 'B' else weg[:, ::-1]
    alt = fuellen(alt)
    holz &= ~alt
    raus = np.zeros((n, m), bool)
    erlaubt = np.ones((2 * n + 1, 2 * m + 1), bool)          # [dx + n, dy + m]
    stift = np.ones_like(erlaubt)
    DX, DY = np.meshgrid(np.arange(-n, n + 1), np.arange(-m, m + 1), indexing='ij')
    fx = fy = False
    lauf = []
    for f in d['dateien']:
        w = AW._weg(f['pfad'], bahn)
        if w is None or not len(w[0]):
            continue
        lauf.append((f, w))
        s = -1 if f['seite'] == 'B' else 1
        gx, gy = f['versatz']
        x0, x1 = float(min(w[0].min(), w[3].min())) + gx, float(max(w[0].max(), w[3].max())) + gx
        y0, y1 = float(min(w[1].min(), w[4].min())) + gy, float(max(w[1].max(), w[4].max())) + gy
        a, b, c, e = d['bereich']
        erlaubt &= (x0 + DX >= a) & (x1 + DX <= b) & (y0 + s * DY >= c) & (y1 + s * DY <= e)
        if f['platte']:
            continue
        weg, mitte, R = _flaeche(w, f['werkzeuge'], f['ecke'], n, m)
        innen = weg[R:R + n, R:R + m]
        rand = weg.copy()
        rand[R:R + n, R:R + m] = False
        fx |= bool(rand[:R, R:R + m].any() or rand[R + n:, R:R + m].any())          # (it cuts over the board's end: then it belongs to that end)
        fy |= bool(rand[R:R + n, :R].any() or rand[R:R + n, R + m:].any())
        raus |= innen if s > 0 else innen[:, ::-1]
        # the setter, as seen from this file: its middle may not come under the bit
        tx, ty, tr = d['taster'][0] - gx - f['ecke'][0] + R, d['taster'][1] - gy - f['ecke'][1] + R, d['taster'][2] + TASTER
        r = max(11.0 if w[6].max(initial=0) == 2 else 0.0, *(float((f['werkzeuge'].get(str(int(q))) or [['', 1.6]])[0][1]) for q in np.unique(w[7]) if w[6][w[7] == q].max(initial=0) != 2), 0.0)
        zone = ndimage.distance_transform_edt(~mitte) <= tr + r if mitte.any() else mitte
        U, V = np.floor(tx - DX).astype(int), np.floor(ty - s * DY).astype(int)
        g = (U >= 0) & (U < zone.shape[0]) & (V >= 0) & (V < zone.shape[1])
        trifft = np.zeros_like(erlaubt)
        trifft[g] = zone[U[g], V[g]]
        erlaubt &= ~trifft
    for x, y, q in d.get('bohrt') or []:          # (a new pin hole keeps clear of those that are there; the very same one is no trouble)
        for u, v, w in d.get('drin') or []:
            weit = np.hypot(x + DX - u, y + DY - v)
            stift &= (weit >= (q + w) / 2 + 1.5) | (weit < .3)
    if not lauf or not raus.any():
        return dict(fehler='In diesem Auftrag steht nichts, das sich verschieben lässt.')
    voll = fuellen(raus)
    k = LUFT + 1
    brauch = ndimage.distance_transform_edt(~np.pad(voll, k)) <= LUFT
    # cells of the order without wood, for every shift: a hole keeps its distance, the board's own edge need not (many an order goes right up to it, and it was checked like that)
    zahl = lambda fehlt, teil: np.rint(fftconvolve(fehlt.astype(np.float32), teil[::-1, ::-1].astype(np.float32), mode='valid')).astype(int)[:2 * n + 1, :2 * m + 1]
    im_brett = np.ones((n, m), bool)
    draussen = np.pad(~im_brett, ((n, n), (m, m)), constant_values=True)
    holzda = (zahl(draussen, voll) <= 0) & (zahl(np.pad(~holz, ((n + k, n + k), (m + k, m + k))), brauch) <= 0)
    frei = erlaubt & holzda & stift
    innen = np.zeros((n, m), bool)
    innen[RAND:max(RAND, int(L) - RAND), RAND:max(RAND, int(B) - RAND)] = True
    mitten = frei & (zahl(np.pad(~innen, ((n, n), (m, m)), constant_values=True), voll) <= 0)
    jetzt = bool(frei[n, m])
    for q in (frei, mitten, erlaubt):
        if fx:
            q &= DX == 0
        if fy:
            q &= DY == 0
    out = dict(l=L, b=B, schon=[_grob(P) for P in _umriss(alt)] if alt.any() else [], umriss=[_grob(P) for P in _umriss(voll)], fest=('x' if fx else '') + ('y' if fy else ''), jetzt=jetzt, vorschlag=None,
               karten=dict(n=n, m=m, **{k: base64.b64encode(np.packbits(q.ravel()).tobytes()).decode() for k, q in (('holz', holzda), ('kommt', erlaubt), ('stift', stift))}), flaeche=int(voll.sum()))

    def genau(dx, dy):
        """this one place, looked at closely: where the height is touched off (raw wood that nothing cuts on either side, near the part, clear of holes, edges and the setter), and the real tools against what stands there"""
        weg = np.zeros((n, m), bool)
        u, v = np.nonzero(voll)
        u, v = u + dx, v + dy
        q = (u >= 0) & (u < n) & (v >= 0) & (v < m)
        weg[u[q], v[q]] = True
        gut = ndimage.distance_transform_edt(np.pad(holz & ~weg, 1))[1:-1, 1:-1] >= 9
        roh = ndimage.distance_transform_edt(np.pad(holz, 1))[1:-1, 1:-1]
        nah = ndimage.distance_transform_edt(~weg) if weg.any() else np.zeros((n, m))
        an, stoesst, seiten = {}, [], sorted({f['seite'] for f, _ in lauf if not f['platte']})
        for s in seiten:
            f = next(f for f, _ in lauf if f['seite'] == s and not f['platte'])
            MX, MY = X + f['ecke'][0] + f['versatz'][0], (B - Y if s == 'B' else Y) + f['ecke'][1] + f['versatz'][1]          # (on the bed)
            ok = gut & (np.hypot(MX - 279.94, MY - 195.19) > 40) & (np.hypot(MX - 291.15, MY - 205.1) > 40) & (MX > d['bereich'][0] + 4) & (MX < d['bereich'][1] - 4) & (MY > d['bereich'][2] + 4) & (MY < d['bereich'][3] - 4)
            if ok.any():
                i, j = np.unravel_index(int(np.where(ok, nah, np.inf).argmin()), ok.shape)
                an[s] = [float(X[i, j]), float(Y[i, j])]
            elif f.get('antast'):          # (none stays free to the end: then where the order touches off itself, moved along, as long as there is raw wood now. While a board lies, its first touch holds)
                x, y = f['antast'][0] + dx, f['antast'][1] + dy
                i, j = int(math.floor(x)), int(math.floor(y))
                if 0 <= i < n and 0 <= j < m and roh[i, j] >= 4 and np.hypot(MX[i, j] - 279.94, MY[i, j] - 195.19) > 40 and np.hypot(MX[i, j] - 291.15, MY[i, j] - 205.1) > 40 and d['bereich'][0] < MX[i, j] < d['bereich'][1] and d['bereich'][2] < MY[i, j] < d['bereich'][3]:
                    an[s] = [round(x, 2), round(y, 2)]
        for f, w in lauf:
            for name, p in (d.get('platten') or {}).items():
                s = -1 if f['seite'] == 'B' else 1
                r = AW._platte(dict(f, versatz=[f['versatz'][0] + dx, f['versatz'][1] + s * dy]), w, name, p)
                stoesst += [dict(q, datei=f['name']) for q in r['stoesst']]
        drin = -n <= dx <= n and -m <= dy <= m
        return dict(geht=bool(drin and frei[dx + n, dy + m]), holzda=bool(drin and holzda[dx + n, dy + m]), stift=bool(drin and stift[dx + n, dy + m]), antasten=an if len(an) == len(seiten) else {}, stoesst=stoesst)

    for feld in (mitten, frei):
        if out['vorschlag'] or not feld.any():
            continue
        # as little waste as possible: the nearest to each corner of the free field, whatever its shape, and of those the one that leaves the biggest whole piece
        ii, jj = np.nonzero(feld)
        wahl = {(int(ii[q]), int(jj[q])) for u, v in ((1, 1), (1, -1), (-1, 1), (-1, -1)) for g in (.02, 1, 50) for q in [int((u * ii * g + v * jj).argmin())]}
        q = int((abs(ii - n) + abs(jj - m)).argmin())
        wahl.add((int(ii[q]), int(jj[q])))
        wert = {}
        for i, j in wahl:
            g = holz.copy()
            u, v = np.nonzero(voll)
            u, v = u + i - n, v + j - m
            q = (u >= 0) & (u < g.shape[0]) & (v >= 0) & (v < g.shape[1])
            g[u[q], v[q]] = False
            wert[i - n, j - m] = _groesstes(g[::3, ::3])
        best = max(wert.values())
        for p in sorted(wert, key=lambda p: (wert[p] < .96 * best, abs(p[0]) + abs(p[1]) if wert[p] >= .96 * best else -wert[p]))[:6]:
            g = genau(*p)
            if g['antasten'] and not g['stoesst']:
                out['vorschlag'] = [int(p[0]), int(p[1])]
                break
    if d.get('soll') is not None:
        out.update(genau(*(int(round(v)) for v in d['soll'])))
    return out


def umrisse(d):
    """{file: outlines of what it cuts, in millimetres of the board (or of the sacrificial board, when it works on that) as it lies for this file}: for the drawing on the job's page (werkstatt_lagebild.py)"""
    from scipy import ndimage
    sys.path.insert(0, d['code'])
    sys.dont_write_bytecode = True
    from vibemill.app import bahn
    out = {}
    for f in d['dateien']:
        n, m = int(math.ceil(f['stock'][0])), int(math.ceil(f['stock'][1]))
        w = AW._weg(f['pfad'], bahn)
        if w is None or not len(w[0]):
            continue
        weg, _, R = _flaeche(w, f['werkzeuge'], f['ecke'], n, m)
        weg = weg[R:R + n, R:R + m]
        art = max(int(w[6].max(initial=0)), 0)
        voll = weg if f['platte'] or art == 2 and weg.sum() < 400 else ndimage.binary_fill_holes(ndimage.binary_closing(np.pad(weg, 3), iterations=2))[3:-3, 3:-3]
        out[f['name']] = dict(umriss=[_grob(P, .5) for P in _umriss(voll)][:60], laser=art == 2)
    return out


if __name__ == '__main__':
    ein = json.load(sys.stdin)
    print(json.dumps(umrisse(ein) if ein.get('art') == 'umrisse' else rechne(ein)))

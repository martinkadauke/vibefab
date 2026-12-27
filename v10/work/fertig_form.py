"""vibeFab: the finished piece out of the workpiece it was milled from (numpy, scipy; called by schaubild_netz.py on the compute server, so that
everything that shows a piece has the finished one: its photo, the title of a film, the shape under the user's finger):

  heraus(corners, faces, colours, stock, rund)     -> the same three with only the finished pieces in them, what was found (None: nothing to take apart), and how much that is (cm³)

A mill leaves the piece in what it came from, on tabs or a thin skin; it is broken or sawn out by hand. The same is done here, by fixed deterministic rules:
  1. The workpiece is filled with small cubes. Where it is thinner than a certain measure it is taken away, 0.8 mm first and a little more each time, until it falls into parts. Nothing falls apart up to 3.4 mm: it is one piece.
     In a board also stronger bridges count, those that are sawn through by hand (up to 12 mm, and at most six tenths of the board's thickness), but only when at least two thirds of the way around the part are cut free already.
  2. A part that still reaches one of the outer sides of the stock is what is left over; one that does not is a finished piece. Do all of them reach a side, the whole workpiece is the piece (a tile, a plate with holes).
  3. In a board what falls out of a window is no finished piece: a part that lies in a hole of a finished one, and that nobody has worked on. If the board itself is worked on beside its cuts, it is one of the pieces, and then what
     falls out of it likewise. A smooth part beside them is a piece as good as any (a ceiling cut out of the same board as a gable was once taken for waste). Is nothing at all worked on, nothing says
     which is which, a frame or what was in it, and the whole workpiece is shown.
  4. The border between them lies where the bridge was, and the stump of a bridge goes with the rest."""
import numpy as np
from scipy import ndimage as N
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

WUERFEL, DUENN, STEGE, FREI, KRUEMEL, RAND = 12_000_000, (.8, 1.3, 1.9, 2.6, 3.4), (5, 7, 9, 12), .66, .02, 1.2


def punkte(v, f, n, seed=1):
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    l = np.linalg.norm(np.cross(b - a, c - a), axis=1)
    rng = np.random.default_rng(seed)
    i = rng.choice(len(l), n, p=l / l.sum())
    s, t = rng.random(n), rng.random(n)
    um = s + t > 1
    s[um], t[um] = 1 - s[um], 1 - t[um]
    return a[i] + (b[i] - a[i]) * s[:, None] + (c[i] - a[i]) * t[:, None]


def koerper(v, f):
    """number of the connected body of every triangle"""
    _, m = connected_components(coo_matrix((np.ones(len(f) * 2), (np.r_[f[:, 0], f[:, 1]], np.r_[f[:, 1], f[:, 2]])), shape=(len(v), len(v))), directed=False)
    return np.unique(m[f[:, 0]], return_inverse=True)[1]


def fuellen(v, f, rund=False):
    """(solid cubes, their size, where cube 0 begins). A board is solid between the lowest and the highest skin over every spot (its mesh need not be closed: it is not, where something goes through); a figure is what its skin
    encloses"""
    lo, weit = v.min(0), np.maximum(v.max(0) - v.min(0), .5)
    z = max(.3, float(np.prod(weit) / WUERFEL) ** (1 / 3))
    form = np.ceil(weit / z).astype(int) + 7
    flaeche = float(np.linalg.norm(np.cross(v[f[:, 1]] - v[f[:, 0]], v[f[:, 2]] - v[f[:, 0]]), axis=1).sum() / 2)
    p = np.r_[punkte(v, f, int(min(9e6, max(4e5, 7 * flaeche / z ** 2)))), v]
    i = np.floor((p - lo) / z).astype(int) + 3
    if not rund:
        k, n = i[:, 0] * form[1] + i[:, 1], form[0] * form[1]
        oben, unten = np.full(n, -1), np.full(n, form[2])
        np.maximum.at(oben, k, i[:, 2])
        np.minimum.at(unten, k, i[:, 2])
        oben, unten = oben.reshape(form[:2]), unten.reshape(form[:2])
        leer = N.binary_closing(oben >= 0, iterations=1) & (oben < 0)          # (a spot no point fell on)
        if leer.any():
            nah = N.distance_transform_edt(oben < 0, return_distances=False, return_indices=True)
            oben[leer], unten[leer] = oben[nah[0][leer], nah[1][leer]], unten[nah[0][leer], nah[1][leer]]
        h = np.arange(form[2])
        return (h >= unten[:, :, None]) & (h <= oben[:, :, None]), z, lo
    voll = np.zeros(form, bool)
    voll[i[:, 0], i[:, 1], i[:, 2]] = True
    return N.binary_fill_holes(N.binary_closing(voll, iterations=1)), z, lo


def teile(v, f, rund=False):
    """-> (one number for every triangle, 0 … n-1; how thick what was taken away had been; a board: the same numbers from 1 on over every spot, seen from above; cm³ of every part). All 0: one piece"""
    voll, z, lo = fuellen(v, f, rund)
    tief = N.distance_transform_edt(voll)
    dick = voll.sum(2) * z
    stark = float(np.median(dick[dick > .5])) if (dick > .5).any() else 0.0
    for r in (*DUENN, *(s for s in STEGE if not rund and s <= .6 * stark)):
        kern = tief > max(1.01, r / 2 / z)
        m, n = N.label(kern)
        if n < 2:
            continue
        gr = np.bincount(m.ravel(), minlength=n + 1)[1:]
        gut = [i + 1 for i in np.argsort(-gr) if gr[i] > KRUEMEL * gr.sum()][:8]
        if len(gut) < 2:
            continue
        nr = np.zeros(n + 1, int)
        nr[gut] = np.arange(1, len(gut) + 1)
        w = nr[m]
        q = np.clip(np.floor((v[f].mean(1) - lo) / z).astype(int) + 3, 0, np.array(voll.shape) - 1).T
        if rund:
            nah = N.distance_transform_edt(w == 0, return_distances=False, return_indices=True)
            i = w[tuple(nah[:, q[0], q[1], q[2]])] - 1
            inhalt = np.bincount(w[tuple(nah)][voll], minlength=len(gut) + 1)[1:] * z ** 3 / 1000
        else:          # (a board, seen from above: every part grows back through the wood only, never across a cut; they meet in the bridges)
            land, fest = w.max(2), dick > 1.0
            for _ in range(int(8 * r / z) + 40):
                neu = np.where((land == 0) & fest, N.grey_dilation(land, size=(3, 3)), land)
                if (neu == land).all():
                    break
                land = neu
            if r > DUENN[-1]:          # (how much of the way around it is cut free?)
                frei = []
                for k in range(1, len(gut) + 1):
                    um = (land == k) & N.binary_dilation(land != k)
                    am = (land == k) & N.binary_dilation((land > 0) & (land != k))
                    frei.append(1 - am.sum() / max(1, um.sum()))
                if max(frei[1:] or [0]) < FREI:          # (the first one is the biggest: the board itself)
                    continue
            # the stumps: near a bridge, and narrower than one
            kreis = np.hypot(*np.mgrid[-40:41, -40:41]) * z <= r / 2 + 1.2
            kreis = kreis[np.ix_(kreis.any(1), kreis.any(0))]
            for k in range(2, len(gut) + 1):
                am = (land == k) & N.binary_dilation((land > 0) & (land != k))
                if am.any():
                    nahe = N.distance_transform_edt(~am) * z < r + 4
                    land[(land == k) & nahe & ~N.binary_opening(land == k, kreis)] = 1
            i2 = N.distance_transform_edt(land == 0, return_distances=False, return_indices=True)
            i = land[i2[0][q[0], q[1]], i2[1][q[0], q[1]]] - 1
            # (a column counts both the cube its top lies in and the one of its bottom: half a cube too much on the average)
            inhalt = np.bincount(land.ravel(), weights=np.maximum(dick - z / 2, 0).ravel(), minlength=len(gut) + 1)[1:] * z ** 2 / 1000
        # a scrap that fell to the wrong side hangs on its neighbour: every part keeps its biggest body, the rest goes to whom it touches
        for _ in range(3):
            aend = False
            for k in range(len(gut)):
                j = np.nonzero(i == k)[0]
                if not len(j):
                    continue
                b = koerper(v, f[j])
                zahl = np.bincount(b)
                fremd = j[(b != zahl.argmax()) & (zahl[b] < .2 * zahl.max())]
                if not len(fremd):
                    continue
                ecke = np.full(len(v), -1)
                for o in range(len(gut)):
                    if o != k:
                        ecke[f[i == o].ravel()] = o
                neu = ecke[f[fremd]].max(1)
                i[fremd[neu >= 0]] = neu[neu >= 0]
                aend |= bool((neu >= 0).any())
            if not aend:
                break
        return i, r, None if rund else land, inhalt
    return np.zeros(len(f), int), 0.0, None, np.array([voll.sum() * z ** 3 / 1000])


def _bearbeitet(v, f, i, n, gebrannt):
    """for every part of a board: is something done to its faces beside the cuts around it? Seen from above and from below: a good part of it lies deeper than the bare board, or is burnt"""
    m, a, b, c = v[f].mean(1), v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    kreuz = np.cross(b - a, c - a)[:, 2] / 2
    out = np.zeros(n, bool)
    for oben in (True, False):
        j = kreuz > 0 if oben else kreuz < 0
        if not j.any():
            continue
        h, w = m[j, 2], np.abs(kreuz[j])
        zahl, kante = np.histogram(h, bins=max(1, int(np.ptp(h) / .25) + 1), weights=w)
        blank = kante[zahl.argmax()] + (kante[1] - kante[0]) / 2          # (the height most of it lies at is the bare face)
        tiefer = (blank - h if oben else h - blank) > .3
        halb = np.ptp(v[:, 2]) * .85          # (the floor of a cut that goes nearly through says nothing about the piece beside it)
        zaehlt = tiefer & (np.abs(h - blank) < halb)
        ganz = np.bincount(i[j], w, minlength=n)
        out |= np.bincount(i[j][zaehlt], w[zaehlt], minlength=n) > .06 * np.maximum(ganz, 1)
    if gebrannt is not None and gebrannt.any():
        g = gebrannt[f].any(1)
        out |= np.bincount(i[g], minlength=n) > .002 * np.maximum(np.bincount(i, minlength=n), 1)
    return out


def fertig(v, f, stock=None, rund=False, gebrannt=None):
    """-> (the triangles of the finished pieces, how many pieces, how many leftovers, how thin the bridge was, cm³ of the pieces). rund: from a block on the 4th axis, held at its low end"""
    lo, hi = (np.array(q, float) for q in stock) if stock else (v.min(0), v.max(0))
    i, r, land, inhalt = teile(v, f, rund)
    n = i.max() + 1
    if n < 2:
        return np.ones(len(f), bool), 1, 0, 0.0, float(inhalt.sum())
    # which of them still has a good part of one of the sides the stock had? (Up and down says nothing: a piece lies in its board as thick as this. The four sides of a board count, of a block on the 4th axis its two ends. That a tusk
    # comes close to the end is not enough: it is the flat face of the stock that is looked for)
    a, b, c = v[f[:, 0]], v[f[:, 1]], v[f[:, 2]]
    kreuz = np.cross(b - a, c - a) / 2
    flaeche, m, weit, seite = np.linalg.norm(kreuz, axis=1), (a + b + c) / 3, hi - lo, np.zeros(n, bool)
    for x in (0,) if rund else (0, 1):
        ganz = np.prod(np.delete(weit, x))
        for ende in (m[:, x] < lo[x] + RAND, m[:, x] > hi[x] - RAND):
            j = ende & (np.abs(kreuz[:, x]) > .9 * flaeche)
            seite |= np.bincount(i[j], flaeche[j], minlength=n) > .04 * ganz
    gut = [k for k in range(n) if not seite[k]]
    if gut and not rund:
        wert = _bearbeitet(v, f, i, n, gebrannt)
        if not wert.any():
            gut = []
        else:
            gut += [k for k in range(n) if seite[k] and wert[k]]
            loch = {k: N.binary_fill_holes(land == k + 1) for k in gut}
            gut = [k for k in gut if wert[k] or not any(o != k and loch[o][land == k + 1].mean() > .9 for o in gut)]
    if not gut or len(gut) == n:
        return np.ones(len(f), bool), 1, 0, 0.0, float(inhalt.sum())
    return np.isin(i, gut), len(gut), n - len(gut), r, float(inhalt[gut].sum())


def heraus(v, f, c=None, stock=None, rund=False):
    """what schaubild_netz.py asks for each workpiece: (corners, faces, colours) of the finished pieces, or the same again when there is nothing to take apart"""
    v, f = np.asarray(v, float), np.asarray(f, np.int64)
    gut, n, rest, r, cm3 = fertig(v, f, stock, rund, None if c is None else (np.asarray(c).reshape(len(v), -1) != 255).any(1))
    if gut.all():
        return v, f, c, None, cm3
    e, h = np.unique(f[gut], return_inverse=True)
    return v[e], h.reshape(-1, 3), None if c is None else np.asarray(c)[e], dict(stuecke=int(n), rest=int(rest), steg=float(r)), cm3

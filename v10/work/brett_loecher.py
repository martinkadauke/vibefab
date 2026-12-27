"""vibeFab: what is missing in the board a job lies on: a hole, a cut-out. The order says it in its einrichten.json, per file or for all, in millimetres from the board's front left corner as it lies for this file:

  "stock_loecher": [ [x, y, length, width],  [[x, y], [x, y], …],  {"zug": [[x, y, b], …]} ]          a rectangle, corners, or an outline of lines and arcs (kontur.py)

loecher() gives them all as corners. Runs on the server and on the compute server."""
import json
import os
import re
from pathlib import Path

import kontur as K
import nasweg


def quelle(m):
    """the folder an order was made in. vibemill's long answer about one order says it itself, its list only with the version"""
    return str(m.get('quelle') or (m.get('fassung') or {}).get('quelle') or '').replace('\\', '/')


def weg(m):
    """the same folder below the shared one: 'Projects/…', '' when it is not there"""
    return nasweg.rest(quelle(m))


def blatt(m, datei):
    """this file's page of the order's einrichten.json, out of the folder it was made in; {} when that cannot be read"""
    q = weg(m)
    if not q:
        return {}
    try:
        d = json.loads((Path(os.environ.get('VIBEMILL_NAS') or os.environ.get('VIBE_NAS') or '/nas') / q / 'einrichten.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}
    b = (d.get('dateien') or {}).get(datei) or {}
    return dict({k: v for k, v in d.items() if k != 'dateien'}, **(b if isinstance(b, dict) else {}))


def achse4(b):
    """is it turned on the fourth axis for this file? Then it lies on nothing, and its zero is the end of the block. (some orders say it only in their zero: "4th Axis: X-Versatz ...")"""
    return bool(b.get('dreh') or 'Achse' in str(b.get('halten') or '') or re.search(r'4th Axis|4\.\s?Achse', str(b.get('origin') or ''), re.I))


def an_platte(b):
    """does this page describe work on the sacrificial board itself? The order says so: "werkstueck": "opferplatte", or a set-up that is called after it ("A_platte")"""
    return b.get('werkstueck') == 'opferplatte' or bool(re.search(r'(^|[^a-zäöü])(opfer)?platte$', str(b.get('aufspannung') or '').strip().lower())) or bool(re.match(r'\s*(?:mdf-?)?opferplatte\b', str(b.get('z_probe') or ''), re.I))


def selbes(a, b):
    """are these the measures of one and the same board? Turned over it may have lost its trued edges, and be planed thinner"""
    a, b = ([float(v or 0) for v in (list(x or []) + [0, 0, 0])[:3]] for x in (a, b))
    return all(abs(p - q) < 12 for p, q in zip(sorted(a[:2]), sorted(b[:2]))) and (not a[2] or not b[2] or abs(a[2] - b[2]) < 8)


def dazwischen(m, datei):
    """was something else milled between this job and an earlier one on the same board (the pins into what it will lie on)?"""
    f = fremd(m)          # (what says itself that it is for the sacrificial board was always kept apart)
    l = [str(q.get('datei') or '') for q in m.get('jobs') or m.get('dateien') or [] if q.get('datei') not in f]
    if datei not in l:
        return False
    s = [blatt(m, d).get('stock') for d in l[:l.index(datei) + 1]]
    gleich = [not x or not s[-1] or selbes(x, s[-1]) for x in s]
    return False in gleich and True in gleich[:gleich.index(False)]


ORT = re.compile(r'X\s*(-?\d+(?:[.,]\d+)?)\s*/\s*Y\s*(-?\d+(?:[.,]\d+)?)')


def _kopf(ordner, datei):
    try:
        with open(ordner / datei, encoding='utf-8', errors='replace') as f:
            return f.read(1500)
    except (OSError, TypeError):
        return ''


def seite_im_namen(datei):
    """'hinten' or 'vorn' when the job says itself which side it works on, else ''"""
    n = str(datei)
    return 'hinten' if HINTEN.search(n) else 'vorn' if VORN.search(n) else ''


def nullhoehen(m, dateien, ordner=None):
    """ordner: where the files lie; an older order says only in their first lines that it goes by a planed surface.
    {file: how far its zero lies from that of the first job on this side}. A job may be reckoned from a surface that an earlier one has planed: it says so itself (z0_flaeche), and what is touched off at the same spot later goes
    by the same surface. Without this the pictures showed all of those jobs too shallow by what had been planed off (e.g. 3.97 mm)"""
    out, orte, plan = {}, [], None
    for d in dateien:
        b, kopf = blatt(m, d), _kopf(ordner, d) if ordner else ''
        t = ORT.search(str(b.get('z_probe') or ''))
        ort, z = tuple(float(v.replace(',', '.')) for v in t.groups()) if t else None, None
        try:
            z = float(b['z0_flaeche']['z'])
        except (KeyError, TypeError, ValueError):
            z = next((q for o, q in orte if ort and abs(o[0] - ort[0]) < 1 and abs(o[1] - ort[1]) < 1), None)
        if z is None and plan is not None and re.search(r'Z0\s*=[^)]*geplante Fl', kopf):
            z = plan
        if z is not None and ort:
            orte.append((ort, z))
        t = re.search(r'plan auf Z\s*(-?\d+(?:\.\d+)?)', kopf)
        plan = float(t[1]) if t else plan
        out[d] = z or 0.0
    return out


def fremd(m):
    """the jobs of an order that work on something else than its board: the sacrificial board gets its pin holes while the board lies aside. What they take away is not
    missing in the board, and the board is not in the way there. An order for the sacrificial board alone has none: there it is the workpiece"""
    l = {q['datei']: an_platte(blatt(m, q['datei'])) for q in m.get('jobs') or m.get('dateien') or [] if q.get('datei')}
    return {d for d, ja in l.items() if ja} if not all(l.values()) else set()


HINTEN, VORN = re.compile(r'r(?:ue|ü)ck(?:seite)?|unterseite|(?:^|_)unten(?:_|\.|$)', re.I), re.compile(r'vorne?(?:_|\.|$)|vorderseite|oberseite|(?:^|_)oben(?:_|\.|$)', re.I)


def seiten(dateien):
    """{file: 'A' or 'B'}: which way up the board lies for each file of an order. dateien: {file: its set-up as the order calls it}. Most say it with a letter ("B_unterseite", "02_B_rundung.nc"); a tile of the relief
    says "A_rueckseite" for its back and nothing at all for its front: then the words tell which files belong together, and the other side is the other letter"""
    buchst = lambda d, a: (re.match(r'\s*([AB])(?:_|\b)', str(a or '')) or re.search(r'(?:^|_)([AB])_', d) or [None, ''])[1]
    wort = lambda d, a: 'h' if HINTEN.search('%s %s' % (a or '', d)) else 'v' if VORN.search('%s %s' % (a or '', d)) else ''
    alle = {d: (buchst(d, a), wort(d, a)) for d, a in dateien.items()}
    heisst = {}          # (which letter the back, the front has here)
    for b, w in alle.values():
        if b and w:
            heisst.setdefault(w, b)
    for w, x in (('h', 'v'), ('v', 'h')):
        if w not in heisst and x in heisst:
            heisst[w] = 'B' if heisst[x] == 'A' else 'A'
    heisst.setdefault('h', 'B')
    heisst.setdefault('v', 'A')
    return {d: b or heisst.get(w, 'A') for d, (b, w) in alle.items()}


def umriss(q):
    """one entry as corners, or None"""
    try:
        if isinstance(q, dict):
            z = K.pruefen(q['zug'])
            return K.punkte(z, .03) if z else None
        if len(q) >= 3 and isinstance(q[0], (list, tuple)):
            return [[float(p[0]), float(p[1])] for p in q]
        x, y, l, b = (float(v) for v in q[:4])
        return [p[:2] for p in K.rechteck(x, y, l, b)] if l > 0 and b > 0 else None
    except (TypeError, ValueError, IndexError, KeyError):
        return None


def loecher(m, datei):
    b = blatt(m, datei)
    l, n = b.get('stock_loecher') or [], (b.get('verlegt') or {}).get('loecher') or 0
    if n and _neues_brett(m):          # (the last ones are what an earlier try had cut into the board before: they are not in a new one)
        l = l[:-n]
    return [u for u in (umriss(q) for q in l) if u]


def _neues_brett(m):
    """has the user said since this version came in that a new board is taken? (known on vibeFab's server only)"""
    try:
        import werkstatt_reihe as R
        seit, selbst = R.anfang(m)
        return bool(seit) and not selbst and seit > R._iso(m.get('erstellt'))
    except Exception:
        return False


def ausschneiden(h, res, lo, luft):
    """takes the holes out of a field of heights (rows of y, cells of res mm from the front left corner)"""
    import numpy as np
    ny, nx = h.shape
    for P in lo:
        xs, ys, n = [p[0] for p in P], [p[1] for p in P], len(P)
        i0, i1, j0, j1 = max(0, int(min(xs) / res) - 1), min(nx, int(max(xs) / res) + 2), max(0, int(min(ys) / res) - 1), min(ny, int(max(ys) / res) + 2)
        if i1 <= i0 or j1 <= j0:
            continue
        x, y = np.meshgrid((np.arange(i0, i1) + .5) * res, (np.arange(j0, j1) + .5) * res)
        drin = np.zeros(x.shape, bool)
        for a in range(n):
            (ax, ay), (bx, by) = P[a], P[(a + 1) % n]
            if ay != by:
                drin ^= ((ay > y) != (by > y)) & (x < (bx - ax) * (y - ay) / (by - ay) + ax)
        h[j0:j1, i0:i1][drin] = luft
    return h


def nahe(lo, x, y, luft=0.0):
    """does this point lie in one of the holes, or closer than luft to its edge?"""
    return any(K.innen(P, x, y) or luft > 0 and K.abstand(P, x, y) < luft for P in lo)

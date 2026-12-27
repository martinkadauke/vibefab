"""vibeFab: an outline as straight lines and arcs, exactly. Needed for leftover boards, which must carry their cut-out holes as CAD or, better, as a mathematical equation.

  zug = [[x, y, b], …]     closed; from each corner to the next runs a straight line (b = 0) or an arc of the angle 4·atan(b), b > 0 to the left (against the clock), as DXF has it. Millimetres

Only the standard library: it runs on the server, in the CAD environment and on the compute server alike."""
import math


def _bogen(p, q, b):
    """(centre x, y, radius, start angle, angle to go) of the arc from p to q"""
    dx, dy = q[0] - p[0], q[1] - p[1]
    h = (1 - b * b) / (4 * b)          # (centre: from the middle of the chord to its left, in chords)
    cx, cy = (p[0] + q[0]) / 2 - dy * h, (p[1] + q[1]) / 2 + dx * h
    return cx, cy, math.hypot(p[0] - cx, p[1] - cy), math.atan2(p[1] - cy, p[0] - cx), 4 * math.atan(b)


def stuecke(zug):
    """(corner, next corner, b) all round"""
    return [(zug[i], zug[(i + 1) % len(zug)], (zug[i][2] if len(zug[i]) > 2 else 0) or 0) for i in range(len(zug))]


def punkte(zug, fein=.02):
    """the outline as points; the straight lines between them are at most `fein` beside it"""
    out = []
    for p, q, b in stuecke(zug):
        out.append([p[0], p[1]])
        if abs(b) < 1e-7:
            continue
        cx, cy, r, a, w = _bogen(p, q, b)
        n = max(1, math.ceil(abs(w) / (2 * math.acos(max(-1.0, 1 - min(fein, r) / r))))) if r > 1e-9 else 1
        out += [[cx + r * math.cos(a + w * k / n), cy + r * math.sin(a + w * k / n)] for k in range(1, n)]
    return out


def flaeche(zug):
    """square millimetres; > 0: it runs against the clock"""
    s = 0.0
    for p, q, b in stuecke(zug):
        s += (p[0] * q[1] - q[0] * p[1]) / 2
        if abs(b) >= 1e-7:
            _, _, r, _, w = _bogen(p, q, b)
            s += r * r * (w - math.sin(w)) / 2
    return s


def kasten(zug):
    """x0, y0, x1, y1"""
    P = punkte(zug, .002)
    return min(p[0] for p in P), min(p[1] for p in P), max(p[0] for p in P), max(p[1] for p in P)


def schieben(zug, dx, dy):
    return [[round(p[0] + dx, 4), round(p[1] + dy, 4), p[2] if len(p) > 2 else 0] for p in zug]


def spiegeln(zug, breite):
    """turned over the long edge: x stays, y runs the other way (and with it every arc)"""
    return [[p[0], round(breite - p[1], 4), -(p[2] if len(p) > 2 else 0) or 0] for p in zug]


def drehen(zug, grad, l, b):
    """turned by 0, 90, 180 or 270 degrees against the clock, on a board of l × b; its front left corner is zero again"""
    f = {0: lambda x, y: (x, y), 90: lambda x, y: (b - y, x), 180: lambda x, y: (l - x, b - y), 270: lambda x, y: (y, l - x)}[int(grad) % 360]
    return [[*(round(v, 4) for v in f(p[0], p[1])), p[2] if len(p) > 2 else 0] for p in zug]


def rechteck(x, y, l, b):
    return [[x, y, 0], [x + l, y, 0], [x + l, y + b, 0], [x, y + b, 0]]


def kreis(zug, tol=.03):
    """(x, y, diameter) when it is nothing but a round hole"""
    if not all(abs(b) >= 1e-7 for _, _, b in stuecke(zug)) or len({b > 0 for _, _, b in stuecke(zug)}) != 1:
        return None
    B = [_bogen(p, q, b) for p, q, b in stuecke(zug)]
    x, y, r = (sum(q[i] * abs(q[4]) for q in B) / sum(abs(q[4]) for q in B) for i in range(3))
    return (round(x, 3), round(y, 3), round(2 * r, 3)) if all(math.hypot(q[0] - x, q[1] - y) <= tol and abs(q[2] - r) <= tol for q in B) else None


def innen(P, x, y):
    """does the point lie in the outline (points)?"""
    drin, n = False, len(P)
    for i in range(n):
        (ax, ay), (bx, by) = P[i][:2], P[(i + 1) % n][:2]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            drin = not drin
    return drin


def abstand(P, x, y):
    """how far the point is from the outline (points)"""
    best = float('inf')
    for i in range(len(P)):
        (ax, ay), (bx, by) = P[i][:2], P[(i + 1) % len(P)][:2]
        dx, dy = bx - ax, by - ay
        t = max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / (dx * dx + dy * dy))) if dx or dy else 0.0
        best = min(best, math.hypot(ax + t * dx - x, ay + t * dy - y))
    return best


# ---------------------------------------------------------------- many points -> few lines and arcs
def _kreis3(a, b, c):
    ax, ay, bx, by = a[0] - c[0], a[1] - c[1], b[0] - c[0], b[1] - c[1]
    d = 2 * (ax * by - ay * bx)
    if abs(d) < 1e-9:
        return None
    u, v = ax * ax + ay * ay, bx * bx + by * by
    x, y = (by * u - ay * v) / d, (ax * v - bx * u) / d
    return x + c[0], y + c[1], math.hypot(x, y)


def _passt(P, i, j, tol):
    """what runs from point i to point j within tol: 0 a line, else the arc's b; None: neither"""
    p, q = P[i], P[j]
    dx, dy = q[0] - p[0], q[1] - p[1]
    l = math.hypot(dx, dy)
    if j == i + 1:
        return 0.0
    if l > 1e-9 and all(abs((P[k][0] - p[0]) * dy - (P[k][1] - p[1]) * dx) <= tol * l for k in range(i + 1, j)):
        return 0.0
    m = (i + j) // 2
    k = _kreis3(p, P[m], q)
    if not k or k[2] > 20000:
        return None
    x, y, r = k
    if any(abs(math.hypot(P[n][0] - x, P[n][1] - y) - r) > tol for n in range(i + 1, j)):
        return None
    # (the points must run round one way, and not further than most of a circle: past that the ends say too little)
    a0, w = math.atan2(p[1] - y, p[0] - x), 0.0
    links = (P[m][0] - p[0]) * (q[1] - p[1]) - (P[m][1] - p[1]) * (q[0] - p[0]) > 0
    for n in range(i + 1, j + 1):
        a = math.atan2(P[n][1] - y, P[n][0] - x)
        s = (a - a0 + math.pi) % (2 * math.pi) - math.pi
        if (s < -1e-9) if links else (s > 1e-9):
            return None
        w += s
        a0 = a
        # (between two points the line cuts the corner of the arc: that much it may be beside it too)
        if r * (1 - math.cos(s / 2)) > tol * 2:
            return None
    return math.tan(w / 4) if abs(w) < 5.2 else None


def aus_punkten(P, tol=.01):
    """a closed ring of many points as few lines and arcs, nowhere more than tol beside it"""
    P = [[float(p[0]), float(p[1])] for p in P]
    if len(P) > 1 and math.hypot(P[0][0] - P[-1][0], P[0][1] - P[-1][1]) < 1e-6:
        P.pop()
    P = [p for i, p in enumerate(P) if math.hypot(p[0] - P[i - 1][0], p[1] - P[i - 1][1]) > 1e-6]
    n = len(P)
    if n < 3:
        return [[*p, 0] for p in P]

    def knick(i):
        a, b, c = P[i - 1], P[i], P[(i + 1) % n]
        return abs((math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0]) + math.pi) % (2 * math.pi) - math.pi)
    s = max(range(n), key=knick)          # (from its sharpest corner on: a smooth run is not cut in the middle)
    P = P[s:] + P[:s] + [P[s]]
    out, i = [], 0
    while i < n:
        gut, b, weit = i + 1, 0.0, 2
        while i + weit <= n:          # (further and further, then the last bit by halves)
            v = _passt(P, i, i + weit, tol)
            if v is None:
                break
            gut, b, weit = i + weit, v, weit * 2
        lo, hi = gut, min(n, i + weit)
        while hi - lo > 1:
            m = (lo + hi) // 2
            v = _passt(P, i, m, tol)
            if v is None:
                hi = m
            else:
                lo, gut, b = m, m, v
        if hi == n and hi > gut:
            v = _passt(P, i, n, tol)
            if v is not None:
                gut, b = n, v
        out.append([round(P[i][0], 4), round(P[i][1], 4), round(b, 7) if abs(b) > 1e-7 else 0])
        i = gut
    return out


def svg(zug, hoehe=None):
    """the path for a drawing; hoehe: y runs down there"""
    y = (lambda v: hoehe - v) if hoehe is not None else (lambda v: v)
    out = ['M%g %g' % (zug[0][0], y(zug[0][1]))]
    for p, q, b in stuecke(zug):
        if abs(b) < 1e-7:
            out.append('L%g %g' % (q[0], y(q[1])))
        else:
            r = _bogen(p, q, b)[2]
            out.append('A%g %g 0 %d %d %g %g' % (r, r, abs(b) > 1, (b > 0) ^ (hoehe is not None), q[0], y(q[1])))
    return ''.join(out) + 'Z'


def pruefen(zug):
    """numbers that make an outline, or None"""
    try:
        z = [[round(float(p[0]), 4), round(float(p[1]), 4), round(float(p[2]), 7) if len(p) > 2 and p[2] else 0] for p in zug]
    except (TypeError, ValueError, IndexError):
        return None
    if not 2 <= len(z) <= 1200 or any(not math.isfinite(v) or abs(v) > 10000 for p in z for v in p):
        return None
    return z if abs(flaeche(z)) > .05 else None

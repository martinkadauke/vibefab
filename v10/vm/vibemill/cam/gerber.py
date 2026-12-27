# -*- coding: utf-8 -*-
"""Read Gerber (RS-274X) and Excellon → shapely areas or drill holes (circuit boards).

What KiCad writes is read (also Kelvin, the Rust port of KiCad 10):
- Gerber: %FS (L, A), %MO (MM/IN), %AD with C/R/O/P and macros (%AM: primitives 1, 4, 5, 7, 20, 21, variables,
  calculations + − x /), D01/D02/D03, G01/G02/G03 with G75 (G74 on a best-effort basis), G36/G37 regions, %LPD/%LPC.
  Attributes (%TF/%TA/%TO/%TD) only matter for detecting traces (AperFunction Conductor).
  Rejected (an error is better than wrong copper): %SR (step & repeat), %IPNEG, %LM/%LR/%LS, G91.
- Excellon: METRIC/INCH, tools T<n>C<d>, coordinates with decimal point (KiCad "decimal format"), G90.
  Rejected: slots (G85, routing mode G00/M15), coordinates without a decimal point.
Gerber coordinates stay as they are (Y up); mirroring and shifting is done by cam/platine.py.
"""
import math
import re

from shapely import affinity
from shapely.geometry import LineString, MultiPolygon, Point, Polygon, box
from shapely.ops import polygonize, unary_union

BOGEN_SEHNE = 0.02            # mm: how far an arc may deviate from its chord chain
KREIS_SEG = 16                # quad_segs for circles (quarter circle); 0.02 mm deviation at Ø 2


class GerberFehler(ValueError):
    pass


# ------------------------------------------------------------------------------------------ Rechnen in Makros
_TOKEN = re.compile(r"\s*(\$\d+|\d*\.?\d+(?:[eE][-+]?\d+)?|[-+xX/()])")


def _rechne(ausdruck, var):
    """Gerber-Makro-Ausdruck: Zahlen, $n, + - x(X) /, Klammern, Vorzeichen."""
    t = _TOKEN.findall(ausdruck.replace(" ", ""))
    if "".join(t) != ausdruck.replace(" ", ""):
        raise GerberFehler("Makro-Ausdruck nicht lesbar: %s" % ausdruck)
    pos = [0]

    def sieh():
        return t[pos[0]] if pos[0] < len(t) else None

    def nimm():
        pos[0] += 1
        return t[pos[0] - 1]

    def faktor():
        s = sieh()
        if s in ("+", "-"):
            nimm()
            v = faktor()
            return -v if s == "-" else v
        if s == "(":
            nimm()
            v = summe()
            if nimm() != ")":
                raise GerberFehler("Klammer fehlt in %s" % ausdruck)
            return v
        s = nimm()
        if s is None:
            raise GerberFehler("Makro-Ausdruck endet zu früh: %s" % ausdruck)
        if s.startswith("$"):
            return float(var.get(int(s[1:]), 0.0))
        return float(s)

    def produkt():
        v = faktor()
        while sieh() in ("x", "X", "/"):
            op = nimm()
            w = faktor()
            v = v * w if op in ("x", "X") else v / w
        return v

    def summe():
        v = produkt()
        while sieh() in ("+", "-"):
            op = nimm()
            w = produkt()
            v = v + w if op == "+" else v - w
        return v
    v = summe()
    if pos[0] != len(t):
        raise GerberFehler("Makro-Ausdruck nicht lesbar: %s" % ausdruck)
    return v


def _dreh(g, grad):
    return affinity.rotate(g, grad, origin=(0, 0)) if abs(grad) > 1e-12 else g


def _makro_form(koerper, params):
    """%AM body (list of blocks) with parameters → shapely area around (0, 0)."""
    var = {i + 1: v for i, v in enumerate(params)}
    form = None
    for blk in koerper:
        blk = blk.strip()
        if not blk or blk.startswith("0"):
            continue
        m = re.match(r"^\$(\d+)=(.+)$", blk)
        if m:
            var[int(m.group(1))] = _rechne(m.group(2), var)
            continue
        teile = [x.strip() for x in blk.split(",")]
        code = int(teile[0])
        w = [_rechne(x, var) for x in teile[1:]]
        an = w[0] >= 0.5
        if code == 1:                                   # Kreis: an, Ø, x, y[, Drehung]
            g = Point(w[2], w[3]).buffer(w[1] / 2, quad_segs=KREIS_SEG)
            g = _dreh(g, w[4] if len(w) > 4 else 0.0)
        elif code in (2, 20):                           # Linie: an, Breite, x1, y1, x2, y2, Drehung
            b, (x1, y1, x2, y2) = w[1], w[2:6]
            L = math.hypot(x2 - x1, y2 - y1)
            if L < 1e-12:
                continue
            nx_, ny_ = -(y2 - y1) / L * b / 2, (x2 - x1) / L * b / 2          # eckige Enden (Gerber-Norm)
            g = Polygon([(x1 + nx_, y1 + ny_), (x2 + nx_, y2 + ny_), (x2 - nx_, y2 - ny_), (x1 - nx_, y1 - ny_)])
            g = _dreh(g, w[6] if len(w) > 6 else 0.0)
        elif code == 21:                                # Rectangle around the center: on, W, H, x, y, rotation
            g = box(w[3] - w[1] / 2, w[4] - w[2] / 2, w[3] + w[1] / 2, w[4] + w[2] / 2)
            g = _dreh(g, w[5] if len(w) > 5 else 0.0)
        elif code == 22:                                # alt: Rechteck ab unten links
            g = box(w[3], w[4], w[3] + w[1], w[4] + w[2])
            g = _dreh(g, w[5] if len(w) > 5 else 0.0)
        elif code == 4:                                 # Umriss: an, n, x0, y0, … xn, yn, Drehung
            n = int(round(w[1]))
            pts = [(w[2 + 2 * k], w[3 + 2 * k]) for k in range(n + 1)]
            g = Polygon(pts).buffer(0)
            g = _dreh(g, w[4 + 2 * n] if len(w) > 4 + 2 * n else 0.0)
        elif code == 5:                                 # Vieleck: an, n, x, y, Ø, Drehung
            n = int(round(w[1]))
            r = w[4] / 2
            pts = [(w[2] + r * math.cos(2 * math.pi * k / n), w[3] + r * math.sin(2 * math.pi * k / n)) for k in range(n)]
            g = _dreh(Polygon(pts), w[5] if len(w) > 5 else 0.0)
        elif code == 7:                                 # Thermal: x, y, outer, inner, gap, rotation (always "on")
            an = True
            x, y, da, di, sp = w[0], w[1], w[2], w[3], w[4]
            ring = Point(x, y).buffer(da / 2, quad_segs=KREIS_SEG).difference(Point(x, y).buffer(di / 2, quad_segs=KREIS_SEG))
            kreuz = unary_union([box(x - da, y - sp / 2, x + da, y + sp / 2), box(x - sp / 2, y - da, x + sp / 2, y + da)])
            g = _dreh(ring.difference(kreuz), w[5] if len(w) > 5 else 0.0)
        else:
            raise GerberFehler("Makro-Primitiv %d kann vibemill nicht" % code)
        if form is None:
            form = g if an else Polygon()
        else:
            form = form.union(g) if an else form.difference(g)
    return form if form is not None else Polygon()


def _blende_form(typ, params, makros):
    """Blende (%AD) → (Form um 0/0, Ø falls Kreis sonst None)."""
    loch = None
    if typ == "C":
        d = params[0]
        g = Point(0, 0).buffer(d / 2, quad_segs=KREIS_SEG) if d > 0 else Polygon()
        loch = params[1] if len(params) > 1 else None
        rund = d
    elif typ == "R":
        g = box(-params[0] / 2, -params[1] / 2, params[0] / 2, params[1] / 2)
        loch = params[2] if len(params) > 2 else None
        rund = None
    elif typ == "O":
        bx, by = params[0], params[1]
        r = min(bx, by) / 2
        if bx >= by:
            g = LineString([(-bx / 2 + r, 0), (bx / 2 - r, 0)]).buffer(r, quad_segs=KREIS_SEG)
        else:
            g = LineString([(0, -by / 2 + r), (0, by / 2 - r)]).buffer(r, quad_segs=KREIS_SEG)
        loch = params[2] if len(params) > 2 else None
        rund = None
    elif typ == "P":
        d, n = params[0], int(round(params[1]))
        rot = params[2] if len(params) > 2 else 0.0
        g = Polygon([(d / 2 * math.cos(2 * math.pi * k / n + math.radians(rot)),
                      d / 2 * math.sin(2 * math.pi * k / n + math.radians(rot))) for k in range(n)])
        loch = params[3] if len(params) > 3 else None
        rund = None
    elif typ in makros:
        g, rund = _makro_form(makros[typ], params), None
    else:
        raise GerberFehler("Blende %s ist nicht definiert" % typ)
    if loch:
        g = g.difference(Point(0, 0).buffer(loch / 2, quad_segs=KREIS_SEG))
    return g, rund


def _bogen(p0, p1, mitte, uzs):
    """Points on the arc p0 → p1 around mitte (uzs: clockwise), excluding p0, including p1."""
    r = math.hypot(p0[0] - mitte[0], p0[1] - mitte[1])
    a0 = math.atan2(p0[1] - mitte[1], p0[0] - mitte[0])
    a1 = math.atan2(p1[1] - mitte[1], p1[0] - mitte[0])
    if uzs:
        while a1 >= a0 - 1e-12:
            a1 -= 2 * math.pi
    else:
        while a1 <= a0 + 1e-12:
            a1 += 2 * math.pi
    if r < 1e-9:
        return [p1]
    schritt = 2 * math.acos(max(-1.0, 1 - BOGEN_SEHNE / r)) if r > BOGEN_SEHNE else math.pi / 2
    n = max(2, int(math.ceil(abs(a1 - a0) / max(schritt, 1e-3))))
    pts = [(mitte[0] + r * math.cos(a0 + (a1 - a0) * k / n), mitte[1] + r * math.sin(a0 + (a1 - a0) * k / n))
           for k in range(1, n)]
    return pts + [p1]


def _bloecke(text):
    """Gerber-Text → Liste ("ext", [Befehle]) bzw. ("wort", Befehl)."""
    out, i, n = [], 0, len(text)
    while i < n:
        c = text[i]
        if c in " \r\n\t":
            i += 1
            continue
        if c == "%":
            j = text.find("%", i + 1)
            if j < 0:
                raise GerberFehler("% ohne Ende")
            roh = re.sub(r"[\r\n]", "", text[i + 1:j])
            out.append(("ext", [x for x in roh.split("*") if x != ""]))
            i = j + 1
            continue
        j = text.find("*", i)
        if j < 0:
            break
        out.append(("wort", re.sub(r"\s", "", text[i:j])))
        i = j + 1
    return out


def lesen(text):
    """Gerber text → dict: flaeche (shapely, copper or exposed), leiterbahnen (number of strokes with AperFunction
    Conductor outside of areas), striche [(LineString, width)] (center lines, e.g. outline), einheit_mm."""
    fs = None
    skala = 1.0
    makros, blenden, funktion_von = {}, {}, {}
    akt_attr = {}
    blende = None
    modus = 1                  # 1 linear, 2 im Uhrzeigersinn, 3 gegen
    vierteln = False           # G74
    region = False
    kontur, konturen = [], []
    polar = "D"
    stuecke = []               # [(polarity, [shapes])]
    striche = []
    leiterbahnen = 0
    x = y = 0.0
    letzte_d = None

    def zahl(s, achse):
        if s is None:
            return None
        if "." in s:
            return float(s) * skala
        if fs is None:
            raise GerberFehler("Koordinate vor %FS")
        ganz, nach, weglassen = fs
        neg = s.startswith("-")
        s2 = s.lstrip("+-")
        if weglassen == "T":
            s2 = s2.ljust(ganz + nach, "0")
        v = int(s2) / 10 ** nach
        return (-v if neg else v) * skala

    def hinzu(g):
        if g.is_empty:
            return
        if not stuecke or stuecke[-1][0] != polar:
            stuecke.append((polar, []))
        stuecke[-1][1].append(g)

    def konturen_schliessen():
        if len(kontur) >= 3:
            konturen.append(list(kontur))

    for art, b in _bloecke(text):
        if art == "ext":
            for cmd in b if not b or not b[0].startswith("AM") else [b[0]]:
                if cmd.startswith("FS"):
                    m = re.match(r"^FS([LTD]?)([AI])X(\d)(\d)Y(\d)(\d)$", cmd)
                    if not m or m.group(2) == "I":
                        raise GerberFehler("Format %s kann vibemill nicht (nur absolute Koordinaten)" % cmd)
                    fs = (int(m.group(3)), int(m.group(4)), "T" if m.group(1) == "T" else "L")
                elif cmd.startswith("MO"):
                    skala = 25.4 if cmd[2:4] == "IN" else 1.0
                elif cmd.startswith("AM"):
                    makros[cmd[2:]] = b[1:]
                elif cmd.startswith("AD"):
                    m = re.match(r"^ADD(\d+)([A-Za-z_.$][^,]*)(?:,(.*))?$", cmd)
                    if not m:
                        raise GerberFehler("Blende nicht lesbar: %s" % cmd)
                    typ = m.group(2)
                    params = [float(v) for v in (m.group(3).split("X") if m.group(3) else [])]
                    if typ in ("C", "R", "O"):
                        params = [v * skala for v in params]
                    elif typ == "P":                                      # Ø, Ecken, Drehung, Loch
                        params = [v * skala if k in (0, 3) else v for k, v in enumerate(params)]
                    elif skala != 1.0:
                        raise GerberFehler("Makro-Blenden in Zoll kann vibemill nicht – bitte in mm exportieren")
                    blenden[int(m.group(1))] = _blende_form(typ, params, makros)
                    funktion_von[int(m.group(1))] = akt_attr.get("AperFunction", "")
                elif cmd.startswith("TA"):
                    teile = cmd[2:].split(",")
                    akt_attr[teile[0].lstrip(".")] = teile[1] if len(teile) > 1 else ""
                elif cmd.startswith("TD"):
                    name = cmd[2:].lstrip(".")
                    if name:
                        akt_attr.pop(name, None)
                    else:
                        akt_attr.clear()
                elif cmd.startswith("LP"):
                    polar = cmd[2]
                elif cmd.startswith("SR"):
                    if re.match(r"^SR(X1Y1I0(\.0*)?J0(\.0*)?)?$", cmd) is None:
                        raise GerberFehler("Step & Repeat (%SR) kann vibemill nicht")
                elif cmd.startswith("IP"):
                    if "NEG" in cmd:
                        raise GerberFehler("Negativbild (%IPNEG) kann vibemill nicht")
                elif cmd[:2] in ("LM", "LR", "LS"):
                    if cmd not in ("LMN", "LR0", "LR0.0", "LS1", "LS1.0"):
                        raise GerberFehler("%s (Blenden spiegeln/drehen/skalieren) kann vibemill nicht" % cmd)
                # TF, TO, IN, LN, OF/SF (alt, Standard) u. a.: nichts zu tun
            continue
        w = b
        if not w or w.startswith("G04") or w.startswith("G4 "):
            continue
        if w in ("M02", "M00", "M2", "M0"):
            break
        rest = w
        while True:
            m = re.match(r"^G0?(\d+)", rest)
            if not m:
                break
            g = int(m.group(1))
            rest = rest[m.end():]
            if g in (1, 2, 3):
                modus = g
            elif g == 36:
                region, kontur, konturen = True, [], []
            elif g == 37:
                konturen_schliessen()
                kontur = []
                for k in konturen:
                    hinzu(Polygon(k).buffer(0))
                region, konturen = False, []
            elif g == 74:
                vierteln = True
            elif g == 75:
                vierteln = False
            elif g in (70, 71):
                skala = 25.4 if g == 70 else 1.0
            elif g in (90, 54, 55):
                pass
            elif g == 91:
                raise GerberFehler("Relative Koordinaten (G91) kann vibemill nicht")
            elif g == 4:
                rest = ""
            else:
                raise GerberFehler("G%02d kann vibemill nicht" % g)
        if not rest:
            continue
        m = re.match(r"^D(\d+)$", rest)
        if m and int(m.group(1)) >= 10:
            blende = int(m.group(1))
            if blende not in blenden:
                raise GerberFehler("Blende D%d ist nicht definiert" % blende)
            continue
        m = re.match(r"^(?:X([-+]?[\d.]+))?(?:Y([-+]?[\d.]+))?(?:I([-+]?[\d.]+))?(?:J([-+]?[\d.]+))?(?:D0?([123]))?$", rest)
        if not m:
            raise GerberFehler("Gerber-Befehl nicht lesbar: %s" % w)
        nx_ = zahl(m.group(1), "X")
        ny_ = zahl(m.group(2), "Y")
        i_ = zahl(m.group(3), "I") or 0.0
        j_ = zahl(m.group(4), "J") or 0.0
        d = int(m.group(5)) if m.group(5) else letzte_d
        if d is None:
            raise GerberFehler("Koordinate ohne D-Befehl: %s" % w)
        letzte_d = d
        x1 = x if nx_ is None else nx_
        y1 = y if ny_ is None else ny_
        if d == 2:
            if region:
                konturen_schliessen()
                kontur = [(x1, y1)]
            x, y = x1, y1
            continue
        if d == 3:
            if region:
                raise GerberFehler("Blitz (D03) in einer Fläche")
            if blende is None:
                raise GerberFehler("Blitz ohne Blende")
            hinzu(affinity.translate(blenden[blende][0], x1, y1))
            x, y = x1, y1
            continue
        # D01: line or arc
        if modus == 1:
            pts = [(x1, y1)]
        else:
            if vierteln:
                kand = [(x + sx * abs(i_), y + sy * abs(j_)) for sx in (1, -1) for sy in (1, -1)]
                mitte = min(kand, key=lambda c: abs(math.hypot(x - c[0], y - c[1]) - math.hypot(x1 - c[0], y1 - c[1])))
            else:
                mitte = (x + i_, y + j_)
            if abs(x1 - x) < 1e-9 and abs(y1 - y) < 1e-9 and not vierteln:
                r = math.hypot(x - mitte[0], y - mitte[1])          # voller Kreis (G75)
                a0 = math.atan2(y - mitte[1], x - mitte[0])
                n = max(8, int(2 * math.pi * r / 0.1))
                s = -1 if modus == 2 else 1
                pts = [(mitte[0] + r * math.cos(a0 + s * 2 * math.pi * k / n),
                        mitte[1] + r * math.sin(a0 + s * 2 * math.pi * k / n)) for k in range(1, n + 1)]
            else:
                pts = _bogen((x, y), (x1, y1), mitte, modus == 2)
        if region:
            if not kontur:
                kontur = [(x, y)]
            kontur += pts
        else:
            if blende is None:
                raise GerberFehler("Strich ohne Blende")
            form, rund = blenden[blende]
            linie = LineString([(x, y)] + pts) if len(pts) >= 1 and (pts[-1] != (x, y) or len(pts) > 1) else None
            if rund is not None:
                g = linie.buffer(rund / 2, quad_segs=KREIS_SEG) if linie is not None and linie.length > 1e-9 else \
                    Point(x, y).buffer(rund / 2, quad_segs=KREIS_SEG)
            else:                                   # rectangular aperture: hull per segment
                kette = [(x, y)] + pts
                g = unary_union([unary_union([affinity.translate(form, a[0], a[1]), affinity.translate(form, b2[0], b2[1])])
                                 .convex_hull for a, b2 in zip(kette, kette[1:])])
            hinzu(g)
            if linie is not None:
                striche.append((linie, rund if rund is not None else 0.0))
            if funktion_von.get(blende, "").startswith("Conductor"):
                leiterbahnen += 1
        x, y = x1, y1
    if region:
        raise GerberFehler("Fläche (G36) ohne G37")
    flaeche = Polygon()
    for pol, formen in stuecke:
        u = unary_union(formen)
        flaeche = flaeche.union(u) if pol == "D" else flaeche.difference(u)
    return {"flaeche": flaeche, "striche": striche, "leiterbahnen": leiterbahnen}


def umriss(text):
    """Edge_Cuts Gerber → board area (polygon, center lines of the outline; inner lines = cutouts)."""
    g = lesen(text)
    linien = [ls for ls, _ in g["striche"]]
    if not linien:
        raise GerberFehler("Im Umriss stehen keine Linien")
    flaechen = list(polygonize(unary_union(linien)))
    if not flaechen:
        raise GerberFehler("Der Umriss ist nicht geschlossen (Linien enden offen)")
    flaechen.sort(key=lambda p: -p.area)
    aussen = flaechen[0]
    innen = [p for p in flaechen[1:] if aussen.contains(p.representative_point())]
    platte = Polygon(aussen.exterior.coords)
    # nested: every area lying inside an odd number of other areas is a cutout
    loecher = []
    for p in innen:
        tiefe = sum(1 for q in flaechen if q is not p and q.area > p.area and q.contains(p.representative_point()))
        if tiefe % 2 == 1:
            loecher.append(p)
    if loecher:
        platte = platte.difference(unary_union(loecher))
    if isinstance(platte, MultiPolygon):
        raise GerberFehler("Der Umriss ergibt mehrere getrennte Platinen – bitte eine Platine je Paket")
    return platte


# ------------------------------------------------------------------------------------------ Excellon
def bohrungen(text):
    """Excellon → [(x, y, d)] in mm (Gerber-Koordinaten von KiCad)."""
    skala = 1.0
    werkzeuge = {}
    t = None
    kopf = False
    out = []
    for roh in text.splitlines():
        z = roh.strip()
        if not z or z.startswith(";"):
            continue
        if z == "M48":
            kopf = True
            continue
        if z.startswith(("METRIC", "M71")):
            skala = 1.0
            continue
        if z.startswith(("INCH", "M72")):
            skala = 25.4
            continue
        if z in ("%", "M95"):
            kopf = False
            continue
        m = re.match(r"^T(\d+)(?:[FS][\d.]+)*C([\d.]+)", z)
        if m:
            werkzeuge[int(m.group(1))] = float(m.group(2)) * skala
            continue
        if kopf:
            continue                       # FMAT, Kommentare u. a.
        if z == "M30":
            break
        if z in ("G90", "G05", "M00") or z.startswith(("FMAT", "M47", "G93X0")):
            continue
        if z == "G91":
            raise GerberFehler("Bohrdatei mit relativen Koordinaten (G91) kann vibemill nicht")
        if z.startswith(("G85",)) or "G85" in z:
            raise GerberFehler("Langlöcher (G85) kann vibemill noch nicht – nur runde Bohrungen")
        if z.startswith(("G00", "G01", "M15", "M16", "M17")):
            raise GerberFehler("Fräsbahnen in der Bohrdatei (Langlöcher) kann vibemill noch nicht")
        m = re.match(r"^T(\d+)$", z)
        if m:
            t = int(m.group(1))
            if t != 0 and t not in werkzeuge:
                raise GerberFehler("Bohrer T%d ist im Kopf nicht definiert" % t)
            continue
        m = re.match(r"^(?:X([-+]?[\d.]+))?(?:Y([-+]?[\d.]+))?$", z)
        if m and (m.group(1) or m.group(2)):
            for s in (m.group(1), m.group(2)):
                if s is not None and "." not in s:
                    raise GerberFehler("Bohrdatei ohne Dezimalpunkt: in KiCad mit Format „Dezimal“ exportieren")
            if t is None or t == 0:
                raise GerberFehler("Bohrung ohne Bohrer: %s" % z)
            x_ = float(m.group(1)) * skala if m.group(1) else out[-1][0]
            y_ = float(m.group(2)) * skala if m.group(2) else out[-1][1]
            out.append((x_, y_, werkzeuge[t]))
            continue
        raise GerberFehler("Zeile der Bohrdatei nicht lesbar: %s" % z)
    return out

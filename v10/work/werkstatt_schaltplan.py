"""vibeFab: the schematic of a board, to read on a phone. Kelvin draws it as lines, but a whole A4 sheet with its frame leaves only a few millimeters drawn: tiny marks on an empty page. Here the sheet is taken apart into what belongs together (a part with its wires and labels), and the page lays these pieces out one after the other, large enough to read.

  plan(pid, brett)     {'inseln': [[x, y, w, h, svg], ...]} in mm, the svg made anew here out of numbers and escaped text only: the file comes from the box where foreign code runs
  wert(ref, text)      a part's value as one says it: R2 '10' -> '10 Ω', '4k7' -> '4,7 kΩ', C1 '100n' -> '100 nF', '470uF 16V' -> '470 µF 16V'"""
import html
import math
import os
import re
import shutil
import threading
import xml.etree.ElementTree as ET

import werkstatt_kelvin as K
import werkstatt_worte as WORTE

NEBEN = 2.3          # (mm) what is not further apart than this belongs together
RAND = 1.2
# KiCad's colours, as what they mean: the page has its own, light and dark
FARBE = {'#840000': 'k', '#A90000': 'n', '#006464': 't', '#0F0F0F': 'l', '#000000': 'l', '#725600': 'l', '#009600': 'w', '#000084': 'x'}
UNSICHTBAR = re.compile(r':PWR_FLAG$|^Mechanical:|:MountingHole', re.I)          # (marks for the program's own check, and holes: nothing of the circuit)
_merk, _lock = {}, threading.Lock()


# ---------------------------------------------------------------- values
_OHM = re.compile(r'^(\d*[.,]?\d+)\s*(?:(m|k|K|M|G)?\s*(?:[rR](?!\w)|[oO]hms?|Ω|Ω)?|([kKMRr])(\d+))(?=\s|/|$)(.*)$', re.S)
_FARAD = re.compile(r'^(\d*[.,]?\d+)\s*(?:([pnuµμm])\s*[fFhH]?|([pnuµμm])(\d+)[fFhH]?)(?=\s|/|$)(.*)$', re.S)


def wert(ref, text):
    t, art = str(text or '').strip(), re.sub(r'\d.*$', '', str(ref or '')).upper()
    if art in ('R', 'RV', 'RN'):
        m = _OHM.match(t)
        if m:
            zahl, vor = (m[1] + (',' + m[4] if m[4] else ''), m[3]) if m[3] else (m[1], m[2])
            vor = {'K': 'k', 'R': '', 'r': ''}.get(vor or '', vor or '')
            return '%s %sΩ%s' % (_zahl(zahl), vor, m[5])
    if art in ('C', 'L'):
        m = _FARAD.match(t)
        if m:
            zahl, vor = (m[1] + ',' + m[4], m[3]) if m[3] else (m[1], m[2])
            return '%s %s%s%s' % (_zahl(zahl), {'u': 'µ', 'μ': 'µ'}.get(vor, vor), 'F' if art == 'C' else 'H', m[5])
    return WORTE.umlaute(t)


def _zahl(z):
    z = z.replace('.', ',')
    return '0' + z if z.startswith(',') else z


# ---------------------------------------------------------------- the file before it is drawn
def _kinder(text):
    """(from, to) of every expression directly inside the outermost one"""
    tiefe = start = 0
    for m in re.finditer(r'"(?:[^"\\]|\\.)*"|[()]', text):
        if m[0] == '(':
            tiefe += 1
            if tiefe == 2:
                start = m.start()
        elif m[0] == ')':
            if tiefe == 2:
                yield start, m.end()
            tiefe -= 1


def bereinigt(text):
    """the schematic without what is no part of the circuit, and with its values as one says them"""
    aus, bis = [], 0
    for a, b in _kinder(text):
        s = text[a:b]
        lib, ref = re.search(r'\(lib_id\s+"([^"]*)"', s) if re.match(r'\(symbol\s', s) else None, re.search(r'\(property\s+"Reference"\s+"([^"]*)"', s)
        if not lib:
            continue
        if UNSICHTBAR.search(lib[1]):
            s = ''
        elif ref:
            s = re.sub(r'(\(property\s+"Value"\s+")((?:[^"\\]|\\.)*)(")', lambda m: m[1] + wert(ref[1], m[2]) + m[3], s, count=1)
        aus += [text[bis:a], s]
        bis = b
    return ''.join(aus) + text[bis:]


# ---------------------------------------------------------------- what is drawn, piece by piece
def _stil(s):
    return dict(x.split(':', 1) for x in re.sub(r'\s+', '', s or '').split(';') if ':' in x)


def _weg(d):
    """a path's points and the path again, out of nothing but its numbers. KiCad draws with M, L, A and Z"""
    aus, punkte, hier = [], [], (0.0, 0.0)
    for b, z in re.findall(r'([MLAZ])([^MLAZ]*)', d or ''):
        n = [float(x) for x in re.findall(r'-?\d+(?:\.\d+)?', z)]
        if b == 'Z':
            aus.append('Z')
        elif b == 'A':
            for i in range(0, len(n) - 6, 7):
                r, gross, um, ziel = n[i], int(bool(n[i + 3])), int(bool(n[i + 4])), (n[i + 5], n[i + 6])
                punkte += _bogen(hier, ziel, r, gross, um) + [ziel]
                aus.append('A%s %s 0 %d %d %s %s' % (_n(r), _n(r), gross, um, _n(ziel[0]), _n(ziel[1])))
                hier = ziel
        else:
            for i in range(0, len(n) - 1, 2):
                hier = (n[i], n[i + 1])
                punkte.append(hier)
                aus.append('%s%s %s' % (b if not i else 'L', _n(hier[0]), _n(hier[1])))
    return punkte, ''.join(aus)


def _bogen(a, b, r, gross, um):
    """some points on an arc of an SVG path, for its extent"""
    dx, dy = b[0] - a[0], b[1] - a[1]
    s = math.hypot(dx, dy)
    if not s or r < s / 2:
        return []
    h = math.sqrt(max(0.0, r * r - s * s / 4)) * (1 if gross == um else -1)
    cx, cy = (a[0] + b[0]) / 2 + h * dy / s, (a[1] + b[1]) / 2 - h * dx / s
    w0 = math.atan2(a[1] - cy, a[0] - cx)
    w = (math.atan2(b[1] - cy, b[0] - cx) - w0) % (2 * math.pi)
    w = w if um else w - 2 * math.pi
    return [(cx + r * math.cos(w0 + w * i / 8), cy + r * math.sin(w0 + w * i / 8)) for i in range(1, 8)]


_n = lambda x: ('%.2f' % x).rstrip('0').rstrip('.')


def _formen(svg):
    """[(box, order, class, thickness, what)] of everything one can see: 0 light ground, 1 lines, 2 full shapes, 3 words"""
    if len(svg) > 12 << 20 or '<!ENTITY' in svg:
        raise ValueError('Der Schaltplan ist zu groß.')
    aus, wurzel = [], ET.fromstring(re.sub(r'<!DOCTYPE.*?>', '', svg, flags=re.S))

    def leg(stil, punkte, weg):
        f, s = stil.get('fill', 'none'), stil.get('stroke', 'none')
        if not punkte:
            return
        x, y = [p[0] for p in punkte], [p[1] for p in punkte]
        box = [min(x), min(y), max(x), max(y)]
        if f == '#FFFFC2':
            aus.append((box, 0, 'f', '', weg))
        elif f != 'none':
            aus.append((box, 2, FARBE.get(f.upper(), 'k'), '', weg))
        if s != 'none':
            aus.append((box, 1, FARBE.get(s.upper(), 'k'), _n(float(re.sub(r'[^\d.]', '', stil.get('stroke-width', '')) or .15)), weg))

    def geh(n, stil, dreh):
        for k in n:
            t = str(k.tag).rsplit('}', 1)[-1]
            hier = dict(stil, **_stil(k.get('style'))) if k.get('style') else stil
            if t == 'g' and k.get('class') != 'stroked-text':          # (its letters as single strokes: the word itself stands beside it)
                m = re.match(r'rotate\((-?[\d.]+)[ ,]+(-?[\d.]+)[ ,]+(-?[\d.]+)\)', k.get('transform') or '')
                geh(k, hier, tuple(float(x) for x in m.groups()) if m else dreh)
            elif t == 'path':
                leg(hier, *_weg(k.get('d')))
            elif t == 'rect':
                x, y, w, h = (float(k.get(q) or 0) for q in ('x', 'y', 'width', 'height'))
                leg(hier, [(x, y), (x + w, y + h)], 'M%s %sH%sV%sH%sZ' % tuple(_n(q) for q in (x, y, x + w, y + h, x)))
            elif t == 'circle':
                x, y, r = (float(k.get(q) or 0) for q in ('cx', 'cy', 'r'))
                leg(hier, [(x - r, y - r), (x + r, y + r)], 'M%s %sa%s %s 0 1 0 %s 0a%s %s 0 1 0 %s 0Z' % tuple(_n(q) for q in (x - r, y, r, r, 2 * r, r, r, -2 * r)))
            elif t == 'text' and (k.text or '').strip():
                wort(k, FARBE.get(hier.get('stroke', '').upper(), 'k'), dreh)

    def wort(k, c, dreh):
        x, y, g = float(k.get('x') or 0), float(k.get('y') or 0), min(4.0, float(k.get('font-size') or 1.7))
        lang, wo = float(k.get('textLength') or 0), k.get('text-anchor') or 'start'
        x0 = x - lang * {'middle': .5, 'end': 1}.get(wo, 0)
        ecken = [(x0, y - .75 * g), (x0 + lang, y - .75 * g), (x0 + lang, y + .15 * g), (x0, y + .15 * g)]
        um = ''
        if dreh:
            a, cx, cy = math.radians(dreh[0]), dreh[1], dreh[2]
            ecken = [(cx + (p - cx) * math.cos(a) - (q - cy) * math.sin(a), cy + (p - cx) * math.sin(a) + (q - cy) * math.cos(a)) for p, q in ecken]
            um = ' transform="rotate(%s %s %s)"' % tuple(_n(q) for q in dreh)
        text = re.sub(r'~\{([^}]*)\}', r'\1', k.text.strip())
        aus.append(([min(p[0] for p in ecken), min(p[1] for p in ecken), max(p[0] for p in ecken), max(p[1] for p in ecken)], 3, c, '',
                    '<text class="%s" x="%s" y="%s" font-size="%s" text-anchor="%s"%s>%s</text>' % (c, _n(x), _n(y), _n(g), wo if wo in ('middle', 'end') else 'start', um, html.escape(text))))
    geh(wurzel, {}, None)
    return aus


def inseln(svg):
    """what stands together, in the order one reads: [[x, y, w, h, svg], ...]"""
    formen = _formen(svg)
    eltern = list(range(len(formen)))

    def chef(i):
        while eltern[i] != i:
            eltern[i] = eltern[eltern[i]]
            i = eltern[i]
        return i
    reihe = sorted(range(len(formen)), key=lambda i: formen[i][0][0])
    for n, i in enumerate(reihe):
        a = formen[i][0]
        for j in reihe[n + 1:]:
            b = formen[j][0]
            if b[0] > a[2] + NEBEN:
                break
            if b[1] <= a[3] + NEBEN and b[3] >= a[1] - NEBEN:
                eltern[chef(i)] = chef(j)
    je = {}
    for i, f in enumerate(formen):
        je.setdefault(chef(i), []).append(f)
    aus = []
    for l in je.values():
        x, y, X, Y = (g(f[0][k] for f in l) for g, k in ((min, 0), (min, 1), (max, 2), (max, 3)))
        strich, worte = {}, []
        for _, art, c, dick, was in sorted(l, key=lambda f: f[1]):
            if art == 3:
                worte.append(was)
            else:
                strich.setdefault((art, c, dick), []).append(was)
        bild = ''.join('<path class="%s"%s d="%s"/>' % (c + ('' if art == 1 else ' voll'), ' stroke-width="%s"' % dick if dick else '', ''.join(w)) for (art, c, dick), w in strich.items()) + ''.join(worte)
        aus.append([round(x - RAND, 2), round(y - RAND, 2), round(X - x + 2 * RAND, 2), round(Y - y + 2 * RAND, 2), bild])
    return sorted(aus, key=lambda q: (q[1] // 30, q[0]))


# ---------------------------------------------------------------- drawn by Kelvin, in its box
def plan(pid, name):
    d = K.PCB / pid / name
    f = d / (name + '.kicad_sch')
    if not f.is_file():
        raise ValueError('Zu dieser Platine gibt es keinen Schaltplan.')
    stand = f.stat().st_mtime_ns
    with _lock:
        alt = _merk.get((pid, name))
        if alt and alt[0] == stand:
            return alt[1]
        probe, aus = d / '_plan.kicad_sch', d / '_plan'

        def weg():          # (never through a link: the box may write in this folder)
            for p in (probe, d / '_plan.kicad_prl', d / '_plan.kicad_pro'):
                p.unlink(missing_ok=True)
            if aus.is_symlink():
                aus.unlink()
            shutil.rmtree(aus, ignore_errors=True)
        weg()
        try:
            with os.fdopen(os.open(probe, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o660), 'w', encoding='utf-8') as h:
                h.write(bereinigt(f.read_text(encoding='utf-8')))
            r = K.cli(pid, ['sch', 'export', 'svg', '%s/_plan.kicad_sch' % name, '-o', '%s/_plan/' % name, '--exclude-drawing-sheet', '--no-background-color'], timeout=60)
            blaetter = [p.read_text(encoding='utf-8') for p in sorted(aus.glob('*.svg')) if not p.is_symlink()] if not r.get('code') else []
        finally:
            weg()
        if not blaetter:
            print('schaltplan %s %s: %s' % (pid, name, (r.get('err') or r.get('out') or '')[-300:]), flush=True)
            raise RuntimeError('Der Schaltplan ließ sich nicht zeichnen.')
        e = dict(inseln=[i for b in blaetter for i in inseln(b)])
        _merk[pid, name] = (stand, e)
        return e

"""a sliced plate (.gcode.3mf or .gcode) as a compact picture of its layers for the slicer page.

  python3 werkstatt_gcode.py <in.gcode.3mf> <out.bin.gz>

Standard library only, its own process (a big plate has millions of lines; the dashboard keeps answering). The output, gzipped:
  'VG1\\n' · uint32 length of the JSON · the JSON (padded with spaces to 4) · int16 x[n] · int16 y[n] · uint8 type[n] · uint8 width[n]
x and y in 1/100 mm, width in 1/100 mm; type 255 begins a new line (a move without filament), else its low four bits are the kind of line and
the high four the filament. The JSON names the types and gives each layer its z, height and first point. Arcs (G2/G3) become short lines."""
import gzip
import json
import math
import re
import struct
import sys
import zipfile
from array import array

TYPEN = ['Outer wall', 'Inner wall', 'Overhang wall', 'Sparse infill', 'Internal solid infill', 'Top surface', 'Bottom surface', 'Bridge',
         'Support', 'Support interface', 'Brim', 'Gap infill', 'Prime tower', 'Other']
ALIAS = {'Internal Bridge': 'Bridge', 'Support transition': 'Support interface', 'Skirt': 'Brim', 'Ironing': 'Top surface', 'Floating vertical shell': 'Inner wall'}


def zeilen(pfad):
    if zipfile.is_zipfile(pfad):
        z = zipfile.ZipFile(pfad)
        platten = sorted(n for n in z.namelist() if re.fullmatch(r'Metadata/plate_\d+\.gcode', n))
        if not platten:
            raise SystemExit('keine Platte')
        with z.open(platten[0]) as f:
            for zeile in f:
                yield zeile.decode('ascii', 'ignore')
    else:
        with open(pfad, encoding='ascii', errors='ignore') as f:
            yield from f


def lesen(pfad):
    xs, ys, ts, ws = array('h'), array('h'), array('B'), array('B')
    lagen = []          # [z, height, first point]
    x = y = z = 0.0
    typ, breite, hoehe = 255, 42, 0.2
    sitzt = False          # the last written point is where the head is
    relativ = True          # (M83: Bambu's own G-code; M82 is read too)
    e_alt = 0.0
    idx = {t: i for i, t in enumerate(TYPEN)}
    begonnen = False
    fil = 0          # the filament in the nozzle, in the high half of the type byte
    zahl = re.compile(r'([XYZEIJ])(-?\d*\.?\d+)')
    grenze = lambda v: -32000 if v < -320 else 32000 if v > 320 else int(round(v * 100))

    def punkt(px, py, t):
        xs.append(grenze(px))
        ys.append(grenze(py))
        ts.append(t)
        ws.append(breite)

    for zeile in zeilen(pfad):
        c = zeile[0] if zeile else ''
        if c == 'G':
            g = zeile[:3]
            if g not in ('G1 ', 'G0 ', 'G2 ', 'G3 '):
                if zeile.startswith('G92'):
                    m = re.search(r'E(-?[\d.]+)', zeile)
                    if m:
                        e_alt = float(m.group(1))
                continue
            w = dict(zahl.findall(zeile.split(';', 1)[0]))
            nx, ny = float(w['X']) if 'X' in w else x, float(w['Y']) if 'Y' in w else y
            if 'Z' in w:
                z = float(w['Z'])
            e = float(w['E']) if 'E' in w else 0.0
            if 'E' in w and not relativ:
                e, e_alt = e - e_alt, e
            if nx == x and ny == y and g not in ('G2 ', 'G3 '):
                continue
            if e > 0 and begonnen and typ != 255:
                if not sitzt:
                    punkt(x, y, 255)
                if g in ('G2 ', 'G3 ') and ('I' in w or 'J' in w):
                    cx, cy = x + float(w.get('I', 0)), y + float(w.get('J', 0))
                    r = math.hypot(x - cx, y - cy)
                    a0, a1 = math.atan2(y - cy, x - cx), math.atan2(ny - cy, nx - cx)
                    d = a1 - a0
                    if g == 'G2 ':
                        d = d - 2 * math.pi if d > -1e-9 else d
                    else:
                        d = d + 2 * math.pi if d < 1e-9 else d
                    n = max(1, min(180, int(abs(d) * max(r, .1) / max(.25, min(1.2, r * .18)))))
                    for i in range(1, n):
                        a = a0 + d * i / n
                        punkt(cx + r * math.cos(a), cy + r * math.sin(a), typ | fil)
                punkt(nx, ny, typ | fil)
                sitzt = True
            else:
                sitzt = False
            x, y = nx, ny
        elif c == ';':
            if zeile.startswith('; FEATURE:'):
                name = zeile[10:].strip()
                typ = 255 if name == 'Custom' else idx.get(ALIAS.get(name, name), len(TYPEN) - 1)
                sitzt = False
            elif zeile.startswith('; LINE_WIDTH:'):
                try:
                    breite = max(5, min(255, int(round(float(zeile[13:]) * 100))))
                except ValueError:
                    pass
            elif zeile.startswith('; LAYER_HEIGHT:'):
                try:
                    hoehe = float(zeile[15:])
                except ValueError:
                    pass
                if lagen:
                    lagen[-1][1] = hoehe
            elif zeile.startswith('; Z_HEIGHT:'):
                try:
                    lagen[-1][0] = float(zeile[11:])
                except (ValueError, IndexError):
                    pass
            elif zeile.startswith('; CHANGE_LAYER'):
                begonnen = True
                sitzt = False
                lagen.append([z, hoehe, len(xs)])
        elif c == 'T':
            m = re.match(r'T(\d+)', zeile)
            if m and int(m.group(1)) < 15:
                fil = int(m.group(1)) << 4
                sitzt = False
        elif c == 'M':
            if zeile.startswith('M83'):
                relativ = True
            elif zeile.startswith('M82'):
                relativ = False
    return lagen, xs, ys, ts, ws


def main(ein, aus):
    lagen, xs, ys, ts, ws = lesen(ein)
    alle = set(ts) - {255}
    benutzt = sorted({t & 15 for t in alle})
    kopf = json.dumps(dict(typen=TYPEN, benutzt=benutzt, filamente=sorted({t >> 4 for t in alle}), n=len(xs), z=[round(a[0], 3) for a in lagen], h=[round(a[1], 3) for a in lagen], i=[a[2] for a in lagen]),
                      separators=(',', ':')).encode()
    kopf += b' ' * (-len(kopf) % 4)
    if sys.byteorder != 'little':
        xs.byteswap()
        ys.byteswap()
    with gzip.open(aus, 'wb', compresslevel=5) as f:
        f.write(b'VG1\n' + struct.pack('<I', len(kopf)) + kopf)
        for a in (xs, ys, ts, ws):
            f.write(a.tobytes())
    print(json.dumps(dict(lagen=len(lagen), punkte=len(xs))))


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])

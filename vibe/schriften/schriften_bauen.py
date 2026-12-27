"""vibeFab: makes v10/page/vibe-schriften.json, the letters the milling planner writes with: the page draws them while the user types, the runner on the compute server mills or burns them, both from this one
file. Run once, with fontTools (the CAD environment of the container has it); a new font is a line in FONTS and one more run.

  python schriften_bauen.py <folder with Pacifico-Regular.ttf> vibe-schriften.json

  schlicht        Liberation Sans 1.07.4       (Debian fonts-liberation, GPL v2 with the font exception; lies in the container)
  klassisch       Liberation Serif Bold 1.07.4 (the same)
  schreibschrift  Pacifico                     (SIL Open Font License 1.1, The Pacifico Project Authors)
  linie           Hershey Simplex              (A. V. Hershey, U.S. National Bureau of Standards, 1967, free for any use): one stroke per line, as an engraving bit runs. Its corners are kept,
                  its bends rounded; umlauts and accents are put together here
A letter is [advance, path]: M, L, Q (one control point), Z; y up, whole font units. cap: height of a capital, zeile: from line to line as a multiple of it, kern: pairs that move together"""
import json
import math
import sys
import unicodedata

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

L = '/usr/share/fonts/truetype/liberation/'
FONTS = dict(schlicht=('Schlicht', L + 'LiberationSans-Regular.ttf', 1.6, 'Liberation Sans 1.07.4, Red Hat, GPL v2 mit Schrift-Ausnahme'),
             klassisch=('Klassisch', L + 'LiberationSerif-Bold.ttf', 1.6, 'Liberation Serif Bold 1.07.4, Red Hat, GPL v2 mit Schrift-Ausnahme'),
             schreibschrift=('Schreibschrift', sys.argv[1] + '/Pacifico-Regular.ttf', 2.0, 'Pacifico, The Pacifico Project Authors, SIL Open Font License 1.1'))
ZEICHEN = ''.join(chr(c) for c in range(33, 127)) + 'ÄÖÜäöüßẞ' + ''.join(chr(c) for c in range(0xC0, 0x100) if chr(c) not in 'ÄÖÜäöüß×÷') + 'ŁłŃńŚśŹźŻżĄąĆćĘęČčĎďĚěŇňŘřŠšŤťŮůŽžĞğİıŞşŐőŰűŒœ' + '€§°·×÷–—‘’‚“”„…•½¼¾²³'
SCHMUCK = '♥★'          # (hearts and stars from DejaVu Sans, for every font)
DEJAVU = '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'


def pfad(f, name, m=None):
    gs = f.getGlyphSet()
    pen = SVGPathPen(gs, ntos=lambda v: str(int(round(v))))
    gs[name].draw(TransformPen(pen, m) if m else pen)
    return pen.getCommands()


def kerning(f, namen):
    """the pairs of the font's kern feature, for these glyphs -> {(left, right): units}. The old kern table where there is no other"""
    paar, da = {}, set(namen)
    if 'GPOS' in f:
        t = f['GPOS'].table
        nr = {i for r in t.FeatureList.FeatureRecord if r.FeatureTag == 'kern' for i in r.Feature.LookupListIndex}
        for i in sorted(nr):
            neu = {}
            for st in t.LookupList.Lookup[i].SubTable:
                st = getattr(st, 'ExtSubTable', st)
                if getattr(st, 'LookupType', 2) != 2 or not hasattr(st, 'Format'):
                    continue
                links = [g for g in st.Coverage.glyphs if g in da]
                if st.Format == 1:
                    ps = dict(zip(st.Coverage.glyphs, st.PairSet))
                    for g in links:
                        for r in ps[g].PairValueRecord:
                            if r.SecondGlyph in da and r.Value1 is not None:
                                neu.setdefault((g, r.SecondGlyph), getattr(r.Value1, 'XAdvance', 0) or 0)
                else:
                    k1, k2 = st.ClassDef1.classDefs, st.ClassDef2.classDefs
                    for g in links:
                        z = st.Class1Record[k1.get(g, 0)].Class2Record
                        for h in da:
                            v = z[k2.get(h, 0)].Value1
                            if v is not None and (g, h) not in neu:
                                neu[g, h] = getattr(v, 'XAdvance', 0) or 0
            for k, v in neu.items():
                paar[k] = paar.get(k, 0) + v
    elif 'kern' in f:
        for t in f['kern'].kernTables:
            paar.update({k: v for k, v in t.kernTable.items() if k[0] in da and k[1] in da})
    return {k: v for k, v in paar.items() if v}


def aus_datei(name, datei, zeile, quelle):
    f, d = TTFont(datei), TTFont(DEJAVU)
    cm, em = f.getBestCmap(), f['head'].unitsPerEm
    gs = f.getGlyphSet()
    from fontTools.pens.boundsPen import BoundsPen
    b = BoundsPen(gs)
    gs[cm[ord('H')]].draw(b)
    cap = b.bounds[3]
    z = {' ': [f['hmtx'][cm[32]][0], '']}
    for c in ZEICHEN:
        if ord(c) in cm:
            z[c] = [f['hmtx'][cm[ord(c)]][0], pfad(f, cm[ord(c)])]
    if 'ẞ' not in z:
        z['ẞ'] = z['ß']
    s = 1.05 * cap / 1493          # (DejaVu's capital is 1493 high)
    for c in SCHMUCK:
        g = d.getBestCmap()[ord(c)]
        z[c] = [round(d['hmtx'][g][0] * s), pfad(d, g, (s, 0, 0, s, 0, 0))]
    zu = {cm[ord(c)]: c for c in z if ord(c) in cm}
    ueblich = {cm[ord(c)] for c in ZEICHEN if ord(c) in cm and (c.isascii() or c in "ÄÖÜäöüß") and (c.isalnum() or c in ".,-!&")}          # (a brush script has thousands of pairs; these are the ones commonly written)
    k = {zu[a] + zu[b]: round(v) for (a, b), v in sorted(kerning(f, list(zu)).items()) if abs(v) >= .012 * em and a in ueblich and b in ueblich}
    return dict(name=name, quelle=quelle, em=em, cap=round(cap), zeile=zeile, zeichen=z, kern=k)


# ---------------------------------------------------------------- one line per stroke: Hershey's Simplex Roman, [advance, strokes]; 21 is a capital, 14 a small letter
H = {
    '!': (10, '5,21 5,7|o5,1'), '"': (16, '4,21 4,14|12,21 12,14'), '#': (21, '11,25 4,-7|17,25 10,-7|4,12 18,12|3,6 17,6'),
    '$': (20, '8,25 8,-4|12,25 12,-4|17,18 15,20 12,21 8,21 5,20 3,18 3,16 4,14 5,13 7,12 13,10 15,9 16,8 17,6 17,3 15,1 12,0 8,0 5,1 3,3'),
    '%': (24, '21,21 3,0|8,21 10,19 10,17 9,15 7,14 5,14 3,16 3,18 4,20 6,21 8,21|17,7 15,6 14,4 14,2 16,0 18,0 20,1 21,3 21,5 19,7 17,7'),
    '&': (26, '23,12 23,13 22,14 21,14 20,13 19,11 17,6 15,3 13,1 11,0 7,0 5,1 4,2 3,4 3,6 4,8 5,9 12,13 13,14 14,16 14,18 13,20 11,21 9,20 8,18 8,16 9,13 11,10 16,3 18,1 20,0 22,0 23,1 23,2'),
    "'": (10, '5,21 5,14'), '(': (14, '11,25 9,23 7,20 5,16 4,11 4,7 5,2 7,-2 9,-5 11,-7'), ')': (14, '3,25 5,23 7,20 9,16 10,11 10,7 9,2 7,-2 5,-5 3,-7'),
    '*': (16, '8,21 8,9|3,18 13,12|13,18 3,12'), '+': (22, '11,16 11,2|4,9 18,9'), ',': (10, '5,1 5,-1 3,-4'), '-': (16, '3,9 13,9'), '.': (10, 'o5,1'), '/': (20, '18,25 2,-7'),
    '0': (20, '9,21 6,20 4,17 3,12 3,9 4,4 6,1 9,0 11,0 14,1 16,4 17,9 17,12 16,17 14,20 11,21 9,21'), '1': (20, '6,17 8,18 11,21 11,0'),
    '2': (20, '4,16 4,17 5,19 6,20 8,21 12,21 14,20 15,19 16,17 16,15 15,13 13,10 3,0 17,0'), '3': (20, '5,21 16,21 10,13 13,13 15,12 16,11 17,8 17,6 16,3 14,1 11,0 8,0 5,1 4,2 3,4'),
    '4': (20, '13,0 13,21 3,7 18,7'), '5': (20, '15,21 5,21 4,12 5,13 8,14 11,14 14,13 16,11 17,8 17,6 16,3 14,1 11,0 8,0 5,1 4,2 3,4'),
    '6': (20, '16,18 15,20 12,21 10,21 7,20 5,17 4,12 4,7 5,3 7,1 10,0 11,0 14,1 16,3 17,6 17,7 16,10 14,12 11,13 10,13 7,12 5,10 4,7'), '7': (20, '3,21 17,21 7,0'),
    '8': (20, '8,21 5,20 4,18 4,16 5,14 7,13 11,12 14,11 16,9 17,7 17,4 16,2 15,1 12,0 8,0 5,1 4,2 3,4 3,7 4,9 6,11 9,12 13,13 15,14 16,16 16,18 15,20 12,21 8,21'),
    '9': (20, '16,14 15,11 13,9 10,8 9,8 6,9 4,11 3,14 3,15 4,18 6,20 9,21 10,21 13,20 15,18 16,14 16,9 15,4 13,1 10,0 8,0 5,1 4,3'),
    ':': (10, 'o5,12|o5,1'), ';': (10, 'o5,12|5,1 5,-1 3,-4'), '<': (22, '18,16 4,9 18,2'), '=': (22, '4,12 18,12|4,6 18,6'), '>': (22, '4,16 18,9 4,2'),
    '?': (18, '3,16 3,17 4,19 5,20 7,21 11,21 13,20 14,19 15,17 15,15 14,13 13,12 9,10 9,7|o9,1'),
    '@': (27, '18,13 17,15 15,16 12,16 10,15 9,14 8,11 8,8 9,6 11,5 14,5 16,6 17,8|18,16 17,8 17,6 19,5 21,5 23,7 24,10 24,12 23,15 22,17 20,19 18,20 15,21 12,21 9,20 7,19 5,17 4,15 3,12 3,9 4,6 5,4 7,2 9,1 12,0 15,0 18,1 20,2'),
    'A': (18, '1,0 9,21 17,0|4,7 14,7'), 'B': (21, '4,11 13,11 16,12 17,13 18,15 18,17 17,19 16,20 13,21 4,21 4,0 13,0 16,1 17,2 18,4 18,7 17,9 16,10 13,11'),
    'C': (21, '18,16 17,18 15,20 13,21 9,21 7,20 5,18 4,16 3,13 3,8 4,5 5,3 7,1 9,0 13,0 15,1 17,3 18,5'), 'D': (21, '4,21 11,21 14,20 16,18 17,16 18,13 18,8 17,5 16,3 14,1 11,0 4,0 4,21'),
    'E': (19, '17,21 4,21 4,0 17,0|4,11 12,11'), 'F': (18, '17,21 4,21 4,0|4,11 12,11'), 'G': (21, '18,16 17,18 15,20 13,21 9,21 7,20 5,18 4,16 3,13 3,8 4,5 5,3 7,1 9,0 13,0 15,1 17,3 18,5 18,8 13,8'),
    'H': (22, '4,21 4,0|18,21 18,0|4,11 18,11'), 'I': (8, '4,21 4,0'), 'J': (16, '12,21 12,5 11,2 10,1 8,0 6,0 4,1 3,2 2,5 2,7'), 'K': (21, '4,21 4,0|18,21 4,7|9,12 18,0'), 'L': (17, '4,21 4,0 16,0'),
    'M': (24, '4,0 4,21 12,0 20,21 20,0'), 'N': (22, '4,0 4,21 18,0 18,21'), 'O': (22, '9,21 7,20 5,18 4,16 3,13 3,8 4,5 5,3 7,1 9,0 13,0 15,1 17,3 18,5 19,8 19,13 18,16 17,18 15,20 13,21 9,21'),
    'P': (21, '4,0 4,21 13,21 16,20 17,19 18,17 18,14 17,12 16,11 13,10 4,10'),
    'Q': (22, '9,21 7,20 5,18 4,16 3,13 3,8 4,5 5,3 7,1 9,0 13,0 15,1 17,3 18,5 19,8 19,13 18,16 17,18 15,20 13,21 9,21|12,4 18,-2'),
    'R': (21, '4,0 4,21 13,21 16,20 17,19 18,17 18,15 17,13 16,12 13,11 4,11|11,11 18,0'),
    'S': (20, '17,18 15,20 12,21 8,21 5,20 3,18 3,16 4,14 5,13 7,12 13,10 15,9 16,8 17,6 17,3 15,1 12,0 8,0 5,1 3,3'), 'T': (16, '1,21 15,21|8,21 8,0'), 'U': (22, '4,21 4,6 5,3 7,1 10,0 12,0 15,1 17,3 18,6 18,21'),
    'V': (18, '1,21 9,0 17,21'), 'W': (24, '2,21 7,0 12,21 17,0 22,21'), 'X': (20, '3,21 17,0|17,21 3,0'), 'Y': (18, '1,21 9,11 17,21|9,11 9,0'), 'Z': (20, '3,21 17,21 3,0 17,0'),
    '[': (14, '11,25 4,25 4,-7 11,-7'), '\\': (20, '2,25 18,-7'), ']': (14, '3,25 10,25 10,-7 3,-7'), '^': (16, '3,14 8,21 13,14'), '_': (16, '0,-4 16,-4'), '`': (10, '4,21 7,17'),
    'a': (19, '15,14 15,0|15,11 13,13 11,14 8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 11,0 13,1 15,3'), 'b': (19, '4,21 4,0|4,11 6,13 8,14 11,14 13,13 15,11 16,8 16,6 15,3 13,1 11,0 8,0 6,1 4,3'),
    'c': (18, '15,11 13,13 11,14 8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 11,0 13,1 15,3'), 'd': (19, '15,21 15,0|15,11 13,13 11,14 8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 11,0 13,1 15,3'),
    'e': (18, '3,8 15,8 15,10 14,12 13,13 11,14 8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 11,0 13,1 15,3'), 'f': (12, '10,21 8,21 6,20 5,17 5,0|2,14 9,14'),
    'g': (19, '15,14 15,-2 14,-5 13,-6 11,-7 8,-7 6,-6|15,11 13,13 11,14 8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 11,0 13,1 15,3'), 'h': (19, '4,21 4,0|4,10 7,13 9,14 12,14 14,13 15,10 15,0'),
    'i': (8, 'o4,20|4,14 4,0'), 'j': (10, 'o6,20|6,14 6,-3 5,-6 3,-7 1,-7'), 'k': (17, '4,21 4,0|14,14 4,4|8,8 15,0'), 'l': (8, '4,21 4,0'),
    'm': (30, '4,14 4,0|4,10 7,13 9,14 12,14 14,13 15,10 15,0|15,10 18,13 20,14 23,14 25,13 26,10 26,0'), 'n': (19, '4,14 4,0|4,10 7,13 9,14 12,14 14,13 15,10 15,0'),
    'o': (19, '8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 11,0 13,1 15,3 16,6 16,8 15,11 13,13 11,14 8,14'), 'p': (19, '4,14 4,-7|4,11 6,13 8,14 11,14 13,13 15,11 16,8 16,6 15,3 13,1 11,0 8,0 6,1 4,3'),
    'q': (19, '15,14 15,-7|15,11 13,13 11,14 8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 11,0 13,1 15,3'), 'r': (13, '4,14 4,0|4,8 5,11 7,13 9,14 12,14'),
    's': (17, '14,11 13,13 10,14 7,14 4,13 3,11 4,9 6,8 11,7 13,6 14,4 14,3 13,1 10,0 7,0 4,1 3,3'), 't': (12, '5,21 5,4 6,1 8,0 10,0|2,14 9,14'), 'u': (19, '4,14 4,4 5,1 7,0 10,0 12,1 15,4|15,14 15,0'),
    'v': (16, '2,14 8,0 14,14'), 'w': (22, '3,14 7,0 11,14 15,0 19,14'), 'x': (17, '3,14 14,0|14,14 3,0'), 'y': (16, '2,14 8,0|14,14 8,0 6,-4 4,-6 2,-7 1,-7'), 'z': (17, '3,14 14,14 3,0 14,0'),
    '{': (14, '10,25 8,24 7,22 7,14 6,11 4,9 6,7 7,4 7,-4 8,-6 10,-7'), '|': (8, '4,25 4,-7'), '}': (14, '4,25 6,24 7,22 7,14 8,11 10,9 8,7 7,4 7,-4 6,-6 4,-7'), '~': (20, '3,7 4,10 6,11 8,11 12,8 14,8 16,9 17,12'),
    'ß': (19, '4,0 4,16 5,19 7,21 10,21 12,20 13,18 13,16 12,14 9,12|9,12 13,10 15,8 16,6 16,4 15,2 13,0 10,0 8,1'), 'ẞ': (21, '4,0 4,15 5,19 8,21 16,21 10,13 13,13 16,11 17,8 17,5 16,2 13,0 9,0'),
    'ø': (19, '8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 11,0 13,1 15,3 16,6 16,8 15,11 13,13 11,14 8,14|16,16 3,-2'), 'Ø': (22, '9,21 7,20 5,18 4,16 3,13 3,8 4,5 5,3 7,1 9,0 13,0 15,1 17,3 18,5 19,8 19,13 18,16 17,18 15,20 13,21 9,21|18,24 4,-3'),
    'æ': (28, '14,14 14,0|14,11 12,13 10,14 8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 10,0 12,1 14,3 16,1 18,0 21,0 23,1 25,3|14,8 25,8 25,10 24,12 23,13 21,14 18,14 16,13 14,11'), 'Æ': (26, '1,0 12,21 24,21|12,21 12,0 24,0|12,11 20,11|5,7 12,7'),
    'Œ': (30, '12,21 10,21 7,20 5,18 4,16 3,13 3,8 4,5 5,3 7,1 10,0 12,0|27,21 12,21 12,0 27,0|12,11 22,11'), 'œ': (30, '14,11 12,13 10,14 8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 10,0 12,1 14,3 15,7 16,3 18,1 20,0 23,0 25,1 27,3|15,7 15,8 27,8 27,10 26,12 25,13 23,14 20,14 18,13 16,11 15,8 14,11'), 'ı': (8, '4,14 4,0'), 'ł': (8, '4,21 4,0|1,8 7,13'), 'Ł': (17, '4,21 4,0 16,0|1,8 9,14'),
    'đ': (19, '15,21 15,0|15,11 13,13 11,14 8,14 6,13 4,11 3,8 3,6 4,3 6,1 8,0 11,0 13,1 15,3|10,18 18,18'), '€': (21, '18,17 16,20 14,21 11,21 8,19 6,16 5,12 5,9 6,5 8,2 11,0 14,0 16,1 18,4|2,13 13,13|2,8 13,8'),
    '§': (17, '13,18 12,20 10,21 7,21 5,20 4,18 5,16 12,12 13,10 12,8 10,7|7,14 5,13 4,11 5,9 12,5 13,3 12,0 10,-1 7,-1 5,0 4,2'), '°': (12, 'O6,18,3'), '·': (10, 'o5,9'), '×': (20, '5,14 15,4|15,14 5,4'), '÷': (22, '4,9 18,9|o11,15|o11,3'),
    '–': (20, '2,9 18,9'), '—': (28, '2,9 26,9'), '‘': (8, '5,21 3,17'), '’': (8, '5,21 3,17'), '‚': (8, '5,2 3,-3'), '“': (13, '5,21 3,17|10,21 8,17'), '”': (13, '5,21 3,17|10,21 8,17'), '„': (13, '5,2 3,-3|10,2 8,-3'), '…': (24, 'o4,1|o12,1|o20,1'), '•': (14, 'O7,9,3'),
    '♥': (24, '12,2 5,8 3,11 2,14 3,18 6,20 9,19 12,15 15,19 18,20 21,18 22,14 21,11 19,8 12,2'), '★': (25, '12.5,21 15.2,13.5 23,13.2 16.9,8.4 19,1 12.5,5.4 6,1 8.1,8.4 2,13.2 9.8,13.5 12.5,21')}
MARKEN = {0x308: 'o-3.2,{o}|o3.2,{o}', 0x301: '-1,{u} 2.5,{h}', 0x300: '1,{u} -2.5,{h}', 0x302: '-3.5,{u} 0,{h} 3.5,{u}', 0x30C: '-3.5,{h} 0,{u} 3.5,{h}', 0x303: '-4,{u} -2.5,{m} 0,{q} 2.5,{q} 4,{m}', 0x30A: 'O0,{o},2',
          0x30B: '-3,{u} -1,{h}|1.5,{u} 3.5,{h}', 0x307: 'o0,{o}', 0x306: '-3.5,{h} -2,{u} 2,{u} 3.5,{h}', 0x327: '0,0 0.5,-3 -0.5,-5.5 -3,-5.5', 0x328: '4,0 2,-3 3,-5.5 5.5,-5.5'}


def striche(text, dx=0.0):
    """'x,y x,y|o5,1|O6,18,3' -> strokes of points; o: a dot, O: a ring of that radius"""
    out = []
    for s in text.split('|'):
        if s[0] in 'oO':
            w = [float(v) for v in s[1:].split(',')]
            r = w[2] if len(w) > 2 else .55
            out.append([(w[0] + dx + r * math.cos(a * math.pi / 4), w[1] + r * math.sin(a * math.pi / 4)) for a in range(9)])
        else:
            out.append([(float(p.split(',')[0]) + dx, float(p.split(',')[1])) for p in s.split()])
    return out


def rund(p, ecke=56):
    """a stroke of short straight pieces -> the path with its bends rounded: at every point that is no corner a curve over half of the shorter of the two pieces beside it"""
    F = 50          # (font units per Hershey unit)
    zu, n = p[0] == p[-1] and len(p) > 3, len(p)
    f = lambda q: '%d %d' % (round(q[0] * F), round(q[1] * F))
    l = [math.dist(a, b) for a, b in zip(p, p[1:])]
    wink = lambda a, b, c: abs((math.degrees(math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])) + 180) % 360 - 180)
    auf = lambda a, b, d: (a[0] + (b[0] - a[0]) * d / math.dist(a, b), a[1] + (b[1] - a[1]) * d / math.dist(a, b))
    if zu and wink(p[-2], p[0], p[1]) <= ecke:          # (a closed line without a corner where it begins: begun in the middle of its longest piece)
        k = max(range(n - 1), key=lambda i: l[i])
        m = auf(p[k], p[k + 1], l[k] / 2)
        p = [m, *p[k + 1:-1], *p[:k + 1], m]
        n = len(p)
        l = [math.dist(a, b) for a, b in zip(p, p[1:])]
    s = 'M' + f(p[0])
    for i in range(1, n - 1):
        if wink(p[i - 1], p[i], p[i + 1]) > ecke:
            s += 'L' + f(p[i])
            continue
        # (half of the shorter piece; all of a piece that ends the line or meets a corner, so no short straight bit is left there)
        d = min(l[i - 1] * .5, l[i] * .5)
        s += 'L%sQ%s %s' % (f(auf(p[i], p[i - 1], d)), f(p[i]), f(auf(p[i], p[i + 1], d)))
    return s + ('Z' if zu else 'L' + f(p[-1]))


def linie():
    F, z = 50, {' ': [14 * 50, '']}
    mitte = {'i': 4, 'j': 6, 'I': 4, 'l': 4, 'ı': 4}
    for c in ZEICHEN + SCHMUCK:
        if c in H:
            z[c] = [H[c][0] * F, ''.join(rund(s) for s in striche(H[c][1]))]
            continue
        t = unicodedata.normalize('NFD', c)
        if len(t) != 2 or ord(t[1]) not in MARKEN or t[0] not in H:
            continue
        g, (breite, form) = t[0], H[t[0]]
        gross = g.isupper() or g in 'bdfhklt'
        if g in 'ij' and ord(t[1]) not in (0x327, 0x328):          # (the accent takes the dot's place)
            form = form.split('|', 1)[1]
        x = mitte.get(g, breite / 2)
        o = 25.0 if gross else 19.0
        s = striche(form) + striche(MARKEN[ord(t[1])].format(o=o, u=o - 1.7, h=o + 1.8, m=o + .6, q=o - .6), x)
        z[c] = [breite * F, ''.join(rund(q) for q in s)]
    k = {'AV': -2, 'VA': -2, 'AT': -2, 'TA': -2, 'AY': -2, 'YA': -2, 'LT': -2, 'LV': -2, 'LY': -2, 'Ta': -2, 'Te': -2, 'To': -2, 'Va': -1, 'Ve': -1, 'Vo': -1, 'Ya': -2, 'Ye': -2, 'Yo': -2, 'PA': -2, 'FA': -2}
    return dict(name='Dünn', quelle='Hershey Simplex, A. V. Hershey, U.S. National Bureau of Standards 1967, frei', em=1050 * 1.35, cap=21 * F, zeile=1.7, strich=True, zeichen=z, kern={a: v * F for a, v in k.items()})


if __name__ == '__main__':
    d = {k: aus_datei(*v) for k, v in FONTS.items()}
    d['linie'] = linie()
    t = json.dumps(d, ensure_ascii=False, separators=(',', ':'), sort_keys=False)
    open(sys.argv[2], 'w', encoding='utf-8', newline='\n').write(t)
    for k, v in d.items():
        print(k, len(v['zeichen']), 'Zeichen', len(v['kern']), 'Paare', 'cap', v['cap'], 'em', v['em'], round(len(json.dumps(v, ensure_ascii=False)) / 1024), 'KB')

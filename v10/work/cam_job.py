"""vibeFab: reads a job that lies at the mill: the steps of its file, how its board really lay, and what the jobs before it have taken. cam_zeit.py asks; read only, nothing is written back.
vibemill reads its own G-code (bahn.lesen), knows which files work on the same piece and which side is up (bilder.teile), and how the board really lay, askew or turned (bilder.ins_brett)."""
import json
import math
import os
import re
from pathlib import Path

os.environ.setdefault('VIBEMILL_NAS', '/nas')
import cam_lauf as C          # (it finds vibemill)

os.makedirs(os.environ['VIBEMILL_APP_DATEN'], exist_ok=True)
import numpy as np
from vibemill.app import bahn, bilder, harz as HZ, mappen

# what a section of the file does, by its title: only for its colour
ARTEN = (('laser', r'laser|widmung.*brenn|gravur.*laser'), ('schruppen', r'schrupp|plan|raeum|räum|tasche|grob'), ('freischneiden', r'frei|ausschneid|kontur|umriss|trenn|kanal'),
         ('waende', r'wand|waende|wände|fase|kante'), ('ecken', r'ecke|rest|loch|löch|loech|bohr|stift|schraub'), ('schlichten', r'schlicht|fein|glatt|zeile|schrift|widmung|gravur|rundung'))


def abschnitte(pfad):
    """the titled sections of a file, as vibemill's post-processor writes them -> [(line, title)]"""
    out = []
    with open(pfad, encoding='utf-8', errors='replace') as f:
        for n, z in enumerate(f, 1):
            t = re.match(r'\(=+\s*(.*?)\s*=*\)', z)
            if t and t[1]:
                out.append((n, t[1]))
    return out


def art(titel, laser):
    return 'laser' if laser else next((a for a, muster in ARTEN if re.search(muster, titel, re.I)), 'schlichten')


def lies(pfad, werkzeuge, name):
    """-> (vibemill's reading of the file, thinned for the page; its steps: runs of the same section with the same bit)"""
    e = bahn.verduennt(bahn.lesen(pfad))
    zeile, wz, k = (np.asarray(e[q]) for q in ('_zeile', '_wz', '_art'))
    ab = abschnitte(pfad)
    wo = np.searchsorted([n for n, _ in ab], zeile, side='right') - 1 if ab else np.full(len(zeile), -1)
    laser = k == 2
    # (a rapid belongs to what comes after it: it must not cut the laser's lines into pieces)
    n = np.arange(len(k))
    naechst = np.minimum.accumulate(np.where(k != 0, n, len(k) - 1)[::-1])[::-1] if len(k) else n
    laser = laser[naechst] if len(k) else laser
    def titel(i):          # ("Freischneiden - T1 Makera Spiral-O 6 x 2" is Freischneiden; a title that is only the bit says nothing)
        s = re.split(r'\s*[(,;:\[]|\s+[-–]\s+', ab[wo[i]][1])[0].strip()[:40] if wo[i] >= 0 else ''
        return '' if re.match(r'T\d+\b', s) else s
    je, i = [], 0
    grenze = np.nonzero((np.diff(wo) != 0) | (np.diff(wz) != 0) | (np.diff(laser.astype(int)) != 0))[0] + 1 if len(k) else []
    for a, b in zip([0, *grenze], [*grenze, len(k)]):
        t = 'Laser' if laser[a] else titel(a) or re.split(r', | \(', str((werkzeuge.get(int(wz[a])) or {}).get('name') or name))[0]
        v = je[-1] if je else None
        if v and (v['titel'], v['T'], v['laser']) == (t, int(wz[a]), bool(laser[a])):          # (level by level with the same title: one step)
            v['bis'] = int(b)
        elif not (k[a:b] != 0).any() and v:          # (only on the way)
            v['bis'] = int(b)
        else:
            je.append(dict(titel=t, T=int(wz[a]), laser=bool(laser[a]), von=int(a), bis=int(b)))
    while len(je) > 14:          # (a file with fifty sections: neighbours that do the same are one line in the list)
        i = min(range(1, len(je)), key=lambda q: ((je[q]['T'], je[q]['laser']) != (je[q - 1]['T'], je[q - 1]['laser']), je[q]['bis'] - je[q]['von'] + je[q - 1]['bis'] - je[q - 1]['von']))
        if (je[i]['T'], je[i]['laser']) != (je[i - 1]['T'], je[i - 1]['laser']):
            break
        je[i - 1]['bis'] = je.pop(i)['bis']
    return e, je


_ins_brett = getattr(bilder, 'ins_brett', None)


def ins_brett(e, x):
    """a file's paths in the coordinates of its board, front left corner 0/0, and its heights from the top of the raw board (x['z0']: werkstuecke): moved, and turned back when the board lay askew. (An older vibemill
    only knows the corner)"""
    if _ins_brett:
        e = _ins_brett(e, x)
    else:
        ecke = x.get('ecke') or [0.0, 0.0]
        e = dict(e, _x=np.asarray(e['_x'], dtype=float) - ecke[0], _y=np.asarray(e['_y'], dtype=float) - ecke[1])
    return dict(e, _z=np.asarray(e['_z'], dtype=float) + x['z0']) if x.get('z0') else e


if _ins_brett:
    bilder.ins_brett = ins_brett          # (vibemill's own pictures of the finished piece go the same way: bilder.stufen_rechnen)


def nachgetragen(ordner, m, dateien):
    """is something written down of how the board lay for one of these files, that only a newer vibemill can read? (bilder/werkstuecke.json per file, or stock_lage in the job itself)"""
    try:
        v = json.loads((ordner / 'bilder' / 'werkstuecke.json').read_text(encoding='utf-8')).get('dateien') or {}
    except (OSError, ValueError, AttributeError):
        v = {}
    return any(v.get(d['datei']) or (d.get('blatt') or {}).get('stock_lage') for d in m['dateien'] if d['datei'] in dateien)


def werkstuecke(mid):
    """which files work on one and the same piece: vibemill's rule (bilder.teile), and then the jobs in between that work on the sacrificial board stand for themselves, and what comes after them goes on with the board that came before"""
    import brett_loecher as BL
    m = mappen.mappe(mid)
    alle, f = bilder.teile(mid), BL.fremd(m)
    if f:
        alle = _ohne_platte(alle, f)
    alle = _zu_seinem_brett(alle)
    try:
        ort = mappen.ordner_fuer(mid) / 'makera'
    except (KeyError, OSError):
        ort = None
    for t in alle:
        if not t.get('dreh') and not t.get('platte'):
            _seiten(t['dateien'])
            for seite in ('A', 'B'):
                l = [e for e in t['dateien'] if (e.get('seite') == 'B') == (seite == 'B')]
                z = BL.nullhoehen(m, [e['datei'] for e in l], ort)
                for e in l:
                    e['z0'] = z[e['datei']]
    return alle


def _seiten(l):
    """which side a job works on is what the job itself says. The set-up's name, by which vibemill goes, may be missing: in a job that had been recalculated, front and back were drawn on one side, keyholes and all, which is only possible if the board lies the wrong way round"""
    import brett_loecher as BL
    wort = [BL.seite_im_namen(e['datei']) for e in l]
    if not {'hinten', 'vorn'} <= set(wort):
        return
    vorn = [e.get('seite') == 'B' for e, w in zip(l, wort) if w == 'vorn']
    b = 'vorn' if sum(vorn) * 2 > len(vorn) else 'hinten'
    for e, w in zip(l, wort):
        if w:
            e['seite'] = 'B' if w == b else 'A'


def _ohne_platte(alle, f):
    masse, out, offen = lambda e: sorted(float(v) for v in e['brett'][:2]), [], None
    for t in alle:
        if t.get('dreh'):
            out.append(t)
            continue
        out += [dict(dateien=[e], platte=True) for e in t['dateien'] if e['datei'] in f]
        l = [e for e in t['dateien'] if e['datei'] not in f]
        if l and offen and all(abs(p - q) < 12 for p, q in zip(masse(offen['dateien'][-1]), masse(l[0]))):
            offen['dateien'] = offen['dateien'] + l
        elif l:
            offen = dict(t, dateien=l)
            out.append(offen)
    return out


def _passt(e, t):
    """has this job the board of that piece?"""
    import brett_loecher as BL
    return not t.get('dreh') and not t.get('platte') and BL.selbes(e['brett'], t['dateien'][0]['brett'])


def _zu_seinem_brett(alle):
    """an order may mill something between the two sides that is not the piece: the pins into the board it will lie on. What comes with the measures of the piece goes on with the piece, not with the board below it (a back 40 mm thick had been calculated into a board of 15 mm, and nothing was left of the blade). Only where there is such a piece"""
    out = []
    for t in alle:
        if t.get('dreh') or t.get('platte') or not t['dateien']:
            out.append(t)
            continue
        bleibt = []
        for e in t['dateien']:
            alt = None if _passt(e, t) else next((q for q in reversed(out) if _passt(e, q)), None)
            (alt['dateien'] if alt else bleibt).append(e)
        if bleibt:
            out.append(dict(t, dateien=bleibt))
    return out


def brett(teil, seite):
    """the board of this side as it lies normally -> [L, B, T]"""
    if hasattr(bilder, 'brett_seiten'):
        return [float(v) for v in bilder.brett_seiten(teil)['brett_b' if seite == 'B' else 'brett_a']]
    return [float(v) for v in next(x for x in teil['dateien'] if (x['seite'] == 'B') == (seite == 'B'))['stock']]


def unterseite(ordner, teil, n, werkzeuge, res):
    """what the jobs before n have taken on the side that lies on the table now -> (heights in that side's own view, its length, its width, by how much the two lengths differ) or None"""
    x = teil['dateien'][n]
    l = [y for y in teil['dateien'][:n] if y['seite'] != x['seite']]
    if not l:
        return None
    L, _, _ = brett(teil, x['seite'])
    Lu, Bu, _ = brett(teil, l[0]['seite'])
    u = None
    for y in l:
        u = bilder.simulieren([ins_brett(bahn.lesen(ordner / 'makera' / y['datei']), y)], werkzeuge, Lu, Bu, res, u)
    return np.minimum(u[0], 0.0), Lu, Bu, (Lu - L) if x['seite'] == 'B' else -(L - Lu)


guesse, taschen, giesse, KUPPE = HZ.guesse, HZ.taschen, HZ.giesse, HZ.KUPPE


def davor(ordner, teil, n, werkzeuge, res, melden, harz=None):
    """the board as it lies before job n: what the jobs before have taken on this side, what was poured in between (teil['guesse']), and where they are through from the other one -> heights, cells of res mm from its front left
    corner. harz: a dict to be told what of it is resin (vibemill/app/harz.py)"""
    x = teil['dateien'][n]
    L, B, T = x['stock']
    stand, drueben = None, None

    def gegossen(i):
        nonlocal stand
        for g in teil.get('guesse') or []:
            if g['nach'] == i and stand is not None and teil['dateien'][i - 1]['seite'] == x['seite']:
                stand = (HZ.giesse(np.asarray(stand[0]), g, teil['dateien'][i - 1], res, harz), *stand[1:])
    for i, y in enumerate(teil['dateien'][:n]):
        gegossen(i)
        melden(i, n)
        e = ins_brett(bahn.lesen(ordner / 'makera' / y['datei']), y)
        if y['seite'] == x['seite']:
            stand = bilder.simulieren([e], werkzeuge, L, B, res, stand)
        else:
            Ly, By, _ = brett(teil, y['seite'])
            drueben = (*bilder.simulieren([e], werkzeuge, Ly, By, res, drueben[:2] if drueben else None), Ly, By)
    gegossen(n)
    ny, nx = int(math.ceil(B / res)), int(math.ceil(L / res))
    h = np.minimum(stand[0], 0.0) if stand else np.zeros((ny, nx))
    if drueben:          # turned over the long edge, as vibemill lays it (bilder.stufen_rechnen): x stays, but for the difference of the two lengths; y runs the other way
        u, _, Lu, Bu = drueben
        links = (Lu - L) if x['seite'] == 'B' else -(L - Lu)
        i = np.floor(((np.arange(nx) + .5) * res + links) / res).astype(int)
        j = np.floor(((B if x['seite'] == 'B' else Bu) - (np.arange(ny) + .5) * res) / res).astype(int)
        gi, gj = (i >= 0) & (i < u.shape[1]), (j >= 0) & (j < u.shape[0])
        unten = np.zeros((ny, nx))
        J, I = np.ix_(np.nonzero(gj)[0], np.nonzero(gi)[0])
        unten[J, I] = u[np.ix_(j[gj], i[gi])]
        h[unten + np.minimum(h, 0) <= -T + .05] = C.LUFT          # (from below and from above together: a hole)
    h[h <= -T + .02] = C.LUFT
    return h

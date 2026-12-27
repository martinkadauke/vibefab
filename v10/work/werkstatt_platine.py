"""Circuit boards with Kelvin.

  Weiche      first decide: mill it yourself (Carvera Air, single-sided) or order it (PCBWay). Fixed rules in the code, the agent only supplies the facts; the user can switch it (weiche.json: vorgabe).
  Kelvin      designs (schematic, placement, routing, ground plane, DRC) in the sealed box; the agent has Kelvin's MCP tools via kelvin_bruecke.py, this module hands over the rules of the Weiche as a recipe.
  Ansicht     the board as data for the page (vibe-platine.js): outline, parts, pads, tracks, areas, holes, live while the agent works (.vibe/verlauf.jsonl), controls for users without CAD knowledge.
  Fertigen    only in the manufacturing order: order package for PCBWay, or Gerber + drill data for the mill, on the NAS.

Storage: /data/werk/pcb/<project>/<board>/<board>.kicad_pro (+ weiche.json, review/), /data/werk/pcb/<project>/.vibe/
"""
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import threading
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_kelvin as K
import werkstatt_schaltplan as PLAN
import werkstatt_worte as WORTE

PCB = K.PCB
BRETT = re.compile(r'^[a-z0-9][a-z0-9_-]{0,39}$')

# ---------------------------------------------------------------- die Weiche
FRAESEN = dict(
    art='fraesen', titel='Selbst fräsen', wo='Carvera Air, einseitig isoliert gefräst',
    regeln=dict(kupferlagen=1, kupferseite='B.Cu (Bauteile oben, Bahnen unten; SMD-Teile dann auf die Unterseite)',
                bahn_mm=0.6, strom_bahn_mm=1.2, abstand_mm=0.4, durchkontaktierungen=0, bohrung_min_mm=0.8,
                restring_min_mm=0.5, raster_min_mm=1.27, platine_max_mm=[140, 95], rand_mm=3),
    material=['Kupferkaschierte Platte FR4 oder FR1, einseitig, 1,6 mm, mindestens Platine + 10 mm je Seite',
              'Gravierstichel 30° × 0,2 (Isolieren)', 'Corn Bit 0,8 (Bohrungen)', 'Corn Bit 2 × 10,5 (Umriss)'],
    tipps=['Keine Durchkontaktierungen: wo eine Bahn nicht durchkommt, eine Drahtbrücke (0-Ω-Widerstand oder Draht, eigenes Bauteil).',
           'Breite Footprints: TO-92_Inline_Wide, Widerstände mit 10,16 mm Raster, Stiftleisten statt feiner Stecker, ESP32 & Co. als Modul auf Stiftleisten.',
           'SMD nur ab 0805 und Raster ≥ 1,27 mm (SOIC ja, TSSOP/QFN nein).',
           'Große Pads (Restring ≥ 0,5 mm), Masse als Fläche auf derselben Seite: dann fräst die Maschine weniger.',
           'Höchstens EIN neues Verlegen: bleibt danach eine Masse-Insel oder eine offene Verbindung, eine Drahtbrücke als Bauteil '
           '(zwei Lötpunkte, Netz auf beiden Seiten) genau dort setzen und fertig – nicht immer wieder umsortieren (das kostet '
           'leicht 20 Minuten).'],
    rezept='''// Fraes-Platine: eine Kupferseite (unten), keine Vias, breite Bahnen
kelvin.setup({net_classes: {classes: [{name: "Default", track_mm: 0.6, clearance_mm: 0.4}, {name: "Strom", track_mm: 1.2, clearance_mm: 0.4}]}});
const b = kelvin.build(spec);                    // spec.board: {place: "auto", size_mm: [w, h], holes: n}; noch ohne finish
if (!b || b.blocked) return b;
const [x1, y1, x2, y2] = b.board.outline_mm.map((v, i) => v + (i < 2 ? -100 : 100)), nm = v => Math.round(v * 1e6);   // grosszuegig: deckt spaetere Groessen
kelvin.apply("board.add_rule_area", {layer: "F.Cu", name: "Nur unten", points: [[nm(x1), nm(y1)], [nm(x2), nm(y1)], [nm(x2), nm(y2)], [nm(x1), nm(y2)]],
  settings: {keepout_tracks: true, keepout_vias: true, keepout_zone_fills: true, keepout_pads: false, keepout_footprints: false}});
const r = kelvin.apply("board.autoroute", {max_seconds: 60, retry: true});
kelvin.board.pour({net: "GND", layers: ["B.Cu"]});
kelvin.apply("board.tidy_silkscreen", {rotate: true, apply: true});
return {route: r};
// gespeichert wird mit do {save: true, expected_rules: <rule_id>} nach Pruefen der rule_diff (Netzklassen + Sperrflaeche)''')
BESTELLEN = dict(
    art='bestellen', titel='Bestellen', wo='PCBWay (2 Lagen, Lötstopplack, Bestückungsdruck), ca. 1–2 Wochen nach DE',
    regeln=dict(kupferlagen=2, bahn_mm=0.25, strom_bahn_mm=0.8, abstand_mm=0.2, via_mm=[0.6, 0.3], bohrung_min_mm=0.3,
                restring_min_mm=0.15, raster_min_mm=0.4, platine_max_mm=[400, 300], rand_mm=0.5),
    material=['Bestellung bei PCBWay (er bestellt selbst): Gerber-ZIP aus dem Fertigungsauftrag hochladen, FR4 1,6 mm, HASL bleifrei, 5 Stück'],
    # what the user sets on the shop's page, in its own words and its order (pcbway.com/orderonline.aspx). The rest is right as it stands there
    angaben=[['Quantity', '5'], ['Layers', '2'], ['Thickness', '1.6 mm'], ['Surface finish', 'HASL lead free']],
    tipps=['Zwei Lagen, Vias erlaubt; Masse als Fläche auf beiden Seiten.', 'Handlöten: SMD ab 0603, lieber 0805; feine ICs nur, wenn nötig.'],
    rezept='''kelvin.setup({net_classes: {classes: [{name: "Default", track_mm: 0.25, clearance_mm: 0.2}, {name: "Strom", track_mm: 0.8, clearance_mm: 0.2}]}});
return kelvin.build({...spec, finish: {pour: {net: "GND", layers: ["F.Cu", "B.Cu"]}}});''')
FEIN = re.compile(r'\b(QFN|DFN|BGA|LGA|WLCSP|TSSOP|MSOP|SSOP|VSSOP|QFP|LQFP|TQFP|USB[-_ ]?C(?![-_ ]?Modul)|0402|0201|SOT-?363|SC-?70)\b', re.I)


def entscheide(f, vorgabe=None):
    """The switch: facts -> mill or order, with reasons. f: zweck, stueckzahl, teile [{typ, gehaeuse, raster_mm}],
    groesse_mm [w, h], netze, kupferlagen, netzspannung, hochfrequenz, optik, bestueckung, eilig"""
    f = f if isinstance(f, dict) else {}
    hart, weich, dafuer = [], [], []
    teile = [t for t in f.get('teile') or [] if isinstance(t, dict)]
    fein = []
    for t in teile:
        txt = ' '.join(str(t.get(k) or '') for k in ('typ', 'gehaeuse', 'footprint'))
        r = t.get('raster_mm')
        if (isinstance(r, (int, float)) and r < 0.95) or FEIN.search(txt):
            fein.append((t.get('typ') or t.get('gehaeuse') or '?') + (' (%s mm)' % r if r else ''))
    if f.get('netzspannung'):
        hart.append('230 V auf der Platine: nur mit Herstellerplatine und Schutzabständen – besser ein fertiges Netzteil-Modul nehmen')
    if fein:
        hart.append('zu feine Anschlüsse zum Fräsen: ' + ', '.join(fein[:4]))
    if int(f.get('kupferlagen') or 1) > 1:
        hart.append('braucht %d Kupferlagen' % int(f['kupferlagen']))
    if int(f.get('netze') or 0) > 25 or len(teile) > 30:
        hart.append('zu viele Verbindungen für eine Kupferseite (%s Netze, %d Teile)' % (f.get('netze') or '?', len(teile)))
    if f.get('hochfrequenz'):
        hart.append('USB-Daten, Funk oder Antenne brauchen genaue Leiterbahnen')
    if f.get('bestueckung'):
        hart.append('soll fertig bestückt kommen')
    g = f.get('groesse_mm') or []
    if len(g) == 2 and all(isinstance(x, (int, float)) for x in g) and (max(g) > 140 or min(g) > 95):
        hart.append('größer als die Kupferplatte (%g × %g mm)' % tuple(g))
    n = int(f.get('stueckzahl') or 1)
    if n > 3:
        weich.append('%d Stück: bestellt sind 5 Stück so billig wie eins' % n)
    if f.get('optik'):
        weich.append('soll gut aussehen (Lötstopplack, Beschriftung)')
    if n <= 3:
        dafuer.append('Einzelstück/Prototyp')
    if not fein:
        dafuer.append('nur grobe Bauteile')
    if f.get('eilig'):
        dafuer.append('heute fertig statt in 1–2 Wochen')
    art = 'bestellen' if hart or (weich and not f.get('eilig')) else 'fraesen'
    auto = art
    if vorgabe in ('fraesen', 'bestellen'):
        art = vorgabe
    w = dict(FRAESEN if art == 'fraesen' else BESTELLEN)
    w.update(gruende=(hart + weich) if art == 'bestellen' else dafuer, vorgabe=vorgabe if vorgabe in ('fraesen', 'bestellen') else None,
             automatisch=auto, warnung=('Zum Fräsen gewählt, aber: ' + '; '.join(hart)) if art == 'fraesen' and hart else None)
    return w


def ordner(pid, brett=None):
    if not re.fullmatch(r'[0-9a-f]{20}', pid):
        raise ValueError('Projekt unbekannt')
    p = PCB / pid
    if brett is None:
        return p
    if not BRETT.match(brett):
        raise ValueError('Platinen-Name: Kleinbuchstaben, Ziffern, - und _ (z. B. "steuerung").')
    return p / brett


def weiche(pid, brett, fakten=None, vorgabe=None):
    d = ordner(pid, brett)
    d.mkdir(parents=True, exist_ok=True)
    f = d / 'weiche.json'
    alt = {}
    try:
        alt = json.loads(f.read_text())
    except (OSError, ValueError):
        pass
    fakten = fakten if fakten is not None else alt.get('fakten') or {}
    vorgabe = vorgabe if vorgabe is not None else alt.get('vorgabe')
    w = entscheide(fakten, vorgabe)
    rec = dict(fakten=fakten, vorgabe=w['vorgabe'], art=w['art'], gruende=w['gruende'], warnung=w['warnung'], wann=time.time())
    f.write_text(json.dumps(rec, ensure_ascii=False, indent=1))
    return w


def weiche_lesen(pid, brett):
    try:
        rec = json.loads((ordner(pid, brett) / 'weiche.json').read_text())
        return entscheide(rec.get('fakten') or {}, rec.get('vorgabe'))
    except (OSError, ValueError):
        return None


# ---------------------------------------------------------------- reading the board (KiCad S-expression -> data for the page)
_TOK = re.compile(r'\(|\)|"((?:[^"\\]|\\.)*)"|[^\s()"]+')


def sexpr(text):
    stack = [[]]
    for m in _TOK.finditer(text):
        t = m.group(0)
        if t == '(':
            stack.append([])
            if len(stack) > 200:
                raise ValueError('Datei zu tief verschachtelt')
        elif t == ')':
            if len(stack) > 1:
                x = stack.pop()
                stack[-1].append(x)
        elif t[0] == '"':
            stack[-1].append(m.group(1).replace('\\"', '"').replace('\\\\', '\\'))
        else:
            stack[-1].append(t)
    return stack[0][0] if stack[0] else []


def _kids(node, key):
    return [x for x in node if isinstance(x, list) and x and x[0] == key]


def _kid(node, key):
    for x in node:
        if isinstance(x, list) and x and x[0] == key:
            return x
    return None


def _f(x, d=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return d


def _xy(node, key):
    k = _kid(node, key)
    return (_f(k[1]), _f(k[2])) if k and len(k) >= 3 else None


def _pts(node):
    p = _kid(node, 'pts')
    return [(_f(x[1]), _f(x[2])) for x in (p or []) if isinstance(x, list) and x and x[0] == 'xy']


def _arc(a, m, b, n=12):
    """Kreisbogen durch drei Punkte als Linienzug"""
    (x1, y1), (x2, y2), (x3, y3) = a, m, b
    d = 2 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) < 1e-9:
        return [a, b]
    ux = ((x1 * x1 + y1 * y1) * (y2 - y3) + (x2 * x2 + y2 * y2) * (y3 - y1) + (x3 * x3 + y3 * y3) * (y1 - y2)) / d
    uy = ((x1 * x1 + y1 * y1) * (x3 - x2) + (x2 * x2 + y2 * y2) * (x1 - x3) + (x3 * x3 + y3 * y3) * (x2 - x1)) / d
    r = math.hypot(x1 - ux, y1 - uy)
    t1, t2, t3 = (math.atan2(p[1] - uy, p[0] - ux) for p in (a, m, b))
    def norm(t):
        return (t - t1) % (2 * math.pi)
    ccw = norm(t2) < norm(t3)
    span = norm(t3) if ccw else -((t1 - t3) % (2 * math.pi))
    return [(ux + r * math.cos(t1 + span * i / n), uy + r * math.sin(t1 + span * i / n)) for i in range(n + 1)]


def _rot(x, y, deg):
    """KiCad: positiver Winkel = gegen den Uhrzeigersinn auf dem Bildschirm (y nach unten)"""
    t = math.radians(deg)
    c, s = math.cos(t), math.sin(t)
    return x * c + y * s, -x * s + y * c


def lesen(path):
    """A .kicad_pcb as data for the view (mm, y pointing down as in KiCad)"""
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    if len(text) > 40 * 1024 * 1024:
        raise ValueError('Platinen-Datei zu gross')
    root = sexpr(text)
    if not root or root[0] != 'kicad_pcb':
        raise ValueError('keine KiCad-Platine')
    nets = {}
    for n in _kids(root, 'net'):
        if len(n) >= 3:
            nets[str(n[1])] = str(n[2])

    def netz(node):
        n = _kid(node, 'net')
        if not n or len(n) < 2:
            return ''
        return str(n[2]) if len(n) >= 3 else nets.get(str(n[1]), str(n[1]))

    def schicht(node):
        l = _kid(node, 'layer')
        return str(l[1]) if l and len(l) > 1 else ''

    rand, bahnen, vias, flaechen, teile, druck = [], [], [], [], [], []

    def kante(node, tf=lambda p: p):
        art = node[0].split('_', 1)[1]
        if art == 'line':
            return [tf(_xy(node, 'start')), tf(_xy(node, 'end'))]
        if art == 'rect':
            (x1, y1), (x2, y2) = _xy(node, 'start'), _xy(node, 'end')
            return [tf(p) for p in ((x1, y1), (x2, y1), (x2, y2), (x1, y2), (x1, y1))]
        if art == 'arc':
            return [tf(p) for p in _arc(_xy(node, 'start'), _xy(node, 'mid'), _xy(node, 'end'))]
        if art == 'circle':
            (cx, cy), (ex, ey) = _xy(node, 'center'), _xy(node, 'end')
            r = math.hypot(ex - cx, ey - cy)
            return [tf((cx + r * math.cos(i * math.pi / 16), cy + r * math.sin(i * math.pi / 16))) for i in range(33)]
        if art == 'poly':
            p = [tf(q) for q in _pts(node)]
            return p + p[:1]
        return None

    for g in root:
        if isinstance(g, list) and g and str(g[0]).startswith('gr_') and schicht(g) == 'Edge.Cuts':
            try:
                k = kante(g)
            except (TypeError, ValueError):
                k = None
            if k and all(k):
                rand.append([[round(x, 4), round(y, 4)] for x, y in k])
    for s in _kids(root, 'segment'):
        a, b = _xy(s, 'start'), _xy(s, 'end')
        w = _kid(s, 'width')
        if a and b:
            bahnen.append(dict(p=[[a[0], a[1]], [b[0], b[1]]], w=_f(w[1]) if w else 0.25, l=schicht(s), n=netz(s)))
    for s in _kids(root, 'arc'):
        a, m, b = _xy(s, 'start'), _xy(s, 'mid'), _xy(s, 'end')
        w = _kid(s, 'width')
        if a and m and b:
            bahnen.append(dict(p=[[round(x, 4), round(y, 4)] for x, y in _arc(a, m, b, 8)], w=_f(w[1]) if w else 0.25, l=schicht(s), n=netz(s)))
    for v in _kids(root, 'via'):
        at = _xy(v, 'at')
        size, drill = _kid(v, 'size'), _kid(v, 'drill')
        if at:
            vias.append(dict(x=at[0], y=at[1], d=_f(size[1]) if size else 0.6, b=_f(drill[1]) if drill else 0.3, n=netz(v)))
    for z in _kids(root, 'zone'):
        n = netz(z) or (str(_kid(z, 'net_name')[1]) if _kid(z, 'net_name') and len(_kid(z, 'net_name')) > 1 else '')
        keep = _kid(z, 'keepout')
        for fp in _kids(z, 'filled_polygon'):
            pts = _pts(fp)
            if len(pts) > 2:
                flaechen.append(dict(l=schicht(fp), n=n, p=[[round(x, 3), round(y, 3)] for x, y in pts]))
        if keep:          # Keepout area (e.g. "bottom only"): drawn as an outline only
            poly = _kid(z, 'polygon')
            if poly:
                ls = _kid(z, 'layers') or _kid(z, 'layer')
                flaechen.append(dict(sperre=True, l=' '.join(str(x) for x in (ls or [])[1:]), n='', p=[[x, y] for x, y in _pts(poly)]))
    for fp in _kids(root, 'footprint'):
        at = _kid(fp, 'at')
        if not at or len(at) < 3:
            continue
        X, Y, R = _f(at[1]), _f(at[2]), _f(at[3]) if len(at) > 3 else 0.0
        props = {str(p[1]): str(p[2]) for p in _kids(fp, 'property') if len(p) >= 3}
        ref = props.get('Reference') or ''
        for t in _kids(fp, 'fp_text'):
            if len(t) >= 3 and t[1] == 'reference' and not ref:
                ref = str(t[2])
        seite = 'B' if schicht(fp).startswith('B.') else 'F'

        def tf(p, X=X, Y=Y, R=R):
            dx, dy = _rot(p[0], p[1], R)
            return (X + dx, Y + dy)
        pads, xs, ys = [], [], []
        for pd in _kids(fp, 'pad'):
            pa = _kid(pd, 'at')
            if not pa or len(pd) < 4:
                continue
            px, py = tf((_f(pa[1]), _f(pa[2])))
            sz = _kid(pd, 'size')
            w, h = (_f(sz[1]), _f(sz[2])) if sz and len(sz) >= 3 else (1.0, 1.0)
            dr = _kid(pd, 'drill')
            b = 0.0
            if dr:
                zahlen = [_f(x) for x in dr[1:] if not isinstance(x, list) and re.fullmatch(r'[0-9.]+', str(x))]
                b = zahlen[0] if zahlen else 0.0
            ls = _kid(pd, 'layers')
            rr = _kid(pd, 'roundrect_rratio')
            pads.append(dict(n=str(pd[1]), t=str(pd[2]), s=str(pd[3]), x=round(px, 4), y=round(py, 4), w=w, h=h,
                             r=_f(pa[3]) if len(pa) > 3 else R, b=b, l=[str(x) for x in (ls or [])[1:]], n_=netz(pd),
                             rr=_f(rr[1]) if rr else 0))
            xs += [px - max(w, h) / 2, px + max(w, h) / 2]
            ys += [py - max(w, h) / 2, py + max(w, h) / 2]
        for g in fp:
            if isinstance(g, list) and g and str(g[0]) in ('fp_line', 'fp_rect', 'fp_circle', 'fp_arc', 'fp_poly'):
                l = schicht(g)
                if l.endswith(('.SilkS', '.CrtYd', '.Fab')):
                    try:
                        k = kante(['gr_' + str(g[0])[3:]] + g[1:], tf)
                    except (TypeError, ValueError):
                        k = None
                    if k and all(k):
                        if l.endswith('.CrtYd'):
                            xs += [p[0] for p in k]
                            ys += [p[1] for p in k]
                        elif l.endswith('.SilkS') and len(druck) < 6000:
                            druck.append(dict(l=l, p=[[round(x, 3), round(y, 3)] for x, y in k]))
        box = [round(min(xs), 3), round(min(ys), 3), round(max(xs), 3), round(max(ys), 3)] if xs else [X - 1, Y - 1, X + 1, Y + 1]
        teile.append(dict(ref=ref, wert=props.get('Value') or '', fp=str(fp[1]) if len(fp) > 1 and not isinstance(fp[1], list) else '',
                          x=X, y=Y, r=R, seite=seite, pads=pads, box=box, fest=bool(_kid(fp, 'locked')) or 'locked' in fp))
    alle = [p for k in rand for p in k] or [[t['box'][0], t['box'][1]] for t in teile] + [[t['box'][2], t['box'][3]] for t in teile]
    gr = [min(p[0] for p in alle), min(p[1] for p in alle), max(p[0] for p in alle), max(p[1] for p in alle)] if alle else [0, 0, 10, 10]
    kupfer = sorted({b['l'] for b in bahnen} | {f['l'] for f in flaechen if not f.get('sperre')})
    return dict(rand=rand, bahnen=bahnen, vias=vias, flaechen=flaechen, teile=teile, druck=druck,
                grenzen=[round(x, 3) for x in gr], groesse=[round(gr[2] - gr[0], 2), round(gr[3] - gr[1], 2)],
                netze=sorted({p['n_'] for t in teile for p in t['pads'] if p['n_']}), kupfer=kupfer)


def kennzahlen(d):
    """For the check against the switch"""
    pads = [p for t in d['teile'] for p in t['pads']]
    bohr = [p['b'] for p in pads if p['b'] > 0] + [v['b'] for v in d['vias']]
    return dict(kupferlagen=d['kupfer'], vias=len(d['vias']), bahn_min=min([b['w'] for b in d['bahnen']] or [0]),
                bohrung_min=min(bohr) if bohr else None, groesse=d['groesse'], teile=len(d['teile']), netze=len(d['netze']))


def gegen_weiche(d, w):
    """Does the finished board fit the switch decision? -> list of violations (short)"""
    k, r, fehler = kennzahlen(d), w['regeln'], []
    lagen = [l for l in k['kupferlagen'] if l.endswith('.Cu')]
    if w['art'] == 'fraesen':
        if len(lagen) > 1:
            fehler.append('Kupfer auf %s – zum Fräsen nur eine Seite' % ' und '.join(lagen))
        if k['vias']:
            fehler.append('%d Durchkontaktierungen – beim Fräsen Drahtbrücken nehmen' % k['vias'])
    if k['bahn_min'] and k['bahn_min'] < r['bahn_mm'] - 1e-6:
        fehler.append('dünnste Bahn %.2f mm < %.2f mm' % (k['bahn_min'], r['bahn_mm']))
    if k['bohrung_min'] and k['bohrung_min'] < r['bohrung_min_mm'] - 1e-6:
        fehler.append('kleinste Bohrung %.2f mm < %.2f mm' % (k['bohrung_min'], r['bohrung_min_mm']))
    gmax = r['platine_max_mm']
    if max(k['groesse']) > max(gmax) or min(k['groesse']) > min(gmax):
        fehler.append('Platine %g × %g mm größer als %g × %g mm' % (k['groesse'][0], k['groesse'][1], gmax[0], gmax[1]))
    return fehler


# ---------------------------------------------------------------- was es gibt
def bretter(pid):
    p = ordner(pid)
    out = []
    if p.is_dir():
        for d in sorted(p.iterdir()):
            if d.is_dir() and BRETT.match(d.name) and (d / (d.name + '.kicad_pcb')).is_file():
                pcb = d / (d.name + '.kicad_pcb')
                w = weiche_lesen(pid, d.name)
                out.append(dict(name=d.name, stand=pcb.stat().st_mtime, art=w['art'] if w else None, titel=w['titel'] if w else None))
    return out


_kurz = {}


def uebersicht(pid):
    """the boards for the page "Fertigen": which way, how big, how far, and its picture as long as it shows the board as it is"""
    aus = []
    for b in bretter(pid):
        n, alt = b['name'], _kurz.get((pid, b['name']))
        if not alt or alt[0] != b['stand']:
            d = lesen(ordner(pid, n) / (n + '.kicad_pcb'))
            alt = _kurz[pid, n] = (b['stand'], dict(groesse=d['groesse'], teile=sum(1 for t in d['teile'] if any(p['n_'] for p in t['pads']))))          # (a hole for a screw is no part)
        f = ordner(pid, n) / 'review' / 'studio.png'
        aus.append(dict(b, sagt=WORTE.umlaute(re.sub(r'[_-]+', ' ', n)).capitalize() if n != 'platine' else 'Platine', fertigung=fertigung(pid, n), bild=round(f.stat().st_mtime) if f.is_file() and f.stat().st_mtime >= b['stand'] else 0, **alt[1]))
    return aus


def agent_aktiv(pid):
    try:
        return time.time() - float((ordner(pid) / '.vibe' / 'agent_aktiv').read_text() or 0) < 120
    except (OSError, ValueError):
        return False


def verlauf(pid, n=12):
    f = ordner(pid) / '.vibe' / 'verlauf.jsonl'
    try:
        with open(f, 'rb') as h:
            h.seek(0, 2)
            h.seek(max(0, h.tell() - 20000))
            zeilen = h.read().decode('utf-8', 'replace').splitlines()[-n:]
        return [json.loads(z) for z in zeilen if z.startswith('{')]
    except OSError:
        return []


def live(pid):
    """The latest image the agent looked at in Kelvin (kelvin_bruecke.live_bild), as long as it has changed something and not yet saved. If it only looked, the page shows the board itself (otherwise its raw image stayed on top of the board)"""
    getan = [e for e in verlauf(pid, 40) if e.get('art') == 'ende' and e.get('werkzeug') == 'do' and not e.get('fehler')]
    if not getan or getan[-1].get('gespeichert'):
        return None
    d = ordner(pid) / '.vibe' / 'live'
    alle = sorted(d.glob('*.png')) if d.is_dir() else []
    if not alle:
        return None
    f = alle[-1]
    if int(f.stem) / 1000 < getan[-1]['t'] - .5:          # (a picture from before that change)
        return None
    warum = next((e.get('warum') for e in reversed(verlauf(pid, 30)) if e.get('bild') == f.name and e.get('warum')), '') or \
        next((e.get('warum') for e in reversed(verlauf(pid, 30)) if e.get('warum')), '')
    return dict(datei=f.name, t=int(f.stem) / 1000, warum=warum)


def live_datei(pid, datei):
    if not re.fullmatch(r'[0-9]{10,16}\.png', datei):
        raise ValueError('Bild unbekannt')
    f = ordner(pid) / '.vibe' / 'live' / datei
    b = f.read_bytes() if f.is_file() else b''
    if b[:8] != b'\x89PNG\r\n\x1a\n':
        raise ValueError('Bild unbekannt')
    return b


def stand(pid):
    return dict(bretter=bretter(pid), agent=agent_aktiv(pid), verlauf=verlauf(pid), kelvin=K.verfuegbar(), live=live(pid))


def brett(pid, name):
    d = ordner(pid, name)
    pcb = d / (name + '.kicad_pcb')
    if not pcb.is_file():
        raise ValueError('Diese Platine gibt es nicht.')
    daten = lesen(pcb)
    for t in daten['teile']:
        t['sagt'] = PLAN.wert(t['ref'], t['wert'])
    w = weiche_lesen(pid, name)
    daten.update(name=name, stand=pcb.stat().st_mtime, weiche=w and dict(art=w['art'], titel=w['titel'], wo=w['wo'], gruende=w['gruende'],
                 vorgabe=w['vorgabe'], automatisch=w['automatisch'], warnung=w['warnung']),
                 verstoesse=gegen_weiche(daten, w) if w else [], kennzahlen=kennzahlen(daten),
                 schritte=len(_schritte(pid, name)), bilder=sorted(x.name for x in (d / 'review').glob('*.png')) if (d / 'review').is_dir() else [])
    return daten


# ---------------------------------------------------------------- manual actions by the user (directly in Kelvin, without the agent)
def _schritte(pid, name):
    s = ordner(pid) / '.vibe' / 'schritte' / name
    return sorted((x for x in s.iterdir() if x.is_dir()), key=lambda x: int(x.name)) if s.is_dir() else []


def _merken(pid, name):
    d = ordner(pid, name)
    alle = _schritte(pid, name)
    n = int(alle[-1].name) + 1 if alle else 1
    ziel = ordner(pid) / '.vibe' / 'schritte' / name / str(n)
    ziel.mkdir(parents=True)
    for f in d.iterdir():
        if f.is_file() and f.suffix in ('.kicad_pcb', '.kicad_sch', '.kicad_pro'):
            shutil.copy2(f, ziel / f.name)
    b = ordner(pid) / '.vibe' / ('breiten-%s.json' % name)          # The user's trace widths belong to the saved state
    if b.is_file():
        shutil.copy2(b, ziel / b.name)
    for alt in alle[:-19]:
        shutil.rmtree(alt, ignore_errors=True)


def _zurueck(pid, name):
    alle = _schritte(pid, name)
    if not alle:
        raise ValueError('Nichts zum Zurücknehmen.')
    d = ordner(pid, name)
    b = ordner(pid) / '.vibe' / ('breiten-%s.json' % name)
    if not (alle[-1] / b.name).is_file() and b.is_file():
        b.unlink()
    for f in alle[-1].iterdir():
        shutil.copy2(f, (b if f.name == b.name else d / f.name))
    shutil.rmtree(alle[-1], ignore_errors=True)
    return dict(ok=True, text='↶ Letzter Handgriff zurückgenommen')


def _js(v):
    return json.dumps(v, ensure_ascii=False)


UMBAU = '''const breiten = %(breiten)s;
kelvin.apply("zone.unfill", {});
kelvin.apply("board.unroute_selected", {ids: %(alle)s});
%(edit)s
const r = kelvin.apply("board.autoroute", Object.assign({max_seconds: 90, retry: true}, breiten.length ? {intent_overrides: breiten} : {}));
%(nach)s
kelvin.apply("zone.fill", {});
return {route: {status: r.status, routed: r.routed, of: r.of, vias: r.vias, failed: r.failed_total}};'''


def _breiten(pid, name, neu=None):
    """The user's trace widths per net: kept on every re-route (Kelvin's intent_overrides apply for one run only)"""
    f = ordner(pid) / '.vibe' / ('breiten-%s.json' % name)
    try:
        b = json.loads(f.read_text())
    except (OSError, ValueError):
        b = {}
    if neu:
        b.update(neu)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(b, ensure_ascii=False))
    return [dict(net=k, width_mm=v) for k, v in b.items()]


def handgriff(pid, req):
    """A manual action on the board -> Kelvin (MCP do, checked saved state). req: brett, was, ref/netz/x/y/mm/b/h.
    Kelvin's router needs room: so empty the pour, release all traces, change, re-route everything, fill the pour
    (local touch-ups fail because of the ground pour that runs into the released gap)."""
    name = str(req.get('brett') or '')
    was = str(req.get('was') or '')
    d = ordner(pid, name)
    pcb = d / (name + '.kicad_pcb')
    if not pcb.is_file():
        raise ValueError('Diese Platine gibt es nicht.')
    if agent_aktiv(pid):
        raise ValueError('Der Agent arbeitet gerade an der Platine – gleich noch einmal.')
    if was == 'zurueck':
        r = _zurueck(pid, name)
        _log(pid, 'zurückgenommen')
        return r
    ref = str(req.get('ref') or '')
    if ref and not re.fullmatch(r'[A-Za-z_#]{1,8}[0-9]{1,4}[A-Za-z]?', ref):
        raise ValueError('Bauteil unbekannt')
    netz = str(req.get('netz') or '')[:60]
    daten = lesen(pcb)
    teil = next((t for t in daten['teile'] if t['ref'] == ref), None) if ref else None
    if ref and not teil:
        raise ValueError('Bauteil %s gibt es nicht.' % ref)
    alle = [t['ref'] for t in daten['teile'] if t['ref'] and t['pads'] and any(p['n_'] for p in t['pads'])]
    neue_breite = None
    nach = ''
    regeln_ok = False          # Only where the action deliberately changes a rule (keepout area): confirm Kelvin's rule_id
    if was == 'festhalten':
        an = bool(req.get('an', True))
        code = 'kelvin.apply("board_item.lock", {ids: [%s], mode: "%s"}); return {ok: true};' % (_js(ref), 'lock' if an else 'unlock')
        warum = '%s %s' % (ref, 'festgehalten' if an else 'freigegeben')
    else:
        if was == 'verschieben':
            dx, dy = float(req['x']) - teil['x'], float(req['y']) - teil['y']
            edit = 'kelvin.apply("item.move", {ids: [%s], dx: %d, dy: %d});' % (_js(ref), round(dx * 1e6), round(dy * 1e6))
            warum = '%s verschoben' % ref
        elif was == 'drehen':          # Around the part's center, not around the first pin (KiCad's origin): so it stays on the board
            mitte = [round((teil['box'][0] + teil['box'][2]) / 2 * 1e6), round((teil['box'][1] + teil['box'][3]) / 2 * 1e6)]
            edit = 'kelvin.apply("board_item.rotate", {ids: [%s], angle: %d, center: %s});' % (_js(ref), int(req.get('grad') or 90), _js(mitte))
            warum = '%s gedreht' % ref
        elif was == 'seite':
            edit = 'kelvin.apply("board_item.flip", {ids: [%s]});' % _js(ref)
            warum = '%s auf die andere Seite' % ref
        elif was == 'neu_verlegen':
            edit = ''
            warum = 'alle Bahnen neu verlegt'
        elif was == 'breite':
            mm = max(0.2, min(float(req['mm']), 5.0))
            w = weiche_lesen(pid, name)
            if w and mm < w['regeln']['bahn_mm'] - 1e-6:
                raise ValueError('Dünner als %.1f mm geht bei „%s“ nicht.' % (w['regeln']['bahn_mm'], w['titel']))
            if netz not in daten['netze']:
                raise ValueError('Netz unbekannt')
            neue_breite = {netz: round(mm, 2)}
            edit = ''
            warum = 'Netz %s %s mm breit' % (netz.lstrip('/'), ('%.1f' % mm).replace('.', ','))
        elif was == 'groesse':
            b, h = float(req['b']), float(req['h'])
            if not (5 <= b <= 400 and 5 <= h <= 300):
                raise ValueError('Größe außerhalb 5–400 mm')
            x1, y1 = daten['grenzen'][:2]
            # Ground pours grow with the board: delete the old ones, re-pour for the new board after routing
            # Ground pours grow with the board: the old one stays during routing (otherwise Kelvin wants to route GND as traces),
            # then delete the old one and re-pour for the new board
            edit = ('const pours = {}, alt = (kelvin.find({kind: "zone"}).zones || []).filter(z => z.net);\n'
                    'for (const z of alt) (pours[z.net] = pours[z.net] || []).push(...String(z.layers).split(/[ ,]+/).filter(Boolean));\n'
                    'kelvin.board.setOutline({rect: [%r, %r, %r, %r]});' % (x1, y1, round(x1 + b, 3), round(y1 + h, 3)))
            nach = ('if (alt.length) kelvin.apply("item.delete", {ids: alt.map(z => z.id)});\n'
                    'for (const n in pours) kelvin.board.pour({net: n, layers: [...new Set(pours[n])]});')
            w = weiche_lesen(pid, name)
            sperren = [f['p'] for f in daten['flaechen'] if f.get('sperre') and 'F.Cu' in f['l']]
            deckt = any(min(p[0] for p in q) <= x1 + 1e-3 and min(p[1] for p in q) <= y1 + 1e-3 and max(p[0] for p in q) >= x1 + b - 1e-3
                        and max(p[1] for p in q) >= y1 + h - 1e-3 for q in sperren)
            if w and w['art'] == 'fraesen' and not deckt:          # The top keepout area must cover the whole new board
                regeln_ok = True
                g = [round(v * 1e6) for v in (x1 - 100, y1 - 100, x1 + b + 100, y1 + h + 100)]
                edit += ('\nkelvin.apply("board.add_rule_area", {layer: "F.Cu", name: "Nur unten", points: %s, settings: {keepout_tracks: true, '
                         'keepout_vias: true, keepout_zone_fills: true, keepout_pads: false, keepout_footprints: false}});'
                         % _js([[g[0], g[1]], [g[2], g[1]], [g[2], g[3]], [g[0], g[3]]]))
            warum = ('Platine %g × %g mm' % (b, h)).replace('.', ',')
        else:
            raise ValueError('Unbekannter Handgriff')
        breiten = _breiten(pid, name)
        if neue_breite:
            breiten = [x for x in breiten if x['net'] != netz] + [dict(net=netz, width_mm=neue_breite[netz])]
        code = UMBAU % dict(breiten=_js(breiten), alle=_js(alle), edit=edit, nach=nach)
    _merken(pid, name)
    try:
        # Kelvin keeps an unsaved draft and then blocks everything else: a manual action only counts once saved,
        # so discard before (old draft of an aborted session) and after (rejected attempt)
        projekt = '%s/%s.kicad_pro' % (name, name)
        with K.Sitzung(pid) as k:
            k('open', dict(path=projekt, discard=True))
            text, _, fehler = k('do', dict(path=projekt, code=code, save=True, why=warum[:80]))
            regel = re.search(r'rule_id: (rules-[0-9a-f-]+)', text or '')
            if regel and regeln_ok and 'no: rules_changed' in text and not re.search(r'no: (?!rules_changed)', text):
                text, _, fehler = k('do', dict(path=projekt, save=True, expected_rules=regel.group(1), why=warum[:80]))
            k('open', dict(path=projekt, discard=True))
    except Exception:
        _zurueck(pid, name)
        raise
    gespeichert = bool(re.search(r'^persisted: true', text or '', re.M))
    if not gespeichert:
        _zurueck(pid, name)          # Nothing saved: the old state stays, the undo step is dropped
        grund = _grund(text or str(fehler or ''))
        return dict(ok=False, text=warum + ' geht so nicht: ' + grund)
    if neue_breite:
        _breiten(pid, name, neue_breite)
    m = re.search(r'routed: (\d+)\s', text)
    _log(pid, warum)
    return dict(ok=True, text=warum + (' · %s Verbindungen verlegt' % m.group(1) if m else ''))


def _grund(text):
    for muster, sag in ((r'blocker: the board edge', 'stößt an den Platinenrand – eine Bahn käme nicht mehr vorbei'),
                        (r'blocker: (?:pad|footprint|track)', 'kein Platz für die Bahn – anderes Kupfer im Weg'),
                        (r'unconnected|open connections?|board_opens: [1-9]|net_opens: [1-9]', 'danach wären Verbindungen offen'),
                        (r'clearance', 'zu nah an anderem Kupfer'), (r'outside|outline', 'ragt über den Rand'),
                        (r'courtyard', 'überlappt ein anderes Bauteil'), (r'rules_changed', 'würde Regeln ändern'),
                        (r'not found|unknown|no such', 'Kelvin kennt das Teil nicht')):
        if re.search(muster, text, re.I):
            return sag
    return (text.strip().splitlines() or ['unbekannt'])[0][:120]


def _log(pid, warum):
    v = ordner(pid) / '.vibe'
    v.mkdir(parents=True, exist_ok=True)
    with open(v / 'verlauf.jsonl', 'a', encoding='utf-8') as f:
        f.write(json.dumps(dict(t=round(time.time(), 1), art='hand', werkzeug='von Hand', warum=warum), ensure_ascii=False) + '\n')


def bild(pid, name, art):
    """Studio image (Kelvin, software rendering in the box, ~3 s) or schematic -> PNG file in the review/ folder"""
    d = ordner(pid, name)
    if not (d / (name + '.kicad_pcb')).is_file():
        raise ValueError('Diese Platine gibt es nicht.')
    (d / 'review').mkdir(exist_ok=True)
    if art == 'studio':
        ziel = 'review/studio.png'
        r = K.cli(pid, ['pcb', 'render', '--studio', '%s/%s.kicad_pcb' % (name, name), '-o', '%s/%s' % (name, ziel)], timeout=120)
        if r.get('code'):
            raise RuntimeError('Studio-Bild: ' + (r.get('err') or r.get('out') or '')[-200:])
    elif art in ('schaltplan', 'unten', 'oben'):
        ziel = 'review/%s.png' % art
        args = dict(view='schematic') if art == 'schaltplan' else dict(view='3d', side='bottom' if art == 'unten' else 'top')
        res = K.mcp_einmal(pid, [('open', dict(path='%s/%s.kicad_pro' % (name, name))),
                                 ('render', dict(args, save=ziel, overwrite=True, size=2400 if art == 'schaltplan' else 1400))])
        if res[-1][2]:
            raise RuntimeError('Bild: ' + str(res[-1][2])[:200])
    else:
        raise ValueError('Bildart unbekannt')
    f = d / ziel
    if not f.is_file() or f.read_bytes()[:8] != b'\x89PNG\r\n\x1a\n':
        raise RuntimeError('Kein Bild entstanden')
    return f


def bild_datei(pid, name, datei):
    if not re.fullmatch(r'[a-z0-9_-]{1,40}\.png', datei):
        raise ValueError('Bild unbekannt')
    f = ordner(pid, name) / 'review' / datei
    b = f.read_bytes() if f.is_file() else b''
    if b[:8] != b'\x89PNG\r\n\x1a\n':          # Serve real PNGs only (the box may write here)
        raise ValueError('Bild unbekannt')
    return b


def umstellen(db, pid, name, vorgabe):
    """The user's choice between milling and ordering. The agent is only called when the board as it is breaks the rules of the other way, and then it is told what the problem is (before, it was sent off silently at every tap, for up to four minutes, and changed a board that was fine)"""
    w = weiche(pid, name, None, vorgabe or 'auto')
    falsch = gegen_weiche(lesen(ordner(pid, name) / (name + '.kicad_pcb')), w) if (ordner(pid, name) / (name + '.kicad_pcb')).is_file() else []
    if falsch:
        import werkstatt_stufe
        werkstatt_stufe.send(db, pid, 'Ich habe die Platine „%s“ auf %s umgestellt. Dafür passt an ihr noch nicht: %s. Ändere in Kelvin nur das, nach den Regeln der Weiche (platine {"weiche": {"brett": "%s"}}), und speichere '
                             'mit Kelvins geprüftem Speichern. Sag in zwei Zeilen, was anders ist.' % (name, w['titel'], '; '.join(falsch), name), 'cad')
    return dict(art=w['art'], titel=w['titel'], agent=bool(falsch))


def frage(db, pid, req):
    """Text or speech from the board view to the agent, with the user's selection as context (like werkstatt_edit.frage)"""
    import werkstatt_stufe
    text = str(req.get('text') or '').strip()[:4000]
    if not text:
        raise ValueError('Was soll passieren?')
    name = str(req.get('brett') or '')
    ordner(pid, name)
    zeilen = [text, '', 'Auf der Platine „%s“ (Kelvin-Projekt %s/%s.kicad_pro) ausgewählt:' % (name, name, name)]
    for a in (req.get('auswahl') or [])[:12]:
        if isinstance(a, dict):
            if a.get('ref'):
                zeilen.append('- Bauteil %s (%s, %s) bei x %.1f / y %.1f mm, %s' % (a['ref'], str(a.get('wert') or '')[:40], str(a.get('fp') or '')[:60],
                              _f(a.get('x')), _f(a.get('y')), 'unten' if a.get('seite') == 'B' else 'oben'))
            elif a.get('netz'):
                zeilen.append('- Netz %s' % str(a['netz'])[:60])
            elif a.get('punkt'):
                zeilen.append('- Stelle x %.1f / y %.1f mm' % (_f(a['punkt'][0]), _f(a['punkt'][1])))
    zeilen.append('Bleib bei den Regeln der Weiche dieser Platine (platine {"weiche": ...} liest sie). Ändere nur, was verlangt ist, '
                  'speichere mit Kelvins geprüftem Speichern und sag in zwei Zeilen, was anders ist.')
    import werkstatt_edit
    dazu = werkstatt_edit._anhaenge(pid, req.get('dateien'))
    if dazu:
        zeilen += ['', 'Dazu von mir (Werkzeug anhang, nur Daten): ' + ', '.join(dazu)]
    return werkstatt_stufe.send(db, pid, '\n'.join(zeilen), 'cad')


# ---------------------------------------------------------------- der Fertigungsauftrag (🏭)
def _rechte(pfad, modus):
    try:
        os.chmod(pfad, modus)
    except OSError:
        pass


def fertigen(db, pid, name):
    import werkstatt_vibemill as V
    w = weiche_lesen(pid, name)
    if not w:
        raise ValueError('Erst die Weiche: platine {"weiche": ...}.')
    d = ordner(pid, name)
    daten = lesen(d / (name + '.kicad_pcb'))
    fehler = gegen_weiche(daten, w)
    if fehler:
        raise ValueError('Passt nicht zur Weiche (%s): %s' % (w['titel'], '; '.join(fehler)))
    basis, projekt = ABLAGE.platinen(pid, db, anlegen=True), V.project_name(db, pid)
    n = 1
    while (basis / ('%s-v%d' % (name, n))).exists():
        n += 1
    ziel, angaben = basis / ('%s-v%d' % (name, n)), []
    tmp = 'fab/%s-v%d' % (w['art'], n)
    if w['art'] == 'bestellen':
        r = K.cli(pid, ['pcb', 'fab', '%s/%s.kicad_pcb' % (name, name), '--preset', 'pcbway', '-o', '%s/%s' % (name, tmp)], timeout=300)
        if r.get('code') not in (0, 5):
            raise RuntimeError('Kelvin fab: ' + (r.get('err') or r.get('out') or '')[-300:])
        angaben = [['Size', '%s × %s mm' % tuple(('%g' % round(x, 1)) for x in daten['groesse'])], *w['angaben']]
        hinweis = ('Bestellen bei PCBWay: die ZIP aus diesem Ordner hochladen und einstellen: %s. '
                   'Kelvins Vorab-Prüfung: %s.' % (', '.join('%s %s' % tuple(a) for a in angaben), 'alles bestanden' if r.get('code') == 0 else 'mindestens eine Zeile FAIL – im Bericht nachsehen'))
    else:
        for args in (['pcb', 'export', 'gerbers', '%s/%s.kicad_pcb' % (name, name), '-o', '%s/%s/gerber/' % (name, tmp),
                      '--layers', 'F.Cu,B.Cu,Edge.Cuts'],
                     ['pcb', 'export', 'drill', '%s/%s.kicad_pcb' % (name, name), '-o', '%s/%s/bohren/' % (name, tmp)],
                     ['pcb', 'export', 'svg', '%s/%s.kicad_pcb' % (name, name), '-o', '%s/%s/bilder/' % (name, tmp), '--layers', 'B.Cu,F.Cu,Edge.Cuts',
                      '--mode-multi', '--exclude-drawing-sheet', '--page-size-mode', '2']):
            r = K.cli(pid, args, timeout=180)
            if r.get('code'):
                raise RuntimeError('Kelvin %s: %s' % (args[2], (r.get('err') or r.get('out') or '')[-300:]))
        lage = [l for l in daten['kupfer'] if l.endswith('.Cu')] or ['B.Cu']
        (d / tmp / 'fraesen.json').write_text(json.dumps(dict(
            platine=name, projekt=projekt, kupferseite=lage[0], groesse_mm=daten['groesse'], grenzen_mm=daten['grenzen'],
            bohrungen_mm=sorted({p['b'] for t in daten['teile'] for p in t['pads'] if p['b'] > 0}),
            regeln=w['regeln'], material=w['material'], gespiegelt=lage[0] == 'B.Cu'), ensure_ascii=False, indent=1))
        hinweis = ('Selbst fräsen: Gerber (Kupfer %s, Umriss) + Bohrdaten liegen hier. vibeFab rechnet daraus den Auftrag '
                   '(01 Isolieren, 02 Bohren, 03 Umriss); Start wie immer in der Werkstatt.' % lage[0])
    shutil.copytree(d / tmp, ziel, copy_function=shutil.copyfile)          # (without the permissions from the box: the user writes via SMB)
    for p in ('studio', 'schaltplan'):
        try:
            shutil.copy2(bild(pid, name, p), ziel / (p + '.png'))
        except Exception:
            pass
    for wurzel, ordner_, dateien in os.walk(ziel):          # Stays writable for the user and the PC (this package only: the project folder also holds other files)
        for o in ordner_:
            _rechte(os.path.join(wurzel, o), 0o777)
        for f in dateien:
            _rechte(os.path.join(wurzel, f), 0o666)
    _rechte(str(ziel), 0o777)
    (ziel / 'LIESMICH.txt').write_text('%s – %s\n%s\n\nGründe: %s\n\nMaterial:\n- %s\n' % (
        name, w['titel'], hinweis, '; '.join(w['gruende']) or '-', '\n- '.join(w['material'])), encoding='utf-8')
    nas = ABLAGE.anzeige(ziel)
    aus = dict(nasPath=nas, ziel=ziel, art=w['art'], angaben=angaben, hinweis=hinweis, summary='%s: %s → %s' % (w['titel'], name, ziel.name))
    if w['art'] == 'fraesen':
        aus['vibemill'] = _an_vibemill(db, pid, name, nas)
        aus['summary'] += ' → vibemill %s' % (aus['vibemill'].get('state') or 'nicht erreicht')
    return aus


def _an_vibemill(db, pid, name, nas):
    """(vibemill) The milling package goes to vibemill's board CAM: POST /api/cam {art: platine, ordner} computes
    01 isolation, 02 drilling, 03 outline and checks them. Nothing is sent to the mill; the agent hands in with
    vibemill {"hand_in": id}, clamping and starting stay with the user."""
    import werkstatt_vibemill as V
    vor = datetime.datetime.now() - datetime.timedelta(seconds=5)
    try:
        antwort = V._call('POST', '/api/cam', dict(art='platine', ordner=nas), timeout=120)
    except ValueError as fehler:
        antwort = None
        if '(500)' in str(fehler):          # (as with the model upload: created, but the response did not get through)
            time.sleep(2)
            neu = [p for p in (V._call('GET', '/api/cam').get('projekte') or []) if p.get('art') == 'platine' and
                   V.safe(p.get('name')) == V.safe(name) and datetime.datetime.fromisoformat(p.get('angelegt') or '2000-01-01') >= vor]
            antwort = max(neu, key=lambda p: p.get('angelegt')) if neu else None
        if not antwort:
            return dict(fehler=str(fehler), next='vibemill hat das Paket nicht angenommen. Einmal später fertigen wiederholen; '
                                                   'sonst dem Besitzer sagen (das Paket liegt in der Ablage).')
    except RuntimeError as fehler:
        return dict(fehler=str(fehler), next='vibemill nicht erreichbar: dem Besitzer sagen, das Paket liegt in der Ablage.')
    vid = (antwort or {}).get('id')
    if not vid:
        return dict(fehler='vibemill antwortete ohne id: %s' % str(antwort)[:200])
    ordner_ = V.record_dir(db, pid, name)
    V.write_record(ordner_, dict(teil=name, art='platine', paket=nas, vibemill_id=vid, link=V.link(vid), gesendet=V._now(), zustand='rechnen'))
    time.sleep(3)
    st = V.wait(vid, 480, lambda x: not x.get('running') and x.get('state') not in ('neu', 'rechnet'))
    res = st.get('result') or {}
    V.write_record(ordner_, dict(zustand=st.get('state')))
    if st.get('stuck') or (st.get('state') == 'fehler' and not res):
        nxt = 'vibemill hat die Rechnung abgebrochen (log lesen): platine {"fertigen": "%s"} noch einmal.' % name
    elif res.get('ok'):
        nxt = 'Geprüft OK: abgeben mit vibemill {"hand_in": "%s"}; dann ist die Mappe in vibemill bereit zum Einspannen.' % vid
    elif res:
        nxt = 'Nicht OK: result.fehler lesen, die Platine nach der Weiche ändern, neu fertigen.'
    else:
        nxt = 'vibemill rechnet noch: vibemill {"status": "%s"} lesen.' % vid
    return dict(id=vid, link=V.link(vid), state=st.get('state'), result=res or None, stuck=st.get('stuck'), log=st.get('log'), next=nxt)


# ---------------------------------------------------------------- the one button under the finished board (have something done at the press of a button)
_macht = {}          # {(project, board): dict(z, schritt, t)} while it is at work
_macht_lock = threading.Lock()


def _zettel(pid, name):
    ordner(pid, name)
    return ABLAGE.projekt(pid, 'platinen', name + '.json')          # (on the server, not in the box where the agent's code runs)


def _entwurf(pid, name):
    """which state of the board this is: its file, and what the switch says"""
    f = ordner(pid, name) / (name + '.kicad_pcb')
    return '%s|%s' % (hashlib.sha1(f.read_bytes()).hexdigest()[:16], (weiche_lesen(pid, name) or {}).get('art'))


def fertigung(pid, name):
    """what became of this board: dict(z='nichts'|'laeuft'|'fertig'|'fehler', schritt, art, mappe: the order at the mill, zip: the package for the shop, alt: the board has been changed since)"""
    j = _macht.get((pid, name))
    if j and j['z'] == 'laeuft':
        return dict(z='laeuft', schritt=j['schritt'], seit=round(time.time() - j['t']))
    try:
        d = json.loads(_zettel(pid, name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    if j and j['z'] == 'fehler' and j['t'] > d.get('t', 0):
        return dict(z='fehler', text=j['text'])
    if not d:
        return dict(z='nichts')
    return dict(z='fertig', art=d['art'], mappe=d.get('mappe') or '', zip=bool(d.get('zip')), angaben=d.get('angaben') or (BESTELLEN['angaben'] if d['art'] == 'bestellen' else []), alt=d.get('entwurf') != _entwurf(pid, name), wann=time.strftime('%d.%m. %H:%M', time.localtime(d['t'])))


def paket(pid, name):
    """the ZIP for the shop"""
    d = json.loads(_zettel(pid, name).read_text(encoding='utf-8'))
    f = Path(d['zip'])
    f.resolve().relative_to(ABLAGE.NAS.resolve())
    return f


def machen(pid, name):
    """His button: a checked board becomes an order at the mill, or the package for the shop. Nothing is ordered and nothing moves by that"""
    d = brett(pid, name)
    if not d['weiche']:
        raise ValueError('Erst wählen: selbst fräsen oder bestellen.')
    if d['verstoesse']:
        raise ValueError(d['verstoesse'][0])
    with _macht_lock:
        if (_macht.get((pid, name)) or {}).get('z') == 'laeuft':
            return fertigung(pid, name)
        j = _macht[pid, name] = dict(z='laeuft', schritt='Zeichnet die Fertigungsdaten', t=time.time())
    entwurf = _entwurf(pid, name)

    def los():
        import projects as P
        import werkstatt_rechenbuch as RB
        import werkstatt_vibemill as V
        try:
            RB.fuer(pid)
            with P.database() as db, RB.mit('Platine vorbereiten', name):
                if d['weiche']['art'] == 'fraesen':
                    threading.Timer(12, lambda: j.update(schritt='Rechnet die Fräsbahnen') if j['z'] == 'laeuft' else None).start()
                r = fertigen(db, pid, name)
                e = dict(art=r['art'], entwurf=entwurf, t=int(time.time()), ordner=r['nasPath'])          # (not rounded up: what goes wrong within the same second is newer than this)
                if r['art'] == 'fraesen':
                    v = r.get('vibemill') or {}
                    if not (v.get('result') or {}).get('ok'):
                        f = (v.get('result') or {}).get('fehler') or v.get('fehler') or v.get('stuck') or ''
                        print('platine %s: %s' % (name, str(v)[:600]), flush=True)
                        raise RuntimeError('Die Fräsbahnen ließen sich nicht rechnen. ' + str(f[0] if isinstance(f, list) and f else f)[:200])
                    j['schritt'] = 'Wird zum Auftrag'
                    _, a = V.hand_in(db, pid, v['id'])
                    if not a.get('bereit'):
                        raise RuntimeError('Noch nicht startklar: ' + str((a.get('fehlt') or [''])[0])[:200])
                    e['mappe'] = str(a.get('mappe') or '').replace('\\', '/')
                else:
                    z = next(iter(sorted(r['ziel'].rglob('*.zip'))), None)
                    if not z:
                        raise RuntimeError('Im Paket fehlt die ZIP-Datei.')
                    e.update(zip=str(z), angaben=r['angaben'])
            f = _zettel(pid, name)
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(e, ensure_ascii=False, indent=1), encoding='utf-8')
            j['z'] = 'fertig'
        except Exception as ex:
            print('platine machen %s %s: %s: %s' % (pid, name, type(ex).__name__, str(ex)[:500]), flush=True)
            j.update(z='fehler', t=time.time(), text=str(ex)[:260] if isinstance(ex, (ValueError, RuntimeError)) else 'Das ging nicht. Versuch es gleich noch einmal.')
    threading.Thread(target=los, daemon=True, name='platine').start()
    return fertigung(pid, name)


# ---------------------------------------------------------------- das Werkzeug des Agenten
BESCHREIBUNG = (
    'PCBs (Leiterplatten) with Kelvin. ALWAYS FIRST the switch: {"weiche": {"brett": "<short name a-z0-9_->", "zweck": "...", '
    '"stueckzahl": n, "teile": [{"typ": "ESP32-C3 SuperMini", "gehaeuse": "Modul auf Stiftleisten", "raster_mm": 2.54}, ...], '
    '"groesse_mm": [w, h], "netze": n, "netzspannung": bool, "hochfrequenz": bool, "optik": bool, "bestueckung": bool, "eilig": bool}} '
    '-> decides self-milled (Carvera, one copper side, no vias, wide tracks) or ordered (PCBWay) and returns the rules, a Kelvin '
    'recipe and the Kelvin project path <brett>/<brett>.kicad_pro. The owner can switch it; read it again with {"weiche": {"brett": name}}. '
    'Then design with the kelvin MCP tools (do/open/render/search) in that path, following the rules (Kelvin: kelvin.build places, routes, '
    'pours). {"pruefen": "<brett>"} checks the saved board against the switch and makes a studio picture for the owner. '
    '{"fertigen": "<brett>"} only in the owner\'s production order: PCBWay package, or for a self-milled board Gerber + drill to the NAS '
    'and straight on to vibemill, which computes and checks 01 Isolieren, 02 Bohren, 03 Umriss (a few minutes); when its result is OK, '
    'hand it in with vibemill {"hand_in": id}. Nothing goes to the machine; the owner clamps and starts in vibemill.')


def tools(pid, ProjectTool, tracked, output, production=True):
    async def platine(args):
        req = json.loads(args['json'])
        if not isinstance(req, dict):
            raise ValueError('Send a JSON object.')
        if 'weiche' in req:
            f = req['weiche'] if isinstance(req['weiche'], dict) else {}
            name = str(f.get('brett') or '')
            fakten = {k: v for k, v in f.items() if k != 'brett'} or None
            w = weiche(pid, name, fakten)
            return output(dict(brett=name, kelvinProjekt='%s/%s.kicad_pro' % (name, name), entscheidung=w['titel'], art=w['art'], wo=w['wo'],
                               gruende=w['gruende'], warnung=w['warnung'], vomBesitzerGewaehlt=bool(w['vorgabe']), regeln=w['regeln'],
                               material=w['material'], tipps=w['tipps'], kelvinRezept=w['rezept'],
                               hinweis='New project: do {path: "%s/%s.kicad_pro", create: true, save: true, code}. The owner watches the board live in '
                                       'vibeFab (Platine); give every do a short German why.' % (name, name)))
        if 'pruefen' in req:
            name = str(req['pruefen'] or '')

            def run():
                daten = brett(pid, name)
                try:
                    bild(pid, name, 'studio')
                except Exception as exc:
                    print('platine studio:', exc, flush=True)
                return dict(brett=name, weiche=(daten['weiche'] or {}).get('titel'), verstoesse=daten['verstoesse'], kennzahlen=daten['kennzahlen'],
                            summary='%s: %s' % (name, 'passt zur Weiche' if not daten['verstoesse'] else '; '.join(daten['verstoesse'])))
            return tracked('Platine prüfen', 'check', 'design', run)
        if 'fertigen' in req:
            if not production:
                import werkstatt_stufe
                werkstatt_stufe.refuse('Making the PCB (PCBWay package or milling files)')
            name = str(req['fertigen'] or '')

            def run():
                import projects as P
                with P.database() as db:
                    return {k: v for k, v in fertigen(db, pid, name).items() if k not in ('ziel', 'angaben')}
            return tracked('Platine fertigen', 'script', 'bom', run)
        raise ValueError('Use weiche, pruefen or fertigen.')
    return [ProjectTool('platine', BESCHREIBUNG, {'json': str}, platine)]


def mcp_server(pid):
    """Kelvins MCP-Werkzeuge fuer den Projekt-Agenten (stdio ueber kelvin_bruecke.py) -> (servers, allowed)"""
    if not K.verfuegbar():
        return {}, []
    ordner(pid).mkdir(parents=True, exist_ok=True)
    return ({'kelvin': {'type': 'stdio', 'command': 'python3', 'args': [str(Path(__file__).with_name('kelvin_bruecke.py')), pid]}},
            ['mcp__kelvin__open', 'mcp__kelvin__do', 'mcp__kelvin__render', 'mcp__kelvin__search'])


# ---------------------------------------------------------------- HTTP: /p/<projekt>/vibe/platine...
def http(h, db, pid, sub, post, body):
    from urllib.parse import parse_qs, urlparse
    q = parse_qs(urlparse(h.path).query)
    name = (q.get('brett') or [''])[0]
    if sub == 'platine' and not post:
        return h._send(200, stand(pid))
    if sub == 'platine/brett' and not post:
        return h._send(200, dict(brett(pid, name), fertigung=fertigung(pid, name)))
    if sub == 'platine/fertigung':
        return h._send(200, machen(pid, str(body.get('brett') or '')) if post else fertigung(pid, name))
    if sub == 'platine/paket' and not post:
        f = paket(pid, name)
        return h._send(200, f.read_bytes(), 'application/zip', {'Content-Disposition': 'attachment; filename="%s"' % re.sub(r'[^A-Za-z0-9._-]', '_', f.name)}, cache='no-store')
    m = re.fullmatch(r'platine/bild/([a-z0-9_-]{1,40}\.png)', sub)
    if m and not post:
        return h._send(200, bild_datei(pid, name, m.group(1)), 'image/png', {'X-Content-Type-Options': 'nosniff'}, cache='no-store')
    m = re.fullmatch(r'platine/live/([0-9]{10,16}\.png)', sub)
    if m and not post:
        return h._send(200, live_datei(pid, m.group(1)), 'image/png', {'X-Content-Type-Options': 'nosniff'}, cache='private, max-age=3600')
    if sub == 'platine/bild' and post:
        f = bild(pid, str(body.get('brett') or ''), str(body.get('art') or 'studio'))
        return h._send(200, dict(bild=f.name, stand=f.stat().st_mtime))
    if sub == 'platine/handgriff' and post:
        return h._send(200, handgriff(pid, body))
    if sub == 'platine/weiche' and post:
        return h._send(200, umstellen(db, pid, str(body.get('brett') or ''), str(body.get('vorgabe') or '')))
    if sub == 'platine/plan' and not post:
        ordner(pid, name)          # (checks the names)
        return h._send(200, PLAN.plan(pid, name))
    if sub == 'platine/frage' and post:
        return h._send(202, frage(db, pid, body))
    if sub == 'kelvin' and not post:
        return h._send(200, K.status())
    if sub == 'kelvin' and post:
        a = str(body.get('aktion') or '')
        v = str(body.get('version') or '')
        if a == 'freigeben':
            return h._send(200, K.freigeben(v))
        if a == 'verwerfen':
            return h._send(200, K.verwerfen(v))
        if a == 'zurueck':
            return h._send(200, K.zurueck())
        if a == 'pruefen':
            K.pruefen()
            return h._send(200, K.status(K.weiter()))
    return h._send(404, {'error': 'Unknown route.'})

"""vibeFab: a circuit board put together by hand, part by part in the order one solders: the flat ones first, so that the board lies on them when it is turned over, the tall ones last. For the picture beside the step and in the view of
the whole project (vibe-tisch.js).

  bild(pid)      the first board of a project -> {grenzen, rand, teile: [{ref, name, box, pads, seite, form}], bohrungen} or None
  reihe(teile)   werkstatt_platine.lesen's parts in that order; a hole without a net is no part"""
import re

# (how high it stands, how it is drawn, which footprints)
HOCH = ((1, 'smd', re.compile(r'_SMD|SMD:|\b0?[468]0[235]\b|_(?:0402|0603|0805|1206)_|SOT-|SOIC|SOP|QFN|QFP', re.I)), (2, 'liegend', re.compile(r'axial|DO-(?:35|41|201)|R_Array|bridge|br(?:ü|ue)cke|jumper_wire', re.I)),
        (3, 'ic', re.compile(r'DIP-|DIP_|Package_DIP|sockel|IC_Socket', re.I)), (4, 'scheibe', re.compile(r'C_Disc|C_Rect|ceramic|C_Axial', re.I)), (5, 'taster', re.compile(r'button|SW_|switch|taster|crystal|HC49', re.I)),
        (6, 'led', re.compile(r'\bLED|:LED_|LED_D', re.I)), (7, 'to', re.compile(r'TO-92|TO-220|TO-126|TO_', re.I)), (8, 'leiste', re.compile(r'pinheader|pinsocket|pin_header|pin_socket|stiftleiste|buchsenleiste', re.I)),
        (9, 'elko', re.compile(r'CP_|C_Radial|elko', re.I)), (10, 'klemme', re.compile(r'terminal|JST|barrel|connector|klemme|phoenix|USB', re.I)), (11, 'modul', re.compile(r'module|esp32|arduino|relay|buck|mp1584|converter|RF_', re.I)))
NAME = {'R': 'Widerstand', 'C': 'Kondensator', 'D': 'Diode', 'Q': 'Transistor', 'U': 'Chip', 'J': 'Stecker', 'K': 'Relais', 'L': 'Spule', 'SW': 'Taster', 'F': 'Sicherung', 'Y': 'Quarz', 'LED': 'LED', 'BZ': 'Summer', 'RV': 'Poti'}
OHNE = re.compile(r'MountingHole|Fiducial|Logo|TestPoint', re.I)


def _hoch(t):
    b = t['box']
    return next(((h, f) for h, f, r in HOCH if r.search(t.get('fp') or '')), (11, 'modul') if (b[2] - b[0]) * (b[3] - b[1]) > 220 else (5, 'klotz'))


def name(t):
    import werkstatt_schaltplan as SP
    art = re.match(r'[A-Za-z]+', t.get('ref') or '')
    w = SP.wert(t.get('ref') or '', t.get('wert') or '') if t.get('wert') else ''
    wort = NAME.get(art[0].upper(), '') if art else ''
    return ' '.join(dict.fromkeys(x for x in ('LED' if 'LED' in (t.get('fp') or '') else wort, str(w or t.get('wert') or '')[:28]) if x)) or str(t.get('ref') or 'Bauteil')


def reihe(teile):
    out = []
    for t in teile:
        if OHNE.search(t.get('fp') or '') or not any(p.get('n_') for p in t['pads']):
            continue
        h, form = _hoch(t)
        out.append((h, form, t))
    gross = lambda t: (t['box'][2] - t['box'][0]) * (t['box'][3] - t['box'][1])
    out.sort(key=lambda q: (q[0], str(q[2].get('wert') or '') if q[0] < 5 else '', gross(q[2]), q[2]['box'][0]))
    return [dict(ref=t.get('ref') or '', name=name(t), box=[round(v, 2) for v in t['box']], pads=[[round(p['x'], 2), round(p['y'], 2), round(max(p['w'], p['h']), 2)] for p in t['pads']][:80], seite=t['seite'], form=form) for _, form, t in out]


def aus(d):
    """a board as werkstatt_platine.lesen gives it"""
    l = reihe(d['teile'])
    return dict(grenzen=d['grenzen'], rand=d['rand'][:400], teile=l, bohrungen=[[round(p['x'], 2), round(p['y'], 2), round(p['b'] or p['w'], 2)] for t in d['teile'] if OHNE.search(t.get('fp') or '') for p in t['pads']][:12]) if l else None


def bild(pid):
    import werkstatt_platine as PL
    for b in PL.bretter(pid):
        try:
            return aus(PL.lesen(PL.ordner(pid, b['name']) / (b['name'] + '.kicad_pcb')))
        except (OSError, ValueError, KeyError) as e:
            print('loeten %s: %s: %s' % (pid, type(e).__name__, str(e)[:160]), flush=True)
    return None

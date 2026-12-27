"""Sliders for exactly what just changed: after a fillet, a chamfer, a pulled-out face or any other change, the 3D view shows one slider per number of the features that changed in the newest revision (a fillet's radius, a pad's height, a script's named parameters), and nothing else. Moving one saves a parameter edit as a new revision."""
import re

import cad_history as cad
import projects as P
import project_rules
import werkstatt_worte as WORTE

NAMES = {'chamfer': ('Fase', {'size': 'Breite'}), 'fillet': ('Rundung', {'size': 'Radius'}),
         'pad': ('Aufsatz', {'height': 'Höhe'}), 'pocket': ('Vertiefung', {'depth': 'Tiefe'}),
         'hole': ('Bohrung', {'diameter': 'Ø', 'depth': 'Tiefe', 'x': 'x', 'y': 'y'}),
         'boss': ('Zapfen', {'diameter': 'Ø', 'height': 'Höhe', 'x': 'x', 'y': 'y'}),
         'counterbore': ('Senkung', {'diameter': 'Ø', 'depth': 'Tiefe'}), 'countersink': ('Kegelsenkung', {'diameter': 'Ø', 'depth': 'Tiefe'}),
         'shell': ('Schale', {'thickness': 'Wand'}), 'linear_pattern': ('Reihe', {'count': 'Anzahl', 'spacing': 'Abstand'}),
         'circular_pattern': ('Kreis', {'count': 'Anzahl', 'angle': 'Winkel'}),
         'block': ('Block', {'width': 'Breite', 'depth': 'Tiefe', 'height': 'Höhe'}),
         'cylinder': ('Zylinder', {'diameter': 'Ø', 'height': 'Höhe'}), 'revolve': ('Drehteil', {'angle': 'Winkel'}),
         'combine': ('Form', {'width': 'Breite', 'depth': 'Tiefe', 'height': 'Höhe', 'diameter': 'Ø', 'topDiameter': 'Ø oben'}),
         'sweep': ('Strang', {'diameter': 'Ø', 'innerDiameter': 'Ø innen', 'bendRadius': 'Biegeradius'}),
         'profile': ('Profil', {'height': 'Höhe'}), 'script': ('Form', {})}
MAX = 6


def _number(v):
    return type(v) in (int, float)


def _label(kind, name):
    known = NAMES.get(kind, ('', {}))[1].get(name)
    if known:
        return known
    short = {'r': 'Radius', 're': 'Radius', 'rk': 'Radius', 'radius': 'Radius', 'fase': 'Fase', 'chamfer': 'Fase', 'd': 'Ø', 'dm': 'Ø'}.get(name.lower())
    if short:
        return short
    return _deutsch(name)


# a script's parameter name as a person would write it: achs_hoehe -> Achshöhe, esp_loch_x -> ESP-Loch x
_MARKEN = {'esp': 'ESP', 'usb': 'USB', 'led': 'LED', 'ipad': 'iPad', 'iec': 'IEC', 'dc': 'DC', 'pcb': 'Platine', 'd': 'Ø', 'dm': 'Ø', 'r': 'Radius', 'h': 'Höhe', 'b': 'Breite', 'l': 'Länge', 't': 'Tiefe'}
_GRUND = ('höhe', 'breite', 'länge', 'tiefe', 'dicke', 'stärke', 'radius', 'winkel', 'abstand', 'durchmesser', 'anzahl', 'weite', 'spiel', 'wand', 'loch', 'bohrung', 'rand',
          'fase', 'kante', 'position', 'teilung', 'mitte', 'überstand', 'versatz', 'spalt', 'nut', 'steg', 'boden', 'deckel', 'tasche', 'kanal', 'zapfen', 'achse', 'maß')


def _deutsch(name):
    out, vor = '', ''
    for w in (WORTE.umlaute(x.lower()) for x in re.sub(r'([a-z])([A-Z])', r'\1_\2', name).split('_') if x):
        if not out:
            out = _MARKEN.get(w) or w[:1].upper() + w[1:]
        elif w in _GRUND and vor not in ('d', 'dm', 'r', 'h', 'b', 'l', 't'):
            out += '-' + w[:1].upper() + w[1:] if vor in _MARKEN else ('s' if vor.endswith(('ung', 'heit', 'keit', 'schaft')) else '') + w
        elif len(w) <= 2:
            out += ' ' + w
        else:
            out += ' ' + (_MARKEN.get(w) or (w[:1].upper() + w[1:] if w in _GRUND else w))
        vor = w
    return out


# counts, yes/no, choices and a range only the script knows (for example in a generator). The script says so itself, in comments that travel with its source; the kernel does not read them, and one that cannot be read counts for its label only:
#   # regler: anzahl_x = Breite | 1..8 | 1 | Felder                         label | from..to | step | unit (the last two may be missing)
#   # regler: lippe = Stapelrand | ja/nein                                  1 or 0
#   # regler: boden = Boden | 0: glatt, 1: Magnete, 2: Magnete und Schrauben
ANGABE = re.compile(r'^[ \t]*#[ \t]*regler:[ \t]*([A-Za-z_]\w{0,63})[ \t]*=[ \t]*(.*?)[ \t]*$', re.M | re.I)


def angaben(quelle):
    """{parameter: {label, and min, max, step, unit | art 'ja' | art 'wahl' with wahl [[number, words]]}} in the order they are written"""
    out, zahl = {}, lambda s: float(s.strip().replace(',', '.'))
    for name, rest in ANGABE.findall(quelle or ''):
        t = [x.strip() for x in rest.split('|')] + ['', '', '']
        a, w = dict(label=t[0][:40]), t[1]
        try:
            if re.fullmatch(r'ja\s*/\s*nein', w, re.I):
                a.update(art='ja')
            elif ':' in w:
                wahl = [q.split(':', 1) for q in re.split(r'[,;]\s*(?=-?\d+(?:[.,]\d+)?\s*:)', w)]
                a.update(art='wahl', wahl=[[int(z) if z.is_integer() else z, x.strip()[:40]] for z, x in ((zahl(k), x) for k, x in wahl)])
            elif '..' in w:
                lo, hi = (zahl(x) for x in w.split('..'))
                step = zahl(t[2]) if t[2] else .1 if re.search(r'\d[.,]\d', w) else 1
                if lo < hi and step > 0:
                    a.update(min=lo, max=hi, step=step, unit=t[3][:12])
        except ValueError:
            pass
        out[name] = a
    return out


def _range(name, v):
    low = name.lower()
    if low in ('count', 'anzahl') or low.startswith(('anzahl', 'n_')) or low.endswith('anzahl'):
        return 1 if low not in ('count',) else 2, max(10, int(v) * 2), 1, ''
    if 'angle' in low or 'winkel' in low:
        return 1, 360, 1, '°'
    if low in ('x', 'y', 'z') or v <= 0 or re.search(r'(^|_)(x|y|z|pos)\d?$|_[xyz][01]$|offset|versatz', low):
        span = max(20.0, abs(v) * 2)          # a position, also negative (cockpit_x0 = -60): around the value
        return round(v - span / 2, 1), round(v + span / 2, 1), 0.5, 'mm'
    hi = max(v * 3, v + 10)
    step = 0.1 if hi <= 30 else 0.5 if hi <= 150 else 1
    return round(max(step, v / 5), 1), round(hi, 1), step, 'mm'


def _changed(prev, part):
    """[(feature, the args to show)]: a new feature all its numbers, a changed one only the numbers that are new or moved"""
    before = {f['id']: f for f in (prev or {}).get('features') or []}
    out = []
    for f in (part.get('features') or [])[:part.get('tip') or 0]:
        old = before.get(f['id'])
        if old == f:
            continue
        args = f.get('args') or {}
        if old is None or old.get('type') != f.get('type') or angaben(f.get('source')):          # (a generator keeps all its sliders together, not only the one just moved)
            out.append((f, list(args)))
            continue
        moved = [k for k, v in args.items() if (old.get('args') or {}).get(k) != v]
        if moved:
            out.append((f, moved))
    return out


def _args(f, fields):
    """[{field, label, value, min, max, step, unit}] of a feature's numbers"""
    args, an = [], angaben(f.get('source'))
    for field in fields:
        v = f['args'][field]
        if field in ('rings', 'top', 'face') or not _number(v) or isinstance(v, bool):
            continue
        lo, hi, step, unit = _range(field, float(v))
        a, mehr = an.get(field) or {}, {}
        if a.get('art'):
            mehr = dict(art=a['art'], wahl=a.get('wahl') or [[1, 'Ja'], [0, 'Nein']])
            lo, hi, step, unit = min(w for w, _ in mehr['wahl']), max(w for w, _ in mehr['wahl']), 1, ''
        elif 'min' in a:
            mehr = dict(fest=[a['min'], a['max']])
            lo, hi, step, unit = min(a['min'], v), max(a['max'], v), a['step'], a['unit']
        args.append(dict(field=field, label=a.get('label') or _label(f['type'], field), value=v, min=lo, max=hi, step=step, unit=unit, **mehr))
    platz = {k: i for i, k in enumerate(an)}
    args.sort(key=lambda a: (platz.get(a['field'], 99), a['field'] in ('x', 'y')))          # (as the script lists them; else sizes first, a position last)
    return args


def _teil(doc, key):
    """all numbers of one part, the newest feature first: the user tapped it and wants to change its sizes by hand"""
    parts = doc.get('parts') or {}
    part = parts.get(key) or {}
    if part.get('instanceOf') in parts:
        key, part = part['instanceOf'], parts[part['instanceOf']]
    if part.get('policy', 'parametric') != 'parametric' or project_rules.role(part) != 'made':
        return []
    items = []
    for f in reversed((part.get('features') or [])[:part.get('tip') or 0]):
        args = _args(f, list(f.get('args') or {}))
        if args:
            items.append(dict(part=key, name=part.get('name') or key, feature=f['id'], kind=f['type'],
                              title=NAMES.get(f['type'], (f['type'], {}))[0] or f['type'], args=args[:MAX * 3]))
    return items[:12]


def sliders(db, pid, teil=None):
    """{head, items: [{part, name, feature, kind, title, args: [{field, label, value, min, max, step, unit}]}]}: what just changed, or
    every number of one part (teil)"""
    head, doc = cad.rev(db, pid)
    out = dict(head=head, items=[])
    if not head:
        return out
    if teil:
        return dict(out, teil=teil, items=_teil(doc, teil))
    history = [r['id'] for r in cad.revisions(db, pid)]
    history.sort(reverse=True)
    newer = doc
    for older_id in history[1:6] + [None]:          # back from the newest revision to the first one with a changed number
        older = cad.rev(db, pid, older_id)[1] if older_id else {'parts': {}}
        for key, part in (newer.get('parts') or {}).items():
            if part.get('instanceOf') or part.get('policy', 'parametric') != 'parametric' or project_rules.role(part) != 'made':
                continue
            for f, fields in _changed(older['parts'].get(key), part):
                args = _args(f, fields)
                if args:
                    out['items'].append(dict(part=key, name=part.get('name') or key, feature=f['id'], kind=f['type'],
                                             title=NAMES.get(f['type'], (f['type'], {}))[0] or f['type'], args=args[:MAX * 3 if angaben(f.get('source')) else MAX]))
        if out['items'] or older_id is None:
            break
        newer = older
    out['items'] = out['items'][:4]
    return out


def save(db, pid, req, actor):
    head = cad.rev(db, pid)[0]
    if req.get('base') not in (None, head):
        raise P.Conflict('Es gibt eine neuere Version. Seite neu laden.')
    value = req.get('value')
    if not _number(value) or isinstance(value, bool):
        raise ValueError('Bitte eine Zahl.')
    passt = lambda items: next((i for i in items if i['part'] == req.get('part') and i['feature'] == req.get('feature')), None)
    item = passt(sliders(db, pid)['items'])
    if not item or not any(a['field'] == req.get('field') for a in item['args']):
        item = passt(sliders(db, pid, str(req.get('part') or ''))['items'])
    arg = item and next((a for a in item['args'] if a['field'] == req.get('field')), None)
    if not arg:
        raise ValueError('Dieses Maß gibt es in der neuesten Version nicht mehr. Seite neu laden.')
    if arg['step'] == 1 and (arg['unit'] == '' or arg.get('fest')):
        value = int(round(value))
    worte = None
    if arg.get('art'):
        worte = next((x for w, x in arg['wahl'] if w == value), None)
        if worte is None:
            raise ValueError('%s: Diese Wahl gibt es nicht.' % arg['label'])
    elif arg.get('fest') and not arg['fest'][0] <= value <= arg['fest'][1]:
        raise ValueError('%s geht von %s bis %s.' % (arg['label'], *(('%g' % x).replace('.', ',') for x in arg['fest'])))
    teil = re.sub(r'\s*\(.*?\)\s*$', '', item['name'])
    label = '%s: %s %s%s' % (teil if len(teil) <= 28 else re.split(r'\s+(?:mit|für|und|aus)\s|,', teil)[0][:40], arg['label'], worte.lower() if worte in ('Ja', 'Nein') else worte or ('%g' % value).replace('.', ','), (' ' + arg['unit']) if arg['unit'] else '')
    payload = dict(base=head, message=label[:170], component=item['part'],
                   edit=dict(kind='parameter', feature=item['feature'], field=arg['field'], value=value))
    revision = cad.commit(db, pid, payload, actor)
    cad.publish_change(db, pid, revision)
    return dict(revision=revision, message=label)

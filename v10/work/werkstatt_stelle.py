"""A job that has run counts only where the part lies now. An order can come in anew with its part at another place in the board: the user pushed it there (werkstatt_verlegen), took an earlier version back
(werkstatt_fassungen), or an agent laid it out again. Its files keep their names, and vibemill goes by the name: 01 to 05 were "done", and the finishing pass of 06 would have gone into solid wood 32 mm beside
the part that was roughed (found in tests, after a base had been cut half beside its board).

  liste(m, jobs, ab)  {file: '' or when it ran where the part lies now, before that} of the jobs whose last run was at another place
  woanders(m, j)      ran this job with the part at another place than it has now? True · False · None: nobody can say (its old file is gone) or it is being looked up
  alles(m)            looks up everything about this order now, however long it takes (before the user's "same board" is believed)

The place is measured in the board's own millimetres, as side A lies. Is it the same file, byte for byte, the page of the order tells where it was laid (stock_ecke); is it another one, what both cut is compared."""
import json
import re
import threading
import time

import brett_loecher as BL
import werkstatt_vibemill as V

NAH = 1.0          # (mm) closer than that it is the same place: a board measured anew moves by some tenths
GROSS = 40 << 20          # (bytes) a longer file is not read for this
_urteil, _felder, _dabei, _lock = {}, {}, set(), threading.Lock()


def _sek(s):
    import werkstatt_reihe as R
    return R._sek(R._iso(s))


def _fassungen(mid):
    """every version of the order, the oldest first, the present one last: [{quelle, t, dateien: {file: sha}}]"""
    a = json.loads((V.NAS / 'CNC' / mid / 'auftrag.json').read_text(encoding='utf-8'))
    l = [dict(quelle=f.get('quelle'), t=_sek(f.get('erstellt')), dateien=f.get('dateien') or {}) for f in a.get('fassungen') or []]
    return l + [dict(quelle=a.get('quelle'), t=_sek(a.get('erstellt')), dateien={d['datei']: d.get('sha256') for d in a.get('dateien') or [] if d.get('datei')})]


def _seiten(bl):
    s = BL.seiten({d: b['seite'] for d, b in bl.items() if not b['platte']})
    return {d: dict(b, seite=s.get(d, 'A')) for d, b in bl.items()}


def _damals(m, datei, t):
    """how this file was laid when it ran: dict(ecke, stock, seite, platte, versatz, pfad), or None"""
    import werkstatt_fassungen as FA
    import werkstatt_opferstueck as OP
    import werkstatt_rest as RE
    f = next((f for f in reversed(_fassungen(m['id'])) if f['t'] < t and datei in f['dateien']), None)          # (t is when it was through, and both know minutes only: a version of that same minute came after it, none comes in while it runs)
    o = FA._ordner(f['quelle']) if f else None
    b = None
    if o:
        try:
            b = _seiten({q['datei']: q for q in OP.blaetter_aus(json.loads((o / 'einrichten.json').read_text(encoding='utf-8')))}).get(datei)
        except (OSError, ValueError):
            pass
    e = next((e for e in reversed(RE._zeilen()) if e.get('mappe') == m['id'] and e.get('datei') == datei and abs(e.get('t', 0) - t) < 900), None)          # (written down when it ran: a folder may have been changed since)
    if e:
        b = dict(b or dict(platte=False, versatz=[0, 0]), ecke=e['ecke'], stock=e['stock'], seite=e['seite'])
        o = V.NAS / e['nas'] if not e['nas'].startswith('CNC/') else o
    return dict(b, pfad=o / datei if o else None, sha=(f or {}).get('dateien', {}).get(datei)) if b else None


def bewegungen(p):
    """every movement a program writes down, as (x, y, z) in its own coordinates; what has not been said yet is None. Moves in the mill's own coordinates (G53) and everything that is no movement is left out"""
    x = y = z = None
    with open(p, encoding='utf-8', errors='replace') as h:
        for l in h:
            l = l.split(';')[0].split('(')[0]
            if not re.match(r'\s*(?:N\d+\s*)?(?:G9[04]\s*|G1[79]\s*|G2[01]\s*)*(?:G0?[0-3](?!\d)|[XYZ])', l) or 'G53' in l:
                continue
            for a, v in re.findall(r'([XYZ])\s*(-?\d*\.?\d+)', l):
                if a == 'X':
                    x = float(v)
                elif a == 'Y':
                    y = float(v)
                else:
                    z = float(v)
            yield x, y, z


def _feld(p):
    """the field this program cuts, by the middle of its tool: [x0, y0, x1, y1] from its zero, or None (nothing goes below the surface: a laser; too long; gone)"""
    try:
        s = p.stat()
        k = (str(p), s.st_size, s.st_mtime_ns)
        if k in _felder:
            return _felder[k]
        if s.st_size > GROSS:
            return None
        out = None
        for x, y, z in bewegungen(p):
            if z is not None and z < -.05 and x is not None and y is not None:
                out = [x, y, x, y] if out is None else [min(out[0], x), min(out[1], y), max(out[2], x), max(out[3], y)]
        if len(_felder) > 300:
            _felder.clear()
        _felder[k] = out
        return out
    except OSError:
        return None


def _im_brett(b, x, y):
    """a place of the program in the board's millimetres, as side A lies"""
    x, y = x - b['ecke'][0], y - b['ecke'][1]
    return x, b['stock'][1] - y if b['seite'] == 'B' else y


def _vergleich(alt, neu, gleich):
    if alt['platte'] or neu['platte']:          # (holes in the sacrificial board: where they are is counted from the anchor)
        return max(abs(a - b) for a, b in zip(alt['versatz'], neu['versatz'])) >= NAH if gleich and alt['platte'] == neu['platte'] else None
    if gleich:
        return max(abs(a - b) for a, b in zip(_im_brett(alt, 0, 0), _im_brett(neu, 0, 0))) >= NAH
    f, g = _feld(alt['pfad']) if alt.get('pfad') else None, _feld(neu['pfad'])
    if not f or not g:
        return None
    ort = lambda b, q: (sorted((_im_brett(b, q[0], 0)[0], _im_brett(b, q[2], 0)[0])), sorted((_im_brett(b, 0, q[1])[1], _im_brett(b, 0, q[3])[1])))
    a, n = ort(alt, f), ort(neu, g)
    # one of its edges stays where it was in each direction, or its middle does: a contour taken a little wider, or a corner more, is the same place
    return not all(min(abs(a[i][0] - n[i][0]), abs(a[i][1] - n[i][1]), abs(sum(a[i]) - sum(n[i])) / 2) < NAH for i in (0, 1))


def _schau(m, j, g):
    import werkstatt_opferstueck as OP
    neu = _seiten({q['datei']: q for q in OP.blaetter(m['id'])}).get(j['datei'])
    if not neu:          # (the fourth axis: it lies in no board)
        return False
    alt = _damals(m, j['datei'], _sek(g['zeit']))
    if not alt:
        return None
    if g.get('aktuell') is False and alt.get('sha') and alt.get('pfad'):          # (is that file still what it was?)
        import hashlib
        try:
            if hashlib.sha256(alt['pfad'].read_bytes()).hexdigest() != alt['sha']:
                alt['pfad'] = None
        except OSError:
            alt['pfad'] = None
    return _vergleich(alt, dict(neu, pfad=V.NAS / 'CNC' / m['id'] / 'makera' / j['datei']), g.get('aktuell') is not False)


def _schluessel(m, j, g):
    f = m.get('fassung') or {}
    return (m['id'], f.get('nr'), m.get('erstellt'), f.get('quelle') or m.get('quelle'), j['datei'], g['zeit'], g.get('aktuell') is not False)


def woanders(m, j, sofort=False):
    """j as vibemill told it, before anything was judged. Another file is compared in the background the first time: until then nobody knows"""
    g = j.get('gefraest') or {}
    if not str(m.get('id')).startswith('_bereit/') or not j.get('datei') or not _vorher(m, j):
        return False
    k = _schluessel(m, j, g)
    if k in _urteil:
        return _urteil[k]
    if g.get('aktuell') is False and not sofort:
        with _lock:
            if k in _dabei:
                return None
            _dabei.add(k)

        def los():
            import werkstatt_reihe as R
            try:
                if woanders(m, j, True) is not None:
                    R._neu_beurteilen()
            finally:
                _dabei.discard(k)
        threading.Thread(target=los, daemon=True, name='stelle').start()
        return None
    try:
        u = _schau(m, j, g)
    except Exception as e:          # (what cannot be read tells nothing; asked again later)
        print('stelle %s %s: %s: %s' % (m['id'], j['datei'], type(e).__name__, str(e)[:200]), flush=True)
        return None
    if len(_urteil) > 2000:
        _urteil.clear()
    _urteil[k] = u
    return u


def liste(m, jobs, ab=''):
    """jobs as vibemill told them; ab: since when the present board lies there. An order that is through is left alone: nothing goes on from it, and each of its jobs may have had a board of its own"""
    if not str(m.get('id')).startswith('_bereit/') or not any(not (j.get('gefraest') or j.get('erledigt')) or (j.get('gefraest') or {}).get('ergebnis') == 'schlecht' for j in jobs):
        return {}
    wo = {j['datei']: '' for j in jobs if woanders(m, j)}
    if wo:
        import werkstatt_opferstueck as OP
        for d in wo:
            wo[d] = _hier(m, d, ab)
        try:          # (the pin holes in the sacrificial board belong to the place the part had then: they count together with something that was cut out of the board, never alone)
            platte = {b['datei'] for b in OP.blaetter(m['id']) if b['platte']}
        except (OSError, ValueError, TypeError):
            platte = set()
        lief = [j['datei'] for j in jobs if j.get('datei') and _vorher(m, j)]
        if not any(d not in platte and wo.get(d, 'ja') for d in lief):
            wo.update({d: '' for d in lief if d in platte})
    return wo


def _vorher(m, j):
    """did it run before this version of the order came in?"""
    z = (j.get('gefraest') or {}).get('zeit')
    return bool(z) and _sek(z) < _sek(m.get('erstellt')) + 60


def _hier(m, datei, ab):
    """when this very file ran where the part lies now, on this board: vibemill keeps only the last run of each, the book of what was milled has them all"""
    import werkstatt_opferstueck as OP
    import werkstatt_rest as RE
    l = [e for e in RE._zeilen() if e.get('mappe') == m['id'] and e.get('datei') == datei and e.get('t', 0) > _sek(ab)]
    if not l:
        return ''
    try:
        neu = _seiten({q['datei']: q for q in OP.blaetter(m['id'])}).get(datei)
        jetzt = (V.NAS / 'CNC' / m['id'] / 'makera' / datei).read_bytes()
        for e in reversed(l):
            if neu and not _vergleich(dict(e, platte=False, versatz=[0, 0]), neu, True) and (V.NAS / e['nas'] / datei).read_bytes() == jetzt:
                return time.strftime('%Y-%m-%d %H:%M', time.localtime(e['t']))
    except (OSError, ValueError, TypeError, KeyError):
        pass
    return ''


def alles(m):
    import werkstatt_reihe as R
    return {j.get('datei'): woanders(m, R._roh(j), True) for j in R._jobs(m)}


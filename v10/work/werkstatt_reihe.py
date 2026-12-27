"""vibeFab: which job of an order is done, which one comes next, and may this one start now. THE one place for it. The mill's card, "Liegt bereit", the pages of an order and of a job, the start itself, the
notices, the files and a project's page all ask here; nobody works it out for themselves.

Why it is one place: once job 02 started twice where the user had tapped 01. The order had come in anew for a new piece of wood, with the same file names, and 01 had been milled on the old one. Then
one page took 01 for done and said "Weiter", another took it for open, and a third asked vibemill, which goes by the file's name. So the state must be judged in one place and never differ between pages.

  beurteile(weg, d)      at the door, for every answer of vibemill with orders in it: what ran on an earlier piece of wood is taken out (kept under `frueher`). Whoever reads `gefraest` reads only what counts
  lage(m, lauf)          an order, judged: how each job stands, what runs, what comes next, what the user left out
  dran(m, lauf)          the job that comes next at the mill, or None
  frage(m, lauf)         a new version whose files have changed for what is milled already, and nobody says for which wood: never guessed, the user is asked once per version
  halt(m, datei, ...)    why this job does not simply start: that question, an earlier job that has not run, a later one that has
  sage(m, wort)          the user's answer: 'vorn' new wood, all of it again · 'weiter' the same board goes on
  lass_aus(m, dateien)   left out on purpose, for this version of the order and this piece of wood

An order may say itself that it is for a new piece of wood: "von_vorn": true at the top of its einrichten.json (or mappe.json, auftrag.json). It holds for that version only."""
import json
import os
import re
import threading
import time

import werkstatt_ablage as ABLAGE

AKTIV = ('gestartet', 'laeuft', 'pause')          # (vibemill's words for a job that has the mill)
OFFEN = ('offen', 'schlecht', 'kommt')
FRISCH = 21 * 86400          # (s) an older order is not looked into any more
NOCHMAL, MERK = 'nochmal.json', 'reihenfolge.json'          # {order: since when out of new wood} · {order: dict(fuer, wort, aus)}
_lock = threading.RLock()
_gelesen, _blatt = {}, {}


# ---------------------------------------------------------------- what the user has said, kept over restarts
def _lies(name):
    f = ABLAGE.werkstatt(name)
    try:
        s = f.stat()
        a = _gelesen.get(name)
        if not a or a[0] != (str(f), s.st_mtime_ns, s.st_size):
            a = _gelesen[name] = ((str(f), s.st_mtime_ns, s.st_size), dict(json.loads(f.read_text(encoding='utf-8'))))
        return a[1]
    except (OSError, ValueError, TypeError):
        return {}


def _schreib(name, d):
    f = ABLAGE.werkstatt(name)
    f.parent.mkdir(parents=True, exist_ok=True)
    t = f.with_name('%s.%x.tmp' % (f.name, threading.get_ident()))
    t.write_text(json.dumps(dict(list(d.items())[-200:]), ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(t, f)
    _gelesen.pop(name, None)


def _name(mid):
    return str(mid or '').rsplit('/', 1)[-1]


def _schluessel(d, mid):
    """an order keeps its name when it goes into the archive, not its folder: under which key it is kept"""
    return mid if mid in d else next((k for k in d if _name(k) == _name(mid) and k.startswith('hand/') == str(mid).startswith('hand/')), None)


def nochmal():
    """{order: since when it is made once more}"""
    return dict(_lies(NOCHMAL))


def _iso(s):
    return re.sub(r'^(\d\d)\.(\d\d)\.(\d{4})', r'\3-\2-\1', str(s or ''))[:16].replace('T', ' ')


def _sek(s):
    try:
        return time.mktime(time.strptime(s, '%Y-%m-%d %H:%M'))
    except (ValueError, OverflowError):
        return 0


def stempel(m):
    """which version of the order this is: another one when anything of it was handed in anew"""
    return '%s|%s' % ((m.get('fassung') or {}).get('nr') or 1, m.get('erstellt') or '')


def _fuer(m):
    return '%s|%s' % (stempel(m), nochmal().get(_schluessel(_lies(NOCHMAL), m.get('id'))) or '')


def _merk(m):
    """what the user said about this version on this piece of wood; about another one it holds no more"""
    d = _lies(MERK)
    e = d.get(_schluessel(d, m.get('id'))) or {}
    return e if e.get('fuer') == _fuer(m) else {}


def _von_vorn(m):
    """does the order say itself that it is for a new piece of wood? True: since this version came in · a time: since then (a version taken back is still the piece it was). Read once per version (while the NAS
    does not answer, asked again), and only for one the user may still have in hand"""
    k = (str(m.get('id')), stempel(m))
    if not k[0].startswith('_bereit/') or m.get('archiviert') or time.time() - _sek(_iso(m.get('erstellt'))) > FRISCH:
        return False
    if k not in _blatt:
        import werkstatt_fassungen as FA
        import werkstatt_vibemill as V
        o = V.NAS / 'CNC' / k[0]
        orte, ja = [(o / 'auftrag.json'), (o / 'einrichten.json')], False
        try:
            a = json.loads(orte[0].read_text(encoding='utf-8')) if orte[0].is_file() else {}
            q = FA._ordner((m.get('fassung') or {}).get('quelle') or m.get('quelle') or a.get('quelle'))
            for f in orte + ([q / 'einrichten.json', q / 'mappe.json'] if q else []):
                try:
                    w = not ja and f.is_file() and json.loads(f.read_text(encoding='utf-8')).get('von_vorn')
                    ja = ja or w is True or isinstance(w, str) and _sek(_iso(w)) > 0 and _iso(w)
                except (ValueError, AttributeError):
                    pass
        except (OSError, ValueError):
            return False
        if len(_blatt) > 400:
            _blatt.clear()
        _blatt[k] = ja
    return _blatt[k]


# ---------------------------------------------------------------- at the door
def _jobs(m):
    """an order's jobs, out of vibemill's list (jobs) or its long answer (dateien; in the list that is only their number)"""
    l = m.get('jobs') if isinstance(m.get('jobs'), list) else m.get('dateien')
    return [j for j in l if isinstance(j, dict)] if isinstance(l, list) else []


def _roh(j):
    """a job as vibemill told it, before it was judged"""
    f = j.get('frueher')
    return dict({k: v for k, v in j.items() if k != 'frueher'}, **f) if f else j


def anfang(m):
    """(since when it is made of a new piece of wood, '' when it was not begun anew; does the order say so itself)"""
    t = nochmal().get(_schluessel(_lies(NOCHMAL), m.get('id'))) or ''
    v = _iso(m.get('erstellt'))
    lief = [_lief(_roh(j)) for j in _jobs(m)]
    if v > t and any(z and (z <= v or not gilt) for z, gilt in lief) and _merk(m).get('wort') != 'weiter':
        ab = _von_vorn(m)
        if ab:
            return max(t, min(v, ab)) if isinstance(ab, str) else v, True
    return t, False


def seit(mid):
    """the first of the two, by the order's name alone (for its pictures and films: two pieces of wood are two films)"""
    import werkstatt_fraese as F
    m = next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == mid), None)
    return anfang(m)[0] if m else ''


def _lief(j):
    """(when it ran to its end, was it the file that lies there now)"""
    g, e = j.get('gefraest') or {}, j.get('erledigt') or {}
    return (str(g.get('zeit') or '9'), g.get('aktuell') is not False) if g else (str(e.get('zeit') or '9'), True) if e else ('', False)


def _urteil(j, seit, selbst, wo):
    """what does not count: it ran on an earlier piece of wood, or with the part at another place in this one (wo: werkstatt_stelle.liste), whatever anybody says"""
    r = _roh(j)
    weg = {k: r[k] for k in ('gefraest', 'erledigt') if isinstance(r.get(k), dict) and seit and (str(r[k].get('zeit') or '9') <= seit or selbst and r[k].get('aktuell') is False)}
    if 'gefraest' not in weg and j.get('datei') in wo:
        weg['gefraest'] = dict(r['gefraest'], woanders=True)
        if wo[j['datei']]:          # (and before that where it lies now)
            return dict(r, gefraest=dict(r['gefraest'], zeit=wo[j['datei']], aktuell=True), frueher=weg)
    return dict({k: v for k, v in r.items() if k not in weg}, frueher=weg) if weg else r


def beurteile(weg, d):
    """vibemill counts by the file's name. An order made once more out of new wood has everything to do again:
    what ran before that was the last one. New objects, never changed in place: other threads are reading the old ones"""
    import werkstatt_stelle as ST
    if not str(weg).startswith('/api/mappe') or not isinstance(d, (list, dict)):
        return d

    def eins(m):
        if not isinstance(m, dict) or not m.get('id') or not _jobs(m):
            return m
        seit, selbst = anfang(m)
        wo, neu = ST.liste(m, [_roh(j) for j in _jobs(m)], seit), {}
        for k in ('jobs', 'dateien'):
            l = m.get(k)
            if isinstance(l, list):
                n = _nummern([_urteil(j, seit, selbst, wo) if isinstance(j, dict) else j for j in l])
                if any(a is not b for a, b in zip(n, l)):
                    neu[k] = n
        return dict(m, **neu) if neu else m
    return [eins(m) for m in d] if isinstance(d, list) else eins(d)


def _neu_beurteilen():
    """the user has said something: what is kept of vibemill's answers is judged again at once, so that no page shows the old state for one more look"""
    import werkstatt_fraese as F
    for w, x in list(F._merk.items()):
        if w.startswith('/api/mappe') and x.get('d'):
            x['d'] = beurteile(w, x['d'])


# ---------------------------------------------------------------- a job that stopped, and its rest
def _nummern(l):
    """the rest of a job carries its number: '04 Vorne planen' stopped, '04 Vorne planen Rest' goes on, and the ones after keep their numbers"""
    import werkstatt_weiter as RE
    rest = RE.liste([j for j in l if isinstance(j, dict)])
    if not rest or not all(isinstance(j, dict) for j in l):
        return l
    out, nr, n = [], {}, 0
    for j in l:
        von = rest.get(j.get('datei'))
        n += not von
        nr[j.get('datei')] = nr.get(von) or n
        out.append(dict(j, nr=nr[j.get('datei')]) if j.get('nr') else j)
    return out


def _fortgesetzt(m, reihe, out):
    """a job that stopped is not milled, whatever a recording of it says; and once its rest is there it is not what comes next: the rest is. Both are done when the rest is. A rest belongs to the board it was made
    for: on a new one the whole job is milled"""
    import werkstatt_weiter as RE
    ab, rest = _sek(anfang(m)[0]), RE.liste(reihe)
    for j in reihe:
        d, x = j.get('datei'), out[j.get('datei')]
        h = RE.halt(m.get('id'), d)
        if h and x['z'] in ('fertig', 'schlecht') and not j.get('extern') and _sek(str((j.get('gefraest') or {}).get('zeit') or '')) < h['t'] - 90:
            x = out[d] = dict(z='offen')
        if h and h['t'] > ab and x['z'] == 'offen':
            x['bis'] = round(h.get('prozent') or 0)
    for d, von in reversed(list(rest.items())):
        h, x, v = RE.halt(m.get('id'), von), out[d], out.get(von) or {}
        lief = _sek(str((next(j for j in reihe if j.get('datei') == von).get('gefraest') or {}).get('zeit') or ''))
        if not h and v.get('z') == 'fertig' and lief < _sek(_iso(m.get('erstellt'))) and not (x['z'] == 'fertig'):          # (its rest came in after it had run: then that run broke off)
            v.pop('alt', None)
            v.update(z='offen')
        if h and h['t'] <= ab or v.get('z') == 'fertig':          # (new wood, or it has run through after all)
            if x['z'] in OFFEN:
                x['aus'] = True
        elif x['z'] == 'fertig':
            v.update(z='fertig')
        elif v.get('z') in OFFEN:
            v.update(aus=True, geht_weiter=d)


# ---------------------------------------------------------------- one order, judged
def _platte(m):
    """a job of a sacrificial piece: always the same plate, and each job of it is for itself"""
    import werkstatt_opferstueck as OP
    return OP.versteckt(m)


def _gefolgt(m, v):
    """has anything run on this piece of wood since this version came in? In this order, or in one that goes on with the same piece (re-lasered, turned over): then the user has gone on with the same board"""
    import werkstatt_fraese as F
    alle = (F._merk.get('/api/mappen') or {}).get('d') or []
    g = next((g for g in F.gruppen(alle) if any(x.get('id') == m.get('id') for x in g)), [])
    return any(gilt and v < z < '9' for x in [m] + [x for x in g if x.get('id') != m.get('id')] for z, gilt in map(_lief, _jobs(x)))


def _an(m, l):
    """the job of this order that has the mill now"""
    import werkstatt_weiter as RE
    return l.get('datei') if l and l.get('mappe') == m.get('id') and l.get('status') in AKTIV and not RE.steht(l) else None          # (one that broke off half way does not run, whatever vibemill still says)


def frage(m, lauf=None):
    """-> None, or dict(schon=[the milled jobs whose files have changed since]): for the same board or for a new one? Never guessed. Not while one of its jobs runs, or has
    just run: with that the user has gone on"""
    mid = str(m.get('id') or '')
    if _an(m, lauf) or lauf and eben(m, lauf):
        return None
    alt = [j for j in _jobs(m) if j.get('gefraest') and j['gefraest'].get('aktuell') is False and j['gefraest'].get('ergebnis') != 'schlecht']
    if not alt or mid.startswith('hand/') or _merk(m).get('wort') == 'weiter' or _platte(m) or _gefolgt(m, _iso(m.get('erstellt'))):
        return None
    return dict(schon=alt)


def ende(l):
    """when the job vibemill last had on the mill was over"""
    return max((t for t in (l.get('anker_wand'), (l.get('fortschritt') or {}).get('zeit')) if isinstance(t, (int, float))), default=0)


def eben(m, l):
    """the file that has just run to its end: vibemill writes that down a moment later, and the list a page has may be older still. Not when it began on another piece of wood or before this version came in, and
    not once vibemill has written down that it was an older file"""
    if l.get('status') != 'fertig' or l.get('mappe') != m.get('id'):
        return None
    ab, zu = max(_sek(anfang(m)[0]), _sek(_iso(m.get('erstellt')))), ende(l)
    g = next((j.get('gefraest') or {} for j in _jobs(m) if j.get('datei') == l.get('datei')), {})
    return l.get('datei') if (l.get('gestartet_um') or zu) >= ab and zu >= ab + 60 and not (g.get('aktuell') is False and _sek(str(g.get('zeit'))) + 120 >= zu) else None


def vergangen(m, l):
    """is this run over and done with, because it was on another piece of wood, or a version came in since? Nothing goes on from it"""
    zu = ende(l)
    return bool(zu) and bool(m) and (zu < _sek(anfang(m)[0]) + 60 or zu < _sek(_iso(m.get('erstellt'))) and _merk(m).get('wort') != 'weiter')


def lage(m, lauf=None, als=''):
    """-> dict(jobs={file: dict(z, aus, neben, alt, unklar)}, reihe=[jobs], dran, laeuft, frage, rest). z: laeuft · fertig · offen · schlecht (it is to run again) · kommt (it has no file yet).
    aus: open, and left out: on purpose, or because a later one has run since. neben: work by hand beside the mill, last in line. rest: how many are to do. als='weiter': as it would be if the user said so"""
    l, f = lauf or {}, None if als == 'weiter' else frage(m, lauf)
    reihe, an, fertig, aus = _jobs(m), _an(m, l), eben(m, l), set(_merk(m).get('aus') or [])
    out, letzte = {}, -1
    for i, j in enumerate(reihe):
        g, d = j.get('gefraest'), j.get('datei')
        alt = bool(g and g.get('aktuell') is False)
        if an == d:
            x = dict(z='laeuft')
        elif j.get('ausstehend'):
            x = dict(z='kommt')
        elif j.get('extern'):
            x = dict(z='fertig' if j.get('erledigt') else 'offen')
        elif d == fertig:
            x = dict(z='fertig')
        elif g and g.get('ergebnis') == 'schlecht':
            x = dict(z='schlecht')
        elif g:
            x = dict(z='offen', unklar=True) if alt and f else dict(z='fertig', alt=alt)
        else:
            x = dict(z='offen')
        out[d] = x
    _fortgesetzt(m, reihe, out)
    for i, j in enumerate(reihe):
        if out[j.get('datei')]['z'] in ('laeuft', 'fertig') and not j.get('extern'):
            letzte = i
    for i, j in enumerate(reihe):          # (work by hand that may be done while the mill goes on is never what the mill waits for)
        x = out[j.get('datei')]
        if x['z'] in OFFEN and not x.get('unklar'):
            if i < letzte or j.get('datei') in aus:
                x['aus'] = True
            elif j.get('extern') and j.get('parallel'):
                x['neben'] = True
    da = [j for j in reihe if out[j.get('datei')]['z'] in OFFEN and not out[j.get('datei')].get('aus')]
    kommt, neben = [j for j in da if not out[j.get('datei')].get('neben')], [j for j in da if out[j.get('datei')].get('neben')]
    return dict(jobs=out, reihe=reihe, frage=f, laeuft=next((j for j in reihe if out[j.get('datei')]['z'] == 'laeuft'), None), dran=(kommt + neben)[0] if da and not f else None, rest=len(da))


def dran(m, lauf=None):
    return lage(m, lauf)['dran']


def dran_weiter(m, lauf=None):
    """the one that would come next if the user says that it is the same board"""
    return lage(m, lauf, 'weiter')['dran']


# ---------------------------------------------------------------- before a start
def halt(m, datei, lauf=None, trotz=()):
    """-> None when this job is the one that comes, else what the user has to decide first: dict(art='brett') a new version, new wood or not · dict(art='davor', jobs) these come before it and have not run ·
    dict(art='danach', jobs) these come after it and have. trotz: the files the user has answered for"""
    s, trotz = lage(m, lauf), set(trotz or ())
    if s['frage']:
        return dict(art='brett', **s['frage'])
    i = next((i for i, j in enumerate(s['reihe']) if j.get('datei') == datei), None)
    if i is None:
        raise LookupError('Diesen Job gibt es nicht mehr.')
    x = lambda j: s['jobs'][j.get('datei')]
    davor = [j for j in s['reihe'][:i] if x(j)['z'] in OFFEN and not x(j).get('aus') and not x(j).get('neben') and j.get('datei') not in trotz]
    if davor:
        return dict(art='davor', jobs=davor)
    danach = [j for j in s['reihe'][i + 1:] if x(j)['z'] == 'fertig' and not j.get('extern') and j.get('datei') not in trotz]
    return dict(art='danach', jobs=danach) if danach and not _platte(m) else None


# ---------------------------------------------------------------- what the user says
def sage(m, wort):
    """'vorn': a new piece of wood, all of it again · 'weiter': the same board, what is milled stays milled (where the part still lies at the same place: that is looked up first)"""
    mid = m['id']
    if wort != 'vorn':
        import werkstatt_stelle as ST
        ST.alles(m)
    with _lock:
        n, d = nochmal(), dict(_lies(MERK))
        for x in (n, d):
            k = _schluessel(x, mid)
            if k and k != mid:
                x.pop(k)
        if wort == 'vorn':
            n[mid] = time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time()))
            d.pop(mid, None)
        else:
            n.pop(mid, None)
        _schreib(NOCHMAL, n)
        if wort != 'vorn':
            d[mid] = dict(fuer=_fuer(m), wort='weiter', aus=[], t=round(time.time()))
        _schreib(MERK, d)
        _neu_beurteilen()


def doch(m, datei):
    """a job the user had left out is to be milled after all"""
    with _lock:
        d, k = dict(_lies(MERK)), None
        k = _schluessel(d, m['id'])
        e = dict(d.get(k) or {}) if k else {}
        if datei in (e.get('aus') or []):
            d[k] = dict(e, aus=[x for x in e['aus'] if x != datei], t=round(time.time()))
            _schreib(MERK, d)


def lass_aus(m, dateien):
    """the user starts a job although these have not run: they are not asked about again, and they are not what comes next"""
    if not dateien:
        return
    with _lock:
        d, e = dict(_lies(MERK)), dict(_merk(m))
        k = _schluessel(d, m['id'])
        if k and k != m['id']:
            d.pop(k)
        d[m['id']] = dict(e, fuer=_fuer(m), aus=sorted(set(e.get('aus') or []) | set(dateien)), t=round(time.time()))
        _schreib(MERK, d)

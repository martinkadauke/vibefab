"""vibeFab: an order is moved to another place in its board. Used when, for example, a base was cut half beside the wood and should be centered on the current wood. The user pushes the piece over the picture of the board, or takes the proposed place, and a new version of the order is put on the mill.

  stand(mid, soll)     the board with everything missing in it (its own holes, and what this order has cut already), what the order cuts, where that can go, and what is proposed
  tat('verlegen', …)   writes the new version: the programs stay byte for byte as they were checked, only where they lie changes. Then vibemill's own finishing step (v10/vm), and the files go to the mill
  versetze(d, …)       the pages of the order (einrichten.json) for the new place

Everything moves together: both sides (the lower one is turned over its long edge, so y runs the other way there) and the pin holes in the sacrificial board that belong to it. The board itself stays where it lies."""
import copy
import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import brett_loecher as BL
import werkstatt_ablage as ABLAGE
import werkstatt_abschluss as AB
import werkstatt_fraese as F
import werkstatt_opferstueck as OP
import werkstatt_rest as RE

PY = os.environ.get('BOARD_CAD_PYTHON') or 'python3'
BEREICH = [-13.0, 285.0, -10.7, 199.3]          # (how far the middle of a bit reaches, from anchor 1: vibemill's verfahrweg.py)
VERSATZ = re.compile(r'(Versatz\s*X\s*)(-?\d+(?:[.,]\d+)?)(\s*/\s*Y\s*)(-?\d+(?:[.,]\d+)?)')
_lock = threading.RLock()
_lauf, _merk = {}, {}


def _mappe(mid):
    m = next((q for q in OP._mappen() if q.get('id') == mid), None)
    if not m or str(mid).startswith('hand/'):
        raise LookupError('Diesen Auftrag gibt es nicht mehr.')
    return m


def geht(m, laut=True):
    """why this order cannot be moved, or ''"""
    if any(j.get('ausstehend') for j in m.get('jobs') or []):
        return 'Ein Job wird erst nach der Messung gerechnet. Bis dahin bleibt der Auftrag, wo er ist.'
    bl = [b for b in OP.blaetter(m['id']) if not b['platte']]
    if not bl:
        return 'Dieser Auftrag liegt auf der 4. Achse.'
    if len({tuple(round(v) for v in b['stock'][:2]) for b in bl}) > 1:
        return 'Dieser Auftrag hat mehrere Bretter.'
    return ''


def _schon(m, bits):
    """the files this order has cut into the board already, each as it was then. Broken off half way counts too: nobody knows how far that place is good"""
    lage = OP.seiten(m['id'])
    l = [dict(pfad=str(F.V.NAS / e['nas'] / e['datei']), name=e['datei'], seite=e['seite'], ecke=e['ecke'], stock=e['stock'], werkzeuge=bits) for e in RE.gelaufen(m)]
    s = (F._leise('/api/status', 4, {}) or {}).get('lauf') or {}
    if s.get('mappe') == m['id'] and s.get('status') not in ('fertig', 'bereit', None) and not any(e['name'] == s.get('datei') for e in l):
        b = next((b for b in OP.blaetter(m['id']) if b['datei'] == s.get('datei') and not b['platte']), None)
        if b:
            l.append(dict(pfad=str(F.V.NAS / 'CNC' / m['id'] / 'makera' / b['datei']), name=b['datei'], seite=lage.get(b['datei'], 'A'), ecke=b['ecke'], stock=b['stock'], werkzeuge=bits))
    return [e for e in l if os.path.isfile(e['pfad'])]


def _eingabe(m, soll=None):
    import werkstatt_aufbau as AU
    bits, dateien, stock = {**{str(t): AU._schichten(q) for t, q in AU._bits(m).items()}, str(AU.LASER): AU.MODUL}, [], None
    a = OP.aktiv()
    anlage = {d: o for o in OP.anlage(a, m['id']) for d in o['dateien']} if a else {}
    holen, lage, blatt = {}, OP.seiten(m['id']), OP._einrichten(m['id'])
    for b in OP.blaetter(m['id']):
        p, seite = F.V.NAS / 'CNC' / m['id'] / 'makera' / b['datei'], lage.get(b['datei'], 'A')
        if not p.is_file():
            continue
        if not b['platte']:
            stock = stock or b['stock']
            if seite not in holen:
                holen[seite] = BL.loecher(m, b['datei'])
        dateien.append(dict(pfad=str(p), name=b['datei'], seite=seite, platte=b['platte'], versatz=b['versatz'], ecke=b['ecke'], antast=_antast(blatt, b, seite), T=b['stock'][2], werkzeuge=bits, stand=[p.stat().st_size, p.stat().st_mtime_ns],
                            stifte={a['id']: [dict(name=q['name'], x=q['x'], y=q['y'], d=4.0, oben=max(0.0, AU.STIFT - q['tiefe'])) for q in (anlage.get(b['datei']) or {}).get('stifte') or []]} if a else {}))
    if not dateien or not stock:
        raise ValueError('Von diesem Auftrag sind die Dateien nicht da.')
    if any(d['seite'] == 'A' and not d['platte'] for d in dateien):
        loecher = holen.get('A') or []
    else:          # (only the side below: seen as if it lay the other way up)
        loecher = [[[x, stock[1] - y] for x, y in u] for u in holen.get('B') or []]
    ein = dict(stock=stock, loecher=[[[round(x, 2), round(y, 2)] for x, y in u] for u in loecher], schon=_schon(m, bits), dateien=dateien, bereich=BEREICH, taster=[*OP.TASTER, OP.RING], soll=soll,
               bohrt=[[round(q['x'] + d['versatz'][0], 2), round(q['y'] + d['versatz'][1], 2), q['d']] for d in dateien if d['platte'] for q in OP.bohrungen(d['pfad'], {int(w['t']): float(w.get('d') or 3.175) for w in m.get('bits') or [] if w.get('t') is not None})],
               drin=[[q['x'], q['y'], q['d']] for q in OP._stifte(a)] if a else [],
               platten={a['id']: AU._platte(a)} if a else {})
    return ein


def _antast(d, b, seite):
    """where the order touches off for this file, in the board's millimetres as side A lies, or None"""
    e = (d.get('dateien') or {}).get(b['datei']) if isinstance(d.get('dateien'), dict) else None
    e = (e or {}).get('blatt') if isinstance((e or {}).get('blatt'), dict) else e or {}
    p = e.get('antaststelle') or d.get('antaststelle') or []
    if b['platte'] or len(p) != 2:
        return None
    x, y = float(p[0]) - b['ecke'][0], float(p[1]) - b['ecke'][1]
    return [round(x, 2), round(b['stock'][1] - y if seite == 'B' else y, 2)]


def _rechne(ein):
    k = hashlib.sha1(json.dumps(ein, sort_keys=True).encode()).hexdigest()
    if k not in _merk:
        r = subprocess.run(['nice', '-n', '5', PY, '-B', str(Path(__file__).with_name('verlegen_weg.py'))], input=json.dumps(dict(ein, code=str(ABLAGE.bildcode()))), capture_output=True, text=True, timeout=240,
                           env=dict(os.environ, OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2', HOME=os.environ.get('HOME') or '/tmp'))
        if r.returncode:
            print('verlegen:', (r.stderr or '')[-600:], flush=True)
            raise ValueError('Das ließ sich nicht ausrechnen.')
        while len(_merk) > 30:
            _merk.pop(next(iter(_merk)))
        _merk[k] = json.loads(r.stdout)
    return _merk[k]


def _satz(a, soll):
    """what stands against this place, in a person's words"""
    if not a.get('geht'):
        return 'Hier fehlt Holz.' if not a.get('holzda') else 'Die neuen Stiftlöcher träfen die alten.' if not a.get('stift', True) else 'Da kommt die Fräse nicht hin.'
    s = a.get('stoesst') or []
    if s:
        return '%s stößt an: %s.' % (s[0]['womit'], s[0]['was'])
    if not a.get('antasten') and any(soll or ()):          # (where it lies as planned the order has its own place for that)
        return 'Hier bleibt keine Stelle zum Antasten frei.'
    return ''


def _oben(m, lage):
    """the side that lies up now: for the job that comes next, or for the first one. lage: {file: 'A' | 'B'} of the jobs on the board"""
    n = [j.get('datei') for j in F.R.lage(m)['reihe'] if j.get('datei') in lage and not (j.get('gefraest') or {}).get('zeit')]
    return lage[n[0]] if n else lage[min(lage, key=F.folge)] if lage else 'A'


def _dran(mid):
    l = (F._leise('/api/status', 1, {}) or {}).get('lauf') or {}
    return l.get('mappe') == mid and l.get('status') in ('laeuft', 'gestartet', 'pause')


def stand(mid, soll=None):
    m = _mappe(mid)
    grund = geht(m)
    if grund:
        return dict(mappe=mid, titel=m.get('titel') or '', grund=grund)
    ein = _eingabe(m, soll)
    a = _rechne(ein)
    out = dict(mappe=mid, titel=m.get('titel') or '', seite=_oben(m, OP.seiten(mid)), laeuft=_dran(mid), begonnen=sum(1 for j in m.get('jobs') or [] if (j.get('gefraest') or {}).get('zeit')), verlegt=bool(OP._einrichten(mid).get('verlegt')), loecher=ein['loecher'], lauf=_zeig(mid), **{k: v for k, v in a.items() if k not in ('stoesst', 'antasten', 'holzda', 'stift')})
    if soll is not None and not a.get('fehler'):
        out['sagt'] = _satz(a, soll)
    return out


def kurz(mid):
    """for the order's page: where it lies in its board, in a few words; None: it stays where it is"""
    try:
        m = _mappe(mid)
        if geht(m):
            return None
        v = OP._einrichten(mid).get('verlegt') or {}
        t = _wort(v['x'], v['y'], _oben(m, OP.seiten(mid))) if v else 'wie geplant'
        return dict(text=t[:1].upper() + t[1:])
    except (LookupError, ValueError, KeyError, TypeError, OSError):
        return None


# ---------------------------------------------------------------- the pages of the order for the new place
def _zahl(v):
    return ('%.2f' % v).rstrip('0').rstrip('.')


def namen(d, da):
    """the pins that stand in holes this order bores itself are given names that are free on the sacrificial board -> {old: new}. da: the names that exist. (S1 and S2 of the first try are in it already, at the old place, so "put on S1 and S2" would lead there)"""
    l = [(k, dict({x: y for x, y in d.items() if x != 'dateien'}, **(b.get('blatt') if isinstance(b.get('blatt'), dict) else b))) for k, b in sorted((d.get('dateien') or {}).items(), key=lambda q: F.folge(q[0]))]
    i = next((i for i, (_, b) in enumerate(l) if BL.an_platte(b)), None)
    if i is None:
        return {}
    sagt = lambda q: [n for _, b in q for n in re.findall(r'\b([A-Z]{1,2}\d{1,2})\b', str(b.get('halten') or ''))]
    vorher, um, nr = set(sagt(l[:i])), {}, 0
    for n in dict.fromkeys(sagt(l[i + 1:])):
        if n in da and n not in vorher:
            nr = next(q for q in range(nr + 1, 1000) if 'S%d' % q not in da)
            um[n] = 'S%d' % nr
    return um


def _um(t, um):
    return re.sub(r'\b(%s)\b' % '|'.join(map(re.escape, um)), lambda q: um[q[1]], t) if um else t


def versetze(d, dx, dy, antasten, heute, holz=None, schon=(), um=None):
    """d: einrichten.json as it is -> the same for the order moved by dx, dy over the board as side A lies. The board stays on the bed: what belongs to it (its corner, where the height is touched off) keeps its
    place there, what belongs to the part moves along. antasten: {side: place in the board's millimetres, as side A lies}. holz(side, x, y): is there raw wood to touch there (for the points of a height map). schon: outlines of what has been cut into this board so far, as side A lies: missing from now on. um: namen()"""
    d = copy.deepcopy(d)
    oben = {k: v for k, v in d.items() if k in ('stock', 'stock_ecke', 'origin', 'aufspannung')}
    alle = {n: dict(oben, **(e.get('blatt') if isinstance(e.get('blatt'), dict) else e)) for n, e in (d.get('dateien') or {}).items()}
    lage = BL.seiten({n: b.get('aufspannung') for n, b in alle.items() if not BL.an_platte(b)})
    for name, eintrag in (d.get('dateien') or {}).items():
        b = eintrag.get('blatt') if isinstance(eintrag.get('blatt'), dict) else eintrag
        stock = b.get('stock') or oben.get('stock') or []
        if len(stock) < 3 or BL.achse4(dict(oben, **b)):
            continue
        voll = dict(oben, **b)
        seite, platte = lage.get(name, 'A'), BL.an_platte(voll)
        sx, sy = float(dx), float(-dy if seite == 'B' and not platte else dy)
        ecke = [float(v) for v in voll.get('stock_ecke') or [0, 0]]
        o = str(voll.get('origin') or 'Anchor 1, Versatz X 0 / Y 0')
        q = VERSATZ.search(o)
        vx, vy = (float(q[2].replace(',', '.')), float(q[4].replace(',', '.'))) if q else (0.0, 0.0)
        neu = 'X %s / Y %s' % (_zahl(vx + sx), _zahl(vy + sy))
        b['origin'] = re.sub(r'\s*\(.*\)\s*$', '', o[:q.start()]) + 'Versatz ' + neu if q else 'Anchor 1, Versatz ' + neu
        b['stock_ecke'] = [round(ecke[0] - sx, 3), round(ecke[1] - sy, 3)]
        alt = [float(v) for v in b.get('antaststelle') or []] if len(b.get('antaststelle') or []) == 2 else None
        if platte:          # (the same place on the plate)
            P = [alt[0] - sx, alt[1] - sy] if alt else None
        else:
            p = antasten.get(seite)
            P = [p[0] + b['stock_ecke'][0], (float(stock[1]) - p[1] if seite == 'B' else p[1]) + b['stock_ecke'][1]] if p else None
        if P:
            P = [round(P[0], 1), round(P[1], 1)]
            if alt and len(b.get('z_probe_versatz') or []) == 2:
                b['z_probe_versatz'] = [round(float(v) + P[i] - alt[i], 3) for i, v in enumerate(b['z_probe_versatz'])]
            b['antaststelle'] = P
            b['z_probe'] = '%s X %s / Y %s' % ('Opferplatte' if platte else 'rohes Holz', _zahl(P[0]), _zahl(P[1])) + (', vorher Höhenkarte' if b.get('z_bezug') else ' (Brett ist weg)' if platte else '')
        z = b.get('z_bezug')
        if isinstance(z, dict) and z.get('punkte') and holz:
            bleibt = [p for p in z['punkte'] if holz(seite, float(p[0]) - b['stock_ecke'][0], float(p[1]) - b['stock_ecke'][1])]
            if P and not any(abs(p[0] - P[0]) < 2 and abs(p[1] - P[1]) < 2 for p in bleibt):
                bleibt.append(P)
            if len(bleibt) >= 4:
                z['punkte'] = bleibt
            else:
                b.pop('z_bezug')
        if schon and not platte:
            b['stock_loecher'] = list(voll.get('stock_loecher') or []) + [[[round(x, 1), round(float(stock[1]) - y if seite == 'B' else y, 1)] for x, y in u] for u in schon]
        for k in ('halten', 'danach', 'pruefen_vor_start'):
            if um and b.get(k):
                b[k] = [_um(str(q), um) for q in b[k]] if isinstance(b[k], list) else _um(str(b[k]), um)
    d['von_vorn'] = True
    d['verlegt'] = dict(x=dx, y=dy, wann=heute, loecher=len(schon or ()))
    return d


def _naechster(o):
    """'sockel-v6' -> 'sockel-v7', the first that is free"""
    q = re.fullmatch(r'(.*?)-v(\d+)', o.name)
    stamm, n = (q[1], int(q[2])) if q else (o.name, 1)
    while True:
        n += 1
        z = o.with_name('%s-v%d' % (stamm, n))
        if not z.exists():
            return z, n


def _wort(dx, dy, seite='A'):
    """as the board lies for its first job: with side B up the front is where the back was"""
    t = [('%d mm nach %s' % (abs(v), w[0] if v > 0 else w[1])) for v, w in ((dx, ('rechts', 'links')), (dy, ('hinten', 'vorn') if seite != 'B' else ('vorn', 'hinten'))) if v]
    return ' und '.join(t) or 'an derselben Stelle'


def _zeig(mid):
    j = _lauf.get(mid)
    return dict({k: j.get(k) for k in ('z', 'schritt', 'fehler', 'fassung')}, seit=round((j.get('ende') or time.time()) - j['t'])) if j and (j['z'] == 'laeuft' or time.time() - (j.get('ende') or 0) < 900) else None


def _machen(m, dx, dy, j, a, wort):
    mid = m['id']
    alt = F.V.NAS / BL.weg(m)
    neu, n = _naechster(alt)
    j.update(schritt='Schreibt die neue Fassung')
    heute = datetime.date.today().strftime('%d.%m.%Y')
    d = json.loads((alt / 'einrichten.json').read_text(encoding='utf-8'))
    bl = {b['datei']: b for b in OP.blaetter(mid) if not b['platte']}
    L, B = next(iter(bl.values()))['stock'][:2]
    lo = _eingabe(m, [dx, dy])['loecher'] + a['schon']
    x = OP.aktiv()
    um = namen(d, {q['name'] for q in OP._stifte(x)} if x else set())
    weg = [[[x + dx, y + dy] for x, y in u] for u in a['umriss']]

    def holz(seite, x, y):          # (in the board's millimetres as it lies for that side)
        y = B - y if seite == 'B' else y
        return 5 < x < L - 5 and 5 < y < B - 5 and not BL.nahe(lo, x, y, 6) and not BL.nahe(weg, x, y, 6)
    neu.mkdir(parents=True)
    try:
        for f in alt.iterdir():
            if f.is_file() and f.name not in ('VERALTET.md', 'einrichten.json'):
                shutil.copyfile(f, neu / f.name)
        d = AB.luecken(alt, versetze(d, dx, dy, a['antasten'], heute, holz, a['schon'], um))
        d['verlegt']['von'] = alt.name
        (neu / 'einrichten.json').write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
        e = neu / 'EINRICHTEN.md'
        if e.is_file():
            z = _um(e.read_text(encoding='utf-8'), um).splitlines()
            i = next((i for i, x in enumerate(z) if x.startswith('# ')), -1)
            z[i + 1:i + 1] = ['', '> **Neue Stelle:** Am %s in vibeFab im Brett verschoben, %s. Die Programme sind dieselben, nur ihre Stelle ist neu. Die Zeichnungen unten zeigen noch die alte Stelle; es gelten die Bilder in vibeFab.' % (heute, wort), '']
            e.write_text('\n'.join(z) + '\n', encoding='utf-8')
        j['schritt'] = 'Prüft alle Regeln'
        b = AB.bereit(neu)
    except Exception:
        shutil.rmtree(neu, ignore_errors=True)          # (nothing half done stays)
        raise
    if b['fehlt']:
        shutil.rmtree(neu, ignore_errors=True)
        raise ValueError('So geht es nicht: ' + AB.knapp(b['fehlt'][0]))
    (alt / 'VERALTET.md').write_text('Gilt nicht mehr: vibeFab hat den Auftrag am %s im Brett verschoben (%s). Es gilt `%s`.\n' % (heute, wort, neu.name), encoding='utf-8')
    j['fassung'] = len(AB.auftrag(mid).get('fassungen') or []) + 1
    F._vergiss('/api/mappen')
    j['schritt'] = 'Kopiert auf die Fräse'
    AB.laden(mid, True)


def tat(was, d):
    m = _mappe(str(d.get('mappe') or ''))
    mid = m['id']
    if was != 'verlegen':
        raise ValueError('Das gibt es hier nicht.')
    dx, dy = (int(round(float(d.get(k) or 0))) for k in ('x', 'y'))
    grund = geht(m)
    if _dran(mid):
        grund = 'An diesem Auftrag wird gerade gefräst.'
    if not BL.weg(m):
        grund = 'Der Ordner dieses Auftrags ist nicht zu finden.'
    if grund:
        raise ValueError(grund)
    ein = _eingabe(m, [dx, dy])
    a, seite = _rechne(ein), _oben(m, OP.seiten(mid))
    grund = a.get('fehler') or _satz(a, [dx, dy])
    if grund:
        raise ValueError(grund)
    with _lock:
        if (_lauf.get(mid) or {}).get('z') == 'laeuft':
            raise ValueError('Das passiert gerade schon.')
        j = _lauf[mid] = dict(z='laeuft', schritt='Fängt an', t=time.time())

    def los():
        import werkstatt_rechenbuch as RB
        try:
            with RB.mit('Auftrag verlegen', _wort(dx, dy, seite), m.get('titel') or ''):
                _machen(m, dx, dy, j, a, _wort(dx, dy, seite))
            j.update(z='fertig', schritt='', ende=time.time())
        except Exception as e:
            print('verlegen %s: %s: %s' % (mid, type(e).__name__, str(e)[:500]), flush=True)
            j.update(z='fehler', fehler=str(e)[:260] if isinstance(e, (ValueError, RuntimeError)) else 'Das ging nicht. Es bleibt alles, wie es war.', ende=time.time())
    threading.Thread(target=los, daemon=True, name='verlegen').start()
    return dict(verlegen=dict(mappe=mid, lauf=_zeig(mid)))

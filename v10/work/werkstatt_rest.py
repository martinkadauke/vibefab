"""vibeFab: the board that is left over stays a workpiece. Leftover boards at the end of a job can be marked as workpieces so they are not thrown away. They must already have the cut-out holes as CAD, or better as a mathematical equation, and a workpiece that had an ID before keeps the same ID afterwards.

  waechter()          notes every file that ran to its end, with the folder of just that version (a newer one takes its name later), and has the rest of a finished order reckoned (rest_form.py, compute server)
  kurz(mid)           for the order's page and the mill's card: None · rechnet · frage (keep it?) · da (it is in the stock) · weg
  tat('behalten'|'weg'|'zurueck', {mappe})
  gelaufen(mid)       the files that have cut into the present board of this order

A board out of the stock changes by itself, for it did change: same name, same number, one more line in its story. A board nobody has entered becomes a new one when the user says so. What cannot be told from the paths (the
order lies on the sacrificial plate itself, work on the 4th axis) is left alone."""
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
import kontur as K
import werkstatt_ablage as ABLAGE
import werkstatt_bestand as B
import werkstatt_fraese as F
import werkstatt_vibemill as V

DATEI, BUCH = 'rest.json', 'gefraest.jsonl'
FASSUNG = 1          # (rest_form.py answers differently: count up)
HIER = Path(__file__).resolve().parent
_lock = threading.RLock()
_jetzt, _fehler = {}, {}
FARBE = (('massaranduba|padouk|mahagoni|teak|bangkirai', '#7a3a26'), ('nuss', '#6b4a35'), ('eiche', '#c09a68'), ('buche|kirsch|erle', '#cf9f74'), ('birke|sperrholz|multiplex|pappel|ahorn|linde|esche', '#e2c79b'), ('kiefer|fichte|tanne|leimholz', '#e6c48a'),
         ('mdf|hdf', '#cdb48c'), ('fr4|platine', '#4b7f56'), ('alu|stahl', '#b9bec4'), ('messing', '#c9a646'), ('kupfer', '#c47a52'), ('acryl|plexi', '#dfe9ee'), ('kork', '#c7a27a'))


def _lies():
    try:
        return dict(json.loads(ABLAGE.werkstatt(DATEI).read_text(encoding='utf-8')))
    except (OSError, ValueError, TypeError):
        return {}


def _merk(mid, **k):
    with _lock:
        d = _lies()
        e = dict(d.pop(mid, {}), **k)
        d[mid] = {q: v for q, v in e.items() if v is not None}
        z = ABLAGE.werkstatt(DATEI)
        z.parent.mkdir(parents=True, exist_ok=True)
        t = z.with_suffix('.tmp')
        t.write_text(json.dumps(dict(list(d.items())[-300:]), ensure_ascii=False), encoding='utf-8')
        os.replace(t, z)


# ---------------------------------------------------------------- what has cut into it
def _von(mid):
    """since when the present board of this order lies there: a new one, when the user began anew (werkstatt_reihe)"""
    import werkstatt_reihe as R
    n = R.seit(mid)
    try:
        return time.mktime(time.strptime(n, '%Y-%m-%d %H:%M')) if n else 0
    except ValueError:
        return 0


def _buchen(e):
    with open(ABLAGE.werkstatt(BUCH), 'a', encoding='utf-8') as h:
        h.write(json.dumps(e, ensure_ascii=False) + '\n')


def _zeilen():
    try:
        z = ABLAGE.werkstatt(BUCH).read_text(encoding='utf-8').splitlines()
    except OSError:
        return []
    out = []
    for x in z:
        try:
            out.append(json.loads(x))
        except ValueError:
            pass
    return out


def _nas(m):
    """the folder this version of the order was made in, or the mill's own copy of it"""
    q = BL.weg(m)
    return q if q.startswith('Projects/') else 'CNC/%s/makera' % m['id']


def _blaetter(m):
    """{file: how the board lies for it} of the jobs that really are cut out of the order's board"""
    import werkstatt_opferstueck as OP
    alle = {b['datei']: b for b in OP.blaetter(m['id'])}
    je = {}
    for b in alle.values():
        k = tuple(round(v) for v in b['stock'][:2])
        je[k] = je.get(k, 0) + 1
    haupt = max(je, key=je.get) if je else None
    return {d: b for d, b in alle.items() if tuple(round(v) for v in b['stock'][:2]) == haupt and not b.get('platte')}


def gelaufen(m):
    """[{datei, nas, ecke, seite, stock}] in the order they ran, each file as it was then"""
    mid, ab, out = m['id'], _von(m['id']), {}
    for e in _zeilen():
        if e.get('mappe') == mid and e.get('t', 0) > ab:
            out.pop(e['datei'], None)
            out[e['datei']] = {k: e[k] for k in ('datei', 'nas', 'ecke', 'seite', 'stock')}
    bl = _blaetter(m)
    lage = BL.seiten({d: b['seite'] for d, b in bl.items()})
    for j in m.get('jobs') or []:          # (milled before this book was kept)
        g = j.get('gefraest') or {}
        if j.get('datei') in bl and j['datei'] not in out and g.get('zeit') and g.get('aktuell', True):
            b = bl[j['datei']]
            out[j['datei']] = dict(datei=j['datei'], nas=_nas(m), ecke=b['ecke'], seite=lage.get(j['datei'], 'A'), stock=b['stock'])
    return [e for e in sorted(out.values(), key=lambda e: F.folge(e['datei']))]


def fertig(m):
    """is the board done with? Every job that is cut has run; what is left is work by hand"""
    j = [x for x in m.get('jobs') or [] if not x.get('extern')]
    return bool(j) and all((x.get('gefraest') or {}).get('zeit') for x in j)


# ---------------------------------------------------------------- the reckoning
def _eingabe(m):
    l = gelaufen(m)
    if not l:
        return None
    letzte = l[-1]
    bits = {str(b['t']): dict(d=b.get('d'), typ=b.get('typ'), winkel=b.get('winkel')) for b in m.get('bits') or [] if b.get('t') is not None and b.get('d')}
    da = [dict(art='kontur', seite='oben', tiefe=0, zug=[[round(p[0], 3), round(p[1], 3), 0] for p in u]) for u in BL.loecher(m, letzte['datei'])]
    return dict(stock=letzte['stock'], heim=letzte['seite'], da=da, dateien=[dict(pfad='/nas/%s/%s' % (e['nas'], e['datei']), name=e['datei'], seite=e['seite'], ecke=e['ecke'], werkzeuge=bits) for e in l])


def _ort(ein):
    return ABLAGE.zwischen('rest', hashlib.sha256(json.dumps([ein, FASSUNG], sort_keys=True).encode()).hexdigest()[:24] + '.json')


def _ergebnis(m):
    """-> (what is left, its reckoning's name); None while it is not reckoned"""
    ein = _eingabe(m)
    if not ein:
        return None, ''
    o = _ort(ein)
    try:
        return json.loads(o.read_text(encoding='utf-8')), o.stem
    except (OSError, ValueError):
        return None, o.stem


def rechne(m):
    """on the compute server; waits for it"""
    ein = _eingabe(m)
    if not ein:
        raise ValueError('Aus diesem Brett wurde noch nichts gefräst.')
    o, work = _ort(ein), ABLAGE.arbeit('rest')
    try:
        import werkstatt_zeit
        werkstatt_zeit.packe(work, 'rest_form.py')
        (work / 'ein.json').write_text(json.dumps(dict(ein, code='vm')), encoding='utf-8')
        etikett = [x for k, v in (('projekt', m.get('projekt') or 'Werkstatt'), ('titel', m.get('titel') or ''), ('job', 'Was vom Brett bleibt'), ('zweck', 'Rest vom Brett'), ('quelle', 'vibefab'), ('ruf', 'rest|%s' % m['id'])) for x in ('--etikett', '%s=%s' % (k, str(v)[:200 if k == 'ruf' else 70]))]
        r = subprocess.run([os.environ.get('RK', 'rk'), 'lauf', '--umgebung', 'cam-py312', '--nas', 'Projects', '--nas', 'CNC', '--dateien', '.', '--rang', '3', '--ram', '4', '--kerne', '1', '--zeit', '20', '--ergebnis', 'aus', *etikett,
                            '--', 'sh', '-c', 'mkdir -p aus && python3 rest_form.py ein.json aus/rest.json'], cwd=work, capture_output=True, text=True, timeout=3600, stdin=subprocess.DEVNULL)
        a = json.loads((work / 'aus' / 'rest.json').read_text(encoding='utf-8')) if (work / 'aus' / 'rest.json').is_file() else None
        if not a:
            raise RuntimeError(' '.join((r.stdout + r.stderr).split())[-400:])
        o.parent.mkdir(parents=True, exist_ok=True)
        o.write_text(json.dumps(a), encoding='utf-8')
        return a
    finally:
        shutil.rmtree(work, ignore_errors=True)


def lohnt(a):
    """worth keeping, or only a frame?"""
    return bool(a and a.get('merkmale') and a.get('teile') and min(a['frei'][2:]) >= 25 and a['frei'][2] * a['frei'][3] >= 3000)


# ---------------------------------------------------------------- into the stock
def _dreh(zug, seite, grad, wende, l, b, dx, dy):
    if wende:
        zug, seite = K.spiegeln(zug, b), {'oben': 'unten', 'unten': 'oben'}.get(seite, seite)
    return K.schieben(K.drehen(zug, grad, l, b), dx, dy), seite


def _als_zug(q):
    if q['art'] == 'kontur':
        return q['zug']
    if q['art'] == 'loch':
        return [[q['x'] + q['d'] / 2, q['y'], 1], [q['x'] - q['d'] / 2, q['y'], 1]]
    if q['art'] in ('ausschnitt', 'nut'):
        return K.rechteck(q['x'], q['y'], q['l'], q['b'])
    return None


def _mitte(zug):
    x0, y0, x1, y1 = K.kasten(zug)
    return (x0 + x1) / 2, (y0 + y1) / 2, abs(K.flaeche(zug))


def lage(f, ein, vorschlag=None):
    """how the order's board lay, seen from the piece in the stock: (degrees, turned over?, x, y). What tells it are the holes both know; without any, where the search for a place has put it"""
    l, b, _ = ein['stock']
    L, W = f.get('l') or l, f.get('b') or b
    mein = [_mitte(_als_zug(q)) for q in f.get('merkmale') or [] if _als_zug(q) and not q.get('tiefe')]
    best = None
    if mein and ein['da']:
        for grad in (0, 180, 90, 270):
            ql, qb = (l, b) if grad in (0, 180) else (b, l)
            for wende in (False, True):
                for dx, dy in {(0.0, 0.0), (L - ql, 0.0), (0.0, W - qb), (L - ql, W - qb)} if abs(L - ql) > 1.5 or abs(W - qb) > 1.5 else ((0.0, 0.0),):
                    s = 0.0
                    for q in ein['da']:
                        x, y, a = _mitte(_dreh(q['zug'], 'oben', grad, wende, l, b, dx, dy)[0])
                        s += min(((x - u) ** 2 + (y - v) ** 2) ** .5 + abs(a - w) ** .5 / 4 for u, v, w in mein)
                    if best is None or s < best[0] - .5:
                        best = (s, grad, wende, dx, dy)
        if best and best[0] < 6 * len(ein['da']):
            return best[1:]
    v = vorschlag or {}
    return (v.get('dreh') or 0, False, float(v.get('x') or 0), float(v.get('y') or 0))


def _ins_stueck(f, ein, a, m, vorschlag=None):
    """the piece's shape with what this order has taken out of it"""
    grad, wende, dx, dy = lage(f, ein, vorschlag)
    l, b, _ = ein['stock']
    neu = []
    for q in a['merkmale']:
        z, seite = _dreh(_als_zug(q), q['seite'], grad, wende, l, b, dx, dy)
        k = K.kreis(z, .05) if q['art'] == 'loch' else None
        neu.append(dict(dict(art='loch', x=k[0], y=k[1], d=q['d'], l=0, b=0, ecke='') if k else dict(art='kontur', zug=z), seite=seite, tiefe=q['tiefe'], text=str(m.get('werkstueck') or m.get('titel') or '')[:40], mappe=m['id'], sicher=True))
    return dict(f, merkmale=[q for q in f.get('merkmale') or [] if q.get('mappe') != m['id']] + neu)          # (reckoned again: in place of what it said before)


def _stueck(m):
    """the piece of the stock this order is made of, when the user (or the search) named one"""
    import werkstatt_aufbau as AU
    return AU.gewaehlt(m['id'])


def uebernehmen(m, neu=True):
    """puts what is left into the stock -> the piece. neu: also when nobody has entered this board before"""
    import werkstatt_aufbau as AU
    import werkstatt_werkstueck as WS
    a, wer = _ergebnis(m)
    if not a:
        a = rechne(m)
        wer = _ergebnis(m)[1]
    ein, t = _eingabe(m), _stueck(m)
    satz = '%s herausgefräst' % (m.get('titel') or 'Ein Teil')
    if t:
        if (t.get('menge') or 1) > 1:          # (one of several alike: this one is not alike any more)
            B.speichern(t['id'], t['art'], dict(menge=t['menge'] - 1), von_selbst=True)
            x = B.speichern(None, 'werkstueck', dict(name='', material=t.get('material') or '', farbe=t.get('farbe') or '', ort=t.get('ort') or '', notiz=t.get('notiz') or ''), von_selbst=True)
            t = B.aendern(x['id'], form=t['form'], entwurf=False, komplett=True)
        vorher, r = t.get('form') or {}, AU._weg(m)[0]
        form = _ins_stueck(vorher, ein, a, m, ((r or {}).get('stuecke') or {}).get(t['id']))
    elif not neu:
        return None
    else:
        stoff = AU._nur_stoff(m.get('material') or '') or 'Holz'
        farbe = next((h for w, h in FARBE if re.search(w, m.get('material') or '', re.I)), '#cda97a')
        t = B.speichern(None, 'werkstueck', dict(name='', material=stoff, farbe=farbe), von_selbst=True)
        vorher = None
        form = _ins_stueck(dict(form='platte', l=ein['stock'][0], b=ein['stock'][1], h=ein['stock'][2], d=0, wand=0, umriss=[], merkmale=[dict(q, text='War schon da', sicher=True) for q in ein['da']]), dict(ein, da=[]), a, m)
    geschichte = [g for g in t.get('geschichte') or [] if g.get('mappe') != m['id']] + [dict(t=round(time.time()), text=satz, mappe=m['id'])]
    t = B.aendern(t['id'], form=WS.pruefen(form), entwurf=False, komplett=True, cad=None, render=None, geschichte=geschichte[-30:])
    _merk(m['id'], z='da', t=round(time.time()), ding=t['id'], neu=vorher is None, vorher=vorher, wer=wer)
    WS.nachziehen()
    B.starte(lambda: WS._render(t['id']))
    return t


def _zurueck(mid):
    e = _lies().get(mid) or {}
    if e.get('z') == 'da':
        import werkstatt_werkstueck as WS
        try:
            if e.get('neu'):
                B.weg(e['ding'])
            elif e.get('vorher'):
                t = B.finde(e['ding'])
                B.aendern(e['ding'], form=e['vorher'], cad=None, render=None, geschichte=[g for g in t.get('geschichte') or [] if g.get('mappe') != mid])
                WS.nachziehen()
        except LookupError:
            pass
    with _lock:
        d = _lies()
        d.pop(mid, None)
        ABLAGE.werkstatt(DATEI).write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')


# ---------------------------------------------------------------- the pages
def _mappe(mid):
    m = next((q for q in F._leise('/api/mappen', 45, []) or [] if q.get('id') == mid), None)
    if not m or str(mid).startswith('hand/'):
        raise LookupError('Diesen Auftrag gibt es nicht mehr.')
    return m


def _bild(form, farbe):
    return dict(form={k: form.get(k) for k in ('form', 'l', 'b', 'h', 'd', 'wand', 'umriss', 'merkmale')}, farbe=farbe)


def kurz(mid):
    """for the order's page and the mill's card. Never slow: what is not reckoned yet is reckoned by the watcher"""
    try:
        m = _mappe(mid)
        e = _lies().get(mid) or {}
        if e.get('z') == 'da':
            t = B.finde(e['ding'])
            return dict(z='da', id=t['id'], name=t['name'], nr=t.get('nr') or '', text=_sagt(t['form']), **_bild(t['form'], t.get('farbe') or ''))
        if e.get('z') == 'weg':
            return dict(z='weg')
        if not fertig(m):
            return None
        a, _ = _ergebnis(m)
        if not a:
            return dict(z='rechnet') if mid in _jetzt or mid not in _fehler else None
        if not lohnt(a):
            return None
        ein, t = _eingabe(m), _stueck(m)
        f = _ins_stueck(t['form'], ein, a, m) if t else _ins_stueck(dict(form='platte', l=ein['stock'][0], b=ein['stock'][1], h=ein['stock'][2], merkmale=ein['da']), dict(ein, da=[]), a, m)
        farbe = (t or {}).get('farbe') or next((h for w, h in FARBE if re.search(w, m.get('material') or '', re.I)), '#cda97a')
        return dict(z='frage', name=t['name'] if t else '', text='Größtes freies Stück %s × %s mm' % tuple(_mm(v) for v in a['frei'][2:]), **_bild(f, farbe))
    except (LookupError, OSError, ValueError, KeyError, TypeError, RuntimeError) as x:
        print('rest %s: %s: %s' % (mid, type(x).__name__, str(x)[:200]), flush=True)
        return None


def _mm(v):
    return ('%g' % round(v, 1)).replace('.', ',')


def _sagt(f):
    n = sum(1 for q in f.get('merkmale') or [] if q['art'] in ('kontur', 'ausschnitt') and not q.get('tiefe'))
    return '%s × %s × %s mm%s' % (_mm(f.get('l') or 0), _mm(f.get('b') or 0), _mm(f.get('h') or 0), ', %d Ausschnitt%s' % (n, '' if n == 1 else 'e') if n else '')


def tat(was, d):
    mid = str(d.get('mappe') or '')
    m = _mappe(mid)
    if was == 'behalten':
        uebernehmen(m)
    elif was == 'weg':
        e = _lies().get(mid) or {}
        if e.get('z') == 'da':          # (in the stock already, and now in the bin after all)
            B.weg(e['ding'])
        _merk(mid, z='weg', t=round(time.time()), neu=None, vorher=None)
    elif was == 'zurueck':
        e = _lies().get(mid) or {}
        if e.get('z') == 'weg' and e.get('ding'):
            try:
                B.zurueck(e['ding'])
            except LookupError:
                pass
        _zurueck(mid)
    else:
        raise ValueError('Das gibt es hier nicht.')
    return dict(rest=kurz(mid))


# ---------------------------------------------------------------- the watcher
_zuletzt, _geschaut = {}, set()


def _notiere():
    """a file has run to its end: which one, out of which folder, and how the board lay"""
    l = (F._leise('/api/status', 5, {}) or {}).get('lauf') or {}
    if l.get('status') in ('laeuft', 'pause', 'gestartet'):
        _zuletzt.update(k=(l.get('mappe'), l.get('datei')))
        return
    k = (l.get('mappe'), l.get('datei'))
    if l.get('status') != 'fertig' or _zuletzt.get('k') != k or not k[0] or str(k[0]).startswith('hand/'):
        return
    _zuletzt.clear()
    m = _mappe(k[0])
    bl = _blaetter(m)
    b = bl.get(k[1])
    if b:
        _buchen(dict(t=round(time.time()), mappe=k[0], datei=k[1], nas=_nas(m), ecke=b['ecke'], seite=BL.seiten({d: q['seite'] for d, q in bl.items()}).get(k[1], 'A'), stock=b['stock']))


def _nachtragen():
    """the runs of the last two days that nobody wrote down: vibeFab was just taking on new pages when they ended (it looks only while it runs). Where the board lay is said by the version that held then"""
    import werkstatt_opferstueck as OP
    import werkstatt_reihe as R
    import werkstatt_stelle as ST
    jetzt, da, n = time.time(), _zeilen(), 0
    for m in F._leise('/api/mappen', 45, []) or []:
        if not str(m.get('id')).startswith('_bereit/'):
            continue
        for j in R._jobs(m):
            g = R._roh(j).get('gefraest') or {}
            t = R._sek(R._iso(g.get('zeit')))
            k = (m['id'], j.get('datei'), g.get('zeit'))
            if not t or not 180 < jetzt - t < 172800 or k in _geschaut or any(e.get('mappe') == k[0] and e.get('datei') == k[1] and abs(e.get('t', 0) - t) < 900 for e in da):
                continue
            _geschaut.add(k)
            try:
                f = next((f for f in reversed(ST._fassungen(m['id'])) if f['t'] < t and k[1] in f['dateien']), None)
                import werkstatt_fassungen as FA
                o = FA._ordner(f['quelle']) if f else None
                bl = {q['datei']: q for q in OP.blaetter_aus(json.loads((o / 'einrichten.json').read_text(encoding='utf-8')))} if o else {}
            except (OSError, ValueError, LookupError, TypeError):
                continue
            b = bl.get(k[1])
            if b and not b['platte']:
                lage = BL.seiten({d: q['seite'] for d, q in bl.items() if not q['platte']})
                _buchen(dict(t=round(t), mappe=k[0], datei=k[1], nas=o.relative_to(F.V.NAS).as_posix(), ecke=b['ecke'], seite=lage.get(k[1], 'A'), stock=b['stock'], nach=round(jetzt)))
                n += 1
    return n


def _naechste():
    """a finished order whose rest nobody has reckoned yet; the last three weeks"""
    e = _lies()
    for m in sorted(F._leise('/api/mappen', 45, []) or [], key=lambda m: -F._datum(m.get('erstellt'))):
        if str(m.get('id')).startswith('hand/') or m['id'] in e or time.time() - F._datum(m.get('erstellt')) > 21 * 86400 or time.time() - _fehler.get(m['id'], 0) < 21600 or not fertig(m):
            continue
        a, wer = _ergebnis(m)
        if a is None and wer:
            return m
        if a and lohnt(a) and _stueck(m):          # (out of the user's stock: it has changed, whether the user says so or not)
            uebernehmen(m, neu=False)
    return None


def nochmal(mid):
    _fehler.pop(mid, None)


def _wachen():
    time.sleep(40)
    n = 0
    while True:
        try:
            _notiere()
            if n % 6 == 0:          # (what a job has bored into the sacrificial piece is in it half a minute later, whichever page is open)
                import werkstatt_opferstueck
                werkstatt_opferstueck._nachsehen()
            if n % 12 == 0:
                _nachtragen()
                m = _naechste()
                if m:
                    _jetzt[m['id']] = time.time()
                    try:
                        a = rechne(m)
                        print('rest: %s: %d Merkmale, %s' % (m['id'], len(a['merkmale']), 'lohnt' if lohnt(a) else 'lohnt nicht'), flush=True)
                    except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as x:
                        _fehler[m['id']] = time.time()
                        print('rest: %s: %s: %s' % (m['id'], type(x).__name__, str(x)[:300]), flush=True)
                    finally:
                        _jetzt.pop(m['id'], None)
        except (LookupError, RuntimeError, ValueError, KeyError, TypeError, OSError) as x:
            print('rest: %s: %s' % (type(x).__name__, str(x)[:200]), flush=True)
        n += 1
        time.sleep(5)


def waechter():
    V.sobald_da(lambda: threading.Thread(target=_wachen, name='rest', daemon=True).start())

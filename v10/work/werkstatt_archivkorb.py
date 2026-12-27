"""vibeFab: prints put aside or deleted out of the print archive.

  archivieren(ids, an)     out of the list into "Archiviert", or back
  weg(ids)                 into the bin: its file, its recording and its time lapse in the history move to 3DPrint/_papierkorb. What lies in a project's folder belongs to the project and stays there
  zurueck(keys), endgueltig(keys)      only by the user's tap
  korb()                   what lies in the bin          zaehlt()   {archiv, korb}: how many
  fort(entries)            the archive leaves these out (werkstatt_archiv._zusammen)          beiseite(entry)   is it put aside?

What was printed stays printed: the spools' consumption is reckoned from the printer's log, not from this list. An entry is known by its runs, not by its number: printed once more, it is there again."""
import json
import os
import shutil
import threading
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE

DATEI = ABLAGE.werkstatt('archivkorb.json')
_lock, _merk = threading.RLock(), dict(t=None, d=None)


def _lies():
    try:
        t = DATEI.stat().st_mtime_ns
        if _merk['t'] != t:
            _merk.update(t=t, d=json.loads(DATEI.read_text(encoding='utf-8')))
    except FileNotFoundError:
        return dict(archiv=[], korb=[], immer=[])
    except (OSError, ValueError) as e:
        print('archivkorb: %s' % str(e)[:160], flush=True)
    return _merk['d'] or dict(archiv=[], korb=[], immer=[])


def _schreib(d):
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATEI.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    os.replace(tmp, DATEI)
    _merk['t'] = None


def _spur(r):
    """which run it is, whatever file belongs to it"""
    import werkstatt_archiv as A
    return '%s|%d|%s' % (r['drucker'], round(r['t']), A.schlicht(r['roh']))


def _spuren(x):
    return [_spur(r) for r in x['laeufe']]


def fort(l):
    d = _lies()
    weg = set(d.get('immer') or []) | {s for e in d['korb'] for s in e['laeufe']}
    return [x for x in l if not all(s in weg for s in _spuren(x))] if weg else l


def geloescht(r):
    """is this run's print in the bin, or gone? (then nobody fetches its recording from the printer again)"""
    d = _lies()
    return _spur(r) in set(d.get('immer') or []) | {s for e in d['korb'] for s in e['laeufe']}


def beiseite(x):
    a = set(_lies()['archiv'])
    return bool(a) and all(s in a for s in _spuren(x))


def ohne_datei(x):
    """there is no print file for it, and none will come any more: all that is left is that it was printed, or its recording. It can never be printed again from here. What has a file is not among them, however hard it is to read: that is no certainty"""
    return not x.get('datei') and not x.get('nur') and x['laeufe'][0]['z'] != 'laeuft' and time.time() - x['laeufe'][0]['t'] > 2 * 86400


def zaehlt():
    import werkstatt_archiv as A
    return dict(ohne=sum(ohne_datei(x) and not beiseite(x) for x in A._lage['e'] or []), archiv=sum(beiseite(x) for x in A._lage['e'] or []) if _lies()['archiv'] else 0, korb=len(_lies()['korb']))


def _echt():
    """a test runs on a copy of the data, but sees the real folders on the NAS: there nothing may ever be moved or deleted"""
    import werkstatt_push
    if werkstatt_push.kopie() and str(ABLAGE.NAS).startswith('/mnt/'):
        raise ValueError('Nur eine Kopie der Daten: hier wird keine Datei bewegt.')


def _alle(ids):
    import werkstatt_archiv as A
    return [A.finde(str(i)) for i in dict.fromkeys(ids or [])][:500]


def archivieren(ids, an=True):
    with _lock:
        d, s = _lies(), {q for x in _alle(ids) for q in _spuren(x)}
        _schreib(dict(d, archiv=sorted(set(d['archiv']) | s if an else set(d['archiv']) - s)))
    return zaehlt()


def _frisch():
    import werkstatt_archiv as A
    import werkstatt_dateien as D
    with A._lock:
        A._lage['t'] = 0
    if 'index' in D._merk:
        D._merk['index']['t'] = 0


def _dateien(x):
    """what of it lies in the history, and only there: files of a project belong to the project"""
    import werkstatt_film as FI
    out = []
    for r in x['laeufe']:
        for w in (r.get('datei'), r.get('film')):
            if w and str(w).startswith('3DPrint/history/') and (ABLAGE.NAS / w).is_file():
                out.append(w)
        if r.get('film'):
            z = FI._druckziel(r['film'])
            out += [f.relative_to(ABLAGE.NAS).as_posix() for f in (z, z.with_suffix('.jpg'), z.with_suffix('.json')) if f.is_file()]
    return list(dict.fromkeys(out))


def weg(ids):
    import werkstatt_archiv as A
    import werkstatt_meldungen as M
    druckt = A.schlicht((M.drucker() or {}).get('name') or '') if (M.drucker() or {}).get('z') in M.DRUCKT else ''
    with _lock:
        for x in _alle(ids):
            if druckt and any(A.schlicht(r['roh']) == druckt and not r['e'] for r in x['laeufe']):
                raise ValueError('%s druckt gerade. Lösch es, wenn es fertig ist.' % x['name'])
            t, dateien = time.time(), _dateien(x)
            key = '%x' % time.time_ns()
            if dateien:
                _echt()
            bew = []
            try:
                for w in dateien:
                    nach = '3DPrint/_papierkorb/%s/%s' % (key, w.split('/', 1)[1])
                    (ABLAGE.NAS / nach).parent.mkdir(parents=True, exist_ok=True)
                    os.rename(ABLAGE.NAS / w, ABLAGE.NAS / nach)
                    bew.append([w, nach])
            except OSError as e:          # (all or nothing)
                for w, nach in reversed(bew):
                    os.rename(ABLAGE.NAS / nach, ABLAGE.NAS / w)
                print('archivkorb %s: %s' % (x['name'], e), flush=True)
                raise ValueError('Die Dateien lassen sich gerade nicht verschieben. Es ist nichts gelöscht.') from None
            try:
                _bild(key).parent.mkdir(parents=True, exist_ok=True)
                _bild(key).write_bytes(_foto(x))
            except (OSError, LookupError, ValueError):
                pass
            d = _lies()
            _schreib(dict(d, korb=[dict(key=key, name=x['name'], platte=x.get('platte'), t=round(t), gedruckt=round(x['laeufe'][0]['t']), laeufe=_spuren(x), dateien=bew), *d['korb']]))
            print('archivkorb: %s, %d Dateien' % (x['name'], len(bew)), flush=True)
        with A._lock:
            A._lage['e'] = fort(A._lage['e'])
    _frisch()
    return zaehlt()


def _foto(x):
    import werkstatt_archiv as A
    import werkstatt_schaubild as S
    s = A.schau(x)
    if s and s.get('foto'):
        return S.bild(s['mappe'], s['datei'], 0, klein=True)[1]
    return A.bild(x['id'], 'k')[1]


def _bild(key):
    return ABLAGE.werkstatt('archivkorb') / (str(key) + '.bild')


def bild(key):
    f = _bild(key)
    if not str(key).isalnum() or not f.is_file():
        raise LookupError('Dieses Bild gibt es nicht.')
    b = f.read_bytes()
    return 'image/webp' if b[8:12] == b'WEBP' else 'image/jpeg', b


def korb():
    return [dict(key=e['key'], name=e['name'], platte=e.get('platte'), t=e['t'], gedruckt=e.get('gedruckt'), foto='/werkstatt/bild?was=archivkorb&k=' + e['key'] if _bild(e['key']).is_file() else '') for e in _lies()['korb']]


def _holen(keys):
    l = [e for e in _lies()['korb'] if e['key'] in {str(k) for k in keys or []}]
    if not l:
        raise LookupError('Das liegt nicht mehr im Papierkorb.')
    return l


def zurueck(keys):
    with _lock:
        for e in _holen(keys):
            if e['dateien']:
                _echt()
            for w, nach in e['dateien']:
                if (ABLAGE.NAS / nach).is_file() and not (ABLAGE.NAS / w).exists():
                    (ABLAGE.NAS / w).parent.mkdir(parents=True, exist_ok=True)
                    os.rename(ABLAGE.NAS / nach, ABLAGE.NAS / w)
            _leer(e)
            d = _lies()
            _schreib(dict(d, korb=[q for q in d['korb'] if q['key'] != e['key']]))
    _frisch()
    return zaehlt()


def endgueltig(keys):
    with _lock:
        for e in _holen(keys):
            if e['dateien']:
                _echt()
            for _, nach in e['dateien']:
                f = ABLAGE.NAS / nach
                if '/_papierkorb/%s/' % e['key'] in nach:
                    f.unlink(missing_ok=True)
            _leer(e)
            _bild(e['key']).unlink(missing_ok=True)
            d = _lies()
            _schreib(dict(d, korb=[q for q in d['korb'] if q['key'] != e['key']], immer=sorted({*(d.get('immer') or []), *e['laeufe']})))
    return zaehlt()


def _leer(e):
    """its empty folders in the bin go"""
    o = ABLAGE.NAS / '3DPrint' / '_papierkorb' / e['key']
    if o.is_dir() and not any(f.is_file() for f in o.rglob('*')):
        shutil.rmtree(o, ignore_errors=True)


def tat(was, d):
    ids, keys = [str(i) for i in d.get('ids') or []], [str(k) for k in d.get('keys') or []]
    if was in ('archivieren', 'auspacken'):
        return dict(neben=archivieren(ids, was == 'archivieren'))
    if was == 'weg':
        return dict(neben=weg(ids))
    if was == 'zurueck':
        return dict(neben=zurueck(keys), korb=korb())
    return dict(neben=endgueltig(keys), korb=korb())

"""vibeFab: deleting a project takes all of it, and can be taken back. A project has two halves: what vibeFab keeps of it (its chat, its model: a row in the database), and its folder on the NAS (print files, orders, boards, films).
Deleting used to take the first half only. The folder that was left became a project again by itself, without its model, and could not be deleted at all.

  weg(id)          every kind: a project made here, one that is a folder, one out of Bambu Studio -> what lies in the bin now. Its folder moves to Projects/_papierkorb, nothing is lost
  liste()          what lies there          zurueck(key)   all of it is back where it was          endgueltig(key)   now it is really gone
  pids()           the projects made here that lie in the bin: no list shows them (projects.projects)"""
import json
import os
import shutil
import threading
import time

import werkstatt_ablage as ABLAGE

NAME = '_papierkorb'          # (Below Projects/; every look through the user's folders passes it by.)
_lock, _merk = threading.RLock(), {'t': None, 'd': dict(l=[], immer=[])}


def _datei():
    return ABLAGE.werkstatt('papierkorb.json')


def _korb():
    return ABLAGE.NAS / 'Projects' / NAME


def _lies():
    try:
        t = _datei().stat().st_mtime_ns
        if _merk['t'] != t:
            d = json.loads(_datei().read_text(encoding='utf-8'))
            _merk.update(t=t, d=dict(l=d.get('l') or [], immer=d.get('immer') or []))
    except FileNotFoundError:
        return dict(l=[], immer=[])
    except (OSError, ValueError) as e:
        print('papierkorb: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
    return _merk['d']


def _schreib(d):
    f = _datei()
    f.parent.mkdir(parents=True, exist_ok=True)
    t = f.with_suffix('.tmp')
    t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(t, f)
    _merk['t'] = None


def _echt():
    """A test runs on a copy of the data, but sees the real folders on the NAS: there nothing may ever be moved or deleted."""
    import werkstatt_push
    if werkstatt_push.kopie() and str(ABLAGE.NAS).startswith('/mnt/'):
        raise ValueError('Nur eine Kopie der Daten: hier wird kein Ordner bewegt.')


def ordner():
    """the folders of what is deleted: what lies in the bin, and what is gone for good (an order at the mill may still be there). A new project under an old name is a new one"""
    d, n = _lies(), ABLAGE._namen()
    lebt = set(n['projekte'].values())
    return {e['ordner'] for e in d['l'] if e.get('ordner')} | {o for o in (*n['frueher'], *d['immer']) if o and not o.startswith('druck:') and o not in lebt and not (ABLAGE.NAS / 'Projects' / o).is_dir()}


def reste():
    """Deleting used to take only vibeFab's own half; the folder stayed, and came back as a project of its own that nobody could get rid of. Those lie in the bin from now on, where they are: nothing is moved."""
    with _lock:
        d, n = _lies(), ABLAGE._namen()
        da, lebt = {e.get('ordner') for e in d['l']}, set(n['projekte'].values())
        neu = [dict(key='%x' % (int(time.time() * 1000) + i), name=o.replace('_', ' '), ordner=o, korb='', hier=True, pids=[], bambu='', t=round(time.time()), archiviert=False) for i, o in enumerate(n['frueher'])
               if o not in da and o not in lebt and (ABLAGE.NAS / 'Projects' / o).is_dir()]
        if neu:
            _schreib(dict(d, l=[*d['l'], *neu]))
            print('papierkorb: übrige Ordner gelöschter Projekte: ' + ', '.join(e['ordner'] for e in neu), flush=True)
            _frisch()


def pids():
    return {p for e in _lies()['l'] for p in e.get('pids') or []}


def bambu():
    """out of Bambu Studio: they are only prints of the history put together. In the bin or gone, the history keeps its prints"""
    d = _lies()
    return {e['bambu'] for e in d['l'] if e.get('bambu')} | set(d['immer'])


def _was(ident):
    """-> (name, folder or '', [ids of vibeFab's own half], key of a Bambu project or '')"""
    import projects as P
    import werkstatt_projekte as PR
    import werkstatt_uebernehmen as U
    if ident.startswith(PR.VOR):
        n = ident[len(PR.VOR):]
        if not PR._gibt(n):
            raise LookupError('Dieses Projekt gibt es nicht mehr.')
        if n.startswith('druck:'):
            import werkstatt_bambu
            return werkstatt_bambu.titel(werkstatt_bambu.finde(n)), '', [], n
        return PR._titel(n), n, _wer(n), ''
    if ident == P.BOARD:
        raise ValueError('Dieses Projekt bleibt.')
    with P.database() as db:
        name = P.project(db, ident)['name']
    o = U.zu(ident) or ABLAGE._namen()['projekte'].get(ident) or ''
    o = o if o and PR._gibt(o) else ''
    return name, o, list(dict.fromkeys([ident, *(_wer(o) if o else [])])), ''


def _wer(ordner):
    import werkstatt_uebernehmen as U
    return list(dict.fromkeys([p for p, e in U._da().items() if e.get('ordner') == ordner] + [p for p, n in ABLAGE._namen()['projekte'].items() if n == ordner]))


def _frisch():
    """every list is made anew with the next question"""
    import werkstatt_dateien as D
    import werkstatt_projektfilm as PF
    D._merk.pop('projekte', None)
    PF._merk['t'] = 0
    import werkstatt_projekte as PR
    PR._fort['t'] = 0
    for w in ('projekte_liste', 'index'):
        if w in D._merk:
            D._merk[w]['t'] = 0


def weg(ident, foto=b''):
    import projects as P
    import werkstatt_dateien as D
    import werkstatt_projekte as PR
    with _lock:
        ident = str(ident)
        name, ordner, wer, bk = _was(ident)
        druck, fraes = PR.an_der_arbeit()
        gemeint = {ident, *wer, *([PR.VOR + ordner] if ordner else [])}
        if gemeint & (druck | fraes):
            raise ValueError('Davon läuft gerade etwas auf einer Maschine. Lösch es, wenn es fertig ist.')
        t = time.time()
        e = dict(key='%x' % int(t * 1000), name=name, ordner=ordner, korb='', pids=wer, bambu=bk, t=round(t), archiviert=ordner in PR._weg() or bk in PR._weg())
        if ordner:
            _echt()
            ziel = _korb() / ('%s %s' % (ordner, time.strftime('%Y-%m-%d %H%M%S', time.localtime(t))))
            ziel.parent.mkdir(exist_ok=True)
            try:
                os.rename(ABLAGE.NAS / 'Projects' / ordner, ziel)
            except OSError as x:
                print('papierkorb %s: %s' % (ordner, x), flush=True)
                raise ValueError('Der Ordner lässt sich gerade nicht verschieben. Es ist nichts gelöscht.') from None
            e['korb'] = ziel.name
        d = _lies()
        _schreib(dict(d, l=[e, *d['l']]))
        with P.database() as db:
            for p in wer:
                try:
                    import project_queue
                    project_queue.stop(db, p)          # (its agent, should it be at work)
                    P.archive(db, p, True)
                except (LookupError, ValueError, OSError) as x:
                    print('papierkorb %s: %s' % (p, x), flush=True)
            db.commit()
        if foto:
            b = _bild(e['key'])
            b.parent.mkdir(parents=True, exist_ok=True)
            b.write_bytes(foto)
        raus = {ident, *gemeint}
        l = D._merk.get('projekte_liste') or {}
        l['d'] = [r for r in l.get('d') or [] if r['id'] not in raus]
        _frisch()
        print('papierkorb: %s (%s)' % (name, ordner or bk or wer), flush=True)
        return dict(e, id=ident)


def _bild(key):
    return ABLAGE.werkstatt('papierkorb') / (str(key) + '.jpg')


def bild(key):
    f = _bild(key)
    if not str(key).isalnum() or not f.is_file():
        raise LookupError('Dieses Bild gibt es nicht.')
    return 'image/jpeg', f.read_bytes()


def liste():
    return [dict(key=e['key'], name=e['name'], t=e['t'], foto='/werkstatt/bild?was=papierkorb&k=' + e['key'] if _bild(e['key']).is_file() else '') for e in _lies()['l']]


def _einer(key):
    e = next((e for e in _lies()['l'] if e['key'] == str(key)), None)
    if not e:
        raise LookupError('Das liegt nicht mehr im Papierkorb.')
    return e


def zurueck(key):
    import projects as P
    import werkstatt_projekte as PR
    with _lock:
        e = _einer(key)
        if e['korb']:
            _echt()
            von, nach = _korb() / e['korb'], ABLAGE.NAS / 'Projects' / e['ordner']
            if nach.exists():
                raise ValueError('Es gibt inzwischen ein neues Projekt mit diesem Namen.')
            if von.is_dir():
                os.rename(von, nach)
            else:
                print('papierkorb: %s fehlt' % von, flush=True)
        if e.get('hier'):          # (it never moved: from now on it is a project again)
            with ABLAGE._namen_aendern() as n:
                n['frueher'] = [o for o in n['frueher'] if o != e['ordner']]
        with P.database() as db:
            for p in e['pids']:
                try:
                    P.archive(db, p, False)
                except LookupError:
                    pass
            db.commit()
        _raus(e)
        for n in (e['ordner'], e['bambu']):          # (Back among the user's projects, not in the archive.)
            if n and n in PR._weg():
                try:
                    PR.archiv(n, False)
                except (LookupError, OSError):
                    pass
        return dict(key=e['key'], name=e['name'])


def _raus(e, **mehr):
    d = _lies()
    _schreib(dict(d, l=[x for x in d['l'] if x['key'] != e['key']], **mehr))
    _bild(e['key']).unlink(missing_ok=True)
    _frisch()


def endgueltig(key):
    import projects as P
    import werkstatt_uebernehmen as U
    with _lock:
        e = _einer(key)
        if e['korb'] or e.get('hier'):
            _echt()
        if e.get('hier'):
            von = ABLAGE.NAS / 'Projects' / e['ordner']
            if e['ordner'] and '/' not in e['ordner'] and not e['ordner'].startswith(('.', '_')) and von.is_dir() and not von.is_symlink():
                e = dict(e, korb='%s %s' % (e['ordner'], time.strftime('%Y-%m-%d %H%M%S')))
                _korb().mkdir(parents=True, exist_ok=True)
                os.rename(von, _korb() / e['korb'])
        with P.database() as db:
            for p in e['pids']:
                try:
                    P.archive(db, p, True)
                    db.commit()
                    P.delete(db, p)
                except LookupError:
                    pass
        with U._lock:
            d = U._da()
            if any(d.pop(p, None) for p in list(e['pids'])):
                t = U.DATEI.with_suffix('.tmp')
                t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
                os.replace(t, U.DATEI)
        if e['korb']:
            f = _korb() / e['korb']
            if f.parent == _korb() and f.name not in ('', '.', '..') and '/' not in e['korb'] and f.is_dir() and not f.is_symlink():          # (nothing but what lies in the bin)
                shutil.rmtree(f, ignore_errors=True)
        _raus(e, immer=list(dict.fromkeys([*_lies()['immer'], *(x for x in (e['bambu'], e['ordner']) if x)])))
        return dict(key=e['key'], name=e['name'])

"""Whose print is that? The one place that says so: for the page of a project, its films, its pictures and the archive.

Each of them used to have its own way. The page of a project went by the folder a print file lies in, its films by the words in the name of a recording. So a project's page had the TPU parts of its base, but the film beside it did not offer their recording, because they had gone to the printer under a name of another project. Prints must hang on the project.

What counts, the surest first: the user said so; the same paths lie in a file of the project (its checksum); it was printed under the name of a file of the project, or nearly; it was known once (a file may be renamed or thrown away later, the print stays with its project); the name of the project stands in the name of the print."""
import json
import os
import re
import threading
import time

import werkstatt_ablage as ABLAGE
import werkstatt_dateien as D

DATEI = ABLAGE.werkstatt('zugehoerig.json')          # {hand: {run: folder or ''}, fest: {run: [folder, how sure]}}
_merk = dict(t=0, d=None)
_sperre = threading.RLock()


def lauf(t):
    """a run is known by the second it began; the printer's log and the archive have the same"""
    return str(round(t))


def _lies():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
        return dict(hand=dict(d.get('hand') or {}), fest=dict(d.get('fest') or {}))
    except (OSError, ValueError, TypeError, AttributeError):
        return dict(hand={}, fest={})


def _schreib(d):
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    t = DATEI.with_suffix('.tmp')
    t.write_text(json.dumps(d, ensure_ascii=False, sort_keys=True), encoding='utf-8')
    os.replace(t, DATEI)


def _gibt(ordner):
    return bool(ordner) and (ABLAGE.NAS / 'Projects' / str(ordner)).is_dir()


def _rechne():
    import werkstatt_archiv as A
    import werkstatt_gleich as GL
    import werkstatt_projekte as PJ
    drucke, alle, archiv = PJ._drucke(), D._index()['alle'], A._lage['laeufe'] or []
    runs = dict(PJ._alte_laeufe())
    for k, l in D._protokoll()[0].items():
        runs[k] = [*runs.get(k, []), *l]
    d = _lies()
    hand, fest, inhalt, je, wem = d['hand'], {k: x for k, x in d['fest'].items() if _gibt(x[0]) and x[0] not in ABLAGE.systeme()}, {}, {o: {f['name']: {} for f in l} for o, l in drucke.items()}, {}
    for l in drucke.values():
        for f in l:
            if f.get('c'):
                inhalt.setdefault(f['c'], []).append(f)

    def nimm(k, q, sicher, f):
        o = f['ordner']
        if hand.get(k, o) != o:          # (the user's word counts more than anything)
            return
        je[o][f['name']].setdefault(k, q)
        wem.setdefault(k, []).append((sicher, f['key'], f['t'], o))
    gleich = {}          # {run: [print files]}: proven by what is in them
    for r in archiv:
        l = inhalt.get((alle.get(str(r.get('datei') or '')) or {}).get('c'))
        if l and r['z'] != 'datei':
            gleich[lauf(r['t'])] = {(f['ordner'], f['name']) for f in l}
            for f in l:
                nimm(lauf(r['t']), (r['t'], r.get('e') or r['t'], r['z'] in ('fertig', 'geschickt')), 4 if f['key'] == D._schlicht(r['roh']) else 3, f)
    for o, l in drucke.items():
        fast = GL.zuordnen([(f['name'], f['t']) for f in l], runs, D.rohnamen, D._schlicht)
        for f in l:
            for sicher, q in [*((2, q) for q in PJ._runs(f['name'], runs)), *((1, q) for q in fast.get(f['name']) or [])]:
                if (o, f['name']) in gleich.get(lauf(q[0]), {(o, f['name'])}):          # (what is in a file counts more than what it is called)
                    nimm(lauf(q[0]), q, sicher, f)
    out = {}          # {run: [its project, then the others in whose folder the same file lies]}
    for k in {*wem, *fest}:
        l = sorted(wem.get(k) or [], reverse=True)
        haupt = fest[k][0] if k in fest and (not l or fest[k][1] >= l[0][0]) else l[0][3]
        if l and (k not in fest or l[0][0] > fest[k][1]) and l[0][0] > 1:
            fest[k] = [haupt, l[0][0]]
        out[k] = list(dict.fromkeys([haupt, *(x[3] for x in l)]))
    if fest != d['fest'] and archiv:
        _schreib(dict(_lies(), fest=fest))
    return dict(je={o: {n: sorted(l.values()) for n, l in x.items()} for o, x in je.items()}, wem={**out, **{k: [o] if o else [] for k, o in hand.items()}}, halb=not archiv)


def tafel():
    """{je: {folder: {print file: [(begun, over, finished)]}}, wem: {run: [folders, its own first]}}, looked through at most every half minute"""
    with _sperre:
        if not _merk['d'] or time.time() - _merk['t'] > 30:
            d = _rechne()
            _merk.update(d=d, t=0 if d['halb'] else time.time())          # (halb: the archive is still being read; nobody goes by that for long)
        return _merk['d']


def laeufe(ordner):
    """{print file of this project: [(begun, over, finished)]}"""
    return tafel()['je'].get(ordner) or {}


def merke(t, ordner):
    """the user says whose it is; '' is nobody's, None: as the app finds it"""
    if ordner and not _gibt(ordner):
        raise LookupError('Dieses Projekt gibt es nicht mehr.')
    with _sperre:
        d = _lies()
        if ordner is None:
            d['hand'].pop(lauf(t), None)
        else:
            d['hand'][lauf(t)] = ordner
        _schreib(d)
        _merk.update(t=0, d=None)


# ---------------------------------------------------------------- when no file of a project proves it: the names
def _nach_datei():
    """-> a function: the project in whose folder a print file of this name lies, or ''. (Recordings named after a part, such as "makeup_becher_ASA…", used to stand under no project)"""
    try:
        namen = D._index()['name']
    except (OSError, ValueError, KeyError, RuntimeError) as e:
        print('zugehoerig dateien:', type(e).__name__, str(e)[:160], flush=True)
        return lambda roh: ''

    def wo(roh):
        l = [f for f in namen.get(D._schlicht(roh)) or [] if f.get('ordner') and str(f.get('d')).startswith('Projects/')] if roh else []
        return max(l, key=lambda f: f['t'])['ordner'] if l else ''
    return wo


def im_namen():
    """name of a print -> the project folder on the NAS all of whose words are in it ("carvera-zyklon_5-tpu-dichtung" and Carvera_Zyklon), '' when there is none or two fit alike. The words that stand in every other name do not count"""
    import werkstatt_gleich as GL
    allerlei = {'x2d', 'carvera', 'projekt', 'neu', 'halter', 'fuer', 'fur', 'mit', 'und', 'aus', 'air', 'test'}
    glatt = lambda s: re.sub('ß', 'ss', s.replace('ä', 'ae').replace('ö', 'oe').replace('ü', 'ue'))
    try:
        ordner = [d.name for d in (ABLAGE.NAS / 'Projects').iterdir() if d.is_dir() and d.name[:1] not in '._']
    except OSError:
        ordner = []
    l = [(n, [glatt(w) for w in GL._kern(n)]) for n in ordner]
    l = [(n, w) for n, w in l if any(q not in allerlei and len(q) > 4 for q in w)]

    def wo(roh):
        da = [glatt(w) for w in GL._kern(roh)]
        t = [(len(''.join(w)), n) for n, w in l if all(any(q == d or len(q) > 4 and len(d) > 4 and (d.startswith(q) or q.startswith(d)) for d in da) for q in w if q != 'x2d')]
        t.sort(reverse=True)
        return t[0][1] if t and (len(t) < 2 or t[1][0] < t[0][0]) else ''
    return wo


def finder(heim=True):
    """-> a function: (run of the archive) -> its projects, its own first; [] when the user said that it is nobody's, None when nothing proves it. heim: also what only its shape, its name or Claude says (werkstatt_heimat, which asks here itself, without it)"""
    try:
        wem = tafel()['wem']
    except (OSError, ValueError, KeyError, RuntimeError, TypeError) as e:
        print('zugehoerig:', type(e).__name__, str(e)[:160], flush=True)
        wem = {}
    liegt, neu, daheim, gesagt = _nach_datei(), neu_aus(heim), lambda t: '', lambda t: False
    if heim:
        import werkstatt_heimat as H
        daheim, gesagt = H.lauf, H.gesagt

    def wo(r):
        k, h = lauf(r['t']), daheim(r['t'])
        if h and gesagt(r['t']):          # (the user's word counts more than any proof)
            return [h]
        if k in wem:
            return wem[k]
        o = neu((r.get('eigen') or {}).get('pfad') or '') or liegt(r.get('roh')) or neu('', r.get('roh') or '') or D.nach_form(r.get('roh')) or h
        return [o] if o else None
    return wo


def neu_aus_lauf():
    """the old print whose new version is on the printer right now, or ''"""
    import werkstatt_umfaerben as U
    k = D._druckt(D._zustand(), D._protokoll()[1])
    f = next((f for f in D._index()['name'].get(k) or [] if str(f.get('d')).startswith('3DPrint/vibefab/')), None) if k else None
    return U.herkunft()(f['d']) if f else ''


def neu_aus(heim=True):
    """-> a function: (path of a print file, name of a print) -> the project of the old print it was cut anew from: a folder, or 'druck:<key>' for what came out of Bambu Studio (werkstatt_bambu); '' when it was not"""
    import werkstatt_archiv as A
    import werkstatt_bambu as BA
    import werkstatt_umfaerben as U
    aus, bambu = U.herkunft(), {x['id']: BA.VOR + k for k, q in (BA.gruppen() if heim else BA.titelgruppen()).items() for x in q['l']}

    def wo(pfad='', roh=''):
        i = aus(pfad, roh)
        if not i:
            return ''
        if i in bambu:
            return bambu[i]
        x = (A._lage.get('nach') or {}).get(i) or {}
        return x.get('ordner') or (ABLAGE.zu_name(x['projekt']) if x.get('projekt') else '')
    return wo

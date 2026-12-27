"""vibeFab: a whole project to look at, also one that was not made here, so that every job can link to its whole project and such projects appear in the project list without generating a new plan.

Such a project is its folder on the NAS (Projects/<name>). Nothing is copied and nothing is thought up: its pieces at the mill, its prints, its drawings and its films are read from where they lie, so it is always as it is.
Only what the user has put into the archive is remembered (projekte_weg.json).

  liste()                 for the page of all projects: rows like those of a project made here
  quelle(name)            what the folder knows of it: pictures, pieces, prints, films. The page itself is made in werkstatt_projekt, for every project alike
  wo(mappe, datei)        {titel, url}: from any job or print to its whole project, also to one made here
  bild(name, i, klein)    one of its drawings
  archiv(name, an)        put away, or fetched back"""
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

import werkstatt_ablage as ABLAGE
import werkstatt_dateien as D
import werkstatt_drucker as DR
import werkstatt_druckbild as DB
import werkstatt_fraese as F
import werkstatt_projektfilm as PF
import werkstatt_vibemill as V
import werkstatt_worte as WORTE

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'projekte_weg.json'
VOR = 'ordner:'          # (how such a project is called where the others have their number)
RUHT = 14 * 86400          # (s) nothing open and nothing made for so long: it stands with the earlier ones
NAME = re.compile(r'[^/\\\0]{1,120}')
# drawings of the whole thing; what a session drew to check a file or to explain a grip shows no project. A photo may show people: never one of those
NICHT = re.compile(r'pr(?:ue|ü)f|aufspann|mess|skizz|lageplan|foto|gravur|rohling|legende|kennlinie|warum|belegung|gegenprobe|sp(?:ae|ä)ter|druckplatte|drucklage|platte_?\d|freistich|schrift|simulation|ablauf|laser|test|varianten|vergleich|passprobe|coupon|icons|2d|schema|groessen|spalt|^plan|^.{1,3}$', re.I)
ERST = re.compile(r'gesamt|(?:ue|ü)bersicht|zusammenbau|schr(?:ae|ä)g|[-_]iso|3d|0_fertig|nordost|ergebnis|geschenkbox$|held|einbau', re.I)
INNEN = re.compile(r'explosion|schnitt|innen|unten|ohne|detail|nah|einzelteil|auseinander|hinten|r(?:ue|ü)ck', re.I)
BILD = {'.png', '.jpg', '.jpeg', '.webp'}


def _weg():
    try:
        return set(json.loads(DATEI.read_text(encoding='utf-8')))
    except (OSError, ValueError, TypeError):
        return set()


_fort = dict(t=0, d={})


def fort():
    """{folder: 'geloescht' or 'archiviert'}: the projects the user has put away. THE place that says so, for the list of the projects, the orders at the mill, the files for the printer. Orders live with the mill's own service, which did not ask whether their project was archived or deleted, so they kept showing up."""
    if time.time() - _fort['t'] > 8:
        import projects as P
        import werkstatt_papierkorb as PK
        n, d = ABLAGE._namen(), {k: 'archiviert' for k in _weg() if not k.startswith('druck:')}
        try:
            with P.database() as db:
                d.update({n['projekte'][p]: 'archiviert' for p, in db.execute('SELECT id FROM project WHERE archived IS NOT NULL') if p in n['projekte']})
        except Exception as e:
            print('projekte fort:', type(e).__name__, str(e)[:120], flush=True)
        d.update({k: 'geloescht' for k in PK.ordner()})
        _fort.update(t=time.time(), d=d)
    return _fort['d']


def hol(name):
    """The project is there again, wherever it had been put: out of the archive or the bin"""
    import projects as P
    import werkstatt_papierkorb as PK
    w = fort().get(name)
    if w == 'geloescht':
        e = next((e for e in PK._lies()['l'] if e.get('ordner') == name), None)
        if not e:
            raise ValueError('Das Projekt dazu ist endgültig gelöscht.')
        PK.zurueck(e['key'])
    elif w:
        if name in _weg():
            archiv(name, False)
        with P.database() as db:
            for p in PK._wer(name):
                P.archive(db, p, False)
            db.commit()
        PK._frisch()


def archiv(name, an):
    if not _gibt(name):
        raise LookupError('Dieses Projekt gibt es nicht mehr.')
    import werkstatt_uebernehmen as U
    p = (D._projekte().get(name) or {}).get('pid')
    if p and not U.zu(p):          # (made here: the list of its own projects says whether it is put away)
        import projects as P
        with P.database() as db:
            P.archive(db, p, bool(an))
            db.commit()
        D._merk.pop('projekte', None)
    l = _weg()
    (l.add if an else l.discard)(name)
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    t = DATEI.with_suffix('.tmp')
    t.write_text(json.dumps(sorted(l), ensure_ascii=False), encoding='utf-8')
    os.replace(t, DATEI)
    _fort['t'] = 0
    D._merk.get('projekte_liste', {}).update(t=0)          # (looked at anew with the next question)
    for p in (D._merk.get('projekte_liste') or {}).get('d') or []:
        if p['id'] == VOR + name:
            p['archived'] = bool(an)
    return dict(archiviert=bool(an))


def _gibt(name):
    if str(name).startswith('druck:'):          # (printed out of Bambu Studio: werkstatt_bambu)
        import werkstatt_bambu
        return werkstatt_bambu.gibt(name)
    if name in D._projekte():          # (made here, and nothing of it lies on the server yet)
        return True
    return bool(NAME.fullmatch(str(name or ''))) and not str(name).startswith(('_', '.')) and '..' not in str(name) and (V.NAS / 'Projects' / str(name)).is_dir()


def _drucke():
    """{folder: [its print files]}"""
    je = {}
    for f in D._index()['alle'].values():
        if f.get('ordner') and f['d'].startswith('Projects/'):
            je.setdefault(f['ordner'], {}).setdefault((f['key'], f['bytes']), []).append(f)          # (the same file in two folders is one file: that among the proven ones, else the newest)
    return {o: [max(l, key=lambda f: ('/druckfertig/' in f['d'], f['t'])) for l in d.values()] for o, d in je.items()}


def _titel(name, x=None):
    t = (x or {}).get('titel') or ''
    return t if t and t != name.replace('_', ' ') else WORTE.umlaute(name.replace('_', ' '))


def _stuecke(mappen, jobs=True):
    """its pieces at the mill as the mill's own page has them"""
    lauf = (F._leise('/api/status', 4, {}) or {}).get('lauf') or {}
    return F.reihen([F.zusammen([F._mappe(m, lauf, jobs=jobs) for m in g]) for g in F.gruppen(mappen)])


# ---------------------------------------------------------------- its drawings
def _nummer(p):
    """entwurf-v3 before entwurf-v2"""
    return [int(x) for x in re.findall(r'\d+', p.name)][-1:] or [0]


def _bilder(name):
    """([path below the project's folder], does the first show the whole of it), the best view first: the newest design's drawings, else the ones beside its files"""
    o = V.NAS / 'Projects' / name
    unter = lambda muster: sorted((p for p in o.glob(muster) if p.is_dir()), key=_nummer, reverse=True)
    notnagel = []
    for ordner in [*unter('entwurf*'), o / 'bilder', o / 'cad' / 'bilder', o / 'bauanleitung', *unter('druck/*/bilder')]:
        try:
            l = [f for f in ordner.iterdir() if f.suffix.lower() in BILD and not NICHT.search(f.stem)] if ordner.is_dir() else []
        except OSError:
            continue
        l = sorted(l, key=lambda f: (bool(INNEN.search(f.stem)), not ERST.search(f.stem), f.name))
        if l and ERST.search(l[0].stem):
            return [f.relative_to(o).as_posix() for f in l][:14], True
        notnagel = notnagel or l          # (a folder without a view of the whole: only when there is no better one)
    if not notnagel:          # (never handed to the mill: how its session has seen it come out)
        try:
            notnagel = sorted(o.glob('fraesen/*/*simulation*.png'), key=lambda f: -f.stat().st_mtime)
        except OSError:
            pass
    return [f.relative_to(o).as_posix() for f in notnagel][:14], False


_bm = {}


def _gemerkt(name):
    a = _bm.get(name)
    if not a or time.time() - a[0] > 600:
        a = _bm[name] = (time.time(), _bilder(name))
    return a[1]


def _bildwege(name):
    l = []
    for i, f in enumerate(_gemerkt(name)[0]):
        try:
            v = round((V.NAS / 'Projects' / name / f).stat().st_mtime)
        except OSError:
            continue
        l.append('/werkstatt/bild?was=projekt&p=%s&n=%d&v=%d' % (quote(name, safe=''), i, v))
    return l


def bild(name, n):
    """-> (type, bytes) of one of them"""
    if not _gibt(name):
        raise LookupError('Dieses Projekt gibt es nicht mehr.')
    try:
        f = V.NAS / 'Projects' / name / _gemerkt(name)[0][int(n)]
        return {'.png': 'image/png', '.webp': 'image/webp'}.get(f.suffix.lower(), 'image/jpeg'), f.read_bytes()
    except (IndexError, ValueError, OSError) as e:
        raise LookupError('Dieses Bild gibt es nicht.') from e


def _schaubild(s):
    """the address of a piece's or a print's photo"""
    if not s or not s.get('foto'):
        return ''
    return '/werkstatt/bild?was=schau&n=0&klein=1&mappe=%s&datei=%s&v=%s' % (quote(s['mappe'], safe=''), quote(s['datei'], safe=''), quote(str(s.get('v') or 0), safe=''))


def _ganze(name):
    """the photos of the finished whole; of a system those of its devices in turn"""
    import werkstatt_ganzbild
    l = [werkstatt_ganzbild.bilder(g)[:6] for g in ABLAGE.systeme().get(name) or []]
    return [q[i] for i in range(max(map(len, l), default=0)) for q in l if i < len(q)] or werkstatt_ganzbild.bilder(name)


def _verwandt(name):
    """{geraete: [...], system: {...} or None}: a system leads to its devices, a device to its system"""
    karte = lambda n: dict(name=n, titel=_titel(n), foto=next((b + '&klein=1' for b in _ganze(n)), ''), drucke=len(_drucke().get(n) or []), url='/werkstatt#projekt=' + quote(n, safe=''))
    s = ABLAGE.system(name)
    return dict(geraete=[karte(g) for g in ABLAGE.systeme().get(name) or []], system=karte(s) if s else None)


# ---------------------------------------------------------------- the page of all projects
def _runs(name, runs):
    """[(begun, over, finished)] of a print file"""
    return runs.get(D._schlicht(name)) or []


def _zeit(m):
    return max([F._datum(m.get('erstellt')), *(F._datum((j.get('gefraest') or {}).get('zeit')) for j in m.get('jobs') or [])])


def _haupt(st, mappen):
    """Its pieces, the one with the most work in it first: of a figure and its base, that is the figure"""
    min_ = {m['id']: m.get('laufzeit_min') or 0 for m in mappen}
    return sorted(st, key=lambda s: -sum(min_.get(i, 0) for i in s.get('ids') or [s['id']]))


def _reihe(name, x, drucke, runs, weg):
    st = _stuecke(x.get('mappen') or [], jobs=False) if x.get('mappen') else []
    offen, laeuft = [s for s in st if s['rest'] and not s['alt']], any((s.get('naechster') or {}).get('z') == 'laeuft' for s in st)
    t = max([0, *map(_zeit, x.get('mappen') or []), *(f['t'] for f in drucke), *(r[1] for f in drucke for r in _runs(f['name'], runs))])
    if not t:          # (nothing made of it yet: as old as its model)
        import werkstatt_ganzbild
        f = werkstatt_ganzbild.modell(name)
        t = f.stat().st_mtime if f else 0
    if laeuft:
        t = time.time()
    zeichnung = _bildwege(name)
    import werkstatt_ganzbild
    ganz = _ganze(name)          # (the finished whole, photographed out of its model: before any drawing of it)
    foto = ganz[0] + '&klein=1' if ganz else zeichnung[0] + '&klein=1' if zeichnung and _gemerkt(name)[1] else next((b for s in _haupt(st, x.get('mappen') or []) for b in [_schaubild(s.get('schau'))] if b), '') or \
        next((b for f in sorted(drucke, key=lambda f: -f['t'])[:4] for b in [_schaubild(DB.schau(f['d']))] if b), '') or (zeichnung[0] + '&klein=1' if zeichnung else '')
    if not foto:          # (nothing drawn, milled or printed: what lies in its folder)
        import werkstatt_projekt as WP
        foto = next((b + '&klein=1' for b in WP._ersatzbild(name, WP._dateien(name))), '')
    return dict(id=VOR + name, name=_titel(name, x), url='/werkstatt#projekt=' + quote(name, safe=''), foto=foto, zeichnung='was=projekt' in foto, zuletzt=t, created=t, revision=1, archived=name in weg, virtuell=True, laeuft=laeuft,
                stuecke=len(st), offen=len(offen), drucke=len(drucke), frueher=not offen and not laeuft and time.time() - t > RUHT)


def ordner():
    """every project folder that has something to show: something milled or to be milled, a print file, or a model"""
    import werkstatt_ganzbild
    try:
        da = [e.name for e in os.scandir(V.NAS / 'Projects') if e.name[:1] not in '._' and e.is_dir()]
    except OSError:
        da = []
    return sorted({*(n for n in PF._sammeln() if not n.startswith('druck:')), *_drucke(), *ABLAGE.systeme(), *(n for n in da if (V.NAS / 'Projects' / n / 'fraesen').is_dir() or werkstatt_ganzbild.modell(n))})


def _alle(_=None):
    import werkstatt_uebernehmen as U
    eigen, drucke, d, weg = {PF._gleich(n) for n, x in D._projekte().items() if not U.zu(x['pid'])}, _drucke(), PF._sammeln(), _weg()
    runs = D._protokoll()[0]
    out = []
    for n in ordner():
        if PF._gleich(n) in eigen or not _gibt(n) or fort().get(n) == 'geloescht':          # (made here: it stands there already, with its plan and its model)
            continue
        try:
            auch = ABLAGE.systeme().get(n) or []          # (the card of a system counts what its devices have)
            x = dict(d.get(n) or {}, mappen=[m for q in (n, *auch) for m in (d.get(q) or {}).get('mappen') or []]) if auch else d.get(n) or {}
            out.append(_reihe(n, x, [f for q in (n, *auch) for f in drucke.get(q) or []], runs, weg))
        except (OSError, ValueError, KeyError, LookupError, RuntimeError, TypeError) as e:
            print('projekte %s: %s: %s' % (n, type(e).__name__, str(e)[:160]), flush=True)
    return sorted(out, key=lambda p: -p['zuletzt'])


def an_der_arbeit():
    """({ids of the projects the printer prints for now}, {… the mill works on}): one answer for every kind of project, made here or not. The list had asked the mill only, and only for the projects that were not made here"""
    druck, fraes = set(), set()

    def ids(ordner):
        return {i for o in (ordner, ABLAGE.system(ordner)) if o for i in (ABLAGE.wem(o), VOR + o) if i} if ordner else set()
    try:
        k = D._druckt(D._zustand(), D._protokoll()[1])
        f = max((f for f in D._index()['name'].get(k) or []), key=lambda f: (bool(f.get('ordner')), f['t']), default=None) if k else None
        if f:
            import werkstatt_zugehoerig as Z
            druck = ids(Z.neu_aus()(f['d'])) or ids(f.get('ordner')) or ids(DB.titel(f)[1])
    except (OSError, ValueError, KeyError, LookupError, TypeError) as e:
        print('projekte druckt: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
    l = (F._leise('/api/status', 20, {}) or {}).get('lauf') or {}
    if l.get('status') in ('laeuft', 'gestartet', 'pause') and l.get('mappe'):
        fraes = next((ids(n) for n, x in PF._sammeln().items() if any(m.get('id') == l['mappe'] for m in x['mappen'])), set())
    return druck, fraes


def dran(rows):
    """into the first page's cards: what is on one of the machines says so and stands in front"""
    druck, fraes = an_der_arbeit()
    for r in rows:
        r['druckt'], r['laeuft'] = r['id'] in druck, r['id'] in fraes or bool(r.get('laeuft'))
        if r['druckt'] or r['laeuft'] or r.get('arbeitet') or r.get('denkt'):
            r.update(zuletzt=time.time(), frueher=False)
    return rows


def liste():
    """never waited for: what is not there yet comes with the page's next look"""
    import werkstatt_bambu
    try:
        bambu = werkstatt_bambu.liste()
    except (OSError, ValueError, KeyError, LookupError) as e:
        print('projekte bambu: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
        bambu = []
    return D._nebenbei('projekte_liste', 60, _alle, []) + bambu


# ---------------------------------------------------------------- one of them
_frueher = dict(l=None, d={})


def _alte_laeufe():
    """{key: [(begun, over, finished)]} of the printers before the X2D. Nobody watched them, all that is known is that a file was sent there: that counts as printed. A file of several pieces counts for each of them"""
    import werkstatt_archiv as A
    l = A._lage['laeufe']
    if _frueher['l'] is not l:
        d = {}
        for r in l or []:
            if r['drucker'] not in (DR.kurz(), '') and r['z'] in ('geschickt', 'fertig'):
                for n in dict.fromkeys([r['roh'], *str(r['roh']).split(' + ')]):
                    d.setdefault(D._schlicht(n), []).append((r['t'], r['e'] or r['t'], True))
        _frueher.update(l=l, d=d)
    return _frueher['d']


def laeufe(name):
    """{print file of this project: [(begun, over, finished)]}: as the archive and the films have it (werkstatt_zugehoerig)"""
    import werkstatt_zugehoerig
    return werkstatt_zugehoerig.laeufe(name)


def quelle(name):
    x, runs = PF._sammeln().get(name) or {}, D._protokoll()[0]
    kennt = (D._merk.get('protokoll') or {}).get('d') is not None          # (right after a start the printer's log is still being read: then nobody says "not printed yet")
    st, drucke = _stuecke(x['mappen']) if x.get('mappen') else [], []
    druckt = D._druckt(D._zustand(), D._protokoll()[1])
    import werkstatt_gleich as GL
    dateien = sorted(_drucke().get(name) or [], key=lambda f: -f['t'])
    je, weg = laeufe(name), GL.ersetzt([f['name'] for f in dateien])
    import werkstatt_archiv as A
    for f in dateien:
        nr, wort, stoff, _ = D._druckname(f['name'], _titel(name, x))
        r = je.get(f['name']) or []
        fertig = [q for q in r if q[2]]
        drucke.append(dict(d=f['d'], name=('%02d ' % nr if nr is not None else '') + (wort or f['name']), stoff=stoff, t=f['t'], archiv=A.kennung(f['d']), schau=DB.schau(f['d']), z='laeuft' if druckt and D._schlicht(f['name']) == druckt else 'fertig' if fertig else 'schlecht' if r else 'alt' if f['name'] in weg else 'offen',
                           text='Druckt gerade' if druckt and D._schlicht(f['name']) == druckt else 'Gedruckt ' + D._tag(fertig[-1][1]) + (', %d mal' % len(fertig) if len(fertig) > 1 else '') if fertig else 'Abgebrochen ' + D._tag(r[-1][1]) if r else 'Ersetzt durch ' + weg[f['name']] if f['name'] in weg else 'Noch nicht gedruckt' if kennt else ''))
    import werkstatt_heimat as H
    import werkstatt_zugehoerig as Z
    schon = {Z.lauf(q[0]) for l in je.values() for q in l}          # (what was printed of it, and no file of it lies in its folder: the archive has it)
    mehr = [y for y in H.eintraege(name) if not any(Z.lauf(r['t']) in schon for r in y['laeufe'])][:80]
    if mehr:
        import werkstatt_bambu as BA
        drucke += BA._platten(dict(titel=_titel(name, x), l=mehr, eigen=True))[0]
    drucke.sort(key=lambda q: ('laeuft', 'fertig', 'offen', 'schlecht', 'alt').index(q['z']))          # (first what is made; what a newer version has replaced stands at the end, and is not counted)
    bilder = _bildwege(name)
    if not _gemerkt(name)[1]:          # (nobody has drawn the whole of it: the photos of its pieces, the biggest first, then of its prints)
        gross = lambda s: _schaubild(s).replace('&klein=1', '')
        bilder = [b for s in [*_haupt(st, x.get('mappen') or []), *drucke[:6]] for b in [gross(s.get('schau'))] if b][:8] or bilder
    import werkstatt_ganzbild
    import werkstatt_uebernehmen as U
    ganz, m = _ganze(name), werkstatt_ganzbild.modell(name)
    bilder = (ganz + bilder)[:16]          # (first the finished whole, when there is a model of it)
    return dict(name=name, titel=_titel(name, x), bilder=bilder, stuecke=[{k: s.get(k) for k in ('id', 'teil', 'titel', 'material', 'fertig', 'gesamt', 'rest', 'aus', 'frage', 'naechster', 'bild', 'bv', 'schau', 'alt', 'stand')} for s in st],
                drucke=drucke, filme=_filme(name, x), gerechnet=_gerechnet(name), aufnahmen=len(PF.quellen(x, name if x.get('auch') else None)) if x else 0, **_verwandt(name), archiviert=name in _weg() or fort().get(name) == 'archiviert', liest=not kennt, form=bool(m), formstand=werkstatt_ganzbild.zeit(m) // 10 ** 9 if m else 0, modelle=werkstatt_ganzbild.modelle(name), nimmt=U._nimmt.get(name) or '', modellteile=U.teile(name), herkunft='Projects/' + name)


def _gerechnet(name):
    """the pictures made of it, as the films below (werkstatt_ansicht)"""
    try:
        import werkstatt_ansicht
        return werkstatt_ansicht.liste(name)[:60]
    except (OSError, ValueError, KeyError, LookupError, TypeError) as e:
        print('projekte bilder %s: %s: %s' % (name, type(e).__name__, str(e)[:160]), flush=True)
        return []


def _filme(name, x):
    """the films of the whole, then those of its pieces, the newest first"""
    import werkstatt_film as FI
    out = []
    adr = lambda wer, was, k: '/werkstatt/filme/datei?%s=%s&k=%s' % (wer, quote(was, safe=''), quote(str(k), safe=''))
    try:
        for f in PF.filme(name):
            out.append(dict(name=f['name'], titel='Projektvideo', ganz=True, src=adr('projekt', name, f['k']), bild=adr('projekt', name, f['bild']), t=f['t'] or 0, mb=f['mb'], hoch=bool(f.get('hoch')), weg=dict(was='projekt_weg', projekt=name, k=f['k'])))
        einzeln = []
        for m in x.get('mappen') or []:
            for f in FI.filme(m):
                einzeln.append(dict(name=f['name'], titel=str(m.get('werkstueck') or m.get('titel') or ''), ganz=False, src=adr('mappe', m['id'], f['k']), bild=adr('mappe', m['id'], f['bild']), t=f['t'] or 0, mb=f['mb'], hoch=bool(f.get('hoch')), weg=dict(was='weg', mappe=m['id'], k=f['k'])))
        out += sorted(einzeln, key=lambda f: -f['t'])
    except (OSError, ValueError, KeyError, LookupError, TypeError) as e:
        print('projekte filme %s: %s: %s' % (name, type(e).__name__, str(e)[:160]), flush=True)
    return out[:12]


# ---------------------------------------------------------------- from a job to its project
def wo(mappe, datei=''):
    """{titel, url} or None. mappe 'archiv': datei is the id of a print in the archive, so one can always get from a 3D object in the print history back to its project"""
    try:
        if mappe == 'archiv':
            import werkstatt_archiv
            import werkstatt_heimat
            name = werkstatt_archiv.finde(datei).get('ordner') or werkstatt_heimat.zu(datei) or PF.projekt_von(datei)
            if not name or not (_gibt(name) or any(PF._gleich(n) == PF._gleich(name) for n in D._projekte())):          # (printed out of Bambu Studio: such a print is a project of its own)
                import werkstatt_bambu
                name = werkstatt_bambu.zu(datei) or name
        elif mappe == 'druck':
            f = D._index()['alle'].get(str(datei))
            name = (f or {}).get('ordner') or ''
        elif str(mappe).startswith('hand/') or not mappe:
            return None
        else:
            m = next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == mappe), None)
            name = PF._ordner(m) if m else ''
        if not name:
            return None
        name = next((n for n in D._projekte() if PF._gleich(n) == PF._gleich(name)), name)
        if name.startswith('druck:'):
            import werkstatt_bambu
            return dict(titel=werkstatt_bambu.titel(werkstatt_bambu.finde(name)), url='/werkstatt#projekt=' + quote(name, safe=''))
        return dict(titel=_titel(name, PF._sammeln().get(name)), url='/werkstatt#projekt=' + quote(name, safe='')) if _gibt(name) else None
    except (OSError, ValueError, KeyError, LookupError, RuntimeError, TypeError) as e:
        print('projekte wo %s: %s: %s' % (mappe, type(e).__name__, str(e)[:160]), flush=True)
        return None

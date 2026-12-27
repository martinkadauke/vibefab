"""vibeFab: the home of every print. Nothing ever printed stands without a project.

Until now a print became a project only when its file bore a title from MakerWorld, or when a project's folder had the same file, so many prints had no visible project and some had none at all.

What counts, the surest first:
  the user said so                                                           hand (setze)
  a file of a project proves it, or its name does                          werkstatt_zugehoerig.finder
  it bears a title of its own                                              werkstatt_bambu.titelgruppen
  the shape it was made of lies in a folder: a project's, or one of the user's below 3DPrint/
  it is called as something else that has a home, or as one of those folders (another plate of the same file)
  all words of a project's name are in its own                             werkstatt_zugehoerig.im_namen
  Claude has put it to a project or together with others, by names, dates and parts, once and for good (gedacht). Folders and loose files below 3DPrint/ of which nothing was printed too: 'ablage:<name>'
What goes to no folder below Projects/ becomes a project of its own, as what came out of Bambu Studio does (werkstatt_bambu.gruppen). Folders below 3DPrint/ are such projects too, also when nothing of them was printed yet.
Nothing is moved or copied.

  tafel()                 {ordner: {entry: folder}, gruppen: {key: {titel, von, l, eigen, ordner}}, nebenan: {folder: [paths below 3DPrint/ that belong to it]}, offen: [entries], lose: [names below 3DPrint/]}
  eintraege(ordner)       the prints whose home is this folder        zu(ident)      the project of a print: folder or 'druck:<key>'
  setze(ident, ziel)      the user says it: a folder, 'druck:<key>', '+a new name', '' as the app finds it
  waechter()              what is still open is thought about, a few minutes after it was printed"""
import hashlib
import json
import os
import re
import threading
import time

import werkstatt_ablage as ABLAGE
from werkstatt_merker import Merker

DATEI = ABLAGE.werkstatt('heimat.json')          # {hand: {entry: home}, gedacht: {entry: home}}; a home is a folder, 'druck:<key>' or '+name of a group'
NEU, OHNE, LIEGT = '+', 'Ohne Namen', 'ablage:'
KEINE = {'history', 'vibefab', 'zeitraffer', 'a1_Backup', 'Fotos', '_papierkorb'}          # (below 3DPrint/: what is no project)
FORM = ('.stl', '.3mf', '.step', '.stp', '.fcstd', '.scad', '.obj', '.f3d', '.blend')
_sperre, _z = threading.RLock(), dict(ablage=(0.0, {}))


def _lies():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
        return dict(hand=dict(d.get('hand') or {}), gedacht=dict(d.get('gedacht') or {}))
    except (OSError, ValueError, AttributeError):
        return dict(hand={}, gedacht={})


def _schreib(d):
    DATEI.parent.mkdir(parents=True, exist_ok=True)
    tmp = DATEI.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, DATEI)


def _stand():
    try:
        return DATEI.stat().st_mtime_ns
    except OSError:
        return 0


def schoen(n):
    """a folder's or a file's name as one says it: no plus signs, no number of a download, no endings"""
    n = re.sub(r'(?:\.(?:gcode|3mf|stl|step|stp|zip))+$', '', str(n), flags=re.I)
    n = re.sub(r'\s*-\s*\d{5,}\b.*$', '', re.sub(r'[+_]+', ' ', n))
    return re.sub(r'\s+', ' ', n).strip(' -')[:60] or 'Ohne Namen'


def eng(n):
    """two names for the same: 3DPrint/Hausmodell and Projects/Haus_Modell"""
    n = schoen(n).casefold()
    for a, b in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('ß', 'ss')):
        n = n.replace(a, b)
    return re.sub(r'[\W_]+', '', n)


def schluessel(name):
    import werkstatt_archiv as A
    return hashlib.sha1((NEU + A.schlicht(name)).encode()).hexdigest()[:12]


def _ablage():
    """{first name below 3DPrint/: when it was last changed}: the user's own folders and loose files there, scanned every ten minutes"""
    if time.time() - _z['ablage'][0] < 600:
        return _z['ablage'][1]
    out = {}
    try:
        for e in os.scandir(ABLAGE.NAS / '3DPrint'):
            if e.name[:1] in '._' or e.name in KEINE:
                continue
            if e.is_file():
                if e.name.lower().endswith(FORM):
                    out[e.name] = e.stat().st_mtime
                continue
            for d, ordner, dateien in os.walk(e.path):
                ordner[:] = [o for o in ordner if o[:1] not in '._' and o != 'hand']
                t = [os.stat(os.path.join(d, f)).st_mtime for f in dateien if f.lower().endswith(FORM) and f[:1] != '.']
                if t:
                    out[e.name] = max([out.get(e.name) or 0, *(q for q in t if q > 1e9)])          # (the files of a download may be from 1986)
    except OSError as e:
        print('heimat ablage: %s: %s' % (type(e).__name__, str(e)[:120]), flush=True)
        return _z['ablage'][1]
    _z['ablage'] = (time.time(), out)
    return out


def _nach_form(x, formen, gleich):
    """where the shapes it was made of lie: a project's folder, or one of the user's folders below 3DPrint/ as (name, path)"""
    import werkstatt_archiv as A
    zahl = {}
    for t in (x.get('d') or {}).get('teile') or []:
        w = A._formweg(dict(formen=formen), os.path.basename(str(t)), x['laeufe'][-1]['t'])
        l = (w or '').split('/')
        if len(l) > 2 and l[0] == 'Projects':
            k = ABLAGE.geraet(l[1], '/'.join(l[2:]))
        elif len(l) >= 2 and l[0] == '3DPrint' and l[1] not in KEINE:
            k = gleich.get(eng(l[1])) or NEU + schoen(l[1])
        else:
            continue
        zahl[k] = zahl.get(k, 0) + 1
    return max(zahl, key=lambda k: zahl[k]) if zahl else ''


def _rechne():
    import werkstatt_archiv as A
    import werkstatt_bambu as BA
    import werkstatt_zugehoerig as Z
    d, alle = _lies(), A._lage['e'] or []
    titel = {k: dict(q, l=[x for x in q['l'] if x['id'] not in d['hand']]) for k, q in BA.titelgruppen().items()}
    drin = {x['id'] for q in titel.values() for x in q['l']}
    wem, im_namen, formen = Z.finder(heim=False), Z.im_namen(), A._lage.get('formen') or {}
    ordner, gruppen, offen, namen, heisst = {}, {}, [], {}, {}
    gibt = lambda o: bool(o) and Z._gibt(o)
    try:
        gleich = {eng(e.name): e.name for e in os.scandir(ABLAGE.NAS / 'Projects') if e.is_dir() and e.name[:1] not in '._'}
    except OSError:
        gleich = {}
    liegt = _ablage()

    def dazu(x, h):
        if h.startswith(NEU):
            k = schluessel(h[1:])
            namen.setdefault(k, h[1:])
            gruppen.setdefault(k, []).append(x)
        elif h.startswith(BA.VOR):
            (titel[h[len(BA.VOR):]]['l'] if h[len(BA.VOR):] in titel else gruppen.setdefault(h[len(BA.VOR):], [])).append(x)
        else:
            ordner[x['id']] = h
        if x['name'] != OHNE:
            heisst.setdefault(A.schlicht(x['name']), h)
    spaeter = []
    for x in alle:
        h = d['hand'].get(x['id']) or ''
        if h and not h.startswith((NEU, BA.VOR)) and not gibt(h):          # (the folder is gone)
            h = ''
        if not h:
            o = next((w for r in x['laeufe'] for w in [wem(r)] if w), None)
            h = o[0] if o else ''
        if not h and x['id'] in drin:
            continue
        if not h:
            h = _nach_form(x, formen, gleich)
            h = h if h.startswith(NEU) or gibt(h) else ''
        if not h and re.match(r'(Aufnahme \d+|Ohne Namen)\b', x['name']):
            h = NEU + OHNE
        if not h:
            h = next((n for r in x['laeufe'] for n in [im_namen(r.get('roh') or '')] if n), '')
        if h:
            dazu(x, h)
        else:
            spaeter.append(x)
    lose = {A.schlicht(schoen(n)): NEU + schoen(n) for n in liegt}
    for x in spaeter:
        h = heisst.get(A.schlicht(x['name'])) or lose.get(A.schlicht(x['name'])) or d['gedacht'].get(x['id']) or ''
        if h.startswith((NEU, BA.VOR)) or gibt(h):
            dazu(x, h)
        else:
            offen.append(x)
    # the user's folders below 3DPrint/: each is a project, with or without a print
    wo, nebenan, frei = {}, {}, []
    for n, t in liegt.items():
        k = schluessel(schoen(n))
        h = gleich.get(eng(n)) or d['gedacht'].get(LIEGT + n) or '' if not gruppen.get(k) else NEU + schoen(n)          # (with prints of its own it is a project of its own)
        if h and not h.startswith((NEU, BA.VOR)) and gibt(h):          # (the same thing has its folder below Projects/: its files are shown there)
            nebenan.setdefault(h, []).append('3DPrint/' + n)
            continue
        if h.startswith(BA.VOR) and h[len(BA.VOR):] in titel:
            titel[h[len(BA.VOR):]].setdefault('ordner', []).append('3DPrint/' + n)
            continue
        if h.startswith(NEU):
            k = schluessel(h[1:])
            namen.setdefault(k, h[1:])
        else:
            namen.setdefault(k, schoen(n))
            frei.append(n)
        gruppen.setdefault(k, [])
        wo.setdefault(k, []).append(('3DPrint/' + n, t))
    out = {k: q for k, q in titel.items() if q['l']}
    for k, l in gruppen.items():
        if k not in namen:          # (said by hand, and the group has gone)
            offen += l
            continue
        l.sort(key=lambda x: (x['name'].casefold(), x['platte'] or 0, -x['laeufe'][0]['t']))
        out[k] = dict(titel=namen[k], von='', l=l, eigen=True, ordner=[w for w, _ in wo.get(k) or []], t=max([t for _, t in wo.get(k) or []], default=0))
    je = {}
    for i, o in ordner.items():
        je.setdefault(o, []).append(i)
    heim = {**ordner, **{x['id']: BA.VOR + k for k, q in out.items() for x in q['l']}}
    return dict(ordner=ordner, je=je, gruppen=out, nebenan=nebenan, offen=offen, lose=frei, zu=heim, laeufe={Z.lauf(r['t']): heim[x['id']] for x in alle if x['id'] in heim for r in x['laeufe']},
                hand={Z.lauf(r['t']) for x in alle if x['id'] in d['hand'] for r in x['laeufe']}, halb=not alle)


_tafel = Merker(_rechne, 120)


def tafel(frisch=False):
    """at once, as it was a moment ago; what the user has just said himself is awaited (werkstatt_merker)"""
    import werkstatt_archiv as A
    return _tafel(marke=_stand(), anlass=A._lage['e'], frisch=frisch)


def zu(ident):
    return tafel()['zu'].get(ident) or ''


def lauf(t):
    """the home of the print that began at this second, for whoever knows only its run; '' when it has none"""
    return tafel()['laeufe'].get(str(round(t))) or ''


def gesagt(t):
    """did the user say where it belongs?"""
    return str(round(t)) in tafel()['hand']


def nebenan(ordner):
    """the user's folders and files below 3DPrint/ that belong to this project"""
    return tafel()['nebenan'].get(ordner) or []


def eintraege(ordner):
    import werkstatt_archiv as A
    l = set(tafel()['je'].get(ordner) or [])
    return [x for x in A._lage['e'] or [] if x['id'] in l] if l else []


def titel(ident):
    """what the project of a print is called, or ''"""
    import werkstatt_bambu as BA
    import werkstatt_worte
    h = zu(ident)
    if h.startswith(BA.VOR):
        q = tafel()['gruppen'].get(h[len(BA.VOR):])
        return BA.titel(q) if q else ''
    return werkstatt_worte.umlaute(h.replace('_', ' ')) if h else ''


def auswahl():
    """[{k, name}] every project a print can be put to, by name"""
    import werkstatt_bambu as BA
    import werkstatt_projekte as PJ
    import werkstatt_worte
    l = [dict(k=o, name=werkstatt_worte.umlaute(o.replace('_', ' '))) for o in PJ.ordner() if PJ._gibt(o)]
    l += [dict(k=BA.VOR + k, name=BA.titel(q)) for k, q in tafel()['gruppen'].items()]
    return sorted(l, key=lambda q: q['name'].casefold())


def setze(ident, ziel):
    import werkstatt_archiv as A
    import werkstatt_bambu as BA
    import werkstatt_projektfilm as PF
    import werkstatt_zugehoerig as Z
    x, ziel = A.finde(ident), str(ziel or '').strip()
    if ziel.startswith(NEU):
        ziel = NEU + schoen(re.sub(r'[\x00-\x1f/\\]+', ' ', ziel[1:]))
    elif ziel.startswith(BA.VOR):
        q = tafel()['gruppen'].get(ziel[len(BA.VOR):])
        if not q:
            raise LookupError('Dieses Projekt gibt es nicht mehr.')
        ziel = NEU + q['titel'] if q.get('eigen') else ziel          # (a group of ours is known by its name: it stays when its last print goes)
    elif ziel and not Z._gibt(ziel):
        raise LookupError('Dieses Projekt gibt es nicht mehr.')
    with _sperre:
        d = _lies()
        vorher = d['hand'].get(x['id']) or ''
        if ziel:
            d['hand'][x['id']] = ziel
        else:
            d['hand'].pop(x['id'], None)
        _schreib(d)
        _tafel.weg()
    PF._merk['t'] = 0
    return vorher


# ---------------------------------------------------------------- what is still open
SYSTEM = """Du räumst das Archiv eines Hobby-Handwerkers auf: Jeder alte 3D-Druck und jeder Ordner mit Druckvorlagen soll bei einem Projekt stehen. Du bekommst seine Projekte, in Klammern Beispiele, was schon dazu gehört, und das, was noch bei keinem steht (Name, Datum, wie die Datei hieß, Teile).
projekt: die Nummer eines vorhandenen Projekts, wenn der Druck sicher dazu gehört (Name, Kürzel oder Sache passen), sonst 0.
neu: wenn 0, ein kurzer deutscher Name (1 bis 3 Wörter, höchstens 30 Zeichen) für ein neues Projekt. Was zusammengehört, bekommt genau denselben Namen: fortlaufende Nummern, dieselbe Sache, dieselben Tage. Eigennamen bleiben.
Namenlose Grundkörper (Cube, Cylinder, Würfel, Rounded Rectangle) und Probestücke ohne erkennbare Sache: neu = "Kleine Probedrucke".
Rate nicht: Ein eigenes neues Projekt ist besser als das falsche."""
SCHEMA = {'type': 'object', 'additionalProperties': False, 'required': ['drucke'], 'properties': {'drucke': {'type': 'array', 'items': {'type': 'object', 'additionalProperties': False, 'required': ['nr', 'projekt', 'neu'],
          'properties': {'nr': {'type': 'integer'}, 'projekt': {'type': 'integer'}, 'neu': {'type': 'string'}}}}}}


def denke(hoechstens=60):
    """the open ones are put to a project, once and for good -> how many"""
    import werkstatt_archiv as A
    import werkstatt_ki as KI
    d, schon = tafel(frisch=True), _lies()['gedacht']
    if d['halb']:
        return 0
    zeile = lambda x: '%s | %s | %s | %s' % (x['name'], time.strftime('%d.%m.%Y', time.localtime(x['laeufe'][-1]['t'])), A.ohne_endung(x['laeufe'][0]['roh'])[:90] + (' (Ordner %s)' % x['projekt'] if x['projekt'] else ''),
                                             ', '.join(A.lesbar(os.path.basename(str(t)))[0] for t in ((x.get('d') or {}).get('teile') or [])[:6]))
    offen = ([(x['id'], zeile(x)) for x in sorted((x for x in d['offen'] if not x.get('nur')), key=lambda x: -x['laeufe'][0]['t'])] + [(LIEGT + n, '%s | | Ordner oder Datei in seiner Ablage, noch nichts davon gedruckt' % schoen(n)) for n in d['lose'] if LIEGT + n not in schon])[:hoechstens]
    if not offen:
        return 0
    eigen = {'druck:' + schluessel(schoen(i[len(LIEGT):])) for i, _ in offen if i.startswith(LIEGT)}
    ziele = [q for q in auswahl() if q['k'] not in eigen]          # (what is still open is no place to put something to)
    nach, bsp = {x['id']: x for x in A._lage['e'] or []}, {}
    for i, h in d['zu'].items():
        if i in nach:
            bsp.setdefault(h, []).append(nach[i]['name'][:28])
    text = 'Seine Projekte:\n%s\n\nNoch ohne Projekt:\n%s' % ('\n'.join('%d. %s%s' % (i + 1, q['name'], ' (%s)' % ', '.join(list(dict.fromkeys(bsp[q['k']]))[:7]) if bsp.get(q['k']) else '') for i, q in enumerate(ziele)),
                                                              '\n'.join('%d. %s' % (i + 1, w) for i, (_, w) in enumerate(offen)))
    r = KI.frage(SYSTEM, text, SCHEMA, aufwand='low', zeit=240)
    neu = {}
    for q in (r or {}).get('drucke') or []:
        n, p = q.get('nr'), q.get('projekt')
        if isinstance(n, int) and 1 <= n <= len(offen):
            if isinstance(p, int) and 1 <= p <= len(ziele):
                neu[offen[n - 1][0]] = ziele[p - 1]['k']
            elif str(q.get('neu') or '').strip():
                neu[offen[n - 1][0]] = NEU + schoen(str(q['neu']))[:40]
    if neu:
        with _sperre:
            d = _lies()
            d['gedacht'].update(neu)
            _schreib(d)
            _tafel.weg()
        print('heimat: %d Drucke zugeordnet' % len(neu), flush=True)
    return len(neu)


def waechter():
    def runde():
        time.sleep(240)
        while True:
            n = 0
            try:
                n = denke()
            except Exception as e:
                print('heimat: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            time.sleep(15 if n else 1800)
    threading.Thread(target=runde, name='heimat', daemon=True).start()

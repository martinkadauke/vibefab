"""vibeFab: one film of a whole project. At the end of a project the user is offered a choice among the time-lapses made by its jobs, to make one common video of them, for every project, also those whose files another thread made. The jobs can be ticked individually.

What belongs together is the folder on the NAS (Projects/<name>): every order of the mill whose plan came from there, every print whose file lay there.

  projekte()        the projects with at least two recordings
  stand(name)       its recordings in the order they were made, each to be ticked: the iPad's pictures of a job, else the mill's own camera, and the prints; its films; what is being made
  bauen(j)          every chosen recording becomes a short piece of the same format with its name in the corner; before them the title over the project's photo, after them the photo itself
  angebot()         projects that are done and have no film yet: offered once (werkstatt_meldungen)

The queue, the pictures' choice and the addresses are werkstatt_film's; a film is made on this server, last in line, and never over 45 MB."""
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_fakten as FA
import werkstatt_film as FI
import werkstatt_fraese as F
import werkstatt_schnitt as SCHNITT
import werkstatt_vibemill as V
import werkstatt_worte

HIER = Path(__file__).resolve().parent
VORN, JE, WEICH, HINTEN, WENIG = 2.5, 1.7, .35, 4.0, 1.4          # (s) the title, the photo at the end, the shortest piece
_wo, _merk = {}, dict(t=0, d={})


def _ordner(m):
    k = (m['id'], str(m.get('erstellt')))
    if k not in _wo:
        if len(_wo) > 600:
            _wo.clear()
        _wo[k] = ABLAGE.zu_mappe(m['id'], m.get('projekt') or '')
    return _wo[k]


def _gleich(a):
    return ABLAGE._gleichnamig(str(a or ''))


def _wach(sek=45):
    """waits until the archive of the prints has been read once -> had it to?"""
    import werkstatt_archiv as A
    if A._lage['e']:
        return False
    A.stand('', 0, 1)
    ende = time.time() + sek
    while not A._lage['e'] and time.time() < ende and not A._lage.get('fehler'):
        time.sleep(.4)
    _merk['t'] = 0
    return True


def _sammeln():
    """{folder: dict(titel, mappen, drucke: [(entry, which run)])}, looked through at most every half minute"""
    if time.time() - _merk['t'] < 30:
        return _merk['d']
    d = {}
    for m in F._leise('/api/mappen', 45, []) or []:
        if m.get('id') and not str(m['id']).startswith('hand/'):          # (the photo corner is a family's)
            d.setdefault(_ordner(m), dict(titel='', mappen=[], drucke=[]))['mappen'].append(m)
    nach = {_gleich(n): n for n in d}
    try:
        import werkstatt_archiv as A
        A.stand('', 0, 1)
        eintraege = list(A._lage['e'])
        halb = not eintraege and not A._lage.get('fehler')
    except Exception as e:          # (the archive reads its files for the first time: the mill's part is there already)
        print('projektfilm archiv:', type(e).__name__, str(e)[:160], flush=True)
        eintraege, halb = [], True
    import werkstatt_zugehoerig as Z          # (the one place that says whose a print is: the project's page asks there too)
    import werkstatt_bambu as BA
    ohne, wessen, im_namen, wem = [], {}, Z.im_namen(), Z.finder()
    bambu = {x['id']: BA.VOR + k for k, q in BA.gruppen().items() for x in q['l']}          # (what came out of Bambu Studio is a project too, with its old recordings and those of what was printed anew from here)
    for x in eintraege:
        for i, r in enumerate(x['laeufe']):
            wo = wem(r)
            if wo == []:          # (it belongs to nobody)
                continue
            p, roh = (wo or [''])[0] or r.get('projekt') or x.get('projekt') or '', _gleich(r.get('roh'))          # (the folder it lies in counts more than the word in its name: a file named after one project but lying in another project's folder belongs to that folder's project)
            n = p if p.startswith(BA.VOR) else nach.get(_gleich(p)) if p else next((n for k, n in nach.items() if len(k) > 7 and roh.startswith(k)), None)          # ("gartenstrassen-vogelhaus_treppe-balkon_petg": filed under no project, but it says so)
            if not n and not p:
                p = im_namen(r.get('roh') or '')
                n = nach.get(_gleich(p)) if p else None
            if not n and not p:
                n = p = bambu.get(x['id']) or ''
            if (n or p) and x['id'] not in wessen:          # (for the print's own page: the way to its project)
                wessen[x['id']] = n or ABLAGE.zu_name(p)
            if not r.get('film') and r.get('z') != 'fertig':
                continue
            if not r.get('film'):          # (printed, and nobody filmed it or the film is gone: it is reported, or the user looks for it)
                ohne.append((n or (ABLAGE.zu_name(p) if p else ''), r))
                continue
            if not n and p:
                n = ABLAGE.zu_name(p)
                nach[_gleich(p)] = nach[_gleich(n)] = n
            if n:
                d.setdefault(n, dict(titel='', mappen=[], drucke=[]))['drucke'].append((x, i))
            for o in (wo or [])[1:]:          # (the same print file lies in another project's folder too: it is on that page, so its recording is there as well)
                o = nach.get(_gleich(o)) or o
                if o != n:
                    d.setdefault(o, dict(titel='', mappen=[], drucke=[]))['drucke'].append((x, i))
    import werkstatt_hand          # (what the user filmed of their own work: pouring, gluing, putting together)
    for o, l in werkstatt_hand.serien().items():
        d.setdefault(nach.get(_gleich(o)) or o, dict(titel='', mappen=[], drucke=[]))['hand'] = [dict(s, projekt=o) for s in l]
    for n, r in ohne:
        if n in d:
            d[n].setdefault('ohne', []).append(dict(name=r.get('name') or r['roh'], t=r['t']))
    for n, x in d.items():
        if n.startswith(BA.VOR):
            x['titel'] = BA.titel(BA.gruppen().get(n[len(BA.VOR):]) or dict(titel='3D-Druck'))
            continue
        t = next((str(m.get('titel') or '').split(' – ')[0].strip() for m in sorted(x['mappen'], key=lambda m: -F._datum(m.get('erstellt'))) if ' – ' in str(m.get('titel') or '')), '')
        x['titel'] = t or werkstatt_worte.umlaute(n.replace('_', ' '))
    for s, l in ABLAGE.systeme().items():          # (a system has what its devices have)
        d.setdefault(s, dict(titel=werkstatt_worte.umlaute(s.replace('_', ' ')), mappen=[], drucke=[]))['auch'] = [d[g] for g in l if g in d]
    _merk.update(t=0 if halb else time.time(), d=d, wessen=wessen)          # (halb: the archive was not read yet; nobody goes by that for half a minute)
    return d


def projekt_von(eintrag):
    """the folder of the project a print of the archive belongs to, or ''"""
    _sammeln()
    return (_merk.get('wessen') or {}).get(eintrag) or ''


def _finde(name):
    d = _sammeln()
    n = name if name in d else next((n for n in d if _gleich(n) == _gleich(name)), None)
    if not n and _wach():          # (right after a start the archive of the prints is not read yet: then nobody says that there is nothing)
        d = _sammeln()
        n = name if name in d else next((n for n in d if _gleich(n) == _gleich(name)), None)
    if not n:
        raise LookupError('Zu diesem Projekt gibt es keine Aufnahmen.')
    return n, d[n]


DAZU = ABLAGE.werkstatt('projektfilm_dazu.json')          # {project: [recordings from elsewhere that the user has added]}


def _dazu(name=None, neu=None):
    try:
        d = json.loads(DAZU.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    if neu is not None:
        d[name] = neu[-60:]
        tmp = DAZU.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, DAZU)
    return d.get(name) or [] if name else d


# ---------------------------------------------------------------- its title (title pictures and texts can be set for the time-lapse videos; possible title pictures are all renders within the project)
TITEL = ABLAGE.werkstatt('projektfilm_titel.json')          # {project: {text, unter, bild, ohne_text: '1' when nothing is to be explained in the film}}; what is missing there is chosen by itself


def _titel(name, neu=None):
    try:
        d = json.loads(TITEL.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    if neu is not None:
        d[name] = {k: v for k, v in neu.items() if v}
        tmp = TITEL.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, TITEL)
    return d.get(name) or {}


def titelbilder(name):
    """{address: a function that gives the picture} of every photo and drawing there is of this project"""
    import werkstatt_titelbild
    out = {u: f.read_bytes for u, f in werkstatt_titelbild.alle(name).items()}          # (what was made as requested)
    pid = ABLAGE.wem(name)
    if pid:
        for f in sorted(ABLAGE.projekt(pid, 'renders').glob('*/stand.json'), key=lambda f: (f.parent.name != 'deckbild', -f.stat().st_mtime)):
            for b in FI._lies(f, {}).get('images') or []:
                w = f.parent / b
                if w.is_file():
                    out['/p/%s/vibe/render/%s/%s?v=%d' % (pid, f.parent.name, b, w.stat().st_mtime)] = w.read_bytes
    try:
        import werkstatt_blatt
        import werkstatt_projekt
        import werkstatt_projekte as PR
        bl = werkstatt_projekt.roh(name)
        fotos = [b.replace('&klein=1', '') for s in bl['stuecke'] + bl['drucke'] for b in [PR._schaubild(s.get('schau'))] if b]
        for u in dict.fromkeys(bl['bilder'][:12] + fotos + bl['bilder'][12:]):
            out.setdefault(u, lambda u=u: werkstatt_blatt._aus_adresse(u))
    except (LookupError, OSError, ValueError, KeyError) as e:
        print('projektfilm titelbilder:', type(e).__name__, str(e)[:120], flush=True)
    return dict(list(out.items())[:40])


def _gewaehlt(t):
    """the pictures of a title, in the order in which they come one after the other; several pictures can be chosen for a video title (formerly there was one)"""
    return [str(b) for b in t.get('bilder') or []] or ([t['bild']] if t.get('bild') else [])


def _vorn(n):
    """how long the title stands: one picture as long as it takes to read the words, several one after the other"""
    return VORN if n < 2 else round(n * JE, 2)


def _titelfotos(name, x, work):
    """the pictures chosen, as files; none chosen: the best there is"""
    da, out = titelbilder(name), []
    ohne = lambda u: u.split('&v=')[0].split('?v=')[0]
    for i, b in enumerate(_gewaehlt(_titel(name))[:6]):
        f = next((q for u, q in da.items() if ohne(u) == ohne(b)), None)
        try:
            if f:
                w = work / ('titelfoto%d' % i)
                w.write_bytes(f())
                out.append(w)
        except (OSError, LookupError, ValueError) as e:
            print('projektfilm titelfoto:', type(e).__name__, str(e)[:120], flush=True)
    if not out:
        w = _titelfoto(name, x, work)
        out = [w] if w else []
    return out


def _titelfoto(name, x, work):
    """the picture chosen, else the best there is of the thing itself"""
    b, da = (_gewaehlt(_titel(name)) or [None])[0], titelbilder(name)
    ohne = lambda u: u.split('&v=')[0].split('?v=')[0]
    f = next((q for u, q in da.items() if b and ohne(u) == ohne(b)), None)
    if not f:
        alt = _foto(x)
        if alt and not any('was=ganz' in u for u in da):
            return alt
        f = next(iter(da.values()), None)
    if f:
        try:
            w = work / 'titelfoto'
            w.write_bytes(f())
            return w
        except (OSError, LookupError, ValueError) as e:
            print('projektfilm titelfoto:', type(e).__name__, str(e)[:120], flush=True)
    return _foto(x)


def _unter(l):
    """[recordings] -> "11 Fräsjobs · 3 Drucke · 12.2026" """
    monat = lambda t: time.strftime('%m.%Y', time.localtime(t))
    if not l:
        return ''
    a, b = monat(min(q['t'] for q in l)), monat(max(q['t'] for q in l))
    fr, dr = sum(q['art'] != 'druck' for q in l), sum(q['art'] == 'druck' for q in l)
    return ' · '.join(t for t in ('%d Fräsjobs' % fr if fr > 1 else 'Ein Fräsjob' if fr else '', '%d Drucke' % dr if dr > 1 else 'ein Druck' if dr else '', a if a == b else '%s bis %s' % (a, b)) if t)


def titelkarte(name, nr=0):
    """the title as it will stand in the film, small -> JPEG. nr: with which of its pictures"""
    n, x = _finde(name)
    t, work = _titel(n), ABLAGE.arbeit('titelkarte')
    try:
        fotos = _titelfotos(n, x, work)
        foto = fotos[min(max(0, nr), len(fotos) - 1)] if fotos else None
        r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-B', str(HIER / 'projektfilm_karte.py')], text=True, capture_output=True, timeout=60,
                           input=json.dumps(dict(w=960, h=540, titel=t.get('text') or x['titel'], unter=t.get('unter') or _unter([q for q in quellen(x, n) if q['an']]), foto=str(foto or ''), aus=str(work), namen=[])))
        if r.returncode:
            raise RuntimeError('Die Titelkarte ließ sich nicht zeichnen.')
        _ff(['-i', str(work / 'titel.png'), '-frames:v', '1', '-q:v', '4', str(work / 't.jpg')], 30)
        return 'image/jpeg', (work / 't.jpg').read_bytes()
    finally:
        shutil.rmtree(work, ignore_errors=True)


_ueberall = dict(t=0, d={})


def ueberall():
    """{k: (recording, the things of its project)} of all there is, also prints that belong to no project"""
    if time.time() - _ueberall['t'] > 60:
        d, alle = {}, _sammeln()
        for n, x in alle.items():
            for q in quellen(x):
                d[q['k']] = (dict(q, woher=x['titel']), x)
        try:
            import werkstatt_archiv as A
            for e in list(A._lage['e']):
                for i, r in enumerate(e['laeufe']):
                    if r.get('film') and 'd|%s|%d' % (e['id'], i) not in d:
                        x = dict(titel=r.get('projekt') or e.get('projekt') or '3D-Druck', mappen=[], drucke=[(e, i)])
                        for q in quellen(x):
                            d[q['k']] = (dict(q, woher=x['titel']), x)
        except (KeyError, OSError, ValueError) as e:
            print('projektfilm ueberall:', type(e).__name__, str(e)[:160], flush=True)
        _ueberall.update(t=time.time(), d=d)
    return _ueberall['d']


def woher(q, x):
    """the things this recording is found in: the project's own, or those of the one it was added from"""
    return ueberall()[q['k']][1] if q.get('dazu') else x


def suche(name, text):
    """(further recordings can be added with a plus, via a popup with a search mask) -> the newest first"""
    n, x = _finde(name)
    da, worte = {q['k'] for q in quellen(x, n)}, str(text or '').casefold().split()
    l = [q for k, (q, _) in ueberall().items() if k not in da and all(w in ('%s %s %s' % (q['name'], q['stueck'], q['woher'])).casefold() for w in worte)]
    import werkstatt_vorschau as VS
    return [dict(q, v=VS.fertig(q)) for q in sorted(l, key=lambda q: -q['t'])]          # (all of them: the list once stopped at sixty, and most were missing)


def _ohne_projekt(n, projekt):
    """"Kleines vogelhaus dach" in the film of the kleines Vogelhaus -> "Dach" """
    wort = lambda s: re.findall(r'\w+', str(s))
    a, b = wort(n), [_gleich(w) for w in wort(str(projekt or '').replace('_', ' '))]
    if b and len(a) > len(b) and [_gleich(w) for w in a[:len(b)]] == b:
        rest = re.sub(r'^\W+', '', re.sub(r'^(?:\W*\w+){%d}' % len(b), '', str(n)))
        return ' '.join(w[:1].upper() + w[1:] for w in rest.split()) or n
    return n


def quellen(x, name=None):
    """name: with what was added to this project
    every recording of the project -> [{k, art, name, stueck, t, min, n, bild, an}] in the order they were made. an: ticked from the start, one for each job: the iPad's pictures, else the mill's camera"""
    out, auch = [], (x.get('auch') or []) if name else []          # (with its name: this project's own list; without: everybody's, where nothing counts twice)
    for m in [m for q in [x, *auch] for m in q['mappen']]:
        stueck, hat = str(m.get('titel') or '').split(' – ', 1)[-1] if ' – ' in str(m.get('titel') or '') else m.get('werkstueck') or m.get('titel') or '', set()
        for s in FI.serien(m):
            if s['bilder'] < 10:
                continue
            gut = s['bilder'] >= 40 and not s['job'].endswith(FI.DAVOR)
            if gut:
                hat.add(s['job'])
            out.append(dict(k='i|%s|%s' % (m['id'], s['job']), art='ipad', name=s['name'], stueck=stueck, t=s['von'] or 0, min=round(((s['bis'] or 0) - (s['von'] or 0)) / 60), n=s['bilder'], an=gut,
                            bild='/werkstatt/bild?was=ipadbild&mappe=%s&job=%s&n=%d' % (F.quote(m['id'], safe=''), F.quote(s['job'], safe=''), s['bilder'] // 500)))
        zuletzt = set()
        for l in FI.laeufe(m):          # (the newest first: of a job that ran twice the last one counts)
            job = FI._stamm(l['datei'])
            out.append(dict(k='l|%s|%s' % (m['id'], l['k']), art='fraese', name=l['name'], stueck=stueck, t=l['t'], min=l['min'], n=0, an=job not in hat and job not in zuletzt and l['min'] >= 3,
                            bild='/werkstatt/filme/datei?mappe=%s&k=%s' % (F.quote(m['id'], safe=''), l['bild']) if l['bild'] else ''))
            zuletzt.add(job)
    for s in [s for q in [x, *auch] for s in q.get('hand') or []]:
        n, von, bis = len(s['namen']), FI._t(s['namen'][0]) or 0, FI._t(s['namen'][-1]) or 0
        if n >= 10:
            out.append(dict(k='h|%s|%s' % (s['projekt'], s['stamm']), art='hand', name=s['titel'], stueck='Von Hand', t=von, min=round((bis - von) / 60), n=n, an=n >= 40, bild='/werkstatt/bild?was=handbild&p=%s&s=%s' % (F.quote(s['projekt'], safe=''), F.quote(s['stamm'], safe=''))))
    import werkstatt_bambu
    for e, i in [p for q in [x, *auch] for p in q['drucke']]:
        r = e['laeufe'][i]
        z = FI._druckziel(r['film'])
        if not z.is_file():
            continue
        out.append(dict(k='d|%s|%d' % (e['id'], i), art='druck', name=werkstatt_bambu.platte(e['id']) or _ohne_projekt(r.get('name') or e['name'], name), stueck='3D-Druck', t=r['t'], min=round((r['netto'] or 0) / 60) or r.get('film_min') or 0, n=0, an=r['z'] in ('fertig', ''),
                        bild='/werkstatt/filme/datei?druck=%s&n=%d&bild=1' % (e['id'], i)))
    extra = _dazu(name) if name else []
    if extra:
        alle = ueberall()
        out += [dict(alle[k][0], dazu=True, stueck=alle[k][0]['woher'], an=True) for k in extra if k in alle and not any(q['k'] == k for q in out)]
    return _ordnen(sorted(out, key=lambda q: q['t']), _reihe(name) if name else [])


REIHE = ABLAGE.werkstatt('projektfilm_reihe.json')          # {project: [its recordings in the user's order]} (the order can be edited by drag and drop)


def _reihe(name, neu=None):
    try:
        d = json.loads(REIHE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    if neu is not None:
        d[name] = neu[:300]
        if not neu:
            d.pop(name)
        tmp = REIHE.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, REIHE)
    return d.get(name) or []


def _ordnen(l, reihe):
    """as the user has put them; what has come since stands behind the one that was made before it"""
    if not reihe:
        return l
    je = {q['k']: q for q in l}
    out = [je[k] for k in reihe if k in je]
    for i, q in enumerate(l):
        if q['k'] not in reihe:
            davor = next((p for p in reversed(l[:i]) if p in out), None)
            out.insert(out.index(davor) + 1 if davor else 0, q)
    return out


def filme(name):
    """the project's films, the newest first"""
    out = []
    for f in ABLAGE.filme(name).glob('*.json'):
        d = FI._lies(f, {})
        film = f.with_suffix('.mp4')
        if d.get('projekt') and film.is_file():
            out.append(dict({k: d.get(k) for k in ('namen', 'sek', 't', 'hoch')}, k=FI._k(film), name=film.stem, mb=round(film.stat().st_size / 1e6, 1), bild=FI._k(film.with_suffix('.jpg')), _wege=[film, film.with_suffix('.jpg')]))
    return sorted(out, key=lambda x: -(x['t'] or 0))


def stand(name):
    n, x = _finde(name)
    q = quellen(x, n)
    import werkstatt_vorschau
    t = _titel(n)
    import werkstatt_titelbild
    return dict(projekt=n, titel=x['titel'], titelbild=werkstatt_titelbild.stand(n), karte=dict(text=t.get('text') or x['titel'], unter=t.get('unter') or _unter([e for e in q if e['an']]), eigen=bool(t), erklaeren=not t.get('ohne_text'), bild=(_gewaehlt(t) or [''])[0], bilder=_gewaehlt(t), je=JE, v=abs(hash(json.dumps([t, len(q)], sort_keys=True))) % 10 ** 9), quellen=q, ohne=sorted(x.get('ohne') or [], key=lambda r: r['t']), vorschau=werkstatt_vorschau.stand(n, q), filme=FI._ohne(filme(n)), rechnet=FI._laufend('projekt|' + n), laengen=FI.LAENGEN[1:], sek=30 if sum(e['an'] for e in q) < 7 else 60, fertig=_fertig(x))


def _fertig(x):
    """has every order of it been milled to its end?"""
    offen = [m for m in x['mappen'] if not (m.get('archiviert') or m.get('ort') == 'archiv')]
    return bool(x['mappen'] or x['drucke']) and all((j.get('gefraest') or {}).get('zeit') or j.get('extern') for m in offen for j in m.get('jobs') or [])


_kurz = dict(t=0, d=[])


def projekte():
    """[{projekt, titel, n, filme, t, bild, fertig}], the newest first"""
    if time.time() - _kurz['t'] > 60:
        out = []
        for n, x in _sammeln().items():
            q = quellen(x)
            if len(q) > 1:
                out.append(dict(projekt=n, titel=x['titel'], n=len(q), filme=len(filme(n)), t=max(e['t'] for e in q), fertig=_fertig(x), bild=next((e['bild'] for e in reversed(q) if e['an'] and e['bild']), '')))
        _kurz.update(t=time.time(), d=sorted(out, key=lambda e: -e['t']))
    return _kurz['d']


def zu(mid):
    """for a piece's own page: its project, when there is more of it than this piece -> {projekt, titel, n} or None"""
    for n, x in _sammeln().items():
        if any(m['id'] == mid for m in x['mappen']):
            z = len(quellen(x))
            return dict(projekt=n, titel=x['titel'], n=z) if z > 1 and len(x['mappen']) + len(x['drucke']) + len(x.get('hand') or []) > 1 else None
    return None


def fuer(pid):
    """for the page of a project made here (vibe-fertigen.js): {projekt, n, filme} or None"""
    n = ABLAGE.projektordner(pid).name
    d = _sammeln()
    n = n if n in d else next((k for k in d if _gleich(k) == _gleich(n)), None)
    z = len(quellen(d[n])) if n else 0
    return dict(projekt=n, n=z, filme=len(filme(n))) if z > 1 else None


def _alles_gemacht(name):
    """a project made here is done when every part of it is made, not as soon as nothing waits at a machine"""
    pid = ABLAGE.wem(name)
    if not pid:
        return True
    import projects as P
    import werkstatt_wege as W
    with P.database() as db:
        l = [g for g in W.stand(db, pid)['teile'] if g['weg'] in ('druck', 'fraesen', 'laser')]
    return bool(l) and all(g.get('fertig') for g in l)


def _am_werk(name):
    """is one of the machines at work on it right now? (otherwise a project could be announced as finished while a print of it still has minutes to go)"""
    import werkstatt_meldungen as M
    try:
        d = M.drucker() or {}
        if d.get('z') in M.DRUCKT and (_gleich(name) in (_gleich(d.get('titel')), _gleich(d.get('projekt'))) or _gleich(d.get('name')).startswith(_gleich(name))):
            return True
    except (OSError, ValueError, LookupError, RuntimeError):
        pass
    l = (F._leise('/api/status', 20, {}) or {}).get('lauf') or {}
    return l.get('status') in M.FRAEST and any(m['id'] == l.get('mappe') for m in _finde(name)[1]['mappen'])


STILL = 8 * 3600          # (s) so long nothing has been made of it: then it is over for today, not only between two jobs


def angebot():
    """projects that were finished in the last days and have no film yet"""
    out = []
    for p in projekte():
        if p['fertig'] and not p['projekt'].startswith('druck:') and not p['filme'] and p['n'] >= 3 and STILL < time.time() - p['t'] < 4 * 86400:
            try:
                if not _am_werk(p['projekt']) and _alles_gemacht(p['projekt']):
                    out.append(p)
            except (LookupError, OSError, ValueError, KeyError, TypeError) as e:
                print('projektfilm angebot %s: %s: %s' % (p['projekt'], type(e).__name__, str(e)[:160]), flush=True)
    return out


def anbieten():
    """a word on the start page, once for each state of a project; gone when the user has seen it or a film is there"""
    import werkstatt_meldungen as M
    for p in angebot():
        M.sage('projektfilm|%s|%d' % (p['projekt'], round(p['t'])), 'projekt', 'projektfilm', 'info', p['titel'] + ': alle Teile fertig', 'Ein Video aus %d Aufnahmen machen?' % p['n'], tag='projektfilm-' + p['projekt'],
               ziel='/werkstatt#projektvideo=' + F.quote(p['projekt'], safe=''), leise=True)


def waechter():
    import threading

    def runde():
        time.sleep(240)
        while True:
            try:
                anbieten()
            except Exception as e:
                print('projektfilm waechter:', type(e).__name__, str(e)[:200], flush=True)
            time.sleep(900)
    threading.Thread(target=runde, name='projektfilm', daemon=True).start()


# ---------------------------------------------------------------- making it
def _dauern(l, ganz):
    """how long each piece is shown: a long job longer than a short one, but not ten times as long; none under WENIG, none longer than there are pictures for. l: [(real minutes, seconds there are at most)]"""
    g = [max(1.0, m) ** .4 for m, _ in l]
    s = [0.0] * len(l)
    fest = set()
    for _ in range(12):
        rest, sg = ganz - sum(s[i] for i in fest), sum(g[i] for i in range(len(l)) if i not in fest)
        neu = set()
        for i in range(len(l)):
            if i in fest:
                continue
            s[i] = rest * g[i] / sg if sg else 0
            oben = max(.8, l[i][1])
            if s[i] < WENIG or s[i] > oben:
                s[i] = min(max(s[i], WENIG), oben)
                neu.add(i)
        if not neu:
            break
        fest |= neu
    return [round(v, 2) for v in s]


def _ffprobe(w):
    r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height,avg_frame_rate:format=duration', '-of', 'json', str(w)], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    d = json.loads(r.stdout or '{}')
    s = (d.get('streams') or [{}])[0]
    a, b = (int(v) for v in str(s.get('avg_frame_rate') or '0/1').split('/'))
    return int(s.get('width') or 0), int(s.get('height') or 0), float((d.get('format') or {}).get('duration') or 0), a / b if b else 0.0


def _quelle(q, x):
    """what ffmpeg needs of one recording -> dict(w, h, hoechstens seconds, and either its pictures or its film)"""
    art, wer, was = q['k'].split('|', 2)
    if art == 'i':
        o, je = FI._namen(wer)
        alle, passt = FI._ein_format(o, je.get(was) or [])
        if len(alle) < 10:
            raise ValueError('zu wenige Bilder')
        w, h = FI._masse(o / alle[len(alle) // 2]) or (4, 3)
        return dict(w=w, h=h, hoechstens=len(alle) / 12, ordner=o, bilder=alle, passt=passt)
    if art == 'h':
        s = next(s for s in x.get('hand') or [] if s['projekt'] == wer and s['stamm'] == was)
        alle, passt = FI._ein_format(s['ordner'], s['namen'])
        w, h = FI._masse(s['ordner'] / alle[len(alle) // 2]) or (4, 3)
        return dict(w=w, h=h, hoechstens=len(alle) / 12, ordner=s['ordner'], bilder=alle, passt=passt)
    if art == 'l':
        m = next(m for m in x['mappen'] if m['id'] == wer)
        film = next(l['_wege'][0] for l in FI.laeufe(m) if l['k'] == was)
    else:
        e, i = next((e, i) for e, i in x['drucke'] if e['id'] == wer and str(i) == was)
        film = FI._druckziel(e['laeufe'][i]['film'])
    w, h, dauer, fps = _ffprobe(film)
    if not w or not h or dauer < .5 or fps <= 0:
        raise ValueError('kein Film')
    return dict(w=w, h=h, hoechstens=dauer * fps / FI.FPS, film=film, menge=int(dauer * fps))


def _ff(args, zeit=1800, sek=0):
    s = SCHNITT.offen()
    if s:          # (only written down: all steps of a film go together to the computer that cuts it)
        s.ff(args, sek)
        return
    r = subprocess.run(FI._leise(['ffmpeg', '-y', '-hide_banner', '-loglevel', 'error', '-nostdin', *args]), capture_output=True, text=True, timeout=zeit, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError('ffmpeg %d: %s' % (r.returncode, r.stderr[-400:]))


ROH = ['-an', '-r', str(FI.FPS), '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '17', '-pix_fmt', 'yuv420p', '-g', '60', '-video_track_timescale', '30000', '-threads', '4']


def _zu_sehen(von, bis, a, b):
    """is this sentence there long enough in the recording from a to b to be read, not only a flash? (a rest of a fifth of a second once reached into the next recording, was to be gone before that began, and broke off a film with six title pictures)"""
    return min(bis, b) - max(von, a) >= .6


def _stueck(q, sek, W, H, name, ziel, work, texte=()):
    """one recording in the film's format, with its name in the corner. A picture that stands upright in a lying film gets itself, blurred, as a background. texte: what is explained meanwhile, [(picture, x, y, from, to)] in seconds of
    this recording; one that began in the recording before is there from the start, one that goes on into the next stays to the end"""
    n = max(8, round(sek * FI.FPS))
    if q.get('film'):
        jedes = max(1, q['menge'] // n)
        ein, vor = ['-i', str(q['film'])], 'select=not(mod(n\\,%d)),setpts=N/%d/TB' % (jedes, FI.FPS)
    else:
        l, zahl = q['bilder'], min(len(q['bilder']), n)
        wahl = [b for b in (l[i * len(l) // zahl] for i in range(zahl)) if q['passt'](b)]
        rate = FI.FPS if len(l) >= n else max(8.0, len(wahl) / sek)
        liste = work / (ziel.stem + '.txt')
        liste.write_text(''.join("file '%s'\n" % str(q['ordner'] / b).replace("'", "'\\''") for b in wahl), encoding='utf-8')
        ein, vor = ['-f', 'concat', '-safe', '0', '-r', '%.3f' % rate, '-i', str(liste)], 'deflicker=size=5:mode=pm'
    passt = .84 < (q['w'] / q['h']) / (W / H) < 1.19
    deckt = lambda b, h: 'scale=%d:%d:force_original_aspect_ratio=increase,crop=%d:%d' % (b, h, b, h)
    bild = '[0:v]%s,%s,setsar=1[v]' % (vor, deckt(W, H)) if passt else (
        '[0:v]%s,split[a][b];[a]%s,gblur=sigma=12,eq=brightness=-.14,scale=%d:%d[h];[b]scale=%d:%d:force_original_aspect_ratio=decrease[f];[h][f]overlay=(W-w)/2:(H-h)/2,setsar=1[v]' % (vor, deckt(W // 4 // 2 * 2, H // 4 // 2 * 2), W, H, W, H))
    # (over the single recording, not over the finished film: there ffmpeg 9 waited for ever for pictures that begin later)
    dazu, kette = [], bild + ';[1:v]format=rgba,fade=in:st=0:d=0.25:alpha=1[n];[v][n]overlay=0:0:shortest=1[o0]'
    texte = [t for t in texte if _zu_sehen(t[3], t[4], 0, sek)]
    for i, (png, x, y, von, bis) in enumerate(texte):
        dazu += ['-loop', '1', '-framerate', str(FI.FPS), '-i', str(png)]
        weg = min(.3, (min(bis, sek) - max(von, 0)) / 2)          # (it goes within the time it has, never before the recording begins)
        kette += ';[%d:v]format=rgba%s%s[t%d];[o%d][t%d]overlay=%d:%d:shortest=1[o%d]' % (i + 2, ',fade=in:st=%.2f:d=0.25:alpha=1' % von if von > 0 else '', ',fade=out:st=%.2f:d=%.2f:alpha=1' % (bis - weg, weg) if bis < sek else '', i, i, i, x, y, i + 1)
    _ff([*ein, '-loop', '1', '-framerate', str(FI.FPS), '-i', str(name), *dazu, '-filter_complex', kette + ';[o%d]format=yuv420p[o]' % len(texte), '-map', '[o]', '-t', '%.2f' % sek, *ROH, str(ziel)])


def _karte(bild, sek, W, H, ziel, langsam=False):
    n = round(sek * FI.FPS)
    v = "zoompan=z='1+.05*on/%d':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=%d:s=%dx%d:fps=%d" % (n, n, W, H, FI.FPS) if langsam else 'scale=%d:%d' % (W, H)
    _ff([*([] if langsam else ['-loop', '1', '-framerate', str(FI.FPS)]), '-i', str(bild), '-vf', v + ',fade=in:st=0:d=0.3,setsar=1,format=yuv420p', '-t', '%.2f' % sek, *ROH, str(ziel)])


def _titelfolge(work, n, W, H, ziel):
    """the title with its pictures one after the other, each melting into the next; the words stay where they are"""
    if n < 2:
        _karte(work / 'titel.png', VORN, W, H, ziel)
        return
    rein, kette, vor = [], [], '0:v'
    for i in range(n):
        rein += ['-loop', '1', '-framerate', str(FI.FPS), '-t', '%.2f' % (JE + (WEICH if i < n - 1 else 0)), '-i', str(work / ('titel%d.png' % i if i else 'titel.png'))]
    for i in range(1, n):
        kette.append('[%s][%d:v]xfade=transition=fade:duration=%.2f:offset=%.2f[x%d]' % (vor, i, WEICH, i * JE, i))
        vor = 'x%d' % i
    kette.append('[%s]scale=%d:%d,fade=in:st=0:d=0.3,setsar=1,format=yuv420p[v]' % (vor, W, H))
    _ff([*rein, '-filter_complex', ';'.join(kette), '-map', '[v]', '-t', '%.2f' % (n * JE), *ROH, str(ziel)])


def _foto(x):
    """the best picture there is of the thing itself: the photo of its last job that is a finished piece, else of a print"""
    import werkstatt_schaubild as SB
    for m in sorted((m for m in x['mappen'] if not re.search(r'opferplatte|probe', str(m.get('titel')), re.I)), key=lambda m: -F._datum(m.get('erstellt'))):
        for j in reversed([j['datei'] for j in m.get('jobs') or [] if str(j.get('datei') or '').lower().endswith('.nc')]):
            try:
                o = SB._ordner(m['id'], j)[1]
                return o / json.loads((o / 'fertig.json').read_text(encoding='utf-8'))['bilder'][0]
            except (OSError, ValueError, LookupError, IndexError):
                continue
    return None


def bauen(j):
    """-> the finished film"""
    import werkstatt_rechenbuch as RB
    with RB.mit('Projektvideo', '%d Aufnahmen' % len(j['clips']), str(j.get('titel') or 'Projektvideo')):
        return _bauen(j)


def _ecke(W, H, masse, streifen):
    """where an explanation lies: below on the right, in line with the strips of the recordings that run meanwhile (left, top, right, bottom); above them where it would touch one"""
    rand, (b, h) = round(min(W, H) * .045), masse
    x, y = max(0, W - rand - b), H - rand - h
    im_weg = [s for s in streifen if s[2] + rand // 2 > x and s[3] > y]
    return x, max(0, min(s[1] for s in im_weg) - round(rand * .4) - h if im_weg else y)


def _bauen(j):
    name, x = _finde(j['projekt'])
    da = {q['k']: q for q in quellen(x, name)}
    l = []
    for k in j['clips']:
        if k in da:
            try:
                l.append((da[k], _quelle(da[k], woher(da[k], x))))
            except (ValueError, StopIteration, OSError) as e:
                print('projektfilm: %s bleibt weg: %s' % (k, e), flush=True)
    if not l:
        raise ValueError('Von diesen Aufnahmen ist keine mehr da.')
    rang = {q['k']: i for i, q in enumerate(quellen(x, name))}          # (the order the user has given them)
    l.sort(key=lambda q: rang.get(q[0]['k'], 999))
    work = ABLAGE.arbeit('projektfilm')
    fotos = _titelfotos(name, x, work)
    foto, vorn = fotos[0] if fotos else None, _vorn(len(fotos))
    zeiten = _dauern([(q['min'], e['hoechstens']) for q, e in l], max(4.0, j['sek'] - vorn - (HINTEN if foto else 0)))
    quer = sum(s for (q, e), s in zip(l, zeiten) if e['w'] >= e['h'])
    W, H = (1920, 1080) if quer >= sum(zeiten) / 2 else (1080, 1920)
    schnitt = SCHNITT.Schnitt(name, x['titel'] + ' Projektvideo', j.get('er', True))
    try:
        wort = _titel(name)
        titel_, unter = wort.get('text') or x['titel'], wort.get('unter') or _unter([q for q, _ in l])
        j['schritt'] = 'Fakten'
        texte = [] if wort.get('ohne_text') else FA.texte([q for q, _ in l], x, zeiten, vorn, j['t'])
        r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-B', str(HIER / 'projektfilm_karte.py')], text=True, capture_output=True, timeout=300,
                           input=json.dumps(dict(w=W, h=H, titel=titel_, unter=unter, foto=str(foto or ''), fotos=[str(f) for f in fotos], aus=str(work), fakten=FA.ende([q for q, _ in l], x), texte=[[t['titel'], t['text']] for t in texte], namen=[[q['name'], *(FA.zeilen(q, x) or [q['stueck']])] for q, _ in l])))
        if r.returncode:
            raise RuntimeError('Karten: ' + r.stderr[-300:])
        wo, steht = json.loads(r.stdout), [(vorn + sum(zeiten[:i]), vorn + sum(zeiten[:i + 1])) for i in range(len(zeiten))]
        lage = [_ecke(W, H, wo['texte'][i], [wo['namen'][n] for n, (a, b) in enumerate(steht) if a < t['bis'] and b > t['von']]) for i, t in enumerate(texte)]
        teile = [work / 'a.mp4']
        with SCHNITT.sammeln(schnitt):
            _titelfolge(work, len(fotos), W, H, teile[0])
        for n, ((q, e), s) in enumerate(zip(l, zeiten)):
            if j.get('weg'):
                raise ValueError('Abgebrochen.')
            teile.append(work / ('c%03d.mp4' % n))
            with SCHNITT.sammeln(schnitt):
                a, b = steht[n]          # (a sentence may outlast one recording when the next one shows the same step)
                _stueck(e, s, W, H, work / ('n%03d.png' % n), teile[-1], work, [(work / ('t%03d.png' % i), *lage[i], round(t['von'] - a, 2), round(t['bis'] - a, 2)) for i, t in enumerate(texte)])
        if foto:
            teile.append(work / 'z.mp4')
            with SCHNITT.sammeln(schnitt):
                _karte(work / 'ende.png', HINTEN, W, H, teile[-1], langsam=True)
        liste = work / 'alle.txt'
        liste.write_text(''.join("file '%s'\n" % t for t in teile), encoding='utf-8')
        sek = vorn + sum(zeiten) + (HINTEN if foto else 0)
        kbit = int(min(8000, FI.MAX_MB * 8000 * .9 / sek))
        titel = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', '-', x['titel']).strip(' .')[:60]
        ziel = ABLAGE.filme(name, anlegen=True) / ('%s Projektvideo %s.mp4' % (titel, time.strftime('%Y-%m-%d %H%M', time.localtime(j['t']))))
        roh = ziel.with_name('.' + ziel.stem + '.teil.mp4')
        with SCHNITT.sammeln(schnitt):
            _ff(['-f', 'concat', '-safe', '0', '-i', str(liste), '-an', '-c:v', 'libx264', '-preset', 'fast', '-crf', '21', '-maxrate', '%dk' % kbit, '-bufsize', '%dk' % (2 * kbit), '-pix_fmt', 'yuv420p', '-movflags', '+faststart', '-threads', '6', str(roh)], 3600, sek)
        schnitt.laufen(j, roh)
        roh.replace(ziel)
        _ff(['-i', str(work / 'titel.png'), '-vf', "scale='min(720,iw)':-2", '-q:v', '3', str(ziel.with_suffix('.jpg'))]) if foto else _ff(['-ss', '%.1f' % (sek * .6), '-i', str(ziel), '-frames:v', '1', '-vf', "scale='min(720,iw)':-2", str(ziel.with_suffix('.jpg'))])
        ziel.with_suffix('.json').write_text(json.dumps(dict(projekt=name, titel=x['titel'], clips=[q['k'] for q, _ in l], namen=[q['name'] for q, _ in l], sek=round(sek, 1), t=round(time.time()), hoch=H > W), ensure_ascii=False), encoding='utf-8')
        _kurz['t'] = 0
        import werkstatt_meldungen
        werkstatt_meldungen.erledigt('projektfilm-' + name)
        return ziel
    finally:
        shutil.rmtree(schnitt.o, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)


# ---------------------------------------------------------------- orders and addresses
def tat(was, d):
    n, x = _finde(str(d.get('projekt') or ''))
    if was == 'rechnen':
        da = {q['k'] for q in quellen(x, n)}
        clips = [str(k) for k in d.get('clips') or [] if str(k) in da][:80]
        if not clips:
            raise ValueError('Hake mindestens eine Aufnahme an.')
        FI.bestellen('projekt|' + n, int(d.get('sek') or 60), projekt=n, clips=clips, titel=x['titel'], name='Projektvideo')
    elif was == 'titelbild':          # (a picture as requested)
        import werkstatt_titelbild
        werkstatt_titelbild.bestellen(n, d.get('worte'), next((str(b) for b in d.get('bilder') or []), ''), bool(d.get('dazu')))
        import werkstatt_auftrag
        werkstatt_auftrag.merke('titel|' + n, 'film', was, dict(projekt=n, worte=d.get('worte'), bilder=d.get('bilder'), dazu=d.get('dazu')))
    elif was == 'titel':          # (one of the three at a time; empty: chosen by itself again)
        alt = _titel(n)
        neu = {k: str(d[k] or '').strip()[:g] for k, g in (('text', 90), ('unter', 120), ('ohne_text', 1)) if k in d}
        if 'bilder' in d or 'bild' in d:          # (in the order in which the user has ticked them)
            wahl = [str(b)[:400] for b in (d.get('bilder') if isinstance(d.get('bilder'), list) else [d.get('bild')]) if b][:6]
            gibt = {u.split('&v=')[0].split('?v=')[0] for u in titelbilder(n)} if wahl else set()
            if any(b.split('&v=')[0].split('?v=')[0] not in gibt for b in wahl):
                raise LookupError('Dieses Bild gibt es nicht mehr.')
            neu.update(bilder=wahl, bild='')
        _titel(n, {**alt, **neu})
    elif was == 'reihe':          # (dragged into another order)
        da = {q['k'] for q in quellen(x, n)}
        _reihe(n, list(dict.fromkeys(str(k) for k in d.get('reihe') or [] if str(k) in da)))
    elif was == 'dazu':
        k = str(d.get('k') or '')
        if k not in ueberall():
            raise LookupError('Diese Aufnahme gibt es nicht mehr.')
        _dazu(n, [*(q for q in _dazu(n) if q != k), *([] if d.get('an') is False else [k])])
    elif was == 'halt':
        FI.halt('projekt|' + n)
    elif was == 'weg':
        f = next((f for f in filme(n) if f['k'] == d.get('k')), None)
        if not f:
            raise LookupError('Diesen Film gibt es nicht mehr.')
        for w in (*f['_wege'], f['_wege'][0].with_suffix('.json')):
            w.unlink(missing_ok=True)
        _kurz['t'] = 0
    else:
        raise ValueError('Das gibt es hier nicht.')
    return dict(projektfilm=stand(n))


def datei(name, k):
    """-> (path, its name when it is kept) or None"""
    for f in filme(_finde(name)[0]):
        for w in f['_wege']:
            if FI._k(w) == k:
                return w, w.name
    return None

"""vibeFab: one project. There is one kind of it, whatever it came from: a folder on the server, something printed out of Bambu Studio, a design made here, or all three.

A project is known by its name (kennung): its folder below Projects/, or 'druck:<key>' where it has none. Where its content comes from is a matter of the sources and of nothing else:

  werkstatt_projekte.quelle(name)    its folder: orders at the mill, print files, drawings, the model
  werkstatt_bambu.quelle(name)       what was printed out of Bambu Studio, plate by plate

Both answer in the same words (stuecke, drucke, bilder, filme ...). roh() below is the only place that asks which one it is. Everything shown is made here out of that, for every project alike:

  blatt(name)      the page: always the same parts in the same order (FELDER), so that no kind of project can look different and none can be empty
                   bilder · naechstes · werkbank · teile · druck · medien · dateien
  teile            ONE list of what is made of it, milled, lasered or printed, also a milling program that was never handed to the mill
  werkbank         always there. When nobody has built on it yet, the first tap makes the workbench
  dateien          whatever lies in its folder

  drucken()        filament, slicing and loading for the prints that were made for another printer
  dateiliste(), datei()     the files behind the last card

A new source answers in the same words and is added to roh(); a new thing on the page is added to blatt(). vibe/test/werkstatt/test_projekt.py and the trial run before every update open the page of every project there is."""
import json
import os
import re
import time
from pathlib import Path
from urllib.parse import quote

import projects as P
import nasweg
import werkstatt_ablage as ABLAGE
import werkstatt_bambu as BA
import werkstatt_dateien as D
import werkstatt_fraese as F
import werkstatt_gemacht
import werkstatt_projekte as PJ
import werkstatt_projektfilm as PF
import werkstatt_vibemill as V
from werkstatt_merker import Merker

FELDER = ('name', 'titel', 'herkunft', 'bilder', 'foto', 'skizze', 'form', 'formstand', 'naechstes', 'werkbank', 'teile', 'fertig', 'gesamt', 'modellteile', 'druck', 'modelle', 'nimmt', 'gerechnet', 'filme', 'aufnahmen', 'dateien', 'geraete', 'system', 'archiviert', 'liest')
FOLGE = ('laeuft', 'frage', 'offen', 'fertig', 'schlecht', 'datei', 'alt')          # (first what goes on, last what a newer one has replaced)
ZUSAMMEN = 12          # (so many prints for another printer are handled as one: one filament, one button)


def roh(name):
    """what its source knows of it"""
    if not PJ._gibt(name):
        raise LookupError('Dieses Projekt gibt es nicht mehr.')
    return BA.quelle(name) if str(name).startswith(BA.VOR) else PJ.quelle(name)


def _worte(*l):
    return ' · '.join(str(x) for x in l if x)


# ---------------------------------------------------------------- what is made of it
def _gefraest(s):
    n, fertig = s.get('naechster') or {}, not s['rest']
    laeuft = n.get('z') == 'laeuft'
    z = 'frage' if s.get('frage') else 'laeuft' if laeuft else 'fertig' if fertig else 'alt' if s.get('alt') else 'offen'          # (alt: its order is put away; what is made stays made)
    text = 'Neues oder gleiches Brett?' if s.get('frage') else 'Fräst: ' + str(n.get('voll') or '') if laeuft else 'Gefräst' + (', 4. Achse' if werkstatt_gemacht.achse4(s['id']) else '') if fertig else '%s von %s gefräst' % (s['fertig'], s['gesamt']) if s['fertig'] else 'Noch nicht gefräst'
    schau = s.get('schau') or (dict(mappe=s['id'], klein=s['bild'], v=s.get('bv')) if s.get('bild') else None)
    return dict(id='f|' + s['id'], maschine='fraese', name=str(s.get('teil') or s.get('titel') or 'Teil'), z=z, text=text, mehr=_worte('weiter mit ' + n['voll'] if z == 'offen' and s['fertig'] and n.get('voll') else '', re.split(r'\s+\d|\s*[·–,(]', str(s.get('material') or '').strip())[0]), schau=schau, bild='',
                geh=dict(was='job', mappe=n.get('mappe') or s['id'], datei='' if fertig else n.get('datei') or ''))


def _gedruckt(f):
    dauer = '%d h %02d min' % divmod(round(f['min']), 60) if (f.get('min') or 0) >= 60 else '%d min' % round(f['min']) if f.get('min') else ''
    return dict(id='d|' + (f.get('archiv') or f['d']), maschine='3d-druck', name=f['name'], z=f['z'], text=f['text'], mehr=_worte(f.get('stoff'), dauer, '%d g' % round(f['g']) if f.get('g') else ''), schau=f.get('schau'), bild=f.get('bild') or '',
                geh=dict(was='archiv', id=f['archiv']) if f.get('archiv') else dict(was='schau', schau=f.get('schau')))


_mf = dict(t=0, d={})


def beim_fraesdienst():
    """{folder of programs: the order at the mill that was made of it}, today's version or an earlier one"""
    if time.time() - _mf['t'] > 300:
        d = {}
        for m in F._leise('/api/mappen', 45, []) or []:
            if not m.get('id') or str(m['id']).startswith('hand/'):
                continue
            try:
                a = json.loads((V.NAS / 'CNC' / str(m['id']) / 'auftrag.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            for q in [a.get('quelle'), *(f.get('quelle') for f in a.get('fassungen') or [])]:
                t = nasweg.rest(q)
                if t:
                    d.setdefault(t, str(m['id']))
        _mf.update(t=time.time(), d=d)
    return _mf['d']


STAMM = re.compile(r'[-_]v\d+[a-z]?$')


def programme(name):
    """milling programs that lie in its folder and were never handed to the mill: the newest version of each piece"""
    o, je = V.NAS / 'Projects' / str(name) / 'fraesen', {}
    if str(name).startswith(BA.VOR) or not o.is_dir():
        return []
    kennt = beim_fraesdienst()
    bekannt = {STAMM.sub('', w.rsplit('/', 1)[-1]) for w in kennt if w.startswith('Projects/%s/' % name)}
    for q in o.iterdir():
        try:
            if q.name[:1] in '._' or not q.is_dir() or STAMM.sub('', q.name) in bekannt or (q / 'VERALTET.md').is_file():
                continue
            nc = [f for f in q.iterdir() if f.suffix.lower() == '.nc']
            if nc:
                je.setdefault(STAMM.sub('', q.name), []).append((PJ._nummer(q), max(f.stat().st_mtime for f in nc), q, len(nc)))
        except OSError:
            continue
    out = []
    for stamm, l in je.items():
        _, t, q, n = max(l, key=lambda x: x[:2])
        titel = ''
        try:          # (the project is being viewed: its 3D is worked out by the time of the tap)
            import werkstatt_programm as PG
            import werkstatt_zeit
            werkstatt_zeit.stand(PG.kennung('Projects/%s/fraesen/%s' % (name, q.name)), PG._nc(q)[0])
        except (LookupError, OSError, ValueError) as e:
            print('programm vorab %s: %s' % (q.name, str(e)[:120]), flush=True)
        try:
            titel = re.sub(r'^#\s*', '', (q / 'EINRICHTEN.md').read_text(encoding='utf-8', errors='replace').splitlines()[0]).split(' – ')[-1].split(' · ')[0].strip()
        except (OSError, IndexError):
            pass
        bild = next((f for f in sorted(q.glob('*.png'), key=lambda f: (not re.search(r'simulation|ergebnis|schr(?:ae|ä)g', f.name, re.I), f.name))), None)
        out.append(dict(id='o|' + q.name, maschine='fraese', name=(titel if 0 < len(titel) < 60 else '') or stamm.replace('_', ' ').replace('-', ' ').capitalize(), z='datei', text='Gesperrt' if (q / 'gesperrt.json').is_file() else 'Noch nicht an der Fräse', mehr=_worte('%d Dateien' % n if n > 1 else '', D._tag(t)),
                        schau=None, bild=adresse(name, bild.relative_to(V.NAS / 'Projects' / name).as_posix(), True) if bild else '', geh=dict(was='programm', ordner='Projects/%s/fraesen/%s' % (name, q.name))))
    return sorted(out, key=lambda p: p['name'])


# ---------------------------------------------------------------- its workbench
def pid(name):
    import werkstatt_uebernehmen as U
    return (D._projekte().get(name) or {}).get('pid') or U.pid(name)


def werkbank(name):
    """{pid, url}: the way there; url '' as long as it has to be made first (werkstatt_zusammenbau.hin)"""
    import werkstatt_uebernehmen as U
    import werkstatt_zusammenbau as ZB
    p = pid(name)
    if not p or (ZB._laeuft.get(name) or {}).get('z') == 'laeuft':
        return dict(pid='', url='')
    if U.zu(p):
        return dict(pid=p, url=ZB.url(name))
    return dict(pid=p, url='/p/%s/' % quote(p) + ('#vibe=modell' if (D._projekte().get(name) or {}).get('rev') else '#ws=design&vibe=plan'))


def _agent(p):
    """what goes on at the workbench, as the cards of the projects have it"""
    import werkstatt_plan
    with P.database() as db:
        l = [r for r in P.projects(db) if r['id'] == p]
        werkstatt_plan.liste(db, l)
    return l[0] if l else {}


def naechstes(name, q, wb):
    import werkstatt_naechstes
    out = []
    if wb['pid']:
        a, hin = _agent(wb['pid']), '/p/%s/' % quote(wb['pid'])
        if a.get('arbeitet') or a.get('denkt'):
            out.append(dict(was='werkbank', name='Der Agent baut gerade' if a.get('arbeitet') else 'Der Agent plant gerade', text='In der Werkbank zusehen', dreht=True, geh=dict(was='url', url=hin + ('#vibe=chat' if a.get('arbeitet') else '#ws=design&vibe=plan'))))
        elif a.get('fragen'):
            out.append(dict(was='werkbank', name='Eine Frage an Dich' if a['fragen'] == 1 else '%d Fragen an Dich' % a['fragen'], text='In der Werkbank beantworten', geh=dict(was='url', url=wb['url'] or hin)))
    if q.get('geraete'):          # (what is to be made of a system stands on the pages of its devices)
        return out
    for x in werkstatt_naechstes.liste(name, q['stuecke'], q['drucke']):
        x['geh'] = dict(was='job', mappe=x['mappe'], datei=x['datei']) if x['was'] == 'fraesen' else dict(was='archiv', id=x['archiv']) if x['was'] == 'drucken' else None
        out.append(x)
    return out[:3]


# ---------------------------------------------------------------- its files
ARTEN = (('modell', '3D-Modelle', {'.stl', '.step', '.stp', '.fcstd', '.scad', '.obj', '.f3d', '.blend', '.glb'}), ('druck', 'Druckdateien', {'.3mf', '.gcode'}), ('fraesen', 'Fräsprogramme', {'.nc', '.cnc', '.tap'}),
         ('bild', 'Bilder und Zeichnungen', {'.png', '.jpg', '.jpeg', '.webp', '.svg'}), ('film', 'Videos', {'.mp4', '.mov', '.webm', '.mkv', '.avi'}), ('text', 'Anleitungen', {'.md', '.pdf', '.docx'}), ('rest', 'Sonstiges', set()))
SPERRE = {'hand', 'node_modules', '__pycache__'}


def _art(n):
    e = os.path.splitext(n)[1].lower()
    return next((k for k, _, l in ARTEN if e in l), 'rest')


def _unter(wege, schon):
    """[(path below the NAS, kind, bytes, when)] of the folders below 3DPrint/, or of a loose file there"""
    l = []
    for o in wege:
        for d, ordner, dateien in os.walk(V.NAS / o) if (V.NAS / o).is_dir() else [(str((V.NAS / o).parent), [], [Path(o).name])]:
            ordner[:] = [x for x in ordner if x not in SPERRE and x[:1] not in '._']
            for n in dateien:
                w = Path(d, n).relative_to(V.NAS).as_posix()
                if n[:1] != '.' and w not in schon and len(l) < 6000:
                    try:
                        s = os.stat(os.path.join(d, n))
                        l.append((w, _art(n), s.st_size, s.st_mtime))
                    except OSError:
                        continue
    return l


def _weg(name, d):
    """a file of a project, below the NAS"""
    return d if str(name).startswith(BA.VOR) else d[1:] if d.startswith('/') else 'Projects/%s/%s' % (name, d)


def _alle_dateien(name):
    """[(path below its folder, kind, bytes, when)]. What has no folder has the files it was printed from"""
    l = []
    if str(name).startswith(BA.VOR):
        q, da = BA.finde(name), set()
        for x in q['l']:
            try:
                s = (V.NAS / x['datei']).stat() if x.get('datei') else None
            except OSError:
                s = None
            if s and x['datei'] not in da:
                da.add(x['datei'])
                l.append((x['datei'], 'druck', s.st_size, s.st_mtime))
        l += _unter(q.get('ordner') or [], da)
    else:
        o = V.NAS / 'Projects' / str(name)
        for d, ordner, dateien in os.walk(o):
            ordner[:] = [x for x in ordner if x not in SPERRE and x[:1] not in '._']
            for n in dateien:
                if n[:1] != '.' and len(l) < 6000:
                    try:
                        s = os.stat(os.path.join(d, n))
                        l.append((Path(d, n).relative_to(o).as_posix(), _art(n), s.st_size, s.st_mtime))
                    except OSError:
                        continue
        import werkstatt_heimat as H
        l += [('/' + w, a, b, t) for w, a, b, t in _unter(H.nebenan(name), set())]          # (the same thing has a folder below 3DPrint/ too: with a stroke in front, from the NAS on)
    return l


_dateien = Merker(_alle_dateien, 60)          # (at once, as they lay there a moment ago: the folders are on the NAS)


def adresse(name, d, klein=False):
    return '/werkstatt/bild?was=projektdatei&p=%s&d=%s%s' % (quote(name, safe=''), quote(d, safe=''), '&klein=1' if klein else '')


def _geh(name, d, kennt):
    """where a tap on a file leads: to where it is looked at and used. None: it is only handed out"""
    import werkstatt_archiv as A
    e, weg = d.lower(), _weg(name, d)
    o, _, n = weg.rpartition('/')
    if e.endswith('.nc') and not str(name).startswith(BA.VOR):
        return dict(was='job', mappe=kennt[o], datei=n) if kennt.get(o) and (V.NAS / 'CNC' / kennt[o] / 'makera' / n).is_file() else dict(was='programm', ordner=o, datei=n)
    if str(name).startswith(BA.VOR):
        x = next((x for x in BA.finde(name)['l'] if x.get('datei') == d), None)
        if x:
            return dict(was='archiv', id=x['id'])
    if e.endswith('.gcode.3mf') and weg in D._index()['alle']:
        return dict(was='archiv', id=A.kennung(weg))
    if e.endswith(('.stl', '.3mf')):
        return dict(was='form', d=weg)
    if e.endswith(('.md', '.txt')):
        return dict(was='text')
    return None


def dateiliste(name, art='', ordner=''):
    """what stands behind the card: one kind, or one folder; the newest first"""
    if not PJ._gibt(name):
        raise LookupError('Dieses Projekt gibt es nicht mehr.')
    l = [q for q in _dateien(name) if (not art or q[1] == art) and (not ordner or q[0].startswith(ordner.rstrip('/') + '/'))]
    kennt = beim_fraesdienst()
    return dict(titel=next((t for k, t, _ in ARTEN if k == art), '') or ordner.rsplit('/', 1)[-1], gesamt=len(l),
                l=[dict(name=d.rsplit('/', 1)[-1], ordner=d.rpartition('/')[0], art=k, mb=round(b / 1e6, 1), t=round(t), url=adresse(name, d), geh=_geh(name, d, kennt)) for d, k, b, t in sorted(l, key=lambda q: -q[3])[:400]])


def datei(name, d):
    """-> (type, bytes) of one of them, and of nothing else"""
    if not PJ._gibt(name) or not any(q[0] == d for q in _dateien(name)):
        raise LookupError('Diese Datei gibt es nicht mehr.')
    f = V.NAS / _weg(name, d)
    if f.stat().st_size > 400e6:
        raise ValueError('Diese Datei ist zu groß fürs Handy.')
    return {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.svg': 'image/svg+xml', '.pdf': 'application/pdf'}.get(f.suffix.lower(), 'application/octet-stream'), f.read_bytes()


# ---------------------------------------------------------------- what is planned at the workbench and lies nowhere else yet
_wb = {}


def _geplant(q, wb):
    """the milled parts of a design made here that no order at the mill stands for yet, with how far their plan is or why there is none -> (rows, does its photo come)"""
    p = wb['pid']
    if not p or q['geraete'] or not wb['url'].startswith('/p/'):
        return [], False
    if time.time() - (_wb.get(p) or (0,))[0] > 8:
        import werkstatt_selbst
        import werkstatt_wege
        try:
            with P.database() as db:
                _wb[p] = (time.time(), werkstatt_wege.stand(db, p), werkstatt_selbst.bildkommt(db, p))
        except (OSError, ValueError, KeyError, LookupError, TypeError, RuntimeError) as e:
            print('projekt werkbank %s: %s: %s' % (p, type(e).__name__, str(e)[:160]), flush=True)
            _wb[p] = (time.time(), {}, False)
    _, s, foto = _wb[p]
    wort = dict(offen='Noch kein Fräsplan', rechnet='Fräsplan wird gerechnet', geplant='Fräsplan angesehen', bereit='Fräsplan fertig und geprüft')
    out = []
    for g in s.get('teile') or []:
        st = g.get('stand') or {}
        if g['weg'] not in ('fraesen', 'laser') or g.get('fertig') or g.get('mit') or st.get('stufe') not in wort:          # (with: burnt into another part, in that one's order)
            continue
        nein, m = st.get('nein') or '', (g.get('cam') or {}).get('minuten')
        jobs = '%d Jobs' % st['jobs'] if st.get('jobs') else ''
        out.append(dict(id='w|%s|%s' % (p, g['key']), maschine='fraese', name=('%d× ' % len(g['ids']) if len(g['ids']) > 1 else '') + g['name'], z='schlecht' if nein else 'laeuft' if st['stufe'] == 'rechnet' else 'offen', text=nein or ('Wird gleich gerechnet' if st['stufe'] == 'offen' and g.get('selbst') else wort[st['stufe']]),
                        mehr=_worte(jobs, '%d h %02d min' % divmod(m, 60) if m and m >= 60 else '%d min' % m if m else '', str(g.get('material') or '')[:60]), schau=None, bild='', modell=g['name'], geh=dict(was='url', url='/p/%s/#vibe=fertigen' % quote(p))))
    return out, foto


def _skizziert(p):
    import werkstatt_skizze
    return bool(werkstatt_skizze.stand(p))


# ---------------------------------------------------------------- the page
def _gibt_es(q, p):
    """a plate that was sliced here for parts that exist already is nothing that is still to be done"""
    schon = werkstatt_gemacht.je_teil(p) if p else {}
    for f in q['drucke'] if schon else []:
        if f['z'] == 'offen':
            try:
                l = json.loads((V.NAS / (f['d'] + '.json')).read_text(encoding='utf-8')).get('components') or []
            except (OSError, ValueError, AttributeError):
                continue
            if l and all(k in schon for k in l):
                f.update(z='alt', text='Gibt es schon')


INNEN = ('Metadata/plate_1.png', 'Metadata/thumbnail.png', 'Auxiliaries/.thumbnails/thumbnail_middle.png')          # (Bambu Studio; PrusaSlicer and others; MakerWorld)


def _innen(f):
    import zipfile
    try:
        with zipfile.ZipFile(f) as z:
            da = {i.filename: i.file_size for i in z.infolist()}
            n = next((n for n in INNEN if 100 < da.get(n, 0) < 8 << 20), None)
            return z.read(n) if n else None
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError):
        return None


def vorschau(name, d):
    """the picture that lies in a print file itself"""
    if not str(d).lower().endswith('.3mf') or not PJ._gibt(name) or d not in {x[0] for x in _dateien(name)}:
        raise LookupError('Dieses Bild gibt es nicht.')
    b = _innen(V.NAS / _weg(name, d))
    if not b:
        raise LookupError('Dieses Bild gibt es nicht.')
    return 'image/png', b


def _ersatzbild(name, alle):
    """nothing of it was ever printed or drawn here: a picture that lies in its folder, else the one a print file brings along"""
    l = [adresse(name, d) for d, art, b, _ in alle if art == 'bild' and not d.lower().endswith('.svg') and b > 8000][:9]
    if l:
        return l
    k = tuple((x[0], x[3]) for x in alle if str(x[0]).lower().endswith('.3mf'))[:4]
    if _innen_merk.get(name, (None,))[0] != k:
        _innen_merk[name] = (k, next((adresse(name, d) + '&bild=1' for d, _ in k if _innen(V.NAS / _weg(name, d))), ''))
    return [_innen_merk[name][1]] if _innen_merk[name][1] else []


_innen_merk = {}


def blatt(name):
    q, wb = roh(name), werkbank(name)
    _gibt_es(q, wb['pid'])
    geplant, foto = _geplant(q, wb)
    teile = sorted([_gefraest(s) for s in q['stuecke']] + [_gedruckt(f) for f in q['drucke']] + programme(name) + geplant, key=lambda t: FOLGE.index(t['z']))
    zaehlt = [t for t in teile if t['z'] not in ('datei', 'alt')]
    nx = naechstes(name, q, wb)
    if not nx and q['aufnahmen'] and zaehlt and all(t['z'] == 'fertig' for t in zaehlt) and not any(f['ganz'] for f in q['filme']):
        nx = [dict(was='video', name='Alles fertig', text='Aus einer Aufnahme' if q['aufnahmen'] == 1 else 'Aus %d Aufnahmen' % q['aufnahmen'], knopf='Video machen', geh=None)]
    fremd = [f for f in q['drucke'] if f.get('fremd')]
    alle = _dateien(name)
    import werkstatt_ganzbild
    foto = foto or werkstatt_ganzbild.kommt(name)
    if not q['bilder']:
        q = dict(q, bilder=_ersatzbild(name, alle))
    form = any(f.get('archiv') and f.get('form', True) for f in q['drucke']) or any((s.get('schau') or {}).get('datei') and s['schau'].get('mappe') not in ('druck', 'bestand') for s in q['stuecke'])
    out = dict(name=name, titel=q['titel'], herkunft=q['herkunft'], bilder=q['bilder'], foto='kommt' if foto and not q['bilder'] else '', skizze=wb['pid'] if wb['pid'] and not q['bilder'] and not q['form'] and _skizziert(wb['pid']) else '', form=q['form'], formstand=q.get('formstand') or 0, naechstes=nx, werkbank=dict(url=wb['url'], bauen=form and not wb['url'] and not q['geraete']), teile=teile, fertig=sum(t['z'] == 'fertig' for t in zaehlt), gesamt=len(zaehlt),
               modellteile=q['modellteile'], druck=[{k: f.get(k) for k in ('archiv', 'name', 'fil', 'min', 'g', 'x2d', 'anders')} for f in fremd] if len(fremd) <= ZUSAMMEN else [], modelle=q['modelle'], nimmt=q['nimmt'], gerechnet=q['gerechnet'], filme=q['filme'], aufnahmen=q['aufnahmen'],
               dateien=dict(gesamt=len(alle), arten=[dict(art=k, titel=t, zahl=n) for k, t, _ in ARTEN for n in [sum(x[1] == k for x in alle)] if n]), geraete=q['geraete'], system=q['system'], archiviert=q['archiviert'], liest=q['liest'])
    return {k: out[k] for k in FELDER}


# ---------------------------------------------------------------- one order for all its prints
def drucken(name, was, d):
    import werkstatt_archiv as A
    import werkstatt_umfaerben as U
    l, fehler = [f for f in roh(name)['drucke'] if f.get('fremd')], []
    for f in l:
        try:
            if was == 'filament':
                x = A.finde(f['archiv'])
                for q, da in zip(x['d'].get('fil') or [], BA.blatt_fil(x)):
                    if d.get('damals') in (None, '', da):          # (one of its filaments, wherever it is used)
                        U.setze(x['id'], q['n'], str(d.get('spule') or ''))
            elif was == 'slicen':
                e = A.druck(f['archiv'])
                if not e['x2d'] and e['kann'] and not (e.get('anders') or {}).get('z') == 'laeuft':
                    U.fuer_x2d(f['archiv'])
            elif was == 'laden':
                A.tat('laden', dict(id=f['archiv']))
            else:
                raise ValueError('Das gibt es hier nicht.')
        except (ValueError, LookupError, RuntimeError) as e:
            fehler.append((f['name'] + ': ' if len(l) > 1 else '') + str(e))
    if fehler and len(fehler) == len(l):
        raise ValueError(fehler[0])
    return dict(projekt=blatt(name), fehler_teil=fehler[:3])

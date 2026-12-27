"""vibeFab: a project that was made elsewhere becomes one of vibeFab's own, without its agent. Its original model (werkstatt_ganzbild.modell: Projects/<project>/modell/modell.json or its FreeCAD file) is read, every
body becomes a part of the model with its place, its material and its colour, and what it was drawn with is laid beside it for whoever builds on. Nothing is thought up and nothing costs anything.

  uebernehmen(name)      -> the project's id. Once per project; is the model on the server newer than what was taken over, and nobody has built on since, a new version follows it
  zu(pid) / pid(name)    the folder that such a project came from / the project a folder has become
  waechter()             one at a time, the ones the user is looking at first

In the list such a project stays what it was: a tap opens the whole project (werkstatt_projekte.blatt), and "Weiterbauen" there leads to its parts."""
import json
import mimetypes
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import cad_history as cad
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_ganzbild as G
import werkstatt_vibemill as V

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'uebernommen.json'
HIER, WER = Path(__file__).resolve().parent, 'Übernahme'
DREIECKE, TEILE = 120_000, 80          # (of one part; of parts: what has more is put together by what it is made of)
QUELLEN = ('.py', '.md', '.scad', '.step', '.stp', '.fcstd', '.json')
STOFF = [(r'messing|brass', 'Messing'), (r'(?:^|[^a-z])alu', 'Aluminium'), (r'eiche', 'Eiche'), (r'massaranduba', 'Massaranduba'), (r'sperrholz', 'Sperrholz'), (r'holz|wood', 'Holz'), (r'schraube|mutter|stahl|scheibe|stift|achse|welle', 'Stahl'),
         (r'petg', 'PETG'), (r'(?:^|[^a-z])asa(?:[^a-z]|$)', 'ASA'), (r'(?:^|[^a-z])pla(?:[^a-z]|$)', 'PLA'), (r'tpu', 'TPU'), (r'harz|epox', 'Harz')]
_lock, _nein = threading.Lock(), {}


def _da():
    try:
        return json.loads(DATEI.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def zu(pid):
    return (_da().get(str(pid)) or {}).get('ordner') or ''


def pid(name):
    return next((p for p, e in _da().items() if e['ordner'] == name), '')


MODELLE = DATEI.parent / 'werkbankmodell'


def eigen(name):
    """the id of a project that was designed here from the start, '' for every other"""
    import werkstatt_dateien as D
    p = (D._projekte().get(name) or {}).get('pid') or ''
    return '' if p in _da() else p


def werkbankmodell(name):
    """The model of a project as it currently stands on the workbench: a modell.json with its forms beside it. For an imported project it is None as long as nobody has built on it; a project designed here always has one. From then on it is the project, used for its photo, the shape under the user's finger, and its pictures and films. A project designed here has no folder on the server to look into."""
    p, e = next(((p, e) for p, e in _da().items() if e['ordner'] == name), ('', {}))
    if not p:
        p = eigen(name)
        f = MODELLE / p / 'modell.json' if p else None
        return f if f and f.is_file() else None
    if not (e.get('werkbank') or {}).get('rev') or e['werkbank']['rev'] == e.get('rev'):
        return None
    f = MODELLE / p / 'modell.json'
    return f if f.is_file() else None


_gesehen = {}          # {project: its version when it was looked at last}


def _nachziehen():
    """what was built on the workbench goes into that model, as soon as the agent is through with it"""
    da = _da()
    with P.database() as db:
        head = dict(db.execute('SELECT r.project, max(r.id) FROM cad_revision r JOIN project p ON p.id=r.project GROUP BY r.project').fetchall())
        alle = {p for p, in db.execute('SELECT id FROM project')}
        denkt = {p for p, in db.execute("SELECT DISTINCT project FROM project_message WHERE state IN ('queued','pending')")}
    for p, r in head.items():
        if _gesehen.get(p) == r:
            continue
        e = da.get(p) or dict(werkbank=dict(rev=_geschrieben(p)))
        if r == e.get('rev') or r == (e.get('werkbank') or {}).get('rev'):
            continue
        if p in denkt and (p in da or G.deck(p)[1]):          # (the user waits for a first look at a new design: it grows on its page while the agent builds)
            continue
        _gesehen[p] = r          # (one try per version)
        try:
            werkbank_schreiben(p)
        except ValueError:          # (nothing in it that has a shape)
            continue
    for o in MODELLE.iterdir() if MODELLE.is_dir() else ():
        if o.name not in alle:          # (the project is gone)
            shutil.rmtree(o, ignore_errors=True)


def _geschrieben(p):
    try:
        return json.loads((MODELLE / p / 'modell.json').read_text(encoding='utf-8')).get('werkbank')
    except (OSError, ValueError):
        return None


def werkbank_schreiben(p):
    import werkstatt_render as R
    o = MODELLE / p
    neu = o / 'neu'
    shutil.rmtree(neu, ignore_errors=True)
    neu.mkdir(parents=True)
    try:
        with P.database() as db:
            r, doc = cad.rev(db, p)
            R.package(db, p, neu)
            name = zu(p) or V.project_name(db, p)
        teile = []
        for key, t in doc['parts'].items():
            f = neu / (re.sub(r'[^A-Za-z0-9_-]+', '_', key)[:40] + '.stl')
            if f.is_file():
                m, n = t.get('manufacturing') or {}, '%d_%s' % (r, f.name)
                os.replace(f, o / n)
                teile.append({k: v for k, v in dict(datei=n, name=t.get('name') or key, stoff=m.get('material'), farbe=m.get('color') if re.fullmatch(r'#[0-9a-fA-F]{6}', str(m.get('color') or '')) else '').items() if v})
        (neu / 'modell.json').write_text(json.dumps(dict(name=name, werkbank=r, teile=teile), ensure_ascii=False), encoding='utf-8')
        os.replace(neu / 'modell.json', o / 'modell.json')
        if zu(p):
            _merke(p, werkbank=dict(rev=r))
        for f in o.glob('*.stl'):          # (the version before stays a moment: somebody may be reading it)
            if not f.name.startswith('%d_' % r) and time.time() - f.stat().st_mtime > 900:
                f.unlink(missing_ok=True)
    finally:
        shutil.rmtree(neu, ignore_errors=True)
    print('werkbankmodell: %s, Fassung %d, %d Teile' % (name, r, len(teile)), flush=True)
    G._gefragt.add(name)
    G.neu.set()
    return o / 'modell.json'


def ruht(p, rev):
    """it is finished: as long as nobody has built on, the app neither slices nor plans anything for it by itself (two dozen projects that lie on the shelf already would keep the computers busy for nothing). A tap wakes it"""
    e = _da().get(str(p)) or {}
    return bool(e) and e.get('rev') == rev and not e.get('los')


def wecken(p):
    if _da().get(str(p)):
        _merke(str(p), los=True)


def _stand(f):
    """which state of the model: when it was written, and how it was read"""
    return '%d-%s-%s' % (G.zeit(f), G.LESART, f.name)


def _merke(p, **k):
    with _lock:
        d = _da()
        d[p] = dict(d.get(p) or {}, **k)
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        t = DATEI.with_suffix('.tmp')
        t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(t, DATEI)


def lesen(f):
    """the model -> [{name, stoff, farbe, v, f, volume}] as cad_history keeps a part's shape"""
    work = ABLAGE.arbeit('uebernehmen')
    try:
        G.formen(f, work, original=True)
        teile = json.loads((work / 'teile.json').read_text(encoding='utf-8'))
        roh = {}
        if f.name == 'modell.json':
            roh = {n: t for n, t in enumerate(json.loads(f.read_text(encoding='utf-8'))['teile'])}
        for n, t in enumerate(teile):          # (what it is made of only where the model or its name says so: a brown body need not be wood)
            t['stoff'] = str((roh.get(n) or {}).get('stoff') or '') or next((w for m, w in STOFF if re.search(m, t['name'], re.I)), '') or next((w for m, w in STOFF if w not in ('Holz', 'Stahl') and re.search(m, t.get('ordner') or '', re.I)), '')          # (a folder "Rohre, Wellen, Glas" says nothing about each of them)
        (work / 'auftrag.json').write_text(json.dumps(dict(teile=teile, dreiecke=DREIECKE, hoechstens=TEILE)), encoding='utf-8')
        r = subprocess.run([cad.cad_python(), '-B', str(HIER / 'werkstatt_mcp_cad.py'), 'modell', str(work), str(work / 'auftrag.json')], capture_output=True, text=True, timeout=900, stdin=subprocess.DEVNULL)
        if r.returncode:
            raise RuntimeError(((r.stderr or '').strip().splitlines() or ['?'])[-1][:300])
        for z in (r.stderr or '').splitlines():          # (what is left out is said)
            if z.startswith('WEG '):
                print('uebernehmen %s: ohne %s' % (f.name, z[4:200]), flush=True)
        return json.loads(r.stdout)['teile']
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _quellen(name, f):
    """what it was drawn with: the model itself, then what lies in its folder cad (and beside the model), small things only"""
    o, l = V.NAS / 'Projects' / name, []
    for q in [f, *sorted(f.parent.glob('*')), *sorted((o / 'cad').rglob('*'))]:
        try:
            if q.is_file() and q.suffix.lower() in QUELLEN and q not in l and 0 < q.stat().st_size < 6e6 and not any(t.startswith(('.', '_')) for t in q.relative_to(o).parts):
                l.append(q)
        except (OSError, ValueError):
            continue
    return l[:14]


_nimmt = {}          # {folder: the version that is being taken over right now}


def nimm(name, datei):
    """The user has chosen another version of the model: it becomes the newest version of the project, the previous one stays in its history; then its photo is made."""
    import werkstatt_projekte as PJ
    if not PJ._gibt(name) or str(name).startswith('druck:'):
        raise LookupError('Dieses Projekt gibt es nicht mehr.')
    if name in _nimmt:
        raise ValueError('Eine Fassung wird gerade geholt.')
    f = G.waehle(name, datei)
    _nimmt[name] = datei

    def los():
        try:
            uebernehmen(name, f, gewaehlt=True)
            _nimmt.pop(name, None)
            G._merk[name] = G.zeit(f)
            G.machen(name, f)
        except Exception as e:
            G._merk.pop(name, None)
            print('uebernehmen %s: %s: %s' % (name, type(e).__name__, str(e)[:300]), flush=True)
        finally:
            _nimmt.pop(name, None)
    threading.Thread(target=los, name='fassung-nehmen', daemon=True).start()


BEILAGEN = (*QUELLEN, '.svg', '.dxf', '.stl', '.nc')


def anlegen(name):
    """a workbench for a project nothing of which has a shape yet: its files lie there for whoever builds on -> the project's id"""
    import werkstatt_projekt as PT
    import werkstatt_projekte as PJ
    p = pid(name)
    if p:
        return p
    druck = str(name).startswith('druck:')
    titel = PT.roh(name)['titel']
    with P.database() as db:
        p = P.create(db, titel[:100])
        P.entry(db, p, P.uid(), 'note', '%s gab es schon, bevor hier jemand daran gebaut hat. Ein Modell davon gibt es noch nicht. Seine Dateien liegen bei diesem Projekt%s.' % (titel, '' if druck else ' und in Projects/' + name))
        l = [] if druck else sorted((q for q in PT._dateien(name) if q[0].lower().endswith(BEILAGEN) and 0 < q[2] < 6e6), key=lambda q: (q[0].count('/'), -q[3]))[:14]
        for d, _, b, _ in l:
            eid, q = P.uid(), V.NAS / 'Projects' / name / d
            (P.ROOT / 'media').mkdir(parents=True, exist_ok=True)
            shutil.copyfile(q, P.ROOT / 'media' / eid)
            P.entry(db, p, eid, 'file', q.name, mimetypes.guess_type(q.name)[0] or 'application/octet-stream', b)
        db.commit()
    if not druck:
        with ABLAGE._namen_aendern() as d:
            d['projekte'][p] = name
    _merke(p, ordner=name, zeit=0, rev=0, leer=True)
    import werkstatt_dateien
    werkstatt_dateien._merk.pop('projekte', None)
    print('werkbank angelegt: %s (%s), %d Dateien' % (name, p, len(l)), flush=True)
    return p


def uebernehmen(name, f=None, gewaehlt=False):
    f = f or G.modell(name, werkbank=False)
    if not f:
        raise LookupError('Von diesem Projekt gibt es kein Modell.')
    import werkstatt_projekte as PJ
    zeit, p = _stand(f), pid(name)
    alt = _da().get(p) or {}
    if p and alt.get('zeit') == zeit:
        return p
    netze = lesen(f)
    if not netze:
        raise RuntimeError('Darin ist kein Körper.')
    druck, gebaut = str(name).startswith('druck:'), V.NAS not in f.parents          # (printed out of Bambu Studio: no folder of its own; put together out of what was made: werkstatt_zusammenbau)
    weg = 'seinen Druckdateien' if druck else 'seinen gefertigten Teilen' if gebaut else f.relative_to(V.NAS).as_posix()
    if druck:
        import werkstatt_bambu
        titel = werkstatt_bambu.titel(werkstatt_bambu.finde(name))
    else:
        titel = PJ._titel(name)
    with P.database() as db:
        neu = not p
        if neu:
            p = P.create(db, titel[:100])
            db.commit()
    if neu:          # (its folder is the one that has been there all along)
        if not druck:
            with ABLAGE._namen_aendern() as d:
                d['projekte'][p] = name
        _merke(p, ordner=name, zeit=0, rev=0)
        import werkstatt_dateien
        werkstatt_dateien._merk.pop('projekte', None)
    with P.database() as db:
        if neu:
            P.entry(db, p, P.uid(), 'note', '%s ist außerhalb von vibeFab entstanden und wurde mit seinem Modell übernommen (aus %s). Die Teile sind feste Formen ohne Regler. Womit sie gezeichnet wurden, liegt bei den Dateien dieses Projekts; soll sich an einem Teil '
                    'etwas ändern, bau es daraus nach. Druckdateien, Fräsaufträge und Filme liegen %s.' % (titel, weg, 'im Druckarchiv unter %s' % titel if druck else 'in Projects/' + name) + (' Wie die Teile zusammengehören, ist noch nicht gesagt: Sie liegen nebeneinander.' if gebaut else ''))
            for q in [] if gebaut else _quellen(name, f):
                eid = P.uid()
                (P.ROOT / 'media').mkdir(parents=True, exist_ok=True)
                shutil.copyfile(q, P.ROOT / 'media' / eid)
                P.entry(db, p, eid, 'file', q.name, mimetypes.guess_type(q.name)[0] or 'application/octet-stream', q.stat().st_size)
            db.commit()
        db.execute('BEGIN IMMEDIATE')
        head, doc = cad.rev(db, p)
        if head and head != alt.get('rev') and not gewaehlt:          # (the user or the agent has built on it: what they made stays)
            db.rollback()
            _merke(p, zeit=zeit)
            return p
        parts, assets, vorher = {}, {}, (doc or {}).get('parts') or {}
        for n, t in enumerate(netze):
            key = 'teil-%d' % (n + 1)
            m = {k: v for k, v in dict(material=t['stoff'][:200], color=t.get('farbe') or '', provenance=['Übernommen aus %s, %s' % (weg, time.strftime('%d.%m.%Y'))]).items() if v}
            cad.validate_manufacturing(m)
            parts[key] = dict(id=key, name=t['name'], policy='source model', features=[], tip=0, frame=cad.IDENTITY, mates=(vorher.get(key) or {}).get('mates') or [], moves=[], role='made', manufacturing=m)
            assets[key] = dict(v=t['v'], f=t['f'], volume=t['volume'])
        gleich = lambda p: [p.get('name'), {k: v for k, v in (p.get('manufacturing') or {}).items() if k != 'provenance'}, p.get('mesh')]
        if vorher and [gleich(p) for p in vorher.values()] == [gleich(dict(p, mesh=cad.store_asset(db, dict(assets[k])))) for k, p in parts.items()]:          # (read anew, and nothing is different: no version for that)
            db.rollback()
            _merke(p, zeit=zeit)
            return p
        doc = dict(doc or {}, parts=parts, working=True)
        r = cad.append(db, p, head, doc, WER, 'Modell übernommen' if not head else 'Neuer Stand vom Server', set(parts) | set(vorher), assets)
        cad.publish_change(db, p, r)
    _merke(p, zeit=zeit, rev=r, modell=weg)
    P.W.add_event(WER, 'start', 'CAD', 'Projekt übernommen: ' + titel, project=p)
    print('uebernommen: %s (%s), %d Teile' % (name, p, len(netze)), flush=True)
    return p


def zusammen(eigen, aussen):
    """the list of all projects: one card for each. A taken over one is its folder; as long as Blender has made no photo of it, it wears the picture of its model"""
    import werkstatt_projekte as PJ
    da, je, out = _da(), {r['id']: r for r in aussen}, []
    for r in eigen:
        o = je.get(PJ.VOR + (da.get(r['id']) or {}).get('ordner', '')) if r['id'] in da else None
        if not o:
            out.append(r)
        else:          # (what is going on in it is shown on its card: while the agent was building on a project, its card could still show an old time stamp)
            o.update(denkt=bool(r.get('denkt')), arbeitet=bool(r.get('arbeitet')), fragen=r.get('fragen') or 0, zuletzt=max(o.get('zuletzt') or 0, r.get('zuletzt') or 0))
            if not o.get('foto'):
                o['modelPreview'] = r.get('modelPreview')
                o['foto'] = r.get('foto') or ''
    return out + aussen


def teile(name):
    """[{name, material}] of the parts it was taken over with, for its page"""
    import werkstatt_dateien as D
    p = pid(name) or (D._projekte().get(name) or {}).get('pid')
    if not p:
        return []
    with P.database() as db:
        doc = cad.rev(db, p)[1] or {}
    import werkstatt_einlage
    l = {}
    for t in (doc.get('parts') or {}).values():
        eins = werkstatt_einlage.sammelname(t, t.get('name') or '')
        k = (eins or t.get('name') or '', (t.get('manufacturing') or {}).get('material') or '')
        l[k] = 1 if eins else l.get(k, 0) + 1
    return [dict(name=n, material=m, zahl=z) for (n, m), z in l.items()]


def offen():
    """[(folder, model)]: what has a model of its own, is none of vibeFab's projects yet, or has a newer model than the one taken over"""
    import werkstatt_dateien as D
    import werkstatt_projektfilm as PF
    import werkstatt_projekte as PJ
    da = _da()
    schon, eigen, out = {e['ordner']: e for e in da.values()}, {PF._gleich(n) for n, x in D._projekte().items() if x['pid'] not in da}, []
    for o in PJ.ordner():
        if PF._gleich(o) in eigen:
            continue
        try:
            f = G.modell(o, werkbank=False)
            z = f and _stand(f)
        except OSError:
            continue
        if f and (schon.get(o) or {}).get('zeit') != z and _nein.get(o) != z:
            out.append((o, f))
    return sorted(out, key=lambda x: (x[0] not in G._gefragt, -x[1].stat().st_mtime))


def waechter():
    def runde():
        time.sleep(60)
        while True:
            try:
                l = offen()
                for name, f in l[:1]:
                    _nein[name] = _stand(f)          # (one try per model)
                    uebernehmen(name, f)
            except Exception as e:
                l = [0]
                print('uebernehmen: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
            time.sleep(6 if l else 300)
    def werkbank():
        while True:
            time.sleep(4)
            try:
                _nachziehen()
            except Exception as e:
                print('werkbankmodell: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
    threading.Thread(target=runde, name='uebernehmen', daemon=True).start()
    threading.Thread(target=werkbank, name='werkbankmodell', daemon=True).start()

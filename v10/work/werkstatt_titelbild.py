"""vibeFab: a picture for the title of a project's film, made from the user's words, for example to say that a figure must be rendered on its base. Whatever has a shape in this project can be in it: the finished piece of every order of the mill, the prints, the model of the whole. It is made quickly, with a progress bar.

  bestellen(name, worte, foto, dazu)   begins at once, one at a time per project; the words after the first go on from the picture chosen now. foto: a photo of the user's (its number in werkstatt_bestand) the thing is put into;
                             dazu: beside the pictures chosen already, not instead of them
  stand(name)                None or dict(z: laeuft | fertig | fehler, prozent, text, worte)
  alle(name)                 {address: path} of what was made, the newest first (werkstatt_projektfilm.titelbilder)
  datei(name, k)             the picture

Shapes out of the small files made for the finger (werkstatt_drei.py) -> their separate bodies and a sheet with all of them drawn (titel_form.py) -> Claude puts them together in words of numbers -> one is let down onto the other until
they touch -> Blender, first of all others -> Claude looks at it once; what is wrong is put right in a second picture. The user sees the first one meanwhile."""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_drei as DREI
import werkstatt_ki as KI

HIER = Path(__file__).resolve().parent
_lock, _lauf = threading.RLock(), {}          # {project: dict(marke, z, schritt, seit, worte, fehler)}
_t, _z = dict(type='string'), dict(type='number')
_vek = lambda n: dict(type='array', items=_z, minItems=n, maxItems=n)
SCHEMA = dict(type='object', additionalProperties=False, required=['geht', 'warum', 'teile', 'seite', 'hoehe', 'nah', 'boden', 'licht'], properties=dict(
    geht=dict(type='boolean'), warum=_t, seite=_z, hoehe=_z, nah=_z, boden=dict(type='string', enum=['hell', 'holz', 'dunkel']), licht=dict(type='string', enum=['weich', 'warm', 'dramatisch']),
    teile=dict(type='array', maxItems=40, items=dict(type='object', additionalProperties=False, required=['form', 'drehen', 'auf', 'versatz', 'hoehe', 'massstab', 'stoff', 'farbe'], properties=dict(
        form=_t, drehen=_vek(3), auf=dict(type='integer'), versatz=_vek(2), hoehe=_z, massstab=_z, stoff=dict(type='string', enum=['alu', 'messing', 'holz', 'kunststoff']), farbe=_t)))))
SYSTEM = '''Du stellst aus den fertigen Teilen eines Werkprojekts ein Titelbild zusammen, so wie @NAME@ es sagt. Du siehst Tafeln: jedes Stück von schräg und von oben, darüber seine Kennung und seine Maße in mm.
Es sind die fertigen Teile, schon ohne Brett und Block, aus denen sie kamen.
- teile: nur, was aufs Bild soll. form ist die Kennung. Jedes Stück wird um seine Mitte gelegt und nach drehen (Grad um x, dann y, dann z) auf den Boden gestellt.
- auf: Nummer (ab 0) des früheren Teils, auf dem es steht, sonst -1. Es wird von selbst heruntergelassen, bis es aufliegt, auch in eine Mulde. versatz: mm in x und y, von der Mitte des Teils darunter aus, bei auf -1 vom Bildmittelpunkt.
  Liegt die Mulde nicht in der Mitte, stell es mit versatz dorthin. Achte darauf, dass Länge zu Länge passt (drehen um z).
  auf -2: das Stück bleibt genau da, wo es im Modell ist. Stücke mit "aus dem Modell" gehören schon richtig zueinander: Nimm dafür alle, die zusammen das Fertige ergeben, mit auf -2 (drehen, versatz und hoehe 0, massstab 1),
  und weiche davon nur ab, wenn er etwas anders haben will.
- hoehe: nur für etwas, das schweben soll, sonst 0. massstab: 1, außer er will es anders.
- stoff und farbe (#rrggbb): wie in Wirklichkeit, oder wie er es sagt. Lackiertes und Gedrucktes ist kunststoff.
- seite: von wo die Kamera schaut, Grad gegen den Uhrzeigersinn von vorn (-y) aus: 0 von vorn, 90 von rechts (+x), -30 von vorn links. hoehe der Kamera: Grad über dem Boden, 15 bis 30 wirkt groß, 60 zeigt eine Platte. nah: 1, größer rückt heran.
- geht: false nur, wenn es das, was er will, hier wirklich nicht gibt; warum sagt ihm dann in einem kurzen Satz mit Du, was fehlt.
Zeig das Schöne: ein Gesicht nach vorn, die gravierte Seite zur Kamera.'''
# ---- the original model: it is always whole. What the user says changes how it is looked at, never what belongs to it
M_SCHEMA = dict(type='object', additionalProperties=False, required=['geht', 'warum', 'bilder', 'boden', 'licht', 'maserung', 'ohne', 'anders'], properties=dict(
    geht=dict(type='boolean'), warum=_t, boden=dict(type='string', enum=['hell', 'holz', 'dunkel']), licht=dict(type='string', enum=['weich', 'warm', 'dramatisch']), maserung=dict(type='string', enum=['normal', 'ruhig', 'keine', 'stark']),
    ohne=dict(type='array', maxItems=60, items=dict(type='integer')),
    bilder=dict(type='array', minItems=1, maxItems=5, items=dict(type='object', additionalProperties=False, required=['seite', 'hoehe', 'nah', 'isometrisch', 'zerlegt', 'unterseite'], properties=dict(
        seite=_z, hoehe=_z, nah=_z, isometrisch=dict(type='boolean'), zerlegt=dict(type='boolean'), unterseite=dict(type='boolean')))),
    anders=dict(type='array', maxItems=20, items=dict(type='object', additionalProperties=False, required=['teile', 'stoff', 'farbe'], properties=dict(
        teile=dict(type='array', maxItems=80, items=dict(type='integer')), stoff=dict(type='string', enum=['alu', 'messing', 'holz', 'kunststoff']), farbe=_t)))))
M_SYSTEM = '''Du machst Titelbilder von einem fertigen Werkstück, so wie @NAME@ es sagt. Das Modell ist vollständig: alle Teile der Liste stehen von selbst im Bild, jedes an seinem Platz und in seinem Stoff,
auch Gedrucktes und Gravuren. Du sagst nur, wie es angesehen wird und was anders sein soll.
- bilder: die Bilder in der Reihenfolge, in der sie im Video nacheinander kommen. Eins, außer er will mehrere.
  seite: von wo die Kamera schaut, Grad gegen den Uhrzeigersinn von vorn (-y) aus: 0 von vorn, 90 von rechts (+x), 180 von hinten (+y), -90 von links. Himmelsrichtungen und Vorderseiten stehen oft in den Namen der Teile;
  ihre Lage sagt, wohin sie zeigen ("Nordwand" bei großem y: Norden ist +y, also seite 180). hoehe: Grad über dem Boden, 15 bis 30 wirkt groß. nah: 1, größer rückt heran.
  isometrisch: true, wenn er isometrisch, parallel oder "wie im CAD" sagt; dann hoehe 35 und seite 45 Grad neben der Seite, die er sehen will. zerlegt: true für Explosionsansicht, exploded view, auseinandergezogen.
  unterseite: true, wenn er es von unten sehen will (Unterseite, Boden, was darunter steckt oder eingraviert ist). Das Ganze liegt dann auf der Kante, die Unterseite schaut genau zur Kamera. seite sagt, welche Seite dabei nach oben
  zeigt (sie ist im Bild oben), wähl sie so, dass die lange Seite quer liegt und Schrift aufrecht steht; hoehe 5 bis 15, nah 1. Nie mit einer hoehe unter 0.
- maserung: wie stark man die Holzmaserung sieht. ruhig, wenn er es monotoner, schlichter oder "nicht so gemasert" will; keine nur, wenn er gar keine will. Holz bleibt dabei Holz.
- anders: nur, was er anders haben will, mit den Nummern der Teile. farbe als #rrggbb. Sonst leer. Nie den Stoff ändern, um eine Maserung loszuwerden.
- ohne: Nummern von Teilen, die er nicht sehen will. Sonst leer.
- boden, licht: hell und weich, außer er sagt etwas dazu.
- geht: false nur, wenn das, was er will, mit diesem Modell wirklich nicht zu zeigen ist. warum sagt ihm dann in einem kurzen Satz mit Du, was fehlt; sonst leer.'''
BLICK = '''Du prüfst ein Titelbild gegen @NAMES@ Worte. gut: true, wenn es zeigt, was er will, und richtig dasteht (nichts schwebt, liegt falsch herum, steckt ineinander oder ist abgeschnitten). Kleinigkeiten zählen nicht.
Sind es mehrere, kommen sie im Video nacheinander.
was: sonst in einem Satz, was anders werden muss, mit Richtung ("Figur um z 180 Grad drehen, er schaut nach hinten").'''
BLICK_SCHEMA = dict(type='object', additionalProperties=False, required=['gut', 'was'], properties=dict(gut=dict(type='boolean'), was=_t))
SCHRITTE = [('Sammelt die Teile', 0, 12), ('Stellt sie zusammen', 12, 20), ('Macht das Bild', 32, 40), ('Schaut noch einmal hin', 72, 8), ('Bessert nach', 80, 18)]          # (what, percent it begins at, percent it takes)
DAUER = {'Sammelt die Teile': 12, 'Stellt sie zusammen': 14, 'Macht das Bild': 45, 'Schaut noch einmal hin': 8, 'Bessert nach': 55}


def _ort(name):
    return ABLAGE.werkstatt('titelbilder') / hashlib.sha1(name.encode()).hexdigest()[:16]


def alle(name):
    from urllib.parse import quote
    return {'/werkstatt/bild?was=titelbild&p=%s&k=%s' % (quote(name, safe=''), f.stem): f for f in sorted(_ort(name).glob('*.jpg'), key=lambda f: -f.stat().st_mtime)}


def datei(name, k):
    f = _ort(name) / (str(k) + '.jpg')
    if not str(k).isalnum() or not f.is_file():
        raise LookupError('Dieses Bild gibt es nicht.')
    return 'image/jpeg', f.read_bytes()


def stand(name):
    l = _lauf.get(name)
    if not l:
        return None
    if l['z'] == 'fertig' and time.time() - l['ende'] > 20:
        return None
    out = dict(z=l['z'], worte=l['worte'], text=l.get('fehler') or l['schritt'], prozent=100)
    if l['z'] == 'laeuft':
        ab, breit = next((a, b) for w, a, b in SCHRITTE if w == l['schritt'])
        if l.get('wartet'):
            return dict(out, prozent=ab, text='Wartet auf den Rechner')
        p = (time.time() - l['seit']) / DAUER[l['schritt']]
        out['prozent'] = round(ab + breit * (p * .85 if p < 1 else .85 + .15 * (1 - 1 / p)))
    return out


def _ganz(e):
    """what the user is told, in whole sentences"""
    import werkstatt_abschluss
    return werkstatt_abschluss.knapp(e, 700)


def _schritt(l, was):
    l.update(schritt=was, seit=time.time())


def bestellen(name, worte, foto='', dazu=False):
    worte = ' '.join(str(worte or '').split())[:600]
    if foto:
        import werkstatt_bestand
        werkstatt_bestand.bild(foto)          # (is it there?)
        worte = worte or 'Stell es in dieses Foto.'
    if len(worte) < 3:
        raise ValueError('Sag, was auf dem Bild sein soll.')
    with _lock:
        if (_lauf.get(name) or {}).get('z') == 'laeuft':
            raise ValueError('Das Bild davor wird gerade noch gemacht.')
        l = _lauf[name] = dict(z='laeuft', schritt=SCHRITTE[0][0], seit=time.time(), worte=worte, foto=str(foto or ''), dazu=bool(dazu), schub='%x' % time.time_ns())
    threading.Thread(target=_mach, args=(name, worte, l), name='titelbild', daemon=True).start()


# ---------------------------------------------------------------- what there is
def _quellen(name):
    """[(name for Claude, what it is made of, the question for werkstatt_drei)]"""
    import werkstatt_projektfilm as PF
    out, x = [], PF._sammeln().get(name) or dict(mappen=[], drucke=[])
    import werkstatt_projekt
    try:
        b = werkstatt_projekt.roh(name)
    except (LookupError, OSError, ValueError, KeyError):
        b = dict(stuecke=[], drucke=[])
    try:
        import werkstatt_ganzbild as G
        if G.modell(name):
            return [('Modell', '', dict(ganz=[name]))]          # (the original, everything where it belongs: nothing that was on the mill is needed beside it)
    except (OSError, LookupError):
        pass
    for s in b['stuecke'][:8]:
        q = s.get('schau') or {}
        if q.get('datei'):
            out.append(('Gefräst: %s' % s['teil'], s.get('material') or '', dict(mappe=[q['mappe']], datei=[q['datei']])))
    for d in b['drucke'][:8]:
        q = d.get('schau') or {}
        if q.get('datei'):
            out.append(('Gedruckt: %s' % d['name'], d.get('stoff') or 'Kunststoff', dict(mappe=['druck'], datei=[q['datei']])))
    return out


def _formen(name, work):
    """the shapes as files: what is not there yet is worked out now, all at once -> liste.json"""
    offen, liste = [(chr(65 + i), *q) for i, q in enumerate(_quellen(name)[:14])], []
    ende = time.time() + 900          # (a piece with many jobs takes some minutes the first time, after that its shape is kept)
    while offen and time.time() < ende:
        bleibt = []
        for i, wie, stoff, q in offen:
            s = DREI.stand(q)
            if s['z'] == 'da':
                liste.append(dict(id=i, name=wie, stoff=stoff, modell='ganz' in q, datei=str(DREI.DATEN / s['k'])))
            elif s['z'] == 'rechnet':
                bleibt.append((i, wie, stoff, q))
        offen = bleibt
        if offen:
            time.sleep(1)
    if not liste:
        raise LookupError('Zu diesem Projekt gibt es keine Formen.')
    (work / 'liste.json').write_text(json.dumps(sorted(liste, key=lambda x: x['id']), ensure_ascii=False), encoding='utf-8')


def _werk(was, work):
    r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-B', str(HIER / 'titel_form.py'), was, str(work)], capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL, env=dict(os.environ, OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2'))
    if r.returncode:
        raise RuntimeError('titel_form %s: %s' % (was, (r.stderr or r.stdout)[-400:]))


# ---------------------------------------------------------------- put together, photographed
def _foto(name, plan, work, l):
    return _lege(name, _bild(name, plan, work), l['worte'], plan, schub=l['schub'])


def _bild(name, plan, work, kam=None, wie=None):
    """kam, wie: turned and lit as werkstatt_ansicht wants it (the user's photo)"""
    import math

    import werkstatt_ganzbild as G
    import werkstatt_render as R
    import werkstatt_schaubild as S
    (work / 'plan.json').write_text(json.dumps(plan), encoding='utf-8')
    _werk('bau', work)
    bau = json.loads((work / 'bau.json').read_text(encoding='utf-8'))
    lin = lambda h: G._linear([int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]) if len(h) == 7 and h[0] == '#' else None
    kind = dict(alu='metal', messing='brass', holz='wood', kunststoff='plastic')
    a, e = math.radians(plan['seite'] - 90), math.radians(max(3, min(88, plan['hoehe'])))
    b = work / 'bild'
    shutil.rmtree(b, ignore_errors=True)
    b.mkdir()
    for t in bau:
        shutil.copyfile(work / t['file'], b / t['file'])
    cfg = dict(parts=[dict(file=t['file'], name='Teil %d' % n, kind=kind[p['stoff']], colour=None if p['stoff'] in ('alu', 'messing') else lin(p['farbe']) or [.4, .4, .4]) for n, (t, p) in enumerate(zip(bau, plan['teile']))],
               shots=[dict(view='titel', explode=False)], views=dict(titel=[math.cos(a) * math.cos(e), math.sin(a) * math.cos(e), math.sin(e)]), background=plan['boden'], light=plan['licht'], samples=128, groesse=[1920, 1080], frei=True, nah=plan['nah'],
               threads=int(os.environ.get('VIBE_RENDER_THREADS', '12')))
    if wie is not None:
        for n, c in (wie.get('farben') or {}).items():
            if 0 <= n < len(cfg['parts']):
                cfg['parts'][n].update(kind='plastic' if cfg['parts'][n]['kind'] in ('metal', 'brass') else cfg['parts'][n]['kind'], colour=lin(c))
        cfg.update(kamera=kam, studio=wie.get('studio'), shots=[dict(view='eigen', explode=False)], views={})
    (b / 'scene.json').write_text(json.dumps(cfg), encoding='utf-8')
    (b / 'szene.py').write_text(R.SCENE, encoding='utf-8')
    S.beilegen(b)
    etikett = [x for k, v in (('projekt', name[:60]), ('titel', name.replace('_', ' ')[:70]), ('job', 'Titelbild'), ('zweck', 'render'), ('quelle', 'vibefab')) for x in ('--etikett', '%s=%s' % (k, v))]
    if not S.blender(b, 'szene.py', lambda karte: ['scene.json'], etikett, True):
        r = S._leise_hier([R.BLENDER, '-b', '--factory-startup', '-noaudio', '--python', str(b / 'szene.py'), '--', str(b / 'scene.json')], timeout=1200, cwd=b)
        if not (b / 'bilder' / 'ergebnis.json').is_file():
            raise RuntimeError('Blender: ' + ((r.stderr or '') + (r.stdout or ''))[-400:])
    return b / 'bilder' / json.loads((b / 'bilder' / 'ergebnis.json').read_text(encoding='utf-8'))['bilder'][0]


def _waehlen(name, l, *ks):
    """these are the title's pictures now, one after the other: beside those that were there, if the user wanted one more, or in the place of the one the user spoke about"""
    import werkstatt_projektfilm as PF
    da, l['ks'] = alle(name), list(ks)
    neu = [next(u for u in da if u.endswith('k=' + k)) for k in ks]
    PF._titel(name, dict(PF._titel(name), bild='', bilder=(l.get('vorne') or [])[:max(0, 6 - len(neu))] + neu + (l.get('hinten') or [])[:max(0, 6 - len(neu) - len(l.get('vorne') or []))]))


def _lege(name, png, worte, plan, **mehr):
    k, o = '%x' % time.time_ns(), _ort(name)
    o.mkdir(parents=True, exist_ok=True)
    subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', "import sys;from PIL import Image;Image.open(sys.argv[1]).convert('RGB').save(sys.argv[2],'JPEG',quality=90)", str(png), str(o / (k + '.jpg'))], check=True, timeout=120, stdin=subprocess.DEVNULL)
    (o / (k + '.json')).write_text(json.dumps(dict(worte=worte, plan=plan, **mehr), ensure_ascii=False), encoding='utf-8')
    for f in sorted(o.glob('*.jpg'), key=lambda f: -f.stat().st_mtime)[400:]:
        f.unlink()
        f.with_suffix('.json').unlink(missing_ok=True)
    return k


# ---------------------------------------------------------------- the whole model
SICHT = ('schraeg', 'vorne', 'rueck', 'seite', 'links', 'oben')
WO = dict(schraeg='schräg von vorn rechts', vorne='von vorn (-y)', hinten='von hinten links', seite='von rechts (+x)', links='von links (-x)', oben='von oben', rueck='von hinten (+y)')


def _teileliste(teile):
    import werkstatt_ganzbild as G
    wort = dict(metal='Metall', brass='Messing', wood='Holz', plastic='Kunststoff')
    out = []
    for n, t in enumerate(teile):
        b = t.get('box') or [0] * 6
        lo, hi = (b[0], b[1]) if len(b) == 2 else (b[:3], b[3:])
        out.append('%d  %s  %s mm  x %d..%d y %d..%d z %d..%d  %s%s' % (n, t['name'], ' × '.join('%.0f' % (q - p) for p, q in zip(lo, hi)), *(round(v) for p, q in zip(lo, hi) for v in (p, q)), wort[G._stoff(t)['kind']],
                                                                 ' #%02x%02x%02x' % tuple(round(255 * v) for v in t['farbe']) if t.get('farbe') else ''))
    return out


def _gekippt(seite):
    """the turn that lays a thing on its edge so that its underside looks at a camera on this side (degrees as in the plan): what was towards the camera is then on top"""
    import math
    dx, dy = math.cos(math.radians(seite - 90)), math.sin(math.radians(seite - 90))
    # (towards the camera -> up, up -> away from the camera, across stays)
    return [[dy * dy, -dx * dy, -dx], [-dx * dy, dx * dx, -dy], [dx, dy, 0.0]]


def _modellfotos(name, plan, teile, work, etikett, ort='bild'):
    """every picture of the plan out of one scene -> their files. All parts are in it, whatever the plan says: only what the user does not want to see is left out, by its number"""
    import math

    import werkstatt_ganzbild as G
    import werkstatt_render as R
    import werkstatt_schaubild as S
    ohne, neu = {n for n in plan['ohne'] if 0 <= n < len(teile)}, {}
    if len(ohne) >= len(teile):
        ohne = set()
    lin = lambda h: G._linear([int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]) if len(h) == 7 and h[0] == '#' else None
    for a in plan['anders']:
        k = dict(alu='metal', messing='brass', holz='wood', kunststoff='plastic')[a['stoff']]
        neu.update({n: dict(kind=k, colour=None if k in ('metal', 'brass') else lin(a['farbe']) or G._stoff(teile[n])['colour']) for n in a['teile'] if 0 <= n < len(teile)})
    blick = lambda b: [math.cos(math.radians(b['seite'] - 90)) * math.cos(math.radians(max(3, min(88, b['hoehe'])))), math.sin(math.radians(b['seite'] - 90)) * math.cos(math.radians(max(3, min(88, b['hoehe'])))), math.sin(math.radians(max(3, min(88, b['hoehe']))))]
    lagen = list(dict.fromkeys((q['seite'] if q.get('unterseite') else None) for q in plan['bilder']))
    if len(lagen) > 1:          # (one picture from below, one standing: two scenes, the pictures in the user's order)
        je = {}
        for s in lagen:
            je[s] = iter(_modellfotos(name, dict(plan, bilder=[q for q in plan['bilder'] if (q['seite'] if q.get('unterseite') else None) == s]), teile, work, etikett, ort='bild%d' % len(je)))
        return [next(je[q['seite'] if q.get('unterseite') else None]) for q in plan['bilder']]
    b = work / ort
    shutil.rmtree(b, ignore_errors=True)
    b.mkdir()
    da = [(n, t) for n, t in enumerate(teile) if n not in ohne]
    for _, t in da:
        shutil.copyfile(work / t['file'], b / t['file'])
    cfg = dict(parts=[dict(file=t['file'], name=t['name'], **(neu.get(n) or G._stoff(t))) for n, t in da], shots=[dict(view='b%d' % i, explode=bool(q['zerlegt']), iso=bool(q['isometrisch']), nah=min(1, q['nah'] or 1) if q.get('unterseite') else q['nah'] or 1) for i, q in enumerate(plan['bilder'])],
               views={'b%d' % i: blick(q) for i, q in enumerate(plan['bilder'])}, background=plan['boden'], light=plan['licht'], maserung=plan['maserung'], samples=128, groesse=[1920, 1080], frei=True, threads=int(os.environ.get('VIBE_RENDER_THREADS', '12')))
    if lagen[0] is not None:
        cfg['dreh'] = _gekippt(lagen[0])
    (b / 'scene.json').write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf-8')
    (b / 'szene.py').write_text(R.SCENE, encoding='utf-8')
    S.beilegen(b)
    if not S.blender(b, 'szene.py', lambda karte: ['scene.json'], etikett, True):
        r = S._leise_hier([R.BLENDER, '-b', '--factory-startup', '-noaudio', '--python', str(b / 'szene.py'), '--', str(b / 'scene.json')], timeout=1800, cwd=b)
        if not (b / 'bilder' / 'ergebnis.json').is_file():
            raise RuntimeError('Blender: ' + ((r.stderr or '') + (r.stdout or ''))[-400:])
    return [b / 'bilder' / q for q in json.loads((b / 'bilder' / 'ergebnis.json').read_text(encoding='utf-8'))['bilder']]


def _mach_modell(name, f, worte, l, work, vor):
    """the user's words on the model as a whole -> its pictures, chosen for the title"""
    import werkstatt_ganzbild as G
    import werkstatt_render as R
    G.formen(f, work)
    teile = json.loads((work / 'teile.json').read_text(encoding='utf-8'))
    s, bilder, sagt = G._stand(name), [], []
    if s.get('modell') == str(f):          # (what it looks like, from the photos there are already)
        for shot, b in zip(G.aufnahmen(teile), s.get('bilder') or []):
            if shot['view'] in SICHT and not shot['explode'] and (G._ort(name) / b).is_file():
                bilder.append(('image/jpeg', (G._ort(name) / b).read_bytes()))
                sagt.append('Bild %d: %s' % (len(bilder), WO[shot['view']]))
    _schritt(l, 'Stellt sie zusammen')
    frage = 'PROJEKT: %s\n\nDAS MODELL, %d TEILE (Nummer, Name, Maße, Lage, Stoff):\n%s\n\n%s%sER SAGT:\n%s' % (
        name.replace('_', ' '), len(teile), '\n'.join(_teileliste(teile)), ('SO SIEHT ES AUS:\n%s\n\n' % '\n'.join(sagt)) if sagt else '',
        'VORHIN (seine Worte: "%s") hast Du es so gemacht; ändere daran nur, was er jetzt sagt, wenn er davon spricht:\n%s\n\n' % (vor['worte'], json.dumps(vor['plan'], ensure_ascii=False)) if vor and 'maserung' in (vor.get('plan') or {}) else '', worte)

    def plane(frage, bilder):
        p = KI.frage(M_SYSTEM, frage, M_SCHEMA, bilder, aufwand='medium', zeit=150)
        if not p['geht'] or not p['bilder']:
            raise LookupError(p['warum'] or 'Das lässt sich mit diesem Modell nicht zeigen.')
        return p
    etikett = [x for k, v in (('projekt', name[:60]), ('titel', name.replace('_', ' ')[:70]), ('job', 'Titelbild'), ('zweck', 'render'), ('quelle', 'vibefab')) for x in ('--etikett', '%s=%s' % (k, v))]
    plan = plane(frage, bilder)
    _schritt(l, 'Macht das Bild')
    ks = [_lege(name, p, worte, plan, schub=l['schub']) for p in _modellfotos(name, plan, teile, work, etikett)]
    _waehlen(name, l, *ks)
    _schritt(l, 'Schaut noch einmal hin')
    try:
        fertig = [('image/jpeg', (_ort(name) / (k + '.jpg')).read_bytes()) for k in ks]
        a = KI.frage(BLICK, 'ER WOLLTE: %s\nDas Modell hat %d Teile, alle gehören ins Bild.' % (worte, len(teile)), BLICK_SCHEMA, fertig, aufwand='low', zeit=60)
        if not a['gut'] and a['was'].strip():
            print('titelbild %s: nachgebessert: %s' % (name, a['was'][:200]), flush=True)
            _schritt(l, 'Bessert nach')
            neu = plane(frage + '\n\nSO HAST DU ES GEMACHT (die letzten %d Bilder):\n%s\nFALSCH DARAN: %s' % (len(ks), json.dumps(plan, ensure_ascii=False), a['was']), [*bilder, *fertig])
            _waehlen(name, l, *[_lege(name, p, worte, neu, schub=l['schub']) for p in _modellfotos(name, neu, teile, work, etikett)])
            for k in ks:
                for e in ('.jpg', '.json'):
                    (_ort(name) / (k + e)).unlink(missing_ok=True)
    except LookupError as e:          # (it does not show what the user wanted, and it cannot: that is what the user hears, not "fertig". The underside of a base once looked like a figure from behind, so the user needs to be told)
        if isinstance(e, KeyError):
            raise RuntimeError(str(e)) from e
        import werkstatt_projektfilm as PF
        PF._titel(name, dict(PF._titel(name), bild='', bilder=l.get('vorher') or []))
        for k in ks:
            for q in ('.jpg', '.json'):
                (_ort(name) / (k + q)).unlink(missing_ok=True)
        raise
    except (RuntimeError, ValueError, OSError) as e:          # (the first ones stand)
        print('titelbild %s: zweiter Blick: %s: %s' % (name, type(e).__name__, str(e)[:300]), flush=True)


def _stuecke(name, worte, vor, work):
    """what there is of this project, without a model of the whole -> (the question, the sheets with every piece drawn, plan(question, pictures))"""
    _formen(name, work)
    _werk('zeig', work)
    st = json.loads((work / 'stuecke.json').read_text(encoding='utf-8'))
    tafeln = [('image/jpeg', q.read_bytes()) for q in sorted(work.glob('tafel_*.jpg'))[:6]]
    formen = {q['form'] for q in st}
    frage = 'PROJEKT: %s\n\nDIE STÜCKE:\n%s\n\n%sER SAGT:\n%s' % (name.replace('_', ' '), '\n'.join('%s: %s%s, %s × %s × %s mm%s' % (q['form'], q['von'], ' (%s)' % q['teil'] if q['teil'] else '', *q['masse'], (', ' + q['stoff'] if q['stoff'] else '') + (', Farbe ' + q['farbe'] if q['farbe'] else '') + (', aus dem Modell' if q.get('modell') else '')) for q in st),
                                                                 'DAS BILD VON VORHIN (seine Worte dazu: "%s"); ändere daran nur, was er jetzt sagt, wenn er davon spricht:\n%s\n\n' % (vor['worte'], json.dumps(vor['plan'], ensure_ascii=False)) if vor and vor.get('plan') else '', worte)

    def plane(frage, bilder):
        p = KI.frage(SYSTEM, frage, SCHEMA, bilder, aufwand='medium', zeit=150)
        if not p['geht'] or not p['teile']:
            raise LookupError(p['warum'] or 'Das gibt es in diesem Projekt nicht.')
        p['teile'] = [t for t in p['teile'] if t['form'] in formen]
        if not p['teile']:
            raise ValueError('Das ließ sich nicht zusammenstellen. Sag es noch einmal anders.')
        return p
    return frage, tafeln, plane


def _ins_foto(name, worte, l, work, vor, nr):
    """the thing put into a photo of the user's, as on the sheet for handing on (werkstatt_ansicht.gestalte); raises OhneFoto when the user wants it out of there again"""
    import math

    import werkstatt_ansicht as AN
    import werkstatt_bestand
    import werkstatt_blatt
    import werkstatt_ganzbild as G
    import werkstatt_projektfilm as PF
    foto, ins, plan0 = werkstatt_bestand.bild(nr)[1], work / 'ins', {}
    ins.mkdir()
    weiter = dict(plan=vor['lage'], worte=vor['worte']) if vor and vor.get('lage') and vor.get('foto') == nr else {}
    if G.modell(name):
        teile, masse = AN._teile(dict(ganz=name), work)
        kam, bild = (vor or {}).get('kam') or dict(dreh=-.62, neig=.4, zoom=0, x=0, y=0), None
        machen = lambda q, wie: AN._foto(dict(ganz=name), q, name.replace('_', ' '), wie)
        da, ohne = PF.titelbilder(name), lambda u: u.split('&v=')[0].split('?v=')[0]
        jetzt = (PF._gewaehlt(PF._titel(name)) or [''])[0]
        f = next((f for u, f in da.items() if ohne(u) == ohne(jetzt)), None) or next(iter(da.values()), None)
        if f:
            bild = werkstatt_blatt._jpeg(f())
        _schritt(l, 'Stellt sie zusammen')
    else:
        frage, tafeln, plane = _stuecke(name, worte, vor, work)
        _schritt(l, 'Stellt sie zusammen')
        plan0 = plane(frage + '\n\nEr hat ein Foto von einem Ort dazugegeben. In das Foto setzt es gleich jemand anders; stell Du nur das Stück zusammen, das hineinsoll, ohne Tisch oder Umgebung.', tafeln)
        (work / 'plan.json').write_text(json.dumps(plan0), encoding='utf-8')
        _werk('bau', work)
        bau = json.loads((work / 'bau.json').read_text(encoding='utf-8'))
        teile, k = [(t['form'], b['masse'], t['farbe']) for t, b in zip(plan0['teile'], bau)], [b['box'] for b in bau]
        masse = [round(max(b[i + 3] for b in k) - min(b[i] for b in k), 1) for i in range(3)]
        kam, bild = dict(dreh=-math.radians(plan0['seite']), neig=math.radians(max(3, min(88, plan0['hoehe']))), zoom=0, x=0, y=0), tafeln[0][1] if tafeln else None
        machen = lambda q, wie: _jpeg_oder_png(_bild(name, plan0, work, q, wie), wie)

    def ab(j, plan):
        (ins / 'fertig.jpg').write_bytes(j)
        k = _lege(name, ins / 'fertig.jpg', worte, plan0, lage=plan, foto=nr, kam=kam, schub=l['schub'])
        _waehlen(name, l, k)
        return k

    def weg(k):
        for e in ('.jpg', '.json'):
            (_ort(name) / (k + e)).unlink(missing_ok=True)
    AN.gestalte(ins, worte, foto, bild, name.replace('_', ' '), kam, teile, masse, machen, ab, weg, lambda t: _schritt(l, 'Macht das Bild' if t == 'Macht das Foto' else t), weiter, nur_foto=bool(weiter) and not l['foto'])


def _jpeg_oder_png(png, wie):
    if (wie.get('studio') or {}).get('foto'):
        return png.read_bytes()          # (still see-through: it goes over the user's photo)
    import werkstatt_blatt
    return werkstatt_blatt._jpeg(png.read_bytes())


def _sag(name, l, gut):
    """a word to the user's phone; a tap shows the pictures, ready to be handed on"""
    from urllib.parse import quote

    import werkstatt_auftrag
    import werkstatt_meldungen as M
    werkstatt_auftrag.erledigt('titel|' + name, gut or l.get('satz', False))
    ks = l.get('ks') or []
    M.gemacht('bild', 'bild|titel|' + name, name.replace('_', ' ') + (': Titelbild ist fertig' if gut and len(ks) < 2 else ': Titelbilder sind fertig' if gut else ': Titelbild ging nicht'),
              '/werkstatt#projektvideo=%s&titel=%s' % (quote(name, safe=''), '.'.join(ks) if gut else ''), foto='/werkstatt/bild?was=titelbild&p=%s&k=%s' % (quote(name, safe=''), ks[0]) if gut and ks else '', text='Tipp zum Verschicken' if gut else '')


def _mach(name, worte, l):
    work = ABLAGE.arbeit('titelbild')
    try:
        import werkstatt_projektfilm as PF
        # what the user speaks about is the last picture made for the user among those chosen now. It, and what was made together with it, gives way to the new one; the others stay
        def wie(f):
            try:
                return json.loads(f.with_suffix('.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                return {}
        jetzt = l['vorher'] = PF._gewaehlt(PF._titel(name))
        meine = {u: wie(f) for u, f in alle(name).items() if u in jetzt}
        letzt = next(iter(meine), None)
        vor = meine.get(letzt) or None
        if l['dazu']:
            l['vorne'] = jetzt or [u for u in PF.titelbilder(name) if 'was=ganz' in u][:1]
        elif letzt:
            weg = {u for u, w in meine.items() if u == letzt or w.get('schub') and w['schub'] == (vor or {}).get('schub')}
            i = min(jetzt.index(u) for u in weg)
            l['vorne'], l['hinten'] = jetzt[:i], [u for u in jetzt[i:] if u not in weg]
        import werkstatt_ganzbild
        nr = l['foto'] or (vor or {}).get('foto') or ''
        if nr:
            from werkstatt_ansicht import OhneFoto
            try:
                _ins_foto(name, worte, l, work, vor, nr)
                _sag(name, l, True)
                l.update(z='fertig', ende=time.time())
                return
            except OhneFoto:          # (from here on as without one)
                shutil.rmtree(work, ignore_errors=True)
                work.mkdir()
        m = werkstatt_ganzbild.modell(name)
        if m:          # (all its parts, always: the user was once shown only the first sixteen of thirty-eight and could put only twelve into the picture, so a part such as a roof was missing)
            _mach_modell(name, m, worte, l, work, vor)
            _sag(name, l, True)
            l.update(z='fertig', ende=time.time())
            return
        frage, tafeln, plane = _stuecke(name, worte, vor, work)
        _schritt(l, 'Stellt sie zusammen')
        plan = plane(frage, tafeln)
        _schritt(l, 'Macht das Bild')
        k = _foto(name, plan, work, l)
        _waehlen(name, l, k)
        _schritt(l, 'Schaut noch einmal hin')
        try:
            bild = ('image/jpeg', (_ort(name) / (k + '.jpg')).read_bytes())
            a = KI.frage(BLICK, 'ER WOLLTE: %s\n%s' % (worte, 'DAVOR: ' + vor['worte'] if vor else ''), BLICK_SCHEMA, [bild], aufwand='low', zeit=60)
            if not a['gut'] and a['was'].strip():
                print('titelbild %s: nachgebessert: %s' % (name, a['was'][:200]), flush=True)
                _schritt(l, 'Bessert nach')
                k2 = _foto(name, plane(frage + '\n\nSO HAST DU ES GEMACHT (das letzte Bild):\n%s\nFALSCH DARAN: %s' % (json.dumps(plan, ensure_ascii=False), a['was']), [*tafeln, bild]), work, l)
                _waehlen(name, l, k2)
                (_ort(name) / (k + '.jpg')).unlink(missing_ok=True)
                (_ort(name) / (k + '.json')).unlink(missing_ok=True)
        except (RuntimeError, ValueError, LookupError, OSError, KeyError) as e:          # (the first one stands)
            print('titelbild %s: zweiter Blick: %s: %s' % (name, type(e).__name__, str(e)[:300]), flush=True)
        _sag(name, l, True)
        l.update(z='fertig', ende=time.time())
    except Exception as e:
        print('titelbild %s: %s: %s' % (name, type(e).__name__, str(e)[:600]), flush=True)
        l.update(z='fehler', ende=time.time(), satz=isinstance(e, (LookupError, ValueError)), fehler=_ganz(e) if isinstance(e, (LookupError, ValueError)) else 'Das Bild ging nicht. Versuch es noch einmal.')
        _sag(name, l, False)
    finally:
        shutil.rmtree(work, ignore_errors=True)

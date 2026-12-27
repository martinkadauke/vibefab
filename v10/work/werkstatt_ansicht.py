"""vibeFab: a finished thing in the orientation the user has set, to hand on. When sending a picture, the 3D object must be orientable, and the current orientation can also be queued as a top-priority Blender render, so the user can choose whether to send the Blender render or the 3D object as an image in that orientation.

  alle(k)                      the pictures made of this thing, the newest first: [file]. k: (kind, id, file) as werkstatt_blatt names it
  sammlung(k), im_projekt(n)   all made in the same project, whichever of its things was open then. They stay until the user deletes one; all rendered images are kept as a list, like the videos
  lege(k, jpeg)                what was seen on the phone, as it was
  rechne(k, frage, kam, name)  the same view as a photo out of Blender, before everything else on the computers; frage: which shape (werkstatt_drei), kam: dreh, neig, zoom, x, y (kamera.ansicht)
  wunsch(k, frage, kam, worte, foto, bild, name)   the same after the user's words: another colour, floor, light, or placed into a photo supplied by the user ("put this vase on the table")
  stand(k)                     is one being made: {z: laeuft | fehler, text, seit}, or None"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time

import werkstatt_ablage as ABLAGE
import werkstatt_auftrag
import werkstatt_ki as KI
import werkstatt_vorrang

_wessen = {}
_lauf, _lock = {}, threading.Lock()


def _ort(k):
    return ABLAGE.werkstatt('ansichten') / hashlib.sha256('|'.join(k).encode()).hexdigest()[:20]


def alle(k):
    try:
        return sorted(_ort(k).glob('*.jpg'), key=lambda f: f.name, reverse=True)
    except OSError:
        return []


def ding(k, name):
    """which thing these pictures are of, beside them: so that the project finds them, and not only the page they were made on"""
    f = _ort(k) / 'ding.json'
    try:
        if json.loads(f.read_text(encoding='utf-8')) == dict(k=list(k), name=name):
            return
    except (OSError, ValueError):
        pass
    if f.parent.is_dir():
        f.write_text(json.dumps(dict(k=list(k), name=name), ensure_ascii=False), encoding='utf-8')


def projekt(k):
    """the folder of the project a thing belongs to, or ''"""
    t, p = _wessen.get(k) or (0, '')
    if time.time() - t < 60:
        return p
    art, i, datei = k
    try:
        import werkstatt_projektfilm as PF
        if art == 'projekt':
            p = i
        elif art == 'druck':
            p = PF.projekt_von(i)
            if not p:          # (not a print yet, but the file it would be made of: opened from the project's page)
                import werkstatt_archiv
                q = str(werkstatt_archiv.finde(i).get('datei') or '').split('/')
                p = q[1] if q[0] == 'Projects' and len(q) > 2 else ''
        elif art == 'eigen':
            p = ABLAGE.projektordner(i).name
        elif art == 'stueck' and i == 'druck':
            q = datei.split('/')
            p = q[1] if q[0] == 'Projects' and len(q) > 2 else ''
        elif art == 'stueck':
            ende = i.rsplit('/', 1)[-1]
            p = next((n for n, x in PF._sammeln().items() if any(str(m['id']).rsplit('/', 1)[-1] == ende for m in x['mappen'])), '')
    except (OSError, LookupError, ValueError, TypeError) as e:
        print('ansicht projekt %s: %s: %s' % (k, type(e).__name__, str(e)[:160]), flush=True)
        p = ''
    if len(_wessen) > 400:
        _wessen.clear()
    _wessen[k] = (time.time(), p)
    return p


def _dinge():
    out = []
    for f in ABLAGE.werkstatt('ansichten').glob('*/ding.json'):
        try:
            d = json.loads(f.read_text(encoding='utf-8'))
            out.append((tuple(d['k']), d.get('name') or '', f.parent))
        except (OSError, ValueError, KeyError):
            continue
    return out


def im_projekt(name):
    """[(file, which thing, its name)] of a whole project, the newest first; also the title pictures of its film"""
    import werkstatt_titelbild
    gleich = ABLAGE._gleichnamig
    out = [(f, k, n) for k, n, o in _dinge() if projekt(k) and gleich(projekt(k)) == gleich(name) for f in o.glob('*.jpg')] if name else []
    out += [(f, ('projekt', name, ''), 'Titelbild') for f in werkstatt_titelbild.alle(name).values()] if name else []
    return sorted(out, key=lambda x: -x[0].stat().st_mtime)


def sammlung(k):
    p = projekt(k)
    l = im_projekt(p) if p else []
    da = {f for f, _, _ in l}
    return sorted(l + [(f, k, '') for f in alle(k) if f not in da], key=lambda x: -x[0].stat().st_mtime)


def ident(f):
    """a picture's number: of a view "<time>-d" or "-f", of a title picture "<time>-t" """
    return f.stem if '-' in f.stem else f.stem + '-t'


def finde(i):
    """the file of a picture, or None"""
    if not re.fullmatch(r'[0-9a-f]+-[dft]', str(i)):
        return None
    if str(i).endswith('-t'):
        return next(iter(ABLAGE.werkstatt('titelbilder').glob('*/%s.jpg' % str(i)[:-2])), None)
    return next(iter(ABLAGE.werkstatt('ansichten').glob('*/%s.jpg' % i)), None)


def weg(i):
    f = finde(i)
    if not f:
        raise LookupError('Dieses Bild gibt es nicht mehr.')
    f.unlink()
    f.with_suffix('.json').unlink(missing_ok=True)


def liste(name):
    """for the project's page, as its films are listed"""
    out = []
    for f, k, n in im_projekt(name):
        i = ident(f)
        out.append(dict(id=i, src='/werkstatt/bild?was=ansicht&k=' + i, titel=n or 'Bild', worte=str(wie_war(k, i).get('worte') or '')[:300], t=round(f.stat().st_mtime)))
    return out


def _ab(k, jpeg, art, **dazu):
    """Also stores how the view was looked at (kam) and what the user said (worte, plan, foto), so the next request can continue from it."""
    o = _ort(k)
    o.mkdir(parents=True, exist_ok=True)
    f = o / ('%x-%s.jpg' % (time.time_ns(), art))
    t = f.with_suffix('.tmp')
    t.write_bytes(jpeg)
    os.replace(t, f)
    f.with_suffix('.json').write_text(json.dumps(dazu, ensure_ascii=False), encoding='utf-8')
    return f


def wie_war(k, ident):
    """what is known of one of these pictures"""
    f = finde(ident)
    try:
        d = json.loads(f.with_suffix('.json').read_text(encoding='utf-8')) if f else {}
        return {a: b for a, b in (('plan', d.get('lage')), ('worte', d.get('worte')), ('foto', d.get('foto')), ('kam', d.get('kam'))) if b} if str(ident).endswith('-t') else d
    except (OSError, ValueError):
        return {}


def lege(k, jpeg, kam=None, frage=None):
    if not jpeg.startswith(b'\xff\xd8') or len(jpeg) > 6_000_000:
        raise ValueError('Dieses Bild ließ sich nicht lesen.')
    return _ab(k, jpeg, 'd', frage=frage or {}, **(dict(kam=kamera(kam)) if kam else {}))


# (what it is doing, percent it begins at, percent it takes, seconds it usually takes). Previously there was only a line of text.
SCHRITTE = {'Überlegt': (0, 22, 16), 'Macht das Foto': (22, 48, 45), 'Schaut noch einmal hin': (70, 8, 7), 'Bessert nach': (78, 21, 60)}


def _prozent(l, jetzt=None):
    ab, breit, dauer = SCHRITTE.get(l.get('text') or '') or (0, 99, 45)
    if l.get('nur_foto'):
        ab, breit = 0, 99
    p = ((time.time() if jetzt is None else jetzt) - l.get('seit', l['t'])) / dauer
    return round(ab + breit * (p * .85 if p < 1 else .85 + .15 * (1 - 1 / p)))          # (it slows down towards the end of a step and never stands still)


def stand(k):
    l = _lauf.get(k)
    if not l or l['z'] != 'laeuft' and time.time() - l.get('ende', 0) >= 60:
        return None
    return dict(z=l['z'], text=l.get('text') or '', seit=round(time.time() - l['t']), worte=l.get('worte') or '', prozent=_prozent(l) if l['z'] == 'laeuft' else 100)


def kamera(d):
    try:
        z = {n: float(d[n]) for n in ('dreh', 'neig', 'zoom', 'x', 'y')}
    except (KeyError, TypeError, ValueError):
        raise ValueError('Von dieser Ansicht fehlt die Richtung.') from None
    if not all(abs(v) < 1000 for v in z.values()):
        raise ValueError('Von dieser Ansicht fehlt die Richtung.')
    return dict(dreh=z['dreh'], neig=max(-1.57, min(1.57, z['neig'])), zoom=max(0, min(60, z['zoom'])), x=max(-9, min(9, z['x'])), y=max(-9, min(9, z['y'])))


def rechne(k, frage, kam, name=''):
    kam = kamera(kam)
    _los(k, lambda l: _ab(k, _foto(frage, kam, name), 'f', kam=kam, frage=frage), name, text='Macht das Foto', nur_foto=True)


def wunsch(k, frage, vor, worte, foto, bild, name=''):
    """bild: the picture the user is looking at (JPEG), so that words like "that one" and "so" have a meaning. foto: (its number, the user's photo as JPEG) or None. vor: what is known of that picture (wie_war)"""
    worte = ' '.join(str(worte or '').split())[:800]
    if len(worte) < 3 and not foto:
        raise ValueError('Sag, wie es aussehen soll.')
    kam = kamera(vor.get('kam') or dict(dreh=-.62, neig=.4, zoom=0, x=0, y=0))
    _los(k, lambda l: _wunsch(k, frage, kam, worte or 'Stell es in dieses Foto.', foto, bild, name, l, vor), name, text='Überlegt', worte=worte or 'Stell es in dieses Foto.')


def _sag(k, name, gut):
    """a message to the user's phone: a tap leads to the sheet it continues from"""
    from urllib.parse import urlencode, quote
    import werkstatt_meldungen as M
    neu = (alle(k) or [None])[0]
    M.gemacht('bild', 'bild|' + '|'.join(k), (name or 'Dein Bild') + (': Bild ist fertig' if gut else ': Bild ging nicht'), '/werkstatt#verschick=%s&%s' % (quote(k[1], safe=''), urlencode(dict(art=k[0], datei=k[2], name=name[:60]), quote_via=quote)),
              foto='/werkstatt/blatt?' + urlencode(dict(was='bild', art=k[0], id=k[1], datei=k[2], form='jpg', foto=neu.stem, v=neu.stem)) if gut and neu else '', text='Tipp zum Verschicken' if gut else '')


def _los(k, mache, name='', **dazu):
    with _lock:
        if (_lauf.get(k) or {}).get('z') == 'laeuft':
            raise ValueError('Das Foto davor wird noch gemacht.')
        l = _lauf[k] = dict(dazu, z='laeuft', t=time.time(), seit=time.time())

    def los():
        try:
            with werkstatt_vorrang.mit(wer):
                mache(l)
            _sag(k, name, True)
            werkstatt_auftrag.erledigt('blatt|' + '|'.join(k))
            l.update(z='fertig', ende=time.time())
        except Exception as e:
            print('ansicht: %s: %s' % (type(e).__name__, str(e)[:400]), flush=True)
            l.update(z='fehler', ende=time.time(), text=str(e)[:700] if isinstance(e, (ValueError, LookupError)) else 'Das Foto ging nicht.')
            werkstatt_auftrag.erledigt('blatt|' + '|'.join(k), isinstance(e, (ValueError, LookupError)))
            _sag(k, name, False)
    wer = werkstatt_vorrang.wer()
    threading.Thread(target=los, name='ansicht', daemon=True).start()


# ---------------------------------------------------------------- the photo
def _foto(frage, kam, name, wie=None):
    """wie: what is to be different from the plain photo (_wunsch): dict(studio, farben: {number of the part: '#rrggbb'}, material: words)"""
    wie = wie or {}
    import werkstatt_drei as DREI
    import werkstatt_schaubild as S
    work = ABLAGE.arbeit('ansicht')
    try:
        etikett = [x for q, v in (('projekt', name[:60] or 'Ansicht'), ('titel', name[:70]), ('job', 'Eigene Ansicht'), ('zweck', 'render'), ('quelle', 'vibefab')) for x in ('--etikett', '%s=%s' % (q, v or '-'))]
        if frage.get('ganz'):
            return _ganz(frage['ganz'], kam, work, etikett, wie)
        (work / 'quelle').mkdir()
        netz, szene = DREI._quelle({a: [b] for a, b in frage.items()})[1](work / 'quelle'), work / 'szene'
        shutil.copytree(netz, szene, ignore=shutil.ignore_patterns('bilder', 'vm', '*.py'))
        cfg = json.loads((szene / 'netze.json').read_text(encoding='utf-8'))
        for n, c in (wie.get('farben') or {}).items():
            if 0 <= n < len(cfg['teile']):
                cfg['teile'][n]['farbe'] = c
        if wie.get('material') and not cfg.get('druck'):
            cfg['material'] = wie['material']
        (szene / 'netze.json').write_text(json.dumps(dict(cfg, kamera=kam, **(dict(studio=wie['studio']) if wie.get('studio') else {})), ensure_ascii=False), encoding='utf-8')
        aus = S.foto(szene, etikett, True)
        return (aus / json.loads((aus / 'fertig.json').read_text(encoding='utf-8'))['bilder'][0]).read_bytes()
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _ganz(name, kam, work, etikett, wie):
    import werkstatt_ganzbild as G
    import werkstatt_render as R
    import werkstatt_schaubild as S
    f = G.modell(name)
    if not f:
        raise LookupError('Von diesem Projekt gibt es kein Modell.')
    G.formen(f, work)
    teile, style = json.loads((work / 'teile.json').read_text(encoding='utf-8')), R.style_of('schräg')
    lin, farben = lambda h: G._linear([int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]), wie.get('farben') or {}
    aussehen = lambda n, t: dict(kind='plastic' if G._stoff(t)['kind'] in ('metal', 'brass') else G._stoff(t)['kind'], colour=lin(farben[n])) if n in farben else G._stoff(t)
    cfg = dict(parts=[dict(file=t['file'], name=t['name'], **aussehen(n, t)) for n, t in enumerate(teile)], studio=wie.get('studio'), shots=[dict(view='eigen', explode=False)], views={}, kamera=kam, background=style['background'], light=style['light'], samples=style['samples'],
               threads=int(os.environ.get('VIBE_RENDER_THREADS', '12')))
    (work / 'scene.json').write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf-8')
    (work / 'szene.py').write_text(R.SCENE, encoding='utf-8')
    S.beilegen(work)
    if not S.blender(work, 'szene.py', lambda karte: ['scene.json'], etikett, True):
        S._leise_hier([R.BLENDER, '-b', '--factory-startup', '-noaudio', '--python', str(work / 'szene.py'), '--', str(work / 'scene.json')], timeout=1800, cwd=work)
    png = work / 'bilder' / json.loads((work / 'bilder' / 'ergebnis.json').read_text(encoding='utf-8'))['bilder'][0]
    if (wie.get('studio') or {}).get('foto'):
        return png.read_bytes()          # (still see-through: it goes over the user's photo)
    r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', "import sys\nfrom PIL import Image\nImage.open(sys.argv[1]).convert('RGB').save(sys.stdout.buffer,'JPEG',quality=92)", str(png)], capture_output=True, timeout=120)
    if r.returncode:
        raise RuntimeError(r.stderr.decode('utf-8', 'replace')[-300:])
    return r.stdout


# ---------------------------------------------------------------- after the user's words
_t, _z = dict(type='string'), dict(type='number')
W_SCHEMA = dict(type='object', additionalProperties=False, required=['geht', 'warum', 'ansicht_bleibt', 'seite', 'hoehe', 'nah', 'boden', 'bodenfarbe', 'licht', 'farben', 'material', 'im_foto', 'x', 'y', 'gross', 'kippen', 'licht_von', 'licht_hoehe', 'hart', 'warm', 'hell'], properties=dict(
    geht=dict(type='boolean'), warum=_t, ansicht_bleibt=dict(type='boolean'), seite=_z, hoehe=_z, nah=_z, boden=dict(type='string', enum=['hell', 'dunkel', 'holz', 'farbe']), bodenfarbe=_t, licht=dict(type='string', enum=['weich', 'warm', 'dramatisch']),
    farben=dict(type='array', maxItems=60, items=dict(type='object', additionalProperties=False, required=['teile', 'farbe'], properties=dict(teile=dict(type='array', items=dict(type='integer'), maxItems=80), farbe=_t))), material=_t,
    im_foto=dict(type='boolean'), x=_z, y=_z, gross=_z, kippen=_z, licht_von=_z, licht_hoehe=_z, hart=_z, warm=_z, hell=_z))
W_SYSTEM = '''Du setzt ein fertiges Werkstück so ins Bild, wie @NAME@ es sagt; er verschickt es dann. Bild 1 ist das Werkstück, wie er es gerade sieht. Ist ein zweites Bild dabei, ist es sein eigenes Foto.
- ansicht_bleibt: true, außer er will es von woanders sehen. Dann seite (Grad gegen den Uhrzeigersinn von vorn (-y) aus: 90 von rechts, 180 von hinten), hoehe (Grad über dem Boden) und nah (1; größer rückt heran).
- farben: nur, was eine andere Farbe haben soll: Nummern der Teile und #rrggbb. Meint er das ganze Stück, nimm alle Teile. Sonst leer. material: nur, wenn er ein anderes Holz oder Metall nennt ("Nussbaum", "Messing"), sonst leer.
- ohne Foto: boden hell, dunkel, holz (ein Tisch) oder farbe mit bodenfarbe #rrggbb, und licht. im_foto false.
- mit Foto: im_foto true (false nur, wenn er sagt, dass es nicht mehr ins Foto soll). Das Werkstück wird mit derselben Kamera und demselben Licht hineingerendert und wirft Schatten. Schätze dafür genau:
  x, y: wo die Mitte seines Fußes auf der Fläche steht, als Anteil von links und von oben (0..1). Nimm eine freie Stelle der Fläche, die er nennt; nichts darf davor stehen, nichts durchdringen.
  gross: wie breit es dort im Foto wäre, als Anteil der Fotobreite. Vergleiche mit Dingen, deren Größe Du kennst (Tasse 8 cm, Teller 26 cm, Tischplatte 75 cm tief, Stuhl 45 cm breit), in derselben Entfernung. Seine echten Maße stehen dabei.
  kippen: um wie viel Grad die Kamera nach unten schaut, von der Waagrechten bis zur Bildmitte (Tisch im Sitzen etwa 20 bis 35, im Stehen 35 bis 55, direkt von oben 85). An Ellipsen von Tassen und Tellern sieht man es gut: Höhe durch Breite ist der Sinus.
  licht_von: woher das Hauptlicht kommt, Grad: 0 aus der Kamera, 90 von rechts, 180 von hinten, -90 von links. Es ist gegenüber den Schatten im Foto. licht_hoehe: Grad über der Fläche. hart: 0 weiche Schatten, 1 scharfe.
  warm: Farbtemperatur in Kelvin (Glühlampe 2700, Tageslicht 5500, Schatten 7000). hell: 0 normal, -1.5 dunkles Foto, 1 sehr helles.
- geht: false nur, wenn es wirklich nicht geht (zum Beispiel ist auf dem Foto keine Fläche). warum sagt ihm dann in einem kurzen Satz mit Du, was fehlt; sonst leer.
Sonst: Zahlen, die nicht gebraucht werden, 0.'''
W_BLICK = '''Du prüfst ein Bild gegen @NAMES@ Worte. Das Werkstück ist gerendert. gut: true, wenn es zeigt, was er will, und echt wirkt: richtige Größe neben den anderen Dingen, steht auf der Fläche statt zu schweben, Blickwinkel und Licht
passen zum Foto. Kleinigkeiten zählen nicht. was: sonst in einem Satz, was anders werden muss, mit Richtung und Maß ("ein Drittel kleiner, etwas weiter nach hinten").'''
W_BLICK_SCHEMA = dict(type='object', additionalProperties=False, required=['gut', 'was'], properties=dict(gut=dict(type='boolean'), was=_t))
FARBE = re.compile(r'#[0-9a-fA-F]{6}')


def _teile(frage, work):
    """[(name, measures in mm, colour)] of what is in the picture"""
    import werkstatt_drei as DREI
    if frage.get('ganz'):
        import werkstatt_ganzbild as G
        G.formen(G.modell(frage['ganz']), work)
        l = json.loads((work / 'teile.json').read_text(encoding='utf-8'))
        out = []
        for t in l:
            b = t.get('box') or [0] * 6
            out.append((t['name'], [round(b[i + 3] - b[i], 1) for i in range(3)], '#%02x%02x%02x' % tuple(round(255 * v) for v in t['farbe']) if t.get('farbe') else ''))
        b = [t['box'] for t in l if t.get('box')]
        return out, [round(max(q[i + 3] for q in b) - min(q[i] for q in b), 1) for i in range(3)] if b else []
    (work / 'quelle').mkdir()
    cfg = json.loads((DREI._quelle({a: [b] for a, b in frage.items()})[1](work / 'quelle') / 'netze.json').read_text(encoding='utf-8'))
    m = [round(b - a, 1) for a, b in zip(cfg['lo'], cfg['hi'])] if cfg.get('lo') and cfg.get('hi') else max((t.get('masse') or [0, 0, 0] for t in cfg['teile']), key=sum)
    return [(str(t.get('name') or ''), t.get('masse') or [], t.get('farbe') or '') for t in cfg['teile']], m


def _bildwerk(was, *dateien):
    r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-B', str(ABLAGE.Path(__file__).with_name('ansicht_bild.py')), was, *map(str, dateien)], capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    if r.returncode:
        raise RuntimeError('ansicht_bild: ' + (r.stderr or r.stdout)[-300:])
    return json.loads(r.stdout or '{}')


def _wunsch(k, frage, kam, worte, foto, bild, name, l, vor):
    work = ABLAGE.arbeit('wunsch')
    nr, foto = foto or ('', None)

    def weg(f):
        f.unlink(missing_ok=True)
        f.with_suffix('.json').unlink(missing_ok=True)
    try:
        teile, masse = _teile(frage, work)
        gestalte(work, worte, foto, bild, name, kam, teile, masse, lambda q, wie: _foto(frage, q, name, wie), lambda j, plan: _ab(k, j, 'f', kam=kam, worte=worte, plan=plan, foto=nr, frage=frage), weg, lambda t: l.update(text=t, seit=time.time()), vor)
    finally:
        shutil.rmtree(work, ignore_errors=True)


class OhneFoto(Exception):
    """the user no longer wants it in the photo"""


def gestalte(work, worte, foto, bild, name, kam, teile, masse, machen, ab, weg, sag, vor, nur_foto=False):
    """the user's words, the photo (JPEG or None) and the object -> a picture, checked once and corrected if needed. machen(kam, how it is to look) -> the picture out of Blender; ab(jpeg, plan) keeps it -> something weg() takes back;
    teile: [(name, mm, colour)]; masse: of the whole; nur_foto: raises OhneFoto when the words lead away from the photo"""
    import math
    info = {}
    if foto:
        (work / 'foto.jpg').write_bytes(foto)
        info = _bildwerk('sieh', work / 'foto.jpg')          # (its sides, its colour as a whole, the lens if the file still says so)
    grad = lambda r: round(math.degrees(r))
    text = 'DAS WERKSTÜCK: %s, %s mm\n%s\nSO STEHT ES JETZT: seite %d, hoehe %d%s\n\nER SAGT:\n%s' % (name, ' × '.join('%g' % v for v in masse), '\n'.join('%d  %s  %s mm  %s' % (n, a, ' × '.join('%g' % v for v in m), f) for n, (a, m, f) in enumerate(teile[:80])),
                                                                                         (-grad(kam['dreh']) + 180) % 360 - 180, grad(kam['neig']), '\nSEIN FOTO ist %d × %d Pixel.' % (info['b'], info['h']) if foto else '', worte)
    if vor.get('plan'):
        text = text.replace('\nER SAGT:', '\nBild 1 hast Du vorhin so gemacht (seine Worte: "%s"); ändere daran nur, was er jetzt sagt:\n%s\n\nER SAGT:' % (vor.get('worte'), json.dumps(vor['plan'], ensure_ascii=False)))
    bilder = [('image/jpeg', b) for b in (bild, foto) if b]

    def plane(text, bilder):
        p = KI.frage(W_SYSTEM, text, W_SCHEMA, bilder, aufwand='medium', zeit=150)
        if not p['geht']:
            raise LookupError(p['warum'] or 'So lässt es sich nicht zeigen.')
        if nur_foto and not p['im_foto']:
            raise OhneFoto()
        return p

    def mache(p):
        q = dict(kam)
        if not p['ansicht_bleibt']:
            q.update(dreh=-math.radians(p['seite']), neig=math.radians(max(3, min(88, p['hoehe']))), zoom=0, x=0, y=0, nah=max(.6, min(2.2, p['nah'] or 1)))
        wie = dict(farben={n: f['farbe'].lower() for f in p['farben'] if FARBE.fullmatch(f['farbe']) for n in f['teile']}, material=p['material'][:60])
        if foto and p['im_foto']:
            lim = lambda n, a, b: max(a, min(b, float(p[n])))
            wie['studio'] = dict(foto=dict(x=lim('x', .02, .98), y=lim('y', .05, .98), gross=lim('gross', .02, 1.1), kippen=lim('kippen', 3, 88), tx=info['tx'], seiten=info['h'] / info['b'], licht_von=lim('licht_von', -360, 360), licht_hoehe=lim('licht_hoehe', 8, 85),
                                           hart=lim('hart', 0, 1), warm=lim('warm', 2200, 9000) if p['warm'] else 5500, hell=lim('hell', -2.5, 1.5), umgebung=info['farbe']))
            (work / 'lage.png').write_bytes(machen(q, wie))
            _bildwerk('lege', work / 'foto.jpg', work / 'lage.png', work / 'fertig.jpg')
            return (work / 'fertig.jpg').read_bytes()
        wie['studio'] = dict(boden=p['bodenfarbe'].lower() if p['boden'] == 'farbe' and FARBE.fullmatch(p['bodenfarbe']) else 'hell' if p['boden'] == 'farbe' else p['boden'], licht=p['licht'])
        return machen(q, wie)
    plan = plane(text, bilder)
    sag('Macht das Foto')
    j = mache(plan)
    f = ab(j, plan)
    sag('Schaut noch einmal hin')
    try:
        a = KI.frage(W_BLICK, 'ER WOLLTE: %s\nDas Werkstück ist in Wirklichkeit %s mm groß.' % (worte, ' × '.join('%g' % v for v in masse)), W_BLICK_SCHEMA, [('image/jpeg', j)], aufwand='low', zeit=60)
        if not a['gut'] and a['was'].strip():
            print('ansicht: nachgebessert: %s' % a['was'][:200], flush=True)
            sag('Bessert nach')
            plan2 = plane(text + '\n\nSO HAST DU ES GEMACHT (letztes Bild):\n%s\nFALSCH DARAN: %s' % (json.dumps(plan, ensure_ascii=False), a['was']), [*bilder, ('image/jpeg', j)])
            ab(mache(plan2), plan2)
            weg(f)
    except (RuntimeError, ValueError, LookupError, OSError, KeyError, OhneFoto) as e:          # (the first one stands)
        print('ansicht: zweiter Blick: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)


# ---------------------------------------------------------------- which shape a picture shows
def form(adresse):
    """(the shape's question, which of its photos) out of a picture's address, as vibe-projekt.js reads it; ({}, -1): it shows none"""
    from urllib.parse import parse_qs, urlsplit
    q = {k: v[0] for k, v in parse_qs(urlsplit(adresse).query).items()}
    n = int(q['n']) if re.fullmatch(r'\d{1,3}', q.get('n') or '0') and q.get('n') else 0
    if q.get('was') == 'ganz' and q.get('p'):
        return dict(ganz=q['p']), n
    if q.get('was') in ('schau', 'stueck') and q.get('mappe') and q.get('datei'):
        return dict(mappe=q['mappe'], datei=q['datei']), n if q['was'] == 'schau' else -1
    return {}, -1

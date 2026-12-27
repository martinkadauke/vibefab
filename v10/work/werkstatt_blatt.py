"""vibeFab: a sheet to hand on, as PDF or as pictures. For example a PDF to view on a phone and send on by messenger, showing all colors sorted by type with notes such as "TPU is soft", so someone can pick colors; the same works for a finished piece.
Whoever gets it knows nothing of printers or mills: no maker, no profile, no file name, only what it looks like and what it is good for.

  stand(q)          -> dict(name, seiten, v): drawn when it is not there yet (a few seconds)
  datei(q)          -> (type, bytes, name) of the PDF, or of one page as a picture (form=jpg&n=0)
  q: dict(was='filament') · dict(was='bild', art=projekt | stueck | druck | eigen, id, datei, ohne='o1,o3'): the photos of a finished thing, its name and size; ohne: pictures the user has tapped away. As pictures these are the
     photos themselves, not the page

A sheet is a page of HTML that this container's Chromium prints; its pages as pictures come out of the PDF, so both always show the same."""
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote

import werkstatt_ablage as ABLAGE
import werkstatt_ansicht as AN

SCHRIFT = Path(__file__).resolve().parents[2] / 'v7' / 'study' / 'fonts'
_lock = threading.Lock()
BREIT, HOCH = 120, 213          # (mm: a page as tall as a phone, so nobody has to zoom)

# kind, what it is called for somebody who has never printed, what it is good for
ARTEN = (
    ('PLA', 'PLA', 'Fest und leicht. Für Deko, Figuren und Halter im Haus. Nicht ins heiße Auto.'),
    ('PLA Matte', 'PLA matt', 'Wie PLA, aber ganz matt. Die feinen Druckrillen sieht man kaum.'),
    ('PLA Silk', 'PLA Seide', 'Glänzt wie Seide oder Metall. Für Deko und Geschenke.'),
    ('HOLZ', 'Holz', 'PLA mit Holzanteil. Sieht warm und matt aus wie Holz.'),
    ('PLA-CF', 'PLA mit Kohlefaser', 'Besonders steif und matt.'),
    ('PETG', 'PETG', 'Zäh und wasserfest. Für Küche, Bad und alles, was etwas aushalten muss.'),
    ('PETG Matte', 'PETG matt', 'Zäh und wasserfest wie PETG, mit matter Oberfläche.'),
    ('PETG-CF', 'PETG mit Kohlefaser', 'Zäh, sehr steif und matt. Für Teile, die etwas tragen.'),
    ('ABS', 'ABS', 'Hart und hitzefest, auch fürs Auto.'),
    ('ASA', 'ASA', 'Hält Sonne, Regen und Hitze aus. Das Richtige für draußen.'),
    ('TPU', 'TPU', 'Weich und biegsam wie Gummi.'),
)
WORTE = {'red': '#d32222', 'green': '#36a04a', 'blue': '#2a62dc', 'pink': '#e6338a', 'yellow': '#f6cd1f', 'orange': '#ee7a1c', 'purple': '#6f3fa8', 'black': '#111111', 'white': '#ffffff', 'gold': '#c9a227', 'silver': '#c0c4c8', 'copper': '#b5693a'}
WEG = re.compile(r'\b(?:PLA|PETG|ABS|ASA|TPU|PC|PA6?|PCTG|CF|HF|Matte?|matt|Silk|Seide|Basic|Wood|Holz|Glow|Filament|\d+A|Rolle)\b|\+', re.I)


# ---------------------------------------------------------------- the user's colors
def _art(x):
    s = str(x.get('stoff') or '')
    if re.search(r'\bwood\b|\bholz', '%s %s' % (x.get('name'), x.get('sorte')), re.I):
        return 'HOLZ'
    return s if s in {a[0] for a in ARTEN} else next((a[0] for a in ARTEN if s.upper().startswith(a[0].upper())), s or '')


def _lab(h):
    import werkstatt_archiv as A
    return A.lab(h)


def _name(x):
    """what the colour is called, in German and without what it is made of: "gold", "transparent dunkelgrün", "Kirschholz\""""
    import werkstatt_archiv as A
    import werkstatt_bestand as S
    n = ' '.join(WEG.sub(' ', str(x.get('name') or '').replace('-', ' ')).split())
    if not n or not (S.FARBE_DE.search(n) or _art(x) == 'HOLZ'):          # (an English name of its maker says less than the plain word)
        n = A.farbname(x['farbe'])
    return n[:1].upper() + n[1:]


def farben():
    """[(kind, title, sentence, [{nr, name, farbe, verlauf, klar, wenig, extra}])]: what is there, the same thing on two spools once"""
    import werkstatt_bestand as S
    import werkstatt_archiv as A
    je = {}
    for x in S.liste('filament'):
        if not S.HEX.fullmatch(str(x.get('farbe') or '')) or (x.get('rest_g') or 0) < 20 or x.get('menge') == 0:
            continue
        a, n, roh = _art(x), _name(x), ' '.join(str(x.get(k) or '') for k in ('name', 'farbname', 'sorte', 'notiz'))
        l = je.setdefault(a, [])
        da = next((q for q in l if q['name'].lower() == n.lower() and A.abstand(q['farbe'], x['farbe']) < 6), None)
        if da:
            da['g'] += x['rest_g']
            continue
        bunt = [WORTE[w] for w in re.findall(r'[a-z]+', str(x.get('farbname') or '').lower()) if w in WORTE]
        if len(bunt) > 1:          # (two colours in one thread: one name for it would be wrong)
            n = '-'.join(dict.fromkeys(A.farbname(h).capitalize() for h in bunt))
        l.append(dict(nr=x.get('nr') or '', name=n, farbe=x['farbe'], g=x['rest_g'], verlauf=bunt if len(bunt) > 1 else [], klar=bool(re.search(r'transparent|durchsichtig|\bklar\b|\bclear\b', roh, re.I)), leuchtet=bool(re.search(r'\bglow\b|leucht', roh, re.I))))

    def ordnung(q):          # (white to black, then around the colours)
        L, a, b = _lab(q['farbe'])
        c = (a * a + b * b) ** .5
        import math
        return (0, -L) if c < 9 else (1, round((math.degrees(math.atan2(b, a)) + 360) % 360 / 30), -L)
    out = [(k, t, s, sorted(je.pop(k), key=ordnung)) for k, t, s in ARTEN if k in je]
    return out + [(k, k or 'Sonstiges', '', sorted(l, key=ordnung)) for k, l in sorted(je.items())]


def nummern():
    """every spool gets a short number that stays: F7. By that somebody can say which one they want, and it is found again when the list has changed in the meantime"""
    import werkstatt_bestand as S
    with S._lock:
        d = S._lies()
        l = [x for x in d['dinge'] if x['art'] == 'filament']
        hoch = max([int(m[1]) for m in (re.fullmatch(r'F(\d+)', str(x.get('nr') or '')) for x in l + d['weg']) if m] + [d.get('filament_nr') or 0])
        neu = [x for x in l if not x.get('nr')]
        for x in sorted(neu, key=lambda x: x.get('t') or 0):
            hoch += 1
            x['nr'] = 'F%d' % hoch
        if neu:
            d['filament_nr'] = hoch
            S._schreib(d)


def _filament():
    nummern()
    l = farben()
    n = sum(len(q[3]) for q in l)
    if not n:
        raise ValueError('Noch kein Filament mit einer Farbe im Bestand.')

    def feld(q):
        if q['verlauf']:
            bg = 'linear-gradient(135deg,%s)' % ','.join(q['verlauf'])
        elif q['klar']:
            bg = 'repeating-linear-gradient(135deg,%s 0 9px,color-mix(in srgb,%s 45%%,#fff) 9px 18px)' % (q['farbe'], q['farbe'])
        else:
            bg = q['farbe']
        klein = [t for t, da in (('durchsichtig', q['klar'] and 'transparent' not in q['name'].lower()), ('leuchtet im Dunkeln', q['leuchtet']), ('schimmert in beiden Farben', bool(q['verlauf'])), ('nur noch wenig', q['g'] < 150)) if da and t.lower() not in q['name'].lower()]
        hell = _lab(q['farbe'])[0] > 60
        return '<div class="f"><i style="background:%s"><b class="%s">%s</b></i><span>%s</span>%s</div>' % (bg, 'd' if hell else 'h', html.escape(q['nr']), html.escape(q['name']), '<small>%s</small>' % html.escape(', '.join(klein)) if klein else '')
    teile = ''.join('<section><h2>%s</h2><p>%s</p><div class="g">%s</div></section>' % (html.escape(t), html.escape(s), ''.join(feld(q) for q in q4)) for _, t, s, q4 in l)
    bsp = next(q['nr'] for x in l for q in x[3])
    return 'Farbkarte', '<header><h1>Farben zum Aussuchen</h1><p>%d Farben, Stand %s. Schreib mir einfach die Nummer, zum Beispiel %s.</p></header>%s' % (n, _heute(), html.escape(bsp), teile)


def _heute():
    t = time.localtime()
    return '%d. %s %d' % (t.tm_mday, 'Januar Februar März April Mai Juni Juli August September Oktober November Dezember'.split()[t.tm_mon - 1], t.tm_year)


CSS = '''@font-face{font-family:G;font-weight:800;src:url('file://%s/Gabarito-800.ttf')}@font-face{font-family:R;font-weight:400;src:url('file://%s/Roboto-400.ttf')}@font-face{font-family:R;font-weight:600;src:url('file://%s/Roboto-500.ttf')}
@page{size:%dmm %dmm;margin:8mm 7mm 9mm}*{box-sizing:border-box;-webkit-print-color-adjust:exact;print-color-adjust:exact}html,body{margin:0;background:#fff;color:#15181b;font:400 12.5px/1.4 R,'DejaVu Sans',sans-serif}
h1{margin:0;font:800 25px/1.1 G,sans-serif}header p{margin:5px 0 0;color:#565b61}h2{margin:0;font:800 18px/1.15 G,sans-serif}section{margin-top:17px}section>p{margin:2px 0 8px;color:#565b61}h2,section>p{break-after:avoid}
.g{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:11px 9px}.f{break-inside:avoid}.f i{display:flex;align-items:flex-end;height:62px;border-radius:12px;border:1px solid #0002;font-style:normal}.f b{margin:0 0 6px 7px;padding:1px 7px;border-radius:8px;font:600 11.5px/1.5 R,sans-serif}
.f b.d{background:#fffc;color:#15181b}.f b.h{background:#0008;color:#fff}.f span{display:block;margin-top:4px;font-weight:600;line-height:1.25}.f small{display:block;color:#6a6e74;font-size:11px;line-height:1.25}
.bild{display:block;width:100%%;border-radius:12px;margin-top:12px;break-inside:avoid}.w{display:grid;grid-template-columns:auto 1fr;gap:4px 14px;margin-top:12px}.w dt{color:#565b61}.w dd{margin:0;font-weight:600}'''


# ---------------------------------------------------------------- a finished thing: a project, a piece off the mill, a print (once rendered, it can be sent as PDF or JPEG)
def _aus_adresse(u):
    from urllib.parse import parse_qs, urlsplit
    import werkstatt_page
    q = {k: v for k, v in parse_qs(urlsplit(u).query).items() if k != 'klein'}
    return werkstatt_page.datei(q['was'][0], q)[1]


def _mm(l):
    return ' × '.join(('%.1f' % v if v < 20 else '%.0f' % v).replace('.0', '').replace('.', ',') for v in l) + ' mm'


def _klartext(s):
    """a material as somebody says it who has never printed"""
    return next((t for k, t, _ in ARTEN if k == s), str(s or '').replace('Matte', 'matt'))


def _ding(q):
    """-> (name, [(what, value)], [functions that give the pictures])"""
    art, i = str(q.get('art') or ''), str(q.get('id') or '')
    if art == 'projekt':
        import werkstatt_projekt
        b = werkstatt_projekt.roh(i)
        stoffe = list(dict.fromkeys([re.split(r'[\s·(]', str(s.get('material') or '').strip())[0] for s in b['stuecke']] + [_klartext(f.get('stoff')) for f in b['drucke']]))
        return b['titel'], [('Material', ', '.join(s for s in stoffe if s)[:120])], [(lambda u=u: _aus_adresse(u), *AN.form(u)) for u in b['bilder']]
    if art == 'stueck':
        import werkstatt_schaubild as SB
        s = SB.stand(i, str(q.get('datei') or ''), machen=False) or {}
        if not s.get('bilder'):
            raise ValueError('Das Foto davon ist noch nicht fertig.')
        import werkstatt_fraese as F
        m = next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == i), {})
        return str(s.get('titel') or m.get('titel') or s.get('name') or 'Werkstück'), [('Material', str(m.get('material') or '')[:80])], [(lambda n=n: SB.bild(i, str(q.get('datei') or ''), n), dict(mappe=i, datei=str(q.get('datei') or '')), n) for n in range(int(s['bilder']))]
    if art == 'druck':
        import werkstatt_archiv as A
        x = A.finde(i)
        d, an = A.druck(i), None
        an = d.get('anders') or {}
        form = dict(archiv=i) if x.get('form') and x.get('datei') else {}
        l = ([(lambda: A.bild(i, 'n')[1], form, -1)] if an.get('z') == 'fertig' else []) + ([(lambda: A.bild(i, 'f')[1], form, 0)] if d['foto'] else []) + ([(lambda: A.bild(i)[1], form, -1)] if d['bild'] and an.get('z') != 'fertig' else [])
        stoffe = [((an.get('spulen') or {}).get(str(f['n'])) or {}).get('name') or ('%s %s' % (_klartext(f['stoff']), f['farbname'] or '')).strip() for f in d['filamente']] if an.get('z') == 'fertig' else [('%s %s' % (_klartext(f['stoff']), f['farbname'] or '')).strip() for f in d['filamente']]
        import werkstatt_bambu
        return (werkstatt_bambu.namen().get(d['name']) or {}).get('deutsch') or d['name'], [('Größe', _druckmass(x)), ('Material', ', '.join(dict.fromkeys(stoffe))[:120])], l
    if art == 'eigen':
        return _eigen(i)
    raise ValueError('Davon gibt es kein Blatt.')


def _druckmass(x):
    """how big it is, from the outlines on its plate"""
    import zipfile
    import werkstatt_archiv as A
    try:
        with zipfile.ZipFile(A.V.NAS / x['datei']) as z:
            b = json.loads(z.read('Metadata/plate_%d.json' % x['d']['platte'])).get('bbox_objects') or []
        if len(b) != 1:
            return ''
        k = b[0]['bbox']
        return _mm([k[2] - k[0], k[3] - k[1]] + ([x['d']['hoch']] if x['d'].get('hoch') else []))
    except (OSError, KeyError, ValueError, IndexError, zipfile.BadZipFile):
        return ''


def _eigen(pid):
    import cad_history as cad
    import project_rules
    import projects as P
    import zlib
    if not re.fullmatch(r'[0-9a-f]{20}', pid):
        raise LookupError('Dieses Projekt gibt es nicht.')
    o = ABLAGE.projekt(pid, 'renders', 'deckbild')
    try:
        l = [o / b for b in json.loads((o / 'stand.json').read_text(encoding='utf-8')).get('images') or []]
    except (OSError, ValueError):
        l = []
    l = [f for f in l if f.is_file()]
    if not l:
        raise ValueError('Das Foto vom Modell ist noch nicht fertig. Es entsteht von selbst.')
    with P.database() as db:
        name = (db.execute('SELECT name FROM project WHERE id=?', (pid,)).fetchone() or ['Projekt'])[0]
        doc, lo, hi, stoffe = cad.rev(db, pid)[1], [1e9] * 3, [-1e9] * 3, []
        for p in (doc.get('parts') or {}).values():
            r = db.execute('SELECT payload FROM cad_asset WHERE hash=?', (p.get('mesh') or '',)).fetchone() if project_rules.role(p) != 'reference' else None
            if not r:
                continue
            for v in json.loads(zlib.decompress(r[0])).get('v') or []:
                for a in range(3):
                    lo[a], hi[a] = min(lo[a], v[a]), max(hi[a], v[a])
            if project_rules.role(p) == 'made':
                stoffe.append(_klartext((p.get('manufacturing') or {}).get('material')))
    import werkstatt_ganzbild
    ordner = ABLAGE.projektordner(pid).name
    form = dict(ganz=ordner) if werkstatt_ganzbild.modell(ordner) else {}
    return name, [('Größe', _mm([b - a for a, b in zip(lo, hi)]) if hi[0] > lo[0] else ''), ('Material', ', '.join(dict.fromkeys(s for s in stoffe if s))[:120])], [(lambda f=f: f.read_bytes(), form, -1) for f in l]


def _jpeg(b):
    """whatever it was, as a JPEG that every phone opens"""
    r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', "import sys,io\nfrom PIL import Image\ni=Image.open(io.BytesIO(sys.stdin.buffer.read()));i=i.convert('RGBA');g=Image.new('RGBA',i.size,(245,246,247,255));g.alpha_composite(i);i=g.convert('RGB');i.thumbnail((2000,2000));i.save(sys.stdout.buffer,'JPEG',quality=90)"],
                       input=b, capture_output=True, timeout=40)
    if r.returncode or not r.stdout.startswith(b'\xff\xd8'):
        raise ValueError('Dieses Bild ließ sich nicht lesen.')
    return r.stdout


_bilder = {}


def _fotos(q):
    """(name, facts, [JPEG], [{id, frage, n, art}]) of a finished thing, kept for a few minutes: the page asks for each of its pictures. First the views the user has turned, the newest in front. frage: which shape it shows,
    n: which of that shape's photos it is (-1: none), art: d as on the phone, f a photo of such a view, o one that was there anyway"""
    k = _k(q)
    a = _bilder.get(k)
    if not a or time.time() - a[0] > 600:
        name, fakten, l = _ding(q)
        fotos, merk = [], []
        for nr, (f, frage, n) in enumerate(l[:12]):
            try:
                fotos.append(_jpeg(f()))
                merk.append(dict(id='o%d' % nr, frage=frage, n=n, art='o'))
            except (ValueError, LookupError, OSError, subprocess.TimeoutExpired) as e:
                print('blatt foto: %s: %s' % (type(e).__name__, str(e)[:120]), flush=True)
        if not fotos:
            raise ValueError('Davon gibt es noch kein Bild.')
        if len(_bilder) > 8:
            _bilder.clear()
        a = _bilder[k] = (time.time(), name, fakten, fotos, merk)
    # (everything made in this project, in one list wherever it is opened; each knows which shape it shows. Files, not yet read: there may be many)
    AN.ding(k, a[1])
    erste, eigen = next((m['frage'] for m in a[4] if m['frage']), {}), AN.sammlung(k)[:80]
    frage = lambda f, von: AN.wie_war(von, AN.ident(f)).get('frage') or (erste if von == k and f.stem[-2:] in ('-d', '-f') else {})
    return a[1], a[2], [f for f, _, _ in eigen] + a[3], [dict(id=AN.ident(f), frage=frage(f, von), n=-1, art=AN.ident(f)[-1].replace('t', 'f')) for f, von, _ in eigen] + a[4]


def _roh(b):
    return b if isinstance(b, bytes) else b.read_bytes()


def _gewaehlt(q, merk):
    """which of the pictures go along: those the user has ticked; before that, the one made today, or all there are of the thing"""
    nur = [i for i in str(q.get('nur') or '').split(',') if any(m['id'] == i for m in merk)]
    return nur or [m['id'] for m in merk if m['art'] != 'o' and time.time() - int(m['id'].split('-')[0], 16) / 1e9 < 86400][:1] or [m['id'] for m in merk if m['art'] == 'o'] or [m['id'] for m in merk][:1]


def _k(q):
    return tuple(str(q.get(n) or '') for n in ('art', 'id', 'datei'))


def dazu(q, jpeg):
    """what was seen on the phone, turned as the user wanted it, beside the photos -> the new state"""
    q = dict(q, was='bild')
    _fotos(q)          # (does this thing exist?)
    try:
        kam = json.loads(str(q.get('kam') or 'null'))
    except ValueError:
        kam = None
    from urllib.parse import parse_qs
    AN.lege(_k(q), _jpeg(jpeg), kam if isinstance(kam, dict) else None, {a: b[0] for a, b in parse_qs(str(q.get('frage') or '')).items()})
    AN.ding(_k(q), _fotos(q)[0])
    return stand(q)


def tat(was, d):
    q = {n: str(d.get(n) or '')[:400] for n in ('art', 'id', 'datei')}
    q['was'] = 'bild'
    if was == 'weg':          # (one of the user's own pictures: werkstatt_ansicht)
        AN.weg(str(d.get('bild') or ''))
        return stand(q) if q['id'] else {}
    if was not in ('rechne', 'wunsch'):
        raise ValueError('Das gibt es hier nicht.')
    name, _, fotos, merk = _fotos(q)
    frage = next((m['frage'] for m in merk if m['id'] == d.get('foto')), None) or next((m['frage'] for m in merk if m['frage']), None)
    if not frage:
        raise LookupError('Davon gibt es keine Form zum Drehen.')
    import werkstatt_auftrag
    key = 'blatt|' + '|'.join(_k(q))
    auf = dict(q, foto=d.get('foto'), kam=d.get('kam'), worte=d.get('worte'), bilder=d.get('bilder'))
    if was == 'rechne':
        AN.rechne(_k(q), frage, d.get('kam') or {}, name)
        werkstatt_auftrag.merke(key, 'blatt', was, auf)
        return stand(q)
    # (the user's words: the picture in front of them, and their own photo, new or the one it stands in already)
    import werkstatt_bestand
    nr = next((i for i, m in enumerate(merk) if m['id'] == d.get('foto')), 0)
    vor, eigen = AN.wie_war(_k(q), merk[nr]['id']), [str(b) for b in d.get('bilder') or []][:1]
    ident = eigen[0] if eigen else str(vor.get('foto') or '')
    AN.wunsch(_k(q), frage, vor, d.get('worte'), (ident, werkstatt_bestand.bild(ident)[1]) if ident else None, _roh(fotos[nr]), name)
    werkstatt_auftrag.merke(key, 'blatt', was, auf)
    return stand(q)


def _bildblatt(q):
    import base64
    name, fakten, fotos, merk = _fotos(q)
    nur = _gewaehlt(q, merk)          # (by their names: a view that is added stands in front of all)
    da = [_roh(f) for f, m in zip(fotos, merk) if m['id'] in nur]
    src = lambda b: 'data:image/jpeg;base64,' + base64.b64encode(b).decode()
    fakt = ''.join('<dt>%s</dt><dd>%s</dd>' % (html.escape(k), html.escape(v)) for k, v in fakten if v)
    return name, '<header><h1>%s</h1></header>%s%s%s' % (html.escape(name), '<img class="bild" src="%s">' % src(da[0]), '<dl class="w">%s</dl>' % fakt if fakt else '', ''.join('<img class="bild" src="%s">' % src(b) for b in da[1:]))


# ---------------------------------------------------------------- drawing
def _ordner():
    o = ABLAGE.werkstatt('blatt')
    o.mkdir(parents=True, exist_ok=True)
    return o


def _inhalt(q):
    was = str(q.get('was') or '')
    if was == 'filament':
        return _filament()
    if was == 'bild':
        return _bildblatt(q)
    raise ValueError('Davon gibt es kein Blatt.')


def _zeichne(q):
    """-> (folder with the PDF and its pages, its name). The same content is drawn once"""
    name, leib = _inhalt(q)
    s = str(SCHRIFT.resolve())
    t = '<!doctype html><html lang="de"><meta charset="utf-8"><title>%s</title><style>%s</style><body>%s</body></html>' % (html.escape(name), CSS % (s, s, s, BREIT, HOCH), leib)
    v = hashlib.sha256(t.encode()).hexdigest()[:16]
    o = _ordner() / v
    with _lock:
        if not (o / 'fertig').is_file():
            import werkstatt_rechenbuch as RB
            with RB.mit('PDF zum Verschicken', was=name):
                _drucke(t, o)
            for alt in _ordner().iterdir():          # (sheets nobody has looked at for a week)
                if alt.is_dir() and alt.name != v and time.time() - alt.stat().st_mtime > 7 * 86400:
                    shutil.rmtree(alt, ignore_errors=True)
    os.utime(o)
    return o, name, v


def _drucke(t, o):
    with tempfile.TemporaryDirectory(prefix='blatt') as tmp:
        tmp = Path(tmp)
        (tmp / 'x.html').write_text(t, encoding='utf-8')
        chrom = os.environ.get('CHROME_BIN') or os.environ.get('BOARD_CHROME') or '/usr/bin/chromium'
        r = subprocess.run([chrom, '--headless=new', '--no-sandbox', '--disable-gpu', '--allow-file-access-from-files', '--user-data-dir=%s' % (tmp / 'p'), '--no-pdf-header-footer', '--virtual-time-budget=4000', '--print-to-pdf=%s' % (tmp / 'x.pdf'), (tmp / 'x.html').as_uri()],
                           capture_output=True, text=True, timeout=90)
        if not (tmp / 'x.pdf').is_file():
            print('blatt:', (r.stderr or '')[-300:], flush=True)
            raise RuntimeError('Das PDF ließ sich nicht zeichnen. Versuch es noch einmal.')
        subprocess.run(['pdftoppm', '-jpeg', '-jpegopt', 'quality=90', '-r', '230', str(tmp / 'x.pdf'), str(tmp / 's')], capture_output=True, timeout=90)
        o.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(tmp / 'x.pdf', o / 'blatt.pdf')
        for i, f in enumerate(sorted(tmp.glob('s-*.jpg'))):
            shutil.copyfile(f, o / ('%d.jpg' % i))
        (o / 'fertig').write_text(str(len(list(tmp.glob('s-*.jpg')))), encoding='utf-8')


# ---------------------------------------------------------------- the files a printer takes
ENDUNG = ('.3mf', '.stl', '.step', '.stp')


def druckdateien(q):
    """[(number, path, does it belong to the very thing that is open)]: the thing's own file first, then all in the project's print folder, the newest in front. The print files can be sent on as well"""
    k, eigen, out = _k(q), None, {}
    try:
        if k[0] == 'druck':
            import werkstatt_archiv
            x = werkstatt_archiv.finde(k[1])
            eigen = str(x.get('datei') or '')
            pfad = next((str(r['eigen']['pfad']) for r in x.get('laeufe') or [] if (r.get('eigen') or {}).get('pfad')), '')          # (the history's copy has a number for a name; the same file in its project has the right one)
            if pfad and '..' not in pfad.split('/') and (ABLAGE.NAS / pfad).is_file() and (ABLAGE.NAS / eigen).is_file() and (ABLAGE.NAS / pfad).stat().st_size == (ABLAGE.NAS / eigen).stat().st_size:
                eigen = pfad
        elif k[0] == 'stueck' and k[1] == 'druck':
            import werkstatt_druckbild
            eigen = werkstatt_druckbild._teilen(k[2])[0]
        if eigen and '..' not in eigen.split('/') and eigen.lower().endswith(ENDUNG) and (ABLAGE.NAS / eigen).is_file():
            out[ABLAGE.NAS / eigen] = True
        p = AN.projekt(k)
        o = ABLAGE.NAS / 'Projects' / p / 'druck' if p and '/' not in p and '..' not in p else None
        if o and o.is_dir():
            namen = {f.name for f in out}
            l = [f for f in o.rglob('*') if f.suffix.lower() in ENDUNG and f.is_file() and not any(t.startswith(('.', '_', 'alt')) for t in f.relative_to(o).parts[:-1])]
            for f in sorted(l, key=lambda f: -f.stat().st_mtime)[:40]:
                if f.name not in namen:          # (the history keeps a copy under another name; what lies in the project is the same file)
                    out.setdefault(f, False)
    except (OSError, LookupError, ValueError) as e:
        print('blatt dateien: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
    return [(hashlib.sha256(str(f).encode()).hexdigest()[:12], f, an) for f, an in out.items()]


def datei_senden(h, q):
    """GET …&form=datei&d=<number>[,<number> …]: the file as it lies there, or several of them in one packet"""
    import zipfile

    import werkstatt_archiv
    wahl = str(q.get('d') or '').split(',')
    l = [f for i, f, _ in druckdateien(q) if i in wahl]
    if not l:
        return h._send(404, {'error': 'Diese Datei gibt es nicht mehr.'})
    if len(l) == 1:
        return werkstatt_archiv.senden(h, l[0], 'model/3mf' if l[0].suffix.lower() == '.3mf' else 'application/octet-stream', l[0].name)
    with tempfile.NamedTemporaryFile(suffix='.zip') as t:
        with zipfile.ZipFile(t, 'w', zipfile.ZIP_STORED) as z:
            for f in l:
                z.write(f, f.name)
        t.flush()
        return werkstatt_archiv.senden(h, t.name, 'application/zip', '%s Druckdateien.zip' % re.sub(r'[\\/:*?"<>|]+', '-', _fotos(dict(q, was='bild'))[0]))


def stand(q):
    if q.get('was') != 'bild':
        o, name, v = _zeichne(q)
        return dict(name=name, seiten=int((o / 'fertig').read_text()), v=v, bilder=0)
    name, fakten, _, merk = _fotos(q)          # (its PDF is drawn when it is asked for)
    v = hashlib.sha256(json.dumps([name, fakten, [m['id'] for m in merk], round(_bilder[_k(q)][0])]).encode()).hexdigest()[:16]
    return dict(name=name, seiten=1, v=v, vor=_gewaehlt({}, merk), dateien=[dict(id=i, name=f.name, mb=round(f.stat().st_size / 1e6, 1), an=an) for i, f, an in druckdateien(q)], bilder=len(merk), fotos=[dict(id=m['id'], art=m['art'], n=m['n'], frage=''.join('&%s=%s' % (a, quote(str(b), safe='')) for a, b in m['frage'].items())) for m in merk], ansicht=AN.stand(_k(q)))


def datei(q):
    if q.get('was') == 'bild' and q.get('form') == 'jpg' and not q.get('seite'):
        name, _, l, merk = _fotos(q)
        n = next((str(i) for i, m in enumerate(merk) if m['id'] == q.get('foto')), str(q.get('n') or '0'))
        if not n.isdigit() or int(n) >= len(l):
            raise LookupError('Dieses Bild gibt es nicht.')
        if q.get('klein'):
            import werkstatt_page
            return (*werkstatt_page._klein('blatt|%s|%s|%s' % ('|'.join(_k(q)) if merk[int(n)]['art'] == 'o' else '', merk[int(n)]['id'], q.get('v')), lambda: ('image/jpeg', _roh(l[int(n)]))), 'klein.jpg')
        return 'image/jpeg', _roh(l[int(n)]), re.sub(r'[\\/:*?"<>|]+', '-', '%s%s.jpg' % (name, '' if len(l) == 1 else ' %d' % (int(n) + 1)))
    o, name, _ = _zeichne(q)
    if q.get('form') == 'jpg':
        n = str(q.get('n') or '0')
        f = o / ('%d.jpg' % int(n)) if n.isdigit() else None
        if not f or not f.is_file():
            raise LookupError('Diese Seite gibt es nicht.')
        return 'image/jpeg', f.read_bytes(), '%s%s.jpg' % (name, '' if int((o / 'fertig').read_text()) == 1 else ' %d' % (int(n) + 1))
    return 'application/pdf', (o / 'blatt.pdf').read_bytes(), name + '.pdf'

"""The 3D editor's server side:

- topo: one component's real faces, edges and corners (werkstatt_edit_cad.py in the CAD environment), cached per revision
- op:   the few quick changes that fit what is picked (chamfer or fillet on edges; a planar face pulled out, pushed in, a hole in it,
        a shell opened there), saved as ordinary parametric features, so a 🎚 slider adjusts them afterwards (werkstatt_regler)
- frage: the owner's own words (typed or spoken) with the exact picked faces, edges and corners as the agent's next CAD turn
- diktat: speech to text on the server (whisper.cpp), for browsers without speech recognition"""
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import cad_history as cad
import projects as P
import project_rules
import werkstatt_ablage as ABLAGE

DATA = ABLAGE.zwischen('editor')          # (the faces of a part per revision: a cache)
OPS = {'fase': ('chamfer', 'size', 'Fase'), 'rundung': ('fillet', 'size', 'Rundung'), 'extrudieren': ('pad', 'height', 'Aufsatz'),
       'vertiefen': ('pocket', 'depth', 'Vertiefung'), 'bohrung': ('hole', 'diameter', 'Bohrung'), 'aushoehlen': ('shell', 'thickness', 'Schale')}


def actor():
    import local_settings
    return local_settings.owner(True) + ' · 3D'


def _safe(key):
    return re.sub(r'[^A-Za-z0-9_.-]+', '_', key)[:80]


def topo(db, pid, key, rev=None):
    rid, doc = cad.rev(db, pid, rev)
    part = (doc.get('parts') or {}).get(key)
    if not part:
        raise LookupError('Dieses Bauteil gibt es in der Version nicht.')
    if not part.get('features') or not part.get('tip'):
        raise ValueError('Dieses Teil hat keine eigene Form (Kaufteil oder Hülle). Beschreib einfach, was du willst.')
    file = DATA / pid / ('%s-%s.json' % (rid, _safe(key)))
    if file.is_file():
        data = json.loads(file.read_text(encoding='utf-8'))
    else:
        job = cad.resolve(doc['parts'], [key])[key]
        r = subprocess.run([cad.cad_python(), str(Path(__file__).with_name('werkstatt_edit_cad.py'))], input=json.dumps(dict(component=job)),
                           capture_output=True, text=True, timeout=240)
        if r.returncode:
            raise ValueError('Form nicht lesbar: ' + (r.stderr or '').strip().split('\n')[-1][:300])
        data = json.loads(r.stdout)
        file.parent.mkdir(parents=True, exist_ok=True)
        tmp = file.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, separators=(',', ':')), encoding='utf-8')
        tmp.replace(file)
    master = part.get('instanceOf') or key
    owner = doc['parts'].get(master) or part
    data.update(part=key, master=master, rev=rid, name=part.get('name') or key, role=project_rules.role(part),
                editable=project_rules.role(part) == 'made' and owner.get('policy', 'parametric') == 'parametric')
    return data


# ---------------------------------------------------------------- small vector helpers (the kernel's own conventions, feature_cad)
def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _unit(v):
    n = math.sqrt(_dot(v, v)) or 1.0
    return [x / n for x in v]


def _cross(a, b):
    return [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]]


def in_plane_axes(n):
    """feature_cad.in_plane_axes: on a component axis the other two axes in order, else X (or Y) projected"""
    for i in range(3):
        if abs(abs(n[i]) - 1) < 1e-12:
            j, k = [m for m in range(3) if m != i]
            return [float(m == j) for m in range(3)], [float(m == k) for m in range(3)]
    ref = [1.0, 0.0, 0.0] if abs(n[0]) < 1 - 1e-9 else [0.0, 1.0, 0.0]
    x = _unit([r - _dot(ref, n) * c for r, c in zip(ref, n)])
    return x, _cross(n, x)


def _local(t, w):
    """an assembly point into the component's own mm (the inverse of its frame)"""
    M = t['frame']
    d = [w[i] - M[i][3] for i in range(3)]
    return [sum(M[r][c] * d[r] for r in range(3)) for c in range(3)]


def _plane(f):
    return {'face': f.get('axis') or f['ln'], 'near': f['lp']}


def _ring(points, x, y):
    out = []
    for p in points:
        q = [round(_dot(p, x), 3), round(_dot(p, y), 3)]
        if not out or q != out[-1]:
            out.append(q)
    keep = []          # drop points on a straight line (a rectangle stays four corners)
    for i, q in enumerate(out):
        a, b = out[i - 1], out[(i + 1) % len(out)]
        if abs((q[0] - a[0]) * (b[1] - a[1]) - (q[1] - a[1]) * (b[0] - a[0])) > 1e-6:
            keep.append(q)
    return keep if len(keep) >= 3 else out


def _rings(f):
    n = _unit(f['ln'])
    x, y = in_plane_axes(n)
    o = f.get('outline') or {}
    return [_ring(o.get('outer') or [], x, y)] + [_ring(r, x, y) for r in o.get('inner') or [] if len(r) >= 3]


def _fmt(v):
    return ('%g' % v).replace('.', ',')


def op(db, pid, req):
    key, kind = str(req.get('part') or ''), str(req.get('op') or '')
    if kind not in OPS:
        raise ValueError('Unbekannter Handgriff.')
    value = req.get('value')
    if type(value) not in (int, float) or not 0 < value <= 2000:
        raise ValueError('Bitte ein Maß in mm größer als 0.')
    head = cad.rev(db, pid)[0]
    if req.get('rev') != head:
        raise P.Conflict('Es gibt eine neuere Version. Seite neu laden.')
    t = topo(db, pid, key, head)
    if not t['editable']:
        raise ValueError('Dieses Teil ist ein Kauf- oder Bezugsteil. Beschreib, was du willst; der Agent ändert dann die passenden Teile.')
    sel = [s for s in req.get('sel') or [] if isinstance(s, dict)]
    edges = [t['edges'][s['i']] for s in sel if s.get('k') == 'e' and 0 <= s.get('i', -1) < len(t['edges'])]
    faces = [(t['faces'][s['i']], s.get('at')) for s in sel if s.get('k') == 'f' and 0 <= s.get('i', -1) < len(t['faces'])]
    ftype, field, title = OPS[kind]
    if ftype in ('chamfer', 'fillet'):
        if not edges:
            raise ValueError('Für %s bitte eine oder mehrere Kanten antippen.' % title)
        feature = dict(type=ftype, edges=[{'near': e['lm']} for e in edges[:32]], args={field: value})
        where = '%d Kante%s' % (len(edges), '' if len(edges) == 1 else 'n')
    elif ftype == 'shell':
        if not faces:
            raise ValueError('Zum Aushöhlen die Fläche antippen, die offen bleiben soll.')
        feature = dict(type='shell', faces=[_plane(f) if f['kind'] == 'PLANE' and 'ln' in f else {'near': f['lp']} for f, _ in faces[:32]],
                       args={field: value})
        where = '%d offene Fläche%s' % (len(faces), '' if len(faces) == 1 else 'n')
    else:
        planar = [(f, at) for f, at in faces if f['kind'] == 'PLANE' and 'ln' in f]
        if len(planar) != 1:
            raise ValueError('Dafür genau eine ebene Fläche antippen.')
        f, at = planar[0]
        if ftype == 'hole':
            x, y = in_plane_axes(_unit(f['ln']))
            p = _local(t, at) if isinstance(at, list) and len(at) == 3 else f['lp']
            feature = dict(type='hole', plane=_plane(f), args=dict(x=round(_dot(p, x), 2), y=round(_dot(p, y), 2), diameter=value))
            depth = req.get('depth')
            if type(depth) in (int, float) and depth > 0:
                feature['args']['depth'] = depth
        else:
            rings = _rings(f)
            if sum(map(len, rings)) > 3000:
                raise ValueError('Die Fläche ist zu verwinkelt für den Handgriff. Beschreib es lieber, dann macht es der Agent.')
            feature = dict(type=ftype, plane=_plane(f), args={'rings': rings, field: value})
        where = 'Fläche'
    taken = {x['id'] for x in (cad.rev(db, pid)[1]['parts'][t['master']].get('features') or [])}
    stem, n = kind, 1
    while '%s-%d' % (stem, n) in taken:
        n += 1
    feature = dict(id='%s-%d' % (stem, n), **feature)
    unit = 'Ø %s mm' % _fmt(value) if ftype == 'hole' else ('R %s mm' if ftype == 'fillet' else '%s mm') % _fmt(value)
    message = '%s %s · %s (3D)' % (title, unit, where)
    payload = dict(base=head, message=message, component=t['master'], edit=dict(kind='append', feature=feature))
    revision = cad.commit(db, pid, payload, actor())
    cad.publish_change(db, pid, revision)
    return dict(revision=revision, feature=feature['id'], message=message)


# ---------------------------------------------------------------- the owner's words with the picked places, for the agent
def _p(v):
    return '(' + '; '.join(_fmt(round(c, 2)) for c in v) + ')'


def _describe(t, s):
    k, i = s.get('k'), s.get('i', -1)
    if k == 'e' and 0 <= i < len(t['edges']):
        e = t['edges'][i]
        kind = {'LINE': 'gerade', 'CIRCLE': 'Kreis' if e.get('closed') else 'Bogen'}.get(e['kind'], 'gebogen')
        extra = (' R %s mm' % _fmt(e['r'])) if e.get('r') else ''
        span = ' von %s bis %s' % (_p(e['la']), _p(e['lb'])) if not e.get('closed') else (' um %s' % _p(e['lcentre']) if e.get('lcentre') else '')
        return '• Kante: %s%s, %s mm%s · Selektor {"near":%s}' % (kind, extra, _fmt(round(e['len'], 1)), span, json.dumps(e['lm']))
    if k == 'f' and 0 <= i < len(t['faces']):
        f = t['faces'][i]
        if f['kind'] == 'PLANE' and 'ln' in f:
            size = (', %s × %s mm' % (_fmt(f['size'][0]), _fmt(f['size'][1]))) if f.get('size') else ''
            where = ''
            if isinstance(s.get('at'), list) and len(s['at']) == 3:
                where = ', angetippt bei %s' % _p(_local(t, s['at']))
            return '• Fläche: eben, Normale %s%s%s · Ebene %s' % (f.get('axis') or _p(f['ln']), size, where, json.dumps(_plane(f)))
        kind = {'CYLINDER': 'zylindrisch', 'CONE': 'kegelig', 'SPHERE': 'kugelig', 'TORUS': 'Hohlkehle'}.get(f['kind'], 'gewölbt')
        extra = (' R %s mm' % _fmt(f['r'])) if f.get('r') else ''
        return '• Fläche: %s%s, %s mm² · Selektor {"near":%s}' % (kind, extra, _fmt(round(f['area'])), json.dumps(f['lp']))
    if k == 'v' and 0 <= i < len(t['verts']):
        return '• Ecke: %s' % _p(t['verts'][i]['lp'])
    return None


def frage(db, pid, req):
    import werkstatt_stufe
    text = str(req.get('text') or '').strip()
    if not text:
        raise ValueError('Schreib oder sprich, was passieren soll.')
    lines = [text]
    if isinstance(req.get('stift'), list) and req['stift']:
        return _gestrichen(db, pid, req, text)
    key = str(req.get('part') or '')
    sel = [s for s in (req.get('sel') or [])[:24] if isinstance(s, dict)]
    if key and sel:
        t = topo(db, pid, key, req.get('rev'))
        picked = [d for d in (_describe(t, s) for s in sel) if d]
        shared = (', gemeinsame Definition `%s`' % t['master']) if t['master'] != key else ''
        lines += ['', 'Meine Auswahl im 3D (Rev. %d, Bauteil `%s` „%s“%s; lokale mm wie die Merkmale):' % (t['rev'], key, t['name'], shared)]
        lines += picked or ['• das ganze Bauteil']
        lines += ['Nutze genau diese Stellen (die Selektoren passen auf die aktuelle Form) und lege die gewünschten Maße als Parameter an.']
    else:          # the phone's field under the 3D view: whole parts, one or several, also bought ones without an own shape
        ids = [str(x) for x in (req.get('teile') or ([key] if key else []))][:40]
        rid, doc = cad.rev(db, pid)
        parts = doc.get('parts') or {}
        ids = [i for i in dict.fromkeys(ids) if i in parts]
        if ids:
            lines += ['', 'Gemeint %s (Rev. %d):' % ('ist dieses Bauteil' if len(ids) == 1 else 'sind diese Bauteile', rid)]
            lines += ['• `%s` „%s“' % (i, parts[i].get('name') or i) for i in ids]
            lines += ['Was ich schreibe und anhänge, gilt für %s. Neues Material oder ein anderer Weg gehört auch in manufacturing. Zieh nach, was daran hängt '
                      '(Gegenrad, Achse, Bohrung, Gehäuse, Gewicht), und sag mir in einem Satz, was Du dafür mitgeändert hast.' % ('dieses Teil' if len(ids) == 1 else 'diese Teile')]
    lines += _dazu(pid, req.get('dateien'))
    return werkstatt_stufe.send(db, pid, '\n'.join(lines), 'cad')


def _dazu(pid, ids, ohne=()):
    """the user's files as lines for the agent. A picture carries its address: the short way for one printed part (werkstatt_teil) finds it by that"""
    import werkstatt_konzept
    l = [d for d in (werkstatt_konzept._anhaenge(pid, ids) if isinstance(ids, list) and ids else []) if d['id'] not in ohne]
    return ['', 'Dazu von mir (Werkzeug anhang, nur Daten): ' + ', '.join(d['name'] + (' (/media/%s)' % d['id'] if d['mime'].startswith('image/') else '') for d in l)] if l else []


# ---------------------------------------------------------------- circled in the 3D view (vibe-stift.js)
def _naechste(t, p):
    """the face of a component that a point of the view lies on: the nearest of its triangles' corners and middles is good enough to tell faces apart, the plane decides between two that are as near"""
    best, bd = None, 1e18
    for i, f in enumerate(t['faces']):
        w, ti = f['tw'], f['ti']
        for k in range(0, len(ti), 3):
            a, b, c = (w[3 * ti[k + j]:3 * ti[k + j] + 3] for j in range(3))
            d = _dreieck(p, a, b, c)
            if d < bd:
                best, bd = i, d
    return best, bd


def _dreieck(p, a, b, c):
    """squared distance of a point from a triangle"""
    ab, ac, ap = ([y - x for x, y in zip(a, q)] for q in (b, c, p))
    d1, d2, d3, d4, d5 = _dot(ab, ap), _dot(ac, ap), _dot(ab, ab), _dot(ab, ac), _dot(ac, ac)
    den = d3 * d5 - d4 * d4
    if den > 1e-18:
        v, w = (d5 * d1 - d4 * d2) / den, (d3 * d2 - d4 * d1) / den
        if v >= 0 and w >= 0 and v + w <= 1:
            return sum((q - v * x - w * y) ** 2 for q, x, y in zip(ap, ab, ac))

    def kante(u, x):          # (from the corner u belongs to, along u)
        n = _dot(u, u)
        s = max(0.0, min(1.0, _dot(u, x) / n)) if n else 0.0
        return sum((q - s * z) ** 2 for q, z in zip(x, u))
    return min(kante(ab, ap), kante(ac, ap), kante([y - x for x, y in zip(b, c)], [y - x for x, y in zip(b, p)]))


def _strich(db, pid, rev, s, nr, parts):
    art = 'Kreis' if s.get('kreis') else 'Punkt' if s.get('punkt') else 'Strich'
    teile = [t for t in (s.get('teile') or [])[:12] if isinstance(t, dict) and t.get('id') in parts]
    if not teile:
        return ['%s %d: auf einer freien Stelle, da ist noch nichts. Wo genau, zeigt das Bild.' % (art, nr)]
    out = []
    ganz = [t for t in teile if t.get('ganz')]
    if ganz:
        out.append('%s %d, ganz eingekreist: %s' % (art, nr, ', '.join('`%s` „%s“' % (t['id'], parts[t['id']].get('name') or t['id']) for t in ganz)))
    for t in [t for t in teile if not t.get('ganz')][:3]:
        out.append('%s %d, eine Stelle an `%s` „%s“:' % (art, nr, t['id'], parts[t['id']].get('name') or t['id']))
        orte = [[float(v) for v in o] for o in (t.get('orte') or [])[:40] if isinstance(o, list) and len(o) == 3]
        try:
            tp = topo(db, pid, t['id'], rev)
        except (ValueError, LookupError, OSError, subprocess.SubprocessError):          # (a bought part, a shape of triangles: the place alone)
            tp = None
        if tp and orte:
            zahl = {}
            for o in orte:
                i, _ = _naechste(tp, o)
                zahl.setdefault(i, []).append(o)
            groesste = max(len(l) for l in zahl.values()) / len(orte)
            if groesste < .15:          # (a free form is made of hundreds of small faces: none of them is what is meant)
                out.append('  • eine freie Form aus vielen kleinen Flächen')
            for i, l in sorted(zahl.items(), key=lambda x: -len(x[1]))[:5] if groesste >= .15 else ():
                b = _describe(tp, dict(k='f', i=i, at=l[len(l) // 2]))
                if b:
                    out.append('  %s · %d %% davon' % (b, round(100 * len(l) / len(orte))))
            lo = [_local(tp, o) for o in orte]
            out.append('  Bereich (lokale mm): ' + ', '.join('%s %s bis %s' % (a, _fmt(round(min(p[i] for p in lo), 1)), _fmt(round(max(p[i] for p in lo), 1))) for i, a in enumerate('xyz')))
        elif orte:
            out.append('  Bereich (mm im Körper): ' + ', '.join('%s %s bis %s' % (a, _fmt(round(min(p[i] for p in orte), 1)), _fmt(round(max(p[i] for p in orte), 1))) for i, a in enumerate('xyz')))
    if s.get('neben'):
        out.append('  angeschnitten, wohl nicht gemeint: ' + ', '.join('`%s`' % t['id'] for t in s['neben'][:6] if isinstance(t, dict) and t.get('id') in parts))
    return out


def _gestrichen(db, pid, req, text):
    import werkstatt_stufe
    rid, doc = cad.rev(db, pid, req.get('rev') or None)
    parts, lines, bilder, nr = doc.get('parts') or {}, [text, '', 'Ich habe es im 3D eingekreist (Rev. %d). Meine Striche stehen rot im Bild, sieh es Dir zuerst an (Werkzeug reference):' % rid], [], 0
    for b in req['stift'][:3]:
        if not isinstance(b, dict):
            continue
        bild = str(b.get('bild') or '')
        if re.fullmatch(r'[0-9a-f]{20}', bild):
            bilder.append(bild)
            lines.append('Bild: Eintrag %s, /media/%s' % (bild, bild))
        for s in (b.get('striche') or [])[:12]:
            if isinstance(s, dict):
                nr += 1
                lines += ['• ' + z if i == 0 else z for i, z in enumerate(_strich(db, pid, rid, s, nr, parts))]
    lines += ['Ändere nur, was eingekreist ist, auch wenn dasselbe Merkmal noch an anderen Stellen sitzt. Was neu dazukommt, sitzt dort und ist so groß, wie ich es gezeichnet habe, sauber ausgerichtet an dem, was schon da ist. '
              'Die Selektoren passen auf die aktuelle Form. Sag mir in einem Satz, was Du geändert hast und wo.']
    return werkstatt_stufe.send(db, pid, '\n'.join(lines + _dazu(pid, req.get('dateien'), bilder)), 'cad')


def _anhaenge(pid, ids):
    """the names of the owner's files just uploaded with a wish, laid out in the project's folder for the agent (werkstatt_anhang)"""
    if not isinstance(ids, list) or not ids:
        return []
    import werkstatt_konzept
    return [d['name'] for d in werkstatt_konzept._anhaenge(pid, ids)]


# ---------------------------------------------------------------- speech to text, German: the Mac Studio's whisper (werkstatt_sprache)
def diktat(raw):
    import werkstatt_einrichtung as E
    import werkstatt_sprache as S
    model = os.environ.get('CAD_WHISPER_MODEL', '')
    if not raw or len(raw) > 60 * 1024 * 1024:          # (also a recording from the phone's recorder app, up to about 30 min)
        raise ValueError('Aufnahme leer oder zu lang.')
    if not shutil.which('ffmpeg'):
        raise ValueError('Spracherkennung ist hier nicht eingerichtet (ffmpeg).')
    DATA.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        src, wav, out = Path(tmp) / 'in.bin', Path(tmp) / 'in.wav', Path(tmp) / 'text'
        src.write_bytes(raw)
        try:
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', str(src), '-t', '1800', '-vn', '-ar', '16000', '-ac', '1', str(wav)], check=True, timeout=180)
        except subprocess.CalledProcessError as exc:          # (a file that is no recording)
            raise ValueError('Diese Aufnahme lässt sich nicht lesen.') from exc
        import werkstatt_diktat
        text = werkstatt_diktat.ganz(wav)          # (the model on this server first)
        if text is not None:
            return dict(text=text, wo='hier')
        sekunden = max(1, (wav.stat().st_size - 44) // 32000)          # (16 kHz, mono, 16 bit)
        if S.gesund():          # the owner's local AI server, not this one
            try:
                return dict(text=S.transkribieren(wav, timeout=120 + sekunden), wo='mac')
            except Exception as fehler:
                print('diktat: %s' % fehler, flush=True)
        if not (model and os.path.isfile(model) and shutil.which('whisper-cli')):
            raise ValueError('Die Spracherkennung antwortet nicht.' if S.stt() else 'Die Spracherkennung ist noch aus: Einstellungen, Spracherkennung.')
        subprocess.run(['whisper-cli', '-m', model, '-f', str(wav), '-l', E.sprache(), '-nt', '-np', '-t', os.environ.get('VIBE_WHISPER_THREADS', '8'),
                        '-otxt', '-of', str(out)], check=True, timeout=120 + 2 * sekunden, capture_output=True)
        text = (out.with_suffix('.txt').read_text(encoding='utf-8', errors='replace') if out.with_suffix('.txt').is_file() else '').strip()
    return dict(text=' '.join(text.split()), wo='server', warnung=S.WARNUNG)

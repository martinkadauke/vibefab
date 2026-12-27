"""vibeFab: what an order is made of and what it lies on, found automatically. Workpieces and sacrificial pieces are scanned and logged; for a project, the best piece of wood and the best sacrificial plate are chosen automatically (too high, too low, big enough, too small, existing pin holes for fastening).

Nothing is guessed here, nor by an AI: the order says how big its board is and where it lies, the stock says what is there (measures, holes, cracks: werkstatt_werkstueck), and the real tool path says what
of the board is needed and whether the tool with its nut, or the laser's module, hits a pin or the tool setter (collisions in three-dimensional space: aufbau_weg.py).

  kurz(mappe)        for the order's page: the best piece of each kind with its reason, or the one chosen, and what stands in the way
  stand(mappe)       all pieces of both kinds in their order, each with what speaks for and against it
  vorher(mappe, d)   for one job: what has to be done first (pull a pin), and why it must not start at all
  tat('waehle', d)   the piece of wood the user sets aside for it, kept with the order"""
import hashlib
import json
import math
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_bestand as B
import werkstatt_fraese as F
import werkstatt_opferstueck as OP
import werkstatt_spannen as SP
import werkstatt_werkstueck as WS

DATEI = B.DATA / 'aufbau.json'
PY = os.environ.get('BOARD_CAD_PYTHON', '/opt/boardcad/bin/python')
PROBE, LASER, TASTER_3D = 0, 8888, 9999
STIFT = OP.STIFT
TASTER_OBEN = 21.4          # the tool setter's top above the black bed (measured: 3.5 above the MDF of 17.9)
MODUL = [['eckig', 22.0, 5.0, 'Das Lasermodul']]          # (it hangs 5 mm over what it burns)
STOFFE = ('sperrholz multiplex', 'mdf', 'hdf', 'osb', 'birke', 'eiche', 'buche', 'esche', 'ahorn', 'nussbaum nuss', 'kiefer', 'fichte', 'tanne', 'massaranduba', 'ipe', 'bangkirai', 'teak', 'linde', 'erle', 'kirsche kirschbaum', 'balsa', 'bambus',
          'alu aluminium', 'messing', 'kupfer', 'stahl edelstahl', 'acryl plexiglas acrylglas', 'pom', 'hpl', 'fr4 kupferkaschiert kupferkaschierte platine', 'kork', 'leder', 'schiefer', 'filz', 'epoxid harz')
_lock, _lauf = threading.RLock(), {'key': '', 'fehler': {}}


# ---------------------------------------------------------------- what was chosen
def _lies():
    try:
        return json.loads(DATEI.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def wahl(mappe):
    return _lies().get(mappe) or {}


# ---------------------------------------------------------------- the real path, laid on every piece
def _bits(m):
    """{tool number: bit} of an order, with the shape vibemill's catalogue has for it"""
    l = F._leise('/api/bits', 60, []) or []
    kat = {b.get('name'): b for b in (l.get('bits') or [] if isinstance(l, dict) else l)}
    return {int(b['t']): kat.get(b.get('name')) or dict(name=b.get('name') or '', d=3.175, l=12, typ='') for b in m.get('bits') or [] if b.get('t') is not None}


def _schichten(b):
    """a bit as a stack of discs from its tip upwards: [form, radius, from how high, what it is]"""
    d, l, name = float(b.get('d') or 3.175), float(b.get('l') or 12), str(b.get('name') or '')
    schaft = float(m[1].replace(',', '.')) if (m := re.search(r'Schaft (\d+(?:,\d+)?) ?mm', name)) else 3.175
    spitz = b.get('typ') in ('v', 'fase', 'kugel_konisch')
    return [*([['rund', .2, 0.0, 'Der Fräser'], ['rund', d / 4, l / 2, 'Der Fräser']] if spitz else [['rund', d / 2, 0.0, 'Der Fräser']]), ['rund', max(d, schaft) / 2, l, 'Der Schaft'],
            ['rund', 8.15, max(22.5, l + 7), 'Die Spannmutter'], ['rund', 25.0, 48.0, 'Die Spindel']]


def _platte(x):
    f, (ex, ey) = x.get('form') or {}, x.get('ecke') or OP.ECKE
    if f.get('form') in ('rund', 'rohr', 'stab'):
        r = (f.get('d') or 0) / 2
        u = [[ex + r + r * math.cos(w * math.pi / 32), ey + r + r * math.sin(w * math.pi / 32)] for w in range(64)]
    else:
        u = [[ex + p[0], ey + p[1]] for p in (f.get('umriss') if len(f.get('umriss') or []) > 2 else [[0, 0], [f.get('l') or 0, 0], [f.get('l') or 0, f.get('b') or 0], [0, f.get('b') or 0]])]
    return dict(h=float(f.get('h') or 0), umriss=[[round(p[0], 2), round(p[1], 2)] for p in u], taster=[*OP.TASTER, OP.RING, TASTER_OBEN])


def _unter():
    return [x for x in OP.alle() if not x.get('entwurf') and WS.da(x.get('form') or {})]


def _roh():
    return [x for x in B.liste('werkstueck') if not x.get('entwurf') and x.get('menge') != 0 and WS.da(x.get('form') or {})]


def _eingabe(m):
    """everything the reckoning needs, and nothing that changes without a reason: the same question has the same key"""
    mid, unter, bits, selbst = m['id'], _unter(), _bits(m), OP.versteckt(m)          # (selbst: the board is the sacrificial piece, it lies on the black bed)
    import werkstatt_stifte
    lagen = {x['id']: {d: o for o in OP.anlage(werkstatt_stifte.wie_geplant(m, x), mid) for d in o['dateien']} for x in unter}
    dateien, stock = [], None
    alle = list(OP.blaetter(mid))
    for b in [q for q in alle if not q['platte']] or alle:          # (while the sacrificial board gets its pin holes the order's board lies aside: nothing of it is in the way)
        p = F.V.NAS / 'CNC' / mid / 'makera' / b['datei']
        try:
            s = p.stat()
        except OSError:          # (still to be reckoned out of a measurement)
            continue
        stock = stock or b['stock']
        stifte = {k: [dict(name=q['name'], x=q['x'], y=q['y'], d=4.0, oben=max(0.0, STIFT - q['tiefe'])) for q in (o.get(b['datei']) or {}).get('stifte') or []] for k, o in lagen.items()}
        dateien.append(dict(pfad=str(p), name=b['datei'], versatz=b['versatz'], ecke=b['ecke'], seite=b['seite'], T=b['stock'][2], stand=[s.st_size, s.st_mtime_ns], stifte=stifte,
                            werkzeuge={**{str(t): _schichten(q) for t, q in bits.items()}, str(LASER): MODUL}))
    if not dateien:
        return None
    return dict(dateien=dateien, platten={x['id']: dict(_platte(x), **(dict(h=0.0) if selbst else {})) for x in unter}, stock=stock[:2], stuecke={x['id']: dict(form=x['form']) for x in _roh()})


def _rechne(key, ein):
    try:
        r = subprocess.run(['nice', '-n', '10', PY, '-B', str(Path(__file__).with_name('aufbau_weg.py'))], input=json.dumps(dict(ein, code=str(ABLAGE.bildcode()))), capture_output=True, text=True, timeout=900,
                           env=dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', HOME=os.environ.get('HOME') or '/tmp'))
        if r.returncode:
            raise RuntimeError((r.stderr or '').strip()[-400:])
        a = json.loads(r.stdout)
        f = ABLAGE.zwischen('aufbau', key + '.json')
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_suffix('.tmp')
        t.write_text(json.dumps(a), encoding='utf-8')
        t.replace(f)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        print('aufbau:', type(e).__name__, str(e)[-400:], flush=True)
        _lauf['fehler'][key] = time.time()
    finally:
        with _lock:
            _lauf['key'] = ''


def _weg(m):
    """(what the path says, is it still being reckoned). One order at a time, on this server, in the background: big files take a minute"""
    ein = _eingabe(m)
    if not ein:
        return None, False
    key = hashlib.sha1(json.dumps([ein, 2], sort_keys=True).encode()).hexdigest()[:24]          # (the number: raised when aufbau_weg.py answers differently)
    f = ABLAGE.zwischen('aufbau', key + '.json')
    try:
        return json.loads(f.read_text(encoding='utf-8')), False
    except (OSError, ValueError):
        pass
    if time.time() - _lauf['fehler'].get(key, 0) < 600:
        return None, False
    with _lock:
        if not _lauf['key']:
            _lauf['key'] = key
            threading.Thread(target=_rechne, args=(key, ein), daemon=True).start()
    return None, True


# ---------------------------------------------------------------- what it is made of
def _stoff(t):
    """the materials a text names, in the order it names them"""
    out = []
    for w in re.findall(r'[a-zäöüß0-9]+', re.sub(r'(.)\1+', r'\1', str(t or '').lower())):          # (Massaranduba, Masaranduba)
        for s in STOFFE:
            if any(re.sub(r'(.)\1+', r'\1', q) in w for q in s.split()) and s not in out:
                out.append(s)
    return out


def _mm(v, n=1):
    return ('%.*f' % (n, v)).rstrip('0').rstrip('.').replace('.', ',') if n else str(round(v))


def _masse(l, b, h):
    return '%s × %s × %s mm' % (_mm(l), _mm(b), _mm(h))


def _holz(x, a, r, vergeben, rechnet=False):
    """one piece of the stock for this order: (z, reasons). gut: take it as it is; geht: something has to be done to it first; schlecht: no"""
    f, (l, b, h) = x['form'], a['stock']
    L, W, H = (f['d'], f['d'], f['h']) if f.get('form') in ('rund', 'rohr', 'stab') else (f['l'], f['b'], f['h'])
    will, hat, g = _stoff(re.split(r'\bauf\b', a['material'])[0])[:1], _stoff('%s %s' % (x.get('material') or '', x.get('name') or '')), []
    if will and hat and not set(will) & set(hat):
        g.append(['schlecht', 'Anderes Material: ' + (x.get('material') or 'unbekannt')])
    elif will and not hat:
        g.append(['geht', 'Material nicht eingetragen'])
    else:
        g.append(['gut', x.get('material') or 'Material passt'])
    d = H - h
    g.append(['gut', '%s mm dick' % _mm(H)] if abs(d) <= .35 else ['schlecht', '%s mm zu dünn' % _mm(-d)] if d < 0 else ['geht', '%s mm zu dick, erst abplanen' % _mm(d)] if d <= 8 else ['schlecht', '%s mm zu dick' % _mm(d)])
    gerade, quer = L >= l - .6 and W >= b - .6, L >= b - .6 and W >= l - .6
    if f.get('form') == 'stab' or not (gerade or quer):
        g.append(['schlecht', 'Zu klein: %s × %s mm' % (_mm(L), _mm(W))])
    elif gerade and L <= l + 1.5 and W <= b + 1.5:
        g.append(['gut', 'Genau das Maß'])
    else:
        g.append(['geht', 'Erst auf %s × %s mm zusägen' % (_mm(l), _mm(b))])
    fehler = [m for m in f.get('merkmale') or [] if m.get('art') in ('loch', 'langloch', 'ausschnitt', 'nut', 'kontur', 'riss', 'ast', 'fleck')]
    wort = {'loch': 'Loch', 'langloch': 'Langloch', 'ausschnitt': 'Ausschnitt', 'kontur': 'Ausschnitt', 'nut': 'Nut', 'riss': 'Riss', 'ast': 'Ast', 'fleck': 'Fleck'}
    art = wort.get((fehler or [{}])[0].get('art'), 'Rand')
    if (gerade or quer) and fehler and not r and not rechnet:          # (no path to hold it against: work on the 4th axis, or a job that is still to be reckoned)
        g.append(['geht', '%s im Brett, bitte selbst ansehen' % art])
    if r and (gerade or quer):
        if not r['geht']:
            g.append(['schlecht', '%s liegt im Teil' % art])
        else:
            if fehler:
                g.append(['gut', '%s bleibt im Rest' % art if len(fehler) == 1 else 'Alle %d Stellen bleiben im Rest' % len(fehler)])
            if r['dreh'] in (90, 270) and re.search(r'holz|birke|eiche|buche|esche|ahorn|nuss|kiefer|fichte|massaranduba|kirsch|linde|erle', ' '.join(hat)):
                g.append(['geht', 'Maserung läuft quer'])
    if vergeben:
        g.append(['geht', 'Schon für ' + vergeben])
    z = 'schlecht' if any(q[0] == 'schlecht' for q in g) else 'geht' if any(q[0] == 'geht' for q in g) else 'gut'
    return z, g, L * W


def _kurz_name(x):
    return B.nenn(x)


def _werke(m, a, r, w, rechnet=False):
    alle, mengen = _lies(), {}
    da = {q.get('id'): q for q in OP._mappen()}
    for k, v in alle.items():          # (a piece another open order has been given is not free any more, unless there are several)
        o = da.get(k)
        if k != m['id'] and v.get('werk') and o and not all((j.get('gefraest') or {}).get('zeit') for j in o.get('jobs') or []):
            mengen.setdefault(v['werk'], []).append(o.get('werkstueck') or o.get('titel') or '')
    out = []
    for x in _roh():
        belegt = mengen.get(x['id']) or []
        z, g, gross = _holz(x, a, ((r or {}).get('stuecke') or {}).get(x['id']), belegt[0] if belegt and len(belegt) >= (x.get('menge') or 1) else '', rechnet)
        out.append(dict(id=x['id'], nr='' if x.get('taufe') else x.get('nr') or '', name=x['name'], form=x['form'], farbe=x.get('farbe') or '', art='werkstueck', masse=OP._masse(x['form']), z=z, gruende=g, gewaehlt=w.get('werk') == x['id'], gross=gross,
                        lage=((r or {}).get('stuecke') or {}).get(x['id'])))
    out.sort(key=lambda q: (not q['gewaehlt'], ('gut', 'geht', 'schlecht').index(q['z']), sum(g[0] == 'schlecht' for g in q['gruende']), sum(g[0] == 'geht' for g in q['gruende']), q['gross']))
    return out


# ---------------------------------------------------------------- what it lies on
def _stoesst(je, zieht=()):
    """what the tool would hit, for the user: pins at an edge can be pulled, everything else cannot"""
    ziehen, fest = [], []
    for datei, p in je.items():
        for q in p.get('stoesst') or []:
            if q['was'].startswith('Stift') and q['was'] not in ziehen:
                ziehen.append(q['was'])
            elif not q['was'].startswith('Stift') and q['was'] not in [f['was'] for f in fest]:
                fest.append(dict(q, datei=datei))
    return ziehen, fest


def _unterlage(x, m, r, aktiv):
    """one sacrificial piece for this order, with everything noted: big enough, too high, pins, evenness"""
    g, k, gilt = [], *OP._gemessen(x, bool(aktiv and aktiv['id'] == x['id']))
    soll, spannen = SP._zettel(m['id'])
    if soll:
        g.append(['gut', 'Dafür gerechnet'] if soll == (x.get('nr') or x['id']) else ['schlecht' if spannen else 'geht', 'Gerechnet für %s' % ('das schwarze Bett' if soll == SP.BETT else soll)])
    liegt = bool(aktiv and aktiv['id'] == x['id'])
    if liegt:
        g.append(['gut', 'Liegt auf der Fräse'])
    import werkstatt_stifte
    lagen = OP.anlage(werkstatt_stifte.wie_geplant(m, x), m['id'])
    P = _platte(x)
    xs, ys = [p[0] for p in P['umriss']], [p[1] for p in P['umriss']]
    ueber = max([max(min(xs) - o['brett'][0], min(ys) - o['brett'][1], o['brett'][0] + o['brett'][2] - max(xs), o['brett'][1] + o['brett'][3] - max(ys)) for o in lagen] or [0])
    if lagen:
        g.append(['gut', 'Groß genug'] if ueber <= 2 else ['geht' if ueber > 15 else '', 'Das Brett steht %s mm über' % _mm(ueber, 0)] if ueber <= 40 else ['schlecht', 'Zu klein, das Brett steht %s mm über' % _mm(ueber, 0)])
    stifte, fehlt = sorted({q['name'] for o in lagen for q in o['stifte'] if q['name'] and not q.get('ab')}), sorted({q for o in lagen for q in o['fehlt']})
    kommt = {}
    for q in (q for o in lagen for q in o['stifte'] if q.get('ab')):
        kommt.setdefault(q['ab'], set()).add(q['name'])
    daneben = werkstatt_stifte.befund(m, False) if liegt else None
    if daneben:
        stifte = []
        g.append(['geht', 'Lage noch nicht gemessen'] if daneben.get('was') == 'messen' else ['schlecht', 'Liegt %s mm anders als geplant' % _mm(math.hypot(*daneben['weg']))])
    for d, n in kommt.items():
        nr = re.match(r'\d+[a-z]?', d)
        g.append(['gut', '%s bohrt %s' % (OP._und(sorted(n)), 'Job ' + nr[0] if nr else 'dieser Auftrag')])
    if fehlt:
        g.append(['geht', 'Stiftloch %s fehlt' % OP._und(fehlt)])
    elif stifte:
        g.append(['gut', 'Stiftlöcher sind da: ' + ', '.join(stifte)])
    for o in lagen:
        if (o['taster'] or {}).get('z') == 'schlecht':
            g.append(['schlecht', o['taster']['text']])
            break
    je = {d: v['platten'].get(x['id']) or {} for d, v in ((r or {}).get('dateien') or {}).items()}
    tief = max([v['tief'] - T for d, v in ((r or {}).get('dateien') or {}).items() for T in [_dick(m, d)] if T] or [0])
    if tief > .02 and x.get('unter') == 'schraubstock':
        g.append(['schlecht', 'Der Job schneidet hinein'])
    elif tief > .02 and x.get('unter') == 'vorrichtung':
        g.append(['geht', 'Wird %s mm tief angeschnitten' % _mm(tief)])
    neben = next((v['bett'] for v in je.values() if v.get('bett')), None)
    if neben:
        g.append(['schlecht', 'Schneidet ins schwarze Bett'] if neben['an'] else ['geht', 'Ein Schnitt liegt neben der Platte'])
    ziehen, fest = _stoesst(je)
    if fest:
        g.append(['schlecht', '%s stößt an: %s' % (fest[0]['womit'], fest[0]['was'])])
    im_brett = {q['name'] for o in lagen for q in o['stifte'] if q['wo'] == 'im Brett'}
    if [q for q in ziehen if q[6:] in im_brett]:
        g.append(['schlecht', '%s wird angefräst' % OP._und([q for q in ziehen if q[6:] in im_brett])])
    raus = [q[6:] for q in ziehen if q[6:] not in im_brett]
    if raus:
        g.append(['geht', 'Zieh Stift %s vor dem Fräsen heraus' % OP._und(raus)])
    if r and lagen and not fest and not ziehen and not neben:
        g.append(['gut', 'Nichts stößt an'])
    if x.get('unter') != 'schraubstock':
        sp = _uneben(k, lagen) if gilt and k else None
        g.append(['geht', 'Noch abtasten'] if liegt and sp is None else ['', 'Liegt nicht auf der Fräse'] if sp is None else ['gut', 'Unter dem Brett %s mm uneben' % _mm(sp, 2)] if sp <= .8 else ['geht', 'Unter dem Brett %s mm uneben, erst begradigen' % _mm(sp)])
    z = 'schlecht' if any(q[0] == 'schlecht' for q in g) else 'geht' if any(q[0] == 'geht' for q in g) else 'gut'
    return dict(id=x['id'], nr=x.get('nr') or '', name=x['name'], form=x['form'], farbe=x.get('farbe') or '', art=OP.ART, masse=OP._masse(x['form']), z=z, gruende=g, gewaehlt=False, liegt=liegt,
                wo=OP._und(list(dict.fromkeys(o['wo'] for o in lagen if o['wo']))) if lagen else '')


def _uneben(k, lagen):
    """how much the piece goes up and down where the board lies: what it does elsewhere does not matter"""
    je = [[p[2] for p in k['punkte'] if o['brett'][0] - 4 <= p[0] <= o['brett'][0] + o['brett'][2] + 4 and o['brett'][1] - 4 <= p[1] <= o['brett'][1] + o['brett'][3] + 4] for o in lagen]
    je = [q for q in je if len(q) > 4]
    return round(max(max(q) - min(q) for q in je), 2) if je else k['spanne']


def _dick(m, datei):
    return next((b['stock'][2] for b in OP.blaetter(m['id']) if b['datei'] == datei), 0)


def _unterlagen(m, r):
    if not any(True for _ in OP.blaetter(m['id'])):          # (everything on the 4th axis: it lies on nothing)
        return None
    aktiv = OP.aktiv()
    out = [_unterlage(x, m, r, aktiv) for x in _unter()]
    out.sort(key=lambda q: (('gut', 'geht', 'schlecht').index(q['z']), not q['liegt'], sum(g[0] == 'geht' for g in q['gruende'])))
    return out


# ---------------------------------------------------------------- the pages
def _mappe(mid):
    m = next((q for q in OP._mappen() if q.get('id') == mid), None)
    if not m:
        raise LookupError('Diesen Auftrag gibt es nicht mehr.')
    return m


def stand(mid):
    m, w = _mappe(mid), wahl(mid)
    a = OP.auftrag(mid)
    r, rechnet = _weg(m)
    return dict(mappe=mid, titel=a['titel'], braucht=' · '.join(q for q in (_nur_stoff(a['material']), _masse(*a['stock']) if len(a['stock']) == 3 else '') if q), stock=a['stock'], rechnet=rechnet,
                werk=_werke(m, a, r, w, rechnet) if len(a['stock']) == 3 else [], unter=_unterlagen(m, r))


def _nur_stoff(t):
    """'Sperrholz 3-lagig 3,8 mm, Rohling 290 × 185 mm, auf 18-mm-MDF' -> 'Sperrholz 3-lagig'"""
    return re.split(r'\s*[,(–]|\s+\d+(?:,\d+)?\s*(?:mm|×|x)', str(t or ''))[0].strip()[:40]


def _zeile(l, art):
    """the first of a list in one line: its name and the one or two things worth saying"""
    x = next((q for q in l or [] if q.get('liegt')), None) if art == 'unter' else None          # (what lies on the mill is named, also when something is wrong with it)
    x = x if x and x['z'] == 'schlecht' else next(iter(l or []), None)
    if not x or (x['z'] == 'schlecht' and not x['gewaehlt'] and not x.get('liegt')):
        return None
    sagt = [g[1] for g in x['gruende'] if g[0] == ('gut' if x['z'] == 'gut' else x['z'])]
    if x['z'] == 'gut' and art == 'unter':          # (its place says more than that it is big enough)
        sagt = [t for t in ('liegt schon auf' if x.get('liegt') else '', 'Stiftlöcher sind da' if any(t.startswith('Stiftl') for t in sagt) else '', 'nichts stößt an' if 'Nichts stößt an' in sagt else '') if t] or sagt
        sagt[0] = sagt[0][:1].upper() + sagt[0][1:]
    if x['z'] == 'gut' and art == 'werk':
        sagt = [x['masse']] + [t.replace('Genau', 'genau') for t in sagt if t == 'Genau das Maß' or 'Rest' in t]
    return dict({k: x[k] for k in ('id', 'nr', 'name', 'form', 'farbe', 'art', 'z', 'gewaehlt')}, text=', '.join(sagt[:3 if x['z'] == 'gut' else 2]))


def kurz(mid):
    """for the order's page; None: nothing to say about it (nor about an order for the sacrificial piece itself: there it is the workpiece and lies where it lies)"""
    try:
        if OP.versteckt(_mappe(mid)):
            return None
        s = stand(mid)
    except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError) as e:
        print('aufbau %s: %s: %s' % (mid, type(e).__name__, str(e)[:200]), flush=True)
        return None
    if not s['werk'] and not s['unter'] and not s['stock']:
        return None
    import werkstatt_verlegen as VL
    return dict(spannen=SP.karte(mid), stelle=VL.kurz(mid), braucht=s['braucht'], werk=_zeile(s['werk'], 'werk'), werke=len(s['werk']), unter=_zeile(s['unter'], 'unter'), unterlage=s['unter'] is not None, rechnet=s['rechnet'])


def sperre(mid, datei):
    """what vorher() says against the start, as a title, a sentence and the buttons that mend it, or None: only where the pins are the reason there are any"""
    try:
        f = SP.falsch(mid)
        if f:
            return f
        import werkstatt_stifte
        return werkstatt_stifte.sperre(_mappe(mid), datei) if OP.aktiv() else None
    except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError) as e:
        print('aufbau sperre %s: %s: %s' % (mid, type(e).__name__, str(e)[:200]), flush=True)
        return None


def vorher(mid, datei):
    """(what to do before this job, why it must not start) out of the collision check, for the piece that lies on the mill"""
    a, erst = OP.aktiv(), []
    if not str(datei).endswith('.nc'):
        return [], ''
    try:
        f = SP.falsch(mid)
        if f:
            return [], f['text']
        m = _mappe(mid)
        erst = SP.vorher(m, datei)
    except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError) as e:
        print('aufbau spannen %s: %s: %s' % (mid, type(e).__name__, str(e)[:200]), flush=True)
    if not a:
        return erst, ''
    try:
        m = _mappe(mid)
        import werkstatt_stifte
        n = werkstatt_stifte.nein(m, datei)
        if n:
            return [], n
        r, _ = _weg(m)
        je = ((r or {}).get('dateien') or {}).get(datei)
        p = (je or {}).get('platten', {}).get(a['id'])
        if not p:
            return erst, ''
        ziehen, fest = _stoesst({datei: p})
        an = [q for o in OP.anlage(werkstatt_stifte.wie_geplant(m, a), mid) if datei in o['dateien'] for q in o['stifte']]
        innen = {'Stift ' + q['name'] for q in an if q['wo'] == 'im Brett'}
        pruef = ['Prüf erst die Lage von %s, sie war abgeschraubt' % (a.get('nr') or a['name'])] if an and OP.lage_alt(a) else []
        if fest:
            return [], '%s stößt an: %s. Leg das Brett anders oder rechne den Job neu.' % (fest[0]['womit'], fest[0]['was'])
        if [q for q in ziehen if q in innen]:
            return [], '%s wird angefräst: Er steckt im Brett, und die Bahn geht dort tiefer.' % OP._und([q for q in ziehen if q in innen])
        womit = next((q['womit'] for q in p['stoesst'] if q['was'] in ziehen), 'Der Fräser')
        return erst + pruef + (['%s ziehen, sonst stößt %s an' % (OP._und(ziehen), womit[0].lower() + womit[1:])] if ziehen else []), ''
    except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError) as e:
        print('aufbau vorher %s: %s: %s' % (mid, type(e).__name__, str(e)[:200]), flush=True)
        return erst, ''


def gewaehlt(mid):
    """the piece of stock given to this order, for the list of what to fetch"""
    i = wahl(mid).get('werk')
    try:
        return B.finde(i) if i else None
    except LookupError:
        return None


def tat(was, d):
    mid = str(d.get('mappe') or '')
    if was != 'waehle' or d.get('art') != 'werk':
        raise ValueError('Das gibt es hier nicht.')
    _mappe(mid)
    ident = str(d.get('id') or '')
    if ident:
        B.finde(ident)
    with _lock:
        alle = _lies()
        w = alle.setdefault(mid, {})
        w[d['art']] = '' if w.get(d['art']) == ident else ident          # (the same again: back to the best one)
        da = {q.get('id') for q in OP._mappen()}
        alle = {k: v for k, v in alle.items() if k in da or k == mid} if da else alle
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        t = DATEI.with_suffix('.tmp')
        t.write_text(json.dumps(alle, ensure_ascii=False), encoding='utf-8')
        t.replace(DATEI)
    return dict(aufbau=stand(mid))

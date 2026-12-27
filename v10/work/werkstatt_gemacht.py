"""vibeFab: which parts of a model exist already, and how they were made.

A project that was built elsewhere is taken over with its model (werkstatt_uebernehmen) and has orders at the mill and prints of its own. Without a link between the two the workbench took every part for one still to be made:
it sliced feet that already existed, and planned a figure anew on three axes, where it cannot be milled, although it had been milled on the fourth.

  je_teil(pid)     {part: dict(art 'fraesen' | 'druck', name, wie, t, mappe | archiv, mesh)}: read by the list of parts (werkstatt_wege), the plates (werkstatt_druckfertig), what is worked out by itself (werkstatt_selbst)
                   and the agent (note). Worked out in the background, kept until the model or the list of made things is another one
  note(pid)        the same in a few lines for the agent

A print is known by its shape: the same volume and the same size, however it lay on the bed. A milled piece is known by its name and its material, and its part must be as it was when the model was taken over; what is cast into it was
made with it. A part that has been changed since is to be made again."""
import json
import re
import shutil
import struct
import threading
import time
import zlib

import cad_history as cad
import project_rules
import projects as P
import werkstatt_ablage as ABLAGE

FASSUNG = 1
GUSS = re.compile(r'epox|harz|resin', re.I)
_lock, _laeuft, _merk = threading.Lock(), set(), {}


def _datei(pid):
    return ABLAGE.projekt(pid, 'gemacht.json')


def _lies(pid):
    try:
        return json.loads(_datei(pid).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _name(pid):
    """the project whose made things belong to this model, '' for one that was built here: there the plates and orders carry the part themselves"""
    import werkstatt_uebernehmen as U
    return U.zu(pid)


# ---------------------------------------------------------------- how big something is
def mass(v, f):
    """-> (volume in mm3, sizes from small to large)"""
    vol = 0.0
    for a, b, c in f:
        p, q, r = v[a], v[b], v[c]
        vol += p[0] * (q[1] * r[2] - q[2] * r[1]) - p[1] * (q[0] * r[2] - q[2] * r[0]) + p[2] * (q[0] * r[1] - q[1] * r[0])
    return abs(vol) / 6, sorted(max(p[i] for p in v) - min(p[i] for p in v) for i in range(3))


def _stl(d):
    b = d.read_bytes()
    n = struct.unpack_from('<I', b, 80)[0]
    v = [struct.unpack_from('<3f', b, 84 + 50 * i + 12 + 12 * j) for i in range(n) for j in range(3)]
    return mass(v, [(3 * i, 3 * i + 1, 3 * i + 2) for i in range(n)])


def gleich(a, b):
    """the same thing? A shape read back from its paths is a little off; turned on the bed its box may be another one, its volume is not"""
    (va, ga), (vb, gb) = a, b
    if min(va, vb) <= 0:
        return False
    d = abs(va - vb) / max(va, vb)
    return d < .012 or d < .06 and all(abs(x - y) < max(.8, .02 * max(x, y)) for x, y in zip(ga, gb))


def _teile_von(archiv):
    """[(volume, sizes)] of the things on a plate that was printed, worked out once"""
    if archiv not in _merk:
        import werkstatt_zusammenbau as ZB
        work = ABLAGE.arbeit('gemacht')
        try:
            l = [_stl(work / t['datei']) for t in ZB._aus_druck(archiv, 'Teil', work, 0)]
        except (OSError, ValueError, KeyError, LookupError, RuntimeError, struct.error) as e:
            print('gemacht %s: %s: %s' % (archiv, type(e).__name__, str(e)[:160]), flush=True)
            l = []
        finally:
            shutil.rmtree(work, ignore_errors=True)
        _merk[archiv] = l
    return _merk[archiv]


# ---------------------------------------------------------------- names and materials
def _worte(s):
    return {w for w in re.findall(r'[a-zäöüß]{3,}', str(s).lower()) if w not in ('alu', 'aluminium', 'holz', 'teil', 'stück', 'neu')}


def _stoff(s):
    import werkstatt_uebernehmen as U
    return next((w for m, w in U.STOFF if re.search(m, str(s or ''), re.I)), str(s or '').strip().lower())


def achse4(mappe):
    """was it turned while it was milled?"""
    import werkstatt_vibemill as V
    try:
        f = max((V.NAS / 'CNC' / mappe / 'makera').glob('*.nc'), key=lambda f: f.stat().st_size)
        k = ('achse4', str(f), f.stat().st_mtime)
        if k not in _merk:
            with f.open('rb') as d:
                _merk[k] = bool(re.search(rb'(?:^|\s)A-?\d+\.?\d*[1-9]', d.read(400_000)))
        return _merk[k]
    except (OSError, ValueError):
        return False


# ---------------------------------------------------------------- the link
def _dinge(name):
    """(finished pieces of the mill, finished prints) of the project"""
    import werkstatt_projekt as PT
    q = PT.roh(name)
    return [s for s in q['stuecke'] if not s['rest'] and s['fertig']], [f for f in q['drucke'] if f['z'] == 'fertig' and f.get('archiv')]


def _marke(rid, st, dr):
    return json.dumps([FASSUNG, rid, sorted(s['id'] for s in st), sorted(f['archiv'] for f in dr)])


def _rechne(pid, name, st, dr):
    import werkstatt_uebernehmen as U
    import werkstatt_wege as W
    with P.database() as db:
        rid, doc = cad.rev(db, pid)
        seit = (U._da().get(pid) or {}).get('rev')
        vorher = (cad.rev(db, pid, seit)[1] or {}).get('parts') or {} if seit else {}
        teile = {k: p for k, p in (doc.get('parts') or {}).items() if p.get('mesh') and project_rules.role(p) == 'made'}
        stoff = lambda p: str((p.get('manufacturing') or {}).get('material') or p.get('material') or '')
        wege = {k: W.weg(p, W.groesse(db, doc, k, p))[0] for k, p in teile.items()}
        formen = {}
        for k, p in teile.items():
            r = db.execute('SELECT payload FROM cad_asset WHERE hash=?', (p['mesh'],)).fetchone()
            v, f = (lambda g: (g['v'], g['f']))(json.loads(zlib.decompress(r[0])))          # (where it is in the whole, not laid on a bed)
            formen[k] = (mass(v, f), [min(q[i] for q in v) for i in range(3)], [max(q[i] for q in v) for i in range(3)])
    out, wort = {}, lambda p: _worte(p.get('name'))
    # milled: name and material say which one, and only one may fit
    for s in st:
        w, m = _worte(s.get('teil') or s.get('titel')), _stoff(s.get('material'))
        l = [k for k, p in teile.items() if wege[k] == 'fraesen' and k not in out and _stoff(stoff(p)) == m and (vorher.get(k) or {}).get('mesh') == p['mesh']]
        l = [k for k in l if wort(teile[k]) & w] or (l if len(l) == 1 and len(st) == 1 else [])
        if len(l) == 1:
            out[l[0]] = dict(art='fraesen', name=str(s.get('teil') or s.get('titel')), wie='4. Achse' if achse4(s['id']) else '', t=s.get('stand') or 0, mappe=s['id'])
    # cast into a piece: made with it
    for k, p in teile.items():
        if k not in out and GUSS.search(stoff(p)):
            _, lo, hi = formen[k]
            wirt = next((h for h, x in out.items() if x['art'] == 'fraesen' and all(formen[h][1][i] - 1 <= lo[i] and hi[i] <= formen[h][2][i] + 1 for i in range(3))), None)
            if wirt:
                out[k] = dict(out[wirt], wie='in %s gegossen' % teile[wirt].get('name'))
    # printed: the same shape lay on a plate; every thing on it is one part
    for f in sorted(dr, key=lambda f: -(f.get('t') or 0)):
        offen = [k for k in teile if k not in out and wege[k] == 'druck']
        if not offen:
            break
        for g in _teile_von(f['archiv']):
            k = min((k for k in offen if gleich(formen[k][0], g)), key=lambda k: abs(formen[k][0][0] - g[0]), default=None)
            if k:
                offen.remove(k)
                out[k] = dict(art='druck', name=f['name'], wie='', t=f.get('t') or 0, archiv=f['archiv'])
    for k in out:
        out[k]['mesh'] = teile[k]['mesh']
    return rid, out


def je_teil(pid):
    """what is known now; anything new is worked out beside it"""
    name = _name(pid)
    if not name:
        return {}
    d = _lies(pid)
    if pid not in _laeuft and time.time() - (_merk.get(('blick', pid)) or 0) > 45:
        _merk[('blick', pid)] = time.time()

        def los():
            with _lock:
                try:
                    st, dr = _dinge(name)
                    with P.database() as db:
                        rid = cad.rev(db, pid)[0]
                    if not (st or dr) or _lies(pid).get('marke') == _marke(rid, st, dr):
                        return
                    rid, teile = _rechne(pid, name, st, dr)
                    neu, f = {k: x['mesh'] for k, x in teile.items()} != {k: x['mesh'] for k, x in (_lies(pid).get('teile') or {}).items()}, _datei(pid)
                    f.parent.mkdir(parents=True, exist_ok=True)
                    t = f.with_suffix('.tmp')
                    t.write_text(json.dumps(dict(marke=_marke(rid, st, dr), teile=teile), ensure_ascii=False), encoding='utf-8')
                    t.replace(f)
                    print('gemacht: %s, %d von den Teilen gibt es schon: %s' % (name, len(teile), ', '.join('%s (%s)' % (k, x['name']) for k, x in teile.items())), flush=True)
                    if neu:          # (what was worked out for them, and what did not work, is out of date)
                        import werkstatt_selbst
                        werkstatt_selbst.vergiss(pid)
                except (OSError, ValueError, KeyError, LookupError, RuntimeError, TypeError) as e:
                    print('gemacht %s: %s: %s' % (name, type(e).__name__, str(e)[:200]), flush=True)
                finally:
                    _laeuft.discard(pid)
        _laeuft.add(pid)
        threading.Thread(target=los, name='gemacht', daemon=True).start()
    if not d.get('teile'):
        return {}
    with P.database() as db:          # (a part that has been changed since is to be made again)
        teile = (cad.rev(db, pid)[1] or {}).get('parts') or {}
    return {k: x for k, x in d['teile'].items() if (teile.get(k) or {}).get('mesh') == x['mesh']}


def note(pid):
    """for the agent: what is there, so that it is neither planned anew nor changed without need"""
    try:
        d = je_teil(pid)
        if not d:
            return ''
        with P.database() as db:
            teile = (cad.rev(db, pid)[1] or {}).get('parts') or {}
    except (OSError, ValueError, KeyError, LookupError) as e:
        print('gemacht note %s: %s' % (pid, str(e)[:160]), flush=True)
        return ''
    l = ['- %s (%s): %s%s, "%s"' % (teile[k].get('name') or k, k, 'milled' if x['art'] == 'fraesen' else 'printed', ', ' + re.sub(r'^in (.*) gegossen$', r'cast into \1', x['wie'].replace('4. Achse', 'all round on the 4th axis')) if x['wie'] else '', x['name']) for k, x in d.items() if k in teile]
    return ('\n\nTHESE PARTS EXIST ALREADY, they were made in the workshop:\n' + '\n'.join(l) + '\nDesign the rest to them. Leave their shape as it is unless the owner asks for a change, do not plan, slice or offer to make them again, and never '
            'call one of them impossible to make: a part that is too tall for the cutters from above is milled all round on the 4th axis here.\n')

"""vibeFab: what the design knows about a milled part besides its shape. For example, a lid may stay as it is while the agent draws it clamped in a printed holder on the real sacrificial board OP1, with squares of letters on it as laser parts. The milling plan need not ask for any of that.

  umfeld(db, pid, rid, doc, key) -> dict(
      selbst     the thing is there already and is only worked on: nothing is cut out of a board
      spannt     how it is clamped: {r: its rotation there, x, y: the front left corner around it from anchor 1, hoch: its underside over the board, platte: "OP1", halter, neben: what stands beside it, notizen}
      lagen      milled in several positions of one sheet (manufacturing.lagen: the sheet's components, in the order they are milled): see lagen(); for cam_lagen
      gravuren   the laser parts that lie on it: [{teil, name, seite: the side they are on, tri: their upper faces in the part's own frame}])
  marke(um)      a mark of all that, for "is this result still current?"
  wirt(...)      the part a laser part lies on"""
import hashlib
import json
import math
import re
import threading
import zlib

import cad_history as cad
import project_rules
import werkstatt_wege as W

DA = re.compile(r'\bvorhanden(?:e[nrsm]?)?\b', re.I)
BRETT = re.compile(r'\b(?:leimholz|brett|bohle|platte|leiste|rohling|zuschnitt|bestand|kantel|blech|tafel|streifen|stange|block|rest|w\d+)|blech(?:es|s)?\b', re.I)          # ("Eiche-Leimholz 20 mm (vorhanden)", "Messing, vorhandenes Blech 200 x 350 x 2 mm": the board is there, not the part)
ZELLE = 5.0          # mm: so finely what stands beside it is looked at
_merk, _netze, _lock = {}, {}, threading.RLock()


def _netz(db, h):
    """a mesh as the design keeps it: corners in the assembly's own frame"""
    with _lock:
        if h not in _netze:
            row = db.execute('SELECT payload FROM cad_asset WHERE hash=?', (h,)).fetchone()
            g = json.loads(zlib.decompress(row[0])) if row else dict(v=[], f=[])
            for alt in list(_netze)[:-40]:
                _netze.pop(alt, None)
            _netze[h] = (g['v'], g['f'])
        return _netze[h]


def _in(frame, v):
    """a point of the assembly in this frame"""
    d = [v[i] - frame[i][3] for i in range(3)]
    return [sum(frame[i][j] * d[i] for i in range(3)) for j in range(3)]


EINS = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]


def _kasten(p):
    return [min(q[i] for q in p) for i in range(3)], [max(q[i] for q in p) for i in range(3)]


def _rahmen(doc, keys):
    k = [q for q in keys if doc['parts'][q].get('tip')]
    r = cad.resolve(doc['parts'], k) if k else {}
    return {q: (r.get(q) or {}).get('frame') or EINS for q in keys}


def selbst(part):
    m = part.get('manufacturing') or {}
    t = str(m.get('material') or part.get('material') or '')
    return bool(DA.search(t)) and not BRETT.search(t) and not m.get('lagen')          # (what is cut out of a sheet in several positions is not there yet)


def _obere(v, f, frame, lo, hi):
    """the faces of a thin body that look away from the part it lies on, in that part's own frame (corner at 0) -> (triangles, axis, sign) or None. lo, hi: that part's box in its frame"""
    p = [_in(frame, q) for q in v]
    je = {}
    for a, b, c in f:
        A, B, C = p[a], p[b], p[c]
        u, w = [B[i] - A[i] for i in range(3)], [C[i] - A[i] for i in range(3)]
        n = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]]
        l = math.sqrt(sum(x * x for x in n))
        if l < 1e-9:
            continue
        k = max(range(3), key=lambda i: abs(n[i]))
        if abs(n[k]) / l > .99:
            je.setdefault((k, 1 if n[k] > 0 else -1), []).append((l / 2, (A, B, C)))
    best = None
    for (k, s), l in je.items():          # (its big faces: one lies on the part or in it, the other looks out)
        aussen = max(s * sum(q[k] for q in t) / 3 for _, t in l)
        if aussen < (hi[k] if s > 0 else -lo[k]) - .02:          # (looks into the part)
            continue
        t = [t for _, t in l if s * sum(q[k] for q in t) / 3 > aussen - .03]
        flaeche = sum(a for a, q in l if s * sum(r[k] for r in q) / 3 > aussen - .03)
        if best is None or flaeche > best[0]:
            best = (flaeche, t, k, s)
    return ([[[round(q[i] - lo[i], 4) for i in range(3)] for q in t] for t in best[1]], best[2], best[3]) if best else None


def _liegt_auf(a, b, luft=.6):
    """does the box a lie at or in the box b?"""
    return all(a[0][i] < b[1][i] + luft and a[1][i] > b[0][i] - luft for i in range(3)) and sum((a[0][i] + a[1][i]) / 2 > b[0][i] - luft and (a[0][i] + a[1][i]) / 2 < b[1][i] + luft for i in range(3)) == 3


def _wirte(db, doc):
    """{laser part: the milled or made part it lies on}"""
    parts = doc.get('parts') or {}
    laser = [k for k, p in parts.items() if p.get('mesh') and project_rules.role(p) == 'made' and W.weg(p)[0] == 'laser']
    if not laser:
        return {}
    box = lambda k: _kasten(_netz(db, parts[k]['mesh'])[0]) if _netz(db, parts[k]['mesh'])[0] else ([9e9] * 3, [-9e9] * 3)
    da = {k: box(k) for k, p in parts.items() if p.get('mesh') and project_rules.role(p) == 'made' and k not in laser}
    out = {}
    for k in laser:
        b = box(k)
        wo = [(math.prod(max(.1, q[1][i] - q[0][i]) for i in range(3)), w) for w, q in da.items() if _liegt_auf(b, q)]
        if wo:
            out[k] = min(wo)[1]          # (the smallest it can lie on: the lid, not the holder around it)
    return out


def wirt(db, pid, rid, doc, key):
    with _lock:
        k = (pid, rid, 'wirte')
        if k not in _merk:
            for alt in list(_merk)[:-300]:
                _merk.pop(alt, None)
            _merk[k] = _wirte(db, doc)
        return _merk[k].get(key)


def _platte(doc):
    """(component, piece of the stock) of the sacrificial board the design stands on"""
    import werkstatt_bestand as B
    for k, p in doc['parts'].items():
        m = re.search(r'\bOP\d+\b', str(p.get('name') or ''))
        if m and p.get('mesh') and project_rules.role(p) == 'reference':
            try:
                return k, B.finde(m[0])
            except LookupError:
                continue
    return None, None


def _spannt(db, doc, key, laser):
    parts = doc['parts']
    op, x = _platte(doc)
    if not op:
        return None
    import werkstatt_opferstueck as OP
    alle = [k for k, p in parts.items() if p.get('mesh') and k not in laser and k != op]
    F = _rahmen(doc, [*alle, op])
    bett = F[op]
    punkte = {k: [_in(bett, q) for q in _netz(db, parts[k]['mesh'])[0]] for k in alle}
    lo, hi = _kasten(punkte[key])
    ecke = x.get('ecke') or list(OP.ECKE)
    R = [[sum(bett[i][a] * F[key][i][b] for i in range(3)) for b in range(3)] for a in range(3)]          # (the part's axes as the mill sees them)
    neben, halter = [], None
    for k in alle:
        if k == key or not punkte[k]:
            continue
        a, b = _kasten(punkte[k])
        if a[0] > hi[0] + 60 or b[0] < lo[0] - 60 or a[1] > hi[1] + 60 or b[1] < lo[1] - 60 or b[2] < lo[2] - 1:
            continue
        if project_rules.role(parts[k]) == 'made' and (halter is None or (b[0] - a[0]) * (b[1] - a[1]) > halter[0]):
            halter = ((b[0] - a[0]) * (b[1] - a[1]), k)
        zellen, p = {}, punkte[k]
        for t in _netz(db, parts[k]['mesh'])[1]:
            z = max(p[i][2] for i in t) - hi[2]
            if z < -12:          # (so far under its top nothing of the mill comes)
                continue
            x0, x1, y0, y1 = (f(p[i][n] for i in t) - lo[n] for n in (0, 1) for f in (min, max))
            for i in range(int(x0 // ZELLE), int(x1 // ZELLE) + 1):
                for j in range(int(y0 // ZELLE), int(y1 // ZELLE) + 1):
                    zellen[i, j] = max(zellen.get((i, j), -99), z)
        neben += [dict(name=str(parts[k].get('name') or k), box=[i * ZELLE, j * ZELLE, (i + 1) * ZELLE, (j + 1) * ZELLE], hoch=round(z, 2)) for (i, j), z in sorted(zellen.items(), key=lambda q: -q[1])[:250]]
    notiz = lambda k: [str(n)[:300] for n in ((parts[k].get('manufacturing') or {}).get('notes') or [])[:7]]
    zahl = {}
    for k in alle:
        if project_rules.role(parts[k]) == 'bought':
            n = str((parts.get(parts[k].get('instanceOf')) or parts[k]).get('name') or k)
            zahl[n] = zahl.get(n, 0) + 1
    return dict(r=[[round(v, 9) for v in z] for z in R], x=round(lo[0] + ecke[0], 2), y=round(lo[1] + ecke[1], 2), hoch=round(lo[2] - float((x.get('form') or {}).get('h') or 0), 2), platte=x.get('nr') or 'OP', halter=str(parts[halter[1]].get('name')) if halter else '',
                neben=neben, notizen=dict(teil=notiz(key), halter=(notiz(halter[1]) if halter else []) + (['Dazu: ' + ', '.join('%d × %s' % (n, k) for k, n in zahl.items())[:300]] if zahl else [])))


def _platten(doc):
    """[(component, piece of the stock)] of every sacrificial board the design shows; one drawn twice stands for two positions"""
    import werkstatt_bestand as B
    out = []
    for k, p in doc['parts'].items():
        m = re.search(r'\bOP\d+\b', str(p.get('name') or ''))
        if m and p.get('mesh') and project_rules.role(p) == 'reference':
            try:
                out.append((k, B.finde(m[0])))
            except LookupError:
                continue
    return out


def lagen(db, doc, key):
    """how one sheet lies in each position its part is milled in. The design says it with components: the sheet as a reference part once per position, each on a sacrificial board (that may be drawn once per position too),
    the part inside one of them. -> {name, L, B, T, platte, l: [...]} as cam_lagen wants it, or {fehler: what is missing, in one sentence for whoever draws it}"""
    import werkstatt_opferstueck as OP
    parts, namen = doc['parts'], [str(k) for k in (doc['parts'][key].get('manufacturing') or {}).get('lagen') or []]
    nein = lambda t: dict(fehler=t)
    fehlt = [k for k in namen if not (parts.get(k) or {}).get('mesh')]
    if len(namen) < 2 or fehlt:
        return nein('Lagen: %s' % ('Das Bauteil %s gibt es im Entwurf nicht.' % fehlt[0] if fehlt else 'Es braucht mindestens zwei.'))
    platten = _platten(doc)
    if not platten:
        return nein('Lagen: Im Entwurf liegt keine Opferplatte (OP1 aus dem Bestand) unter dem Werkstück.')
    F = _rahmen(doc, [key, *namen, *(k for k, _ in platten)])
    punkte = lambda k, f: [_in(f, q) for q in _netz(db, parts[k]['mesh'])[0]]
    ab = lambda A, B: [[sum(A[i][a] * B[i][b] for i in range(3)) for b in range(3)] for a in range(3)]          # (the axes of B as A sees them)
    # each position: the board the sheet lies on, the sheet's box there
    l = []
    for n, k in enumerate(namen, 1):
        best = None
        for op, x in platten:
            lo, hi = _kasten(punkte(k, F[op]))
            u, v = _kasten(punkte(op, F[op]))
            f = max(0, min(hi[0], v[0]) - max(lo[0], u[0])) * max(0, min(hi[1], v[1]) - max(lo[1], u[1]))
            if f > 0 and (best is None or f > best[0]):
                best = (f, op, x, lo, hi, u, v)
        if not best:
            return nein('Lagen: In Lage %d liegt das Werkstück auf keiner Opferplatte.' % n)
        l.append(best)
    gr = [[h - t for t, h in zip(b[3], b[4])] for b in l]
    if any(abs(a - b) > .3 for g in gr[1:] for a, b in zip(g, gr[0])):
        return nein('Lagen: Das Werkstück ist nicht in jeder Lage dasselbe oder liegt schräg: %s.' % ' gegen '.join(W._mass(g) for g in gr))
    L, B, T = gr[0]
    # the part lies in one of them; there its place in the sheet is read off
    wo = None
    for n, (_, op, x, lo, hi, _, _) in enumerate(l):
        a, b = _kasten(punkte(key, F[op]))
        if all(a[i] > lo[i] - .5 and b[i] < hi[i] + .5 for i in range(3)):
            wo = (n, a, b)
            break
    if not wo:
        return nein('Lagen: Das Teil liegt in keiner der Lagen im Werkstück (%s mm). Leg es genau hinein.' % W._mass(gr[0]))
    n0, a, b = wo
    R0, S0 = ab(F[l[n0][1]], F[key]), ab(F[l[n0][1]], F[namen[n0]])
    out = []
    for n, (_, op, x, lo, hi, u, v) in enumerate(l):
        S = ab(F[op], F[namen[n]])
        D = [[sum(S[i][j] * S0[k][j] for j in range(3)) for k in range(3)] for i in range(3)]          # (from the position the part is drawn in to this one)
        gerade, kehrt = abs(D[0][0] - 1) + abs(D[1][1] - 1) + abs(D[2][2] - 1) < 1e-3, abs(D[0][0] + 1) + abs(D[1][1] + 1) + abs(D[2][2] - 1) < 1e-3
        if not gerade and not kehrt:
            return nein('Lagen: Von Lage zu Lage darf das Werkstück nur verschoben oder flach um 180° gedreht werden.')
        ecke, tx, ty = x.get('ecke') or list(OP.ECKE), a[0] - l[n0][3][0], a[1] - l[n0][3][1]
        if kehrt:
            tx, ty = L - (b[0] - l[n0][3][0]), B - (b[1] - l[n0][3][1])
        neben, drin = [], {key, *namen, *(k for k, _ in platten)}
        for k, p in parts.items():          # (what stands up beside or in it: screw heads, clamps. What lies flush in the sheet is another part of it)
            if k in drin or not p.get('mesh'):
                continue
            q0, q1 = _kasten(punkte(k, F[op]))
            if q0[0] > hi[0] + 60 or q1[0] < lo[0] - 60 or q0[1] > hi[1] + 60 or q1[1] < lo[1] - 60 or q1[2] < hi[2] - 12 or q0[2] > hi[2] + 60:
                continue
            if all(q0[i] > lo[i] - .5 and q1[i] < hi[i] + .5 for i in range(3)):
                continue
            neben.append(dict(name=str(p.get('name') or k), box=[round(q0[0] - lo[0], 2), round(q0[1] - lo[1], 2), round(q1[0] - lo[0], 2), round(q1[1] - lo[1], 2)], hoch=round(q1[2] - hi[2], 2)))
        t = OP._taster((lo[0] + ecke[0], lo[1] + ecke[1], L, B), False)
        if t and t['z'] == 'schlecht':
            return nein('Lagen: In Lage %d: Das Werkstück %s (hinten rechts, %d / %d mm ab Anker 1). Leg es weiter nach vorn oder nach links.' % (n + 1, 'liegt auf dem Werkzeugtaster' if t['text'].startswith('Berührt') else 'kommt dem Werkzeugtaster zu nah: ' + t['text'].split(',')[0].lower(), *OP.TASTER))
        r = [[sum(D[i][j] * R0[j][k] for j in range(3)) for k in range(3)] for i in range(3)]
        out.append(dict(x=round(lo[0] + ecke[0], 2), y=round(lo[1] + ecke[1], 2), r=[[round(v, 9) for v in z] for z in r], tx=round(tx, 3), ty=round(ty, 3), kehrt=kehrt, neben=neben[:60],
                        notizen=[str(t)[:300] for t in ((parts[namen[n]].get('manufacturing') or {}).get('notes') or [])[:6]]))
    if out[0]['kehrt']:          # (turned is meant against the first position)
        for q in out:
            q['kehrt'] = not q['kehrt']
    return dict(name=re.split(r'\s+(?:in|nach)\s+(?:Position|Lage)\b|\s*\(', str(parts[namen[0]].get('name') or 'Werkstück'), flags=re.I)[0].strip(), L=round(L, 3), B=round(B, 3), T=round(T, 3), platte=l[0][2].get('nr') or 'OP', l=out)


def umfeld(db, pid, rid, doc, key):
    k = (pid, rid, key, _ecken())
    with _lock:
        if k in _merk:
            return _merk[k]
    parts, auf = doc['parts'], [q for q in doc['parts'] if wirt(db, pid, rid, doc, q) == key]
    out = dict(selbst=selbst(parts[key]), spannt=None, gravuren=[])
    if auf:
        rahmen = _rahmen(doc, [key])[key]
        lo, hi = _kasten([_in(rahmen, q) for q in _netz(db, parts[key]['mesh'])[0]])
        for q in auf:
            o = _obere(*_netz(db, parts[q]['mesh']), rahmen, lo, hi)
            if o:
                out['gravuren'].append(dict(teil=q, name=re.sub(r'\s*\((?:laser|gravur)\w*\)\s*$', '', str(parts[q].get('name') or q), flags=re.I), seite='+-'[o[2] < 0] + 'XYZ'[o[1]], tri=o[0]))
    if out['selbst']:
        out['spannt'] = _spannt(db, doc, key, {q for q in parts if W.weg(parts[q])[0] == 'laser' and project_rules.role(parts[q]) == 'made'})
    if (parts[key].get('manufacturing') or {}).get('lagen'):
        out['lagen'] = lagen(db, doc, key)
    with _lock:
        for alt in list(_merk)[:-300]:
            _merk.pop(alt, None)
        _merk[k] = out
    return out


def _ecken():
    """where the sacrificial boards lie: measured anew, the place of what stands on them is another one"""
    import werkstatt_bestand as B
    return json.dumps([(x.get('nr'), x.get('ecke')) for x in B.liste('opferstueck')])


def marke(um):
    return hashlib.sha256(json.dumps(um, sort_keys=True).encode()).hexdigest()[:16] if um['selbst'] or um['gravuren'] or um.get('lagen') else ''

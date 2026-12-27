"""The sacrificial board lies somewhere else than when an order was planned. If it is screwed down anew, say 3.5 mm further to the front, with its pins, hours of milling a tile of a relief may stand before it. What that means hangs on how the board is held for each job, and on where the sacrificial board lay when its holes were bored. So for every job it is reckoned where the board really lies:

  held by nothing of it            where it was planned
  against its pins, at an edge     moved along with it, in the direction those pins hold
  on its pins, in its own holes    as far as the pins have moved, less what the holes are off in the board. Those were bored in a board that may have lain elsewhere itself; when it is turned over its long edge
                                   that cancels out from front to back and doubles from left to right. How it was turned (over the long edge, over the short one, round by 180 degrees) its holes tell themselves:
                                   only one way brings them onto the pins (OP._gedreht), and when two do the user is asked
  glued on, held by nothing        where it was planned, unless the sacrificial board was moved with the board still on it: the user is asked

  befund(m)        None: every job that is still to come hits its place · dict(weg, was, kommt, schieb, ...). was, the way out:
                     anpassen   the order moves with its board: what is said about each job changes, never a program (schieb). Every way is reckoned through once more before it is offered
                     platte     the mill would not reach everything: the user moves the sacrificial board back
                     frage      something only the user can know: where it lay when the holes were bored, which way round the board goes on, whether it is still glued to it
                     neu        nothing of that helps: the order has to be reckoned anew
  kurz(m)          the same for the order's page, in words
  lang(m)          a pin that stands out further than its hole in the board is deep: which, and the job that lets it further into the sacrificial board, when there is one
  nein(m, datei)   why this job must not start now, or ''. A job that has run already is reckoned as if it were still to come: run once more it would lie where the sacrificial board has it today
  tat('anpassen')  writes the new version of the order (the programs byte for byte as they were checked, only where they lie changes), and it goes to the mill · tat('lag') the user's answer to the question"""
import copy
import datetime
import hashlib
import json
import math
import os
import re
import shutil
import threading
import time

import brett_loecher as BL
import werkstatt_ablage as ABLAGE
import werkstatt_abschluss as AB
import werkstatt_fraese as F
import werkstatt_opferstueck as OP
import werkstatt_stelle as ST
import werkstatt_verlegen as VL

STEG = 1.0          # (mm) of wood that has to stay over a hole, and beside it
SPUR = .35          # (mm) less than that is no finding: nobody measures a board better
_lock = threading.RLock()
_lauf, _merk, _dabei, _geplant = {}, {}, set(), {}
_plus = lambda a, b, s=1: (a[0] + s * b[0], a[1] + s * b[1])
_weit = lambda a: math.hypot(*a)


def _datei(m, d):
    return F.V.NAS / 'CNC' / m['id'] / 'makera' / d


# ---------------------------------------------------------------- what a program does
def _punkte(p):
    """[(x, y, z)] of everything a program cuts, close enough that no way between two points is left out"""
    a = (None, None, None)
    for q in ST.bewegungen(p):
        if None not in q and (q[2] < -.05 or a[2] is not None and a[2] < -.05):
            n = 1 if None in a else int(math.hypot(q[0] - a[0], q[1] - a[1]) / 1.5) + 1
            for i in range(1, n + 1):
                yield q if n == 1 else tuple(a[k] + (q[k] - a[k]) * i / n for k in (0, 1, 2))
        a = q


def _reicht(p, versatz):
    """does the mill reach everything this program goes to, with its zero there?"""
    x0 = y0 = 1e9
    x1 = y1 = -1e9
    for x, y, _ in ST.bewegungen(p):
        if x is not None and y is not None:
            x0, x1, y0, y1 = min(x0, x), max(x1, x), min(y0, y), max(y1, y)
    return x1 < x0 or x0 + versatz[0] >= VL.BEREICH[0] and x1 + versatz[0] <= VL.BEREICH[1] and y0 + versatz[1] >= VL.BEREICH[2] and y1 + versatz[1] <= VL.BEREICH[3]


def _nur_loecher(p, l):
    """does this program do nothing but these holes?"""
    return p.is_file() and all(any(math.hypot(x - q['x'], y - q['y']) <= q['d'] / 2 + .3 for q in l) for x, y, _ in _punkte(p))


def _frei(m, jobs, bohrt, um):
    """is there wood where the holes would come? bohrt: {job: its holes}, um: {job: how far they move in the board, as it lies for that job}. '' or what is in the way"""
    dick = {int(b['t']): float(b.get('d') or 3.175) / 2 for b in m.get('bits') or [] if b.get('t') is not None}
    r = max(dick.values(), default=3.0)
    neu = []          # (in the board's millimetres as it lies for the first job)
    gleich = lambda b, u, v: (u if b['rahmen'][0] > 0 else b['stock'][0] - u, v if b['rahmen'][1] > 0 else b['stock'][1] - v)
    for b in (b for b in jobs if b['datei'] in bohrt):
        for q in bohrt[b['datei']]:
            u, v = q['x'] + um[b['datei']][0] - b['ecke'][0], q['y'] + um[b['datei']][1] - b['ecke'][1]
            if not (STEG + q['d'] / 2 < u < b['stock'][0] - STEG - q['d'] / 2 and STEG + q['d'] / 2 < v < b['stock'][1] - STEG - q['d'] / 2):
                return 'Ein Loch käme an den Rand des Bretts.'
            neu.append((*gleich(b, u, v), q['d'] / 2, q['tiefe'], b['S'], b['stock'][2]))
    for b in (b for b in jobs if b['datei'] not in bohrt and _datei(m, b['datei']).is_file()):
        for x, y, z in _punkte(_datei(m, b['datei'])):
            u, v = gleich(b, x - b['ecke'][0], y - b['ecke'][1])
            for a, c, h, t, S, T in neu:
                if math.hypot(u - a, v - c) < h + r + STEG and (S == b['S'] or t - z > T - STEG):
                    return '%s nimmt dort zu viel Holz weg.' % F.jobname(b['datei'], m.get('werkstueck'), m.get('projekt'))
    return ''


# ---------------------------------------------------------------- where the board lies
def _angaben():
    try:
        return dict(json.loads(ABLAGE.werkstatt('stifte_angaben.json').read_text(encoding='utf-8')))
    except (OSError, ValueError, TypeError):
        return {}


def _passt(m, x, e):
    """how well the order fits a sacrificial board whose corner lies at e: edges that touch its pins, pins that meet the holes. The place it was planned for fits best"""
    n, da = 0, dict(x, ecke=list(e), **OP._umgemessen(x, e))          # (holes bored since it was screwed on stand where the mill bored them, wherever it lay when this was planned)
    for o in OP.anlage(da, m['id']):
        n += sum(q['wo'] != 'im Brett' for q in o['stifte'])
    for _, l in OP._paare(m, da):
        n += sum(1 if _weit(q[1]) < SPUR else -1 for q in l)
    return n


def _plan(m, x):
    """where the corner of the sacrificial board was when this order was planned: one of the places it has lain at, or where its pins would meet the order's holes; None: it has nothing to do with its pins"""
    jetzt = tuple(x.get('ecke') or OP.ECKE)
    orte = [jetzt] + [tuple(q[1:3]) for q in OP.lagen(x)[::-1]]
    for _, l in OP._paare(m, x, True):          # (every way the board may have been turned, and the holes of every job by themselves)
        for k in dict.fromkeys((q[2], q[4]) for q in l):
            w = [q[1] for q in l if (q[2], q[4]) == k]
            d = [sum(v[i] for v in w) / len(w) for i in (0, 1)]
            if len(w) > 1 and all(math.hypot(v[0] - d[0], v[1] - d[1]) < .5 for v in w):
                orte.append((round(jetzt[0] - d[0], 2), round(jetzt[1] - d[1], 2)))
    wert = {o: _passt(m, x, o) for o in dict.fromkeys(orte)}
    best = max(wert.values(), default=0)
    return next((o for o in wert if wert[o] == best), None) if best > 0 else None


def wie_geplant(m, x):
    """The sacrificial board where it lay when this order was planned. Which of its pins a board goes against hangs on that alone: the user pushes the board against them wherever they stand. Looked for where the board is
    screwed on today they were not found, and the first job of a tile said nothing of A1 to A3 (the page must always say which stop pins / pin holes to use for aligning)."""
    try:
        d, wer = OP._einrichten(m['id']), (m['id'], x['id'])
        m = m if m.get('jobs') else next((q for q in OP._mappen() if q.get('id') == m['id']), m)
        key = hashlib.sha1(json.dumps([d, x.get('ge'), x.get('ecke'), x.get('form'), [[j.get('datei'), bool(j.get('ausstehend'))] for j in m.get('jobs') or []]], sort_keys=True).encode()).hexdigest()
        if _geplant.get(wer, (None,))[0] != key:
            g = (d.get('angepasst') or {}).get('platte') or []
            _geplant[wer] = (key, tuple(g) if len(g) == 2 else _plan(m, x))
        e = _geplant[wer][1]
    except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError) as f:
        print('wie geplant %s: %s: %s' % (m.get('id'), type(f).__name__, str(f)[:200]), flush=True)
        return x
    jetzt = x.get('ecke') or OP.ECKE
    return x if e is None or max(abs(e[i] - jetzt[i]) for i in (0, 1)) < .05 else dict(x, ecke=list(e), **OP._umgemessen(x, e))


def _kommt(m):
    """the jobs of an order that are still to come (not the ones the user has left out)"""
    return {d for d, x in F.R.lage(m)['jobs'].items() if x['z'] in F.R.OFFEN and not x.get('aus')}


def _aufbau(m, x, nochmal=''):
    """everything the reckoning needs about an order: dict(jobs=[{datei, S, ecke, versatz, stock, lief, plan: where the sacrificial board lay when its page was written, haelt: (left-right, front-back) held by its
    pins at an edge, auf: [(job that bored it, hole)] pins it stands on in its own holes}], weg: how far the sacrificial board has moved since then, plan: where it lay then), or None. nochmal: a job that has run and
    is to run once more"""
    g = OP._einrichten(m['id']).get('angepasst') or {}          # (this version was made for one place of the sacrificial board: what had run before it is as it is, the rest follows from there)
    jetzt = tuple(x.get('ecke') or OP.ECKE)
    e = tuple(g['platte']) if len(g.get('platte') or []) == 2 else _plan(m, x)
    if e is None:          # (nothing of it touches a pin. But was the sacrificial board moved between two of its jobs, with the board still glued on?)
        if len(OP.lagen(x)) < 2 or not any((j.get('gefraest') or {}).get('zeit') for j in m.get('jobs') or []):
            return None
        e = jetzt
    lief = {j.get('datei'): F.R._sek(F.R._iso((j.get('gefraest') or {}).get('zeit'))) for j in m.get('jobs') or [] if (j.get('gefraest') or {}).get('zeit')}
    lief.pop(nochmal, None)
    bl, seite, _ = OP._lagen(m)
    # (a page that could not move along with the others still speaks of the place before)
    alt = {b['datei']: tuple(g['alt'][b['datei']]) for b in bl if len((g.get('alt') or {}).get(b['datei']) or []) == 2}
    je = {b['datei']: alt.get(b['datei'], e) for b in bl}
    paare, steckt, haelt_, ang = {}, set(), {}, _angaben()
    for ort in dict.fromkeys(je.values()):
        da = dict(x, ecke=list(ort))
        meine = {d for d in je if je[d] == ort}
        steckt |= {d for o in OP.anlage(da, m['id']) if any(q['wo'] == 'im Brett' for q in o['stifte']) for d in o['dateien']} & meine
        haelt_.update({b['datei']: OP.haelt(da, b) for b in bl if b['datei'] in meine})
        for o, l in OP._paare(m, da):
            l = [q for q in l if _weit(q[1]) < 1]          # (where it was planned every pin stands in its hole)
            wie = {}          # {job that bored: (which way round, the other way its holes fit as well)}
            for _, _, d, _, w in l:
                auch = o['auch'].get(d)
                sagt = ang.get('%s|%s|dreh' % (m['id'], o['dateien'][0])) if auch else None
                wie[d] = (sagt, None) if sagt and sagt in (w, auch) else (w, auch)
            for d in o['dateien']:
                if d in meine:
                    paare[d] = [(q[2], q[3], OP.WENDUNG[wie[q[2]][0]]) for q in l], {b: v for b, v in wie.items() if v[1]}, o['dateien'][0]
    jobs = []
    for b in sorted(bl, key=lambda b: F.folge(b['datei'])):
        auf, auch, erster = paare.get(b['datei']) or ([], {}, b['datei'])
        # (it stands on pins, and no job of this order has bored the holes: they are in the board where its page says, so it moves along with the pins)
        # (and on two pins or more the ones at its edge are out: what held it for the side before would stand under it now)
        haelt = (False, False) if len(auf) > 1 else haelt_[b['datei']] if auf or b['datei'] not in steckt else (True, True)
        v = next((q for q in jobs[::-1] if q['S'] == seite(b) and max(abs(q['ecke'][i] + q['versatz'][i] - b['ecke'][i] - b['versatz'][i]) for i in (0, 1)) < .05), None) if jobs and not auf else None
        jobs.append(dict(datei=b['datei'], S=seite(b), ecke=b['ecke'], versatz=b['versatz'], stock=b['stock'], lief=lief.get(b['datei']), plan=je[b['datei']], auf=auf, auch=auch, erster=erster, haelt=haelt, davor=v['datei'] if v and v is jobs[-1] else ''))
    # a job that is reckoned only after a measurement has an empty page until then: it lies like the next one on the same side
    leer = {j.get('datei') for j in m.get('jobs') or [] if j.get('ausstehend')} & {b['datei'] for b in bl if not b['halten']}
    for i in range(len(jobs) - 1, -1, -1):
        if jobs[i]['datei'] in leer:
            n = next((q for q in jobs[i + 1:] if q['S'] == jobs[i]['S']), None)
            jobs[i].update({k: n[k] for k in ('auf', 'auch', 'erster', 'haelt')}) if n else jobs[i].update(auf=[], auch={}, haelt=(False, False))
    kommt, rahmen = _kommt(m), {}
    for j in jobs:
        j['kommt'] = not j['lief'] and (j['datei'] in kommt or j['datei'] == nochmal)
        r = next(((rahmen[b], w) for b, _, w in j['auf'] if b in rahmen), None)          # (how the board lies for this job, against how it lay for the first)
        j['rahmen'] = rahmen[j['datei']] = (r[0][0] * r[1][0], r[0][1] * r[1][1]) if r else (1, 1 if j['S'] == jobs[0]['S'] else -1)
    ort = je.get(nochmal, e)
    return dict(jobs=jobs, plan=e, ab=g.get('t') or 0, weg=(round(jetzt[0] - ort[0], 2), round(jetzt[1] - ort[1], 2)), jetzt=jetzt)


def _liegt(m, x, a, s=None, platte=None):
    """-> dict(wo={job: how far its board lies beside the place its page says, None: nobody can tell}, klemmt={job: by how much it cannot sit where all that holds it wants it}, frage={job: what the user has to say first}).
    s: {job: how far its path is moved}; platte: where the sacrificial board lies for what is still to come (else now)"""
    s, wo, klemmt, frage, ang = s or {}, {}, {}, {}, _angaben()
    je = {j['datei']: j for j in a['jobs']}

    def lag(j):          # where the sacrificial board was for this job
        if not j['lief']:
            return platte or a['jetzt']
        w = ang.get('%s|%s|%d' % (m['id'], j['datei'], j['lief']))
        return j['plan'] if w == 'plan' or j['lief'] < a['ab'] else a['jetzt'] if w == 'jetzt' else OP.lage_am(x, j['lief'])
    for j in a['jobs']:
        d, e = j['datei'], lag(j)
        weg = _plus(e, j['plan'], -1) if e else None
        if weg is None:
            frage[d] = dict(art='lag', datei=d, key='%s|%s|%d' % (m['id'], d, j['lief']))
        if j['auf']:
            l = []
            for b, _, w in j['auf']:
                if wo.get(b) is None or weg is None:
                    frage.setdefault(d, frage.get(b))
                    l = None
                    break
                q = _plus(s.get(b) or (0, 0), wo[b], -1)          # (how far that hole is off in the board, as it lay when it was bored; turned round, its directions change ends)
                l.append(_plus(weg, (w[0] * q[0], w[1] * q[1]), -1))
                if b in j['auch'] and _weit(_plus((w[0] * q[0], w[1] * q[1]), [c * v for c, v in zip(OP.WENDUNG[j['auch'][b][1]], q)], -1)) > SPUR:
                    frage[d] = dict(art='dreh', datei=d, key='%s|%s|dreh' % (m['id'], j['erster']), von=b, wege=list(j['auch'][b]))
                    l = None
                    break
            wo[d] = tuple(sum(q[i] for q in l) / len(l) for i in (0, 1)) if l else None
            if l:          # (the pins are one piece with the sacrificial board; and where the board lies against others at its edge too, it cannot be in two places)
                aus = max([_weit(_plus(q, wo[d], -1)) for q in l] + [abs(wo[d][i] - weg[i]) for i in (0, 1) if j['haelt'][i]])
                if aus > SPUR:
                    klemmt[d] = aus
            continue
        if not any(j['haelt']):
            wo[d] = (0.0, 0.0)
        else:
            wo[d] = tuple(weg[i] if j['haelt'][i] else 0.0 for i in (0, 1)) if weg else None
        # what lies there glued on since a job before: was the sacrificial board moved in between, with it still on?
        v = je.get(j['davor'])
        if v and v['lief'] and not j['lief'] and weg and wo[d] is not None and wo.get(v['datei']) is not None:
            alt = OP.lage_am(x, v['lief']) if v['lief'] < a['ab'] else lag(v)          # (its page may have been written anew since; where the sacrificial board was then, stays)
            um = _plus(e, alt, -1) if alt else (0, 0)
            if any(abs(um[i]) > SPUR and not j['haelt'][i] for i in (0, 1)):
                key = '%s|%s|%d|klebt|%.1f|%.1f' % (m['id'], v['datei'], v['lief'], *um)
                if ang.get(key) == 'ja':
                    wo[d] = _plus(wo[v['datei']], um)
                elif ang.get(key) != 'nein':
                    frage[d], wo[d] = dict(art='klebt', datei=v['datei'], key=key, um=um), None
        elif v and not v['lief'] and not j['lief'] and not any(j['haelt']) and v['datei'] in wo and not v['auf']:          # (it goes on lying as it lies for the job before)
            wo[d] = wo[v['datei']]
            if wo[d] is None:
                frage.setdefault(d, frage.get(v['datei']))
    return dict(wo=wo, klemmt=klemmt, frage=frage)


# ---------------------------------------------------------------- the finding and the way out
def befund(m, warte=True, nochmal=''):
    """warte=False: the way out takes some seconds the first time (every program of the order is read); until it is known was is ''. nochmal: with this job, that has run already, as if it were still to come"""
    x = OP.aktiv()
    if not x or str(m.get('id')).startswith('hand/') or m.get('archiviert'):
        return None
    d = _opfer(m, x, nochmal) if OP.versteckt(m) else _daneben(m, x, nochmal)
    if not d:
        return None
    if d.get('messen'):
        return dict(d, was='messen', schieb={}, nein='')
    k = json.dumps([m['id'], nochmal, F.R.stempel(m), d['weg'], x.get('ecke'), sorted(_angaben().items()), [(j.get('datei'), (j.get('gefraest') or {}).get('zeit')) for j in m.get('jobs') or []]], sort_keys=True)
    if k in _merk:
        return _merk[k]
    if not warte:
        with _lock:
            if k not in _dabei:
                _dabei.add(k)
                threading.Thread(target=lambda: _rechne(k, m, x, d), daemon=True, name='stifte-weg').start()
        return dict(d, was='', schieb={}, nein='')
    return _rechne(k, m, x, d)


def _daneben(m, x, nochmal=''):
    """-> None, or dict(weg, a: the reckoning, liegt, kommt: {job still to come: how far it would come out beside its place}, frage: the job nobody can tell about)"""
    if any(b['platte'] for b in OP.blaetter(m['id'])):          # (it bores its pin holes in the piece itself, for the place it lies at)
        return None
    a = _aufbau(m, x, nochmal)
    if a and OP.lage_alt(x):          # (unscrewed, and nobody has measured since where it lies: whatever hangs on its old pins waits for that. But the user is not stopped in the middle of an order that has begun on them since)
        import werkstatt_tiefe
        an = [j for j in a['jobs'] if j['auf'] or any(j['haelt'])]
        l = [j['datei'] for j in an if j['kommt']]
        if l and not any(j['lief'] and j['lief'] > werkstatt_tiefe.ab() for j in an):
            return dict(weg=(0.0, 0.0), a=a, kommt={d: (0.0, 0.0) for d in l}, frage=None, messen=True)
        return None
    if not a or _weit(a['weg']) < SPUR and len(OP.lagen(x)) < 2:
        return None
    l = _liegt(m, x, a)
    wo, offen = l['wo'], [j['datei'] for j in a['jobs'] if j['kommt']]
    f = next((l['frage'][d] for d in offen if wo[d] is None and l['frage'].get(d)), None)
    if f:
        return dict(weg=a['weg'], a=a, liegt=wo, kommt={}, frage=dict(f, sperrt=[d for d in offen if wo[d] is None and (l['frage'].get(d) or {}).get('key') == f['key']]))
    kommt = {d: wo[d] for d in offen if wo[d] is not None and (_weit(wo[d]) > SPUR or d in l['klemmt'])}
    return dict(weg=a['weg'], a=a, liegt=wo, kommt=kommt, klemmt={d: v for d, v in l['klemmt'].items() if d in kommt}, frage=None, nochmal=nochmal) if kommt else None


def _opfer(m, x, nochmal=''):
    """an order that works on the piece itself says where its corner lay when it was planned"""
    f = x.get('form') or {}
    offen = _kommt(m) | ({nochmal} if nochmal else set())
    l = [b for b in OP.blaetter(m['id']) if b['datei'] in offen and abs(b['stock'][0] - (f.get('l') or 0)) < 1.5 and abs(b['stock'][1] - (f.get('b') or 0)) < 1.5]
    if l and OP.lage_alt(x):
        return dict(weg=(0.0, 0.0), opfer=True, a=dict(jobs=[]), kommt={b['datei']: (0.0, 0.0) for b in l}, frage=None, messen=True)
    d = {(round(x['ecke'][0] - b['ecke'][0] - b['versatz'][0], 1), round(x['ecke'][1] - b['ecke'][1] - b['versatz'][1], 1)) for b in l} if x.get('ecke') else set()
    if len(d) != 1 or not SPUR < _weit(next(iter(d))) < 25:
        return None
    return dict(weg=next(iter(d)), opfer=True, a=dict(jobs=[dict(b, S='A', lief=None, kommt=True, auf=[], haelt=(True, True)) for b in l]), kommt={b['datei']: next(iter(d)) for b in l}, frage=None)


def _rechne(k, m, x, d):
    """kept in zwischen/stifte too: to find the way every program of the order is read, and that is the same again after every start of the server"""
    stand = []
    for j in d['a']['jobs']:
        try:
            s = _datei(m, j['datei']).stat()
            stand.append([j['datei'], s.st_size, s.st_mtime_ns, j['kommt']])
        except OSError:
            stand.append([j['datei'], 0, 0, j['kommt']])
    f = ABLAGE.zwischen('stifte', hashlib.sha1((k + json.dumps([6, stand, d['kommt'], d['frage'], d.get('nochmal') or '', x.get('form'), x.get('lagen')], sort_keys=True, default=str)).encode()).hexdigest()[:24] + '.json')
    try:
        try:
            w = json.loads(f.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            w = _weg(m, x, d)
            try:
                f.parent.mkdir(parents=True, exist_ok=True)
                f.write_text(json.dumps(w), encoding='utf-8')
            except OSError:
                pass
        b = dict(d, **w)
        if len(_merk) > 40:
            _merk.clear()
        _merk[k] = b
        return b
    finally:
        _dabei.discard(k)


def _erreicht(m, jobs, s):
    return all(_reicht(_datei(m, j['datei']), _plus(j['versatz'], s[j['datei']])) for j in jobs if j['datei'] in s and _datei(m, j['datei']).is_file())


def _weg(m, x, d):
    """the way out with the least to change. schieb: {job: (how far its board lies elsewhere, how far its path moves)}"""
    if d['frage']:
        return dict(was='frage', schieb={}, nein='')
    a = d['a']
    offen = [j for j in a['jobs'] if j['kommt']]
    zu_weit = 'Die Fräse kommt sonst nicht mehr überall hin.'
    if d.get('opfer'):
        s = {j['datei']: d['weg'] for j in offen}
        return dict(was='anpassen', schieb={q: (v, v) for q, v in s.items()}, nein='') if _erreicht(m, offen, s) else dict(was='platte', schieb={}, nein=zu_weit)
    bohrt, nein = {}, zu_weit
    for j in a['jobs']:
        for b, q, _ in j['auf']:
            if q not in bohrt.setdefault(b, []):
                bohrt[b].append(q)
    # what is reckoned only when something has been measured writes its own page then, for the place it was planned for: it cannot move along
    fest = {j.get('datei') for j in m.get('jobs') or [] if j.get('ausstehend')}

    def ganz():
        """everything still to come moves along with its board: in the board it is all exactly as it was planned"""
        s = {}
        for j in offen:
            s[j['datei']] = _liegt(m, x, a, s)['wo'][j['datei']]
        return s

    def loecher():
        """the holes are bored so that the board lies on the pins where it was planned: whatever stands on them stays as it is"""
        s = {}
        for j in offen:
            q = j['datei']
            s[q] = _liegt(m, x, a, s)['wo'][q]
            w = next((w for o in a['jobs'] for b, _, w in o['auf'] if b == q), None)
            if w and s[q] is not None:
                s[q] = _plus(s[q], (w[0] * a['weg'][0], w[1] * a['weg'][1]))
        return s

    for weg in (loecher,) if any(j['auf'] and j['datei'] in fest for j in offen) else (ganz, loecher):
        s = weg()
        # once more from the front: does everything that is still to come hit its place now?
        l = _liegt(m, x, a, s) if None not in s.values() else dict(wo={}, klemmt={})
        wo = l['wo']
        if any(wo.get(j['datei']) is None or j['datei'] in l['klemmt'] or _weit(_plus(s[j['datei']], wo[j['datei']], -1)) > .1 for j in offen if j['datei'] not in bohrt) or any(_weit(s[q]) > .05 for q in fest & set(s)) or any(
                j['datei'] in l['klemmt'] for j in offen):
            nein = 'So käme es an anderer Stelle daneben.'
            continue
        if not _erreicht(m, offen, s):
            nein = zu_weit
            continue
        um = {q: _plus(s[q], wo[q], -1) for q in bohrt if q in s}
        if any(_weit(v) > .05 for v in um.values()):
            if not all(_nur_loecher(_datei(m, q), bohrt[q]) for q in um):
                nein = 'Der Job, der die Löcher bohrt, macht noch mehr.'
                continue
            nein = _frei(m, a['jobs'], {q: bohrt[q] for q in um}, um)
            if nein:
                continue
        schieb = {q: (wo[q], v) for q, v in s.items() if _weit(v) > .05 or _weit(wo[q]) > .05}
        # what has run already moves along too, so that it still fits when run once more. What the mill would not reach there keeps its old page, and the page remembers for which place that is
        alt = {}
        for j in (j for j in a['jobs'] if not j['kommt']):
            n = _aufbau(m, x, j['datei'])
            l = _liegt(m, x, n, s) if n else dict(wo={}, klemmt={})
            v = l['wo'].get(j['datei'])
            if v is None or j['datei'] in l['klemmt'] or not _datei(m, j['datei']).is_file() or not _erreicht(m, [j], {j['datei']: v}):
                alt[j['datei']] = list(j['plan'])
            elif _weit(v) > .05:
                schieb[j['datei']] = (v, v)
        return dict(was='anpassen', schieb=schieb, alt=alt, nein='')
    def trifft(l, j):
        return l['wo'][j['datei']] is not None and _weit(l['wo'][j['datei']]) < SPUR and j['datei'] not in l['klemmt']
    l = _liegt(m, x, a, platte=a['plan'])
    if _weit(a['weg']) > SPUR and all(trifft(l, j) for j in offen):
        return dict(was='platte', schieb={}, nein=nein)
    # only the job to be run once more lies beside its place: the sacrificial board back to where that one was planned for. (What has been moved along since is moved along again then, with a tap)
    j = next((j for j in offen if j['datei'] == d.get('nochmal')), None)
    if j and list(d['kommt']) == [j['datei']] and j.get('plan'):
        jetzt = x.get('ecke') or OP.ECKE
        weg = (round(jetzt[0] - j['plan'][0], 2), round(jetzt[1] - j['plan'][1], 2))
        if _weit(weg) > SPUR and trifft(_liegt(m, x, a, platte=tuple(j['plan'])), j):
            return dict(was='platte', schieb={}, nein=nein, weg=weg)
    return dict(was='neu', schieb={}, nein=nein)


# ---------------------------------------------------------------- in words
WIE = dict(gleich='So herum wie vorher', gedreht='Um 180° gedreht', lang='Über die lange Kante gewendet', kurz='Über die kurze Kante gewendet')


def _mm(v):
    return ('%.1f' % abs(v)).replace('.', ',').replace(',0', '')


def _wort(weg, um=False):
    """(0, -3.5) -> '3,5 mm nach vorn'"""
    x, y = (-v if um else v for v in weg)
    return ' und '.join('%s mm nach %s' % (_mm(v), w[0] if v > 0 else w[1]) for v, w in ((x, ('rechts', 'links')), (y, ('hinten', 'vorn'))) if abs(v) >= .3)


def _zeig(mid):
    j = _lauf.get(mid)
    return dict({k: j.get(k) for k in ('z', 'schritt', 'fehler')}, seit=round((j.get('ende') or time.time()) - j['t'])) if j and (j['z'] == 'laeuft' or time.time() - (j.get('ende') or 0) < 600) else None


def _namen(m, dateien):
    l = [F.voll(j, m) for j in m.get('jobs') or [] if j.get('datei') in dateien]
    return OP._und(l) if len(l) < 3 else '%s und %d weitere' % (l[0], len(l) - 1)


def kurz(m, warte=False, nochmal=''):
    b, l = befund(m, warte, nochmal), _zeig(m['id'])
    if not b:
        return dict(lauf=l) if l and l['z'] == 'laeuft' else None
    x = OP.aktiv() or {}
    name = x.get('nr') or 'die Opferplatte'
    satz = '%s liegt %s als geplant.' % (name[:1].upper() + name[1:], _wort(b['weg']).replace(' nach ', ' weiter ')) if _weit(b['weg']) >= .3 else '%s lag zwischendurch woanders.' % (name[:1].upper() + name[1:])
    out = dict(rechnet=not b['was'], was=b['was'], platte=x.get('id') or '', lauf=l, sperrt=list(b['schieb'] or b['kommt']))
    if b['was'] == 'messen':
        return dict(out, titel='Miss erst, wo %s liegt' % name, text='Sie war abgeschraubt. Stell den Laserpunkt auf eines ihrer Stiftlöcher, dann weiß vibeFab, ob Brett und Stifte noch passen.')
    if b['frage']:
        f = b['frage']
        wer = _namen(m, [f['datei']])
        titel, text, antworten = {
            'lag': ('Lag %s schon so, als %s gefräst wurde?' % (name, wer), 'Davon hängt ab, ob das Brett noch richtig auf den Stiften sitzt.', [['jetzt', 'Ja'], ['plan', 'Nein']]),
            'klebt': ('Klebt das Brett seit %s noch auf %s?' % (wer, name), 'Dann ist es mitgewandert: %s liegt seitdem %s.' % (name, _wort(f.get('um') or (0, 0)).replace(' nach ', ' weiter ')), [['ja', 'Ja'], ['nein', 'Nein, ich lege es neu auf']]),
            'dreh': ('Wie legst Du das Brett für %s auf?' % wer, 'Seine Löcher passen auf zwei Arten auf die Stifte.', [[w, WIE[w]] for w in f.get('wege') or []])}[f['art']]
        return dict(out, titel=titel, text=text if f['art'] == 'klebt' else satz + ' ' + text, frage=dict(datei=f['datei'], art=f['art'], antworten=antworten), sperrt=f['sperrt'])
    bohrt = {q for j in b['a']['jobs'] for q, _, _ in j['auf']}
    neben = [q for q in b['kommt'] if q not in bohrt] or list(b['kommt'])
    eng = b.get('klemmt') or {}
    titel = '%s %s %s mm daneben' % (_namen(m, neben), 'käme' if len(neben) == 1 else 'kämen', _mm(max(_weit(b['kommt'][q]) for q in neben))) if not eng else 'Bei %s passt das Brett nicht auf die Stifte' % _namen(m, list(eng))
    je = {j['datei']: j for j in b['a']['jobs']}
    if not b.get('opfer'):
        an, auf = any(any(je[q]['haelt']) for q in b['kommt']), [q for q in b['kommt'] if je[q]['auf']]
        satz += ' Dein Brett liegt an ihren Stiften an und wandert mit.' if an else ''
        satz += ' Als die Löcher ins Brett kamen, lag sie noch woanders.' if auf and any(je[q]['lief'] for o in auf for q, _, _ in je[o]['auf']) else ''
        satz += ' Was auf den Stiften steckt, passt.' if an and not auf and any(j['auf'] and j['kommt'] for j in b['a']['jobs']) else ''
    satz += {'platte': ' Schraub %s los, schieb sie %s und miss ihre Lage neu.' % (name, _wort(b['weg'], True)), 'neu': ' Verschieben hilft hier nicht. Plan das Teil im Projekt neu, dann liegt es richtig.'}.get(b['was'], '')
    return dict(out, titel=titel, text=satz, **({'mit': len([q for q in b['schieb'] if not je[q]['kommt']])} if b['schieb'] and not b.get('opfer') else {}))


def _macht_tiefer(p):
    """an open job that bores this pin's hole deeper: dict(mappe, datei, name) or None"""
    for m in OP._mappen():
        if not OP.versteckt(m) or str(m.get('id')).startswith('hand/'):
            continue
        for b in OP.blaetter(m['id']):
            j = next((j for j in m.get('jobs') or [] if j.get('datei') == b['datei']), {})
            if (j.get('gefraest') or {}).get('zeit') or not _datei(m, b['datei']).is_file():
                continue
            if any(math.hypot(q['x'] - p['x'], q['y'] - p['y']) < 6 and q['tiefe'] > p['tiefe'] + .3 for q in OP._gebohrt(m, b)):          # (it may have to be moved along itself first: its page says so)
                return dict(mappe=m['id'], datei=b['datei'], name=F.voll(j, m), erst=bool(nein(m, b['datei'])))          # (erst: its order has to be moved along first, that button is on the order's page)
    return None


def lang(m):
    if OP.versteckt(m):
        return None
    lief = {j.get('datei') for j in m.get('jobs') or [] if (j.get('gefraest') or {}).get('zeit')}
    l = [p for p in OP.stiftlaengen(m) if not lief & set(p['auf'])]          # (it lies on them already: then the user has seen to it)
    if not l:
        return None
    x, p = OP.aktiv() or {}, l[0]
    wo = x.get('nr') or 'der Opferplatte'
    return dict(titel='%s %s zu weit heraus' % (OP._und([q['name'] for q in l]), 'ragt' if len(l) == 1 else 'ragen'), sperrt=list(dict.fromkeys(d for q in l for d in q['auf'])), job=_macht_tiefer(p),
                text='Er steht %s mm aus %s heraus, im Brett ist nur für %s mm Platz. Fräs sein Loch tiefer, solange kein Brett aufliegt.' % (_mm(p['ragt']), wo, _mm(p['loch'])))


def nein(m, datei):
    g, k = lang(m), kurz(m, True, _nochmal(m, datei))
    if k and k['was'] == 'messen' and datei in k['sperrt']:          # (first where it lies: the hole that has to be deeper is bored by that too)
        return k['titel'] + '.'
    if g and datei in g['sperrt']:
        return '%s. %s' % (g['titel'], g['text'])
    if not k or datei not in (k.get('sperrt') or []):
        return ''
    return k['titel'] + ('.' if k['was'] == 'anpassen' else ' Sag es auf der Seite des Auftrags.' if k['was'] == 'frage' and not _nochmal(m, datei) else '' if k['was'] == 'frage' else '. ' + k['text'])


def _nochmal(m, datei):
    """the job itself when it has run already, else ''"""
    return datei if any(j.get('datei') == datei and (j.get('gefraest') or {}).get('zeit') for j in m.get('jobs') or []) else ''


def sperre(m, datei):
    """what stands against this start, for the page "Starten": {titel, text, hilfe: the buttons that mend it right there}, or None. (nein() says the same in one sentence, for whoever has no buttons)"""
    g, k = lang(m), kurz(m, True, _nochmal(m, datei))
    if g and datei in g['sperrt'] and not (k and k['was'] == 'messen' and datei in k['sperrt']):
        return dict(titel=g['titel'], text=g['text'], hilfe=[dict(was='job', text=g['job']['name'], mappe=g['job']['mappe'], datei=g['job']['datei'], erst=g['job']['erst'])] if g['job'] else [])
    return dict(titel=k['titel'], text=k['text'], hilfe=hilfe(m, datei)) if k and datei in (k.get('sperrt') or []) else None


def beim_start(mid):
    """what the page "Starten" says while the order is being adapted: the user stays there, and as soon as it is done the job can start. ({text, klein} or None, why it went wrong or '')"""
    j = _zeig(mid) or {}
    return dict(text='Passt den Auftrag an', klein=j['schritt']) if j.get('z') == 'laeuft' else None, j.get('fehler') or '' if j.get('z') == 'fehler' else ''


def hilfe(m, datei):
    """what mends it right where the start stopped: the buttons beside nein()"""
    k = kurz(m, True, _nochmal(m, datei))
    if not k or datei not in (k.get('sperrt') or []):
        return []
    if k['was'] == 'anpassen':
        return [dict(was='anpassen', text='Auftrag anpassen')]
    if k['was'] in ('platte', 'messen'):
        return [dict(was='lage', text='Lage messen', platte=k['platte'])]
    return [dict(was='lag', text=t, wort=w, frage=k['frage']['datei']) for w, t in k['frage']['antworten']] if k['was'] == 'frage' else []


# ---------------------------------------------------------------- the new version
def verschiebe(d, b, von=''):
    """einrichten.json for the way out b['schieb']: {job: (b, p)}: its board lies b beside the place the page says, its path moves by p. Whatever is said against the job's zero goes on being said about the same place
    of the board: its corner, where the height is touched off, the points of a height map"""
    d, schieb = copy.deepcopy(d), b['schieb']
    x = OP.aktiv() or {}
    d['angepasst'] = dict(weg=list(b['weg']), platte=list(x.get('ecke') or OP.ECKE), t=round(time.time()), wann=datetime.date.today().strftime('%d.%m.%Y'), von=von, **({'alt': b['alt']} if b.get('alt') else {}))
    oben = {k: v for k, v in d.items() if k in ('stock_ecke', 'origin', 'antaststelle')}
    for name, (brett, bahn) in schieb.items():
        e = d['dateien'][name]
        b = e.get('blatt') if isinstance(e.get('blatt'), dict) else e
        voll = dict(oben, **b)
        o = str(voll.get('origin') or 'Anchor 1, Versatz X 0 / Y 0')
        q = VL.VERSATZ.search(o)
        if _weit(bahn) > .001:
            vx, vy = (float(q[2].replace(',', '.')), float(q[4].replace(',', '.'))) if q else (0.0, 0.0)
            neu = 'X %s / Y %s' % (VL._zahl(vx + bahn[0]), VL._zahl(vy + bahn[1]))
            b['origin'] = re.sub(r'\s*\(.*\)\s*$', '', o[:q.start()]) + 'Versatz ' + neu if q else 'Anchor 1, Versatz ' + neu
        r = _plus(brett, bahn, -1)
        if _weit(r) < .001:
            continue
        b['stock_ecke'] = [round(float(v) + r[i], 3) for i, v in enumerate((voll.get('stock_ecke') or [0, 0])[:2])]
        if len(voll.get('antaststelle') or []) == 2:
            b['antaststelle'] = [round(float(v) + r[i], 2) for i, v in enumerate(voll['antaststelle'])]
            if len(b.get('z_probe_versatz') or []) == 2:
                b['z_probe_versatz'] = [round(float(v) + r[i], 3) for i, v in enumerate(b['z_probe_versatz'])]
        z = b.get('z_bezug')
        if isinstance(z, dict) and z.get('punkte'):
            z['punkte'] = [[round(float(p[0]) + r[0], 2), round(float(p[1]) + r[1], 2), *p[2:]] for p in z['punkte']]
    return d


def _machen(m, b, j):
    mid = m['id']
    alt = F.V.NAS / BL.weg(m)
    neu, _ = VL._naechster(alt)
    heute = datetime.date.today().strftime('%d.%m.%Y')
    d = json.loads((alt / 'einrichten.json').read_text(encoding='utf-8'))
    d = AB.luecken(alt, verschiebe(d, b, alt.name))
    satz = 'Die Opferplatte liegt jetzt %s als geplant. Mitgewandert: %s' % (_wort(b['weg']).replace(' nach ', ' weiter '), _namen(m, list(b['schieb'])))
    neu.mkdir(parents=True)
    try:
        for f in alt.iterdir():
            if f.is_dir():
                shutil.copytree(f, neu / f.name)
            elif f.name not in ('VERALTET.md', 'einrichten.json'):
                shutil.copyfile(f, neu / f.name)
        (neu / 'einrichten.json').write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
        e = neu / 'EINRICHTEN.md'
        if e.is_file():
            z = e.read_text(encoding='utf-8').splitlines()
            i = next((i for i, x in enumerate(z) if x.startswith('# ')), -1)
            z[i + 1:i + 1] = ['', '> **Angepasst am %s in vibeFab:** %s. Die Programme sind dieselben.' % (heute, satz), '']
            e.write_text('\n'.join(z) + '\n', encoding='utf-8')
        j['schritt'] = 'Prüft alle Regeln'
        r = AB.bereit(neu)
    except Exception:
        shutil.rmtree(neu, ignore_errors=True)
        raise
    if r['fehlt']:
        shutil.rmtree(neu, ignore_errors=True)
        raise ValueError('So geht es nicht: ' + AB.knapp(r['fehlt'][0]))
    (alt / 'VERALTET.md').write_text('Gilt nicht mehr: vibeFab hat den Auftrag am %s angepasst. %s. Es gilt `%s`.\n' % (heute, satz, neu.name), encoding='utf-8')
    F._vergiss('/api/mappen')
    j['schritt'] = 'Kopiert auf die Fräse'
    AB.laden(mid)          # (what is on the card already stays there, it is the same file; the rest comes at night, as always)


def tat(was, d):
    m = VL._mappe(str(d.get('mappe') or ''))
    mid = m['id']
    nochmal = _nochmal(m, str(d.get('job') or ''))          # (out of the start of a job that has run already)
    b = befund(m, True, nochmal)
    if was == 'lag':
        f = kurz(m, True, nochmal) if b and b['was'] == 'frage' else None
        if not f or d.get('datei') != f['frage']['datei'] or d.get('wort') not in [w for w, _ in f['frage']['antworten']]:
            raise ValueError('Das wird gerade nicht gefragt.')
        a = dict(list(_angaben().items())[-200:], **{b['frage']['key']: d['wort']})
        z = ABLAGE.werkstatt('stifte_angaben.json')
        z.parent.mkdir(parents=True, exist_ok=True)
        n = z.with_suffix('.tmp')
        n.write_text(json.dumps(a, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(n, z)
        return dict(stifte=kurz(m))
    if was != 'anpassen':
        raise ValueError('Das gibt es hier nicht.')
    if VL._dran(mid):
        raise ValueError('An diesem Auftrag wird gerade gefräst.')
    if not b:
        raise ValueError('Die Stifte passen schon.')
    if b['was'] != 'anpassen':
        raise ValueError(kurz(m, True, nochmal)['text'])
    if not BL.weg(m):
        raise ValueError('Der Ordner dieses Auftrags ist nicht zu finden.')
    with _lock:
        if (_lauf.get(mid) or {}).get('z') == 'laeuft':
            raise ValueError('Das passiert gerade schon.')
        j = _lauf[mid] = dict(z='laeuft', schritt='Fängt an', t=time.time())

    def los():
        import werkstatt_rechenbuch as RB
        try:
            with RB.mit('Auftrag anpassen', _wort(b['weg']), m.get('titel') or ''):
                _machen(m, b, j)
            j.update(z='fertig', schritt='', ende=time.time())
        except Exception as e:
            print('stifte %s: %s: %s' % (mid, type(e).__name__, str(e)[:500]), flush=True)
            j.update(z='fehler', fehler=str(e)[:260] if isinstance(e, (ValueError, RuntimeError)) else 'Das ging nicht. Es bleibt alles, wie es war.', ende=time.time())
    threading.Thread(target=los, daemon=True, name='stifte').start()
    return dict(stifte=_zeig(mid))

"""vibeFab: the moving parts of
a project, which the owner drags in the 3D view (🖐, vibe-bewegung.js).

A JOINT turns (dreh, degrees) or slides (schieb, mm) a set of components along an axis in the assembly frame; the parts placed on them
(placement parent) follow, and so do the joints that ride on it ("auf": the tablet's tilt on the swinging arc). A COUPLING ties one joint
to another by a factor: spur gears -z1/z2, a belt or an internal gear +z1/z2, a rack pi*m*z/360 mm per degree, a lead screw pitch/360.
Each joint is driven by at most one coupling and there are no loops, so a coupled train is one movement: drag any member, the rest follow.
The view stops a movement at a joint's end stop and where a part would run into another (parts in mesh, coupled, may touch).

Saved per project (bewegung.json: werkstatt_ablage) for the revision the agent made it on; it carries over to later revisions while its
parts exist. Without one, the CAD's own operating adjustments (slides and pivots with stations) are offered the same way."""
import json
import math
import os
import re
from pathlib import Path

import cad_history as cad
import projects as P
import werkstatt_ablage as ABLAGE

ID = re.compile(r'^[a-z][a-z0-9_-]{0,39}$')
ARTEN = ('zahnrad', 'zahnstange', 'riemen', 'spindel', 'hebel')


def _pfad(pid):
    return ABLAGE.projekt(pid, 'bewegung.json')


def _zahl(v, was, grenze=1e5):
    if type(v) not in (int, float) or not math.isfinite(v) or abs(v) > grenze:
        raise ValueError('%s: a finite number please.' % was)
    return float(v)


def _vektor(v, was):
    if not isinstance(v, list) or len(v) != 3:
        raise ValueError('%s: three numbers [x, y, z].' % was)
    return [_zahl(x, was) for x in v]


def pruefen(req, parts):
    """the owner-facing motion from the agent's JSON, checked against this revision's components"""
    gel, kop = req.get('gelenke'), req.get('kopplungen') or []
    if not isinstance(gel, list) or not 1 <= len(gel) <= 16 or not isinstance(kop, list) or len(kop) > 16:
        raise ValueError('Send "gelenke": 1 to 16 joints and "kopplungen": up to 16 couplings.')
    out, seen = [], {}
    for g in gel:
        if not isinstance(g, dict) or set(g) - {'id', 'name', 'art', 'teile', 'achse', 'punkt', 'min', 'max', 'start', 'auf'}:
            raise ValueError('A joint has id, name, art, teile, achse, punkt, min, max, start, auf.')
        key = g.get('id')
        if not isinstance(key, str) or not ID.fullmatch(key) or key in seen:
            raise ValueError('Each joint needs its own short id (a-z, 0-9, - or _).')
        if g.get('art') not in ('dreh', 'schieb'):
            raise ValueError('Joint %s: art is "dreh" (turns, degrees) or "schieb" (slides, mm).' % key)
        teile = g.get('teile')
        if not isinstance(teile, list) or not teile or len(teile) > 200 or any(not isinstance(t, str) or t not in parts for t in teile):
            raise ValueError('Joint %s: "teile" lists component ids of this revision (%s …).' % (key, ', '.join(sorted(parts)[:8])))
        achse = _vektor(g.get('achse'), 'Joint %s: achse' % key)
        n = math.sqrt(sum(x * x for x in achse))
        if n < 1e-9:
            raise ValueError('Joint %s: the axis needs a direction.' % key)
        res = dict(id=key, name=str(g.get('name') or key).strip()[:60] or key, art=g['art'], teile=list(dict.fromkeys(teile)),
                   achse=[x / n for x in achse], start=_zahl(g.get('start', 0), 'Joint %s: start' % key))
        if g['art'] == 'dreh':
            res['punkt'] = _vektor(g.get('punkt'), 'Joint %s: punkt (a point on the axis)' % key)
        for k in ('min', 'max'):
            res[k] = None if g.get(k) is None else _zahl(g[k], 'Joint %s: %s' % (key, k))
        if g['art'] == 'schieb' and (res['min'] is None or res['max'] is None):
            raise ValueError('Joint %s: a slide needs min and max (mm).' % key)
        if res['min'] is not None and res['max'] is not None and not res['min'] <= res['start'] <= res['max']:
            raise ValueError('Joint %s: start (the CAD as built) must lie between min and max.' % key)
        if g.get('auf') is not None:
            res['auf'] = g['auf']
        out.append(res)
        seen[key] = res
    for g in out:
        a = g.get('auf')
        if a is not None and (a not in seen or a == g['id']):
            raise ValueError('Joint %s: "auf" names another joint.' % g['id'])
        weg, k = set(), g['id']
        while k is not None:
            if k in weg:
                raise ValueError('Joint %s: "auf" goes round in a circle.' % g['id'])
            weg.add(k)
            k = seen[k].get('auf')
    kops, getrieben = [], set()
    for c in kop:
        if not isinstance(c, dict) or set(c) - {'von', 'nach', 'faktor', 'art'}:
            raise ValueError('A coupling has von, nach, faktor, art.')
        if c.get('von') not in seen or c.get('nach') not in seen or c['von'] == c['nach']:
            raise ValueError('A coupling ties two different joints by their ids.')
        if c['nach'] in getrieben:
            raise ValueError('Joint %s is driven twice: each joint by one coupling at most.' % c['nach'])
        f = _zahl(c.get('faktor'), 'Coupling %s -> %s: faktor' % (c['von'], c['nach']), 1e4)
        if abs(f) < 1e-6:
            raise ValueError('Coupling %s -> %s: the factor cannot be 0.' % (c['von'], c['nach']))
        if c.get('art') is not None and c['art'] not in ARTEN:
            raise ValueError('Coupling art: one of %s.' % ', '.join(ARTEN))
        getrieben.add(c['nach'])
        kops.append(dict(von=c['von'], nach=c['nach'], faktor=f, art=c.get('art') or ''))
    nach = {c['nach']: c['von'] for c in kops}
    for k in seen:
        weg = set()
        while k in nach:
            if k in weg:
                raise ValueError('The couplings go round in a loop.')
            weg.add(k)
            k = nach[k]
    return dict(gelenke=out, kopplungen=kops)


def _kinder(parts):
    kids = {}
    for k, p in parts.items():
        par = (p.get('placement') or {}).get('parent')
        if par:
            kids.setdefault(par, []).append(k)
    return kids


def _aus_einstellungen(doc):
    """the CAD's own operating adjustments (slides and pivots with stations), offered as joints"""
    out = []
    for a in doc.get('adjustments') or []:
        g = dict(id=a['id'], name=a.get('label') or a['id'], art='dreh' if a['kind'] == 'pivot' else 'schieb', teile=list(a['roots']),
                 achse=list(a['axis']), start=a['reference'], min=a['stations'][0], max=a['stations'][-1])
        if a['kind'] == 'pivot':
            g['punkt'] = list(a['pivot'])
        out.append(g)
    return dict(gelenke=out, kopplungen=[], quelle='einstellungen') if out else None


def laden(db, pid, rev=None):
    """{rev, gelenke: [... + alle: every component it moves], kopplungen, quelle} for this revision (default the newest)"""
    rid, doc = cad.rev(db, pid, rev)
    parts = doc.get('parts') or {}
    data = None
    if _pfad(pid).is_file():
        try:
            data = json.loads(_pfad(pid).read_text())
        except ValueError:
            data = None
    if data:
        gel = [g for g in data['gelenke'] if any(t in parts for t in g['teile'])]
        for g in gel:
            g['teile'] = [t for t in g['teile'] if t in parts]
        ids = {g['id'] for g in gel}
        for g in gel:
            if g.get('auf') not in ids:
                g.pop('auf', None)
        data = dict(gelenke=gel, kopplungen=[c for c in data['kopplungen'] if c['von'] in ids and c['nach'] in ids], quelle='agent',
                    gespeichert=data.get('rev'))
    if not data or not data['gelenke']:
        data = _aus_einstellungen(doc) or dict(gelenke=[], kopplungen=[], quelle='')
    kids = _kinder(parts)
    by = {g['id']: g for g in data['gelenke']}
    for g in data['gelenke']:
        mit, stapel = set(), list(g['teile'])
        for h in data['gelenke']:          # the joints riding on it (and on those) move with it
            k = h.get('auf')
            while k is not None:
                if k == g['id']:
                    stapel.extend(h['teile'])
                    break
                k = by[k].get('auf') if k in by else None
        while stapel:
            k = stapel.pop()
            if k in mit or k not in parts:
                continue
            mit.add(k)
            stapel.extend(kids.get(k, []))
        g['alle'] = sorted(mit)
    data['rev'] = rid
    data['kabel'] = kabel(parts)
    return data


BIEGSAM = re.compile(r'kabel|cable|wire|draht|litze|leitung|schlauch', re.I)


def kabel(parts):
    """the project's cables: a component named like a cable whose first
    feature is a sweep along a path. Its centre line (assembly mm), diameter and smallest bend radius; the view bends it along (vibe-kabel.js)."""
    out = []
    for k, p in parts.items():
        f = (p.get('features') or [{}])[0]
        pfad = f.get('path')
        if not BIEGSAM.search(k + ' ' + str(p.get('name') or '')) or f.get('type') != 'sweep' or not isinstance(pfad, list) or len(pfad) < 2:
            continue
        place = p.get('placement') or {}
        if place.get('parent') or (place.get('rotation') and any(place['rotation'])):
            continue          # (placed on another part or turned: not yet)
        o = place.get('origin') or [0, 0, 0]
        args = f.get('args') or {}
        out.append(dict(teil=k, pfad=[[float(q[i]) + float(o[i]) for i in range(3)] for q in pfad if isinstance(q, list) and len(q) == 3],
                        d=float(args.get('diameter') or 4), biegeradius=float(args.get('bendRadius') or 0)))
    return out


def speichern(db, pid, req):
    rid, doc = cad.rev(db, pid)
    if not rid:
        raise ValueError('Save the CAD first: the joints name its components.')
    data = pruefen(req, doc.get('parts') or {})
    data['rev'] = rid
    _pfad(pid).parent.mkdir(parents=True, exist_ok=True)
    tmp = _pfad(pid).with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    os.replace(tmp, _pfad(pid))
    return laden(db, pid)


BESCHREIBUNG = (
    'Moving parts the owner drags with the mouse or a finger in the 3D view (Bewegen): joints and the couplings between them. Give '
    'every product with moving parts (hinges, sliders, turntables, arms, gear trains, racks, belts, lead screws) its motion here, right '
    'after the CAD revision that has them. {"zeigen": true} shows what is saved. {"gelenke": [...], "kopplungen": [...]} replaces it '
    '(it carries over to later revisions while the parts exist; send it again when parts or axes change). '
    'A joint: {"id": "teller", "name": "Drehteller" (German, plain), "art": "dreh" (turns, degrees) or "schieb" (slides, mm), '
    '"teile": [component ids that move; parts placed on them by placement parent follow by themselves], "achse": [x, y, z] (direction '
    'in the assembly frame), "punkt": [x, y, z] (a point on the axis; dreh only), "start": its value in the CAD as built (default 0), '
    '"min"/"max": the end stops in the same units (null = endless, dreh only), "auf": "<joint id>" when its axis rides on another '
    'joint (a tilt on a swinging arm)}. A coupling: {"von": "motor", "nach": "teller", "faktor": f, "art": "zahnrad"|"zahnstange"|'
    '"riemen"|"spindel"|"hebel"}: "nach" moves f times as far as "von". Spur gears f = -z_von/z_nach (they turn opposite ways); an '
    'internal gear or a belt +z_von/z_nach; a rack pi*m*z/360 mm per degree; a lead screw pitch/360 mm per degree. One coupling per '
    'driven joint, no loops. The view stops at the end stops and where a part would run into another; coupled parts may touch. '
    'So: model each moving part as its own component, gears with a real involute tooth profile at their real centre distance '
    'm*(z1+z2)/2 plus backlash, and leave the clearance a moving part needs.')


def tools(pid, ProjectTool, tracked, output):
    async def bewegung(args):
        req = json.loads(args['json'])
        if not isinstance(req, dict):
            raise ValueError('Send a JSON object.')
        with P.database() as db:
            if req.get('zeigen') or 'gelenke' not in req:
                return output(laden(db, pid))
            data = speichern(db, pid, req)
        return output(dict(gespeichert=True, rev=data['rev'], gelenke=[dict(id=g['id'], name=g['name'], bewegt=len(g['alle']))
                                                                         for g in data['gelenke']], kopplungen=len(data['kopplungen']),
                           hinweis='Der Besitzer zieht sie mit "Bewegen" in der 3D-Ansicht.'))
    return [ProjectTool('bewegung', BESCHREIBUNG, {'json': str}, bewegung)]

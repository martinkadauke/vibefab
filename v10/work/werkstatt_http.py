"""/p/<project>/vibe/...: the owner's own tools on a project page.

  render, render/<job>/<image>, bildprompt   werkstatt_render (Blender, the image prompt from the project)
  plan, plan/bauen, plan/auswahl             werkstatt_plan (🧭 the project thought through, versions, the user's answers kept, build the model from it)
  einkauf, einkauf/haken, …/fertig, …/vorrat, …/hab, …/sagen, …/anpassen     werkstatt_einkauf (🛒 what is missing with real offers; is the whole thing for sale?)
  fertigen, fertigen/fraesen, .../mappen, .../laden, .../nochmal     werkstatt_wege (🏭 which machine makes which part, what exists already, the jobs on the mill)
  slicer, slicer/...                         werkstatt_slicer (🖨 the bed, slicing on the compute server, the layers)
  cam, cam/...                               werkstatt_cam (the milling plan of a part: steps, paths, vibemill's checker; nothing goes to the mill)
  rund, rund/...                             werkstatt_rund (the same all round, on the 4th axis)
  konzept, konzept/cad, fertigung            werkstatt_konzept (💡 prompt versions in seconds, 📐 build the CAD, 🏭 production order)
  tragen                                     werkstatt_tragen (does every part hold what it carries)
  skizze                                     werkstatt_skizze (the rough shape while there is no model yet)
  regler                                     werkstatt_regler (🎚 sliders for what just changed)
  edit/topo, edit/op, edit/frage, diktat     werkstatt_edit (the 3D editor)
  bewegung                                   werkstatt_bewegung (🖐 joints and gear couplings, dragged in the 3D view)
  platine..., kelvin                          werkstatt_platine (PCBs with Kelvin: view, hand moves, switch; Kelvin updates)
project_http has checked the device and, for a POST, the project token."""
import re
from urllib.parse import parse_qs, urlparse


def _json(h):
    n = int(h.headers.get('Content-Length') or 0)
    if not 0 < n <= 400000:
        raise ValueError('Invalid request size.')
    data = h._json_body()
    if not isinstance(data, dict):
        raise ValueError('Expected a JSON object.')
    return data


def route(h, db, pid, sub, post):
    q = parse_qs(urlparse(h.path).query)
    if sub in ('plan', 'plan/bauen', 'plan/auswahl'):
        import werkstatt_plan
        return werkstatt_plan.http(h, db, pid, sub, post, _json(h) if post else None)
    if sub in ('einkauf', 'einkauf/haken', 'einkauf/fertig', 'einkauf/vorrat', 'einkauf/hab', 'einkauf/sagen', 'einkauf/anpassen'):
        import werkstatt_einkauf
        return werkstatt_einkauf.http(h, db, pid, sub, post, _json(h) if post else None, q)
    if sub in ('fertigen', 'fertigen/fraesen', 'fertigen/mappen', 'fertigen/laden', 'fertigen/nochmal'):
        import werkstatt_wege
        return werkstatt_wege.http(h, db, pid, sub, post, _json(h) if post else None)
    if sub == 'slicer' or sub.startswith('slicer/'):
        import werkstatt_slicer
        return werkstatt_slicer.http(h, db, pid, sub, post, _json(h) if post else None, q)
    if sub == 'cam' or sub.startswith('cam/'):
        import werkstatt_cam
        return werkstatt_cam.http(h, db, pid, sub, post, _json(h) if post else None, q)
    if sub == 'rund' or sub.startswith('rund/'):
        import werkstatt_rund
        return werkstatt_rund.http(h, db, pid, sub, post, _json(h) if post else None, q)
    if sub in ('konzept', 'konzept/cad', 'fertigung'):
        import werkstatt_konzept as K
        if sub == 'konzept' and not post:
            return h._send(200, K.state(pid))
        if not post:
            return h._send(405, {'error': 'Method unavailable.'})
        req = _json(h)
        if sub == 'konzept/cad':
            return h._send(202, K.to_cad(db, pid, bool(req.get('render')), req.get('text'), req.get('wunsch'), req.get('dateien') if isinstance(req.get('dateien'), list) else None))
        if sub == 'fertigung':
            return h._send(202, K.production(db, pid, req.get('hinweis') or ''))
        if req.get('neu'):
            return h._send(200, K.reset(pid))
        if req.get('version'):
            return h._send(200, K.pick(pid, req['version']))
        return h._send(200, K.wish(pid, req.get('wunsch'), req.get('text'), req.get('dateien') if isinstance(req.get('dateien'), list) else None, bool(req.get('nachziehen'))))
    if sub == 'tragen':          # does it hold (werkstatt_tragen)
        import werkstatt_tragen
        return werkstatt_tragen.http(h, db, pid, post, _json(h) if post else None, parse_qs(urlparse(h.path).query))
    if sub == 'skizze' and not post:          # something to see at once (werkstatt_skizze)
        import werkstatt_skizze
        q = parse_qs(urlparse(h.path).query)
        z = lambda k: int(re.sub(r'\D', '', (q.get(k) or ['0'])[0]) or 0)
        return h._send(200, dict(skizze=werkstatt_skizze.stand(pid, z('ab'), z('nr'))))
    if sub == 'teil' and post:          # one printed part, straight from the user's words (werkstatt_teil)
        import werkstatt_teil
        req = _json(h)
        if req.get('projekt'):
            return h._send(200, werkstatt_teil.als_projekt(pid))
        d = werkstatt_teil.los(db, pid, req.get('text') or '')
        import werkstatt_plan
        werkstatt_plan._skizziere(pid, req.get('text') or '')
        return h._send(202, d)
    if sub == 'regler':
        import werkstatt_edit
        import werkstatt_regler
        if post:
            return h._send(200, werkstatt_regler.save(db, pid, _json(h), werkstatt_edit.actor()))
        return h._send(200, werkstatt_regler.sliders(db, pid, q.get('teil', [''])[0] or None))
    if sub == 'edit/topo' and not post:
        import werkstatt_edit
        rev = q.get('rev', [None])[0]
        return h._send(200, werkstatt_edit.topo(db, pid, q.get('part', [''])[0], int(rev) if rev and rev.isdigit() else None))
    if sub == 'edit/op' and post:
        import werkstatt_edit
        return h._send(201, werkstatt_edit.op(db, pid, _json(h)))
    if sub == 'handgriff' and not post:
        import werkstatt_handgriff
        return h._send(200, werkstatt_handgriff.stand(db, pid, q.get('teil', [])))
    if sub in ('handgriff', 'handgriff/sagen') and post:          # whole parts taken in the hand: moved, turned, bigger, another colour (werkstatt_handgriff)
        import werkstatt_handgriff
        return h._send(201, (werkstatt_handgriff.tun if sub == 'handgriff' else werkstatt_handgriff.sagen)(db, pid, _json(h)))
    if sub == 'edit/frage' and post:
        import werkstatt_edit
        return h._send(202, werkstatt_edit.frage(db, pid, _json(h)))
    if sub == 'diktat/live' and post:          # the words while the user is still speaking
        import werkstatt_diktat
        return h._send(200, werkstatt_diktat.live(h))
    if sub == 'diktat' and post:
        import werkstatt_edit
        n = int(h.headers.get('Content-Length') or 0)
        if not 0 < n <= 15 * 1024 * 1024:
            raise ValueError('Aufnahme leer oder zu lang.')
        return h._send(200, werkstatt_edit.diktat(h.rfile.read(n)))
    if sub == 'kontext' and post:          # links and attached files of a new project as notes (werkstatt_kontext)
        import werkstatt_kontext
        req = _json(h)
        return h._send(200, werkstatt_kontext.lesen(db, pid, req.get('links') or []))
    if sub == 'bewegung':          # the moving parts, dragged in the 3D view (werkstatt_bewegung, vibe-bewegung.js)
        import werkstatt_bewegung
        if post:
            return h._send(200, werkstatt_bewegung.speichern(db, pid, _json(h)))
        rev = q.get('rev', [None])[0]
        return h._send(200, werkstatt_bewegung.laden(db, pid, int(rev) if rev and rev.isdigit() else None))
    if sub.startswith('platine') or sub == 'kelvin':
        import werkstatt_platine
        return werkstatt_platine.http(h, db, pid, sub, post, _json(h) if post else None)
    import werkstatt_render
    return werkstatt_render.http(h, pid, sub, post, _json(h) if post else None)

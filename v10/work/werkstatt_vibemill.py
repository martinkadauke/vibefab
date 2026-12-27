"""vibeFab: the owner's Makera Carvera Air through vibemill, as a tool of the project agent.

vibemill (the deterministic CAM and machine controller, VIBEMILL_URL) makes every milled part: its analysis of the six
sides, its CAM (flat end mills with wood values only), its checker, and the job folder it hands in with `vibemill bereit`. This tool
only carries the part there and fills in the order (Auftrag). It never writes G-code and never talks to the machine: uploading to the
Carvera and starting a job stay with the owner in vibemill.

  send      the component's solid as a binary STL in its own frame -> POST /api/cam (vibemill starts its analysis)
  status    GET /api/cam/<id>: analysis (each side up with its undercut), the order, the result and its checks
  compute   the order -> POST /api/cam/<id>/rechnen (runs on the compute server)
  hand_in   a checked result -> POST /api/cam/<id>/abgeben: job folder Projects/<project>/fraesen/<part>-vN, then `vibemill bereit`
  list      the owner's bits (all owned, and which vibemill's own CAM uses), the material profiles, this project's hand-overs
  jobs      this project's job folders in vibemill: every job with its bit, minutes and whether it ran
  rules     vibemill's rule book, searched: what the mill, bits and materials taught

Every hand-over is written down (werkstatt_ablage: projects/vibefab/<id>/uebergaben/<part>/): the STL that went and uebergabe.json
(component, revision, vibemill id, the order, the job folder)."""
import datetime
import json
import os
import re
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

import cad_history as cad
import print_beds
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_drucker as DR
import werkstatt_einrichtung as E

NAS = ABLAGE.NAS
MODES = ('ausschneiden', 'relief')
HOLDS = ('stege', 'haut')
QUALITIES = ('schnell', 'normal', 'fein')
SIDES = ('+Z', '-Z', '+X', '-X', '+Y', '-Y')
ROLES = ('schruppen', 'schlichten', 'freischneiden')

DESCRIPTION = (
    'Make a part on the owner\'s Makera Carvera Air through vibemill (the owner\'s deterministic CAM: it writes and checks the G-code, '
    'never you). One JSON object, one action:\n'
    '{"list": true}: the bits he owns (count, diameter d, flute length l; cam: vibemill\'s own CAM uses it for wood), the material '
    'profiles, and this project\'s hand-overs. Read it before you give a milled part inner corners, slots or deep pockets: a corner is '
    'never tighter than a bit he owns, a pocket never deeper than its flutes.\n'
    '{"rules": "<German words, e.g. Alu Taschen>"}: his rule book on milling (what broke, what works); read it before a decision it may cover.\n'
    '{"jobs": true}: this project\'s job folders in vibemill, each job with its bit, minutes and whether it ran already.\n'
    '{"send": {"component": "<key>", "revision": <int, optional: the newest>, "note": "<optional>"}}: the component\'s solid goes to vibemill '
    'as STL; vibemill analyses all six sides (undercuts). Answers the vibemill id and the link for the owner.\n'
    '{"status": "<vibemill id>"}: the analysis (each side up: undercut share, height), the order, the result with its checks.\n'
    '{"compute": {"id": "<vibemill id>", "side": "+Z|-Z|+X|-X|+Y|-Y (the side up; the analysis proposes one)", "material": "holz|tropenholz", '
    '"materialName": "<e.g. Eiche, optional>", "stock": {"L": mm, "B": mm, "T_min": mm, "T_max": mm optional}, '
    '"mode": "ausschneiden|relief", "hold": "stege|haut", "quality": "schnell|normal|fein", '
    '"bits": {"schruppen": "<bit id>", "schlichten": "<optional>", "freischneiden": "<optional>"}, "position": {"x": mm, "y": mm} optional}: '
    'vibemill computes (a minute or more); then read status.\n'
    '{"hand_in": "<vibemill id>"}: a result whose checks passed becomes a job folder of this project and vibemill marks it ready. '
    'The owner clamps the stock and starts it in vibemill; you never upload or start anything.\n'
    'Wood only (vibemill has wood values for its flat end mills only). Stock: the board the owner has (ask him its size if you do not '
    'know it); the part must fit with the clamping margin vibemill checks. Metal parts: tell the owner, a milling session makes them.')


# ---------------------------------------------------------------- vibemill over HTTP
def _call(method, path, body=None, content_type='application/json', timeout=60, tries=3):
    """vibemill's JSON answer. A read answered 500 is asked again (vibemill rewrites projekt.json while it computes, see _upload)"""
    if not dienst():
        raise RuntimeError('There is no mill set up here (settings, mill). Tell the owner.')
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode('utf-8')
    request = urllib.request.Request(dienst() + path, data=data, method=method,
                                     headers={'Content-Type': content_type} if data is not None else {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode('utf-8') or 'null')
    except urllib.error.HTTPError as error:
        if error.code == 500 and method == 'GET' and tries > 1:
            time.sleep(1)
            return _call(method, path, body, content_type, timeout, tries - 1)
        try:
            detail = json.loads(error.read().decode('utf-8')).get('detail')
        except (ValueError, AttributeError):
            detail = None
        raise ValueError('vibemill refused (%d): %s' % (error.code, detail or error.reason))
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise RuntimeError('vibemill is not reachable at %s (%s). Tell the owner; do not retry in a loop.' % (dienst(), error))


def _upload(filename, payload):
    """POST /api/cam -> vibemill's project. vibemill can answer 500 although it made the project and started its analysis:
    starten() reads projekt.json while its analysis thread rewrites it (write_text, not atomic). Then the newest project with this
    file name made in the last two minutes is the one."""
    edge = uuid.uuid4().hex
    body = (('--%s\r\nContent-Disposition: form-data; name="modell"; filename="%s"\r\nContent-Type: model/stl\r\n\r\n'
             % (edge, filename)).encode('utf-8') + payload + ('\r\n--%s--\r\n' % edge).encode('ascii'))
    before = datetime.datetime.now() - datetime.timedelta(seconds=5)
    try:
        return _call('POST', '/api/cam', body, 'multipart/form-data; boundary=' + edge, timeout=120)
    except ValueError as error:
        if '(500)' not in str(error):
            raise
        for _ in range(5):
            made = [p for p in (_call('GET', '/api/cam').get('projekte') or []) if p.get('datei') == filename]
            made = [p for p in made if datetime.datetime.fromisoformat(p.get('angelegt') or '2000-01-01') >= before]
            if made:
                return max(made, key=lambda p: p.get('angelegt'))
            time.sleep(1)
        raise


def link(vid):
    return '%s/#/cam/%s' % (dienst(), vid)


# ---------------------------------------------------------------- the part as STL
def part_stl(db, pid, component, revision=None):
    """(revision, part name, binary STL bytes, size [x, y, z] mm) of a made component, in its own frame, lowest corner at 0"""
    rid, doc = cad.rev(db, pid, revision)
    part = (doc.get('parts') or {}).get(component)
    if not part:
        raise ValueError('No component %r in revision %d. Read the design for the component keys.' % (component, rid))
    if not part.get('mesh'):
        raise ValueError('Component %r has no solid in revision %d.' % (component, rid))
    import project_rules
    if project_rules.role(part) in ('reference', 'bought'):
        raise ValueError('Component %r is a %s part: only made parts are milled.' % (component, project_rules.role(part)))
    frame = cad.resolve(doc['parts'], [component])[component]['frame'] if part.get('tip') else None
    vertices, faces, dims = print_beds.read_mesh(db, dict(mesh=part['mesh'], printFrame=frame))
    data = bytearray(84)
    count = 0
    for f in faces:
        a, b, c = (vertices[i] for i in f)
        u = [b[i] - a[i] for i in range(3)]
        v = [c[i] - a[i] for i in range(3)]
        n = (u[1] * v[2] - u[2] * v[1], u[2] * v[0] - u[0] * v[2], u[0] * v[1] - u[1] * v[0])
        length = sum(x * x for x in n) ** .5
        if length:
            data.extend(struct.pack('<12fH', *(x / length for x in n), *a, *b, *c, 0))
            count += 1
    if not count:
        raise ValueError('Component %r has no triangles to mill.' % component)
    struct.pack_into('<I', data, 80, count)
    name = part.get('name', component).split(' (')[0]
    return rid, name, bytes(data), [round(x, 2) for x in dims]


# ---------------------------------------------------------------- the record on the NAS
def safe(text, fallback='Teil'):
    return re.sub(r'[^A-Za-z0-9ÄÖÜäöüß_-]+', '_', str(text or '')).strip('_')[:40] or fallback


def project_name(db, pid):
    """the project's folder on the NAS, and so its name for everything outside the page (vibemill, print files, the compute server): it stays when the project is renamed"""
    return ABLAGE.ordnername(pid, db)


def record_dir(db, pid, part):
    return ABLAGE.projekt(pid, 'uebergaben', ABLAGE.teil(part))


def write_record(folder, record, stl=None):
    """what went to vibemill and what came of it: the program's own note, read each time a page opens, so it lies on the server"""
    folder.mkdir(parents=True, exist_ok=True)
    if stl is not None:
        (folder / 'teil.stl').write_bytes(stl)
    path = folder / 'uebergabe.json'
    old = json.loads(path.read_text(encoding='utf-8')) if path.is_file() else {}
    old.update(record)
    path.write_text(json.dumps(old, ensure_ascii=False, indent=1), encoding='utf-8')
    return str(path)


def records(db, pid):
    out = []
    for f in ABLAGE.uebergaben(pid, db):
        try:
            out.append(json.loads(f.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            continue
    return out


def _now():
    return datetime.datetime.now().isoformat(timespec='seconds')


# ---------------------------------------------------------------- the actions
def status(vid):
    """vibemill's project as the agent reads it"""
    d = _call('GET', '/api/cam/' + vid)
    an = d.get('analyse') or {}
    res = d.get('ergebnis') or {}
    # a vibemill restart kills a running analysis or computation, and vibemill leaves its state standing: then this
    # project waits forever. Say so, with what to do.
    stuck = not d.get('laeuft') and ((d.get('zustand') in ('neu', 'analyse') and not an) or d.get('zustand') == 'rechnet')
    extra = dict(stuck=True, next='vibemill was restarted during this run: ' + ('send the part again ({"send": ...}).' if not an else
                                                                                'compute again with the same order.')) if stuck else {}
    # in newer vibemill versions a run cut off by a restart is set to "fehler" with the reason in its log, and no result
    if d.get('zustand') == 'fehler' and not res:
        extra = dict(next='vibemill stopped this run (see log). ' + ('Make the board again (platine {"fertigen": ...}).' if d.get('art') == 'platine'
                                                                      else 'Send the part again ({"send": ...}).' if not an else
                                                                      'Compute again with the same order.'))
    return dict(extra, id=vid, link=link(vid), state=d.get('zustand'), running=d.get('laeuft'),
                analysis=dict(proposal=an.get('vorschlag'), sizeMm=an.get('masse_original'), notes=an.get('hinweise'),
                              sides=[{k: s.get(k) for k in ('lage', 'hinterschnitt', 'ueberhang_anteil', 'L', 'B', 'H', 'flaeche_mm2')}
                                     for s in an.get('lagen') or []]) if an else None,
                order=d.get('auftrag'),
                result={k: res.get(k) for k in ('ok', 'fehler', 'hinweise', 'dateien', 'laufzeit_min', 'stock', 'pruefung')
                        if k in res} if res else None,
                handedIn=dict(folder=d.get('job_ordner'), ready=d.get('bereit'), mappe=d.get('mappe')) if d.get('job_ordner') else None,
                log=(d.get('protokoll') or [])[-6:], summary='vibemill %s: %s' % (vid, d.get('zustand')))


def wait(vid, seconds, done):
    """wait here until vibemill has finished, at most `seconds`, so the user need not push a second turn"""
    end = time.time() + seconds
    while True:
        st = status(vid)
        if st.get('stuck') or done(st) or time.time() > end:
            return st
        time.sleep(4)


def klar(text):
    """a name for a file as it is read at the mill: Fußplatte -> Fussplatte, never Fu_platte (folders keep safe(): they exist already)"""
    for a, b in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('Ä', 'Ae'), ('Ö', 'Oe'), ('Ü', 'Ue'), ('ß', 'ss')):
        text = str(text).replace(a, b)
    return safe(text)


def act(pid, request, sag=lambda *a: None):
    """one action of the vibemill tool -> a JSON-ready dict (summary: one line for the owner's task row); sag(step, id) tells a waiting page how far it is"""
    keys = [k for k in ('list', 'rules', 'jobs', 'send', 'status', 'compute', 'hand_in') if k in request]
    if len(keys) != 1:
        raise ValueError('One action: list, rules, jobs, send, status, compute or hand_in.')
    action = keys[0]
    with P.database() as db:
        if action == 'list':
            cam = _call('GET', '/api/cam')
            holz = {b.get('id'): b for b in cam.get('werkzeuge') or []}
            bits = [dict({k: b.get(k) for k in ('id', 'name', 'typ', 'd', 'l', 'dose', 'anzahl', 'zustand')}, ordered=b.get('status') == 'bestellt', cam=b.get('id') in holz,
                         **{k: holz[b['id']].get(k) for k in ('f', 'ap') if b.get('id') in holz})
                    for b in _call('GET', '/api/bits') or [] if b.get('status') in ('bestand', 'bestellt') and b.get('anzahl')]
            return dict(bits=bits, materials=cam.get('material'), handovers=records(db, pid), summary='vibemill: bits and hand-overs')

        if action == 'rules':
            q = str(request['rules'] or '').strip()[:120]
            alle = _call('GET', '/api/regeln?q=' + urllib.parse.quote(q))
            return dict(rules=[{k: str(r.get(k) or '')[:900] for k in ('id', 'titel', 'text', 'stufe')} for r in alle[:12]], found=len(alle), summary='vibemill: Regeln zu %s' % (q or 'allem'))

        if action == 'jobs':
            import werkstatt_fraese
            return dict(folders=werkstatt_fraese.projekt(db, pid), summary='vibemill: Jobs dieses Projekts')

        if action == 'send':
            s = request['send'] if isinstance(request['send'], dict) else {}
            component = str(s.get('component') or '')
            revision = s.get('revision') if type(s.get('revision')) is int else None
            sag('form', '')
            rid, name, stl, size = part_stl(db, pid, component, revision)
            sag('schicken', '')
            answer = _upload(klar(name) + '.stl', stl)
            vid = answer.get('id') if isinstance(answer, dict) else None
            if not vid:
                raise RuntimeError('vibemill answered without an id: %s' % str(answer)[:200])
            record = dict(teil=name, komponente=component, revision=rid, masse_mm=size, vibemill_id=vid, link=link(vid),
                          notiz=str(s.get('note') or '')[:500], gesendet=_now(), zustand='analyse')
            write_record(record_dir(db, pid, name), record, stl)
            sag('ansehen', vid)
            st = wait(vid, 180, lambda x: x.get('analysis') and not x.get('running'))
            return dict(id=vid, link=link(vid), part=name, revision=rid, sizeMm=size, analysis=st.get('analysis'),
                        stuck=st.get('stuck'), next=st.get('next') or ('Choose the side up and compute.' if st.get('analysis') else
                                                                       'vibemill still analyses; read {"status": "%s"}.' % vid),
                        summary='%s → vibemill (%s × %s × %s mm)' % (name, *size))

        if action == 'status':
            return status(str(request['status']))

        if action == 'compute':
            c = request['compute'] if isinstance(request['compute'], dict) else {}
            vid = str(c.get('id') or '')
            d = _call('GET', '/api/cam/' + vid)
            if c.get('side', '+Z') not in SIDES:
                raise ValueError('side: one of %s.' % ', '.join(SIDES))
            if c.get('mode', 'ausschneiden') not in MODES or c.get('hold', 'stege') not in HOLDS or c.get('quality', 'normal') not in QUALITIES:
                raise ValueError('mode %s, hold %s, quality %s.' % ('|'.join(MODES), '|'.join(HOLDS), '|'.join(QUALITIES)))
            stock = c.get('stock') or {}
            if not all(isinstance(stock.get(k), (int, float)) and stock[k] > 0 for k in ('L', 'B', 'T_min')):
                raise ValueError('stock: {"L", "B", "T_min"} in mm (the board the owner clamps; T_max if it varies).')
            bits = {k: v for k, v in (c.get('bits') or {}).items() if k in ROLES and v}
            if 'schruppen' not in bits:
                raise ValueError('bits.schruppen: a bit id from {"list": true}.')
            side = c.get('side', '+Z')
            name = safe(d.get('name'))
            order = dict(name=name, titel=str(c.get('title') or d.get('name') or name)[:80], lage=side,
                         material_profil=c.get('material', 'holz'), material_name=c.get('materialName'),
                         stock={k: float(stock[k]) for k in ('L', 'B', 'T_min', 'T_max') if isinstance(stock.get(k), (int, float))},
                         modus=c.get('mode', 'ausschneiden'), halten=c.get('hold', 'stege'), qualitaet=c.get('quality', 'normal'),
                         werkzeuge=bits, teil_lage=c.get('position') or {})
            try:
                answer = _call('POST', '/api/cam/%s/rechnen' % vid, order)
            except ValueError as error:
                # the same race as in _upload: the run started, then reading projekt.json mid-write failed
                if 'Expecting value' not in str(error):
                    raise
                time.sleep(2)
                answer = _call('GET', '/api/cam/' + vid)
                if not answer.get('laeuft') and answer.get('zustand') not in ('rechnet', 'gerechnet'):
                    raise
                answer = {k: answer.get(k) for k in ('id', 'zustand', 'laeuft')}
            folder = record_dir(db, pid, d.get('name'))
            write_record(folder, dict(auftrag=order, gerechnet=_now(), zustand='rechnen'))
            time.sleep(3)
            st = wait(vid, 480, lambda x: not x.get('running') and x.get('state') != 'rechnet')
            res = st.get('result') or {}
            nxt = st.get('next') or ('Checked OK: hand it in ({"hand_in": "%s"}).' % vid if res.get('ok') else
                                    'Not OK: read result.fehler, change the order or the part, compute again.' if res else
                                    'vibemill still computes; read {"status": "%s"}.' % vid)
            return dict(id=vid, link=link(vid), state=st.get('state'), result=res or None, stuck=st.get('stuck'), next=nxt,
                        summary='vibemill rechnet %s (%s, %s)' % (d.get('name'), order['material_profil'], side))

        vid = str(request['hand_in'])
        d, answer = hand_in(db, pid, vid)
        return dict(id=vid, ready=answer.get('bereit'), folder=answer.get('ordner'), mappe=answer.get('mappe'),
                    missing=answer.get('fehlt'), notes=answer.get('hinweise'), report=answer.get('bericht'),
                    next=('Tell the owner: the job is in vibemill, ready to clamp and start.' if answer.get('bereit')
                          else 'NOT READY: read report and missing, fix and hand in again.'),
                    summary='%s %s' % (d.get('name'), 'BEREIT in vibemill' if answer.get('bereit') else 'NICHT BEREIT'))


def hand_in(db, pid, vid):
    """a checked result becomes an order for the mill -> (vibemill's project, its answer)"""
    d = _call('GET', '/api/cam/' + vid)
    if not (d.get('ergebnis') or {}).get('ok'):
        raise ValueError('The result is not checked OK yet: read status, fix the order, compute again.')
    answer = _call('POST', '/api/cam/%s/abgeben' % vid, dict(projekt=ABLAGE.projektordner(pid, db, anlegen=True).name), timeout=180)
    write_record(record_dir(db, pid, d.get('name')), dict(abgegeben=_now(), job_ordner=answer.get('ordner'),
                                                           bereit=answer.get('bereit'), mappe=answer.get('mappe'), zustand='abgegeben'))
    import werkstatt_fraesjob as J
    J._vergiss(str(answer.get('mappe') or '').replace('\\', '/') or None)          # (whoever hands in: its page shows the new version at once. "Zum Auftrag" had led to version 1 while 2 lay there)
    return d, answer


# (the owner's own machines) every project has them as its own methods, made at "Your machines": a component whose process names one of
# the words is made there (manufacturers.method_router). The builder's CNC milling and laser cutting stay for work given to shops.
MACHINES = (
    dict(name='Fräsen · Carvera Air', makes='Teile aus Holz, von oben gefräst; CAM, Prüfer und Job macht vibemill', madeAt='machines',
         match='carvera, vibemill', makers=['Makera Carvera Air (vibemill)']),
    dict(name='Lasern · Carvera-Laser', makes='Gravuren und dünne Teile aus Holz, MDF, Karton', madeAt='machines',
         match='carvera-laser, lasergravur, laser engraving', makers=['Makera Carvera Air, Lasermodul']),
)

# Settings > Workshop > Your machines, per method (workshop.workshop_state): shown only; vibemill drives the Carvera, nothing in the builder talks to it
CARVERA = {
    'cnc': [dict(name='Makera Carvera Air', what='Fräsen, 3 + 4 Achsen · Holz, Messing, Alu', how='Läuft über den Fräsdienst')],
    'laser': [dict(name='Makera Carvera Air · Lasermodul', what='Gravieren, dünn schneiden · Holz, MDF, Karton', how='Läuft über den Fräsdienst')],
    'pcb': [dict(name='Makera Carvera Air', what='Platinen fräsen und bohren · einseitig', how='Läuft über den Fräsdienst')],
}

def dienst():
    """where the engine at the mill answers, '' without a mill: V.VIBEMILL for everybody else"""
    v = globals().get('VIBEMILL')
    return (os.environ.get('VIBEMILL_URL') or ('http://127.0.0.1:%s' % (os.environ.get('FRAESDIENST_PORT') or 8091) if E.fraese() else '')).rstrip('/') if v is None else v


def sobald_da(los):
    """a watcher that only makes sense with a mill: at once when there is one, else as soon as the owner has entered it (settings), without a restart"""
    if dienst():
        return los()

    def warte():
        while not dienst():
            time.sleep(15)
        los()
    threading.Thread(target=warte, name='wartet-auf-fraese', daemon=True).start()


def __getattr__(was):
    if was == 'VIBEMILL':
        return dienst()
    if was == 'WERKSTATT':          # (Settings > Workshop > Your machines: only what there is)
        return CARVERA if E.fraese() else {}
    raise AttributeError(was)


def werkzeuge():
    """the machines and tools of the workshop, one line each: what the project's own rules call "in house" """
    f = E.fraese()
    return ([DR.name() + ': 3D printing (FDM): %s%s' % (', '.join(DR.filamente()) or 'PLA, PETG', ', two nozzles' if DR.zwei() else '')] if DR.da() else []) + ([
        'Makera Carvera Air: CNC milling, 3 axes and 4th axis, wood, brass and aluminium (vibemill)', 'Makera Carvera Air laser module: laser engraving and thin laser cutting', 'Makera Carvera Air: PCB milling and drilling (single-sided)'] if f else []) + [
        'Silicone mold making and epoxy resin casting by hand', 'Hand tools: drill, saw, file, tap, soldering iron']


VON_UNS = 'von vibeFab'          # a list this program wrote goes with the machines; one the owner has changed stays the owner's


def own_machines(db, pid):
    """the owner's machines as this project's own methods (added once; a method the owner removed in Manufacturing comes back only by name)"""
    import manufacturers as M
    have = {m['name'].lower() for m in M._methods_record(db, pid)[1]}
    added = False
    for m in MACHINES if E.fraese() else ():
        if m['name'].lower() not in have:
            M.save_method(db, pid, dict(version=M._methods_record(db, pid)[0], add=dict(m, makers=list(m['makers']))))
            added = True
    # the owner's machines and tools in the workshop (Settings > Workshop: one line each), so the done gate knows the processes
    # without asking: project_rules.allowed reads them through workshop.owner_tools
    import workshop
    workshop.schema(db)
    version, saved = workshop.config(db, 'tools', {'items': []})
    if (not saved.get('items') or saved.get('von') == VON_UNS) and saved.get('items') != werkzeuge():
        workshop.save(db, 'tools', version, {'items': werkzeuge(), 'von': VON_UNS})
        added = True
    if added:
        db.commit()


def tools(pid, ProjectTool, tracked, output, production=True):
    """the project agent's vibemill tool (project_chat.project_tools); send, compute and hand_in only in a production order (werkstatt_stufe)"""
    try:
        with P.database() as db:
            own_machines(db, pid)
    except Exception as error:          # (a project without its methods still designs: the agent is told in the playbook)
        print('own machines for %s: %s' % (pid, error), flush=True)
    async def vibemill(args):
        request = json.loads(args['json'])
        if not isinstance(request, dict):
            raise ValueError('Send a JSON object.')
        component = (request.get('send') or {}).get('component') if isinstance(request.get('send'), dict) else None
        title = {'send': 'Send a part to vibemill', 'compute': 'Mill plan in vibemill', 'hand_in': 'Hand the job to vibemill'}
        action = next((k for k in title if k in request), None)
        if action and not production:
            import werkstatt_stufe
            werkstatt_stufe.refuse('vibemill ' + action)
        if action:
            return tracked(title[action], 'script', 'bom', lambda: act(pid, request), [component] if component else ())
        return output(act(pid, request))
    return [ProjectTool('vibemill', DESCRIPTION, {'json': str}, vibemill)]

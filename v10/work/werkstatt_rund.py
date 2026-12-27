"""vibeFab: a part all round, on the 4th axis: its plan, its computation, and the order for the mill. cam_rund.py computes it on the compute server; this starts it, keeps what came out and hands it over the way
werkstatt_cam.py does it for boards. The plan is small: which bar, which end sits in the chuck, how fine.

  GET  rund?teil=          the plan, what came out of it, what runs
  GET  rund/bild?teil=&h=  the drawing: how the bar sits
  POST rund/rechnen {teil, art: schau | voll}   rund/aendern {teil, edits}   rund/zurueck {teil, n}   rund/abgeben {teil}"""
import hashlib
import json
import re
import shutil
import threading
import time

import cam_rundmass as RM
import projects as P
import programmzeichen
import werkstatt_ablage as ABLAGE
import werkstatt_cam as C
import werkstatt_vibemill as V
import werkstoff as WS

LAEUFER = ('cam_rund.py', 'cam_rundmass.py')
ETWA = dict(schau=45, voll=150)          # (seconds, until this part has been computed once)
ETWA_DICK = dict(schau=150, voll=340)          # (out of a bar of 40 mm and more)
_jobs, _gaben, _lock, _codemerk = {}, {}, threading.Lock(), {}


def _datei(pid, key):
    return ABLAGE.projekt(pid, 'rund', C._slug(key) + '.json')


def _lies(pid, key):
    try:
        d = json.loads(_datei(pid, key).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    return dict(dict(teil=key, n=1, versionen=[dict(n=1, t=round(time.time()), was='Vorschlag', plan={})]), **d)


def _schreib(pid, key, d):
    f = _datei(pid, key)
    f.parent.mkdir(parents=True, exist_ok=True)
    neu = f.with_suffix('.neu')
    neu.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    neu.replace(f)


def _plan(d):
    return next(v['plan'] for v in d['versionen'] if v['n'] == d['n'])


def _code():
    if time.time() - _codemerk.get('t', 0) > 30:
        _codemerk.update(t=time.time(), d=programmzeichen.zeichen([C.HIER / n for n in LAEUFER], C._code()))
    return _codemerk['d']


def _teil(db, pid, key):
    """the part, and with it the piece of the user's own stock it comes out of"""
    t = C._teil(db, pid, key)
    try:
        t['stange'] = aus_bestand(db, pid, key, t['material'])
    except Exception as e:          # (without the stock it is a bar to be bought, as before)
        print('rundum bestand %s %s: %s: %s' % (pid, key, type(e).__name__, str(e)[:120]), flush=True)
    return t


def aus_bestand(db, pid, key, material):
    """the smallest bar or block of this material in the user's stock that the part fits in -> {id, name, form, b, l} or None."""
    import cad_history as cad
    import werkstatt_bestand as B
    import werkstatt_wege as W
    _, doc = cad.rev(db, pid)
    mass = sorted(W.groesse(db, doc, key, doc['parts'][key]) or [])
    if len(mass) != 3:
        return None
    art, out = lambda m: WS.art(str(m or ''), WS.gelernt())[0], []
    for x in B.liste():
        f = x.get('form') or {}
        if x['art'] != 'werkstueck' or x.get('entwurf') or not x.get('menge', 1) or art(x.get('material')) != art(material) or f.get('merkmale'):
            continue
        if f.get('form') in ('rund', 'stab'):
            form, b, l = 'rund', float(f.get('d') or 0), float(f.get('h') or 0)
        elif f.get('form') == 'platte':
            q = sorted(float(f.get(k) or 0) for k in ('l', 'b', 'h'))
            if q[1] - q[0] > .5:          # (the chuck holds square ones only: a board would have to be sawn first)
                continue
            form, b, l = 'eckig', q[1], q[2]
        else:
            continue
        if b >= RM.FUTTER[0] and RM.dreht(b, form == 'rund') and mass[1] <= RM.dick(b) + .01 and mass[2] <= RM.lang(l, b):
            out.append(dict(id=x['id'], name=B.nenn(x), form=form, b=b, l=l))
    return min(out, key=lambda q: (q['b'], q['l']), default=None)


def _voll(t, plan):
    """the plan as the runner wants it. As long as the user has not specified a bar, it is the one out of the stock"""
    if t.get('stange') and not plan.get('kantel'):
        plan = dict(plan, kantel={k: t['stange'][k] for k in ('form', 'b', 'l')})
    return dict(plan, name=V.safe(t['name']), material=dict(name=(t['material'].split(' (')[0] or 'Holz')[:40], profil=C._profil(t['material'])))


def _key(t, plan):
    return hashlib.sha256(json.dumps([_code(), t['form'], _voll(t, plan)], sort_keys=True).encode()).hexdigest()[:20]


def _ort(pid, key, h, art):
    return ABLAGE.projekt(pid, 'rund', C._slug(key), '%s_%s' % (h, art))


def _ergebnis(pid, key, h):
    for art in ('voll', 'schau'):
        try:
            return art, json.loads((_ort(pid, key, h, art) / 'ergebnis.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
    return None


def _job(pid, key):
    j, g = _jobs.get((pid, key)), _gaben.get((pid, key))
    seit = j and (j.get('dauer') if j.get('dauer') is not None else round(time.time() - j['t']))
    return dict(rechnet=dict({k: j.get(k) for k in ('z', 'art', 'schritt', 'fehler', 'h')}, seit=seit, etwa=j['etwa'], anteil=round(max(j['anteil'], min(.95, seit / j['etwa'])), 2)) if j else None,
                gibt={k: g.get(k) for k in ('z', 'mappe', 'fehler')} if g else None)


def passt(d, e):
    """Is the bar this was calculated for the one the user has measured? None: not specified yet. Nothing catches it on the 4th axis: 3 mm more than planned, and the bit plunges in a rapid move into the metal"""
    g, k = d.get('gemessen'), e['kantel']
    return None if not g else (g['form'] == 'rund') == bool(k['rund']) and k['braucht'] - .01 <= g['b'] <= k['b'] + .05


def stand(db, pid, key):
    t = _teil(db, pid, key)
    d, wo = _lies(pid, key), C._geht_nicht(t['material'])
    out = dict(teil={k: t[k] for k in ('id', 'name', 'material')}, grund=wo, frage=None if wo else WS.frage(t['material']), n=d['n'], versionen=[{k: v[k] for k in ('n', 't', 'was')} for v in d['versionen']], plan=_plan(d), gemessen=d.get('gemessen'), stange=None if _plan(d).get('kantel') else t.get('stange'), ergebnis=None, job=_job(pid, key))
    if wo or out['frage']:
        return out
    h = _key(t, _plan(d))
    e, r = _ergebnis(pid, key, h), out['job']['rechnet']
    if r and r['z'] == 'fehler' and r['h'] != h:          # (that was another plan: after an undo its red line stood over a good one)
        out['job']['rechnet'] = None
    if e:
        a = d.get('abgegeben') or {}
        out['ergebnis'] = dict(e[1], h=h, art=e[0], passt=passt(d, e[1]), mappe=a.get('mappe') if a.get('h') == h else None)
    return out


def rechnen(db, pid, key, art='schau'):
    art = 'voll' if art == 'voll' else 'schau'
    t = _teil(db, pid, key)
    if C._geht_nicht(t['material']):
        raise ValueError(C._geht_nicht(t['material']))
    if WS.frage(t['material']):
        raise ValueError(WS.frage(t['material'])['text'])
    with _lock:
        d = _lies(pid, key)
        plan, h, j = _plan(d), _key(t, _plan(d)), _jobs.get((pid, key))
        da = _ergebnis(pid, key, h)
        if da and (art == 'schau' or da[0] == 'voll') or j and j['z'] == 'laeuft' and j['h'] == h and j['art'] in (art, 'voll'):
            return _job(pid, key)
        if j and j['z'] == 'laeuft':
            j['weg'] = True
        j = _jobs[(pid, key)] = dict(t=time.time(), z='laeuft', art=art, h=h, schritt='Packt ein', anteil=0.0, etwa=(d.get('dauer') or {}).get(art) or (ETWA_DICK if float((plan.get('kantel') or t.get('stange') or {}).get('b') or 0) >= 40 else ETWA)[art])
        _, _, stl, _ = V.part_stl(db, pid, key)
        voll = _voll(t, plan)
    threading.Thread(target=_lauf, args=(pid, key, j, voll, stl, t['name'], V.project_name(db, pid)), daemon=True).start()
    return _job(pid, key)


def _lauf(pid, key, j, plan, stl, name, projekt):
    work = ABLAGE.arbeit('rundum')
    try:
        C._mappe(work, plan, stl)
        for n in LAEUFER:
            shutil.copyfile(C.HIER / n, work / n)
        aus = C.auf_dem_knecht(work, ['python3', 'cam_rund.py', 'plan.json', 'aus', j['art']], name[:60], j, zeit=40, ram=6)
        e = json.loads((aus / 'ergebnis.json').read_text(encoding='utf-8'))
        if j.get('weg'):
            return
        if e.get('fehler'):
            j.update(z='fehler', fehler=e['fehler'])
            return
        for f in e.get('funde') or []:          # (that must not happen any more: cam_rund.nachbessern. If it does, it stands in the log)
            if str(f.get('kenn') or '').startswith('pruefer:'):
                print('rundum ABGELEHNT %s %s: %s | %s' % (pid, key, f.get('text'), f.get('roh')), flush=True)
        ziel = _ort(pid, key, j['h'], j['art'])
        shutil.rmtree(ziel, ignore_errors=True)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(aus, ziel)
        with _lock:
            d = _lies(pid, key)
            d.setdefault('dauer', {})[j['art']] = max(5, round(time.time() - j['t']))
            _schreib(pid, key, d)
        for f in ziel.parent.iterdir():          # (the results of the last few plans are enough: an undo finds them again)
            if f.is_dir() and time.time() - f.stat().st_mtime > 14 * 86400 and not f.name.startswith(j['h']):
                shutil.rmtree(f, ignore_errors=True)
        j['z'] = 'fertig'
    except C.Weg:
        pass          # (the newer computation has taken the place in _jobs)
    except Exception as ex:
        print('rundum %s %s: %s: %s' % (pid, key, type(ex).__name__, str(ex)[:400]), flush=True)
        j.update(z='fehler', fehler=str(ex)[:300] if isinstance(ex, (RuntimeError, ValueError)) else 'Beim Rechnen ging etwas schief.')
    finally:
        j['dauer'] = round(time.time() - j['t'])
        shutil.rmtree(work, ignore_errors=True)


def geht(pid, key):
    """do the user's bits reach everywhere on this part, all round? -> as cam_rund.geht: {ok, funde: [{stufe, text, im_teil}]}. No paths and nothing kept, a few seconds"""
    with P.database() as db:
        t = _teil(db, pid, key)
        voll, stl = _voll(t, _plan(_lies(pid, key))), V.part_stl(db, pid, key)[2]
    work = ABLAGE.arbeit('rundgeht')
    try:
        C._mappe(work, voll, stl)
        for n in LAEUFER:
            shutil.copyfile(C.HIER / n, work / n)
        return json.loads((C.auf_dem_knecht(work, ['python3', 'cam_rund.py', 'plan.json', 'aus', 'geht'], 'Kommt der Fräser überall hin?', dict(schritt='', anteil=0, wo=''), ram=4) / 'ergebnis.json').read_text(encoding='utf-8'))
    finally:
        shutil.rmtree(work, ignore_errors=True)


def wirklich(pid, key, geduld=1200):
    """the real computation, waited for: what the owner will see on the page -> its result, or None: it did not arrive"""
    with P.database() as db:
        rechnen(db, pid, key, 'schau')
    t0 = time.time()
    while time.time() - t0 < geduld:
        j = _jobs.get((pid, key)) or {}
        if j.get('z') != 'laeuft':
            break
        time.sleep(1)
    with P.database() as db:
        t, d = _teil(db, pid, key), _lies(pid, key)
    e, j = _ergebnis(pid, key, _key(t, _plan(d))), _jobs.get((pid, key)) or {}
    return e[1] if e else dict(fehler=j['fehler'], funde=[]) if j.get('z') == 'fehler' and j.get('h') == _key(t, _plan(d)) else None


RUNDUM = re.compile(r'4th axis|fourth axis|\b4[- ]?ax[ie]s|\b4\. ?achse|vierte achse|4-achs|\brundum\b', re.I)


def gemeint(part):
    """does the design itself say that this part is milled all round?"""
    return bool(RUNDUM.search(str((part.get('manufacturing') or {}).get('process') or '')))


def liste(db, pid):
    """for the page of all parts, as werkstatt_cam.liste: which ones have a plan for the 4th axis, and what is known of it"""
    out = {}
    for f in sorted(ABLAGE.projekt(pid, 'rund').glob('*.json')):
        try:
            key = json.loads(f.read_text(encoding='utf-8'))['teil']
            t, d = _teil(db, pid, key), _lies(pid, key)
            h = _key(t, _plan(d))
            e, j, g, a = _ergebnis(pid, key, h), _jobs.get((pid, key)) or {}, _gaben.get((pid, key)) or {}, d.get('abgegeben') or {}
        except (OSError, ValueError, KeyError, LookupError):          # (the part is gone, or a file is broken: it has no line here)
            continue
        if not e and j.get('z') != 'laeuft':
            continue
        r = e[1] if e else {}
        out[key] = dict(rundum=True, minuten=round(r['minuten']) if r.get('minuten') else None, geprueft=bool(e and e[0] == 'voll' and r.get('geprueft')), ok=bool(r.get('ok')), alt_code=False, rechnet=None, nein=C.nein(r))
        if g.get('z') == 'laeuft' or j.get('z') == 'laeuft':
            seit = time.time() - (g if g.get('z') == 'laeuft' else j)['t']
            etwa = 25 if g.get('z') == 'laeuft' else j['etwa']
            out[key]['rechnet'] = dict(schritt='Wird zum Auftrag' if g.get('z') == 'laeuft' else j['schritt'], seit=round(seit), etwa=etwa, anteil=round(max(j.get('anteil') or 0, min(.95, seit / etwa)), 2), wo='')
        if a.get('mappe'):
            out[key].update(mappe=a['mappe'], alt=a.get('h') != h)
    return out


GRENZEN = dict(b=(5, RM.FUTTER[1]), l=(20, 260), glatt=(.1, 1.0))


def aendern(db, pid, key, edits):
    """what the user picks: the bar in stock (b as thick as measured, l, form), which end sits in the chuck, how fine"""
    t = _teil(db, pid, key)
    with _lock:
        d = _lies(pid, key)
        p, was, vorher = json.loads(json.dumps(_plan(d))), [], json.dumps(d.get('gemessen'))
        for e in edits[:12]:
            k, v = str(e.get('was') or ''), e.get('zahl')
            if k in ('b', 'l', 'glatt'):
                try:
                    v = round(float(str(v).replace(',', '.')), 2)
                except (TypeError, ValueError):
                    raise ValueError('Das ist keine Zahl.')
                lo, hi = GRENZEN[k]
                if not lo <= v <= hi:
                    raise ValueError('Das geht nur von %s bis %s mm.' % (C.komma(lo, 1), C.komma(hi, 1)))
                if k == 'glatt':
                    p['glatt'] = v
                    was.append('Abstand der Zeilen')
                else:
                    q = dict(p.get('kantel') or {k2: v2 for k2, v2 in (t.get('stange') or {}).items() if k2 in ('form', 'b', 'l')})
                    if k == 'b':
                        e = _ergebnis(pid, key, _key(t, p))
                        form = q.get('form') or ('rund' if e and e[1].get('kantel') and e[1]['kantel']['rund'] else 'eckig')          # (as proposed, unless the user has chosen another)
                        d['gemessen'] = dict(form=form, b=v, t=round(time.time()))
                        if e and passt(d, e[1]):          # (it is reckoned for this one already: thinner does no harm as long as the part is in it)
                            continue
                        q.pop('h', None)
                        q['form'] = form
                    q[k] = v
                    p['kantel'] = q
                    was.append('Deine Stange')
            elif k == 'form' and e.get('text') in ('eckig', 'rund'):
                p['kantel'] = dict(form=e['text'])
                d.pop('gemessen', None)
                was.append('Rundstab' if e['text'] == 'rund' else 'Vierkant')
            elif k == 'andersrum':
                p.setdefault('lage', {})['andersrum'] = bool(v)
                was.append('Anderes Ende im Futter')
            else:
                raise ValueError('Das gibt es hier nicht.')
        if p == _plan(d):
            if json.dumps(d.get('gemessen')) != vorher:
                _schreib(pid, key, d)
            return
        d['versionen'] = [v for v in d['versionen'] if v['n'] <= d['n']][-40:]
        n = d['versionen'][-1]['n'] + 1
        d['versionen'].append(dict(n=n, t=round(time.time()), was=was[-1] if was else 'Geändert', plan=p))
        d['n'] = n
        _schreib(pid, key, d)


def zurueck(pid, key, n):
    with _lock:
        d = _lies(pid, key)
        if n not in [v['n'] for v in d['versionen']]:
            raise LookupError('Diese Fassung gibt es nicht mehr.')
        d['n'] = n
        _schreib(pid, key, d)


def abgeben(db, pid, key):
    """"An die Fräse": the checked result becomes a folder on the NAS and an order, as werkstatt_cam.abgeben does it. Nothing moves by that"""
    t, k = _teil(db, pid, key), (pid, key)
    with _lock:
        d = _lies(pid, key)
        h = _key(t, _plan(d))
        e = _ergebnis(pid, key, h)
        if not e or e[0] != 'voll' or not e[1].get('ok') or not e[1].get('geprueft'):
            raise ValueError('Lass ihn erst prüfen.')
        if not passt(d, e[1]):
            raise ValueError('Miss erst Deine Stange.')
        if (_gaben.get(k) or {}).get('z') == 'laeuft' or (d.get('abgegeben') or {}).get('h') == h:
            return _job(pid, key)
        g = _gaben[k] = dict(t=time.time(), z='laeuft')
    ort, name = _ort(pid, key, h, 'voll'), t['name'] + ' rundum'

    def gib():
        ziel, neu = None, []
        try:
            if not ABLAGE.nas_da():
                raise RuntimeError('Die Ablage ist gerade nicht da.')
            with P.database() as db2:
                basis = ABLAGE.fraesen(pid, db2)
                neu = [o for o in (basis, basis.parent) if not o.exists()]
                ziel = C.ablegen(ort, ABLAGE.fraesen(pid, db2, anlegen=True), name, C.projekttitel(db2, pid))
            mappe, ziel = C._nimm(ziel, name), None
            with _lock:
                d2 = _lies(pid, key)
                d2['abgegeben'] = dict(h=h, mappe=mappe, t=round(time.time()))
                _schreib(pid, key, d2)
            g.update(z='fertig', mappe=mappe)
        except Exception as ex:
            print('rundum abgeben %s %s: %s: %s' % (pid, key, type(ex).__name__, str(ex)[:300]), flush=True)
            if ziel:
                C._zurueckziehen(ziel, neu)
            g.update(z='fehler', fehler=str(ex)[:300] if isinstance(ex, (RuntimeError, ValueError, LookupError)) else 'Das ging nicht. Versuch es gleich noch einmal.')
    threading.Thread(target=gib, daemon=True).start()
    return _job(pid, key)


def http(h, db, pid, sub, post, req, q):
    eins = lambda k: (q.get(k) or [''])[0]
    if not post:
        key = eins('teil')
        if sub == 'rund':
            return h._send(200, stand(db, pid, key))
        if sub == 'rund/bild':
            _teil(db, pid, key)
            m = eins('h')
            for art in ('voll', 'schau'):
                f = _ort(pid, key, m, art) / 'aufspannen.png'
                if re.fullmatch(r'[0-9a-f]{20}', m) and f.is_file():
                    b = f.read_bytes()
                    h.send_response(200)
                    for k, v in (('Content-Type', 'image/png'), ('Content-Length', str(len(b))), ('Cache-Control', 'private, max-age=86400'), ('X-Content-Type-Options', 'nosniff')):
                        h.send_header(k, v)
                    h.end_headers()
                    return h.wfile.write(b)
        return h._send(404, {'error': 'Not found.'})
    key = str(req.get('teil') or '')
    if sub == 'rund/rechnen':
        return h._send(202, rechnen(db, pid, key, req.get('art')))
    if sub == 'rund/aendern':
        aendern(db, pid, key, req.get('edits') if isinstance(req.get('edits'), list) else [])
        return h._send(200, stand(db, pid, key))
    if sub == 'rund/zurueck':
        zurueck(pid, key, int(req.get('n') or 0))
        return h._send(200, stand(db, pid, key))
    if sub == 'rund/abgeben':
        return h._send(202, abgeben(db, pid, key))
    return h._send(405, {'error': 'Method unavailable.'})

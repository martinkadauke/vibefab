"""vibeFab: the entry point for the user's other Claude Code threads, so projects made there can be loaded directly and stay compatible with all of vibeFab's functions and features (for example a Gridfinity generator).

  POST /mcp                      the Model Context Protocol (Streamable HTTP, no sessions, plain JSON): initialize, ping, tools/list, tools/call
  POST /mcp/hinein/<ticket>      a file straight from the thread's folder (curl): once, within a quarter of an hour, for the one project and purpose the tool gave it for
  GET  /mcp/heraus/<ticket>      a file the other way

What comes in goes the ways the builder's own agent goes: cad_batch saves one version for each call, werkstatt_plan keeps the plan, werkstatt_slicer cuts. So the 3D view, sliders, versions and undo,
wishes for one part, Fertigen, the slicer and the milling plan know nothing of where a project came from. What is not here cannot be asked for: no print and no mill job starts, no machine is
switched or moved, nothing is deleted, nothing leaves the local network. A part taken out of a model is one more version, and the user can undo it like any other.

No browser is paired here: a thread brings the key mcp_token (werkstatt_einrichtung), which the settings page makes and shows as a line for Claude Code.
Without it there is not even a list of names. File names, ids and texts from outside are data: no path is ever made of them."""
import copy
import hmac
import json
import math
import mimetypes
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path

import cad_history as cad
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_einrichtung as E
import werkstatt_worte as WORTE

PROTOKOLLE = ('2024-11-05', '2025-03-26', '2025-06-18', '2025-11-25')
WER = 'Claude Code'          # (the page says Claude at such a version)
GEDULD = 45          # seconds a call may take; what needs longer goes on by itself and is asked for again (clients and the https proxy give up after a minute)
KARTE = 15 * 60
HOCH = {'teil': 200 << 20, 'kontext': 1 << 30}
NETZE = ('stl', '3mf', 'step', 'stp', 'obj', 'ply')
HIER = Path(__file__).resolve().parent
_lock, _schwer = threading.Lock(), threading.BoundedSemaphore(2)          # (_schwer: two builds at a time, since the user works here too)
_karten, _auftraege, _falsch = {}, {}, {}          # tickets · {id: work that takes longer} · {address: [when a wrong key came]}


# ---------------------------------------------------------------- who may come in
def _schluessel():
    try:
        f = os.environ.get('VIBE_MCP_TOKEN')
        return Path(f).read_text(encoding='ascii').strip() if f else E.schluessel('mcp_token')
    except (OSError, UnicodeError):
        return ''


def _verschlossen(h):
    """None, or (code, why). The answer never says what was wrong with a key. The right one always opens: behind the https proxy everybody has one address, nobody may lock the others out"""
    soll, art, ist = _schluessel(), *((h.headers.get('Authorization') or '').strip() + ' ').split(' ', 1)
    if len(soll) < 32:
        return 503, 'Der Zugang ist noch nicht eingerichtet (vibe/deploy/mcp_anmelden.mjs).'
    if art.lower() == 'bearer' and hmac.compare_digest(ist.strip().encode(), soll.encode()):
        return None
    wer, jetzt = h.client_address[0], time.time()
    with _lock:
        for k in list(_falsch):
            _falsch[k] = [t for t in _falsch[k] if jetzt - t < 300]
            if not _falsch[k]:
                _falsch.pop(k)
        zahl = len(_falsch.setdefault(wer, []))
        if zahl < 20:
            _falsch[wer].append(jetzt)
    return (429, 'Zu viele falsche Schlüssel. In fünf Minuten wieder.') if zahl >= 20 else (401, 'Kein gültiger Schlüssel.')


def http(h, pfad):
    m = re.fullmatch(r'/mcp/(hinein|heraus)/([A-Za-z0-9_-]{20,80})', pfad)
    if m:
        return (_hinein if m[1] == 'hinein' else _heraus)(h, m[2])
    zu = _verschlossen(h)
    if zu:
        h.close_connection = True
        return h._send(zu[0], dict(error=zu[1]), extra={401: {'WWW-Authenticate': 'Bearer'}, 429: {'Retry-After': '300'}}.get(zu[0]))
    if pfad != '/mcp':
        return h._send(404, dict(error='Das gibt es hier nicht.'))
    if h.command != 'POST':          # (no stream of our own: the client may ask, the answer is no)
        return h._send(405, dict(error='Nur POST.'), extra={'Allow': 'POST'})
    n = int(h.headers.get('Content-Length') or 0)
    if not 0 < n <= 4 << 20:
        h.close_connection = True
        return h._send(413, dict(error='Höchstens 4 MB. Dateien gehen über das Werkzeug dateien.'))
    try:
        d = json.loads(h.rfile.read(n))
    except ValueError:
        return h._send(400, dict(jsonrpc='2.0', id=None, error=dict(code=-32700, message='Kein JSON.')))
    if isinstance(d, list):
        out = [a for a in (_rpc(h, m) for m in d[:20]) if a]
        return h._send(200, out) if out else h._send(202, b'')
    a = _rpc(h, d)
    return h._send(200, a) if a else h._send(202, b'')


def _rpc(h, m):
    if not isinstance(m, dict) or not isinstance(m.get('method'), str):
        return None if isinstance(m, dict) and ('result' in m or 'error' in m) else dict(jsonrpc='2.0', id=None, error=dict(code=-32600, message='Keine Anfrage.'))
    if m.get('id') is None:          # (a notification)
        return None
    ja = lambda r: dict(jsonrpc='2.0', id=m['id'], result=r)
    nein = lambda c, t: dict(jsonrpc='2.0', id=m['id'], error=dict(code=c, message=t))
    was, p = m['method'], m.get('params') if isinstance(m.get('params'), dict) else {}
    if was == 'initialize':
        v = p.get('protocolVersion')
        return ja(dict(protocolVersion=v if v in PROTOKOLLE else PROTOKOLLE[-1], capabilities=dict(tools={}), serverInfo=dict(name='vibefab', title='vibeFab', version='1.0.0'), instructions=WORTE.fuer(WOZU)))
    if was == 'ping':
        return ja({})
    if was == 'tools/list':
        return ja(json.loads(WORTE.fuer(json.dumps(dict(tools=WERKZEUGE), ensure_ascii=False))))
    if was != 'tools/call':
        return nein(-32601, 'Unbekannt: ' + was[:80])
    tun = TUN.get(p.get('name'))
    if not tun:
        return nein(-32602, 'Dieses Werkzeug gibt es nicht.')
    t, text = time.time(), ''
    try:
        d = p.get('arguments') or {}
        if not isinstance(d, dict):
            raise ValueError('arguments: ein Objekt.')
        fremd = set(d) - set(tun[1])
        if fremd:
            raise ValueError('%s kennt %s nicht. Es gibt: %s.' % (p['name'], ', '.join(sorted(map(str, fremd))), ', '.join(tun[1])))
        r = tun[0](d, h)
        return ja(r if isinstance(r, dict) and 'content' in r else dict(content=[dict(type='text', text=r if isinstance(r, str) else json.dumps(r, ensure_ascii=False, separators=(',', ':')))]))
    except (ValueError, LookupError, RuntimeError, P.Conflict, subprocess.TimeoutExpired, OSError) as e:
        text = 'Das hat zu lange gedauert.' if isinstance(e, subprocess.TimeoutExpired) else 'Es fehlt: %s' % e if isinstance(e, KeyError) else str(e) or type(e).__name__
    except Exception as e:          # (a mistake of ours: the log has it, the thread gets a sentence)
        print('mcp %s: %s: %s' % (p.get('name'), type(e).__name__, str(e)[:400]), flush=True)
        text = 'In vibeFab ging dabei etwas schief (%s).' % type(e).__name__
    finally:
        print('mcp: %s %.1f s%s' % (p.get('name'), time.time() - t, ' · ' + text[:200] if text else ''), flush=True)
    return ja(dict(isError=True, content=[dict(type='text', text=text)]))


# ---------------------------------------------------------------- small things
def _wurzel(h):
    """this server as the thread reached it"""
    w = (h.headers.get('Host') or '').strip()
    return ('http://' if re.search(r':\d+$', w) else 'https://') + w


def _seite(pid):
    """the project's page for the user: by its https name, else as the user's devices reach the server on the local network"""
    name = (os.environ.get('VIBE_PUBLIC_HOST') or '').strip()
    return '%s/p/%s/' % ('https://' + name if name else 'http://%s:%s' % (P.W.HOME_IP or '127.0.0.1', os.environ.get('VIBE_PORT') or 8765), pid)


def _pid(db, x):
    """an id, or a name when only one project is called so"""
    x = str(x or '').strip()
    if not x:
        raise ValueError('Welches Projekt? (projekt: Kennung oder Name, siehe projekte)')
    if ABLAGE.PID.fullmatch(x):
        if not db.execute('SELECT 1 FROM project WHERE id=?', (x,)).fetchone():
            raise ValueError('Dieses Projekt gibt es nicht (mehr).')
        return x
    alle = [(p['id'], p['name']) for p in _projekte(db)]
    da = [q for q in alle if q[1].casefold() == x.casefold()] or [q for q in alle if x.casefold() in q[1].casefold()]
    if len(da) == 1:
        return da[0][0]
    raise ValueError('Dieses Projekt gibt es nicht.' if not da else 'Mehrere Projekte passen: ' + ', '.join('%s [%s]' % (n, i) for i, n in da[:8]))


def _projekte(db):
    return [p for p in P.projects(db) if p['id'] != P.BOARD]


def _doc(db, pid):
    rid, doc = cad.rev(db, pid)
    return rid, doc, doc.get('parts') or {}


def _text(x, was, hoch, sonst=None):
    if x is None and sonst is not None:
        return sonst
    x = ' '.join(str(x or '').split())
    if not 0 < len(x) <= hoch:
        raise ValueError('%s: 1 bis %d Zeichen.' % (was, hoch))
    return x


def _oder_spaeter(pid, was, tun):
    """runs it beside; what is not done in GEDULD seconds is fetched later by its number"""
    k = secrets.token_hex(5)
    a = dict(t=time.time(), da=threading.Event(), pid=pid, was=was)

    def lauf():
        try:
            with _schwer:
                a['r'] = tun()
        except Exception as e:
            a['e'] = e
        a['da'].set()
    with _lock:
        for x in [x for x, v in _auftraege.items() if time.time() - v['t'] > 3600]:
            _auftraege.pop(x)
        _auftraege[k] = a
    threading.Thread(target=lauf, daemon=True, name='mcp-' + was).start()
    return _warte(k)


def _warte(k):
    a = _auftraege.get(str(k))
    if not a:
        raise ValueError('Diesen Auftrag gibt es nicht (mehr). Sieh mit projekte nach, was angekommen ist.')
    if not a['da'].wait(GEDULD):
        return dict(laeuft=round(time.time() - a['t']), auftrag=k, weiter='Dauert noch. Gleich noch einmal %s mit {"auftrag":"%s"}.' % (a['was'], k))
    with _lock:
        _auftraege.pop(str(k), None)
    if 'e' in a:
        raise a['e']
    return a['r']


def _werk(skript, args, eingabe=None, zeit=300):
    """a run in the CAD environment -> its JSON"""
    r = subprocess.run([cad.cad_python(), str(HIER / skript), *map(str, args)], input=json.dumps(eingabe) if eingabe is not None else None, capture_output=True, text=True, timeout=zeit)
    if r.returncode:
        z = (r.stderr or '').strip().splitlines()
        raise ValueError(z[-1][:400] if z else 'Die CAD-Umgebung hat nicht geantwortet.')
    return json.loads(r.stdout)


# ---------------------------------------------------------------- the words a thread writes -> what the builder keeps
WEGE = {'druck': '3D-Druck', 'fraesen': 'CNC-Fräsen auf der Carvera (vibemill)', 'laser': 'Laserschneiden und Gravur', 'platine': 'Platine', 'hand': 'von Hand'}
SEITEN = ('-Z', '+Z', '-Y', '+Y', '-X', '+X')
FELDER = {'id', 'name', 'skript', 'masse', 'merkmale', 'von', 'lage', 'material', 'weg', 'warum', 'farbe', 'druck', 'notiz', 'fuegen', 'lagen'}


def _wert(v, wo):
    """a number, yes/no as 1/0, or a tie to a measure of another part: {"teil", "mass", "faktor", "plus"} -> the builder's parameter reference"""
    if isinstance(v, bool):
        return int(v)
    if isinstance(v, dict) and 'teil' in v and 'mass' in v:
        if set(v) - {'teil', 'mass', 'faktor', 'plus'}:
            raise ValueError('Ein Bezug hat teil, mass, faktor, plus.')
        k, fid = str(v['teil']), None
        for f in (wo.get(k) or {}).get('features') or []:
            if v['mass'] in (f.get('args') or {}) or v['mass'] in (f.get('dimensions') or {}):
                fid = f['id']
        if not fid:
            raise ValueError('Das Maß %s gibt es bei %s nicht. Das Teil mit dem Maß muss davor kommen.' % (v['mass'], k))
        return {'part': k, 'feature': fid, 'parameter': v['mass'], **({'scale': v['faktor']} if 'faktor' in v else {}), **({'offset': v['plus']} if 'plus' in v else {})}
    if isinstance(v, dict) and 'summe' in v:
        return {'sum': [_wert(x, wo) for x in v['summe']]}
    return v


def _lage(l, wo):
    if not isinstance(l, dict) or set(l) - {'ort', 'drehung', 'auf'}:
        raise ValueError('lage: {"ort":[x,y,z], "drehung":[Grad um x,y,z], "auf":"<Teil, mit dem es mitgeht>"}.')
    out = dict(origin=[_wert(v, wo) for v in l.get('ort') or [0, 0, 0]])
    if l.get('drehung'):
        out['rotation'] = l['drehung']
    if l.get('auf'):
        out['parent'] = str(l['auf'])
    return out


def _herstellung(t, alt):
    """what the part is made of and how -> (manufacturing, role or None)"""
    m, rolle = copy.deepcopy(alt or {}), None
    if t.get('material') is not None:
        m['material'] = _text(t['material'], 'material', 200)
    if t.get('farbe') is not None:
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', str(t['farbe'])):
            raise ValueError('farbe: #rrggbb.')
        m['color'] = t['farbe']
    w = t.get('weg')
    if w is not None:
        if w in WEGE:
            m['process'], rolle = WEGE[w], 'made'
            m.pop('purchase', None)
        elif w in ('kaufen', 'bezug'):          # (bought, or the user's own item that is only there to design around)
            rolle = 'bought' if w == 'kaufen' else 'reference'
            for k in ('process', 'print', *(('purchase', 'orderSource', 'supplier') if w == 'bezug' else ())):
                m.pop(k, None)
        else:
            raise ValueError('weg: %s, kaufen oder bezug.' % ', '.join(WEGE))
        if w != 'druck':
            m.pop('print', None)
    d = t.get('druck')
    if d is not None:
        d = dict(seite=d) if isinstance(d, str) else d
        if not isinstance(d, dict) or d.get('seite') not in SEITEN:
            raise ValueError('druck: die Seite, die auf dem Druckbett liegt (%s), oder {"seite", "warum"}.' % ' '.join(SEITEN))
        m['print'] = dict(face=d['seite'], preset='Standard', reason=_text(d.get('warum'), 'druck.warum', 320, 'liegt ohne Stützen'))
    if t.get('warum') and m.get('print'):
        m['print']['reason'] = _text(t['warum'], 'warum', 320)
    elif t.get('warum'):
        m['notes'] = [x for x in m.get('notes') or [] if not x.startswith('Warum so: ')] + ['Warum so: ' + _text(t['warum'], 'warum', 320)]
    if t.get('lagen') is not None:          # (longer than the mill reaches: the sheet's parts, one per position)
        m['lagen'] = t['lagen']
        if not t['lagen']:
            m.pop('lagen')
    if t.get('notiz'):
        m['notes'] = (m.get('notes') or []) + [_text(t['notiz'], 'notiz', 480)]
    return m, rolle


def _namen_im(quelle):
    """the names a script uses, so that a measure nobody reads does not become a dead slider"""
    import ast
    try:
        b = ast.parse(quelle)
    except SyntaxError:
        return None          # (the check that follows says where)
    n = {x.id for x in ast.walk(b) if isinstance(x, ast.Name)}
    return n | {x.value for x in ast.walk(b) if isinstance(x, ast.Constant) and isinstance(x.value, str)}


def _merkmale(t, alt, wo, sagt):
    """the feature list of a part: one script, the builder's own features, or only other numbers in what is there"""
    masse = t.get('masse') or {}
    if not isinstance(masse, dict):
        raise ValueError('masse: {"name": Zahl}.')
    if t.get('merkmale') is not None:
        f = copy.deepcopy(t['merkmale'])
        if not isinstance(f, list) or not f or any(not isinstance(x, dict) or not x.get('id') or not x.get('type') for x in f):
            raise ValueError('merkmale: eine Liste aus {id, type, args, …} (anleitung merkmale).')
    else:
        f = copy.deepcopy((alt or {}).get('features') or [])
    s = next((x for x in f if x.get('type') == 'script'), None)
    if t.get('skript') is not None:
        if s is None:
            if f:
                raise ValueError('Dieses Teil besteht aus Merkmalen, nicht aus einem Skript. Ändere merkmale, oder nimm das Teil weg und leg es neu an.')
            s = dict(id='form', type='script', args={}, source='')
            f.append(s)
        s['source'] = str(t['skript'])
        da = _namen_im(s['source'])
        for k in [k for k in s['args'] if da is not None and k not in da and k not in masse]:
            s['args'].pop(k)
            sagt.append('Maß %s wird im Skript nicht mehr gebraucht und ist weg.' % k)
        tot = [k for k in masse if da is not None and k not in da and masse[k] is not None]
        if tot:
            raise ValueError('Das Skript benutzt %s nicht: Der Regler hätte keine Wirkung.' % ', '.join(tot))
    for k, v in masse.items():
        fid, _, k = k.rpartition('.')          # ("mulde.depth": a part of several features can have the same word twice)
        da = [x for x in f if k in (x.get('args') or {}) and fid in ('', x['id'])]
        if len(da) > 1:
            raise ValueError('%s gibt es mehrmals: %s.' % (k, ', '.join('%s.%s' % (x['id'], k) for x in da)))
        x = da[0] if da else s if t.get('skript') is not None and not fid else None
        if x is None:
            raise ValueError('Das Maß %s gibt es bei diesem Teil nicht.' % k)
        if v is None:
            x['args'].pop(k, None)
        else:
            x['args'][k] = _wert(v, wo)
    return f


def _aenderung(t, wo, sagt):
    """one part as the thread sent it -> what cad_batch wants. wo: the parts as they stand, with those already in this step"""
    if not isinstance(t, dict) or set(t) - FELDER:
        raise ValueError('Ein Teil hat %s.' % ', '.join(sorted(FELDER)))
    k = str(t.get('id') or '')
    if not cad.ID.fullmatch(k):
        raise ValueError('id: kurz, a-z, 0-9, - und _ (zum Beispiel "deckel"). Sie bleibt für immer.')
    alt, sagen = wo.get(k), []
    if alt and alt.get('policy') == 'source model':          # (a shape without source: what it is made of may change, its form comes with a new file)
        if t.get('skript') is None and t.get('merkmale') is None:
            if any(t.get(x) is not None for x in ('masse', 'von', 'lage', 'name', 'fuegen')):
                raise ValueError('%s kam als fertige Datei: Form, Name und Lage kommen mit einer neuen Datei (dateien), hier gehen nur Material und Weg.' % k)
            import project_rules
            jetzt, (m, rolle) = project_rules.role(alt), _herstellung(t, alt.get('manufacturing'))
            a = [dict(component=k, edit=dict(kind='specification', manufacturing=m))] if m != (alt.get('manufacturing') or {}) else []
            r = [dict(component=k, edit=dict(kind='role', role=rolle))] if rolle and rolle != jetzt else []
            return r + a if jetzt == 'reference' else a + r          # (an item of the user's own has no way of being made: first the one, then the other)
        neu = _aenderung(t, {x: p for x, p in wo.items() if x != k}, sagt)
        return [dict(removeComponents=[k]), *neu]
    d = {}
    if t.get('name') is not None:
        d['name'] = _text(t['name'], 'name', 120)
    elif not alt and not t.get('von'):
        raise ValueError('%s: Ein neues Teil braucht einen Namen, wie er es nennen würde.' % k)
    if t.get('lage') is not None:
        d['placement'] = _lage(t['lage'], wo)
    if t.get('fuegen') is not None:
        d['mates'] = t['fuegen']
    if t.get('von'):          # (one more of the same: it follows its master)
        if any(t.get(x) is not None for x in ('skript', 'masse', 'merkmale', 'material', 'weg', 'farbe', 'druck')):
            raise ValueError('%s ist eine Kopie von %s: Form und Material kommen von dort.' % (k, t['von']))
        return [dict(component=k, definition=dict(d, instanceOf=str(t['von'])))]
    if any(t.get(x) is not None for x in ('skript', 'masse', 'merkmale')):
        d['features'] = _merkmale(t, alt, wo, sagen)
        d['tip'] = len(d['features'])
    elif not alt:
        raise ValueError('%s: Ein neues Teil braucht skript (oder merkmale, oder von).' % k)
    if any(t.get(x) is not None for x in ('material', 'weg', 'farbe', 'druck', 'warum', 'notiz', 'lagen')):
        d['manufacturing'], rolle = _herstellung(t, (alt or {}).get('manufacturing'))
        if rolle:
            d['role'] = rolle
    sagt += ['%s: %s' % (k, x) for x in sagen]
    if alt and all(alt.get(x) == v for x, v in d.items()):
        sagt.append('%s: unverändert.' % k)
        return []
    return [dict(component=k, definition=d)]


def _nachher(parts, aenderungen):
    """the parts as they will be, as far as their shape goes: to build them once before anybody waits for the database"""
    p = copy.deepcopy(parts)
    for a in aenderungen:
        for k in a.get('removeComponents') or []:
            p.pop(k, None)
        if 'definition' not in a:
            continue
        k, d = a['component'], a['definition']
        c = p.setdefault(k, dict(id=k, name=k, policy='parametric', mates=[], moves=[], frame=cad.IDENTITY))
        c.update(copy.deepcopy(d))
        if c.get('instanceOf'):
            m = p[c['instanceOf']]
            c['instanceOf'] = m.get('instanceOf', m['id'])
            cad.sync_occurrence(c, p[c['instanceOf']])
        cad.sync_family(p, k)
    return p


def _speichern(pid, basis, nachricht, aenderungen):
    """all of it as one version. The shapes are built first, outside the lock that every other save in the house waits for"""
    import cad_batch
    with P.database() as db:
        head, _, parts = _doc(db, pid)
    try:
        p = _nachher(parts, aenderungen)
        neu = cad.impact(p, {a['component'] for a in aenderungen if 'definition' in a})
        form = cad.resolve(p, sorted(neu)) if neu else {}
    except (ValueError, KeyError, TypeError, AttributeError):          # (what is wrong with it the real save says better)
        form = {}
    cad.VORAB.d = {cad.built_key(form[k]): g for k, g in cad.kernel(form).items()} if form else {}
    try:
        with P.database() as db:
            r = cad_batch.commit_batch(db, pid, dict(base=head if basis is None else basis, message=nachricht, changes=aenderungen), WER)
            cad.publish_change(db, pid, r['revision'])
    finally:
        cad.VORAB.d = None
    return r['revision'], r['components']


# ---------------------------------------------------------------- what a thread sees of a project
def _regler(part):
    """its sliders as the user will see them, one line each"""
    import werkstatt_regler as R
    out, alle = [], (part.get('features') or [])[:part.get('tip') or 0]
    for f in alle:
        for a in R._args(f, list(f.get('args') or {})):
            z = '%s%s = %s' % (f['id'] + '.' if len(alle) > 1 else '', a['field'], ('%g' % a['value']))
            out.append('%s · %s · %s' % (z, a['label'], ', '.join('%g: %s' % tuple(w) for w in a['wahl']) if a.get('wahl') else '%g bis %g, Schritt %g%s' % (a['min'], a['max'], a['step'], ' ' + a['unit'] if a['unit'] else '')))
    return out


def _teil(db, doc, k, ganz=True):
    """one part in a few words"""
    import project_rules
    import werkstatt_wege as W
    p = doc['parts'][k]
    m, mm = p.get('manufacturing') or {}, W.groesse(db, doc, k, p)
    rolle = project_rules.role(p)
    w = 'bezug' if rolle == 'reference' else W.weg(p, mm)[0]
    out = dict(id=k, name=p.get('name') or k, weg=w, material=m.get('material') or '', mm=mm)
    if p.get('instanceOf'):
        out['von'] = p['instanceOf']
    elif p.get('policy') == 'source model':
        out['art'] = 'fertige Datei, ohne Maße'
    if ganz and rolle != 'reference':
        h = [x['text'] for x in W.pruefe(w, p, mm)]
        if h:
            out['hinweise'] = h
    if ganz and not p.get('instanceOf') and rolle == 'made':
        r = _regler(p)
        if r:
            out['regler'] = r
    return out


def projekte(d, h):
    with P.database() as db:
        if not d.get('projekt'):
            s, alle = str(d.get('suche') or '').casefold(), _projekte(db)
            da = [p for p in alle if s in p['name'].casefold() and not p.get('archived')] or [p for p in alle if s and s in p['name'].casefold()]
            return dict(projekte=[dict(id=p['id'], name=p['name'], version=p['revision'] or 0, **({'archiviert': True} if p.get('archived') else {})) for p in da[:40]], zahl=len(da))
        pid = _pid(db, d['projekt'])
        rid, doc, parts = _doc(db, pid)
        if d.get('teil'):
            k = str(d['teil'])
            if k not in parts:
                raise ValueError('Dieses Teil gibt es nicht. Es gibt: ' + ', '.join(list(parts)[:60]))
            p = parts[k]
            return dict(_teil(db, doc, k), version=rid, lage=p.get('placement') or {}, fuegen=p.get('mates') or [], herstellung=p.get('manufacturing') or {}, merkmale=p.get('features') or [])
        import werkstatt_slicer as SL
        name = P.project(db, pid)['name']
        out = dict(id=pid, name=name, link=_seite(pid), version=rid, teile=[_teil(db, doc, k, len(parts) <= 12) for k in list(parts)[:80]])
        if len(parts) > 80:
            out['mehr_teile'] = len(parts) - 80
        out['aenderungen'] = ['r%d %s: %s' % (r['id'], 'Claude' if re.search('claude|agent|codex', r['actor'], re.I) else 'Er', r['message']) for r in cad.revisions(db, pid)[:6]]
        try:
            out['druckdateien'] = [{k: v for k, v in dict(datei=x['datei'], teile=x['teile'], minuten=x['minuten'], gramm=x['gramm'], filament=x['filament'], alt=x['rev'] != rid or None).items() if v} for x in SL.dateien(db, pid)[:12]]
        except OSError:
            pass
        e = P.detail(db, pid)['entries']
        out['dateien'] = [x['content'] for x in e if x['kind'] in ('file', 'media')][:30]
        out['worte'] = [x['content'][:600] for x in e if x['kind'] == 'note'][:3]
        if db.execute("SELECT 1 FROM project_message WHERE project=? AND state IN ('queued','pending') LIMIT 1", (pid,)).fetchone():
            out['achtung'] = 'Der Agent in vibeFab arbeitet gerade an diesem Projekt.'
    import werkstatt_plan
    v = (werkstatt_plan._load(pid)['versionen'] or [None])[-1]
    if v:
        out['plan'] = dict(version=v['n'], satz=v['plan'].get('satz'))
    return out


def projekt_anlegen(d, h):
    name, wozu = _text(d.get('name'), 'name', 60), str(d.get('wozu') or '').strip()
    if not 0 < len(wozu) <= 20000:
        raise ValueError('wozu: was es werden soll und wofür, in seinen Worten (bis 20000 Zeichen). Daraus lesen Plan und Agent später.')
    with P.database() as db:
        gleich = next((p for p in _projekte(db) if p['name'].casefold() == name.casefold() and not p.get('archived')), None)
        if gleich:
            raise ValueError('%s gibt es schon [%s]. Arbeite dort weiter, oder nimm einen anderen Namen.' % (name, gleich['id']))
        pid = P.create(db, name)
        P.entry(db, pid, P.uid(), 'note', wozu)
        db.commit()
        links, gelesen = [str(x) for x in d.get('links') or []][:5], None
        if links:
            import werkstatt_kontext
            gelesen = werkstatt_kontext.lesen(db, pid, links)
    P.W.add_event(WER, 'start', 'CAD', 'Projekt angelegt: ' + name, project=pid)
    return dict(id=pid, name=name, link=_seite(pid), weiter='Bilder und Unterlagen mit dateien (als kontext), Teile mit bauen oder als fertige Datei mit dateien (als teil).', **({'links': gelesen} if gelesen else {}))


# ---------------------------------------------------------------- building
def bauen(d, h):
    if d.get('auftrag'):
        return _warte(d['auftrag'])
    with P.database() as db:
        pid = _pid(db, d.get('projekt'))
    if d.get('zurueck_zu') is not None:
        return _zurueck(pid, d['zurueck_zu'])
    teile, weg = d.get('teile') or [], [str(x) for x in d.get('weg_damit') or []]
    probe = d.get('probe')
    if not isinstance(teile, list) or not (teile or weg or probe or d.get('gelenke')) or len(teile) > 50:
        raise ValueError('teile: 1 bis 50 Teile (anleitung start). Oder weg_damit, zurueck_zu, probe.')
    return _oder_spaeter(pid, 'bauen', lambda: _bauen(pid, d, teile, weg, probe))


def _bauen(pid, d, teile, weg, probe):
    t0, sagt = time.time(), []
    with P.database() as db:
        rid, doc, parts = _doc(db, pid)
    basis = d.get('basis')
    if basis is not None and type(basis) is not int:
        raise ValueError('basis: die Versionsnummer, auf die sich Deine Änderung bezieht.')
    wo, liste = dict(parts), [dict(removeComponents=weg)] if weg else []
    for k in weg:
        if k not in parts:
            raise ValueError('%s gibt es nicht.' % k)
        wo.pop(k)
    for t in teile:
        a = _aenderung(t, wo, sagt)
        liste += a
        wo = _nachher(wo, a) if a else wo
    keys = [str(t['id']) for t in teile]
    if liste:
        rid, geaendert = _speichern(pid, basis, _text(d.get('nachricht'), 'nachricht (was sich ändert, höchstens 6 Wörter)', 120), liste)
        keys = list(dict.fromkeys(keys + [k for k in geaendert if k not in weg]))
        _plan_gebaut(pid)
    if d.get('gelenke'):
        import werkstatt_bewegung as B
        with P.database() as db:
            B.speichern(db, pid, dict(gelenke=d['gelenke'], kopplungen=d.get('kopplungen') or []))
        sagt.append('%d Gelenke gespeichert: Er zieht sie in der 3D-Ansicht.' % len(d['gelenke']))
    with P.database() as db:
        rid, doc, parts = _doc(db, pid)
        out = dict(version=rid, link=_seite(pid), teile=[_teil(db, doc, k) for k in keys if k in parts][:40])
    if sagt:
        out['dazu'] = sagt
    if probe:
        out['probe'] = _probe(doc, [str(x) for x in probe] if isinstance(probe, list) else keys or [k for k, p in parts.items() if not p.get('instanceOf')])
    elif liste and 1 < len([p for p in parts.values() if p.get('tip')]) <= 40 and time.time() - t0 < 30:
        s = _ueberschneidungen(pid, rid, parts)
        if s:
            out['ueberschneidungen'] = s
    return out


def _zurueck(pid, n):
    """an earlier version again, as a new one: the same as the page's button"""
    with P.database() as db:
        head = cad.rev(db, pid)[0]
        r = cad.commit(db, pid, dict(base=head, restore=n, message='Zurück zu r%s' % n), WER)
        cad.publish_change(db, pid, r)
        rid, doc, parts = _doc(db, pid)
        return dict(version=rid, link=_seite(pid), teile=[_teil(db, doc, k, False) for k in list(parts)[:60]])


def _ueberschneidungen(pid, rid, parts):
    """solids that run into one another, by the builder's own exact check"""
    try:
        r = _werk('installed_fit.py', [pid, rid], zeit=60)
    except (ValueError, subprocess.TimeoutExpired):
        return None
    return [dict(teile=[parts[k].get('name') or k for k in x['parts']], mm3=round(max(q['volumeMm3'] for q in x['positions']), 2)) for x in r.get('overlaps') or [] if max(q['volumeMm3'] for q in x['positions']) > .01][:12]


def _probe(doc, keys):
    """every slider once at each of its ends, every choice once: whatever the user can set must build"""
    import werkstatt_regler as R
    import werkstatt_wege as W
    out = []
    for k in keys[:4]:
        p = doc['parts'].get(k)
        if not p or p.get('instanceOf') or not p.get('tip'):
            continue
        form, proben = cad.resolve(doc['parts'], [k])[k], []
        for i, f in enumerate(p['features'][:p['tip']]):
            for a in R._args(f, list(f.get('args') or {})):
                werte = [w for w, _ in a['wahl']] if a.get('wahl') else a.get('fest') or [a['min'], a['max']]
                proben += [dict(name=a['field'], wert=int(w) if float(w).is_integer() else w, merkmal=i) for w in werte if w != a['value']]
        r = _werk('werkstatt_mcp_cad.py', ['probe'], dict(teil=form, proben=proben[:60]), 600) if proben else []
        w = W.weg(p)[0]
        for x in r:          # (it builds, but no available machine makes it that big)
            mm = x.pop('mm', None)
            zu = next((q['text'] for q in W.pruefe(w, p, mm) if q['stufe'] == 'stopp'), None) if mm else None
            if zu:
                x['fehler'] = zu
        out.append(dict(teil=k, geprueft=len(r), geht_nicht=[x for x in r if x.get('fehler')]))
    return out


def _plan_gebaut(pid):
    """a plan this thread wrote counts as built once its parts are there: the page does not offer to build it again"""
    import werkstatt_plan as W
    with W._lock:
        d = W._load(pid)
        v = d['versionen'][-1] if d['versionen'] else None
        if v and v.get('von') and d.get('gebaut') != v['n']:
            d['gebaut'] = v['n']
            W._save(pid, d)


# ---------------------------------------------------------------- pictures
def bild(d, h):
    with P.database() as db:
        pid = _pid(db, d.get('projekt'))
        if not cad.rev(db, pid)[0]:
            raise ValueError('Dieses Projekt hat noch kein Modell.')
    a = dict(view=d.get('ansicht') or 'views')
    if d.get('teil'):
        a['component'] = str(d['teil'])
    if d.get('version'):
        a['revision'] = int(d['version'])
    if d.get('schnitt'):
        a.update(view='section', section=dict(normal=str(d['schnitt'])) if isinstance(d['schnitt'], str) else {'normal': d['schnitt'].get('seite', '+X'), **({'point': d['schnitt']['punkt']} if d['schnitt'].get('punkt') else {}), **({'offset': d['schnitt']['weg']} if d['schnitt'].get('weg') else {})})
    if a['view'] != 'views':
        a['size'] = [1000, 750]
    r = _werk('project_render.py', [pid, 'render'], a, 170)
    return dict(content=[dict(type='text', text=re.sub(r' Use zoom with id .*$', '', r['content'][0]['text'])), r['content'][1]])


# ---------------------------------------------------------------- files, past the model
def _name(x):
    """a file name and nothing else; it also stands in a command that a shell runs, so nothing that a shell would do something with"""
    n = re.sub(r'[\x00-\x1f\x7f/\\:*?"<>|$`!]+', '_', str(x or '').replace('\\', '/').rsplit('/', 1)[-1]).strip(' .')
    if not n or len(n) > 200:
        raise ValueError('name: der Dateiname, ohne Ordner.')
    return n


def _karte(**k):
    s = secrets.token_urlsafe(24)
    with _lock:
        for x in [x for x, v in _karten.items() if v['bis'] < time.time()]:
            _karten.pop(x)
        _karten[s] = dict(k, bis=time.time() + KARTE)
    return s


def dateien(d, h):
    with P.database() as db:
        pid = _pid(db, d.get('projekt'))
        rid, doc, parts = _doc(db, pid)
        hinein, heraus = [], []
        for x in (d.get('hinein') or [])[:20]:
            n, als = _name(x.get('name')), x.get('als') or 'kontext'
            if als not in HOCH:
                raise ValueError('als: kontext oder teil.')
            k = dict(pid=pid, name=n, als=als)
            if als == 'teil':
                e = n.rsplit('.', 1)[-1].lower() if '.' in n else ''
                if e not in NETZE:
                    raise ValueError('%s: Ein Teil kommt als %s.' % (n, ', '.join(NETZE)))
                t = {q: x[q] for q in ('id', 'material', 'weg', 'warum', 'farbe', 'druck') if x.get(q) is not None}
                if not cad.ID.fullmatch(str(t.get('id') or '')):
                    raise ValueError('%s: Ein Teil braucht eine id (a-z, 0-9, -, _). Mit der id eines Teils, das es schon gibt, wird es ersetzt.' % n)
                alt = parts.get(t['id'])
                if alt and alt.get('policy') != 'source model':
                    raise ValueError('%s ist ein Teil mit Quelltext. Ändere es mit bauen, oder nimm eine andere id.' % t['id'])
                _herstellung(t, {})          # (says now what is wrong, not after the upload)
                k.update(teil=t, teilname=_text(x.get('teilname') or re.sub(r'\.[^.]*$', '', n), 'teilname', 120), endung=e, einzeln=bool(x.get('einzeln')), massstab=x.get('massstab'), lage=_lage({q: v for q, v in x['lage'].items() if q != 'auf'}, parts) if x.get('lage') else None)
            u = _wurzel(h) + '/mcp/hinein/' + _karte(**k)
            hinein.append(dict(name=n, befehl='curl -sS --data-binary @"%s" "%s"' % (n, u)))
        for x in (d.get('heraus') or [])[:20]:
            if x.get('teil'):
                k, f = str(x['teil']), str(x.get('format') or 'stl').lower()
                if k not in parts or f not in ('stl', 'step'):
                    raise ValueError('heraus: teil (eine id) mit format stl oder step, oder datei.')
                if f == 'step' and not parts[k].get('tip'):
                    raise ValueError('%s kam als fertige Datei: Davon gibt es nur das STL, oder die Datei selbst (datei).' % k)
                n = '%s.%s' % (ABLAGE.teil(parts[k].get('name') or k), f)
                s = dict(pid=pid, teil=k, format=f, rev=rid)
            else:
                n = _name(x.get('datei'))
                s = dict(pid=pid, datei=n)
                _finde(db, pid, n)
            heraus.append(dict(name=n, befehl='curl -sS -o "%s" "%s/mcp/heraus/%s"' % (n, _wurzel(h), _karte(name=n, heraus=s))))
    if not hinein and not heraus:
        raise ValueError('hinein: [{name, als}] oder heraus: [{teil, format}] oder [{datei}].')
    return dict(**({'hinein': hinein} if hinein else {}), **({'heraus': heraus} if heraus else {}), gilt='15 Minuten, hinein je einmal. Im Ordner der Datei ausführen; die Antwort von curl sagt, was angekommen ist.')


def _finde(db, pid, n):
    """a print file, or a file of the project's context -> its path"""
    import werkstatt_slicer as SL
    if SL.NAME.fullmatch(n):
        return SL._finde(db, pid, n)
    e = next((e for e in P.detail(db, pid)['entries'] if e['kind'] in ('file', 'media') and _name(e['content']) == n), None)
    if not e or not (P.ROOT / 'media' / e['id']).is_file():
        raise ValueError('Diese Datei gibt es in dem Projekt nicht: ' + n)
    return P.ROOT / 'media' / e['id']


def _hinein(h, karte):
    if h.command != 'POST':
        return h._send(405, dict(error='Nur POST (curl --data-binary).'), extra={'Allow': 'POST'})
    with _lock:
        k = _karten.pop(karte, None)
    if not k or k['bis'] < time.time() or 'heraus' in k:
        h.close_connection = True
        return h._send(410, dict(error='Diese Adresse gilt nicht mehr. Hol mit dateien eine neue.'))
    n = int(h.headers.get('Content-Length') or 0)
    if not 0 < n <= HOCH[k['als']]:
        h.close_connection = True
        return h._send(413, dict(error='Leer oder zu groß (höchstens %d MB).' % (HOCH[k['als']] >> 20)))
    if k['als'] == 'kontext':
        import project_http
        with P.database() as db:
            P.project(db, k['pid'])
            return project_http.upload(h, db, k['pid'], dict(name=[k['name']]), files=True)
    ordner = ABLAGE.arbeit('mcp')
    try:
        f = ordner / ('teil.' + k['endung'])
        with f.open('wb') as out:
            while n:
                b = h.rfile.read(min(1 << 20, n))
                if not b:
                    raise ValueError('Die Übertragung brach ab.')
                out.write(b)
                n -= len(b)
        r = _fertiges_teil(k, f)
        print('mcp: %s als Teil von %s' % (k['name'], k['pid']), flush=True)
        return h._send(201, r)
    except (ValueError, subprocess.TimeoutExpired) as e:
        return h._send(400, dict(error='Das hat zu lange gedauert.' if isinstance(e, subprocess.TimeoutExpired) else str(e)))
    except (TypeError, KeyError, OSError) as e:
        print('mcp hinein: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
        return h._send(500, dict(error='In vibeFab ging dabei etwas schief (%s).' % type(e).__name__))
    finally:
        shutil.rmtree(ordner, ignore_errors=True)


def _fertiges_teil(k, f):
    """a shape without source as a part of the model. The page treats it like any other, only its measures are fixed (as project_import does with a whole saved model)"""
    l = k.get('lage') or {}
    a = dict(endung=k['endung'], name=k['teilname'], einzeln=k['einzeln'], massstab=k['massstab'], ort=l.get('origin'), drehung=l.get('rotation'))
    auftrag = f.with_name('auftrag.json')
    auftrag.write_text(json.dumps(a), encoding='utf-8')
    netze = _werk('werkstatt_mcp_cad.py', ['lesen', f, auftrag], zeit=280)['teile']
    if len(netze) > 60:
        raise ValueError('%d Körper: zu viele Teile. Ohne einzeln wird die Datei ein einziges Teil.' % len(netze))
    m, rolle = _herstellung(k['teil'], {})
    m['provenance'] = ['Datei %s, %s' % (k['name'][:200], time.strftime('%d.%m.%Y'))]
    cad.validate_manufacturing(m)
    with P.database() as db:
        db.execute('BEGIN IMMEDIATE')
        head, doc, _ = _doc(db, k['pid'])
        parts, neu, gibt = doc.setdefault('parts', {}), {}, []
        for i, n in enumerate(netze):
            key = k['teil']['id'] + ('-%d' % (i + 1) if len(netze) > 1 else '')
            alt = parts.get(key)
            if alt and alt.get('policy') != 'source model':
                raise ValueError('%s ist ein Teil mit Quelltext.' % key)
            parts[key] = dict(id=key, name=n['name'], policy='source model', features=[], tip=0, frame=cad.IDENTITY, mates=(alt or {}).get('mates') or [], moves=[], role=rolle or (alt or {}).get('role') or 'made',
                              manufacturing=dict((alt or {}).get('manufacturing') or {}, **m))
            neu[key] = dict(v=n['v'], f=n['f'], volume=n['volume'])
            gibt.append(dict(id=key, name=n['name'], mm=n['mm'], **({} if n['dicht'] else {'hinweis': 'Das Netz hat Löcher. Drucken geht oft trotzdem, sieh Dir das Ergebnis im Slicer an.'})))
        doc['working'] = True
        r = cad.append(db, k['pid'], head, doc, WER, ('%s ersetzt' if alt else '%s dazu') % k['teilname'][:100], set(neu), neu)
        eid = P.uid()          # (the file itself stays with the project: the agent there can look into it, and it can be had back)
        shutil.copyfile(f, P.ROOT / 'media' / eid)
        P.entry(db, k['pid'], eid, 'file', k['name'], mimetypes.guess_type(k['name'])[0] or 'application/octet-stream', f.stat().st_size)
        cad.publish_change(db, k['pid'], r)
    return dict(version=r, teile=gibt, link=_seite(k['pid']))


def _heraus(h, karte):
    if h.command != 'GET':
        return h._send(405, dict(error='Nur GET.'), extra={'Allow': 'GET'})
    with _lock:
        k = _karten.get(karte)
    if not k or k['bis'] < time.time() or 'heraus' not in k:
        return h._send(410, dict(error='Diese Adresse gilt nicht mehr. Hol mit dateien eine neue.'))
    s, ordner = k['heraus'], None
    try:
        with P.database() as db:
            if s.get('datei'):
                f = _finde(db, s['pid'], s['datei'])
            else:
                ordner = ABLAGE.arbeit('mcp')
                f = ordner / 'teil'
                doc = cad.rev(db, s['pid'], s['rev'])[1]
                if s['format'] == 'stl':
                    import print_beds
                    import werkstatt_slicer as SL
                    v, dreiecke, _ = SL._netz(db, doc, s['teil'])
                    f.write_bytes(SL._stl(v, dreiecke))
        if s.get('format') == 'step':
            _werk('werkstatt_mcp_cad.py', ['step', f], dict(teil=dict(cad.resolve(doc['parts'], [s['teil']])[s['teil']], frame=cad.IDENTITY)))
        h.send_response(200)
        for a, b in (('Content-Type', 'application/octet-stream'), ('Content-Length', f.stat().st_size), ('Content-Disposition', 'attachment; filename="%s"' % k['name'].encode('ascii', 'replace').decode().replace('?', '_')), ('Cache-Control', 'no-store'), ('X-Content-Type-Options', 'nosniff')):
            h.send_header(a, str(b))
        h.end_headers()
        with f.open('rb') as q:
            shutil.copyfileobj(q, h.wfile, 1 << 20)
    except (ValueError, LookupError) as e:
        return h._send(404, dict(error=str(e)))
    finally:
        if ordner:
            shutil.rmtree(ordner, ignore_errors=True)


# ---------------------------------------------------------------- the plan
def _passt(s, x, wo='plan'):
    """the little of JSON Schema that werkstatt_plan.SCHEMA uses, in sentences"""
    if 'enum' in s:
        if x not in s['enum']:
            raise ValueError('%s: eines von %s.' % (wo, ', '.join(map(str, s['enum']))))
        return
    t = s.get('type')
    if t == 'object':
        if not isinstance(x, dict):
            raise ValueError('%s: ein Objekt.' % wo)
        fehlt, fremd = [k for k in s.get('required', ()) if k not in x], [k for k in x if k not in s['properties']]
        if fehlt or fremd:
            raise ValueError('%s: %s' % (wo, '; '.join(q for q in ('es fehlt ' + ', '.join(fehlt) if fehlt else '', 'unbekannt ist ' + ', '.join(fremd) if fremd else '') if q)))
        for k, v in x.items():
            _passt(s['properties'][k], v, wo + '.' + k)
    elif t == 'array':
        if not isinstance(x, list) or len(x) > s.get('maxItems', 60):
            raise ValueError('%s: eine Liste%s.' % (wo, ', höchstens %d' % s['maxItems'] if 'maxItems' in s else ''))
        for i, v in enumerate(x):
            _passt(s['items'], v, '%s[%d]' % (wo, i))
    elif t in ('integer', 'number'):
        if isinstance(x, bool) or not isinstance(x, int if t == 'integer' else (int, float)) or x < s.get('minimum', x):
            raise ValueError('%s: eine Zahl.' % wo)
    elif not isinstance(x, str) or len(x) > 2000:
        raise ValueError('%s: ein Text.' % wo)


def plan(d, h):
    import werkstatt_plan as W
    with P.database() as db:
        pid = _pid(db, d.get('projekt'))
    if d.get('vermerk'):
        with W._lock:
            x = W._load(pid)
            x['vermerke'] = ((x.get('vermerke') or []) + [dict(t=round(time.time()), text=_text(d['vermerk'], 'vermerk', 300))])[-30:]
            W._save(pid, x)
        return dict(ok=True)
    if d.get('schreiben') is None:
        x = W._load(pid)
        v = x['versionen'][-1] if x['versionen'] else None
        if not v:
            return dict(plan=None, hinweis='Es gibt noch keinen Plan. Die Felder erklärt anleitung plan.')
        return dict(version=v['n'], plan=W._jetzt(pid, v['plan']), seine_antworten=W._gemerkt(x), vermerke=[y['text'] for y in x.get('vermerke') or []])
    p = d['schreiben']
    p.setdefault('gehoert_ihm', [])          # (nobody has to know of it: only someone who has heard of a piece the user owns)
    _passt(W.SCHEMA, p)
    if not p['baugruppen']:
        raise ValueError('plan.baugruppen: mindestens eine.')
    if W._jobs.get(pid):
        raise P.Conflict('Der Plan wird in vibeFab gerade durchdacht. Warte, bis er da ist, und bau darauf auf.')
    W._eintragen(pid, p)
    n = W.ablegen(pid, p, _text(d.get('nachricht'), 'nachricht (was neu ist)', 200, 'Plan aus einer anderen Sitzung'), von=WER)
    return dict(version=n, link=_seite(pid))


# ---------------------------------------------------------------- slicing
def _anordnen(db, doc, keys):
    """[[{id, m, x, y}]]: the parts on as few beds as they need, each on its print face; the front of the bed stays free for the purge line"""
    import print_beds as B
    import werkstatt_slicer as SL
    feld = dict(volume=(SL.BETT[0], SL.BETT[1] - SL.VORN, SL.BETT[2]), clearance=6)
    dinge, m = [], {}
    for n, k in enumerate(keys):
        netz = SL._netz(db, doc, k)
        s = (((doc['parts'][k].get('manufacturing') or {}).get('print')) or {}).get('face') or B.build_face(netz, feld)
        gr = B.orientations(netz[0], netz[2], s)[0]
        if gr[2] > SL.BETT[2] or max(gr[:2]) > SL.BETT[0] - 12 or min(gr[:2]) > SL.BETT[1] - SL.VORN - 12:
            raise ValueError('%s passt so nicht auf das Druckbett (%s mm).' % (k, ' × '.join('%g' % round(x, 1) for x in gr)))
        m[k] = SL._matrix(s)
        dinge.append(dict(id=k, copy=n, face=s, size=gr))
    betten = []
    for b in B.nest(dinge, feld):
        betten.append([])
        for p in b:
            q = m[p['id']]
            if p['rotate']:          # (a quarter turn on the bed)
                q = [-x for x in q[3:6]] + q[0:3] + q[6:9]
            betten[-1].append(dict(id=p['id'], m=q, x=round(p['x'] + p['w'] / 2, 2), y=round(p['y'] + p['d'] / 2 + SL.VORN, 2), f=0))
    return betten


def slicen(d, h):
    import werkstatt_slicer as SL
    with P.database() as db:
        pid = _pid(db, d.get('projekt'))
        rid, doc, parts = _doc(db, pid)
        start = any(k in d for k in ('teile', 'spule', 'stoff', 'schicht', 'fuellung', 'muster', 'waende', 'stuetzen', 'rand', 'platte', 'name', 'jetzt'))
        if start:
            kann = SL.druckteile(doc)
            keys = [str(x) for x in d.get('teile') or kann]
            falsch = [k for k in keys if k not in kann]
            if falsch or not keys:
                raise ValueError('Wird nicht gedruckt oder gibt es nicht: %s. Gedruckt werden: %s.' % (', '.join(falsch) or 'keins', ', '.join(kann) or 'keins'))
            stoffe = {}
            for k in keys:
                stoffe.setdefault(SL.filament((kann[k].get('manufacturing') or {}).get('material')), []).append(k)
            spule = next((s for s in SL._alle_spulen() if s['id'] == str(d['spule'])), None) if d.get('spule') else None
            if d.get('spule') and not spule:
                raise ValueError('Diese Spule gibt es nicht. Die Kennungen stehen in bestand filament.')
            if not spule and not d.get('stoff') and len(stoffe) > 1:
                raise ValueError('Verschiedene Materialien gehen hier nicht auf eine Platte. Je Material ein Aufruf: %s.' % '; '.join('%s: %s' % (s, ', '.join(k)) for s, k in stoffe.items()))
            stoff = spule['stoff'] if spule else str(d.get('stoff') or next(iter(stoffe)))
            betten = _anordnen(db, doc, keys)
            if len(betten) > 1:
                return dict(platten=[[t['id'] for t in b] for b in betten], hinweis='Das braucht %d Druckplatten. Je Platte ein Aufruf mit teile.' % len(betten))
            gross = max(keys, key=lambda k: math.prod(SL._netz(db, doc, k)[2]))
            name = d.get('name') or str(kann[gross].get('name') or gross)          # (the printer's screen shows some fourteen characters: the biggest thing on the plate, not the first by the alphabet)
            farbe = spule.get('farbe') if spule else next((c for c in ((kann[k].get('manufacturing') or {}).get('color') for k in keys) if c), None)
            req = dict(teile=betten[0], filamente=[dict(stoff=stoff, farbe=farbe or '', duese=1, spule=str(d.get('spule') or ''))], lage=str(d.get('schicht') or '0.20'), fuellung=d.get('fuellung', 15), muster=d.get('muster') or 'grid',
                       waende=d.get('waende', 3), stuetzen=d.get('stuetzen') or 'aus', rand=d.get('rand') or 'aus', platte=d.get('platte') or 'textur', pausen=[], name=_text(name, 'name', 200))
        elif not SL.job(pid):
            return dict(dateien=[{k: x[k] for k in ('datei', 'teile', 'minuten', 'gramm', 'filament')} for x in SL.dateien(db, pid)[:12]], hinweis='Hier läuft nichts. Zum Slicen teile angeben, oder {"jetzt": true} für alle Druckteile.')
    if start:
        SL.schneiden(pid, req)
    ende = time.time() + GEDULD
    while (SL.job(pid) or {}).get('zustand') == 'laeuft' and time.time() < ende:
        time.sleep(.5)
    j = SL.job(pid)
    if j['zustand'] == 'laeuft':
        return dict(laeuft=j['seit'], weiter='Der Rechenserver slict noch. Gleich noch einmal slicen nur mit projekt.')
    SL.gesehen(pid, j['id'])          # (the thread has the answer: the user's phone need not ring for it)
    if j['zustand'] == 'fehler':
        raise RuntimeError(j.get('fehler') or 'Das Slicen ging nicht.')
    e = j['ergebnis']
    return dict(datei=e['datei'], minuten=e['minuten'], gramm=e['gramm'], filament=e['stoff'], hinweise=e['hinweise'], ordner=e['pfad'], teile=j['teile'], link=_seite(pid) + '#ws=design&vibe=fertigen')


# ---------------------------------------------------------------- what the user has
def bestand(d, h):
    import werkstatt_bestand as B
    import werkstatt_koennen
    import werkstatt_slicer as SL
    import werkstatt_wege as W
    g, s = d.get('gruppe'), str(d.get('suche') or '').casefold()
    maschinen = [werkstatt_koennen.drucker() or 'Kein 3D-Drucker eingerichtet.',
                 'Makera Carvera Air (Fräsen, Laser, 4. Achse): Rohling bis %d × %d mm, 2,5D von oben. Holz, Aluminium, Messing und Kunststoff rechnet vibeFab selbst (Metall von oben bis 11 mm tief, langsam). Kein Stahl. %s' % (*W.CARVERA[:2], werkstatt_koennen.fraese(kurz=True)),
                 'Platinen: selbst gefräst bis %d × %d mm, einseitig, oder bestellt.' % W.PLATINE, 'Von Hand: Löten, Sägen, Bohren, Kleben, Schleifen, Silikonformen, Epoxid.']
    if g == 'maschinen':
        return '\n'.join(maschinen)
    if g == 'filament':
        z = ['[%s] %s · %s%s%s%s' % (x['id'], x['name'], x.get('stoff') or '?', ' · ' + x['farbe'] if x.get('farbe') else '', ' · noch %g g' % x['rest_g'] if x.get('rest_g') is not None else '', ' · steckt im Drucker (%s)' % x['fach'] if x.get('fach') else '') for x in SL._alle_spulen() if x.get('rest_g') is None or x['rest_g'] > 5]
    elif g and g not in B.NAMEN:
        raise ValueError('gruppe: maschinen, %s.' % ', '.join(B.NAMEN))
    else:
        z = B.als_text([g] if g else None).splitlines()
    z = [x for x in z if s in x.casefold()] if s else z
    return '\n'.join(z)[:9000] or 'Dazu ist nichts eingetragen.'


# ---------------------------------------------------------------- the rule book: short here, the long parts straight from the places that hold them
def anleitung(d, h):
    import cad_script
    import werkstatt_plan
    t = d.get('thema') or 'start'
    if t == 'start':
        return START % dict(zeichen=20000, sekunden=cad_script.LIMITS['wall'], flaechen=cad_script.LIMITS['faces'])
    if t == 'merkmale':
        return json.dumps(dict(felder=cad.schema.field_guide(), **{k: v for k, v in cad.schema.GUIDE.items() if k != 'check'}), ensure_ascii=False)
    if t == 'plan':
        s = werkstatt_plan.SYSTEM
        return 'plan {"projekt", "schreiben": {...}, "nachricht"} legt eine neue Version an. Alle Felder sind Pflicht, leere Listen sind erlaubt.\n\n' + s[s.index('So schreibst Du'):s.index('Bilder, Dateien, Webseiten')] + '\nSCHEMA:\n' + json.dumps(werkstatt_plan.SCHEMA, ensure_ascii=False, separators=(',', ':'))
    if t == 'beispiel':
        b = json.loads((HIER / 'werkstatt_mcp_beispiel.json').read_text(encoding='utf-8'))
        return 'Ein Gridfinity-Generator, so wie bauen ihn nimmt (skript als Text in einer Zeile mit \\n). Er ist mit probe geprüft.\n\n' + '\n\n'.join('%s\n```python\n%s\n```' % (json.dumps({k: v for k, v in x.items() if k != 'skript'}, ensure_ascii=False), x['skript']) for x in b['teile'])
    buch = dict(werkstatt='werkstatt', druck='fdm', holz='wood', blech='sheet_metal', mechanik='mechanisms', elektronik='electrical').get(t)
    if not buch:
        raise ValueError('thema: %s.' % ', '.join(THEMEN))
    return re.sub(r'<!-- summary: .*? -->\n*', '', P.W.playbook_module(buch))


START = '''# So kommt ein Projekt nach vibeFab

vibeFab ist @NAMES@ Werkstatt-Programm. Er sieht dort jedes Projekt mit 3D-Modell, Teileliste, Reglern für die Maße, Versionen, Plan, Slicer und Fräsplanung. Was Du mit diesen Werkzeugen anlegst, verhält sich genauso wie von vibeFabs eigenem Agenten gebaut.

Ablauf: bestand (was hat er?) → projekt_anlegen → dateien (Bilder, Unterlagen als kontext) → bauen → bild ansehen und nachbessern → slicen. Ein plan lohnt sich bei mehr als zwei, drei Teilen.

## Teile (bauen)
- Ein Teil ist ein einziger Körper. Alles, was sich bewegt, ein anderes Material hat oder extra gemacht wird, ist ein eigenes Teil. Mehrere gleiche: einmal bauen, weitere mit {"id", "von": "<id>", "lage"}.
- Ein Regler ändert ein Teil, er kann keines verschwinden lassen. Was wahlweise dabei ist (ein Deckel), ist ein eigenes Teil ohne Ja/Nein-Regler und ohne Platzhalter: Beim Slicen wählt @NAME@, was aufs Druckbett kommt.
- skript: CadQuery-Python, Millimeter, weist result zu (cq.Workplane oder Solid). cq, math und np sind da, sonst nichts: keine Dateien, kein Netz, kein getattr/open/eval, keine Namen mit __. Dazu ein Baukasten, der nicht abbricht: drehform(aussen(w, t), hoehe, wand, boden, oben=…) für alles Geriffelte, Gedrehte, Gewellte, gewinde(d, steigung, laenge), schrift(text, hoehe, dicke), waben(laenge, breite, dicke, weite, steg), rund(k, kanten, r), fase(k, kanten, f); Maße heißen nie so. Höchstens %(zeichen)d Zeichen, %(sekunden)d s, %(flaechen)d Flächen.
- masse: {"name": Zahl}. Jedes Maß ist im Skript eine Variable gleichen Namens und in vibeFab ein Regler. Jede Größe, an der @NAME@ drehen könnte, gehört hierher, keine nackten Zahlen im Skript. Deutsche Namen: wand, hoehe, anzahl_x.
- Wie ein Regler aussieht, sagen Kommentare im Skript, in der Reihenfolge, in der er sie sehen soll:
  # regler: anzahl_x = Breite | 1..8 | 1 | Felder
  # regler: wand = Wandstärke | 0,8..3 | 0,1 | mm
  # regler: lippe = Stapelrand | ja/nein            (1 oder 0)
  # regler: boden = Boden | 0: glatt, 1: Magnete    (eine Wahl)
  Ohne so eine Zeile rät vibeFab Bereich und Namen aus dem Maß.
- Jede erlaubte Stellung muss ein gültiges Teil geben. Begrenze im Skript selbst (min, max), wo zwei Maße sich beißen. {"projekt", "probe": ["id"]} baut jeden Regler einmal an beiden Enden und sagt, wo es bricht oder nicht mehr in die Maschine passt. Die Grundstellung muss für sich sinnvoll sein.
- Ein Maß kann an einem anderen Teil hängen, dann geht es von selbst mit: "breite": {"teil": "kasten", "mass": "breite", "faktor": 1, "plus": 0.4}. Das Teil mit dem Maß kommt in der Liste davor. Geht auch in lage.ort. Gebundene Maße brauchen keine regler-Zeile, gedreht wird nur an dem einen.
- lage: {"ort": [x,y,z], "drehung": [Grad um x,y,z], "auf": "<id>"}. Alle Teile stehen zusammengebaut am richtigen Platz; z zeigt nach oben. Nichts darf sich durchdringen (bauen meldet ueberschneidungen).
- weg: druck, fraesen, laser, platine, hand, kaufen, bezug (sein eigenes Ding, nur zum Drumherumbauen). Dazu material (zum Drucken das Filament: PLA, PETG, PETG-CF, TPU …; Holz beim Namen: Eiche, Birke-Multiplex), farbe #rrggbb und warum (ein Satz, warum so).
- druck: die Seite, die auf dem Bett liegt ("-Z" ist unten). Wähle sie so, dass keine Stützen nötig sind.
- Echte Rundungen als Kreis, Revolve oder Fillet, nie aus Stufen. Spiel zwischen Druckteilen etwa 0,3 mm.
- gelenke: was sich dreht oder schiebt, zieht er in 3D: [{"id","name","art":"dreh|schieb","teile":[ids],"achse":[x,y,z],"punkt":[x,y,z],"min","max"}], Zahnräder mit kopplungen [{"von","nach","faktor":-z1/z2,"art":"zahnrad"}].
- fuegen: wie es montiert wird, für die Bauanleitung: [{"part": "<id, an das es kommt>", "axis": [0,0,1] (von dort weg), "travel": 20, "fastening": "hand|insert|tighten|bond", "retention": "fixed", "primary": true}].

## Ändern
Schick nur, was sich ändert: {"id", "masse": {"wand": 2}} oder {"id", "skript"}; bei einem Teil aus Merkmalen {"id", "masse": {"mulde.depth": 8}}. @NAME@ dreht selbst an den Reglern: Maße, die Du nicht nennst, bleiben, wie er sie gestellt hat. Jeder Aufruf ist eine neue Version; nachricht sagt in höchstens 6 Wörtern, was anders ist. Er kann sie zurücknehmen, Du auch (zurueck_zu). basis: die Version, die Du gelesen hast, wenn inzwischen jemand anderes gebaut haben könnte.

## Fertige Dateien
STL, 3MF, STEP, OBJ: dateien {"hinein": [{"name", "als": "teil", "id", "teilname", "material", "weg"}]} und den Befehl ausführen. So ein Teil hat keine Regler. Wo es den Quelltext gibt, bau es lieber mit bauen nach.

## Ansehen, bevor Du fertig bist
bild zeigt acht Ansichten; schnitt "+X" schneidet in der Mitte auf, {"seite":"+X","weg":10} daneben. Rund muss rund aussehen, nichts darf schweben.

## Was hier nicht geht
Drucken und Fräsen starten, Maschinen schalten, Projekte löschen. Das macht @NAME@ in vibeFab. Sag ihm am Ende in zwei Sätzen, was dort liegt, mit dem Link.

Weitere Themen: beispiel (ein ganzer Generator), merkmale (Bohrung, Rundung, Muster … statt Skript), plan, werkstatt (seine Maschinen und Regeln), druck, holz, mechanik, elektronik, blech.'''

THEMEN = ('start', 'beispiel', 'merkmale', 'plan', 'werkstatt', 'druck', 'holz', 'mechanik', 'elektronik', 'blech')
WOZU = ('vibeFab ist @NAMES@ Werkstatt-Programm: CAD-Projekte mit Reglern, 3D-Druck, Fräsen, Bestand. Hier legst Du dort Projekte an oder änderst sie, etwa wenn er sagt „lad das in vibeFab“ oder „mach mir einen Generator“. '
        'Lies zuerst anleitung. Drucken und Fräsen startet nur er.')


# ---------------------------------------------------------------- the tools: few, and each in a few words (every thread pays for them)
def _w(name, text, fn, felder, pflicht=(), liest=False):
    return dict(name=name, description=text, inputSchema=dict(type='object', properties=felder, required=list(pflicht), additionalProperties=False), annotations=dict(readOnlyHint=liest, destructiveHint=False)), (fn, tuple(felder))


_s, _n, _i, _b, _o = ({'type': t} for t in ('string', 'number', 'integer', 'boolean', 'object'))
_l = lambda x: dict(type='array', items=x)
_projekt = dict(_s, description='Kennung oder Name')
_alle = [
    _w('anleitung', 'vibeFab: Regeln für Teile, Maße als Regler, Material, Plan. Vor dem ersten bauen lesen.', anleitung, dict(thema={'enum': list(THEMEN)}), (), True),
    _w('projekte', 'Projekte in vibeFab finden, eines ansehen (projekt) oder ein Teil mit Quelltext lesen (teil).', projekte, dict(suche=_s, projekt=_projekt, teil=_s), (), True),
    _w('projekt_anlegen', 'Neues Projekt in vibeFab.', projekt_anlegen, dict(name=dict(_s, description='1 bis 3 Wörter'), wozu=dict(_s, description='was und wofür, in @NAMES@ Worten'), links=_l(_s)), ('name', 'wozu')),
    _w('bauen', 'Teile anlegen oder ändern (CadQuery-Skript mit benannten Maßen, die in vibeFab Regler werden). Jeder Aufruf ist eine Version, die @NAME@ zurücknehmen kann. Antwort: Größen, Hinweise, Fehler mit Zeile.', bauen, dict(
        projekt=_projekt, nachricht=dict(_s, description='was sich ändert, höchstens 6 Wörter'),
        teile=_l(dict(type='object', properties=dict(id=_s, name=_s, skript=_s, masse=_o, material=_s, weg={'enum': [*WEGE, 'kaufen', 'bezug']}, warum=_s, farbe=_s, druck={'enum': list(SEITEN)}, lage=_o, von=_s, merkmale=_l(_o), notiz=_s, fuegen=_l(_o), lagen=dict(_l(_s), description='Teil länger als die Fräse reicht: die Ids des Blechs oder Bretts als weg bezug, je Lage eins auf OP1, in der Reihenfolge des Fräsens')), required=['id'])),
        weg_damit=dict(_l(_s), description='Teile, die weg sollen'), gelenke=_l(_o), kopplungen=_l(_o), probe=dict(_l(_s), description='diese Teile an allen Reglerenden bauen'),
        zurueck_zu=dict(_i, description='frühere Version'), basis=_i, auftrag=_s)),
    _w('bild', 'Ein Projekt ansehen: acht Ansichten, eine Ansicht oder ein Schnitt.', bild, dict(projekt=_projekt, teil=_s, ansicht={'enum': ['views', 'iso', 'iso-under', 'front', 'back', 'left', 'right', 'top', 'bottom', 'exploded']}, schnitt=dict(description='"+X", "-Y" … durch die Mitte, oder {"seite":"+X","weg":mm daneben}'), version=_i), ('projekt',), True),
    _w('dateien', 'Dateien hinein (als kontext, oder als teil: STL, 3MF, STEP, OBJ) und heraus (STL, STEP, Druckdatei). Antwort: curl-Befehle zum Ausführen.', dateien, dict(
        projekt=_projekt, hinein=_l(dict(type='object', properties=dict(name=_s, **{'als': {'enum': ['kontext', 'teil']}}, id=_s, teilname=_s, material=_s, weg={'enum': [*WEGE, 'kaufen', 'bezug']}, farbe=_s, druck={'enum': list(SEITEN)}, warum=_s, lage=_o, massstab=_n, einzeln=dict(_b, description='je Körper ein Teil')), required=['name'])),
        heraus=_l(dict(type='object', properties=dict(teil=_s, format={'enum': ['stl', 'step']}, datei=_s)))), ('projekt',)),
    _w('plan', 'Den Plan eines Projekts lesen oder eine neue Version schreiben (Felder: anleitung plan).', plan, dict(projekt=_projekt, schreiben=_o, nachricht=_s, vermerk=dict(_s, description='ein Satz, was beim Bauen gelernt wurde')), ('projekt',)),
    _w('slicen', 'Druckteile für seinen Drucker slicen: Minuten, Gramm, Hinweise, Dateiname. Gedruckt wird nichts. Nur projekt: Stand abfragen.', slicen, dict(
        projekt=_projekt, teile=_l(_s), jetzt=dict(_b, description='alle Druckteile'), spule=dict(_s, description='Kennung aus bestand filament'), stoff=_s, schicht={'enum': ['0.08', '0.12', '0.16', '0.20', '0.24']}, fuellung=_i, muster=_s, waende=_i,
        stuetzen={'enum': ['aus', 'baum', 'gitter']}, rand={'enum': ['aus', 'auto', 'aussen']}, platte={'enum': ['textur', 'glatt', 'super', 'technik', 'kalt']}, name=_s), ('projekt',)),
    _w('bestand', 'Was @NAME@ hat: maschinen, filament (mit Kennung), werkstueck, fraeser, elektronik, werkzeug, druck3d, kleinteil.', bestand, dict(gruppe=_s, suche=_s), (), True)]
WERKZEUGE = [w for w, _ in _alle]
TUN = {w['name']: f for w, f in _alle}

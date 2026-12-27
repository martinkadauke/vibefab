"""vibeFab: a calculation that did not work out: why, and once more. Failed pictures showing only "Exitcode 1" gave no cause, so there is an info and a restart option.

  grund(state, text)      what the last lines of a program mean: a sentence for the user, what helps, and the line itself
  warum(job)              the same for a job of the compute server (its lines are fetched once)
  wer(job)                which of our workshops ordered it and can do it again: ('bild', folder, file) · ('3d', folder) · ('rest', folder) · ('druck', project)
  nochmal(job)            orders it again, ahead of everything that waits
  sichten(lines)          the page's list without what has been made good since, and the same failure on many things as one line
  gemeldet(), pause()     the makers say how each went. Three times in a row the same mistake of the program: the automatic stops ordering more of that kind for half an hour, and after a new version it starts afresh.
                          Without this limit it once ran through thirty-five of them, one after the other"""
import re
import threading
import time

START = time.time()          # (a new version starts afresh: what broke off before it is ordered again by itself)
GRUND = (
    ('speicher', r'ram_limit|MemoryError|Unable to allocate|bad_alloc|\bKilled\b|exit(?:code)? 137', 'Der Speicher reichte nicht.', 'Später noch einmal, wenn weniger läuft.'),
    ('zeit', r'zeitlimit|TimeoutExpired', 'Es dauerte zu lange und wurde abgebrochen.', 'Noch einmal, wenn weniger läuft.'),
    ('karte', r'CUDA|OptiX|out of memory|cudaMalloc', 'Die Grafikkarte war voll.', 'Noch einmal hilft meistens.'),
    ('platz', r'No space left|Disk quota', 'Auf dem Server ist kein Platz mehr.', 'Erst Platz schaffen, dann noch einmal.'),
    ('netz', r'Connection (?:refused|reset|aborted)|timed out|Temporary failure|unreachable|nicht erreichbar|antwortet (?:gerade )?nicht|URLError', 'Die Verbindung war kurz weg.', 'Noch einmal hilft meistens.'),
)
FEHLT = re.compile(r"(?:FileNotFoundError|No such file or directory)[^\n']*'([^'\n]+)'")
PROGRAMM = re.compile(r'\b(\w*(?:Error|Exception|Interrupt|Exit)|AssertionError)\b(?::\s*(.*))?$')
WIEDER = 1800.0          # (s) how long the automatic waits after three failures in a row
_lock = threading.Lock()
_serie, _gemerkt = {}, {}


def _zeile(text):
    """the line that says it: the last one that is no picture of the code above it"""
    l = [z.strip() for z in str(text or '').splitlines() if z.strip() and not re.fullmatch(r'[\^~\s]+', z)]
    return l[-1][:400] if l else ''


def grund(zustand, text):
    """-> dict(art, satz, rat, zeile). art 'programm': vibeFab's own mistake, nothing the user has to do with"""
    text = str(text or '')[-6000:]
    z = _zeile(text)
    if zustand == 'abgebrochen':
        return dict(art='ab', satz='Abgebrochen.', rat='', zeile='')
    m = FEHLT.search(text)
    if m:
        p = m[1]
        eigen = not p.startswith(('/nas/', 'nas/')) or '/_bereit/' not in p and p.endswith(('.py', '.toml', '.json'))
        return dict(art='programm' if eigen else 'datei', satz='Dem Programm fehlte eine Datei. Das lag an vibeFab.' if eigen else 'Eine Datei ist nicht mehr da: %s' % p.rsplit('/', 1)[-1],
                    rat='' if eigen else 'Den Auftrag neu rechnen lassen.', zeile=z)
    for art, muster, satz, rat in GRUND:
        if re.search(muster, '%s\n%s' % (zustand, text[-1500:])):
            return dict(art=art, satz=satz, rat=rat, zeile=z)
    if PROGRAMM.search(z) or 'Traceback' in text or not z:
        return dict(art='programm', satz='Ein Fehler im Programm von vibeFab. An Deinen Dateien liegt es nicht.', rat='', zeile=z)
    return dict(art='satz', satz=z[:200], rat='', zeile='')          # (it says itself what is wrong)


def warum(j, hol):
    """hol(address): asks the service. Its answer never changes, so it is asked once"""
    k = str(j.get('id'))
    if k not in _gemerkt:
        if len(_gemerkt) > 400:
            _gemerkt.clear()
        try:
            v = hol('/jobs/' + k)
            _gemerkt[k] = grund(j.get('zustand'), '%s\n%s' % (v.get('stdout') or '', v.get('stderr') or ''))
        except (OSError, ValueError, AttributeError):
            return grund(j.get('zustand'), '') if j.get('zustand') in ('ram_limit', 'zeitlimit', 'abgebrochen') else dict(art='', satz='Nicht fertig geworden.', rat='', zeile='')
    return _gemerkt[k]


# ---------------------------------------------------------------- whose it is, and once more
def wer(j):
    e, b = j.get('etiketten') or {}, [str(x) for x in j.get('befehl') or []]
    if e.get('quelle') != 'vibefab':
        return None
    if e.get('ruf'):
        return tuple(str(e['ruf']).split('|'))
    mid = next((x for x in b if re.match(r'(_bereit|archiv|opfer|druck)(/|$)', x)), None)
    if mid and 'schaubild_netz.py' in b:
        return ('bild', mid, b[b.index(mid) + 1])
    if mid and any('cam_zeit.py' in x for x in b):
        return ('3d', mid)
    return None


def _macher(art):
    if art == 'bild':
        import werkstatt_schaubild as M
    elif art == '3d':
        import werkstatt_zeit as M
    elif art == 'rest':
        import werkstatt_rest as M
    elif art == 'druck':
        import werkstatt_druckfertig as M
    else:
        return None
    return M


def geht(j):
    w = wer(j)
    return bool(w and hasattr(_macher(w[0]), 'nochmal'))


def nochmal(j):
    w = wer(j)
    if not w or not geht(j):
        raise ValueError('Das lässt sich hier nicht wiederholen.')
    with _lock:
        _serie.pop(w[0], None)
    _macher(w[0]).nochmal(*w[1:])


# ---------------------------------------------------------------- the list
def sichten(l):
    """l: the page's lines, newest first, each with k (what it is about), z, t, art (who made it) -> the same lines without the failures that are no longer true, equal ones as one"""
    neuer, out, gruppe = set(), [], {}
    for x in l:
        k = x.pop('k', None)
        if x['z'] in ('fertig', 'laeuft', 'wartet', 'abgebrochen'):
            neuer.add(k)
            out.append(x)
            continue
        if k in neuer or x.get('art') in ('bild', '3d', 'rest') and (x['t'] or 0) < START:
            continue
        neuer.add(k)
        g = (x['zweck'], x['grund'])
        if g in gruppe:
            e = gruppe[g]
            e['ids'].append(x['id'])
            e['liste'].append([x['titel'], x['was']])
            e['n'] += 1
            continue
        x.update(ids=[x['id']], liste=[[x['titel'], x['was']]])
        gruppe[g] = x
        out.append(x)
    return out


# ---------------------------------------------------------------- not thirty-five times the same mistake
def gemeldet(art, fehler=None):
    """how the last one of this kind went"""
    with _lock:
        if fehler is None:
            _serie.pop(art, None)
            return
        g = grund('', fehler)
        n, a, _ = _serie.get(art) or (0, '', 0)
        _serie[art] = (n + 1 if a == g['zeile'][-80:] else 1, g['zeile'][-80:], time.time()) if g['art'] == 'programm' else (0, '', 0)
        if _serie[art][0] == 3:
            print('rechnen: %s dreimal derselbe Fehler, Pause: %s' % (art, g['zeile']), flush=True)


def pause(art):
    n, _, t = _serie.get(art) or (0, '', 0)
    return n >= 3 and time.time() - t < WIEDER

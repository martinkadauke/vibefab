"""vibeFab: a piece and a job on the mill, the way the user works with them: what comes next, what to do before, the start with its questions, the
controls while it runs (page: vibe-fraesjob.js).

vibemill stays the engine. Every order here is the request vibemill's own page sends, to the same address with the same fields, and what vibemill
refuses stays refused, in its words. Nothing here talks to the mill, and no question is answered for the user: plan() hands out one at a time.

  stand('fraesmappe')  a piece: its jobs in order and the one next step     stand('fraesjob')   one job: what it makes, needs and waits for
  stand('fraesplan')   what a start would do now: a reason against it, the next question, or a plan that may be started
  stand('fraeslauf')   what the mill does this second, and what it waits for the user to do
  tat(was, d)          the orders. What can move the mill needs ja=True from the page AND names what the user saw: the plan's mark for a start, the
                       tool's number for "it is in", the alarm for "unlock". Has the mill moved on since then, nothing is sent
  aufbau(...)          vibemill's drawing of the set-up"""
import hashlib
import json
import math
import re
import secrets
import threading
import time
import uuid
from html.parser import HTMLParser
from urllib.parse import quote, unquote

import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F
import werkstatt_fraeser as FR
import werkstatt_lage as LAGE
import werkstatt_neustart as NEUSTART
import werkstatt_reihe as R
import werkstatt_tiefe as TIEFE
import werkstatt_vibemill as V
import werkstatt_tut as TUT
import werkstatt_worte

AKTIV = ('gestartet', 'laeuft', 'pause')          # (vibemill's states of a job that has the mill)
PROBE, LASER, TASTER = 0, 8888, 9999          # (the firmware's numbers: touch probe, laser module, 3D probe)
ZANGE = 3.175          # (mm) the collet the mill came with; the probe sits in it too
PLAN_ALT = 600          # (s) a plan viewed that long ago is checked again before it starts anything
ANTASTEN = 120          # (s) vibemill's own surcharge for touching off: one time per job, the same everywhere
NICHTS = (LookupError, RuntimeError, ValueError)          # (not in the list, vibemill silent, vibemill in trouble: names are missing then, nothing else)
_lock, _tore, _plaene, _startet, _gesagt, _gelesen, _laeufe = threading.Lock(), {}, {}, {}, {}, {}, {}


def q(s):
    return quote(str(s), safe='')


# ---------------------------------------------------------------- vibemill's words as the user reads them
BILDCHEN = re.compile('[\U0001f000-\U0001faff\u2300-\u23ff\u2460-\u24ff\u2600-\u27bf\u2b00-\u2bff\ufe0e\ufe0f\u200d\u20e3]+\\s?')
REGEL = re.compile(r'\s*[(\[](?:Regeln? )?[A-Z]\d{2}(?:\s*[,/]\s*[A-Z]\d{2})*[)\]]')
WORTE = (('noetig', 'nötig'), ('ueberhitzt', 'überhitzt'), ('abkuehlen', 'abkühlen'), ('ausgeloest', 'ausgelöst'), ('ueltig', 'ültig'), ('chliessen', 'chließen'), ('RUECKSETZEN', 'Rücksetzen'),
         ('Fraest', 'Fräst'), ('Prueflauf', 'Prüflauf'), ('STROM AUS UND WIEDER AN', 'Strom aus und wieder an'), ('G54 Z', 'Z'), ('IMMER', 'immer'), ('unter „Laser von Hand“', 'unter „Laser“'))
DATEI = re.compile(r'\b(\d{2}[a-z]?)[_-]([A-Za-z0-9ÄÖÜäöüß_-]+?)\.(?:nc|md)\b')
TECHNIK = re.compile(r'/sd/gcodes/(?:[^\s/]+/)*|\s*\(TLO[^)]*\)|\s*\(\$X\)|,? \? Dose|\s*–\s*„“')          # (paths on the card, lengths in the log, an empty label)


class _Namen(dict):
    """{file stem: '05 Vorne schlichten'} of an order, and its bits by number: all a sentence of vibemill's needs to become one of ours"""
    bits = {}


def _wie(stamm):
    """a job's file name as a pattern that also fits the way vibemill writes it in a sentence: '05_vorne_strassenrinnen' and '05 Vorne strassenrinnen', with or without umlauts"""
    return '(?i:%s)' % re.sub('ae|oe|ue|ss', lambda m: '(?:%s|%s)' % (m[0], {'ae': 'ä', 'oe': 'ö', 'ue': 'ü', 'ss': 'ß'}[m[0]]), '[ _-]'.join(re.escape(w) for w in re.split('[_-]+', stamm)))


def _klar(text, namen=None):
    """a sentence of vibemill without its little pictures, rule numbers and file names (namen: _namen(order)). A bit in it is named the way it is named everywhere, with the colour of its box (werkstatt_fraeser)"""
    t, fest = TECHNIK.sub('', str(text or '')), []

    def halte(name):          # (a job's name stays as it is, whatever stands in it: '08 T3 feinschlichten 1')
        fest.append(name)
        return '\ue010%s\ue011' % chr(0xe100 + len(fest) - 1)
    for stamm, name in sorted((namen or {}).items(), key=lambda x: -len(x[0])):
        t = re.sub(r'(?<![\w/-])' + _wie(stamm) + r'(?:\.(?:nc|md))?(?![\w-])', lambda m: halte(name), t)
    t = DATEI.sub(lambda m: halte('%s %s' % (m[1], F.jobname(m[0]))), t)
    t = FR.satz(t, getattr(namen, 'bits', None) or _bits_jetzt())
    t = re.sub(r'\s*→\s*', ', ', BILDCHEN.sub('', REGEL.sub('', t)))
    for a, b in WORTE:
        t = t.replace(a, b)
    t = re.sub(r'(?<![\d.:])(\d+)\.(\d+)(?![\d.])', lambda m: m[1] if not int(m[2]) else m[1] + ',' + m[2], t)          # (243.30 mm -> 243,30; a date keeps its dots)
    t = re.sub(r'\bvibemill(?:-App)?\b', 'vibeFab', re.sub(r'\bZ0\b', 'Z', re.sub(r'\s+', ' ', t))).strip(' ,;·–-')          # (what works behind it has no name for the user)
    t = re.sub('\ue010(.)\ue011', lambda m: fest[ord(m[1]) - 0xe100], t)
    return t[:1].upper() + t[1:]


def _bits_jetzt():
    """the bits of the order that is on the mill: what a sentence means that comes without one"""
    l = ((F._merk.get('/api/status') or {}).get('d') or {}).get('lauf') or {}
    m = next((m for m in (F._merk.get('/api/mappen') or {}).get('d') or [] if m.get('id') == l.get('mappe')), None) or {}
    return {b.get('t'): b for b in m.get('bits') or []}


def _satz(text, namen=None):
    t = _klar(text, namen)
    return t if not t or t[-1] in '.!?:' else t + '.'


def _punkt(x, n=1):
    s = '%.*f' % (n, float(x))
    return (s.rstrip('0').rstrip('.') if '.' in s else s).replace('.', ',')


def _gross(s):
    return s[:1].upper() + s[1:]


def _wann(s):
    """'2026-12-09 14:30' -> 'heute 14:30', 'Mi 9.12. 14:30'"""
    try:
        t = time.strptime(str(s).replace('T', ' ')[:16], '%Y-%m-%d %H:%M')
    except ValueError:
        return str(s or '')
    if time.strftime('%Y-%m-%d') == str(s)[:10]:
        return 'heute ' + time.strftime('%H:%M', t)
    return '%s %d.%d. %s' % ('Mo Di Mi Do Fr Sa So'.split()[t.tm_wday], t.tm_mday, t.tm_mon, time.strftime('%H:%M', t))


def _uhr(s):
    """the same as short as it gets, for under a word: '16:07' today, '9.12.' before"""
    s = re.sub(r'^(\d\d)\.(\d\d)\.(\d{4})', r'\3-\2-\1', str(s or ''))
    if not re.match(r'\d{4}-\d\d-\d\d', s):
        return ''
    return s[11:16] if s[:10] == time.strftime('%Y-%m-%d') and len(s) >= 16 else '%d.%d.' % (int(s[8:10]), int(s[5:7]))


_lader = dict(t=0, v=None, d={})


def _ladebuch(mid):
    """when each file of a piece came onto the mill's card, and what it was, out of vibemill's own list: {file: ('YYYY-MM-DD HH:MM', sha256)}"""
    if time.time() - _lader['t'] > 5:
        _lader['t'] = time.time()
        try:
            p = F.V.NAS / 'CNC' / '.fraes-history' / 'hochgeladen.jsonl'
            v = p.stat().st_mtime_ns
            if v != _lader['v']:
                d = {}
                for z in p.read_text(encoding='utf-8', errors='replace').splitlines():
                    try:
                        e = json.loads(z)
                        d[tuple(str(e['maschine']).rsplit('/', 2)[-2:])] = (str(e['zeit'])[:16].replace('T', ' '), str(e.get('sha256') or ''))
                    except (ValueError, KeyError, TypeError):
                        continue
                _lader.update(v=v, d=d)
        except OSError:
            pass
    o = str(mid).rsplit('/', 1)[-1]
    return {n: t for (m, n), t in _lader['d'].items() if m == o}


def _aufgeladen(mid):
    return {n: t for n, (t, _) in _ladebuch(mid).items()}


def _steht_im_buch(m, datei):
    """was exactly this file loaded, and checked on the card, in the last weeks? vibemill's index of the card learns that only bit by bit, so boards can show as not loaded.
    When somebody has deleted it since, the start says so and offers the upload"""
    t, s = _ladebuch(m['id']).get(datei) or ('', '')
    if not s or time.time() - (_epoche(t) or 0) > 30 * 86400:
        return False
    import werkstatt_fassungen as FA
    try:
        return s in {d.get('sha256') for d in FA._auftrag(m['id']).get('dateien') or [] if d.get('datei') == datei}
    except LookupError:
        return False


def _fassung(m):
    """which version of this piece it is and since when"""
    f, t = m.get('fassung') or {}, str(m.get('erstellt') or '')
    t = re.sub(r'^(\d\d)\.(\d\d)\.(\d{4})', r'\3-\2-\1', t)
    return dict(nr=f.get('nr') or 1, wann=_wann(t) if t else '')


# ---------------------------------------------------------------- asking vibemill
def _nein(e):
    """what vibemill refused, without the technical front"""
    return re.sub(r'^vibemill refused \(\d+\): ', '', str(e))


def _frag(art, weg, daten=None, zeit=20, roh=None):
    try:
        d = V._call(art, weg, daten, timeout=zeit, tries=2 if art == 'GET' else 1)
        if roh:
            roh(d)
        return R.beurteile(weg, d) if art == 'GET' else d
    except ValueError as e:
        raise ValueError(_klar(_nein(e)) or 'Der Fräsdienst lehnt ab.') from e
    except RuntimeError as e:
        raise RuntimeError('Der Fräsdienst antwortet nicht.') from e


def _frisch(weg, alter, zeit=20):
    """vibemill's answer, really no older than `alter` seconds. (F._hol hands out the last one while it asks for a new one: right for lists,
    wrong for a mill that moves and for what the user has just changed.) Ten questions at once are one"""
    with _lock:
        tor = _tore.setdefault(weg, threading.Lock())
    with F._lock:
        m = F._merk.setdefault(weg, dict(t=0, d=None, laeuft=False))
    with tor:
        if m['d'] is not None and time.time() - m['t'] < alter:
            return m['d']
        d = _frag('GET', weg, zeit=zeit)
        m.update(t=time.time(), d=d)
        return d


def _zettel(weg):
    return ABLAGE.zwischen('fraese', hashlib.sha1(weg.encode()).hexdigest()[:20] + '.json')


def _gemerkt(weg, alter, warte=1.2, zeit=60):
    """for a page that is looked at: what vibemill reads out of the big files of an order takes it ten to twenty seconds, after each of its restarts. It is always asked; when no answer comes in a moment, the
    page has what it said last (also before a restart of ours), judged by what is known now, and the new answer at the next look"""
    with F._lock:
        m = F._merk.setdefault(weg, dict(t=0, d=None, laeuft=False))
        if m['d'] is not None and time.time() - m['t'] < alter:
            return m['d']
    with _lock:
        l = _laeufe.get(weg)
        if not l:
            l = _laeufe[weg] = dict(da=threading.Event(), fehler=None)

            def los():
                t0 = time.time()
                try:
                    d = _frag('GET', weg, zeit=zeit, roh=lambda x: _merke(weg, x))
                    m.update(d=d, t=time.time() if m.get('weg', 0) < t0 else 0)          # (changed while it was being read: the next look asks once more)
                except Exception as e:
                    l['fehler'] = e
                finally:
                    with _lock:
                        _laeufe.pop(weg, None)
                    l['da'].set()
            threading.Thread(target=los, daemon=True).start()
    if not l['da'].wait(warte):
        try:
            return R.beurteile(weg, json.loads(_zettel(weg).read_text(encoding='utf-8')))
        except (OSError, ValueError):
            l['da'].wait(zeit)
    if l['fehler']:
        raise l['fehler']
    return m['d']


def _merke(weg, d):
    f = _zettel(weg)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_suffix('.%x' % threading.get_ident())
        t.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        t.replace(f)
    except OSError:
        pass


def _nebenbei(weg, alter):
    """what vibemill has to compute for a while: the last answer, or None now and the answer at the next look"""
    with F._lock:
        m = F._merk.setdefault(weg, dict(t=0, d=None, laeuft=False))
        if m['laeuft'] or time.time() - m['t'] < alter:
            return m['d']
        m['laeuft'] = True

    def los():
        try:
            m.update(d=_frag('GET', weg, zeit=60), t=time.time())
        except (ValueError, RuntimeError):
            m['t'] = time.time() - alter + 60
        finally:
            m['laeuft'] = False
    threading.Thread(target=los, daemon=True).start()
    return m['d']


def _schnell(weg, alter, warte=2.5):
    """for a page that must not wait for vibemill: the last answer at once while a new one is on its way; none yet: at most `warte` seconds, then None"""
    d, ende = _nebenbei(weg, alter), time.time() + warte
    while d is None and F._merk[weg]['laeuft'] and time.time() < ende:
        time.sleep(.04)
        d = F._merk[weg]['d']
    return d


def _status(alter=1.2):
    return _frisch('/api/status', alter, 8) or {}


def _finde(mid, datei=None, alle=None):
    """(piece, job) out of vibemill's list. A rating moves the folder into the archive while the user still looks at it: then the one of that name"""
    alle = _frisch('/api/mappen', 45, 10) or [] if alle is None else alle
    mid = str(mid or '')
    m = next((x for x in alle if x.get('id') == mid), None) or next((x for x in alle if mid.startswith('_bereit/') and str(x.get('id')).rsplit('/', 1)[-1] == mid[8:]), None)
    if not m:
        raise LookupError('Diesen Auftrag gibt es nicht mehr.')
    if datei is None:
        return m, None
    j = next((x for x in _jobs(m) if x.get('datei') == datei), None)
    if not j:
        raise LookupError('Diesen Job gibt es nicht mehr.')
    return m, j


def _voll(mid):
    return _gemerkt('/api/mappe?id=' + q(mid), 60)


def warm(mid):
    """reads an order in before the user looks at it -> was there anything to do?"""
    if _zettel('/api/mappe?id=' + q(mid)).exists():
        return False
    _voll(mid)
    return True


def _assistent(mid, datei):
    return _gemerkt('/api/start?mappe=%s&datei=%s' % (q(mid), q(datei)), 60)


def _vergiss(mid=None, datei=None):
    """something has changed: the next look asks vibemill"""
    F._vergiss('/api/status', '/api/schlange')
    if mid:
        F._vergiss('/api/mappen', '/api/mappe?id=' + q(mid))
    if datei:
        F._vergiss('/api/start?mappe=%s&datei=%s' % (q(mid), q(datei)))


# ---------------------------------------------------------------- names, times, bits
def _jobs(m):
    """a piece's jobs, out of vibemill's list (jobs) or its long answer (dateien; in the list that is only their number)"""
    l = m['jobs'] if 'jobs' in m else m.get('dateien')
    return l if isinstance(l, list) else []


_nn = F.voll          # ('05 Vorne schlichten': one way to name a job, everywhere)


def _stamm(datei):
    return re.sub(r'\.(nc|md)$', '', str(datei or ''), flags=re.I)


def _namen(m):
    n = _Namen({_stamm(j.get('datei')): _nn(j, m) for j in _jobs(m)})
    n.bits = {b.get('t'): b for b in m.get('bits') or []}
    return n


def _sekunden(j):
    """vibemill's time for a job (its model of the paths and two minutes for touching off)"""
    ab = j.get('ablauf') or []
    return sum(a.get('dauer_s') or 0 for a in ab) + ANTASTEN if ab else 60 * (j.get('laufzeit_min') or j.get('laufzeit_min_mappe') or 0)


def _kurz(j, m, lauf, lage=None):
    """a job as every list of vibeFab shows it (F._job), with vibemill's time"""
    out = F._job(dict(j, laufzeit_min=j.get('laufzeit_min') or j.get('laufzeit_min_mappe')), m, {b.get('t'): b for b in m.get('bits') or []}, lauf, lage)
    out['min'] = round(_sekunden(j) / 60)
    return out


def _bit(name, kurz=False):
    """'Makera Spiral-O 3,175 × 12 für Metall' -> without the maker; kurz: up to the first bracket or comma, for a narrow line"""
    n = re.sub(r'^(T\d+\s+)?Makera\s+', lambda m: m[1] or '', str(name or ''))
    return re.split(r' \(|, ', n)[0] if kurz else n


def _zange(s):
    return {3.175: '1/8″', 6.0: '6 mm', 6.35: '1/4″'}.get(round(float(s), 3), _punkt(s, 3) + ' mm')


# ---------------------------------------------------------------- the upload
def _schlange():
    try:
        return _frisch('/api/schlange', 3, 8) or {}
    except (ValueError, RuntimeError):
        return {}


def _hoch(mid, d=None):
    """{file: where its upload stands}, out of vibemill's queue"""
    out, d = {}, _schlange() if d is None else d
    import werkstatt_dateien
    pause = werkstatt_dateien._pause()
    for e in d.get('eintraege') or []:
        if e.get('mappe') != mid or e.get('status') == 'fertig':
            continue
        f, z = e.get('fortschritt') or {}, e.get('status')
        if z == 'angehalten' and e.get('id') in pause['ids']:          # (held back because the user wants the mill: no fault, it goes on by itself)
            out[e.get('datei')] = dict(z='wartet', id=e.get('id'), text='Laden: ' + pause['text'][:1].lower() + pause['text'][1:], nachts=True, prozent=None, rest_min=None, min=max(1, round(e.get('minuten') or 0)))
            continue
        nachts = not e.get('jetzt') and not d.get('freigabe') and d.get('stand') in ('wartet_freigabe', 'pause')
        text = {'laedt': 'Lädt', 'fehler': _satz(e.get('meldung')) or 'Hochladen ging nicht.', 'angehalten': 'Hochladen angehalten'}.get(z) or ('Lädt ab %s Uhr' % (d.get('nacht') or [23])[0] if nachts else 'Lädt, sobald die Fräse steht')
        out[e.get('datei')] = dict(z=z, id=e.get('id'), text=text, nachts=nachts, prozent=round(100 * f['anteil']) if f.get('anteil') is not None else None,
                                   rest_min=max(1, round(f['rest_s'] / 60)) if f.get('rest_s') else None, min=max(1, round(e.get('minuten') or 0)))
    return out


# ---------------------------------------------------------------- a piece
def mappe(mid):
    """a workpiece: its order, with those that went on with it (F.gruppen)"""
    teile = [_auftrag(i) for i in F.gruppe(mid)]
    a = F.zusammen(teile)
    if len(teile) > 1:
        dran = next((t for t in teile if a['naechster'] and t['id'] == a['naechster']['mappe']), teile[0])
        a.update(aufbau=dran['aufbau'], schritt=dran['schritt'] if a['naechster'] else dict(was='fertig'), gefilmt=any(t['gefilmt'] for t in teile), offen=[d for t in teile for d in t['offen']], laden=[t['id'] for t in teile if t['offen']],
                 brettfrage=next((t['brettfrage'] for t in teile if t['brettfrage']), None))
    return a


def _auftrag(mid):
    m, _ = _finde(mid)
    lauf = _status(4).get('lauf') or {}
    out, roh = F._mappe(m, lauf, jobs=True), _jobs(m)
    namen, hoch, auf = _namen(m), _hoch(m['id']), _aufgeladen(m['id'])
    stufen = {x['datei']: x for x in staende([m['id']]).get(m['id'], {}).get('jobs', [])}
    for j, r in zip(out['jobs'], roh):
        x = stufen.get(r.get('datei')) or {}
        j.update(stufe=x.get('stufe') or '', zahl=x.get('zahl') or 0, min=round(_sekunden(r) / 60), voll=_nn(r, m),
                 um=_uhr((r.get('gefraest') or {}).get('zeit') if x.get('stufe') == 'gelaufen' else auf.get(r.get('datei')) if x.get('stufe') == 'auf_der_maschine' else ''))

        if r.get('sperre') and not r.get('ausstehend'):          # (why a job still has no file says F._job)
            j['grund'] = _sperre(r['sperre'], namen)['text']
        if j['datei'] in hoch:
            j['hoch'] = hoch[j['datei']]
    # one line at the first job that waits; the later ones wait for it and only carry a small clock (otherwise the same orange sentence would stand under every job)
    warten = [j for j, r in zip(out['jobs'], roh) if j.get('grund') and not j.get('unklar') and (j['z'] == 'kommt' and (r.get('stand') or {}).get('zustand') != 'fehler' or r.get('sperre') and not r.get('ausstehend'))]
    for j in warten[1:]:
        j.update(grund='', wartet=True)
    n = next((j for j in out['jobs'] if j['datei'] == (out['naechster'] or {}).get('datei')), None)
    privat = str(m['id']).startswith('hand/')
    if out.get('schau') and not out['schau']['foto'] and out['fertig'] == out['gesamt']:          # (the finished piece gets its photo, last in line; until then vibemill's small picture)
        try:
            import werkstatt_schaubild
            werkstatt_schaubild.bestellen(m['id'], out['schau']['datei'])
        except LookupError:
            pass
    import werkstatt_film
    import werkstatt_aufbau as AU
    import werkstatt_eingang as EI
    import werkstatt_rest as RE
    out['eingang'] = None if privat or out['fertig'] == out['gesamt'] else EI.stand(m['id'])
    out['stifte'] = out['stiftlang'] = None
    if not privat and out['fertig'] < out['gesamt']:
        import werkstatt_stifte
        try:
            out['stifte'], out['stiftlang'] = werkstatt_stifte.kurz(m), werkstatt_stifte.lang(m)
        except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError, StopIteration) as e:
            print('stifte %s: %s: %s' % (m['id'], type(e).__name__, str(e)[:200]), flush=True)
    out['brettrest'] = None if privat else RE.kurz(m['id'])          # (the board, when the last job is done: vibe-rest.js)
    out.update(aufbau=None if privat or out['fertig'] == out['gesamt'] else AU.kurz(m['id']), **_andersrum(m, out, privat), fassung=_fassung(m), naechster=n, gefilmt=not privat and werkstatt_film.hat(m), min=sum(j['min'] for j in out['jobs'] if j['z'] != 'fertig' and not j.get('aus')),
               schritt=_schritt(n, lauf), brettfrage=brettfrage(m, lauf), pdf=not privat, privat=privat,
               offen=[j['datei'] for j, r in zip(out['jobs'], roh) if j['stufe'] == 'abgenommen' and not r.get('extern')])
    return out


def _andersrum(m, a, privat):
    """an order nothing has been milled of yet, although something had: what can still be turned back. gleich: it says itself that it is for a new board, and the user knows better · zurueck: the version before the part was pushed
    to another place in its board, with everything that is milled there"""
    out = dict(gleich=False, zurueck=0, verlegt=False, nochmal=a['nochmal'] and not a['fertig'])
    if privat or a['fertig']:
        return out
    import werkstatt_opferstueck as OP
    import werkstatt_stelle as ST
    if R.anfang(m)[1]:
        out['gleich'] = any(((R._roh(j).get('gefraest') or {}).get('zeit')) and ST.woanders(m, R._roh(j)) is False for j in R._jobs(m))
    try:
        v = OP._einrichten(m['id']).get('verlegt') or {}
        alle = ST._fassungen(m['id'])
        out['verlegt'] = bool(v)
        if v.get('von') and len(alle) > 1 and str(alle[-2]['quelle'] or '').replace('\\', '/').rstrip('/').endswith('/' + v['von']):
            out.update(zurueck=len(alle) - 1, nochmal=False)          # (one step back at a time: first the place, then the new board that had been set before it)
    except (OSError, ValueError, LookupError, AttributeError):
        pass
    return out


def _schritt(n, lauf):
    """the one thing the user does next with this piece. The button names the job itself, so there is no doubt which one it leads to"""
    if not n:
        return dict(was='fertig')
    if n['z'] == 'laeuft':
        return dict(was='bedienen', text='%s live' % n['voll'])
    if n['z'] == 'kommt' or n.get('hand') or n.get('grund') or lauf.get('status') in AKTIV or (n.get('hoch') or {}).get('z') in ('laedt', 'wartet'):
        return dict(was='ansehen', text='%s ansehen' % n['voll'])
    return dict(was='start', text='%s starten' % n['voll'])          # (whether it lies on the card yet says the job itself: the page asks it)


def brettfrage(m, lauf=None):
    """a new version whose files have changed for what is milled already: the same board or a new one? One question with two buttons, the same on every page, and each says which job it goes on with"""
    f = R.frage(m, lauf)
    if not f:
        return None
    ein, w, wann = R.lage(m, lauf)['reihe'], R.dran_weiter(m, lauf), max(str(j['gefraest'].get('zeit') or '') for j in f['schon'])
    schon = [_nn(j, m) for j in f['schon']]
    knopf = lambda text, wort, j: dict(text=text, klein=_nn(j, m) if j else 'Alles fertig', tat='anfang', mehr=dict(mappe=m['id'], wort=wort, fuer=R.stempel(m)))
    return dict(id='brettneu', mappe=m['id'], stueck=m.get('titel') or '', titel='Neues oder gleiches Brett?', zeilen=['%s %s schon gefräst (%s). Danach kam Fassung %s, %s.' % (
        ', '.join(schon[:3]) + (' und %d weitere' % (len(schon) - 3) if len(schon) > 3 else ''), 'ist' if len(schon) == 1 else 'sind', _wann(wann), _fassung(m)['nr'], _fassung(m)['wann'])],
        wahl=[knopf('Neues Brett', 'vorn', ein[0]), knopf('Gleiches Brett', 'weiter', w)])


def weiter(m, datei, lauf=None):
    """where it goes on from this job's page: the one that comes next, which may well be an earlier one -> dict(mappe, datei, name, davor)"""
    n = F.danach(m, lauf or {})
    if not n or n[1].get('datei') == datei:
        return None
    hier = next((i for i, j in enumerate(_jobs(m)) if j.get('datei') == datei), 0)
    dort = next((i for i, j in enumerate(_jobs(n[0])) if j.get('datei') == n[1]['datei']), 0)
    return dict(mappe=n[0]['id'], datei=n[1]['datei'], name=_nn(n[1], n[0]), davor=n[0]['id'] == m.get('id') and dort < hier, **_erst(*n))


def _erst(m, j):
    """what the user has to do before this job, when it is no job: touch off the sacrificial board -> dict(platte: which one, tun: the button's words), else {}. (Every button that leads on to the job leads there.)"""
    import werkstatt_opferstueck as OP
    try:
        h = OP.hoehen_alt(m, j.get('datei'))
    except (OSError, ValueError, KeyError, TypeError, LookupError) as e:
        print('erst %s: %s: %s' % (j.get('datei'), type(e).__name__, str(e)[:160]), flush=True)
        return {}
    return dict(platte=h['id'], tun=h['tun']) if h else {}


def _hoehen(m, voll, datei):
    """was this job reckoned from heights of the sacrificial board that no longer hold? werkstatt_opferstueck.hoehen_alt, or None"""
    import werkstatt_opferstueck as OP
    p = next((x for x in (voll or {}).get('platzhalter') or [] if x.get('datei') == datei), None)
    if not p or not p.get('auto') or p.get('gelaufen'):
        return None
    st = p.get('stand') or {}
    try:
        return OP.hoehen_alt(m, datei, st.get('seit') or 0)
    except (OSError, ValueError, KeyError, TypeError, LookupError) as e:
        print('hoehen %s: %s: %s' % (datei, type(e).__name__, str(e)[:160]), flush=True)
        return None


def _sperre(s, namen):
    """what holds a job back, and which job to open for it"""
    n = namen.get(_stamm(s.get('datei'))) or s.get('titel') or 'der Job davor'
    if s.get('art') == 'ausstehend':
        return dict(datei=s.get('datei'), text='Erst %s%s' % (n, '' if s.get('da') else ', der Job fehlt noch'))
    if s.get('art') == 'haertet':
        return dict(datei=s.get('datei'), text='%s härtet bis %s' % (n, _wann(s.get('bis'))))
    return dict(datei=s.get('datei'), text='Erst %s erledigen' % n)



# ---------------------------------------------------------------- one job
def job(mid, datei):
    m, _ = _finde(mid, datei)
    mid, lauf = m['id'], _status(4).get('lauf') or {}
    voll = _voll(mid)
    d = next((x for x in _jobs(voll) if x.get('datei') == datei), None)
    if not d:
        raise LookupError('Diesen Job gibt es nicht mehr.')
    namen, lage = _namen(voll), R.lage(voll, lauf)
    ich = _kurz(d, voll, lauf, lage)
    out = dict(ich, voll=_nn(d, voll), mappe=mid, titel=m.get('titel') or '', gesamt=len(lage['reihe']), material=m.get('material') or '', dran=(lage['dran'] or {}).get('datei') == datei, brettfrage=brettfrage(voll, lauf), weiter=weiter(voll, datei, lauf))
    if len(lage['reihe']) > 1 and not mid.startswith('hand/'):          # (all steps of the order, to go from one to the next, so the other steps can be seen while one is in progress)
        out['reihe'] = [dict(datei=j.get('datei'), voll=namen.get(_stamm(j.get('datei'))) or _nn(j, voll), z='aus' if lage['jobs'][j.get('datei')].get('aus') else lage['jobs'][j.get('datei')]['z']) for j in lage['reihe']]
    st = next((x for x in staende([mid]).get(mid, {}).get('jobs', []) if x['datei'] == datei), {})
    out.update(stufe=st.get('stufe'), zahl=st.get('zahl') or 0, zuletzt=_wann(time.strftime('%Y-%m-%d %H:%M', time.localtime(st['zuletzt']))) if st.get('zuletzt') else '')
    if d.get('ausstehend'):
        out['kommt'] = _kommt(d, voll, namen)
    elif d.get('extern'):
        out['tisch'] = _tisch(d, mid)
    else:
        out.update(_fraesen(m, voll, d, lauf, namen))
    if mid.startswith('hand/'):          # (the photo corner: no picture of it on this page, not even one in the instructions)
        for x in (out, out.get('tisch') or {}):
            x['schritte'] = [b for b in x.get('schritte') or [] if b['a'] != 'bild']
    return out


def _fraesen(m, voll, d, lauf, namen):
    mid, datei, b = m['id'], d['datei'], d.get('blatt') or {}
    a, privat, s = _assistent(mid, datei), mid.startswith('hand/'), d.get('sperre')          # (hand/: the photo corner, its pictures may be a family's)
    if s and s.get('art') == 'haertet' and str(s.get('bis')) <= time.strftime('%Y-%m-%d %H:%M'):
        s = None
    # (the clamps come from a plan vibemill computes over all paths: never while the mill works, and never waited for)
    aufspann = None if a.get('dreh') or lauf.get('status') in AKTIV else _nebenbei('/api/aufspannen?mappe=' + q(mid), 1800)
    import brett_loecher
    platte = brett_loecher.an_platte(b)
    noch = _liegt_wie_davor(voll, datei)
    vorher = [x for x in _vorher(a, d, namen, aufspann, mid, noch) if not re.fullmatch(r'[Dd]ann \d\d\w?\.?', str(x.get('t') or '')) and not (platte and str(x.get('t') or '').startswith(('Umspannen', 'Leg das Brett mit')))]          # ("Dann 04" is this job; and the sacrificial board is not turned over)
    if not privat and not a.get('dreh'):
        import werkstatt_opferstueck as OP
        try:
            nr = (OP.aktiv() or {}).get('nr') or 'die Opferplatte'
            drin, h = OP.schon_drin(m, datei) if platte else '', '' if any(x.get('t') == LIEGT for x in vorher) else OP.hoehen_fehlen(m, datei)
            if h:          # (said before the board goes on: afterwards nothing can be touched off there)
                vorher.insert(0, dict(i='scan-line', t='Tast zuerst %s ab, solange nichts darauf liegt' % nr, k='daraus rechnet der Server ' + (namen.get(_stamm(h)) or F.jobname(h))))
            if drin:
                vorher.insert(0, dict(i='circle-check', t='%s sind schon in %s: Lass diesen Job aus' % (drin, nr)))
        except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError) as e:
            print('fraesen %s: %s: %s' % (mid, type(e).__name__, str(e)[:200]), flush=True)
    hoch = None if privat else _hoehen(m, voll, datei)
    hoch = hoch and dict(text=hoch['kurz'], platte=hoch['id'], klein=hoch['text'], tun=hoch.get('tun') or '')
    # (the board stays, and with it the height that was touched off first: then no probe is needed, nor the collet for it)
    bleibt = any(x.get('t') == LIEGT for x in vorher) and not b.get('z0_flaeche')
    out = dict(vorher=vorher, leg=_werkstueck(m['id']) + [x for x in _bereitlegen(a, d) if not (bleibt and x.get('nur_probe'))], danach=_danach(voll, d, namen), karte=_karte(m, d, a), schritte=bloecke(d.get('anleitung_html')),
               sperre=_sperre(s, namen) if s else hoch, aufbau=None if privat else d.get('aufbau_bild') or None, stand=0 if privat else F.bildstand(m), pdf=bool(voll.get('pdf')) and not privat,
               fassung=_fassung(m), um=[_uhr(d.get('berechnet') or m.get('erstellt')), _uhr(m.get('erstellt')), _uhr(_aufgeladen(mid).get(datei)), _uhr((d.get('gefraest') or {}).get('zeit'))])
    if not privat:
        import werkstatt_film
        import werkstatt_zeit
        import werkstatt_lagebild
        out.update(schau=F._schau(m, datei), gefilmt=werkstatt_film.hat(m), zeit=werkstatt_zeit.hat(mid, datei), lagebild=werkstatt_lagebild.kurz(m, datei, bleibt))
        if lauf.get('status') in AKTIV and lauf.get('mappe') == mid and lauf.get('datei') == datei and isinstance(lauf.get('t'), (int, float)):          # (where the mill is in it now: the 3D goes along)
            out['jetzt'] = dict(t=round(lauf['t'], 1), geht=lauf['status'] == 'laeuft', dauer=lauf.get('dauer_s'))
    return out


def _danach(voll, d, namen):
    """what the sheet says about after this job, and that the board stays where it is when the next one goes on with it"""
    t = '; '.join(q for q in re.split(r';\s*(?![^(]*\))', _ohne_weiter((d.get('blatt') or {}).get('danach'), namen)) if not re.search(r'\bServer\b', q))
    t = werkstatt_worte.bitte(_satz(t, namen))
    alle = [j.get('datei') for j in sorted(_jobs(voll), key=lambda j: F.folge(str(j.get('datei') or '')))]
    i = alle.index(d['datei']) if d['datei'] in alle else len(alle)
    if i + 1 < len(alle) and not re.search(r'\bliegen\b|nicht (?:abnehmen|bewegen)|\bnicht ab\b', t, re.I) and _liegt_wie_davor(voll, alle[i + 1]):
        t = (t + ' ' if t else '') + 'Lass das Brett liegen.'
    return t


def _karte(m, d, a):
    """what the user does next about the file: loading or queued · da · selbst (vibemill loads a fitted copy at the start) · fehlt"""
    s = _schlange()
    u = _hoch(m['id'], s).get(d['datei'])
    if u:
        return u
    e = next((e for e in s.get('eintraege') or [] if e.get('mappe') == m['id'] and e.get('datei') == d['datei']), None)
    if a.get('auf_karte') or _liegt(m, d['datei'], e, _index(_schnell('/api/karte', 60) or {})):          # (loaded a moment ago: the first answer may be a minute old)
        return dict(z='da')
    if (d.get('blatt') or {}).get('z_bezug') or (d.get('korrektur') or {}).get('drehen'):          # (vibemill makes a fitted copy at the start and uploads that)
        return dict(z='selbst')
    return dict(z='fehlt')


def _ohne_weiter(h, namen=None):
    """without "weiter mit der nächsten Datei" and the like: which job comes next says the button, by its name (namen: _namen(order), so that "weiter mit 05 Vorne strassenrinnen (T3, …)" goes as a whole; what else is said about the board stays)"""
    job = '|'.join(sorted({_wie(n) for n in (namen or {})}, key=len, reverse=True))
    return re.sub(r'[\s.;,]+$', '', re.sub(r'[,;]?\s*(?:dann |danach )?(?:weiter mit (?:(?:%s\d+\w*)(?:\.nc)?(?:\s*\([^)]*\))?|\d{2}[a-z]?\s+[A-ZÄÖÜ][^.;,()]*(?:\([^)]*\))?|der nächsten Datei|dem nächsten Job)|\b\d{2} starten)' % (job + '|' if job else ''), '', str(h or ''), flags=re.I)).strip()


def _teil1(s):
    return re.split(r';\s|\.\s', str(s or ''))[0]


LIEGT = 'Das Brett liegt noch, lass es so liegen'


def _abgenommen(mid, datei):
    """was something else milled since this order last ran? Then its board does not lie there any more, whatever its guide says (a tile of the relief whose last job had waited a week: "Das Brett liegt noch")"""
    alle = F._leise('/api/mappen', 45, []) or []
    m = next((x for x in alle if x.get('id') == mid), None)
    zeit = lambda x: max((R._iso((j.get('gefraest') or {}).get('zeit')) for j in map(R._roh, R._jobs(x)) if (j.get('gefraest') or {}).get('zeit')), default='')
    ich = zeit(m) if m else ''
    return bool(ich) and any(zeit(x) > ich for x in alle if x.get('id') != mid)


HEBT_AB = re.compile(r'(?<!nicht )(?<!nicht wieder )\b(?:abnehmen|abgenommen|wenden|umdrehen|herausnehmen|umspannen|neu auflegen|lösen und)\b', re.I)
SCHON = re.compile(r'^(?:das|die|der|den|feine?|grobe?|nur noch|es|alle[ns]?)\b.*\b(?:ist|sind|hängt|bleibt|bleiben|steht|stehen|liegt|läuft|normal|fertig)\b', re.I)          # (what one sees after the previous job; nothing for the user's hands)


def _liegt_wie_davor(voll, datei):
    """does the board lie for this job as it lay for the previous one? Read from the sheets of both: the same side up, the same corner, the same size, the same pins, and not from their wording. Otherwise a half-milled second job could show "stick it down over its full area with double-sided tape", and whoever does that loses the position"""
    import werkstatt_opferstueck as OP
    alle = [j.get('datei') for j in sorted(_jobs(voll), key=lambda j: F.folge(str(j.get('datei') or '')))]
    i = alle.index(datei) if datei in alle else 0
    if not i or str(voll.get('id')).startswith('hand/'):
        return False
    try:
        bl, seite = {b['datei']: b for b in OP.blaetter(voll['id'])}, OP.seiten(voll['id'])
    except (OSError, ValueError, KeyError, TypeError, IndexError) as e:
        print('wie davor %s: %s: %s' % (voll.get('id'), type(e).__name__, str(e)[:200]), flush=True)
        return False
    v, b = bl.get(alle[i - 1]), bl.get(datei)          # (a job at the table in between, or one that has no sheet yet: nobody knows)
    if not v or not b or v['platte'] or b['platte']:
        return False
    stifte = lambda x: set(re.findall(r'\b[A-Z]\d{1,2}\b', x['halten']))
    if stifte(b) - stifte(v) or seite.get(b['datei'], 'A') != seite.get(v['datei'], 'A') or HEBT_AB.search(v['danach']):
        return False
    return max(abs(v['ecke'][k] + v['versatz'][k] - b['ecke'][k] - b['versatz'][k]) for k in (0, 1)) < .3 and max(abs(p - q) for p, q in zip(v['stock'], b['stock'])) < .6


def _anschlag(mid, datei, neu=False):
    """the pins of the sacrificial board a lay of this order uses, in words: (which come out first: they held it for the side before, one may stand under the board now · which go in as a stop · where the board
    goes against them), '' for what does not apply. The whole lay hangs on it: when the sacrificial board has moved, a board against its pins has moved with it (werkstatt_stifte)"""
    import werkstatt_opferstueck as OP
    import werkstatt_stifte
    x = OP.aktiv()
    if not x or not mid or mid.startswith('hand/'):
        return '', '', ''
    try:
        l = OP.anlage(werkstatt_stifte.wie_geplant(dict(id=mid), x), mid)
    except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError) as e:
        print('anschlag %s: %s: %s' % (mid, type(e).__name__, str(e)[:200]), flush=True)
        return '', '', ''
    i = next((i for i, o in enumerate(l) if datei in o['dateien']), None)
    if i is None or datei != l[i]['dateien'][0] and not neu:          # (only the first job of a lay is laid down; neu: it had been taken off)
        return '', '', ''
    am_rand = lambda o: [q['name'] for q in o['stifte'] if q['wo'] != 'im Brett' and q['name']]
    jetzt = {q['name'] for q in l[i]['stifte']}
    vor = [o for o in l[:i] if o['dateien']]
    dazwischen = [b for b in OP.blaetter(mid) if b['platte'] and vor and F.folge(vor[-1]['dateien'][-1]) < F.folge(b['datei']) < F.folge(datei)]          # (a job at the sacrificial board itself has them out already)
    raus = sorted({n for o in vor for n in am_rand(o)} - jetzt) if not dazwischen else []
    rein = sorted(am_rand(l[i])) if not any(q['wo'] == 'im Brett' for q in l[i]['stifte']) else []
    return OP._und(raus), OP._und(rein), l[i]['wo'][:1].lower() + l[i]['wo'][1:] if rein else ''


def _ohne_anschlag(mid, datei, winkel):
    """A board that goes against no pin and into no angle: where its corner goes, or '' (the user always wants to read what it is lined up with)"""
    import werkstatt_opferstueck as OP
    if not mid or mid.startswith('hand/') or re.search(r'kreuz|ecke|bündig|anschlag', winkel, re.I):
        return ''
    try:
        b = next((b for b in OP.blaetter(mid) if b['datei'] == datei), None)
        if not b or b['platte'] or b['leer'] or OP._namen(b['halten']) or re.search(r'verschraubt|liegt fest|schraubstock', b['halten'], re.I):          # (the sacrificial board itself, or a vise)
            return ''
        x, y = (b['ecke'][k] + b['versatz'][k] for k in (0, 1))
        a = OP.aktiv()
        e = (a or {}).get('ecke') or OP.ECKE
    except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError) as f:
        print('ohne anschlag %s: %s: %s' % (mid, type(f).__name__, str(f)[:200]), flush=True)
        return ''
    if max(abs(x), abs(y)) < .3:
        return 'Leg die Ecke vorn links genau auf das Kreuz der beiden Kanten' if a else 'Leg die Ecke vorn links genau an Anker 1'
    if a and max(abs(x - e[0]), abs(y - e[1])) < .8:
        return 'Leg das Brett vorn links bündig auf die Ecke der Opferplatte'
    weg = [t for t in (('%s mm %s' % (_punkt(abs(x)), 'rechts neben' if x > 0 else 'links neben')) if abs(x) >= .3 else '', ('%s mm %s' % (_punkt(abs(y)), 'hinter' if y > 0 else 'vor')) if abs(y) >= .3 else '') if t]
    return 'Leg die Ecke vorn links %s %s' % (' und '.join(weg), 'das Kreuz der beiden Kanten' if a else 'Anker 1')


def _nach_oben(t):
    """'A_rueckseite' -> 'Leg das Brett mit der Rückseite nach oben'"""
    n = re.search(r'(r(?:ü|ue)ckseite|vorderseite|oberseite|unterseite)', str(t), re.I)
    if n:
        return 'Leg das Brett mit der %s nach oben' % n[1].lower().replace('ue', 'ü').capitalize()
    return 'Leg das Brett mit Seite %s nach oben' % F.jobname(t)


def _vorher(a, d, namen, aufspann=None, mid='', noch=False):
    """what the user's hands do before the start, short, each a request: what the previous job left, turning over, the pins it goes against, how the board holds, the angle, clamps. noch: its sheet says that it lies as for the previous job (_liegt_wie_davor)"""
    b, z, hin = d.get('blatt') or {}, [], [str(h) for h in a.get('hinweise') or []]
    weg = bool(mid) and _abgenommen(mid, d['datei'])
    raus, rein, wo = _anschlag(mid, d['datei'], weg)
    um = next((h for h in hin if h.startswith('Umspannen')), None)
    ohne = lambda h: _ohne_weiter(h, namen)
    davor = [t.strip() for h in hin if not h.startswith('Umspannen') for t in re.split(r';\s*(?![^(]*\))|(?<=\w\w)\.\s+(?=[A-ZÄÖÜ])', ohne(h)) if t.strip() and not re.search(r'\bServer\b', t)]          # (what the server does meanwhile is nothing for the user's hands)
    liegt = not um and (noch or any(re.search('liegen lassen|nicht abnehmen|nicht bewegen', s, re.I) for s in davor))
    davor = [s for s in davor if not SCHON.search(s)]
    if liegt and not weg and not any(re.search('liegen lassen|nicht abnehmen|nicht bewegen', s, re.I) for s in davor):
        z.append(dict(i='anchor', t=LIEGT))
    if liegt and weg:
        liegt, davor = False, [s for s in davor if not re.search('liegen lassen|nicht abnehmen|nicht bewegen', s, re.I)]
        z.append(dict(i='rotate-ccw', t='Leg das Brett wieder auf, es war inzwischen herunter'))
    for s in davor:
        if re.fullmatch(r'(?:brett|kachel|werkstück)\s+(?:liegen lassen|nicht abnehmen|nicht bewegen)\.?', s, re.I):
            z.append(dict(i='anchor', t=LIEGT))
        else:
            z.append(dict(i='rotate-cw' if re.search('abnehmen|wenden|umdrehen', s, re.I) and not re.search('nicht abnehmen', s, re.I) else 'hand', t=werkstatt_worte.bitte(_klar(s, namen))))
    if not liegt:
        if um:
            n = re.match(r'Umspannen:?\s*Seite (\S+)\s*(?:nach )?oben\W*$', um)
            z.append(dict(i='rotate-cw', t=_nach_oben(n[1]) if n else _klar(re.sub(r'Seite (\S+)', lambda x: 'Seite ' + F.jobname(x[1]), um))))
        elif a.get('seite') and not davor and not z:
            z.append(dict(i='rotate-cw', t=_nach_oben(a['seite'])))
        if raus:
            z.append(dict(i='map-pin', t='Zieh %s heraus' % raus))
        if a.get('dreh'):
            z.append(dict(i='rotate-3d', t=_klar(b.get('halten') or 'Spannzapfen im Futter, kein Klebeband')))
        else:
            for t in [t.strip() for t in re.split(r'\s*\+(?!\s*[A-Z]\d)\s*', str(b.get('halten') or '')) if t.strip() and not re.search('pratze', t, re.I)] or ['klebeband']:
                stift = re.search('stift', t, re.I)
                if re.search('bleibt liegen', t, re.I):          # (it lies there from before, pushed against nothing)
                    rein = ''
                elif rein and not any(x['i'] == 'map-pin' and x['t'].startswith('Steck Stifte') for x in z):
                    z.append(dict(i='map-pin', t='Steck Stifte in %s' % rein))
                z.append(dict(i='layers', t='Kleb Doppelklebeband auf die ganze Unterseite' if rein else 'Kleb es vollflächig mit Doppelklebeband auf') if re.fullmatch(r'(?:doppel)?klebeband(?: vollflächig)?', t, re.I) else dict(i='map-pin' if stift else 'layers', t=('Steck es auf die ' if stift else '') + _klar(t)))
            if rein:
                z.append(dict(i='move', t='Schieb das Brett %s, dann drück es fest' % wo))
            w = str(a.get('winkel') or '').strip()
            if w and not re.match(r'siehe\b', w, re.I):
                if re.match(r'\s*(?:ab\b|ohne|kein|nicht)', _teil1(w), re.I):
                    rest = [re.sub(r'^das\s+', '', p, flags=re.I) for p in re.split(r',\s*', (re.findall(r'\(([^)]*)\)', w) or [''])[0]) if p and 'L-Winkel' not in p]
                    z.append(dict(i='pencil-ruler', t='Schraub den L-Winkel ab', k=_klar(', '.join(rest))))
                    w = ''
                else:
                    z.append(dict(i='pencil-ruler', t='Leg es mit der Ecke in den L-Winkel', k=_klar(_teil1(w))))
            wo = '' if rein or w and not re.match(r'siehe\b', w, re.I) else _ohne_anschlag(mid, d['datei'], str(a.get('winkel') or ''))
            if wo:
                z.append(dict(i='move', t=wo))
            g = next((x for x in (aufspann or {}).get('aufspannungen') or [] if d['datei'] in (x.get('dateien') or [])), {})
            for k, eins, mehr in (('pratzen', 'Spann es mit einer Pratze fest', 'Spann es mit %d Pratzen fest'), ('anschlaege', 'Leg eine Pratze flach als Anschlag an', 'Leg %d Pratzen flach als Anschläge an')):
                if g.get(k):
                    z.append(dict(i='anchor', t=mehr % len(g[k]) if len(g[k]) > 1 else eins, k='wie im Bild'))
    return z + [dict(i='hand', t=_klar(x)) for x in b.get('pruefen_vor_start') or []]


def _werkstueck(mid):
    """the piece of stock a job is made of: the first thing to fetch"""
    if not str(mid).startswith('hand/'):
        import werkstatt_aufbau as AU
        x = AU.gewaehlt(mid)
        return [dict(i='layers', t=' '.join(q for q in (x.get('nr'), x.get('name')) if q), k='aus dem Bestand')] if x else []
    import werkstatt_handlaser as HL
    x = HL.stueck_zu(mid)
    return [dict(i='layers', t=' '.join(q for q in (x['nr'], x.get('name')) if q), k='aus dem Bestand')] if x else []


def _bereitlegen(a, d):
    """what lies on the table before the start: collets, probe, bits with the colour of their can. nur_probe: not needed when the height stays"""
    wz = {int(w['t']): w for w in a.get('werkzeuge') or [] if w.get('t') is not None}
    ts = list(dict.fromkeys(int(x.get('T') or 0) for x in a.get('ablauf') or [] if x.get('art') != 'laser' and int(x.get('T') or 0) != PROBE))
    laser, taster = any(x.get('art') == 'laser' for x in a.get('ablauf') or []), a.get('taster_3d')
    schaft = {T: float((wz.get(T) or {}).get('schaft') or ZANGE) for T in ts}
    out = [dict(i='rotate-3d', t='4. Achse mit Futter')] if a.get('dreh') else []
    for s in dict.fromkeys(([] if taster else [ZANGE]) + list(schaft.values())):
        out.append(dict(i='circle-dot', t='Spannzange ' + _zange(s), nur_probe=not taster and s == ZANGE and ZANGE not in schaft.values()))
    out.append(dict(i='crosshair', t='3D-Taster') if taster else dict(i='crosshair', t='Probe', k='zum Antasten', nur_probe=True))
    if laser:
        out.append(dict(i='flame', t='Lasermodul', k='Schutzbrille auf, Luftreiniger an'))
    for T in ts:
        w = wz.get(T) or {}
        x = FR.fraeser(T, w.get('name'), w.get('dose'))          # (no list of others in a box of the same colour: it is not wanted, neither here nor in vibemill)
        out.append(dict(w=x, t=FR.worte(FR.marke(x))))
    if ts:
        # (rule: never both, the blower pushes the chips past the hood. In front of the chuck there is no room for the hood: both jobs that ran on the 4th axis had it off)
        out.append(dict(i='sauger', t='Staubhaube ab', k='Brille und Maske auf, hier wird nicht abgesaugt') if a.get('dreh') else dict(i='sauger', t='Sauger an, Gebläse aus'))
    return out


class _Bloecke(HTMLParser):
    """vibemill's instructions (HTML out of Markdown) as a plain list: heading, sentence, step, row of a table, picture. The page draws them
    itself, so no foreign HTML ever gets into it"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.text, self.liste, self.zellen, self.kopf = [], '', [], None, False

    def fertig(self):
        t, self.text = re.sub(r'\s+', ' ', self.text).strip(), ''
        if not t:
            return
        z = dict(a='h' if self.kopf else 'li' if self.liste else 'p', t=t)
        if z['a'] == 'li' and self.liste[-1] is not None:
            self.liste[-1] += 1
            z['n'] = self.liste[-1]
        self.out.append(z)

    def handle_starttag(self, tag, attrs):
        if tag in ('p', 'h1', 'h2', 'h3', 'h4', 'li', 'table', 'ul', 'ol', 'img'):
            self.fertig()
        if tag in ('ul', 'ol'):
            self.liste.append(0 if tag == 'ol' else None)
        elif tag in ('h1', 'h2', 'h3', 'h4'):
            self.kopf = True
        elif tag == 'tr':
            self.zellen = []
        elif tag == 'br':
            self.text += ' '
        elif tag == 'img':
            at = dict(attrs)
            n = re.search(r'[?&;]name=([^&"]+)', str(at.get('src') or ''))
            n = unquote(n[1]) if n else str(at.get('src') or '').rsplit('/', 1)[-1]
            if F.BILDTEIL.fullmatch(n):
                self.out.append(dict(a='bild', n=n, t=str(at.get('alt') or '')))

    def handle_endtag(self, tag):
        if tag in ('td', 'th') and self.zellen is not None:
            self.zellen.append(re.sub(r'\s+', ' ', self.text).strip())
            self.text = ''
        elif tag == 'tr' and self.zellen is not None:
            if any(self.zellen):
                self.out.append(dict(a='tab', t=' · '.join(x for x in self.zellen if x)))
            self.zellen = None
        elif tag in ('p', 'h1', 'h2', 'h3', 'h4', 'li', 'ul', 'ol'):
            self.fertig()
            self.kopf = False
            if tag in ('ul', 'ol') and self.liste:
                self.liste.pop()

    def handle_data(self, data):
        self.text += data


def bloecke(html):
    if not html:
        return []
    p = _Bloecke()
    p.feed(str(html))
    p.fertig()
    out = []
    for x in p.out:          # (a list inside a step comes as one line "…: - eins. - zwei": back into lines)
        erst, *rest = [x['t']] if x['a'] != 'li' else re.split(r'(?<=[:.])\s+-\s+(?=[A-ZÄÖÜ])', x['t'])
        out += [x if x['a'] == 'bild' else dict(x, t=_klar(erst))] + [dict(a='li', t=_klar(t)) for t in rest]
    return out[:80]


# ---------------------------------------------------------------- work by hand between the jobs, and jobs that wait for a measurement
def _tisch(d, mid=''):
    """a job at the user's table (epoxy, turning over): what, how much, how long; done is the user's word"""
    import werkstatt_hand as H
    e, ms, g = d.get('erledigt'), d.get('messen'), d.get('messung') or {}
    menge = lambda x: '%s %s' % (_punkt(x['menge'], 2) if isinstance(x.get('menge'), (int, float)) else x.get('menge') or '', x.get('einheit') or '')
    out = dict(ort='An der Fräse' if d.get('ort') == 'Fräse' else 'Am Tisch', abnehmen=bool(d.get('abnehmen')), parallel=bool(d.get('parallel')), topf_min=d.get('topfzeit_min'),
               haerten_h=_punkt(d['aushaerten_h']) if d.get('aushaerten_h') else None, schritte=bloecke(d.get('schritte_html')),
               material=[dict(t=x.get('name') or '', menge=menge(x).strip(), k=_klar(x.get('hinweis')), r=x.get('rolle') or '') for x in d.get('material') or []],
               mischung=str(d['mischung']).replace(':', ' : ') if d.get('mischung') else '', nach='Volumen' if d.get('mischung_nach') == 'volumen' else 'Gewicht')
    out.update(art=d.get('art') or ('messen' if ms else 'giessen' if d.get('mischung') else 'sonst'), wort=d.get('wartet') or '', farben=(d.get('guss') or {}).get('farben') or [], dauer_min=d.get('dauer_min'), mix=H.mischen(d.get('material'), d.get('mischung'), d.get('mischung_nach')))
    if mid and not mid.startswith('hand/') and not ms:
        out.update(ident='f|%s|%s' % (mid, d['datei']), film=H.gefilmt('f|%s|%s' % (mid, d['datei'])))
    if e:
        out['uhr'] = H.uhr(e, d.get('wartet') or '')
        fest = bool(e.get('fest')) or str(e.get('fest_ab')) <= time.strftime('%Y-%m-%d %H:%M')
        out['erledigt'] = dict(wann=_wann(e.get('zeit')), fest=fest, ab=_wann(e.get('fest_ab')))
    if ms:          # (towers touched with the 3D probe: vibemill's own screen watches that, step by step)
        out['messen'] = dict(ok=bool(g.get('ok')), text=('Gemessen %s' % _wann(g.get('zeit')) if g.get('ok') else _satz(g.get('grund'))) if g else '')
    return out


def _kommt(d, voll, namen):
    st = d.get('stand') or {}
    wartet = _wartet(d)
    z = {'laeuft': 'rechnet', 'hochladen': 'laedt', 'fehler': 'fehler'}.get(st.get('zustand')) or ('wartet' if wartet else 'bereit')
    nach = namen.get(_stamm(d.get('wartet_auf'))) or ''
    text = {'rechnet': 'Wird gerade gerechnet' + (', seit ' + time.strftime('%H:%M', time.localtime(st['seit'])) if st.get('seit') else ''), 'laedt': 'Gerechnet, wird auf die Fräse geladen',
            'fehler': 'Rechnen ging nicht. %s' % _satz(st.get('meldung')), 'wartet': 'Wird gerechnet, sobald %s gemessen hat' % (nach or 'der Job davor'),
            'bereit': 'Kann jetzt gerechnet werden' if d.get('auto') else 'Claude rechnet diesen Job'}[z]
    out = dict(z=z, text=text.strip(), warum=_satz(d.get('grund'), namen), nach=dict(datei=d.get('wartet_auf'), name=nach) if nach else None, claude=bool(st.get('postfach')),
               rechnen=bool(d.get('auto') and not wartet and z not in ('rechnet', 'laedt')), nochmal=z == 'fehler',
               haelt=[_nn(j, voll) for j in _jobs(voll) if j.get('nr', 0) > d.get('nr', 0) and not j.get('extern')])
    # measures typed in ahead (VIBEMILL_AUFTRAG.md). vibemill itself says which ones a job takes; as long as it knows nothing of it, the page says so
    if 'vorab' in d:
        out['vorab'] = _vorab(d['vorab'])
    elif d.get('auto') and wartet:
        out['vorab'] = dict(kann=False)
    return out


def _vorab(v):
    if not v:
        return None
    st = v.get('stand') or {}
    ab, werte = st.get('abgleich') or {}, st.get('werte') or {}
    masse = [dict(id=str(x.get('id')), name=x.get('name') or str(x.get('id')), einheit=x.get('einheit') or 'mm', min=x.get('min'), max=x.get('max'), toleranz=_punkt(x['toleranz'], 3) if x.get('toleranz') is not None else '',
                  wie=[_klar(t) for t in x.get('wie') or []], wert=werte.get(x.get('id'))) for x in v.get('masse') or []]
    out = dict(kann=True, geht=bool(v.get('geht')), warum=_satz(v.get('warum')), masse=masse, z=st.get('zustand') or '', text=_satz(st.get('meldung')))
    if ab:
        out['abgleich'] = dict(passt=ab.get('passt') is True, werte=[dict(name=x['name'], einheit=x['einheit'], wert=x['wert'], gemessen=(ab.get('gemessen') or {}).get(x['id'])) for x in masse])
    return out


# ---------------------------------------------------------------- how far each job is, for the project's page
# (the stages have to run through: computed, checked, on the mill, milled, and how often)
STUFEN = ('offen', 'rechnet', 'berechnet', 'abgenommen', 'wartet', 'auf_der_maschine', 'laeuft', 'gelaufen')
CAM = dict(rechnet='rechnet', gerechnet='berechnet')          # (vibemill's words for a part in its CAM; every other one: nothing computed yet)
_drauf = {}          # {(folder, file): (the piece's date, when)}: its queue said "lies there already", though the index of the card is older


def _ordner(mid):
    return str(mid or '').rsplit('/', 1)[-1]


def _index(d):
    """{(folder, file): (this version lies on the card, how often it ran to its end)}, out of vibemill's index of the card"""
    out = {}
    for o in d.get('ordner') or []:
        for x in o.get('dateien') or [] if o.get('mappe') else []:
            if x.get('job'):
                k = (_ordner(o['mappe'].get('id')), re.sub(r'_gedreht(?=\.nc$)', '', str(x.get('name'))))
                da, n = out.get(k, (False, 0))
                out[k] = (da or not (x.get('alt') or x.get('kopie')), max(n, int(x.get('fertig') or 0)))
    return out


def _epoche(s):
    try:
        return time.mktime(time.strptime(str(s or '').replace('T', ' ')[:16], '%Y-%m-%d %H:%M'))
    except (ValueError, OverflowError):
        return None


def _liegt(m, datei, e, index):
    """does this version lie on the card? The index knows what vibemill saw when it last read the card (without long names: the mill's list cuts every path
    after 65 characters), the queue what it loaded in the last day; staende() asks exactly about the rest, bit by bit. In doubt no: then the queue
    answers "schon drauf" and that is remembered"""
    k, neu = (_ordner(m['id']), datei), F._datum(m.get('erstellt'))
    gesagt = _drauf.get(k) or ('', 0)
    a = F._merk.get('/api/start?mappe=%s&datei=%s' % (q(m['id']), q(datei))) or {}
    return index.get(k, (False, 0))[0] or _steht_im_buch(m, datei) or gesagt[0] == m.get('erstellt') and time.time() - gesagt[1] < 1800 or bool(e and e.get('status') == 'fertig' and (_epoche(e.get('ende')) or 0) >= neu) or bool(a.get('t', 0) > neu and (a.get('d') or {}).get('auf_karte'))


def _wartet(d):
    return bool(d.get('wartet_auf') and not d.get('wartet_gelaufen'))


def _rechenbar(d):
    """a job without a file that the compute server could make now: its measurement is there and nobody computes it yet"""
    return bool(d.get('ausstehend') and d.get('auto') and not _wartet(d) and (d.get('stand') or {}).get('zustand') not in ('laeuft', 'hochladen'))


def _stufe(m, j, z, e, index, schlange):
    """(stage, what stands in the way) of one job; z: F._job's state, e: its entry in the upload queue"""
    if z == 'laeuft':
        return 'laeuft', ''
    if j.get('ausstehend'):
        st = j.get('stand') or {}
        w, t = st.get('zustand'), str(st.get('meldung') or '')
        if w in ('laeuft', 'hochladen'):
            return ('rechnet', '') if w == 'laeuft' else ('wartet', 'Lädt')
        if w == 'fehler' and t.startswith('NICHT BEREIT'):          # (computed, but vibemill's check did not let it through)
            return 'berechnet', 'Prüfung nicht bestanden'
        return 'offen', 'Rechnen ging nicht' if w == 'fehler' else 'Kann gerechnet werden' if _rechenbar(j) else F.kommt(j)
    if z == 'fertig':
        return 'gelaufen', '' if j.get('extern') or (j.get('gefraest') or {}).get('aktuell', True) else 'Seither neue Fassung'
    if (j.get('gefraest') or {}).get('aktuell') is False and z == 'offen':          # (for a new board or for the same: not said yet)
        return 'abgenommen', 'Neues oder gleiches Brett?'
    if j.get('extern'):
        return 'abgenommen', 'Von Hand'
    was, sperre = (e or {}).get('status'), _sperre(j['sperre'], _namen(m))['text'] if j.get('sperre') else ''
    if was in ('wartet', 'laedt'):
        return 'wartet', _hoch(m['id'], schlange).get(j['datei'], {}).get('text') or ''
    # (jobs[].karte: ordered in VIBEMILL_AUFTRAG.md; as long as vibemill does not say it, it is put together)
    if j['karte'] in ('da', 'selbst') if j.get('karte') else _liegt(m, j['datei'], e, index):
        return 'auf_der_maschine', sperre or ('Letztes Ergebnis war nicht gut' if z == 'schlecht' else '')
    return 'abgenommen', {'fehler': 'Hochladen ging nicht', 'angehalten': 'Hochladen angehalten'}.get(was) or sperre


def staende(mappen):
    """how far every job of these pieces is: {piece: dict(stufe, zahl, zuletzt, jobs=[dict(datei, name, stufe, zahl, zuletzt, fehlt, hand)])}. Out of four short
    answers of vibemill that are kept anyway (list, state, queue, card), so it may be asked every few seconds; it hands out the last ones and never waits
    longer than a moment (RuntimeError when vibemill has not answered yet). mappen: ids or F.projekt()'s dicts; one vibemill does not know is left out.
    The piece stands where its last job stands that is not milled yet; work by hand does not count, nothing is computed or loaded for it.
    zahl: how often it ran to its end; for the piece: how often all of its jobs did"""
    alle = _schnell('/api/mappen', 45)
    if alle is None:
        raise RuntimeError('Der Fräsdienst antwortet nicht.')
    schlange, index, lauf, out, unklar = _schnell('/api/schlange', 4) or {}, _index(_schnell('/api/karte', 60) or {}), (_schnell('/api/status', 4) or {}).get('lauf') or {}, {}, []
    reihe = {(e.get('mappe'), e.get('datei')): e for e in sorted(schlange.get('eintraege') or [], key=lambda e: e.get('status') != 'fertig')}
    for x in mappen or []:
        mid = x.get('id') if isinstance(x, dict) else x
        try:
            m, _ = _finde(mid, None, alle)
        except LookupError:
            continue
        gut, jobs, lage = [b.get('datei') for b in m.get('bewertungen') or [] if b.get('ergebnis') == 'gut'], [], R.lage(m, lauf)
        for j in _jobs(m):
            datei, g, e, x = j.get('datei'), j.get('gefraest') or {}, j.get('erledigt') or {}, lage['jobs'][j.get('datei')]
            stufe, fehlt = _stufe(m, j, x['z'], reihe.get((m['id'], datei)), index, schlange)
            if stufe in ('abgenommen', 'auf_der_maschine') and not j.get('extern') and not j.get('karte') and not index.get((_ordner(m['id']), datei), (False, 0))[0]:
                unklar.append('/api/start?mappe=%s&datei=%s' % (q(m['id']), q(datei)))
            # (vibemill keeps every finished run but hands out only the last one; the index of the card has the number for files that lie there.
            #  gefraest.zahl: ordered in VIBEMILL_AUFTRAG.md, then it is exact for all)
            zahl = g['zahl'] if type(g.get('zahl')) is int else max(index.get((_ordner(m['id']), datei), (False, 0))[1], gut.count(datei), 1 if g or e else 0)
            jobs.append(dict(datei=datei, name=_nn(j, m), stufe=stufe, zahl=zahl, zuletzt=_epoche(g.get('zeit') or e.get('zeit')), fehlt=fehlt, hand=bool(j.get('extern')), aus=bool(x.get('aus')), dran=j is lage['dran']))
        zaehlt = [j for j in jobs if not j['hand'] and not j['aus']] or jobs
        offen = [j['stufe'] for j in zaehlt if j['stufe'] != 'gelaufen']
        out[mid] = dict(stufe='laeuft' if 'laeuft' in offen else min(offen, key=STUFEN.index) if offen else 'gelaufen', zahl=min((j['zahl'] for j in zaehlt), default=0),
                        zuletzt=max((j['zuletzt'] for j in zaehlt if j['zuletzt']), default=None), jobs=jobs)
    # (does it lie there after all? vibemill reads the whole G-code for that: one job per look, each a quarter of an hour apart, never while the mill works)
    frag = next((w for w in unklar if time.time() - (F._merk.get(w) or {}).get('t', 0) > 900), None)
    if frag and lauf.get('status') not in AKTIV:
        _nebenbei(frag, 900)
    return out


def naechster_schritt(mappe):
    """what brings this piece further: dict(was='rechnen'|'abnehmen'|'hochladen'|'starten'|None, text, datei|dateien). starten only names the job: the
    page opens it (VibeFraesjob.job), and its start keeps every question"""
    mid = mappe.get('id') if isinstance(mappe, dict) else mappe
    s, m = staende([mid]).get(mid), _finde(mid, None, _schnell('/api/mappen', 45) or [])[0]
    if s['stufe'] == 'laeuft':
        return dict(was=None, text='Läuft gerade')
    if R.frage(m, (_schnell('/api/status', 4) or {}).get('lauf')):
        return dict(was=None, text='Neues oder gleiches Brett?')
    auf = lambda stufe: [j for j in s['jobs'] if j['stufe'] == stufe and not j['hand']]
    rechenbar = [d['datei'] for d in _jobs(m) if _rechenbar(d)]
    if rechenbar:
        return dict(was='rechnen', text='Rechnen lassen', dateien=rechenbar)
    if auf('berechnet'):
        return dict(was='abnehmen', text='Prüfung ansehen: %s' % auf('berechnet')[0]['name'], dateien=[j['datei'] for j in auf('berechnet')])
    if auf('abgenommen'):
        n = len(auf('abgenommen'))
        return dict(was='hochladen', text='Hochladen: %s' % (auf('abgenommen')[0]['name'] if n == 1 else '%d Dateien' % n), dateien=[j['datei'] for j in auf('abgenommen')])
    erster = next((j for j in s['jobs'] if j['dran']), None)
    if not erster:
        return dict(was=None, text='Alles gefräst')
    if erster['hand']:
        return dict(was=None, text='Erst von Hand: %s' % erster['name'], datei=erster['datei'])
    if erster['stufe'] == 'auf_der_maschine':
        return dict(was='starten', text='Starten: %s' % erster['name'], datei=erster['datei'])
    return dict(was=None, text='Wird gerade gerechnet' if erster['stufe'] == 'rechnet' else erster['fehlt'] or 'Lädt bald', datei=erster['datei'])


def teile(ids):
    """the same for parts that lie in vibemill's CAM and are no piece yet: {vibemill's id: dict(stufe, mappe)}. A computed one is accepted by handing it in
    (werkstatt_vibemill.act hand_in, which takes only what vibemill's checker has passed); vibemill lists its newest thirty"""
    alle = {p.get('id'): p for p in (F._leise('/api/cam', 15) or {}).get('projekte') or []}
    return {i: dict(stufe='abgenommen' if alle[i].get('mappe') else CAM.get(alle[i].get('zustand'), 'offen'), mappe=alle[i].get('mappe') or None) for i in ids or [] if i in alle}


def rechnen(mappe, datei=None, neu=False):
    """let the compute server make what this piece still lacks, as far as the measurements are there -> the files it began with. Moves nothing; vibemill
    checks the result itself and loads it when it has passed. neu: this one again, its board was measured anew since (or the last try failed)"""
    m, j = _finde(mappe, datei)
    if neu and j:
        _frag('POST', '/api/mappe/nachrechnen', dict(mappe=m['id'], datei=j['datei']), 30)
        _vergiss(m['id'])
        return [j['datei']]
    los = [d['datei'] for d in _jobs(m) if _rechenbar(d) and datei in (None, d['datei'])]
    if not los and j and j.get('ausstehend') and _wartet(j):          # (vibemill would try it without the measurement, fail and tell the user and Claude)
        raise ValueError('Erst muss %s messen.' % (_namen(m).get(_stamm(j['wartet_auf'])) or 'der Job davor'))
    if not los:
        raise ValueError('Hier gibt es gerade nichts zu rechnen.')
    for d in los:
        _frag('POST', '/api/mappe/nachrechnen', dict(mappe=m['id'], datei=d), 30)
    _vergiss(m['id'])
    return los


def hochladen(mappe, dateien=None, jetzt=False):
    """put files of this piece into vibemill's upload queue: loaded at night, or (jetzt) as soon as the mill stands still -> dict(neu=n, da=[files that lie
    there already]). It never starts a job and never moves the mill"""
    m, _ = _finde(mappe)
    da, stand = {d.get('datei'): d for d in _jobs(m) if not d.get('extern') and not d.get('ausstehend')}, _hoch(m['id'])
    if dateien is None:
        dateien = [j['datei'] for j in staende([m['id']])[m['id']]['jobs'] if j['stufe'] == 'abgenommen' and not j['hand']]
    if any(d not in da for d in dateien):
        raise LookupError('Diesen Job gibt es nicht mehr.')
    los = [d for d in dateien if (stand.get(d) or {}).get('z') != 'laedt']          # (one that is loading right now would be loaded twice)
    if not dateien:
        raise ValueError('Es ist nichts mehr zu laden.')
    if not los:
        return dict(neu=0, da=[])
    a = _frag('POST', '/api/schlange', dict(mappe=m['id'], dateien=los, von='vibeFab', jetzt=bool(jetzt)), 40)
    drauf = [d for d in a.get('schon_drauf') or [] if d in los]
    _drauf.update({(_ordner(m['id']), d): (m.get('erstellt'), time.time()) for d in drauf})
    _vergiss(m['id'])
    return dict(neu=len(los) - len(drauf), da=drauf)


# ---------------------------------------------------------------- the start: a reason against it, one question, or a plan
def _verb(s):
    """how vibemill stands with the mill: an · stockt (no word for a moment) · getrennt (released) · belegt (another program has it) · aus · sucht"""
    v = s.get('verbindung') or {}
    z = v.get('verbindung')
    if z == 'verbunden':
        return 'an' if v.get('frisch') else 'stockt'
    if z in ('gestoppt', 'belegt'):
        return 'getrennt' if z == 'gestoppt' else 'belegt'
    return 'aus' if (s.get('ha') or {}).get('steckdose_an') is False else 'sucht'


def ohne_strom(s):
    """its socket is on and nothing flows: switched off at the back, or the plug is out (idle it draws 13 W)"""
    h, v = s.get('ha') or {}, s.get('verbindung') or {}
    return h.get('steckdose_an') is True and h.get('leistung_w') is not None and h['leistung_w'] < 1 and not (v.get('verbindung') == 'verbunden' and v.get('frisch'))


def _halt_auf(text, *hilfe):
    return dict(z='sperre', gruende=[dict(text=text, hilfe=list(hilfe))])


def _laufname(l):
    try:
        m, j = _finde(l.get('mappe'), l.get('datei'))
        return _nn(j, m)
    except NICHTS:
        return F.jobname(l.get('datei'))


def _faehrt_heim():
    import werkstatt_fahren
    return werkstatt_fahren.sanft()


def _nicht_jetzt(s, m, datei):
    """what stands in the way before vibemill is even asked: mill off or in other hands, another job"""
    v, l = _verb(s), s.get('lauf') or {}
    if NEUSTART.laeuft():
        return dict(z='warten', text='Die Fräse startet neu')
    if _faehrt_heim():
        return dict(z='warten', text=TUT.wort('heim'))
    if (_startet.get('z') == 'startet' and time.time() - _startet['t'] < 300) or (l.get('status') in AKTIV and l.get('mappe') == m['id'] and l.get('datei') == datei):
        return dict(z='laeuft')
    if l.get('status') in AKTIV and not (F.unterbrochen(s) and WEITER.steht(l)):
        return _halt_auf('Die Fräse arbeitet noch: %s.' % _laufname(l), dict(was='bedienen', text='Live ansehen'))
    if v == 'aus':
        return _halt_auf('Die Fräse ist aus.', dict(was='einschalten', text='Einschalten'))
    if ((s.get('verbindung') or {}).get('belegt') or {}).get('art') == 'hochladen':          # (files on their way take the only line to the mill: a start goes first)
        import werkstatt_vorfahrt
        return werkstatt_vorfahrt.sagt(m['id'], datei)
    if v == 'getrennt':
        return _halt_auf('Die Fräse ist für die Makera-App freigegeben.', dict(was='verbinden', text='Wieder verbinden'))
    if v == 'belegt':
        return _halt_auf('Ein anderes Programm hat die Fräse, zum Beispiel die Makera-App. Trenn sie dort.')
    if v != 'an':
        return dict(z='warten', text='Die Fräse verbindet sich')
    # (vibemill starts only out of "Bereit" and with nobody else at the mill: said here before anything is answered)
    c, br = s.get('verbindung') or {}, _braucht(s)
    bel = (c.get('belegt') or {}).get('art')
    if bel in ('brettcheck', 'start'):
        return _halt_auf('Es startet gerade ein anderer Job.', dict(was='bedienen', text='Live ansehen'))
    if br:
        return _halt_auf(br['titel'] + '.', dict(was='bedienen', text='Live ansehen'))
    if bel or c.get('zustand') != 'Bereit' or c.get('auftrag_laeuft'):
        return dict(z='warten', text=TUT.wort(bel) or ZUSTAND.get(c.get('zustand')) or 'Die Fräse ist beschäftigt')
    return None


def _frage(name, titel, zeilen, wahl, **mehr):
    return dict(z='frage', frage=dict(id=name, titel=titel, zeilen=[z for z in zeilen if z], wahl=wahl, **mehr))


def _erst_heim(t):
    """nothing starts while the mill does not know where it stands. After a job that was broken off that is only likely, so the user may know better; after a run home that did not arrive, or with a motor that has switched itself off, it is certain, and there is no button past it"""
    d = LAGE.lies()
    if d['warum'] == 'heim':
        return dict(z='sperre', gruende=[dict(text=LAGE.satz(), hilfe=[dict(was='heim', text='Zum Nullpunkt')])])
    return _frage('lage', 'Erst neu starten?', [LAGE.satz(), 'Ein Neustart bringt sie nach Hause. Hände raus!'], [dict(text='Neu starten', tat='neustart', mehr=dict(abbruch=True), halten=True)] + (
        [dict(text='Trotzdem weiter', art='leise', setzt=dict(lage_ok=True))] if d['warum'] != 'motor' else []))


def _unterlage(platte):
    """does the MDF board lie on the bed? vibemill checks every depth against the answer, and a change ends the touch-off of the old one"""
    p = (F._leise('/api/unterlage', 5) or {}).get('eingetragen') or {}
    if platte:
        return _frage('unterlage', 'Liegt die Opferplatte auf dem Bett?', [_klar(p.get('name') or 'MDF-Platte') + (', %s mm dick' % _punkt(p['dicke_mm']) if p.get('dicke_mm') else ''), 'L-Winkel an den Laserlinien'],
                      [dict(text='Ja, sie liegt drauf', tat='unterlage', mehr=dict(platte=True))])
    return _frage('unterlage', 'Ist das schwarze Bett frei?', ['Keine Opferplatte, das Werkstück kommt direkt aufs Bett'], [dict(text='Ja, es ist frei', tat='unterlage', mehr=dict(platte=False))])


KASTEN = 39.4          # (mm) from the silver box's right wall to the front of the jaws (measured on a block: 134.9 less 95.45)


def _d_mindest(mid):
    """All ways on the 4th axis hang on the D that is typed in: eight millimetres too little, a slip of the finger, and the bit runs into the steel jaws. The files say how far the jaws have to be from the free end -> the least D, or None where they do not"""
    ort, weit = F.V.NAS / 'CNC' / str(mid), []
    for f in [*ort.glob('makera/*.nc'), *ort.glob('*.nc')]:
        try:
            with open(f, encoding='ascii', errors='replace') as q:
                weit += [float(x.replace(',', '.')) for x in re.findall(r'Backen-Vorderkante\s+(\d+(?:[.,]\d+)?)\s*mm', q.read(3000))]
        except OSError:
            continue
    return max(weit) + KASTEN if weit else None


def _d_klein(mid, d):
    """a sentence when this D cannot be right, or ''"""
    u = _d_mindest(mid)
    return 'D ist zu klein: Es müssen mindestens %d mm sein. Miss noch einmal, oder zieh die Stange weiter heraus.' % math.ceil(u - .5) if u and d is not None and float(d) < u - .5 else ''


def _d_frage(dreh, mid):
    d, u = (dreh.get('d') or {}).get('d_mm') or dreh.get('d_vorschlag'), _d_mindest(mid)
    return _frage('d', 'Abstand D', ['Von der rechten Wand des silbernen Kastens bis zum freien Ende des Werkstücks', *([_d_klein(mid, d)] if _d_klein(mid, d) else ['Mindestens %d mm' % math.ceil(u - .5)] if u else [])],
                  [dict(text='Stimmt so', tat='d', setzt=dict(d_ok=True))], zahl=dict(name='D', einheit='mm', wert=d, min=math.ceil(u - .5) if u else 5, max=260))


def _mittendrin(m, datei, w):
    """this job broke off half way: it goes on from there. From the beginning only when the user says so explicitly"""
    h = WEITER.halt(m['id'], datei)
    if not h or w.get('von_vorn') is True or R.lage(m)['jobs'].get(datei, {}).get('z') == 'fertig' or h['t'] <= R._sek(R.anfang(m)[0]):
        return None
    x = WEITER.zeig(h)
    if x['z'] == 'baut':
        return dict(z='warten', text='Bereitet den Rest ab %d %% vor' % x['prozent'])
    weiter = {'da': dict(text='Weiter ab %d %%' % x['prozent'], geh=dict(mappe=m['id'], datei=x['datei'])), 'geht': dict(text='Ab %d %% weiter' % x['prozent'], tat='rest'), 'nein': dict(text='Noch einmal versuchen', art='leise', tat='rest')}[x['z']]
    return _frage('mittendrin', 'Bis %d %% ist er gefräst' % x['prozent'], [x['text']], [weiter, dict(text='Ganz von vorn', art='leise', halten=True, setzt=dict(von_vorn=True))])


def _reihe(m, datei, lauf, trotz):
    """the guard before every start: is this the job that comes? (A start once ran the wrong job, so this must never happen again.) The big button leads to the one that comes, the quiet one has to be held. No page and no order gets round it: _starte looks again"""
    h = R.halt(m, datei, lauf, trotz)
    if not h:
        return None
    if h['art'] == 'brett':
        return dict(z='frage', frage=brettfrage(m, lauf))
    ich, l = _nn(next(j for j in _jobs(m) if j.get('datei') == datei), m), [_nn(j, m) for j in h['jobs']]
    mehr = ', '.join(l[:4]) + (' und %d weitere' % (len(l) - 4) if len(l) > 4 else '')
    # (work by hand, or a job that has no file yet: vibemill itself starts nothing past those, so there is nothing to insist on)
    fest = any(j.get('extern') or j.get('ausstehend') for j in h['jobs']) and h['art'] == 'davor'
    doch = [] if fest else [dict(text='Trotzdem %s' % ich, art='leise', halten=True, setzt=dict(trotz=sorted(set(trotz) | {j['datei'] for j in h['jobs']})))]
    if h['art'] == 'davor':
        return _frage('davor', 'Erst kommt %s' % l[0], ['%s sind auf diesem Brett noch nicht gemacht.' % mehr if len(l) > 1 else 'Das ist auf diesem Brett noch nicht gemacht.'],
                      [dict(text='Zu %s' % l[0], geh=dict(mappe=m['id'], datei=h['jobs'][0]['datei']))] + doch)
    n = weiter(m, datei, lauf)
    return _frage('danach', 'Danach lief schon %s' % mehr, ['Auf dem Brett ist seitdem weitergearbeitet worden.'], [dict(text='Weiter: %s' % n['name'], geh=dict(mappe=n['mappe'], datei=n['datei'])) if n else dict(text='Zurück', geh=dict(mappe=m['id'], datei=datei))] + doch)


def plan(mid, datei, w):
    """what a start of this job would do now, and always which job that is: the page shows its number and name big, whatever the answer (wer)"""
    m, j = _finde(mid, datei)
    if j.get('extern') or j.get('ausstehend') or not datei.lower().endswith('.nc'):
        raise LookupError('Dieser Job läuft nicht auf der Fräse.')
    return dict(_plan(m, j, datei, w), wer=dict(mappe=m['id'], datei=datei, nr=j.get('nr'), name=F.jobname(datei, m.get('werkstueck'), m.get('projekt')), voll=_nn(j, m), titel=m.get('titel') or '', gesamt=len(_jobs(m)), fassung=_fassung(m)['nr'], min=round(_sekunden(j) / 60)))


def _plan(m, j, datei, w):
    """w: the user's answers so far. neu_antasten, z0_trotz, neu_messen go to vibemill as they are; liegt, karte: the board has not moved;
    gespannt, d_ok: clamped anew, and D looked at after that; trotz: the jobs whose turn it was, and this one is started all the same; reihe: vibemill's own warnings about skipped jobs that have been read"""
    s = _status(.8)
    weg, lauf = _nicht_jetzt(s, m, datei), s.get('lauf') or {}
    if weg and (weg['z'] == 'laeuft' or lauf.get('status') in AKTIV):
        return weg
    # (first of all, and out of an answer that is seconds old: a start for the wrong job must not even begin with its questions)
    voll, trotz = _frisch('/api/mappe?id=' + q(m['id']), 3, 40), [str(x)[:200] for x in w.get('trotz') or [] if isinstance(x, str)][:60]
    nein = _mittendrin(voll, datei, w) or _reihe(voll, datei, lauf, trotz)
    if nein or weg:
        return nein or weg
    mid, namen = m['id'], _namen(m)
    import werkstatt_stifte
    wird, ging_nicht = werkstatt_stifte.beim_start(mid)
    if wird:
        return dict(z='warten', **wird)
    ja = {k: w.get(k) is True for k in ('neu_messen', 'neu_antasten', 'z0_trotz')}
    p = _frag('GET', '/api/fraese/startplan?mappe=%s&datei=%s%s' % (q(mid), q(datei), ''.join('&%s=1' % k for k in ja if ja[k])), zeit=45)
    z0, bc, dreh = p.get('z0') or {}, p.get('brettcheck') or {}, p.get('dreh')
    von = _von(z0, namen)
    hart, weich, belegt = _einwaende(p, z0, dreh, j, namen, mid, ja)
    import werkstatt_opferstueck as OP
    import werkstatt_aufbau as AU
    tun, stoesst = AU.vorher(mid, datei)
    for nein in (stoesst, OP.sperre(mid, datei)):
        if nein:
            g = AU.sperre(mid, datei) if nein is stoesst else None
            hart.insert(0, dict(g, text=ging_nicht or g['text']) if g else dict(text=nein, hilfe=[]))
    mdf = None if dreh or 'unterlage' in weich else TIEFE.pruefe(mid, datei, p, _angetastet(mid, z0))
    alt = _hoehen(m, voll, datei)
    if alt:          # (reckoned from heights that do not hold any more: no button past it)
        hart.insert(0, dict(text=alt['text'], hilfe=[dict(was='platte', id=alt['id'], text='Zu %s' % alt['nr'])] if alt['was'] == 'messen' else []))
    if mdf and mdf['bis'] > TIEFE.MAX + .005:          # (a hard limit, and no button past it)
        hart.insert(0, dict(text='Dieser Job ginge bis %s mm in die Opferplatte. Mehr als %s mm sind gesperrt.' % (_punkt(math.ceil(mdf['bis'] * 10 - .01) / 10), _punkt(TIEFE.MAX)), hilfe=[]))
    if hart:
        return dict(z='sperre', gruende=hart)
    t = LAGE.verloren(_status(.8))
    if t and not (LAGE.lies()['warum'] == 'abbruch' and ('referenz' in p or w.get('lage_ok') is True)):
        return _erst_heim(t)
    if 'unterlage' in weich:
        return _unterlage(weich['unterlage'])
    if 'd' in weich or dreh and (w.get('gespannt') is True and w.get('d_ok') is not True or _d_klein(mid, (dreh.get('d') or {}).get('d_mm'))):
        return _d_frage(dreh, mid)
    if belegt or p.get('warten'):
        return dict(z='warten', text=belegt or 'Wartet auf die Fräse')
    neu = dict(text='Neu antasten', art='leise', setzt=dict(neu_antasten=True, z0_trotz=False))
    # (asked once more, as vibemill does: height and map are gone then, and a surface that has been milled since cannot be touched again)
    verschoben = dict(text='Neu gespannt' if dreh else 'Brett ist verschoben', art='leise', frage=dict(id='brett', titel='Neu gespannt?' if dreh else 'Brett verschoben oder neu aufgelegt?', zeilen=[('Dann gilt die Höhe nicht mehr' if dreh else 'Dann gelten Höhe und Höhenkarte nicht mehr') + ', der nächste Job tastet neu an.'], wahl=[
        dict(text='Ja, vergessen', art='gefahr', tat='brett', setzt=dict(neu_antasten=False, z0_trotz=False, liegt=False, karte=False, gespannt=bool(dreh), d_ok=False)), dict(text='Nein', art='leise')]))
    keys = [k for x in p.get('reihenfolge') or [] for k in x.get('schluessel') or []]
    gesagt = {'nie:' + d for d, x in R.lage(voll, lauf)['jobs'].items() if x.get('aus') or d in trotz}          # (left out, and the user knows: not asked a second time in vibemill's words)
    if set(keys) - set(w.get('reihe') or []) - gesagt:
        return _frage('reihe', 'Ein Job davor fehlt', [_satz(x.get('text'), namen) for x in p['reihenfolge'] if set(x.get('schluessel') or []) - gesagt], [dict(text='Weiß ich, trotzdem weiter', art='leise', halten=True, setzt=dict(reihe=keys))])
    if z0.get('antasten_noetig') and not ja['neu_antasten']:
        return _frage('flaeche', 'Hier wird neu angetastet', [_satz(re.sub(r'\s*Tippe\s.*$', '', re.sub(r'^\W*Geplant:\s*', '', str(z0['antasten_noetig']))), namen)], [dict(neu, art='')])
    if z0.get('abgewaehlt') and not z0.get('bezug_anders') and WEITER.ist_rest(datei) and not ja['neu_antasten']:          # (what was touched off is milled by now: the height of the first time is the only one there is)
        return _frage('liegt', 'Liegt das Brett noch genau so?', ['Dann geht es mit der Höhe von %s weiter, ohne Probe.' % von], [dict(text='Ja, nicht bewegt', setzt=dict(z0_trotz=True, liegt=True)), verschoben])
    if 'hoehe' in weich or z0.get('regel') and not z0.get('uebernommen') and not ja['neu_antasten']:          # the first touch-off holds as long as the board lies: what happens now is the user's decision, never vibemill's and never ours
        trotz = (z0.get('abgewaehlt') or {}).get('warnung')
        return _frage('hoehe', 'Die Höhe gilt nicht einfach weiter', ['Angetastet bei %s.' % von, _satz(z0.get('entscheiden') or z0.get('nein'), namen)],
                      [dict(neu, art='')] + ([dict(text='Höhe trotzdem behalten', art='gefahr', setzt=dict(z0_trotz=True, neu_antasten=False, liegt=True))] if trotz else []) + [verschoben])
    if z0.get('uebernommen') and w.get('liegt') is not True:
        warnung = (z0.get('von') or {}).get('warnung')
        return _frage('liegt', 'Sitzt das Werkstück noch genau so im Futter?' if dreh else 'Liegt das Brett noch genau so?',
                      ['Dann gilt die Höhe von %s weiter%s, ohne Probe.' % (von, ' und die Höhenkarte auch' if bc.get('uebernehmen') else ''), 'Achtung: ' + _satz(warnung, namen) if warnung else ''],
                      [dict(text='Ja, nicht bewegt', setzt=dict(liegt=True)), neu, verschoben])
    if bc.get('wieder') and w.get('karte') is not True and not ja['neu_messen']:
        k = bc['wieder']
        return _frage('karte', 'Liegt das Brett noch genau so?', ['Dann prüft die Fräse die Höhenkarte von vor %d min nur an %d Punkten nach.' % (k.get('alter_min') or 0, len(k.get('pruefen') or [])), 'Sonst misst sie alle %d Punkte neu.' % len(bc.get('punkte') or [])],
                      [dict(text='Ja, nicht bewegt', setzt=dict(karte=True)), dict(text='Neu messen', art='leise', setzt=dict(neu_messen=True))])
    marke = secrets.token_hex(8)
    with _lock:
        for k in [k for k, x in _plaene.items() if time.time() - x['t'] > PLAN_ALT]:
            _plaene.pop(k)
        # (what vibemill's page sends when its button is held; "ohne Karte" is left to vibemill's own screen)
        _plaene[marke] = dict(t=time.time(), mappe=mid, datei=datei, fuer=R.stempel(voll), trotz=trotz, koerper=dict(mappe=mid, datei=datei, bestaetigt=True, ohne_karte=False, neu_messen=ja['neu_messen'], neu_antasten=ja['neu_antasten'],
                                                                                 z0_uebernehmen=bool(z0.get('uebernommen')), z0_trotz=ja['z0_trotz'], reihenfolge_ok=keys))
    lief = next((x.get('gefraest') or {} for x in _jobs(voll) if x.get('datei') == datei), {}).get('zeit')
    return dict(z='bereit', plan=marke, fakten=([dict(i='history', t='Lief schon einmal', k=_wann(lief))] if lief else []) + _fakten(p, z0, bc, dreh, von, _assistent(mid, datei), mdf, mid), vorher=tun + [_klar(x) for x in p.get('pruefen') or []],
                hinweise=_platte_sagt(mdf) + [_satz(x, namen) for x in p.get('hinweise') or [] if not (mdf and TIEFE.NENNT.search(str(x)))],
                macht=[_satz(re.sub(r'\s*– stimmt das mit der Anleitung\?', '', str(x)), namen) for x in p.get('text') or [] if not str(x).startswith('Datei:')],
                probe=not z0.get('uebernommen'), min=round(_sekunden(j) / 60))


def _angetastet(mid, z0):
    """where the height was touched off, if an earlier job did that at a spot of its own (else None: where this one does)"""
    von = (z0.get('von') or {}) if z0.get('uebernommen') else {}
    d = (von.get('quelle') or {}).get('datei')
    if not von.get('andere_stelle') or not d:
        return None
    try:
        return (_frag('GET', '/api/fraese/startplan?mappe=%s&datei=%s' % (q(mid), q(d)), zeit=45) or {}).get('antasten')
    except NICHTS:
        return None


def _platte_sagt(t):
    """what the spoil board means for this job, if there is anything to know"""
    if not t:
        return []
    return (['An etwa %d %% vom Schnitt bleibt unten eine dünne Haut stehen, bis %s mm, am dicksten %s.' % (max(1, round(t['haut'] * 100)), _punkt(max(.1, t['dick'])), t['wo'])] if t['haut'] > .005 else []) + (
        [] if t['karte'] else ['Die Opferplatte ist nicht vermessen. Die Tiefe kann darum abweichen.'])


def _von(z0, namen):
    """'01 Rückseite Stiftlöcher (Turm 3, 14:32)': the touch-off that holds"""
    qu = (z0.get('von') or z0.get('abgewaehlt') or {}).get('quelle') or z0.get('lage') or {}
    ort = str(qu.get('stelle') or '')
    mehr = [x for x in (ort if ort != 'Modul' and ':' not in ort else '', time.strftime('%H:%M', time.localtime(float(qu['t']))) if qu.get('t') else '') if x]
    return (namen.get(_stamm(qu.get('datei'))) or 'dem Job davor') + (' (%s)' % ', '.join(mehr) if mehr else '')


def _einwaende(p, z0, dreh, j, namen, mid, ja):
    """vibemill's problems, sorted: (what forbids the start, with a way out; what can be answered here; who has the mill just now). A text this
    module does not know forbids the start and leads to vibemill's own screen"""
    hart, weich, belegt, seite = [], {}, '', '#/job?mappe=%s&datei=%s' % (q(mid), q(j['datei']))
    grund = lambda text, *hilfe: hart.append(dict(text=text, hilfe=list(hilfe)))
    for x in p.get('probleme') or []:
        x = str(x)
        if x.startswith(('Die Fräse ist belegt', 'Anker 1 noch nicht', 'Anker 1, sichere')):
            belegt = _klar(x, namen) if x.startswith('Die') else 'Die Fräse wird noch ausgelesen'
        elif x.startswith('Es gilt die erste Antastung') and z0.get('entscheiden'):
            weich['hoehe'] = True
        elif x.startswith('Diese Datei braucht '):
            weich['unterlage'] = 'schwarze Bett' not in x
        elif x.startswith('D fehlt') and dreh:
            weich['d'] = True
        elif x.startswith('Erst Referenzfahrt'):
            seit = _klar((re.match(r'Erst Referenzfahrt: seit (.+?) weiß', x) or ('', 'der Störung'))[1], namen)
            LAGE.vermisst((re.search(r'\((\d\d:\d\d)\)', x) or ('', ''))[1])          # (it is said here to whoever has broken it off: from now on "Zum Nullpunkt" looks for the switches everywhere. Driving there gently did not help, and it was offered again and again)
            grund('Seit %s weiß die Fräse nicht sicher, wo sie steht. Hände raus: Sie sucht ihren Nullpunkt neu.' % (seit[:1].lower() + seit[1:]), dict(was='heim', text='Referenzfahrt', suchen=True))
        elif x.startswith('A 0 '):
            grund(('Die 4. Achse ist noch nicht ausgerichtet.' if 'noch nicht gesetzt' in x else 'Die 4. Achse steht anders als beim Ausrichten.') + ' Wasserwaage auflegen, drehen, dann „Hier ist 0°“ halten.', dict(was='fahren', text='Ausrichten'))
        elif x.startswith('Höhenkarte der Opferplatte fehlt'):
            grund('Die Opferplatte ist noch nicht vermessen.', dict(was='fahren', text='Vermessen'), dict(was='vibemill', hash=seite, text='Ohne Karte'))
        elif ja['neu_antasten'] and 'Neu antasten geht hier' in x:
            grund(_satz(x, namen), dict(was='antwort', weg=['neu_antasten'], text='Zurück'))
        elif j.get('sperre') and (x.startswith('Erst ') or 'fehlt noch' in x or 'härtet noch' in x):
            sp = _sperre(j['sperre'], namen)
            grund(sp['text'] + '.', dict(was='job', datei=sp['datei'], text='Öffnen'))
        elif x.startswith('Erst ') and 'aus seiner Messung gerechnet' in x:          # (its file was computed from what an earlier job measures, and that one never ran on this board)
            grund(_satz(x, namen), dict(was='job', datei=x[5:].split(' fräsen:')[0] + '.nc', text='Öffnen'))
        elif p.get('nachrechnen') and ('neu gerechnet' in x or 'neu rechnen' in x):
            grund(_satz(x, namen), dict(was='rechnen', datei=p['nachrechnen'], text='Neu rechnen'))
        elif x.startswith('vibemill rechnet '):
            grund(_satz(x, namen))
        else:
            grund(_satz(x, namen), dict(was='vibemill', hash=seite, text='Genauer ansehen'))
    return hart, weich, belegt


def _fakten(p, z0, bc, dreh, von, a, mdf=None, mid=''):
    """what is started, in a few lines"""
    out, u, T = [], p.get('unterlage'), (a.get('reihe') or [None])[0]
    if dreh:
        out.append(dict(i='ruler', t='D %s mm' % _punkt((dreh.get('d') or {}).get('d_mm') or 0, 2), k='silberner Kasten bis freies Ende', frage=_d_frage(dreh, mid)['frage']))
    else:
        andere = u or (F._leise('/api/unterlage', 5) or {}).get('eingetragen')
        out.append(dict(dict(i='layers', t='Auf der Opferplatte, %s mm' % _punkt(u['dicke_mm']) if u else 'Direkt auf dem schwarzen Bett'), **(dict(frage=_unterlage(not u)['frage']) if andere else {}),
                        **(dict(k='geht bis etwa %s mm hinein' % _punkt(math.ceil(mdf['bis'] * 10 - .01) / 10)) if mdf else {})))
    if p.get('gedreht'):
        out.append(dict(i='rotate-cw', t='Brett liegt %s° verdreht' % _punkt(abs(p['gedreht'].get('grad') or 0), 2), k='die Datei ist dafür angepasst'))
    if bc.get('uebernehmen'):
        out.append(dict(i='scan-line', t='Höhe und Höhenkarte bleiben', k='von ' + von))
    elif bc:
        k = bc.get('wieder') or {}
        out.append(dict(i='scan-line', t='Erst eine Höhenkarte, %d Punkte' % (len(k.get('pruefen') or []) + len(k.get('messen') or []) if k else len(bc.get('punkte') or [])), k='dann startet der Job von selbst'))
    elif z0.get('uebernommen'):
        out.append(dict(i='arrow-down-to-line', t='Höhe bleibt', k='von ' + von))
    else:
        ort = str(z0.get('stelle') or '')
        k = 'am Modul der 4. Achse' if dreh else ort if ':' not in ort else ''
        out.append(dict(i='arrow-down-to-line', t='Höhe wird neu angetastet', k=k + (', gilt dann für alle folgenden Jobs' if k else 'gilt dann für alle folgenden Jobs') if z0.get('regel') else k))
    w = next((x for x in a.get('werkzeuge') or [] if str(x.get('t')) == str(T)), {})
    return out + [dict(i='hand', t='Die Fräse fragt gleich nach ' + ('der Probe' if not z0.get('uebernommen') else 'dem Lasermodul' if T == LASER else FR.marke(FR.fraeser(T, w.get('name'), w.get('dose'))) if T is not None else 'dem Werkzeug'))]


# ---------------------------------------------------------------- what the mill does this second
def _pausengrund(l):
    """a stop the file itself asks for (M600, to vacuum): vibemill reads the words before it and keeps them in its log"""
    for x in reversed(l.get('meldungen') or []):
        t = str(x.get('text') or '')
        if 'Fräse wartet: ' in t:
            t = _klar(t.split('Fräse wartet: ', 1)[1])
            return werkstatt_worte.bitte(t.capitalize() if t.split(' ')[0].isupper() else t)
        if t.startswith(('Abgleich', 'Läuft', 'Gestartet', 'Weiter')):
            break
    return ''


# at home the bed is all the way forward and the head all the way right and up (Makera's wiki, "X, Y, Z Axis Motor Error": it is the bed that moves in Y, on a ball screw below it)
WEGE = {22: ('Der Kopf kam rechts nicht bis ans Ende', 'rechts neben dem Kopf', 'den Kopf'), 23: ('Der Tisch kam vorn nicht bis ans Ende', 'vorn am Tisch und darunter', 'den Tisch'), 24: ('Der Kopf kam oben nicht bis ans Ende', 'über dem Kopf', 'den Kopf')}


def _stumm(v):
    """the limit switches that were not pressed although the mill stood at its end: vibemill asks for them after a failed run home (for example when a small lever has fallen off one of them)"""
    m = re.search(r'Schalter danach \(M119\): ([^()]*?) nicht gedrückt', ' '.join(str(x) for x in v.get('fw_fehler') or []))
    return re.findall(r'\b([XYZ])_m(?:ax|in)\b', m[1]) if m else []


def _hebel(l):
    wer = 'Der Endschalter der %s-Achse meldet sich' % l[0] if len(l) == 1 else 'Die Endschalter der Achsen %s melden sich' % ' und '.join(l)
    return [wer + ' nicht, obwohl sie am Ende steht.', 'Nachsehen: Sitzt der kleine Blechhebel noch am roten Knöpfchen?', 'Ohne ihn hilft auch kein Neustart.']


def _geklemmt(g, mal):
    """a motor has switched itself off on the way home: where to look. The second time in a row another restart only does the same again: then it is found out by hand, as its maker says, power off"""
    was, wo, teil = WEGE[g]
    if mal < 2:
        return [was + ', da hat der Motor sich selbst geschützt.', 'Sieh erst nach: %s.' % wo, 'Beim Neustart fährt sie von selbst nach Hause.']
    return ['Zum %d. Mal: %s.' % (mal, was[0].lower() + was[1:]), 'Strom aus und %s von Hand bis ans Ende schieben.' % teil, 'Geht das leicht, meldet sich der Endschalter nicht. Geht es schwer, klemmt es dort oder das Gewinde darunter sitzt zu stramm.', 'Dann ein Stück zurückschieben und neu starten.']


import werkstatt_halt as HA
import werkstatt_weiter as WEITER

halt_worte = LAGE.worte


def _namen_jetzt(l):
    m = next((m for m in (F._merk.get('/api/mappen') or {}).get('d') or [] if m.get('id') == l.get('mappe')), None)
    return _namen(m) if m else {}


def _braucht(s):
    """what the mill waits for the user to do, as one question with its buttons; None while it needs nothing. A fault says why it stands, as far as known, and what was before (werkstatt_halt)"""
    b = _braucht0(s)
    if not b or b['art'] != 'stoerung':
        return b
    l, v = s.get('lauf') or {}, s.get('verbindung') or {}
    namen = _namen_jetzt(l)
    g, tun = HA.grund(s, namen), _satz(halt_worte(v)[1])
    if LAGE.halt_nr(v) == 21 and HA.schalter(v):
        b = dict(b, titel=g['titel'], zeilen=g['zeilen'] + ['Danach „Neu starten“, Hände raus: Sie fährt von selbst nach Hause.'])
    elif g.get('zeilen') and LAGE.halt_nr(v) in (1, 3) and LAGE.halt_nr(v) == int(v.get('halt_grund') or 0):
        rest = [z for z in b['zeilen'] if z != tun]
        b = dict(b, titel=g['titel'] or b['titel'], zeilen=g['zeilen'] + [z for z in rest if z not in g['zeilen']] + [tun])
    job = _klar(l.get('datei'), namen) if l.get('datei') and time.time() - (l.get('gestartet_um') or 0) < 6 * 3600 else ''
    return dict(b, bei=job, verlauf=g.get('verlauf') or [])


def _neustart_satz(l, aktiv):
    x = WEITER.stand(l) if aktiv else None
    if x and x['z'] in ('da', 'baut'):
        return 'Nur ein Neustart hilft. Danach geht der Job ab %d %% weiter. Lass das Brett liegen.' % x['prozent']
    return 'Nur ein Neustart hilft%s.' % (', der Job ist damit zu Ende' if aktiv else '')


def _braucht0(s):
    l, v = s.get('lauf') or {}, s.get('verbindung') or {}
    if _verb(s) not in ('an', 'stockt'):
        return None
    z, aktiv = v.get('zustand'), l.get('status') in AKTIV
    if z == 'Alarm' and v.get('frisch'):
        LAGE.beobachte(s)
        g = LAGE.halt_nr(v)
        if g != int(v.get('halt_grund') or 0):
            return dict(id='alarm', art='stoerung', titel=halt_worte(v)[0], zeilen=_hebel(_stumm(v)) if 'XYZ'[g - 22] in _stumm(v) else _geklemmt(g, LAGE.lies()['mal']), wahl=[dict(was='neustart', text='Neu starten', mehr=dict(grund=g))])
        if g == 2:          # (unlocking alone would leave a mill that does not know where it stands)
            return dict(id='alarm', art='stoerung', titel=halt_worte(v)[0], zeilen=_hebel(_stumm(v)) if _stumm(v) else ['Zu Hause heißt: Tisch ganz vorn, Kopf ganz rechts oben. Sieh erst nach, ob dort etwas klemmt.'], wahl=[dict(was='heim', text='Noch einmal', mehr=dict(grund=g))])
        rand = next((m[1].upper() for m in (re.search(r'soft endstop ([xyza])\b', str(x), re.I) for x in v.get('fw_fehler') or []) if m), '')          # (the firmware's English says the same as the reason's name, but for the axis at its limit)
        zeilen = ['Achse %s ist am Ende ihres Wegs.' % rand if rand else '' if v.get('halt') else ' '.join(_satz(x) for x in v.get('fw_fehler') or [])] + [_satz(halt_worte(v)[1])]
        if g > 20:          # (only a restart clears it, and it homes by itself as soon as its power is back: werkstatt_neustart.py)
            return dict(id='alarm', art='stoerung', titel=halt_worte(v)[0], zeilen=[x for x in (zeilen[0], _neustart_satz(l, aktiv), 'Hände raus: Danach fährt sie von selbst nach Hause.') if x],
                        wahl=[dict(was='neustart', text='Neu starten', mehr=dict(grund=g))])
        return dict(id='alarm', art='stoerung', titel=halt_worte(v)[0], zeilen=[x for x in zeilen if x] + (['Danach brich den Job hier ab.'] if aktiv else []),
                    wahl=[dict(was='entsperren', text='Entsperren', mehr=dict(grund=g))])
    if F.unterbrochen(s) and not WEITER.steht(l):
        return dict(id='liegt', art='unterbrochen', titel='Job unterbrochen', zeilen=['Die Fräse ist frei, der Job ist nicht zu Ende gefräst.'], wahl=[])
    w = l.get('wechsel_jetzt')
    if w:
        T, jetzt, nach = int(w.get('T') or 0), z == 'Werkzeugwechsel', bool(w.get('nachmessen'))
        x = FR.fraeser(T, w.get('kurz') or w.get('text'), w.get('dose'))
        titel, zeilen = FR.bitte(x, nach), ['Lass ihn drin, er wird nur nachgemessen.'] if nach else {LASER: ['Setz die Schutzbrille auf.'], TASTER: ['Die Kugel muss frei zu sehen sein.']}.get(T, [])
        if w.get('zange'):
            zeilen.insert(0, 'Dazu die Spannzange %s.' % _klar(w['zange']))
        return dict(id='werkzeug-%d-%s' % (T, w.get('zeile')), art='wechsel', titel=titel, w=x if x['art'] == 'fraeser' else None, zeilen=zeilen + (['Danach misst die Fräse und fährt weiter. Hände raus.'] if jetzt else []),
                    wahl=[dict(was='drin', text='Weiter' if w.get('nachmessen') else 'Ist fest', mehr=dict(T=T))] if jetzt else [])
    if z in ('Pause', 'Unterbrochen', 'Angehalten'):
        g = _pausengrund(l) if z != 'Angehalten' else ''
        return dict(id='pause', art='pause', titel=g or 'Pause', zeilen=['Oder blas die Späne weg.'] if re.search('saug', g, re.I) else [], wahl=[dict(was='weiter', text='Weiter')])
    return None


def _messung(aktiv, laeuft):
    """the board check before a job (probe, points, computing, upload of the fitted copy), as vibemill counts it"""
    try:
        b = _frisch('/api/fraese/brettcheck', 1 if laeuft else 6, 8) or {}
    except (ValueError, RuntimeError):
        return None
    i, n, z = b.get('i') or 0, b.get('n') or 0, b.get('schritt')
    out = dict(an=bool(b.get('laeuft')), mappe=b.get('mappe'), datei=b.get('datei'), beginn=b.get('beginn'))
    if b.get('laeuft'):
        text = {'startet': 'Bereitet das Messen vor', 'probe': 'Wartet auf die Probe', 'brett': 'Misst das Brett, %d von %d' % (i, n), 'gegencheck': 'Prüft die Höhenkarte nach, %d von %d' % (i, n),
                'mdf': 'Misst die Platte daneben, %d von %d' % (i, n), 'rechnen': 'Rechnet die Bahn passend zum Brett', 'hochladen': 'Lädt die angepasste Datei', 'start': 'Startet'}.get(z, 'Misst')
        return dict(out, text=text, prozent=round(100 * i / n) if n and z in ('brett', 'gegencheck', 'mdf') else None)
    if z in ('fehler', 'abgebrochen') and not aktiv and time.time() - float(b.get('beginn') or 0) < 3600 and _gelesen.get('messung') != b.get('beginn'):
        return dict(out, text='Messen abgebrochen.' if z == 'abgebrochen' else _satz(b.get('fehler')), selbst=z == 'abgebrochen')
    return None


ZUSTAND = {'Fraest': 'Fräst', 'Werkzeugwechsel': 'Wartet auf Dich', 'Angehalten': 'Pause', 'Unterbrochen': 'Pause', 'Referenzfahrt': 'Fährt nach Hause', 'Handfahrt': 'Fährt', 'Prueflauf': 'Prüflauf', 'Alarm': 'Störung'}


WORT_START = {'startet': 'Startet', 'tastet': 'Tastet die Höhe an'}          # (before the first chip: "Fräst" on the start page while the probe was still feeling for the wood)


def _lage(s, braucht, b, st, tut=None):
    """one word for what is going on: what needs the user first, then what moves, then what stands. tut: what the mill does that belongs to no job (werkstatt_tut)"""
    l, v, verb = s.get('lauf') or {}, s.get('verbindung') or {}, _verb(s)
    status = l.get('status')
    if braucht:
        return braucht['art']
    if st.get('z') == 'startet' or st.get('z') == 'ok' and time.time() - st['t'] < 12 and status not in AKTIV and not b:
        return 'startet'
    if b and b['an']:
        return 'misst'
    if tut and verb in ('an', 'stockt'):
        return 'arbeitet'
    if verb in ('an', 'stockt') and (status == 'laeuft' or v.get('auftrag_laeuft')) and status != 'gestartet':
        return 'laeuft'
    if status in AKTIV:
        return {'gestartet': 'tastet', 'pause': 'pause'}.get(status, 'laeuft')
    return 'fertig' if status == 'fertig' and verb in ('an', 'stockt') else 'frei' if verb == 'an' else verb


def heim(s, braucht=False):
    """it does not know where it stands, and nothing is going on -> {text, was: what brings it home, t}; None: it knows"""
    t, l, v = LAGE.verloren(s), s.get('lauf') or {}, s.get('verbindung') or {}
    if not t or _verb(s) != 'an' or l.get('status') in AKTIV or v.get('zustand') != 'Bereit' or (braucht if braucht is not False else _braucht(s)):
        return None
    return dict(text=LAGE.satz(), was='heim' if LAGE.lies()['neu'] or LAGE.lies()['warum'] == 'heim' else 'neustart', t=t)


def misslungen(s):
    """a start, or the measuring before one, that came to nothing, until the user has seen it -> {art, name, text, t}. What the user broke off is known and not listed"""
    st = dict(_startet)
    if st.get('z') in ('nein', 'unklar') and time.time() - st['t'] < 900:
        return dict(art='start', name=_laufname(st), text=st.get('text') or '', t=st['t'])
    b = _messung(False, False) if _verb(s) in ('an', 'stockt') else None
    return dict(art='messung', name=_laufname(b), text=b['text'], t=b.get('beginn') or 0) if b and not b['an'] and not b.get('selbst') else None


def kern(s):
    """what tells one state of the mill from another: while this stays the same, only the percent moves"""
    l, v, w = s.get('lauf') or {}, s.get('verbindung') or {}, (s.get('lauf') or {}).get('wechsel_jetzt') or {}
    return [l.get('status'), l.get('mappe'), l.get('datei'), l.get('gestartet_um'), _verb(s), v.get('zustand'), v.get('halt_grund'), v.get('laser'), (v.get('belegt') or {}).get('art'), w.get('T'), w.get('zeile'), bool(w.get('nachmessen')), (s.get('kette') or {}).get('aktiv'), _startet.get('z')]


def rege(s):
    """is anything going on at the mill, or about to? Then it is looked at twice a second"""
    l, v = s.get('lauf') or {}, s.get('verbindung') or {}
    return l.get('status') in AKTIV or bool(v.get('auftrag_laeuft') or v.get('belegt')) or _verb(s) in ('an', 'stockt') and v.get('zustand') not in (None, '', 'Bereit', 'Alarm') or _startet.get('z') == 'startet' and time.time() - _startet['t'] < 900 or _faehrt_heim() or NEUSTART.laeuft()


def lauf():
    """everything the control page shows. The page only draws it"""
    if not V.VIBEMILL:
        return dict(da=False, grund='einrichten')
    s = _status()
    l, v, ha, k = s.get('lauf') or {}, s.get('verbindung') or {}, s.get('ha') or {}, s.get('kette') or {}
    verb, aktiv, bel = _verb(s), l.get('status') in AKTIV, 'heim' if _faehrt_heim() else (v.get('belegt') or {}).get('art')
    st = dict(_startet) if _startet and time.time() - _startet['t'] < 900 else {}
    neu = NEUSTART.stand(verb == 'an' and v.get('zustand') == 'Bereit')
    if neu and neu['z'] == 'laeuft':          # (off, on, coming up: nothing else about it is true for this minute)
        return dict(da=True, z='neustart', text='Startet neu', verb='sucht', braucht=None, messung=None, kamera=bool(ha.get('kamera')), watt=None, pause=False, stopp=False, start=None, steckt=False, warm={}, werte=[], meldungen=[], neustart=neu, zweite=F.zweite(None, False))
    b = _messung(aktiv, bel == 'brettcheck' or bool(st.get('check'))) if verb in ('an', 'stockt') else None
    braucht, tut = _braucht(s), TUT.tut(s, _faehrt_heim()) if verb in ('an', 'stockt') else None
    z = _lage(s, braucht, b, st, tut)
    if st.get('z') == 'startet' and st.get('wartet'):          # (the line is gone for a moment, and the start waits for it: _schick_start)
        z = 'startet'
    text = {'stoerung': 'Störung', 'wechsel': 'Wartet auf Dich', 'pause': 'Pause', 'unterbrochen': 'Unterbrochen', 'startet': 'Verbindet sich, startet gleich' if st.get('wartet') else 'Startet', 'misst': (b or {}).get('text'), 'tastet': 'Tastet die Höhe an', 'laeuft': 'Lasert' if v.get('laser') == 1 else 'Fräst', 'fertig': 'Fertig',
            'frei': ZUSTAND.get(v.get('zustand'), 'Bereit'), 'arbeitet': (tut or {}).get('text'), 'aus': 'Aus', 'getrennt': 'Freigegeben', 'belegt': 'Anderes Programm', 'sucht': 'Verbindet sich', 'stockt': 'Verbindet sich'}[z]
    if z in ('sucht', 'stockt', 'getrennt') and ohne_strom(s):
        text = 'Ohne Strom'
    out = dict(da=True, z=z, text=text, verb=verb, braucht=braucht, messung=b, kamera=bool(ha.get('kamera')) and verb != 'aus' and not ohne_strom(s), watt=round(ha['leistung_w']) if ha.get('leistung_w') is not None else None, pause=v.get('zustand') == 'Fraest',
               stopp=bool(z == 'startet' and st.get('wartet')) or verb in ('an', 'stockt') and (aktiv or bool(v.get('auftrag_laeuft')) or z in ('startet', 'misst', 'wechsel', 'pause', 'arbeitet')),
               start=dict(z=st['z'], text=st.get('text') or '', mappe=st['mappe'], datei=st['datei'], name=_laufname(st), fehlt=bool(st.get('fehlt'))) if st.get('z') in ('startet', 'nein', 'unklar') else None)
    out['neustart'] = dict(neu, weiter=_weiter_nach(neu, l)) if neu and not aktiv and not braucht else None
    out['heim'] = heim(s, braucht)
    # what it measures for, or gets ready for, is the job that comes, not the last one (otherwise the touch-off could show the name of a previous project)
    kommt = b if b and b['an'] and b.get('mappe') else st if z == 'startet' and st.get('mappe') else None
    if kommt and not aktiv:
        l = dict(mappe=kommt['mappe'], datei=kommt.get('datei'), status='kommt')
    elif tut:          # (nothing of the last job is true for this)
        l = {}
        out.update(tut=tut, **({k: tut[k] for k in ('prozent', 'rest_min', 'um')} if tut['prozent'] is not None else {}), teile=[])
    try:          # (names and minutes come from the list; the state, the question and the stop never wait for it)
        m = _finde(l['mappe'])[0] if l.get('mappe') else {}
    except NICHTS:
        m = {}
    for x in (out['start'] if out['start'] and out['start']['z'] != 'startet' else None, b if b and not b['an'] else None):          # (it did not start, or the measuring broke off: which one that was, and what is to do now)
        if x:
            x.update(_wieder(x['mappe'], x['datei'], s.get('lauf') or {}))
    if z == 'fertig' and l.get('status') == 'fertig' and m and F._vorbei(l, m):          # (long over, or put away: the mill is simply free again)
        out.update(z='frei', text=ZUSTAND.get(v.get('zustand'), 'Bereit'))
        m, l = {}, {}
    elif m and l.get('datei') and (aktiv or l.get('status') in ('fertig', 'kommt')):
        out.update(_laufjob(m, l, aktiv))
    if out['z'] == 'frei' and not out['start'] and not b and not braucht and not out['heim']:
        out['vorschlag'] = vorschlag()
    if k.get('aktiv'):
        try:
            kn = _namen(_finde(k.get('mappe'))[0])
        except NICHTS:
            kn = {}
        out['kette'] = dict(glieder=[dict(name=kn.get(_stamm(x)) or F.jobname(x), an=x == k.get('glied')) for x in k.get('dateien') or []], selbst=bool(k.get('bestaetigen')))
    out['zweite'] = F.zweite(m.get('id'), aktiv)
    # (vibemill refuses X and Y while the bit is in the wood; its own screen lifts it)
    out['steckt'] = verb == 'an' and not aktiv and v.get('zustand') == 'Bereit' and isinstance(v.get('z'), (int, float)) and v['z'] < -.05
    out['warm'] = F.waerme() if verb in ('an', 'stockt') else {}
    out['werte'] = _werte(v, out['warm']) if verb in ('an', 'stockt') else []
    namen = _namen(m) if m else None
    out['meldungen'] = _verlauf(l.get('meldungen') or [], namen)
    return out


# what happened during the job, in plain words. vibemill's log is written for whoever maintains it (for example "Abgleich über die Fräse: Zeile 11 (1:33)" under "Einzelheiten"): what is not in this list is not for the user
VERLAUF = ((r'Gestartet: ', 'Gestartet'), (r'Angetastet: Oberseite ([\d,.]+) mm über der Opferplatte(?: \(geplant ([\d,.]+)\))?', lambda m: 'Brett ist %s mm dick' % _punkt_komma(m[1]) + (', geplant %s' % _punkt_komma(m[2]) if m[2] and m[2] != m[1] else '')),
           (r'(?:Fräse wartet bei Zeile \S+ auf|Werkzeugwechsel jetzt:|Telegram: \S* ?Jetzt wechseln:) (.+)', lambda m: 'Wartet auf ' + m[1]), (r'Weiter nach Werkzeugwechsel (T\d+)', lambda m: 'Weiter mit ' + m[1]), (r'Fräse wartet \(Pause\)', 'Pause'), (r'.*Fräse wartet: (.+)', lambda m: 'Wartet: ' + werkstatt_worte.bitte(m[1].capitalize())),
           (r'Läuft wieder', 'Fräst weiter'), (r'Fräse steht bei (\d+:\d\d)', lambda m: 'Angehalten bei %s min' % m[1]), (r'Datei fertig: ', 'Fertig'), (r'(?:Telegram: )?\W*(Angehalten: .+|T\d+ ist .+ mm (?:kürzer|länger).*)', lambda m: m[1]), (r'\W*Nächster Job startet.*', 'Der nächste Job startet von selbst'))
VERLAUF = tuple((re.compile(a), b) for a, b in VERLAUF)


def _verlauf(l, namen=None):
    """-> [{t, text}], the newest first, each thing once"""
    out = []
    for x in l:
        roh = str(x.get('text') or '')
        m, wort = next(((m, w) for m, w in ((a.match(roh), w) for a, w in VERLAUF) if m), (None, None))
        text = re.sub(r'\.$', '', _satz(wort if isinstance(wort, str) else wort(m), namen)) if m else ''
        if text and (not out or out[-1]['text'] != text):
            out.append(dict(t=x.get('zeit'), text=text))
    return out[::-1][:8]


def _punkt_komma(z):
    return str(z).replace('.', ',')


# ---------------------------------------------------------------- what lies ready, when the mill is free
# (for a job long done, suggest something else to do next, or maybe nothing)
FRISCH = 5 * 86400          # (s) what was made ready longer ago is not on the user's mind any more


def _nicht():
    try:
        return dict(json.loads(F.ABLAGE.werkstatt('fraese_spaeter.json').read_text(encoding='utf-8')))
    except (OSError, ValueError, TypeError):
        return {}


def _wieder(mid, datei, lauf):
    """a start that came to nothing: once more only when this is the job whose turn it is. Else the button leads to the one that is (for example when 02 started instead of 01, was broken off, and the big button offered 02 again)"""
    try:
        m, j = _finde(mid, datei)
        return dict(name=_nn(j, m), nochmal=not R.halt(m, datei, lauf), weiter=weiter(m, datei, lauf))
    except NICHTS:
        return dict(name=F.jobname(datei), nochmal=False, weiter=None)


def _weiter_nach(n, lauf):
    """a job was cut off, and the mill has been off and on: where it goes on now"""
    try:
        return weiter(_finde(n['mappe'])[0], '', lauf) if n.get('mappe') else None
    except NICHTS:
        return None


def nicht_jetzt(mid):
    m = next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == mid), None)
    if m:
        d = {k: v for k, v in _nicht().items() if k != mid}
        F.ABLAGE.werkstatt('fraese_spaeter.json').write_text(json.dumps(dict(list(d.items())[-60:], **{mid: m.get('erstellt')}), ensure_ascii=False), encoding='utf-8')


def vorschlag():
    """the order that was made ready last and only waits for the user: its next job lies on the mill -> {mappe, titel, datei, name, min, gesamt, fertig, schau}; None: nothing does"""
    import werkstatt_eingang as EI
    import werkstatt_opferstueck as OP
    weg, alle = _nicht(), [m for m in F._leise('/api/mappen', 45, []) or [] if str(m.get('id')).startswith('_bereit/') and time.time() - F._datum(m.get('erstellt')) < FRISCH and not OP.versteckt(m)]
    alle = sorted((m for m in alle if weg.get(m['id']) != m.get('erstellt')), key=lambda m: -F._datum(m.get('erstellt')))[:10]
    try:
        st = staende([m['id'] for m in alle]) if alle else {}
        lauf = _status(4).get('lauf') or {}
    except RuntimeError:
        return None
    for m in alle:
        n, f = next((j for j in (st.get(m['id']) or {}).get('jobs') or [] if j['dran']), None), brettfrage(m, lauf)
        if (f or n and not n['hand'] and n['stufe'] == 'auf_der_maschine') and EI.gut(m['id']):          # (never something that would stop the user at the start; but what only the user can say is asked here, before going to the mill)
            x = F._mappe(m, lauf, jobs=True)
            return dict(mappe=m['id'], titel=x['titel'], datei='' if f else n['datei'], name='' if f else n['name'], min=x['min'], gesamt=x['gesamt'], fertig=x['fertig'], rest=x['rest'], schau=x['schau'], brettfrage=f)
    return None


def _laufjob(m, l, aktiv):
    """the job on the mill, or the one that has just ended: how far, what comes next"""
    j, namen = next((x for x in _jobs(m) if x.get('datei') == l.get('datei')), {}), _namen(m)
    name = lambda datei: namen.get(_stamm(datei)) or F.jobname(datei)
    out = dict(job=dict(mappe=m['id'], datei=l['datei'], name=name(l['datei']), wort=F.jobname(l['datei'], m.get('werkstueck'), m.get('projekt')), titel=m.get('titel') or '', nr=j.get('nr'), gesamt=len(_jobs(m)), schau=F._schau(m, l['datei'])))
    if not str(m['id']).startswith('hand/'):          # (its whole course in 3D, right on the control page)
        import werkstatt_zeit
        out['job'].update(zeit=werkstatt_zeit.hat(m['id'], l['datei']), voll=name(l['datei']))
        if aktiv and isinstance(l.get('t'), (int, float)):
            out['job']['jetzt'] = dict(t=round(l['t'], 1), geht=l.get('status') == 'laeuft', dauer=l.get('dauer_s'))
    d, r = l.get('dauer_s') or 0, l.get('rest_s')
    if aktiv:
        out.update(prozent=max(0, min(100, round(100 * (d - r) / d))) if d and r is not None else None, rest_min=None if r is None else round(r / 60), rest_s=round(r / 5) * 5 if r is not None and r < 90 else None, um=l.get('fertig_um'), genau=bool(l.get('genau')), teile=_teile(j, m, l.get('t') or 0, d))
        n = l.get('naechster_wechsel')
        if n:
            out['dann'] = dict(w=FR.fraeser(n.get('T'), n.get('kurz') or n.get('text'), n.get('dose')), min=round((n.get('in_s') or 0) / 60), bald=bool(n.get('bald')), zange=_klar(n.get('zange')))
    else:
        out.update(danach=werkstatt_worte.bitte(_satz(_ohne_weiter(l.get('danach'), namen), namen)), brettfrage=brettfrage(m, l))
    n = F.danach(m, dict(l, status='gestartet') if l.get('status') == 'kommt' else l)          # (never vibemill's own word for the next job: that goes by the names of the files)
    if out.get('danach'):          # (what to do after this job is said for the one that follows it. "Brett liegen lassen" is wrong when that one begins anew, on a new board)
        reihe = [q.get('datei') for q in _jobs(m)]
        folgt = reihe[reihe.index(l['datei']) + 1:][:1] if l.get('datei') in reihe else []
        if R.vergangen(m, l) or n and (n[0]['id'] != m['id'] and folgt or n[0]['id'] == m['id'] and folgt != [n[1].get('datei')]):
            out['danach'] = ''
    if n:
        out['naechster'] = dict(mappe=n[0]['id'], datei=n[1]['datei'], name=_nn(n[1], n[0]), min=round(_sekunden(n[1]) / 60), warnung=F.kommt(n[1]) + '.' if n[1].get('ausstehend') else '', **_erst(*n))
    out['luecke'] = _satz((l.get('zeitraffer_luecke') or {}).get('text'))
    return out


def _werte(v, warm):
    zahl = lambda x, n=0: '{:,}'.format(round(x)).replace(',', '.') if n == 0 else _punkt(x, n)
    lage = ['%s %s' % (a, zahl(v[k], 2)) for a, k in (('X', 'x'), ('Y', 'y'), ('Z', 'z')) if isinstance(v.get(k), (int, float))] + (['A %s°' % zahl(v['a'], 1)] if isinstance(v.get('a'), (int, float)) and abs(v['a']) > .05 else [])
    w, an, bits = v.get('werkzeug'), v.get('auftrag_laeuft'), _bits_jetzt()          # (a number that stands in no order says nothing to the user: the machine only remembers it)
    out = [('Lage', ' · '.join(lage)), ('Werkzeug', {PROBE: 'Probe', LASER: 'Laser', TASTER: '3D-Taster', -1: 'keins'}.get(int(w)) or (FR.satz('T%d' % int(w), bits) if int(w) in bits else '') if w is not None else ''), ('Vorschub', zahl(v['vorschub']) + ' mm/min' if an and v.get('vorschub') is not None else ''),
           ('Spindel', ' · '.join(x for x in (zahl(v['spindel']) + ' U/min' if v.get('spindel') else '', zahl(warm['grad'], 1) + ' °C' if 'grad' in warm else '') if x)), ('Netzteil', '%s °C' % zahl(warm['netzteil'], 1) if 'netzteil' in warm else ''), ('Zeile', zahl(v['zeile']) if an and v.get('zeile') else '')]
    return [list(x) for x in out if x[1]]


def _teile(j, m, t, dauer):
    """the job's sections by tool, how long each takes and which one it is in"""
    ab, bits = j.get('ablauf') or [], {b.get('t'): b for b in m.get('bits') or []}
    ges, bis, out, wo = sum(a.get('dauer_s') or 0 for a in ab) or 1, 0, [], t / (dauer or 1)
    for a in ab:
        von, bis = bis, bis + (a.get('dauer_s') or 0)
        out.append(dict(w=FR.fraeser(LASER) if a.get('art') == 'laser' else F._wz(bits, a.get('T')), min=max(1, round((a.get('dauer_s') or 0) / 60)), z='fertig' if wo >= bis / ges else 'an' if wo >= von / ges else ''))
    return out


# ---------------------------------------------------------------- the orders
def _ja(d):
    if d.get('ja') is not True:
        raise ValueError('Erst bestätigen.')


def _starte(d):
    """start a plan the user has seen, once. The request may take a while (vibemill compares the file on the card first), so it runs by itself and the
    control page says how it went; a halt ordered meanwhile is repeated as soon as vibemill has sent the start.
    Before that everything about its turn is looked at once more, fresh from vibemill: is it the job whose name stood on the page, is the order still the version that was seen, does nothing come before it"""
    _ja(d)
    with _lock:
        if _startet.get('z') == 'startet' and time.time() - _startet['t'] < 300:
            raise ValueError('Es startet schon.')
        p = _plaene.pop(str(d.get('plan') or ''), None)
    if not p or time.time() - p['t'] > PLAN_ALT:
        raise ValueError('Das ist zu lange her. Schau es Dir noch einmal an.')
    if d.get('datei') != p['datei'] or p['koerper']['datei'] != p['datei'] or p['koerper']['mappe'] != p['mappe']:
        raise ValueError('Das passt nicht zu dem Job, den Du gesehen hast. Schau es Dir noch einmal an.')
    m = _frisch('/api/mappe?id=' + q(p['mappe']), 0, 40)
    if R.stempel(m) != p['fuer']:
        raise ValueError('Gerade ist eine neue Fassung gekommen. Schau es Dir noch einmal an.')
    if R.halt(m, p['datei'], _status(0).get('lauf') or {}, p['trotz']):
        raise ValueError('Inzwischen ist ein anderer Job dran. Schau es Dir noch einmal an.')
    with _lock:
        if _startet.get('z') == 'startet' and time.time() - _startet['t'] < 300:
            raise ValueError('Es startet schon.')
        _startet.clear()
        _startet.update(z='startet', t=time.time(), mappe=p['mappe'], datei=p['datei'], halt=False)
    reihe = [j.get('datei') for j in _jobs(m)]
    R.lass_aus(m, [x for x in p['trotz'] if x in reihe and reihe.index(x) < reihe.index(p['datei'])])
    threading.Thread(target=_start_senden, args=(p,), name='fraesjob-start', daemon=True).start()


WEG = re.compile('nicht mit der Fräse verbunden')
WARTET_WEG = 75          # (s) the mill's radio falls silent now and then for some forty seconds; nothing has been sent to it then


def _schick_start(p):
    """The start as the user has just ordered it. If the line to the mill was down at that moment, nothing reached it, so the order is not over. The page says what it is waiting for, the user can take the order back,
    and it goes out as soon as the mill answers again; after a good minute it is given up"""
    ab = time.time()

    def noch():          # (checked right before anything goes out: the user may have taken the order back in the very second the line came up)
        with _lock:
            if _startet.get('halt') or _startet.get('datei') != p['datei']:
                raise ValueError('vibemill refused (400): Abgebrochen, wie Du wolltest.')
    while True:
        try:
            if time.time() - ab > 1:
                noch()
                with _lock:
                    _startet.pop('wartet', None)
            return V._call('POST', '/api/fraese/start', p['koerper'], timeout=300, tries=1) or {}
        except ValueError as e:
            if not (re.match(r'vibemill refused \(4\d\d\)', str(e)) and WEG.search(str(e))):
                raise
            while True:
                noch()
                with _lock:
                    _startet.update(t=time.time(), wartet=True)
                if time.time() - ab > WARTET_WEG:
                    raise ValueError('vibemill refused (400): Die Verbindung zur Fräse ist weg und kommt gerade nicht wieder. Ist sie eingeschaltet?')
                time.sleep(2)
                F._vergiss('/api/status')
                v = (_status(0) or {}).get('verbindung') or {}
                if v.get('frisch') and v.get('zustand') == 'Bereit':
                    break


def _start_senden(p):
    try:
        namen = _namen(_finde(p['mappe'])[0])
    except NICHTS:
        namen = {}
    try:
        a = _schick_start(p)
        erg = dict(z='ok', check=bool(a.get('brettcheck')), text='')
    except Exception as e:
        print('fraesjob start:', type(e).__name__, str(e)[:200], flush=True)
        if re.match(r'vibemill refused \(4\d\d\)', str(e)):
            t = re.sub(r'^Nicht gestartet: ', '', _nein(e))
            fehlt = t.startswith('Auf der Karte liegt')
            erg = dict(z='nein', text='Die Datei liegt noch nicht auf der Fräse, oder in einer älteren Fassung.' if fehlt else _satz(t, namen), fehlt=fehlt)
        else:          # (no answer, or a server in trouble, is not a no: the start may be on its way)
            erg = dict(z='unklar', text='Es kam keine klare Antwort. Schau zur Fräse, sie kann trotzdem loslaufen.')
    with _lock:
        halt = _startet.get('halt')
        _startet.update(erg, t=time.time())
    F._vergiss('/api/status')
    for versuch in range(3 if halt and erg['z'] != 'nein' else 0):
        try:
            V._call('POST', '/api/fraese/abbrechen', dict(bestaetigt=True), timeout=20, tries=1)
            _startet.update(z='nein', text='Abgebrochen, wie Du wolltest.')
            break
        except (ValueError, RuntimeError):
            _startet.update(z='unklar', text='Abbrechen kam nicht an. Drück den roten Knopf an der Fräse.')
            time.sleep(1)


def _drin(d):
    """the requested tool is in and tight. Only if the mill asks for exactly that tool now, and once per question: a second press must
    never answer the next question (probe out, bit in)"""
    _ja(d)
    s = _status(0)
    l, w = s.get('lauf') or {}, (s.get('lauf') or {}).get('wechsel_jetzt')
    if not w or (s.get('verbindung') or {}).get('zustand') != 'Werkzeugwechsel':
        raise ValueError('Die Fräse wartet gerade nicht auf ein Werkzeug.')
    if type(d.get('T')) is not int or int(w.get('T') or 0) != d['T']:
        raise ValueError('Die Fräse fragt jetzt nach etwas anderem: %s.' % _klar(w.get('kurz') or w.get('text')))
    k = (l.get('mappe'), l.get('datei'), d['T'], w.get('zeile'))
    with _lock:
        if _gesagt.get('k') == k and time.time() - _gesagt['t'] < 8:          # (said a moment ago, the mill needs a second to show it)
            return
        _gesagt.update(k=k, t=time.time())
    try:
        _frag('POST', '/api/fraese/befehl', dict(art='wechsel_ok'), 10)
    except (ValueError, RuntimeError):
        _gesagt.clear()
        raise


def _halt(was):
    """stop now, whatever state anything is in: nothing is asked first and nothing waited for"""
    HA.selbst(was)
    if _startet.get('z') == 'startet':
        _startet['halt'] = True
        if _startet.get('wartet') and was != 'nothalt':          # (nothing has gone to the mill yet: it is enough not to send it)
            return
    if was == 'nothalt':
        _frag('POST', '/api/fraese/befehl', dict(art='nothalt'), 6)
    else:
        r = _frag('POST', '/api/fraese/abbrechen', dict(bestaetigt=True), 15) or {}
        if r.get('fraese'):          # (something really ran in it)
            LAGE.abbruch('referenz' in r)


def _notiz(m, datei, d):
    """the user's words about a job, for the Claude session that planned it: one package in vibemill's mailbox, closed at once so that a session sees it"""
    text = str(d.get('text') or '').strip()[:4000]
    if len(text) < 2:
        raise ValueError('Schreib oder sprich erst etwas.')
    l = _status(4).get('lauf') or {}
    hier = l.get('mappe') == m['id'] and l.get('datei') == datei and l.get('status') in AKTIV
    p = _frag('POST', '/api/feedback', dict(mappe=m['id'], titel=m.get('titel') or ''), 40)
    ecke, felder = uuid.uuid4().hex, dict(datei=datei, t=str(l.get('t') or 0) if hier else '0', text=text, bewertung='', werte='[]', quelle='lauf' if hier else 'vorab', bild='')
    koerper = ''.join('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (ecke, k, w) for k, w in felder.items()) + '--%s--\r\n' % ecke
    try:
        V._call('POST', '/api/feedback/%s/notiz' % q(p['id']), koerper.encode('utf-8'), 'multipart/form-data; boundary=' + ecke, timeout=40, tries=1)
    except ValueError as e:
        raise ValueError(_klar(_nein(e))) from e
    _frag('POST', '/api/feedback/%s/fertig' % q(p['id']), None, 20)
    return p['id']


def tat(was, d):
    """one order. Everything that belongs to a job names piece and file; both must be in vibemill's list"""
    if was in ('nothalt', 'abbrechen', 'pause'):          # (stopping comes first and needs nothing else)
        if was == 'abbrechen':
            _ja(d)
        if was == 'pause':
            _frag('POST', '/api/fraese/befehl', dict(art='pause'), 8)
        else:
            _halt(was)
        F._vergiss('/api/status')
        return dict(ok=True)
    if was == 'auftrag':          # (a program out of a project's folder becomes an order: werkstatt_programm)
        import werkstatt_programm as PG
        return PG.auftrag(str(d.get('ordner') or ''), d.get('bits') if isinstance(d.get('bits'), dict) else {}, str(d.get('material') or ''))
    if was == 'fassung':          # (an earlier version again, as the newest one)
        import werkstatt_fassungen as FA
        return FA.nehmen(d.get('mappe'), d.get('nr'))
    if was == 'start':
        _starte(d)
    elif was == 'drin':
        _drin(d)
    elif was == 'weiter':
        _ja(d)
        art = {'Pause': 'weiter', 'Unterbrochen': 'weiter', 'Angehalten': 'freigeben'}.get((_status(0).get('verbindung') or {}).get('zustand'))
        if not art:
            raise ValueError('Die Fräse steht gerade nicht auf Pause.')
        _frag('POST', '/api/fraese/befehl', dict(art=art), 10)
    elif was == 'entsperren':
        _ja(d)
        v = _status(0).get('verbindung') or {}
        if v.get('zustand') != 'Alarm' or int(v.get('halt_grund') or 0) != d.get('grund'):
            raise ValueError('Die Störung ist jetzt eine andere. Schau noch einmal hin.')
        if LAGE.halt_nr(v) > 20:
            raise ValueError('Entsperren hilft hier nicht. Sieh erst nach, was klemmt, dann starte sie neu.')
        _frag('POST', '/api/fraese/befehl', dict(art='entsperren'), 12)
    elif was == 'heim':          # (from the fault's own card: once more, and looking for it)
        _ja(d)
        import werkstatt_fahren
        werkstatt_fahren.heim(True)
    elif was == 'neustart':          # off and on again: only for the fault the user is looking at, or once more after a restart that did not work
        _ja(d)
        s = _status(0)
        v, l = s.get('verbindung') or {}, s.get('lauf') or {}
        g = LAGE.halt_nr(v)
        nach = d.get('abbruch') is True and v.get('zustand') == 'Bereit' and l.get('status') not in AKTIV and LAGE.verloren(s)          # (nothing runs, and it has to find home again)
        if not nach and not (d.get('nochmal') is True and (NEUSTART.stand() or {}).get('z') == 'fehler') and (v.get('zustand') != 'Alarm' or g != d.get('grund') or g <= 20):
            raise ValueError('Die Störung ist jetzt eine andere. Schau noch einmal hin.')
        if (v.get('belegt') or {}).get('art') in ('hochladen', 'gedreht'):          # (half a file on its card would count as a whole one)
            raise ValueError('Sie lädt gerade noch eine Datei. Danach geht der Neustart.')
        NEUSTART.los(g, l if l.get('status') in AKTIV else None)
    elif was == 'neustart_weg':
        NEUSTART.weg()
    elif was == 'freigeben':          # (for the Makera app: only one program can hold the mill, so vibeFab has to release it first)
        s = _status(0)
        if (s.get('lauf') or {}).get('status') in AKTIV or _startet.get('z') == 'startet':
            raise ValueError('Die Fräse arbeitet gerade.')
        if (s.get('verbindung') or {}).get('belegt'):
            raise ValueError('Die Fräse ist gerade beschäftigt: %s.' % TUT.wort(s['verbindung']['belegt'].get('art')) or 'gleich noch einmal')
        _frag('POST', '/api/fraese/verbindung', dict(an=False), 10)
    elif was == 'verbinden':          # (vibemill takes up its connection again; it only does so when nobody else has the mill)
        _frag('POST', '/api/fraese/verbindung', dict(an=True), 10)
    elif was == 'kette_ende':
        _ja(d)
        _frag('POST', '/api/kette/ende', {}, 10)
    elif was == 'gelesen':          # (the user has read why a start or a measurement did not work)
        if d.get('beginn') is not None:
            _gelesen['messung'] = d['beginn']
        with _lock:
            if _startet.get('z') != 'startet':
                _startet.clear()
    else:
        return _tat_job(was, d)
    F._vergiss('/api/status')
    return dict(lauf=lauf())


def _tat_job(was, d):
    datei = str(d.get('datei') or '')[:200]
    m, _ = _finde(str(d.get('mappe') or '')[:300], datei or None)
    mid = m['id']
    if was == 'rest':          # (a job the user stopped goes on from there)
        WEITER.nochmal(mid, datei)
        return dict(ok=True)
    if was in ('brett', 'unterlage', 'd'):          # nothing moves, but the next start rests on it
        if was == 'd':
            if _d_klein(mid, _zahl(d.get('wert'))):
                raise ValueError(_d_klein(mid, _zahl(d.get('wert'))))
            _frag('POST', '/api/achse4/d', dict(mappe=mid, d_mm=_zahl(d.get('wert'))), 10)
        else:
            _ja(d)
            if was == 'brett':
                _frag('POST', '/api/lage/brett', dict(mappe=mid), 15)
            elif type(d.get('platte')) is not bool:
                raise ValueError('Liegt die Platte drauf oder nicht?')
            else:
                _frag('POST', '/api/unterlage', dict(platte=d['platte']), 15)
                TIEFE.geloest()
                F._vergiss('/api/unterlage')
        with _lock:          # (a plan made before is no plan any more)
            _plaene.clear()
        return dict(ok=True)
    if was == 'auslassen':          # (not needed here: a tile's last job, stopped on purpose because everything was already clean, used to go on being offered for a week)
        if not datei:
            raise ValueError('Welchen Job?')
        l = _status(0).get('lauf') or {}
        if d.get('an') is not False and l.get('status') in AKTIV and l.get('mappe') == mid and l.get('datei') == datei:
            raise ValueError('Dieser Job läuft gerade.')
        R.lass_aus(m, [datei]) if d.get('an') is not False else R.doch(m, datei)
        F._vergiss('/api/mappen')
        return dict(ok=True)
    if was == 'hoch_alle':          # the rest of the piece, tonight
        a = hochladen(mid)
        return dict(neu=a['neu'], da=len(a['da']))
    if was in ('nochmal', 'anfang'):          # the same once more, out of new wood; or no, it was done · the answer about a new version: a new board, or the same one goes on
        wort = ('weiter' if d.get('an') is False else 'vorn') if was == 'nochmal' else d.get('wort')
        if wort not in ('vorn', 'weiter'):
            raise ValueError('Neues Brett oder dasselbe?')
        if was == 'anfang' and d.get('fuer') != R.stempel(m):
            _vergiss(mid)
            raise ValueError('Gerade ist eine neue Fassung gekommen. Schau noch einmal hin.')
        l = _status().get('lauf') or {}
        if l.get('status') in AKTIV and l.get('mappe') == mid:
            raise ValueError('Dieser Auftrag läuft gerade.')
        R.sage(m, wort)
        with _lock:          # (a plan made before is no plan any more)
            _plaene.clear()
        _vergiss(mid)
        return dict(ok=True)
    if was == 'archiv':
        import werkstatt_projektfilm as PF
        import werkstatt_projekte as PJ
        m = next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == mid), {})
        if d.get('an') is False and m.get('fort'):          # (it is away because its project is: that comes back, and with it all of its orders)
            PJ.hol(PF._ordner(m))
        else:
            _frag('POST', '/api/mappen/archiv', dict(id=mid, archiviert=d.get('an') is not False), 20)
        _vergiss(mid)
        return dict(ok=True)
    if not datei:
        raise ValueError('Welcher Job?')
    if was == 'notiz':
        return dict(notiz=_notiz(m, datei, d))
    if was == 'platz':
        import werkstatt_vorfahrt
        return dict(platz=werkstatt_vorfahrt.platz(mid, datei))
    if was == 'hoch':          # this one now: vibemill loads it as soon as the mill stands
        if hochladen(mid, [datei], True)['da'] and d.get('fehlt') is True:          # (its list says it is there, the mill said it is not: compare and load)
            _frag('POST', '/api/hochladen', dict(mappe=mid, nur=[datei]), 30)
    elif was == 'hoch_weg':
        e = next((e for e in (_frisch('/api/schlange', 0) or {}).get('eintraege') or [] if e.get('mappe') == mid and e.get('datei') == datei and e.get('status') != 'fertig'), None)
        if e and e.get('status') == 'laedt':
            _frag('POST', '/api/hochladen/stopp', dict(id=e.get('upload')), 15)
        elif e:
            _frag('DELETE', '/api/schlange/' + q(e['id']), None, 15)
    elif was == 'tisch':          # done · hard already · not done after all
        if d.get('aktion') not in ('erledigt', 'fest', 'zurueck'):
            raise ValueError('Das gibt es hier nicht.')
        if d['aktion'] == 'fest':
            _ja(d)
        _frag('POST', '/api/mappe/extern', dict(mappe=mid, datei=datei, aktion=d['aktion']), 20)
    elif was == 'rechnen':
        rechnen(mid, datei, bool(d.get('neu')))
    elif was in ('vorab', 'vorab_weg'):          # (VIBEMILL_AUFTRAG.md)
        werte = {str(k)[:40]: _zahl(x) for k, x in (d.get('werte') or {}).items()} if was == 'vorab' else None
        if werte == {}:
            raise ValueError('Trag erst das Maß ein.')
        try:
            if werte:
                _frag('POST', '/api/mappe/vorab', dict(mappe=mid, datei=datei, werte=werte, von='vibeFab'), 30)
            else:
                _frag('POST', '/api/mappe/vorab/weg', dict(mappe=mid, datei=datei), 20)
        except ValueError as e:
            raise ValueError('Das geht erst nach dem nächsten Update des Fräsdienstes.' if str(e) in ('Not Found', 'Method Not Allowed') else str(e)) from e
    else:
        raise ValueError('Das gibt es hier nicht.')
    _vergiss(mid, datei)
    return dict(job=job(mid, datei))


def _zahl(w):
    try:
        x = float(str(w).strip().replace(',', '.'))
    except ValueError:
        x = float('nan')
    if not abs(x) < 1e5:
        raise ValueError('Bitte eine Zahl eintragen, zum Beispiel 25,2.')
    return x


# ---------------------------------------------------------------- the page's addresses
def _nebenher():
    """for the pages of a piece and of a job: what the mill does meanwhile, so that its stop is on every page"""
    try:
        l = lauf()
    except (RuntimeError, ValueError):
        return None
    return dict({k: l.get(k) for k in ('z', 'text', 'stopp', 'pause', 'rest_min')}, braucht=bool(l.get('braucht')), name=(l.get('job') or {}).get('name'), datei=(l.get('job') or {}).get('datei'), mappe=(l.get('job') or {}).get('mappe'))


def stand(was, fragen):
    eins = lambda k: (fragen.get(k) or [''])[0]
    if was == 'fraeslauf':
        return dict(lauf=lauf())
    if not V.VIBEMILL:
        raise LookupError('Hier ist keine Fräse eingerichtet.')
    if was == 'fraesmappe':
        return dict(mappe=mappe(eins('mappe')), lauf=_nebenher())
    if was == 'fraesprogramm':          # (one that lies in a project's folder: werkstatt_programm)
        import werkstatt_programm as PG
        return dict(programm=PG.blatt(eins('ordner')), lauf=_nebenher())
    if was in ('fraesfassungen', 'fraesfassung'):
        import werkstatt_fassungen as FA
        return dict(fassungen=FA.liste(eins('mappe'))) if was == 'fraesfassungen' else dict(fassung=FA.eine(eins('mappe'), eins('nr')), lauf=_nebenher())
    if was == 'fraesjob':
        return dict(job=job(eins('mappe'), eins('datei')), lauf=_nebenher())
    try:
        w = json.loads(eins('wahl') or '{}')
    except ValueError:
        w = {}
    return dict(plan=plan(eins('mappe'), eins('datei'), w if isinstance(w, dict) else {}))


def aufbau(mid, name):
    """vibemill's drawing of how the board lies, for this one job"""
    m, _ = _finde(mid)
    if m['id'].startswith('hand/') or not re.fullmatch(r'aufbau_[^/\\]{1,150}\.(?:svg|png)', str(name or '')):
        raise LookupError('Dieses Bild gibt es nicht.')
    typ, b = F._roh('/api/mappe/bild?mappe=%s&name=%s' % (q(m['id']), q(name)))
    if not typ.startswith('image/'):
        raise LookupError('Dieses Bild gibt es nicht.')
    return typ, b

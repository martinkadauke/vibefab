"""the three ways a notice reaches the user outside the app, each with a switch of its own on the dashboard, and each with its own choice of what comes that way: the mill, the
printer, only what matters. The switches combine.

  durchsage   the TV in the workshop says it aloud and shows it (the speaker display, a service of the house: it switches the TV on and off again, and it has a main switch of its own, which stands above this one). Only what the user has to do at a machine
  licht       the lamps there flash yellow: a Home Assistant automation that waits for the mill itself (another bit, done). As long as all of that is wanted it stays on and does it alone, also while
              vibeFab is away; for everything else (a fault, the printer, only what matters) vibeFab sets it off, and then the automation's own trigger is switched off where both would come
  push        every phone and iPad that has signed on (werkstatt_push)

  stand()                  [{id, name, klein, an, geht}] for the dashboard
  tat(was, d)              'schalte' {kanal, an} · 'wahl' {kanal, art: fraese | drucker | wichtig, an} · 'probe' {kanal: durchsage}: what the mill would say right now (jetzt_dran)
  schick(notice, gilt)     what werkstatt_meldungen has to say goes to the ways that are on; gilt() says whether it still stands

Where they are stands in geraete.json on the server: "durchsage": {"adresse", "name"}, "blitz": {"entitaet", "name"}; the key for the TV is a file. A copy of the data sends nothing and switches nothing."""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'kanaele.json'
SCHLUESSEL = Path(os.environ.get('DURCHSAGE_DATEI', '/geheim/durchsage_token'))
STILL = {'upload', 'geslict', 'druckfertig', 'geladen', 'projektfilm', 'zeitraffer', 'film', 'bild', 'hart'}          # (nothing to do at a machine: the app and the phone are enough)
AUS_DORT = 'am Fernseher ausgeschaltet'
_lock, _merk = threading.RLock(), dict(licht=(0, None), fehler='', erlaubt=(0, True))


# ---------------------------------------------------------------- what is on, and what comes that way
KANAELE, WAHL = ('durchsage', 'licht', 'push'), ('fraese', 'drucker', 'wichtig')


def _anfang(k):
    """the earlier behavior, before the channels could be chosen here: the phone decided for itself what it wants, and the lamps only knew the mill"""
    e = dict(an=True, fraese=True, drucker=k != 'licht', wichtig=False)
    if k == 'push':
        import werkstatt_push
        a = next(iter(werkstatt_push._lies()['abos'].values()), {})
        e.update({w: bool(a.get(w, e[w])) for w in WAHL})
    if k == 'licht':
        z = _automation()
        e['an'] = z is not False
    return e


def _lies():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    out = {}
    for k in KANAELE:
        e = d.get(k)
        out[k] = dict(_anfang(k), **({w: e[w] for w in ('an', *WAHL) if isinstance(e.get(w), bool)} if isinstance(e, dict) else dict(an=e) if isinstance(e, bool) else {})) if not (isinstance(e, dict) and all(isinstance(e.get(w), bool) for w in ('an', *WAHL))) else {w: e[w] for w in ('an', *WAHL)}
    return out


def an(kanal):
    return _lies()[kanal]['an']


def _setze(kanal, **k):
    with _lock:
        d = _lies()
        d[kanal].update({w: bool(v) for w, v in k.items() if w in ('an', *WAHL)})
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        t = DATEI.with_suffix('.tmp')
        t.write_text(json.dumps(d), encoding='utf-8')
        os.replace(t, DATEI)


def will(kanal, x, d=None):
    """does this notice go that way? What matters: the user has something to do, or something is wrong. "Fertig" alone does not"""
    e = (d or _lies())[kanal]
    return e['an'] and e.get(x.get('maschine') or 'drucker', True) and not (e['wichtig'] and (x.get('stufe') or 'info') == 'info')


def _cfg():
    import werkstatt_geraete as G
    c = G._cfg()
    return {k: v if isinstance(v, dict) else {} for k, v in ((k, c.get(k)) for k in ('durchsage', 'blitz'))}


def _kopie():
    import werkstatt_push
    return werkstatt_push.kopie()


# the lamp: a Home Assistant automation
def _ha(art, weg, daten=None):
    import werkstatt_geraete as G
    c = G._verbindung(G._cfg(), 5)
    try:
        return G._ruf(c, art, weg, daten)
    finally:
        c.close()


def _automation(frisch=False):
    """is it waiting for the mill by itself? True, False, or None when Home Assistant does not say"""
    e = _cfg()['blitz'].get('entitaet')
    if not e:
        return None
    if frisch or time.time() - _merk['licht'][0] > 8:
        try:
            z = (_ha('GET', '/api/states/' + quote(e)) or {}).get('state')
        except (RuntimeError, OSError, ValueError):
            z = None
        _merk['licht'] = (time.time(), {'on': True, 'off': False}.get(z))
    return _merk['licht'][1]


def _allein(e):
    """does the automation do the mill's part by itself with this choice?"""
    return e['an'] and e['fraese'] and not e['wichtig']


SELBST = ('wechsel', 'fertig')          # (what the automation waits for)


def _blitz(x, e):
    """the lamps for this notice: set off here, unless the automation has seen the same thing itself"""
    if x.get('maschine') == 'fraese' and x.get('art') in SELBST and _allein(e) and _automation(True) is not False:
        return
    if _kopie():
        print('licht: nur eine Kopie der Daten, kein Blitz (%s)' % x.get('tag'), flush=True)
        return

    def los():
        try:
            _ha('POST', '/api/services/automation/trigger', dict(entity_id=_cfg()['blitz']['entitaet'], skip_condition=True))
            print('licht: blitzt (%s)' % x.get('tag'), flush=True)
        except (RuntimeError, OSError, KeyError) as f:
            print('licht: %s: %s' % (type(f).__name__, str(f)[:160]), flush=True)
    threading.Thread(target=los, name='licht', daemon=True).start()


def _schalte_licht(wert):
    e = _cfg()['blitz'].get('entitaet')
    if not e:
        raise ValueError('Das gelbe Licht ist noch nicht eingerichtet.')
    if _kopie():
        raise ValueError('Das ist nur eine Kopie der Daten, hier wird nichts geschaltet.')
    if _automation(True) is bool(wert):
        return
    try:          # (a flash that is running just now ends as it should: the lamp must not stay yellow)
        _ha('POST', '/api/services/automation/' + ('turn_on' if wert else 'turn_off'), dict(dict(entity_id=e), **({} if wert else dict(stop_actions=False))))
        for _ in range(12):
            if _automation(True) is bool(wert):
                return
            time.sleep(.25)
    except (RuntimeError, OSError) as f:
        print('kanaele licht: %s: %s' % (type(f).__name__, str(f)[:160]), flush=True)
        raise ValueError('Home Assistant antwortet gerade nicht. Das gelbe Licht ist, wie es war.') from None
    raise ValueError('Home Assistant hat es nicht übernommen. Das gelbe Licht ist, wie es war.')


# ---------------------------------------------------------------- said aloud
MASS = re.compile(r'\s*(?:Ø\s*)?\d+(?:,\d+)?\s*×\s*\d+(?:,\d+)?(?:\s*mm)?')


def sprich(t):
    """a line of the app as one would say it: no numbers of bits, no sizes, no signs"""
    t = re.sub(r'\bT\d+\s+(?=[A-ZÄÖÜ\d])', '', str(t or ''))
    t = re.sub(r'(?<![\d,.:])(\d{2})[a-z]?\s+(?=[A-ZÄÖÜ])', lambda q: 'Job %d, ' % int(q[1]), t)
    t = MASS.sub('', re.sub(r'\s*\([^)]*\)', '', t))
    for a, b in ((r'\s+[–—]\s+', ', '), (r'\b([AHPX])(\d)([A-Z])\b', r'\1 \2 \3'), (r'(\d)\s*°\s*C\b', r'\1 Grad'), (r'(\d)\s*°', r'\1 Grad'), (r'(\d)\s*%', r'\1 Prozent'), (r'(\d)\s*min\b', r'\1 Minuten'), (r'(\d)\s*h\b', r'\1 Stunden'), (r'(\d)\s*mm\b', r'\1 Millimeter'), (r'(\d)\s*g\b', r'\1 Gramm'),
                 (r'×', ' mal '), (r'Ø', 'Durchmesser '), (r'″', ' Zoll'), (r'[„“"»«*_#]', ''), (r'\s+([.,;:!?])', r'\1'), (r'\s{2,}', ' ')):
        t = re.sub(a, b, t)
    return t.strip(' ,;·')


BITTE = re.compile(r'\b(Hol|Leg|Setz|Sieh|Lösch|Drück|Mach|Nimm|Schließ|Öffne|Tausch|Reinig|Zieh|Prüf|Steck|Wähl|Bestätig|Schalt|Räum)(e?)\b(?! bitte)(?! Dir)')


def fliessend(t):
    """for the voice, not for the screen: one sentence instead of several short ones. The voice writes down what it has said and compares; of a sentence of five or six words not one may be misheard, or the whole announcement is
    refused (several short sentences once stayed on the TV and nobody spoke). In a longer one a single word may go wrong. And one asks nicely"""
    t = BITTE.sub(r'\1\2 bitte', str(t or '').strip())
    t = re.sub(r'\bSieh bitte (?=[A-ZÄÖÜ]|den |die |das |ihn )', 'Sieh Dir bitte ', t)
    t = re.sub(r'(?<!\d)[.!?]\s+(?=\S)', ', ', re.sub(r'(?<=\d)[.!?]\s+(?=[A-ZÄÖÜ])', ', ', t)).strip(' ,')
    return t if not t or t[-1] in '.!?' else t + '.'


def _saetze(teile):
    return ' '.join(q if q[-1] in '.!?' else q + '.' for q in (str(p or '').strip(' ·') for p in teile) if q)


def ansage(x):
    """a notice as the user hears it: dict(titel, text, sprechen), or None when it is nothing for the workshop. Short, as one calls it across the room: what it is, what to do now"""
    import werkstatt_fraeser as FR
    if x.get('maschine') not in ('fraese', 'drucker') or x.get('art') in STILL:
        return None
    wer, art = {'fraese': 'Fräse', 'drucker': 'Drucker'}[x['maschine']], x.get('art')
    titel, teile = FR.worte(x.get('titel')).strip(), [t for t in FR.worte(x.get('text')).split(' · ') if t.strip()]
    kopf = {'fertig': 'Druck fertig' if wer == 'Drucker' else 'Fräse: fertig', 'geschafft': 'Drucker: fertig', 'wechsel': 'Fräser wechseln', 'pause': wer + ' wartet', 'stoerung': 'Fräse steht', 'abbruch': 'Druck abgebrochen', 'strom': 'Fräse ohne Strom', 'weg': wer + ' antwortet nicht'}.get(art, wer)
    w = x.get('fraeser') if isinstance(x.get('fraeser'), dict) else None
    if art == 'wechsel' and w:          # (the user stands there with the box in hand: the color finds it)
        name = sprich(w.get('name') or '')
        was = {'probe': 'die Probe', 'laser': 'das Lasermodul', 'taster': 'den 3D-Taster'}.get(w.get('art')) or 'den ' + (name or 'nächsten Fräser')
        satz = 'Die Fräse wartet auf Dich. Setz bitte %s ein%s.' % (was, ', ' + w['wort'] if w.get('wort') and w.get('art') == 'fraeser' else '')
        return dict(titel=kopf, text=satz, sprechen=fliessend(satz))
    if art in ('fertig', 'geschafft', 'abbruch'):          # (which piece it is stands on the screen; aloud first what is done, then what comes)
        return dict(titel=kopf, text=_saetze([titel] + teile)[:220], sprechen=fliessend(sprich(_saetze([titel] + [t for t in teile if not (wer == 'Fräse' and ' – ' in t and len(teile) > 1)])))[:260])
    return dict(titel=kopf, text=_saetze([titel] + teile[:1])[:220], sprechen=fliessend(sprich(_saetze([('Die Fräse: ' if wer == 'Fräse' else 'Der Drucker: ') + titel if wer.lower() not in titel.lower() else titel] + teile[:1])))[:260])


LETZTE = DATEI.with_name('durchsage_zuletzt.json')


def _merk_dir(x, a):
    """the last thing the mill called the user for: played again by the test when nothing else is due"""
    if x.get('maschine') == 'fraese' and x.get('art') in ('wechsel', 'pause', 'stoerung'):
        try:
            LETZTE.write_text(json.dumps(a, ensure_ascii=False), encoding='utf-8')
        except OSError as e:
            print('durchsage zuletzt: %s' % str(e)[:120], flush=True)


def jetzt_dran():
    """what the test says: the announcement that really stands now, as it would normally come. What the mill waits for this moment; while it runs, the bit that comes next; else what it said last"""
    try:
        import werkstatt_meldungen as MD
        for x in sorted(MD.offen('fraese'), key=lambda x: (x.get('art') not in ('wechsel', 'pause', 'stoerung'), -(x.get('t') or 0))):
            a = ansage(x)
            if a:
                return a
    except Exception as e:          # (something is always said: someone may be standing there with a guest)
        print('durchsage probe: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
    try:
        import werkstatt_fraese as F
        import werkstatt_fraeser as FR
        s = F._leise('/api/status', 5, {}) or {}
        n = (s.get('lauf') or {}).get('naechster_wechsel') if (s.get('lauf') or {}).get('status') == 'laeuft' else None
        w = FR.fraeser(n.get('T'), n.get('kurz') or n.get('text'), n.get('dose')) if isinstance(n, dict) else (((F._jetzt(s, F._leise('/api/mappen', 45, []) or []) or {}).get('danach') or {}).get('wz'))
        a = ansage(dict(maschine='fraese', art='wechsel', titel='Fräser wechseln', text='', fraeser=w)) if w else None
        if a:
            return a
    except Exception as e:
        print('durchsage probe: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
    try:
        a = json.loads(LETZTE.read_text(encoding='utf-8'))
        if a.get('text'):
            return a
    except (OSError, ValueError, AttributeError):
        pass
    return dict(titel='vibeFab', text='So klingt es, wenn Fräse oder Drucker Dich brauchen.')


def _token():
    try:
        return SCHLUESSEL.read_text(encoding='utf-8').strip()
    except OSError:
        return ''


def _ruf(a):
    """one announcement -> '' or why it was not taken"""
    return _gib(a)[0]


def _gib(a):
    """-> ('' or why it was not taken, its number over there)"""
    adr, key = _cfg()['durchsage'].get('adresse'), _token()
    if not adr or not key:
        return 'nicht eingerichtet', ''
    r = urllib.request.Request(adr, json.dumps(dict(a, quelle='vibeFab'), ensure_ascii=False).encode('utf-8'), {'Content-Type': 'application/json; charset=utf-8', 'Authorization': 'Bearer ' + key}, method='POST')
    try:
        with urllib.request.urlopen(r, timeout=10) as q:
            t = q.read(2000)
        try:
            return '', str(json.loads(t).get('id') or '')
        except (ValueError, AttributeError):
            return '', ''
    except urllib.error.HTTPError as e:
        if e.code == 423:          # (its own main switch)
            _merk['erlaubt'] = (time.time(), False)
        return AUS_DORT if e.code == 423 else 'abgelehnt (%d)' % e.code, ''
    except (OSError, ValueError) as e:
        return 'nicht erreichbar (%s)' % type(e).__name__, ''


STUMM, OHNE = 'stumm geblieben', 'ohne Stimme gezeigt'          # (OHNE: gong and words were on the screen, only nobody spoke. It is not sent again: the user has it in front of them)


def _gehoert(ident, bis=120, takt=2):
    """was it really said? Taken is not said: once the voice had no room left on its computer, every announcement was taken, none was heard, and the TV stayed off. -> '' said (or the list over there does not say), None: not yet, else why not"""
    adr, key, ende = _cfg()['durchsage'].get('adresse'), _token(), time.time() + bis
    while ident and time.time() < ende:
        time.sleep(takt)
        try:
            with urllib.request.urlopen(urllib.request.Request(adr, headers={'Authorization': 'Bearer ' + key}), timeout=6) as q:
                l = json.loads(q.read(200000)).get('durchsagen') or []
        except (OSError, ValueError, AttributeError):
            continue
        s = next((str(x.get('stand') or '') for x in l if isinstance(x, dict) and str(x.get('id')) == ident), None)
        if s is None or s == 'gesagt' or s.startswith('zur'):
            return ''
        if s.startswith('gezeigt ohne Stimme'):
            print('durchsage: ohne Stimme (%s): %s' % (ident, s[:160]), flush=True)
            return OHNE
        if s.startswith('verworfen'):
            return AUS_DORT
        if s.startswith('Fehler'):
            print('durchsage: nicht gesprochen (%s): %s' % (ident, s[:160]), flush=True)
            return STUMM + (', die Stimme antwortet nicht' if 'Stimme' in s else ', der Fernseher antwortet nicht' if 'Fernseher' in s else '')
    return None if ident else ''


def _erlaubt():
    """does the speaker display take announcements at all? What it said last; asked anew in the background, the dashboard never waits for it"""
    adr = _cfg()['durchsage'].get('adresse')
    if adr and time.time() - _merk['erlaubt'][0] > 20:
        _merk['erlaubt'] = (time.time(), _merk['erlaubt'][1])

        def frag():
            try:
                with urllib.request.urlopen(adr.rstrip('/') + '/erlaubt', timeout=4) as q:
                    _merk['erlaubt'] = (time.time(), json.loads(q.read(500)).get('erlaubt') is not False)
            except (OSError, ValueError):          # (not there: the next announcement says so)
                pass
        threading.Thread(target=frag, name='durchsage-erlaubt', daemon=True).start()
    return _merk['erlaubt'][1]


def _sage(a, tag, gilt=None):
    for warte in (0, 15, 60):
        time.sleep(warte)
        if gilt and not gilt():          # (the user was quicker: the bit is in)
            return
        f, ident = _gib(a)
        f = f or _gehoert(ident) or ''
        _merk['fehler'] = f
        print('durchsage: %s (%s)' % (f or 'gesagt', tag), flush=True)
        if not f or not f.startswith(('nicht erreichbar', STUMM)):
            return


def schick(x, gilt=None):
    import werkstatt_push
    d = _lies()
    if will('push', x, d):
        werkstatt_push.sende(x, gilt)
    a = ansage(x)
    if a:
        _merk_dir(x, a)
    if a and will('licht', x, d) and _cfg()['blitz'].get('entitaet'):
        _blitz(x, d['licht'])
    if not a or not will('durchsage', x, d):
        return
    if _kopie():
        print('durchsage: nur eine Kopie der Daten, nichts gesagt (%s)' % x.get('tag'), flush=True)
        return
    threading.Thread(target=_sage, args=(a, x.get('tag'), gilt), name='durchsage', daemon=True).start()


# ---------------------------------------------------------------- for the dashboard
def stand():
    import werkstatt_push
    c, z, n, d = _cfg(), _automation(), len(werkstatt_push._lies()['abos']), _lies()
    da, w = bool(c['durchsage'].get('adresse') and _token()), lambda k: {q: d[k][q] for q in WAHL}
    licht = d['licht']['an'] and not (_allein(d['licht']) and z is False)          # (switched off over there: then it is off)
    keins = lambda k, t: 'Wähl Fräse oder Drucker, sonst kommt nichts' if d[k]['an'] and not d[k]['fraese'] and not d[k]['drucker'] else t
    # (only the ways there are: a television that speaks and a light that flashes are entered in geraete.json)
    return [k for k in (dict(id='durchsage', name=c['durchsage'].get('name') or 'Durchsage am Fernseher', symbol='tv', an=d['durchsage']['an'], wahl=w('durchsage'), geht=da, klein='Noch nicht eingerichtet' if not da else AUS_DORT[0].upper() + AUS_DORT[1:] if not _erlaubt() else 'Zuletzt ' + _merk['fehler'] if _merk['fehler'] and _merk['fehler'] != AUS_DORT else keins('durchsage', 'Der Fernseher sagt es an')),
            dict(id='licht', name=c['blitz'].get('name') or 'Gelbes Licht', symbol='lightbulb', an=licht, wahl=w('licht'), geht=z is not None, klein=keins('licht', 'Alle Lichter blitzen zweimal') if z is not None else 'Home Assistant antwortet nicht' if c['blitz'].get('entitaet') else 'Noch nicht eingerichtet'),
            dict(id='push', name='Push aufs Handy', symbol='smartphone', an=d['push']['an'], wahl=w('push'), geht=True, klein='Noch kein Gerät angemeldet' if not n else keins('push', 'Ein Gerät ist angemeldet' if n == 1 else '%d Geräte sind angemeldet' % n))) if k['id'] == 'push' or (c['durchsage'].get('adresse') if k['id'] == 'durchsage' else c['blitz'].get('entitaet'))]


def tat(was, d):
    kanal = str(d.get('kanal') or '')
    if was in ('schalte', 'wahl'):
        k = 'an' if was == 'schalte' else str(d.get('art') or '')
        if kanal not in KANAELE or was == 'wahl' and k not in WAHL or not isinstance(d.get('an'), bool):
            raise ValueError('Das gibt es hier nicht.')
        if kanal == 'licht':          # (the automation first: when Home Assistant is away nothing changes, here neither)
            _schalte_licht(_allein(dict(_lies()['licht'], **{k: d['an']})))
        _setze(kanal, **{k: d['an']})
    elif was == 'probe' and kanal == 'durchsage':
        if _kopie():
            raise ValueError('Das ist nur eine Kopie der Daten, hier wird nichts gesagt.')
        a = jetzt_dran()
        f, ident = _gib(a)
        g = f or _gehoert(ident, 50, 1)          # (the user stands before it: told what really happened, not that it was sent)
        f = g or ''
        _merk['fehler'] = f
        if f == OHNE:
            raise ValueError('Der Fernseher hat es nur gezeigt. Die Stimme antwortet nicht.')
        if f.startswith(STUMM):
            raise ValueError('Der Fernseher ist ' + f + '.')
        if f:
            raise ValueError('Durchsagen sind am Fernseher selbst ausgeschaltet. Dort steht der Hauptschalter.' if f == AUS_DORT else 'Der Fernseher ist ' + f + '.')
        print('durchsage: gesagt (probe)', flush=True)
        return dict(kanaele=stand(), gesagt=a['text'], gehoert=g is not None)
    else:
        raise ValueError('Das gibt es hier nicht.')
    return dict(kanaele=stand())

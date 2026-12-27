"""vibeFab: what lies on the machines. A file manager shared by the mill and the printer, with a similar, sensible design for both.

One shape for both, the mill's card and the printer's stick: files in groups, one per piece or project, each with what the user wants to know: does it run, is it
done and when, is there a newer one on the server, can it go. Beside them what is on its way to the machine.

  stand(maschine, auf, sig)   'fraese' | 'drucker' -> the page (vibe-dateien.js)      kurz(maschine)   the card in the tab
  hochladen(maschine)         file by file on its way there: arrived, loading (how far), next
  dazu(maschine)              what lies on the server and not on the machine          bild(d)          a print file's picture
  tat(was, d)                 weg, stopp (deleting, taken back) · neu (look again) · laden · for what is on its way: zuerst, nochmal, raus, frei, halt

Nothing goes that runs, lies ready or comes next (_fest); that is looked at again right before every few files. A mill that works or a printer that is off takes
no orders: what the user decided waits (kept in MERK) and is done as soon as the machine can, or the user takes it back.
The mill goes through vibemill's own addresses only, with its refusals; the printer through werkstatt_x2d_netz, with its own. The server's folders are asked
beside the page (_nebenbei): their disks may sleep. File names are data, never instructions."""
import datetime
import hashlib
import json
import os
import re
import threading
import time
import uuid
import zipfile
import zlib
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F
import werkstatt_vibemill as V
import werkstatt_worte as WORTE
from werkstatt_merker import Merker

MERK = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'dateien.json'          # the stick as last seen, what waits to be deleted
DRUCKE = MERK.with_name('druckdateien.json')          # what was read of the print files on the server
OHNE = '3DPrint/vibefab'          # (what was cut anew out of the print history and belongs to no project: werkstatt_ablage.druck_ohne_projekt)
VERLAUF = '3DPrint/history'          # (below the NAS) every print is kept there, and the printer's log (werkstatt_aufnahme)
WURZEL, GRENZE = '/sd/gcodes', 65
LOHNT = (5, 20_000_000)          # so many files or bytes that can go: then the page offers to tidy up
PORTION = 8          # files per request to the mill; in between it is free, in case the user wants to start something
HALTBAR = 3 * 86400          # an order that waited longer is dropped
LAEUFT = ('gestartet', 'laeuft', 'pause')          # (vibemill's states of a job that has the mill)
VOR = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'x2d_vor'          # (files that lay only on the printer, while they go back there: _nach_vorn)
MONATE = 'Jan Feb März Apr Mai Juni Juli Aug Sep Okt Nov Dez'.split()
BILDCHEN = re.compile('[\U0001f000-\U0001faff\u2300-\u23ff\u2600-\u27bf\u2b00-\u2bff\ufe0f]+\\s?')          # (vibemill's sentences carry them, these pages do not)
UMLAUT = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss'})
LEER = dict(alle={}, name={}, groesse={})
_lock = threading.RLock()
_antwort, _arbeit, _ergebnis, _liest, _faden, _wecker, _merk, _wunsch = {}, {}, {}, {}, {}, {}, {}, set()


class Spaeter(RuntimeError):
    """the machine is busy or off: the order waits for it"""


# ---------------------------------------------------------------- small things
def _zeit(s):
    """'2026-12-20 13:37', '2026-12-20T13:37:07+01:00' -> seconds; 0 when it says nothing"""
    try:
        return datetime.datetime.fromisoformat(str(s)).timestamp()
    except (ValueError, OverflowError):
        return 0


def _tag(t):
    """when, in the way the user would say it: 'heute 14:30', 'gestern 9:12', '11. Dez', '3. Nov 2025'"""
    d, h = datetime.datetime.fromtimestamp(t), datetime.datetime.now()
    tage = (h.date() - d.date()).days
    if tage in (0, 1):
        return '%s %d:%02d' % (('heute', 'gestern')[tage], d.hour, d.minute)
    return '%d. %s%s' % (d.day, MONATE[d.month - 1], '' if d.year == h.year else ' %d' % d.year)


def _mb(b):
    return '%.0f MB' % (b / 1e6) if b >= 9.95e6 else ('%.1f MB' % (b / 1e6)).replace('.', ',') if b >= 1e5 else '%d KB' % max(1, round(b / 1e3))


def _nn(f):
    return ('%02d ' % f['nr'] if f['nr'] is not None else '') + f['name']


def _lies():
    try:
        d = json.loads(MERK.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    return dict(stick=d.get('stick') or {}, auftraege=d.get('auftraege') or [], weg=d.get('weg') or {}, echt=d.get('echt') or {}, geladen=d.get('geladen') or {})


def _schreib(datei, d):
    with _lock:          # (two writers at once would take each other's half file)
        datei.parent.mkdir(parents=True, exist_ok=True)
        tmp = datei.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        os.replace(tmp, datei)


def _aendern(fn):
    """changes what is kept, in one go (the pages and the workers write it)"""
    with _lock:
        d = _lies()
        fn(d)
        d['weg'] = {p: t for p, t in d['weg'].items() if time.time() - t < 2 * 86400}
        _schreib(MERK, d)


def _nebenbei(was, alter, holen, sonst):
    """what the NAS reports: returned at once as last known, then looked up again in the background (the same walk can take 0.3 s, or 18 s when its disks sleep)"""
    with _lock:
        m = _merk.setdefault(was, dict(t=0, d=None, laeuft=False))
        if m['laeuft'] or time.time() - m['t'] < alter:
            return sonst if m['d'] is None else m['d']
        m['laeuft'] = True

    def los():
        try:
            m['d'] = holen(m['d'])
        except Exception as e:          # (the page goes on with what is known)
            print('dateien %s: %s: %s' % (was, type(e).__name__, str(e)[:200]), flush=True)
        finally:
            m.update(t=time.time(), laeuft=False)
    threading.Thread(target=los, name='dateien-' + was, daemon=True).start()
    return sonst if m['d'] is None else m['d']


# ---------------------------------------------------------------- the mill: asking vibemill
def _frag(art, weg, daten=None, zeit=15):
    """vibemill's answer; what it refuses comes back in its own words, 'not now' as Spaeter"""
    try:
        return V._call(art, weg, daten, timeout=zeit, tries=2 if art == 'GET' else 1)
    except ValueError as e:
        m = re.match(r'vibemill refused \((\d+)\): (.*)', str(e), re.S)
        text = BILDCHEN.sub('', m[2] if m else str(e)).strip(' –-')[:300]
        if m and m[1] in ('409', '503'):
            raise Spaeter(text) from e
        raise ValueError(text) from e
    except RuntimeError as e:
        raise Spaeter('Der Fräsdienst antwortet nicht') from e


def _frisch(weg, alter):
    """asked now, at most `alter` seconds old. (F._hol hands out its last answer while it asks anew: right for lists, not for a machine that moves)"""
    a = _antwort.get(weg)
    if not a or time.time() - a[0] >= alter:
        a = _antwort[weg] = (time.time(), _frag('GET', weg))
    return a[1]


def _liste(sofort=False):
    """vibemill's list of the card. For it vibemill reads the pieces' folders on the NAS, whose disks may sleep: once it is known, the last one is handed out while
    a new one is on its way (F._hol). sofort: the tab does not wait for the very first one either"""
    if sofort and (F._merk.get('/api/karte') or {}).get('d') is None:
        _nebenbei('karte', 20, lambda _: F._hol('/api/karte', 30), None)
        raise Spaeter('kommt gleich')
    return F._hol('/api/karte', 30)


def _vergiss():
    _antwort.clear()
    F._vergiss('/api/schlange', '/api/karte', '/api/status')


def _mappen():
    return {m.get('id'): m for m in F._leise('/api/mappen', 45, []) or []}


def _alle(k):
    """every file in vibemill's list of the card: (its piece or '', the file)"""
    for o in (k.get('ordner') or []) + [dict(dateien=k.get('lose') or [])]:
        for f in o.get('dateien') or []:
            yield (o.get('mappe') or {}).get('id') or '', f


def _auf_karte(pfad):
    """a path the way the card stores it: at most 65 characters, no dot at the end (longer names came back cut off).
    Two paths are the same file when this is the same"""
    return str(pfad)[:GRENZE].rstrip('.')


def _pfad(m, datei):
    """where a piece's job lies on the card (its folder: vibemill's hochladen.ordnername)"""
    name = str(m.get('name') or str(m.get('id') or '').rsplit('/', 1)[-1])
    return '%s/%s/%s' % (WURZEL, re.sub(r'[^A-Za-z0-9_-]', '_', name.translate(UMLAUT))[:60], datei)


def _warum_fraese(s, q):
    """'' when the card can be read and changed now, else why not"""
    v, l = s.get('verbindung') or {}, s.get('lauf') or {}
    if (s.get('ha') or {}).get('steckdose_an') is False:
        return 'Die Fräse ist aus'
    if v.get('auftrag_laeuft') or l.get('status') in LAEUFT:
        return 'Die Fräse arbeitet' + (' bis %s' % l['fertig_um'] if l.get('fertig_um') and l.get('status') == 'laeuft' else '')
    if v.get('geliehen') or q.get('stand') == 'laedt':          # (while it loads, vibemill has lent its one connection)
        return 'Die Fräse lädt gerade'
    if v.get('verbindung') != 'verbunden' or not v.get('frisch'):
        return 'Die Fräse antwortet nicht'
    if v.get('halt'):
        return 'Die Fräse meldet eine Störung'
    return 'Die Fräse ist beschäftigt' if v.get('belegt') or v.get('zustand') not in ('Bereit', None) else ''


def _fest_fraese(s, q, mappen):
    """{path on the card: why this file stays}: what runs, lies ready, comes next or is being loaded. vibemill itself refuses only the first two, and it
    compares whole names: a job whose name the card has cut it would let go"""
    out, l, k = {}, s.get('lauf') or {}, s.get('kette') or {}

    def halte(mid, datei, warum):
        if mid and datei:
            out.setdefault(_auf_karte(_pfad(mappen.get(mid) or dict(id=mid), datei)), warum)
    if l.get('status') in LAEUFT:
        halte(l.get('mappe'), l.get('datei'), 'Läuft gerade')
    elif l.get('status') == 'bereit':
        halte(l.get('mappe'), l.get('datei'), 'Liegt zum Start bereit')
    zuletzt = max((l.get('fortschritt') or {}).get('zeit') or 0, l.get('gestartet_um') or 0)
    if l.get('status') in LAEUFT + ('bereit',) or time.time() - zuletzt < 2 * 86400:          # (a piece left half done weeks ago has no "next")
        n = F.danach(mappen[l['mappe']], l, list(mappen.values())) if l.get('mappe') in mappen else None
        halte(n[0]['id'] if n else '', n[1].get('datei') if n else '', 'Kommt als Nächstes')
    kette = (k.get('dateien') or []) if k.get('aktiv') else []
    for d in kette[kette.index(k['glied']) if k.get('glied') in kette else 0:]:          # (jobs that start by themselves one after the other)
        halte(k.get('mappe'), d, 'Kommt als Nächstes')
    for e in q.get('eintraege') or []:
        if e.get('status') == 'laedt':
            out.setdefault(_auf_karte(e.get('karte')), 'Wird gerade geladen')
    return out


# ---------------------------------------------------------------- the mill: its card in groups
def _karte(k, q, s, mappen):
    """{piece: {path on the card: file}}. vibemill's list is as old as its last look at the card, and a mill at work is not looked at for days: what has gone since
    then is left out, what was loaded, was milled or runs now is added"""
    out, gelesen, d = {}, _zeit(k.get('zeit')), _lies()
    weg = d['weg']
    for mid, f in _alle(k):
        if weg.get(_auf_karte(f['pfad']), 0) <= gelesen:
            out.setdefault(mid, {})[_auf_karte(f['pfad'])] = f
    seit = {_auf_karte(e.get('karte')): [e.get('mappe') or '', e.get('datei'), e.get('karte'), e.get('bytes'), e.get('ende')] for e in q.get('eintraege') or [] if e.get('status') == 'fertig'}
    seit = {p: x for p, x in {**d['geladen'], **seit}.items() if _zeit(x[4]) > max(gelesen, weg.get(p, 0))}
    if seit != d['geladen']:          # (vibemill forgets an upload after a day)
        _aendern(lambda d: d.update(geladen=seit))
    for p, (mid, name, pfad, b, ende) in seit.items():
        out.setdefault(mid, {})[p] = dict(name=name, pfad=pfad, bytes=b, zeit=ende)
    da = {p for g in out.values() for p in g}
    for mid, m in mappen.items() if gelesen else ():          # (milled since: so it lay there, though nobody saw it come)
        for j in m.get('jobs') or []:
            n, t = str(j.get('datei') or ''), _zeit((j.get('gefraest') or {}).get('zeit'))
            p = _auf_karte(_pfad(m, n))
            if n.lower().endswith('.nc') and t > max(gelesen, weg.get(p, 0)) and p not in da and _auf_karte(_pfad(m, n[:-3] + '_gedreht.nc')) not in da:
                out.setdefault(mid, {})[p] = dict(name=n, pfad=_pfad(m, n), bytes=None, zeit='')
    l = s.get('lauf') or {}
    if l.get('status') in LAEUFT and l.get('mappe') and l.get('datei'):
        p = _pfad(mappen.get(l['mappe']) or dict(id=l['mappe']), l['datei'])
        out.setdefault(l['mappe'], {}).setdefault(_auf_karte(p), dict(name=l['datei'], pfad=p, bytes=None, zeit=''))
    return out


def _titel(mid, m):
    """a piece's name; vibemill calls three of them just 'Katzenkopf', then the part tells them apart"""
    t, teil = str(m.get('titel') or m.get('name') or mid.rsplit('/', 1)[-1].replace('_', ' ')), str(m.get('werkstueck') or '')
    return t + ' – ' + teil if teil and t == str(m.get('projekt') or '') and teil.lower() not in t.lower() else t


def _jobs(m, dateien, lauf):
    """(all jobs, {path on the card: (job, as the pages show it, a turned copy)}, is the piece done). Done: its last job is (that one cuts it free), or the user put it away. What counts as milled, also after a new
    version came in, is werkstatt_reihe's word here too"""
    bits, auf, lage = {b.get('t'): b for b in m.get('bits') or []}, {}, F.R.lage(m, lauf)
    alle = [(j, F._job(j, m, bits, lauf, lage)) for j in m.get('jobs') or []]
    nc = [(j, x) for j, x in alle if str(j.get('datei') or '').lower().endswith('.nc')]
    zu = bool(m.get('archiviert')) or bool(nc) and nc[-1][1]['z'] == 'fertig' and not lage['frage']
    for j, x in nc:
        for name, kopie in ((j['datei'], False), (j['datei'][:-3] + '_gedreht.nc', True)):          # (vibemill's own copy, turned the way the board lies)
            auf.setdefault(_auf_karte(_pfad(m, name)), (j, x, kopie))
    return alle, auf, zu


def _stueck(mid, m, dateien, lauf, fest, wartet, geht):
    """one piece with its files on the card"""
    alle, auf, zu = _jobs(m, dateien, lauf)
    gelaufen, liste = any(j.get('gefraest') for j, _ in alle), []          # (pieces from before vibemill kept a record have none at all)
    for p, f in dateien.items():
        j, x, kopie = auf.get(p) or (None, None, False)
        warum = fest.get(p, '')
        d = dict(id=p, t=_zeit(f.get('zeit')), bytes=f.get('bytes') or 0, fest='Wird gelöscht' if p in geht else warum, wartet=p in wartet)
        if not j:          # (left over from an earlier version of the piece)
            liste.append(dict(d, nr=None, name=F.jobname(f.get('name'), m.get('werkstueck'), m.get('projekt')), roh=str(f.get('name')), z='rest', text='Alte Fassung', alt=False, server=False, kann=0 if warum or not zu else 1, min=0, datei=''))
            continue
        z = 'laeuft' if warum == 'Läuft gerade' else x['z'] if x['z'] in ('fertig', 'schlecht') else 'ueber' if zu or x.get('aus') else 'offen'
        text = {'laeuft': 'Läuft' + (' bis %s' % lauf['fertig_um'] if lauf.get('fertig_um') else ''), 'fertig': 'Fertig ' + _tag(_zeit((j.get('gefraest') or {}).get('zeit'))), 'schlecht': 'Misslungen',
                'ueber': 'Ausgelassen' if gelaufen else '', 'offen': 'Angefangen ' + _tag(_zeit(f['zuletzt'])) if f.get('gestartet') and f.get('zuletzt') else 'Noch nicht gefräst'}[z]
        liste.append(dict(d, nr=x['nr'], name=x['name'] + (' (gedreht)' if kopie else ''), roh=j['datei'][:-3] + '_gedreht.nc' if kopie else j['datei'], z=z, text=text, alt=bool(f.get('alt')) and not kopie, server=True,
                          kann=0 if warum or not zu else 2, min=x['min'], datei=j['datei']))
    liste.sort(key=lambda f: (f['nr'] is None, f['nr'] or 0, f['roh']))
    offen = sum(1 for _, x in alle if x['z'] != 'fertig' and not x.get('aus'))
    wann = max((_zeit((j.get('gefraest') or {}).get('zeit')) for j, x in alle if x['z'] == 'fertig'), default=0)
    laeuft = next((f['text'] for f in liste if f['z'] == 'laeuft'), '')
    text = laeuft or (('Fertig ' + _tag(wann) if wann else 'Weggelegt') if zu else 'Liegt bereit' if any(f['fest'] == 'Liegt zum Start bereit' for f in liste) else '%d von %d offen' % (offen, len(alle)) if offen < len(alle) else 'Noch nichts gefräst')
    bild = '' if mid.startswith('hand/') else F.endbild(m)[0] or ''          # (the photo corner: never a picture on this page)
    return dict(id=mid, projekt=m.get('projekt') or '', titel=_titel(mid, m), z='laeuft' if laeuft else 'fertig' if zu else 'bereit', text=text, bild=bild, v=F.bildstand(m), dateien=liste)


def _ohne(dateien):
    return dict(id='ohne', titel='Ohne Projekt', z='unbekannt', text='', bild='', v=0, dateien=sorted(dateien, key=lambda f: -f['t']))


def _fraese(sofort=False):
    if not V.VIBEMILL:
        return dict(da=False, grund='einrichten')
    try:
        s, q, k = _frisch('/api/status', 3), _frisch('/api/schlange', 3), _liste(sofort)
    except (ValueError, RuntimeError):
        return dict(da=False, grund='Der Fräsdienst antwortet nicht')
    mappen, gruppen = _mappen(), []
    lauf, fest, geht = s.get('lauf') or {}, _fest_fraese(s, q, mappen), _was_weg('fraese')
    wartet = {_auf_karte(e.get('karte')) for e in q.get('eintraege') or [] if e.get('status') != 'fertig'}
    for mid, dateien in _karte(k, q, s, mappen).items():
        if mid:
            gruppen.append(_stueck(mid, mappen.get(mid) or dict(id=mid), dateien, lauf, fest, wartet, geht))
        else:          # (no piece of vibemill's: old single files, folders made by hand)
            gruppen.append(_ohne([dict(id=p, nr=None, name=F.jobname(f.get('name')), roh=str(f.get('pfad'))[len(WURZEL) + 1:], bytes=f.get('bytes') or 0, t=_zeit(f.get('zeit')), z='unbekannt', kann=0, min=0, datei='',
                                       text='Zuletzt gefräst ' + _tag(_zeit(f['zuletzt'])) if f.get('zuletzt') else 'Unbekannt', fest='Wird gelöscht' if p in geht else fest.get(p, ''), alt=False, wartet=False, server=False)
                                  for p, f in dateien.items()]))
    warum = _warum_fraese(s, q)
    return dict(da=True, gruppen=gruppen, gelesen=_zeit(k.get('zeit')) or None, warum=warum, aus=warum == 'Die Fräse ist aus', strom='fraese', unterwegs=_schlange(q, mappen),
                pfade={_auf_karte(f['pfad']): f['pfad'] for _, f in _alle(k)})


def _pause():
    """what is held back because the user wants the mill (werkstatt_vorfahrt): it waits like the rest, nothing is stuck"""
    import werkstatt_vorfahrt as VF
    try:
        return VF.pause() or dict(ids=[], text='')
    except (ValueError, RuntimeError, OSError):
        return dict(ids=[], text='')


def _schlange(q, mappen):
    """what vibemill still has to load, by piece"""
    offen = [e for e in q.get('eintraege') or [] if e.get('status') != 'fertig']
    if not offen:
        return None
    pause = _pause()
    offen = [dict(e, status='wartet', pause=True) if e['status'] == 'angehalten' and e.get('id') in pause['ids'] else e for e in offen]
    laedt = next((e for e in offen if e['status'] == 'laedt'), None)
    f, st, je = (laedt or {}).get('fortschritt') or {}, q.get('stand'), {}
    for e in offen:
        m = mappen.get(e.get('mappe')) or {}
        nr = next((j.get('nr') for j in m.get('jobs') or [] if j.get('datei') == e.get('datei')), None)
        text = {'laedt': 'Lädt', 'angehalten': 'Angehalten', 'fehler': BILDCHEN.sub('', str(e.get('meldung') or 'Ging nicht'))[:160]}.get(e['status'], '')
        g = je.setdefault(e.get('mappe'), dict(id=e.get('mappe'), titel=e.get('titel') or m.get('titel') or '', dateien=[]))
        g['dateien'].append(dict(id=e.get('id'), nr=nr, name=F.jobname(e.get('datei'), m.get('werkstueck'), m.get('projekt')), bytes=e.get('bytes') or 0, z=e['status'], erst=bool(e.get('jetzt')), text=text))
    text = {'laedt': 'Lädt', 'pause': pause['text'] or 'Angehalten bis %s' % (str(q.get('pause_bis') or '')[11:16] or 'heute Nacht'), 'wartet_freigabe': 'Ab %d Uhr' % (q.get('nacht') or [23])[0], 'wartet_fraese': 'Sobald die Fräse steht', 'gleich': 'Gleich'}
    gruppen = sorted(je.values(), key=lambda g: min({'laedt': 0, 'fehler': 1, 'angehalten': 1}.get(f['z'], 2) for f in g['dateien']))          # (what loads or got stuck stands on top)
    return dict(n=len(offen), bytes=sum(e.get('bytes') or 0 for e in offen), min=round(sum(e.get('minuten') or 0 for e in offen)), prozent=(round(100 * f['anteil']) if f.get('anteil') is not None else 0) if laedt else None,
                rest=round(f['rest_s'] / 60) if f.get('rest_s') is not None else None, gruppen=gruppen, text=text.get(st, ''), knopf='halt' if laedt else 'jetzt' if st in ('wartet_freigabe', 'pause') else 'nachts' if q.get('freigabe') else '')


# ---------------------------------------------------------------- on its way there, file by file
DA_LANG = 3600          # (s) how long one that has arrived stays in the list while others are still on their way
DA_KURZ = 40          # (s) ... and once everything is there: long enough to see the tick, then nothing is on its way any more


def hochladen(maschine):
    """-> {dateien, spaeter, text}, in the order they go: what has arrived in the last hour, what loads now, what
    got stuck, what comes after it; what waits for the night only as a number. None when none of that is there. A file: {id, gruppe, datei, titel, nr, name, bytes, z, prozent, rest (s), t, text},
    z: da, laedt, fehler, angehalten, wartet"""
    try:
        l, spaeter, text = _hoch_fraese() if maschine == 'fraese' else _hoch_drucker()
    except (ValueError, RuntimeError, OSError):
        return None
    l = _runde(l)
    if l and all(x['z'] == 'da' for x in l) and time.time() - max(x['t'] for x in l) > DA_KURZ:
        return None
    rang = {'da': 0, 'laedt': 1, 'fehler': 2, 'angehalten': 2}
    return dict(dateien=sorted(l, key=lambda x: (rang.get(x['z'], 3), x['t'])), spaeter=spaeter, text=text) if l else None


def _runde(l):
    """only what belongs together: the orders that still have something on its way (else the one that arrived last), and every file of theirs once. This avoids wrong counts caused by files of the order before it, and by the same file in two versions"""
    offen = {x['gruppe'] for x in l if x['z'] != 'da'} or {x['gruppe'] for x in l if x['t'] == max(y['t'] for y in l)}
    je = {}
    for x in l:
        k = (x['gruppe'], x['datei'] or x['name'])
        if x['gruppe'] in offen and (k not in je or je[k]['z'] == 'da'):          # (a newer one on its way replaces the one that is there)
            je[k] = x
    return list(je.values())


def laedt(maschine):
    """the same for the machine's own page: only while there is something to watch. What has all arrived stands under the machine's files"""
    x = hochladen(maschine)
    return None if x and all(f['z'] == 'da' for f in x['dateien']) and time.time() - max(f['t'] for f in x['dateien']) > DA_KURZ else x


def _hoch_fraese():
    if not V.VIBEMILL:
        return [], None, ''
    q, mappen, l, nachts = _frisch('/api/schlange', 3), _mappen(), [], dict(n=0, bytes=0, min=0, ab=0)
    pause = _pause()
    for e in q.get('eintraege') or []:
        z, t, f, m = e.get('status'), _zeit(e.get('ende')), e.get('fortschritt') or {}, mappen.get(e.get('mappe')) or {}
        z = 'wartet' if z == 'angehalten' and e.get('id') in pause['ids'] else z
        if z == 'fertig' and time.time() - t > DA_LANG:
            continue
        if z == 'wartet' and not e.get('jetzt') and not q.get('freigabe'):
            nachts.update(n=nachts['n'] + 1, bytes=nachts['bytes'] + (e.get('bytes') or 0), min=nachts['min'] + (e.get('minuten') or 0))
            continue
        l.append(dict(id=str(e.get('id')), gruppe=e.get('mappe') or '', datei=e.get('datei') or '', titel=e.get('titel') or _titel(str(e.get('mappe')), m), nr=next((j.get('nr') for j in m.get('jobs') or [] if j.get('datei') == e.get('datei')), None),
                      name=F.jobname(e.get('datei'), m.get('werkstueck'), m.get('projekt')), bytes=e.get('bytes') or 0, z='da' if z == 'fertig' else z, t=round(t) if z == 'fertig' else 0,
                      prozent=round(100 * (f.get('anteil') or 0)) if z == 'laedt' else None, rest=round(f['rest_s']) if z == 'laedt' and f.get('rest_s') else None,
                      text=BILDCHEN.sub('', str(e.get('meldung') or 'Ging nicht'))[:160] if z == 'fehler' else 'Angehalten' if z == 'angehalten' else ''))
    st = q.get('stand')
    nachts.update(min=round(nachts['min']), ab=(q.get('nacht') or [23])[0])
    return l, nachts if nachts['n'] else None, 'Sobald die Fräse steht' if st == 'wartet_fraese' else pause['text'] or 'Angehalten bis %s' % (str(q.get('pause_bis') or '')[11:16] or 'heute Nacht') if st == 'pause' else ''


def _hoch_drucker():
    n, l, stick = _netz(), [], _lies()['stick']
    da = {f.get('name') for f in stick.get('liste') or []}
    for e in n.schlange() if n else []:
        if e['z'] == 'da' and (time.time() - (e.get('ende') or 0) > DA_LANG or (stick.get('t') or 0) > (e.get('ende') or 0) and e['name'] not in da):          # (deleted again in the meantime: it is not there)
            continue
        nr, name, _, _ = _druckname(e['name'], e.get('projekt') or '')
        l.append(dict(id=e['id'], gruppe=e.get('projekt') or '', datei='', titel=e.get('projekt') or '', nr=nr, name=name, bytes=0, z='wartet' if e['z'] == 'code' else e['z'], t=round(e.get('ende') or 0) if e['z'] == 'da' else 0,
                      prozent=e.get('prozent') or 0 if e['z'] == 'laedt' else None, rest=None, text='' if e['z'] in ('laedt', 'da') else e.get('text') or ''))
    return l, None, ''


# ---------------------------------------------------------------- the print files on the server
def _stamm(name):
    return re.sub(r'(?:\.gcode)?(?:\.3mf)?$', '', re.sub(r'\.3mf$', '', str(name or '').strip(), flags=re.I), flags=re.I).strip()


def _schlicht(name):
    """a print file's name as a key: the printer's log, the stick and the server write the same one a little differently"""
    return re.sub(r'[\W_]+', '', _stamm(name).casefold())


def _index():
    """every print file on the server, by name and by size, with what it says about itself: {'alle': {path: file}, 'name': {key: [file]}, 'groesse': {bytes: [file]}}"""
    if 'index' not in _merk:
        try:
            _merk['index'] = dict(t=0, d=_ordnen(json.loads(DRUCKE.read_text(encoding='utf-8'))), laeuft=False)
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass
    return _nebenbei('index', 20 if _wunsch else 300, _durchsehen, LEER)


def nachsehen(name):
    """somebody asks for a print file nobody knows: it may have come a moment ago, so the folders are looked through now and not in five minutes. For one name at most every two minutes"""
    if time.time() - _gefragt.get(name, 0) < 120:
        return
    if len(_gefragt) > 200:
        _gefragt.clear()
    _gefragt[name] = time.time()
    with _lock:
        if 'index' in _merk and not _merk['index']['laeuft']:
            _merk['index']['t'] = 0
    _index()


_gefragt = {}


def _ordnen(alle):
    m = dict(alle=alle, name={}, groesse={})
    for f in alle.values():
        m['name'].setdefault(f['key'], []).append(f)
        m['groesse'].setdefault(f['bytes'], []).append(f)
    return m


FORM = re.compile(r'\.(?:stl|3mf|step|stp)$', re.I)
_formen = {}          # {name of a shape: {projects in whose folder it lies}}


def _formname(n):
    return re.sub(r'[\W_]+', '', re.sub(r'(?:\.(?:stl|3mf|step|stp|gcode))+$', '', str(n or '').strip(), flags=re.I).casefold())


def nach_form(roh):
    """the project whose shapes a print is named after ("02_deckel_print.stl + 03_ring_print.stl": Bambu Studio names everything that way unless told otherwise), '' when they lie in no project, or not all in the same one"""
    l = [_formen.get(_formname(n)) or set() for n in str(roh or '').split(' + ') if FORM.search(n.strip()) and '...' not in n]
    p = set.intersection(*l) if l else set()
    return next(iter(p)) if len(p) == 1 else ''


def _durchsehen(alt):
    """looks through the user's project folders, what was cut anew out of the history, and the print archive (never into a folder hand/). What was read of a file is kept until it changes. The print archive must be included, otherwise such a print has no picture and no name"""
    alt, alle, formen = (alt or LEER)['alle'], {}, {}
    for wurzel in ('Projects', OHNE, VERLAUF):
        for d, ordner, dateien in os.walk(V.NAS / wurzel):
            ordner[:] = [o for o in ordner if o not in ('hand', 'node_modules', '__pycache__', '_papierkorb') and not o.startswith('.')]
            for n in dateien:
                if wurzel == 'Projects' and FORM.search(n) and not n.lower().endswith('.gcode.3mf'):          # (the shapes the prints of the first months were named after)
                    rel = os.path.relpath(os.path.join(d, n), V.NAS / wurzel).replace(os.sep, '/')
                    formen.setdefault(_formname(n), set()).add(ABLAGE.geraet(*(rel.split('/', 1) + [''])[:2]))
                if n.lower().endswith('.gcode.3mf'):
                    try:
                        s = os.stat(os.path.join(d, n))
                    except OSError:
                        continue
                    rel = os.path.relpath(os.path.join(d, n), V.NAS).replace(os.sep, '/')
                    p = rel.split('/')[len(wurzel.split('/'))] if wurzel != VERLAUF else ''
                    p = ABLAGE.geraet(p, rel.split('/', 2)[-1]) if wurzel == 'Projects' else p
                    name = n if p else re.sub(r'^\d{8}', '', n)          # (the archive writes the day in front)
                    f = dict(d=rel, name=name, key=_schlicht(name), bytes=s.st_size, t=int(s.st_mtime), ordner=p)
                    alle[rel] = alt[rel] if rel in alt and (alt[rel]['bytes'], alt[rel]['t']) == (f['bytes'], f['t']) else f
                    alle[rel]['ordner'] = p          # (whose it is may change without the file)
    if not alle:
        raise OSError('keine Druckdateien gefunden')          # (the NAS is not there: what is known stays)
    for f in alle.values():
        if 'c' not in f:
            f['c'] = _inhalt(f)
    for f in [alle[d] for d in list(_wunsch) if d in alle and 'i' not in alle[d]][:80]:
        f['i'] = _info(f)
    _wunsch.clear()
    _formen.clear()
    _formen.update(formen)
    _schreib(DRUCKE, alle)
    return _ordnen(alle)


def _inhalt(f):
    """the same print under another name: the checksum of its paths, out of the file's own table of contents (a millisecond). '' when it has none"""
    try:
        with zipfile.ZipFile(V.NAS / f['d']) as z:
            return '|'.join(sorted('%08x%x' % (i.CRC, i.file_size) for i in z.infolist() if i.filename.endswith('.gcode')))
    except (OSError, ValueError, zipfile.BadZipFile):
        return ''


def _info(f):
    """what a print file says about itself: plate, minutes, grams, filament, and the revision vibeFab cut it from"""
    i = dict(platte=1, min=0, g=0, stoff='', rev=0)
    try:
        with zipfile.ZipFile(V.NAS / f['d']) as z:
            x = z.read('Metadata/slice_info.config').decode('utf-8', 'replace')
        w = lambda k: next(iter(re.findall(r'key="%s" value="([\d.]+)"' % k, x)), 0)
        i.update(platte=int(float(w('index') or 1)), min=round(float(w('prediction')) / 60), g=round(float(w('weight'))), stoff=' + '.join(dict.fromkeys(re.findall(r'<filament [^>]*?\btype="([^"<]{1,20})"', x))))
        if ABLAGE.ist_platte(f['d']):
            i['rev'] = int(json.loads((V.NAS / (f['d'] + '.json')).read_text(encoding='utf-8')).get('revision') or 0)
    except (OSError, KeyError, ValueError, TypeError, AttributeError, zipfile.BadZipFile):
        pass
    return i


def _gelesen(f):
    """what is known of a file; if it was never read, it is with the next look through the folders"""
    if f and 'i' not in f:
        _wunsch.add(f['d'])
    return (f or {}).get('i') or {}


def _projekte():
    """{folder below Projects: {name, pid, rev}} of vibeFab's own projects"""
    m = _merk.get('projekte')
    if not m or time.time() - m[0] > 60:
        import projects as P
        with P.database() as db:
            m = _merk['projekte'] = (time.time(), {V.project_name(db, p['id']): dict(name=p['name'], pid=p['id'], rev=p.get('revision') or 0) for p in P.projects(db)})
    return m[1]


def _protokoll():
    """the printer's log on the server -> ({name: [(begun, over, finished)]}, the name that prints now or '')"""
    return _nebenbei('protokoll', 20, _lies_protokoll, ({}, ''))


rohnamen = {}          # {key: the name as the printer has it}, filled with the log


def _lies_protokoll(_):
    zeilen, aus, jetzt = [], {}, None
    for z in (V.NAS / VERLAUF / '.bambu-history' / 'beobachtung.jsonl').read_text(encoding='utf-8', errors='replace').splitlines():
        try:
            x = json.loads(z)
            zeilen.append((float(x['t']), str(x.get('s') or ''), _schlicht(x.get('n'))))
            rohnamen.setdefault(zeilen[-1][2], str(x.get('n') or ''))
        except (ValueError, KeyError, TypeError):          # (the line being written right now)
            continue
    for t, s, n in sorted(zeilen):
        if jetzt and (s in ('FINISH', 'FAILED') or (s == 'RUNNING' and n and n != jetzt[0]) or (s == 'IDLE' and not n)):
            aus.setdefault(jetzt[0], []).append((jetzt[1], t, s == 'FINISH'))
            jetzt = None
        if s == 'RUNNING' and n and not jetzt:
            jetzt = (n, t)
    return aus, jetzt[0] if jetzt and time.time() - jetzt[1] < 3 * 86400 else ''


# ---------------------------------------------------------------- the printer: its stick in groups
REGEL = re.compile(r'(\d\d)-([A-Za-z0-9]+)-([A-Za-z0-9]+)(?:-([A-Za-z0-9-]+?))?(?:_(.+))?')          # (the rule for names: NN-Teil-MAT[-Zusatz]_Projekt)
REGEL_MAT = re.compile(r'(\d\d)-([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*?)-((?:PLA|PETG|PCTG|PET|TPU|ABS|ASA|PA\d*|PC|PVA|EPOXID)(?:CF|GF)?)(?:-([A-Za-z0-9-]+?))?(?:_(.+))?')          # (a part of two words: "03-Mutter-Scheibe-PETG" was a nut made of "Scheibe")
TECHNIK = re.compile(r'(?:PLA|PETG|TPU|ABS|ASA|PA|PC)\d*(?:-?CF|-?GF)?(?:[-+][\wäöüß+]+)*|X2D(?:[-+]\w+)*|A1|links|rechts|\d-?Duesen|0\.\d+(?:mm)?|\d+h\d*(?:min)?|\d+min|print', re.I)


def _druckname(roh, projekt=''):
    """(number, name, material, project's short name) out of a print file's name: '03-Felge-PETGCF-x4_Wagen' -> 3, 'Felge, 4 Stück', 'PETG-CF', 'Wagen'"""
    n, um = _stamm(roh), WORTE.umlaute
    m = REGEL_MAT.fullmatch(n) or REGEL.fullmatch(n)
    if m:
        zusatz = re.sub(r'^x(\d+)$', r'\1 Stück', re.sub(r'^(\d+)v(\d+)$', r'Platte \1 von \2', m[4] or ''))
        return int(m[1]), um(re.sub(r'(?<=[a-z])(?=[A-Z])|-', ' ', m[2])) + (', ' + zusatz if zusatz else ''), re.sub(r'(?<=[A-Z\d])(CF|GF)$', r'-\1', m[3]), m[5] or ''
    fort = {_schlicht(w) for w in re.split(r'[\s_-]+', projekt)} - {''}
    w = [x for t in re.split(r'_+', n) if t and not TECHNIK.fullmatch(t) for x in re.split(r'-+', t) if x]
    s = um(' '.join([x for x in w if _schlicht(x) not in fort] or w or [n]))
    return None, s[:1].upper() + s[1:], '', ''


def _marke(f):
    return '%s|%d|%d' % (f['pfad'], f['groesse'], f['t'])


def _vorlage(f, ix, echt):
    """(the same file on the server or None, a newer one of its name or None, one that only looks alike or None). The same: name and size, or proven by its content
    (_vergleichen); one that looks alike says where a file belongs, never that it is safe on the server"""
    k, g = _schlicht(f['name']), f.get('groesse') or 0
    gleich = ix['groesse'].get(g, [])
    selb = max((x for x in gleich if x['key'] == k), key=lambda x: (bool(x['ordner']), x['t']), default=None) or ix['alle'].get(echt.get(_marke(f)) or '')
    neu = max((x for x in ix['name'].get(k, []) if x['ordner']), key=lambda x: x['t'], default=None)
    return selb, neu if neu and neu['bytes'] != g and neu['t'] > (f.get('t') or 0) + 120 else None, max((x for x in gleich if x['ordner'] and g > 50_000), key=lambda x: x['t'], default=None)


def _summe(pfad):
    h = hashlib.sha256()
    with open(pfad, 'rb') as f:
        while b := f.read(1 << 20):
            h.update(b)
    return h.digest()


def _vergleichen(liste, hoechstens=8):
    """files that may lie on the server under another name (some were renamed on the way). Equal byte counts prove nothing: in a check, 19 of 48 sizes shared by several names belonged to different files, versions of the same part. So each is fetched once and compared; not while the printer reads its job from the stick"""
    N, ix, alt, echt, n = _netz(), _index(), _lies()['echt'], {}, 0
    for f in liste:
        k, kand = _marke(f), sorted(ix['groesse'].get(f['groesse'], []), key=lambda x: not x['ordner'])
        if k in alt:
            echt[k] = alt[k]
        elif kand and not any(x['key'] == _schlicht(f['name']) for x in kand) and f['groesse'] < 60e6 and n < hoechstens and N.lage().get('z') not in ('druckt', 'pause'):
            n, da = n + 1, MERK.with_name('x2d_vergleich.tmp')
            try:
                h = _summe(N.holen(f['pfad'], da))
                echt[k] = next((x['d'] for x in kand if _summe(V.NAS / x['d']) == h), '')
            except (OSError, EOFError, RuntimeError, LookupError, ValueError) as e:          # (at the next look)
                print('dateien drucker: %s nicht verglichen: %s' % (f['name'], str(e)[:120]), flush=True)
            finally:
                da.unlink(missing_ok=True)
    if echt != alt:
        _aendern(lambda d: d.update(echt=echt))


def _netz():
    """the printer's own line; None where it is not built in"""
    try:
        import werkstatt_x2d_netz
        return werkstatt_x2d_netz
    except ImportError:
        return None


def _zustand():
    """the printer as the other pages see it: its own line first, else Home Assistant; None when neither says anything"""
    try:
        import werkstatt_meldungen
        return werkstatt_meldungen.drucker()
    except (ImportError, AttributeError):
        import werkstatt_geraete
        return werkstatt_geraete.drucker_stand()


def _druckt(p, protokoll):
    """the name that prints now"""
    return _schlicht(p.get('name')) if p and p.get('z') in ('druckt', 'pause') else '' if p else protokoll


def _drucker():
    N = _netz()
    netz = {k: v for k, v in N.kurz().items() if k in ('fehlt', 'falsch', 'grund')} if N else {}
    if netz.get('fehlt', 'adresse') == 'adresse':
        return dict(da=False, grund='einrichten')
    d, p, l, ix = _lies(), _zustand(), N.lage(), _index()
    stick, strom, sieht = d['stick'], (p or {}).get('strom') or {}, _merk.get('index') or {}
    warum = '' if l.get('an') else 'Der Drucker will seinen Code' if netz['fehlt'] == 'code' else 'Ein anderes Gerät antwortet' if l.get('grund') == 'fremd' else 'Der Drucker antwortet nicht' if strom.get('an') else 'Der Drucker ist aus'
    kopf = dict(warum=warum, aus=warum == 'Der Drucker ist aus', netz=netz, strom=strom.get('id') if strom and not strom.get('an') and not strom.get('weg') else None, unterwegs=_wege(N))
    if stick.get('t') is None:          # (never seen yet)
        return dict(kopf, da=False, grund=warum, sucht=not warum)
    if not ix['alle']:          # (without the server's folders nothing can be said about the files)
        return dict(kopf, da=False, grund='' if sieht.get('laeuft') or not sieht.get('t') else 'Der Server findet seine Ablage nicht', sucht=True)
    projekte, (runs, protokoll), geht, zeilen, je = _projekte(), _protokoll(), _was_weg('drucker'), [], {}
    druckt, ordner_alle = _druckt(p, protokoll), {x['ordner'] for x in ix['alle'].values() if x['ordner']} | set(projekte)
    import werkstatt_x2d as X
    kurzform = {_schlicht(X._kurz(o, 12)): o for o in ordner_alle}          # ('Wagen' at the end of a name: the short form of the project)
    for f in stick.get('liste') or []:
        selb, neu, wie = _vorlage(f, ix, d['echt'])
        ordner, kurz = (selb or {}).get('ordner') or (neu or wie or {}).get('ordner') or '', _druckname(f['name'])[3]
        if ordner and kurz:
            kurzform[_schlicht(kurz)] = ordner
        zeilen.append((f, selb, neu, wie, ordner, kurz))
    for f, selb, neu, wie, ordner, kurz in zeilen:
        k, t = _schlicht(f['name']), f.get('t') or 0
        ordner = ordner or kurzform.get(_schlicht(kurz), '') or max((o for o in ordner_alle if len(_schlicht(o)) > 4 and k.startswith(_schlicht(o))), key=len, default='')
        pro = projekte.get(ordner) or {}
        titel = pro.get('name') or ordner.replace('_', ' ') or kurz.replace('_', ' ')
        mein = [r for r in runs.get(k, []) if r[0] > t - 300]          # (a print of this name from before the file came was another file)
        fertig, q, i = [r for r in mein if r[2]], selb or neu or wie, _gelesen(selb)
        z = 'laeuft' if druckt and k == druckt else 'fertig' if fertig else 'schlecht' if mein else 'offen'
        nr, name, stoff, _ = _druckname(f['name'], titel)
        text = {'laeuft': 'Druckt', 'fertig': 'Gedruckt %s%s' % (_tag(fertig[-1][1]), ', %d mal' % len(fertig) if len(fertig) > 1 else '') if fertig else '', 'schlecht': 'Abgebrochen ' + _tag(mein[-1][1]) if mein else '', 'offen': 'Noch nicht gedruckt'}[z]
        je.setdefault(ordner or titel or 'ohne', dict(titel=titel, pid=pro.get('pid'), dateien=[]))['dateien'].append(dict(
            id=f['pfad'], nr=nr, name=name, roh=_stamm(f['name']), bytes=f.get('groesse') or 0, t=t, z=z, text=text, fest='Wird gelöscht' if f['pfad'] in geht else 'Druckt gerade' if z == 'laeuft' else '',
            alt=bool(neu), neu=neu['d'] if neu else '', hier=selb['d'] if selb else '', modell=bool(i.get('rev') and not neu and i['rev'] < pro.get('rev', 0)), wartet=False, server=bool(selb), kann=0 if z != 'fertig' else 2 if selb or neu else 1,
            min=i.get('min') or 0, g=i.get('g') or 0, stoff=i.get('stoff') or stoff, bild=q['d'] if q else '', v=q['t'] if q else 0, platte=q['d'].rsplit('/', 1)[-1] if (selb or neu) and pro and ABLAGE.ist_platte(q['d']) else ''))
    gruppen = []
    for i, g in je.items():
        l = sorted(g['dateien'], key=lambda f: (f['nr'] is None, f['nr'] or 0, -f['t']))
        if i == 'ohne':
            gruppen.append(_ohne(l))
            continue
        offen, b = sum(f['z'] != 'fertig' for f in l), next((f for f in sorted(l, key=lambda f: -f['t']) if f['bild']), {})
        laeuft = any(f['z'] == 'laeuft' for f in l)
        gruppen.append(dict(id=i, titel=g['titel'], pid=g['pid'], z='laeuft' if laeuft else 'bereit' if offen else 'fertig', bild=b.get('bild') or '', v=b.get('v') or 0, dateien=l,
                            text='Druckt' if laeuft else l[0]['text'] if len(l) == 1 else 'Alles gedruckt' if not offen else 'Noch nichts gedruckt' if offen == len(l) else '%d von %d offen' % (offen, len(l))))
    return dict(kopf, da=True, gruppen=gruppen, gelesen=stick['t'], pfade={})


def _wege(N):
    """what werkstatt_x2d_netz still has to load, by project"""
    offen, je = [e for e in N.schlange() if e['z'] != 'da'], {}
    if not offen:
        return None
    for e in offen:
        nr, name, _, _ = _druckname(e['name'], e.get('projekt') or '')
        g = je.setdefault(e.get('projekt') or '', dict(id=e.get('projekt') or 'ohne', titel=e.get('projekt') or 'Ohne Projekt', dateien=[]))
        g['dateien'].append(dict(id=e['id'], nr=nr, name=name, bytes=0, z='wartet' if e['z'] == 'code' else e['z'], erst=False, text=e.get('text') or '' if e['z'] in ('fehler', 'code') else 'Lädt' if e['z'] == 'laedt' else ''))
    laedt = next((e for e in offen if e['z'] == 'laedt'), None)
    text = 'Lädt' if laedt else 'Der Drucker will seinen Code' if any(e['z'] == 'code' for e in offen) else 'Ging nicht' if all(e['z'] == 'fehler' for e in offen) else 'Gleich' if N.lage().get('an') else 'Sobald der Drucker an ist'
    return dict(n=len(offen), bytes=0, min=0, prozent=laedt.get('prozent') or 0 if laedt else None, rest=None, gruppen=list(je.values()), knopf='', text=text)


# ---------------------------------------------------------------- looking at the machine again
def _schau(maschine):
    """in the background: the card takes the mill half a minute, the printer a few seconds"""
    with _lock:
        if _liest.get(maschine):
            return
        _liest[maschine] = time.time()

    def los():
        try:
            _lies_neu(maschine, True)
        except Exception as e:
            print('dateien %s: %s: %s' % (maschine, type(e).__name__, str(e)[:200]), flush=True)
        finally:
            _liest.pop(maschine, None)
    threading.Thread(target=los, name='dateien-lesen', daemon=True).start()


def _lies_neu(maschine, vergleichen=False):
    if maschine == 'fraese':
        a = _frag('GET', '/api/karte?neu=1', zeit=150)
        if a.get('warum'):
            raise Spaeter(str(a['warum'])[:200])
        F._merk.setdefault('/api/karte', dict(laeuft=False)).update(t=time.time(), d=a)
        return a
    _merk['blick'] = time.time()
    liste = [dict(name=str(f['name']), pfad=str(f['pfad']), groesse=int(f.get('groesse') or 0), t=int(f.get('t') or 0), unsere=bool(f.get('unsere'))) for f in _netz().liste() if re.search(r'\.(?:3mf|gcode)$', str(f.get('name')), re.I)]
    _aendern(lambda d: d.update(stick=dict(t=round(time.time()), liste=liste)))          # (the page has the list already while the rest is compared)
    if vergleichen:
        _vergleichen(liste)
    return liste


# ---------------------------------------------------------------- what the page reads
def _da(maschine, sofort=False):
    if maschine not in ('fraese', 'drucker'):
        raise ValueError('Diese Maschine gibt es hier nicht.')
    return _fraese(sofort) if maschine == 'fraese' else _drucker()


def _faellig(maschine, b, auf):
    """is it time to look at the machine again? The mill only when the page is opened and it stands still (as vibemill's own page does it), the printer now and then while somebody looks"""
    if b.get('warum') or b.get('grund') == 'einrichten' or auf is None:
        return False
    if maschine == 'fraese':
        return b['da'] and auf and time.time() - (b.get('gelesen') or 0) > 600
    geladen = max((e.get('ende') or 0 for e in _netz().schlange() if e['z'] == 'da'), default=0)          # (vibeFab has put something there since)
    return time.time() - _merk.get('blick', 0) > (5 if auf or geladen > (b.get('gelesen') or 0) else 120)


def stand(maschine, auf=False, sig=''):
    """auf: True when the page was just opened, None for the tab (it only looks at what is known); sig: what the page has already, then it gets no copy"""
    b = _da(maschine, auf is None)
    if _faellig(maschine, b, auf):
        _schau(maschine)
    if _auftraege(maschine):
        _starte(maschine, wecken=False)          # (the server was started anew in between: what waits is not forgotten)
    b.pop('pfade', None)
    gruppen, summe = b.setdefault('gruppen', []), lambda l: dict(n=len(l), bytes=sum(f['bytes'] for f in l))
    for g in gruppen:
        g.update(summe(g['dateien']), t=max((f['t'] for f in g['dateien']), default=0))
    dateien = [f for g in gruppen for f in g['dateien'] if f['fest'] != 'Wird gelöscht']
    sicher, hier = [f for f in dateien if f['kann'] == 2 and not f['fest']], [f for f in dateien if f['kann'] == 1 and not f['fest']]
    platz = dict(summe(dateien), kann=summe(sicher)['bytes'], offen=summe([f for f in dateien if not f['kann'] and f['z'] not in ('unbekannt', 'rest')])['bytes'], **_platz(maschine))
    b.update(maschine=maschine, laden=hochladen(maschine), liest=maschine in _liest or b.pop('sucht', False), arbeit=_arbeit_stand(maschine), ergebnis=_ergebnis.get(maschine), platz=platz,
             aufraeumen=dict(summe(sicher), hier=summe(hier)) if len(sicher) >= LOHNT[0] or summe(sicher)['bytes'] >= LOHNT[1] else None)
    b['sig'] = '%08x' % zlib.crc32(json.dumps(b, sort_keys=True).encode())
    return dict(gleich=True, sig=sig) if sig == b['sig'] else b


def _platz(maschine):
    """how much room there is altogether, where the machine says it. (Neither does so far: the mill's firmware and the printer's file server have no word for it)"""
    N = _netz() if maschine == 'drucker' else None
    try:
        p = (N.platz() or {}) if N and hasattr(N, 'platz') else {}
    except (OSError, RuntimeError, ValueError):
        p = {}
    return dict(frei=p.get('frei'), gesamt=p.get('gesamt'))


def _auftraege(maschine):
    return [a for a in _lies()['auftraege'] if a['maschine'] == maschine]


def _was_weg(maschine):
    """{id: what the user has already decided to delete}"""
    return {x['id'] for a in _auftraege(maschine) for x in a['posten']}


def _arbeit_stand(maschine):
    """what is being deleted, or waits for the machine"""
    l = _auftraege(maschine)
    if not l:
        return None
    fertig = sum(len(a['weg']) + len(a['bleibt']) for a in l)
    return dict(ids=[a['id'] for a in l], fertig=fertig, n=fertig + sum(len(a['posten']) for a in l), bytes=sum(x['bytes'] for a in l for x in a['posten']), wartet=_arbeit.get(maschine) or '')


def kurz(maschine):
    """for the card in the tab; None where there is nothing to say. As it was a moment ago (werkstatt_merker): behind it stand hundreds of files"""
    return _kurz_merk(maschine)


def _kurz(maschine):
    try:
        b = stand(maschine, None)
    except (ValueError, RuntimeError, OSError):
        return None
    if (maschine == 'fraese' and not b['da']) or b.get('grund') == 'einrichten':
        return None
    u = b.get('unterwegs')
    return dict(da=b['da'], n=b['platz']['n'], bytes=b['platz']['bytes'], kann=(b['aufraeumen'] or {}).get('bytes') or 0, arbeit=b['arbeit'], unterwegs={k: u[k] for k in ('n', 'text', 'prozent', 'rest', 'min')} if u else None)


_kurz_merk = Merker(_kurz, 20)


def dazu(maschine):
    """what lies on the server and not on the machine, or newer than there: by piece or project, newest first"""
    return _dazu_fraese() if maschine == 'fraese' else _dazu_drucker()


def _dazu_fraese():
    s, q, k, mappen, out = _frisch('/api/status', 3), _frisch('/api/schlange', 3), _liste(), _mappen(), []
    auf, wartet = _karte(k, q, s, mappen), {_auf_karte(e.get('karte')) for e in q.get('eintraege') or [] if e.get('status') != 'fertig'}
    for mid, m in mappen.items():
        if m.get('archiviert') or m.get('ort') == 'archiv' or mid.startswith('hand/'):
            continue
        dateien = auf.get(mid) or {}
        alle, _, zu = _jobs(m, dateien, s.get('lauf') or {})
        l = []
        for j, x in alle:
            p = _auf_karte(_pfad(m, j.get('datei')))
            if not zu and x['z'] in ('offen', 'schlecht') and not j.get('extern') and p not in wartet and (p not in dateien or dateien[p].get('alt')):
                l.append(dict(id=j['datei'], nr=x['nr'], name=x['name'], roh=j['datei'], bytes=0, min=x['min'], text='Neuere Fassung' if p in dateien else ''))
        if l:
            bild = F.endbild(m)[0] or ''
            out.append(dict(id=mid, titel=_titel(mid, m), bild=bild, v=F.bildstand(m), t=F._datum(m.get('erstellt')), dateien=l))
    return sorted(out, key=lambda g: -g['t'])


def _dazu_drucker(hoechstens=160):
    ix, projekte, m, je, n = _index(), _projekte(), _lies(), {}, 0
    stick = m['stick'].get('liste') or []
    da, namen, bewiesen = {(_schlicht(f['name']), f['groesse']) for f in stick}, {_schlicht(f['name']) for f in stick}, {m['echt'].get(_marke(f)) for f in stick}
    unterwegs = {_schlicht(e['name']) for e in _netz().schlange() if e['z'] != 'da'} if _netz() else set()
    import werkstatt_projekte as PJ
    fort = PJ.fort()
    for f in sorted((f for f in ix['alle'].values() if f['ordner'] and f['ordner'] not in fort), key=lambda f: -f['t']):
        if n >= hoechstens:
            break
        titel = (projekte.get(f['ordner']) or {}).get('name') or f['ordner'].replace('_', ' ')
        g = je.setdefault(f['ordner'], dict(id=f['ordner'], titel=titel, bild=f['d'], v=f['t'], t=f['t'], dateien=[], _da=set()))
        neu, _ = f['key'] not in g['_da'], g['_da'].add(f['key'])          # (else an older one of the same name)
        if not neu or (f['key'], f['bytes']) in da or f['d'] in bewiesen or f['key'] in unterwegs:
            continue
        nr, name, stoff, _ = _druckname(f['name'], titel)
        g['dateien'].append(dict(id=f['d'], nr=nr, name=name, roh=_stamm(f['name']), bytes=f['bytes'], min=0, t=f['t'], text='Neuere Fassung' if f['key'] in namen else _tag(f['t']), bild=f['d'], v=f['t'], stoff=stoff))
        n += 1
    return [{k: v for k, v in g.items() if k != '_da'} for g in je.values() if g['dateien']]


def bild(d):
    """the plate's picture out of a print file of the index -> (type, bytes)"""
    import werkstatt_druckbild as DB          # (it knows the plate in an address, and what lies only in the history)
    f = DB._datei(d)
    if not f:
        raise LookupError('Dieses Bild gibt es nicht.')
    try:
        with zipfile.ZipFile(DB.pfad(f)) as z:
            da = set(z.namelist())
            n = next((n for n in ('Metadata/plate_%d.png' % (f.get('platte') or (_gelesen(f).get('platte') if f.get('ordner') else 0) or 1), 'Metadata/plate_1.png', 'Auxiliaries/.thumbnails/thumbnail_middle.png') if n in da), None)
            if n and z.getinfo(n).file_size < 12_000_000:
                return 'image/png', z.read(n)
    except (OSError, zipfile.BadZipFile) as e:
        raise LookupError('Dieses Bild gibt es nicht.') from e
    raise LookupError('Dieses Bild gibt es nicht.')


# ---------------------------------------------------------------- what the user decides
def tat(was, d):
    m, ids = str(d.get('maschine') or ''), [str(i)[:400] for i in d.get('ids') or []][:1200]
    b = _da(m)
    if was == 'weg':
        _weg(m, b, ids, d.get('ja') is True)
    elif was == 'stopp':          # (what has not gone yet stays where it is)
        _aendern(lambda x: x.update(auftraege=[a for a in x['auftraege'] if a['maschine'] != m or a['id'] not in ids]))
        _wecke(m)
    elif was == 'neu':
        if b.get('warum') or b.get('grund'):
            raise ValueError((b.get('warum') or b['grund']) + '.')
        _schau(m)
    elif was == 'laden':
        (_laden_fraese if m == 'fraese' else _laden_drucker)(d, ids)
    elif was == 'vor' and m == 'drucker':
        _nach_vorn(b, ids)
    elif was in ('zuerst', 'nochmal', 'raus', 'frei', 'halt'):
        (_an_fraese if m == 'fraese' else _an_drucker)(was, d, ids)
    else:
        raise ValueError('Das gibt es hier nicht.')
    return stand(m)


def _weg(m, b, ids, ja):
    """an order to delete: every file must lie there, and what runs or comes next stays, with the reason"""
    da = {f['id']: f for g in b.get('gruppen') or [] for f in g['dateien']}
    gewollt = [da[i] for i in dict.fromkeys(ids) if i in da]
    if not gewollt or not ja:
        raise ValueError('Nichts gewählt.')
    fest, los = [f for f in gewollt if f['fest']], [f for f in gewollt if not f['fest']]
    if not los:
        raise ValueError('%s bleibt: %s.' % (_nn(fest[0]), fest[0]['fest']))
    posten = []
    for f in los:
        p = [b['pfade'].get(f['id']) or f['id']]
        if m == 'fraese' and f['server']:          # (the whole name of a file whose name the card has cut: the second try, _portion_fraese)
            p = list(dict.fromkeys(p + [f['id'].rsplit('/', 1)[0] + '/' + f['roh']]))
        posten.append(dict(id=f['id'], name=_nn(f), bytes=f['bytes'], t=f['t'], pfade=p))
    a = dict(id=uuid.uuid4().hex[:8], maschine=m, t=time.time(), posten=posten, weg=[], bleibt=[[_nn(f), f['fest']] for f in fest])
    _aendern(lambda d: d['auftraege'].append(a))
    _arbeit[m] = b.get('warum') or ''
    print('dateien %s: %d zum Löschen (%s)' % (m, len(posten), _mb(sum(f['bytes'] for f in los))), flush=True)
    _starte(m)


def _laden_fraese(d, ids):
    """into vibemill's queue"""
    mid = str(d.get('gruppe') or '')
    p = _mappen().get(mid) or {}
    if not ids or set(ids) - {j.get('datei') for j in p.get('jobs') or [] if not j.get('ausstehend') and str(j.get('datei')).lower().endswith('.nc')}:
        raise ValueError('Diesen Job gibt es nicht.')
    r = _frag('POST', '/api/schlange', dict(mappe=mid, dateien=ids, von='vibeFab', jetzt=bool(d.get('zuerst'))))
    # vibemill goes by its list of uploads and says "already there" also when the file was deleted from the card since: then the direct way, which asks the card itself
    auf = {i for g in _karte(_liste(), _frisch('/api/schlange', 3), _frisch('/api/status', 3), {mid: p}).values() for i in g}
    fehlt = [x for x in r.get('schon_drauf') or [] if _auf_karte(_pfad(p, x)) not in auf]
    if fehlt:
        _frag('POST', '/api/hochladen', dict(mappe=mid, nur=fehlt, warten_min=720))
    _vergiss()


def _laden_drucker(d, ids):
    """into the queue of werkstatt_x2d_netz. It never writes over a file somebody else put there: an older one of the same name goes first"""
    N, ix, projekte, stick = _netz(), _index()['alle'], _projekte(), _lies()['stick'].get('liste') or []
    l = [ix[i] for i in dict.fromkeys(ids) if i in ix][:40]
    if not N or not l:
        raise ValueError('Diese Datei gibt es auf dem Server nicht.')
    im_weg = [s['pfad'] for f in l for s in stick if s['pfad'] == '/cache/' + f['name'] and s['groesse'] != f['bytes'] and not s.get('unsere')]
    if im_weg:
        try:
            nicht = N.loeschen(im_weg).get('nicht') or {}
        except (OSError, RuntimeError) as e:
            raise ValueError('Erst muss die alte Fassung weg, dafür muss der Drucker an sein.') from e
        nicht = [t for t in nicht.values() if 'nicht mehr' not in t]
        if nicht:
            raise ValueError(nicht[0])
        _aendern(lambda x: x['stick'].update(liste=[s for s in x['stick'].get('liste') or [] if s['pfad'] not in im_weg]))
    for f in l:
        N.laden(str(V.NAS / f['d']), f['name'], (projekte.get(f['ordner']) or {}).get('name') or f['ordner'].replace('_', ' '))


def _nach_vorn(b, ids):
    """to the top of the printer's own list. That shows the newest first, so the same file goes and comes again: it is uploaded anew and the old one deleted. Of several, the first one chosen ends on top. What lies only on the printer is fetched from there first, and kept here until it is back"""
    N, da = _netz(), {f['id']: f for g in b.get('gruppen') or [] for f in g['dateien']}
    l = [da[i] for i in dict.fromkeys(ids) if i in da][:20]
    if not N or not l:
        raise ValueError('Diese Datei liegt nicht mehr auf dem Drucker.')
    fest = next((f for f in l if f['fest']), None)
    if fest:
        raise ValueError('%s: %s.' % (_nn(fest), fest['fest']))
    projekte = _projekte()
    for f in reversed(l):
        name = f['id'].rsplit('/', 1)[-1]
        ordner = f['hier'].split('/')[1] if f['hier'].count('/') > 1 and f['hier'].startswith('Projects/') else ''
        quelle = V.NAS / f['hier'] if f['hier'] else VOR / name
        if not f['hier']:
            try:
                for alt in VOR.iterdir() if VOR.is_dir() else ():          # (what is back on the printer for a day needs no copy here)
                    if time.time() - alt.stat().st_mtime > 86400 and not any(e['name'] == alt.name and e['z'] in ('wartet', 'laedt', 'fehler') for e in N.schlange()):
                        alt.unlink(missing_ok=True)
                N.holen(f['id'], quelle)
            except LookupError:
                raise
            except (OSError, RuntimeError) as e:
                raise ValueError('Diese Datei gibt es nur auf dem Drucker, dafür muss er an sein.') from e
        N.laden(str(quelle), name, (projekte.get(ordner) or {}).get('name') or ordner.replace('_', ' '), vor=f['id'])


def _an_fraese(was, d, ids):
    """vibemill's queue"""
    if was == 'frei':          # (now, not only at night: vibemill still waits until the mill stands still)
        _frag('POST', '/api/schlange/freigabe', {'an': d.get('an') is not False})
    elif was == 'halt':
        _frag('POST', '/api/hochladen/stopp', {})
    elif not ids or any(not re.fullmatch(r'[0-9a-f]{4,32}', i) for i in ids):
        raise ValueError('Diesen Eintrag gibt es nicht.')
    elif was == 'zuerst':
        je = {}
        for e in _frisch('/api/schlange', 1).get('eintraege') or []:
            if e.get('id') in ids and e.get('status') != 'laedt':
                je.setdefault(e['mappe'], []).append(e['datei'])
        for mid, dateien in je.items():
            _frag('POST', '/api/schlange', dict(mappe=mid, dateien=dateien, von='vibeFab', jetzt=True))
    else:
        for i in ids:
            _frag(*(('DELETE', '/api/schlange/' + i) if was == 'raus' else ('POST', '/api/schlange/%s/nochmal' % i, {})))
    _vergiss()


def _an_drucker(was, d, ids):
    N = _netz()
    alle = {e['id']: e for e in N.schlange()} if N else {}
    for i in ids:
        if i in alle and was == 'raus':
            N.weg(i)
        elif i in alle and was == 'nochmal':
            f = max((f for f in _index()['name'].get(_schlicht(alle[i]['name']), []) if f['ordner']), key=lambda f: f['t'], default=None)
            if not f:
                raise ValueError('Diese Datei gibt es auf dem Server nicht mehr.')
            _laden_drucker(d, [f['d']])


# ---------------------------------------------------------------- the worker: one per machine, while there is something to delete
def _wecke(m):
    _wecker.setdefault(m, threading.Event()).set()


def _starte(m, wecken=True):
    with _lock:
        f = _faden.get(m)
        if not f or not f.is_alive():
            _faden[m] = threading.Thread(target=_arbeite, args=(m,), name='dateien-' + m, daemon=True)
            _faden[m].start()
    if wecken:
        _wecke(m)


def _arbeite(m):
    fehl, bleibt = 0, lambda a, warum: a.update(bleibt=a['bleibt'] + [[x['name'], warum] for x in a['posten']], posten=[])
    while True:
        with _lock:
            a = next(iter(_auftraege(m)), None)
            if not a:
                _arbeit.pop(m, None)
                _faden.pop(m, None)
                return
        warum = ''
        try:
            if time.time() - a['t'] > HALTBAR:
                bleibt(a, 'Drei Tage gewartet')
            elif a['posten']:
                (_portion_fraese if m == 'fraese' else _portion_drucker)(a)
            fehl = 0
        except Spaeter as e:
            warum = str(e)
        except Exception as e:          # (a mistake must not leave the order standing for ever: three times, then it says so)
            fehl, warum = fehl + 1, str(e)[:200] or type(e).__name__
            print('dateien %s: %s: %s' % (m, type(e).__name__, warum), flush=True)
            if fehl >= 3:
                bleibt(a, warum)
                warum, fehl = '', 0
        _arbeit[m] = warum
        if warum:
            w = _wecker.setdefault(m, threading.Event())
            w.wait(20)
            w.clear()
        elif a['posten']:
            _aendern(lambda d: d.update(auftraege=[a if x['id'] == a['id'] else x for x in d['auftraege']]))
            time.sleep(1)
        else:
            _fertig(m, a)


def _portion_fraese(a):
    """the next few files of an order; what has gone, what stays and why lands in the order. A name the card has cut may be whole inside: what is still there is
    asked for once more under its full name"""
    s, q, mappen = _frisch('/api/status', 0), _frisch('/api/schlange', 0), _mappen()
    if warum := _warum_fraese(s, q):
        raise Spaeter(warum)
    fest = _fest_fraese(s, q, mappen)
    for e in q.get('eintraege') or []:          # (loaded anew since the decision: that is another file)
        if e.get('status') == 'fertig' and _zeit(e.get('ende')) > a['t']:
            fest.setdefault(_auf_karte(e.get('karte')), 'Inzwischen neu geladen')
    teil = a['posten'][:PORTION]
    los, da = [x for x in teil if x['id'] not in fest], set()
    if los:
        try:
            da = _loesche([x['pfade'][0] for x in los])
            noch = [x for x in los if x['id'] in da and len(x['pfade']) > 1]
            if noch:
                da = da - {x['id'] for x in noch} | _loesche([x['pfade'][1] for x in noch])
        finally:
            _vergiss()
    weg = [x for x in los if x['id'] not in da]
    a['weg'] += [[x['id'], x['name'], x['bytes']] for x in weg]
    a['bleibt'] += [[x['name'], fest.get(x['id']) or 'Ist noch da'] for x in teil if x not in weg]
    a['posten'] = a['posten'][len(teil):]
    _aendern(lambda d: d['weg'].update({x['id']: time.time() for x in weg}))


def _loesche(pfade):
    """-> {those that are still there}: what vibemill sees when it looks again counts, not the mill's answer"""
    r = _frag('POST', '/api/karte/loeschen', dict(pfade=pfade, bestaetigt=True), zeit=240)
    for f in r.get('fehler') or []:
        print('dateien fraese: %s: %s' % (f.get('pfad'), str(f.get('text'))[:120]), flush=True)
    da = {_auf_karte(f['pfad']) for _, f in _alle(r.get('karte') or {})} | {_auf_karte(f.get('pfad')) for f in r.get('fehler') or []}
    return {_auf_karte(p) for p in pfade} & da


def _portion_drucker(a):
    """all at once: the printer deletes in milliseconds. What it prints werkstatt_x2d_netz refuses itself; the log counts too, for a printer that says nothing"""
    N, p = _netz(), _zustand()
    if not N or not hasattr(N, 'loeschen'):
        raise ValueError('Löschen geht am Drucker noch nicht')
    if not N.lage().get('an'):
        raise Spaeter('Der Drucker ist aus')
    druckt, teil, gruende, nicht = _druckt(p, _protokoll()[1]), a['posten'][:200], {}, {}
    try:
        jetzt = {f['pfad']: f for f in _lies_neu('drucker')}
        for x in teil:
            f = jetzt.get(x['id'])
            if druckt and _schlicht(x['id'].rsplit('/', 1)[-1]) == druckt:
                gruende[x['id']] = 'Druckt gerade'
            elif f and (f['groesse'], f['t']) != (x['bytes'], x['t']):
                gruende[x['id']] = 'Inzwischen neu geladen'
        los = [x['id'] for x in teil if x['id'] in jetzt and x['id'] not in gruende]
        if los:
            nicht = N.loeschen(los).get('nicht') or {}
            if all('nicht zu sehen' in str(nicht.get(i)) for i in los):
                raise Spaeter('Der Drucker sagt gerade nicht, was er druckt')
            jetzt = {f['pfad'] for f in _lies_neu('drucker')}
    except Spaeter:
        raise
    except (OSError, EOFError, RuntimeError) as e:          # (off, busy, wants its code)
        raise Spaeter(str(e).rstrip('.') if isinstance(e, RuntimeError) and str(e) else 'Der Drucker ist aus') from e
    a['weg'] += [[x['id'], x['name'], x['bytes']] for x in teil if x['id'] not in jetzt]
    a['bleibt'] += [[x['name'], gruende.get(x['id']) or str(nicht.get(x['id']) or 'Ist noch da').rstrip('.')] for x in teil if x['id'] in jetzt]
    a['posten'] = a['posten'][len(teil):]


def _fertig(m, a):
    """the order is through: look once more at what is really there, say it, forget it"""
    weg = a['weg']
    if weg and m == 'fraese':
        try:
            da = {_auf_karte(f['pfad']) for _, f in _alle(_lies_neu(m))}
            a['bleibt'] += [[n, 'Ist noch da'] for i, n, _ in weg if i in da]
            weg = [x for x in weg if x[0] not in da]
            _aendern(lambda d: d.update(weg={p: t for p, t in d['weg'].items() if p not in da}))
        except (ValueError, OSError, RuntimeError) as e:          # (busy again: vibemill's own look at each folder stands)
            print('dateien fraese: nicht nachgelesen: %s' % str(e)[:160], flush=True)
    text = '%d %s gelöscht, %s frei' % (len(weg), 'Datei' if len(weg) == 1 else 'Dateien', _mb(sum(x[2] for x in weg))) if weg else 'Nichts gelöscht'
    _ergebnis[m] = dict(id=a['id'], t=time.time(), text=text, bleibt=a['bleibt'][:60])
    print('dateien %s: %s%s' % (m, text, ', %d bleiben' % len(a['bleibt']) if a['bleibt'] else ''), flush=True)
    _aendern(lambda d: d.update(auftraege=[x for x in d['auftraege'] if x['id'] != a['id']]))


def waechter():
    """started once with the server: what still waits from before goes on"""
    for m in {a['maschine'] for a in _lies()['auftraege']} & {'fraese', 'drucker'}:
        _starte(m)

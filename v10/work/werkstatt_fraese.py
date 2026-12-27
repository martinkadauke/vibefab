"""vibeFab: the mill, as the machines page and a project's Fertigen page show it. All of it comes from vibemill, the mill's controller.

What the owner looks at (what runs, what comes next, workpieces, what waits for the upload, what lies on the card, bits) is drawn
here, in the look of the rest. What moves the machine or needs the user at it (start assistant, jog, probe, pause, stop, laser, rating with
video) stays vibemill's own screen, opened at the right place: its checks and questions exist once.
Nothing here talks to the machine; everything goes through vibemill's own addresses, with its refusals.

  stand(), stuecke()      the tab Fräse            projekt(db, pid)     this project's workpieces on the mill
  bestand()               the owner's bits         kurz()               one line for the start page
  tat(was, d)             the few orders that move nothing: a broken bit (queue and card: werkstatt_dateien)        bild(...)   camera and pictures"""
import hashlib
import json
import re
import subprocess
import threading
import time
from urllib.parse import quote

import werkstatt_ablage as ABLAGE
import werkstatt_fraeser as FR
import werkstatt_reihe as R
import werkstatt_worte as WORTE
import werkstatt_vibemill as V

_merk, _lock = {}, threading.Lock()
# its spindle in °C: 24 to 42 on every working day of December 2026 (its fan runs from 35 on, flat out from 40). Above HALT_AB the Carvera Air stops by
# itself, in the middle of the job (its firmware, config2.default: temperature_control.spindle.max_temp)
WARM, HEISS, HALT_AB = 45, 55, 70
BILDTEIL = re.compile(r'[^/\\]{1,160}\.(?:png|jpe?g|webp)', re.I)


def _hol(weg, alter):
    """vibemill's answer, at most `alter` seconds old. The list of all folders takes it seconds (they lie on the NAS): whoever asks while a
    fresh one is on its way gets the one before."""
    with _lock:
        m = _merk.setdefault(weg, dict(t=0, d=None, laeuft=False))
        frisch = time.time() - m['t'] < alter
        if m['d'] is not None and (frisch or m['laeuft']):
            return m['d']
        im_hintergrund = m['d'] is not None
        m['laeuft'] = True

    def lade():
        try:
            d = R.beurteile(weg, V._call('GET', weg, timeout=30, tries=2))
            m.update(t=time.time(), d=d)
            return d
        finally:
            m['laeuft'] = False
    if im_hintergrund:
        def still():
            try:
                lade()
            except (ValueError, RuntimeError):
                m['t'] = time.time() - alter + 10          # (ask again in 10 s, not at once)
        threading.Thread(target=still, daemon=True).start()
        return m['d']
    return lade()


nochmal = R.nochmal          # ({order: since when it is made once more out of new wood}: what counts as milled is judged in werkstatt_reihe, nowhere else)


def _vergiss(*wege):
    for w in wege:
        if w in _merk:
            _merk[w].update(t=0, weg=time.time())


# ---------------------------------------------------------------- names as vibemill shows them
def jobname(datei, *weg):
    """'05_vorne_planen_schruppen.nc' -> 'Vorne planen schruppen', '04_A_stiftloecher_in_die_platte.nc' -> 'A Stiftlöcher in die Platte' (the workpiece's own words are left out)"""
    raus = {w for w in re.split(r'[\s_-]+', ' '.join(str(x or '') for x in weg).lower()) if w}
    s = re.sub(r'^EXTERN[_-]', '', re.sub(r'^\d+[a-z]?[_-]', '', re.sub(r'\.(nc|md)$', '', str(datei or ''), flags=re.I)), flags=re.I)
    w = [x for x in re.split(r'[_-]+', s) if x]
    teile = [x.upper() if re.fullmatch(r'[a-z]\d{1,2}', x) else WORTE.haupt(WORTE.umlaute(x)) for x in ([x for x in w if x.lower() not in raus] or w)]          # (P3, S1: a pin is called as it stands on the piece)
    if teile:
        teile[0] = teile[0][:1].upper() + teile[0][1:]
    if len(teile) > 1 and len(teile[0]) == 1:
        teile[1] = teile[1][:1].upper() + teile[1][1:]
    return WORTE.bitte(' '.join(teile)) if str(datei or '').lower().endswith('.md') else ' '.join(teile)          # (a step by hand is asked of the user: 'Reststück abnehmen und wieder auflegen')


def voll(j, m):
    """THE name of a job, everywhere: '05 Vorne schlichten'. Its place in the piece and vibemill's words, never the file's own number"""
    n = j.get('titel') if j.get('extern') else jobname(j.get('datei'), m.get('werkstueck'), m.get('projekt'))
    return ('%02d ' % j['nr'] if j.get('nr') else '') + str(n or '')


_eigen = dict(t=0, stand=None, d={})
DOSE = {'grün': '#2f9e55', 'gelb': '#e9b90c', 'orange': '#ee7d1a', 'blau': '#2f6de0', 'rot': '#d64545', 'schwarz': '#33383d'}          # (the cans' colours, as vibe-werkstatt.js has them)


def _sein():
    """{vibemill's id and vibemill's name of a bit: what its owner wrote on it in the stock}, read again as soon as the stock is changed"""
    import werkstatt_bestand as B
    try:
        stand = B.DATEI.stat().st_mtime_ns
    except OSError:
        return {}
    if stand != _eigen['stand'] or time.time() - _eigen['t'] > 60:
        da = {i: e for i, e in B._lies()['bits'].items() if e.get('farbe') or e.get('name')}
        d = dict(da)
        d.update({b['name'].casefold(): da[b['id']] for b in (bestand() if da else []) if b['id'] in da})
        _eigen.update(t=time.time(), stand=stand, d=d)
    return _eigen['d']


def mein(name, dose='', ident=''):
    """a bit the way its owner calls it -> {name, dose, farbe}: the name and the color given in the stock lie over vibemill's, so the color arrives in the jobs.
    dose: the word for the color of its can, or the owner's own color (#e87722); farbe: the same for a page, '' without one. A 'T3 ' in front stays, the maker's name goes"""
    t, n = re.match(r'(T\d+\s+)?(?:Makera\s+)?(.*)', str(name or ''), re.S).groups()
    d = _sein()
    e = d.get(ident) or d.get(n.casefold()) or {}
    return dict(name=(t or '') + (e.get('name') or n), dose=e.get('farbe') or dose or '', farbe=e.get('farbe') or DOSE.get(dose) or '')


def _wz(bits, t):
    """a bit of an order, the way every page names it (werkstatt_fraeser)"""
    b = bits.get(t) or {}
    return FR.fraeser(t, b.get('name'), b.get('dose'))


def kommt(j):
    """why a job has no file yet, in one line, the same on every page. "Being computed" is said only while it really computes; else it needs
    what an earlier job measures on the board"""
    z, nach = (j.get('stand') if isinstance(j.get('stand'), dict) else {}).get('zustand'), re.match(r'(\d+[a-z]?)', str(j.get('wartet_auf') or ''))
    if z in ('laeuft', 'hochladen', 'fehler'):
        return {'laeuft': 'Wird gerade gerechnet', 'hochladen': 'Gerechnet, lädt noch', 'fehler': 'Rechnen ging nicht'}[z]
    return 'Wird gerechnet, sobald %s %s' % (nach[1], 'gemessen hat' if re.search('dicke|höhe', str(j.get('grund') or ''), re.I) else 'gefräst ist') if nach and not j.get('wartet_gelaufen') else 'Fehlt noch'


def _job(j, m, bits, lauf, lage=None):
    """a job as the pages show it. How it stands is werkstatt_reihe's word (lage: the whole order judged, when the caller has it)"""
    nr, x = j.get('nr'), (lage or R.lage(m, lauf))['jobs'].get(j.get('datei')) or dict(z='offen')
    out = dict(nr=nr, datei=j.get('datei'), name=j.get('titel') if j.get('extern') else jobname(j.get('datei'), m.get('werkstueck'), m.get('projekt')), voll=voll(j, m), min=round((sum(a.get('dauer_s') or 0 for a in j['ablauf']) + 120) / 60 if j.get('ablauf') else j.get('laufzeit_min') or 0))
    ab = j.get('ablauf') or []
    f = next((a for a in ab if a.get('art') == 'fraeser'), None)
    if f:
        out['wz'] = _wz(bits, f.get('T'))
        mehr = {a.get('T') for a in ab if a.get('art') == 'fraeser'} - {f.get('T')}
        if mehr:
            out['wz_mehr'] = len(mehr)
    elif any(a.get('art') == 'laser' for a in ab):
        out['laser'] = True
    if j.get('extern'):
        out['hand'] = True
    g, out['z'] = j.get('gefraest') or {}, x['z']
    if x.get('aus'):
        out['aus'] = True
    if x['z'] == 'kommt':
        out['grund'] = kommt(j)
        if (j.get('stand') if isinstance(j.get('stand'), dict) else {}).get('zustand') == 'fehler':
            out['warnt'] = True          # (only this one is a fault: waiting for its turn is none)
    elif x['z'] == 'fertig' and not j.get('extern'):
        out.update(wann=str(g.get('zeit') or ''), **(dict(alt=True) if x.get('alt') else {}))
    elif x.get('bis') is not None and x['z'] == 'offen':          # (broken off half way: werkstatt_weiter.py)
        out['grund'] = 'Bis %d %% gefräst' % x['bis']
    elif x.get('unklar'):
        out.update(unklar=True, wann=str(g.get('zeit') or ''), grund='gefräst, danach neue Fassung')
    elif x['z'] in ('offen', 'schlecht') and not j.get('extern') and j.get('sperre'):
        s = j['sperre']
        out['grund'] = ('wartet auf %s' % jobname(s.get('datei') or s.get('titel'), m.get('werkstueck'), m.get('projekt')))[:120]
    return out


def _mappe(m, lauf, jobs=False):
    bits, r = {b.get('t'): b for b in m.get('bits') or []}, R.lage(m, lauf)
    alle = [_job(j, m, bits, lauf, r) for j in m.get('jobs') or []]
    fertig, dran = sum(1 for j in alle if j['z'] == 'fertig'), (r['laeuft'] or r['dran'] or {}).get('datei')
    naechster = next((j for j in alle if j['datei'] == dran), None) if dran else None
    # (work done by hand on photos, the laser's own corner: the picture may be a family's, so it is not on this page)
    privat = str(m.get('id') or '').startswith('hand/')
    bild, letzter = endbild(m)
    # (rest: how many are still to do. What the user has left out does not count: a piece may be done with it. Question: the user has to say first which piece of wood the new version is for)
    seit, selbst = R.anfang(m)
    out = dict(id=m.get('id'), titel=m.get('titel') or m.get('name'), projekt=m.get('projekt') or '', teil=m.get('werkstueck') or m.get('titel') or '', material=m.get('material') or '',
               min=round(sum(j['min'] for j in alle if j['z'] != 'fertig' and not j.get('aus'))), fertig=fertig, gesamt=len(alle), rest=r['rest'] + bool(r['laeuft']), aus=sum(1 for j in alle if j.get('aus')), frage=bool(r['frage']), naechster=naechster,
               bild=None if privat else bild, bv=0 if privat else bildstand(m), schau=None if privat or not bild else _schau(m, letzter), alt=bool(m.get('archiviert') or m.get('ort') == 'archiv'), filme=m.get('aufnahmen') or 0, stand=_datum(m.get('erstellt')),
               nochmal=fertig < len(alle) and bool(seit) and not selbst, neu=fertig < len(alle) and bool(seit), woanders=not fertig and any((((j.get('frueher') or {}).get('gefraest')) or {}).get('woanders') for j in m.get('jobs') or []), zusatz=_stueck(m)[2])
    if jobs:
        out['jobs'] = alle
    return out


def endbild(m):
    """the piece as it looks in the end -> (vibemill's picture, the job after which it looks like that). vibemill draws one per board of a folder; the board most jobs work on is the piece"""
    jobs, beste, vor = [str(j.get('datei') or '')[:-3] for j in m.get('jobs') or []], (0, None, None), -1
    for b in m.get('ergebnis') or []:
        if not BILDTEIL.fullmatch(str(b)):
            continue
        stamm = re.sub(r'^ergebnis_|_(schraeg|oben|unten)\.png$', '', str(b))
        i = jobs.index(stamm) if stamm in jobs else vor + 1
        if i - vor > beste[0]:
            beste = (i - vor, b, stamm + '.nc')
        vor = max(vor, i)
    return beste[1:]


_bv = {}


def bildstand(m):
    """a mark of a folder's pictures: when vibemill draws them anew, the ones the phone has kept are not shown any more"""
    mid = str(m.get('id') or '')
    a = _bv.get(mid)
    if not a or time.time() - a[0] > 40:
        try:
            t = (V.NAS / 'CNC' / mid / 'bilder' / 'ergebnis.json').stat().st_mtime
        except (OSError, ValueError):
            t = 0
        a = _bv[mid] = (time.time(), round(t or _datum(m.get('erstellt'))))
    return a[1]


def _datum(s):
    try:
        return time.mktime(time.strptime(str(s), '%d.%m.%Y %H:%M'))
    except (ValueError, OverflowError):
        return 0


def _schau(m, datei):
    """the picture of what this job makes: vibemill's small one of the job, and whether the photo (werkstatt_schaubild) is there"""
    if not datei or str(m.get('id') or '').startswith('hand/') or not str(datei).lower().endswith('.nc'):
        return None
    import werkstatt_schaubild as B
    try:
        return dict(mappe=m['id'], datei=datei, klein='ergebnis_%s_schraeg.png' % datei[:-3], v=bildstand(m), foto=(B._ordner(m['id'], datei)[1] / 'fertig.json').is_file() and not B.zu_alt(m, datei))
    except LookupError:
        return None


# ---------------------------------------------------------------- what the mill does now
def waerme():
    """{grad, netzteil, stufe}: the mill's spindle and power supply now. The mill reports it in the line vibemill polls twice a second; {} while nobody is connected. stufe: '' as usual, 'warm' warmer than ever before, 'heiss' the user should check"""
    weg = '/api/fraese/abfrage'
    d = _leise(weg, 1.5, {}) or {}
    if d.get('vibemill_verbindung') != 'verbunden' or time.time() - _merk[weg]['t'] > 25:          # (an old answer says nothing about now)
        return {}
    g = {k: d.get(n) for k, n in (('grad', 'spindel_temperatur'), ('netzteil', 'netzteil_temperatur'))}
    g = {k: round(x, 1) for k, x in g.items() if isinstance(x, (int, float)) and 1 < x < 150}          # (a broken sensor says 0 or infinite)
    return dict(g, stufe='heiss' if g['grad'] >= HEISS else 'warm' if g['grad'] >= WARM else '') if 'grad' in g else {}


_liegt = dict(k='', t=0)


def unterbrochen(s):
    """is its job over before its end, the mill ready and no program running? So after a fault and a restart, or when it was stopped at the machine. (For a moment that is so
    at the end of every job: only what stays counts)"""
    l, v = s.get('lauf') or {}, s.get('verbindung') or {}
    k = '%s|%s|%s' % (l.get('mappe'), l.get('datei'), l.get('gestartet_um')) if l.get('status') == 'pause' and not l.get('wechsel_jetzt') and v.get('frisch') and v.get('zustand') == 'Bereit' and not v.get('auftrag_laeuft') else ''
    if k != _liegt['k']:
        _liegt.update(k=k, t=time.time())
    return bool(k) and time.time() - _liegt['t'] > 20


WEG_GANZ, WEG_REST = 900, 24 * 3600          # (s) how long a finished job stays on the card by itself: when its piece is done with it, and when jobs are left (then the card says what comes next)
_abgelegt = dict(lauf=None)


def _lauf_id(l):
    return '%s|%s|%d' % (l.get('mappe') or '', l.get('datei') or '', l.get('gestartet_um') or 0)


def _vorbei(l, m):
    """is this finished job off the card? The user has put it away, or it is long over, or the piece was given up since: begun anew from new wood, or a new version has come in (otherwise the card could still say "Weiter: 02" when 01 is to come again). m: its order"""
    if _abgelegt['lauf'] is None:
        try:
            _abgelegt['lauf'] = str(json.loads(ABLAGE.werkstatt('fraese_abgelegt.json').read_text(encoding='utf-8'))['lauf'])
        except (OSError, ValueError, KeyError, TypeError):
            _abgelegt['lauf'] = ''
    ende = R.ende(l)
    return R.vergangen(m, l) or _abgelegt['lauf'] == _lauf_id(l) or bool(ende) and time.time() - ende > (WEG_REST if m and R.lage(m, l)['rest'] else WEG_GANZ)


def ablegen(meldung=True):
    """the user's x on the finished job. At its notice or here: it is one thing, so both go"""
    l = (_hol('/api/status', 2) or {}).get('lauf') or {}
    if l.get('status') == 'fertig':
        _abgelegt['lauf'] = _lauf_id(l)
        ABLAGE.werkstatt('fraese_abgelegt.json').write_text(json.dumps(dict(lauf=_abgelegt['lauf'], t=round(time.time()))), encoding='utf-8')
    if meldung:
        import werkstatt_meldungen
        werkstatt_meldungen.fertig_gesehen()


def _weiter(m, mappen, bits, l):
    """the piece of the same project that comes next, when this one is done: the first open one in their own order"""
    if not m.get('projekt'):
        return None
    offen = [x for x in reihen([_mappe(x, l) for x in mappen if x.get('projekt') == m['projekt'] and x.get('id') != m.get('id') and not str(x.get('id')).startswith('hand/')]) if not x['alt'] and x['rest']]
    return dict(mappe=offen[0]['id'], titel=offen[0]['teil']) if offen else None


def danach(m, l, mappen=None):
    """what comes next on this piece of wood: (order, job) or None. First in its own order, then in one that goes on with the same piece"""
    j = R.dran(m, l)
    if j or R.frage(m, l):
        return (m, j) if j else None
    alle = {x.get('id'): x for x in mappen if isinstance(x, dict)} if mappen is not None else {x.get('id'): x for x in _leise('/api/mappen', 45, []) or []}
    g = next((g for g in gruppen(list(alle.values())) if any(x.get('id') == m.get('id') for x in g)), [])
    return next(((x, n) for x, n in ((x, R.dran(x, l)) for x in g if x.get('id') != m.get('id')) if n), None)


STUMM = {'strom': 'Ohne Strom', 'getrennt': 'Freigegeben', 'belegt': 'Anderes Programm', 'sucht': 'Verbindet sich'}


def _will(l):
    """the tool it stands and waits for -> {fraeser, wechsel: its words}, {} when it wants none"""
    w = l.get('wechsel_jetzt') or l.get('wechsel')          # (the first: the mill itself says that it waits; the second: guessed by the clock, without a line to it)
    if not w:
        return {}
    w = w if isinstance(w, dict) else dict(kurz=str(w))
    f = FR.fraeser(w.get('T'), w.get('kurz') or w.get('text'), w.get('dose'))
    return dict(fraeser=f, wechsel=FR.worte(FR.marke(f)) or 'Werkzeug wechseln', nach=bool(w.get('nachmessen')))          # (the words of it; the pages draw `fraeser`)


def _jetzt(s, mappen):
    ha, l, v = s.get('ha') or {}, s.get('lauf') or {}, s.get('verbindung') or {}
    m = next((x for x in mappen if x.get('id') == l.get('mappe')), None) or {}
    bits = {b.get('t'): b for b in m.get('bits') or []}
    st = l.get('status')
    aus = ha.get('steckdose_an') is False
    seitlich = ha.get('maschine') or {}          # (what Home Assistant saw: only good while it reaches the mill itself)
    halt = v.get('halt') or (seitlich.get('halt') if seitlich.get('erreichbar') else None)
    laedt = (v.get('belegt') or {}).get('art') == 'hochladen' and not aus
    z = 'aus' if aus else 'stoerung' if halt else 'laeuft' if st in ('laeuft', 'gestartet') else 'pause' if st == 'pause' else 'laeuft' if ha.get('laeuft') else 'fertig' if st == 'fertig' else 'frei'
    import werkstatt_neustart
    if werkstatt_neustart.laeuft():
        return dict(z='laeuft', text='Startet neu', watt=None)
    if z == 'fertig' and _vorbei(l, m):
        z = 'frei'
    kommt = danach(m, l, mappen) if m and st in ('laeuft', 'gestartet', 'pause', 'fertig') and z != 'frei' else None
    lage = R.lage(m, l) if z == 'fertig' and m else dict(rest=0, frage=None, jobs={})
    rest = lage['rest']
    import werkstatt_fraesjob as J          # (it has the words, and knows how vibemill stands with the mill)
    stumm = z == 'frei' and not laedt and STUMM.get('strom' if J.ohne_strom(s) else J._verb(s))          # (nobody is asking it: „Bereit“ would be a guess)
    if stumm:
        return dict(z='still', text=stumm, watt=ha.get('leistung_w'))
    if st not in ('laeuft', 'gestartet', 'pause') and not aus and not halt and (v.get('belegt') or {}).get('art') == 'brettcheck':          # (it measures the board for the job that comes)
        b = J._messung(False, True) or {}
        k = next((x for x in mappen if x.get('id') == b.get('mappe')), None) if b.get('an') else None
        if k:
            j = next((x for x in k.get('jobs') or [] if x.get('datei') == b.get('datei')), {})
            return dict(_will(l), z='laeuft', misst=True, text='Misst das Brett', watt=ha.get('leistung_w'), prozent=b.get('prozent'), projekt=k.get('projekt') or '', titel=k.get('titel'), mappe=k['id'], datei=b.get('datei'), name=jobname(b.get('datei'), k.get('werkstueck'), k.get('projekt')), voll=voll(j or dict(datei=b.get('datei')), k),
                        nr=j.get('nr'), gesamt=len(k.get('jobs') or []), schau=_schau(k, b.get('datei')), rest_min=None, um=None)
    e = J.TUT.tut(s, J._faehrt_heim()) if not aus and not halt and J._verb(s) in ('an', 'stockt') else None
    if e:          # (that belongs to no job, and nothing of the last one is true for it)
        return dict(_will(l), z='laeuft', tut=e['art'], text=e['text'], name=e['name'], voll=e['name'], titel='', watt=ha.get('leistung_w'), **{k: e[k] for k in ('prozent', 'rest_min', 'um', 'klein')})
    out = dict(z=z, text='Lädt Dateien' if laedt and z == 'frei' else {'aus': 'Aus', 'stoerung': 'Störung', 'laeuft': J.WORT_START.get(J._lage(s, None, None, {})) or ('Lasert' if v.get('laser') == 1 else 'Fräst'), 'pause': 'Pause', 'fertig': 'Fertig', 'frei': 'Bereit'}[z], watt=ha.get('leistung_w'))
    if z in ('laeuft', 'pause') and (v.get('laser') == 1 or 8888 in (v.get('werkzeug'), v.get('werkzeug_ziel') if v.get('zustand') == 'Werkzeugwechsel' else None)):          # (the laser module is in, or it is what the mill waits for)
        out['laser'] = True
    if z == 'stoerung':
        out['grund'], out['tun'] = J.halt_worte(v if v.get('halt') else dict(halt=halt))
        out['grund'] = J.HA.grund(s, J._namen_jetzt(s.get('lauf') or {})).get('titel') or out['grund']
    if m and st in ('laeuft', 'gestartet', 'pause', 'fertig') and not aus and z != 'frei':
        nr = (l.get('job') or {}).get('nr')
        hier = next((x for x in m.get('jobs') or [] if x.get('datei') == l.get('datei')), dict(nr=nr, datei=l.get('datei')))
        out.update(projekt=m.get('projekt') or '', titel=m.get('titel'), mappe=m.get('id'), datei=l.get('datei'), name=jobname(l.get('datei'), m.get('werkstueck'), m.get('projekt')), voll=voll(hier, m), nr=nr, gesamt=(l.get('job') or {}).get('gesamt'))
        out['schau'] = _schau(m, l.get('datei'))
        g = next((x.get('gefraest') for x in m.get('jobs') or [] if x.get('datei') == l.get('datei')), None) or {}
        if z == 'fertig':
            out.update(rest=rest, frage=bool(lage['frage']), aus=sum(1 for x in lage['jobs'].values() if x.get('aus')))
            if g.get('aktuell') and g.get('zeit'):
                out['wann'] = str(g['zeit'])
            if not rest and not kommt:
                out['weiter'] = _weiter(m, mappen, bits, l)
        if z in ('laeuft', 'pause'):
            d, r = l.get('dauer_s') or 0, l.get('rest_s')
            out['prozent'] = max(0, min(100, round(100 * (d - r) / d))) if d and r is not None else (l.get('fortschritt') or {}).get('prozent')
            out['rest_min'], out['um'] = (round(r / 60) if r is not None else None), l.get('fertig_um')
            if v.get('werkzeug') in bits:
                out['wz'] = _wz(bits, v['werkzeug'])
            if z == 'pause' and unterbrochen(s):
                out.update(text='Unterbrochen', steht=True, rest_min=None, um=None)
        if kommt:          # (never vibemill's own word for it: that one goes by the names of the files)
            out['danach'] = dict(_job(kommt[1], kommt[0], {b.get('t'): b for b in kommt[0].get('bits') or []}, l), mappe=kommt[0]['id'], **J._erst(*kommt))
        out.update(_will(l))
    elif z == 'laeuft':
        out['prozent'] = v.get('prozent')
    return out


def zeitraffer(mid):
    """the second camera (the owner's iPad, vibe-zeitraffer.js) of this folder: how many pictures, the newest one's time"""
    if not mid or str(mid).startswith('hand/'):
        return None
    d = _leise('/api/zeitraffer?mappe=' + quote(mid, safe=''), 4)
    if not isinstance(d, dict):
        return None
    try:
        t = time.mktime(time.strptime(str(d.get('letztes'))[:15], '%Y%m%d-%H%M%S'))
    except (ValueError, OverflowError):
        t = None
    return dict(mappe=mid, bilder=d.get('bilder') or 0, t=t)


LIVE, _live = 'live', dict(t=0.0, b=b'')          # (no folder: what the iPad sees while no job is cut. Only the newest picture, only in memory)


def zweite(mid, laeuft):
    """the iPad's picture for the page -> {mappe, t, bilder}, or None. While a job is cut, the newest one of its film, else what the camera sees right now. An older picture is no picture"""
    zr = zeitraffer(mid) if mid else None
    x = max([q for q in (zr, dict(mappe=LIVE, t=_live['t'], bilder=0)) if q and q['t']], key=lambda q: q['t'], default=None)
    return x if x and time.time() - x['t'] < (900 if laeuft else 120) else None


def zweites_bild(mid):
    """the newest picture of that camera, from the folder vibemill keeps them in"""
    import os
    if mid == LIVE:
        if time.time() - _live['t'] > 300:
            raise LookupError('Gerade kein Bild.')
        return 'image/jpeg', _live['b']
    d = _leise('/api/zeitraffer?mappe=' + quote(str(mid), safe=''), 4) if mid and not str(mid).startswith('hand/') and any(m.get('id') == mid for m in _leise('/api/mappen', 300, []) or []) else None
    o = os.path.join(str((d or {}).get('ordner') or ''), 'bilder')
    if not d or not o.startswith(str(V.NAS) + os.sep):
        raise LookupError('Gerade kein Bild.')
    try:
        with os.scandir(o) as it:
            n = max((e.name for e in it if e.name.endswith('.jpg')), default=None)
        if not n:
            raise LookupError('Gerade kein Bild.')
        with open(os.path.join(o, n), 'rb') as f:
            return 'image/jpeg', f.read()
    except OSError as e:
        raise LookupError('Gerade kein Bild.') from e


def zeitraffer_bild(mid, datei, daten):
    """a picture from the camera -> vibemill (it refuses what is no JPEG, and keeps none while the mill stands)"""
    if mid == 'tisch':          # (what the user's hands do at the bench: werkstatt_hand.py)
        import werkstatt_hand
        return werkstatt_hand.bild(str(datei)[:400], daten)
    if mid == LIVE:
        if not daten.startswith(b'\xff\xd8'):
            raise ValueError('Das ist kein Bild.')
        _live.update(t=time.time(), b=daten)
        return dict(bilder=None)
    return V._call('POST', '/api/zeitraffer/bild?mappe=%s&datei=%s' % (quote(str(mid)[:300], safe=''), quote(str(datei)[:200], safe='')), daten, 'image/jpeg', timeout=25, tries=1)


def jetzt_kurz(neu=True):
    """for the filming device: what runs now and its pictures. live: nothing is cut, it shows what it sees instead. neu=False: an older page still stands on the iPad, and that one sends only for a job that is cut. It gets one that is none"""
    s = _hol('/api/status', 1.5)
    j = _jetzt(s, _leise('/api/mappen', 45, []) or [])
    live = not (j.get('z') == 'laeuft' and j.get('mappe') and not j.get('wechsel') and not j.get('misst'))          # (probing is no part of the film)
    import werkstatt_hand
    h = werkstatt_hand.film()
    if live and h and not h.get('geraet'):          # (the user films a step of their own, and this camera has nothing else to do)
        return dict(jetzt_fraese=dict(z='laeuft', titel=h['projekt'], name=h['titel'], mappe='tisch', datei=h['ident'], wechsel=None), zeitraffer=dict(mappe='tisch', bilder=h['n'], t=h['t'] or None), live=False)
    if live and not neu:
        return dict(jetzt_fraese=dict(z='laeuft', titel='Livebild', name='', mappe=LIVE, datei='', wechsel=None), zeitraffer=None)
    return dict(jetzt_fraese={k: j.get(k) for k in ('z', 'titel', 'name', 'mappe', 'datei', 'wechsel')}, zeitraffer=zeitraffer(j.get('mappe')), live=live)


def _leise(weg, alter, sonst=None):
    try:
        d = _hol(weg, alter)
    except (ValueError, RuntimeError):
        return sonst
    return _ohne_projekt(d) if weg == '/api/mappen' else d


def _ohne_projekt(l):
    """the orders as the mill's service has them; those of a deleted or archived project count as archived (werkstatt_projekte.fort). Never the one that is being milled"""
    try:
        import werkstatt_projekte as PJ
        import werkstatt_projektfilm as PF
        weg = PJ.fort()
        if not weg or not isinstance(l, list):
            return l
        lauf = (_hol('/api/status', 20) or {}).get('lauf') or {}
        an = lauf.get('mappe') if lauf.get('status') in ('laeuft', 'gestartet', 'pause') else ''
        wo = lambda m: '' if m.get('archiviert') or m.get('id') == an or str(m.get('id')).startswith('hand/') else weg.get(PF._ordner(m)) or ''
        return [dict(m, archiviert=True, fort=w) if w else m for m in l for w in [wo(m)]]
    except (ValueError, RuntimeError, OSError, KeyError, LookupError, TypeError) as e:
        print('fraese ohne projekt: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
        return l


def stand():
    if not V.VIBEMILL:
        return dict(da=False, grund='einrichten')
    try:
        s = _hol('/api/status', 2)
    except (ValueError, RuntimeError):
        return dict(da=False, grund='fern')
    j = _jetzt(s, _leise('/api/mappen', 45, []) or [])
    j['warm'] = waerme()
    import werkstatt_fraesjob as J
    import werkstatt_opferstueck as OP
    return dict(da=True, jetzt=j, bett=OP.bett(), zweite=zweite(j.get('mappe'), j['z'] in ('laeuft', 'pause')), kamera=bool((s.get('ha') or {}).get('kamera')) and not J.ohne_strom(s))


def kameras():
    """which cameras look at the mill right now: its own and the iPad (the dashboard shows them small)"""
    if not V.VIBEMILL:
        return {}
    try:
        s = _hol('/api/status', 5)
    except (ValueError, RuntimeError):
        return {}
    import werkstatt_fraesjob as J
    l = s.get('lauf') or {}
    an = l.get('status') in ('laeuft', 'gestartet', 'pause')
    return dict(fraese=bool((s.get('ha') or {}).get('kamera')) and not J.ohne_strom(s), zweite=zweite(l.get('mappe'), an))


def folge(titel):
    """'Brett 2' before 'Brett 10'"""
    return [int(x) if n % 2 else x.casefold() for n, x in enumerate(re.split(r'(\d+)', str(titel or '')))]


# ---------------------------------------------------------------- orders on the same workpiece are one, above all when it is not turned over in between: they collapse into a single menu item
WEITER = re.compile(r'[\s·–—,_-]+(?:(?:nur\s+)?(?:(?:nach|aus|vor|fertig|rest|weiter)?(?:laser|fräs|fraes|gravier|bohr|schneid|schlicht|schrupp|schleif|putz)\w*|(?:nach|rest)arbeit\w*|gravur|widmung|fortsetzung)|(?:\d\s+)?(?:unter|ober|rück|rueck|vorder)seite)(?:\s+\d{1,2})?$', re.I)


def _stueck(m):
    """(project, workpiece, what this order adds to it: '' for the one it began with)"""
    name = str(m.get('werkstueck') or m.get('titel') or '').strip()
    s = WEITER.sub('', name).strip(' ·–—,-_')
    return (str(m.get('projekt') or ''), s.casefold(), re.sub(r'^\d\s+', '', name[len(s):].strip(' ·–—,-_'))) if len(s) > 3 and s != name else (str(m.get('projekt') or ''), name.casefold(), '')


def gruppen(roh):
    """vibemill's orders -> [[the one a workpiece began with, what goes on with it, ...]]. An order of the same name made later is another piece, not the same one"""
    nach, out = {}, []
    for m in roh:
        p, s, _ = _stueck(m)
        nach.setdefault((p, s, bool(m.get('archiviert') or m.get('ort') == 'archiv')), []).append(m)
    for l in nach.values():
        l.sort(key=lambda m: _datum(m.get('erstellt')))
        haupt, weiter = [m for m in l if not _stueck(m)[2]], sorted((m for m in l if _stueck(m)[2]), key=lambda m: folge(m.get('werkstueck') or m.get('titel')) if re.search(r'\d\s+\w*seite', str(m.get('werkstueck') or m.get('titel')), re.I) else [])
        out += [[m] for m in haupt[:-1]] + [haupt[-1:] + weiter]
    return out


def gruppe(mid):
    """the orders on the same workpiece as this one, the one it began with first -> [ids]"""
    return next(([m['id'] for m in g] for g in gruppen(_leise('/api/mappen', 45, []) or []) if any(m.get('id') == mid for m in g)), [mid])


def zusammen(teile):
    """[a piece as its page or the list shows it, one per order] -> one. Made once more out of new wood, what was put right on the first one no longer counts"""
    a = teile[0]
    for n, t in enumerate(teile):
        for j in t.get('jobs') or []:
            j.update(mappe=t['id'], bv=t.get('bv') or 0, **({'weiter': t['zusatz'][:1].upper() + t['zusatz'][1:]} if n and t.get('zusatz') else {}))
        if t.get('naechster'):
            t['naechster']['mappe'] = t['id']
    if len(teile) < 2:
        return a
    zaehlt = [t for t in teile if t is a or not a.get('neu') or t['rest']]
    n = [t['naechster'] for t in zaehlt if t.get('naechster')] if not a.get('frage') else []
    return dict(a, titel=WEITER.sub('', str(a['titel'])).strip() if a.get('zusatz') else a['titel'], jobs=[j for t in teile for j in t.get('jobs') or []], ids=[t['id'] for t in teile], stand=max(t['stand'] for t in teile),
                naechster=next((j for j in n if j['z'] == 'laeuft'), n[0] if n else None), frage=any(t.get('frage') for t in zaehlt), **{k: sum(t[k] for t in zaehlt) for k in ('fertig', 'gesamt', 'min', 'rest', 'aus')})


def reihen(alle):
    """what is open, then what is done, then the archive. In each, the pieces of one project stand together, in their own order; the project the mill is at and then the one with the newest piece come first"""
    fach = lambda m: (3 if m['alt'] else 1 if m['rest'] else 2, m['projekt'] or str(m['id']))
    neu, dran = {}, {fach(m) for m in alle if (m['naechster'] or {}).get('z') == 'laeuft'}
    for m in alle:
        neu[fach(m)] = max(neu.get(fach(m), 0), m['stand'])
    return sorted(alle, key=lambda m: (fach(m)[0], fach(m) not in dran, -neu[fach(m)], fach(m)[1], bool(m.get('nochmal')), folge(m['titel'])))          # (what is made once more waits until the others are through)


def stuecke():
    """all workpieces with their jobs, in the user's order"""
    if not V.VIBEMILL:
        return []
    import werkstatt_opferstueck as OP
    lauf = (_leise('/api/status', 4, {}) or {}).get('lauf') or {}
    return reihen([zusammen([_mappe(m, lauf, jobs=True) for m in g]) for g in gruppen([m for m in _leise('/api/mappen', 45, []) or [] if not OP.versteckt(m)])])          # (what gets a sacrificial piece ready stands with that piece)


def kurz():
    """the start page's line about the mill; None when there is no mill or it does not answer at once"""
    if not V.VIBEMILL:
        return None
    try:
        s = _hol('/api/status', 5)
    except (ValueError, RuntimeError):
        return None
    j = _jetzt(s, _leise('/api/mappen', 45, []) or [])
    return {k: j.get(k) for k in ('z', 'text', 'prozent', 'rest_min', 'um', 'wechsel', 'fraeser', 'nach', 'grund', 'titel', 'name', 'voll', 'nr', 'gesamt', 'wann', 'danach', 'schau')}


# ---------------------------------------------------------------- the bits the user owns
ARTEN = {'flach': 'Schaftfräser', 'kugel': 'Kugelfräser', 'kugel_konisch': 'Kugelfräser', 'v': 'Gravur', 'fase': 'Fase', 'maiskolben': 'Platine', 'bohrer': 'Bohrer', 'gewinde': 'Gewinde'}


def katalog():
    """every bit the catalogue knows, and how many of each the user has; {} where that list is kept elsewhere"""
    d = _leise('/api/bits/katalog', 20, None) if V.VIBEMILL else None
    return [dict(id=t['id'], name=re.sub(r'^Makera\s+', '', str(t['name'])), art=ARTEN.get(t.get('typ'), 'Werkzeug'), d=t.get('d'), l=t.get('l'), dose=t.get('dose') or '', fuer=t.get('fuer') or [], marke=t.get('hersteller') or '', anzahl=t.get('anzahl') or 0) for t in d['fraeser']] if d and d.get('schreibbar') else []


def setze_fraeser(ident, anzahl):
    V._call('POST', '/api/bits/setzen', dict(fraeser=ident, anzahl=anzahl))
    for k in [k for k in _merk if '/api/bits' in str(k)]:
        _merk.pop(k, None)


def bestand():
    if not V.VIBEMILL:
        return []
    out = []
    for b in _leise('/api/bits', 20, []) or []:
        if b.get('status') == 'vorgeschlagen':
            continue
        out.append(dict(id=b.get('id'), name=re.sub(r'^Makera\s+', '', str(b.get('name') or '')), art=ARTEN.get(b.get('typ'), 'Werkzeug'), d=b.get('d'), dose=b.get('dose') or '', holz=bool(b.get('holz')),
                        anzahl=b.get('anzahl') or 0, z=b.get('zustand') or '', kommt=b.get('status') == 'bestellt', gemeldet=len(b.get('gemeldet') or [])))
    return sorted(out, key=lambda b: (b['kommt'], b['anzahl'] == 0, b['art'], -(b['d'] or 0)))


# ---------------------------------------------------------------- a project's own workpieces
def projekt(db, pid):
    """the folders vibemill has under this project's name, with every job"""
    if not V.VIBEMILL:
        return []
    name = V.project_name(db, pid).lower()
    s = _leise('/api/status', 4, {}) or {}
    return reihen([zusammen([_mappe(m, s.get('lauf'), jobs=True) for m in g]) for g in gruppen([m for m in _leise('/api/mappen', 45, []) or [] if V.safe(m.get('projekt')).lower() == name])])


# ---------------------------------------------------------------- the owner's orders that move nothing
def tat(was, d):
    if was == 'bruch':          # the user's report that one is gone; vibemill hands it to the session that keeps the stock
        V._call('POST', '/api/bits/verbraucht', dict(fraeser=str(d.get('id') or '')[:80], grund='verbraucht' if d.get('grund') == 'verbraucht' else 'gebrochen'))
        _vergiss('/api/bits')
        return bestand()
    if was == 'gesehen':          # (the user's x on the finished job)
        ablegen()
        return stand()
    if was == 'spaeter':          # (the user's x on what was offered as the next one: not again until there is a new version of it)
        import werkstatt_fraesjob as J
        J.nicht_jetzt(str(d.get('mappe') or ''))
        return stand()
    raise ValueError('Das gibt es hier nicht.')


def _roh(weg, zeit=15):
    """bytes from vibemill -> (type, bytes)"""
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(V.VIBEMILL + weg, timeout=zeit) as r:
            return r.headers.get('Content-Type') or 'application/octet-stream', r.read()
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise LookupError('Gerade kein Bild.') from e


def kamera():
    m = _merk.setdefault('kamera', dict(t=0, d=None))
    if not m['d'] or time.time() - m['t'] > .8:
        m.update(d=_roh('/api/ha/kamera'), t=time.time())
    return m['d']


def bild(mappe, name):
    """a workpiece's result picture; only of a folder in vibemill's list, never of the photo corner (hand/)"""
    if '@' in str(mappe):          # (an earlier version of it)
        import werkstatt_fassungen
        return werkstatt_fassungen.bild(mappe, name)
    if not V.VIBEMILL or not BILDTEIL.fullmatch(str(name or '')) or str(mappe).startswith('hand/') or not any(m.get('id') == mappe for m in _leise('/api/mappen', 300, []) or []):
        raise LookupError('Dieses Bild gibt es nicht.')
    typ, b = _roh('/api/mappe/bild?mappe=%s&name=%s' % (quote(mappe, safe=''), quote(name, safe='')))
    if not typ.startswith('image/'):
        raise LookupError('Dieses Bild gibt es nicht.')
    return typ, b


def pdf(mappe):
    if str(mappe).startswith('hand/') or not any(m.get('id') == mappe for m in _leise('/api/mappen', 300, []) or []):
        raise LookupError('Diese Anleitung gibt es nicht.')
    return _roh('/api/mappe/pdf?mappe=' + quote(mappe, safe=''), 40)


def heft(mappe):
    """its instructions as pages to view inside the app -> {seiten, v}. A PDF in a tab of its own is requested twice on Android, the second time without the login, which shows "not paired" """
    typ, b = pdf(mappe)
    v = hashlib.sha256(b).hexdigest()[:16]
    f = ABLAGE.zwischen('anleitungen', v, 'heft.pdf')
    if not f.is_file():
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_name('.%x.pdf' % threading.get_ident())
        t.write_bytes(b)
        t.replace(f)
    n = re.search(r'^Pages:\s+(\d+)', subprocess.run(['pdfinfo', str(f)], capture_output=True, text=True, timeout=20).stdout, re.M)
    if not n:
        raise RuntimeError('Die Anleitung lässt sich nicht lesen.')
    seiten = min(int(n[1]), 80)
    threading.Thread(target=lambda: [heftseite(v, i) for i in range(1, seiten + 1)], daemon=True).start()          # (the user scrolls: the next ones are already there)
    return dict(seiten=seiten, v=v)


_blatt = threading.Lock()


def heftseite(v, n):
    """one page as a picture, as sharp as the phone's screen; made once"""
    o = ABLAGE.zwischen('anleitungen', v) if re.fullmatch(r'[0-9a-f]{16}', str(v)) else None
    if not o or not (o / 'heft.pdf').is_file() or not 1 <= int(n) <= 80:
        raise LookupError('Diese Seite gibt es nicht.')
    f = o / ('%d.jpg' % int(n))
    with _blatt:
        if not f.is_file():
            subprocess.run(['nice', '-n', '10', 'pdftoppm', '-f', str(int(n)), '-l', str(int(n)), '-singlefile', '-scale-to-x', '1440', '-scale-to-y', '-1', '-jpeg', '-jpegopt', 'quality=84', str(o / 'heft.pdf'), str(o / ('.%d' % int(n)))],
                           capture_output=True, timeout=60)
            t = o / ('.%d.jpg' % int(n))
            if not t.is_file():
                raise LookupError('Diese Seite gibt es nicht.')
            t.replace(f)
    return 'image/jpeg', f.read_bytes()

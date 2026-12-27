"""vibeFab: a mill job that stopped before its end continues from there. This is the normal procedure and nobody has to think of it; it happens deterministically, for example after a motor fault late in a long job.

  merk(s)              every few seconds with the mill's state: a job that has the mill is remembered with its place; when it stands before its end, that is written down (halte.json), for good
  stand(l)             what is known of the stop of this run: {z, prozent, datei, min, text}, or None. z: 'baut' · 'da' · 'geht' (stopped by the user with a button) · 'nein' (text says why)
  machen(mid, datei)   the rest as a job of its own, behind the one that stopped, in a new version of the order: checked by all rules, loaded onto the mill. The board stays, the first touch-off holds
  rest_von(datei, da)  '03b_vorne_planen_rest.nc' -> '03_vorne_planen.nc'
  teil(mid, datei)     how far a stopped job got

A fault makes the rest by itself. Where the user pressed stop, it waits for confirmation, since there may have been a reason. How the program is built and proven: nc_rest.py."""
import datetime
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

import nc_rest as NC
import werkstatt_ablage as ABLAGE
import werkstatt_abschluss as AB
import werkstatt_fraese as F

AKTIV = ('gestartet', 'laeuft', 'pause')
NAME = re.compile(r'^(\d+)([b-z])_(.+)_rest\.nc$', re.I)
FRISCH = 14 * 86400          # (s) so long a stopped job can go on
STUMM = ('ausstehend', 'wartet_auf', 'grund', 'sitzung', 'rechnen')          # (a job that was worked out from what was measured is no longer waited for)
_lock = threading.RLock()
_vor, _los = {}, {}


# ---------------------------------------------------------------- what is written down
def _lies():
    try:
        return dict(json.loads(ABLAGE.werkstatt('halte.json').read_text(encoding='utf-8')))
    except (OSError, ValueError, TypeError):
        return {}


def _schreib(k, **neu):
    with _lock:
        d = _lies()
        d[k] = dict(d.get(k) or {}, **neu)
        f = ABLAGE.werkstatt('halte.json')
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_suffix('.tmp')
        t.write_text(json.dumps(dict(sorted(d.items(), key=lambda q: q[1].get('t') or 0)[-200:]), ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(t, f)
        return d[k]


def _weg(k):
    with _lock:
        d = _lies()
        if d.pop(k, None):
            f = ABLAGE.werkstatt('halte.json')
            t = f.with_suffix('.tmp')
            t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
            os.replace(t, f)


def _k(mid, datei):
    return '%s|%s' % (str(mid or '').rsplit('/', 1)[-1], datei)          # (an order keeps its name when it goes into the archive)


def halt(mid, datei, gestartet=None):
    h = _lies().get(_k(mid, datei))
    return h if h and time.time() - h['t'] < FRISCH and (gestartet is None or abs((h.get('gestartet') or 0) - gestartet) < 5) else None


# ---------------------------------------------------------------- watching
def _platz(s):
    l, v = s.get('lauf') or {}, s.get('verbindung') or {}
    f = l.get('fortschritt') or {}
    if l.get('status') not in AKTIV or f.get('datei') != l.get('datei') or f.get('mappe') != l.get('mappe') or not f.get('zeile') or (f.get('zeit') or 0) < (l.get('gestartet_um') or 0):
        return None
    ort = [v.get(a) for a in 'xyz'] if v.get('frisch') and all(isinstance(v.get(a), (int, float)) for a in 'xyz') else None
    return dict(mid=l['mappe'], datei=l['datei'], gestartet=l.get('gestartet_um') or 0, zeile=int(f['zeile']), prozent=f.get('prozent'), ort=ort, karte=bool(l.get('nc')), bit=v.get('werkzeug'))


def merk(s):
    """-> the stop that has just been written down, or None"""
    l, v, p = s.get('lauf') or {}, s.get('verbindung') or {}, _platz(s)
    alarm = v.get('frisch') and v.get('zustand') == 'Alarm'
    with _lock:
        alt = _vor.get('p')
        if p and not alarm and not F.unterbrochen(s):          # (in the middle of it: where it is)
            _vor['p'] = p if p['ort'] or not alt or alt['gestartet'] != p['gestartet'] else dict(p, ort=alt['ort'])
            h = halt(p['mid'], p['datei'], p['gestartet'])
            if h and v.get('auftrag_laeuft') and p['zeile'] > h['zeile'] + 500 and not (h.get('rest') or {}).get('datei'):          # (it did go on after all)
                _weg(_k(p['mid'], p['datei']))
            return None
        if p:          # (it stands. The place told now is the place it stands at, unless it has been switched off since)
            war = alt if alt and alt['gestartet'] == p['gestartet'] else None
            x, warum = p if alarm or not war else war, 'stoerung' if alarm else 'aus'
        elif alt and l.get('status') != 'fertig' and v.get('frisch'):          # (it is gone from the mill, and not because it was done)
            x, warum = alt, 'ende'
        else:
            if l.get('status') == 'fertig':
                _vor.pop('p', None)
            return None
        k = _k(x['mid'], x['datei'])
        da = _lies().get(k)
        if da and abs((da.get('gestartet') or 0) - x['gestartet']) < 5:
            _vor.pop('p', None)
            return None
        import werkstatt_halt as HA
        g = HA.grund(s) if alarm else {}
        _vor.pop('p', None)
        return _schreib(k, **x, t=round(min(time.time(), (((s.get('lauf') or {}).get('fortschritt') or {}).get('zeit') or 9e9) + 5)), titel=v.get('halt') or '' if alarm else '', selbst=g.get('wer') == 'du' or warum == 'ende', rest=None)


def steht(l):
    """has this very run broken off? Then it goes on as its rest, never by itself"""
    return bool(l and l.get('mappe') and halt(l['mappe'], l.get('datei'), l.get('gestartet_um') or 0))


def _raeum(s):
    """the mill is ready again and vibemill still calls the job a pause: nothing else could be started. It is over"""
    if F.unterbrochen(s) and steht(s.get('lauf')) and time.time() - _vor.get('raeum', 0) > 60:
        _vor['raeum'] = time.time()
        F.V._call('POST', '/api/lauf/ende', {}, timeout=10, tries=1)
        F._vergiss('/api/status')


def waechter():
    def runde():
        while True:
            try:
                s = F._leise('/api/status', 3) or {}
                merk(s)
                _raeum(s)
                for h in list(_lies().values()):          # (also one a restart of this server fell into)
                    if time.time() - h['t'] < FRISCH and not h.get('selbst') and not h.get('rest') and _k(h['mid'], h['datei']) not in _los:
                        beginne(h['mid'], h['datei'])
            except Exception as e:
                print('rest: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
            time.sleep(3)
    threading.Thread(target=runde, name='rest', daemon=True).start()


# ---------------------------------------------------------------- names
def rest_von(datei, da):
    m = NAME.match(str(datei or ''))
    return next((d for d in da if m and d.lower() == ('%s_%s.nc' % (m[1], m[3])).lower()), None)


def ist_rest(datei):
    return bool(NAME.match(str(datei or '')))


def _name(datei, da):
    m = NAME.match(datei)          # (a rest that stopped too: the rest of the same job)
    nr, wort = (m[1], m[3]) if m else re.match(r'(\d+)[a-z]?_(.+)\.nc$', datei, re.I).groups()
    belegt = {x[1].lower() for x in (re.match(r'%s([a-z])_' % nr, d, re.I) for d in da) if x}
    ab = m[2].lower() if m else 'a'
    return '%s%s_%s_rest.nc' % (nr, next(c for c in 'bcdefghijklmnopqrstuvwxyz' if c > ab and c not in belegt), wort)


def liste(m):
    """{rest: its job} of an order"""
    da = [j.get('datei') for j in m if j.get('datei')]
    return {d: v for d in da for v in [rest_von(d, da)] if v}


# ---------------------------------------------------------------- the pages
def stand(l):
    h = halt(l.get('mappe'), l.get('datei'), l.get('gestartet_um'))
    return zeig(h) if h else None


def zeig(h):
    r, k = h.get('rest') or {}, _k(h['mid'], h['datei'])
    out = dict(mappe=h['mid'], prozent=round(h.get('prozent') or 0), datei=r.get('datei'), min=r.get('min'), text=r.get('text') or '', job=h['datei'])
    return dict(out, z='da' if r.get('datei') else 'nein' if r.get('text') else 'baut' if k in _los or not h.get('selbst') else 'geht')


def teil(mid, datei):
    h = halt(mid, datei)
    return round(h.get('prozent') or 0) if h else None


# ---------------------------------------------------------------- building
def beginne(mid, datei):
    k = _k(mid, datei)
    with _lock:
        if k in _los:
            return
        _los[k] = time.time()

    def los():
        import werkstatt_rechenbuch as RB
        try:
            with RB.mit('Weiterfräsen vorbereiten', datei, ''):
                machen(mid, datei)
        except Exception as e:
            print('rest %s: %s: %s' % (k, type(e).__name__, str(e)[:500]), flush=True)
            _schreib(k, rest=dict(text=str(e)[:260] if isinstance(e, (ValueError, RuntimeError)) else 'Der Rest ließ sich nicht vorbereiten.', t=round(time.time())))
        finally:
            _los.pop(k, None)
            F._vergiss('/api/mappen')
    threading.Thread(target=los, daemon=True, name='rest-bau').start()


def nochmal(mid, datei):
    """the user asks for it (a manual stop), or once more after it did not work"""
    if not halt(mid, datei):
        raise LookupError('Dieser Job ist nicht mittendrin stehen geblieben.')
    _schreib(_k(mid, datei), rest=None, selbst=False)
    beginne(mid, datei)


def _durchmesser(m, bit):
    import werkstatt_fraesjob as J
    voll = J._frisch('/api/mappe?id=' + J.q(m['id']), 30, 40) or {}          # (the short list has no measures)
    return float(next((w['d'] for j in J._jobs(voll) for w in j.get('werkzeuge') or [] if isinstance(w, dict) and w.get('t') == bit and w.get('d')), None) or next((b['d'] for b in m.get('bits') or [] if b.get('t') == bit and b.get('d')), 0))


def blatt(d, datei, neu, raus=()):
    """einrichten.json with the rest in it: the same board, the same place touched off, the height of the first time. The surfaces later jobs touch off on are the rest's now: it makes them, or goes over them again"""
    d = json.loads(json.dumps(d))
    alle = d.get('dateien') or {}
    if datei not in alle:
        raise ValueError('Zu diesem Job gibt es kein Blatt.')
    ein = lambda e: e.get('blatt') if isinstance(e.get('blatt'), dict) else e
    e = alle[datei]
    for x in (e, ein(e)):
        for k in STUMM:
            x.pop(k, None)
    r = json.loads(json.dumps(e))
    ein(r)['rest_von'] = datei
    for n, x in alle.items():
        z = ein(x).get('z0_flaeche') if isinstance(x, dict) else None
        if n != datei and isinstance(z, dict) and z.get('von') in (datei, *raus):
            z['von'] = neu
    d['dateien'] = {}
    for n, x in alle.items():
        d['dateien'][n] = x
        if n == datei:
            d['dateien'][neu] = r
    return d


def _flaechen(d, datei, raus=()):
    """where later jobs touch off on what this one has made, or a rest of it that makes room for ours: [(x, y, z)]"""
    aus = []
    for n, e in (d.get('dateien') or {}).items():
        b = e.get('blatt') if isinstance(e, dict) and isinstance(e.get('blatt'), dict) else e
        z = b.get('z0_flaeche') if isinstance(b, dict) else None
        if isinstance(z, dict) and z.get('von') in (datei, *raus) and len(b.get('antaststelle') or []) == 2:
            p = (float(b['antaststelle'][0]), float(b['antaststelle'][1]), float(z['z']))
            if p not in aus:
                aus.append(p)
    return aus


def im_original(text, zeile):
    """A job that follows the measured height of the board runs as a copy: its long moves are cut into short ones, so the copy counts other lines than the program. -> the program's line to a line of the copy.
    The cuts depend on nothing but the length of a move (vibemill/hoehe.py): the same function, without any height, says which line became which"""
    import importlib.util
    s = importlib.util.spec_from_file_location('vibemill_hoehe', Path(__file__).resolve().parents[1] / 'vm' / 'vibemill' / 'hoehe.py')
    hoehe = importlib.util.module_from_spec(s)
    s.loader.exec_module(hoehe)
    zu = hoehe.korrigieren(text, lambda x, y: 0.0)[1]
    return next((a for a in sorted(zu) if zu[a] >= zeile), max(zu))


def bauplan(h, m, text, d, raus=()):
    """the program and what is to be said of it, proven right, or a ValueError. h['hoehe']: it followed the measured height of the board. The rest is made out of the program as it was written, and keeps the sheet that asks for
    that height: at its start the mill's service lays the same measured map under it, without probing anew (brettcheck.karte_uebernehmbar)"""
    b = NC.lies(text)['b']
    zeile = im_original(text, h['zeile']) if h.get('hoehe') else h['zeile']
    if h.get('ort'):
        zeile = NC.stelle(b, zeile, *h['ort'][:2 if h.get('hoehe') else 3])
    wz = next((q[8] for q in reversed(b) if q[0] <= zeile - 1), 0)
    dm, fl = _durchmesser(m, wz), _flaechen(d, h['datei'], raus)
    wann, titel = time.strftime('%d.%m.%Y %H:%M', time.localtime(h['t'])), str(m.get('titel') or '')
    for a, b_ in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('Ä', 'Ae'), ('Ö', 'Oe'), ('Ü', 'Ue'), ('ß', 'ss'), ('–', '-')):          # (the mill's own file: plain letters)
        titel = titel.replace(a, b_)
    if fl and not dm:
        raise ValueError('Von diesem Fräser fehlt der Durchmesser.')
    r = NC.bauen(text, zeile, fl, dm, re.sub(r'[^\x20-\x7e]', '', titel), wann)
    nein = NC.pruefe(text, r['text'], r, fl, dm)
    if nein:
        raise ValueError(nein[0])
    return r


def machen(mid, datei):
    import brett_loecher as BL
    import werkstatt_fraesjob as J
    import werkstatt_verlegen as VL
    h, k = halt(mid, datei), _k(mid, datei)
    m = VL._mappe(mid)
    da = [j['datei'] for j in J._jobs(m)]
    if datei not in da:
        raise ValueError('Diesen Job gibt es nicht mehr.')
    raus = [d for d, v in liste(J._jobs(m)).items() if v == datei]
    for j in J._jobs(m):          # (made elsewhere in the meantime, and nothing keeps it from starting? One that waits for the very job it goes on with never would: it makes room for ours)
        if j['datei'] in raus and F._datum(m.get('erstellt') or '') > h['t'] - 60 and not j.get('ausstehend') and (j.get('sperre') or {}).get('datei') != datei:
            return _schreib(k, rest=dict(datei=j['datei'], min=_min(m, j['datei']), t=round(time.time())))
    raus = [j['datei'] for j in J._jobs(m) if j['datei'] in raus and not j.get('gefraest') and not halt(mid, j['datei'])]
    if not re.match(r'\d+[a-z]?_.+\.nc$', datei, re.I) or mid.startswith('hand/'):
        raise ValueError('Dieser Job ist kein Teil einer Reihe. Starte ihn neu.')
    h = dict(h, hoehe=bool(h.get('karte') and _karte(m, datei)))
    q = BL.weg(m)
    if not q or not (F.V.NAS / q / 'einrichten.json').is_file():
        raise ValueError('Der Ordner dieses Auftrags ist nicht zu finden.')
    alt = F.V.NAS / q
    d = json.loads((alt / 'einrichten.json').read_text(encoding='utf-8'))
    r = bauplan(h, m, (F.V.NAS / 'CNC' / mid / 'makera' / datei).read_text(encoding='utf-8', errors='surrogateescape'), d, raus)
    neu, _ = VL._naechster(alt)
    name = _name(datei, [x for x in da if x not in raus])
    satz = 'Nach dem Halt bei %d %% geht es mit %s weiter' % (round(h.get('prozent') or 0), name)
    neu.mkdir(parents=True)
    try:
        for f in alt.iterdir():
            if f.is_dir():
                shutil.copytree(f, neu / f.name)
            elif f.name not in ('VERALTET.md', 'einrichten.json', *raus):
                shutil.copyfile(f, neu / f.name)
        (neu / name).write_text(r['text'], encoding='utf-8', errors='surrogateescape', newline='\n')
        (neu / 'einrichten.json').write_text(json.dumps(AB.luecken(alt, blatt(dict(d, dateien={n: x for n, x in d['dateien'].items() if n not in raus}), datei, name, raus)), ensure_ascii=False, indent=1), encoding='utf-8')
        e = neu / 'EINRICHTEN.md'
        if e.is_file():
            z = [x for x in e.read_text(encoding='utf-8').splitlines() if not any(n in x for n in raus)]
            i = next((i for i, x in enumerate(z) if x.startswith('# ')), -1)
            z[i + 1:i + 1] = ['', '> **Fortgesetzt am %s in vibeFab:** %s. Lass das Brett liegen, die Höhe der ersten Antastung gilt weiter.' % (datetime.date.today().strftime('%d.%m.%Y'), satz), '']
            e.write_text('\n'.join(z) + '\n', encoding='utf-8')
        b = AB.bereit(neu)
    except Exception:
        shutil.rmtree(neu, ignore_errors=True)
        raise
    if b['fehlt']:
        shutil.rmtree(neu, ignore_errors=True)
        raise ValueError('So geht es nicht: ' + AB.knapp(b['fehlt'][0]))
    (alt / 'VERALTET.md').write_text('Gilt nicht mehr: %s. Es gilt `%s`.\n' % (satz, neu.name), encoding='utf-8')
    F._vergiss('/api/mappen')
    _schreib(k, rest=dict(datei=name, min=max(1, round(r['sek'] / 60)), anteil=r['anteil'], art=r['art'], ab=r['ab'], zeile=r['zeile'], t=round(time.time())))
    print('rest: %s geht mit %s weiter (ab Zeile %d, %s, noch %d min)' % (k, name, r['ab'], r['art'], r['sek'] / 60), flush=True)
    AB.laden(mid, jetzt=True, dateien=[name])          # (wanted as soon as the mill can take it, not at night. Matched by name: one of the same name may be waiting already, and that is the old one)


def _karte(m, datei):
    """was the height of the board followed in this job?"""
    import werkstatt_fraesjob as J
    voll = J._frisch('/api/mappe?id=' + J.q(m['id']), 30, 40)
    return bool(next((j.get('blatt') or {} for j in J._jobs(voll) if j.get('datei') == datei), {}).get('z_bezug'))


def _min(m, datei):
    import werkstatt_fraesjob as J
    j = next((j for j in J._jobs(m) if j.get('datei') == datei), {})
    return round(J._sekunden(j) / 60)

"""vibeFab: what the user's own hands do: pouring, gluing, soldering, putting together. For epoxy steps the user confirms that the step is done, then a timer runs until it will have cured, with the option to go on to the next step at any time; manual work can also be recorded with time-lapse films from a tablet or other device.

A step has one name everywhere (ident):
  f|<order>|<file>     a step between two jobs of an order at the mill: a file of its own there, the engine keeps what is confirmed and holds the next job back (v10/vm/vibemill/app/mappen.py)
  p|<project>|<key>    any other step of a project (werkstatt_ablauf.py says which there are); what is confirmed lies in the project's hand.json

  stand(ident)               the step for its page: what to do, what to mix, how long it still takes, how much of it is filmed
  tat(was, d)                erledigt (the clock begins) · fest (hard enough: the clock ends) · zurueck · film_an · film_aus
  laeuft()                   everything that hardens or dries right now, in all projects: for the start page
  waechter()                 notifies the phone when it is over
  bild(ident, jpeg)          a picture of the time lapse; film() which step is being filmed; serien(folder), bildweg(...) the recordings for the project's film (werkstatt_projektfilm.py)"""
import json
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F
import werkstatt_mischung as MI

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'hand_film.json'
TISCH = 'tisch'          # (what a picture of a hand step says instead of an order's folder)
ORT = 'handarbeit'          # (below a project's films: one folder per step, <time>__<step>.jpg as the mill's recordings are named)
STILLE = 15 * 60          # (s) no picture for so long: nobody films any more
WORT = {'steht': ('Steht', 'Zeit ist um'), 'zieht an': ('Zieht an', 'Klebt nur noch'), 'trocknet': ('Trocknet', 'Trocken'), 'kühlt ab': ('Kühlt ab', 'Kalt'), 'härtet': ('Härtet', 'Ausgehärtet')}
KEY = re.compile(r'[a-z0-9][a-z0-9-]{0,39}')
_lock, _film = threading.RLock(), dict(d=None, n=0, t=0.0)


def teile(ident):
    a = str(ident or '').split('|', 2)
    if len(a) != 3 or a[0] not in 'fp' or a[0] == 'p' and (not re.fullmatch(r'[0-9a-f]{20}', a[1]) or not KEY.fullmatch(a[2])) or a[0] == 'f' and a[1].startswith('hand/'):
        raise LookupError('Diesen Schritt gibt es nicht.')
    return a


def _z(s):
    """'2026-12-26 14:30' -> seconds"""
    try:
        return time.mktime(time.strptime(str(s).replace('T', ' ')[:16], '%Y-%m-%d %H:%M'))
    except (ValueError, OverflowError):
        return None


def uhr(e, wort=''):
    """how long it still takes, from what the user confirmed ({zeit, fest_ab, fest_von_hand | von_hand}) -> {von, bis, wort, fertig} or None when it takes no time"""
    von, bis = _z((e or {}).get('zeit')), _z((e or {}).get('fest_ab'))
    if von is None or bis is None or bis <= von:
        return None
    return dict(von=round(von), bis=round(bis), wort=wort if wort in WORT else 'härtet', fertig=bis <= time.time())


# ---------------------------------------------------------------- the steps of a project
def _lies(pid):
    try:
        d = json.loads((ABLAGE.projekt(pid, 'hand.json')).read_text(encoding='utf-8'))
        return d if isinstance(d.get('erledigt'), dict) else dict(erledigt={})
    except (OSError, ValueError):
        return dict(erledigt={})


def _schreib(pid, d):
    f = ABLAGE.projekt(pid, 'hand.json')
    f.parent.mkdir(parents=True, exist_ok=True)
    t = f.with_suffix('.neu')
    t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    t.replace(f)


def erledigt(pid):
    """{step: {zeit, fest_ab, fest_von_hand, titel, wort}} the user has confirmed in this project"""
    return _lies(pid)['erledigt']


def _schritt(pid, k):
    import werkstatt_ablauf as AL
    s = next((s for s in AL.schritte(pid) if s['k'] == k), None)
    if not s:
        raise LookupError('Diesen Schritt gibt es nicht mehr.')
    return s


def projektname(ident):
    """the folder below Projects/ this step belongs to"""
    art, wer, _ = teile(ident)
    if art == 'p':
        import werkstatt_dateien as D
        n = next((n for n, x in D._projekte().items() if x['pid'] == wer), None)
        return n or ABLAGE.ordnername(wer)
    import werkstatt_projektfilm as PF
    m = next((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') == wer), None)
    if not m:
        raise LookupError('Diesen Auftrag gibt es nicht mehr.')
    return PF._ordner(m)


def mischen(material, mischung='', nach=''):
    """what is weighed out, for the picture of the cup: [{was, menge, einheit}] in the order it goes in, or None"""
    l = [dict(was=dict(harz='Harz', pigment='Farbe', haerter='Härter')[x['rolle']], name=x.get('name') or '', menge=x['menge'], einheit=x.get('einheit') or 'g')
         for r in ('harz', 'pigment', 'haerter') for x in material or [] if x.get('rolle') == r and isinstance(x.get('menge'), (int, float))]
    return dict(teile=l, mischung=str(mischung or '').replace(':', ' : '), nach='Volumen' if nach == 'volumen' else 'Gewicht') if sum(x['was'] == 'Harz' for x in l) else None


def stand(ident):
    art, wer, was = teile(ident)
    if art == 'f':
        import werkstatt_fraesjob as FJ
        j = FJ.job(wer, was)
        if not j.get('tisch'):
            raise LookupError('Das ist kein Schritt von Hand.')
        return dict(j['tisch'], ident=ident, titel=j['name'], projekt=j['titel'])
    s, e = _schritt(wer, was), erledigt(wer).get(was)
    import werkstatt_fraesjob as FJ
    out = dict(ident=ident, titel=s['titel'], projekt=projektname(ident).replace('_', ' '), art=s['art'], ort='Am Tisch', abnehmen=False, parallel=False, topf_min=s.get('topf_min'), haerten_h=FJ._punkt(s['warten_h']) if s.get('warten_h') else None,
               schritte=[dict(a='li', n=i, t=t) for i, t in enumerate(s['schritte'], 1)], material=[dict(t=x['name'], menge='%s %s' % (MI.zahl(x['menge']), x['einheit']) if x.get('menge') else '', k=x.get('hinweis') or '', r=x.get('rolle') or '') for x in s.get('material') or []],
               mix=mischen(s.get('material'), s.get('mischung'), s.get('mischung_nach')), mischung=str(s.get('mischung') or '').replace(':', ' : '), nach='Volumen' if s.get('mischung_nach') == 'volumen' else 'Gewicht', teile=s.get('teile') or [], dauer_min=s.get('dauer_min'), wort=s.get('wartet') or '')
    if e:
        out.update(erledigt=dict(wann=FJ._wann(e['zeit']), fest=str(e['fest_ab']) <= time.strftime('%Y-%m-%d %H:%M'), ab=FJ._wann(e['fest_ab'])), uhr=uhr(e, s.get('wartet') or ''))
    out['film'] = gefilmt(ident)
    out.update(platine=_platine(wer) if s['art'] == 'loeten' else None, montage=_montage(wer, was))
    return out


def _platine(pid):
    import werkstatt_loeten
    return werkstatt_loeten.bild(pid)


def _montage(pid, k):
    """what the step puts together, for the 3D beside it (VibeDrei.montage): {frage: where the shape is, da: names of what is there already, neu: [[names of what comes in together], ...] one after the other, weg: {first name: from which side}} or None"""
    import cad_history as cad
    import werkstatt_ablauf as AL
    alle = {s['k']: s for s in AL.schritte(pid)}
    s, davor = alle.get(k) or {}, set()

    def zurueck(q):
        for b in (alle.get(q) or {}).get('braucht') or []:
            if b in alle and b not in davor:
                davor.add(b)
                zurueck(b)
    zurueck(k)
    schon = {t for b in davor for t in [*(alle[b].get('teile') or []), *(alle[b].get('roh') or [])]}
    hier = [*(s.get('teile') or []), *(s.get('roh') or [])]
    if not hier:
        return None
    with P.database() as db:
        rid, doc = cad.rev(db, pid)
        parts = (doc or {}).get('parts') or {}
        import werkstatt_einlage as EIN
        mit = {w: [k for s in f['stufen'] for k in s['teile']] for w, f in EIN.folge(db, pid, rid, doc).items()}          # (what was poured into a part belongs to it from then on)
    neu = [t for t in hier if t not in schon]
    name = lambda t: str((parts.get(t) or {}).get('name') or '')
    weg = {}
    for t in neu:          # (which way it goes in, where the design says so: from the side its fastening points away to)
        m = next((m for m in (parts.get(t) or {}).get('mates') or [] if isinstance(m, dict) and m.get('primary') and isinstance(m.get('axis'), list)), None)
        if m:
            weg[name(t)] = [float(v) for v in m['axis'][:3]]
    neu.sort(key=lambda t: sum(1 for m in (parts.get(t) or {}).get('mates') or [] if isinstance(m, dict) and m.get('part') in neu))          # (what the others sit on comes first)
    alle_ = lambda l: [n for n in dict.fromkeys(name(q) for t in l for q in (t, *mit.get(t, ()))) if n]
    da = alle_(schon)
    gruppen = [g for t in neu for g in [[n for n in alle_([t]) if n not in da]] if g]
    if not da and gruppen:          # (something has to lie there first)
        da, gruppen = gruppen[0], gruppen[1:]
    return dict(frage='&ganz=' + quote(projektname('p|%s|%s' % (pid, k)), safe=''), da=da, neu=gruppen, weg=weg)


def tat(was, d):
    ident = str(d.get('ident') or '')
    if was == 'film_an':
        return dict(film=an(ident, str(d.get('geraet') or '')), hand=stand(ident))
    if was == 'film_aus':
        aus(ident)
        return dict(film=None, hand=stand(ident))
    art, pid, k = teile(ident)
    if was not in ('erledigt', 'fest', 'zurueck'):
        raise ValueError('Das gibt es hier nicht.')
    if art == 'f':
        import werkstatt_fraesjob as FJ
        FJ.tat('tisch', dict(d, mappe=pid, datei=k, aktion=was))
    else:
        s, jetzt = _schritt(pid, k), time.strftime('%Y-%m-%d %H:%M')
        with _lock:
            alles = _lies(pid)
            e = alles['erledigt']
            if was == 'erledigt':
                e[k] = dict(zeit=jetzt, fest_ab=time.strftime('%Y-%m-%d %H:%M', time.localtime(time.time() + 3600 * float(s.get('warten_h') or 0))), titel=s['titel'], wort=s.get('wartet') or '')
            elif was == 'fest':
                if k not in e:
                    raise ValueError('Tippe erst auf „Erledigt“.')
                e[k].update(fest_ab=min(e[k]['fest_ab'], jetzt), fest_von_hand=True)
            elif (e.get(k) or {}).get('fest_von_hand'):          # (not that hard after all: the clock goes on where it was)
                e[k].update(fest_ab=time.strftime('%Y-%m-%d %H:%M', time.localtime((_z(e[k]['zeit']) or time.time()) + 3600 * float(s.get('warten_h') or 0))))
                e[k].pop('fest_von_hand')
            else:
                e.pop(k, None)
            _schreib(pid, alles)
    if was == 'erledigt':
        aus(ident)
    if was != 'erledigt':
        import werkstatt_meldungen as MD
        MD.gesehen('hart|' + ident)
    return dict(hand=stand(ident))


# ---------------------------------------------------------------- what hardens right now
def _alle():
    """every step anywhere that was confirmed and takes its time: [{ident, titel, projekt, von, bis, wort, von_hand, url}], over ones of the last hours too"""
    l = []
    for m in F._leise('/api/mappen', 10, []) or []:
        if not m.get('id') or str(m['id']).startswith('hand/'):
            continue
        for j in m.get('jobs') or []:
            u = uhr(j.get('erledigt') if isinstance(j.get('erledigt'), dict) else None, j.get('wartet') or '') if j.get('extern') else None
            if u:
                l.append(dict(u, ident='f|%s|%s' % (m['id'], j['datei']), titel=str(j.get('titel') or ''), projekt=str(m.get('titel') or ''), von_hand=bool(j['erledigt'].get('von_hand'))))
    for f in ABLAGE.EIGEN.glob('*/hand.json'):
        if not re.fullmatch(r'[0-9a-f]{20}', f.parent.name):
            continue
        for k, e in erledigt(f.parent.name).items():
            u = uhr(e, e.get('wort') or '')
            if u and u['bis'] > time.time() - 7200:
                l.append(dict(u, ident='p|%s|%s' % (f.parent.name, k), titel=str(e.get('titel') or ''), projekt='', von_hand=bool(e.get('fest_von_hand'))))
    for x in l:
        x['url'] = '/werkstatt#hand=' + quote(x['ident'], safe='')
    return l


def laeuft():
    out = [x for x in _alle() if not x['fertig']]
    for x in out:
        if not x['projekt']:
            try:
                x['projekt'] = projektname(x['ident']).replace('_', ' ')
            except (LookupError, OSError, ValueError):
                pass
    return sorted(out, key=lambda x: x['bis'])


def _melde(x):
    """over: the user's phone hears it once. It has to be asked for again while the notice stands (noch)"""
    import werkstatt_meldungen as MD
    n = x['projekt']
    try:
        n = n or projektname(x['ident']).replace('_', ' ')
    except (LookupError, OSError, ValueError):
        pass
    tag = 'hart|' + x['ident']
    MD.sage('%s|%d' % (tag, x['bis']), 'projekt', 'hart', 'info', '%s: %s' % (WORT[x['wort']][1], x['titel']), n, tag=tag, ziel=x['url'], eilig=True, datei=x['ident'])


def noch(x):
    """is what the notice says still news? '' once the user went on early, took it back, or it is long ago"""
    y = next((y for y in _alle() if y['ident'] == x.get('datei')), None)
    return x['text'] or ' ' if y and y['fertig'] and not y['von_hand'] and time.time() - y['bis'] < 86400 else ''


def waechter():
    def runde():
        time.sleep(20)
        while True:
            try:
                for x in _alle():
                    if x['fertig'] and not x['von_hand'] and time.time() - x['bis'] < 7200:          # (the book of notices knows which one it has said)
                        _melde(x)
                f = film()
                if f and time.time() - max(f['t'], f['seit']) > STILLE:
                    aus(f['ident'])
            except Exception as e:
                print('hand: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            time.sleep(20)
    threading.Thread(target=runde, name='hand', daemon=True).start()


# ---------------------------------------------------------------- the time lapse of a step
def _stamm(ident):
    art, wer, was = teile(ident)
    import werkstatt_film as FI
    return re.sub(r'[^A-Za-z0-9_-]+', '_', was.rsplit('.', 1)[0] if art == 'p' else '%s-%s' % (FI._stamm(was), wer.rsplit('/', 1)[-1]))[:60].strip('_-') or 'schritt'


def ordner(ident, anlegen=False):
    o = ABLAGE.filme(projektname(ident), anlegen=anlegen) / ORT / _stamm(ident)
    if anlegen:
        o.mkdir(parents=True, exist_ok=True)
    return o


def _bilder(o):
    import werkstatt_film as FI
    try:
        with os.scandir(o) as it:
            return sorted(e.name for e in it if FI.BILD.fullmatch(e.name))
    except OSError:
        return []


def film():
    """which step is being filmed -> {ident, titel, projekt, seit, n, t, geraet} or None"""
    with _lock:
        if _film['d'] is None:
            try:
                _film['d'] = json.loads(DATEI.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                _film['d'] = {}
        return dict(_film['d'], n=_film['n'] or _film['d'].get('n') or 0, t=_film['t']) if _film['d'].get('ident') else None


def _merk(d):
    with _lock:
        _film.update(d=d, n=d.get('n') or 0, t=0.0)
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        DATEI.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')


def an(ident, geraet=''):
    """geraet: the device that films it, by a mark of its own; '' leaves it to the camera that stands there already (vibe-zeitraffer.js on a tablet)"""
    s, alt = stand(ident), film()
    o = ordner(ident, True)
    (o / 'schritt.json').write_text(json.dumps(dict(ident=ident, titel=s['titel']), ensure_ascii=False), encoding='utf-8')
    _merk(dict(ident=ident, titel=s['titel'], projekt=s['projekt'], seit=alt['seit'] if alt and alt['ident'] == ident else round(time.time()), geraet=geraet[:40], n=len(_bilder(o))))
    return film()


def aus(ident=''):
    f = film()
    if f and (not ident or f['ident'] == ident):
        _merk({})


def gefilmt(ident):
    """for the step's page: {n: pictures there are, an: is it filmed now, vor: seconds since the last one, kamera: does a camera stand ready}"""
    f, live = film(), F._live['t']
    n = f['n'] if f and f['ident'] == ident else len(_bilder(ordner(ident)))
    return dict(n=n, an=bool(f and f['ident'] == ident), geraet=(f or {}).get('geraet') if f and f['ident'] == ident else '', vor=round(time.time() - f['t']) if f and f['ident'] == ident and f['t'] else None, kamera=time.time() - live < 15)


def bild(ident, daten):
    """a picture from the camera -> {bilder} or {aus: True} when the user has ended it meanwhile on another device"""
    f = film()
    if not f or f['ident'] != ident:
        return dict(bilder=None, aus=True)
    if not daten or daten[:2] != b'\xff\xd8' or len(daten) > 6_000_000:
        raise ValueError('Das ist kein Bild.')
    o, t = ordner(ident, True), time.time()
    n = '%s-%03d__%s.jpg' % (time.strftime('%Y%m%d-%H%M%S', time.localtime(t)), int(t * 1000) % 1000, _stamm(ident))
    (o / (n + '.teil')).write_bytes(daten)
    (o / (n + '.teil')).replace(o / n)
    with _lock:
        _film.update(n=f['n'] + 1, t=t)
        return dict(bilder=_film['n'])


def _aufnahmen(o):
    """the recordings below a folder of films -> [{stamm, titel, ordner, namen}]"""
    out = []
    try:
        l = [q for q in (o / ORT).iterdir() if q.is_dir()]
    except OSError:
        return out
    for q in l:
        namen = _bilder(q)
        if namen:
            try:
                titel = json.loads((q / 'schritt.json').read_text(encoding='utf-8')).get('titel') or q.name
            except (OSError, ValueError):
                titel = q.name.replace('_', ' ')
            out.append(dict(stamm=q.name, titel=titel, ordner=q, namen=namen))
    return out


def serien():
    """{folder of a project: its recordings of work by hand}: every project that has any"""
    out = {}
    try:
        l = [o for o in (ABLAGE.NAS / 'Projects').iterdir() if (o / 'filme' / ORT).is_dir()]
    except OSError:
        return out
    for o in l:
        a = _aufnahmen(o / 'filme')
        if a:
            out[o.name] = a
    return out


def bildweg(projekt, stamm, n=-1):
    """one picture of a recording, -1: out of its middle; for the page"""
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,60}', str(stamm)) or '/' in str(projekt) or '..' in str(projekt):
        raise LookupError('Davon gibt es kein Bild.')
    o = ABLAGE.NAS / 'Projects' / str(projekt) / 'filme' / ORT / str(stamm)
    l = _bilder(o)
    if not l:
        raise LookupError('Davon gibt es kein Bild.')
    return o / l[len(l) // 2 if n < 0 else min(n, len(l) - 1)]


def letztes(ident):
    """the newest picture of the step that is being filmed"""
    o = ordner(ident)
    l = _bilder(o)
    if not l:
        raise LookupError('Noch kein Bild.')
    return 'image/jpeg', (o / l[-1]).read_bytes()

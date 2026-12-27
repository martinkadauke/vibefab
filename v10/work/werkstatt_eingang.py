"""vibeFab: every order for the mill is looked through when it comes in, not when the user stands there with the board stuck down and taps "Starten", so such problems cannot surprise anyone at the machine.

  waechter()     looks at every new or changed order in the background: vibemill's own check before a start (startplan) for each job, and what vibemill does not look at: does the path lie on the board, is a point
                 it wants to probe in a hole, does the bit exist at all
  what it finds  is mended here when the order's own page of settings is wrong and the right thing is plain (a point of the height map too near the tool setter, or in a hole: it goes, there are enough others).
                 The milling files themselves are never touched. What cannot be mended is said on the order's page at once, and nothing offers it as ready
  stand(mid)     None: all is well (or not looked at yet) · dict(z='hakt', text, n) · dict(z='prueft')
  gut(mid)       may it be offered as the next one?

What only holds for the moment (another job runs, the probe is not in, the plate is not measured) is no finding: the page for starting asks that when it is time."""
import json
import os
import re
import threading
import time
from pathlib import Path

import brett_loecher as BL
import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F
import werkstatt_vibemill as V

DATEI = 'fraese_eingang.json'
FRISCH = 21 * 86400          # (s) older orders are looked through when they change
FASSUNG = 6          # (this looks at more than it did: count up, and everything is looked through again)
_lock = threading.RLock()
_z = dict(d=None, jetzt='')

# what vibemill says about the moment, not about the order
MOMENT = re.compile(r'^(?:Die Fräse|Anker 1|Es gilt die erste Antastung|Diese Datei braucht|D fehlt|Erst |A 0 |Höhenkarte der Opferplatte|vibemill |Keine Verbindung|Nicht verbunden|Makera|Neu antasten|Z0|Der 3D-Taster|Taster-Messung)|'
                    r'läuft (?:gerade|noch)|nicht auf der (?:Karte|Fräse)|hochladen|Referenzfahrt|neu (?:ge)?rechne|rechnet (?:es|\d\d) nach|härtet|Probe einsetzen|noch nicht verbunden|ist aus\b', re.I)
PUNKT = re.compile(r'z_bezug\.punkte: X (-?[\d.,]+) / Y (-?[\d.,]+) (in der Taster-Sperrzone|liegt nicht auf dem Brett|außerhalb des Verfahrwegs)', re.I)


def _lies():
    with _lock:
        if _z['d'] is None:
            try:
                _z['d'] = dict(json.loads(ABLAGE.werkstatt(DATEI).read_text(encoding='utf-8')))
            except (OSError, ValueError, TypeError):
                _z['d'] = {}
        return _z['d']


def _merk(mid, e):
    with _lock:
        d = _lies()
        d.pop(mid, None)
        d[mid] = e
        for alt in list(d)[:-400]:
            d.pop(alt)
        z = ABLAGE.werkstatt(DATEI)
        z.parent.mkdir(parents=True, exist_ok=True)
        t = z.with_suffix('.tmp')
        t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
        os.replace(t, z)


def _blattdatei(m):
    """the order's own page of settings, in the folder it was made in"""
    q = BL.weg(m)
    return V.NAS / q / 'einrichten.json' if q else None


def _zeichen(m):
    """changes when the order does, or its page of settings"""
    f = _blattdatei(m)
    try:
        s = f.stat().st_mtime_ns if f else 0
    except OSError:
        s = 0
    import werkstatt_opferstueck as OP
    a = OP.aktiv() or {}          # (does it lie elsewhere now, or is it another one? Then the pins are looked at again)
    import werkstatt_stifte
    return '%s|%s|%d|%s%s|%d' % (FASSUNG, m.get('erstellt'), s, a.get('nr') or '', ','.join(str(v) for v in a.get('ecke') or []), len(werkstatt_stifte._angaben()))


# ---------------------------------------------------------------- looking
def _loch(lo, ecke, x, y, luft=5.0):
    """is this point (from anchor 1) in a hole of the board, or right at its edge?"""
    return BL.nahe(lo, x - ecke[0], y - ecke[1], luft)


def _ansehen(m, j, p):
    """-> [(kind, text, what is meant)] for one job"""
    import werkstatt_opferstueck as OP
    out = []
    for x in p.get('probleme') or []:
        t = PUNKT.search(str(x))
        if t:
            out.append(('punkt', str(x), tuple(float(v.replace(',', '.')) for v in t.groups()[:2])))
        elif not MOMENT.search(str(x)):
            out.append(('vibemill', str(x), None))
    st, ecke, bahn = p.get('stock') or [], p.get('stock_ecke') or [0, 0], p.get('bahn') or []
    if len(st) >= 2 and len(bahn) == 4 and st[0] > 0 and not OP.versteckt(m) and not p.get('gedreht') and not BL.achse4(BL.blatt(m, j['datei'])):
        weit = max(ecke[0] - bahn[0], ecke[1] - bahn[1], bahn[2] - ecke[0] - st[0], bahn[3] - ecke[1] - st[1])
        if weit > 16:
            out.append(('daneben', 'Die Fräse würde bis %d mm neben das Brett fahren' % round(weit), None))
    v, B = p.get('versatz') or [0, 0], [-13.0, 285.0, -10.7, 199.3]          # (vibemill holds the points against the job's zero, not against anchor 1)
    if any(v):
        for q in (p.get('brettcheck') or {}).get('punkte') or []:
            if not (B[0] <= q[0] + v[0] <= B[1] and B[2] <= q[1] + v[1] <= B[3]):
                out.append(('punkt', 'Ein Messpunkt liegt außerhalb des Fräsbereichs', (float(q[0]), float(q[1]))))
    lo = BL.loecher(m, j['datei'])
    if lo:
        for q in (p.get('brettcheck') or {}).get('punkte') or []:
            if _loch(lo, ecke, q[0], q[1]):
                out.append(('punkt', 'Ein Messpunkt liegt im Loch', (float(q[0]), float(q[1]))))
        a = p.get('antasten')
        if a and _loch(lo, ecke, a[0], a[1], 3.0):
            out.append(('antasten', 'Angetastet würde im Loch', None))
    return out


SCHRAEG = 1.0          # (mm)


def _schreib_blatt(f, d):
    """the order's page of settings, the way it came kept beside it"""
    s = f.with_name('einrichten.vor_vibefab.json')
    if not s.exists():
        s.write_bytes(f.read_bytes())
    t = f.with_name('.einrichten.tmp')
    t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(t, f)


def _schraeg(m):
    """A job that is measured over the top of the board follows that top, however it lies: half a millimetre of slope over 300 mm does it no harm. vibemill once stopped at 0.52 of 0.50 after twelve minutes of touching off. Where an order sets no limit of its own it is one millimetre now; bent or with something under it is told by the single points -> did it
    change anything?"""
    f = _blattdatei(m)
    if not f or not f.is_file():
        return False
    with _lock:
        d, neu = json.loads(f.read_text(encoding='utf-8')), False
        for b in [d, *(d.get('dateien') or {}).values()]:
            zb = b.get('z_bezug') if isinstance(b, dict) else None
            if isinstance(zb, dict) and zb.get('art') == 'oberseite' and zb.get('grenze_mm') is None:
                zb['grenze_mm'], neu = SCHRAEG, True
        if neu:
            _schreib_blatt(f, d)
    return neu


def _punkte_raus(m, weg):
    """takes these points out of the height maps of this order -> how many it was. Six must stay: fewer do not carry the surface"""
    f = _blattdatei(m)
    if not f:
        return 0
    with _lock:
        d, n = json.loads(f.read_text(encoding='utf-8')), 0
        for b in [d, *(d.get('dateien') or {}).values()]:
            zb = b.get('z_bezug') if isinstance(b, dict) else None
            alt = (zb or {}).get('punkte')
            if not isinstance(alt, list):
                continue
            neu = [q for q in alt if not any(abs(float(q[0]) - x) < .06 and abs(float(q[1]) - y) < .06 for x, y in weg)]
            if len(neu) != len(alt) and len(neu) >= 6:
                zb['punkte'] = neu
                n = max(n, len(alt) - len(neu))
        if n:
            _schreib_blatt(f, d)
    return n


def _klar(text, namen):
    import werkstatt_fraesjob as J
    return J._satz(text, namen)


def pruefen(m):
    """looks an order through, mends what it can -> what it keeps of it"""
    import werkstatt_fraesjob as J
    from urllib.parse import quote as q
    jobs = [j for j in m.get('jobs') or [] if str(j.get('datei') or '').lower().endswith('.nc') and not j.get('extern') and not j.get('ausstehend') and not (j.get('gefraest') or {}).get('aktuell')]
    behoben, namen = [], J._namen(m)
    try:
        if _schraeg(m):
            behoben.append('Das Brett darf bis 1 mm schräg liegen: Die Fräse folgt seiner Oberfläche')
    except (OSError, ValueError) as e:
        print('eingang schraeg %s: %s: %s' % (m.get('id'), type(e).__name__, str(e)[:200]), flush=True)
    for runde in range(3):
        funde = []
        for j in jobs:
            p = J._frag('GET', '/api/fraese/startplan?mappe=%s&datei=%s' % (q(m['id'], safe=''), q(j['datei'], safe='')), zeit=60)
            funde += [(j['datei'], *x) for x in _ansehen(m, j, p)]
        weg = {x[3] for x in funde if x[1] == 'punkt' and x[3]}
        if not weg:
            break
        n = _punkte_raus(m, weg)
        if not n:
            break
        behoben.append('%d Messpunkt%s der Höhenkarte weggelassen (am Werkzeugtaster oder in einem Loch)' % (n, '' if n == 1 else 'e'))
    offen = []
    for d, art, text, _ in funde:
        t = _klar(text, namen) if art == 'vibemill' else text + '.'
        if art == 'punkt':
            t = 'Ein Messpunkt der Höhenkarte liegt am Werkzeugtaster oder in einem Loch.'
        if t not in [x['text'] for x in offen]:
            offen.append(dict(datei=d, name=namen.get(d.rsplit('.', 1)[0]) or F.jobname(d), text=t, art=art))
    d = _stifte(m)
    if d:
        offen.insert(0, dict(datei='', name='', text=d, art='stifte'))
    return dict(v=_zeichen(m), t=round(time.time()), z='hakt' if offen else 'gut', offen=offen[:6], behoben=behoben)


def _stifte(m):
    """the sacrificial board lies elsewhere than when the order was planned, and one of its jobs would come out beside its place: said in one sentence, or '' (the page of the order has a card for it, with the way
    out: werkstatt_stifte)"""
    import werkstatt_stifte
    try:
        k = werkstatt_stifte.kurz(m, True)
    except (OSError, ValueError, KeyError, TypeError, IndexError, LookupError, StopIteration) as e:
        print('eingang stifte %s: %s: %s' % (m.get('id'), type(e).__name__, str(e)[:200]), flush=True)
        return ''
    return k['titel'].rstrip('?.') + '.' if k and k.get('titel') else ''


# ---------------------------------------------------------------- what the pages ask
def stand(mid):
    if _z['jetzt'] == mid:
        return dict(z='prueft')
    e = _lies().get(mid)
    l = [q for q in e['offen'] if q.get('art') != 'stifte'] if e and e['z'] == 'hakt' else []          # (the pins have a card of their own, with the way out: werkstatt_stifte)
    return dict(z='hakt', text=l[0]['text'], job=l[0]['name'], n=len(l)) if l else None


def gut(mid):
    e = _lies().get(mid)
    return not e or e['z'] == 'gut'


# ---------------------------------------------------------------- the watcher
def _fraest():
    return ((F._leise('/api/status', 3, {}) or {}).get('lauf') or {}).get('status') in ('laeuft', 'gestartet', 'pause')


def _waermen():
    """the open orders are read in before the user looks at them, while the mill stands: one at a time -> was there one?"""
    import werkstatt_fraesjob as J
    if _fraest():
        return False
    alle = [m for m in F._leise('/api/mappen', 45, []) or [] if str(m.get('id')).startswith('_bereit/')]
    return any(J.warm(m['id']) for m in sorted(alle, key=lambda m: -F._datum(m.get('erstellt'))))


_gerechnet = {}          # {(order, job): the measurement it was sent off with}


def _nachrechnen():
    """The board has been touched off anew: every job that is reckoned from its heights is reckoned again by itself, once per measurement -> was there one?"""
    import werkstatt_fraesjob as J
    for m in F._leise('/api/mappen', 45, []) or []:
        if not str(m.get('id')).startswith('_bereit/') or time.time() - F._datum(m.get('erstellt')) > FRISCH or not any('{mdf}' in ((b.get('rechnen') or {}).get('args') or []) for b in (_blatt(m).get('dateien') or {}).values() if isinstance(b, dict)):
            continue
        voll = J._voll(m['id'])
        for p in voll.get('platzhalter') or []:
            h = J._hoehen(m, voll, p.get('datei')) if (p.get('stand') or {}).get('zustand') not in ('laeuft', 'hochladen') and p.get('wartet_gelaufen') else None
            k = (m['id'], p.get('datei'))
            if h and h['was'] == 'rechnen' and _gerechnet.get(k) != h['zeit']:
                _gerechnet[k] = h['zeit']
                print('eingang: %s: %s wird mit der neuen Höhe von %s gerechnet' % (*k, h['nr']), flush=True)
                J.rechnen(m['id'], p['datei'], neu=True)
                return True
    return False


def _ueberspringen():
    """The next job of an order only bores pin holes into the sacrificial board, and they are all in it already: it is left out by itself, once. If the user says to mill anyway, it stays with that -> was there one?"""
    import werkstatt_opferstueck as OP
    import werkstatt_reihe as R
    lauf = (F._leise('/api/status', 4, {}) or {}).get('lauf') or {}
    for m in F._leise('/api/mappen', 45, []) or []:
        if not str(m.get('id')).startswith('_bereit/') or time.time() - F._datum(m.get('erstellt')) > FRISCH:
            continue
        d = (R.lage(m, lauf).get('dran') or {}).get('datei')
        k = '%s|%s|%s' % (m['id'], m.get('erstellt'), d)
        if not d or k in _merkzettel() or (lauf.get('mappe') == m['id'] and lauf.get('datei') == d and lauf.get('status') in ('laeuft', 'gestartet', 'pause')):
            continue
        w = OP.schon_drin(m, d)
        if w:
            _merkzettel(k)
            R.lass_aus(m, [d])
            F._vergiss('/api/mappen')
            print('eingang: %s: %s ausgelassen, %s sind schon in der Platte' % (m['id'], d, w), flush=True)
            return True
    return False


def _merkzettel(neu=None):
    f = ABLAGE.werkstatt('ausgelassen.json')
    try:
        l = json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        l = []
    if neu:
        l = [*l, neu][-300:]
        t = f.with_suffix('.tmp')
        t.write_text(json.dumps(l, ensure_ascii=False), encoding='utf-8')
        os.replace(t, f)
    return l


_blaetter = {}


def _blatt(m):
    """the order's page of settings, read again every ten minutes at most"""
    k = (m['id'], str(m.get('erstellt')))
    if time.time() - _blaetter.get(k, (0, 0))[0] > 600:
        f = _blattdatei(m)
        try:
            d = json.loads(f.read_text(encoding='utf-8')) if f else {}
        except (OSError, ValueError):
            d = {}
        if len(_blaetter) > 300:
            _blaetter.clear()
        _blaetter[k] = (time.time(), d)
    return _blaetter[k][1]


def _naechster():
    da, fraest = _lies(), _fraest()
    nur_wir = lambda m: (da.get(m['id']) or {}).get('v', '').split('|', 1)[1:] == _zeichen(m).split('|', 1)[1:]          # (the order is as it was, we have learned to look at more)
    alle = [m for m in F._leise('/api/mappen', 45, []) or [] if str(m.get('id')).startswith('_bereit/') and time.time() - F._datum(m.get('erstellt')) < FRISCH and not (fraest and nur_wir(m))]          # (that can wait until the mill stands: the files are big)
    return next((m for m in sorted(alle, key=lambda m: -F._datum(m.get('erstellt'))) if (da.get(m['id']) or {}).get('v') != _zeichen(m)), None)


def _wachen():
    time.sleep(20)
    while True:
        warte = 30
        try:
            m = _naechster()
            if m:
                _z['jetzt'] = m['id']
                e = pruefen(m)
                _merk(m['id'], e)
                warte = 2
                if e['offen'] or e['behoben']:
                    print('eingang: %s: %s%s' % (m['id'], '; '.join('%s: %s' % (x['name'], x['text']) for x in e['offen']) or 'gut', ' · behoben: ' + '; '.join(e['behoben']) if e['behoben'] else ''), flush=True)
            elif _ueberspringen():
                warte = 4
            elif _nachrechnen():
                warte = 20
            elif _waermen():
                warte = 4
        except (RuntimeError, ValueError, LookupError, OSError, KeyError, TypeError) as x:          # (vibemill is silent, or an order cannot be read: again later)
            print('eingang: %s: %s' % (type(x).__name__, str(x)[:300]), flush=True)
            warte = 90
        finally:
            _z['jetzt'] = ''
        time.sleep(warte)


def waechter():
    V.sobald_da(lambda: threading.Thread(target=_wachen, name='eingang', daemon=True).start())

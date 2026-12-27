"""vibeFab: all old prints of the user, made ready for the X2D. No agent takes part: the server goes through them one after the other when nobody else calculates.

One print: its shape (the file's own, the model on the server, or read back from its paths: archiv_bahnen.py) -> cut for the X2D with the old walls, filling, layers and supports, in the same filament (werkstatt_umfaerben) ->
both files read back and laid upon each other (druck_gleich.py). Only a file that prints the same thing is kept; it then stands at the print in the archive, ready to be loaded. What cannot be done says why there.

  waechter()     once with the server
  zahl()         {da, nicht, offen}: for the page of the computers
  kommt()        [name of the print]: what is still to be made, in its order
  grund(ident)   why there is no file for the X2D, or ''"""
import json
import os
import subprocess
import threading
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_archiv as A
import werkstatt_drucker as DR
import werkstatt_vibemill as V

DATEI = ABLAGE.werkstatt('x2d_vorrat.json')          # {id: {z: 'ja' | 'nein' | 'fehler', grund, t, fassung, mass}}
FASSUNG, GUT_AB = 5, 2          # (3: several colours in one thing, the nozzle it was printed with. the way is better than it was: count up, and everything it has made is made once more. 2: supports of a single object, and the filling is compared too)
WIEDER = 6 * 3600          # (s) after a failure that was not the print's own
_lock, _an, _jetzt = threading.RLock(), [False], dict(id='', text='')


class Nicht(ValueError):
    """this print cannot be made for the X2D by itself, and it is told why"""


class Anders(Nicht):
    """made, and it is another thing"""


def _lies():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _merke(ident, **neu):
    with _lock:
        d = _lies()
        d[ident] = dict(neu, t=round(time.time()), fassung=FASSUNG)
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATEI.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, DATEI)


def _alte():
    """the prints of another printer that hold something to be cut, each file once, the newest first"""
    A.stand('', 0, 1)
    out, da = [], set()
    for x in sorted(A._lage['e'] or [], key=lambda x: -x['laeufe'][0]['t']):
        if x['d'].get('drucker') != DR.kurz() and x['form'] and x['d'].get('fil') and x['datei'] not in da:
            da.add(x['datei'])
            out.append(x)
    return out


GEPRUEFT_AB = 1798071700          # (until then the shape read from the paths had holes where an outline was written down in pieces)


def _ungeprueft(s):
    """a file made in another filament, before anything was compared: it had lost a tenth of its shape"""
    return s.get('z') == 'fertig' and not s.get('nur_farbe') and (s.get('t') or 0) < GEPRUEFT_AB


def _gut_ab(x):
    """since which way a file that was found good is good: 4 knows with which filament an old file begins, 3 several colors in one thing and other nozzles than the usual one. What is of one color out of that one was right before"""
    bunt = len(x['d'].get('fil') or []) > 1
    return max(GUT_AB, 4 if bunt and x['form'] == 'bahnen' else 3 if bunt or abs((x['d'].get('duese') or .4) - .4) > .01 else 2)


def _offen():
    import werkstatt_umfaerben as U
    d, sein = _lies(), U._lies()
    for x in sorted(_alte(), key=lambda x: 0 if _ungeprueft(sein.get(x['id']) or {}) and not sein[x['id']].get('vorrat') else 2 if (d.get(x['id']) or {}).get('z') == 'ja' else 1):          # (first what the user has chosen and may print any minute, then what has no file yet, then what a better way makes once more)
        e = d.get(x['id'])
        s = sein.get(x['id']) or {}
        if s.get('z') in ('fertig', 'laeuft') and not s.get('vorrat') and not (_ungeprueft(s) and not e) or s.get('vorrat') and e and e['z'] == 'ja' and (e.get('fassung') or 0) >= _gut_ab(x):
            continue
        if not e or e['z'] == 'ja' or e.get('fassung') != FASSUNG or e['z'] == 'fehler' and time.time() - e['t'] > WIEDER and e.get('n', 1) < 4:
            yield x


def zahl():
    import werkstatt_umfaerben as U
    alle, d, sein = _alte(), _lies(), U._lies()
    da = sum((sein.get(x['id']) or {}).get('z') == 'fertig' for x in alle)
    offen = sum(1 for _ in _offen())
    return dict(da=da, offen=offen, nicht=max(0, len(alle) - da - offen), jetzt=_jetzt['id'] and _jetzt['text'])


def kommt():
    return [x['name'] + (' · Platte %d' % x['platte'] if x.get('platte') else '') for x in _offen()]


def grund(ident):
    e = _lies().get(ident) or {}
    return e.get('grund') or '' if e.get('z') == 'nein' else ''


# ---------------------------------------------------------------- one print
def gleich(alt, platte, neu, dreh=0, gerueckt=False):
    """druck_gleich.py: the old file and the new one laid upon each other. gerueckt: things near the edge lie a little further in, so outlines say nothing, measures do. neu None: only what the old one has of supports and filling."""
    r = subprocess.run(['nice', '-n', '15', os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-B', str(Path(__file__).with_name('druck_gleich.py'))], capture_output=True, text=True, timeout=900,
                       input=json.dumps(dict(alt=dict(datei=str(alt), platte=platte), neu=neu and dict(datei=str(neu), platte=1), dreh=dreh, gerueckt=gerueckt)))
    if r.returncode:
        raise RuntimeError('Prüfung: ' + ' '.join(r.stderr.split())[-300:])
    return json.loads(r.stdout.strip().splitlines()[-1])


def eins(x):
    """-> what was measured. Nicht: it cannot be done. Where the model that was found prints something else than the old file did, the shape comes from the paths of that file"""
    try:
        return _eins(x)
    except Anders:
        if x['form'] == 'bahnen' or not x['d'].get('gcode'):
            raise
        return _eins(A.nimm_bahnen(x['id']))


def _pruefe(alt, platte, weg, dreh, gerueckt=False):
    """is what was just cut the same as then? What could not be compared does not stay either (an uncompared duplicate once stayed unnoticed)"""
    try:
        return gleich(alt, platte, weg, dreh, gerueckt)
    except Exception:
        for f in (weg, weg.with_name(weg.name + '.json')):
            f.unlink(missing_ok=True)
        raise


def _nachsehen(x, s):
    """the earlier file for this print: is it the same thing? If not, once more with the user's spools, and the wrong one goes"""
    import werkstatt_umfaerben as U
    alt, weg = V.NAS / x['datei'], V.NAS / s['datei']
    m = gleich(alt, x['d']['platte'], weg) if weg.is_file() else dict(gleich=False)
    if m['gleich']:
        return m
    neu = U._slicen(x['id'], x, s['spulen'], lambda t: _jetzt.update(text=t), rang='4', von='selbst')
    m = _pruefe(alt, x['d']['platte'], V.NAS / neu['datei'], neu.pop('dreh', 0))
    if not m['gleich']:
        raise Anders(m['grund'])
    with U._lock:
        if (U._lies().get(x['id']) or {}).get('t') != s.get('t'):          # (the user has just chosen another spool)
            return m
        U._merke(x['id'], dict(s, **neu, t=round(time.time())))
    for f in (weg, weg.with_name(weg.name + '.json')):
        f.unlink(missing_ok=True)
    print('x2dvorrat %s: %s war nicht dasselbe, ersetzt durch %s' % (x['id'], s['datei'], neu['datei']), flush=True)
    return m


def _eins(x):
    import werkstatt_umfaerben as U
    s = U._lies().get(x['id']) or {}
    if _ungeprueft(s) and not s.get('vorrat'):
        return _nachsehen(x, s)
    d = x['d']
    if d.get('vase'):
        raise Nicht('Im Vasen-Modus gedruckt. Den kann nur Bambu Studio.')
    if not d.get('gcode'):
        raise Nicht('Die Datei wurde nie geslict, es gibt nichts zum Vergleichen.')
    import werkstatt_slicer as SL
    try:
        s = A.slicer(x['id'])
    except ValueError as e:          # (what was found cannot be read: out of its paths, then)
        raise Anders(str(e)[:240]) from e
    for h in s['hinweise']:
        if 'kennt der Slicer noch nicht' in h:
            raise Nicht(h)
    alt, e = V.NAS / x['datei'], s['start']['einst']
    if e.get('stuetzen') != 'aus' and gleich(alt, d['platte'], None)['stuetzen'] < .3:          # (switched on, and there was nothing to hold up, or only where it was painted: no reason to look for some)
        e['stuetzen'] = 'aus'
    for _ in range(4):          # (what comes out otherwise than then says itself what has to be turned)
        try:
            m, neu = _einmal(x, s, alt)
        except Anders as f:
            if str(f) != SL.ZULANG:
                raise
            if x['form'] == 'bahnen' and x['id'] not in A.nur_bahnen('grob'):          # (fewer corners first)
                A.nimm_grob(x['id'])
                s = dict(A.slicer(x['id']), start=s['start'])
            elif e.get('stuetzen') == 'baum':
                e['stuetzen'] = 'gitter'
            else:
                raise
            continue
        if m['gleich']:
            break
        f0, f1 = m.get('fuellung') or (0, 0)
        dichte = round(e.get('fuellung', 15) * f0 / f1) if f0 and f1 else 0
        if m['grund'].startswith('Wände') and 5 <= dichte <= 100 and abs(dichte - e.get('fuellung', 15)) > 2 and not m.get('nochmal'):          # (the thing itself had another filling than its plate says: 45 % instead of 15)
            e['fuellung'] = dichte
        elif 'keine' in m['grund'] and e.get('stuetzen') == 'baum':
            e.update(stuetzen='gitter', winkel=min(60, e.get('winkel', 30) + 10))
        else:
            raise Anders(m['grund'])
    else:
        raise Anders(m['grund'])
    if not U.lege(x['id'], neu):          # (the user has chosen a filament of their own for it meanwhile: that one counts)
        weg = V.NAS / neu['datei']
        for f in (weg, weg.with_name(weg.name + '.json')):
            f.unlink(missing_ok=True)
    return m


class Unterbrochen(RuntimeError):
    pass


def _einmal(x, s, alt):
    """cut once and laid upon the old one -> (what was measured, what was made); what is not the same is gone again"""
    import werkstatt_slicer as SL
    import werkstatt_umfaerben as U
    d = x['d']
    try:
        neu = U.vorrat(x['id'], s, lambda t: _jetzt.update(text=t))
    except (ValueError, LookupError) as e:
        raise Nicht(str(e)[:240]) from e
    except RuntimeError as e:
        if str(e) == SL.ZULANG:
            raise Anders(str(e)) from e
        if str(e) == SL.UNTERBROCHEN:
            raise Unterbrochen(str(e)) from e
        if 'zu dicht' in str(e):          # (the slicer itself says so: they lie as they were printed, that will not change)
            raise Anders('Die Teile liegen für den %s zu dicht beieinander.' % DR.kurz()) from e
        raise
    _jetzt['text'] = 'Prüfen'
    weg = V.NAS / neu['datei']
    m = _pruefe(alt, d['platte'], weg, neu.get('dreh') or 0, neu.pop('gerueckt', False))
    if not m['gleich']:
        for f in (weg, weg.with_name(weg.name + '.json')):          # (made a minute ago, by us, and wrong)
            f.unlink(missing_ok=True)
        try:
            weg.parent.rmdir()          # (only when nothing else is in it)
        except OSError:
            pass
    return m, neu


def _runde():
    """the next one. -> (s) to wait for the one after it"""
    if not ABLAGE.nas_da():
        return 300
    x = next(_offen(), None)
    if not x:
        return 1800
    ident, n = x['id'], (_lies().get(x['id']) or {}).get('n', 0)
    _jetzt.update(id=ident, text='Form holen')
    try:
        m = eins(x)
        _merke(ident, z='ja', mass={k: m[k] for k in ('hoehe', 'volumen', 'neben', 'schlimmste', 'lagen', 'material', 'stuetzen')})
        print('x2dvorrat %s %s: %s' % (ident, x['name'][:40], json.dumps(m)), flush=True)
    except Nicht as e:
        _merke(ident, z='nein', grund=str(e))
        print('x2dvorrat %s %s: nicht: %s' % (ident, x['name'][:40], e), flush=True)
    except Unterbrochen:          # (says nothing about the print: the same once more)
        return 20
    except Exception as e:          # (the compute server away, no room, a mistake of the program: later once more, the others first)
        _merke(ident, z='fehler', grund=str(e)[:300], n=n + 1)
        print('x2dvorrat %s %s: %s: %s' % (ident, x['name'][:40], type(e).__name__, str(e)[:300]), flush=True)
        return 60
    finally:
        _jetzt.update(id='', text='')
    return 3


def waechter():
    if _an[0]:
        return
    _an[0] = True

    def lauf():
        time.sleep(180)
        while True:
            warte = 300
            try:
                warte = _runde()
            except Exception as e:
                print('x2dvorrat: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
            time.sleep(warte)
    threading.Thread(target=lauf, name='x2dvorrat', daemon=True).start()

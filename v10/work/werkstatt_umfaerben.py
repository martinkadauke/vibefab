"""vibeFab: an old print once more, with another of the user's spools.

  setze(ident, n, spool)   filament n of this print comes from that spool, '' from the one it had -> its state. It works on it in the background, before everything else that is being cut
  stand(ident)             None, or dict(z: laeuft | fertig | fehler, prozent, text, spulen {n: {id, name, stoff, farbe}}, datei, name, minuten, gramm, je {n: grams})
  laden(ident)             the file it made, onto the printer

The same filament in another colour needs no cutting: its own file, with the colour (and the picture) changed, moves not one line. Another kind is cut anew with the settings it had; the shape comes out of the file, from the shapes on the server, or out of the paths (archiv_bahnen.py)."""
import json
import os
import subprocess
import threading
import time

import werkstatt_ablage as ABLAGE
import werkstatt_archiv as A
import werkstatt_drucker as DR
import werkstatt_vibemill as V

DATEI = ABLAGE.werkstatt('archiv_filament.json')
_lock = threading.RLock()
_lauf = {}          # {id: (token, step, since)}


def _lies():
    try:
        d = json.loads(DATEI.read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


AUS = ABLAGE.werkstatt('umgefaerbt_aus.json')          # {print file made here: the print of the archive it was made from}: kept for good, also when another filament has been chosen since


def _aus():
    try:
        d = json.loads(AUS.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    return {**d, **{s['datei']: i for i, s in _lies().items() if s.get('datei')}}


def herkunft():
    """-> a function: (path of a print file, name of a print) -> the print of the archive it was cut anew from, or ''. Without it, a part printed anew from a file made in an external slicer belonged to nothing: its page did not show the new prints, and the button for its film waited for ever for a recording that already existed."""
    d, ordner, name = _aus(), {}, {}
    for w, i in d.items():
        ordner.setdefault(w.rsplit('/', 1)[0], set()).add(i)
        name.setdefault(A.schlicht(A.ohne_endung(w.rsplit('/', 1)[-1])), set()).add(i)

    def wo(pfad='', roh=''):
        if pfad in d:
            return d[pfad]
        l = name.get(A.schlicht(A.ohne_endung(roh))) or set() if roh else set()
        if len(l) == 1:
            return next(iter(l))
        return min(ordner.get(pfad.rsplit('/', 1)[0]) or [''], key=str) if pfad.startswith('3DPrint/vibefab/') else ''          # (another plate of the same thing: it has a folder of its own)
    return wo


def _merke(ident, neu):
    with _lock:
        d = _lies()
        alt = (d.get(ident) or {}).get('datei')
        for w in {alt, (neu or {}).get('datei')} - {None, ''}:
            a = _aus()
            if a.get(w) != ident or w == alt:
                tmp = AUS.with_suffix('.tmp')
                AUS.parent.mkdir(parents=True, exist_ok=True)
                tmp.write_text(json.dumps({**a, w: ident}, ensure_ascii=False), encoding='utf-8')
                os.replace(tmp, AUS)
        if neu is None:
            d.pop(ident, None)
        else:
            d[ident] = neu
        d = dict(sorted(d.items(), key=lambda q: q[1].get('t') or 0)[-3000:])          # (all old prints are in here: werkstatt_x2dvorrat)
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATEI.with_suffix('.tmp')
        tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, DATEI)


def _dauer(x, e):
    """(s) how long it will take: as long as last time, else by the size of the print"""
    return e.get('dauer') or 14 + (x['d'].get('min') or 60) / 22


def stand(ident):
    e = _lies().get(ident)
    if not e:
        return None
    out = dict({k: e.get(k) for k in ('z', 'spulen', 'datei', 'name', 'minuten', 'gramm', 'je', 'fehler', 'hinweise', 'nur_farbe', 'vorrat')}, v='%s-%s' % (e.get('t'), e['z']))
    if e['z'] == 'laeuft':
        l = _lauf.get(ident)
        if not l:          # (the server was started anew meanwhile: once more)
            _los(ident, e)
            l = _lauf.get(ident) or (0, 'Fängt an', time.time())
        p = 0 if l[1].startswith('Wartet') else (time.time() - l[2]) / max(5, _dauer(A.finde(ident), e))
        out.update(text=l[1], prozent=round(100 * min(.96, p if p < .8 else .8 + .16 * (1 - 1 / (1 + 4 * (p - .8))))))
    return out


def setze(ident, n, spule):
    import werkstatt_slicer as SL
    x = A.finde(ident)
    fil = x['d'].get('fil') or []
    if not any(f['n'] == n for f in fil):
        raise ValueError('Dieses Filament gibt es in dem Druck nicht.')
    with _lock:
        alt = _lies().get(ident) or {}
        w = dict(alt.get('spulen') or {})
        if spule:
            s = next((s for s in SL._alle_spulen() if s['id'] == str(spule)), None)
            if not s:
                raise LookupError('Diese Rolle gibt es im Bestand nicht mehr.')
            w[str(n)] = {k: s.get(k) for k in ('id', 'name', 'stoff', 'farbe', 'farbname', 'rest_g', 'fach')}
        else:
            w.pop(str(n), None)
        if not w:
            _lauf.pop(ident, None)
            _merke(ident, None)
            return None
        e = dict(z='laeuft', t=round(time.time()), spulen=w, dauer=alt.get('dauer'))
        _merke(ident, e)
        _los(ident, e)
    return stand(ident)


def fuer_x2d(ident):
    """a print that was cut for another printer, for this one: each filament from the user's spool that fits it best"""
    import werkstatt_slicer as SL
    x = A.finde(ident)
    fil = x['d'].get('fil') or []
    wer = A._spulen_dazu([A._filament(x['d'], f, x['laeufe'][0]['roh']) for f in fil])
    alle = {s['id']: s for s in SL._alle_spulen()}
    fehlt = next((A._filament(x['d'], f, '')['stoff'] for f, s in zip(fil, wer) if s not in alle), None)
    if fehlt or not fil:
        raise ValueError('Wähl oben erst eine Rolle: %s hast Du gerade nicht in dieser Farbe.' % str(fehlt or 'Filament').replace('Matte', 'matt'))
    with _lock:
        alt = _lies().get(ident) or {}
        e = dict(z='laeuft', t=round(time.time()), spulen={str(f['n']): {k: alle[s].get(k) for k in ('id', 'name', 'stoff', 'farbe', 'farbname', 'rest_g', 'fach')} for f, s in zip(fil, wer)}, dauer=alt.get('dauer'))
        _merke(ident, e)
        _los(ident, e)
    return stand(ident)


def bild(x):
    """the picture in the file it made, cut to the thing, as those of the archive"""
    e = _lies().get(x['id']) or {}
    if e.get('z') != 'fertig':
        raise LookupError('Dieses Bild gibt es nicht.')
    d = dict(s=e['t'], platte=x['d']['platte'] if e.get('nur_farbe') else 1, foto=False)
    f = A.BILDER / (A._bildname(e['datei'], d) + '.webp')
    if not f.is_file():
        A._bilder([(e['datei'], d)])
    try:
        return 'image/webp', f.read_bytes()
    except OSError as exc:
        raise LookupError('Dieses Bild gibt es nicht.') from exc


def _los(ident, e):
    marke = '%x' % time.time_ns()
    _lauf[ident] = (marke, 'Fängt an', time.time())
    import werkstatt_vorrang
    with werkstatt_vorrang.nutzer():          # (always the user's, also when it goes on after a start)
        threading.Thread(target=_mach, args=(ident, marke, dict(e)), name='umfaerben', daemon=True).start()


def _schritt(ident, marke, text):
    l = _lauf.get(ident)
    if l and l[0] == marke:
        _lauf[ident] = (marke, text, time.time() if l[1].startswith('Wartet') and not text.startswith('Wartet') else l[2])          # (the bar begins when the work begins)


def _mach(ident, marke, e):
    t0 = time.time()
    try:
        x = A.finde(ident)
        neu = _farbe(x, e['spulen']) if _nur_farbe(x, e['spulen']) else _slicen(ident, x, e['spulen'], lambda text: _schritt(ident, marke, text))
        neu = dict(neu, z='fertig')
        if not neu.get('nur_farbe'):
            neu['dauer'] = round(time.time() - max(t0, (_lauf.get(ident) or (0, 0, t0))[2]), 1)
    except Exception as exc:
        print('umfaerben %s: %s: %s' % (ident, type(exc).__name__, str(exc)[:300]), flush=True)
        neu = dict(z='fehler', fehler=str(exc)[:240] if isinstance(exc, (ValueError, LookupError, RuntimeError)) else 'Das Slicen ging nicht.')
    with _lock:
        if (_lauf.get(ident) or ('',))[0] != marke:          # (another one has been chosen since)
            return
        _lauf.pop(ident)
        _merke(ident, dict(e, **neu))


# ---------------------------------------------------------------- the same filament, another colour
def _nur_farbe(x, wahl):
    """is every new spool what the file was cut for, but for its colour?"""
    import werkstatt_filamentdb as FD
    import werkstatt_slicer as SL
    if x['d'].get('drucker') != DR.kurz() or not x['d'].get('gcode') or not A._weg_da(x):
        return False
    profile, fil = FD._bambu()['profile'], {f['n']: f for f in x['d']['fil']}
    for n, s in wahl.items():
        f = fil[int(n)]
        rolle = next((r for r in SL._alle_spulen() if r['id'] == s['id']), s)
        try:
            p = SL._profil(rolle.get('stoff'), rolle)
        except (ValueError, KeyError):
            return False
        if p.get('extra') or (profile.get(p.get('profil')) or {}).get('id') != f['idx'] or p.get('links') and f['duese'] == 2:
            return False
    return True


FAERBEN = r'''
import io, json, re, sys, zipfile
from PIL import Image
import numpy as np
quelle, ziel, nr, neu, alt = json.load(sys.stdin)
neu, alt = {int(k): v for k, v in neu.items()}, {int(k): v for k, v in alt.items()}
rgb = lambda h: np.array([int(h[i:i + 2], 16) for i in (1, 3, 5)], float)
def farbe(b):
    i = Image.open(io.BytesIO(b)).convert("RGBA"); a = np.asarray(i).astype(float); p, d = a[..., :3], a[..., 3] > 0
    ton = lambda v: v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-6)
    n = sorted(alt); wer = np.argmin(np.stack([np.linalg.norm(ton(p) - ton(rgb(alt[k]) + 1), axis=-1) for k in n]), axis=0) if len(n) > 1 else np.zeros(p.shape[:2], int)
    for j, k in enumerate(n):
        if k not in neu: continue
        m = d & (wer == j)
        if not m.any(): continue
        hell = p[m].mean(axis=1); l = hell / max(1, np.percentile(hell, 90)); p[m] = np.clip(l[:, None] * (rgb(neu[k]) * .92 + 12), 0, 255)
    o = io.BytesIO(); Image.fromarray(a.astype(np.uint8)).save(o, "PNG"); return o.getvalue()
with zipfile.ZipFile(quelle) as zi, zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as zo:
    for e in zi.infolist():
        d, n = zi.read(e.filename), e.filename
        if n == "Metadata/slice_info.config":
            t = d.decode("utf-8")
            for k, c in neu.items(): t = re.sub(r'(<filament id="%d"[^>]*? color=")[^"]*' % k, lambda m: m[1] + c.upper(), t)
            d = t.encode()
        elif n == "Metadata/project_settings.config":
            j = json.loads(d)
            for s in ("filament_colour", "filament_multi_colour"):
                for k, c in neu.items():
                    if isinstance(j.get(s), list) and len(j[s]) >= k: j[s][k - 1] = c.upper()
            d = json.dumps(j, indent=4, ensure_ascii=False).encode()
        elif n == "Metadata/plate_%d.json" % nr:
            j = json.loads(d); ids = j.get("filament_ids") or []; f = j.get("filament_colors") or []
            for q, k in enumerate(ids):
                if k + 1 in neu and q < len(f): f[q] = neu[k + 1].upper()
            d = json.dumps(j).encode()
        elif n in ("Metadata/plate_%d.png" % nr, "Metadata/plate_%d_small.png" % nr, "Metadata/plate_no_light_%d.png" % nr):
            try: d = farbe(d)
            except Exception as x: print(n, x, file=sys.stderr)
        zo.writestr(e, d)
'''


def _farbe(x, wahl):
    d, name = x['d'], A._x2d_name(x['laeufe'][0])
    ziel = ABLAGE.druck_ohne_projekt(A.projektname(x['id']))
    ziel.mkdir(parents=True, exist_ok=True)
    tmp = ziel / ('.' + name + '.neu')
    r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', FAERBEN], input=json.dumps([str(V.NAS / A._weg(x, 0, 'datei')), str(tmp), d['platte'], {n: s['farbe'] for n, s in wahl.items() if s.get('farbe')},
                                                                                                                      {f['n']: f['farbe'] or '#9AA0A6' for f in d['fil']}]), capture_output=True, text=True, timeout=240)
    if r.returncode:
        tmp.unlink(missing_ok=True)
        raise RuntimeError('Die Farbe ließ sich in der Datei nicht ändern.')
    os.replace(tmp, ziel / name)
    return dict(datei=(ziel / name).relative_to(V.NAS).as_posix(), name=name, minuten=round(d.get('min') or 0), gramm=d.get('gramm'), je={str(f['n']): f['g'] for f in d['fil']}, nur_farbe=True, hinweise=[])


# ---------------------------------------------------------------- another filament: cut anew
def vorrat(ident, s, sag):
    """an old print for this printer, in the filament it had, before the user asks (werkstatt_x2dvorrat). s: what A.slicer says of it. -> what came of it; it counts only after lege()"""
    x = A.finde(ident)
    return dict(_slicen(ident, x, {}, sag, rang='4', von='selbst', s=s), z='fertig', t=round(time.time()), spulen={}, vorrat=True)


def lege(ident, neu):
    """it is good: it stands at the print from now on. False: the user has done something of their own there meanwhile"""
    with _lock:
        da = _lies().get(ident) or {}
        if da.get('z') in ('fertig', 'laeuft') and not da.get('vorrat'):
            return False
        if da.get('vorrat') and da.get('datei') != neu['datei']:          # (made by us in an older way)
            for f in (V.NAS / da['datei'], V.NAS / (da['datei'] + '.json')):
                f.unlink(missing_ok=True)
        _merke(ident, {k: v for k, v in neu.items() if k != 'dreh'})
        return True


def _enger(teile, viele, rand, innen=0, tief=1.0):
    """the same, and what is as big as the bed goes on it too, as it did on the A1: the free strip in front, where the purge line runs, and the brim give way a little at a time, only as far as needed. -> (pieces, tower, turned, brim)"""
    stufen = sorted(((12 - v) * 1.0 + (rand - r) * .7, -v, v, r) for v in (12, 11, 9, 7, 5, 3) for r in {rand, *(q for q in (10, 8, 6, 4, 3, 2, 0) if q < rand)})
    for _, _, v, r in stufen:
        try:
            return (*_passend(teile, viele, r, v, innen, tief), r)
        except ValueError as e:
            grund = e
    raise grund


def _passend(teile, viele, rand, vorn=None, innen=0, tief=1.0):
    """the pieces of an old print on this printer's bed: they stay where they were; if they lie where the purge line runs or over the edge, all of them move together, if need be by a quarter turn.
    viele: more than one filament, so a tower is needed. rand: (mm) what a brim takes all round. -> (pieces, the tower's middle or None, turned)"""
    import werkstatt_slicer as SL
    X0, X1, Y0, Y1 = 0.0 + innen, SL.BETT[0] - innen, (SL.VORN if vorn is None else vorn) + innen, SL.BETT[1] - innen          # (innen: so far from every edge, where Bambu Studio said that something hangs over it)

    def kasten(l):
        return (min(t['x'] - t['gr'][0] / 2 for t in l) - rand, max(t['x'] + t['gr'][0] / 2 for t in l) + rand, min(t['y'] - t['gr'][1] / 2 for t in l) - rand, max(t['y'] + t['gr'][1] / 2 for t in l) + rand)

    def schieb(l, turm):
        a, b, c, d = kasten(l)
        if b - a > X1 - X0 + .01 or d - c > Y1 - Y0 + .01:
            return None
        rein = lambda u, o, lo, hi: max(lo - u, min(0.0, hi - o))
        orte = [(rein(a, b, X0, X1), rein(c, d, Y0, Y1))]
        if turm:          # (first as little as possible, then into a corner: there is more room beside it)
            m = lambda frei: min(1.5, frei / 2)          # (never on the very edge: Bambu Studio says of such a thing that it lies outside)
            mx, my = m(X1 - X0 - (b - a)), m(Y1 - Y0 - (d - c))
            orte += [(dx, dy) for dx in (X0 + mx - a, X1 - mx - b) for dy in (Y1 - my - d, Y0 + my - c)]
        for dx, dy in orte:
            neu = [dict(t, x=round(t['x'] + dx, 3), y=round(t['y'] + dy, 3)) for t in l]
            if not turm:
                return neu, None
            h, hinten = SL.TURM / 2, SL.TURM * (tief - .5)          # (tief: it grows towards the back with thin layers and many colours: Bambu Studio lays its front left corner where we say, and makes it as deep as it needs)
            for ty in range(round(Y1 - hinten), round(Y0 + h) - 1, -4):
                for tx in range(round(20 + innen + h), round(X1 - h) + 1, 4):
                    if all(abs(t['x'] - tx) >= t['gr'][0] / 2 + h + rand + 1 or t['y'] + t['gr'][1] / 2 + rand + 1 <= ty - h or t['y'] - t['gr'][1] / 2 - rand - 1 >= ty + hinten for t in neu):
                        return neu, dict(x=tx, y=ty)
        return None

    def quer(l):
        return [dict(t, x=SL.BETT[0] / 2 - (t['y'] - SL.BETT[1] / 2), y=SL.BETT[1] / 2 + (t['x'] - SL.BETT[0] / 2), gr=[t['gr'][1], t['gr'][0], t['gr'][2]], m=[-t['m'][3], -t['m'][4], -t['m'][5], t['m'][0], t['m'][1], t['m'][2], *t['m'][6:]]) for t in l]
    for turm in ((True, False) if viele else (False,)):
        for dreh, l in ((0, teile), (1, quer(teile))):
            r = schieb(l, turm)
            if r:
                return (*r, dreh)
    a, b, c, d = kasten(teile)
    raise ValueError('Zu groß: %d × %d mm. Der %s druckt höchstens %d × %d mm.' % (round(b - a), round(d - c), DR.kurz(), X1 - X0, Y1 - Y0))


def _slicen(ident, x, wahl, sag, rang='1', von='slicer', s=None):
    """the tower and the supports of an old print can hang over an edge that nobody has reckoned with: then all of it a little further in, as long as there is room; at last without the brim, which reaches out furthest"""
    s = s or A.slicer(ident)
    grund = None
    ohne = dict(s, start=dict(s['start'], einst=dict(s['start']['einst'], rand='aus')))
    viele = len({f for t in s['teile'] for f in [t['f'], *(q['f'] for q in t.get('stuecke') or [])]}) > 1
    for innen, was, tief in ((0, s, 1), *([(0, s, 1.8), (0, s, 2.8), (0, s, 4)] if viele else []), (8, s, 1), (16, s, 1), (28, s, 1), (0, ohne, 1), (8, ohne, 1), (5, None, 1.8 if viele else 1)):
        try:
            if was is None:          # (many things all over the bed: only those near its edge come in)
                was = dict(s, teile=_hereingerueckt(s['teile'], innen))
                return dict(_versuch(ident, x, wahl, sag, rang, von, was, 0, tief), gerueckt=True)
            return _versuch(ident, x, wahl, sag, rang, von, was, innen, tief)
        except RuntimeError as e:
            if 'ragt über' not in str(e):
                raise
            grund = e
        except ValueError as e:
            if not innen and was is s and tief == 1 and not grund:
                raise
            grund = grund or e
    raise grund


def _hereingerueckt(teile, rand):
    import werkstatt_slicer as SL
    if len(teile) < 2:
        raise ValueError('Das Teil ist zu groß.')
    grenze = lambda v, g, lo, hi: min(max(v, lo + g / 2), hi - g / 2)
    l = [dict(t, x=round(grenze(t['x'], t['gr'][0], rand, SL.BETT[0] - rand), 3), y=round(grenze(t['y'], t['gr'][1], SL.VORN + rand, SL.BETT[1] - rand), 3)) for t in teile]
    for i, a in enumerate(l):
        for b in l[:i]:
            if abs(a['x'] - b['x']) < (a['gr'][0] + b['gr'][0]) / 2 + 2 and abs(a['y'] - b['y']) < (a['gr'][1] + b['gr'][1]) / 2 + 2:
                raise ValueError('Dafür ist auf dem Bett kein Platz.')
    return l


def _versuch(ident, x, wahl, sag, rang, von, s, innen, tief=1.0):
    import werkstatt_slicer as SL
    sag('Form holen')
    s = s or A.slicer(ident)
    fil = [dict(f) for f in s['start']['filamente']]
    for k, f in enumerate(x['d']['fil']):
        w = wahl.get(str(f['n']))
        if w:
            fil[k] = dict(stoff=w['stoff'], farbe=w.get('farbe') or '#9AA0A6', duese=2 if fil[k].get('duese') == 2 and DR.zwei() else 1, spule=w['id'])
    e = s['start']['einst']
    if len({SL.familie(f['stoff']) for f in fil}) > 1 and any(f['stoff'] == 'TPU' for f in fil) and DR.zwei():          # (soft and hard in one print: the user's own rule for it, TPU left, the hard one right from its spool outside)
        fil = [dict(f, duese=1 if f['stoff'] == 'TPU' else 2) for f in fil]
    liste, turm, dreh, breit = _enger(s['teile'], len({f for t in s['teile'] for f in [t['f'], *(q['f'] for q in t.get('stuecke') or [])]}) > 1, e.get('randbreite', 5) if e.get('rand') == 'aussen' else 0, innen, tief)
    req = dict(teile=[dict(id=t['id'], f=t['f'], m=t['m'], x=t['x'], y=t['y'], **(dict(stuecke=[q['f'] for q in t['stuecke']]) if t.get('stuecke') else {})) for t in liste], filamente=[{k: f.get(k) for k in ('stoff', 'farbe', 'duese', 'spule')} for f in fil], lage=s['start']['lage'], duese=s['start'].get('duese') or '0.4', **e)
    if e.get('rand') == 'aussen' and breit != e.get('randbreite', 5):
        req.update(dict(randbreite=breit) if breit >= 1 else dict(rand='aus'))
    if turm:
        req['turm'] = turm
    req['name'] = x['name'] if len(s['teile']) > 1 or s['teile'][0]['name'].startswith(('Teil', 'Assembly', 'Baugruppe', 'Object')) else s['teile'][0]['name']
    import werkstatt_bambu
    n = werkstatt_bambu.namen().get(x['name']) or {}          # (its German names, where it came out of Bambu Studio: "01-Kasten-PLA_Teebeutel")
    req['name'] = (n.get('teile') or {}).get(req['name']) or (n.get('deutsch') if req['name'] == x['name'] else None) or req['name']
    sag('Slicen')

    class Schritt(dict):          # (what the slicer writes down for itself is read here)
        def __setitem__(self, k, v):
            dict.__setitem__(self, k, v)
            if k == 'schritt':
                sag(v)
    schritt = Schritt()
    r = SL.still('archiv-' + ident, req, schritt, rang=rang, von=von)
    if not r.get('nas'):
        raise RuntimeError('Der Speicher auf dem Server antwortet nicht.')
    ziel = ABLAGE.druck_ohne_projekt(A.projektname(ident)) / r['datei']
    ids = [f['n'] for f in x['d']['fil']]
    return dict(dreh=dreh, datei=ziel.relative_to(V.NAS).as_posix(), name=r['datei'], minuten=r['minuten'], gramm=r['gramm'], je={str(ids[i]): f.get('gramm') for i, f in enumerate(r['filamente']) if i < len(ids)}, nur_farbe=False, hinweise=[h for h in r.get('hinweise') or []][:3])


def laden(ident):
    import werkstatt_x2d_netz as N
    e = _lies().get(ident) or {}
    if e.get('z') != 'fertig' or not (V.NAS / e['datei']).is_file():
        raise ValueError('Die Datei ist noch nicht fertig.')
    x = A.finde(ident)
    N.laden(V.NAS / e['datei'], e['name'], x['projekt'])
    return N.kurz(e['name'])

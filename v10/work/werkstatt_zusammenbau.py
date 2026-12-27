"""vibeFab: a project nobody has drawn as a whole gets its model out of what was made of it. This lets a project printed out of Bambu Studio, or a relief with no drawing, also be opened in the workbench.

  kann(name)       is there anything to make it from? (checked quickly, for the button)
  vorab(name)      the user is looking at its page: worked out already
  hin(name)        the user's tap: {z: 'fertig', url} or {z: 'laeuft'}, worked out meanwhile; asked again until it is there
  bauen(name)      -> a modell.json as werkstatt_uebernehmen takes it: every thing on the plates of its prints as a part of its own, writing in another colour beside the body it belongs to, every milled piece as its last
                   job leaves it. Each plate and piece lies beside the one before: how they go together is not known yet

name: a folder of Projects, or 'druck:<key>' for what was printed out of Bambu Studio (werkstatt_bambu)."""
import json
import re
import shutil
import threading
import time
from urllib.parse import quote

import werkstatt_ablage as ABLAGE

GEBAUT = ABLAGE.werkstatt('gebaut')
FASSUNG, HOECHSTENS, LUFT = 1, 40, 20.0          # (sources; mm between two of them)
_lock, _laeuft = threading.Lock(), {}


def _drucke(name):
    """[(id in the print archive, name)]: one of each thing, as it was printed last"""
    import werkstatt_projekt as PT
    out, je = [], set()
    for f in PT.roh(name)['drucke']:
        if f.get('archiv') and f.get('form', True) and f['z'] in ('fertig', 'laeuft', 'offen', *(('schlecht',) if f.get('fremd') else ())) and (f.get('platte') is None or f['platte'] not in je):          # (the same plate printed again from another file is one thing)
            je.add(f.get('platte'))
            out.append((f['archiv'], f['name'], f['z'] != 'offen'))
    gedruckt = [q for q in out if q[2]]
    return [q[:2] for q in gedruckt or out]


def _stuecke(name):
    """[(order, its last job that says something of the shape, name)] of the milled pieces"""
    import werkstatt_projekt as PT
    out = []
    l = PT.roh(name)['stuecke']
    l = [s for s in l if not s.get('alt')] or l          # (what a newer one has replaced is not part of the thing)
    for s in l:
        b = s.get('schau') or {}
        if b.get('mappe') and b['mappe'] not in ('druck', 'bestand') and b.get('datei'):
            out.append((b['mappe'], b['datei'], ('Stück %s' % s['teil'] if str(s.get('teil') or '').isdigit() else s.get('teil')) or s.get('titel') or 'Teil'))
    return out


def kann(name):
    try:
        return bool(_drucke(name) or _stuecke(name))
    except (OSError, ValueError, KeyError, LookupError, TypeError) as e:
        print('zusammenbau %s: %s: %s' % (name, type(e).__name__, str(e)[:160]), flush=True)
        return False


def _finde(name):
    import werkstatt_bambu as BA
    return BA.finde(name)


def _farbname(h):
    import colorsys
    r, g, b = (int(h[i:i + 2], 16) / 255 for i in (1, 3, 5))
    t, s, v = colorsys.rgb_to_hsv(r, g, b)
    if v < .22:
        return 'schwarz'
    if s < .13:
        return 'weiß' if v > .85 else 'grau'
    t *= 360
    return next(n for bis, n in ((14, 'rot'), (40, 'orange' if v > .7 else 'braun'), (68, 'gelb'), (165, 'grün'), (200, 'türkis'), (255, 'blau'), (300, 'lila'), (345, 'rosa'), (361, 'rot')) if t < bis)


def _aus_druck(ident, name, ziel, n):
    """the things on one plate -> [{datei, name, farbe, stoff, box}] as they lay on the bed"""
    import werkstatt_archiv as A
    s = A.slicer(ident)
    fil, out = s['start']['filamente'], []
    ordner = ziel / ('p%02d' % n)
    ordner.mkdir()
    gelegt = A.legen(ident, s['teile'], ordner)
    je = {}
    for t, g in zip(s['teile'], gelegt):
        basis = name if len(s['teile']) == 1 else str(t['name'])
        je[basis] = je.get(basis, 0) + 1
        if je[basis] > 1:
            basis += ' %d' % je[basis]
        teile = [(f, fil[q['f']]) for f, q in zip(g['stuecke'], t.get('stuecke') or [])] or [(g['datei'], fil[t['f']])]
        namen = [(q.get('name') or '', q.get('wo') or '') for q in t.get('stuecke') or []]
        gross = max(range(len(teile)), key=lambda i: (ordner / teile[i][0]).stat().st_size)
        for i, (f, x) in enumerate(teile):
            if (ordner / f).stat().st_size < 84 + 4 * 50:
                continue
            fn = 'd%02d_%s' % (n, f)
            shutil.move(str(ordner / f), str(ziel / fn))
            out.append(dict(datei=fn, name=basis if i == gross else ' '.join(q for q in (namen[i][0] if i < len(namen) and namen[i][0] not in ('', 'Körper', 'Assembly') else 'Einlage ' + _farbname(x['farbe']), namen[i][1] if i < len(namen) else '') if q) + ('' if len(s['teile']) == 1 else ', ' + basis), farbe=x['farbe'], stoff=x['stoff']))
    shutil.rmtree(ordner, ignore_errors=True)
    return out


def _aus_fraesen(mappe, datei, name, ziel, n):
    import werkstatt_drei as DREI
    work = ABLAGE.arbeit('gebaut')
    try:
        o = DREI._job(mappe, datei)[1](work)
        cfg, out = json.loads((o / 'netze.json').read_text(encoding='utf-8')), []
        for i, t in enumerate(cfg['teile']):
            fn = 'f%02d_%s' % (n, t['datei'])
            shutil.copyfile(o / t['datei'], ziel / fn)
            out.append(dict(datei=fn, name=name if len(cfg['teile']) == 1 else '%s %d' % (name, i + 1), stoff=re.split(r'\s+\d|,|\(', cfg.get('material') or '')[0].strip()))
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _box(f):
    """x0, y0, x1, y1, z0 of an STL or PLY, without numpy: every corner is read once"""
    import struct
    b = f.read_bytes()
    if b[:3] == b'ply':
        e = b.index(b'end_header\n') + 11
        k = b[:e].decode('ascii', 'replace')
        nv = int(k.split('element vertex ')[1].split()[0])
        breit = sum({'float': 4, 'float32': 4, 'double': 8, 'uchar': 1, 'uint8': 1, 'char': 1, 'int': 4, 'uint': 4, 'short': 2, 'ushort': 2}[z.split()[1]] for z in k.split('element vertex')[1].split('element face')[0].splitlines() if z.startswith('property'))
        p = [struct.unpack_from('<3f', b, e + i * breit) for i in range(0, nv, max(1, nv // 200_000))]
    else:
        m = struct.unpack_from('<I', b, 80)[0]
        p = [struct.unpack_from('<3f', b, 84 + 50 * i + 12 + 12 * j) for i in range(0, m, max(1, m // 60_000)) for j in range(3)]
    return min(q[0] for q in p), min(q[1] for q in p), max(q[0] for q in p), max(q[1] for q in p), min(q[2] for q in p)


def bauen(name, sag=lambda i, n: None):
    drucke, stuecke = _drucke(name)[:HOECHSTENS], _stuecke(name)[:HOECHSTENS]
    ziel = GEBAUT / re.sub(r'[^0-9A-Za-zÄÖÜäöüß_-]+', '_', str(name))
    woraus = json.dumps([FASSUNG, drucke, stuecke], ensure_ascii=False)
    try:          # (made ready when the project's page was opened)
        if json.loads((ziel / 'modell.json').read_text(encoding='utf-8')).get('woraus') == woraus:
            return ziel / 'modell.json'
    except (OSError, ValueError):
        pass
    work = ABLAGE.arbeit('gebaut')
    try:
        gruppen, fehler = [], []
        for n, (ident, was) in enumerate(drucke):
            sag(n + 1, len(drucke) + len(stuecke))
            try:
                gruppen.append(_aus_druck(ident, was, work, n))
            except (OSError, ValueError, KeyError, LookupError, RuntimeError) as e:
                fehler.append('%s: %s' % (was, str(e)[:120]))
        for n, (mappe, datei, was) in enumerate(stuecke):
            sag(len(drucke) + n + 1, len(drucke) + len(stuecke))
            try:
                gruppen.append(_aus_fraesen(mappe, datei, was, work, n))
            except (OSError, ValueError, KeyError, LookupError, RuntimeError) as e:
                fehler.append('%s: %s' % (was, str(e)[:120]))
        for f in fehler:
            print('zusammenbau %s: ohne %s' % (name, f), flush=True)
        gruppen = [g for g in gruppen if g]
        if not gruppen:
            raise ValueError('Zu diesem Projekt gibt es keine Formen.')
        teile, x, y, hoch = [], 0.0, 0.0, 0.0
        breit = max(500.0, 1.4 * sum(b[2] - b[0] for g in gruppen for b in [_box(work / g[0]['datei'])]) / max(1, round(len(gruppen) ** .5)))
        for g in gruppen:
            b = [_box(work / t['datei']) for t in g]
            x0, y0, x1, y1, z0 = min(q[0] for q in b), min(q[1] for q in b), max(q[2] for q in b), max(q[3] for q in b), min(q[4] for q in b)
            if x and x + x1 - x0 > breit:
                x, y, hoch = 0.0, y + hoch + LUFT, 0.0
            teile += [dict(t, ort=[round(x - x0, 3), round(y - y0, 3), round(-z0, 3)]) for t in g]
            x, hoch = x + x1 - x0 + LUFT, max(hoch, y1 - y0)
        (work / 'modell.json').write_text(json.dumps(dict(name=str(name), gebaut=True, woraus=woraus, teile=teile), ensure_ascii=False, indent=1), encoding='utf-8')
        shutil.rmtree(ziel, ignore_errors=True)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(work, ziel)
        return ziel / 'modell.json'
    finally:
        shutil.rmtree(work, ignore_errors=True)


def url(name):
    import werkstatt_uebernehmen as U
    p = U.pid(name)
    e = U._da().get(p) or {}
    return '/p/%s/#vibe=%s' % (quote(p), 'modell' if e.get('rev') else 'chat') if p and (e.get('rev') or e.get('leer')) else ''          # (it is there as soon as its parts are in it; one without any shape begins with the conversation)


_bau = threading.Lock()          # (one at a time: the page and the tap may ask for the same one)
_vorab = set()


def vorab(name):
    """the user looks at the project's page: its parts are put together already, so that the tap finds them"""
    if name in _vorab or name in _laeuft or url(name):
        return
    _vorab.add(name)

    def los():
        time.sleep(2)
        with _bau:
            try:
                bauen(name)
            except Exception as e:
                print('zusammenbau vorab %s: %s: %s' % (name, type(e).__name__, str(e)[:200]), flush=True)
    threading.Thread(target=los, name='zusammenbau-vorab', daemon=True).start()


def hin(name):
    with _lock:
        if url(name):
            return dict(z='fertig', url=url(name))
        j = _laeuft.get(name)
        if j and j['z'] == 'laeuft' or j and j['z'] == 'fehler' and not j.pop('neu', False) and time.time() - j['t'] < 4:
            return {k: j[k] for k in ('z', 'fehler', 'text') if k in j}
        j = _laeuft[name] = dict(z='laeuft', t=time.time())

    def los():
        import werkstatt_uebernehmen as U
        try:
            if kann(name):
                with _bau:
                    f = bauen(name, lambda i, n: j.update(text='Teil %d von %d' % (i, n)))
                j.update(text='Wird eingerichtet')
                U.uebernehmen(name, f)
            else:          # (nothing of it has a shape yet: an empty workbench with its files)
                U.anlegen(name)
            j.update(z='fertig')
        except Exception as e:
            print('zusammenbau %s: %s: %s' % (name, type(e).__name__, str(e)[:300]), flush=True)
            j.update(z='fehler', t=time.time(), fehler=str(e)[:200] if isinstance(e, (ValueError, LookupError)) else 'Das Modell ließ sich nicht bauen.')
    threading.Thread(target=los, name='zusammenbau', daemon=True).start()
    return dict(z='laeuft')

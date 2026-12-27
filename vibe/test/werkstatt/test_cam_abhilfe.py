"""Every repair the milling plan offers has to help (once "clear the corners first" was tapped, the step appeared, but the warning stayed). So: many parts, each with its
proposal and with plans spoilt on purpose; every button (tun) is pressed the way the page does it (cam_plan.wende, grenzen), computed anew, and its message must be gone, with nothing worse in its
place. And the proposal itself: no overload, no warning a button could have taken away.

    /opt/boardcad/bin/python -B test_cam_abhilfe.py [names of parts, or folders with a teil.stl; nothing: all of its own]
NUR='wie vibemill' looks only at this way of spoiling a plan (several with commas). Needs CadQuery and vibemill under VIBEMILL_CODE (/vibemill); writes only into a folder of its own. About a
minute per part on one core"""
import json
import multiprocessing
import os
import random
import shutil
import sys
import tempfile
import time
import warnings
from pathlib import Path

os.environ.setdefault('VIBEMILL_CODE', '/vibemill')
HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(next((o for o in (HIER, *(p / 'v10' / 'work' for p in HIER.parents)) if (o / 'cam_lauf.py').is_file()), HIER)))          # (beside this file, or in the repo's v10/work)
sys.dont_write_bytecode = True
warnings.simplefilter('ignore')


# ---------------------------------------------------------------- the parts: what has gone wrong once, what is close to a bit's size, and a handful by chance
def teile():
    import cadquery as cq
    platte = lambda l, b, h: cq.Workplane('XY').box(l, b, h, centered=False)
    tasche = lambda k, x, y, l, b, z, r=0: k.cut((lambda q: q.edges('|Z').fillet(r) if r else q)(cq.Workplane('XY', origin=(x, y, z)).rect(l, b, centered=False).extrude(60)))
    loch = lambda k, x, y, d, z=-5: k.cut(cq.Workplane('XY', origin=(x, y, z)).circle(d / 2).extrude(60))
    out = {}
    k = tasche(platte(80, 50, 8), 10, 13, 34, 24, 4)
    k = tasche(loch(k, 60, 15, 10), 56, 32, 16, 4, 5)
    out['schraege'] = k.cut(cq.Workplane('XZ', origin=(0, 50, 0)).polyline([(76, 8.001), (80.001, 8.001), (80.001, 5)]).close().extrude(50))
    k = platte(110, 60, 12)          # holes of every size, blind and through
    for i, d in enumerate((3.4, 3.6, 4.0, 5.0, 6.2, 6.6, 7.4, 9.0)):
        k = loch(loch(k, 9 + 13 * i, 15, d, 3), 9 + 13 * i, 42, d)
    out['loecher'] = k
    k = platte(110, 60, 14)          # slots of every width
    for i, b in enumerate((3.5, 4.0, 5.0, 6.3, 6.8, 7.5, 9.0)):
        k = tasche(k, 8 + 14 * i, 10, b, 40, 4)
    out['nuten'] = k
    k = tasche(tasche(platte(120, 90, 20), 20, 15, 80, 60, 11, 6), 75, 50, 16, 16, 7, 3)          # like the real one: a pocket in a pocket, a hole in that, small blind holes at the corners
    k = loch(loch(k, 83, 58, 7.4), 45, 40, 10)
    for x, y in ((8, 8), (112, 8), (8, 82), (112, 82)):
        k = loch(k, x, y, 5, 11)
    out['fussplatte_klein'] = k
    k = platte(90, 60, 10)          # nooks in the outline the thick bit does not get into
    for i, b in enumerate((3.8, 5.0, 7.0)):
        k = k.cut(cq.Workplane('XY', origin=(15 + 25 * i, -1, -1)).rect(b, 16, centered=False).extrude(60))
    out['kerben'] = tasche(k, 20, 30, 50, 20, 6, 4)
    out['kuppel'] = platte(70, 70, 6).union(cq.Workplane('XY').sphere(40).translate((35, 35, -26)).intersect(platte(70, 70, 40)))
    out['scheibe'] = loch(loch(cq.Workplane('XY').circle(35).extrude(12), 0, 0, 30, 6), 0, 0, 22)
    out['klotz'] = platte(60, 40, 15)
    out['stufen'] = tasche(tasche(tasche(platte(80, 60, 18), -1, -1, 40, 62, 13.4), 50, 10, 20, 40, 9.7, 2), 5, 20, 24, 12, 4.2, 2)
    zufall = random.Random(20261222)
    for n in range(6):
        l, b, h = zufall.randint(60, 120), zufall.randint(50, 80), zufall.choice((8, 10, 12, 16, 20))
        k = platte(l, b, h)
        for _ in range(zufall.randint(3, 7)):
            x, y, z = zufall.uniform(6, l - 26), zufall.uniform(6, b - 26), zufall.choice((-5, round(h * zufall.uniform(.2, .8), 1)))
            k = loch(k, x + 9, y + 9, round(zufall.uniform(3.4, 18), 1), z) if zufall.random() < .5 else tasche(k, x, y, zufall.uniform(4, 20), zufall.uniform(4, 20), max(z, 1.5), zufall.choice((0, 1.6, 1.8)))
        out['zufall_%d' % n] = k
    return out


def stl(k, ziel):
    import numpy as np
    v, f = k.val().tessellate(.01, .1)
    t = np.array([p.toTuple() for p in v])[np.array(f)].astype('<f4')
    d = np.zeros(len(t), dtype=[('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')])
    d['v'] = t
    Path(ziel).write_bytes(b'\0' * 80 + np.uint32(len(d)).tobytes() + d.tobytes())


# ---------------------------------------------------------------- the plans: the proposal, and what a hand could do to it
def verdorben(p):
    """-> {what: plan}"""
    kopie = lambda: json.loads(json.dumps(p))
    nach = lambda q, a: next((o for o in q['operationen'] if o['art'] == a), None)
    out = {}
    for name, aus in (('ohne Wände', ['waende']), ('ohne Schruppen', ['schruppen']), ('ohne Schlichten', ['schlichten']), ('nur grob', ['waende', 'schlichten'])):
        q = kopie()
        if all(nach(q, a) for a in aus):
            for a in aus:
                nach(q, a)['an'] = False
            out[name] = q
    q = kopie()
    if nach(q, 'schlichten'):
        nach(q, 'schlichten')['ae'] = .4
        if nach(q, 'waende'):          # (vibemill's order: rows, then walls)
            q['operationen'].sort(key=lambda o: ('schruppen', 'ecken', 'schlichten', 'waende', 'rundungen', 'freischneiden').index(o['art']))
        out['wie vibemill'] = q
    q = kopie()
    if nach(q, 'freischneiden'):
        nach(q, 'freischneiden').update(halten='stege', stege=[])
        q['unterlage'] = 'platte'
        out['ohne Steg'] = q
    q = kopie()
    q.update(seite={'+': '-', '-': '+'}[q['seite'][0]] + q['seite'][1], lage={}, brett=dict(q['brett'], L=280.0, B=190.0, T_min=max(q['brett']['T_min'], 23.0), T_max=max(q['brett']['T_max'], 23.0)))
    out['falsche Seite'] = q
    q = kopie()
    q['brett'] = dict(q['brett'], L=300.0, B=200.0, fehlt=[dict(art='loch', x=q['lage']['x'] + 20, y=q['lage']['y'] + 20, d=16)])
    out['auf dem Loch'] = q
    # what writes and what breaks edges: too big, over the edge, over a step or a hole, two words on one another, a wood nobody has burnt yet, too small for the bit, a line without room, wide chamfers
    birke = dict(holz='Birke', s=.65, f=1000, quelle='Test')
    for name, laser, *schritte in (
            ('Schrift zu groß', birke, dict(hoehe=60.0)), ('Schrift am Rand', birke, dict(hoehe=6.0, x=1.0, y=1.0, wo='')), ('Schrift mittendrin', birke, dict(hoehe=7.0, x=30.0, y=25.0, wo='', drehung=90)),
            ('zwei Schriften', birke, dict(hoehe=5.0, x=25.0, y=9.0, wo='', text='Eins'), dict(hoehe=5.0, x=25.0, y=9.0, wo='', text='Zwei')), ('Schrift ohne Wert', dict(holz='Eiche'), dict()),
            ('Schrift zu fein', {}, dict(wie='fraesen', schrift='klassisch', hoehe=2.0)), ('Linie ohne Platz', birke, dict(rahmen=29.0)), ('Kanten 2 mm', {}, dict(art='fase', breite=2.0, kanten='ueberall'))):
        q = kopie()
        q['laser'] = laser
        for k, s in enumerate(schritte):
            neu = dict(id='z%d' % k, art='beschriften', name='Beschriften', an=True, wie='laser', text='Oma Erika', schrift='schlicht', hoehe=None, x=None, y=None, wo='mitte', drehung=None, werkzeug='', tempo='vorsichtig', tiefe=None, rahmen=0)
            q['operationen'].insert(-1 if q['operationen'][-1]['art'] == 'freischneiden' else len(q['operationen']), dict(neu, **s))
        out[name] = q
    return out


def rechne(C, ordner, plan):
    Path('plan.json').write_text(json.dumps(plan), encoding='utf-8')
    C.main('plan.json', ordner, 'schau')
    return json.loads((Path(ordner) / 'ergebnis.json').read_text(encoding='utf-8'))


def pruefe(auftrag):
    """one part with one more bit in the drawer or not -> [(good?, line)]"""
    name, stl_datei, duenn = auftrag
    import cam_lauf as C
    from cam_plan import grenzen, wende
    C.STILL.append(1)          # (no progress lines here)
    sys.stdout = open(os.devnull, 'w')
    if duenn:          # (the 2 mm bit the user has ordered)
        echt = C.fraeser
        C.fraeser = lambda profil: (lambda d: dict(d, duenn=dict(next(w for w in d.values() if w['d'] < 4), id='duenn', name='2 mm', d=2.0, l=22.0)))(echt(profil))
    ort, zeilen = Path(tempfile.mkdtemp(prefix='cam-test-')), []
    try:
        os.chdir(ort)
        shutil.copyfile(stl_datei, 'teil.stl')
        t = time.time()
        neu = rechne(C, 'aus', dict(name='Test', material=dict(name='Eiche', profil='holz'), unterlage='bett'))
        titel = name + (' + 2 mm' if duenn else '')
        if neu.get('fehler'):
            return [(False, '%s: %s' % (titel, neu['fehler']))]
        offen = [f for f in neu['funde'] if f['kenn'].startswith('last:') or (f['stufe'] in ('stopp', 'warnung') and f.get('tun'))]
        zeilen.append((not offen, '%-28s Vorschlag %5.0f min in %4.1f s  %-46s %s' % (titel, neu['minuten'], time.time() - t, ' '.join('%s%s' % (o['art'], '·%s' % o['ae'] if o['art'] == 'schlichten' else '') for o in neu['plan']['operationen']),
                                                                                '; '.join('%s: %s' % (f['stufe'], f['text']) for f in neu['funde'] if f['kenn'] != 'kein_brett'))))
        for wie, p in dict({'Vorschlag': neu['plan']}, **({} if duenn else verdorben(neu['plan']))).items():
            if os.environ.get('NUR') and wie not in os.environ['NUR'].split(','):          # (only these ways to spoil it: a quick look after a small change)
                continue
            e = neu if wie == 'Vorschlag' else rechne(C, 'aus', p)
            if e.get('fehler'):
                zeilen.append((True, '%-28s   %-16s (geht nicht: %s)' % (titel, wie, e['fehler'])))
                continue
            for f in e['funde']:
                if not f.get('tun'):
                    if f['stufe'] == 'tipp':
                        zeilen.append((False, '%-28s   %-16s TIPP OHNE KNOPF: %s' % (titel, wie, f['text'])))
                    if f['stufe'] in ('stopp', 'warnung') or f['kenn'].startswith('last:'):          # (for what writes and breaks edges there is always something the user can tap)
                        zeilen.append((False if f['op'].startswith('z') else None, '%-28s   %-16s bleibt für den Menschen: %s' % (titel, wie, f['text'])))
                    continue
                q = json.loads(json.dumps(e['plan']))
                for x in f['tun']['edits']:
                    wende(q, x, C.fraeser('holz'))
                grenzen(q, C.fraeser('holz'))
                n = rechne(C, 'danach', q)
                da = {g['kenn'] for g in e['funde']}
                noch = n.get('fehler') or [g['text'] for g in n['funde'] if g['kenn'] == f['kenn']]
                schlimmer = [] if n.get('fehler') else [g['text'] for g in n['funde'] if g['stufe'] in ('stopp', 'warnung') and g['kenn'] not in da]
                gut = not noch and not schlimmer
                zeilen.append((gut, '%-28s   %-16s [%s] %s -> %s' % (titel, wie, f['tun']['text'], f['text'], 'weg, %.0f statt %.0f min' % (n['minuten'], e['minuten']) if gut else 'BLEIBT %s NEU %s' % (noch, schlimmer))))
        return zeilen
    except Exception as ex:          # (one broken part must not hide the others)
        import traceback
        return zeilen + [(False, '%s: %s' % (name, traceback.format_exc()[-900:]))]
    finally:
        os.chdir('/')
        shutil.rmtree(ort, ignore_errors=True)


if __name__ == '__main__':
    basis = Path(tempfile.mkdtemp(prefix='cam-teile-'))
    try:
        ordner = [Path(a) for a in sys.argv[1:] if (Path(a) / 'teil.stl').is_file()]
        namen, auftraege = [a for a in sys.argv[1:] if Path(a) not in ordner], [(o.name, str((o / 'teil.stl').resolve()), False) for o in ordner]
        for name, k in teile().items() if namen or not ordner else ():
            if not namen or name in namen:
                stl(k, basis / (name + '.stl'))
                auftraege += [(name, str(basis / (name + '.stl')), duenn) for duenn in ((False, True) if name in ('schraege', 'nuten', 'zufall_1', 'zufall_4') else (False,))]
        schlecht = zahl = 0
        with multiprocessing.get_context('spawn').Pool(min(4, os.cpu_count() or 1)) as pool:
            for zeilen in pool.imap(pruefe, auftraege):
                for gut, z in zeilen:
                    zahl += gut is not None
                    schlecht += gut is False
                    print({True: 'ok    ', False: 'FEHLER', None: '  ·   '}[gut], z, flush=True)
        print('%d Prüfungen, %d Fehler' % (zahl, schlecht))
        sys.exit(1 if schlecht else 0)
    finally:
        shutil.rmtree(basis, ignore_errors=True)

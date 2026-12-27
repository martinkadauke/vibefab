"""Letters and broken edges (cam_schrift, cam_zier), measured on the real files with vibemill's own checker and with the plan's own one behind it, and that own checker measured too: it only counts when
it finds mistakes that were built into the files on purpose (vibemill's rule P01).

    /opt/boardcad/bin/python -B test_cam_schrift.py [formen] [laeufe] [fehler]          nothing named: all three
NUR='Laser schlicht' runs only this one (several with |). Needs CadQuery and vibemill under VIBEMILL_CODE (/vibemill); writes only into a folder of its own. About three minutes on four cores"""
import json
import math
import multiprocessing
import os
import re
import shutil
import sys
import tempfile
import time
import warnings
from pathlib import Path

os.environ.setdefault('VIBEMILL_CODE', '/vibemill')
HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(next((o for o in (HIER, *(p / 'v10' / 'work' for p in HIER.parents)) if (o / 'cam_lauf.py').is_file()), HIER)))          # (beside this file, or in the repo's v10/work)
sys.path.insert(1, str(HIER))
sys.dont_write_bytecode = True
warnings.simplefilter('ignore')
BIRKE = dict(holz='Birke', s=.65, f=1000, quelle='Test')


# ---------------------------------------------------------------- the letters by themselves
def formen():
    """every font: all signs there, the laser's cells are the letters, its rectangles cover them once, and a groove is as wide as its letter, nowhere wider"""
    import numpy as np
    import shapely
    from shapely.ops import unary_union
    import cam_schrift as S
    F, zeilen = S.lade(), []
    text = 'Oma Erika 2026 äöüÄÖÜß éèçñ !?&+-–.,:;()„“\'"/%€♥★ ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz 0123456789'
    for name in F:
        s = S.setze(F, name, text, 10)
        breit = s['box'][2] - s['box'][0]
        zeilen.append((not s['fehlt'] and breit > 400 and abs(s['box'][0] + s['box'][2]) < .01, '%-14s %d Zeichen, %.0f mm breit, fehlt: %s' % (name, len(text), breit, ' '.join(s['fehlt']) or 'nichts')))
        for h in (4.0, 12.0):
            s = S.setze(F, name, 'Oma Erika &\nßäg 26', h)
            fl = S.als_flaechen(s, S.strichbreite(h))
            g = unary_union(fl)
            m = S.zeilen(fl, .1)[2]
            ist = m.sum() * .01
            z = np.zeros(m.shape, int)
            for a, b, c, d in S.bloecke(m, 160):
                z[a:b, c:d] += 1
            zeilen.append((abs(ist - g.area) < .02 * g.area and z.max() == 1 and bool(((m > 0) <= (z > 0)).all()), '%-14s %4.0f mm Laser: %.2f mm² gebrannt, Buchstaben %.2f mm²' % (name, h, ist, g.area)))
            if s['linien']:
                continue
            for winkel, spitze, tief in ((90.0, .2, 1.4), (30.0, .3, 2.0)):
                t0 = time.time()
                wege = S.furchen(s['flaechen'], winkel, spitze, tief, tief, 1.0)
                # the bit's disc on the surface at every point of its way must lie in the letter: never wider; and what the letter lets a bit of this tip in, it reaches
                p = np.array([q for w in wege for a, b in zip(w, w[1:]) for q in np.linspace(a, b, max(2, int(math.dist(a, b) / .05)))])
                r = spitze / 2 + -p[:, 2] * math.tan(math.radians(winkel / 2))
                shapely.prepare(g)
                rand = shapely.distance(g.boundary, shapely.points(p[:, 0], p[:, 1]))
                innen = shapely.contains_xy(g, p[:, 0], p[:, 1])
                zu_weit = float(np.max(np.where(innen, r - rand, r + rand)))
                deckung = unary_union([shapely.Point(x, y).buffer(q, quad_segs=6) for (x, y, _), q in zip(p[::3], r[::3])])
                offen = g.buffer(-spitze / 2).buffer(spitze / 2).difference(deckung.buffer(.05)).area / g.area
                zeilen.append((zu_weit < spitze / 2 + .06 and offen < .02,          # (its flat tip reaches over a corner's point, and a hairline is still drawn .15 deep)
                               '%-14s %4.0f mm %2.0f°: höchstens %.3f mm über den Buchstaben hinaus, %.2f %% nicht erreicht, %d Wege, %.2f s' % (name, h, winkel, max(0, zu_weit), 100 * offen, len(wege), time.time() - t0)))
    return zeilen


# ---------------------------------------------------------------- whole plans, on the fine grid, with both checkers
def schritt(**k):
    d = dict(id='z%d' % k.pop('nr', 0), art='beschriften', name='Beschriften', an=True, wie='laser', text='Oma Erika 2026', schrift='schlicht', hoehe=None, x=None, y=None, wo='mitte', drehung=None, werkzeug='', tempo='vorsichtig', tiefe=None, rahmen=0)
    return dict(d, **k)


FASE = dict(id='f', art='fase', name='Kanten brechen', an=True, werkzeug='', tempo='vorsichtig', breite=1.0, kanten='aussen')
LAEUFE = {
    'Laser schlicht': ('brettchen', [schritt()]),
    'Laser klassisch, 2 Zeilen, Linie': ('brettchen', [schritt(schrift='klassisch', text='Haus Muster\nseit 2026', rahmen=5)]),
    'Laser geschwungen, hochkant': ('brettchen', [schritt(schrift='schreibschrift', drehung=90, text='Für Oma')]),
    'Laser dünn, vorn rechts': ('brettchen', [schritt(schrift='linie', wo='vorn rechts', hoehe=6.0)]),
    'gefräst klassisch': ('brettchen', [schritt(wie='fraesen', schrift='klassisch')]),
    'gefräst schlicht mit Linie, 180°': ('brettchen', [schritt(wie='fraesen', drehung=180, rahmen=6, text='Brotzeit')]),
    'gefräst geschwungen, tief': ('brettchen', [schritt(wie='fraesen', schrift='schreibschrift', hoehe=16.0, text='Erika', tiefe=1.4)]),
    'gefräst dünn, 30°': ('brettchen', [schritt(wie='fraesen', schrift='linie', hoehe=5.0, werkzeug='gravur_30_03')]),
    'im Taschenboden': ('tablett', [schritt(wie='fraesen', schrift='klassisch', x=50.0, y=30.0, wo='')]),
    'Laser im Taschenboden': ('tablett', [schritt(x=50.0, y=30.0, wo='')]),
    'zwei Schritte, Kanten': ('brettchen', [schritt(wo='hinten', text='Eins', hoehe=7.0), schritt(nr=1, wo='vorn', text='Zwei', hoehe=7.0, wie='fraesen'), dict(FASE, breite=2.0)]),
    'Kanten überall': ('schild', [dict(FASE, breite=1.5, kanten='ueberall')]),
    'Kanten in der Tasche': ('tablett', [dict(FASE, breite=.5, kanten='ueberall')]),
}


def koerper():
    import cadquery as cq
    platte = lambda l, b, h, r: cq.Workplane('XY').box(l, b, h, centered=False).edges('|Z').fillet(r)
    loch = lambda k, x, y, d: k.cut(cq.Workplane('XY', origin=(x, y, -1)).circle(d / 2).extrude(60))
    tasche = cq.Workplane('XY', origin=(10, 10, 7)).rect(80, 40, centered=False).extrude(60).edges('|Z').fillet(6)
    return {'brettchen': platte(100, 60, 10, 8), 'schild': loch(loch(platte(90, 45, 10, 6), 8, 22, 6), 82, 22, 6), 'tablett': platte(100, 60, 10, 8).cut(tasche)}


def plan_fuer(C, teil, schritte, ordner):
    shutil.copyfile(teil, 'teil.stl')
    Path('p.json').write_text(json.dumps(dict(name='Test', material=dict(name='Birke', profil='holz'), unterlage='bett')), encoding='utf-8')
    C.main('p.json', ordner, 'schau')
    p = json.loads((Path(ordner) / 'ergebnis.json').read_text(encoding='utf-8'))['plan']
    ops = p['operationen']
    ops[-1:-1] = [json.loads(json.dumps(s)) for s in schritte]
    return dict(p, laser=BIRKE)


def lauf(auftrag):
    name, teil, schritte = auftrag
    import cam_lauf as C
    from cam_plan import grenzen, rang
    C.STILL.append(1)
    ort = Path(tempfile.mkdtemp(prefix='cam-schrift-'))
    try:
        os.chdir(ort)
        p = plan_fuer(C, teil, schritte, 'aus')
        grenzen(p, C.fraeser('holz'))
        p['operationen'].sort(key=rang)
        Path('p.json').write_text(json.dumps(p), encoding='utf-8')
        t = time.time()
        raus, sys.stdout = sys.stdout, open(os.devnull, 'w')
        try:
            C.main('p.json', 'aus', 'voll')
        finally:
            sys.stdout = raus
        e = json.loads(Path('aus/ergebnis.json').read_text(encoding='utf-8'))
        schlimm = [f['text'] for f in e.get('funde') or [] if f['stufe'] in ('stopp', 'warnung')]
        z = (e.get('pruefung') or {}).get('zier') or []
        return bool(e['ok'] and e['geprueft'] and not schlimm and z), '%-34s %5.0f s  %s  %s' % (name, time.time() - t, ' | '.join(z), '; '.join(schlimm) or e.get('fehler') or '')
    except Exception:
        import traceback
        return False, '%s: %s' % (name, traceback.format_exc()[-900:])
    finally:
        os.chdir('/')
        shutil.rmtree(ort, ignore_errors=True)


# ---------------------------------------------------------------- mistakes built into the files
def verstell(text, was):
    """one mistake in a file -> the file with it"""
    zl = text.split('\n')
    fahrt = re.compile(r'(G[01] )?[XY]')          # (vibemill's post writes G1 only once)
    if was == 'Laser 0,3 mm daneben':
        return '\n'.join(re.sub(r'Y(-?[\d.]+)', lambda m: 'Y%.3f' % (float(m[1]) + .3), z) if z.startswith(('G0 X', 'G1 X')) else z for z in zl)
    if was == 'Laser lässt Zeilen aus':
        g1 = [i for i, z in enumerate(zl) if z.startswith('G1 X')]
        drittel = g1[len(g1) // 3: len(g1) // 3 + max(3, len(g1) // 25)]
        return '\n'.join(re.sub(r'^G1 (.*) F\d+ S[\d.]+$', r'G0 \1 S0', z) if i in set(drittel) else z for i, z in enumerate(zl))
    if was == 'Furchen 0,3 mm zu tief':
        return '\n'.join(re.sub(r'Z(-[\d.]+)', lambda m: 'Z%.3f' % (float(m[1]) - .3), z) for z in zl)
    if was in ('Furche fehlt', 'Kante fehlt'):          # (one whole way of the bit, from where it goes down to where it comes up again: the longest groove, the last edge)
        ab = [i for i, z in enumerate(zl) if z.startswith('G1 Z-')]
        wege = [(i, next(k for k in range(i, len(zl)) if zl[k].startswith('G0 Z'))) for i in ab]
        a, b = max(wege, key=lambda w: w[1] - w[0]) if was[0] == 'F' else wege[-1]
        return '\n'.join(zl[:a] + zl[b:])
    if was in ('Furchen 0,4 mm daneben', 'Kante 0,3 mm zu weit innen'):
        um = -.4 if was[0] == 'F' else .3
        return '\n'.join(re.sub(r'X(-?[\d.]+)', lambda m: 'X%.3f' % (float(m[1]) + um), z) if fahrt.match(z) else z for z in zl)
    raise ValueError(was)


FALSCH = (('Laser schlicht', '_laser.nc', ('Laser 0,3 mm daneben', 'Laser lässt Zeilen aus')), ('gefräst klassisch', 'beschriften.nc', ('Furchen 0,3 mm zu tief', 'Furche fehlt', 'Furchen 0,4 mm daneben')),
          ('Kanten überall', 'kanten_brechen.nc', ('Kante fehlt', 'Kante 0,3 mm zu weit innen')))


def falsch(auftrag):
    name, teil, schritte, datei, fehler = auftrag
    import cam_lauf as C
    from cam_plan import grenzen, rang
    C.STILL.append(1)
    ort, zeilen = Path(tempfile.mkdtemp(prefix='cam-schrift-')), []
    try:
        os.chdir(ort)
        raus, sys.stdout = sys.stdout, open(os.devnull, 'w')
        try:
            p = plan_fuer(C, teil, schritte, 'aus')
            grenzen(p, C.fraeser('holz'))
            p['operationen'].sort(key=rang)
            aus = Path('voll')
            aus.mkdir()
            l, dateien = C.durchlauf(p, True, aus)
            d = next(d for d in dateien if d['datei'].endswith(datei))
            gut = (aus / d['datei']).read_text(encoding='utf-8')
            for was in ('', *fehler):
                (aus / d['datei']).write_text(verstell(gut, was) if was else gut, encoding='utf-8')
                l.funde = []
                r = C.checker(l, dateien, aus)
                eigen = [f['text'] for f in l.funde if f['kenn'] in ('laser_deckt', 'laser_weg', 'furche', 'fase_falsch')]
                zeilen.append((bool(eigen) if was else not eigen and r['ok'], '%-22s %-28s %s' % (name, was or 'ohne Fehler', '; '.join(eigen) or 'nichts gefunden') + '  (' + ' | '.join(r['zier']) + ')'))
        finally:
            sys.stdout = raus
        return zeilen
    except Exception:
        import traceback
        return zeilen + [(False, '%s: %s' % (name, traceback.format_exc()[-900:]))]
    finally:
        os.chdir('/')
        shutil.rmtree(ort, ignore_errors=True)


if __name__ == '__main__':
    will = sys.argv[1:] or ['formen', 'laeufe', 'fehler']
    basis, alle = Path(tempfile.mkdtemp(prefix='cam-schrift-teile-')), []

    def sag(gut, z):
        alle.append(gut)
        print('ok    ' if gut else 'FEHLER', z, flush=True)
    try:
        if 'formen' in will:
            for gut, z in formen():
                sag(gut, z)
        if 'laeufe' in will or 'fehler' in will:
            from test_cam_abhilfe import stl
            for n, k in koerper().items():
                stl(k, basis / (n + '.stl'))
        nur = [n for n in os.environ.get('NUR', '').split('|') if n]
        with multiprocessing.get_context('spawn').Pool(4) as pool:
            a = [pool.apply_async(lauf, ((n, str(basis / (t + '.stl')), s),)) for n, (t, s) in LAEUFE.items() if not nur or n in nur] if 'laeufe' in will else []
            b = [pool.apply_async(falsch, ((n, str(basis / (LAEUFE[n][0] + '.stl')), LAEUFE[n][1], d, f),)) for n, d, f in FALSCH if not nur or n in nur] if 'fehler' in will else []
            for r in a:
                sag(*r.get())
            for r in b:
                for gut, z in r.get():
                    sag(gut, z)
        print('%d Prüfungen, %d Fehler' % (len(alle), len([g for g in alle if not g])))
        sys.exit(0 if all(alle) else 1)
    finally:
        shutil.rmtree(basis, ignore_errors=True)

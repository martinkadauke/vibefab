"""The board is milled from below, turned over its long edge, milled from above: do both sides fit together? Each side's files go through vibemill's own checker on a board of their own; then the wood that
is left from both simulations is laid over each other as it lies in the mill the second time, and held against the part itself, its upper and its lower face. A place that is off, or mirrored wrong,
shows at once. (The checker looks at one side at a time: this sum of both is made here.)

    /opt/boardcad/bin/python -B test_cam_wenden.py [names]
Needs CadQuery and vibemill under VIBEMILL_CODE (/vibemill); writes only into a folder of its own. About two minutes per part"""
import json
import os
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
GEGEN = {'+Z': '-Z', '-Z': '+Z', '+X': '-X', '-X': '+X', '+Y': '-Y', '-Y': '+Y'}


def koerper():
    import cadquery as cq
    platte = lambda l, b, h, r: cq.Workplane('XY').box(l, b, h, centered=False).edges('|Z').fillet(r)
    tasche = lambda k, x, y, l, b, z0, z1, r=0: k.cut((lambda q: q.edges('|Z').fillet(r) if r else q)(cq.Workplane('XY', origin=(x, y, z0)).rect(l, b, centered=False).extrude(z1 - z0)))
    loch = lambda k, x, y, d, z0=-1, z1=60: k.cut(cq.Workplane('XY', origin=(x, y, z0)).circle(d / 2).extrude(z1 - z0))
    out = {}
    k = tasche(platte(90, 55, 14, 7), 30, 12, 48, 30, 9, 60, 4)          # above a pocket; below another one at another place, a hole that is wider below, and a step along the left edge
    k = tasche(tasche(k, 42, 8, 34, 16, -1, 4, 3), -5, -5, 13, 70, -1, 3)
    out['beidseitig'] = loch(loch(k, 20, 42, 6), 20, 42, 13, -1, 4)
    k = platte(80, 50, 12, 6).edges('<Z').chamfer(2)          # all round broken below: the skin has nothing under it anywhere
    out['rundum'] = tasche(tasche(k, 24, 16, 30, 16, -1, 4, 3), 12, 7, 56, 36, 8, 60, 5)
    k = cq.Workplane('XY').polyline([(0, 0), (84, 0), (84, 26), (40, 48), (0, 48)]).close().extrude(12)          # no two sides alike, turned on the board
    out['schief'] = loch(tasche(tasche(k, 8, 8, 30, 18, -1, 5, 3), 46, 8, 28, 12, 7, 60, 3), 24, 38, 8)
    return out


def unten(p):
    """the side below as werkstatt_cam._sicht makes it from the plan"""
    p = json.loads(json.dumps(p))
    oben = sorted({o['werkzeug'] for o in p['operationen'] if o.get('an', True) and o['art'] in ('schruppen', 'freischneiden')})
    return dict(p, operationen=[], seite=GEGEN[p['seite']], von_unten=True, oben=oben)


def rechne(C, p, ordner, art):
    Path('p.json').write_text(json.dumps({k: v for k, v in p.items() if k != 'wenden' or not p.get('von_unten')}), encoding='utf-8')
    C.main('p.json', ordner, art)
    return json.loads((Path(ordner) / 'ergebnis.json').read_text(encoding='utf-8'))


def holz_nach(C, ordner):
    """vibemill's checker over the files of one side once more -> the wood it leaves"""
    spec, alt = json.loads((Path(ordner) / 'pruefung.json').read_text(encoding='utf-8')), Path.cwd()
    os.chdir(ordner)
    try:
        p = C.Pruefer(spec)
        for d in spec['datei'].split(', '):
            p.lauf(d)
    finally:
        os.chdir(alt)
    return p


def pruefe(name, k, drehung=None):
    import numpy as np
    import cam_lauf as C
    from cam_plan import grenzen
    from test_cam_abhilfe import stl
    C.STILL.append(1)
    ort, zeilen, t0 = Path(tempfile.mkdtemp(prefix='cam-wenden-')), [], time.time()
    raus, sys.stdout = sys.stdout, open(os.devnull, 'w')
    try:
        os.chdir(ort)
        stl(k, 'teil.stl')
        e = rechne(C, dict(name=name, material=dict(name='Birke', profil='holz'), unterlage='bett'), 'v', 'schau')
        p = e['plan']
        if drehung is not None:          # (turned on the board, and not in its corner)
            p.update(lage=dict(x=30.0, y=26.0, drehung=drehung), brett=dict(p['brett'], id='', L=190.0, B=150.0))
        knopf = [f['tun']['text'] for f in e['funde'] if f['kenn'] in ('unter', 'seite') and f.get('tun')]
        zeilen.append(('Unterseite mitfräsen' in knopf, '%s: Vorschlag %s, Knopf %s' % (name, p['seite'], knopf)))
        p['wenden'] = True
        grenzen(p, C.fraeser('holz'))
        a = rechne(C, p, 'oben', 'voll')
        b = rechne(C, unten(a['plan']), 'unten', 'voll')
        for wie, x in (('Oberseite', a), ('Unterseite', b)):
            schlimm = [f['text'] for f in x.get('funde') or [] if f['stufe'] in ('stopp', 'warnung')]
            zeilen.append((bool(x['ok'] and x.get('geprueft') and not schlimm), '%s: %s %.0f min, %s' % (name, wie, x.get('minuten') or 0, x.get('fehler') or '; '.join(schlimm) or 'vibemills Prüfer: OK, sonst: ' + '; '.join(f['text'] for f in x['funde']))))
        # ---- both simulations over each other, in the frame of the second clamping
        A, U = holz_nach(C, 'oben'), holz_nach(C, 'unten')
        l = C.Lauf(a['plan'], True)
        B, T = l.B, l.Tmin
        m = l.teil
        hoch = lambda q, x, y: q.h[np.clip(((y - q.Y[0, 0]) / (q.Y[1, 0] - q.Y[0, 0])).round().astype(int), 0, q.h.shape[0] - 1), np.clip(((x - q.X[0, 0]) / (q.X[0, 1] - q.X[0, 0])).round().astype(int), 0, q.h.shape[1] - 1)]
        x0, x1, y0, y1 = U.spec['rohteil'][:4]          # (the checker looks at a piece of the board; beside it nothing was milled)
        inU = (l.X > x0 + .1) & (l.X < x1 - .1) & (B - l.Y > y0 + .1) & (B - l.Y < y1 - .1)
        oben = hoch(A, l.X, l.Y)
        darunter = -T - np.where(inU, hoch(U, l.X, B - l.Y), 0.0)          # (what is taken from below is measured from the other face; y runs the other way)
        soll_o, soll_u = l.top, -T + l.leer
        from scipy import ndimage
        spanne = lambda S: ndimage.maximum_filter(np.nan_to_num(S, nan=-99), size=5) - ndimage.minimum_filter(np.nan_to_num(S, nan=-99), size=5)
        glatt_o, glatt_u = m & (spanne(soll_o) < .06), m & (spanne(np.where(m, soll_u, -T)) < .06)
        rund = 3.4          # (corners stay as round as the thinnest bit: there wood may be left)
        for wie, ist, soll, glatt, vz in (('oben', oben, soll_o, glatt_o, 1), ('unten', darunter, soll_u, glatt_u, -1)):
            ab = (ist - soll) * vz          # (+: wood too much, -: too little)
            zu_tief = float((glatt & (ab < -.12)).sum()) / max(1, int(glatt.sum()))
            kern = ndimage.binary_erosion(glatt, iterations=int(rund / l.res))
            rest = float((kern & (ab > .12)).sum()) / max(1, int(kern.sum()))
            zeilen.append((zu_tief < .002 and rest < .002, '%s: %s im Teil %.2f %% zu tief, %.2f %% Rest (von %d Zellen), schlimmste Stelle %.2f / %.2f mm' % (name, wie, 100 * zu_tief, 100 * rest, int(glatt.sum()), float(ab[glatt].min()), float(ab[kern].max(initial=0)))))
        # ---- does the part still hang on something, and is it thick enough where it does?
        haut = (oben - darunter)[l.kanal_m & ~ndimage.binary_fill_holes(m) & (ndimage.minimum_filter(l.S, 5) > l.S - .05)]          # (not right at a step of the channel's floor)
        zeilen.append((float(np.percentile(haut, .5)) > .4 and float(np.median(haut)) < 2.2, '%s: im Kanal bleiben %.2f bis %.2f mm stehen (Mitte %.2f)' % (name, float(np.percentile(haut, .5)), float(np.percentile(haut, 99.5)), float(np.median(haut)))))
        zeilen.append((Path('oben/wenden.png').is_file() and 'Auftrag 2 von 2' in Path('oben/EINRICHTEN.md').read_text(encoding='utf-8') and 'Auftrag 1 von 2' in Path('unten/EINRICHTEN.md').read_text(encoding='utf-8'), '%s: Anleitungen mit Wenden, %.0f s' % (name, time.time() - t0)))
        ziel = os.environ.get('BEHALTEN')
        if ziel:
            shutil.rmtree(Path(ziel) / name, ignore_errors=True)
            shutil.copytree(ort, Path(ziel) / name)
    except Exception:
        import traceback
        zeilen.append((False, '%s: %s' % (name, traceback.format_exc()[-1200:])))
    finally:
        sys.stdout = raus
        os.chdir('/')
        shutil.rmtree(ort, ignore_errors=True)
    return zeilen


if __name__ == '__main__':
    alle = []
    for name, k in koerper().items():
        if len(sys.argv) > 1 and name not in sys.argv[1:]:
            continue
        for gut, z in pruefe(name, k, 90 if name == 'schief' else None):
            alle.append(gut)
            print('ok    ' if gut else 'FEHLER', z, flush=True)
    print('%d Prüfungen, %d Fehler' % (len(alle), len([g for g in alle if not g])))
    sys.exit(0 if alle and all(alle) else 1)

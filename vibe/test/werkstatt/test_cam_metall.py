"""Milling metal and plastic (cam_metall): right cutters, right values, never plunging vertically into solid material, tabs instead of skin, wording. Small parts, computed with the real runner and checked with vibemill's checker.
The cutter itself is traced again (own height field): how much stands under it when it plunges vertically? Called like test_cam_platte."""
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path

if not os.environ.get('SCHON'):
    os.environ.update(SCHON='1', VIBEMILL_CODE=os.environ.get('VIBEMILL_CODE') or '/vibemill', VIBEMILL_APP_DATEN=tempfile.mkdtemp())
    py = os.environ.get('BOARD_CAD_PYTHON') or '/opt/boardcad/bin/python'
    os.execv(py, [py, '-B', *sys.argv])
sys.path.insert(0, os.environ['VIBE_WORK'])
import cadquery as cq
import numpy as np
from scipy import ndimage
import cam_lauf as C
import cam_metall as MT
import cam_plan as CP
from vibemill import opferplatte

C.STILL.append(1)
schlecht = 0
os.chdir(tempfile.mkdtemp())
opferplatte.eingetragen = lambda *a, **k: dict(name='MDF', dicke_mm=17.9, sperren=[])


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:700] for m in mehr]), flush=True)


# ---- what it would have in stock: everything from the catalog
BITS = {p: C.fraeser(p) for p in ('holz', 'alu', 'messing', 'kunststoff')}
ist('in Metall nur Fräser, auf denen es steht', set(BITS['alu']) <= {'spiral_o_metall_3175x12', 'spiral_o_metall_1x3', 'sorotec_l2s_m_0100', 'sorotec_l2sa_0200l', 'fase_90', 'gravur_30_02_metall', 'gravur_60_01_metall', 'einschneider_spetool_alu_3175x12', 'kugel_metall_3175x10'}
    and 'spiral_o_metall_3175x12' in BITS['messing'] and not any('sorotec' in i for i in BITS['messing']) and not any(i in BITS['alu'] for i in ('spiral_o_3175x25', 'spiral_o_6x22', 'spiral_o_2x12', 'gravur_30_03')), BITS['alu'].keys(), BITS['messing'].keys())
ist('Kunststoff nimmt die Holzfräser', 'spiral_o_3175x25' in BITS['kunststoff'] and not any('metall' in i for i in BITS['kunststoff']), BITS['kunststoff'].keys())
w = BITS['alu']['spiral_o_metall_3175x12']
ist('Werte vom Hersteller, die Tiefe vom Giraffen', (w['n'], w['f'], w['fz'], w['ap']) == (12000, 500, 200, .3) and BITS['messing']['spiral_o_metall_3175x12']['ap'] == .1 and BITS['messing']['spiral_o_metall_3175x12']['f'] == 300, w)
ist('Rundungen macht in Metall die Kugel', set(i for i, w in BITS['alu'].items() if w['typ'] == 'kugel') == {'kugel_metall_3175x10'} and BITS['messing']['kugel_metall_3175x10']['ap'] == .1)


wo = []          # (wo senkrecht ins Material gegangen wird, je Zug: x, y, Tiefe)


def senkrecht(dateien, l):
    """traces every file (0.2 mm cells) -> the most material that stands under the cutter center when it plunges vertically, and the deepest it goes into solid material per pass"""
    res = .2
    nx, ny = int(l.L / res) + 40, int(l.B / res) + 40
    h = np.full((ny, nx), -99.0)
    h[20:20 + int(l.B / res), 20:20 + int(l.L / res)] = 0
    stich, tief = [], 0.0
    wo.clear()
    for d in dateien:
        i = d['info']
        r = d['w']['d'] / 2
        n = int(r / res) + 1
        jj, ii = np.mgrid[-n:n + 1, -n:n + 1]
        m = np.hypot(ii, jj) * res <= r
        jj, ii = jj[m], ii[m]
        x, y, z, a = (np.asarray(i[k], float) for k in ('_x', '_y', '_z', '_art'))
        for s in np.nonzero(a == 1)[0]:
            lang = math.hypot(x[s + 1] - x[s], y[s + 1] - y[s])
            k = max(1, int(math.ceil(lang / .4)))
            for q in range(1, k + 1):
                t = q / k
                px, py, pz = x[s] + (x[s + 1] - x[s]) * t, y[s] + (y[s + 1] - y[s]) * t, z[s] + (z[s + 1] - z[s]) * t
                J, I = np.clip(int(py / res) + 20 + jj, 0, ny - 1), np.clip(int(px / res) + 20 + ii, 0, nx - 1)
                hier = h[J, I] - pz
                hier[h[J, I] < -90] = 0
                g = float(hier.max())
                if g > .02:
                    tief = max(tief, g) if lang > .05 else tief
                    if lang <= .05 and float((hier > .02).mean()) > .5:          # (half the face in the material)
                        stich.append(g)
                        wo.append((x[s], y[s], g))
                h[J, I] = np.where(h[J, I] < -90, h[J, I], np.minimum(h[J, I], pz))
    return max(stich, default=0.0), len(stich), tief


def steglaengen(l, d, res=.1):
    """how long each tab really is after all files, measured at half its height straight across the middle of the channel"""
    out = []
    for q in l.stege_da:
        zoll = -l.Tmin + q['hoehe'] / 2
        s = np.arange(-15, 15, res)
        P = np.column_stack([q['x'] + q['tx'] * s, q['y'] + q['ty'] * s])
        steht = np.ones(len(s), bool)
        for e in d:
            i, r = e['info'], e['w']['d'] / 2
            x, y, z, a = (np.asarray(i[k], float) for k in ('_x', '_y', '_z', '_art'))
            for k in np.nonzero(a == 1)[0]:
                if min(z[k], z[k + 1]) > zoll:
                    continue
                A, B = np.array([x[k], y[k]]), np.array([x[k + 1], y[k + 1]])
                L2 = float(((B - A) ** 2).sum())
                t = np.clip(((P - A) @ (B - A)) / L2, 0, 1) if L2 > 1e-12 else np.zeros(len(P))
                zz = z[k] + (z[k + 1] - z[k]) * t
                steht &= ~((np.hypot(*(P - (A + t[:, None] * (B - A))).T) <= r) & (zz <= zoll))
        m = len(s) // 2
        if not steht[m]:
            out.append(0.0)
            continue
        u, o = m, m
        while u > 0 and steht[u - 1]:
            u -= 1
        while o < len(s) - 1 and steht[o + 1]:
            o += 1
        out.append((o - u + 1) * res)
    return out


def plan(material, prof, brett, **k):
    return dict(dict(name='Test', material=dict(name=material, profil=prof), unterlage='platte', brett=dict(brett), operationen=[]), **k)


def lauf(teil, p, voll=True):
    cq.exporters.export(teil, 'teil.stl', tolerance=.02)
    aus = Path(tempfile.mkdtemp())
    l, d = C.durchlauf(p, False, aus)
    l, d = C.abhilfen(l, d, aus, 2, 9e9)
    if voll:
        l, d = C.durchlauf(C.rein(l.plan), True, aus)
        pr = C.checker(l, d, aus)
        P = C.ordner(l, d, aus, pr)
        C.packe(l, d, aus / 'bahn.vc1')
        return l, d, pr, C.ergebnis(l, d, P, pr, 0), aus
    return l, d, None, None, aus


# ---- 1. an aluminum plate with a pocket, a large hole and four screw holes
platte = cq.Workplane('XY').box(60, 40, 8, centered=False).cut(cq.Workplane('XY', origin=(8, 10, 4)).rect(26, 20, centered=False).extrude(9)).cut(cq.Workplane('XY', origin=(47, 20, -1)).circle(5).extrude(20))
for x, y in ((4, 4), (56, 4), (4, 36), (56, 36)):
    platte = platte.cut(cq.Workplane('XY', origin=(x, y, -1)).circle(1.7).extrude(20))
alu = dict(L=110.0, B=80.0, T_min=8.0, T_max=8.0)
l, d, pr, e, aus = lauf(platte, plan('Aluminium 6082', 'alu', alu))
ist('Alu-Platte: der Prüfer sagt OK, nichts gesperrt', pr['ok'] and e['ok'], pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde])
print('      ', '%.0f min' % e['minuten'], [(o['art'], o['werkzeug'], o['ap'], o['f']) for o in l.plan['operationen']], [(f['stufe'], f['text'][:80]) for f in l.funde])
ist('Schruppen, Wände, Flächen, Ausschneiden, alles mit dem Metallfräser', [o['art'] for o in l.plan['operationen']] == ['schruppen', 'waende', 'schlichten', 'freischneiden'] and {o['werkzeug'] for o in l.plan['operationen']} == {'spiral_o_metall_3175x12'}, l.plan['operationen'])
cut = l.plan['operationen'][-1]
ist('Stege halten es, klein genug zum Absägen', cut['halten'] == 'stege' and len(cut['stege']) >= 3 and all(s['hoehe'] <= 1.0 and s['breite'] <= 6.5 for s in cut['stege']), cut)
stich, wie_oft, tief = senkrecht(d, l)
ist('nie senkrecht ins Volle, höchstens ein Zug Tiefe an einem Steg', stich <= .32, 'am tiefsten %.2f, %d-mal' % (stich, wie_oft))
orte = sorted({(round(q[0]), round(q[1])) for q in wo})
ist('nirgends gestochen: Auch in die engen Schraublöcher (3,4 mm) geht es in einer Spirale', not [q for q in wo if q[2] > .06], orte, [q for q in wo if q[2] > .06][:5])
ist('und das kostet kaum Zeit', e['minuten'] < 110, e['minuten'])
sl = steglaengen(l, d)
ist('ein Steg ist so lang, wie dransteht: 3 mm', all(2.7 <= s <= 3.6 for s in sl), sl, [q['breite'] for q in l.stege_da])
ist('nichts zu warnen, und die Last ist nirgends höher als ein voller Schnitt', not [f for f in l.funde if f['stufe'] in ('stopp', 'warnung') or f['kenn'].startswith('last:')] and max(float(q['last'].max()) for q in d) < 1.4, [(f['stufe'], f['text']) for f in l.funde], [round(float(q['last'].max()), 2) for q in d])
nc = ''.join((aus / q['datei']).read_text() for q in d)
fs = [float(f) for f in re.findall(r'F(\d+(?:\.\d+)?)', nc)]
ist('nirgends schneller als 500, Drehzahl 12000', max(fs) <= 500 and set(re.findall(r'S(\d+)', nc)) == {'12000'}, max(fs), set(re.findall(r'S(\d+)', nc)))
ist('höchstens 2 mm in die Opferplatte', l.mdf['bis'] <= 2, l.mdf)
md, ein = (aus / 'EINRICHTEN.md').read_text(encoding='utf-8'), json.loads((aus / 'einrichten.json').read_text(encoding='utf-8'))
ist('die Anleitung redet von Metall: entfetten, Brille, sägen und feilen, und nirgends von Holz oder Brett', all(w in md for w in ('Spiritus', 'Schutzbrille', 'Metallsäge', 'Nichts sprühen')) and not re.search('WD-40|Pratze', md) and sum('rille' in c for c in ein['checkliste']) <= 1 and not re.search(r'\bHolz|\bBrett', md + json.dumps(ein, ensure_ascii=False)),
    re.findall(r'.{20}(?:\bHolz|\bBrett).{20}', md + json.dumps(ein, ensure_ascii=False))[:5])
ist('auch die Funde', not any(re.search(r'\bHolz|\bBrett', f['text']) for f in l.funde), [f['text'] for f in l.funde])

# ---- 2. a small brass gear: the thick cutter does not fit into the gaps, and the message names which one could
m_, z_ = 1.5, 20
rad = cq.Workplane('XY').circle(m_ * (z_ + 2) / 2).extrude(4)
for k in range(z_):
    rad = rad.cut(cq.Workplane('XY').transformed(rotate=(0, 0, 360 / z_ * k), offset=(0, 0, -1)).center(m_ * z_ / 2 + .3, 0).rect(4.2, 2.4).extrude(9))
rad = rad.cut(cq.Workplane('XY', origin=(0, 0, -1)).circle(4).extrude(9))
l, d, pr, e, aus = lauf(rad, plan('Messing', 'messing', dict(L=70.0, B=70.0, T_min=4.0, T_max=4.0)), voll=False)
eng = [f['text'] for f in l.funde if f['kenn'] == 'eng']
ist('Zahnrad: zu enge Lücken werden gesagt, mit dem Fräser, der es könnte', bool(eng) and 'ginge es' in eng[0], eng, [f['text'] for f in l.funde])
ist('und Messing läuft mit 300 und 0,1 mm', all(o['f'] <= 300 and o['ap'] <= .1 + 1e-9 for o in l.plan['operationen']), l.plan['operationen'])

# ---- 3. lettering on brass: milled, shallow, with the pointed metal cutter
schild = cq.Workplane('XY').box(60, 24, 3, centered=False)
p = plan('Messing CuZn37', 'messing', dict(L=100.0, B=60.0, T_min=3.0, T_max=3.0))
cq.exporters.export(schild, 'teil.stl')
l, d = C.durchlauf(p, False, Path(tempfile.mkdtemp()))
q = C.rein(l.plan)
CP.wende(q, dict(was='neu', art='beschriften', text='MARLON'), l.wz)
CP.grenzen(q, l.wz)
ist('eine neue Schrift auf Metall wird gefräst, nicht gelasert', next(o for o in q['operationen'] if o['art'] == 'beschriften')['wie'] == 'fraesen', q['operationen'])
try:
    CP.wende(q, dict(was='feld', op=next(o for o in q['operationen'] if o['art'] == 'beschriften')['id'], feld='wie', text='laser'), l.wz)
    ist('Lasern auf Metall wird abgelehnt', False)
except ValueError as x:
    ist('Lasern auf Metall wird abgelehnt', 'nur auf Holz' in str(x), x)
l, d, pr, e, aus = lauf(schild, q)
s = e['schrift'][next(o['id'] for o in l.plan['operationen'] if o['art'] == 'beschriften')]
ist('Schild mit Schrift: OK, drei Zehntel tief', pr['ok'] and e['ok'] and .05 <= s['tiefe'] <= .32 and 'metall' in s['bit'], pr['fehler'][:3], s, [(f['stufe'], f['text']) for f in l.funde])

# ---- 3a. disabled steps: in metal this is no longer a hint but a stop
stufen = cq.Workplane('XY').box(50, 40, 9, centered=False).cut(cq.Workplane('XY', origin=(25, -1, 5)).rect(30, 50, centered=False).extrude(9)).cut(cq.Workplane('XY', origin=(6, 8, 3)).rect(14, 24, centered=False).extrude(9))
l, d, pr, e, aus = lauf(stufen, plan('Aluminium', 'alu', dict(L=100.0, B=90.0, T_min=9.0, T_max=9.0)))
ist('Teil mit Stufen: OK, ohne Warnung zur Last', pr['ok'] and e['ok'] and not [f for f in l.funde if f['kenn'].startswith('last:')], pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde])
for weg_ in ('schruppen', 'waende'):
    if weg_ == 'waende':          # (8 mm tief: da stehen vor den Zeilen hohe Streifen an den Wänden)
        l, d, _, _, _ = lauf(platte, plan('Aluminium 6082', 'alu', alu), voll=False)
    q = C.rein(l.plan)
    next(o for o in q['operationen'] if o['art'] == weg_)['an'] = False
    l2, d2 = C.durchlauf(q, True, Path(tempfile.mkdtemp()))          # (computed exactly: without it nothing goes to the mill)
    f = [f for f in l2.funde if f['kenn'].startswith('last:')]
    ist('ohne „%s“: gesperrt' % weg_ if weg_ == 'schruppen' else 'ohne „%s“: gesagt, was zu viel ist' % weg_, any(x['stufe'] == 'stopp' for x in f) if weg_ == 'schruppen' else bool(f) or max(float(q_['last'].max()) for q_ in d2) < 1.8, [(x['stufe'], x['text']) for x in l2.funde], [round(float(q_['last'].max()), 1) for q_ in d2])

# ---- 3b. wide holes: what the channel would leave in the middle never lies loose
ringe = cq.Workplane('XY').circle(32).circle(26).extrude(5).union(cq.Workplane('XY', origin=(60, 0, 0)).circle(20).circle(12).extrude(5)).union(cq.Workplane('XY', origin=(20, -4, 0)).rect(40, 8, centered=False).extrude(5)).cut(cq.Workplane('XY', origin=(0, 0, -1)).circle(26).extrude(9)).cut(cq.Workplane('XY', origin=(60, 0, -1)).circle(12).extrude(9))
for stoff, prof in (('Aluminium', 'alu'), ('Birke Multiplex', 'holz')):
    l, d, pr, e, aus = lauf(ringe, plan(stoff, prof, dict(L=170.0, B=110.0, T_min=5.0, T_max=5.0), operationen=[]), voll=prof == 'alu')
    if prof == 'holz' and l.cut['halten'] != 'stege':
        q = C.rein(l.plan)
        CP.wende(q, dict(was='halten', text='stege'), BITS['holz'], {})
        l, d = C.durchlauf(q, False, aus)
    innen = [q for q in l.stege_da if q['innen']]

    ist('%s: nichts liegt lose' % stoff, not [f for f in l.funde if f['kenn'] in ('lose', 'haelt_nicht')] and (not pr or pr['ok']), [(f['stufe'], f['text']) for f in l.funde], pr and pr['fehler'][:3])
    ist('%s: die große Scheibe hängt an eigenen Stegen, oder das Loch ist ganz ausgeräumt' % stoff, len(innen) in (0, 2, 3) and (prof != 'alu' or len(innen) >= 2), len(innen), len(l.stege_da))
    mitte = ndimage.label(ndimage.binary_fill_holes(l.teil) & ~l.teil)[0]
    voll_da = [float((l.S[mitte == k] > l.boden + .3).sum()) * l.res ** 2 for k in range(1, mitte.max() + 1)]
    ist('%s: im kleinen Loch bleibt nichts stehen' % stoff, min(voll_da) < 1, voll_da)

# ---- 3c. half a millimeter of sheet
l, d, pr, e, aus = lauf(cq.Workplane('XY').box(50, 30, .5, centered=False).cut(cq.Workplane('XY', origin=(25, 15, -1)).circle(5).extrude(3)), plan('Alublech', 'alu', dict(L=100.0, B=80.0, T_min=.5, T_max=.5)))
ist('Blech 0,5 mm: der Prüfer sagt OK', pr['ok'] and e['ok'], pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde], [(q['breite'], q['hoehe']) for q in l.stege_da])

# ---- 3d. a block with no room for three tabs around it; and a pocket with a round hole that is not milled twice
l, d, pr, e, aus = lauf(cq.Workplane('XY').box(6, 6, 3, centered=False), plan('Aluminium', 'alu', dict(L=70.0, B=70.0, T_min=3.0, T_max=3.0)))
ist('winziger Klotz: OK, mit zwei Stegen', pr['ok'] and e['ok'] and len(l.stege_da) == 2, pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde], len(l.stege_da))
loch = cq.Workplane('XY').box(50, 30, 8, centered=False).cut(cq.Workplane('XY', origin=(25, 15, -1)).circle(5).extrude(20))
l, d, pr, e, aus = lauf(loch, plan('Aluminium', 'alu', dict(L=100.0, B=80.0, T_min=8.0, T_max=8.0)))
i = next(q for q in d if q['art'] in ('waende', 'schlichten'))['info']
z_ = np.asarray([z for z, a in zip(i['_z'][1:], i['_art']) if a == 1])
hoch_ = int((np.diff(z_) > .25).sum())
ist('Loch Ø 10: jede Ebene einmal, von oben nach unten', pr['ok'] and hoch_ < 40, hoch_, e['minuten'])

# ---- 4. what is not possible, and change of material
hoch = cq.Workplane('XY').box(40, 30, 15, centered=False)
try:
    lauf(hoch, plan('Aluminium', 'alu', dict(L=90.0, B=70.0, T_min=15.0, T_max=15.0)), voll=False)
    ist('zu hoch für die kurzen Metallfräser wird gesagt', False)
except C.PlanFehler as x:
    ist('zu hoch für die kurzen Metallfräser wird gesagt', 'Aluminium' in str(x) and '11 mm' in str(x), x)
cq.exporters.export(platte, 'teil.stl', tolerance=.02)
l, d = C.durchlauf(plan('Eiche', 'holz', alu), False, Path(tempfile.mkdtemp()))
q = C.rein(l.plan)
alle = dict(profile=dict(holz='Holz', tropenholz='x', **MT.NAMEN), fraeser={p: list(v.values()) for p, v in BITS.items()})
sagt = CP.wende(q, dict(was='material', text='alu'), BITS['holz'], alle)
CP.grenzen(q, BITS['alu'])
ist('von Holz auf Alu: jeder Schritt bekommt Fräser und Werte für Alu', sagt == 'Jetzt für Aluminium' and all(o['werkzeug'] in BITS['alu'] and o['f'] <= 500 and o['ap'] <= .3 for o in q['operationen']) and q['operationen'][-1]['halten'] == 'stege', q['operationen'])
r = json.loads(json.dumps(q))
sagt = CP.wende(r, dict(was='material', text='holz'), BITS['alu'], alle)
CP.grenzen(r, BITS['holz'])
weg = lambda l_: [{k: v for k, v in o.items()} for o in l_]
ist('und zurück auf Holz ist alles wie vorher', sagt == 'Jetzt für Holz' and weg(r['operationen']) == weg(C.rein(l.plan)['operationen']), r['operationen'], C.rein(l.plan)['operationen'])
l, d = C.durchlauf(q, False, Path(tempfile.mkdtemp()))
ist('und so rechnet es auch', not [f for f in l.funde if f['stufe'] == 'stopp'], [f['text'] for f in l.funde])
l, d = C.durchlauf(plan('Eiche', 'holz', alu), False, Path(tempfile.mkdtemp()))
ist('Holz danach wieder ohne Rampe', C.bahnen.Bahn is C.BAHN)

# ---- 5. Kunststoff
l, d, pr, e, aus = lauf(platte, plan('POM', 'kunststoff', alu))
ist('Kunststoff: OK, mit Stegen', pr['ok'] and e['ok'] and l.plan['operationen'][-1]['halten'] == 'stege', pr['fehler'][:3], [(f['stufe'], f['text']) for f in l.funde])
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

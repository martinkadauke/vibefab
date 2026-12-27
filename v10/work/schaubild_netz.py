"""vibeFab: a workpiece of the mill as it looks after one job -> meshes for the show picture (werkstatt_schaubild.py).
What matters is the result of THIS job, not the end of the whole project: the piece as it then sits in the machine, stub and all.

Runs on the compute server (environment cam-py312), in a job folder with vibemill's own code beside it (vm/, a read-only copy) and the
milling folders of the NAS at /nas/CNC:   python3 schaubild_netz.py <folder id> <job file> <output dir>
vibemill reads its own G-code and knows its bits; here only the state is drawn finer than for its small pictures:
  flat work   its height field after the job, on a finer grid (after the last job a piece cut free stands alone, as vibemill shows it)
  round work  (4th axis) vibemill says for each voxel cut or not; here how far under the cut it lies, so the surface runs smoothly between
              the voxels (marching cubes)"""
import json
import math
import os
import sys
import types
from pathlib import Path

sys.path.insert(0, 'vm')
os.environ.setdefault('VIBEMILL_NAS', '/nas')
if 'VIBEMILL_APP_DATEN' not in os.environ:          # (beside its job on the compute server; when somebody reads this module out of vibeFab's own folder, never in there)
    import tempfile
    os.environ['VIBEMILL_APP_DATEN'] = os.path.abspath('vmdaten') if os.path.isdir('vm') else tempfile.mkdtemp(prefix='vmdaten-')
os.makedirs(os.environ['VIBEMILL_APP_DATEN'], exist_ok=True)
sys.modules.setdefault('markdown', types.SimpleNamespace(markdown=lambda t, *a, **k: t))          # (vibemill turns the folder's guide into HTML; nobody reads it here)
import numpy as np
from scipy import ndimage

import brett_loecher as BL
import cam_job as J
import cam_zeit as CZ
import fertig_form as FF
import laserton as LT
from vibemill.app import bahn, bilder, mappen


def ply(pfad, ecken, dreiecke, farbe=None):
    kopf = 'ply\nformat binary_little_endian 1.0\nelement vertex %d\nproperty float x\nproperty float y\nproperty float z\n' % len(ecken)
    felder = [('p', '<f4', 3)]
    if farbe is not None:
        kopf += 'property uchar red\nproperty uchar green\nproperty uchar blue\n'
        felder.append(('c', 'u1', 3))
    v = np.zeros(len(ecken), dtype=felder)
    v['p'] = ecken
    if farbe is not None:
        v['c'] = farbe
    f = np.zeros(len(dreiecke), dtype=[('n', 'u1'), ('i', '<i4', 3)])
    f['n'] = 3
    f['i'] = dreiecke
    with open(pfad, 'wb') as h:
        h.write((kopf + 'element face %d\nproperty list uchar int vertex_indices\nend_header\n' % len(dreiecke)).encode('ascii'))
        h.write(v.tobytes())
        h.write(f.tobytes())


def tiefe(infos, werkzeuge, r, vres):
    """for every voxel how far (mm) it lies under all cuts of these files; negative: cut away"""
    hy, hz, x_lo, x_hi = r['halb_y'], r['halb_z'], -r['backen'], max(0.0, r['x_bis'])
    R, res = math.hypot(hy, hz) + 1.0, max(.15, vres * .8)
    nx, ny, nz = (max(2, int(math.ceil(v / vres))) for v in (x_hi - x_lo, 2 * hy, 2 * hz))
    xs = x_lo + (np.arange(nx) + .5) * vres
    ys, zs = -hy + (np.arange(ny) + .5) * vres, -hz + (np.arange(nz) + .5) * vres
    Y, Z = np.meshgrid(ys, zs, indexing='ij')
    feld = np.minimum(np.minimum(hy - np.abs(Y), hz - np.abs(Z))[None], np.minimum(xs - x_lo, x_hi - xs)[:, None, None]).astype(np.float32)
    lagen = sorted({round(a) % 360 for e in infos for a, k in zip(e['_a'], e['_art']) if k == 1})
    for a in lagen:
        rad = math.radians(a)
        oben = hy * abs(math.sin(rad)) + hz * abs(math.cos(rad))
        h, _ = bilder.simulieren(infos, werkzeuge, x_hi - x_lo + 2 * res, 2 * R, res, x0=x_lo - res, y0=-R, oben=oben + .5, lage=a)
        c, s = math.cos(rad), math.sin(rad)
        y2, z2 = Y * c - Z * s, Y * s + Z * c
        jj, ii = (y2 + R) / res - .5, (xs - (x_lo - res)) / res - .5
        for i in range(nx):          # (slice by slice: the whole block at once would not fit the job's memory)
            hx = ndimage.map_coordinates(h, [jj, np.full(jj.shape, ii[i])], order=1, mode='nearest')
            np.minimum(feld[i], hx - z2, out=feld[i])
        print('Lage %d°' % a, flush=True)
    return feld, (x_lo, -hy, -hz)


def rund(teil, bis, m, ordner, vres):
    from skimage.measure import marching_cubes
    werkzeuge = {int(w.get('t', 0)): w for d in m['dateien'] for w in d.get('werkzeuge', [])}
    infos = [bahn.lesen(ordner / 'makera' / x['datei']) for x in teil['dateien'][:bis + 1]]
    r = bilder.dreh_info(infos[0])
    ganz = bis == len(teil['dateien']) - 1          # (only the very last job can cut the piece off: then it is the piece alone)
    if ganz and len(infos) > 1:
        davor, ursprung = tiefe(infos[:-1], werkzeuge, r, vres)
        letzt, _ = tiefe(infos[-1:], werkzeuge, r, vres)
        feld = np.minimum(davor, letzt)
    else:
        feld, ursprung = tiefe(infos, werkzeuge, r, vres)
        davor = feld
    fest, vorher = feld > 0, davor > 0
    marken, n = ndimage.label(fest)
    am_futter = set(np.unique(marken[0][fest[0]]).tolist()) - {0}
    groesse, drin = np.bincount(marken.ravel(), minlength=n + 1), np.bincount(marken[vorher], minlength=n + 1)
    frei = [k for k in range(1, n + 1) if ganz and k not in am_futter and drin[k] >= .9 * groesse[k] and groesse[k] >= .05 * vorher.sum()]
    behalten = marken == max(frei, key=lambda k: groesse[k]) if frei else np.isin(marken, list(am_futter)) if am_futter else fest
    nah = ndimage.binary_dilation(behalten, iterations=2)
    glatt = ndimage.gaussian_filter(np.where(nah, np.clip(feld, -vres, vres), -vres), .65)
    v, f, _, _ = marching_cubes(np.pad(glatt, 1, constant_values=-vres), 0, spacing=(vres,) * 3)
    roh.append([[round(float(x), 2) for x in ursprung], [round(float(u + (n - 1) * vres), 2) for u, n in zip(ursprung, feld.shape)]])
    return v + np.array(ursprung) - .5 * vres, f[:, ::-1].astype(np.int32), None


roh = []          # (the block the last one was cut from, as its corners say it: what still reaches its ends is not the piece, fertig_form.py)


_lesen = bahn.lesen


def _mit_pfad(pfad):
    return dict(_lesen(pfad), _pfad=str(pfad))


bahn.lesen = _mit_pfad          # (how dark the laser burns stands in the file, not in vibemill's reading of it)
LT.in_bilder(bilder, lambda e: LT.staerke(e['_pfad'], e['_zeile']))


def main():
    mid, datei, ziel = sys.argv[1], sys.argv[2], Path(sys.argv[3])
    ziel.mkdir(parents=True, exist_ok=True)
    m, ordner, aus, von_oben = mappen.mappe(mid), mappen.ordner_fuer(mid), [], False
    alle = J.werkstuecke(mid)
    hier = [(t, next(n for n, x in enumerate(t['dateien']) if x['datei'] == datei)) for t in alle if any(x['datei'] == datei for x in t['dateien'])]
    if not hier:
        raise SystemExit('Dieser Job steht nicht in der Mappe: %s' % datei)
    for i, (teil, bis) in enumerate(hier):
        if teil.get('dreh'):
            r = bilder.dreh_info(bahn.lesen(ordner / 'makera' / teil['dateien'][0]['datei']))
            lang = max(r['backen'] + max(0, r['x_bis']), 2 * r['halb_y'], 2 * r['halb_z'])
            v, f, c = rund(teil, bis, m, ordner, max(.2, round(lang / 420, 2)))
        else:
            lo, echt, fein = BL.loecher(m, teil['dateien'][0]['datei']), bilder.simulieren, .2
            if bis < len(teil['dateien']) - 1:          # (a small job on a big board from close up, like its 3D: the letters of a dedication are nothing from a metre away. The last one shows the finished piece)
                x = teil['dateien'][bis]
                d = next((q for q in m.get('dateien') or [] if q.get('datei') == x['datei']), {})
                e, _ = J.lies(ordner / 'makera' / x['datei'], {int(w.get('t', 0)): w for w in d.get('werkzeuge') or []}, Path(x['datei']).stem)
                da = CZ.nah(teil, bis, J.ins_brett(e, x), lo, CZ.orte_davor(ordner, m, teil, bis)) if len(e['_x']) > 1 else None
                if da:
                    teil, lo, _ = da
                    fein, von_oben = .06, True
            L, B, _ = teil['dateien'][0]['stock']
            if lo:          # (vibemill's boards are whole: what is missing in this one is taken out before the first job)
                def mit(infos, wz, L, B, res, start=None, *a, **k):
                    if start is None and lo:
                        nx, ny = int(math.ceil(L / res)), int(math.ceil(B / res))
                        start = (BL.ausschneiden(np.zeros((ny, nx)), res, list(lo), -1000.0), np.zeros((ny, nx), bool))
                        lo.clear()
                    return echt(infos, wz, L, B, res, start, *a, **k)
                bilder.simulieren = mit
            letzt = None
            for letzt in bilder.stufen_rechnen(mid, teil, res=max(fein, round(max(L, B) / 1000, 2))):
                if letzt[0] == Path(datei).stem:
                    break
            _, v, c, f, _ = letzt
            if not (np.asarray(c) != 255).any():
                c = None
        if not len(f):
            continue
        # what is finished stands alone, without the board or the block it came from (fertig_form.py: fixed rules, the same for every piece)
        frei, cm3 = None, 0.0
        try:
            v, f, c, frei, cm3 = FF.heraus(v, f, c, roh[-1] if teil.get('dreh') and roh else None, bool(teil.get('dreh')))
        except (ValueError, IndexError, MemoryError) as e:
            print('Fertigteil: %s: %s' % (type(e).__name__, e), flush=True)
        if frei:
            print('Herausgelöst:', frei, flush=True)
        toene = [] if teil.get('dreh') or c is None else [q for g in J.guesse(m, teil) for q in [g['farbe']] if q and (np.asarray(c) == J.HZ.rgb(q)).all(1).any()]          # (resin is no burnt wood: these faces get a stuff of their own, schaubild_szene.py)
        fn = 'teil_%d.ply' % i
        ply(ziel / fn, np.asarray(v, dtype=np.float32), np.asarray(f), c)
        aus.append(dict(datei=fn, name=datei, rund=bool(teil.get('dreh')), harz=list(dict.fromkeys(toene)), frei=frei, cm3=round(cm3, 2), **(dict(stock=roh[-1]) if teil.get('dreh') and roh else {}), masse=[round(float(x), 1) for x in np.ptp(np.asarray(v), axis=0)], dreiecke=len(f)))
        print(fn, aus[-1]['masse'], len(f), 'Dreiecke', flush=True)
    (ziel / 'netze.json').write_text(json.dumps(dict(teile=aus, material=m.get('material') or '', titel=m.get('titel') or '', von_oben=von_oben), ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main()

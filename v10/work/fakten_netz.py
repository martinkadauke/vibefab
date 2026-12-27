"""vibeFab: how much every job of an order takes away (werkstatt_fakten.py). Runs on the compute server (cam-py312) beside the reckoning code, like schaubild_netz.py:
    python3 fakten_netz.py <order> <folder>     -> <folder>/fakten.json: {jobs: {file: {danach: cm³ still there after it, weg: cm³ taken away or None, laser: cm² burnt}}, fertig: cm³ of the finished pieces, roh: cm³ of the stock}
All jobs of a piece go through one run of the simulation, one after the other: a tenth of the time of asking for each by itself."""
import json
import math
import sys
from pathlib import Path

import schaubild_netz as SN
import numpy as np

FF, J, bahn, bilder, mappen = SN.FF, SN.J, SN.bahn, SN.bilder, SN.mappen


def rund(teil, m, ordner):
    """[(file, cm³ after it)] of a piece on the 4th axis, cm³ of the block, cm³ of the finished piece or 0"""
    werkzeuge = {int(w.get('t', 0)): w for d in m['dateien'] for w in d.get('werkzeuge', [])}
    r = bilder.dreh_info(bahn.lesen(ordner / 'makera' / teil['dateien'][0]['datei']))
    lang = max(r['backen'] + max(0, r['x_bis']), 2 * r['halb_y'], 2 * r['halb_z'])
    vres, feld, out, davor = max(.25, round(lang / 300, 2)), None, [], None
    for x in teil['dateien']:
        f, _ = SN.tiefe([bahn.lesen(ordner / 'makera' / x['datei'])], werkzeuge, r, vres)
        davor, feld = feld, f if feld is None else np.minimum(feld, f)
        out.append((x['datei'], float((feld > 0).sum()) * vres ** 3 / 1000))
        print(*out[-1], flush=True)
    # is the last one the one that cuts it off? then the biggest part that hangs nowhere is the piece
    marken, n = SN.ndimage.label(feld > 0)
    futter = set(np.unique(marken[0]).tolist()) - {0}
    gr = np.bincount(marken.ravel(), minlength=n + 1)
    frei = [int(gr[k]) for k in range(1, n + 1) if k not in futter and gr[k] > .02 * gr[1:].sum()]
    fertig = max(frei) * vres ** 3 / 1000 if frei else 0.0
    if not fertig:          # (it still hangs on its stump: the same rules as for its photo take it off)
        try:
            v, f, _ = SN.rund(teil, len(teil['dateien']) - 1, m, ordner, max(vres, .3))
            _, _, _, los, cm3 = FF.heraus(v, f, None, SN.roh[-1], True)
            fertig = cm3 if los else 0.0
        except (ValueError, IndexError, MemoryError) as e:
            print('Fertigteil:', type(e).__name__, e, flush=True)
    return out, (feld.size) * vres ** 3 / 1000, fertig


def brett(mid, teil):
    """the same of a board, and cm² burnt by the laser"""
    out, echt, ganz, L, B, T = [], bilder.netz, bilder.nur_teile, 0, 0, 0
    letzt = []

    def netz(oben, unten, l_o, res):
        out.append([float(np.maximum(oben - unten, 0).sum()) * res * res / 1000, float(np.asarray(l_o).sum()) * res * res / 100])
        return echt(oben, unten, l_o, res)

    def nur(oben, unten, dick):          # (the last picture shows the piece alone: what this job has taken away is told by the board as it was)
        letzt.append(np.maximum(oben - unten, 0).sum())
        return ganz(oben, unten, dick)
    bilder.netz, bilder.nur_teile = netz, nur
    try:
        L, B, T = (float(v) for v in teil['dateien'][0]['stock'])
        res, fertig = max(.3, round(max(L, B) / 700, 2)), 0.0
        for n, (_, v, c, f, _) in enumerate(bilder.stufen_rechnen(mid, teil, res=res)):
            if n == len(teil['dateien']) - 1 and len(f):
                if letzt:
                    out[-1][0] = float(letzt[-1]) * res * res / 1000
                try:
                    fertig = FF.heraus(v, f, c if (np.asarray(c) != 255).any() else None)[4]
                except (ValueError, IndexError, MemoryError) as e:
                    print('Fertigteil:', type(e).__name__, e, flush=True)
        return [(x['datei'], *o) for x, o in zip(teil['dateien'], out)], L * B * T / 1000, fertig
    finally:
        bilder.netz, bilder.nur_teile = echt, ganz


def main():
    mid, ziel = sys.argv[1], Path(sys.argv[2])
    ziel.mkdir(parents=True, exist_ok=True)
    m, ordner, jobs, roh, fertig = mappen.mappe(mid), mappen.ordner_fuer(mid), {}, 0.0, 0.0
    for teil in J.werkstuecke(mid):
        try:
            l, r, g = rund(teil, m, ordner) if teil.get('dreh') else brett(mid, teil)
        except Exception as e:          # (one piece that cannot be reckoned keeps the others)
            print('Teil:', type(e).__name__, e, flush=True)
            continue
        voll = r
        for d, cm3, *mehr in l:
            jobs[d] = dict(danach=round(cm3, 2), weg=round(max(0.0, voll - cm3), 2), laser=round(mehr[0], 1) if mehr else 0.0)
            voll = cm3
        if r - voll > .01 * r:          # (pins set into the sacrificial board: no piece is made of that)
            roh, fertig = roh + r, fertig + g
    (ziel / 'fakten.json').write_text(json.dumps(dict(jobs=jobs, roh=round(roh, 1), fertig=round(fertig, 2))), encoding='utf-8')


if __name__ == '__main__':
    main()

"""vibeFab: the original model of a project, as it was drawn before anything was made of it, put together from its files (werkstatt_ganzbild.py). Runs in the CAD environment (numpy):

  modell_form.py <modell.json> <folder>     -> teil_<n>.stl in millimetres, everything where it belongs, and teile.json: [{file, name, farbe, stoff, box}]

modell.json lies in Projects/<project>/modell beside the STL files it names: {name, teile: [{datei, name, stoff, farbe "#rrggbb", ort [x, y, z], dreh [x, y, z] in degrees, about x, then y, then z}]}. The same file may be there
several times. A mesh finer than a picture can show is thinned."""
import json
import struct
import sys
from pathlib import Path

import numpy as np

import drei_form as D

FEIN = 600_000
STOFFE = [(r'\b(?:sand|kies|erde|splitt)\b', 'sand', '#d9c08c'), (r'terrakotta|keramik|beton|\bton\b|ziegel|naturstein|granit', 'stein', '#b86b47'), ('alu|stahl|edelstahl|zink', 'alu', '#c9ccd0'), ('messing|bronze', 'messing', '#e3b866'), ('kupfer', 'messing', '#d9895f'), ('massaranduba|padouk|mahagoni', 'holz', '#7a3a28'), ('nuss', 'holz', '#7a5034'), ('kirsch', 'holz', '#a96a42'), ('buche', 'holz', '#d0a077'),
          ('eiche', 'holz', '#bd9059'), ('esche|ahorn|birke|sperrholz|multiplex|pappel|linde', 'holz', '#dcbf92'), ('kiefer|fichte|tanne|leimholz', 'holz', '#dfb67c'), ('mdf', 'holz', '#a9825a'), ('holz', 'holz', '#d0a26c')]


def main(quelle, ziel):
    import re
    q, z = Path(quelle), Path(ziel)
    m, out, da = json.loads(q.read_text(encoding='utf-8')), [], {}
    for n, t in enumerate(m['teile']):
        f = q.parent / t['datei']
        if f.resolve().parent != q.parent.resolve():
            raise SystemExit('Nur Dateien neben modell.json: %s' % t['datei'])
        if f not in da:
            da[f] = D.duenner(*D.lies(f), FEIN)
        v, i = da[f]
        x, y, w = np.radians([float(a) for a in t.get('dreh') or (0, 0, 0)])
        c, s = np.cos, np.sin
        r = np.array([[c(w), -s(w), 0], [s(w), c(w), 0], [0, 0, 1]]) @ np.array([[c(y), 0, s(y)], [0, 1, 0], [-s(y), 0, c(y)]]) @ np.array([[1, 0, 0], [0, c(x), -s(x)], [0, s(x), c(x)]])
        v = v @ r.T * float(t.get('massstab') or 1) + np.array([float(a) for a in t.get('ort') or (0, 0, 0)])
        a = np.zeros(len(i), np.dtype([('n', '<f4', 3), ('v', '<f4', (3, 3)), ('a', '<u2')]))
        a['v'] = v[i]
        fn = 'teil_%03d.stl' % n
        (z / fn).write_bytes(b'\0' * 80 + struct.pack('<I', len(i)) + a.tobytes())
        wort = str(t.get('stoff') or '').lower()
        kind, farbe = next(((k, h) for w_, k, h in STOFFE if re.search(w_, wort)), ('' if m.get('werkbank') else 'kunststoff', '#b9bcc0'))          # (off the workbench, and nobody said what it is of: it looks as it did in the drawing)
        farbe = t.get('farbe') or farbe
        out.append(dict(file=fn, name=t.get('name') or f.stem, farbe=[int(farbe[k:k + 2], 16) / 255 for k in (1, 3, 5)], stoff=kind, box=[round(float(b), 2) for b in (*v.min(0), *v.max(0))]))
    (z / 'teile.json').write_text(json.dumps(out, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])

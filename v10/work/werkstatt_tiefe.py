"""vibeFab: how deep a job goes into the spoil board, and that none goes too deep (the limit is 0.2 cm into the MDF, better less).

The file alone does not tell. The height is touched off at one spot, and the MDF is not flat: where it stands higher than under that spot, the same cut goes deeper; where it lies lower, a skin
stays under the part. So the lowest cuts of the file are laid over the height map of the board that is screwed on, read the way vibemill reads it.

  pruefe(folder, job, plan)   None: on the bare bed, or nothing comes that far down. Else dict(bis, von, haut, dick, wo, karte): the deepest place and the shallowest one (mm into the MDF), the
                              share of the through cuts that leave a skin, how thick that skin is and where, and whether this board has been measured at all
  geloest() · gilt(map)       the board has been taken off or screwed on anew: what was measured before that does not hold any more"""
import json
import math
import os
import re
import subprocess
import threading
import time

import werkstatt_ablage as ABLAGE
import werkstatt_cam as C
import werkstatt_fraese as F
from cam_plan import MDF_MAX as MAX

PY = os.environ.get('BOARD_CAD_PYTHON', '/opt/boardcad/bin/python')
NENNT = re.compile(r'Fräst ([\d.,]+) mm in die ')          # (vibemill's own words: the file against the board's thickness, without the map)
_lock, _merk = threading.Lock(), {}

# in millimetre squares: the lowest cut in each, over the map there, against the spot that is touched off. A cut that should stay above the MDF counts too: where the MDF stands high it may reach it
_RECHNE = '''import json, sys
sys.dont_write_bytecode = True; d = json.load(sys.stdin); sys.path.insert(0, d["code"])
import numpy as np
from vibemill.app import bahn, hoehenkarte
e, T = bahn.lesen(d["datei"]), d["T"]
x, y, z, a = (np.asarray(e[k], float) for k in ("_x", "_y", "_z", "_art"))
s = np.nonzero((a == 1) & (np.minimum(z[:-1], z[1:]) < -T + 1.5))[0] if len(a) else []
if e.get("dreh") or not len(s): print("null"); sys.exit()
n = np.maximum(1, np.ceil(np.hypot(x[s + 1] - x[s], y[s + 1] - y[s]))).astype(int); w = np.repeat(s, n)
k = np.arange(len(w)) - np.repeat(np.cumsum(n) - n, n); f, g = k / np.repeat(n, n), (k + 1) / np.repeat(n, n)
an = lambda q, t: q[w] + (q[w + 1] - q[w]) * t
X, Y, Z = an(x, (f + g) / 2), an(y, (f + g) / 2), np.minimum(an(z, f), an(z, g))
r = np.lexsort((Z, np.floor(Y), np.floor(X))); X, Y, Z = X[r], Y[r], Z[r]
q = np.ones(len(X), bool); q[1:] = (np.floor(X[1:]) != np.floor(X[:-1])) | (np.floor(Y[1:]) != np.floor(Y[:-1])); X, Y, Z = X[q], Y[q], Z[q]
soll, (xo, yo), (px, py) = -Z - T, d["versatz"], d["stelle"]
if d["punkte"]:
    H = hoehenkarte.hoehe_fn(dict(punkte=d["punkte"], zeit=d["zeit"])); h0 = H(px + xo, py + yo)
    ist = soll + np.array([H(u + xo, v + yo) for u, v in zip(X, Y)]) - h0
else: ist = soll
durch = soll > .02; i = int(ist.argmax()); u = np.where(durch, ist, 9e9) if durch.any() else -ist; m = u <= u.min() + .05
print(json.dumps(dict(bis=float(ist[i]), von=float(ist[int(u.argmin())]), haut=float((ist[durch] < .03).mean()) if durch.any() else 0.0, duenn=[float(X[m].mean()), float(Y[m].mean())])))'''


def geloest():
    """off the bed, on it again or only unscrewed: it never lies the same twice (vibemill up to 0c5af91 keeps the map as long as the same board is entered)"""
    ABLAGE.werkstatt('opferplatte_ab.json').write_text(json.dumps(dict(t=time.time())), encoding='utf-8')
    C.karte_weg()


def _gemerkt(k):
    try:
        return float(json.loads(ABLAGE.werkstatt('opferplatte_ab.json').read_text(encoding='utf-8'))[k])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def neue_flaeche(t):
    """it has been planed (t: when): what was measured on it before does not hold any more. But it lies where it lay: a planed board once counted as unscrewed, and its place had to be found again"""
    ABLAGE.werkstatt('opferplatte_ab.json').write_text(json.dumps(dict(t=ab(), flaeche=max(t, _gemerkt('flaeche')))), encoding='utf-8')
    C.karte_weg()


def ab():
    """when it was last taken off, laid on or unscrewed; 0: never, as far as anyone knows"""
    return _gemerkt('t')


def gilt(k):
    if not (k or {}).get('gueltig'):
        return False
    los = max(ab(), _gemerkt('flaeche'))
    if not los:
        return True
    try:
        return time.mktime(time.strptime(str(k.get('zeit'))[:16], '%Y-%m-%d %H:%M')) + 59 >= los
    except ValueError:
        return False


def _genau(datei, T, stelle, versatz, karte):
    s = datei.stat()
    key = (str(datei), s.st_size, s.st_mtime_ns, T, tuple(stelle), tuple(versatz), str(karte.get('zeit')), json.dumps(karte.get('punkte') or []))
    with _lock:          # (one at a time: whoever asks for the same job meanwhile gets this answer)
        if key not in _merk:
            r = subprocess.run([PY, '-I', '-B', '-c', _RECHNE], input=json.dumps(dict(code=str(C.CAM), datei=str(datei), T=T, stelle=stelle, versatz=versatz, punkte=karte.get('punkte') or [], zeit=karte.get('zeit'))),
                               capture_output=True, text=True, timeout=60, env=dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', HOME=os.environ.get('HOME') or '/tmp'))
            if r.returncode:
                raise RuntimeError((r.stderr or '').strip()[-300:])
            if len(_merk) > 200:
                _merk.clear()
            _merk[key] = json.loads(r.stdout)
        return _merk[key]


def _grob(plan, stelle, versatz, karte):
    """the file cannot be read: vibemill's number, and on top the highest point of the map under the whole path. Rather too much than too little"""
    m = next((m for m in (NENNT.search(str(h)) for h in plan.get('hinweise') or []) if m), None)
    if not m:
        return None
    tief, pts, b = float(m[1].replace(',', '.')), karte.get('punkte') or [], plan.get('bahn') or []
    if pts and len(b) == 4:
        nah = sorted(pts, key=lambda p: math.hypot(p[0] - stelle[0] - versatz[0], p[1] - stelle[1] - versatz[1]))[:4]
        unter = [p[2] for p in pts if b[0] - 20 <= p[0] - versatz[0] <= b[2] + 20 and b[1] - 20 <= p[1] - versatz[1] <= b[3] + 20] or [p[2] for p in nah]
        tief += max(0.0, max(unter) - min(p[2] for p in nah))
    return dict(bis=tief, von=tief, haut=0.0, duenn=stelle)


def _wo(p, stock):
    """'hinten links': which part of the board"""
    quer = '' if len(stock) < 2 else 'vorn' if p[1] < stock[1] / 3 else 'hinten' if p[1] > stock[1] * 2 / 3 else ''
    laengs = 'links' if p[0] < stock[0] / 3 else 'rechts' if p[0] > stock[0] * 2 / 3 else ''
    return ' '.join(x for x in (quer, laengs) if x) or 'in der Mitte'


def pruefe(mid, datei, plan, stelle=None):
    """plan: vibemill's start plan of this job. stelle: where the height was touched off, if an earlier job did that"""
    st, stelle = plan.get('stock') or [], stelle or plan.get('antasten')
    if not plan.get('unterlage') or plan.get('dreh') or len(st) < 3 or not stelle:
        return None
    k = (F._leise('/api/opferplatte', 15) or {}).get('karte') or {}
    k, versatz = k if gilt(k) else {}, plan.get('versatz') or [0.0, 0.0]
    folgt, da = bool(plan.get('brettcheck') or plan.get('z_bezug')), bool(k)          # (such a file follows the board up and down: it goes as deep everywhere as it says)
    if folgt:
        k = {}
    try:
        r = _genau(F.V.NAS / 'CNC' / str(mid) / 'makera' / str(datei), float(st[2]), [float(v) for v in stelle[:2]], [float(v) for v in versatz[:2]], k)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
        print('depth in the spoil board:', mid, datei, type(e).__name__, str(e)[-200:], flush=True)
        r = _grob(plan, stelle, versatz, k)
    if not r or r['bis'] <= .02:
        return None
    return dict(bis=round(r['bis'], 2), von=round(r['von'], 2), haut=round(r['haut'], 3), dick=round(max(0.0, -r['von']), 2), wo=_wo(r['duenn'], st), karte=da or folgt)

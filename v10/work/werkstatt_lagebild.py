"""vibeFab: how the board lies for one job, drawn from what is really there: the sacrificial board with its holes, the wood with its holes, the pins by name, the tool setter, where the probe comes down, what has
been cut and what this job cuts. Before, the page showed the drawing vibemill had made when the order came: two titles over each other, no hole in the board, no pins.

  kurz(m, datei, bleibt)   for the job's page (vibe-lagebild.js); bleibt: the height is known, nothing is probed. None: an order on the 4th axis, or one that says too little

What the path cuts takes a few seconds, once for every version of the order: in the background, kept in zwischen/lagebild. Until then the drawing has everything else."""
import hashlib
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import brett_loecher as BL
import werkstatt_ablage as ABLAGE
import werkstatt_fraese as F
import werkstatt_opferstueck as OP

PY = os.environ.get('BOARD_CAD_PYTHON') or 'python3'
_lock = threading.RLock()
_lauf = dict(key='', fehler={})


def _eingabe(m, bl):
    import werkstatt_aufbau as AU
    bits = {**{str(t): AU._schichten(q) for t, q in AU._bits(m).items()}, str(AU.LASER): AU.MODUL}
    out = []
    for b in bl:
        p = F.V.NAS / 'CNC' / m['id'] / 'makera' / b['datei']
        try:
            s = p.stat()
        except OSError:
            continue
        out.append(dict(pfad=str(p), name=b['datei'], platte=b['platte'], ecke=b['ecke'], stock=b['stock'], werkzeuge=bits, stand=[s.st_size, s.st_mtime_ns]))
    return dict(art='umrisse', dateien=out)


def _rechne(key, ein):
    try:
        r = subprocess.run(['nice', '-n', '10', PY, '-B', str(Path(__file__).with_name('verlegen_weg.py'))], input=json.dumps(dict(ein, code=str(ABLAGE.bildcode()))), capture_output=True, text=True, timeout=600,
                           env=dict(os.environ, OMP_NUM_THREADS='1', OPENBLAS_NUM_THREADS='1', HOME=os.environ.get('HOME') or '/tmp'))
        if r.returncode:
            raise RuntimeError((r.stderr or '')[-500:])
        f = ABLAGE.zwischen('lagebild', key + '.json')
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_suffix('.tmp')
        t.write_text(r.stdout, encoding='utf-8')
        t.replace(f)
    except Exception as e:
        _lauf['fehler'][key] = time.time()
        print('lagebild: %s: %s' % (type(e).__name__, str(e)[:500]), flush=True)
    finally:
        _lauf['key'] = ''


def _wege(m, bl):
    """{file: outlines}, or None while it is being reckoned"""
    ein = _eingabe(m, bl)
    if not ein['dateien']:
        return {}
    key = hashlib.sha1(json.dumps([ein, 1], sort_keys=True).encode()).hexdigest()[:24]
    try:
        return json.loads(ABLAGE.zwischen('lagebild', key + '.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        pass
    if time.time() - _lauf['fehler'].get(key, 0) > 900:
        with _lock:
            if not _lauf['key']:
                _lauf['key'] = key
                threading.Thread(target=_rechne, args=(key, ein), daemon=True, name='lagebild').start()
    return None


def kurz(m, datei, bleibt=False):
    try:
        return _kurz(m, datei, bleibt)
    except (LookupError, ValueError, KeyError, TypeError, IndexError, OSError) as e:
        print('lagebild %s: %s: %s' % (m.get('id'), type(e).__name__, str(e)[:200]), flush=True)
        return None


def _kurz(m, datei, bleibt):
    bl = list(OP.blaetter(m['id']))
    b = next((q for q in bl if q['datei'] == datei), None)
    if not b or b['stock'][0] <= 0 or b['stock'][1] <= 0:
        return None
    import werkstatt_stifte
    blatt, a = BL.blatt(m, datei), OP.aktiv()
    a = a and werkstatt_stifte.wie_geplant(m, a)          # (the board and the pins it goes against, as the user will see them: where the whole thing is screwed on the bed does not show in it)
    x, y = (round(b['ecke'][i] + b['versatz'][i], 2) for i in (0, 1))
    wege = _wege(m, bl)
    lage = OP.seiten(m['id'])
    seite = lage.get(datei, 'A')
    vor = []
    if not b['platte']:
        for q in bl:
            if q['datei'] == datei:
                break
            if not q['platte'] and lage.get(q['datei'], 'A') == seite and [round(v) for v in q['stock'][:2]] == [round(v) for v in b['stock'][:2]]:
                vor += ((wege or {}).get(q['datei']) or {}).get('umriss') or []
    ich = (wege or {}).get(datei) or {}
    o = next((o for o in OP.anlage(a, m['id']) if datei in o['dateien']), {}) if a else {}
    an = blatt.get('antaststelle') or []
    winkel = str(blatt.get('winkel') or '')
    out = dict(brett=[x, y, b['stock'][0], b['stock'][1], b['stock'][2]], platte=bool(b['platte']), seite=seite, loecher=[[[round(u, 1), round(v, 1)] for u, v in P] for P in ([] if b['platte'] else BL.loecher(m, datei))], vor=vor, weg=ich.get('umriss') or [],
               laser=bool(ich.get('laser')), rechnet=wege is None, stifte=[dict(name=q['name'], x=q['x'], y=q['y'], wo=q['wo']) for q in o.get('stifte') or []], antasten=[round(float(an[i]) + b['versatz'][i], 1) for i in (0, 1)] if len(an) == 2 and not bleibt else None,
               taster=[*OP.TASTER, OP.RING], winkel=bool(re.search(r'L-Winkel', winkel) and not re.match(r'\s*(?:ab\b|ohne|kein|nicht)', winkel, re.I)), bereich=[-15, -13, 302, 212])
    if a:
        f = a.get('form') or {}
        out['unter'] = dict(name=a.get('nr') or a.get('name') or '', ecke=list(a.get('ecke') or OP.ECKE), l=f.get('l') or f.get('d') or 0, b=f.get('b') or f.get('d') or 0, umriss=f.get('umriss') or [], farbe=a.get('farbe') or '', loecher=[[q['x'], q['y'], q['d']] for q in OP._stifte(a)])
    return out

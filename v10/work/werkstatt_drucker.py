"""vibeFab: which 3D printer there is and what it can do. One place for its name, its bed, its nozzles, its layer heights and its filaments; nobody else writes a printer's name or size down.

The model is a setting (werkstatt_einrichtung: drucker.modell). All about it is read out of Bambu Studio's own files, once, by bambu_katalog.py in the slicer's environment, and kept in KATALOG/<model>.json; it is read anew
when Bambu Studio is a newer one (waechter). Without a printer da() is False and there is nothing to print with: the pages and the agent hear that, not a number for somebody else's machine.

  da(), name() 'Bambu Lab A1', kurz() 'A1'          bett() (length, depth, height), vorn() what stays free at the front, nutzbar()          zwei() has it two nozzles, zweite() what the right one reaches
  maschine(mm), lagen(mm) {'0.20': profile}, groessen()          filamente() {'PETG': profile} of the kinds it prints, profil(stem)"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_einrichtung as E

KATALOG = ABLAGE.werkstatt('drucker')
# (short name, whether it has a closed room, how it calls itself in the network. The rest says the catalogue)
MODELLE = {'Bambu Lab A1 mini': ('A1 mini', False, 'N1'), 'Bambu Lab A1': ('A1', False, 'N2S'), 'Bambu Lab A2L': ('A2L', False, 'N9'), 'Bambu Lab P1P': ('P1P', False, 'C11'), 'Bambu Lab P1S': ('P1S', True, 'C12'),
           'Bambu Lab P2S': ('P2S', True, 'N7'), 'Bambu Lab X1': ('X1', True, 'BL-P002'), 'Bambu Lab X1 Carbon': ('X1C', True, 'BL-P001'), 'Bambu Lab X1E': ('X1E', True, 'C13'), 'Bambu Lab X2D': ('X2D', True, 'N6'),
           'Bambu Lab H2S': ('H2S', True, 'O1S'), 'Bambu Lab H2D': ('H2D', True, 'O1D'), 'Bambu Lab H2D Pro': ('H2D Pro', True, 'O1E'), 'Bambu Lab H2C': ('H2C', True, 'O1C')}
# the kinds of filament one speaks of, and Bambu's profile for each: the first one this printer has
ARTEN = {'PETG': ('Bambu PETG HF', 'Bambu PETG Basic', 'Generic PETG'), 'PETG Matte': ('Bambu PETG Matte',), 'PLA': ('Bambu PLA Basic', 'Generic PLA'), 'PLA Matte': ('Bambu PLA Matte',), 'PLA Silk': ('Bambu PLA Silk+', 'Bambu PLA Silk'),
         'TPU': ('Generic TPU',), 'ABS': ('Bambu ABS', 'Generic ABS'), 'ASA': ('Bambu ASA', 'Generic ASA'), 'PC': ('Bambu PC', 'Generic PC'), 'PCTG': ('Generic PCTG',), 'PA': ('Generic PA',), 'PETG-CF': ('Bambu PETG-CF', 'Generic PETG-CF'),
         'PA6-CF': ('Bambu PA6-CF',), 'PA-CF': ('Bambu PA-CF', 'Generic PA-CF'), 'PLA-CF': ('Bambu PLA-CF', 'Generic PLA-CF'), 'PET-CF': ('Bambu PET-CF',)}
VORN = 12.0          # (mm: the line it cleans its nozzle on runs along the front edge)
LEER = dict(form=0, modell='', bett=[256, 256, 250], duesen=1, je='L', groessen=['0.4'], lagen={'0.4': {}}, stamm={}, profile={}, andere={}, farben={}, fassung='', kennung='')
_lock, _merk, _holt = threading.RLock(), {}, {}


class Fehlt(ValueError):
    """there is no printer, or nothing is known of it yet"""


def name():
    m = str(E.wert('drucker', 'modell') or '')
    return m if m in MODELLE else ''


def da():
    return bool(name())


def kurz(sonst='Drucker'):
    return MODELLE[name()][0] if da() else sonst


def kammer():
    return bool(da() and MODELLE[name()][1])


def datei(modell=''):
    return KATALOG / (re.sub(r'[^A-Za-z0-9]+', '_', modell or name()) + '.json')


def katalog():
    """all that is known about this printer; LEER while there is none"""
    if not da():
        return LEER
    f = datei()
    try:
        t = f.stat().st_mtime_ns
    except OSError:
        return LEER
    with _lock:
        if _merk.get('wer') != (str(f), t):
            _merk.update(wer=(str(f), t), d=json.loads(f.read_text(encoding='utf-8')))
        return _merk['d']


def bereit():
    return bool(katalog()['profile'])


def _k():
    if not da():
        raise Fehlt('Es ist noch kein 3D-Drucker eingerichtet.')
    k = katalog()
    if not k['profile']:
        hole_leise()
        raise Fehlt('Die Druckprofile für den %s werden gerade geholt. Gleich nochmal.' % kurz())
    return k


# ---------------------------------------------------------------- its size
def bett():
    """(length, depth, height) of what the (left) nozzle reaches"""
    k = katalog()
    x, y, z = (float(v) for v in k['bett'])
    e = k.get('duese1') or {}
    return min(x, float((e.get('x') or (0, x))[1])), y, min(z, float(e.get('hoehe') or z))


def ecke():
    """(length, depth) of the corner at the front left nothing may lie in; (0, 0) where there is none"""
    return tuple(float(x) for x in katalog().get('frei') or (0, 0))


def vorn():
    return VORN


def nutzbar():
    """the largest part: what stays free at the front is taken off"""
    x, y, z = bett()
    return x, y - VORN, min(z, zweite()['hoehe']) if zwei() else z


def zwei():
    return katalog()['duesen'] == 2


def zweite():
    """what the right nozzle reaches: {x: [from, to], hoehe}"""
    d = katalog().get('duese2') or {}
    x, _, z = bett()
    a, b = d.get('x') or (0, x)
    return dict(x=[float(a), min(float(b), x)], hoehe=float(d.get('hoehe') or z))


# ---------------------------------------------------------------- what it is cut with
def maschine(mm='0.4'):
    return '%s %s nozzle' % (name(), mm)


def groessen():
    return list(katalog()['groessen'])


def lagen(mm='0.4'):
    return dict(katalog()['lagen'].get(mm) or {})


def duesen():
    return {mm: lagen(mm) for mm in groessen()}


def profil(stamm):
    """the name of Bambu's profile for this printer: 'Generic PETG' -> 'Generic PETG @BBL X2D 0.4 nozzle'; None: it has none"""
    return katalog()['stamm'].get(stamm)


def filamente():
    """{kind: profile} of what it prints; the others are not offered at all"""
    out = {}
    for art, l in ARTEN.items():
        p = next((q for q in map(profil, l) if q), None)
        if p:
            out[art] = p
    return out


def je(profilname, links, rechts):
    """a value for each nozzle, written the way this profile keeps its lists"""
    j = (katalog()['profile'].get(profilname) or {}).get('je') or katalog()['je']
    return ['%g' % (rechts if x == 'R' else links) for x in j]


# ---------------------------------------------------------------- read out of Bambu Studio
def hole(modell=''):
    """the catalogue of a printer, made anew -> its file"""
    modell = modell or name()
    if modell not in MODELLE:
        raise ValueError('Diesen Drucker kenne ich noch nicht.')
    work = ABLAGE.arbeit('drucker')
    try:
        shutil.copyfile(Path(__file__).with_name('bambu_katalog.py'), work / 'bambu_katalog.py')
        r = subprocess.run([os.environ.get('VIBE_RK', 'rk'), 'lauf', '--umgebung', 'bambu-2.8.2', '--dateien', '.', '--rang', '1', '--ram', '1', '--kerne', '1', '--zeit', '5', '--ergebnis', 'aus', '--etikett', 'projekt=vibeFab', '--etikett', 'zweck=Druckprofile',
                            '--etikett', 'quelle=vibefab', '--', 'python3', 'bambu_katalog.py', modell, 'aus/katalog.json'], cwd=work, capture_output=True, text=True, timeout=600, stdin=subprocess.DEVNULL)
        f = work / 'aus' / 'katalog.json'
        if r.returncode or not f.is_file():
            print('drucker: %s: %s' % (modell, ' '.join((r.stdout + r.stderr).split())[-400:]), flush=True)
            raise RuntimeError('Die Druckprofile ließen sich nicht lesen. Ist Bambu Studio eingerichtet?')
        json.loads(f.read_text(encoding='utf-8'))
        ziel = datei(modell)
        ziel.parent.mkdir(parents=True, exist_ok=True)
        tmp = ziel.with_suffix('.neu')
        shutil.copyfile(f, tmp)
        tmp.replace(ziel)
        return ziel
    finally:
        shutil.rmtree(work, ignore_errors=True)


def hole_leise(modell=''):
    """the same in the background, once at a time, not again right after it went wrong"""
    modell = modell or name()
    with _lock:
        z = _holt.setdefault(modell, dict(an=False, t=0, fehler=''))
        if not modell or z['an'] or z['fehler'] and time.time() - z['t'] < 120:
            return
        z.update(an=True, t=time.time())

    def los():
        try:
            hole(modell)
            z['fehler'] = ''
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as e:
            z['fehler'] = str(e)[:200]
        finally:
            z.update(an=False, t=time.time())
    threading.Thread(target=los, daemon=True, name='drucker-katalog').start()


def stand():
    z = _holt.get(name()) or {}
    return dict(da=da(), name=name(), kurz=kurz(''), bereit=bereit(), holt=bool(z.get('an')), fehler=z.get('fehler') or '', fassung=katalog()['fassung'], bett=list(bett()) if bereit() else None, duesen=katalog()['duesen'])


def waechter():
    if da() and not bereit():
        hole_leise()

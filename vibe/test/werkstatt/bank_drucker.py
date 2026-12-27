"""Slicing for printers other than the user's own, for real, with Bambu Studio: fetch profiles, put a cube and two colors on one bed, inspect the file. Nothing is printed or uploaded.
    pytest.sh bank_drucker.py          (MODELLE="A1,P1S" only these)"""
import io
import json
import os
import re
import subprocess
import sys
import time
import zipfile
from pathlib import Path
WORK = Path(os.environ['VIBE_WORK'])
sys.path.insert(0, str(WORK))
import rk_dienst  # noqa: E402
rk_dienst.einrichten()          # (as the server does at its start, before anything else looks for "rk")
import werkstatt_ablage as ABLAGE  # noqa: E402
import werkstatt_drucker as DR  # noqa: E402
import werkstatt_einrichtung as E  # noqa: E402
import werkstatt_slicer as SL  # noqa: E402
import werkstatt_x2d as X  # noqa: E402
assert not str(ABLAGE.WERK).startswith('/data/'), 'nur mit einer Kopie der Daten'

nur, schlecht = set(filter(None, os.environ.get('MODELLE', '').split(','))), 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:900] for m in mehr]), flush=True)


def wuerfel(a, b, c, x, y):
    e = [(i * a - a / 2 + x, j * b - b / 2 + y, k * c) for k in (0, 1) for j in (0, 1) for i in (0, 1)]
    return e, [(0, 2, 1), (1, 2, 3), (4, 5, 6), (5, 7, 6), (0, 1, 4), (1, 5, 4), (2, 6, 3), (3, 6, 7), (0, 4, 2), (2, 4, 6), (1, 3, 5), (3, 7, 5)]


def slice_(fil, teile, lage='0.20', mm='0.4'):
    work = ABLAGE.arbeit('slicer')
    stls = []
    for i, (p, f, _) in enumerate(teile):
        (work / ('t%d.stl' % i)).write_bytes(SL._stl(p, f))
        stls.append('t%d.stl' % i)
    (work / 'auftrag.json').write_text(json.dumps(dict(machine=DR.maschine(mm), koepfe=2 if DR.zwei() else 1, process=DR.lagen(mm)[lage], stls=stls, ids=[t[2] for t in teile], name='probe.gcode.3mf', arrange='0', extra=dict(enable_prime_tower='0') if len(fil) > 1 else {}, bett='Textured PEI Plate', filamente=fil)), encoding='utf-8')
    (work / 'slicen.py').write_text(X.SLICER, encoding='utf-8')
    r = subprocess.run([X.RK, 'lauf', '--ram', '2', '--umgebung', 'bambu-2.8.2', '--etikett', 'projekt=vibeFab', '--etikett', 'zweck=Probe', '--dateien', '.', '--rang', '3', '--zeit', '12', '--ergebnis', 'aus', '--', 'python3', 'slicen.py'], cwd=work, capture_output=True, text=True, timeout=1500,
                       stdin=subprocess.DEVNULL)
    e = work / 'aus' / 'ergebnis.json'
    d = json.loads(e.read_text(encoding='utf-8')) if e.is_file() else dict(ok=False, log=(r.stdout + r.stderr)[-1500:])
    f = work / 'aus' / 'probe.gcode.3mf'
    return d, zipfile.ZipFile(io.BytesIO(f.read_bytes())) if f.is_file() else None


for name, (kurz, _, _) in DR.MODELLE.items():
    if nur and kurz not in nur:
        continue
    t = time.time()
    E.setze('drucker', dict(modell=name))
    DR.hole()
    b, fila = DR.bett(), DR.filamente()
    ist('%s: Profile geholt, %s' % (kurz, ' × '.join('%g' % v for v in b)), DR.bereit() and 'PLA' in fila and '0.20' in DR.lagen(), DR.stand())
    mitte = (b[0] / 2, b[1] / 2)
    d, z = slice_([dict(profil=fila['PLA'], extra={}, farbe='#FF0000', duese=1)], [(*wuerfel(20, 20, 10, *mitte), 1)])
    ist('%s: ein Würfel aus PLA' % kurz, d.get('ok') and 2 < d['weight_g'] < 7 and not set(d.get('warnungen') or []) - SL.EGAL, d)
    if z:
        g = z.read('Metadata/plate_1.gcode').decode('utf-8', 'ignore')
        m = re.search(r'^; printer_model = (.*)$', g, re.M)
        ist('%s: die Datei ist für ihn' % kurz, m and m[1].strip() == name, m and m[1])
    d, z = slice_([dict(profil=fila['PETG'], extra={}, farbe='#FF0000', duese=1), dict(profil=fila['PETG'], extra={}, farbe='#0000FF', duese=2 if DR.zwei() else 1)], [(*wuerfel(20, 20, 4, mitte[0] - 20, mitte[1]), 1), (*wuerfel(20, 20, 4, mitte[0] + 20, mitte[1]), 2)])
    ist('%s: zwei Farben PETG%s' % (kurz, ', eine je Düse' if DR.zwei() else ''), d.get('ok') and len(d.get('filamente') or []) == 2, d)
    print('      %d s' % (time.time() - t), flush=True)
print('%d Fehler' % schlecht)
sys.exit(bool(schlecht))

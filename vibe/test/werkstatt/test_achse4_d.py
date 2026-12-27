"""4th axis: all paths depend on the typed-in distance D (silver box to free end). Eight millimeters too little, a transposed digit, and the cutter runs into the steel jaws (found during acceptance).
A small NAS of its own, vibemill only simulated; plus a look at the real 4th-axis jobs (read only). pytest.sh test_achse4_d.py"""
import os
import sys
import tempfile
from pathlib import Path

T = Path(tempfile.mkdtemp())
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_fraesjob as J

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


echt = J.F.V.NAS
for d in sorted({f.parent.parent for f in (echt / 'CNC').glob('**/makera/*.nc') if 'lantenauf' not in str(f)}):
    mid = d.relative_to(echt / 'CNC').as_posix()
    u = J._d_mindest(mid)
    if u:
        print('      ', mid, 'mindestens %.1f' % u)
        if 'Flamingo' in mid or 'Giraffe' in mid:
            ist('der Giraffe mit seinem D 134,9 darf weiterlaufen', not J._d_klein(mid, 134.9), u)
J.F.V.NAS = T
o = T / 'CNC' / '_bereit' / 'Griff_rundum' / 'makera'
o.mkdir(parents=True)
(o / '01_rundum_schruppen.nc').write_text('(Griff - rundum)\n(Backen-Vorderkante 119.6 mm ab freiem Ende; A0 = O oben)\nG21\n')
(T / 'CNC' / '_bereit' / 'Brett' / 'makera').mkdir(parents=True)
(T / 'CNC' / '_bereit' / 'Brett' / 'makera' / '01_x.nc').write_text('(Brett)\nG21\n')
mid = '_bereit/Griff_rundum'
ist('aus dem Kopf der Datei: mindestens 159 mm', J._d_mindest(mid) == 159.0, J._d_mindest(mid))
ist('149 statt 159 vertippt: wird abgelehnt, mit dem Maß', 'mindestens 159 mm' in J._d_klein(mid, 149), J._d_klein(mid, 149))
ist('ein halber Millimeter Messfehler nicht', J._d_klein(mid, 158.6) == '' and J._d_klein(mid, 161) == '')
ist('sagt eine Datei nichts über die Backen, gilt nur die alte Grenze', J._d_mindest('_bereit/Brett') is None and J._d_klein('_bereit/Brett', 20) == '')
f = J._d_frage(dict(d=dict(d_mm=149)), mid)['frage']
ist('die Frage nennt es gleich', any('mindestens 159 mm' in str(z) for z in f.values()) or 'mindestens 159 mm' in str(f), f)
ist('und sonst nur das Mindestmaß', 'Mindestens 159 mm' in str(J._d_frage(dict(d_vorschlag=None), mid)), J._d_frage(dict(), mid))
rufe = []
J._finde = lambda m, datei=None: (dict(id=m), None)
J._frag = lambda *a, **k: rufe.append(a) or {}
J._lies_job = lambda *a, **k: {}
try:
    J._tat_job('d', dict(mappe=mid, datei='', wert='149'))
    ist('der Server nimmt es nicht an', False, rufe)
except ValueError as e:
    ist('der Server nimmt es nicht an: ' + str(e), 'zu klein' in str(e) and not rufe, e, rufe)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)

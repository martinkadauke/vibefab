"""The custom view when sending (werkstatt_ansicht, kamera.ansicht): the Blender photo shows exactly what the user rotated on the phone; both are available to choose. Blender is simulated."""
import math
import os
import random
import sys
import time
sys.path.insert(0, os.environ['VIBE_WORK'])
import kamera as K

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


def handy(p, box, kam, B, H):
    """vibe-drei.js, zeichne: where a corner lies in the picture, -1 .. 1"""
    lo, hi = box
    mitte, r = [(a + b) / 2 for a, b in zip(lo, hi)], math.dist(lo, hi) / 2
    cd, sd, cn, sn = math.cos(kam['dreh']), math.sin(kam['dreh']), math.cos(kam['neig']), math.sin(kam['neig'])
    R = [cd, sd * sn, -sd * cn, -sd, cd * sn, -cd * cn, 0, cn, sn]
    d, F = r / math.sin(.24) * 1.02 / min(1, B / H), 1 / math.tan(.24)
    a = [sum(R[3 * s + i] * (p[s] - mitte[s]) for s in range(3)) for i in range(3)]
    return F * H / B * kam['zoom'] * a[0] / (d - a[2]) + kam['x'], F * kam['zoom'] * a[1] / (d - a[2]) + kam['y']


def blender(p, k, B, H):
    """a camera with this lens, shifted, looking at the middle"""
    steht, hin = K.ort(k)
    re, ob, _ = K._achsen(k['dreh'], k['neig'])
    v = [a - b for a, b in zip(p, steht)]
    tief = -sum(a * b for a, b in zip(v, hin))
    return sum(a * b for a, b in zip(v, re)) / tief / k['tx'] - 2 * k.get('schub', (0, 0))[0], (sum(a * b for a, b in zip(v, ob)) / tief / k['tx'] - 2 * k.get('schub', (0, 0))[1]) * B / H


random.seed(1)
weit = 0
for _ in range(400):
    lo = [random.uniform(-50, 50) for _ in range(3)]
    hi = [a + random.uniform(5, 200) for a in lo]
    kam = dict(dreh=random.uniform(-9, 9), neig=random.uniform(-1.5, 1.5), zoom=random.uniform(.5, 6), x=random.uniform(-1, 1), y=random.uniform(-1, 1))
    k, p = K.ansicht([(lo, hi)], kam, (1600, 1200)), [random.uniform(a, b) for a, b in zip(lo, hi)]
    a, b = handy(p, (lo, hi), kam, 1600, 1200), blender(p, k, 1600, 1200)
    weit = max(weit, math.dist(a, b))
ist('jeder Punkt liegt im Foto dort, wo er auf dem Handy lag', weit < 1e-9, weit)

wand, fenster, dach = ([0, 0, 0], [200, 4, 100]), ([20, -.04, 30], [60, -.04, 80]), ([-5, -5, 100], [205, 105, 160])
schraube = ([50, 0, 40], [54, 4, 44])
ist('was nur aufgemalt ist, bleibt beim Zerlegen auf seiner Wand', K.traeger([wand, fenster, dach, schraube]) == [0, 0, 2, 3], K.traeger([wand, fenster, dach, schraube]))
k = K.ganz([wand, fenster, dach], [dict(view='a', explode=True), dict(view='a', explode=False, iso=True)], dict(a=(1, -1, 1)))
ist('und wandert mit ihr', k[0]['lage'][0] == k[0]['lage'][1] != k[0]['lage'][2], k[0]['lage'])
a, b = blender([0, 0, 0], k[1], 1600, 1200), blender([200, 4, 100], k[1], 1600, 1200)
nah, fern = K.ort(k[1])[0], max(math.dist(p, k[1]['mitte']) for p in ([-5, -5, 0], [205, 105, 160]))
ist('isometrisch: so weit weg, dass hinten nichts kleiner wird', math.dist(nah, k[1]['mitte']) > 60 * fern and abs(a[0]) < 1 and abs(b[0]) < 1, a, b)

import werkstatt_ansicht as A
import werkstatt_blatt as B
jpg = b'\xff\xd8' + b'x' * 50
B._jpeg = lambda b: b
B._zeichne = lambda q: (__import__('pathlib').Path(ziel), 'Topf', 'v1')
import tempfile
ziel = tempfile.mkdtemp()
open(ziel + '/fertig', 'w').write('1')
B._ding = lambda q: ('Topf', [], [(lambda: jpg + b'1', dict(archiv='0123456789ab'), 0), (lambda: jpg + b'2', {}, -1)])
q = dict(art='druck', id='test%d' % time.time(), datei='')
s = B.stand(dict(q, was='bild'))
ist('zuerst nur, was es gibt, mit seiner Form', [f['id'] for f in s['fotos']] == ['o0', 'o1'] and s['fotos'][0]['frage'] == '&archiv=0123456789ab' and s['fotos'][1]['frage'] == '' and s['ansicht'] is None, s)
s = B.dazu(q, jpg + b'neu')
ist('die eigene Ansicht liegt vorn', len(s['fotos']) == 3 and s['fotos'][0]['art'] == 'd' and s['fotos'][0]['frage'] == '&archiv=0123456789ab', s)
ist('sie kommt unter ihrem Namen, die alten behalten ihren', B.datei(dict(q, was='bild', form='jpg', foto=s['fotos'][0]['id']))[1].endswith(b'neu') and B.datei(dict(q, was='bild', form='jpg', foto='o1'))[1].endswith(b'2'))
gerufen = []
A._foto = lambda frage, kam, name: gerufen.append((frage, kam, name)) or time.sleep(.3) or jpg + b'foto'
s = B.tat('rechne', dict(q, foto='o0', kam=dict(dreh=1, neig=2, zoom=1.5, x=0, y=.1)))
ist('das Foto läuft, und das steht da', s['ansicht'] and s['ansicht']['z'] == 'laeuft' and len(s['fotos']) == 3, s['ansicht'])
try:
    B.tat('rechne', dict(q, foto='o0', kam=dict(dreh=1, neig=2, zoom=1.5, x=0, y=.1)))
    ist('eins nach dem anderen', False)
except ValueError:
    ist('eins nach dem anderen', True)
time.sleep(.8)
s = B.stand(dict(q, was='bild'))
ist('beide liegen zur Wahl, das Foto vorn', [f['art'] for f in s['fotos']] == ['f', 'd', 'o', 'o'] and gerufen[0][0] == dict(archiv='0123456789ab') and gerufen[0][1]['neig'] == 1.57, s['fotos'], gerufen)
for kam in ({}, dict(dreh='x', neig=0, zoom=1, x=0, y=0), dict(dreh=float('nan'), neig=0, zoom=1, x=0, y=0)):
    try:
        A.kamera(kam)
        ist('ohne Richtung kein Foto', False, kam)
    except ValueError:
        ist('ohne Richtung kein Foto', True)
# everything the user has had made stays, in one list for the whole project, whichever of its parts was open
import json as js_
import werkstatt_projektfilm as PF_
import werkstatt_titelbild as T_
wo_ = {"d1": "Vase", "d2": "Vase", "d3": "Lampe"}
PF_.projekt_von = lambda i: wo_.get(i, "")
A._wessen.clear()
import werkstatt_archiv as AR_
AR_.finde = lambda i: dict(datei={"d8": "Projects/Vase/druck/03-Vase.gcode.3mf", "d9": "3DPrint/history/x.3mf"}.get(i, ""))
ist("auch die Druckdatei im Projekt gehört zum Projekt", A.projekt(("druck", "d8", "")) == "Vase" and A.projekt(("druck", "d9", "")) == "")
k1, k2, k3, k4 = ("druck", "d1", ""), ("druck", "d2", ""), ("druck", "d3", ""), ("druck", "d9", "")
f_ = [A._ab(k, b"\xff\xd8" + bytes([n]), "f", worte="Wunsch %d" % n, kam=dict(dreh=n), frage=dict(archiv=k[1])) for n, k in enumerate((k1, k2, k3, k4, *[k1] * 20))]
for n, f in enumerate(f_):
    os.utime(f, (5000 + n, 5000 + n))
for k in (k1, k2, k3, k4):
    A.ding(k, "Teil " + k[1])
o_ = T_._ort("Vase")
o_.mkdir(parents=True, exist_ok=True)
(o_ / "ab12.jpg").write_bytes(b"\xff\xd8t")
(o_ / "ab12.json").write_text(js_.dumps(dict(worte="Titel", plan=dict(x=1), lage=dict(y=2), foto="q")))
os.utime(o_ / "ab12.jpg", (4000, 4000))
l_ = A.liste("Vase")
ist("nichts wird weggeworfen, auch nicht das dreizehnte", len(A.alle(k1)) == 21)
ist("das ganze Projekt in einer Liste, das neueste vorn", len(l_) == 23 and [x["t"] for x in l_] == sorted((x["t"] for x in l_), reverse=True) and l_[-1]["titel"] == "Titelbild" and l_[-1]["id"] == "ab12-t", len(l_), l_[-1:])
ist("vom anderen Druck aus dieselbe Liste", [f for f, _, _ in A.sammlung(k2)] == [f for f, _, _ in A.sammlung(k1)] and len(A.sammlung(k2)) == 23)
ist("fremde Projekte bleiben draußen", len(A.liste("Lampe")) == 1 and len(A.sammlung(k4)) == 1)
ist("jedes weiß, wie es entstand", A.wie_war(k2, A.ident(f_[0])).get("frage") == dict(archiv="d1") and A.wie_war(k1, "ab12-t") == dict(plan=dict(y=2), worte="Titel", foto="q"), A.wie_war(k1, "ab12-t"))
A.weg(A.ident(f_[1]))
A.weg("ab12-t")
ist("gelöscht ist nur, was er löscht", len(A.liste("Vase")) == 21 and A.finde(A.ident(f_[1])) is None and A.finde("../x-f") is None)
try:
    A.weg(A.ident(f_[1]))
    ist("zweimal löschen fällt auf", False)
except LookupError:
    ist("zweimal löschen fällt auf", True)
import werkstatt_blatt as B_
jung = "%x-f" % time.time_ns()
m_ = [dict(id=jung, art="f"), dict(id="1f-f", art="f"), dict(id="o0", art="o"), dict(id="o1", art="o")]
ist("vorgemerkt ist sein Bild von heute, sonst die Fotos vom Stück", B_._gewaehlt({}, m_) == [jung] and B_._gewaehlt({}, m_[1:]) == ["o0", "o1"] and B_._gewaehlt(dict(nur="o1,x"), m_) == ["o1"])
# the files a printer takes
import tempfile as tf_
from pathlib import Path as P_
n_ = P_(tf_.mkdtemp())
for f in ("Projects/Vase/druck/01-Fuss-TPU_Vase.gcode.3mf", "Projects/Vase/druck/02-Vase-PETG_Vase.gcode.3mf", "Projects/Vase/druck/teile/Vase.stl", "Projects/Vase/druck/alt_r1/Vase.stl", "Projects/Vase/druck/bild.png", "3DPrint/history/2026/12/x_02-Vase.gcode.3mf"):
    (n_ / f).parent.mkdir(parents=True, exist_ok=True)
    (n_ / f).write_bytes(b"x" * 100)
B_.ABLAGE.NAS = n_
AR_.finde = lambda i: dict(datei={"d1": "3DPrint/history/2026/12/x_02-Vase.gcode.3mf", "d8": "Projects/Vase/druck/02-Vase-PETG_Vase.gcode.3mf"}.get(i, ""))
l_ = B_.druckdateien(dict(art="druck", id="d8", datei=""))
ist("die eigene Datei vorn und vorgemerkt, die anderen des Projekts dazu", [f.name for _, f, _ in l_][0] == "02-Vase-PETG_Vase.gcode.3mf" and sorted(f.name for _, f, _ in l_) == ["01-Fuss-TPU_Vase.gcode.3mf", "02-Vase-PETG_Vase.gcode.3mf", "Vase.stl"] and [a for _, _, a in l_] == [True, False, False], l_)
ist("ein Druck aus der Geschichte: seine Datei und die des Projekts", len(B_.druckdateien(dict(art="druck", id="d1", datei=""))) == 4)
AR_.finde = lambda i: dict(datei="3DPrint/history/2026/12/x_02-Vase.gcode.3mf", laeufe=[dict(eigen=None), dict(eigen=dict(pfad="Projects/Vase/druck/02-Vase-PETG_Vase.gcode.3mf"))])
ist("dieselbe Datei steht nur einmal da, mit ihrem richtigen Namen", [f.name for _, f, _ in B_.druckdateien(dict(art="druck", id="d1", datei=""))][0] == "02-Vase-PETG_Vase.gcode.3mf" and len(B_.druckdateien(dict(art="druck", id="d1", datei=""))) == 3)
AR_.finde = lambda i: dict(datei={"d8": "Projects/Vase/druck/02-Vase-PETG_Vase.gcode.3mf"}.get(i, ""))
ist("ohne Projekt und Datei: keine", B_.druckdateien(dict(art="druck", id="dx", datei="")) == [] and B_.druckdateien(dict(art="projekt", id="../..", datei="")) == [])


class H_:
    headers, da, kopf = {}, b"", []

    def _send(self, *a):
        self.da = a


import werkstatt_archiv as AR2_
AR2_.senden = lambda h, pfad, typ, name=None: (P_(pfad).read_bytes(), typ, name)
B_._fotos = lambda q: ("Vase",)
eine = B_.datei_senden(H_(), dict(art="druck", id="d8", d=l_[0][0]))
ist("eine Datei geht, wie sie ist", eine == (b"x" * 100, "model/3mf", "02-Vase-PETG_Vase.gcode.3mf"), eine)
import io as io_
import zipfile as zf_
z_ = B_.datei_senden(H_(), dict(art="druck", id="d8", d=",".join(i for i, _, _ in l_)))
ist("mehrere als ein Paket", sorted(zf_.ZipFile(io_.BytesIO(z_[0])).namelist()) == ["01-Fuss-TPU_Vase.gcode.3mf", "02-Vase-PETG_Vase.gcode.3mf", "Vase.stl"] and z_[2] == "Vase Druckdateien.zip", z_[1:])
h_ = H_()
B_.datei_senden(h_, dict(art="druck", id="d8", d="../../etc"))
ist("anderes gibt es dort nicht", h_.da[0] == 404)
# how far it is: never backwards, never done before it is
l_ = dict(z='laeuft', t=0, seit=0, text='Überlegt')
p_, ab_ = [], 0
for text, (_, _, dauer) in A.SCHRITTE.items():
    l_.update(text=text, seit=ab_)
    p_ += [A._prozent(l_, ab_ + s) for s in range(0, dauer * 2, 3)]
    ab_ += dauer * 2
ist('der Balken läuft vorwärts und ist nie zu früh fertig', p_ == sorted(p_) and p_[0] == 0 and 90 < p_[-1] < 100, p_)
ist('ein bloßes Foto füllt den ganzen Balken', A._prozent(dict(z='laeuft', t=0, seit=0, text='Macht das Foto', nur_foto=True), 45) > 80)
ist('welche Form ein Bild zeigt', A.form('/werkstatt/bild?was=schau&mappe=_bereit%2FA&datei=01.nc&n=2') == (dict(mappe='_bereit/A', datei='01.nc'), 2) and A.form('/werkstatt/bild?was=ganz&p=Flamingo&n=1') == (dict(ganz='Flamingo'), 1) and A.form('/x?was=projekt&n=1') == ({}, -1))
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

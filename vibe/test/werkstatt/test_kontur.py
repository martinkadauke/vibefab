"""Outlines made of lines and arcs (kontur.py): exact, few pieces, mirrored and rotated correctly. Pure computation. pytest.sh test_kontur.py (or: VIBE_WORK=v10/work python test_kontur.py)"""
import math
import os
import sys

sys.path.insert(0, os.environ['VIBE_WORK'])
import kontur as K


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


nah = lambda a, b, t=.01: abs(a - b) <= t
r = K.rechteck(10, 20, 30, 40)
ist('Rechteck', (K.flaeche(r), K.kasten(r), len(K.aus_punkten(K.punkte(r)))), (1200.0, (10, 20, 40, 60), 4))
# a slot: two lines, two half circles
l = [[0, 0, 0], [50, 0, 1], [50, 10, 0], [0, 10, 1]]
ist('Langloch: Fläche und Kasten', (nah(K.flaeche(l), 500 + math.pi * 25), [round(v, 2) for v in K.kasten(l)]), (True, [-5.0, 0.0, 55.0, 10.0]))
z = K.aus_punkten(K.punkte(l, .0005))
ist('aus tausend Punkten werden wieder vier Stücke', (len(z) <= 5, nah(K.flaeche(z), K.flaeche(l), .5)), (True, True))
# a circle
k = [[12, 5, 1], [2, 5, 1]]
ist('ein rundes Loch erkennt er', K.kreis(k), (7.0, 5.0, 10.0))
P = [[7 + 5 * math.cos(w * math.pi / 180), 5 + 5 * math.sin(w * math.pi / 180)] for w in range(360)]
q = K.aus_punkten(P)
ist('auch aus Punkten', (len(q) <= 3, [round(v, 1) for v in K.kreis(q)]), (True, [7.0, 5.0, 10.0]))
ist('ein Langloch ist kein rundes', K.kreis(l), None)
# an ellipse made of short segments, as it comes from the mill, at a distance of one cutter width
E = [[60 + 52 * math.cos(w * math.pi / 900), 40 + 27 * math.sin(w * math.pi / 900)] for w in range(1800)]
e = K.aus_punkten(E, .01)
weit = max(K.abstand(K.punkte(e, .001), *p) for p in E[::7])
ist('eine Ellipse: wenige Bögen, nirgends mehr als ein Hundertstel daneben', (len(e) < 70, weit <= .0135, nah(K.flaeche(e), math.pi * 52 * 27, 1.5)), (True, True, True))
print('      %d Stücke, höchstens %.4f mm daneben' % (len(e), weit))
# flip and rotate
s = K.spiegeln(l, 100)
ist('gewendet: gleiche Fläche, andersherum', (nah(K.flaeche(s), -K.flaeche(l)), [round(v, 2) for v in K.kasten(s)]), (True, [-5.0, 90.0, 55.0, 100.0]))
ist('zweimal gewendet ist wie vorher', K.spiegeln(s, 100), [[p[0], p[1], p[2]] for p in l])
d = K.drehen(l, 90, 200, 100)
ist('gedreht', [round(v, 2) for v in K.kasten(d)], [90.0, -5.0, 100.0, 55.0])
for g in (0, 90, 180, 270):
    a = K.drehen(l, g, 200, 100)
    b = K.drehen(a, (360 - g) % 360, *((200, 100) if g in (0, 180) else (100, 200)))
    ist('%d Grad hin und zurück' % g, all(nah(x, y, 1e-6) for p, w in zip(b, l) for x, y in zip(p, w)))
ist('innen und außen', (K.innen(K.punkte(l), 52, 5), K.innen(K.punkte(l), 56, 5), round(K.abstand(K.punkte(l), 60, 5), 1)), (True, False, 5.0))
ist('für die Zeichnung', K.svg(k, 10), 'M12 5A5 5 0 0 0 2 5A5 5 0 0 0 12 5Z')
ist('Unsinn wird nicht genommen', (K.pruefen([[1, 'x']]), K.pruefen([[0, 0], [1, 0], [2, 0]]), K.pruefen(l) is not None), (None, None, True))
print('ALLES GUT')

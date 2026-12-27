"""A lasered image has tones (laserton.py): it must not turn out uniformly black when the source image has shading."""
import os
import sys
import tempfile
sys.path.insert(0, os.environ['VIBE_WORK'])
import numpy as np
import laserton as LT

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


ist('seine sechzehn Stufen liegen gleich weit auseinander', np.allclose(LT.ton(LT.STUFEN, [1000] * 16), [(i + 1) / 16 for i in range(16)]))
ist('halb so schnell brennt wie doppelt so stark', LT.ton([.2], [500])[0] == LT.ton([.4], [1000])[0])
ist('mehr als ganz dunkel gibt es nicht, aus ist hell', list(LT.ton([1, 0], [1000, 1000])) == [1, 0])
nc = ['G21', 'G90', 'M5', 'M321', 'G0 X0 Y0 S0', 'G0 Z0 S0', 'M3'] + [z for y in range(10) for z in ('G0 X0 Y%.1f S0' % (y / 10), 'G1 X5 Y%.1f F1000 S0.143' % (y / 10), 'G1 X10 Y%.1f F1000 S0.517' % (y / 10))] + ['M322', 'M30']
with tempfile.NamedTemporaryFile('w', suffix='.nc', delete=False) as f:
    f.write('\n'.join(nc))
zeilen = [i + 1 for i, z in enumerate(nc) if z.startswith('G1')]
s = LT.staerke(f.name, zeilen)
ist('jedes Wegstück hat seine eigene Stärke', np.allclose(s[::2], .25) and np.allclose(s[1::2], 1), s)
y = np.repeat(np.arange(10) / 10, 2)
a = LT.feld(np.tile([0, 5], 10), y, np.tile([5, 10], 10), y, s, 50, 5, .2)
ist('links hell, rechts dunkel', np.allclose(a[:, 2:23], .25) and np.allclose(a[:, 27:48], 1), a[2])
ist('ein Programm, das keiner lesen kann, bleibt wie früher', list(LT.staerke('/gibt/es/nicht', [1, 2])) == [1, 1])
if os.environ.get('LASERBILD'):          # (from here on with the mill's own code, on a real job: pytest.sh with LASERBILD=<order>|<file>)
    pass
os.unlink(f.name)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

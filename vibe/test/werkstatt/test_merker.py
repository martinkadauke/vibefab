"""Nobody waits for what is worked out anew (werkstatt_merker): the old one at once, the new one a moment later; awaited only the first time and when the owner changed something himself"""
import os
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, os.environ.get('VIBE_WORK') or str(Path(__file__).resolve().parents[3] / 'v10' / 'work'))
from werkstatt_merker import Merker

n, kaputt = [0], [False]


def arbeit(k='a'):
    time.sleep(.3)
    if kaputt[0]:
        raise ValueError('kaputt')
    n[0] += 1
    return (k, n[0])


def dauer(f):
    t = time.time()
    r = f()
    return r, time.time() - t


if __name__ == '__main__':
    m = Merker(arbeit, 1)
    r, t = dauer(m)
    assert r == ('a', 1) and t > .25
    assert dauer(m)[1] < .05 and n[0] == 1
    time.sleep(1.1)
    r, t = dauer(m)
    assert r == ('a', 1) and t < .05, 'the old one at once'
    assert m() == ('a', 1) and n[0] == 1, 'only one works on it'
    time.sleep(.5)
    assert m() == ('a', 2)
    r, t = dauer(lambda: m(marke=5))
    assert r == ('a', 3) and t > .25, 'the owner changed it: awaited'
    e = []
    r, t = dauer(lambda: m(marke=5, anlass=e))
    assert r == ('a', 3) and t < .05
    time.sleep(.5)
    assert m(marke=5, anlass=e) == ('a', 4) and dauer(lambda: m(marke=5, anlass=e))[1] < .05
    assert dauer(lambda: m(marke=5, anlass=e, frisch=True))[0] == ('a', 5)
    kaputt[0] = True
    time.sleep(1.1)
    assert m(marke=5, anlass=e) == ('a', 5)
    time.sleep(.5)
    assert m(marke=5, anlass=e) == ('a', 5), 'an error leaves what was there'
    kaputt[0] = False
    l = [threading.Thread(target=lambda: m('b')) for _ in range(8)]
    v = n[0]
    [x.start() for x in l]
    [x.join() for x in l]
    assert n[0] == v + 1 and m('b') == ('b', v + 1), 'eight at once: one works'
    m.weg('b')
    assert dauer(lambda: m('b'))[1] > .25
    print('ALLES GUT')

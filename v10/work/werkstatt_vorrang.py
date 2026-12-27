"""vibeFab: whose calculation is it, the user's or the background's? Decided in one place and by nothing but where it began, deterministically, not by a rule.

  A tap of the user is a request that changes something (POST), or one that asks for a thing just opened. serve.py marks the thread that answers it (nutzer()). Every thread begun from there carries the mark on, every
  program started from there gets it in its environment, and through that also what such a program starts. A watcher that runs by itself never has it.
  Every calculation for the compute server goes through rk_dienst.py. There the rank is set, whatever the caller has written: marked: 1, before everything else; not marked: 3 or later, never 1 or 2.
  What is computed here and is not the user's gets the lower priority of the processor.

  einrichten()        once, before the server starts anything
  nutzer(level)       with nutzer(): …          2 the user's own, 1 a page being shown (nothing is changed about it), 0 background
  ist()               is what is running here the user's?
  mit(mark)           with mit(job['nutzer']): …     for a worker that takes jobs of both kinds from a list: wer() is written down when the job comes in

The mark lasts an hour: a watcher that happens to be started by the user's first tap is not the user's for ever."""
import contextlib
import os
import subprocess
import threading
import time

DAUER = 3600
_hier = threading.local()
_fertig = []


def wer():
    """the mark of this thread (level, until), or None"""
    m = getattr(_hier, 'm', None)
    return m if m and time.time() < m[1] else (2, time.time() + DAUER) if m is None and os.environ.get('RK_NUTZER') == '1' else None


def stufe():
    m = wer()
    return m[0] if m else 0


def ist():
    return stufe() == 2


@contextlib.contextmanager
def mit(m):
    vor = getattr(_hier, 'm', None)
    _hier.m = tuple(m) if m else (0, float('inf'))
    try:
        yield
    finally:
        _hier.m = vor


def nutzer(level=2):
    return mit((level, time.time() + DAUER))


def _schwer(args):
    """a program that calculates for long: a film, a shape, a picture. (A camera's stream is none: it has to keep up)"""
    l = [str(x) for x in args] if isinstance(args, (list, tuple)) else [str(args)]
    return any(w in l[0] for w in ('ffmpeg', 'boardcad', 'blender', 'nice')) and not any('rtsp' in x for x in l)


def einrichten():
    """threads and programs hand the mark on by themselves"""
    if _fertig:
        return
    _fertig.append(1)
    start, lauf, popen = threading.Thread.start, threading.Thread.run, subprocess.Popen.__init__

    def start_(self, *a, **k):
        self._vorrang = wer()
        return start(self, *a, **k)

    def boot(self, *a, **k):
        _hier.m = getattr(self, '_vorrang', None) or (0, float('inf'))
        return innen(self, *a, **k)
    innen = threading.Thread._bootstrap_inner

    def popen_(self, *a, **k):
        s = stufe()
        if s == 2:
            k['env'] = dict(os.environ if k.get('env') is None else k['env'], RK_NUTZER='1')
        elif (k.get('env') or os.environ).get('RK_NUTZER'):
            k['env'] = {n: v for n, v in (os.environ if k.get('env') is None else k['env']).items() if n != 'RK_NUTZER'}
        popen(self, *a, **k)
        if s == 0 and _schwer(a[0] if a else k.get('args')):
            try:
                os.setpriority(os.PRIO_PROCESS, self.pid, 12)
            except (AttributeError, OSError):
                pass
    threading.Thread.start, threading.Thread._bootstrap_inner, subprocess.Popen.__init__ = start_, boot, popen_


def rang(gewuenscht):
    """what a calculation gets, whatever rank was written into it"""
    try:
        g = int(gewuenscht)
    except (TypeError, ValueError):
        g = 3
    return 1 if ist() else max(3, g)

"""vibeFab: what takes seconds to work out must never be waited for by whoever opens a page. It is shown as it was a moment ago and worked out anew beside that. (Whoever came first after two minutes of rest once looked at an empty page
for up to ten seconds: the prints were being put to their projects, the disks asked for every file.)

  m = Merker(work, 120)          work(key…) -> the value
  m(key…)                        what there is, at once; older than 120 s: a thread renews it. Only the very first time is awaited
  m(key…, marke=x)               x is the mark of what the owner changes himself (a file's time): when it is another one, it is awaited, for he expects to see it
  m(key…, anlass=y)              something else has changed (another list): renewed beside, not awaited
  m(key…, frisch=True)           awaited in any case, for whoever goes on computing with it"""
import threading
import time


class Merker:
    def __init__(self, arbeit, alter, name=''):
        self.arbeit, self.alter, self.name, self.d, self.lock = arbeit, alter, name or getattr(arbeit, '__name__', ''), {}, threading.Lock()

    def _platz(self, k):
        with self.lock:
            if len(self.d) > 200:
                self.d.clear()
            return self.d.setdefault(k, dict(da=False, wert=None, t=0.0, marke=None, anlass=None, laeuft=False, sperre=threading.Lock()))

    def _rechne(self, p, k, marke, anlass):
        t = time.time()
        wert = self.arbeit(*k)
        p.update(da=True, wert=wert, t=t, marke=marke, anlass=anlass)
        return wert

    def __call__(self, *k, marke=None, anlass=None, frisch=False):
        p = self._platz(k)
        if not p['da'] or frisch or p['marke'] != marke:
            t = time.time()
            with p['sperre']:          # (several at once: one works, the others take what it found)
                if p['da'] and p['marke'] == marke and p['t'] >= t:
                    return p['wert']
                if p['da'] and p['marke'] == marke and not frisch:
                    return p['wert']
                return self._rechne(p, k, marke, anlass)
        if (time.time() - p['t'] > self.alter or p['anlass'] is not anlass) and not p['laeuft']:
            p['laeuft'] = True

            def neben():
                try:
                    with p['sperre']:
                        self._rechne(p, k, marke, anlass)
                except Exception as e:          # (what was there stays, and it is tried again next time)
                    p.update(t=time.time() - self.alter / 2, anlass=anlass)
                    print('merker %s: %s: %s' % (self.name, type(e).__name__, str(e)[:160]), flush=True)
                finally:
                    p['laeuft'] = False
            threading.Thread(target=neben, daemon=True, name='merker-' + self.name).start()
        return p['wert']

    def weg(self, *k):
        """it is no longer true: the next one waits for the new one"""
        with self.lock:
            self.d.pop(k, None) if k else self.d.clear()

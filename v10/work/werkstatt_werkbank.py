"""vibeFab: the workbench (Werkbank: the place of a project with plan, model, making and chat) notifies the user's phone when it is through with what was asked for.

  waechter()        once with the server: checks every two seconds which project has a request in work; when the last of it is done, a notification with the first sentence of the answer, a tap leads there
  schaut(pid)       the user has that page open right now and sees the answer by itself: the phone stays quiet
  fraesplan(...)    the same for a milling plan the user had checked, when it took long enough to leave the page"""
import re
import threading
import time
from urllib.parse import quote

import projects as P

SCHAUT = 7          # (s) the open page asks every four
_an, _offen, _denkt = [False], {}, set()


def _satz(text):
    """the first sentence of an answer, without its marks"""
    t = re.sub(r'```.*?```|<[^>]+>', ' ', str(text or ''), flags=re.S)
    t = re.sub(r'!?\[([^\]]*)\]\([^)]*\)', r'\1', t)
    t = next((z for z in (re.sub(r'^[\s#>*•\-\d.]+|[*_`]', '', z).strip() for z in [q for q in t.splitlines() if not q.lstrip().startswith('#')] + t.splitlines()) if len(z) > 3), '')          # (a heading only when there is nothing else)
    m = re.match(r'(.{12,150}?[.!?:])(?:\s|$)', t)
    return (m[1] if m else t[:150]).rstrip(':').strip()


def _sag(pid, titel, text, was='antwort', wo='chat'):
    import werkstatt_meldungen as M
    tag = 'werkbank|%s' % pid
    M.erledigt(tag)
    M.sage('%s|%s|%d' % (tag, was, time.time_ns()), 'projekt', 'werkbank', 'info', titel, text, tag=tag, ziel='/p/%s/#vibe=%s' % (quote(pid), wo), eilig=True, warte=SCHAUT)
    t = threading.Timer(SCHAUT + .3, M._faellig)
    t.daemon = True
    t.start()


def schaut(pid):
    import werkstatt_meldungen as M
    M.gesehen('werkbank|%s' % pid)


def _blick(erst=False):
    import werkstatt_plan
    with P.database() as db:
        jetzt = {}
        for mid, pid in db.execute("SELECT id, project FROM project_message WHERE state IN ('queued','pending')"):
            jetzt.setdefault(pid, set()).add(mid)
        fertig = []
        for pid, ids in list(_offen.items()):
            if pid in jetzt:          # (more requests are waiting there: one notification when all of them are through)
                jetzt[pid] |= {-abs(i) for i in ids}
                continue
            l = [r for r in db.execute('SELECT id, state, reply FROM project_message WHERE project=? ORDER BY id DESC LIMIT 30', (pid,)) if r[0] in {abs(i) for i in ids}]
            name = (db.execute('SELECT name FROM project WHERE id=?', (pid,)).fetchone() or ['Projekt'])[0]
            l = [r for r in l if r[1] in ('done', 'error')]          # (stopped: that was the user)
            if l:
                fertig.append((pid, name, l))
        _offen.clear()
        _offen.update(jetzt)
        denkt = set(werkstatt_plan._jobs)
        plaene = [(p, (db.execute('SELECT name FROM project WHERE id=?', (p,)).fetchone() or ['Projekt'])[0]) for p in _denkt - denkt]
        _denkt.clear()
        _denkt.update(denkt)
    if erst:
        return
    for pid, name, l in fertig:
        schief = l[0][1] == 'error'
        _sag(pid, name + (': Das ging nicht' if schief else ': %d Wünsche sind fertig' % len(l) if len(l) > 1 else ': fertig'), _satz(l[0][2]) or ('Tipp zum Ansehen' if not schief else ''))
    for pid, name in plaene:
        _sag(pid, name + ': Der Plan ist fertig', '', 'plan', 'plan')


def fraesplan(pid, teil, dauer, fehler=''):
    if dauer < 30:
        return
    with P.database() as db:
        name = (db.execute('SELECT name FROM project WHERE id=?', (pid,)).fetchone() or ['Projekt'])[0]
    _sag(pid, '%s: Fräsplan %s' % (name, 'ging nicht' if fehler else 'ist fertig'), fehler or teil, 'fraesplan', 'fertigen')


def waechter():
    if _an[0]:
        return
    _an[0] = True

    def lauf():
        erst = True
        while True:
            try:
                _blick(erst)
                erst = False
            except Exception as e:
                print('werkbank: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            time.sleep(2)
    threading.Thread(target=lauf, name='werkbank', daemon=True).start()

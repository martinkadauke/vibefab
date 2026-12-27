"""vibeFab: what the machines need for a project's parts is worked out by itself, as soon as the design rests. Finished 3D objects for printing that arise in projects are sliced automatically on a best-effort basis, and so are the CNC and laser parts.

  waechter()       a thread for the printer and one for the mill (a milling plan may take an hour), started with the server. A project is due when its design has changed since the last time and nobody is at it: no turn of the agent waits or runs, nothing is being
                   thought through, and RUHE seconds have passed. Printed parts are sliced (werkstatt_druckfertig.machen), milled ones planned, computed and checked (werkstatt_cam.rechnen, voll)
  anstossen(pid)   now, whatever happened before (the user's "Nochmal")
  stand(pid)       {fehler: [sentences], t}: what did not work
  ansage(pid)      a word on the start page with the one button that is left

Nothing goes to a machine by it, except the newer version of a print file that lay on the printer already. It comes last on the compute server: whoever waits for something goes first."""
import concurrent.futures
import hashlib
import json
import threading
import time
from urllib.parse import quote

import cad_history as cad
import project_rules
import projects as P
import werkstatt_ablage as ABLAGE

RUHE, SOFORT, TAKT, FRISCH = 50, 4, 10, 6 * 3600          # (s) without a change before it starts; between two looks; how long after the last change the user still hears of it (an older project is done quietly)
NOCHMAL = (600, 1200, 3600, 7200, 21600)          # (s) after which something that failed is tried again: the NAS slept, the compute server was away
ZUGLEICH = 3          # so many milling plans of a project at once
_lock = threading.RLock()
_ruf = {}          # {what: an event that ends its waiting}
_z = {}          # {what: the project it is at}


def _datei(pid):
    return ABLAGE.projekt(pid, 'selbst.json')


def _lies(pid):
    try:
        return json.loads(_datei(pid).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _merke(pid, art, **neu):
    with _lock:
        d = _lies(pid)
        d[art] = dict(d.get(art) or {}, **neu)
        f = _datei(pid)
        f.parent.mkdir(parents=True, exist_ok=True)
        t = f.with_suffix('.tmp')
        t.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        t.replace(f)


def _projekte(db):
    """[(pid, newest revision, when)] of the projects nobody is working on"""
    import werkstatt_plan
    import werkstatt_uebernehmen as U
    aktiv = {r[0] for r in db.execute("SELECT DISTINCT project FROM project_message WHERE state IN ('queued','pending')")} | set(werkstatt_plan._jobs)
    return [(pid, rid, t) for pid, rid, t in db.execute('SELECT p.id, r.id, r.created FROM project p JOIN cad_revision r ON r.id=(SELECT max(id) FROM cad_revision WHERE project=p.id) WHERE p.archived IS NULL') if pid not in aktiv and not U.ruht(pid, rid)]


def _marke(art):
    """what else it hangs on beside the design: the milling plans on the programs that reckon and check them"""
    if art == 'bild':          # (2: every side of it, not only two)
        return '2'
    if art != 'fraesen':
        return ''
    import werkstatt_cam
    import werkstatt_rund
    return werkstatt_cam._code() + '+' + werkstatt_rund._code()          # (all round, on the 4th axis, is a program of its own)


def _offen(d, art, rid, jetzt):
    """is there something to do for this revision? What went wrong is tried again, less and less often"""
    s = d.get(art) or {}
    if s.get('rev') != rid or (s.get('code') or '') != _marke(art):
        return True
    n = s.get('versuche') or 0
    return bool(s.get('nochmal')) and n <= len(NOCHMAL) and jetzt - (s.get('t') or 0) > NOCHMAL[min(n, len(NOCHMAL)) - 1]


def _faellig(art):
    import werkstatt_teil
    jetzt = time.time()
    with P.database() as db:
        l = [(pid, rid) for pid, rid, t in sorted(_projekte(db), key=lambda q: -(q[2] or 0)) if jetzt - (t or 0) > (SOFORT if werkstatt_teil.ist(pid) else RUHE)]          # (one simple part: the user is waiting for it)
    return [(pid, rid) for pid, rid in l if _offen(_lies(pid), art, rid, jetzt)]


def _weiter(pid, rid):
    """has the design gone on meanwhile, or is somebody at it again?"""
    with P.database() as db:
        return not any(p == pid and r == rid for p, r, _ in _projekte(db))


def _draengt(art, pid, rid):
    """this one is only gone over again because the programs have changed, while a new design has come that nothing has been worked out for. (Otherwise a new design's milling plan could wait behind a hundred and thirty parts being checked once more)"""
    if (_lies(pid).get(art) or {}).get('rev') != rid:
        return False
    return any(p != pid and (_lies(p).get(art) or {}).get('rev') != r for p, r in _faellig(art))


# ---------------------------------------------------------------- print
def drucken(pid, weg):
    import werkstatt_druckfertig as DF
    try:
        n, fehl = DF.machen(pid, weg)
    finally:
        DF._laeuft.pop(pid, None)
    if n:
        ansage(pid)
    return fehl


# ---------------------------------------------------------------- mill
def _holzteile(db, pid):
    """the parts the mill's own planner can take: wood, made here, each only once"""
    import werkstatt_cam as C
    import werkstatt_rund as R
    import werkstatt_wege as W
    import werkstatt_gemacht
    _, doc = cad.rev(db, pid)
    import werkstatt_einlage as EIN
    parts, out, schon, folgen = doc.get('parts') or {}, [], werkstatt_gemacht.je_teil(pid), EIN.folge(db, pid, _, doc)
    for k, p in parts.items():
        if k not in schon and p.get('mesh') and project_rules.role(p) == 'made' and p.get('instanceOf') not in parts and W.weg(p, W.groesse(db, doc, k, p))[0] == 'fraesen':
            material = str((p.get('manufacturing') or {}).get('material') or p.get('material') or '')
            if not C._geht_nicht(material) and C._profil(material) and not any(w['stufe'] == 'stopp' for w in W.pruefe('fraesen', p, W.groesse(db, doc, k, p))):
                f = None if R.gemeint(p) else folgen.get(k)          # (with poured inlays: job by job, the last one first, for it settles the board)
                out += [(q, EIN.titel(f, EIN.nummer(q)), False) for q in EIN.keys(k, f)[::-1]] if f else [(k, str(p.get('name') or k), R.gemeint(p))]
    return out, C.liste(db, pid), R.liste(db, pid)


def fraesen(pid, weg):
    import werkstatt_cam as C
    import werkstatt_einlage as EIN
    import werkstatt_rund as R
    with P.database() as db:
        teile, da, rundum = _holzteile(db, pid)
    fehl, l = [], []
    for k, name, rund in teile:
        s = (rundum if rund else da).get(EIN.haupt(k)) or {}
        if not (s.get('geprueft') and not s.get('alt_code') and (s.get('ok') or not s.get('vorschlag_alt')) or (s.get('mappe') and not s.get('alt'))):          # (else: computed exactly already, or at the mill as it is)
            l.append((k, name, rund))

    def eins_(q, art='voll'):          # one part, waited for
        k, name, rund = q
        if weg():
            return ''
        try:
            if rund:          # (all round, on the 4th axis: another planner, the same waiting)
                with P.database() as db:
                    R.rechnen(db, pid, k, art)
                jobs, wer, lang = R._jobs, (k,), 3600
            else:
                C.rechnen(pid, k, art)
                jobs, wer, lang = C._jobs, C.alle_keys(k), 5400
            ende = time.time() + lang
            while any((jobs.get((pid, w)) or {}).get('z') == 'laeuft' for w in wer) and time.time() < ende:
                time.sleep(3)
            f = next((j.get('fehler') for w in wer for j in [jobs.get((pid, w)) or {}] if j.get('fehler')), '')
            return '%s: %s' % (name, f) if f else ''
        except (ValueError, LookupError, RuntimeError, OSError) as e:
            return '%s: %s' % (name, str(e)[:200])
    # First a quick plan for every part that has none: a page opened meanwhile shows that proposal, not a spinner that turns until the exact plan is done. Three at a time; what the user taps goes first.
    with concurrent.futures.ThreadPoolExecutor(ZUGLEICH) as pool:
        list(pool.map(lambda q: eins_(q, 'schau'), [q for q in l if not q[2] and (EIN.ist(q[0]) or not da.get(EIN.haupt(q[0])))]))          # (of a piece with inlays always: only when all its jobs have a plan are its bits numbered)
        fehl = [f for f in pool.map(eins_, l) if f]
        guss = [q for q in l if EIN.ist(q[0])]
        for _ in range(2):          # (one of them has changed the board or a bit's number for the others: those once more)
            if fehl or not guss or weg():
                break
            with P.database() as db:
                da = C.liste(db, pid)
            guss = [q for q in guss if not (da.get(EIN.haupt(q[0])) or {}).get('geprueft')]
            fehl = [f for f in pool.map(eins_, guss) if f]
    return fehl


def bild(pid, weg):
    import werkstatt_render
    return werkstatt_render.deckbild(pid, weg)


ARTEN = dict(druck=drucken, fraesen=fraesen, bild=bild)


# ---------------------------------------------------------------- what the user hears of it
def _platten(l):
    m, g = sum(p['minuten'] or 0 for p in l), sum(p['gramm'] or 0 for p in l)
    return ' · '.join(x for x in (l[0]['name'] if len(l) == 1 else '%d Platten' % len(l), '%d h %02d min' % divmod(m, 60) if m >= 60 else '%d min' % m if m else '', '%d g' % round(g) if g else '') if x)


def noch(pid):
    """the words of that card as things stand now, '' when no plate is waiting any more: each plate is on the printer, on its way there, being printed or already printed, whichever button was pressed for it. Without this the card kept offering a printer for a job that was already started."""
    import werkstatt_druckfertig as DF
    with P.database() as db:
        l = DF.stand(db, pid)['platten']
    w = [p for p in l if p['stufe'] == 'bereit']
    return ('Druckfertig · ' if len(w) == len(l) else 'Noch ') + _platten(w) if w else ''


def ansage(pid):
    """the plates are ready: a note on the start page, with the button that is left. Stays open until the user has loaded them, been at the printer, or the design goes on"""
    import werkstatt_druckfertig as DF
    import werkstatt_meldungen as M
    with P.database() as db:
        s = DF.stand(db, pid)
        titel = (db.execute('SELECT name FROM project WHERE id=?', (pid,)).fetchone() or [''])[0]
        t = (db.execute('SELECT max(created) FROM cad_revision WHERE project=?', (pid,)).fetchone() or [0])[0] or 0
    l = [p for p in s['platten'] if p['stufe'] == 'bereit']
    if not l or time.time() - t > FRISCH:
        return
    text = _platten(l)
    M.sage('druckfertig|%s|%s' % (pid, hashlib.sha1('|'.join('%s %s' % (p['datei'], p['v']) for p in l).encode()).hexdigest()[:12]), 'drucker', 'druckfertig', 'info', titel, 'Druckfertig · ' + text, 'druckfertig-' + pid,
           '/p/%s/#ws=design&vibe=fertigen' % quote(pid), leise=True, laden=pid)


def stand(pid):
    d = _lies(pid)
    return dict(fehler=[f for a in ARTEN for f in (d.get(a) or {}).get('fehler') or []], rechnet=[a for a in ARTEN if _z.get(a) == pid])


def bildkommt(db, pid):
    """is the photo of the design as it is now still to be made?"""
    import werkstatt_uebernehmen as U
    r = next((rid for rid, weg in db.execute('SELECT max(r.id), p.archived FROM cad_revision r JOIN project p ON p.id=r.project WHERE p.id=? GROUP BY p.id', (pid,)) if not weg), None)
    s = _lies(pid).get('bild') or {}
    return bool(r) and not U.ruht(pid, r) and (s.get('rev') != r or bool(s.get('nochmal')) and (s.get('versuche') or 0) <= len(NOCHMAL))


def anstossen(pid):
    import werkstatt_uebernehmen
    werkstatt_uebernehmen.wecken(pid)
    vergiss(pid)


def vergiss(pid):
    """what was worked out for it, and what did not work, holds no more: it is looked at anew, if the project is being built on"""
    with _lock:
        d = _lies(pid)
        for a in ARTEN:
            if d.get(a):
                d[a].update(rev=None, versuche=0, fehler=[])
        if d:
            _datei(pid).write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    for r in _ruf.values():
        r.set()


def eins(pid, rid, a):
    """one project, one kind of machine"""
    if _weiter(pid, rid):
        return
    _z[a] = pid
    vor = _lies(pid).get(a) or {}
    marke = _marke(a)
    halt = []
    n = (vor.get('versuche') or 0) + 1 if vor.get('rev') == rid and (vor.get('code') or '') == marke else 1
    t = time.time()
    try:
        def weg():          # (once it has been said, it holds: what is running comes to its end, nothing new is begun)
            if not halt and (_weiter(pid, rid) or _draengt(a, pid, rid)):
                halt.append(1)
            return bool(halt)
        fehl = ARTEN[a](pid, weg)
    except Exception as e:          # (one project that does not work out keeps none of the others from it)
        print('selbst %s %s: %s: %s' % (pid, a, type(e).__name__, str(e)[:400]), flush=True)
        fehl = ['Das Ausrechnen ging nicht.']
    finally:
        _z[a] = ''
    if (halt or _weiter(pid, rid)) and not fehl:          # (broken off because the design went on, or for something new: it comes round again by itself, and what is done already is done)
        return
    _merke(pid, a, rev=rid, code=marke, t=round(time.time()), dauer=round(time.time() - t), fehler=[str(f)[:260] for f in fehl][:8], versuche=n, nochmal=bool(fehl))


def waechter():
    """started once with the server"""
    if _ruf:
        return

    def runde(a):
        time.sleep(45)          # (the printer's line and the archive stand by then)
        while True:
            try:
                l = _faellig(a)          # (looked at anew after every one of them: the newest design comes first, also one that has only just come)
                if l:
                    eins(*l[0], a)
                    time.sleep(1)
                    continue
            except Exception as e:
                print('selbst %s: %s: %s' % (a, type(e).__name__, str(e)[:300]), flush=True)
            _ruf[a].wait(TAKT)
            _ruf[a].clear()
    for a in ARTEN:
        _ruf[a] = threading.Event()
        threading.Thread(target=runde, args=(a,), daemon=True, name='selbst-' + a).start()

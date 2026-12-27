"""vibeFab: how strong and how fast the laser burns on which wood. Nothing is made up here (vibemill's rule A09; guessing once went wrong): a value comes from a job
that really ran and pleased the user, or from the field tapped on the user's own test strip. For any other wood there is none, and the plan offers the test.

  werte(plan)              the wood of this plan and, if there is one, its value: s (share of the power), f (mm/min)
  waehlen(holz, f, feld)   the field of the strip the user likes: from now on the value for this wood (werkstatt/laser.json)
  test(...)                the strip as a job of its own at the mill: computed like a plan (cam_lauf.lasertest: vibemill's own strip, its own laser checker), handed in like a plan

  GET  cam/laser?teil=            wood, value, the test at the mill
  POST cam/lasertest {teil}       POST cam/laserwert {teil, f, feld}"""
import json
import os
import re
import threading
import time

import werkstatt_ablage as ABLAGE

LEITER = (.04, .05, .06, .07, .09, .11, .13, .16, .20, .24, .29, .36, .44, .54, .65, .80)          # the 16 fields of vibemill's strip (handlaser.LEITER; the test compares both)
REIHEN = (1000, 2000)          # mm/min: the row behind (one dot), the row in front (two dots)
# what the finished jobs were burned with. `ja` finds the wood in the material's name, `nein` excludes another one; klein: small letters burn out less when it goes faster
GEMESSEN = (
    dict(holz='MDF', ja=r'\bmdf\b', s=.80, f=1000, quelle='MDF, gemessen 08.12.2026', job='Randprobe, Zahlen und Flächen'),
    dict(holz='Sperrholz', ja=r'sperrholz', nein=r'multiplex', s=.85, f=2000, quelle='Sperrholz, gemessen 27.11.2026', job='Brenntest'),
    dict(holz='Birke', ja=r'birke', nein=r'multiplex|sperrholz', s=.65, f=1000, quelle='Birke, gemessen 15.12.2026', job='Lasertest und Schrift'),
    dict(holz='Massaranduba', ja=r'massaranduba', s=1.0, f=400, klein=dict(bis=4.0, s=1.0, f=700), quelle='Massaranduba, gemessen 07.12.2026', job='Lasertest und Schrift'),
    dict(holz='Fichte', ja=r'fichte', s=.517, f=1000, quelle='Fichte, gemessen 15.11.2026', job='Lasertest, dunkelste Stufe'))
ARTEN = (('multiplex', 'Multiplex'), ('sperrholz', 'Sperrholz'), ('mdf', 'MDF'), ('massaranduba', 'Massaranduba'), ('eiche', 'Eiche'), ('nuss', 'Nussbaum'), ('buche', 'Buche'), ('ahorn', 'Ahorn'), ('esche', 'Esche'), ('kiefer', 'Kiefer'),
         ('fichte', 'Fichte'), ('birke', 'Birke'), ('kirsch', 'Kirsche'), ('linde', 'Linde'), ('pappel', 'Pappel'), ('lärche', 'Lärche'), ('teak', 'Teak'), ('bambus', 'Bambus'))
_lock = threading.RLock()
_tests = {}          # {wood: {t, z, mappe | fehler}}: the strip on its way to the mill


def _datei():
    return ABLAGE.werkstatt('laser.json')


def _lies():
    try:
        d = json.loads(_datei().read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = {}
    return dict(werte=d.get('werte') or {}, tests=d.get('tests') or {})


def _schreib(d):
    f = _datei()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix('.tmp')
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, f)


def holz(plan):
    """the wood that will lie on the mill, in one word: the board's when it comes from the stock, else the part's"""
    text = str((plan.get('brett') or {}).get('holz') or (plan.get('material') or {}).get('name') or '')
    art = next((n for w, n in ARTEN if w in text.lower()), '')
    return text, art or ' '.join(re.split(r'[,(\d]', text)[0].split()[:2])[:24] or 'dieses Holz'


# a wood nobody has measured burns about like the measured one it resembles: that one's value,
# a good step weaker. Too pale is burned once more, too dark is not; and wherever such a value appears it says that it is a guess, with the way to the test beside it
WIE = (('Birke', r'ahorn|buche|esche|linde|pappel|kirsch|bambus|multiplex|erle'), ('Massaranduba', r'eiche|nuss|teak|bangkirai|mahagoni|palisander'), ('Fichte', r'kiefer|tanne|lärche|douglasie|leimholz|nadel'))


def _geschaetzt(text):
    wie = next((w for w, m in WIE if re.search(m, text, re.I)), '')
    g = next((g for g in GEMESSEN if g['holz'] == wie), None)
    return dict(s=round(.85 * g['s'], 2), f=g['f'], quelle='geschätzt nach %s, noch nicht gemessen' % wie, geschaetzt=wie) if g else {}


def werte(plan):
    """-> dict(holz, s, f, quelle, …); geschaetzt: nobody has measured this wood yet, the value is that of the one it resembles, a step weaker; without s: it resembles none"""
    text, name = holz(plan)
    eigen = _lies()['werte'].get(name.lower())
    if eigen:
        return dict(holz=name, s=eigen['s'], f=eigen['f'], quelle=eigen['quelle'], eigen=True)
    g = next((g for g in GEMESSEN if re.search(g['ja'], text, re.I) and not (g.get('nein') and re.search(g['nein'], text, re.I))), None)
    return dict(holz=name, **{k: g[k] for k in ('s', 'f', 'klein', 'quelle') if k in g}) if g else dict(holz=name, **_geschaetzt(text))


def lasert(plan):
    return any(o['art'] == 'beschriften' and o.get('wie') == 'laser' and o.get('an', True) and (o.get('text') or o.get('rahmen') or o.get('gravur')) for o in plan.get('operationen') or [])


def fuer_lauf(plan):
    """what the runner gets, and what the mark of a result depends on: only when something is burnt at all"""
    return {k: v for k, v in werte(plan).items() if k != 'eigen'} if lasert(plan) else None


def waehlen(plan, f, feld):
    if f not in REIHEN or not isinstance(feld, int) or not 1 <= feld <= 16:
        raise ValueError('Dieses Feld gibt es auf dem Streifen nicht.')
    name = holz(plan)[1]
    with _lock:
        d = _lies()
        d['werte'][name.lower()] = dict(holz=name, s=LEITER[feld - 1], f=f, feld=feld, quelle='%s, Lasertest %s' % (name, time.strftime('%d.%m.%Y')), t=round(time.time()))
        _schreib(d)
    return d['werte'][name.lower()]


def stand(plan):
    """what the page shows of it"""
    w = werte(plan)
    name = w['holz']
    d = _lies()
    t = _tests.get(name.lower()) or {}
    alt = d['tests'].get(name.lower()) or {}
    return dict(holz=name, wert={k: w.get(k) for k in ('s', 'f', 'quelle', 'eigen', 'geschaetzt')} if w.get('s') else None, feld=(d['werte'].get(name.lower()) or {}).get('feld'), leiter=list(LEITER), reihen=list(REIHEN),
                test=dict(z=t.get('z') or ('fertig' if alt else ''), mappe=t.get('mappe') or alt.get('mappe') or '', fehler=t.get('fehler') or '', schritt=t.get('schritt') or '', seit=round((t.get('ende') or time.time()) - t['t']) if t else 0))


def test(db, pid, plan):
    """the strip for this wood becomes a job at the mill. Computing and handing in are werkstatt_cam's; nothing starts by it"""
    import werkstatt_cam as C
    name = holz(plan)[1]
    k = name.lower()
    with _lock:
        if (_tests.get(k) or {}).get('z') == 'laeuft':
            return
        j = _tests[k] = dict(t=time.time(), z='laeuft', schritt='Schreibt den Teststreifen')
    auftrag = dict(holz=name, T=float((plan.get('brett') or {}).get('T_min') or 10))

    def lauf():
        work, ziel, neu = ABLAGE.arbeit('fraesplan'), None, []
        try:
            if not ABLAGE.nas_da():
                raise RuntimeError('Die Ablage ist gerade nicht da.')
            aus = C.rechne_einmal(work, auftrag, 'lasertest', j, 'Lasertest ' + name)
            e = json.loads((aus / 'ergebnis.json').read_text(encoding='utf-8'))
            if not e.get('ok'):
                raise RuntimeError(e.get('fehler') or 'Der Teststreifen ließ sich nicht rechnen.')
            j['schritt'] = 'Wird zum Auftrag'
            with C.P.database() as db2:
                basis = ABLAGE.fraesen(pid, db2)
                neu = [o for o in (basis, basis.parent) if not o.exists()]
                titel = C.projekttitel(db2, pid)
                ziel = C.ablegen(aus, ABLAGE.fraesen(pid, db2, anlegen=True), 'Lasertest ' + name, titel)
            mappe = C._nimm(ziel, 'Lasertest ' + name)
            with _lock:
                d = _lies()
                d['tests'][k] = dict(mappe=mappe, ordner=ziel.name, t=round(time.time()))
                _schreib(d)
            j.update(z='fertig', mappe=mappe)
        except Exception as ex:
            print('lasertest %s: %s: %s' % (name, type(ex).__name__, str(ex)[:300]), flush=True)
            if ziel:
                C._zurueckziehen(ziel, neu)
            j.update(z='fehler', fehler=str(ex)[:300] if isinstance(ex, RuntimeError) else 'Beim Rechnen ging etwas schief.')
        finally:
            j['ende'] = time.time()
            C.shutil.rmtree(work, ignore_errors=True)
    threading.Thread(target=lauf, daemon=True).start()

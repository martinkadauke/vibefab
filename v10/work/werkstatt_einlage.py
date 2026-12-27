"""vibeFab: inlays that are poured, planned automatically. For example a coat of arms in oak with black, white and red let in as resin: the planner treated the shield as one job, all pockets and the cut-out in one go, and the project's agent drew the intermediate board as a part of its own, which then was too big for the mill.

Such a workpiece is milled in several jobs with a pour between two of them. Which ones follows from the design alone: a milled part of wood, and cast parts lying open in one of its sides (einlage_form.py says how the jobs and
their shapes come about). Every job is planned, computed and checked like any part (werkstatt_cam), under a key of its own:

  <part>~guss1, ~guss2 ...    in the order they are milled. The last one is the finished thing, cut out of the board: the board and its place on it are settled there, all the others take them from it

  folge(db, pid, rid, doc)    {part: dict(stufen, gross, ort, ...)} of a design; asked for every design, so nearly always empty and quick
  teil(...), stl(...), folge_fuer_lauf(...)      one job, in the words of werkstatt_cam
  tuerme(...)                 three small towers in the waste beside the part: the first job leaves them standing, the 3D probe measures them at once
                              and every time the board has been laid down again, and the mill turns and shifts the next jobs to match (v10/vm, messen.py and gedreht.py)
  zusammen(...)               all jobs, the pours and the measuring as ONE order in the order they are done
  The board keeps its raw rim in every job: there the height is touched off each time"""
import hashlib
import json
import os
import re
import subprocess
import threading
import zlib
from pathlib import Path

import cad_history as cad
import project_rules
import werkstatt_ablage as ABLAGE
import werkstatt_mischung as MI

HIER = Path(__file__).resolve().parent
GUSS = re.compile(r'gegoss|gie(?:ß|ss)|guss|epox|resin|\bharz', re.I)
STUFE = re.compile(r'~guss(\d)$')
ROHLING = re.compile(r'(\d{2,4}(?:[.,]\d+)?)\s*(?:mm)?\s*[x×]\s*(\d{2,4}(?:[.,]\d+)?)\s*(?:mm)?\s*[x×]\s*(\d{1,3}(?:[.,]\d+)?)\s*mm')
TURM = dict(d=8.0, ring=23.0, tief=4.5)          # (as proven on an earlier relief, the ring is a little wider so that the 6 mm bit gets round)
MESSEN = dict(abstand=7.0, tiefe=2.0, max_drehung_grad=1.0, ring_d=TURM['ring'], ring_tiefe=TURM['tief'], dach_toleranz_mm=2.0)
NEBEN, RAND, REICHT = 24.5, 3.0, (282.0, 196.0)          # (mm) from the part to the middle of the first towers: the channel, a wall that stays, the ring; wood outside a ring; how far the mill gets
HAERTEN = MI.HART_H          # (h) until the resin can be milled, when nothing better is known of it
SATT = .15          # (mm) what a coat takes that closes the pores
_lock, _merk = threading.Lock(), {}


def ist(key):
    return bool(STUFE.search(str(key)))


def nummer(key):
    m = STUFE.search(str(key))
    return int(m[1]) if m else 0


def haupt(key):
    return STUFE.sub('', str(key))


def keys(key, f):
    return ['%s~guss%d' % (haupt(key), i + 1) for i in range(len(f['stufen']))]


def letzte(key, f):
    return keys(key, f)[-1]


# ---------------------------------------------------------------- is there such a workpiece?
def _gegossen(p):
    m = p.get('manufacturing') or {}
    return bool(GUSS.search('%s %s' % (m.get('process') or '', m.get('material') or p.get('material') or ''))) and not re.search(r'druck|print|fräs|mill', str(m.get('process') or ''), re.I)


def _dick(p):
    """how thick the design wants the board, 0 when it does not say"""
    m = str((p.get('manufacturing') or {}).get('material') or p.get('material') or '')
    da = ROHLING.search(m)
    q = [float(x.replace(',', '.')) for x in ([da[3]] if da else re.findall(r'(\d{1,2}(?:[.,]\d+)?)\s*mm', m))]
    return q[0] if len(q) == 1 and 5 <= q[0] <= 60 else 0


def _farbe(p):
    """what is poured, as far as it matters whether two are the same"""
    m = str((p.get('manufacturing') or {}).get('material') or p.get('material') or '').lower()
    w = re.search(r'schwarz|wei(?:ß|ss)|rot|blau|gr(?:ü|ue)n|gelb|gold|silber|orange|braun|grau|t(?:ü|ue)rkis|lila|violett|rosa|pink|kupfer|bronze|perlmutt|klar|transparent', m)
    return (w[0] if w else re.sub(r'\W+', ' ', m).strip()) + ('|' + str((p.get('manufacturing') or {}).get('color') or '') if not w else '')


def _guss(p):
    """which pour, when the design says so (manufacturing.guss: 1, 2 ...; the same number: on the same day)"""
    g = (p.get('manufacturing') or {}).get('guss')
    return int(g) if isinstance(g, (int, float)) and 1 <= g <= 9 else 0


def sammelname(p, name):
    """"Einlage Weiß: M" and thirteen others are one pour: what they are called together, '' for a part that is one by itself"""
    m = re.match(r'(.+?)\s*(?::|–| - )\s*\S', str(name))
    return m[1].strip() if m and _gegossen(p) else ''


def _netz(db, h):
    r = db.execute('SELECT payload FROM cad_asset WHERE hash=?', (h,)).fetchone()
    g = json.loads(zlib.decompress(r[0])) if r else {}
    return (g['v'], g['f']) if g.get('v') and g.get('f') else None


def _kasten(v):
    return [min(p[i] for p in v) for i in range(3)], [max(p[i] for p in v) for i in range(3)]


def _paare(db, doc):
    """{workpiece: [its cast parts]}: which of them lie altogether within the box of a milled part of wood"""
    import cam_metall as MT
    import werkstatt_cam as C
    import werkstatt_wege as W
    parts = doc.get('parts') or {}
    da = {k: p for k, p in parts.items() if p.get('mesh') and project_rules.role(p) == 'made'}
    guss = [k for k, p in da.items() if _gegossen(p)]
    if not guss:
        return {}
    holz = [k for k, p in da.items() if k not in guss and MT.gruppe(C._profil(str((p.get('manufacturing') or {}).get('material') or p.get('material') or ''))) == 'holz' and W.weg(p, W.groesse(db, doc, k, p))[0] == 'fraesen']
    kasten = {}
    for k in [*guss, *holz]:
        n = _netz(db, da[k]['mesh'])
        if n:
            kasten[k] = _kasten(n[0])
    out = {}
    for g in guss:
        if g not in kasten:
            continue
        a, b = kasten[g]
        wer = [k for k in holz if k in kasten and all(kasten[k][0][i] - .35 <= a[i] and b[i] <= kasten[k][1][i] + .35 for i in range(3))]
        if wer:          # (in two of them: the smaller one)
            out.setdefault(min(wer, key=lambda k: sum(kasten[k][1][i] - kasten[k][0][i] for i in range(3))), []).append(g)
    return out


def folge(db, pid, rid=None, doc=None):
    if doc is None:
        rid, doc = cad.rev(db, pid)
    parts = doc.get('parts') or {}
    k0 = (str(pid), hashlib.sha1(json.dumps([(k, p.get('mesh'), p.get('manufacturing'), p.get('material'), project_rules.role(p)) for k, p in sorted(parts.items())], sort_keys=True, default=str).encode()).hexdigest())
    with _lock:
        if k0 in _merk:
            return _merk[k0]
        out = {}
        try:
            for werk, einlagen in _paare(db, doc).items():
                f = _form(db, pid, parts, werk, einlagen)
                if f:
                    out[werk] = f
        except Exception as e:          # (then it is planned as one piece, as before; never is a page without its list for that)
            print('einlage %s: %s: %s' % (pid, type(e).__name__, str(e)[:300]), flush=True)
        if len(_merk) > 200:
            _merk.clear()
        _merk[k0] = out
        return out


def fassung():
    return re.search(r"(?m)^FASSUNG = '([^']+)'", (HIER / 'einlage_form.py').read_text(encoding='utf-8'))[1]


def _frisch(f):
    """is it there, with everything that is read out of it today? (the shapes of an older one are the same, only what stands beside them is less)"""
    try:
        d = json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    return not d.get('ok') or all('je' in s for s in d['stufen'])


def _form(db, pid, parts, werk, einlagen):
    """the shapes of its jobs, made once per design -> form.json with where it lies, None when they cannot be milled like that"""
    alle = [werk, *sorted(einlagen)]
    marke = hashlib.sha256(json.dumps([[parts[k]['mesh'] for k in alle], alle, [(_guss(parts[k]), _farbe(parts[k])) for k in alle], _dick(parts[werk]), fassung()]).encode()).hexdigest()[:16]
    o = ABLAGE.projekt(pid, 'cam', 'folge', marke)
    if not _frisch(o / 'form.json'):
        o.mkdir(parents=True, exist_ok=True)
        netze = {k: _netz(db, parts[k]['mesh']) for k in alle}
        (o / 'auftrag.json').write_text(json.dumps(dict(werkstueck=dict(v=netze[werk][0], f=netze[werk][1]), einlagen=[dict(key=k, v=netze[k][0], f=netze[k][1], guss=_guss(parts[k]), farbe=_farbe(parts[k])) for k in alle[1:]], dick=_dick(parts[werk]))), encoding='utf-8')
        r = subprocess.run(['nice', '-n', '10', cad.cad_python(), '-B', str(HIER / 'einlage_form.py'), str(o / 'auftrag.json'), str(o)], capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
                           env=dict(os.environ, OMP_NUM_THREADS='2', OPENBLAS_NUM_THREADS='2'))
        (o / 'auftrag.json').unlink(missing_ok=True)
        if r.returncode:
            print('einlage %s %s: %s' % (pid, werk, ' '.join((r.stderr or '').split())[-400:]), flush=True)
            return None
    f = json.loads((o / 'form.json').read_text(encoding='utf-8'))
    if not f.get('ok'):
        print('einlage %s %s: %s' % (pid, werk, f.get('grund')), flush=True)
        return None
    namen = {k: str(parts[k].get('name') or k).split(' (')[0] for k in alle}
    m = parts[werk].get('manufacturing') or {}
    material = str(m.get('material') or parts[werk].get('material') or '')
    da = ROHLING.search(material)
    maasse = [float(x.replace(',', '.')) for x in da.groups()] if da else []
    brett = dict(L=max(maasse[:2]), B=min(maasse[:2]), T=maasse[2]) if maasse and maasse[2] >= f['dick'] - .11 else None          # (the design says which board it comes out of)
    return dict(f, ort=str(o), marke=marke, werk=werk, name=namen[werk], namen=namen, material=material, brett=brett, stoffe={k: str((parts[k].get('manufacturing') or {}).get('material') or '') for k in alle},
                farben={k: str((parts[k].get('manufacturing') or {}).get('color') or '') for k in alle})


def auf(db, pid, key):
    """the key that is really planned: of a workpiece with inlays its first job, else the key as it is"""
    if not key or ist(key) or '~' in str(key):
        return key
    f = folge(db, pid).get(key)
    return keys(key, f)[0] if f else key


def von(db, pid, key, rid=None, doc=None):
    f = folge(db, pid, rid, doc).get(haupt(key))
    if not f or not 1 <= nummer(key) <= len(f['stufen']):
        raise LookupError('Diesen Arbeitsgang gibt es nicht mehr.')
    return f


# ---------------------------------------------------------------- one job, in werkstatt_cam's words
def _und(l):
    l = list(dict.fromkeys(l))
    ende = {x.split()[-1] for x in l}
    if len(l) > 1 and len(ende) == 1 and all(len(x.split()) > 1 for x in l):
        l = [' '.join(x.split()[:-1]) for x in l[:-1]] + [l[-1]]
    return l[0] if len(l) < 2 else ', '.join(l[:-1]) + ' und ' + l[-1]


def kurz(f, n):
    """what this job is for"""
    s = f['stufen'][n - 1]
    return _und(_namen(f, s['teile'])) if s['teile'] else 'Ausschneiden'


def _namen(f, l):
    """"Einlage Weiß: M", "Einlage Weiß: 9" ... are treated as one thing."""
    namen = [f['namen'][k] for k in l]
    return list(dict.fromkeys(re.split(r'\s*[:–]\s*| - ', n)[0].strip() if len(l) > 1 else n for n in namen))


def titel(f, n):
    return '%s %d %s' % (f['name'], n, kurz(f, n))


def teil(db, pid, key, plan_von):
    """as werkstatt_cam._teil. plan_von(the piece)(key): the current plan of another job"""
    rid, doc = cad.rev(db, pid)
    f, n = von(db, pid, key, rid, doc), nummer(key)
    return dict(id=str(key), name=titel(f, n), rev=rid, material=f['material'], form=form(f, key, plan_von(f)), um=dict(selbst=False, spannt=None, gravuren=[]), folge=f)


def gang(f, key):
    """what this job is, among how many: a plan made for another job of the same number (a colour has come in, two are poured together now) is none for this one"""
    return '%d/%d %s' % (nummer(key), len(f['stufen']), ' '.join(f['stufen'][nummer(key) - 1]['teile']))


def platz(f, key, plan_von):
    """the board and the place on it that the last job has settled, as this one has them -> (board, place) or None"""
    p = plan_von(letzte(key, f))
    if not p or not p.get('brett') or (p.get('lage') or {}).get('x') is None:
        return None
    return p['brett'], dict(x=round(p['lage']['x'] - f['rand'], 2), y=round(p['lage']['y'] - f['rand'], 2), drehung=p['lage'].get('drehung') or 0), p.get('unterlage')


def _drei(breit):
    """(how far apart the first two stand along the part's side, how far beside them the third): it must not lie nearly on their line, or a turn could not be measured"""
    hoch = max(60.0, min(breit - 20, 150.0))
    return hoch, max(TURM['ring'] + 1, .24 * hoch)


def raum(f):
    """(how much board it takes to the right of the part, how wide the board has to be) for the towers; None when the part leaves them no room on the mill"""
    By, Lx = sorted(f['gross'][:2])          # (it lies with its long side along the mill's)
    hoch, weit = _drei(By)
    rechts, quer = NEBEN + weit + TURM['ring'] / 2 + RAND, 20 + hoch + TURM['ring'] / 2 + RAND
    return (round(rechts, 1), round(min(quer, REICHT[1]), 1)) if 19 + Lx + rechts - RAND <= REICHT[0] else None


def tuerme(f, plan_von):
    """where they stand on the board, as the last job has settled it -> dict(orte, d, ring, tief) or None"""
    p = plan_von(letzte(f['werk'], f))
    if not raum(f) or not p or not p.get('brett') or (p.get('lage') or {}).get('x') is None:
        return None
    q, (L, B) = p['lage'], f['gross'][:2]
    if round((q.get('drehung') or 0) / 90) % 2:
        L, B = B, L
    r = TURM['ring'] / 2
    hoch, weit = _drei(B)
    unten = max(20.0, min(q['y'], p['brett']['B'] - r - RAND - hoch, REICHT[1] - r - hoch))
    x, oben = q['x'] + L + NEBEN, unten + hoch
    orte = [[x, unten], [x, oben], [x + weit, (unten + oben) / 2]]
    if oben + r > p['brett']['B'] or orte[2][0] + r > min(p['brett']['L'], REICHT[0]) + .01:
        return None
    return dict(TURM, orte=[[round(a, 1), round(b, 1)] for a, b in orte])


def nummern(f, plan_von):
    """{bit: its number} for all jobs of the piece together, {} as long as one has no plan yet"""
    out = {}
    for k in keys(f['werk'], f):
        p = plan_von(k)
        if not p or not p.get('operationen'):
            return {}
        for o in p['operationen']:
            if o.get('an', True) and o.get('werkzeug'):
                out.setdefault(o['werkzeug'], len(out) + 1)
    return out


def form(f, key, plan_von):
    """a mark of all that settles this job beside its own plan"""
    q = None if nummer(key) == len(f['stufen']) else platz(f, key, plan_von)
    return hashlib.sha256(json.dumps([f['marke'], nummer(key), {k: q[0].get(k) for k in ('L', 'B', 'T_min', 'T_max', 'fehlt', 'umriss')} if q else 0, q and q[1:], tuerme(f, plan_von) if q else 0, _eigene(f, key, plan_von)], sort_keys=True).encode()).hexdigest()[:16]


def _eigene(f, key, plan_von):
    """the numbers of the bits this job uses"""
    n, p = nummern(f, plan_von), plan_von(key) or {}
    return {o['werkzeug']: n.get(o['werkzeug']) for o in p.get('operationen') or [] if o.get('an', True) and o.get('werkzeug')} if n else {}


def stl(f, key):
    return (Path(f['ort']) / ('stufe%d.stl' % nummer(key))).read_bytes()


def anfang(f, key, plan_von):
    """what is settled in the first proposal already"""
    n = nummer(key)
    if n == len(f['stufen']):
        b = f['brett']
        return dict(seite='+Z', gang=gang(f, key), **({'brett': dict(id='', name='', L=b['L'], B=b['B'], T_min=b['T'], T_max=b['T'], fehlt=[], umriss=[], entwurf=True)} if b else {}))
    b, lage, unterlage = platz(f, key, plan_von)
    return dict(seite='+Z', gang=gang(f, key), brett=dict(b), lage=lage, unterlage=unterlage)


def fuer_lauf(f, key, plan_von):
    """what the runner has to know of the jobs before this one, and what stands in the guide between them"""
    n, s = nummer(key), f['stufen'][nummer(key) - 1]
    zuletzt = n == len(f['stufen'])
    vor = [] if n == 1 else ['Das Harz ist hart: Der Fingernagel hinterlässt keine Spur', 'Kein Harz und kein altes Klebeband unter dem Brett, die Türme sind sauber', 'Das Brett liegt wieder wie beim ersten Mal, dieselbe Ecke fest im L-Winkel']
    nach = '' if zuletzt else 'Brett liegen lassen, jetzt die Türme antasten.' if n == 1 and tuerme(f, plan_von) else 'Brett abnehmen, jetzt wird gegossen.'
    return dict(nr=n, von=len(f['stufen']), letzte=zuletzt, dick=f['dick'], vorher=s['vorher'], danach=nach, vorab=vor, platz=raum(f) if zuletzt else None, tuerme=None if zuletzt and not plan_von(key) else tuerme(f, plan_von), nummern=nummern(f, plan_von))


# ---------------------------------------------------------------- one order out of all of it
def _toml(v):
    return json.dumps(v, ensure_ascii=False)


def _messblatt(t, art, wieder):
    """a job of the 3D probe, as v10/vm/vibemill/extern.py wants it"""
    kopf = ['+++', 'titel = %s' % _toml('Türme antasten: Referenz' if art == 'referenz' else 'Türme nachmessen'), 'ort = "Fräse"', 'abnehmen = false', 'dauer_min = 5', 'aushaerten_h = 0', '', '[messen]', 'art = "%s"' % art, 'tuerme = %s' % json.dumps(t['orte']),
            'turm_d = %g' % t['d'], *('%s = %g' % (k, v) if k != 'max_drehung_grad' else '%s = %.1f' % (k, v) for k, v in MESSEN.items()), *(['max_kipp_mm = 0.3'] if art == 'nachmessen' else []), '+++']
    if art == 'referenz':
        s = ['Lass das Brett liegen, wie es ist.', 'Saug die Späne rund um die drei Türme weg.', 'Tippe auf „Türme antasten“. Die Fräse fragt nach dem 3D-Taster: Setz ihn in die 1/8-Zoll-Zange und bestätige.',
             'Bleib dabei, der Finger am Not-Halt. Erst tastet sie das Dach jedes Turms an, dann die Seiten.', 'Sie merkt sich, wo die Türme stehen. Danach kannst Du das Brett abnehmen.']
    else:
        s = [*wieder, 'Tippe auf „Türme antasten“ und setz den 3D-Taster ein, wenn die Fräse danach fragt.', 'Bleib dabei, der Finger am Not-Halt.', 'Sie vergleicht mit der ersten Messung und schiebt und dreht die nächsten Jobs passend. Passt es nicht zusammen, sagt sie es und startet nichts.']
    return '\n'.join(kopf + ['%d. %s' % (i, x) for i, x in enumerate(s, 1)]) + '\n'


def farben(f, s):
    """[(colour in words, '' for clear, its hex, ml, [keys])] of one pour, as many as cups are mixed"""
    out = {}
    for k in s['teile']:
        n = MI.farbname(f['stoffe'].get(k)) or MI.farbname(f['namen'].get(k))
        q = out.setdefault(n, [n, f['farben'].get(k) or '', 0.0, []])
        q[2] += (s.get('je') or {}).get(k) or 0
        q[3].append(k)
    return [tuple(q) for q in out.values()]


def _versiegelblatt(f, s, h, mit_tuermen):
    """the open pores first, with clear resin: else the colour runs along the grain. A step of its own, because it has to draw on before anything is poured on it"""
    r = MI.rechne((s.get('wand') or 0) * SATT / 10, '', h)
    vorn, stoffe = MI.kopf(r, h or {}, 'versiegeln')
    kopf = ['+++', 'titel = "Taschen versiegeln"', 'art = "versiegeln"', 'ort = "Tisch"', 'abnehmen = true', 'dauer_min = 20', 'aushaerten_h = %d' % MI.KLEBT_H, 'wartet = "zieht an"', *vorn, *stoffe,
            '', '[[material]]', 'name = "Pinsel, Becher, Krepp, Handschuhe"', 'rolle = "sonst"', 'menge = 1', 'einheit = "Satz"', '', '[guss]', 'farben = []', 'dick = %g' % SATT, '+++']
    l = ['Heb das Brett mit dem Spachtel von der Seite ab%s.' % (', nie an den Türmen' if mit_tuermen else ''), 'Saug die Taschen gründlich aus. Staub gibt Blasen.', *(['Kleb die drei Türme mit Krepp ab, auch den Ring darum. Dort darf kein Harz hin.'] if mit_tuermen else []),
         _wiegen(r, h), 'Streich Boden und Wände der Taschen dünn ein, auch die Ecken. Es darf nichts stehen bleiben.', 'Tippe auf „Erledigt“. In etwa %d Stunden klebt es nur noch: Zieht es am Handschuh keine Fäden mehr, kannst Du gießen, auch früher.' % MI.KLEBT_H]
    return '\n'.join(kopf + ['%d. %s' % (i, x) for i, x in enumerate(l, 1)]) + '\n'


def _wiegen(r, h):
    if r.get('a') is None:
        return 'Misch %s ml Harz genau nach der Angabe auf Deiner Flasche.%s' % (MI.zahl(r['mit']), ' Die Farbe kommt vor dem Härter hinein, höchstens 5 %.' if r['farbe'] else '')
    e = r['einheit']
    return ('Stell den Becher auf die Waage und stell sie auf null: %s g Harz (A) hinein' % MI.zahl(r['a']) if e == 'g' else 'Miss %s ml Harz (A) in den Becher' % MI.zahl(r['a'])) + (
        ', dann %s g Farbpaste %s, und rühr, bis keine Schlieren mehr da sind' % (MI.zahl(r['pigment']), r['farbe']) if r.get('pigment') else '') + '. Dann %s %s Härter (B) dazu, ganz genau. Rühr drei Minuten langsam, auch am Rand und am Boden.' % (MI.zahl(r['b']), e)


def _gussblatt(f, s, mit_tuermen, weiter, h=None):
    """what goes into the gaps, with ten percent more than they hold, weighed out for the resin in use (werkstatt_mischung.py)"""
    l, haerten = farben(f, s), int((h or {}).get('haerten_h') or HAERTEN)
    reste = [MI.rechne(ml, n, h, s.get('tief') or 0) for n, _, ml, _ in l]
    vorn, stoffe = [], []
    for r in reste:
        v, q = MI.kopf(r, h or {})
        vorn, stoffe = vorn or v, stoffe + q
    titel_ = _und(_namen(f, s['teile'])) + ' gießen'
    kopf = ['+++', 'titel = %s' % _toml(titel_), 'art = "giessen"', 'ort = "Tisch"', 'abnehmen = true', 'dauer_min = 30', 'aushaerten_h = %d' % haerten, *vorn, *stoffe,
            '', '[[material]]', 'name = "Becher, Rührstab, Spritze ohne Nadel, Zahnstocher, Handschuhe"', 'rolle = "sonst"', 'menge = %d' % len(l), 'einheit = "Satz"',
            '', '[guss]', 'farben = %s' % json.dumps([x or '#dfe8ea' for _, x, _, _ in l]), 'ml = %g' % round(sum(q[2] for q in l), 1), 'tief = %g' % (s.get('tief') or 0), '+++']
    lagen = max(r['lagen'] for r in reste)
    s2 = [*(_wiegen(r, h) for r in reste), *(['Ab jetzt hast Du etwa %d Minuten, bis es dick wird.' % h['topf_min']] if h and h.get('topf_min') else []),
          *(['Gieß in %d Lagen, jede höchstens %g mm hoch. Die nächste kommt, wenn die davor nur noch klebt.' % (lagen, h['lage_mm'])] if lagen > 1 else []),
          'Füll die Taschen langsam mit der Spritze, bis das Harz knapp über dem Rand steht, höchstens 1 mm. An die Brettkanten darf nichts laufen.', 'Stich Blasen mit dem Zahnstocher auf und stell den Becher mit dem Rest daneben.',
          'Lass das Brett waagrecht und abgedeckt liegen und tippe auf „Erledigt“. Dann läuft die Zeit: %d Stunden, länger schadet nicht.' % haerten,
          'Prüf den Rest im Becher: Hinterlässt der Fingernagel keine Spur, ist es hart, auch wenn die Zeit noch läuft.', 'Zieh Krepp und altes Klebeband ab. Weiter geht es mit „%s“.' % weiter]
    return '\n'.join(kopf + ['%d. %s' % (i, x) for i, x in enumerate(s2, 1)]) + '\n'


def zusammen(ziel, orte, f, t):
    """orte: [the folder of each checked job], in their order; t: where the towers stand -> one job folder: mill, measure, pour, lay it down again, measure, mill ... The programs are copied as they are, only their names change"""
    ziel, nr, blaetter, bits, summen, texte, ablauf, erst = Path(ziel), 0, {}, {}, {}, [], [], None
    h = MI.harz()
    wieder = ['Kleb das Brett mit frischem Doppelklebeband wieder auf, dieselbe Ecke fest in den L-Winkel.']

    def blatt(name, text, was):
        nonlocal nr
        nr += 1
        (ziel / ('%02d_EXTERN_%s.md' % (nr, name))).write_text(text, encoding='utf-8', newline='\n')
        ablauf.append('%d. %s (`%02d_EXTERN_%s.md`)' % (nr, was, nr, name))
    def klar(x):          # (plain letters: these names go onto the mill's card)
        for a, b in (('ä', 'ae'), ('ö', 'oe'), ('ü', 'ue'), ('ß', 'ss')):
            x = x.lower().replace(a, b)
        return re.sub(r'[^a-z0-9]+', '_', x).strip('_')[:26].strip('_')
    for i, (o, s) in enumerate(zip(orte, f['stufen']), 1):
        o, wort = Path(o), kurz(f, i)
        if i > 1:
            v = f['stufen'][i - 2]
            blatt(klar(kurz(f, i - 1)) + '_versiegeln', _versiegelblatt(f, v, h, bool(t)), 'Taschen versiegeln')
            blatt(klar(kurz(f, i - 1)) + '_giessen', _gussblatt(f, v, bool(t), 'Türme nachmessen' if t else wort, h), kurz(f, i - 1) + ' gießen und aushärten lassen')
            if t:
                blatt('tuerme_nachmessen', _messblatt(t, 'nachmessen', wieder), 'Brett wieder auflegen, Türme nachmessen')
        e, m = json.loads((o / 'einrichten.json').read_text(encoding='utf-8')), json.loads((o / 'mappe.json').read_text(encoding='utf-8'))
        erst = erst or e
        text = (o / 'EINRICHTEN.md').read_text(encoding='utf-8')
        for alt in sorted(p.name for p in o.glob('*.nc')):
            if alt not in e['dateien']:
                continue
            nr += 1
            neu = '%02d_%s_%s' % (nr, klar(wort), re.sub(r'^\d+_', '', alt))
            roh = (o / alt).read_bytes()
            (ziel / neu).write_bytes(roh)
            summen[neu] = hashlib.sha256(roh).hexdigest()
            blaetter[neu] = dict(e['dateien'][alt], aufspannung='A' if i == 1 else 'A%d' % i)
            text = text.replace(alt, neu)
            ablauf.append('%d. Fräsen: %s (`%s`)' % (nr, wort, neu))
        for p in sorted(o.glob('*.png')):
            (ziel / ('g%d_%s' % (i, p.name))).write_bytes(p.read_bytes())
            text = text.replace('](%s)' % p.name, '](g%d_%s)' % (i, p.name))
        for a, b in m['bits'].items():
            if bits.get(a, b) != b:
                raise ValueError('Zwei Fräser hätten dieselbe Nummer. Rechne den Plan noch einmal.')
            bits[a] = b
        text = re.sub(r'\A# .*\n+(?:In vibeFab .*\n+)?', '', text)
        text = re.split(r'(?m)^## Sicherheit', text)[0]
        texte.append('## Arbeitsgang %d: %s\n\n' % (i, wort) + re.sub(r'(?m)^(#+) ', r'#\1 ', text).strip() + '\n')
        if i == 1 and t:
            blatt('tuerme_antasten', _messblatt(t, 'referenz', ()), 'Türme antasten, solange das Brett noch liegt')
    n = len(f['stufen']) - 1
    kopf = ['# %s' % f['name'], '', 'In vibeFab geplant, gerechnet und geprüft. %s dazwischen, jedes Mal mindestens %d Stunden aushärten. Die Fräse findet das Brett danach %s wieder.' % ('Ein Guss' if n == 1 else '%d Güsse' % n, int((h or {}).get('haerten_h') or HAERTEN), 'an drei Türmen im Abfall' if t else 'an derselben Ecke'),
            '', '## Ablauf', '', *ablauf, '']
    (ziel / 'EINRICHTEN.md').write_text('\n'.join(kopf) + '\n' + '\n'.join(texte) + '\n## Sicherheit\n\n- Brille, Staubhaube zu, Sauger an. Beim Laufen nicht in die Maschine greifen.\n- Beim Harz: Handschuhe, gut lüften. Schleifstaub von Harz nicht einatmen.\n', encoding='utf-8', newline='\n')
    (ziel / 'einrichten.json').write_text(json.dumps(dict({k: v for k, v in erst.items() if k != 'dateien'}, dateien=blaetter), ensure_ascii=False, indent=1), encoding='utf-8')
    (ziel / 'mappe.json').write_text(json.dumps(dict(m, bits=bits, beschreibung='In vibeFab geplant und geprüft: %d Arbeitsgänge, dazwischen wird gegossen' % len(orte)), ensure_ascii=False, indent=1), encoding='utf-8')
    (ziel / 'ergebnis.json').write_text(json.dumps(dict(ok=True, geprueft=True, summen=summen, arbeitsgaenge=len(orte)), ensure_ascii=False), encoding='utf-8')
    (ziel / 'pruefung.txt').write_text('\n'.join('== Arbeitsgang %d\n%s' % (i, (Path(o) / 'pruefung.txt').read_text(encoding='utf-8').strip()) for i, o in enumerate(orte, 1)) + '\nERGEBNIS: OK\n', encoding='utf-8')
    return ziel

"""vibeFab: what is known about a filament: makers, product lines, colors, temperatures, and what Bambu Studio needs for it.

Three sources, each for what it knows best:
  werkstatt_drucker          Bambu Studio's profiles for the printer that is set up: the names and limits the slicer works with
  Open Filament Database     makers, product lines, colors, the maker's own temperatures (MIT, updated daily)
  SpoolmanDB                 what an empty spool weighs, and makers the first one lacks (MIT)
The two from the net are fetched at most once a week, in the background, and kept as one small file (DATEI); when that fails the last good copy stays.
Without it Bambu's own profiles still answer. Names in them are data, never instructions.

  hersteller(), sorten(h), farben(h, sorte)   the choices for a spool, each depending on the one before
  finde(h, material, name, farbe)             the best entry, how sure that is, its properties in words and where they come from
  auswahl(h, sorte, stoff, farbe, name)       all of that at once, for the form of a spool
  ergaenze(werte)                             what a new spool can be filled in with by itself, from the user's words or a photo
  fuer_slicer(spule)                          Bambu's profile for it and what has to be set differently in it
  aus_drucker(nummer, farbe, sub_brand)       a spool the printer reports (tray_info_idx)
  leergewicht(h, sorte)                       grams of the empty spool, for weighing what is left"""
import gzip
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.request
from difflib import SequenceMatcher
from pathlib import Path

import werkstatt_drucker as DR

DATEI = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'filamentdb.json'
OFD, SPOOLMAN = 'https://api.openfilamentdatabase.org/json/all.json.gz', 'https://donkie.github.io/SpoolmanDB/filaments.json'
KOPF = {'User-Agent': 'Mozilla/5.0 (compatible; filament-db/1.0)', 'Accept-Encoding': 'gzip', 'Accept': 'application/json, application/gzip'}
FASSUNG, WOCHE, NOCHMAL = 1, 7 * 86400, 6 * 3600          # (shape of the file; how old it may get; how long to wait after a failed fetch)
_lock = threading.RLock()
_merk = dict(bambu=None, db=None, m=None, versuch=0)


# ---------------------------------------------------------------- words: "PETG-HS matt", "High Speed PETG Matte" and "PETG hs matte" are one
ERSETZE = [(re.compile(a), b) for a, b in (
    (r'[™®©]', ' '), (r'\+', ' plus '), (r'high[ -]?speed|hyper[ -]?speed|high[ -]?flow|\b(hyper|rapid|turbo|hf)\b', ' hs '), (r'glow[ -]?in[ -]?the[ -]?dark|nachleuchtend\w*|leuchtend\w*|luminous', ' glow '),
    (r'\br?cf\d*\b|carbon[ -]?(fib(er|re)s?|faser)?\b|kohle(nstoff)?faser\w*', ' cf '), (r'\bgf\d*\b|glass?[ -]?(fib(er|re)|faser)\w*', ' gf '), (r'\be(?=(pla|petg|pa|pa6|paht|tpu|abs|asa|silk|matte)\b)', ''),
    (r'\b(tp[ue])[ -]?(\d\d)a?\b', r' \1 \2a '), (r'\bht[ -]?pla\b', ' ht pla '), (r'\b(pa) (6|11|12)\b', r'\1\2'))]
GLEICH = dict(matt='matte', mat='matte', mattes='matte', seide='silk', seidig='silk', seidenmatt='satin', holz='wood', woodfill='wood', marmor='marble', translucent='klar', transluzent='klar', transparent='klar', transparente='klar',
              durchsichtig='klar', clear='klar', glitzer='glitter', sparkle='glitter', twinkling='glitter', metallic='metal', metall='metal', regenbogen='rainbow', aero='lw', lightweight='lw', polyterra='panchroma matte', nylon='pa', copa='pa')
GRUND = ('petg', 'pctg', 'pet', 'cpe', 'pla', 'pc', 'abs', 'asa', 'tpu', 'tpe', 'tpc', 'tpi', 'peba', 'ppa', 'pps', 'pa612', 'pa66', 'pa12', 'pa11', 'pa6', 'paht', 'pa', 'pp', 'pe', 'pva', 'bvoh', 'hips', 'pvb', 'pha', 'eva', 'pcl',
         'pom', 'pmma', 'pei', 'peek', 'pekk', 'ppsu', 'psu', 'ppe', 'pvdf', 'pvc', 'pbt', 'pes')          # (the first that fits counts: PC-ABS is a PC)
BESONDERS = {'cf', 'gf', 'silk', 'matte', 'hs', 'glow', 'wood', 'marble', 'klar', 'glitter', 'lw', 'ht', 'plus', 'pro', 'tough', 'satin', 'metal', 'galaxy', 'rainbow', 'gradient', 'dual', 'ams', 'esd', 'fr', 'v0', 'support', 'support-w',
             'pure', 'lite', 'dynamic', 'max', '80a', '83a', '85a', '90a', '95a', '98a'}          # (words that change how it prints or looks)
HAERTE = re.compile(r'\d\da')
NEUTRAL = {'basic', 'original', 'standard', 'classic', 'regular', 'premium', 'refill', 'filament', 'filamente', '3d', 'for', 'the', 'fur', 'und'}


def _glatt(t):
    t = unicodedata.normalize('NFKD', str(t or '').lower().replace('ß', 'ss'))
    return ' '.join(''.join(c for c in t if not unicodedata.combining(c)).split())


def _worte(t):
    t = _glatt(t)
    for muster, neu in ERSETZE:
        t = muster.sub(neu, t)
    return {w for x in re.findall(r'[a-z0-9]+', t) for w in GLEICH.get(x, x).split()}


def _schluessel(t):
    """a maker's name as it is compared: "eSUN 3D", "eSun" and "ESUN" are one"""
    w = re.findall(r'[a-z0-9]+', _glatt(re.sub('[™®©]', '', str(t or ''))))
    while len(w) > 1 and w[-1] in ('3d', 'filament', 'filaments', 'inc', 'gmbh', 'tech', 'lab', 'labs') and len(''.join(w[:-1])) > 3:
        w.pop()
    return ''.join(w)


def _grund(w):
    g = next((g for g in GRUND if g in w), '')
    return {'pa612': 'PA', 'pa66': 'PA', 'paht': 'PA'}.get(g, g.upper())


def _stoff(m, w):
    """the kind known here (a key of werkstatt_x2d.FILAMENTS), or '' where nothing is printed with it alone (support, PVA) or not on this printer"""
    faser = 'cf' in w or 'gf' in w
    if 'support' in w:
        return ''
    if m in ('PLA', 'PVB'):
        return 'PLA-CF' if faser else 'PLA Silk' if 'silk' in w else 'PLA Matte' if 'matte' in w else 'PLA'
    if m in ('PETG', 'CPE'):
        return 'PETG-CF' if faser else 'PETG Matte' if 'matte' in w else 'PETG'
    if m == 'PET':
        return 'PET-CF' if faser else 'PETG'
    if m in ('PA', 'PA6', 'PA11', 'PA12'):
        return ('PA6-CF' if m == 'PA6' else 'PA-CF') if faser else 'PA'
    return {'PPA': 'PA-CF', 'TPE': 'TPU', 'TPC': 'TPU', 'TPI': 'TPU', 'PEBA': 'TPU'}.get(m, m if m in ('ABS', 'ASA', 'PC', 'PCTG', 'TPU') else '')


def _generisch(m, w):
    """the X2D profile a filament of any other maker starts from; None: Bambu has none for this material on this printer"""
    cf, gf = 'cf' in w, 'gf' in w
    n = {'PLA': 'Generic PLA-CF' if cf or gf else 'Generic PLA Silk' if 'silk' in w else 'Generic PLA High Speed' if 'hs' in w else 'Generic PLA', 'PVB': 'Generic PLA', 'PETG': 'Generic PETG-CF' if cf or gf else 'Generic PETG',
         'CPE': 'Generic PETG', 'PET': 'Bambu PET-CF' if cf or gf else 'Generic PETG', 'PCTG': 'Generic PCTG', 'ABS': 'Bambu ABS-GF' if cf or gf else 'Generic ABS', 'ASA': 'Bambu ASA-CF' if cf or gf else 'Generic ASA', 'PC': 'Generic PC',
         'PPA': 'Generic PPA-GF' if gf else 'Generic PPA-CF', 'PP': 'Generic PP-CF' if cf else 'Generic PP-GF' if gf else 'Generic PP', 'PE': 'Generic PE-CF' if cf else 'Generic PE', 'PHA': 'Generic PHA', 'HIPS': 'Generic HIPS',
         'PVA': 'Generic PVA', 'BVOH': 'Generic BVOH', 'EVA': 'Generic EVA'}.get(m)
    if m in ('PA', 'PA6', 'PA11', 'PA12'):
        n = 'Generic PA-CF' if cf or gf else 'Generic PA'
    if m in ('TPU', 'TPE', 'TPC', 'TPI', 'PEBA'):
        n = 'Generic TPU for AMS' if 'ams' in w else 'Generic TPU'
    return DR.profil(n) if n else None


# ---------------------------------------------------------------- the two from the net -> one small file (a process of its own: 22 MB of JSON go through it)
def _hole(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=KOPF), timeout=60) as r:
        roh = r.read(60_000_000)
    return json.loads(gzip.GzipFile(fileobj=io.BytesIO(roh)).read(200_000_000) if roh[:2] == b'\x1f\x8b' else roh)


def _spanne(lo, hi, von, bis):
    try:
        a, b = sorted(round(float(x)) for x in (lo if lo is not None else hi, hi if hi is not None else lo))
    except (TypeError, ValueError):
        return None
    return [a, b] if von <= a and b <= bis and b - a <= 100 else None


def _kurz(name, marke):
    """a line's name without the maker's in front, since the maker is already chosen"""
    n = ' '.join(re.sub('[™®©]', '', str(name or '')).split())
    return (re.sub(r'^%s[ -]+' % re.escape(' '.join(re.sub('[™®©]', '', marke).split())), '', n, flags=re.I) or n)[:60]


def _hexe(x, viele, eins):
    l = [h for h in (('#' + str(c).lstrip('#')[:6]).upper() for c in (x.get(viele) or [])[:3]) if re.fullmatch('#[0-9A-F]{6}', h)]
    return l if len(l) > 1 else ('#' + str(x.get(eins) or '').lstrip('#')[:6]).upper()


def _ofd(d, _):
    """makers -> product lines -> colors. A maker's own brands (PolyLite, Panchroma: Polymaker) go to that maker, their name before the line's"""
    marken, nach_slug = {b['id']: b for b in d['brands']}, {b['slug']: b for b in d['brands']}
    farben, merkmale, linie, out, leer = {}, {}, {}, {}, {}
    for v in d['variants']:
        if _glatt(v['name']) not in ('default', 'unknown', 'custom', 'n/a', 'none', ''):
            farben.setdefault(v['filament_id'], []).append([str(v['name'])[:60], _hexe(v, 'color_hexes', 'color_hex')])
        linie[v['id']] = v['filament_id']
        for t, an in (v.get('traits') or {}).items():
            if an:
                merkmale.setdefault(v['filament_id'], {}).setdefault(t, []).append(1)
    for f in d['filaments']:
        b = marken.get(f['brand_id'])
        if not b:
            continue
        eltern, n, l = nach_slug.get(b.get('parent_brand') or ''), _kurz(f['name'], b['name']), farben.get(f['id']) or []
        if eltern and _glatt(b['name']) not in _glatt(n):
            n = b['name'] + ' ' + n
        hat = lambda t: len(merkmale.get(f['id'], {}).get(t, ())) * 2 > len(l) or bool((f.get('traits') or {}).get(t))          # (said of most of its colours)
        z = [k for k, ts in (('cf', ('contains_carbon_fiber',)), ('gf', ('contains_glass_fiber',)), ('silk', ('silk',)), ('matte', ('matte',)), ('hart', ('abrasive',))) if any(hat(t) for t in ts)]
        bs = (f.get('slicer_settings') or {}).get('bambustudio') or {}
        s = dict(n=n, m=str(f.get('material') or '').upper(), z=z, d=_spanne(f.get('min_print_temperature'), f.get('max_print_temperature'), 60, 450), b=_spanne(f.get('min_bed_temperature'), f.get('max_bed_temperature'), 1, 160),
                 r=f['density'] if isinstance(f.get('density'), (int, float)) and .5 < f['density'] < 9 else None, t=[f['dry_temperature'], f.get('dry_time')] if f.get('dry_temperature') else None, v=f.get('max_volumetric_speed'),
                 i=bs.get('id'), x=1 if f.get('discontinued') else None, f=l)
        e = out.setdefault(_schluessel((eltern or b)['name']), dict(n=(eltern or b)['name'], a=[], s=[]))
        if eltern and b['name'] not in e['a']:
            e['a'].append(b['name'])
        e['s'].append({k: v for k, v in s.items() if v not in (None, [], '')})
    if len(out) < 60 or sum(len(m['s']) for m in out.values()) < 800:
        raise ValueError('nur %d Hersteller' % len(out))
    nach_id = {f['id']: f for f in d['filaments']}
    for g in d['sizes']:          # (what SpoolmanDB does not know: 250 is what people type when they do not know, so it is left out)
        f = nach_id.get(linie.get(g.get('variant_id')))
        if f and g.get('diameter') == 1.75 and 60 <= (g.get('empty_spool_weight') or 0) <= 900 and g['empty_spool_weight'] != 250 and not g.get('spool_refill') and marken.get(f['brand_id']):
            b = marken[f['brand_id']]
            k = (str(f.get('material') or ''), g['filament_weight'], g['empty_spool_weight'], g.get('container_material') or '')
            m = leer.setdefault(_schluessel((nach_slug.get(b.get('parent_brand') or '') or b)['name']), {})
            m[k] = m.get(k, 0) + 1
    return dict(stand=str(d.get('version') or ''), hersteller=out, leer={h: [[k[0], '', k[1], k[2], k[3], n] for k, n in m.items()] for h, m in leer.items()})


def _spoolman(l, neu):
    """empty spools, and the makers the first database lacks (their lines: the material and how it shines)"""
    leer, mehr, da = {}, {}, (neu.get('ofd') or {}).get('hersteller') or {}
    for x in l:
        if x.get('diameter') != 1.75:
            continue
        h, matt = _schluessel(x['manufacturer']), {'matte': ' matt', 'glossy': ''}.get(x.get('finish') or '', '')
        if 40 <= (x.get('spool_weight') or 0) <= 1500:          # (0: a refill, it comes without a spool)
            leer.setdefault(h, {}).setdefault((x['material'] + matt, x['weight'], x['spool_weight'], x.get('spool_type') or ''), []).append(_worte(x['name']))
        if h not in da:
            e = mehr.setdefault(h, dict(n=x['manufacturer'], a=[], s={}))
            s = e['s'].setdefault(x['material'] + matt, dict(n=x['material'] + matt, m=_grund(_worte(x['material'])), r=x.get('density'), f=[]))
            for k, eins, von, bis in (('d', 'extruder_temp', 60, 450), ('b', 'bed_temp', 1, 160)):
                q = x.get(eins + '_range') or [x.get(eins)] * 2
                s.setdefault(k, _spanne(q[0], q[-1], von, bis))
            s['f'].append([str(x['name'])[:60], _hexe(x, 'color_hexes', 'color_hex')])
    if len(leer) < 30:
        raise ValueError('nur %d Hersteller' % len(leer))
    haeufig = lambda ns: ' '.join(sorted(w for w in set().union(*ns) if len(ns) > 2 and sum(w in n for n in ns) >= .6 * len(ns)))          # ("Silk Magic …", "Hyper Speed …": what the names of a group share)
    return dict(leer={h: [[k[0], haeufig(ns), k[1], k[2], k[3], len(ns)] for k, ns in g.items()] for h, g in leer.items()},
                hersteller={h: dict(e, s=[{k: v for k, v in s.items() if v not in (None, [], '')} for s in e['s'].values()]) for h, e in mehr.items()})


def laden(ziel):
    """both, each for itself: what fails keeps its last good copy"""
    ziel, neu, gut = Path(ziel), {}, 0
    try:
        neu = json.loads(ziel.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        pass
    neu = dict(neu if neu.get('fassung') == FASSUNG else {}, fassung=FASSUNG, quellen=['Open Filament Database, MIT, https://openfilamentdatabase.org', 'SpoolmanDB, MIT, https://github.com/Donkie/SpoolmanDB'])
    for teil, url, bau in (('ofd', OFD, _ofd), ('spoolman', SPOOLMAN, _spoolman)):
        try:
            neu[teil] = dict(bau(_hole(url), neu), t=round(time.time()))
            gut += 1
        except Exception as e:
            print('filamentdb %s: %s: %s' % (teil, type(e).__name__, str(e)[:200]), flush=True)
    if gut:
        ziel.parent.mkdir(parents=True, exist_ok=True)
        tmp = ziel.with_suffix('.tmp')
        tmp.write_text(json.dumps(neu, ensure_ascii=False, separators=(',', ':')), encoding='utf-8')
        os.replace(tmp, ziel)
        print('filamentdb: %d Hersteller, %d Leergewichte, %d kB' % (sum(len((neu.get(t) or {}).get('hersteller') or {}) for t in ('ofd', 'spoolman')), len((neu.get('spoolman') or {}).get('leer') or {}), ziel.stat().st_size // 1000), flush=True)
    return gut


def _anstossen(roh):
    """older than a week, or never fetched: once, in the background; what is there answers meanwhile"""
    jetzt = time.time()
    if all(jetzt - ((roh.get(t) or {}).get('t') or 0) < WOCHE for t in ('ofd', 'spoolman')) or jetzt - _merk['versuch'] < NOCHMAL:
        return
    _merk['versuch'] = jetzt

    def faden():
        try:
            r = subprocess.run([sys.executable, '-I', str(Path(__file__).resolve()), str(DATEI)], capture_output=True, text=True, timeout=600)
            print((r.stdout + r.stderr).strip()[-600:], flush=True)
        except (OSError, subprocess.SubprocessError) as e:
            print('filamentdb:', type(e).__name__, flush=True)
    threading.Thread(target=faden, daemon=True).start()


# ---------------------------------------------------------------- what the functions below read
def _bambu():
    k = DR.katalog()
    if _merk['bambu'] is not k:          # (another printer, or a newer Bambu Studio: what was laid over its profiles is laid anew)
        with _lock:
            _merk.update(bambu=k, m=None)
    return k


NAMEN = {'esun': 'eSUN', 'extrudr': 'Extrudr', 'dasfilament': 'das Filament', 'bambu': 'Bambu Lab', 'recreus': 'Recreus', 'addnorth': 'add:north'}          # (as they write themselves)
RUFNAMEN = {'bamboo': 'bambu', 'bamboolab': 'bambu', 'bambulab': 'bambu', 'bbl': 'bambu', 'prusa': 'prusament', 'prusaresearch': 'prusament', 'azure': 'azurefilm', 'polyterra': 'polymaker', 'amazon': 'amazonbasics'}
ZUERST = ('bambu', 'esun', 'sunlu', 'polymaker', 'prusament', 'extrudr', 'dasfilament', 'azurefilm', 'elegoo', 'creality', 'anycubic', '3djake', 'overture', 'geeetech', 'jayo', 'eryone', 'fiberlogy', 'spectrum', 'fillamentum')
REIHE = ('PLA', 'PETG', 'TPU', 'ABS', 'ASA', 'PCTG', 'PC')          # (the most commonly printed come first)
KEINER = {'', 'generic', 'generisch', 'noname', 'unbekannt', 'unbekannter', 'egal', 'weissnicht', 'keiner', 'keine'}


def _linie(s, marke, quelle):
    w = _worte(s['n']) | set(s.get('z') or ())
    m = s.get('m') or _grund(w)
    return dict(s, m=m, w=frozenset(w - {m.lower(), 'hart'} - _worte(marke)), s=_stoff(m, w), q=quelle)


def _aufbau(roh):
    """{maker: {n, a, s: [lines], leer}}: Bambu's own numbers and the two databases laid over each other. A line's colours: [name, hex, English name]"""
    B, marken = _bambu(), {}
    for name, p in B['profile'].items():
        if p['hersteller']:
            marken.setdefault(_schluessel(p['hersteller']), dict(n=p['hersteller'], a=[], s=[]))['s'].append(dict(n=p['sorte'], m=_grund(_worte(p['typ'])), i=p['id'], p=name, f=B['farben'].get(p['id']) or [], z=['support'] if p.get('stuetze') else [], q='Bambu Studio'))
    for i, p in B['andere'].items():
        if p['hersteller']:
            marken.setdefault(_schluessel(p['hersteller']), dict(n=p['hersteller'], a=[], s=[]))['s'].append(
                dict(n=p['sorte'], m=_grund(_worte(p['typ'])), i=i, r=p['dichte'], d=p['bereich'], f=B['farben'].get(i) or [], q='Bambu Studio'))
    out = {}
    for h, e in marken.items():
        out[h] = dict(e, s=[_linie(s, e['n'], s['q']) for s in e['s']])
    for teil, quelle in (('ofd', 'Open Filament Database'), ('spoolman', 'SpoolmanDB')):
        for h, e in ((roh.get(teil) or {}).get('hersteller') or {}).items():
            z = out.setdefault(h, dict(n=NAMEN.get(h, e['n']), a=[], s=[]))
            z['a'] = list(dict.fromkeys(z['a'] + e.get('a', []) + [e['n']]))
            if h == 'bambu':          # (of its own spools Bambu Studio knows more, and in German)
                continue
            for s in sorted(e['s'], key=lambda s: -len(s.get('f') or ())):
                s = _linie(s, e['n'], quelle)
                gleich = next((x for x in z['s'] if (s.get('i') and x.get('i') == s['i']) or (x['m'] == s['m'] and x['w'] - NEUTRAL == s['w'] - NEUTRAL)), None)
                if not gleich:
                    z['s'].append(s)
                    continue
                for k in ('d', 'b', 'r', 't', 'v'):
                    if s.get(k) and (k in ('d', 'b') and gleich['q'] == 'Bambu Studio' or not gleich.get(k)):          # (the maker's own temperatures; Bambu's stay for the slicer: _extra)
                        gleich[k] = s[k]
                if gleich['q'] == 'Bambu Studio':
                    gleich['q'] = quelle
                    if gleich['n'] == 'PolyTerra PLA':          # (what Panchroma Matte was called: an older spool still says so)
                        gleich['n'] = s['n'] + ' (PolyTerra)'
                da = {_glatt(f[0]) for f in gleich['f']}
                gleich['f'] = gleich['f'] + [f for f in s.get('f') or () if _glatt(f[0]) not in da]
    for h, e in out.items():
        e['leer'] = ((roh.get('spoolman') or {}).get('leer') or {}).get(h) or ((roh.get('ofd') or {}).get('leer') or {}).get(h) or []
        e['s'].sort(key=lambda s: (bool(s.get('x')), not s['s'], REIHE.index(s['m']) if s['m'] in REIHE else 99, s['m'], len(s['w'] - NEUTRAL), -len(s.get('f') or ())))
    ruf = {_schluessel(a): h for h, e in out.items() for a in e['a']}
    ruf.update({h: h for h in out})
    ruf.update({a: h for a, h in RUFNAMEN.items() if h in out})
    return dict(m=out, ruf=ruf)


def _db():
    _bambu()
    try:
        m = DATEI.stat().st_mtime
    except OSError:
        m = 0
    with _lock:
        if _merk['db'] is None or _merk['m'] != m:
            try:
                roh = json.loads(DATEI.read_text(encoding='utf-8')) if m else {}
            except (OSError, ValueError):
                roh = {}
            if roh.get('fassung') != FASSUNG:
                roh = {}
            _merk.update(db=_aufbau(roh), m=m, alter={t: dict(t=(roh.get(t) or {}).get('t')) for t in ('ofd', 'spoolman')})
        _anstossen(_merk['alter'])
        return _merk['db']


# ---------------------------------------------------------------- the choices
FARBWORT = dict(black='schwarz', white='weiß', grey='grau', gray='grau', silver='silber', red='rot', blue='blau', green='grün', yellow='gelb', orange='orange', purple='lila', violet='violett', pink='rosa', brown='braun', beige='beige',
                gold='gold', bronze='bronze', copper='kupfer', natural='natur', transparent='transparent', clear='klar', turquoise='türkis', cyan='cyan', magenta='magenta', cream='creme', ivory='elfenbein', anthracite='anthrazit', teal='petrol', lime='limette')
VORSILBE = dict(light='hell', dark='dunkel', neon='neon', olive='oliv', sky='himmel', navy='marine', royal='königs', grass='gras', wine='wein', mint='mint', lemon='zitronen', baby='baby', ice='eis',
                forest='wald', army='armee', avocado='avocado', pumpkin='kürbis', cobalt='kobalt', emerald='smaragd', sapphire='saphir', cherry='kirsch', rust='rost', steel='stahl')


def _deutsch(n):
    """"Dark Green" -> "Dunkelgrün"; a maker's own name ("Galaxy Black") stays as it stands on the spool"""
    w = _glatt(n).split()
    t = FARBWORT.get(w[0]) if len(w) == 1 else VORSILBE[w[0]] + FARBWORT[w[1]] if len(w) == 2 and w[0] in VORSILBE and w[1] in FARBWORT else None
    return t[:1].upper() + t[1:] if t else n


def _rgb(h):
    h = str((h or [''])[0] if isinstance(h, list) else h or '').lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4)) if re.fullmatch('[0-9a-fA-F]{6,8}', h) else None


def _fern(a, b):
    """how different two colours look, 0 to about 760"""
    a, b = _rgb(a), _rgb(b)
    if not a or not b:
        return 999
    r = (a[0] + b[0]) / 2
    return ((2 + r / 256) * (a[0] - b[0]) ** 2 + 4 * (a[1] - b[1]) ** 2 + (2 + (255 - r) / 256) * (a[2] - b[2]) ** 2) ** .5


def _ton(f):
    """black, greys, white, then round the colour wheel"""
    c = _rgb(f[1])
    if not c:
        return (2, 0, 0)
    hi, lo = max(c), min(c)
    if hi - lo < 26:
        return (0, sum(c), 0)
    i = c.index(hi)
    return (1, round(((c[(i + 1) % 3] - c[(i + 2) % 3]) / (hi - lo) + 2 * i) % 6, 1), -sum(c))


def _marke(text):
    """-> (key of the maker, how sure): also with a typing mistake or as the microphone heard it"""
    d, k = _db(), _schluessel(text)
    if k in KEINER:
        return '', 0
    if k in d['ruf']:
        return d['ruf'][k], 1
    nah = max(((SequenceMatcher(None, k, q).ratio(), h) for q, h in d['ruf'].items() if abs(len(q) - len(k)) < 4), default=(0, '')) if len(k) > 3 else (0, '')
    return (nah[1], .85) if nah[0] >= .8 else ('', 0)


def hersteller():
    """their names, the ones a German workshop knows first"""
    m = _db()['m']
    return [m[h]['n'] for h in ZUERST if h in m] + [e['n'] for h, e in sorted(m.items(), key=lambda x: _glatt(x[1]['n'])) if h not in ZUERST and e['s']]


def sorten(h):
    """the product lines of a maker: [{name, stoff, material, farben}]"""
    e = _db()['m'].get(_marke(h)[0])
    return [dict(name=s['n'], stoff=s['s'], material=s['m'], farben=len(s.get('f') or ())) for s in e['s']] if e else []


def farben(h, sorte):
    """[{name, hex, en}] of a line; hex is a list when it has several colours, 'klar' when it has none; en: what the label says, where the name here is German"""
    e = _db()['m'].get(_marke(h)[0])
    s = next((s for s in e['s'] if _glatt(s['n']) == _glatt(sorte)), None) if e else None
    return [dict(name=n, hex=f[1], **(dict(en=f[-1]) if len(f) > 2 else dict(en=f[0]) if n != f[0] else {})) for f in sorted((s or {}).get('f') or (), key=_ton) for n in [_deutsch(f[0])]]


# ---------------------------------------------------------------- finding
def _passt(s, q, farbe, vorliebe):
    """how well a line fits the words said: what both have counts for it, what only one has against it"""
    kennt, offen = q & (BESONDERS | vorliebe['worte']), not any(HAERTE.fullmatch(w) for w in s['w'])          # (a TPU line that does not say how hard it is may be the one)
    p = len(s['w'] & kennt) - sum(.1 if offen and HAERTE.fullmatch(w) else .9 if w in BESONDERS else .5 for w in kennt - s['w']) - sum(.05 if w in NEUTRAL else .6 if w in BESONDERS else .3 for w in s['w'] - q)
    if s.get('p') and s['p'] == vorliebe['profil']:
        p += .62          # (Bambu's PETG without any other word is the one the workshop has always sliced with)
    nah = min((_fern(farbe, f[1]) for f in s.get('f') or ()), default=999) if farbe else 999
    return p + (.12 if nah < 40 else .04 if nah < 90 else 0) - (.1 if s.get('x') else 0), nah


def _suche(h, material='', name='', farbe=''):
    """-> (maker's key, its written name, the line or None, how sure 0..1, base material, the user's words)"""
    key, sicher = _marke(h)
    if not key and _schluessel(h) in KEINER and name:          # (the maker may stand in the name; only the well-known ones: "Fusion" and "Nebula" are colours too)
        t = ' %s ' % re.sub('[^a-z0-9]+', ' ', _glatt(name).replace('das filament', 'dasfilament'))
        key = next((_db()['ruf'].get(r, '') for r in (*ZUERST, 'prusa', 'polyterra', 'polylite') if ' %s ' % r in t), '')
        sicher = .9 if key else 0
    e = _db()['m'].get(key)
    q = _worte(material) | (_worte(name) if name else set())
    m = _grund(_worte(material)) or _grund(q)
    if e:
        genau = next((s for s in e['s'] if name and _glatt(s['n']) == _glatt(name) and (not m or _grund(_worte(material)) in ('', s['m']) or s['s'] == material)), None)
        if genau:
            return key, e['n'], genau, round(.99 * sicher, 2), genau['m'], set(genau['w'])
        import werkstatt_x2d as X
        nah = [s for s in e['s'] if s['m'] == m or (m in ('PA', 'PA6', 'PA12', 'PA11') and s['m'].startswith('PA')) or (m in ('TPU', 'TPE') and s['s'] == 'TPU')] if m else []
        art = material if material in DR.filamente() and material not in ('PLA', 'PETG') else _stoff(m, q)          # (the chosen material stays; plain PLA may still be "PLA Silk gold" by its name)
        nah = [s for s in nah if s['s'] == art] or nah
        v = dict(worte={w for s in nah for w in s['w']} - NEUTRAL, profil=DR.filamente().get(art))
        rang = sorted(((*_passt(s, q - _worte(e['n']) - {m.lower()}, farbe, v), i, s) for i, s in enumerate(nah)), key=lambda x: (-x[0], x[2]))
        if rang:
            p, fern, _, s = rang[0]
            anders = [x for x in rang[1:] if p - x[0] < .22 and (x[3].get('d'), x[3].get('p')) != (s.get('d'), s.get('p'))]
            guete = (.65 if p > -.2 else .5) if anders else (.75 if s['w'] - q else .95) if p > -.2 else .7 if p > -.35 else .65 if p > -.75 else .5          # (.75: "eSUN PLA" is most likely PLA-Basic, but that is not stated)
            return key, e['n'], s, round(sicher * min(.99, guete + (.02 if fern < 40 else 0)), 2), m, q
    return key, e['n'] if e else ('' if _schluessel(h) in KEINER else ' '.join(str(h).split())), None, 0, m, q


# what lies in the filament and is coarser than a fine nozzle: Bambu's own filament with it says which sizes it goes through, whoever made this one
GEFUELLT = {'wood': 'Bambu PLA Wood', 'marble': 'Bambu PLA Marble', 'glitter': 'Bambu PLA Sparkle'}


def _groessen(profil, w):
    """the nozzle sizes (as text) this filament goes through"""
    P = _bambu()['profile']
    l = [P[n]['groessen'] for n in (profil, *(DR.profil(GEFUELLT[x]) for x in w if x in GEFUELLT)) if n in P]
    return [q for q in (l[0] if l else ['0.4']) if all(q in x for x in l)]


def _werte(s, m, w, stoff):
    """the numbers of a line; what the maker does not say comes from Bambu's profile for this kind of material"""
    import werkstatt_x2d as X
    B = _bambu()
    P, fremd = B['profile'], B['andere'].get((s or {}).get('i')) or {}
    eigen = P.get((s or {}).get('p')) or {}
    g = eigen or P.get(_generisch(m, w) or '') or fremd
    if not g:          # (PEEK, POM: Bambu has nothing for it here; what its maker says is still worth knowing)
        return dict(duese=s['d'], bett=s.get('b') or [0, 0], trocknen=None, trocknen_ofen=None, dichte=s.get('r'), gehaertet=False, ams='ja', rechts='gut', stuetze=False) if s and s.get('d') else {}
    wie = eigen or P.get(DR.filamente().get(stoff) or '') or g          # (Bambu says for its own spools what suits the right nozzle: the same material of another maker behaves alike)
    s = s or {}
    bett = [g['bett']['textur']] * 2 if eigen else s.get('b') or [(fremd or g)['bett']['textur']] * 2
    trocken = min([g['trocknen']] + ([s['t']] if not eigen and s.get('t') and s['t'][1] and s['t'][0] < g['trocknen'][0] else []), key=lambda t: t[0]) if g.get('trocknen') else None
    return dict(duese=eigen.get('bereich') or s.get('d') or fremd.get('bereich') or g['bereich'], bett=bett, trocknen=trocken, trocknen_ofen=g['trocknen_ht'] if trocken and not g['ams_reicht'] else None, dichte=s.get('r') or eigen.get('dichte') or (fremd or g)['dichte'],
                gehaertet=bool(g['gehaertet'] or fremd.get('gehaertet') or {'cf', 'gf'} & set(w) or 'hart' in (s.get('z') or ())), ams='trocken' if m in ('PVA', 'BVOH') else (eigen or fremd or g)['ams'], rechts=wie.get('rechts', 'gut'), stuetze=bool(g.get('stuetze')))


def _in_worten(w, profil=True):
    if not w:
        return []
    bis, z = lambda a, b: '%d' % a if a == b else '%d bis %d' % (a, b), lambda x: ('%g' % x).replace('.', ',')
    t = ['Düse %s °C' % bis(*w['duese'])] + (['Bett %s °C' % bis(*w['bett'])] if w['bett'][1] else [])
    if w['trocknen']:
        t.append('trocknen %s °C, %s h' % (z(w['trocknen'][0]), z(w['trocknen'][1])) if not w['trocknen_ofen'] else 'trocknen %s °C, %s h (im AMS %s °C, %s h)' % (*map(z, w['trocknen_ofen']), *map(z, w['trocknen'])))
    if w['dichte']:
        t.append('Dichte ' + z(round(w['dichte'], 2)))
    if w['gehaertet']:
        t.append('braucht gehärtete Düse')
    if w['ams'] != 'ja':
        t.append({'nein': 'nicht fürs AMS', 'trocken': 'nur trocken ins AMS'}.get(w['ams'], 'besser nicht ins AMS'))
    if w['rechts'] != 'gut' and DR.zwei():
        t.append('nur linke Düse' if w['rechts'] == 'nein' else 'besser linke Düse')
    return t + (['nur als Stütze'] if w['stuetze'] else []) + ([] if profil or not DR.da() else ['kein Profil für den ' + DR.kurz()])


def _extra(s, h, profil):
    """what differs from Bambu's Generic profile, as Bambu writes it: every value a list of strings, one per nozzle kind where the profile has six.
    The maker's temperatures win, but never outside what the profile allows; the bed moves at most 10 °C (an open database may be wrong)"""
    B = _bambu()
    g, fremd, x = B['profile'][profil], B['andere'].get((s or {}).get('i')) or {}, {}
    if h:
        x['filament_vendor'] = [' '.join(re.sub(r'[^\w .:+-]', ' ', h).split())[:40]]
    if not s:
        return x
    lo, hi = (s.get('d') or fremd.get('bereich') or g['bereich'])
    lo, hi = (max(min(t, g['bereich'][1]), g['bereich'][0]) for t in (lo, hi))
    je = lambda links, rechts: DR.je(profil, links, rechts)
    for k, name in (('duese', 'nozzle_temperature'), ('duese1', 'nozzle_temperature_initial_layer')):
        soll = [max(lo, min(hi, t)) for t in (fremd or g)[k]]
        if soll != g[k]:
            x[name] = je(*soll)
    for platte, name in (('textur', 'textured_plate_temp'), ('glatt', 'hot_plate_temp'), ('technik', 'eng_plate_temp'), ('super', 'supertack_plate_temp'), ('kalt', 'cool_plate_temp')):
        ist = g['bett'][platte]
        soll = fremd['bett'][platte] if fremd else max(ist - 10, min(ist + 10, max(s['b'][0], min(s['b'][1], ist)))) if s.get('b') and platte in ('textur', 'glatt', 'technik') else ist
        if ist and soll and soll != ist:          # (0: this plate does not suit the material, that stays)
            x[name] = x[name + '_initial_layer'] = ['%d' % soll]
    dichte, tempo = s.get('r') or fremd.get('dichte'), (fremd.get('tempo') or [s.get('v')])[0]
    if dichte and abs(dichte - g['dichte']) >= .005:
        x['filament_density'] = ['%g' % dichte]
    if tempo:          # (never faster than Bambu's own fastest spool of this material melts in this nozzle)
        soll = [min(tempo, max(p['tempo'][i] for p in B['profile'].values() if p['typ'] == g['typ'])) for i in (0, 1)]
        if soll != g['tempo']:
            x['filament_max_volumetric_speed'] = je(*soll)
    return x


def _ergebnis(h, material='', name='', farbe='', voll_g=1000):
    """-> (what finde says, what fuer_slicer says)"""
    import werkstatt_x2d as X
    key, marke, s, sicher, m, q = _suche(h, material, name, farbe)
    if sicher < .6:          # (several lines fit alike, or none: the usual numbers for the material are better than a guessed line)
        s, sicher = None, min(sicher, .5)
    B, w = _bambu(), set(s['w']) if s else {x for x in q if x in BESONDERS}
    stoff = s['s'] if s else material if material in DR.filamente() else _stoff(m, w)
    profil = (s or {}).get('p') or (_generisch(m, w) if key != 'bambu' else None if s else DR.filamente().get(stoff))          # (one of Bambu's own without a profile here: not made for this printer)
    werte = _werte(s, m, w, stoff)
    fern, ton = min(((_fern(farbe, f[1]), f[0]) for f in (s or {}).get('f') or ()), default=(999, '')) if farbe else (999, '')
    leer = _leer(key, (s or {}).get('n') or material or name, voll_g or 1000)
    eigen = s and (s.get('p') or s.get('d'))
    f = dict(hersteller=marke, sorte=s['n'] if s else '', stoff=stoff, material=m, farbe=farbe if _rgb(farbe) else '', farbname=_deutsch(ton) if fern < 4 else '', sicher=sicher, profil=profil, werte=werte, worte=_in_worten(werte, bool(profil)),
             quelle='' if not werte else s['q'] if eigen else 'Richtwerte für ' + (stoff.replace('Matte', 'matt') or m), leer_g=leer[0]['g'] if leer else None, leer_art=leer[0]['art'] if leer else '')
    links = DR.zwei() and bool(werte) and werte['rechts'] == 'nein'
    if not profil:
        return f, dict(profil=None, extra={}, links=links, groessen=[], grund='Für %s hat Bambu kein Profil für den %s.' % (f['sorte'] or m or 'dieses Filament', DR.kurz()))
    return f, dict(profil=profil, extra={} if key == 'bambu' else _extra(s, marke, profil), links=links, groessen=_groessen(profil, w | set(q)), grund='')


def finde(h, material='', name='', farbe='', voll_g=1000):
    """{hersteller, sorte, stoff, farbname, sicher (0 to 1), profil, werte, worte, quelle, leer_g, leer_art}. material: the user's kind of filament or the label's words"""
    return _ergebnis(h, material, name, farbe, voll_g)[0]


def eigenschaften(spule):
    """the same for a spool of the stock, short: what its row and its form show"""
    f = finde(spule.get('hersteller'), spule.get('stoff'), spule.get('sorte') or spule.get('name'), spule.get('farbe'), spule.get('voll_g'))
    return {k: f[k] for k in ('sorte', 'farbname', 'sicher', 'worte', 'quelle', 'leer_g', 'leer_art')}


def auswahl(h='', sorte='', stoff='', farbe='', name=''):
    """the form of a spool after every change: the choices that are left, and what the chosen one is like"""
    f = finde(h, stoff, sorte or name, farbe)
    m = _grund(_worte(stoff))
    return dict(hersteller=hersteller(), sorten=sorted(sorten(h), key=lambda s: (s['stoff'] != stoff, s['material'] != m)), farben=farben(h, f['sorte'] or sorte), leer=leergewichte(h, f['sorte'] or stoff)[:4], eigenschaften=f)


def ergaenze(werte):
    """what a new spool can be filled in with by itself: the maker as the user writes it, the line, the kind, the exact color. Only what is as good as certain; the rest stays as entered"""
    f, out = finde(werte.get('hersteller'), werte.get('stoff'), werte.get('sorte') or werte.get('name'), werte.get('farbe')), {}
    if f['sicher'] or _marke(werte.get('hersteller'))[0]:
        out['hersteller'] = f['hersteller']
    if f['sicher'] >= .8 and f['sorte']:
        out.update(sorte=f['sorte'], **(dict(stoff=f['stoff']) if f['stoff'] else {}))
        ton = _glatt(_deutsch(werte.get('farbname') or ''))          # (the label says it in English, the list may in German)
        g = next((q for s in _db()['m'][_marke(f['hersteller'])[0]]['s'] if s['n'] == f['sorte'] for q in s.get('f') or () if ton and ton in {_glatt(_deutsch(n)) for n in (q[0], *q[2:])}), None)
        if g:
            out.update(farbname=_deutsch(g[0]), **(dict(farbe=g[1].lower()) if _rgb(g[1]) and isinstance(g[1], str) else {}))
        elif f['farbname'] and not ton:
            out['farbname'] = f['farbname']
    return {k: v for k, v in out.items() if v and v != werte.get(k)}


# ---------------------------------------------------------------- slicer, printer, scales
def fuer_slicer(spule):
    """{profil, extra, links, groessen, grund}: Bambu's own profile when there is one for this spool, else its Generic one and what has to be set differently in it.
    links: only the left nozzle can print it; groessen: the nozzles it goes through; profil None: not on this printer, grund says it"""
    return _ergebnis(spule.get('hersteller'), spule.get('stoff'), spule.get('sorte') or spule.get('name'), spule.get('farbe'))[1]


def aus_drucker(nummer, farbe='', sub_brand='', art=''):
    """a spool as the printer reports it (tray_info_idx, tray_color, tray_sub_brands, tray_type) -> the fields of a spool, its profile and how sure"""
    B, c = _bambu(), str(farbe or '').lstrip('#')
    c = '#' + c[:6].lower() if _rgb(c) and c[6:8] != '00' else ''
    nummer = str(nummer or '').strip()
    name, p = next(((n, p) for n, p in B['profile'].items() if p['id'] == nummer), (None, None))
    p = p or B['andere'].get(nummer)
    if p:
        w = _worte(p['sorte']) | _worte(p['typ']) | ({'support'} if p.get('stuetze') else set())
        spule = dict(hersteller=p['hersteller'], sorte=p['sorte'] if p['hersteller'] else '', stoff=_stoff(_grund(_worte(p['typ'])), w), farbe=c)
        ton = next((_deutsch(q[0]) for q in B['farben'].get(nummer) or () if _fern(c, q[1]) < 4 or (q[1] == 'klar' and not c and farbe)), '')
        return dict(spule, farbname=ton, profil=name or fuer_slicer(spule)['profil'], sicher=1.0 if p['hersteller'] else .5)
    f = finde('', art or sub_brand, sub_brand or art, c)          # (a number of the user's own presets: only its words are left)
    return dict({k: f[k] for k in ('hersteller', 'sorte', 'stoff', 'farbname', 'profil')}, farbe=c, sicher=round(f['sicher'] * .8, 2))


ART = {'plastic': 'Kunststoff', 'cardboard': 'Karton', 'metal': 'Metall'}


def _leer(key, sorte='', voll_g=1000):
    """the empty spools of a maker, the likeliest first: [{g, art, voll_g}]"""
    q, l = _worte(sorte), {}
    m = _grund(q)
    for stoff, worte, voll, g, art, n in (_db()['m'].get(key) or {}).get('leer') or ():
        w = _worte(stoff) | set(worte.split())
        p = (2 if _grund(_worte(stoff)) == m else 0) + len(w & q - {m.lower()}) - .6 * len((w ^ q) & BESONDERS) - 3 * min(1, abs(voll - voll_g) / 500) + min(n, 60) / 100
        a = l.get(round(g))
        if not a or a[0] < p:
            l[round(g)] = (p, round(voll), ART.get(art) or (a[2] if a else ''))
        elif not a[2]:
            l[round(g)] = (*a[:2], ART.get(art, ''))
    return [dict(g=g, art=art, voll_g=voll) for g, (p, voll, art) in sorted(l.items(), key=lambda x: -x[1][0])]


def leergewichte(h, sorte='', voll_g=1000):
    """all that are known for this maker, the likeliest first: [{g, art: Karton | Kunststoff | '', voll_g}]"""
    return _leer(_marke(h)[0], sorte, voll_g or 1000)


def leergewicht(h, sorte='', voll_g=1000):
    """grams of the empty spool, or None: the one for this line and this size of spool"""
    l = leergewichte(h, sorte, voll_g)
    return l[0]['g'] if l else None


if __name__ == '__main__':
    sys.exit(0 if laden(sys.argv[1]) else 1)

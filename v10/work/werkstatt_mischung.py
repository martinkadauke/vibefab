"""vibeFab: how much resin, hardener and color a pour takes, from the gaps to fill plus 10% spare.

  harz(name='')               the resin that is used: the one in the stock that carries a mixing ratio (the one named, if several do), else one known by its name, else None (then only milliliters can be said)
  rechne(ml, farbe, ...)      {ml, mit, a, b, pigment, einheit, lagen, klein} for gaps of ml milliliters: with RESERVE on top, in what the scale shows, hardener reckoned from the rounded resin so that the ratio is exact
  kopf(r, h, farbe)           the same as the head of a hand step wants it (v10/vm/vibemill/extern.py checks the ratio once more)

A resin's own numbers stand with it in the stock (fields mischung, nach, dichte, topf_min, haerten_h, lage_mm): from its data sheet, never guessed. What is asked of the smallest amount: below KLEINST grams a tenth on the
scale is already more than the ratio forgives, so that much is mixed and the rest stays over."""
import json
import math
import re

RESERVE = .10          # (on top of what the gaps hold: what stays in the cup and in the syringe)
KLEINST = 8.0          # (g, resin and hardener together)
FARBE_TEIL, FARBE_HOECHSTENS = .03, .05          # (colour: a share of the mixture)
# resins whose data sheet was read, for a stock that only has their name
BEKANNT = ((re.compile(r'resin\s*20\b', re.I), dict(mischung='100:35', nach='gewicht', dichte=1.10, topf_min=120, haerten_h=36, lage_mm=20)),          # (cured after about 24 h at 23 °C, as its sheet says; before it is milled it gets half as much again)
           (re.compile(r'resin\s*50\b', re.I), dict(mischung='100:35', nach='gewicht', dichte=1.10, topf_min=120, haerten_h=48, lage_mm=50)))
FELDER = ('mischung', 'nach', 'dichte', 'topf_min', 'haerten_h', 'lage_mm')
KLEBT_H = 6          # (h) until a thin coat of it only sticks and draws no threads any more: a finger test decides, this is when it is worth a look
HART_H = 36          # (h) for a resin nothing is known of
FARBWORT = re.compile(r'schwarz|wei(?:ß|ss)|rot|blau|gr(?:ü|ue)n|gelb|gold|silber|orange|braun|grau|t(?:ü|ue)rkis|lila|violett|rosa|pink|kupfer|bronze|perlmutt', re.I)
GRUND = {'schwarz': 'Schwarz', 'weiß': 'Weiß', 'weiss': 'Weiß', 'grün': 'Grün', 'gruen': 'Grün', 'türkis': 'Türkis', 'tuerkis': 'Türkis'}


def verhaeltnis(text):
    m = re.fullmatch(r'\s*(\d+(?:[.,]\d+)?)\s*(?::|/|zu)\s*(\d+(?:[.,]\d+)?)\s*', str(text or ''))
    a, b = (float(q.replace(',', '.')) for q in m.groups()) if m else (0, 0)
    return (a, b) if a > 0 and b > 0 else None


def _daten(x):
    """a thing of the stock as a resin -> dict or None: what stands with it goes before what is known of its name"""
    n = '%s %s' % (x.get('name') or '', x.get('masse') or '')
    d = dict(next((w for r, w in BEKANNT if r.search(n)), {}))
    d.update({k: x[k] for k in FELDER if x.get(k) not in (None, '', 0)})
    return dict(d, name=str(x.get('name') or 'Epoxidharz'), id=x.get('id') or '') if verhaeltnis(d.get('mischung')) else None


def harz(name='', dinge=None):
    if dinge is None:
        import werkstatt_bestand as B
        dinge = B.liste('kleinteil')
    l = [d for x in dinge if x.get('unter') == 'kleber' and x.get('menge') != 0 and not x.get('kommt') for d in [_daten(x)] if d]
    w = str(name or '').lower()
    return next((d for d in l if d['name'].lower() in w or (w and w in d['name'].lower())), None) or (l[0] if l else _daten(dict(name=name)) if name else None)


def farbname(text):
    """The color a pour has, as one says it: 'Epoxidharz mit weißer Farbpaste' -> 'Weiß'; '' for clear"""
    m = FARBWORT.search(str(text or ''))
    return GRUND.get(m[0].lower(), m[0].capitalize()) if m else ''


def rechne(ml, farbe='', h=None, tief=0):
    """ml: what the gaps hold. h: harz(). tief: how deep the deepest of them is (mm)"""
    mit = float(ml) * (1 + RESERVE)
    out = dict(ml=round(float(ml), 1), mit=round(mit, 1), farbe=farbe, a=None, b=None, pigment=None, einheit='', klein=False, lagen=1)
    v = verhaeltnis((h or {}).get('mischung'))
    if not v:
        return out
    nach_ml = h.get('nach') == 'volumen'
    menge = mit if nach_ml else mit * float(h.get('dichte') or 1.1)
    out['klein'] = menge < KLEINST
    menge = max(menge, KLEINST)
    a = math.ceil(menge * v[0] / sum(v) * 10 - 1e-6)          # (in tenths, as the scale shows them; of the next few the one whose hardener comes out in tenths too)
    a = min(range(a, a + 21), key=lambda q: (round(abs(round(q * v[1] / v[0]) / (q * v[1] / v[0]) - 1), 3), q)) / 10
    b = round(a * v[1] / v[0], 1)
    lage = float(h.get('lage_mm') or 0)
    out.update(a=a, b=b, einheit='ml' if nach_ml else 'g', pigment=max(.1, round((a + b) * FARBE_TEIL, 1)) if farbe else None, lagen=max(1, math.ceil(tief / lage)) if lage and tief else 1)
    return out


def zahl(x):
    return ('%.1f' % x).rstrip('0').rstrip('.').replace('.', ',')


def satz(r, h=None):
    """'65,4 g Harz + 22,9 g Härter + 2,6 g Schwarz'"""
    if r.get('a') is None:
        return '%s ml' % zahl(r['mit'])
    return ' + '.join(q for q in ('%s %s Harz' % (zahl(r['a']), r['einheit']), '%s %s Härter' % (zahl(r['b']), r['einheit']), '%s g %s' % (zahl(r['pigment']), r['farbe']) if r.get('pigment') else '') if q)


def _toml(v):
    return json.dumps(v, ensure_ascii=False)


def kopf(r, h, wofuer=''):
    """lines of the head of a hand step: ratio and materials"""
    def stoff(name, rolle, menge, einheit, hinweis=''):
        return ['', '[[material]]', 'name = %s' % _toml(name), 'rolle = "%s"' % rolle, 'menge = %s' % ('%g' % menge), 'einheit = "%s"' % einheit, *(['hinweis = %s' % _toml(hinweis)] if hinweis else [])]
    if r.get('a') is None:
        return [], stoff(('Epoxidharz ' + r['farbe']).strip(), 'sonst', r['mit'], 'ml', 'fertig gemischt, nach der Angabe auf Deiner Flasche')
    vorn = ['mischung = "%s"' % ':'.join('%g' % q for q in verhaeltnis(h['mischung'])), 'mischung_nach = "%s"' % ('volumen' if r['einheit'] == 'ml' else 'gewicht'), *(['topfzeit_min = %d' % h['topf_min']] if h.get('topf_min') else [])]
    mehr = 'Mehr als nötig: Weniger als %d g lassen sich nicht genau abwiegen' % KLEINST if r['klein'] else 'Die Lücken fassen %s ml, dazu %d %% Spiel' % (zahl(r['ml']), round(RESERVE * 100))
    return vorn, stoff('%s, Harz (A)' % h['name'], 'harz', r['a'], r['einheit'], mehr) + stoff('%s, Härter (B)' % h['name'], 'haerter', r['b'], r['einheit']) + (
        stoff('Farbpaste ' + r['farbe'], 'pigment', r['pigment'], 'g', 'Von der Farbe höchstens %s g, sonst wird das Harz nicht hart' % zahl((r['a'] + r['b']) * FARBE_HOECHSTENS)) if r.get('pigment') else [])

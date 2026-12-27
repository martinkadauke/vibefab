"""vibeFab: what one change to a milling plan is, and what no change gets past. Used from three sides, so all of them mean the same: the page's sliders and the user's words
(werkstatt_cam.py), and the runner on the compute server (cam_lauf.py), which tries a repair out before it offers it. Standard library only, nothing is read or written here."""
import copy
import math

import cam_metall as MT

ARTEN = {'schruppen': 'Schruppen', 'ecken': 'Ecken', 'schlichten': 'Schlichten', 'waende': 'Wände', 'rundungen': 'Rundungen', 'kerben': 'Schräge Nuten', 'beschriften': 'Beschriften', 'fase': 'Kanten brechen', 'freischneiden': 'Freischneiden'}
RANG = {'schruppen': 0, 'ecken': 1, 'schlichten': 1, 'waende': 1, 'rundungen': 1, 'kerben': 1, 'beschriften': 2, 'fase': 3, 'freischneiden': 4}
ZIER = ('beschriften', 'fase')          # (they do not clear wood, they go over the finished part: with a pointed bit, or with the laser)
EINHEIT = dict(ap=('je Bahn', 'mm'), ae=('Bahnabstand', 'mm'), f=('Vorschub', 'mm/min'), aufmass=('Aufmaß', 'mm'), haut=('Haut', 'mm'), hoehe=('Höhe', 'mm'), tiefe=('Tiefe', 'mm'), breite=('Breite', 'mm'),
               rahmen=('Linie vom Rand', 'mm'))
SCHRIFTEN = {'schlicht': 'Schlicht', 'klassisch': 'Klassisch', 'schreibschrift': 'Geschwungen', 'linie': 'Dünn'}
WO = {'mitte': (.5, .5), 'vorn': (.5, 0), 'hinten': (.5, 1), 'links': (0, .5), 'rechts': (1, .5), 'vorn links': (0, 0), 'vorn rechts': (1, 0), 'hinten links': (0, 1), 'hinten rechts': (1, 1)}          # (as seen when looking at the board)
TEMPO = {'vorsichtig': .6, 'normal': .8, 'flott': 1.0}          # (of the catalogue's feed; more there is not)
SEITEN = ('+Z', '-Z', '+X', '-X', '+Y', '-Y')
MDF_MAX = 2.0          # (mm) no job goes deeper into the spoil board


def komma(x, n=2):
    return ('%.*f' % (n, x)).rstrip('0').rstrip('.').replace('.', ',') if n else '%d' % round(x)


def kurz(w):
    if w.get('typ') == 'kugel':
        return 'Kugel %s' % komma(w['d'], 1)
    return '%s° Spitze' % komma(w['winkel'], 0) + ' ' + komma(w['spitze'], 1) if w.get('typ', 'flach') != 'flach' else '%s × %s' % (komma(w['d'], 1), komma(w['l'], 0))


def rang(o):
    """the order nothing gets past. Letters burnt onto the raw board come before everything, since milling before lasering makes no sense; the runner knows
    whether they lie on it (zuerst)"""
    return -1 if o.get('zuerst') and o['art'] == 'beschriften' and o.get('wie') == 'laser' else RANG[o['art']]


def flach(wz):
    return {i: w for i, w in wz.items() if w.get('typ', 'flach') == 'flach'}


def zum(art, wz):
    """the bits a clearing step may take: slopes and roundings the ball, everything else a flat one"""
    return {i: w for i, w in wz.items() if w.get('typ') == {'rundungen': 'kugel', 'kerben': 'fase'}[art]} if art in ('rundungen', 'kerben') else flach(wz)


def tief(w):
    """how deep a pointed bit may go in: no deeper than its cone is high, and (W05) a millimetre less than its cutting edge is long; the 90° bit cuts with nearly all of its short one"""
    kegel = (w['d'] - w['spitze']) / 2 / math.tan(math.radians(w['winkel'] / 2))
    return round(min(kegel, w['l'] - (.1 if w['typ'] == 'fase' else 1.0)), 2)


def duenn(t):
    """a thin flat bit (Ø 1) of the catalogue without values for wood -> values worked out for it, or None. Makera's numbers for hardwood (3.175 mm wide: a tenth of a millimetre per turn and edge, a depth
    of a third of its width) brought down to its width, and the feed to a third of that again: such a bit breaks long before it is blunt"""
    if t.get('typ') != 'flach' or not .5 <= float(t.get('d') or 9) <= 1.6 or (t.get('schnitt') or {}).get('holz'):
        return None
    d = float(t['d'])
    return dict(n=10000, f=int(min(600, 300 * d * (t.get('schneiden') or 1))), fz=100, ap=round(.3 * d, 2), geschaetzt=True)


def stichel(wz, art):
    """the bits this step may take: letters any pointed one, edges only the 90° one"""
    return {i: w for i, w in wz.items() if w.get('typ', 'flach') not in ('flach', 'kugel') and (art != 'fase' or abs((w.get('winkel') or 0) - 90) < .1)}


# ---------------------------------------------------------------- a finding, in plain words (made by the runner, shown by the page)
class PlanFehler(Exception):
    """a sentence for the owner"""


def fund(stufe, text, orte=(), op='', wege=(), roh='', kenn='', extra=''):
    """stufe: stopp (it cannot be milled so) · warnung · hinweis · tipp. orte: the places it is about, [x, y, z] on the board. wege: what could help, [(words, edits)], the best first;
    abhilfen() tries them out, and only one that really helps becomes the button (tun). kenn: which finding this is, the same before and after a repair. extra: a button of the page's own ('lasertest')"""
    f = dict(stufe=stufe, text=text, op=op, orte=[[round(float(v or 0), 2) for v in o] for o in orte], kenn=kenn or text[:24])
    if wege:
        f['_wege'] = list(wege)
    if roh:
        f['roh'] = roh
    if extra:
        f['extra'] = extra
    return f


# ---------------------------------------------------------------- one change
def _zahl(e, k='zahl'):
    v = e.get(k)
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ValueError('Das ist keine Zahl.')
    return float(v)


def _prof(p):
    return (p.get('material') or {}).get('profil') or 'holz'


def _schritt(art, w, bis, prof='holz'):
    """a new step with vibemill's constants (for metal and plastic: cam_metall.START)"""
    g = MT.gruppe(prof)
    n = 1
    while 'n%d' % n in bis:
        n += 1
    if art == 'beschriften':          # (what is None the runner works out: how big, where, which way round; '' is the bit that suits the letters best)
        return dict(id='n%d' % n, art=art, name=ARTEN[art], an=True, wie='laser' if g == 'holz' else 'fraesen', text='', schrift='schlicht', hoehe=None, x=None, y=None, wo='mitte', drehung=None, werkzeug='', tempo='vorsichtig', tiefe=None, rahmen=0)
    if art == 'fase':
        return dict(id='n%d' % n, art=art, name=ARTEN[art], an=True, werkzeug='', tempo='vorsichtig', breite=1.0 if g == 'holz' else .4, kanten='aussen')
    s = dict(id='n%d' % n, art=art, name=ARTEN[art], werkzeug=w['id'], ap=w['ap'], ae=round(.4 * w['d'], 2), f=w['f'], fz=w['fz'], n=w['n'], an=True)
    s.update({'schruppen': dict(aufmass=.3), 'schlichten': dict(ae=.4, richtung='x'), 'rundungen': dict(ae=.4 if g in ('holz', 'kunststoff') else .3), 'kerben': dict(ap=round(.5 * w['ap'], 3)), 'waende': dict(ap=min(1.0, w['ap'])), 'freischneiden': dict(halten='haut', haut=.5, stege=None)}.get(art, {}))
    if g != 'holz':          # (a skin of metal does not press out with the thumb: tabs hold the part)
        s.update({'schruppen': dict(aufmass=MT.START[g]['aufmass']), 'schlichten': dict(ae=round(MT.START[g]['zeile'] * w['d'], 2)), 'freischneiden': dict(halten='stege', haut=MT.START[g]['haut'])}.get(art, {}))
    return s


def _zier(o, f, e, wz, prof='holz'):
    """one change of a step that writes or breaks edges -> the change in a few words"""
    t, name = str(e.get('text') or ''), o['name']
    if f == 'wie' and t != 'fraesen' and MT.gruppe(prof) != 'holz':
        raise ValueError('Lasern geht nur auf Holz. Hier wird die Schrift gefräst.')
    if f == 'werkzeug':
        if t and t not in stichel(wz, o['art']):
            raise ValueError('Diesen Fräser hast Du nicht im Bestand.' if t not in wz else 'Dafür braucht es einen spitzen Fräser.')
        o['werkzeug'] = t
        if t and o['art'] == 'beschriften':
            o['wie'] = 'fraesen'
        return '%s mit %s' % (name, kurz(wz[t])) if t else '%s: Fräser von selbst' % name
    if f == 'tempo':
        if t not in TEMPO:
            raise ValueError('Vorsichtig, normal oder flott.')
        o['tempo'] = t
        return '%s %s' % (name, t)
    if o['art'] == 'fase':
        if f == 'kanten':
            o['kanten'] = 'ueberall' if t == 'ueberall' else 'aussen'
            return 'Alle Kanten gebrochen' if t == 'ueberall' else 'Nur der Rand gebrochen'
        if f != 'breite':
            raise ValueError('Das lässt sich hier nicht einstellen.')
        o['breite'] = round(_zahl(e), 2)
        return '%s: Breite' % name
    if f == 'text':
        o['text'] = '\n'.join(' '.join(''.join(c for c in z if c.isprintable()).split()) for z in t.replace('\r', '\n').split('\n') if z.strip())[:120]
        return 'Schrift „%s“' % o['text'].replace('\n', ' ')[:40] if o['text'] else 'Schrift weg'
    if f == 'schrift':
        if t not in SCHRIFTEN:
            raise ValueError('Diese Schrift gibt es hier nicht.')
        o['schrift'] = t
        return 'Schrift: ' + SCHRIFTEN[t]
    if f == 'wie':
        o['wie'] = 'fraesen' if t == 'fraesen' else 'laser'
        return 'Schrift gefräst' if o['wie'] == 'fraesen' else 'Schrift gelasert'
    if f == 'wo':
        if t not in WO:
            raise ValueError('Diese Stelle kenne ich nicht.')
        o.update(wo=t, x=None, y=None)
        return 'Schrift ' + ('in der Mitte' if t == 'mitte' else t)
    if f == 'drehung':
        o['drehung'] = None if e.get('zahl') is None else int(round(_zahl(e) / 90.0)) * 90 % 360
        return 'Schrift gedreht'
    if f in ('hoehe', 'tiefe'):
        o[f] = None if not e.get('zahl') else round(_zahl(e), 1 if f == 'hoehe' else 2)          # (nothing: worked out again)
        return 'Schrift: ' + EINHEIT[f][0]
    if f == 'rahmen':
        o['rahmen'] = round(max(0.0, _zahl(e)), 1)
        return 'Linie am Rand' if o['rahmen'] else 'Ohne Linie am Rand'
    raise ValueError('Das lässt sich hier nicht einstellen.')


def wende(p, e, wz, alle=None):
    """changes the plan in place -> the change in a few words. e: {was, op, feld, zahl, text, x, y, vor, …}, the same for a slider, for what Claude made of the user's words and for a repair
    of the runner. wz: the bits with their values for this wood; alle: the same for every wood (only a change of the wood asks for it)"""
    if p.get('operationen') is None:
        p['operationen'] = []
    ops, was = p['operationen'], str(e.get('was') or '')
    o = next((x for x in ops if x['id'] == (p.get('_neu') if e.get('op') == 'neu' else e.get('op'))), None)          # ('neu': the step an edit before this one has made)
    cut = next((x for x in ops if x['art'] == 'freischneiden'), None)
    if was == 'wenden':          # (the side below is milled first, then the board is turned over its long edge. Its steps are kept when the user takes that back)
        p['wenden'] = bool(e.get('zahl', 1))
        return 'Unterseite wird mitgefräst' if p['wenden'] else 'Nur von oben gefräst'
    if p.get('von_unten') and was in ('halten', 'steg', 'steg_weg', 'lage', 'brett', 'seite', 'material', 'unterlage', 'auf'):
        raise ValueError('Das stellst Du bei der Oberseite ein, es gilt für beide.')
    if was in ('feld', 'an', 'weg', 'ort') and not o:
        raise ValueError('Diesen Schritt gibt es nicht mehr.')
    if was == 'ort':          # (the words moved with the finger, or by a repair)
        if o['art'] != 'beschriften':
            raise ValueError('Das lässt sich nicht verschieben.')
        o.update(x=round(_zahl(e, 'x'), 2), y=round(_zahl(e, 'y'), 2), wo='')
        if e.get('hoehe') and o.get('hoehe') is None:          # (moved with the finger they stay as big as they were; before that they are as big as fits)
            o['hoehe'] = round(_zahl(e, 'hoehe'), 1)
        return 'Schrift verschoben'
    if was == 'feld' and o['art'] in ZIER:
        return _zier(o, str(e.get('feld') or ''), e, wz, _prof(p))
    if was == 'feld':
        f, w = str(e.get('feld') or ''), wz.get(o['werkzeug'])
        wz = zum(o['art'], wz)
        if f == 'werkzeug':
            neu = wz.get(str(e.get('text') or ''))
            if not neu:
                raise ValueError('Diesen Fräser hast Du nicht im Bestand.')
            w = w or neu
            teil = {k: min(1.0, o[k] / w[k]) for k in ('ap', 'f', 'fz')}          # (careful stays careful with the new bit)
            o.update({k: round(neu[k] * teil[k], 2 if k == 'ap' else 0) for k in teil}, werkzeug=neu['id'], n=neu['n'])
            if o['art'] == 'waende':
                o['ap'] = min(1.0, o['ap'])
            if o['art'] not in ('schlichten', 'rundungen'):
                o['ae'] = round(o['ae'] / w['d'] * neu['d'], 2)
            return '%s mit %s' % (o['name'], kurz(neu))
        if f == 'tempo':
            if e.get('text') not in TEMPO:
                raise ValueError('Vorsichtig, normal oder flott.')
            if w:
                o.update(f=round(w['f'] * TEMPO[e['text']]), fz=round(w['fz'] * TEMPO[e['text']]))
            return '%s %s' % (o['name'], e['text'])
        if f == 'richtung':
            o['richtung'] = 'y' if str(e.get('text') or '').lower() == 'y' else 'x'
            return '%s: Zeilen %s' % (o['name'], 'nach hinten' if o['richtung'] == 'y' else 'nach rechts')
        if f not in EINHEIT or (f == 'aufmass' and o['art'] != 'schruppen') or (f == 'haut' and o['art'] != 'freischneiden'):
            raise ValueError('Das lässt sich hier nicht einstellen.')
        v = _zahl(e)
        if f == 'f' and w:
            o['fz'] = round(w['fz'] * min(1.0, v / w['f']))
        o[f] = round(v, 0 if f == 'f' else 2)
        return '%s: %s' % (o['name'], EINHEIT[f][0])
    if was == 'an':
        o['an'] = bool(e.get('zahl'))
        return '%s %s' % (o['name'], 'an' if o['an'] else 'aus')
    if was == 'weg':
        ops.remove(o)
        return '%s weg' % o['name']
    if was == 'neu':
        art = str(e.get('art') or e.get('feld') or '')
        if art not in ARTEN or (art == 'freischneiden' and (cut or p.get('von_unten'))):
            raise ValueError('Diesen Schritt gibt es nicht.' if art not in ARTEN else 'Freigeschnitten wird schon.' if cut else 'Ausgeschnitten wird das Teil von oben.')
        if art in ZIER:
            s = _schritt(art, None, {x['id'] for x in ops}, _prof(p))
            if art == 'beschriften' and e.get('text'):
                _zier(s, 'text', e, wz)
            if art == 'fase':
                s.update(breite=round(_zahl(e), 2) if e.get('zahl') and not (e['zahl'] == 1 and s['breite'] < 1) else s['breite'], kanten='ueberall' if p.get('von_unten') else 'aussen')          # (from below the outer edge is still in the board)
            ops.append(s)
            ops.sort(key=rang)
            p['_neu'] = s['id']
            return 'Schrift „%s“' % s['text'].replace('\n', ' ')[:40] if s.get('text') else '%s dazu' % s['name']
        wz = zum(art, wz)
        if not wz:
            raise ValueError('Dafür ist kein %s im Bestand.' % ('Kugelfräser' if art == 'rundungen' else 'Fasenfräser') if art in ('rundungen', 'kerben') else 'Dafür ist kein Fräser im Bestand.')
        wie = {'freischneiden': 'schruppen', 'schruppen': 'freischneiden'}.get(art, 'schlichten')          # (thick for thick work, thin for thin)
        w = wz.get(str(e.get('werkzeug') or e.get('text') or '')) or wz.get(next((x['werkzeug'] for x in ops if x['art'] == wie), '')) or min(wz.values(), key=lambda w: w['d'])
        s = _schritt(art, w, {x['id'] for x in ops}, _prof(p))
        p['_neu'] = s['id']
        fein = next((x for x in ops if x['art'] == 'schlichten'), None)
        vor = e.get('vor') or ''
        if not vor and fein and (art == 'waende' or (art == 'ecken' and w['d'] > (wz.get(fein['werkzeug']) or w)['d'] - .01)):          # (what is deep is cleared before the rows come; only
            vor = next(x['id'] for x in ops if x['art'] in ('schlichten', 'waende') and (art == 'ecken' or x is fein))                      # a thinner bit fetches the corners after them)
        i = next((i for i, x in enumerate(ops) if x['id'] == vor), None)
        ops.insert(i if i is not None else next((i for i, x in enumerate(ops) if rang(x) > RANG[art]), len(ops)), s)
        return '%s dazu mit %s' % (s['name'], kurz(w))
    if was == 'ordnung':
        soll = [str(x) for x in e.get('ops') or []]
        ops.sort(key=lambda x: soll.index(x['id']) if x['id'] in soll else 99)
        return 'Andere Reihenfolge'
    if was == 'halten':
        if not cut:
            raise ValueError('Es wird gerade nichts freigeschnitten.')
        cut['halten'] = 'stege' if e.get('text') == 'stege' else 'haut'
        cut['stege'] = None if cut['halten'] == 'stege' and not cut.get('stege') else cut.get('stege') if cut['halten'] == 'stege' else None
        return 'Stege halten das Teil' if cut['halten'] == 'stege' else 'Eine Haut hält das Teil'
    if was in ('steg', 'steg_weg'):
        if not cut:
            raise ValueError('Es wird gerade nichts freigeschnitten.')
        l, i = cut.get('stege') or [], int(_zahl(e, 'nr')) if e.get('nr') is not None else -1
        if was == 'steg_weg':
            if not 0 <= i < len(l):
                raise ValueError('Diesen Steg gibt es nicht mehr.')
            l.pop(i)
        else:
            da = 0 <= i < len(l)
            alt = l[i] if da else dict(l[-1] if l else dict(breite=6.0, hoehe=1.5))
            alt.update({k: round(_zahl(e, k), 2) for k in ('x', 'y', 'breite', 'hoehe') if e.get(k) is not None})
            if not da:
                l.append(alt)
            cut['halten'] = 'stege'          # (a tab the user asks for holds, also where a skin did before)
        cut['stege'] = l
        return 'Steg weg' if was == 'steg_weg' else 'Steg verschoben' if da else 'Steg dazu'
    if was == 'lage':
        g = p.setdefault('lage', {})
        for k in ('x', 'y', 'drehung'):
            if e.get(k) is not None:
                g[k] = round(_zahl(e, k), 2) % 360 if k == 'drehung' else max(0.0, round(_zahl(e, k), 2))
        if e.get('auto'):
            p['lage'] = {}
        return 'Teil gedreht' if e.get('drehung') is not None and e.get('dreht') else 'Teil neu gelegt' if e.get('auto') else 'Teil verschoben'
    if was == 'brett':
        if e.get('brett'):
            p['brett'] = e['brett']          # (looked up in the stock by aendern, never as the page sent it)
            p['lage'] = dict(drehung=(p.get('lage') or {}).get('drehung'))
            return 'Brett: ' + p['brett']['name']
        L, B, T = (round(_zahl(e, k), 2) for k in ('L', 'B', 'T'))
        if not (10 <= B <= 600 and 10 <= L <= 600 and 1 <= T <= 100):
            raise ValueError('Diese Maße passen nicht auf die Fräse.')
        p['brett'] = dict(id='', name='', L=max(L, B), B=min(L, B), T_min=T, T_max=T, fehlt=[], umriss=[])
        p['lage'] = dict(drehung=(p.get('lage') or {}).get('drehung'))
        return 'Brett %s × %s × %s mm' % (komma(max(L, B), 0), komma(min(L, B), 0), komma(T, 1))
    if was == 'seite':
        if e.get('text') not in SEITEN:
            raise ValueError('Diese Seite gibt es nicht.')
        p.update(seite=e['text'], lage={})
        for x in ops:          # (the words look for their place anew: another face lies on top now)
            if x['art'] == 'beschriften':
                x.update(x=None, y=None, drehung=None, wo=x.get('wo') or 'mitte')
        if cut:
            cut['stege'] = None if cut['halten'] == 'stege' else []
        return 'Andere Seite oben'
    if was == 'material':
        d = alle or dict(profile={}, fraeser={})
        if e.get('text') not in d['profile']:
            raise ValueError('Für dieses Material gibt es hier keine Werte.')
        alt, neu = wz, {w['id']: w for w in d['fraeser'][e['text']]}
        if MT.gruppe(e['text']) != MT.gruppe(_prof(p)):          # (another kind of material: other bits, other depths, held another way. Every step keeps its place and starts from what the new one takes)
            fest = flach(neu)
            if not fest:
                raise ValueError('Für %s ist kein Fräser im Bestand.' % MT.NAMEN.get(e['text'], 'Holz'))
            merk = p.setdefault('je_material', {})
            merk[MT.gruppe(_prof(p))] = dict(profil=_prof(p), ops=copy.deepcopy([x for x in ops if x['art'] not in ZIER]))
            davor = merk.pop(MT.gruppe(e['text']), None)
            for x in ops:
                if x['art'] in ZIER:
                    x.update(werkzeug='', **({'wie': 'laser' if MT.gruppe(e['text']) == 'holz' else 'fraesen'} if x['art'] == 'beschriften' else {}))
                    continue
                if davor:
                    x['weg'] = True
                    continue
                dick, hier = (alt.get(x['werkzeug']) or {}).get('d') or 3.175, zum(x['art'], neu)
                if not hier:          # (no ball for this material: the step goes)
                    x['weg'] = True
                    continue
                s = _schritt(x['art'], hier.get(x['werkzeug']) or min(hier.values(), key=lambda w: (abs(w['d'] - dick), -w['l'])), set(), e['text'])
                s.update(id=x['id'], name=x['name'], an=x.get('an', True))
                x.clear()
                x.update(s)
            ops[:] = (davor['ops'] if davor else []) + [x for x in ops if not x.get('weg')]          # (a kind of material it has had before: the steps as they were then)
            p['material']['profil'] = davor['profil'] if davor else e['text']
            if p['material']['profil'] == e['text']:
                return 'Jetzt für %s' % MT.NAMEN.get(e['text'], 'Holz')
            alt = {w['id']: w for w in d['fraeser'].get(davor['profil']) or []}
        for x in ops:          # (as careful as before, measured on the other wood's values)
            if x['art'] in ZIER:          # (their speed is a word)
                continue
            a, b = alt.get(x['werkzeug']), neu.get(x['werkzeug'])
            if a and b:
                x.update({k: round(b[k] * min(1.0, x[k] / a[k]), 2) for k in ('ap', 'f', 'fz')})
        p['material']['profil'] = e['text']
        return 'Hartes Tropenholz' if e['text'] == 'tropenholz' else MT.NAMEN.get(e['text'], 'Normales Holz')
    if was == 'auf':          # (looked up and reckoned by aendern: werkstatt_spannen.waehle)
        a = e.get('auf') or {}
        p['unterlage'] = 'bett' if a.get('platte') == 'bett' else 'platte'
        if a:
            p['auf'] = a
        else:
            p.pop('auf', None)
        return 'Opferstück: ' + (a.get('name') or 'wie im Entwurf') if a.get('platte') != 'bett' else 'Direkt auf dem Bett'
    if was == 'unterlage':
        p.pop('auf', None)
        p['unterlage'] = 'platte' if e.get('text') == 'platte' else 'bett'
        return 'Mit Opferplatte' if p['unterlage'] == 'platte' else 'Direkt auf dem Bett'
    raise ValueError('Das gibt es hier nicht.')


def grenzen(p, wz):
    """bends the plan into what may be; -> what had to be bent, in short sentences. The runner looks at the same limits once more, and vibemill's checker a third time"""
    sagt, ops, g = [], p.get('operationen') or [], MT.gruppe(_prof(p))
    p.pop('_neu', None)

    def klemme(o, k, von, bis, satz):
        v = min(max(float(o.get(k) or 0), von), bis)
        if abs(v - float(o.get(k) or 0)) > 1e-6:
            if float(o.get(k) or 0) > bis and satz:
                sagt.append(satz)
        o[k] = round(v, 2)
    fest = flach(wz)
    for o in ops:
        if o['art'] in ZIER:
            if o['werkzeug'] and o['werkzeug'] not in stichel(wz, o['art']):
                sagt.append('Den Fräser für %s gibt es nicht mehr. Jetzt sucht sich der Schritt selbst einen.' % o['name'])
                o['werkzeug'] = ''
            if o.get('tempo') not in TEMPO:
                o['tempo'] = 'vorsichtig'
            if o['art'] == 'fase':
                klemme(o, 'breite', .3, 2.0, 'Mehr als 2 mm bricht der Fasenfräser nicht.')
                continue
            for k, von, bis, satz in (('hoehe', 2.0, 120.0, 'Höher als 120 mm geht die Schrift nicht.'), ('tiefe', .1, 2.0, 'Tiefer als 2 mm geht die Spitze nicht.')):
                if o.get(k) is not None:
                    klemme(o, k, von, bis, satz)
            if o.get('rahmen'):
                klemme(o, 'rahmen', 3.0, 60.0, '')
            continue
        w = zum(o['art'], wz).get(o['werkzeug'])
        if not w and o['art'] in ('rundungen', 'kerben') and not zum(o['art'], wz):
            sagt.append('Für die Rundungen ist kein Kugelfräser mehr da.' if o['art'] == 'rundungen' else 'Für die schrägen Nuten ist kein Fasenfräser mehr da.')
            o['an'] = False
            continue
        if not w:
            ersatz = min(zum(o['art'], wz).values(), key=lambda q: (abs(q['d'] - (3.175 if o['art'] in ('schlichten', 'waende', 'ecken') else 6)), 'metall' in q['id']), default=None)
            if not ersatz:
                raise ValueError('Im Bestand ist kein Fräser mit Werten für Holz.' if g == 'holz' else 'Für %s ist kein Fräser im Bestand. Nimm einen, auf dessen Dose „for Metal“ steht.' % MT.NAMEN[g] if g != 'kunststoff' else 'Für Kunststoff ist kein Fräser im Bestand.')
            sagt.append('Den Fräser für %s gibt es nicht mehr. Jetzt: %s.' % (o['name'], kurz(ersatz)))
            o.update(werkzeug=ersatz['id'], ap=ersatz['ap'], f=ersatz['f'], fz=ersatz['fz'], ae=min(o['ae'], .5 * ersatz['d']))
            w = ersatz
        name = '%s: ' % o['name']
        klemme(o, 'ap', .02 if o['art'] == 'kerben' else .05, min(1.0, w['ap']) if o['art'] == 'waende' else w['ap'], name + 'Tiefer als %s mm je Bahn darf dieser Fräser nicht.' % komma(w['ap']))
        klemme(o, 'f', round(.3 * w['f']), w['f'], name + 'Schneller als %d mm/min darf dieser Fräser nicht.' % w['f'])
        klemme(o, 'fz', round(.3 * w['fz']), w['fz'], '')
        klemme(o, 'ae', .1 if o['art'] in ('schlichten', 'rundungen') else round(.1 * w['d'], 2), 1.0 if o['art'] == 'rundungen' else math.floor(5 * w['d']) / 10, name + 'Weiter als %s mm geht der Bahnabstand nicht, sonst bleiben Streifen.' % komma(math.floor(5 * w['d']) / 10, 1))
        o['n'] = w['n']          # (the checker wants the catalogue's speed, not less and not more)
        if o['art'] == 'schruppen':
            klemme(o, 'aufmass', 0.0, 1.0, name + 'Mehr als 1 mm Aufmaß schafft das Schlichten nicht.')
        if o['art'] == 'freischneiden':
            klemme(o, 'haut', *((.3, .8, name + 'Eine Haut über 0,8 mm lässt sich nicht herausdrücken.') if g == 'holz' else (.1, .5, name + 'Eine dickere Haut lässt sich nicht mit dem Messer durchtrennen.')))
            if o.get('halten') not in ('haut', 'stege'):
                o['halten'] = 'haut'
            T = (p.get('brett') or {}).get('T_min') or 20
            for s in o.get('stege') or []:
                klemme(s, 'breite', 3.0 if g == 'holz' else 2.0, 40.0, '')
                klemme(s, 'hoehe', .5 if g == 'holz' else .3, max(.5, min(10.0, T - .5)), '')
            if o['halten'] == 'stege' and o.get('stege') is not None and not o['stege']:
                o['halten'] = 'haut'
                sagt.append('Ohne Steg hält jetzt eine %s-mm-Haut das Teil.' % komma(o['haut']))
    vor = [o['id'] for o in ops if o['art'] not in ZIER]
    ops.sort(key=rang)          # (stable: the user's order stays wherever it is allowed)
    if vor != [o['id'] for o in ops if o['art'] not in ZIER]:
        sagt.append('Schruppen bleibt am Anfang, Freischneiden am Ende.')
    if ops and not any(o.get('an', True) for o in ops):
        raise ValueError('Ein Schritt muss anbleiben.')
    return list(dict.fromkeys(sagt))

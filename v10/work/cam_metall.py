"""vibeFab: aluminium, brass and plastic on the Carvera Air.
What is different from wood, in one place: which bits may go in (W19: only what is meant for metal), how deep and how fast, how the part is held, and how the bit goes in. Used from both sides, the server
(werkstatt_cam.py) and the runner (cam_lauf.py). Standard library only. (What a material's name says stands in werkstoff.py.)

The values are the maker's (wiki.makera.com/en/speeds-and-feeds), with two exceptions, both more careful or tried out here: a bit of 1 mm goes slower than the maker lets it (such thin bits break), and the 3.175 mm one takes .3 mm of aluminium at a time: it cleared a figure with .35, 25 hours long, on this very mill, and was good for more."""
import math
import re

GRUPPE = dict(holz='holz', tropenholz='holz', alu='alu', messing='messing', kunststoff='kunststoff')
NAMEN = dict(alu='Aluminium', messing='Messing, Kupfer', kunststoff='Kunststoff')
QUELLE = 'Makera, Werte für %s'
# {group: [(typ, up to this diameter, n, f, fz, ap)]}
SCHNITT = dict(
    alu=[('flach', 1.6, 12000, 300, 100, .1), ('flach', 2.4, 12000, 500, 200, .15), ('flach', 6, 12000, 500, 200, .2), ('v', 9, 12000, 500, 200, .2), ('fase', 9, 12000, 600, 200, .2), ('kugel', 9, 12000, 500, 200, .2)],
    messing=[('flach', 1.6, 12000, 200, 70, .05), ('flach', 6, 12000, 300, 100, .1), ('v', 9, 12000, 300, 100, .1), ('fase', 9, 12000, 500, 200, .1), ('kugel', 9, 12000, 500, 200, .1)],
    kunststoff=[('flach', 1.6, 10000, 500, 150, .3), ('flach', 2.4, 10000, 1000, 300, .5), ('flach', 9, 10000, 1000, 300, 1.0), ('v', 9, 12000, 1000, 500, 1.0), ('fase', 9, 12000, 1000, 500, 1.0), ('kugel', 9, 12000, 500, 200, 1.0)])
ERPROBT = {('spiral_o_metall_3175x12', 'alu'): dict(ap=.3, schael=dict(ap=1.75, ae=.5, f=750), quelle='erprobt an einer Figur aus Alu')}          # (schael: along an open side, deep and narrow, 17 hours of it)
# what a plan starts with. aufmass: left for the last lap · haut: a foil that is cut through with a knife · steg: (height, length) of a tab · zeile: how far rows lie apart, of the bit's width
START = dict(alu=dict(aufmass=.2, haut=.2, steg=(1.0, 3.0), zeile=.35), messing=dict(aufmass=.1, haut=.15, steg=(.8, 2.5), zeile=.35), kunststoff=dict(aufmass=.3, haut=.3, steg=(1.2, 4.0), zeile=.4))
STEIL = math.tan(math.radians(3))          # so steeply a bit goes into metal, along the lap that comes: never straight down


def gruppe(profil):
    return GRUPPE.get(profil or 'holz', 'holz')


def bit(t, prof):
    """a bit of the catalogue with its values for this material -> as rechnen.werkzeug_fuer gives the ones for wood, or None: not meant for it"""
    g, typ, d = gruppe(prof), t.get('typ'), float(t.get('d') or 0)
    fuer = t.get('fuer') or []
    if g == 'holz' or not (g in fuer or g == 'kunststoff' and 'holz' in fuer and 'metall' not in str(t.get('id'))):
        return None
    s = next((z for z in SCHNITT[g] if z[0] == typ and d <= z[1]), None)
    if not s:
        return None
    w = {k: t.get(k) or '' for k in ('id', 'name', 'typ', 'd', 'l', 'dose', 'etikett', 'erkennung')}
    if typ in ('v', 'fase'):
        w.update(winkel=float(t.get('winkel') or 90), spitze=float(t.get('spitze') or 0))
    b = t.get('bestand') or {}
    w.update(n=s[2], f=s[3], fz=s[4], ap=s[5], anzahl=b.get('anzahl') or 0, zustand=b.get('zustand', ''), schneiden=t.get('schneiden') or 1, schnitt_quelle=QUELLE % NAMEN[g])
    e = ERPROBT.get((t.get('id'), g))
    if e:
        w.update({k: v for k, v in e.items() if k != 'quelle'}, schnitt_quelle=e['quelle'])
    return w


def kugel_holz(vorrat, prof):
    """{id: ball bit} with the catalogue's values for wood (a relief ran with them), hard tropical wood slower, as vibemill does it for the flat ones"""
    out, hart = {}, prof == 'tropenholz'
    for t in vorrat:
        s = (t.get('schnitt') or {}).get('holz')
        if t.get('typ') == 'kugel' and s:
            b = t.get('bestand') or {}
            out[t['id']] = dict({k: t.get(k) or '' for k in ('id', 'name', 'typ', 'd', 'l', 'dose', 'etikett', 'erkennung')}, n=s['n'], f=round(s['f'] * (.8 if hart else 1)), fz=s['fz'], ap=round(s['ap'] * (.6 if hart else 1), 2), anzahl=b.get('anzahl') or 0, zustand=b.get('zustand', ''))
    return out


def alle(vorrat, prof):
    """{id: bit} of everything in the stock that may go into this material"""
    return {w['id']: w for t in vorrat for w in [bit(t, prof)] if w}


WORTE = ((r'\bBrettecke\b', 'Ecke vom Werkstück'), (r'\bBrettbreite\b', 'Breite vom Werkstück'), (r'\bBrettende\b', 'Ende vom Werkstück'), (r'\bBretts\b', 'Werkstücks'), (r'\bBretter\b', 'Werkstücke'), (r'\bBrett\b', 'Werkstück'),
         (r'\bHolz abtragen\b', 'Material abtragen'), (r'\bHolzes\b', 'Materials'), (r'\bHolz\b', 'Material'))


def worte(text, prof):
    """the app's sentences speak of wood and of a board. On metal and plastic it is the piece"""
    if gruppe(prof) == 'holz' or not isinstance(text, str):
        return text
    for a, b in WORTE:
        text = re.sub(a, b, text)
    return text

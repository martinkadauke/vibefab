"""vibeFab: how a bit of the mill is named to the user. One way, on every page, in every notice, on the phone: its number, what it is, and the color of its box. The user stands at the machine and finds it by that color, so a bit named without it is no help.

  fraeser(T, name, dose)   -> dict(T, art, name, lang, dose, farbe, wort, id): what a page needs to draw it (VibeFraeser in vibe-bausteine.js). The user's own name and color from the stock override vibemill's
  marke(w)                 the same inside a sentence: the page draws it there as one piece, worte(text) writes it out where there is only text (the phone's lock screen, read aloud)
  satz(text, bits)         a sentence of vibemill's: every "T2", with the bit's name and box behind it or without, becomes that piece. bits: {T: dict(name, dose)}, the order's own
A bit whose color nobody knows shows a grey ring, and the way to where it can be entered."""
import re

GRUEN = dict(zip(('grün', 'gelb', 'orange', 'blau', 'rot', 'schwarz'), ('grüne', 'gelbe', 'orange', 'blaue', 'rote', 'schwarze')))
SONDER = {0: ('probe', 'Probe', '#7a5cc2'), 8888: ('laser', 'Lasermodul', '#c8372d'), 9999: ('taster', '3D-Taster', '#12806c')}          # (the firmware's numbers for what is no bit)
AUF, ZU, TEIL = '\ue000', '\ue001', '\ue002'
IM_TEXT = re.compile(AUF + '([^' + ZU + ']*)' + ZU)


def dosenwort(dose):
    """'blau' -> 'blaue Dose' · own color '#8fd3ff' -> 'Farbe Hellblau'"""
    import werkstatt_fraese as F
    dose = {v: k for k, v in F.DOSE.items()}.get(str(dose or '').lower(), dose)          # (the user has picked the color of a can from the palette)
    if not dose:
        return ''
    if str(dose).startswith('#'):
        import werkstatt_archiv
        return 'Farbe ' + werkstatt_archiv.farbname(dose)
    return GRUEN.get(dose, dose + ('' if dose.endswith('e') else 'e')) + ' Dose'


def kurz(name):
    """'Spiral-O 3,175 × 25 (Nichtmetall)' -> up to the first bracket or comma, for a narrow line"""
    return re.split(r' \(|, ', str(name or ''))[0]


def _kennung(name):
    """the bit's entry in the user's stock, by vibemill's name for it"""
    import werkstatt_fraese as F
    n = re.sub(r'^Makera\s+', '', str(name or '')).casefold()
    return next((str(b.get('id')) for b in F._leise('/api/bits', 20, []) or [] if n and re.sub(r'^Makera\s+', '', str(b.get('name') or '')).casefold() == n), '')


def fraeser(T=None, name='', dose='', ident=''):
    import werkstatt_fraese as F
    try:
        T = int(T) if T is not None else None
    except (TypeError, ValueError):
        T = None
    if T in SONDER:
        return dict(T=T, art=SONDER[T][0], name=SONDER[T][1], lang=SONDER[T][1], dose='', farbe=SONDER[T][2], wort='', id='')
    roh = re.sub(r'^T\d+\s+(?=\S)', '', str(name or ''))
    x = F.mein(roh, dose, ident)
    n = x['name'] if x['name'] and not re.fullmatch(r'T\d+', x['name']) else ''
    return dict(T=T, art='fraeser', name=kurz(n), lang=n, dose=x['dose'], farbe=x['farbe'], wort=dosenwort(x['dose']), id=ident or _kennung(roh))


def bitte(w, nach=False):
    """what the user is asked to do with it, the same words on the page, in the strip and on the phone. nach: it is in already and has only been measured again"""
    wer = 'T%s' % w['T'] if w['art'] == 'fraeser' and w['T'] else w['name'] or 'Werkzeug'
    return wer + ' steckt schon, bestätige es' if nach else 'Setz %s ein' % (wer if re.fullmatch(r'T\d+', wer) else '%s %s' % ({'Probe': 'die', 'Lasermodul': 'das', 'Werkzeug': 'das'}.get(wer, 'den'), wer))          # (a request, never a telegram)


# ---------------------------------------------------------------- inside a sentence
def marke(w):
    return AUF + TEIL.join(str(x if x is not None else '') for x in (w['T'], w['name'], w['farbe'], w['wort'], w['id'], w['art'])) + ZU


def _wort(m):
    T, name, farbe, wort, _, art = (m[1].split(TEIL) + [''] * 6)[:6]
    return ', '.join(x for x in (' '.join(x for x in ('T' + T if T and art == 'fraeser' else '', name) if x), wort) if x)


def worte(text):
    """written out: 'T2 Kugelfräser 2-Schneider 3,175 × 10 für Metall, blaue Dose'"""
    return IM_TEXT.sub(_wort, str(text or '')) if AUF in str(text or '') else text


def schnitt(text, n):
    """the first n letters, and never half a bit"""
    t = str(text or '')[:n]
    return t[:t.rfind(AUF)].rstrip() if t.rfind(AUF) > t.rfind(ZU) else t


def _schlicht(w):
    return w.casefold().replace('×', 'x').replace('ä', 'ae').replace('ö', 'oe').replace('ü', 'ue').replace('ß', 'ss').strip('.,;:()[]')


DOSE = re.compile(r'\s*[,;(\[–-]*\s*(?:Makera,?\s*)?(?:aus der\s+)?(?:%s)(?:e|en|er)?\s+Dose[)\]]*(?:\s*[–-]\s*„“)?' % '|'.join(GRUEN), re.I)


def _ende(t, i, name):
    """where the words about this bit stop: vibemill writes its name behind the number, now and then shortened or without umlauts, and its box"""
    da, vor, erstes = [_schlicht(w) for w in re.split(r'\s+', name or '') if w], i, True
    for m in re.finditer(r'\s+(\S+)', t[i:]):
        if m.start() + i != vor:
            break
        w = _schlicht(m[1])
        if erstes and w == 'makera':
            pass
        elif w and w in da and (not erstes or re.match(r'[a-z]{4}|[a-z]+-', w)):
            da, erstes = da[da.index(w) + 1:], False
        else:
            break
        vor = m.end() + i
        if m[1][-1] in '.;:' or m[1][-1] == ',' and not da:
            vor -= 1
            break
    if erstes:
        vor = i
    d = DOSE.match(t[vor:])
    return vor + d.end() if d else vor


def satz(text, bits=None):
    t = str(text or '')
    if 'T' not in t:
        return text
    out, ab = [], 0
    for m in re.finditer(r'(?<![\w/-])T(\d{1,4})(?![\w-])', t):
        T = int(m[1])
        b = (bits or {}).get(T)
        if m.start() < ab or not b and T not in SONDER:
            continue
        w = fraeser(T, (b or {}).get('name'), (b or {}).get('dose'))
        out += [t[ab:m.start()], marke(w)]
        ab = _ende(t, m.end(), (b or {}).get('name'))
    return ''.join(out) + t[ab:] if out else t

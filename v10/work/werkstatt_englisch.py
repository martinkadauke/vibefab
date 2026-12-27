"""vibeFab in English, for what leaves the server by itself: push messages, spoken announcements, answers to other programs. The pages translate themselves (v10/page/en.js); both read the same dictionary, vibe-en.js:
{German text: English text}, {} for what was put in, {1} {2} … for where that goes.

  t(text)      in the language of the settings: English when that is chosen, else the text as it is"""
import json
import re
import threading
from pathlib import Path

DATEI = Path(__file__).resolve().parents[1] / 'page' / 'vibe-en.js'
WORT = re.compile(r'[A-Za-zÄÖÜäöüß]{3,}')
TRENN = re.compile(r'(\s·\s|\n+|(?<=[.!?])\s+(?=[A-ZÄÖÜ„\d])|\s[–|]\s|:\s|,\s|;\s)')
_lock, _m = threading.Lock(), {}


def woerterbuch():
    t = DATEI.read_text(encoding='utf-8')
    return json.loads(t[t.index('{', t.index('VIBE_EN =' if 'VIBE_EN =' in t else 'VIBE_EN')):t.rindex('}') + 1])          # (the line above it has a brace as well)


def _lade():
    with _lock:
        if not _m:
            d = woerterbuch()
            genau, luecken, zahl = {}, [], {}
            for de, en in d.items():
                if '{}' not in de:
                    genau[de] = en
                    continue
                w = set(WORT.findall(de.replace('{}', ' ')))
                for x in w:
                    zahl[x] = zahl.get(x, 0) + 1
                luecken.append((de, en, w))
            muster = {}
            for de, en, w in luecken:
                re_ = re.compile('([\\s\\S]*?)'.join(map(re.escape, de.split('{}'))) + r'\Z')
                muster.setdefault(min(w, key=lambda x: (zahl[x], -len(x)), default=''), []).append((len(de.replace('{}', '')), re_, en))
            _m.update(genau=genau, muster=muster)
    return _m


def _zahlen(s):
    return re.sub(r'(?<![\d,.])(\d+),(\d+)(?![\d,])', r'\1.\2', re.sub(r'(?<![\d.,])\d{1,3}(?:\.\d{3})+(?![\d.,])', lambda m: m[0].replace('.', ','), s))


SCHWACH = set('rechts links oben unten vorn hinten mitte von vom in im an am auf aus zu zum zur mit und oder bis um bei für der die das den dem des ein eine'.split())          # (as in en.js: a pattern of nothing else would only half translate a name)


MONAT = dict(Jan='Jan', Feb='Feb', Mär='Mar', März='March', Apr='Apr', Mai='May', Jun='Jun', Jul='Jul', Aug='Aug', Sep='Sep', Sept='Sep', Okt='Oct', Nov='Nov', Dez='Dec', Januar='January', Februar='February', April='April',
             Juni='June', Juli='July', August='August', September='September', Oktober='October', November='November', Dezember='December')


def _datum(s):
    return re.sub(r'(\d{1,2})\. (%s)(?![a-zä])\.?' % '|'.join(sorted(MONAT, key=len, reverse=True)), lambda m: m[1] + ' ' + MONAT[m[2]], s)


def _eins(s, tief):
    m = _lade()
    if s in m['genau']:
        return m['genau'][s]
    k = s[:1].lower() + s[1:]
    if k != s and k in m['genau']:
        e = m['genau'][k]
        return e[:1].upper() + e[1:]
    best = None
    for w in {*WORT.findall(s), ''}:
        for n, re_, en in m['muster'].get(w, ()):
            if n >= 3 and (best is None or n > best[0]):
                x = re_.match(s)
                if x and not (set(re.findall('[a-zäöüß]+', re_.pattern.replace('[\\s\\S]', '').replace('\\Z', '').lower())) <= SCHWACH and any(re.search('[A-Za-zÄÖÜäöüß]{3}', y or '') and uebersetze(y, tief + 1) == y for y in x.groups())):
                    best = (n, x, en)
    return re.sub(r'\{(\d+)\}', lambda q: uebersetze(best[1][int(q[1])] or '', tief + 1), best[2]) if best else None


def uebersetze(text, tief=0):
    text = str(text or '')
    if tief > 5 or not re.search('[A-Za-zÄÖÜäöüß]{2}', text):
        return _zahlen(text)
    text = _datum(text)
    vor, s, nach = re.match(r'(\s*)([\s\S]*?)(\s*)\Z', text).groups()
    e = _eins(re.sub(r'[ \t]+', ' ', s), tief)
    if e is None:
        m = re.fullmatch(r'([„“"(…]*)([\s\S]+?)([”“")…:,.!?]+)', s)
        x = _eins(m[2], tief) if m else None
        e = m[1].replace('„', '“') + x + (m[3].replace('“', '”') if '„' in m[1] else m[3]) if x is not None else None
    if e is None:
        l = TRENN.split(s)
        if len(l) > 1:
            o = list(l)
            for i in range(0, len(l), 2):
                o[i] = uebersetze(l[i], tief + 1)
                z = _lade()['genau'].get((l[i - 1] + l[i]).strip()) if i and o[i] == l[i] else None
                if z:
                    o[i - 1], o[i] = re.match(r'\s*', l[i - 1])[0], z
            e = ''.join(o) if o != l else None
    return _zahlen(text) if e is None else vor + _zahlen(e) + nach


def t(text):
    import werkstatt_einrichtung as E
    try:
        return uebersetze(text) if text and E.sprache() == 'en' else text
    except (OSError, ValueError) as e:
        print('englisch: %s' % type(e).__name__, flush=True)
        return text

"""vibeFab: is this print that file? The printer's log knows only the name under which something was sent, and between the server and the printer a name often changes a little: "geschenkbox-v2_1_box+katzenbild_PETG-2farbig-links_0.20mm"
was printed as "geschenkbox-v2_1_box+katzen_lila+schwarz_PETG-links_5h53", and the page said "Noch nicht gedruckt" of three things that had been printed.

  worte(name)               (its numbers and version, its words) without material, colour, nozzle, layer and hours
  verwandt(datei, druck)    0 … 1: how surely it is the same; under .6 it is not
  zuordnen(dateien, runs, namen)     {file name: [runs]} of the runs no file has by its own name; each goes to the one file it fits best, and to none when two fit alike
  ersetzt(dateien)          the files of which there is a newer version ("v1" beside "v2")"""
import re

FARBEN = set('schwarz weiss weiß grau rot gelb blau gold lila rosa pink braun beige silber gruen grün oliv orange violett türkis tuerkis transparent klar glas kupfer matt matte silk bunt hell dunkel natur creme sand anthrazit'.split())
NEBEN = set('links rechts ams glatt textur texturiert langsam schnell print plate platte platziert probe fertig neu final x2d a1 p1s'.split())
MATERIAL = re.compile(r'(?:pla|petg?|pctg|tpu|abs|asa|paht|pa|pc|pva|hips)\d*(?:cf|gf)?')
MASS = re.compile(r'\d+h\d*(?:min)?|\d+min|\d+m|\d+farbig|\d+duesen|\d+nozzle|(?:0|x)?\d+mm|cf|gf|gcode|3mf|stl')


def _kern(name):
    n = re.sub(r'(?:\.gcode)?(?:\.3mf)?$', '', str(name or '').rsplit('/', 1)[-1].casefold())
    n = re.sub(r'(?<![\w])0[.,]\d+(?:mm)?', ' ', re.sub(r'_0[.,]\d+(?:mm)?', ' ', n))          # (0.20mm, 0.4)
    return [w for w in re.split(r'[^0-9a-zäöüß]+', n) if w]


def worte(name):
    zahlen, w = [], []
    for t in _kern(name):
        if t in FARBEN or t in NEBEN or MATERIAL.fullmatch(t) or MASS.fullmatch(t):
            continue
        if re.fullmatch(r'v?\d+[a-z]?', t):
            zahlen.append(t.lstrip('0') or '0')
        elif len(t) > 1:
            w.append(t)
    return zahlen, w


def _passt(a, b):
    return a == b or min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a))


def verwandt(datei, druck):
    (za, a), (zb, b) = worte(datei), worte(druck)
    if za != zb or not a or not b:
        return 0.0
    kurz, lang = sorted((a, b), key=len)
    rest, treffer = list(lang), 0
    for w in kurz:
        q = next((x for x in rest if x == w), None) or next((x for x in rest if _passt(x, w)), None)
        if not q:
            return 0.0
        rest.remove(q)
        treffer += 1
    return treffer / len(lang)


def zuordnen(dateien, runs, namen, schlicht):
    """dateien: [(name, when it was written)]; runs: {key: [(begun, over, finished)]}; namen: {key: the name as it was sent}"""
    eigen, out = {schlicht(n) for n, _ in dateien}, {}
    for k, l in runs.items():
        if k in eigen or k not in namen:
            continue
        p = sorted(((verwandt(n, namen[k]), n, t) for n, t in dateien), reverse=True)
        if not p or p[0][0] < .6 or len(p) > 1 and p[1][0] == p[0][0]:
            continue
        neu = [r for r in l if r[0] > p[0][2] - 3600]          # (printed before the file was there: another one)
        if neu:
            out.setdefault(p[0][1], []).extend(neu)
    return {n: sorted(l) for n, l in out.items()}


def ersetzt(dateien):
    """dateien: [name] -> {name: the version that has taken its place ("V2")}"""
    def fassung(n):
        z, w = worte(n)
        v = [int(re.sub(r'\D', '', q)) for q in z if q[0] == 'v']
        return (tuple(q for q in z if q[0] != 'v'), tuple(w)), v[-1] if v else None
    best, out = {}, {}
    for n in dateien:
        k, v = fassung(n)
        if v is not None:
            best[k] = max(best.get(k, 0), v)
    for n in dateien:
        k, v = fassung(n)
        if v is not None and v < best[k]:
            out[n] = 'V%d' % best[k]
    return out

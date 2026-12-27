"""vibeFab: a photo or words, lasered by hand onto a thing that lies on the mill (page: vibe-handlaser.js).

vibemill computes, checks and hands in (its app/handlaser.py). The user's orders go on to it from here, once and unchanged; its answers and refusals come back in plain words. The raster is
made on the user's phone with vibemill's own maths. What is computed is a piece under "CNC-Aufträge" (its id begins with hand/) and from there on a job like any other.

The pictures are private. Nothing of them, no name and no word is kept, remembered or written down here, and they travel with no-store. Whoever works on this file never looks at
a real order: pictures are drawn and answers made up (vibe/test/handy/handlaser.mjs).

  stand(q)              every order, what a new one can start from, the laser tests; with id: one order; with material: the laser test of one material; with bretter: the boards in stock
  tat(was, d)           neu, speichern, name, rechnen, nur_fraesen, zeigen, test, test_merken, stueck_weg, weg
  stueck_zu(mappe)      the piece of stock a laser job is for (pick from the stock what is already there), for the job's page
  http(h, sub, q, roh)  /werkstatt/handlaser/…: the picture and its raster in (POST bild, raster), the picture and the burnt preview out (GET bild, vorschau)"""
import hashlib
import json
import os
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

import werkstatt_fraese as F
import werkstatt_fraesjob as J
import werkstatt_vibemill as V

# (what vibemill takes for an order; its name goes its own way: umbenennen)
FELDER = ('material', 'dicke', 'fertig', 'eck_r', 'rohling', 'rand', 'feinheit', 'halten', 'fraeser_wahl', 'helligkeit', 'ausschnitt', 'form', 'texte', 'ausfraesen', 'notiz')
MATERIAL = ('MDF', 'Sperrholz', 'Birke Multiplex', 'Fichte', 'Kiefer', 'Buche', 'Eiche', 'Leimholz', 'Kork', 'Leder', 'Alu eloxiert')
KEIN_HOLZ = re.compile('alu|messing|leder|kork|acryl|plexi|kunststoff|stein|glas|schiefer', re.I)
UNBENANNT = re.compile(r'Neuer Laserauftrag( \d+)?')          # (vibemill's name for one the user has given none)
KOPF = {'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'no-referrer', 'Content-Security-Policy': "default-src 'none'; sandbox"}
_marken = {}          # {order: [mark of the inputs it was computed from ('': changed since), when that was, vibemill's time of the result]}, as long as this server runs


# ---------------------------------------------------------------- vibemill's refusals in plain words, each with the field of the page it is about
MASS = {'Dicke': ('dicke', 'Dicke'), 'Fertigmaß Breite': ('fertig0', 'Teil, Breite'), 'Fertigmaß Höhe': ('fertig1', 'Teil, Höhe'), 'Rohling Breite': ('rohling0', 'Brett, Breite'),
        'Rohling Höhe': ('rohling1', 'Brett, Höhe'), 'Eckradius': ('eck_r', 'Ecken'), 'Bildrand': ('rand', 'Rand'), 'Feinheit': ('feinheit', 'Feinheit')}
WORTE = (
    (r'Material fehlt', 'Material wählen', 'material'),
    (r'Bildrand \S+: beim reinen Lasern mindestens (\S+) mm.*', 'Rand: mindestens {0} mm', 'rand'),
    (r'Bildrand \S+ lässt .*kein Bild übrig', 'Der Rand ist zu breit, es bleibt kein Platz fürs Bild', 'rand'),
    (r'Eckradius \S+ ist größer als die halbe Seite', 'Ecken: höchstens die halbe kürzere Seite', 'eck_r'),
    (r'Stege brauchen eine gerade Kante ab (\S+) mm.*', 'Stege brauchen eine gerade Kante ab {0} mm. Hier hält nur Klebeband.', 'halten'),
    (r'Rohling zu klein: .*mindestens (\S+) × (\S+)', 'Das Brett ist zu klein, mindestens {0} × {1} mm', 'rohling0'),
    (r'.* hat keine Schnittwerte für .*', 'Dieser Fräser kann das Material nicht ausschneiden', 'fraeser'),
    (r'Kein passender Fräser im Bestand \(nötig (\S+) mm.*', 'Zum Ausschneiden ist kein Fräser da, der das kann ({0} mm tief)', 'fraeser'),
    (r'Kein passender Fräser im Bestand.*', 'Zum Ausschneiden ist kein passender Fräser da', 'fraeser'),
    (r'Fräser .* ist nicht im Bestand', 'Dieser Fräser ist nicht da', 'fraeser'),
    (r'.* schneidet nur (\S+) mm tief, nötig sind (\S+)', 'Zu dick für diesen Fräser: Er schneidet {0} mm tief, nötig sind {1} mm', 'fraeser'),
    (r'Bildformat .* geht nicht|Dieses Bildformat.*', 'Dieses Bild geht nicht. Nimm ein JPG oder PNG.', 'bild'),
    (r'Bild größer als.*', 'Dieses Bild ist zu groß.', 'bild'),
    (r'Rechnet schon', 'Rechnet schon.', ''),
    (r'(?:Das )?Raster .*passt nicht .*', 'Die Maße haben sich inzwischen geändert. Rechne noch einmal.', ''),
    (r'(?:vibemill bereit: )?.*läuft gerade auf der Fräse.*', 'Der Auftrag läuft gerade auf der Fräse. Das geht erst danach.', ''),
    (r'(?:vibemill bereit: )?_bereit/.* gibt es schon.*', 'Es gibt schon einen CNC-Auftrag mit diesem Namen. Gib ihm einen anderen.', 'name'),
    (r'Dieser Auftrag fräst nicht aus', 'Hier wird nichts ausgeschnitten.', ''),
    (r'Felder: das erste sichtbare muss.*', 'Das erste Feld muss links vom dunkelsten liegen.', ''),
    (r'.*(?:Errno|Traceback|/auftraege/|\.pgm).*', 'Beim Rechnen ist etwas schiefgegangen. Versuch es noch einmal.', ''),
)


def _mm(x):
    try:
        return J._punkt(x, 3)
    except (TypeError, ValueError):
        return str(x)


def _wort(t, aus=True):
    """one of vibemill's problems -> (plain words, the field). aus: is the part cut out? If not, board and part are the same thing"""
    t = str(t or '').strip()
    m = re.fullmatch('(%s) (?:(fehlt)|\\S+ liegt nicht zwischen (\\S+) und (\\S+))' % '|'.join(MASS), t)
    if m:
        feld, name = MASS[m[1]]
        if not aus:
            feld, name = re.sub('^fertig', 'rohling', feld), name.split(', ')[-1]
        return ('%s fehlt' % name if m[2] else '%s: %s bis %s mm' % (name, _mm(m[3]), _mm(m[4]))), feld
    for muster, wort, feld in WORTE:
        m = re.fullmatch(muster, t, re.S)
        if m:
            return wort.format(*(_mm(x) for x in m.groups())), feld
    return J._satz(t), ''


def _woerter(l, aus=True):
    """several of them, each once, the first that names a field first"""
    out = {}
    for t in l or []:
        w, f = _wort(t, aus)
        out.setdefault(w, dict(text=w, feld=f))
    return list(out.values())


def _ruf(art, weg, daten=None, zeit=30, typ='application/json'):
    """vibemill's answer about the pictures: asked anew each time (F._hol and J._frisch keep what they hear, this does not), its no in plain words"""
    try:
        return V._call(art, '/api/hand' + weg, daten, typ, timeout=zeit, tries=2 if art == 'GET' else 1)
    except ValueError as e:
        if 'refused (404)' in str(e):
            raise LookupError('Diesen Laser-Auftrag gibt es nicht mehr.') from e
        raise ValueError(' '.join(dict.fromkeys(x if x[-1:] in '.!?' else x + '.' for x in (_wort(t)[0] for t in J._nein(e).split('; ')) if x)) or 'Der Fräsdienst lehnt ab.') from e
    except RuntimeError as e:
        raise RuntimeError('Der Fräsdienst antwortet nicht.') from e


def _id(x):
    if not re.fullmatch('[0-9a-f]{8}', str(x or '')):
        raise LookupError('Diesen Laser-Auftrag gibt es nicht mehr.')
    return str(x)


# ---------------------------------------------------------------- names
def _ordnername(titel, lang=36):
    """the folder vibemill makes of a name (its handlaser._name, 50 characters); the job that only cuts keeps 36 of them, so two names have to differ within those"""
    t = str(titel or '').translate(str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss'}))
    return re.sub('[^A-Za-z0-9]+', '_', t).strip('_')[:lang]


def _stuecke():
    """vibemill's pieces by id, as they were at most a minute ago; {} when it takes its time"""
    try:
        return {m.get('id'): m for m in J._schnell('/api/mappen', 45) or []}
    except (KeyError, RuntimeError, ValueError):
        return {}


def _eindeutig(titel, aid, auftraege):
    """a second order of the same name and vibemill refuses to hand it in: the later one gets a number"""
    titel = re.sub(r'\s+', ' ', str(titel or '')).strip()[:60]
    if len(_ordnername(titel)) < 2:
        titel = ('Laser ' + titel).strip()
    eigen = next((str(a.get('mappe') or '') for a in auftraege if a.get('id') == aid), '')
    belegt = {_ordnername(a.get('titel')).lower() for a in auftraege if a.get('id') != aid}
    belegt |= {re.sub('_nur_ausfraesen$', '', i[13:])[:36].lower() for i in _stuecke() if str(i).startswith('hand/_bereit/') and (not eigen or not i.startswith(eigen))}
    stamm, n = titel, 1
    while _ordnername(titel).lower() in belegt:
        n += 1
        titel = '%s %d' % (stamm[:30].rstrip(), n)
    return titel


def _heisst(d, m=None):
    """what the user reads: the user's own name for it; as long as none was given, what is on it"""
    e = d.get('eingaben') or {}
    t = (m or {}).get('titel') or e.get('titel') or ''
    if not UNBENANNT.fullmatch(t):
        return t
    wort = next((x for x in (re.sub(r'\s+', ' ', str(w.get('text') or '')).strip() for w in e.get('texte') or [] if isinstance(w, dict)) if x), '')
    return wort[:32].strip() or ('Foto auf %s' % e['material'] if d.get('bild') and e.get('material') else 'Neu')


# ---------------------------------------------------------------- one order as the page shows it
def _iso(s):
    t = F._datum(s)          # ('08.12.2026 15:25')
    return time.strftime('%Y-%m-%d %H:%M', time.localtime(t)) if t else ''


def _marke(e):          # (which piece of the stock it goes on changes nothing in what was computed)
    return hashlib.sha1(json.dumps({k: e.get(k) for k in FELDER if k != 'notiz'}, sort_keys=True).encode()).hexdigest()


def _veraltet(d, geaendert):
    """was something changed since it was computed? vibemill keeps the old result beside the new sizes, and its times know only minutes"""
    e, r, k = d.get('eingaben') or {}, d.get('ergebnis') or {}, d.get('kennlinie') or {}
    if r.get('kennlinie') and any(r['kennlinie'].get(x) != k.get(x) for x in ('f', 'feld_a', 'feld_b')):          # (a laser test since then)
        return True
    m, t = _marken.get(d.get('id')), F._datum(r.get('zeit'))
    if m and m[2] is None and t >= m[1] // 60 * 60:
        m[2] = r.get('zeit')
    if m and m[2] == r.get('zeit'):
        return m[0] != _marke(e)
    return F._datum(geaendert) > t


ZEILE = re.compile(r'(\d\d):(\d\d):(\d\d) (Stufen|G-Code|Prüfer: |Prüfer|Gegenprobe \d|Gegenprobe|3×|Vorschau|Mappe)')
GEGENPROBE = 12.5          # (vibemill builds in thirteen mistakes and lets its checker find each: that many times the check itself, nearly all of the time it takes)


def _lauf(l):
    """how far it is. vibemill only says which step it is at and when each began: the first two tell how long the rest will take -> {text, prozent, rest_s}"""
    if not l.get('laeuft'):
        return None
    s, t = str(l.get('schritt') or ''), {}
    for z in l.get('log') or []:
        m = ZEILE.match(str(z))
        if m:
            t.setdefault(m[4], int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]))
    j = time.localtime()
    seit = lambda k, bis=None: max(0, ((bis if bis is not None else j.tm_hour * 3600 + j.tm_min * 60 + j.tm_sec) - t[k]) % 86400) if k in t else 0
    text = 'Auftrag entsteht' if re.match('Vorschau|Mappe|Aufbau|BEREIT', s) else 'Wird geprüft' if re.match('Prüfer|Gegenprobe|3×', s) else 'Laserbahnen' if s.startswith('G-Code') else 'Fängt an'
    if 'Prüfer' not in t:
        return dict(text=text, prozent=min(6, 1 + seit('G-Code')), rest_s=None)
    g = max(.5, seit('G-Code', t['Prüfer']))
    p = max(.5, seit('Prüfer', t['Prüfer: '])) if 'Prüfer: ' in t else g
    ganz, um = 2 * g + (1 + GEGENPROBE) * p, seit('G-Code')
    grenze = 99 if re.match('3×|Vorschau|Mappe|Aufbau|BEREIT', s) else 93 if s.startswith('Gegenprobe') else 14
    return dict(text=text, prozent=round(max(6, min(grenze, 100 * um / ganz))), rest_s=max(1, round(ganz - um)) if 'Prüfer: ' in t and um < 3600 else None)


def _ergebnis(r, alt=False):
    if not r.get('zeit'):
        return None
    return dict(ok=bool(r.get('ok') and r.get('mappe')), alt=bool(alt), wann=J._wann(_iso(r['zeit'])), t=F._datum(r['zeit']), mappe=str(r.get('mappe') or ''), min=round(r['laser_min']) if isinstance(r.get('laser_min'), (int, float)) else None,
                fehler=[x['text'] for x in _woerter(r.get('fehler'))][:3])


def _dunkel(k, material):
    """how dark the laser burns this material: read off the user's own strip, or a value to start with"""
    if not k:
        return None
    eigen = not k.get('standard')
    name = 'Eigener Lasertest' if eigen else 'Startwert von Fichte' if 'Fichte' in str(k.get('name')) or not k.get('name') else 'Startwert für %s' % k['name']
    return dict(eigen=eigen, name=name, wann=J._wann(_iso(k.get('datum'))) if eigen else '', f=k.get('f'), a=k.get('feld_a'), b=k.get('feld_b'), warnung=bool(not eigen and material and KEIN_HOLZ.search(material)))


# ---------------------------------------------------------------- the piece of stock it goes on. vibemill's order has a line for notes: there it stands, with the number written on the piece
WERK = re.compile(r'^Werkstück: ([A-ZÄÖÜ][A-ZÄÖÜ0-9]*?\d+)\b.*$', re.M)
BETT, DICK = (280.0, 200.0), 60.0          # (what vibemill takes for a board: its ROHLING_MAX, DICKE_MAX)
STUECKE = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt' / 'laser_stuecke.json'          # ({job folder: number of the piece})
_schloss = threading.Lock()


def _brett(x):
    f = x.get('form') or {}
    rund = f.get('form') == 'rund'
    l, b, h = (f.get('d') if rund else f.get('l')) or 0, (f.get('d') if rund else f.get('b')) or 0, f.get('h') or 0
    return dict(id=x['id'], nr=x.get('nr') or '', name=x.get('name') or '', material=(x.get('material') or '')[:40], l=l, b=b, h=h, rund=rund, form=dict(form=f.get('form'), l=f.get('l'), b=f.get('b'), h=h, d=f.get('d'), umriss=f.get('umriss') or [], merkmale=f.get('merkmale') or []),
                farbe=x.get('farbe') or '', zu='zu groß' if l > BETT[0] or b > BETT[1] else 'zu dick' if h > DICK else 'zu klein' if min(l, b) < 20 else '')


def bretter():
    """the boards and discs in stock, the ones that fit on the mill first"""
    import werkstatt_bestand as B
    import werkstatt_werkstueck as WS
    out = [_brett(x) for x in B.liste('werkstueck') if not x.get('entwurf') and x.get('menge') != 0 and x.get('nr') and (x.get('form') or {}).get('form') in ('platte', 'rund') and WS.da(x['form'])]
    return sorted(out, key=lambda x: (bool(x['zu']), x['name'].lower()))


def _stueck(notiz):
    """-> the piece an order names; {nr, weg: True}: it is not in the stock any more; None: none"""
    m = WERK.search(str(notiz or ''))
    if not m:
        return None
    import werkstatt_bestand as B
    try:
        return _brett(B.finde(m[1]))
    except LookupError:
        return dict(nr=m[1], weg=True)


def _lies_stuecke():
    try:
        d = json.loads(STUECKE.read_text(encoding='utf-8'))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _merke_stueck(mappe, nr):
    with _schloss:
        d = _lies_stuecke()
        if d.get(mappe, '') == nr:
            return
        d.pop(mappe, None)
        if nr:
            d[mappe] = nr
        STUECKE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STUECKE.with_suffix('.tmp')
        tmp.write_text(json.dumps(dict(list(d.items())[-300:]), ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, STUECKE)


def stueck_zu(mappe):
    nr = _lies_stuecke().get(mappe) if str(mappe).startswith('hand/') else None
    return _stueck('Werkstück: ' + nr) if nr else None


def _auftrag(d, geaendert='', alle=None):
    e, r, rf, s, l = (d.get(k) or {} for k in ('eingaben', 'ergebnis', 'ergebnis_fraesen', 'schnitt', 'lauf'))
    aus, m = e.get('ausfraesen') is not False, (alle or {}).get(r.get('mappe'))
    lauf, stueck = _lauf(l), _stueck(e.get('notiz'))
    if stueck and not stueck.get('weg'):          # (lasered already: then it is no raw material any more)
        stueck['gelasert'] = any(j.get('gefraest') for j in (m or {}).get('jobs') or [])
    return dict(id=d.get('id'), stueck=stueck, name=_heisst(d, m), unbenannt=bool(UNBENANNT.fullmatch((m or {}).get('titel') or e.get('titel') or '')), notiz=WERK.sub('', str(e.get('notiz') or '')).strip(), e={k: e.get(k) for k in FELDER}, bild=bool(d.get('bild')),
                raster=d.get('raster'), lage=d.get('lage'), probleme=_woerter(d.get('probleme'), aus), dunkel=_dunkel(d.get('kennlinie'), e.get('material')), lauf=lauf,
                fraeser=dict(name=J._bit(s['fraeser']), dose=s.get('dose') or '', stege=s.get('stege') or 0) if s.get('fraeser') else None,
                ergebnis=_ergebnis(r, not lauf and _veraltet(d, geaendert)), fraesen=_ergebnis(rf) if aus else None)


def _lies(aid):
    """one order, with what its answer leaves out: when it was last changed, and the name given to its piece"""
    d, geaendert, alle = _ruf('GET', '/' + aid), '', {}
    if (d.get('ergebnis') or {}).get('zeit') and not (d.get('lauf') or {}).get('laeuft'):
        geaendert, alle = next((a.get('geaendert') or '' for a in _ruf('GET', '').get('auftraege') or [] if a.get('id') == aid), ''), _stuecke()
    return _auftrag(d, geaendert, alle)


# ---------------------------------------------------------------- all of them
def _wahl(d):
    """what the user can choose from: materials used before first, only bits that are there"""
    gehabt = [str(a.get('material') or '').strip() for a in d.get('auftraege') or []] + [str(k.get('material') or '').strip() for k in (d.get('kennlinien') or {}).values()]
    alle = {}
    for x in [*gehabt, *MATERIAL]:
        if x:
            alle.setdefault(x.lower(), x)
    return dict(material=list(alle.values()), feinheit=d.get('feinheiten') or [.1, .15, .2], streifen=d.get('teststreifen'),
                fraeser=[dict(id=f.get('id'), name=J._bit(f.get('name')), dose=f.get('dose') or '') for f in d.get('fraeser') or [] if f.get('da')])


def _streifen(material):
    """the piece with the test strip for this material, if there is one: when it was lasered last"""
    m = _stuecke().get('hand/_bereit/Lasertest_' + (_ordnername(material, 50) or 'Laser'))
    if not m:
        return None
    g = next((j.get('gefraest') for j in m.get('jobs') or [] if j.get('gefraest')), None) or {}
    return dict(mappe=m['id'], wann=J._wann(g['zeit']) if g.get('zeit') else '')


def _zeile(a, alle, genau):
    """one order in the list. genau: ask vibemill how it stands (the newest ones), else only what its list says"""
    out = dict(id=a.get('id'), name=(alle.get(a.get('mappe')) or {}).get('titel') or a.get('titel') or '', material=a.get('material') or '', t=F._datum(a.get('geaendert')), z='bereit' if a.get('ok') else 'offen', bild='vorschau' if a.get('ok') else 'bild', v=0)
    if not genau:
        return out
    x = _auftrag(_ruf('GET', '/' + a['id']), a.get('geaendert') or '', alle)
    r = x['ergebnis'] or {}
    z = 'rechnet' if x['lauf'] else 'neu' if r.get('ok') and r['alt'] else 'bereit' if r.get('ok') else 'fehler' if r and not r['alt'] else 'motiv' if not (x['bild'] or any(str(t.get('text') or '').strip() for t in x['e'].get('texte') or [])) else 'offen'
    return dict(out, name=x['name'], z=z, v=r.get('t') or 0, bild='vorschau' if r.get('ok') and not r['alt'] else 'bild' if x['bild'] else '')


def stand(q=None):
    if not V.VIBEMILL:
        raise LookupError('Hier ist keine Fräse eingerichtet.')
    eins = lambda k: ((q or {}).get(k) or [''])[0]
    if eins('material'):
        d = _ruf('GET', '')
        k = (d.get('kennlinien') or {}).get(re.sub(r'\s+', ' ', eins('material').strip()).lower())
        return dict(test=dict(material=eins('material')[:40], streifen=_streifen(eins('material')), dunkel=_dunkel(k, '') if k else None, wahl=_wahl(d)))
    if eins('bretter'):
        return dict(bretter=bretter())
    if eins('id'):
        out = dict(auftrag=_lies(_id(eins('id'))))
        return dict(out, wahl=_wahl(_ruf('GET', ''))) if eins('wahl') else out
    d, alle = _ruf('GET', ''), _stuecke()
    l = []
    for n, a in enumerate(d.get('auftraege') or []):
        try:
            l.append(_zeile(a, alle, n < 12))
        except LookupError:          # (deleted just now)
            continue
    return dict(laser=dict(auftraege=l, vorlagen=[dict(id=v.get('vorlage'), name='Neu' if UNBENANNT.fullmatch(str(v.get('titel'))) else v.get('titel') or 'Neu') for v in d.get('vorlagen') or []],
                           tests=[dict(material=k.get('material') or '', wann=J._wann(_iso(k.get('datum')))) for k in (d.get('kennlinien') or {}).values()]), wahl=_wahl(d))


# ---------------------------------------------------------------- the orders
def _sauber(e):
    """what the page sends of an order: only the known fields; vibemill checks each of them"""
    if not isinstance(e, dict):
        raise ValueError('Das gibt es hier nicht.')
    return {k: e[k] for k in FELDER if k in e}


def _bekannt(mid, neu=False):
    """vibemill remembers its list of pieces and does not notice the ones its own computing makes (up to half a minute it would say "gibt es nicht"). An order that changes something
    makes it read them anew: this one says "not in the archive", which is what a piece just computed is"""
    for versuch in range(3):
        if not neu and any(m.get('id') == mid and not m.get('archiviert') for m in J._frisch('/api/mappen', 0 if versuch else 45, 30) or []):
            return
        J._frag('POST', '/api/mappen/archiv', dict(id=mid, archiviert=False), 20)
        J._vergiss(mid)
        F._vergiss(*[w for w in list(F._merk) if w.startswith('/api/start?mappe=' + J.q(mid))])
        neu = False
    raise LookupError('Der CNC-Auftrag ist gleich da. Versuch es noch einmal.')


def umbenennen(aid, name):
    """the user gives it a name. Before it is computed the order itself gets it; afterwards only what the piece is called, because its folder keeps its name: a new one would leave the old
    piece behind, with its picture"""
    name = re.sub(r'\s+', ' ', str(name or '')).strip()[:60]
    if not name:
        raise ValueError('Gib ihm einen Namen.')
    d = _ruf('GET', '/' + aid)
    r, rf = d.get('ergebnis') or {}, d.get('ergebnis_fraesen') or {}
    if r.get('mappe') and r['mappe'] in _stuecke():
        J._frag('POST', '/api/mappen/name', dict(id=r['mappe'], titel=name), 20)
        if rf.get('mappe') and rf['mappe'] in _stuecke():
            J._frag('POST', '/api/mappen/name', dict(id=rf['mappe'], titel=name + ' – nur ausschneiden'), 20)
        J._vergiss(r['mappe'])
        J._frisch('/api/mappen', 0, 30)
    else:
        _ruf('POST', '/' + aid, dict(titel=_eindeutig(name, aid, _ruf('GET', '').get('auftraege') or [])))


def tat(was, d):
    if was == 'neu':
        a = _ruf('POST', '', dict(vorlage=str(d.get('vorlage') or 'frei')[:40]))
        aid, t = _id(a.get('id')), (a.get('eingaben') or {}).get('titel')
        eigen = _eindeutig(t, aid, _ruf('GET', '').get('auftraege') or [])
        return dict(auftrag=_auftrag(_ruf('POST', '/' + aid, dict(titel=eigen)) if eigen != t else a), wahl=_wahl(_ruf('GET', '')))
    if was == 'test':          # the strip with two ladders of 16 fields: a piece like any other
        a = _ruf('POST', '-test', dict(material=str(d.get('material') or '')[:40], dicke=J._zahl(d.get('dicke') or 3)), 120)
        J._vergiss(a.get('mappe'))
        _bekannt(a['mappe'])
        return dict(mappe=a['mappe'], min=max(1, round(a.get('minuten') or 1)))
    if was == 'test_merken':
        _ruf('POST', '-kennlinie', dict(material=str(d.get('material') or '')[:40], f=d.get('f'), feld_a=d.get('a'), feld_b=d.get('b')))
        return dict(ok=True)
    aid = _id(d.get('id'))
    if was == 'speichern':
        a = _ruf('POST', '/' + aid, _sauber(d.get('e')))
        _marken.setdefault(aid, ['', 0, (a.get('ergebnis') or {}).get('zeit')])          # (the page sends changes only: what was computed before this server started is old now)
        return dict(auftrag=_auftrag(a, '', _stuecke()))
    if was == 'name':
        umbenennen(aid, d.get('name'))
    elif was == 'rechnen':          # (its raster is there already: http)
        a = _ruf('GET', '/' + aid)
        e = a.get('eingaben') or {}
        t = _eindeutig(_heisst(a), aid, _ruf('GET', '').get('auftraege') or [])
        if t != e.get('titel') and not (a.get('ergebnis') or {}).get('mappe'):          # (no name yet: what is on it; a name somebody else has: with a number)
            _ruf('POST', '/' + aid, dict(titel=t))
        _ruf('POST', '/%s/rechnen' % aid)
        _marken[aid] = [_marke(e), time.time(), None]
        while len(_marken) > 200:
            _marken.pop(next(iter(_marken)))
    elif was == 'nur_fraesen':
        _ruf('POST', '/%s/nur-fraesen' % aid)
    elif was == 'zeigen':          # it is computed: now it is a piece under "CNC-Aufträge"
        a = _ruf('GET', '/' + aid)
        r = a.get('ergebnis_fraesen' if d.get('welche') == 'fraesen' else 'ergebnis') or {}
        if not r.get('ok') or not r.get('mappe'):
            raise ValueError('Erst rechnen, dann gibt es den CNC-Auftrag.')
        _bekannt(r['mappe'], d.get('neu') is True)
        _merke_stueck(r['mappe'], (WERK.search(str((a.get('eingaben') or {}).get('notiz') or '')) or ('', ''))[1])
        return dict(mappe=r['mappe'], auftrag=_lies(aid))
    elif was == 'stueck_weg':          # the board has become the thing that was lasered (it can be fetched back: werkstatt_bestand.zurueck)
        x = _stueck((_ruf('GET', '/' + aid).get('eingaben') or {}).get('notiz'))
        if x and not x.get('weg'):
            import werkstatt_bestand as B
            B.weg(x['id'])
    elif was == 'weg':
        a = _ruf('GET', '/' + aid)
        if (a.get('lauf') or {}).get('laeuft'):          # (its thread would write into a folder that is gone)
            raise ValueError('Rechnet gerade noch. Danach kannst Du ihn löschen.')
        rf = (a.get('ergebnis_fraesen') or {}).get('mappe')
        _ruf('DELETE', '/' + aid, None, 40)
        _marken.pop(aid, None)
        if rf:          # (vibemill deletes only the piece that lasers; the one that only cuts at least leaves the list)
            try:
                J._frag('POST', '/api/mappen/archiv', dict(id=rf, archiviert=True), 20)
            except (LookupError, RuntimeError, ValueError):
                pass
        F._vergiss('/api/mappen')
        return dict(ok=True)
    else:
        raise ValueError('Das gibt es hier nicht.')
    return dict(auftrag=_lies(aid))


# ---------------------------------------------------------------- the pictures: straight through
def _endung(b):
    if b[:3] == b'\xff\xd8\xff':
        return '.jpg'
    if b[:8] == b'\x89PNG\r\n\x1a\n':
        return '.png'
    if b[:4] == b'GIF8':
        return '.gif'
    if b[:4] == b'RIFF' and b[8:12] == b'WEBP':
        return '.webp'
    raise ValueError('Dieses Bild geht nicht. Nimm ein JPG oder PNG.')


KLEIN = ("import sys,io;from PIL import Image,ImageOps;i=ImageOps.exif_transpose(Image.open(io.BytesIO(sys.stdin.buffer.read()))).convert('RGBA');i.thumbnail((360,360));"
         "h=Image.new('RGBA',i.size,'white');h.alpha_composite(i);h.convert('RGB').save(sys.stdout.buffer,'JPEG',quality=82)")


def _klein(typ, b):
    """small for the list: made in passing, never written down (werkstatt_page._klein keeps its copies)"""
    try:
        r = subprocess.run([os.environ.get('BOARD_CAD_PYTHON') or 'python3', '-I', '-c', KLEIN], input=b, capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return typ, b
    return ('image/jpeg', r.stdout) if not r.returncode and r.stdout[:2] == b'\xff\xd8' else (typ, b)


def http(h, sub, q, roh=None):
    """roh: what the page sent (project_http has read it and checked its token); None: it asks"""
    eins = lambda k: (q.get(k) or [''])[0]
    try:
        aid = _id(eins('id'))
        if roh is None and sub in ('bild', 'vorschau'):
            typ, b = F._roh('/api/hand/%s/%s' % (aid, sub), 30)
            if not typ.startswith('image/'):
                raise LookupError('Davon gibt es kein Bild.')
            typ, b = _klein(typ, b) if eins('klein') else (typ, b)
            return h._send(200, b, typ, KOPF, cache='no-store')
        if roh is not None and sub == 'bild':
            ecke, name = uuid.uuid4().hex, 'bild' + _endung(roh)          # (never the name the phone gave it)
            _ruf('POST', '/%s/bild' % aid, b'--%s\r\nContent-Disposition: form-data; name="bild"; filename="%s"\r\nContent-Type: application/octet-stream\r\n\r\n%s\r\n--%s--\r\n' % (ecke.encode(), name.encode(), roh, ecke.encode()), 180, 'multipart/form-data; boundary=' + ecke)
            a = _ruf('POST', '/' + aid, {})          # (vibemill notes the time of a change only when an order is saved; what was computed before is old now)
            _marken[aid] = ['', 0, (a.get('ergebnis') or {}).get('zeit')]
            return h._send(200, dict(auftrag=_lies(aid)))
        if roh is not None and sub == 'raster':
            nx, ny = (int(eins(k)) if eins(k).isdigit() else 0 for k in ('nx', 'ny'))
            if not nx or not ny or nx * ny != len(roh):
                raise ValueError('Das Bild kam nicht ganz an. Rechne noch einmal.')
            _ruf('POST', '/%s/raster?nx=%d&ny=%d' % (aid, nx, ny), roh, 120, 'application/octet-stream')
            return h._send(200, dict(ok=True))
    except RuntimeError as e:
        return h._send(503, dict(error=str(e)))
    return h._send(404, dict(error='Das gibt es hier nicht.'))

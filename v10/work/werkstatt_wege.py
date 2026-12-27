"""🏭 which machine makes which part, worked out automatically.

vibeFab is meant to develop interdisciplinary projects and to understand by itself which parts become 3D-print G-code and which become a CNC NC file. Every component of the newest revision gets one way: 🖨 druck, 🪚 fraesen, ✨ laser, 🟩 platine,
🛒 kaufen, 🧰 hand. Read from what the design says (role, manufacturing.process, material), and where it says nothing from the material and
the shape. No model is asked: the page shows it at once, and the same rules check the way against the machine (does it fit, can it be cut
at all). Changing a way is a change of the design (inner corners, wall thickness, material), so it goes to the agent as a request.

  GET  fertigen            the groups with way, reason, size, warnings and what already exists (print file, vibemill job, bought, done)
  POST fertigen {haken, an}      a tick: bought, or made by hand (kept in wege.json of the project: werkstatt_ablage). A machine's parts are never ticked off by hand:
                                 stufe() says from the machines how far each one is and how often it was made
  POST fertigen/laden {dateien}  the one button: the plates that are ready onto the X2D (werkstatt_druckfertig.laden); without dateien all of them
  POST fertigen/nochmal          what did not work out by itself is tried again now (werkstatt_selbst)
  POST fertigen/fraesen {teile}  the parts' solids to vibemill, one after the other, in the background (werkstatt_vibemill send): it analyses the
                                 six sides; the page shows each one's step, its time and where it is computed"""
import json
import math
import os
import re
import threading
import time
from pathlib import Path
from urllib.parse import quote

import cad_history as cad
import print_beds
import project_rules
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_drucker as DR
import werkstoff as WS

WEGE = ('druck', 'fraesen', 'laser', 'platine', 'kaufen', 'hand')
CARVERA = (280, 195, 100)
PLATINE = (140, 95)
_groessen = {}          # {(mesh hash, frame): [x, y, z]}: read once per process
_lock = threading.Lock()

KUNSTSTOFF = r'\b(pla|petg|abs|asa|tpu|pa(?:6|11|12|66)?|pa\d*-?cf|petg-?cf|pla-?cf|nylon|filament|pc)\b|kunststoff'          # (what a printer makes parts of; everything else about materials: werkstoff.py)
MASSIV = ('holz', 'tropenholz', 'alu', 'messing')
PLATTE = r'\bfr-?4\b|platine|leiterplatte|\bpcb\b|lochraster'
_DRUCK = '|'.join(project_rules.PROCESSES[k][1] for k in ('fdm', 'resin'))


GROSS = 'Zu groß für die Fräse. Am Stück gehen etwa 255 × 170 mm'          # (what is cut free needs some 18 mm around it: the bit, the tabs, the edge of the board)


def _file(pid):
    return ABLAGE.projekt(pid, 'wege.json')


def _load(pid):
    try:
        return json.loads(_file(pid).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return dict(haken=[])


def _save(pid, d):
    _file(pid).parent.mkdir(parents=True, exist_ok=True)
    tmp = _file(pid).with_suffix('.tmp')
    tmp.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
    tmp.replace(_file(pid))


def groesse(db, doc, key, part):
    """the part's size in its own frame, largest first is not applied: [x, y, z] mm, or None"""
    if not part.get('mesh'):
        return None
    frame = None
    if part.get('tip'):
        try:
            frame = cad.resolve(doc['parts'], [key])[key]['frame']
        except Exception:          # (a broken placement: the size in assembly coordinates is still useful)
            frame = None
    merk = (part['mesh'], json.dumps(frame) if frame else '')
    if merk not in _groessen:
        try:
            _groessen[merk] = [round(x, 1) for x in print_beds.read_mesh(db, dict(mesh=part['mesh'], printFrame=frame))[2]]
        except Exception:
            _groessen[merk] = None
    return _groessen[merk]


def weg(part, mass=None):
    """(way, reason in the owner's words) of one component"""
    m = part.get('manufacturing') or {}
    prozess, material = str(m.get('process') or ''), str(m.get('material') or part.get('material') or '')
    name = str(part.get('name') or '')
    if project_rules.role(part) == 'bought':
        return 'kaufen', 'Kaufteil'
    hat = lambda muster, text: re.search(muster, text, re.I)
    if prozess:
        if hat(PLATTE, prozess):
            return 'platine', prozess
        if hat(_DRUCK, prozess) and not hat(r'gravur|laser', prozess):
            grund = str((m.get('print') or {}).get('reason') or '').strip()
            return 'druck', 'So liegt es beim Drucken: ' + grund if grund else 'Kunststoffteil, kommt aus dem Drucker'
        laser = hat(project_rules.PROCESSES['laser'][1], prozess)
        if laser and not hat(r'fr[äa]e?s|\bcnc\b|mill', prozess):          # ("Lasergravur (Carvera-Laser)": the machine's name alone does not make it milling)
            return 'laser', prozess
        if hat(project_rules.PROCESSES['cnc'][1], prozess):
            return 'fraesen', prozess
        if laser:
            return 'laser', prozess
        if hat(r'kaufteil|gekauft|\bbought\b|zukauf', prozess):
            return 'kaufen', prozess
        return 'hand', prozess
    # nothing said: the material and the shape decide
    if hat(PLATTE, material + ' ' + name):
        return 'platine', 'Leiterplatte'
    stoff, satz = WS.art(material, WS.gelernt())
    if hat(KUNSTSTOFF, material) and stoff not in MASSIV:
        return 'druck', '%s: kommt aus dem Drucker' % material
    if stoff == 'nein':
        return 'hand', satz
    if stoff:
        if mass:
            a = sorted(mass)
            if not m.get('lagen') and (a[2] > CARVERA[0] or a[1] > CARVERA[1]):
                return 'hand', '%s, aber zu groß für die Carvera' % material
            if a[0] <= 3 and stoff in ('holz', 'tropenholz'):
                return 'laser', 'Dünnes Holz: schneidet der Laser'
        return 'fraesen', '%s: fräst die Carvera' % material
    if WS.name(material):
        return 'hand', 'Unbekanntes Material: %s' % material
    if mass and DR.da() and all(x <= y for x, y in zip(sorted(mass), sorted(DR.nutzbar()))):
        return 'druck', 'Kein Material genannt: passt in den Drucker'
    return 'hand', 'Noch kein Weg festgelegt'


def pruefe(w, part, mass):
    """what speaks against this way on the available machines, in short sentences: [{stufe, text}]"""
    m = part.get('manufacturing') or {}
    material = str(m.get('material') or part.get('material') or '')
    import werkstatt_falle
    if w in ('fraesen', 'laser', 'hand') and werkstatt_falle.zwischenstand(part):
        return [dict(stufe='stopp', text=werkstatt_falle.ZWISCHEN_TEXT)]
    out = []
    sag = lambda stufe, text: out.append(dict(stufe=stufe, text=text))
    hat = lambda muster: re.search(muster, material, re.I)
    stoff, satz = WS.art(material, WS.gelernt())
    a = sorted(mass or [], reverse=True)
    if w == 'druck':
        if a and DR.da() and not all(x <= y for x, y in zip(sorted(mass), sorted(DR.nutzbar()))):
            sag('stopp', 'Zu groß für den %s (%s mm). Muss geteilt werden.' % (DR.kurz(), _mass(mass)))
        if stoff in MASSIV or stoff == 'nein' and not hat(KUNSTSTOFF):
            sag('stopp', 'Aus %s kann man nicht drucken.' % material)
        if not material:
            sag('hinweis', 'Kein Filament festgelegt.')
        if hat(r'\b(pa|pa6|nylon)') or hat(r'\bpa\d*-?cf'):
            sag('hinweis', 'Trockne das PA vorher.')
        if a and a[2] < 0.8:
            sag('hinweis', 'Nur %s mm dünn.' % _zahl(a[2]))
    elif w == 'fraesen':
        if a and not m.get('lagen') and (a[0] > CARVERA[0] or a[1] > CARVERA[1]):          # (several positions of one sheet: whether that reaches everything the planner says, cam_lagen)
            sag('stopp', 'Zu groß für die Carvera (%s mm, höchstens 280 × 195).' % _mass(mass) if a[1] > CARVERA[1] else 'Zu lang für eine Lage auf der Carvera (%s mm, höchstens 280). In %s Lagen geht es: Sag das im Chat.' % (_zahl(a[0]), {2: 'zwei', 3: 'drei'}.get(math.ceil((a[0] - 280) / 230) + 1, 'mehreren')))
        import werkstatt_koennen
        import werkstatt_rund
        if a and werkstatt_rund.gemeint(part) and werkstatt_koennen.zu_gross(a[1], a[0]):
            sag('hinweis', werkstatt_koennen.zu_gross(a[1], a[0]) + ' Teil es, oder lass es fertigen.')
        if stoff == 'nein':
            sag('stopp', satz)
        elif stoff in ('alu', 'messing'):
            if a and a[2] > 11 and not werkstatt_rund.gemeint(part):          # (all round it is reached from every side)
                sag('hinweis', 'Von oben kommen die Metallfräser nur 11 mm tief. ' + ('Mit der 4. Achse kommen sie von allen Seiten heran.' if a[1] <= 50 else 'Teil es, oder lass es fertigen.'))
        elif hat(KUNSTSTOFF):
            sag('hinweis', '%s gehört eher in den Drucker.' % material)
    elif w == 'laser':
        if a and a[2] > 5 and not re.search('gravur|engrav', str(m.get('process') or ''), re.I):
            sag('hinweis', '%s mm sind zu dick zum Schneiden, nur Gravur.' % _zahl(a[2]))
    elif w == 'platine':
        if a and (a[0] > PLATINE[0] or a[1] > PLATINE[1]):
            sag('hinweis', 'Zu groß zum Selberfräsen: bestellen.')
    elif w == 'hand' and not m.get('process'):
        sag('hinweis', 'Noch kein Weg festgelegt.')
    return out


def urteil(db, pid, rid, doc, key):
    """(way, reason, size, what speaks against it) of one component. The single answer there is: the page shows it, and the project's agent gets the same before it says anything (werkstatt_fertigbar)"""
    q = doc['parts'][key]
    mass = groesse(db, doc, key, q) if project_rules.role(q) != 'bought' else None
    w, grund = weg(q, mass)
    dagegen = pruefe(w, q, mass)
    if w == 'fraesen' and (q.get('manufacturing') or {}).get('lagen'):
        import werkstatt_umfeld
        f = (werkstatt_umfeld.umfeld(db, pid, rid, doc, key).get('lagen') or {}).get('fehler')
        if f:
            dagegen.append(dict(stufe='stopp', text=f))
    return w, grund, mass, dagegen


def _zahl(x):
    return ('%.1f' % x).rstrip('0').rstrip('.').replace('.', ',')


def _mass(mass):
    return ' × '.join(_zahl(x) for x in mass or [])


# ---------------------------------------------------------------- parts on their way to the mill planner
_geben = {}          # {(project, part): {start, seit, schritt, id, fehler}} in this process
_reihe = threading.Lock()
SCHRITT = {'wartet': 'Wartet', 'form': 'Form wird vorbereitet', 'schicken': 'Wird übergeben', 'ansehen': 'Wird von allen Seiten angesehen'}


def _dauer(neu=None):
    """how long a look usually takes (s): the middle of the last ten"""
    f = ABLAGE.werkstatt('ansehen.json')
    try:
        l = json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        l = []
    if neu:
        l = (l + [round(neu)])[-10:]
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(l), encoding='utf-8')
    return sorted(l)[len(l) // 2] if l else 60


def geben(pid, keys):
    import werkstatt_vibemill as V
    for k in keys:
        _geben[(pid, k)] = dict(start=time.time(), seit=time.time(), schritt='wartet', id='', fehler='')

    def lauf():
        for k in keys:
            x = _geben[(pid, k)]
            with _reihe:          # (one look at a time: vibemill and the server have other work too)
                t = x['start'] = time.time()
                try:
                    V.act(pid, dict(send=dict(component=k)), lambda s, i: x.update(schritt=s, id=i, seit=time.time()))
                    _dauer(time.time() - t)
                    _geben.pop((pid, k), None)
                except Exception as e:          # (the page shows it at the part, with a second try)
                    print('fertigen/fraesen %s: %s: %s' % (k, type(e).__name__, str(e)[:300]), flush=True)
                    x['fehler'] = str(e)[:240] or type(e).__name__
    threading.Thread(target=lauf, daemon=True).start()


def _lauf(pid, ids):
    x = next((_geben[(pid, k)] for k in ids if (pid, k) in _geben), None)
    if not x:
        return None
    if x['fehler']:
        return dict(fehler=x['fehler'])
    seit, etwa = time.time() - x['start'], _dauer()
    return dict(schritt=SCHRITT[x['schritt']], seit=round(seit), etwa=etwa, anteil=0 if x['schritt'] == 'wartet' else round(min(.95, max(.04, seit / etwa)), 2), wo='' if x['schritt'] == 'wartet' else 'Server')


def _optional(name, was, *a):
    """what another module knows, when it is there: the printer's queue, the print archive, the mill's jobs"""
    try:
        m = __import__(name)
        return getattr(m, was)(*a) or {}
    except ImportError:
        return {}
    except Exception as e:
        print('fertigen %s.%s: %s: %s' % (name, was, type(e).__name__, str(e)[:200]), flush=True)
        return {}


def stufen(pid, gruppen):
    """how far each machine part is, said by the machines: {stufe, zahl, text...}. Stages: offen, rechnet, bereit (computed and checked), geladen, laeuft, gemacht"""
    teile = [g for g in gruppen if g['weg'] in ('druck', 'fraesen', 'laser')]
    dateien = sorted({g['druck']['datei'] for g in teile if g.get('druck')})
    x2d = _optional('werkstatt_x2d_netz', 'datei_stand', dateien) if dateien else {}
    zahl = _optional('werkstatt_archiv', 'gedruckt', pid, [dict(id=k, name=g['name'], gruppe=g['key']) for g in teile if g['weg'] == 'druck' for k in g['ids']])
    mill = [g['vibemill']['mappe'] for g in teile if (g.get('vibemill') or {}).get('mappe')]
    fraes = _optional('werkstatt_fraesjob', 'staende', mill) if mill else {}
    for g in teile:
        n = len(g['ids'])
        if g['weg'] == 'druck':
            p, z = g.get('druck'), [zahl.get(k) or {} for k in g['ids']]
            gemacht = sum(x.get('zahl') or 0 for x in z)
            s = dict(stufe='offen', zahl=gemacht, zuletzt=max([x.get('zuletzt') or 0 for x in z] or [0]) or None)
            m = x2d.get(p['datei']) if p else None
            if p and p.get('frueher'):          # (it was printed, but in another shape: as it is now only what came off the printer since)
                gemacht = p.get('drucke') or 0
            if m and m.get('stufe') == 'laeuft':
                s.update(stufe='laeuft', prozent=m.get('prozent'))
            elif gemacht >= n:
                s['stufe'] = 'gemacht'
            elif p and p.get('alt'):
                s.update(stufe='offen', alt=True)
            elif m and m.get('stufe') == 'auf_der_maschine':
                s['stufe'] = 'geladen'
            elif m and m.get('stufe') in ('wartet', 'laedt'):
                s.update(stufe='bereit', laedt=True)
            elif p:
                s['stufe'] = 'bereit'
        else:
            u = g.get('vibemill') or {}
            z = u.get('zustand')
            s, c = dict(stufe='bereit' if z in ('bereit', 'abgegeben', 'gerechnet') else 'geplant' if z else 'offen', zahl=0), g.get('cam')
            if c and s['stufe'] != 'bereit':
                s['stufe'] = 'rechnet' if c['rechnet'] else 'bereit' if c['geprueft'] and c['ok'] else 'geplant'
                if c.get('lauf'):
                    s['lauf'] = c['lauf']
                if s['stufe'] == 'geplant' and c['geprueft'] and c.get('nein'):          # (checked, and it does not work like that: "Angesehen" said nothing of it)
                    s['nein'] = c['nein']
                if c.get('jobs'):          # (with a pour between two of them: werkstatt_einlage)
                    s['jobs'] = c['jobs']
                if s['stufe'] == 'bereit' and not c.get('mappe'):
                    s['knopf'] = True          # (computed and checked: one button is left)
            m = fraes.get(u.get('mappe'))          # (what the mill's own lists say about its piece)
            if m:
                s.update(stufe=dict(offen='geplant', rechnet='rechnet', berechnet='geplant', abgenommen='bereit', wartet='bereit', auf_der_maschine='geladen', laeuft='laeuft', gelaufen='gemacht')[m['stufe']],
                         zahl=m['zahl'], zuletzt=m['zuletzt'], wartet=m['stufe'] == 'wartet')          # (in the queue, often until 23:00: not laedt, which looks every two seconds)
            if z and u.get('alt'):
                s.update(stufe='offen', alt=True)
        lauf = _lauf(pid, g['ids'])
        if lauf:
            s.update(lauf=lauf, stufe='offen' if lauf.get('fehler') else 'rechnet')
        g['stand'] = s
        g['fertig'] = s['stufe'] == 'gemacht'


# ---------------------------------------------------------------- what already exists
def _plan_warum(pid):
    """the plan's reason per part name (werkstatt_plan), where the names are close enough"""
    try:
        import werkstatt_plan
        v = werkstatt_plan._load(pid)['versionen']
        teile = [t for b in (v[-1]['plan'].get('baugruppen') if v else []) or [] for t in b.get('teile') or []]
    except Exception:
        teile = []
    worte = lambda s: {w for w in re.split(r'[^a-zäöüß0-9]+', re.sub(r'\(.*?\)', ' ', str(s).lower())) if len(w) > 2}
    liste = [(worte(t.get('name')), t) for t in teile]

    def finde(name, w):
        a, best = worte(name), (0, None)
        for b, t in liste:
            if a and b and t.get('weg') == w:
                g = len(a & b) / max(1, min(len(a), len(b)))
                if g > best[0]:
                    best = (g, t)
        return best[1].get('warum') if best[0] >= .6 else None
    return finde


SEITE = re.compile(r'[\s,·–-]+(links|rechts|vorne?|hinten|oben|unten)$', re.I)


def ohne_zaehler(namen):
    """{name: what it is, without the number it was drawn with}: "Schraube M3x8 1", "… 2", "… 3" are one thing three times. But a number at the end is a measure far more often ("M3 × 10": it lost its length, and
    M3 × 10 and M3 × 16 became one line): it counts only when there are others of the same name and their numbers run from one on"""
    je, teile = {}, {}
    for n in set(namen):
        rein = re.sub(r'\s*\((?:links|rechts|vorne?|hinten|\d{1,2})\)$', '', n, flags=re.I)
        m = re.fullmatch(r'(.*[^\s×xX*·,./Ø⌀-])[\s#]+(\d{1,2})', rein)
        teile[n] = (m[1], int(m[2])) if m else (rein, 0)
        if m:
            je.setdefault(m[1].lower(), set()).add(int(m[2]))
    out = {}
    for n, (stamm, zahl) in teile.items():
        z = je.get(stamm.lower()) or set()
        lauf = len(z) > 1 and max(z) <= len(z) + 1 or len(z) == 1 and z == {2} and stamm.lower() in {q.lower() for q in teile}
        out[n] = SEITE.sub('', stamm if zahl and lauf else re.sub(r'\s*\((?:links|rechts|vorne?|hinten|\d{1,2})\)$', '', n, flags=re.I)).strip()
    return out


def stand(db, pid):
    rid, doc = cad.rev(db, pid)
    parts = doc.get('parts') or {}
    d = _load(pid)
    haken = set(d.get('haken') or [])
    import werkstatt_druckfertig as DF
    import werkstatt_selbst
    import werkstatt_vibemill as V
    try:
        (drucke, platten), uebergaben = DF.je_teil(db, pid, rid, doc), {r.get('komponente'): r for r in V.records(db, pid)}
    except OSError:          # (the NAS sleeps or is away: the page still shows the ways)
        drucke, platten, uebergaben = {}, None, {}
    warum = _plan_warum(pid)
    schon = _optional('werkstatt_gemacht', 'je_teil', pid) or {}          # (parts of a project from elsewhere that exist already)
    gruppen = {}
    rein = ohne_zaehler([str((parts[p['instanceOf']] if p.get('instanceOf') in parts else p).get('name') or k) for k, p in parts.items()])
    import werkstatt_falle
    for key, part in parts.items():
        if project_rules.role(part) == 'reference' or project_rules.role(part) == 'made' and werkstatt_falle.zwischenstand(part):          # (nothing that has to be made or bought)
            continue
        master = part.get('instanceOf') if part.get('instanceOf') in parts else key
        name = str(parts[master].get('name') or master)
        # copies that were drawn separately but are the same thing to buy ("Schraube M3x8 1", "… 2")
        gkey = master
        if project_rules.role(part) == 'bought':
            gkey = 'kauf:' + (rein.get(name) or name).lower()
        import werkstatt_einlage
        zusammen = project_rules.role(part) == 'made' and werkstatt_einlage.sammelname(parts[master], name)          # (the letters of one colour are one pour)
        if zusammen:
            gkey = 'guss:' + zusammen.lower()
        g = gruppen.get(gkey)
        if g:
            g['ids'].append(key)
            continue
        q = parts[master]
        m = q.get('manufacturing') or {}
        kauf = m.get('purchase') or {}
        quelle = m.get('orderSource') or {}
        w, grund, mass, dagegen = urteil(db, pid, rid, doc, master)
        eintrag = dict(key=gkey, ids=[key], name=zusammen or name, weg=w, warum=warum(name, w) or grund, material=m.get('material') or q.get('material') or '',
                       mass=mass, warnungen=dagegen, fertig=gkey in haken)
        if w == 'kaufen':
            eintrag['typ'] = ' '.join(x for x in (kauf.get('manufacturer'), kauf.get('mpn')) if x)
        url = quelle.get('url') or kauf.get('url') or kauf.get('catalog')
        if isinstance(url, str) and url.startswith('https://'):
            eintrag['url'], eintrag['urlname'] = url, str(quelle.get('label') or 'Zum Angebot')[:80]
        if zusammen:
            eintrag.update(eins=True, mass=None)
        gruppen[gkey] = eintrag
    for g in gruppen.values():
        if len(g['ids']) > 1:          # ("2× Haken links" were a left and a right one: together they are "2× Haken")
            g['name'] = g['name'] if g.get('eins') else rein.get(g['name']) or g['name']
        p = next((drucke[k] for k in g['ids'] if k in drucke), None)
        if g['weg'] == 'druck' and p:
            da = [drucke[k] for k in g['ids'] if k in drucke]
            g['druck'] = dict(p, alt=any(q['alt'] for q in da) or len(da) < len(g['ids']), drucke=sum(q['drucke'] for q in da), frueher=sum(q['frueher'] for q in da))
        u = next((uebergaben[k] for k in g['ids'] if k in uebergaben), None)
        if u and g['weg'] in ('fraesen', 'laser'):
            g['vibemill'] = dict(link=u.get('link'), id=u.get('vibemill_id'), zustand=u.get('zustand'), mappe=u.get('mappe'), rev=u.get('revision'), alt=bool(u.get('revision') and u['revision'] != rid and _geaendert(db, pid, u['revision'], parts, g['ids'])))
    plaene = _optional('werkstatt_cam', 'liste', db, pid) if any(g['weg'] == 'fraesen' for g in gruppen.values()) else {}          # (the milling plans of the project: looked at, checked, or already a job)
    rundum = _optional('werkstatt_rund', 'liste', db, pid) if any(g['weg'] == 'fraesen' for g in gruppen.values()) else {}
    import werkstatt_rund
    import werkstatt_umfeld as UM
    for g in gruppen.values():
        ids = g['ids']
        if g['weg'] == 'fraesen' and werkstatt_rund.gemeint(parts[ids[0]]):          # (the design wants it all round, on the 4th axis: that planner opens)
            g['rundum'] = True
        if g['weg'] == 'laser':          # (burnt with the part it lies on, in one clamping)
            w = next((w for w in (UM.wirt(db, pid, rid, doc, k) for k in g['ids']) if w), None)
            if w and weg(parts[w], groesse(db, doc, w, parts[w]))[0] == 'fraesen':
                g['mit'], ids = dict(teil=w, name=str(parts[w].get('name') or w)), [w]
        erst, dann = (rundum or {}, plaene or {}) if g.get('rundum') else (plaene or {}, rundum or {})
        c = next((q[k] for q in (erst, dann) for k in ids if k in q), None) if g['weg'] == 'fraesen' or g.get('mit') else None
        if c and c.get('mappe'):
            g['vibemill'] = dict(mappe=c['mappe'], link='#/job?mappe=' + quote(c['mappe'], safe=''), zustand='bereit', alt=c['alt'])
        if c and (not c.get('mappe') or c['alt']):          # (changed since it went to the mill: the plan as it is now counts)
            g['cam'] = c
    for g in gruppen.values():
        x = next((schon[k] for k in g['ids'] if k in schon and schon[k]['art'] == 'fraesen'), None)
        if x and not g.get('vibemill'):          # (its order: how it was clamped, its programs, to be milled once more)
            g['vibemill'] = dict(mappe=x['mappe'], link='#/job?mappe=' + quote(x['mappe'], safe=''), zustand='bereit', alt=False)
    stufen(pid, list(gruppen.values()))
    for g in gruppen.values():
        l = [schon[k] for k in g['ids'] if k in schon]
        if l and len(l) == len(g['ids']):
            g.pop('cam', None)
            g.update(warnungen=[], fertig=True, stand=dict(stufe='gemacht', zahl=max(len(l), g['stand'].get('zahl') or 0), zuletzt=g['stand'].get('zuletzt') or round(max(x['t'] or 0 for x in l)) or None, wie=l[0]['wie']))
    liste = sorted(gruppen.values(), key=lambda g: (WEGE.index(g['weg']), g['name'].lower()))
    selbst = werkstatt_selbst.stand(pid)
    import werkstatt_uebernehmen
    ruht = werkstatt_uebernehmen.ruht(pid, rid)
    for g in liste:
        if (g['weg'] == 'fraesen' or g.get('mit')) and not any(x['stufe'] == 'stopp' for x in g['warnungen']):          # (does the planner of this page do it by itself?)
            import werkstatt_cam
            g['selbst'] = not ruht and not g['fertig'] and not werkstatt_cam._geht_nicht(str(g['material']))
            # (why there is no plan. It used to be shown only beside the print plates, so a wood-only project did not show it)
            f = next((m[1] for f in selbst['fehler'] for m in [re.match(re.escape(g['name']) + r'(?: \d [^:]*)?: (.*)', f, re.S)] if m), '')          # (e.g. "Schild 2 Weiß: …": one job of a piece with poured inlays)
            if f and not g['fertig'] and (g.get('stand') or {}).get('stufe') in ('offen', 'geplant') and not g['stand'].get('nein'):
                g['stand']['nein'] = GROSS if 'zu groß für die Fräse' in f else f
    return dict(rev=rid, ruht=ruht, teile=liste, druck=DF.stand(db, pid, platten) if platten and platten['teile'] else None, selbst=selbst, bretter=_optional('werkstatt_platine', 'uebersicht', pid) or [], film=_optional('werkstatt_projektfilm', 'fuer', pid) or None, nas=V.NAS.is_dir(), vibemill=bool(V.VIBEMILL),
                referenzen=sum(1 for p in parts.values() if project_rules.role(p) == 'reference'))


def _geaendert(db, pid, alt_rev, parts, ids):
    """did the shape of any of these change since that revision?"""
    try:
        alt = cad.rev(db, pid, alt_rev)[1].get('parts') or {}
    except Exception:
        return True
    return any(k not in alt or alt[k].get('features') != parts[k].get('features') for k in ids)


def http(h, db, pid, sub, post, req):
    if not post:
        if sub == 'fertigen/mappen':          # (what lies ready or ran on the mill for this project; asked apart, so the page never waits for vibemill)
            import werkstatt_fraese
            return h._send(200, dict(mappen=werkstatt_fraese.projekt(db, pid)))
        return h._send(200, stand(db, pid)) if sub == 'fertigen' else h._send(405, {'error': 'Method unavailable.'})
    if sub == 'fertigen/laden':
        import werkstatt_druckfertig as DF
        import werkstatt_meldungen as M
        l = req.get('dateien')
        DF.laden(db, pid, [str(d)[:120] for d in l][:40] if isinstance(l, list) else None)
        M.erledigt('druckfertig-' + pid)
        return h._send(202, stand(db, pid))
    if sub == 'fertigen/nochmal':
        import werkstatt_selbst
        werkstatt_selbst.anstossen(pid)
        return h._send(202, stand(db, pid))
    if sub == 'fertigen/fraesen':
        with _lock:          # (two taps: one hand-over)
            keys = [str(k)[:200] for k in (req.get('teile') if isinstance(req.get('teile'), list) else [req.get('teil')])][:40]
            keys = [k for k in keys if k and ((pid, k) not in _geben or _geben[(pid, k)]['fehler'])]
            if keys:
                geben(pid, keys)
        return h._send(202, stand(db, pid))
    key = str(req.get('haken') or '')[:300]
    if not key:
        raise ValueError('Welches Teil?')
    with _lock:
        d = _load(pid)
        haken = [k for k in d.get('haken') or [] if k != key]
        if req.get('an'):
            haken.append(key)
        d['haken'] = haken[-2000:]
        _save(pid, d)
    return h._send(200, dict(ok=True))

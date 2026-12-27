"""vibeFab: what there is to tell about a job, a print and a whole project, for its film: the tool used, and facts such as how much material was removed and how far the mill or the 3D printer traveled. Nothing is estimated that can be read: the way out of the mill's program, the time out of the recording,
the bit out of the order, the filament out of the print file, the finished weight out of the simulated piece.

  zeilen(q, x)        [recording q of project x] -> up to two short lines for the strip in its corner
  ende(l, x)          [recordings] -> up to five lines for the last picture
  texte(l, x, …)      [recordings] -> what stands above in the picture and from when to when: what a step is for, and facts
  waechter()          works all of it out beforehand"""
import hashlib
import json
import math
import re
import shutil

import werkstatt_ablage as ABLAGE
import werkstatt_vibemill as V

DATEN = ABLAGE.zwischen('fakten')
DICHTE = [('alu', 'Alu', 2.7), ('messing|ms58', 'Messing', 8.45), ('kupfer', 'Kupfer', 8.9), ('stahl', 'Stahl', 7.85), ('massaranduba', 'Massaranduba', 1.05), ('eiche', 'Eiche', .7), ('buche', 'Buche', .72), ('nuss', 'Nussbaum', .64),
          ('esche', 'Esche', .7), ('ahorn', 'Ahorn', .65), ('kirsch', 'Kirsche', .6), ('sperrholz|multiplex|birke', 'Sperrholz', .68), ('kiefer|fichte|tanne|leimholz|pappel|linde', 'Holz', .48), ('mdf|hdf', 'MDF', .75), ('fr4|platine', 'Platine', 1.85),
          ('acryl|plexi', 'Acryl', 1.19), ('holz', 'Holz', .65)]
FADEN, BAHN = math.pi * .875 ** 2, .42          # (mm²) of the filament; (mm) how wide a printed line is


def _komma(x, n=1):
    return ('%.*f' % (n, x)).replace('.', ',')


def strecke(mm):
    m = mm / 1000
    return _komma(m / 1000, 1) + ' km' if m >= 1000 else '%d m' % round(m) if m >= 10 else _komma(m) + ' m'


def gewicht(g):
    return _komma(g / 1000, 2 if g < 10000 else 1) + ' kg' if g >= 1000 else '%d g' % round(g)


def dauer(min_):
    return '%d h %d min' % (min_ // 60, min_ % 60) if min_ >= 60 else '%d min' % min_


def _merken(schluessel, mach):
    """worked out once per state of its source"""
    f = DATEN / (hashlib.sha256(schluessel.encode()).hexdigest()[:24] + '.json')
    try:
        return json.loads(f.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        d = mach()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(d), encoding='utf-8')
        return d


def _lies_weg(pfad):
    """a mill program -> {schnitt, eil: how far the bit goes in the material and above it (mm), umdr: turns of the spindle, dreh: turns of the piece, zeilen}. A turn of the 4th axis counts with the radius the bit is at"""
    da, art, eil, schnitt = {'X': 0.0, 'Y': 0.0, 'Z': 0.0, 'A': 0.0}, 0, 0.0, 0.0
    vor, tempo, umdr, dreh, zeilen = 0.0, 0.0, 0.0, 0.0, 0
    wort = re.compile(r'([GXYZAIJFS])\s*(-?\d*\.?\d+)')
    with open(pfad, encoding='utf-8', errors='replace') as h:
        for z in h:
            if z[0] not in 'GXYZAMFS':
                continue
            zeilen += 1
            ziel, ij, geht = dict(da), {}, False
            for b, w in wort.findall(z.split('(', 1)[0].split(';', 1)[0]):
                if b == 'G':
                    n = float(w)
                    if n in (0, 1, 2, 3):
                        art = int(n)
                    elif n in (4, 28, 30, 38.2, 53, 92):          # (no way of the bit in the piece)
                        ziel, geht = dict(da), False
                        break
                elif b in 'IJ':
                    ij[b] = float(w)
                elif b == 'F':
                    vor = float(w)
                elif b == 'S':
                    tempo = float(w)
                else:
                    ziel[b], geht = float(w), True
            if not geht:
                continue
            dx, dy, dz = ziel['X'] - da['X'], ziel['Y'] - da['Y'], ziel['Z'] - da['Z']
            eben = math.hypot(dx, dy)
            if art in (2, 3) and ij:
                i, j = ij.get('I', 0.0), ij.get('J', 0.0)
                w = math.atan2(dy - j, dx - i) - math.atan2(-j, -i)
                w = w % (2 * math.pi) if art == 3 else -w % (2 * math.pi)
                eben = math.hypot(i, j) * (w or 2 * math.pi)
            rund = math.radians(abs(ziel['A'] - da['A'])) * min(60.0, max(0.0, ziel['Z'])) if ziel['A'] != da['A'] else 0.0
            l = math.sqrt(eben * eben + dz * dz + rund * rund)
            dreh += abs(ziel['A'] - da['A']) / 360
            if art == 0:
                eil += l
            else:
                schnitt += l
                umdr += l / vor * tempo if vor > 0 else 0
            da = ziel
    return dict(schnitt=round(schnitt), eil=round(eil), umdr=round(umdr), dreh=round(dreh, 1), zeilen=zeilen)


def weg(mid, datei):
    f = V.NAS / 'CNC' / mid / 'makera' / datei
    s = f.stat()
    return _merken('weg2|%s|%d|%d' % (f, s.st_size, s.st_mtime_ns), lambda: _lies_weg(f))


def _job(q, x):
    """the order and the job of a recording of the mill, or None"""
    import werkstatt_film as FI
    art, wer, was = q['k'].split('|', 2)
    m = next((m for m in x['mappen'] if m['id'] == wer), None) if art in 'il' else None
    if not m:
        return None, None
    stamm = was if art == 'i' else FI._stamm(next((l['datei'] for l in FI.laeufe(m) if l['k'] == was), '') or '')
    j = next((j for j in m.get('jobs') or [] if FI._stamm(str(j.get('datei') or '')) == stamm), None)
    return m, j


def fraeser(m, j):
    """the bits of a job in the words of the page, each once"""
    import werkstatt_fraeser as WF
    je, out = {b.get('t'): b for b in m.get('bits') or []}, []
    for a in j.get('ablauf') or []:
        if a.get('art') == 'fraeser' and a.get('T') in je:
            n = re.sub(r'^Makera\s+|\s+für (?:Metall|Holz|Nichtmetall)$', '', WF.fraeser(a['T'], je[a['T']]['name'], je[a['T']].get('dose') or '')['name'])
            if n and n not in out:
                out.append(n)
    return out


def _druck(q, x):
    wer, was = q['k'].split('|', 2)[1:]
    e = next((e for e, i in x['drucke'] if e['id'] == wer and str(i) == was), None)
    d = (e or {}).get('d') or {}
    m = sum(f.get('m') or 0 for f in d.get('fil') or [])
    return dict(g=d.get('gramm') or 0, m=m, bahn=m * 1000 * FADEN / (BAHN * (d.get('lage') or .2)), stoff=(d.get('fil') or [{}])[0].get('typ') or '', schichten=round((d.get('hoch') or 0) / (d.get('lage') or .2)))


def zeilen(q, x):
    try:
        if q['k'].startswith('d|'):
            d = _druck(q, x)
            return [t for t in (d['stoff'], ' · '.join(t for t in (dauer(q['min']) if q.get('min') else '', '%d g' % round(d['g']) if d['g'] else '', strecke(d['bahn']) + ' gelegt' if d['bahn'] else '') if t)) if t]
        m, j = _job(q, x)
        if not j:
            return []
        w = weg(m['id'], j['datei'])
        return [t for t in (' + '.join((['Laser'] if any(a.get('art') == 'laser' for a in j.get('ablauf') or []) else []) + fraeser(m, j)), ' · '.join(t for t in (dauer(q['min']) if q.get('min') else '', strecke(w['schnitt'] + w['eil']) + ' gefahren') if t)) if t]
    except (OSError, ValueError, LookupError, TypeError, StopIteration) as e:
        print('fakten %s: %s: %s' % (q.get('k'), type(e).__name__, str(e)[:160]), flush=True)
        return []


def stueck(m):
    """a milled order -> dict(stoff, vorher, nachher) in grams, or None when what it is made of is not known or nothing is finished yet"""
    d, a = dichte(m), abtrag(m)
    return dict(stoff=d[0], vorher=a['roh'] * d[1], nachher=a['fertig'] * d[1]) if d and a and 0 < a['fertig'] < .97 * a['roh'] else None


def ende(l, x):
    """the project in figures: only of what the film shows"""
    zeit = mm = 0
    bits, stuecke, gesehen, dr = [], {}, set(), dict(n=0, g=0.0, bahn=0.0, min=0)
    for q in l:
        try:
            if q['k'].startswith('d|'):
                d = _druck(q, x)
                dr.update(n=dr['n'] + 1, g=dr['g'] + d['g'], bahn=dr['bahn'] + d['bahn'], min=dr['min'] + (q.get('min') or 0))
                continue
            m, j = _job(q, x)
            if not j:
                continue
            zeit += q.get('min') or 0
            stuecke.setdefault(m['id'], m)
            if (m['id'], j['datei']) not in gesehen:
                gesehen.add((m['id'], j['datei']))
                w = weg(m['id'], j['datei'])
                mm += w['schnitt'] + w['eil']
            bits += [b for b in fraeser(m, j) if b not in bits]
        except (OSError, ValueError, LookupError, TypeError, StopIteration) as e:
            print('fakten %s: %s: %s' % (q.get('k'), type(e).__name__, str(e)[:160]), flush=True)
    out = []
    if zeit:
        out.append('%s gefräst' % dauer(zeit))
    if mm:
        out.append('%s Fräsweg%s' % (strecke(mm), ' mit %d Fräsern' % len(bits) if len(bits) > 1 else ''))
    holz = {}          # (all boards of one kind together: one line, not one for each)
    for m in list(stuecke.values())[:12]:
        try:
            s = stueck(m)
            if s:
                a = holz.setdefault(s['stoff'], [0, 0])
                a[0] += s['vorher']
                a[1] += s['nachher']
        except Exception as e:          # (the compute server is away: the film does without this line)
            print('fakten %s: %s: %s' % (m.get('id'), type(e).__name__, str(e)[:200]), flush=True)
    out += ['Aus %s %s wurden %s' % (gewicht(a), n, gewicht(b)) for n, (a, b) in sorted(holz.items(), key=lambda x: -x[1][0])[:2]]
    if dr['n']:
        out.append('%s%s gedruckt' % ('' if dr['n'] == 1 else '%d Teile, ' % dr['n'], dauer(dr['min'])))
        if dr['bahn']:
            out.append('%s Filament, %s gelegt' % (gewicht(dr['g']), strecke(dr['bahn'])))
    return out[:5]

# ---------------------------------------------------------------- what a step is for, told to somebody who has never milled (shown in the film, a short explanation per step for those who are interested). The first word of a job's name that fits decides
SCHRITTE = [
    (r'laser|raster|gravur.*laser', 'Lasern', ['Ein Lichtpunkt verbrennt das Holz, Zeile für Zeile. Je langsamer er fährt, desto dunkler wird es.']),
    (r'widmung|gravur|schrift', 'Gravieren', ['Eine feine Spitze zeichnet die Schrift nur ein paar Zehntel Millimeter tief ins Material.']),
    (r'schl(?:ü|ue)ssel|verbinder', 'Taschen für die Verbinder', ['Hier greifen später Verbinder hinein. Sie ziehen zwei Teile fest zusammen.']),
    (r'stiftl|passstift', 'Stiftlöcher', ['Zwei Stifte sorgen dafür, dass das Teil nach dem Umdrehen genau wieder so liegt wie vorher.']),
    (r'schraub|bohr|loch|l(?:ö|oe)cher', 'Löcher', ['Der Fräser taucht in einer Spirale ein. So werden Löcher genauer als mit dem Bohrer.']),
    (r'abtrenn|freischneid|ausschneid|kontur|kante frei', 'Freischneiden', ['Das Teil wird aus dem Rohling gelöst. Bis zuletzt hält es an schmalen Stegen fest, sonst flöge es weg.']),
    (r'restschrupp|nachr(?:ä|ae)um', 'Restschruppen', ['Was in engen Stellen stehen blieb, kommt jetzt weg. So haben es die feinen Fräser leichter.']),
    (r'planen', 'Planen', ['Holz ist nie ganz gerade. Darum wird die Oberfläche zuerst eben gefräst.']),
    (r'schrupp', 'Schruppen', ['Der kräftige Fräser räumt schnell weg, was nicht gebraucht wird. Schön muss das noch nicht sein.', 'Schicht für Schicht wird das Grobe abgetragen. Ein bisschen bleibt überall stehen, für die feinen Fräser.']),
    (r'fein ?schlicht|\bfein\b', 'Feinschlichten', ['Bahn neben Bahn, kaum ein Zehntel Millimeter auseinander. Das dauert am längsten und macht die Oberfläche glatt.', 'Je dichter die Bahnen liegen, desto weniger sieht man sie. Darum braucht dieser Schritt so viele Stunden.']),
    (r'vorschlicht', 'Vorschlichten', ['Ein runder Fräser glättet die groben Stufen. Übrig bleibt eine hauchdünne Schicht für den letzten Gang.']),
    (r'restschlicht|restputz|nachputz', 'Nacharbeiten', ['Nur die Stellen, an die der Fräser davor nicht herankam.']),
    (r'schlicht', 'Schlichten', ['Dicht nebeneinander liegende Bahnen machen aus groben Stufen eine glatte Fläche.']),
    (r'tasche|kanal|aussparung|nut', 'Taschen', ['Vertiefungen, in die später etwas hineinkommt. Sie müssen genau passen, nicht zu eng und nicht zu weit.']),
    (r'rinne|stra(?:ß|ss)e|bach', 'Feine Rinnen', ['Eine dünne Spitze zieht jede Linie einzeln nach. Bei zu viel Tempo würde sie sofort brechen.']),
    (r'rundung|fase|kante|rand', 'Kanten', ['Gerundete Kanten fassen sich besser an und splittern nicht.']),
    (r'turm|t(?:ü|ue)rme', 'Messtürme', ['An kleinen Säulen prüft die Maschine die Höhe, bevor es fein wird. Zuletzt kommen auch sie weg.']),
    (r'blockecke|\becke', 'Platz schaffen', ['Eine Ecke des Blocks war im Weg. Ohne sie kommt der Fräser überall hin.'])]
STOFFE = [('TPU', 'TPU ist biegsam wie Gummi. Darum druckt es langsam und dämpft später gut.'), ('PETG', 'PETG ist zäh und verträgt Wärme und Wasser besser als das übliche PLA.'),
          ('AS?BS|ASA', 'ASA hält Sonne und Wetter aus. Dafür braucht es einen warmen, geschlossenen Drucker.'), ('PLA', 'PLA wird aus Pflanzenstärke gemacht und lässt sich am leichtesten drucken.')]


def schritt(name):
    n = re.sub(r'^\d+\w?\s+|\bT\d+\b|\b[AB]\b', ' ', str(name or '').replace('_', ' '))
    return next(((w, s) for m, w, s in SCHRITTE if re.search(m, n, re.I)), ('', []))


def abtrag(m):
    """{file: {danach, weg, laser}} and more of a whole order (fakten_netz.py): worked out once per state of its files"""
    import werkstatt_schaubild as S
    import werkstatt_zeit as Z
    jobs = [j['datei'] for j in m.get('jobs') or [] if str(j.get('datei') or '').endswith('.nc') and not j.get('ausstehend') and not j.get('extern')]
    if not jobs or not (ABLAGE.NAS / 'CNC' / m['id']).is_dir():          # (an order whose folder is gone, or one of a test)
        return {}

    def mach():
        work = ABLAGE.arbeit('fakten')
        try:
            Z.packe(work, 'schaubild_netz.py', 'fakten_netz.py')
            wie, start = Z.reise(work, m['id'], 'fakten_netz.py')
            S._rk(work, ['--umgebung', 'cam-py312', *wie, '--rang', '3', '--kerne', '1', '--zeit', '60', '--ergebnis', 'aus', '--etikett', 'projekt=' + str(m.get('projekt') or 'Werkstatt')[:60],
                         '--etikett', 'titel=' + str(m.get('titel') or m['id'])[:70], '--etikett', 'zweck=Fakten', '--etikett', 'quelle=vibefab', '--', *start, m['id'], 'aus'], 4000)
            return json.loads((work / 'aus' / 'fakten.json').read_text(encoding='utf-8'))
        finally:
            shutil.rmtree(work, ignore_errors=True)
    return _merken('abtrag2|%s|%s' % (m['id'], S._inhalt(m, m['id'], jobs[-1])), mach)


def dichte(m):
    return next(((n, d) for w, n, d in DICHTE if re.search(w, str(m.get('material') or ''), re.I)), None)


def _spitze(b):
    """how thin the bit is at its tip (mm)"""
    r = re.search(r'\bR\s*(\d+(?:,\d+)?)', b)
    d = re.search(r'Ø\s*(\d+(?:,\d+)?)', b) or re.search(r'(\d+(?:,\d+)?)\s*×', b)
    return float(r[1].replace(',', '.')) * 2 if r else float(d[1].replace(',', '.')) if d else 0


def _zahl(n):
    return '%s Millionen' % _komma(n / 1e6, 1 if n < 1e7 else 0) if n >= 1e6 else '{:,}'.format(round(n, -3 if n >= 1e5 else -2 if n >= 1e4 else 0)).replace(',', '.')


def _zu_fraesen(l, x):
    """[recordings of the same step of one piece] -> [facts], out of what is known of these jobs"""
    s = dict(weg=0, min=0, umdr=0, zeilen=0, dreh=0, cm3=0.0, cm2=0.0, tief=0.0, schmal=9.0, bits=[])
    stoff, da = None, set()
    for q in l:
        m, j = _job(q, x)
        s['min'] += q.get('min') or 0
        if not j or j['datei'] in da:
            continue
        da.add(j['datei'])
        w = weg(m['id'], j['datei'])
        for a, b in (('weg', w['schnitt'] + w['eil']), ('umdr', w['umdr']), ('zeilen', w['zeilen']), ('dreh', w['dreh'])):
            s[a] += b
        s['bits'] += [b for b in fraeser(m, j) if b not in s['bits']]
        stoff = dichte(m)
        try:
            e = (abtrag(m).get('jobs') or {}).get(j['datei']) or {}
            s['cm3'] += e.get('weg') or 0
            s['cm2'] += e.get('laser') or 0
        except Exception as f:          # (the compute server is away: then without it)
            print('fakten abtrag %s: %s' % (m['id'], str(f)[-160:]), flush=True)
    out = []          # (never what the strip with its name says already: how long, how far, how many grams)
    if s['weg'] >= 210000:
        out.append('Aneinandergelegt reicht der Weg des Fräsers über %d Fußballfelder.' % round(s['weg'] / 105000))
    if s['cm3'] >= .5:
        g = s['cm3'] * stoff[1] if stoff else 0
        out.append('%s cm³ sind dabei zu Spänen geworden%s.' % (_komma(s['cm3'], 1 if s['cm3'] < 10 else 0), ', das sind %s %s' % (gewicht(g), stoff[0]) if g >= 1 else ''))
        if s['cm3'] >= 45:
            out.append('Die Späne würden %d Esslöffel füllen, dicht gepackt.' % round(s['cm3'] / 15))
    elif s['cm3'] > .02 and s['min'] >= 30:
        out.append('In %s kam nur %s cm³ herunter, weniger als ein Fingerhut voll.' % (dauer(s['min']), _komma(s['cm3'], 2)))
    if s['umdr'] >= 1e6:
        out.append('Die Spindel hat sich dabei %s Mal gedreht.' % _zahl(s['umdr']))
    if s['zeilen'] >= 5e4:
        out.append('Das Programm dafür hat %s Zeilen. Jede ist eine kleine Bewegung.' % _zahl(s['zeilen']))
    if s['dreh'] >= 4:
        out.append('Das Werkstück hat sich dabei %d Mal um sich selbst gedreht.' % round(s['dreh']))
    fein = min((_spitze(b) for b in s['bits'] if _spitze(b)), default=0)
    if 0 < fein <= 1:
        out.append('Die Spitze dieses Fräsers ist nur %s mm dick.' % _komma(fein))
    if s['cm2'] >= 5:
        out.append('%d cm² hat der Laser eingebrannt.' % round(s['cm2']))
    return out


def _zu_drucken(q, x):
    e = next((e for e, i in x['drucke'] if [e['id'], str(i)] == q['k'].split('|', 2)[1:]), None)
    d, z = (e or {}).get('d') or {}, _druck(q, x)
    if not d:
        return '', [], []
    lage = d.get('lage') or .2
    erst = ['Eine heiße Düse legt %d Schichten übereinander, jede %s mm hoch.' % (z['schichten'], _komma(lage, 2).rstrip('0'))] if z['schichten'] > 3 else []
    out = [s for m, s in STOFFE if re.match(m, z['stoff'], re.I)][:1]
    if z['m'] >= 2:
        out.append('Dafür liefen %d m Filament von der Rolle. Die Düse zieht daraus einen viel dünneren Faden.' % round(z['m']))
    if d.get('vase'):
        out.append('Im Vasenmodus fährt die Düse eine einzige endlose Spirale. So entsteht keine Naht.')
    elif d.get('fuellung') and d['fuellung'] < 60:
        out.append('Innen ist das Teil nicht voll: Ein Gitter füllt nur %d %%. Das spart Material und Zeit.' % d['fuellung'])
    elif (d.get('fuellung') or 0) >= 100:
        out.append('Dieses Teil ist innen ganz gefüllt, damit es viel aushält.')
    if d.get('stuetzen') not in (None, 'aus'):
        out.append('Wo etwas in der Luft beginnt, druckt der Drucker Stützen mit. Die bricht man hinterher ab.')
    return '3D-Druck', erst, out


def lesezeit(t):
    """(s) so long a line has to stand to be read in peace"""
    return round(min(7.0, max(2.8, 1.4 + len(t) / 16)), 1)


def texte(l, x, zeiten, ab, same):
    """[(recording, …)] in the film's order and how long each is shown -> [{von, bis, titel, text}]: what stands above in the picture. Recordings of the same step of the same piece that follow each other are told as one. First what the
    step is for, once in a film; then facts, in an order that is another one in every film (same); only what can be read in the time there is"""
    import random
    wuerfel, erzaehlt, gruppen, t = random.Random(str(same)), set(), [], ab
    for q, s in zip(l, zeiten):
        if q['k'].startswith('d|'):
            k = (q['k'],)
        else:
            m, j = _job(q, x)
            k = (q['stueck'], schritt(q['name'])[0] or q['name'])
        if gruppen and gruppen[-1]['k'] == k:
            gruppen[-1]['l'].append(q)
            gruppen[-1]['bis'] = t + s
        else:
            gruppen.append(dict(k=k, l=[q], von=t, bis=t + s))
        t += s
    out = []
    for g in gruppen:
        try:
            if g['l'][0]['k'].startswith('d|'):
                titel, erst, fakten = _zu_drucken(g['l'][0], x)
            else:
                titel, saetze = schritt(g['l'][0]['name'])
                erst, fakten = [s for s in wuerfel.sample(saetze, len(saetze))][:1], _zu_fraesen(g['l'], x)
        except (OSError, ValueError, LookupError, TypeError, StopIteration) as e:
            print('fakten texte: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
            continue
        wuerfel.shuffle(fakten)
        erst = [s for s in erst if s not in erzaehlt]
        z = g['von'] + .15
        for s in [*erst, *fakten]:
            b = lesezeit(s)
            if s in erzaehlt or z + b > g['bis'] + .35:          # (a shorter one may still fit)
                continue
            out.append(dict(von=round(z, 2), bis=round(z + b, 2), titel=titel, text=s))
            erzaehlt.add(s)
            z += b + .1
        if out and out[-1]['von'] >= g['von'] and out[-1]['bis'] < g['bis'] - .1 and g['bis'] - out[-1]['bis'] < 2.8:          # (nothing more fits: the last one stands until the step is over)
            out[-1]['bis'] = round(g['bis'], 2)
    return out


# ---------------------------------------------------------------- all of it beforehand (worked out automatically and deterministically for every print, mill and laser project vibeFab knows). Prints say everything in their file; of the mill's orders the ways and what is taken away are worked out here, one order after the other, the newest first
_nein = {}


def waechter():
    import threading
    import time

    def runde():
        time.sleep(90)
        while True:
            neu = False
            try:
                import werkstatt_fraese as F
                import werkstatt_schaubild as S
                for m in sorted((m for m in F._leise('/api/mappen', 45, []) or [] if m.get('id') and not str(m['id']).startswith('hand/')), key=lambda m: -F._datum(m.get('erstellt'))):
                    if time.time() - _nein.get(m['id'], 0) < 86400:
                        continue
                    t = time.time()
                    try:
                        for j in m.get('jobs') or []:
                            if str(j.get('datei') or '').endswith('.nc') and not j.get('extern') and not j.get('ausstehend'):
                                weg(m['id'], j['datei'])
                        abtrag(m)
                    except S.Spaeter:
                        time.sleep(60)
                        continue
                    except Exception as e:
                        _nein[m['id']] = time.time()
                        print('fakten %s: %s: %s' % (m['id'], type(e).__name__, str(e)[-240:]), flush=True)
                    if time.time() - t > 2:          # (something was worked out)
                        neu = True
                        time.sleep(4)
            except Exception as e:
                print('fakten: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
            time.sleep(60 if neu else 600)
    threading.Thread(target=runde, name='fakten', daemon=True).start()

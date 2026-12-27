"""vibeFab: moving the mill by hand, the fourth axis, what lies on its bed, and measuring. The pages are in vibe-fraesjob.js (fahren, tuerme).

What is safe is decided by vibemill alone (its app/fahren.py, messen.py, hoehenkarte.py), and nothing here goes around it: it moves only while the mill stands ready and no job runs, never
sideways with the bit in the wood, never past the end of its way, down at most 10 mm a tap, and the fourth axis only with the bit all the way up. Here the user's taps are checked for sense, passed on
once, and vibemill's no is put in plain words. What moves far (home, measuring) needs a held button (ja).

  stand()               what the page "Fahren" shows          turm(mappe, datei)     measuring the towers of a board that was turned over
  regeln()              what has been learned at the mill, by what it is about
  heim(suchen)          home: driven to while it knows where it stands, looked for only when it must
  zum_loch(name)        the laser dot to a pin hole of the board on the bed, to measure where that lies
  tat(was, d)           tippen, zum_loch, a_auf, a_null, heim, heim_halt, laser, unterlage, karte, karte_stopp, tuerme, tuerme_stopp, drin, ohne; gelernt (a new thing to know)"""
import re
import threading
import time

import werkstatt_fraese as F
import werkstatt_fraesjob as J
import werkstatt_lage as LAGE
import werkstatt_vibemill as V

HEIM = {'parken': 'Fährt zum Nullpunkt', 'entsperren': 'Wird entsperrt', 'raus': 'Der Fräser fährt langsam hoch', 'oben': 'Der Fräser fährt ganz nach oben', 'home': 'Fährt zum Nullpunkt'}
WEG = {'X': 50, 'Y': 50, 'Z': 50, 'A': 360}          # (the widest step vibemill takes; down in Z it allows 10)
PROBE, TASTER = 0, 9999


def _zahl(x, n=2):
    return round(x, n) if isinstance(x, (int, float)) and not isinstance(x, bool) and x == x else None


# ---------------------------------------------------------------- home
# (Once the run home broke off at its very end: Y had gone 5 mm past where its switch should have answered, and the motor switched itself off.) The firmware's run home ($H) looks
# for the end switches: it pushes on until they answer. That is needed after the power was off, after a fault, after a job was broken off. Every other time the mill knows where it stands, and home is
# a place like any other: it drives there in vibemill's own steps, never faster than by hand, and stops 1.5 mm before the switches (as far as vibemill lets a step go)
ZIEL = (('z', -3.0), ('y', -1.5), ('x', -1.5))          # (mm, counted by the machine from its own zero, up first)
KANN = dict(x=(-302.5, -.4), y=(-212.5, -.4), z=(-170, .5))          # where it can be at all. After a run home that broke off it counts from nowhere
ANKER1 = (-289.032, -201.304)          # (anchor 1 in the machine's own count, out of its settings)
SCHRITT, TAKT = 50, .35
_sanft = dict(laeuft=False, halt=False, fehler='', t=0, wohin='zum Nullpunkt')
_sperre = threading.Lock()


def sanft():
    return _sanft['laeuft']


def _wo():
    """{x, y, z, zustand, probe}, fresh; None while it says nothing"""
    d = J._frisch('/api/fraese/abfrage', 0, 6) or {}
    p = {a: d.get('maschine_' + a) for a in 'xyz'}
    if d.get('vibemill_verbindung') != 'verbunden' or d.get('stand_alt') or not all(isinstance(q, (int, float)) for q in p.values()):
        return None
    return dict(p, zustand=str(d.get('zustand') or ''), w=d.get('werkzeug'), probe=d.get('werkzeug') is None or round(d['werkzeug']) in (-1, PROBE, TASTER), job=bool(d.get('auftrag_laeuft')))


def punkt(ruhig=True):
    """where the spindle stands, and with it the dot of the probe, from anchor 1 -> (x, y); None: it does not say (ruhig: or it moves). By the machine's own count: the zero that its display goes by stays
    shifted after an order that was moved to its pins, and a board measured by that would lie wrong by as much"""
    p = _wo()
    if p:
        return None if ruhig and p['zustand'] != 'Bereit' else (p['x'] - ANKER1[0], p['y'] - ANKER1[1])
    v = J._status(0).get('verbindung') or {}
    return (v['x'], v['y']) if (v.get('zustand') == 'Bereit' or not ruhig) and all(isinstance(v.get(k), (int, float)) for k in 'xy') else None


def _steht(ziel=None, zeit=30):
    """waits until it stands, twice in a row, and at its goal -> where it is"""
    frist, gut, alt, seit = time.time() + zeit, 0, None, time.time()
    while time.time() < frist:
        time.sleep(TAKT)
        if _sanft['halt']:
            raise RuntimeError('Angehalten.')
        p = _wo()
        if not p:
            continue
        if p['zustand'] == 'Alarm' or p['job']:
            raise RuntimeError('Abgebrochen.' if p['job'] else 'Sie hat unterwegs angehalten.')
        ort = tuple(round(p[a], 2) for a in 'xyz')
        if ort != alt:
            alt, seit = ort, time.time()
        gut = gut + 1 if p['zustand'] == 'Bereit' and (not ziel or abs(p[ziel[0]] - ziel[1]) < .06) else 0
        if gut > 1:
            return p
        if ziel and p['zustand'] == 'Bereit' and time.time() - seit > 3:
            raise RuntimeError('Die Probe hat etwas berührt. Sie steht jetzt dort.' if p['probe'] else 'Sie kam nicht weiter. Sieh nach, was im Weg ist.')
    raise RuntimeError('Sie kam nicht an.')


def _geh(ziele, nur_vor=False):
    """one axis after the other in vibemill's own steps, each only when the one before has arrived. ziele: ((axis, where to, counted by the machine)). nur_vor: home is ahead, never back"""
    try:
        p = _steht()
        for a, ziel in ziele:
            for _ in range(12):
                fehlt = ziel - p[a]
                if (fehlt if nur_vor else abs(fehlt)) < .06:
                    break
                w = max(-SCHRITT, min(SCHRITT, fehlt))
                r = J._frag('POST', '/api/fraese/tippen', dict(achse=a.upper(), weg=round(w, 3)), 15) or {}
                w = r.get('weg') if isinstance(r.get('weg'), (int, float)) else w
                p = _steht((a, p[a] + w), 12 + abs(w) / (5 if a == 'z' else 10))
        _sanft.update(fehler='')
        print('fahren %s: angekommen nach %d s' % (_sanft['wohin'], time.time() - _sanft['t']), flush=True)
    except Exception as e:
        print('fahren %s: %s: %s' % (_sanft['wohin'], type(e).__name__, str(e)[:200]), flush=True)
        _sanft.update(fehler='' if _sanft['halt'] else J._satz(str(e))[:160] if isinstance(e, (ValueError, RuntimeError)) else 'Das ging schief.')
    finally:
        _sanft.update(laeuft=False)
        F._vergiss('/api/status', '/api/fraese/abfrage')


def _los(wohin, ziele, nur_vor=False):
    with _sperre:
        if _sanft['laeuft']:
            raise ValueError('Sie fährt schon.')
        _sanft.update(laeuft=True, halt=False, fehler='', t=time.time(), wohin=wohin)
    threading.Thread(target=_geh, args=(ziele, nur_vor), name='fraese-fahren', daemon=True).start()


def zum_loch(loch):
    """the dot to a pin hole of the board on the bed: the same steps the user would tap, sideways only, at the height it has now. With the probe in, or it would not stop when it touches something"""
    import werkstatt_opferstueck as OP
    x, y = OP.ort_von(loch)
    s, p = J._status(0), _wo()
    if LAGE.verloren(s):
        raise ValueError(LAGE.satz())
    if not p or p['zustand'] != 'Bereit' or p['job'] or not all(a <= p[k] <= b for k, (a, b) in KANN.items()):
        raise ValueError('Die Fräse ist gerade nicht bereit.')
    if p['w'] is None or round(p['w']) != PROBE:
        raise ValueError('Setz erst die Probe ein und mach den Laserpunkt an.')
    _los('zu ' + loch, (('x', ANKER1[0] + x), ('y', ANKER1[1] + y)))


def heim(suchen=False):
    s = J._status(0)
    v, weg = s.get('verbindung') or {}, LAGE.verloren(s)
    if v.get('zustand') == 'Alarm' and LAGE.halt_nr(v) > 20:
        raise ValueError('Sieh erst nach, was klemmt, dann starte sie neu.')
    if weg and LAGE.lies()['warum'] == 'motor' or weg and LAGE.lies()['warum'] == 'abbruch' and not LAGE.lies()['neu']:          # (the vibemill before fa01d3a begins its way home with a height that is wrong then)
        raise ValueError(LAGE.satz() + ' Ein Neustart bringt sie nach Hause.')
    p = None if suchen or weg or v.get('zustand') != 'Bereit' else _wo()
    if not p or p['zustand'] != 'Bereit' or not all(a <= p[k] <= b for k, (a, b) in KANN.items()):
        J._frag('POST', '/api/fraese/home', dict(suchen=True), 12)          # (without that word vibemill from 71533ec on drives there itself when it can)
        return
    if (J._frisch('/api/fraese/home', 0, 8) or {}).get('parken') is True:          # (it knows the way: one move instead of our steps)
        J._frag('POST', '/api/fraese/home', {}, 12)
        return
    _los('zum Nullpunkt', ZIEL, True)


def _grund(verb, v, heim, bel):
    """why nothing moves by hand right now -> (text, what helps); ('', None): it can"""
    if J.NEUSTART.laeuft():
        return 'Startet neu', dict(was='bedienen', text='Live ansehen')
    if verb == 'aus':
        return 'Die Fräse ist aus', dict(was='einschalten', text='Einschalten')
    if verb == 'getrennt':
        return 'Die Fräse ist für die Makera-App freigegeben', dict(was='verbinden', text='Wieder verbinden')
    if verb == 'belegt':
        return 'Ein anderes Programm steuert die Fräse', None
    if _sanft['laeuft'] or heim.get('laeuft'):
        return HEIM.get(heim.get('schritt') if heim.get('laeuft') else '', 'Fährt ' + (_sanft['wohin'] if _sanft['laeuft'] else 'zum Nullpunkt')), None
    if v.get('auftrag_laeuft'):
        return 'Gerade läuft ein Job', dict(was='bedienen', text='Live ansehen')
    if bel:
        return J.TUT.wort(bel), None
    if verb != 'an':
        return 'Verbindet sich', None
    z = v.get('zustand')
    return ('', None) if z == 'Bereit' else ('Störung' if z == 'Alarm' else J.ZUSTAND.get(z) or str(z or 'Verbindet sich'), None)


def _karte(laeuft):
    """the measured bulge of the sacrificial board, and what measuring it anew needs"""
    try:
        x = (J._frisch('/api/opferplatte', .8, 8) if laeuft else F._leise('/api/opferplatte', 15)) or {}
    except (ValueError, RuntimeError):
        return None
    k, l, p = x.get('karte') or {}, x.get('lauf') or {}, x.get('plan') or {}
    punkte = [[_zahl(a, 1), _zahl(b, 1), _zahl(c, 3)] for a, b, c in (q[:3] for q in k.get('punkte') or [] if len(q) > 2)]
    return dict(punkte=[q for q in punkte if None not in q], gueltig=J.TIEFE.gilt(k), wann=J._wann(k.get('zeit')) if k.get('zeit') else '', n=len(p.get('punkte') or []), min=p.get('dauer_min'),
                platte=not any('Keine Opferplatte' in str(t) for t in p.get('probleme') or []), lauf=_lauf(l, 'probe', 'punkt', l.get('i'), l.get('n')))


def _lauf(l, einsetzen, zaehlt, i, n):
    """a measurement that runs, or how the last one ended badly; None: neither"""
    if l.get('laeuft'):
        s = str(l.get('schritt') or '')
        return dict(laeuft=True, wartet=s == einsetzen, i=i if s == zaehlt else None, n=n, text={'startet': 'Fängt an', 'zurück': 'Fertig, fährt zurück'}.get(s, 'Fährt hoch' if 'Höhe' in s else ''))
    return dict(laeuft=False, fehler=J._satz(l['fehler'])) if l.get('fehler') else None


def stand(messen=''):
    """messen: '' or, when the board is measured anew, 'neu' and from then on the moment this gave back"""
    if not V.VIBEMILL:
        return dict(da=False)
    s = J._status(.8)
    v, ha, verb = s.get('verbindung') or {}, s.get('ha') or {}, J._verb(s)
    bel, da = (v.get('belegt') or {}).get('art'), verb in ('an', 'stockt')
    try:
        heim = J._frisch('/api/fraese/home', .8, 8) or {} if da else {}
    except (ValueError, RuntimeError):
        heim = {}
    warum, hilfe = _grund(verb, v, heim, bel)
    a4, la, w, br = v.get('achse4') or {}, heim.get('probe_laser') or {}, v.get('werkzeug'), J._braucht(s)
    unter = F._leise('/api/unterlage', 5, {}) or {}
    import werkstatt_opferstueck as OP
    liegt = OP.aktiv()          # (which piece of the catalogue that is)
    platte = unter.get('eingetragen') or {}
    seit = time.time() if messen == 'neu' else float(messen) if re.fullmatch(r'\d{9,11}(\.\d+)?', messen) else None
    wo = {k: _zahl(v.get(k)) for k in 'xyz'} if da else {}
    ort = punkt(False) if da else None
    if ort:          # (from anchor 1, like every number read off the board)
        wo.update(x=_zahl(ort[0]), y=_zahl(ort[1]))
    such = OP.messen(ort, seit)
    return dict(da=True, messen=dict(such, **(dict(seit=round(seit)) if seit else {})) if such else None, verb=verb, bereit=not warum, warum=warum, hilfe=hilfe, braucht=br if br and br['art'] == 'stoerung' else None, warm=F.waerme() if da else {}, watt=round(ha['leistung_w']) if _zahl(ha.get('leistung_w')) is not None else None,
                lage=wo, drin=bool(da and isinstance(v.get('z'), (int, float)) and v['z'] < 0), probe=bool(da and w is not None and round(w) in (-1, PROBE, TASTER)),
                a=dict(grad=_zahl(v.get('a')), gesetzt=J._wann((heim.get('a_null') or {}).get('zeit')) if (heim.get('a_null') or {}).get('zeit') else '') if da and a4.get('frei') else None,
                heim=dict(laeuft=bool(heim.get('laeuft') or _sanft['laeuft']), sanft=_sanft['laeuft'], geht=not warum or v.get('zustand') == 'Alarm' and verb == 'an' and LAGE.halt_nr(v) <= 20,
                          weiss=LAGE.satz() if verb == 'an' and v.get('zustand') == 'Bereit' and LAGE.verloren(s) else '',
                          fehler=_sanft['fehler'] if _sanft['fehler'] and _sanft['t'] > (heim.get('seit') or 0) else J._satz(heim['fehler']) if heim.get('fehler') and not heim.get('laeuft') and v.get('zustand') == 'Alarm' else ''),
                laser=dict(an=bool(la.get('an')), min=max(1, round((la.get('rest_s') or 0) / 60)) if la.get('an') else 0, probe='Probe einsetzen' in str(la.get('grund')), fragt=la.get('fragt') is True, geht=not la.get('grund')) if da else None,          # (fragt: the mill still asks for another bit in place of the one in it; the user says that the probe is in, and then it goes on)
                unterlage=dict(platte=bool(unter.get('platte')), name=J._klar(platte.get('name') or ''), dicke=_zahl(platte.get('dicke_mm'), 1), id=liegt['id'] if liegt else '', nr=(liegt or {}).get('nr') or '') if unter else None, karte=_karte(bel == 'hoehenkarte'), kamera=bool(ha.get('kamera')) and verb != 'aus', zweite=F.zweite(None, False), jetzt=time.time())          # (the cameras: while it measures, the user watches from afar)


# ---------------------------------------------------------------- the towers
def turm(mid, datei):
    """a board that was turned over is found again by its towers: the 3D probe touches each, the later jobs start shifted by what it finds"""
    m, d = J._finde(mid, datei)
    x = J._frisch('/api/messen?mappe=%s&datei=%s' % (J.q(m['id']), J.q(datei)), .8, 8) or {}
    p, z, g = x.get('plan') or {}, x.get('zustand') or {}, x.get('gedreht') or {}
    e = z.get('ergebnis') or z.get('letzte')
    out = dict(mappe=m['id'], datei=datei, name=J._nn(d, m), titel=m.get('titel') or '', n=len(p.get('tuerme') or []), probleme=[J._satz(t) for t in p.get('probleme') or [] if 'gemessen wird nur bei' not in str(t)], lauf=_lauf(z, 'taster', 'turm', z.get('turm'), z.get('von')),
               erledigt=bool(d.get('erledigt')) or bool(z.get('ergebnis') and z['ergebnis'].get('ok')), geladen=[J._satz(g['fehler'])] if g.get('fehler') else [])
    if e:
        out['ergebnis'] = dict(ok=bool(e.get('ok')), referenz=e.get('art') == 'referenz', dx=_zahl(e.get('dx'), 3), dy=_zahl(e.get('dy'), 3), wann=J._wann(e.get('zeit')) if e.get('zeit') else '', grund=J._satz(e.get('grund')), grad=_zahl(e.get('drehung_grad'), 3),
                               rest=_zahl(e.get('rest_mm'), 3), tuerme=[[_zahl(a, 3), _zahl(b, 3)] for a, b in (q[:2] for q in e.get('abweichung') or [] if len(q) > 1)], hinweis=J._satz(e.get('hinweis')))
    out['weiter'] = J.weiter(m, datei, (J._status(4) or {}).get('lauf'))
    return out


# ---------------------------------------------------------------- what has been learned
BEREICH = (('H', 'Aufspannen'), ('W', 'Fräser'), ('K', 'Konstruktion'), ('M', 'Maschine'), ('P', 'Prüfen'), ('A', 'Anleitung'), ('S', 'Makera Studio'), ('F', 'FreeCAD'), ('N', 'Netz'), ('R', 'Rechnen'))


def regeln():
    l = F._leise('/api/regeln', 600, []) or []
    # (where a rule comes from is a note for whoever keeps them; its date is enough here)
    eins = lambda r: dict(t=str(r.get('titel') or '')[:200], x=str(r.get('text') or '')[:4000], q=next(iter(re.findall(r'\d{4}-\d\d-\d\d', str(r.get('quelle') or ''))), ''))
    datum = lambda x: '%d.%d.%s' % (int(x[8:]), int(x[5:7]), x[:4]) if x else ''
    out = [dict(id=k, t=t, l=[dict(eins(r), q=datum(eins(r)['q'])) for r in l if str(r.get('id'))[:1] == k]) for k, t in BEREICH]
    return [g for g in out if g['l']]


# ---------------------------------------------------------------- the user's taps
def tat(was, d):
    out = {}
    if was == 'heim_halt':          # (it stops at the end of the step it is in: two seconds at most)
        _sanft['halt'] = True
        return dict(ok=True, fahren=stand())
    if _sanft['laeuft'] and was != 'gelernt':
        raise ValueError('Sie fährt gerade %s.' % _sanft['wohin'])
    if was == 'gelernt':
        t = ' '.join(str(d.get('text') or '').split())
        if len(t) < 10:
            raise ValueError('Sag es in einem ganzen Satz.')
        J._frag('POST', '/api/erkenntnis', dict(text=t[:4000], projekt='', beleg='vibeFab'), 15)
        return dict(ok=True)
    if was == 'tippen':          # one step: the axis and how far
        a, w = str(d.get('achse') or ''), d.get('weg')
        if a not in WEG or isinstance(w, bool) or not isinstance(w, (int, float)) or not .01 <= abs(w) <= WEG[a]:
            raise ValueError('Diesen Schritt gibt es nicht.')
        r = J._frag('POST', '/api/fraese/tippen', dict(achse=a, weg=w), 15) or {}
        if _zahl(r.get('weg')) is not None and abs(r['weg']) < abs(w) - .005:          # (the end of its way, or the probe goes down only a little at a time)
            out['kurz'] = _zahl(r['weg'])
    elif was == 'a_auf':
        if d.get('ziel') not in (0, 90, 180, 270) or isinstance(d.get('ziel'), bool):
            raise ValueError('Diesen Winkel gibt es hier nicht.')
        J._frag('POST', '/api/fraese/a', dict(art='auf', ziel=d['ziel']), 15)
    elif was == 'a_null':
        J._ja(d)
        J._frag('POST', '/api/fraese/a', dict(art='null'), 20)
    elif was == 'heim':
        J._ja(d)
        heim(d.get('suchen') is True)
    elif was == 'zum_loch':
        J._ja(d)
        zum_loch(str(d.get('loch') or '')[:10])
    elif was == 'laser':
        # (With the probe in and the button dead, the button has to be pressable and ask whether the probe is in, yes or no. From the yes on, the mill counts the probe as in:
        # the dot goes on, and it stops as soon as the probe touches something)
        J._frag('POST', '/api/fraese/probe-laser', dict(dict(an=d.get('an') is True), **(dict(drin=True) if d.get('an') is True and d.get('drin') is True else {})), 15)
    elif was == 'unterlage':
        J._ja(d)
        if type(d.get('platte')) is not bool:
            raise ValueError('Liegt die Platte drauf oder nicht?')
        J._frag('POST', '/api/unterlage', dict(platte=d['platte']), 15)
        J.TIEFE.geloest()
        J._plaene.clear()          # (a plan for a start that was made before is no plan any more)
    elif was == 'karte':
        J._ja(d)
        J._frag('POST', '/api/opferplatte/vermessen', dict(bestaetigt=True), 15)
    elif was == 'karte_stopp':
        J._frag('POST', '/api/opferplatte/stopp', {}, 10)
    elif was in ('tuerme', 'ohne'):
        J._ja(d)
        m, j = J._finde(str(d.get('mappe') or '')[:300], str(d.get('datei') or '')[:200])
        if was == 'tuerme':
            J._frag('POST', '/api/messen/start', dict(mappe=m['id'], datei=j['datei'], bestaetigt=True), 20)
        else:          # (it goes on without the correction: the later jobs start at the old corner)
            J._frag('POST', '/api/mappe/extern', dict(mappe=m['id'], datei=j['datei'], aktion='erledigt'), 20)
            F._vergiss('/api/mappen')
    elif was == 'tuerme_stopp':
        J._frag('POST', '/api/messen/stopp', {}, 10)
    elif was == 'drin':          # what it asked for is in the spindle: only when it really asks
        J._ja(d)
        q = J._frisch('/api/opferplatte', 0, 8) if not d.get('mappe') else J._frisch('/api/messen?mappe=%s&datei=%s' % (J.q(str(d['mappe'])[:300]), J.q(str(d.get('datei'))[:200])), 0, 8)
        z = (q or {}).get('zustand' if d.get('mappe') else 'lauf') or {}
        if not z.get('laeuft') or z.get('schritt') != ('taster' if d.get('mappe') else 'probe'):
            raise ValueError('Die Fräse fragt gerade nicht danach.')
        J._frag('POST', '/api/fraese/befehl', dict(art='wechsel_ok'), 12)
    else:
        raise ValueError('Das gibt es hier nicht.')
    F._vergiss('/api/status', '/api/fraese/home', '/api/opferplatte', '/api/unterlage', *[w for w in list(F._merk) if re.match(r'/api/messen\?', w)])
    return dict(out, fahren=stand())

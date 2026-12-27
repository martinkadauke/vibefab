"""vibeFab: what the machines have to tell the owner. When a print is finished and needs to be taken out, opening the printer's door tells Fab the notice can go. Otherwise the user can dismiss it with an x.

  waechter()         one thread, started with the server: looks at printer, mill and uploads and compares with the look before. While the mill does anything it looks twice a second, and what it sees goes to every
                     open page at once (werkstatt_ruf.py)
  offen(), weg(id)   the open notices, worst first, for the start page and the workshop; the user's x
  drucker()          the printer as the pages show it: over vibeFab's own line (werkstatt_x2d_netz), else through Home Assistant
  _druck_vorbei(x)   THE place where the end of a print arrives, once each: {datei, projekt, pfad, beginn, ende, erfolg, grund}; kept in drucke()

The steps (drucker_schritt, fraese_schritt, laden_schritt) get the memory of one machine and a look at it, nothing else: they can be tried with
recorded looks. What they want to say goes into a Buch: every matter once (key), one open notice per matter (tag: a newer one takes the older one's
place, on the phone too), and werkstatt_push carries it out. A notice that asks something of the user or tells of a fault (stufe achtung, stopp) also stands in the strip at the top of every page, the moment it
is there; the phone may get it later (warte) or not at all (stumm). kurz, klein: its words for the strip.
  When something is NOT said: the user did it personally (stopped at the printer, started a job a minute ago, is looking at the upload); the machine does
  it alone (the chain confirms its own tool change); it is only passing by (a warning that is gone at the next look). After a restart of the
  server the memory goes on where it was; after a gap longer than LUECKE the first sight of a machine only shows what stands open (leise), and
  the phone stays quiet."""
import datetime
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import quote

import werkstatt_fraeser as FR
import werkstatt_halt as HA
import werkstatt_lage as LAGE
import werkstatt_ruf as RUF
import werkstatt_x2d_codes as C

DATA = Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')) / 'werkstatt'
DATEI, DRUCKE = DATA / 'meldungen.json', DATA / 'x2d_drucke.json'
TAKT, LUECKE, WEG_NACH = 15, 900, 600          # (s) between two looks; a gap that still counts as none; a working machine nobody can reach
ZIEL = {'drucker': '/werkstatt#druck', 'fraese': '/werkstatt#bedienen'}
DRUCKT, FRAEST = ('druckt', 'pause'), ('gestartet', 'laeuft', 'pause')
RANG = {'stopp': 0, 'achtung': 1, 'info': 2}
_lock = threading.RLock()
_z = {'d': None, 'geschrieben': 0, 'leise': None, 'an': False, 'drucker': 0, 'ab': 0, 'rege': False, 'druckt': False}


class Buch:
    """the open notices and what has been said already; schick(notice) gets every new one, unless it is only to be seen (leise)"""
    def __init__(self, offen=(), gesagt=None, schick=None):
        self.offen, self.gesagt, self.schick = [x for x in offen if isinstance(x, dict) and x.get('id')], dict(gesagt or {}), schick or (lambda x: None)
        self.vorbei = lambda x: None          # (gets every print that is over)
        self.steht = lambda x: None          # (gets every milling job that stopped by a fault)

    def neu(self, key, t, maschine, art, stufe, titel, text='', tag='', eilig=False, leise=False, seit=None, ziel='', warte=0, stumm=False, **mehr):
        """warte: the phone gets it only when it still stands after so many seconds; stumm: never"""
        if key in self.gesagt:
            return None
        self.gesagt[key] = round(t)
        for k in sorted(self.gesagt, key=self.gesagt.get)[:-300]:
            del self.gesagt[k]
        tag = tag or maschine
        self.zu(lambda x: x['tag'] == tag)
        x = dict(id=secrets.token_hex(6), t=round(t), seit=seit or t, maschine=maschine, art=art, stufe=stufe, titel=FR.schnitt(titel, 90), text=FR.schnitt(text, 260), ziel=ziel or ZIEL[maschine], tag=tag, eilig=eilig, **mehr)
        self.offen.append(x)
        if warte > 0 and not leise and not stumm:
            x['push'] = t + warte
        elif not leise and not stumm:
            self.schick(x)
        return x

    def faellig(self, t):
        """what still stands after its time goes to the phone now -> did any?"""
        l = [x for x in self.offen if x.get('push') and t >= x['push']]
        for x in l:
            x['push'] = 0
            self.schick(x)
        return bool(l)

    def zu(self, wahl):
        """closes every notice for which wahl(notice) holds"""
        self.offen = [x for x in self.offen if not wahl(x)]

    def wort(self, wahl, titel, text):
        """an open notice says something else by now; the phone does not ring again"""
        for x in self.offen:
            if wahl(x):
                x.update(titel=FR.schnitt(titel, 90), text=FR.schnitt(text, 260))


def _satz(*t):
    return ' · '.join(x for x in t if x)


def _komma(*t):
    return ', '.join(x for x in t if x)


# ---------------------------------------------------------------- the printer
EIGEN = re.compile(r'\d\d-([A-Za-z0-9]+)-[A-Z0-9]+(?:-\w+?)?(?:_(\w+))?')
SYSTEM = re.compile(r'(drying)|auto_cali|calibrat|^cali_', re.I)
# why it pauses, by the step it stands in, where it gives no error number
HALT = {5: '0300_8001', 6: '0300_8004', 16: '0300_8013', 17: '0300_8005', 20: '0300_8008', 21: '0300_8009', 23: '0300_800C', 26: '0700_801B', 27: '0300_8010', 28: '0300_8018', 30: '0300_8001', 32: '0300_8014',
        33: '0300_800B', 34: '0300_8002', 35: '0300_8016'}


def teil(name):
    """a print's name -> (what it is, its project). His own files are called NN-Teil-MAT[-Zusatz]_Projekt; others keep their name, shortened"""
    n = re.sub(r'(\.stl)?(\.gcode)?(\.3mf)?$', '', str(name or ''), flags=re.I).strip()
    m = EIGEN.fullmatch(n)
    if not m:
        return n[:60] or 'Der Druck', ''
    import werkstatt_worte
    worte = lambda s: werkstatt_worte.umlaute(re.sub(r'(?<=[a-zäöüß0-9])(?=[A-ZÄÖÜ])', ' ', s or '').replace('_', ' ').strip())
    return worte(m[1]), worte(m[2])


def _grund(d, t):
    """the best words for why the printer stands: its error number, one of its warnings (they know the slot), or the step it stopped in"""
    f = d.get('fehler') or (d.get('fehler_zuletzt') if t - (d.get('fehler_t') or 0) < 180 else '') or HALT.get(d.get('schritt'), '')
    k = C.klartext(f)
    if not k['titel'] or not k['bekannt'] or k['art'] == 'leer':
        l = [x for x in map(C.klartext, d.get('hms') or []) if x['bekannt'] and x['stufe'] in ('stopp', 'achtung') and (k['art'] != 'leer' or x['art'] == 'leer')]
        return l[0] if l else k
    return k


def _ende(b, alt, d, t, war_weg):
    """the print of the look before is over: good, broken off, or cut off when the power went"""
    if SYSTEM.search(alt.get('name') or ''):          # (drying, calibrating: no prints)
        return
    fertig, k = d.get('fertig_t') or 0, _grund(d, t)
    gut = d['z'] == 'fertig' or fertig > (alt.get('start') or t)
    b.vorbei(dict(name=alt.get('name') or '', beginn=alt.get('beginn'), ende=round(fertig if gut and fertig else war_weg if war_weg and not gut else d.get('z_t') or t), erfolg=gut,
                  grund='' if gut or k['art'] == 'selbst' or not k['bekannt'] else k['titel'], art='' if gut else 'weg' if war_weg else k['art'] if k['bekannt'] else 'unbekannt'))


def drucker_schritt(b, m, d, t, leise=False):
    """d: {an, z, name, auftrag, fehler, fehler_zuletzt, fehler_t, hms, schritt, tuer_t, z_t, fertig_t, seit}; None: there is no way to see the printer"""
    if d is None:
        return
    alt = dict(m)
    lief = alt.get('z') in DRUCKT
    if not d.get('an'):
        m['weg'] = m.get('weg') or t
        if t - m['weg'] >= 60:          # (what it warned of is not known any more)
            b.zu(lambda x: x['maschine'] == 'drucker' and x['art'] == 'hms')
        if lief and t - m['weg'] >= WEG_NACH:
            b.neu('x2d|weg|%s|%d' % (m.get('lauf'), m['weg']), t, 'drucker', 'weg', 'achtung', 'Der Drucker antwortet nicht mehr', '%s lief gerade, seit %s kein Kontakt' % (teil(m.get('name'))[0], time.strftime('%H:%M', time.localtime(m['weg']))),
                  tag='x2d', leise=leise)
        return
    war_weg, m['weg'] = m.get('weg'), None
    trocknet = (d.get('ams') or {}).get('trocknet')
    if trocknet is not None:
        if m.get('trocknet') and not trocknet:
            b.neu('x2d|trocken|%d' % t, t, 'drucker', 'geschafft', 'info', 'Das Filament im AMS ist trocken', tag='x2d-ams', leise=leise)
        m['trocknet'] = trocknet
    b.zu(lambda x: x['tag'] == 'x2d' and x['art'] == 'weg')
    z, laeuft = d['z'], d['z'] in DRUCKT
    # (another job although one was running: a print straight after the other. In the first two minutes it is the same one, whose name came a moment late)
    neu = laeuft and (not lief or bool(alt.get('auftrag') and d.get('auftrag') and d['auftrag'] != alt['auftrag'] and t - (alt.get('start') or 0) >= 120))
    if lief and (neu or not laeuft):
        _ende(b, alt, d, t, war_weg)
    if neu:          # (what was said about the one before is settled)
        anfang = d.get('z_t') or t
        m.update(start=t, beginn=round(anfang) if anfang - (d.get('seit') or 0) > 5 else None, pause=None, grund=None, lauf='%s|%d' % (d.get('auftrag') or '', t))          # (found printing when the line came up: nobody saw it begin)
        b.zu(lambda x: x['tag'] == 'x2d' or (x['maschine'] == 'drucker' and x['art'] == 'geladen'))
    m['z'] = z
    m.update({k: d[k] for k in ('name', 'auftrag') if d.get(k)})
    was, projekt = teil(m.get('name'))
    k, ende = _grund(d, t), d.get('z_t') or t

    if lief and (z == 'fertig' or (z == 'bereit' and (d.get('fertig_t') or 0) > (m.get('start') or t))):          # (somebody may confirm the end at its display between two looks)
        s = SYSTEM.search(m.get('name') or '')
        if s:
            b.neu('x2d|fertig|%s' % m.get('lauf'), t, 'drucker', 'geschafft', 'info', 'Das Filament ist trocken' if s[1] else 'Die Kalibrierung ist fertig', tag='x2d', leise=leise)
        elif (d.get('tuer_t') or 0) <= ende:          # (else the door has already been opened)
            b.neu('x2d|fertig|%s' % m.get('lauf'), t, 'drucker', 'fertig', 'info', was + ' ist fertig', _satz('Hol den Druck aus dem Drucker', projekt), tag='x2d', eilig=True, leise=leise, seit=ende, druck=m.get('name') or '')
    elif z == 'abbruch' and lief and k['art'] != 'selbst':
        b.neu('x2d|abbruch|%s' % m.get('lauf'), t, 'drucker', 'abbruch', 'stopp' if k['titel'] else 'achtung', was + ' ist abgebrochen', _satz(k['titel'] if k['bekannt'] else '', k['tun'] or 'Am Drucker nachsehen'), tag='x2d', leise=leise, seit=ende, klein=k['titel'] if k['bekannt'] and k['titel'] else k['tun'] or 'Am Drucker nachsehen')
    elif z == 'bereit' and lief and war_weg:
        b.neu('x2d|abbruch|%s' % m.get('lauf'), t, 'drucker', 'abbruch', 'stopp', was + ' ist nicht fertig geworden', 'Der Drucker war zwischendurch aus', tag='x2d', leise=leise, seit=ende)

    if z == 'pause':
        m['pause'] = m.get('pause') or t
        if k['titel'] and k['bekannt']:
            m['grund'] = k['code']
        elif m.get('grund'):          # (it names the reason for a moment only; the pause goes on)
            k = C.klartext(m['grund'])
        if k['art'] != 'selbst' and (k['titel'] or t - m['pause'] >= 3 or leise):          # (the reason comes a moment after the pause: the phone waits for it)
            b.zu(lambda x: x['maschine'] == 'drucker' and x['art'] == 'hms' and x['titel'] == k['titel'])
            b.neu('x2d|pause|%s|%d|%s' % (m.get('lauf'), m['pause'], k['art'] or k['code']), t, 'drucker', 'pause', 'stopp' if k['stufe'] == 'stopp' else 'achtung', k['titel'] or 'Der Druck hält an',
                  '%s %s' % (was, 'wartet. ' if k['art'] == 'geplant' else 'hält an. ') + (k['tun'] or 'Am Drucker nachsehen'), tag='x2d', leise=leise, warte=0 if k['titel'] else 20 - (t - m['pause']), kurz=k['titel'] or 'Der Druck hält an', klein=k['tun'] or 'Am Drucker nachsehen')
    else:
        m['pause'] = m['grund'] = None
        b.zu(lambda x: x['tag'] == 'x2d' and x['art'] == 'pause')

    hms, da = m.setdefault('hms', {}), d.get('hms') or []
    for c in [c for c in hms if c not in da]:
        b.zu(lambda x: x['tag'] == 'x2d-' + c)
        if t - hms[c]['da'] > 43200:          # (the same number again within half a day is not said again)
            del hms[c]
    for c in da:
        e = hms.setdefault(c, dict(t=t, da=t, gesagt=False))
        e['da'] = t
        if e['gesagt']:
            continue
        h = C.klartext(c)
        if not h['stufe'] or (h['stufe'] == 'info' and not h['bekannt']) or z == 'pause':          # (in a pause it is the reason, and that has its own notice)
            e['gesagt'] = True
        elif leise or (t - e['t'] >= 10 and t - (d.get('seit') or 0) >= 60):          # (at switching on it warns of things that are gone a moment later)
            e['gesagt'] = True
            b.neu('x2d|hms|%s|%d' % (c, e['t']), t, 'drucker', 'hms', h['stufe'], h['titel'], _satz(h['tun'], was if laeuft else ''), tag='x2d-' + c, leise=leise, klein=h['tun'])

    b.zu(lambda x: x['maschine'] == 'drucker' and x['art'] in ('fertig', 'abbruch') and (d.get('tuer_t') or 0) > x['seit'])          # (the door moved after the end: the user was there)


def laden_schritt(b, eintraege, geschaut, t, leise=False):
    """vibeFab's own uploads to the printer. geschaut(name): a page is showing this one right now, so the user knows"""
    offen, code = set(), False
    for e in eintraege:
        tag, was = 'x2d-laden-' + e['id'], teil(e['name'])[0]
        if e['z'] == 'fehler':
            key, art = 'x2d|laden|%s|%d' % (e['id'], e.get('ende') or 0), ('upload', 'achtung', was + ' ist nicht auf dem Drucker', e['text'])
        elif e['z'] == 'code' and not code:          # (one is enough, however many wait)
            code, tag = True, 'x2d-laden-code'
            key, art = 'x2d|code|' + e['id'], ('upload', 'achtung', 'Der Drucker will seinen Code', was + ' wartet darauf')
        elif e['z'] == 'da' and e.get('statt') and t - (e.get('ende') or 0) < LUECKE:          # (a newer version went there by itself: the user should know that the old one is gone)
            key, art = 'x2d|geladen|' + e['id'], ('geladen', 'info', was + ': neue Fassung auf dem Drucker', 'Die alte ist weg. Start am Drucker')
        elif e['z'] == 'da' and (e.get('gewartet') or 0) >= 120 and t - (e.get('ende') or 0) < LUECKE:          # (it waited for the printer: the user may be elsewhere by now)
            key, art = 'x2d|geladen|' + e['id'], ('geladen', 'info', was + ' liegt auf dem Drucker', 'Start am Drucker')
        else:
            continue
        offen.add(tag)
        if geschaut(e['name']):
            b.gesagt.setdefault(key, round(t))
        else:
            b.neu(key, t, 'drucker', *art, tag=tag, leise=leise, druck=e['name'])
    b.zu(lambda x: x['art'] == 'upload' and x['tag'].startswith('x2d-laden-') and x['tag'] not in offen)


# ---------------------------------------------------------------- the mill (vibemill's /api/status)
BRUCH = re.compile(r'Angehalten: \W*(T\d+) ist (insgesamt )?([\d,.]+) mm (kürzer|länger)')
WARNT = re.compile(r'^⚠\S*\s*(T\d+ ist .*? mm (?:kürzer|länger))\b.*?(?:– ([^?(]+)|$)')


def fraese_schritt(b, m, f, t, leise=False):
    """f: a look (fraese_blick), None when vibemill does not answer"""
    alt = dict(m)
    lief = alt.get('status') in FRAEST
    meine = lambda *a: (lambda x: x['tag'] == 'cnc' and x['art'] in a)
    if lief and (not f or (f['status'] in FRAEST and not f['frisch'] and f['verbindung'] != 'belegt')):
        m['weg'] = m.get('weg') or t
        if t - m['weg'] >= WEG_NACH:
            b.neu('cnc|weg|%s|%d' % (alt.get('lauf'), m['weg']), t, 'fraese', 'weg', 'achtung', 'Die Fräse antwortet nicht mehr' if f else 'Der Fräsdienst antwortet nicht mehr',
                  '%s lief gerade, seit %s kein Kontakt' % (alt.get('titel') or 'Ein Job', time.strftime('%H:%M', time.localtime(m['weg']))), tag='cnc', leise=leise)
    elif f:
        m['weg'] = None
        b.zu(meine('weg'))
    if not f:
        return
    if not f['titel'] and f['mappe'] == alt.get('mappe'):          # (without power the page's reading has no name for it)
        f = dict(f, titel=alt.get('titel') or '')
    laeuft, neu = f['status'] in FRAEST, f['status'] in FRAEST and (not lief or f['lauf'] != alt.get('lauf'))
    job = lambda nr, von: 'Job %s von %s' % (nr, von) if nr and von else 'Der Job'
    if neu and lief and f['mappe'] == alt.get('mappe') and f['datei'] != alt.get('datei') and (alt.get('rest') or 0) < 300 and alt.get('rest') is not None:          # (the chain was quicker than the looks)
        b.neu('cnc|fertig|%s' % alt.get('lauf'), t, 'fraese', 'fertig', 'info', job(alt.get('nr'), alt.get('gesamt')) + ' ist fertig', _satz(f['titel'], job(f['nr'], f['gesamt']) + ' läuft schon'), tag='cnc', leise=leise)
    if neu:
        m.update(start=f['start'] or t, wechsel=None, pause=None, halt=None, strom=None, steht=f['steht'])
        b.zu(lambda x: x['tag'] in ('cnc', 'cnc-kette'))
    m.update({k: f[k] for k in ('status', 'lauf', 'mappe', 'datei', 'titel', 'nr', 'gesamt', 'rest')})
    wo = _satz(f['titel'], job(f['nr'], f['gesamt']) if f['nr'] and f['gesamt'] else f['name'])
    if f['status'] in ('frei', 'bereit'):          # (the user ended the run or laid the next job ready: the user was there)
        b.zu(lambda x: x['tag'] in ('cnc', 'cnc-kette') and x['art'] not in ('wechsel', 'stoerung') and x['t'] < t)          # (those two know themselves when they are over)

    if f['vorbei']:          # (its card at the mill has left: the notice goes with it, so a long-finished job does not linger)
        b.zu(FERTIG)
    elif f['status'] == 'fertig' and f['datei'] == alt.get('datei') and (lief or f.get('steht_fertig')):
        if lief and not f.get('steht_fertig'):          # (it is at something else already: what comes next is not known in this moment, the next look says it)
            titel, text = job(f['nr'], f['gesamt']) + ' ist fertig', f['titel']
        elif f['danach'] or f['wartet'] or f['frage']:
            titel, text = job(f['nr'], f['gesamt']) + ' ist fertig', _satz(f['titel'], 'Der nächste startet von selbst' if f['kette'] else 'Als Nächstes: ' + f['danach'] + f['danach_mit'] if f['danach'] else 'Neue Fassung: neues oder gleiches Brett?' if f['frage'] else 'Der nächste wird noch gerechnet')
        else:
            titel, text = (f['titel'] or 'Das Werkstück') + ' ist fertig', 'Alle %s Jobs sind durch' % f['gesamt'] if (f['gesamt'] or 0) > 1 and not f['aus'] else ''
        if lief:
            b.neu('cnc|fertig|%s' % f['lauf'], t, 'fraese', 'fertig', 'info', titel, text, tag='cnc', eilig=not f['kette'], leise=leise, schau=f.get('schau'))
        else:          # (what comes next may change while it stands there: a job left out, the board to be touched off first. It once kept naming a job that had just been left out)
            b.wort(lambda x: x['tag'] == 'cnc' and x['art'] == 'fertig', titel, text)

    # its power is gone in the middle of a job
    if laeuft and f['strom'] is False:
        m['strom'] = m.get('strom') or t
        if t - m['strom'] >= 10:
            b.neu('cnc|strom|%s|%d' % (f['lauf'], m['strom']), t, 'fraese', 'strom', 'stopp', 'Die Fräse hat keinen Strom', _satz(wo, 'Der Job ist unterbrochen'), tag='cnc', leise=leise)
    else:
        m['strom'] = None
        b.zu(meine('strom'))

    # a fault, or the watch over the bit's length. (While no job runs it only stands on the page: the user is at the machine)
    if f['halt'] and (laeuft or f['frisch']):
        if (m.get('halt') or [None])[0] != f['halt_nr']:
            m['halt'] = [f['halt_nr'], t]
        (titel, tun), warte = f['worte'], LAGE.STOPP.get(f['halt_nr'], (0, 0, 0))[2]
        g = f.get('halt_warum') or {}
        if g.get('zeilen') and f['halt_nr'] in (1, 3, 21):          # (why, right on the phone. What the program has stopped by itself the user does not know of: that rings at once)
            titel, tun, warte = g['titel'] or titel, ' '.join(g['zeilen'][:2]), 0 if g['wer'] == 'programm' else warte
        bruch = f.get('bruch') if laeuft else None
        if bruch:
            titel, tun, warte = {'kürzer': 'Fräser abgenutzt?' if bruch[1] else 'Fräser gebrochen?', 'länger': 'Fräser verrutscht?'}[bruch[3]], '%s ist %s mm %s. Spitze ansehen' % (FR.satz(bruch[0], f.get('bits')), bruch[2], bruch[3]), 0
        neues = b.neu('cnc|halt|%s|%s|%d' % (f['lauf'], f['halt_nr'], m['halt'][1]), t, 'fraese', 'stoerung', 'stopp', titel if bruch or f['halt_nr'] == 1 else 'Fräse steht: ' + titel, _satz(tun, wo if laeuft else ''), tag='cnc', leise=leise, warte=warte, stumm=not laeuft, kurz=titel, klein=tun)
        if neues and laeuft and not leise:
            b.steht(dict(mappe=f['mappe'], datei=f['datei'], projekt=f.get('projekt') or '', name=f['name'], titel=f['titel'], halt=f['halt_nr'], grund=titel, bruch=[bruch[0], bruch[2]] if bruch and bruch[3] == 'kürzer' else None,
                         stelle=f.get('stelle') or '', prozent=f.get('prozent'), lief=max(0, t - f['start']) if f['start'] else 0))
    elif f['frisch'] or not laeuft:
        m['halt'] = None
        b.zu(meine('stoerung'))
    if laeuft and f.get('warnt') and f['warnt'][0] > max(m.get('warnt') or 0, m.get('start') or 0):
        m['warnt'] = f['warnt'][0]
        b.neu('cnc|warnt|%d' % f['warnt'][0], t, 'fraese', 'bit', 'achtung', 'Sieh den Fräser an', _satz(FR.satz(f['warnt'][1], f.get('bits')), wo), tag='cnc-bit', leise=leise)
    if not laeuft:
        b.zu(lambda x: x['tag'] == 'cnc-bit')

    # its spindle gets hot (two looks in a row): at 70 °C it would stop by itself, in the middle of the job
    warm = f.get('warm') or {}
    if warm.get('stufe') == 'heiss':
        m['heiss'] = m.get('heiss') or t
        if t - m['heiss'] >= TAKT - 1 or leise:
            b.neu('cnc|heiss|%d' % m['heiss'], t, 'fraese', 'waerme', 'achtung', 'Die Spindel wird heiß', _satz('%d °C, bei 70 °C hält die Fräse von selbst an. Ist der Lüfter frei?' % warm['grad'], wo), tag='cnc-waerme', leise=leise)
    elif not warm.get('stufe'):
        m['heiss'] = None
        b.zu(lambda x: x['tag'] == 'cnc-waerme')

    # it waits: for a tool (also while it measures the board before a job: vibemill counts none as running then), for the user's word at a planned stop
    w = f['wechsel'] if (laeuft or f['misst']) and not f['halt'] else None
    if w:
        kennung = '%s|%s' % (f['misst'] or f['lauf'], w['T'])
        if (m.get('wechsel') or [None])[0] != kennung:
            m['wechsel'] = [kennung, t]
        da, x = t - m['wechsel'][1], w['fraeser']          # (the user finds it by the color of its box: it stands in the first line, on the phone's lock screen too)
        if not f['kette_selbst'] or da >= 25 or leise:          # (the chain confirms the tool it has measured by itself)
            titel = _komma(FR.bitte(x, w['nach']), x['wort'] if not w['nach'] else '')
            b.neu('cnc|wechsel|%s|%d' % (kennung, m['wechsel'][1]), t, 'fraese', 'wechsel', 'achtung', titel, _satz(x['lang'] if x['art'] == 'fraeser' else '', wo), tag='cnc', leise=leise,
                  warte=0 if f['kette_selbst'] else 120 - da if f['misst'] or t - (m.get('start') or 0) < 180 and not f['kette'] else 0, fraeser=x, kurz=titel, klein=x['name'] if x['art'] == 'fraeser' else '')          # (right after a start the user is standing at the machine: the phone waits)
    else:
        m['wechsel'] = None
        b.zu(meine('wechsel'))
    if f['status'] == 'pause' and not w and not f['halt']:
        m['pause'] = m.get('pause') or t
        da = t - m['pause']
        geplant = bool(f['steht']) and f['steht'] != m.get('steht')          # (a stop written into the job: vibemill notes each one)
        mitten = f['frisch'] and f['zustand'] == 'Bereit' and not f['auftrag']          # (so it is for a moment at the end of every job: only what stays counts)
        if geplant or da >= (20 if mitten else 2) or leise:
            seit = 'seit %s' % time.strftime('%H:%M', time.localtime(m['pause']))
            titel, text = ('Der Job ist stehen geblieben', 'Die Fräse ist frei, das Programm nicht zu Ende') if mitten else ('Die Fräse wartet auf Dich', f['steht_text'] if geplant else 'Pause ' + seit)
            b.neu('cnc|pause|%s|%s%s' % (f['lauf'], f['steht'] if geplant else round(m['pause']), '|frei' if mitten else ''), t, 'fraese', 'pause', 'achtung', titel, _satz(text, wo), tag='cnc', leise=leise, warte=0 if geplant else (30 if mitten else 120) - da,
                  kurz=titel if mitten else f['steht_text'] or titel if geplant else 'Fräse: Pause', klein='' if mitten else 'Dann weiter' if geplant and f['steht_text'] else '' if geplant else seit)
    else:
        m['pause'] = None
        b.zu(meine('pause'))
        if f['status'] == 'laeuft':
            m['steht'] = f['steht']

    # what stands in the way of the next job. Only on the page: the user will be at the mill when starting it
    frei, vor = not laeuft and not w and not f['halt'], []
    if frei and f.get('heim'):
        vor.append(('cnc-heim', 'cnc|heim|%d' % f['heim']['t'], 'heim', 'Die Fräse weiß nicht, wo sie steht', 'Erst nach Hause fahren lassen', 0))
    if frei and f.get('misslungen'):          # (that one the user does hear about: the measuring before a job takes minutes, and the user may have gone)
        n = f['misslungen']
        vor.append(('cnc-start', 'cnc|start|%d' % n['t'], 'start', 'Nicht gestartet' if n['art'] == 'start' else 'Messung nicht fertig', _satz(n['name'], n['text']), 60))
    if frei and f.get('brett'):
        vor.append(('cnc-brett', 'cnc|brett|%s' % f['brett']['id'], 'brett', 'Neues oder gleiches Brett?', f['brett']['titel'], 0))
    for tag, key, art, titel, text, warte in vor:
        b.neu(key, t, 'fraese', art, 'achtung', titel, text, tag=tag, leise=leise, warte=warte, stumm=not warte)
    b.zu(lambda x: x['tag'] in ('cnc-heim', 'cnc-start', 'cnc-brett') and x['tag'] not in [v[0] for v in vor])

    # the chain that starts the next job by itself has stopped doing so
    if alt.get('kette') and not f['kette'] and f['kette_grund']:
        b.neu('cnc|kette|%s|%d' % (f['mappe'], t), t, 'fraese', 'kette', 'achtung', 'Der nächste Job startet nicht von selbst', f['kette_grund'], tag='cnc-kette', leise=leise)
    m['kette'] = f['kette']
    offen = set()
    for i, name, text in f['fehler']:
        offen.add('cnc-laden-' + i)
        b.neu('cnc|laden|%s|%s' % (i, text[:40]), t, 'fraese', 'upload', 'achtung', name + ' ist nicht auf der Fräse', text, tag='cnc-laden-' + i, leise=leise)
    b.zu(lambda x: x['tag'].startswith('cnc-laden-') and x['tag'] not in offen)


# ---------------------------------------------------------------- the looks
def _iso(s):
    try:
        return datetime.datetime.fromisoformat(str(s)).timestamp()
    except ValueError:
        return 0


_ha = {'tuer': None, 't': 0}


def _drucker_ha():
    """the printer through Home Assistant, where that is the only way: only what a look needs. Its door sensor comes with the integration, under the same prefix"""
    import werkstatt_geraete as G
    cfg = G._cfg()
    d = cfg.get('drucker') or {}
    p = d.get('praefix')
    if not p or not G._token():
        return None
    stamm = 'binary_sensor.' + p.split('.', 1)[-1]
    n = dict(z=p + 'print_status', name=p + 'task_name', hms=d.get('meldung') or stamm + 'hms_errors', fehler=stamm + 'print_error', tuer=d.get('tuer') or stamm + 'door')
    try:
        c = G._verbindung(cfg)
        try:
            z = {k: G._ruf(c, 'GET', '/api/states/' + quote(e)) or {} for k, e in n.items()}
        finally:
            c.close()
    except G.Fern:
        return dict(an=False)
    s = str(z['z'].get('state') or '').lower()
    if s in G.WEG or s == 'offline':
        _ha['tuer'] = None
        return dict(an=False)
    a = lambda k: z[k].get('attributes') or {}
    seit = z['tuer'].get('last_changed') if z['tuer'].get('state') in ('on', 'off') else None          # (opened and closed between two looks still changes this)
    if seit and _ha['tuer'] and seit != _ha['tuer']:
        _ha['t'] = _iso(seit)
    _ha['tuer'] = seit
    return dict(an=True, z={'running': 'druckt', 'printing': 'druckt', 'prepare': 'druckt', 'slicing': 'druckt', 'init': 'druckt', 'pause': 'pause', 'paused': 'pause', 'finish': 'fertig', 'finished': 'fertig',
                            'failed': 'abbruch'}.get(s, 'bereit'), name=str(z['name'].get('state') or '') if z['name'].get('state') not in G.WEG else '', auftrag=str(z['name'].get('state') or ''),
                fehler=str(a('fehler').get('code') or '') if z['fehler'].get('state') == 'on' else '', hms=[str(v).replace('HMS_', '') for k, v in a('hms').items() if re.fullmatch(r'\d+-Code', k)] if z['hms'].get('state') == 'on' else [],
                tuer_t=_ha['t'], z_t=_iso(z['z'].get('last_changed')))


def drucker_blick():
    import werkstatt_x2d_netz as X
    l = X.lage()
    return _drucker_ha() if l['grund'] in ('adresse', 'code', 'fremd') else l


def fraese_blick(kurz=False):
    """vibemill's status in the words of a step; raises when it does not answer. Names come from the page's own reading (werkstatt_fraese), so both say the same. kurz (the watcher, twice a second): GLEICH
    when nothing has happened since the look before"""
    import werkstatt_fraese as F
    import werkstatt_neustart
    if werkstatt_neustart.laeuft():          # (the user has ordered it: no word about a mill without power)
        raise ValueError('startet neu')
    import werkstatt_fraesjob as J
    s = J._frisch('/api/status', .3, 10)          # (what this look brings is what the pages show: it goes into the same store)
    kern, l = J.kern(s), s.get('lauf') or {}
    _z['rege'] = J.rege(s)
    if kurz and kern == _ganz['kern'] and time.time() - _ganz['t'] < 4:          # (only the percent moves)
        return GLEICH
    mappen = F._leise('/api/mappen', 45, []) or []
    j, m = F._jetzt(s, mappen), next((m for m in mappen if m.get('id') == l.get('mappe')), None) or {}
    ruht = l.get('status') not in FRAEST
    f = dict(fraese_aus(s, j, F._leise('/api/schlange', 10, {}), F.jobname), warm=F.waerme(), bits={b.get('t'): b for b in m.get('bits') or []}, heim=J.heim(s), misslungen=J.misslungen(s) if ruht else None,
             brett=dict(id=F.R.stempel(m), titel=m.get('titel') or '') if ruht and m and time.time() - (l.get('gestartet_um') or 0) < 43200 and F.R.frage(m, l) else None, jetzt=j, kern=kern)
    _ganz.update(kern=kern, t=time.time())
    return f


GLEICH, _ganz = object(), dict(kern=None, t=0)


def _mit(d):
    """what the user puts in for the job that comes: ' mit T2 Kugelfräser 3,175 × 10, blaue Dose', on a page with the color of its box (so the user knows which bit to insert)"""
    return ' mit ' + FR.marke(d['wz']) if d.get('wz') else ' mit dem Laser' if d.get('laser') else ''


def _namen_von(s):
    import werkstatt_fraesjob as J
    return J._namen_jetzt(s.get('lauf') or {})


def fraese_aus(s, j, schlange, jobname):
    l, v, h, k = s.get('lauf') or {}, s.get('verbindung') or {}, s.get('ha') or {}, s.get('kette') or {}
    w, n = l.get('wechsel_jetzt') or l.get('wechsel'), l.get('job') or {}
    w = w if isinstance(w, dict) else {'text': str(w)} if w else None
    datei, start = str(l.get('datei') or ''), l.get('gestartet_um') or 0
    steht = next((x for x in reversed(l.get('gepusht') or []) if str(x).startswith('steht|%s|' % datei)), '')
    zuruf = next((str(x.get('text')).split('wartet: ', 1)[1] for x in reversed(l.get('meldungen') or []) if ' Fräse wartet: ' in str(x.get('text'))), '')
    frisch = [x for x in v.get('meldungen') or [] if (x.get('zeit') or 0) > max(start, time.time() - 1800)]
    bruch, warnt = next((m.groups() for m in (BRUCH.search(str(x.get('text'))) for x in reversed(frisch)) if m), None), next(((x['zeit'], _satz(m[1], (m[2] or '').strip())) for x, m in ((x, WARNT.search(str(x.get('text')))) for x in reversed(frisch)) if m), None)
    grund = str(k.get('grund') or '') if k.get('stand') == 'angehalten' and 'hat die Kette beendet' not in str(k.get('grund')) else ''
    grund = re.sub(r'^[\w.-]+\.nc:? ', '', grund)
    ort = ' '.join('%s %s' % (a.upper(), ('%.2f' % v[a]).replace('.', ',')) for a in 'xyza' if isinstance(v.get(a), (int, float)))
    misst = '%s|%s' % (j.get('mappe'), j.get('datei')) if j.get('misst') else ''          # (it measures the board for the job that comes: vibemill still speaks of the last one)
    if misst:
        n, datei = dict(nr=j.get('nr'), gesamt=j.get('gesamt')), j.get('datei') or datei
    return dict(misst=misst, steht_fertig=j.get('z') == 'fertig', vorbei=l.get('status') == 'fertig' and j.get('z') == 'frei', worte=LAGE.worte(v) if v.get('halt') else ('', ''), halt_warum=HA.grund(s, _namen_von(s)), projekt=j.get('projekt') or '', stelle=ort, prozent=round(100 * (l['dauer_s'] - l['rest_s']) / l['dauer_s']) if l.get('dauer_s') and l.get('rest_s') is not None else None, status=l.get('status') or 'frei', mappe=l.get('mappe') or '', datei=datei, lauf='%s|%s|%d' % (l.get('mappe') or '', datei, start), start=start, titel=j.get('titel') or '', name=j.get('name') or jobname(datei),
                nr=n.get('nr'), gesamt=n.get('gesamt'), rest=l.get('rest_s'), danach=(j.get('danach') or {}).get('tun') or (j.get('danach') or {}).get('voll') or '' if (j.get('danach') or {}).get('z') != 'kommt' else '', danach_mit='' if (j.get('danach') or {}).get('tun') else _mit(j.get('danach') or {}), wartet=(j.get('danach') or {}).get('grund') or '' if (j.get('danach') or {}).get('z') == 'kommt' else '', frage=bool(j.get('frage')), aus=j.get('aus') or 0,
                schau=j.get('schau'), strom=h.get('steckdose_an'), frisch=bool(v.get('frisch')), verbindung=v.get('verbindung') or '', zustand=v.get('zustand') or '', auftrag=bool(v.get('auftrag_laeuft')),
                halt=str(v.get('halt') or ''), halt_nr=int(v.get('halt_grund') or 0), bruch=bruch, warnt=warnt,
                wechsel=dict(T=w.get('T'), fraeser=FR.fraeser(w.get('T'), w.get('kurz') or w.get('text'), w.get('dose')), nach=bool(w.get('nachmessen'))) if w else None,
                steht=steht, steht_text=zuruf.capitalize() if zuruf.isupper() else zuruf, kette=bool(k.get('aktiv')), kette_selbst=bool(k.get('aktiv') and k.get('bestaetigen')), kette_grund=grund[:1].upper() + grund[1:170],
                fehler=[(str(e.get('id')), jobname(e.get('datei')), str(e.get('meldung') or 'Hochladen ging nicht')[:170]) for e in (schlange or {}).get('eintraege') or [] if e.get('status') == 'fehler'])


# ---------------------------------------------------------------- the watcher and what it keeps
def _merk():
    if _z['d'] is None:
        try:
            d = json.loads(DATEI.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            d = {}
        _z['d'] = dict(t=d.get('t') or 0, drucker=d.get('drucker') or {}, fraese=d.get('fraese') or {}, buch=Buch(d.get('offen') or [], d.get('gesagt'), _schick))
        _z['d']['buch'].vorbei = _druck_vorbei
        _z['d']['buch'].steht = _fraese_steht
    return _z['d']


def _schreib(gleich=True):
    d = _merk()
    if not gleich and time.time() - _z['geschrieben'] < 60:
        return
    _z['geschrieben'] = time.time()
    _ablegen(DATEI, dict(t=round(d['t']), drucker=d['drucker'], fraese=d['fraese'], offen=d['buch'].offen, gesagt=d['buch'].gesagt))


def _ablegen(datei, d):
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = datei.with_name('%s.%x.tmp' % (datei.name, threading.get_ident()))
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, datei)


def drucke(seit=0):
    """the prints that are over, oldest first: [{datei, projekt, pfad, beginn, ende, erfolg, grund}]; the last 500"""
    try:
        l = json.loads(DRUCKE.read_text(encoding='utf-8')).get('drucke') or []
    except (OSError, ValueError, AttributeError):
        return []
    return [x for x in l if isinstance(x, dict) and (x.get('ende') or 0) > seit]


def _druck_vorbei(x):
    """A print is really over; this is called once for each. datei: with its extension, as the project has it; projekt, pfad: where vibeFab loaded it from ('' when it came another way); beginn: None when nobody saw it begin; erfolg: False also when the user stopped it. Kept first, then handed to the archive, which counts (werkstatt_archiv.druck_vorbei(x), if it has one), in a thread of its own: it may take its time. Never raises: the notices go on"""
    try:
        import werkstatt_x2d_netz as X
        e = dict(X.herkunft(x['name']), **{k: x[k] for k in ('beginn', 'ende', 'erfolg', 'grund')}, art=x.get('art') or '')
        with _lock:
            _ablegen(DRUCKE, dict(drucke=(drucke() + [e])[-500:]))
        print('meldungen: Druck vorbei: %s, %s' % (e['datei'][:80], 'fertig' if e['erfolg'] else 'abgebrochen'), flush=True)
    except Exception as f:
        print('meldungen: %s: %s' % (type(f).__name__, str(f)[:200]), flush=True)
        return

    def weiter():
        try:
            import werkstatt_archiv
            getattr(werkstatt_archiv, 'druck_vorbei', lambda e: None)(e)
        except ImportError:
            pass
        except Exception as f:          # (what is in drucke() is not lost)
            print('meldungen: archiv: %s: %s' % (type(f).__name__, str(f)[:200]), flush=True)
        try:
            import werkstatt_lehren          # (it failed by itself: the project that made the file finds out why)
            werkstatt_lehren.fehldruck(e)
        except Exception as f:
            print('meldungen: lehren: %s: %s' % (type(f).__name__, str(f)[:200]), flush=True)
    threading.Thread(target=weiter, name='druck-vorbei', daemon=True).start()


def _fraese_steht(x):
    """a job stopped by a fault: the project that planned it finds out why. In a thread of its own, and it never raises: the notices go on"""
    def los():
        try:
            import werkstatt_lehren
            werkstatt_lehren.fehllauf(x)
        except Exception as f:
            print('meldungen: lehren: %s: %s' % (type(f).__name__, str(f)[:200]), flush=True)
    threading.Thread(target=los, name='fraese-steht', daemon=True).start()


def _schick(x):
    print('meldung: %s: %s (%s)' % (x['maschine'], x['titel'], x['art']), flush=True)
    try:
        import werkstatt_kanaele          # (the user's phone, the TV in the workshop: each as long as its switch is on)
        werkstatt_kanaele.schick(x, lambda: any(o['id'] == x['id'] for o in _merk()['buch'].offen))
    except Exception as e:          # (it stands on the start page all the same)
        print('meldungen: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)


def _hol(f, *a):
    """(ok, look): not ok = the look itself broke, which says nothing about the machine"""
    t = time.time()
    try:
        return True, f(*a)
    except (RuntimeError, OSError):
        return True, None
    except ValueError:          # (vibemill refuses: it is there)
        return False, None
    except Exception as e:
        print('meldungen: %s: %s: %s' % (f.__name__, type(e).__name__, str(e)[:200]), flush=True)
        return False, None
    finally:
        if time.time() - t > 1.5:          # (every open page waits for this look)
            print('meldungen: %s dauerte %.1f s' % (f.__name__, time.time() - t), flush=True)


def nur_ansehen():
    """for a page where no watcher runs (a trial instance): how it is now, with nothing remembered, nothing sent and nobody told"""
    import werkstatt_vibemill as V
    import werkstatt_x2d_netz as X
    (d_ok, d), (f_ok, f), b, t = _hol(drucker_blick), _hol(fraese_blick) if V.VIBEMILL else (False, None), Buch(), time.time()
    if d_ok:
        drucker_schritt(b, {}, d, t, True)
    if f_ok:
        fraese_schritt(b, {}, f, t, True)
    r = rufe(b)
    RUF.melde(rufe=r, fraese=_fraese_ring(f, r) if f else None, drucker=_drucker_ring(X.stand()))


def blick():
    """One round: every machine whose turn it is. They are asked outside the lock: a slow one must not hold up the others"""
    import werkstatt_vibemill as V
    import werkstatt_x2d_netz as X
    d_ok = f_ok = False
    d = f = None
    l = X.lage()
    if time.time() >= _z['drucker'] and (l['an'] or time.time() >= _z['ab']):          # (right after a start its line takes a few seconds to stand)
        d_ok, d = _hol(drucker_blick)
        _z['drucker'] = time.time() + (TAKT if l['grund'] in ('adresse', 'code', 'fremd') else 1)          # (its own line lies in this process; Home Assistant has to be asked)
    if V.VIBEMILL:
        f_ok, f = _hol(fraese_blick, True)
        if f is GLEICH:
            f_ok = False
        elif not f_ok or f is None:
            _ganz['kern'] = None
    with _lock:
        m, t = _merk(), time.time()
        if _z['leise'] is None:          # (the first round after a start)
            _z['leise'] = dict.fromkeys(('drucker', 'fraese', 'laden'), t - m['t'] >= LUECKE)
        b, leise, m['t'] = m['buch'], _z['leise'], t
        vorher = [x['id'] for x in b.offen]
        if d_ok:
            _z['druckt'] = bool(d and d.get('z') in DRUCKT)
            drucker_schritt(b, m['drucker'], d, t, leise['drucker'])
            leise['drucker'] = leise['drucker'] and not (d and d.get('an'))          # (quiet until it was really seen once)
        if f_ok:
            fraese_schritt(b, m['fraese'], f, t, leise['fraese'])
            leise['fraese'] = leise['fraese'] and not f
        laden_schritt(b, X.schlange(), X.geschaut, t, leise['laden'])
        leise['laden'] = False
        _schreib(b.faellig(t) or [x['id'] for x in b.offen] != vorher)
        teile = dict(rufe=rufe())
    if f_ok:
        teile['fraese'] = _fraese_ring(f, teile['rufe']) if f else None
    if d_ok:
        teile['drucker'] = _drucker_ring(X.stand())
    RUF.melde(**teile)


def _fraese_ring(f, l):
    return RUF.ring(f['jetzt'], any(x['maschine'] == 'fraese' and x['art'] == 'wechsel' for x in l), f['kern'])


def _drucker_ring(d):
    if d is None:          # (no line of our own: as Home Assistant knows it)
        d = drucker()
    return RUF.ring(d, kern=[(d or {}).get(k) for k in ('an', 'name', 'warnung', 'tuer', 'um')]) if d else None


def waechter():
    """started once with the server"""
    if _z['an']:
        return
    _z['an'] = True
    import werkstatt_x2d_netz as X
    X.starte()

    def runde():
        _z['ab'] = time.time() + 8
        while True:
            try:
                blick()
            except Exception as e:
                print('meldungen: %s: %s' % (type(e).__name__, str(e)[:300]), flush=True)
                time.sleep(3)
            RUF.schlaf(.5 if _z['rege'] else 1 if _z['druckt'] else 3)
    threading.Thread(target=runde, name='meldungen', daemon=True).start()


# ---------------------------------------------------------------- for the pages
OBEN = lambda x: x['stufe'] in ('stopp', 'achtung') and not x.get('laden')          # (what asks something of the user or reports a fault stands in the strip, not as a card as well)


def _druckt(x, m):
    """which print a word of the printer is about -> its name, '' where it is about none (dried filament, a warning of the machine itself)"""
    if x.get('druck'):
        return x['druck']
    if x['maschine'] != 'drucker' or x['art'] not in ('fertig', 'abbruch', 'pause', 'weg') or x.get('tag') != 'x2d':
        return ''
    return str(m.get('name') or '') if not SYSTEM.search(str(m.get('name') or '')) else ''


WARTET = 3 * 3600          # (s) so long the printer's recording is on its way at most


def _film(x, druck):
    """A print, or the last job of a piece, is done: the film of its project is offered at once -> {projekt, da: is the recording of this print here yet} or None"""
    import werkstatt_projektfilm as PF
    try:
        d = PF._sammeln()
        if druck:
            import werkstatt_archiv as A
            import werkstatt_dateien as D
            seit = x.get('seit') or 0
            for n, y in d.items():          # (its recording lies with a project: that one, and it is there. Asked is what is, not what a folder is called)
                if any(D._schlicht(e['laeufe'][i].get('roh') or '') == D._schlicht(druck) and abs((e['laeufe'][i].get('e') or 0) - seit) < 1800 for e, i in y['drucke']):
                    return dict(projekt=n, da=True)
            if x['art'] == 'zeitraffer' or seit and time.time() - seit > WARTET:          # (it is here and belongs to no project, or none will come any more: a button that waits for ever helps nobody)
                return None
            f = max((f for f in D._index()['name'].get(D._schlicht(druck)) or []), key=lambda f: (bool(f.get('ordner')), f['t']), default={})
            import werkstatt_zugehoerig as Z
            o = Z.neu_aus()(str(f.get('d') or ''), druck) or f.get('ordner') or ''
            p = next((n for n in d if PF._gleich(n) == PF._gleich(o)), o) if o else ''
            import werkstatt_aufnahme
            wort = werkstatt_aufnahme.wort(werkstatt_aufnahme.jetzt()) if werkstatt_aufnahme.jetzt() else ''
            return dict(projekt=p, da=False, holt=wort) if p else None
        mid = (x.get('schau') or {}).get('mappe')
        for n, y in d.items():
            m = next((m for m in y['mappen'] if m.get('id') == mid), None)
            if m:
                return dict(projekt=n, da=True) if PF.quellen(y) and all(j.get('gefraest') or j.get('extern') for j in m.get('jobs') or []) else None
    except (OSError, ValueError, KeyError, LookupError, RuntimeError, TypeError) as e:
        print('meldungen film: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
    return None


def _bilder(l, m):
    """A word about a print has its picture, as one about a job of the mill always had. Looked up when the page asks: a photo that is made later, or anew in the spool's color, is there too"""
    import werkstatt_druckbild as DB
    for x in l:
        n = '' if x.get('schau') else _druckt(x, m)
        if n:
            try:
                x['schau'] = DB.schau(n)
            except (OSError, ValueError, KeyError, LookupError, RuntimeError, TypeError) as e:          # (the word stands without its picture then)
                print('meldungen bild: %s: %s' % (type(e).__name__, str(e)[:160]), flush=True)
        if x['art'] == 'zeitraffer' or x['art'] == 'fertig' and x.get('tag') in ('x2d', 'cnc'):
            x['film'] = _film(x, _druckt(x, m))
        x.pop('druck', None)
        x.pop('seit', None)
        if x.get('laden'):          # (its plates are ready: the photo of the project itself)
            import werkstatt_render
            x['foto'] = werkstatt_render.deck_url(x['laden'])
    return l


# When a card is over. None may stand there any more once it is no longer true (for example a card saying a print should start on a printer where one was already running, or a card naming a job that had just been left out). Every kind stands in one of the two lists, test_karten.py sees to it; and what both have forgotten is over by itself after a while.
def _platten_warten(x):
    import werkstatt_selbst
    return werkstatt_selbst.noch(x['laden'])


def _datei_wartet(x):
    """a file was cut: over as soon as it is on the printer, on its way there or being printed"""
    if not x.get('datei'):
        return x['text']
    import werkstatt_x2d_netz as NETZ
    s = (NETZ.datei_stand([x['datei']]).get(x['datei']) or {}).get('stufe')
    return '' if s in ('wartet', 'laedt', 'auf_der_maschine', 'laeuft') else x['text']


def _noch_hart(x):
    import werkstatt_hand
    return werkstatt_hand.noch(x)


WAHR = {('projekt', 'hart'): _noch_hart, ('drucker', 'druckfertig'): _platten_warten, ('drucker', 'geslict'): _datei_wartet}          # looked up whenever a page asks: its words as things are now, '' when it is over
SELBST = {('fraese', a) for a in ('weg', 'fertig', 'strom', 'stoerung', 'bit', 'waerme', 'wechsel', 'pause', 'heim', 'start', 'brett', 'kette', 'upload')} | \
    {('drucker', a) for a in ('weg', 'geschafft', 'fertig', 'abbruch', 'pause', 'hms', 'geladen', 'upload', 'zeitraffer')} | {('projekt', a) for a in ('projektfilm', 'film', 'bild', 'werkbank')}          # closed by the steps above, from what the machines say at each look, or by what the user does
ALTER = {'info': 12 * 3600, 'achtung': 3 * 86400, 'stopp': 3 * 86400}          # (s) and whatever happens, no card gets older
_wahr = {}


def _noch(l):
    """only what still holds, in the words that hold now (looked up every few seconds at most)"""
    out, t = [], time.time()
    for x in l:
        fn, text = WAHR.get((x['maschine'], x['art'])), x['text']
        if t - (x.get('t') or t) > ALTER.get(x['stufe'], ALTER['info']):
            text = None
        elif fn:
            t0, text = _wahr.get(x['id']) or (0, '')
            if t - t0 > 4:
                try:
                    text = fn(x)
                except Exception as e:          # (it stays as it is then)
                    print('meldungen %s: %s: %s' % (x['art'], type(e).__name__, str(e)[:160]), flush=True)
                    text = x['text']
                _wahr[x['id']] = (t, text)
        if text is None or fn and not text:
            _wahr.pop(x['id'], None)
            erledigt(x['tag'])
            continue
        out.append(dict(x, text=text))
    return out


def offen(maschine=None):
    with _lock:
        m = dict(_merk().get('drucker') or {})
        l = [dict({k: x.get(k) for k in ('id', 't', 'maschine', 'art', 'stufe', 'titel', 'text', 'ziel', 'tag', 'schau', 'foto', 'fraeser', 'laden', 'druck', 'datei', 'seit')}, offen=True, oben=OBEN(x)) for x in _merk()['buch'].offen if not maschine or x['maschine'] == maschine]
    l = _bilder(_noch(l), m)
    return sorted(l, key=lambda x: (RANG.get(x['stufe'], 2), -x['t']))


def rufe(buch=None):
    """what the strip shows, the most urgent first: a fault, then what a machine waits for, then the rest"""
    with _lock:
        l = [dict(id=x['id'], t=x['t'], maschine=x['maschine'], art=x['art'], stufe=x['stufe'], titel=x.get('kurz') or x['titel'], klein=x['klein'] if x.get('klein') is not None else FR.worte(x['text'].split(' · ')[0]), fraeser=x.get('fraeser'), ziel=x['ziel'])
             for x in (buch or _merk()['buch']).offen if OBEN(x)]
    return sorted(l, key=lambda x: (RANG[x['stufe']], x['art'] not in ('wechsel', 'pause'), -x['t']))


def sage(key, maschine, art, stufe, titel, text='', tag='', ziel='', **mehr):
    """A word from another part of vibeFab (a print file is ready): open until the user has seen it. leise: only on the page, not on the phone; laden: a project whose plates one tap puts on the printer"""
    with _lock:
        _merk()['buch'].neu(key, time.time(), maschine, art, stufe, titel, text, tag=tag, ziel=ziel, **mehr)
        _schreib()
    RUF.melde(gesehen=False, rufe=rufe())


def gemacht(art, tag, titel, ziel, foto='', text=''):
    """A film or a picture the user asked for is there, or did not work: the user is waiting for it. art: film | bild; ziel: right to the thing itself. If the page is open just then, it shows it by itself (gesehen), and the phone stays still"""
    if art == 'film':
        sage('%s|%d' % (tag, time.time_ns()), 'projekt', 'film', 'info', titel, text, tag=tag, ziel=ziel, eilig=True, warte=SCHAUT, foto=foto)
    else:
        sage('%s|%d' % (tag, time.time_ns()), 'projekt', 'bild', 'info', titel, text, tag=tag, ziel=ziel, eilig=True, warte=SCHAUT, foto=foto)
    t = threading.Timer(SCHAUT + .3, _faellig)
    t.daemon = True
    t.start()


SCHAUT = 4          # (s) as long as an open page may take to show it


def _faellig():
    with _lock:
        if _merk()['buch'].faellig(time.time()):
            _schreib(True)


def gesehen(*tags):
    """The user looks at it: the word is over. Costs nothing when there is none"""
    with _lock:
        da = any(x['tag'] in tags for x in _merk()['buch'].offen)
    if da:
        for t in tags:
            erledigt(t)


def erledigt(tag):
    with _lock:
        _merk()['buch'].zu(lambda x: x['tag'] == tag)
        _schreib()
    RUF.melde(gesehen=False, rufe=rufe())


FERTIG = lambda x: x['maschine'] == 'fraese' and x['art'] == 'fertig'


def fertig_gesehen():
    with _lock:
        _merk()['buch'].zu(FERTIG)
        _schreib()


def weg(ident):
    with _lock:
        b = _merk()['buch']
        fertig = any(x['id'] == ident and FERTIG(x) for x in b.offen)
        b.zu(lambda x: x['id'] == ident)
        _schreib()
    RUF.melde(gesehen=False, rufe=rufe())
    if fertig:          # (the same x: the finished job leaves the mill's card too)
        import werkstatt_fraese
        try:
            werkstatt_fraese.ablegen(meldung=False)
        except (ValueError, RuntimeError):
            pass
    return offen()


def drucker():
    """the printer as the pages show it; its socket and camera are Home Assistant's in any case. None: no way to it yet"""
    import werkstatt_geraete as G
    import werkstatt_x2d_netz as X
    n, h = X.stand(), G.drucker_stand()
    import werkstatt_aufnahme
    import werkstatt_druckbild as DB
    j = werkstatt_aufnahme.jetzt()
    for x in (n, h) if j else ():          # (the recording of the last print is on its way)
        if x and x.get('an'):
            x['holt'] = werkstatt_aufnahme.wort(j)
    if not n or (h and h.get('an') and not n['an']):          # (its own line is not up yet, or not set up)
        return DB.dazu(h)
    return DB.dazu(dict(n, **{k: h[k] for k in ('strom', 'kamera', 'geraet', 'licht_id') if k in h}, ams=n.get('ams') or h.get('ams'), licht=h.get('licht') if n.get('licht') is None else n['licht']) if h else n)


def tat(was, d):
    ident = str(d.get('id') or '')
    if was == 'laden':          # (the button it carries: its project's plates onto the printer)
        import projects as P
        import werkstatt_druckfertig as DF
        with _lock:
            pid = next((x.get('laden') for x in _merk()['buch'].offen if x['id'] == ident), None)
        if not pid:
            raise LookupError('Diese Meldung ist schon erledigt.')
        with P.database() as db:
            DF.laden(db, pid)
        return weg(ident)
    if was != 'weg':
        raise ValueError('Das gibt es hier nicht.')
    return weg(ident)

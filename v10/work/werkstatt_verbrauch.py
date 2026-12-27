"""vibeFab: how much is left on each spool, based on the printed jobs, including those made outside vibeFab: how much filament of which spool was used goes into the stock.

Two kinds of spools in the stock (werkstatt_bestand):
  with Bambu's chip   the printer measures them itself: rest, slot and colour come from it (_vom_drucker). It reports whole percents, and for some slots nothing at all ("Unbekannt" while filament ran through): so its word counts at the moment it changes, and what is printed after that is taken off like with every other spool, until it changes again. Never twice, and never not at all.
                      One that is not in the stock yet is entered by itself and known by its chip from then on
  all others          every print of the X2D since the spool was entered or weighed takes its grams off. Which prints there were comes from the printer's log
                      (werkstatt_archiv.laeufe), how many grams from the print file; an aborted print counts only as far as it got
Which spool it was: the one with the chip, or the one the user has named for that slot (werkstatt_bestand.in_fach). A slot with no named spool is asked about, while it prints and afterwards (fragen(), the printer's page): the colour set at the printer proves nothing (a wood filament set to orange once cost an orange spool its grams). Until the user answers nothing is taken off, and with the x nothing ever is. Prints nobody watched go by the last answer for this colour, else same family and nearest colour (CIEDE2000); where two could be it, or none is near, the page asks too. Nothing that was printed before a spool was entered or weighed is taken off it.

  waechter()                 looks every 15 minutes          kurz()         open questions and the last prints, for the stock's page
  wiegen(id, waage, leer)    the scale has the last word     rolle(id)      one spool: which prints took how much, its empty weight
  tat(was, d)                womit, zurueck, wiegen          zu_laeufen()   which spools a print used, for the archive's page
Every print is written down in bestand.json (gezaehlt) in the same stroke as the grams it took: it can never be counted twice."""
import json
import os
import re
import secrets
import subprocess
import sys
import threading
import time
import zipfile

ALLE = 900          # (s) between two looks
WARTEN = 2700          # (s) so long the archive has time to file a print before it is counted without its file
NAH, KLAR, FERN = 15, 7, 25          # colour distance (CIEDE2000): up to NAH it is the same filament in another list; the next one lies KLAR further off; beyond FERN it is not worth asking
VORLAUF = 7          # (min) the X2D needs longer than the file says before the first line (heating, bed): median of finished prints over two months
FRAGE_TAGE = 30
_nur_einer = threading.Lock()
_ams = {'duese': 1, 't': 0, 'leer': set()}          # which nozzle the AMS feeds (1 left, 2 right), as the printer says; from when its last answer was; the slots that stood empty since the last look


def _A():
    import werkstatt_archiv
    return werkstatt_archiv


def _S():
    import werkstatt_bestand
    return werkstatt_bestand


# ---------------------------------------------------------------- the printer's own spools
def _vom_drucker():
    """what lies in the printer now: [{fach, tag, hersteller, sorte, stoff, farbname, farbe, rest (%), voll}], [] while it is off or has no line to vibeFab.
    The only place that knows the shape of werkstatt_x2d_netz.spulen(): {fach, tag, stoff, sub_brand, tray_info_idx, farbe, rest_prozent, voll_g, duese, leer}"""
    try:
        import werkstatt_x2d_netz
        roh = werkstatt_x2d_netz.spulen() or []
        _ams['leer'] |= werkstatt_x2d_netz.leer_gewesen()
    except ImportError:
        return []
    except Exception as e:          # (the printer does not answer: next time)
        print('verbrauch drucker:', type(e).__name__, str(e)[:160], flush=True)
        return []
    wann = max((s.get('t') or 0 for s in roh), default=0)
    if wann and wann <= _ams['t']:          # (off since: the old answer once more, the stock may have changed meanwhile)
        return []
    _ams['t'] = wann
    A, S, out = _A(), _S(), []
    for s in roh:
        if str(s.get('fach')).startswith('ams') and s.get('duese') in ('links', 'rechts'):
            _ams['duese'] = 2 if s['duese'] == 'rechts' else 1
        if s.get('leer'):
            _ams['leer'] |= {s['fach']} if str(s.get('fach')).startswith('ams') else set()
            continue
        tag, farbe, rest, sorte, was = str(s.get('tag') or '').strip(), str(s.get('farbe') or '')[:7], s.get('rest_prozent'), str(s.get('sub_brand') or '').strip()[:40], {}
        art = A.stoff(s.get('tray_info_idx') or '', A.familie(s.get('stoff')))
        if art in ('PETG', 'PLA') and 'matte' in ('%s %s' % (s.get('stoff'), sorte)).lower():
            art += ' Matte'
        try:          # (maker, product line and the colour's own name, where the filament database knows this number)
            import werkstatt_filamentdb
            was = {k: v for k, v in werkstatt_filamentdb.aus_drucker(s.get('tray_info_idx'), farbe, sorte, s.get('stoff') or '').items() if k in ('hersteller', 'sorte', 'farbname', 'stoff') and v}
        except Exception as e:
            print('verbrauch filamentdb:', type(e).__name__, str(e)[:160], flush=True)
        out.append(dict(fach=s.get('fach') if s.get('fach') in dict(S.FAECHER) else '', tag=tag if tag.strip('0') else '', stoff=was.get('stoff') if was.get('stoff') in S.stoffe() else art, sorte=was.get('sorte') or sorte,
                        hersteller=was.get('hersteller') or 'Bambu Lab', farbname=was.get('farbname') or A.farbname(farbe if S.HEX.fullmatch(farbe) else ''), farbe=farbe if S.HEX.fullmatch(farbe) else '', rest=rest if isinstance(rest, (int, float)) and not isinstance(rest, bool) and 0 <= rest <= 100 else None, voll=round(float(s.get('voll_g') or 0)) or 1000))
    return out


def _dieselbe(fil, s):
    """a spool entered by hand before the printer showed its chip, for example Bambu spools still in their bags. So the user need do nothing extra: same kind, nearest colour, same maker, and it is that one. If two of the same lie on the shelf, either will do: the fuller one when the new one is full"""
    A = _A()
    weit = lambda x: A.abstand(x['farbe'], s['farbe']) if x.get('farbe') and s['farbe'] else 9.0
    l = [x for x in fil if not x.get('tag') and A.familie(x.get('stoff')) == A.familie(s['stoff']) and (x.get('rest_g') is None or x['rest_g'] > 0) and ('bambu' in str(x.get('hersteller') or '').lower() or (s['fach'] and x.get('fach') == s['fach']))
         and weit(x) <= NAH]
    if not l:
        return None
    gleich = [x for x in l if (x.get('stoff') or '') == s['stoff']] or l          # (matte before basic, when both are there)
    best = min(weit(x) for x in gleich)
    nah = [x for x in gleich if weit(x) - best < 3]
    voll = s['voll'] * (s['rest'] if s['rest'] is not None else 100) / 100
    return min(nah, key=lambda x: (abs((x.get('rest_g') if x.get('rest_g') is not None else s['voll']) - voll), x.get('t') or 0))


def aussen_gewechselt():
    """a holder outside has neither a chip reader nor a scale. The spool the user has named for it stays there until something else is set for that holder at the printer; setting it to match the spool is no change -> was one taken off?"""
    import werkstatt_x2d_netz
    sagt, A, S, weg = werkstatt_x2d_netz.aussen_sagt(), _A(), _S(), False
    with S._lock:
        d = S._lies()
        for x in d['dinge']:
            f = x.get('fach')
            if f not in ('links', 'rechts') or x.get('hand') != f or not sagt.get(f) or sagt[f] == x.get('hand_bei'):
                continue
            stoff, farbe = sagt[f].split('|')
            weit = A.abstand(farbe, x['farbe']) if farbe and x.get('farbe') else 0
            if A.familie(stoff) == A.familie(x.get('stoff')) and (weit is None or weit <= FERN):
                x['hand_bei'] = sagt[f]
            else:
                x['fach'], weg = '', True
                x.pop('hand', None)
                x.pop('hand_bei', None)
                print('verbrauch: %s haengt nicht mehr %s aussen (am Drucker steht jetzt %s)' % (x.get('name'), f, sagt[f]), flush=True)
            S._schreib(d)
    return weg


def chipspulen(da):
    """the spools with a chip take rest, slot and colour from the printer; an unknown one is entered. One without a chip lies where the user has said (werkstatt_bestand.in_fach) until that slot was empty once"""
    leer, _ams['leer'] = _ams['leer'], set()
    if not leer and not any(s['tag'] for s in da):
        return False
    A, S, jetzt = _A(), _S(), round(time.time())
    with S._lock:
        d = S._lies()
        vorher = json.dumps(d['dinge'], sort_keys=True)
        fil = [x for x in d['dinge'] if x['art'] == 'filament']
        for s in da:
            if not s['tag']:
                continue
            x = next((x for x in fil if x.get('tag') == s['tag']), None) or _dieselbe(fil, s)
            if not x:
                if any(w.get('tag') == s['tag'] and jetzt - (w.get('weg') or 0) < 86400 for w in d['weg']):          # (removed from the list by the user: it does not come back by itself)
                    continue
                x = dict(id=secrets.token_hex(6), art='filament', name=' '.join(w for w in ((s['sorte'] or s['stoff']).replace('Matte', 'matt'), s['farbname'].lower()) if w), menge=1, t=jetzt, ge=jetzt, hersteller=s['hersteller'], sorte=s['sorte'], farbname=s['farbname'], bilder=[],
                         rest_g=s['voll'])
                d['dinge'].append(x)
                fil.append(x)
                print('verbrauch: neue Rolle im Drucker: %s' % x['name'], flush=True)
            neu = dict(tag=s['tag'], stoff=s['stoff'] if s['stoff'] in S.stoffe() else x.get('stoff') or s['stoff'], farbe=s['farbe'] or x.get('farbe') or '', voll_g=s['voll'], fach=s['fach'])
            if s['rest'] is not None and s['rest'] != x.get('mess'):          # (another number than last time: just measured)
                neu.update(rest_g=round(s['voll'] * s['rest'] / 100), mess=s['rest'], rest_t=jetzt)
            if any(x.get(k) != v for k, v in neu.items()):
                x.update(neu)
            for y in fil if s['fach'] else ():
                if y is not x and y.get('fach') == s['fach']:
                    y['fach'] = ''
        hier = {s['tag'] for s in da}
        for x in fil:          # (a spool with a chip that the printer no longer shows went back on the shelf, unless the user has said it lies there)
            if x.get('fach') and (x['fach'] in leer and x.get('tag') not in hier or x.get('tag') and x['tag'] not in hier and x.get('hand') != x['fach'] and any(s['tag'] for s in da)):
                x['fach'] = ''
            if x.get('hand') and x['hand'] != x.get('fach'):
                x.pop('hand')
        if json.dumps(d['dinge'], sort_keys=True) == vorher:
            return False
        S._schreib(d)
        return True


# ---------------------------------------------------------------- what a print used
def stand_nach(datei, minuten=None, prozent=None):
    """how much of each filament a print file has laid down after so many minutes of its own clock (or percent): {filament number: 0 … 1}. The file marks its time as it goes (M73)"""
    menge, dann, ganz, nr = {}, None, None, None
    with zipfile.ZipFile(datei) as z:
        platte = re.search(r'key="index" value="(\d+)"', z.read('Metadata/slice_info.config').decode('utf-8', 'replace'))
        with z.open('Metadata/plate_%s.gcode' % (platte[1] if platte else '1')) as f:
            for l in f:
                c = l[:1]
                if c == b'G':
                    i = l.find(b' E')
                    if i > 0 and l[1:3] in (b'1 ', b'0 ', b'2 ', b'3 '):
                        try:
                            menge[nr or 1] = menge.get(nr or 1, 0.0) + float(l[i + 2:].split(b' ', 1)[0].split(b';', 1)[0])
                        except ValueError:
                            pass
                elif c == b'T' and l[1:2].isdigit():
                    n = int(re.match(rb'T(\d+)', l)[1])
                    if n < 64:
                        nr = n + 1
                elif c == b'M' and l.startswith(b'M73 '):
                    m = re.match(rb'M73 P(\d+) R(\d+)', l)
                    if m:
                        ganz = int(m[2]) if ganz is None else ganz
                        if dann is None and (int(m[1]) >= prozent if prozent is not None else ganz - int(m[2]) >= minuten):
                            dann = dict(menge)
                elif c == b';' and nr is None and l.startswith(b'; filament: '):
                    m = re.match(rb'; filament: (\d+)', l)
                    nr = int(m[1]) if m else None
    dann = menge if dann is None else dann
    return {n: max(0.0, min(1.0, dann.get(n, 0.0) / g)) for n, g in menge.items() if g > 0}


def _anteile(r, prozent=None):
    """an aborted print: the share of each filament that was laid down. In a process of its own, a big file has millions of lines"""
    minuten = max(0.0, r['netto'] - VORLAUF)
    try:
        p = subprocess.run([sys.executable, os.path.abspath(__file__), r['datei'], '%.1f' % minuten, '' if prozent is None else '%g' % prozent], capture_output=True, text=True, timeout=300)
        return {int(k): v for k, v in json.loads(p.stdout).items()}
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        print('verbrauch anteil:', type(e).__name__, str(e)[:160], flush=True)
        a = max(0.0, min(1.0, prozent / 100 if prozent is not None else minuten / (r['soll'] or minuten or 1)))
        return {f['n']: a for f in r['fil']}


WORTFARBEN = {'schwarz': 'schwarz', 'weiss': 'weiß', 'weiß': 'weiß', 'grau': 'grau', 'silber': 'silber', 'rot': 'rot', 'orange': 'orange', 'gelb': 'gelb', 'gold': 'gold', 'gruen': 'grün', 'grün': 'grün', 'blau': 'blau', 'lila': 'lila', 'rosa': 'rosa', 'braun': 'braun', 'beige': 'beige'}


def _aus_namen(roh):
    """a job without a file: its name often says material and colour; (kind or '', colour or None, nozzle)"""
    A, t = _A(), re.sub(r'[_+.]', ' ', roh)
    art = {m.upper().replace('PETGCF', 'PETG-CF') for m in re.findall(r'(?<![A-Za-z])(PETG-?CF|PLA-?CF|PETG|PLA|TPU|ASA|ABS)(?![A-Za-z])', t, re.I)}
    farben = {WORTFARBEN[w] for w in re.findall(r'[a-zäöüß]+', t.lower()) if w in WORTFARBEN}
    farbe = next((l.split()[0] for n, l in A.FARBEN if farben == {n}), None)
    return (art.pop() if len(art) == 1 else ''), farbe, 2 if re.search(r'\brechts\b', t, re.I) and not re.search(r'\blinks\b', t, re.I) else 1


def _teile(r):
    """[{n, g, stoff, farbe, duese, fach?, tag?, geschaetzt?}]: what this print took of each filament. What lay in the slot counts more than the colour in the file, that one is often only the slicer's default"""
    A, rollen = _A(), r.get('rollen') or []
    if r['fil']:
        teil = _anteile(r, r.get('prozent')) if r['z'] == 'abbruch' else {}
        out = [dict(n=f['n'], g=round(f['g'] * teil.get(f['n'], 1.0 if r['z'] != 'abbruch' else 0.0), 1), soll=f['g'], stoff=f['stoff'], farbe=f['farbe'], duese=f['duese'] or 1) for f in r['fil'] if f['g'] > 0]
        for t in out:
            s = (rollen[t['n'] - 1] if t['n'] <= len(rollen) else None) or {}
            t.update(fach=s.get('fach') or '', tag=s.get('tag') or '', farbe=s.get('farbe') or t['farbe'])
        return [t for t in out if t['g'] >= .1]
    art, farbe, duese = _aus_namen(r['roh'])
    benutzt = {s['fach']: s for s in rollen if s and s.get('fach')}
    s = next(iter(benutzt.values())) if len(benutzt) == 1 else {}          # (one slot: the spool is certain, only the grams are guessed)
    art = A.stoff('', s['stoff']) if s.get('stoff') else art
    g = round(max(0.0, r['netto'] - VORLAUF) * A.gramm_je_minute(A.familie(art) or None))
    return [dict(n=1, g=g, soll=None, stoff=art, farbe=s.get('farbe') or farbe, duese=duese, geschaetzt=True, fach=s.get('fach') or '', tag=s.get('tag') or '')] if g else []


# ---------------------------------------------------------------- which spool it was
def _nach(x, v):
    """the part of a print that came after this spool was entered or weighed: 0 … 1"""
    ab = max(x.get('t') or 0, x.get('rest_t') or 0)
    return 0.0 if v['e'] <= ab else 1.0 if v['t'] >= ab else (v['e'] - ab) / (v['e'] - v['t'])


def _zur_wahl(fil, v):
    """the spools that were there when this was printed (weighed since: it may have been it, but nothing is taken off)"""
    return [x for x in fil if (x.get('t') or 0) < v['e']]


def _merkwort(t, name):
    return '%s|%s' % (_A().familie(t['stoff']), t['farbe'] or _A().schlicht(name))


def _im(x, duese):
    """does this spool sit where the nozzle is fed from? (the AMS feeds one nozzle, each has its own spool outside)"""
    f = x.get('fach') or ''
    return bool(f) and {'links': 1, 'rechts': 2}.get(f, _ams['duese']) == (duese or 1)


def _wem(t, spulen, merk=None, name='', bis=None):
    """-> (spool or None, how it is known, the likely ones in their order). bis: when the print was over; a spool named for the slot after that is another one"""
    A = _A()
    alle = [x for x in spulen if not t['stoff'] or A.familie(x.get('stoff')) == A.familie(t['stoff'])]
    kand = [x for x in alle if x.get('tag') or x.get('fach') or (x.get('rest_g') or 0) > 0]          # (first those that still have something)
    weit = lambda x: A.abstand(t['farbe'], x.get('farbe')) if t['farbe'] and x.get('farbe') else 50.0
    if not t.get('fragen'):
        x = next((x for x in spulen if t.get('tag') and x.get('tag') == t['tag']), None)
        if x:
            return x, 'chip', []
        x = next((x for x in kand if t.get('fach') and not t.get('tag') and x.get('fach') == t['fach'] and (weit(x) <= FERN or not t['farbe'] or not x.get('farbe') or x.get('hand') == t['fach']) and (bis is None or (x.get('hand_t') or 0) <= bis)), None)          # (another colour there: the stock does not know yet that the spool was changed)
        if x:
            return x, 'fach', []
        if t.get('fach') and not t.get('tag'):          # (there is a slot, and nobody has said what lies in it)
            return None, 'offen', (sorted(kand, key=weit) or [x for x in spulen if (x.get('rest_g') or 0) > 0])[:3]
    x = next((x for x in kand if not t.get('geschaetzt') and not t.get('fragen') and x['id'] == (merk or {}).get(_merkwort(t, name)) and (x.get('tag') or (x.get('rest_g') or 0) >= .6 * t['g'])), None)
    if x:
        return x, 'gemerkt', []
    nach = sorted(kand, key=lambda x: (weit(x) > NAH if t['farbe'] else 0, not _im(x, t['duese']), weit(x)))
    if t.get('geschaetzt') or t.get('fragen'):          # (grams only guessed, or the user said it was another one: the user is asked)
        return None, 'offen' if nach else 'fehlt', nach[:3]
    if t['farbe']:
        nah = sorted((x for x in kand if weit(x) <= NAH), key=weit)
        if nah and (len(nah) == 1 or weit(nah[1]) - weit(nah[0]) >= KLAR):
            return nah[0], 'farbe', []
        im = [x for x in nah if _im(x, t['duese'])]
        if len(im) == 1:
            return im[0], 'farbe', []
        leer = [x for x in alle if x not in kand and weit(x) <= NAH]
        if not nah and len(leer) == 1:          # (its colour, and by the count already empty: the count was a little off, it is still this one)
            return leer[0], 'farbe', []
        nach = [x for x in nach if weit(x) <= (FERN if not _im(x, t['duese']) else 2 * FERN)]          # (what sits in the printer may differ more: the file's colour is only what somebody chose)
        return None, 'offen' if nach else 'fehlt', nach[:3]
    im = [x for x in kand if _im(x, t['duese'])]
    if len(im) == 1 or len(kand) == 1:
        return (im or kand)[0], 'fach' if im else 'einzige', []
    return None, 'offen' if nach else 'fehlt', nach[:3]


def passende(stoff, farbe, duese=1):
    """the spool of the stock that fits this filament now, or '' (for the slicer)"""
    S = _S()
    x, _, l = _wem(dict(stoff=stoff, farbe=farbe, duese=duese, g=0), S.liste('filament'), S._lies()['gezaehlt'].get('merk'))
    return x['id'] if x else l[0]['id'] if l and _A().abstand(farbe, l[0].get('farbe')) is not None and _A().abstand(farbe, l[0]['farbe']) <= NAH else ''


def _abziehen(x, t, v, wie):
    """the grams off the spool and written down with the print; off one with a chip only what the printer has not measured itself by now"""
    g = round(min(max(0.0, x.get('rest_g') or 0), t['g'] * _nach(x, v)), 1)
    if g:
        x['rest_g'] = _glatt((x.get('rest_g') or 0) - g)
    t.update(spule=x['id'], ab=g, wie='chip' if x.get('tag') and not g else wie, offen=False)


def _zurueck(dinge, t, v):
    """the grams of a print back onto its spool (weighed since: the scale knows better) -> that spool"""
    x = next((x for x in dinge if x['id'] == t.get('spule')), None)
    if x and t.get('ab') and (x.get('rest_t') or 0) <= v['e']:
        x['rest_g'] = _glatt((x.get('rest_g') or 0) + t['ab'])
    return x


def _geraten(v):
    """a print whose grams were only guessed, and the user has not said that it does not count"""
    return any(t.get('geschaetzt') and t.get('wie') not in ('keine', 'schon') for t in v['teile'])


def _genauer(v, r):
    """the same print is better known now than when it was reckoned: its file has turned up (real grams instead of the guess), or how far it got"""
    return bool(r['fil']) and (_geraten(v) or r['z'] == 'abbruch' and r.get('prozent') is not None and v.get('prozent') is None and any(t.get('wie') not in ('keine', 'schon') for t in v['teile']))


def _doppelte(d, da):
    """a print that had been told twice and stands in the archive once (da: its prints): the second one's grams go back onto the spool"""
    A, l, weg = _A(), d['gezaehlt'].get('laeufe') or {}, []
    for k, v in l.items():
        if k not in da and v['e'] > time.time() - 30 * 86400:
            gleich = next((q for q, r in da.items() if q in l and (A._derselbe(dict(n=r['roh'], t=r['t'], e=r['e']), v['roh'], v['t'], v['e']) or r['t'] <= v['t'] <= r['e'] + 10 and A.schlicht(r['roh'][:120]) == A.schlicht(v['roh']))), None)
            if gleich:
                weg.append(k)
    for k in weg:
        for t in l[k]['teile']:
            _zurueck(d['dinge'], t, l[k])
        print('verbrauch: %s stand doppelt da, wieder auf der Rolle' % l.pop(k)['name'], flush=True)
    return weg


def zaehlen():
    """every print that is over and not written down yet, and the open ones again (a spool may have been put right since)"""
    A, S, jetzt = _A(), _S(), time.time()
    beginn, d = jetzt, S._lies()
    fil, bekannt = [x for x in d['dinge'] if x['art'] == 'filament'], {k: dict(v, n=v['roh']) for k, v in (d['gezaehlt'].get('laeufe') or {}).items()}
    if not fil:
        return 0
    ab, neu, alle = min(x.get('t') or jetzt for x in fil), {}, A.laeufe()
    da = {r['id']: r for r in alle}
    if any(k not in da for k in bekannt):
        with S._lock:
            d = S._lies()
            if _doppelte(d, da):
                S._schreib(d)
        bekannt = {k: v for k, v in bekannt.items() if k in (d['gezaehlt'].get('laeufe') or {})}
    for r in alle:
        alt = bekannt.get(r['id'])
        if not alt and any(A._derselbe(v, r['roh'][:120], r['t'], r['e']) for v in bekannt.values()):          # (the same print under the start another watch gave it)
            continue
        besser = alt and _genauer(alt, r)
        if r['e'] <= ab or (alt and not besser) or (not r['fil'] and jetzt - r['e'] < WARTEN):
            continue
        neu[r['id']] = dict(t=round(r['t']), e=round(r['e']), name=r['name'], roh=r['roh'][:120], z=r['z'], **(dict(prozent=r['prozent']) if r['z'] == 'abbruch' and r.get('prozent') is not None else {}), teile=[dict(t, offen=True) for t in _teile(r)])          # (the slow part, before the lock)
    with S._lock:
        d = S._lies()
        g = d['gezaehlt']
        laeufe, merk, zahl = g.setdefault('laeufe', {}), g.setdefault('merk', {}), 0
        vorher = json.dumps(d, sort_keys=True)
        for k, v in neu.items():
            alt = laeufe.get(k)
            if alt and not (_geraten(alt) or v.get('prozent') is not None and alt.get('prozent') is None):
                continue
            war = [_zurueck(d['dinge'], t, alt) for t in alt['teile']] if alt else []
            laeufe[k] = v
            if len(war) == len(v['teile']) == 1 and war[0] and alt['teile'][0]['wie'] == 'du':
                _abziehen(war[0], v['teile'][0], v, 'du')
        for k, v in laeufe.items():
            for t in v['teile']:
                if not t.get('offen'):
                    continue
                x, wie, l = _wem(t, _zur_wahl([x for x in d['dinge'] if x['art'] == 'filament'], v), merk, v['roh'], v['e'])
                if not x and t.get('fach') and any(q['fach'] == t['fach'] and v['t'] - 120 <= q['t'] <= v['e'] + 900 for q in g.get('lass') or []):          # (the x, while it was being printed)
                    t.update(offen=False, wie='keine', spule=None, ab=0)
                    continue
                if x:
                    _abziehen(x, t, v, wie)
                    zahl += bool(t['ab'])
                elif wie == 'fehlt' or jetzt - v['e'] > FRAGE_TAGE * 86400 or not any(_nach(y, v) for y in l):          # (not in the stock, too long ago, or weighed since: no answer would change anything)
                    t.update(offen=False, wie='fehlt' if wie == 'fehlt' else 'alt', spule=None, ab=0)
        for k in sorted(laeufe, key=lambda k: laeufe[k]['e'])[:-800]:          # (years of prints: the oldest leave the list, never the grams they took)
            if laeufe[k]['e'] <= jetzt - 400 * 86400:
                laeufe.pop(k)
        if neu or json.dumps(d, sort_keys=True) != vorher:
            S._schreib(d)
    if neu:
        print('verbrauch: %d Drucke gezählt, %d von einer Rolle abgezogen' % (len(neu), zahl), flush=True)
        _ins_buch(neu, beginn)
    return len(neu)


def _ins_buch(neu, beginn):
    """what was calculated is listed under "Rechnen": how much, from which spool, and how far a canceled print got"""
    import werkstatt_rechenbuch as RB
    d = _S()._lies()
    nach, zahl = {x['id']: x for x in d['dinge'] + d['weg']}, lambda g: ('%d' % round(g) if g >= 10 else '%.1f' % g).replace('.', ',')
    for k, v in sorted(neu.items(), key=lambda q: q[1]['e']):
        v = (d['gezaehlt'].get('laeufe') or {}).get(k) or v
        l = ['%s g %s' % (zahl(t['g']), nach[t['spule']]['name'] if t.get('spule') in nach else _stoffwort(t.get('stoff')) + (', welche Rolle?' if t.get('offen') else ', keine Rolle im Bestand')) for t in v['teile'] if t.get('wie') not in ('keine', 'schon')]
        weit = 'Abgebrochen%s: ' % (' bei %d %%' % round(v['prozent']) if v.get('prozent') is not None else '') if v['z'] == 'abbruch' else ''
        RB._aus(dict(zweck='Filament', was=(weit + (', '.join(l) or 'nichts gedruckt'))[:160], titel=v['name'], projekt='', wo='server', gpu=False, start=round(beginn, 1), immer=True))


def nachsehen():
    """one round: the printer's own spools, new prints, their grams"""
    with _nur_einer:
        chipspulen(_vom_drucker())
        aussen_gewechselt()
        _A().auffrischen()
        return zaehlen()


def _blick():
    """every minute: what is in the printer now. Newly inserted spools can show up with a delay of several minutes"""
    if _nur_einer.acquire(blocking=False):
        try:
            chipspulen(_vom_drucker())
            aussen_gewechselt()
        finally:
            _nur_einer.release()


_bald = [0.0]


def bald(in_s=90):
    """a print is over, whatever way it ended: its grams go off the spool in a minute or two, not at the next quarter of an hour (the archive has to have filed it first)"""
    _bald[0] = time.time() + in_s


def waechter():
    """started once with the server: a glance at the running job every minute, the whole round every 15"""
    def lauf():
        time.sleep(45)
        naechste = 0
        while True:
            if _bald[0] and time.time() >= _bald[0]:
                _bald[0], naechste = 0.0, 0
            for dran, tun in ((True, _A().beobachten), (time.time() < naechste, _blick), (time.time() >= naechste, nachsehen)):
                try:
                    if dran:
                        tun()
                except Exception as e:
                    print('verbrauch:', type(e).__name__, str(e)[:300], flush=True)
            naechste = time.time() + ALLE if time.time() >= naechste else naechste
            time.sleep(60)
    threading.Thread(target=lauf, name='verbrauch', daemon=True).start()


# ---------------------------------------------------------------- weighing
def _glatt(g):
    g = round(g, 1)
    return int(g) if g == int(g) else g


def _marke(x):
    h = re.sub(r'\W+', '', str(x.get('hersteller') or '').casefold())
    return '%s|%d' % (h, x.get('voll_g') or 1000) if h else ''


def leergewicht(x, g=None):
    """(grams of the empty spool or None, source): weighed earlier with this spool, the user's own number for this maker, or the filament database"""
    if x.get('leer_g'):
        return x['leer_g'], 'rolle'
    g = (g if g is not None else _S()._lies()['gezaehlt']).get('leer') or {}
    if _marke(x) in g:
        return g[_marke(x)], 'gemerkt'
    try:
        import werkstatt_filamentdb
        wer = (x.get('hersteller') or '', x.get('sorte') or x.get('stoff') or '')
        try:
            w = werkstatt_filamentdb.leergewicht(*wer, x.get('voll_g') or 1000)
        except TypeError:          # (made for one size of spool only)
            w = werkstatt_filamentdb.leergewicht(*wer)
        return (round(float(w)), 'datenbank') if w else (None, '')
    except ImportError:
        return None, ''
    except Exception as e:
        print('verbrauch leergewicht:', type(e).__name__, str(e)[:160], flush=True)
        return None, ''


def _gramm(v, was, bis):
    try:
        w = float(str(v).replace(',', '.'))
    except ValueError:
        raise ValueError('%s: Das ist keine Zahl.' % was) from None
    if not 0 < w <= bis:
        raise ValueError('%s: %s g passt nicht.' % (was, ('%g' % w).replace('.', ',')))
    return w


def wiegen(ident, waage_g, leer_g=None):
    """what the scale shows minus the empty spool is what is left, from this moment on. Prints before it are in it already, later ones are taken off from here"""
    S = _S()
    waage = _gramm(waage_g, 'Waage', 12000)
    alt, woher = leergewicht(S.finde(ident))
    with S._lock:
        d = S._lies()
        x = next((x for x in d['dinge'] if x['id'] == ident and x['art'] == 'filament'), None)
        if not x:
            raise LookupError('Diese Rolle gibt es im Bestand nicht mehr.')
        if x.get('tag'):
            raise ValueError('Diese Rolle misst der Drucker selbst.')
        leer = _gramm(leer_g, 'Leere Spule', 3000) if leer_g not in (None, '') else alt
        if leer is None:
            raise ValueError('Wie schwer ist die leere Spule?')
        rest, voll = round(waage - leer), x.get('voll_g') or 1000
        if rest < 0:
            raise ValueError('Die Waage zeigt weniger als die leere Spule (%d g).' % leer)
        if rest > voll * 1.15:
            raise ValueError('Das wären %d g Filament auf einer Rolle mit %d g. Stimmen Waage und Leergewicht?' % (rest, voll))
        jetzt = round(time.time())
        x.update(rest_g=rest, rest_t=jetzt, gewogen=jetzt, leer_g=round(leer), ge=jetzt)
        if _marke(x) and (woher != 'datenbank' or round(leer) != alt):          # the user's own number for this maker counts more than the database
            d['gezaehlt'].setdefault('leer', {})[_marke(x)] = round(leer)
        S._schreib(d)
        return dict(x)


# ---------------------------------------------------------------- what the pages show
def _stoffwort(s):
    return str(s or '').replace('Matte', 'matt').replace('Silk', 'Seide')


def _rolle_kurz(x):
    return dict(id=x['id'], name=x['name'], farbe=x.get('farbe') or '', rest=round(x.get('rest_g') or 0), fach=dict(_S().FAECHER).get(x.get('fach') or '', '') if x.get('fach') else '')


def _wo(fach):
    return {'links': 'außen links', 'rechts': 'außen rechts'}.get(fach) or ('Fach ' + fach[3:] if str(fach).startswith('ams') else '')


def fragen():
    """for the printer's page: which spool is that? The running print, for every slot with no spool named, then finished prints that are still open. Old prints do not come up again"""
    A, S = _A(), _S()
    try:
        d = S._lies()
        fil, out, l = [x for x in d['dinge'] if x['art'] == 'filament'], [], A.laeuft()
        lass = d['gezaehlt'].get('lass') or []
        for r in (l or {}).get('rollen') or []:
            if not r or not r.get('fach') or r.get('tag') or any(x.get('fach') == r['fach'] for x in fil) or any(q['fach'] == r['fach'] and q['t'] >= l['t'] for q in lass) or any(o['fach'] == r['fach'] for o in out):
                continue
            farbe = r.get('farbe') or ''
            wahl = _wem(dict(stoff=A.stoff('', r.get('stoff') or ''), farbe=farbe, duese=2 if r['fach'] == 'rechts' else 1, g=0, fach=r['fach']), fil)[2]
            out.append(dict(jetzt=True, fach=r['fach'], wo=_wo(r['fach']), stoff=_stoffwort(r.get('stoff')), farbe=farbe, farbname=A.farbname(farbe) if farbe else '', wahl=[_rolle_kurz(x) for x in wahl]))
        laeufe = d['gezaehlt'].get('laeufe') or {}
        for o in kurz()['offen']:
            v, t = _griff(d['gezaehlt'], o['ids'][0])
            out.append(dict({k: o[k] for k in ('ids', 'g', 'name', 't', 'eintrag', 'stoff', 'farbe', 'farbname', 'geschaetzt', 'n', 'wahl')}, wo=_wo(t.get('fach') or '')))
        return out[:6]
    except Exception as e:          # (the printer is shown without it)
        print('verbrauch fragen:', type(e).__name__, str(e)[:200], flush=True)
        return []


def _haengt_noch(b, x, v, t):
    """the user named the spool afterwards: is it still in that slot, so the next print need not ask? Only when the printer reports the same filament there as for this print, nothing was printed from it since, and no spool is named for it"""
    import werkstatt_x2d_netz
    f = t.get('fach')
    if not f or t.get('tag') or any(y.get('fach') == f for y in b['dinge']) or any(q.get('fach') == f and w['e'] > v['e'] for w in (b['gezaehlt'].get('laeufe') or {}).values() for q in w['teile']):
        return False
    stoff, _, farbe = (werkstatt_x2d_netz.faecher_sagt().get(f) or '').partition('|')
    return bool(stoff) and _A().familie(stoff) == _A().familie(t['stoff']) and (farbe or '').lower() == (t.get('farbe') or '').lower()


def kurz():
    """for the filament group of the stock: what is still open (the same thing printed several times is one question), and the last prints that took something"""
    A, S = _A(), _S()
    try:
        d = S._lies()
        fil, g = [x for x in d['dinge'] if x['art'] == 'filament'], d['gezaehlt']
        nach, offen, zuletzt, voll = {x['id']: x for x in fil}, {}, [], False
        for k, v in sorted((g.get('laeufe') or {}).items(), key=lambda q: -q[1]['e']):
            for i, t in enumerate(v['teile']):
                if t.get('offen'):
                    o = offen.setdefault((A.schlicht(v['name']), t['stoff'], t['farbe']), dict(ids=[], g=0, name=v['name'], t=v['e'], eintrag=k, stoff=_stoffwort(t['stoff']), farbe=t['farbe'], farbname=A.farbname(t['farbe']), geschaetzt=bool(t.get('geschaetzt')), _t=t, _v=v))
                    o['ids'].append('%s:%d' % (k, i))
                    o['g'] = round(o['g'] + t['g'], 1)
                elif t.get('spule') in nach and not voll:
                    x, z = nach[t['spule']], zuletzt[-1] if zuletzt else {}
                    if (z.get('name'), z.get('rolle')) == (v['name'], x['id']):          # (the same thing several times in a row is one line)
                        z.update(n=z['n'] + 1, g=round(z['g'] + t['g'], 1))
                    elif len(zuletzt) < 3:
                        zuletzt.append(dict(rolle=x['id'], rollenname=x['name'], farbe=x.get('farbe') or '', g=t['g'], t=v['e'], n=1, name=v['name'], eintrag=k))
                    else:
                        voll = True
        fragen = []
        for o in offen.values():
            t, v = o.pop('_t'), o.pop('_v')
            wahl = _wem(t, _zur_wahl(fil, v), g.get('merk'), v['roh'], v['e'])
            wahl = wahl[2] or ([wahl[0]] if wahl[0] else [])
            if not wahl:
                continue
            try:
                e = A.finde(o['eintrag'])
                o['bild'] = A._bildname(e['datei'], e['d']) if e['d'].get('bild') else ''
            except LookupError:
                o['bild'] = ''
            fragen.append(dict(o, n=len(o['ids']), wahl=[_rolle_kurz(x) for x in wahl]))
        return dict(offen=fragen[:40], zuletzt=zuletzt)
    except Exception as e:          # (the stock is shown without it)
        print('verbrauch kurz:', type(e).__name__, str(e)[:200], flush=True)
        return dict(offen=[], zuletzt=[])


def rolle(ident):
    """one spool: which prints took how much of it, its empty weight, when it was weighed"""
    S = _S()
    x = S.finde(ident)
    g = S._lies()['gezaehlt']
    leer, woher = leergewicht(x, g)
    l = [dict(id='%s:%d' % (k, i), name=v['name'], eintrag=k, t=v['e'], g=t['g'], ab=t.get('ab') or 0, z=v['z'], wie=t.get('wie'), geschaetzt=bool(t.get('geschaetzt')))
         for k, v in (g.get('laeufe') or {}).items() for i, t in enumerate(v['teile']) if t.get('spule') == x['id']]
    l.sort(key=lambda q: -q['t'])
    return dict(id=x['id'], chip=bool(x.get('tag')), leer=leer, leer_von=woher, gewogen=x.get('gewogen'), rest=x.get('rest_g'), voll=x.get('voll_g') or 1000, drucke=l[:80], zahl=len(l), summe=round(sum(q['g'] for q in l)))


def zu_laeufen(ids):
    """{print: [{name, farbe, g}]}: the spools it used, for the archive"""
    d = _S()._lies()
    nach, laeufe = {x['id']: x for x in d['dinge'] + d['weg']}, d['gezaehlt'].get('laeufe') or {}
    return {k: [dict(name=nach[t['spule']]['name'], farbe=nach[t['spule']].get('farbe') or '', g=t['g']) for t in laeufe[k]['teile'] if t.get('spule') in nach] for k in ids if k in laeufe}


def _griff(g, ident):
    m = re.fullmatch(r'(x\d{6,12}):(\d{1,2})', str(ident))
    v = (g.get('laeufe') or {}).get(m[1]) if m else None
    if not v or int(m[2]) >= len(v['teile']):
        raise LookupError('Diesen Druck gibt es nicht mehr.')
    return v, v['teile'][int(m[2])]


def tat(was, d):
    """the page's orders -> the stock and the open questions anew"""
    S = _S()
    if was == 'wiegen':
        wiegen(str(d.get('id') or ''), d.get('waage'), d.get('leer'))
    elif was == 'womit':          # (one answer for all runs of the same print)
        wer, ids, haengt = str(d.get('spule') or ''), [str(i) for i in d.get('ids') or []][:400], ''
        with S._lock:
            b = S._lies()
            g = b['gezaehlt']
            x = next((x for x in b['dinge'] if x['id'] == wer and x['art'] == 'filament'), None)
            if not x and wer not in ('keine', 'schon'):
                raise LookupError('Diese Rolle gibt es im Bestand nicht mehr.')
            for i in ids:
                v, t = _griff(g, i)
                if not t.get('offen'):
                    continue
                if x:
                    _abziehen(x, t, v, 'du')
                    if not t.get('fach') or t.get('tag'):          # what the user said about a slot's content says nothing about the next print of that color
                        g.setdefault('merk', {})[_merkwort(t, v['roh'])] = x['id']
                    haengt = t['fach'] if _haengt_noch(b, x, v, t) else haengt
                else:
                    t.update(offen=False, wie=wer, spule=None, ab=0)
            S._schreib(b)
        if haengt:
            S.in_fach(wer, haengt)
    elif was == 'jetzt':          # (while it prints: which spool feeds it. What it takes is reckoned when it is over; 'keine': nothing is taken off for this print)
        fach = str(d.get('fach') or '')
        if d.get('spule') != 'keine':
            S.in_fach(str(d.get('spule') or ''), fach)
        else:
            with S._lock:
                b = S._lies()
                b['gezaehlt']['lass'] = ((b['gezaehlt'].get('lass') or []) + [dict(fach=fach, t=round(time.time()))])[-20:]
                S._schreib(b)
    elif was == 'doch':          # (the x taken back)
        with S._lock:
            b = S._lies()
            l = b['gezaehlt'].get('lass') or []
            b['gezaehlt']['lass'] = [q for q in l if q['fach'] != d.get('fach')] if d.get('fach') else l
            S._schreib(b)
    elif was == 'zurueck':          # (it was another spool: its grams back, and the question again)
        with S._lock:
            b = S._lies()
            g = b['gezaehlt']
            v, t = _griff(g, d.get('id'))
            x = _zurueck(b['dinge'], t, v)
            for k in [k for k, w in (g.get('merk') or {}).items() if x and w == x['id'] and k == _merkwort(t, v['roh'])]:
                g['merk'].pop(k)
            t.update(offen=True, spule=None, ab=0, wie='', fragen=True)
            S._schreib(b)
    else:
        raise ValueError('Das gibt es hier nicht.')
    return dict(jetzt=time.time(), bestand=S.stand(), verbrauch=kurz(), fragen=fragen())


if __name__ == '__main__':          # (its own process for _anteile: <file> <minutes> <percent or ''>)
    print(json.dumps(stand_nach(sys.argv[1], float(sys.argv[2]), float(sys.argv[3]) if len(sys.argv) > 3 and sys.argv[3] else None)))

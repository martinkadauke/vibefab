"""vibeFab: why the mill stands, as much of it as anyone knows. vibemill writes the reason into its own list; the page used to show only a generic "Die Fräse ist angehalten. Sieh nach, dann entsperr sie.", so error messages need more information.

  selbst(was)         a stop was pressed in vibeFab: then that is the reason
  grund(s, namen)     -> dict(titel, zeilen, verlauf, wer) for a mill that stands in Alarm. wer: 'du' | 'programm' | '' (nobody says). verlauf: [[hh:mm:ss, what]], the last things before it
  kurz(g)             the same in one line, for the phone"""
import re
import time

NOPF = {'nothalt': 'Not-Halt', 'abbrechen': 'Abbrechen'}
_ich = dict(t=0, was='')
HALT = re.compile(r'^(?:ALARM|error)\b|^→ (?:abort|Zeichen)|Aborted', re.I)
# what vibemill says of a stop that only repeats that it stands
LEER = re.compile(r'wartet \(Pause\)|^Fräse steht|^Nachrechnen|^Postfach|nicht gemerkt|nicht geprüft', re.I)
NEBEN = re.compile(r'^(?:Z0 gemerkt|Fräsarchiv|Telegram|Abgleich|Bereit:|Lauf beendet|ok$|M49\d|\$|\?)', re.I)
MDF = re.compile(r'liegt die Oberseite (-?[\d,]+) mm über der Opferplatte, geplant war ein ([\d,]+) mm dickes Brett\. Damit ginge (.+?) bis ([\d,]+) mm in die (?:MDF|Opferplatte), erlaubt sind höchstens ([\d,]+)')
WECHSEL = re.compile(r'(?:auf|wechseln:) (T\d+) ([^(,–„]+(?:,\d+[^(,–„]*)?)')
MARKE = re.compile('[\ue000-\uf8ff]')
ENGLISCH = ((re.compile(r'Abort during cycle|Aborted playing|Aborted by halt', re.I), ''), (re.compile(r'soft endstop ([xyza])\b', re.I), 'Achse %s ist am Ende ihres Wegs.'), (re.compile(r'hard limit [+-]([xyza])\b', re.I), 'Endschalter der Achse %s'),
            (re.compile(r'probe (?:fail|did not|not)', re.I), 'Die Probe hat nichts berührt.'), (re.compile(r'spindle (?:alarm|stall|overheat)', re.I), 'Die Spindel hat abgeschaltet.'))


WEGE = dict(X='der Kopf ganz rechts', Y='der Tisch ganz vorn', Z='der Kopf ganz oben')          # (where the switches of the mill sit, all three at the upper end)
GRENZE = re.compile(r'hard limit ([+-])([XYZ])', re.I)


def schalter(v):
    """a limit switch has stopped it -> (title, lines), or None. The firmware says which way it was going: towards the switch it has run into it; away from it the switch had not let go (e.g. right after the run home, dust behind the switch lever; a restart alone does the same again)"""
    m = next((m for m in (GRENZE.search(str(x)) for x in v.get('fw_fehler') or []) if m), None)
    if not m:
        return None
    a = m[2].upper()
    if m[1] == '+':
        return 'Achse %s ist an ihren Anschlag gefahren' % a, ['Dort ist %s.' % WEGE[a], 'Sieh nach, ob dort etwas liegt oder klemmt.']
    return 'Der Endschalter der %s-Achse klemmt' % a, ['Er meldet noch „gedrückt“, obwohl sie schon von ihm wegfährt. Gefahren ist sie nicht.', 'Schalte den Strom aus und saug den Schalter ab: Er sitzt am Ende des Wegs, dort ist %s.' % WEGE[a],
                                                       'Der kleine Blechhebel muss von selbst zurückfedern. Sonst kommt nach dem Neustart dasselbe wieder.']


def selbst(was):
    _ich.update(t=time.time(), was=was)


def _zahl(t):
    x = float(str(t).replace(',', '.'))
    return ('%.1f' % x).rstrip('0').rstrip('.').replace('.', ',') if abs(x) >= .05 else '0'


def _deutsch(zeile):
    """a line of the firmware in plain words; '' when it only says that it stopped"""
    for m, t in ENGLISCH:
        q = m.search(zeile)
        if q:
            return t % q[1].upper() if '%s' in t else t
    return ''


def _wann(s):
    """when it stopped: the firmware's own line, or the last thing vibemill warned of"""
    v, l = s.get('verbindung') or {}, s.get('lauf') or {}
    return max([m.get('zeit') or 0 for m in v.get('meldungen') or [] if HALT.search(str(m.get('text')))] or [m.get('zeit') or 0 for m in l.get('meldungen') or [] if m.get('art') == 'warnung'] or [0])


def _warum(text, namen):
    """vibemill's reason for stopping a job by itself -> (title, lines)"""
    import werkstatt_fraesjob as J
    m = MDF.search(text)
    if m:
        hoch, dick, job, tief, hoechst = _zahl(m[1]), _zahl(m[2]), J._klar(m[3], namen), _zahl(m[4]), _zahl(m[5])
        return 'Die gemessene Höhe passt nicht', ['Dort, wo sie angetastet hat, %s auf der Opferplatte. Geplant war ein %s mm dickes Brett.' % ('liegt kein Brett' if abs(float(m[1].replace(',', '.'))) < .3 else 'ist das Brett nur %s mm hoch' % hoch, dick),
                                                  '%s wäre damit %s mm tief in die Opferplatte gegangen, erlaubt sind %s mm.' % (job, tief, hoechst), 'Liegt das richtige Brett drauf, auch an der Stelle, an der sie antastet?']
    t = J._klar(text, namen)
    saetze = [x.strip() for x in re.split(r'(?<=[.!?])\s+(?=[A-ZÄÖÜ])', t) if x.strip()]
    kopf = re.sub(r'^Abgebrochen(?: vor dem ersten Schnitt)?:\s*', '', saetze[0]).rstrip('.') if saetze else ''
    kopf = kopf[:1].upper() + kopf[1:]
    return (kopf, [J._satz(x) for x in saetze[1:]]) if kopf and len(kopf) <= 70 else ('Das Fräsprogramm hat sie angehalten', [J._satz(x) for x in [kopf, *saetze[1:]] if x])


def _verlauf(s, bis, namen):
    import werkstatt_fraesjob as J
    v, l, out = s.get('verbindung') or {}, s.get('lauf') or {}, []
    for m in l.get('meldungen') or []:
        t = str(m.get('text') or '').replace('🔧', '').strip()
        if NEBEN.search(t) or not bis - 900 < (m.get('zeit') or 0) <= bis + 4:
            continue
        w = WECHSEL.search(t)
        if MDF.search(t):          # (that is the reason itself, and stands above)
            t = 'Abgebrochen: Die gemessene Höhe passt nicht'
        elif w:
            t = 'Wartet auf %s %s' % (w[1], w[2].replace('Makera ', ''))
        else:
            t = MARKE.sub('', re.split(r' – wartet auf den Programmbeginn', J._klar(t, namen))[0])
        out.append((m['zeit'], t))
    for m in v.get('meldungen') or []:
        t = _deutsch(str(m.get('text') or ''))
        if t and bis - 900 < (m.get('zeit') or 0) <= bis + 4:
            out.append((m['zeit'], t))
    if bis - 60 < _ich['t'] <= bis + 4:
        out.append((_ich['t'], '„%s“ in vibeFab gedrückt' % NOPF.get(_ich['was'], _ich['was'])))
    aus, da = [], set()
    for t, x in sorted(out, key=lambda q: q[0]):
        if x and x not in da:
            da.add(x)
            aus.append([time.strftime('%H:%M:%S', time.localtime(t)), x[:300]])
    return aus[-8:]


def grund(s, namen=None):
    v, l = s.get('verbindung') or {}, s.get('lauf') or {}
    if v.get('zustand') != 'Alarm':
        return {}
    bis = _wann(s) or time.time()
    out = dict(titel='', zeilen=[], wer='', verlauf=_verlauf(s, bis, namen))
    x = schalter(v) if int(v.get('halt_grund') or 0) == 21 else None          # (vibemill relays the firmware's lines for half an hour: with another fault the switch of before is no reason)
    if x:
        return dict(out, titel=x[0], zeilen=x[1])
    if bis - 30 < _ich['t'] <= bis + 4:
        return dict(out, wer='du', titel='Du hast sie angehalten', zeilen=['Mit „%s“ in vibeFab.' % NOPF.get(_ich['was'], _ich['was'])])
    warnt = next((m for m in reversed(l.get('meldungen') or []) if m.get('art') == 'warnung' and abs((m.get('zeit') or 0) - bis) < 25 and not LEER.search(str(m.get('text')))), None)
    if warnt:
        titel, zeilen = _warum(str(warnt['text']), namen)
        return dict(out, wer='programm', titel=titel, zeilen=zeilen + ['Das Fräsprogramm hat deshalb selbst angehalten.'])
    eben = {str(m.get('text') or '').strip() for m in v.get('meldungen') or [] if abs((m.get('zeit') or 0) - bis) < 30}
    fw = [t for t in (_deutsch(str(x)) for x in v.get('fw_fehler') or [] if int(v.get('halt_grund') or 0) != 1 or str(x).strip() in eben) if t]
    if fw:
        return dict(out, zeilen=list(dict.fromkeys(fw)))
    if int(v.get('halt_grund') or 0) == 1:
        return dict(out, zeilen=['Der rote Knopf an der Fräse, die Makera-App oder ein anderes Programm. Aus vibeFab kam es nicht.'])
    return out


def kurz(g):
    return ' '.join([g['titel'] + '.' if g.get('titel') and g['titel'][-1] not in '.!?' else g.get('titel') or '', *(g.get('zeilen') or [])[:2]]).strip()

"""vibeFab: German as it is written. File names, parameters and Home Assistant's own texts come without umlauts and in lowercase; on a page they are shown like any other text: one function for all of them.

  umlaute(t)     'Laeuft, Duese, Strassenrinnen' -> 'Läuft, Düse, Straßenrinnen'. Words that really have an ae, oe, ue stay (aktuell, neue, Steuer, zuerst, Michael)
  haupt(w)       a word on its own, as in a file name: a noun of the workshop gets its capital (platte, taschen, stiftlöcher, kontrolltürme), anything else stays as it is
  HAND           what every one of Claude's tasks says about hand moves (append it to the task)
  fuer(t)        what is said to Claude: who the owner is (@NAME@, @NAMES@), what the workshop can do (@WERKSTATT@, @DRUCKER@, @BETT@), and in which language the owner reads the answer (sprache=True, once per system text)
  bitte(t)       a sentence of somebody else's about a hand move: 'Brett abnehmen, alle alten Stifte herausziehen.' -> 'Nimm das Brett ab, zieh alle alten Stifte heraus.' What it does not know stays as it is
  aus_ha(t)      a state's text from Home Assistant: umlauts, and only what matters on a tile ('Laeuft, Druck (PETG, Nachlauf 30 min)' -> 'Läuft')"""
import re

HAND = '''
Du hast keine Hände. Was an der Maschine oder am Werkstück zu tun ist, schreibst Du als Aufforderung an ihn („Nimm das Brett ab“, „Zieh die Stifte heraus“), nie so, als tätest Du es selbst.'''

ENGLISCH = '''

LANGUAGE: he reads English. Everything he will see (titles, names, sentences, reasons, answers, labels) is written in plain English, second person, metric units, a decimal point. Where the text above asks for German, English is meant; its limits on length
stay the same. Ids, keys, the fixed values of a field and file names stay exactly as they are given.'''


def fuer(t, sprache=False):
    import werkstatt_einrichtung as E
    t = str(t or '')
    if '@' in t:
        n = E.name()
        for k, v in (('@NAME@', lambda: n), ('@NAMES@', lambda: n + ("'" if n[-1:] in 'sxzß' else 's') if E.genannt() else 'des Nutzers'), ('@SPRACHE@', lambda: {'en': 'English'}.get(E.sprache(), 'German')), ('@DRUCKER@', lambda: _drucker().name() or 'kein 3D-Drucker'),
                     ('@BETT@', lambda: ' x '.join('%d' % v for v in _drucker().nutzbar())), ('@WERKSTATT@', lambda: _koennen().werkstatt())):
            if k in t:
                t = t.replace(k, v())
    return t + ENGLISCH if sprache and E.sprache() == 'en' else t


def _drucker():
    import werkstatt_drucker
    return werkstatt_drucker


def _koennen():
    import werkstatt_koennen
    return werkstatt_koennen


UM = {'a': 'ä', 'o': 'ö', 'u': 'ü', 'A': 'Ä', 'O': 'Ö', 'U': 'Ü'}
BLEIBT = re.compile(r'(?:zu(?:erst|ende|einander|erkannt)|soeben|michael|israel|rapha?el|raffael|rafael|samuel|manuel\w?|noel|joel|zoe|goethe|duett\w*|\w*influen[zc]\w*|po(?:et|esi)\w*|phoenix|koeffizient\w*|koexist\w*|aero\w*|'
                    r'blue\w*|true|value\w*|glue\w*|cue|statue\w*|fluent\w*|does|goes|shoes?|canoe|aloe|oboe\w?|boeing|fuel|duel|suez|dual\w*|\w*(?:akt|man|virt|event|vis|individ|int?ellekt|rit|sex|punkt|konzept|grad|spirit|d)uell\w*)', re.I)
SZ = [(re.compile(a, re.I), b) for a, b in ((r'(?<=stra)ss(?=e)', 'ß'), (r'(?<=gro)ss(?!i)', 'ß'), (r'(?<=grö)ss', 'ß'), (r'(?<=wei)ss(?!ag)', 'ß'), (r'(?<=\bhei)ss', 'ß'), (r'(?<=au)ss(?=e[nr])', 'ß'), (r'(?<=schlie)ss', 'ß'), (r'(?<=gie)ss', 'ß'),
                                            (r'(?<=flie)ss', 'ß'), (r'(?<=mä)ss(?=ig|\b)', 'ß'), (r'(?<=sto)ss', 'ß'), (r'(?<=stö)ss', 'ß'), (r'(?<=\bfu)ss(?!el)', 'ß'), (r'(?<=\bfü)ss', 'ß'), (r'(?<=\bblo)ss', 'ß'), (r'(?<=\bspa)ss', 'ß'),
                                            (r'(?<=\bsü)ss', 'ß'), (r'(?<=grü)ss', 'ß'), (r'(?<=rei)ss(?!ig)', 'ß'), (r'(?<=schwei)ss', 'ß'), (r'(?<=drei)ss(?=ig)', 'ß'), (r'(?<=ma)ss(?=stab)', 'ß'))]


def _wort(w):
    if BLEIBT.fullmatch(w):
        return w
    w = re.sub(r'^([MmHh])ue(?=ll(?:eimer|tonne|sack|beutel|e\b))', lambda m: m[1] + 'ü', w)          # (Muelleimer; "aktuell" and "Duelle" are none)
    w = re.sub(r'(?i)^(auf|un)?(ge|be)([aou])e(?=(?:ff|n[dg]|b|l))', lambda m: (m[1] or '') + m[2] + UM[m[3]], w)          # (geoeffnet, geaendert, geuebt: after an e, but another word begins there)
    w = re.sub(r'(?<![aeiouqAEIOUQ])([aouAOU])e(?=[a-zäöüß])(?!ll(?!en?\b|t|er\b|un|b|s|\b))', lambda m: UM[m[1]], w)
    for a, b in SZ:
        w = a.sub(b, w)
    return w


def umlaute(t):
    return re.sub(r'[A-Za-zÄÖÜäöüß]+', lambda m: _wort(m[0]), str(t or ''))


# what lies on the table and what is cut into it. A word that ends in one of these is one as well (Stiftlöcher, Straßenrinnen, Kontrolltürme)
DING = ('platte[n]?|einlage[n]?|tasche[n]?|stufe[n]?|kanal|kanäle[n]?|widmung(?:en)?|kante[n]?|böden|boden|turm|türme[n]?|schrift(?:en)?|loch|löcher[n]?|seite[n]?|decke|wand|wände[n]?|gesicht(?:er)?|stifte?[n]?|kreuze?|anschlag|anschläge|fase|linie[n]?|'
        'markierung(?:en)?|fuß|füße[n]?|ecke[n]?|rest|rundung(?:en)?|giebel[n]?|blende[n]?|keile?|probe[n]?|rand|ränder|bretter|brett|fläche[n]?|streifen|achse[n]?|rohlinge?|bett|rinne[n]?|fortsetzung|test|wappen|referenz|umrisse?|rahmen|dach|dächer|'
        'leiste[n]?|siegel|haus|häuser|schraube[n]?|griffe?|kontur(?:en)?|nut|nuten|bohrung(?:en)?|gravur(?:en)?|muster|relief|sockel|deckel|stege?|insel[n]?|platine[n]?|bahn|bahnen|laser|holz|epoxid|mitte|tür|türen|fenster|zapfen|auge[n]?|arme?|'
        'bein|beine|kopf|ohr|ohren|zahn|zähne|rüssel|schwanz|bild|logo|text|name|namen|baum|bäume|fluss|see|brücke[n]?|straße[n]?|weges|ring|ringe|kreis|kreise|kugel[n]?|kegel|treppe[n]?|halter|haken|magnet|magnete|gewinde|senkung(?:en)?|passung(?:en)?')
HAUPT = re.compile(r'(?:[a-zäöüß]*)(?:%s)' % DING, re.I)
KEINE = re.compile(r'(?:ab|auf|zu|ver|be|ein|an|aus|fest|um|nach)?(?:decken|streifen|schrauben|blenden|stiften|bahnen|nuten|kanten|namen|rest(?:e|lich)|laser[nt])|decken|wachsen|weges|beiseite|abseits|\w*bohren', re.I)
EIGEN = {'matthias': 'Matthias', 'rudolf': 'Rudolf', 'extern': 'extern'}


def haupt(w):
    k = w.casefold()
    if k in EIGEN:
        return EIGEN[k]
    m = re.fullmatch(r'([a-zäöüß]+)(\d*)', w)          # (what has a capital already is written as its owner wants it)
    if not m or not HAUPT.fullmatch(m[1]) or KEINE.fullmatch(m[1]) and m[1] not in ('streifen', 'schrauben', 'blenden', 'kanten', 'nuten', 'bahnen', 'namen'):
        return w
    return w[:1].upper() + w[1:]


def aus_ha(t):
    t = re.sub(r'\s+', ' ', re.sub(r'\s*\([^)]*\)', '', umlaute(t))).strip(' ,;')
    return 'Läuft' if t.startswith('Läuft,') else t[:1].upper() + t[1:]


# hand moves come as telegrams from whoever planned the job; the user is asked to do them. Only a known verb at the end of a part turns the part round
WOERTER = {'brett': 'das', 'reststück': 'das', 'werkstück': 'das', 'klebeband': 'das', 'kreuz': 'das', 'teil': 'das', 'stück': 'das', 'lasermodul': 'das', 'kabel': 'das', 'kachel': 'die', 'platte': 'die', 'opferplatte': 'die', 'platine': 'die', 'probe': 'die', 'haube': 'die',
           'zange': 'die', 'spannzange': 'die', 'späne': 'die', 'stellen': 'die', 'stifte': 'die', 'schrauben': 'die', 'teile': 'die', 'pratzen': 'die', 'rohling': 'den', 'deckel': 'den', 'stift': 'den', 'fräser': 'den', 'steg': 'den', 'taster': 'den', 'l-winkel': 'den', 'krepp': 'den'}
TUN = {v: b for v, b in (x.split('>') for x in ('abnehmen>nimm|ab herausnehmen>nimm|heraus herausziehen>zieh|heraus abziehen>zieh|ab ziehen>zieh| absaugen>saug|ab aussaugen>saug|aus wenden>wende| umdrehen>dreh|um lösen>lös| durchsägen>säg|durch absägen>säg|ab '
       'einspannen>spann|ein auflegen>leg|auf einlegen>leg|ein aufsetzen>setz|auf einsetzen>setz|ein einstecken>steck|ein festziehen>zieh|fest festkleben>kleb|fest ankleben>kleb|an andrücken>drück|an abschrauben>schraub|ab anschrauben>schraub|an herausdrehen>dreh|heraus '
       'heraustrennen>trenn|heraus schleifen>schleif| abwischen>wisch|ab reinigen>reinige| prüfen>prüf| ansehen>sieh|an messen>miss| vergleichen>vergleich| bewegen>beweg| bereitlegen>leg|bereit lagern>lager| entgraten>entgrate| drehen>dreh| klopfen>klopf| hineinklopfen>klopf|hinein hineindrehen>dreh|hinein setzen>setz| stecken>steck|').split())}
_ZWEI = re.compile(r'^(?P<was>\S+) (?P<a>%s) und (?P<wie>wieder |dann |neu )?(?P<b>%s)(?P<nach>(?: \([^)]*\))?)$' % ((('|'.join(sorted(TUN, key=len, reverse=True))),) * 2), re.I)          # ('Brett abnehmen und wenden')
_TEIL = re.compile(r'^(?P<vor>(?:dann |erst |zuerst |danach |jetzt )?)(?P<was>\S.*?) (?P<verb>liegen lassen|%s)(?P<nach>(?: \([^)]*\))?)$' % '|'.join(sorted(TUN, key=len, reverse=True)), re.I)


ES = {'das': 'es', 'die': 'sie', 'den': 'ihn'}


def _dreh(teil, gross, davor):
    """one part turned round, and the word for what it is about (davor: that of the part before: 'neues Klebeband, aufsetzen' means the board)"""
    if teil.lower().startswith('bitte ') and teil[6:].lower() in TUN:          # ('Bitte absaugen', a stop in the file itself)
        tu, hin = TUN[teil[6:].lower()].split('|')
        return ' '.join(q for q in (tu.capitalize() if gross else tu, 'bitte', hin) if q), davor
    if davor and teil.lower() in TUN:
        tu, hin = TUN[teil.lower()].split('|')
        return ' '.join(q for q in (tu, ES[davor], hin) if q), davor
    z = _ZWEI.match(teil)
    if z and z['was'].lower() in WOERTER:
        art = WOERTER[z['was'].lower()]
        (a, x), (b, y) = TUN[z['a'].lower()].split('|'), TUN[z['b'].lower()].split('|')
        s = ' '.join(q for q in (a, art, z['was'], x, 'und', b, ES[art], (z['wie'] or '').strip().lower(), y) if q) + z['nach']
        return s[:1].upper() + s[1:] if gross else s, art
    m = _TEIL.match(teil)
    if not m or re.search(r'\b(?:und|%s)\b' % '|'.join(TUN), m['was'], re.I) or re.match(r'(?:wird|werden|ist|sind|soll|muss|kann|du|er|sie|es|die fräse|der server)\b', m['was'], re.I):
        return None
    was, verb = m['was'], m['verb'].lower()
    art = WOERTER.get(was.split(' ')[0].lower()) or {'das': 'das', 'die': 'die', 'den': 'den', 'alle': 'die'}.get(was.split(' ')[0].lower())
    if was.split(' ')[0].lower() in WOERTER:
        was = '%s %s' % (art, was)
    elif not re.match(r'(?:das|die|den|alle|beide|zwei|drei|vier|\d|[A-ZÄÖÜ]\d)', was):          # (what that is, is not known here: better a telegram than a wrong sentence)
        return None
    tu, hin = ('lass', 'liegen') if verb == 'liegen lassen' else TUN[verb].split('|')
    s = ' '.join(x for x in (m['vor'].strip().lower(), tu, was, hin) if x) + m['nach']
    return s[:1].upper() + s[1:] if gross else s, art


def bitte(t):
    t = re.sub(r'(^|[.;] )Prüfen: ', r'\1Prüf: ', str(t or ''))
    out, t = [], re.sub(r'\(([^()]+)\)', lambda m: '(%s)' % bitte(m[1]), t)
    for stueck in re.split(r'(?<=[.!?:])(\s+)', t):          # (sentence by sentence, and in it part by part)
        punkt = re.search(r'[.!?:]*$', stueck)[0]
        teile = re.split(r'(,\s+|;\s+)(?![^(]*\))', stueck[:len(stueck) - len(punkt)] if punkt else stueck)
        art = None
        ganz = ''.join(teile)
        if len(teile) > 1 and not any(_TEIL.match(q) or q.lower() in TUN for q in teile[:-1:2]) and re.match(r'(?:\d|die|das|den|alle|beide|zwei)\b', ganz, re.I):          # ('2 Schrauben, höchstens 16 mm lang, in die Löcher drehen': one part, for all its commas)
            neu = _dreh(ganz, True, None)
            if neu:
                teile = [neu[0]]
        for i in range(0, len(teile), 2):
            neu = _dreh(teile[i], i == 0 or teile[i][:1].isupper() and teile[i - 1].startswith(';'), art)
            if neu:
                teile[i], art = neu
        out.append(''.join(teile) + punkt)
    return ''.join(out)

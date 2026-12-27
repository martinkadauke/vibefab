"""vibeFab: what the X2D's error numbers mean, in plain words. The printer sends numbers only, of two kinds:

  print_error  '0300_8003'               why the print waits (8…), was given up (4…) or what somebody standing at the printer should do (C…)
  HMS          '0300_9600_0003_0001'     a warning of one part; the first digits of its second half say how bad: 1 fatal, 2 serious, 3 common, 4 note

  klartext(code) -> {stufe: stopp|achtung|info|'' (never worth a notice), titel, tun, art, bekannt}
  art: 'selbst' the user did it · 'geplant' a pause that is in the file · 'leer' filament used up · '' anything else

Only what an owner of this printer meets is written out. The rest keeps its number, to look up at the maker's (wiki.bambulab.com)."""
import re

_AN = 'Dann am Drucker weiter'

# ---------------------------------------------------------------- print_error, by its two halves
# filament on its way: the same second half for the AMS (07 and the unit), the spool outside left (07FE) and right (07FF)
WEG = {
    '8001': ('Filament lässt sich nicht abschneiden', 'Sieh das Messer am Druckkopf an'),
    '8002': ('Das Messer am Druckkopf klemmt', 'Zieh den Hebel heraus. ' + _AN),
    '8003': ('Altes Filament steckt fest', 'Zieh es von Hand heraus. ' + _AN),
    '8004': ('Filament geht nicht zurück', 'Sieh Spule und Schlauch an'),
    '8005': ('Filament kommt nicht', 'Schneid das Ende gerade ab, prüf die Spule'),
    '8006': ('Filament kommt nicht im Druckkopf an', 'Schieb es hinein, bis es nicht weiter geht'),
    '8007': ('Kommt Filament aus der Düse?', 'Sieh am Drucker nach und bestätige'),
    '8010': ('Die Spule klemmt', 'Sieh Spule und Filament an'),
    '8011': ('Filament ist leer', 'Leg eine neue Spule ein. ' + _AN),
    '8012': ('Der Drucker findet das Fach nicht', 'Tipp am Drucker auf Fortsetzen'),
    '8013': ('Altes Filament geht nicht heraus', 'Düse verstopft? Sieh am Drucker nach'),
    '8016': ('Es kommt zu wenig Filament', 'Sieh Düse und Spule an'),
    '8017': ('Das AMS trocknet gerade', 'Beende erst das Trocknen'),
    '801A': ('Filament ist leer', 'Leg eine neue Spule ein. ' + _AN),
    '801B': ('AMS ist nicht verbunden', 'Sieh das Kabel zum AMS an'),
    '801C': ('AMS ist nicht verbunden', 'Sieh das Kabel zum AMS an'),
    '8020': ('Der Düsenwechsel klappt nicht', 'Sieh am Druckkopf nach'),
    '8021': ('Das AMS ist nicht eingerichtet', 'Sieh am Drucker nach'),
    '8023': ('Das AMS ist zu warm', 'Lass es abkühlen'),
    '8024': ('Der Düsenwechsel klappt nicht', 'Sieh am Druckkopf nach'),
    '8030': ('Filament ist leer', 'Leg eine neue Spule ein. ' + _AN),
    'C008': ('AMS ist nicht verbunden', 'Sieh das Kabel zum AMS an, es geht dann von selbst weiter'),
}
LEER = {'8011', '801A', '8030'}

FEHLER = {
    # the user did it, or it is in the file
    '0300_400C': ('Druck abgebrochen', '', 'selbst'), '0500_400E': ('Druck abgebrochen', '', 'selbst'), '0300_8013': ('Pause', '', 'selbst'),
    '0300_8001': ('Geplante Pause', 'Am Drucker weiter, wenn Du so weit bist', 'geplant'),
    # given up
    '0300_4000': ('Der Drucktisch findet seinen Nullpunkt nicht', 'Liegt etwas unter oder auf dem Bett?'), '0300_4002': ('Das Bett ließ sich nicht vermessen', 'Säubere Platte und Düse'),
    '0300_4006': ('Die Düse ist verstopft', 'Reinige die Düse'), '0300_4008': ('Das AMS konnte das Filament nicht wechseln', 'Sieh Spule und Schlauch an'),
    '0300_4009': ('Der Druckkopf findet seinen Nullpunkt nicht', 'Steht ihm etwas im Weg?'), '0300_400D': ('Nach dem Stromausfall ging es nicht weiter', 'Starte den Druck neu'),
    '0300_4010': ('Der Abstand der Düsen ließ sich nicht messen', 'Säubere die Düsen, dann starte neu'), '0300_4013': ('Das AMS trocknet gerade', 'Beende erst das Trocknen'),
    '0300_4016': ('Die Düse ließ sich nicht reinigen', 'Säubere die Düse von Hand'), '0300_401F': ('Die Düse fehlt oder sitzt nicht', 'Setz die Düse ein'),
    '0300_4020': ('Die Düse fehlt oder sitzt nicht', 'Setz die Düse ein'), '0300_4023': ('Der Druckkopf ist hängen geblieben', 'Steht ihm etwas im Weg?'),
    '0300_4057': ('Der Drucktisch ist hängen geblieben', 'Liegt etwas darunter?'), '0300_404B': ('Tür oder Deckel war offen', 'Mach zu, dann starte neu'),
    '0300_404D': ('Noch zu heiß vom letzten Druck', 'Lass ihn abkühlen, dann starte neu'), '0300_408A': ('Netzplatine ist kaputt', 'Zieh sofort den Stecker'),
    '0500_4002': ('Die Druckdatei passt nicht', 'Slice sie neu, lad sie neu'), '0500_4003': ('Die Druckdatei passt nicht', 'Slice sie neu, lad sie neu'), '0500_400A': ('Der Dateiname passt nicht', 'Nenn sie um, lad sie neu'),
    '0500_400C': ('Es steckt kein Speicher im Drucker', 'Steck den USB-Stick ein'), '0500_4006': ('Der Speicher im Drucker ist voll', 'Lösch alte Dateien'), '0500_4015': ('Der Speicher im Drucker ist voll', 'Lösch alte Dateien'),
    '0500_4037': ('Die Datei ist für einen anderen Drucker', 'Slice sie neu'), '0500_4038': ('Die Datei ist für eine andere Düse', 'Wechsle die Düse oder slice neu'), '0500_4046': ('Die Druckdatei passt nicht', 'Slice sie neu, lad sie neu'),
    '0500_4057': ('Dieses Filament braucht eine härtere Düse', 'Wechsle die Düse'),
    # waits
    '0300_8000': ('Pause ohne bekannten Grund', 'Sieh am Drucker nach'), '0300_8002': ('Die erste Schicht sieht schlecht aus', 'Sieh ihn an: weiter oder abbrechen?'),
    '0300_8003': ('Spaghetti erkannt', 'Sieh ihn an: weiter oder abbrechen?'), '0300_8004': ('Filament ist leer', 'Leg eine neue Spule ein. ' + _AN, 'leer'),
    '0300_8005': ('Abdeckung vom Druckkopf ist ab', 'Setz sie wieder auf. ' + _AN), '0300_8006': ('Druckplatte nicht erkannt', 'Leg die Platte gerade auf. ' + _AN),
    '0300_8007': ('Der Strom war weg', 'Am Drucker weiter oder abbrechen'), '0300_8008': ('Die Düse hält ihre Temperatur nicht', 'Sieh am Drucker nach'),
    '0300_8009': ('Das Bett hält seine Temperatur nicht', 'Sieh am Drucker nach'), '0300_800A': ('Der Abfallschacht ist voll', 'Leer ihn. ' + _AN),
    '0300_800B': ('Das Messer am Druckkopf klemmt', 'Zieh den Hebel heraus. ' + _AN), '0300_800C': ('Der Druckkopf ist angestoßen', 'Ist das Teil versetzt? ' + _AN),
    '0300_800D': ('Es kommt zu wenig Filament', 'Sieh Düse und Spule an'), '0300_800E': ('Die Druckdatei fehlt', 'Steckt der USB-Stick?'), '0300_800F': ('Die Tür ist offen', 'Mach zu. ' + _AN),
    '0300_8010': ('Der Lüfter am Druckkopf steht', 'Sieh nach, ob er schmutzig ist'), '0300_8011': ('Es liegt eine andere Druckplatte', 'Tausch die Platte oder slice neu'),
    '0300_8014': ('An der Düse klebt Filament', 'Säubere die Düse'), '0300_8015': ('Filament ist leer', 'Leg eine neue Spule ein. ' + _AN, 'leer'), '0300_8016': ('Die Düse ist verstopft', 'Reinige die Düse'),
    '0300_8017': ('Auf dem Bett liegt etwas', 'Räum es weg. ' + _AN), '0300_8018': ('Der Bauraum hält seine Temperatur nicht', 'Sieh am Drucker nach'), '0300_8019': ('Es liegt keine Druckplatte', 'Leg eine Platte auf. ' + _AN),
    '0300_801A': ('Es kommt zu wenig Filament', 'Sieh Düse und Spule an'), '0300_801C': ('Es kommt zu wenig Filament', 'Sieh Düse und Spule an'), '0300_801E': ('Es kommt zu wenig Filament', 'Sieh Düse und Spule an'),
    '0300_8021': ('Die Düse sitzt nicht richtig', 'Prüf die Düse'), '0300_8022': ('Der Drucktisch klemmt', 'Liegt etwas darunter?'), '0300_802F': ('Es kommt kein Filament', 'Sieh Düse und Spule an'),
    '0300_8042': ('Tür oder Deckel ist offen', 'Mach zu. ' + _AN), '0300_8059': ('Der Druckkopf ist angestoßen', 'Ist das Teil versetzt? ' + _AN),
    '0300_8062': ('Der Bauraum ist zu warm', 'Mach die Tür auf'), '0300_8063': ('Der Bauraum ist zu warm', 'Mach Tür und Deckel auf'), '0300_8064': ('Der Bauraum ist zu warm', 'Mach Tür und Deckel auf'),
    '0500_8013': ('Die Druckdatei fehlt', 'Steckt der USB-Stick?'), '0500_8036': ('Die Datei ist für einen anderen Drucker', 'Slice sie neu'), '0500_803C': ('Die Datei ist für eine andere Düse', 'Wechsle die Düse oder slice neu'),
    '0500_8051': ('Es liegt eine andere Druckplatte', 'Tausch die Platte oder slice neu'), '0500_8053': ('Die Datei ist für eine andere Düse', 'Wechsle die Düse oder slice neu'),
    '0500_8061': ('Es liegt keine Druckplatte', 'Leg eine Platte auf. ' + _AN), '0500_8062': ('Druckplatte nicht erkannt', 'Leg die Platte gerade auf. ' + _AN), '0500_806E': ('Auf dem Bett liegt etwas', 'Räum es weg. ' + _AN),
    '0500_8072': ('Die Kamera ist verdeckt', 'Sieh die Kamera an'), '0500_8084': ('Die Kamera ist schmutzig', 'Säubere die Kamera'),
    '0C00_8001': ('Die erste Schicht sieht schlecht aus', 'Sieh ihn an: weiter oder abbrechen?'), '0C00_8005': ('Der Abfallschacht ist voll', 'Leer ihn. ' + _AN), '0C00_8009': ('Druckplatte nicht erkannt', 'Leg die Platte gerade auf. ' + _AN),
    '0C00_8015': ('Auf dem Bett liegt etwas', 'Räum es weg. ' + _AN), '0C00_8017': ('Auf dem Bett liegt etwas', 'Räum es weg. ' + _AN), '0C00_803F': ('An der Düse klebt Filament', 'Säubere die Düse'),
    '0C00_8040': ('Es kommt kein Filament', 'Sieh Düse und Spule an'), '0C00_8042': ('Spaghetti erkannt', 'Sieh ihn an: weiter oder abbrechen?'), '0C00_8043': ('An der Düse klebt Filament', 'Säubere die Düse'),
}
# heat or fire out of control: the one case where the user should pull the plug first and read later
GEFAHR = {'0300_408A', '0300_8044', '0300_806E', '0300_806F', '0300_8070', '0300_C056'}
FEHLER.update({'0300_8044': ('Feuer im Drucker', 'Geh sofort hin, zieh den Stecker'), '0300_C056': ('Feuer im Drucker', 'Geh sofort hin, zieh den Stecker'), '0300_806E': ('Heizung der Düse ist defekt', 'Zieh sofort den Stecker'),
               '0300_806F': ('Heizung des Betts ist defekt', 'Zieh sofort den Stecker'), '0300_8070': ('Heizung im Bauraum ist defekt', 'Zieh sofort den Stecker')})

# ---------------------------------------------------------------- HMS: (pattern, level or None = by its own digit, title, what to do). {f} is the slot of the AMS, 1 to 4
HMS = [(re.compile(m), s, t, w) for m, s, t, w in (
    # what the user sees anyway, what passes by itself, what concerns only the maker's cloud: never a notice
    (r'0300_9[67]00_0003_0001|0500_0400_0003_0008|0C00_0300_0003_000B|0500_0200_.*|0500_0400_0002_001.|0700_3.00_.*|0700_2.00_0002_0057|0700_2.00_0003_0001', '', '', ''),
    (r'0300_0100_0003_.*|0300_9400_0003_.*|0300_1800_0003_.*|0500_0400_0003_005[47]|0700_5600_0003_0001|0700_5[12]00_0003_.*|0700_5500_.*|0700_2500_0002_0001|0C00_0300_0002_0004|0C00_0300_0002_000F', '', '', ''),
    (r'0500_0600_0002_007[01]', '', '', ''),          # (stands on printers that are fine; the maker has no words for it either)
    (r'0300_9600_0001_0001|0300_9700_0001_0001', 'achtung', 'Tür oder Deckel ist offen', 'Mach zu. ' + _AN),
    # filament
    (r'0700_2(?P<f>.)00_0002_000[12]', 'achtung', 'Filament in Fach {f} ist leer', 'Leg eine neue Spule ein. ' + _AN),
    (r'0700_2(?P<f>.)00_0003_0002', 'info', 'Fach {f} ist leer', 'Es geht mit dem nächsten Fach weiter'),
    (r'0700_2(?P<f>.)00_0002_000[345]', 'achtung', 'Filament in Fach {f} ist gebrochen', 'Zieh die Reste heraus'),
    (r'0700_[127](?P<f>.)00_000[12]_....|0700_6(?P<g>.)00_000[12]_....', 'achtung', 'Filament in Fach {f} hakt', 'Sieh Spule und Schlauch an'),
    (r'0700_0[12]00_000[12]_....|0700_4.00_000[12]_....', 'achtung', 'Filament am AMS hakt', 'Sieh Spule und Schlauch an'),
    (r'0700_5000_0002_....', 'achtung', 'AMS ist nicht verbunden', 'Sieh das Kabel zum AMS an'),
    (r'0700_9600_0001_0001', 'stopp', 'Das AMS wird zu heiß', 'Zieh sofort den Stecker'),
    (r'0700_9700_0003_0001', '', '', ''),
    (r'0700_[89]..._....(?:_....)?', None, 'Das AMS heizt nicht richtig', 'Sieh am Drucker nach'),
    (r'07FE_2000_0002_000[12]', 'achtung', 'Filament links außen ist leer', 'Leg eine neue Spule ein. ' + _AN), (r'07FF_2000_0002_000[12]', 'achtung', 'Filament rechts außen ist leer', 'Leg eine neue Spule ein. ' + _AN),
    (r'07FE_[267]000_0002_....', 'achtung', 'Filament links außen hakt', 'Sieh Spule und Schlauch an'), (r'07FF_[267]000_0002_....', 'achtung', 'Filament rechts außen hakt', 'Sieh Spule und Schlauch an'),
    (r'07F[EF]_[48].00_000[12]_....', None, 'Der Düsenwechsel klemmt', 'Sieh am Druckkopf nach'),
    # the print itself
    (r'0C00_0300_0003_00(?:08|1B)', 'achtung', 'Spaghetti erkannt', 'Sieh den Druck an'), (r'0C00_0300_0003_0007', 'achtung', 'Die erste Schicht sieht schlecht aus', 'Sieh den Druck an'),
    (r'0C00_0300_0003_00(?:0D|10)', 'achtung', 'Es kommt kein Filament', 'Sieh Düse und Spule an'), (r'0C00_0300_0003_0006', 'achtung', 'Der Abfallschacht ist voll', 'Leer ihn bald'),
    (r'0C00_0300_0002_0010', 'achtung', 'Auf dem Bett liegt etwas', 'Räum es weg'), (r'0C00_0300_0002_00(?:0E|1C)|0300_1A00_0002_000[12]', 'achtung', 'An der Düse klebt Filament', 'Säubere die Düse'),
    (r'0C00_0300_0002_000C', 'achtung', 'Druckplatte nicht erkannt', 'Leg die Platte gerade auf'), (r'0C00_0300_0002_001[2-8D]', 'info', 'Die Kamera erkennt gerade nichts', 'Säubere die Kamera oder starte den Drucker neu'),
    (r'0C00_.*', None, 'Die Kamera meldet etwas', 'Sieh am Drucker nach'),
    (r'0300_0D00_0001_000[BC]|0300_(?:18|25)00_0001_000[56]', 'achtung', 'Der Drucktisch klemmt', 'Liegt etwas darunter oder darauf?'), (r'0300_0D00_0002_0001', 'achtung', 'Düse oder Platte ist nicht sauber', 'Säubere beide'),
    (r'0300_0D00_000[12]_....', 'achtung', 'Die Druckplatte liegt nicht richtig', 'Leg die Platte gerade auf'), (r'0300_1200_0002_0001', 'achtung', 'Abdeckung vom Druckkopf ist ab', 'Setz sie wieder auf'),
    # the machine
    (r'0300_0100_0001_.*', 'stopp', 'Das Bett heizt nicht richtig', 'Schalt ihn aus und lass ihn abkühlen'), (r'0300_0200_0001_0009', 'achtung', 'Die Düse sitzt nicht richtig', 'Prüf die Düse'),
    (r'0300_0200_0001_.*', 'stopp', 'Die Düse heizt nicht richtig', 'Schalt ihn aus und lass ihn abkühlen'), (r'0300_(?:03|17)00_000[12]_....', None, 'Der Lüfter am Druckkopf ist zu langsam', 'Sieh nach, ob er schmutzig ist'),
    (r'0300_(?:18|25)00_0001_.*', 'achtung', 'Die Düse sitzt nicht richtig', 'Prüf die Düse'), (r'0300_9[123]00_000[12]_....', None, 'Der Bauraum heizt nicht richtig', 'Sieh am Drucker nach'),
    (r'0300_9[67]00_0001_000[234]', 'info', 'Der Türsensor ist gestört', 'Sieh den Stecker an der Tür an'),
    (r'0500_0100_0003_00(?:04|05|06|07|15)|0500_0300_0002_0020|0500_0600_0002_0072', 'info', 'Der Speicher im Drucker ist voll oder gestört', 'Sieh den USB-Stick an, lösch alte Dateien'),
    (r'0500_0100_0002_....|0500_0600_0002_00(?:0[1-4]|3[1-4])', 'info', 'Eine Kamera im Drucker fehlt', 'Starte den Drucker neu'), (r'0500_0400_000[23]_000[79]', 'info', 'Das Bett ist heiß für dieses Filament', 'Lass die Tür offen'),
    (r'0500_0300_0001_.*', 'stopp', 'Ein Teil des Druckers meldet sich nicht', 'Schalt ihn aus und wieder ein'),
)]
STUFE = {'1': 'stopp', '2': 'achtung', '3': 'info', '4': ''}


def druckfehler(n):
    """print_error as the printer sends it (a number) -> '0300_8003'; '' for none"""
    n = int(n or 0) & 0xFFFFFFFF
    return '%04X_%04X' % (n >> 16, n & 0xFFFF) if n else ''


def hms(attr, code):
    """one entry of its HMS list -> '0300_9600_0003_0001'"""
    a, c = int(attr or 0) & 0xFFFFFFFF, int(code or 0) & 0xFFFFFFFF
    return '%04X_%04X_%04X_%04X' % (a >> 16, a & 0xFFFF, c >> 16, c & 0xFFFF)


def klartext(code):
    code = str(code or '').upper().replace('HMS_', '')
    aus = lambda stufe, titel, tun='', art='', bekannt=True: dict(code=code, stufe=stufe, titel=titel, tun=tun, art=art, bekannt=bekannt)
    if re.fullmatch(r'[0-9A-F]{4}(?:_[0-9A-F]{4}){3}', code):
        for muster, stufe, titel, tun in HMS:
            m = muster.fullmatch(code)
            if m:
                fach = next((v for v in m.groupdict().values() if v), '0')
                return aus(STUFE.get(code[13], 'info') if stufe is None else stufe, titel.format(f=int(fach, 16) % 4 + 1), tun, 'leer' if ' ist leer' in titel else '')
        return aus(STUFE.get(code[13], 'info'), 'Der Drucker meldet etwas', 'Code ' + code, bekannt=False)
    if not re.fullmatch(r'[0-9A-F]{4}_[0-9A-F]{4}', code):
        return aus('', '')
    a, b = code.split('_')
    stufe = {'4': 'stopp', '8': 'achtung', 'C': 'info'}.get(b[0], 'achtung')
    if code in FEHLER:
        f = FEHLER[code]
        return aus('stopp' if code in GEFAHR else stufe, f[0], f[1], f[2] if len(f) > 2 else '')
    if re.match(r'(?:07|12|18)(?:0[0-7]|F[EF])$', a) and b in WEG:
        t, w = WEG[b]
        if b in LEER:
            t = {'FE': 'Filament links außen ist leer', 'FF': 'Filament rechts außen ist leer'}.get(a[2:], t)
        return aus(stufe, t, w, 'leer' if b in LEER else '')
    # (a number nobody wrote down here: its first digit still says whether it waits, gave up or only tells something)
    return aus('' if b[0] == 'C' else stufe, {'4': 'Druck abgebrochen'}.get(b[0], 'Der Drucker wartet auf Dich'), 'Code ' + code, bekannt=False)

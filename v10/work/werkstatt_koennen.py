"""vibeFab: what the machines can do, in words, for whoever plans or judges: the planner (werkstatt_plan), other sessions (werkstatt_mcp), the project's agent (werkstatt_fertigbar). Every number here comes from the code that computes
(cam_rundmass, cam_metall through werkstatt_cam.bits) and from the bits that are really there. Before, each of them had sentences of its own, written once and never updated: the 4th axis was listed with "17 mm in Metall", and a chess
pawn came out 28 mm high, although a figure had been milled on it out of a 50 mm block."""
import cam_rundmass as RM
import werkstatt_drucker as DR
import werkstatt_einrichtung as E

KLOTZ = (50, 50, 100)          # (mm) an example everybody can picture
# minutes per cm³ of chips, smoothing and all (cam_rund, measured: a chess pawn, 47 mm across and 72 mm high, out of that block: 187 cm³ in 30 hours; brass by its values against that)
SPAN, FIGUR = dict(alu=10, messing=50), 30


def _tief(profil, bis, sonst):
    """how deep the longest flat bit for this material reaches that is no thicker than that"""
    try:
        import werkstatt_cam as C
        l = [float(w['l']) - 1 for w in C.bits()['fraeser'].get(profil) or [] if w['typ'] == 'flach' and 2.4 <= float(w['d']) <= bis and w.get('anzahl', 1)]
        return round(max(l)) if l else sonst
    except Exception as e:          # (the catalogue cannot be read just now: the plan is still a plan)
        print('koennen:', type(e).__name__, str(e)[:160], flush=True)
        return sonst


def fraeser(profil):
    """the bits for this material as the owner has them, in one line"""
    try:
        import werkstatt_cam as C
        zahl = lambda v: ('%g' % v).replace('.', ',')
        d = C.bits()
        l = [w for w in d['fraeser'].get(profil) or [] if w.get('anzahl', 1)] + [w for w in d['kugeln'].get(profil) or [] if w.get('anzahl', 1)]
        art = lambda w: 'Kugel ' if w['typ'] == 'kugel' else 'spitz ' if w['typ'] in ('v', 'fase') else ''
        return ', '.join(dict.fromkeys('%sØ %s, schneidet %s tief' % (art(w), zahl(w['d']), zahl(w['l'])) for w in l))
    except Exception as e:
        print('koennen:', type(e).__name__, str(e)[:160], flush=True)
        return ''


def kugel(sonst=3.175):
    """the ball that smooths all round: nothing comes out finer than it is thick"""
    try:
        import werkstatt_cam as C
        return max(float(w['d']) for w in C.bits()['kugeln']['alu'] if w.get('anzahl', 1))
    except Exception:
        return sonst


def rundum():
    """what fits on the 4th axis: (thickest part, longest, thickest bar, the longest out of the block above)"""
    return RM.DICK_MAX, RM.LANG_MAX, RM.STANGE, int(RM.lang(KLOTZ[2], KLOTZ[0]))


def fraese(kurz=False):
    dick, lang, stange, hoch = rundum()
    rund = ('Rundum auf der 4. Achse (sie dreht das Werkstück): der Weg für alles, was rund oder von allen Seiten geformt ist, wie gedrechselt, nur auch eckig oder als Figur: Schachfiguren, Griffe, Knäufe, Säulen, Wellen, Tiere. '
            'Holz, Aluminium, Messing und Kunststoff gleich: das Teil bis %d mm dick und %d mm lang, aus Vierkant- oder Rundstange bis %d mm. Aus einem Klotz %d × %d × %d wird ein Teil bis %d mm dick und %d mm hoch. '
            'Ein Ende hängt am Futter, wird zuletzt abgesägt und muss dort dick genug sein (Metall mindestens etwa 7 mm). Dünne Wellen als Rundstahl kaufen und die Enden aufstecken. Verfahren dann „CNC milling on the Carvera (vibemill), 4th axis“.'
            % (dick, lang, stange, *KLOTZ, dick, hoch) +
            ' Rundum arbeiten nur ein Schaftfräser und der Kugelfräser Ø %s, beide von außen, quer zur Achse: Rillen, Kerben und Mulden mindestens %s mm breit und im Grund rund, jede Innenkante mit mindestens R %s ausgerundet, auch der Übergang zu Kragen und Fuß. '
            'Nichts Hinterschnittenes (unter Kinn, Bauch oder Kragen muss der Fräser von der Seite oder schräg von außen gerade hineinsehen können), keine Schlitze und keine Höhlung vom Ende her. Feine Zeichnung (Mähne, Augen, Falten) als weiche Wellen und flache Mulden, nicht als Schnitte.'
            % tuple(('%.1f' % v).replace('.', ',') for v in (kugel(), kugel() + .6, kugel() / 2 + .1)))
    if kurz:
        return rund
    return ('Makera Carvera Air: Fräse mit 3 Achsen, dazu eine 4. Achse, Werkzeugwechsler. Holz, Aluminium, Messing und Kunststoff laufen automatisch durch die CAM. Kein Stahl.\n'
            '  Von oben: 2,5D und Schrägen, 1 bis 2 Aufspannungen. Was ausgeschnitten wird, darf am Stück höchstens etwa 255 × 170 mm groß sein, das Brett dafür ringsum etwa 18 mm größer. Längere Teile bis etwa 500 mm (höchstens 195 breit) aus einem Stück in mehreren Lagen: '
            'Das Werkstück wird dazwischen verschoben. Innenecken mindestens R 1,6 mm. Taschen und Kanten in Holz bis etwa %d mm tief, in Metall bis %d mm.\n  %s\n'
            '  Zeit in Metall: Alu etwa %d Minuten je cm³ Späne, Messing etwa %d, mit Glätten, gezählt vom Rohling auf der ganzen freien Länge. Zum Vergleich: Eine Figur Ø %d × %d aus diesem Klotz in Alu dauert rund %d Stunden. Die Fräse läuft dabei allein, auch über Nacht und in mehreren Dateien: Eine Alu-Figur aus einem Klotz %d × %d × %d lief mehrere Tage. Lange Laufzeit ist kein Grund, ein Teil kleiner zu machen; '
            'nenn die Stunden. Weniger Späne macht ein Rohling, der knapp passt, zum Beispiel eine Rundstange.'
            % (_tief('holz', 3.3, 24), _tief('alu', 3.3, 11), rund, SPAN['alu'], SPAN['messing'], dick, hoch, FIGUR, *KLOTZ))


def drucker():
    """the printer in one line, '' without one"""
    if not DR.da():
        return ''
    b, r = DR.nutzbar(), DR.zweite()
    return '%s: Teile bis %d × %d × %d mm%s, %s, AMS. %s.' % (DR.name(), *b, ' (zwei Düsen gleichzeitig: %d × %d)' % (int(DR.bett()[0] - r['x'][0]), b[1]) if DR.zwei() and r['x'][0] else ' (zwei Düsen)' if DR.zwei() else '',
                                                              'geschlossene Kammer' if DR.kammer() else 'offen, ohne geschlossene Kammer', ', '.join(DR.filamente()))


EINLAGE = '''Bunte Einlagen aus Epoxid im Holz (Wappen, Schrift): Die Fräsjobs dazwischen plant die CAM allein, auch das Planfräsen nach jedem Guss und die Reihenfolge. Jede Farbe hat ihren eigenen Guss, in der Reihenfolge, die er nennt. Zum Wiederfinden lässt sie im Abfall drei Türme stehen, die die 3D-Probe nach jedem Auflegen misst. Türme, Stifte und Taschen dafür sind also keine Teile des Plans; dass es sie gibt, sagst Du in den Schritten.'''


def werkstatt():
    """what stands in the workshop, line by line, for whoever plans"""
    f = E.fraese()
    z = [drucker() or 'Kein eigener 3D-Drucker: Gedruckte Teile lässt er drucken.']
    z += [fraese(), 'Laser an der Carvera: Gravur in Holz und MDF, sehr dünne Zuschnitte.'] if f else ['Keine CNC-Fräse: Holz und Platten sägt und bohrt er von Hand, Metallteile und Genaues lässt er fertigen.']
    z += ['Platinen: %s bestellt (PCBWay, zwei Lagen, feine Bauteile).' % ('selbst gefräst (einseitig, bis 140 × 95 mm, bedrahtete Teile) oder' if f else 'werden'),
          'Von Hand: Löten, Sägen, Bohren, Kleben, Schleifen, Ölen, Silikonformen, Epoxidguss in Silikon%s.' % (' oder in gefräste Taschen im Holz' if f else '')]
    z += [EINLAGE] if f else []
    z += [('Zu Hause läuft Home Assistant; ' if E.wert('zuhause', 'adresse') else '') + 'ESP32 mit ESPHome ist der normale Weg für alles Vernetzte. Keine Cloud.']
    return '\n'.join('- ' + x for x in z)


def anleitung(datei):
    """docs/playbook/werkstatt.md for this workshop: "<!-- nur: drucker -->" … "<!-- /nur -->" only where there is one (also: zwei for two nozzles, fraese, kelvin), @WERKSTATT@ and the others filled in"""
    import re
    import werkstatt_kelvin as K
    import werkstatt_worte as WORTE
    with open(datei, encoding='utf-8') as f:
        t = f.read()
    da = dict(drucker=DR.da(), zwei=DR.da() and DR.zwei(), fraese=bool(E.fraese()), kelvin=K.an())
    for _ in range(3):          # (one may lie in another: from the inside out)
        t = re.sub(r'<!-- nur: (\w+) -->\n((?:(?!<!-- /?nur)[\s\S])*?)<!-- /nur -->\n?', lambda m: m[2] if da.get(m[1]) else '', t)
    return WORTE.fuer(t)


def zu_gross(dick, lang):
    """a part all round of these measures -> what is wrong with it, or ''"""
    d, l, _, _ = rundum()
    if dick > d + .05:
        return 'Rundum auf der 4. Achse gehen höchstens %d mm Dicke.' % d
    return 'Rundum auf der 4. Achse gehen höchstens %d mm Länge.' % l if lang > l + .05 else ''

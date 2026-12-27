"""vibeFab: drying filament, both in the AMS and in the printer itself.

The X2D takes no such order from outside: its firmware wants every command signed (Home Assistant's integration refuses drying for the same reason), as
long as its developer mode is off. So the page says what is known and does the thinking: what lies in the box, what this material needs, what has to come
out first because it would go soft, and the three taps at the printer's display. While it dries the page shows the rest of the time, and at the end a
message comes (werkstatt_meldungen).

The numbers are Bambu Studio's own for the X2D (02.08, filament_dev_*): what the AMS 2 Pro does, what the heated bed does, and from which temperature a
spool of it loses its shape in the box."""

WERTE = {          # {material: ((°C, h) in the AMS, (°C, h) on the bed, °C from which it gets soft in the AMS)}
    'PLA': ((45, 12), (70, 12), 45), 'PETG': ((65, 12), (80, 12), 75), 'TPU': ((65, 12), (90, 16), 45), 'ABS': ((65, 12), (90, 12), 90), 'ASA': ((65, 12), (90, 12), 100),
    'PC': ((65, 12), (90, 12), 105), 'PCTG': ((65, 12), (80, 12), 75), 'PA': ((65, 12), (90, 18), 90)}
KNAPP = {'TPU': 75, 'ABS': 80, 'ASA': 80, 'PC': 80, 'PA': 80}          # (what it would really need: more than the 65 °C this AMS reaches)
SCHRITTE = {
    'ams': ['Tipp am Display des Druckers beim AMS auf Trocknen.', 'Wähl {stoff}: {grad} °C, {stunden} h.', 'Starte es. Solange es trocknet, kann er nicht drucken.'],
    'bett': ['Räum das Bett leer und nimm das Filament aus dem Druckkopf.', 'Öffne am Display „Filament trocknen“: {stoff}, {grad} °C, {stunden} h.', 'Tipp auf Vorbereiten, dann leg die Spule aufs Bett und deck sie ab.']}


def familie(art):
    a = str(art or '').upper()
    return next((k for k in ('PETG', 'PCTG', 'PLA', 'TPU', 'ABS', 'ASA', 'PA', 'PC') if a.startswith(k) or a.startswith('PET-') and k == 'PA'), '')


def stand(d):
    """d: the printer as the page has it (werkstatt_meldungen.drucker)"""
    faecher = [f for f in (d or {}).get('faecher') or [] if not f.get('leer')]
    drin = [(f, familie(f.get('art') or f.get('name'))) for f in faecher]
    da = {k for _, k in drin if k}
    ams, bett = [], []
    for k, (im_ams, auf_bett, _) in WERTE.items():
        # nothing is taken for harmless that the printer does not name: an unknown spool counts as one that must come out
        raus = ['%s in Fach %s' % (q or 'unbekannte Spule', f.get('nr') or '?') for f, q in drin if q != k and (not q or WERTE[q][2] < im_ams[0])]
        ams.append(dict(stoff=k, grad=im_ams[0], stunden=im_ams[1], raus=raus, da=k in da, geht=k not in KNAPP,
                        warum='%s braucht %d °C, das AMS schafft nur 65. Besser im Drucker trocknen.' % (k, KNAPP[k]) if k in KNAPP else ''))
        bett.append(dict(stoff=k, grad=auf_bett[0], stunden=auf_bett[1], raus=[], da=k in da))
    return dict(ams=(d or {}).get('ams') if (d or {}).get('an') else None, box=ams, bett=bett, schritte=SCHRITTE)

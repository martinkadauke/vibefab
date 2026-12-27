"""A sheet to send out, so that someone can pick colors for what they want printed. Usage: bash vibe/test/pytest.sh test_blatt.py"""
import os
import re
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_bestand as S
import werkstatt_blatt as L


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


def leeren(*rollen):
    with S._lock:
        d = S._lies()
        d['dinge'] = [x for x in d['dinge'] if x['art'] != 'filament'] + [dict(dict(art='filament', menge=1, voll_g=1000, rest_g=800, t=1000 + i, id='r%d' % i), **r) for i, r in enumerate(rollen)]
        d['weg'], d['filament_nr'] = [], 0
        S._schreib(d)


leeren(dict(name='PLA grau', hersteller='eSUN', stoff='PLA', farbe='#919496'), dict(name='PLA grau', hersteller='DeepLee', stoff='PLA', farbe='#8c8f92'), dict(name='PETG Solid Opaque White', hersteller='eSUN', stoff='PETG', farbe='#ffffff', farbname='Solid Opaque White'),
       dict(name='PETG transparent dunkelgrün', stoff='PETG', farbe='#218845'), dict(name='Wood PLA Kirschholz', stoff='PLA', sorte='Wood PLA', farbe='#8a4b3a'), dict(name='PLA matt Rainbow', stoff='PLA Matte', farbe='#62e480', farbname='Dual Color Green Pink'),
       dict(name='TPU schwarz', stoff='TPU', farbe='#000000', rest_g=120), dict(name='PLA Glow transparent weiß', stoff='PLA', farbe='#eef5ee'), dict(name='PLA rot', stoff='PLA', farbe='#c1272d', rest_g=5))
L.nummern()
l = L.farben()
ist('nach Sorte, die leere Rolle fehlt', [q[1] for q in l], ['PLA', 'PLA matt', 'Holz', 'PETG', 'TPU'])
je = {q['name']: q for x in l for q in x[3]}
ist('Namen ohne Hersteller, Sorte und Englisch', sorted(je), ['Grau', 'Grün-Rosa', 'Kirschholz', 'Schwarz', 'Transparent dunkelgrün', 'Transparent weiß', 'Weiß'])
ist('zweimal dasselbe Grau ist eins', (je['Grau']['nr'], je['Grau']['g']), ('F1', 1600))
ist('durchsichtig, leuchtend und zweifarbig sieht man', (je['Transparent dunkelgrün']['klar'], je['Transparent weiß']['leuchtet'], len(je['Grün-Rosa']['verlauf'])), (True, True, 2))
name, h = L._filament()
ist('bei jeder Sorte steht, wofür sie gut ist', ('Weich und biegsam wie Gummi.' in h, 'nur noch wenig' in h), (True, True))
ist('kein Hersteller auf dem Blatt', bool(re.search('eSUN|DeepLee|Bambu', h)), False)

# ---- the numbers stay, even when the inventory changes
S.weg('r0') if hasattr(S, 'weg') else None
with S._lock:
    d = S._lies()
    d['dinge'] = [x for x in d['dinge'] if x.get('id') != 'r3'] + [dict(id='n1', art='filament', menge=1, name='ASA orange', stoff='ASA', farbe='#ff7a00', voll_g=1000, rest_g=1000, t=round(time.time()))]
    S._schreib(d)
L.nummern()
ist('eine neue Rolle bekommt eine neue Nummer', S.finde('n1')['nr'], 'F10')
ist('die anderen behalten ihre', S.finde('r6')['nr'], 'F7')

t = time.time()
s = L.stand(dict(was='filament'))
print('    gezeichnet in %.1f s, %d Seiten' % (time.time() - t, s['seiten']))
typ, b, n = L.datei(dict(was='filament'))
ist('das PDF', (typ, b[:5], n), ('application/pdf', b'%PDF-', 'Farbkarte.pdf'))
typ, b, n = L.datei(dict(was='filament', form='jpg', n='0'))
ist('und jede Seite als Bild', (typ, b[:3]), ('image/jpeg', b'\xff\xd8\xff'))
t = time.time()
L.stand(dict(was='filament'))
ist('beim zweiten Mal sofort', time.time() - t < .5)
for q in (dict(was='filament', form='jpg', n='99'), dict(was='filament', form='jpg', n='../x')):
    try:
        L.datei(q)
        raise SystemExit('FEHLER: ging durch')
    except LookupError:
        pass
print('ALLES GUT')

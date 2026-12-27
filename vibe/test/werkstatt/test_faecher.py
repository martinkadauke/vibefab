"""A slot in the AMS whose chip the printer does not read: the user taps which spool from stock is in it. Nothing of this goes to the printer. Usage: pytest.sh test_faecher.py"""
import os
import sys

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_bestand as S
import werkstatt_verbrauch as U
import werkstatt_x2d_netz as N


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


for x in S.liste('filament'):
    S.weg(x['id'])
neu = lambda **k: S.speichern('', 'filament', dict(dict(name='Probe', stoff='PETG', farbe='#000000', voll_g=1000, rest_g=620, hersteller='Sunlu'), **k))['id']
schwarz, weiss, chip = neu(name='Schwarz Sunlu', farbname='schwarz'), neu(name='Weiß Sunlu', farbe='#ffffff', farbname='weiß', rest_g=300), neu(name='Rosa matt', farbe='#fabbcb', hersteller='Bambu Lab')
S.aendern(chip, tag='CHIP-1', fach='ams1')
FACH = [dict(nr=1, name='PETG Matte', art='PETG', farbe='#fabbcb', rest=100, aktiv=False, leer=False), dict(nr=2, name='Leer', art='', farbe=None, rest=None, aktiv=False, leer=True),
        dict(nr=3, name='Unbekannt', art='', farbe=None, rest=None, aktiv=False, leer=False), dict(nr=4, name='Leer', art='', farbe=None, rest=None, aktiv=False, leer=True)]
blick = lambda: N.im_drucker(dict(faecher=[dict(f) for f in FACH], aussen=[]))
wo = lambda i: S.finde(i).get('fach') or ''

ist('mit Chip: die Rolle ist bekannt, von Hand ist nichts', (blick()[0].get('ding'), blick()[0].get('hand')), (chip, None))
ist('ohne Chip: unbekannt', (blick()[2]['name'], blick()[2].get('ding')), ('Unbekannt', None))
S.tat('fach', dict(id=schwarz, fach='ams3'))
f = blick()[2]
ist('angetippt: Fach 3 ist die schwarze Rolle', (f['ding'], f['art'], f['farbe'], f['rest'], f['hand']), (schwarz, 'PETG', '#000000', 62, True))
print('      am Drucker einstellen:', f['sag'])
ist('was er am Drucker einstellt, steht da', 'PETG' in f['sag'] and f['sag'].endswith(', schwarz'), True)
FACH[2].update(art='PETG', farbe='#101010', name='PETG')
ist('kennt es der Drucker, fällt der Hinweis weg', blick()[2]['sag'], '')
FACH[2].update(art='PLA', farbe='#ffffff')
ist('steht dort etwas anderes, kommt er wieder', bool(blick()[2]['sag']), True)
S.tat('fach', dict(id=weiss, fach='ams3'))
ist('eine andere Rolle löst sie ab', (wo(schwarz), wo(weiss)), ('', 'ams3'))

im = lambda fach, tag, farbe: dict(fach=fach, tag=tag, stoff='PETG', sorte='', hersteller='Bambu Lab', farbname='', farbe=farbe, rest=80, voll=1000)
U._ams['leer'] = set()
U.chipspulen([im('ams1', 'CHIP-1', '#fabbcb')])
ist('ein Blick des Druckers lässt sie liegen', (wo(weiss), wo(chip)), ('ams3', 'ams1'))
U._ams['leer'] = {'ams3'}
U.chipspulen([im('ams1', 'CHIP-1', '#fabbcb')])
ist('war das Fach einmal leer, liegt sie wieder im Regal', (wo(weiss), wo(chip)), ('', 'ams1'))
S.tat('fach', dict(id=weiss, fach='ams3'))
U._ams['leer'] = {'ams3'}
U.chipspulen([])
ist('auch wenn gerade keine Rolle mit Chip im Drucker ist', (wo(weiss), wo(chip)), ('', 'ams1'))
S.tat('fach', dict(id=weiss, fach='ams3'))
U.chipspulen([im('ams3', 'CHIP-1', '#fabbcb')])
ist('kommt dort eine Rolle mit Chip hinein, gilt die', (wo(weiss), wo(chip)), ('', 'ams3'))
S.tat('fach', dict(id=chip, fach='ams2'))
U.chipspulen([im('ams1', 'CHIP-9', '#00ff00')])
ist('eine mit Chip, den er dort nicht liest, bleibt, wo Alex sie hingetippt hat', wo(chip), 'ams2')
S.tat('fach', dict(id='', fach='ams2'))
ist('„Nicht im Fach“ nimmt sie heraus', wo(chip), '')

# ---- external: no reader, no scale. The user says which spool is mounted
S.aendern(weiss, fach='')
holz, orange = neu(name='Wood PLA Teak', stoff='PLA', farbe='#a9744f', rest_g=250, voll_g=250), neu(name='PLA orange', stoff='PLA', farbe='#f98c36', rest_g=1000)
sagt = dict(rechts='PLA|#f98c36', links='')
N.aussen_sagt = lambda: dict(sagt)
A_ = [dict(nr=0, name='links außen', art='', farbe=None, rest=None, aktiv=False, leer=True, ort='links außen', fach='links'), dict(nr=0, name='PLA', art='PLA', farbe='#f98c36', rest=None, aktiv=True, leer=False, ort='rechts außen', fach='rechts')]
aussen = lambda: N.im_drucker(dict(faecher=[dict(FACH[0])], aussen=[dict(f) for f in A_]))[1:]
ist('von selbst: die Rolle mit der Farbe, die am Drucker steht; links leer steht nicht da', [(f['ding'], f.get('hand')) for f in aussen()], [(orange, None)])
S.tat('fach', dict(id=holz, fach='rechts'))
f = aussen()[0]
ist('angetippt: rechts hängt das Holz', (f['ding'], f['name'], f['farbe'], f['rest'], f['hand'], f['sag'], f['ort']), (holz, 'Wood PLA Teak', '#a9744f', 100, True, '', 'rechts außen'))
druck = dict(stoff='PLA', farbe='#f98c36', duese=2, g=40, fach='rechts', tag='')
ist('davon wird abgezogen, auch wenn der Drucker eine andere Farbe nennt', U._wem(druck, S.liste('filament'))[0]['id'], holz)
ist('sie bleibt hängen', (U.aussen_gewechselt(), wo(holz)), (False, 'rechts'))
sagt['rechts'] = 'PLA|#a07048'
ist('auch wenn er am Drucker die passende Farbe einstellt', (U.aussen_gewechselt(), wo(holz)), (False, 'rechts'))
sagt['rechts'] = 'PETG|#a07048'
A_[1].update(art='PETG', farbe='#a07048')
ist('ein anderer Kunststoff am Drucker: gewarnt wird', 'PLA' in aussen()[0]['sag'], True)
ist('und dann gilt sie nicht mehr', (U.aussen_gewechselt(), wo(holz), S.finde(holz).get('hand')), (True, '', None))
A_[1].update(art='', farbe=None, leer=True, name='rechts außen')
sagt['rechts'] = ''
ist('ist am Drucker nichts eingestellt, steht rechts trotzdem da, zum Antippen', [(f['ort'], f['leer']) for f in aussen()], [('rechts außen', True)])
S.tat('fach', dict(id=holz, fach='rechts'))
ist('und lässt sich zuordnen', (aussen()[0]['ding'], aussen()[0]['leer']), (holz, False))
S.tat('fach', dict(id=holz, fach='ams4'))
ist('eine Rolle ist nur an einem Ort', (wo(holz), aussen()[0]['leer'], 'hand_bei' in S.finde(holz)), ('ams4', True, False))

# ---- what the printer reports: a slot was empty, even if something is in it again right after
trays = lambda *an: dict(print=dict(command='push_status', msg=1, ams=dict(tray_exist_bits='%x' % sum(1 << i for i in an), ams=[dict(id='0', info='100', tray=[dict(id=str(i)) for i in range(4)])])))
import json
N._st['p'] = {}
N._sichern = lambda *a: None
N.leer_gewesen()
N._neu(json.dumps(trays(0, 1, 2, 3)))
ist('alle voll', N.leer_gewesen(), set())
N._neu(json.dumps(trays(0, 1, 3)))
N._neu(json.dumps(trays(0, 1, 2, 3)))
ist('Fach 3 war kurz leer', (N.leer_gewesen(), N.leer_gewesen()), ({'ams3'}, set()))
for f in ('ams5', '', 'hinten'):
    try:
        S.tat('fach', dict(id=weiss, fach=f))
    except ValueError:
        continue
    raise SystemExit('FEHLER: Fach %r ging' % f)
print('ALLES GUT')

"""Why the mill stops. A real case with the actual lines from vibemill and
firmware, plus the other ways it halts. NO request goes out. Usage: bash vibe/test/pytest.sh test_halt.py"""
import copy
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
import urllib.request

urllib.request.urlopen = lambda *a, **k: (_ for _ in ()).throw(AssertionError('hier geht nichts ins Netz'))
import werkstatt_fraesjob as J
import werkstatt_halt as H
import werkstatt_lage as L
import werkstatt_meldungen as M
import werkstatt_vibemill as V

L.ABLAGE.werkstatt('fraese_lage.json').unlink(missing_ok=True)          # (what the real mill has just been through is not part of this)

V._call = lambda art, weg, *a, **k: [] if weg in ('/api/bits', '/api/mappen') else {}


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


T = time.time() - 20
MDF = 'Abgebrochen vor dem ersten Schnitt: an der Antaststelle liegt die Oberseite 0,01 mm über der Opferplatte, geplant war ein 17,90 mm dickes Brett. Damit ginge 02_loecher.nc bis 14,97 mm in die MDF, erlaubt sind höchstens 2,00. Brett vergessen, dünner als geplant oder daneben angetastet? Beim nächsten Start neu antasten.'
lauf = dict(mappe='_bereit/X', datei='02_loecher.nc', status='frei', gestartet_um=T - 2, meldungen=[
    dict(zeit=T - 3, text='Bereit: 02_loecher.nc', art='info'), dict(zeit=T - 2, text='Gestartet: 02_loecher.nc – wartet auf den Programmbeginn (Antasten, Leveling, erstes Werkzeug)', art='info'),
    dict(zeit=T - 2, text='Fräsarchiv: Start von 02_loecher.nc gemeldet (SHA 7013ce61…)', art='info'), dict(zeit=T - .3, text='Fräse wartet bei Zeile 13.0 auf T1 Makera Spiral-O 3,175 × 25 (Nichtmetall), GELB Dose – „Spiral \'O\' Single Flute Bit - 1/8" Shank, 3.175mm * 25mm“', art='wechsel'),
    dict(zeit=T - .3, text=MDF, art='warnung'), dict(zeit=T, text='Lauf beendet', art='info')])
netz = dict(verbindung='verbunden', frisch=True, zustand='Alarm', halt='Von Hand angehalten', halt_grund=1, halt_handlung='Entsperren noetig ($X)', fw_fehler=['Aborted playing or paused file.', 'ALARM: Abort during cycle'], x=258.0, y=196.0, z=77.6, werkzeug=-1,
            meldungen=[dict(zeit=T - 1, text='ok'), dict(zeit=T, text='→ abort\n'), dict(zeit=T, text="→ Zeichen b'\\x18'"), dict(zeit=T, text='Aborted playing or paused file.'), dict(zeit=T, text='ALARM: Abort during cycle')])
S = dict(lauf=lauf, verbindung=netz, ha=dict(steckdose_an=True))
J.F._merk['/api/mappen'] = dict(t=time.time(), d=[dict(id='_bereit/X', titel='OP1', bits=[dict(t=1, name='Spiral-O 3,175 × 25')], jobs=[dict(datei='02_loecher.nc', nr=2)], dateien=2)])
L.verloren = L.beobachte = lambda s: 0

b = J._braucht(S)
print('   ', b['titel'], '|', *b['zeilen'], sep='\n      ')
ist('der wahre Grund steht oben', b['titel'], 'Die gemessene Höhe passt nicht')
ist('in seinen Worten, mit den Zahlen', b['zeilen'][:2], ['Dort, wo sie angetastet hat, liegt kein Brett auf der Opferplatte. Geplant war ein 17,9 mm dickes Brett.', '02 Löcher wäre damit 15 mm tief in die Opferplatte gegangen, erlaubt sind 2 mm.'])
ist('wer angehalten hat', 'Das Fräsprogramm hat deshalb selbst angehalten.' in b['zeilen'])
ist('und was er tun kann', (b['zeilen'][-1], b['wahl'][0]['was']), ('Sieh nach, dann entsperr sie.', 'entsperren'))
ist('bei welchem Job', b['bei'], '02 Löcher')
print('    ', *[' '.join(v) for v in b['verlauf']], sep='\n      ')
ist('was davor war, der Reihe nach', [v[1][:26] for v in b['verlauf']][:2], ['Gestartet: 02 Löcher', 'Wartet auf T1 Spiral-O 3,1'])
ist('der Grund steht nur einmal', b['verlauf'][-1][1], 'Abgebrochen: Die gemessene Höhe passt nicht')
ist('ohne das, was ihm nichts sagt', any('Fräsarchiv' in v[1] or 'SHA' in v[1] or v[1] == 'ok' for v in b['verlauf']), False)

f = M.fraese_aus(S, dict(z='stoerung'), None, lambda d: str(d))
ist('auch fürs Handy', (f['halt_warum']['titel'], f['halt_warum']['wer']), ('Die gemessene Höhe passt nicht', 'programm'))
ist('in einer Zeile', H.kurz(f['halt_warum']).startswith('Die gemessene Höhe passt nicht. Dort, wo'))

# ---- er selbst
H._ich.update(t=T - 1, was='nothalt')
g = H.grund(S)
ist('hat er selbst gedrückt, steht das da', (g['wer'], g['titel'], g['zeilen']), ('du', 'Du hast sie angehalten', ['Mit „Not-Halt“ in vibeFab.']))
ist('auch im Verlauf', any('„Not-Halt“ in vibeFab gedrückt' == v[1] for v in g['verlauf']))
H._ich.update(t=0, was='')

# ---- another vibemill warning that nobody here knows
s = copy.deepcopy(S)
s['lauf']['meldungen'][4]['text'] = 'Abgebrochen: Fräser T1 ist 0,42 mm kürzer als beim ersten Messen. Spitze ansehen, dann neu starten.'
g = H.grund(s)
ist('unbekannter Grund: vibemills eigener Satz', (g['titel'], g['zeilen'][0]), ('Fräser T1 ist 0,42 mm kürzer als beim ersten Messen', 'Spitze ansehen, dann neu starten.'))

# ---- niemand sagt etwas
s = copy.deepcopy(S)
s['lauf']['meldungen'] = s['lauf']['meldungen'][:3]
b = J._braucht(s)
ist('niemand weiß es: dann steht auch das da', b['zeilen'][0], 'Der rote Knopf an der Fräse, die Makera-App oder ein anderes Programm. Aus vibeFab kam es nicht.')
ist('eine Warnung von vorhin zählt nicht', H.grund(dict(s, lauf=dict(s['lauf'], meldungen=[dict(zeit=T - 900, text=MDF, art='warnung')])))['titel'], '')

# ---- the firmware gives the reason
s['verbindung'] = dict(netz, halt='Soft Endstop', halt_grund=10, fw_fehler=['Soft Endstop X was exceeded - reset or $X or M999 required'], meldungen=[dict(zeit=T, text='ALARM: Soft Endstop X was exceeded')])
b = J._braucht(s)
ist('am Rand ihres Wegs: welche Achse', (b['titel'], b['zeilen'][0]), ('Sie ist am Rand ihres Wegs', 'Achse X ist am Ende ihres Wegs.'))
s['verbindung'] = dict(netz, halt='Harter Endschalter', halt_grund=21, fw_fehler=['ALARM: Hard limit -Y', 'Aborted by halt'], meldungen=[dict(zeit=T, text='ALARM: Hard limit -Y')])
b = J._braucht(s)
print('   ', b['titel'], '|', *b['zeilen'], sep='\n      ')
ist('der Schalter hat nicht losgelassen (14:37 Uhr)', (b['titel'], 'Gefahren ist sie nicht' in b['zeilen'][0], 'Blechhebel' in b['zeilen'][2], b['wahl'][0]['was']), ('Der Endschalter der Y-Achse klemmt', True, True, 'neustart'))
s['verbindung']['fw_fehler'] = ['ALARM: Hard limit +Z']
b = J._braucht(s)
ist('wirklich angestoßen ist etwas anderes', (b['titel'], b['zeilen'][0]), ('Achse Z ist an ihren Anschlag gefahren', 'Dort ist der Kopf ganz oben.'))
s['verbindung'].update(halt='Von Hand angehalten', halt_grund=1, fw_fehler=['ALARM: Hard limit -Y', 'Aborted by halt'], meldungen=[dict(zeit=T, text='→ Zeichen')])
b = J._braucht(s)
ist('eine Viertelstunde später von Hand angehalten: der Schalter von vorhin ist nicht schuld (14:53 Uhr)', ('Endschalter' in b['titel'], any('Endschalter' in z for z in b['zeilen'])), (False, False))
ist('steht sie nicht, gibt es nichts zu sagen', H.grund(dict(S, verbindung=dict(netz, zustand='Bereit'))), {})
print('ALLES GUT')

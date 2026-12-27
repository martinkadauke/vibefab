"""Why a calculation did not finish, and running it again (werkstatt_rechenfehler). With invented answers from the compute server; nothing is calculated."""
import os
import sys
import time
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_page as W
import werkstatt_rechenbuch as RB
import werkstatt_rechenfehler as RF
import werkstatt_schaubild as SB
import werkstatt_zeit as Z

schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:400] for m in mehr]))


SPUR = '''Traceback (most recent call last):
  File "/auftrag/schaubild_netz.py", line 138, in <module>
    main()
  File "/auftrag/vm/vibemill/fraeser.py", line 31, in bestand
    with open(BESTAND, "rb") as f:
         ^^^^^^^^^^^^^^^^^^^
'''
g = RF.grund('fehlgeschlagen', SPUR + "FileNotFoundError: [Errno 2] No such file or directory: '/auftrag/vm/daten/bestand.toml'\n")
ist('eigene Datei fehlt: vibeFab war es', g['art'] == 'programm' and 'vibeFab' in g['satz'] and g['zeile'].startswith('FileNotFoundError'), g)
g = RF.grund('fehlgeschlagen', SPUR + "FileNotFoundError: [Errno 2] No such file or directory: '/nas/CNC/_bereit/Teller/makera/02_rand.nc'")
ist('seine Datei ist weg: sagt welche', g['art'] == 'datei' and '02_rand.nc' in g['satz'], g)
ist('Speicher', RF.grund('ram_limit', '')['art'] == 'speicher' and RF.grund('fehlgeschlagen', SPUR + 'numpy.exceptions._ArrayMemoryError: Unable to allocate 4.2 GiB')['art'] == 'speicher')
ist('Zeit', RF.grund('zeitlimit', 'rechnet noch')['art'] == 'zeit')
ist('Grafikkarte', RF.grund('fehlgeschlagen', 'System is out of GPU memory\nCUDA error: Out of memory in cuMemAlloc')['art'] == 'karte')
ist('Verbindung', RF.grund('fehlgeschlagen', 'urllib.error.URLError: <urlopen error [Errno 111] Connection refused>')['art'] == 'netz')
g = RF.grund('fehlgeschlagen', SPUR + "TypeError: 'NoneType' object is not iterable")
ist('Fehler im Programm: kein Fachwort im Satz', g['art'] == 'programm' and 'TypeError' not in g['satz'] and 'TypeError' in g['zeile'], g)
g = RF.grund('fehlgeschlagen', 'Dieser Job steht nicht in der Mappe: 07_x.nc\n')
ist('ein Satz bleibt ein Satz', g['satz'].startswith('Dieser Job steht nicht'), g)
ist('kein einziger Satz mit Exitcode', not any('xitcode' in RF.grund('fehlgeschlagen', t)['satz'] for t in ('', 'x', SPUR)))

# ---- wer es war
bild = dict(id='a', zustand='fehlgeschlagen', befehl=['python3', 'schaubild_netz.py', '_bereit/Teller', '02_rand.nc', 'aus'], etiketten=dict(quelle='vibefab', zweck='Schaubild: Form', job='02_rand.nc', mappe='Teller'))
ablauf = dict(id='b', zustand='fehlgeschlagen', befehl=['python3', 'cam_zeit.py', '_bereit/Teller', 'aus', '01_a.nc'], etiketten=dict(quelle='vibefab', zweck='Fräsjobs in 3D', titel='Teller', job='01 A'))
neu = dict(bild, etiketten=dict(bild['etiketten'], ruf='bild|_bereit/Teller|02_rand.nc'))
fremd = dict(bild, etiketten=dict(quelle='vibemill-app'))
ist('erkennt es am Befehl und am Etikett', RF.wer(bild) == RF.wer(neu) == ('bild', '_bereit/Teller', '02_rand.nc') and RF.wer(ablauf) == ('3d', '_bereit/Teller') and RF.wer(fremd) is None, RF.wer(bild), RF.wer(neu), RF.wer(ablauf))
ist('fremde Rechnungen haben keinen Knopf', RF.geht(neu) and RF.geht(ablauf) and not RF.geht(fremd))
gerufen = []
SB_, Z_ = SB.nochmal, Z.nochmal
SB.nochmal, Z.nochmal = (lambda *a: gerufen.append(('bild', *a))), (lambda *a: gerufen.append(('3d', *a)))
RF.nochmal(neu)
RF.nochmal(ablauf)
ist('noch einmal geht an den, der es bestellt hat', gerufen == [('bild', '_bereit/Teller', '02_rand.nc'), ('3d', '_bereit/Teller')], gerufen)
SB.nochmal, Z.nochmal = SB_, Z_

# ---- the list
t = time.time() + 5
zeile = lambda k, z, dt, art='bild', grund='G', zweck='Form fürs Blender-Bild': dict(k=k, z=z, t=t - dt, art=art, grund=grund, zweck=zweck, titel=str(k), was='', id=str(k), n=1)
l = RF.sichten([zeile('a', 'laeuft', 0), zeile('b', 'fertig', 1), zeile('a', 'fehlgeschlagen', 2), zeile('b', 'fehlgeschlagen', 2.5), zeile('c', 'fehlgeschlagen', 3), zeile('d', 'fehlgeschlagen', 3.5), zeile('d', 'fehlgeschlagen', 4), zeile('e', 'ram_limit', 4.2, grund='S')])
ist('was inzwischen gut ist oder wieder läuft, ist weg', [x['id'] for x in l] == ['a', 'b', 'c', 'e'], l)
ist('gleiche Fehler sind eine Zeile', l[2]['n'] == 2 and l[2]['ids'] == ['c', 'd'] and l[3]['n'] == 1, l)
ist('was vor dem Neustart schiefging, holt die Automatik selbst nach', RF.sichten([zeile('f', 'fehlgeschlagen', 600)]) == [] and len(RF.sichten([zeile('f', 'fehlgeschlagen', 600, art='')])) == 1)

# ---- not thirty-five times
fehler = SPUR + "KeyError: 'bestand'"
for _ in range(2):
    RF.gemeldet('bild', fehler)
ist('zweimal: weiter', not RF.pause('bild'))
RF.gemeldet('bild', fehler)
ist('dreimal derselbe Fehler: Pause', RF.pause('bild') and not RF.pause('3d'))
gab = []
alles, SB._alles = SB._alles, lambda: gab.append(1) or iter(())
SB._naechstes()
ist('in der Pause wird nichts bestellt', not gab)
RF.gemeldet('bild')
SB._naechstes()
ist('einmal gut: wieder normal', not RF.pause('bild') and len(gab) >= 1, RF.pause('bild'), gab)
SB._alles = alles
for f in (SPUR + 'MemoryError', SPUR + 'KeyError: 1', SPUR + 'KeyError: 2', SPUR + 'KeyError: 3'):
    RF.gemeldet('bild', f)
ist('verschiedene Fehler sind keine Serie', not RF.pause('bild'))

# ---- the page
antwort = {'/gesund': dict(status='ok'), '/kontingent': dict(kontingent={}, benutzt={}), '/verlauf?n=600': dict(verlauf=[]), '/rechner': dict(rechner=[]),
           '/jobs': dict(jobs=[dict(bild, id=str(i), beendet=t - i, befehl=['python3', 'schaubild_netz.py', '_bereit/Teller', '%02d_x.nc' % i, 'aus']) for i in range(5)] + [dict(fremd, id='x', beendet=t - 9)])}
W._rk = lambda weg, *a, **k: antwort.get(weg) or dict(stdout='', stderr=SPUR + "KeyError: 'bestand'")
W._dienst = lambda: 'http://x'
k = W._knecht()
f = [j for j in k['jobs'] if j.get('ids')]
ist('Seite: fünf gleiche in einer Zeile mit Knopf, der fremde für sich ohne', [(j['n'], j['wieder']) for j in f] == [(5, True), (1, False)] and 'vibeFab' in f[0]['grund'], f)
ist('Seite: Grund auf Nachfrage', 'KeyError' in W.stand('grund', dict(id=['2']))['grund']['zeile'])
with RB.mit('CAD-Modell', titel_='Teller') as e:
    e['immer'] = 1
try:
    with RB.mit('Fertigungsfilm', titel_='Teller') as e:
        e['immer'] = 1
        raise MemoryError()
except MemoryError:
    pass
z = RB.liste(0)[0]
ist('eigenes Buch: merkt sich den Grund', z['z'] == 'fehlgeschlagen' and RF.grund('', z['fehler'])['art'] == 'speicher', z)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

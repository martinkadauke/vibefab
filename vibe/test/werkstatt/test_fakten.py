"""The facts about a job and the explanations in the video. pytest.sh test_fakten.py"""
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_fakten as FA


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


f = Path(tempfile.mkdtemp()) / 'a.nc'
f.write_text('(Kopf)\nG21\nG90\nM3 S10000\nG0 Z40\nG0 X100 Y0\nG1 Z0 F500\nG1 X0 F1000\nY30\nG2 X20 Y30 I10 J0\nG53 G0 Z-5\nG0 Z10\nG0 A180\nG4 P3 X9\nM5\n', encoding='utf-8')
w = FA._lies_weg(f)
ist('im Material: hinunter, 100, 30 und ein Halbkreis', w['schnitt'], round(40 + 100 + 30 + 31.4159))
ist('darüber: hoch, hin, hoch, und eine halbe Drehung um 10 mm', w['eil'], round(40 + 100 + 10 + 31.4159))
ist('die Spindel', w['umdr'], round(40 / 500 * 1e4 + (100 + 30 + 31.4159) / 1000 * 1e4))
ist('und das Werkstück', w['dreh'], .5)
ist('Strecken', [FA.strecke(x) for x in (900, 9900, 72000, 1234000)], ['0,9 m', '9,9 m', '72 m', '1,2 km'])
ist('Zahlen, die man lesen kann', [FA._zahl(x) for x in (812, 64321, 812345, 7654321, 43e6)], ['812', '64.300', '812.000', '7,7 Millionen', '43 Millionen'])
SOLL = {'01 T1 schruppen oben unten': 'Schruppen', '05 T1 restschruppen': 'Restschruppen', '06 T2 vorschlichten': 'Vorschlichten', '08 T3 feinschlichten 1': 'Feinschlichten', '07 A Oben fein': 'Feinschlichten', '02 T4 Schraublöcher Füße': 'Löcher',
        '03 B Widmung': 'Gravieren', '05 A Oben planen schruppen': 'Planen', '09 A Kante freischneiden': 'Freischneiden', '01 B Unterseite Taschen Kanal': 'Taschen', '05 Vorne Straßenrinnen': 'Feine Rinnen', '02 Rückseite Schlüsseltaschen': 'Taschen für die Verbinder',
        '01 Rückseite Stiftlöcher': 'Stiftlöcher', '12 T1 Blockecke': 'Platz schaffen', '03 Laser Fenster': 'Lasern', '06 A Oben schlichten': 'Schlichten', '02 B Unterseite Rundung': 'Kanten', '06 Vorne Türme weg': 'Messtürme'}
ist('jeder Schritt heißt, was er ist', {k: FA.schritt(k)[0] for k in SOLL}, SOLL)
ist('was keiner kennt, bleibt ohne Erklärung', FA.schritt('Decke Giebel'), ('', []))
ist('kein Satz braucht mehr als fünf Sekunden zum Lesen mehr als nötig', all(FA.lesezeit(s) <= 7 for _, _, l in FA.SCHRITTE for s in l))

# ---- wann was steht: nachgestellt, ohne Dateien
FA._job = lambda q, x: (dict(id='m', material='Alu'), dict(datei=q['name'] + '.nc'))
FA._zu_fraesen = lambda l, x: ['Fakt %s Nummer %d, und der ist so lang wie sie eben sind.' % (l[0]['name'], n) for n in range(4)]
q = lambda n, s='Giraffe': dict(k='i|m|' + n, name=n, stueck=s, min=60)
l = [q('01 schruppen'), q('02 schruppen Seiten'), q('03 vorschlichten'), q('04 feinschlichten 1'), q('05 feinschlichten 2')]
zeit = [8.0, 8.0, 3.0, 9.0, 9.0]
t = FA.texte(l, {}, zeit, 2.5, 7)
ist('zuerst wozu, dann Fakten', [t[0]['titel'], 'Fakt' in t[0]['text'], 'Fakt' in t[1]['text']], ['Schruppen', False, True])
ist('nie zwei zugleich', all(a['bis'] <= b['von'] for a, b in zip(t, t[1:])))
ist('jeder lang genug zum Lesen', all(x['bis'] - x['von'] >= FA.lesezeit(x['text']) - .01 for x in t))
ist('nichts steht über seinen Schritt hinaus', all(x['bis'] <= {'Schruppen': 18.5, 'Vorschlichten': 21.5, 'Feinschlichten': 39.5}[x['titel']] + .36 for x in t))
ist('zu kurz zum Lesen: dann lieber nichts', [x for x in t if x['titel'] == 'Vorschlichten'], [])
ist('kein Satz zweimal', len({x['text'] for x in t}), len(t))
ist('derselbe Film sagt dasselbe', FA.texte(l, {}, zeit, 2.5, 7), t)
ist('ein anderer etwas anderes', any([x['text'] for x in FA.texte(l, {}, zeit, 2.5, n)] != [x['text'] for x in t] for n in range(8, 14)))

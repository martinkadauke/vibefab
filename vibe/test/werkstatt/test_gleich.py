"""Is this print this file? Usage: pytest.sh test_gleich.py"""
import os
import re
import sys

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_gleich as G


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


D = ['geschenkbox-v2_3_band+schleife+enden_PETG-links_0.16mm.gcode.3mf', 'geschenkbox-v2_2_deckel_PETG-links_0.20mm.gcode.3mf', 'geschenkbox-v2_1_box+katzenbild_PETG-2farbig-links_0.20mm.gcode.3mf',
     'geschenkbox-v1_1_box+katzenbild_PETG-2farbig-links_0.20mm.gcode.3mf', 'geschenkbox-v1_2_deckel_PETG-links_0.20mm.gcode.3mf', 'geschenkbox-v1_3_band+schleife+enden_PETG-links_0.16mm.gcode.3mf']
R = ['geschenkbox-v2_1_box+katzen_lila+schwarz_PETG-links_5h53', 'geschenkbox-v2_2_deckel_lila_PETG-links_3h19', 'geschenkbox-v2_3_band+schleife_rosa_PETG-links_1h23', '02b_deckel_beton_ams.stl', '01-Halterung-PETG_Salzdeckel']
s = lambda n: re.sub(r'[\W_]+', '', n.lower())
runs = {s(r): [(1000.0 + i, 2000.0 + i, True)] for i, r in enumerate(R)}
z = G.zuordnen([(d, 500.0) for d in D], runs, {s(r): r for r in R}, s)
ist('seine drei Drucke gehören zu Fassung 2', {d: len(l) for d, l in z.items()}, {D[0]: 1, D[1]: 1, D[2]: 1})
ist('vor der Datei gedruckt: ein anderer', G.zuordnen([(d, 9000.0) for d in D], runs, {s(r): r for r in R}, s), {})
ist('Fassung 1 ist ersetzt', G.ersetzt(D), {d: 'V2' for d in D[3:]})
ist('andere Nummer, anderes Teil', G.verwandt('01-Halter-PETG_Teedosen.gcode.3mf', '02-Halter-PETG_Teedosen'), 0.0)
ist('anderes Wort, anderes Teil', G.verwandt('01-Halter-PETG_Teedosen.gcode.3mf', '01-Fuss-PETG_Teedosen'), 0.0)
ist('nur Farbe und Zeit anders: dasselbe', G.verwandt('makeup_S1_ASA_links_1h23.gcode.3mf', 'makeup_S1_ASA_weiss_rechts_1h30'), 1.0)
ist('S1 ist nicht S2', G.verwandt('makeup_S1_ASA_links_1h23.gcode.3mf', 'makeup_S2_ASA_links_1h44'), 0.0)
ist('passen zwei gleich gut, sagt es nichts', G.zuordnen([('kiste_1_boden_PLA.gcode.3mf', 0), ('kiste_1_boden_PETG.gcode.3mf', 0)], {'kiste1boden': [(5, 6, True)]}, {'kiste1boden': 'kiste_1_boden_ASA'}, s), {})
ist('ohne Fassung wird nichts ersetzt', G.ersetzt(['a_1_box.gcode.3mf', 'a_2_box.gcode.3mf']), {})
print('ALLES GUT')

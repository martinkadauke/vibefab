"""Purchased parts keep their size in the name (for example "7× screw M3 ×", and M3 × 10 and M3 × 16 in one line item). pytest.sh test_kaufnamen.py"""
import os
import sys

sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_wege as W


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


z = W.ohne_zaehler
n = ['Schraube M3 × 10', 'Schraube M3 × 16', 'Kunststoffschraube 2,5 × 12', 'Magnet 10 x 2', 'Kugellager 608', 'Mutter M3', 'Welle Ø 8', 'Schalter 5', 'Rohr 20/18']
ist('Maße bleiben', z(n), {q: q for q in n})
ist('Zählnummern gehen', z(['Schraube M3x8 1', 'Schraube M3x8 2', 'Schraube M3x8 3']), {'Schraube M3x8 1': 'Schraube M3x8', 'Schraube M3x8 2': 'Schraube M3x8', 'Schraube M3x8 3': 'Schraube M3x8'})
ist('auch wenn das erste keine hat', z(['Mutter M4', 'Mutter M4 2']), {'Mutter M4': 'Mutter M4', 'Mutter M4 2': 'Mutter M4'})
ist('Maß und Zählnummer zusammen', z(['Schraube M3 × 10 1', 'Schraube M3 × 10 2', 'Schraube M3 × 16']), {'Schraube M3 × 10 1': 'Schraube M3 × 10', 'Schraube M3 × 10 2': 'Schraube M3 × 10', 'Schraube M3 × 16': 'Schraube M3 × 16'})
ist('Seiten gehen', z(['Scharnier links', 'Scharnier rechts', 'Winkel (2)', 'Haken, vorne']), {'Scharnier links': 'Scharnier', 'Scharnier rechts': 'Scharnier', 'Winkel (2)': 'Winkel', 'Haken, vorne': 'Haken'})
ist('verschiedene Größen ohne Reihe sind Maße', z(['Rohr 12', 'Rohr 20']), {'Rohr 12': 'Rohr 12', 'Rohr 20': 'Rohr 20'})
print('ALLES GUT')

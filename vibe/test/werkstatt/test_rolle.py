"""Which role does a plate take? (A draft once specified one TPU color, but slicing used another because that one was loaded in the printer, and then it reported "missing".) Usage: pytest.sh test_rolle.py"""
import os
import sys

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_druckfertig as DF


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


R = lambda i, stoff, farbe, fach='', name='': dict(id=i, stoff=stoff, farbe=farbe, fach=fach, name=name or i, rest_g=500)
schwarz, pink, rosa = R('x2d:links', 'TPU', '#000000', 'links'), R('b63256a8b2b1', 'TPU', '#f0508c', name='TPU pink transparent'), R('aa00', 'TPU', '#ee6090', 'A1')
ist('die Rolle, die im Entwurf steht', DF._spule([schwarz, rosa, pink], 'TPU', '#f0508c', rolle='b63256a8b2b1')['spule'], pink['id'])
ist('ohne genannte Rolle: die nächste Farbe', DF._spule([schwarz, pink], 'TPU', '#f0508c')['spule'], pink['id'])
ist('ohne Farbe im Entwurf: die vollste', DF._spule([pink, schwarz, R('voll', 'TPU', '#ffffff') | dict(rest_g=900)], 'TPU', '')['spule'], 'voll')
# ---- slicing must be independent of what is currently in the printer. Every role in every slot, for every request: always the same result
import itertools
alle = [R('a1', 'PETG', '#ffffff'), R('b2', 'PETG Matte', '#fabbcb'), R('c3', 'TPU', '#000000'), R('d4', 'TPU', '#f0508c'), R('e5', 'PLA', '#22aa44')]
for stoff, farbe in (('PETG', '#fabbcb'), ('PETG Matte', ''), ('TPU', '#f0508c'), ('TPU', ''), ('PLA', '#000000')):
    out = {str(DF._spule([dict(s, fach=f) for s, f in zip(alle, fach)], stoff, farbe)) for fach in itertools.product(('', 'A1', 'links', 'rechts'), repeat=len(alle))}
    ist('%s %s: egal, was wo steckt' % (stoff, farbe or 'ohne Farbe'), len(out), 1)
ist('wer slict, erfährt nicht einmal, wo eine Rolle steckt', [s for s in DF.SL._alle_spulen() if 'fach' in s or str(s['id']).startswith('x2d:')], [])
quelle = {n: open(os.path.join(os.environ['VIBE_WORK'], n), encoding='utf-8').read() for n in ('werkstatt_slicer.py', 'werkstatt_druckfertig.py', 'werkstatt_teil.py', 'druck_lage.py')}
ist('und kein Slicer fragt danach', [n for n, t in quelle.items() if "'fach'" in t.replace("k != 'fach'", '') or 'NETZ.spulen' in t], [])
ist('genannt, aber von anderer Sorte: gilt nicht', DF._spule([R('b63256a8b2b1', 'PLA', '#f0508c'), pink | dict(id='zz')], 'TPU', '#f0508c', rolle='b63256a8b2b1')['spule'], 'zz')
ist('sie ist aufgebraucht: die ähnlichste', DF._spule([schwarz, rosa], 'TPU', '#f0508c', rolle='b63256a8b2b1')['spule'], rosa['id'])
a = dict(auftrag=dict(teile=[dict(id='fussring', f=0)]), filamente=[dict(stoff='TPU', farbe='#000000', spule='x2d:links')], stoff='TPU', gramm=6)
t = {'fussring': dict(stoff='TPU', farbe='#f0508c', rolle='b63256a8b2b1')}
ist('für eine andere geslict: noch einmal', DF._andere_rolle(a, t, [schwarz, pink]))
ist('mit der richtigen: Ruhe', DF._andere_rolle(dict(a, filamente=[dict(stoff='TPU', farbe='#f0508c', spule=pink['id'])]), t, [schwarz, pink]), False)
ist('die genannte gibt es nicht mehr: Ruhe', DF._andere_rolle(a, t, [schwarz]), False)
eingetragen = R('f483bb6a08f4', 'TPU', '#000000', name='TPU schwarz')
ist('die Rolle im Drucker ist jetzt eingetragen: sie fehlt nicht', [(q['name'], q['fehlt']) for q in DF._faden(a, [eingetragen, pink], {})], [('TPU schwarz', False)])
ist('eine andere Farbe ist nicht dieselbe Rolle', DF._faden(a, [pink], {})[0]['fehlt'])
print('ALLES GUT')

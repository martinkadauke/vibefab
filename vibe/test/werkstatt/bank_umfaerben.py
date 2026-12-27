"""An old print of which only the toolpaths remain, printed again in a different filament: recover the shape, really slice (compute server), compare with the original. Writes only to the folder _Probe.
Usage: pytest.sh bank_umfaerben.py REAL"""
import os
import shutil
import sys
import time

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_ablage as ABLAGE
import werkstatt_archiv as A
import werkstatt_slicer as SL
import werkstatt_umfaerben as U

PROBE = A.V.NAS / '3DPrint' / 'vibefab' / '_Probe'
ABLAGE.druck_ohne_projekt = lambda name: PROBE
A.stand('', 0, 1)
for _ in range(60):
    if A._lage.get('e'):
        break
    time.sleep(1)
    A.stand('', 0, 1)
was = os.environ.get('SUCHE', 'tea bag organizer')
l = [x for x in A._lage['e'] if was in x['name'].lower()][:int(os.environ.get('ZAHL', '3'))]
print(len([x for x in A._lage['e'] if x['form'] == 'bahnen']), 'Drucke, deren Form nur in den Bahnen steckt')
sp = [s for s in SL._alle_spulen() if s.get('stoff')]


def generisch(s):
    try:
        p = SL._profil(s['stoff'], s)
    except (ValueError, KeyError):
        return False
    return p['profil'].startswith('Generic PETG @') and not p.get('extra')


pla = next(s for s in sp if s['stoff'] == 'PLA' and (s.get('rest_g') or 0) > 300)
petg = next((s for s in sp if generisch(s)), None)
for x in l:
    d = x['d']
    print('\n==', x['name'], 'Platte', x['platte'], '| Original', round(d['min']), 'min', d['gramm'], 'g', d['fil'][0]['idx'], d['fil'][0]['farbe'], flush=True)
    for name, s in (('PLA', pla), ('gleiche Sorte, andere Farbe', petg)):
        if not s:
            print('   keine Rolle Generic PETG')
            continue
        t0 = time.time()
        U.setze(x['id'], d['fil'][0]['n'], s['id'])
        text = ''
        while True:
            z = U.stand(x['id'])
            if z['z'] != 'laeuft':
                break
            if z['text'] != text:
                text = z['text']
                print('     %5.1f s %s %d %%' % (time.time() - t0, text, z['prozent']), flush=True)
            time.sleep(.5)
        print('  ', name, s['name'], '->', z['z'], z.get('fehler') or '', '%.1f s' % (time.time() - t0), z.get('minuten'), 'min', z.get('gramm'), 'g', z.get('name'), 'nur Farbe' if z.get('nur_farbe') else '', z.get('hinweise'), flush=True)
    U.setze(x['id'], d['fil'][0]['n'], '')
if os.environ.get('BEHALTEN') != '1':
    shutil.rmtree(PROBE, ignore_errors=True)

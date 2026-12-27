"""A video of the whole project made from the time-lapses of its jobs and prints (werkstatt_projektfilm). With painted images and films; nothing real is opened, nothing is stored on the NAS."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, os.environ['VIBE_WORK'])
import werkstatt_ablage as ABLAGE
import werkstatt_archiv as A
import werkstatt_film as FI
import werkstatt_fraese as F
import werkstatt_projektfilm as PF

schlecht = 0
PY = os.environ.get('BOARD_CAD_PYTHON') or 'python3'


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:500] for m in mehr]))


# ---- how long each shot is shown
s = PF._dauern([(240, 99), (60, 99), (10, 99), (3, 99)], 26.0)
ist('Dauern: zusammen die gewünschte Länge', abs(sum(s) - 26) < .2, s)
ist('Dauern: lange Jobs länger, aber kein Vielfaches', s[0] > s[1] > s[2] >= s[3] >= PF.WENIG and s[0] < 8 * s[3], s)
s = PF._dauern([(100, 2.0), (100, 99)], 20.0)
ist('Dauern: nie länger, als es Bilder gibt', s[0] == 2.0 and abs(s[1] - 18) < .1, s)
ist('Dauern: viele Aufnahmen bleiben erkennbar', min(PF._dauern([(30, 99)] * 40, 26)) >= PF.WENIG - .01)

with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    # painted: two jobs from the tablet (one in portrait), a film from the mill camera, a print
    subprocess.run([PY, '-c', '''
import sys
from pathlib import Path
from PIL import Image,ImageDraw
t=Path(sys.argv[1])
for job,(w,h),farbe,n in (('01_a',(960,720),(200,60,40),60),('02_b',(720,960),(40,120,200),50)):
    o=t/'bilder';o.mkdir(exist_ok=True)
    for i in range(n):
        im=Image.new('RGB',(w,h),farbe);z=ImageDraw.Draw(im);z.rectangle((i*8,300,i*8+60,360),fill='white')
        im.save(o/('20261222-1%d%02d%02d-000__%s.jpg'%(2+int(job[1]),i//60,i%60,job)),quality=80)
''', str(t)], check=True)
    for n, farbe in (('kamera', 'green'), ('druck', 'orange')):
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'lavfi', '-i', 'color=%s:s=1280x720:r=25:d=6' % farbe, '-pix_fmt', 'yuv420p', str(t / (n + '.mp4'))], check=True)
    mappen = [dict(id='_bereit/Teller_1', titel='Großer Teller – Brett 1', projekt='Teller', erstellt='2026-12-22 10:00', jobs=[dict(datei='01_a.nc', gefraest=dict(zeit='x')), dict(datei='02_b.nc', gefraest=dict(zeit='x'))]),
              dict(id='_bereit/Teller_2', titel='Großer Teller – Brett 2', projekt='Teller', erstellt='2026-12-22 14:00', jobs=[dict(datei='01_c.nc', gefraest=dict(zeit='x'))]),
              dict(id='_bereit/Allein', titel='Allein', projekt='Allein', erstellt='2026-12-20 14:00', jobs=[dict(datei='01_x.nc')]), dict(id='hand/x', titel='Familie', projekt='Teller', erstellt='2026-12-22 14:00', jobs=[])]
    leise = F._leise
    F._leise = lambda weg, *a: mappen if weg == '/api/mappen' else (a[1] if len(a) > 1 else {})
    ABLAGE.zu_mappe = lambda mid, name='': 'Grosser_Teller' if 'Teller' in mid else 'Allein'
    alle = sorted(p.name for p in (t / 'bilder').iterdir())
    FI._namen = lambda mid: (t / 'bilder', {j: [n for n in alle if n.endswith('__%s.jpg' % j)] for j in ('01_a', '02_b')} if mid == '_bereit/Teller_1' else {})
    jetzt = time.time()
    FI.laeufe = lambda m: [dict(k='kam', lauf='20261222-1500', datei='01_c.nc', name='01 C', t=jetzt - 600, min=40, mb=1, bild='', roh=[], gut='', _wege=[t / 'kamera.mp4', None])] if m['id'] == '_bereit/Teller_2' else \
        [dict(k='doppelt', lauf='20261222-1200', datei='01_a.nc', name='01 A', t=jetzt - 90000, min=5, mb=1, bild='', roh=[], gut='', _wege=[t / 'kamera.mp4', None])] if m['id'] == '_bereit/Teller_1' else []
    A.stand = lambda *a: {}
    A._lage['e'] = [dict(id='d1', name='Teller-Fuß', projekt='', laeufe=[dict(t=jetzt - 300, z='fertig', netto=3000, film='3DPrint/history/2026/12/x.mp4', film_min=50, projekt='', name='Teller-Fuß', roh='grosser-teller_fuss_petg')]),
                    dict(id='d2', name='Anderes', projekt='', laeufe=[dict(t=jetzt - 300, z='fertig', netto=3000, film='3DPrint/history/2026/12/y.mp4', film_min=50, projekt='', name='Anderes', roh='anderes')])]
    FI._druckziel = lambda f: t / 'druck.mp4'
    ABLAGE.filme = lambda name, db=None, anlegen=False: t / 'filme'
    (t / 'filme').mkdir()
    PF._foto = lambda x: t / 'bilder' / alle[0]
    d = PF.stand('Grosser_Teller')
    ist('Projekt: Name wie an den Aufträgen, die Familienecke bleibt draußen', d['titel'] == 'Großer Teller' and len(d['quellen']) == 5, d['titel'], d['quellen'])
    ist('in der Reihenfolge, in der es entstand', [q['t'] for q in d['quellen']] == sorted(q['t'] for q in d['quellen']))
    ist('angehakt: je Job eine Aufnahme, das iPad vor der Kamera', sorted(q['k'] for q in d['quellen'] if q['an']) == ['d|d1|0', 'i|_bereit/Teller_1|01_a', 'i|_bereit/Teller_1|02_b', 'l|_bereit/Teller_2|kam'], [(q['k'], q['an']) for q in d['quellen']])
    ist('der Druck ohne Projekt gehört dazu, weil sein Name es sagt, der andere nicht', any(q['name'] == 'Teller-Fuß' for q in d['quellen']) and not any(q['name'] == 'Anderes' for q in d['quellen']))
    ist('eben noch daran gearbeitet: noch kein Angebot', d['fertig'] and PF.angebot() == [])
    PF.STILL = -1
    drucker = dict(z='druckt', name='04-Fuss-PLA_Teller', titel='Großer Teller', projekt='')
    import werkstatt_meldungen as M
    M.drucker = lambda: drucker
    ABLAGE.wem = lambda name, db=None: ''
    ist('ein Druck davon läuft noch: kein Angebot', PF.angebot() == [])
    drucker['z'] = 'fertig'
    ist('fertig: alle Jobs gelaufen, also ein Angebot', d['fertig'] and [p['projekt'] for p in PF.angebot()] == ['Grosser_Teller'], PF.angebot())
    ist('ein Stück mit nur einer Aufnahme ist kein Projekt', [p['projekt'] for p in PF.projekte()] == ['Grosser_Teller'], PF.projekte())
    ist('am Auftrag steht das Projekt', PF.zu('_bereit/Teller_1')['n'] == 5 and PF.zu('_bereit/Allein') is None)
    gesagt, zu = [], []
    import werkstatt_meldungen as M
    M.sage, M.erledigt = (lambda *a, **k: gesagt.append((a, k))), (lambda t: zu.append(t))
    ABLAGE.wem = lambda name, db=None: ''
    PF.anbieten()
    ist('das Angebot führt gleich hin', len(gesagt) == 1 and gesagt[0][0][4] == 'Großer Teller: alle Teile fertig' and gesagt[0][1]['ziel'] == '/werkstatt#projektvideo=Grosser_Teller', gesagt)
    ABLAGE.wem = lambda name, db=None: 'a' * 20
    PF._alles_gemacht.__globals__['_alles_gemacht'] = lambda name: False
    ist('ein eigenes Projekt, an dem noch Teile fehlen: noch kein Angebot', PF.angebot() == [])
    PF._alles_gemacht.__globals__['_alles_gemacht'] = lambda name: True
    j = dict(t=jetzt, sek=15, projekt='Grosser_Teller', clips=[q['k'] for q in d['quellen'] if q['an']] + ['i|gibtesnicht|x'], titel='Großer Teller')
    f = PF.bauen(j)
    w, h, dauer, fps = PF._ffprobe(f)
    ist('der Film: Querformat, 15 s, 30 Bilder', (w, h) == (1920, 1080) and abs(dauer - 15) < .5 and abs(fps - 30) < .1, w, h, dauer, fps)
    info = json.loads(f.with_suffix('.json').read_text(encoding='utf-8'))
    ist('steht mit Namen dabei', info['projekt'] == 'Grosser_Teller' and info['namen'][:2] == ['01 A', '02 B'] and len(info['namen']) == 4, info)
    subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(f), '-vf', 'fps=2,scale=480:-2,tile=6x5', '-frames:v', '1', str(t / 'blatt.png')], check=True)
    zeiten = PF._dauern([(q['min'], 99) for q in d['quellen'] if q['an']], 15 - PF.VORN - PF.HINTEN)
    farben = subprocess.run([PY, '-c', '''
import json,sys,subprocess
from PIL import Image
f=sys.argv[1];out=[]
for z in json.loads(sys.argv[2]):
    subprocess.run(['ffmpeg','-y','-loglevel','error','-ss',str(z),'-i',f,'-frames:v','1','/tmp/pf_b.png'],check=True);i=Image.open('/tmp/pf_b.png').convert('RGB')
    out.append([i.getpixel((960,200)),i.getpixel((60,540)),max(sum(i.getpixel((x,y))) for x in range(60,700,3) for y in range(960,1030,3))])
print(json.dumps(out))''', str(f), json.dumps([1.0, 3.0, PF.VORN + sum(zeiten) - .6])], capture_output=True, text=True).stdout
    a, b, c = json.loads(farben)
    ist('vorn der Titel über dem Foto', a[0][0] > a[0][1] + 60 and a[2] > 600, a)
    ist('dann die erste Aufnahme mit ihrem Namen in der Ecke', b[0][0] > 150 and b[0][2] < 90 and b[2] > 600, b)
    ist('zuletzt der Druck', c[0][0] > 200 and 120 < c[0][1] < 200, c)
    ist('das Angebot verschwindet mit dem Film', zu == ['projektfilm-Grosser_Teller'], zu)
    ist('kein Angebot mehr, wenn es einen Film gibt', PF.angebot() == [] and len(PF.stand('Grosser_Teller')['filme']) == 1)
    k = PF.stand('Grosser_Teller')['filme'][0]['k']
    ist('Datei zum Abspielen', PF.datei('Grosser_Teller', k)[0] == f)
    PF.tat('weg', dict(projekt='Grosser_Teller', k=k))
    ist('löschen', not f.exists() and PF.filme('Grosser_Teller') == [])
    if len(sys.argv) > 1:
        import shutil
        shutil.copyfile(t / 'blatt.png', sys.argv[1])
# six title images pushed everything back, one explanation ran 0.21 s into the next shot, and a long project film aborted
with tempfile.TemporaryDirectory() as t:
    t = Path(t)
    import subprocess
    ff = lambda *a: subprocess.run(['ffmpeg', '-v', 'error', '-y', *a], check=True, capture_output=True, timeout=120)
    ff('-f', 'lavfi', '-i', 'testsrc=s=320x240:r=24:d=3', '-pix_fmt', 'yuv420p', str(t / 'a.mp4'))
    ff('-f', 'lavfi', '-i', 'color=c=red@0.5:s=120x40,format=rgba', '-frames:v', '1', str(t / 't.png'))
    ff('-f', 'lavfi', '-i', 'color=c=blue@0.5:s=320x240,format=rgba', '-frames:v', '1', str(t / 'n.png'))
    kaputt = []
    for i, (von, bis) in enumerate(((-3, .21), (-3, .62), (-.2, .45), (.3, .95), (1.6, 2.0), (1.2, 1.95), (-5, 9), (0, 2), (1.95, 4), (-2, -1), (.001, .61))):
        try:
            PF._stueck(dict(film=t / 'a.mp4', menge=72, w=320, h=240), 2.0, 320, 240, t / 'n.png', t / ('z%d.mp4' % i), t, [(t / 't.png', 10, 10, von, bis), (t / 't.png', 10, 90, -1, 5)])
            if (t / ('z%d.mp4' % i)).stat().st_size < 2000:
                kaputt.append((von, bis, 'leer'))
        except Exception as e:
            kaputt.append((von, bis, str(e)[:160]))
    ist('eine Erklärung darf anfangen und aufhören, wann sie will', not kaputt, kaputt)
print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
sys.exit(1 if schlecht else 0)

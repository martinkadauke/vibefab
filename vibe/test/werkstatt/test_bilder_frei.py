"""Small images of parts: without a background of their own, and a black part has a shape (a white box in a blue card looked odd; a black part used to render as a black blob). Only reads, paints into a folder of its own. pytest.sh test_bilder_frei.py"""
import io
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path[:0] = [os.environ['VIBE_WORK'], os.path.dirname(os.path.abspath(__file__))]
import werkstatt_page as P
import werkstatt_x2d as X

PY = os.environ.get('BOARD_CAD_PYTHON') or '/opt/boardcad/bin/python'


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s:\n  %r\n  statt\n  %r' % (name, a, b))
    print('ok', name, flush=True)


def lies(b):
    """Size, corners and how many clearly different brightness levels the part shows (Pillow exists only in the CAD environment)"""
    r = subprocess.run([PY, '-I', '-c', "import sys,io,json;from PIL import Image;i=Image.open(io.BytesIO(sys.stdin.buffer.read())).convert('RGBA');w,h=i.size;v=[p for p in i.getdata() if p[3]>250];g=sorted({max(p[:3])//8 for p in v if sum(1 for _ in p)});"
                        "from collections import Counter;c=Counter(max(p[:3])//6 for p in v);print(json.dumps(dict(gr=[w,h],ecken=[i.getpixel(p)[3] for p in ((0,0),(w-1,0),(0,h-1),(w-1,h-1))],hell=[k*6 for k,n in sorted(c.items()) if n>len(v)*.04],voll=len(v))))"], input=b, capture_output=True)
    import json
    return json.loads(r.stdout)


def quader(datei, a=30, b=20, c=12):
    e = [(x, y, z) for x in (0, a) for y in (0, b) for z in (0, c)]
    f = [(0, 2, 3, 1), (4, 5, 7, 6), (0, 1, 5, 4), (2, 6, 7, 3), (0, 4, 6, 2), (1, 3, 7, 5)]
    d = [(q[0], q[1], q[2]) for q in f] + [(q[0], q[2], q[3]) for q in f]
    datei.write_bytes(b'\0' * 80 + struct.pack('<I', len(d)) + b''.join(struct.pack('<12fH', 0, 0, 0, *[v for i in t for v in e[i]], 0) for t in d))


tmp = Path(tempfile.mkdtemp())
quader(tmp / 'q.stl')
for farbe, name in (('#0a0a0a', 'schwarz'), ('#2f6de0', 'blau'), ('#ffffff', 'weiß')):
    b = lies(X.vorschau([tmp / 'q.stl'], 'PETG', [farbe]))
    ist('Platte %s: kein Hintergrund' % name, b['ecken'], [0, 0, 0, 0])
    ist('Platte %s: drei Flächen, deutlich verschieden hell (%s)' % (name, b['hell']), len(b['hell']) >= 3 and b['hell'][-1] - b['hell'][0] >= 24)
    if name == 'schwarz':
        ist('und bleibt schwarz', b['hell'][-1] < 80)
# the old image with its gray background, as it lies in the print files
alt = subprocess.run([PY, '-I', '-c', "import sys;from PIL import Image,ImageDraw;i=Image.new('RGB',(512,512),(52,56,60));ImageDraw.Draw(i).polygon([(120,200),(400,220),(380,330),(140,320)],fill=(20,20,20));i.save(sys.stdout.buffer,'PNG')"], capture_output=True).stdout
P.BILDER = tmp / 'klein'
typ, b = P._klein('probe', lambda: ('image/png', alt), '1')
x = lies(b)
ist('alter grauer Grund: weg, und auf das Teil zugeschnitten', (typ, x['ecken'].count(0) >= 2, x['gr'][0] <= 290, x['gr'][1] <= 140), ('image/webp', True, True, True))
foto = subprocess.run([PY, '-I', '-c', "import sys;from PIL import Image;i=Image.linear_gradient('L').resize((420,315)).convert('RGB');i.save(sys.stdout.buffer,'JPEG')"], capture_output=True).stdout
ist('ein Foto behält seinen Hintergrund', lies(P._klein('foto', lambda: ('image/jpeg', foto), '1')[1])['ecken'], [255] * 4)
print('ALLES GUT', flush=True)
os._exit(0)

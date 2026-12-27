"""Blender cleans up after itself on the Mac (it once left 78 GB behind, which filled the disk)"""
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.environ['VIBE_WORK'])
import blender_sauber as B  # noqa: E402

schlecht = []


def ist(name, a, b=True):
    print('ok' if a == b else 'FALSCH', name, '' if a == b else '%r statt %r' % (a, b), flush=True)
    if a != b:
        schlecht.append(name)


def neu():
    d = Path(tempfile.mkdtemp()) / 'com.apple.gpuarchiver'
    for n, alt in (('gpuarchiver-aa', 3600), ('gpuarchiver-bb', 5), ('fremd', 9999)):
        (d / n / 'air64').mkdir(parents=True)
        (d / n / 'air64' / 'x.metallib').write_bytes(b'x' * 10)
        os.utime(d / n / 'air64', (time.time() - alt,) * 2)
        os.utime(d / n, (time.time() - alt,) * 2)
    (d / 'gpuarchiver-datei').write_text('x')
    return d


da = lambda d: sorted(x.name for x in d.iterdir())
d = neu(); ist('nach fünf Minuten: alle weg, sonst nichts', (B.raeume(str(d), time.time() + 400), da(d)), (2, ['fremd', 'gpuarchiver-datei']))
d = neu(); ist('ein zweites Blender rechnet: nur die alten', (B.raeume(str(d)), da(d)), (1, ['fremd', 'gpuarchiver-bb', 'gpuarchiver-datei']))
d = neu(); os.utime(d / 'gpuarchiver-aa' / 'air64'); ist('darin wird noch geschrieben: bleibt', B.raeume(str(d)), 0)
d = neu(); l = d.parent / 'link'; l.symlink_to(d); ist('nie durch einen Verweis', (B.raeume(str(l), time.time() + 400), len(da(d))), (0, 4))
aussen = Path(tempfile.mkdtemp()); (aussen / 'wichtig').write_text('x'); (d / 'gpuarchiver-cc').symlink_to(aussen); B.raeume(str(d), time.time() + 400); ist('ein Verweis darin wird nicht verfolgt', (aussen / 'wichtig').exists())
ist('kein Ordner', (B.raeume(''), B.raeume('/gibt/es/nicht')), (0, 0))
B.ordner = lambda: 1 / 0
B.los(); ist('auf jedem anderen Rechner: nichts', True)
B.sys = type('S', (), dict(platform='darwin')); B.los(); ist('und nie ein Grund, ein Bild zu verlieren', True)

# ---- every image takes it along
import werkstatt_schaubild as S
gerufen = []
S._blender_dort = lambda: 'blender-5.2.6-cuda'
S._rk = lambda work, worte, *a: gerufen.append((sorted(x.name for x in Path(work).iterdir()), worte))
w = Path(tempfile.mkdtemp()); ist('Auftrag', S.blender(w, 'szene.py', lambda k: ['.', 'bilder'], []))
f, worte = gerufen[0]; i = worte.index('blender')
ist('vorher und nachher', [worte[k + 1] for k in range(i, len(worte)) if worte[k] == '--python'], ['blender_sauber.py', 'szene.py', 'blender_sauber.py'])
ist('liegt dabei', 'blender_sauber.py' in f); ist('die Worte der Szene unverändert', worte[worte.index('--', i) + 1:], ['.', 'bilder'])
print('ALLES GUT' if not schlecht else 'SCHLECHT: %s' % schlecht)
raise SystemExit(bool(schlecht))

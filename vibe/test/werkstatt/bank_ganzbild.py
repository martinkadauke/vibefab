"""The photo of the finished whole from a project's FreeCAD model (for real, with Blender). Usage: P=<project> pytest.sh bank_ganzbild.py REAL; the images are afterwards in /tmp/ganz"""
import os
import shutil
import sys
import time

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_ganzbild as G

print('offen:', [(n, f.name) for n, f in G.offen()])
n = os.environ.get('P', 'Lindenstrassen_Vogelhaus')
print(n, G.modell(n))
t = time.time()
print(G.machen(n), round(time.time() - t), 's', G.bilder(n)[:2])
shutil.rmtree('/tmp/ganz', ignore_errors=True)
shutil.copytree(G._ort(n), '/tmp/ganz')

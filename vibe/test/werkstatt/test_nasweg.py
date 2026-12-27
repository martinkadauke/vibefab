"""An order finds the folder it was made in, however that was written down; what is reckoned elsewhere gets the owner's own lists; a comment changes no mark.  pytest.sh test_nasweg.py"""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

T = Path(tempfile.mkdtemp())
os.environ.update(VIBE_NAS=str(T / 'nas'), BOARD_WORK_DATA=str(T / 'werk'), VIBE_STAMM=str(T / 'meins'))
os.environ.pop('VIBEMILL_NAS', None)
os.environ.pop('VIBEMILL_STAMM', None)
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
(T / 'meins' / 'daten').mkdir(parents=True)
(T / 'werk' / 'werkstatt').mkdir(parents=True)
(T / 'meins' / 'daten' / 'fraeser.toml').write_text('# meine\n', encoding='utf-8')
import nasweg
import programmzeichen as PZ
import werkstatt_ablage as ABLAGE


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


ZIEL = 'Projects/Regal/fraesen/seite-v2'
for q in ('\\\\SERVER\\Documents\\Projects\\Regal\\fraesen\\seite-v2', '//nas/daten/Projects/Regal/fraesen/seite-v2', '/mnt/documents/Projects/Regal/fraesen/seite-v2/', str(T / 'nas' / ZIEL),
          'Z:\\Werkstatt\\Projects\\Regal\\fraesen\\seite-v2', '\\\\CNC\\werkstatt\\Projects\\Regal\\fraesen\\seite-v2', ZIEL, '/tmp/auftrag_7/nas/' + ZIEL):
    ist('gefunden: %s' % q[:44], nasweg.rest(q), ZIEL)
ist('auch das Archiv', nasweg.rest('\\\\SERVER\\Documents\\CNC\\_bereit\\Regal'), 'CNC/_bereit/Regal')
ist('nichts hinaus', [nasweg.rest(q) for q in ('', None, '/etc/passwd', '//s/f/Projects/../../etc', 'C:\\Temp\\x')], [''] * 5)

# the milling program reads the same words the same way, without anybody telling it the name of the share
(T / 'nas' / ZIEL).mkdir(parents=True)
code = 'import sys; sys.path.insert(0, %r); from vibemill import pfade; print(*[pfade.lokal(q).is_dir() for q in sys.argv[1:]])' % str(ABLAGE.bildcode())
r = subprocess.run([sys.executable, '-B', '-c', code, '\\\\SERVER\\Documents\\Projects\\Regal\\fraesen\\seite-v2', '/mnt/documents/' + ZIEL, str(T / 'nas' / ZIEL)], capture_output=True, text=True,
                   env=dict(os.environ, VIBEMILL_NAS=str(T / 'nas')))
ist('das Fräsprogramm auch', r.stdout.split() or r.stderr[-300:], ['True'] * 3)

# what is reckoned elsewhere: the owner's lists, and from the example only what the owner has none of
ABLAGE.rechencode(T / 'paket')
ist('Fräserliste des Nutzers', (T / 'paket' / 'daten' / 'fraeser.toml').read_text(encoding='utf-8'), '# meine\n')
ist('der Rest vom Programm', (T / 'paket' / 'daten' / 'maschine_carvera_air.toml').is_file() and (T / 'paket' / 'vibemill' / 'pfade.py').is_file())
ABLAGE.rechencode(T / 'klein', ('vibemill', 'vibemill/cam'))
ist('nur ein Teil', (T / 'klein' / 'vibemill' / 'cam').is_dir() and not (T / 'klein' / 'vibemill' / 'app').exists())

# the mark of a program: what it does, not how it is written
f = T / 'p.py'
f.write_text('"""eins"""\nimport os\n\n\ndef a(x):\n    """zwei"""\n    return x + 1          # drei\n', encoding='utf-8')
z = PZ.zeichen([f])
f.write_text('"""one, longer"""\n# more\nimport os\n\ndef a(x):\n    # here\n    return x + 1\n\n', encoding='utf-8')
ist('anderer Kommentar, gleiches Zeichen', PZ.zeichen([f]), z)
f.write_text('import os\n\n\ndef a(x):\n    return x + 2\n', encoding='utf-8')
ist('anderes Rechnen, anderes Zeichen', PZ.zeichen([f]) != z)
f.write_text('import os\n\n\ndef a(x):\n    return "x" + 2\n', encoding='utf-8')
u = PZ.zeichen([f])
time.sleep(.05)
f.write_text('import os\n\n\ndef a(x):\n    return "y" + 2\n', encoding='utf-8')
ist('auch ein Text im Programm zählt', PZ.zeichen([f]) != u)
print('ALLES GUT')

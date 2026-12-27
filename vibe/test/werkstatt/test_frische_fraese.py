"""A mill on a fresh installation: an empty stock of bits, no spoilboard, but the keep-out zones around the tool length probe apply from the first moment"""
import json
import os
import subprocess
import sys
from pathlib import Path

os.environ.pop('VIBEMILL_URL', None)          # (a mill service that runs elsewhere would stay)
sys.path.insert(0, os.environ.get('VIBE_WORK') or str(Path(__file__).resolve().parents[3] / 'v10' / 'work'))
import werkstatt_ablage as ABLAGE
import werkstatt_einstellungen as W


def test_neu():
    f = ABLAGE.werkstatt('fraesdienst.json')
    alt = f.read_bytes() if f.is_file() else None
    vorher = ABLAGE.WERK.parent / 'fraesdienst'
    assert not vorher.exists(), 'only on a copy'
    try:
        f.unlink(missing_ok=True)
        W.fraese_an('carvera-air')
        k = json.loads(f.read_text(encoding='utf-8'))
        assert k['an'] and k['nur_hier']
        code = ('import sys,json;sys.path.insert(0,sys.argv[1]);from vibemill import opferplatte as O;'
                'print(json.dumps([O.eingetragen(), sorted(z[:3] for z in O.taster_sperren())]))')
        for stamm in (k['stamm'], str(Path(k['stamm']).parent / 'nichts')):          # (also when somebody has thrown the file away)
            r = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(ABLAGE.fraescode())], capture_output=True, text=True, env={'PATH': '/usr/bin:/bin', 'VIBEMILL_STAMM': stamm})
            assert r.returncode == 0, r.stderr[-500:]
            assert json.loads(r.stdout) == [None, [[279.94, 195.19, 40.0], [291.15, 205.1, 40.0]]]
        assert '[[bit]]' not in (Path(k['stamm']) / 'daten' / 'bestand.toml').read_text(encoding='utf-8')
    finally:
        import shutil
        shutil.rmtree(vorher, ignore_errors=True)
        f.unlink(missing_ok=True) if alt is None else f.write_bytes(alt)


if __name__ == '__main__':
    test_neu()
    print('ALLES GUT')

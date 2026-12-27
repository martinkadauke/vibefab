"""Whose calculation is it? Only the origin decides, no caller does (deterministic). Uses a painted compute server. Usage: pytest.sh test_vorrang.py"""
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

WORK, t = Path(os.environ['VIBE_WORK']), Path(tempfile.mkdtemp())
os.environ['BOARD_WORK_DATA'] = str(t / 'werk')
os.environ.pop('RK_NUTZER', None)
sys.path.insert(0, str(WORK))


def ist(name, a, b=True):
    if a != b:
        print('FEHLER %s: %r statt %r' % (name, a, b), flush=True)
        os._exit(1)
    print('ok', name, flush=True)


rk = t / 'rk'
rk.write_text('#!/bin/sh\necho "$@" >> %s/gesagt\n' % t)
rk.chmod(0o755)
os.environ['RK_ECHT'] = str(rk)
import rk_dienst
import werkstatt_vorrang as V

rk_dienst.einrichten()
V.einrichten()


def rang(gewuenscht='4', wo=lambda f: f(), extra=()):
    (t / 'gesagt').unlink(missing_ok=True)
    wo(lambda: subprocess.run([os.environ['RK'], 'lauf', *(['--rang', gewuenscht] if gewuenscht else []), *extra, '--', 'x'], timeout=20))
    return int(re.search(r'--rang (\d+)', (t / 'gesagt').read_text())[1])


def faden(f):
    x = threading.Thread(target=f)
    x.start()
    x.join()


def tipp(f):
    with V.nutzer():
        f()


ist('Hintergrund bekommt, was er will', rang('4'), 4)
ist('aber nie Rang 1 oder 2, auch wenn es im Programm steht', (rang('1'), rang('2')), (3, 3))
ist('ohne Angabe auch', rang(None), 3)
ist('sein Tipp: Rang 1, egal was im Programm steht', [rang(r, tipp) for r in ('1', '2', '4', None)], [1, 1, 1, 1])
ist('auch in einem Faden, den der Tipp begonnen hat, und in dessen Faden', rang('4', lambda f: tipp(lambda: faden(lambda: faden(f)))), 1)
ist('auch ohne zu warten', rang('4', tipp, ['--nicht-warten', '--json']), 1)
ist('danach ist es wieder Hintergrund', rang('1'), 3)
code = 'import os,subprocess;subprocess.run([os.environ["RK"],"lauf","--rang","4","--","x"])'
def programm(f):
    subprocess.run([sys.executable, '-c', code], timeout=20)
(t / 'gesagt').unlink()
tipp(lambda: programm(None))
ist('auch aus einem Programm, das sein Tipp gestartet hat (der Agent)', '--rang 1' in (t / 'gesagt').read_text())
ist('eine Seite, die nur gezeigt wird, ist kein Tipp', rang('1', lambda f: [f() for _ in [0]] if False else V.nutzer(1).__enter__() and None or f()), 3)
# ---- a worker that runs on its own and gets jobs from both
liste, fertig = [], []
def arbeiter():
    while len(fertig) < 2:
        if liste:
            j = liste.pop(0)
            with V.mit(j['wer']):
                fertig.append(rang('4'))
        time.sleep(.02)
a = threading.Thread(target=arbeiter)
a.start()
tipp(lambda: liste.append(dict(wer=V.wer())))
while len(fertig) < 1:
    time.sleep(.02)
liste.append(dict(wer=None))
a.join()
ist('ein Arbeiter behandelt jeden nach seiner Herkunft', fertig, [1, 4])
# ---- after an hour a watcher that was woken by chance by its hint is background again
with V.mit((2, time.time() - 1)):
    ist('der Vermerk läuft ab', rang('1'), 3)
# ---- the background submitted something, it is still waiting, and now the user opens exactly that: it is withdrawn and submitted again as the user's
alt = rk.read_text()
rk.write_text('''#!/bin/sh
D=%s
case "$1" in
  lauf) echo "$@" >> $D/gesagt; n=$(wc -l < $D/gesagt); id=$(printf '%%016x' $n); echo $id > $D/jetzt; echo "rk: Job $id" >&2
        [ $n -gt 1 ] && exit 0
        for i in $(seq 1 100); do [ -f $D/weg ] && exit 143; sleep .1; done; exit 1;;
  warteschlange) echo "{\\"jobs\\": [{\\"id\\": \\"$(cat $D/jetzt)\\", \\"zustand\\": \\"$(cat $D/zustand)\\", \\"rang\\": 4, \\"etiketten\\": {\\"ruf\\": \\"bild|druck|a#2\\", \\"quelle\\": \\"vibefab\\"}}]}";;
  abbrechen) echo "$2" >> $D/weg;;
esac
''' % t)
def hintergrund(zustand, ruf):
    for n in ('gesagt', 'weg', 'jetzt'):
        (t / n).unlink(missing_ok=True)
    (t / 'zustand').write_text(zustand)
    p = subprocess.Popen([os.environ['RK'], 'lauf', '--rang', '4', '--', 'x'], stderr=subprocess.DEVNULL)
    for _ in range(100):
        if (t / 'jetzt').is_file() and list(rk_dienst.ORT.glob('0*')):
            break
        time.sleep(.05)
    n = rk_dienst.hebe(ruf)
    if n:
        c = p.wait(20)
    else:
        (t / 'weg').write_text('')
        c = p.wait(20)
    return n, c, [int(q) for q in re.findall(r'--rang (\d+)', (t / 'gesagt').read_text())]
ist('was wartet, wird zu seinem: noch einmal eingereicht mit Rang 1, wer es bestellt hat, merkt nichts', hintergrund('wartet', 'bild|druck|a#2'), (1, 0, [4, 1]))
ist('was schon läuft, läuft weiter', hintergrund('laeuft', 'bild|druck|a#2')[0], 0)
ist('und etwas anderes bleibt, wo es ist', hintergrund('wartet', 'bild|druck|b')[0], 0)
rk.write_text(alt)
# ---- no call bypasses the note
wild = [f.name for f in WORK.glob('*.py') if f.name not in ('rk_dienst.py',) and re.search(r"RK_ECHT.{0,40}lauf|method='POST'[^\n]*8095|8095[^\n]*method='POST'", f.read_text(encoding='utf-8'))]
ist('keiner ruft den Rechenserver an dieser Stelle vorbei', wild, [])
print('ALLES GUT', flush=True)
os._exit(0)

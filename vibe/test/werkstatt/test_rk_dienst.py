"""What the server hands to the compute server is taken back by the next start when nobody is waiting for it any more (rk_dienst; the same 3D job had been queued five times, once per upload). Uses a fake client; nothing changes on the compute server. pytest.sh test_rk_dienst.py"""
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
WORK = Path(os.environ['VIBE_WORK'])
t = Path(tempfile.mkdtemp())
os.environ['BOARD_WORK_DATA'] = str(t / 'werk')
sys.path.insert(0, str(WORK))
schlecht = 0


def ist(name, ok, *mehr):
    global schlecht
    schlecht += not ok
    print('ok    ' if ok else 'FEHLER', name, *([] if ok else [str(m)[:600] for m in mehr]), flush=True)


# a client that talks like rk and records what it is told
rk = t / 'rk'
rk.write_text('''#!/bin/sh
echo "$@" >> %s/gesagt
case "$1" in
  lauf) case "$*" in
      *--nicht-warten*) echo '{"vertrag": 1, "id": "aaaaaaaaaaaaaaa1", "zustand": "wartet"}'; exit 0;;
      *lange*) echo "rk: 3 Dateien, 0.1 MB hochladen" >&2; echo "rk: Job bbbbbbbbbbbbbbb2" >&2; sleep 30; exit 0;;
      *) echo "rk: Job ccccccccccccccc3" >&2; echo "rk: 1/1 fertig" >&2; echo Ergebnis; exit 7;; esac;;
  zustand) echo '{"zustand": "laeuft"}';;
esac
''' % t)
rk.chmod(0o755)
os.environ['RK_ECHT'] = str(rk)
import rk_dienst as D  # noqa: E402
D.einrichten()
R = os.environ['RK']
gesagt = lambda: (t / 'gesagt').read_text().splitlines() if (t / 'gesagt').is_file() else []
offen = lambda: sorted(p.name for p in D.ORT.iterdir()) if D.ORT.is_dir() else []
ruf = lambda *a: subprocess.run([R, *a], capture_output=True, text=True, timeout=20)
ist('beide Namen führen hierher, nichts wird zurückgenommen, was es nicht gibt', R == os.environ['VIBE_RK'] and R != str(rk) and not gesagt())
r = ruf('zustand', 'aaaaaaaaaaaaaaa1', '--json')
ist('Fragen gehen unverändert durch', r.stdout.strip() == '{"zustand": "laeuft"}' and r.returncode == 0, r)
r = ruf('lauf', '--umgebung', 'x', '--', 'kurz')
ist('ein Lauf, auf den gewartet wird: gleiche Ausgabe, gleicher Code, danach nichts mehr offen', (r.stdout, r.returncode) == ('Ergebnis\n', 7) and 'rk: 1/1 fertig' in r.stderr and offen() == [], r, offen())
r = ruf('lauf', '--nicht-warten', '--json', '--', 'x')
ist('einer, nach dem gefragt wird, bleibt offen, bis er geholt ist', '"id": "aaaaaaaaaaaaaaa1"' in r.stdout and offen() == ['aaaaaaaaaaaaaaa1'], r, offen())
ruf('holen', 'aaaaaaaaaaaaaaa1', '--nach', 'x')
ist('geholt', offen() == [], offen())
# ---- the server picks up new code: its helpers end in the middle of waiting
ruf('lauf', '--nicht-warten', '--json', '--', 'x')
p = subprocess.Popen([R, 'lauf', '--', 'lange'], stderr=subprocess.PIPE, start_new_session=True)
ende = time.time() + 10
while len(offen()) < 2 and time.time() < ende:
    time.sleep(.05)
os.killpg(p.pid, signal.SIGTERM)
p.wait(10)
ist('beide stehen noch da', offen() == ['aaaaaaaaaaaaaaa1', 'bbbbbbbbbbbbbbb2'], offen())
(t / 'gesagt').unlink()
D.einrichten()
ende = time.time() + 10
while offen() and time.time() < ende:
    time.sleep(.05)
ist('der nächste Start nimmt sie zurück', offen() == [] and sorted(gesagt()) == ['abbrechen aaaaaaaaaaaaaaa1', 'abbrechen bbbbbbbbbbbbbbb2'], offen(), gesagt())
ist('jede Fassung des Codes hat ihren eigenen Platz: ein Test verstellt dem laufenden Server nichts', D._wo() != D._wo('/app/v10/work/rk_dienst.py') and os.environ['RK'].startswith(str(D._wo())), os.environ['RK'], D._wo())
ist('und führt nicht auf sich selbst', os.environ['RK_ECHT'] == str(rk))
# ---- what the user is waiting for goes first (a job once sat 129 s in the queue for 16 s of computing)
import json
import threading
(t / 'gesagt').unlink(missing_ok=True)
rk.write_text('''#!/bin/sh
echo "$@" >> %(t)s/gesagt
case "$1" in
  lauf) case "$*" in
      *hinten*) echo "rk: Job ddddddddddddddd4" >&2; touch %(t)s/hinten; if [ -f %(t)s/weg ]; then sleep .3; echo Bild; exit 0; fi; while [ ! -f %(t)s/weg ]; do sleep .1; done; exit 143;;
      *vorn*) echo "rk: Job eeeeeeeeeeeeeee5" >&2; while [ ! -f %(t)s/weg ]; do sleep .1; done; sleep 2.5; echo Geslict; exit 0;; esac;;
  abbrechen) touch %(t)s/weg;;
  warteschlange) cat %(t)s/schlange$([ -f %(t)s/weg ] && echo 2);;
esac
''' % dict(t=t))
job = lambda i, z, rang, q='vibefab', wo='server', s=50: dict(id=i, zustand=z, rang=rang, etiketten=dict(quelle=q), rechner=wo, laufzeit_s=s)
fremd = [job('f' * 16, 'laeuft', 4, 'muehlhagen', s=1), job('1' * 16, 'laeuft', 4, s=1), job('2' * 16, 'laeuft', 2, s=1)]          # (one from others, one without a note here, one the user is also waiting for)
(t / 'schlange').write_text(json.dumps(dict(jobs=fremd + [job('ddddddddddddddd4', 'laeuft', 4), job('eeeeeeeeeeeeeee5', 'wartet', 1)])))
(t / 'schlange2').write_text(json.dumps(dict(jobs=fremd + [job('eeeeeeeeeeeeeee5', 'laeuft', 1)])))
aus = {}
def lauf(name, rang, **mehr):
    aus[name] = subprocess.run([R, 'lauf', '--rang', rang, '--', name], capture_output=True, text=True, timeout=40, env=dict(os.environ, **mehr))
h = threading.Thread(target=lauf, args=('hinten', '4'))
h.start()
while not (t / 'hinten').is_file() or 'ddddddddddddddd4' not in offen():
    time.sleep(.05)
v = threading.Thread(target=lauf, args=('vorn', '1'), kwargs=dict(RK_STAND=str(t / 'stand'), RK_NUTZER='1'))          # (sein Tipp: werkstatt_vorrang)
t0 = time.time()
v.start()
gesehen = set()
while v.is_alive():
    if (t / 'stand').is_file():
        gesehen.add((t / 'stand').read_text())
    time.sleep(.05)
ist('der eilige kommt gleich dran', aus['vorn'].returncode == 0 and time.time() - t0 < 8, aus['vorn'], time.time() - t0)
ist('und man sieht, ob er wartet oder rechnet', {'wartet', 'laeuft'} <= gesehen, gesehen)
h.join(30)
ist('der andere fängt von selbst noch einmal an und merkt nichts', (aus['hinten'].stdout, aus['hinten'].returncode) == ('Bild\n', 0), aus['hinten'])
ist('nur der eine wurde weggeschickt', [g for g in gesagt() if g.startswith('abbrechen')] == ['abbrechen ddddddddddddddd4'], gesagt())
ist('es bleibt nichts liegen', offen() == [], offen())
# ---- the same when a page asks for the number (milling plan)
(t / 'weg').unlink()
(t / 'gesagt').unlink()
rk.write_text(rk.read_text().replace('  lauf) case "$*" in', '  lauf) case "$*" in\n      *--nicht-warten*) echo \'{"id": "eeeeeeeeeeeeeee5"}\'; exit 0;;', 1))
D._merk('ddddddddddddddd4')
os.environ['RK_NUTZER'] = '1'
ruf('lauf', '--nicht-warten', '--json', '--rang', '1', '--', 'x')
del os.environ['RK_NUTZER']
ruf('zustand', 'eeeeeeeeeeeeeee5', '--json')
ist('auch wer nach der Nummer fragt, bekommt Platz', 'abbrechen ddddddddddddddd4' in gesagt(), gesagt())
ruf('zustand', 'eeeeeeeeeeeeeee5', '--json')
ruf('zustand', 'eeeeeeeeeeeeeee5', '--json')
ist('und nur einmal', sum(g.startswith('abbrechen') for g in gesagt()) == 1 and not (D.ORT / 'eeeeeeeeeeeeeee5.eilig').exists(), gesagt())
ist('ist keiner von uns da, wartet er', D._macht_platz(fremd + [job('eeeeeeeeeeeeeee5', 'wartet', 1)], 'eeeeeeeeeeeeeee5') is None)

print('ALLES GUT' if not schlecht else '%d FEHLER' % schlecht)
os._exit(1 if schlecht else 0)

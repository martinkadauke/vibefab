"""A "single part" that needs more than one printed part automatically becomes a project with a plan. pytest.sh test_mehr_als_ein_teil.py"""
import os
import subprocess
import sys
import time

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import projects as P
import werkstatt_plan as W
import werkstatt_teil as T


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


rufe = []
W._denken = lambda pid, *a: rufe.append(pid)          # (no real agent)
with P.database() as db:
    pid = P.create(db, 'Schlüsselkasten mit Holztür')
    db.commit()
T._merke(pid, an=True)
W._weiter()          # (the server has just started, so nothing was there yet)
ist('ohne Anlass passiert nichts', rufe, [])
# the process that builds the part is a different one from the server
r = subprocess.run([sys.executable, '-c', "import sys; sys.path.insert(0, sys.argv[1]); import werkstatt_teil as T; print(T._mehr(sys.argv[2], {}, True, 'Eine Tür aus Holz ist kein Druckteil'))", os.environ['VIBE_WORK'], pid], capture_output=True, text=True, timeout=60)
ist('er sagt es Alex', 'Ich denke es als Projekt durch' in r.stdout)
ist('und es ist kein einfaches Teil mehr', T.ist(pid), False)
W._weiter(nur_neu=True)
time.sleep(.3)
ist('der Server fängt von selbst an zu denken', rufe, [pid])
ist('auf der Seite steht nicht „Unterbrochen“', W.state(pid).get('fehler'), None)
W._weiter(nur_neu=True)
time.sleep(.2)
ist('und nur einmal', rufe, [pid])

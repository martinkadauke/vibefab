"""Starts a test and ends the process right after: los.py test_x.py [...]. A test loads half the app, including background threads that keep running; when Python cleans up underneath them, it sometimes crashes in an encrypted connection ("Segmentation fault" after "ALLES GUT")"""
import os
import runpy
import sys
import traceback

if sys.argv[1] == 'init':          # (data that start empty: the project database, as the server makes it)
    del sys.argv[1]
    sys.path.insert(0, os.environ['VIBE_WORK'])
    import projects
    projects.initialize()
    import rk_dienst
    rk_dienst.einrichten()          # ("rk" is there, as after the server's start)
p = os.path.abspath(sys.argv[1])
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(p))
c = 0
try:
    runpy.run_path(p, run_name='__main__')
except SystemExit as e:
    c = e.code
    if isinstance(c, str):
        print(c, flush=True)
        c = 1
except BaseException:
    traceback.print_exc()
    c = 1
sys.stdout.flush()
sys.stderr.flush()
os._exit(int(c or 0))

"""The recording of a print that nobody fetched: which pieces on the stick belong to it? NO request goes out. Usage: pytest.sh test_aufnahme.py"""
import os
import sys
import time

sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import werkstatt_aufnahme as W


def ist(name, a, b=True):
    if a != b:
        raise SystemExit('FEHLER %s: %r statt %r' % (name, a, b))
    print('ok', name, flush=True)


Z = '''-rwxr-xr-x    1 103      107             4 Dec 23 15:47 index
-rwxr-xr-x    1 103      107      251836149 Dec 17 15:55 ipcam-record.2026-12-17_23-47-35.140.mp4
-rwxr-xr-x    1 103      107      251840513 Dec 17 16:03 ipcam-record.2026-12-17_23-55-42.141.mp4
-rwxr-xr-x    1 103      107       45451681 Dec 17 20:58 ipcam-record.2026-12-18_04-56-48.18.mp4
-rwxr-xr-x    1 103      107      238548997 Dec 18 09:07 ipcam-record.2026-12-18_05-32-25.19.mp4
-rwxr-xr-x    1 103      107      251890911 Dec 18 09:16 ipcam-record.2026-12-18_17-08-24.20.mp4'''.splitlines()
l = W.stuecke(Z)
utc = lambda x: time.strftime('%d. %H:%M:%S', time.gmtime(x))
ist('fünf Stücke, ihr Anfang in Weltzeit', [utc(x['von']) for x in l[:3]], ['17. 15:47:35', '17. 15:55:42', '17. 20:56:48'])
import calendar
t, e = calendar.timegm((2026, 12, 17, 15, 22, 0)), calendar.timegm((2026, 12, 17, 20, 58, 30))
ist('zum Dach gehören die ersten drei', [x['name'][-7:-4] for x in W.fuer(l, t, e)], ['140', '141', '.18'])
ist('zu einem Druck davor keines', W.fuer(l, t - 90000, e - 90000), [])
# ---- and whose recording is it? Day and name tell, even if no list names it
import werkstatt_archiv as A
tag = time.strftime('%Y%m%d', time.localtime(t))
runs = [dict(t=t - 9000, e=t - 8800, netto=200, roh='dach_petg-cf', film=None, datei=None), dict(t=t, e=e, netto=e - t, roh='dach_petg-cf', film=None, datei='a'), dict(t=t - 86400 * 3, e=e - 86400 * 3, netto=e - t, roh='dach_petg-cf', film=None, datei=None)]
ist('die Aufnahme gehört zum langen Lauf dieses Tages', A._lauf_dazu(runs, tag, 'Dach_PETG-CF.mp4', 'film') is runs[1])
ist('zu keinem, der so nicht heißt', A._lauf_dazu(runs, tag, 'Treppe.mp4', 'film'), None)
runs[1]['film'] = 'b'
ist('eine zweite nicht zum selben', A._lauf_dazu(runs, tag, 'dach_petg-cf.mp4', 'film') is runs[0])
print('ALLES GUT')

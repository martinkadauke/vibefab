"""The server backup stops the milling service once a week: no upload that would not finish by then. Computation only, no mill. pytest.sh test_ruhe.py"""
import datetime as dt
import os
import sys
import tempfile
from pathlib import Path

vm = Path(os.environ['VIBE_WORK']).parent / 'vm'
os.environ.update(VIBEMILL_APP_DATEN=tempfile.mkdtemp(), VIBEMILL_NAS=tempfile.mkdtemp(), VIBEMILL_TESTBETRIEB='1', VIBEMILL_RUHE='Di 00:00 45')
sys.path[:0] = [str(vm), str(vm / 'ersatz')]
from vibemill.app import schlange as S

schlecht = []


def ist(name, a, b=True):
    print('ok' if a == b else 'FALSCH', name, '' if a == b else '%r statt %r' % (a, b), flush=True)
    if a != b:
        schlecht.append(name)


z = lambda *a: dt.datetime(2026, 12, *a).astimezone()          # (this date is a Monday)
ist('die nächste Ruhe', S._ruhe(z(28, 23, 10)), (z(29, 0, 0), z(29, 0, 45)))
ist('mitten in der Ruhe', S._ruhe(z(29, 0, 20)), (z(29, 0, 0), z(29, 0, 45)))
ist('danach die der nächsten Woche', S._ruhe(z(29, 0, 50))[0], z(29, 0, 0) + dt.timedelta(days=7))
ist('am Mittwoch', S._ruhe(z(30, 12, 0))[0], z(29, 0, 0) + dt.timedelta(days=7))
klein, gross = dict(bytes=1 << 20), dict(bytes=60 << 20)          # (about 1 hour 57 minutes)
ist('Montag 23:10: die kleine geht noch, die große nicht', (S._passt_davor(klein, z(28, 23, 10)), S._passt_davor(gross, z(28, 23, 10))), (True, False))
ist('Montag 21 Uhr: auch die große', S._passt_davor(gross, z(28, 21, 0)))
ist('während der Sicherung nichts', S._passt_davor(klein, z(29, 0, 20)), False)
ist('gleich danach alles', S._passt_davor(gross, z(29, 0, 46)))
ist('an jedem anderen Abend wie immer', S._passt_davor(gross, z(30, 23, 10)))
ist('ohne Einstellung gibt es keine Ruhe', (S._ruhe(z(28, 23, 10), ''), S._passt_davor(gross, z(28, 23, 59), '')), (None, True))
ist('Unsinn schadet nicht', S._ruhe(z(28, 23, 10), 'irgendwann nachts'), None)

# ---- the queue itself: the large one waits, the small one goes first, "now" always
gestartet = []
S.fraese_steht = lambda: (True, '')
S.fraese.hochladen_starten = lambda mappe, n, nur=None, eintrag=None: gestartet.append(nur[0]) or dict(id='u')
S._kette_nur_jetzt = lambda: False
S.carvera.VERBINDUNG = None
e = lambda i, d, b, **k: dict(id=i, mappe='m', datei=d, bytes=b, status='wartet', **k)


def lauf(uhr, eintraege):
    gestartet.clear()
    S._jetzt = lambda: uhr
    S._still_seit = -1e9
    S._speichern(dict(eintraege=eintraege, freigabe=None, pause_bis=None))
    S._takt()
    return list(gestartet)


ist('Montag 23:20: die kleine zuerst', lauf(z(28, 23, 20), [e('1', 'gross.nc', 60 << 20), e('2', 'klein.nc', 1 << 20)]), ['klein.nc'])
ist('nur die große: sie wartet', lauf(z(28, 23, 20), [e('1', 'gross.nc', 60 << 20)]), [])
ist('und er liest, warum', S.zeigen()['grund'], 'Sicherung des Servers um 00:00, danach geht es weiter')
ist('nach der Sicherung geht sie los', lauf(z(29, 0, 50), [e('1', 'gross.nc', 60 << 20)]), ['gross.nc'])
ist('worauf er wartet, lädt sofort', lauf(z(28, 23, 20), [e('1', 'gross.nc', 60 << 20, jetzt=True)]), ['gross.nc'])
print('ALLES GUT' if not schlecht else 'SCHLECHT: %s' % schlecht)
raise SystemExit(bool(schlecht))

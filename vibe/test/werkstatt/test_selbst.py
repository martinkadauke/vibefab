"""What gets computed automatically: a new design goes before the recalculation of old plans (a fresh crest once sat behind 130 keycaps that were only being checked again).
bash vibe/test/pytest.sh test_selbst.py"""
import os
import sys
import time

assert not os.environ['BOARD_WORK_DATA'].startswith('/data/'), 'nur mit einer Kopie der Daten'
sys.path.insert(0, os.environ['VIBE_WORK'])
sys.argv = sys.argv[:1]
import projects as P
import werkstatt_ablage as ABLAGE
import werkstatt_selbst as S


def ist(name, ok, *mehr):
    if not ok:
        raise SystemExit('FEHLER %s %r' % (name, mehr))
    print('ok', name, flush=True)


with P.database() as db:
    alt, neu = P.create(db, 'Alt Probe'), P.create(db, 'Neu Probe')
    db.commit()
for p in (alt, neu):
    ABLAGE.projekt(p).mkdir(parents=True, exist_ok=True)
da = [(alt, 1, time.time() - 9e5)]
S._projekte = lambda db: list(da)
S._marke = lambda art: 'heute'
getan = []


def machen(pid, weg):
    for teil in range(6):
        if weg():
            return []
        getan.append((pid, teil))
        if (pid, teil) == (alt, 1) and len(da) == 1:          # (a new design arrives in the middle)
            da.append((neu, 2, time.time() - 1000))
    return []


S.ARTEN = dict(fraesen=machen)
S._merke(alt, 'fraesen', rev=1, code='gestern', t=1, fehler=[], versuche=1, nochmal=False)
ist('nach einer neuen Fassung der Programme ist das alte wieder dran', S._faellig('fraesen') == [(alt, 1)])
S.eins(alt, 1, 'fraesen')
ist('kommt etwas Neues, macht es Platz', getan == [(alt, 0), (alt, 1)] and S._lies(alt)['fraesen']['code'] == 'gestern', getan)
ist('das Neue ist als Nächstes dran', S._faellig('fraesen')[0] == (neu, 2), S._faellig('fraesen'))
S.eins(neu, 2, 'fraesen')
ist('und wird ganz gemacht', getan[2:] == [(neu, n) for n in range(6)] and S._lies(neu)['fraesen']['rev'] == 2, getan)
S.eins(alt, 1, 'fraesen')
ist('danach geht es mit dem alten weiter', getan[8:] == [(alt, n) for n in range(6)] and S._lies(alt)['fraesen']['code'] == 'heute' and S._faellig('fraesen') == [], getan)
da[0] = (alt, 3, time.time() - 500)
S._merke(neu, 'fraesen', rev=1)
getan.clear()
S.eins(alt, 3, 'fraesen')
ist('zwei neue Entwürfe unterbrechen sich nicht gegenseitig', getan == [(alt, n) for n in range(6)], getan)
print('ALLES GUT')

"""Which version of Kelvin is taken: the newest that is old enough, also when a new one comes out every day; and both layouts of its archive end up in the same place"""
import datetime as dt
import io
import os
import sys
import tarfile
import tempfile
from pathlib import Path

sys.path.insert(0, os.environ.get('VIBE_WORK') or str(Path(__file__).resolve().parents[3] / 'v10' / 'work'))
import werkstatt_kelvin as K

T = dt.datetime(2026, 6, 30, 12, tzinfo=dt.timezone.utc)
r = lambda tag, stunden, **m: dict(dict(tag_name=tag, published_at=(T - dt.timedelta(hours=stunden)).isoformat(), assets=[dict(name=K.ASSET, updated_at=(T - dt.timedelta(hours=stunden)).isoformat())]), **m)


def archiv(namen):
    f = Path(tempfile.mkdtemp()) / 'k.tar.xz'
    with tarfile.open(f, 'w:xz') as t:
        for n in namen:
            i = tarfile.TarInfo(n)
            i.size = 2
            i.mode = 0o755
            t.addfile(i, io.BytesIO(b'ok'))
    ziel = Path(tempfile.mkdtemp())
    K._auspacken(f, ziel)
    return ziel / 'Kelvin'


if __name__ == '__main__':
    w = lambda l: K._wahl(l, T)['tag_name']
    assert w([r('v5', 5), r('v4', 29), r('v3', 53), r('v2', 77), r('v1', 101)]) == 'v2'
    assert w([r('v5', 5), r('v4', 29)]) == 'v5'
    assert w([r('v5', 80, prerelease=True), r('v4', 90, draft=True), r('v3', 100)]) == 'v3'
    assert w([r('v5', 80, assets=[]), r('v3', 100)]) == 'v3'
    alt, neu = archiv(['Kelvin/bin/kelvin', 'Kelvin/share/x']), archiv(['Kelvin/kelvin', 'Kelvin/state', 'Kelvin/app-0.2.6/bin/kelvin', 'Kelvin/app-0.2.6/share/x'])
    for o in (alt, neu):
        assert sorted(str(p.relative_to(o)) for p in o.rglob('*') if p.is_file()) == ['bin/kelvin', 'share/x'], o
    for schlecht in (['Kelvin/nichts'], ['anders/bin/kelvin']):
        try:
            archiv(schlecht)
            raise AssertionError(schlecht)
        except RuntimeError:
            pass
    print('ALLES GUT')

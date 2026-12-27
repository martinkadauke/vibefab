"""vibeFab: hands calculations to another computer in the house and fetches what came of them; the commands are those of rk_hier (one program for both, rk_dienst.einrichten chooses). The other computer runs the same vibeFab as
a mere calculator (rechner_dienst.py), or any service that speaks the same few addresses. What it does not offer is worked through here.

RK_DIENST: its address. RK_TOKEN: its key (settings: werkstatt_einrichtung). Neither is ever printed."""
import gzip
import io
import json
import os
import signal
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

import rk_hier as H

WEG = 'Der Rechenserver antwortet nicht.'


class Fort(LookupError):
    """it is not there"""


def ruf(weg, art='GET', daten=None, roh=None, zeit=60, bytes_=False):
    kopf = {'Authorization': 'Bearer ' + (os.environ.get('RK_TOKEN') or '').strip(), 'Content-Type': 'application/gzip' if roh is not None else 'application/json'}
    b = roh if roh is not None else json.dumps(daten).encode() if daten is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(os.environ['RK_DIENST'].rstrip('/') + weg, data=b, headers=kopf, method=art), timeout=zeit) as r:
            x = r.read()
            return x if bytes_ else json.loads(x or b'{}')
    except urllib.error.HTTPError as e:
        try:
            t = json.loads(e.read()).get('fehler')
        except (ValueError, AttributeError):
            t = ''
        if e.code in (401, 403):
            raise Fort('Der Rechenserver nimmt den Schlüssel nicht an.') from None
        raise LookupError(t or '%s (%d)' % (WEG, e.code)) from None
    except (OSError, ValueError, KeyError):
        raise Fort(WEG) from None


def bietet(umgebung):
    """does it have this environment? Asked once a minute"""
    f = H.ORT / '.angebot.json'
    try:
        d = json.loads(f.read_text(encoding='utf-8'))
        if time.time() - d['t'] < 60 and d['wo'] == os.environ.get('RK_DIENST'):
            return umgebung in d['da']
    except (OSError, ValueError, KeyError):
        pass
    try:
        da = [u['name'] for u in ruf('/umgebungen', zeit=6).get('umgebungen') or []]
    except LookupError:
        da = []
    H.ORT.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(dict(t=time.time(), wo=os.environ.get('RK_DIENST'), da=da)), encoding='utf-8')
    return umgebung in da


def packe(dateien):
    b = io.BytesIO()
    with gzip.GzipFile(filename='', fileobj=b, mode='wb', compresslevel=3, mtime=0) as g, tarfile.open(fileobj=g, mode='w', format=tarfile.GNU_FORMAT) as t:
        for z in sorted(dateien):
            i = tarfile.TarInfo(z)
            i.size, i.mode = os.path.getsize(dateien[z]), 0o644
            with open(dateien[z], 'rb') as f:
                t.addfile(i, f)
    return b.getvalue()


def entpacke(roh, nach):
    """only plain files, only below the folder -> their names"""
    out, nach = [], Path(nach)
    with tarfile.open(fileobj=io.BytesIO(roh), mode='r:gz') as t:
        for m in t.getmembers():
            teile = [x for x in m.name.replace('\\', '/').split('/') if x not in ('', '.')]
            if not m.isfile() or not teile or '..' in teile or m.name.startswith('/') or ':' in teile[0]:
                continue
            z = nach.joinpath(*teile)
            z.parent.mkdir(parents=True, exist_ok=True)
            z.write_bytes(t.extractfile(m).read())
            out.append('/'.join(teile))
    return out


def reiche_ein(a, hier):
    if not a.befehl:
        raise LookupError('Es fehlt der Befehl.')
    d = H._sammle(a.dateien, a.mit, Path(hier))
    if a.nas:          # (the shared folder is only here: what the job reads there goes along)
        nas = Path(os.environ.get('VIBE_NAS') or '/mnt/documents')
        for x in a.befehl:
            if x.startswith('/nas/') and (nas / x[5:]).is_file():
                d['nas/' + x[5:]] = nas / x[5:]
        a.befehl = [x[1:] if x.startswith('/nas/') and x[1:] in d else x for x in a.befehl]
    e = ruf('/eingang', 'POST', roh=packe(d), zeit=900)['eingang'] if d else None
    return ruf('/jobs', 'POST', dict(umgebung=a.umgebung, befehl=a.befehl, eingang=e, kerne=a.kerne, ram_gb=a.ram, zeitlimit_min=a.zeit, rang=a.rang, etiketten=dict(x.split('=', 1) for x in a.etikett if '=' in x), nas=[], ergebnis_muster=a.ergebnis, idempotenz=None,
                                     wandern=a.wandern, fuer_maschine=True if a.fuer_maschine else None, kern_belegt=False))['id']


def hole(jid, nach):
    return entpacke(ruf('/jobs/%s/ergebnis' % jid, zeit=1800, bytes_=True), nach) if (ruf('/jobs/%s/ergebnis.json' % jid).get('dateien')) else []


def main(args):
    a = H._leser().parse_args(args)
    if a.was in ('zustand', 'holen', 'abbrechen') and (H.ORT / str(a.id) / 'job.json').is_file() or a.was == 'lauf' and not bietet(a.umgebung):
        return H.main(args)
    if a.was in ('warteschlange', 'verlauf', 'umgebungen', 'kontingent'):
        return H._raus(ruf('/%s%s' % (a.was, '?n=%d' % a.n if a.was == 'verlauf' else '')))
    if a.was == 'abbrechen':
        ruf('/jobs/' + a.id, 'DELETE')
        return print('abgebrochen: %s' % a.id)
    if a.was == 'zustand':
        return H._raus(ruf('/jobs/' + a.id))
    if a.was == 'holen':
        j = ruf('/jobs/' + a.id)
        if not j.get('ergebnis_da'):
            raise LookupError('Hier gibt es nichts zu holen: %s' % j.get('zustand'))
        return H._raus(dict(id=a.id, zustand=j['zustand'], exitcode=j.get('exitcode'), dateien=hole(a.id, a.nach or '.')))
    a.befehl = a.befehl[1:] if a.befehl[:1] == ['--'] else a.befehl
    jid = reiche_ein(a, os.getcwd())
    if not a.still:
        print('rk: Job %s' % jid, file=sys.stderr, flush=True)
    if a.nicht_warten:
        return H._raus(ruf('/jobs/' + jid))

    def weg(*_):
        try:
            ruf('/jobs/' + jid, 'DELETE', zeit=5)
        finally:
            os._exit(143)
    signal.signal(signal.SIGTERM, weg)
    j, stumm = {}, 0
    while j.get('zustand') not in H.ENDE:
        time.sleep(.5 if not j else 1.2)
        try:
            j, stumm = ruf('/jobs/' + jid, zeit=20), 0
        except Fort:
            stumm += 1
            if stumm > 50:
                raise
    sys.stdout.write(j.get('stdout') or '')
    sys.stderr.write(j.get('stderr') or '')
    if not a.kein_holen:
        hole(jid, a.nach or '.')
    if a.json:
        H._raus(j)
    return {'ram_limit': H.RAM, 'zeitlimit': H.ZEIT}.get(j['zustand'], int(j.get('exitcode') or (0 if j['zustand'] == 'fertig' else 1)))


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv[1:]))
    except LookupError as e:
        print('RK-ABBRUCH: %s' % e, file=sys.stderr)
        sys.exit(H.KEIN_PLATZ if isinstance(e, Fort) else 2)

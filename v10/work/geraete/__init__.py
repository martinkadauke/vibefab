"""vibeFab: things that switch something, one small file per maker. shelly.py is the pattern; docs/ADD_A_DEVICE.md explains it to whoever adds the next one (an AI agent, most likely).

A driver is a module with
    NAME = 'Shelly'                          how the maker is called on the page
    PORTS = (80,)                            where the search knocks; a driver only sees addresses of the home network where one of these ports is open
    erkenne(ip, port)                        -> {name, modell, kanaele} when it is one of this maker's, else None. One harmless question, never one that changes something
    stand(g)                                 -> {an: bool, leistung: W or None, heute: kWh or None}          g: the device as it stands in the settings: {adresse, kanal, …}
    schalte(g, an)                           switches it; raises Fehler with a plain sentence when it could not
Everything else (the tile, the question before a machine loses its power, the search, the setup) is done by the rest of vibeFab.

They are found by lying in this folder, or in <data>/treiber/ for those that belong to one installation only and shall survive an update. frag() is all they need for HTTP."""
import http.client
import importlib
import importlib.util
import json
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HIER, EIGENE = Path(__file__).parent, Path(os.environ.get('BOARD_WORK_DATA', '/data/werk')).parent / 'treiber'
FRISCH = 1.5          # (s) two open pages ask a device once
_lock, _alle, _merk = threading.RLock(), {}, {}


class Fehler(RuntimeError):
    """a plain sentence for the page"""


def frag(ip, weg, port=80, zeit=2.0, art='GET', daten=None, kopf=None):
    """one HTTP request to a device -> (status, JSON or text). Not there: Fehler"""
    c = http.client.HTTPConnection(ip, port, timeout=zeit)
    try:
        c.request(art, weg, body=json.dumps(daten) if daten is not None else None, headers=dict({'Accept': 'application/json', **({'Content-Type': 'application/json'} if daten is not None else {})}, **(kopf or {})))
        r = c.getresponse()
        b = r.read(262144)
        try:
            return r.status, json.loads(b)
        except ValueError:
            return r.status, b.decode('utf-8', 'replace')[:4000]
    except (OSError, http.client.HTTPException) as e:
        raise Fehler('Nicht erreichbar') from e
    finally:
        c.close()


def alle():
    """{name of the file: driver}. One that does not load is left out and said in the log; it never keeps the others from working"""
    with _lock:
        if not _alle:
            for o in (HIER, EIGENE):
                for f in sorted(o.glob('*.py')) if o.is_dir() else ():
                    if f.stem.startswith('_'):
                        continue
                    try:
                        if o == HIER:
                            m = importlib.import_module('geraete.' + f.stem)
                        else:
                            s = importlib.util.spec_from_file_location('geraete.' + f.stem, f)
                            m = importlib.util.module_from_spec(s)
                            sys.modules['geraete.' + f.stem] = m
                            s.loader.exec_module(m)
                        fehlt = [k for k in ('NAME', 'PORTS', 'erkenne', 'stand', 'schalte') if not hasattr(m, k)]
                        if fehlt:
                            raise AttributeError('es fehlt: ' + ', '.join(fehlt))
                        _alle[f.stem] = m
                    except Exception as e:
                        print('geraete: %s: %s: %s' % (f.name, type(e).__name__, str(e)[:200]), flush=True)
        return dict(_alle)


def ports():
    return sorted({p for m in alle().values() for p in m.PORTS})


def erkenne(ip, port):
    """whose is it? -> {treiber, name, modell, kanaele} or None"""
    for k, m in alle().items():
        if port in m.PORTS:
            try:
                d = m.erkenne(ip, port)
            except Fehler:
                return None
            except Exception as e:
                print('geraete: %s bei %s: %s' % (k, ip, type(e).__name__), flush=True)
                continue
            if d:
                return dict(d, treiber=k, marke=m.NAME)
    return None


def kennt(g):
    return (g or {}).get('weg') in alle()


def stand(g):
    """the device's state, asked at most every FRISCH seconds; {fehler: sentence} when it does not answer"""
    k = (g.get('weg'), g.get('adresse'), g.get('kanal') or 0)
    with _lock:
        t, d = _merk.get(k, (0, None))
    if d is not None and time.time() - t < FRISCH:
        return d
    try:
        d = alle()[g['weg']].stand(g)
    except Fehler as e:
        d = dict(fehler=str(e))
    except Exception as e:
        print('geraete: %s: %s: %s' % (g.get('weg'), type(e).__name__, str(e)[:160]), flush=True)
        d = dict(fehler='Antwortet nicht richtig')
    with _lock:
        _merk[k] = (time.time(), d)
    return d


def lies(l):
    """many at once, each with its own patience"""
    l = [g for g in l if kennt(g)]
    if len(l) > 1:
        with ThreadPoolExecutor(8) as p:
            list(p.map(stand, l))
    return {g['id']: stand(g) for g in l}


def schalte(g, an):
    try:
        alle()[g['weg']].schalte(g, bool(an))
    finally:
        with _lock:
            _merk.pop((g.get('weg'), g.get('adresse'), g.get('kanal') or 0), None)

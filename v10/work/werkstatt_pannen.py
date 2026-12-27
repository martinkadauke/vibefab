"""Mistakes in our own program. A field on a phone once showed what was typed and kept nothing, because its line of program broke, and nobody noticed. Now every such mistake is written down:
from the pages (vibe-netz.js sends what, where in which file, on which page) and from the server (a request, a thread in the background). Kept in pannen.jsonl, the same one counted instead of written again.
  merke(text)        what the page sent (JSON)
  server(e, wo)      an exception of the server
  fuer_ihn(e, wo)    -> the sentence a page shows for an exception. Only what our own files raise on purpose carries words meant for the user; a mistake is noted, and the user reads that, not Python's English
  liste()            the latest first: [{t, z (last time), n, was, wo, seite, fassung}]"""
import http.client
import json
import os
import re
import threading
import time
import traceback
import urllib.error
from pathlib import Path

HIER = os.path.realpath(os.path.dirname(__file__)) + os.sep
SATZ, STILL = 'Das hat nicht geklappt. Der Fehler ist notiert.', 'Gerade kommt keine Antwort. Gleich noch einmal versuchen.'

DATEI = Path(os.environ.get('BOARD_WORK_DATA') or Path(__file__).parent) / 'werkstatt' / 'pannen.jsonl'
HOECHSTENS = 200
_lock = threading.Lock()


def _lies():
    try:
        return [json.loads(z) for z in DATEI.read_text(encoding='utf-8').splitlines() if z.strip()]
    except (OSError, ValueError):
        return []


def merke(text, fassung=''):
    try:
        d = json.loads(str(text)[:1200])
        was, wo, seite = (re.sub(r'[^\w .,:;/()\[\]{}<>\'"„“#=+&|!?-]', '', str(d.get(k) or ''))[:n] for k, n in (('t', 200), ('wo', 300), ('seite', 80)))
    except (ValueError, AttributeError):
        return False
    if not was:
        return False
    print('PANNE: %s | %s | %s' % (was, wo, seite), flush=True)
    with _lock:
        l, jetzt = _lies(), round(time.time())
        x = next((x for x in l if x.get('was') == was and x.get('wo') == wo and x.get('fassung') == fassung), None)
        if x:
            x.update(z=jetzt, n=(x.get('n') or 1) + 1, seite=seite)
        else:
            l.append(dict(t=jetzt, z=jetzt, n=1, was=was, wo=wo, seite=seite, fassung=fassung))
        l = sorted(l, key=lambda x: x.get('z') or 0)[-HOECHSTENS:]
        DATEI.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATEI.with_suffix('.tmp')
        tmp.write_text(''.join(json.dumps(x, ensure_ascii=False) + '\n' for x in l), encoding='utf-8')
        os.replace(tmp, DATEI)
    return True


def _unsere(e):
    return [f for f in traceback.extract_tb(e.__traceback__) if os.path.realpath(f.filename).startswith(HIER)]


def gewollt(e):
    l = traceback.extract_tb(e.__traceback__)
    return bool(l) and os.path.realpath(l[-1].filename).startswith(HIER) and bool(re.search(r'\braise\b', l[-1].line or ''))


def server(e, wo=''):
    weg = ' < '.join('%s:%s %s' % (os.path.basename(f.filename), f.lineno, f.name) for f in reversed(_unsere(e)[-3:]))
    return merke(json.dumps(dict(t='%s: %s' % (type(e).__name__, str(e)[:150]), wo=weg, seite=str(wo)[:80])))


def fuer_ihn(e, wo=''):
    if gewollt(e):
        return str(e)
    if isinstance(e, (ConnectionError, TimeoutError, urllib.error.URLError, http.client.HTTPException)):          # (a machine or a service that is just not there: no mistake of ours)
        print('keine Antwort: %s | %s: %s' % (wo, type(e).__name__, str(e)[:160]), flush=True)
        return STILL
    server(e, wo)
    return SATZ


def liste():
    return sorted(_lies(), key=lambda x: -(x.get('z') or 0))

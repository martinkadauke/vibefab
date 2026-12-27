"""vibeFab: a page file's address carries a mark of its content, so the phone keeps the file for good and asks again only for what changed
(projects were slow to load). Before, every opening of the app loaded all
38 files and every picture anew. The pages themselves are never kept: they name the files that belong to the server's own code.

  marken(html)     /project-assets/x.js -> /project-assets/x.js?v=<mark>, in the page's script and stylesheet tags
  senden(h, ...)   a file asked for by its present mark: keep it a year; without a mark (an import, an old page) as before, never kept"""
import gzip
import hashlib
import re

import page_sources

EWIG = 'private, max-age=31536000, immutable'
TAG = re.compile(rb'<(?:script|link)\b[^>]*>')
ZIEL = re.compile(rb'((?:src|href)="/project-assets/)([\w.-]+\.(?:js|css))"')
_marke, _gepackt = {}, {}


def marke(name):
    try:
        t = page_sources.mtime_ns(name)
        m = _marke.get(name)
        if not m or m[0] != t:
            m = _marke[name] = (t, hashlib.sha1(page_sources.read_bytes(name)).hexdigest()[:10])
        return m[1]
    except OSError:
        return ''


def marken(html):
    def ziel(m):
        s = marke(m.group(2).decode())
        return m.group(1) + m.group(2) + (b'?v=' + s.encode() if s else b'') + b'"'

    # (a module is also imported by its plain name; under two addresses it would run twice)
    return TAG.sub(lambda m: m.group(0) if b'type="module"' in m.group(0) else ZIEL.sub(ziel, m.group(0)), html)


def nimmt_gzip(h):
    return 'gzip' in (getattr(h, 'headers', None) or {}).get('Accept-Encoding', '')


def senden(h, name, art, kopf, v):
    b, s = page_sources.read_bytes(name), marke(name)
    cache = EWIG if v and v == s else 'no-store'
    if len(b) < 1400 or not nimmt_gzip(h):
        return h._send(200, b, art, kopf, cache=cache)
    g = _gepackt.get(name)
    if not g or g[0] != s:
        g = _gepackt[name] = (s, gzip.compress(b, 6))
    return h._send(200, g[1], art, dict(kopf or {}, **{'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding'}), cache=cache)

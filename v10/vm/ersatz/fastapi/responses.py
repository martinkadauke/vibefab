"""what goes back (see __init__.py)"""
import asyncio
import datetime
import email.utils
import hashlib
import inspect
import json
import mimetypes
import os
import re
from pathlib import Path
from urllib.parse import quote


def _sonst(x):
    if isinstance(x, (set, frozenset, tuple)) or inspect.isgenerator(x):
        return list(x)
    if isinstance(x, (Path,)):
        return str(x)
    if isinstance(x, (datetime.datetime, datetime.date, datetime.time)):
        return x.isoformat()
    if isinstance(x, bytes):
        return x.decode()
    raise TypeError('%s geht nicht als JSON' % type(x).__name__)


class Response:
    media_type = None

    def __init__(self, content=None, status_code=200, headers=None, media_type=None, **k):
        self.status_code, self.kopf = status_code, {str(a).lower(): str(b) for a, b in (headers or {}).items()}
        self.media_type = media_type or self.media_type
        self.body = self.mache(content)

    def mache(self, c):
        return b'' if c is None else c if isinstance(c, (bytes, bytearray, memoryview)) else str(c).encode('utf-8')

    def typ(self):
        t = self.media_type
        return t + '; charset=utf-8' if t and t.startswith('text/') and 'charset=' not in t.lower() else t

    async def anfang(self, send, laenge=None):
        k = dict(self.kopf)
        if self.typ() and 'content-type' not in k:
            k['content-type'] = self.typ()
        if laenge is not None and 'content-length' not in k:
            k['content-length'] = str(laenge)
        await send(dict(type='http.response.start', status=self.status_code, headers=[(a.encode('latin-1'), b.encode('latin-1', 'replace')) for a, b in k.items()]))

    async def __call__(self, scope, receive, send):
        await self.anfang(send, len(self.body))
        await send(dict(type='http.response.body', body=bytes(self.body)))


class PlainTextResponse(Response):
    media_type = 'text/plain'


class HTMLResponse(Response):
    media_type = 'text/html'


class JSONResponse(Response):
    media_type = 'application/json'

    def mache(self, c):
        return json.dumps(c, ensure_ascii=False, allow_nan=False, separators=(',', ':'), default=_sonst).encode('utf-8')


class StreamingResponse(Response):
    def __init__(self, content, status_code=200, headers=None, media_type=None, **k):
        super().__init__(None, status_code, headers, media_type)
        self.quelle = content

    async def __call__(self, scope, receive, send):
        await self.anfang(send)
        if hasattr(self.quelle, '__aiter__'):
            try:
                async for x in self.quelle:
                    await send(dict(type='http.response.body', body=x if isinstance(x, bytes) else x.encode('utf-8'), more_body=True))
            finally:
                zu = getattr(self.quelle, 'aclose', None)
                if zu:
                    await zu()
        else:
            for x in self.quelle:
                await send(dict(type='http.response.body', body=x if isinstance(x, bytes) else x.encode('utf-8'), more_body=True))
        await send(dict(type='http.response.body', body=b''))


class FileResponse(Response):
    def __init__(self, path, status_code=200, headers=None, media_type=None, filename=None, **k):
        super().__init__(None, status_code, headers, media_type or mimetypes.guess_type(filename or str(path))[0] or 'text/plain')
        self.path = path
        if filename:
            n = quote(filename)
            self.kopf.setdefault('content-disposition', 'attachment; filename="%s"' % filename if n == filename else "attachment; filename*=utf-8''" + n)

    async def __call__(self, scope, receive, send):
        try:
            s = os.stat(self.path)
        except OSError:
            raise RuntimeError('File at path %s does not exist.' % self.path) from None
        self.kopf.setdefault('accept-ranges', 'bytes')
        self.kopf.setdefault('last-modified', email.utils.formatdate(s.st_mtime, usegmt=True))
        self.kopf.setdefault('etag', '"%s"' % hashlib.md5(('%s-%s' % (s.st_mtime, s.st_size)).encode(), usedforsecurity=False).hexdigest())
        kopf = {a.decode('latin-1').lower(): b.decode('latin-1') for a, b in scope['headers']}
        von, bis = 0, s.st_size
        m = re.fullmatch(r'bytes=(\d*)-(\d*)', (kopf.get('range') or '').strip())
        if m and (m[1] or m[2]) and self.status_code == 200 and ('if-range' not in kopf or kopf['if-range'] in (self.kopf['etag'], self.kopf['last-modified'])):
            von, bis = (int(m[1]), min(int(m[2]) + 1 if m[2] else s.st_size, s.st_size)) if m[1] else (max(0, s.st_size - int(m[2])), s.st_size)
            if von >= bis:
                return await PlainTextResponse(status_code=416, headers={'content-range': 'bytes */%d' % s.st_size})(scope, receive, send)
            self.status_code, self.kopf['content-range'] = 206, 'bytes %d-%d/%d' % (von, bis - 1, s.st_size)
        await self.anfang(send, bis - von)
        if scope['method'] != 'HEAD':
            with open(self.path, 'rb') as f:
                f.seek(von)
                rest = bis - von
                while rest > 0:
                    x = f.read(min(262144, rest))
                    if not x:
                        break
                    rest -= len(x)
                    await send(dict(type='http.response.body', body=x, more_body=True))
        await send(dict(type='http.response.body', body=b''))


_ = asyncio          # (its loop runs all this)

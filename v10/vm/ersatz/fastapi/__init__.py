"""vibeFab's stand-in for FastAPI: just what vibemill's server.py uses of it, on Python alone (vibeFab's container has no FastAPI, and the engine at the mill is to run in it unchanged; HERKUNFT.md).

Every request has a thread and an event loop of its own (uvicorn.py), so a plain function is simply called and `run_in_threadpool` too. Routes, parameters out of path, query, JSON body and form, HTTPException,
exception handlers, pure ASGI middleware, files with ranges, streams. What it does not know it refuses when the program starts, not when a request comes."""
import inspect
import json
import re
from email.parser import BytesParser
from email.policy import HTTP
from urllib.parse import parse_qsl, unquote

from .responses import FileResponse, HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse          # noqa: F401

__version__ = 'vibefab'
_FEHLT = object()


class HTTPException(Exception):
    def __init__(self, status_code, detail=None, headers=None):
        super().__init__(detail)
        self.status_code, self.detail, self.headers = status_code, detail if detail is not None else {404: 'Not Found', 405: 'Method Not Allowed'}.get(status_code, 'Error'), headers


class _Feld:
    def __init__(self, art, default=_FEHLT):
        self.art, self.default = art, _FEHLT if default is ... else default


Body = lambda default=_FEHLT, **k: _Feld('body', default)
Form = lambda default=_FEHLT, **k: _Feld('form', default)
File = lambda default=_FEHLT, **k: _Feld('file', default)
Query = lambda default=_FEHLT, **k: _Feld('query', default)


class UploadFile:
    def __init__(self, filename, daten, content_type=''):
        self.filename, self.content_type, self._d, self._i, self.size = filename, content_type, daten, 0, len(daten)

    async def read(self, n=-1):
        d = self._d[self._i:] if n is None or n < 0 else self._d[self._i:self._i + n]
        self._i += len(d)
        return d

    async def seek(self, i):
        self._i = i

    async def close(self):
        pass


class _Kopf(dict):
    """header names without regard to case"""
    def __init__(self, l):
        super().__init__((k.lower(), v) for k, v in l)

    def get(self, k, sonst=None):
        return super().get(str(k).lower(), sonst)

    def __getitem__(self, k):
        return super().__getitem__(str(k).lower())

    def __contains__(self, k):
        return super().__contains__(str(k).lower())


class _Url:
    def __init__(self, scope):
        self.path, self.query = scope['path'], scope['query_string'].decode('latin-1')

    def __str__(self):
        return self.path + ('?' + self.query if self.query else '')


class Request:
    def __init__(self, scope, receive):
        self.scope, self._r, self._b, self._f = scope, receive, None, None
        self.method, self.path_params = scope['method'], scope.get('path_params') or {}
        self.headers = _Kopf((k.decode('latin-1'), v.decode('latin-1')) for k, v in scope['headers'])
        self.query_params = dict(parse_qsl(scope['query_string'].decode('latin-1'), keep_blank_values=True))
        self.url = _Url(scope)
        self.client = type('Client', (), dict(host=(scope.get('client') or ('', 0))[0], port=(scope.get('client') or ('', 0))[1]))()

    async def body(self):
        if self._b is None:
            teile = []
            while True:
                m = await self._r()
                teile.append(m.get('body') or b'')
                if not m.get('more_body'):
                    break
            self._b = b''.join(teile)
        return self._b

    async def json(self):
        return json.loads(await self.body())

    async def form(self):
        if self._f is None:
            typ, d = self.headers.get('content-type') or '', await self.body()
            self._f = {}
            if typ.lower().startswith('multipart/form-data'):
                n = BytesParser(policy=HTTP).parsebytes(b'Content-Type: ' + typ.encode('latin-1') + b'\r\n\r\n' + d)
                for t in n.iter_parts() if n.is_multipart() else []:
                    name, datei = t.get_param('name', header='content-disposition'), t.get_filename()
                    inhalt = t.get_payload(decode=True) or b''
                    self._f[name] = UploadFile(datei, inhalt, t.get_content_type()) if datei is not None else inhalt.decode('utf-8', 'replace')
            elif typ.lower().startswith('application/x-www-form-urlencoded'):
                self._f = dict(parse_qsl(d.decode('utf-8', 'replace'), keep_blank_values=True))
        return self._f


def _wandle(v, typ, wo, name):
    if typ in (inspect.Parameter.empty, str, None) or not isinstance(v, str):
        return v
    try:
        if typ is bool:
            if v.lower() in ('1', 'true', 'on', 'yes', 't', 'y'):
                return True
            if v.lower() in ('0', 'false', 'off', 'no', 'f', 'n'):
                return False
            raise ValueError
        return typ(v) if typ in (int, float) else v
    except ValueError:
        raise HTTPException(422, [dict(type='%s_parsing' % getattr(typ, '__name__', typ), loc=[wo, name], msg='Input should be a valid ' + _NAMEN.get(typ, getattr(typ, '__name__', '')), input=v)]) from None


_NAMEN = {int: 'integer, unable to parse string as an integer', float: 'number, unable to parse string as a number', bool: 'boolean, unable to interpret input', dict: 'dictionary', list: 'list'}


class FastAPI:
    def __init__(self, title='', version='', **k):
        self.title, self.version, self._wege, self._fehler, self._schichten, self._kern = title, version, [], {}, [], None

    # ---- while the program is being read
    def _weg(self, art, pfad):
        muster = re.compile('^' + re.sub(r'\\\{(\w+)(:path)?\\\}', lambda m: '(?P<%s>%s)' % (m[1], '.*' if m[2] else '[^/]+'), re.escape(pfad).replace(r'\:', ':')) + '$')

        def merke(f):
            for p in inspect.signature(f).parameters.values():
                if p.kind not in (p.POSITIONAL_OR_KEYWORD, p.KEYWORD_ONLY) or isinstance(p.annotation, str) or not (p.annotation in (p.empty, str, int, float, bool, dict, list, Request, UploadFile) or p.annotation is None or isinstance(p.default, _Feld)):
                    raise TypeError('%s %s: %s kennt der Ersatz nicht' % (art, pfad, p))
            self._wege.append((art, muster, f, inspect.signature(f).parameters))
            return f
        return merke

    get = lambda self, pfad, **k: self._weg('GET', pfad)
    post = lambda self, pfad, **k: self._weg('POST', pfad)
    put = lambda self, pfad, **k: self._weg('PUT', pfad)
    delete = lambda self, pfad, **k: self._weg('DELETE', pfad)
    patch = lambda self, pfad, **k: self._weg('PATCH', pfad)

    def exception_handler(self, art):
        def merke(f):
            self._fehler[art] = f
            return f
        return merke

    def add_middleware(self, art, **k):
        self._schichten.append((art, k))          # (the last one added is the outermost, as in Starlette)

    def on_event(self, *a, **k):
        raise TypeError('on_event kennt der Ersatz nicht')

    # ---- a request
    async def __call__(self, scope, receive, send):
        if self._kern is None:
            k = self._geh
            for art, mehr in self._schichten:
                k = art(k, **mehr)
            self._kern = k
        await self._kern(scope, receive, send)

    async def _geh(self, scope, receive, send):
        r = Request(scope, receive)
        try:
            a = await self._antwort(r, scope)
        except Exception as e:
            f = next((self._fehler[k] for k in type(e).__mro__ if k in self._fehler), None)
            if f:
                a = f(r, e)
                a = await a if inspect.isawaitable(a) else a
            elif isinstance(e, HTTPException):
                a = JSONResponse(dict(detail=e.detail), status_code=e.status_code, headers=e.headers)
            else:
                await PlainTextResponse('Internal Server Error', status_code=500)(scope, receive, send)
                raise
        await a(scope, receive, send)

    async def _antwort(self, r, scope):
        art, anderer = 'GET' if r.method == 'HEAD' else r.method, False
        for a, muster, f, felder in self._wege:
            m = muster.match(scope['path'])
            if not m:
                continue
            if a != art:
                anderer = True
                continue
            r.path_params = {k: v for k, v in m.groupdict().items()}
            a = f(**await self._werte(r, felder))
            a = await a if inspect.isawaitable(a) else a
            return a if isinstance(a, Response) else JSONResponse(a)
        raise HTTPException(405 if anderer else 404)

    async def _werte(self, r, felder):
        out, fehlt = {}, []
        body = [p for p in felder.values() if isinstance(p.default, _Feld) and p.default.art == 'body']
        for p in felder.values():
            d, wo = p.default, 'query'
            if p.annotation is Request:
                out[p.name] = r
                continue
            if p.name in r.path_params:
                out[p.name] = _wandle(r.path_params[p.name], p.annotation, 'path', p.name)
                continue
            if isinstance(d, _Feld) and d.art == 'body':
                roh, wo, d = await r.body(), 'body', d.default
                if roh:
                    try:
                        v = json.loads(roh)
                    except ValueError as e:
                        raise HTTPException(422, [dict(type='json_invalid', loc=['body', getattr(e, 'pos', 0)], msg='JSON decode error', input={}, ctx=dict(error=getattr(e, 'msg', str(e))))]) from None
                    v = v if len(body) == 1 else (v or {}).get(p.name, _FEHLT) if isinstance(v, dict) else _FEHLT
                    if v is not _FEHLT and p.annotation is dict and not isinstance(v, dict) or p.annotation is list and not isinstance(v, list):
                        raise HTTPException(422, [dict(type='%s_type' % p.annotation.__name__, loc=['body'], msg='Input should be a valid ' + _NAMEN[p.annotation], input=v)])
                else:
                    v = _FEHLT
            elif isinstance(d, _Feld) and d.art in ('form', 'file'):
                v, wo, d = (await r.form()).get(p.name, _FEHLT), 'body', d.default
            else:
                d = d.default if isinstance(d, _Feld) else _FEHLT if d is p.empty else d
                v = r.query_params.get(p.name, _FEHLT)
            if v is _FEHLT:
                if d is _FEHLT:
                    fehlt.append(dict(type='missing', loc=[wo, p.name] if wo != 'body' or len(body) != 1 else ['body'], msg='Field required', input=None))
                    continue
                v = d
            out[p.name] = _wandle(v, p.annotation, wo, p.name)
        if fehlt:
            raise HTTPException(422, fehlt)
        return out

"""asks a program directly, without a server: what vibemill's own tests use of it (see __init__.py)"""
import asyncio
import json
from urllib.parse import quote, urlencode


class _Antwort:
    def __init__(self, status, kopf, content):
        self.status_code, self.headers, self.content = status, kopf, content

    text = property(lambda self: self.content.decode('utf-8', 'replace'))

    def json(self):
        return json.loads(self.content)


class TestClient:
    __test__ = False

    def __init__(self, app, **k):
        self.app = app

    def request(self, methode, weg, params=None, json=None, data=None, files=None, headers=None, content=None):
        weg, _, frage = weg.partition('?')
        frage = '&'.join(x for x in (frage, urlencode(params or {})) if x)
        kopf, body = {k.lower(): v for k, v in (headers or {}).items()}, content or b''
        if json is not None:
            kopf['content-type'], body = 'application/json', _als(json)
        elif files:
            g, teile = 'vibefabgrenze', []
            for n, v in (data or {}).items():
                teile.append(('Content-Disposition: form-data; name="%s"\r\n\r\n' % n).encode() + str(v).encode())
            for n, v in files.items():
                name, d, *t = v if isinstance(v, tuple) else ('datei', v)
                d = d.read() if hasattr(d, 'read') else d
                teile.append(('Content-Disposition: form-data; name="%s"; filename="%s"\r\nContent-Type: %s\r\n\r\n' % (n, name, t[0] if t else 'application/octet-stream')).encode() + (d if isinstance(d, bytes) else d.encode()))
            kopf['content-type'], body = 'multipart/form-data; boundary=' + g, b''.join(b'--' + g.encode() + b'\r\n' + t + b'\r\n' for t in teile) + b'--' + g.encode() + b'--\r\n'
        elif data:
            kopf['content-type'], body = 'application/x-www-form-urlencoded', urlencode(data).encode()
        out = dict(status=0, kopf={}, body=[])
        scope = dict(type='http', asgi=dict(version='3.0'), http_version='1.1', method=methode, scheme='http', path=weg, raw_path=quote(weg).encode(), query_string=frage.encode(), root_path='',
                     headers=[(k.encode('latin-1'), str(v).encode('latin-1')) for k, v in dict(dict(host='testserver'), **kopf).items()], client=('testclient', 50000), server=('testserver', 80))

        async def receive():
            return dict(type='http.request', body=body if isinstance(body, bytes) else body.encode(), more_body=False)

        async def send(m):
            if m['type'] == 'http.response.start':
                out.update(status=m['status'], kopf={k.decode('latin-1').lower(): v.decode('latin-1') for k, v in m['headers']})
            else:
                out['body'].append(m.get('body') or b'')
        asyncio.run(self.app(scope, receive, send))
        return _Antwort(out['status'], out['kopf'], b''.join(out['body']))

    get = lambda self, weg, **k: self.request('GET', weg, **k)
    head = lambda self, weg, **k: self.request('HEAD', weg, **k)
    post = lambda self, weg, **k: self.request('POST', weg, **k)
    put = lambda self, weg, **k: self.request('PUT', weg, **k)
    patch = lambda self, weg, **k: self.request('PATCH', weg, **k)
    delete = lambda self, weg, **k: self.request('DELETE', weg, **k)


def _als(x):
    return json.dumps(x, ensure_ascii=False).encode('utf-8')

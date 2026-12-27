"""vibeFab's stand-in for uvicorn: an ASGI program on Python's own web server, one thread and one event loop for every request (see fastapi/__init__.py)"""
import asyncio
import sys
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

GRENZE = 512 * 1024 * 1024          # (bytes) nobody sends more


def _handler(app):
    class H(BaseHTTPRequestHandler):
        protocol_version, server_version, timeout = 'HTTP/1.1', 'vibeFab', 75

        def _lauf(self):
            weg, _, frage = self.path.partition('?')
            n = int(self.headers.get('Content-Length') or 0)
            if self.headers.get('Transfer-Encoding', '').lower() == 'chunked':
                body = bytearray()
                while True:
                    k = int(self.rfile.readline().split(b';')[0].strip() or b'0', 16)
                    if not k:
                        while self.rfile.readline().strip():
                            pass
                        break
                    body += self.rfile.read(k)
                    self.rfile.readline()
                body = bytes(body)
            else:
                if n > GRENZE:
                    self.send_error(413)
                    self.close_connection = True
                    return
                body = self.rfile.read(n) if n else b''
            scope = dict(type='http', asgi=dict(version='3.0'), http_version='1.1', method=self.command, scheme='http', path=unquote(weg), raw_path=weg.encode('latin-1', 'replace'), query_string=frage.encode('latin-1', 'replace'), root_path='',
                         headers=[(k.lower().encode('latin-1', 'replace'), v.encode('latin-1', 'replace')) for k, v in self.headers.items()], client=self.client_address[:2], server=self.server.server_address[:2])
            st = dict(an=False, stueck=False, zu=False)

            async def receive():
                nonlocal body
                b, body = body, b''
                return dict(type='http.request', body=b, more_body=False)

            async def send(m):
                if m['type'] == 'http.response.start':
                    st['an'] = True
                    self.send_response(m['status'])
                    namen = set()
                    for k, v in m['headers']:
                        namen.add(k.decode('latin-1').lower())
                        self.send_header(k.decode('latin-1'), v.decode('latin-1'))
                    st['stueck'] = 'content-length' not in namen and m['status'] not in (204, 304)
                    if st['stueck']:
                        self.send_header('Transfer-Encoding', 'chunked')
                    self.end_headers()
                elif m['type'] == 'http.response.body' and not st['zu']:
                    b = m.get('body') or b''
                    if self.command != 'HEAD':
                        if st['stueck']:
                            if b:
                                self.wfile.write(b'%x\r\n' % len(b) + b + b'\r\n')
                                self.wfile.flush()
                            if not m.get('more_body'):
                                self.wfile.write(b'0\r\n\r\n')
                        elif b:
                            self.wfile.write(b)
                    if not m.get('more_body'):
                        st['zu'] = True
            try:
                asyncio.run(app(scope, receive, send))
            except (BrokenPipeError, ConnectionResetError, TimeoutError):          # (the client has left the page)
                self.close_connection = True
            except Exception:
                traceback.print_exc()
                if not st['an']:
                    self.send_error(500)
                self.close_connection = True

        do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _lauf

        def log_message(self, *a):
            pass
    return H


class _Server(ThreadingHTTPServer):
    daemon_threads, allow_reuse_address, request_queue_size = True, True, 128

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            super().handle_error(request, client_address)


def run(app, host='127.0.0.1', port=8000, log_level='info', **k):
    s = _Server((host, port), _handler(app))
    try:
        s.serve_forever()
    finally:
        s.server_close()

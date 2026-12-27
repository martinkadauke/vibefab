"""vibeFab: a short mark of the programs that reckon something. What lies there is only as good as the program it was made with, so every result carries this mark. It speaks of what the programs do, not of how they are
written: a comment put differently must not send hours of work to the compute server again"""
import hashlib
import io
import json
import time
import tokenize

import werkstatt_ablage as ABLAGE

_da, _gleich = {}, dict(t=0.0, d={})


def inhalt(f):
    b = f.read_bytes()
    if f.suffix != '.py':
        return b.replace(b'\r\n', b'\n')
    out, neu, weg, l = [], True, False, [t for t in tokenize.tokenize(io.BytesIO(b).readline) if t.type not in (tokenize.COMMENT, tokenize.NL, tokenize.ENCODING)]
    for t, danach in zip(l, [*l[1:], None]):
        text = t.type == tokenize.STRING and neu and danach and danach.type == tokenize.NEWLINE          # (a line that is nothing but a text explains something)
        if not text and not (t.type == tokenize.NEWLINE and weg):
            out.append(tokenize.tok_name[t.type] + ('' if t.type in (tokenize.INDENT, tokenize.DEDENT, tokenize.NEWLINE) else ' ' + t.string))
        weg = text
        neu = t.type in (tokenize.NEWLINE, tokenize.INDENT, tokenize.DEDENT)
    return '\n'.join(out).encode()


def zeichen(dateien, davor=''):
    """read again when one of the files has changed. werkstatt/zeichen.json {new mark: older mark}: programs of which somebody has made sure that they reckon the same"""
    h = hashlib.sha256(davor.encode())
    for f in dateien:
        try:
            s = f.stat()
            k = (str(f), s.st_mtime_ns, s.st_size)
            if _da.get(k[0], (0,))[0] != k:
                _da[k[0]] = (k, hashlib.sha256(inhalt(f)).digest())
            h.update(_da[k[0]][1])
        except (OSError, tokenize.TokenError, SyntaxError):
            h.update(b'?')
    if time.time() - _gleich['t'] > 60:
        try:
            _gleich.update(t=time.time(), d=json.loads(ABLAGE.werkstatt('zeichen.json').read_text(encoding='utf-8')))
        except (OSError, ValueError):
            _gleich.update(t=time.time(), d={})
    z = h.hexdigest()[:12]
    return _gleich['d'].get(z, z)

"""Speech to text on the owner's local AI server (a whisper-server), not on this server.

VIBE_STT_URL (a setting of the AI server, never a literal here) is the whisper-server's address; it answers GET /health and
POST /v1/audio/transcriptions (multipart file, language, response_format json | verbose_json). gesund() asks the service itself:
the uptime monitor only receives the services' own pushes (no address, a delayed second-hand state), so it cannot say whether
the service answers right now. When it does not answer, the caller falls back to the local whisper.cpp once and says so (warnung),
so a recording is never lost."""
import json
import os
import time
import urllib.error
import urllib.request
import uuid

import werkstatt_einrichtung as E

WARNUNG = 'Die Spracherkennung antwortet nicht, diesmal hat der Server selbst gerechnet.'
_stand = {'zeit': 0.0, 'ok': False}


def stt():
    """the whisper-server's address, '' for none"""
    return str(E.wert('diktat', 'adresse') or '').rstrip('/')


def gesund(frisch=False):
    """is the Mac's whisper-server up? (asked at most every 30 s)"""
    if not stt():
        return False
    if not frisch and time.time() - _stand['zeit'] < 30:
        return _stand['ok']
    try:
        with urllib.request.urlopen(stt() + '/health', timeout=3) as r:
            ok = r.status == 200 and json.loads(r.read() or b'{}').get('status') == 'ok'
    except (urllib.error.URLError, OSError, ValueError):
        ok = False
    _stand.update(zeit=time.time(), ok=ok)
    return ok


def heil(text):
    """the service breaks a long text into lines wherever it is full, in the middle of a word too ("aush\nalten"): a new word begins with a space of its own, a line that has none goes on with the last one"""
    return ' '.join(str(text or '').replace('\r', '').replace('\n', '').split())


def transkribieren(wav, sprache='', zeiten=False, timeout=600):
    """a 16 kHz WAV file -> text (zeiten: the segments with start/end seconds, verbose_json)"""
    rand = uuid.uuid4().hex
    felder = [('language', sprache or E.sprache()), ('response_format', 'verbose_json' if zeiten else 'json')]
    teile = b''.join(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n' % (rand, k, v)).encode() for k, v in felder)
    with open(wav, 'rb') as f:
        teile += ('--%s\r\nContent-Disposition: form-data; name="file"; filename="aufnahme.wav"\r\nContent-Type: audio/wav\r\n\r\n' % rand).encode()
        teile += f.read() + ('\r\n--%s--\r\n' % rand).encode()
    req = urllib.request.Request(stt() + '/v1/audio/transcriptions', data=teile, method='POST',
                                 headers={'Content-Type': 'multipart/form-data; boundary=' + rand})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read().decode('utf-8', 'replace') or '{}')
    if zeiten:
        out = []
        for s in d.get('segments') or []:
            t = str(s.get('text') or '').replace('\n', '')
            if out and t.strip() and not t.startswith(' '):          # (the rest of a word: it belongs to the piece before)
                kopf, _, rest = t.partition(' ')
                out[-1]['text'] += kopf
                t = rest
            if t.strip():
                out.append(dict(start=float(s.get('start') or 0), end=float(s.get('end') or 0), text=t.strip()))
        return out, d.get('language')
    return heil(d.get('text'))

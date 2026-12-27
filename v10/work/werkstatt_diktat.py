"""vibeFab: speaking instead of typing, in German, with the words appearing while the user still speaks.

There used to be two ways: the chat used the browser's own recognition, in the phone's language (often English); every other microphone recorded first, sent the whole recording and got its words from a separate server, torn where that one breaks a
line. Now there is one way for all: the page sends the sound while the user speaks, and a small model on this server (diktat_lauf.py) writes it down in a tenth of a second.

  stueck(id, pcm, ende)   the next bit of one dictation (16 kHz, mono, 16 bit) -> {text: everything so far, ende}. {aus: true}: there is no model here, the page sends its recording to ganz() at the end
  ganz(wav)               a whole recording -> its text; None: no model here
  bessern(text)           words of the workshop that are heard wrongly, put right

What is spoken falls into pieces at its pauses. A piece that is over is written down once and stays; only the one that is still going on is heard again and again, so the words do not jump about and a long speech costs no more than a
short one. The model stays in memory for half an hour after the last word."""
import array
import json
import os
import re
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

ORT = Path(os.environ.get('VIBE_STT_ORT', '/modelle/stt'))
RATE, RUHT = 32000, 1800          # (bytes a second; s until the model is put away)
PAUSE, KURZ, LANG = .75, 3.0, 18.0          # (s) of silence that end a piece, once it is so long; and how long a piece may get without any
# what every workshop says; the user's own names come from the projects and the stock
WOERTER = ('PETG', 'PLA', 'TPU', 'ASA', 'Gridfinity', 'Fase', 'Fräse', 'Fräser', 'slicen', 'Opferplatte', 'Carvera', 'Stichel', 'Senkung', 'Bohrung', 'vibeFab')
FALSCH = [(re.compile(a, re.I), b) for a, b in (
    (r'\bK(?:a|ar)r?[wv]era\b', 'Carvera'), (r'\bP[- ]?E[- ]?T[- ]?G\b', 'PETG'), (r'\bP[- ]L[- ]A\b', 'PLA'), (r'\bT[- ]P[- ]U\b', 'TPU'), (r'\b(?:v|w)[iy](?:be|pe|b|p|ef)[- ]?f[aäe](?:c?k|b|p)(?:fen|pe?n)?\b', 'vibeFab'),
    (r'\bVibeck\b|\bWebfab\b|\bWeibfab\b', 'vibeFab'), (r'\bPhase(n?)\b', r'Fase\1'), (r'\bGrid[- ]?(?:finit\w*|feneti)', 'Gridfinity'), (r'\bMass?arando?[bp]a\b', 'Massaranduba'), (r'\bmatschwarz', 'matt schwarz'),
    (r'\bneu(?:es|e)? (?:slei(?:ß|ss)en|slizen|lesen) mit\b', 'neu slicen mit'), (r'\b(?:slei(?:ß|ss)en|slizen|sleisen)\b', 'slicen'), (r'(?:^|(?<=\s))(?:ähm?|öhm?|hmm+)[,.]?\s+', ''))]
_lock, _sitz = threading.Lock(), {}
PY = Path(os.environ.get('VIBE_STT_PY') or ORT / 'py')          # (the library: beside the model, or in the image)
MODELL = 'sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8'
HOLT = (('https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/%s.tar.bz2' % MODELL, '45894326b0394a80b928be7f80dad937e94275acd0ebbd8de356c95f4d539f9d'),
        ('https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin', '394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2'))
_hol = dict(laeuft=False, prozent=0, fehler='')


def bessern(text):
    for a, b in FALSCH:
        text = a.sub(b, text)
    text = re.sub(r'\s+([,.;:!?])', r'\1', ' '.join(text.split()))
    return text[:1].upper() + text[1:]


def woerter():
    """the user's own names: the projects, what is printed and milled with"""
    out = list(WOERTER)
    try:
        import projects as P
        with P.database() as db:
            out += [r[0] for r in db.execute('SELECT name FROM project WHERE archived IS NULL OR archived=0 ORDER BY created DESC LIMIT 60')]
    except Exception:          # (no projects, an older database: the list above does)
        pass
    w = [x for n in out for x in re.findall(r'[A-Za-zÄÖÜäöüß]{4,24}', str(n))] + ['PLA', 'TPU', 'ASA']
    return list(dict.fromkeys(w))[:120]


# ---------------------------------------------------------------- the models, fetched once when the owner switches speech on (settings)
def da():
    return (ORT / 'modell' / 'encoder.int8.onnx').is_file() and (PY / 'sherpa_onnx').is_dir()


def holstand():
    return dict(_hol, da=da(), kann=(PY / 'sherpa_onnx').is_dir() and os.access(next((p for p in (ORT, *ORT.parents) if p.exists()), ORT), os.W_OK))


def _lade(url, ziel, summe, ab, bis):
    import hashlib
    import urllib.request
    h, n = hashlib.sha256(), 0
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'vibeFab'}), timeout=60) as r, open(ziel, 'wb') as f:
        ganz = int(r.headers.get('Content-Length') or 1)
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
            h.update(b)
            n += len(b)
            _hol['prozent'] = round(ab + (bis - ab) * min(1, n / ganz))
    if h.hexdigest() != summe:
        raise OSError('Die Datei kam nicht richtig an. Versuch es noch einmal.')


def _holen():
    import shutil
    import tarfile
    ORT.mkdir(parents=True, exist_ok=True)
    whisper = os.environ.get('CAD_WHISPER_MODEL') or ''
    teil = ORT / 'teil'
    shutil.rmtree(teil, ignore_errors=True)
    teil.mkdir()
    try:
        if not da():
            _lade(HOLT[0][0], teil / 'm.tar.bz2', HOLT[0][1], 0, 45 if whisper else 90)
            with tarfile.open(teil / 'm.tar.bz2', 'r:bz2') as t:
                t.extractall(teil, filter='data')
            shutil.rmtree(teil / MODELL / 'test_wavs', ignore_errors=True)
            shutil.rmtree(ORT / 'modell', ignore_errors=True)
            (teil / MODELL).replace(ORT / 'modell')
        if whisper and not os.path.isfile(whisper):          # (what is said in a project's video, with the time of every word)
            _lade(HOLT[1][0], teil / 'w.bin', HOLT[1][1], 50, 99)
            (teil / 'w.bin').replace(whisper)
    finally:
        shutil.rmtree(teil, ignore_errors=True)


def holen():
    """in the background; holstand() says how far it is"""
    with _lock:
        if _hol['laeuft']:
            return
        _hol.update(laeuft=True, prozent=0, fehler='')

    def los():
        try:
            _holen()
        except Exception as e:
            _hol['fehler'] = str(e)[:160] or type(e).__name__
            print('diktat: %s: %s' % (type(e).__name__, str(e)[:200]), flush=True)
        finally:
            _hol['laeuft'] = False
    threading.Thread(target=los, name='sprache-holen', daemon=True).start()


# ---------------------------------------------------------------- the model's process
class Lauf:
    def __init__(self):
        self.sperre, self.p, self.zuletzt, self.worte, self.kaputt = threading.Lock(), None, 0, None, 0

    def da(self):
        return (ORT / 'modell' / 'encoder.int8.onnx').is_file() and (PY / 'sherpa_onnx').is_dir() and time.time() - self.kaputt > 120

    def _start(self):
        if self.p and self.p.poll() is None:
            return
        self.p = subprocess.Popen([sys.executable, '-B', str(Path(__file__).with_name('diktat_lauf.py')), str(ORT), str(PY)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)
        self.worte = woerter()
        self._neu = True
        threading.Thread(target=self._raeum, args=(self.p,), name='diktat-raeumt', daemon=True).start()

    def _raeum(self, p):
        while p.poll() is None:
            time.sleep(60)
            with self.sperre:
                if time.time() - self.zuletzt > RUHT and p.poll() is None:
                    p.stdin.close()
                    try:
                        p.wait(10)
                    except subprocess.TimeoutExpired:
                        p.kill()

    def hoere(self, pcm):
        """-> the words in it"""
        with self.sperre:
            self.zuletzt = time.time()
            try:
                self._start()
                kopf = dict(n=len(pcm))
                if self._neu:
                    kopf['woerter'], self._neu = self.worte, False
                self.p.stdin.write((json.dumps(kopf, ensure_ascii=False) + '\n').encode() + bytes(pcm))
                self.p.stdin.flush()
                z = self.p.stdout.readline()
                d = json.loads(z)
            except (OSError, ValueError) as e:
                self.kaputt = time.time()
                if self.p:
                    self.p.kill()
                raise RuntimeError('Die Spracherkennung antwortet nicht.') from e
            self.zuletzt = time.time()
            if d.get('fehler'):
                raise RuntimeError(d['fehler'])
            return d['text']


LAUF = Lauf()


# ---------------------------------------------------------------- loud and quiet
def pegel(pcm):
    """how loud each 30 ms are"""
    a, n, out = array.array('h', bytes(pcm[:len(pcm) // 2 * 2])), 480, []
    for i in range(0, len(a) - n + 1, n):
        s = a[i:i + n:4]          # (every fourth is enough for that)
        out.append((sum(x * x for x in s) / len(s)) ** .5)
    return out


def _grenze(p):
    """above this somebody speaks: well over what the room sounds like"""
    s = sorted(p)
    return max(120.0, 2.6 * s[len(s) // 10]) if s else 120.0


# ---------------------------------------------------------------- one dictation
def _wie(d):
    return bessern(' '.join(x for x in (*d['fest'], d['offen']) if x))


def stueck(sid, pcm, ende=False):
    if not re.fullmatch(r'[a-z0-9]{8,40}', str(sid or '')):
        raise ValueError('Die Aufnahme hat keine Kennung.')
    if not LAUF.da():
        return dict(aus=True)
    with _lock:
        for k in [k for k, d in _sitz.items() if time.time() - d['t'] > 300]:
            del _sitz[k]
        d = _sitz.setdefault(sid, dict(pcm=bytearray(), fest=[], offen='', bis=0, laut=None, t=0, dran=threading.Lock()))
        d['t'] = time.time()
        d['pcm'] += pcm[:len(pcm) // 2 * 2]
        if len(d['pcm']) > 40 * 60 * RATE:
            raise ValueError('Das ist zu lang.')
    if not d['dran'].acquire(blocking=ende):          # (the bit before is still being heard: these words come with the next one)
        return dict(text=_wie(d))
    try:
        neu = len(d['pcm']) - d['bis']
        if ende or neu >= .3 * RATE:
            _hoere(d, ende)
        return dict(text=_wie(d), ende=ende)
    except RuntimeError as e:
        print('diktat: %s' % e, flush=True)
        return dict(aus=True)
    finally:
        d['dran'].release()
        if ende:
            with _lock:
                _sitz.pop(sid, None)


def _hoere(d, ende):
    while True:
        bis = len(d['pcm'])
        teil = bytes(d['pcm'][:bis])
        p = pegel(teil)
        g = _grenze(p)
        laut = [i for i, x in enumerate(p) if x > g]
        if not laut:          # (nothing said yet: only the last moment is kept, a word may be beginning in it)
            weg = max(0, bis - int(.5 * RATE)) // 2 * 2
            del d['pcm'][:weg]
            d['bis'], d['offen'] = len(d['pcm']), ''
            return
        lang, still = len(teil) / RATE, (len(p) - 1 - laut[-1]) * .03
        schnitt = None
        if lang > LANG:          # (speakers do not stop for breath: cut where it is quietest)
            ab = int(LANG / .03 * .5)
            m = [sum(p[i - 3:i + 4]) for i in range(ab, min(len(p) - 7, int(LANG / .03)))]
            schnitt = (ab + m.index(min(m))) * 960
        elif still >= PAUSE and lang - still > KURZ:
            schnitt = min(bis, (laut[-1] + 8) * 960)
        text = LAUF.hoere(teil[:schnitt] if schnitt else teil)
        if not schnitt:
            d['bis'], d['offen'] = bis, text
            return
        if text:
            d['fest'].append(text)
        del d['pcm'][:schnitt]
        d['bis'], d['offen'] = 0, ''
        if not (ende or len(d['pcm']) > .3 * RATE and lang > LANG):
            d['bis'] = len(d['pcm'])
            return


def ganz(wav):
    """a recording as a whole (16 kHz mono WAV), the same way as if it were spoken now"""
    if not LAUF.da():
        return None
    with wave.open(str(wav)) as w:
        if (w.getframerate(), w.getnchannels(), w.getsampwidth()) != (16000, 1, 2):
            raise ValueError('16 kHz mono')
        roh = w.readframes(w.getnframes())
    d = dict(pcm=bytearray(), fest=[], offen='', bis=0)
    try:
        for i in range(0, len(roh), 20 * RATE):
            d['pcm'] += roh[i:i + 20 * RATE]
            _hoere(d, False)
            if d['offen'] and i + 20 * RATE < len(roh):
                d['offen'] = ''          # (it is heard again with what follows)
        _hoere(d, True)
        return _wie(d)
    except RuntimeError as e:
        print('diktat: %s' % e, flush=True)
        return None


def bereit():
    """somebody has a finger on the microphone: the model is loaded while the speaker draws breath"""
    if LAUF.da():
        threading.Thread(target=lambda: _leise(lambda: LAUF.hoere(b'')), name='diktat-weckt', daemon=True).start()
    return LAUF.da()


def _leise(f):
    try:
        f()
    except RuntimeError as e:
        print('diktat: %s' % e, flush=True)


def live(h):
    """the page's side: POST …/diktat/live?id=<of this dictation>[&ende=1], the body is sound"""
    q = parse_qs(urlsplit(h.path).query)
    n = int(h.headers.get('Content-Length') or 0)
    if not 0 <= n <= 4 << 20:
        h.close_connection = True
        raise ValueError('Das Stück Aufnahme ist zu groß.')
    pcm = h.rfile.read(n) if n else b''
    if not pcm and not q.get('ende'):          # (the first call comes the moment the microphone is touched)
        return dict(text='') if bereit() else dict(aus=True)
    return stueck((q.get('id') or [''])[0], pcm, bool(q.get('ende')))

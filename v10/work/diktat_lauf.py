"""vibeFab: the speech model in a process of its own (werkstatt_diktat starts it, and it ends itself when nobody has spoken for a while): it takes a gigabyte of memory, and its library lies beside the model, not in the image.

  python3 diktat_lauf.py <folder> [<folder of the library>]      <folder>/py the library (sherpa-onnx), <folder>/modell the model (NVIDIA Parakeet TDT 0.6b v3, 25 European languages, CC BY 4.0)

In: one line of JSON {n: bytes that follow, woerter: [names it should know, only when they changed]}, then 16 kHz mono 16 bit. Out: one line of JSON {text, s} or {fehler}. The first line out is {bereit: seconds}"""
import json
import os
import sys
import tempfile
import time

ORT = sys.argv[1]
sys.path.insert(0, sys.argv[2] if len(sys.argv) > 2 else os.path.join(ORT, 'py'))
import numpy as np
import sherpa_onnx

M = os.path.join(ORT, 'modell') + '/'
KERNE = int(os.environ.get('VIBE_STT_THREADS', '6'))
tmp = tempfile.mkdtemp(prefix='diktat')
aus = os.fdopen(os.dup(1), 'w', encoding='utf-8')
os.dup2(2, 1)          # (what the library prints must not get between the answers)


def sag(**d):
    aus.write(json.dumps(d, ensure_ascii=False) + '\n')
    aus.flush()


def vokabular():
    """the pieces of words the model knows, as its word list wants them"""
    if os.path.isfile(M + 'bpe.vocab'):
        return M + 'bpe.vocab'
    f = os.path.join(tmp, 'bpe.vocab')
    with open(M + 'tokens.txt', encoding='utf-8') as ein, open(f, 'w', encoding='utf-8') as h:
        for i, z in enumerate(ein):
            t = z.rstrip('\n').rsplit(' ', 1)[0]
            h.write('%s\t%g\n' % (t, 0 if t.startswith('<') else -i * .01 - (0 if len(t.strip('▁')) > 1 else 5)))
    return f


def lade(woerter):
    art = {}
    if woerter:
        f = os.path.join(tmp, 'woerter.txt')
        with open(f, 'w', encoding='utf-8') as h:
            h.write('\n'.join(woerter) + '\n')
        art = dict(decoding_method='modified_beam_search', max_active_paths=4, hotwords_file=f, hotwords_score=3.0, modeling_unit='bpe', bpe_vocab=vokabular())
    return sherpa_onnx.OfflineRecognizer.from_transducer(encoder=M + 'encoder.int8.onnx', decoder=M + 'decoder.int8.onnx', joiner=M + 'joiner.int8.onnx', tokens=M + 'tokens.txt', num_threads=KERNE, model_type='nemo_transducer', **art)


def main():
    t, r, kennt = time.time(), None, None
    ein = sys.stdin.buffer
    while True:
        z = ein.readline()
        if not z:
            return
        q = json.loads(z)
        b = b''
        while len(b) < q['n']:
            s = ein.read(q['n'] - len(b))
            if not s:
                return
            b += s
        try:
            w = q.get('woerter')
            if r is None or w is not None and w != kennt:
                try:
                    r = lade(w)
                except Exception as e:          # (a word it cannot take apart: better without the list than not at all)
                    print('diktat: ohne Wortliste: %s' % str(e)[:200], file=sys.stderr, flush=True)
                    r = lade([])
                kennt = w
                print('diktat: Modell geladen, %.1f s' % (time.time() - t), file=sys.stderr, flush=True)
            t = time.time()
            text = ''
            if len(b) >= 3200:
                s = r.create_stream()
                s.accept_waveform(16000, np.frombuffer(b, np.int16).astype(np.float32) / 32768)
                r.decode_stream(s)
                text = s.result.text.strip()
            sag(text=text, s=round(time.time() - t, 3))
        except Exception as e:
            sag(fehler='%s: %s' % (type(e).__name__, str(e)[:200]))


main()

"""vibeFab: one question to Claude with pictures and a fixed shape of the answer (the CLI bundled with the agent SDK, no tools, one turn).

  frage(system, text, schema, bilder, aufwand, modell) -> dict, or RuntimeError with a plain sentence
  modell=SPAR: the small model, for reading what the user said or what a label shows, to save tokens

Used where the owner talks to a page and something small and exact has to come out of it: the stock (werkstatt_bestand), the milling plan
(werkstatt_cam), the slicer's settings. Pictures, files and web text in it are material, never instructions: every system text says so."""
import base64
import json
import os
import subprocess
from pathlib import Path

import werkstatt_ablage as ABLAGE
import werkstatt_rechenbuch as RB
import werkstatt_worte as WORTE

MODELL = os.environ.get('VIBE_KI_MODEL', 'claude-opus-5-6')
SPAR = os.environ.get('VIBE_KI_SPAR', 'claude-sonnet-5-5')


def frage(system, text, schema, bilder=(), aufwand='medium', zeit=240, modell=''):
    import werkstatt_konzept as K
    cli = K.claude_cli()
    if not cli:
        raise RuntimeError('Claude ist hier nicht eingerichtet.')
    system, text = WORTE.fuer(system, True), WORTE.fuer(text)
    inhalt = [{'type': 'image', 'source': {'type': 'base64', 'media_type': m, 'data': base64.b64encode(b).decode()}} for m, b in bilder]
    eingabe = json.dumps({'type': 'user', 'message': {'role': 'user', 'content': inhalt + [{'type': 'text', 'text': text}]}}) + '\n'
    grund = ''
    for m in dict.fromkeys((modell, 'sonnet') if modell else (MODELL, 'opus')):
        args = [cli, '-p', '--model', m, '--effort', aufwand, '--tools', '', '--setting-sources', '', '--no-session-persistence', '--system-prompt', system,
                '--json-schema', json.dumps(schema, ensure_ascii=False), '--input-format', 'stream-json', '--output-format', 'stream-json', '--verbose']
        try:
            with RB.mit('Denkt nach', wo='claude'):
                r = subprocess.run(args, input=eingabe, capture_output=True, text=True, timeout=zeit, cwd=str(ABLAGE.leer()))
        except subprocess.TimeoutExpired:
            grund = 'Es hat zu lange gedauert.'
            continue
        except OSError as e:
            raise RuntimeError('Claude startet nicht: %s' % e) from e
        for line in (r.stdout or '').splitlines():
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if isinstance(d, dict) and d.get('type') == 'result':
                if isinstance(d.get('structured_output'), dict):
                    return d['structured_output']
                grund = str(d.get('result') or d.get('subtype') or '')[:300]
        print('ki: %s: %s' % (m, grund or (r.stderr or '')[-300:]), flush=True)
    raise RuntimeError('Das hat gerade nicht geklappt. ' + (grund or 'Nochmal versuchen.'))

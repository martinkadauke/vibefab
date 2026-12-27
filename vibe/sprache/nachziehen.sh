#!/bin/bash
# If a new text has no English version, Claude translates it (in the container, using its access) and it is added to the dictionary:  vibe/sprache/nachziehen.sh
. "$(dirname "$0")/../server.sh"; cd "$REPO" || exit 9; N="node --expose-internals --no-warnings vibe/sprache/bauen.mjs"
$N > /dev/null && { $N; exit 0; }
T=$(mktemp -d); W=$T; command -v cygpath > /dev/null && W=$(cygpath -m "$T"); $N --offen "$W/texte.json"
tar cf - -C "$T" texte.json -C "$REPO/vibe/sprache" uebersetzen.py | fern "docker exec -i $C sh -c 'rm -rf /tmp/en-neu; mkdir -p /tmp/en-neu; tar xf - -C /tmp/en-neu; [ -r /geheim/claude_code_oauth_token ] && export CLAUDE_CODE_OAUTH_TOKEN=\$(tr -d \"\\r\\n\" < /geheim/claude_code_oauth_token); python3 -B /tmp/en-neu/uebersetzen.py /tmp/en-neu >&2; cat /tmp/en-neu/en.json; rm -rf /tmp/en-neu'" > "$T/en.json"
$N --hinein "$W/en.json"; r=$?; rm -rf "$T"; exit $r

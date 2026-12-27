#!/bin/sh
# Entry point of the container. It starts as root for one moment: to make the folders, to give them to the user the files shall belong to (PUID, PGID), and to start the sealed box (v10/work/kiste_start.py) as a user of
# its own. Then it gives its rights away and starts vibeFab. VIBE_ROLLE=rechner: no vibeFab, only a computer that calculates for another one (v10/work/rechner_dienst.py).
set -e
umask "${UMASK:-002}"
: "${VIBE_GEHEIM:=/geheim}" "${VIBE_NAS:=/mnt/documents}" "${VIBE_PORT:=8765}"; export VIBE_GEHEIM VIBE_NAS VIBE_PORT
B=/usr/local/lib/vibefab; [ -f $B/kiste_start.py ] || B=/app/v10/work          # (what runs as root lies where vibeFab itself cannot write)

if [ "$(id -u)" = 0 ]; then
  : "${PUID:=1000}" "${PGID:=1000}" "${KISTE_UID:=64999}" "${KISTE_GID:=64999}"
  mkdir -p /data/werk /data/heim /data/kiste /data/kelvin /data/fraesdienst /data/modelle "$VIBE_NAS"
  # (only when the owner is another one than last time: with many projects this takes a while)
  [ "$(cat /data/.owner 2>/dev/null)" = "$PUID:$PGID" ] || { find /data -path /data/kiste -prune -o -exec chown -h "$PUID:$PGID" {} +; echo "$PUID:$PGID" > /data/.owner; }
  [ "$(stat -c %u /app)" = "$PUID" ] || chown -R "$PUID:$PGID" /app
  # The box is another user. It may walk through /data to its own three folders and to Kelvin, and see nothing else there; the way to the shared folder is closed to it
  chmod 711 /data
  for x in /data/* /data/.[!.]*; do case "$x" in /data/kiste|/data/kelvin|/data/modelle|/data/.owner) ;; *) [ ! -e "$x" ] || chmod o-rwx "$x" ;; esac; done
  chmod 755 /data/kelvin /data/modelle; chown "$PUID:$KISTE_GID" /data/kiste; chmod 750 /data/kiste
  chown "root:$PGID" /mnt; chmod 750 /mnt
  [ -d /geheim ] && chmod 700 /geheim 2>/dev/null || true
  if [ "${VIBE_ROLLE:-}" != rechner ]; then python3 -B $B/kiste_start.py /data/kiste "$KISTE_UID" "$KISTE_GID" "$PUID" & fi
  exec setpriv --reuid "$PUID" --regid "$PGID" --groups "$KISTE_GID" --no-new-privs -- sh "$0" "$@"
fi

export TMPDIR=/tmp/vibefab; mkdir -p -m 700 "$TMPDIR"          # (/tmp itself is open to the box as well)
mkdir -p "$HOME" "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$BOARD_WORK_DATA"
if [ "${VIBE_ROLLE:-}" = rechner ]; then exec python3 -B /app/v10/work/rechner_dienst.py --port "${RECHNER_PORT:-8095}"; fi

# Keys that lie beside the container as files (/geheim/<name>, read only) go into the environment here, so they stand neither in "docker inspect" nor in a compose file. Without them everything is entered on the settings page
lies() { [ -r "$VIBE_GEHEIM/$1" ] && tr -d '\r\n' < "$VIBE_GEHEIM/$1" || true; }
[ -n "${ANTHROPIC_API_KEY:-}" ] || { k=$(lies anthropic_api_key); [ -z "$k" ] || export ANTHROPIC_API_KEY="$k"; }
[ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ] || { k=$(lies claude_code_oauth_token); [ -z "$k" ] || export CLAUDE_CODE_OAUTH_TOKEN="$k"; }
[ -n "${RK_TOKEN:-}" ] || { k=$(lies rk_token); [ -z "$k" ] || export RK_TOKEN="$k"; }
unset k

echo "vibeFab: http://<this computer>:$VIBE_PORT/"
exec python3 /app/v10/work/serve.py --port "$VIBE_PORT" --no-browser

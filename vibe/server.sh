# Where does vibeFab run? In a container on this computer, or on a server: one line in ~/.vibefab/server, e.g. root@my-server (or VIBE_SERVER; VIBE_SERVER=local: this computer). The container's name: ~/.vibefab/container (or VIBE_CONTAINER), else vibefab.
# For the helpers in vibe/test and vibe/sprache:   . "$(dirname "$0")/../server.sh"   gives $N (the container), $C (for "docker exec $C …": in it, as the user vibeFab runs as, never as root), $IP, $REPO and fern <command> (runs it where docker is)
H=${VIBE_SERVER:-$(tr -d '\r\n' < ~/.vibefab/server 2>/dev/null)}; [ "$H" = local ] && H=; N=${VIBE_CONTAINER:-$(tr -d '\r\n' < ~/.vibefab/container 2>/dev/null)}; N=${N:-vibefab}
IP=${H#*@}; IP=${IP:-127.0.0.1}; REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
fern() { if [ -n "$H" ]; then ssh -o BatchMode=yes "$H" "$@"; else MSYS_NO_PATHCONV=1 sh -c "$*"; fi; }
C="-u $(fern "docker exec $N stat -c %u:%g /data/werk" 2>/dev/null || echo 1000:1000) $N"

#!/bin/bash
# vibeFab with nothing set up, as if just installed: no data, no keys, no compute server, no devices. Runs in the container next to the real one, on its own port 8798:  vibe/test/frisch.sh [stop]
# The search may listen on the network; nothing reaches machines (the milling service starts only with /data/werk and its real port).
. "$(dirname "$0")/../server.sh"; cd "$REPO" || exit 9
fern "docker exec $C sh -c \"pkill -f '[s]erve.py --port 8798'; pkill -f 'tmp/fr/v10/work/[f]raesdienst.py'; sleep 1; rm -rf /tmp/fr\""; [ "$1" = stop ] && exit 0
tar cf - -C v10 work page vm | fern "docker exec -i $C sh -c 'P=/tmp/fr; mkdir -p \$P/v10 \$P/daten \$P/nas \$P/heim \$P/geheim \$P/tmp; tar xf - -C \$P/v10; for x in /app/v10/*; do [ -e \$P/v10/\$(basename \$x) ] || ln -s \$x \$P/v10/; done; ln -s /app/manufacturing /app/docs /app/suppliers \$P/ 2>/dev/null; true'"
fern "docker exec -d $C sh -c 'cd /tmp/fr; exec env -i PATH=/usr/local/bin:/usr/bin:/bin TZ=Europe/Berlin LANG=C.UTF-8 HOME=/tmp/fr/heim TMPDIR=/tmp/fr/tmp VIBE_SERVER_MODE=1 VIBE_GEHEIM=/tmp/fr/geheim VIBE_NAS=/tmp/fr/nas VIBE_NAS_ANLEGEN=1 BOARD_WORK_DATA=/tmp/fr/daten BOARD_CONFIG=/tmp/fr/daten/config.env VIBEMILL_OHNE_FRAESE=1 FRAESDIENST_PORT=8097 BLENDER=${BLENDER-/nirgends} \
  BOARD_CAD_PYTHON=/opt/boardcad/bin/python BOARD_GENERATOR_PYTHON=/opt/agent/bin/python BOARD_CHROME=/usr/bin/chromium VIBE_HEIMNETZE=127.0.0.0/8,192.168.0.0/16 python3 -B /tmp/fr/v10/work/serve.py --port 8798 --no-browser > /tmp/fr/log.txt 2>&1'"
for i in $(seq 1 20); do sleep 1; r=$(fern "docker exec $C curl -s -o /dev/null -w %{http_code} http://127.0.0.1:8798/werkstatt"); [ "$r" = 200 ] && break; done; echo "Frisch: $r"; fern "docker exec $C tail -${ZEILEN:-25} /tmp/fr/log.txt"

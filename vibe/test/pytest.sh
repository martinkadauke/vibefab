#!/bin/bash
# One test out of vibe/test/werkstatt, in the container, with the code from here and with data of its own that starts empty:   vibe/test/pytest.sh test_x.py          CAD=1: the Python with CadQuery · MEHR="A=1 B=2": more of the environment · CAUTION: nothing here may reach a real machine
. "$(dirname "$0")/../server.sh"; cd "$REPO" || exit 9
PY=python3; [ -n "$CAD" ] && PY=/opt/boardcad/bin/python
tar cf - -C v10 work page vm -C ../vibe/test los.py -C werkstatt $(ls vibe/test/werkstatt | grep 'py$') -C ../../.. docs | fern "docker exec -i $C sh -c 'P=/tmp/pt_$$; rm -rf \$P; mkdir -p \$P/v10 \$P/daten/projects \$P/daten/werkstatt \$P/nas \$P/heim \$P/geheim; tar xf - -C \$P/v10; mv \$P/v10/docs \$P/docs
for x in /app/v10/*; do [ -e \$P/v10/\$(basename \$x) ] || ln -s \$x \$P/v10/; done; ln -s /app/manufacturing /app/suppliers \$P/ 2>/dev/null; cd /tmp
env -i PATH=/usr/local/bin:/usr/bin:/bin TZ=Europe/Berlin LANG=C.UTF-8 HOME=\$P/heim TMPDIR=\$P VIBE_SERVER_MODE=1 VIBE_GEHEIM=\$P/geheim VIBE_NAS=\$P/nas VIBE_NAS_ANLEGEN=1 VIBE_STAMM=\$P/v10/vm VIBEMILL_CODE=\$P/v10/vm VIBE_WORK=\$P/v10/work BOARD_WORK_DATA=\$P/daten BOARD_CONFIG=\$P/daten/config.env FRAESDIENST_PORT=8096 \
  BOARD_CAD_PYTHON=/opt/boardcad/bin/python BOARD_GENERATOR_PYTHON=/opt/agent/bin/python BOARD_CHROME=/usr/bin/chromium BLENDER=\$BLENDER BAMBU_RESOURCES=\$BAMBU_RESOURCES $MEHR $PY \$P/v10/los.py init \$P/v10/$1; r=\$?; rm -rf \$P; exit \$r'"

#!/bin/bash
# All tests one after the other, a line each:   vibe/test/alle.sh [folder for what they print] [pattern]          The long ones (toolpaths, test_cam_*) only with a pattern: vibe/test/alle.sh /tmp/a test_cam_
D=${1:-/tmp/vibe-tests}; mkdir -p "$D"; W=$(dirname "$0"); rot=0
for f in $(ls "$W/werkstatt" | grep '^test_.*py$' | { [ -n "$2" ] && grep "$2" || grep -v 'test_cam_'; }); do
  timeout ${ZEIT:-400} bash "$W/pytest.sh" "$f" > "$D/$f.txt" 2>&1 || CAD=1 timeout ${ZEIT:-400} bash "$W/pytest.sh" "$f" > "$D/$f.txt" 2>&1; r=$?          # (some need the Python with the CAD kernel)
  if [ $r = 0 ]; then z=good; else z=RED; rot=$((rot+1)); fi; echo "$z $f $(tail -1 "$D/$f.txt" | cut -c1-120)"
done; echo "done, $rot red"; [ $rot = 0 ]

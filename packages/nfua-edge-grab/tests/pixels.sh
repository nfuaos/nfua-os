#!/bin/bash
# tests/pixels.sh [binary] [quick]: pixelmatrix.py on Chrome stable, Chrome Canary (throwaway profiles)
# and an xfwm4-framed Qt window, on a private Xvfb :100+ with xfwm4 + edge-grab. Pointer only.
cd "$(dirname "$(realpath "$0")")" || exit 1
TD=$PWD; BIN=$(realpath "${1:-../edge-grab}"); QUICK=$2
FRAME=${EDGE_GRAB_TEST_FRAME:-13}
W=$(mktemp -d); R=${NFUA_FRAMES_DIR:-$(dirname "$(dirname "$TD")")/nfua-frames}/tests
( source $R/env.sh "$W" >/dev/null || exit 1
  EDGE_GRAB_DEBUG=1 EDGE_GRAB_SCALE=2 "$BIN" 2> "$W/eg.log" & echo $! >> "$W/pids"
  run() { python3 "$TD/pixelmatrix.py" "$@" | tee -a "$W/out.txt"; }
  for k in chrome canary; do
    b=google-chrome; [ $k = canary ] && b=google-chrome-canary
    command -v $b >/dev/null || { echo "FAIL $b not installed" | tee -a "$W/out.txt"; continue; }
    $b --user-data-dir="$W/$k" --no-first-run --no-default-browser-check --password-store=basic --disable-gpu \
       --window-position=900,500 --window-size=1600,1000 about:blank > "$W/$k.log" 2>&1 & CP=$!; echo $CP >> "$W/pids"
    sleep 6; run $k $FRAME $QUICK; kill $CP; sleep 1
    for p in $(pgrep -x chrome); do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p; done
  done
  QT_QPA_PLATFORM=xcb python3 -c "
from PyQt6.QtWidgets import QApplication, QWidget
a = QApplication([]); w = QWidget(); w.setWindowTitle('Qt window'); w.resize(800, 500); w.show(); a.exec()" 2>/dev/null &
  echo $! >> "$W/pids"; sleep 2
  run qt $FRAME $QUICK
  $R/stop.sh "$W" )
P=$(awk '/ passed, /{p+=$1} END{print p+0}' "$W/out.txt"); F=$(awk '/ passed, /{f+=$3} END{print f+0}' "$W/out.txt")
grep -q "^FAIL .*not installed\|^FAIL no " "$W/out.txt" && F=$((F+1))
echo "$P passed, $F failed"
if [ "$F" = 0 ]; then python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
else echo "work folder kept: $W"; fi
[ "$F" = 0 ]

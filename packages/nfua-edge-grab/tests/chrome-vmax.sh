#!/bin/bash
# tests/chrome-vmax.sh [binary] [quick]: top-edge drag -> vertical maximize on real Chrome (stable +
# Canary, own throwaway profiles) and an xfwm4-framed control window, on a private Xvfb :100+ with
# xfwm4 (the real theme + settings via the frames repo's tests/env.sh) and edge-grab. Pointer only.
cd "$(dirname "$(realpath "$0")")" || exit 1
TD=$PWD; BIN=$(realpath "${1:-../edge-grab}"); QUICK=$2
W=$(mktemp -d); R=${NFUA_FRAMES_DIR:-$(dirname "$(dirname "$TD")")/nfua-frames}/tests
( source $R/env.sh "$W" >/dev/null || exit 1
  EDGE_GRAB_DEBUG=1 "$BIN" 2> "$W/eg.log" & echo $! >> "$W/pids"
  tot_p=0; tot_f=0
  run() { python3 "$TD/chromematrix.py" "$W/eg.log" "$@" | tee -a "$W/out.txt"; }
  for k in chrome canary; do
    b=google-chrome; [ $k = canary ] && b=google-chrome-canary
    command -v $b >/dev/null || { echo "FAIL $b not installed" | tee -a "$W/out.txt"; continue; }
    $b --user-data-dir="$W/$k" --no-first-run --no-default-browser-check --password-store=basic --disable-gpu \
       --window-position=600,400 --window-size=1800,1200 about:blank > "$W/$k.log" 2>&1 & CP=$!; echo $CP >> "$W/pids"
    sleep 6; run $k $QUICK; kill $CP; sleep 1
    for p in $(pgrep -x chrome); do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p; done
  done
  python3 $R/win.py "Plain window" 600 300 900 600 folder 2>/dev/null & echo $! >> "$W/pids"; sleep 1.5
  run xfwm4 $QUICK
  $R/stop.sh "$W" )
P=$(grep -c "^ok " "$W/out.txt"); F=$(grep -c "^FAIL" "$W/out.txt")
echo "$P passed, $F failed"
if [ "$F" = 0 ]; then python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
else echo "work folder kept: $W"; fi
[ "$F" = 0 ]

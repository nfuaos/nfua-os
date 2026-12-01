#!/bin/bash
# tests/resize.sh [workdir [theme]]: every edge and corner resizes, on the border and via edge-grab's zone.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
TMPW=; W=$1; [ -n "$W" ] || { W=$(mktemp -d); TMPW=1; }; mkdir -p "$W"; ROOT=$PWD
source tests/isolate.sh
python3 make_theme.py >/dev/null
source tests/env.sh "$W" "${2:-NFUA}" >/dev/null || exit 1
python3 "$ROOT/tests/win.py" "Resize me" 500 300 400 300 folder 2>/dev/null & echo $! >> "$W/pids"; sleep 1.5
echo "== without edge-grab, on xfwm4's own border"; python3 "$ROOT/tests/resize.py" 0 | tee "$W/out.txt"; a=${PIPESTATUS[0]}
EG=${EDGE_GRAB_DIR:-$(dirname "$ROOT")/nfua-edge-grab}
[ -d "$EG" ] || EG=$(dirname "$ROOT")/edge-grab
EGBIN=$EG/edge-grab
if [ ! -x "$EGBIN" ] && [ -f "$EG/edge-grab.c" ]; then
  EGBIN=$W/edge-grab
  cc -O2 -Wall -Wextra -o "$EGBIN" "$EG/edge-grab.c" -lX11 -lXi -lXrandr -lXfixes || exit 1
fi
EDGE_GRAB_DEBUG=1 "$EGBIN" 2>"$W/eg.log" & echo $! >> "$W/pids"; sleep 0.5
echo "== with edge-grab, 3 px outside the frame"; python3 "$ROOT/tests/resize.py" 3 | tee -a "$W/out.txt"; b=${PIPESTATUS[0]}
"$ROOT/tests/stop.sh" "$W"; rc=$((a + b))
if isolate_unchanged; then echo "ok   $ISO_LABEL" >> "$W/out.txt"; else echo "FAIL $ISO_LABEL" >> "$W/out.txt"; isolate_diff; fi
P=$(grep -c "^ok " "$W/out.txt"); F=$(grep -c "^FAIL" "$W/out.txt")
[ "$rc" = 0 ] || [ "$F" -gt 0 ] || F=1
echo "$P passed, $F failed"
if [ "$F" = 0 ] && [ -n "$TMPW" ]; then python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
else echo "work folder kept: $W"; fi
[ "$F" = 0 ]


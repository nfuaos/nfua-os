#!/bin/bash
# tests/edgegrab.sh [workdir [theme]]: needs edge-grab's tests/snaptest.sh (the edge-grab repo next to this one, or $EDGE_GRAB_DIR). Runs edge-grab's own snap test under this theme on a private display.
cd "$(dirname "$(realpath "$0")")/.." || exit 1
TMPW=; W=$1; [ -n "$W" ] || { W=$(mktemp -d); TMPW=1; }; mkdir -p "$W/work"; ROOT=$PWD
source tests/isolate.sh
python3 make_theme.py >/dev/null || exit 1
source tests/env.sh "$W" "${2:-NFUA}" >/dev/null || exit 1
EG=${EDGE_GRAB_DIR:-$(dirname "$ROOT")/nfua-edge-grab}
[ -d "$EG" ] || EG=$(dirname "$ROOT")/edge-grab
EGBIN=$EG/edge-grab
if [ ! -x "$EGBIN" ] && [ -f "$EG/edge-grab.c" ]; then
  EGBIN=$W/edge-grab
  cc -O2 -Wall -Wextra -o "$EGBIN" "$EG/edge-grab.c" -lX11 -lXi -lXrandr -lXfixes || exit 1
fi
cd "$W/work"; echo "== ${2:-NFUA} on $DISPLAY"
# edge-grab's test double-clicks "3 px below" a full-height window, i.e. on the last screen row,
# and its pointer wiggle ends one row higher: on a 2 px border that is still border, on this
# theme's 1 px border it is the client. Same test, wiggle ending on the last row instead.
sed 's|at $((fx + fw/2)) $((fy + fh + 3)); $X click --repeat 2|$X mousemove $((fx + fw/2)) $((fy + fh - 1)); $X mousemove_relative -- 0 -1; $X mousemove_relative 0 1; sleep 0.15; $X click --repeat 2|' \
    "$EG/tests/snaptest.sh" > snaptest-1px.sh
grep -q "mousemove_relative -- 0 -1; \$X mousemove_relative 0 1" snaptest-1px.sh || echo "note: snaptest.sh changed, patch not applied"
sed -i "s|^G=.*||; s|; G=\$(dirname \"\$0\")/../edge-grab|; G=$EGBIN|" snaptest-1px.sh
EDGE_GRAB_BORDER=${EDGE_GRAB_BORDER:-1} timeout 120 bash snaptest-1px.sh > "$W/raw.txt" 2>&1; rc=$?
grep -E "PASS|FAIL|fails" "$W/raw.txt" | sed "s/^PASS/ok   PASS/" | tee "$W/out.txt"
[ -f "$EG/tests/snaptest.sh" ] || echo "FAIL snaptest.sh missing" >> "$W/out.txt"
grep -q "^ok " "$W/out.txt" || rc=1
for p in $(pgrep -x mpv) $(pgrep -x edge-grab); do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ && kill $p; done
"$ROOT/tests/stop.sh" "$W"
if isolate_unchanged; then echo "ok   $ISO_LABEL" >> "$W/out.txt"; else echo "FAIL $ISO_LABEL" >> "$W/out.txt"; isolate_diff; fi
P=$(grep -c "^ok " "$W/out.txt"); F=$(grep -c "^FAIL" "$W/out.txt")
[ "$rc" = 0 ] || [ "$F" -gt 0 ] || F=1
echo "$P passed, $F failed"
if [ "$F" = 0 ] && [ -n "$TMPW" ]; then python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
else echo "work folder kept: $W"; fi
[ "$F" = 0 ]

#!/bin/bash
# tests/pressgrab.sh [workdir [binary]]: a zone press whose release never reaches the strip, and the cost of a
# top / bottom edge drag (2026-11-27, Wave B1). Private 4K Xvfb + xfwm4 + D-Bus with its own runtime folder
# (the frames repo's tests/env.sh), never :0. Stand-ins: tests/idleload.c (one normal client), tests/jiggle.c
# (XTest pointer motion, refuses displays below :100).
#   press lost    a press in the zone, then the strip is unmapped while the button is down (its implicit grab
#                 ends, so its ButtonRelease goes elsewhere), button up: the zones must follow the pointer
#                 again (strip shown at another edge), a click there does not resize, a drag still does.
#                 Before the fix the pending press stayed set and sample() returned early for good.
#   drag cost     1000 raw motion events at 1000 Hz (+1 / -1 px, never far enough for a hand-over) while the
#                 button is held in the top-edge zone, against the same motion with no button: wake-ups
#                 (voluntary context switches) of edge-grab. Before the fix every raw motion of an edge drag
#                 asked the server where the pointer is (one round trip each); now at most once per 8 ms.
#   vmax          the top edge dragged to the top of the work area still shows the preview and maximizes
#                 the window vertically (the throttled drag path).
# Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
export NFUA_SHELL_SCALE_DEFAULT=${NFUA_SHELL_SCALE_DEFAULT:-2}   # zones as at 200 % on the 4K test screen (no scale file here; Wave B2)
W=${1:-$(mktemp -d)}; mkdir -p "$W"; W=$(realpath "$W")
if [ -n "${2:-}" ]; then
    G=$(realpath "$2")
elif [ -x "$ROOT/edge-grab" ]; then
    G="$ROOT/edge-grab"
else
    cc -O2 -Wall -Wextra -o "$W/edge-grab" "$ROOT/edge-grab.c" -lX11 -lXi -lXrandr -lXfixes || { echo "FAIL edge-grab build"; echo "0 passed, 1 failed"; exit 1; }
    G="$W/edge-grab"
fi
cc -O2 -Wall -o "$W/idleload" "$ROOT/tests/idleload.c" -lX11 || { echo "FAIL idleload build"; echo "0 passed, 1 failed"; exit 1; }
cc -O2 -Wall -o "$W/jiggle" "$ROOT/tests/jiggle.c" -lX11 -lXtst || { echo "FAIL jiggle build"; echo "0 passed, 1 failed"; exit 1; }
source "$FR/env.sh" "$W" >/dev/null || { echo "FAIL test environment"; echo "0 passed, 1 failed"; exit 1; }
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
case "$XDG_RUNTIME_DIR" in "$W"/*) ;; *) echo "refusing: runtime folder $XDG_RUNTIME_DIR is not the test's"; exit 1;; esac
X=/usr/bin/xdotool; pass=0; fails=0; EG=; LP=
cleanup() {
    $X mouseup 1 2>/dev/null
    { echo quit >&7; } 2>/dev/null
    for p in $EG $LP; do kill $p 2>/dev/null; done
    for p in $(pgrep -u "$(id -u)" -x "edge-grab|idleload"); do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p; done
    "$FR/stop.sh" "$W"
}
trap cleanup EXIT
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
wakes() { awk '/^voluntary_ctxt_switches/{print $2}' /proc/$EG/status; }
sid() { xwininfo -name edge-grab 2>/dev/null | awk '/Window id:/{print $4}'; }
smap() { xwininfo -name edge-grab 2>/dev/null | awk '/Map State/{print $3}'; }
sx() { xwininfo -name edge-grab 2>/dev/null | awk '/Absolute upper-left X/{print $4}'; }
at() { $X mousemove $1 $2; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.3; }
fgeo() { xwininfo -id $F | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/Width/{w=$2}/Height/{h=$2}END{print x, y, w, h}'; }
preview_up() { for i in $(xwininfo -root -tree | awk '/"edge-grab-preview"/{print $1}'); do xwininfo -id $i | grep -q IsViewable && return 0; done; return 1; }

mkfifo "$W/load.in" "$W/load.out"
"$W/idleload" 0 < "$W/load.in" > "$W/load.out" 2>"$W/idleload.err" & LP=$!
exec 7>"$W/load.in" 8<"$W/load.out"
read -r -t 5 _ C _ <&8
[ -n "$C" ] || { echo "FAIL idleload did not start"; echo "0 passed, 1 failed"; exit 1; }
sleep 1
EDGE_GRAB_DEBUG=1 "$G" 2>"$W/eg.log" & EG=$!
sleep 1.5
F=$(xwininfo -id $C -tree | awk '/Parent window id/{print $4}')
read fx fy fw fh < <(fgeo)
ok "stand-in client framed by xfwm4 ($fx,$fy ${fw}x$fh)" '[ -n "$fw" ] && [ "$F" != "$(xwininfo -root | awk "/Window id/{print \$4}")" ]'

# ---- press lost: the strip goes away while the button is down
RX=$((fx + fw + 5)); MY=$((fy + fh / 2))
at $RX $MY
ok "pointer in the right-edge zone: strip shown" '[ "$(smap)" = IsViewable ]'
S=$(sid)
$X mousedown 1; sleep 0.3
ok "press in the zone: pending (the log says so)" 'grep -q "^press at $RX,$MY" "$W/eg.log"'
$X windowunmap $S; sleep 0.3
$X mouseup 1; sleep 0.3
ok "button up after the strip was unmapped: the pending press ended (log)" 'grep -q "pending zone press ended (button up)" "$W/eg.log"'
at 600 1600; sleep 0.3
LX=$((fx - 5))
at $LX $MY
ok "zones follow the pointer again: strip shown at the left edge (x $(sx) < frame x $fx)" '[ "$(smap)" = IsViewable ] && [ -n "$(sx)" ] && [ "$(sx)" -lt "$fx" ]'
$X click 1; sleep 0.4
read gx gy gw gh < <(fgeo)
ok "a click in the left zone afterwards does not resize ($fw x $fh -> $gw x $gh)" '[ "$fw $fh" = "$gw $gh" ]'
at $LX $MY
$X mousedown 1; sleep 0.2
for i in 1 2 3 4 5 6; do $X mousemove_relative -- -20 0; sleep 0.05; done
$X mouseup 1; sleep 0.5
read gx gy gw gh < <(fgeo)
ok "a drag in the left zone afterwards resizes ($fw -> $gw)" '[ "$gw" -gt $((fw + 60)) ]'
$X windowsize $C 800 500; sleep 0.5
read fx fy fw fh < <(fgeo)

# ---- drag cost: 1000 raw motions with the button held in the top-edge zone, against the same with no button
TX=$((fx + fw / 2)); TY=$((fy - 5))
at $TX $TY
ok "pointer in the top-edge zone: strip shown" '[ "$(smap)" = IsViewable ]'
a=$(wakes); "$W/jiggle" 1000 1000; sleep 0.3; b=$(wakes); hover=$((b - a))
$X mousedown 1; sleep 0.3
ok "press on the top edge: an edge drag starts (log)" 'grep -q "edge press top on" "$W/eg.log"'
a=$(wakes); "$W/jiggle" 1000 1000; sleep 0.3; b=$(wakes); drag=$((b - a))
$X mouseup 1; sleep 0.3
read gx gy gw gh < <(fgeo)
echo "drag cost: 1000 raw motions at 1000 Hz: $hover wake-ups with no button, $drag with the button held on the top edge" | tee "$W/counts.txt"
ok "drag: no hand-over for +1 / -1 px (frame $fw x $fh -> $gw x $gh)" '[ "$fw $fh" = "$gw $gh" ]'
ok "drag cost: wake-ups while the top edge is held ($drag) at most the hover cost ($hover) + 250 (one round trip per raw motion before: about +1000)" \
   '[ -n "$hover" ] && [ -n "$drag" ] && [ "$drag" -le $((hover + 250)) ]'

# ---- vmax: the throttled drag path still shows the preview and maximizes vertically
read fx fy fw fh < <(fgeo)
TX=$((fx + fw / 2)); TY=$((fy - 5))
at $TX $TY
$X mousedown 1; sleep 0.2
y=$TY; while [ $y -gt 0 ]; do s=$(( y > 60 ? 60 : y )); $X mousemove_relative -- 0 -$s; y=$((y - s)); sleep 0.05; done
sleep 0.3
ok "top edge dragged to the top of the work area: preview shown" 'preview_up'
$X mouseup 1; sleep 0.8
ok "... released there: maximized vertically" 'xprop -id $C _NET_WM_STATE | grep -q _NET_WM_STATE_MAXIMIZED_VERT'
ok "... preview hidden again" '! preview_up'

echo "work folder: $W (eg.log, counts.txt)"
cleanup
trap - EXIT
out=$(env -u DISPLAY -u XDG_RUNTIME_DIR -u DBUS_SESSION_BUS_ADDRESS bash tests/fullscreen.sh "" "$G" 2>&1)
echo "$out" | grep -vE "^[0-9]+ passed, [0-9]+ failed$"
n=$(echo "$out" | sed -n 's/^\([0-9]*\) passed, \([0-9]*\) failed$/\1 \2/p' | tail -1)
if [ -n "$n" ]; then pass=$((pass + ${n% *})); fails=$((fails + ${n#* })); else echo "FAIL tests/fullscreen.sh printed no result line"; fails=$((fails + 1)); fi
echo "$pass passed, $fails failed"
[ $fails = 0 ]

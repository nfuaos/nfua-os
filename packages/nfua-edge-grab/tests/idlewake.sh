#!/bin/bash
# tests/idlewake.sh [workdir [binary]]: edge-grab's idle cost (2026-11-26). `nfua-shell --doctor` counts a resident's
# own wake-ups (voluntary context switches of its main thread) in 10 s while nobody touches the keyboard or mouse;
# the limit is 5. This counts them for the given build on a private 4K Xvfb + xfwm4 + D-Bus with its own runtime
# folder (the frames repo's tests/env.sh), with the X traffic a desktop has while nobody touches it, made by a
# stand-in (tests/idleload.c: 90 hidden root windows as toolkits keep them, a tooltip-like override-redirect
# window, a normal client). Each phase is 10 s; the pointer does not move in any of them:
#   quiet       nothing happens at all
#   tooltip     a tooltip far from the pointer is shown and hidden again
#   hidden      three of the hidden windows move, twice (unmapped: nothing can be under the pointer)
#   hover       the pointer rests in a window's resize zone (the strip is shown), nothing happens
# Every event read is a wake-up too (2 to 4 per phase here); the old code asked the server ~100 questions per event.
# Then checks that what is near the pointer is still followed at once, without pointer motion: a window moved
# so that the resting pointer is in its zone shows the strip, moved away hides it; a far tooltip leaves a
# shown strip alone. The old code (before 2026-11-26) re-read the whole window tree for every window
# event, so it fails "tooltip" and "hidden". tests/pressgrab.sh (lost zone press, edge drag cost) is its own
# suite (edge-grab:pressgrab) since Wave B2; this file no longer runs it.
# Never :0. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
export NFUA_SHELL_SCALE_DEFAULT=${NFUA_SHELL_SCALE_DEFAULT:-2}   # zones as at 200 % on the 4K test screen (no scale file here; Wave B2)
W=${1:-$(mktemp -d)}; mkdir -p "$W"; W=$(realpath "$W")
if [ -n "${2:-}" ]; then
    G=$(realpath "$2")
elif [ -x "$ROOT/edge-grab" ]; then
    G="$ROOT/edge-grab"
else
    cc -O2 -Wall -Wextra -o "$W/edge-grab" "$ROOT/edge-grab.c" -lX11 -lXi -lXrandr -lXfixes || { echo "FAIL edge-grab build"; exit 1; }
    G="$W/edge-grab"
fi
LIMIT=${IDLE_LIMIT:-5}; SECS=10
cc -O2 -Wall -o "$W/idleload" "$ROOT/tests/idleload.c" -lX11 || { echo "FAIL idleload build"; exit 1; }
pass=0; fails=0
source "$FR/env.sh" "$W" >/dev/null || exit 1
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
case "$XDG_RUNTIME_DIR" in "$W"/*) ;; *) echo "refusing: runtime folder $XDG_RUNTIME_DIR is not the test's"; exit 1;; esac
X=/usr/bin/xdotool; EG=; LP=
cleanup() {
    { echo quit >&7; } 2>/dev/null
    for p in $EG $LP; do kill $p 2>/dev/null; done
    for p in $(pgrep -u "$(id -u)" -x "edge-grab|idleload"); do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p; done
    "$FR/stop.sh" "$W"
}
trap cleanup EXIT
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
cmd() { echo "$*" >&7; read -r -t 5 _ <&8; }                    # one stand-in command, waits for its "ok"
wakes() { awk '/^voluntary_ctxt_switches/{print $2}' /proc/$EG/status; }
strip() { xwininfo -name edge-grab 2>/dev/null | awk '/Map State/{print $3}'; }
at() { $X mousemove $1 $2; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.3; }
fgeo() { xwininfo -id $F | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/Width/{w=$2}/Height/{h=$2}END{print x, y, w, h}'; }
# phase NAME "background commands": wake-ups in SECS s while the background commands run (no pointer motion)
phase() {
    local a b n
    a=$(wakes)
    ( eval "$2" ) & local bg=$!
    sleep $SECS
    b=$(wakes); wait $bg
    n=$((b - a)); echo "$1: $n wake-ups in $SECS s" >> "$W/counts.txt"
    ok "$1: $n wake-ups in $SECS s (limit $LIMIT)" "[ $n -le $LIMIT ]"
}

mkfifo "$W/load.in" "$W/load.out"
"$W/idleload" 90 < "$W/load.in" > "$W/load.out" 2>"$W/idleload.err" & LP=$!
exec 7>"$W/load.in" 8<"$W/load.out"
read -r -t 5 _ C TIP <&8
[ -n "$C" ] || { echo "FAIL idleload did not start"; exit 1; }
sleep 1
"$G" 2>"$W/eg.log" & EG=$!
sleep 1.5
F=$(xwininfo -id $C -tree | awk '/Parent window id/{print $4}')
read fx fy fw fh < <(fgeo)
ok "stand-in client framed by xfwm4 ($fx,$fy ${fw}x$fh)" '[ -n "$fw" ] && [ "$F" != "$(xwininfo -root | awk "/Window id/{print \$4}")" ]'

# rest on the desktop background, far from every window; one sample there
at 600 1600; sleep 1
: > "$W/counts.txt"
phase quiet ":"
phase tooltip "sleep 1; cmd tip 3300 100; sleep 4; cmd untip"
phase hidden "sleep 1; cmd hidden 3; sleep 4; cmd hidden 3"

# the pointer rests in the right-edge zone of the client: the strip is shown
read fx fy fw fh < <(fgeo)
PX=$((fx + fw + 5)); PY=$((fy + fh / 2))
at $PX $PY
ok "pointer in the right-edge zone: strip shown" '[ "$(strip)" = IsViewable ]'
phase hover ":"
cmd tip 300 100; sleep 0.5
ok "a far tooltip leaves the shown strip alone" '[ "$(strip)" = IsViewable ]'
cmd untip; sleep 0.3

# no pointer motion from here on: the window moves away, then back under the resting pointer
$X windowmove $C 200 1200; sleep 0.8
ok "window moved away from the resting pointer: strip hidden" '[ "$(strip)" != IsViewable ]'
read gx gy gw gh < <(fgeo)
OX=$((gx - 200)); OY=$((gy - 1200))                   # frame offset of a windowmove under xfwm4
$X windowmove $C $((PX - 5 - gw - OX)) $((PY - gh / 2 - OY)); sleep 0.8
read fx fy fw fh < <(fgeo)
ok "window moved back under the resting pointer (frame right edge $((fx + fw)), pointer $PX): strip shown" \
   '[ $((fx + fw)) -le $PX ] && [ $((fx + fw + 13)) -gt $PX ] && [ "$(strip)" = IsViewable ]'

echo "work folder: $W (counts.txt, eg.log)"
echo "$pass passed, $fails failed"
[ $fails = 0 ]

#!/bin/bash
# tests/edges.sh [workdir]: the taskbar on each screen edge (contract notes/taskbar-geometry.md in the shell notes).
# A stand-in bar (tests/edgedock.py: a dock with a strut) on bottom / top / left / right of a private
# 4K Xvfb + throwaway xfwm4 (the frames repo's tests/env.sh); for each edge:
#   - vertical maximize (top edge dragged up / bottom edge dragged down) fills the WORK AREA, so the
#     bar's edge is never where it triggers and the window never goes under the bar;
#   - xfwm4's left / right snaps land in the work area and edge-grab's Snap Assist report gives
#     that work area (the area the task switcher fills);
#   - a picture of the screen per edge ($W/shots/edge-<edge>.png).
# Never :0. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; G=$ROOT/edge-grab; FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
W=${1:-$(mktemp -d)}; mkdir -p "$W/shots"; W=$(realpath "$W")
source "$FR/env.sh" "$W" >/dev/null || exit 1
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
X=/usr/bin/xdotool
pass=0; fails=0
cleanup() {
    kill $M $EG $LISTENER $DOCK 2>/dev/null
    for p in $(pgrep -u "$(id -u)" -x "mpv|edge-grab|python3"); do
        grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p; done
    "$FR/stop.sh" "$W"
}
trap cleanup EXIT
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
read SW SH < <($X getdisplaygeometry)
SOCK=$W/run/snap.sock
python3 - "$SOCK" "$W/snaps.txt" <<'EOF' &
import os, socket, sys
p, out = sys.argv[1], sys.argv[2]
os.chdir(os.path.dirname(p))           # the path may be longer than sun_path allows
if os.path.exists(os.path.basename(p)): os.unlink(os.path.basename(p))
s = socket.socket(socket.AF_UNIX); s.bind(os.path.basename(p)); s.listen(8)
while True:
    c, _ = s.accept(); data = c.recv(4096); c.close()
    with open(out, "a") as f: f.write(data.decode())
EOF
LISTENER=$!
EDGE_GRAB_SNAP_SOCKET=$SOCK EDGE_GRAB_DEBUG=1 $G 2>"$W/eg.log" & EG=$!
sleep 0.4
mpv --no-config --vo=x11 --force-window=yes --geometry=1000x600+1200+700 --keepaspect-window=no av://lavfi:testsrc >/dev/null 2>&1 & M=$!
sleep 1.5
WIN=$($X search --pid $M | tail -1); F=$(xwininfo -id $WIN -tree | awk '/Parent window id/{print $4}')
fgeo() { xwininfo -id $F | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/Width/{w=$2}/Height/{h=$2}END{print x, y, w, h}'; }
state() { xprop -id $WIN _NET_WM_STATE; }
at() { $X mousemove $1 $2; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.15; }
drag() { $X mousedown 1; sleep 0.15; for i in $(seq 8); do $X mousemove_relative -- $(( $1 / 8 )) $(( $2 / 8 )); sleep 0.04; done; sleep 0.2; }
unmax() { python3 "$ROOT/tests/unmax.py" $WIN; sleep 0.3; }
title_to() {   # drag the window by its title bar to screen point $1 $2 (xfwm4 tile_on_move)
    read fx fy fw fh < <(fgeo); at $((fx + 300)) $((fy + 30)); $X mousedown 1; sleep 0.1
    $X mousemove $1 $2; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.3; $X mouseup 1; sleep 0.5; }
middle() {     # back to a plain window in the middle of the work area
    read fx fy fw fh < <(fgeo); at $((fx + 300)) $((fy + 30)); $X mousedown 1; sleep 0.1
    $X mousemove $((SW / 2)) $((SH / 2)); sleep 0.05; $X mousemove_relative 0 1; sleep 0.3; $X mouseup 1; sleep 0.4
    xdotool_out=$($X windowsize $WIN 1000 600 2>&1); sleep 0.3; }

for EDGE in ${EDGES:-bottom top left right}; do
    case $EDGE in bottom|top) T=92;; *) T=124;; esac
    : > "$W/dock-$EDGE.out"
    python3 "$ROOT/tests/edgedock.py" $EDGE $T < /dev/null > "$W/dock-$EDGE.out" 2>"$W/dock-$EDGE.log" & DOCK=$!
    for i in $(seq 50); do grep -q ready "$W/dock-$EDGE.out" && break; sleep 0.1; done
    sleep 0.6
    case $EDGE in
        bottom) WA="0 0 $SW $((SH - T))";; top) WA="0 $T $SW $((SH - T))";;
        left) WA="$T 0 $((SW - T)) $SH";; right) WA="0 0 $((SW - T)) $SH";;
    esac
    read ax ay aw ah <<< "$WA"
    got=$(xprop -root _NET_WORKAREA | sed 's/.*= //; s/,//g' | awk '{print $1, $2, $3, $4}')
    ok "$EDGE bar: work area $got" '[ "$got" = "$WA" ]'
    middle
    # 1. top edge dragged up to the work area's top -> full work-area height
    read fx fy fw fh < <(fgeo)
    at $((fx + fw / 2)) $((fy - 3)); $X mousedown 1; sleep 0.15; $X mousemove $((fx + fw / 2)) $((ay)); sleep 0.05
    $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.3; $X mouseup 1; sleep 0.5
    read gx gy gw gh < <(fgeo)
    ok "$EDGE bar: top edge -> full work-area height ($gx $gy $gw $gh)" 'state | grep -q MAXIMIZED_VERT && [ $gy = $ay ] && [ $((gy + gh)) = $((ay + ah)) ] && [ $gw = $fw ]'
    unmax; middle
    # 2. bottom edge dragged down to the work area's bottom -> the same
    read fx fy fw fh < <(fgeo)
    at $((fx + fw / 2)) $((fy + fh + 3)); $X mousedown 1; sleep 0.15; $X mousemove $((fx + fw / 2)) $((ay + ah - 1)); sleep 0.05
    $X mousemove_relative 0 -1; $X mousemove_relative 0 1; sleep 0.3; $X mouseup 1; sleep 0.5
    read gx gy gw gh < <(fgeo)
    ok "$EDGE bar: bottom edge -> full work-area height ($gx $gy $gw $gh)" 'state | grep -q MAXIMIZED_VERT && [ $gy = $ay ] && [ $((gy + gh)) = $((ay + ah)) ]'
    unmax; middle
    # 3. snaps to the left / right screen edge land in the work area; Snap Assist is told that area
    for SIDE in left right; do
        : > "$W/snaps.txt"
        [ $SIDE = left ] && title_to 1 $((SH / 2)) || title_to $((SW - 2)) $((SH / 2))
        read gx gy gw gh < <(fgeo)
        inside='[ $gx -ge $ax ] && [ $gy -ge $ay ] && [ $((gx + gw)) -le $((ax + aw)) ] && [ $((gy + gh)) -le $((ay + ah)) ] && [ $gh = $ah ]'
        ok "$EDGE bar: snap $SIDE inside the work area ($gx $gy $gw $gh)" "$inside"
        for i in $(seq 20); do [ -s "$W/snaps.txt" ] && break; sleep 0.1; done
        line=$(tail -1 "$W/snaps.txt")
        ok "$EDGE bar: Snap Assist told '$line'" '[ "$(echo $line | cut -d" " -f3-)" = "$SIDE $ax $ay $aw $ah" ]'
        [ $SIDE = left ] && python3 "$ROOT/tests/shot.py" "$W/shots/edge-$EDGE.png"
        unmax; middle
    done
    kill $DOCK; wait $DOCK 2>/dev/null
    for i in $(seq 30); do xprop -root _NET_WORKAREA | grep -q "= 0, 0, $SW, $SH" && break; sleep 0.1; done
done
echo "pictures: $W/shots"
echo "$pass passed, $fails failed"
[ $fails = 0 ]

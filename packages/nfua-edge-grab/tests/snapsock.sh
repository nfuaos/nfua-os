#!/bin/bash
# tests/snapsock.sh [workdir [binary]]: where the Snap Assist line goes: the task switcher's
# socket <runtime>/nfua-alttab<display>.sock. Private 4K Xvfb + xfwm4 + D-Bus with its
# own runtime folder (the frames repo's tests/env.sh); stand-in listeners; a title-bar drag to the left edge
# makes xfwm4 tile the window, edge-grab reports it. Never :0. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
export NFUA_SHELL_SCALE_DEFAULT=${NFUA_SHELL_SCALE_DEFAULT:-2}   # zones as at 200 % on the 4K test screen (no scale file here; Wave B2)
W=${1:-$(mktemp -d)}; mkdir -p "$W"; W=$(realpath "$W")
if [ -n "${2:-}" ]; then
    G=$(realpath "$2")
elif [ -x "$ROOT/edge-grab" ]; then
    G="$ROOT/edge-grab"
else
    cc -O2 -Wall -Wextra -o "$W/edge-grab" "$ROOT/edge-grab.c" -lX11 -lXi -lXrandr -lXfixes || exit 1
    G="$W/edge-grab"
fi
source "$FR/env.sh" "$W" >/dev/null || exit 1
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
case "$XDG_RUNTIME_DIR" in "$W"/*) ;; *) echo "refusing: runtime folder $XDG_RUNTIME_DIR is not the test's"; exit 1;; esac
X=/usr/bin/xdotool; pass=0; fails=0; L=
cleanup() {
    for p in $L $EG $M; do kill $p 2>/dev/null; done
    for p in $(pgrep -u "$(id -u)" -x "mpv|edge-grab"); do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p; done
    "$FR/stop.sh" "$W"
}
trap cleanup EXIT
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
D=${DISPLAY%.*}; NEW=$XDG_RUNTIME_DIR/nfua-alttab$D.sock
listen() {   # PATH OUT: a stand-in task switcher socket
    python3 - "$1" "$2" <<'PY' & L="$L $!"
import os, socket, sys
p, out = sys.argv[1], sys.argv[2]
os.chdir(os.path.dirname(p))
if os.path.exists(os.path.basename(p)): os.unlink(os.path.basename(p))
s = socket.socket(socket.AF_UNIX); s.bind(os.path.basename(p)); s.listen(8)
open(out, "w").close()
while True:
    c, _ = s.accept(); data = c.recv(4096); c.close()
    with open(out, "a") as f: f.write(data.decode())
PY
    for i in $(seq 30); do [ -S "$1" ] && break; sleep 0.1; done
}
stop_listeners() { for p in $L; do kill $p 2>/dev/null; done; wait $L 2>/dev/null; L=; rm -f "$NEW"; }
EDGE_GRAB_DEBUG=1 "$G" 2>"$W/eg.log" & EG=$!
sleep 0.4
mpv --no-config --vo=x11 --force-window=yes --geometry=1000x600+1200+700 --keepaspect-window=no av://lavfi:testsrc >/dev/null 2>&1 & M=$!
sleep 1.5
WIN=$($X search --pid $M | tail -1); F=$(xwininfo -id $WIN -tree | awk '/Parent window id/{print $4}')
fgeo() { xwininfo -id $F | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/Width/{w=$2}/Height/{h=$2}END{print x, y, w, h}'; }
at() { $X mousemove $1 $2; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.15; }
snap_left() {   # title-bar drag to the left screen edge (xfwm4 tiles the left half), then back to the middle
    read fx fy fw fh < <(fgeo); at $((fx + 300)) $((fy + 30)); $X mousedown 1; sleep 0.1
    $X mousemove 0 1000; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.3; $X mouseup 1; sleep 0.8
    read fx fy fw fh < <(fgeo); at $((fx + 300)) $((fy + 30)); $X mousedown 1; sleep 0.1
    $X mousemove 1900 1000; sleep 0.05; $X mousemove_relative 0 1; sleep 0.3; $X mouseup 1; sleep 0.5
    $X windowsize $WIN 1000 600 >/dev/null 2>&1; sleep 0.3; }
listen "$NEW" "$W/new1.txt"
snap_left
ok "the nfua-alttab socket ($(basename "$NEW")): the snap line arrives there" 'grep -q "^snap $WIN left " "$W/new1.txt"'
stop_listeners
echo "$pass passed, $fails failed"
[ $fails = 0 ]

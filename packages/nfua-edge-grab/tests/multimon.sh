#!/bin/bash
# tests/multimon.sh [workdir [binary]]: per-monitor work area (2026-11-19, NFUA hardware portability).
# Private 4K Xvfb + throwaway xfwm4 (the frames repo's tests/env.sh) split into two RandR 1.5 monitors of
# different sizes (tests/setmon.c):  MA 2560x2160 at 0,0 (owns Xvfb's only output; the stand-in
# taskbar, tests/edgedock.py, sits on its bottom with a 92 px strut) and MB 1280x1024 at 2560,0 (no
# bar; the screen below it is dead space). _NET_WORKAREA spans both (3840 wide), which is what
# edge-grab used before. Checks, with the real edge-grab:
#   - Snap Assist: a frame placed exactly on a half / quarter of a monitor's work area is reported
#     with THAT monitor's work area (MB: halves, quarters; MA: left half above the bar);
#   - vertical maximize on MB: the bottom edge dragged to MB's bottom triggers it and the light-blue
#     preview spans MB's height (0..1024), the top edge too;
#   - on MA the bottom edge still triggers at the bar.
# Limit of the stand-in: Xvfb has one output, and GTK (so xfwm4) only counts monitors that own an
# output, so xfwm4 itself still sees one monitor: its own tiling and the height it gives a vertically
# maximized window on MB are not checked here (they need a 2-output X server: Xephyr / Xorg dummy).
# Never :0. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; G=$(realpath "${2:-$ROOT/edge-grab}"); FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
W=${1:-$(mktemp -d)}; mkdir -p "$W/shots"; W=$(realpath "$W")
cc -O2 -o "$W/setmon" "$ROOT/tests/setmon.c" -lX11 -lXrandr || { echo "FAIL setmon build"; exit 1; }
source "$FR/env.sh" "$W" >/dev/null || exit 1
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
X=/usr/bin/xdotool
pass=0; fails=0
cleanup() {
    kill $M $EG $LISTENER $DOCK $H1 $H2 2>/dev/null
    for p in $(pgrep -u "$(id -u)" -x "mpv|edge-grab|python3|setmon"); do
        grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p; done
    "$FR/stop.sh" "$W"
}
trap cleanup EXIT
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }

# two monitors of different sizes
SETMON_HOLD=1 "$W/setmon" MA 0 0 2560 2160 screen > "$W/ma.out" & H1=$!
SETMON_HOLD=1 "$W/setmon" MB 2560 0 1280 1024 > "$W/mb.out" & H2=$!
for i in $(seq 30); do grep -q ready "$W/ma.out" && grep -q ready "$W/mb.out" && break; sleep 0.1; done
mons=$(xrandr --listmonitors | tail -n +2 | awk '{print $2, $3}' | tr '\n' ';')
ok "two RandR monitors ($mons)" '[ "$(xrandr --listmonitors | head -1)" = "Monitors: 2" ]'

SOCK=$W/run/snap.sock
python3 - "$SOCK" "$W/snaps.txt" <<'EOF' &
import os, socket, sys
p, out = sys.argv[1], sys.argv[2]
os.chdir(os.path.dirname(p))
if os.path.exists(os.path.basename(p)): os.unlink(os.path.basename(p))
s = socket.socket(socket.AF_UNIX); s.bind(os.path.basename(p)); s.listen(8)
while True:
    c, _ = s.accept(); data = c.recv(4096); c.close()
    with open(out, "a") as f: f.write(data.decode())
EOF
LISTENER=$!
T=92
python3 "$ROOT/tests/edgedock.py" bottom $T < /dev/null > "$W/dock.out" 2>"$W/dock.log" & DOCK=$!
for i in $(seq 50); do grep -q ready "$W/dock.out" && break; sleep 0.1; done
sleep 0.6
EDGE_GRAB_SNAP_SOCKET=$SOCK EDGE_GRAB_DEBUG=1 "$G" 2>"$W/eg.log" & EG=$!
sleep 0.4
mpv --no-config --vo=x11 --force-window=yes --geometry=800x500+2800+200 --keepaspect-window=no av://lavfi:testsrc >/dev/null 2>&1 & M=$!
sleep 1.5
WIN=$($X search --pid $M | tail -1); F=$(xwininfo -id $WIN -tree | awk '/Parent window id/{print $4}')
read EL ER ET EB < <(xprop -id $WIN _NET_FRAME_EXTENTS | sed 's/.*= //; s/,//g')
echo "net workarea: $(xprop -root _NET_WORKAREA | sed 's/.*= //')   frame extents $EL $ER $ET $EB"
fgeo() { xwininfo -id $F | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/Width/{w=$2}/Height/{h=$2}END{print x, y, w, h}'; }
state() { xprop -id $WIN _NET_WM_STATE; }
at() { $X mousemove $1 $2; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.15; }
unmax() { python3 "$ROOT/tests/unmax.py" $WIN; sleep 0.3; }
place() {      # frame exactly at $1 $2, size $3 x $4 (frame px)
    $X windowsize $WIN $(($3 - EL - ER)) $(($4 - ET - EB)); sleep 0.2
    $X windowmove $WIN $1 $2; sleep 0.3
    for k in 1 2 3; do
        read fx fy fw fh < <(fgeo); [ "$fx $fy" = "$1 $2" ] && break
        $X windowmove $WIN $(( $1 + ($1 - fx) )) $(( $2 + ($2 - fy) )); sleep 0.3
    done
}
snap_at() {    # $1 = name, $2..$5 = frame rect, $6 = expected "area ax ay aw ah"
    : > "$W/snaps.txt"
    place 2700 300 700 400; sleep 0.3
    $X windowactivate $WIN 2>/dev/null; sleep 0.2
    place $2 $3 $4 $5
    for i in $(seq 20); do [ -s "$W/snaps.txt" ] && break; sleep 0.1; done
    local line; line=$(tail -1 "$W/snaps.txt" | cut -d' ' -f3-); read gx gy gw gh < <(fgeo)
    ok "$1: frame $gx $gy $gw $gh -> Snap Assist '$line'" "[ \"\$line\" = \"$6\" ]"
}
# MB has no bar: its work area is the monitor; halves 640 wide, quarters 512 high
snap_at "MB left half"     2560 0 640 1024 "left 2560 0 1280 1024"
snap_at "MB right half"    3200 0 640 1024 "right 2560 0 1280 1024"
snap_at "MB top-right"     3200 0 640 512  "topright 2560 0 1280 1024"
snap_at "MB bottom-left"   2560 512 640 512 "bottomleft 2560 0 1280 1024"
# MA: above the stand-in bar
AH=$((2160 - T))
snap_at "MA left half"     0 0 1280 $AH "left 0 0 2560 $AH"
snap_at "MA bottom-right"  1280 $((AH / 2)) 1280 $((AH - AH / 2)) "bottomright 0 0 2560 $AH"
# a frame on the whole-screen _NET_WORKAREA half (the old match) is not a snap on either monitor
: > "$W/snaps.txt"; place 2700 300 700 400; $X windowactivate $WIN 2>/dev/null; sleep 0.2
place 0 0 1920 $AH; sleep 0.6
ok "old whole-screen half (0 0 1920 $AH) is no snap ('$(cat "$W/snaps.txt")')" '[ ! -s "$W/snaps.txt" ]'

previewbox() { xwininfo -root -tree | awk '/"edge-grab-preview"/{split($(NF-1),g,"[x+]"); print g[3], g[4], g[1], g[2]}' |
    awk 'BEGIN{x=1e9;y=1e9;X=-1;Y=-1}{if($1<x)x=$1;if($2<y)y=$2;if($1+$3>X)X=$1+$3;if($2+$4>Y)Y=$2+$4}END{print y, Y}'; }
mapped_previews() { for w in $(xwininfo -root -tree | awk '/"edge-grab-preview"/{print $1}'); do xwininfo -id $w | grep -q IsViewable && echo $w; done | wc -l; }
edge_drag() {  # $1 = top|bottom, $2 = target y; leaves the button down until "release"
    read fx fy fw fh < <(fgeo)
    if [ $1 = top ]; then at $((fx + fw / 2)) $((fy - 3)); else at $((fx + fw / 2)) $((fy + fh + 3)); fi
    $X mousedown 1; sleep 0.15
    $X mousemove $((fx + fw / 2)) $2; sleep 0.05; $X mousemove_relative 0 -1; $X mousemove_relative 0 1; sleep 0.4
}
# vertical maximize on MB: bottom edge to MB's last row (1023), then top edge to row 0
unmax; place 2700 300 800 400
edge_drag bottom 1023
pv=$(mapped_previews); box=$(previewbox)
ok "MB bottom edge at y 1023: preview shown ($pv parts), spans y $box" '[ "$pv" = 4 ] && [ "$box" = "0 1024" ]'
python3 "$ROOT/tests/shot.py" "$W/shots/mb-bottom-preview.png"
$X mouseup 1; sleep 0.6
ok "MB bottom edge -> vertical maximize ($(state | sed 's/.*= //'))" 'state | grep -q MAXIMIZED_VERT'
unmax; place 2700 300 800 400
edge_drag top 0
box=$(previewbox)
ok "MB top edge at y 0: preview spans y $box" '[ "$box" = "0 1024" ]'
$X mouseup 1; sleep 0.6
ok "MB top edge -> vertical maximize" 'state | grep -q MAXIMIZED_VERT'
# MA: the bottom edge triggers at the bar, the preview spans MA's work area
unmax; place 600 600 900 500
edge_drag bottom $((AH - 1))
box=$(previewbox)
ok "MA bottom edge at the bar (y $((AH - 1))): preview spans y $box" '[ "$box" = "0 $AH" ]'
$X mouseup 1; sleep 0.6
ok "MA bottom edge -> vertical maximize" 'state | grep -q MAXIMIZED_VERT'
python3 "$ROOT/tests/shot.py" "$W/shots/end.png"
echo "pictures: $W/shots"
echo "$pass passed, $fails failed"
[ $fails = 0 ]

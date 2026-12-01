#!/bin/bash
# tests/bottomcorners.sh [workdir [patched-xfwm4]]: rounded BOTTOM corners with the patched xfwm4
# (xfwm4-patch/, 2026-11-20). Private 4K Xvfb + private D-Bus with its own runtime folder and
# XDG_CONFIG_HOME (tests/env.sh); the stock /usr/bin/xfwm4 and the patched binary take turns there with
# `--replace` (never on :0). Themes NFUA at corner_radius 0 / 8 / 12 (16 / 24 device px at 200 %) are
# built into the work folder. Compositor off for the pixel checks (Xvfb does not blend), one shape check
# with it on. Clients: Xlib (tests/solidwin.c), GTK3, Qt6. Checks (tests/corners.py reads the frame's
# bounding XShape and the screen):
#   - stock xfwm4: square bottom corners at every radius (the theme stays valid for it);
#   - patched, R 0: square, and the screen is pixel-identical to the stock WM's;
#   - patched, R 8 / 12: both bottom corners cut exactly to the arc on all three clients, every cut pixel
#     shows the desktop, the border ring is there, the client shows inside;
#   - states on the Xlib client: maximize -> square, restore -> round; resize -> round at the new size;
#     shade -> square, unshade -> round; fullscreen -> square, back -> round; vertical maximize -> square;
#     tiled by a title-bar drag to the left edge -> square, dragged back -> round;
#   - 200 resizes: still round, xfwm4 RSS growth under 3 MB;
#   - edge-grab (repo next to this one or $EDGE_GRAB_DIR) still resizes from outside the bottom-left
#     corner, and xfwm4's own corner window resizes from the ring;
#   - compositor on: still round.
# Look sheet: $W/shots/*.png (four corners, 6x). Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD
PATCHED=$(realpath "${2:-${XFWM4_PATCHED:-$HOME/.cache/nfua-xfwm4-build/out/xfwm4-nfua}}")
STOCK=/usr/bin/xfwm4
EG=${EDGE_GRAB_DIR:-$(dirname "$ROOT")/edge-grab}/edge-grab
W=${1:-$(mktemp -d)}; mkdir -p "$W/shots"; W=$(realpath "$W")
[ -x "$PATCHED" ] || { echo "FAIL patched xfwm4 not found: $PATCHED"; exit 1; }
"$PATCHED" --version | grep -q "NFUA bottom corner radius" || { echo "FAIL $PATCHED is not the patched xfwm4"; exit 1; }
"$PATCHED" --version | grep -q "NFUA uncomposited fullscreen clear" || { echo "FAIL $PATCHED lacks fullscreen clear patch"; exit 1; }
cc -O2 -Wall -o "$W/solidwin" "$ROOT/tests/solidwin.c" -lX11 || { echo "FAIL solidwin build"; exit 1; }
cc -O2 -Wall -o "$W/unpainted" "$ROOT/tests/unpainted.c" -lX11 || { echo "FAIL unpainted build"; exit 1; }
for r in 0 8 12; do
    echo "{\"corner_radius\": $r}" > "$W/set-$r.json"
    NFUA_FRAMES_SETTINGS="$W/set-$r.json" python3 make_theme.py "$W/themes/NFUA-R$r/xfwm4" >/dev/null || { echo "FAIL theme R$r"; exit 1; }
done
# light look: white title bars, light border, accent border on the active window
for r in 8 12; do
    echo "{\"corner_radius\": $r, \"title_active\": \"#ffffff\", \"title_inactive\": \"#f3f3f3\", \"text_active\": \"#000000\", \"text_inactive\": \"#999999\", \"border_color\": \"#aaaaaa\", \"accent_border\": true}" > "$W/set-L$r.json"
    NFUA_FRAMES_SETTINGS="$W/set-L$r.json" python3 make_theme.py "$W/themes/NFUA-RL$r/xfwm4" >/dev/null || { echo "FAIL theme L$r"; exit 1; }
done
source tests/isolate.sh
REAL_BUS=$DBUS_SESSION_BUS_ADDRESS
source tests/env.sh "$W" NFUA >/dev/null || exit 1
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY"; exit 1;; esac
case "$XDG_CONFIG_HOME" in "$W"/*) ;; *) echo "refusing: config home $XDG_CONFIG_HOME is not the test's"; exit 1;; esac
[ "$DBUS_SESSION_BUS_ADDRESS" != "$REAL_BUS" ] || { echo "refusing: not a private bus"; exit 1; }
cp -a "$W/themes/." "$HOME/.local/share/themes/"
X=/usr/bin/xdotool
pass=0; fails=0; PIDS=
cleanup() {
    for p in $PIDS; do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p 2>/dev/null; done
    for p in $(pgrep -u "$(id -u)" -f "xfwm4|solidwin|unpainted|edge-grab|python3"); do
        grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p 2>/dev/null; done
    tests/stop.sh "$W"
}
trap cleanup EXIT
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
BG='#3a6ea5'
xfconf-query -c xfwm4 -p /general/use_compositing -s false
xsetroot -solid "$BG"
WMPID=
wm() {   # stock|patched: replace the test display's window manager
    local bin=$STOCK; [ "$1" = patched ] && bin=$PATCHED
    "$bin" --replace >>"$W/wm-$1.log" 2>&1 & WMPID=$!; PIDS="$PIDS $WMPID"
    sleep 2
}
theme() { xfconf-query -c xfwm4 -p /general/theme -s "NFUA-R$1"; sleep 1.2; }   # 0 8 12 or L8 L12 (light)
shape() { python3 tests/corners.py "$1" "$2" | tee -a "$W/corners.log" | python3 -c 'import json,sys; print(json.load(sys.stdin)["shape"])'; }
pixerr() { python3 tests/corners.py "$1" "$2" --pixels "$BG" | python3 -c 'import json,sys; j=json.load(sys.stdin); p=j.get("pixels",{}); print(p.get("errors","-"), p.get("client"), p.get("inside_arc"))'; }
setstate() {   # WIN add|remove ATOM [ATOM2]
    python3 - "$@" <<'EOF'
import ctypes, ctypes.util, os, sys
assert int(os.environ["DISPLAY"][1:].split(".")[0]) >= 100
x = ctypes.CDLL(ctypes.util.find_library("X11")); x.XOpenDisplay.restype = ctypes.c_void_p
x.XDefaultRootWindow.restype = ctypes.c_ulong; x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
x.XInternAtom.restype = ctypes.c_ulong; x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
class CM(ctypes.Structure):
    _fields_ = [("type", ctypes.c_int), ("serial", ctypes.c_ulong), ("send_event", ctypes.c_int), ("display", ctypes.c_void_p),
                ("window", ctypes.c_ulong), ("message_type", ctypes.c_ulong), ("format", ctypes.c_int), ("l", ctypes.c_long * 5)]
class Ev(ctypes.Union):
    _fields_ = [("xclient", CM), ("pad", ctypes.c_long * 24)]
d = x.XOpenDisplay(None); a = lambda n: x.XInternAtom(d, n.encode(), 0)
e = Ev(); e.xclient.type, e.xclient.window, e.xclient.format = 33, int(sys.argv[1], 0), 32
e.xclient.message_type = a("_NET_WM_STATE"); e.xclient.l[0] = {"remove": 0, "add": 1}[sys.argv[2]]
e.xclient.l[1] = a("_NET_WM_STATE_" + sys.argv[3]); e.xclient.l[2] = a("_NET_WM_STATE_" + sys.argv[4]) if len(sys.argv) > 4 else 0
e.xclient.l[3] = 2
x.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.POINTER(Ev)]
x.XSendEvent(d, x.XDefaultRootWindow(d), 0, (1 << 19) | (1 << 20), ctypes.byref(e))
x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]; x.XSync(d, 0)
EOF
    sleep 1
}
fgeo() { python3 tests/corners.py "$1" 0 | python3 -c 'import json,sys; print(*json.load(sys.stdin)["frame"])'; }
tshape() { python3 tests/corners.py "$1" "$2" --top | python3 -c 'import json,sys; print(json.load(sys.stdin)["shape"])'; }
pxat() { python3 tests/corners.py "$1" 0 --px "$2" "$3" | python3 -c 'import json,sys; print(json.load(sys.stdin)["px"])'; }
HOVER='#c42b1c'; PRESSED='#b93427'       # make_theme.py close_hover / close_pressed
hover_close() { read hx hy hw hh <<<"$(fgeo $1)"; $X mousemove $((hx + hw - 40)) $((hy + 30)); sleep 0.5; }
away() { $X mousemove 1900 2100; sleep 0.3; }
trshot() {   # NAME CLIENT: the frame's top-right corner, 240 x 90, 2x (look sheet)
    read sx sy sw sh <<<"$(fgeo $2)"; cx=$((sx + sw - 230)); [ $((cx + 240)) -gt 3840 ] && cx=3600
    python3 tests/cropshot.py $cx $((sy > 10 ? sy - 10 : 0)) 240 90 2 "$W/shots/tr-$1.png"; }
rss() { awk '/VmRSS/{print $2}' /proc/$WMPID/status; }

wm stock; theme 0
"$W/solidwin" xlib 300 300 900 500 '#d03030' > "$W/xlib.out" & PIDS="$PIDS $!"
python3 - <<'EOF' >/dev/null 2>&1 & PIDS="$PIDS $!"
import os
assert int(os.environ["DISPLAY"][1:].split(".")[0]) >= 100
import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk, Gdk
w = Gtk.Window(title="gtkwin"); w.move(700, 160); w.set_default_size(450, 250)
w.override_background_color(Gtk.StateFlags.NORMAL, Gdk.RGBA(0.2, 0.7, 0.3, 1)); w.show_all(); Gtk.main()
EOF
QT_QPA_PLATFORM=xcb python3 -c "
from PyQt6.QtWidgets import QApplication, QWidget
a = QApplication([]); w = QWidget(); w.setWindowTitle('qtwin'); w.setStyleSheet('background: #c0a020'); w.move(2400, 300); w.resize(900, 500); w.show(); a.exec()" >/dev/null 2>&1 & PIDS="$PIDS $!"
for i in $(seq 50); do grep -q ready "$W/xlib.out" && break; sleep 0.1; done
xlib=$(awk '{print $2}' "$W/xlib.out")
sleep 2
gtk=$($X search --name '^gtkwin$' | head -1); qt=$($X search --name '^qtwin$' | head -1)
ok "three test clients mapped (xlib $xlib, gtk $gtk, qt $qt)" '[ -n "$xlib" ] && [ -n "$gtk" ] && [ -n "$qt" ]'
CL="xlib gtk qt"

# --- stock xfwm4: square at every radius; R0 screen for the identity check ---
for r in 0 8 12; do
    theme $r
    for c in $CL; do ok "stock xfwm4, R$r, $c: square" '[ "$(shape ${!c} 16)" = square ]'; done
    [ $r = 8 ] && python3 tests/cornershot.py "$W/shots/stock-R8-xlib.png" $xlib "stock xfwm4, corner_radius 8 (Xlib client)"
    if [ $r != 0 ]; then
        $X windowactivate --sync $xlib; sleep 0.4
        ok "stock xfwm4, R$r: top corners keep the theme's arc (A)" '[ "$(tshape $xlib $((r * 2)))" = round ]'
        hover_close $xlib; p=$(pxat $xlib -3 30)
        ok "stock xfwm4, R$r: close button inset as today, title colour at the border ($p)" '[ "$p" != "$HOVER" ]'
        away
    fi
done
for t in 8 12 L8 L12; do       # today's look (A) on the stock WM, for the look sheet
    theme $t; $X windowactivate --sync $xlib; sleep 0.5; trshot A-$t-1active $xlib
    $X windowactivate --sync $gtk; sleep 0.5; trshot A-$t-2inactive $xlib
    $X windowactivate --sync $xlib; sleep 0.4; hover_close $xlib; trshot A-$t-3hover $xlib
    $X mousedown 1; sleep 0.4; trshot A-$t-4pressed $xlib; $X mousemove 1900 2100; sleep 0.2; $X mouseup 1; sleep 0.4
    setstate $xlib add MAXIMIZED_VERT MAXIMIZED_HORZ; $X mousemove 3800 30; sleep 0.5; trshot A-$t-5maximized $xlib; away
    setstate $xlib remove MAXIMIZED_VERT MAXIMIZED_HORZ
done
theme 0; $X windowactivate --sync $xlib; sleep 0.8
python3 tests/shot.py "$W/stock-R0.png"; stock_r0=$(python3 -c "import sys,hashlib; print(hashlib.md5(open(sys.argv[1],'rb').read()).hexdigest())" "$W/stock-R0.png")

# --- patched xfwm4 ---
wm patched
ok "patched xfwm4 running (pid $WMPID)" 'kill -0 $WMPID'
theme 0; $X windowactivate --sync $xlib; sleep 0.8
for c in $CL; do ok "patched, R0, $c: square" '[ "$(shape ${!c} 16)" = square ]'; done
python3 tests/shot.py "$W/patched-R0.png"; patched_r0=$(python3 -c "import sys,hashlib; print(hashlib.md5(open(sys.argv[1],'rb').read()).hexdigest())" "$W/patched-R0.png")
ok "patched R0 screen pixel-identical to stock R0 ($patched_r0 / $stock_r0)" '[ "$patched_r0" = "$stock_r0" ]'
for r in 8 12; do
    theme $r; R=$((r * 2))
    for c in $CL; do
        ok "patched, R$r ($R px), $c: bottom corners cut exactly to the arc" '[ "$(shape ${!c} $R)" = round ]'
        pe=($(pixerr ${!c} $R))
        ok "patched, R$r, $c: cut pixels show the desktop, ring drawn, client inside (errors ${pe[0]}, client ${pe[1]}, inside ${pe[2]})" '[ "${pe[0]}" = 0 ] && [ "${pe[1]}" = "${pe[2]}" ]'
        python3 tests/cornershot.py "$W/shots/patched-R$r-$c.png" ${!c} "patched xfwm4, corner_radius $r ($c)"
    done
    $X windowactivate --sync $gtk; sleep 0.6
    python3 tests/cornershot.py "$W/shots/patched-R$r-xlib-inactive.png" $xlib "patched, corner_radius $r, inactive (Xlib)"
    ok "patched, R$r, inactive Xlib window: round" '[ "$(shape $xlib $R)" = round ]'
done

for r in 8 12; do
    theme L$r; R=$((r * 2)); $X windowactivate --sync $xlib; sleep 0.6
    for c in xlib qt; do
        ok "patched, light R$r, $c: round" '[ "$(shape ${!c} $R)" = round ]'
        pe=($(pixerr ${!c} $R))
        ok "patched, light R$r, $c: pixels (errors ${pe[0]})" '[ "${pe[0]}" = 0 ]'
    done
    python3 tests/cornershot.py "$W/shots/patched-light-R$r-xlib.png" $xlib "patched xfwm4, light look, corner_radius $r, active (accent border)"
    $X windowactivate --sync $gtk; sleep 0.6
    python3 tests/cornershot.py "$W/shots/patched-light-R$r-xlib-inactive.png" $xlib "patched xfwm4, light look, corner_radius $r, inactive"
done

# --- option C: rounded top corners with the buttons at the border (patched xfwm4) ---
for t in 8 12 L8 L12; do
    theme $t; r=${t#L}; R=$((r * 2)); $X windowactivate --sync $xlib; sleep 0.6
    for c in $CL; do ok "C $t, $c: top corners cut exactly to the arc" '[ "$(tshape ${!c} $R)" = round ]'; done
    trshot C-$t-1active $xlib
    $X windowactivate --sync $gtk; sleep 0.5; trshot C-$t-2inactive $xlib
    ok "C $t, inactive Xlib window: top arcs exact" '[ "$(tshape $xlib $R)" = round ]'
    $X windowactivate --sync $xlib; sleep 0.4
    hover_close $xlib; p=$(pxat $xlib -3 30)
    ok "C $t: hovered close button reaches the border ($p)" '[ "$p" = "$HOVER" ]'
    ok "C $t: hovered close button follows the arc (top arcs exact)" '[ "$(tshape $xlib $R)" = round ]'
    trshot C-$t-3hover $xlib
    $X mousedown 1; sleep 0.4; p=$(pxat $xlib -3 30)
    ok "C $t: pressed close button reaches the border ($p)" '[ "$p" = "$PRESSED" ] && [ "$(tshape $xlib $R)" = round ]'
    trshot C-$t-4pressed $xlib
    $X mousemove 1900 2100; sleep 0.2; $X mouseup 1; sleep 0.4
    ok "C $t: release outside the button does not close the window" 'xwininfo -id $xlib >/dev/null 2>&1'
    setstate $xlib add MAXIMIZED_VERT MAXIMIZED_HORZ
    ok "C $t, maximized: top corners square" '[ "$(tshape $xlib $R)" = square ]'
    $X mousemove 3800 30; sleep 0.5; p=$(pxat $xlib -1 30)
    ok "C $t, maximized: close button flush in the screen corner ($p)" '[ "$p" = "$HOVER" ]'
    trshot C-$t-5maximized $xlib; away
    setstate $xlib remove MAXIMIZED_VERT MAXIMIZED_HORZ
    ok "C $t, restored: top arcs exact again" '[ "$(tshape $xlib $R)" = round ]'
done
theme 8; R=16
# a click in the very corner pixel closes a maximized window (Fitts)
"$W/solidwin" victim 600 600 500 300 '#30a0d0' > "$W/victim.out" & PIDS="$PIDS $!"
for i in $(seq 50); do grep -q ready "$W/victim.out" && break; sleep 0.1; done; sleep 0.8
victim=$(awk '{print $2}' "$W/victim.out")
setstate $victim add MAXIMIZED_VERT MAXIMIZED_HORZ
$X mousemove 3839 0; sleep 0.4; $X click 1; sleep 1
ok "C: a click in the screen's corner pixel closes the maximized window" '! xwininfo -id $victim >/dev/null 2>&1'
# tiled: square top corners, close flush at the border
$X windowactivate --sync $xlib; sleep 0.4
read fx fy fw fh <<<"$(fgeo $xlib)"
$X mousemove $((fx + fw / 2 - 150)) $((fy + 20)); sleep 0.2; $X mousedown 1; sleep 0.2
for s in 1 2 3 4 5 6 7 8; do $X mousemove $(( (fx + fw / 2 - 150) * (8 - s) / 8 )) $((fy + 20 + 300 * s / 8)); sleep 0.08; done
$X mousemove 0 $((fy + 320)); sleep 0.6; $X mouseup 1; sleep 1
read tx ty tw th <<<"$(fgeo $xlib)"
ok "C, tiled left ($tx $ty $tw $th): top corners square" '[ "$tx" = 0 ] && [ "$(tshape $xlib $R)" = square ]'
hover_close $xlib; p=$(pxat $xlib -3 30)
ok "C, tiled: close button reaches the border ($p)" '[ "$p" = "$HOVER" ]'
trshot C-8-6tiled $xlib; away
$X mousemove $((tw / 2 - 150)) $((ty + 20)); sleep 0.2; $X mousedown 1; sleep 0.2
for s in 1 2 3 4 5 6 7 8; do $X mousemove $((tw / 2 - 150 + 100 * s)) $((ty + 20 + 60 * s)); sleep 0.08; done
sleep 0.4; $X mouseup 1; sleep 1
ok "C, dragged out of the tile: top arcs exact" '[ "$(tshape $xlib $R)" = round ]'
$X windowmove --sync $xlib 300 300; $X windowsize --sync $xlib 900 500; sleep 0.5

# --- states (R 8) on the Xlib client ---
theme 8; R=16; $X windowactivate --sync $xlib; sleep 0.5
g0=$(fgeo $xlib)
setstate $xlib add MAXIMIZED_VERT MAXIMIZED_HORZ
ok "maximized: square" '[ "$(shape $xlib $R)" = square ]'
setstate $xlib remove MAXIMIZED_VERT MAXIMIZED_HORZ
ok "restored: round again, same frame ($(fgeo $xlib))" '[ "$(shape $xlib $R)" = round ] && [ "$(fgeo $xlib)" = "$g0" ]'
$X windowsize --sync $xlib 1200 700; sleep 0.8
ok "resized to 1200x700: round at the new size ($(fgeo $xlib))" '[ "$(shape $xlib $R)" = round ] && [ "$(fgeo $xlib)" != "$g0" ]'
setstate $xlib add SHADED
ok "shaded: square" '[ "$(shape $xlib $R)" = square ]'
setstate $xlib remove SHADED
ok "unshaded: round" '[ "$(shape $xlib $R)" = round ]'
setstate $xlib add FULLSCREEN
ok "fullscreen: square" '[ "$(shape $xlib $R)" = square ]'
setstate $xlib remove FULLSCREEN
ok "fullscreen off: round" '[ "$(shape $xlib $R)" = round ]'
setstate $xlib add MAXIMIZED_VERT
ok "vertically maximized: square" '[ "$(shape $xlib $R)" = square ]'
setstate $xlib remove MAXIMIZED_VERT
ok "vertical maximize off: round" '[ "$(shape $xlib $R)" = round ]'
# tile by dragging the title bar to the left screen edge (xfwm4 tile_on_move), pointer only
xfconf-query -c xfwm4 -p /general/tile_on_move -s true
read fx fy fw fh <<<"$(fgeo $xlib)"
$X mousemove $((fx + fw / 2)) $((fy + 20)); sleep 0.2; $X mousedown 1; sleep 0.2
for s in 1 2 3 4 5 6 7 8; do $X mousemove $(( (fx + fw / 2) * (8 - s) / 8 )) $((fy + 20 + 300 * s / 8)); sleep 0.08; done
$X mousemove 0 $((fy + 320)); sleep 0.6; $X mouseup 1; sleep 1
read tx ty tw th <<<"$(fgeo $xlib)"
ok "tiled left by a title drag ($tx $ty $tw $th): square" '[ "$tx" = 0 ] && [ "$ty" = 0 ] && [ "$(shape $xlib $R)" = square ]'
$X mousemove $((tw / 2)) $((ty + 20)); sleep 0.2; $X mousedown 1; sleep 0.2
for s in 1 2 3 4 5 6 7 8; do $X mousemove $((tw / 2 + 100 * s)) $((ty + 20 + 60 * s)); sleep 0.08; done
sleep 0.4; $X mouseup 1; sleep 1
ok "dragged out of the tile ($(fgeo $xlib)): round" '[ "$(shape $xlib $R)" = round ]'

# --- 200 resizes: no leak, still round ---
$X windowmove --sync $xlib 300 300; $X windowsize --sync $xlib 900 500; sleep 0.5
r0=$(rss)
for i in $(seq 100); do $X windowsize $xlib $((800 + i % 7 * 30)) $((450 + i % 5 * 20)); $X windowsize $xlib 900 500; done
sleep 1.5; r1=$(rss)
ok "200 resizes: still round" '[ "$(shape $xlib $R)" = round ]'
ok "200 resizes: top arcs still exact" '[ "$(tshape $xlib $R)" = round ]'
ok "200 resizes: xfwm4 RSS $r0 -> $r1 kB (growth < 3 MB)" '[ $((r1 - r0)) -lt 3072 ]'
ok "patched xfwm4 still running" 'kill -0 $WMPID'

# --- resize handles at the rounded corner ---
if [ -x "$EG" ]; then
    EDGE_GRAB_DEBUG=1 "$EG" 2>"$W/eg.log" & EGP=$!; PIDS="$PIDS $EGP"; sleep 0.6
    read fx fy fw fh <<<"$(fgeo $xlib)"
    # edge-grab samples on raw motion, which an absolute XTest warp does not make: wiggle relatively
    $X mousemove $((fx - 6)) $((fy + fh + 6)); sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.3
    $X mousedown 1; sleep 0.1
    for s in 1 2 3 4 5 6; do $X mousemove_relative -- -10 10; sleep 0.05; done
    sleep 0.3; $X mouseup 1; sleep 0.8
    read nx ny nw nh <<<"$(fgeo $xlib)"
    ok "edge-grab: drag from 6 px outside the bottom-left corner resizes ($fw x $fh -> $nw x $nh)" '[ "$nw" -gt "$fw" ] && [ "$nh" -gt "$fh" ]'
    ok "after the corner resize: round" '[ "$(shape $xlib $R)" = round ]'
    kill $EGP
else
    echo "FAIL edge-grab binary not found at $EG"; fails=$((fails+1))
fi
read fx fy fw fh <<<"$(fgeo $xlib)"
# a ring pixel of the bottom-right corner: row 8 up from the bottom, first kept column from the right
cut8=$(python3 -c "
r=$R; y=8; dy=r-(y+.5); print(max([x+1 for x in range(r) if (r-(x+.5))**2+dy*dy>r*r] or [0]))")
$X mousemove $((fx + fw - 1 - cut8)) $((fy + fh - 1 - 8)); sleep 0.3; $X mousedown 1; sleep 0.1
for s in 1 2 3 4 5; do $X mousemove $((fx + fw - 1 - cut8 + 12 * s)) $((fy + fh - 9 + 12 * s)); sleep 0.05; done
sleep 0.3; $X mouseup 1; sleep 0.8
read nx ny nw nh <<<"$(fgeo $xlib)"
ok "xfwm4's ring corner window resizes ($fw x $fh -> $nw x $nh)" '[ "$nw" -gt "$fw" ] && [ "$nh" -gt "$fh" ]'

# --- compositor on: the shape is the same ---
xfconf-query -c xfwm4 -p /general/use_compositing -s true; sleep 2
for c in $CL; do ok "compositor on, R8, $c: round" '[ "$(shape ${!c} $R)" = round ]'; done
xfconf-query -c xfwm4 -p /general/use_compositing -s false; sleep 1
ok "patched xfwm4 survived the whole run" 'kill -0 $WMPID'
# the deploy wrapper (xfwm4-patch/xfwm4-wrapper) starting the real patched binary on this display
mkdir -p "$W/wlib" "$W/wrun"; cp "$PATCHED" "$W/wlib/xfwm4"; dpkg-query -W -f='${Version}' xfwm4 > "$W/wlib/BUILT_FOR"
NFUA_XFWM4_DIR="$W/wlib" XDG_RUNTIME_DIR="$W/wrun" NFUA_XFWM4_NO_JOURNAL=1 "$ROOT/xfwm4-patch/xfwm4-wrapper" --replace >>"$W/wm-wrapper.log" 2>&1 &
WRP=$!; PIDS="$PIDS $WRP"; sleep 2.5
wmexe=$(for p in $(pgrep -u "$(id -u)" -x xfwm4); do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && readlink /proc/$p/exe; done | head -1)
ok "wrapper started the patched binary ($wmexe), argv0 xfwm4" '[ "$wmexe" = "$W/wlib/xfwm4" ]'
ok "under the wrapper: Xlib client round" '[ "$(shape $xlib $R)" = round ]'
WMPID=$(pgrep -u "$(id -u)" -x xfwm4 | while read p; do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && echo $p; done | head -1)

# --- zero-compositor fullscreen clear regression checks (no shifted desktop / double taskbar ghost) ---
python3 tests/fullscreenclear.py --backdrop
"$W/unpainted" normal 0 62 3836 2036 > "$W/u1.out" & U1P=$!; PIDS="$PIDS $U1P"
for i in $(seq 50); do grep -q ready "$W/u1.out" && break; sleep 0.1; done
u1=$(awk '{print $2}' "$W/u1.out"); sleep 0.4; $X windowactivate --sync $u1; sleep 0.3
setstate $u1 add FULLSCREEN
ok "uncomposited decorated -> _NET_WM_STATE_FULLSCREEN: full screen black, bit_gravity preserved" 'python3 tests/fullscreenclear.py --check-black $u1 > "$W/u1-chk.json"'
kill $U1P 2>/dev/null; wait $U1P 2>/dev/null || true

"$W/unpainted" fullscreen 0 0 3840 2160 > "$W/u2.out" & U2P=$!; PIDS="$PIDS $U2P"
for i in $(seq 50); do grep -q ready "$W/u2.out" && break; sleep 0.1; done
u2=$(awk '{print $2}' "$W/u2.out"); sleep 0.6
ok "uncomposited initial map _NET_WM_STATE_FULLSCREEN: full screen black, bit_gravity preserved" 'python3 tests/fullscreenclear.py --check-black $u2 > "$W/u2-chk.json"'
kill $U2P 2>/dev/null; wait $U2P 2>/dev/null || true

"$W/unpainted" normal 0 0 3840 2160 > "$W/u3.out" & U3P=$!; PIDS="$PIDS $U3P"
for i in $(seq 50); do grep -q ready "$W/u3.out" && break; sleep 0.1; done
u3=$(awk '{print $2}' "$W/u3.out"); sleep 0.4; $X windowactivate --sync $u3; sleep 0.3
python3 tests/fullscreenclear.py --strip-mwm $u3; sleep 0.4
$X windowmove --sync $u3 0 0; sleep 0.6
ok "uncomposited decorated -> MWM borderless full-monitor: full screen black, bit_gravity preserved" 'python3 tests/fullscreenclear.py --check-black $u3 > "$W/u3-chk.json"'
kill $U3P 2>/dev/null; wait $U3P 2>/dev/null || true
xsetroot -solid "$BG"

grep -iE "critical|segfault|assert" "$W/wm-patched.log" | head -3 > "$W/wm-errors.txt"
ok "no CRITICAL / assertion in the patched WM's log" '[ ! -s "$W/wm-errors.txt" ]'
ok "$ISO_LABEL" 'isolate_unchanged || { isolate_diff; false; }'
python3 - "$W/shots" <<'EOF2'
import cairo, os, sys
d = sys.argv[1]
rows = [(v + '-' + t, ('A stock (today)' if v == 'A' else 'C patched') + ', ' + ('light' if t[0] == 'L' else 'dark') + ', R' + t.lstrip('L'))
        for t in ('8', '12', 'L8', 'L12') for v in ('A', 'C')]
cols = ['1active', '2inactive', '3hover', '4pressed', '5maximized']
cw, ch, lw, pad = 480, 180, 210, 8
o = cairo.ImageSurface(cairo.FORMAT_RGB24, lw + len(cols) * (cw + pad), 30 + len(rows) * (ch + pad))
c = cairo.Context(o); c.set_source_rgb(1, 1, 1); c.paint(); c.set_source_rgb(0, 0, 0); c.select_font_face("Arial"); c.set_font_size(16)
for j, col in enumerate(cols):
    c.move_to(lw + j * (cw + pad), 20); c.show_text(col[1:] + (" (pointer on close)" if col[1:] in ("hover", "maximized") else ""))
for i, (key, label) in enumerate(rows):
    y = 30 + i * (ch + pad); c.set_source_rgb(0, 0, 0); c.move_to(4, y + ch / 2); c.show_text(label)
    for j, col in enumerate(cols):
        f = os.path.join(d, 'tr-%s-%s.png' % (key, col))
        if os.path.exists(f):
            c.set_source_surface(cairo.ImageSurface.create_from_png(f), lw + j * (cw + pad), y); c.paint()
o.write_to_png(os.path.join(d, 'topright-sheet.png'))
EOF2
echo "look sheet: $W/shots"
echo "$pass passed, $fails failed"
[ $fails = 0 ]

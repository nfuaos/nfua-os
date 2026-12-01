#!/bin/bash
# tests/compswitch.sh [workdir [binary]]: keep every window's VISIBLE size and place over a
# compositor switch (2026-11-20). Private 4K Xvfb + its own xfwm4 under a private D-Bus with its own
# runtime folder and its own XDG_CONFIG_HOME (the frames repo's tests/env.sh), so the compositor toggles
# here (xfconf use_compositing on the private bus) never reach the real xfconf. Test windows:
#   c1  Chromium-style stand-in (tests/csdwin chrome): keeps its X geometry, extents 32,32,20,64 <-> 0,
#       reacts 30 ms after the switch;   c2  the same, deleting the property instead of zeros, 16,16,0,16;
#   g1  GTK-style stand-in (csdwin gtk): the content keeps its size, the X window grows / shrinks;
#   v1  Chromium-style, vertically maximized: xfwm4's (it ends that state on any configure request, so
#       edge-grab never corrects it); xfwm4 itself refits its height to the new extents (visible y /
#       height kept), the horizontal margin is not kept (known limit);
#   s1  Chromium-style, active, placed so that its corrected frame is exactly the right half of the
#       work area (a Snap Assist rectangle): the correction must not be reported as a snap;
#   m1  Chromium-style, maximized / unmaximized outside a switch window and right after a switch;
#   real GTK3 CSD + xfwm4-framed GTK3 windows and, when installed, a real Chrome (throwaway profile):
#       they do not change their extents on a switch here, so they must stay exactly where they are.
# Checks: visible rect (X geometry minus _GTK_FRAME_EXTENTS) unchanged to the pixel after off, on, off,
# on; the extents really changed (else the test proves nothing); one correction per window per switch,
# none outside a switch window; geometry stable afterwards (no fighting); maximize / unmaximize never
# "corrected"; no snap line; the settings.json switch turns it off (and back on) without a restart.
# Never :0, never the real compositor; processes ended by pid after a DISPLAY check. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; G=$(realpath "${2:-$ROOT/edge-grab}"); FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
W=${1:-$(mktemp -d)}; mkdir -p "$W"; W=$(realpath "$W")
cc -O2 -Wall -o "$W/csdwin" "$ROOT/tests/csdwin.c" -lX11 -lXfixes || { echo "FAIL csdwin build"; exit 1; }
REAL_BUS=$DBUS_SESSION_BUS_ADDRESS; REAL_CFG=${XDG_CONFIG_HOME:-$HOME/.config}
source "$FR/env.sh" "$W" >/dev/null || exit 1
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
X=/usr/bin/xdotool
pass=0; fails=0
cleanup() {
    for p in $PIDS; do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p 2>/dev/null; done
    for p in $(pgrep -u "$(id -u)" -x "edge-grab|csdwin|python3|chrome"); do
        grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p 2>/dev/null; done
    "$FR/stop.sh" "$W"
}
trap cleanup EXIT
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }

# the compositor of THIS test's xfwm4 only: private bus, private config folder, hidden display
comp() {
    [ -n "$DBUS_SESSION_BUS_ADDRESS" ] && [ "$DBUS_SESSION_BUS_ADDRESS" != "$REAL_BUS" ] || { echo "FAIL not the private bus"; exit 1; }
    case "$XDG_CONFIG_HOME" in "$W"/*) ;; *) echo "FAIL config home $XDG_CONFIG_HOME is not the test's"; exit 1;; esac
    [ "$XDG_CONFIG_HOME" != "$REAL_CFG" ] || exit 1
    xfconf-query -c xfwm4 -p /general/use_compositing -s "$1"
}
cm_owner() { python3 - <<'EOF'
import ctypes, ctypes.util
x = ctypes.CDLL(ctypes.util.find_library("X11")); x.XOpenDisplay.restype = ctypes.c_void_p
x.XInternAtom.restype = ctypes.c_ulong; x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
x.XGetSelectionOwner.restype = ctypes.c_ulong; x.XGetSelectionOwner.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
d = x.XOpenDisplay(None); print(1 if x.XGetSelectionOwner(d, x.XInternAtom(d, b"_NET_WM_CM_S0", 0)) else 0)
EOF
}
wait_cm() { for i in $(seq 40); do [ "$(cm_owner)" = "$1" ] && return 0; sleep 0.1; done; return 1; }
# "x y w h" of the X window (root coordinates) and its extents "l r t b"
xgeo() { xwininfo -id "$1" | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/  Width:/{w=$2}/  Height:/{h=$2}END{print x, y, w, h}'; }
ext() { local e; e=$(xprop -id "$1" _GTK_FRAME_EXTENTS | sed -n 's/.*= //p' | tr -d ','); echo "${e:-0 0 0 0}"; }
vis() { local g e; g=($(xgeo "$1")); e=($(ext "$1")); echo "$((g[0]+e[0])) $((g[1]+e[2])) $((g[2]-e[0]-e[1])) $((g[3]-e[2]-e[3]))"; }
state() { xprop -id "$1" _NET_WM_STATE; }
start() {   # name mode x y w h l r t b delay
    "$W/csdwin" "$2" "$3" "$4" "$5" "$6" "$7" "$8" "$9" "${10}" "${11}" "$1" > "$W/$1.out" 2>"$W/$1.err" & PIDS="$PIDS $!"
    for i in $(seq 50); do grep -q ready "$W/$1.out" && break; sleep 0.1; done
    eval "$1=$(awk '{print $2}' "$W/$1.out")"
}
keeps() { grep -c "^keep $(printf '0x%x' "$1"):" "$W/eg.log"; }

comp true; wait_cm 1 || echo "note: compositor did not start"
ok "test compositor on (private xfwm4)" '[ "$(cm_owner)" = 1 ]'

SOCK=$W/snap.sock
python3 - "$SOCK" "$W/snap.txt" <<'EOF' & PIDS="$PIDS $!"
import os, socket, sys
p, out = sys.argv[1], sys.argv[2]
os.chdir(os.path.dirname(p))
s = socket.socket(socket.AF_UNIX); s.bind(os.path.basename(p)); s.listen(8)
open(out, "w").close()
while True:
    c, _ = s.accept(); data = c.recv(4096); c.close()
    with open(out, "a") as f: f.write(data.decode())
EOF
EDGE_GRAB_SNAP_SOCKET=$SOCK EDGE_GRAB_DEBUG=1 "$G" 2>"$W/eg.log" & EG=$!; PIDS="$PIDS $EG"
sleep 0.4
start c1 chrome    300  200 900 600 32 32 20 64 30
start c2 chromedel 1400 200 900 600 16 16 0 16 0
start g1 gtk       2500 200 900 600 20 20 20 20 10
start v1 chrome    300 1000 700 500 16 16 16 16 30
start m1 chrome   1400 1000 900 500 16 16 16 16 500
# s1: visible rect = the right half of the work area (frame = visible plus the margin while composited)
start s1 chrome   1920    0 1920 2160 16 16 0 16 30
python3 /dev/stdin "$W/gcsd" 1100 900 300 200 csd <<'EOF' >/dev/null 2>&1 & PIDS="$PIDS $!"
import os, sys
assert int(os.environ["DISPLAY"][1:].split(".")[0]) >= 100
import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk
w = Gtk.Window(title=os.path.basename(sys.argv[1])); w.move(int(sys.argv[2]), int(sys.argv[3]))
w.set_default_size(int(sys.argv[4]), int(sys.argv[5]))
if sys.argv[6] == "csd":
    hb = Gtk.HeaderBar(title="gcsd"); hb.set_show_close_button(True); w.set_titlebar(hb)
w.add(Gtk.Label(label="x")); w.show_all(); Gtk.main()
EOF
CHROME=$(command -v google-chrome || command -v google-chrome-canary || command -v chromium)
if [ -n "$CHROME" ]; then
    "$CHROME" --user-data-dir="$W/chrome" --no-first-run --no-default-browser-check --password-store=basic \
        --disable-gpu --window-position=100,600 --window-size=500,300 about:blank >"$W/chrome.log" 2>&1 & PIDS="$PIDS $!"
fi
sleep 2
for i in $(seq 80); do gcsd=$($X search --name '^gcsd$' | head -1); [ -n "$gcsd" ] && break; sleep 0.1; done
rchrome=
if [ -n "$CHROME" ]; then
    for i in $(seq 100); do
        for w in $($X search --class 'chrom' 2>/dev/null); do
            xprop -id "$w" _GTK_FRAME_EXTENTS | grep -q = && xwininfo -id "$w" | grep -q IsViewable && rchrome=$w && break
        done
        [ -n "$rchrome" ] && break; sleep 0.1
    done
fi
python3 "$ROOT/tests/wmstate.py" "$v1" add vert; sleep 0.5
$X windowactivate "$s1"; sleep 0.5
ok "stand-ins mapped (c1 c2 g1 v1 m1 s1 gtk-csd${rchrome:+ chrome})" '[ -n "$c1$c2$g1$v1$m1$s1" ] && [ -n "$gcsd" ]'
ok "v1 vertically maximized" 'state $v1 | grep -q MAXIMIZED_VERT'
ok "c1 composited extents 32 32 20 64" '[ "$(ext $c1)" = "32 32 20 64" ]'
ALL="c1 c2 g1 v1 s1 m1 gcsd${rchrome:+ rchrome}"
declare -A V0 X0
for n in $ALL; do V0[$n]=$(vis ${!n}); X0[$n]=$(xgeo ${!n}); done
echo "start: $(for n in $ALL; do echo -n "$n=[${V0[$n]}] "; done)"
sleep 3.5          # nothing pending from the start

n_switch=0
switch() {   # on|off: toggle, then check every window
    local want=$([ "$1" = on ] && echo true || echo false) st=$([ "$1" = on ] && echo 1 || echo 0)
    local before; before=$(wc -l < "$W/eg.log")
    comp "$want"; n_switch=$((n_switch + 1))
    ok "switch $n_switch: compositor $1 (selection owner $st)" 'wait_cm $st'
    sleep 1.2
    local e1 ew; e1=$(ext $c1); ew=$([ "$1" = on ] && echo "32 32 20 64" || echo "0 0 0 0")
    ok "switch $n_switch: c1 extents changed ($e1)" '[ "$e1" = "$ew" ]'
    for n in c1 c2 g1 s1 m1; do
        ok "switch $n_switch ($1): $n visible rect kept [$(vis ${!n})]" '[ "$(vis ${!n})" = "${V0[$n]}" ]'
    done
    local vv=($(vis $v1)) v0=(${V0[v1]})
    ok "switch $n_switch ($1): v1 (vertically maximized) visible y / height kept by xfwm4 [${vv[*]}]" '[ "${vv[1]} ${vv[3]}" = "${v0[1]} ${v0[3]}" ]'
    ok "switch $n_switch ($1): v1 still vertically maximized" 'state $v1 | grep -q MAXIMIZED_VERT'
    for n in gcsd${rchrome:+ rchrome}; do
        ok "switch $n_switch ($1): $n (extents unchanged by the app) untouched [$(xgeo ${!n})]" '[ "$(xgeo ${!n})" = "${X0[$n]}" ]'
    done
    local per; per=$(tail -n +$((before + 1)) "$W/eg.log" | grep -o '^keep 0x[0-9a-f]*' | sort | uniq -c | awk '$1 > 1' | wc -l)
    ok "switch $n_switch ($1): at most one correction per window" '[ "$per" = 0 ]'
    local nk; nk=$(tail -n +$((before + 1)) "$W/eg.log" | grep -c '^keep 0x')
    ok "switch $n_switch ($1): corrections logged ($nk)" '[ "$nk" -ge 4 ]'
    ok "switch $n_switch ($1): v1 never corrected" '! tail -n +$((before + 1)) "$W/eg.log" | grep -q "^keep $(printf 0x%x $v1):"'
    # stable afterwards: nothing moves any more once the switch window is over
    local s1v; s1v=$(for n in $ALL; do xgeo ${!n}; done | md5sum)
    sleep 2.6
    ok "switch $n_switch ($1): geometry stable afterwards (no fighting)" '[ "$(for n in $ALL; do xgeo ${!n}; done | md5sum)" = "$s1v" ]'
}
switch off
switch on
switch off
switch on
ok "no Snap Assist line for the corrections (s1 frame landed on the right half)" '[ ! -s "$W/snap.txt" ]'
ok "s1 frame was on the right-half tile while uncomposited (the snap case was real)" 'grep -q "^keep $(printf 0x%x $s1):.* -> 1920,0 1920x2160" "$W/eg.log"'

# maximize / unmaximize outside a switch window: the stand-in drops / restores its extents, never corrected
k0=$(keeps $m1); xm0=$(xgeo $m1)
python3 "$ROOT/tests/wmstate.py" "$m1" add both; sleep 1
ok "m1 maximized, extents dropped ($(ext $m1))" 'state $m1 | grep -q MAXIMIZED_HORZ && [ "$(ext $m1)" = "0 0 0 0" ]'
ok "m1 maximized: frame is the work area [$(xgeo $m1)]" '[ "$(xgeo $m1)" = "0 0 3840 2160" ]'
python3 "$ROOT/tests/wmstate.py" "$m1" remove both; sleep 1
ok "m1 unmaximized, extents back ($(ext $m1))" '[ "$(ext $m1)" = "16 16 16 16" ]'
ok "m1 unmaximize restored by xfwm4 [$(xgeo $m1)] = [$xm0]" '[ "$(xgeo $m1)" = "$xm0" ]'
ok "m1 maximize / unmaximize never corrected" '[ "$(keeps $m1)" = "$k0" ]'
# maximize right after a switch (m1 reacts to the switch only 500 ms later): no correction, stays maximized
k0=$(keeps $m1)
comp false; python3 "$ROOT/tests/wmstate.py" "$m1" add both; sleep 1.5
ok "maximize right after a switch: m1 not corrected, still maximized [$(xgeo $m1)]" '[ "$(keeps $m1)" = "$k0" ] && [ "$(xgeo $m1)" = "0 0 3840 2160" ]'
python3 "$ROOT/tests/wmstate.py" "$m1" remove both; sleep 3.5
comp true; wait_cm 1; sleep 3.5

# the setting: off in the test's settings.json -> nothing corrected; back on -> corrected again (no restart)
mkdir -p "$XDG_CONFIG_HOME/nfua/edge-grab"
echo '{ "keep_size_on_compositor_switch": false }' > "$XDG_CONFIG_HOME/nfua/edge-grab/settings.json"
before=$(wc -l < "$W/eg.log"); c1v=$(vis $c1)
comp false; wait_cm 0; sleep 1.5
ok "setting off: no correction" '[ "$(tail -n +$((before + 1)) "$W/eg.log" | grep -c "^keep 0x")" = 0 ] && grep -q "size keeping off" "$W/eg.log"'
ok "setting off: c1 visible rect changes as the app does it [$(vis $c1)]" '[ "$(vis $c1)" != "$c1v" ]'
echo '{ "keep_size_on_compositor_switch": true }' > "$XDG_CONFIG_HOME/nfua/edge-grab/settings.json"
c1v=$(vis $c1); comp true; wait_cm 1; sleep 1.5
ok "setting back on (no restart): c1 visible rect kept [$(vis $c1)]" '[ "$(vis $c1)" = "$c1v" ]'
ok "edge-grab still running" 'kill -0 $EG'
echo "log: $W/eg.log"
echo "$pass passed, $fails failed"
[ $fails = 0 ]

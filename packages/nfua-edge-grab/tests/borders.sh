#!/bin/bash
# tests/borders.sh [workdir [binary]]: no invisible borders (2026-11-20). edge-grab takes
# _GTK_FRAME_EXTENTS out of the root _NET_SUPPORTED, so Chrome (custom frame, throwaway profile) and GTK3
# CSD windows draw no invisible shadow margin. Private 4K Xvfb + its own xfwm4 under a private D-Bus with
# its own runtime folder and XDG_CONFIG_HOME (the frames repo's tests/env.sh); compositor toggles only there.
# Checks: the atom is out while edge-grab runs (also after compositor toggles and an xfwm4 restart) and
# back when it quits or the setting is off; a Chrome window opened before keeps its 44 px margin until
# its next maximize / unmaximize, then gets the plain frame; a Chrome window opened after has the plain
# frame (extents = Chrome's 10 px frame, painted opaque to the X edge: alpha checked with tests/winpix)
# and keeps its geometry and extents through off / on; a GTK3 CSD window opens without extents; xfwm4
# still maximizes (both / vertical) and restores it; pictures in $W/shots. Needs google-chrome (else the
# Chrome checks are skipped). Never :0, never the real compositor, processes ended by pid after a DISPLAY
# check. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; G=$(realpath "${2:-$ROOT/edge-grab}"); FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
W=${1:-$(mktemp -d)}; mkdir -p "$W/shots"; W=$(realpath "$W")
cc -O2 -Wall -o "$W/winpix" "$ROOT/tests/winpix.c" -lX11 || { echo "FAIL winpix build"; exit 1; }
REAL_BUS=$DBUS_SESSION_BUS_ADDRESS
source "$FR/env.sh" "$W" >/dev/null || exit 1
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
pass=0; fails=0; PIDS=
cleanup() {
    for p in $PIDS; do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p 2>/dev/null; done
    for p in $(pgrep -u "$(id -u)" -x "edge-grab|python3|chrome|xfwm4"); do
        grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p 2>/dev/null; done
    "$FR/stop.sh" "$W"
}
trap cleanup EXIT
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
comp() {
    [ -n "$DBUS_SESSION_BUS_ADDRESS" ] && [ "$DBUS_SESSION_BUS_ADDRESS" != "$REAL_BUS" ] || { echo "FAIL not the private bus"; exit 1; }
    case "$XDG_CONFIG_HOME" in "$W"/*) ;; *) echo "FAIL config home $XDG_CONFIG_HOME is not the test's"; exit 1;; esac
    xfconf-query -c xfwm4 -p /general/use_compositing -s "$1"; sleep 2
}
has() { python3 "$ROOT/tests/netsupported.py" has _GTK_FRAME_EXTENTS; }
wait_has() { for i in $(seq 30); do [ "$(has)" = "$1" ] && return 0; sleep 0.1; done; return 1; }
xgeo() { xwininfo -id "$1" | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/  Width:/{w=$2}/  Height:/{h=$2}END{print x, y, w, h}'; }
ext() { local e; e=$(xprop -id "$1" _GTK_FRAME_EXTENTS | sed -n 's/.*= //p' | tr -d ','); echo "${e:-none}"; }
byname() { for w in $(xprop -root _NET_CLIENT_LIST 2>/dev/null | grep '#' | cut -d# -f2 | tr ',' ' '); do xprop -id "$w" WM_NAME | grep -q "\"$1" && echo "$w" && return; done; }
CHROME=$(command -v google-chrome)
chrome() {   # name x y (logical px; the test session runs at scale 2)
    "$CHROME" --user-data-dir="$W/$1" --no-first-run --no-default-browser-check --password-store=basic \
        --window-position="$2,$3" --window-size=600,400 "data:text/html,<title>$1</title>" >"$W/$1.log" 2>&1 & PIDS="$PIDS $!"
    for i in $(seq 150); do w=$(byname "$1 - "); [ -n "$w" ] && xprop -id "$w" _GTK_FRAME_EXTENTS | grep -q = && break; sleep 0.1; done
    sleep 1.5; eval "$1=$(byname "$1 - ")"
}
gtkcsd() {
    python3 /dev/stdin "$1" "$2" "$3" <<'EOF' >/dev/null 2>&1 & PIDS="$PIDS $!"
import os, sys
assert int(os.environ["DISPLAY"][1:].split(".")[0]) >= 100
import gi; gi.require_version("Gtk", "3.0"); from gi.repository import Gtk
w = Gtk.Window(title=sys.argv[1]); w.move(int(sys.argv[2]), int(sys.argv[3])); w.set_default_size(500, 250)
hb = Gtk.HeaderBar(title=sys.argv[1]); hb.set_show_close_button(True); w.set_titlebar(hb)
w.add(Gtk.Label(label="GTK3 CSD")); w.show_all(); Gtk.main()
EOF
    for i in $(seq 50); do [ -n "$(byname "$1")" ] && break; sleep 0.1; done; sleep 0.5
}
shot() { python3 "$ROOT/tests/shot.py" "$W/shots/$1.png"; }
xsetroot -mod 2 2 -fg '#3a6ea5' -bg '#3a6ea5'
comp true
ok "xfwm4 lists _GTK_FRAME_EXTENTS before edge-grab runs" '[ "$(has)" = 1 ]'
[ -n "$CHROME" ] && chrome P 60 60
gtkcsd gold 60 600; gold=$(byname gold)
ok "GTK3 CSD window opened before: has a shadow margin ($(ext $gold))" '[ "$(ext $gold)" != none ]'
[ -n "$CHROME" ] && ok "Chrome opened before: 44 px shadow margin ($(ext $P))" '[ "$(ext $P)" = "44 44 38 50" ]'
shot before-on

EDGE_GRAB_DEBUG=1 "$G" 2>"$W/eg.log" & EG=$!; PIDS="$PIDS $EG"
ok "edge-grab takes _GTK_FRAME_EXTENTS out of _NET_SUPPORTED" 'wait_has 0'
[ -n "$CHROME" ] && chrome Q 1000 60
gtkcsd gnew 1000 600; gnew=$(byname gnew)
ok "GTK3 CSD window opened after: no margin ($(ext $gnew))" '[ "$(ext $gnew)" = none ]'
if [ -n "$CHROME" ]; then
    ok "Chrome opened after: plain frame ($(ext $Q))" '[ "$(ext $Q)" = "10 10 10 10" ]'
    a=$("$W/winpix" $Q row 400 0 3)
    ok "Chrome opened after: painted opaque to its X edge ($a)" 'echo "$a" | grep -q "^0-.:ff"'
    q0=$(xgeo $Q)
fi
shot after-on
for st in false true false true; do
    comp $st
    ok "compositor $st: atom still out" '[ "$(has)" = 0 ]'
    [ -n "$CHROME" ] && ok "compositor $st: Chrome Q geometry [$(xgeo $Q)] and extents ($(ext $Q)) unchanged" '[ "$(xgeo $Q)" = "$q0" ] && [ "$(ext $Q)" = "10 10 10 10" ]'
    [ $st = false ] && [ "$(ls $W/shots | grep -c after-off)" = 0 ] && shot after-off
done
if [ -n "$CHROME" ]; then
    python3 "$ROOT/tests/wmstate.py" $P add both; sleep 1.5
    ok "xfwm4 maximizes the old Chrome window [$(xgeo $P)]" '[ "$(xgeo $P)" = "0 0 3840 2160" ]'
    python3 "$ROOT/tests/wmstate.py" $P remove both; sleep 1.5
    ok "old Chrome window after maximize / unmaximize: plain frame ($(ext $P))" '[ "$(ext $P)" = "10 10 10 10" ]'
    python3 "$ROOT/tests/wmstate.py" $Q add both; sleep 1.5
    ok "xfwm4 maximizes Chrome Q [$(xgeo $Q)]" '[ "$(xgeo $Q)" = "0 0 3840 2160" ]'
    python3 "$ROOT/tests/wmstate.py" $Q remove both; sleep 1.5
    ok "xfwm4 restores Chrome Q [$(xgeo $Q)]" '[ "$(xgeo $Q)" = "$q0" ]'
    python3 "$ROOT/tests/wmstate.py" $Q add vert; sleep 1.5
    g=($(xgeo $Q)); e=($(ext $Q))
    ok "xfwm4 vertically maximizes Chrome Q: visible y / height = work area [frame ${g[*]}, extents ${e[*]}]" 'xprop -id $Q _NET_WM_STATE | grep -q MAXIMIZED_VERT && [ "$((g[1] + e[2])) $((g[3] - e[2] - e[3]))" = "0 2160" ]'
    python3 "$ROOT/tests/wmstate.py" $Q remove vert; sleep 1.5
    shot after-max-restore
fi
# xfwm4 restart: it writes the full list again; edge-grab takes the atom out again
xfwm4 --replace >"$W/xfwm4-2.log" 2>&1 & X2=$!; PIDS="$PIDS $X2"; sleep 2.5
ok "xfwm4 restarted (new pid $X2 running)" 'kill -0 $X2'
ok "after the xfwm4 restart the atom is out again" 'wait_has 0'
ok "edge-grab saw the rewrite (log)" '[ "$(grep -c "taken out of _NET_SUPPORTED" "$W/eg.log")" -ge 2 ]'
# the setting: off -> back in at the next compositor switch; on -> out again
mkdir -p "$XDG_CONFIG_HOME/nfua/edge-grab"
echo '{ "no_invisible_borders": false }' > "$XDG_CONFIG_HOME/nfua/edge-grab/settings.json"
comp false
ok "setting off: atom back after the next compositor switch" 'wait_has 1'
echo '{ "no_invisible_borders": true }' > "$XDG_CONFIG_HOME/nfua/edge-grab/settings.json"
comp true
ok "setting on again: atom out" 'wait_has 0'
kill $EG; sleep 0.5
ok "edge-grab quit: atom back as xfwm4 wrote it" 'wait_has 1'
python3 "$ROOT/tests/netsupported.py" has _NET_WM_STATE > "$W/state.has"
ok "rest of _NET_SUPPORTED intact (_NET_WM_STATE listed)" '[ "$(cat "$W/state.has")" = 1 ]'
echo "pictures: $W/shots"
echo "$pass passed, $fails failed"
[ $fails = 0 ]

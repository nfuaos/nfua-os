#!/bin/bash
# Alt access keys with real key presses under both layouts (us and ua as the active group), inside
# the shared harness (nfua_hidden: private Xvfb + xfwm4, private D-Bus + runtime folder, throwaway HOME).
# Keys go to the private display only, as keydown/keyup (no `xdotool key`).
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import libpath; print(libpath.LIB)' "$PWD") && export NFUA_COMMON   # the shared library (libpath.py: the ONE lookup)
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
if [ -z "${W:-}" ]; then
    nfua_hidden --app nfua-eventviewer --scale 0 --screen 1600x1000 --timeout 120 -- bash "$PWD/tests/hidden_alt_layouts.sh"
    exit $?
fi
case "$DISPLAY" in :0|:0.0|"") echo "refusing: not a private display"; exit 2;; esac
ROOT=$PWD
export QT_QPA_PLATFORM=xcb LANG=uk_UA.UTF-8 LC_ALL=uk_UA.UTF-8
export NFUA_EVENTVIEWER_CONFIG=$W/viewer.json NFUA_EVENTVIEWER_DATA=$W/data
X=/usr/bin/xdotool
P=0; F=0
ok()  { echo "ok   $*"; P=$((P+1)); }
bad() { echo "FAIL $*"; F=$((F+1)); }
python3 $ROOT/eventviewer.py system > $W/viewer.log 2>&1 & V=$!
for _ in $(seq 100); do WID=$($X search --pid $V --onlyvisible --name "Event Viewer" 2>/dev/null | head -1); [ -n "$WID" ] && break; sleep 0.2; done
[ -n "$WID" ] && ok "viewer window up" || bad "no viewer window"
sleep 1
popup() { $X search --pid $V --onlyvisible "" 2>/dev/null | while read w; do [ "$w" != "$WID" ] && echo $w; done | head -1; }
press() { $X keydown "$@"; for k in $(printf "%s\n" "$@" | tac); do $X keyup $k; done; }
for grp in 0 1; do
    [ $grp = 0 ] && setxkbmap -layout us,ua || setxkbmap -layout ua,us   # first group is the active one
    $X windowactivate --sync $WID 2>/dev/null; $X windowfocus --sync $WID; sleep 0.3
    K=$([ $grp = 0 ] && echo a || echo Cyrillic_ef)       # the same physical key
    press alt $K; sleep 0.6
    M=$(popup)
    name=$([ $grp = 0 ] && echo us || echo ua)
    [ -n "$M" ] && ok "Alt+A opens the Action menu with the $name layout active" || bad "Alt+A did nothing with the $name layout"
    press Escape; sleep 0.2; press Escape; sleep 0.3
done
kill $V 2>/dev/null; wait $V 2>/dev/null
grep -q Traceback $W/viewer.log && bad "traceback in the viewer" || ok "no tracebacks"
echo; echo "$P/$((P+F)) checks passed"
[ $F = 0 ]

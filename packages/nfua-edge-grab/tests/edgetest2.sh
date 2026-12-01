# run on the display tests/hidden-env.sh started (DISPLAY already set)
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac; X=/usr/bin/xdotool
mpv --no-config --vo=x11 --force-window=yes --geometry=1000x600+800+400 --keepaspect-window=no av://lavfi:testsrc >/dev/null 2>&1 & A=$!; sleep 1.5
# B on top, covering the area just right of A's right edge
mpv --no-config --vo=x11 --force-window=yes --geometry=600x400+1802+600 --keepaspect-window=no av://lavfi:testsrc >/dev/null 2>&1 & B=$!; sleep 1.5
EDGE_GRAB_DEBUG=1 "$(dirname "$(realpath "$0")")"/../edge-grab 2>eg2.log & EG=$!; sleep 0.4
$X mousemove 1804 700; sleep 0.05; $X mousemove_relative 0 1; sleep 0.2
echo "zone covered by B (expect IsUnMapped): $(xwininfo -name edge-grab | grep 'Map State')"
$X mousemove 1804 450; sleep 0.05; $X mousemove_relative 0 1; sleep 0.2
echo "free zone above B (expect IsViewable): $(xwininfo -name edge-grab | grep 'Map State')"
t0=$(ps -o cputime= -p $EG); s=$(date +%s.%N)
for i in $(seq 400); do $X mousemove_relative 3 0; $X mousemove_relative -- -3 0; done
echo "800 moves in $(echo "$(date +%s.%N) - $s" | bc) s; edge-grab CPU $t0 -> $(ps -o cputime= -p $EG), RSS $(ps -o rss= -p $EG) KB"
for p in $A $B; do w=$($X search --pid $p | tail -1); echo "$p: $($X getwindowgeometry $w | tr "\n" " ")"; done; xprop -id $($X search --pid $A | tail -1) _NET_WM_ALLOWED_ACTIONS _NET_WM_WINDOW_TYPE _NET_WM_STATE; kill $EG $A $B

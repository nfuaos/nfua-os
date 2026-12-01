# run on the display tests/hidden-env.sh started (DISPLAY already set)
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
X=/usr/bin/xdotool
mpv --no-config --vo=x11 --force-window=yes --geometry=1000x600+800+400 --auto-window-resize=no --keepaspect-window=no av://lavfi:testsrc >/dev/null 2>&1 & echo $! > mpvt.pid
sleep 2
EDGE_GRAB_DEBUG=1 "$(dirname "$(realpath "$0")")"/../edge-grab 2>eg.log & echo $! > eg.pid
sleep 0.5
w=$($X search --pid $(cat mpvt.pid) | tail -1)
geo() { $X getwindowgeometry $w | tr '\n' ' '; echo; }
xprop -id $w _NET_FRAME_EXTENTS; geo
fx=$(xwininfo -id $(xwininfo -id $w -tree | awk '/Parent window id/{print $4}') | awk '/Absolute upper-left X/{print $4}')
fw=$(xwininfo -id $(xwininfo -id $w -tree | awk '/Parent window id/{print $4}') | awk '/Width/{print $2}')
echo frame x=$fx w=$fw
right=$((fx+fw))
# pointer 3 px outside the right frame edge, mid height
$X mousemove $((right+3)) 700; sleep 0.1; $X mousemove_relative 1 0; sleep 0.2
xwininfo -name edge-grab | grep -E 'Absolute|Width|Height|Map State'
$X mousedown 1; sleep 0.2; for i in 1 2 3 4 5; do $X mousemove_relative 20 0; sleep 0.05; done; $X mouseup 1; sleep 0.3
echo after right drag:; geo
# bottom-left corner, 5 px outside
bl_y=$(( $(xwininfo -id $(xwininfo -id $w -tree | awk '/Parent window id/{print $4}') | awk '/Absolute upper-left Y/{print $4}') + $(xwininfo -id $(xwininfo -id $w -tree | awk '/Parent window id/{print $4}') | awk '/Height/{print $2}') ))
$X mousemove $((fx-5)) $((bl_y+5)); sleep 0.05; $X mousemove_relative 0 -1; sleep 0.2
$X mousedown 1; sleep 0.2; $X mousemove_relative -- -50 50; sleep 0.1; $X mousemove_relative -- -50 50; sleep 0.1; $X mouseup 1; sleep 0.3
echo after bottom-left drag:; geo
# 16 px outside (beyond the 13 px zone at 200 %): nothing should happen
$X mousemove $((fx-16)) 700; sleep 0.05; $X mousemove_relative 0 -1; sleep 0.2
xwininfo -name edge-grab | grep 'Map State'
ps -o rss=,cputime= -p $(cat eg.pid)
kill $(cat eg.pid) $(cat mpvt.pid)

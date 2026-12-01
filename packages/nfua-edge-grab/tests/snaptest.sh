# Snap behaviours on a private Xvfb + xfwm4. Usage: source hidden-env.sh first (sets DISPLAY).
export NFUA_SHELL_SCALE_DEFAULT=${NFUA_SHELL_SCALE_DEFAULT:-2}   # zones as at 200 % on the 4K test screen (no scale file here; Wave B2)
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
X=/usr/bin/xdotool; G=$(dirname "$0")/../edge-grab
fails=0; ok() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails+1)); fi; }
newwin() { mpv --no-config --vo=x11 --force-window=yes --geometry=1000x600+800+600 --keepaspect-window=no av://lavfi:testsrc >/dev/null 2>&1 & M=$!; sleep 1.5; W=$($X search --pid $M | tail -1); F=$(xwininfo -id $W -tree | awk '/Parent window id/{print $4}'); }
fgeo() { xwininfo -id $F | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/Width/{w=$2}/Height/{h=$2}END{print x, y, w, h}'; }
state() { xprop -id $W _NET_WM_STATE; }
at() { $X mousemove $1 $2; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.15; }
drag() { $X mousedown 1; sleep 0.15; for i in $(seq 8); do $X mousemove_relative -- $(( $1 / 8 )) $(( $2 / 8 )); sleep 0.04; done; sleep 0.2; }
EDGE_GRAB_DEBUG=1 $G 2>eg-snap.log & EG=$!; sleep 0.4
read SW SH < <($X getdisplaygeometry)

newwin; read fx fy fw fh < <(fgeo); echo "window frame $fx $fy $fw $fh"
# 1. top edge (zone 3 px above the frame) dragged to the screen top -> preview, then vertical maximize
at $((fx + fw/2)) $((fy - 3)); drag 0 -$((fy + 50))
ok "preview shown at top" '[ "$(xwininfo -name edge-grab-preview | grep -c IsViewable)" = 1 ]'
$X mouseup 1; sleep 0.4
ok "top edge -> MAXIMIZED_VERT" 'state | grep -q MAXIMIZED_VERT'
ok "not horizontally maximized" '! state | grep -q MAXIMIZED_HORZ'
read gx gy gw gh < <(fgeo); ok "full height, same x/width ($gx $gy $gw $gh)" '[ $gy -le 1 ] && [ $gh -ge $((SH-2)) ] && [ $gx = $fx ] && [ $gw = $fw ]'
ok "preview hidden" '! xwininfo -name edge-grab-preview | grep -q IsViewable'
# 2. drag by the title bar -> height restored
at $((gx + 300)) $((gy + 30)); drag 200 400; $X mouseup 1; sleep 0.4
read hx hy hw hh < <(fgeo); echo "  after title drag: $hx $hy $hw $hh $(state)"; ok "title drag restores height ($hh vs $fh)" '[ $hh = $fh ] && ! state | grep -q MAXIMIZED_VERT'
# 3. double-click the top zone toggles
read fx fy fw fh < <(fgeo); at $((fx + fw/2)) $((fy - 3)); $X click --repeat 2 --delay 120 1; sleep 0.5
ok "double-click top edge -> MAXIMIZED_VERT" 'state | grep -q MAXIMIZED_VERT'
read fx fy fw fh < <(fgeo); at $((fx + fw/2)) $((fy + fh + 3)); $X click --repeat 2 --delay 120 1; sleep 0.5
ok "double-click bottom edge again -> restored" '! state | grep -q MAXIMIZED_VERT'
# 4. bottom edge on xfwm4's own 2 px border dragged to the screen bottom
read fx fy fw fh < <(fgeo); at $((fx + fw/2)) $((fy + fh - 1)); drag 0 $((SH - fy - fh + 60)); $X mouseup 1; sleep 0.4
ok "bottom border -> MAXIMIZED_VERT" 'state | grep -q MAXIMIZED_VERT'
# 5. top edge dragged but released lower -> plain resize, no maximize
at $((fx + 400)) $((fy + 30)); drag 0 300; $X mouseup 1; sleep 0.4
read fx fy fw fh < <(fgeo); at $((fx + fw/2)) $((fy - 3)); drag 0 -100; $X mouseup 1; sleep 0.4
ok "short top resize stays normal" '! state | grep -q MAXIMIZED_VERT'
# 5b. top of the title bar (2 px inside the frame) dragged to the screen top -> vertical maximize
at $((fx + 300)) $((fy + 30)); $X mousedown 1; sleep 0.1; $X mousemove $((SW/2)) $((SH/2)); sleep 0.05; $X mousemove_relative 0 1; sleep 0.2; $X mouseup 1; sleep 0.4
read fx fy fw fh < <(fgeo); at $((fx + fw/2)) $((fy + 2)); drag 0 -$((fy + 50))
ok "title-bar top band shows preview" '[ "$(xwininfo -name edge-grab-preview | grep -c IsViewable)" = 1 ]'
$X mouseup 1; sleep 0.4
ok "title-bar top band -> MAXIMIZED_VERT" 'state | grep -q MAXIMIZED_VERT'
# 5c. 16 px into the title bar (below the 13 px band at 200 %) is still a move (window keeps its height)
at $((fx + 300)) $((fy + 30)); drag 200 400; $X mouseup 1; sleep 0.4
read fx fy fw fh < <(fgeo); h0=$fh; at $((fx + fw/2)) $((fy + 16)); drag 0 120; $X mouseup 1; sleep 0.4
read gx gy gw gh < <(fgeo); ok "16 px into the title moves ($gy vs $fy, h $gh vs $h0)" '[ $gh = $h0 ] && [ $gy -gt $fy ]'
# 6. move snapping (xfwm4 tile_on_move): left edge = left half, top-left corner = quarter, top = maximize
read fx fy fw fh < <(fgeo); at $((fx + 300)) $((fy + 30)); $X mousedown 1; sleep 0.1; $X mousemove 1 $((SH/2)); sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.3; $X mouseup 1; sleep 0.4
read gx gy gw gh < <(fgeo); ok "left edge -> left half ($gx $gy $gw $gh)" '[ $gx -le 1 ] && [ $gw -ge $((SW/2-4)) ] && [ $gw -le $((SW/2+4)) ] && [ $gh -ge $((SH-4)) ]'
at $((gx + 300)) $((gy + 30)); drag 600 0; $X mouseup 1; sleep 0.3
read fx fy fw fh < <(fgeo); ok "dragged out of the half -> old size ($fw x $fh)" '[ $fw -lt $((SW/2-100)) ]'
at $((fx + 300)) $((fy + 30)); $X mousedown 1; sleep 0.1; $X mousemove 1 1; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- -1 -1; sleep 0.3; $X mouseup 1; sleep 0.4
read gx gy gw gh < <(fgeo); ok "top-left corner -> quarter ($gx $gy $gw $gh)" '[ $gx -le 1 ] && [ $gy -le 1 ] && [ $gw -le $((SW/2+4)) ] && [ $gh -le $((SH/2+4)) ]'
at $((gx + 300)) $((gy + 30)); $X mousedown 1; sleep 0.1; $X mousemove $((SW/2)) 1; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.3; $X mouseup 1; sleep 0.4
ok "top centre -> maximized" 'state | grep -q MAXIMIZED_HORZ && state | grep -q MAXIMIZED_VERT'
kill $EG $M; echo "fails=$fails"

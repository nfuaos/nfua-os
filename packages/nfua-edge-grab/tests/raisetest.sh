#!/bin/bash
# tests/raisetest.sh <workdir> [binary]: a click or a drag in the resize zone of a window that lies
# behind another one brings it to the front and focuses it (like pressing a real border).
# Private 4K Xvfb + throwaway xfwm4 with the real theme/settings (the frames repo's env), never :0.
W=$1; G=$(realpath "${2:-$(dirname "$0")/../edge-grab}"); mkdir -p "$W"
FR=${NFUA_FRAMES_DIR:-$(dirname "$(dirname "$(dirname "$(realpath "$0")")")")/nfua-frames}/tests
source "$FR/env.sh" "$W" >/dev/null || exit 1
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
X=/usr/bin/xdotool; WIN=$FR/win.py; fails=0
ok() { if eval "$2"; then echo "PASS $1"; else echo "FAIL $1"; fails=$((fails+1)); fi; }
python3 $WIN "Back window" 300 200 500 400 folder 2>/dev/null & echo $! >> "$W/pids"; sleep 1
python3 $WIN "Front window" 500 300 500 400 folder 2>/dev/null & echo $! >> "$W/pids"; sleep 1.5
EDGE_GRAB_DEBUG=1 "$G" 2>"$W/eg.log" & echo $! >> "$W/pids"; sleep 0.5
A=$($X search --name '^Back window$' | tail -1); B=$($X search --name '^Front window$' | tail -1)
active() { xprop -root _NET_ACTIVE_WINDOW | awk '{print $5}' | tr -d ,; }
top() { xprop -root _NET_CLIENT_LIST_STACKING | awk '{print $NF}'; }
is() { [ $(( $1 )) = $(( $2 )) ]; }
geo() { xwininfo -id $1 | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/Width/{w=$2}/Height/{h=$2}END{print x, y, w, h}'; }
at() { $X mousemove $1 $2; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.25; }
ok "front window starts active and on top" 'is $(active) $B && is $(top) $B'
read ax ay aw ah < <(geo $A)
# 1. plain click 3 px left of the back window's frame (a part the front window doesn't cover)
at $((ax - 2 - 3)) $((ay + 100)); $X click 1; sleep 0.5
ok "click in the zone: back window is active" 'is $(active) $A'
ok "click in the zone: back window is on top" 'is $(top) $A'
read bx by bw bh < <(geo $A); ok "a plain click does not resize ($aw x $ah -> $bw x $bh)" '[ "$aw $ah" = "$bw $bh" ]'
# 2. front again, then a drag in the back window's zone raises it and resizes it
$X windowactivate $B; sleep 0.5; ok "front window active again" 'is $(active) $B && is $(top) $B'
read ax ay aw ah < <(geo $A)
at $((ax - 2 - 3)) $((ay + 100)); $X mousedown 1; sleep 0.2
for i in 1 2 3 4 5 6; do $X mousemove_relative -- -20 0; sleep 0.05; done
ok "while dragging: back window already on top" 'is $(top) $A'
$X mouseup 1; sleep 0.4
read bx by bw bh < <(geo $A); ok "drag resized it ($aw -> $bw)" '[ $bw -gt $((aw + 80)) ]'
ok "after the drag: back window active and on top" 'is $(active) $A && is $(top) $A'
# 3. a click must not leave xfwm4 resizing: move the pointer away with no button down
read ax ay aw ah < <(geo $A)
at $((ax - 2 - 3)) $((ay + 100)); $X click 1; sleep 0.3
for i in 1 2 3 4 5; do $X mousemove_relative -- -20 0; sleep 0.05; done; sleep 0.3
read bx by bw bh < <(geo $A); ok "after a click the window does not follow the pointer ($aw -> $bw)" '[ "$aw $ah" = "$bw $bh" ]'
$X click 1; sleep 0.3
# 4. a very short drag released at once: no stuck resize either
read ax ay aw ah < <(geo $A)
at $((ax - 2 - 3)) $((ay + 100)); $X mousedown 1 mousemove_relative -- -5 0 mouseup 1; sleep 0.3
for i in 1 2 3 4 5; do $X mousemove_relative -- -20 0; sleep 0.05; done; sleep 0.3
read bx by bw bh < <(geo $A); ok "a 5 px drag released at once: no stuck resize ($aw -> $bw)" '[ $((bw - aw)) -le 40 ] && [ $((bw - aw)) -ge 0 ]'
$X click 1; sleep 0.3
echo "fails=$fails"
"$FR/stop.sh" "$W"; exit $fails

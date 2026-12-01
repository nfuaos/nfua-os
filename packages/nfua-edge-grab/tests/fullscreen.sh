#!/bin/bash
# tests/fullscreen.sh [workdir [binary]]: Perf P0-2 hidden Xvfb tests:
#   - _NET_WM_STATE_FULLSCREEN unselects XI_RawMotion (0 wake-ups on high-rate motion) and unmaps
#     the top 13 px strip, then restores on unfullscreen / window switch;
#   - borderless monitor-covering window (no _NET_WM_STATE_FULLSCREEN) drops XI_RawMotion and unmaps
#     the strip, then restores on window switch or shrink;
#   - desktop and dock windows are ignored;
#   - RandR monitor layout change re-evaluates monitor coverage;
#   - resizable(win) is cached across 8 ms samples and invalidated on _NET_WM_STATE / WM_NORMAL_HINTS / switch.
# Never :0. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
export NFUA_SHELL_SCALE_DEFAULT=${NFUA_SHELL_SCALE_DEFAULT:-2}
W=${1:-}
OWN_W=0
if [ -z "$W" ]; then W=$(mktemp -d); OWN_W=1; fi
mkdir -p "$W"; W=$(realpath "$W")
if [ -n "${2:-}" ]; then
    G=$(realpath "$2")
elif [ -x "$ROOT/edge-grab" ]; then
    G="$ROOT/edge-grab"
else
    cc -O2 -Wall -Wextra -o "$W/edge-grab" "$ROOT/edge-grab.c" -lX11 -lXi -lXrandr -lXfixes || { echo "FAIL edge-grab build"; echo "0 passed, 1 failed"; exit 1; }
    G="$W/edge-grab"
fi
cc -O2 -Wall -o "$W/gatewin" "$ROOT/tests/gatewin.c" -lX11 || { echo "FAIL gatewin build"; echo "0 passed, 1 failed"; exit 1; }
cc -O2 -Wall -o "$W/jiggle" "$ROOT/tests/jiggle.c" -lX11 -lXtst || { echo "FAIL jiggle build"; echo "0 passed, 1 failed"; exit 1; }
cc -O2 -Wall -o "$W/setmon" "$ROOT/tests/setmon.c" -lX11 -lXrandr || { echo "FAIL setmon build"; echo "0 passed, 1 failed"; exit 1; }

source "$FR/env.sh" "$W" >/dev/null || { echo "FAIL test environment"; echo "0 passed, 1 failed"; exit 1; }
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
case "$XDG_RUNTIME_DIR" in "$W"/*) ;; *) echo "refusing: runtime folder $XDG_RUNTIME_DIR is not the test's"; exit 1;; esac

X=/usr/bin/xdotool; pass=0; fails=0; EG=; GP=; DOCK=; H1=; H2=
cleanup() {
    { echo quit >&7; } 2>/dev/null
    for p in $EG $GP $DOCK $H1 $H2; do kill $p 2>/dev/null; done
    for p in $(pgrep -u "$(id -u)" -x "edge-grab|gatewin|setmon"); do
        grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p
    done
    "$FR/stop.sh" "$W"
}
trap cleanup EXIT
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
wakes() { awk '/^voluntary_ctxt_switches/{print $2}' /proc/$EG/status; }
smap() { xwininfo -name edge-grab 2>/dev/null | awk '/Map State/{print $3}'; }
at() { $X mousemove $1 $2; sleep 0.05; $X mousemove_relative 0 1; $X mousemove_relative -- 0 -1; sleep 0.35; }
fgeo() {
    local f=$(xwininfo -id $1 -tree | awk '/Parent window id/{print $4}')
    [ "$f" = "$(xwininfo -root | awk '/Window id/{print $4}')" ] && f=$1
    xwininfo -id $f | awk '/Absolute upper-left X/{x=$4}/Absolute upper-left Y/{y=$4}/Width/{w=$2}/Height/{h=$2}END{print x, y, w, h}'
}
jiggle_wakes() {
    local n=$1 us=$2 a b
    a=$(wakes); "$W/jiggle" "$n" "$us"; sleep 0.25; b=$(wakes)
    echo $((b - a))
}
gcmd() { echo "$*" >&7; read -r line <&8; echo "$line"; }

mkfifo "$W/gw.in" "$W/gw.out"
"$W/gatewin" < "$W/gw.in" > "$W/gw.out" 2>"$W/gw.err" & GP=$!
exec 7>"$W/gw.in" 8<"$W/gw.out"
read -r -t 5 rdy <&8
[ "$rdy" = "ready" ] || { echo "FAIL gatewin did not start"; echo "0 passed, 1 failed"; exit 1; }

# Dock at bottom so maximized windows don't cover the whole monitor
python3 "$ROOT/tests/edgedock.py" bottom 92 < /dev/null > "$W/dock.out" 2>"$W/dock.log" & DOCK=$!
for i in $(seq 50); do grep -q ready "$W/dock.out" && break; sleep 0.1; done

EDGE_GRAB_DEBUG=2 "$G" 2>"$W/eg.log" & EG=$!
sleep 1.0

N=$(gcmd "create 400 400 800 500 normal" | awk '{print $2}')
sleep 0.5
gcmd "activate $N" >/dev/null
sleep 0.4
read fx fy fw fh < <(fgeo $N)

# 1. Baseline: normal window shows strip in top 13 px and receives XI_RawMotion wake-ups
at $((fx + fw / 2)) $((fy + 5))
ok "normal window: strip shown in top 13 px band" '[ "$(smap)" = IsViewable ]'
bw=$(jiggle_wakes 400 1000)
ok "normal window: raw motion wakes edge-grab ($bw wake-ups on 400 moves)" '[ "$bw" -gt 20 ]'

# 2. Fullscreen (_NET_WM_STATE_FULLSCREEN): strip unmapped, 0 raw motion wake-ups
gcmd "fullscreen $N 1" >/dev/null
sleep 0.5
ok "fullscreen window: strip unmapped" '[ "$(smap)" != IsViewable ]'
ok "fullscreen window: gate activated in log" 'grep -q "fullscreen gate on" "$W/eg.log"'
at $((fx + fw / 2)) 5
fwk=$(jiggle_wakes 800 500)
ok "fullscreen window: 0 wake-ups during 800 mouse moves at 2 kHz (got $fwk)" '[ "$fwk" -eq 0 ]'
ok "fullscreen window: strip stays unmapped during top-edge motion" '[ "$(smap)" != IsViewable ]'

# Unfullscreen restores XI_RawMotion and strip tracking
gcmd "fullscreen $N 0" >/dev/null
sleep 0.6
read fx fy fw fh < <(fgeo $N)
at $((fx + fw / 2)) $((fy + 5))
ok "unfullscreen: gate turned off and strip restored" 'grep -q "fullscreen gate off" "$W/eg.log" && [ "$(smap)" = IsViewable ]'
uw=$(jiggle_wakes 400 1000)
ok "unfullscreen: raw motion restored ($uw wake-ups on 400 moves)" '[ "$uw" -gt 20 ]'

# 3. Borderless monitor-covering window (NO _NET_WM_STATE_FULLSCREEN)
B=$(gcmd "create 0 0 3840 2160 borderless" | awk '{print $2}')
sleep 0.5
gcmd "activate $B" >/dev/null
sleep 0.5
ok "borderless 3840x2160 active: strip unmapped" '[ "$(smap)" != IsViewable ]'
at 1920 5
bwk=$(jiggle_wakes 800 500)
ok "borderless 3840x2160 active: 0 wake-ups during 800 moves at 2 kHz (got $bwk)" '[ "$bwk" -eq 0 ]'
ok "borderless 3840x2160 active: strip stays unmapped at y=5" '[ "$(smap)" != IsViewable ]'

# Switch back to normal window N -> restores immediately
gcmd "activate $N" >/dev/null
sleep 0.5
read fx fy fw fh < <(fgeo $N)
at $((fx + fw / 2)) $((fy + 5))
ok "switch from borderless to normal window: strip restored" '[ "$(smap)" = IsViewable ]'
swk=$(jiggle_wakes 400 1000)
ok "switch to normal window: raw motion restored ($swk wake-ups)" '[ "$swk" -gt 20 ]'

# Switch back to borderless B while strip was shown -> immediately unmaps strip
gcmd "activate $B" >/dev/null
sleep 0.4
ok "switch back to borderless while strip was shown: strip unmapped" '[ "$(smap)" != IsViewable ]'

# Shrink borderless B below monitor size while active -> restores tracking
gcmd "moveresize $B 200 200 1200 800" >/dev/null
sleep 0.5
read bx by bw2 bh2 < <(fgeo $B)
at $((bx + bw2 + 5)) $((by + bh2 / 2))
ok "borderless shrunk to 1200x800: strip restored at edge" '[ "$(smap)" = IsViewable ]'
gcmd "destroy $B" >/dev/null
sleep 0.3

# 4. Desktop and Dock windows are ignored even if covering monitor / active
DK=$(gcmd "create 0 0 3840 2160 desktop" | awk '{print $2}')
sleep 0.4
gcmd "activate $DK" >/dev/null
sleep 0.4
dwk=$(jiggle_wakes 300 1000)
ok "desktop window covering 3840x2160 ignored: raw motion stays on ($dwk wake-ups)" '[ "$dwk" -gt 10 ]'
gcmd "destroy $DK" >/dev/null
sleep 0.3

DCK=$(gcmd "create 0 0 3840 2160 dock" | awk '{print $2}')
sleep 0.4
gcmd "activate $DCK" >/dev/null
sleep 0.4
dkw=$(jiggle_wakes 300 1000)
ok "dock window covering 3840x2160 ignored: raw motion stays on ($dkw wake-ups)" '[ "$dkw" -gt 10 ]'
gcmd "destroy $DCK" >/dev/null
sleep 0.3

# 5. resizable(win) cache + invalidation on _NET_WM_STATE and WM_NORMAL_HINTS
NH=$(printf '0x%lx' "$N")
gcmd "activate $N" >/dev/null
sleep 0.4
gcmd "maximize $N 1" >/dev/null
sleep 0.5
m0=$(grep -c "resizable miss $NH " "$W/eg.log" || true)
read fx fy fw fh < <(fgeo $N)
at $((fx + fw / 2)) $((fy + 5))
"$W/jiggle" 250 3000
sleep 0.3
m1=$(grep -c "resizable miss $NH " "$W/eg.log" || true)
misses=$((m1 - m0))
ok "maximized window hovered over ~0.8 s (100+ samples): strip hidden and <=1 cache miss (got $misses)" \
   '[ "$(smap)" != IsViewable ] && [ "$misses" -le 1 ]'

# Unmaximize -> _NET_WM_STATE invalidates cache -> strip shows again
gcmd "maximize $N 0" >/dev/null
sleep 0.5
read fx fy fw fh < <(fgeo $N)
at $((fx + fw / 2)) $((fy + 5))
ok "unmaximize invalidates resizable cache: strip shown" '[ "$(smap)" = IsViewable ]'

# Fixed size via WM_NORMAL_HINTS (min == max) -> invalidates cache -> strip hidden
read cw ch < <(xwininfo -id $N | awk '/Width/{w=$2}/Height/{h=$2}END{print w, h}')
gcmd "fixed $N 1 $cw $ch" >/dev/null
sleep 0.5
at $((fx + fw / 2)) $((fy + 5))
ok "WM_NORMAL_HINTS min==max invalidates resizable cache: strip hidden" '[ "$(smap)" != IsViewable ]'

# Restore resizable WM_NORMAL_HINTS -> invalidates cache -> strip shown
gcmd "fixed $N 0" >/dev/null
sleep 0.5
at $((fx + fw / 2)) $((fy + 5))
ok "WM_NORMAL_HINTS min<max invalidates resizable cache: strip shown" '[ "$(smap)" = IsViewable ]'

# 6. Multi-monitor RandR monitor coverage + RandR layout change
SETMON_HOLD=1 "$W/setmon" MA 0 0 2560 2160 screen > "$W/ma.out" & H1=$!
SETMON_HOLD=1 "$W/setmon" MB 2560 0 1280 1024 > "$W/mb.out" & H2=$!
for i in $(seq 30); do grep -q ready "$W/ma.out" && grep -q ready "$W/mb.out" && break; sleep 0.1; done
sleep 0.4
B2=$(gcmd "create 2560 0 1280 1024 borderless" | awk '{print $2}')
sleep 0.5
gcmd "activate $B2" >/dev/null
sleep 0.5
mwk=$(jiggle_wakes 600 500)
ok "borderless covering 2nd RandR monitor MB (1280x1024): 0 wake-ups (got $mwk)" '[ "$mwk" -eq 0 ]'

# Change MB monitor size to 1280x1400 -> B2 no longer covers all of MB -> ungates
kill $H2 2>/dev/null; wait $H2 2>/dev/null; H2=
xrandr --delmonitor MB 2>/dev/null || true
xrandr --setmonitor MB 1280/338x1400/370+2560+0 none
xrandr --fbmm 1016x571   # emit genuine RandR screen/resource change on Xvfb
sleep 0.5
rwk=$(jiggle_wakes 300 1000)
ok "RandR monitor MB expanded to 1280x1400: gate off, raw motion restored ($rwk wake-ups)" '[ "$rwk" -gt 10 ]'

if [ "$OWN_W" = 1 ] && [ "$fails" = 0 ]; then
    cleanup
    trap - EXIT
    rm -rf "$W" 2>/dev/null || true
else
    echo "work folder: $W (eg.log)"
fi
echo "$pass passed, $fails failed"
[ $fails = 0 ]

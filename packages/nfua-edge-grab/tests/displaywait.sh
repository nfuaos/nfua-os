#!/bin/bash
# tests/displaywait.sh [binary]: edge-grab started while the X display does not answer (2026-11-26, xwait.h).
# Dead display (a free number from :900 up, no server, never :0): with NFUA_DISPLAY_WAIT=1 and no retries it
# exits 75 after about 1 s with one line naming edge-grab and the display, no signal, no core; with 2 retries
# 0.2 s apart it tries 3 times in a row and gives up with exit 0 (systemd's Restart=on-failure leaves exit 0
# alone); no DISPLAY / a test display below :100: exit 75 at once, no wait. A display that comes up during
# the wait is taken (a private Xvfb :100+ started late). A normal start on a private Xvfb prints no wait line.
# X gone while running: Xlib's IO error handler ends it by itself (exit 1, no signal, no core).
# Every run: core limit 1 byte (no systemd-coredump entry) (prlimit --core=1). Ends its own processes by pid. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
W=$(mktemp -d); pass=0; fails=0; XP=; EP=
if [ -n "${1:-}" ]; then
    G=$(realpath "$1")
elif [ -x "./edge-grab" ]; then
    G=$(realpath "./edge-grab")
else
    cc -O2 -Wall -Wextra -o "$W/edge-grab" "./edge-grab.c" -lX11 -lXi -lXrandr -lXfixes || { echo "FAIL edge-grab build"; echo "0 passed, 1 failed"; exit 1; }
    G="$W/edge-grab"
fi
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
cleanup() {
    for p in $EP $XP; do kill "$p" 2>/dev/null; done; wait 2>/dev/null
    python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
}
trap cleanup EXIT
free() { for n in $(seq "$1" "$2"); do [ -e /tmp/.X$n-lock ] || [ -e /tmp/.X11-unix/X$n ] || { echo $n; return; }; done; }
DEAD=$(free 900 999); TEST=$(free 170 199)          # the upper test range: harness screens take the lowest free number
[ -n "$DEAD" ] && [ -n "$TEST" ] && [ "$TEST" -ge 100 ] || { echo "FAIL no free display numbers"; echo "0 passed, 1 failed"; exit 1; }
# a clean environment: no session variables of the shell that runs the suite, a private runtime folder
# (an array, not a function: a background start then gets the program's own pid, env and prlimit exec it)
RUN=(env -i PATH=/usr/bin:/bin HOME="$W/home" XDG_RUNTIME_DIR="$W/run" XDG_CONFIG_HOME="$W/cfg")
mkdir -p "$W/home" "$W/run" "$W/cfg"
timed() {   # timed OUTFILE ENV...: runs the binary, sets rc and secs
    local t0; t0=$(date +%s%N)
    "${RUN[@]}" "${@:2}" prlimit --core=1 -- "$G" 2>"$1"; rc=$?
    secs=$(( ($(date +%s%N) - t0) / 1000000 ))
}

timed "$W/e1" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_EDGE_GRAB_DISPLAY_TRIES=0
ok "dead display :$DEAD, wait 1 s, no retries: exit 75 (rc $rc), not a signal" '[ $rc = 75 ]'
ok "... after about 1 s (${secs} ms)" '[ $secs -ge 900 ] && [ $secs -lt 2500 ]'
ok "... one line naming edge-grab and :$DEAD: $(head -c 160 "$W/e1")" '[ $(grep -c . "$W/e1") = 1 ] && grep -q "^edge-grab: no X display :$DEAD after 1 s .*exit 75" "$W/e1"'
ok "... no core dump, no abort text" '! grep -qiE "core|abort" "$W/e1"'

timed "$W/e2" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_EDGE_GRAB_DISPLAY_TRIES=2 NFUA_EDGE_GRAB_DISPLAY_PAUSE=0.2
ok "2 retries 0.2 s apart: gives up with exit 0 (rc $rc), so a Restart=on-failure unit is not restarted" '[ $rc = 0 ]'
ok "... 3 waits in a row, then one give-up line (${secs} ms)" '[ $(grep -c "no X display :$DEAD after 1 s" "$W/e2") = 3 ] && grep -q "3 tries in a row, giving up" "$W/e2" && [ $secs -ge 3200 ] && [ $secs -lt 6000 ]'
ok "... the tries are numbered (try 2 of 3, try 3 of 3)" 'grep -q "try 2 of 3 in 0.2 s" "$W/e2" && grep -q "try 3 of 3 in 0.2 s" "$W/e2"'

timed "$W/e3" NFUA_DISPLAY_WAIT=5
ok "no DISPLAY: exit 75 at once, no wait (rc $rc, ${secs} ms)" '[ $rc = 75 ] && [ $secs -lt 500 ] && grep -q "no DISPLAY" "$W/e3"'
LOW=$(free 40 98)
timed "$W/e4" DISPLAY=:$LOW NFUA_HARNESS=test NFUA_DISPLAY_WAIT=5
ok "inside a test harness a display below :100 (:$LOW) is never tried: exit 75 at once (rc $rc, ${secs} ms)" '[ $rc = 75 ] && [ $secs -lt 500 ] && grep -q "a test never connects to :$LOW" "$W/e4"'
timed "$W/e5" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=0.3 NFUA_EDGE_GRAB_DISPLAY_TRIES=x NFUA_EDGE_GRAB_DISPLAY_PAUSE=0
ok "a bad retry count falls back to the default 5 (wait 0.3 s, pause 0 here): 6 tries, exit 0 (rc $rc)" '[ $rc = 0 ] && grep -q "6 tries in a row" "$W/e5"'

# a display that comes up during the wait
"${RUN[@]}" DISPLAY=:$TEST NFUA_DISPLAY_WAIT=8 prlimit --core=1 -- "$G" 2>"$W/late" & EP=$!
sleep 1
Xvfb :$TEST -screen 0 1280x800x24 -nolisten tcp >/dev/null 2>&1 & XP=$!
for i in $(seq 50); do [ -e /tmp/.X11-unix/X$TEST ] && break; sleep 0.1; done
kill -0 "$XP" 2>/dev/null || { echo "FAIL the private Xvfb :$TEST did not start"; echo "$pass passed, $((fails + 1)) failed"; exit 1; }
sleep 1.5
strip=$(DISPLAY=:$TEST xwininfo -name edge-grab 2>/dev/null | grep -c "Window id")
ok "display :$TEST started 1 s late: edge-grab took it (runs, its window exists, no wait line)" 'kill -0 $EP 2>/dev/null && [ "$strip" = 1 ] && ! grep -q "no X display" "$W/late"'
kill "$EP" 2>/dev/null; wait "$EP" 2>/dev/null; EP=

# a normal start on the running display: no wait line, up at once
"${RUN[@]}" DISPLAY=:$TEST prlimit --core=1 -- "$G" 2>"$W/normal" & EP=$!
t0=$(date +%s%N); up=
for i in $(seq 100); do DISPLAY=:$TEST xwininfo -name edge-grab >/dev/null 2>&1 && { up=$(( ($(date +%s%N) - t0) / 1000000 )); break; }; sleep 0.02; done
ok "normal start on :$TEST: its window is there within 1 s (${up:-never} ms), nothing printed about the display" '[ -n "$up" ] && [ "$up" -lt 1000 ] && ! grep -q "display" "$W/normal"'

# X gone while it runs
kill "$XP"; wait "$XP" 2>/dev/null; XP=
for i in $(seq 50); do kill -0 "$EP" 2>/dev/null || break; sleep 0.1; done
wait "$EP"; rc=$?; EP=
ok "X server ended while running: edge-grab ends by itself with exit 1 (Xlib's IO error), no signal (rc $rc)" '[ $rc = 1 ]'
echo "$pass passed, $fails failed"
[ $fails = 0 ]

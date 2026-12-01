#!/bin/bash
# tests/displaywait.sh [binary]: nfua-keys-watch started while the X display does not answer (2026-11-26, xwait.h).
# Dead display (a free number from :900 up, no server, never :0): with NFUA_DISPLAY_WAIT=1 and no retries it
# exits 75 after about 1 s with one line naming nfua-keys and the display, no signal, no core, lock free again;
# with 2 retries 0.2 s apart it tries 3 times in a row and gives up with exit 0 (the unit's Restart=on-failure
# leaves exit 0 alone); while it waits it holds the display's lock (a second copy says so and exits 0); no
# DISPLAY: exit 1 as before; a test display below :100: exit 75 at once, no wait. A private Xvfb (:170 up)
# started 1 s late is taken; a normal start prints no wait line and writes its status at once; X gone while
# running: Xlib's IO error handler ends it (exit 1, no signal). Private runtime / config folders, core dumps
# off, own processes ended by pid. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
B=$(realpath "${1:-./nfua-keys-watch}"); W=$(mktemp -d); pass=0; fails=0; XP=; EP=
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
cleanup() {
    for p in $EP $XP; do kill "$p" 2>/dev/null; done; wait 2>/dev/null
    python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
}
trap cleanup EXIT
free() { for n in $(seq "$1" "$2"); do [ -e /tmp/.X$n-lock ] || [ -e /tmp/.X11-unix/X$n ] || { echo $n; return; }; done; }
DEAD=$(free 900 999); TEST=$(free 170 199)          # the upper test range: harness screens take the lowest free number
[ -n "$DEAD" ] && [ -n "$TEST" ] && [ "$TEST" -ge 100 ] || { echo "FAIL no free display numbers"; echo "0 passed, 1 failed"; exit 1; }
mkdir -p "$W/home" "$W/run" "$W/cfg"
# (an array, not a function: a background start then gets the program's own pid, env and prlimit exec it)
RUN=(env -i PATH=/usr/bin:/bin HOME="$W/home" XDG_RUNTIME_DIR="$W/run" XDG_CONFIG_HOME="$W/cfg")
timed() {   # timed OUTFILE ENV...: runs the helper, sets rc and secs (ms)
    local t0; t0=$(date +%s%N)
    "${RUN[@]}" "${@:2}" prlimit --core=1 -- "$B" 2>"$1"; rc=$?
    secs=$(( ($(date +%s%N) - t0) / 1000000 ))
}
lockfree() { python3 -c "import fcntl,os,sys; fd=os.open(sys.argv[1], os.O_RDONLY); fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)" "$W/run/nfua-keys_$1.lock" 2>/dev/null; }

timed "$W/e1" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_KEYS_DISPLAY_TRIES=0
ok "dead display :$DEAD, wait 1 s, no retries: exit 75 (rc $rc), not a signal" '[ $rc = 75 ]'
ok "... after about 1 s (${secs} ms)" '[ $secs -ge 900 ] && [ $secs -lt 2500 ]'
ok "... one line naming nfua-keys and :$DEAD: $(head -c 160 "$W/e1")" '[ $(grep -c . "$W/e1") = 1 ] && grep -q "^nfua-keys: no X display :$DEAD after 1 s .*exit 75" "$W/e1"'
ok "... no core dump, no abort text; the display's lock is free again" '! grep -qiE "core|abort" "$W/e1" && lockfree $DEAD'

"${RUN[@]}" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_KEYS_DISPLAY_TRIES=2 NFUA_KEYS_DISPLAY_PAUSE=0.2 prlimit --core=1 -- "$B" 2>"$W/e2" & EP=$!
t0=$(date +%s%N); sleep 0.4
t1=$(date +%s%N); "${RUN[@]}" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_KEYS_DISPLAY_TRIES=0 prlimit --core=1 -- "$B" -v 2>"$W/second"; rc=$?
secs=$(( ($(date +%s%N) - t1) / 1000000 ))
ok "while one waits it holds the lock: a second copy says so and exits 0 at once (rc $rc, ${secs} ms)" '[ $rc = 0 ] && [ $secs -lt 500 ] && grep -q "another copy runs" "$W/second"'
wait "$EP"; rc=$?; EP=; secs=$(( ($(date +%s%N) - t0) / 1000000 ))
ok "2 retries 0.2 s apart: gives up with exit 0 (rc $rc), so a Restart=on-failure unit is not restarted" '[ $rc = 0 ]'
ok "... 3 waits in a row, numbered, then one give-up line (${secs} ms)" '[ $(grep -c "no X display :$DEAD after 1 s" "$W/e2") = 3 ] && grep -q "try 2 of 3 in 0.2 s" "$W/e2" && grep -q "try 3 of 3 in 0.2 s" "$W/e2" && grep -q "3 tries in a row, giving up" "$W/e2" && [ $secs -ge 3200 ] && [ $secs -lt 6000 ]'
ok "... lock free after giving up" 'lockfree $DEAD'

timed "$W/e3" NFUA_DISPLAY_WAIT=5
ok "no DISPLAY: exit 1 at once as before (rc $rc, ${secs} ms)" '[ $rc = 1 ] && [ $secs -lt 500 ] && grep -q "need DISPLAY" "$W/e3"'
LOW=$(free 40 98)
timed "$W/e4" DISPLAY=:$LOW NFUA_HARNESS=test NFUA_DISPLAY_WAIT=5
ok "inside a test harness a display below :100 (:$LOW) is never tried: exit 75 at once (rc $rc, ${secs} ms)" '[ $rc = 75 ] && [ $secs -lt 500 ] && grep -q "a test never connects to :$LOW" "$W/e4"'

# a display that comes up during the wait
"${RUN[@]}" DISPLAY=:$TEST NFUA_DISPLAY_WAIT=8 prlimit --core=1 -- "$B" 2>"$W/late" & EP=$!
sleep 1
Xvfb :$TEST -screen 0 1280x800x24 -nolisten tcp >/dev/null 2>&1 & XP=$!
for i in $(seq 50); do [ -e /tmp/.X11-unix/X$TEST ] && break; sleep 0.1; done
kill -0 "$XP" 2>/dev/null || { echo "FAIL the private Xvfb :$TEST did not start"; echo "$pass passed, $((fails + 1)) failed"; exit 1; }
for i in $(seq 60); do [ -s "$W/run/nfua-keys_$TEST.status.json" ] && break; sleep 0.05; done
ok "display :$TEST started 1 s late: the helper took it (runs, status written, no wait line)" 'kill -0 $EP 2>/dev/null && [ -s "$W/run/nfua-keys_$TEST.status.json" ] && ! grep -q "no X display" "$W/late"'
kill "$EP" 2>/dev/null; wait "$EP" 2>/dev/null; EP=
rm -f "$W/run/nfua-keys_$TEST.status.json"

# a normal start on the running display: no wait line, status at once
t0=$(date +%s%N)
"${RUN[@]}" DISPLAY=:$TEST prlimit --core=1 -- "$B" 2>"$W/normal" & EP=$!
up=; for i in $(seq 100); do [ -s "$W/run/nfua-keys_$TEST.status.json" ] && { up=$(( ($(date +%s%N) - t0) / 1000000 )); break; }; sleep 0.01; done
ok "normal start on :$TEST: status written within 1 s (${up:-never} ms), nothing printed about the display $(head -c 200 "$W/normal")" '[ -n "$up" ] && [ "$up" -lt 1000 ] && ! grep -q "display" "$W/normal"'

# X gone while it runs
kill "$XP"; wait "$XP" 2>/dev/null; XP=
for i in $(seq 50); do kill -0 "$EP" 2>/dev/null || break; sleep 0.1; done
wait "$EP"; rc=$?; EP=
ok "X server ended while running: the helper ends by itself with exit 1 (Xlib's IO error), no signal (rc $rc)" '[ $rc = 1 ]'
echo "$pass passed, $fails failed"
[ $fails = 0 ]

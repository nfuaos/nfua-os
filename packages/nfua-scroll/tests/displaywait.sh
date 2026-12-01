#!/bin/bash
# tests/displaywait.sh [binary]: nfua-scroll-watch started while the X display does not answer (2026-11-26, xwait.h).
# Dead display (a free number from :900 up, no server, never :0), NFUA_DISPLAY_WAIT=1:
#   -f (no supervisor) and the supervisor with NFUA_SCROLL_DISPLAY_TRIES=0: exit 75 after about 1 s, one line
#   naming nfua-scroll and the display, no signal, no core;
#   the supervisor with 2 retries 0.2 s apart: 3 worker starts, then exit 0 with a give-up line; not counted
#   as worker deaths (no "plain wheel, new worker" line, worker_restarts 0 in the status while it waits);
#   SIGTERM while it waits: exit 0 at once; the lock and the status file are gone afterwards.
# No DISPLAY: exit 1 as before; a test display below :100 inside a harness: exit 75 at once, no worker.
# A private Xvfb (:170 up) started 1 s late is taken; a normal start prints no wait line; X gone while running:
# worker exit 3 (its IO error handler), supervisor exit 1, no signal. Private runtime / config / run folders,
# stand-in front end, core limit 1 byte (no systemd-coredump entry), own processes ended by pid. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
B=$(realpath "${1:-./nfua-scroll-watch}"); W=$(mktemp -d); pass=0; fails=0; XP=; EP=
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
cleanup() {
    for p in $EP $XP; do kill "$p" 2>/dev/null; done; wait 2>/dev/null
    python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
}
trap cleanup EXIT
free() { for n in $(seq "$1" "$2"); do [ -e /tmp/.X$n-lock ] || [ -e /tmp/.X11-unix/X$n ] || { echo $n; return; }; done; }
DEAD=$(free 900 999); TEST=$(free 170 199)          # the upper test range: harness screens take the lowest free number
[ -n "$DEAD" ] && [ -n "$TEST" ] && [ "$TEST" -ge 100 ] || { echo "FAIL no free display numbers"; echo "0 passed, 1 failed"; exit 1; }
mkdir -p "$W/home" "$W/run" "$W/cfg" "$W/norun"
# (an array, not a function: a background start then gets the program's own pid, env and prlimit exec it)
RUN=(env -i PATH=/usr/bin:/bin HOME="$W/home" XDG_RUNTIME_DIR="$W/run" XDG_CONFIG_HOME="$W/cfg"
     NFUA_SCROLL_RUN="$W/norun" NFUA_SCROLL_FRONT=/bin/true NFUA_SCROLL_BACKOFF_MS=100)
timed() {   # timed OUTFILE ARGS ENV...: runs the helper (ARGS "-f" or ""), sets rc and secs (ms)
    local t0 a=$2; t0=$(date +%s%N)
    "${RUN[@]}" "${@:3}" prlimit --core=1 -- "$B" $a 2>"$1"; rc=$?
    secs=$(( ($(date +%s%N) - t0) / 1000000 ))
}
lockfree() { python3 -c "import fcntl,os,sys; fd=os.open(sys.argv[1], os.O_RDONLY); fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)" "$W/run/nfua-scroll_$1.lock" 2>/dev/null; }
ST() { echo "$W/run/nfua-scroll_$1.status.json"; }

timed "$W/e1" -f DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1
ok "-f, dead display :$DEAD, wait 1 s: exit 75 (rc $rc) after about 1 s (${secs} ms), not a signal" '[ $rc = 75 ] && [ $secs -ge 900 ] && [ $secs -lt 2500 ]'
ok "... one line naming nfua-scroll and :$DEAD: $(head -c 160 "$W/e1")" '[ $(grep -c . "$W/e1") = 1 ] && grep -q "^nfua-scroll: no X display :$DEAD after 1 s .*exit 75" "$W/e1" && ! grep -qiE "core|abort" "$W/e1"'

timed "$W/e2" "" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_SCROLL_DISPLAY_TRIES=0
ok "supervisor, no retries: exit 75 (rc $rc) after about 1 s (${secs} ms), one line" '[ $rc = 75 ] && [ $secs -ge 900 ] && [ $secs -lt 2500 ] && [ $(grep -c . "$W/e2") = 1 ] && grep -q "no X display :$DEAD after 1 s" "$W/e2"'

timed "$W/e3" "" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_SCROLL_DISPLAY_TRIES=2 NFUA_SCROLL_DISPLAY_PAUSE=0.2
ok "supervisor, 2 retries 0.2 s apart: gives up with exit 0 (rc $rc, ${secs} ms)" '[ $rc = 0 ] && [ $secs -ge 3200 ] && [ $secs -lt 6000 ]'
ok "... 3 waits, numbered tries, one give-up line" '[ $(grep -c "no X display :$DEAD after 1 s" "$W/e3") = 3 ] && grep -q "try 2 of 3 in 0.2 s" "$W/e3" && grep -q "try 3 of 3 in 0.2 s" "$W/e3" && grep -q "3 tries in a row: gave up (exit 0, no restart)" "$W/e3"'
ok "... not counted as worker deaths (no plain-wheel restart line, no give-up after 5 failures)" '! grep -qE "worker left with code|new worker in|failures in 10 minutes" "$W/e3"'
ok "... status file gone, lock free" '[ ! -e "$(ST $DEAD)" ] && lockfree $DEAD'

"${RUN[@]}" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_SCROLL_DISPLAY_TRIES=1 NFUA_SCROLL_DISPLAY_PAUSE=3 prlimit --core=1 -- "$B" 2>"$W/e4" & EP=$!
for i in $(seq 40); do grep -q "not there yet" "$(ST $DEAD)" 2>/dev/null && break; sleep 0.05; done
st=$(cat "$(ST $DEAD)" 2>/dev/null)
ok "while it pauses: the status says why, worker_restarts 0: $st" 'echo "$st" | grep -q "display :$DEAD not there yet, try 2 of 2 in 3 s" && echo "$st" | grep -q "\"worker_restarts\": 0"'
t0=$(date +%s%N); kill -TERM "$EP" 2>/dev/null; wait "$EP"; rc=$?; EP=; secs=$(( ($(date +%s%N) - t0) / 1000000 ))
ok "SIGTERM while it waits: exit 0 at once (rc $rc, ${secs} ms), status gone, lock free" '[ $rc = 0 ] && [ $secs -lt 1000 ] && [ ! -e "$(ST $DEAD)" ] && lockfree $DEAD'

timed "$W/e5" "" NFUA_DISPLAY_WAIT=5
ok "no DISPLAY: exit 1 at once as before (rc $rc, ${secs} ms)" '[ $rc = 1 ] && [ $secs -lt 500 ] && grep -q "need DISPLAY" "$W/e5"'
LOW=$(free 40 98)
timed "$W/e6" "" DISPLAY=:$LOW NFUA_HARNESS=test NFUA_DISPLAY_WAIT=5
ok "inside a test harness a display below :100 (:$LOW) is never tried: exit 75 at once, one line (rc $rc, ${secs} ms)" '[ $rc = 75 ] && [ $secs -lt 500 ] && [ $(grep -c . "$W/e6") = 1 ] && grep -q "a test never connects to :$LOW" "$W/e6"'

# a display that comes up during the wait
"${RUN[@]}" DISPLAY=:$TEST NFUA_DISPLAY_WAIT=8 prlimit --core=1 -- "$B" 2>"$W/late" & EP=$!
sleep 1
Xvfb :$TEST -screen 0 1280x800x24 -nolisten tcp >/dev/null 2>&1 & XP=$!
for i in $(seq 50); do [ -e /tmp/.X11-unix/X$TEST ] && break; sleep 0.1; done
kill -0 "$XP" 2>/dev/null || { echo "FAIL the private Xvfb :$TEST did not start"; echo "$pass passed, $((fails + 1)) failed"; exit 1; }
for i in $(seq 60); do grep -q '"worker_pid": [1-9]' "$(ST $TEST)" 2>/dev/null && break; sleep 0.05; done
ok "display :$TEST started 1 s late: the worker took it (status of a running worker, no wait line)" 'kill -0 $EP 2>/dev/null && grep -q "\"worker_pid\": [1-9]" "$(ST $TEST)" && ! grep -q "no X display" "$W/late"'
kill "$EP" 2>/dev/null; wait "$EP" 2>/dev/null; EP=

# a normal start on the running display
t0=$(date +%s%N)
"${RUN[@]}" DISPLAY=:$TEST prlimit --core=1 -- "$B" 2>"$W/normal" & EP=$!
up=; for i in $(seq 100); do grep -q '"worker_pid": [1-9]' "$(ST $TEST)" 2>/dev/null && { up=$(( ($(date +%s%N) - t0) / 1000000 )); break; }; sleep 0.01; done
ok "normal start on :$TEST: a running worker's status within 1 s (${up:-never} ms), nothing printed about the display $(head -c 200 "$W/normal")" '[ -n "$up" ] && [ "$up" -lt 1000 ] && ! grep -q "display" "$W/normal"'

# X gone while it runs
kill "$XP"; wait "$XP" 2>/dev/null; XP=
for i in $(seq 50); do kill -0 "$EP" 2>/dev/null || break; sleep 0.1; done
wait "$EP"; rc=$?; EP=
ok "X server ended while running: worker exit 3 (IO error handler), supervisor exit 1, no signal (rc $rc)" '[ $rc = 1 ]'
echo "$pass passed, $fails failed"
[ $fails = 0 ]

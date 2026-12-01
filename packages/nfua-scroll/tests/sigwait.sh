#!/bin/bash
# tests/sigwait.sh [binary]: signals that come inside a race window (2026-11-27). Test hooks, honoured only with
# NFUA_SCROLL_TEST=1, pause the helper exactly there and say so on stderr; the signal is sent inside the pause.
#   worker   NFUA_SCROLL_TEST_WAIT_DELAY_MS: between the loop's last look at its flags and poll(). SIGTERM must
#            end it at once and SIGUSR1 must be handled at once (status file written again). Before the fix
#            both waited in poll() for the next X event, which on a quiet screen never came.
#   supervisor  NFUA_SCROLL_TEST_FORK_DELAY_MS: between fork() and noting the new worker's pid. A SIGTERM there
#            must still reach the worker (held back until the pid is known): both end. Before the fix it was
#            not passed on and the supervisor waited for ever for a worker that kept running.
# Own Xvfb (a free number from :200 up, never :0), private runtime / config / run folders, stand-in front end,
# core limit 1 byte, own processes ended by pid. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
B=$(realpath "${1:-./nfua-scroll-watch}"); W=$(mktemp -d); pass=0; fails=0; XP=; EP=
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
workers() { pgrep -P "$1" 2>/dev/null; }
cleanup() {
    for p in $EP; do for c in $(workers $p); do kill -9 $c 2>/dev/null; done; done
    for p in $EP $XP; do kill -9 "$p" 2>/dev/null; done; wait 2>/dev/null
    python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
}
trap cleanup EXIT
free() { for n in $(seq "$1" "$2"); do [ -e /tmp/.X$n-lock ] || [ -e /tmp/.X11-unix/X$n ] || { echo $n; return; }; done; }
N=$(free 200 229)
[ -n "$N" ] && [ "$N" -ge 100 ] || { echo "FAIL no free display number"; echo "0 passed, 1 failed"; exit 1; }
mkdir -p "$W/home" "$W/run" "$W/cfg" "$W/norun"; chmod 700 "$W/run"
Xvfb :$N -screen 0 1280x800x24 -nolisten tcp >/dev/null 2>&1 & XP=$!
for i in $(seq 50); do [ -e /tmp/.X11-unix/X$N ] && break; sleep 0.1; done
kill -0 "$XP" 2>/dev/null || { echo "FAIL the private Xvfb :$N did not start"; echo "0 passed, 1 failed"; exit 1; }
RUN=(env -i PATH=/usr/bin:/bin HOME="$W/home" XDG_RUNTIME_DIR="$W/run" XDG_CONFIG_HOME="$W/cfg" DISPLAY=:$N
     NFUA_SCROLL_RUN="$W/norun" NFUA_SCROLL_FRONT=/bin/true NFUA_SCROLL_BACKOFF_MS=100 NFUA_SCROLL_TEST=1)
ST="$W/run/nfua-scroll_$N.status.json"
waitline() { for i in $(seq 100); do grep -q "$1" "$W/err" && return 0; sleep 0.05; done; return 1; }
# ends PID LIMIT_S: rc and ms of its end after now, or rc=killed (it is then ended by force)
ends() {
    local t0; t0=$(date +%s%N)
    for i in $(seq $(( $2 * 20 ))); do kill -0 "$1" 2>/dev/null || break; sleep 0.05; done
    if kill -0 "$1" 2>/dev/null; then ms=never; for c in $(workers $1); do kill -9 $c; done; kill -9 "$1"; wait "$1" 2>/dev/null; rc=killed
    else wait "$1"; rc=$?; ms=$(( ($(date +%s%N) - t0) / 1000000 )); fi
}

# ---- worker (-f): SIGUSR1, then SIGTERM, each inside the pause before poll()
: > "$W/err"
"${RUN[@]}" NFUA_SCROLL_TEST_WAIT_DELAY_MS=1500 prlimit --core=1 -- "$B" -f 2>"$W/err" & EP=$!
waitline "test: waiting 1500 ms before poll()"
ok "worker: the hook announced its pause before poll()" 'grep -q "test: waiting 1500 ms before poll()" "$W/err"'
i0=$(stat -c %i "$ST" 2>/dev/null); : > "$W/err"
kill -USR1 "$EP"; t0=$(date +%s%N)
for i in $(seq 60); do [ "$(stat -c %i "$ST" 2>/dev/null)" != "$i0" ] && break; sleep 0.05; done
i1=$(stat -c %i "$ST" 2>/dev/null); ums=$(( ($(date +%s%N) - t0) / 1000000 ))
ok "worker: SIGUSR1 inside the pause before poll(): handled at once, status written again ($ums ms; before the fix: at the next X event)" '[ -n "$i0" ] && [ "$i1" != "$i0" ] && [ $ums -lt 1000 ]'
kill -TERM "$EP"; ends "$EP" 5; EP=
# a fresh worker for SIGTERM: sent inside its first pause (seen on stderr) before poll()
: > "$W/err"
"${RUN[@]}" NFUA_SCROLL_TEST_WAIT_DELAY_MS=1500 prlimit --core=1 -- "$B" -f 2>"$W/err" & EP=$!
inpause=; waitline "test: waiting 1500 ms before poll()" && inpause=1
kill -TERM "$EP"; ends "$EP" 3; EP=
ok "worker: SIGTERM inside the pause before poll(): exit 0 at once (rc $rc, $ms ms; before the fix: never)" '[ -n "$inpause" ] && [ "$rc" = 0 ] && [ "$ms" != never ] && [ "$ms" -lt 1000 ]'
ok "... status file removed" '[ ! -e "$ST" ]'

# ---- supervisor: SIGTERM between fork() and noting the worker
: > "$W/err"
"${RUN[@]}" NFUA_SCROLL_TEST_FORK_DELAY_MS=1500 prlimit --core=1 -- "$B" 2>"$W/err" & EP=$!
waitline "test: waiting 1500 ms between fork() and noting the worker"
ok "supervisor: the hook announced its pause after fork()" 'grep -q "between fork() and noting the worker" "$W/err"'
sleep 0.2
wk=$(workers $EP | head -1)
kill -TERM "$EP"; ends "$EP" 5
ok "supervisor: SIGTERM inside that pause: it ends within the rest of the pause + 1 s (rc $rc, $ms ms; before the fix: never)" '[ "$rc" = 0 ] && [ "$ms" != never ] && [ "$ms" -lt 2500 ]'
sleep 0.3
ok "... the worker (pid ${wk:-none}) got it and ended too" '[ -n "$wk" ] && ! kill -0 $wk 2>/dev/null'
EP=
# a plain start and stop of the supervisor (no hook): unchanged
"${RUN[@]}" prlimit --core=1 -- "$B" 2>"$W/err" & EP=$!
for i in $(seq 100); do grep -q '"worker_pid": [1-9]' "$ST" 2>/dev/null && break; sleep 0.05; done
wk=$(workers $EP | head -1)
kill -TERM "$EP"; ends "$EP" 3
ok "plain start, SIGTERM: supervisor exit 0 at once (rc $rc, $ms ms), worker ended, status removed" '[ "$rc" = 0 ] && [ "$ms" != never ] && [ "$ms" -lt 1000 ] && [ -n "$wk" ] && ! kill -0 $wk 2>/dev/null && [ ! -e "$ST" ]'
EP=
"${RUN[@]}" NFUA_SCROLL_TEST_WAIT_DELAY_MS=1500 prlimit --core=1 -- env -u NFUA_SCROLL_TEST "$B" -f 2>"$W/err" & EP=$!
for i in $(seq 100); do [ -e "$ST" ] && break; sleep 0.05; done; sleep 0.3
ok "without NFUA_SCROLL_TEST=1 the hooks are ignored (no pause line)" '! grep -q "test: waiting" "$W/err"'
kill -TERM "$EP"; ends "$EP" 3; EP=
echo "$pass passed, $fails failed"
[ $fails = 0 ]

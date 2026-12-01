#!/bin/bash
# tests/sigwait.sh [binary]: a quit signal that comes after the main loop's last look at its flag but before
# poll() (2026-11-27). The test hook NFUA_KEYS_TEST_WAIT_DELAY_MS (honoured only with NFUA_KEYS_TEST=1) pauses
# the helper exactly there and says so on stderr; the signal is sent inside that pause. The helper must end at
# once (self-pipe in poll()); before the fix it slept in poll() until the next X event, which on a quiet screen
# never came. SIGTERM and SIGHUP, plus a plain SIGTERM without the hook. Own Xvfb (a free number from :200 up,
# never :0), private runtime / config folders, core limit 1 byte, own processes ended by pid.
# Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
B=$(realpath "${1:-./nfua-keys-watch}"); W=$(mktemp -d); pass=0; fails=0; XP=; EP=
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
cleanup() {
    for p in $EP $XP; do kill -9 "$p" 2>/dev/null; done; wait 2>/dev/null
    python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
}
trap cleanup EXIT
free() { for n in $(seq "$1" "$2"); do [ -e /tmp/.X$n-lock ] || [ -e /tmp/.X11-unix/X$n ] || { echo $n; return; }; done; }
N=$(free 200 229)
[ -n "$N" ] && [ "$N" -ge 100 ] || { echo "FAIL no free display number"; echo "0 passed, 1 failed"; exit 1; }
mkdir -p "$W/home" "$W/run" "$W/cfg"; chmod 700 "$W/run"
Xvfb :$N -screen 0 1280x800x24 -nolisten tcp >/dev/null 2>&1 & XP=$!
for i in $(seq 50); do [ -e /tmp/.X11-unix/X$N ] && break; sleep 0.1; done
kill -0 "$XP" 2>/dev/null || { echo "FAIL the private Xvfb :$N did not start"; echo "0 passed, 1 failed"; exit 1; }
RUN=(env -i PATH=/usr/bin:/bin HOME="$W/home" XDG_RUNTIME_DIR="$W/run" XDG_CONFIG_HOME="$W/cfg" DISPLAY=:$N NFUA_KEYS_TEST=1)
ST="$W/run/nfua-keys_$N.status.json"

# one SIGNAL [HOOK_MS]: start, wait for the pause line (or the status file), send the signal, time the end
one() {
    local sig=$1 hook=$2 t0
    : > "$W/err"
    if [ -n "$hook" ]; then "${RUN[@]}" NFUA_KEYS_TEST_WAIT_DELAY_MS=$hook prlimit --core=1 -- "$B" 2>"$W/err" & EP=$!
    else "${RUN[@]}" prlimit --core=1 -- "$B" 2>"$W/err" & EP=$!; fi
    for i in $(seq 100); do
        if [ -n "$hook" ]; then grep -q "test: waiting" "$W/err" && break; else [ -e "$ST" ] && break; fi
        sleep 0.05
    done
    [ -z "$hook" ] && sleep 0.3
    t0=$(date +%s%N); kill -$sig "$EP" 2>/dev/null
    for i in $(seq 80); do kill -0 "$EP" 2>/dev/null || break; sleep 0.05; done
    if kill -0 "$EP" 2>/dev/null; then ms=never; kill -9 "$EP"; wait "$EP" 2>/dev/null; rc=killed
    else wait "$EP"; rc=$?; ms=$(( ($(date +%s%N) - t0) / 1000000 )); fi
    EP=
}
one TERM
ok "plain SIGTERM (no hook): exit 0 at once (rc $rc, $ms ms), status file removed" '[ "$rc" = 0 ] && [ "$ms" != never ] && [ "$ms" -lt 1000 ] && [ ! -e "$ST" ]'
one TERM 1500
ok "the hook announced its pause before poll()" 'grep -q "test: waiting 1500 ms before poll()" "$W/err"'
ok "SIGTERM inside the pause before poll(): exit 0 at once (rc $rc, $ms ms; before the fix: never, it slept in poll())" '[ "$rc" = 0 ] && [ "$ms" != never ] && [ "$ms" -lt 1000 ]'
ok "... status file removed" '[ ! -e "$ST" ]'
one HUP 1500
ok "SIGHUP inside the pause before poll(): exit 0 at once (rc $rc, $ms ms)" '[ "$rc" = 0 ] && [ "$ms" != never ] && [ "$ms" -lt 1000 ]'
env -i PATH=/usr/bin:/bin HOME="$W/home" XDG_RUNTIME_DIR="$W/run" XDG_CONFIG_HOME="$W/cfg" DISPLAY=:$N NFUA_KEYS_TEST_WAIT_DELAY_MS=1500 \
    prlimit --core=1 -- "$B" 2>"$W/err" & EP=$!
for i in $(seq 100); do [ -e "$ST" ] && break; sleep 0.05; done; sleep 0.3
ok "without NFUA_KEYS_TEST=1 the hook is ignored (no pause line)" '! grep -q "test: waiting" "$W/err"'
kill -TERM "$EP"; wait "$EP" 2>/dev/null; EP=
echo "$pass passed, $fails failed"
[ $fails = 0 ]

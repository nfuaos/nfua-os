#!/bin/bash
# tests/displaywait_test.sh: the resident started while the X display does not answer (2026-11-26).
# The display wait itself is the library's (nfua_common 0.2.38: instance.lock -> x11.require_display, exit 75);
# run.py's run_resident() makes the 75 a bounded retry. Dead display (a free number from :900 up, no server,
# never :0), QT_QPA_PLATFORM=xcb, NFUA_DISPLAY_WAIT=1:
#   NFUA_CAD_DISPLAY_TRIES=0: exit 75 after about 1 s with the line naming nfua-cad and the display, no
#   traceback, no signal, no core, the lock free again;
#   2 retries 0.2 s apart: 3 waits, numbered tries, then exit 0 with a give-up line (the unit's
#   Restart=on-failure leaves exit 0 alone), lock free;
# run_resident with stand-in starts: other exit codes and return values pass through unchanged.
# A private Xvfb (:170 up) started 1 s late is taken (the resident's socket appears). Private home / runtime /
# config folders, core limit 1 byte (no systemd-coredump entry), own processes ended by pid. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; W=$(mktemp -d); pass=0; fails=0; XP=; EP=
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
cleanup() {
    for p in $EP $XP; do kill "$p" 2>/dev/null; done; wait 2>/dev/null
    python3 -c "import shutil,sys,tempfile; p=sys.argv[1]; assert p.startswith(tempfile.gettempdir()+'/tmp.'); shutil.rmtree(p)" "$W"
}
trap cleanup EXIT
free() { for n in $(seq "$1" "$2"); do [ -e /tmp/.X$n-lock ] || [ -e /tmp/.X11-unix/X$n ] || { echo $n; return; }; done; }
DEAD=$(free 900 999); TEST=$(free 170 199)          # the upper test range: harness screens take the lowest free number
[ -n "$DEAD" ] && [ -n "$TEST" ] && [ "$TEST" -ge 100 ] || { echo "FAIL no free display numbers"; echo "0 passed, 1 failed"; exit 1; }
LIB=${NFUA_COMMON:-$(python3 -I -c 'import sys; sys.path.insert(0, "."); from nfua_cad import lib; print(lib.LIB)')}
mkdir -p "$W/home" "$W/run" "$W/cfg"
# (an array, not a function: a background start then gets the program's own pid, env and prlimit exec it)
RUN=(env -i PATH=/usr/bin:/bin HOME="$W/home" XDG_RUNTIME_DIR="$W/run" XDG_CONFIG_HOME="$W/cfg" NFUA_COMMON="$LIB"
     QT_QPA_PLATFORM=xcb QT_NO_XDG_DESKTOP_PORTAL=1)
timed() {   # timed OUTFILE ENV...: runs the resident's start, sets rc and secs (ms)
    local t0; t0=$(date +%s%N)
    "${RUN[@]}" "${@:2}" prlimit --core=1 -- /usr/bin/python3 "$ROOT/run.py" --daemon 2>"$1"; rc=$?
    secs=$(( ($(date +%s%N) - t0) / 1000000 ))
}
lockfree() { python3 -c "import fcntl,os,sys; fd=os.open(sys.argv[1], os.O_RDONLY); fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)" "$W/run/nfua-cad-$(id -u).lock" 2>/dev/null; }

timed "$W/e1" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_CAD_DISPLAY_TRIES=0
ok "dead display :$DEAD, wait 1 s, no retries: exit 75 (rc $rc) after about 1 s (${secs} ms), not a signal" '[ $rc = 75 ] && [ $secs -ge 900 ] && [ $secs -lt 4000 ]'
ok "... the line naming nfua-cad and :$DEAD, no traceback, no abort" 'grep -q "^nfua-cad: no X display :$DEAD after 1 s .*exit 75" "$W/e1" && ! grep -qiE "Traceback|abort|core" "$W/e1"'
ok "... the lock is free again" 'lockfree'

timed "$W/e2" DISPLAY=:$DEAD NFUA_DISPLAY_WAIT=1 NFUA_CAD_DISPLAY_TRIES=2 NFUA_CAD_DISPLAY_PAUSE=0.2
ok "2 retries 0.2 s apart: gives up with exit 0 (rc $rc, ${secs} ms), so a Restart=on-failure unit is not restarted" '[ $rc = 0 ] && [ $secs -ge 3200 ] && [ $secs -lt 9000 ]'
ok "... 3 waits, numbered tries, one give-up line, no traceback" '[ $(grep -c "^nfua-cad: no X display :$DEAD after 1 s" "$W/e2") = 3 ] && grep -q "try 2 of 3 in 0.2 s" "$W/e2" && grep -q "try 3 of 3 in 0.2 s" "$W/e2" && grep -q "3 tries in a row: giving up (exit 0, no restart)" "$W/e2" && ! grep -q Traceback "$W/e2"'
ok "... lock free after giving up" 'lockfree'

# run_resident itself: other codes unchanged (stand-in starts, no display, no Qt)
r=$("${RUN[@]}" NFUA_CAD_DISPLAY_TRIES=1 NFUA_CAD_DISPLAY_PAUSE=0 /usr/bin/python3 -c '
import sys; sys.path.insert(0, sys.argv[1]); import run
def code(c):
    def start(first):
        raise SystemExit(c)
    return start
out = []
for c in (1, 3, None):
    try:
        run.run_resident(code(c), None); out.append("returned")
    except SystemExit as e:
        out.append("exit %s" % e.code)
out.append("value %s" % run.run_resident(lambda first: 7, None))
calls = []
def flaky(first):
    calls.append(first)
    if len(calls) == 1:
        raise SystemExit(75)
    return 0
out.append("flaky %s after %d" % (run.run_resident(flaky, "cli"), len(calls)))
print(", ".join(out))' "$ROOT" 2>/dev/null)
ok "other exits unchanged (1, 3, plain exit pass through; a return value is returned; a 75 then a start = that start's result): $r" '[ "$r" = "exit 1, exit 3, exit None, value 7, flaky 0 after 2" ]'

# a display that comes up during the wait
"${RUN[@]}" DISPLAY=:$TEST NFUA_DISPLAY_WAIT=8 prlimit --core=1 -- /usr/bin/python3 "$ROOT/run.py" --daemon 2>"$W/late" & EP=$!
sleep 1
Xvfb :$TEST -screen 0 1280x800x24 -nolisten tcp >/dev/null 2>&1 & XP=$!
for i in $(seq 50); do [ -e /tmp/.X11-unix/X$TEST ] && break; sleep 0.1; done
kill -0 "$XP" 2>/dev/null || { echo "FAIL the private Xvfb :$TEST did not start"; echo "$pass passed, $((fails + 1)) failed"; exit 1; }
sock=; for i in $(seq 100); do sock=$(ls "$W/run"/nfua-cad-*-$TEST.sock 2>/dev/null | head -1); [ -n "$sock" ] && break; sleep 0.1; done
ok "display :$TEST started 1 s late: the resident took it (runs, its socket is there: ${sock##*/})" 'kill -0 $EP 2>/dev/null && [ -n "$sock" ] && grep -q "answered after" "$W/late" && ! grep -q "Traceback" "$W/late"'
kill "$EP" 2>/dev/null; wait "$EP" 2>/dev/null; EP=
echo "$pass passed, $fails failed"
[ $fails = 0 ]

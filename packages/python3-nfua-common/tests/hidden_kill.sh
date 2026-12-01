#!/bin/bash
# Runs INSIDE nfua_hidden (tests/test_hidden.sh, section 1g). $1 = the dummy program, a copy of
# which already runs OUTSIDE this session. Only the dummy's name is ever used as a pattern.
V=$1
NAME=$(basename "$V")
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
say() { if [ "$1" = 0 ]; then echo "PASS $2"; else echo "FAIL $2  ${3:-}"; fi; }
gone() { local i; for i in $(seq 1 40); do kill -0 "$1" 2>/dev/null || return 0; sleep 0.05; done; return 1; }
up() { "$V" & PID=$!; local i; for i in $(seq 1 40); do [ "$(cat /proc/$PID/comm 2>/dev/null)" = "${NAME:0:15}" ] && return 0; sleep 0.05; done; return 1; }

[ "$(command -v pkill)" = "$W/guard/pkill" ] && [ "$(command -v killall)" = "$W/guard/killall" ]
say $? "inside the session pkill and killall are the harness's stand-ins (first on PATH)" "$(command -v pkill) $(command -v killall)"
[ "$(command -v pkill)" = "$W/guard/pkill" ] || exit 1          # never go on with the real ones

up; pkill -f "$NAME" 2>"$W/k.err"; rc=$?   # kill-by-name: reviewed, the harness's stand-in under test (only the dummy's name)
gone $PID && [ $rc = 0 ]; say $? "pkill -f NAME ends the session's own process" "rc $rc"   # kill-by-name: reviewed, the harness's stand-in under test (only the dummy's name)
grep -q "pkill: nfua_hidden: left 1 matching process(es) outside this hidden session alone" "$W/k.err"
say $? "...and says that it left the one outside alone" "$(cat "$W/k.err")"

up; pkill -9 "^$NAME\$" 2>/dev/null; rc=$?   # kill-by-name: reviewed, the harness's stand-in under test (only the dummy's name)
gone $PID && [ $rc = 0 ]; say $? "pkill -9 with an anchored pattern: the session's own process only" "rc $rc"   # kill-by-name: reviewed, the harness's stand-in under test (only the dummy's name)

up; killall "$NAME" 2>"$W/k.err"; rc=$?   # kill-by-name: reviewed, the harness's stand-in under test (only the dummy's name)
gone $PID && [ $rc = 0 ] && grep -q "killall: nfua_hidden: left 1" "$W/k.err"; say $? "killall NAME: the same" "rc $rc $(cat "$W/k.err")"   # kill-by-name: reviewed, the harness's stand-in under test (only the dummy's name)

pkill -f "$NAME" 2>"$W/k.err"; rc=$?   # kill-by-name: reviewed, the harness's stand-in under test (only the dummy's name)
[ $rc = 1 ] && grep -q "left 1 matching" "$W/k.err"; say $? "with only the outside process left: nothing signalled, exit 1, the line" "rc $rc"
killall -9 "$NAME" 2>/dev/null; [ $? = 1 ]; say $? "killall with only the outside process left: exit 1"   # kill-by-name: reviewed, the harness's stand-in under test (only the dummy's name)

up; A=$PID; up; B=$PID
out=$(nfua_kill_session_procs "$NAME" 2>"$W/k.err"); rc=$?
gone $A && gone $B && [ $rc = 0 ] && [ "$out" = "2 process(es) of this hidden session ended" ]
say $? "nfua_kill_session_procs NAME ends both of the session's processes" "rc $rc out=$out"
grep -q "left 1 matching" "$W/k.err"; say $? "...and names the one it left alone"

trap '' TERM
( trap '' TERM; exec "$V" ) & PID=$!; sleep 0.3
python3 -c "
import sys
from nfua_common.testing import sessionkill
print(len(sessionkill.kill_session_procs(sys.argv[1], wait=0.3, quiet=True)))" "$NAME" > "$W/k.out"
gone $PID && [ "$(cat "$W/k.out")" = 1 ]; say $? "a process that ignores TERM gets KILL after the wait (Python form)" "$(cat "$W/k.out")"

pkill --inverse "$NAME" 2>"$W/k.err"; [ $? = 2 ] && grep -q "not supported" "$W/k.err"   # kill-by-name: reviewed, the harness's stand-in under test (only the dummy's name)
say $? "an option the stand-in does not know: refused, nothing signalled" "$(cat "$W/k.err")"
kill -0 "$PPID" 2>/dev/null && [ -n "$(pgrep -x Xvfb -u "$(id -u)" | head -1)" ]
say $? "the harness and its X server are still there"

#!/bin/bash
# tests/startunit.sh [workdir [binary]]: edge-grab-start (fixed unit nfua-edge-grab, 2026-11-20) in the
# library's test mode ($NFUA_COMMON_RESTART_TEST: unit calls are only recorded, the program is started
# detached, the session environment is the test's own) on a private Xvfb + xfwm4 + D-Bus (the frames repo's
# tests/env.sh). Checks: --start leaves a running copy alone and starts one when none runs; --restart ends
# every old copy on the display (also a unit-less one) and starts exactly one, recorded as unit
# nfua-edge-grab with the description "Window edge resize and snapping", Restart=on-failure, the binary;
# --status; --stop; the real user units and the live edge-grab are untouched. Never :0, ends its own
# processes by pid after a DISPLAY check. Prints "N passed, M failed".
cd "$(dirname "$(realpath "$0")")/.." || exit 1
ROOT=$PWD; FR=${NFUA_FRAMES_DIR:-$(dirname "$ROOT")/nfua-frames}/tests
export NFUA_SHELL_SCALE_DEFAULT=${NFUA_SHELL_SCALE_DEFAULT:-2}   # zones as at 200 % on the 4K test screen (no scale file here; Wave B2)
W=${1:-$(mktemp -d)}; mkdir -p "$W"; W=$(realpath "$W")
if [ -n "${2:-}" ]; then
    G=$(realpath "$2")
elif [ -x "$ROOT/edge-grab" ]; then
    G="$ROOT/edge-grab"
else
    cc -O2 -Wall -Wextra -o "$W/edge-grab" "$ROOT/edge-grab.c" -lX11 -lXi -lXrandr -lXfixes || exit 1
    G="$W/edge-grab"
fi
pass=0; fails=0
ok() { if eval "$2"; then echo "PASS $1"; pass=$((pass+1)); else echo "FAIL $1"; fails=$((fails+1)); fi; }
# the real side, read only, before the private session replaces the environment
REAL_RUNTIME=$XDG_RUNTIME_DIR; REAL_BUS=$DBUS_SESSION_BUS_ADDRESS
units() { env XDG_RUNTIME_DIR="$REAL_RUNTIME" DBUS_SESSION_BUS_ADDRESS="$REAL_BUS" \
          systemctl --user list-units --all --plain --no-legend 'nfua-edge-grab*' 'edge-grab*' 2>/dev/null | awk '{print $1, $3, $4}'; }
livepids() { for p in $(pgrep -u "$(id -u)" -x edge-grab); do tr '\0' '\n' < /proc/$p/environ 2>/dev/null | grep -qx 'DISPLAY=:0\(\.0\)\?' && echo $p; done | sort; }
U0=$(units); L0=$(livepids)
source "$FR/env.sh" "$W" >/dev/null || exit 1
case "${DISPLAY#:}" in [1-9][0-9][0-9]|[1-9][0-9][0-9].*) ;; *) echo "refusing display $DISPLAY: tests use :100 and up"; exit 1;; esac
cleanup() {
    for p in $(pgrep -u "$(id -u)" -x edge-grab); do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && kill $p; done
    "$FR/stop.sh" "$W"
}
trap cleanup EXIT
export NFUA_COMMON_RESTART_TEST=$W/calls.jsonl EDGE_GRAB_BINARY=$G
: > "$NFUA_COMMON_RESTART_TEST"
S="python3 $ROOT/edge-grab-start"
mine() { for p in $(pgrep -u "$(id -u)" -x edge-grab); do grep -qz "^DISPLAY=$DISPLAY\$" /proc/$p/environ 2>/dev/null && echo $p; done | sort; }
calls() { python3 -c 'import json,sys; [print(json.dumps(json.loads(l), sort_keys=True)) for l in open(sys.argv[1]) if l.strip()]' "$NFUA_COMMON_RESTART_TEST"; }

"$G" 2>/dev/null & legacy=$!; sleep 0.6         # an old copy started without a unit (today's autostart)
ok "a unit-less old copy runs on the test display (pid $legacy)" '[ "$(mine)" = "$legacy" ]'
$S --start; rc=$?
ok "--start with a copy running: exit 0, nothing started, same pid" '[ $rc = 0 ] && [ "$(mine)" = "$legacy" ] && [ ! -s "$NFUA_COMMON_RESTART_TEST" ]'
$S --restart; rc=$?; sleep 0.5
new=$(mine)
ok "--restart: exit 0, the old copy is gone, exactly one new copy ($new)" '[ $rc = 0 ] && ! kill -0 $legacy 2>/dev/null && [ $(echo "$new" | grep -c .) = 1 ] && [ "$new" != "$legacy" ]'
c=$(calls)
seq=$(echo "$c" | python3 -c "import json,sys; print(' '.join(j['op']+':'+j['unit'].replace('.service','') for j in map(json.loads, sys.stdin)))")
ok "recorded: only stops of nfua-edge-grab, then one start of nfua-edge-grab ($seq)" 'echo "$seq" | grep -qE "^(stop:nfua-edge-grab )+start:nfua-edge-grab$"'
st=$(echo "$c" | grep '"op": "start"')
ok "start recorded with the description \"Window edge resize and snapping\"" 'echo "$st" | grep -q "\"description\": \"Window edge resize and snapping\""'
ok "start recorded with the binary and Restart=on-failure, no number in the unit name" 'echo "$st" | grep -q "\"argv\": \[\"$G\"\]" && echo "$st" | grep -q "Restart=on-failure" && ! echo "$st" | grep -qE "\"unit\": \"[^\"]*-[0-9]+"'
ok "started copy uses the test display (not the real desktop)" '[ -n "$new" ] && grep -qz "^DISPLAY=$DISPLAY\$" /proc/$new/environ'
$S --restart; sleep 0.5; n2=$(mine)
ok "--restart again: still exactly one copy, a new pid ($n2)" '[ $(echo "$n2" | grep -c .) = 1 ] && [ "$n2" != "$new" ]'
s=$($S --status)
ok "--status: unit, description, the running pid" 'echo "$s" | python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"unit\"]==\"nfua-edge-grab\" and d[\"description\"]==\"Window edge resize and snapping\" and d[\"pids\"]==[$n2]"'
$S --stop; rc=$?; sleep 0.3
ok "--stop: exit 0, no copy left" '[ $rc = 0 ] && [ -z "$(mine)" ]'
$S --start; sleep 0.5
ok "--start with none running starts one" '[ $(mine | grep -c .) = 1 ]'
$S --stop >/dev/null
ok "real user units unchanged (nfua-edge-grab*, edge-grab*)" '[ "$(units)" = "$U0" ]'
ok "live edge-grab on :0 untouched (pids $(echo $L0))" '[ "$(livepids)" = "$L0" ]'
# the package stage (tests/system_stage.py) is its own apps.toml step: edge-grab:stage
echo "$pass passed, $fails failed"
[ $fails = 0 ]

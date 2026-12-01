#!/bin/bash
# The front end as other programs use it: --status (running and not), single instance,
# --category on a running window, --do refresh, --export, --list, --quit. Inside nfua_hidden on
# the stand-in machine; nothing of the real system is changed.
set -u
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "${NFUA_COMMON:-}" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in ""|*-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
case "$DISPLAY" in ""|":0"|":0.0") echo "FAIL not on a hidden screen"; exit 1;; esac
export NFUA_MSINFO_ROOT="$W/root-proc"
python3 tests/fixture.py "$NFUA_MSINFO_ROOT" >/dev/null
export NFUA_MSINFO_ENV_FILE="$NFUA_MSINFO_ROOT/env.txt"
st() { python3 run.py --status 2>&1; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d$1)"; }
wait_for() { for _ in $(seq 1 100); do eval "$1" && return 0; sleep 0.1; done; return 1; }

s=$(st); nfua_check $? "--status when not running exits 0"
[ "$(echo "$s" | field '["running"]')" = False ] && [ "$(echo "$s" | field '["theme"]')" = dark ]
nfua_check $? "... not running, theme dark" "$s"
python3 run.py --bogus >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "unknown option: exit 2"
python3 run.py --category nosuch >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "unknown category: exit 2"
n=$(python3 run.py --list | wc -l); [ "$n" = 39 ]; nfua_check $? "--list: 39 categories" "$n"
python3 run.py --export "$W/all.txt" && grep -q "^\[Services\]" "$W/all.txt" && ! grep -q hunter2 "$W/all.txt"
nfua_check $? "--export without a window, no secrets"
python3 run.py --export - --category Display | grep -q "^Name	TestVendor Test Graphics 9000"
nfua_check $? "--export - --category Display to stdout"

python3 run.py --category "Environment Variables" >"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field "[\"running\"]")" = True ] && [ "$(st | field ".get(\"starting\", False)")" = False ]'
nfua_check $? "started: --status says running"
s=$(st)
[ "$(echo "$s" | field '["pid"]')" = "$PID" ] && [ "$(echo "$s" | field '["visible"]')" = True ]
nfua_check $? "--status: our pid, visible" "$s"
echo "$s" | field '["category"]' | grep -q "Environment Variables$"; nfua_check $? "--category at start" "$s"
timeout 10 python3 run.py --category USB; nfua_check $? "a second start hands over"
wait_for 'st | field "[\"category\"]" | grep -q "USB$"'; nfua_check $? "... and switches the open window to USB"
python3 run.py --do refresh >/dev/null; nfua_check $? "--do refresh"
python3 run.py --quit
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "--quit closes the window"
wait $PID; nfua_check $? "... exit code 0" "$(cat "$W/app.log")"
nfua_summary

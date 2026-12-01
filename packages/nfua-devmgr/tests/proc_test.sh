#!/bin/bash
# The front end as other programs use it: --status (running and not), single instance (a
# second start raises), --device, --do rescan, --list, --quit. Runs inside nfua_hidden on the
# stand-in machine; nothing of the real system is changed.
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
export NFUA_DEVMGR_ROOT="$W/root" NFUA_DEVMGR_MONITOR=off NFUA_DEVMGR_SERVER="$W/devmgr.sock"
python3 tests/fixture.py "$NFUA_DEVMGR_ROOT" >/dev/null
st() { python3 run.py --status 2>&1; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d$1)"; }
wait_for() { for _ in $(seq 1 100); do eval "$1" && return 0; sleep 0.1; done; return 1; }

s=$(st); nfua_check $? "--status when not running exits 0"
[ "$(echo "$s" | field '["running"]')" = False ]; nfua_check $? "... says not running" "$s"
[ "$(echo "$s" | field '["devices"]')" = 38 ] && [ "$(echo "$s" | field '["categories"]')" = 20 ]
nfua_check $? "... with the device and category counts (38 / 20)" "$s"
python3 run.py --get view >/dev/null 2>&1; nfua_check $([ $? = 1 ]; echo $?) "--get: no settings, exit 1"
python3 run.py --bogus >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "unknown option: exit 2"
out=$(python3 run.py --list); nfua_check $? "--list exits 0"
echo "$out" | grep -q "^  Other devices$" && echo "$out" | grep -q "(!) Nobody Mystery Gadget"
nfua_check $? "--list shows the tree with the problem mark"

python3 run.py >"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field "[\"running\"]")" = True ]'; nfua_check $? "started: --status says running"
s=$(st)
[ "$(echo "$s" | field '["pid"]')" = "$PID" ]; nfua_check $? "--status pid is the window's" "$s"
[ "$(echo "$s" | field '["devices"]')" = 38 ] && [ "$(echo "$s" | field '["visible"]')" = True ]
nfua_check $? "--status: visible, 38 devices" "$s"
timeout 10 python3 run.py; nfua_check $? "a second start exits 0 (hands over)"
ours() {   # Device Manager processes of THIS test: this folder AND this hidden display
    local n=0 p
    for p in $(pgrep -f "python3 run.py$"); do
        [ "$(readlink "/proc/$p/cwd" 2>/dev/null)" = "$PWD" ] || continue
        tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -qx "DISPLAY=$DISPLAY" && n=$((n + 1))
    done
    echo $n
}
[ "$(ours)" = 1 ]; nfua_check $? "... and no second window process" "$(ours) found"
python3 run.py --device "Mystery Gadget"; nfua_check $? "--device by name exits 0"
wait_for 'st | grep -q "Nobody Mystery Gadget"'; nfua_check $? "... the Properties dialog is open"
python3 run.py --device "no such thing" 2>/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--device unknown: exit 1"
n=$(st | field '["scans"]')
python3 run.py --do rescan; nfua_check $? "--do rescan exits 0"
wait_for '[ "$(st | field "[\"scans\"]")" -gt "$n" ]'; nfua_check $? "... and scanned again"
python3 run.py --quit; nfua_check $? "--quit exits 0"
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... the window process ends"
[ "$(st | field '["running"]')" = False ]; nfua_check $? "--status: not running again"

python3 run.py --device /sys/devices/pci0000:00/0000:00:01.0/0000:01:00.0 >>"$W/app.log" 2>&1 &
PID=$!
wait_for 'st | grep -q "TestVendor Test Graphics 9000\""'; nfua_check $? "--device when not running: starts with that dialog open"
python3 run.py --quit
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... and quits"
# Computer Management's hook: --embed-into without a host must end cleanly
python3 run.py --embed-into abc >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "--embed-into with a bad id: exit 2"
python3 run.py --embed-into >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "--embed-into without an id: exit 2"
t0=$(date +%s)
timeout 30 python3 run.py --embed-into 0x7ffff00 --embed-top 0x7ffff01 </dev/null >"$W/embed.out" 2>"$W/embed.err"
rc=$?
nfua_check $([ $rc != 124 ] && [ $rc -lt 128 ]; echo $?) "--embed-into a window that does not exist: ends by itself, no crash (rc $rc, $(( $(date +%s) - t0 )) s)" "$(tail -5 "$W/embed.err")"
! grep -qi "traceback\|fatal python" "$W/embed.err"; nfua_check $? "... without a traceback" "$(tail -5 "$W/embed.err")"
[ "$(st | field '["running"]')" = False ]; nfua_check $? "... and took no single-instance socket"
grep -q '^EMBED {"proto": 1' "$W/embed.out"; nfua_check $? "... it announced itself on the wire (EMBED line)" "$(head -c 300 "$W/embed.out")"
(sleep 2) | timeout 30 python3 run.py --embed-into 0x7ffff00 >"$W/embed2.out" 2>>"$W/embed.err"
rc=$?; nfua_check $([ $rc = 0 ]; echo $?) "a host that goes away after 2 s: the embedded copy quits (rc $rc)"
QT_QPA_PLATFORM=offscreen timeout 30 python3 run.py --embed-into 0x7ffff00 </dev/null >/dev/null 2>"$W/embed3.err"
rc=$?; nfua_check $([ $rc = 1 ]; echo $?) "a failing attach (offscreen platform): exit 1 (rc $rc), no core" "$(tail -5 "$W/embed3.err")"
grep -q "^nfua-devmgr: cannot embed: " "$W/embed3.err" && ! grep -qi "traceback\|fatal python\|segmentation" "$W/embed3.err"
nfua_check $? "... with the one line, no traceback" "$(tail -5 "$W/embed3.err")"
! grep -qi "traceback" "$W/app.log"; nfua_check $? "no traceback in the app log" "$(tail -5 "$W/app.log")"
nfua_summary

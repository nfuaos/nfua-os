#!/bin/bash
# The front end as other programs use it: --status (running and not), single instance (a second
# start raises), --properties, --do refresh, --list, --quit, exit codes. Inside nfua_hidden on the
# stand-in disks (this PC's copy); every disk tool on PATH is a trap.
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
eval "$(python3 tests/fixture.py "$W/fake" thispc)"
export NFUA_DISKMGMT_MONITOR=off NFUA_DISKMGMT_SERVER="$W/diskmgmt.sock"
st() { python3 run.py --status 2>&1; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d$1)"; }
wait_for() { for _ in $(seq 1 100); do eval "$1" && return 0; sleep 0.1; done; return 1; }

s=$(st); nfua_check $? "--status when not running exits 0"
[ "$(echo "$s" | field '["running"]')" = False ] && [ "$(echo "$s" | field '["volumes"]')" = 8 ]
nfua_check $? "... not running, 8 volumes" "$s"
python3 run.py --get view >/dev/null 2>&1; nfua_check $([ $? = 1 ]; echo $?) "--get: no settings, exit 1"
python3 run.py --bogus >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "unknown option: exit 2"
python3 run.py --list | grep -q "linux_clone (F:)"; nfua_check $? "--list"

python3 run.py >"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field "[\"running\"]")" = True ]'; nfua_check $? "started: --status says running"
s=$(st)
[ "$(echo "$s" | field '["pid"]')" = "$PID" ] && [ "$(echo "$s" | field '["visible"]')" = True ]
nfua_check $? "--status: the window's pid, visible" "$s"
[ "$(echo "$s" | field '["tier_a"]')" = 2 ] && [ "$(echo "$s" | field '["tier_b"]')" = 4 ] && [ "$(echo "$s" | field '["tier_c"]')" = 2 ]
nfua_check $? "--status: tiers A 2, B 4, C 2 volumes" "$s"
timeout 10 python3 run.py; nfua_check $? "a second start exits 0 (hands over)"
ours() {
    local n=0 p
    for p in $(pgrep -f "python3 run.py$"); do
        [ "$(readlink "/proc/$p/cwd" 2>/dev/null)" = "$PWD" ] || continue
        tr '\0' '\n' < "/proc/$p/environ" 2>/dev/null | grep -qx "DISPLAY=$DISPLAY" && n=$((n + 1))
    done
    echo $n
}
[ "$(ours)" = 1 ]; nfua_check $? "... and no second window process" "$(ours) found"
python3 run.py --properties G:; nfua_check $? "--properties G: exits 0"
wait_for 'st | grep -q "\"sda2\""'; nfua_check $? "... Torrent's Properties are open"
python3 run.py --properties "Disk 4"; nfua_check $? "--properties 'Disk 4' exits 0"
python3 run.py --properties "no such disk" 2>/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--properties unknown: exit 1"
n=$(st | field '["scans"]')
python3 run.py --do refresh; nfua_check $? "--do refresh exits 0"
wait_for '[ "$(st | field "[\"scans\"]")" -gt "$n" ]'; nfua_check $? "... and read again"
python3 run.py --quit; nfua_check $? "--quit exits 0"
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... the window process ends"
python3 run.py --properties /run/media/user/Data >>"$W/app.log" 2>&1 &
PID=$!
wait_for 'st | grep -q "\"sdb1\""'; nfua_check $? "--properties when not running: starts with that dialog"
python3 run.py --quit
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... and quits"
! grep -qi "traceback" "$W/app.log"; nfua_check $? "no traceback in the app log" "$(tail -5 "$W/app.log")"
[ ! -s "$NFUA_DISKMGMT_TRAPLOG" ]; nfua_check $? "no disk tool reached" "$(cat "$NFUA_DISKMGMT_TRAPLOG")"
[ "$(grep -cv '^dump$' "$NFUA_DISKMGMT_FAKE/udisks.log")" = 0 ]; nfua_check $? "udisksctl only asked for its dump"
out=$(python3 run.py --plan delete sdd2); nfua_check $? "--plan exits 0"
echo "$out" | grep -q "Type to confirm: linux_clone"; nfua_check $? "--plan names the typed confirmation" "$out"
python3 run.py --plan delete C: >/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--plan on C: refused: exit 1"
[ ! -s "$NFUA_DISKMGMT_FAKE/changes.log" ]; nfua_check $? "--plan logs nothing (a dry run)"
! grep -nE "[\"'](sudo|pkexec|parted|wipefs|mkfs[.a-z0-9]*|sgdisk|sfdisk|fdisk|dd)[\"']|shell=True|os\.system" app.py run.py udisks.py dialogs.py disks.py actions.py
nfua_check $? "no sudo, pkexec, shell or raw disk tool in the app"
nfua_summary

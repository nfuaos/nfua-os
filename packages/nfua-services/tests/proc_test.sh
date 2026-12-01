#!/bin/bash
# The front end as other programs use it: --status (running and not, "starting"), --get / --set,
# --list / --list --json on the stand-ins, single instance (a second start raises), --select,
# --do refresh, --quit, exit codes, idle wake-ups. Runs inside nfua_hidden with both stand-in
# managers; nothing real is reached.
set -u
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
cd "$(dirname "$(realpath "$0")")/.." || exit 2
case "$DISPLAY" in ""|":0"|":0.0") echo "FAIL not on a hidden screen"; exit 1;; esac
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
eval "$(python3 tests/fixture.py "$W/fake")"
trap 'for p in $NFUA_SERVICES_FAKE_PIDS; do kill "$p" 2>/dev/null; done' EXIT
[ -n "${NFUA_SERVICES_SYSTEM_ADDRESS:-}" ] && [ -n "${NFUA_SERVICES_USER_ADDRESS:-}" ]; nfua_check $? "stand-in managers in use"
st() { python3 run.py --status 2>&1; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d$1)"; }
wait_for() { for _ in $(seq 1 100); do eval "$1" && return 0; sleep 0.1; done; return 1; }
writes() { python3 -c "import sys; sys.path.insert(0,'tests'); import fixture; print(len(fixture.writes()))"; }

s=$(st); nfua_check $? "--status when not running exits 0"
[ "$(echo "$s" | field '["running"]')" = False ]; nfua_check $? "... says not running" "$s"
[ "$(echo "$s" | field '["theme"]')" = dark ] && [ "$(echo "$s" | field '["theme_setting"]')" = follow ]
nfua_check $? "... with the theme fields" "$s"
[ "$(python3 run.py --get view)" = '"extended"' ]; nfua_check $? "--get view: extended"
python3 run.py --set view=sideways >/dev/null 2>&1; nfua_check $([ $? = 1 ]; echo $?) "--set bad value: exit 1"
python3 run.py --get nothing >/dev/null 2>&1; nfua_check $([ $? = 1 ]; echo $?) "--get unknown key: exit 1"
python3 run.py --bogus >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "unknown option: exit 2"
python3 run.py --list --what >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "--list with an unknown option: exit 2"

out=$(python3 run.py --list); nfua_check $? "--list exits 0"
echo "$out" | grep -q "^Services (Local)$" && echo "$out" | grep -q "CUPS Scheduler .*Running .*Automatic (Trigger Start)" \
  && echo "$out" | grep -q "Network Manager.*\[warning\]"
nfua_check $? "--list: scopes, columns, protection" "$out"
python3 run.py --list --json --user | python3 -c "
import json,sys; d=json.load(sys.stdin); s={x['name']: x for x in d['services']}
assert set(x['scope'] for x in d['services']) == {'user'}, 'only user'
assert s['nfua-search.service']['protected'] and s['nfua-search.service']['shell_app'] == 'search'
assert s['syncthing.service']['allowed'] == ['pause', 'recovery', 'restart', 'startup', 'stop'], s['syncthing.service']['allowed']
assert sorted(s['nfua-power.service']['blocked']) == ['disabled', 'stop'], s['nfua-power.service']['blocked']
assert s['dbus.service']['critical'] and s['syncthing.service']['recovery']['restart'] == 'on-failure'
assert s['photo-backup.service']['startup_type'] == 'Manual'
"; nfua_check $? "--list --json --user: fields, protection, allowed actions"
n0=$(writes)
[ "$n0" = 0 ]; nfua_check $? "listing sent no change ($n0)"

python3 run.py >"$W/app.log" 2>&1 &
PID=$!
seen=""
for _ in $(seq 1 100); do
    s=$(st)
    [ "$(echo "$s" | field '.get("starting")')" = True ] && [ "$(echo "$s" | field '["running"]')" = True ] && seen=1
    [ "$(echo "$s" | field '["visible"]')" = True ] && break
    sleep 0.05
done
[ -n "$seen" ]; nfua_check $? "--status during the start: running and starting" "$s"
wait_for '[ "$(st | field "[\"visible\"]")" = True ]'; nfua_check $? "started: --status says running and visible"
s=$(st)
[ "$(echo "$s" | field '["pid"]')" = "$PID" ] && [ "$(echo "$s" | field '["watching"]')" = True ]
nfua_check $? "--status: the window's pid, watching the managers" "$s"
[ "$(echo "$s" | field '["counts"]["system"]["services"]')" = 11 ]; nfua_check $? "--status counts from the window" "$s"
timeout 10 python3 run.py; nfua_check $? "a second start exits 0 (hands over)"
n=$(pgrep -f "python3 run.py$" | while read -r p; do tr '\0' '\n' < /proc/$p/environ 2>/dev/null | grep -qx "DISPLAY=$DISPLAY" && echo $p; done | wc -l)
[ "$n" = 1 ]; nfua_check $? "... no second window process ($n)"
idle() { cat /proc/$PID/task/*/status 2>/dev/null | awk '/^voluntary_ctxt_switches/ {n += $2} END {print n}'; }
sleep 2; a=$(idle); sleep 6; b=$(idle)
[ $((b - a)) -le 3 ]; nfua_check $? "idle: no wake-ups in 6 s on a quiet screen ($((b - a)) context switches)"
python3 run.py --select ssh; nfua_check $? "--select exits 0"
wait_for '[ "$(st | field "[\"selected\"]")" = system:ssh.service ]'; nfua_check $? "... the service is selected"
python3 run.py --select syncthing; wait_for '[ "$(st | field "[\"node\"]")" = user ]'
nfua_check $? "--select a user service switches to Services (User)"
python3 run.py --select "no such service" 2>/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--select unknown: exit 1"
python3 run.py --set theme=light >/dev/null; nfua_check $? "--set theme=light while running"
[ "$(st | field '["theme"]')" = light ]; nfua_check $? "... the window turned light"
python3 run.py --set theme=follow view=standard actions_pane=false >/dev/null; nfua_check $? "--set three keys"
s=$(st); [ "$(echo "$s" | field '["actions_pane"]')" = False ] && [ "$(echo "$s" | field '["view"]')" = standard ]
nfua_check $? "... Action Pane hidden, Standard view" "$s"
python3 run.py --set actions_pane=true view=extended >/dev/null
n=$(st | field '["scans"]')
python3 run.py --do refresh; nfua_check $? "--do refresh exits 0"
wait_for '[ "$(st | field "[\"scans\"]")" -gt "$n" ]'; nfua_check $? "... and read again"
python3 run.py --quit; nfua_check $? "--quit exits 0"
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... the window process ends"
[ "$(st | field '["running"]')" = False ]; nfua_check $? "--status: not running again"

python3 run.py --select cups >>"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field ".get(\"selected\")")" = system:cups.service ]'; nfua_check $? "--select when not running: starts on that service"
python3 run.py --quit
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... and quits"
# Computer Management embedding without a host: the EMBED line, then a clean exit at end of input;
# no lock taken (a normal start still works), bad ids refused
python3 run.py --select cups >>"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field "[\"running\"]")" = True ]'
out=$(timeout 30 python3 run.py --embed-into 0x7fffff1 --embed-top 0x7fffff2 </dev/null 2>>"$W/app.log"); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q '^EMBED {"proto": 1.*"app": "nfua-services"'
nfua_check $? "--embed-into without a host: EMBED line, exit 0 at end of input (beside a running window)" "rc=$rc $out"
kill -0 $PID 2>/dev/null; nfua_check $? "... the normal window is untouched (no hand-over, no lock)"
python3 run.py --quit; wait_for '! kill -0 $PID 2>/dev/null'
python3 run.py --embed-into 2>/dev/null; [ $? = 2 ]; nfua_check $? "--embed-into without an id: usage error"
python3 run.py --embed-into zz 2>/dev/null; [ $? = 2 ]; nfua_check $? "--embed-into with a bad id: usage error"
err=$(QT_QPA_PLATFORM=offscreen timeout 30 python3 run.py --embed-into 0x7fffff1 </dev/null 2>&1 >/dev/null); rc=$?
[ $rc = 1 ] && echo "$err" | grep -q "cannot embed"
nfua_check $? "an embed that cannot work (not X11): a message and exit 1, no crash" "rc=$rc $err"
sf="${XDG_CONFIG_HOME:-$HOME/.config}/nfua/services/state.json"
before=$(md5sum "$sf" 2>/dev/null)
timeout 30 python3 run.py --embed-into 0x7fffff1 </dev/null >/dev/null 2>>"$W/app.log"
[ "$(md5sum "$sf" 2>/dev/null)" = "$before" ]; nfua_check $? "embedded: the window's place is not saved (state.json unchanged)"
[ "$(writes)" = "$n0" ]; nfua_check $? "the whole run changed no service"
! grep -qi "traceback" "$W/app.log"; nfua_check $? "no traceback in the app log" "$(tail -5 "$W/app.log")"
nfua_summary

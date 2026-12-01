#!/bin/bash
# The front end as other programs use it: --status (running and not), --get / --set, single
# instance (a second start raises), --select, --create --dry-run and --create (opens the dialog,
# writes nothing), --list / --list --json, --do refresh, --quit, exit codes. Runs inside
# nfua_hidden on the stand-in machine; nothing of the real system is changed.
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
export NFUA_TASKSCHED_SERVER="$W/tasksched.sock"
[ -n "${NFUA_TASKSCHED_BIN:-}" ]; nfua_check $? "stand-in tools in use"
st() { python3 run.py --status 2>&1; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d$1)"; }
wait_for() { for _ in $(seq 1 100); do eval "$1" && return 0; sleep 0.1; done; return 1; }
changes() { python3 -c "import sys,os; sys.path.insert(0,'tests'); import fixture; print(len(fixture.changing_calls(os.environ)))"; }

s=$(st); nfua_check $? "--status when not running exits 0"
[ "$(echo "$s" | field '["running"]')" = False ]; nfua_check $? "... says not running" "$s"
[ "$(echo "$s" | field '["counts"]["System timers"]')" = 3 ] && [ "$(echo "$s" | field '["counts"]["Cron"]')" = 4 ]
nfua_check $? "... with task counts per folder" "$s"
[ "$(echo "$s" | field '["theme"]')" = dark ] && [ "$(echo "$s" | field '["theme_which"]')" = apps ]
nfua_check $? "... and the theme fields" "$s"
[ "$(python3 run.py --get theme)" = '"follow"' ]; nfua_check $? "--get theme: follow"
python3 run.py --set theme=purple >/dev/null 2>&1; nfua_check $([ $? = 1 ]; echo $?) "--set bad value: exit 1"
python3 run.py --get nothing >/dev/null 2>&1; nfua_check $([ $? = 1 ]; echo $?) "--get unknown key: exit 1"
python3 run.py --bogus >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "unknown option: exit 2"
python3 run.py --set theme=light >/dev/null; nfua_check $? "--set theme=light (not running) exits 0"
[ "$(st | field '["theme"]')" = light ]; nfua_check $? "... status shows the pinned look"
python3 run.py --set theme=follow >/dev/null

out=$(python3 run.py --list); nfua_check $? "--list exits 0"
echo "$out" | grep -q "^\\\\User timers$" && echo "$out" | grep -q "sync-mail .*Exit code 2"
nfua_check $? "--list: folders, tasks and results" "$out"
python3 run.py --list --json | python3 -c "
import json,sys; d=json.load(sys.stdin); t={x['name']: x for x in d['tasks']}
assert d['counts']['User timers'] == 4, d['counts']
assert t['sync-mail']['last_result_code'] == 2 and t['sync-mail']['next_run']
assert t['logrotate']['allowed'] == ['change', 'delete', 'disable', 'enable', 'end', 'run'], t['logrotate']['allowed']
assert 'delete' in t['Water the plants']['allowed']
assert t['backup-photos']['triggers'][0]['raw'] == 'OnCalendar=*-*-* 03:00:00'"
nfua_check $? "--list --json: counts, codes, next run, allowed actions, raw triggers"

n0=$(changes)
out=$(python3 run.py --create --name "Nightly health" --trigger weekly --days Mon,Thu --time 03:40 \
      --program /bin/true --arguments "--doctor" --dry-run); nfua_check $? "--create --dry-run exits 0"
echo "$out" | grep -q "^OnCalendar=Mon,Thu \*-\*-\* 03:40:00$" && echo "$out" | grep -q '^ExecStart=/bin/true --doctor$'
nfua_check $? "... prints the timer and service" "$out"
[ ! -e "$NFUA_TASKSCHED_UNIT_DIR/nfua-task-nightly-health.timer" ]; nfua_check $? "... and writes nothing"
[ "$(changes)" = "$n0" ]; nfua_check $? "... and changes nothing"
python3 run.py --create --name x --trigger sometimes --program /bin/true --dry-run >/dev/null 2>&1
nfua_check $([ $? = 2 ]; echo $?) "--create with a bad trigger: exit 2"
python3 run.py --create --name x --program /bin/true --what 1 --dry-run >/dev/null 2>&1
nfua_check $([ $? = 2 ]; echo $?) "--create with an unknown option: exit 2"

python3 run.py >"$W/app.log" 2>&1 &
PID=$!
seen=""                                  # between the lock and the socket: "starting" (nfua_common 0.1.20)
for _ in $(seq 1 100); do
    s=$(st)
    [ "$(echo "$s" | field '.get("starting")')" = True ] && [ "$(echo "$s" | field '["running"]')" = True ] && seen=1
    [ "$(echo "$s" | field '["visible"]')" = True ] && break
    sleep 0.05
done
[ -n "$seen" ]; nfua_check $? "--status during the start: running and starting" "$s"
[ "$(echo "$s" | field '.get("starting")')" = None ]; nfua_check $? "... no \"starting\" once the window shows" "$s"
wait_for '[ "$(st | field "[\"visible\"]")" = True ]'; nfua_check $? "started: --status says running and visible"
s=$(st)
[ "$(echo "$s" | field '["pid"]')" = "$PID" ] && [ "$(echo "$s" | field '["visible"]')" = True ]
nfua_check $? "--status: the window's pid, visible" "$s"
[ "$(echo "$s" | field '["counts"]["Task Scheduler Library"]')" = 1 ]; nfua_check $? "--status counts from the window" "$s"
timeout 10 python3 run.py; nfua_check $? "a second start exits 0 (hands over)"
n=$(pgrep -f "python3 run.py$" | while read -r p; do tr '\0' '\n' < /proc/$p/environ 2>/dev/null | grep -qx "DISPLAY=$DISPLAY" && echo $p; done | wc -l)
[ "$n" = 1 ]; nfua_check $? "... no second window process ($n)"
idle() { cat /proc/$PID/task/*/status 2>/dev/null | awk '/^voluntary_ctxt_switches/ {n += $2} END {print n}'; }
sleep 2; a=$(idle); sleep 6; b=$(idle)
[ $((b - a)) -le 2 ]; nfua_check $? "idle: no wake-ups in 6 s on a quiet screen ($((b - a)) context switches)"
python3 run.py --select sync-mail; nfua_check $? "--select exits 0"
wait_for '[ "$(st | field "[\"selected\"]")" = user:sync-mail.timer ]'; nfua_check $? "... the task is selected"
python3 run.py --select "no such task" 2>/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--select unknown: exit 1"
python3 run.py --set theme=light >/dev/null; nfua_check $? "--set theme=light while running"
[ "$(st | field '["theme"]')" = light ]; nfua_check $? "... the window turned light"
python3 run.py --set theme=follow actions_pane=false >/dev/null; nfua_check $? "--set two keys"
[ "$(st | field '["actions_pane"]')" = False ]; nfua_check $? "... Action Pane hidden"
python3 run.py --set actions_pane=true >/dev/null
n=$(st | field '["scans"]')
python3 run.py --do refresh; nfua_check $? "--do refresh exits 0"
wait_for '[ "$(st | field "[\"scans\"]")" -gt "$n" ]'; nfua_check $? "... and read again"
python3 run.py --create --name "From the command line" --program /bin/true; nfua_check $? "--create without --dry-run exits 0"
wait_for 'st | grep -q taskDialog'; nfua_check $? "... it opens the Create Task dialog"
[ ! -e "$NFUA_TASKSCHED_UNIT_DIR/nfua-task-from-the-command-line.timer" ] && [ "$(changes)" = "$n0" ]
nfua_check $? "... and nothing is created until the user presses OK"
python3 run.py --quit; nfua_check $? "--quit exits 0"
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... the window process ends"
[ "$(st | field '["running"]')" = False ]; nfua_check $? "--status: not running again"

python3 run.py --select backup-photos >>"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field ".get(\"selected\")")" = user:backup-photos.timer ]'; nfua_check $? "--select when not running: starts on that task"
python3 run.py --quit
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "... and quits"
# Computer Management embedding without a host: the EMBED line, then a clean exit at end of input;
# no lock taken (a normal window keeps running), bad ids refused, the window's place not saved
python3 run.py --select backup-photos >>"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field "[\"running\"]")" = True ]'
sf="${XDG_CONFIG_HOME:-$HOME/.config}/nfua/tasksched/state.json"
before=$(md5sum "$sf" 2>/dev/null)
out=$(timeout 30 python3 run.py --embed-into 0x7fffff1 --embed-top 0x7fffff2 </dev/null 2>>"$W/app.log"); rc=$?
[ $rc = 0 ] && echo "$out" | grep -q '^EMBED {"proto": 1.*"app": "nfua-tasksched"'
nfua_check $? "--embed-into without a host: EMBED line, exit 0 at end of input (beside a running window)" "rc=$rc $out"
[ "$(md5sum "$sf" 2>/dev/null)" = "$before" ]; nfua_check $? "embedded: the window's place is not saved (state.json unchanged)"
kill -0 $PID 2>/dev/null; nfua_check $? "... the normal window is untouched (no hand-over, no lock)"
python3 run.py --quit; wait_for '! kill -0 $PID 2>/dev/null'
python3 run.py --embed-into 2>/dev/null; [ $? = 2 ]; nfua_check $? "--embed-into without an id: usage error"
python3 run.py --embed-into zz 2>/dev/null; [ $? = 2 ]; nfua_check $? "--embed-into with a bad id: usage error"
err=$(QT_QPA_PLATFORM=offscreen timeout 30 python3 run.py --embed-into 0x7fffff1 </dev/null 2>&1 >/dev/null); rc=$?
[ $rc = 1 ] && echo "$err" | grep -q "cannot embed"
nfua_check $? "an embed that cannot work (not X11): a message and exit 1, no crash" "rc=$rc $err"
python3 run.py --create --name X --program /bin/true --dry-run | grep -q "^# ---- " ; nfua_check $? "--create's task is not mistaken for an embed target"
[ "$(changes)" = "$n0" ]; nfua_check $? "the whole run changed nothing in the schedule"
! grep -qi "traceback" "$W/app.log"; nfua_check $? "no traceback in the app log" "$(tail -5 "$W/app.log")"
nfua_summary

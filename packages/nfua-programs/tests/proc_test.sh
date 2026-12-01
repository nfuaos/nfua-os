#!/bin/bash
# The front end as other programs use it: --status (running and not), single instance (a second
# start raises), --select, --get/--set, --do refresh, --list, --simulate, --quit. Runs inside
# nfua_hidden on the stand-in machine; no real package tool is ever started.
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
case "$HOME" in "$REAL_HOME") echo "FAIL real HOME"; exit 1;; esac
export NFUA_PROGRAMS_ROOT="$W/root" NFUA_PROGRAMS_BIN="$W/root/bin" NFUA_PROGRAMS_SHELL_DIR="$HOME/shell" NFUA_PROGRAMS_SERVER="$W/programs.sock"
python3 tests/fixture.py "$NFUA_PROGRAMS_ROOT" "$HOME" >/dev/null
st() { python3 run.py --status 2>&1; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d$1)"; }
wait_for() { for _ in $(seq 1 150); do eval "$1" && return 0; sleep 0.1; done; return 1; }
own_window_procs() {     # window processes of THIS sandbox (other chats run `python3 run.py` too)
    local n=0 p
    for p in $(pgrep -f "python3( -X faulthandler)? run.py$"); do
        tr '\0' '\n' < /proc/$p/environ 2>/dev/null | grep -qx "NFUA_PROGRAMS_SERVER=$W/programs.sock" && n=$((n+1))
    done
    echo $n
}
clean_log() { ! grep -qiE "traceback|fatal python error|segmentation|core dumped|libc\.so" "$1"; }

s=$(st); nfua_check $? "--status when not running exits 0"
[ "$(echo "$s" | field '["running"]')" = False ]; nfua_check $? "... says not running" "$s"
[ "$(echo "$s" | field '["programs"]')" = 22 ] && [ "$(echo "$s" | field '["by_kind"]["deb"]')" = 10 ] && [ "$(echo "$s" | field '["tools"]')" = 1 ] && [ "$(echo "$s" | field '["protected"]')" = 5 ]
nfua_check $? "... with the counts by kind and the protected count (22 / 10 debs / 1 tool / 5)" "$s"
[ "$(echo "$s" | field '["by_kind"]["snap"]')" = 1 ] && [ "$(echo "$s" | field '["by_kind"]["flatpak"]')" = 2 ] && [ "$(echo "$s" | field '["by_kind"]["shell"]')" = 2 ]
nfua_check $? "... snaps, flatpaks, shell apps counted" "$s"
[ "$(python3 run.py --get show_system)" = false ]; nfua_check $? "--get show_system: false by default"
python3 run.py --set max_also_removed 99 2>/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--set out of range: exit 1"
python3 run.py --set nonsense 1 2>/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--set unknown key: exit 1"
python3 run.py --bogus >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "unknown option: exit 2"
out=$(python3 run.py --list); nfua_check $? "--list exits 0"
echo "$out" | grep -q "^Notes .*Ubuntu" && echo "$out" | grep -q "^Calculator .*protected$" && echo "$out" | tail -1 | grep -q "^22 programs$"
nfua_check $? "--list: the programs, protected ones marked" "$out"
out=$(python3 run.py --list --tools); echo "$out" | grep -q "^cli-tool .* tool$" && echo "$out" | tail -1 | grep -q "^22 programs, 1 tools$"
nfua_check $? "--list --tools adds the tools you installed" "$out"
! python3 run.py --list | grep -q "^cli-tool"; nfua_check $? "... which the plain --list leaves out"
out=$(python3 run.py --list --all | tail -1); echo "$out" | grep -q "system components"; nfua_check $? "--list --all counts the system components" "$out"
out=$(python3 run.py --simulate "media player"); nfua_check $? "--simulate exits 0"
echo "$out" | grep -q "also removes: media-player-plugins" && echo "$out" | grep -q "no longer needed afterwards (stay installed): libmedia1"
nfua_check $? "--simulate prints what would go" "$out"
out=$(python3 run.py --simulate "theme pack"); echo "$out" | grep -q "^REFUSED" && echo "$out" | grep -q "xfwm4"
nfua_check $? "--simulate of the desktop-breaking program: REFUSED, naming xfwm4" "$out"
python3 run.py --simulate "nothing like this" 2>/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--simulate of nothing: exit 1"
! grep -q '"root": true' "$W/root/calls.log"; nfua_check $? "none of this ran anything as root (no pkexec, no sudo)"

t0=$(date +%s%N)
python3 -X faulthandler run.py >"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field "[\"running\"]")" = True ]'; nfua_check $? "started: --status says running"
ms=$(( ($(date +%s%N) - t0) / 1000000 ))
nfua_check $([ $ms -lt 5000 ]; echo $?) "a cold start answers within 5 s (took $ms ms; a front end that waits for a running copy took 10 s)"
wait_for '[ "$(st | field "[\"scans\"]")" -ge 1 ]'; nfua_check $? "... and has read the programs"
s=$(st)
[ "$(echo "$s" | field '["pid"]')" = "$PID" ]; nfua_check $? "--status pid is the window's" "$s"
[ "$(echo "$s" | field '["programs"]')" = 22 ] && [ "$(echo "$s" | field '["visible"]')" = True ] && [ "$(echo "$s" | field '["shown"]')" = 22 ]
nfua_check $? "--status: visible, 22 programs shown" "$s"
timeout 10 python3 run.py; nfua_check $? "a second start exits 0 (hands over)"
[ "$(own_window_procs)" = 1 ]; nfua_check $? "... and no second window process"
python3 run.py --select "notes-app"; nfua_check $? "--select by package name exits 0"
wait_for '[ "$(st | field "[\"selected\"][\"name\"]")" = Notes ]'; nfua_check $? "... Notes is selected"
python3 run.py --select "no such thing" 2>/dev/null; nfua_check $([ $? = 1 ]; echo $?) "--select unknown: exit 1"
python3 run.py --set show_system true; nfua_check $? "--set show_system true exits 0"
wait_for '[ "$(st | field "[\"shown\"]")" -gt 50 ]'; nfua_check $? "... the running window shows the system components"
[ "$(python3 run.py --get show_system)" = true ]; nfua_check $? "--get reads it back"
python3 run.py --set show_system=false; nfua_check $? "--set KEY=VALUE form"
wait_for '[ "$(st | field "[\"shown\"]")" = 22 ]'; nfua_check $? "... and they are hidden again"
python3 run.py --set show_tools true; nfua_check $? "--set show_tools true exits 0"
wait_for '[ "$(st | field "[\"shown\"]")" = 23 ]'; nfua_check $? "... the running window adds the one tool"
python3 run.py --set show_tools false
wait_for '[ "$(st | field "[\"shown\"]")" = 22 ]'; nfua_check $? "... and hides it again"
n=$(st | field '["scans"]')
python3 run.py --do refresh; nfua_check $? "--do refresh exits 0"
wait_for '[ "$(st | field "[\"scans\"]")" -gt "$n" ]'; nfua_check $? "... and read again"
python3 run.py --quit; nfua_check $? "--quit exits 0"
wait $PID; rc=$?
nfua_check $([ $rc = 0 ]; echo $?) "... the window process ends with exit code 0 (got $rc)"
[ "$(st | field '["running"]')" = False ]; nfua_check $? "--status: not running again"

python3 -X faulthandler run.py --select "big suite" >>"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field "[\"selected\"][\"name\"]" 2>/dev/null)" = "Big Suite" ]'; nfua_check $? "--select when not running: starts with that program selected"
python3 run.py --quit
wait $PID; rc=$?
nfua_check $([ $rc = 0 ]; echo $?) "... and quits with exit code 0 (got $rc)"
clean_log "$W/app.log"; nfua_check $? "no traceback or native crash in the app log" "$(grep -m3 -iE 'traceback|fatal|segmentation|Error' "$W/app.log")"

# Closing the window while the background work (scan, publishers, one simulation per program)
# is still running: the program must leave cleanly every time. The stand-in tools are slowed
# down so the quit always lands in the middle.
export FAKE_STEP_DELAY=0.2
bad=0; codes=""
for i in $(seq 1 12); do
    python3 -X faulthandler run.py >"$W/quit$i.log" 2>&1 &
    PID=$!
    wait_for '[ "$(st | field "[\"running\"]" 2>/dev/null)" = True ]'
    case $((i % 3)) in 1) sleep 0.05;; 2) sleep 0.3;; esac
    python3 run.py --quit
    wait $PID; rc=$?
    { [ $rc = 0 ] && clean_log "$W/quit$i.log"; } || { bad=$((bad+1)); codes="$codes run$i:rc=$rc"; }
done
nfua_check $([ $bad = 0 ]; echo $?) "12 x quit while the background simulations run: exit code 0, no crash dump every time" "$codes $(cat "$W"/quit*.log | grep -m2 -iE 'fatal|segmentation')"
wait_for '[ "$(own_window_procs)" = 0 ]'; nfua_check $? "... and no window process is left"
# The library's regression check for the crash at exit (nfua_common.testing.startquit): 40
# quick starts and quits, none may crash. The loop above stays too: it quits in the middle
# of the slowed-down background simulations and also looks at each exit code and log.
out=$(FAKE_STEP_DELAY=0.02 nfua_quick_starts -n 40 --app nfua-programs -- python3 run.py 2>&1); rc=$?
echo "$out" | grep -E "^(PASS|FAIL)"
nfua_count "$out"
nfua_check $([ $rc = 0 ]; echo $?) "nfua_quick_starts: 40 quick starts and quits end without a crash (exit $rc)" "$(echo "$out" | tail -3 | tr '\n' ' ')"

# A start at the very moment the old window is leaving: either it reaches the old window
# (handed over, exits 0) or it becomes the new window. It must never fail or hang, and at
# most one window may be left. Both starts run in the background: the test never waits on a
# process that may rightly stay open.
python3 -X faulthandler run.py >"$W/again.log" 2>&1 &
P1=$!
wait_for '[ "$(st | field "[\"scans\"]" 2>/dev/null)" -ge 1 ] 2>/dev/null'
python3 run.py --quit &
python3 -X faulthandler run.py >"$W/again2.log" 2>&1 &
P2=$!
wait_for '! kill -0 $P1 2>/dev/null'; nfua_check $? "the old window has left"
wait $P1; rc1=$?
nfua_check $([ $rc1 = 0 ]; echo $?) "... with exit code 0 (got $rc1)"
sleep 0.5
if kill -0 $P2 2>/dev/null; then
    wait_for '[ "$(st | field "[\"pid\"]" 2>/dev/null)" = "$P2" ]'; nfua_check $? "the start during the leaving became the new window and answers"
    python3 run.py --quit
    wait $P2; rc2=$?
else
    wait $P2; rc2=$?
    [ "$(st | field '["running"]')" = False ]; nfua_check $? "the start during the leaving was handed to the old window, which then left"
fi
nfua_check $([ $rc2 = 0 ]; echo $?) "... and it ended with exit code 0 (got $rc2)"
wait
wait_for '[ "$(own_window_procs)" = 0 ]'; nfua_check $? "... no window process is left"
clean_log "$W/again.log" && clean_log "$W/again2.log"; nfua_check $? "... without a crash dump" "$(cat "$W/again.log" "$W/again2.log" | head -5)"
nfua_summary

#!/bin/bash
# The command line as other programs use it, inside tests/sandbox.sh (private xfconfd, dconf,
# stand-in apps): --status (running and not), --query, --export / --import (dry run and real),
# --undo, --changes, --guards, single instance, --key hand-over, --do refresh, --quit, and the
# read-only rule for a Claude session on the real bus. Nothing of the real system is changed.
set -u
. "${NFUA_COMMON:-$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)/nfua-common}/nfua_common/testing/hidden.sh"
cd "$(dirname "$(realpath "$0")")/.." || exit 2
case "$DISPLAY" in ""|":0"|":0.0") echo "FAIL not on a hidden screen"; exit 1;; esac
case "$DBUS_SESSION_BUS_ADDRESS" in *"/run/user/"*) echo "FAIL real bus"; exit 1;; esac
export NFUA_REGEDIT_JOURNAL="$W/proc-journal.jsonl"
st() { python3 run.py --status 2>&1; }
field() { python3 -c "import json,sys; d=json.load(sys.stdin); print(d$1)"; }
wait_for() { for _ in $(seq 1 100); do eval "$1" && return 0; sleep 0.1; done; return 1; }
K='HKCU\Software\Xfce\regedit-test\types'

# Rename (phase 4): the old build's folders (settings + undo journal) are copied once at the
# start, never moved; the OLD names below are what an older build left in this throwaway HOME.
OLDN=win10regedit
mkdir -p "$HOME/.config/$OLDN" "$HOME/.local/share/$OLDN"
echo '{"favorites": {"Frames": "Computer\\HKEY_CURRENT_USER\\Software\\Xfce\\xfwm4"}}' > "$HOME/.config/$OLDN/state.json"
echo '{"id": 1, "time": "2026-11-19 10:00:00", "what": "Change of the old build", "done": true, "rows": []}' > "$HOME/.local/share/$OLDN/changes.jsonl"
out=$(env -u NFUA_REGEDIT_JOURNAL python3 run.py --changes); nfua_check $? "--changes in a HOME of the old build"
echo "$out" | grep -q "Change of the old build"; nfua_check $? "... shows the old journal (copied)" "$out"
[ -s "$HOME/.local/share/nfua/regedit/changes.jsonl" ] && [ -s "$HOME/.local/share/nfua/regedit/.migrated-from" ] &&
    [ -s "$HOME/.local/share/$OLDN/changes.jsonl" ]
nfua_check $? "... journal copied to ~/.local/share/nfua/regedit, the old one kept"

s=$(st); nfua_check $? "--status when not running exits 0"
[ "$(echo "$s" | field '["running"]')" = False ]; nfua_check $? "... not running" "$s"
python3 run.py --bogus >/dev/null 2>&1; nfua_check $([ $? = 2 ]; echo $?) "unknown option: exit 2"
python3 run.py --help | grep -q "Registry Editor"; nfua_check $? "--help"
python3 run.py --guards | grep -q "xfwm4/general/use_compositing"; nfua_check $? "--guards lists the compositor"
out=$(python3 run.py --query "$K" a_uint); nfua_check $? "--query a value"
echo "$out" | grep -q "a_uint    REG_DWORD    0xee6b2800 (4000000000)"; nfua_check $? "... reg query layout" "$out"
python3 run.py --query 'HKCU\Software\nosuch' >/dev/null 2>&1; nfua_check $([ $? = 1 ]; echo $?) "--query a missing key: exit 1"
python3 run.py --query 'hkcu/software/xfce/regedit-test' | grep -q '^HKEY_CURRENT_USER\\Software\\Xfce\\regedit-test\\types$'
nfua_check $? "--query lists subkeys"
python3 run.py --export 'HKCU\Software\Xfce\regedit-test' "$W/t.reg"; nfua_check $? "--export to a file"
[ "$(stat -c '%a' "$W/t.reg")" = "600" ]; nfua_check $? "... exported .reg has 0600 mode" "$(stat -c '%a' "$W/t.reg")"
head -1 "$W/t.reg" | grep -q "^NFUA Registry Editor Version 1.0$"; nfua_check $? "... header"
python3 run.py --export "$K" - | grep -q '^"an_int64"=x:-9000000000$'; nfua_check $? "--export - to stdout, exact int64"
sed -i 's/"an_int"=i:-5/"an_int"=i:77/' "$W/t.reg"
out=$(python3 run.py --import "$W/t.reg" --dry-run); nfua_check $? "--import --dry-run"
[ "$(echo "$out" | wc -l)" = 1 ] && echo "$out" | grep -q "an_int: i:-5 -> i:77"; nfua_check $? "... one change shown" "$out"
python3 run.py --query "$K" an_int | grep -q "(-5)"; nfua_check $? "... nothing written"
python3 run.py --import "$W/t.reg" >/dev/null; nfua_check $? "--import"
python3 run.py --query "$K" an_int | grep -q "(77)"; nfua_check $? "... written"
python3 run.py --changes | grep -q "Import t.reg (done)"; nfua_check $? "--changes shows the import"
python3 run.py --undo | grep -q "undone"; nfua_check $? "--undo"
python3 run.py --query "$K" an_int | grep -q "(-5)"; nfua_check $? "... back to -5"
printf 'NFUA Registry Editor Version 1.0\n[HKEY_CURRENT_USER\\Software\\Xfce\\xfwm4\\general]\n"use_compositing"=b:true\n' > "$W/bad.reg"
python3 run.py --import "$W/bad.reg" >/dev/null 2>"$W/err"; nfua_check $([ $? = 1 ]; echo $?) "--import of the compositor key needs --yes"
grep -q "WARNING (critical)" "$W/err" && grep -q "add --yes" "$W/err" &&
    python3 run.py --query 'HKCU\Software\Xfce\xfwm4\general' use_compositing | grep -q "(0)"
nfua_check $? "... red warning with the reason, nothing written" "$(cat "$W/err")"
python3 run.py --import "$W/bad.reg" --yes >/dev/null 2>&1 &&
    python3 run.py --query 'HKCU\Software\Xfce\xfwm4\general' use_compositing | grep -q "(1)"
nfua_check $? "--import --yes: the user may (sandbox copy)"
python3 run.py --undo >/dev/null 2>"$W/err"; nfua_check $([ $? = 1 ]; echo $?) "--undo of it needs --yes too" "$(cat "$W/err")"
python3 run.py --undo --yes | grep -q undone && python3 run.py --query 'HKCU\Software\Xfce\xfwm4\general' use_compositing | grep -q "(0)"
nfua_check $? "--undo --yes puts it back"
{ echo "Win10 Registry Editor Version 1.0"; tail -n +2 "$W/t.reg"; } > "$W/old.reg"   # header of the old name
python3 run.py --import "$W/old.reg" --dry-run >/dev/null 2>"$W/err"; nfua_check $? "--import takes an export of the old build" "$(cat "$W/err")"
python3 run.py --query 'HKCU\Software\Win10Shell' | head -1 | grep -qxF 'HKEY_CURRENT_USER\Software\NFUA'
nfua_check $? "a key path of the old name opens HKCU\Software\NFUA"
for var in CLAUDECODE ANTIGRAVITY_AGENT AGY_SESSION; do
    env $(env | awk -F= '/^(CLAUDE|ANTIGRAVITY_|AGY_)/{printf "-u %s ", $1}') "$var=1" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$(id -u)/bus" python3 run.py --import "$W/t.reg" 2>"$W/err" >/dev/null
    nfua_check $([ $? = 1 ]; echo $?) "agent session ($var) on the real bus: --import refused before any call"
    grep -q "automation session" "$W/err"; nfua_check $? "... saying why ($var)" "$(cat "$W/err")"
done

# A window of an older build (old socket name) is reused, not a second editor started.
python3 -c '
import os, sys, time
sys.path.insert(0, os.environ["NFUA_COMMON"])
from nfua_common import instance
srv = instance.SelectLineServer(instance.socket_path(sys.argv[1]), lambda line, pid: open(sys.argv[2], "a").write(line + "\n") and "OK")
srv.listen()
srv.start_thread()
time.sleep(8)' "$OLDN" "$W/oldsock.log" &
OLDPID=$!
wait_for '[ -S "$XDG_RUNTIME_DIR/$OLDN-$(id -u).sock" ]'
timeout 10 python3 run.py --key 'HKCU\Software\dconf'; rc=$?
grep -q "^SHOW.HKCU" "$W/oldsock.log" 2>/dev/null && [ $rc = 0 ] && [ "$(st | field '["running"]')" = False ]
nfua_check $? "an open window of the old build gets the SHOW (no second editor)" "rc=$rc $(cat "$W/oldsock.log" 2>&1)"
kill "$OLDPID" 2>/dev/null; wait "$OLDPID" 2>/dev/null

python3 run.py --key 'HKCU\Software\Xfce\xfwm4' >"$W/app.log" 2>&1 &
PID=$!
wait_for '[ "$(st | field "[\"running\"]")" = True ] && [ "$(st | field ".get(\"starting\", False)")" = False ]'
nfua_check $? "started: --status says running"
s=$(st)
[ "$(echo "$s" | field '["pid"]')" = "$PID" ] && echo "$s" | field '["key"]' | grep -q 'Xfce\\xfwm4$'
nfua_check $? "--status: our pid, --key at start" "$s"
timeout 10 python3 run.py --key 'HKCU\Software\NFUA'; nfua_check $? "a second start hands over"
wait_for 'st | field "[\"key\"]" | grep -q "NFUA$"'; nfua_check $? "... and switches the open window"
python3 run.py --do refresh >/dev/null; nfua_check $? "--do refresh"
python3 run.py --quit
wait_for '! kill -0 $PID 2>/dev/null'; nfua_check $? "--quit closes the window"
wait $PID; nfua_check $? "... exit code 0" "$(cat "$W/app.log")"
grep -q '"last_key": "Computer\\\\HKEY_CURRENT_USER\\\\Software\\\\NFUA"' "$HOME/.config/nfua/regedit/state.json"
nfua_check $? "last key remembered (as regedit's LastKey)"
grep -q '"Frames"' "$HOME/.config/nfua/regedit/state.json" && [ -s "$HOME/.config/nfua/regedit/.migrated-from" ] &&
    [ -s "$HOME/.config/$OLDN/state.json" ]
nfua_check $? "settings of the old build copied (a favorite kept), the old folder kept"
nfua_summary

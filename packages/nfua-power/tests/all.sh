#!/bin/bash
# All tests through the shared harness (nfua_common/testing/hidden.sh): private Xvfb, private
# D-Bus (which also stands in for the system bus: tests/fakelogind.py owns org.freedesktop.login1
# there), throwaway HOME, stand-in programs (tests/bin: xset, powerprofilesctl, nfua-taskbar,
# screen-off-keyonly, shutdown-countdown, notify-send, xfce4-power-manager). Never the real
# logind, never a real key press, suspend or shutdown; power.safe_system_bus() refuses a test
# session without its own DBUS_SYSTEM_BUS_ADDRESS. A stand-in UPower (tests/fakeupower.py) plays a
# desktop or a laptop. tests/realstate.py (read-only, outside the hidden session) proves the real
# inhibitors, plan, handler pid and files are unchanged after the run.
#   tests/all.sh [--shots]     --shots also renders shots/*.png (both looks, 200 %)
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -c 'import power; print(power.library_dir())') || exit 2
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {
    local label=$1; shift
    local out rc; out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1 | sed "s/^/$label: /"
    echo "$out" | grep '^FAIL'
    nfua_count "$out" "$rc" "$label"
}
SNAP=$(mktemp "${TMPDIR:-/tmp}/nfua-power-realstate.XXXXXX")
python3 -I tests/realstate.py snap "$SNAP"
python3 -m py_compile *.py tests/*.py; nfua_check $? "everything compiles"
step handler nfua_hidden --app nfua-power --timeout 300 -- python3 tests/handler_test.py
step laptop nfua_hidden --app nfua-power --timeout 300 -- python3 tests/laptop_test.py
step portability nfua_hidden --app nfua-power --look fonts --timeout 300 -- python3 tests/portability_test.py
step guard   nfua_hidden --app nfua-power --timeout 120 -- python3 tests/guard_test.py
step system  nfua_hidden --app nfua-power --timeout 300 -- python3 tests/system_test.py   # the package (install.py --system), live session, user install unchanged
step install nfua_hidden --app nfua-power --timeout 300 -- python3 tests/install_test.py
step appicon nfua_hidden --app nfua-power --timeout 120 -- python3 tests/appicon_test.py
step symbols nfua_offscreen python3 tests/symbols_test.py      # shared slots, no icon font
step ui      nfua_hidden --app nfua-power --look fonts --timeout 300 -- python3 tests/ui_test.py
step ui-laptop nfua_hidden --app nfua-power --look fonts --timeout 300 -- python3 tests/ui_laptop_test.py
step cooling nfua_hidden --app nfua-power --look fonts --timeout 300 -- python3 tests/cooling_timeouts_test.py
step fit     nfua_hidden --app nfua-power --look fonts --screen 1366x768 --scale 1 --timeout 200 -- python3 tests/fit_test.py   # X5: 1366x768 at 100 %
step rename  nfua_hidden --app nfua-power --timeout 300 -- python3 tests/rename_test.py   # the move from the old names (2026-11-20)
step place   nfua_hidden --app nfua-power --look fonts --timeout 120 -- python3 tests/place_test.py   # reopens at its last place (winstate.remember)
if [ "${1:-}" = "--shots" ]; then
    nfua_hidden --app nfua-power --look fonts --scale 2 --timeout 120 -- bash -c '
        export DBUS_SYSTEM_BUS_ADDRESS="$DBUS_SESSION_BUS_ADDRESS" PATH="$PWD/tests/bin:$PATH"
        python3 tests/fakelogind.py 2>/dev/null & L=$!; sleep 0.5
        python3 tests/shots.py shots
        python3 tests/fakeupower.py --laptop --on-battery --percent 73 2>/dev/null & U=$!; sleep 0.5
        python3 tests/shots.py shots -laptop; kill $U $L' 2>&1 | grep -c png | sed "s/^/shots: /"
fi
out=$(python3 -I tests/realstate.py compare "$SNAP" 2>&1); rc=$?
echo "$out" | grep -E "passed, [0-9]+ failed|^FAIL|^note" | sed "s/^/realstate: /"
nfua_count "$out" "$rc" realstate
rm -f "$SNAP"
nfua_summary

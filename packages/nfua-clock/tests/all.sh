#!/bin/bash
# Every test of Clock, through the shared harness only: never :0, never the real settings,
# state or theme file, a private bus with stand-ins for the notification server, the sound
# player, the Notification Center and Voice Commands; a fake clock (no real waiting).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "$NFUA_COMMON" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in *-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {
    local label=$1; shift
    local out rc; out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
ONLY=${ONLY:-}
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }
python3 -m py_compile run.py install.py nfua_clock/*.py nfua_clock/ui/*.py tests/*.py; nfua_check $? "everything compiles"
want engine  && step engine  nfua_noscreen python3 tests/test_engine.py
want holder  && step holder  nfua_hidden --app nfua-clock --no-wm --timeout 300 -- python3 tests/test_holder.py
want dark    && step dark    nfua_hidden --app nfua-clock --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py dark
want light   && step light   nfua_hidden --app nfua-clock --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py light
want place   && step place   nfua_hidden --app nfua-clock --look fonts --timeout 120 -- python3 tests/place_test.py   # reopens at its last place (winstate.remember)
want install && step install nfua_hidden --app nfua-clock --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want stage   && step stage   nfua_hidden --app nfua-clock --no-wm --look fonts --timeout 600 -- python3 tests/test_system_stage.py   # the package + the user install unchanged
want quick   && step quick   nfua_hidden --app nfua-clock --look fonts --timeout 300 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts -n 20 --app nfua-clock -- python3 run.py'
nfua_summary

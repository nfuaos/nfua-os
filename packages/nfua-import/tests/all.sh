#!/bin/bash
# Every test of Import photos and videos, through the shared harness only: never :0, never a
# real phone, camera or card (a stand-in gio and stand-in mounts), never the real home.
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
python3 -m py_compile run.py install.py nfua_import/*.py nfua_import/ui/*.py tests/*.py; nfua_check $? "everything compiles"
want engine  && step engine  nfua_noscreen python3 tests/test_engine.py
want dark    && step dark    nfua_hidden --app nfua-import --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py dark
want light   && step light   nfua_hidden --app nfua-import --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py light
want b2      && step b2      nfua_hidden --app nfua-import --screen 1366x768 --scale 1 --look fonts --timeout 300 -- python3 tests/b2_test.py
want place   && step place   nfua_hidden --app nfua-import --look fonts --timeout 120 -- python3 tests/place_test.py   # reopens at its last place (winstate.remember)
want signals && step signals nfua_hidden --app nfua-import --look fonts --timeout 120 -- python3 tests/signal_test.py
want install && step install nfua_hidden --app nfua-import --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want stage   && step stage   nfua_hidden --app nfua-import --no-wm --look fonts --timeout 600 -- python3 tests/test_system_stage.py   # the package + the user install unchanged
want quick   && step quick   nfua_hidden --app nfua-import --look fonts --timeout 300 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; NFUA_IMPORT_GIO=/bin/false nfua_quick_starts -n 20 --app nfua-import -- python3 run.py'
nfua_summary

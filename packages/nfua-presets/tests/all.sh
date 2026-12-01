#!/bin/bash
# Every test of Performance Presets, through the shared harness only: never :0, a fake home with
# stand-in Game Mode / Power Options / OSD / Desktop commands, every write inside the test's own
# folder (NFUA_PRESETS_FENCE). The real files a preset could change must be byte-identical after.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -c 'import sys; sys.path.insert(0, "nfua_presets"); import wire, os; print(os.environ["NFUA_COMMON"])') || exit 2
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {
    local label=$1; shift
    local out rc; out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
ONLY=${ONLY:-}
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }
REAL_BEFORE=$(python3 -I tests/real_files.py)
python3 -m py_compile run.py install.py nfua_presets/*.py nfua_presets/ui/*.py tests/*.py; nfua_check $? "everything compiles"
want engine && step engine nfua_noscreen python3 tests/engine_test.py
want gpu    && step gpu    nfua_noscreen python3 tests/gpu_test.py
want editor && step editor nfua_offscreen python3 tests/editor_test.py
want configurator && step configurator nfua_offscreen python3 tests/configurator_test.py
want dark   && step dark   nfua_hidden --app nfua-presets --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/wheel_test.py dark
want light  && step light  nfua_hidden --app nfua-presets --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/wheel_test.py light
want place  && step place  nfua_hidden --app nfua-presets --look fonts --timeout 120 -- python3 tests/place_test.py   # reopens at its last place (winstate.remember)
want install && step install nfua_hidden --app nfua-presets --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want system && step system nfua_noscreen python3 tests/system_stage.py   # the package layout (install.py --system --destdir) + the user install unchanged
REAL_AFTER=$(python3 -I tests/real_files.py)
[ "$REAL_BEFORE" = "$REAL_AFTER" ]; rc=$?
[ $rc = 0 ] || diff <(printf '%s\n' "$REAL_BEFORE") <(printf '%s\n' "$REAL_AFTER")
nfua_check $rc "the real files a preset could change are unchanged ($(printf '%s\n' "$REAL_AFTER" | wc -l) entries)"
nfua_summary

#!/bin/bash
# Every test of the Game Library, through the shared harness only: never :0, never the real Steam
# folder, Games folder, menu entries or settings (stand-in trees under the test's own folder, a
# throwaway HOME), stand-in commands for steam, Game Mode, Performance Presets and the overlay.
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
python3 -m py_compile run.py install.py nfua_games/*.py nfua_games/ui/*.py tests/*.py tools/*.py; nfua_check $? "everything compiles"
want engine  && step engine  nfua_hidden --app nfua-games --no-wm --timeout 300 -- python3 tests/test_engine.py
want steam   && step steam   nfua_hidden --app nfua-games --no-wm --timeout 300 -- python3 tests/test_steamopts.py
want shaders && step shaders nfua_hidden --app nfua-games --no-wm --timeout 300 -- python3 tests/test_shaders.py
want web     && step web     nfua_hidden --app nfua-games --no-wm --timeout 300 -- python3 tests/test_webapi.py
want setup   && step setup   nfua_hidden --app nfua-games --no-wm --timeout 300 -- python3 tests/test_setup.py
want steps   && step steps   nfua_hidden --app nfua-games --no-wm --look fonts --timeout 300 -- python3 tests/test_install.py
want sandbox && step sandbox nfua_hidden --app nfua-games --no-wm --timeout 300 -- python3 tests/test_sandbox.py
want fixes   && step fixes   nfua_hidden --app nfua-games --no-wm --look fonts --timeout 300 -- python3 tests/test_fixes.py
want picks   && step picks   nfua_hidden --app nfua-games --no-wm --timeout 300 -- python3 tests/test_picks.py
want dark    && step dark    nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py dark
want light   && step light   nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py light
want idark   && step idark   nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 400 -- python3 tests/gui_install_test.py dark
want ilight  && step ilight  nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 400 -- python3 tests/gui_install_test.py light
want bdark   && step bdark   nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 400 -- python3 tests/gui_big_test.py dark
want blight  && step blight  nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 400 -- python3 tests/gui_big_test.py light
want small   && step small   nfua_hidden --app nfua-games --screen 1366x768 --scale 1 --look fonts --timeout 300 -- python3 tests/gui_small_test.py   # X5: 1366x768 at 100 %
want clip    && step clip    nfua_hidden --app nfua-games --screen 3840x2160 --scale 1 --look fonts --timeout 300 -- python3 tests/gui_clip_test.py
want place   && step place   nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_place_test.py
want perfui  && step perfui  nfua_hidden --app nfua-games --screen 3840x2160 --scale 2 --look fonts --timeout 120 -- python3 tests/test_perf_ui.py
want signal  && step signal  nfua_hidden --app nfua-games --look fonts --timeout 120 -- python3 tests/test_signal.py
want install && step install nfua_hidden --app nfua-games --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want system  && step system  nfua_noscreen python3 tests/system_stage.py   # the package layout (install.py --system --destdir) + the user install unchanged
nfua_summary

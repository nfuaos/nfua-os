#!/bin/bash
# All tests, through the shared harness (nfua_common/testing/hidden.sh). Never :0, never the
# real volume or brightness: wpctl / pactl / ddcutil are the stand-ins in tests/stubs, MPRIS
# players are a stub file or a stand-in player on the PRIVATE bus, settings live in a throwaway
# folder, the panel runs on a private Xvfb + D-Bus + HOME at 200 % with xfwm4.
# Pictures: ~/.cache/nfua-osd-test/shots. A failed run keeps its work folder.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib=${NFUA_COMMON:-}
if [ -z "$lib" ]; then          # the library: next to this repo (a worktree after the main folder)
    for d in "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        [ -f "${d%/}/nfua_common/testing/hidden.sh" ] && { lib=${d%/}; break; }
    done
fi
. "${lib:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
export NFUA_COMMON=${lib:-$NFUA_COMMON_ROOT}
hidden() { nfua_hidden --app nfua-osd --look fonts --scale 2 --timeout 300 "$@"; }
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E '^(info:|PASS [0-9]+ quick|FAIL [0-9]+ quick)'
    echo "$label: $(echo "$out" | grep -E 'passed, [0-9]+ failed' | tail -1)"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
python3 -m py_compile *.py tests/*.py; nfua_check $? "everything compiles"
step cli         nfua_noscreen python3 tests/test_cli.py
step backlight   nfua_noscreen python3 tests/test_backlight.py
step keys-cli    nfua_noscreen python3 tests/test_keys.py cli
step system-stage nfua_noscreen python3 tests/system_stage.py   # the package layout (install.py --system --destdir)
step gui-dark    hidden -- python3 tests/gui_test.py dark
step gui-light   hidden -- python3 tests/gui_test.py light
step theme-file  hidden -- python3 tests/gui_test.py file
step compositor  hidden --compositor -- python3 tests/gui_test.py compositor
step edges       hidden -- python3 tests/gui_test.py edges
step screens     hidden --screen 5760x2160 -- python3 tests/gui_test.py screens
step mpris       hidden -- python3 tests/gui_test.py mpris
step nightlight  hidden -- python3 tests/test_nightlight.py
step keys-panel  hidden -- python3 tests/test_keys.py panel
step starts-quits hidden -- bash -c ". $_NFUA_TESTING_DIR/hidden.sh; nfua_quick_starts -n 40 --app nfua-osd -- python3 run.py --daemon"
step install     hidden -- bash tests/install_test.sh
nfua_summary

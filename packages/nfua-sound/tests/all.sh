#!/bin/bash
# All tests through the shared harness (nfua_common/testing/hidden.sh). Never touches :0, the real
# session bus or the real sound server: every pactl / parec / paplay is the stand-in of
# tests/fakepactl.py in the work folder, pa.tool() refuses any tool outside it, and PULSE_SERVER
# points nowhere. The dialogs run on a private Xvfb + private D-Bus + throwaway HOME.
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
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^\([0-9]\)/$label: \1/"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
E="--env PULSE_SERVER=unix:/nonexistent/nfua-sound-test"
python3 -m py_compile *.py tests/*.py; nfua_check $? "everything compiles"
step model     nfua_noscreen python3 tests/test_model.py          # sets its own PULSE_SERVER fence
step gui       nfua_hidden --app nfua-sound $E --look fonts,icons,themes --timeout 300 -- python3 tests/gui_test.py
step light     nfua_hidden --app nfua-sound $E --look fonts,icons,themes --timeout 200 -- python3 tests/theme_test.py light
step themefile nfua_hidden --app nfua-sound $E --look fonts,icons,themes --timeout 200 -- python3 tests/theme_test.py file
step fit       nfua_hidden --app nfua-sound $E --look fonts,icons,themes --screen 1366x768 --timeout 200 -- python3 tests/fit_test.py   # X5: 1366x768 at 100 %
step place     nfua_hidden --app nfua-sound $E --look fonts --timeout 200 -- python3 tests/place_test.py   # reopens at its last place (winstate.remember)
step processes nfua_hidden --app nfua-sound $E --look fonts --timeout 300 -- bash tests/proc_test.sh
step install   nfua_hidden --app nfua-sound --look fonts --timeout 120 -- bash tests/install_test.sh
step stage     nfua_hidden --app nfua-sound --look fonts --timeout 300 -- python3 tests/test_system_stage.py   # the package's staged install
quick() { nfua_hidden --app nfua-sound $E --look fonts --timeout 400 -- bash -c '
    . "$NFUA_COMMON/nfua_common/testing/hidden.sh"
    BIN=$(python3 tests/fakepactl.py install "$W/fake-quick"); export W="$W/fake-quick" NFUA_SOUND_SANDBOX="$W/fake-quick" PATH="$BIN:$PATH"
    nfua_quick_starts "$@"' quick "$@"; }
step quickstart  quick -n 40 --app nfua-sound -- python3 run.py
step quickhold   quick -n 40 --hold 0.3 --app nfua-sound -- python3 run.py
nfua_summary

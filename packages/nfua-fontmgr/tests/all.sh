#!/bin/bash
# All tests through the shared harness (nfua_common/testing/hidden.sh). Never touches :0, the real
# fonts, the real fontconfig folder or the real trash: every run has a throwaway HOME and a
# private fontconfig (tests/fixture.py) that sees only fonts copied into the work folder.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {         # the library: $NFUA_COMMON, else <apps>/nfua-common, else the folder next to us that has it
    local d home; home=$(getent passwd "$(id -u)" | cut -d: -f6)
    for d in "$NFUA_COMMON" "$(dirname "$PWD")/nfua-common" "$home/Claude/nfua-common" "$(dirname "$PWD")"/*/ "$home/Claude"/*/; do
        d=${d%/}
        case "$d" in *-dev) continue;; esac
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
python3 -m py_compile *.py tests/*.py; nfua_check $? "everything compiles"
step model   nfua_hidden --app nfua-fontmgr --look themes --no-wm --timeout 300 -- python3 tests/test_model.py
step dark    nfua_hidden --app nfua-fontmgr --look themes --timeout 300 -- python3 tests/gui_test.py dark
step light   nfua_hidden --app nfua-fontmgr --look themes --timeout 300 -- python3 tests/gui_test.py light
step install nfua_hidden --app nfua-fontmgr --look themes --timeout 120 -- bash tests/install_test.sh
step appicon nfua_hidden --app nfua-fontmgr --look themes --timeout 120 -- python3 tests/appicon_test.py
step stage   nfua_hidden --app nfua-fontmgr --look themes --timeout 300 -- python3 tests/test_system_stage.py   # the package's staged install
quick() { nfua_hidden --app nfua-fontmgr --look fonts --timeout 400 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts "$@"' quick "$@"; }
step quickstart quick -n 30 --app nfua-fontmgr -- python3 run.py
nfua_summary

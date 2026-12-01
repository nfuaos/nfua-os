#!/bin/bash
# Every test of Security, through the shared harness only: never :0, never the real home or the
# real system (stand-in commands + a fake system root, tests/standins.py; every write is in the
# test's own folder).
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
python3 -m py_compile run.py install.py nfua_security/*.py nfua_security/ui/*.py tests/*.py; nfua_check $? "everything compiles"
if git rev-parse --git-dir >/dev/null 2>&1; then
    missing=$(for f in run.py install.py nfua_security/*.py nfua_security/ui/*.py tests/*.py tests/*.sh assets/slots.json; do
        git ls-files --error-unmatch "$f" >/dev/null 2>&1 || echo "$f"; done)
    [ -z "$missing" ]; nfua_check $? "every program and test file is tracked (none hidden by .gitignore)" "$missing"
fi
out=$(PYTHONPATH="$NFUA_COMMON" python3 -m nfua_common.assets --check assets/slots.json 2>&1); nfua_check $? "the slot manifest checks out" "$(echo "$out" | tail -2)"
want checks  && step checks  nfua_noscreen python3 tests/test_checks.py
want geom    && step geom    nfua_noscreen python3 tests/test_ui_geometry.py
want dark    && step dark    nfua_hidden --app nfua-security --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py dark
want light   && step light   nfua_hidden --app nfua-security --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py light
want process && step process nfua_hidden --app nfua-security --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/proc_test.py
want place   && step place   nfua_hidden --app nfua-security --screen 3840x2160 --scale 2 --look fonts --timeout 120 -- python3 tests/place_test.py   # reopens at its last place (winstate.remember)
want install && step install nfua_hidden --app nfua-security --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want stage   && step stage   nfua_noscreen python3 tests/test_system_stage.py   # the package's staged install (M3)
want quick   && step quick   nfua_hidden --app nfua-security --look fonts --timeout 300 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts -n 20 --app nfua-security -- python3 tests/world_run.py "$W/quick"'
nfua_summary

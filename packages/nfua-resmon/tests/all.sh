#!/bin/bash
# Every test of Resource Monitor, through the shared harness only: never :0, never the real
# settings or theme file, signals only to the tests' own stand-in processes (by pid).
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
python3 -m py_compile run.py install.py nfua_resmon/*.py nfua_resmon/ui/*.py tests/*.py; nfua_check $? "everything compiles"
want sampler && step sampler nfua_noscreen python3 tests/test_sampler.py
want model   && step model   nfua_offscreen python3 tests/test_model.py
want live    && step live    nfua_noscreen python3 tests/test_live.py
want actions && step actions nfua_noscreen python3 tests/test_actions.py
want dark    && step dark    nfua_hidden --app nfua-resmon --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py dark
want light   && step light   nfua_hidden --app nfua-resmon --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py light
want fit     && step fit     nfua_hidden --app nfua-resmon --screen 1366x768 --scale 1 --look fonts --timeout 200 -- python3 tests/fit_test.py   # X5: 1366x768 at 100 %
want install && step install nfua_hidden --app nfua-resmon --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want signals && step signals nfua_hidden --app nfua-resmon --screen 3840x2160 --scale 2 --look fonts --timeout 120 -- python3 tests/signal_test.py
want perf    && step perf    nfua_hidden --app nfua-resmon --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/perf_test.py
want stage   && step stage   nfua_hidden --app nfua-resmon --no-wm --look fonts --timeout 300 -- python3 tests/test_system_stage.py   # the package's staged install
want quick   && step quick   nfua_hidden --app nfua-resmon --look fonts --timeout 300 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts -n 20 --app nfua-resmon -- python3 run.py'
nfua_summary

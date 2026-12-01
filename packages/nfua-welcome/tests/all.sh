#!/bin/bash
# Every test of Welcome, through the shared harness only: never :0, never the real home, the real
# keyboard or the real look (every program is a stand-in, every write is fenced into the test's folder).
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
python3 -m py_compile run.py install.py nfua_welcome/*.py nfua_welcome/ui/*.py tests/*.py tests/standins/standin.py
nfua_check $? "everything compiles"
want logic   && step logic   nfua_hidden --app nfua-welcome --no-wm --look fonts --timeout 300 -- python3 tests/test_logic.py
want net     && step net     nfua_offscreen python3 tests/test_network.py
want gpu     && step gpu     nfua_offscreen python3 tests/test_gpu.py
want starter && step starter nfua_offscreen python3 tests/test_starter.py
want dark    && step dark    nfua_hidden --app nfua-welcome --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py dark
want light   && step light   nfua_hidden --app nfua-welcome --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py light
want install && step install nfua_hidden --app nfua-welcome --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want system  && step system  nfua_hidden --app nfua-welcome --no-wm --look fonts --timeout 300 -- python3 tests/system_test.py
want signal && step signal  nfua_hidden --app nfua-welcome --look fonts --timeout 120 -- bash tests/signal_test.sh
want b2      && step b2      nfua_hidden --app nfua-welcome --screen 1366x768 --scale 1 --look fonts --timeout 300 -- python3 tests/b2_test.py
want quick   && step quick   nfua_hidden --app nfua-welcome --look fonts --timeout 300 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts -n 20 --app nfua-welcome -- python3 run.py'
nfua_summary

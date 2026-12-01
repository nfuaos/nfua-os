#!/bin/bash
# Every test of Phone Link, through the shared harness only. The network tests run inside their
# own user + network namespace (tests/netns.py): only loopback exists there, so no real phone,
# LAN or port is ever reached; files stay inside each test's /tmp/nfua-run-phonelink-* folder.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    # NFUA_COMMON is honoured exactly as given, dev trees included (a library gate tests against
    # its own dev tree); only the fallback scan skips the -dev worktrees.
    if [ -n "$NFUA_COMMON" ] && [ -f "${NFUA_COMMON%/}/nfua_common/testing/hidden.sh" ]; then
        echo "${NFUA_COMMON%/}"; return
    fi
    for d in "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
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
    echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
ONLY=${ONLY:-}
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }
python3 -m py_compile run.py install.py nfua_phonelink/*.py nfua_phonelink/ui/*.py nfua_phonelink/proto/*.py nfua_phonelink/plugins/*.py tests/*.py; nfua_check $? "everything compiles"
want units && step units nfua_noscreen python3 tests/test_units.py
want link  && step link  nfua_noscreen python3 tests/test_link.py
want plugins && step plugins nfua_noscreen python3 tests/test_plugins.py
want daemon && step daemon nfua_hidden --app nfua-phonelink --no-wm --look fonts --timeout 300 -- python3 tests/test_daemon.py
want dark    && step dark    nfua_hidden --app nfua-phonelink --no-wm --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py dark
want light   && step light   nfua_hidden --app nfua-phonelink --no-wm --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py light
want signals && step signals nfua_hidden --app nfua-phonelink --look fonts --timeout 120 -- python3 tests/signal_test.py
want fit     && step fit     nfua_hidden --app nfua-phonelink --no-wm --screen 1366x768 --scale 1 --look fonts --timeout 120 -- python3 tests/fit_test.py   # X5: 1366x768 at 100 %
want place   && step place   nfua_hidden --app nfua-phonelink --look fonts --timeout 120 -- python3 tests/place_test.py   # reopens at its last place (winstate.remember)
want install && step install nfua_hidden --app nfua-phonelink --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want stage   && step stage   nfua_hidden --app nfua-phonelink --no-wm --look fonts --timeout 400 -- python3 tests/test_system_stage.py
nfua_summary

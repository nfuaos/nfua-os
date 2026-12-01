#!/bin/bash
# All tests through the shared harness (nfua_common/testing/hidden.sh). Never touches :0, the
# real settings or a real package tool: the model test runs with no display, the window, the
# processes and the installer on a private Xvfb + private D-Bus + throwaway HOME, and every
# package tool is a stand-in (tests/fakebin.py) working on a fake package database. The only
# pass over the real machine is tests/live_readonly.py: it lists and simulates, nothing more.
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
FAILED=""
step() {        # step <label> <command...>: one line per suite, every FAIL line shown and kept
    local label=$1; shift
    local out rc; out=$("$@" 2>&1); rc=$?
    [ -n "${ALL_LOG:-}" ] && mkdir -p "$ALL_LOG" && printf '%s\n' "$out" > "$ALL_LOG/$label.log"
    local line; line=$(echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1 | sed "s/^\([a-z ]*: \)\?\([0-9]\)/$label: \2/")
    if [ -z "$line" ]; then          # the suite died or ran into the time limit: never silent
        line="$label: no result line (the suite did not finish)"
        out="$out"$'\n'"FAIL $label suite did not finish: $(echo "$out" | grep -v '^PASS' | tail -3 | tr '\n' ' ')"
    fi
    echo "$line"
    local fails; fails=$(echo "$out" | grep '^FAIL')
    if [ -n "$fails" ]; then
        echo "$fails"
        FAILED="$FAILED"$'\n'"$(echo "$fails" | sed "s/^FAIL /  [$label] /")"
    fi
    nfua_count "$out" "$rc"
}
python3 -m py_compile *.py tests/*.py; nfua_check $? "everything compiles"
step model     nfua_noscreen python3 tests/test_model.py
step gui       nfua_hidden --app nfua-programs --look fonts,icons,themes --scale 2 --timeout 400 -- python3 tests/gui_test.py
step theme-light nfua_hidden --app nfua-programs --look fonts,icons,themes --scale 2 --timeout 200 --env NFUA_SHELL_THEME=light -- python3 tests/theme_test.py light
step theme-file  nfua_hidden --app nfua-programs --look fonts,icons,themes --scale 2 --timeout 200 -- python3 tests/theme_test.py file
step processes nfua_hidden --app nfua-programs --look fonts --scale 2 --timeout 300 -- bash tests/proc_test.sh
step icon      nfua_offscreen python3 tests/icon_test.py
step install   nfua_hidden --app nfua-programs --look fonts --timeout 120 -- bash tests/install_test.sh
step stage     nfua_noscreen python3 tests/test_system_stage.py   # the package's staged install + the user install unchanged
step live      env NFUA_PROGRAMS_READONLY=1 python3 tests/live_readonly.py
if [ -n "$FAILED" ]; then echo "FAILED CHECKS:$FAILED"; fi
nfua_summary

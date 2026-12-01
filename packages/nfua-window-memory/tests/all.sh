#!/bin/bash
# nfua-window-memory: run the complete test suite (screenless + private Xvfb :100+).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
export NFUA_WM_ALL=1
export NFUA_WM_SPLIT=1

passed=0
failed=0
steps_failed=0

run_step() {
    local name=$1
    shift
    local t0 out rc p f
    t0=$(date +%s)
    out=$("$@" 2>&1)
    rc=$?
    printf '%s\n' "$out"
    p=$(printf '%s\n' "$out" | grep -c '^PASS\|^ok ')
    f=$(printf '%s\n' "$out" | grep -c '^FAIL')
    passed=$((passed + p))
    failed=$((failed + f))
    [ "$rc" -ne 0 ] && steps_failed=$((steps_failed + 1))
    echo "step $name: $p ok, $f not ok, exit $rc, $(( $(date +%s) - t0 )) s"
}

run_step edges python3 tests/edges_test.py
run_step names python3 tests/names_test.py
run_step stage python3 tests/test_system_stage.py
run_step track python3 tests/track_test.py
run_step app bash tests/app-test.sh

echo "TOTAL: $passed passed, $failed failed ($steps_failed step failure(s))"
[ "$failed" -eq 0 ] && [ "$steps_failed" -eq 0 ]

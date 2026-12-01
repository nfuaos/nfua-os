#!/bin/bash
# All tests through the shared harness: stand-in processes only (NFUA_GAMEMODE_TEST_ROOT = the
# test's own pid), a private Xvfb + D-Bus + HOME, never :0. A failed run keeps its folder in
# ~/.cache/nfua-gamemode-test/.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -c 'import wire, os; print(os.environ["NFUA_COMMON"])') || exit 2
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
hidden() {
    local work="$HOME/.cache/nfua-gamemode-test/run-$$-$1"; shift
    nfua_hidden --app nfua-gamemode --work "$work" --look fonts --timeout 300 -- "$@"
}
RC=0
# the account's real Game Mode files must be byte-identical after the suites (fails also when the
# user used Game Mode meanwhile: then run again)
OLD=$(python3 -c 'import wire; from nfua_common import apps; print(" ".join(apps.names("nfua-gamemode", "folder")[1:]))' 2>/dev/null)
REAL_BEFORE=$(python3 -I tests/real_files.py $OLD)
python3 -m py_compile *.py tests/*.py || RC=1
nfua_noscreen python3 tests/log_test.py || RC=1
nfua_noscreen python3 tests/topo_test.py || RC=1
hidden core python3 tests/core_test.py || RC=1
hidden gui python3 tests/gui_test.py || RC=1
hidden place python3 tests/place_test.py || RC=1      # reopens at its last place (winstate.remember)
hidden safety python3 tests/safety_test.py || RC=1
hidden tiers python3 tests/tiers_test.py || RC=1
hidden run python3 tests/run_test.py || RC=1
hidden watch python3 tests/watch_cost_test.py || RC=1
hidden jobs python3 tests/jobs_test.py || RC=1
hidden install bash tests/install_test.sh || RC=1
hidden appicon python3 tests/appicon_test.py || RC=1
nfua_noscreen python3 tests/system_stage.py || RC=1     # the package layout (install.py --system --destdir) + the user install unchanged
REAL_AFTER=$(python3 -I tests/real_files.py $OLD)
if [ "$REAL_BEFORE" = "$REAL_AFTER" ]; then
    echo "PASS the real Game Mode files are unchanged ($(printf '%s\n' "$REAL_AFTER" | wc -l) entries)"
else
    echo "FAIL the real Game Mode files changed during the tests:"
    diff <(printf '%s\n' "$REAL_BEFORE") <(printf '%s\n' "$REAL_AFTER")
    RC=1
fi
[ $RC = 0 ] && echo "ALL TESTS PASSED" || echo "TESTS FAILED"
exit $RC

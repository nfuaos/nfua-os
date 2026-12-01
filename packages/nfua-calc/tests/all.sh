#!/bin/bash
# All tests, through the shared harness (nfua_common/testing/hidden.sh). Never touches :0 or the
# real settings: the engine test runs with no display at all; the GUI and layout tests run on a
# private Xvfb + private D-Bus + throwaway HOME without a window manager (they drive the window
# themselves); the xfwm4 test starts its own xfwm4 with a copy of the user's xfwm4 settings and
# the user's real window theme (--look fonts,icons,themes). A failed run keeps its work folder
# (~/.cache/nfua-calc-test/run-*) for the logs.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
# the library: $NFUA_COMMON, else the folder wire.py finds (the README's spot, or until the live
# switch the sibling project folder that holds nfua_common)
[ -n "$NFUA_COMMON" ] || NFUA_COMMON=$(python3 -I -c 'import sys; sys.path.insert(0, "."); import wire; print(wire.LIB or "")')
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
hidden() {      # hidden <name> <look> <command...>
    local work="$HOME/.cache/nfua-calc-test/run-$$-$1" look=$2; shift 2
    nfua_hidden --app nfua-calc --work "$work" --no-wm --look "$look" --timeout 400 \
               --env NFUA_CALC_SERVER="$work/run/c.sock" \
               --env NFUA_CALC_RATES_URL=http://127.0.0.1:9/no-network-in-tests -- "$@"
}
RC=0
python3 -m py_compile *.py tests/*.py || RC=1
nfua_noscreen python3 tests/test_engine.py || RC=1
nfua_noscreen python3 tests/test_scientific.py || RC=1
hidden currency fonts env NFUA_CALC_SHOTS="${NFUA_CALC_SHOTS:-}" python3 tests/currency_test.py || RC=1
hidden gui fonts python3 tests/gui_test.py || RC=1
hidden layout fonts python3 tests/layout_test.py || RC=1
hidden wm fonts,icons,themes python3 tests/wm_test.py || RC=1
hidden hooks fonts python3 tests/hooks_test.py || RC=1
hidden sci fonts env NFUA_CALC_SHOTS="${NFUA_CALC_SHOTS:-}" python3 tests/sci_gui_test.py || RC=1
hidden nfua fonts python3 tests/nfua_test.py || RC=1
hidden appicon fonts python3 tests/appicon_test.py || RC=1
hidden stage fonts python3 tests/test_system_stage.py || RC=1     # the package's staged install + the user install unchanged
hidden theme fonts env NFUA_CALC_SHOTS="${NFUA_CALC_SHOTS:-}" python3 tests/theme_test.py || RC=1
hidden quick fonts bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts -n 40 --app nfua-calc -- python3 run.py' || RC=1
[ $RC = 0 ] && echo "ALL TESTS PASSED" || echo "TESTS FAILED"
exit $RC

#!/bin/bash
# All tests, through the shared harness (nfua_common/testing/hidden.sh). Never touches :0, the real
# settings or the real Win+R: the resolver and command-line tests run with no display at all; the
# box, the processes and the installer run on a private Xvfb + private D-Bus + private xfconfd +
# throwaway HOME with xfwm4 and the real look linked read-only. Every launch goes to the
# NFUA_RUN_DRYRUN stand-in; the stand-in programs log it if one is ever started (checked empty).
# A failed run keeps its work folder (~/.cache/nfua-run-test/run-*) for the logs.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
# the library: $NFUA_COMMON, else the folder wire.py finds (the README's spot, or until the live
# switch the sibling project folder that holds nfua_common)
[ -n "$NFUA_COMMON" ] || NFUA_COMMON=$(python3 -I -c 'import os, sys; sys.path.insert(0, "."); import wire; print(wire.LIB or os.path.dirname(os.path.dirname(wire.paths.__file__)))')
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
hidden() {      # hidden <look> <command...>
    local look=$1; shift
    nfua_hidden --app nfua-run --look "$look" --timeout 300 -- "$@"
}
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E '^(cold start|second start|PASS [0-9]+ quick|FAIL [0-9]+ quick)'
    echo "$label: $(echo "$out" | grep -E 'passed, [0-9]+ failed' | tail -1)"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
python3 -m py_compile *.py tests/*.py; nfua_check $? "everything compiles"
PYTHONPATH="$NFUA_COMMON" python3 -m nfua_common.assets --check assets/slots.json >/dev/null; nfua_check $? "icon slot manifest (assets/slots.json) is valid"
step resolver   nfua_noscreen python3 tests/test_resolver.py
step cli        nfua_noscreen python3 tests/test_cli.py
step system-stage nfua_noscreen python3 tests/system_stage.py   # the package layout (install.py --system --destdir)
step gui        hidden fonts,icons,themes python3 tests/gui_test.py
step filedialog nfua_hidden --app nfua-run --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py   # Browse... = the shell's file dialog (stand-in portal)
step keys       hidden fonts,icons,themes python3 tests/gui_keys.py
step edges       hidden fonts,icons,themes python3 tests/gui_edges.py
step theme-dark  hidden fonts,icons,themes python3 tests/gui_theme.py dark
step theme-light hidden fonts,icons,themes python3 tests/gui_theme.py light
step theme-file  hidden fonts,icons,themes python3 tests/gui_theme.py file
step processes  hidden fonts,icons,themes python3 tests/gui_proc.py
step starts-quits hidden fonts,icons,themes bash -c ". $_NFUA_TESTING_DIR/hidden.sh; nfua_quick_starts -n 40 --app nfua-run -- python3 run.py"
step install    hidden fonts bash tests/install_test.sh
step appicon    hidden fonts python3 tests/appicon_test.py
step studio-icon hidden fonts,icons,themes python3 tests/studio_icon_test.py   # the user's NFUA Studio icon choice wins
nfua_summary

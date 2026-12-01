#!/bin/bash
# All tests on the stand-in machine (tests/sandbox.sh): never :0, never the real settings stores,
# the real apps or the real theme file.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(cd "$(dirname "$(realpath "$0")")/../.." && pwd)/nfua-common}/nfua_common/testing/hidden.sh"
step() {
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^\([0-9]\)/$label: \1/"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
python3 -m py_compile *.py tests/*.py; nfua_check $? "everything compiles"
step model     bash tests/sandbox.sh model 240 -- python3 tests/test_model.py
step dark      env REGEDIT_LOOK=fonts,icons,themes bash tests/sandbox.sh dark 300 -- python3 tests/gui_test.py dark
step light     env REGEDIT_LOOK=fonts,icons,themes bash tests/sandbox.sh light 300 -- python3 tests/gui_test.py light
step live      bash tests/sandbox.sh live 200 -- python3 tests/gui_test.py live
step polish    env REGEDIT_SCREEN=1366x768 REGEDIT_SCALE=1 bash tests/sandbox.sh polish 200 -- python3 tests/polish_test.py   # 1366x768 at 100 %, mnemonics, fonts by role
step processes bash tests/sandbox.sh proc 240 -- bash tests/proc_test.sh
step install   nfua_hidden --app nfua-regedit --look fonts --timeout 120 -- bash tests/install_test.sh
step appicon   nfua_hidden --app nfua-regedit --look fonts --timeout 120 -- python3 tests/appicon_test.py
step filedialog nfua_hidden --app nfua-regedit --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py   # Export / Import = the shell's file dialog (stand-in portal)
step stage     nfua_hidden --app nfua-regedit --look fonts --timeout 300 -- python3 tests/test_system_stage.py   # the package's staged install
step quickstart bash tests/sandbox.sh quick 400 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts -n 30 --app nfua-regedit -- python3 run.py'
nfua_summary

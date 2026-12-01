#!/bin/bash
# All tests through the shared harness: never :0, never the real settings or theme file.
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
step() {
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^\([0-9]\)/$label: \1/"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
python3 -m py_compile *.py tests/*.py; nfua_check $? "everything compiles"
step model     nfua_noscreen python3 tests/test_model.py
step dark      nfua_hidden --app nfua-msinfo --look fonts,icons,themes --timeout 200 -- python3 tests/gui_test.py dark
step light     nfua_hidden --app nfua-msinfo --look fonts,icons,themes --timeout 200 -- python3 tests/gui_test.py light
step live      nfua_hidden --app nfua-msinfo --look fonts,icons,themes --timeout 200 -- python3 tests/gui_test.py live
step fit       nfua_hidden --app nfua-msinfo --look fonts,icons,themes --screen 1366x768 --timeout 200 -- python3 tests/fit_test.py   # X5: 1366x768 at 100 %
step processes nfua_hidden --app nfua-msinfo --look fonts --timeout 200 -- bash tests/proc_test.sh
step install   nfua_hidden --app nfua-msinfo --look fonts --timeout 120 -- bash tests/install_test.sh
step stage     nfua_noscreen python3 tests/system_stage_test.py   # M3: install.py --system --destdir + the user install as before
step appicon   nfua_hidden --app nfua-msinfo --look fonts --timeout 120 -- python3 tests/appicon_test.py
step filedialog nfua_hidden --app nfua-msinfo --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py   # Export = the shell's file dialog (stand-in portal)
quick() { nfua_hidden --app nfua-msinfo --look fonts --timeout 400 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; export NFUA_MSINFO_ROOT=$W/qroot; python3 tests/fixture.py $NFUA_MSINFO_ROOT >/dev/null; nfua_quick_starts "$@"' quick "$@"; }
step quickstart quick -n 30 --app nfua-msinfo -- python3 run.py
nfua_summary

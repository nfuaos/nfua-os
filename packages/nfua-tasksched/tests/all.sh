#!/bin/bash
# All tests through the shared harness (nfua_common/testing/hidden.sh). Never touches :0, the real
# settings or the real schedule: the model test runs with no display and a scratch HOME, the window,
# the processes and the installer run on a private Xvfb + private D-Bus + throwaway HOME, always with
# the stand-in systemctl / journalctl / crontab ($NFUA_TASKSCHED_BIN). Nothing here talks to the real
# systemd managers; the read-only pass over the real machine is tests/real_scan.py, by hand only.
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
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^\([0-9]\)/$label: \1/"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
python3 -m py_compile *.py tests/*.py tests/fake/*.py; nfua_check $? "everything compiles"
step model     nfua_noscreen python3 tests/test_model.py
step gui       nfua_hidden --app nfua-tasksched --look fonts,icons,themes --timeout 300 -- python3 -u tests/gui_test.py
step fit       nfua_hidden --app nfua-tasksched --look fonts,icons,themes --screen 1366x768 --timeout 200 -- python3 -u tests/fit_test.py   # X5: 1366x768 at 100 %
step processes nfua_hidden --app nfua-tasksched --look fonts --timeout 300 -- bash tests/proc_test.sh
step health    nfua_noscreen bash tests/health_test.sh
step install   nfua_hidden --app nfua-tasksched --look fonts --timeout 120 -- bash tests/install_test.sh
step stage     nfua_noscreen python3 tests/test_system_stage.py   # the package's staged install + the user install unchanged
step appicon   nfua_hidden --app nfua-tasksched --look fonts --timeout 120 -- python3 tests/appicon_test.py
step filedialog nfua_hidden --app nfua-tasksched --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py   # Browse / Export Task = the shell's file dialog (stand-in portal)
quick() { nfua_hidden --app nfua-tasksched --look fonts --timeout 400 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; eval "$(python3 tests/fixture.py "$W/fake")"; nfua_quick_starts "$@"' quick "$@"; }
step quickstart  quick -n 40 --app nfua-tasksched -- python3 run.py
step quickhold   quick -n 40 --hold 0.3 --app nfua-tasksched -- python3 run.py
nfua_summary

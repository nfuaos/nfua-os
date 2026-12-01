#!/bin/bash
# All tests through the shared harness (nfua_common/testing/hidden.sh). Never touches :0, the real
# settings or a real systemd manager: every step runs against the two stand-in managers
# (tests/fake/fakesysd.py, peer-to-peer D-Bus sockets in the work folder; $NFUA_SERVICES_*_ADDRESS),
# the model with no display and a scratch HOME, the window, the processes and the installer on a
# private Xvfb + private D-Bus + throwaway HOME. Inside a harness the real managers are refused
# outright (sysbus.BusRefused), even for reading.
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
step gui       nfua_hidden --app nfua-services --look fonts,icons,themes --timeout 300 -- python3 -u tests/gui_test.py
step polish    nfua_hidden --app nfua-services --look fonts,icons,themes --screen 1366x768 --scale 1 --timeout 200 -- python3 -u tests/polish_test.py   # wave B2: 1366x768 at 100 %, & in names, font roles
step processes nfua_hidden --app nfua-services --look fonts --timeout 300 -- bash tests/proc_test.sh
step install   nfua_hidden --app nfua-services --look fonts --timeout 120 -- bash tests/install_test.sh
step stage     nfua_noscreen python3 tests/test_system_stage.py   # the package's staged install + the user install unchanged
step appicon   nfua_hidden --app nfua-services --look fonts --timeout 120 -- python3 tests/appicon_test.py
step filedialog nfua_hidden --app nfua-services --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py   # Export List = the shell's file dialog (stand-in portal)
quick() { nfua_hidden --app nfua-services --look fonts --timeout 400 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; eval "$(python3 tests/fixture.py "$W/fake")"; trap "kill \$NFUA_SERVICES_FAKE_PIDS 2>/dev/null" EXIT; nfua_quick_starts "$@"' quick "$@"; }
step quickstart  quick -n 30 --app nfua-services -- python3 run.py
step quickhold   quick -n 30 --hold 0.3 --app nfua-services -- python3 run.py
nfua_summary

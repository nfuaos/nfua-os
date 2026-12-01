#!/bin/bash
# Computer Management's tests. Hidden screens (:100 and up) and no screen only; stand-in apps for
# the GUI suite; the real-apps pass embeds the six apps' LIVE folders (read only), every app's own
# gate in force. Nothing outside a sandbox HOME is written.
set -u
cd "$(dirname "$(realpath "$0")")" || exit 2
lib() {
    local d
    for d in "${NFUA_COMMON:-}" "$(dirname "$(dirname "$PWD")")/nfua-common" "$(dirname "$(dirname "$PWD")")"/*/; do
        d=${d%/}
        case "$d" in ""|*-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
LOGS=$(mktemp -d "${TMPDIR:-/tmp}/compmgmt-tests-XXXXXX")
run() {   # name, command...
    local name=$1; shift
    "$@" >"$LOGS/$name.log" 2>&1
    nfua_count -f "$LOGS/$name.log"
    grep -h '^FAIL' "$LOGS/$name.log"
    echo "$name: $(grep -c '^PASS' "$LOGS/$name.log") passed, $(grep -c '^FAIL' "$LOGS/$name.log") failed"
}
python3 -m py_compile ../*.py ./*.py; nfua_check $? "everything compiles"
run units nfua_noscreen python3 test_units.py
run install nfua_hidden --app nfua-compmgmt-install --timeout 120 -- python3 install_test.py
run stage nfua_noscreen python3 system_stage_test.py   # M3: install.py --system --destdir + the user install as before
run gui nfua_hidden --app nfua-compmgmt-test --timeout 300 -- python3 gui_test.py
if [ "${NFUA_COMPMGMT_SKIP_REAL:-${WIN10COMPMGMT_SKIP_REAL:-0}}" != 1 ]; then
    run real nfua_hidden --app nfua-compmgmt-real --timeout 300 --env REAL_CHECK=1 -- python3 realapps.py "$LOGS/shots"
fi
run polish nfua_hidden --app nfua-compmgmt-polish --screen 1366x768 --scale 1 --timeout 200 -- python3 polish_test.py
run appicon nfua_hidden --app nfua-compmgmt-icon --timeout 120 -- python3 appicon_test.py
run quickstarts nfua_hidden --app nfua-compmgmt-qs --timeout 300 --env NFUA_COMPMGMT_APPS=/nonexistent -- \
    bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts -n 20 --app nfua-compmgmt -- python3 ../run.py'
case "$LOGS" in "${TMPDIR:-/tmp}"/compmgmt-tests-??????) rm -rf -- "$LOGS";; esac
nfua_summary

#!/bin/bash
# Every test of Devices and Printers, through the shared harness only: never :0, never the real
# system bus, CUPS, BlueZ or udisks (stand-ins on a private bus and stand-in print commands).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib=${NFUA_COMMON:-}
if [ -z "$lib" ]; then          # the harness may name the library under its older variable
    for v in $(compgen -e); do
        case $v in *COMMON) [ -f "${!v}/nfua_common/testing/hidden.sh" ] && { lib=${!v}; break; } ;; esac
    done
fi
. "${lib:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
export NFUA_COMMON=$lib

python3 -m py_compile run.py install.py nfua_devices/*.py tests/*.py tests/fake/*.py; nfua_check $? "everything compiles"
SHOTS="$(getent passwd "$(id -u)" | cut -d: -f6)/.cache/nfua-devices-test/shots"
mkdir -p "$SHOTS"
hid() { nfua_hidden --app nfua-devices --look fonts,icons --timeout 300 --env NFUA_DEVICES_SHOTS="$SHOTS" "$@"; }
step() {   # step NAME command...: run, show its output in the log, count it
    local name=$1; shift
    echo "== $name"
    out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -vE "^PASS "
    nfua_count "$out" "$rc"
}
# the REAL printing state (read from the file system and the process list only, no bus): the
# suite must leave it exactly as it found it (today: every CUPS unit disabled, no cupsd)
real_cups() {
    for u in cups.socket cups.path cups.service cups-browsed.service; do
        printf '%s:' "$u"; ls /etc/systemd/system/*.wants/"$u" 2>/dev/null | tr '\n' ' '; echo
    done
    printf 'cupsd running: '; pgrep -x cupsd >/dev/null && echo yes || echo no
    printf 'cups-browsed running: '; pgrep -x cups-browsed >/dev/null && echo yes || echo no
}
REAL_BEFORE=$(real_cups)
echo "== real printing state before"; echo "$REAL_BEFORE"
step model hid --no-wm -- bash tests/with_stand.sh -- python3 tests/test_model.py
step peers hid --no-wm -- python3 tests/test_peers.py
step gate hid --no-wm -- bash tests/with_stand.sh -- python3 tests/test_gate.py
step gui hid -- bash tests/with_stand.sh -- python3 tests/gui_test.py full
step service-off hid -- bash tests/with_stand.sh --cups off -- python3 tests/gui_test.py service-off
step polkit-no hid -- bash tests/with_stand.sh --deny RemoveDevice,Pair -- python3 tests/gui_test.py deny
step printing-deny hid -- bash tests/with_stand.sh --cups off --deny EnableUnitFiles -- python3 tests/gui_test.py printing-deny
step no-avahi hid -- bash tests/with_stand.sh --avahi absent -- python3 tests/gui_test.py no-avahi
step no-adapter hid -- bash tests/with_stand.sh --bt none -- python3 tests/gui_test.py no-adapter
step no-bluez hid -- bash tests/with_stand.sh --bt absent -- python3 tests/gui_test.py no-service
step bt-off hid -- bash tests/with_stand.sh --bt off -- python3 tests/gui_test.py bt-off
step fit1366 nfua_hidden --app nfua-devices --screen 1366x768 --scale 1 --look fonts,icons --timeout 300 -- bash tests/with_stand.sh -- python3 tests/fit_test.py   # X5
step install hid --no-wm -- bash tests/install_test.sh
step stage nfua_noscreen python3 tests/system_stage_test.py   # M3: install.py --system --destdir + the user install as before
REAL_AFTER=$(real_cups)
[ "$REAL_BEFORE" = "$REAL_AFTER" ]; nfua_check $? "the real CUPS units and daemons are as before the suite"
echo "== real printing state after (unchanged above; today it is off: CUPS disabled, no cupsd)"; echo "$REAL_AFTER"
nfua_summary

#!/bin/bash
# All tests. Never touches :0, the real system bus, AccountsService, /etc/passwd, /etc/shadow, /etc/group,
# /etc/lightdm, ~/.face or the keyring:
#  - a stand-in AccountsService + logind + polkit (+ helper) on a PRIVATE bus (tests/fake_system.py);
#  - windows on a private hidden screen + private D-Bus + throwaway HOME (nfua_hidden, display :100 and up);
#  - the installer in the throwaway HOME.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -c 'import wire; print(wire.library_dir())') || exit 2   # the library (wire.py finds it)
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^\([0-9]\)/$label: \1/"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
REALSYS=$(mktemp "${TMPDIR:-/tmp}/nfua-acc-realsys-XXXXXX.json")
python3 tests/realsys.py snapshot "$REALSYS"; nfua_check $? "snapshot of the real helper / D-Bus / polkit / state files"
python3 -m py_compile *.py helper/*.py tests/*.py; nfua_check $? "everything compiles"
! grep -nE "shell=True|os\.system|os\.popen|[\"']pkexec[\"']" *.py; nfua_check $? "no shell, no pkexec in the program"
step backend   nfua_noscreen python3 -W ignore::DeprecationWarning tests/test_backend.py
step avatars   nfua_noscreen python3 -W ignore::DeprecationWarning tests/test_avatars.py
step helper    nfua_noscreen python3 -W ignore::DeprecationWarning tests/test_helper.py
step gui       nfua_hidden --app nfua-accounts --look fonts,icons,themes --timeout 500 -- python3 -u -W ignore::DeprecationWarning tests/gui_test.py
step processes nfua_hidden --app nfua-accounts --look fonts --timeout 300 -- python3 -u -W ignore::DeprecationWarning tests/proc_test.py
step embed     nfua_hidden --app nfua-accounts --look fonts,icons,themes --timeout 300 -- python3 -u -W ignore::DeprecationWarning tests/embed_test.py
step install   nfua_hidden --app nfua-accounts --look fonts --timeout 120 -- bash tests/install_test.sh
step systemstage nfua_noscreen python3 tests/system_stage_test.py   # M3: the package's staged install (helper in /usr/libexec/nfua), this PC's user install unchanged, --helper refuses where the package is
step appicon   nfua_hidden --app nfua-accounts --look fonts --timeout 120 -- python3 tests/appicon_test.py
step adminshield nfua_noscreen python3 tests/adminshield_test.py
step filedialog nfua_hidden --app nfua-accounts --look fonts --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py   # Browse... = the shell's file dialog (stand-in portal)
quick() { nfua_hidden --app nfua-accounts --look fonts --timeout 400 -- python3 -W ignore::DeprecationWarning tests/quick.py "$@"; }
step quickstart quick -n 25
step quickhold  quick -n 15 --hold 0.4
out=$(python3 tests/realsys.py compare "$REALSYS" 2>&1); rc=$?
echo "$out" | grep '^FAIL'; nfua_count "$out" "$rc" realsys   # its "N passed" line stays inside: shown, it would break the runner's total
case "$REALSYS" in "${TMPDIR:-/tmp}"/nfua-acc-realsys-*.json) rm -f -- "$REALSYS";; esac
nfua_summary

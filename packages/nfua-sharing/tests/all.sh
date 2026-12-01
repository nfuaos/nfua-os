#!/bin/bash
# All of the sharing app's tests through the shared harness (nfua_common/testing/hidden.sh).
# Never the real smb.conf, usershares, passdb, smbd, systemd, polkit or system bus: a private
# smb.conf + usershare folder (the real `net usershare` with -s only), stand-in systemctl /
# smbpasswd / pdbedit / smbcontrol, traps for sudo / pkexec / the real programs, a private
# dbus-daemon for the root service's code, and a real smbd only inside a private user + network
# namespace (loopback only). Windows on private hidden screens only.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(dirname "$PWD")/nfua-common}/nfua_common/testing/hidden.sh"
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out; out=$("$@" 2>&1)
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts|^SKIP" | tail -1 | sed "s/^\([0-9]\)/$label: \1/"
    echo "$out" | grep '^FAIL'
    nfua_count "$out"
}
GUARD=$(mktemp "${TMPDIR:-/tmp}/nfua-sharing-guard-XXXXXX")
python3 tests/host_guard.py snapshot "$GUARD"
python3 -m py_compile *.py service/*.py tests/*.py; nfua_check $? "everything compiles"
step shares   nfua_noscreen python3 tests/test_shares.py
step service  nfua_noscreen python3 tests/test_service.py
step smbd     nfua_noscreen prlimit --core=1 unshare --net --map-root-user --map-auto --setgroups allow python3 tests/smbd_test.py
[ -f tests/gui_test.py ] && step gui nfua_hidden --app nfua-sharing --look fonts,icons,themes --timeout 400 -- python3 -u tests/gui_test.py
step place   nfua_hidden --app nfua-sharing --look fonts --timeout 200 -- python3 -u tests/place_test.py   # reopens at its last place (winstate.remember)
[ -f tests/install_test.sh ] && step install nfua_hidden --app nfua-sharing --look fonts --timeout 120 -- bash tests/install_test.sh
step systemstage nfua_noscreen python3 tests/system_stage_test.py   # M3: the package's staged install (service in /usr/libexec/nfua, nothing in /etc), its postrm, this PC's user install unchanged, install.py refuses where the package is
step rootrename nfua_hidden --app nfua-sharing --look fonts --timeout 180 -- bash tests/rootrename_test.sh
step appicon  nfua_hidden --app nfua-sharing --look fonts --timeout 120 -- python3 tests/appicon_test.py
step adminshield nfua_noscreen python3 tests/adminshield_test.py
quick() { nfua_hidden --app nfua-sharing --look fonts --env NFUA_SHARING_SCALE=2 --timeout 400 -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; eval "$(python3 tests/fixture.py "$W/fx")"; nfua_quick_starts "$@"' quick "$@"; }
step quickstart  quick -n 20 --app nfua-sharing -- python3 run.py --advanced
step quickhold   quick -n 20 --hold 0.3 --app nfua-sharing -- python3 run.py --advanced
step hostguard  python3 tests/host_guard.py check "$GUARD"     # the real install: untouched by every suite
rm -f -- "$GUARD"
nfua_summary

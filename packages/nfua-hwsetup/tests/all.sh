#!/bin/bash
# Every suite of nfua-hwsetup through the shared harness. Nothing real is ever changed: each test builds
# its own fake sysfs, fake root and fake HOME in its own temporary folder, sudo is a stand-in that only
# records a call, and the last step checks that every real place this project could write is unchanged.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
if [ -z "${NFUA_COMMON:-}" ]; then
    for d in ../nfua-common ../*/; do
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { NFUA_COMMON=$(cd "$d" && pwd); break; }
    done
fi
export NFUA_COMMON="${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}"
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out rc; out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1 | sed "s/^/$label: /"
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
before=$(nfua_noscreen python3 -I tests/real_snapshot.py)
find . -name "*.py" -not -path "./.git/*" -print0 | xargs -0 python3 -m py_compile 2>&1; nfua_check $? "everything compiles"
python3 -I -c "import ast,sys; ast.parse(open(sys.argv[1]).read())" system/90-nfua-route-heal; nfua_check $? "the dispatcher script compiles"
sh -n system/nfua-gpu-firstboot; nfua_check $? "the first-boot script parses (sh -n)"
python3 -I -c "import sys, xml.dom.minidom as m; [m.parse(f) for f in sys.argv[1:]]" system/*.conf system/*.policy; nfua_check $? "the D-Bus and polkit files are well-formed XML"
! grep -d skip -nE "shell=True|os\.system|pkexec" install.py nfua_hwsetup/*.py system/*; nfua_check $? "no shell or pkexec in the code"
! grep -d skip -nE "\bpkill\b|\bkillall\b|systemctl (restart|stop)|lightdm" install.py nfua_hwsetup/*.py system/*; nfua_check $? "never kills, restarts services or touches the display manager"
step detect    nfua_noscreen python3 tests/test_detect.py
step system    nfua_noscreen python3 tests/test_system.py
step user      nfua_noscreen python3 tests/test_user.py
step routeheal nfua_noscreen python3 tests/test_routeheal.py
step distro    nfua_noscreen python3 tests/test_distro.py
step firstboot nfua_noscreen python3 tests/test_firstboot.py
step boot      nfua_noscreen python3 tests/test_boot.py
step helper    nfua_noscreen python3 tests/test_helper.py
step grubname  nfua_noscreen python3 tests/test_grubname.py
step package   nfua_noscreen python3 tests/test_package.py
step real      nfua_noscreen python3 tests/test_real.py
after=$(nfua_noscreen python3 -I tests/real_snapshot.py)
[ "$before" = "$after" ]; nfua_check $? "the real system folders, ARP values, PCI port power settings and home files are unchanged" "$before -> $after"
nfua_summary

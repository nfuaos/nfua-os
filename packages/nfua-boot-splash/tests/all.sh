#!/bin/bash
# Every suite of nfua-boot-splash through the shared harness. Nothing real is ever changed: the installer
# runs into fake roots only ($NFUA_BOOT_SPLASH_ROOT), sudo is never called, and the last step checks that
# the real theme folder, the default.plymouth choice and the backup folder are unchanged.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
if [ -z "${NFUA_COMMON:-}" ]; then
    for d in ../nfua-common ../*/; do
        d=${d%/}
        case "$d" in *-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { NFUA_COMMON=$(cd "$d" && pwd); break; }
    done
fi
[ -n "${NFUA_COMMON:-}" ] && [ -f "$NFUA_COMMON/nfua_common/testing/hidden.sh" ] || { echo "nfua-common not found (set NFUA_COMMON)" >&2; exit 2; }
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {        # step <label> <command...>: one line per suite, every FAIL line shown
    local label=$1; shift
    local out rc; out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1 | sed "s/^/$label: /"
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
real_state() {
    for p in /usr/share/plymouth/themes/nfua /etc/alternatives/default.plymouth /var/backups/nfua-boot-splash; do
        printf '%s ' "$p"; { readlink "$p" || true; ls -la --time-style=+%s "$p" 2>/dev/null | sha256sum; } | tr '\n' ' '; echo
    done
}
before=$(real_state)
find . -name "*.py" -not -path "./.git/*" -print0 | xargs -0 python3 -m py_compile 2>&1; nfua_check $? "everything compiles"
! grep -d skip -nE "shell=True|os\.system|pkexec" install.py tests/*.py; nfua_check $? "no shell or pkexec in the code"
nfua_noscreen python3 -I install.py --check >/dev/null; nfua_check $? "install.py --check: the theme folder is sound"
step theme   nfua_noscreen python3 tests/test_theme.py
step install nfua_noscreen python3 tests/test_install.py
after=$(real_state)
[ "$before" = "$after" ]; nfua_check $? "the real theme folder, default.plymouth and the backup folder are unchanged" "$before -> $after"
nfua_summary

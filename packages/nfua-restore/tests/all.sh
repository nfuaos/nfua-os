#!/bin/bash
# Every suite of Restore points through the shared harness. Nothing real is ever snapshotted, restored or
# deleted: each test builds a fake root tree in its own temporary folder (the engine refuses any root without
# its `standin/` marker, and the real system as a normal user), the real rsync runs through a wrapper that
# refuses paths outside the test folder, the root helper runs on a private bus with a stand-in polkit, and the
# last step checks that the real /var/lib/nfua-restore, /etc/nfua-restore and helper files did not change.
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
    out=$(echo "$out" | grep -v "propagateSizeHints\|does not support raise")
    echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1 | sed "s/^/$label: /"
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
before=$(nfua_noscreen python3 tests/real_counts.py)
python3 -m py_compile $(git ls-files "*.py") tests/standins/standin.py 2>&1; nfua_check $? "everything compiles"
bash -n tests/install_test.sh && sh -n system/nfua-restore-apt-hook && sh -n system/45_nfua-restore && sh -n packaging/postinst; nfua_check $? "the shell scripts parse"
python3 -I tests/stdlib_only.py; nfua_check $? "the root helper and its modules import only the standard library (and gi)"
! grep -nE "shell=True|os\.system|\[\"(sudo|pkexec)\"|pkexec " nfua_restore/*.py nfua_restore/ui/*.py service/*.py
nfua_check $? "no shell, sudo or pkexec in the code"
! grep -nE '"--delete-excluded"|--delete-excluded' nfua_restore/*.py service/*.py
nfua_check $? "never --delete-excluded (left-out paths are protected on restore)"
grep -q '"-aHAXx"' nfua_restore/engine.py; nfua_check $? "rsync never leaves the root file system (-x)"
grep -q '"enabled": False' nfua_restore/config.py; nfua_check $? "system protection is off by default"
! grep -nE '"enable"' install.py | grep -v "nfua-restore-boot.service"; nfua_check $? "install.py enables only the boot step (the timer is Configure's)"
step policy    python3 -I tests/policy_check.py      # every polkit allow_* value is valid (H-33), every helper action listed
step engine    nfua_noscreen python3 tests/test_engine.py
step bus       nfua_noscreen python3 tests/test_bus.py
step limits    nfua_noscreen python3 tests/test_limits.py   # 16 requests at once, one more Busy; the parent walk fails closed past 128 levels (H5)
step cli       nfua_noscreen python3 tests/test_cli.py
step stage     nfua_noscreen python3 tests/system_stage_test.py   # M3: the package's staged install (helper folder, units not enabled, GRUB entry + apt hook conffiles), boot step enabled at the first scheduled restore, refusals, the user install unchanged
step install   nfua_hidden --app nfua-restore --look fonts --timeout 180 -- bash tests/install_test.sh
step ui-dark   nfua_offscreen python3 tests/test_ui.py dark
step ui-light  nfua_offscreen python3 tests/test_ui.py light
step place     nfua_hidden --app nfua-restore --look fonts --timeout 120 -- python3 tests/place_test.py   # reopens at its last place (winstate.remember)
step displaywait nfua_noscreen python3 tests/displaywait_test.py   # --after-sign-in with no X display: exit 75 + line, no core; normal start on a hidden screen
step displayretry nfua_noscreen python3 tests/displayretry_test.py   # after a 75 --after-sign-in starts itself again, bounded (autostart runs it once)
python3 -c "import sys; sys.path.insert(0, '$NFUA_COMMON'); from nfua_common import assets; m = assets.load('assets/slots.json'); bad = [s for s in m.order if m.resolve(s, 16).kind == 'none']; print(bad); sys.exit(1 if bad else 0)"; nfua_check $? "every icon slot draws (fallback at least)"
after=$(nfua_noscreen python3 tests/real_counts.py)
[ "$before" = "$after" ]; nfua_check $? "the real restore point folders and helper files are unchanged" "$before -> $after"
nfua_summary

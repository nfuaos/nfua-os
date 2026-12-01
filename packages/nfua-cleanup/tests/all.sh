#!/bin/bash
# Every suite of Disk Cleanup through the shared harness. Nothing real is ever cleaned: each test builds
# its own fake HOME + fake root in its own temporary folder; the stand-in commands act only there; the
# last step checks (counts only) that the real Recycle Bin and caches did not change during the run.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
# the library: $NFUA_COMMON, else the folder beside this repo that holds nfua_common (found by content, so the
# same copy as the run's export is used whatever the library folder is called)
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
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1 | sed "s/^/$label: /"
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
before=$(nfua_noscreen python3 tests/real_counts.py)
python3 -m py_compile $(git ls-files "*.py") tests/standins/standin.py 2>&1; nfua_check $? "everything compiles"
python3 -I tests/import_guard.py "$NFUA_COMMON"; nfua_check $? "import install gives this repo's install.py even with the library first on sys.path (no install module at the library root, H-31)"
python3 -I tests/stdlib_only.py; nfua_check $? "guard, base, system and the helper import only the standard library (and gi)"
! grep -nE "shell=True|os\.system|pkexec|\bsudo\b" nfua_cleanup/*.py service/*.py; nfua_check $? "no shell, sudo or pkexec in the code"
! grep -nE "autoremove" nfua_cleanup/*.py service/*.py; nfua_check $? "never apt autoremove"
step policy    python3 -I tests/policy_check.py      # every polkit allow_* value is valid, every helper action listed (H-33)
step guard      nfua_noscreen python3 tests/test_guard.py
step categories nfua_noscreen python3 tests/test_categories.py
step cli        nfua_noscreen python3 tests/test_cli.py
step bus       nfua_noscreen python3 tests/test_bus.py
step limits    nfua_noscreen python3 tests/test_limits.py   # 16 requests at once, one more Busy; the parent walk fails closed past 128 levels (H5)
step restore   nfua_noscreen python3 tests/test_restore.py
step install   nfua_hidden --app nfua-cleanup --look fonts --timeout 180 -- bash tests/install_test.sh
step stage     nfua_noscreen python3 tests/system_stage_test.py   # M3: the package's staged install (helper in /usr/libexec/nfua/nfua-cleanup), --helper refuses where the package is, the user install unchanged
step ui-dark    nfua_offscreen python3 tests/test_ui.py dark
step ui-light   nfua_offscreen python3 tests/test_ui.py light
step place     nfua_hidden --app nfua-cleanup --look fonts --timeout 180 -- python3 tests/place_test.py   # reopens at its last place (winstate.remember)
NFUA_COMMON="$NFUA_COMMON" python3 -c "import sys; sys.path.insert(0, '$NFUA_COMMON'); from nfua_common import assets; m = assets.load('assets/slots.json'); bad = [s for s in m.order if m.resolve(s, 16).kind == 'none']; print(bad); sys.exit(1 if bad else 0)"; nfua_check $? "every icon slot draws (fallback at least)"
after=$(nfua_noscreen python3 tests/real_counts.py)
[ "$before" = "$after" ]; nfua_check $? "the real Recycle Bin, caches and temporary files are unchanged (counts)" "$before -> $after"
nfua_summary

#!/bin/bash
# Every test of the login screen (nfua-greeter). Private hidden screens, private buses, sandbox HOME; the REAL lightdm
# 1.32 in --test-mode with a sandbox-only config, stand-in AccountsService + logind, pam_wrapper,
# the fake user nfuatest (tests/fakehome.c); never :0, never the real seat, bus, PAM or home.
# Usage: tests/all.sh [shots-dir]          (about 2 minutes; pictures of the live runs at 200 %)
cd "$(dirname "$(realpath "$0")")/.." || exit 2
# the shell library: $NFUA_COMMON (the old variable only as a read fallback), else the sibling folder
. "${NFUA_COMMON:-${WIN10COMMON:-$(dirname "$PWD")/nfua-common}}/nfua_common/testing/hidden.sh"
SHOTS=$(realpath -m "${1:-shots/live}"); mkdir -p "$SHOTS"
H=(--app nfua-greeter --no-wm --timeout 900 --env SHOTS="$SHOTS")
GUARD=$(mktemp "${TMPDIR:-/tmp}/nfua-greeter-realguard.XXXXXX")
python3 tests/realguard.py snapshot "$GUARD"           # the REAL installed login screen, read only
echo "== unit: settings, prompts, launcher fallback logic, guards, binding, pinned lock screen copy (no screen)"
out=$(nfua_noscreen python3 tests/test_unit.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL|NOTE)'; nfua_count "$out"
echo "== package: install.py --system --destdir, the packaged settings path, the staged self-check, user install unchanged (no screen)"
out=$(nfua_noscreen python3 tests/test_system.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== end to end: lightdm --test-mode -> nfua-greeter-launch -> greeter (keys, mouse, power, fallback, users, switch user)"
out=$(nfua_hidden "${H[@]}" -- python3 tests/test_greeter.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== install.py: trial (bridge), switch, undo, refusals, against lightdm --test-mode"
out=$(nfua_hidden "${H[@]}" -- python3 tests/test_install.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== the real installed login screen is untouched by all of the above"
out=$(python3 tests/realguard.py check "$GUARD" 2>&1); rc=$?; echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out" "$rc"
rm -f "$GUARD"
nfua_summary

#!/bin/bash
# Every test of the lock screen. Only private hidden screens / private buses / sandbox HOME;
# a stand-in PAM service (pam_wrapper + pam_matrix, test password only); never :0.
# Usage: tests/all.sh [shots-dir]     (~3 min)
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
SHOTS=$(realpath -m "${1:-shots/live}"); mkdir -p "$SHOTS"
H=(--app nfua-lockscreen --timeout 600 --env QT_QPA_PLATFORMTHEME=qt6ct --env SHOTS="$SHOTS")
T0=$(date +%s)                     # for the core-dump check at the end
./build.sh >/dev/null || { echo "FAIL build auth_nfua"; echo "0 passed, 1 failed"; exit 1; }
echo "== auth module (real authproto_pam, stand-in PAM, no screen)"
out=$(nfua_noscreen python3 tests/test_auth.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== build.sh races (throwaway copies of the build, no screen)"
out=$(nfua_noscreen python3 tests/test_build.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL|SKIP)'; nfua_count "$out"
echo "== install.py's Claude-session gate (no screen; every step past the gate is a stub)"
out=$(nfua_noscreen python3 tests/test_gate.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== package: install.py --system --destdir, packaged-copy rules, live session, user install unchanged (no screen)"
out=$(nfua_noscreen python3 tests/test_system.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== distro lock picture: the package's copy shows nfua-backgrounds' picture, the built-in blue without it, this PC unchanged (no screen)"
out=$(nfua_noscreen python3 tests/test_defaults.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== Wave 3A hardening: force-grab escalation and idle must-lock (no screen)"
out=$(nfua_noscreen python3 tests/test_hardening.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== E-1 / E-3 / E-4 security fixes (was-locked marker, best-effort state, waitpid fail-closed)"
out=$(nfua_offscreen python3 tests/test_security_fixes.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== avatar: default beveled octagon frame + visor silhouette across 100%-200% DPI (offscreen)"
out=$(nfua_offscreen python3 tests/test_avatar.py 2>&1); echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== lock: no window manager"
out=$(nfua_hidden "${H[@]}" --no-wm -- python3 tests/test_lock.py basic keys mouse layout failclosed freeze env idle grab monitors pammsg powerfail takeover idlewake 2>&1)
echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== lock: xfwm4, compositor off"
out=$(nfua_hidden "${H[@]}" -- python3 tests/test_lock.py basic mouse cover preview 2>&1)
echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== lock: xfwm4, compositor ON"
out=$(nfua_hidden "${H[@]}" --compositor -- python3 tests/test_lock.py basic mouse cover 2>&1)
echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== daemon, logind Lock, lock before sleep, idle, install / trial / undo (throwaway Xfce session)"
out=$(nfua_hidden "${H[@]}" -- python3 -W ignore tests/test_session.py 2>&1)
echo "$out" | grep -E '^(PASS|FAIL)'; nfua_count "$out"
echo "== no core dumps from this suite (systemd-coredump entries since the start)"
sleep 2
out=$(python3 tests/coredumps.py "$T0" 2>&1); echo "$out"; nfua_count "$out"
nfua_summary

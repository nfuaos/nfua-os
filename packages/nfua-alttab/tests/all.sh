#!/bin/bash
# All tests, on a private hidden screen through the shared harness (nfua_common/testing: own Xvfb,
# D-Bus, xfconfd, xfwm4, throwaway HOME). Safe to run any time: never touches :0, the real
# xfconf, ~/.config/autostart or ~/.local/bin.
#   tests/all.sh [--only name,name] [--keep]
# Second pass: the stepping / live / minimized sections again with that xfwm4's compositor ON.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=${NFUA_COMMON:-$(dirname "$(dirname "$(realpath "$0")")")/../nfua-common}
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
KEEP=(); ARGS=()
for a in "$@"; do [ "$a" = "--keep" ] && KEEP=(--keep) || ARGS+=("$a"); done
# the sandbox starts with xfwm4 owning Alt+Tab (and Super+Tab), whatever the live desktop has
HARNESS=(--app nfua-alttab --xfsettingsd --timeout 600 "${KEEP[@]}"
         --wm-key '<Alt>Tab=cycle_windows_key' --wm-key '<Alt><Shift>Tab=cycle_reverse_windows_key'
         --wm-key '<Super>Tab=switch_window_key'
         --wm-key '<Super>Left=tile_left_key' --wm-key '<Super>Right=tile_right_key'
         --wm-key '<Super>KP_Home=tile_up_left_key')
LOG=$(mktemp "${TMPDIR:-/tmp}/nfua-alttab-tests.XXXXXX")
pass() {   # pass NAME ARGS...: one run of drive.py; its PASS / FAIL lines count
  local name=$1; shift
  echo "== $name"
  nfua_hidden "$@" 2>&1 | tee "$LOG"
  local rc=${PIPESTATUS[0]}
  nfua_count -f "$LOG"
  # a run that died without a FAIL line must not look green
  if [ "$rc" != 0 ] && ! grep -q '^FAIL' "$LOG"; then
    echo "FAIL $name: drive.py exited $rc"; NFUA_FAILED=$((NFUA_FAILED + 1))
  fi
}
if [ ${#ARGS[@]} -eq 0 ]; then    # the package layout (install.py --system --destdir), no screen at all
  echo "== system stage (package layout)"
  out=$(nfua_noscreen python3 tests/system_stage.py 2>&1); rc=$?
  echo "$out" | grep -v '^PASS'; nfua_count "$out" "$rc" system_stage
  echo "== unit tests (capture hardening & root repaint)"
  out=$(nfua_offscreen python3 tests/unit.py 2>&1); rc=$?
  echo "$out" | grep -v '^PASS'; nfua_count "$out" "$rc" unit
fi
pass "compositor off (the normal desktop)" "${HARNESS[@]}" -- python3 tests/drive.py "${ARGS[@]}"
if [ ${#ARGS[@]} -eq 0 ]; then
  pass "compositor on" "${HARNESS[@]}" --compositor --env NFUA_ALTTAB_COMPOSITOR=on -- \
       python3 tests/drive.py --only stepping,live,minimized
fi
rm -f "$LOG"
nfua_summary

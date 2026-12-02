#!/bin/bash
# All desktop tests on a private hidden screen with a private HOME (never :0, never ~/Desktop).
#   tests/all.sh [workdir] [section...]
# With no argument also tests/labels_shot.py and tests/xfce_session.sh (the session rehearsal).
# Sections: basics select keys rename open delete menu clipboard move dropin rightdrag external dragout live
#           wallpaper settings icons showdesktop sizes storm explorerapi altf4 lifecycle theme taskbar menupos layouts
HERE=$(dirname "$(realpath "$0")")
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
# the parts that need no screen first (each prints its own last line; a failure fails the run)
URC=0
nfua_noscreen python3 "$HERE/test_layout.py" | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_noscreen python3 "$HERE/test_labels.py" | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_offscreen python3 "$HERE/test_savelayout.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_offscreen python3 "$HERE/test_slideshow.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_offscreen python3 "$HERE/test_hueshift.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_offscreen python3 "$HERE/test_colours.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_offscreen python3 "$HERE/test_qtwarn.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_noscreen python3 "$HERE/test_layouts.py" | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_noscreen python3 "$HERE/test_phase4.py" | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_offscreen python3 "$HERE/test_nettrash.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_offscreen python3 "$HERE/test_trash_poll_gate.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_noscreen python3 "$HERE/test_keys.py" | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_offscreen python3 "$HERE/test_cleannames.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
# the launcher and desktop.py when X never answers (exit 75, bounded retry; stand-ins, dead display :987)
nfua_noscreen python3 "$HERE/test_display_wait.py" | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
# M3: the launcher with no fallback desktop installed (back-off, never a missing program; stand-ins), the
# packaged layout (install.py --system --destdir; the user install unchanged, stand-in xfconf-query)
nfua_noscreen python3 "$HERE/test_fallback.py" | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_noscreen python3 "$HERE/test_system_stage.py" | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
# wave B1: phone links of the copy window, Esc on Personalize, late pictures, broken config.json on rename,
# imported layouts, & in menu names (offscreen); screens plugged in / out (hidden screen :100+, xrandr monitors)
nfua_offscreen python3 "$HERE/test_robust.py" 2>/dev/null | grep -E "^(FAIL|SKIP)|checks, "; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
# wave B2: many icons opened at once ask first, the item menu's order and symbols, a 1366 x 768 screen (offscreen)
nfua_offscreen python3 "$HERE/test_b2.py" 2>/dev/null | grep -E "^FAIL|checks, "; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
# Stage 7c: M-08 compact Personalize + 3-button palette, M-09 bundled wallpapers & slideshow, M-44 Recycle Bin Properties, M-45/M-100 menus
nfua_offscreen python3 "$HERE/test_stage7c.py" 2>/dev/null | grep -E "^FAIL|checks, "; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_hidden --app nfua-desktop --no-wm --timeout 180 --pass NFUA_DESKTOP_EXPLORER -- python3 "$HERE/test_screens.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
# M3 W-DEFAULTS: a fresh account's picture / middle click / first-start shortcut, this PC's config unchanged
# (offscreen), and the real first start end to end (hidden screen :100+)
nfua_offscreen python3 "$HERE/test_defaults.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
nfua_hidden --app nfua-desktop --no-wm --timeout 180 --pass NFUA_DESKTOP_EXPLORER -- python3 "$HERE/test_first_start.py" 2>/dev/null | tail -1; [ "${PIPESTATUS[0]}" -eq 0 ] || URC=1
case "${1:-}" in ""|basics|select|keys|rename|open|delete|menu|clipboard|move|dropin|rightdrag|external|dragout|live|wallpaper|settings|icons|showdesktop|sizes|storm|explorerapi|altf4|lifecycle|theme|taskbar|menupos|layouts)
    W=$(mktemp -d "$HOME/.cache/w10d-XXXXXX"); KEEP=0 ;;       # ours: removed after a passed run
  *) W=$1; KEEP=1; shift ;;
esac
W10D_KEEP=$KEEP W10D_TIMEOUT=900 "$HERE/hidden.sh" "$W" python3 "$HERE/drive.py" "$@"
RC=$?
if [ $# -eq 0 ] && [ "$KEEP" = 0 ]; then      # the whole suite (no workdir, no section named): two more parts
    # long names at every icon size on a real desktop (29 checks, about 20 s)
    LW=$(mktemp -d "$HOME/.cache/w10d-XXXXXX")
    W10D_KEEP=0 W10D_TIMEOUT=300 "$HERE/hidden.sh" "$LW" python3 "$HERE/labels_shot.py" | grep -E "^FAIL|checks, "
    [ "${PIPESTATUS[0]}" -eq 0 ] || { RC=1; echo "labels_shot.py failed: $LW"; }
    # the switch itself in a throwaway Xfce session: install --now, log out and in, crash
    # fallback, --undo (30 checks, about 30 s); its outdir goes after a passed run
    XO=$(mktemp -d "$HOME/.cache/w10d-xfce-XXXXXX")
    if "$HERE/xfce_session.sh" "$XO" > "$XO.log" 2>&1; then
        grep -E "passed, " "$XO.log"
        python3 - "$XO" <<'PY'
import os, shutil, sys
p = os.path.realpath(sys.argv[1])
if os.path.basename(p).startswith("w10d-xfce-") and os.path.dirname(p) == os.path.realpath(os.path.expanduser("~/.cache")):
    shutil.rmtree(p)
    os.remove(p + ".log")
PY
    else
        RC=1; grep -E "FAIL|passed, " "$XO.log"; echo "xfce_session.sh failed: $XO (log: $XO.log)"
    fi
fi
[ "$URC" -eq 0 ] || { echo "a unit test failed (test_layout / test_labels / test_savelayout / test_slideshow / test_layouts / test_phase4 / test_nettrash / test_keys / test_cleannames / test_display_wait / test_fallback / test_system_stage / test_robust / test_screens / test_defaults / test_first_start)"; RC=1; }
[ -d "$W" ] && echo "work dir: $W   (desktop log: $W/desktop.log, pictures of failures: $W/fail-*.png, harness logs: $W/logs)"
exit $RC

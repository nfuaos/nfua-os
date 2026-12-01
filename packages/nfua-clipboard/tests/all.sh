#!/bin/bash
# Every test: offscreen unit tests, then the end-to-end test on a private hidden screen.
#   tests/all.sh [outdir]      (screenshots and logs of the hidden run land in outdir)
cd "$(dirname "$0")/.." || exit 1
OUT=${1:-$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/nfua-clipboard-test.XXXX")}
mkdir -p "$OUT"
echo "== offscreen"
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
SHOTS="$OUT" nfua_offscreen python3 tests/test_offscreen.py 2>&1 | grep -v "does not support" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== taskbar edges (stand-in geometry file)"
SHOTS="$OUT" nfua_offscreen python3 tests/test_taskbar.py 2>&1 | grep -E "^(PASS|FAIL|[0-9]+/)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== theme (dark pinned, then light)"
SHOTS="$OUT" nfua_offscreen python3 tests/test_theme.py 2>&1 | grep -E "^(PASS|FAIL|[0-9]+/)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
SHOTS="$OUT" NFUA_SHELL_THEME=light nfua_offscreen python3 tests/test_theme.py 2>&1 | grep -E "^(PASS|FAIL|[0-9]+/)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== --keys (launcher + run.py, no display, throwaway HOME, stand-in daemon)"
nfua_noscreen python3 tests/keys_test.py 2>&1 | grep -E "^(FAIL|keys:|Traceback|  File|[A-Za-z]*Error)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== system stage (the package layout: install.py --system --destdir; no screen, fresh HOME)"
nfua_noscreen python3 tests/system_stage.py 2>&1 | grep -E "^(FAIL|system stage|Traceback|  File|[A-Za-z]*Error)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== fonts (the shell's UI font role)"
nfua_offscreen python3 tests/fonts_test.py 2>&1 | grep -E "^(FAIL|fonts:|Traceback|  File|[A-Za-z]*Error)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== emoji picker (offscreen, then hidden screen with real keys)"
SHOTS="$OUT" nfua_offscreen python3 tests/test_emoji.py 2>&1 | grep -E "^(PASS|FAIL|[0-9]+/)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
tests/emoji.sh "$OUT/emoji" 2>&1 | grep -E "^(PASS|FAIL|[0-9]+/|exit|Traceback|  File|[A-Za-z]*Error)"
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== symbols (the library's shared slots, no icon font)"
nfua_offscreen python3 tests/symbols_test.py 2>&1 | grep -E "^(FAIL|symbols:)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== app icon (the user's set picture, installed byte for byte; throwaway HOME)"
nfua_hidden --app nfua-clipboard-icon --no-wm --timeout 120 -- python3 tests/appicon_test.py 2>&1 | grep -E "^(FAIL|appicon:)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== move to the new names (settings + history copy, install / undo; throwaway HOME)"
nfua_hidden --app nfua-clipboard-migrate --no-wm --timeout 120 -- python3 tests/migrate_test.py 2>&1 | grep -E "^(FAIL|migrate:|Traceback|  File|[A-Za-z]*Error)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== BadWindow: window_class() on a window that is gone (hidden screen, no window manager)"
nfua_hidden --app nfua-clipboard-badwindow --no-wm --timeout 180 -- python3 tests/badwindow_test.py 2>&1 | grep -E "^(PASS|FAIL|badwindow:|Traceback|  File|[A-Za-z]*Error)" || exit 1
[ "${PIPESTATUS[0]}" = 0 ] || exit 1
echo "== hidden screen, Xfce (xfwm4 + xfsettingsd)"
tests/run-hidden-xfce.sh "$OUT/xfce" 2>&1 | grep -E "^(PASS|FAIL|     |[0-9]+/|hidden|exit|Traceback|  File|[A-Za-z]*Error)"

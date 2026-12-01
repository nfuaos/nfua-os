#!/bin/bash
# Runs every Event Viewer test through the shared harness (nfua_common/testing/hidden.sh):
# back end on the real journal (no screen), the window and the watcher offscreen (each test also
# calls offscreen.setup() itself, so started by hand it never reaches :0), then the hidden-screen
# checks.   tests/all.sh [--quick]      SHOTS=<dir> tests/all.sh   (also saves UI screenshots)
# Live-tail and watcher tests use a synthetic JSONL stream + stand-in reader (zero journal writes).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import libpath; print(libpath.LIB)' "$PWD") && export NFUA_COMMON   # the shared library (libpath.py: the ONE lookup)
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
if [ ! -x evtread ] || [ evtread.c -nt evtread ]; then
    if [ -w . ]; then
        ./build.sh || exit 1
    else
        EVT_TMP=$(mktemp "${TMPDIR:-/tmp}/evtread-XXXXXX") || exit 1
        gcc -O2 -Wall -Wextra -o "$EVT_TMP" evtread.c -l:libsystemd.so.0 || exit 1
        export EVENTVIEWER_EVTREAD="$EVT_TMP"
    fi
fi
NOISE="propagateSizeHints|does not support raise"
set -o pipefail
nfua_noscreen python3 tests/test_backend.py "$@" || exit 1
nfua_offscreen env QT_SCALE_FACTOR=2 ${SHOTS:+SHOTS=$SHOTS} python3 tests/test_ui.py 2>&1 | grep --line-buffered -v -E "$NOISE" || exit 1
nfua_offscreen python3 tests/test_watcher.py 2>&1 | grep --line-buffered -v -E "$NOISE" || exit 1
nfua_offscreen ${SHOTS:+SHOTS=$SHOTS} python3 tests/test_theme.py 2>&1 | grep --line-buffered -v -E "$NOISE" || exit 1
nfua_offscreen python3 tests/test_stability.py 2>&1 | grep --line-buffered -v -E "$NOISE" || exit 1
nfua_offscreen python3 tests/test_rename.py 2>&1 | grep --line-buffered -v -E "$NOISE" || exit 1   # old names -> new: copy, lock, installer
nfua_noscreen python3 tests/test_system_stage.py 2>&1 | grep -E "^FAIL|system stage:" || exit 1   # the package's staged install (evtread compiled there) + the user install unchanged; no journal read or written
nfua_noscreen python3 tests/displaywait_test.py 2>&1 | grep -E "^FAIL|displaywait:" || exit 1   # no X display at the start: exit 75 + line, no core; normal start on a hidden screen
nfua_noscreen python3 tests/displayretry_test.py 2>&1 | grep -E "^FAIL|displayretry:" || exit 1   # after a 75 the watcher starts itself again, bounded (autostart runs it once)
nfua_hidden --app nfua-eventviewer --no-wm --timeout 120 -- python3 tests/appicon_test.py 2>&1 | grep -E "^FAIL|appicon:" || exit 1   # the user's set picture
nfua_offscreen python3 tests/symbols_test.py 2>&1 | grep -E "^FAIL|symbols:" || exit 1   # shared slots, no icon font
nfua_hidden --app nfua-eventviewer --no-wm --timeout 120 --allow org.freedesktop.portal.Desktop -- python3 tests/filedialog_test.py 2>&1 | grep -E "^FAIL|filedialog:" || exit 1   # Save / Open = the shell's file dialog (stand-in portal)
nfua_hidden --app nfua-eventviewer --look fonts,icons,themes --screen 1366x768 --scale 1 --timeout 200 -- python3 tests/smallscreen_test.py 2>&1 | grep -E "^FAIL|smallscreen:" || exit 1   # wave B2: 1366x768 at 100 %, & in menus, font roles
tests/hidden_alt_layouts.sh 2>&1 | grep -E "^(ok|FAIL)|checks passed" || exit 1   # real Alt keys, us + ua layouts
tests/tray_host_restart.sh 2>&1 | grep -E "^(ok|FAIL)|checks passed" || exit 1    # stand-in tray host restarts
tests/hidden_embed.sh 2>&1 | grep -E "^(PASS|FAIL)|passed, " || exit 1        # Computer Management hook (--embed-into)
# Separate, slow (all inside the harness):
#   tests/xfce_hidden.sh   viewer + watcher in a real throwaway Xfce session (15 checks)
#   tests/stress.sh [--quick] [--only close,signals,second,dialogs,vacuum,leak,watcher,burst]

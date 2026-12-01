#!/bin/bash
# All Paint tests.  Offscreen unit tests, then the real-X tests on a private hidden screen
# (private Xvfb + D-Bus + throwaway HOME from the shared library's harness; never :0), once without
# and once with xfwm4.  Usage: tests/all.sh
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib=${NFUA_COMMON:-}
if [ -z "$lib" ]; then          # the library: next to this repo (a worktree after the main folder)
    for d in "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        [ -f "${d%/}/nfua_common/testing/hidden.sh" ] && { lib=${d%/}; break; }
    done
fi
. "${lib:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
export NFUA_COMMON=$lib
# the offscreen tests get a throwaway HOME + XDG folders: never the real HOME, fontconfig cache included
TH=$(mktemp -d /tmp/nfua-paint-home.XXXXXX)
trap 'python3 -c "import shutil,sys; shutil.rmtree(sys.argv[1], ignore_errors=True)" "$TH"' EXIT
mkdir -p "$TH/.config" "$TH/.local/share" "$TH/.cache"
H=(nfua_hidden --app nfua-paint --dpi 192 --timeout 900)
rc=0
step() { local s=$1; shift; [ "$s" = 0 ] || { rc=1; echo "FAIL: step exited $s ($*)"; }; }
for t in tests/test_crop.py tests/test_tools.py tests/test_untrusted_media.py tests/test_paint_settings.py tests/test_nfua.py "tests/test_theme.py light" "tests/test_theme.py file" "tests/test_menus.py dark" "tests/test_menus.py light" "tests/stress.py 2000 1" "tests/stress.py 2000 2"; do
    HOME=$TH XDG_CONFIG_HOME=$TH/.config XDG_DATA_HOME=$TH/.local/share XDG_CACHE_HOME=$TH/.cache \
        nfua_offscreen python3 $t 2>&1 | grep -v -e propagateSizeHints -e "libpng error" | tail -3
    step "${PIPESTATUS[0]}" "$t"
done
"${H[@]}" --no-wm -- python3 tests/appicon_test.py 2>&1 | tail -3
step "${PIPESTATUS[0]}" appicon
"${H[@]}" --no-wm -- python3 tests/test_system_stage.py 2>&1 | grep -E "^FAIL|^note:|system stage:"   # the package + the user install unchanged
step "${PIPESTATUS[0]}" stage
"${H[@]}" --no-wm --allow org.freedesktop.portal.Desktop -- python3 tests/hidden_filedialog.py 2>&1 | grep -E "^FAIL|filedialog:"   # Open / Save as = the shell's file dialog (stand-in portal)
step "${PIPESTATUS[0]}" filedialog
"${H[@]}" --no-wm -- bash -c 'python3 tests/hidden_e2e.py "$DISPLAY"' 2>&1 | grep -v -e propagate -e QSettings | tail -11
step "${PIPESTATUS[0]}" hidden_e2e
# 40 quick starts and quits (window manager's close request): none may crash or stick at exit
"${H[@]}" -- bash -c '. "$NFUA_COMMON/nfua_common/testing/hidden.sh"; nfua_quick_starts -n 40 --window Paint -- python3 paint.py' 2>&1 | tail -4
step "${PIPESTATUS[0]}" quick_starts
"${H[@]}" --no-wm -- bash -c 'python3 tests/hidden_clipboard.py "$DISPLAY"' 2>&1 | grep -E "^FAIL|^hidden"
step "${PIPESTATUS[0]}" hidden_clipboard
"${H[@]}" --no-wm -- bash -c 'python3 tests/stress_hidden.py "$DISPLAY" 8' 2>&1 | grep -v -e propagate -e "^round" | tail -6
step "${PIPESTATUS[0]}" stress_hidden
"${H[@]}" --no-wm -- bash -c 'QT_QPA_PLATFORM=xcb python3 tests/visual.py "$REAL_HOME/.cache/nfua-paint-test/shots"' \
    2>&1 | grep -c saved | sed 's/^/visual screenshots: /'
# the same real-X tests under XFCE's window manager
"${H[@]}" --env QT_QPA_PLATFORMTHEME=qt6ct --env XDG_CURRENT_DESKTOP=XFCE -- tests/xfce_inner.sh 2>&1 \
    | grep -E "^FAIL|failed|problems|skipped"
s=${PIPESTATUS[0]}; step "$s" xfce
[ "$s" = 0 ] && echo "XFCE: ALL PASSED" || echo "XFCE: FAILURES"
[ $rc = 0 ] && echo "ALL PASSED" || echo "FAILURES"
exit $rc

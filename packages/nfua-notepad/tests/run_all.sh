#!/bin/bash
# All Notepad tests through the shared harness (nfua_common): Qt offscreen where no screen is
# needed, a private hidden X screen + private D-Bus + throwaway HOME for the real-process suites.
# Nothing ever touches :0.  The corpus test writes ~200 MB into the throwaway HOME (removed at exit) and a
# temporary folder on an NTFS drive, and removes both.      tests/run_all.sh [--no-big] [--no-ntfs]
cd "$(dirname "$(realpath "$0")")/.." || exit 1
lib() {   # the shared library: $NFUA_COMMON, <apps>/nfua-common, else a sibling folder that holds it (not a -dev worktree)
  local d
  for d in "$NFUA_COMMON" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
    d=${d%/}
    case "$d" in *-dev) continue;; esac
    [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
  done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
# Throwaway HOME + XDG dirs for every suite: nothing here ever touches the real HOME (fontconfig
# cache included). The harness finds the real home through the passwd entry, not $HOME.
NP_T=$(mktemp -d "${TMPDIR:-/tmp}/nfua-notepad-home-XXXXXX") || exit 1
trap 'case "$NP_T" in "${TMPDIR:-/tmp}"/nfua-notepad-home-??????) rm -rf -- "$NP_T";; esac' EXIT
export HOME="$NP_T/home" XDG_CONFIG_HOME="$NP_T/home/.config" XDG_CACHE_HOME="$NP_T/home/.cache" \
       XDG_DATA_HOME="$NP_T/home/.local/share" XDG_STATE_HOME="$NP_T/home/.local/state"
mkdir -p "$XDG_CONFIG_HOME" "$XDG_CACHE_HOME" "$XDG_DATA_HOME" "$XDG_STATE_HOME"
ok=0
run() {   # run a suite, show its summary lines, remember failures
  local out; out=$("$@" 2>&1); local rc=$?
  echo "$out" | grep -v "propagateSize\|does not support raise" | grep -E "OK|PASSED|FAIL|passed|right|corpus:|stability:|session:|ctl:|fonts:|theme:|rename:|quick starts"
  [ $rc = 0 ] || { ok=1; echo "^^ $* exited with $rc"; }
}
run nfua_noscreen python3 tests/test_buffer.py
run nfua_noscreen python3 tests/test_detect.py
run nfua_offscreen python3 tests/test_editor.py
run nfua_offscreen python3 tests/test_corpus.py "$@"
run nfua_hidden --app nfua-notepad --dpi 192 --no-wm --timeout 900 -- python3 tests/test_stability.py
run nfua_hidden --app nfua-notepad --dpi 192 --no-wm --timeout 900 -- python3 tests/test_session.py
run nfua_offscreen python3 tests/test_ctl.py
run nfua_offscreen python3 tests/test_fonts.py
run nfua_offscreen python3 tests/test_rename.py
run nfua_hidden --app nfua-notepad --no-wm --timeout 300 -- python3 tests/appicon_test.py
run nfua_hidden --app nfua-notepad --no-wm --timeout 600 -- python3 tests/test_system_stage.py   # the package + the user install unchanged
mkdir -p "$HOME/.cache/nfua-notepad-tests/theme-pics"
run nfua_hidden --app nfua-notepad --dpi 192 --no-wm --timeout 300 --env NFUA_THEME_PICS="$HOME/.cache/nfua-notepad-tests/theme-pics" -- python3 tests/test_theme.py
# 40 quick starts and quits (needs the window manager: the quit is its close request); none may crash
run nfua_hidden --app nfua-notepad --dpi 192 --timeout 600 -- env PYTHONPATH="$NFUA_COMMON_ROOT" python3 -m nfua_common.testing.startquit -n 40 --window Notepad -- python3 notepad.py
[ $ok = 0 ] && echo "ALL NOTEPAD TESTS PASSED" || echo "SOME TESTS FAILED"
exit $ok

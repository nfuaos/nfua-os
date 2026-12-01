#!/bin/bash
# Snip together with the shell's desktop apps (Taskbar, Desktop, Action Center, Search, Task Manager)
# on the library's hidden harness (nfua_common) (private Xvfb + D-Bus + throwaway HOME + xfwm4).
# Never :0, never the real config or files.
#   tests/desktop_apps.sh [section...]     sections: taskbar desktop ac search taskmgr editor
# Every app runs as its own sandboxed test instance (the env vars its own tests use); Action
# Center tiles are stubs, Search launches are dry runs, Task Manager has its test hook on.
# Keys go through the harness's key sender (nfua_common.testing.keys), never xdotool key.
set -u
HERE=$(dirname "$(realpath "$0")")
C=$(dirname "$(dirname "$HERE")")   # the folder that holds snip and the other shell apps
# the library: $NFUA_COMMON first, then nfua-common; the old $WIN10COMMON / folder only as read fallbacks
LIB=""
for d in "${NFUA_COMMON:-}" "$C/nfua-common" "${WIN10COMMON:-}" "$C/win10common"; do
    [ -n "$d" ] && [ -f "$d/nfua_common/__init__.py" ] && { LIB="$d"; break; }
done
[ -n "$LIB" ] || { echo "FAIL the shared library (nfua-common) was not found"; exit 1; }
. "$LIB/nfua_common/testing/hidden.sh"

# the app icon: the user's set picture in hicolor + the menu entry (install.py in a throwaway HOME)
nfua_hidden --app snip-icon --no-wm --timeout 120 -- python3 "$HERE/appicon_test.py" | grep -E "^(FAIL|appicon:)" || exit 1

# clean text (X2): no third-party product names or font names in the code, tests or README; screenless
nfua_noscreen python3 "$HERE/cleantext_test.py" | grep -E "^(FAIL|cleantext:)" || exit 1

# the package layout (install.py --system --destdir, package nfua-snip): fresh HOME, no screen
nfua_noscreen python3 "$HERE/system_stage.py" 2>&1 | grep -E "^(FAIL|system stage|Traceback)" || exit 1

# another app's folder: the new name first, the old one while it is there
app() { for n in "$@"; do [ -d "$C/$n" ] && { echo "$C/$n"; return; }; done; echo "$C/$1"; }
TASKBAR=$(app nfua-taskbar win10taskbar); AC=$(app nfua-actioncenter win10actioncenter)
nfua_hidden --app snip --dpi 192 --scale 2 --timeout 1200 --path "$TASKBAR/tests/bin" \
    --env C="$C" --env AC="$AC" -- bash -c '
  set -u
  ROOT=$(dirname "$1")
  mkdir -p "$HOME/Desktop/Screenshots" "$W/tbcfg" "$W/sb/cfg" "$W/sb/cache" "$W/sb/data" "$W/stub" "$W/shots"
  cp "$REAL_HOME/.local/share/applications/net.local.snip.desktop" "$HOME/.local/share/applications/"
  ln -sfn "$ROOT/snip.py" "$HOME/.local/bin/snip"
  # Search: index the throwaway home only (the default would deep-scan the real drives and shares)
  printf "{\"locations\": [\"~\"]}\n" > "$W/sb/cfg/config.json"
  export SNIP_DIR="$HOME/Desktop/Screenshots" SNIP_LOG="$W/snip.log" SNIP_BIN="$ROOT/snip.py" \
    NFUA_DESKTOP_FENCE="$W" NFUA_DESKTOP_LOG="$W/desktop.log" NFUA_DESKTOP_CONFIG_DIR="$HOME/.config/nfua/desktop" \
    NFUA_EXPLORER_CONFIG="$W/explorer-config.json" NFUA_EXPLORER_SERVER="$W/run/explorer-test.sock" \
    NFUA_TASKBAR_CONFIG_DIR="$W/tbcfg" NFUA_TASKBAR_LOG="$W/taskbar.log" FAKE_PACTL_DIR="$W" \
    NFUA_AC_STUB="$W/stub" NFUA_AC_DATA="$W/acdata" NFUA_AC_CONFIG="$W/ac.json" NFUA_AC_LOG="$W/ac.log" \
    NFUA_AC_SERVER="$W/run/ac.sock" NFUA_AC_NO_TRAY=1 NFUA_AC_RUN="$AC/run.py" \
    NFUA_SEARCH_CONFIG_DIR="$W/sb/cfg" NFUA_SEARCH_CACHE_DIR="$W/sb/cache" NFUA_SEARCH_DATA_DIR="$W/sb/data" \
    NFUA_SEARCH_RUNTIME_DIR="$W/run" NFUA_SEARCH_LOG="$W/search.log" NFUA_SEARCH_DRYRUN=1 \
    NFUA_TASKMGR_INSTANCE="sniptest$$" NFUA_TASKMGR_TEST=1 NFUA_TASKMGR_NO_SUDO=1 NFUA_TASKMGR_NO_BOOST=1
  exec python3 "$1/desktop_apps_inner.py" "${@:2}"' _ "$HERE" "$@"

#!/bin/bash
# Run a command against a throwaway desktop on a private hidden screen, through the shell's one
# test harness (nfua_common `nfua_hidden`: private Xvfb + private D-Bus + private HOME, clean
# environment, the desktop portal and the keyring blocked, power commands replaced by stand-ins,
# leftovers ended).  Never :0, never the real ~/Desktop, the real settings, the real Recycle Bin
# or the real Explorer.
#   hidden.sh <workdir> <command...>      e.g. hidden.sh ~/.cache/w10d-x python3 tests/drive.py
# What this file adds for the desktop:
#   HOME=<workdir>/home (so ~/Desktop, the Recycle Bin and every config file are the sandbox's),
#   NFUA_DESKTOP_FENCE=<workdir>: the desktop refuses any file operation outside it,
#   NFUA_DESKTOP_LOG / NFUA_DESKTOP_CONFIG_DIR and NFUA_EXPLORER_CONFIG / NFUA_EXPLORER_SERVER
#   inside the workdir (no real Explorer is reached),
#   xfwm4's own Ctrl+Alt+D (show desktop) and Alt+F4 (close) shortcuts, xfsettingsd,
#   the region file in force (the harness pins en_US otherwise; the suite changes the file).
# Options by variable: SCREEN=WxH (3840x2160), QT_SCALE=N (2), W10D_KEEP=0 (remove the workdir
# after a passed run; default: keep it), W10D_TIMEOUT=seconds.
# The desktop itself is started by the command (tests/drive.py does it), so it can be restarted.
set -u
W=$(realpath -m "${1:?workdir}"); shift
[ ${#W} -gt 60 ] && { echo "workdir path too long for the sockets inside it (max 60): $W"; exit 2; }
HERE=$(dirname "$(realpath "$0")")
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
# only the desktop's own test variables go in: nothing of the caller's with these prefixes
KEEP_EXPLORER="${NFUA_DESKTOP_EXPLORER:-${WIN10DESKTOP_EXPLORER:-}}"   # the Explorer tree to test against (default: the live nfua-explorer)
for v in $(compgen -v WIN10DESKTOP_) $(compgen -v WIN10EXPLORER_) $(compgen -v NFUA_DESKTOP_) $(compgen -v NFUA_EXPLORER_); do unset "$v"; done
[ -n "$KEEP_EXPLORER" ] && export NFUA_DESKTOP_EXPLORER="$KEEP_EXPLORER"
export NFUA_DESKTOP_FENCE="$W" NFUA_DESKTOP_LOG="$W/desktop.log" NFUA_DESKTOP_CONFIG_DIR="$W/home/.config/nfua/desktop"
export NFUA_EXPLORER_CONFIG="$W/explorer-config.json" NFUA_EXPLORER_SERVER="$W/run/explorer-test.sock"
# the old names too (rebrand phase 4): an Explorer tree from before reads only these, and must never reach
# the real Explorer's settings or socket
export WIN10DESKTOP_FENCE="$W" WIN10EXPLORER_CONFIG="$NFUA_EXPLORER_CONFIG" WIN10EXPLORER_SERVER="$NFUA_EXPLORER_SERVER"
OPTS=()
[ "${W10D_KEEP:-1}" = 0 ] || OPTS+=(--keep)
[ -n "${W10D_TIMEOUT:-}" ] && OPTS+=(--timeout "$W10D_TIMEOUT")
nfua_hidden --app nfua-desktop --work "$W" --home "$W/home" \
    --screen "${SCREEN:-3840x2160}" --scale "${QT_SCALE:-2}" --xfsettingsd \
    --pass-prefix NFUA_DESKTOP_ --pass-prefix NFUA_EXPLORER_ --pass-prefix WIN10DESKTOP_ --pass-prefix WIN10EXPLORER_ \
    --wm-key '<Primary><Alt>d=show_desktop_key' --wm-key '<Alt>F4=close_window_key' \
    --env NFUA_SHELL_REGION= --env HERE="$HERE" "${OPTS[@]}" -- "$@"

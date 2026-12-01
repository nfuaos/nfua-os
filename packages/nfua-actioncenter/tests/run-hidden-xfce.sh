#!/bin/bash
# Xfce end-to-end inside the shared harness (nfua_common nfua_hidden: private Xvfb, private
# D-Bus with a private runtime folder, throwaway HOME, xfwm4 with the compositor off).
# The bus gets our activation file for org.freedesktop.Notifications, so the first
# notification starts the Action Center as the server.  Keys go through
# nfua_common.testing.keys (never xdotool key).  Tiles are stubs.  Never touches :0.
# Usage: tests/run-hidden-xfce.sh [outdir]
set -u
HERE=$(cd "$(dirname "$(realpath "$0")")/.." && pwd)
. "${NFUA_COMMON:-${WIN10COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}}/nfua_common/testing/hidden.sh"
OUT=${1:-$(mktemp -d "$HOME/.cache/w10ac-xfce.XXXX")}
mkdir -p "$OUT"
T=$(mktemp -d "$HOME/.cache/w10x.XXXX")   # short: unix socket paths max 108 chars
mkdir -p "$T/share/dbus-1/services" "$T/stub" "$T/run"
mkdir -p "$T/tools" && ln -s ~/.local/bin/hidden-shot "$T/tools/"   # screenshots of the private screen only
# this tree's own activation script (not the installed file: that one starts the installed tree)
printf '[D-BUS Service]\nName=org.freedesktop.Notifications\nExec=%s/notifications-activate\n' "$HERE" > "$T/share/dbus-1/services/org.freedesktop.Notifications.service"
cc -O2 -o "$OUT/client" "$HERE/client.c" || exit 1
# the activated daemon inherits the bus's environment: every NFUA_AC_ path goes in through --env
# the shell's --profile small runs it at 1x (NFUA_TEST_SCALE=1, NFUA_TEST_SCREEN=1366x768); else 4K at 2x
nfua_hidden --app nfua-actioncenter --work "$T" --dpi $((96 * ${NFUA_TEST_SCALE:-2})) --scale ${NFUA_TEST_SCALE:-2} --timeout 600 --look fonts,icons,themes --path "$T/tools" \
  --env NFUA_AC_STUB="$T/stub" --env NFUA_AC_DATA="$T/acdata" --env NFUA_AC_CONFIG="$T/ac.json" \
  --env NFUA_AC_LOG="$OUT/ac.log" --env NFUA_AC_SERVER="$T/run/ac.sock" --env NFUA_AC_NO_TRAY=1 \
  --env NFUA_AC_RUN="$HERE/run.py" --env NFUA_TEST_SCALE="${NFUA_TEST_SCALE:-2}" \
  -- bash -c 'python3 "$2/tests/hidden_xfce.py" "$1"; RC=$?; python3 "$2/run.py" --quit >/dev/null 2>&1; exit $RC' _ "$OUT" "$HERE"
RC=$?
echo "output: $OUT"
exit $RC

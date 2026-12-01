#!/bin/bash
# Real xfdesktop + xfwm4 at 4K / 2x on the shared hidden harness (nfua_common `nfua_hidden`:
# private screen and bus, throwaway HOME): double-click the desktop Trash icon (-> Explorer
# Recycle Bin via fmproxy) and drag a desktop file into an Explorer window.
#   bash tests/xfdesktop_test.sh <outdir>
# VIEW=large|medium|xlarge|small|list|details picks the Explorer view (default large:
# the icon views once refused outside drops while Details worked).
# Not part of the suite: xfdesktop was replaced by win10desktop on 2026-11-13.
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
REAL=$(getent passwd "$(id -u)" | cut -d: -f6)
. "${NFUA_COMMON:-$REAL/Claude/nfua-common}/nfua_common/testing/hidden.sh"
OUTD=${1:?usage: xfdesktop_test.sh <outdir>}; mkdir -p "$OUTD"
SB=$(mktemp -d -p "$REAL/.cache" fmproxy-sb-XXXX); case "$SB" in "$REAL"/.cache/fmproxy-sb-*) ;; *) exit 1;; esac
trap 'rm -rf "$SB"' EXIT
mkdir -p "$SB/home/.local/share/dbus-1/services" "$SB/home/Desktop" "$SB/home/target"
for f in "$HERE"/dbus/*.service; do sed "s|@APP_DIR@|$HERE|g" "$f" > "$SB/home/.local/share/dbus-1/services/$(basename "$f")"; done
echo drag > "$SB/home/Desktop/drag.txt"
echo "{\"view\": \"${VIEW:-large}\"}" > "$SB/cfg.json"
nfua_hidden --app nfua-explorer --work "$SB/w" --home "$SB/home" --screen 3840x2160 --scale 2 --timeout 180 \
    --env NFUA_EXPLORER_SERVER=fmtest --env NFUA_EXPLORER_CONFIG="$SB/cfg.json" \
    --env SB="$SB" --env OUTD="$OUTD" --env HERE="$HERE" -- bash "$HERE/tests/xfdesktop_inner.sh" 2>"$OUTD/stderr.txt"

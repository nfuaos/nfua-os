#!/bin/bash
# Context-menu placement (Windows: top-left at the pointer, flip only without room) on a private
# hidden 3840x2160 screen at 200 % with xfwm4 and a 96 px taskbar strut; never :0.
#   bash tests/menupos_test.sh [outdir]
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
REAL=$(getent passwd "$(id -u)" | cut -d: -f6)
. "${NFUA_COMMON:-$REAL/Claude/nfua-common}/nfua_common/testing/hidden.sh"
OUT=${1:-}
[ -n "$OUT" ] && mkdir -p "$OUT"
nfua_hidden --app nfua-explorer --screen 3840x2160 --scale 2 --timeout 180 --env OUT="$OUT" \
    -- python3 "$HERE/tests/menupos_inner.py"

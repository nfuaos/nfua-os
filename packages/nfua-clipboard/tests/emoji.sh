#!/bin/bash
# End-to-end test of the emoji and symbol picker on a private hidden screen (real keys, a paste target).
#   emoji.sh [outdir]
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
OUT=${1:-$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/nfua-clipboard-emoji.XXXX")}
mkdir -p "$OUT"
nfua_hidden --app nfua-clipboard-emoji --screen 3840x2160 --dpi 192 --no-wm --timeout 300 -- bash "$HERE/tests/inner/emoji.sh" "$OUT" "$HERE"
RC=$?
echo "exit $RC"
exit $RC

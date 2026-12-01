#!/bin/bash
# Stress / leak test on a private hidden screen.
#   stress.sh [outdir]
# Runs inner/stress.sh through the shared harness (nfua_common nfua_hidden: private Xvfb, D-Bus,
# HOME and runtime dir, swept afterwards; real keys through nfua_common.testing.keys).
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
OUT=${1:-$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/nfua-clipboard-stress.XXXX")}
mkdir -p "$OUT"
nfua_hidden --app nfua-clipboard --screen 3840x2160 --dpi 192 --no-wm --timeout 900 -- bash "$HERE/tests/inner/stress.sh" "$OUT" "$HERE"
RC=$?
echo "exit $RC"
exit $RC

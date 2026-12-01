#!/bin/bash
# End-to-end test under Xfce: adds a throwaway xfwm4, xfsettingsd (Insert / Super+V from a private shortcuts file), a stand-in tray service and the paste target.
#   run-hidden-xfce.sh [outdir]      THEME=light run-hidden-xfce.sh ...  = the whole run in the light mode
# Runs inner/run-hidden-xfce.sh through the shared harness (nfua_common nfua_hidden: private Xvfb, D-Bus,
# HOME and runtime dir, swept afterwards; real keys through nfua_common.testing.keys).
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
OUT=${1:-$(mktemp -d "${XDG_CACHE_HOME:-$HOME/.cache}/nfua-clipboard-xfce.XXXX")}
mkdir -p "$OUT"
nfua_hidden --app nfua-clipboard --screen 3840x2160 --dpi 192 --no-wm --timeout 900 ${THEME:+--env NFUA_SHELL_THEME=$THEME} -- bash "$HERE/tests/inner/run-hidden-xfce.sh" "$OUT" "$HERE"
RC=$?
echo "exit $RC"
exit $RC

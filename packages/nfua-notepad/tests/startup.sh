#!/bin/bash
# Benchmark, not a test (not run by the suite; manual timings).
# Launch -> first painted window (file loaded), on a private hidden X screen (nfua_common harness).
#   tests/startup.sh [runs] [file]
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
F=${2:-$PWD/textio.py}
[ -f "$F" ] || { echo "no such file: $F"; exit 1; }
for i in $(seq ${1:-5}); do
  nfua_hidden --app nfua-notepad --dpi 192 --no-wm --timeout 60 --env NFUA_NOTEPAD_T0=$(date +%s.%N) -- \
    sh -c 'NFUA_NOTEPAD_SETTINGS=$W/settings-startup.json python3 "$1" "$2" 2>/dev/null | grep "first paint"' _ "$PWD/notepad.py" "$F"
done

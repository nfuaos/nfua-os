#!/bin/bash
# How often the resident Explorer wakes up while nothing happens (nfua_common README "Zero work
# while idle").  Starts `run.py --background` on a quiet hidden screen (nfua_hidden), lets it
# settle, then reads its threads' voluntary context switches over 10 seconds.  A measurement,
# not a pass / fail suite.     bash tests/idle_measure.sh [folder with another run.py]
cd "$(dirname "$(readlink -f "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
nfua_hidden --app nfua-explorer --no-wm --timeout 120 --env EXPLORER_DIR="${1:-$PWD}" -- python3 tests/idle_inner.py

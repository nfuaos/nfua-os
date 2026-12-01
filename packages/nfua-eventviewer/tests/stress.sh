#!/bin/bash
# The slow real-process crash / stability run (tests/stress.py) inside the shared hidden harness:
# private Xvfb, private D-Bus with its own runtime folder, throwaway HOME, 20-minute limit with clean-up.
#   tests/stress.sh [--quick] [--only close,signals,...]
cd "$(dirname "$(realpath "$0")")/.." || exit 2
NFUA_COMMON=$(python3 -I -c 'import sys; sys.path.insert(0, sys.argv[1]); import libpath; print(libpath.LIB)' "$PWD") && export NFUA_COMMON   # the shared library (libpath.py: the ONE lookup)
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
if [ ! -x evtread ] || [ evtread.c -nt evtread ]; then
    if [ -w . ]; then
        ./build.sh || exit 1
    else
        EVT_TMP=$(mktemp "${TMPDIR:-/tmp}/evtread-stress-XXXXXX") || exit 1
        gcc -O2 -Wall -Wextra -o "$EVT_TMP" evtread.c -l:libsystemd.so.0 || exit 1
        export EVENTVIEWER_EVTREAD="$EVT_TMP"
    fi
fi
nfua_hidden --app nfua-eventviewer --no-wm --scale 0 --timeout 1200 -- python3 tests/stress.py "$@"

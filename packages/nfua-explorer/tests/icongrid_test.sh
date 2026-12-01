#!/bin/bash
# Icon grid test on a hidden X screen of its own (drags need a real one).  Never touches :0:
# the screen comes from the shared harness (nfua_common `nfua_hidden`), which refuses :0.
# No window manager, 192 dpi and no Qt scale factor, as this test always ran.
cd "$(dirname "$(readlink -f "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
nfua_hidden --app nfua-explorer --dpi 192 --scale 0 --no-wm --timeout 600 \
    --env ICONGRID_PRIVATE=1 -- python3 tests/icongrid_test.py 2>&1 | grep -v "propagateSizeHints"
exit ${PIPESTATUS[0]}

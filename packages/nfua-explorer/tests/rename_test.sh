#!/bin/bash
# Rename everywhere (tests/rename_test.py) on a private hidden screen from the shared harness (never :0).
cd "$(dirname "$(readlink -f "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
nfua_hidden --app nfua-explorer --dpi 96 --scale 0 --no-wm --timeout 300 --env RENAME_PRIVATE=1 -- \
    python3 tests/rename_test.py 2>&1 | grep -v "propagateSizeHints"
exit ${PIPESTATUS[0]}

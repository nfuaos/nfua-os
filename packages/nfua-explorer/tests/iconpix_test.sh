#!/bin/bash
# The user's icons drawn 1:1 (tests/iconpix_test.py) at 1x, 1.25x, 1.5x and 2x, each in its own
# process on one private hidden screen from the shared harness (never :0), 96 dpi, Qt scale
# factor per run.
cd "$(dirname "$(readlink -f "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
nfua_hidden --app nfua-explorer --dpi 96 --scale 0 --no-wm --timeout 600 --env ICONPIX_PRIVATE=1 -- bash -c '
RC=0; N=0
for s in 1 1.25 1.5 2; do
    out=$(ICONPIX_SCALE=$s python3 tests/iconpix_test.py 2>&1 | grep -v propagateSizeHints)
    r=$?; echo "$out" | grep -E "^FAIL|checks, " | sed "s/^/[$s x] /"
    echo "$out" | grep -q "ALL OK" || RC=1
done
exit $RC' 
exit $?

#!/bin/bash
# N quick starts and quits of the real front end on the stand-in disks (inside nfua_hidden).
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
cd "$(dirname "$(realpath "$0")")/.." || exit 2
eval "$(python3 tests/fixture.py "$W/fake-quick" thispc)"
export NFUA_DISKMGMT_SERVER="$W/quick.sock"
nfua_quick_starts "$@"

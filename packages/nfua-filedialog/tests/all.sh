#!/bin/bash
# Every suite of the file dialog. Hidden screens / offscreen only; never :0, never the real portal.
#   bash tests/all.sh            core install stage signin explorerapi dialog font fit e2e
#   bash tests/all.sh quick      without e2e (no screen)
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(dirname "$PWD")/nfua-common}/nfua_common/testing/hidden.sh"
suite() {   # suite NAME how... : runs it, counts PASS / FAIL, and a suite that ends without its result line is a FAIL
    local name=$1; shift
    local out; out=$("$@" 2>&1)
    if ! printf '%s\n' "$out" | grep -q '^nfua-filedialog .*: [0-9]* passed, 0 failed'; then
        out="$out"$'\n'"FAIL suite $name did not pass (rc or result line missing)"
    fi
    printf '%s\n' "$out" | grep -E '^(FAIL|nfua-filedialog )'
    nfua_count "$out"
}
suite core        nfua_noscreen python3 tests/core_test.py
suite install     nfua_offscreen python3 tests/install_test.py
suite stage       nfua_noscreen python3 tests/system_stage_test.py
suite signin      nfua_offscreen python3 tests/signin_test.py
suite explorerapi nfua_offscreen python3 tests/explorerapi_test.py
suite dialog      nfua_offscreen python3 tests/dialog_test.py
suite font        nfua_offscreen python3 tests/font_test.py
suite fit         nfua_offscreen python3 tests/fit_test.py
if [ "${1:-}" != quick ]; then
    E2E_OUT=$PWD/tests/out/e2e-all suite e2e bash tests/e2e.sh dark
fi
nfua_summary

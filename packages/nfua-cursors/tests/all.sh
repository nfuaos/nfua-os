#!/bin/bash
# Every test of NFUA Cursors, through the shared harness only: builds go into the suite's own
# folder, X runs only on a private hidden screen (:100 and up), install.py only into the
# throwaway home of nfua_hidden. The real cursor settings (~/.icons, ~/.local/share/icons cursor
# themes, xsettings, GTK / X settings) are fingerprinted before and checked after (read only).
cd "$(dirname "$(realpath "$0")")/.." || exit 2
lib() {
    local d
    for d in "$NFUA_COMMON" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in *-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}
NFUA_COMMON=$(lib); export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"
step() {
    local label=$1; shift
    local out rc; out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -E "^(PASS|FAIL)" | sed "s/^/  /"
    echo "$out" | grep -E 'Traceback|Error' | grep -v -E '^(PASS|FAIL)' | head -20
    nfua_count "$out" "$rc" "$label"
}
ONLY=${ONLY:-}
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }

NFUA_CURSORS_WORK=$(mktemp -d "${TMPDIR:-/tmp}/nfua-cursors-test-XXXXXX") || exit 2
export NFUA_CURSORS_WORK
cleanup() {      # removes only the folder mktemp made above (checked by its name)
    python3 - "$NFUA_CURSORS_WORK" <<'EOF'
import os, re, shutil, sys, tempfile
p = os.path.realpath(sys.argv[1])
base = os.path.realpath(os.environ.get("TMPDIR") or "/tmp")
if os.path.dirname(p) == base and re.fullmatch(r"nfua-cursors-test-[A-Za-z0-9]{6}", os.path.basename(p)):
    shutil.rmtree(p, ignore_errors=True)
EOF
}
trap cleanup EXIT

python3 -m py_compile build.py install.py tools/draw.py tools/preview.py tools/compare.py tests/*.py; nfua_check $? "everything compiles"
step before  nfua_noscreen python3 tests/fingerprint.py save "$NFUA_CURSORS_WORK/real-settings.json"
want build   && step build   nfua_noscreen python3 tests/test_build.py
want x       && step x       nfua_hidden --app nfua-cursors --no-wm --no-bus --look fonts --scale 0 --timeout 300 \
                                 --pass NFUA_CURSORS_WORK -- python3 tests/test_xserver.py
want install && step install nfua_hidden --app nfua-cursors --no-wm --no-bus --look fonts --scale 0 --timeout 300 \
                                 --pass NFUA_CURSORS_WORK -- python3 tests/install_test.py
want stage   && step stage   nfua_noscreen python3 tests/system_stage.py
step after   nfua_noscreen python3 tests/fingerprint.py check "$NFUA_CURSORS_WORK/real-settings.json"
nfua_summary

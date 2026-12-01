#!/bin/bash
# Every test of NFUA Backgrounds, through the shared harness only: no screen, no session bus, the
# package stage into the test's own folders (nfua_common.testing.stage: fresh HOME, real /usr, /etc
# and home install folders checked unchanged). The Unlicense: see LICENSE.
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
    echo "$out" | grep -E "^(PASS|FAIL|size |NOT TESTED)" | sed "s/^/  /"
    echo "$out" | grep -E 'Traceback|Error' | grep -v -E '^(PASS|FAIL)' | head -20
    nfua_count "$out" "$rc" "$label"
}

python3 -B -c 'import ast, sys
for p in sys.argv[1:]:
    ast.parse(open(p, encoding="utf-8").read(), p)' install.py tests/*.py; nfua_check $? "everything parses"
PYTHONPATH="$NFUA_COMMON" python3 -B -m nfua_common.packaging check . >/dev/null; nfua_check $? "packaging/package.toml passes the K2 check"
step stage nfua_noscreen python3 -B tests/system_stage.py
nfua_summary

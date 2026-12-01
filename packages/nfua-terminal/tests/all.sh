#!/bin/bash
# Official test suite for NFUA Terminal (`nfua-terminal`).
cd "$(dirname "$(realpath "$0")")/.." || exit 2

lib() {
    local d
    for d in "$NFUA_COMMON" "$(dirname "$PWD")/nfua-common" "$(dirname "$PWD")"/*/; do
        d=${d%/}
        case "$d" in *-dev) continue;; esac
        [ -f "$d/nfua_common/testing/hidden.sh" ] && { echo "$d"; return; }
    done
}

NFUA_COMMON=$(lib)
export NFUA_COMMON
. "$NFUA_COMMON/nfua_common/testing/hidden.sh"

step() {
    local label=$1; shift
    local out rc
    out=$("$@" 2>&1); rc=$?
    echo "$out" | grep -E "passed, [0-9]+ failed|quick starts" | tail -1
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}

ONLY=${ONLY:-}
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }

# 1. Static compile & git-tracked checks
python3 -m py_compile run.py install.py nfua_terminal/*.py nfua_terminal/ui/*.py nfua_terminal/helpers/edit tests/*.py
nfua_check $? "all Python files compile"

if git rev-parse --git-dir >/dev/null 2>&1; then
    missing=$(for f in LICENSE .gitignore README.md packaging/package.toml packaging/postinst packaging/prerm assets/nfua-terminal.svg run.py install.py nfua_terminal/*.py nfua_terminal/ui/*.py nfua_terminal/helpers/edit tests/*.py tests/*.sh; do
        git ls-files --error-unmatch "$f" >/dev/null 2>&1 || echo "$f"
    done)
    [ -z "$missing" ]
    nfua_check $? "every source and test file is git-tracked" "$missing"
fi

# 2. Packaging, Brand & Release Licence checks
out=$(PYTHONPATH="$NFUA_COMMON" python3 -m nfua_common.packaging check "$PWD" 2>&1)
nfua_check $? "packaging/package.toml passes check" "$out"

bout=$(PYTHONPATH="$NFUA_COMMON" python3 -m nfua_common.brand --json "$PWD" 2>&1)
brc=$?
nfua_check $brc "brand-check passes (0 brand hits, 0 personal hits)" "$bout"

SHELL_DIR="$(dirname "$NFUA_COMMON")/nfua-shell"
if [ -f "$SHELL_DIR/licences.py" ]; then
    lout=$(PYTHONPATH="$SHELL_DIR:$NFUA_COMMON" python3 -c "
import os, sys, licences
repo = os.getcwd()
files = licences.repo_files(repo)
ship = licences.shipped(files) + [f for f in files if '/' not in f and licences.LICENCE_NAMES.match(f)]
probs = licences.release_problems(licences.classify(repo, files=sorted(set(ship))))
if probs:
    print('\n'.join(probs))
    sys.exit(1)
" 2>&1)
    nfua_check $? "release licence check passes (Unlicense + CC0-1.0 art)" "$lout"
fi

# 3. Functional, Stage, GTK Dialogs, Install & Hidden Xvfb VTE GUI suites
want cli     && step cli     nfua_noscreen python3 tests/test_terminal.py
want stage   && step stage   nfua_noscreen python3 tests/test_system_stage.py
want gtk     && step gtk     nfua_hidden --app nfua-terminal --screen 1280x720 --scale 1 --look fonts --timeout 120 -- python3 tests/test_gtk_dialogs.py
want install && step install nfua_hidden --app nfua-terminal --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want dark    && step dark    nfua_hidden --app nfua-terminal --screen 1920x1080 --scale 1 --look fonts --pass GI_TYPELIB_PATH --timeout 120 -- python3 tests/gui_test.py dark
want light   && step light   nfua_hidden --app nfua-terminal --screen 1920x1080 --scale 1 --look fonts --pass GI_TYPELIB_PATH --timeout 120 -- python3 tests/gui_test.py light

nfua_summary

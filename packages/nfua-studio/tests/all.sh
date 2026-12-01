#!/bin/bash
# Every test of NFUA Studio, through the shared harness only: never :0, never the real user
# files (each test runs in a throwaway HOME with stand-in apps; a check proves the real icon
# files are unchanged), signals only to the tests' own processes (by pid).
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
    echo "$out" | grep -E "passed, [0-9]+ failed" | tail -1
    echo "$out" | grep -E '^FAIL|Traceback|Error' | head -20
    nfua_count "$out" "$rc" "$label"
}
ONLY=${ONLY:-}
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }
python3 -m py_compile run.py nfua_studio/*.py nfua_studio/ui/*.py tests/*.py; nfua_check $? "everything compiles"
# the offscreen tests start with a scratch HOME too (they move into the library's sandbox at once;
# the harness lists a Qt program whose start-up HOME is the real one)
SCRATCH=$(mktemp -d "${TMPDIR:-/tmp}/nfua-studio-XXXXXX") || exit 70
want core  && step core  nfua_offscreen env HOME="$SCRATCH" python3 tests/test_core.py
want cli   && step cli   nfua_offscreen env HOME="$SCRATCH" python3 tests/test_cli.py
want presets && step presets nfua_offscreen env HOME="$SCRATCH" python3 tests/test_presets.py
want scene && step scene nfua_offscreen env HOME="$SCRATCH" python3 tests/test_scene.py
want iconlook && step iconlook nfua_offscreen env HOME="$SCRATCH" python3 tests/test_iconlook.py
want pickers && step pickers nfua_offscreen env HOME="$SCRATCH" python3 tests/test_pickers.py
want late && step late nfua_offscreen env HOME="$SCRATCH" python3 tests/test_late.py
want b2 && step b2 nfua_offscreen env HOME="$SCRATCH" python3 tests/test_b2.py
want fresh && step fresh nfua_offscreen env HOME="$SCRATCH" python3 tests/test_fresh.py          # the fresh-user preset (M3)
want stage && step stage nfua_offscreen env HOME="$SCRATCH" python3 tests/test_system_stage.py   # the package's staged install
case "$SCRATCH" in "${TMPDIR:-/tmp}"/nfua-studio-??????) rm -rf -- "$SCRATCH";; esac
want dark  && step dark  nfua_hidden --app nfua-studio --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py dark
want light && step light nfua_hidden --app nfua-studio --screen 3840x2160 --scale 2 --look fonts --timeout 300 -- python3 tests/gui_test.py light
want install && step install nfua_hidden --app nfua-studio --no-wm --look fonts --timeout 120 -- bash tests/install_test.sh
want instance && step instance nfua_hidden --app nfua-studio --screen 3840x2160 --scale 2 --look fonts --timeout 180 -- python3 tests/instance_test.py
nfua_summary

#!/bin/bash
# All tests of nfua-scroll. Last line: "N passed, M failed". Hidden X server and fake root only:
# never :0, never sudo, nothing written outside the home folder.
cd "$(dirname "$(realpath "$0")")/.." || exit 2
. "${NFUA_COMMON:-$(getent passwd "$(id -u)" | cut -d: -f6)/Claude/nfua-common}/nfua_common/testing/hidden.sh"
fail() { echo "FAIL: $1"; echo "0 passed, 1 failed"; exit 1; }
# the real driver, guard, references and the real home's switch files: snapshot now, compared at the end
REALSNAP=$(mktemp) || fail "mktemp"; trap 'rm -f "$REALSNAP"' EXIT
/usr/bin/python3 -I tests/realfiles.py snap "$REALSNAP" || fail "snapshot of the real files"
./build.sh || fail "build of the helper"
[ -f driver/out/libinput_drv.so ] && [ driver/out/libinput_drv.so -nt driver/scroll-wheel-factor.patch ] || driver/build.sh >/dev/null || fail "build of the driver (driver/build.sh)"
cc -O2 -Wall -Wextra -Wno-unused-function -o tests/test-rules tests/test-rules.c -lm || fail "test-rules"
cc -O2 -Wall -o tests/fakedriver tests/fakedriver.c -lX11 -lXi -lXtst -lm || fail "fakedriver"
cc -O2 -Wall -o tests/wheelwin tests/wheelwin.c -lX11 || fail "wheelwin"
# each step: its output and exit status to nfua_count, which also fails a step that crashed or
# printed no "N passed, M failed" line
show() { echo "$1" | grep -v '^PASS'; nfua_count "$1" "$2" "$3"; }
out=$(driver/out/test-wheel | sed 's/^PASS: wheel function/PASS: patched wheel function: factors 1..10, 10 000 notches, both directions, whole and fractional/'; exit "${PIPESTATUS[0]}"); show "$out" $? test-wheel
out=$(./tests/test-rules); show "$out" $? test-rules
out=$(bash tests/displaywait.sh ./nfua-scroll-watch 2>&1); show "$out" $? displaywait.sh
out=$(bash tests/sigwait.sh ./nfua-scroll-watch 2>&1); show "$out" $? sigwait.sh
out=$(nfua_noscreen python3 tests/test_selftest.py); show "$out" $? test_selftest.py
out=$(nfua_noscreen python3 tests/test_root.py 2>&1); show "$out" $? test_root.py
out=$(nfua_noscreen python3 tests/test_fetch.py 2>&1); show "$out" $? test_fetch.py
out=$(nfua_hidden --app nfua-scroll --screen 1280x800 --scale 0 --timeout 900 -- python3 tests/hidden.py 2>&1); show "$out" $? hidden.py
out=$(nfua_noscreen python3 tests/test_system_stage.py 2>&1); show "$out" $? test_system_stage.py
out=$(/usr/bin/python3 -I tests/realfiles.py compare "$REALSNAP"); show "$out" $? realfiles.py
nfua_summary
